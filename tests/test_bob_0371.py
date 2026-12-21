"""0.37.1: a Bob session names itself `bob` on a board another agent opened, doctor counts only the hooks of the agent
it checks, and the Bob skill says Bob has no waiter in "Several sessions on one board". Standard library only.

Run from the tests folder:
  python3 -m unittest test_bob_0371
"""

import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from test_agent_bob import SID, board_project, fixture, load_bob_maker
from test_agent_codex import without_agent_variables
from test_board import BoardTest
from test_doctor import fake_commands, temporary

PLUGIN = Path(__file__).resolve().parent.parent
SKILL = PLUGIN / "skills" / "board"
CLI = SKILL / "board.py"
HOOKS = SKILL / "board_hooks.py"
sys.path.insert(0, str(SKILL))
import agent_bob  # noqa: E402
import agent_claude  # noqa: E402
import board_doctor  # noqa: E402

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def shell(**extra):
    """An environment with no agent's variables and no session name, plus `extra`."""
    environment = {key: value for key, value in without_agent_variables().items()
                   if key not in ("RIVER_BOARD_SESSION", "RIVER_BOARD_SESSION_ID")}
    return dict(environment, PYTHONDONTWRITEBYTECODE="1", **extra)


BOB_SHELL = {"BOB_SESSION": "1"}


class BobNamesItselfTest(BoardTest):
    def run_cli(self, folder, *args, **extra):
        done = subprocess.run([sys.executable, str(CLI), "--project", str(folder), *args], capture_output=True, text=True,
                              timeout=30, env=shell(**extra))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def owner_of(self, card_id):
        return json.loads(self.run_cli(self.project, "get", "streams", card_id))["data"].get("owner")

    def test_new_card_in_a_bob_shell_is_owned_by_bob(self):
        self.start_server()
        self.run_cli(self.project, "new-card", "c1", "From Bob", **BOB_SHELL)
        self.assertEqual(self.owner_of("c1"), "bob")

    def test_the_owner_given_wins(self):
        self.start_server()
        self.run_cli(self.project, "new-card", "c1", "From Bob", "--owner", "x", **BOB_SHELL)
        self.assertEqual(self.owner_of("c1"), "x")

    def test_a_joined_folder_keeps_its_name(self):
        self.start_server()
        side = temporary(self, "board-side-")
        (side / ".claude").mkdir()
        (side / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(self.project), "session": "side"}))
        self.run_cli(side, "new-card", "c1", "From a joined Bob", **BOB_SHELL)
        self.assertEqual(self.owner_of("c1"), "side")

    def test_the_session_variable_wins(self):
        self.start_server()
        self.run_cli(self.project, "new-card", "c1", "From Bob", RIVER_BOARD_SESSION="review", **BOB_SHELL)
        self.assertEqual(self.owner_of("c1"), "review")

    def test_a_board_whose_home_session_is_bob_keeps_bob_as_home(self):
        (self.project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": "Test", "session": "bob"}))
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "No owner", "state": "you", "no": 1}})
        self.run_cli(self.project, "new-card", "c1", "From the home Bob", **BOB_SHELL)
        self.assertIsNone(self.owner_of("c1"))
        self.assertIn("session bob: 2 open cards", self.run_cli(self.project, "status", **BOB_SHELL))

    def test_a_result_card_keeps_its_parents_owner(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w5", "data": {"title": "Home's", "state": "idle", "no": 5}},
                   {"op": "set", "collection": "streams", "doc_id": "w6", "data": {"title": "Alice's", "state": "idle", "no": 6, "owner": "alice"}})
        self.run_cli(self.project, "new-card", "r1", "Run", "--parent", "w5", **BOB_SHELL)
        self.run_cli(self.project, "new-card", "r2", "Run", "--parent", "w6", **BOB_SHELL)
        self.assertEqual((self.owner_of("r1"), self.owner_of("r2")), (None, "alice"))

    def test_a_claude_shell_is_unchanged(self):
        self.start_server()
        self.run_cli(self.project, "new-card", "c1", "From Claude", CLAUDE_CODE_SESSION_ID="claude-1")
        self.assertIsNone(self.owner_of("c1"))
        self.assertIn("session home:", self.run_cli(self.project, "status", CLAUDE_CODE_SESSION_ID="claude-1"))

    def test_status_defaults_to_bob(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "Bob's", "state": "you", "no": 1, "owner": "bob"}},
                   {"op": "set", "collection": "streams", "doc_id": "w2", "data": {"title": "Home's", "state": "you", "no": 2}})
        status = self.run_cli(self.project, "status", **BOB_SHELL)
        self.assertIn("session bob: 1 open cards", status)
        self.assertIn("session home: 1 open cards", self.run_cli(self.project, "status", "--session", "home", **BOB_SHELL))

    def run_hook(self, event, hook, agent_name, folder=None):
        done = subprocess.run([sys.executable, str(HOOKS), event, "--agent", agent_name], input=json.dumps(hook), capture_output=True,
                              text=True, timeout=20, cwd=str(folder or self.project), env=shell())
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def reply_on(self, card_id, owner=None):
        """A card with a reply waiting, owned by `owner` (the home session when None)."""
        card = dict({"title": "Check", "state": "you", "no": 1}, **({"owner": owner} if owner else {}))
        self.write({"op": "set", "collection": "streams", "doc_id": card_id, "data": card},
                   {"op": "set", "collection": "items", "doc_id": "i-" + card_id, "data": {"stream": card_id, "kind": "ask", "title": "Ship it?",
                    "status": "answered", "askedBy": "claude", "reply": "Yes, ship it.", "repliedAt": "2026-12-21T10:06:00Z"}})

    def test_bobs_prompt_names_the_session_only_with_something_to_hand(self):
        self.start_server()
        line = "You work on this board as the session bob."
        self.reply_on("w1")  # the home session's: not Bob's
        self.assertEqual(self.run_hook("prompt", fixture("user_prompt_submit.json", self.project), "bob"), "")
        self.assertTrue(self.run_hook("start", fixture("session_start.json", self.project), "bob").startswith(line + "\n"))
        self.reply_on("w2", owner="bob")
        said = self.run_hook("prompt", fixture("user_prompt_submit.json", self.project), "bob")
        self.assertTrue(said.startswith(line + "\nriver-board: something waits on the board for session bob."), said)

    def test_codex_and_claude_get_no_session_line(self):
        self.start_server()
        self.reply_on("w1")  # the home session's, which Codex and Claude Code work as
        said = self.run_hook("prompt", fixture("user_prompt_submit.json", self.project), "codex")
        self.assertIn("something waits on the board for session home.", said)
        self.assertNotIn("You work on this board", said)
        # Claude Code's start and prompt hooks print nothing, a waiting reply or not: what can be checked is the
        # session they work as and that the line is never made for Claude Code.
        with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "claude"}):
            import board_hooks
            self.assertEqual(board_hooks.server_of(fixture("session_start.json", self.project))[4], "home")
            self.assertEqual(board_hooks.session_line(agent_claude, "home"), "")
        self.assertEqual(self.run_hook("prompt", fixture("user_prompt_submit.json", self.project), "claude"), "")

    def test_a_bob_hook_in_a_joined_folder_works_as_the_joined_name(self):
        self.start_server()
        side = temporary(self, "board-side-")
        (side / ".claude").mkdir()
        (side / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(self.project), "session": "side"}))
        self.reply_on("w1", owner="side")
        said = self.run_hook("prompt", fixture("user_prompt_submit.json", side), "bob", folder=side)
        self.assertTrue(said.startswith("You work on this board as the session side.\nriver-board: something waits on the board for session side."), said)


class DoctorByAgentTest(unittest.TestCase):
    """Doctor's hook lines for Bob, with a temporary HOME and a fake bob on PATH."""

    def setUp(self):
        self.home = temporary(self, "board-home-")
        self.project = board_project(self)
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(fake_commands(self, "bob"))})
        environment.start()
        self.addCleanup(environment.stop)

    def lines(self, adapter, seen, by_agent=True):
        found = board_doctor.report(adapter, self.project, True, {"version": "0.37.1"}, seen, "home", "", "0.37.1", NOW, by_agent=by_agent)
        return {entry["check"]: entry for entry in found}

    def test_without_an_agent_given_any_agents_hooks_count(self):
        """The page's check (GET /api/doctor) names no agent: a Claude session's hooks count on a Bob server."""
        seen = {"claude-sid": {"agent": "claude", "start": "2026-12-21T11:00:00Z", "stop": "2026-12-21T11:30:00Z"}}
        lines = self.lines(agent_bob, seen, by_agent=False)
        self.assertEqual([lines[check]["state"] for check in ("start", "stop")], ["ok", "ok"])
        self.assertEqual(self.lines(agent_bob, {}, by_agent=False)["start"]["detail"], "never seen on this board")

    def test_the_cli_filters_by_agent_only_with_agent_given(self):
        recent = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        (self.project / ".claude" / "board" / "hooks_seen.json").write_text(json.dumps({"claude-sid": {"agent": "claude", "start": recent, "stop": recent}}))

        def start_line(*args):
            done = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "doctor", *args], capture_output=True, text=True,
                                  timeout=60, env=shell(BOB_SESSION="1", HOME=str(self.home), PATH=os.environ["PATH"]))
            return next(line for line in done.stdout.splitlines() if "session-start hook" in line)
        self.assertTrue(start_line().startswith("ok "), start_line())
        self.assertIn("no IBM Bob hook seen yet", start_line("--agent", "bob"))
        self.assertTrue(start_line("--agent", "bob").startswith("problem "))

    def test_a_claude_sighting_does_not_count_for_bob(self):
        seen = {"claude-sid": {"agent": "claude", "start": "2026-12-21T11:00:00Z", "stop": "2026-12-21T11:30:00Z"}}
        lines = self.lines(agent_bob, seen)
        for check in ("start", "stop"):
            self.assertEqual((lines[check]["state"], lines[check]["detail"]), ("problem", "no IBM Bob hook seen yet"), check)
            self.assertIn("runs no hooks in a folder that is not trusted", lines[check]["fix"])
            self.assertIn("bob --trust", lines[check]["fix"])
        self.assertEqual(self.lines(agent_claude, seen)["start"]["state"], "ok")

    def test_a_bob_sighting_is_ok(self):
        seen = {SID: {"agent": "bob", "start": "2026-12-21T11:00:00Z", "stop": "2026-12-21T10:30:00Z"},
                "claude-sid": {"agent": "claude", "start": "2026-12-21T11:50:00Z"}}
        lines = self.lines(agent_bob, seen)
        self.assertEqual((lines["start"]["state"], lines["start"]["detail"]), ("ok", "seen at 2026-12-21T11:00:00Z (session " + SID + ")"))
        self.assertEqual(lines["stop"]["state"], "ok")

    def test_a_trusted_folder_gets_the_general_hint(self):
        (self.home / ".bob").mkdir()
        (self.home / ".bob" / "trustedFolders.json").write_text(json.dumps({"version": 1, "folders": {str(self.project): "TRUST_FOLDER"}}))
        start = self.lines(agent_bob, {})["start"]
        self.assertEqual(start["state"], "problem")
        self.assertNotIn("not trusted", start["fix"])
        self.assertTrue(start["fix"].endswith(agent_bob.HOOKS_TRUST_HINT))


class BobSkillTest(unittest.TestCase):
    def test_the_bob_skill_names_no_waiter_of_its_own(self):
        made = (PLUGIN / "bob" / "skills" / "board" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("own waiter", made)
        self.assertIn("Bob has no waiter: the replies on a Bob session's cards reach it at its next prompt", made)

    def test_the_maker_stops_when_the_passage_is_gone(self):
        maker = load_bob_maker()
        source = maker.SOURCE.read_text(encoding="utf-8").replace("Each session runs its own waiter with its own name", "Each session waits")
        with self.assertRaises(SystemExit):
            maker.skill_text(source, maker.PREFACE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
