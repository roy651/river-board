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

    def test_broken_json_is_read_as_before(self):
        (self.board_dir / "outbox.json").write_text("{not json")
        self.assertEqual(board_team.read_file(self.board_dir / "outbox.json", []), [])

    def test_a_restore_asks_the_sharing_question_before_any_card_goes_out(self):
        with reads_refused("team_state.json", ALWAYS), mock.patch("sys.stderr"):
            self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"title": "Restored"}}], restore=True)
        self.assertIsNone(self.read("team_state.json")["ask"])
        with mock.patch.object(board_team, "hub_request", return_value=(200, {})) as hub:
            self.link.reconcile_due = False
            self.link.sync_cards(TEAM)
        self.assertEqual((self.read("team_state.json")["ask"], hub.call_count), ("restore", 0))

    def test_the_server_starts_and_stays_with_an_unreadable_team(self):
        with reads_refused("team.json", ALWAYS), mock.patch.object(board_team.threading, "Thread") as thread:
            self.link.start()
            self.assertTrue(self.link.pending(), "the server may end while a removal waits")
        self.assertEqual(thread.call_count, 3)

    def test_a_ping_is_answered_and_the_page_keeps_what_it_knew(self):
        with reads_refused("team_state.json", ALWAYS):
            self.assertIn(WORDS, self.link.info_for_ping()["error"])
            with self.assertRaises(board_team.LocalFile):
                self.link.info()  # a page that knows nothing yet is told, not given an empty team
        known = self.link.info()
        with reads_refused("team_state.json", ALWAYS):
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
        with reads_refused("team_state.json", ALWAYS):
            info = self.link.info()
        team = {"link": info, "members": [{"id": "alice", "name": "Alice", "presence": "online", "timeZone": "UTC", "cards": 1, "asks": 0}], "overview": None, "hubOk": True}
        result = probe_in_frame(self, 1280, {"docs": {"streams": [card("w1", 1, "idle")], "items": [], "talk": [], "meta": []}, "team": team}, """
await wait(300);
showTeamPage(true); await wait(300);
finish({ lines: [...document.querySelectorAll("#teamBody .wait")].map(n => n.textContent), tip: byId("teamToggle").title });
""", ["--virtual-time-budget=20000"])
        self.assertTrue(any(line.startswith(WORDS) and "team_state.json" in line for line in result["lines"]), result)
        self.assertFalse(any("Not connected" in line or "the hub did not answer" in line for line in result["lines"]), result)
        self.assertEqual(result["tip"], "")


if __name__ == "__main__":
    unittest.main()
