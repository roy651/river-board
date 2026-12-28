"""A look at the installer's question on the two kinds of terminal a Git Bash has on Windows: a console (Windows Terminal, VS Code), through
pywinpty, and a pty of MSYS (Git Bash's own window, mintty), through MSYS2's `script`."""
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from test_windows_bob import SCRIPT, Machine, git_bash  # noqa: E402

LINE = 'cat "' + SCRIPT.as_posix() + '" | sh -s -- --no-open'


def left(machine):
    return (machine.home / ".river-board" / "app").exists()


def console(answer):
    import winpty
    machine = Machine()
    env = dict(machine.environment())
    process = winpty.PtyProcess.spawn([str(git_bash()), "-c", LINE], cwd=str(machine.project), env=env, dimensions=(50, 200))
    screen, end, answered = "", time.monotonic() + 120, False
    import threading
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


def msys(answer):
    machine = Machine()
    env = machine.environment()
    script = "C:/msys64/usr/bin/script.exe"
    inner = "'" + git_bash().as_posix() + "' -c '" + LINE + "'"
    process = subprocess.Popen([script, "-qefc", LINE, "/dev/null"], cwd=machine.project, env=dict(env, PATH=env["PATH"] + os.pathsep + "C:\\msys64\\usr\\bin", SHELL="/usr/bin/bash"),
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    import threading
    parts = []
    threading.Thread(target=lambda: [parts.append(part) for part in iter(lambda: process.stdout.read1(1024), b"")], daemon=True).start()
    end, answered = time.monotonic() + 120, False
    while time.monotonic() < end and process.poll() is None:
        if b"[Y/n]" in b"".join(parts) and not answered:
            process.stdin.write(answer.encode())
            process.stdin.flush()
            answered = True
        time.sleep(0.2)
    print("=== msys pty,", repr(answer), "exit", process.poll(), "installed", left(machine), "\n" + b"".join(parts).decode("utf-8", "replace")[-3500:], flush=True)
    process.kill()
    machine.close()


for look in (console, msys):
    for answer in ("n\r", "\r", "\x03"):
        try:
            look(answer)
        except Exception as error:
            print("===", look.__name__, repr(answer), "broke:", type(error).__name__, error, flush=True)
