"""Tests for the read-only copy of the board (mirror.py, mirror_page.html, `board.py mirror`) and the phone push line
(board_push.py, `board.py push-text`). Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import CHROME, NODE, REAL_HOME, BoardTest, page_function, utc_in

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
PAGE = SKILL / "mirror_page.html"
sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_phone  # noqa: E402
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
        self.assertEqual(asking["asks"], [{"ref": board_phone.ref("open1"), "rev": asking["asks"][0]["rev"], "ans": asking["asks"][0]["ans"], "status": "open",
                                           "title": "Which way?", "recommend": "Option one first", "blocks": [{"t": "table", "head": ["a", "b"], "rows": [["1", "2"]]}],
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
        self.assertEqual(ops[-1]["data"], {"title": "Sample board", "order": [op["path"].split("/")[1] for op in ops[:2]], "cards": 2, "asks": 1,
                                           "pasteTo": "your Claude Code session in " + self.data.resolve().parents[2].name, "teamNotes": 0,
                                           "copiedAt": "2026-12-09T10:00:00Z"})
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

    def test_team_notes_go_as_a_count_and_a_new_one_changes_the_copy(self):
        self.assertEqual(self.plan()[-1]["data"]["teamNotes"], 0)
        write_docs(self.data, [
            ("streams", "note-abc", {"no": 40, "title": "From Bob: teammate words", "state": "incoming", "team": {"noteId": "abc", "role": "recipient"}}),
            ("streams", "note-old", {"no": 41, "title": "From Bob: older words", "state": "incoming", "archived": True, "team": {"noteId": "old", "role": "recipient"}})])
        self.state = {"docs": {}, "pending": []}
        ops = self.plan()
        self.assertEqual(ops[-1]["data"]["teamNotes"], 1)
        # Both cards stay out of cards/, and no word of them goes.
        self.assertEqual(sorted(op["path"] for op in ops if op["path"].startswith("cards/")), sorted("cards/" + mirror.doc_id({"id": card_id}) for card_id in ["ask", "wait"]))
        self.assertNotIn("words", json.dumps(ops))
        self.written(ops)
        self.assertEqual(self.plan(), [])
        # One more note: the head is written again (board.py mirror says changed), with the new count only.
        write_docs(self.data, [("streams", "note-new", {"no": 42, "title": "From Ann: new words", "state": "incoming", "team": {"noteId": "new", "role": "recipient"}})])
        ops = self.plan()
        self.assertEqual([(op["path"], op["data"]["teamNotes"]) for op in ops], [("copy/board", 2)])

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

    def test_off_marks_the_board_off_first_then_deletes_every_document_it_knows(self):
        self.written(self.plan())
        ops = self.plan(off=True)
        self.assertEqual([op["op"] for op in ops], ["set", "delete", "delete"])
        self.assertEqual(ops[0], {"op": "set", "path": "copy/board", "data": {"off": True}, "ifVersion": 1, "hash": mirror.digest({"off": True})})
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
        # Past 50 ops, the board goes off in the first plan, so the page hides its reply buttons before the deletes.
        self.assertEqual(ops[0], {"op": "set", "path": "copy/board", "data": {"off": True}, "ifVersion": 1, "hash": mirror.digest({"off": True})})
        self.assertEqual(mirror.split(ops)[0][0]["path"], "copy/board")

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
        # Nothing for the person's own items, a closed item or an unknown id.
        for ids in [["mine"], ["shut"], ["nope"], []]:
            self.assertEqual(board_push.push_text(board, ids), "", ids)
        self.assertEqual(board_push.push_text(board, ["mine", "run", "i1"]), "W41, W7 need you: Second card ask")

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
        self.assertEqual(self.cli("push-text", "i").stdout, "W35 needs you: W35-D1 Pick one\n")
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
        self.assertEqual(sorted(plan), ["asks", "cards", "changed", "ops", "read", "shellVersion", "slug"])
        # The two cards, copy/poll and copy/board.
        self.assertEqual((plan["changed"], plan["cards"], plan["asks"], len(plan["ops"])), (True, 2, 1, 4))
        self.assertEqual([op["path"] for op in plan["ops"]][2:], ["copy/poll", "copy/board"])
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
        self.assertEqual(json.loads(recorded.stdout), {"slug": "page-1", "recorded": 4, "waiting": 0})
        self.assertEqual(json.loads(self.cli("mirror", "--slug", "page-1").stdout),
                         {"ops": [], "cards": 2, "asks": 1, "changed": False, "slug": "page-1", "read": False, "shellVersion": mirror.SHELL_VERSION})
        # A result recorded twice is refused, and nothing changes.
        state = (board / "mirror" / "state.json").read_text()
        again = self.cli("mirror", "--slug", "page-1", "--record", str(result_file))
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("No plan waits for a result", again.stderr)
        self.assertEqual((board / "mirror" / "state.json").read_text(), state)

        off = json.loads(self.cli("mirror", "--off", "--slug", "page-1").stdout)
        self.assertEqual([(op["op"], op.get("ifVersion")) for op in off["ops"]], [("set", 1), ("delete", 1), ("delete", 1), ("delete", 1)])
        self.assertEqual(off["ops"][-1]["path"], "copy/poll")
        self.assertEqual(off["ops"][0]["data"], {"off": True})
        self.assertNotIn("Visible card", json.dumps(off))
        # The command never writes meta/mirror.
        self.assertEqual(self.call("GET", "/api/docs/meta/mirror")[0], 404)

    def test_state_is_kept_per_slug(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "Card", "state": "running"}})
        state = self.project / ".claude" / "board" / "mirror" / "state.json"
        # No slug anywhere: the plan is printed and nothing is kept.
        first = json.loads(self.cli("mirror").stdout)
        self.assertEqual((first["slug"], len(first["ops"])), ("", 3))
        self.assertFalse(state.exists())
        refused = self.cli("mirror", "--record", str(self.project / "none.json"))
        self.assertIn("give --slug", refused.stderr)

        plan = json.loads(self.cli("mirror", "--slug", "one").stdout)
        (self.project / "r.json").write_text(json.dumps(answer(plan["ops"])))
        self.assertEqual(self.cli("mirror", "--slug", "one", "--record", str(self.project / "r.json")).returncode, 0)
        self.assertEqual(json.loads(self.cli("mirror", "--slug", "one").stdout)["ops"], [])
        # Another page starts afresh: every document is set, none pinned.
        other = json.loads(self.cli("mirror", "--slug", "two").stdout)
        self.assertEqual([("ifVersion" in op, op["op"]) for op in other["ops"]], [(False, "set")] * 3)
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
        self.assertEqual((plan["slug"], plan["migrate"], len(plan["ops"])), ("old-page", True, 3))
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
        # A db page from before 0.35.0 (no shellVersion) is left alone, on and off: a new page takes its place.
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"format": "db"}})
        for args in [(), ("--off",)]:
            said = json.loads(self.cli("mirror", *args).stdout)
            self.assertEqual((said["ops"], said["newPage"], said["slug"], said["orphanSlug"]), ([], True, "old-page", "old-page"), args)
            self.assertIn("still holds card text: delete it on claude.ai", said["tell"])
            self.assertNotIn("migrate", said)
        # Once on this version's shell, a plan, never the old page; a plan for another page never migrates.
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"shellVersion": mirror.SHELL_VERSION}})
        self.assertNotIn("newPage", json.loads(self.cli("mirror").stdout))
        self.assertNotIn("republish", json.loads(self.cli("mirror").stdout))
        # A page on an older shell of 0.35.0 or later is republished over its slug.
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"shellVersion": mirror.SHELL_VERSION - 1}})
        self.assertIs(json.loads(self.cli("mirror").stdout)["republish"], True)
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"shellVersion": mirror.SHELL_VERSION}})
        self.assertEqual(json.loads(self.cli("mirror", "--off").stdout)["ops"][0]["data"], {"off": True})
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
        self.assertEqual([(op["op"], op["path"]) for op in off["ops"][1:4]], [("delete", "cards/x1"), ("delete", "cards/x2"), ("delete", "cards/x3")])
        # A result and a listing together are refused.
        (self.project / "r.json").write_text(json.dumps({"results": []}))
        mixed = self.cli("mirror", "--slug", "s", "--record", str(pages[0]), str(self.project / "r.json"))
        self.assertIn("not both", mixed.stderr)

    def test_command_prints_several_plans_as_a_list(self):
        self.start_server()
        self.write(*[{"op": "set", "collection": "streams", "doc_id": "s" + str(n), "data": {"no": n + 1, "title": "Card " + str(n), "state": "running"}} for n in range(60)])
        plans = json.loads(self.cli("mirror").stdout)
        self.assertIsInstance(plans, list)
        self.assertEqual([len(part["ops"]) for part in plans], [50, 12])
        self.assertEqual(plans[1]["ops"][-1]["path"], "copy/board")
        self.assertTrue(all(part["changed"] and part["cards"] == 60 for part in plans))


class CopyPageTest(unittest.TestCase):
    """mirror_page.html in headless Chrome, its database a stand-in that answers onSnapshot from fixture documents and
    keeps each write the page makes, resolved or refused when the probe says so."""

    STAND_IN = """<script>
window.listeners = {}; window.fixture = { copy: [], cards: [], replies: [] }; window.writes = []; window.copied = [];
const snapOf = (name) => ({ docs: (window.fixture[name] || []).map(doc => ({ id: doc.id, data: () => doc.data })), metadata: { fromCache: false } });
window.feed = (name) => (window.listeners[name] || []).forEach(listener => listener(snapOf(name)));
// Each set waits until the probe settles it: window.writes[n].resolve() or .reject({code, message}).
const doc = (path) => ({ set: (data) => new Promise((resolve, reject) => { window.writes.push({ path, data, resolve, reject }); }) });
window.claude = { use: async (name) => name !== "db" ? null : { doc, collection: (name) => ({ onSnapshot: (listener) => {
  (window.listeners[name] = window.listeners[name] || []).push(listener); listener(snapOf(name)); return () => {}; } }) } };
Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (text) => { window.copied.push(text); } } });
</script>"""

    PROBE = """<script>
(async () => {
  const tick = (ms) => new Promise(done => setTimeout(done, ms || 30));
  const all = (selector) => [...document.querySelectorAll(selector)];
  const text = (selector) => all(selector).map(node => node.textContent);
  const click = async (node) => { node.click(); await tick(); };
  const seen = () => ({ title: document.getElementById("title").textContent, asof: document.getElementById("asof").textContent,
    poll: document.getElementById("poll").textContent, late: document.getElementById("poll").classList.contains("late"),
    tabs: text("#tabs button"), pressed: text("#tabs button[aria-pressed=true]"), groups: text("#cards h2"), heads: text(".cardtitle"), lines: text(".headline"),
    open: all(".cardhead").map(b => b.getAttribute("aria-expanded")), asks: text(".ask h4"), choices: all("[data-choice]").length,
    replies: text(".replies li"), bar: document.getElementById("bar").hidden ? "" : document.getElementById("barText").textContent,
    pre: text("pre"), cells: text("td"), muted: text(".muted"), scripts: document.querySelectorAll("#cards script").length, recent: text("#recent li"),
    wide: document.documentElement.scrollWidth > innerWidth, width: innerWidth,
    shown: ["tabs", "bar", "poll"].filter(id => getComputedStyle(document.getElementById(id)).display !== "none") });
  const sendFor = (ref) => document.querySelector("[data-send='" + ref + "']");
  const choice = (ref, letter) => document.querySelector("[data-ask='" + ref + "'][data-choice='" + letter + "']");
  window.fixture = FIXTURE;
  await tick(); feed("copy"); feed("cards"); feed("replies"); await tick();
  const out = { first: seen() };
  await click(document.querySelector("#tabs [data-tab=all]"));
  out.all = seen();
  await click(all(".cardhead")[0]); out.opened = seen();
  // Folding: the running card opens on a tap, and closes again.
  const two = all(".cardhead")[1];
  await click(two); out.unfolded = seen().open;
  await click(all(".cardhead")[1]); out.folded = seen().open;
  await click(all(".cardhead")[1]);
  const [first, second] = FIXTURE.refs;
  // A reply: tap B, Reply; a double tap and taps while saving write nothing more.
  await click(choice(first, "B"));
  out.pressed = all("[data-ask='" + first + "'][aria-pressed=true]").map(b => b.dataset.choice);
  await click(sendFor(first)); sendFor(first).click(); await tick();
  out.saving = { writes: window.writes.length, disabled: sendFor(first).disabled, row: sendFor(first).parentNode.textContent, bar: seen().bar };
  window.fixture.replies = [{ id: window.writes[0].path.split("/")[1], data: Object.assign({}, window.writes[0].data) }]; feed("replies"); await tick();
  out.listed = seen().replies;
  // A refusal keeps the draft and its id; the next Reply writes the same document. "unavailable" is tried once more.
  await click(choice(second, "A"));
  await click(sendFor(second));
  window.writes[1].reject({ code: "invalid_argument", message: "too big" }); await tick();
  out.refused = sendFor(second).parentNode.textContent;
  await click(sendFor(second));
  window.writes[2].reject({ code: "unavailable", message: "try later" }); await tick();
  out.retry = window.writes.slice(1).map(w => w.path);
  window.writes[3].resolve(); await tick();
  out.afterRetry = { disabled: sendFor(second).disabled, pressed: all("[data-ask='" + second + "'][aria-pressed=true]").length };
  // The first write lands; the next draft on that ask gets a new id.
  window.writes[0].resolve(); await tick();
  // Its one open ask has a reply: the card moves from Needs you to Sent.
  out.sentView = { groups: seen().groups, tabs: seen().tabs, sent: text(".replyrow .sent"), sound: document.getElementById("sound").checked };
  await click(choice(first, "A")); await click(sendFor(first));
  out.ids = window.writes.map(w => w.path);
  out.doc = window.writes[0].data;
  // Send now: every reply still waiting as one block.
  await click(document.getElementById("sendNow"));
  out.block = document.getElementById("sendBlock").textContent;
  out.hint = document.getElementById("sendHint").textContent;
  await click(document.getElementById("copyBlock"));
  out.copied = window.copied;
  document.getElementById("closeSend").click();
  // Slow: after 10 seconds unacknowledged, the page says it will send when online.
  await tick(10500);
  out.slow = sendFor(first).parentNode.textContent;
  // Received: the session marked the first reply.
  window.fixture.replies = [{ id: window.writes[0].path.split("/")[1], data: Object.assign({}, window.writes[0].data, { status: "received", receivedAt: "2026-12-09T10:04:00Z" }) }];
  feed("replies"); await tick();
  out.received = seen().replies;
  // The 4,000 character cap and the count from 3,500.
  const box = document.querySelector("textarea[data-ask='" + first + "']");
  box.focus(); box.value = "x".repeat(3600); box.dispatchEvent(new Event("input", { bubbles: true })); await tick();
  out.cap = { max: box.maxLength, count: box.parentNode.querySelector(".count").textContent };
  box.blur(); await tick(400);
  // An ask no longer on the copy: its replies show under Your recent replies.
  window.fixture.replies.push({ id: "rOLDOLDOLDOLD", data: { item: "agone", choice: "A", text: "earlier", status: "received", receivedAt: "2026-12-08T10:00:00Z", at: "2026-12-08T09:00:00Z" } });
  feed("replies"); await tick(400);
  out.recent = seen().recent;
  // Late: the next read is more than 3 minutes past.
  window.fixture.copy = window.fixture.copy.map(d => d.id === "poll" ? { id: "poll", data: Object.assign({}, d.data, { nextPollAt: new Date(Date.now() - 4 * 60000).toISOString() }) } : d);
  feed("copy"); await tick();
  out.late = seen();
  window.fixture.copy = [{ id: "board", data: { off: true } }]; feed("copy"); await tick();
  out.off = seen();
  window.fixture = { copy: [], cards: [], replies: [] }; feed("copy"); feed("cards"); feed("replies"); await tick();
  out.missing = seen();
  parent.postMessage(JSON.stringify(out), "*");
})();
</script>"""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="board-mirror-")) / "data"
        self.addCleanup(shutil.rmtree, self.data.parent, ignore_errors=True)
        write_docs(self.data, sample_board() + [
            ("streams", "two", {"no": 36, "title": "Card with two asks", "state": "running", "news": "Two asks wait",
                                "blocks": [{"t": "note", "label": "Draft", "v": "<script>window.ran = 1</script> & a very long line " + "x" * 300}]}),
            ("streams", "nono", {"title": "Card without a number", "state": "idle"}),
            ("items", "q1", {"stream": "two", "status": "open", "askedBy": "claude", "title": "First of two", "order": 1, "options": ["Yes", "No"]}),
            ("items", "q2", {"stream": "two", "status": "answered", "askedBy": "claude", "title": "Second of two", "order": 2, "options": ["Now", "Later"], "choice": "Now"}),
            ("items", "q3", {"stream": "nono", "status": "open", "askedBy": "claude", "title": "Ask on a card without a number", "options": ["Fine"]})])
        # Each card in the tab of its own state, as an older copy has them, so that these tests find cards with an ask
        # in three tabs. Where a card with an ask stands now is in test_your_move.py.
        own_tabs = mock.patch.object(mirror, "place_of", lambda card, items: mirror.group_of(card))
        own_tabs.start()
        self.addCleanup(own_tabs.stop)

    def run_page(self, width):
        """Runs the page in a frame `width` pixels wide (headless Chrome's window is at least 500), with the database's
        documents planned from the fixture board, and returns what the probe saw."""
        poll = {"data": {"polledAt": "2026-12-09T10:00:00Z", "nextPollAt": "2099-01-01T10:01:00Z", "every": "10 min", "until": "2099-01-01T10:30:00.000Z",
                         "note": ""}, "always": True}
        ops, _, _ = mirror.plan(self.data, {}, NOW, poll=poll)
        fixture = {"copy": [{"id": op["path"].split("/")[1], "data": op["data"]} for op in ops if op["path"].startswith("copy/")],
                   "cards": [{"id": op["path"].split("/")[1], "data": op["data"]} for op in ops if op["path"].startswith("cards/")], "replies": [],
                   "refs": [board_phone.ref("open1"), board_phone.ref("q1")]}
        return self.run_framed(self.STAND_IN, self.PROBE.replace("FIXTURE", json.dumps(fixture).replace("<", "\\u003c")), width)

    def run_framed(self, stand_in, probe, width, height=800):
        page = PAGE.read_text()
        html = page.replace("<body>", "<body>" + stand_in, 1).replace("</body>", probe + "</body>", 1)
        folder = Path(tempfile.mkdtemp(prefix="board-chrome-"))
        try:
            (folder / "page.html").write_text(html)
            (folder / "probe.html").write_text('<!DOCTYPE html><html><body style="margin:0"><pre id="out"></pre><iframe src="page.html" style="width:' + str(width)
                                               + 'px;height:' + str(height) + 'px;border:0"></iframe><script>addEventListener("message", (event) => { document.getElementById("out").textContent = event.data; });</script></body></html>')
            dumped = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic",
                                     "--window-size=1280,1000", "--virtual-time-budget=40000", "--user-data-dir=" + str(folder / "profile"), "--dump-dom", (folder / "probe.html").as_uri()],
                                    capture_output=True, text=True, timeout=90, env=dict(os.environ, HOME=REAL_HOME)).stdout
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        found = re.search(r'<pre id="out">(.*?)</pre>', dumped, re.S)
        self.assertTrue(found, dumped[-500:])
        return json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_an_ask_that_takes_a_button_only_has_no_box_for_words(self):
        for item_id, kind in (("bob1", "decision"), ("bob2", "question")):
            write_docs(self.data, [("items", item_id, {"stream": "two", "status": "open", "askedBy": "claude", "kind": kind, "title": "Bob asks", "order": 3, "options": ["Allow once", "Reject"], "drive": {"session": "bob"}})])
        ops, _, _ = mirror.plan(self.data, {}, NOW)
        fixture = {name: [{"id": op["path"].split("/")[1], "data": op["data"]} for op in ops if op["path"].startswith(name + "/")] for name in ("copy", "cards")}
        refs = [board_phone.ref(item) for item in ("bob1", "bob2", "q1")]
        probe = """<script>(async () => { const tick = () => new Promise(done => setTimeout(done, 30));
  window.fixture = Object.assign(FIXTURE, { replies: [] }); await tick(); feed("copy"); feed("cards"); await tick();
  document.querySelector("#tabs [data-tab=all]").click(); await tick(); document.querySelectorAll(".cardhead").forEach((b, n) => document.querySelectorAll(".cardhead")[n].click()); await tick();
  parent.postMessage(JSON.stringify(REFS.map(ref => [!!document.querySelector("textarea[data-ask='" + ref + "']"), document.querySelectorAll("[data-choice][data-ask='" + ref + "']").length])), "*"); })();</script>"""
        shown = self.run_framed(self.STAND_IN, probe.replace("FIXTURE", json.dumps(fixture).replace("<", "\\u003c")).replace("REFS", json.dumps(refs)), 390)
        self.assertEqual(shown, [[False, 2], [True, 2], [True, 2]])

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
        # The shell names its version, which board.py compares with meta/mirror.shellVersion.
        self.assertIn("Shell version " + str(mirror.SHELL_VERSION) + ":", page)
        # The shell holds no card text and loads nothing: the session declares db, and every value goes in as text.
        for absent in ["src=", "<link", "viewport-fit", "<form", "innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "fetch(", "Sample board"]:
            self.assertNotIn(absent, page)

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_page_shows_the_board_and_writes_each_reply_once(self):
        result = self.run_page(760)
        first = result["first"]
        self.assertEqual(first["title"], "Sample board")
        self.assertRegex(first["asof"], r"^Copied .+\d.*\. Read by the session .+\.$")
        self.assertRegex(first["poll"], r"^Reads every 10 min until \d+:30\s?[AP]M\.$")
        # Tabs with counts, opened on Needs you.
        self.assertEqual(first["tabs"], ["Needs you 1", "Running 1", "Blocked 0", "Idle 1", "Parked 1", "All 4"])
        self.assertEqual(first["pressed"], ["Needs you 1"])
        self.assertEqual(len(first["heads"]), 1)
        all_cards = result["all"]
        self.assertEqual(all_cards["groups"], ["Needs you", "Running", "Idle", "Parked"])
        self.assertEqual([h.split("your move")[0].split("running")[0].split("idle")[0].split("parked")[0] for h in all_cards["heads"]],
                         ["W35Card that asks", "W36Card with two asks", "Card without a number", "W7Parked card"])
        # Every card is folded when the page opens; a tap toggles.
        self.assertEqual((result["first"]["open"], all_cards["open"], result["opened"]["open"]), (["false"], ["false"] * 4, ["true", "false", "false", "false"]))
        self.assertEqual(result["unfolded"][1], "true")
        self.assertEqual(result["folded"][1], "false")
        # A folded card shows its news, or what a parked card waits on, on one line.
        self.assertEqual(all_cards["lines"], ["News of the asking card", "Two asks wait", "Waiting on the nightly run. Due 2026-12-10 08:00 UTC."])
        # A tap selects; Reply writes once, and is disabled while it saves.
        self.assertEqual(result["pressed"], ["B"])
        self.assertEqual((result["saving"]["writes"], result["saving"]["disabled"]), (1, True))
        self.assertIn("Saving", result["saving"]["row"])
        self.assertEqual(result["saving"]["bar"], "1 reply waiting")
        self.assertEqual(result["listed"], ["B Option two" + "Saving"])
        # A refusal shows and keeps the id; unavailable is tried again at once, with the same id.
        self.assertIn("Could not save: too big. Your reply is still here.", result["refused"])
        self.assertEqual(len(set(result["retry"])), 1)
        self.assertEqual(len(result["retry"]), 3)
        self.assertEqual(result["afterRetry"], {"disabled": True, "pressed": 0})
        self.assertEqual(result["sentView"], {"groups": ["Sent", "Running", "Idle", "Parked"], "tabs": ["Needs you 0", "Sent 1", "Running 1", "Blocked 0", "Idle 1", "Parked 1", "All 4"],
                                              "sent": ["Sent, with Claude"], "sound": False})
        # The next draft after a saved one gets a new id.
        ids = result["ids"]
        self.assertRegex(ids[0], r"^replies/r[A-HJ-NP-Z2-9]{12}$")
        self.assertNotEqual(ids[-1], ids[0])
        self.assertEqual(len(ids), 5)
        doc = result["doc"]
        self.assertEqual({k: doc[k] for k in ("item", "card", "choice", "text", "status")},
                         {"item": board_phone.ref("open1"), "card": mirror.doc_id({"id": "ask"}), "choice": "B", "text": "", "status": "waiting"})
        self.assertEqual(sorted(doc), ["ans", "at", "card", "choice", "item", "rev", "status", "text"])
        # Send now: the head line, then one line per reply still waiting, in board_phone's format.
        lines = result["block"].splitlines()
        self.assertEqual(lines[0], "river-board replies from the phone (Board copy: Sample board)")
        parsed, unread = board_phone.parse_block(result["block"])
        self.assertEqual(unread, [])
        self.assertEqual(sorted((p["id"], p["data"]["choice"]) for p in parsed), sorted([(ids[0][8:], "B"), (ids[-1][8:], "A")]))
        self.assertTrue(any(" W35 B " in line for line in lines), lines)
        self.assertIn("Paste this into your Claude Code session in ", result["hint"])
        self.assertIn("A new chat on claude.ai cannot reach the board.", result["hint"])
        self.assertRegex(result["hint"], r"reads this page by itself, every 10 min until \d+:30\s?[AP]M\.$")
        self.assertEqual(result["copied"], [result["block"]])
        self.assertIn("Not sent yet, it will send when you are online.", result["slow"])
        self.assertTrue(any(line.startswith("B Option twoReceived ") for line in result["received"]), result["received"])
        self.assertEqual(result["cap"], {"max": 4000, "count": "400 characters left"})
        self.assertEqual(result["recent"][0].split("Received")[0], "A: earlier")
        self.assertTrue(result["late"]["late"])
        self.assertIn("The session has not read the page since ", result["late"]["poll"])
        # Card text is text: the script in a note shows as written and never runs.
        self.assertTrue(any(p.startswith("<script>window.ran = 1</script> & a very long line") for p in result["late"]["pre"]), result["late"]["pre"])
        self.assertEqual((all_cards["scripts"], result["late"]["scripts"]), (0, 0))
        self.assertEqual(first["shown"], ["tabs", "poll"])
        for state, said in [("off", "This copy is switched off."), ("missing", "This copy has not been written yet.")]:
            # Hidden for real: the tabs' own display rule does not override the hidden attribute.
            self.assertEqual(result[state]["shown"], [], state)
            self.assertEqual((result[state]["title"], result[state]["asof"], result[state]["heads"], result[state]["choices"], result[state]["bar"]),
                             ("Board copy", said, [], 0, ""), state)

    def fixture(self, replies):
        ops, _, _ = mirror.plan(self.data, {}, NOW, poll={"data": {"polledAt": "2026-12-09T10:00:00Z", "nextPollAt": "2099-01-01T10:01:00Z", "every": "10 min",
                                                                   "until": "2099-01-01T10:30:00.000Z", "note": ""}, "always": True})
        return json.dumps({"copy": [{"id": op["path"].split("/")[1], "data": op["data"]} for op in ops if op["path"].startswith("copy/")],
                           "cards": [{"id": op["path"].split("/")[1], "data": op["data"]} for op in ops if op["path"].startswith("cards/")],
                           "replies": replies}).replace("<", "\\u003c")

    # Taps go where a finger lands: elementFromPoint skips what a modal makes inert, as a touch does.
    TAPS = """
  const tick = (ms) => new Promise(done => setTimeout(done, ms || 30));
  const tap = async (el) => { const b = el.getBoundingClientRect(); const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    if (hit) hit.click(); await tick(); return !!hit && el.contains(hit); };
  const rect = (el) => { const b = el.getBoundingClientRect(); return [Math.round(b.top), Math.round(b.bottom)]; };
  const texts = (selector) => [...document.querySelectorAll(selector)].map(node => node.textContent);
  const bar = () => document.getElementById("bar").hidden ? "" : document.getElementById("barText").textContent;"""

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_send_now_is_a_panel_by_the_bar_that_blocks_nothing_and_copy_takes_its_replies_off_the_bar(self):
        # The frame is far taller than a phone's screen, as a host frame can be: a centred modal landed off screen there.
        waiting = {"id": "rAAAAAAAAAAAA", "data": {"item": board_phone.ref("open1"), "card": mirror.doc_id({"id": "ask"}), "rev": "", "ans": "", "choice": "A",
                                                    "text": "first", "at": "2026-12-09T10:01:00Z", "status": "waiting"}}
        probe = """<script>
(async () => {""" + self.TAPS + """
  window.fixture = FIXTURE; await tick(); feed("copy"); feed("cards"); feed("replies"); await tick();
  const out = { height: innerHeight, bar: rect(document.getElementById("bar")), barText: bar() };
  document.getElementById("sendNow").click(); await tick();
  const panel = document.getElementById("sendPanel");
  out.panel = rect(panel); out.modals = document.querySelectorAll("dialog").length;
  out.cardTap = await tap(document.querySelector(".cardhead")); out.unfolded = document.querySelector(".cardhead").getAttribute("aria-expanded");
  out.tabTap = await tap(document.querySelector("#tabs [data-tab=running]")); out.tab = texts("#tabs button[aria-pressed=true]");
  out.copyTap = await tap(document.getElementById("copyBlock")); await tick();
  out.copied = window.copied; out.note = document.getElementById("copyNote").textContent; out.barAfterCopy = bar();
  out.closeTap = await tap(document.getElementById("closeSend")); out.panelHidden = panel.hidden;
  out.tabAfterClose = await tap(document.querySelector("#tabs [data-tab=you]")); out.tabAfter = texts("#tabs button[aria-pressed=true]");
  out.row = texts(".replies .status"); out.writes = window.writes.length; out.stored = JSON.parse(localStorage.getItem("board-copy-copied"));
  // The session receives it: it leaves the copied set.
  window.fixture.replies = [{ id: "rAAAAAAAAAAAA", data: Object.assign({}, window.fixture.replies[0].data, { status: "received", receivedAt: "2026-12-09T10:04:00Z" }) }];
  feed("replies"); await tick();
  out.storedAfterReceived = JSON.parse(localStorage.getItem("board-copy-copied")); out.rowAfterReceived = texts(".replies .status");
  parent.postMessage(JSON.stringify(out), "*");
})();
</script>"""
        result = self.run_framed(self.STAND_IN, probe.replace("FIXTURE", self.fixture([waiting])), 390, 3000)
        height = result["height"]
        self.assertEqual((height, result["barText"]), (3000, "1 reply waiting"))
        # The panel sits at the foot of the frame, over the bar, within one phone screen (844 px) of it: on screen
        # whenever the bar is.
        self.assertEqual(result["panel"][1], height)
        self.assertGreaterEqual(result["panel"][0], height - 844)
        self.assertEqual(result["modals"], 0)
        # While it is open, a card and a tab take taps; after Close too.
        self.assertEqual((result["cardTap"], result["unfolded"]), (True, "true"))
        self.assertEqual((result["tabTap"], result["tab"]), (True, ["Running 1"]))
        self.assertTrue(result["copyTap"])
        self.assertEqual((result["closeTap"], result["panelHidden"]), (True, True))
        self.assertEqual((result["tabAfterClose"], result["tabAfter"]), (True, ["Needs you 1"]))
        # Copied: the reply leaves the bar and says so, with no write: it stays waiting in the database.
        self.assertEqual(len(result["copied"]), 1)
        self.assertEqual(result["note"], "Copied.")
        self.assertEqual(result["barAfterCopy"], "")
        self.assertEqual(result["row"], ["Copied, waiting for the session."])
        self.assertEqual((result["writes"], result["stored"]), (0, ["rAAAAAAAAAAAA"]))
        self.assertEqual(result["storedAfterReceived"], [])
        self.assertTrue(result["rowAfterReceived"][0].startswith("Received "), result["rowAfterReceived"])

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_every_card_is_folded_at_first_and_an_opened_one_stays_open(self):
        waiting = {"id": "rAAAAAAAAAAAA", "data": {"item": board_phone.ref("open1"), "card": mirror.doc_id({"id": "ask"}), "rev": "", "ans": "", "choice": "A",
                                                    "text": "first", "at": "2026-12-09T10:01:00Z", "status": "waiting"}}
        probe = """<script>
(async () => {""" + self.TAPS + """
  window.fixture = FIXTURE; await tick(); feed("copy"); feed("cards"); feed("replies"); await tick();
  const click = async (el) => { el.click(); await tick(); }, open = () => [...document.querySelectorAll(".cardhead")].map(b => b.dataset.fold + " " + b.getAttribute("aria-expanded")).sort();
  await click(document.querySelector("#tabs [data-tab=all]"));
  const id = document.querySelector(".cardhead").dataset.fold, out = { id, folded: open(), badges: texts(".badges") };
  await click(document.querySelector("[data-fold='" + id + "']")); out.tapped = open();
  // Its state changes, its reply is received and its asks go.
  const card = window.fixture.cards.find(c => c.id === id);
  window.fixture.replies = []; feed("replies"); await tick(); out.received = open();
  window.fixture.cards = window.fixture.cards.map(c => c === card ? { id, data: Object.assign({}, card.data, { group: "running", state: "running", asks: [] }) } : c); feed("cards"); await tick(); out.moved = open();
  parent.postMessage(JSON.stringify(out), "*");
})();
</script>"""
        result = self.run_framed(self.STAND_IN, probe.replace("FIXTURE", self.fixture([waiting])), 390, 3000)
        self.assertGreater(len(result["folded"]), 1)
        self.assertEqual([line for line in result["folded"] if not line.endswith(" false")], [])
        self.assertIn("1 ask · 1 reply waiting", result["badges"])
        for moment in ("tapped", "received", "moved"):
            self.assertEqual([line for line in result[moment] if line.endswith(" true")], [result["id"] + " true"], moment)

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_a_note_to_any_card_is_written_once_and_shows_waiting(self):
        probe = """<script>
(async () => {""" + self.TAPS + """
  // Plain clicks: the cards run below the frame's fold, where no finger lands.
  const click = async (el) => { el.click(); await tick(); };
  window.fixture = FIXTURE; await tick(); feed("copy"); feed("cards"); feed("replies"); await tick();
  await click(document.querySelector("#tabs [data-tab=all]"));
  const out = { buttons: texts("[data-note-open]"), boxes: document.querySelectorAll("textarea[data-note]").length };
  // The running card: unfold it, open its note box, type, Send.
  await click(document.querySelectorAll(".cardhead")[1]);
  const cardId = document.querySelectorAll(".cardhead")[1].dataset.fold;
  out.buttonsOpen = texts("[data-note-open]");
  await click(document.querySelector("[data-note-open='" + cardId + "']"));
  const box = document.querySelector("textarea[data-note='" + cardId + "']");
  const send = () => document.querySelector("[data-send-note='" + cardId + "']");
  out.emptyDisabled = send().disabled;
  box.focus(); box.value = "check the logs"; box.dispatchEvent(new Event("input", { bubbles: true })); await tick();
  out.typedDisabled = send().disabled;
  // Send by script with the box still focused, as an iPhone tap can leave it; a second tap finds it disabled.
  send().click(); send().click(); await tick(400);
  out.saving = { writes: window.writes.length, bar: bar() };
  out.path = window.writes[0].path; out.doc = window.writes[0].data;
  window.writes[0].resolve(); await tick();
  window.fixture.replies = [{ id: out.path.split("/")[1], data: Object.assign({}, out.doc) }]; feed("replies"); await tick(400);
  out.boxAfter = document.querySelectorAll("textarea[data-note]").length;
  out.rows = texts(".cardnote .replies li"); out.bar = bar(); out.recent = texts("#recent li");
  document.getElementById("sendNow").click(); await tick();
  out.block = document.getElementById("sendBlock").textContent; out.cardId = cardId;
  parent.postMessage(JSON.stringify(out), "*");
})();
</script>"""
        result = self.run_framed(self.STAND_IN, probe.replace("FIXTURE", self.fixture([])), 760)
        # An unfolded card has the button, its box folded until tapped; a folded card shows only its head.
        self.assertEqual((result["buttons"], result["boxes"]), ([], 0))
        self.assertEqual(result["buttonsOpen"], ["Note to Claude"])
        self.assertEqual((result["emptyDisabled"], result["typedDisabled"]), (True, False))
        # One write for a double tap, counted on the bar while it saves.
        self.assertEqual(result["saving"], {"writes": 1, "bar": "1 reply waiting"})
        self.assertRegex(result["path"], r"^replies/r[A-HJ-NP-Z2-9]{12}$")
        doc = result["doc"]
        self.assertEqual(result["cardId"], mirror.doc_id({"id": "two"}))
        self.assertEqual({k: v for k, v in doc.items() if k != "at"},
                         {"kind": "note", "card": mirror.doc_id({"id": "two"}), "item": "", "rev": "", "ans": "", "choice": "", "text": "check the logs", "status": "waiting"})
        # Saved: the box folds and the note shows on its card, not under recent replies.
        self.assertEqual(result["boxAfter"], 0)
        self.assertEqual(result["rows"], ["check the logsWaiting for the session."])
        self.assertEqual((result["bar"], result["recent"]), ("1 reply waiting", []))
        # Its Send now line reads back as the same note.
        parsed, unread = board_phone.parse_block(result["block"])
        self.assertEqual(unread, [])
        self.assertEqual([(p["id"], p["data"]["kind"], p["data"]["card"], p["data"]["text"]) for p in parsed],
                         [(result["path"][8:], "note", mirror.doc_id({"id": "two"})[:9], "check the logs")])
        self.assertIn(" W36 - ", result["block"])

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_a_tap_after_typing_acts_and_redraws_while_the_box_keeps_the_focus(self):
        probe = """<script>
(async () => {""" + self.TAPS + """
  window.fixture = FIXTURE; await tick(); feed("copy"); feed("cards"); feed("replies"); await tick();
  document.querySelector(".cardhead").click(); await tick();
  const ref = REF, box = document.querySelector("textarea[data-ask='" + ref + "']");
  box.focus(); box.value = "go ahead"; box.dispatchEvent(new Event("input", { bubbles: true })); await tick();
  // A snapshot while typing leaves the box under the finger as it is.
  feed("cards"); await tick();
  const out = { sameBox: document.querySelector("textarea[data-ask='" + ref + "']") === box && document.activeElement === box };
  // Reply and a tab by script, the box never blurred by the probe.
  document.querySelector("[data-send='" + ref + "']").click(); await tick();
  // Drawn again: its one ask has a reply, so the card moved from Needs you to Sent.
  out.writes = window.writes.length; out.tabs = texts("#tabs button").slice(0, 2); out.boxGone = !document.body.contains(box);
  out.focus = document.activeElement.tagName;
  // It emptied Needs you, so the page follows the card to Sent. The person's own choice of an empty tab stays.
  out.follows = texts("#tabs button[aria-pressed=true]"); out.cards = document.querySelectorAll("#cards [data-fold], #cards .card").length > 0;
  document.querySelector("#tabs [data-tab=you]").click(); feed("cards"); await tick();
  out.stays = texts("#tabs button[aria-pressed=true]");
  document.querySelector("#tabs [data-tab=sent]").click(); await tick();
  // A refused reply is back under Needs you, and so is the page, with what went wrong.
  window.writes[0].reject({ code: "invalid_argument", message: "too big" }); await tick();
  out.refused = [texts("#tabs button[aria-pressed=true]"), document.getElementById("cards").textContent.includes("Could not save: too big.")];
  document.querySelector("#tabs [data-tab=running]").click(); await tick();
  out.tab = texts("#tabs button[aria-pressed=true]");
  parent.postMessage(JSON.stringify(out), "*");
})();
</script>"""
        result = self.run_framed(self.STAND_IN, probe.replace("FIXTURE", self.fixture([])).replace("REF", json.dumps(board_phone.ref("open1"))), 760)
        self.assertEqual(result, {"sameBox": True, "writes": 1, "tabs": ["Needs you 0", "Sent 1"], "boxGone": True, "focus": "BODY", "tab": ["Running 1"],
                                  "follows": ["Sent 1"], "cards": True, "stays": ["Needs you 0"], "refused": [["Needs you 1"], True]})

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
    def test_page_has_no_sideways_scroll_at_390_px(self):
        result = self.run_page(390)
        self.assertEqual(result["first"]["width"], 390)
        self.assertFalse(result["first"]["wide"])
        self.assertFalse(result["all"]["wide"])


@unittest.skipUnless(NODE, "needs node to run the page's code")
class ReadTimesTest(unittest.TestCase):
    """The page's readTimes and cadenceText under node, on a fixed clock, one case per wording."""

    def test_each_wording(self):
        page = PAGE.read_text()
        script = ("const LATE_MS = 3 * 60 * 1000;\n" + page_function("timeText", page) + "\n" + page_function("readTimes", page) + "\n"
                  + page_function("cadenceText", page) + """
const nowMs = Date.parse("2026-12-20T20:38:30Z"), at = (seconds) => new Date(nowMs + seconds * 1000).toISOString();
const reads = [-20, -59, -60, -59 * 60, -61 * 60].map(s => readTimes(at(s), null, nowMs).read);
const nexts = [240, 10, -30, -180, -181].map(s => readTimes(null, at(s), nowMs));
const cadences = [["1 min", "2026-12-20T20:30:00.000Z"], ["10 min", "2026-12-20T21:22:00.000Z"], ["1 h", "2026-12-21T04:22:00.000Z"], [null, null]]
  .map(([every, until]) => cadenceText(every, until));
console.log(JSON.stringify({ reads, nexts, cadences, missing: readTimes(undefined, undefined, nowMs) }));
""")
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30, env=dict(os.environ, LC_ALL="en_US.UTF-8", TZ="UTC"))
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["reads"], ["just now", "just now", "1 min ago", "59 min ago", "7:37 PM"])
        self.assertEqual([n["late"] for n in result["nexts"]], [False, False, False, False, True])
        self.assertEqual(result["cadences"], ["every 1 min until 8:30 PM", "every 10 min until 9:22 PM", "hourly until 4:22 AM", ""])
        self.assertEqual(result["missing"], {"read": "", "late": False})


@unittest.skipUnless(NODE, "needs node to run the page's code")
class WaitingRepliesTest(unittest.TestCase):
    """The page's count of waiting replies under node: a draft whose reply the session marked is not waiting, nor a
    reply copied from Send now; and a note's Send now line."""

    def test_a_draft_saving_whose_reply_is_received_is_not_waiting(self):
        page = PAGE.read_text()
        script = ("const byTime = (a, b) => String(a.at || \"\").localeCompare(String(b.at || \"\")) || a.id.localeCompare(b.id);\n"
                  + page_function("waitingReplies", page) + "\n" + page_function("forgetMarkedDrafts", page) + """
const doc = (at) => ({ item: "a1", choice: "A", text: "", at, status: "waiting" });
let replies = { rDONE: Object.assign(doc("2026-12-20T20:15:00Z"), { status: "received" }), rWAIT: doc("2026-12-20T20:16:00Z") };
let drafts = { a1: { id: "rDONE", saving: true, doc: doc("2026-12-20T20:15:00Z") }, a2: { id: "rWAIT", saving: true, doc: doc("2026-12-20T20:16:00Z") },
               a3: { id: "rNEW", saving: true, doc: doc("2026-12-20T20:17:00Z") } };
const before = waitingReplies().map(r => r.id);
forgetMarkedDrafts();
const kept = Object.keys(drafts);
replies = { rDONE: replies.rDONE }; drafts = { a1: { id: "rDONE", saving: true, doc: doc("2026-12-20T20:15:00Z") } };
const received = waitingReplies().length;
console.log(JSON.stringify({ before, kept, received }));
""")
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        # The received reply is not counted; the waiting one once; the draft the page does not hold yet still counts.
        self.assertEqual(result["before"], ["rWAIT", "rNEW"])
        # Only the draft of the received reply is dropped.
        self.assertEqual(result["kept"], ["a2", "a3"])
        self.assertEqual(result["received"], 0)

    def run_page_code(self, names, script, prelude=""):
        page = PAGE.read_text()
        done = subprocess.run([NODE, "-e", prelude + "\n".join(page_function(name, page) for name in names) + "\n" + script],
                              capture_output=True, text=True, timeout=30, env=dict(os.environ, LC_ALL="en_US.UTF-8", TZ="UTC"))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_copied_replies_leave_the_bar_only_while_a_read_is_scheduled(self):
        prelude = "const byTime = (a, b) => String(a.at || \"\").localeCompare(String(b.at || \"\")) || a.id.localeCompare(b.id);\n"
        result = self.run_page_code(["waitingReplies", "offBar", "statusText", "timeText"], """
const doc = (at, status) => ({ item: "a1", choice: "A", text: "", at, status: status || "waiting" });
const replies = { rCOPIED: doc("2026-12-20T20:15:00Z"), rKEPT: doc("2026-12-20T20:16:00Z") };
const drafts = { a2: { id: "rSAVING", saving: true, doc: doc("2026-12-20T20:17:00Z") } };
const copied = new Set(["rCOPIED", "rSAVING"]);
let poll = { nextPollAt: "2026-12-20T20:30:00.000Z" };
const scheduled = { bar: waitingReplies(offBar(copied, poll)).map(r => r.id), row: statusText(Object.assign({ id: "rCOPIED" }, replies.rCOPIED)) };
poll = { nextPollAt: null, note: "No ask is open." };
const none = { bar: waitingReplies(offBar(copied, poll)).map(r => r.id), row: statusText(Object.assign({ id: "rCOPIED" }, replies.rCOPIED)) };
poll = null;
const noPoll = waitingReplies(offBar(copied, poll)).map(r => r.id);
console.log(JSON.stringify({ scheduled, none, noPoll, notCopied: statusText(Object.assign({ id: "rKEPT" }, replies.rKEPT)) }));
""", prelude)
        # A read scheduled: copied ones leave the bar, a saving draft too; the one not copied stays.
        self.assertEqual(result["scheduled"], {"bar": ["rKEPT"], "row": "Copied, waiting for the session."})
        # None scheduled: they stay on the bar and the row says to paste them.
        self.assertEqual(result["none"], {"bar": ["rCOPIED", "rKEPT", "rSAVING"], "row": "Copied. Paste it into the session: no read is scheduled now."})
        self.assertEqual(result["noPoll"], ["rCOPIED", "rKEPT", "rSAVING"])
        self.assertEqual(result["notCopied"], "Waiting for the session.")

    def test_the_copied_set_keeps_only_replies_still_waiting(self):
        result = self.run_page_code(["keepCopied"], """
const replies = { rWAIT: { status: "waiting" }, rDONE: { status: "received" } };
const drafts = { a1: { id: "rSAVING", saving: true }, a2: { id: "rREFUSED", saving: false } };
console.log(JSON.stringify([...keepCopied(new Set(["rWAIT", "rDONE", "rSAVING", "rREFUSED", "rGONE"]), replies, drafts)]));
""")
        # Received, gone from the page, or a draft no longer saving: dropped. Waiting, or still saving: kept.
        self.assertEqual(result, ["rWAIT", "rSAVING"])

    def test_a_card_shows_its_notes_waiting_copied_or_received_in_the_last_day(self):
        result = self.run_page_code(["shownNotes"], """
const nowMs = Date.parse("2026-12-21T12:00:00Z");
const list = [{ id: "rWAIT", status: "waiting" }, { id: "rFRESH", status: "received", receivedAt: "2026-12-20T12:30:00Z" },
              { id: "rOLD", status: "received", receivedAt: "2026-12-20T11:30:00Z" }, { id: "rCOPIEDOLD", status: "received", receivedAt: "2026-12-01T00:00:00Z" }];
console.log(JSON.stringify(shownNotes(list, new Set(["rCOPIEDOLD"]), nowMs).map(r => r.id)));
""")
        self.assertEqual(result, ["rWAIT", "rFRESH", "rCOPIEDOLD"])

    def test_a_note_line_reads_back_as_the_note(self):
        page = PAGE.read_text()
        script = (page_function("blockLine", page) + """
const cards = { cAAAAAAAAAAAAAAAAAAAA: { label: "W12" } };
const lines = [blockLine({ id: "rQ4W8E2R6T9Y1", kind: "note", card: "c0123456789abcdef0123", text: 'see "it"\\nnow' }),
               blockLine({ id: "rQ4W8E2R6T9Y2", kind: "note", card: "cAAAAAAAAAAAAAAAAAAAA", text: "x" })];
console.log(JSON.stringify(lines));
""")
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = json.loads(done.stdout)
        self.assertEqual(lines[0], 'r=Q4W8E2R6T9Y1 card=01234567  - "see \\"it\\"\\nnow"')
        note = {"id": "rQ4W8E2R6T9Y1", "data": {"kind": "note", "card": "c0123456789abcdef0123", "text": 'see "it"\nnow'}}
        self.assertEqual(lines[0], board_phone.block_line(note, "", 0))
        parsed, unread = board_phone.parse_block("\n".join(lines[:1]))
        self.assertEqual((unread, parsed[0]["data"]["card"], parsed[0]["data"]["text"]), ([], "c01234567", 'see "it"\nnow'))
        self.assertEqual(lines[1], 'r=Q4W8E2R6T9Y2 card=AAAAAAAA W12 - "x"')



@unittest.skipUnless(NODE, "needs node to run the page's code")
class SentAndSoundTest(unittest.TestCase):
    """The page's Sent group (sentCards) and its choice of sound (soundFor) under node, on fixed inputs."""

    def run_page_code(self, names, script):
        page = PAGE.read_text()
        done = subprocess.run([NODE, "-e", "\n".join(page_function(name, page) for name in names) + "\n" + script], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_card_is_sent_when_each_open_ask_has_a_reply_to_its_current_ans(self):
        result = self.run_page_code(["asksOf", "sentCards"], """
const ask = (ref, ans, status) => ({ ref, ans, status: status || "open" });
const card = (id, ...asks) => ({ id, card: { state: "you", asks } });
const reply = (item, ans, status) => ({ item, ans, status });
const sent = (list, replies, drafts) => [...sentCards(list, replies, drafts || {})];
console.log(JSON.stringify({
  waitingMatch: sent([card("c1", ask("a1", "x1"))], { r1: reply("a1", "x1", "waiting") }),
  oldAns: sent([card("c1", ask("a1", "x2"))], { r1: reply("a1", "x1", "waiting") }),
  twoAsksOneReply: sent([card("c1", ask("a1", "x1"), ask("a2", "y1"))], { r1: reply("a1", "x1", "waiting") }),
  receivedMatch: sent([card("c1", ask("a1", "x1"))], { r1: reply("a1", "x1", "received") }),
  draftSaving: sent([card("c1", ask("a1", "x1"))], {}, { a1: { saving: true, doc: reply("a1", "x1", "waiting") } }),
  draftNotSaving: sent([card("c1", ask("a1", "x1"))], {}, { a1: { saving: false, doc: reply("a1", "x1", "waiting") } }),
  answeredAskNeedsNone: sent([card("c1", ask("a1", "x1"), ask("a2", "y1", "answered"))], { r1: reply("a1", "x1", "received") }),
  noAsk: sent([card("c1")], {}),
}));
""")
        self.assertEqual(result, {"waitingMatch": ["c1"], "oldAns": [], "twoAsksOneReply": [], "receivedMatch": ["c1"], "draftSaving": ["c1"],
                                  "draftNotSaving": [], "answeredAskNeedsNone": ["c1"], "noAsk": []})

    def test_one_sound_per_snapshot_and_none_on_the_first(self):
        result = self.run_page_code(["soundFor"], """
const known = (teamNotes, refs, waiting) => ({ teamNotes, refs: refs && new Set(refs), waiting: waiting && new Set(waiting) });
const now = (teamNotes, refs, received) => ({ teamNotes, refs, received });
console.log(JSON.stringify({
  firstLoad: soundFor(known(null, null, null), now(2, ["a1"], ["r1"])),
  nothingNew: soundFor(known(1, ["a1"], ["r1"]), now(1, ["a1"], [])),
  ask: soundFor(known(1, ["a1"], []), now(1, ["a1", "a2"], [])),
  askSeenEarlierInThisLoad: soundFor(known(1, ["a1", "a2"], []), now(1, ["a2"], [])),
  picked: soundFor(known(1, ["a1"], ["r1", "r2"]), now(1, ["a1"], ["r1", "r2"])),
  receivedNeverWaiting: soundFor(known(1, ["a1"], []), now(1, ["a1"], ["r1"])),
  team: soundFor(known(1, ["a1"], []), now(2, ["a1"], [])),
  teamFell: soundFor(known(2, ["a1"], []), now(1, ["a1"], [])),
  teamFirst: soundFor(known(0, ["a1"], ["r1"]), now(1, ["a1", "a2"], ["r1"])),
  askBeforePicked: soundFor(known(0, ["a1"], ["r1"]), now(0, ["a1", "a2"], ["r1"])),
}));
""")
        self.assertEqual(result, {"firstLoad": "", "nothingNew": "", "ask": "ask", "askSeenEarlierInThisLoad": "", "picked": "picked",
                                  "receivedNeverWaiting": "", "team": "team", "teamFell": "", "teamFirst": "team", "askBeforePicked": "ask"})

if __name__ == "__main__":
    unittest.main()
