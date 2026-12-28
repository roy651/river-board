"""Tests for board_platform.py and the Windows paths of board.py, on any system. Standard library only.

These tests need no Windows machine (tests/windows does). Each Windows test sets os.name to "nt" for the call under test only,
and puts small stand-ins where the module reaches Windows: a fake msvcrt in sys.modules, and fakes for its
kernel32() and last_error() functions.

Run from the tests folder:
  python3 -m unittest test_platform
"""

import contextlib
import http.client
import os
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
sys.path.insert(0, str(SKILL))
import agent_bob  # noqa: E402
import board  # noqa: E402
import board_init  # noqa: E402
import board_platform  # noqa: E402
import board_server  # noqa: E402

ERROR_INVALID_PARAMETER = 87


class FakeKernel32:
    """Stands in for kernel32. Knows a few processes, pid -> (exit code, parent pid, image name), and remembers what it
    was asked."""

    def __init__(self, processes, denied=()):
        self.processes = processes
        self.denied = set(denied)
        self.opened, self.closed = [], []
        self.error = 0

    def OpenProcess(self, access, inherit, pid):
        self.opened.append(pid)
        if pid in self.denied:
            self.error = board_platform.ERROR_ACCESS_DENIED
            return None
        if pid not in self.processes:
            self.error = ERROR_INVALID_PARAMETER
            return None
        return 1000 + pid

    def GetExitCodeProcess(self, handle, code):
        code.value = self.processes[handle - 1000][0]
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1

    def CreateToolhelp32Snapshot(self, flags, pid):
        self.listing = iter(sorted(self.processes.items()))
        return 7

    def Process32FirstW(self, snapshot, entry):
        return self.Process32NextW(snapshot, entry)

    def Process32NextW(self, snapshot, entry):
        found = next(self.listing, None)
        if found is None:
            return 0
        entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile = found[0], found[1][1], found[1][2]
        return 1


@contextlib.contextmanager
def on_windows(kernel=None):
    """os.name is "nt", and kernel32 is the given fake, for the length of the block."""
    kernel = kernel or FakeKernel32({})
    with mock.patch.object(os, "name", "nt"), \
            mock.patch.object(board_platform, "kernel32", lambda: kernel), \
            mock.patch.object(board_platform, "last_error", lambda: kernel.error):
        yield kernel


def fake_msvcrt(locking):
    return types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=locking)


class WindowsTest(unittest.TestCase):
    def test_alive_never_calls_os_kill_and_checks_the_first_pid(self):
        running = board_platform.STILL_ACTIVE
        with on_windows(FakeKernel32({11: (running, 1, "bash.exe"), 12: (running, 1, "claude.exe")})) as kernel, \
                mock.patch.object(os, "kill", side_effect=AssertionError("os.kill on Windows")) as kill:
            self.assertTrue(board.alive([11, 12]))
            self.assertEqual(kernel.opened, [11, 12])
        kill.assert_not_called()

    def test_alive_is_false_when_the_shell_is_gone(self):
        # The shell is the first pid. On POSIX the getppid() test catches it, on Windows only the query does.
        with on_windows(FakeKernel32({12: (board_platform.STILL_ACTIVE, 1, "claude.exe")})), mock.patch.object(os, "kill") as kill:
            self.assertFalse(board.alive([11, 12]))
        kill.assert_not_called()

    def test_process_alive(self):
        kernel = FakeKernel32({21: (board_platform.STILL_ACTIVE, 1, "a.exe"), 22: (0, 1, "b.exe")}, denied=[23])
        with on_windows(kernel):
            self.assertTrue(board_platform.process_alive(21))
            self.assertFalse(board_platform.process_alive(22), "a process that exited counts as running")
            self.assertTrue(board_platform.process_alive(23), "a process of another user counts as gone")
            self.assertFalse(board_platform.process_alive(24))
        self.assertEqual(kernel.closed, [1021, 1022])

    def ancestors(self, processes, pid=100):
        with on_windows(FakeKernel32({number: (0, parent, image) for number, (parent, image) in processes.items()})) as kernel:
            found = board_platform.watched_ancestors(pid)
        self.assertEqual(kernel.closed, [7], "the snapshot was not closed")
        return found

    def test_watched_ancestors_reach_the_session_under_git_bash(self):
        # The waiter, the stub bash that waits for it, the bash that ran the command, Claude Code, its terminal.
        tree = {100: (90, "python.exe"), 90: (80, "bash.exe"), 80: (70, "bash.exe"), 70: (60, "claude.exe"), 60: (1, "WindowsTerminal.exe")}
        self.assertEqual(self.ancestors(tree), [90, 80, 70])

    def test_watched_ancestors_pass_the_launcher_and_a_venv_python(self):
        tree = {100: (95, "python.exe"), 95: (90, "py.exe"), 90: (85, "Python.EXE"), 85: (70, "sh.exe"), 70: (1, "node.exe")}
        self.assertEqual(self.ancestors(tree), [95, 90, 85, 70])

    def test_watched_ancestors_stop_at_a_parent_that_is_gone(self):
        self.assertEqual(self.ancestors({100: (90, "python.exe"), 90: (85, "bash.exe")}), [90])

    def test_watched_ancestors_stop_at_a_cycle(self):
        tree = {100: (90, "python.exe"), 90: (80, "bash.exe"), 80: (90, "bash.exe")}
        self.assertEqual(self.ancestors(tree), [90, 80])

    def test_watched_ancestors_fall_back_to_the_parent(self):
        self.assertEqual(self.ancestors({}), [os.getppid()])

    def test_watched_processes_on_windows_use_the_ancestors(self):
        with on_windows(), mock.patch.object(board_platform, "watched_ancestors", return_value=[5, 6]) as ancestors, \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("ps on Windows")):
            self.assertEqual(board.watched_processes(), [5, 6])
        ancestors.assert_called_once_with(os.getpid())

    def test_lock_exclusive_is_false_when_another_process_holds_it(self):
        def held(fd, mode, length):
            raise OSError(13, "Permission denied")
        with tempfile.TemporaryFile() as file, on_windows(), mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt(held)}):
            self.assertFalse(board_platform.lock_exclusive(file))

    def test_lock_and_unlock_take_and_free_the_first_byte(self):
        calls = []
        with tempfile.TemporaryFile() as file, on_windows(), \
                mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt(lambda *args: calls.append(args))}):
            file.write(b"abc")
            self.assertTrue(board_platform.lock_exclusive(file))
            file.seek(2)
            board_platform.unlock(file)
            self.assertEqual(calls, [(file.fileno(), 2, 1), (file.fileno(), 0, 1)])

    def test_spawn_detached_passes_the_creation_flags(self):
        with on_windows(), mock.patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, create=True), \
                mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                mock.patch.object(subprocess, "DETACHED_PROCESS", 0x8, create=True), \
                mock.patch.object(subprocess, "Popen") as popen:
            board_platform.spawn_detached(["python", "board_server.py"], "log")
        arguments = popen.call_args.kwargs
        self.assertEqual(arguments["creationflags"], 0x08000200, "not CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW alone")
        self.assertTrue(arguments["close_fds"])
        self.assertNotIn("start_new_session", arguments)
        self.assertEqual((arguments["stdout"], arguments["stderr"]), ("log", "log"))

    def test_replace_retries_on_permission_error(self):
        with on_windows(), mock.patch.object(os, "replace", side_effect=[PermissionError, PermissionError, None]) as replace, \
                mock.patch.object(board_platform.time, "sleep") as sleep:
            board_platform.replace("a.tmp", "a")
        self.assertEqual(replace.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_replace_gives_up_after_its_tries(self):
        with on_windows(), mock.patch.object(os, "replace", side_effect=PermissionError) as replace, \
                mock.patch.object(board_platform.time, "sleep"):
            with self.assertRaises(PermissionError):
                board_platform.replace("a.tmp", "a")
        self.assertEqual(replace.call_count, board_platform.REPLACE_TRIES)

    def test_terminate_uses_taskkill(self):
        kernel = FakeKernel32({41: (board_platform.STILL_ACTIVE, 1, "python.exe")})
        with on_windows(kernel), mock.patch.object(subprocess, "run") as run, mock.patch.object(os, "kill") as kill:
            board_platform.terminate(41)
        run.assert_called_once_with(["taskkill", "/PID", "41", "/F"], capture_output=True)
        kill.assert_not_called()

    def test_terminate_leaves_a_pid_that_names_no_process(self):
        with on_windows(), mock.patch.object(subprocess, "run") as run:
            board_platform.terminate(42)
        run.assert_not_called()

    def test_utf8_console(self):
        streams, given = (mock.Mock(), mock.Mock()), mock.Mock()
        with on_windows(), mock.patch.object(sys, "stdout", streams[0]), mock.patch.object(sys, "stderr", streams[1]), mock.patch.object(sys, "stdin", given):
            board_platform.utf8_console()
        given.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")
        for stream in streams:
            stream.reconfigure.assert_called_once_with(encoding="utf-8")
        with mock.patch.object(os, "name", "posix"), mock.patch.object(sys, "stdout", streams[0]):
            board_platform.utf8_console()
        self.assertEqual(streams[0].reconfigure.call_count, 1, "the console was changed on POSIX")

    def test_main_sets_the_console_first(self):
        with mock.patch.object(board.board_platform, "utf8_console", side_effect=SystemExit("set")) as console, \
                mock.patch.object(board, "parse_arguments", side_effect=AssertionError("arguments read first")):
            with self.assertRaises(SystemExit):
                board.main()
        console.assert_called_once_with()

    def test_server_does_not_reuse_a_listened_port(self):
        with on_windows():
            server = board_server.BoardHTTPServer(("127.0.0.1", 0), board_server.Handler)
        with server:
            self.assertEqual(server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0)
        with mock.patch.object(os, "name", "posix"):
            server = board_server.BoardHTTPServer(("127.0.0.1", 0), board_server.Handler)
        with server:
            self.assertNotEqual(server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0)

    def test_open_in_browser_off_macos(self):
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(board_platform.webbrowser, "open") as browser, \
                mock.patch.object(subprocess, "run") as run:
            board_platform.open_in_browser("http://127.0.0.1:1/")
        browser.assert_called_once_with("http://127.0.0.1:1/")
        run.assert_not_called()

    def test_meters_setup_is_not_supported(self):
        project = Path(tempfile.mkdtemp(prefix="board-test-"))
        for undo in (False, True):
            with on_windows(), mock.patch.object(board, "read_settings") as read_settings:
                with self.assertRaises(SystemExit) as stop:
                    board.meters_setup(project, undo, True)
            self.assertEqual(str(stop.exception.code), "The board's meters are not available on Windows in this version. Everything else works without them.")
            read_settings.assert_not_called()


class AskToStopTest(unittest.TestCase):
    """What a stop request's failure means. A server that is gone needs no stop from outside."""

    def asked(self, **outcome):
        server = {"port": 1, "token": "t", "pid": 51}
        with mock.patch.object(board, "request", **outcome):
            return board.ask_to_stop(server)

    def test_answers(self):
        self.assertIs(self.asked(return_value=(200, {})), True)
        self.assertIs(self.asked(return_value=(409, {})), False)
        self.assertIsNone(self.asked(return_value=(404, {})))

    def test_a_server_that_is_gone_counts_as_stopped(self):
        self.assertIs(self.asked(side_effect=ConnectionRefusedError), True)
        self.assertIs(self.asked(side_effect=http.client.RemoteDisconnected("closed")), True)
        self.assertIs(self.asked(side_effect=ConnectionResetError), True)

    def test_a_server_that_does_not_answer_in_time_is_not_stopped(self):
        self.assertIsNone(self.asked(side_effect=TimeoutError))

    def test_nothing_listening_on_the_port(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.assertIs(board.ask_to_stop({"port": port, "token": "t", "pid": 51}), True)


class PosixTest(unittest.TestCase):
    """The POSIX branches keep today's calls."""

    def test_spawn_detached_starts_a_new_session(self):
        with mock.patch.object(os, "name", "posix"), mock.patch.object(subprocess, "Popen") as popen:
            board_platform.spawn_detached(["python3", "board_server.py"], "log")
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.assertNotIn("creationflags", popen.call_args.kwargs)

    def test_replace_does_not_retry(self):
        with mock.patch.object(os, "name", "posix"), mock.patch.object(os, "replace", side_effect=PermissionError) as replace:
            with self.assertRaises(PermissionError):
                board_platform.replace("a.tmp", "a")
        self.assertEqual(replace.call_count, 1)

    def test_process_alive_and_parent_of(self):
        if os.name != "posix":
            self.skipTest("POSIX only")
        self.assertTrue(board_platform.process_alive(os.getpid()))
        self.assertEqual(board_platform.parent_of(os.getpid()), os.getppid())
        ended = subprocess.Popen([sys.executable, "-c", "pass"])
        ended.wait()
        self.assertFalse(board_platform.process_alive(ended.pid))


# Imports every module of River Board without those that Python has on POSIX only, as on Windows.
WITHOUT_POSIX = """
import importlib, pathlib, sys

MISSING = {"fcntl", "termios", "tty", "pty", "pwd", "grp", "resource"}

class Without:
    def find_spec(self, name, path=None, target=None):
        if name in MISSING:
            raise ModuleNotFoundError("No module named '" + name + "'")
        return None

for name in MISSING:
    sys.modules.pop(name, None)
sys.meta_path.insert(0, Without())
sys.path.insert(0, sys.argv[1])
names = sorted(path.stem for path in pathlib.Path(sys.argv[1]).glob("*.py"))
for name in names:
    importlib.import_module(name)
print(len(names), "imported", *(MISSING & set(sys.modules)))
"""


class ImportTest(unittest.TestCase):
    def test_every_module_imports_without_what_only_posix_has(self):
        result = subprocess.run([sys.executable, "-c", WITHOUT_POSIX, str(SKILL)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(len(list(SKILL.glob("*.py")))) + " imported")


class HeldTest(unittest.TestCase):
    """A rename or a removal while another program has a file open."""

    def refused(self, times, winerror=32):
        def step():
            self.tries += 1
            if self.tries <= times:
                error = PermissionError(13, "in use")
                error.winerror = winerror
                raise error
            return "done"
        self.tries = 0
        return step

    def test_it_is_tried_again_on_windows_only_and_with_an_end(self):
        with on_windows(), mock.patch.object(board_platform.time, "sleep"):
            self.assertEqual(board_platform.patiently(self.refused(3)), "done")
            with self.assertRaises(PermissionError):
                board_platform.patiently(self.refused(3, winerror=1))
            self.assertEqual(self.tries, 1)
            with mock.patch.object(board_platform, "HELD_SECONDS", 0), self.assertRaises(PermissionError):
                board_platform.patiently(self.refused(1000000))
        with mock.patch.object(os, "name", "posix"), self.assertRaises(PermissionError):
            board_platform.patiently(self.refused(1))
        self.assertEqual(self.tries, 1)


class CommandsTest(unittest.TestCase):
    """The commands River Board writes into Bob's hooks and tells people, on Windows."""

    PYTHON = "C:\\Program Files\\Python\\python.exe"
    HOOKS = "C:\\Users\\Avery Smith\\app\\skills\\board\\board_hooks.py"

    def setUp(self):
        running = mock.patch.object(sys, "executable", self.PYTHON)
        running.start()
        self.addCleanup(running.stop)

    def test_bobs_hook_names_the_python_that_runs(self):
        with on_windows():
            command = agent_bob.hook_command(self.HOOKS, "stop")
        self.assertEqual(command, '"C:/Program Files/Python/python.exe" "C:/Users/Avery Smith/app/skills/board/board_hooks.py" stop --agent bob')
        self.assertEqual(board_init.COPY_NAMED.search(command).group(1), "C:/Users/Avery Smith/app")

    def test_another_python_that_is_there_will_do(self):
        there = Path(__file__).as_posix()
        with on_windows():
            other = agent_bob.hook_command(self.HOOKS, "stop").replace("C:/Program Files/Python/python.exe", there)
            self.assertTrue(agent_bob.runs_copy(other, self.HOOKS, "stop"))
            self.assertFalse(agent_bob.runs_copy(other.replace("test_platform", "gone"), self.HOOKS, "stop"))
            self.assertFalse(agent_bob.runs_copy(other, self.HOOKS, "start"))
            self.assertFalse(agent_bob.runs_copy(None, self.HOOKS, "stop"))
        with mock.patch.object(os, "name", "posix"):
            self.assertTrue(agent_bob.runs_copy('python3 "/a/board_hooks.py" stop --agent bob', "/a/board_hooks.py", "stop"))
            self.assertFalse(agent_bob.runs_copy('python "/a/board_hooks.py" stop --agent bob', "/a/board_hooks.py", "stop"))

    def test_what_starts_python_in_the_shell(self):
        here, elsewhere = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        for places, name in (({"python3": elsewhere, "python": here}, "python"), ({"python": elsewhere, "py": elsewhere}, "py"), ({"python": elsewhere}, "python"), ({}, "python")):
            which = lambda name: str(places[name] / (name + ".exe")) if name in places else None
            with self.subTest(name), mock.patch.object(sys, "executable", str(here / "python.exe")), mock.patch.object(board_platform.shutil, "which", which), on_windows():
                self.assertEqual(board_platform.python_name(), name)

    def test_words_are_quoted_for_powershell_and_git_bash(self):
        words = {"--project": "--project", "a b": '"a b"', "Avery O'Brien": '"Avery O\'Brien"', "$HOME x": "'$HOME x'", "C:\\x": '"C:\\x"'}
        with on_windows():
            self.assertEqual({word: board_platform.typed(word) for word in words}, words)
            self.assertEqual(board_platform.typed(PureWindowsPath("C:\\Users\\Avery O'Brien\\board.py")), '"C:/Users/Avery O\'Brien/board.py"')
        with mock.patch.object(os, "name", "posix"):
            self.assertEqual(board_platform.typed("Avery O'Brien"), "'Avery O'\"'\"'Brien'")

    def test_a_hook_that_an_earlier_version_wrote_names_its_copy(self):
        found = board_init.COPY_NAMED.search('python3 "' + self.HOOKS.replace("\\", "\\\\") + '" stop --agent bob')
        self.assertEqual(board_platform.path_in_hook(found.group(1)), "C:\\Users\\Avery Smith\\app")


if __name__ == "__main__":
    unittest.main()
