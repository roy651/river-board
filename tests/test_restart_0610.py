"""Tests of the restart of a session on the Claude Code installed since (0.61.0, board_restart.py): which session gets the dot, what the page says
is at work in it, and that a press restarts that one session alone, once, and only while it is as the page showed it. A stand-in for `claude` is first on the PATH, and the plugin's own
hooks tell the board what a session does. Also the waiter that starts in the middle of an update.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_restart_0610.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from disc_people import Person
from test_board import CHROME, CLI, SKILL, BoardTest, stand_in, status_line_json, wait_until
import board_hooks
import board_meters
import board_restart

HOOKS = SKILL / "board_hooks.py"
HOME, DOCS, OTHER = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002", "cccccccc-0000-4000-8000-000000000003"
OLD, NEW = "2.1.99", "2.1.358"   # as text the old one is above
HELPER = {"id": "a1", "type": "subagent", "status": "running", "description": "Check the forms"}
COMMAND = {"id": "b1", "type": "shell", "status": "running", "description": "Run the shop's tests", "command": "make tests TOKEN=abc"}
WATCH = {"id": "c1", "type": "monitor", "status": "running", "description": "Errors in the log", "command": "tail -f log"}
WAITER = {"id": "d1", "type": "shell", "status": "running", "description": "Wait for the board", "command": "python3 /x/board.py wait --session home"}

CLAUDE = """import json, os, sys
from pathlib import Path
here, given = Path(%r), sys.argv[1:]
with open(here / "given", "a") as log:
    log.write(json.dumps([given, os.environ.get("PATH")]) + "\\n")
if given == ["--version"]:
    print((here / "version").read_text() + " (Claude Code)")
elif given == ["agents", "--json"]:
    if (here / "silent").exists():
        sys.exit("no answer")
    print((here / "agents").read_text())
elif given[0] == "respawn":
    if (here / "refuses").exists():
        sys.exit("Session is busy elsewhere")
    if (here / "slow").exists():
        import time
        time.sleep(20)
    print("restarted " + given[1])
"""


class RestartCase(BoardTest):
    MORE = {}   # of the server's environment

    def setUp(self):
        super().setUp()
        self.claude = Path(tempfile.mkdtemp(prefix="board-claude-"))
        self.addCleanup(shutil.rmtree, self.claude, ignore_errors=True)
        (self.claude / "claude.py").write_text(CLAUDE % str(self.claude))
        stand_in(self.claude / "claude", self.claude / "claude.py")
        os.environ.update(PATH=str(self.claude) + os.pathsep + os.environ["PATH"], RIVER_BOARD_RESTART_LOOK_SECONDS="0.1", RIVER_BOARD_AGENT="claude", **self.MORE)   # BoardTest puts the environment back
        (self.claude / "version").write_text(NEW)
        self.agents(home={}, docs={})
        self.start_server()
        self.write(*({"op": "set", "collection": "streams", "doc_id": name, "data": {"title": title, "state": "idle", "no": no, "owner": owner}}
                     for name, title, no, owner in (("w1", "The cart", 1, "home"), ("w2", "The guide", 2, "docs"))))
        self.events, stream = self.open_stream("page")
        self.addCleanup(stream.close)
        for name, sid in (("home", HOME), ("docs", DOCS)):
            self.listen(name, sid)

    def agents(self, **sessions):
        """What `claude agents` lists: {home, docs}, each with what differs from an idle session in the background. None: it is not listed."""
        ids = {"home": HOME, "docs": DOCS}
        listed = [dict({"pid": 1, "id": ids[name][:8], "cwd": str(self.project), "kind": "background", "sessionId": ids[name], "name": name, "status": "busy", "state": "working"}, **more)
                  for name, more in sessions.items() if more is not None]
        (self.claude / "agents").write_text(json.dumps(listed))

    def listen(self, name, sid, *session):
        """Its waiter, below a process of its own that stands for the session when one is given."""
        waiter = subprocess.Popen([*session, sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", name], stdout=subprocess.DEVNULL, env=dict(os.environ, CLAUDE_CODE_SESSION_ID=sid))
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: name in self.call("GET", "/api/ping")[1]["sessions"], 15), name + " does not listen")
        return waiter

    def runs_on(self, version, sid=HOME):
        board_meters.feed(status_line_json(self.project, sid, version=version))

    def hook(self, event, sid=HOME, **said):
        done = subprocess.run([sys.executable, str(HOOKS), event, "--agent", "claude"], input=json.dumps(dict({"session_id": sid, "cwd": str(self.project)}, **said)), text=True, capture_output=True, timeout=30,
                              env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project)))
        self.assertEqual(done.returncode, 0)
        return done.stdout

    def ends_turn(self, *tasks, sid=HOME, crons=(), **said):
        return self.hook("stop", sid, background_tasks=[WAITER, *tasks], session_crons=list(crons), **said)

    def shown(self):
        told = [body for name, body in list(self.events) if name == "listening"]
        return told[-1]["restarts"] if told else {"installed": None, "sessions": {}}  # another event of the stream may come first

    def session(self, name="home"):
        return self.shown()["sessions"].get(name) or {}

    def is_old(self, name="home"):
        return self.session(name).get("old") is True

    def is_seen(self, sid=HOME):
        """Its start reaches the board, as at every start of a session with these hooks."""
        self.hook("start", sid, source="resume")

    def now(self, session="home", shown=None):
        """Restart now, on a panel that shows this look, or a fresh one."""
        status, found = self.press("now", session, mark=(shown or self.look(session))["mark"])
        self.assertEqual(status, 200, found)
        return found

    def press(self, act, session="home", headers=None, **body):
        origin = {"Origin": "http://127.0.0.1:" + str(self.info["port"])}
        return self.call("POST", "/api/restart", dict({"page": True, "session": session, "act": act}, **body), headers=origin if headers is None else headers)

    def look(self, session="home"):
        status, found = self.press("look", session)
        self.assertEqual(status, 200, found)
        return found

    def restarts(self):
        """[what it was given, its PATH] of each call of the stand-in that restarts something."""
        given = self.claude / "given"
        return [entry for entry in map(json.loads, given.read_text().splitlines()) if "respawn" in entry[0]] if given.exists() else []

    def stays(self, condition, seconds=1):
        self.assertFalse(wait_until(lambda: not condition(), seconds))


class DotTest(RestartCase):
    def test_only_a_running_session_on_an_older_version_has_it(self):
        self.runs_on(OLD)
        self.runs_on(NEW, DOCS)
        self.assertTrue(wait_until(self.is_old, 10), self.shown())
        self.assertEqual(self.shown(), {"installed": NEW, "sessions": {"home": {"runs": OLD, "old": True, "state": "", "why": "", "at": ""}}})
        (self.claude / "version").write_text("2.1.98")   # an older one was put in its place, which the board sees by the program's file
        os.utime(self.claude / "claude", (1, 1))
        self.assertTrue(wait_until(lambda: self.shown()["installed"] == "2.1.98", 10))
        self.assertEqual(self.shown()["sessions"], {})

    def test_the_version_is_asked_once_and_never_on_a_board_without_one(self):
        asked = lambda: [entry for entry in map(json.loads, (self.claude / "given").read_text().splitlines()) if entry[0] == ["--version"]] if (self.claude / "given").exists() else []
        self.stays(lambda: not asked())
        self.runs_on(NEW)
        self.assertTrue(wait_until(asked, 10))
        self.stays(lambda: len(asked()) == 1)

    def test_a_session_that_is_gone_has_none(self):
        self.processes[1].kill()   # the waiter of the set-up, which has no session of its own above it
        self.assertTrue(wait_until(lambda: "home" not in self.call("GET", "/api/ping")[1]["sessions"], 15))
        session = self.listen("home", HOME, sys.executable, "-c", "import subprocess, sys, time; subprocess.run(sys.argv[1:]); time.sleep(60)")
        self.runs_on(OLD)
        self.assertTrue(wait_until(self.is_old, 10))
        self.write({"op": "set", "collection": "items", "doc_id": "a1", "data": {"stream": "w1", "kind": "decision", "title": "Red?", "status": "answered", "answer": "Yes", "askedBy": "claude", "repliedAt": "2026-12-30T10:00:00Z"}})
        self.assertTrue(wait_until(lambda: "home" not in self.call("GET", "/api/ping")[1]["sessions"], 15))   # its waiter ended with a reply, as many times a day
        self.stays(self.is_old)
        session.kill()
        session.wait()
        self.assertTrue(wait_until(lambda: not self.is_old(), 15))

    def test_versions_go_by_their_numbers(self):
        above = board_restart.is_above
        self.assertEqual([above("2.1.358", "2.1.99"), above("2.2.0", "2.1.358"), above("2.1.1", "2.1")], [True] * 3)
        self.assertEqual([above("2.1.358", "2.1.358"), above("2.1.99", "2.1.358"), above("", "2.1"), above("2.1", ""), above("2.1", None), above("two", "1.0"), above("3.0\n", "1.0")], [False] * 7)


class WorkTest(RestartCase):
    def test_what_is_at_work_comes_from_the_hooks(self):
        self.assertEqual({key: self.look()[key] for key in ("known", "turn", "tasks", "wakeups", "place")}, {"known": False, "turn": "", "tasks": [], "wakeups": 0, "place": "background"})
        self.hook("prompt", prompt="Look at the cart")
        self.assertTrue(self.look()["turn"])
        self.ends_turn(HELPER, COMMAND, WATCH, {"type": "new kind", "description": "x" * 200}, dict(HELPER, status="completed"), crons=[{"id": "e1"}])
        found = self.look()
        self.assertEqual((found["known"], found["turn"], found["wakeups"]), (True, "", 1))
        self.assertEqual(found["tasks"], [{"kind": "helper", "what": "Check the forms"}, {"kind": "command", "what": "Run the shop's tests"}, {"kind": "watch", "what": "Errors in the log"}, {"kind": "task", "what": "x" * 80}])
        self.hook("prompt", prompt="<task-notification>\n<task-id>d1</task-id>")   # its waiter woke it
        self.assertTrue(self.look()["turn"])
        self.hook("start", source="compact")   # in the middle of the turn
        self.assertEqual((bool(self.look()["turn"]), len(self.look()["tasks"]), self.look()["seen"]), (True, 4, False))
        self.hook("start", source="resume")
        self.assertEqual((self.look()["turn"], self.look()["known"], self.look()["tasks"], self.look()["seen"]), ("", False, [], True))

    def test_a_turn_that_our_own_hook_keeps_going_still_runs(self):
        transcript = self.project / "talk.jsonl"
        transcript.write_text("\n".join(json.dumps(line) for line in (
            {"type": "user", "timestamp": "2026-12-30T10:00:00Z", "origin": {"kind": "human"}, "promptSource": "typed", "message": {"role": "user", "content": "Is the cart done?"}},
            {"type": "assistant", "timestamp": "2026-12-30T10:00:05Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "Yes."}]}})) + "\n")
        self.processes[1].kill()
        self.assertTrue(wait_until(lambda: "home" not in self.call("GET", "/api/ping")[1]["sessions"], 15))
        said = self.hook("stop", background_tasks=[], transcript_path=str(transcript), last_assistant_message="Yes.")
        self.assertIn("is not running", said)   # it is told to start its waiter, and goes on with that
        self.assertTrue(self.look()["turn"])

    def test_the_turn_after_one_that_failed_is_named(self):
        """A waiter or a helper woke the session: no prompt of the person and no waiter took the mark of the stop away yet."""
        self.hook("prompt", prompt="Go on")
        self.hook("failed", error="rate_limit")
        stopped = lambda: self.call("GET", "/api/sessions")[1]["records"][HOME].get("stopped")
        self.assertTrue(wait_until(stopped, 15))
        self.assertEqual(self.look()["turn"], "")
        self.hook("prompt", prompt="<task-notification>\n<task-id>b1</task-id>")
        self.assertTrue(self.look()["turn"])
        self.assertIsNone(stopped())

    def test_after_an_esc_claude_code_says_idle_and_that_counts(self):
        self.ends_turn(HELPER, crons=[{"id": "e1"}])
        self.hook("prompt", prompt="Go on")
        self.agents(home={"status": "idle"}, docs={})
        self.assertTrue(self.look()["turn"])   # it began a moment ago
        self.assertTrue(wait_until(lambda: not self.look()["turn"], 15, 0.5))
        self.assertEqual((self.look()["tasks"], self.look()["wakeups"], self.look()["known"]), ([], 1, True))

    def test_a_second_board_hears_that_the_turn_goes_on(self):
        """The board of the session's folder says that the waiter is gone. A board elsewhere on which the conversation listened too gets that turn as well."""
        sent = []
        with mock.patch.multiple(board_hooks, stop=lambda hook: "go on", sight_recorded_boards=lambda event, hook: sent.append(event), offer_session=lambda *_: None, works_again=lambda _: None,
                                 server_of=lambda hook: (None, HOME, None, None, None, None)):
            board_hooks.run("stop", {}, [""])
        self.assertEqual(sent, ["stop", "turn"])

    def test_the_record_for_the_page_has_neither_the_work_nor_the_path(self):
        self.hook("start", source="startup")
        self.ends_turn(HELPER)
        kept = json.loads((self.project / ".claude" / "board" / "sessions.json").read_text())[HOME]
        self.assertEqual((kept["path"], kept["work"]["tasks"][0]["kind"]), (os.environ["PATH"], "helper"))
        self.assertEqual(set(self.call("GET", "/api/sessions")[1]["records"][HOME]) & {"path", "work", "turn"}, set())


class PressCase(RestartCase):
    def setUp(self):
        super().setUp()
        self.is_seen()
        self.is_seen(DOCS)
        self.runs_on(OLD)
        self.runs_on(OLD, DOCS)
        self.assertTrue(wait_until(lambda: self.is_old() and self.is_old("docs"), 10))

    def begins(self, session="home", shown=None):
        """A press that restarts it, once the pages heard of that."""
        self.assertNotIn("changed", self.now(session, shown))
        self.assertTrue(wait_until(lambda: self.session(session).get("state") == "restarting", 5), self.session(session))

    def given(self):
        return [given for given, _ in self.restarts()]


class PressTest(PressCase):
    def test_now_restarts_this_one_with_the_path_it_had(self):
        os.environ["PATH"] += os.pathsep + "/its/own"
        self.is_seen()
        self.begins()
        self.assertTrue(wait_until(self.restarts, 10))
        self.assertEqual(self.restarts(), [[["respawn", HOME[:8]], os.environ["PATH"]]])
        self.is_seen()
        self.assertTrue(wait_until(lambda: self.session().get("state") == "done", 10), self.session())
        self.assertFalse(self.is_old())   # what its status line said before counts no more
        self.assertEqual((self.is_old("docs"), self.session("docs")["state"]), (True, ""))
        time.sleep(1.1)   # the meters have whole seconds
        self.runs_on(OLD)
        self.assertTrue(wait_until(self.is_old, 10))   # it came back on the old one all the same, and the person can try again
        self.assertEqual(self.session()["state"], "")

    def test_what_changed_since_the_page_showed_it_restarts_nothing(self):
        self.ends_turn()
        for change in (lambda: self.hook("prompt", prompt="Go on"), lambda: self.ends_turn(HELPER), lambda: self.ends_turn(HELPER, WATCH), lambda: self.agents(home={"status": "waiting"}, docs={}),
                       lambda: self.agents(home={"kind": "interactive"}, docs={})):
            shown = self.look()
            change()
            found = self.now(shown=shown)
            self.assertEqual(found["changed"], "Something has changed, look again.")
            self.assertEqual({key: found[key] for key in found if key != "changed"}, self.look())   # the new state, to press on
        self.assertEqual((self.press("now")[1]["changed"], self.press("now", mark="")[1]["changed"]), ("Something has changed, look again.",) * 2)
        self.assertEqual((self.restarts(), self.session()["state"]), ([], ""))

    def test_a_name_that_went_to_another_conversation_restarts_neither(self):
        self.ends_turn()
        shown = self.look()
        self.processes[1].kill()
        self.assertTrue(wait_until(lambda: "home" not in self.call("GET", "/api/ping")[1]["sessions"], 15))
        self.listen("home", OTHER)
        self.is_seen(OTHER)
        self.ends_turn(sid=OTHER)
        self.runs_on(OLD, OTHER)
        (self.claude / "agents").write_text((self.claude / "agents").read_text().replace(HOME, OTHER).replace(HOME[:8], OTHER[:8]))
        self.assertIn("changed", self.now(shown=shown))
        self.stays(lambda: not self.restarts())

    def test_one_that_is_up_to_date_by_now_is_not_restarted(self):
        shown = self.look()
        time.sleep(1.1)
        self.runs_on(NEW)   # the person restarted it by hand
        self.assertIn("changed", self.now(shown=shown))
        self.stays(lambda: not self.restarts())

    def test_one_whose_start_no_hook_saw_is_not_restarted(self):
        """It ran when the plugin was updated: there is no PATH to hand back, and turns that its waiter began are not known."""
        path = self.project / ".claude" / "board" / "sessions.json"
        self.processes[0].terminate()
        self.processes[0].wait()
        records = json.loads(path.read_text())
        del records[HOME]["path"]
        path.write_text(json.dumps(records))
        self.start_server()
        self.assertTrue(wait_until(lambda: "home" in self.call("GET", "/api/ping")[1]["sessions"], 15))
        self.hook("prompt", prompt="Go on")
        self.ends_turn()
        self.assertFalse(self.look()["seen"])
        self.assertTrue(wait_until(lambda: self.press("now", mark=self.look()["mark"])[0] == 409, 10))   # once the server knows the versions
        self.is_seen()
        self.assertTrue(self.look()["seen"])
        self.assertNotIn("changed", self.now())
        self.assertTrue(wait_until(self.restarts, 10))

    def test_one_conversation_under_two_names_is_restarted_once(self):
        self.listen("cart", HOME)
        self.assertTrue(wait_until(lambda: self.is_old("cart"), 10))
        self.ends_turn()
        shown = self.look()
        self.begins(shown=shown)
        self.now("cart", shown)
        self.assertEqual((self.session()["state"], self.session("cart")["state"]), ("restarting",) * 2)
        self.assertTrue(wait_until(self.restarts, 10))
        self.is_seen()
        self.assertTrue(wait_until(lambda: self.session("cart").get("state") == "done", 10))
        self.assertIn("changed", self.now("cart", self.look("cart")))   # a window that is behind
        self.stays(lambda: len(self.restarts()) == 1)

    def test_one_that_cannot_be_restarted_says_why(self):
        for agents in ({"home": {"kind": "interactive"}}, {"home": None}):
            self.agents(**agents)
            self.assertEqual(self.press("now", mark=self.look()["mark"])[0], 409)
        for unclear in ("--all", None):
            self.agents(home={"id": unclear})
            self.now()
            self.assertTrue(wait_until(lambda: self.session().get("why") == "Claude Code gave no id for it.", 10), self.session())
        self.assertEqual(self.restarts(), [])
        self.agents(home={})
        (self.claude / "refuses").touch()
        self.now()
        self.assertTrue(wait_until(lambda: self.session().get("why") == "Session is busy elsewhere", 10), self.session())
        self.assertEqual((self.session()["state"], self.is_old()), ("failed", True))   # a clear no: the person can press again
        (self.claude / "silent").touch()
        self.assertEqual((self.look()["place"], self.press("now", mark=self.look()["mark"])[0]), ("", 409))

    def test_only_the_page_may_press_and_it_names_a_session_of_the_board(self):
        mark = self.look()["mark"]
        for headers, more in (({}, {}), (None, {"page": False}), ({"Origin": "http://127.0.0.1:1"}, {}), ({}, {"phone": True})):
            for act in ("look", "now"):
                self.assertEqual(self.press(act, headers=headers, mark=mark, **more)[0], 403)
        for name in ("--all", HOME, HOME[:8], "", None, ["home"]):
            self.assertEqual(self.press("now", name, mark=mark)[0], 404, name)
        for act in ("all", "quiet", "cancel", None):
            self.assertEqual(self.press(act, mark=mark)[0], 400)
        self.press("now", id="--all", sid=DOCS, mark=mark)   # what else it says is not looked at
        self.assertTrue(wait_until(self.restarts, 10))
        self.assertEqual(self.given(), [["respawn", HOME[:8]]])


class StillGoingTest(PressCase):
    """A restart whose command did not end in time, or whose session is not there again yet."""
    MORE = {"RIVER_BOARD_HELPER_SECONDS": "4", "RIVER_BOARD_RESTART_SECONDS": "15"}

    def test_a_slow_command_is_not_called_a_failure_and_no_second_one_runs(self):
        (self.claude / "slow").touch()
        self.ends_turn()
        shown = self.look()
        self.begins(shown=shown)
        self.assertTrue(wait_until(self.restarts, 10))
        time.sleep(5)   # the board gave the command up by now
        self.assertEqual(self.session()["state"], "restarting")
        self.now(shown=shown)
        self.is_seen()
        self.assertTrue(wait_until(lambda: self.session().get("state") == "done", 10), self.session())
        self.assertEqual(len(self.restarts()), 1)

    def test_one_that_does_not_come_back_can_be_pressed_again_after_the_time(self):
        self.begins()
        self.stays(lambda: self.session()["state"] == "restarting", 2)
        self.processes[0].terminate()   # also over a restart of the board's server
        self.processes[0].wait()
        self.start_server()
        self.events, stream = self.open_stream("page")
        self.addCleanup(stream.close)
        self.assertTrue(wait_until(lambda: self.events and self.session().get("state") == "restarting", 10))
        self.assertTrue(wait_until(lambda: self.session().get("state") == "failed", 30))
        self.assertIn("did not start again within two minutes", self.session()["why"])
        self.assertTrue(wait_until(self.is_old, 10))
        self.now()
        self.assertTrue(wait_until(lambda: len(self.restarts()) == 2, 10))


class MiddleOfAnUpdateTest(BoardTest):
    """A waiter that starts while an update writes the plugin's files: a new board.py beside an old board_cards.py."""

    def setUp(self):
        super().setUp()
        self.skill = self.skill_copy("0.61.0").parent
        self.cards = (self.skill / "board_cards.py").read_text()
        (self.skill / "board_cards.py").write_text(self.cards.replace("def last_sub_write(", "def an_older_name("))
        os.environ["RIVER_BOARD_BEGIN_AGAIN_SECONDS"] = "1.5"

    def run_command(self, *command):
        process = subprocess.Popen([sys.executable, str(self.skill / "board.py"), "--project", str(self.project), *command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        return process

    def test_it_starts_once_more_and_listens(self):
        waiter = self.run_command("wait", "--session", "home")
        time.sleep(0.7)
        (self.skill / "board_cards.py").write_text(self.cards)
        said = []
        self.assertTrue(wait_until(lambda: said.append(waiter.stdout.readline()) or said[-1], 20))
        self.assertTrue(said[0].startswith("Listening on Test"), said)
        self.adopt_server()
        self.assertIsNone(waiter.poll())   # the same process, which its session waits for

    def test_it_does_so_once_and_no_other_command_does(self):
        for command, tries in ((("wait", "--session", "home"), 2), (("status",), 1)):
            began = time.monotonic()
            process = self.run_command(*command)
            _, errors = process.communicate(timeout=30)
            self.assertEqual((process.returncode, errors.count("Traceback")), (1, 1), errors)
            self.assertIn("last_sub_write", errors)
            self.assertEqual(time.monotonic() - began >= 1.5, tries == 2)


class NoteWakeTest(BoardTest):
    """A team note wants only its phone push. While the person is at the board's page it does not end the waiter."""

    def at_the_page(self, active):
        self.assertEqual(self.call("POST", "/api/presence", {"page": "abcdefgh", "active": active})[0], 200)

    def test_it_waits_until_the_person_leaves_the_page(self):
        settings = Path(os.environ["HOME"]) / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"agentPushNotifEnabled": True}))
        self.start_server()
        self.at_the_page(True)
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True)
        self.processes.append(waiter)
        self.assertTrue(waiter.stdout.readline().startswith("Listening on"))
        for number, name in enumerate(("Avery", "Blake"), 1):
            self.write({"op": "set", "collection": "streams", "doc_id": "note-" + name, "data": {"title": "A note", "state": "idle", "no": number, "owner": "home"}},
                       {"op": "set", "collection": "items", "doc_id": "note-" + name, "data": {"stream": "note-" + name, "kind": "team", "askedBy": "team", "by": {"id": name, "name": name}, "title": "A note", "status": "open", "pushedAt": None}})
        self.assertFalse(wait_until(lambda: waiter.poll() is not None, 2))
        self.at_the_page(False)
        said, _ = waiter.communicate(timeout=10)
        self.assertTrue(said.startswith("2 team notes wait for their phone push."), said)   # one wake for both


class PageOf(Person):
    """The person's own board, without a team."""

    def go(self, hash=""):
        self.browser.send("Page.navigate", self.page, url="http://127.0.0.1:" + str(self.member.info["port"]) + "/" + hash)
        self.until("state.loaded >= 7 && state.canWrite && state.streams.length", 40)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class PageTest(PressCase):
    PART = "document.querySelector('.restartpart')"

    def setUp(self):
        super().setUp()
        self.page = PageOf(self, self, "the person")
        self.page.until("document.querySelectorAll('#boardTabs .restartdot').length === 2")

    def part(self):
        return self.page.run("return [...%s.querySelectorAll('p, li, button')].map(e => e.matches('li') && e.querySelector('pre') ? e.firstChild.textContent + ' ' + e.querySelector('pre').textContent : e.textContent);" % self.PART)

    def picture(self, name):
        if os.environ.get("RESTART_PICTURES"):
            self.page.picture(Path(os.environ["RESTART_PICTURES"]) / name)

    def test_the_dot_opens_the_panel_which_says_what_ends_and_restarts(self):
        page = self.page
        self.ends_turn(HELPER, COMMAND, WATCH, crons=[{"id": "e1"}, {"id": "e2"}])
        chosen = page.run("return chosenTab();")
        page.click("#boardTabs .restartdot")
        page.until(self.PART + ".querySelector('#restart-now')")
        self.assertEqual(page.run("return [chosenTab(), document.getElementById('sessionTitle').textContent];"), [chosen, "home"])
        self.assertEqual(self.part(), [
            "This session runs on Claude Code 2.1.99, and 2.1.358 is installed. A restart brings it to the new one and keeps the conversation.", "At work in it now:",
            "1 helper (Check the forms): it starts again by itself, but a command it runs now is cut off.", "1 watch (Errors in the log): it ends. The session has to start it again.",
            "1 command in the background (Run the shop's tests): it goes on.", "2 planned wake-ups: they stay.", "Restart now"])
        self.picture("restart_1280.png")
        for width, dark, name in ((900, False, "restart_900.png"), (400, False, "restart_400.png"), (1280, True, "restart_dark.png")):
            page.size(width, 800)
            page.dark(dark)
            self.assertTrue(page.run("const r = sessionDialog.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && sessionDialog.scrollWidth <= sessionDialog.clientWidth;"), name)
            self.picture(name)
        page.run("restartLook.at = Date.now() + 60000;")   # it does not look by itself just now
        self.hook("prompt", prompt="Go on")
        page.press("Restart now")   # the panel does not know of the turn yet
        page.until(self.PART + ".querySelector('.err')")
        self.assertEqual(self.part()[1], "Something has changed, look again.")
        self.assertIn("It is working on something now. That stops, and it may not go on with it by itself. What it started since is not in this list.", self.part())
        self.assertEqual(self.restarts(), [])
        page.press("Restart now")
        page.until("document.getElementById('restart-now').textContent === 'Restarting...' && document.getElementById('restart-now').disabled")
        self.assertTrue(wait_until(self.restarts, 10))
        self.is_seen()
        page.until(self.PART + ".textContent.startsWith('Restarted at')")
        self.assertEqual(self.given(), [["respawn", HOME[:8]]])
        page.key("Escape")
        page.until("document.querySelectorAll('#boardTabs .restartdot').length === 1")

    def test_a_quiet_session_has_one_button_and_the_i_says_it_too(self):
        self.ends_turn(COMMAND, sid=DOCS, crons=[{"id": "e1"}])
        self.assertIn("Claude Code 2.1.358 is installed, and this session runs on 2.1.99. Press for its restart.", self.page.run("return document.getElementById('info-' + ownKey('docs')).getAttribute('aria-label');"))
        self.page.run("openSessionInfo('docs');")
        self.page.until("document.getElementById('restart-now')")
        self.assertEqual(self.part()[1:], ["At work in it now:", "1 command in the background (Run the shop's tests): it goes on.", "1 planned wake-up: it stays.", "Restart now"])
        self.assertTrue(self.page.run("return document.getElementById('restart-now').matches('.primary');"))
        self.ends_turn(sid=DOCS)
        self.page.run("restartLook = null; drawPlacePanel();")
        self.page.until(self.PART + ".textContent.includes('The board sees nothing at work in it.')")

    def test_a_session_in_a_terminal_gets_the_line_to_type(self):
        self.agents(home={"kind": "interactive", "id": None})
        self.page.click("#boardTabs .restartdot")
        self.page.until(self.PART + ".querySelector('ol')")
        part = self.part()
        self.assertEqual(part[1:3], ["It runs in a terminal window, so you restart it there:", "Type /exit there. Its helpers and its commands in the background end with it."])
        self.assertTrue(part[3].startswith("Then run this line: cd ") and part[3].endswith("claude --resume " + HOME + ' "Go on where you were."'), part[3])
        self.assertEqual(part[4], "Copy")
        self.assertTrue(part[5].startswith("A terminal window has a Claude Code of its own") and len(part) == 6, part)
        self.picture("restart_terminal.png")

    def test_a_session_whose_start_the_board_did_not_see_gets_the_line_and_no_button(self):
        self.page.run("const real = window.board.restart; window.board.restart = async (body) => Object.assign(await real(body), { seen: false });")
        self.page.click("#boardTabs .restartdot")
        self.page.until(self.PART + ".querySelector('pre')")
        self.assertEqual(self.part()[1:], ["The board did not see this session start, so it cannot say what a restart would stop. To restart it all the same, type in a terminal:", "Copy"])
        self.assertEqual(self.page.run("return %s.querySelector('pre').textContent;" % self.PART), "claude respawn " + HOME[:8])
        self.picture("restart_unseen.png")

    def test_the_dot_stands_on_the_tab_and_by_the_header_s_chip_only_without_tabs(self):
        self.page.until("document.querySelector('#boardTabs .restartdot')")
        self.assertTrue(self.page.run("return document.getElementById('homeRestart').hidden;"))
        self.page.run("window.boardTabs = () => []; render();")
        self.page.click("#homeRestart")
        self.page.until("panelKey === ownKey(listening.home) && " + self.PART)

    def test_a_file_s_words_are_text(self):
        self.ends_turn(dict(HELPER, description="<img src=x onerror=alert(1)>"))
        self.page.click("#boardTabs .restartdot")
        self.page.until(self.PART + ".querySelector('li')")
        self.assertEqual(self.page.run("return [%s.querySelectorAll('img').length, %s.querySelector('li').textContent];" % (self.PART, self.PART)), [0, "1 helper (<img src=x onerror=alert(1)>): it starts again by itself, but a command it runs now is cut off."])


if __name__ == "__main__":
    unittest.main()
