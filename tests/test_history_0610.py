"""Tests of a card's History (board_history.py): its lines are only added, also by two at once and by a write of the whole card, the person's choices come in by
themselves without a word they typed, only the person takes a line away, what of it the team gets, older boards and hubs, `board.py read` and the reminder of
`check`. And of the cards that go to the team backlog with an open ask. Boards and a hub on loopback.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_history_0610.py
"""

import json
import re
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_hub
import test_team
from test_backlog_0590 import BacklogCase, before_the_backlog, press
from test_board import PAGE, BoardTest
from test_hub import shared
from test_hub_w2 import HubTest
import board_history
import board_share

RELEASED = "fd29561"  # river-board 0.60.3, which knows no History
PRIVATE = "since Cara told me she leaves"  # what the person types with an answer: it is in no line, and on no hub
ASK = {"kind": "decision", "askedBy": "claude", "title": "Which index?", "options": ["The old one", "The new one"], "status": "open", "order": 1}
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
SECRET = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"


class HistoryCase(BoardTest):
    def setUp(self):
        super().setUp()
        self.start_server()
        self.ok({"op": "set", "collection": "streams", "doc_id": "shop", "data": {"no": 1, "title": "Web shop", "state": "idle"}})

    def send(self, *writes, page=False):
        return self.call("POST", "/api/write", dict({"writes": list(writes)}, **({"page": True} if page else {})))

    def ok(self, *writes, page=False):
        status, answer = self.send(*writes, page=page)
        self.assertEqual(status, 200, answer)
        return answer["results"]

    def update(self, page=False, **data):
        return self.send({"op": "update", "collection": "streams", "doc_id": "shop", "data": data}, page=page)

    def doc(self, collection="streams", doc_id="shop"):
        return self.call("GET", "/api/docs/" + collection + "/" + doc_id)[1]

    def lines(self):
        return [line["text"] for line in self.doc()["data"].get("history", [])]

    def asks(self, item="d1", **fields):
        self.ok({"op": "set", "collection": "items", "doc_id": item, "data": dict(ASK, stream="shop", **fields)})

    def answers(self, choice, item="d1", **fields):
        self.ok({"op": "update", "collection": "items", "doc_id": item, "data": dict({"status": "answered", "choice": choice, "repliedAt": "2026-12-30T10:00:00Z"}, **fields)}, page=True)


class LinesTest(HistoryCase):
    def test_lines_are_added_and_nothing_a_session_writes_takes_one_away(self):
        self.assertEqual(self.update(history="Kept the old\n index.")[0], 200)
        self.assertEqual(self.update(history=["Tried the new one.", "It was slower."], summary="Going on")[0], 200)
        self.assertEqual(self.lines(), ["Kept the old index.", "Tried the new one.", "It was slower."])
        before = self.doc()["data"]["history"]
        self.assertTrue(all(re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.]+Z", line["at"]) for line in before))
        # The whole card anew, with the lines it read, with some of them, or with none.
        for history in ({"history": before}, {"history": before[1:]}, {}):
            self.ok({"op": "set", "collection": "streams", "doc_id": "shop", "data": dict({"no": 1, "title": "Web shop", "state": "idle"}, **history)})
            self.assertEqual(self.doc()["data"]["history"], before)
        for bad in (None, 5, [""], [dict(before[0], text="Other words")], [{"text": "x"}], {"text": "x"}, ["x" * 401]):
            with self.subTest(bad=bad):
                self.assertEqual(self.update(history=bad)[0], 400)
        self.assertIn("this one has 401", self.update(history="x" * 401)[1]["error"])
        self.assertEqual(self.update(history="x" * 400)[0], 200)
        # The same write once more, after an answer that was lost.
        self.assertEqual(self.update(history="It was slower.")[0], 200)
        self.assertEqual(len(self.lines()), 4)

    def test_only_the_person_deletes_a_line(self):
        self.update(history=["One.", "Two."])
        one, two = self.doc()["data"]["history"]
        gone = {"remove": {"at": one["at"], "text": one["text"]}}
        self.assertEqual(self.update(history=gone)[0], 403)
        self.assertEqual(self.lines(), ["One.", "Two."])
        self.assertEqual(self.update(page=True, history=gone)[0], 200)
        self.assertEqual(self.update(page=True, history=gone)[0], 200)  # another window did it
        self.assertEqual(self.doc()["data"]["history"], [two])
        self.update(page=True, history={"remove": two})
        self.assertNotIn("history", self.doc()["data"])

    def test_two_who_write_at_once_both_keep_their_lines(self):
        def add(who):
            for n in range(15):
                self.assertEqual(self.update(history=who + " " + str(n), summary=who)[0], 200)
        both = [threading.Thread(target=add, args=(who,)) for who in ("home", "docs")]
        [one.start() for one in both], [one.join() for one in both]
        self.assertEqual(sorted(self.lines()), sorted(who + " " + str(n) for who in ("home", "docs") for n in range(15)))
        self.assertEqual([line for line in self.lines() if line.startswith("home")], ["home " + str(n) for n in range(15)])

    def test_a_card_has_300_lines_at_most_and_a_choice_of_the_person_comes_all_the_same(self):
        self.update(history=["Line " + str(n) for n in range(300)])
        self.assertEqual(self.update(history="One more")[0], 409)
        self.asks()
        self.answers("The old one")
        self.assertEqual((len(self.lines()), self.lines()[-1]), (301, "Which index? The old one"))

    def test_a_snapshot_keeps_it(self):
        self.update(history="Kept the old index.")
        doc = self.doc()
        self.ok({"op": "delete", "collection": "streams", "doc_id": "shop"})
        status, answer = self.call("POST", "/api/write", {"restore": True, "writes": [{"op": "set", "collection": "streams", "doc_id": "shop", "data": doc["data"]}]})
        self.assertEqual((status, self.doc()["data"]["history"]), (200, doc["data"]["history"]), answer)


class ChoicesTest(HistoryCase):
    def test_a_choice_comes_in_with_the_title_and_the_option_alone(self):
        self.asks()
        version = self.doc()["version"]
        self.answers("The old one", reply=PRIVATE)
        line, = self.doc()["data"]["history"]
        self.assertEqual((line["text"], line["item"]), ("Which index? The old one", "d1"))
        self.assertNotIn(PRIVATE, json.dumps(self.doc()))
        # A write that a session pinned to the card as it read it goes through, and loses nothing.
        self.assertEqual(self.send({"op": "set", "collection": "streams", "doc_id": "shop", "data": {"no": 1, "title": "Web shop", "state": "running"}, "if_version": version})[0], 200)
        self.assertEqual(self.lines(), ["Which index? The old one"])
        # The agent reads and closes it, and the person's words change: no second line.
        self.ok({"op": "update", "collection": "items", "doc_id": "d1", "data": {"seenAt": "2026-12-30T10:00:00Z"}}, {"op": "update", "collection": "streams", "doc_id": "shop", "data": {"state": "idle"}})
        self.answers("The old one", reply="other words")
        self.ok({"op": "update", "collection": "items", "doc_id": "d1", "data": {"status": "closed", "answer": "Done."}})
        self.assertEqual(self.lines(), ["Which index? The old one"])

    def test_another_choice_is_another_line_and_one_that_was_deleted_does_not_come_back(self):
        self.asks()
        for choice in ("The old one", "The new one", "The old one"):
            self.answers(choice)
        self.assertEqual(self.lines(), ["Which index? The old one", "Which index? now The new one", "Which index? now The old one"])
        for line in self.doc()["data"]["history"]:
            self.update(page=True, history={"remove": {"at": line["at"], "text": line["text"]}})
        self.ok({"op": "update", "collection": "items", "doc_id": "d1", "data": {"status": "closed"}})
        self.assertEqual(self.lines(), [])

    def test_what_is_no_choice_of_an_option_brings_no_line(self):
        for n, (fields, choice) in enumerate((({}, ""), ({}, PRIVATE), ({}, "done"), ({"kind": "question"}, "The old one"), ({"kind": "action"}, "The old one"), ({"goOn": True}, "The old one"))):
            with self.subTest(fields=fields, choice=choice):
                item = "a" + str(n)
                self.asks(item, **fields)
                self.answers(choice, item, reply=PRIVATE)
                self.assertEqual(self.lines(), [])
        # An agent the board runs asks for a command, a teammate asks the person: neither is a decision on the card.
        for item in (dict(ASK, drive={"sid": "x"}), dict(ASK, askedBy="team"), dict(ASK, askedBy="you")):
            self.assertEqual(board_history.chosen(dict(item, status="answered", choice="The old one")), "")
        self.assertEqual(board_history.chosen(dict(ASK, status="answered", choice="The old one")), "The old one")

    def test_an_answer_and_a_line_of_the_agent_in_one_batch_are_both_there(self):
        self.asks()
        self.ok({"op": "update", "collection": "items", "doc_id": "d1", "data": {"status": "closed", "choice": "The new one"}}, {"op": "update", "collection": "streams", "doc_id": "shop", "data": {"history": "It is built each night."}})
        self.assertEqual(self.lines(), ["It is built each night.", "Which index? The new one"])

    def test_a_long_title_and_a_long_option_make_a_line_of_400(self):
        item = dict(ASK, title="Why " * 200, options=["o" * 300], status="answered", choice="o" * 300)
        for said in ([], [{"at": "x", "text": "before", "item": "d1"}]):
            line = board_history.decision_line(item, "d1", said, "2026-12-30T10:00:00.000Z")
            self.assertLessEqual(len(line["text"]), 400)
            self.assertTrue(line["text"].endswith("o" * 149 + "…"))


class SummaryTest(HistoryCase):
    def summary(self, *texts, **more):
        self.assertEqual(self.update(blocks=[{"t": "p", "v": text} for text in texts], **more)[0], 200)

    def check(self):
        return self.cli("check").stdout

    def test_check_reminds_once_something_left_the_summary(self):
        said = "its Summary was written anew"
        self.summary("The index is slow.", "Two ways are open.")
        self.assertNotIn(said, self.check())
        self.summary("The index is slow.", "Two ways are open.", "One is tried.")  # nothing left it
        self.assertNotIn(said, self.check())
        self.summary("The old index stays.")
        self.assertIn("W1 Web shop: " + said, self.check())
        self.asks()
        self.answers("The old one")  # comes by itself: the agent said nothing yet
        self.assertIn(said, self.check())
        self.update(history="The new index was slower.")
        self.assertNotIn(said, self.check())
        self.summary("Done.", history="The night job builds it.")  # both in one write
        self.assertNotIn(said, self.check())

    def test_the_reminder_ends_after_a_day_and_is_not_for_an_archived_card(self):
        card = {"id": "a", "blocksLeftAt": "2026-12-30T11:00:00.000Z"}
        self.assertTrue(board_history.reminder(card, NOW))
        self.assertEqual(board_history.reminder(card, NOW + timedelta(days=1)), "")
        self.assertEqual(board_history.reminder(dict(card, archived=True), NOW), "")
        self.assertEqual(board_history.reminder({"id": "a"}, NOW), "")


class ReadTest(HistoryCase):
    def test_a_session_reads_a_card_as_one_text(self):
        self.update(blocks=[{"t": "h", "v": "Where it stands"}, {"t": "p", "v": "The plan is in docs/index_plan.md, see https://example.com/not_a_file.md."}], history=["The new index was slower: notes/speed-1.csv."], next="Measure again", state="running")
        self.asks()
        self.asks("d2", title="Which day?", options=["Friday"])
        self.answers("Friday", "d2", reply="after ten")
        self.ok(*[{"op": "set", "collection": "talk", "doc_id": "t%02d" % n, "data": {"stream": "shop", "who": "claude" if n % 2 else "you", "kind": "update", "at": "2026-12-30T10:%02d:00Z" % n, "text": "Line %d." % n}} for n in range(14)])
        self.ok({"op": "set", "collection": "talk", "doc_id": "sent", "data": {"stream": "shop", "who": "you", "kind": "note", "at": "2026-12-30T09:00:00Z", "text": "See this.", "files": [{"id": "0123456789abcdef0123456789abcdef.png", "name": "shop.png", "type": "image/png"}]}})
        for name in ("shop", "W1", "w1"):
            said = self.cli("read", name)
            self.assertEqual((said.returncode, said.stderr), (0, ""))
        text = said.stdout
        for part in ("# W1 Web shop (shop)", "State: running (the person's move)", "Next: Measure again", "## Summary\n**Where it stands**", "- W1-D1: Which index? [The old one / The new one]",
                     "- W1-D2 answered by the person, not closed yet: Which day? > Friday: after ten", "The new index was slower", "Which day? Friday", "Line 13.", "Claude: Line 13.", "The person: Line 12.",
                     "the last 10 of 15 lines", "- docs/index_plan.md", "- notes/speed-1.csv"):
            self.assertIn(part, text)
        self.assertNotIn("Line 3.", text)
        self.assertNotIn("not_a_file.md\n", text)
        self.assertLess(text.index("The new index was slower"), text.index("Which day? Friday"))
        missing = self.cli("read", "W99")
        self.assertEqual((missing.returncode, missing.stdout, missing.stderr), (1, "", "no card W99 on this board.\n"))

    def test_the_text_has_9000_characters_at_most_and_says_what_is_missing(self):
        long = "word " * 200
        card = dict({"id": "shop", "no": 1, "title": long, "state": "running", "blocks": [{"t": "p", "v": long}] * 20, "history": [{"at": "2026-12-30T10:00:00Z", "text": ("%03d " % n + long)[:400]} for n in range(300)]},
                    **{key: long for key in ("summary", "running", "blocked", "next", "waitingOn", "due", "deadline")})
        board = {"items": [dict(ASK, id="d%d" % n, n=n, stream="shop", title=long, options=[long]) for n in range(40)],
                 "talk": [{"id": "t%d" % n, "stream": "shop", "who": "claude", "at": "2026-12-30T10:00:00Z", "text": long + "docs/a_file_%03d.md" % n} for n in range(40)]}
        text = board_history.card_text(board, card, lambda line: "Claude")
        self.assertLessEqual(len(text), 9000)
        self.assertGreater(len(text), 7500)
        self.assertIn("## Chat, the last 10 of 40 lines", text)
        self.assertIn("299 word", text)  # the newest line of the History
        for left_out in (r"\(Cut\. Whole: board\.py get streams shop\)", r"\(\d+ more: board\.py query items stream=shop\)", r"\(\d+ older: board\.py get streams shop\)", r"\(All: board\.py query talk stream=shop\)", r"\(\d+ more\)$"):
            self.assertRegex(text, re.compile(left_out, re.MULTILINE))

    def test_a_card_with_nothing_on_it(self):
        text = self.cli("read", "shop").stdout
        self.assertIn("## Summary\nNone yet.\n\n## Open asks\nNone.\n\n## History, oldest first\nNone yet.", text)

    def test_the_files_are_those_the_page_finds(self):
        self.assertIn('const FILE_EXT = "' + board_history.FILE_EXT + '"', PAGE.read_text())
        text = "docs/a_b.md, ./run.sh and ~/notes/x.txt. Not Node.js, github.com/a/b.md, https://x.org/c_d.md or 3.14; but vm_daily.sh, /tmp/a/b.json) and `x-1.csv`"
        self.assertEqual(board_history.paths_in(text), ["docs/a_b.md", "./run.sh", "~/notes/x.txt", "vm_daily.sh", "/tmp/a/b.json", "x-1.csv"])


class FormTest(unittest.TestCase):
    """What of the History goes to the team's server."""

    def card(self, *texts, **fields):
        return dict({"no": 1, "title": "One", "state": "running", "history": [{"at": "2026-12-30T10:00:00.000Z", "text": text, "item": "d1"} for text in texts]}, **fields)

    def form(self, card, **more):
        return board_share.shared_form("w1", card, [], "public", **more)

    def test_the_lines_go_without_the_asks_id_and_a_card_without_any_keeps_its_hash(self):
        self.assertEqual(self.form(self.card("One.", "Two."))["history"], {"lines": [{"at": "2026-12-30T10:00:00.000Z", "text": text} for text in ("One.", "Two.")], "earlier": 0})
        self.assertNotIn("history", self.form(self.card()))
        self.assertNotIn("history", self.form(self.card(history="a field of somebody's own")))

    def test_a_long_history_never_keeps_a_card_from_the_team(self):
        texts = [("%03d " % n + "ש" * 400)[:400] for n in range(300)]
        small, full = self.form(self.card(*texts)), self.form(self.card(*texts, blocks=[{"t": "p", "v": "x" * 63000}]))
        for form in (small, full):
            self.assertEqual(len(form["history"]["lines"]) + form["history"]["earlier"], 300)
            self.assertTrue(form["history"]["lines"][-1]["text"].startswith("299 "))
            self.assertEqual(board_share.verdict({"data": {}}, form)[0], "shared")
        self.assertLessEqual(len(board_share.canonical(small["history"])), 16500)
        self.assertLess(len(full["history"]["lines"]), 3)
        self.assertNotIn("history", self.form(self.card(*texts, blocks=[{"t": "p", "v": "x" * 64500}])))

    def test_a_secret_holds_the_card_also_in_a_line_that_stays_here(self):
        for texts in (["The key is " + SECRET], ["The key is " + SECRET] + ["x" * 400] * 100):
            card = self.card(*texts)
            self.assertEqual(board_share.verdict({"data": card}, self.form(card), (), self.form(card, whole=True))[:2], ("held", "looks like a GitHub token in the History"))


class HubHistoryTest(HubTest):
    def test_the_hub_takes_a_history_of_its_shape_only(self):
        good = {"lines": [{"at": "2026-12-30T10:00:00.000Z", "text": "One."}], "earlier": 2}
        line = good["lines"][0]
        for bad in (None, [], [line], {"lines": [line]}, dict(good, more=1), dict(good, earlier=-1), dict(good, earlier=True), dict(good, lines="x"), dict(good, lines=[dict(line, item="d1")]),
                    dict(good, lines=[dict(line, text="x" * 401)]), dict(good, lines=[dict(line, at=None)]), dict(good, lines=[line] * 301)):
            with self.subTest(bad=str(bad)[:80]):
                self.assertEqual(self.refused(self.alice, shared("w1", history=bad)), "wrong type or length: history")
        self.put(self.alice, shared("w1", history=good))
        self.assertEqual(self.hub.call("GET", "/api/card?member=alice&id=w1", token=self.bob)[1]["card"]["history"], good)
        self.assertNotIn("history", self.hub.call("GET", "/api/cards?member=alice", token=self.bob)[1]["cards"][0])


class TeamCase(BacklogCase):
    def seen(self, viewer, card, member="alice"):
        status, answer = viewer.call("GET", "/api/team/card?member=" + member + "&id=" + card)
        return answer.get("card") if status == 200 else None

    def decided(self, member, card="shop", **fields):
        self.write(member, "streams", card, no=41, title="Web shop", state="idle", blocks=[{"t": "p", "v": "The old index stays."}], **fields)
        self.write(member, "items", "ask-" + card, **dict(ASK, stream=card))
        self.write(member, "items", "ask-" + card, op="update", status="answered", choice="The old one", reply=PRIVATE, repliedAt="2026-12-30T10:00:00Z")
        self.write(member, "streams", card, op="update", history="It is built each night.")

    def nowhere_on_the_hub(self, words):
        return not any(words in path.read_text(errors="replace") for path in self.hub.data.rglob("*") if path.is_file())


class TeamHistoryTest(TeamCase):
    """Alice and Blake, both on this version unless a test says otherwise."""

    def test_a_teammate_reads_the_lines_and_none_of_the_persons_words(self):
        self.decided(self.alice)
        self.until(lambda: len(((self.seen(self.blake, "shop") or {}).get("history") or {}).get("lines", [])) == 2, 30)
        self.assertEqual([line["text"] for line in self.seen(self.blake, "shop")["history"]["lines"]], ["Which index? The old one", "It is built each night."])
        self.assertTrue(self.nowhere_on_the_hub(PRIVATE))
        # A line the person deletes leaves the hub too.
        line = self.alice.card("shop")["history"][1]
        self.write(self.alice, "streams", "shop", op="update", history={"remove": {"at": line["at"], "text": line["text"]}})
        self.until(lambda: len(self.seen(self.blake, "shop")["history"]["lines"]) == 1, 30)
        self.until(lambda: self.nowhere_on_the_hub("built each night"), 5)

    def test_a_private_card_keeps_its_history(self):
        self.decided(self.alice, private=True)
        self.decided(self.alice, "open")
        self.until(lambda: self.seen(self.blake, "open"), 30)
        self.assertIsNone(self.seen(self.blake, "shop"))
        ledger = json.loads((self.alice.board_dir / "team_shared.json").read_text())
        self.assertIsNone(ledger.get("shop", {}).get("hash"))

    def test_a_board_of_0603_reads_the_card_and_sends_its_own(self):
        old = before_the_backlog(self, RELEASED)
        with mock.patch.object(test_team, "SERVER", old / "board_server.py"), mock.patch.object(test_team, "CLI", old / "board.py"):
            cara = self.joined("Cara")
            self.team(cara, "share", answer="all")
            self.decided(self.alice)
            self.until(lambda: "history" in (self.seen(cara, "shop") or {}), 30)
            self.assertEqual(self.seen(cara, "shop")["blocks"], [{"t": "p", "v": "The old index stays."}])
            self.write(cara, "streams", "hers", no=5, title="Hers", state="idle")
            self.until(lambda: self.seen(self.blake, "hers", "cara"), 30)
            self.assertEqual(cara.team_state(), "connected")


class OlderHubTest(TeamCase):
    """A hub of 0.60.3 refuses a card with a field it does not know: it gets the card without the History."""

    def setUp(self):
        older = mock.patch.object(test_hub, "HUB", before_the_backlog(self, RELEASED) / "river_hub.py")
        older.start()
        self.addCleanup(older.stop)
        super().setUp()

    def test_the_card_goes_without_it_and_a_secret_in_it_holds_nothing(self):
        self.decided(self.alice)
        self.write(self.alice, "streams", "shop", op="update", history="The key was " + SECRET)
        self.until(lambda: (self.seen(self.blake, "shop") or {}).get("decisions"), 30)
        self.assertNotIn("history", self.seen(self.blake, "shop"))
        self.assertTrue(self.nowhere_on_the_hub(SECRET))


class OpenAskGoesTest(BacklogCase):
    """A card with an open ask of the agent goes to the team backlog, and the ask closes with it."""

    def setUp(self):
        super().setUp()
        self.write(self.alice, "streams", "photos", no=30, title="Photos", state="you")
        self.write(self.alice, "items", "ask-1", **dict(ASK, stream="photos"))

    def move(self, status=200, **body):
        return self.ask_board(self.alice, "toteam", status, **dict({"work": "photos", "press": press(), "title": "Photos", "text": "", "state": "idea", "private": False}, **body))

    def test_it_goes_once_the_person_read_that_the_ask_closes(self):
        for closes in ({}, {"closes": []}, {"closes": ["another"]}, {"closes": "ask-1"}):
            self.assertIn("W30 has an open ask (W30-D1), which would close with it. Look at it again", self.move(409, **closes)["error"])
        self.assertEqual((self.alice.card("photos")["state"], self.docs(self.alice, "items")["ask-1"]["status"]), ("you", "open"))
        self.move(closes=["ask-1"])
        ask = self.docs(self.alice, "items")["ask-1"]
        self.assertEqual((ask["status"], ask["answer"], ask.get("choice")), ("closed", "Closed with the card.", None))
        card = self.alice.card("photos")
        self.assertEqual((card["archived"], card["state"], card.get("history")), (True, "idle", None))
        self.assertIn("Moved to the team backlog, as “Photos”. That closed W30-D1.", [line["text"] for line in self.docs(self.alice, "talk").values()])

    def test_an_ask_that_came_meanwhile_is_not_closed_unread(self):
        self.write(self.alice, "items", "ask-2", **dict(ASK, stream="photos", title="Which day?"))
        self.assertIn("(W30-D2)", self.move(409, closes=["ask-1"])["error"])
        self.assertEqual([self.docs(self.alice, "items")[ask]["status"] for ask in ("ask-1", "ask-2")], ["open", "open"])

    def test_what_is_no_plain_ask_of_the_agent_keeps_the_card(self):
        for fields in ({"kind": "action", "finish": True, "options": ["Read"], "title": "Finished: all"}, {"status": "answered", "choice": "The old one"}):
            with self.subTest(**fields):
                self.write(self.alice, "items", "ask-1", **{**ASK, "stream": "photos", **fields})
                self.move(409, closes=["ask-1"])
        self.assertFalse(self.alice.card("photos").get("archived"))


del HubTest, BacklogCase, BoardTest, HistoryCase, TeamCase  # their own tests run in their own files


if __name__ == "__main__":
    unittest.main()
