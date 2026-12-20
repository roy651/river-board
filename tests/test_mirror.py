"""Tests for the read-only copy of the board (mirror.py, mirror_page.html, `board.py mirror`) and the phone push line
(board_push.py, `board.py push-text`). Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from test_board import CHROME, BoardTest, utc_in

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
PAGE = SKILL / "mirror_page.html"
sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_push  # noqa: E402
import mirror  # noqa: E402

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)


def write_docs(data_dir, docs):
    """Writes documents as the server stores them: data/<collection>/<id>.json holding {id, data, version}."""
    for collection, doc_id, data in docs:
        folder = data_dir / collection
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (doc_id + ".json")).write_text(json.dumps({"id": doc_id, "data": data, "version": 1}))


def sample_board():
    return [
        ("meta", "board", {"title": "Sample board"}),
        ("streams", "ask", {"no": 35, "title": "Card that asks", "state": "you", "news": "News of the asking card", "next": "Pick an option",
                            "blocks": [{"t": "p", "v": "Finding on the asking card"}, {"t": "p", "v": "/Users/someone/project/.claude/tasks/BRIEF.md"}]}),
        ("streams", "wait", {"no": 7, "title": "Parked card", "state": "parked", "waitingOn": "the nightly run", "due": "2026-12-10T08:00:00Z", "atDue": "check"}),
        ("streams", "fin", {"no": 3, "title": "Done card text", "state": "done", "news": "Done news text"}),
        ("streams", "old", {"no": 2, "title": "Archived card text", "state": "idle", "archived": True}),
        ("items", "open1", {"stream": "ask", "status": "open", "askedBy": "claude", "kind": "decision", "title": "Which way?", "order": 1,
                            "recommend": "Option one first", "options": ["Option one", "Option two", "Option three"],
                            "blocks": [{"t": "table", "head": ["a", "b"], "rows": [["1", "2"]]}]}),
        ("items", "shut", {"stream": "ask", "status": "closed", "askedBy": "claude", "title": "Closed item text", "options": ["Closed option"]}),
        ("talk", "t1", {"stream": "ask", "who": "claude", "kind": "update", "text": "Transcript line text", "at": "2026-12-09T09:00:00Z"}),
    ]


def answer(ops, first_version=1):
    """What db_write returns for these ops when every pin holds: a version per set, nothing for a delete."""
    return {"results": [{} if op["op"] == "delete" else {"version": op["ifVersion"] + 1 if "ifVersion" in op else first_version} for op in ops]}


class CopyDocsTest(unittest.TestCase):
    """What the copy's documents hold."""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="board-mirror-")) / "data"
        self.addCleanup(shutil.rmtree, self.data.parent, ignore_errors=True)
        write_docs(self.data, sample_board())

    def docs(self):
        docs, head, cards, asks = mirror.wanted_docs(self.data)
        return docs, head, cards, asks

    def test_open_cards_and_open_items_only(self):
        docs, head, cards, asks = self.docs()
        sent = json.dumps([docs, head])
        for shown in ["Card that asks", "News of the asking card", "Pick an option", "Finding on the asking card", "Parked card",
                      "Waiting on the nightly run. Due 2026-12-10 08:00 UTC.", "Which way?", "Option one first", "Sample board"]:
            self.assertIn(shown, sent)
        for hidden in ["Done card text", "Done news text", "Archived card text", "Closed item text", "Closed option", "Transcript line text"]:
            self.assertNotIn(hidden, sent)
        self.assertEqual((cards, asks), (2, 1))
        asking, parked = [docs["cards/" + doc_id] for doc_id in head["order"]]
        # Needs you first, then parked, as on the board.
        self.assertEqual((asking["label"], asking["state"], parked["label"], parked["state"]), ("W35", "you", "W7", "parked"))
        self.assertEqual(asking["asks"], [{"title": "Which way?", "recommend": "Option one first", "blocks": [{"t": "table", "head": ["a", "b"], "rows": [["1", "2"]]}],
                                           "options": ["Option one", "Option two", "Option three"]}])
        # A paragraph that is only a path goes as its last two parts.
        self.assertEqual(asking["blocks"][1], {"t": "p", "v": "tasks/BRIEF.md"})
        self.assertNotIn("/Users/someone", sent)
        # The card ids stay on the Mac: the documents are named by a hash of them.
        self.assertEqual(sorted(docs), sorted("cards/" + mirror.doc_id({"id": card_id}) for card_id in ["ask", "wait"]))
        self.assertNotIn('"ask"', sent)
        self.assertNotIn('"wait"', sent)

    def test_team_note_cards_are_left_out(self):
        """Cards of team notes hold teammates' words, which the copy must not publish."""
        write_docs(self.data, [
            ("streams", "note-abc", {"no": 40, "title": "From Bob: teammate words", "state": "incoming", "team": {"noteId": "abc", "role": "recipient"}}),
            ("streams", "track-def", {"no": 41, "title": "To Bob: my words", "state": "blocked", "summary": "Bob: teammate answer", "team": {"noteId": "def", "role": "sender"}}),
            ("items", "note-abc", {"stream": "note-abc", "status": "open", "askedBy": "team", "title": "teammate words", "order": 1})])
        docs, head, cards, asks = self.docs()
        sent = json.dumps([docs, head])
        self.assertNotIn("teammate", sent)
        self.assertNotIn("my words", sent)
        self.assertEqual((cards, asks), (2, 1))

    def test_own_letters_are_dropped(self):
        write_docs(self.data, [("items", "open2", {"stream": "ask", "status": "open", "askedBy": "claude", "title": "Second ask", "order": 2,
                                                   "options": ["A: approve", "B. later", "C) drop", "A: not its letter", "Eat later"]})])
        docs, head, _, asks = self.docs()
        card = docs["cards/" + head["order"][0]]
        self.assertEqual([ask["title"] for ask in card["asks"]], ["Which way?", "Second ask"])
        # A leading letter goes only when it is the letter the list shows at that place.
        self.assertEqual(card["asks"][1]["options"], ["approve", "later", "drop", "A: not its letter", "Eat later"])
        self.assertEqual(asks, 2)

    def test_files_go_as_a_count_only(self):
        files = [{"id": "abcdefghij0123456789.png", "name": "secret-shot.png", "type": "image/png", "size": 7},
                 {"id": "bcdefghij0123456789a.pdf", "name": "secret-notes.pdf", "type": "application/pdf", "size": 13}]
        write_docs(self.data, [("items", "open1", {"stream": "ask", "status": "open", "askedBy": "claude", "title": "Which way?", "order": 1, "files": files}),
                               ("items", "open2", {"stream": "wait", "status": "open", "askedBy": "claude", "title": "One file", "order": 1, "files": files[:1]})])
        docs, head, _, _ = self.docs()
        asking, parked = [docs["cards/" + doc_id] for doc_id in head["order"]]
        self.assertEqual((asking["asks"][0]["files"], parked["asks"][0]["files"]), (2, 1))
        sent = json.dumps(docs)
        for hidden in ["abcdefghij0123456789", "bcdefghij0123456789a", "secret-shot", "secret-notes", "attachments", "data:"]:
            self.assertNotIn(hidden, sent)

    def test_only_known_blocks_go_and_as_plain_text(self):
        write_docs(self.data, [("streams", "ask", {"no": 35, "title": "Card that asks", "state": "you", "blocks": [
            {"t": "note", "label": "Draft", "v": "<script>alert(1)</script> & more"}, {"t": "code", "v": "ls"},
            {"t": "image", "v": "picture text"}, {"t": "list", "v": ["one", None]}, {"t": "table", "v": [["h"], ["c"]]}]})])
        docs, head, _, _ = self.docs()
        self.assertEqual(docs["cards/" + head["order"][0]]["blocks"], [
            {"t": "note", "v": "<script>alert(1)</script> & more", "label": "Draft"}, {"t": "code", "v": "ls"},
            {"t": "list", "v": ["one", ""]}, {"t": "table", "head": ["h"], "rows": [["c"]]}])

    def test_a_card_without_a_title_sends_no_id(self):
        write_docs(self.data, [("streams", "secret-card-id-42", {"no": 50, "state": "running"})])
        docs, _, _, _ = self.docs()
        self.assertEqual(docs["cards/" + mirror.doc_id({"id": "secret-card-id-42"})]["title"], "Untitled card")
        self.assertNotIn("secret-card-id-42", json.dumps(docs))

    def test_recurring_and_result_cards(self):
        """A recurring card's schedule and a result card's number under its parent do not break the copy."""
        write_docs(self.data, [
            ("streams", "nightly", {"no": 57, "title": "Nightly suite", "state": "parked", "waitingOn": "the next run", "due": "2026-12-10T09:00:00Z", "atDue": "check",
                                    "repeat": {"every": "daily", "at": "09:00", "tz": "Europe/London", "instructions": "Read the suite.", "paused": False, "lastSub": 1}}),
            ("streams", "run1", {"no": 57, "sub": 1, "parent": "nightly", "title": "Nightly suite (W57): run 09:00", "state": "you", "run": {"at": "2026-12-09T09:00:00Z", "missed": 0}}),
            ("items", "seen", {"stream": "run1", "status": "open", "askedBy": "claude", "kind": "decision", "title": "Two new failures", "options": ["Seen"], "order": 1})])
        docs, head, cards, asks = self.docs()
        labels = [docs["cards/" + doc_id]["label"] for doc_id in head["order"]]
        self.assertIn("W57", labels)
        self.assertIn("W57.1", labels)
        self.assertNotIn("Read the suite.", json.dumps(docs))
        self.assertEqual((cards, asks), (4, 2))


class PlanTest(unittest.TestCase):
    """The writes `board.py mirror` plans, and what --record stores."""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="board-mirror-")) / "data"
        self.addCleanup(shutil.rmtree, self.data.parent, ignore_errors=True)
        write_docs(self.data, sample_board())
        self.state = {"docs": {}, "pending": []}

    def plan(self, off=False, now=NOW):
        ops, cards, asks = mirror.plan(self.data, self.state["docs"], now, off)
        self.state["pending"] = mirror.split(ops)
        return ops

    def written(self, ops):
        mirror.record_result(self.state, answer(ops))
        return ops

    def test_first_copy_sets_every_document_and_the_board_last(self):
        ops = self.plan()
        self.assertEqual([(op["op"], op["path"].split("/")[0], "ifVersion" in op) for op in ops], [("set", "cards", False), ("set", "cards", False), ("set", "copy", False)])
        self.assertEqual(ops[-1]["path"], "copy/board")
        self.assertEqual(ops[-1]["data"], {"title": "Sample board", "order": [op["path"].split("/")[1] for op in ops[:2]], "cards": 2, "asks": 1, "copiedAt": "2026-12-09T10:00:00Z"})
        self.written(ops)
        self.assertEqual(sorted(self.state["docs"]), sorted(op["path"] for op in ops))
        self.assertEqual(self.state["pending"], [])
        # Nothing changed, a minute later: no op.
        self.assertEqual(self.plan(now=NOW + timedelta(minutes=1)), [])

    def test_a_change_writes_that_card_pinned_and_the_board(self):
        self.written(self.plan())
        self.assertEqual(self.plan(), [])
        write_docs(self.data, [("streams", "wait", {"no": 7, "title": "Parked card", "state": "parked", "waitingOn": "the nightly run",
                                                    "due": "2026-12-10T08:00:00Z", "atDue": "check", "news": "Something new"})])
        ops = self.plan(now=NOW + timedelta(minutes=5))
        path = "cards/" + mirror.doc_id({"id": "wait"})
        self.assertEqual([(op["op"], op["path"], op.get("ifVersion")) for op in ops], [("set", path, 1), ("set", "copy/board", 1)])
        self.assertEqual(ops[0]["data"]["news"], "Something new")
        self.assertEqual(ops[1]["data"]["copiedAt"], "2026-12-09T10:05:00Z")
        self.written(ops)
        self.assertEqual((self.state["docs"][path]["version"], self.state["docs"]["copy/board"]["version"]), (2, 2))
        # A field the card dropped is not merged into what the copy holds: the whole document is set again.
        write_docs(self.data, [("streams", "wait", {"no": 7, "title": "Parked card", "state": "parked", "waitingOn": "the nightly run", "due": "2026-12-10T08:00:00Z", "atDue": "check"})])
        ops = self.plan()
        self.assertEqual((ops[0]["op"], "news" in ops[0]["data"]), ("set", False))

    def test_a_closed_card_is_deleted(self):
        self.written(self.plan())
        write_docs(self.data, [("streams", "wait", {"no": 7, "title": "Parked card", "state": "done"})])
        ops = self.plan()
        path = "cards/" + mirror.doc_id({"id": "wait"})
        self.assertEqual([(op["op"], op["path"], op.get("ifVersion")) for op in ops], [("delete", path, 1), ("set", "copy/board", 1)])
        self.assertNotIn("data", ops[0])
        self.assertEqual(ops[1]["data"]["order"], [mirror.doc_id({"id": "ask"})])
        self.written(ops)
        self.assertNotIn(path, self.state["docs"])

    def test_off_deletes_every_document_it_knows_then_marks_the_board_off(self):
        self.written(self.plan())
        ops = self.plan(off=True)
        self.assertEqual([op["op"] for op in ops], ["delete", "delete", "set"])
        self.assertEqual(ops[-1], {"op": "set", "path": "copy/board", "data": {"off": True}, "ifVersion": 1, "hash": mirror.digest({"off": True})})
        self.assertNotIn("Card that asks", json.dumps(ops))
        self.written(ops)
        self.assertEqual(list(self.state["docs"]), ["copy/board"])
        self.assertEqual(self.plan(off=True), [])
        # On again: every card is set anew, and the board leaves off.
        ops = self.plan()
        self.assertEqual([(op["op"], "ifVersion" in op) for op in ops], [("set", False), ("set", False), ("set", True)])
        self.assertEqual(ops[-1]["data"]["title"], "Sample board")

    def test_record_refuses_a_result_that_does_not_match_the_plan(self):
        self.written(self.plan())
        write_docs(self.data, [("streams", "fin", {"no": 3, "title": "Reopened", "state": "running"}),
                               ("streams", "wait", {"no": 7, "title": "Parked card", "state": "done"})])
        ops = self.plan()
        self.assertEqual([op["op"] for op in ops], ["delete", "set", "set"])
        before = json.dumps(self.state)
        good = answer(ops)
        for wrong in [{"results": good["results"][:2]},                                          # one result short
                      {"results": [{"version": 2}] + good["results"][1:]},                        # a version on a delete
                      {"results": good["results"][:1] + [{}] + good["results"][2:]},               # no version on a set
                      {"results": good["results"][:2] + [{"version": 1}]},                         # pinned to 1, came back as 1
                      {"error": {"code": "version_mismatch"}}, []]:
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                mirror.record_result(self.state, wrong)
            self.assertEqual(json.dumps(self.state), before)
        mirror.record_result(self.state, good)
        with self.assertRaisesRegex(ValueError, "No plan waits"):
            mirror.record_result(self.state, good)

    def test_a_listing_replaces_what_the_state_knew(self):
        """After a write refused for a stale version, the session lists the collection and records what is there."""
        self.written(self.plan())
        stray = {"id": "cstray", "version": 4, "data": {"title": "left from before"}, "updatedAt": "2026-12-09T09:00:00Z"}
        known = mirror.doc_id({"id": "ask"})
        mirror.record_listings(self.state, [{"collection": "cards", "docs": [{"id": known, "version": 3}, stray]}])
        self.assertEqual(self.state["pending"], [])
        ops = self.plan()
        self.assertEqual([(op["op"], op["path"], op.get("ifVersion")) for op in ops],
                         [("delete", "cards/cstray", 4), ("set", "cards/" + known, 3), ("set", "cards/" + mirror.doc_id({"id": "wait"}), None), ("set", "copy/board", 1)])
        for bad in [{"collection": "cards/x", "docs": []}, {"collection": "cards"}, {"collection": "cards", "docs": [{"id": "x"}]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                mirror.record_listings(self.state, [bad])

    def test_the_pages_of_a_listing_are_taken_together(self):
        """db_list pages a collection: every page of one collection, given in one call, is all of it."""
        self.written(self.plan())
        first, second = [{"collection": "cards", "docs": [{"id": "c" + str(n), "version": 1} for n in range(start, start + 3)]} for start in (0, 3)]
        mirror.record_listings(self.state, [first, second, {"collection": "copy", "docs": [{"id": "board", "version": 2}]}])
        self.assertEqual(sorted(path for path in self.state["docs"] if path.startswith("cards/")), ["cards/c" + str(n) for n in range(6)])
        self.assertEqual(self.state["docs"]["copy/board"], {"hash": None, "version": 2})
        # An empty listing of a collection is a listing too: the state forgets every card.
        mirror.record_listings(self.state, [{"collection": "cards", "docs": []}])
        self.assertEqual(list(self.state["docs"]), ["copy/board"])

    def test_off_after_a_lost_record_deletes_what_the_listing_found(self):
        """A crash between a plan and its --record leaves documents the state does not know: off starts from a
        listing, so it deletes them all."""
        self.plan()  # written to the page, never recorded
        self.state = {"docs": {}, "pending": []}
        mirror.record_listings(self.state, [{"collection": "cards", "docs": [{"id": "c" + str(n), "version": 1} for n in range(50)]},
                                            {"collection": "copy", "docs": [{"id": "board", "version": 1}]}])
        ops = self.plan(off=True)
        self.assertEqual(len(ops), 51)
        self.assertEqual(sorted(op["path"] for op in ops if op["op"] == "delete"), sorted("cards/c" + str(n) for n in range(50)))
        self.assertEqual(ops[-1], {"op": "set", "path": "copy/board", "data": {"off": True}, "ifVersion": 1, "hash": mirror.digest({"off": True})})

    def test_more_than_50_ops_split_into_plans_with_the_board_last(self):
        write_docs(self.data, [("streams", "many" + str(n), {"no": 100 + n, "title": "Card " + str(n), "state": "running"}) for n in range(58)])
        ops = self.plan()
        self.assertEqual(len(ops), 61)
        plans = self.state["pending"]
        self.assertEqual([len(part) for part in plans], [50, 11])
        self.assertEqual(plans[1][-1]["path"], "copy/board")
        mirror.record_result(self.state, answer(plans[0]))
        self.assertEqual(len(self.state["pending"]), 1)
        mirror.record_result(self.state, answer(self.state["pending"][0]))
        self.assertEqual((len(self.state["docs"]), self.state["pending"]), (61, []))


class PushTextTest(unittest.TestCase):
    """The line `board.py push-text` makes for the phone push (board_push.py)."""

    def board(self, *extra, settings=None):
        cards = [{"id": "a", "no": 35, "state": "you", "title": "Card A"}, {"id": "b", "no": 41, "state": "you", "title": "Card B"},
                 {"id": "r", "no": 7, "state": "running", "title": "Running"}]
        items = [{"id": "i1", "stream": "b", "status": "open", "askedBy": "claude", "title": "Second card ask", "order": 1},
                 {"id": "i2", "stream": "a", "status": "open", "askedBy": "claude", "title": "Deploy 8778 tonight?", "order": 2},
                 {"id": "i3", "stream": "a", "status": "open", "askedBy": "claude", "title": "Earlier ask", "order": 1},
                 {"id": "mine", "stream": "a", "status": "open", "askedBy": "you", "title": "My own note"},
                 {"id": "run", "stream": "r", "status": "open", "askedBy": "claude", "title": "On a running card"},
                 {"id": "shut", "stream": "a", "status": "closed", "askedBy": "claude", "title": "Closed"}] + list(extra)
        meta = [{"id": "settings", **settings}] if settings else []
        return {"meta": meta, "streams": cards, "items": items}

    def test_the_line(self):
        board = self.board()
        self.assertEqual(board_push.push_text(board, ["i2"]), "W35 needs you: Deploy 8778 tonight?")
        # Cards in the board's order; the title is the first card's first ask among the new ones.
        self.assertEqual(board_push.push_text(board, ["i1", "i2"]), "W35, W41 need you: Deploy 8778 tonight?")
        self.assertEqual(board_push.push_text(board, ["i1", "i2", "i3"]), "W35, W41 need you: Earlier ask")
        self.assertEqual(board_push.push_text(self.board(settings={"pushNumbersOnly": True}), ["i1", "i2"]), "W35, W41 need you")
        # Nothing for the person's own items, a card not waiting on the person, a closed item or an unknown id.
        for ids in [["mine"], ["run"], ["shut"], ["nope"], []]:
            self.assertEqual(board_push.push_text(board, ids), "", ids)
        self.assertEqual(board_push.push_text(board, ["mine", "run", "i1"]), "W41 needs you: Second card ask")

    def test_under_200_characters(self):
        long_title = "word " * 80
        line = board_push.push_text(self.board({"id": "long", "stream": "b", "status": "open", "askedBy": "claude", "title": long_title}), ["long"])
        self.assertLess(len(line), 200)
        self.assertTrue(line.startswith("W41 needs you: word word") and line.endswith("..."), line)
        many = {"meta": [], "streams": [{"id": "s" + str(n), "no": 1000 + n, "state": "you"} for n in range(40)],
                "items": [{"id": "q" + str(n), "stream": "s" + str(n), "status": "open", "askedBy": "claude", "title": "Ask"} for n in range(40)]}
        line = board_push.push_text(many, ["q" + str(n) for n in range(40)])
        self.assertLess(len(line), 200)
        self.assertRegex(line, r"^W\d+(, W\d+)* and \d+ more need you$")


class MirrorCommandTest(BoardTest):
    def test_push_text_command(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 35, "title": "Card", "state": "you"}},
                   {"op": "set", "collection": "items", "doc_id": "i", "data": {"stream": "a", "status": "open", "askedBy": "claude", "title": "Pick one"}})
        self.assertEqual(self.cli("push-text", "i").stdout, "W35 needs you: Pick one\n")
        self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushNumbersOnly": True}})
        self.assertEqual(self.cli("push-text", "i").stdout, "W35 needs you\n")
        none = self.cli("push-text", "other")
        self.assertEqual((none.returncode, none.stdout), (0, ""))

    def test_push_text_for_a_team_note_stamps_pushed_at(self):
        """The home waiter woke for a new team note: push-text prints its line, keeps the note's words off it, and
        stamps pushedAt, so the waiter does not wake for it again."""
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "note-n1", "data": {"no": 5, "title": "From Bob: Secret plan", "state": "incoming", "team": {"role": "recipient"}}},
                   {"op": "set", "collection": "items", "doc_id": "note-n1", "data": {"stream": "note-n1", "status": "open", "askedBy": "team", "by": {"id": "bob", "name": "Bob"},
                                                                                      "title": "Secret plan", "pushedAt": None}},
                   {"op": "set", "collection": "streams", "doc_id": "track-n2", "data": {"no": 6, "title": "To Bob: check", "state": "you", "team": {"role": "sender"}}},
                   {"op": "set", "collection": "items", "doc_id": "track-n2", "data": {"stream": "track-n2", "status": "open", "askedBy": "team", "by": {"id": "bob", "name": "Bob"},
                                                                                       "title": "Bob replied", "pushedAt": None}})
        self.assertEqual(self.cli("push-text", "note-n1").stdout, "W5 needs you: Note from Bob\n")
        self.assertEqual(self.cli("push-text", "track-n2").stdout, "W6 needs you: Bob replied\n")
        self.write({"op": "set", "collection": "streams", "doc_id": "reply-n3", "data": {"no": 7, "title": "Answer from Bob", "state": "incoming", "team": {"role": "answers"}}},
                   {"op": "set", "collection": "items", "doc_id": "reply-n3", "data": {"stream": "reply-n3", "status": "open", "askedBy": "team", "by": {"id": "bob", "name": "Bob"},
                                                                                       "title": "Seen, thanks", "pushedAt": None}})
        self.assertEqual(self.cli("push-text", "reply-n3").stdout, "W7 needs you: Bob replied\n")
        items = {item["id"]: item for item in mirror.read_data(self.project / ".claude" / "board" / "data")["items"]}
        self.assertRegex(str(items["note-n1"]["pushedAt"]), r"^\d{4}-\d{2}-\d{2}T")
        self.assertRegex(str(items["track-n2"]["pushedAt"]), r"^\d{4}-\d{2}-\d{2}T")
        board_docs = mirror.read_data(self.project / ".claude" / "board" / "data")
        self.assertEqual(board.new_team_notes(board_docs, "home", "home"), [])

    def test_a_pushed_at_stamp_on_an_item_that_changed_since_is_refused(self):
        """A second reply rewrote the item after push-text read it: the stamp, pinned on the version read, is refused,
        and the item stays unpushed for the next wake."""
        self.start_server()
        self.write({"op": "set", "collection": "items", "doc_id": "track-n2", "data": {"stream": "track-n2", "status": "open", "askedBy": "team", "title": "Bob replied", "pushedAt": None}})
        read = json.loads(self.cli("get", "items", "track-n2").stdout)["version"]
        self.write({"op": "set", "collection": "items", "doc_id": "track-n2", "data": {"stream": "track-n2", "status": "open", "askedBy": "team", "title": "Cara replied", "pushedAt": None}})
        server = board.read_server_file(self.project)
        board.stamp_pushed(server, {"track-n2": read})
        self.assertIsNone(json.loads(self.cli("get", "items", "track-n2").stdout)["data"]["pushedAt"])
        board.stamp_pushed(server, {"track-n2": read + 1})
        self.assertRegex(str(json.loads(self.cli("get", "items", "track-n2").stdout)["data"]["pushedAt"]), r"^\d{4}-")

    def test_command_refuses_a_folder_without_a_board(self):
        # setUp wrote the pointer, but there is no data folder yet.
        result = self.cli("mirror")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No board in", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse((self.project / ".claude" / "board" / "mirror").exists())
        # Data but no pointer.
        (self.project / ".claude" / "board" / "data").mkdir(parents=True)
        (self.project / ".claude" / "board.json").unlink()
        result = self.cli("mirror", "--off")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.project / ".claude" / "board" / "mirror").exists())

    def test_command_plans_records_and_leaks_no_token(self):
        fake_token = "fake-token-6f1c2d9e8b7a"
        board = self.project / ".claude" / "board"
        board.mkdir(parents=True)
        (board / "server.json").write_text(json.dumps({"port": 0, "pid": 0, "token": fake_token}))
        self.start_server()  # takes the token from the old server.json
        self.assertEqual(self.info["token"], fake_token)
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}},
                   {"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "Visible card", "state": "running"}},
                   {"op": "set", "collection": "streams", "doc_id": "b", "data": {"no": 2, "title": "Parked", "state": "parked", "waitingOn": "x", "due": utc_in(3600), "atDue": "ask"}},
                   {"op": "set", "collection": "items", "doc_id": "i", "data": {"stream": "a", "status": "open", "askedBy": "claude", "title": "Ask"}})

        result = self.cli("mirror", "--slug", "page-1")
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(sorted(plan), ["asks", "cards", "changed", "ops", "slug"])
        self.assertEqual((plan["changed"], plan["cards"], plan["asks"], len(plan["ops"])), (True, 2, 1, 3))
        # The ops are db_write's as they are: no hash, no field of ours.
        self.assertEqual({key for op in plan["ops"] for key in op}, {"op", "path", "data"})
        self.assertIn("Visible card", result.stdout)
        for leak in [fake_token, "127.0.0.1", str(self.project)]:
            self.assertNotIn(leak, result.stdout)

        # The session saves what db_write returned and records it; the next run with the same cards plans nothing.
        result_file = self.project / "result.json"
        result_file.write_text(json.dumps(answer(plan["ops"])))
        recorded = self.cli("mirror", "--slug", "page-1", "--record", str(result_file))
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        self.assertEqual(json.loads(recorded.stdout), {"slug": "page-1", "recorded": 3, "waiting": 0})
        self.assertEqual(json.loads(self.cli("mirror", "--slug", "page-1").stdout), {"ops": [], "cards": 2, "asks": 1, "changed": False, "slug": "page-1"})
        # A result recorded twice is refused, and nothing changes.
        state = (board / "mirror" / "state.json").read_text()
        again = self.cli("mirror", "--slug", "page-1", "--record", str(result_file))
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("No plan waits for a result", again.stderr)
        self.assertEqual((board / "mirror" / "state.json").read_text(), state)

        off = json.loads(self.cli("mirror", "--off", "--slug", "page-1").stdout)
        self.assertEqual([(op["op"], op.get("ifVersion")) for op in off["ops"]], [("delete", 1), ("delete", 1), ("set", 1)])
        self.assertEqual(off["ops"][-1]["data"], {"off": True})
        self.assertNotIn("Visible card", json.dumps(off))
        # The command never writes meta/mirror.
        self.assertEqual(self.call("GET", "/api/docs/meta/mirror")[0], 404)

    def test_state_is_kept_per_slug(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "Card", "state": "running"}})
        state = self.project / ".claude" / "board" / "mirror" / "state.json"
        # No slug anywhere: the plan is printed and nothing is kept.
        first = json.loads(self.cli("mirror").stdout)
        self.assertEqual((first["slug"], len(first["ops"])), ("", 2))
        self.assertFalse(state.exists())
        refused = self.cli("mirror", "--record", str(self.project / "none.json"))
        self.assertIn("give --slug", refused.stderr)

        plan = json.loads(self.cli("mirror", "--slug", "one").stdout)
        (self.project / "r.json").write_text(json.dumps(answer(plan["ops"])))
        self.assertEqual(self.cli("mirror", "--slug", "one", "--record", str(self.project / "r.json")).returncode, 0)
        self.assertEqual(json.loads(self.cli("mirror", "--slug", "one").stdout)["ops"], [])
        # Another page starts afresh: every document is set, none pinned.
        other = json.loads(self.cli("mirror", "--slug", "two").stdout)
        self.assertEqual([("ifVersion" in op, op["op"]) for op in other["ops"]], [(False, "set"), (False, "set")])
        # ...and the first page keeps what it knew.
        self.assertEqual(json.loads(self.cli("mirror", "--slug", "one").stdout)["ops"], [])
        self.assertEqual(sorted(json.loads(state.read_text())["pages"]), ["one", "two"])
        # meta/mirror.slug is the default.
        self.write({"op": "set", "collection": "meta", "doc_id": "mirror", "data": {"wanted": True, "state": "published", "slug": "two", "format": "db"}})
        self.assertEqual(json.loads(self.cli("mirror").stdout)["slug"], "two")

    def test_an_old_html_copy_is_moved_or_switched_off_as_before(self):
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Old board"}},
                   {"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "Visible card", "state": "running"}},
                   {"op": "set", "collection": "meta", "doc_id": "mirror", "data": {"wanted": True, "state": "published", "slug": "old-page", "version": "v1", "handledWanted": True}})
        plan = json.loads(self.cli("mirror").stdout)
        self.assertEqual((plan["slug"], plan["migrate"], len(plan["ops"])), ("old-page", True, 2))
        # Switched off before it moved: the old switched-off page, no card text, and no database plan.
        off = self.cli("mirror", "--off")
        self.assertEqual(off.returncode, 0, off.stderr)
        line = json.loads(off.stdout)
        page = self.project / ".claude" / "board" / "mirror" / "index.html"
        self.assertEqual(line, {"format": "html", "path": str(page.resolve()), "slug": "old-page"})
        text = page.read_text()
        self.assertIn("<h1>Old board</h1>", text)
        self.assertIn("This copy was switched off at ", text)
        self.assertNotIn("Visible card", text)
        self.assertNotIn("<script", text)
        # Once moved (format db), a plan, never the old page; a plan for another page never migrates.
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"format": "db"}})
        self.assertNotIn("migrate", json.loads(self.cli("mirror").stdout))
        self.assertEqual(json.loads(self.cli("mirror", "--off").stdout)["ops"][-1]["data"], {"off": True})
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"format": ""}})
        self.assertNotIn("migrate", json.loads(self.cli("mirror", "--slug", "new-page").stdout))

    def test_record_takes_the_pages_of_a_listing_in_one_call(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "Card", "state": "running"}})
        pages = []
        for number, ids in enumerate([["x1", "x2"], ["x3"]]):
            pages.append(self.project / ("page" + str(number) + ".json"))
            pages[-1].write_text(json.dumps({"collection": "cards", "docs": [{"id": doc_id, "version": 2, "data": {}} for doc_id in ids]}))
        recorded = self.cli("mirror", "--slug", "s", "--record", *map(str, pages))
        self.assertEqual(json.loads(recorded.stdout), {"slug": "s", "recorded": 3, "waiting": 0})
        off = json.loads(self.cli("mirror", "--off", "--slug", "s").stdout)
        self.assertEqual([(op["op"], op["path"]) for op in off["ops"][:3]], [("delete", "cards/x1"), ("delete", "cards/x2"), ("delete", "cards/x3")])
        # A result and a listing together are refused.
        (self.project / "r.json").write_text(json.dumps({"results": []}))
        mixed = self.cli("mirror", "--slug", "s", "--record", str(pages[0]), str(self.project / "r.json"))
        self.assertIn("not both", mixed.stderr)

    def test_command_prints_several_plans_as_a_list(self):
        self.start_server()
        self.write(*[{"op": "set", "collection": "streams", "doc_id": "s" + str(n), "data": {"no": n + 1, "title": "Card " + str(n), "state": "running"}} for n in range(60)])
        plans = json.loads(self.cli("mirror").stdout)
        self.assertIsInstance(plans, list)
        self.assertEqual([len(part["ops"]) for part in plans], [50, 11])
        self.assertEqual(plans[1]["ops"][-1]["path"], "copy/board")
        self.assertTrue(all(part["changed"] and part["cards"] == 60 for part in plans))


class CopyPageTest(unittest.TestCase):
    """mirror_page.html in headless Chrome, its database a stand-in that answers onSnapshot from fixture documents."""

    STAND_IN = """<script>
window.copied = []; window.refuse = false; window.listeners = {};
window.fixture = { copy: [], cards: [] };
const snapOf = (name) => ({ docs: (window.fixture[name] || []).map(doc => ({ id: doc.id, data: () => doc.data })), metadata: { fromCache: false } });
window.feed = (name) => (window.listeners[name] || []).forEach(listener => listener(snapOf(name)));
window.claude = { use: async (name) => name !== "db" ? null : { collection: (name) => ({ onSnapshot: (listener) => {
  (window.listeners[name] = window.listeners[name] || []).push(listener); listener(snapOf(name)); return () => {}; } }) } };
Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (text) => { if (window.refuse) throw new Error("refused"); window.copied.push(text); } } });
</script>"""

    PROBE = """<script>
(async () => {
  const tick = () => new Promise(done => setTimeout(done, 30));
  const text = (selector) => [...document.querySelectorAll(selector)].map(node => node.textContent);
  const seen = () => ({ title: document.getElementById("title").textContent, asof: document.getElementById("asof").textContent,
    note: !document.getElementById("note").hidden, groups: text("h2"), cards: text("h3"), asks: text(".ask h4"), pills: text(".state"),
    answers: [...document.querySelectorAll("button[data-answer]")].map(b => b.dataset.answer), plain: text(".plain"),
    pre: text("pre"), cells: text("td"), muted: text(".muted"), scripts: document.querySelectorAll("#cards script").length,
    wide: document.documentElement.scrollWidth > innerWidth, width: innerWidth });
  window.fixture = FIXTURE;
  await tick(); feed("copy"); feed("cards"); await tick();
  const out = { on: seen() };
  const buttons = document.querySelectorAll("button[data-answer]");
  buttons[0].click(); await tick();
  out.tapped = { copied: window.copied.slice(), toast: document.getElementById("toast").textContent, shown: !document.getElementById("toast").hidden };
  window.refuse = true; buttons[buttons.length - 1].click(); await tick();
  const selectable = document.querySelector("#toast .answer");
  out.refused = { copied: window.copied.slice(), toast: document.getElementById("toast").textContent, selectable: selectable && selectable.textContent,
                  userSelect: selectable && getComputedStyle(selectable).userSelect };
  window.fixture = { copy: [{ id: "board", data: { off: true } }], cards: FIXTURE.cards }; feed("copy"); await tick();
  out.off = seen();
  window.fixture = { copy: [], cards: [] }; feed("copy"); feed("cards"); await tick();
  out.missing = seen();
  parent.postMessage(JSON.stringify(out), "*");
})();
</script>"""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="board-mirror-")) / "data"
        self.addCleanup(shutil.rmtree, self.data.parent, ignore_errors=True)
        write_docs(self.data, sample_board() + [
            ("streams", "two", {"no": 36, "title": "Card with two asks", "state": "running",
                                "blocks": [{"t": "note", "label": "Draft", "v": "<script>window.ran = 1</script> & a very long line " + "x" * 300}]}),
            ("streams", "nono", {"title": "Card without a number", "state": "idle"}),
            ("items", "q1", {"stream": "two", "status": "open", "askedBy": "claude", "title": "First of two", "order": 1, "options": ["Yes", "No"]}),
            ("items", "q2", {"stream": "two", "status": "open", "askedBy": "claude", "title": "Second of two", "order": 2, "options": ["Now", "Later"]}),
            ("items", "q3", {"stream": "nono", "status": "open", "askedBy": "claude", "title": "Ask on a card without a number", "options": ["Fine"]})])

    def run_page(self, width):
        """Runs the page in a frame `width` pixels wide (headless Chrome's window is at least 500), with the database's
        documents planned from the fixture board, and returns what the probe saw."""
        ops, _, _ = mirror.plan(self.data, {}, NOW)
        fixture = {"copy": [{"id": "board", "data": ops[-1]["data"]}], "cards": [{"id": op["path"].split("/")[1], "data": op["data"]} for op in ops[:-1]]}
        return self.run_framed(self.STAND_IN, self.PROBE.replace("FIXTURE", json.dumps(fixture).replace("<", "\\u003c")), width)

    def run_framed(self, stand_in, probe, width):
        page = PAGE.read_text()
        html = page.replace("<body>", "<body>" + stand_in, 1).replace("</body>", probe + "</body>", 1)
        folder = Path(tempfile.mkdtemp(prefix="board-chrome-"))
        try:
            (folder / "page.html").write_text(html)
            (folder / "probe.html").write_text('<!DOCTYPE html><html><body style="margin:0"><pre id="out"></pre><iframe src="page.html" style="width:' + str(width)
                                               + 'px;height:800px;border:0"></iframe><script>addEventListener("message", (event) => { document.getElementById("out").textContent = event.data; });</script></body></html>')
            dumped = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic",
                                     "--window-size=1280,1000", "--virtual-time-budget=15000", "--user-data-dir=" + str(folder / "profile"), "--dump-dom", (folder / "probe.html").as_uri()],
                                    capture_output=True, text=True, timeout=60).stdout
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        found = re.search(r'<pre id="out">(.*?)</pre>', dumped, re.S)
        self.assertTrue(found, dumped[-500:])
        return json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))

    def test_page_shape_for_claude_ai(self):
        page = PAGE.read_text()
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        lines = page.splitlines()
        title_at = lines.index("<title>Board copy</title>")
        search = re.fullmatch(r'<meta name="claude:search" content="([^"]*)">', lines[title_at + 1])
        self.assertIsNotNone(search, lines[title_at + 1])
        self.assertLess(len(search.group(1)), 600)
        self.assertIn(search.group(1).count(". ") + 1, (2, 3, 4))
        self.assertIn('<meta name="viewport" content="width=device-width, initial-scale=1">', page)
        # The shell holds no card text and loads nothing: the session declares db, and every value goes in as text.
        for absent in ["src=", "<link", "viewport-fit", "<form", "innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "fetch(", "Sample board"]:
            self.assertNotIn(absent, page)

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_page_renders_the_copy_and_copies_an_answer(self):
        result = self.run_page(760)
        on = result["on"]
        self.assertEqual((on["title"], on["note"]), ("Sample board", True))
        self.assertRegex(on["asof"], r"^Copied at .*\d")
        self.assertNotIn("unknown", on["asof"])
        self.assertEqual(on["groups"], ["Needs you", "Running", "Idle", "Parked"])
        self.assertEqual(on["cards"], ["W35Card that asks", "W36Card with two asks", "Card without a number", "W7Parked card"])
        self.assertEqual(on["pills"], ["your move", "running", "idle", "parked"])
        # One ask on a card: no number. Two: numbered, and the answer names the ask.
        self.assertEqual(on["asks"], ["Which way?", "Ask 1: First of two", "Ask 2: Second of two", "Ask on a card without a number"])
        self.assertEqual(on["answers"], ["W35 A", "W35 B", "W35 C", "W36 1 A", "W36 1 B", "W36 2 A", "W36 2 B"])
        # A card without a number shows its options, not tappable.
        self.assertEqual(on["plain"], ["AFine"])
        self.assertIn("Waiting on the nightly run. Due 2026-12-10 08:00 UTC.", on["muted"])
        self.assertEqual(on["cells"], ["1", "2"])
        # Card text is text: the script in a note shows as written and never runs.
        self.assertTrue(on["pre"][0].startswith("<script>window.ran = 1</script> & a very long line"))
        self.assertEqual(on["scripts"], 0)

        self.assertEqual(result["tapped"], {"copied": ["W35 A"], "toast": "Copied: W35 A, paste it into the Claude app", "shown": True})
        # The clipboard refused: nothing copied, and the answer is shown to select by hand.
        self.assertEqual(result["refused"], {"copied": ["W35 A"], "toast": "Copy this answer and paste it into the Claude app: W36 2 B",
                                             "selectable": "W36 2 B", "userSelect": "all"})

        for state, said in [("off", "This copy is switched off."), ("missing", "This copy has not been written yet.")]:
            self.assertEqual((result[state]["title"], result[state]["asof"], result[state]["note"], result[state]["cards"], result[state]["answers"]),
                             ("Board copy", said, False, [], []), state)

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_page_says_at_once_when_the_database_is_refused_and_keeps_a_read_error(self):
        report = """<script>(async () => { await new Promise(done => setTimeout(done, WAIT));
          parent.postMessage(JSON.stringify(document.getElementById("asof").textContent), "*"); })();</script>"""
        refused = '<script>window.claude = { use: () => Promise.reject(new Error("db refused")) };</script>'
        self.assertEqual(self.run_framed(refused, report.replace("WAIT", "50"), 400), "Could not open the copy's data: db refused. Reopen the page.")
        # A read that fails before the first answer: its message stays past the 10 s loading timer.
        failing = """<script>window.claude = { use: async () => ({ collection: () => ({ onSnapshot: (ok, error) => { error(new Error("no")); return () => {}; } }) }) };</script>"""
        self.assertEqual(self.run_framed(failing, report.replace("WAIT", "11000"), 400), "Could not read the copy. Reopen the page.")

    @unittest.skipUnless(CHROME, "needs Chrome to lay out the page's CSS")
    def test_page_has_no_sideways_scroll_at_360_px(self):
        result = self.run_page(360)
        self.assertEqual(result["on"]["width"], 360)
        self.assertFalse(result["on"]["wide"])


if __name__ == "__main__":
    unittest.main()
