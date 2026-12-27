"""Tests of river-board 0.45.0: a state the board does not know, the phone push of a recurring card's result, and the small
defects of the digest, the push line, the snapshot and `check`.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_results_0450.py
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import CLI, NODE, BoardTest, wake_lines, wait_until

import board
import board_cards
import board_digest
import board_push
import board_server
import mirror

DAILY = {"every": "daily", "at": "09:00", "tz": "UTC"}
SID = "d7141425-45a8-43a5-a8ac-ca21cb4db7d7"


def ago(**time):
    return (datetime.now(timezone.utc) - timedelta(**time)).strftime("%Y-%m-%dT%H:%M:%SZ")


def put(collection, doc_id, **data):
    return {"op": "set", "collection": collection, "doc_id": doc_id, "data": data}


def change(collection, doc_id, **data):
    return {"op": "update", "collection": collection, "doc_id": doc_id, "data": data}


class StateTest(BoardTest):
    def test_an_unknown_state_is_refused_with_what_to_use(self):
        self.start_server()
        for state in ("claude", "need", "active", "You", "", 3, ["you"]):
            status, answer = self.write(put("streams", "a", no=1, title="A", state=state))
            self.assertEqual(status, 400, state)
            self.assertIn("you, running, blocked, idle, parked, done, incoming", answer["error"])
            self.assertIn("The agent works on it: running.", answer["error"])
        self.assertEqual(self.call("GET", "/api/docs/streams")[1]["docs"], [])
        for state in ("you", "running", "idle", "done", "incoming", None):
            self.assertEqual(self.write(put("streams", "a", no=1, title="A", state=state))[0], 200, state)
        self.assertEqual(self.write(put("streams", "b", no=2, title="No state"))[0], 200)
        said = self.cli("update", "streams", "a", "--data", '{"state": "claude"}')
        self.assertNotEqual(said.returncode, 0)
        self.assertIn("The agent works on it: running.", said.stderr)
        self.assertEqual(self.write(change("streams", "a", state="active", title="New"))[0], 400)
        self.assertEqual(self.call("GET", "/api/docs/streams/a")[1]["data"]["title"], "A")

    def test_a_card_that_has_one_stays_readable_and_writable(self):
        self.start_server()
        self.assertEqual(self.restore_write(put("streams", "a", no=1, title="A", state="claude", updatedAt=ago(hours=1)))[0], 200)
        self.assertEqual(self.write(change("streams", "a", title="B"))[0], 200)
        self.assertEqual(self.write(put("streams", "a", no=1, title="C", state="claude"))[0], 200)  # a whole card written back
        self.assertEqual(self.write(change("streams", "a", state="need"))[0], 400)
        self.assertRegex(self.cli("check").stdout, r"W1 C: the board does not know the state 'claude'\. .* The page shows it under Idle\.")
        self.assertEqual(self.write(change("streams", "a", state="running"))[0], 200)

    def test_a_snapshot_with_one_restores(self):
        self.start_server()
        saved = Path(tempfile.mkdtemp(prefix="board-test-")) / "snapshot.json"
        saved.write_text(json.dumps({"title": "Old", "takenAt": ago(), "collections": {"streams": [{"id": "a", "data": {"no": 1, "title": "A", "state": "claude"}}], "items": []}}))
        self.assertEqual(self.cli("restore", str(saved)).returncode, 0)
        self.assertEqual(self.call("GET", "/api/docs/streams/a")[1]["data"]["state"], "claude")

    def test_the_states_are_the_pages_and_the_phones(self):
        order = json.loads(board_server.PAGE.read_text().split("const STATE_ORDER = ", 1)[1].split(";", 1)[0])
        self.assertEqual(set(board_cards.STATES), set(order))
        self.assertLessEqual(set(mirror.STATE_ORDER), set(order))


class PressTest(BoardTest):
    PRESS = "0123456789abcdef01234567"

    def test_the_same_press_makes_one_document(self):
        self.start_server()
        self.write(put("streams", "a", no=1, title="A", state="idle"))
        add = lambda text, press=self.PRESS: {"op": "add", "collection": "items", "press": press, "data": {"stream": "a", "kind": "question", "askedBy": "you", "title": text, "status": "answered"}}
        answers = []
        presses = [threading.Thread(target=lambda: answers.append(self.write(add("Stop")))) for _ in range(6)]
        [thread.start() for thread in presses], [thread.join() for thread in presses]
        self.assertEqual([(status, answer["results"][0]["id"]) for status, answer in answers], [(200, self.PRESS)] * 6)
        self.assertEqual(sorted(answer["results"][0].get("again", False) for _, answer in answers), [False] + [True] * 5)
        # A session read it in between: the press again brings nothing back.
        self.write(change("items", self.PRESS, status="closed"))
        status, answer = self.write(put("streams", "b", no=2, title="B"), add("Stop"), put("streams", "c", no=3, title="C"))
        self.assertEqual([(result["id"], result.get("again", False)) for result in answer["results"]], [("b", False), (self.PRESS, True), ("c", False)])
        items = self.call("GET", "/api/docs/items")[1]["docs"]
        self.assertEqual([(doc["data"]["status"], doc["data"]["n"]) for doc in items], [("closed", 1)])
        for press in ("short", "../../../etc", 7, ["a"], self.PRESS.upper()):
            self.assertEqual(self.write(add("x", press))[0], 400, press)
        self.assertEqual(self.write(add("Go on", "f" * 24))[0], 200)


class NoAnswerTest(BoardTest):
    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_press_without_an_answer_ends_and_says_so(self):
        """The page's own calls, under node, with a server that takes the request and never answers. The limit is shortened."""
        self.start_server()
        script = """
const text = require("fs").readFileSync(process.argv[3], "utf8").replace("WAIT_MS = 20000", "WAIT_MS = 200");
globalThis.window = globalThis; globalThis.EventSource = class { addEventListener() {} };
const paths = []; let hangs = true;
globalThis.fetch = (path, options) => { paths.push(path); return hangs ? new Promise((done, no) => { if (options && options.signal) options.signal.addEventListener("abort", () => no(new DOMException("aborted", "AbortError"))); }) : Promise.resolve({ ok: true, status: 200, json: async () => ({ results: [{ id: "x" }], reply: "ok" }) }); };
eval(text);
const outcome = (promise) => Promise.race([promise.then(() => "answered", (e) => e.noAnswer ? "no answer" : String(e)), new Promise(done => setTimeout(() => done("waits"), 900))]);
(async () => {
  const db = await window.claude.use("db"), team = window.board.team, result = {};
  const calls = { note: () => db.collection("items").add({ a: 1 }, "0123456789abcdef01234567"), answer: () => db.doc("items/q").update({ a: 1 }), batch: () => db.batch([]), look: () => db.doc("meta/board").get(), lease: () => db.doc("meta/board").acquire({ holder: "h", ttlMs: 1 }),
    send: () => team.send({}), sendItem: () => team.sendItem({}), reply: () => team.reply({}), done: () => team.done({}), explain: () => window.board.explain({}), track: () => team.track({}) };
  for (const [name, call] of Object.entries(calls)) result[name] = await outcome(call());
  hangs = false; result.after = await outcome(calls.note());
  console.log(JSON.stringify(result)); process.exit(0);
})();
"""
        result = self.run_node(script)
        waits = {name: result.pop(name) for name in ("explain", "track")}
        self.assertEqual((result.pop("after"), waits), ("answered", {"explain": "waits", "track": "waits"}))
        self.assertEqual(set(result.values()), {"no answer"}, result)


class ResultPushTest(BoardTest):
    """A recurring card W63 whose person ticked `push`, and what its runs open."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.recurring()

    def recurring(self, push=True, card="rec", no=63):
        repeat = dict(DAILY, **({} if push is None else {"push": push}))
        self.assertEqual(self.write(put("streams", card, no=no, title="Nightly check", state="parked", repeat=repeat, waitingOn="the next run", due="2099-01-01T09:00:00Z", atDue="check"))[0], 200)

    def run_opens(self, sub, parent="rec", no=63, title="Two builds failed", **more):
        """What a session writes for a run with findings (SKILL.md, a run, step 8). Returns the ask's id."""
        name = parent + "-" + str(sub)
        self.assertEqual(self.write(put("streams", name, no=no, sub=sub, parent=parent, title=title, state="you", run={"at": ago(), "missed": 0}, updatedAt=ago()))[0], 200)
        ask = dict({"stream": name, "kind": "action", "askedBy": "claude", "title": "Look at it", "options": ["Seen"], "runFindings": True, "status": "open", "order": 1}, **more)
        self.assertEqual(self.write(put("items", "ask-" + name, **ask))[0], 200)
        return "ask-" + name

    def item(self, item_id):
        return self.call("GET", "/api/docs/items/" + item_id)[1]["data"]

    def push(self, *args):
        done = self.cli("push-text", "--session", "home", *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def waits(self, session="home", seconds=6):
        """The lines a waiter wakes with, or None when it does not wake."""
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", session], stdout=subprocess.PIPE, text=True)
        self.processes.append(waiter)
        try:
            lines = wake_lines(waiter.communicate(timeout=seconds)[0])
        except subprocess.TimeoutExpired:
            waiter.kill()
            waiter.communicate()
            lines = None
        self.assertTrue(wait_until(lambda: not self.call("GET", "/api/ping")[1]["sessions"], 10))
        return lines

    def test_a_result_wakes_the_home_session_once_and_pushes_one_line(self):
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True)
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
        ask = self.run_opens(6)
        head, line = wake_lines(waiter.communicate(timeout=10)[0])
        self.assertIn("1 result of a recurring card waits for its phone push.", head)
        told = json.loads(line)
        self.assertEqual((told["result"], told["ask"], told["item"]), (True, "W63.6-A1", ask))
        # What to do stands in the line itself, for a session that read an older skill.
        self.assertTrue(told["todo"].endswith("board.py push-text " + ask) and "PushNotification" in told["todo"])
        self.assertEqual(self.push(ask), "W63.6 result: Two builds failed")
        self.assertEqual(self.push(ask), "")
        self.assertIsNone(self.waits(seconds=3))

    def test_the_waiter_wakes_only_for_a_result_nobody_pushed_in_time(self):
        """The session whose run it was pushes at the end of its turn: the home session's waiter must not cost a turn for it."""
        self.assertEqual(subprocess.run([sys.executable, "-c", "import board_results; print(board_results.WAKE_AFTER)"], cwd=CLI.parent, capture_output=True, text=True,
                                        env={key: value for key, value in os.environ.items() if key != "RIVER_BOARD_RESULT_WAKE_SECONDS"}).stdout.strip(), "0:03:00")
        with mock.patch.dict(os.environ, {"RIVER_BOARD_RESULT_WAKE_SECONDS": "5"}):
            waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True)
            self.processes.append(waiter)
            self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
            pushed = self.run_opens(1)
            self.assertEqual(self.push(pushed), "W63.1 result: Two builds failed")
            time.sleep(8)
            self.assertIsNone(waiter.poll())
            begun = time.monotonic()
            self.run_opens(2)
            told = wake_lines(waiter.communicate(timeout=20)[0])
            self.assertGreater(time.monotonic() - begun, 3.5)
            self.assertLess(time.monotonic() - begun, 9)  # at its time, not at the stream's next ping
            self.assertEqual([json.loads(line)["item"] for line in told[1:]], ["ask-rec-2"])

    def test_both_the_tick_and_the_cog_give_one_push(self):
        self.write(put("meta", "settings", pushKinds={"results": True}))
        ask = self.run_opens(1)
        self.assertEqual(self.push("--card", "rec-1"), "W63.1 result: Two builds failed")  # the run's session, for the cog
        self.assertEqual((self.push("--card", "rec-1"), self.push(ask)), ("", ""))
        self.assertIsNone(self.waits(seconds=3))
        self.recurring(push=None, card="plain", no=64)  # the cog alone works as before
        self.run_opens(1, parent="plain", no=64)
        self.assertEqual(self.push("--card", "plain-1"), "W64.1 result: Two builds failed")

    def test_without_the_tick_and_without_findings_nobody_wakes(self):
        for n, push in enumerate((None, False)):
            self.recurring(push=push, card="off" + str(n), no=70 + n)
            ask = self.run_opens(1, parent="off" + str(n), no=70 + n)
            self.assertNotIn("resultAt", self.item(ask))
        self.assertEqual(self.push("ask-off0-1"), "W70.1 needs you: W70.1-A1 Look at it")  # an ask, as before
        self.assertNotIn("resultAt", self.item(self.run_opens(2, runFindings=None)))  # an ask that is not the run's own
        self.assertIsNone(self.waits(seconds=3))

    def test_nothing_is_lost_until_it_is_read_or_old(self):
        ask = self.run_opens(1)
        self.assertIsNone(self.waits(session="other", seconds=3))  # the home session's alone
        self.assertIsNotNone(self.waits())
        self.assertIsNotNone(self.waits())  # not pushed yet: the next waiter hears of it too
        self.write(change("items", ask, resultAt=ago(hours=11, minutes=50)))
        self.assertIsNotNone(self.waits())
        self.write(change("items", ask, resultAt=ago(hours=12, minutes=10)))
        self.assertIsNone(self.waits(seconds=3))
        self.write(change("items", ask, resultAt=ago(minutes=5)), put("reads", "rec-1", at=ago(minutes=1)))
        self.assertIsNone(self.waits(seconds=3))
        self.assertEqual(self.push(ask), "")
        # Read before the run added to it is not read.
        self.write(put("reads", "rec-1", at=ago(minutes=30)), change("items", ask, pushedAt=None))
        self.assertIsNotNone(self.waits())
        self.write(change("streams", "rec", repeat={"push": False}))
        self.assertIsNone(self.waits(seconds=3))

    def test_asks_and_a_result_in_one_turn(self):
        ask = self.run_opens(1)
        self.write(put("streams", "w1", no=1, title="Plan", state="you"), put("items", "q", stream="w1", kind="question", askedBy="claude", title="Which?", status="open", order=1))
        self.assertEqual(self.push("q", ask), "W1 needs you: W1-Q1 Which?")
        self.assertIsNone(self.item(ask)["pushedAt"])  # its own line comes with the next wake
        self.assertEqual(self.push(ask), "W63.1 result: Two builds failed")
        # An approval asked on the result card itself speaks for the result.
        second = self.run_opens(2)
        self.write(put("items", "ok", stream="rec-2", kind="decision", askedBy="claude", title="Merge it?", status="open", order=2))
        self.assertEqual(self.push("ok", second), "W63.2 needs you: W63.2-D2 Merge it?")
        self.assertIsNotNone(self.item(second)["pushedAt"])

    def test_the_line_starts_the_phone_reads_as_an_asks_does(self):
        self.write(put("meta", "mirror", wanted=True, handledWanted=True, state="published", format="db", slug="s", url="https://claude.ai/x", shellVersion=mirror.SHELL_VERSION))
        self.assertEqual(self.push(self.run_opens(1)), "W63.1 result: Two builds failed https://claude.ai/x")
        self.assertIn("pushAt", self.call("GET", "/api/docs/meta/mirror")[1]["data"])

    def test_the_schedule_takes_the_new_key(self):
        self.assertEqual(self.write(change("streams", "rec", repeat={"push": "yes"}))[0], 400)
        self.assertEqual(self.write(change("streams", "rec", repeat={"at": "10:00"}))[0], 200)
        self.assertIs(self.call("GET", "/api/docs/streams/rec")[1]["data"]["repeat"]["push"], True)  # an older page's edit keeps the tick


class DigestPushTest(unittest.TestCase):
    NOW = datetime(2031, 3, 3, 9, 0, tzinfo=timezone.utc)

    def item_of_a_run(self, push=True, **cards):
        folder = Path(tempfile.mkdtemp(prefix="board-digest-"))
        (folder / "board.json").write_text(json.dumps({"mode": "local", "session": "home"}))
        store = board_server.Store(folder / "data", folder / "board.json")
        store.write([put("streams", "digest", no=9, title="Morning digest", repeat=dict(DAILY, by="server", paused=False, push=push), state="idle", readAt="2031-03-03T09:00:00Z"),
                     put("meta", "board", lastNo=9, digestCard="digest")] + [put("streams", key, **card) for key, card in cards.items()])
        board_digest.run_card(store, store.get("streams", "digest"), self.NOW, self.NOW, None)
        return next(doc["data"] for doc in store.listing("items"))

    def test_the_digest_the_server_writes(self):
        shed = {"no": 1, "title": "Shed", "state": "running", "updatedAt": "2031-03-03T08:00:00Z"}
        item = self.item_of_a_run(w1=shed)
        self.assertIsNone(item["pushedAt"])
        self.assertTrue(item["resultAt"])
        self.assertNotIn("resultAt", self.item_of_a_run(push=False, w1=shed))
        self.assertNotIn("resultAt", self.item_of_a_run())  # a digest with nothing in it


class DefectTest(BoardTest):
    def test_a_digest_says_what_changed(self):
        card = lambda name, no, **more: dict({"id": name, "no": no, "title": "Card", "updatedAt": "2026-12-22T17:42:00Z"}, **more)
        line = lambda key, minute, text, who="claude": {"id": key, "stream": "b", "who": who, "at": "2026-12-22T17:" + minute + ":00Z", "text": text}
        talk = [line("t1", "40", "Older."), line("t2", "41", "The gate is green.\nMore."), line("t3", "50", "Mine", "you")]
        cards = [card("a", 1, state="idle", news="Shipped it."), card("b", 2, state="idle"), card("c", 3, state="running", running="the suite"), card("d", 4, state="blocked", blocked="Waiting on Iris"),
                 card("e", 5, state="parked", waitingOn="a run", due="2099-01-01T00:00:00Z"), card("f", 6, state="idle", next="ship it"), card("g", 7), card("h", 8, state="claude"), card("i", 9, state="you"), card("j", 10, state="done")]
        digest = board_digest.build({"meta": [], "streams": cards, "items": [], "reads": [], "talk": talk}, datetime(2026, 12, 23, 7, tzinfo=timezone.utc), datetime(2026, 12, 22, 7, tzinfo=timezone.utc))
        said = {item["card"]: item["reason"] for item in next(section for section in digest["sections"] if section["key"] == "unread")["entries"]}
        self.assertEqual(said, {"W1": "Shipped it.", "W2": "The gate is green.", "W3": "now running: the suite", "W4": "now blocked: Waiting on Iris", "W5": "now parked, waiting on a run", "W6": "now idle: next, ship it",
                                "W7": "now idle", "W8": "has a state the board does not know, claude", "W9": "now needs you", "W10": "now done"})
        # A line of a chat never goes to the phone page, in the digest neither.
        own = json.dumps(board_digest.own_part(digest))
        self.assertNotIn("The gate is green", own)
        self.assertIn("a new line in its chat", own)

    def test_only_a_runs_card_is_a_result(self):
        cards = {"w20": {"id": "w20", "no": 20, "state": "idle"}, "off": {"id": "off", "no": 20, "sub": 11, "parent": "w20", "state": "done", "title": "Spin-off"},
                 "rec": {"id": "rec", "no": 63, "repeat": DAILY, "state": "parked"}, "run": {"id": "run", "no": 63, "sub": 1, "parent": "rec", "state": "you"},
                 "moved": {"id": "moved", "no": 70, "state": "you", "run": {"at": ago()}}}
        self.assertEqual({key: board_push.card_kind(card, cards) for key, card in cards.items()}, {"w20": None, "off": "done", "rec": "due", "run": "results", "moved": "results"})
        everything = {"streams": list(cards.values()), "items": [], "meta": [{"id": "settings", "pushKinds": {"done": True}}]}
        self.assertEqual(board_push.card_push_text(everything, ["off", "run"]), "W20.11 done: Spin-off")

    def test_a_snapshot_names_who_wrote(self):
        self.start_server()
        bob = "b0b0b0b0-1"
        self.call("POST", "/api/seen", {"sid": bob, "event": "start", "agent": "bob", "folder": "/x", "session": "bob"})
        self.call("POST", "/api/seen", {"sid": SID, "event": "start", "agent": "claude", "folder": "/x", "session": "home"})
        line = lambda key, **more: put("talk", key.replace(" ", "-"), **dict({"stream": "shed", "kind": "update", "text": key, "at": ago()}, **more))
        status, answer = self.write(
            put("streams", "shed", no=1, title="Shed", state="idle", owner="bob"), put("streams", "home", no=2, title="Home", state="idle"),
            put("items", "q", stream="shed", kind="question", title="Which?", status="closed", recommend="The red", answer="Painted."),
            line("by bob", who="claude", sid=bob), line("by a guest", who="claude", sid=SID), line("by nobody known", who="claude"),
            line("by iris", who="team", by={"id": "iris", "name": "Iris"}, passedOn=ago()), line("by me", who="you"), line("at home", stream="home", who="claude"))
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.cli("snapshot").returncode, 0)
        text = (self.project / ".claude/board/open.md").read_text()
        for who, said in (("Bob", "by bob"), ("Claude", "by a guest"), ("Bob", "by nobody known"), ("Iris", "by iris"), ("You", "by me"), ("Claude", "at home")):
            self.assertIn(" UTC, " + who + ", update: " + said, text)
        self.assertIn("Bob recommends: The red", text)
        self.assertIn("Bob: Painted.", text)

    def test_check_quotes_the_whole_wait(self):
        found = lambda text: board.waits_on({"id": "a"}, text, {"streams": []})
        self.assertEqual(found("Test it again when 0.45.0 is on your board."), "\"when 0.45.0 is on your board\"")
        self.assertEqual(found("Go on once v1.2 is out. Then rest."), "\"once v1.2 is out\"")
        self.assertEqual(found("After the run; then stop"), "\"After the run\"")
        long = found("when " + "the paint is dry and " * 10)
        self.assertLessEqual(len(long), board.WAIT_WORDS_MAX + 2)
        self.assertGreater(len(long), 90)
        self.assertTrue(long.endswith("...\""))


if __name__ == "__main__":
    unittest.main()
