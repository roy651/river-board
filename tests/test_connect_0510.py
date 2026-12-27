"""Tests of Connect: a new session offers itself to the board of its folder, the person connects it on the page or sends it away,
and in Claude Code the background hook wakes it (board_offers.py, board_waker.py, board_connect.py and the page's strip).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_connect_0510.py

No agent runs here. The hook gets inputs made after tests/fixtures/claude, a sleeping process stands for Claude Code, and a script
stands for the `claude` command.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

import test_page_0430
import test_team3_page
from test_board import CHROME, SKILL, wait_until
from test_layout_0380 import card, probe_in_frame
from test_sessions import ALPHA_ID, CODEX_ID, OTHER_ID, THIRD_ID, RecordTestBase

sys.path.insert(0, str(SKILL))
import agent_claude  # noqa: E402
import board_offers  # noqa: E402
import board_waker  # noqa: E402

PLUGIN = SKILL.parent.parent
WAKER, HOOKS = SKILL / "board_waker.py", SKILL / "board_hooks.py"
FIXTURE = json.loads((PLUGIN / "tests" / "fixtures" / "claude" / "session_start.json").read_text())


def ago(**time_back):
    return (datetime.now(timezone.utc) - timedelta(**time_back)).strftime("%Y-%m-%dT%H:%M:%SZ")


class ConnectBase(RecordTestBase):
    def session(self):
        """A process that stands for an open Claude Code."""
        process = subprocess.Popen(["sleep", "300"])
        self.processes.append(process)
        return process

    def waker(self, sid=ALPHA_ID, session=None, folder=None, source="startup", title=None, **environment):
        """The background hook of a session, started as hooks.json starts it: with `source` at a start, without after a turn."""
        self.claude = session or self.session()
        hook = dict(FIXTURE, session_id=sid, cwd=str(folder or self.project))
        hook.pop("source", None)
        hook.update({"source": source} if source else {}, **({"session_title": title} if title else {}))
        own = dict(os.environ, CLAUDE_PID=str(self.claude.pid), CLAUDE_PROJECT_DIR=str(folder or self.project), CLAUDE_CODE_ENTRYPOINT="cli", **environment)
        process = subprocess.Popen([sys.executable, str(WAKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=own)
        self.processes.append(process)
        process.stdin.write(json.dumps(hook))
        process.stdin.close()
        process.stdin = None  # communicate() would write to it
        return process

    def said(self, process, seconds=15):
        """(the exit code, what the session hears) once the hook ended."""
        printed, problem = process.communicate(timeout=seconds)
        self.assertEqual(problem, "")
        return process.returncode, printed

    def offers(self):
        """What the page is told, from the event stream's last `listening`."""
        self.call("POST", "/api/connect/look", {})
        events, connection = self.open_stream("page")
        self.assertTrue(wait_until(lambda: any(name == "listening" for name, _ in events), 10))
        connection.shutdown(2)
        connection.close()
        return [payload for name, payload in events if name == "listening"][-1]["offers"]

    def offered(self, sid=ALPHA_ID):
        self.assertTrue(wait_until(lambda: board_offers.offer_of(self.project, sid).get("waker"), 10), "the session did not offer itself")

    def press(self, sid=ALPHA_ID, answer="connect", **more):
        return self.call("POST", "/api/connect", dict({"page": True, "sid": sid, "answer": answer}, **more))

    def set_file(self, name, content):
        (self.project / ".claude" / "board" / name).write_text(json.dumps(content))


class OfferTest(ConnectBase):
    def test_a_new_session_shows_until_it_listens_and_hears_of_the_board_only_after_connect(self):
        self.start_server()
        hook = self.waker(title="Fix the login")
        self.offered()
        [row] = self.offers()
        self.assertEqual((row["sid"], row["agent"], row["title"], row["folder"], row["state"], row["name"], row["reached"]), (ALPHA_ID, "Claude", "Fix the login", "", "new", "home", True))
        time.sleep(2.5)
        self.assertIsNone(hook.poll(), "the hook ended, or woke the session, without a press")
        self.assertEqual(self.press(name=" docs\n work ")[0], 200)
        code, text = self.said(hook)
        self.assertEqual(code, 2)
        self.assertIn("pressed Connect for this session on their board Test (" + str(self.project.resolve()) + ")", text)
        self.assertIn("on that board now as docs work, one of its sessions, beside the home session home", text)
        self.assertIn("board.py --project " + str(self.project.resolve()) + " wait --session 'docs work'\n", text)
        self.assertIn("The person did not type it", text)
        self.assertTrue(text.startswith("river-board: this session works as docs work. "))
        self.assertLess(text.index(" wait --session"), text.index("the skill river-board:board"))   # the name first, which the skill alone does not give
        self.assertEqual([(row["state"], row["name"]) for row in self.offers()], [("connecting", "docs work")])
        # After the turn the hook is armed again and does not say it twice.
        again = self.waker(session=self.claude, source=None)
        time.sleep(2.5)
        self.assertIsNone(again.poll())
        _, waiter = self.waiter_stream("docs work", ALPHA_ID)
        self.assertEqual(self.offers(), [])
        self.close(waiter, "docs work")

    def test_the_later_hook_of_a_session_takes_over_and_a_cleared_session_offers_the_new_conversation(self):
        self.start_server()
        first = self.waker()
        self.offered()
        second = self.waker(session=self.claude, source=None)
        self.assertEqual(self.said(first), (0, ""))
        third = self.waker(OTHER_ID, session=self.claude, source="clear")
        self.assertEqual(self.said(second), (0, ""))
        self.offered(OTHER_ID)
        self.assertEqual([row["sid"] for row in self.offers()], [OTHER_ID])
        self.assertIsNone(third.poll())

    def test_a_process_is_not_woken_for_the_conversation_it_had_before(self):
        """/resume in one window goes to a conversation that was sent away, or that has no board at all."""
        self.start_server()
        elsewhere = Path(tempfile.mkdtemp(prefix="board-none-"))
        for what, folder in (("sent away", None), ("in a folder without a board", elsewhere)):
            with self.subTest(what):
                before = self.waker()
                self.offered()
                if folder is None:
                    board_offers.write_answer(self.project, OTHER_ID, {"answer": "no", "at": ago(hours=1)})
                self.assertEqual(self.said(self.waker(OTHER_ID, session=self.claude, folder=folder, source="resume")), (0, ""))
                self.assertEqual(self.press(name="docs")[0], 404)
                board_offers.write_answer(self.project, ALPHA_ID, {"answer": "connect", "name": "docs", "at": board_offers.now_iso()})
                self.assertEqual(self.said(before), (0, ""))
                board_offers.write_answer(self.project, ALPHA_ID, {})
                self.claude.kill()

    def test_a_hook_that_lost_its_session_while_it_looked_does_not_wake(self):
        board_offers.write_offer(self.project, ALPHA_ID, "claude", self.project, {"source": "startup"}, os.getpid(), waker=os.getpid())
        looking = board_waker.Standby(self.project, ALPHA_ID)
        looking.waiter_gone = lambda now: []

        def what_waits(project, sid, driven):
            board_offers.withdraw_others(project, OTHER_ID, os.getpid())  # the person went to the other conversation just now
            return "home", ["reply i1"]
        with mock.patch.object(board_waker, "what_waits", what_waits):
            self.assertEqual(looking.look(board_offers.offer_of(self.project, ALPHA_ID)), "")
        self.assertEqual(board_offers.offers(self.project), {})  # nor does it write the offer again

    def test_not_this_one_is_kept_by_session_id(self):
        self.start_server()
        hook = self.waker()
        self.offered()
        self.assertEqual(self.press(answer="no")[0], 200)
        self.assertEqual(self.said(hook), (0, ""))
        self.assertEqual(self.offers(), [])
        self.assertEqual(self.said(self.waker(source="resume")), (0, ""))
        self.assertEqual(self.offers(), [])
        self.waker(OTHER_ID)
        self.offered(OTHER_ID)
        self.assertEqual([row["sid"] for row in self.offers()], [OTHER_ID])

    def test_an_offer_goes_with_its_process(self):
        self.start_server()
        hook = self.waker()
        self.offered()
        self.assertEqual(len(self.offers()), 1)
        hook.kill()  # the server sees it without the hook too
        self.claude.kill()
        self.claude.wait()
        self.assertEqual(self.offers(), [])
        self.assertEqual(board_offers.offers(self.project), {})
        self.assertEqual(self.press()[0], 404)
        other = self.waker(OTHER_ID)
        self.offered(OTHER_ID)
        self.claude.kill()
        self.claude.wait()
        self.assertEqual(self.said(other), (0, ""))

    def test_no_offer_from_those_the_person_did_not_open_nor_with_the_switch_off(self):
        elsewhere = Path(tempfile.mkdtemp(prefix="board-none-"))
        self.start_server()
        for what, given in (("Explain or the phone helper", {"RIVER_BOARD_NO_TURNS": "1"}), ("a session the board runs", {"RIVER_BOARD_DRIVEN": str(self.project)}),
                            ("claude -p", {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}), ("no board", {"folder": elsewhere}), ("a Claude Code without CLAUDE_PID", {"CLAUDE_PID": ""})):
            with self.subTest(what):
                given = dict(given)
                folder, entry = given.pop("folder", None), given.pop("CLAUDE_CODE_ENTRYPOINT", None)
                pid = given.pop("CLAUDE_PID", None)
                hook = dict(FIXTURE, session_id=ALPHA_ID, cwd=str(folder or self.project))
                own = dict(os.environ, CLAUDE_PID=str(os.getpid()) if pid is None else pid, CLAUDE_PROJECT_DIR=str(folder or self.project), CLAUDE_CODE_ENTRYPOINT=entry or "cli", **given)
                done = subprocess.run([sys.executable, str(WAKER)], input=json.dumps(hook), capture_output=True, text=True, env=own, timeout=10)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        done = subprocess.run([sys.executable, str(WAKER)], input=json.dumps(dict(FIXTURE, session_id=ALPHA_ID, cwd=str(self.project), agent_id="a1")), capture_output=True, text=True,
                              env=dict(os.environ, CLAUDE_PID=str(os.getpid()), CLAUDE_PROJECT_DIR=str(self.project)), timeout=10)
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertEqual(board_offers.offers(self.project), {})
        waiting = self.waker(OTHER_ID)
        self.offered(OTHER_ID)
        self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"offerSessions": False}})
        self.assertEqual(self.said(waiting), (0, ""))
        self.assertEqual(self.said(self.waker()), (0, ""))
        self.assertEqual(self.offers(), [])

    def test_a_session_that_does_not_listen_in_two_minutes_shows_what_to_type(self):
        self.start_server()
        hook = self.waker()
        self.offered()
        self.press(name="docs")
        self.said(hook)
        board_offers.write_answer(self.project, ALPHA_ID, {"answer": "connect", "name": "docs", "at": ago(seconds=110)})
        self.assertEqual([row["state"] for row in self.offers()], ["connecting"])
        board_offers.write_answer(self.project, ALPHA_ID, {"answer": "connect", "name": "docs", "at": ago(seconds=125)})
        self.assertEqual([(row["state"], row["type"]) for row in self.offers()], [("late", "Work on the board as docs")])
        board_offers.write_answer(self.project, ALPHA_ID, {"answer": "connect", "name": "home", "at": ago(seconds=125)})
        self.assertEqual([row["type"] for row in self.offers()], [agent_claude.BOARD_COMMAND])
        # Try again tells the session once more.
        again = self.waker(session=self.claude, source=None)
        time.sleep(1.5)
        self.assertEqual(self.press(name="docs")[0], 200)
        self.assertEqual(self.said(again)[0], 2)

    def test_a_resumed_conversation_is_not_told_of_an_earlier_press(self):
        self.start_server()
        board_offers.write_answer(self.project, ALPHA_ID, {"answer": "connect", "name": "docs", "at": ago(hours=3)})
        hook = self.waker(source="resume")
        self.offered()
        time.sleep(2.5)
        self.assertIsNone(hook.poll())

    def test_only_the_page_connects_a_session_that_is_open_under_a_free_name(self):
        self.start_server()
        hook = self.waker()
        self.offered()
        self.assertEqual(self.call("POST", "/api/connect", {"sid": ALPHA_ID, "answer": "connect", "name": "docs"})[0], 403)
        self.assertEqual(self.call("POST", "/api/connect/find", {})[0], 403)
        self.assertEqual(self.call("POST", "/api/connect", {"page": True, "sid": ALPHA_ID, "answer": "connect", "name": "docs"}, token="x")[0], 403)
        for body, status in (({"sid": THIRD_ID}, 404), ({"sid": "../answers"}, 404), ({"sid": None}, 404), ({"answer": "yes"}, 400), ({"name": " \n"}, 400), ({"name": 5}, 400)):
            self.assertEqual(self.press(**dict({"name": "docs"}, **body))[0], status, body)
        _, waiter = self.waiter_stream("docs", OTHER_ID)
        self.assertEqual(self.press(name="docs")[0], 409)
        self.close(waiter, "docs")
        self.assertEqual(self.press(name="docs")[0], 409)  # it left a moment ago, as at every reply
        self.assertIsNone(hook.poll())
        self.assertEqual(self.press(name="notes")[0], 200)

    def test_the_name_proposed_is_the_home_sessions_while_nobody_has_it(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "A", "state": "idle", "no": 1, "owner": "Fix the login"}})
        self.waker(title="Fix the login")
        self.offered()
        self.waker(OTHER_ID)
        self.offered(OTHER_ID)
        names = lambda: {row["sid"]: row["name"] for row in self.offers()}
        self.assertEqual(names(), {ALPHA_ID: "home", OTHER_ID: "home"})
        self.press(OTHER_ID, name="home")
        self.assertEqual(names(), {ALPHA_ID: "Fix the login 2", OTHER_ID: "home"})
        self.assertEqual(self.press(ALPHA_ID, name="home")[0], 409)


class StandbyTest(ConnectBase):
    def on_the_board(self, heard, sid=ALPHA_ID):
        """The conversation listened as home until `heard`, and a reply waits on its card."""
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "A", "state": "idle", "no": 1}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "w1", "kind": "note", "askedBy": "me", "title": "Look here", "status": "answered", "reply": "SECRET WORDS", "repliedAt": ago(minutes=2)}})
        _, waiter = self.waiter_stream("home", sid)
        self.close(waiter, "home")
        self.processes[0].terminate()
        self.processes[0].wait()
        records = self.records()
        records[sid]["names"]["home"]["heard"] = heard
        self.set_file("sessions.json", records)
        self.start_server()

    def test_it_wakes_the_session_when_something_waits_and_the_waiter_is_gone(self):
        self.start_server()
        self.on_the_board(ago(minutes=5))
        code, text = self.said(self.waker(source="resume"))
        self.assertEqual(code, 2)
        self.assertIn("something waits for this session on the board Test", text)
        self.assertIn("wait --session home", text)
        self.assertNotIn("SECRET WORDS", text)
        self.assertEqual(self.offers(), [])  # it is on the board already
        # The next wake is not for the same reply.
        again = self.waker(session=self.claude, source=None)
        time.sleep(3)
        self.assertIsNone(again.poll())

    def test_it_stays_silent_while_a_waiter_listens_or_left_a_moment_ago(self):
        self.start_server()
        self.on_the_board(ago(seconds=20))
        hook = self.waker(source="resume")
        time.sleep(3)
        self.assertIsNone(hook.poll())
        hook.kill()
        _, waiter = self.waiter_stream("home", ALPHA_ID)
        records = self.records()
        records[ALPHA_ID]["names"]["home"]["heard"] = ago(minutes=5)
        self.set_file("sessions.json", records)
        listening = self.waker(source="resume")
        time.sleep(3)
        self.assertIsNone(listening.poll())
        listening.kill()
        self.close(waiter, "home")

    def test_a_session_that_never_listened_is_not_looked_after(self):
        self.start_server()
        self.on_the_board(ago(minutes=5), sid=OTHER_ID)
        hook = self.waker()
        time.sleep(3)
        self.assertIsNone(hook.poll())

    def test_how_often_it_says_the_same(self):
        say = board_waker.keys_to_say
        self.assertEqual(say({}, ["a", "b"], 1000), ["a", "b"])
        self.assertEqual(say({"a": [1, 990]}, ["a", "b"], 1000), [])        # wakes stand 30 s apart
        self.assertEqual(say({"a": [1, 900]}, ["a", "b"], 1000), ["b"])
        self.assertEqual(say({"a": [1, 300]}, ["a"], 1000), ["a"])          # once more after ten minutes
        self.assertEqual(say({"a": [2, 300]}, ["a"], 90000), [])            # and then no more


STAND_IN_CLAUDE = """#!/bin/sh
echo "$@" >> "%s"
cat "%s"
"""


class FindTest(ConnectBase):
    def setUp(self):
        super().setUp()
        self.place = Path(tempfile.mkdtemp(prefix="board-claude-"))
        self.asked, self.listed = self.place / "asked", self.place / "listed.json"
        (self.place / "claude").write_text(STAND_IN_CLAUDE % (self.asked, self.listed))
        (self.place / "claude").chmod(0o755)
        (self.place / "ps").write_text("#!/bin/sh\n")  # no other agent runs, whatever runs on this machine (test_find_0530.py has those)
        (self.place / "ps").chmod(0o755)
        os.environ["PATH"] = str(self.place) + os.pathsep + os.environ["PATH"]  # put back by BoardTest's patch

    def test_running_sessions_are_looked_for_only_on_the_press(self):
        below = self.project / "src"
        below.mkdir()
        entry = lambda sid, folder, **more: dict({"sessionId": sid, "cwd": str(folder), "kind": "interactive", "name": "n-" + sid[:1], "startedAt": 1782990000000, "status": "idle", "pid": 1}, **more)
        other_session = self.session()
        self.listed.write_text(json.dumps([entry(ALPHA_ID, self.project), entry(OTHER_ID, below, kind="background", state="blocked", status="waiting", pid=other_session.pid), entry(THIRD_ID, tempfile.gettempdir()),
                                           {"cwd": str(self.project), "kind": "background"}, "x"]))
        self.start_server()
        self.waker()
        self.offered()
        self.assertEqual(len(self.offers()), 1)
        self.assertFalse(self.asked.exists())
        self.assertEqual(self.call("POST", "/api/connect/find", {"page": True}), (200, {"found": 3, "missed": []}))
        self.assertEqual(self.asked.read_text(), "agents --json\n")
        rows = {row["sid"]: row for row in self.offers()}
        self.assertEqual(set(rows), {ALPHA_ID, OTHER_ID, THIRD_ID})
        self.assertEqual((rows[THIRD_ID]["place"], bool(rows[THIRD_ID]["why"])), ("elsewhere", True))
        self.press(THIRD_ID, answer="no")
        self.assertEqual((rows[ALPHA_ID]["title"], rows[ALPHA_ID]["reached"]), ("n-1", True))
        other = rows[OTHER_ID]
        self.assertEqual((other["reached"], other["type"], other["folder"], other["doing"]), (False, "/reload-plugins", "src", "in the background, waits for you"))
        self.assertEqual(self.press(OTHER_ID, name="docs")[0], 409)
        other_session.kill()
        other_session.wait()
        self.assertEqual([row["sid"] for row in self.offers()], [ALPHA_ID])
        # One that was sent away is found again, and the board still does not reach it.
        self.press(answer="no")
        self.call("POST", "/api/connect/find", {"page": True})
        self.press(THIRD_ID, answer="no")
        self.assertEqual({row["sid"]: row["type"] for row in self.offers()}[ALPHA_ID], agent_claude.BOARD_COMMAND)
        self.call("POST", "/api/connect/find", {"page": True, "forget": True})
        self.assertEqual(self.offers(), [])

    def test_a_claude_that_does_not_answer_is_said(self):
        self.listed.write_text("not json")
        self.start_server()
        self.assertEqual(self.call("POST", "/api/connect/find", {"page": True})[0], 502)


class HooksAgentTest(ConnectBase):
    def hook(self, event, sid=CODEX_ID, name="codex", **more):
        """Runs under a shell, as the agent runs it: this test's process stands for the agent."""
        body = dict({"session_id": sid, "cwd": str(self.project), "hook_event_name": event, "model": "m", "transcript_path": None}, **more)
        return subprocess.run(["sh", "-c", '"$0" "$1" ' + event + " --agent " + name + "; exit $?", sys.executable, str(HOOKS)], input=json.dumps(body), capture_output=True, text=True, timeout=20,
                              cwd=str(self.project)).stdout

    def test_a_codex_session_offers_itself_and_connect_names_it(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "A", "state": "idle", "no": 1, "owner": "tools"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "w1", "kind": "note", "askedBy": "me", "title": "Look here", "status": "answered", "reply": "Hello", "repliedAt": ago(minutes=2)}})
        self.assertIn("as session codex", self.hook("start"))
        [row] = self.offers()
        self.assertEqual((row["sid"], row["agent"], row["wakes"], row["name"]), (CODEX_ID, "Codex", False, "codex"))
        self.assertEqual(self.press(CODEX_ID, name="tools")[0], 200)
        self.assertEqual(self.offers(), [])
        self.assertEqual(self.records()[CODEX_ID]["folderSession"], "tools")
        self.assertIn("something waits on the board for session tools", self.hook("prompt", prompt="go on"))
        self.assertEqual(self.offers(), [])

    def test_a_session_the_board_runs_and_one_that_was_sent_away_do_not_offer_themselves(self):
        self.start_server()
        self.hook("start")
        self.press(CODEX_ID, answer="no")
        self.hook("prompt", prompt="go on")
        self.assertEqual(self.offers(), [])
        os.environ["RIVER_BOARD_DRIVEN"] = str(self.project)
        self.hook("start", OTHER_ID)
        self.assertEqual(self.offers(), [])


    def test_the_name_of_a_session_known_by_its_hooks_alone_is_taken_while_it_is_open(self):
        """A board that Codex opened, on a machine where the board cannot run Codex's turns (the tests' boards run no agent)."""
        (self.project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": "Test", "session": "codex"}))
        self.start_server()
        self.hook("start")
        self.assertEqual(self.records()[CODEX_ID]["folderSession"], "codex")
        self.waker(title="Fix the login")
        self.offered()
        names = lambda: {row["sid"]: row["name"] for row in self.offers()}
        self.assertEqual(names(), {CODEX_ID: "codex", ALPHA_ID: "Fix the login"})
        self.assertEqual(self.press(name="codex")[0], 409)
        self.press(CODEX_ID, answer="no")  # sent away it works under its name all the same
        self.assertEqual((names(), self.press(name="codex")[0]), ({ALPHA_ID: "Fix the login"}, 409))
        # With its answer from before and no offer, its next hook says again that it is open.
        board_offers.withdraw(self.project, CODEX_ID)
        self.hook("prompt", prompt="go on")
        self.assertTrue(board_offers.is_open(self.project, CODEX_ID))
        # Its process ended: the name is free at once.
        gone = self.session()
        gone.kill()
        gone.wait()
        board_offers.write_json(board_offers.path_of(self.project, CODEX_ID), dict(board_offers.offer_of(self.project, CODEX_ID), pid=gone.pid))
        self.assertEqual(names(), {ALPHA_ID: "codex"})
        self.assertEqual(self.press(name="codex")[0], 200)

    def test_a_new_conversation_in_the_same_window_takes_the_name_over(self):
        self.start_server()
        self.hook("start")
        self.assertEqual([row["name"] for row in self.offers()], ["codex"])
        self.hook("start", OTHER_ID)
        self.assertEqual([(row["sid"], row["name"]) for row in self.offers()], [(OTHER_ID, "codex")])

    def test_a_session_whose_hooks_wrote_no_offer_yet_holds_its_name_for_ten_minutes(self):
        self.set_file_before_start({CODEX_ID: {"agent": "codex", "folderSession": "home", "prompt": ago(minutes=8)}, OTHER_ID: {"agent": "bob", "folderSession": "docs", "stop": ago(minutes=12)}})
        self.start_server()
        self.waker(title="Fix the login")
        self.offered()
        self.assertEqual([row["name"] for row in self.offers()], ["Fix the login"])
        self.assertEqual((self.press(name="home")[0], self.press(name="docs")[0]), (409, 200))

    def set_file_before_start(self, records):
        (self.project / ".claude" / "board").mkdir(parents=True, exist_ok=True)
        self.set_file("sessions.json", records)


class HooksFileTest(unittest.TestCase):
    def test_the_background_hook_is_never_waited_for_and_passes_only_its_own_wake_on(self):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        found = [hook for event in ("SessionStart", "Stop") for entry in hooks[event] for hook in entry["hooks"] if "board_waker.py" in hook["command"]]
        self.assertEqual(len(found), 2)
        folder = Path(tempfile.mkdtemp(prefix="board-hook-")) / "a plugin"
        script = folder / "skills" / "board" / "board_waker.py"
        script.parent.mkdir(parents=True)
        for hook in found:
            self.assertEqual((hook["async"], hook["asyncRewake"]), (True, True))
            run = lambda: subprocess.run(["sh", "-c", hook["command"]], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(folder)))
            script.unlink(missing_ok=True)
            self.assertEqual((run().returncode, run().stderr), (0, ""))  # Python ends with 2 when a script is missing
            script.write_text("import sys\nprint('wake')\nprint('noise', file=sys.stderr)\nsys.exit(2)\n")
            done = run()
            self.assertEqual((done.returncode, done.stdout, done.stderr), (2, "wake\n", ""))


def offer(sid, **more):
    return dict({"sid": sid, "agent": "Claude", "title": "", "folder": "", "at": ago(minutes=3), "doing": "", "state": "new", "name": "home", "reached": True, "type": "/board", "wakes": True}, **more)


CONNECT_STUB = """
window.board.connect = { answer: async (body) => { calls.push(["answer", body]); if (body.name === "taken") throw new Error("another session works as taken: choose another name"); return {}; },
  find: async (body) => { calls.push(["find", body]); return { found: 2 }; } };
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    team = test_team3_page.PageChromeTest.team
    board = test_page_0430.PageTest.board

    def look(self, offers, script, width=1280, **docs):
        fixture = self.board([card("w1", 1, "running")], **docs)
        fixture["listening"]["offers"] = offers
        stubs = test_team3_page.STUBS
        test_team3_page.STUBS = stubs + CONNECT_STUB
        try:
            return probe_in_frame(self, width, fixture, script, ["--virtual-time-budget=20000"])
        finally:
            test_team3_page.STUBS = stubs

    def test_a_line_per_session_with_connect_and_not_this_one(self):
        rows = [offer(ALPHA_ID, title="<b>Fix</b> the login"), offer(OTHER_ID, state="late", name="docs", type="Work on the board as docs"),
                offer(THIRD_ID, reached=False, type="/reload-plugins", doing="idle"), offer(CODEX_ID, agent="Codex", wakes=False, type="", name="codex")]
        result = self.look(rows, """
const lines = () => [...byId("offers").children].map(l => l.textContent);
const result = { lines: lines(), buttons: buttons(byId("offers")), first: byId("offers").compareDocumentPosition(byId("streams")) & 4 };
const inside = (inner, outer) => { const a = inner.getBoundingClientRect(), b = outer.getBoundingClientRect(); return a.top >= b.top && a.bottom <= b.bottom && a.left >= b.left && a.right <= b.right; };
result.inside = [...byId("offers").querySelectorAll(".offer button")].every(b => inside(b, b.closest(".offer")));
byId("offersMore").click(); await wait(50); result.all = lines().length; result.codex = lines()[3];
const box = byId("offerName-""" + ALPHA_ID + """"); type(box, "taken"); box.focus();
listeningChanged(listening); await wait(20); result.kept = [box.isConnected, document.activeElement === box];
key(box, "Enter"); await wait(50); result.refused = byId("offers").children[0].querySelector(".err").textContent; result.name = byId(box.id).value;
type(byId(box.id), "login"); byId("offerYes-""" + ALPHA_ID + """").click(); await wait(50); result.after = !!byId("offers").querySelector(".err");
byId("offerNo-""" + THIRD_ID + """").click(); byId("offerAgain-""" + OTHER_ID + """").click(); await wait(50);
finish(result);
""")
        self.assertIn("New session in this folder: <b>Fix</b> the login Claude, since ", result["lines"][0])
        self.assertIn("Claude session does not listen as docs yet", result["lines"][1])
        self.assertIn("Type in itWork on the board as docsCopyTry again", result["lines"][1])
        self.assertIn("Running, not on this board: Claude session", result["lines"][2])
        self.assertIn("After this and any message, it shows here with Connect", result["lines"][2])
        self.assertIn("/reload-plugins", result["lines"][2])
        self.assertEqual((result["lines"][3], result["all"], bool(result["first"])), ("1 more session", 5, True))
        self.assertEqual(result["buttons"], ["Connect", "Not this one", "Copy", "Try again", "Not this one", "Copy", "Not this one", "1 more session"])
        self.assertTrue(result["inside"], "a button stands outside its line")
        self.assertIn("Codex reads what you write at its next turn", result["codex"])
        self.assertEqual((result["kept"], result["name"], result["after"]), ([True, True], "taken", False))
        self.assertEqual(result["refused"], "Not done: another session works as taken: choose another name.")
        self.assertEqual([body for name, body in result["calls"] if name == "answer"],
                         [{"sid": ALPHA_ID, "answer": "connect", "name": "taken"}, {"sid": ALPHA_ID, "answer": "connect", "name": "login"},
                          {"sid": THIRD_ID, "answer": "no"}, {"sid": OTHER_ID, "answer": "connect", "name": "docs"}])

    def test_a_connect_at_work_shows_a_wheel(self):
        rows = [offer(ALPHA_ID, name="login"), offer(OTHER_ID, state="connecting", name="docs"), offer(THIRD_ID, state="late", name="work"),
                offer(CODEX_ID, state="joining", name="codex")]
        result = self.look(rows, """
const wheels = (id) => byId(id).querySelectorAll(".wheel").length, line = (i) => byId("offers").children[i];
let release; window.board.connect.answer = (body) => new Promise(done => { release = () => done({}); });
const result = { connecting: [wheels("offers") , line(1).querySelectorAll(".wheel").length, line(1).textContent.includes("This takes up to 20 seconds.")],
  late: [line(2).querySelectorAll(".wheel").length, line(2).textContent.includes("up to 20")], joining: line(3).querySelectorAll(".wheel").length,
  hidden: [...byId("offers").querySelectorAll(".wheel")].every(w => w.getAttribute("aria-hidden") === "true" && w.textContent === "") };
const connect = byId("offerYes-""" + ALPHA_ID + """"); connect.click(); await wait(20);
result.pressed = [connect.disabled, connect.textContent, connect.querySelectorAll(".wheel").length];
const turning = connect.querySelector(".wheel"); result.turns = getComputedStyle(turning).animationName; result.size = getComputedStyle(turning).width;
release(); await wait(50);
result.after = [connect.disabled, connect.textContent];
const again = byId("offerAgain-""" + THIRD_ID + """"); again.click(); await wait(20); result.again = [again.disabled, again.textContent]; release(); await wait(50);
finish(result);
""")
        self.assertEqual(result["connecting"], [1, 1, True])
        self.assertEqual(result["late"], [0, False])
        self.assertEqual(result["joining"], 0)
        self.assertTrue(result["hidden"])
        self.assertEqual(result["pressed"], [True, "Connecting", 1])
        self.assertEqual((result["turns"], result["size"]), ("wheelturn", "14px"))
        self.assertEqual(result["after"], [False, "Connect"])
        self.assertEqual(result["again"], [True, "Connecting"])

    def test_a_pending_connect_stays_pending_through_a_new_drawing(self):
        rows = [offer(ALPHA_ID, name="login"), offer(THIRD_ID, state="late", name="work"), offer(OTHER_ID, name="docs", tab="docs", found=True)]
        result = self.look(rows, """
const asked = []; let settle = {}; window.board.connect.answer = (body) => new Promise((done, failed) => { asked.push(body.sid); settle[body.sid] = { done: () => done({}), failed: () => failed(new Error("busy")) }; });
const yes = () => byId("offerYes-""" + ALPHA_ID + """"), look = (b) => [b.disabled, b.textContent, b.querySelectorAll(".wheel").length], push = () => { offers = JSON.parse(JSON.stringify(offers)); drawOffers(); };
const other = () => { offers = offers.map(o => o.name === "work" ? Object.assign({}, o, { doing: "busy " + asked.length }) : o); drawOffers(); };
const result = { idle: look(yes()) };
yes().click(); await wait(20); other(); result.pushed = look(yes()); yes().click(); key(byId("offerName-""" + ALPHA_ID + """"), "Enter"); await wait(20); result.once = asked.length;
settle[""" + json.dumps(ALPHA_ID) + """].failed(); await wait(20); result.failed = [look(yes()), byId("offers").textContent.includes("Not done: busy")];
yes().click(); await wait(20); push(); result.retry = look(yes()); settle[""" + json.dumps(ALPHA_ID) + """].done(); await wait(20); result.done = [look(yes()), byId("offers").textContent.includes("Not done")];
const late = () => byId("offerAgain-""" + THIRD_ID + """"); late().click(); await wait(20); other(); result.late = look(late()); settle[""" + json.dumps(THIRD_ID) + """].done(); await wait(20); result.lateDone = look(late());
// The same in the panel of a tab.
openSessionInfo("docs"); await wait(20); const again = () => byId("tabconnect-docs"); again().click(); await wait(20); drawPlacePanel(); result.panel = [look(again())]; again().click(); result.line = [look(byId("offerYes-""" + OTHER_ID + """"))]; settle[""" + json.dumps(OTHER_ID) + """].done(); await wait(20); result.panel.push(look(again())); result.line.push(look(byId("offerYes-""" + OTHER_ID + """")));
byId("offerYes-""" + OTHER_ID + """").click(); result.other = look(again()); again().click(); settle[""" + json.dumps(OTHER_ID) + """].done(); await wait(20); result.otherDone = look(again());
result.asked = asked.length; finish(result);
""")
        busy, idle = [True, "Connecting", 1], [False, "Connect", 0]
        self.assertEqual((result["idle"], result["pushed"], result["once"]), (idle, busy, 1))
        self.assertEqual((result["failed"], result["retry"], result["done"]), ([idle, True], busy, [idle, False]))
        self.assertEqual((result["late"], result["lateDone"], result["asked"]), (busy, [False, "Try again", 0], 5))
        self.assertEqual(result["panel"], [busy, [False, "Connect again", 0]])
        self.assertEqual((result["line"], result["other"], result["otherDone"]), ([busy, idle], busy, [False, "Connect again", 0]))

    def test_the_switch_and_the_search_for_running_sessions(self):
        result = self.look([offer(ALPHA_ID)], """
const result = { on: [byId("offerSessions").checked, byId("offers").hidden, byId("findSessions").hidden] };
byId("newStream").click(); byId("findSessions").click(); await wait(50); result.found = byId("offers").lastChild.textContent;
byId("findDone").click(); await wait(50); result.closed = buttons(byId("offers"));
byId("offerSessions").click(); await wait(50);
state.meta = [{ id: "settings", offerSessions: false }]; showOfferSetting(); result.off = [byId("offerSessions").checked, byId("offers").hidden, byId("findSessions").hidden];
finish(result);
""")
        self.assertEqual((result["on"], result["off"]), ([True, False, False], [False, True, True]))
        self.assertEqual(result["found"], "Found 2 running sessions that are not on a board.Close")
        self.assertEqual(result["closed"], ["Connect", "Not this one"])
        self.assertEqual([body for name, body in result["calls"] if name == "find"], [{}, {"forget": True}])
        self.assertIn({"offerSessions": False}, [body for name, body in result["calls"] if name.endswith("meta/settings")])

    def test_it_fits_every_width(self):
        rows = [offer(ALPHA_ID, title="A long title of a session " * 4, folder="a/long/path/below/the/folder"), offer(OTHER_ID, state="late", name="docs", type="Work on the board as docs"), offer(THIRD_ID, reached=False, type="/reload-plugins")]
        for width in (1400, 1000, 700, 390):
            with self.subTest(width):
                result = self.look(rows, 'finish({ wide: document.documentElement.scrollWidth - innerWidth, shown: byId("offers").getBoundingClientRect().height });', width)
                self.assertLessEqual(result["wide"], 0)
                self.assertGreater(result["shown"], 60)


if __name__ == "__main__":
    unittest.main()
