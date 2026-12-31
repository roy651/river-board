"""Tests of the hub's events that a board applies late (board_late.py, 0.60.1): those of a kind that its version did not know, which a newer version asks the hub
for again, and those that failed, with Try again and Dismiss beside the notice. What is newer on the board stays.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_late_events_0601.py
"""

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_team
from test_board import SKILL
from test_notes_clear_0550 import PLUGIN, NotesCase
from test_one_box_0560 import BoxCase
from test_team import of_the_page
from test_windows_files_0491 import BOB, STATE, TEAM, Enough, LinkCase
import board_late
import board_notes
import board_team

LATER = "0.62.0"  # the version of the board in these tests
NOTICE = "1 hub event could not be applied; kept in .claude/board/team_quarantine.jsonl. Last: "


def seen_seqs(link):
    return link.read_state().get("skippedSeqs") or []


class LateCase(LinkCase):
    def setUp(self):
        super().setUp()
        self.link.late.version = LATER

    def starts(self, version=LATER):
        """The board's server starts, in this version."""
        self.link.late = board_late.Late(self.link)
        self.link.late.version = version
        self.link.late.start()

    def state(self, **fields):
        self.write("team_state.json", dict(STATE, **fields))

    def sign(self, seq, note_id, status, at="2026-12-20T14:10:00Z", **more):
        return dict({"type": "status", "seq": seq, "noteId": note_id, "fyi": False, "member": BOB, "status": status, "at": at}, **more)

    def reply(self, seq, note_id, text, at="2026-12-20T14:10:00Z"):
        return {"type": "reply", "seq": seq, "noteId": note_id, "fyi": False, "from": BOB, "text": text, "at": at}

    def waits(self, note_id="n9", last="2026-12-20T14:00:00.000Z"):
        """A note of the person's to Bob, sent from w12, on which something came last at `last`."""
        wait = board_notes.new_wait("w12", note_id, [BOB], False, "Is it out?", "answer", last)
        self.store.write([{"op": "set", "collection": "items", "doc_id": "reply-" + note_id, "data": wait}])
        return lambda: self.store.get("items", "reply-" + note_id)["data"]

    def follows(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "follows", "data": {"title": "Bob's W3", "state": "blocked", "blocked": "Bob's W3", "team": {
            "track": {"member": "bob", "card": "c3", "filter": {"kind": "any"}, "label": "W3", "title": "Gate"}}}}])
        return lambda: self.store.get("streams", "follows")["data"]

    def tracked(self, seq, title):
        return {"type": "tracked", "seq": seq, "member": "bob", "card": "c3", "target": "follows", "why": "state", "head": {"label": "W3", "title": title, "state": "running"}, "at": "2026-12-20T14:10:00Z"}


class SkippedTest(LateCase):
    """The stream is a stand-in: the hub's events after the number the board asks from, then its ping."""

    def listen(self, events, ping=True):
        asked = []

        def connect(hub, timeout):
            def request(method, path, headers):
                asked.append(int(headers["Last-Event-ID"]))
            lines = [b": connected\n", b"\n"]

            def answer():
                for event in events:
                    if event["seq"] > asked[-1]:
                        lines.extend([b"id: %d\n" % event["seq"], b"data: " + json.dumps(event).encode() + b"\n", b"\n"])
                lines.extend([b": ping\n", b"\n"] if ping else [])
                return mock.Mock(status=200, fp=mock.Mock(readline=lambda: lines.pop(0) if lines else b""))
            return mock.Mock(request=request, getresponse=answer)
        with mock.patch.object(board_team, "connection_to", connect):
            self.link.listen(TEAM)
        return asked[-1]

    def test_an_event_of_an_unknown_kind_is_kept_by_its_number_and_the_version(self):
        for seq in (4, 5, 5):  # the last one again, after a count that could not be saved
            self.handle({"type": "sparkle", "seq": seq})
        state = self.read("team_state.json")
        self.assertEqual((state["skipped"], state["skippedSeqs"], state["skippedBy"], state["lastSeq"]), (2, [4, 5], LATER, 5))
        with mock.patch.object(board_late, "SEQS_MOST", 3):
            for seq in (6, 7):
                self.handle({"type": "sparkle", "seq": seq})
        self.assertEqual((self.read("team_state.json")["skipped"], seen_seqs(self.link)), (4, [5, 6, 7]))

    def test_a_newer_version_asks_for_them_again_and_applies_each_once_in_order(self):
        self.state(lastSeq=8, skipped=3, skippedSeqs=[4, 6, 7], skippedBy="0.60.1")
        events = [self.note(4, "n4"), self.note(5, "n5"), {"type": "sparkle", "seq": 6}, self.note(7, "n7"), self.note(8, "n8"), self.note(9, "n9")]
        self.starts()
        self.assertEqual(self.listen(events), 3)
        cards = {key: doc["data"]["order"] for key, doc in self.store.docs["streams"].items() if key.startswith("note-")}
        self.assertEqual(sorted(cards, key=cards.get), ["note-n4", "note-n7", "note-n9"])  # those handled before are passed over
        state = self.read("team_state.json")
        self.assertEqual((state["skipped"], state["skippedSeqs"], state["skippedBy"], state["lastSeq"]), (1, [6], LATER, 9))
        self.assertEqual(self.link.info()["skipped"], "1 event of a newer version skipped: update river-board")
        # The next connect goes on from the last one, and the next start of the same version asks for nothing.
        self.assertEqual(self.listen(events), 9)
        self.starts()
        self.assertEqual(self.listen(events), 9)
        self.assertEqual(self.read("team_state.json")["skippedSeqs"], [6])

    def test_what_the_hub_has_no_more_is_not_counted(self):
        for events in ([{"type": "resync", "seq": 6}, self.note(8, "n8")], [{"type": "resync", "seq": 8}], []):
            with self.subTest(events):
                self.state(lastSeq=8, skipped=2, skippedSeqs=[4, 5], skippedBy="0.60.1")
                self.starts()
                self.listen(events)
                state = self.read("team_state.json")
                self.assertEqual((state["skipped"], state["skippedSeqs"], state["lastSeq"], self.link.info()["skipped"]), (0, [], 8, ""))
                self.assertIsNone(self.store.get("streams", "note-n8"))

    def test_a_stream_that_breaks_goes_on_where_it_was(self):
        self.state(lastSeq=8, skipped=2, skippedSeqs=[4, 7], skippedBy="0.60.1")
        self.starts()
        events = [self.note(seq, "n" + str(seq)) for seq in range(4, 9)]
        self.assertEqual(self.listen(events[:3], ping=False), 3)
        self.assertEqual((self.read("team_state.json")["skipped"], seen_seqs(self.link)), (1, [7]))
        self.assertEqual(self.listen(events), 6)
        self.assertEqual((self.read("team_state.json")["skipped"], sorted(key for key in self.store.docs["streams"] if key.startswith("note-"))), (0, ["note-n4", "note-n7"]))

    def test_a_count_without_numbers_goes_at_the_first_start(self):
        self.state(skipped=16)
        self.starts()
        self.assertEqual((self.link.info()["skipped"], self.listen([])), ("", 3))

    def test_an_older_or_the_same_version_leaves_the_count(self):
        for version in (LATER, "0.63.0"):
            self.state(skipped=1, skippedSeqs=[2], skippedBy=version)
            self.starts()
            self.assertEqual((self.link.late.again, self.link.info()["skipped"][:7]), (None, "1 event"))

    def test_what_fails_late_is_kept_as_any_other(self):
        self.state(lastSeq=8, skipped=1, skippedSeqs=[4], skippedBy="0.60.1")
        self.starts()
        self.listen([{"type": "note", "seq": 4}])
        self.assertEqual((self.quarantined(), self.read("team_state.json")["skipped"]), ([4], 0))

    def test_another_team_is_not_asked_for_them(self):
        self.state(lastSeq=8, skipped=1, skippedSeqs=[4], skippedBy="0.60.1")
        self.starts()
        other = dict(TEAM, joinedAt="2026-12-21T10:00:00.000Z")
        self.write("team.json", other)
        self.state(lastSeq=0)
        with mock.patch.dict(TEAM, other):
            self.assertEqual(self.listen([self.note(1, "n1")]), 0)
        self.assertIsNotNone(self.store.get("streams", "note-n1"))


class RulesTest(LateCase):
    def late(self, *events):
        return [self.link.late.apply(event) for event in events]

    def test_each_kind_the_board_knows_has_its_rule(self):
        import inspect
        kinds = set(re.findall(r'kind == "(\w+)"', inspect.getsource(board_team.TeamLink.apply))) | {"shared"}  # that one by its name in board_shared
        self.assertEqual(set(board_late.CHANGES) | set(board_late.STATES), kinds)
        self.assertEqual(self.late({"type": "sparkle", "seq": 4}), [None])

    def test_what_says_how_something_was_is_read_from_the_hub_instead(self):
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"trackedBy": ["Cara"]}}])
        before = json.dumps(self.store.docs, sort_keys=True, default=str)
        self.link.full_due = self.link.reconcile_due = self.link.shared.all_due = False
        self.assertEqual(self.late({"type": "team", "seq": 4, "visibility": "public"}, {"type": "card", "seq": 5, "member": "bob", "card": "c1", "removed": True},
                                   {"type": "cards", "seq": 6, "member": "bob"}, {"type": "trackers", "seq": 7, "card": "w12", "names": ["Bob"]}, {"type": "shared", "seq": 8, "card": "d1", "stamp": "s"}), ["old"] * 5)
        self.assertEqual((self.link.visibility(), self.link.cache_tasks, json.dumps(self.store.docs, sort_keys=True, default=str)), ("private", [], before))
        self.assertEqual((self.link.full_due, self.link.reconcile_due, self.link.shared.all_due), (True, True, True))

    def test_a_sign_without_words_gives_way_once_the_person_asked_again(self):
        """As a board before 0.62.0 left it, where a further word could wait for an answer of its own."""
        wait, second = self.waits(), "n10"
        self.store.write([{"op": "update", "collection": "items", "doc_id": "reply-n9", "data": {"note": {"ids": ["n9", second], "status": {"bob": {"expects": "answer", "asked": second}}}}}])
        self.assertEqual(self.late(self.sign(4, "n9", "taken"), self.sign(5, "n9", "done")), ["old", "old"])
        self.assertEqual((wait()["status"], wait()["note"]["status"]["bob"]["done"]), ("waiting", False))
        self.assertEqual(self.late(self.sign(6, second, "taken")), ["applied"])  # on the second note itself
        self.assertTrue(wait()["note"]["status"]["bob"]["taken"])
        # That he left, and his words, count whenever they come.
        self.assertEqual(self.late(self.sign(6, "n9", "done", text="It is out")), ["applied"])
        self.assertEqual((wait()["status"], wait()["blocks"]), ("open", [{"t": "p", "v": "It is out"}]))
        self.assertEqual(self.late(self.sign(7, "n9", "left")), ["applied"])

    def test_a_sign_of_somebody_else_or_keep_waiting_does_not_push_a_done_aside(self):
        """Bob's Done is late. Cara took the note since, and the person went on waiting."""
        cara = {"id": "cara", "name": "Cara"}
        wait = board_notes.new_wait("w12", "n9", [BOB, cara], False, "Is it out?", "answer", "2026-12-20T14:00:00.000Z")
        wait["note"].update(quiet=True)
        self.store.write([{"op": "set", "collection": "items", "doc_id": "reply-n9", "data": dict(wait, status="open")}])
        self.link.keepwaiting({"card": "w12", "item": "reply-n9"})
        self.link.apply(dict(self.sign(7, "n9", "taken", at="2026-12-20T15:00:00Z"), member=cara))
        self.assertEqual(self.late(self.sign(4, "n9", "done")), ["applied"])
        note = self.store.get("items", "reply-n9")["data"]["note"]
        self.assertEqual((note["status"]["bob"]["done"], [one["id"] for one in board_notes.still_owe(note)]), (True, ["cara"]))

    def test_an_older_tracking_card_goes_by_the_same_persons_last_sign(self):
        status = {"bob": dict(board_notes.no_sign("Bob"), endedAt="2026-12-20T14:30:00Z")}
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "track-x", "data": {"no": 1, "title": "To Bob", "state": "blocked", "blocked": "Bob", "team": {"noteId": "x", "role": "sender", "to": [BOB], "expects": "done", "status": status}}}])
        self.assertEqual(self.late(self.sign(4, "x", "taken"), self.sign(5, "x", "done", at="2026-12-20T14:31:00Z")), ["old", "applied"])

    def test_signs_with_nothing_newer_are_applied_also_several_together(self):
        wait = self.waits()
        self.assertEqual(self.late(self.sign(4, "n9", "taken"), self.sign(5, "n9", "done")), ["applied", "applied"])
        self.assertEqual((wait()["status"], wait()["title"]), ("open", "Bob marked it as done, without a reply"))

    def test_an_older_change_of_a_followed_card_is_not_put_over_a_newer_one(self):
        card = self.follows()
        self.link.apply(self.tracked(9, "The newer title"))
        self.assertEqual(self.late(self.tracked(4, "The older title")), ["old"])
        self.assertEqual(card()["team"]["track"]["title"], "The newer title")
        self.assertEqual(self.late(self.tracked(10, "The newest title")), ["applied"])
        self.assertEqual(card()["team"]["track"]["title"], "The newest title")

    def test_a_reply_the_person_has_read_does_not_come_back(self):
        wait = self.waits()
        self.link.apply(self.reply(4, "n9", "Yes"))
        self.link.done({"card": "w12", "item": "reply-n9"})
        self.late(self.reply(4, "n9", "Yes"))
        self.assertEqual(wait()["status"], "closed")


class ReceiverTest(LateCase):
    """The start of the receiver, up to the first stream. Nothing that is wrong with a file may keep the board from its team."""

    def reaches_the_hub(self):
        with mock.patch.object(self.link, "listen", side_effect=Enough) as listen, mock.patch.object(board_team.time, "sleep", side_effect=Enough), mock.patch("sys.stderr"), self.assertRaises(Enough):
            self.link.receive()
        return listen.called

    def put(self, data):
        (self.board_dir / "team_quarantine.jsonl").write_bytes(data)

    def kept_note(self):
        return json.dumps({"at": "2026-12-20T14:10:00.000Z", "seq": 4, "error": "x", "event": json.dumps(self.note(4, "n4"))}).encode() + b"\n"

    def test_half_a_letter_at_the_end_of_the_file(self):
        torn = '{"at": "2026-12-20T14:11:00.000Z", "event": "\u05e9'.encode()[:-1]
        self.put(self.kept_note() + torn)
        self.assertTrue(self.reaches_the_hub())
        self.assertIsNotNone(self.store.get("streams", "note-n4"))
        self.assertEqual((self.board_dir / "team_quarantine.jsonl").read_bytes(), torn + b"\n")  # as it was
        self.assertEqual(self.link.info()["quarantine"], NOTICE + "unreadable")
        self.handle({"type": "note", "seq": 5})  # the next one stands on its own line
        self.assertEqual(json.loads((self.board_dir / "team_quarantine.jsonl").read_bytes().split(b"\n")[1])["seq"], 5)

    def test_a_torn_line_without_an_end_does_not_take_the_next_one_along(self):
        self.put(b'{"at": "20')
        self.link.quarantine(json.dumps(self.note(4, "n4")), 4, ValueError("x"))
        self.assertEqual(self.link.late.try_again(), {"applied": 1, "old": 0, "left": 0})

    def test_a_file_that_cannot_be_read_or_swapped(self):
        refused = PermissionError(13, "Access is denied")
        for name in ("read_bytes", "replace"):
            with self.subTest(name):
                self.put(self.kept_note() + b"{torn\n")
                real = getattr(board_team.board_platform, name)
                fails = lambda *args, **how: (_ for _ in ()).throw(refused) if "team_quarantine" in str(args[-1]) else real(*args, **how)
                self.link.late = board_late.Late(self.link)
                self.link.late.version = LATER
                with mock.patch.object(board_late.board_platform, name, fails):
                    self.assertTrue(self.reaches_the_hub())
                self.assertEqual(len(self.link.late.to_do), 1)
                self.assertFalse((self.board_dir / "team_quarantine.jsonl.tmp").exists())
                self.assertTrue(self.reaches_the_hub())  # the next stream: it works now
                self.assertEqual((self.link.late.to_do, self.store.get("streams", "note-n4") is not None, (self.board_dir / "team_quarantine.jsonl").read_bytes()), ([], True, b"{torn\n"))
                self.state()

    def test_a_state_that_cannot_be_saved_or_has_another_shape(self):
        for skipped in ([4, "5", None], "4", {"4": 1}):
            with self.subTest(skipped):
                self.link.late = board_late.Late(self.link)
                self.link.late.version = LATER
                self.state(lastSeq=8, skipped=2, skippedSeqs=skipped, skippedBy="0.60.1")
                self.assertTrue(self.reaches_the_hub())
                self.assertEqual(self.link.late.to_do, [])
        self.link.late = board_late.Late(self.link)
        self.link.late.version = LATER
        self.state(skipped=2)
        with mock.patch.object(self.link, "update_state", side_effect=board_team.LocalFile("team_state.json", OSError(28, "No space left on device"))):
            self.assertTrue(self.reaches_the_hub())

    def test_a_count_that_cannot_be_saved_holds_up_no_event(self):
        self.state(lastSeq=8, skipped=1, skippedSeqs=[4], skippedBy="0.60.1")
        self.starts()
        with mock.patch.object(self.link, "update_state", side_effect=board_team.LocalFile("team_state.json", OSError(28, "No space left on device"))):
            self.handle(self.note(4, "n4"))
            self.handle(self.note(9, "n9"))
        self.assertTrue(self.store.get("streams", "note-n4") and self.store.get("streams", "note-n9"))

    def test_a_list_for_git_in_a_bad_state_does_not_keep_the_link_from_starting(self):
        path = self.board_dir / ".gitignore"
        for make in (lambda: path.write_bytes(b"caf\xe9\n"), lambda: (path.unlink(), path.mkdir())):
            make()
            self.link.started = False
            with mock.patch.object(board_team.threading, "Thread") as threads, mock.patch("sys.stderr"):
                self.link.start()
            self.assertEqual(threads.call_count, 4)
            if path.is_file():
                self.assertEqual((path.read_bytes()[:5], b"team.json\n" in path.read_bytes()), (b"caf\xe9\n", True))

    def test_a_long_way_back_is_no_reason_to_wait_longer_each_time(self):
        """The hub closes a stream after 1000 events."""
        self.state(lastSeq=9000, skipped=2, skippedSeqs=[4, 9000], skippedBy="0.60.1")
        self.starts()
        pauses = []

        def listen(team):
            self.link.state, self.link.event_kept, self.link.stream_opened = "connected", False, board_team.time.monotonic()
            self.handle({"type": "sparkle", "seq": 1000 * len(pauses) + 5})

        def sleep(seconds):
            pauses.append(seconds)
            if len(pauses) == 5:
                raise Enough
        with mock.patch.object(self.link, "listen", listen), mock.patch.object(board_team.time, "sleep", sleep), self.assertRaises(Enough):
            self.link.receive()
        self.assertEqual(pauses, [1] * 5)


class FailedTest(LateCase):
    def kept(self, *events, at="2026-12-20T14:10:00.000Z", error="ValueError: x"):
        with open(self.board_dir / "team_quarantine.jsonl", "a", encoding="utf-8") as file:
            for event in events:
                file.write((event if isinstance(event, str) else json.dumps({"at": at, "seq": event["seq"], "error": error, "event": json.dumps(event)}, ensure_ascii=False)) + "\n")

    def test_try_again_applies_what_works_now_and_keeps_the_rest(self):
        broken = {"type": "note", "seq": 6}
        self.kept(self.note(7, "n7"), broken, self.note(5, "n5", "One two"), "{torn")
        self.assertEqual(self.link.late.try_again(), {"applied": 2, "old": 0, "left": 1})
        self.assertLess(self.store.get("streams", "note-n5")["data"]["order"], self.store.get("streams", "note-n7")["data"]["order"])
        lines = (self.board_dir / "team_quarantine.jsonl").read_text(encoding="utf-8").split("\n")
        self.assertEqual((json.loads(lines[0])["seq"], json.loads(lines[0])["error"], lines[1:]), (6, "KeyError: 'note'", ["{torn", ""]))
        self.assertEqual((self.board_dir / "team_quarantine.jsonl").stat().st_mode & 0o777, 0o600)
        self.assertTrue(self.link.info()["quarantine"].startswith("2 hub events could not be applied; kept"))

    def test_the_notice_goes_with_the_last_event(self):
        self.kept(self.note(4, "n4"))
        self.assertEqual(self.link.info()["quarantine"], NOTICE + "ValueError: x")
        self.link.late.try_again()
        self.assertEqual((self.link.info()["quarantine"], (self.board_dir / "team_quarantine.jsonl").exists()), ("", False))
        self.assertEqual(self.link.late.try_again(), {"applied": 0, "old": 0, "left": 0})

    def test_dismiss_hides_what_is_there_and_a_new_one_shows_again(self):
        self.kept({"type": "note", "seq": 4})
        shown = self.link.info()["quarantineUpTo"]
        self.kept({"type": "note", "seq": 5}, at="2026-12-20T14:11:00.000Z")  # it came after the page was drawn
        self.link.late.dismiss({"upTo": shown})
        self.assertTrue(self.link.info()["quarantine"].startswith("1 hub event could"))
        self.link.late.dismiss({"upTo": self.link.info()["quarantineUpTo"]})
        self.assertEqual((self.link.info()["quarantine"], self.quarantined()), ("", [4, 5]))
        self.handle({"type": "note", "seq": 6})
        self.assertTrue(self.link.info()["quarantine"].startswith("1 hub event could"))
        # A line that cannot be read has no time.
        (self.board_dir / "team_quarantine.jsonl").write_text("{torn\n")
        self.state()
        self.assertEqual(self.link.info()["quarantine"], NOTICE + "unreadable")
        self.link.late.dismiss({"upTo": self.link.info()["quarantineUpTo"]})
        self.assertEqual(self.link.info()["quarantine"], "")

    def test_the_events_of_another_team_are_left_alone(self):
        self.write("team.json", dict(TEAM, joinedAt="2026-12-20T14:30:00.000Z"))
        self.kept(self.note(4, "n4"))
        self.assertEqual((self.link.info()["quarantine"], self.link.late.try_again()), ("", {"applied": 0, "old": 0, "left": 0}))
        self.assertEqual((self.quarantined(), self.store.get("streams", "note-n4")), ([4], None))

    def test_a_newer_version_tries_once_by_itself(self):
        self.kept(self.note(4, "n4"), {"type": "note", "seq": 5})
        self.starts()
        self.assertEqual((self.quarantined(), self.read("team_state.json")["quarantineTriedBy"]), ([5], LATER))
        with mock.patch.object(board_late.Late, "try_again") as again:
            self.starts()
            self.assertEqual(again.call_count, 0)
            self.starts("0.63.0")
            self.assertEqual(again.call_count, 1)

    def test_a_card_that_could_not_be_told_wakes_and_one_that_waits_on_does_not(self):
        self.store.write([
            {"op": "set", "collection": "streams", "doc_id": "track-x", "data": {"no": 1, "title": "To Bob", "state": "done", "team": {"noteId": "x", "role": "sender", "to": [BOB], "status": {}}}},
            {"op": "set", "collection": "talk", "doc_id": "hub-x-4", "data": {"stream": "track-x", "who": "team", "kind": "done", "text": "Done", "at": "2026-12-20T14:10:00Z"}}])
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "waits", "data": {"no": 2, "title": "Waits", "state": "blocked", "blocked": "Waiting on W1", "blockedBy": {"card": "track-x", "label": "W1"}}}])
        done = self.sign(4, "x", "done", text="Done")
        self.kept(done)
        self.link.late.try_again()
        self.assertEqual(self.store.get("streams", "waits")["data"]["state"], "blocked")
        self.kept(done, error="NotWoken: busy")
        self.link.late.try_again()
        self.assertEqual((self.store.get("streams", "waits")["data"]["state"], self.quarantined()), ("you", []))


class NoticeTest(BoxCase):
    def test_the_notice_has_two_buttons_on_the_teams_tab_and_page(self):
        fixture = self.board([])
        fixture["team"]["link"].update(quarantine=NOTICE + "ValueError: x", quarantineUpTo="2026-12-20T14:10:00.000Z")
        result = self.look(fixture, """
let gone = false; const info = window.board.team.info; window.board.team.info = async () => { const t = await info(); return gone ? Object.assign({}, t, { link: Object.assign({}, t.link, { quarantine: "" }) }) : t; };
window.board.team.eventsAgain = async () => { calls2.push(["again"]); return { applied: 2, old: 1, left: 1 }; }; window.board.team.eventsDismiss = async (body) => { calls2.push(["dismiss", body]); gone = true; return {}; };
byId("tab-t:team").click(); await wait(50); const line = () => byId("failedEvents"), result = { line: line().querySelector(".wait").textContent, buttons: buttons(line()), tab: !!line().closest("#teamTopBody") };
button(line(), "Try again").click(); button(line(), "Try again").click(); await wait(50); result.said = byId("movedText").textContent;
showTeamPage(true); await wait(50); result.page = [!!line().closest("#teamBody"), document.querySelectorAll("#failedEvents").length];
button(line(), "Dismiss").click(); await wait(50); finish(Object.assign(result, { gone: !line(), sent: calls2 }));
""")
        self.assertEqual((result["line"], result["buttons"], result["tab"], result["page"]), (NOTICE + "ValueError: x", ["Try again", "Dismiss"], True, [True, 1]))
        self.assertEqual(result["said"], "2 events applied, 1 event not needed any more, 1 event could still not be applied.")
        self.assertEqual((result["sent"], result["gone"]), ([["again"], ["dismiss", {"upTo": "2026-12-20T14:10:00.000Z"}]], True))


class HubTest(NotesCase):
    """Two real boards and a real hub."""

    def without_notes(self):
        """A copy of this plugin of an older version, which does not know the kind `note`."""
        folder = Path(tempfile.mkdtemp(prefix="older-board-")).resolve()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        shutil.copytree(SKILL, folder / "skills" / "board", ignore=shutil.ignore_patterns("__pycache__"))
        (folder / ".claude-plugin").mkdir()
        manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
        (folder / ".claude-plugin" / "plugin.json").write_text(json.dumps(dict(manifest, version="0.59.9")))
        code = folder / "skills" / "board" / "board_team.py"
        text = code.read_text(encoding="utf-8")
        self.assertEqual(text.count('if kind == "note":'), 1)
        code.write_text(text.replace('if kind == "note":', 'if kind == "a later kind":'), encoding="utf-8")
        return folder / "skills" / "board" / "board_server.py"

    def link_of(self, member):
        return member.call("GET", "/api/team")[1]["link"]

    def test_a_board_that_was_updated_gets_what_it_had_skipped(self):
        blake = self.joined("Blake")
        blake.stop()
        with mock.patch.object(test_team, "SERVER", self.without_notes()):
            blake.start()
        self.until(lambda: blake.team_state() == "connected")
        first, second = self.ask("blake", text="One"), self.ask("blake", text="Two")
        self.until(lambda: self.link_of(blake)["skipped"].startswith("2 events"))
        self.assertEqual([key for key in blake.docs("streams") if key.startswith("note-")], [])
        self.restarted(blake)
        self.arrived(blake, second)
        self.until(lambda: self.link_of(blake)["skipped"] == "")
        self.assertIn("note-" + first, blake.docs("streams"))
        self.team(blake, "done", card="note-" + first, text="Yes")
        self.answered(first)
        self.restarted(blake)
        self.until(lambda: blake.team_state() == "connected")
        self.assertEqual(blake.card("note-" + first)["state"], "done")

    def test_half_a_letter_in_the_file_keeps_no_note_away(self):
        blake = self.joined("Blake")
        blake.stop()
        state = json.loads((blake.board_dir / "team_state.json").read_text())
        (blake.board_dir / "team_state.json").write_text(json.dumps(dict(state, quarantineTriedBy="0.59.9")))
        (blake.board_dir / "team_quarantine.jsonl").write_bytes('{"event": "\u05e9'.encode()[:-1])
        blake.start()
        note = self.ask("blake")
        self.arrived(blake, note)
        self.assertEqual(blake.team_state(), "connected")
        self.assertIn("unreadable", self.link_of(blake)["quarantine"])

    def test_the_two_buttons_are_the_persons(self):
        self.alice.stop()
        event = {"type": "note", "seq": 1, "note": {"id": "late-note", "from": {"id": "blake", "name": "Blake"}, "to": [{"id": "alice", "name": "Alice"}], "text": "Hello", "fyi": True, "at": "2026-12-20T14:10:00Z"}}
        entry = lambda text: json.dumps({"at": "2999-01-01T00:00:00.000Z", "seq": 1, "error": "ValueError: x", "event": text}) + "\n"
        state = json.loads((self.alice.board_dir / "team_state.json").read_text())
        self.assertEqual(state["quarantineTriedBy"], json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"])
        (self.alice.board_dir / "team_quarantine.jsonl").write_text(entry(json.dumps(event)) + entry("{"))
        self.alice.start()
        for action in ("eventsagain", "eventsdismiss"):
            self.team(self.alice, action, status=403, page=True, upTo="x")
        self.assertEqual(of_the_page(self.alice, "eventsagain"), (200, {"applied": 1, "old": 0, "left": 1}))
        self.assertEqual(self.alice.card("note-late-note")["state"], "incoming")
        self.assertEqual(of_the_page(self.alice, "eventsdismiss", upTo=self.link_of(self.alice)["quarantineUpTo"])[0], 200)
        self.assertEqual(self.link_of(self.alice)["quarantine"], "")


del BoxCase, LinkCase, NotesCase  # else unittest finds them here once more


if __name__ == "__main__":
    unittest.main()
