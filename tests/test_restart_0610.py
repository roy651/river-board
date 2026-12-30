"""Tests of the restart of a session on the Claude Code installed since (0.61.0, board_restart.py): which session gets the dot, what the page says
is at work in it, that a restart hits that one session alone, and that "When it is quiet" waits. A stand-in for `claude` is first on the PATH, and the plugin's own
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

from disc_people import Person
from test_board import CHROME, CLI, SKILL, BoardTest, stand_in, status_line_json, wait_until
import board_meters
import board_restart

HOOKS = SKILL / "board_hooks.py"
HOME, DOCS = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"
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
    print("restarted " + given[1])
"""


class RestartCase(BoardTest):
    def setUp(self):
        super().setUp()
        self.claude = Path(tempfile.mkdtemp(prefix="board-claude-"))
        self.addCleanup(shutil.rmtree, self.claude, ignore_errors=True)
        (self.claude / "claude.py").write_text(CLAUDE % str(self.claude))
        stand_in(self.claude / "claude", self.claude / "claude.py")
        os.environ.update(PATH=str(self.claude) + os.pathsep + os.environ["PATH"], RIVER_BOARD_RESTART_LOOK_SECONDS="0.1", RIVER_BOARD_RESTART_QUIET_SECONDS="0.2",
                          RIVER_BOARD_RESTART_ASK_SECONDS="0.1", RIVER_BOARD_AGENT="claude")   # BoardTest puts the environment back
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
        return [body for name, body in list(self.events) if name == "listening"][-1]["restarts"]

    def session(self, name="home"):
        return self.shown()["sessions"].get(name) or {}

    def is_old(self, name="home"):
        return self.session(name).get("old") is True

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
        self.assertEqual({key: self.look()[key] for key in ("known", "turn", "tasks", "wakeups", "place")}, {"known": False, "turn": False, "tasks": [], "wakeups": 0, "place": "background"})
        self.hook("prompt", prompt="Look at the cart")
        self.assertTrue(self.look()["turn"])
        self.ends_turn(HELPER, COMMAND, WATCH, {"type": "new kind", "description": "x" * 200}, dict(HELPER, status="completed"), crons=[{"id": "e1"}])
        found = self.look()
        self.assertEqual((found["known"], found["turn"], found["wakeups"]), (True, False, 1))
        self.assertEqual(found["tasks"], [{"kind": "helper", "what": "Check the forms"}, {"kind": "command", "what": "Run the shop's tests"}, {"kind": "watch", "what": "Errors in the log"}, {"kind": "task", "what": "x" * 80}])
        self.hook("prompt", prompt="<task-notification>\n<task-id>d1</task-id>")   # its waiter woke it
        self.assertTrue(self.look()["turn"])
        self.hook("start", source="compact")   # in the middle of the turn
        self.assertEqual((self.look()["turn"], len(self.look()["tasks"])), (True, 4))
        self.hook("start", source="resume")
        self.assertEqual((self.look()["turn"], self.look()["known"], self.look()["tasks"]), (False, False, []))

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

    def test_the_record_for_the_page_has_neither_the_work_nor_the_path(self):
        self.hook("start", source="startup")
        self.ends_turn(HELPER)
        kept = json.loads((self.project / ".claude" / "board" / "sessions.json").read_text())[HOME]
        self.assertEqual((kept["path"], kept["work"]["tasks"][0]["kind"]), (os.environ["PATH"], "helper"))
        self.assertEqual(set(self.call("GET", "/api/sessions")[1]["records"][HOME]) & {"path", "work", "turn"}, set())


class PressTest(RestartCase):
    def setUp(self):
        super().setUp()
        self.runs_on(OLD)
        self.runs_on(OLD, DOCS)
        self.assertTrue(wait_until(lambda: self.is_old() and self.is_old("docs"), 10))

    def test_now_restarts_this_one_with_the_path_it_had(self):
        os.environ["PATH"] += os.pathsep + "/its/own"
        self.hook("start", source="startup")
        self.assertEqual(self.press("now"), (200, {}))
        self.assertTrue(wait_until(lambda: self.session().get("state") == "done", 10), self.session())
        self.assertEqual(self.restarts(), [[["respawn", HOME[:8]], os.environ["PATH"]]])
        self.assertFalse(self.is_old())   # what its status line said before counts no more
        self.assertEqual((self.is_old("docs"), self.session("docs")["state"]), (True, ""))
        time.sleep(1.1)   # the meters have whole seconds
        self.runs_on(OLD)
        self.assertTrue(wait_until(self.is_old, 10))   # it came back on the old one all the same, and the person can try again
        self.assertEqual(self.session()["state"], "")

    def test_when_it_is_quiet_waits_for_what_would_end_and_not_for_the_rest(self):
        self.hook("prompt", prompt="Go on")
        self.press("quiet")
        self.stays(lambda: self.session().get("state") == "waits" and not self.restarts())
        for task in (HELPER, WATCH):
            self.ends_turn(task)
            self.stays(lambda: not self.restarts())
        self.ends_turn(COMMAND, crons=[{"id": "e1"}])
        self.assertTrue(wait_until(self.restarts, 10))
        self.assertEqual([given for given, _ in self.restarts()], [["respawn", HOME[:8]]])

    def test_it_waits_a_moment_after_the_end_of_a_turn_and_while_it_asks_something(self):
        self.agents(home={"status": "waiting"}, docs={})
        self.ends_turn()
        self.press("quiet")
        self.stays(lambda: not self.restarts())
        self.assertTrue(self.look()["waiting"])
        self.agents(home={}, docs={})
        self.assertTrue(wait_until(self.restarts, 10))

    def test_a_turn_whose_end_no_hook_told_ends_the_wait_once_claude_code_says_idle(self):
        self.hook("prompt", prompt="Go on")
        self.press("quiet")
        self.stays(lambda: not self.restarts())
        self.agents(home={"status": "idle"}, docs={})
        self.assertTrue(wait_until(self.restarts, 10))

    def test_a_turn_that_begins_at_the_last_moment_is_waited_for(self):
        record = lambda: json.loads((self.project / ".claude" / "board" / "sessions.json").read_text())[HOME]
        self.ends_turn()
        self.agents(home={"status": "waiting"}, docs={})
        self.press("quiet")
        self.assertTrue(wait_until(lambda: self.session().get("state") == "waits", 5))
        # The answers to the last two questions take a while, and the prompt comes meanwhile.
        script = self.claude / "claude.py"
        script.write_text(script.read_text().replace("elif given ==", "elif given == ['agents', '--json'] and not __import__('time').sleep(5) and False:\n    pass\nelif given ==", 1))
        self.agents(home={}, docs={})
        asked = lambda: (self.claude / "given").read_text().count('"agents"')
        before = asked()
        self.assertTrue(wait_until(lambda: asked() >= before + 2, 30))
        self.hook("prompt", prompt="Go on")
        self.assertTrue(record()["turn"])
        self.stays(lambda: not self.restarts(), 7)
        self.assertIn(self.session()["state"], ("waits", "restarting"))
        self.ends_turn()
        self.assertTrue(wait_until(self.restarts, 30))

    def test_cancel_takes_the_wish_back(self):
        self.hook("prompt", prompt="Go on")
        self.press("quiet")
        self.assertTrue(wait_until(lambda: self.session()["state"] == "waits", 5))
        self.press("cancel")
        self.ends_turn()
        self.stays(lambda: not self.restarts())
        self.assertEqual((self.session()["state"], self.is_old()), ("", True))

    def test_one_that_cannot_be_restarted_says_why(self):
        for agents, why in (({"home": {"kind": "interactive"}}, "The session runs in a terminal window. Restart it there."), ({"home": None}, "The session does not run any more."),
                            ({"home": {"id": "--all"}}, "Claude Code gave no id for it."), ({"home": {"id": None}}, "Claude Code gave no id for it.")):
            self.agents(**agents)
            self.press("now")
            self.assertTrue(wait_until(lambda: self.session().get("why") == why, 10), (why, self.session()))
        self.assertEqual(self.restarts(), [])
        self.agents(home={})
        (self.claude / "refuses").touch()
        self.press("now")
        self.assertTrue(wait_until(lambda: self.session().get("why") == "Session is busy elsewhere", 10), self.session())
        self.assertTrue(self.is_old())
        (self.claude / "silent").touch()
        self.press("now")
        self.assertTrue(wait_until(lambda: self.session().get("why") == "Claude Code did not answer.", 10), self.session())

    def test_only_the_page_may_press_and_it_names_a_session_of_the_board(self):
        for headers, more in (({}, {}), (None, {"page": False}), ({"Origin": "http://127.0.0.1:1"}, {}), ({}, {"phone": True})):
            for act in ("look", "now", "quiet", "cancel"):
                self.assertEqual(self.press(act, headers=headers, **more)[0], 403)
        for name in ("--all", HOME, HOME[:8], "", None, ["home"]):
            self.assertEqual(self.press("now", name)[0], 404, name)
        self.assertEqual(self.press("all")[0], 400)
        self.press("now", id="--all", sid=DOCS)   # what else it says is not looked at
        self.assertTrue(wait_until(self.restarts, 10))
        self.assertEqual([given for given, _ in self.restarts()], [["respawn", HOME[:8]]])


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
class PageTest(RestartCase):
    PART = "document.querySelector('.restartpart')"

    def setUp(self):
        super().setUp()
        self.runs_on(OLD)
        self.runs_on(OLD, DOCS)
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
        page.until(self.PART + ".querySelector('#restart-quiet')")
        self.assertEqual(page.run("return [chosenTab(), document.getElementById('sessionTitle').textContent];"), [chosen, "home"])
        self.assertEqual(self.part(), [
            "This session runs on Claude Code 2.1.99, and 2.1.358 is installed. A restart brings it to the new one and keeps the conversation.", "At work in it now:",
            "1 helper (Check the forms): it starts again by itself, but a command it runs now is cut off.", "1 watch (Errors in the log): it ends. The session has to start it again.",
            "1 command in the background (Run the shop's tests): it goes on.", "2 planned wake-ups: they stay.", "Restart now", "When it is quiet"])
        self.picture("restart_1280.png")
        for width, dark, name in ((900, False, "restart_900.png"), (400, False, "restart_400.png"), (1280, True, "restart_dark.png")):
            page.size(width, 800)
            page.dark(dark)
            self.assertTrue(page.run("const r = sessionDialog.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && sessionDialog.scrollWidth <= sessionDialog.clientWidth;"), name)
            self.picture(name)
        page.press("When it is quiet")
        page.until("document.getElementById('restart-cancel')")
        self.assertIn("It restarts when it is quiet: once it has nothing at work that would stop.", self.part())
        page.press("Cancel")
        page.until("document.getElementById('restart-quiet')")
        page.press("Restart now")
        page.until(self.PART + ".textContent.startsWith('Restarted at')")
        self.assertEqual([given for given, _ in self.restarts()], [["respawn", HOME[:8]]])
        page.key("Escape")
        page.until("document.querySelectorAll('#boardTabs .restartdot').length === 1")

    def test_a_quiet_session_has_one_button_and_the_i_says_it_too(self):
        self.ends_turn(COMMAND, sid=DOCS, crons=[{"id": "e1"}])
        self.assertIn("Claude Code 2.1.358 is installed, and this session runs on 2.1.99. Press to restart it.", self.page.run("return document.getElementById('info-' + ownKey('docs')).getAttribute('aria-label');"))
        self.page.run("openSessionInfo('docs');")
        self.page.until("document.getElementById('restart-now')")
        self.assertEqual(self.part()[1:], ["At work in it now:", "1 command in the background (Run the shop's tests): it goes on.", "1 planned wake-up: it stays.", "Restart now"])
        self.assertTrue(self.page.run("return document.getElementById('restart-now').matches('.primary');"))
        self.agents(home={}, docs={"status": "idle"})
        self.page.run("restartLook = null; drawPlacePanel();")
        self.page.until(self.PART + ".textContent.includes('Nothing is at work in it.')")

    def test_a_session_in_a_terminal_gets_the_line_to_type(self):
        self.agents(home={"kind": "interactive", "id": None})
        self.page.click("#boardTabs .restartdot")
        self.page.until(self.PART + ".querySelector('ol')")
        part = self.part()
        self.assertEqual(part[1:3], ["It runs in a terminal window, so you restart it there:", "Type /exit there. Its helpers and its commands in the background end with it."])
        self.assertTrue(part[3].startswith("Then run this line: cd ") and part[3].endswith("claude --resume " + HOME + ' "Go on where you were."'), part[3])
        self.assertEqual(part[4:], ["Copy"])
        self.picture("restart_terminal.png")

    def test_the_dot_by_the_header_s_chip_opens_it_too(self):
        self.page.click("#homeRestart")
        self.page.until("panelKey === ownKey(listening.home) && " + self.PART)

    def test_a_file_s_words_are_text(self):
        self.ends_turn(dict(HELPER, description="<img src=x onerror=alert(1)>"))
        self.page.click("#boardTabs .restartdot")
        self.page.until(self.PART + ".querySelector('li')")
        self.assertEqual(self.page.run("return [%s.querySelectorAll('img').length, %s.querySelector('li').textContent];" % (self.PART, self.PART)), [0, "1 helper (<img src=x onerror=alert(1)>): it starts again by itself, but a command it runs now is cut off."])


if __name__ == "__main__":
    unittest.main()
