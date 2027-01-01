"""Files on notes between colleagues and in the team's discussions, in a folder that the team shares through Box Drive, OneDrive, Google Drive or a network drive.

Such a program shows the folder as a normal one on everybody's computer. The board copies a file into it and reads it there, and signs in nowhere.

What is kept where:
- the team's server has the folder's name, its link on the web and an id (river_hub.py, `folder` and `foldersBefore` in team.json). Never a path;
- the folder holds the files, one folder a month, and MARKER, a small text file with the id. By it a board knows the folder again on every computer;
- the person's own trust file (board_trust.py, outside the project) says where the folder lies on this computer. Only the page hears it, on a press.

A file on a note is a pointer: a line at the end of the note's text, `File: team files/2026-12/prices.pdf (84213 bytes, folder <id>, sum <checksum>)`. So it
goes wherever the words go, also through an older server and to an older board, which shows the line as it is. The page draws it as the file.

A pointer comes from somebody else and can say anything. So:
- it has exactly one form (POINTER): a month and a name, and the name is one that `safe_name` leaves as it is. There is no way to write a path that leads up or out;
- the folder is opened, its id is read, and the month and the file are opened from there without following a link (`Opened`). What was opened is asked where it lies, and
  has to be the very file that the pointer names, in the folder. On Windows, where a file cannot be opened from a folder, both folders are held so that
  nobody can put others in their place;
- the kind of a file is that of its ending (`kind_of`), and Open looks at what is in it too (board_documents.py). Open gives plain documents of a closed list to the
  computer's own program for them. Anything else has only Show in Finder, and a program, a script or a shortcut has nothing;
- only the person's press on the page opens or sends a file. No agent adds one to a note: a line in this form that no press made is made plain (`plain`). An agent gets a copy of
  a colleague's file when the person ticked it (`copies`).

Nothing in the folder is ever written over, moved or deleted. A copy that breaks off leaves its part there.
"""

import contextlib
import hashlib
import mimetypes
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import board_documents
import board_files
import board_platform
from board_cards import Refused

FILE_MAX = board_documents.FILE_MAX
FILES_MAX = 10                   # on one note
MARKER = "River Board folder.txt"
MARKER_WORDS = "River Board keeps files of the team's notes in this folder. Please leave this file here: by it River Board knows the folder.\nFolder id: "
MARKER_MAX = 4096
SERVER_NEEDS = "0.64.0"          # the team's server that keeps the folder
NAME_MAX, NAME_BYTES = 120, 200  # of a file's name. 255 bytes is the most a disk takes
FOLDER_NAME_MAX = 80
LINK_MAX = 500
LINES_MAX = 300                  # pointers in one look
SEEN_KEPT = 1000
TEXT_ROOM = 19000                # characters of a note with its files: the note itself can be 20,000 with what the board puts in front
LOOK_SECONDS, OPEN_SECONDS, COPY_SECONDS, CHOOSE_SECONDS = 8, 60, 900, 600
STUCK_MAX = 12                   # pieces of work that a folder has not answered. More are not begun
PLACE_ENTRIES = 300              # folders looked at in one place while the folder is searched

FOLDER_ID = re.compile(r"[0-9a-f]{16}")
POINTER = re.compile(r"File: ([^/\\\r\n]{1,80})/([0-9]{4}-(?:0[1-9]|1[0-2]))/([^/\\\r\n]{1,150}) \(([0-9]{1,12}) bytes, folder ([0-9a-f]{16}), sum ([0-9a-f]{16})\)")
RESERVED = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|clock\$|(?:com|lpt)[0-9\u00b9\u00b2\u00b3])", re.IGNORECASE)

# What a double click runs, on any system, or what leads somewhere else.
PROGRAMS = set("""exe com bat cmd msi msp mst msix msixbundle appx appxbundle appinstaller application appref-ms gadget scr pif cpl dll sys drv ocx lnk url website webloc inetloc fileloc afploc ftploc
 vbs vbe vb js jse mjs cjs ws wsf wsh wsc sct hta ps1 ps1xml ps2 ps2xml psc1 psc2 psd1 psm1 reg inf ins isp job msc shb shs scf chm hlp jar jnlp library-ms search-ms searchconnector-ms settingcontent-ms
 diagcab themepack theme desklink mapimail xll xla xlam ppa ppam wll wiz app command tool terminal sh bash zsh csh ksh fish run bin out elf so dylib bundle kext prefpane osax plugin service workflow action
 scpt scptd applescript pkg mpkg dmg iso img vhd vhdx mobileconfig desktop appimage flatpakref snap deb rpm apk ipa py pyc pyw pyz rb pl php tcl lua ade adp mde mda
 ahk msh xbap vsto saver wsb ppkg rdp iqy oqy dqy slk udl elc nu""".split())
PROGRAM_NAMES = {"desktop.ini", "autorun.inf", "folder.htt", ".ds_store"}

NOT_THIS_KIND = "River Board does not open this kind of file."
NOT_THE_TEAMS = "It lies in a folder that your team does not have."
NO_ANSWER = "The folder does not answer. Try again in a moment."
SENDS = ("send", "reply", "done", "writeback", "send-item")  # the acts of board_server.team_action whose words go to colleagues
POSTS = ("line", "create")                                   # and those of board_shared.SharedCards.act, into a discussion
HANDS_ON = ("passon", "takeandsend")                         # and those that give a colleague's words to the person's agent


class NotThere(Refused):
    def __init__(self):
        super().__init__(404, "The file is not in the folder.")


class Away(Refused):
    """The folder is not where the person said, or another one stands there."""

    def __init__(self):
        super().__init__(409, "The folder is not on this computer now.")


# Names. What `safe_name` gives can be written on every system, and names a file of its folder and nothing else.

def without_controls(text):
    """The text without characters that nobody sees: controls, and marks that turn the direction of what follows, so that gpj.exe reads as exe.jpg. A sign that this Python
    does not know yet, such as a new emoji, stays: a colleague's newer one knows it, and both have to give the same name."""
    never = lambda letter: 0xFDD0 <= ord(letter) <= 0xFDEF or ord(letter) & 0xFFFE == 0xFFFE  # what Unicode never gives to a sign
    return "".join(letter for letter in text if unicodedata.category(letter) not in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") and not never(letter))


def safe_name(name):
    name = unicodedata.normalize("NFC", without_controls(name))
    name = " ".join(re.sub(r'[<>:"/\\|?*]', "-", name).split()).strip(" .")
    if RESERVED.fullmatch(name.split(".")[0].strip()):
        name = "_" + name
    return unicodedata.normalize("NFC", shortened(name) or "file")


def shortened(name, more=""):
    """The name, with `more` before its ending, no longer than a name may be: its stem loses the letters that are too many."""
    stem, dot, ending = name.rpartition(".")
    if not dot or len(ending) > 20:
        stem, ending = name, ""
    while len(stem + more) + len(ending) >= NAME_MAX or len((stem + more + ending).encode("utf-8")) >= NAME_BYTES:
        stem = stem[:-1]
    stem = stem.strip(" .") + more
    return stem + "." + ending if ending else stem


def numbered(name, number):
    """The name of another file that would have this one: "prices (2).pdf"."""
    return name if number == 1 else unicodedata.normalize("NFC", shortened(name, " (" + str(number) + ")"))


def is_program(name):
    return board_documents.ending_of(name) in PROGRAMS or name.casefold() in PROGRAM_NAMES


def holds_secret(name):
    return board_files.is_secret_name(name) or board_files.is_secret_data(name)


def kind_of(name):
    """"open" for a document of the list, "show" for a file that is only shown in its folder, "none" for one that gets no button."""
    if is_program(name) or holds_secret(name):
        return "none"
    return "open" if board_documents.ending_of(name) in board_documents.DOCUMENTS else "show"


def folder_name(name):
    """The name as a team's folder may have it, or "". The team's server asks the same (river_hub.is_folder_name)."""
    if not isinstance(name, str) or name != unicodedata.normalize("NFC", without_controls(name)).strip() or "/" in name or "\\" in name or name.strip(" .") == "":
        return ""
    return name if len(name) <= FOLDER_NAME_MAX else ""


def web_link(link):
    """The link when it is one that the page may show, or ""."""
    if not isinstance(link, str) or len(link) > LINK_MAX or not link.isprintable() or " " in link:
        return ""
    try:
        parts = urlparse(link)
        return link if parts.scheme == "https" and parts.hostname and "@" not in parts.netloc else ""
    except ValueError:
        return ""


class Pointer:
    """One line that names a file."""

    def __init__(self, line):
        found = POINTER.fullmatch(line) if isinstance(line, str) else None
        if found is None or safe_name(found.group(3)) != found.group(3) or not folder_name(found.group(1)):
            raise Refused(400, "This is no file of the team's folder.")
        self.line, (self.shown, self.month, self.name, size, self.folder, self.sum) = line, found.groups()
        self.size, self.kind = int(size), kind_of(self.name)

    @property
    def key(self):
        return hashlib.sha256("/".join((self.folder, self.month, self.name, self.sum)).encode("utf-8")).hexdigest()[:24]


def pointer_line(shown, month, name, size, folder, checksum):
    return "File: " + shown + "/" + month + "/" + name + " (" + str(size) + " bytes, folder " + folder + ", sum " + checksum + ")"


def plain(text, made=()):
    """The text with each line in the form of a pointer made plain, but for those in `made`."""
    return "\n".join("File, not attached: " + line[len("File: "):] if line not in made and POINTER.fullmatch(line.rstrip("\r")) else line for line in text.split("\n"))


# The folder on the disk.

def without_prefix(path):
    r"""Windows' own long form of a path (\\?\C:\..., \\?\UNC\server\share) as people write it."""
    return "\\\\" + path[8:] if path.startswith("\\\\?\\UNC\\") else path[4:] if path.startswith("\\\\?\\") else path


def windows_path_of(handle):
    """Where an open file lies, as Windows knows it. Some drives have no name for the first question, and answer the second."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    ask = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    ask.argtypes, ask.restype = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD], wintypes.DWORD
    room = ctypes.create_unicode_buffer(32768)
    for form in (0, 4):  # with the drive's letter, and without
        if 0 < ask(msvcrt.get_osfhandle(handle), room, len(room), form) < len(room):
            return Path(without_prefix(room.value))
    raise OSError("Windows does not say where the file lies")


def place_of(handle, path):
    return windows_path_of(handle) if os.name == "nt" else board_files.real_path_of(handle, path)


def is_link(info):
    """Whether this is a link of any kind. On Windows a junction is one too, and a file that is only on the web is none."""
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in (0xA0000003, 0xA000000C)


WINDOWS_WRITE, WINDOWS_READ_WRITE, WINDOWS_CREATE_NEW, WINDOWS_THE_LINK_ITSELF = 0x40000000, 0x1 | 0x2, 1, 0x00200000


def windows_open(path, access, how, flags):
    """A file or a folder on Windows, opened itself when it is a link, and so that nobody can rename or delete it until it is closed."""
    handle = board_platform.kernel32().CreateFileW(str(path), access, WINDOWS_READ_WRITE, None, how, flags | WINDOWS_THE_LINK_ITSELF, None)
    if handle in (None, board_platform.INVALID_HANDLE_VALUE):
        code = board_platform.last_error()
        raise FileExistsError(17, "it is there", str(path)) if code in (80, 183) else OSError(None, "Windows error " + str(code), str(path), code)
    return handle


@contextlib.contextmanager
def windows_held(folder):
    """Keeps a folder on Windows where it is, so that no other one takes its place, and refuses one that is a link."""
    handle = windows_open(folder, board_platform.GENERIC_READ, board_platform.OPEN_EXISTING, board_platform.FILE_FLAG_BACKUP_SEMANTICS)
    try:
        info = os.lstat(folder)
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(20, "not a folder", str(folder))
        yield folder
    finally:
        board_platform.kernel32().CloseHandle(handle)


class Opened:
    """The team's folder, held open while something is done in it. `folder_id`: the id its MARKER has to have, None to take any."""

    def __init__(self, path, folder_id=None):
        self.path, self.handle, self.held, self.listed, self.is_held = Path(path), None, None, {}, os.open in os.supports_dir_fd
        try:
            if self.is_held:
                self.handle = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                self.real = place_of(self.handle, self.path)
            else:
                held = windows_held(self.path)
                held.__enter__()
                self.held = held
            self.id = self.read_marker()
        except OSError:
            self.close()
            raise Away()
        except BaseException:
            self.close()
            raise
        if folder_id is not None and self.id != folder_id:
            self.close()
            raise Away()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.handle is not None:
            os.close(self.handle)
            self.handle = None
        if self.held is not None:
            held, self.held = self.held, None
            held.__exit__(None, None, None)

    def read_marker(self):
        """The id in the folder's MARKER, or None when it has no such file."""
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        try:
            handle = os.open(MARKER, flags, dir_fd=self.handle) if self.is_held else os.open(self.path / MARKER, flags)
        except FileNotFoundError:
            return None
        with open(handle, "rb") as file:
            if not self.is_held:
                self.real = place_of(handle, self.path / MARKER).parent
            if not stat.S_ISREG(os.fstat(handle).st_mode):
                return None
            found = re.search(rb"^Folder id: ([0-9a-f]{16})\s*$", file.read(MARKER_MAX), re.MULTILINE)
        return found.group(1).decode("ascii") if found else None

    def write_marker(self, folder_id):
        """Puts the MARKER into a folder that has none."""
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            handle = os.open(MARKER, flags, 0o666, dir_fd=self.handle) if self.is_held else windows_new_file(self.path / MARKER)
        except FileExistsError:
            raise Refused(409, "The folder has a file with the name " + MARKER + " that River Board did not write. Choose another folder.")
        except OSError:
            raise Refused(409, "River Board cannot write into this folder.")
        with open(handle, "w", encoding="utf-8") as file:
            file.write(MARKER_WORDS + folder_id + "\n")

    @contextlib.contextmanager
    def month(self, month, make=False):
        """The folder of a month: its handle, or on Windows its path."""
        if not self.is_held:
            path = self.path / month
            if make:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(path)
            with windows_held(path):
                yield path
            return
        if make:
            with contextlib.suppress(FileExistsError):
                os.mkdir(month, dir_fd=self.handle)
        handle = os.open(month, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self.handle)
        try:
            yield handle
        finally:
            os.close(handle)

    def lies_here(self, handle, month, name):
        """Refuses what was opened unless it is the regular file month/name of this folder, by the path that the system has for it."""
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            raise Refused(403, NOT_THIS_KIND)
        real = place_of(handle, self.path / month / name)
        parts = board_files.below(real, self.real) if self.real else None
        if parts is None or tuple(unicodedata.normalize("NFC", part) for part in parts) != (month, name):
            raise NotThere()
        return real

    def look(self, pointer):
        """What the system says of the file, without opening it. NotThere when it is none, or a link."""
        if pointer.name not in self.names(pointer.month):  # the disk would also find it by another letter case, or by Windows' short name
            raise NotThere()
        try:
            with self.month(pointer.month) as folder:
                info = os.stat(pointer.name, dir_fd=folder, follow_symlinks=False) if self.is_held else os.lstat(folder / pointer.name)
        except OSError:
            raise NotThere()
        if is_link(info) or not stat.S_ISREG(info.st_mode):
            raise NotThere()
        return info

    @contextlib.contextmanager
    def file(self, month, name):
        """(the file open for reading, where it lies)."""
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_BINARY", 0)
        try:
            with self.month(month) as folder:
                handle = os.open(name, flags, dir_fd=folder) if self.is_held else os.open(folder / name, flags)
        except PermissionError:
            raise Refused(403, "It cannot be read.")
        except OSError:
            raise NotThere()
        try:
            real = self.lies_here(handle, month, name)
        except BaseException:
            os.close(handle)
            raise
        with open(handle, "rb") as file:
            yield file, real

    def names(self, month):
        """The names in a month's folder, as they were at the first look."""
        if month not in self.listed:
            try:
                with self.month(month) as folder:
                    self.listed[month] = {unicodedata.normalize("NFC", name) for name in os.listdir(folder)}
            except OSError:
                self.listed[month] = set()
        return self.listed[month]

    def new_file(self, month, name):
        """A new file, open for writing. FileExistsError when there is one."""
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with self.month(month, make=True) as folder:
            handle = os.open(name, flags, 0o666, dir_fd=folder) if self.is_held else windows_new_file(folder / name)
        try:
            self.lies_here(handle, month, name)
        except BaseException:
            os.close(handle)
            raise
        return open(handle, "wb")


def windows_new_file(path):
    import msvcrt
    return msvcrt.open_osfhandle(windows_open(path, board_platform.GENERIC_READ | WINDOWS_WRITE, WINDOWS_CREATE_NEW, 0x80), os.O_BINARY)


def checksum(file):
    digest = hashlib.sha256()
    for piece in iter(lambda: file.read(1 << 20), b""):
        digest.update(piece)
    return digest.hexdigest()[:16]


def is_only_on_the_web(info):
    """Whether the system says that opening the file gets it from the web first."""
    return bool(getattr(info, "st_flags", 0) & 0x40000000 or getattr(info, "st_file_attributes", 0) & 0x441000)


# Work that waits for a disk. A network drive that is gone, or a file that comes from the web, can take for ever.

STUCK = threading.BoundedSemaphore(STUCK_MAX)


class Work:
    """A piece of work on a thread of its own, which goes on also when nobody waits for it any more."""

    def __init__(self, work):
        if not STUCK.acquire(blocking=False):
            raise Refused(503, NO_ANSWER)
        self.work, self.answer = work, {}
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            self.answer["gives"] = self.work()
        except BaseException as error:
            self.answer["error"] = error
        finally:
            STUCK.release()

    def goes_on(self):
        return self.thread.is_alive()

    def wait(self, seconds, late=NO_ANSWER):
        """What the work gives, or Refused when it takes longer."""
        self.thread.join(seconds)
        if self.goes_on():
            raise Refused(504, late)
        if "error" in self.answer:
            raise self.answer["error"]
        return self.answer["gives"]


def within(seconds, work, late=NO_ANSWER):
    return Work(work).wait(seconds, late)


# A press with files. The server's own act for it (board_server.team_action, board_shared) says no to a card that is gone, to nobody chosen and to much more. It is asked before a file
# is copied, since what lies in the shared folder stays there. So the act runs twice: first as a trial, which ends where the words would go out, and then for good.

TRIAL = threading.local()  # .on: this thread runs a trial


class WouldGoOut(BaseException):
    """No Exception, so that no code on the way takes it for a failure."""


def words_go_out():
    """Called before the first thing that a send leaves behind (board_team.queue, remember_fyi)."""
    if getattr(TRIAL, "on", False):
        raise WouldGoOut()


def nothing_is_written():
    """Called before a write of the board's store. In a trial it would come from an act that takes no words here, and so no file."""
    if getattr(TRIAL, "on", False):
        raise Refused(409, "Not sent: nobody gets words from here any more, so no file goes out.")


def trial(act):
    """None when the words of this act would go out now. Else what it answers without them, such as that they went out before. Refused as the act refuses."""
    TRIAL.on = True
    try:
        return act()
    except WouldGoOut:
        return None
    finally:
        TRIAL.on = False


class Press:
    """A press on Send that takes files along. When it comes again while it still runs, the second one waits, so nothing is copied twice."""

    def __init__(self):
        self.lock, self.waiting, self.copy, self.files = threading.Lock(), 0, None, None

    def is_over(self):
        return not self.waiting and not (self.copy and self.copy.goes_on())

    def has_copy(self):
        """Whether the copy of a press before, which took too long, still goes on or has ended well. Nobody sent its lines yet."""
        return self.copy is not None and (self.copy.goes_on() or "gives" in self.copy.answer)


# Finding the folder. The person said yes to nothing yet, so only names are read, and MARKER in a folder with the team's name for it.

def places():
    """Where the programs that share folders show them. RIVER_BOARD_FOLDER_PLACES names others, for a folder somewhere else and for the tests."""
    named = os.environ.get("RIVER_BOARD_FOLDER_PLACES")
    if named is not None:
        return [Path(place).expanduser() for place in named.split(os.pathsep) if place]
    home = Path.home()
    if board_platform.windows():
        named = [os.environ.get(name) for name in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")]
        drives = [Path(letter + ":\\") for letter in "DEFGHIJKLMNOPQRSTUVWXYZ"]
        return [home / "Box"] + inside(home, lambda name: name.startswith("OneDrive")) + [Path(place) for place in named if place] + drives
    clouds = inside(home / "Library" / "CloudStorage") + inside(Path("/Volumes")) if sys.platform == "darwin" else []
    return [home / "Box", home / "OneDrive"] + clouds


def inside(folder, wanted=lambda name: not name.startswith(".")):
    """The folders in a folder, links left out."""
    try:
        with os.scandir(folder) as entries:
            return [Path(entry.path) for _, entry in zip(range(PLACE_ENTRIES), entries) if wanted(entry.name) and entry.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def find(name, folder_id):
    """The folder with this name and this id in one of the places, or one level deeper, or None."""
    called = lambda path: unicodedata.normalize("NFC", path.name).casefold() == name.casefold()
    for place in dict.fromkeys(places()):
        first = inside(place)
        for candidate in [place] + first + [deeper for folder in first for deeper in inside(folder)]:
            if called(candidate) and id_of(candidate) == folder_id:
                with contextlib.suppress(OSError, RuntimeError, Refused):
                    return checked_folder(candidate)
    return None


def id_of(path):
    try:
        with Opened(path) as folder:
            return folder.id
    except Refused:
        return None


def checked_folder(path):
    """The real path of a folder that may be the team's, or Refused."""
    try:
        real = board_files.true_folder(Path(path))
    except (OSError, RuntimeError, ValueError):
        raise Refused(409, "There is no such folder on this computer.")
    if board_files.is_too_wide(real):
        raise Refused(409, "This is your home folder, or one that holds it. Choose the shared folder itself.")
    if not board_files.may_be_allowed(real):
        raise Refused(409, "Files are not kept in this folder. Choose the shared folder itself.")
    return real


CHOOSE_ON_MAC = ("on run asked", "activate", "POSIX path of (choose folder with prompt (item 1 of asked))", "end run")
CHOOSE_ON_WINDOWS = ("Add-Type -AssemblyName System.Windows.Forms; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $top = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
                     "$ask = New-Object System.Windows.Forms.FolderBrowserDialog; $ask.Description = $env:RIVER_BOARD_ASKS; if ($ask.ShowDialog($top) -eq 'OK') { [Console]::Write($ask.SelectedPath) }")


def choose_command(words):
    """The program with the computer's own window for choosing a folder, or None. The words are one argument, or stand in the environment: no script holds them."""
    if board_platform.windows():
        shell = Path(os.environ.get("SystemRoot") or "C:\\Windows") / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        return [str(shell), "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", CHOOSE_ON_WINDOWS]
    if sys.platform == "darwin":
        script = shutil.which("osascript")
        return [script] + [part for line in CHOOSE_ON_MAC for part in ("-e", line)] + [words] if script else None
    window = shutil.which("zenity")
    return [window, "--file-selection", "--directory", "--title", words] if window else None


class Folders:
    """The team's folder as this board knows it, and the files in it. `link`: the board's TeamLink. `attachments`: where a file lies that the person chose for a note."""

    def __init__(self, link, trust, attachments):
        self.link, self.trust, self.attachments = link, trust, attachments
        self.offered = {}     # folder id, or "new" -> the path that the page showed last
        self.window = threading.Lock()  # one window for choosing a folder at a time
        self.made = set()     # the pointer lines that a press of the person made, since the start
        link.files_made = self.made
        self.presses, self.presses_lock = {}, threading.Lock()  # the presses that still run, by their ids
        self.went_out = set() # the ids of those that went out, since the start

    # Which folder.

    def of_team(self):
        """(whether the team's server keeps a folder, the folder or None, those before). Each {id, name, link, by, at}, and one before also {until, endedBy}. The server's
        word is checked: another member's board, or a server that somebody else wrote, may have put anything there."""
        with self.link.cache_lock:
            kept = self.link.cache.get("folder")
        if not isinstance(kept, dict):
            return False, None, []
        before = [one for one in map(self.checked, kept.get("before") if isinstance(kept.get("before"), list) else []) if one]
        return True, self.checked(kept.get("now")), before

    @staticmethod
    def checked(folder):
        if not isinstance(folder, dict) or not isinstance(folder.get("id"), str) or not FOLDER_ID.fullmatch(folder["id"]) or not folder_name(folder.get("name")):
            return None
        person = lambda one: str(one["name"])[:100] if isinstance(one, dict) and isinstance(one.get("name"), str) else "An admin"
        ended = {"until": str(folder["until"])[:30], "endedBy": person(folder.get("endedBy"))} if folder.get("until") else {}
        return dict({"id": folder["id"], "name": folder["name"], "link": web_link(folder.get("link")), "by": person(folder.get("by")), "at": str(folder.get("at"))[:30]}, **ended)

    def named(self, folder_id):
        """The team's folder with this id, also one from before."""
        _, now, before = self.of_team()
        return next((one for one in [now] + before if one and one["id"] == folder_id), None)

    def where(self, folder_id):
        """The path that the person said yes to, or None."""
        kept = self.trust.kept["teamFolders"].get(folder_id)
        return kept.get("path") if isinstance(kept, dict) and isinstance(kept.get("path"), str) and os.path.isabs(kept["path"]) else None

    def for_page(self):
        """What GET /api/team says of the folder. No path: a program with the board's token can read it too."""
        known, now, before = self.of_team()
        return {"can": known, "needs": SERVER_NEEDS, "folder": now, "before": before, "mapped": [one["id"] for one in [now] + before if one and self.where(one["id"])],
                "most": FILE_MAX, "show": board_files.show_words(), "month": this_month()}

    def keep(self, folder_id, path):
        with self.link.store.lock:
            self.trust.kept["teamFolders"][folder_id] = {"path": str(path), "at": now_text()}
            self.trust.write()

    # What the page asks for. board_server lets nobody else in.

    def act(self, action, body):
        acts = {"where": self.say_where, "find": self.search, "choose": self.choose, "yes": self.say_yes, "set": self.set_folder, "look": self.look, "open": self.open, "show": self.show, "folder": self.show_folder,
                "going": self.is_going, "fits": self.fits, "remove": self.remove_folder}
        if action not in acts:
            raise Refused(404, "no such address")
        return acts[action](body)

    def known(self, body):
        folder = self.named(body.get("id"))
        if folder is None:
            raise Refused(404, "The team has no such folder any more.")
        return folder

    def say_where(self, body):
        """Where the folders lie on this computer: {places: {id: path}}."""
        _, now, before = self.of_team()
        return {"places": {one["id"]: self.where(one["id"]) for one in [now] + before if one and self.where(one["id"])}}

    def search(self, body):
        folder = self.known(body)
        path = within(LOOK_SECONDS, lambda: find(folder["name"], folder["id"]))
        self.offered[folder["id"]] = str(path) if path else None
        return {"path": self.offered[folder["id"]]}

    def choose(self, body):
        """The computer's own window for choosing a folder, or the path that the person typed where there is none. `new`: for the team's setting, by an admin."""
        folder = None if body.get("new") is True else self.known(body)
        if isinstance(body.get("typed"), str):
            chosen = os.path.expanduser(body["typed"].strip())
        else:
            chosen = self.ask_window("Choose the folder that your team shares" if folder is None else 'Choose the folder "' + folder["name"] + '"')
            if chosen is None:
                return {"typed": True}
        if not chosen:
            return {"path": None}
        if not os.path.isabs(chosen):
            raise Refused(400, "Type the whole path of the folder.")
        path = within(LOOK_SECONDS, lambda: checked_folder(chosen))
        if folder is None:
            if not folder_name(unicodedata.normalize("NFC", path.name)):
                raise Refused(409, "The folder's name is too long, or has signs that not every computer takes. Choose another folder.")
        elif within(LOOK_SECONDS, lambda: id_of(path)) != folder["id"]:
            raise Refused(409, 'This is not the team\'s folder "' + folder["name"] + '", or its file "' + MARKER + '" is not on this computer yet.')
        self.offered[folder["id"] if folder else "new"] = str(path)
        return {"path": str(path), "name": unicodedata.normalize("NFC", path.name)}

    def ask_window(self, words):
        """The path chosen, "" after Cancel, or None when the computer has no such window."""
        command = choose_command(words)
        if command is None:
            return None
        if not self.window.acquire(blocking=False):
            raise Refused(409, "The window for choosing a folder is open already.")
        try:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=CHOOSE_SECONDS, env=dict(os.environ, RIVER_BOARD_ASKS=words))
        except subprocess.TimeoutExpired:
            return ""
        except OSError:
            return None
        finally:
            self.window.release()
        said = done.stdout.decode("utf-8", "replace").strip("\r\n")
        if done.returncode == 0 or (sys.platform == "darwin" and b"-128" in done.stderr) or (sys.platform.startswith("linux") and done.returncode == 1):
            return said
        return None

    def say_yes(self, body):
        """The person's yes to the path they were shown."""
        folder, path = self.known(body), body.get("path")
        if not path or self.offered.get(folder["id"]) != path or within(LOOK_SECONDS, lambda: id_of(path)) != folder["id"]:
            raise Refused(409, "The folder is another one by now. Choose it again.")
        self.keep(folder["id"], path)
        return {"mapped": folder["id"]}

    def set_folder(self, body):
        """An admin gives the team its folder, or changes its link: {path, link}. The folder gets its MARKER now."""
        self.check_admin()
        link, path, now = body.get("link"), body.get("path"), self.of_team()[1]
        if not web_link(link):
            raise Refused(400, "The link on the web begins with https://. Copy it from Box, OneDrive or Google Drive.")
        if path is None and now:
            wanted = {"id": now["id"], "name": now["name"], "link": link}
        else:
            if not path or self.offered.get("new") != path:
                raise Refused(409, "Choose the folder again.")
            wanted = {"id": within(LOOK_SECONDS, lambda: marked(path)), "name": unicodedata.normalize("NFC", Path(path).name), "link": link}
        self.link.ask_hub("POST", "/api/team", {"folder": wanted})
        if path is not None:
            self.keep(wanted["id"], path)
        self.link.read_roster_now()
        return {"folder": wanted}

    def remove_folder(self, _):
        """An admin takes the folder from the team. It and its files stay where they are, and the files sent before still open."""
        self.check_admin()
        self.link.ask_hub("POST", "/api/team", {"folder": None})
        self.link.read_roster_now()
        return {"removed": True}

    def check_admin(self):
        if not self.of_team()[0]:
            raise Refused(409, "The team's server is older than " + SERVER_NEEDS + ": update it first.")
        if not self.link.permissions()["admin"]:
            raise Refused(403, "Only an admin of the team sets the folder.")

    # Files that came.

    def look(self, body):
        """{lines: {line: {name, path, kind, state, ...}}} for pointers as they stand in the words. A line that is none is left out. `state`:
        here       in the folder. `web`: only on the web, so that opening it takes a while. `changed`: it has another size than the one sent. `large`: above FILE_MAX
        missing    not in the folder. `seen`: it was there before
        unmapped   the person has not said where the folder lies (`folder`: its id)
        away       the folder is not there now
        silent     the folder does not answer
        unknown    a folder that this team does not have, now or before, such as that of a team the board has left"""
        lines = body.get("lines")
        if not isinstance(lines, list):
            raise Refused(400, "lines must be a list of texts")
        found = {}
        for line in lines[:LINES_MAX]:
            with contextlib.suppress(Refused):
                found[line] = Pointer(line)
        states = {}
        for folder_id in {pointer.folder for pointer in found.values()}:
            states.update(self.look_into(folder_id, [pointer for pointer in found.values() if pointer.folder == folder_id]))
        return {"lines": states}

    def look_into(self, folder_id, pointers):
        folder, path = self.named(folder_id), self.where(folder_id)
        base = lambda pointer: {"name": pointer.name, "path": (folder["name"] if folder else pointer.shown) + "/" + pointer.month + "/" + pointer.name, "kind": pointer.kind, "folder": folder_id}
        every = lambda state: {pointer.line: dict(base(pointer), state=state) for pointer in pointers}
        if folder is None:
            return every("unknown")
        if path is None:
            return every("unmapped")

        def states():
            answer = {}
            with Opened(path, folder_id) as opened:
                for pointer in pointers:
                    try:
                        info = opened.look(pointer)
                        answer[pointer.line] = dict(base(pointer), state="here", web=is_only_on_the_web(info), changed=info.st_size != pointer.size, large=info.st_size > FILE_MAX)
                    except NotThere:
                        answer[pointer.line] = dict(base(pointer), state="missing", seen=pointer.key in self.trust.kept["teamFiles"])
            return answer
        try:
            answer = within(LOOK_SECONDS, states)
        except Away:
            return every("away")
        except Refused:
            return every("silent")
        self.note_seen([pointer.key for pointer in pointers if answer[pointer.line]["state"] == "here"])
        return answer

    def note_seen(self, keys):
        """Keeps which files were in the folder once, so that the page can say of one that it is there no more."""
        with self.link.store.lock:
            seen = self.trust.kept["teamFiles"]
            if all(key in seen for key in keys):
                return
            seen.update({key: 1 for key in keys if key not in seen})
            for old in list(seen)[:-SEEN_KEPT]:
                del seen[old]
            self.trust.write()

    def pointed(self, body, kinds):
        """(the pointer that the page names, the path of its folder), for a file that may have this button."""
        pointer = Pointer(body.get("line"))
        if pointer.kind not in kinds:
            raise Refused(403, NOT_THIS_KIND)
        if self.named(pointer.folder) is None:
            raise Refused(409, NOT_THE_TEAMS)
        path = self.where(pointer.folder)
        if path is None:
            raise Refused(409, "Show River Board first where the folder lies on your computer.")
        return pointer, path

    def open(self, body):
        """Gives the file to the computer's own program for it. {changed: true} when it is not the one that was sent, and nothing opens until the page asks with `sure`.
        {only: why} for a file that is no plain document: it is shown in its folder, and never opens."""
        pointer, path = self.pointed(body, ("open",))

        def look_and_start():
            with Opened(path, pointer.folder) as folder, folder.file(pointer.month, pointer.name) as (file, _):
                only_shown = board_documents.why_only_shown(file, pointer.name)
                if only_shown:
                    return {"only": only_shown}
                file.seek(0)
                if checksum(file) != pointer.sum and body.get("sure") is not True:
                    return {"changed": True}
                # Reading a large file takes a while. What stands there now has to be the file that was read, and it is started at once.
                with folder.file(pointer.month, pointer.name) as (again, real):
                    if not os.path.samestat(os.fstat(again.fileno()), os.fstat(file.fileno())):
                        raise Refused(409, board_files.CHANGED)
                    return real
        real = within(OPEN_SECONDS, look_and_start, "The file is still on its way from the web. Try again in a moment.")
        if isinstance(real, dict):
            return real
        start(real if self.is_whole(real) else Path(path) / pointer.month / pointer.name)
        return {"opened": True}

    def show(self, body):
        pointer, path = self.pointed(body, ("open", "show"))

        def lies():
            with Opened(path, pointer.folder) as folder, folder.file(pointer.month, pointer.name) as (_, real):
                return real
        real = within(LOOK_SECONDS, lies)
        return board_files.show(Shown(real if self.is_whole(real) else Path(path) / pointer.month / pointer.name))

    @staticmethod
    def is_whole(real):
        """Whether this is a path that another program can open. A drive on Windows without a name of its own gives one without its letter."""
        return real.is_absolute()

    def show_folder(self, body):
        path = self.where(self.known(body)["id"])
        if path is None:
            raise Refused(409, "Show River Board first where the folder lies on your computer.")

        def lies():
            with Opened(path, body["id"]):
                return Path(path)
        return board_files.show(Shown(within(LOOK_SECONDS, lies)))

    # Files that go out.

    def around(self, action, body, by_page, act, sends=SENDS):
        """`act`, one of the server's acts for the team, with the files that the person put on their words (`teamFiles`, [{id, name}]) copied into the folder first. The note
        goes out only once they lie there. Words that go to the person's agent take a copy of the files that the person ticked (`withFiles`)."""
        if action in HANDS_ON and sends is SENDS and body.get("withFiles"):
            if not by_page:
                raise Refused(403, "only the person gives an agent a file, on the board's page")
            files, words = body["files"] if isinstance(body.get("files"), list) else [], {key: value for key, value in body.items() if key != "withFiles"}
            with self.one_press(body) as press_id:
                answer = act(action, words if press_id in self.went_out else dict(words, files=files + self.copies(body["withFiles"], body.get("card"))))
                self.went_out.add(press_id)
                return answer
        if action not in sends:
            return act(action, body)
        if isinstance(body.get("text"), str):
            body = dict(body, text=plain(body["text"]))
        if not body.get("teamFiles"):
            return act(action, body)
        if not by_page or action in ("send-item", "create"):
            raise Refused(403, "only the person puts a file on a note, on the board's page")
        with_lines = lambda lines: dict({key: value for key, value in body.items() if key not in ("teamFiles", "filesFor")}, text=str(body.get("text") or "").rstrip() + "\n\n" + "\n".join(lines))
        with self.one_press(body) as press_id:
            answer = trial(lambda: act(action, with_lines(self.like_lines(body["teamFiles"]))))
            if answer is None:
                lines = self.put(body["teamFiles"], body, press_id)
                self.check_team(body)  # a large file takes minutes, and the board may be on another team by now
                self.made.update(lines)
                answer = act(action, with_lines(lines))
            self.went_out.add(press_id)
            return answer

    @contextlib.contextmanager
    def one_press(self, body):
        """Lets a press with the same id wait until the one before it has ended. Gives the id."""
        press_id = next((body[key].lower() for key in ("clientId", "press") if self.link.is_press(body.get(key))), None) or secrets.token_hex(12)
        with self.presses_lock:
            self.presses = {key: press for key, press in self.presses.items() if not press.is_over() or press.has_copy()}
            press = self.presses.setdefault(press_id, Press())
            press.waiting += 1
        try:
            with press.lock:
                yield press_id
        finally:
            with self.presses_lock:
                press.waiting -= 1

    def is_going(self, body):
        """Whether a press still runs, or went out: {press} -> {going, sent}. The page asks before it takes a file off words that came back into their box."""
        press_id = str(body.get("press")).lower()
        with self.presses_lock:
            press = self.presses.get(press_id)
            return {"going": press is not None and not press.is_over(), "sent": press_id in self.went_out}

    def like_lines(self, files):
        """Lines as long as those that the files will get, for the trial."""
        folder, named = self.of_team()[1] or {"name": "", "id": "0" * 16}, [file for file in files if isinstance(file, dict)] if isinstance(files, list) else []
        return [pointer_line(folder["name"], this_month(), safe_name(str(file.get("name"))), FILE_MAX, folder["id"], "0" * 16) for file in named[:FILES_MAX]]

    def check_team(self, body):
        """The page says for which team and which folder the person added the files (`filesFor`, {team, folder}), since both can change under an open page."""
        meant = body.get("filesFor")
        if not isinstance(meant, dict) or meant.get("team") != self.link.team_key():
            raise Refused(409, "Not sent: the files were added while the board was on another team. Look at whom the words go to, and add the files again.")

    def copies(self, lines, card_id):
        """The files of these pointers as attachments of this board, which is how an agent gets any file. It hears nothing of the folder. A pointer counts only when it stands in what a
        colleague wrote on this card, and the file only when it is the one that was sent."""
        if not isinstance(lines, list) or len(lines) > FILES_MAX:
            raise Refused(400, "withFiles is a list of at most " + str(FILES_MAX) + " lines")
        with self.link.store.lock:
            theirs = {line for doc in self.link.store.docs["talk"].values() if doc["data"].get("stream") == card_id and doc["data"].get("who") == "team" for line in str(doc["data"].get("text")).split("\n")}
        pointers = []
        for line in lines:
            pointer, path = self.pointed({"line": line}, ("open", "show"))
            if line not in theirs:
                raise Refused(404, "No colleague sent this file on this card.")
            pointers.append((pointer, path))
        return [within(OPEN_SECONDS, lambda pointer=pointer, path=path: self.copy_out(pointer, path), "Not sent: " + pointer.name + " is still on its way from the web. Try again in a moment.") for pointer, path in pointers]

    def copy_out(self, pointer, path):
        ending = {"jpeg": "jpg"}.get(board_documents.ending_of(pointer.name), board_documents.ending_of(pointer.name))
        file_id = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(20)) + ("." + ending if re.fullmatch(r"[a-z0-9]{1,8}", ending) else "")
        with Opened(path, pointer.folder) as folder, folder.file(pointer.month, pointer.name) as (file, _):
            if os.fstat(file.fileno()).st_size > FILE_MAX or checksum(file) != pointer.sum:
                raise Refused(409, "Not sent: " + pointer.name + " is not the file that was sent any more. Send the note without that file.")
            file.seek(0)
            self.attachments.mkdir(exist_ok=True)
            temporary, copied = self.attachments / (file_id + ".tmp"), hashlib.sha256()
            with open(temporary, "xb") as target:
                for piece in iter(lambda: file.read(1 << 20), b""):
                    target.write(piece)
                    copied.update(piece)
            if copied.hexdigest()[:16] != pointer.sum:
                temporary.unlink()
                raise Refused(409, board_files.CHANGED)
            board_platform.replace(temporary, self.attachments / file_id)
        return {"id": file_id, "name": pointer.name, "type": mimetypes.guess_type(pointer.name)[0] or "application/octet-stream", "size": pointer.size}

    def put(self, files, body, press_id=None):
        """Copies the files, and gives a pointer for each. All that can be refused is refused before the first copy."""
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise Refused(400, "Write a line with the file.")
        self.link.require_link()
        self.check_team(body)
        folder = self.of_team()[1]
        if folder is None:
            raise Refused(409, "Your team has no folder for files.")
        if body["filesFor"].get("folder") != folder["id"]:
            raise Refused(409, 'Not sent: your team\'s folder for files is "' + folder["name"] + '" now. Anyone who can open that one could open the files. Send again if that is right.')
        path = self.where(folder["id"])
        if path is None:
            raise Refused(409, "Show River Board first where the folder lies on your computer.")
        chosen = self.chosen(files)
        if len(text) + 400 * len(chosen) > TEXT_ROOM:
            raise Refused(400, "The note is too long to take files along. Make it shorter.")
        self.link.refuse_secret([text] + [name for _, name in chosen], body)
        press = self.presses.get(press_id) or Press()
        files = (path, folder["id"], chosen)
        if not (press.has_copy() and press.files == files):
            press.copy, press.files = Work(lambda: self.copy_all(path, folder, chosen)), files
        lines = press.copy.wait(COPY_SECONDS, "The folder takes too long. The note did not go out.")
        press.copy = None  # its lines are taken
        return lines

    def chosen(self, files):
        """[(the path of the person's file, the name it gets)], or Refused."""
        if not isinstance(files, list) or len(files) > FILES_MAX:
            raise Refused(400, "A note takes at most " + str(FILES_MAX) + " files.")
        return [self.one_chosen(file) for file in files]

    def one_chosen(self, file):
        if not isinstance(file, dict) or not isinstance(file.get("id"), str) or not re.fullmatch(r"[a-z0-9]{20}(\.[a-z0-9]{1,8})?", file["id"]) or not isinstance(file.get("name"), str):
            raise Refused(400, "teamFiles is a list of {id, name}")
        path, name = self.attachments / file["id"], safe_name(file["name"])
        try:
            info = os.lstat(path)
            with open(path, "rb") as source:
                start = source.read(16)
        except OSError:
            raise Refused(409, "Not sent: " + file["name"][:100] + " is not on the board any more. Add it again.")
        if not stat.S_ISREG(info.st_mode) or info.st_size > FILE_MAX:
            raise Refused(413, "Not sent: " + name + " is larger than 100 MB. Put it into the folder yourself, and write its name in the note.")
        if is_program(name) or start.startswith(board_documents.PROGRAM_BYTES):
            raise Refused(409, "Not sent: " + name + " is a program, a script or a shortcut, and those cannot be sent.")
        if holds_secret(file["name"]) or holds_secret(name):
            raise Refused(409, "Not sent: the name " + name + " says that the file may hold a secret.")
        return path, name

    def fits(self, body):
        """For the files in a box that goes to colleagues, {files: [{id, name}]}: why one cannot be sent, {whys: {id: sentence}}. The page asks as soon as they are chosen."""
        whys = {}
        for file in body["files"][:LINES_MAX] if isinstance(body.get("files"), list) else []:
            try:
                self.one_chosen(file)
            except Refused as refusal:
                if refusal.status != 400:
                    why = str(refusal).replace("Not sent: ", "", 1)
                    whys[file["id"]] = why[0].upper() + why[1:] if why.startswith("the name ") else why
        return {"whys": whys}

    @staticmethod
    def copy_all(path, folder, chosen):
        try:
            with Opened(path, folder["id"]) as opened:
                free = shutil.disk_usage(path).free
                if 0 < free < sum(os.path.getsize(source) for source, _ in chosen) + (1 << 20):
                    raise Refused(507, "Not sent: there is no room for the file on the disk of the folder.")
                return [copy_in(opened, folder, source, name) for source, name in chosen]
        except Away:
            raise Refused(409, "Not sent: the folder is not on this computer now. Is Box, or what your team uses, running?")
        except OSError as error:
            raise Refused(500, "Not sent: the file could not be written into the folder (" + str(error.strerror or error) + "). A part of it may lie there.")


class Shown:
    """What board_files.show asks of a file."""

    def __init__(self, real):
        self.real = real


def marked(path):
    """The id of the folder at this path, which gets a MARKER when it has none."""
    with Opened(path) as folder:
        if folder.id:
            return folder.id
        folder_id = secrets.token_hex(8)
        folder.write_marker(folder_id)
        return folder_id


def copy_in(opened, folder, source, name):
    """Copies one file into this month's folder, and gives its pointer. One that lies there with the same name and the same content is used as it is."""
    month, size = this_month(), os.path.getsize(source)
    with open(source, "rb") as file:
        content = checksum(file)
    there, number = {name.casefold() for name in opened.names(month)}, 1  # another computer's disk may not tell upper from lower case
    while True:
        called = numbered(name, number)
        number += 1
        line = pointer_line(folder["name"], month, called, size, folder["id"], content)
        Pointer(line)  # every board can read it, before the file is there
        if called.casefold() in there:
            if is_same(opened, month, called, size, content):
                return line
            continue
        try:
            target = opened.new_file(month, called)
        except FileExistsError:
            continue
        written = hashlib.sha256()
        with target, open(source, "rb") as file:
            for piece in iter(lambda: file.read(1 << 20), b""):
                target.write(piece)
                written.update(piece)
            target.flush()
            os.fsync(target.fileno())
        if written.hexdigest()[:16] != content:
            raise OSError("the file changed while it was copied")
        return line


def is_same(opened, month, name, size, content):
    try:
        with opened.file(month, name) as (file, _):
            return os.fstat(file.fileno()).st_size == size and checksum(file) == content
    except Refused:
        return False


def start(path):
    """Opens a document with the computer's own program for it. The path is one argument, and no shell reads it."""
    path = str(path)
    if not os.path.isabs(path):
        raise Refused(409, "It cannot be opened from here.")
    if board_platform.windows():
        try:
            os.startfile(path)
        except OSError:
            raise Refused(409, "This computer has no program for this file. Show it in its folder instead.")
        return
    program = shutil.which("open" if sys.platform == "darwin" else "xdg-open")
    if not program:
        raise Refused(409, "This computer has no program that opens files.")
    try:
        process = subprocess.Popen([program, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if process.wait(board_files.SHOW_SECONDS) != 0:
            raise Refused(409, "This computer has no program for this file. Show it in its folder instead.")
    except subprocess.TimeoutExpired:
        threading.Thread(target=process.wait, daemon=True).start()
    except OSError:
        raise Refused(500, "The file could not be opened.")


def this_month():
    return datetime.now().strftime("%Y-%m")


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
