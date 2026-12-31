"""Tests of the ice box: cards put aside without a date, and ideas that need no session yet. On a real board server and with its
command line, in the morning digest, on a real hub, and on the whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_icebox.py
"""

import json
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

import test_board
import test_page_0430
import test_team3_page
import test_team_share
from test_board import CHROME, SKILL, utc_in
from test_hub import wait_until
from test_layout_0380 import card, probe_in_frame
from test_page_0430 import item

sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_cards  # noqa: E402
import board_digest  # noqa: E402
import board_overview  # noqa: E402
import board_push  # noqa: E402
import board_server  # noqa: E402
import board_share  # noqa: E402
import mirror  # noqa: E402
import snapshot  # noqa: E402

BLOCKS = [{"t": "p", "v": "All of the text"}]
TEXT = {"title": "New mug", "summary": "A mug with a river", "news": "Three drafts", "next": "Ask Mia", "blocks": BLOCKS}


class ServerTest(test_board.BoardTest):
    def setUp(self):
        super().setUp()
        self.start_server()
        self.assertEqual(self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test", "lastNo": 40}})[0], 200)

    def put(self, card_id, no, state="idle", **data):
        status, answer = self.write({"op": "set", "collection": "streams", "doc_id": card_id, "data": dict({"no": no, "title": card_id, "state": state, "updatedAt": utc_in(-60)}, **data)})
        self.assertEqual(status, 200, answer)

    def ask(self, item_id, stream, **data):
        self.assertEqual(self.write({"op": "set", "collection": "items", "doc_id": item_id, "data": dict({"stream": stream, "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open"}, **data)})[0], 200)

    def docs(self, collection):
        return {doc["id"]: doc["data"] for doc in self.call("GET", "/api/docs/" + collection)[1]["docs"]}

    def ice(self, card_id, **body):
        return self.call("POST", "/api/ice", dict({"action": "put", "card": card_id}, **body))

    def lines(self, card_id):
        return [(line["who"], line["kind"], line["text"]) for line in sorted(self.docs("talk").values(), key=lambda line: line["at"]) if line["stream"] == card_id]


class PutTest(ServerTest):
    def test_a_parked_card_loses_its_wait_and_keeps_its_text(self):
        due = utc_in(86400)
        self.put("w1", 1, "parked", waitingOn="a run", due=due, atDue="ask", dueHandled="x", parkedBy="you", **{key: value for key, value in TEXT.items() if key != "title"})
        before = self.docs("streams")["w1"]
        status, answer = self.ice("w1")
        self.assertEqual(status, 200, answer)
        after = self.docs("streams")["w1"]
        self.assertEqual((after["state"], after["archived"], after["onIce"], after["readAt"]), ("idle", True, answer["onIce"], answer["onIce"]))
        self.assertEqual([key for key in ("waitingOn", "due", "atDue", "dueHandled", "parkedBy") if after.get(key) is not None], [])
        self.assertEqual({key: after[key] for key in ("title", "summary", "news", "next", "blocks", "no")}, {key: before[key] for key in ("title", "summary", "news", "next", "blocks", "no")})
        self.assertEqual(self.lines("w1"), [("you", "resume", "Moved to your backlog. It was parked until " + due[:16].replace("T", " ") + " UTC, waiting on a run.")])
        self.assertIn("No findings.", self.cli("check").stdout)  # a card that leaves parking owes a resume line

        # Taken off, it is idle with the same text, and later the archive takes it, not the ice box.
        status, answer = self.call("POST", "/api/reopen", {"card": "W1", "text": ""})
        self.assertEqual((status, answer), (200, {"card": "w1", "state": "idle", "woke": False}))
        back = self.docs("streams")["w1"]
        self.assertEqual((back["state"], back["archived"], "onIce" in back, back["blocks"], back["summary"], back["next"]), ("idle", False, False, BLOCKS, TEXT["summary"], TEXT["next"]))
        self.assertEqual((self.lines("w1")[-1], self.docs("items")), (("you", "click", "Moved out of the backlog."), {}))
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"archived": True}})
        self.assertFalse(board_cards.is_on_ice(self.docs("streams")["w1"]))

    def test_a_card_that_comes_back_another_way_is_off_the_ice(self):
        self.put("w1", 1)
        for back in ({"archived": False}, {"onIce": None}):  # Bring back to the board on an older page, and Move to archive in the drawer
            self.ice("w1")
            self.assertIn("onIce", self.docs("streams")["w1"])
            self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": back})
            self.assertNotIn("onIce", self.docs("streams")["w1"])
            self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"archived": False}})
        # An older board brought it back and left the field.
        self.restore_write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "w1", "state": "idle", "archived": False, "onIce": "2026-10-01T10:00:00Z"}})
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"archived": True}})
        self.assertNotIn("onIce", self.docs("streams")["w1"])

    def test_what_does_not_go_on_ice(self):
        due = utc_in(86400)
        self.put("run", 1, "running")
        self.put("blk", 2, "blocked", blocked="Waiting on Mia")
        self.put("you", 3, "you")
        self.ask("a0", "you")
        self.put("asks", 4)
        self.ask("a1", "asks")
        self.put("replied", 5)
        self.ask("a2", "replied", status="answered", reply="Yes", repliedAt=utc_in(-5))
        self.put("weekly", 6, "parked", waitingOn="the next run", due=due, atDue="check", repeat={"every": "daily", "at": "09:00", "tz": "UTC"})
        self.put("track-n1", 7, team={"role": "sender", "noteId": "n1", "to": []})
        self.put("old", 8, "done", archived=True)
        self.put("iced", 9)
        self.ice("iced")
        words = {"run": "W1 is running", "blk": "W2 is blocked", "you": "W3 is your move", "asks": "W4 has an open ask (W4-Q1)", "replied": "W5 has a reply its session has not dealt with (W5-Q1)",
                 "weekly": "W6 runs on a schedule", "track-n1": "W7 is a team card", "old": "W8 is archived", "iced": "W9 is in your backlog already"}
        for card_id, said in words.items():
            status, answer = self.ice(card_id)
            self.assertEqual((status, answer["error"].startswith(said)), (409, True), answer)
        self.assertEqual([card_id for card_id, data in self.docs("streams").items() if "onIce" in data], ["iced"])
        self.assertEqual((self.ice("none")[0], self.ice("run", action="melt")[0]), (404, 400))

    def test_a_session_does_it_with_the_command_and_status_and_snapshot_say_so(self):
        self.put("w1", 1, **{key: value for key, value in TEXT.items() if key != "title"})
        self.put("w2", 2, archived=True)
        self.put("w3", 3, "running", running="At it")
        self.assertNotIn("backlog", self.cli("status").stdout)
        self.assertEqual(self.cli("ice", "W1").returncode, 0)
        self.assertEqual(self.lines("w1"), [("claude", "update", "Moved to your backlog, as you asked.")])
        self.assertIn(": 1 open cards, 1 archived, 1 in the backlog.", self.cli("status").stdout)
        refused = self.cli("block", "W3", "--by", "W1")
        self.assertIn("W1 is in the backlog", refused.stdout + refused.stderr)
        self.assertEqual(self.cli("snapshot").returncode, 0)
        folder = self.project / ".claude" / "board"
        self.assertIn("State: in the backlog since " + utc_in(0)[:8], (folder / "archived.md").read_text())
        self.assertNotIn("A mug with a river", (folder / "open.md").read_text())
        self.assertEqual(self.cli("reopen", "W1").returncode, 0)
        self.assertEqual((self.docs("streams")["w1"]["state"], self.lines("w1")[-1]), ("idle", ("claude", "update", "Moved out of the backlog, as you asked.")))

    def test_a_card_others_wait_on_stays(self):
        self.put("w1", 1)
        self.put("w2", 2, "running")
        self.put("w3", 3, "blocked", blocked="Waiting on W1", blockedBy={"card": "w1", "label": "W1", "title": "w1"})  # by the person
        self.assertEqual(self.cli("block", "W2", "--by", "W1").returncode, 0)
        self.assertEqual(self.ice("w1"), (409, {"error": "W2, W3 wait on this card"}))
        self.write({"op": "update", "collection": "streams", "doc_id": "w3", "data": {"state": "idle"}})
        self.assertEqual(self.ice("w1"), (409, {"error": "W2 waits on this card"}))
        # Set to another state by its session, it waits no more. Nor does a card in the archive.
        self.write({"op": "update", "collection": "streams", "doc_id": "w2", "data": {"state": "running"}})
        self.put("w4", 4, "blocked", archived=True, blocked="Waiting on W1", blockedBy={"card": "w1", "label": "W1", "title": "w1"})
        # A teammate's card with the same id is another card.
        self.write({"op": "update", "collection": "streams", "doc_id": "w3", "data": {"state": "blocked", "blockedBy": {"card": "w1", "member": "alice", "label": "W1", "title": "x"}}})
        self.assertEqual(self.ice("w1")[0], 200)

    def test_a_card_whose_parent_is_gone_goes_on_ice_and_comes_off(self):
        self.put("par", 1)
        for card_id, sub in (("before", 1), ("after", 2)):
            self.put(card_id, 1, sub=sub, parent="par")
        self.assertEqual(self.ice("before")[0], 200)
        self.write({"op": "delete", "collection": "streams", "doc_id": "par"})
        self.assertEqual(self.ice("after")[0], 200)
        for card_id in ("before", "after"):
            self.assertEqual(self.call("POST", "/api/reopen", {"card": card_id})[0], 200)
        self.assertEqual([(card["state"], card["archived"], card["parent"]) for card in self.docs("streams").values()], [("idle", False, "par")] * 2)


class IdeaTest(ServerTest):
    PRESS = "0123456789abcdef01234567"

    def add(self, text, **body):
        return self.call("POST", "/api/ice", dict({"action": "add", "text": text}, **body))

    def test_an_idea_is_a_card_on_ice_and_nobody_hears_of_it(self):
        status, answer = self.add("  A river that freezes in winter ", press=self.PRESS)
        self.assertEqual((status, answer), (200, {"card": self.PRESS, "no": 41}))
        self.assertEqual(self.add("A river that freezes in winter", press=self.PRESS)[1], {"card": self.PRESS, "again": True})
        cards = self.docs("streams")
        self.assertEqual(list(cards), [self.PRESS])
        made = cards[self.PRESS]
        self.assertEqual((made["title"], made["state"], made["no"], made["createdBy"], board_cards.is_on_ice(made), "blocks" in made), ("A river that freezes in winter", "idle", 41, "you", True, False))
        self.assertEqual((self.docs("items"), self.docs("talk"), self.docs("meta")["board"]["lastNo"]), ({}, {}, 41))
        long = "Every card gets a season. " * 8
        second = self.add(long)[1]
        self.assertEqual((second["no"], self.docs("streams")[second["card"]]["title"], self.docs("streams")[second["card"]]["blocks"]), (42, long[:89].strip() + "…", [{"t": "p", "v": long.strip()}]))
        self.assertEqual([self.add(text)[0] for text in ("  ", "x" * 2001)], [400, 400])

    def test_it_lies_in_the_area_it_was_written_in(self):
        self.write({"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [{"id": "lab", "name": "Lab", "session": "beta"}]}})
        card_id = self.add("Try the other model", owner="beta", area="Lab")[1]["card"]
        made = self.docs("streams")[card_id]
        self.assertEqual((made["owner"], made["area"]), ("beta", "Lab"))


class SilentTest(unittest.TestCase):
    """What a card on ice is left out of. Each case holds for the same card off the ice, so none of them is empty."""

    NOW = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
    STAMP = "2026-12-23T08:30:00Z"

    def docs(self, iced):
        ice = {"archived": True, "onIce": self.STAMP} if iced else {}
        return {"meta": [{"id": "board", "title": "Test", "lastNo": 1}], "reads": [], "log": [], "pins": [],
                "streams": [dict({"id": "w1", "no": 1, "title": "Mug", "state": "parked", "waitingOn": "a run", "due": "2026-12-23T08:00:00Z", "atDue": "ask", "news": "Moved", "updatedAt": self.STAMP, "deadline": "2026-12-20"}, **ice)],
                "items": [{"id": "a", "stream": "w1", "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "n": 1}],
                "talk": [{"id": "t", "stream": "w1", "who": "claude", "kind": "update", "text": "Moved on", "at": self.STAMP}]}

    def both(self, look):
        return look(self.docs(False)), look(self.docs(True))

    def test_no_wake_no_push_no_phone_no_list_no_team(self):
        due = lambda docs: [found["id"] for found in board.due_cards(docs, "home", "home", self.NOW)]
        self.assertEqual(self.both(due), (["w1"], []))
        push = lambda docs: [board_push.push_text(docs, ["a"]), board_push.card_push_text(docs, ["w1"])]
        on, off = self.both(push)
        self.assertTrue(on[0])
        self.assertEqual([text or "" for text in off], ["", ""])
        self.assertEqual(self.both(lambda docs: len(mirror.open_cards(docs))), (1, 0))
        listed = lambda docs: [section["key"] for section in board_digest.build(docs, self.NOW, self.NOW - timedelta(days=1), team={"members": [], "cards": {}})["sections"]]
        self.assertEqual(self.both(listed), (["unread", "waiting", "today", "team"], []))
        overview = lambda docs: [found["card"] for found in board_overview.build_input(docs, "today", self.NOW, "home")["cards"]]
        self.assertEqual(self.both(overview), (["W1"], []))
        shared = lambda docs: board_share.exclusion("w1", {"w1": docs["streams"][0]}, {}, "public")
        self.assertEqual(self.both(shared), (None, "archived"))

    def test_a_snapshot_names_it(self):
        words = lambda docs: snapshot.stream_to_md(docs["streams"][0], [], [], snapshot.claude)[2]
        self.assertEqual(self.both(words), ("State: parked. Updated: ", "State: in the backlog since 2026-12-23. Updated: "))


class DigestTest(unittest.TestCase):
    """The line of the first digest of a month, on a fake clock."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="icebox-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.store = board_server.Store(folder / "data", folder / "board.json")
        environment = mock.patch.dict("os.environ", {"TZ": "UTC", "RIVER_BOARD_DIGEST_CARD": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.set("w1", no=1, title="First", state="running")
        self.digest = board_digest.make_digest_card(self.store, self.at(1, 20, 12))

    def at(self, month, day, hour=9, minute=1):
        return datetime(2031, month, day, hour, minute, tzinfo=timezone.utc)

    def set(self, card_id, **data):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": card_id, "data": data}])

    def run_on(self, month, day):
        """(the digest card's line about the ice box or None, its id)."""
        made = board_digest.run_due(self.store, self.at(month, day))
        self.assertEqual(len(made), 1)
        self.result = self.store.get("streams", made[0])["data"]
        return next((block for block in self.result["blocks"] if block.get("cards")), None), made[0]

    def read(self, result):
        ask = next(doc for doc in self.store.listing("items") if doc["data"]["stream"] == result)
        self.store.write([{"op": "update", "collection": "items", "doc_id": ask["id"], "data": {"status": "answered", "choice": "Read"}}])

    def test_once_a_month_the_three_longest(self):
        for no, since in ((5, "2030-11-02"), (6, "2030-09-14"), (7, "2031-01-10"), (8, "2030-12-24")):
            self.set("c%d" % no, no=no, title="Idea %d" % no, state="idle", archived=True, onIce=since + "T10:00:00Z")
        self.set("arch", no=9, title="Archived", state="idle", archived=True, onIce=None)
        self.assertIsNone(self.run_on(1, 21)[0])   # its first run: no month before
        self.assertIsNone(self.run_on(1, 31)[0])
        line, result = self.run_on(2, 1)
        self.assertEqual(line, {"t": "p", "v": "In your backlog longest: W6 Idea 6 (since 2030-09-14), W5 Idea 5 (since 2030-11-02), W8 Idea 8 (since 2030-12-24). Still wanted?", "cards": ["c6", "c5", "c8"]})
        self.assertEqual([block for block in self.result["copyBlocks"] if "ice" in str(block.get("v"))], [])  # not on the phone page
        # Not read: the next digest closes that one and has the line again. Read: not before the next month.
        line, result = self.run_on(2, 2)
        self.assertEqual(line["cards"], ["c6", "c5", "c8"])
        self.read(result)
        self.assertIsNone(self.run_on(2, 3)[0])
        self.assertIsNone(self.run_on(2, 28)[0])
        self.assertIsNotNone(self.run_on(3, 3)[0])  # after days without a server

    def test_nothing_on_ice_says_nothing_all_month(self):
        self.run_on(1, 21)
        self.assertIsNone(self.run_on(2, 1)[0])
        self.set("c5", no=5, title="Late", state="idle", archived=True, onIce="2031-02-01T12:00:00Z")
        self.assertIsNone(self.run_on(2, 2)[0])

    def test_the_command_prints_it(self):
        docs = {"meta": [], "streams": [{"id": "d", "no": 1, "repeat": {"by": "server", "tz": "UTC", "lastRunAt": "2031-01-31T09:00:00Z"}}, {"id": "c", "no": 5, "title": "X" * 80, "archived": True, "onIce": "2030-01-01T00:00:00Z"}]}
        printed = board_digest.render_md(board_digest.build(docs, self.at(2, 1), self.at(1, 31)))
        self.assertIn("## Your backlog\nIn your backlog longest: W5 " + "X" * 49 + "… (since 2030-01-01). Still wanted?", printed)


class TeamTest(unittest.TestCase):
    setUp, joined, answered = test_team_share.SharingTest.setUp, test_team_share.SharingTest.joined, test_team_share.SharingTest.answered

    def test_teammates_lose_it_and_get_it_back(self):
        alice = self.joined("Alice", "admin", cards=[("w1", {"no": 1, "title": "Mug", "state": "idle"}), ("w2", {"no": 2, "title": "Other", "state": "idle"})])
        self.answered(alice, "--all")
        bob = self.joined("Bob")
        self.assertTrue(wait_until(lambda: test_team_share.seen(bob, "alice") == ["w1", "w2"], 40))
        self.assertEqual(alice.call("POST", "/api/ice", {"action": "put", "card": "w1"})[0], 200)
        self.assertEqual(alice.call("POST", "/api/ice", {"action": "add", "text": "Only for me"})[0], 200)
        self.assertTrue(wait_until(lambda: test_team_share.seen(bob, "alice") == ["w2"], 40))
        log = [json.loads(line) for line in (self.hub.data / "changes" / "alice.jsonl").read_text().splitlines()]
        dropped = [line for line in log if line.get("removed")]
        self.assertEqual([(line["card"], line.get("archived")) for line in dropped], [("w1", True)])
        held = "".join(path.read_text() for path in self.hub.data.rglob("*.json*") if path.is_file())
        self.assertEqual(("onIce" in held, "Only for me" in held), (False, False))
        self.assertEqual(alice.call("POST", "/api/reopen", {"card": "w1"})[0], 200)
        self.assertTrue(wait_until(lambda: test_team_share.seen(bob, "alice") == ["w1", "w2"], 40))


ICED = [card("old", 21, "idle", archived=True, onIce="2026-10-01T10:00:00Z", summary="Kept text"), card("new", 22, "idle", archived=True, onIce="2026-12-01T10:00:00Z")]
STUB = """
let refuse = ""; window.board.ice = async (body) => { calls.push(["ice", body]); if (refuse) throw new Error(refuse); return { card: "x" }; }; window.board.reopen = record("reopen", {}); render();
const drawer = () => [...document.querySelectorAll("#ice > *")].map(n => n.dataset.stream), menuOf = (id) => buttons(byId("actionsmenu-" + id));
const open = async (id) => { byId("head-" + id).click(); await wait(30); byId("actions-" + id).click(); await wait(20); };
const place = (id) => { const c = document.querySelector('#streams .stream[data-stream="' + id + '"]'), g = c && c.closest(".stategroup"); return g ? g.id : null; };
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    page_probe = test_team3_page.PageChromeTest.probe
    team, board = test_team3_page.PageChromeTest.team, test_page_0430.PageTest.board

    def probe(self, fixture, script):
        return self.page_probe(fixture, STUB + script)

    def test_the_drawer_is_folded_and_counts_and_nothing_else_does(self):
        cards = [card("w1", 1, "idle"), card("arch", 9, "done", archived=True)] + ICED
        result = self.probe(self.board(cards), """
const result = { folded: !byId("iceFold").open, sums: [byId("iceSum").textContent, byId("archiveSum").textContent], drawer: drawer(), archive: [...document.querySelectorAll("#archive > *")].map(n => n.dataset.stream),
  board: shown(), first: byId("iceSec").nextElementSibling.id, pill: document.querySelector('#ice .pill').textContent, form: byId("iceForm").hidden };
state.streams = state.streams.filter(s => !onIce(s)); render(); result.none = [byId("iceSec").hidden, byId("iceSum").textContent];
const route = window.board.ice; window.board.ice = undefined; render(); result.older = byId("iceSec").hidden; window.board.ice = route; render(); result.there = byId("iceSec").hidden;
showTeamPage(true); await wait(30); result.team = byId("iceSec").hidden;
finish(result);""")
        self.assertEqual((result["folded"], result["sums"], result["drawer"], result["archive"], result["board"]), (True, ["Your backlog 2", "Archive (1)"], ["new", "old"], ["arch"], ["w1"]))
        self.assertEqual((result["first"], result["pill"], result["form"]), ("archiveSec", "backlog", False))
        self.assertEqual((result["none"], result["older"], result["there"], result["team"]), ([False, "Your backlog"], True, False, True))

    def test_who_is_offered_put_on_ice(self):
        due = "2099-01-01T09:00:00Z"
        cards = [card("idle", 1, "idle"), card("park", 2, "parked", waitingOn="x", due=due, atDue="ask"), card("run", 3, "running"), card("blk", 4, "blocked", blocked="Mia"), card("ask", 5, "idle"), card("mine", 6, "you"),
                 card("rep", 7, "parked", waitingOn="the next run", due=due, atDue="check", repeat={"every": "daily", "at": "09:00", "tz": "UTC", "paused": False}), card("fin", 8, "done"),
                 card("track-n1", 9, "idle", team={"role": "sender", "noteId": "n1", "to": []})] + ICED
        result = self.probe(self.board(cards, [item("a", "ask"), item("b", "mine")]), """
const result = { menus: {} }; byId("iceFold").open = true;
for (const s of state.streams) { expanded[s.id] = true; } render();
for (const s of state.streams) { const m = byId("actionsmenu-" + s.id); result.menus[s.id] = m ? buttons(m).filter(t => /backlog|archive|board|again/i.test(t)) : []; }
finish(result);""")
        self.assertEqual({key: found for key, found in result["menus"].items() if "Move to my backlog" in found}, {"idle": ["Move to my backlog"], "park": ["Move to my backlog"]})
        self.assertEqual(result["menus"]["old"], ["Move to the board", "Move to archive"])

    def test_put_on_and_take_off(self):
        result = self.probe(self.board([card("w1", 1, "idle"), card("w2", 2, "idle")] + ICED), """
const result = {}; await open("w1"); button(byId("actionsmenu-w1"), "Move to my backlog").click(); await wait(50); result.said = byId("movedText").textContent;
refuse = "W2 has a reply its session has not dealt with"; await open("w2"); button(byId("actionsmenu-w2"), "Move to my backlog").click(); await wait(50); result.refused = byId("err").textContent; refuse = "";
byId("iceFold").open = true; await open("old"); result.text = byId("ice").textContent.includes("Kept text");
button(byId("actionsmenu-old"), "Move to the board").click(); await wait(50); result.off = byId("movedText").textContent;
Object.assign(state.streams.find(s => s.id === "old"), { archived: false, onIce: undefined }); render(); result.back = place("old");
await open("new"); button(byId("actionsmenu-new"), "Move to archive").click(); await wait(50);
finish(result);""")
        self.assertEqual((result["said"], result["off"], result["refused"]), ("W1 is in your backlog, at the bottom.", "W21 is on the board again, and idle.", "Not saved: W2 has a reply its session has not dealt with."))
        self.assertEqual((result["text"], result["back"]), (True, "group-idle"))
        self.assertEqual([c for c in result["calls"] if c[0] in ("ice", "reopen", "update streams/new")],
                         [["ice", {"action": "put", "card": "w1"}], ["ice", {"action": "put", "card": "w2"}], ["reopen", {"card": "old", "text": ""}], ["update streams/new", {"onIce": None}]])

    def test_an_idea_in_one_line(self):
        areas = {"id": "areas", "areas": [{"id": "lab", "name": "Lab", "session": "beta"}]}
        result = self.probe(self.board([card("w1", 1, "idle"), card("w2", 2, "idle", area="Lab", owner="beta")] + ICED, meta=[areas]), """
const enter = () => byId("iceForm").requestSubmit(), line = byId("iceIdea"), result = {};
byId("iceFold").open = true; enter(); line.focus(); type(line, "A mug"); render(); result.kept = [line.value, document.activeElement === line];
refuse = "busy"; enter(); await wait(30); result.failed = line.value; refuse = ""; enter(); enter(); await wait(30); result.sent = line.value;
keepDrafts(); type(line, "Half"); keepDrafts(); delete drafts[ICE_IDEA]; readDrafts(); render(); result.reload = line.value;
goToTab("a:lab"); await wait(30); result.tab = byId("iceSum").textContent; type(line, "For the lab"); enter(); await wait(30);
finish(result);""")
        sent = [body for name, body in result["calls"] if name == "ice"]
        self.assertEqual((result["kept"], result["failed"], result["sent"], result["reload"], result["tab"]), (["A mug", True], "A mug", "", "Half", "Your backlog"))
        self.assertEqual([(body["action"], body["text"], body.get("owner"), body.get("area")) for body in sent], [("add", "A mug", None, None)] * 2 + [("add", "For the lab", "beta", "Lab")])
        self.assertEqual((sent[0]["press"], len(sent[0]["press"])), (sent[1]["press"], 24))  # the same press after no answer
        self.assertEqual([c[0] for c in result["calls"] if c[0] in ("add", "batch")], [])     # no note to a session

    def test_the_search_finds_it_with_include_archived(self):
        result = self.probe(self.board([card("w1", 1, "idle")] + ICED), """
type(byId("boardSearch"), "Card"); await wait(400); const result = { plain: shown(), hidden: byId("iceSec").hidden };
byId("searchArchived").click(); await wait(50); result.all = shown().sort(); finish(result);""")
        self.assertEqual((result["plain"], result["hidden"], result["all"]), (["w1"], True, ["new", "old", "w1"]))

    def test_the_split_view_has_the_drawer_in_its_list(self):
        script = """
setView("split"); await wait(50); const list = byId("splitList"), result = { inList: byId("iceSec").parentElement === list, last: list.lastElementChild.id, folded: chosenId };
byId("iceFold").open = true; await wait(50); byId("row-old").click(); await wait(50); result.pane = shown(); result.rows = drawer(); byId("iceIdea").focus(); render(); result.focus = document.activeElement.id;
byId("iceFold").open = false; await wait(50); result.closed = chosenId;
openCard(state.streams.find(s => s.id === "old")); await wait(50); result.link = [byId("iceFold").open, byId("archiveFold").open, shown()];
setView("stacked"); await wait(50); result.back = [byId("iceSec").nextElementSibling.id, byId("archiveSec").nextElementSibling.id, drawer(), byId("ice").firstChild.className.split(" ")[0]];
finish(result);"""
        result = self.probe(self.board([card("w1", 1, "idle"), card("arch", 9, "done", archived=True)] + ICED), script)
        self.assertEqual((result["inList"], result["last"], result["folded"]), (True, "logSec", "w1"))
        self.assertEqual((result["pane"], result["rows"], result["focus"], result["closed"]), (["old"], ["new", "old"], "iceIdea", "w1"))
        self.assertEqual(result["link"], [True, False, ["old"]])
        self.assertEqual(result["back"], ["archiveSec", "logSec", ["new", "old"], "stream"])

    def test_the_digests_line_links_its_cards(self):
        line = {"t": "p", "v": "In your backlog longest: W21 Card old (since 2026-10-01), W99 Gone (since 2026-10-02), W22 Card new (since 2026-12-01). Still wanted?", "cards": ["old", "gone", "new"]}
        fixture = self.board([card("w1", 1, "idle", blocks=[line])] + ICED)
        script = """byId("head-w1").click(); await wait(50); const p = document.querySelector('[data-stream="w1"] .blocks p'), links = [...p.querySelectorAll(".famlink")];
const result = { text: p.textContent.startsWith(state.streams[0].blocks[0].v), links: links.map(l => l.textContent) }; links[1].click(); await wait(50);
result.opened = [byId("iceFold").open, expanded.new === true, byId("archiveFold").open]; result.wide = document.documentElement.scrollWidth - innerWidth; finish(result);"""
        result = self.probe(fixture, script)
        self.assertEqual((result["text"], result["links"], result["opened"]), (True, ["W21", "W22"], [True, True, False]))
        self.assertLessEqual(probe_in_frame(self, 390, fixture, STUB + script, ["--virtual-time-budget=20000"])["wide"], 0)


if __name__ == "__main__":
    unittest.main()
