"""What differs between Windows and the other systems, in one place: the console's encoding, file locks, process
checks, starting the server in the background, opening the page and replacing a file.

Each function has a POSIX branch and a Windows branch, chosen by os.name at the moment of the call, or says in its
docstring which side it serves. fcntl and msvcrt exist on one side only, so they are imported inside their branch, never at the top. The Windows calls into
kernel32 go through kernel32() and last_error(), so tests can put stand-ins in their place on any system.
"""

import contextlib
import ctypes
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path, PurePath

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5
ERROR_SHARING_VIOLATION = 32
GENERIC_READ = 0x80000000
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x2000000   # without it a folder cannot be opened
TH32CS_SNAPPROCESS = 0x2
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
REPLACE_TRIES = 20
REPLACE_PAUSE = 0.05  # seconds between two tries of a replace on Windows
# The images a waiter's ancestors may have between it and the session on Windows: the Python launcher or a venv's
# python.exe, which wait for the interpreter they start, and the Git Bash shells, which wait for their command.
GO_BETWEEN = re.compile(r"(python.*|py.*|bash|sh)\.exe", re.IGNORECASE)


def windows():
    return os.name == "nt"


def utf8_console():
    """On Windows, Python writes to a pipe in the locale's code page, such as cp1252, and stops at the first character
    it cannot encode: a reply in Hebrew or with an emoji would end the command. It reads a pipe the same way, and what an agent
    hands to a hook is UTF-8. There all three are made UTF-8."""
    if windows():
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")


# File locks. Both kinds end with the process that holds them.

def lock_exclusive(file):
    """Takes the lock on an open file without waiting. False when another process holds it. On Windows the lock is
    on the file's first byte, which may lie past its end."""
    if windows():
        import msvcrt
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def unlock(file):
    if windows():
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl
    fcntl.flock(file, fcntl.LOCK_UN)


# Processes.

class ProcessEntry(ctypes.Structure):
    """Windows' PROCESSENTRY32W: one process of a Toolhelp snapshot."""
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_int32), ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_wchar * 260)]


def kernel32():
    """Windows' kernel32 with the argument types of the calls below. Only called on Windows."""
    from ctypes import wintypes
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    library.OpenProcess.restype = wintypes.HANDLE
    library.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    library.GetExitCodeProcess.restype = wintypes.BOOL
    library.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    library.GetProcessTimes.restype = wintypes.BOOL
    library.CloseHandle.argtypes = [wintypes.HANDLE]
    library.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    library.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    library.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    library.Process32FirstW.restype = wintypes.BOOL
    library.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    library.Process32NextW.restype = wintypes.BOOL
    library.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    library.CreateFileW.restype = wintypes.HANDLE
    return library


def last_error():
    """The Windows error code of the last kernel32 call of this thread."""
    return ctypes.get_last_error()


def process_alive(pid):
    """True while the process runs. A process of another user, which this one may not query, counts as running. On
    Windows os.kill would end the process, whatever the signal, so the process is only queried there."""
    if windows():
        library = kernel32()
        handle = library.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return last_error() == ERROR_ACCESS_DENIED
        try:
            from ctypes import wintypes
            code = wintypes.DWORD()
            return bool(library.GetExitCodeProcess(handle, code)) and code.value == STILL_ACTIVE
        finally:
            library.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


SAME_LOOK_SECONDS = 5
looked = {}   # pid -> (time.monotonic() of the look, what started() found)


def started(pid):
    """When the running process started, as text that tells it from a later process with the same number. "" when that is not known.
    What a look found counts for SAME_LOOK_SECONDS."""
    when, found = looked.get(pid, (None, ""))
    if when is None or time.monotonic() - when > SAME_LOOK_SECONDS:
        found = look_at_start(pid)
        looked[pid] = time.monotonic(), found
    return found


def look_at_start(pid):
    if windows():
        from ctypes import wintypes
        library = kernel32()
        handle = library.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            times = [wintypes.FILETIME() for _ in range(4)]   # the first is when it was created
            worked = library.GetProcessTimes(handle, *(ctypes.byref(one) for one in times))
            return str((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) if worked else ""
        finally:
            library.CloseHandle(handle)
    try:
        return Path("/proc/" + str(pid) + "/stat").read_text().rpartition(")")[2].split()[19]   # exact, where ps rounds
    except (OSError, IndexError):
        pass
    try:
        return subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C", TZ="UTC")).stdout.strip()
    except OSError:
        return ""


def still_runs(pid, began):
    """Whether the process that started then runs. Without a start, or where none can be read, the number alone counts."""
    return process_alive(pid) and (not began or started(pid) in ("", began))


def parent_of(pid):
    """The pid of the process that started this one, or None when it is not known. POSIX only: Windows uses
    watched_ancestors."""
    above = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return int(above) if above else None


ANCESTORS_MAX = 40   # parents walked at most by nearest_ancestor


def process_of(pid):
    """POSIX only: (parent pid, executable name, command line) of a running process, or None when it is gone or ps
    cannot be run."""
    try:
        found = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        arguments = subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    except OSError:
        return None
    if not found:
        return None
    above, executable = (found.split(None, 1) + [""])[:2]
    return int(above), os.path.basename(executable), arguments


def nearest_ancestor(names):
    """(name, command line) of the nearest process above this one whose executable is one of `names`, or (None, "").
    POSIX only: on Windows (None, "")."""
    if windows():
        return None, ""
    pid = os.getppid()
    for _ in range(ANCESTORS_MAX):
        if pid <= 1:
            break
        found = process_of(pid)
        if found is None:
            break
        above, executable, arguments = found
        if executable in names:
            return executable, arguments
        pid = above
    return None, ""


def process_table():
    """Windows only: every running process as pid -> (parent pid, image name), from one Toolhelp snapshot."""
    library = kernel32()
    snapshot = library.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        return {}
    table = {}
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        found = library.Process32FirstW(snapshot, entry)
        while found:
            table[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            found = library.Process32NextW(snapshot, entry)
    finally:
        library.CloseHandle(snapshot)
    return table


def watched_ancestors(pid):
    """Windows only: the processes a waiter with this pid watches. Windows has no exec, so a Git Bash shell, the py
    launcher or a venv's python.exe stays as a parent that waits for the waiter. The list therefore holds every
    ancestor up to and including the first that is none of those, the session. An ancestor that no longer runs ends
    the walk, as does a pid seen twice. With no ancestor found, the parent from os.getppid() is watched."""
    table = process_table()
    watched = []
    current = table.get(pid, (None, ""))[0]
    while current in table and current not in watched and current != pid:
        watched.append(current)
        if not GO_BETWEEN.fullmatch(table[current][1]):
            break
        current = table[current][0]
    return watched or [os.getppid()]


def spawn_detached(command, log):
    """Starts a command that outlives the shell that ran this one, with its output in the open file `log`. On POSIX
    it gets a session of its own. On Windows start_new_session does nothing, so the process gets its own process group
    and a console that is never shown. DETACHED_PROCESS is not used: when sys.executable is a venv's python.exe, which
    starts the real interpreter, that interpreter would open a visible console whose closing ends the server."""
    if windows():
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True,
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
        return
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


OPEN_SECONDS = 10


def others_with_open(path, group=None):
    """Whether another process of this user has the file open, by its name alone: nothing is read of it. The processes of `group`,
    one that own_group started, do not count. None where that cannot be known: on Windows, and where neither /proc nor lsof is
    there. A look that takes too long counts as yes."""
    path = Path(path)
    if windows():
        return None
    if not path.exists():
        return False
    if Path("/proc/self/fd").is_dir():
        return any(open_in(folder, path.resolve()) for folder in Path("/proc").glob("[0-9]*/fd") if is_other(folder.parent.name, group))
    lsof = shutil.which("lsof") or shutil.which("lsof", path="/usr/sbin:/usr/bin")
    if not lsof:
        return None
    try:
        listed = subprocess.run([lsof, "-n", "-P", "-t", "--", str(path)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=OPEN_SECONDS).stdout
    except subprocess.TimeoutExpired:
        return True
    except OSError:
        return None
    return any(is_other(pid, group) for pid in listed.split())


def is_other(pid, group):
    """Whether the process still runs and is neither this one nor in that group."""
    try:
        return int(pid) != os.getpid() and os.getpgid(int(pid)) != group
    except ProcessLookupError:
        return False


def open_in(folder, path):
    """Whether the /proc/<pid>/fd folder of a process, which may be another user's or gone by now, has a link to the file."""
    try:
        return any(os.path.realpath(link) == str(path) for link in folder.iterdir())
    except OSError:
        return False


LOOK_SECONDS = 10
RUN_FOR = re.compile(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)")   # ps' etime: [[days-]hours:]minutes:seconds


def programs_of_the_person(kind_of):
    """POSIX only: {pid: (parent pid, seconds it has run, whether it has a terminal, its kind)} of every process of this user, from one
    look at ps, or None when ps cannot be run and on Windows. `kind_of` gets the words of a command line and names its kind. Only
    that name is kept: a command line can hold a password or what the person asked."""
    if windows():
        return None
    try:
        done = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,ppid=,uid=,tty=,etime=,args="], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              encoding="utf-8", errors="replace", timeout=LOOK_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    found = {}
    for line in done.stdout.splitlines():
        words = line.split()
        run_for = RUN_FOR.fullmatch(words[4]) if len(words) > 5 else None
        if run_for and words[0].isdigit() and words[1].isdigit() and words[2] == str(os.getuid()):
            days, hours, minutes, seconds = (int(part or 0) for part in run_for.groups())
            found[int(words[0])] = (int(words[1]), ((days * 24 + hours) * 60 + minutes) * 60 + seconds, words[3].strip("?-") != "", kind_of(words[5:]))
    return found


def working_folders(pids):
    """POSIX only: {pid: the folder it works in} of these processes, without those that ended meanwhile, or None where neither /proc
    nor lsof says."""
    if Path("/proc/self/cwd").exists():
        links = {}
        for pid in pids:
            try:
                links[pid] = os.readlink("/proc/" + str(pid) + "/cwd")
            except OSError:
                continue
        return links
    if not pids:
        return {}
    lsof = shutil.which("lsof") or shutil.which("lsof", path="/usr/sbin:/usr/bin")
    if not lsof:
        return None
    try:
        # Without a UTF-8 locale it writes each letter outside ASCII as an escape.
        listed = subprocess.run([lsof, "-n", "-P", "-a", "-p", ",".join(map(str, pids)), "-d", "cwd", "-Fn"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                encoding="utf-8", errors="replace", timeout=LOOK_SECONDS, env=dict(os.environ, LC_ALL="en_US.UTF-8")).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    folders, pid = {}, None
    for line in listed.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            folders[pid] = line[1:]
    return folders


def own_group():
    """Popen arguments that start a process in a group of its own, so end_group can end it with every process it
    starts: a session of its own on POSIX, a process group of its own (and no console) on Windows."""
    if windows():
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def end_group(pid):
    """Ends a process started with own_group() and the processes it started: SIGKILL to its process group on POSIX,
    taskkill of its process tree on Windows."""
    if windows():
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    import signal
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass  # it ended already


def terminate(pid):
    """Ends a process from outside. POSIX sends SIGTERM, which a board server handles between two writes. Windows has
    no such signal, so taskkill ends the process at once: kept for a server that does not answer a stop request.
    Windows gives a free pid to new processes soon, so taskkill runs only while the pid still names a process."""
    if windows():
        if process_alive(pid):
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        return
    import signal
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass  # it ended already


# The page and files.

def quoted_for_hooks(path):
    """A path as a hook's command has it: in double quotes, with what a POSIX shell reads inside them escaped. Letters outside
    ASCII stay as they are, since the shell does not read JSON's \\u escapes. On Windows it has forward slashes, which cmd,
    PowerShell and Git Bash all take inside quotes."""
    if windows():
        return '"' + str(path).replace("\\", "/") + '"'
    return json.dumps(str(path), ensure_ascii=False).replace("$", "\\$").replace("`", "\\`")


def path_in_hook(text):
    """The path back from between the quotes, also as written before 0.46.0, with \\u escapes."""
    plain = text.replace("\\$", "$").replace("\\`", "`")
    try:
        return json.loads('"' + plain + '"')
    except ValueError:
        return plain


def python_name():
    """What starts Python in the person's shell, for a command the board tells them or their agent. On Windows `python3` is often only
    a stand-in that opens the Microsoft Store, so a name counts there when it leads to the Python that runs this. Without such a name it
    is `py`, or `python` where there is no `py`, as with pyenv or the Python of the Microsoft Store."""
    if not windows():
        return "python3"
    return next((name for name in ("python3", "python") if leads_here(name)), "py" if shutil.which("py") else "python")


def leads_here(name):
    """Whether the name starts a program in the folder of the Python that runs this."""
    found = shutil.which(name)
    try:
        return bool(found) and os.path.samefile(os.path.dirname(found), os.path.dirname(sys.executable))
    except OSError:
        return False


PLAIN = re.compile(r"[A-Za-z0-9_+=:./-]+")   # what neither PowerShell nor Git Bash reads as more than letters


def typed(word):
    """A word or a path in such a command, in quotes where it needs them. On Windows the quotes are those that PowerShell, cmd and Git Bash all
    take, which an apostrophe in a name does not end, and a path has forward slashes, since Git Bash drops a backslash."""
    if not windows():
        return shlex.quote(str(word))
    text = str(word).replace("\\", "/") if isinstance(word, PurePath) else str(word)
    if PLAIN.fullmatch(text):
        return text
    mark = "'" if re.search(r'["$`]', text) and "'" not in text else '"'
    return mark + text + mark


def command_line(*words):
    """Python with these words, a script first, as somebody types it."""
    return " ".join([python_name(), *map(typed, words)])


def git_sh():
    """The sh that runs install.sh. On Windows the one of Git Bash, which is on PATH in Git Bash's own window only."""
    if not windows():
        return "sh"
    found = shutil.which("git")
    places = [folder / "bin" / "sh.exe" for folder in Path(found).resolve().parents] if found else []
    return next((str(place) for place in places if place.is_file()), "sh")


HELD_SECONDS = 5   # how long a rename or a removal waits for another program to close a file
HELD_ERRORS = (5, 32, 145)   # access denied, in use by another process, and a folder that is not empty yet


def patiently(step, *arguments, **named):
    """Runs a rename or a removal of a file or a folder. Windows does neither while any program has a file there open, as a virus scanner
    has a new one for a moment. So there it is tried again for HELD_SECONDS, and then the error stands (see held_file)."""
    end = time.monotonic() + HELD_SECONDS
    while True:
        try:
            return step(*arguments, **named)
        except OSError as error:
            if not windows() or getattr(error, "winerror", None) not in HELD_ERRORS or time.monotonic() > end:
                raise
        time.sleep(REPLACE_PAUSE)


def remove_tree(folder, ignore_errors=False):
    """shutil.rmtree. Windows removes no file that is read-only, as those in a .git folder are, so there each is made writable first."""
    if windows():
        for path in Path(folder).rglob("*"):
            with contextlib.suppress(OSError):
                path.chmod(0o666)
    try:
        patiently(shutil.rmtree, folder)
    except OSError:
        if not ignore_errors:
            raise
        shutil.rmtree(folder, ignore_errors=True)


def held_file(place):
    """Windows only: the first file or folder in this place that another program has open now, or None. To ask for one that nobody else has open
    is refused there while somebody has."""
    place = Path(place)
    try:
        inside = sorted(place.rglob("*")) if place.is_dir() else []
    except OSError:
        inside = []
    return next((path for path in [*inside, place] if is_held(path)), None) if windows() else None


def is_held(path):
    library = kernel32()
    handle = library.CreateFileW(str(path), GENERIC_READ, 0, None, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, None)   # 0: shared with nobody
    if handle != INVALID_HANDLE_VALUE:
        library.CloseHandle(handle)
        return False
    return last_error() == ERROR_SHARING_VIOLATION


def open_in_browser(url):
    if sys.platform == "darwin":
        subprocess.run(["open", url])
    else:
        webbrowser.open(url)


TERMINALS = (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"), ("xterm", "-e"))   # on Linux, with the option before the command
TERMINAL_SECONDS = 1   # one that cannot open its window ends within this, with an error


def keeps_the_window():
    """Whether a terminal window stays open once its program is over, as macOS has it."""
    return sys.platform == "darwin"


def open_terminal(file, environment):
    """Opens a terminal window that runs this file of the board's own. False when there is none to open. On macOS `open` gives the file to the
    program the person has for .command files, which needs no permission to steer another program."""
    if windows():
        subprocess.Popen([str(file)], env=environment, creationflags=subprocess.CREATE_NEW_CONSOLE)
        return True
    if sys.platform == "darwin":
        try:
            return subprocess.run(["open", str(file)], env=environment, stdin=subprocess.DEVNULL, capture_output=True, timeout=OPEN_SECONDS).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    if not (environment.get("DISPLAY") or environment.get("WAYLAND_DISPLAY")):
        return False
    return any(terminal_opens([shutil.which(name), option, str(file)], environment) for name, option in TERMINALS if shutil.which(name))


def terminal_opens(command, environment):
    try:
        opened = subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return opened.wait(TERMINAL_SECONDS) == 0
    except subprocess.TimeoutExpired:
        return True
    except OSError:
        return False


def replace(source, target, once=False):
    """os.replace. On Windows a replace fails while another process has the target open, for example a second
    command reading it at that moment, so it is tried again for up to about a second. `once` is for a caller that holds a lock
    and tries again itself."""
    if once or not windows():
        os.replace(source, target)
        return
    for _ in range(REPLACE_TRIES - 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(REPLACE_PAUSE)
    os.replace(source, target)


def read_text(path, once=False):
    """A file's text. On Windows a file cannot be opened at the moment another thread or process swaps a new one into its
    place, so the read is tried again as long as replace is. A missing file raises FileNotFoundError at once. Any other error that
    stays is raised too: a caller must not take such a file for a missing one."""
    return read_tried(lambda: path.read_text(encoding="utf-8"), once)


def read_bytes(path):
    """The same for a file that may hold more than text, or half a letter."""
    return read_tried(path.read_bytes)


def read_tried(read, once=False):
    for _ in range(REPLACE_TRIES - 1 if windows() and not once else 0):
        try:
            return read()
        except FileNotFoundError:
            raise
        except OSError:
            time.sleep(REPLACE_PAUSE)
    return read()
