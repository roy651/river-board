"""A look at the installer's question on the two kinds of terminal a Git Bash has on Windows: a console (Windows Terminal, VS Code), through
pywinpty, and a pty of MSYS (Git Bash's own window, mintty), through MSYS2's `script`."""
import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bob import SCRIPT, Machine, git_bash  # noqa: E402

LINE = 'cat "' + SCRIPT.as_posix() + '" | sh -s -- --no-open'


def left(machine):
    return (machine.home / ".river-board" / "app").exists()


def console(answer):
    import winpty
    machine = Machine()
    env = dict(machine.environment())
    process = winpty.PtyProcess.spawn([str(git_bash()), "-c", LINE], cwd=str(machine.project), env=env, dimensions=(50, 200))
    screen, end, answered = "", time.monotonic() + 120, False
    parts = []

    def read():
        try:
            while True:
                parts.append(process.read(1024))
        except EOFError:
            pass
    threading.Thread(target=read, daemon=True).start()
    while time.monotonic() < end and process.isalive():
        screen = "".join(parts)
        if "[Y/n]" in screen and not answered:
            process.write(answer)
            answered = True
        time.sleep(0.2)
    time.sleep(1)
    print("=== console,", repr(answer), "alive", process.isalive(), "exit", process.exitstatus, "installed", left(machine), "\n" + "".join(parts)[-3500:], flush=True)
    process.close(force=True)
    machine.close()


def tail(path):
    return path.read_bytes().decode("utf-8", "replace")[-3500:] if path.exists() else "nothing"


def msys(answer):
    """MSYS2's `script` with MSYS2's own sh: a pty of the kind mintty has."""
    machine = Machine()
    env = machine.environment()
    env = dict(env, PATH="C:\\msys64\\usr\\bin" + os.pathsep + env["PATH"], SHELL="/usr/bin/bash", MSYSTEM="MINGW64")
    line = "tty; uname -s; (: </dev/tty) && echo it opens; " + LINE
    process = subprocess.Popen(["C:/msys64/usr/bin/script.exe", "-qefc", line, "/dev/null"], cwd=machine.project, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    parts = []
    threading.Thread(target=lambda: [parts.append(part) for part in iter(lambda: process.stdout.read1(1024), b"")], daemon=True).start()
    end, answered = time.monotonic() + 90, False
    while time.monotonic() < end and process.poll() is None:
        if b"[Y/n]" in b"".join(parts) and not answered:
            process.stdin.write(answer.encode())
            process.stdin.flush()
            answered = True
        time.sleep(0.2)
    print("=== msys pty,", repr(answer), "exit", process.poll(), "installed", left(machine), "\n" + b"".join(parts).decode("utf-8", "replace")[-3500:], flush=True)
    process.kill()
    machine.close()


def mintty(answer):
    """Git Bash's own window. The keys come as messages to the window."""
    machine = Machine()
    log = machine.root / "window.log"
    inner = machine.root / "inner.sh"
    inner.write_text("cd \"$1\"; tty; uname -s; (: </dev/tty) && echo it opens; type -a git python sh\n" + LINE + "\necho \"exit $?\"\nsleep 3\n", newline="\n")
    program = git_bash().parent.parent / "usr" / "bin" / "mintty.exe"
    env = machine.environment()
    root = program.parents[2]
    env["MSYSTEM"] = "UCRT64" if (root / "ucrt64").is_dir() else "MINGW64"
    env["PATH"] = os.pathsep.join([str(program.parent), str(root / "cmd"), env["PATH"]])
    process = subprocess.Popen([str(program), "-o", "ConPTY=off", "--log", log.as_posix(), "-e", "/usr/bin/bash", "--login", inner.as_posix(), machine.project.as_posix()], cwd=machine.project, env=env)
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    end, answered = time.monotonic() + 90, False
    while time.monotonic() < end and "\nexit " not in tail(log).replace("\r", ""):   # mintty goes on in a process of its own
        if "What you write on a card" in tail(log) and not answered:  # the log gets whole lines, so the question is not in it yet
            time.sleep(4)
            window = user32.FindWindowW("mintty", None)
            print("window", window)
            for letter in answer:
                user32.PostMessageW(window, 0x102, ord(letter), 0)
            answered = True
        time.sleep(0.3)
    print("=== mintty,", repr(answer), "installed", left(machine), "\n" + tail(log), flush=True)
    subprocess.run(["taskkill", "/IM", "mintty.exe", "/T", "/F"], capture_output=True)
    machine.close()


for look in (mintty,):
    for answer in ("n\r", "\r", "\x03", "\x03\r"):
        try:
            look(answer)
        except Exception as error:
            print("===", look.__name__, repr(answer), "broke:", type(error).__name__, error, flush=True)
