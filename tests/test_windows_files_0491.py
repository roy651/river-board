"""Tests of the team's files on Windows, where a file cannot be swapped or opened while another thread or process has it open
(0.49.1): the swap and the read are tried again, a file that cannot be read is never taken for a missing one, a local failure has
its own words, and a hub event that failed on a file is tried once more. Windows is stood in for: board_platform.windows says yes,
and os.replace or Path.read_text fails a number of times. A file really held open on Windows is not tried here.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_windows_files_0491.py
"""

import contextlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_team
from test_board import CHROME, SKILL
from test_hub import wait_until
from test_layout_0380 import card, probe_in_frame

sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_platform  # noqa: E402
import board_server  # noqa: E402
import board_team  # noqa: E402
import board_updates  # noqa: E402

TEAM = {"hub": "http://127.0.0.1:9", "token": "t", "memberId": "alice", "name": "Alice", "role": "member"}
STATE = {"lastSeq": 3, "visibility": "private", "sharing": {"answer": "new-only", "at": "2026-12-01T10:00:00Z"}, "ask": None, "joining": False}
BOB = {"id": "bob", "name": "Bob"}
ALWAYS = 10 ** 6
WORDS = "a file of the board could not be written or read: "


@contextlib.contextmanager
def on_windows():
    with mock.patch.object(board_platform, "windows", lambda: True), mock.patch.object(board_platform, "REPLACE_PAUSE", 0):
        yield


@contextlib.contextmanager
def swaps_refused(name, fails):
    """os.replace onto a file of this name is refused while `fails`, called with the number of the try, says so."""
    real, tries = os.replace, []

    def replace(source, target):
        if Path(target).name == name:
            tries.append(target)
            if fails(len(tries)):
                raise PermissionError(13, "Access is denied", str(source), None, str(target))
        real(source, target)
    with mock.patch.object(os, "replace", replace):
        yield tries


@contextlib.contextmanager
def reads_refused(name, times):
    """The first `times` reads of a file of this name are refused."""
    real, tries = Path.read_text, []

    def read_text(path, *args, **kwargs):
        if path.name == name:
            tries.append(path)
            if len(tries) <= times:
                raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **kwargs)
    with mock.patch.object(Path, "read_text", read_text):
        yield tries


def stream_of(events):
    """A connection to a hub whose stream gives these events, then ends."""
    lines = iter([line for event in events for line in (("id: " + str(event["seq"]) + "\n").encode(), ("data: " + json.dumps(event) + "\n").encode(), b"\n")])
    return lambda hub, timeout: mock.Mock(getresponse=lambda: mock.Mock(status=200, fp=mock.Mock(readline=lambda: next(lines, b""))))


class Enough(BaseException):
    """Ends one of the link's endless loops."""


class PlatformTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="windows-files-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.file = self.folder / "a.json"
        self.file.write_text("{}")

    def test_a_read_is_tried_again_on_windows(self):
        with on_windows(), reads_refused("a.json", 3) as tries:
            self.assertEqual(board_platform.read_text(self.file), "{}")
        self.assertEqual(len(tries), 4)

    def test_a_read_that_stays_refused_raises(self):
        with on_windows(), reads_refused("a.json", ALWAYS) as tries, self.assertRaises(PermissionError):
            board_platform.read_text(self.file)
        self.assertEqual(len(tries), board_platform.REPLACE_TRIES)

    def test_a_missing_file_is_not_waited_for(self):
        with on_windows(), reads_refused("missing.json", 0) as tries, self.assertRaises(FileNotFoundError):
            board_platform.read_text(self.folder / "missing.json")
        self.assertEqual(len(tries), 1)

    def test_the_other_swaps_try_again_too(self):
        with on_windows(), swaps_refused("a.json", lambda n: n <= 2):
            board.replace_file(self.file, b"[]")
        self.assertEqual(self.file.read_text(), "[]")
        with on_windows(), mock.patch.object(board_updates, "folder", lambda: self.folder), swaps_refused(board_updates.CACHE_FILE, lambda n: n <= 2):
            board_updates.keep("base", {"version": "9.9.9"})
        self.assertEqual(json.loads((self.folder / board_updates.CACHE_FILE).read_text()), {"base": {"version": "9.9.9"}})


class LinkCase(unittest.TestCase):
    """The link of Alice's board with a real store and no hub."""

    def setUp(self):
        self.board_dir = Path(tempfile.mkdtemp(prefix="windows-files-"))
        self.addCleanup(shutil.rmtree, self.board_dir, ignore_errors=True)
        self.write("team.json", TEAM)
        self.write("team_state.json", STATE)
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.link = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w12", "data": {"no": 12, "title": "Release", "state": "running"}}])
        retry = mock.patch.object(board_team, "EVENT_RETRY_SECONDS", 0)
        retry.start()
        self.addCleanup(retry.stop)

    def write(self, name, data):
        (self.board_dir / name).write_text(json.dumps(data))

    def read(self, name):
        return json.loads((self.board_dir / name).read_text())

    def quarantined(self):
        path = self.board_dir / "team_quarantine.jsonl"
        return [json.loads(line)["seq"] for line in path.read_text().splitlines()] if path.exists() else []

    def note(self, seq, note_id, text="Hello"):
        return {"type": "note", "seq": seq, "note": {"id": note_id, "from": BOB, "to": [{"id": "alice", "name": "Alice"}], "text": text, "fyi": False, "at": "2026-12-20T14:10:00Z"}}

    def handle(self, event):
        self.link.handle(json.dumps(event), str(event["seq"]))


class FilesTest(LinkCase):
    def test_the_swap_lands_after_some_failures(self):
        with on_windows(), swaps_refused("team_state.json", lambda n: n <= 5) as tries:
            self.link.update_state(lastSeq=9)
        self.assertEqual((len(tries), self.read("team_state.json")), (6, dict(STATE, lastSeq=9)))

    def test_a_failed_read_keeps_the_sharing_answer(self):
        """The read gave {"joining": true, "ask": "join"} before, which the write then kept."""
        with on_windows(), reads_refused("team_state.json", 1):
            self.link.update_state(lastSeq=9)
        self.assertEqual(self.read("team_state.json"), dict(STATE, lastSeq=9))
        for system in (on_windows, contextlib.nullcontext):  # a file that stays unreadable is left as it is, on every system
            with self.subTest(system), system(), reads_refused("team_state.json", ALWAYS), self.assertRaises(board_team.LocalFile) as failed:
                self.link.update_state(lastSeq=10)
            self.assertIn(str(self.board_dir / "team_state.json"), str(failed.exception))
        self.assertEqual(self.read("team_state.json"), dict(STATE, lastSeq=9))

    def test_a_failed_read_loses_no_note_of_the_outbox(self):
        self.link.queue("/api/reply", {"clientId": "first", "noteId": "n1", "text": "One"})
        with on_windows(), reads_refused("outbox.json", 1):
            self.link.queue("/api/reply", {"clientId": "second", "noteId": "n1", "text": "Two"})
        self.assertEqual([entry["clientId"] for entry in self.read("outbox.json")], ["first", "second"])
        with on_windows(), reads_refused("outbox.json", ALWAYS), self.assertRaises(board_team.LocalFile):
            self.link.queue("/api/reply", {"clientId": "third", "noteId": "n1", "text": "Three"})
        self.assertEqual([entry["clientId"] for entry in self.read("outbox.json")], ["first", "second"])

    def test_an_unreadable_ledger_queues_no_removal_from_a_guess_and_asks_for_a_full_compare(self):
        ledger = {"w12": {"hash": "h", "status": "shared", "reason": None}}
        self.write("team_shared.json", ledger)
        with reads_refused("team_shared.json", ALWAYS), mock.patch("sys.stderr"):
            self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"private": True}}])
        self.assertEqual((self.read("team_shared.json"), (self.board_dir / "team_removals.json").exists(), self.link.reconcile_due), (ledger, False, True))
        self.assertTrue(self.link.pending(), "the server may end")
        self.link.catch_up()  # the sender does so in its next cycle, also while the sharing question is open
        self.assertEqual((self.read("team_removals.json"), self.link.unjudged), (["w12"], set()))

    def test_a_removal_is_queued_later_also_when_the_team_could_not_be_read(self):
        self.write("team_shared.json", {"w12": {"hash": "h", "status": "shared", "reason": None}})
        with reads_refused("team.json", ALWAYS), mock.patch("sys.stderr"):
            self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"private": True}}])
        self.link.catch_up()
        self.assertEqual(self.read("team_removals.json"), ["w12"])

    def test_a_note_whose_card_cannot_be_written_leaves_the_outbox(self):
        """Also when the outbox is in use at that moment: left there, it would go out although the person was told it failed."""
        self.link.names["bob"] = "Bob"
        ids = iter(["one", "two"])
        with on_windows(), swaps_refused("ask-one.json", lambda n: True), swaps_refused("ask-two.json", lambda n: True), swaps_refused("outbox.json", lambda n: n == 2), \
                mock.patch.object(board_team, "new_id", lambda: next(ids)), self.assertRaises(board_team.Refused) as refused:
            board_team.files_tried(lambda: self.link.send({"to": ["bob"], "text": "Hi"}))
        self.assertIn("the batch was not applied", str(refused.exception))
        self.assertEqual(self.read("outbox.json"), [])

    def test_a_track_that_cannot_be_dropped_at_once_is_dropped_by_the_sender(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "waits", "data": {
            "title": "Waits", "state": "blocked", "blocked": "Bob's W4", "blockedBy": {"member": "bob", "card": "c4", "label": "W4"}}}])
        self.write("outbox.json", [])
        with reads_refused("outbox.json", ALWAYS), mock.patch("sys.stderr"):
            self.store.write([{"op": "delete", "collection": "streams", "doc_id": "waits"}])
        self.assertTrue(self.link.pending(), "the server may end")
        self.link.catch_up()
        self.assertEqual([(entry["path"], entry["body"]["target"]) for entry in self.read("outbox.json")], [("/api/untrack", "waits")])

    def test_no_lock_is_held_while_a_file_is_tried_again(self):
        """Each case meets a file that is in use, and the pause before the next try finds every lock free."""
        self.write("outbox.json", [{"clientId": "a", "path": "/api/reply", "body": {"clientId": "a"}}])
        self.write("team_removals.json", ["w12"])
        hub = lambda url, token, method, path, body=None, timeout=10: (200, {"team": {"visibility": "public"}} if path == "/api/members" else {})
        card_write = lambda: self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"title": "Again"}}])
        cases = [("pending", "team_removals.json", self.link.pending, 0), ("info", "outbox.json", self.link.info, 0), ("a card write", "team.json", card_write, 0),
                 ("a count", "team_state.json", lambda: self.link.update_state(lastSeq=9), 1), ("the outbox", "outbox.json", lambda: self.link.flush(TEAM), 1),
                 ("removals", "team_shared.json", lambda: self.link.send_removals(TEAM), 1), ("a note", "team_state.json", lambda: self.handle(self.note(9, "n9")), 1),
                 ("the visibility", "team_state.json", lambda: self.link.check_visibility(TEAM), 1), ("catching up", "team_shared.json", self.catch_up_a_removal, 1)]
        self.link.info()  # what it falls back to
        for name, file, work, least in cases:
            pauses = []

            def pause(seconds):
                taken = []

                def look():  # from another thread: the locks can be taken twice by the one that has them
                    for lock in (self.store.lock, self.link.state_lock, self.link.share_lock, self.link.outbox_lock):
                        taken.append(lock.acquire(blocking=False))
                        if taken[-1]:
                            lock.release()
                thread = threading.Thread(target=look)
                thread.start()
                thread.join()
                pauses.append(all(taken))
            with self.subTest(name), on_windows(), reads_refused(file, 1) as tries, mock.patch.object(board_platform.time, "sleep", pause), mock.patch.object(board_team, "hub_request", hub), \
                    mock.patch("sys.stderr"):
                work()
                self.assertTrue(tries, "the file was not read")
                self.assertGreaterEqual(len(pauses), least)
                self.assertTrue(all(pauses), pauses)

    def catch_up_a_removal(self):
        self.link.unjudged = {"w12"}
        self.link.catch_up()

    def test_a_note_that_could_not_be_queued_goes_out_once(self):
        """The person's press is tried again from its start."""
        self.link.names["bob"] = "Bob"
        with on_windows(), reads_refused("outbox.json", 2):
            sent = board_team.files_tried(lambda: self.link.send({"to": ["bob"], "text": "Hi"}))
        self.assertEqual([entry["clientId"] for entry in self.read("outbox.json")], [sent["note"]])
        self.assertEqual([card for card in self.store.docs["streams"] if card.startswith("ask-")], [sent["tracking"]])

    def test_broken_json_is_read_as_before(self):
        (self.board_dir / "outbox.json").write_text("{not json")
        self.assertEqual(board_team.read_file(self.board_dir / "outbox.json", []), [])

    def test_a_restore_whose_question_cannot_be_written_shares_nothing_also_after_a_restart(self):
        with swaps_refused("team_state.json", lambda n: True), mock.patch("sys.stderr"):
            self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"title": "Restored", "private": False}}], restore=True)
        self.assertIsNone(self.read("team_state.json")["ask"])
        restarted = board_team.TeamLink(board_server.Store(self.board_dir / "data", self.board_dir / "board.json"), self.board_dir, lambda: 0)
        posted = []

        def hub(hub_url, token, method, path, body=None, timeout=10):
            posted.append(path)
            return 200, {"/api/cards/mine": {"cards": {}}, "/api/cards": {"hashes": {}}}.get(path, {})
        for name, link in (("running", self.link), ("restarted", restarted)):
            with self.subTest(name), mock.patch.object(board_team, "hub_request", hub):
                self.assertTrue(link.pending(), "the server may end")
                info = link.info()
                self.assertEqual((info["sharing"], info["ask"]), ("asking", "restore"))
                link.reconcile_due = True
                link.sync_cards(TEAM)
                self.assertNotIn("/api/cards", posted)
        restarted.catch_up()
        self.assertEqual((self.read("team_state.json")["ask"], restarted.restore_unasked, (self.board_dir / "team_restored").exists()), ("restore", False, False))

    def test_a_restore_while_the_team_cannot_be_read_is_kept_too(self):
        with reads_refused("team.json", ALWAYS), mock.patch("sys.stderr"):
            self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"title": "Restored"}}], restore=True)
        restarted = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.assertEqual((restarted.info()["ask"], restarted.sharing_on()), ("restore", False))

    def test_the_answer_to_a_restores_question_ends_it(self):
        with swaps_refused("team_state.json", lambda n: True), mock.patch("sys.stderr"):
            self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"title": "Restored"}}], restore=True)
        self.link.share({"answer": "all"})
        self.link.catch_up()
        self.assertEqual((self.read("team_state.json")["ask"], self.link.info()["sharing"], (self.board_dir / "team_restored").exists()), (None, "on", False))

    def test_the_server_starts_and_stays_with_an_unreadable_team(self):
        with reads_refused("team.json", ALWAYS), mock.patch.object(board_team.threading, "Thread") as thread:
            self.link.start()
            self.assertTrue(self.link.pending(), "the server may end while a removal waits")
        self.assertEqual(thread.call_count, 4)  # the receiver, the sender, the cache, and the discussions

    def test_track_keeps_the_words_of_the_file(self):
        self.write("outbox.json", [])
        with reads_refused("outbox.json", ALWAYS), mock.patch.object(board_team, "hub_request", return_value=(200, {})), self.assertRaises(board_team.LocalFile) as failed:
            self.link.post_track({"member": "bob", "card": "c1", "target": "t", "filter": {"kind": "any"}})
        self.assertTrue(str(failed.exception).startswith(WORDS), failed.exception)

    def test_a_ping_is_answered_and_the_page_keeps_what_it_knew(self):
        with reads_refused("team_state.json", ALWAYS):
            self.assertIn(WORDS, self.link.info_for_ping()["error"])
            with self.assertRaises(board_team.LocalFile):
                self.link.info()  # a page that knows nothing yet is told, not given an empty team
        known = self.link.info()
        with on_windows(), reads_refused("team_state.json", ALWAYS) as tries:
            self.assertEqual((self.link.info(), len(tries)), (known, 1))  # in use for a moment: not told, and not waited for
            self.link.unread_since -= board_team.UNREAD_TOLD_SECONDS
            info = self.link.info()
        self.assertIn(WORDS, info["error"])
        self.assertEqual(dict(info, error=""), known)


class StreamTest(LinkCase):
    def listen(self, events):
        with mock.patch.object(board_team, "connection_to", stream_of(events)):
            self.link.listen(TEAM)

    def test_a_burst_of_card_events_with_refused_swaps(self):
        """A board that catches up after a night away: one save of the count for each event. Every third try is refused, and
        for one event in the middle and for the last but one all of them are."""
        events = [{"type": "card", "seq": seq, "member": "bob", "card": "c" + str(seq), "hash": "h" + str(seq)} for seq in range(4, 184)]
        real, lost, seen = self.link.update_state, (100, 182), []

        def update_state(**changes):
            seen.append((changes["lastSeq"], self.link.error))
            with swaps_refused("team_state.json", lambda n: True if changes["lastSeq"] in lost else changes["lastSeq"] % 3 == 0 and n == 1):
                real(**changes)
        with on_windows(), mock.patch.object(self.link, "update_state", update_state):
            self.listen(events)
        self.assertEqual([task[2] for task in self.link.cache_tasks], ["c" + str(seq) for seq in range(4, 184)])  # each once, in order
        self.assertEqual((self.quarantined(), self.read("team_state.json")), ([], dict(STATE, lastSeq=183)))
        # Told in its own words until the next count is saved.
        self.assertEqual([seq for seq, error in seen if error], [101, 183])
        self.assertTrue(all(error.startswith(WORDS) and "team_state.json" in error for _, error in seen if error), seen)
        self.assertEqual((self.link.state, self.link.error), ("connected", ""))

    def test_an_event_that_failed_on_a_file_is_applied_once_and_the_next_ones_wait(self):
        with swaps_refused("note-n1.json", lambda n: n == 1), mock.patch("sys.stderr"):
            self.listen([self.note(4, "n1"), self.note(5, "n2")])
        self.assertEqual(self.quarantined(), [])
        orders = [self.store.get("streams", "note-" + note)["data"]["order"] for note in ("n1", "n2")]
        self.assertEqual(orders, sorted(orders), "the second note was applied first")
        self.assertEqual(sum(doc["data"]["stream"] == "note-n1" for doc in self.store.docs["talk"].values()), 1)
        self.assertEqual(self.read("team_state.json")["lastSeq"], 5)

    def test_a_team_event_whose_state_cannot_be_read_once_is_applied(self):
        with reads_refused("team_state.json", 1), mock.patch("sys.stderr"):
            self.handle({"type": "team", "seq": 4, "visibility": "public"})
        self.assertEqual((self.quarantined(), self.link.visibility(), self.read("team_state.json")["ask"]), ([], "public", "public"))

    def test_an_event_that_fails_twice_or_for_another_reason_is_quarantined(self):
        with swaps_refused("note-n1.json", lambda n: True) as tries, mock.patch("sys.stderr"):
            self.handle(self.note(4, "n1"))
        self.assertEqual((self.quarantined(), len(tries)), ([4], 2))
        with mock.patch.object(self.link, "apply", side_effect=ValueError("no such thing")) as apply:
            self.handle(self.note(5, "n2"))
        self.assertEqual((self.quarantined(), apply.call_count), ([4, 5], 1))
        self.assertEqual(self.read("team_state.json")["lastSeq"], 5)

    def test_an_event_is_dropped_when_the_board_leaves_before_the_second_try(self):
        def leave(seconds):
            with self.link.link_lock:
                self.link.forget()
        with swaps_refused("note-n1.json", lambda n: n == 1), mock.patch.object(board_team.time, "sleep", leave), mock.patch("sys.stderr"):
            self.handle(self.note(4, "n1"))
        self.assertIsNone(self.store.get("streams", "note-n1"))
        self.assertFalse((self.board_dir / "team_state.json").exists())

    def full_disk(self, connects, full):
        """What the hub sends at each connect, from the count the board kept: notes 4 and 5. While full(seq, number of the connect)
        no file of the board can be written, the quarantine file neither."""
        now_full = [False]
        real_os_open, real_open = os.open, open

        def os_open(path, flags, *args, **kwargs):
            if now_full[0] and flags & os.O_CREAT and str(path).startswith(str(self.board_dir)):
                raise OSError(28, "No space left on device", str(path))
            return real_os_open(path, flags, *args, **kwargs)

        def plain_open(path, mode="r", *args, **kwargs):
            if now_full[0] and "a" in mode and str(path).startswith(str(self.board_dir)):
                raise OSError(28, "No space left on device", str(path))
            return real_open(path, mode, *args, **kwargs)

        def connect(hub, timeout):
            lines = []

            def request(method, path, headers):
                connects.append(int(headers["Last-Event-ID"]))
                for seq in (4, 5):
                    if seq > connects[-1]:
                        lines.extend([(seq, b"id: %d\n" % seq), (seq, b"data: " + json.dumps(self.note(seq, "n" + str(seq))).encode() + b"\n"), (seq, b"\n")])

            def readline():
                if not lines:
                    return b""
                seq, line = lines.pop(0)
                now_full[0] = full(seq, len(connects))
                return line
            return mock.Mock(request=request, getresponse=lambda: mock.Mock(status=200, fp=mock.Mock(readline=readline)))
        return mock.patch.multiple(board_team, connection_to=connect), mock.patch.object(os, "open", os_open), mock.patch("builtins.open", plain_open)

    def test_no_event_is_lost_when_the_disk_is_full(self):
        connects = []
        connect, os_open, plain_open = self.full_disk(connects, lambda seq, number: seq == 4 and number == 1)
        with connect, os_open, plain_open, mock.patch("sys.stderr"):
            with self.assertRaises(board_team.LocalFile):
                self.link.listen(TEAM)
            self.assertEqual(self.read("team_state.json")["lastSeq"], 3)
            self.link.listen(TEAM)
        self.assertEqual((connects, self.read("team_state.json")["lastSeq"], self.quarantined()), ([3, 3], 5, []))
        self.assertIsNotNone(self.store.get("streams", "note-n4"))
        self.assertIsNotNone(self.store.get("streams", "note-n5"))

    def test_the_count_stays_when_only_the_quarantine_file_cannot_be_written(self):
        (self.board_dir / "team_quarantine.jsonl").mkdir()
        with mock.patch.object(self.link, "apply", side_effect=ValueError("no such thing")), mock.patch("sys.stderr"), self.assertRaises(board_team.LocalFile):
            self.handle(self.note(4, "n4"))
        self.assertEqual(self.read("team_state.json")["lastSeq"], 3)

    def waiting_on_an_answer(self):
        """A note to Bob that his Done finishes, a card that waits on it, and that Done."""
        self.store.write([
            {"op": "set", "collection": "streams", "doc_id": "track-x", "data": {"no": 1, "title": "To Bob", "state": "blocked", "blocked": "Bob", "team": {
                "noteId": "x", "role": "sender", "to": [BOB], "expects": "done", "status": {"bob": {"name": "Bob", "taken": False, "answered": False, "done": False}}}}},
            {"op": "set", "collection": "streams", "doc_id": "waits", "data": {"no": 2, "title": "Waits", "state": "blocked", "blocked": "Waiting on W1", "blockedBy": {"card": "track-x", "label": "W1"}}}])
        return {"type": "status", "seq": 4, "noteId": "x", "member": BOB, "status": "done", "text": None, "at": "2026-12-20T14:10:00Z"}

    def test_a_card_that_waits_on_an_answer_wakes_at_the_second_try(self):
        done = self.waiting_on_an_answer()
        with swaps_refused("waits.json", lambda n: n == 1), mock.patch("sys.stderr"):
            self.handle(done)
        self.assertEqual((self.store.get("streams", "track-x")["data"]["state"], self.store.get("streams", "waits")["data"]["state"]), ("done", "you"))
        self.assertEqual((self.quarantined(), self.link.unwoken), ([], None))

    def test_a_card_that_cannot_be_woken_is_told(self):
        done = self.waiting_on_an_answer()
        with swaps_refused("waits.json", lambda n: True), mock.patch("sys.stderr"):
            self.handle(done)
        self.assertEqual((self.quarantined(), self.link.unwoken), ([4], None))
        self.handle(self.note(5, "n5"))  # the next event has no part in it
        self.assertEqual(self.quarantined(), [4])

    def test_a_switch_to_private_whose_removals_cannot_be_queued_is_compared_again(self):
        self.write("team_state.json", dict(STATE, visibility="public"))
        with reads_refused("team_shared.json", 1), mock.patch("sys.stderr"):
            self.handle({"type": "team", "seq": 4, "visibility": "private"})
        self.assertEqual((self.link.visibility(), self.link.reconcile_due, self.quarantined()), ("private", True, []))


class TwiceTest(LinkCase):
    def test_each_kind_of_event_applied_twice_changes_nothing_more(self):
        """After a count that could not be saved, the hub sends the event again at the next connect."""
        self.store.write([
            {"op": "set", "collection": "streams", "doc_id": "track-sent", "data": {"title": "To Bob", "state": "blocked", "blocked": "Bob", "team": {
                "noteId": "sent", "role": "sender", "to": [BOB], "status": {"bob": {"name": "Bob", "taken": False, "answered": False, "done": False}}}}},
            {"op": "set", "collection": "streams", "doc_id": "follows", "data": {"title": "Bob's W3", "state": "blocked", "blocked": "Bob's W3", "team": {
                "track": {"member": "bob", "card": "c3", "filter": {"kind": "any"}, "label": "W3", "title": "Gate"}}}},
            {"op": "set", "collection": "streams", "doc_id": "waits", "data": {"title": "Waits", "state": "blocked", "blocked": "Bob's W4", "blockedBy": {"member": "bob", "card": "c4", "label": "W4"}}}])
        tracked = {"type": "tracked", "member": "bob", "why": "done", "head": {"label": "W3", "state": "done"}}
        events = [self.note(4, "n1"),
                  {"type": "reply", "noteId": "sent", "from": BOB, "text": "Yes"},
                  {"type": "reply", "noteId": "n1", "from": BOB, "text": "To all"},
                  {"type": "reply", "noteId": "untracked", "from": BOB, "text": "An answer"},
                  {"type": "status", "noteId": "sent", "member": BOB, "status": "taken"},
                  {"type": "status", "noteId": "sent", "member": BOB, "status": "done", "text": "Merged"},
                  {"type": "status", "noteId": "untracked", "member": BOB, "status": "done", "text": "Done too"},
                  {"type": "status", "noteId": "sent", "member": BOB, "status": "left"},
                  dict(tracked, target="follows", card="c3"),
                  dict(tracked, target="waits", card="c4"),
                  {"type": "trackers", "card": "w12", "names": ["Bob"]},
                  {"type": "team", "visibility": "public"}]
        for seq, event in enumerate(events, 4):
            with self.subTest(event["type"] + " " + str(event.get("noteId") or event.get("target"))):
                event = dict(event, seq=seq, at="2026-12-20T14:" + str(seq) + ":00Z")
                self.link.apply(event)
                after = json.dumps([self.store.docs, self.read("team_state.json")], sort_keys=True, default=str)
                time.sleep(0.002)  # a second change would carry a later time
                self.link.apply(event)
                self.assertEqual(json.dumps([self.store.docs, self.read("team_state.json")], sort_keys=True, default=str), after)


    def test_an_answer_the_person_has_read_does_not_come_back(self):
        """An FYI note that landed as an answer on another card, which is read and done by the time the hub sends it again."""
        self.store.write([
            {"op": "set", "collection": "streams", "doc_id": "src", "data": {"title": "Source", "state": "idle"}},
            {"op": "set", "collection": "talk", "doc_id": "sent-orig", "data": {"stream": "src", "item": "", "who": "you", "kind": "note", "text": "Sent to the team (FYI): Hi", "at": "2026-12-20T14:00:00Z"}},
            {"op": "set", "collection": "streams", "doc_id": "track-x", "data": {"no": 12, "sub": 1, "parent": "w12", "title": "To Bob", "state": "blocked", "blocked": "Bob", "team": {
                "noteId": "x", "role": "sender", "to": [BOB], "status": {"bob": {"name": "Bob", "taken": False, "answered": False, "done": False}}}}}])
        answer, about = self.note(4, "n4", "Looks good"), self.note(5, "n5", "Fine")
        answer["note"].update(fyi=True, answers="orig")
        about["note"].update(fyi=True, about={"member": "alice", "card": "w12", "label": "W12", "title": "Release"})
        for event, card_id, item_id, state in ((answer, "src", "reply-orig", "idle"), (about, "track-x", "track-x", "you")):  # a card of the person's own stands under You for its open item alone
            with self.subTest(card_id):
                self.link.apply(event)
                self.assertEqual((self.store.get("streams", card_id)["data"]["state"], self.store.get("items", item_id)["data"]["status"]), (state, "open"))
                self.link.done({"card": card_id})
                self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"state": "done"}}])
                before = json.dumps(self.store.docs, sort_keys=True, default=str)
                self.link.apply(event)
                self.assertEqual(json.dumps(self.store.docs, sort_keys=True, default=str), before)


class WordsTest(LinkCase):
    def receive(self, listen):
        """One round of the receiver: what the page is told an hour after the stream ended."""
        with mock.patch.object(self.link, "listen", side_effect=listen), mock.patch.object(board_team.time, "sleep", side_effect=Enough), self.assertRaises(Enough):
            self.link.receive()
        with mock.patch.object(board_team.time, "time", return_value=time.time() + 3600):
            info = self.link.info()
        return info["error"], info["connected"]

    def test_a_local_failure_is_not_the_hubs(self):
        refused = PermissionError(13, "Access is denied", "team_state.json.tmp", None, "team_state.json")
        self.assertEqual(self.receive(board_team.LocalFile(Path("team_state.json"), refused)), (WORDS + str(refused), True))
        # An error that names no file gets the path.
        self.assertEqual(str(board_team.LocalFile(Path("x/team.json"), OSError(28, "No space left on device"))), WORDS + str(Path("x/team.json")) + ": [Errno 28] No space left on device")
        self.assertEqual(self.receive(ConnectionRefusedError(61, "Connection refused")), ("the hub did not answer: [Errno 61] Connection refused", False))

    def test_the_senders_words_and_that_they_go_again(self):
        def rounds(count):
            waits = iter([False] * count)

            def wait(timeout=None):
                if next(waits, None) is None:
                    raise Enough()
            return mock.Mock(wait=wait)
        self.link.state = "connected"
        with mock.patch.object(self.link, "wake", rounds(1)), mock.patch.object(board_team.time, "sleep"), mock.patch.object(board_team, "hub_request", return_value=(200, {})):
            with reads_refused("team.json", ALWAYS), self.assertRaises(Enough):
                self.link.send_loop()
            self.assertTrue(self.link.error.startswith(WORDS), self.link.error)
        with mock.patch.object(self.link, "wake", rounds(1)), mock.patch.object(board_team, "hub_request", return_value=(200, {})), self.assertRaises(Enough):
            self.link.send_loop()
        self.assertEqual(self.link.error, "")


@unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs file modes that hold for this user")
class ServersTest(unittest.TestCase):
    setUp, joined = test_team.TeamTest.setUp, test_team.TeamTest.joined

    def test_a_running_board_whose_state_file_cannot_be_read_for_a_while(self):
        alice = self.joined("Alice")
        state = alice.board_dir / "team_state.json"
        before = json.loads(state.read_text())
        alice.call("GET", "/api/team")
        state.chmod(0)
        self.addCleanup(lambda: state.exists() and state.chmod(0o600))
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/ping")[1]["team"]["error"], 10))
        self.assertEqual(alice.call("GET", "/api/team")[0], 200)
        ping = alice.call("GET", "/api/ping")
        self.assertEqual((ping[0], ping[1]["team"]["connected"]), (200, True))
        self.assertTrue(ping[1]["team"]["error"].startswith(WORDS), ping)
        status, answer = alice.call("POST", "/api/team/share", {"answer": "all"})
        self.assertEqual((status, answer["error"][:len(WORDS)]), (500, WORDS))
        time.sleep(1.5)  # the threads meet the file in the meantime
        state.chmod(0o600)
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/ping")[1]["team"]["error"] == "", 15), alice.call("GET", "/api/ping")[1]["team"])
        self.assertEqual(alice.team_state(), "connected")
        self.assertEqual({key: value for key, value in json.loads(state.read_text()).items() if key != "lastSeq"}, {key: value for key, value in before.items() if key != "lastSeq"})


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(LinkCase):
    def test_the_team_page_names_the_file_and_not_the_hub(self):
        self.link.state = "connected"
        self.link.info()
        with reads_refused("team_state.json", ALWAYS), mock.patch.object(board_team, "UNREAD_TOLD_SECONDS", 0):
            info = self.link.info()
        team = {"link": info, "members": [{"id": "alice", "name": "Alice", "presence": "online", "timeZone": "UTC", "cards": 1, "asks": 0}], "overview": None, "hubOk": True}
        result = probe_in_frame(self, 1280, {"docs": {"streams": [card("w1", 1, "idle")], "items": [], "talk": [], "meta": []}, "team": team}, """
await wait(300);
showTeamPage(true); await wait(300);
finish({ lines: [...document.querySelectorAll("#teamBody .wait")].map(n => n.textContent), tip: byId("tab-" + teamTab().key).title });
""", ["--virtual-time-budget=20000"])
        self.assertTrue(any(line.startswith(WORDS) and "team_state.json" in line for line in result["lines"]), result)
        self.assertFalse(any("Not connected" in line or "the hub did not answer" in line for line in result["lines"]), result)
        self.assertNotIn("does not answer", result["tip"])


if __name__ == "__main__":
    unittest.main()
