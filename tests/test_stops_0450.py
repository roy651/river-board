"""Tests of river-board 0.45.0: why a session stopped (Claude Code's StopFailure hook, the file it leaves, the server's session
record) and the day the sign-in ends (a stand-in `claude`, never the real one).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_stops_0450.py
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import BoardTest, SKILL, wait_until
from test_sessions import ALPHA_ID
from test_wave2_0410 import HookTestBase

import agent_claude
import board_hooks
import board_sign_in
import board_stops

SID = "d7141425-45a8-43a5-a8ac-ca21cb4db7d7"
PLUGIN = SKILL.parents[1]
# The values Claude Code's reference lists for StopFailure's `error`.
ERRORS = {"rate_limit", "authentication_failed", "oauth_org_not_allowed", "account_on_hold", "billing_error", "invalid_request", "model_not_found", "server_error",
          "max_output_tokens", "cloud_credential_error", "unknown"}
STATUS = """Login method: Claude Max Account
Organization: Paint Works
Email: someone@example.com
Sign-in ends: {}
"""


def utc(seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


class StopsTest(BoardTest):
    def hook(self, event, sid=SID, **more):
        """The hook as Claude Code runs it. Returns how long it took."""
        given = json.dumps(dict({"session_id": sid, "cwd": str(self.project)}, **more))
        begun = time.monotonic()
        done = subprocess.run([sys.executable, str(SKILL / "board_hooks.py"), event, "--agent", "claude"], input=given, capture_output=True, text=True, timeout=30,
                              env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project)))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        return time.monotonic() - begun

    def fails(self, error="authentication_failed", message="API Error: 401 for someone@example.com"):
        return self.hook("failed", hook_event_name="StopFailure", error=error, last_assistant_message=message)

    def stopped(self, sid=SID):
        return (self.call("GET", "/api/sessions")[1]["records"].get(sid) or {}).get("stopped")

    def files(self):
        return sorted((self.project / ".claude/board/stops").glob("*"))

    def listen(self, name="home", sid=SID, **more):
        """A waiter of the conversation connects, with more of what board.py sends in its address. Returns its socket."""
        query = "role=waiter&session=" + name + "&claude_session=" + sid + "".join("&" + key + "=" + value for key, value in more.items())
        connection = socket.create_connection(("127.0.0.1", self.info["port"]), timeout=30)
        connection.sendall(("GET /events?" + query + "&token=" + self.info["token"] + " HTTP/1.1\r\nHost: 127.0.0.1:" + str(self.info["port"]) + "\r\n\r\n").encode())
        self.assertTrue(wait_until(lambda: name in self.call("GET", "/api/ping")[1]["sessions"], 5))
        return connection

    def leaves(self, connection, name="home"):
        connection.close()
        self.assertTrue(wait_until(lambda: name not in self.call("GET", "/api/ping")[1]["sessions"], 5))

    def test_a_failed_turn_shows_until_the_session_is_heard_again(self):
        self.start_server()
        self.hook("start")
        self.fails()
        self.assertTrue(wait_until(self.stopped, 15))
        stopped = self.stopped()
        self.assertEqual((stopped["why"], stopped["cure"]), ("its sign-in has run out", "Type /login in its terminal, then write to it again."))
        self.assertLess(abs((datetime.now(timezone.utc) - datetime.fromisoformat(stopped["at"].replace("Z", "+00:00"))).total_seconds()), 25)
        self.assertEqual(self.files(), [])
        # Nothing of the message, which can name the account, is anywhere on the board.
        kept = "".join(path.read_text() for path in (self.project / ".claude/board").rglob("*") if path.is_file())
        self.assertNotIn("someone@example.com", kept)
        self.assertIn("stops/", (self.project / ".claude/board/.gitignore").read_text().splitlines())
        events, _ = self.open_stream("page")
        time.sleep(1.1)  # the next hook comes in a later second
        self.hook("start")
        self.assertIsNone(self.stopped())
        # An open page hears of it at once.
        self.assertTrue(wait_until(lambda: any(name == "listening" and "stopped" not in payload["records"][SID] for name, payload in events), 5))

    def test_with_the_server_down_the_stop_waits_in_a_file(self):
        server = self.start_server()
        self.hook("start")
        server.kill(), server.wait()
        time.sleep(1.1)
        self.fails("rate_limit", "You've hit your session limit · resets 3:45pm (Europe/London)")
        self.assertEqual(len(self.files()), 1)
        self.start_server()
        self.assertEqual((self.stopped()["why"], self.stopped()["cure"]), ("it has reached a usage limit, which resets 3:45pm (Europe/London)", "Write to it again after that."))

    def test_a_session_that_works_again_before_the_server_is_back_is_not_stopped(self):
        server = self.start_server()
        self.hook("start")
        server.kill(), server.wait()
        self.fails()
        self.hook("failed", sid="aaaaaaaa-1", error="server_error")
        self.hook("start")
        self.assertEqual([json.loads(path.read_text())["sid"] for path in self.files()], ["aaaaaaaa-1"])
        self.start_server()
        self.assertIsNone(self.stopped())
        self.assertNotIn("aaaaaaaa-1", self.call("GET", "/api/sessions")[1]["records"])  # a conversation the board never knew

    def test_a_server_that_hangs_costs_the_session_nothing(self):
        deaf = socket.create_server(("127.0.0.1", 0))  # takes the connection and never answers
        self.addCleanup(deaf.close)
        folder = self.project / ".claude/board"
        folder.mkdir(parents=True)
        (folder / "server.json").write_text(json.dumps({"port": deaf.getsockname()[1], "pid": os.getpid(), "token": "t"}))
        self.assertLess(self.fails(), 3)
        self.assertEqual(len(self.files()), 1)

    def test_the_first_time_stays_and_a_new_waiter_or_a_line_ends_it(self):
        self.start_server()
        self.leaves(self.listen())
        folder = self.project / ".claude/board"
        note = lambda at: board_stops.leave(folder, SID, {"agent": "claude", "error": "authentication_failed", "at": at, "resets": None})
        first, later = utc(5), utc(10)  # after the waiter that just left
        note(first), note(later)
        self.assertTrue(wait_until(self.stopped, 15))
        self.assertEqual(self.stopped()["at"], first)
        # The waiter's process from before the stop connects again: that is no sign of the session.
        self.leaves(self.listen(started=utc(-60)))
        self.leaves(self.listen())  # nor is one of an older board.py, which does not say
        self.assertIsNotNone(self.stopped())
        self.leaves(self.listen(started=utc(20)))
        self.assertIsNone(self.stopped())

        note(utc(30))
        self.assertTrue(wait_until(self.stopped, 15))
        line = lambda at: {"op": "add", "collection": "talk", "data": {"stream": "a", "who": "claude", "kind": "update", "text": "x", "at": at, "sid": SID, "sidAt": at}}
        self.write(line(utc(-60)))
        self.assertIsNotNone(self.stopped())
        self.write(line(utc(60)))
        self.assertIsNone(self.stopped())
        # A stop from before that line, read late, is over already.
        note(utc(40))
        self.assertTrue(wait_until(lambda: not self.files(), 15))
        self.assertIsNone(self.stopped())

    def test_board_py_says_when_its_waiter_started(self):
        self.start_server()
        environment = dict(os.environ, CLAUDE_CODE_SESSION_ID=SID)
        begin = lambda: subprocess.Popen([sys.executable, str(SKILL / "board.py"), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.DEVNULL, env=environment)
        listens = lambda: "home" in self.call("GET", "/api/ping")[1]["sessions"]
        self.processes.append(begin())
        self.assertTrue(wait_until(listens, 10))
        time.sleep(1.1)
        self.fails()
        self.assertTrue(wait_until(self.stopped, 15))
        self.processes[-1].kill(), self.processes[-1].wait()
        self.assertTrue(wait_until(lambda: not listens(), 10))
        self.assertIsNotNone(self.stopped())
        time.sleep(1.1)
        self.processes.append(begin())
        self.assertTrue(wait_until(listens, 10))
        self.assertIsNone(self.stopped())

    def test_the_files_do_not_pile_up(self):
        folder = self.project / ".claude/board"
        folder.mkdir(parents=True)
        with mock.patch.object(board_stops, "FILES_KEPT", 3):
            for n in range(5):
                board_stops.leave(folder, "s" + str(n), {"agent": "claude", "error": "unknown", "at": utc()})
        self.assertEqual([json.loads(path.read_text())["sid"] for path in self.files()], ["s2", "s3", "s4"])


class ChatReminderTest(HookTestBase):
    """Where a failed turn and the waiter meet the chat reminder of 0.44.1 (test_chat_card_0441)."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}})
        self.listened("home", ALPHA_ID)

    def stop_after(self, minutes, **more):
        """The Stop input of a turn whose prompt the person typed this many minutes ago."""
        return dict(self.stop_input(ALPHA_ID, self.project, start=datetime.now(timezone.utc) - timedelta(minutes=minutes)), stop_hook_active=False, **more)

    def said(self, event, hook):
        done = self.run_hook(event, hook, self.project)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def test_a_failed_turn_is_not_reminded_and_the_next_one_is_judged_by_itself(self):
        failed = dict(self.stop_after(5), hook_event_name="StopFailure", error="server_error", last_assistant_message="API Error: 500")
        self.assertEqual(self.said("failed", failed), "")
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/sessions")[1]["records"][ALPHA_ID].get("stopped"), 15))
        self.assertEqual(self.call("GET", "/api/docs/talk")[1]["docs"], [])
        # A line the failed turn wrote says nothing about the next: that one wrote none, and is reminded.
        self.write(self.talk_line("t1", ALPHA_ID, datetime.now(timezone.utc) - timedelta(minutes=4)))
        self.assertEqual(json.loads(self.said("stop", self.stop_after(2)))["reason"], board_hooks.CHAT_REMINDER)
        # A turn that wrote its line is not, however the one before it ended.
        self.said("failed", failed)
        self.write(self.talk_line("t2", ALPHA_ID, datetime.now(timezone.utc) - timedelta(seconds=30)))
        self.assertEqual(self.said("stop", self.stop_after(1)), "")

    def test_a_lost_waiter_and_a_missing_line_give_one_message_and_no_loop(self):
        both = self.stop_after(2, background_tasks=[])  # the person typed, no line was written, and no waiter runs
        message = json.loads(self.said("stop", both))  # one JSON object: a second one after it would not parse
        self.assertEqual((message["decision"], message["reason"].startswith("river-board: your waiter for session home")), ("block", True))
        self.assertNotIn(board_hooks.CHAT_REMINDER, message["reason"])
        self.assertEqual(self.said("stop", dict(both, stop_hook_active=True)), "")  # the turn it kept working ends
        # With the waiter back, the next turn is reminded of its line, once.
        self.waiter_stream("home", ALPHA_ID)
        self.assertTrue(wait_until(lambda: "home" in self.call("GET", "/api/ping")[1]["sessions"], 5))
        self.assertEqual(json.loads(self.said("stop", self.stop_after(1, background_tasks=[])))["reason"], board_hooks.CHAT_REMINDER)
        self.assertEqual(self.said("stop", dict(self.stop_after(1, background_tasks=[]), stop_hook_active=True)), "")


class WordsTest(unittest.TestCase):
    def test_every_error_has_a_reason_and_a_cure(self):
        self.assertEqual(set(agent_claude.STOP_REASONS), ERRORS)
        for why, cure in agent_claude.STOP_REASONS.values():
            self.assertRegex(why, r"^\S.*[^.]$")
            self.assertRegex(cure, r"^[A-Z].*\.$")
        self.assertEqual(agent_claude.stop_failure({"error": "something_new"})["error"], "unknown")
        self.assertEqual(agent_claude.stop_failure({})["error"], "unknown")

    def test_the_reset_time_as_claude_code_words_it(self):
        for message, said in [("You've hit your session limit · resets 3:45pm (Europe/London)", "3:45pm (Europe/London)"),
                              ("Claude usage limit reached. Your limit will reset at 3pm (UTC). Upgrade for more.", "3pm (UTC)"),
                              ("You've hit your weekly limit · resets Dec 25 at 3pm (UTC)\nSee /usage", "Dec 25 at 3pm (UTC)"),
                              ("Session limit · resets 7pm (Asia/Jerusalem) or run /usage-credits", "7pm (Asia/Jerusalem)"), ("It resets 3pm, or upgrade now", "3pm"),
                              ("API Error: Rate limit reached", None), ("The limit resets soon", None), (None, None)]:
            self.assertEqual(board_stops.reset_time(message), said, message)
        # Only a usage limit resets, and the time can be in the details.
        self.assertIsNone(agent_claude.stop_failure({"error": "server_error", "last_assistant_message": "It resets 3pm"})["resets"])
        self.assertEqual(agent_claude.stop_failure({"error": "rate_limit", "last_assistant_message": "Rate limit", "error_details": "resets at 3pm"})["resets"], "3pm")

    def test_only_claude_code_has_the_event(self):
        events = {name: json.loads((PLUGIN / path).read_text())["hooks"] for name, path in (("claude", "hooks/stop_failure.json"), ("codex", "codex/hooks.json"), ("bob", "bob/hooks/hooks.json"))}
        self.assertIn("board_hooks.py\" failed --agent claude", events["claude"]["StopFailure"][0]["hooks"][0]["command"])
        self.assertEqual(json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["hooks"], "./hooks/stop_failure.json")
        self.assertNotIn("StopFailure", events["codex"])
        self.assertNotIn("StopFailure", events["bob"])


    def test_hooks_json_names_only_events_an_older_claude_code_knows(self):
        """Claude Code 2.1.77 and older drops a plugin's whole hooks file for one event it does not know: with StopFailure
        (2.1.78) in hooks.json, such a session lost the start and the end-of-turn hook too. Tried with 2.1.77 on 2026-12-23. A newer
        event goes in a file of its own, named in plugin.json, so that an old version loses that file alone."""
        known = {"PreToolUse", "PostToolUse", "PostToolUseFailure", "Notification", "UserPromptSubmit", "SessionStart", "SessionEnd", "Stop", "SubagentStart", "SubagentStop",
                 "PreCompact", "PostCompact", "PermissionRequest", "Setup", "TeammateIdle", "TaskCompleted", "Elicitation", "ElicitationResult", "ConfigChange", "WorktreeCreate",
                 "WorktreeRemove", "InstructionsLoaded"}  # as 2.1.77 lists them in its own error
        self.assertLessEqual(set(json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]), known)


    def test_a_tracking_card_needs_no_waiter(self):
        cards = [{"owner": "beta", "state": "blocked", "team": {"role": "sender"}}, {"owner": "gamma", "state": "blocked", "team": {"track": {}}}, {"owner": "delta", "state": "idle", "team": {"role": "recipient"}}, {"owner": "eps", "state": "idle"}]
        self.assertEqual(board_hooks.needing_a_waiter("home", cards, []), {"home", "delta", "eps"})


class SignInTest(unittest.TestCase):
    NOW = datetime(2027, 1, 16, 9, 0, tzinfo=timezone.utc)

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="sign-in-"))
        (self.folder / "bin").mkdir()
        environment = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.folder / "registry"), "PATH": str(self.folder / "bin") + ":/usr/bin:/bin", "RIVER_BOARD_AGENT": "claude",
                                                   "ANTHROPIC_API_KEY": "sk-" + "secret"})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(board_sign_in.VARIABLE, None)

    def claude(self, ends, more=""):
        """A stand-in `claude` that notes how it was called and prints a status with this line."""
        (self.folder / "status").write_text(STATUS.format(ends) if ends else "Login method: API key\n")
        script = self.folder / "bin/claude"
        script.write_text("#!/bin/sh\necho \"$* key=$ANTHROPIC_API_KEY\" >> '" + str(self.folder / "calls") + "'\n" + more + "cat '" + str(self.folder / "status") + "'\n")
        script.chmod(0o755)

    def calls(self):
        path = self.folder / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def test_three_days_before_and_one_look_a_day(self):
        self.claude("between 2027-01-19 and 2027-01-22 (2027-01-22T03:12:14.469Z)")
        day = timedelta(days=1)
        self.assertIsNone(board_sign_in.reminder(self.NOW - day, wait=True))  # the 15th: four days before
        self.assertEqual(board_sign_in.reminder(self.NOW, wait=True), {"from": "2027-01-19", "until": "2027-01-22"})
        self.assertEqual(board_sign_in.reminder(self.NOW + 6 * day, wait=True)["until"], "2027-01-22")  # its last day
        self.assertIsNone(board_sign_in.reminder(self.NOW + 7 * day, wait=True))
        self.assertEqual(set(self.calls()), {"auth status --text key="})  # the login alone, no key of the server's

    def test_a_board_asks_once_a_day_whatever_the_answer(self):
        for ends in ("between 2027-01-19 and 2027-01-22", None):
            with self.subTest(ends):
                (self.folder / "calls").unlink(missing_ok=True), (self.folder / "registry/sign_in.json").unlink(missing_ok=True)
                self.claude(ends)
                for hours in (0, 1, 23):
                    board_sign_in.reminder(self.NOW + timedelta(hours=hours), wait=True)
                self.assertEqual(len(self.calls()), 1)
                board_sign_in.reminder(self.NOW + timedelta(hours=25), wait=True)
                self.assertEqual(len(self.calls()), 2)

    def test_only_the_line_is_kept(self):
        self.claude("any day now, by 2027-01-17")
        self.assertEqual(board_sign_in.reminder(self.NOW, wait=True), {"from": "2027-01-16", "until": "2027-01-17"})
        kept = "".join(path.read_text() for path in (self.folder / "registry").rglob("*") if path.is_file())
        self.assertIn("any day now, by 2027-01-17", kept)
        for word in ("example.com", "Paint Works", "Max"):
            self.assertNotIn(word, kept)

    def test_no_line_no_command_and_the_switch(self):
        self.assertIsNone(board_sign_in.reminder(self.NOW, wait=True))  # no `claude` at all
        (self.folder / "registry/sign_in.json").unlink()
        self.claude("in a while")
        self.assertIsNone(board_sign_in.reminder(self.NOW, wait=True))
        (self.folder / "registry/sign_in.json").unlink(), (self.folder / "calls").unlink()
        with mock.patch.dict(os.environ, {board_sign_in.VARIABLE: "off"}):
            self.assertIsNone(board_sign_in.reminder(self.NOW, wait=True))
        with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "bob"}):
            self.assertIsNone(board_sign_in.reminder(self.NOW, wait=True))
        self.assertEqual(self.calls(), [])

    def test_a_status_that_hangs_does_not_hold_up_the_page(self):
        self.claude("any day now, by 2027-01-17", more="sleep 3\n")
        begun = time.monotonic()
        self.assertIsNone(board_sign_in.reminder(self.NOW))
        self.assertLess(time.monotonic() - begun, 1)
        self.assertTrue(wait_until(lambda: board_sign_in.reminder(self.NOW), 10))
        self.assertEqual(len(self.calls()), 1)


if __name__ == "__main__":
    unittest.main()
