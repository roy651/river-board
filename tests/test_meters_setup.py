"""Tests for the plugin's SessionStart hook (board.py meters-setup --hook) and the declined marker the undo writes.
Standard library only.

Every run points HOME at a temporary folder, so the real ~/.claude/settings.json is never read or written.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
CLI = SKILL / "board.py"
HOOKS = SKILL.parent.parent / "hooks" / "hooks.json"
sys.path.insert(0, str(SKILL))
import agent_claude  # noqa: E402
import board  # noqa: E402
import board_platform  # noqa: E402

OPTION = "CLAUDE_PLUGIN_OPTION_FEED_METERS"
# Nothing of this plugin: Python reads and compiles files of its own.
FIXED_WORK = "import argparse, inspect, tarfile, typing\nfor module in (argparse, inspect, tarfile, typing): compile(inspect.getsource(module), module.__name__, 'exec')"


class MetersHookTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="board-home-"))
        self.assertNotEqual(self.home.resolve(), Path.home().resolve())
        self.project = Path(tempfile.mkdtemp(prefix="board-project-"))
        self.claude = self.home / ".claude"
        self.settings = self.claude / "settings.json"
        self.folder = self.claude / "river-board"

    def environment(self, option=None):
        """This environment with HOME at the temporary folder, the project as Claude Code names it, and the option as
        given (left out when None)."""
        environment = {key: value for key, value in os.environ.items() if key not in (OPTION, "CLAUDE_CODE_SESSION_ID")}
        environment.update(HOME=str(self.home), CLAUDE_PROJECT_DIR=str(self.project), PYTHONDONTWRITEBYTECODE="1")
        if option is not None:
            environment[OPTION] = option
        return environment

    def hook(self, option=None, **more):
        return subprocess.run([sys.executable, str(CLI), "meters-setup", "--hook"], input="{}", capture_output=True, text=True,
                              timeout=30, env=dict(self.environment(option), **more))

    def setup_cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "meters-setup", *args], capture_output=True,
                              text=True, timeout=30, env=self.environment())

    def given_settings(self, settings):
        self.claude.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps(settings))

    def message(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return json.loads(result.stdout)["systemMessage"]

    def backups(self):
        return sorted(self.claude.glob("settings.json.before-river-board-*"))

    def test_option_off_does_nothing(self):
        self.given_settings({"statusLine": {"type": "command", "command": "echo hi"}})
        for option in (None, "false", "0", ""):
            with self.subTest(option=option):
                result = self.hook(option)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertEqual(json.loads(self.settings.read_text())["statusLine"]["command"], "echo hi")
                self.assertFalse(self.folder.exists())

    def test_option_on_sets_up_and_says_so(self):
        self.given_settings({"statusLine": {"type": "command", "command": "echo hi"}})
        message = self.message(self.hook("True"))
        [backup] = self.backups()
        self.assertEqual(message, "river-board pointed your status line at its meters script (backup: " + str(backup) + "). Undo: /river-board:board meters off.")
        self.assertEqual(json.loads(self.settings.read_text())["statusLine"]["command"], agent_claude.STATUS_LINE_COMMAND)
        self.assertEqual(json.loads((self.folder / "wrapped.json").read_text())["command"], "echo hi")
        # The next session finds it set up, with the same copies: nothing to do, nothing printed.
        again = self.hook("True")
        self.assertEqual((again.returncode, again.stdout), (0, ""))
        self.assertEqual(len(self.backups()), 1)

    def test_option_spellings(self):
        for option in ("true", "1", "yes", "YES"):
            with self.subTest(option=option):
                self.settings.unlink(missing_ok=True)
                self.assertIn("pointed your status line", self.message(self.hook(option)))
                self.assertEqual(json.loads(self.settings.read_text())["statusLine"]["command"], agent_claude.STATUS_LINE_COMMAND)

    def test_no_settings_file_names_no_backup(self):
        self.assertEqual(self.message(self.hook("true")), "river-board pointed your status line at its meters script. Undo: /river-board:board meters off.")
        self.assertEqual(json.loads(self.settings.read_text()), {"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}})

    def test_declined_wins_over_the_option(self):
        original = {"statusLine": {"type": "command", "command": "echo hi"}}
        self.given_settings(original)
        self.assertEqual(self.setup_cli("--yes").returncode, 0)
        undo = self.setup_cli("--undo", "--yes")
        self.assertIn("The plugin's install option will not set the meters up again. To turn them back on: /river-board:board meters", undo.stdout)
        self.assertTrue((self.folder / "declined").exists())
        result = self.hook("true")
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertEqual(json.loads(self.settings.read_text()), original)
        # A later meters-setup by the person removes the marker.
        self.assertEqual(self.setup_cli("--yes").returncode, 0)
        self.assertFalse((self.folder / "declined").exists())

    def test_an_answer_of_no_leaves_declined(self):
        self.given_settings({})
        (self.folder).mkdir(parents=True)
        (self.folder / "declined").write_text("x")
        result = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "meters-setup"], input="", capture_output=True,
                                text=True, timeout=30, env=self.environment())
        self.assertIn("Nothing changed.", result.stdout)
        self.assertTrue((self.folder / "declined").exists())

    def test_set_up_with_the_same_copies_is_silent(self):
        self.given_settings({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}})
        board.install_scripts(self.folder)
        stamps = [path.stat().st_mtime_ns for path in (self.folder / "board_meters.py", self.folder / "statusline.py")]
        result = self.hook()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual([path.stat().st_mtime_ns for path in (self.folder / "board_meters.py", self.folder / "statusline.py")], stamps)

    def test_set_up_with_other_copies_refreshes_them_silently(self):
        # With the option off too: the refresh follows the setup, not the option.
        self.given_settings({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}})
        self.folder.mkdir(parents=True)
        (self.folder / "board_meters.py").write_text("an older version")
        result = self.hook()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual((self.folder / "board_meters.py").read_bytes(), (SKILL / "board_meters.py").read_bytes())
        self.assertEqual((self.folder / "statusline.py").read_text(), agent_claude.STATUS_LINE_SCRIPT)
        self.assertEqual(self.backups(), [])

    def test_project_status_line_is_noted(self):
        (self.project / ".claude").mkdir()
        local = self.project / ".claude" / "settings.local.json"
        local.write_text(json.dumps({"statusLine": {"type": "command", "command": "echo project"}}))
        message = self.message(self.hook("true"))
        self.assertEqual(message.splitlines()[1], "Note: " + str(local.resolve()) + " sets its own statusLine. It wins over your user settings in this project, so the board's meters are not fed here.")

    def test_an_error_is_one_short_message(self):
        self.claude.mkdir()
        self.settings.write_text('{"statusLine": ')
        message = self.message(self.hook("true"))
        self.assertEqual(message, "river-board could not set up the board's meters: " + str(self.settings) + " is not a valid JSON object. Fix it, then run meters-setup again. Nothing was changed.")
        self.assertEqual(self.settings.read_text(), '{"statusLine": ')

    def test_windows_does_nothing(self):
        self.given_settings({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}})
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), OPTION: "true"}), mock.patch.object(board_platform, "windows", return_value=True), \
                contextlib.redirect_stdout(output):
            self.assertEqual(Path.home(), self.home)
            board.meters_hook(self.project)
        self.assertEqual(output.getvalue(), "")
        self.assertFalse(self.folder.exists())

    def test_river_board_no_meters_leaves_the_status_line_and_scripts_alone(self):
        # The scenario tests set it: their conversations run the SessionStart hook with the person's real home.
        self.given_settings({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}})
        environment = dict(self.environment("true"), RIVER_BOARD_NO_METERS="1")
        result = subprocess.run([sys.executable, str(CLI), "meters-setup", "--hook"], input="{}", capture_output=True, text=True, timeout=30, env=environment)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse(self.folder.exists(), "the hook installed the meters scripts")

    def test_undo_when_not_set_up_writes_declined(self):
        original = {"statusLine": {"type": "command", "command": "echo mine"}}
        self.given_settings(original)
        asked = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "meters-setup", "--undo"], input="", capture_output=True,
                               text=True, timeout=30, env=self.environment())
        self.assertIn(str(self.folder / "declined"), asked.stdout)
        self.assertIn("Nothing changed.", asked.stdout)
        self.assertFalse(self.folder.exists())
        result = self.setup_cli("--undo", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("The plugin's install option will not set the meters up again.", result.stdout)
        self.assertTrue((self.folder / "declined").exists())
        quiet = self.hook("true")
        self.assertEqual((quiet.returncode, quiet.stdout), (0, ""))
        self.assertEqual(json.loads(self.settings.read_text()), original)

    def test_a_failure_that_stays_is_said_once(self):
        self.claude.mkdir()
        self.settings.write_text('{"statusLine": ')
        self.assertIn("is not a valid JSON object", self.message(self.hook("true")))
        for _ in range(2):
            again = self.hook("true")
            self.assertEqual((again.returncode, again.stdout), (0, ""))
        # Another reason is said, once.
        self.settings.write_text('{"statusLine": "echo text"}')
        self.assertIn("is not an object", self.message(self.hook("true")))
        self.assertEqual(self.hook("true").stdout, "")
        # The person's own meters-setup removes the record, so a later failure is said again.
        self.settings.write_text("{}")
        self.assertEqual(self.setup_cli("--yes").returncode, 0)
        self.assertFalse((self.folder / "hook_failed").exists())
        self.setup_cli("--undo", "--yes")
        (self.folder / "declined").unlink()
        self.settings.write_text('{"statusLine": ')
        self.assertIn("is not a valid JSON object", self.message(self.hook("true")))

    def test_set_up_meanwhile_says_nothing(self):
        """Another session's hook sets the meters up between this hook's first read and its turn at the lock."""
        self.given_settings({"statusLine": {"type": "command", "command": "echo hi"}})

        def other_session_first(yes):
            self.settings.write_text(json.dumps({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}}))
            return True
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), OPTION: "true"}), mock.patch.object(board, "confirmed", other_session_first), \
                contextlib.redirect_stdout(output):
            self.assertEqual(Path.home(), self.home)
            board.meters_hook(self.project)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual((self.backups(), (self.folder / "wrapped.json").exists()), ([], False))
        self.assertEqual((self.folder / "statusline.py").read_text(), agent_claude.STATUS_LINE_SCRIPT)

    def test_sessions_that_start_together(self):
        """Ten real hook processes at once in one HOME, while a reader parses settings.json as often as it can."""
        self.given_settings({"a": 1, "statusLine": {"type": "command", "command": "echo hi"}})
        reads, unreadable, running = [0], [], [True]

        def reader():
            while running[0]:
                try:
                    json.loads(self.settings.read_text())
                except ValueError as error:
                    unreadable.append(str(error))
                reads[0] += 1
        watcher = threading.Thread(target=reader)
        watcher.start()
        try:
            hooks = [subprocess.Popen([sys.executable, str(CLI), "meters-setup", "--hook"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True, env=self.environment("true")) for _ in range(10)]
            outputs = [hook.communicate(timeout=60) for hook in hooks]
        finally:
            running[0] = False
            watcher.join()
        messages = [json.loads(out)["systemMessage"] for out, _ in outputs if out]
        print("\n10 hooks at once: " + str(len(messages)) + " message, " + str(reads[0]) + " reads of settings.json, " + str(len(unreadable)) + " unreadable")
        self.assertEqual([err for _, err in outputs], [""] * 10)
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("pointed your status line", messages[0])
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(unreadable, [])
        self.assertGreater(reads[0], 10)
        self.assertEqual(json.loads(self.settings.read_text()), {"a": 1, "statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}})
        self.assertEqual(json.loads((self.folder / "wrapped.json").read_text())["command"], "echo hi")
        self.assertEqual(sorted(path.name for path in self.claude.glob("*.tmp")) + sorted(path.name for path in self.folder.glob("*.tmp")), [])

    def test_scripts_are_replaced_whole(self):
        self.folder.mkdir(parents=True)
        (self.folder / "statusline.py").write_text("old")
        before = (self.folder / "statusline.py").stat().st_ino
        board.install_scripts(self.folder)
        self.assertNotEqual((self.folder / "statusline.py").stat().st_ino, before)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["board_meters.py", "scripts_version", "statusline.py"])

    def test_the_hooks_json_command(self):
        """The SessionStart command exactly as hooks.json holds it, run through sh as Claude Code runs it. The second
        SessionStart command is board_hooks.py start (test_doctor.py)."""
        entry = json.loads(HOOKS.read_text())["hooks"]["SessionStart"][0]
        [command] = entry["hooks"]
        self.assertEqual(command["timeout"], 10)
        self.given_settings({"statusLine": {"type": "command", "command": "echo hi"}})
        environment = dict(self.environment("true"), CLAUDE_PLUGIN_ROOT=str(SKILL.parent.parent))
        result = subprocess.run(["sh", "-c", command["command"]], input="{}", capture_output=True, text=True, timeout=30, env=environment)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(json.loads(result.stdout)["systemMessage"].startswith("river-board pointed your status line at its meters script (backup: "))
        self.assertEqual(json.loads(self.settings.read_text())["statusLine"]["command"], agent_claude.STATUS_LINE_COMMAND)

    def test_nothing_to_do_is_fast(self):
        """A real python3 process, as Claude Code starts the hook at every session start, on the path taken most: set
        up already, with the same copies. It is measured against a process with a fixed amount of work, in turns: a slow or
        busy machine slows both, and slow code only the hook."""
        self.given_settings({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}})
        board.install_scripts(self.folder)
        hooks, fixed = [], []
        for _ in range(7):
            start = time.monotonic()
            result = self.hook("true", PYTHONDONTWRITEBYTECODE="")  # Python keeps the compiled files, as at a real start
            hooks.append(time.monotonic() - start)
            self.assertEqual((result.returncode, result.stdout), (0, ""))
            start = time.monotonic()
            subprocess.run([sys.executable, "-c", FIXED_WORK], check=True, timeout=30, env=self.environment())
            fixed.append(time.monotonic() - start)
        told = "meters-setup --hook with nothing to do: " + str(round(min(hooks) * 1000)) + " ms, the fixed work: " + str(round(min(fixed) * 1000)) + " ms"
        print("\n" + told)
        self.assertLess(min(hooks), 2.5 * min(fixed), told)  # the best of each: the hook takes about as long as the fixed work


if __name__ == "__main__":
    unittest.main()
