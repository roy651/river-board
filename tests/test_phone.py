"""Tests for the board on the phone: the read schedule and the import of replies (board_phone.py), the read command
(`board.py mirror --session`), the waiter's phone reads and the server's presence, and the push line's link and kinds.
Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_phone.py
"""

import json
import queue
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import CLI, BoardTest, utc_in, wait_until, wake_lines, without_session_id
from test_mirror import answer, write_docs

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_phone  # noqa: E402
import board_push  # noqa: E402
import board_server  # noqa: E402
import mirror  # noqa: E402

PUSH = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
ON = {"wanted": True, "state": "published", "slug": "s1", "format": "db", "shellVersion": mirror.SHELL_VERSION, "handledWanted": True}


def at(hh_mm, day=20):
    hour, minute = (int(part) for part in hh_mm.split(":")[:2])
    second = int(hh_mm.split(":")[2]) if hh_mm.count(":") == 2 else 0
    return datetime(2026, 12, day, hour, minute, second, tzinfo=timezone.utc)


def hm(moment):
    return moment.strftime("%H:%M")


def timed_reads(copy, settings=None, open_asks=True, until=None):
    """Runs the schedule with a fake clock: each read happens at its slot and sets polledAt. Returns the read times. The
    helper's schedule has no end while an ask is open, so it needs `until`."""
    copy, reads = dict(copy), []
    while True:
        last = board_phone.parse_time(copy.get("polledAt") or "") or PUSH
        when, note = board_phone.next_poll(copy, settings or {}, last, False, open_asks)
        if when is None or (until and when > until):
            return reads, note, copy
        reads.append(when)
        copy["polledAt"] = board_phone.iso_ms(when)


class ScheduleTest(unittest.TestCase):
    """Step 1: the timelines of the design's 4.7 and 4.8, and the pauses, while the helper reads (test_phone_helper.py has the
    home session's own, slower one)."""

    def pushed(self, **extra):
        return dict(dict(ON, helperId="0a1b2c3d", helperListening=True, pushAt=board_phone.iso_ms(PUSH), polledAt=board_phone.iso_ms(PUSH)), **extra)

    def next_at(self, copy, now, active=False, open_asks=True, settings=None):
        return board_phone.next_poll(copy, settings or {}, now, active, open_asks)

    def test_a_push_never_read_stops_at_its_window_without_failing(self):
        """Review 1: pushAt set by a joined session's push, no read since, the window closed overnight."""
        copy = dict(ON, pushAt=board_phone.iso_ms(PUSH))
        self.assertEqual(self.next_at(copy, at("18:30")), (None, "Reads stopped at 18:00 UTC, 8 h after the last push."))
        self.assertEqual(board_phone.next_poll(copy, {}, at("10:03"), False, True)[0], PUSH)

    def test_failed_reads_wake_once_for_the_slots_they_missed(self):
        """Review 3: back at 10:31 with every read failing, one wake for 10:30, then 10:40."""
        copy = self.pushed()
        wakes = []
        while True:
            slot = board_phone.due_slot(copy, {}, at("10:31"), False, True)
            if slot is None or len(wakes) > 25:
                break
            wakes.append(hm(slot))
            copy["pollHandled"] = board_phone.iso_exact(slot)  # the waiter's write; the read fails
        self.assertEqual(wakes, ["10:30"])
        self.assertEqual(hm(self.next_at(copy, at("10:31"))[0]), "10:40")
        self.assertIsNone(board_phone.due_slot(copy, {}, at("10:35"), False, True))

    def test_the_page_coming_into_use_reads_only_when_the_last_read_is_5_minutes_old(self):
        """Review 7: switching tabs away and back inside a window does not read each time."""
        self.assertFalse(board_phone.flip_read_due(self.pushed(polledAt=board_phone.iso_ms(at("10:12"))), {}, at("10:15"), True))
        self.assertTrue(board_phone.flip_read_due(self.pushed(polledAt=board_phone.iso_ms(at("10:10"))), {}, at("10:15"), True))
        self.assertFalse(board_phone.flip_read_due(self.pushed(), {}, at("19:00"), True))

    def test_a_shared_page_stops_the_schedule_until_it_is_private(self):
        """Review 8: a refused read stops the timed reads and the turn reads inside the window."""
        copy = self.pushed(readRefused=board_phone.SHARED_NOTE)
        self.assertEqual(self.next_at(copy, at("10:05")), (None, board_phone.SHARED_NOTE))
        self.assertIsNone(board_phone.due_slot(copy, {}, at("10:05"), False, True))
        self.assertFalse(board_phone.turn_read_due(dict(copy, polledAt=board_phone.iso_ms(at("10:04"))), {}, at("10:05"), False, True))
        self.assertTrue(board_phone.turn_read_due(copy, {}, at("11:30"), False, True))  # hourly, so a read can find it private

    def test_push_at_10_with_no_reply(self):
        reads, _, _ = timed_reads(self.pushed(), until=at("21:59"))
        self.assertEqual([hm(r) for r in reads],
                         ["10:01", "10:02", "10:03", "10:04", "10:05", "10:06", "10:07", "10:08", "10:09", "10:10",
                          "10:20", "10:30", "10:40", "10:50", "11:00",
                          "12:00", "13:00", "14:00", "15:00", "16:00", "17:00", "18:00",
                          "19:00", "20:00", "21:00"])  # and on every hour, while the ask is open
        # Quiet hours 22:00 to 07:00 put off the reads that fall inside them.
        quiet = {"quietHours": {"from": "22:00", "to": "07:00", "zone": "UTC"}}
        later = timed_reads(self.pushed(), quiet, until=at("08:30", day=21))[0]
        self.assertEqual(later, reads + [at("07:00", day=21), at("08:00", day=21)])

    def test_a_failed_read_waits_for_the_next_slot(self):
        copy = self.pushed(polledAt=board_phone.iso_ms(at("10:04")))
        self.assertEqual(self.next_at(copy, at("10:05"))[0], at("10:05"))
        # The waiter woke for 10:05 and wrote pollHandled; the read failed, polledAt stays 10:04.
        copy["pollHandled"] = board_phone.iso_ms(at("10:05"))
        self.assertEqual(self.next_at(copy, at("10:05"))[0], at("10:06"))

    def test_push_at_10_reply_at_10_03(self):
        reads, _, copy = timed_reads(self.pushed(), until=at("10:04"))
        self.assertEqual([hm(r) for r in reads], ["10:01", "10:02", "10:03", "10:04"])
        # The reply landed at 10:04; the turn that acts on it ends at 10:06:30.
        end = at("10:06:30")
        # Case 3: other asks stay open, no push: the 10:06 slot passed during the turn, the turn read takes it.
        self.assertTrue(board_phone.turn_read_due(copy, {}, end, False, True))
        copy["polledAt"] = board_phone.iso_ms(end)
        self.assertEqual(self.next_at(copy, at("10:05"))[0], at("10:07"))
        # Case 1: no ask open anywhere: no more reads.
        self.assertEqual(board_phone.next_poll(copy, {}, at("10:07"), False, False), (None, "No ask is open."))
        # Case 2: a new ask pushed by the home session at 10:06:30: pushAt and polledAt then, next read a minute on.
        pushed = dict(copy, pushAt=board_phone.iso_ms(end), polledAt=board_phone.iso_ms(end))
        self.assertEqual(board_phone.next_poll(pushed, {}, at("10:07"), False, True)[0], at("10:07:30"))

    def test_pauses(self):
        pushed = self.pushed()
        self.assertEqual(board_phone.next_poll(dict(pushed, wanted=False), {}, at("10:07"), False, True), (None, "This copy is switched off."))
        self.assertEqual(board_phone.next_poll(dict(pushed, state="off"), {}, at("10:07"), False, True)[0], None)
        self.assertEqual(board_phone.next_poll(dict(ON), {}, at("10:07"), False, True), (None, "Reads start after Claude's next push."))
        self.assertEqual(board_phone.next_poll(pushed, {}, at("10:07"), False, False), (None, "No ask is open."))
        self.assertEqual(board_phone.next_poll(pushed, {}, at("10:07"), True, True), (None, "Reads wait while the board is open at the Mac. The next one comes soon after you leave it."))
        # Past the cap the home session, without the helper, stops: pollHours 2 ends at 12:00.
        pushed = dict(pushed, helperId="")
        reads, note, _ = timed_reads(pushed, {"pollHours": 2})
        self.assertEqual(hm(reads[-1]), "12:00")
        self.assertEqual(note, "Reads stopped at 12:00 UTC, 2 h after the last push.")
        # Slots missed while no session ran: read late inside the window, not once it closed.
        self.assertEqual(board_phone.next_poll(pushed, {}, at("17:30"), False, True)[0], at("10:02"))
        self.assertIsNone(board_phone.next_poll(pushed, {}, at("18:06"), False, True)[0])

    def test_the_cadence_of_each_tier_and_the_window_end(self):
        found = [board_phone.cadence(PUSH, {}, slot) for slot in (PUSH, at("10:01"), at("10:10"), at("10:20"), at("11:00"), at("12:00"), at("18:00"))]
        self.assertEqual([(every, hm(until)) for every, until in found],
                         [("1 min", "10:10")] * 3 + [("10 min", "11:00")] * 2 + [("1 h", "18:00")] * 2)
        self.assertEqual(hm(board_phone.cadence(PUSH, {"pollHours": 3}, at("12:00"))[1]), "13:00")
        # copy/poll carries them beside the next read, and none while reads wait.
        copy = dict(ON, pushAt=board_phone.iso_ms(PUSH), polledAt=board_phone.iso_ms(at("10:20")))
        with mock.patch.object(board, "utc_now", return_value=at("10:25")):
            self.assertEqual(board.poll_doc(copy, {}, True, False),
                             {"polledAt": copy["polledAt"], "nextPollAt": "2026-12-20T10:30:00.000Z", "every": "10 min", "until": "2026-12-20T11:00:00.000Z", "note": ""})
            waiting = board.poll_doc(copy, {}, True, True)
        self.assertEqual((waiting["nextPollAt"], waiting["every"], waiting["until"]), (None, None, None))
        self.assertEqual(waiting["note"], "Reads wait while the board is open at the Mac. The next one comes soon after you leave it.")

    def test_quiet_hours_across_midnight_in_a_named_zone(self):
        # 20:00 UTC push; quiet 23:00 to 06:00 in Jerusalem (UTC+2 in December): 21:00 to 04:00 UTC.
        push = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)
        quiet = {"quietHours": {"from": "23:00", "to": "06:00", "zone": "Asia/Jerusalem"}}
        hourly = [s for s in board_phone.slots(push, quiet) if s - push > timedelta(minutes=60)]
        self.assertEqual([s.strftime("%d %H:%M") for s in hourly], ["21 04:00"])
        # The minute and 10-minute slots stay inside quiet hours.
        late = datetime(2026, 12, 20, 22, 0, tzinfo=timezone.utc)
        self.assertEqual(len([s for s in board_phone.slots(late, quiet) if s - late <= timedelta(minutes=60)]), 15)

    def test_page_in_use_collapses_missed_slots_into_one_read(self):
        copy = self.pushed(polledAt=board_phone.iso_ms(at("10:03")))
        # In use from 10:03:30 to 10:07:30: no read meanwhile.
        self.assertIsNone(board_phone.next_poll(copy, {}, at("10:07"), True, True)[0])
        self.assertFalse(board_phone.turn_read_due(copy, {}, at("10:05"), True, True))
        # The pause ends: the next slot (10:04) is in the past, one read now, then 10:08.
        self.assertEqual(self.next_at(copy, at("10:05"))[0], at("10:04"))
        copy["polledAt"] = board_phone.iso_ms(at("10:07:30"))
        self.assertEqual(self.next_at(copy, at("10:05"))[0], at("10:08"))

    def test_the_flip_to_active_reads_only_inside_a_window(self):
        pushed = self.pushed()
        self.assertTrue(board_phone.in_window(pushed, {}, at("10:03"), True))
        self.assertFalse(board_phone.in_window(pushed, {}, at("18:01"), True))
        self.assertFalse(board_phone.in_window(pushed, {}, at("10:03"), False))
        self.assertFalse(board_phone.in_window(dict(ON), {}, at("10:03"), True))

    def test_a_push_newer_than_the_last_read_is_due_at_once(self):
        """A joined session's push writes pushAt only: the home waiter reads at once and refreshes the copy."""
        copy = dict(ON, pushAt=board_phone.iso_ms(at("10:30")), polledAt=board_phone.iso_ms(at("10:20")))
        self.assertEqual(self.next_at(copy, at("10:05"))[0], at("10:30"))

    def test_turn_reads_outside_a_window_hourly(self):
        copy = dict(ON, pushAt=board_phone.iso_ms(PUSH), polledAt=board_phone.iso_ms(at("18:00")))
        self.assertFalse(board_phone.turn_read_due(copy, {}, at("18:30"), False, True))
        self.assertTrue(board_phone.turn_read_due(copy, {}, at("19:01"), False, True))
        self.assertFalse(board_phone.turn_read_due(copy, {}, at("19:01"), False, False))
        # No push yet: hourly as well.
        self.assertTrue(board_phone.turn_read_due(dict(ON), {}, at("19:01"), False, True))


def item(item_id, **fields):
    return dict({"id": item_id, "stream": "card1", "status": "open", "askedBy": "claude", "title": "Ship it?", "options": ["Tonight", "Tomorrow"]}, **fields)


def a_board(*items, log=()):
    return {"meta": [], "streams": [{"id": "card1", "no": 35, "title": "Card", "state": "you"}], "items": list(items), "talk": [], "log": list(log), "reads": [], "pins": []}


def reply(rid, ask, choice="A", text="", **fields):
    data = dict({"item": board_phone.ref(ask["id"]), "card": "c1", "rev": board_phone.rev(ask), "ans": board_phone.ans(ask), "choice": choice,
                 "text": text, "at": "2026-12-20T09:00:00.000Z", "status": "waiting"}, **fields)
    return {"id": rid, "data": data, "version": 1, "updatedAt": "2026-12-20T10:03:20.000000Z"}


def note(rid, card_id, text="look at the logs first", **fields):
    data = dict({"kind": "note", "card": board_phone.card_ref(card_id), "item": "", "rev": "", "ans": "", "choice": "", "text": text,
                 "at": "2026-12-20T09:00:00.000Z", "status": "waiting"}, **fields)
    return {"id": rid, "data": data, "version": 1, "updatedAt": "2026-12-20T10:03:20.000000Z"}


class ImportDecisionTest(unittest.TestCase):
    """Step 3, one test per outcome, on board_phone.decide."""

    NOW = at("10:04")

    def decide(self, one, board):
        return board_phone.decide(one, board, {i["id"]: 3 for i in board["items"]}, self.NOW)

    def test_recorded(self):
        ask = item("i1", seenAt="2026-12-20T09:30:00Z")
        found = self.decide(reply("rAAAAAAAAAAAA", ask, "B", "and tell Dora", at="2026-12-20T09:03:00.000Z"), a_board(ask))
        self.assertEqual(found["outcome"], "recorded")
        update, talk = found["writes"]
        self.assertEqual((update["op"], update["doc_id"], update["if_version"]), ("update", "i1", 3))
        self.assertEqual(update["data"], {"choice": "Tomorrow", "reply": "and tell Dora", "repliedAt": "2026-12-20T10:04:00.000Z",
                                          "status": "answered", "phoneReplies": ["rAAAAAAAAAAAA"], "phoneAns": board_phone.ans(ask),
                                          "phoneAnsAfter": board_phone.ans(dict(ask, **update["data"]))})
        # repliedAt is the Mac's time, not the phone's an hour behind, so the waiter's unseen wakes; no seenAt.
        self.assertTrue(board.unseen(dict(ask, **update["data"])))
        self.assertNotIn("seenAt", update["data"])
        self.assertEqual({k: talk["data"][k] for k in ("who", "kind", "via", "phoneReply", "item", "text")},
                         {"who": "you", "kind": "reply", "via": "phone", "phoneReply": "rAAAAAAAAAAAA", "item": "i1", "text": "Tomorrow\nand tell Dora"})

    def test_text_alone_is_a_reply(self):
        ask = item("i1")
        found = self.decide(reply("rAAAAAAAAAAAB", ask, "", "do it my way"), a_board(ask))
        self.assertEqual((found["outcome"], found["writes"][0]["data"]["choice"]), ("recorded", ""))

    def test_already_known_on_an_answered_item_a_note_item_and_a_log_line(self):
        ask = item("i1")
        rid = "rAAAAAAAAAAAC"
        for board_data, had in [(a_board(dict(ask, status="answered", phoneReplies=[rid])), "recorded"),
                                (a_board(ask, item("note", askedBy="you", phoneReplies=[rid], phoneOutcome="late")), "late"),
                                (a_board(ask, log=[{"id": "l1", "phoneReply": rid, "outcome": "unknown"}]), "unknown")]:
            found = self.decide(reply(rid, ask), board_data)
            self.assertEqual((found["outcome"], found["had"], found["writes"]), ("known", had, []))

    def test_late_changed_and_superseded_become_note_items(self):
        ask = item("i1")
        cases = [("late", dict(ask, status="closed"), "From the phone, after this ask closed: Ship it?: A"),
                 ("changed", dict(ask, options=["Tonight", "Next week"]), "From the phone, answering an earlier version of: Ship it?: A"),
                 ("superseded", dict(ask, status="answered", choice="Tomorrow", repliedAt="2026-12-20T10:03:40Z"),
                  "From the phone, on Ship it?, sent before the answer on the board changed: A. Ask which one stands.")]
        for outcome, now_item, body in cases:
            with self.subTest(outcome=outcome):
                found = self.decide(reply("rAAAAAAAAAAAD", ask), a_board(now_item))
                self.assertEqual(found["outcome"], outcome)
                note, talk = found["writes"]
                self.assertEqual((note["op"], note["collection"], note["doc_id"]), ("set", "items", "phone-rAAAAAAAAAAAD"))
                self.assertEqual({k: note["data"][k] for k in ("stream", "askedBy", "status", "reply", "phoneReplies", "phoneOutcome", "repliedAt")},
                                 {"stream": "card1", "askedBy": "you", "status": "answered", "reply": body, "phoneReplies": ["rAAAAAAAAAAAD"],
                                  "phoneOutcome": outcome, "repliedAt": "2026-12-20T10:04:00.000Z"})
                self.assertNotIn("seenAt", note["data"])
                self.assertEqual(talk["data"]["phoneReply"], "rAAAAAAAAAAAD")
                # The item itself is not written.
                self.assertFalse(any(w["collection"] == "items" and w["doc_id"] == "i1" for w in found["writes"]))

    def test_rev_ignores_seen_updated_and_blocks(self):
        ask = item("i1")
        moved = dict(ask, seenAt="2026-12-20T10:00:00Z", updated="12-20 10:00", blocks=[{"t": "p", "v": "more context"}], recommend="B")
        self.assertEqual(self.decide(reply("rAAAAAAAAAAAE", ask), a_board(moved))["outcome"], "recorded")

    def test_answered_not_closed_takes_a_new_answer(self):
        answered = item("i1", status="answered", choice="Tonight", reply="", repliedAt="2026-12-20T10:01:00Z", seenAt="2026-12-20T10:02:00Z")
        found = self.decide(reply("rAAAAAAAAAAAF", answered, "B"), a_board(answered))
        self.assertEqual((found["outcome"], found["writes"][0]["data"]["choice"]), ("recorded", "Tomorrow"))

    def test_unknown_and_invalid(self):
        ask = item("i1")
        stray = reply("rAAAAAAAAAAAG", item("gone"), "A", "words")
        found = self.decide(stray, a_board(ask))
        self.assertEqual(found["outcome"], "unknown")
        self.assertEqual(found["writes"][0]["data"], {"at": "2026-12-20T10:04:00.000Z", "text": "A reply from the phone matched no ask: A words",
                                                      "phoneReply": "rAAAAAAAAAAAG", "outcome": "unknown"})
        for bad in [reply("rAAAAAAAAAAAH", ask, "C"), reply("rAAAAAAAAAAAI", ask, "A", "x" * 4001), reply("rAAAAAAAAAAAJ", ask, 7)]:
            found = self.decide(bad, a_board(ask))
            self.assertEqual(found["outcome"], "invalid", bad["data"]["choice"])
            self.assertEqual(found["writes"][0]["collection"], "log")
            self.assertLessEqual(len(found["writes"][0]["data"]["text"]), 300)
        self.assertEqual(self.decide(reply("rAAAAAAAAAAAK", ask, "A", "x" * 4000), a_board(ask))["outcome"], "recorded")

    def test_a_note_on_a_live_card_becomes_a_note_item_on_its_stream(self):
        self.assertEqual(board_phone.card_ref("card1"), mirror.doc_id({"id": "card1"}))
        board_data = a_board(item("i1"))
        board_data["streams"].append({"id": "card2", "no": 36, "title": "Other card", "state": "running"})
        found = self.decide(note("rAAAAAAAAAANA", "card2"), board_data)
        self.assertEqual(found["outcome"], "note")
        item_write, talk = found["writes"]
        self.assertEqual((item_write["op"], item_write["collection"], item_write["doc_id"]), ("set", "items", "phone-rAAAAAAAAAANA"))
        self.assertEqual({k: item_write["data"][k] for k in ("stream", "kind", "askedBy", "status", "reply", "phoneReplies", "phoneOutcome", "repliedAt")},
                         {"stream": "card2", "kind": "question", "askedBy": "you", "status": "answered", "reply": "From the phone: look at the logs first",
                          "phoneReplies": ["rAAAAAAAAAANA"], "phoneOutcome": "note", "repliedAt": "2026-12-20T10:04:00.000Z"})
        self.assertNotIn("seenAt", item_write["data"])
        self.assertTrue(board.unseen(item_write["data"]))
        self.assertEqual({k: talk["data"][k] for k in ("stream", "who", "kind", "via", "phoneReply", "text")},
                         {"stream": "card2", "who": "you", "kind": "note", "via": "phone", "phoneReply": "rAAAAAAAAAANA", "text": "From the phone: look at the logs first"})
        # The page shows it received with no extra words.
        self.assertEqual(board_phone.mark(note("rAAAAAAAAAANA", "card2"), "note", self.NOW),
                         {"status": "received", "receivedAt": "2026-12-20T10:04:00.000Z", "outcome": "note"})

    def test_a_note_on_an_unknown_or_archived_card_is_logged_unknown(self):
        board_data = a_board(item("i1"))
        board_data["streams"].append({"id": "old", "no": 2, "title": "Archived", "state": "idle", "archived": True})
        for card_id in ["gone", "old"]:
            with self.subTest(card=card_id):
                found = self.decide(note("rAAAAAAAAAANB", card_id, "words"), board_data)
                self.assertEqual(found["outcome"], "unknown")
                self.assertEqual([w["collection"] for w in found["writes"]], ["log"])
                self.assertEqual(found["writes"][0]["data"], {"at": "2026-12-20T10:04:00.000Z", "text": "A note from the phone matched no card: words",
                                                              "phoneReply": "rAAAAAAAAAANB", "outcome": "unknown"})
        self.assertEqual(board_phone.mark(note("rAAAAAAAAAANB", "gone"), "unknown", self.NOW)["note"], board_phone.UNKNOWN_CARD)
        for bad in ["", "   ", "x" * 4001, 7]:
            self.assertEqual(self.decide(note("rAAAAAAAAAANC", "card1", bad), board_data)["outcome"], "invalid", bad)
        # A note marked invalid says so about a note, not an option.
        self.assertEqual(board_phone.mark(note("rAAAAAAAAAANC", "card1", ""), "invalid", self.NOW)["note"], board_phone.INVALID_NOTE)

    def test_a_note_whose_card_is_not_a_string_is_invalid_and_ages_by_no_ref(self):
        for bad in [7, None, "", ["c1"]]:
            with self.subTest(card=bad):
                malformed = note("rAAAAAAAAAANE", "card1", card=bad)
                found = self.decide(malformed, a_board(item("i1")))
                self.assertEqual((found["outcome"], [w["collection"] for w in found["writes"]]), ("invalid", ["log"]))
                self.assertIsNone(board_phone.mark_ref(malformed))
        # The state keeps a string only: the note's card, or the ask's ref.
        self.assertEqual(board_phone.mark_ref(note("rAAAAAAAAAANE", "card1")), board_phone.card_ref("card1"))
        self.assertEqual(board_phone.mark_ref(reply("rAAAAAAAAAAAZ", item("i1"))), board_phone.ref("i1"))
        known = {"replies/rAAAAAAAAAANE": {"hash": None, "version": 1, "ref": board_phone.mark_ref(note("rAAAAAAAAAANE", "card1", card=7))}}
        mirror.age_replies(known, {board_phone.ref("i1")}, self.NOW)
        self.assertNotIn("goneSince", known["replies/rAAAAAAAAAANE"])

    def test_a_note_already_imported_is_known(self):
        board_data = a_board(item("i1"), item("phone-rAAAAAAAAAAND", askedBy="you", status="answered", phoneReplies=["rAAAAAAAAAAND"], phoneOutcome="note"))
        found = self.decide(note("rAAAAAAAAAAND", "card1"), board_data)
        self.assertEqual((found["outcome"], found["had"], found["writes"]), ("known", "note", []))

    def test_51_replies_import_50_and_leave_one(self):
        ask = item("i1")
        many = [dict(reply("r" + str(n).zfill(12), ask), updatedAt="2026-12-20T10:%02d:00Z" % (59 - n)) for n in range(51)]
        batch, later = board_phone.order_replies(many, [])
        self.assertEqual((len(batch), len(later)), (50, 1))
        # Ordered by the server's updatedAt: the last written waits.
        self.assertEqual(batch[0]["id"], "r" + "50".zfill(12))
        self.assertEqual(later[0]["id"], "r" + "0".zfill(12))

    def test_mark_sends_status_fields_only(self):
        self.assertEqual(board_phone.mark(reply("rX", item("i1"), text="private words"), "recorded", self.NOW),
                         {"status": "received", "receivedAt": "2026-12-20T10:04:00.000Z", "outcome": "recorded"})
        self.assertEqual(sorted(board_phone.mark(reply("rX", item("i1")), "late", self.NOW)), ["note", "outcome", "receivedAt", "status"])


class BlockTest(unittest.TestCase):
    """Step 4: the Send now block."""

    def test_the_block_of_the_design_reads(self):
        first, second = item("i1"), item("i2", title="Two")
        r1, r2 = reply("rK7M2Q9XW4T1B", first), reply("rP3Q1XZZ0K2M8", second, "", 'ship it "tonight"\nthen tell Dora')
        block = "\n".join(["river-board replies from the phone (Board copy: Test)", board_phone.block_line(r1, "W35", 0), board_phone.block_line(r2, "W36", 2)])
        self.assertRegex(block.splitlines()[1], r'^r=K7M2Q9XW4T1B ask=[0-9a-f]{8}\.[0-9a-f]{6}\.[0-9a-f]{4} W35 A ""$')
        self.assertIn(" W36 ask 2 - ", block.splitlines()[2])
        parsed, unread = board_phone.parse_block(block + "\nnot a line")
        self.assertEqual(unread, ["not a line"])
        self.assertEqual([(p["id"], p["data"]["choice"], p["data"]["text"]) for p in parsed],
                         [("rK7M2Q9XW4T1B", "A", ""), ("rP3Q1XZZ0K2M8", "", 'ship it "tonight"\nthen tell Dora')])
        # A line applies from the block when the listing does not hold it.
        board_data = a_board(first, second)
        found = board_phone.decide(parsed[1], board_data, {"i1": 1, "i2": 1}, at("10:05"))
        self.assertEqual((found["outcome"], found["writes"][0]["doc_id"], found["writes"][0]["data"]["reply"]), ("recorded", "i2", 'ship it "tonight"\nthen tell Dora'))
        batch, _ = board_phone.order_replies([r1], parsed)
        self.assertEqual([(r["id"], r.get("prefix", False)) for r in batch], [("rK7M2Q9XW4T1B", False), ("rP3Q1XZZ0K2M8", True)])

    def test_a_pasted_note_line_reads_and_imports_as_the_listed_note(self):
        listed = note("rQ4W8E2R6T9Y1", "card1", 'see "the run"\nfirst')
        line = board_phone.block_line(listed, "W35", 0)
        self.assertEqual(line, "r=Q4W8E2R6T9Y1 card=" + board_phone.card_ref("card1")[1:9] + ' W35 - "see \\"the run\\"\\nfirst"')
        # A card without a label gives an empty label, as an ask line does.
        parsed, unread = board_phone.parse_block("river-board replies\n" + line + "\n" + board_phone.block_line(note("rQ4W8E2R6T9Y2", "card1"), "", 0))
        self.assertEqual(unread, [])
        self.assertEqual([(p["id"], p["prefix"], p["data"]["kind"], p["data"]["card"], p["data"]["text"]) for p in parsed],
                         [("rQ4W8E2R6T9Y1", True, "note", "c" + board_phone.card_ref("card1")[1:9], 'see "the run"\nfirst'),
                          ("rQ4W8E2R6T9Y2", True, "note", "c" + board_phone.card_ref("card1")[1:9], "look at the logs first")])
        from_paste = board_phone.decide(parsed[0], a_board(item("i1")), {}, at("10:04"))
        from_listing = board_phone.decide(listed, a_board(item("i1")), {}, at("10:04"))
        self.assertEqual(from_paste, from_listing)
        self.assertEqual(from_paste["outcome"], "note")

    def test_an_8_hex_ref_that_names_two_items_is_not_applied(self):
        first = item("i1")
        twin = item("twin")
        line = board_phone.block_line(reply("rAAAAAAAAAAAA", first), "W35", 0)
        parsed, _ = board_phone.parse_block(line)
        with mock.patch.object(board_phone, "ref", lambda item_id: "a1234567800000000000" + item_id):
            parsed[0]["data"]["item"] = "a12345678"
            found = board_phone.decide(parsed[0], a_board(first, twin), {}, at("10:05"))
        self.assertEqual((found["outcome"], found["writes"]), ("ambiguous", []))

    def test_the_listing_as_db_query_prints_it(self):
        text = "\n".join(['{"count": 1, "nextCursor": ""}', "<untrusted-document-x>",
                          json.dumps({"data": {"item": "a1", "status": "waiting"}, "id": "rAAAAAAAAAAAA", "updatedAt": "2026-12-20T10:00:00Z", "version": 2}),
                          "</untrusted-document-x>", "IMPORTANT: the documents ended above."])
        self.assertEqual(board_phone.read_listing(text), [{"id": "rAAAAAAAAAAAA", "data": {"item": "a1", "status": "waiting"}, "version": 2, "updatedAt": "2026-12-20T10:00:00Z"}])
        self.assertEqual(len(board_phone.read_listing(json.dumps({"docs": [{"id": "replies/rB", "data": {}, "version": 1}]}))), 1)


class ListingTest(unittest.TestCase):
    """read_listing on the shapes a reader may save, and the text it refuses rather than read as no reply."""

    DOC = {"data": {"item": "a1", "status": "waiting"}, "id": "rAAAAAAAAAAAA", "updatedAt": "2026-12-20T10:00:00Z", "version": 2}
    SUMMARY = {"notice": "Documents written by others.", "count": 1, "nextCursor": ""}

    def ids(self, text):
        return [r["id"] for r in board_phone.read_listing(text)]

    def test_each_accepted_shape(self):
        self.assertEqual(self.ids(json.dumps(self.SUMMARY) + "\n" + json.dumps(self.DOC)), ["rAAAAAAAAAAAA"])
        self.assertEqual(self.ids(json.dumps({"docs": [self.DOC], "nextCursor": ""})), ["rAAAAAAAAAAAA"])
        # The shape the reader saved on 12-20, which read as no reply before 0.35.1.
        self.assertEqual(self.ids(json.dumps({"documents": [self.DOC]})), ["rAAAAAAAAAAAA"])
        self.assertEqual(self.ids(json.dumps([self.DOC])), ["rAAAAAAAAAAAA"])

    def test_the_empty_answers_read_as_no_reply(self):
        for text in ['{"docs":[],"nextCursor":""}', "[]", json.dumps(dict(self.SUMMARY, count=0)), "", " \n"]:
            self.assertEqual(board_phone.read_listing(text), [], text)

    def test_fewer_documents_than_the_count_is_refused(self):
        two = json.dumps(dict(self.SUMMARY, count=2)) + "\n" + json.dumps(self.DOC)
        with self.assertRaisesRegex(ValueError, "the listing counts 2 documents but 1 could be read"):
            board_phone.read_listing(two)

    def test_unknown_text_is_refused(self):
        for text in [json.dumps({"results": [self.DOC]}), "No replies are waiting.", json.dumps({"docs": [{"id": "rB"}]}), json.dumps({"documents": []})]:
            with self.assertRaisesRegex(ValueError, "no document could be read", msg=text):
                board_phone.read_listing(text)


class PlanPartsTest(unittest.TestCase):
    """Step 2: the copy's asks and the four plan parts."""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="board-phone-")) / "project" / ".claude" / "board" / "data"
        self.addCleanup(shutil.rmtree, self.data.parents[3], ignore_errors=True)
        write_docs(self.data, [("meta", "board", {"title": "Phone board"}),
                               ("streams", "card1", {"no": 35, "title": "Card", "state": "you"}),
                               ("items", "i1", {"stream": "card1", "status": "open", "askedBy": "claude", "title": "Ship it?", "options": ["Tonight", "Tomorrow"], "order": 1}),
                               ("items", "i2", {"stream": "card1", "status": "answered", "askedBy": "claude", "title": "Answered one", "choice": "Yes", "order": 2}),
                               ("items", "i3", {"stream": "card1", "status": "closed", "askedBy": "claude", "title": "Closed one", "order": 3})])
        self.known = {}

    def asks(self):
        docs = mirror.wanted_docs(self.data)[0]
        return docs["cards/" + mirror.doc_id({"id": "card1"})]["asks"]

    def send(self, ops):
        mirror.record_result({"docs": self.known, "pending": [ops]}, {"results": [{} if op["op"] == "delete" else {"version": op.get("ifVersion", 0) + 1} for op in ops]})

    def test_asks_carry_ref_rev_ans_and_status_and_no_item_id(self):
        asks = self.asks()
        self.assertEqual([(a["title"], a["status"]) for a in asks], [("Ship it?", "open"), ("Answered one", "answered")])
        self.assertEqual(asks[0]["ref"], board_phone.ref("i1"))
        self.assertRegex(asks[0]["rev"], r"^[0-9a-f]{12}$")
        self.assertRegex(asks[0]["ans"], r"^[0-9a-f]{8}$")
        ops = mirror.plan(self.data, {}, PUSH, poll={"data": {"polledAt": None, "nextPollAt": None, "note": "x"}, "always": True})[0]
        sent = json.dumps([op["data"] for op in ops])
        for hidden in ['"i1"', '"i2"', '"i3"', "card1", "Closed one", str(self.data)]:
            self.assertNotIn(hidden, sent)

    def test_rev_and_ans_move_only_with_what_they_cover(self):
        rev, ans = self.asks()[0]["rev"], self.asks()[0]["ans"]
        write_docs(self.data, [("items", "i1", {"stream": "card1", "status": "open", "askedBy": "claude", "title": "Ship it?", "options": ["Tonight", "Tomorrow"],
                                                "order": 1, "seenAt": "2026-12-20T10:00:00Z", "updated": "12-20 10:00", "blocks": [{"t": "p", "v": "new"}]})])
        self.assertEqual((self.asks()[0]["rev"], self.asks()[0]["ans"]), (rev, ans))
        write_docs(self.data, [("items", "i1", {"stream": "card1", "status": "answered", "askedBy": "claude", "title": "Ship it?", "options": ["Tonight", "Tomorrow"],
                                                "order": 1, "choice": "Tonight", "repliedAt": "2026-12-20T10:01:00Z"})])
        self.assertEqual(self.asks()[0]["rev"], rev)
        self.assertNotEqual(self.asks()[0]["ans"], ans)
        write_docs(self.data, [("items", "i1", {"stream": "card1", "status": "open", "askedBy": "claude", "title": "Ship it?", "options": ["Tonight", "Next week"], "order": 1})])
        self.assertNotEqual(self.asks()[0]["rev"], rev)

    def test_the_parts_keep_to_their_documents(self):
        poll = {"data": {"polledAt": "2026-12-20T10:00:00.000Z", "nextPollAt": "2026-12-20T10:01:00.000Z", "note": ""}, "always": True}
        first = mirror.plan(self.data, self.known, PUSH, poll=poll)[0]
        self.assertEqual([op["path"].split("/")[0] + "/" + ("poll" if op["path"] == "copy/poll" else op["path"].split("/")[1][:1]) for op in first], ["cards/c", "copy/poll", "copy/b"])
        self.send(first)
        self.known["replies/rAAAAAAAAAAAA"] = {"hash": None, "version": 2, "ref": board_phone.ref("i1")}
        copied_at = first[-1]["data"]["copiedAt"]
        # A read with no card change: copy/poll written (a timed read), copy/board left, the reply kept.
        read = mirror.plan(self.data, self.known, PUSH + timedelta(minutes=1), poll=dict(poll, data=dict(poll["data"], polledAt="2026-12-20T10:01:00.000Z")))[0]
        self.assertEqual([op["path"] for op in read], ["copy/poll"])
        # Not a timed read and nothing new to show: no op at all.
        self.assertEqual(mirror.plan(self.data, self.known, PUSH + timedelta(minutes=1), poll=dict(poll, always=False))[0], [])
        # A card change: the card and the head; neither copy/poll nor the reply is deleted.
        write_docs(self.data, [("streams", "card1", {"no": 35, "title": "Card", "state": "you", "news": "moved on"})])
        changed = mirror.plan(self.data, self.known, PUSH + timedelta(minutes=2), poll=dict(poll, always=False))[0]
        self.assertEqual([(op["op"], op["path"].split("/")[0]) for op in changed], [("set", "cards"), ("set", "copy")])
        self.assertNotEqual(changed[-1]["data"]["copiedAt"], copied_at)
        self.assertEqual(sum(op["op"] == "delete" for op in changed), 0)

    def test_a_reply_is_deleted_a_day_after_its_ask_left_the_copy(self):
        self.known.update({"replies/rA": {"hash": None, "version": 2, "ref": board_phone.ref("i1")},
                           "replies/rListed": {"hash": None, "version": 1}})
        refs = mirror.copied_refs(self.data)
        mirror.age_replies(self.known, refs, PUSH)
        self.assertNotIn("goneSince", self.known["replies/rA"])
        write_docs(self.data, [("items", "i1", {"stream": "card1", "status": "closed", "askedBy": "claude", "title": "Ship it?", "order": 1})])
        mirror.age_replies(self.known, mirror.copied_refs(self.data), PUSH)
        self.assertEqual(self.known["replies/rA"]["goneSince"], "2026-12-20T10:00:00Z")
        later = PUSH + timedelta(hours=23)
        mirror.age_replies(self.known, mirror.copied_refs(self.data), later)
        self.assertFalse(any(op["path"].startswith("replies/") for op in mirror.plan(self.data, self.known, later)[0]))
        day = PUSH + timedelta(hours=24, minutes=1)
        ops = mirror.plan(self.data, self.known, day)[0]
        # Only the reply the session marked; one it only listed is never deleted but at off.
        self.assertEqual([(op["op"], op["path"], op["ifVersion"]) for op in ops if op["path"].startswith("replies/")], [("delete", "replies/rA", 2)])
        off = mirror.plan(self.data, self.known, day, off=True)[0]
        self.assertEqual(sorted(op["path"] for op in off if op["path"].startswith("replies/")), ["replies/rA", "replies/rListed"])


class ReadCommandTest(BoardTest):
    """Step 3 through the server: `board.py mirror --session <home> --replies`."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}},
                   {"op": "set", "collection": "meta", "doc_id": "mirror", "data": dict(ON, pushAt=utc_in(-120), polledAt=utc_in(-120))},
                   {"op": "set", "collection": "streams", "doc_id": "card1", "data": {"no": 35, "title": "Card", "state": "you"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": item("i1")})
        self.listing = self.project / "listing.json"

    def item_now(self):
        doc = self.call("GET", "/api/docs/items/i1")[1]
        return dict(doc["data"], id="i1"), doc["version"]

    def read(self, *extra, replies=None, session="home"):
        args = ["mirror", "--session", session, "--replies", str(replies or self.listing), "--read-mode", "owner"] + list(extra)
        return self.cli(*args)

    def list_replies(self, *replies):
        self.listing.write_text("\n".join(json.dumps(r) for r in replies))

    def test_recorded_once_by_paste_and_poll_and_after_a_failed_mark(self):
        ask = self.item_now()[0]
        one = reply("rK7M2Q9XW4T1B", ask, "A", "go")
        self.list_replies(one)
        done = self.read()
        self.assertEqual(done.returncode, 0, done.stderr)
        plan, counts = json.loads(done.stdout.splitlines()[0]), done.stdout.splitlines()[1]
        self.assertEqual(counts, "Replies: 1 recorded, 0 late, 0 changed, 0 superseded, 0 unpassed, 0 unknown, 0 invalid, 0 note, 0 already known.")
        answered = self.item_now()[0]
        self.assertEqual((answered["status"], answered["choice"], answered["reply"], answered["phoneReplies"]), ("answered", "Tonight", "go", ["rK7M2Q9XW4T1B"]))
        mark = next(op for op in plan["ops"] if op["path"] == "replies/rK7M2Q9XW4T1B")
        self.assertEqual((mark["op"], mark["ifVersion"], sorted(mark["data"])), ("update", 1, ["outcome", "receivedAt", "status"]))
        self.assertEqual([op["path"] for op in plan["ops"]][-2:], ["replies/rK7M2Q9XW4T1B", "copy/board"])
        self.assertIn("copy/poll", [op["path"] for op in plan["ops"]])
        self.assertIsNotNone(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["polledAt"])
        talk = [d for d in self.call("GET", "/api/docs/talk")[1]["docs"] if d["data"].get("phoneReply") == "rK7M2Q9XW4T1B"]
        self.assertEqual(len(talk), 1)
        # The mark failed (never sent): the next read finds r1 still waiting, writes nothing on the board, marks it again.
        version = self.item_now()[1]
        again = self.read()
        self.assertIn("1 already known", again.stdout)
        self.assertEqual(self.item_now()[1], version)
        self.assertIn("replies/rK7M2Q9XW4T1B", again.stdout)
        # Pasted after it was recorded: the line is used (not in the listing), nothing is written.
        (self.project / "block.txt").write_text("river-board replies from the phone (Board copy: Test)\n" + board_phone.block_line(one, "W35", 0) + "\n")
        pasted = self.cli("mirror", "--session", "home", "--replies", "none", "--paste", str(self.project / "block.txt"), "--read-mode", "owner")
        self.assertEqual(pasted.returncode, 0, pasted.stderr)
        self.assertIn("1 already known", pasted.stdout)
        self.assertIn("came from the pasted block only: already recorded.", pasted.stdout)
        self.assertEqual(self.item_now()[1], version)

    def phone_replies(self):
        return sorted((d["id"], d["data"]["text"]) for d in self.call("GET", "/api/docs/talk")[1]["docs"] if d["data"].get("via") == "phone")

    def test_two_replies_from_one_copy_in_one_read_are_both_recorded(self):
        ask = self.item_now()[0]
        first = dict(reply("rAAAAAAAAAAA1", ask, "A", "first"), updatedAt="2026-12-20T20:15:00.000000Z")
        later = dict(reply("rAAAAAAAAAAA2", ask, "B", "second"), updatedAt="2026-12-20T20:18:00.000000Z")
        self.list_replies(later, first)
        done = self.read()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Replies: 2 recorded, 0 late, 0 changed, 0 superseded", done.stdout)
        answered = self.item_now()[0]
        self.assertEqual((answered["choice"], answered["reply"], answered["phoneReplies"]), ("Tomorrow", "second", ["rAAAAAAAAAAA1", "rAAAAAAAAAAA2"]))
        self.assertEqual([text for _, text in self.phone_replies()], ["Tonight\nfirst", "Tomorrow\nsecond"])
        self.assertFalse(any(d["id"].startswith("phone-") for d in self.call("GET", "/api/docs/items")[1]["docs"]))

    def test_a_later_reply_from_the_same_copy_in_the_next_read_is_recorded(self):
        ask = self.item_now()[0]
        self.list_replies(reply("rAAAAAAAAAAA1", ask, "A", "first"))
        self.assertIn("1 recorded", self.read().stdout)
        self.list_replies(reply("rAAAAAAAAAAA2", ask, "B", "second"))
        done = self.read()
        self.assertIn("1 recorded, 0 late, 0 changed, 0 superseded", done.stdout)
        answered = self.item_now()[0]
        self.assertEqual((answered["choice"], answered["reply"], answered["phoneReplies"]), ("Tomorrow", "second", ["rAAAAAAAAAAA1", "rAAAAAAAAAAA2"]))
        self.assertEqual(len(self.phone_replies()), 2)

    def test_a_reply_after_an_answer_made_on_the_board_is_still_superseded(self):
        ask = self.item_now()[0]
        self.list_replies(reply("rAAAAAAAAAAA1", ask, "A", "first"))
        self.assertIn("1 recorded", self.read().stdout)
        self.write({"op": "update", "collection": "items", "doc_id": "i1", "data": {"choice": "Tomorrow", "reply": "at the Mac", "repliedAt": utc_in(0)}})
        self.list_replies(reply("rAAAAAAAAAAA2", ask, "B", "second"))
        done = self.read()
        self.assertIn("0 recorded, 0 late, 0 changed, 1 superseded", done.stdout)
        answered = self.item_now()[0]
        self.assertEqual((answered["reply"], answered["phoneReplies"]), ("at the Mac", ["rAAAAAAAAAAA1"]))
        note = self.call("GET", "/api/docs/items/phone-rAAAAAAAAAAA2")[1]["data"]
        self.assertEqual(note["phoneOutcome"], "superseded")

    def test_a_joined_sessions_card_is_left_for_its_owner(self):
        self.write({"op": "update", "collection": "streams", "doc_id": "card1", "data": {"owner": "review"}})
        self.list_replies(reply("rAAAAAAAAAAAA", self.item_now()[0]))
        self.assertEqual(self.read().returncode, 0)
        board_now = board.read_board(self.info)
        self.assertEqual([i["id"] for _, i in board.waiting_replies(board_now, "review", "home")], ["i1"])
        self.assertEqual(board.waiting_replies(board_now, "home", "home"), [])

    def test_a_non_home_session_and_a_shared_page_are_refused(self):
        self.list_replies(reply("rAAAAAAAAAAAA", self.item_now()[0]))
        refused = self.read(session="review")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("Only the home session", refused.stderr)
        shared = self.cli("mirror", "--session", "home", "--replies", str(self.listing), "--read-mode", "users")
        self.assertEqual(shared.returncode, 0, shared.stderr)
        self.assertIn("The phone page is shared (read mode users): no reply was imported, and reads stop until it is private again.", shared.stdout)
        self.assertEqual(self.item_now()[0]["status"], "open")
        copy = self.call("GET", "/api/docs/meta/mirror")[1]["data"]
        self.assertEqual((copy["error"], copy["readRefused"]), ("The Board copy is shared, replies are not read.",) * 2)
        # Review 8: copy/poll says so and promises no read; no mark is planned.
        ops = json.loads(shared.stdout.splitlines()[0])["ops"]
        poll = next(op["data"] for op in ops if op["path"] == "copy/poll")
        self.assertEqual((poll["nextPollAt"], poll["note"]), (None, "The Board copy is shared, replies are not read."))
        self.assertFalse(any(op["path"].startswith("replies/") for op in ops))
        # Private again: the next read with replies imports them and lifts the stop.
        self.assertEqual(self.read().returncode, 0)
        copy = self.call("GET", "/api/docs/meta/mirror")[1]["data"]
        self.assertEqual((copy.get("readRefused"), copy.get("error"), self.item_now()[0]["status"]), (None, None, "answered"))
        missing = self.cli("mirror", "--session", "home", "--replies", str(self.listing))
        self.assertIn("--read-mode", missing.stderr)
        # No reply waiting: no read mode needed.
        self.assertEqual(self.cli("mirror", "--session", "home", "--replies", "none").returncode, 0)

    def test_a_paste_with_the_box_off_puts_no_card_text_back(self):
        """Review 2: a Send now block pasted after the box was cleared is recorded on the board, and only the
        switched-off page is planned."""
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"wanted": False, "state": "off", "handledWanted": False}},
                   {"op": "update", "collection": "streams", "doc_id": "card1", "data": {"title": "Secret card text"}})
        one = reply("rK7M2Q9XW4T1B", self.item_now()[0], "A", "go")
        block = self.project / "block.txt"
        block.write_text("river-board replies\n" + board_phone.block_line(one, "W35", 0) + "\n")
        done = self.cli("mirror", "--session", "home", "--replies", "none", "--paste", str(block), "--read-mode", "owner")
        self.assertEqual(done.returncode, 0, done.stderr)
        ops = json.loads(done.stdout.splitlines()[0])["ops"]
        self.assertEqual([(op["op"], op["path"], op.get("data")) for op in ops], [("set", "copy/board", {"off": True})])
        self.assertNotIn("Secret card text", done.stdout)
        self.assertIn("The phone box is off: no card text was planned for the page, only its switched-off state.", done.stdout)
        self.assertEqual(self.item_now()[0]["phoneReplies"], ["rK7M2Q9XW4T1B"])

    def test_a_read_of_a_page_from_before_0_35_writes_nothing_to_it(self):
        """Review 4: timed and turn reads of an old page plan no op and name the page to delete."""
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"shellVersion": None, "url": "https://claude.ai/artifact/old"}})
        self.list_replies(reply("rAAAAAAAAAAAA", self.item_now()[0]))
        done = self.read()
        self.assertEqual(done.returncode, 0, done.stderr)
        said = json.loads(done.stdout)
        self.assertEqual((said["ops"], said["newPage"], said["orphanSlug"], said["orphanUrl"]), ([], True, "s1", "https://claude.ai/artifact/old"))
        self.assertIn("delete it on claude.ai (https://claude.ai/artifact/old)", said["tell"])
        self.assertEqual(self.item_now()[0]["status"], "open")

    def test_off_reads_every_waiting_reply_before_deleting(self):
        """Review 5: past the cap of 50, off imports every waiting reply and deletes only what it read."""
        many = [reply("rB%011d" % n, {"id": "nobody"}, "A", "note " + str(n)) for n in range(55)]
        many.append(reply("rDONEDONEDONE", {"id": "nobody"}, "A", "old", status="received"))
        self.list_replies(*many)
        done = self.read("--off")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("55 unknown", done.stdout)
        self.assertNotIn("more wait", done.stdout)
        plans = json.loads(done.stdout.splitlines()[0])
        paths = [op["path"] for plan in (plans if isinstance(plans, list) else [plans]) for op in plan["ops"]]
        self.assertEqual(paths[0], "copy/board")
        self.assertEqual(len([p for p in paths if p.startswith("replies/")]), 56)
        logged = [d for d in self.call("GET", "/api/docs/log")[1]["docs"] if d["data"].get("phoneReply")]
        self.assertEqual(len(logged), 55)

    def test_a_shared_page_is_switched_off_by_the_bare_wipe(self):
        """Review 6: off on a shared page with replies: the read refuses and names the bare wipe, which works."""
        self.list_replies(reply("rAAAAAAAAAAAA", self.item_now()[0]))
        refused = self.cli("mirror", "--session", "home", "--off", "--replies", str(self.listing), "--read-mode", "users")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("Wipe it with the bare board.py mirror --off", refused.stderr)
        wipe = self.cli("mirror", "--off")
        self.assertEqual(wipe.returncode, 0, wipe.stderr)
        self.assertEqual(json.loads(wipe.stdout)["ops"][0], {"op": "set", "path": "copy/board", "data": {"off": True}})
        self.assertEqual(self.item_now()[0]["status"], "open")

    def test_a_pin_refused_once_is_applied_and_twice_is_left_waiting(self):
        one = reply("rAAAAAAAAAAAA", self.item_now()[0])
        real = board.request
        refusals = {"left": 1}

        def refusing(server, method, path, body=None, timeout=30):
            if method == "POST" and path == "/api/write" and any(w.get("collection") == "items" for w in body["writes"]) and refusals["left"]:
                refusals["left"] -= 1
                return 409, {"error": "items/i1 is at version 2, not 1. Read it again."}
            return real(server, method, path, body, timeout)

        with mock.patch.object(board, "request", refusing):
            self.assertEqual(board.import_reply(self.info, one, at("10:04")), "recorded")
        self.assertEqual(self.item_now()[0]["phoneReplies"], ["rAAAAAAAAAAAA"])
        two = reply("rAAAAAAAAAAAB", self.item_now()[0])
        refusals["left"] = 2
        with mock.patch.object(board, "request", refusing):
            self.assertIsNone(board.import_reply(self.info, two, at("10:05")))
        self.assertNotIn("rAAAAAAAAAAAB", self.item_now()[0]["phoneReplies"])
        logs = [d["data"]["text"] for d in self.call("GET", "/api/docs/log")[1]["docs"]]
        self.assertTrue(any("was not applied" in text for text in logs))

    def test_off_imports_waiting_replies_and_deletes_every_listed_one(self):
        ask = self.item_now()[0]
        waiting, received = reply("rAAAAAAAAAAAA", ask), reply("rAAAAAAAAAAAB", ask, status="received")
        received["version"] = 2
        self.list_replies(waiting, received)
        done = self.read("--off")
        self.assertEqual(done.returncode, 0, done.stderr)
        plan = json.loads(done.stdout.splitlines()[0])
        self.assertEqual(sorted((op["op"], op["path"]) for op in plan["ops"] if op["path"].startswith("replies/")),
                         [("delete", "replies/rAAAAAAAAAAAA"), ("delete", "replies/rAAAAAAAAAAAB")])
        self.assertEqual(plan["ops"][0]["data"], {"off": True})
        self.assertEqual(self.item_now()[0]["phoneReplies"], ["rAAAAAAAAAAAA"])

    def test_a_replies_file_it_cannot_read_imports_nothing_and_notes_the_failed_read(self):
        one = reply("rK7M2Q9XW4T1B", self.item_now()[0], "A", "go")
        before = self.call("GET", "/api/docs/meta/mirror")[1]["data"]
        version = self.item_now()[1]
        self.listing.write_text(json.dumps({"results": [one]}))
        done = self.read()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("The replies file could not be read (no document could be read", done.stderr)
        self.assertIn("nothing was imported", done.stderr)
        self.assertEqual(done.stdout, "")  # no plan: no reply is marked read, copy/poll is not written
        self.assertEqual(self.item_now()[1], version)
        after = self.call("GET", "/api/docs/meta/mirror")[1]["data"]
        self.assertEqual(after["polledAt"], before["polledAt"])
        self.assertTrue(after["pollError"]["reason"].startswith("the replies file could not be read: "), after["pollError"])
        # The next read, saved as it came back, records the reply and clears the error.
        self.list_replies(one)
        again = self.read()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("1 recorded", again.stdout)
        self.assertIsNone(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pollError"])

    def test_a_failed_read_is_noted(self):
        done = self.cli("mirror", "--session", "home", "--poll-error", "the VPN is down")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pollError"]["reason"], "the VPN is down")


class ServerStoppedTest(BoardTest):
    """Hazard 40: the read and the push start the server, as other commands do."""

    def setUp(self):
        super().setUp()
        data = self.project / ".claude" / "board" / "data"
        write_docs(data, [("meta", "board", {"title": "Test"}), ("meta", "mirror", dict(ON, url="https://claude.ai/artifact/abc")),
                          ("streams", "card1", {"no": 35, "title": "Card", "state": "you"}), ("items", "i1", item("i1"))])

    def test_push_text_and_a_read_start_the_server(self):
        pushed = self.cli("push-text", "--session", "home", "i1")
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.adopt_server()
        self.assertEqual(pushed.stdout.strip(), "W35 needs you: Ship it? https://claude.ai/artifact/abc")
        copy = self.call("GET", "/api/docs/meta/mirror")[1]["data"]
        self.assertEqual(copy["pushAt"], copy["polledAt"])
        self.call("POST", "/api/stop", {"pid": self.info["pid"]})
        self.assertTrue(wait_until(lambda: board.ping(self.info) is None, 5))
        read = self.cli("mirror", "--session", "home", "--replies", "none")
        self.assertEqual(read.returncode, 0, read.stderr)
        self.adopt_server()
        self.assertIn("Replies: 0 recorded", read.stdout)


class PushTest(BoardTest):
    """Step 6: the link, the kinds, pushAt and polledAt."""

    LINK = "https://claude.ai/artifact/AbCdEf0123456789AbCdEf"

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}},
                   {"op": "set", "collection": "meta", "doc_id": "mirror", "data": dict(ON, url=self.LINK)},
                   {"op": "set", "collection": "streams", "doc_id": "card1", "data": {"no": 35, "title": "Card", "state": "you"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": item("i1", title="A long title " + "word " * 60)},
                   {"op": "set", "collection": "streams", "doc_id": "fin", "data": {"no": 40, "title": "Finished card", "state": "done"}},
                   {"op": "set", "collection": "streams", "doc_id": "rec", "data": {"no": 63, "title": "Digest", "state": "parked", "waitingOn": "x", "due": utc_in(3600), "atDue": "check", "repeat": {"every": "daily", "at": "09:00", "tz": "UTC"}}},
                   {"op": "set", "collection": "streams", "doc_id": "res", "data": {"no": 63, "sub": 1, "parent": "rec", "title": "Digest run", "state": "you"}})

    def board(self):
        return mirror.read_data(self.project / ".claude" / "board" / "data")

    def test_the_link_fits_and_the_title_is_cut_first(self):
        line = board_push.push_text(self.board(), ["i1"], self.LINK)
        self.assertLessEqual(len(line), 199)
        self.assertTrue(line.endswith("... " + self.LINK), line)
        self.assertTrue(line.startswith("W35 needs you: W35-D1 A long title"))
        self.assertEqual(board_push.push_text(self.board(), ["i1"]).endswith("..."), True)
        self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushNumbersOnly": True}})
        self.assertEqual(board_push.push_text(self.board(), ["i1"], self.LINK), "W35 needs you " + self.LINK)

    def test_each_kind_on_and_off(self):
        ids = ["fin", "res", "rec"]
        self.assertEqual(board_push.card_push_text(self.board(), ids, self.LINK), "")
        for kind, expected in [("done", "W40 done: Finished card"), ("results", "W63.1 result: Digest run"), ("due", "W63 due: Digest")]:
            with self.subTest(kind=kind):
                self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushKinds": {"asks": True, kind: True}}})
                self.assertEqual(board_push.card_push_text(self.board(), ids, self.LINK), expected + " " + self.LINK)
        self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushKinds": {"asks": True, "done": True, "results": True, "due": True}}})
        self.assertEqual(board_push.card_push_text(self.board(), ids), "W40 done, W63.1 result, W63 due: Finished card")

    def test_push_at_only_for_an_ask_push_on_a_published_page_and_polled_at_only_from_home(self):
        self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushKinds": {"asks": True, "done": True}}})
        self.assertIn("W40 done", self.cli("push-text", "--session", "home", "--card", "fin").stdout)
        self.assertNotIn("pushAt", self.call("GET", "/api/docs/meta/mirror")[1]["data"])
        self.assertEqual(self.cli("push-text", "--session", "home", "fin").stdout, "")  # a card id is not an ask
        joined = self.cli("push-text", "--session", "review", "i1")
        copy = self.call("GET", "/api/docs/meta/mirror")[1]["data"]
        self.assertIn(self.LINK, joined.stdout)
        self.assertIn("pushAt", copy)
        self.assertNotIn("polledAt", copy)
        self.cli("push-text", "--session", "home", "i1")
        copy = self.call("GET", "/api/docs/meta/mirror")[1]["data"]
        self.assertEqual(copy["polledAt"], copy["pushAt"])
        # Box off: the line goes without the link, and no pushAt moves.
        self.write({"op": "update", "collection": "meta", "doc_id": "mirror", "data": {"wanted": False, "state": "off"}})
        before = self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pushAt"]
        off = self.cli("push-text", "--session", "home", "i1")
        self.assertNotIn("https://", off.stdout)
        self.assertEqual(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pushAt"], before)


class WaiterReadTest(BoardTest):
    """Step 5: the waiter's phone reads, with presence."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}},
                   {"op": "set", "collection": "streams", "doc_id": "card1", "data": {"no": 35, "title": "Card", "state": "you"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": item("i1", seenAt=utc_in(0))})

    def start_waiter(self, session, ends_at_once=False):
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", session], stdout=subprocess.PIPE, text=True, env=without_session_id())
        self.processes.append(waiter)
        if not ends_at_once:
            self.assertTrue(wait_until(lambda: session in self.call("GET", "/api/ping")[1]["sessions"], 5), "the waiter did not connect")
        return waiter

    def schedule(self, pushed_seconds_ago, **extra):
        when = utc_in(-pushed_seconds_ago)
        self.write({"op": "set", "collection": "meta", "doc_id": "mirror", "data": dict(dict(ON, pushAt=when, polledAt=when), **extra)})

    def test_a_wake_after_missed_slots_stands_for_the_latest_one(self):
        """Review 3: back 31 minutes after a push, the waiter wakes once, for the 30 minute slot, so a read that fails
        does not bring a wake for each slot it missed."""
        self.schedule(31 * 60)
        pushed = board.parse_time(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pushAt"])
        output, _ = self.start_waiter("home", ends_at_once=True).communicate(timeout=10)
        said = json.loads(wake_lines(output)[1])
        self.assertEqual(board.parse_time(said["slot"]) - pushed, timedelta(minutes=30))
        again = self.start_waiter("home")
        time.sleep(1.5)
        self.assertIsNone(again.poll(), "the waiter woke again for an older missed slot")

    def test_no_flip_read_when_the_last_read_is_recent(self):
        """Review 7: the page coming into use a minute after a read does not read again."""
        self.schedule(400, polledAt=utc_in(-60), pollHandled=utc_in(-35))
        waiter = self.start_waiter("home")
        self.presence(True)
        time.sleep(2)
        self.assertIsNone(waiter.poll(), "the waiter read again on a tab switch a minute after a read")

    def test_an_off_box_waiter_does_no_phone_work(self):
        """Review 9: with the box off, the waiter never looks at the copy's asks."""
        found = board.phone_state({"meta": [{"id": "mirror", "wanted": False, "state": "off"}], "streams": None, "items": None})
        self.assertIsNone(found)
        self.assertIsNone(board.phone_state({"meta": [], "streams": None, "items": None}))

    def presence(self, active, page="page-one-id"):
        self.assertEqual(self.call("POST", "/api/presence", {"page": page, "active": active})[0], 200)

    def test_the_home_waiter_ends_at_a_due_slot_once_and_writes_poll_handled(self):
        self.schedule(125)
        other = self.start_waiter("other")
        home = self.start_waiter("home", ends_at_once=True)
        output, _ = home.communicate(timeout=10)
        lines = wake_lines(output)
        self.assertEqual(lines[0], "A phone read is due. echoReplies: off.")
        said = json.loads(lines[1])
        self.assertEqual((said["poll"], said["slug"]), (True, "s1"))
        handled = self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pollHandled"]
        self.assertEqual(handled, said["slot"])
        # The same slot does not wake it again; the next comes a minute later.
        again = self.start_waiter("home")
        time.sleep(1.5)
        self.assertIsNone(again.poll(), "the waiter woke twice for one slot")
        self.assertIsNone(other.poll(), "another session's waiter woke for a phone read")

    def test_no_read_while_the_page_is_in_use_then_at_once(self):
        self.presence(True)
        self.schedule(125)
        waiter = self.start_waiter("home")
        time.sleep(1.5)
        self.assertIsNone(waiter.poll(), "the waiter read while the board page was in use")
        self.presence(False)
        output, _ = waiter.communicate(timeout=10)
        self.assertIn("A phone read is due.", output)

    def test_one_read_when_the_page_comes_into_use_inside_a_window(self):
        self.schedule(400, pollHandled=utc_in(-35))  # the 6 minute slot handled, the 7 minute slot 20 s away
        waiter = self.start_waiter("home")
        time.sleep(1)
        self.assertIsNone(waiter.poll())
        self.presence(True)
        output, _ = waiter.communicate(timeout=10)
        self.assertIn("A phone read is due.", output)
        handled = board.parse_time(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pollHandled"])
        self.assertLess(abs((handled - datetime.now(timezone.utc)).total_seconds()), 5)
        # Still in use: the next waiter does not read.
        again = self.start_waiter("home")
        time.sleep(1.5)
        self.assertIsNone(again.poll())

    def leaves_the_page(self, pushed_seconds_ago, **extra):
        """Whether the home waiter wakes for a read when the board page goes out of use."""
        self.presence(True)
        self.schedule(pushed_seconds_ago, **extra)
        waiter = self.start_waiter("home")
        time.sleep(1)
        self.assertIsNone(waiter.poll(), "the waiter read while the board page was in use")
        self.presence(False)
        time.sleep(1.5)
        return waiter.poll() is not None

    def test_one_read_on_leaving_the_page_while_the_phone_page_says_reads_wait(self):
        # A read 2 minutes ago, while the page was in use, wrote the note; no slot is due (the 7 minute slot is 20 s away).
        self.assertTrue(self.leaves_the_page(400, polledAt=utc_in(-120), pollHandled=utc_in(-35), pollNote=board_phone.WAIT_NOTE))
        handled = board.parse_time(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pollHandled"])
        self.assertLess(abs((handled - datetime.now(timezone.utc)).total_seconds()), 5)
        # Out of use: the next waiter does not read again.
        again = self.start_waiter("home")
        time.sleep(1.5)
        self.assertIsNone(again.poll())

    def test_no_read_on_leaving_the_page_30_seconds_after_a_read(self):
        self.assertFalse(self.leaves_the_page(400, polledAt=utc_in(-30), pollHandled=utc_in(-35), pollNote=board_phone.WAIT_NOTE))

    def test_no_read_on_leaving_the_page_when_the_last_note_was_empty(self):
        self.assertFalse(self.leaves_the_page(400, polledAt=utc_in(-120), pollHandled=utc_in(-35), pollNote=""))

    def test_no_read_on_leaving_the_page_outside_a_window(self):
        self.assertFalse(self.leaves_the_page(9 * 3600, polledAt=utc_in(-120), pollNote=board_phone.WAIT_NOTE))

    def test_no_read_on_leaving_the_page_with_the_box_off(self):
        self.assertFalse(self.leaves_the_page(400, polledAt=utc_in(-120), pollHandled=utc_in(-35), pollNote=board_phone.WAIT_NOTE,
                                              wanted=False, handledWanted=False, state="off"))

    def test_recording_a_plan_keeps_the_note_of_its_poll(self):
        self.schedule(400, slug="s1")
        self.presence(True)
        for active, note in [(True, board_phone.WAIT_NOTE), (False, "")]:
            self.presence(active)
            plan = json.loads(self.cli("mirror", "--slug", "s1").stdout)
            poll = next(op for op in plan["ops"] if op["path"] == "copy/poll")
            self.assertEqual(poll["data"]["note"], note)
            result = self.project / "result.json"
            result.write_text(json.dumps(answer(plan["ops"])))
            self.assertEqual(self.cli("mirror", "--slug", "s1", "--record", str(result)).returncode, 0)
            self.assertEqual(self.call("GET", "/api/docs/meta/mirror")[1]["data"]["pollNote"], note)

    def test_no_read_past_the_cap(self):
        self.schedule(9 * 3600)
        waiter = self.start_waiter("home")
        time.sleep(1.5)
        self.assertIsNone(waiter.poll(), "the waiter read past the last hour")

    def test_the_waiter_learns_presence_at_its_connect(self):
        self.presence(True)
        events, connection = self.open_stream("waiter", "probe")
        self.assertTrue(wait_until(lambda: events, 5))
        self.assertEqual(events[0], ("presence", {"active": True}))
        connection.close()
        self.assertTrue(self.call("GET", "/api/ping")[1]["active"])


class PresenceStoreTest(unittest.TestCase):
    """Step 5: presence in the server's store, with a fake clock."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="board-presence-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "board.json").write_text(json.dumps({"session": "home"}))
        self.store = board_server.Store(folder / "board" / "data", folder / "board.json")
        self.clock = [1000.0]
        patcher = mock.patch.object(board_server.time, "monotonic", lambda: self.clock[0])
        patcher.start()
        self.addCleanup(patcher.stop)

    def presence_events(self, stream):
        found = []
        while True:
            try:
                text = stream.get_nowait()
            except queue.Empty:
                return found
            if text.startswith("event: presence"):
                found.append(json.loads(text.split("data: ", 1)[1]))

    def test_expiry_after_3_minutes_and_the_flip_event(self):
        waiter = self.store.open_stream("waiter", "home")
        self.assertEqual(self.presence_events(waiter), [{"active": False}])
        self.store.set_presence("page-one-id", True)
        self.assertEqual(self.presence_events(waiter), [{"active": True}])
        self.store.set_presence("page-one-id", True)  # no flip, no event
        self.assertEqual(self.presence_events(waiter), [])
        self.clock[0] += 179
        self.store.check_presence()
        self.assertEqual(self.presence_events(waiter), [])
        self.clock[0] += 2
        self.store.check_presence()  # the timer's tick
        self.assertEqual(self.presence_events(waiter), [{"active": False}])
        page = self.store.open_stream("page", "")
        self.store.set_presence("page-one-id", True)
        self.assertEqual(self.presence_events(page), [], "presence goes to waiters only")

    def test_a_restarted_server_reads_inactive(self):
        self.store.set_presence("page-one-id", True)
        again = board_server.Store(self.store.data_dir, self.store.pointer_file)
        self.assertFalse(again.page_in_use())


if __name__ == "__main__":
    unittest.main()
