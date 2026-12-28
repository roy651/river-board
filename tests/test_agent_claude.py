"""The contract with Claude Code: what the board's core receives from Claude Code's hook payloads, status line JSON and
transcript, as recorded in tests/fixtures/claude/ (synthetic text, Claude Code's field names). Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "claude"
CLI = SKILL / "board.py"
sys.path.insert(0, str(SKILL))
import agent  # noqa: E402
import agent_claude  # noqa: E402
import board  # noqa: E402
import board_meters  # noqa: E402

SID = "d7141425-45a8-43a5-a8ac-ca21cb4db7d7"


def fixture(name, project):
    """A recorded payload with PROJECT replaced by the project folder and the transcript path made absolute."""
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8").replace("PROJECT", str(project)))
    data["transcript_path"] = str(FIXTURES / data["transcript_path"])
    return data


def new_project():
    """A temporary project folder with a board pointer, so the meters feed writes to it."""
    project = Path(tempfile.mkdtemp(prefix="board-contract-"))
    (project / ".claude").mkdir()
    (project / ".claude" / "board.json").write_text('{"mode": "local"}')
    return project


class StopHookContractTest(unittest.TestCase):
    def test_the_core_receives_the_session_its_folder_and_the_last_turn(self):
        project = new_project()
        hook = fixture("stop_hook.json", project)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDE_PROJECT_DIR", None)
            sid, folder = agent_claude.hook_session(hook)
        start, text = agent_claude.turn_from_hook(hook)
        self.assertEqual((sid, folder), (SID, project))
        self.assertEqual(start, "2026-12-15T10:05:00.500Z")
        # Only the turn's own text blocks: no thinking, tool call, tool result, skill text or subagent text. The hook's
        # last_assistant_message is in the transcript already, so it is not added twice.
        self.assertEqual(text, "Running the check now." + agent_claude.BETWEEN_MESSAGES + "The check is green.")

    def test_the_project_folder_claude_code_names_wins_over_the_payload(self):
        project, other = new_project(), new_project()
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(other)}):
            self.assertEqual(agent_claude.hook_session(fixture("stop_hook.json", project))[1], other)


class StatusLineContractTest(unittest.TestCase):
    def test_the_meters_file_the_feed_writes(self):
        project = new_project()
        written = board_meters.feed(fixture("status_line.json", project))
        meters = json.loads(written.read_text())
        self.assertEqual(written, project / ".claude" / "board" / "meters" / (SID + ".json"))
        self.assertEqual({key: meters[key] for key in ("session", "ctx", "h5", "h5reset", "d7")},
                         {"session": SID, "ctx": 42.4, "h5": 13, "h5reset": "2026-12-08T16:00:00Z", "d7": 61.2})

    def test_the_installed_status_line_feeds_the_board_and_prints_the_plain_line(self):
        project, folder = new_project(), Path(tempfile.mkdtemp(prefix="board-statusline-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        shutil.copy(SKILL / "board_meters.py", folder / "board_meters.py")
        (folder / "statusline.py").write_text(agent_claude.STATUS_LINE_SCRIPT)
        environment = {key: value for key, value in os.environ.items() if key != "RIVER_BOARD_STATUSLINE"}
        done = subprocess.run([sys.executable, str(folder / "statusline.py")], input=json.dumps(fixture("status_line.json", project)),
                              capture_output=True, text=True, timeout=20, env=dict(environment, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "Opus 4.5 | ctx 42% | 5h 13% | 7d 61%\n", ""))
        self.assertTrue((project / ".claude" / "board" / "meters" / (SID + ".json")).is_file())


class SessionStartContractTest(unittest.TestCase):
    """The SessionStart hook reads no payload: Claude Code gives it the project folder and the plugin's options as
    environment variables."""

    def run_hook(self, **options):
        home, project = Path(tempfile.mkdtemp(prefix="board-home-")), new_project()
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith("CLAUDE_") and key != "RIVER_BOARD_HOME"}
        environment.update(HOME=str(home), CLAUDE_PROJECT_DIR=str(project), PYTHONDONTWRITEBYTECODE="1", **options)
        done = subprocess.run([sys.executable, str(CLI), "meters-setup", "--hook"], input=json.dumps(fixture("session_start.json", project)),
                              capture_output=True, text=True, timeout=30, env=environment, cwd=str(home))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return home, done.stdout

    def test_check_updates_off_is_recorded_and_nothing_is_said(self):
        home, said = self.run_hook(CLAUDE_PLUGIN_OPTION_CHECK_UPDATES="false")
        self.assertEqual(said, "")
        self.assertTrue((home / ".claude" / "river-board" / "check_updates_off").is_file())
        self.assertFalse((home / ".claude" / "settings.json").exists())

    def test_feed_meters_on_points_the_status_line_at_the_board(self):
        home, said = self.run_hook(CLAUDE_PLUGIN_OPTION_FEED_METERS="true")
        self.assertIn("river-board pointed your status line at its meters script", json.loads(said)["systemMessage"])
        settings = json.loads((home / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["statusLine"], {"type": "command", "command": "python3 ~/.claude/river-board/statusline.py"})
        self.assertEqual(sorted(path.name for path in (home / ".claude" / "river-board").iterdir()), ["board_meters.py", "scripts_version", "settings.lock", "statusline.py"])


class AgentChoiceTest(unittest.TestCase):
    def current(self, value):
        """agent.current() with RIVER_BOARD_AGENT as given (left out when None), twice, and what it wrote to stderr."""
        environment = {key: v for key, v in os.environ.items() if key not in ("RIVER_BOARD_AGENT", "CODEX_SESSION_ID", "CODEX_THREAD_ID")}
        if value is not None:
            environment["RIVER_BOARD_AGENT"] = value
        said = io.StringIO()
        with mock.patch.dict(os.environ, environment, clear=True), mock.patch.object(agent, "warned", False), contextlib.redirect_stderr(said):
            chosen = [agent.current(), agent.current()]
        return chosen, said.getvalue()

    def test_the_default_is_claude(self):
        self.assertEqual(self.current(None), ([agent_claude, agent_claude], ""))
        self.assertEqual(self.current(""), ([agent_claude, agent_claude], ""))

    def test_the_name_is_read_in_any_case(self):
        self.assertEqual(self.current("Claude"), ([agent_claude, agent_claude], ""))

    def test_an_unknown_name_warns_once_and_uses_claude(self):
        chosen, said = self.current("gemini")
        self.assertEqual(chosen, [agent_claude, agent_claude])
        self.assertEqual(said, "river-board: RIVER_BOARD_AGENT is 'gemini', which river-board does not know (it knows antigravity, bob, claude, codex). Using claude.\n")


class SessionIdContractTest(unittest.TestCase):
    def test_a_line_claude_writes_carries_the_session_id_from_the_shell(self):
        line = {"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "a", "who": "claude", "text": "hi"}}
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SID}):
            [stamped] = board.stamp_session([line])
        self.assertEqual(stamped["data"]["sid"], SID)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            [plain] = board.stamp_session([{"op": "set", "collection": "talk", "doc_id": "t2", "data": {"stream": "a", "who": "claude"}}])
        self.assertNotIn("sid", plain["data"])


if __name__ == "__main__":
    unittest.main()
