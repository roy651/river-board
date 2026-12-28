"""Tests for board_platform.py and the Windows paths of board.py, on any system. Standard library only.

There is no Windows machine behind these tests. Each Windows test sets os.name to "nt" for the call under test only,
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
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
sys.path.insert(0, str(SKILL))
import board  # noqa: E402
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


# Imports the three modules with fcntl unavailable, as on Windows, where `import fcntl` fails.
NO_FCNTL = """
import sys

class NoFcntl:
    def find_spec(self, name, path=None, target=None):
        if name == "fcntl":
            raise ImportError("No module named 'fcntl'")
        return None

sys.modules.pop("fcntl", None)
sys.meta_path.insert(0, NoFcntl())
sys.path.insert(0, sys.argv[1])
import board, board_server, board_platform
try:
    import fcntl
except ImportError:
    print("imported without fcntl")
"""


class ImportTest(unittest.TestCase):
    def test_modules_import_without_fcntl(self):
        result = subprocess.run([sys.executable, "-c", NO_FCNTL, str(SKILL)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "imported without fcntl")


if __name__ == "__main__":
    unittest.main()
