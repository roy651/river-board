"""Tests for moving a card under another card, and for team notes between two boards and a hub, all on loopback.
Standard library only.

Run from the plugin folder:
  python3 -m unittest tests.test_team
"""

import contextlib
import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_hub import HUB, HubFixture, wait_until

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
SERVER = SKILL / "board_server.py"
CLI = SKILL / "board.py"
sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_notes  # noqa: E402
import board_team  # noqa: E402


class Board:
    """One project folder with its own board server, started and stopped by the test."""

    def __init__(self, test, title):
        self.test = test
        self.project = Path(tempfile.mkdtemp(prefix="team-board-"))
        (self.project / ".claude").mkdir()
        (self.project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": title, "session": "home"}))
        self.board_dir = self.project / ".claude" / "board"
        # An empty home for its server and board.py, as BoardTest gives: neither reads the person's installed
        # river-board.
        self.home = Path(tempfile.mkdtemp(prefix="team-home-"))
        self.process = None
        test.addCleanup(self.stop)

    def environment(self):
        # Without bytecode: Apple's Python 3.9 writes its cache under the home folder, which must stay empty.
        return dict(os.environ, HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")

    def start(self):
        self.process = subprocess.Popen([sys.executable, str(SERVER), "--project", str(self.project)], env=self.environment())
        server_file = self.board_dir / "server.json"

        def written():
            try:
                return json.loads(server_file.read_text())["pid"] == self.process.pid
            except (OSError, ValueError):
                return False
        self.test.assertTrue(wait_until(written, 5), "the board server wrote no server.json")
        self.info = json.loads(server_file.read_text())
        return self

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()

    def call(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.info["port"], timeout=10)
        connection.request(method, path, body=None if body is None else json.dumps(body), headers={"Content-Type": "application/json", "X-Board-Token": self.info["token"]})
        response = connection.getresponse()
        answer = json.loads(response.read() or b"{}")
        connection.close()
        return response.status, answer

    def cli(self, *args):
        result = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), *args], capture_output=True, text=True, timeout=30,
                                env=self.environment())
        return result

    def docs(self, collection):
        """The documents as the page has them, with the teammates' words that board.py does not show before the person passed them on."""
        return {doc["id"]: doc for doc in self.call("GET", "/api/docs/" + collection + "?whole=1")[1]["docs"]}

    def card(self, card_id):
        doc = self.docs("streams").get(card_id)
        return doc["data"] if doc else None

    def team_state(self):
        return self.call("GET", "/api/ping")[1]["team"]["state"]


def older(member, sent, expects=None, fyi=False, to=None):
    """What a board before 0.55.0 made for a note sent from no card, in place of what one of today makes: a blocked card that follows
    the note. Such cards go on as they were. `sent` is what the send answered, and the same comes back with that card's id."""
    note_id, track = sent["note"], "track-" + sent["note"]
    writes, title = [], "To Bob: note"
    if sent["waits"]:
        wait = lambda: member.docs("items")[sent["waits"]]["data"]["note"]
        assert wait_until(lambda: not wait().get("onItsWay"), 10)
        to, title = wait()["to"], "To " + ", ".join(one["name"] for one in wait()["to"]) + ": " + wait()["title"]
        writes = [{"op": "delete", "collection": "streams", "doc_id": sent["tracking"]}, {"op": "delete", "collection": "items", "doc_id": sent["waits"]}]
    team = {"noteId": note_id, "role": "sender", "to": to, "fyi": fyi, "all": False, "expects": expects, "titled": False, "passedOn": None, "status": {one["id"]: board_notes.no_sign(one["name"]) for one in to}}
    blocked = board_notes.progress(to, team["status"], {"team": team})["blocked"]
    card = {"title": title, "state": "blocked", "blocked": blocked, "team": team, "no": 900 + len(member.docs("streams"))}
    status, answer = member.call("POST", "/api/write", {"writes": writes + [{"op": "set", "collection": "streams", "doc_id": track, "data": card}], "personSaidSo": True, "page": True})
    assert status == 200, answer
    return dict(sent, tracking=track, waits=None)


def board_environment(test):
    home = Path(tempfile.mkdtemp(prefix="team-registry-"))
    environment = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(home), "CLAUDE_PLUGIN_OPTION_CHECK_UPDATES": "false", "RIVER_BOARD_DIGEST_CARD": "off", "RIVER_BOARD_SIGN_IN_CHECK": "off",
                                               "RIVER_BOARD_TEAM_QUIET_SECONDS": "0.5", "RIVER_HUB_PING_SECONDS": "1"})
    environment.start()
    test.addCleanup(environment.stop)


class MoveUnderTest(unittest.TestCase):
    def setUp(self):
        board_environment(self)
        self.board = Board(self, "Moves").start()

    def test_the_board_runs_with_an_empty_home(self):
        # Its server and board.py never read the person's installed river-board.
        home = Path(self.board.environment()["HOME"])
        self.assertNotEqual(home, Path(os.environ["HOME"]))
        self.assertEqual(list(home.iterdir()), [])

    def make(self, card_id, **data):
        status, answer = self.board.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "streams", "doc_id": card_id, "data": data}], "personSaidSo": True})
        self.assertEqual(status, 200, answer)

    def labels(self):
        return {card_id: board.card_label(dict(doc["data"])) for card_id, doc in self.board.docs("streams").items()}

    def test_moves_a_card_and_its_children(self):
        self.make("w20", no=20, title="Parent")
        self.make("w20a", no=20, sub=6, parent="w20", title="Existing child")
        self.make("w57", no=57, title="Mover")
        self.make("w57a", no=57, sub=1, parent="w57", title="Its child")
        self.make("w57b", no=57, sub=2, parent="w57", title="Its other child")
        result = self.board.cli("move-under", "w57", "w20")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["moved"][0], {"id": "w57", "no": 20, "sub": 7, "formerNo": "W57"})
        self.assertEqual(self.labels(), {"w20": "W20", "w20a": "W20.6", "w57": "W20.7", "w57a": "W20.8", "w57b": "W20.9"})
        cards = {card_id: doc["data"] for card_id, doc in self.board.docs("streams").items()}
        self.assertEqual(cards["w57"]["parent"], "w20")
        self.assertEqual((cards["w57a"]["parent"], cards["w57a"]["formerNo"]), ("w57", "W57.1"))
        # The page shows "was W57" from formerNo; board.py check finds no label held twice.
        check = self.board.cli("check")
        self.assertNotIn("held by more than one card", check.stdout)

    def test_refusals(self):
        self.make("w1", no=1, title="One")
        self.make("w2", no=2, title="Two")
        self.make("w2a", no=2, sub=1, parent="w2", title="Child")
        self.make("plain", title="No number")
        for args, message in [(("w2", "w2a"), "cannot move under itself or one of its own children"),
                              (("w2", "w2"), "cannot move under itself"),
                              (("w2a", "w2"), "is already under"),
                              (("w1", "plain"), "with a number to move under"),
                              (("nope", "w1"), "no card nope")]:
            result = self.board.cli("move-under", *args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
        self.assertEqual(self.labels()["w2a"], "W2.1")

    def test_recurring_parent_keeps_last_sub(self):
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "lastSub": 4}
        self.make("rec", no=5, title="Daily", state="parked", repeat=repeat, waitingOn="its run", due="2099-01-01T09:00:00Z", atDue="check")
        self.make("loose", no=9, title="Loose")
        self.assertEqual(self.board.cli("move-under", "loose", "rec").returncode, 0)
        self.assertEqual(self.labels()["loose"], "W5.5")
        self.assertEqual(self.board.card("rec")["repeat"]["lastSub"], 5)

    def test_retries_when_a_card_changes_first(self):
        """Another writer changes the parent between the read and the write: the pinned batch gets 409, and the move is
        read again and lands."""
        self.make("w3", no=3, title="Parent")
        self.make("w8", no=8, title="Mover")
        server = {"port": self.board.info["port"], "token": self.board.info["token"]}
        real, posts = board.request, []

        def racing(server_arg, method, path, body=None, timeout=30):
            if path == "/api/write" and not posts:
                real(server_arg, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w3", "data": {"title": "Renamed"}}]})
            if path == "/api/write":
                posts.append(real(server_arg, method, path, body, timeout)[0])
                return posts[-1], {} if posts[-1] == 200 else {"error": "moved on"}
            return real(server_arg, method, path, body, timeout)
        with mock.patch.object(board, "request", racing), mock.patch("sys.stdout"):
            board.move_under(server, "w8", "w3")
        self.assertEqual(posts, [409, 200])
        self.assertEqual(self.labels()["w8"], "W3.1")

    def test_plain_parent_never_gives_a_sub_twice(self):
        """A parent that does not repeat keeps its highest sub in lastSub, so a deleted child's label is not given
        again, by move-under or by new-card --parent."""
        self.make("w6", no=6, title="Parent")
        self.make("loose", no=11, title="Loose")
        self.assertEqual(self.board.cli("new-card", "c1", "First child", "--parent", "w6").returncode, 0)
        self.assertEqual(self.board.card("w6")["lastSub"], 1)
        self.board.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": "c1"}]})
        self.assertEqual(self.board.cli("move-under", "loose", "w6").returncode, 0)
        self.assertEqual(self.labels()["loose"], "W6.2")
        self.assertEqual(self.board.cli("new-card", "c2", "Second child", "--parent", "w6").returncode, 0)
        self.assertEqual(self.labels()["c2"], "W6.3")
        self.assertEqual(self.board.card("w6")["lastSub"], 3)

    def test_page_route_moves_too(self):
        self.make("w4", no=4, title="Parent")
        self.make("w9", no=9, title="Mover")
        status, answer = self.board.call("POST", "/api/move-under", {"card": "w9", "parent": "w4"})
        self.assertEqual((status, answer["moved"][0]["formerNo"]), (200, "W9"))
        self.assertEqual(self.board.call("POST", "/api/move-under", {"card": "w9", "parent": "w9"})[0], 400)

    def test_a_card_back_under_its_old_number_takes_its_old_label(self):
        """Out and back in: W9.1 → W10 → W9.1 again, not W9.2, and the parent's highest sub stays 1."""
        self.make("w9", no=9, title="Parent")
        self.assertEqual(self.board.cli("new-card", "c", "Child", "--parent", "w9").returncode, 0)
        self.assertEqual(self.board.cli("move-out", "c").returncode, 0)
        self.assertEqual((self.labels()["c"], self.board.card("c")["formerNo"]), ("W10", "W9.1"))
        result = self.board.cli("move-under", "c", "w9")
        self.assertEqual(json.loads(result.stdout)["moved"][0], {"id": "c", "no": 9, "sub": 1, "formerNo": "W10"})
        self.assertEqual(self.board.card("w9")["lastSub"], 1)
        self.assertEqual(self.board.cli("new-card", "c2", "Second child", "--parent", "w9").returncode, 0)
        self.assertEqual(self.labels()["c2"], "W9.2")

    def test_an_old_label_held_by_another_card_is_not_given_back(self):
        self.make("w9", no=9, title="Parent", lastSub=1)
        self.make("w9a", no=9, sub=1, parent="w9", title="Holds W9.1")
        self.make("c", no=12, formerNo="W9.1", title="Was W9.1")
        self.make("d", no=13, formerNo="W9.4", title="Was W9.4, above the parent's highest")
        self.assertEqual(self.board.cli("move-under", "c", "w9").returncode, 0)
        self.assertEqual(self.labels()["c"], "W9.2")
        self.assertEqual(self.board.cli("move-under", "d", "w9").returncode, 0)
        self.assertEqual(self.labels()["d"], "W9.4")
        self.assertEqual(self.board.card("w9")["lastSub"], 4)
        self.assertEqual(self.board.cli("new-card", "e", "Next child", "--parent", "w9").returncode, 0)
        self.assertEqual(self.labels()["e"], "W9.5")


    def test_old_label_back_with_children_and_a_recurring_parent(self):
        """The card takes its old label, its child the next sub after it; a recurring parent keeps the highest in
        repeat.lastSub."""
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "lastSub": 0}
        self.make("rec", no=9, title="Daily", state="parked", repeat=repeat, waitingOn="its run", due="2099-01-01T09:00:00Z", atDue="check")
        self.make("c", no=12, formerNo="W9.1", title="Was W9.1")
        self.make("c1", no=12, sub=1, parent="c", title="Its child")
        self.assertEqual(self.board.cli("move-under", "c", "rec").returncode, 0)
        self.assertEqual((self.labels()["c"], self.labels()["c1"]), ("W9.1", "W9.2"))
        self.assertEqual(self.board.card("rec")["repeat"]["lastSub"], 2)


class MoveOutTest(unittest.TestCase):
    """Moving a card out one level: under its grandparent, or back to the top with its old number or the next one."""

    setUp, make, labels = MoveUnderTest.setUp, MoveUnderTest.make, MoveUnderTest.labels

    def test_returns_a_moved_card_to_its_old_number(self):
        self.make("w20", no=20, title="Parent")
        self.make("w57", no=57, title="Mover")
        self.make("w57a", no=57, sub=1, parent="w57", title="Its child")
        self.make("w57b", no=57, sub=2, parent="w57", title="Its other child")
        self.assertEqual(self.board.cli("move-under", "w57", "w20").returncode, 0)
        result = self.board.cli("move-out", "w57")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["moved"][0], {"id": "w57", "no": 57, "sub": None, "formerNo": "W20.1"})
        self.assertEqual(self.labels(), {"w20": "W20", "w57": "W57", "w57a": "W57.1", "w57b": "W57.2"})
        cards = {card_id: doc["data"] for card_id, doc in self.board.docs("streams").items()}
        self.assertEqual((cards["w57"]["parent"], cards["w57"]["lastSub"]), (None, 2))
        self.assertEqual((cards["w57a"]["parent"], cards["w57a"]["formerNo"]), ("w57", "W20.2"))
        self.assertNotIn("held by more than one card", self.board.cli("check").stdout)

    def test_takes_the_next_number_without_an_old_one(self):
        self.make("w20", no=20, title="Parent")
        self.assertEqual(self.board.cli("new-card", "born", "Made under", "--parent", "w20").returncode, 0)
        self.make("w3", no=3, title="Holds W3")
        self.make("came", no=20, sub=5, parent="w20", formerNo="W3", title="Its old number is taken")
        self.assertEqual(self.board.cli("move-out", "born").returncode, 0)
        self.assertEqual(self.board.cli("move-out", "came").returncode, 0)
        labels = self.labels()
        self.assertEqual((labels["born"], labels["came"], labels["w3"]), ("W21", "W22", "W3"))
        self.assertEqual(self.board.docs("meta")["board"]["data"]["lastNo"], 22)

    def test_a_deeper_card_moves_under_its_grandparent(self):
        self.make("w20", no=20, title="Top")
        self.make("mid", no=20, sub=1, parent="w20", title="Middle")
        self.make("deep", no=20, sub=2, parent="mid", title="Deep")
        self.assertEqual(self.board.cli("move-out", "deep").returncode, 0)
        self.assertEqual(self.board.card("deep")["parent"], "w20")
        self.assertEqual(self.labels()["deep"], "W20.3")

    def test_out_refusals_and_page_route(self):
        self.make("w1", no=1, title="Top")
        self.make("w1a", no=1, sub=1, parent="w1", title="Child")
        for card_id, message in [("w1", "is not under a card"), ("nope", "no card nope")]:
            result = self.board.cli("move-out", card_id)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
        status, answer = self.board.call("POST", "/api/move-out", {"card": "w1a"})
        self.assertEqual((status, answer["moved"][0]["no"]), (200, 2))
        self.assertEqual(self.board.call("POST", "/api/move-out", {"card": "w1a"})[0], 400)


class TeamTest(unittest.TestCase):
    """A hub and two boards, A (Alice) and B (Bob), and for the group note C (Cara) and D (Dan)."""

    def setUp(self):
        board_environment(self)
        self.hub = HubFixture(self).start()

    def joined(self, name, role="member"):
        member = Board(self, name).start()
        result = member.cli("team", "join", self.hub.invite(name, role), "--tz", "Europe/London")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["name"], name)
        self.assertEqual(oct((member.board_dir / "team.json").stat().st_mode & 0o777), "0o600")
        ignored = (member.board_dir / ".gitignore").read_text().splitlines()
        self.assertTrue({"team.json", "team_state.json", "outbox.json", "team_quarantine.jsonl"} <= set(ignored), ignored)
        self.assertTrue(wait_until(lambda: member.team_state() == "connected", 10), member.call("GET", "/api/ping")[1]["team"])
        return member

    def incoming(self, member):
        return {card_id: doc["data"] for card_id, doc in member.docs("streams").items() if doc["data"].get("state") == "incoming"}

    def got_it(self, member, card_id):
        status, answer = member.call("POST", "/api/team/done", {"card": card_id})
        self.assertEqual(status, 200, answer)

    def test_a_note_from_a_to_b(self):
        alice, bob = self.joined("Alice"), self.joined("Bob")
        result = alice.cli("team", "send", "--to", "bob", "--text", "Can you check the release notes?\nThey are in docs/.")
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = json.loads(result.stdout)
        note = sent["note"]
        self.assertTrue(wait_until(lambda: "note-" + note in self.incoming(bob), 10))
        card = bob.card("note-" + note)
        self.assertEqual((card["title"], card["team"]["from"]["name"], card["team"]["fyi"], card.get("owner")),
                         ("From Alice: Can you check the release notes?", "Alice", False, None))
        item = bob.docs("items")["note-" + note]["data"]
        self.assertEqual((item["askedBy"], item["status"], item["blocks"][0]["v"]), ("team", "open", "Can you check the release notes?\nThey are in docs/."))
        lines = [d["data"] for d in bob.docs("talk").values() if d["data"]["stream"] == "note-" + note]
        self.assertEqual([(t["who"], t["by"]["name"]) for t in lines], [("team", "Alice")])
        # A note from no card has a card of its own, waiting on Bob by name once the hub answered.
        card_id, waits = sent["tracking"], lambda: alice.docs("items")[sent["waits"]]["data"]
        self.assertTrue(wait_until(lambda: alice.card(card_id)["title"].startswith("Ask Bob: "), 5))  # named by its id until the hub says who that is
        asked = alice.card(card_id)
        self.assertEqual((board.card_label(asked), asked.get("parent"), asked["state"], asked["title"]), ("W1", None, "idle", "Ask Bob: Can you check the release notes?"))
        self.assertTrue(wait_until(lambda: (waits()["title"], waits()["note"].get("onItsWay")) == ("Waits on Bob", None), 5))
        # board.py check and status say nothing about the incoming card, and no waiter would wake for it.
        check = bob.cli("check")
        self.assertEqual(check.stdout.splitlines()[0], "No findings.")
        self.assertNotIn("note-", bob.cli("status").stdout)
        self.assertEqual(board.owns(dict(card, id="note-" + note), "home", "home"), False)

        # Bob replies, takes it under his own card, and finishes with an answer.
        bob.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "streams", "doc_id": "b3", "data": {"no": 30, "title": "Bob's work"}}]})
        self.assertEqual(bob.call("POST", "/api/team/reply", {"card": "note-" + note, "text": "On it"})[0], 200)
        status, answer = bob.call("POST", "/api/team/take", {"card": "note-" + note, "under": "b3"})
        self.assertEqual(status, 200, answer)
        taken = bob.card("note-" + note)
        self.assertEqual((taken["state"], board.card_label(taken), taken["formerNo"]), ("idle", "W30.1", "W1"))
        self.assertEqual(bob.docs("items")["note-" + note]["data"]["status"], "closed")
        self.assertEqual(bob.call("POST", "/api/team/done", {"card": "note-" + note, "text": "Fixed two typos"})[0], 200)
        self.assertTrue(wait_until(lambda: waits()["note"]["status"]["bob"]["done"], 10))
        self.assertEqual([reply["text"] for reply in waits()["replies"]], ["On it", "Fixed two typos"])
        self.assertEqual(alice.call("POST", "/api/team/done", {"card": card_id, "item": sent["waits"], "seen": [reply["id"] for reply in waits()["replies"]]})[0], 200)
        lines = sorted((d["data"] for d in alice.docs("talk").values() if d["data"]["stream"] == card_id and d["data"]["who"] == "team"), key=lambda t: t["at"])
        self.assertEqual(sorted((t["by"]["name"], t["text"]) for t in lines), [("Bob", "Fixed two typos"), ("Bob", "On it"), ("Bob", "Took it")])
        # (The person's own lines are checked apart: the hub stamps seconds and this board milliseconds, so a sort within one second is not by time.)
        self.assertEqual({d["data"]["text"] for d in alice.docs("talk").values() if d["data"]["stream"] == card_id and d["data"]["who"] == "you"},
                         {"Sent to bob: Can you check the release notes?\nThey are in docs/.", "That is all."})
        self.assertEqual((waits()["status"], alice.card(card_id)["state"]), ("closed", "done"))
        # Each event landed once: nothing more after a restart of A's server, which replays nothing (lastSeq kept).
        count = len(alice.docs("talk"))
        alice.stop()
        alice.start()
        self.assertTrue(wait_until(lambda: alice.team_state() == "connected", 10))
        time.sleep(0.5)
        self.assertEqual(len(alice.docs("talk")), count)

    def test_b_offline_then_back(self):
        alice, bob = self.joined("Alice"), self.joined("Bob")
        bob.stop()
        result = alice.cli("team", "send", "--to", "bob", "--text", "While you were away", "--fyi")
        self.assertEqual(result.returncode, 0, result.stderr)
        note = json.loads(result.stdout)["note"]
        self.assertIsNone(json.loads(result.stdout)["tracking"])  # FYI keeps no tracking card by default
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/ping")[1]["team"]["outbox"] == 0, 10))
        bob.start()
        self.assertTrue(wait_until(lambda: "note-" + note in self.incoming(bob), 10))
        # Got it: done, and the sender, who kept no tracking card for an FYI, gets no card for it.
        self.assertEqual(bob.call("POST", "/api/team/done", {"card": "note-" + note})[0], 200)
        bob.stop()
        bob.start()
        self.assertTrue(wait_until(lambda: bob.team_state() == "connected", 10))
        time.sleep(1)
        self.assertEqual([c for c in bob.docs("streams") if c.startswith("note-")], ["note-" + note])
        self.assertEqual(bob.card("note-" + note)["state"], "done")
        self.assertEqual([c for c in alice.docs("streams") if c.startswith("reply-")], [])

    def test_hub_down_then_back(self):
        alice, bob = self.joined("Alice"), self.joined("Bob")
        port = self.hub.port
        self.hub.stop()
        self.assertTrue(wait_until(lambda: alice.team_state() == "retrying", 10))
        result = alice.cli("team", "send", "--to", "bob", "--text", "Sent while the hub was down", "--no-track")
        self.assertEqual(result.returncode, 0, result.stderr)
        note = json.loads(result.stdout)["note"]
        self.assertEqual(alice.call("GET", "/api/ping")[1]["team"]["outbox"], 1)
        self.assertEqual(json.loads((alice.board_dir / "outbox.json").read_text())[0]["body"]["text"], "Sent while the hub was down")
        self.hub.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.hub.root), "--port", str(port), "--host", "127.0.0.1"], stdout=subprocess.DEVNULL)
        self.assertTrue(wait_until(lambda: "note-" + note in self.incoming(bob), 70))
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/ping")[1]["team"]["outbox"] == 0, 10))
        # Once: the hub's log for Bob holds one note, though the outbox may have been posted again.
        events = [json.loads(line) for line in (self.hub.data / "events" / "bob.jsonl").read_text().splitlines()]
        self.assertEqual([e["type"] for e in events], ["note"])
        # Without a tracking card, Bob's answer lands on a small incoming card on A's board.
        bob.call("POST", "/api/team/done", {"card": "note-" + note, "text": "Seen, thanks"})
        self.assertTrue(wait_until(lambda: (alice.card("reply-" + note) or {}).get("state") == "incoming", 10))
        self.assertEqual(alice.docs("items")["reply-" + note]["data"]["title"], "Seen, thanks")
        self.assertEqual(alice.call("POST", "/api/team/done", {"card": "reply-" + note})[0], 200)
        self.assertEqual(alice.card("reply-" + note)["state"], "done")

    def test_group_note_with_mixed_answers(self):
        alice = self.joined("Alice")
        others = {name: self.joined(name) for name in ("Bob", "Cara", "Dan")}
        result = alice.cli("team", "send", "--to", "bob,cara,dan", "--text", "Who can review PR 12?")
        sent = older(alice, json.loads(result.stdout))
        note, track = sent["note"], sent["tracking"]
        self.assertTrue(all(wait_until(lambda m=m: "note-" + note in self.incoming(m), 10) for m in others.values()))
        self.assertTrue(wait_until(lambda: alice.card(track)["blocked"] == "Bob: sent, not opened yet\nCara: sent, not opened yet\nDan: sent, not opened yet", 5))
        others["Bob"].call("POST", "/api/team/take", {"card": "note-" + note})
        others["Cara"].call("POST", "/api/team/reply", {"card": "note-" + note, "text": "Not me this week", "all": True})
        others["Cara"].call("POST", "/api/team/done", {"card": "note-" + note})
        others["Dan"].call("POST", "/api/team/done", {"card": "note-" + note, "text": "Reviewed"})
        self.assertTrue(wait_until(lambda: alice.card(track)["blocked"] == "Bob: taken, no answer yet\nCara: answered\nDan: answered", 10), alice.card(track)["blocked"])
        # Cara's reply to all reached Bob's and Dan's note cards too.
        for name in ("Bob", "Dan"):
            self.assertTrue(wait_until(lambda m=others[name]: any(d["data"]["text"] == "Not me this week" for d in m.docs("talk").values()), 10))
        others["Bob"].call("POST", "/api/team/done", {"card": "note-" + note, "text": "Approved"})
        self.assertTrue(wait_until(lambda: alice.card(track)["team"]["status"]["bob"]["done"], 10))
        self.got_it(alice, track)
        self.assertEqual(alice.card(track)["state"], "done")
        self.assertRegex(alice.card(track)["summary"], r"^Bob marked it done at \d\d:\d\d UTC: Approved Cara marked it done at \d\d:\d\d UTC, after an answer\. Dan marked it done at \d\d:\d\d UTC: Reviewed$")

    def test_a_reply_brings_the_tracking_card_back(self):
        """A reply, or a done with an answer, sets the tracking card to you with an open item and Got it; Got it returns
        it to blocked while others still owe, else done. A take, and a done without text, change no state."""
        alice, bob, cara = self.joined("Alice"), self.joined("Bob"), self.joined("Cara")
        sent = older(alice, json.loads(alice.cli("team", "send", "--to", "bob,cara", "--text", "Who can review PR 12?").stdout))
        note, track = "note-" + sent["note"], sent["tracking"]
        self.assertTrue(wait_until(lambda: note in self.incoming(bob) and note in self.incoming(cara), 10))
        bob.call("POST", "/api/team/take", {"card": note})
        self.assertTrue(wait_until(lambda: alice.card(track).get("news") == "Bob took it", 10))
        self.assertEqual(alice.card(track)["state"], "blocked")
        self.assertNotIn(track, alice.docs("items"))

        bob.call("POST", "/api/team/reply", {"card": note, "text": "I can, after lunch"})
        self.assertTrue(wait_until(lambda: alice.card(track)["state"] == "you", 10))
        item = alice.docs("items")[track]["data"]
        self.assertEqual((item["askedBy"], item["status"], item["title"], item["blocks"], item["by"]["name"], item["passedOn"]),
                         ("team", "open", "Bob replied", [{"t": "p", "v": "I can, after lunch"}], "Bob", None))
        self.got_it(alice, track)
        self.assertEqual((alice.card(track)["state"], alice.card(track)["blocked"]), ("blocked", "Bob: answered, not done yet\nCara: sent, not opened yet"))
        self.assertEqual(alice.docs("items")[track]["data"]["status"], "closed")
        # A second Got it with nothing waiting is refused.
        self.assertEqual(alice.call("POST", "/api/team/done", {"card": track})[0], 409)

        cara.call("POST", "/api/team/done", {"card": note})  # no text: a line and news, still blocked
        self.assertTrue(wait_until(lambda: alice.card(track).get("news") == "Cara is done", 10))
        self.assertEqual((alice.card(track)["state"], alice.card(track)["blocked"]), ("blocked", "Bob: answered, not done yet\nCara: marked done, without an answer"))
        bob.call("POST", "/api/team/done", {"card": note, "text": "Approved"})
        self.assertTrue(wait_until(lambda: alice.card(track)["state"] == "you", 10))
        self.assertEqual((alice.docs("items")[track]["data"]["title"], alice.docs("items")[track]["data"]["status"]), ("Bob is done", "open"))
        self.got_it(alice, track)
        self.assertEqual(alice.card(track)["state"], "done")
        self.assertRegex(alice.card(track)["summary"], r"^Bob marked it done at \d\d:\d\d UTC: Approved Cara marked it done at \d\d:\d\d UTC, without an answer\.$")

    def test_presence(self):
        """Online: the board's link is connected and a page is open (seen in the last 5 minutes); idle: connected with
        no page; away: not connected, with when it was last seen."""
        # The roster comes from each board's cache of the hub: here it reads the hub every second.
        periods = mock.patch.dict("os.environ", {"RIVER_BOARD_TEAM_POLL_TEAM_SECONDS": "1", "RIVER_BOARD_TEAM_POLL_SECONDS": "1"})
        periods.start()
        self.addCleanup(periods.stop)
        alice, bob = self.joined("Alice"), self.joined("Bob")
        roster = lambda: {m["id"]: m for m in alice.call("GET", "/api/team")[1]["members"] or []}
        self.assertTrue(wait_until(lambda: roster().get("bob", {}).get("presence") == "idle", 10), roster())
        page = socket.create_connection(("127.0.0.1", bob.info["port"]), timeout=30)
        self.addCleanup(page.close)
        page.sendall(("GET /events?role=page&token=" + bob.info["token"] + " HTTP/1.1\r\nHost: 127.0.0.1:" + str(bob.info["port"]) + "\r\n\r\n").encode())
        # A card write wakes Bob's sender, which tells the hub at once instead of at its next 5 s cycle.
        self.assertTrue(wait_until(lambda: bob.call("GET", "/api/ping")[1]["pages"] == 1, 5))
        bob.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "Wake", "private": True}}]})
        self.assertTrue(wait_until(lambda: roster()["bob"]["presence"] == "online", 15), roster())
        # Alice's own page reads the roster through her board's server, which cached the names for her next note.
        self.assertEqual(alice.call("POST", "/api/team/send", {"to": ["bob"], "text": "Hi"})[0], 200)
        # (The talk line is written at the send and never again, unlike the title, which the hub's answer renames.)
        line = next(d["data"] for d in alice.docs("talk").values() if d["data"]["stream"].startswith("ask-"))
        self.assertEqual(line["text"], "Sent to Bob: Hi")
        bob.stop()
        self.assertTrue(wait_until(lambda: roster()["bob"]["presence"] == "away", 25), roster())
        self.assertRegex(roster()["bob"]["lastSeen"], r"^\d{4}-\d{2}-\d{2}T")

    def team_token(self, member):
        return json.loads((member.board_dir / "team.json").read_text())["token"]

    def test_an_event_that_fails_is_quarantined_and_the_next_applies(self):
        alice, bob = self.joined("Alice"), self.joined("Bob")
        # A card on Bob's board whose id differs only in case from the one the next note makes: its write is refused.
        bob.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "streams", "doc_id": "note-probenoteaaaa", "data": {"title": "Local"}}]})
        status, _ = self.hub.call("POST", "/api/send", {"clientId": "ProbeNoteAAAA", "to": ["bob"], "text": "The twin"}, token=self.team_token(alice))
        self.assertEqual(status, 200)
        result = alice.cli("team", "send", "--to", "bob", "--text", "After the bad one", "--no-track")
        note = json.loads(result.stdout)["note"]
        self.assertTrue(wait_until(lambda: "note-" + note in self.incoming(bob), 10), bob.call("GET", "/api/ping")[1]["team"])
        link = bob.call("GET", "/api/ping")[1]["team"]
        self.assertEqual(link["state"], "connected")
        self.assertTrue(link["quarantine"].startswith("1 hub event could not be applied"), link["quarantine"])
        kept = [json.loads(line) for line in (bob.board_dir / "team_quarantine.jsonl").read_text().splitlines()]
        self.assertEqual([(entry["seq"], json.loads(entry["event"])["note"]["text"]) for entry in kept], [(1, "The twin")])
        self.assertEqual(json.loads((bob.board_dir / "team_state.json").read_text())["lastSeq"], 2)

    def test_a_note_done_by_the_person_tells_the_sender_once_and_only_their_words(self):
        """The session's answer to the person on a taken note never goes to the sender (12-22), and no plain write finishes the
        note. The person's Done without a word tells the sender so, once, also after the card was opened again."""
        alice, bob = self.joined("Alice"), self.joined("Bob")
        sent = older(alice, json.loads(alice.cli("team", "send", "--to", "bob", "--text", "Fix the typo").stdout))
        card_id = "note-" + sent["note"]
        self.assertTrue(wait_until(lambda: card_id in self.incoming(bob), 10))
        self.assertEqual(bob.call("POST", "/api/team/take", {"card": card_id})[0], 200)
        self.assertTrue(wait_until(lambda: alice.card(sent["tracking"])["blocked"] == "Taken by Bob, no answer yet", 10))
        bob.call("POST", "/api/write", {"writes": [{"op": "add", "collection": "talk", "data": {"stream": card_id, "item": "", "who": "claude", "kind": "answer", "text": "For you only", "at": "2026-12-17T10:00:00Z"}}]})
        for said_so in (False, True):
            status, answer = bob.call("POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"state": "done"}}], "personSaidSo": said_so})
            self.assertEqual(status, 403)
            self.assertIn("the page asks them what to tell the sender", answer["error"])
        self.assertEqual(bob.call("POST", "/api/team/done", {"card": card_id})[0], 200)
        self.assertTrue(wait_until(lambda: alice.card(sent["tracking"])["state"] == "done", 10))
        self.assertRegex(alice.card(sent["tracking"])["summary"], r"^Bob marked it done at \d\d:\d\d UTC, without an answer\.$")
        self.assertEqual(bob.call("POST", "/api/reopen", {"card": card_id})[0], 200)
        self.assertEqual(bob.call("POST", "/api/team/done", {"card": card_id})[0], 200)
        time.sleep(1.5)
        self.assertEqual(bob.call("GET", "/api/ping")[1]["team"]["outbox"], 0)
        events = lambda: [e for e in map(json.loads, (self.hub.data / "events" / "alice.jsonl").read_text().splitlines())]
        self.assertEqual([(e.get("status"), e.get("text")) for e in events()], [("taken", None), ("done", None)])
        # Words given at a later Done still go out: the person typed them for the sender.
        self.assertEqual(bob.call("POST", "/api/reopen", {"card": card_id})[0], 200)
        self.assertEqual(bob.call("POST", "/api/team/done", {"card": card_id, "text": "Also in the docs"})[0], 200)
        self.assertTrue(wait_until(lambda: alice.card(sent["tracking"])["state"] == "you", 10))
        self.assertNotIn("For you only", json.dumps(events()))

    def test_a_removed_recipient_counts_as_left(self):
        alice, bob, _ = self.joined("Alice"), self.joined("Bob"), self.joined("Cara")
        sent = older(alice, json.loads(alice.cli("team", "send", "--to", "bob,cara", "--text", "Who has time?").stdout))
        self.assertTrue(wait_until(lambda: alice.card(sent["tracking"])["blocked"] == "Bob: sent, not opened yet\nCara: sent, not opened yet", 10))
        self.assertEqual(self.hub.command("remove", "cara").returncode, 0)
        self.hub.call("GET", "/api/hello")  # the hub settles the removal at its next request
        self.assertTrue(wait_until(lambda: alice.card(sent["tracking"])["blocked"] == "Bob: sent, not opened yet\nCara: left the team", 10))
        note = "note-" + sent["note"]
        self.assertTrue(wait_until(lambda: note in self.incoming(bob), 10))
        bob.call("POST", "/api/team/done", {"card": note, "text": "Me"})
        self.assertTrue(wait_until(lambda: alice.card(sent["tracking"])["state"] == "you", 10))
        self.got_it(alice, sent["tracking"])
        self.assertEqual(alice.card(sent["tracking"])["state"], "done")
        self.assertEqual(alice.card(sent["tracking"])["summary"], "Bob marked it done at " + alice.card(sent["tracking"])["team"]["status"]["bob"]["endedAt"][11:16] + " UTC: Me Cara left the team without an answer.")

    def test_a_removed_board_stops_sending(self):
        self.joined("Alice")
        bob = self.joined("Bob")
        self.assertEqual(self.hub.command("remove", "bob").returncode, 0)
        self.hub.call("GET", "/api/hello")  # settles the removal, which closes Bob's stream
        self.assertTrue(wait_until(lambda: bob.team_state() == "removed from the team", 20), bob.call("GET", "/api/ping")[1]["team"])
        result = bob.cli("team", "send", "--to", "alice", "--text", "Still here?")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("removed from the team", result.stderr)
        self.assertEqual(bob.call("GET", "/api/ping")[1]["team"]["outbox"], 0)

    def test_a_removed_board_hears_so_in_the_team_view(self):
        """The hub answers a removed member's roster request with 401: the Team view says the board was removed, not
        that the hub did not answer."""
        self.joined("Alice")
        bob = self.joined("Bob")
        self.assertEqual(bob.call("GET", "/api/team")[1]["rosterError"], "")
        self.assertEqual(self.hub.command("remove", "bob").returncode, 0)
        self.hub.call("GET", "/api/hello")
        self.assertTrue(wait_until(lambda: bob.team_state() == "removed from the team", 20))
        status, team = bob.call("GET", "/api/team")
        self.assertEqual((status, team["members"], team["rosterError"]), (200, None, "This board was removed from the team."))

    def test_second_join_is_refused(self):
        alice = self.joined("Alice")
        result = alice.cli("team", "join", self.hub.invite("Alice again"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("leave first", result.stderr)
        self.assertEqual(json.loads((alice.board_dir / "team.json").read_text())["memberId"], "alice")

    def test_leave(self):
        alice = self.joined("Alice")
        result = alice.cli("team", "leave")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["hubTold"], True)
        self.assertFalse((alice.board_dir / "team.json").exists())
        self.assertTrue(wait_until(lambda: alice.team_state() == "not joined", 5))
        self.assertEqual(self.hub.command("members").stdout, "")  # the hub removed Alice


if __name__ == "__main__":
    unittest.main()


import test_board  # noqa: E402  (its page helpers; it holds no test case of its own at module level that runs twice)


class LinkTest(unittest.TestCase):
    """The team link alone, without a hub or a board's server."""

    def setUp(self):
        self.board_dir = Path(tempfile.mkdtemp(prefix="team-link-"))
        self.addCleanup(shutil.rmtree, self.board_dir, ignore_errors=True)

    def test_https_links(self):
        secure = board_team.connection_to("https://hub.example:8443", 5)
        self.assertEqual((type(secure).__name__, secure.port), ("HTTPSConnection", 8443))
        self.assertEqual(board_team.connection_to("https://hub.example", 5).port, 443)
        self.assertEqual((type(board_team.connection_to("http://hub.example", 5)).__name__, board_team.connection_to("http://hub.example", 5).port), ("HTTPConnection", 80))
        link = board_team.TeamLink(None, self.board_dir, lambda: 0)
        for bad in ("ftp://hub.example/join/abc", "file:///join/abc", "hub.example/join/abc"):
            with self.assertRaises(board_team.Refused) as refused:
                link.join(bad)
            self.assertEqual(refused.exception.status, 400)

    def test_no_threads_without_a_team(self):
        before = threading.active_count()
        link = board_team.TeamLink(None, self.board_dir, lambda: 0)
        link.start()
        self.assertEqual((link.started, threading.active_count()), (False, before))

    def test_leave_waits_for_a_flush(self):
        team = {"hub": "http://127.0.0.1:9", "token": "t", "memberId": "a", "name": "A", "role": "member"}
        (self.board_dir / "team.json").write_text(json.dumps(team))
        (self.board_dir / "outbox.json").write_text(json.dumps([{"clientId": "reply-one", "path": "/api/reply", "body": {"clientId": "reply-one"}}]))
        link = board_team.TeamLink(None, self.board_dir, lambda: 0)
        posting, release = threading.Event(), threading.Event()

        def hub(hub_url, token, method, path, body=None, timeout=10):
            if path == "/api/reply":
                posting.set()
                release.wait(5)
            return 200, {}
        with mock.patch.object(board_team, "hub_request", hub):
            flush = threading.Thread(target=link.flush, args=(link.team(),))
            flush.start()
            self.assertTrue(posting.wait(5))
            leave = threading.Thread(target=link.leave)
            leave.start()
            time.sleep(0.3)
            self.assertTrue(leave.is_alive(), "leave did not wait for the flush under way")
            release.set()
            flush.join(5)
            leave.join(5)
        self.assertFalse((self.board_dir / "outbox.json").exists())
        self.assertFalse((self.board_dir / "team.json").exists())

    def test_the_team_views_roster_error_tells_no_answer_from_a_refusal(self):
        (self.board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "t", "memberId": "a", "name": "A", "role": "member"}))
        link = board_team.TeamLink(None, self.board_dir, lambda: 0)
        answers = {"down": ConnectionRefusedError(61, "Connection refused"), "403": (403, {"error": "this board may not read the roster"}),
                   "401": (401, {"error": "unknown member token"})}
        said = {}
        for name, answer in answers.items():
            def hub(hub_url, token, method, path, body=None, timeout=10, answer=answer):
                if isinstance(answer, Exception):
                    raise answer
                return answer
            with mock.patch.object(board_team, "hub_request", hub), self.assertRaises(board_team.Refused) as refused:
                link.roster()
            said[name] = board_team.roster_error(refused.exception)
        self.assertEqual(said, {"down": "The hub did not answer: [Errno 61] Connection refused",
                                "403": "The hub refused (403): this board may not read the roster",
                                "401": "This board was removed from the team."})


import board_cards  # noqa: E402
import board_server  # noqa: E402


class NoteLinkTest(unittest.TestCase):
    """The team link of Alice's board with a real store and no hub: hub events applied by hand, the hub's answers
    faked."""

    def setUp(self):
        self.board_dir = Path(tempfile.mkdtemp(prefix="team-notes-"))
        self.addCleanup(shutil.rmtree, self.board_dir, ignore_errors=True)
        (self.board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "t", "memberId": "alice", "name": "Alice", "role": "member"}))
        (self.board_dir / "team_state.json").write_text(json.dumps({"lastSeq": 0, "visibility": "private", "sharing": {"answer": "new-only", "at": "x"}}))
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.link = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.seq = 0
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w12", "data": {"no": 12, "title": "Release", "state": "running"}}])

    def card(self, card_id):
        doc = self.store.get("streams", card_id)
        return doc["data"] if doc else None

    def event(self, event):
        self.seq += 1
        self.link.apply(dict(event, seq=self.seq))

    def tracking(self, note_id, parent, status):
        """A tracking card of Alice's under `parent`, as send() makes it, with each recipient's status."""
        to = [{"id": member, "name": member.title()} for member in status]
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "track-" + note_id, "data": {
            "no": 12, "sub": len(self.store.docs["streams"]), "parent": parent, "title": "To Bob: check", "state": "blocked", "blocked": "Bob",
            "team": {"noteId": note_id, "role": "sender", "to": to, "fyi": False, "all": False,
                     "status": {member: dict({"name": member.title(), "taken": False, "answered": False, "done": False}, **fields) for member, fields in status.items()}}}}])

    def note_about(self, note_id, card_id="w12", member="alice", text="test", fyi=True):
        self.event({"type": "note", "note": {"id": note_id, "from": {"id": "bob", "name": "Bob"}, "to": [{"id": "alice", "name": "Alice"}], "text": text,
                                             "fyi": fyi, "at": "2026-12-20T14:10:00Z", "about": {"member": member, "card": card_id, "label": "W12", "title": "Release"}}})

    def test_a_note_about_my_card_lands_on_my_one_open_note_to_its_sender(self):
        self.tracking("n1", "w12", {"bob": {}})
        self.tracking("n0", "w12", {"bob": {"done": True}})  # finished by Bob: not a match
        self.note_about("n9")
        self.assertIsNone(self.card("note-n9"))
        track = self.card("track-n1")
        self.assertEqual((track["state"], track["news"], track["team"]["status"]["bob"]["answered"]), ("you", "Bob replied", True))
        item = self.store.get("items", "track-n1")["data"]
        self.assertEqual((item["title"], item["blocks"], item["status"]), ("Bob replied", [{"t": "p", "v": "test"}], "open"))
        lines = [d["data"] for d in self.store.docs["talk"].values() if d["data"]["stream"] == "track-n1"]
        self.assertEqual([(t["who"], t["by"]["name"], t["text"]) for t in lines], [("team", "Bob", "test")])
        self.assertEqual(self.card("track-n0").get("state"), "blocked")

    def test_a_reply_that_overtakes_the_answer_to_the_send_stays_unread(self):
        """The hub hands a note on before its own answer reaches the sender, so a quick reply can be there first."""
        bob = {"id": "bob", "name": "Bob"}
        for expects in (None, "answer"):
            with self.subTest(expects):
                track = "track-quick-" + str(expects)
                self.tracking("quick-" + str(expects), "w12", {"bob": {}})
                self.store.write([{"op": "update", "collection": "streams", "doc_id": track, "data": {"team": {"expects": expects}}}])
                self.event({"type": "reply", "noteId": "quick-" + str(expects), "from": bob, "text": "Yes, tomorrow"})
                self.link.on_sent("quick-" + str(expects), [bob])
                self.assertEqual((self.card(track)["state"], self.card(track)["team"]["status"]["bob"]["answered"], self.store.get("items", track)["data"]["status"]), ("you", True, "open"))
        # Without a reply the card says where each stands, as before.
        self.tracking("slow", "w12", {"bob": {}})
        self.link.on_sent("slow", [bob])
        self.assertEqual((self.card("track-slow")["state"], self.card("track-slow")["blocked"]), ("blocked", "Sent, not opened yet"))

    def test_a_stream_that_worked_is_opened_again_after_a_second(self):
        """It worked when it was open for a while, or an event came and its count was saved. A hub that cannot be reached, and a
        stream that ends at once, are tried less and less often: a folder that takes no writes would ask for one each second."""
        slept, clock = [], [1000.0]

        class Enough(BaseException):
            pass

        def sleep(seconds):
            slept.append(seconds)
            if len(slept) == 4:
                raise Enough()

        def stream(*lines, held=0):
            """A connection whose stream gives these lines, and ends after `held` seconds."""
            def readline():
                line = next(lines_left[0], b"")
                clock[0] += 0 if line else held
                return line

            def connect(hub, timeout):
                lines_left[0] = iter(lines)
                return mock.Mock(getresponse=lambda: mock.Mock(status=200, fp=mock.Mock(readline=readline)))
            lines_left = [None]
            return connect

        event = (b"id: 7\n", b'data: {"seq": 7, "type": "something new"}\n', b"\n")
        away, full = mock.Mock(side_effect=ConnectionRefusedError(61, "Connection refused")), mock.Mock(side_effect=OSError(28, "No space left on device"))
        for name, connect, update_state, waits in (("an event", stream(*event), self.link.update_state, [1, 1, 1, 1]), ("open for long", stream(held=30), self.link.update_state, [1, 1, 1, 1]),
                                                   ("no writes", stream(*event), full, [1, 2, 4, 8]), ("ends at once", stream(held=29), self.link.update_state, [1, 2, 4, 8]),
                                                   ("away", away, self.link.update_state, [1, 2, 4, 8])):
            with self.subTest(name):
                slept.clear()
                self.link.state = "not joined"
                with mock.patch.object(board_team, "connection_to", connect), mock.patch.object(self.link, "update_state", update_state), mock.patch.object(board_team.time, "sleep", sleep), \
                        mock.patch.object(board_team.time, "monotonic", lambda: clock[0]), self.assertRaises(Enough):
                    self.link.receive()
                self.assertEqual(slept, waits)

    def test_a_note_about_my_card_with_two_open_notes_or_none_gets_its_own_card(self):
        self.tracking("n1", "w12", {"bob": {}})
        self.tracking("n2", "w12", {"bob": {}, "cara": {}})
        self.note_about("n9")
        self.assertEqual(self.card("note-n9")["state"], "incoming")
        self.assertEqual((self.card("track-n1")["state"], self.card("track-n2")["state"]), ("blocked", "blocked"))
        # None: a note about a card with no tracking card under it, and one about a teammate's card.
        self.note_about("n10", card_id="w99")
        self.note_about("n11", member="cara")
        self.assertEqual((self.card("note-n10")["state"], self.card("note-n11")["state"]), ("incoming", "incoming"))

    def test_a_note_about_my_card_that_asks_for_an_answer_gets_its_own_card(self):
        """Only an FYI note links: one that asks for an answer keeps its own card, to be taken or done."""
        self.tracking("n1", "w12", {"bob": {}})
        self.note_about("n9", fyi=False)
        self.assertEqual(self.card("note-n9")["state"], "incoming")
        self.assertEqual(self.card("track-n1")["state"], "blocked")
        self.assertIsNone(self.store.get("items", "track-n1"))

    def test_a_reply_unarchives_the_tracking_card_and_a_replay_changes_nothing(self):
        self.tracking("n1", "w12", {"bob": {}})
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "track-n1", "data": {"archived": True}}])
        reply = {"type": "reply", "noteId": "n1", "fyi": False, "from": {"id": "bob", "name": "Bob"}, "text": "On it", "at": "2026-12-20T14:20:00Z", "seq": 41}
        self.link.apply(reply)
        self.assertEqual((self.card("track-n1")["state"], self.card("track-n1")["archived"]), ("you", False))
        self.link.done({"card": "track-n1"})
        self.link.apply(reply)  # the same hub event again, after Got it
        self.assertEqual(self.card("track-n1")["state"], "blocked")
        self.assertEqual(self.store.get("items", "track-n1")["data"]["status"], "closed")
        self.assertEqual(len([d for d in self.store.docs["talk"].values() if d["data"]["stream"] == "track-n1" and d["data"]["text"] == "On it"]), 1)

    def test_a_refused_reply_take_or_done_shows_on_the_note_card(self):
        self.event({"type": "note", "note": {"id": "n5", "from": {"id": "bob", "name": "Bob"}, "to": [{"id": "alice", "name": "Alice"}], "text": "Look", "fyi": False, "at": "2026-12-20T14:00:00Z"}})
        before = self.card("note-n5")["updatedAt"]
        (self.board_dir / "outbox.json").write_text(json.dumps([{"clientId": path, "path": "/api/" + path, "body": {"clientId": path, "noteId": "n5"}} for path in ("reply", "take", "done")]))
        time.sleep(0.01)
        with mock.patch.object(board_team, "hub_request", lambda *args, **kwargs: (409, {"error": "the note is closed"})):
            self.link.flush(self.link.team())
        lines = [d["data"]["text"] for d in self.store.docs["talk"].values() if d["data"]["stream"] == "note-n5" and d["data"]["who"] == "board"]
        self.assertEqual(lines, ["Not delivered: the hub refused a change for good (409): the note is closed"] * 3)
        self.assertGreater(self.card("note-n5")["updatedAt"], before)
        self.assertEqual(json.loads((self.board_dir / "outbox.json").read_text()), [])

    def test_take_under_a_card_takes_its_owner(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "b3", "data": {"no": 30, "title": "Review", "owner": "review"}},
                          {"op": "set", "collection": "streams", "doc_id": "plain", "data": {"no": 40, "title": "Plain"}}])
        for note_id in ("n6", "n7"):
            self.event({"type": "note", "note": {"id": note_id, "from": {"id": "bob", "name": "Bob"}, "to": [{"id": "alice", "name": "Alice"}], "text": "Look", "fyi": False, "at": "2026-12-20T14:00:00Z"}})
        self.link.take({"card": "note-n6", "under": "b3"})
        self.link.take({"card": "note-n7"})
        self.assertEqual((self.card("note-n6")["owner"], board.card_label(self.card("note-n6")), self.card("note-n6")["state"]), ("review", "W30.1", "idle"))
        self.assertIsNone(self.card("note-n7").get("owner"))
        # Move under: a team note's card takes the parent's owner too, another card keeps its own.
        for card_id in ("note-n7", "plain"):
            writes, _ = board_cards.move_under_writes(self.store.docs["streams"], card_id, "b3")
            self.store.write(writes)
        self.assertEqual((self.card("note-n7")["owner"], self.card("plain").get("owner")), ("review", None))

    def test_a_taken_note_fills_its_card_from_the_note(self):
        text = "The repository moves tonight.\n\nUse a fresh clone and tell me what is in progress."
        self.event({"type": "note", "note": {"id": "n8", "from": {"id": "bob", "name": "Bob"}, "to": [{"id": "alice", "name": "Alice"}], "text": text, "fyi": False, "at": "2026-12-24T15:01:30Z"}})
        self.link.take({"card": "note-n8"})
        card = self.card("note-n8")
        self.assertEqual(card["state"], "idle")
        self.assertEqual(card["blocks"], [{"t": "h", "v": "Note from Bob, 12-24 15:01 UTC"},
                                          {"t": "p", "v": "The repository moves tonight.", "theirs": True},
                                          {"t": "p", "v": "Use a fresh clone and tell me what is in progress.", "theirs": True}])
        self.assertGreaterEqual(card["blocksAt"], card["updatedAt"])  # the store stamps blocksAt as it writes them
        self.assertEqual(card["summary"], "Bob's note: The repository moves tonight.")
        self.assertEqual(card["news"], "Taken from Bob's note.")
        self.assertEqual(card["next"], "Read Bob's note in Summary and decide what to do with it.")

    def test_a_taken_note_keeps_what_its_card_already_says(self):
        self.event({"type": "note", "note": {"id": "n9", "from": {"id": "bob", "name": "Bob"}, "to": [{"id": "alice", "name": "Alice"}], "text": "Look", "fyi": False, "at": "2026-12-24T15:01:30Z"}})
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "note-n9", "data": {"summary": "Mine", "blocks": [{"t": "p", "v": "Kept"}]}}])
        written = self.card("note-n9")["blocksAt"]
        time.sleep(0.01)
        self.link.take({"card": "note-n9"})
        card = self.card("note-n9")
        self.assertEqual((card["summary"], card["blocks"], card["news"]), ("Mine", [{"t": "p", "v": "Kept"}], "Taken from Bob's note."))
        self.assertEqual(card["blocksAt"], written)  # the kept blocks keep their time
        self.assertEqual(board_notes.taken_card({}, {"blocks": []}), {})  # a note without words leaves the card as it is
        many = board_notes.taken_card({}, {"by": {"name": "Bob"}, "blocks": [{"t": "p", "v": "\n\n".join(str(n) for n in range(250))}]})
        self.assertEqual((len(many["blocks"]), many["blocks"][-1]["v"][:7]), (200, "198\n\n19"))  # what a hub takes on a shared card

    def test_the_waiter_wakes_once_for_each_new_ask_of_the_board_about_the_team(self):
        """What it says of a teammate's own words: test_passed_on_0550."""
        card = {"id": "w5", "no": 5, "title": "Release", "state": "you", "blockedBy": {"member": "bob", "card": "b1", "label": "W1"}}
        item = {"id": "unblock-w5", "stream": "w5", "askedBy": "team", "status": "open", "title": "Bob's W1 is done", "pushedAt": None, "kind": "team", "n": 1}
        data = lambda *items: {"meta": [], "streams": [card], "items": list(items)}
        woken = board.waiter_wake(data(item), "home", "home", {})
        self.assertEqual([(c["id"], i["id"]) for c, i in woken[6]], [("w5", "unblock-w5")])
        self.assertIsNone(board.waiter_wake(data(item), "review", "home", {}))  # only the home session's waiter
        self.assertIsNone(board.wake_reasons(data(item), "home", "home", {}))  # the Codex hooks, with no push, are not woken
        # Pushed, from before 0.34.1 (no pushedAt), or closed: no wake.
        before = {key: value for key, value in item.items() if key != "pushedAt"}
        for other in (dict(item, pushedAt="2026-12-20T14:11:00Z"), before, dict(item, status="closed")):
            self.assertIsNone(board.waiter_wake(data(other), "home", "home", {}), other)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            board.print_wake({}, [], [], None, None, {}, Path("."), woken[6])
        first, second = output.getvalue().splitlines()
        self.assertEqual(first, "1 team note waits for its phone push. echoReplies: off.")
        self.assertEqual(json.loads(second), {"teamNote": True, "ask": "W5-1", "card": "W5 Release", "item": "unblock-w5", "todo": board.NOTE_TODO + "unblock-w5"})


class TeamPageTest(unittest.TestCase):
    """The page's team parts under node, with the fake DOM of test_board.PageCodeTest."""

    FAKE_DOM = test_board.PageCodeTest.FAKE_DOM
    page_helpers = test_board.PageCodeTest.page_helpers
    run_page_code = test_board.PageCodeTest.run_page_code
    order_script = test_board.PageCodeTest.order_script

    def team_script(self):
        page = test_board.PAGE.read_text()
        names = ["whoName", "teamJoined", "teamCall", "underChoices", "underSelect", "teamItem", "answersHere", "heldLine", "heldBack", "isUnblockAsk", "teamControls", "replyToNote", "sendNoteReply", "takenNote",
                 "cardTeamButtons", "sendForm", "sendLabel", "receiverTicks", "namesOf", "reaches", "waitChoice", "sentWords", "memberName", "isNoteAnswer", "replyKeys", "moveForm", "hasNumber", "cardLabel", "telling", "pressId", "openPanel", "closePanel", "focusFirst"]
        return self.page_helpers(page) + "\n".join(test_board.page_function(name, page) for name in names) + """
FakeNode.prototype.addEventListener = function (type, handler) { (this.on = this.on || {})[type] = handler; };
FakeNode.prototype.setAttribute = function (k, v) { this[k] = v; };
Object.defineProperty(FakeNode.prototype, "firstChild", { get() { return this.children[0]; } });
const rich = (tag, cls, text) => el(tag, cls, text);
const renderBlocks = (blocks) => el("div", "blocks", blocks.map(b => b.v).join("|"));
const said = (who, text) => el("div", "said", who + ": " + text);
const drafts = {}, calls = [], passOn = (s, key, body) => { calls.push(["passOn", s.id, body]); };
const state = { canWrite: true, streams: [], items: [] };
let listening = { sessions: ["home"], home: "home" };
let team = { link: { state: "connected", memberId: "bob", name: "Bob" }, members: [{ id: "alice", name: "Alice" }, { id: "bob", name: "Bob" }, { id: "cara", name: "Cara" }] };
function render() {}
function fail(e) { calls.push(["fail", String(e)]); }
function clearSendFailure() {}
function sayBelow() {}
applyZone("UTC");
window = globalThis;
window.board = { team: {}, moveUnder: async (card, parent) => { calls.push(["moveUnder", card, parent]); } };
// A press carries an id of its own (test_page_0430.py checks it).
for (const action of ["take", "reply", "done", "send"]) window.board.team[action] = async ({ clientId, ...body }) => { calls.push([action, body]); return {}; };
const sendingTo = {}, movingUnder = {}, movingArea = {};
panel = null;
document.getElementById = () => null;
const repliedLine = () => null, showTaken = () => {};
const find = (node, test) => { if (!(node instanceof FakeNode)) return []; return (test(node) ? [node] : []).concat(...node.children.map(c => find(c, test))); };
const buttons = (node) => find(node, n => n.tag === "button").map(b => textOf(b));
const button = (node, label) => find(node, n => n.tag === "button" && textOf(n) === label)[0];
const tick = () => new Promise(r => setTimeout(r, 0));
const menuOf = (s) => { const row = el("div"); row.append(...cardTeamButtons(s)); return row; };
"""

    def test_note_items_offer_the_team_options(self):
        script = self.team_script() + """
const to = [{ id: "bob", name: "Bob" }, { id: "cara", name: "Cara" }];
const group = { id: "note-n1", no: 7, title: "From Alice: Review", state: "incoming", team: { noteId: "n1", role: "recipient", from: { id: "alice", name: "Alice" }, to, fyi: false } };
const fyi = { id: "note-n2", no: 8, title: "From Alice: FYI", state: "incoming", team: { noteId: "n2", role: "recipient", from: { id: "alice", name: "Alice" }, to: [to[0]], fyi: true } };
const answers = { id: "reply-n3", no: 9, title: "Answer from Cara", state: "incoming", team: { noteId: "n3", role: "answers" } };
const mine = { id: "w3", no: 3, title: "Bob's work", state: "running" };
const finished = { id: "w4", no: 4, title: "Old", state: "done" };
state.streams = [group, fyi, answers, mine, finished];
const item = (s, extra) => Object.assign({ id: s.id, stream: s.id, askedBy: "team", by: { id: "alice", name: "Alice" }, title: "Review PR 12", blocks: [{ t: "p", v: "Review PR 12 please" }], status: "open" }, extra);
(async () => {
  const groupItem = teamItem(item(group));
  const result = { group: buttons(groupItem), line: textOf(groupItem.children[1]), under: find(groupItem, n => n.tag === "option").map(o => o.value) };
  result.fyi = buttons(teamItem(item(fyi, { fyi: true })));
  result.answers = buttons(teamItem(item(answers, { fyi: true })));
  result.closed = buttons(teamItem(item(group, { status: "closed", reply: "Taken" })));
  // Make it a card, under W3, then the box's text as the answer.
  drafts["team:note-n1"] = { reply: "", under: "w3" };
  await button(teamItem(item(group)), "Make it a card").on.click(); await tick();
  drafts["team:note-n1"] = { reply: "Reviewed", under: "" };
  await button(teamItem(item(group)), "Answer").on.click(); await tick();
  await button(teamItem(item(fyi, { fyi: true })), "Read").on.click(); await tick();
  // An answer with an empty box sends nothing.
  drafts["team:note-n1"] = { reply: "  ", under: "" };
  await button(teamItem(item(group)), "Answer").on.click(); await tick();
  // The card made from it keeps Answer in the note box, with Done, and Reply to all in its Actions menu, and hands the note to the agent.
  const taken = Object.assign({}, group, { state: "idle" });
  state.items = [item(group, { status: "closed" })];
  result.taken = buttons(teamControls(taken, takenNote(taken)));
  drafts["team:note-n1"] = { reply: "Not this week", under: "" };
  await button(menuOf(taken), "Reply to all").on.click(); await tick();
  drafts["team:note-n1"] = { reply: "On it", under: "" };
  await button(teamControls(taken, takenNote(taken)), "Answer").on.click(); await tick();
  await button(teamControls(taken, takenNote(taken)), "Send the note to Claude").on.click();
  result.passed = buttons(teamControls(Object.assign({}, taken, { team: Object.assign({}, taken.team, { passedOn: "2026-12-27T10:00:00Z" }) }), takenNote(taken)));
  result.whoNames = [whoName({ who: "team", by: { name: "Alice" } }), whoName({ who: "claude" }), whoName({ who: "you" }), whoName({ who: "team" })];
  result.calls = calls;
  console.log(JSON.stringify(result));
})();
"""
        result = self.run_page_code(script)
        self.assertEqual(result["group"], ["Answer", "Make it a card"])
        self.assertEqual(result["line"], "From Alice to you, Cara. Alice waits for your answer.")
        # Under: not under a card, or one of the person's open numbered cards; never the note itself, a done card or another note.
        self.assertEqual(result["under"], ["", "w3"])
        self.assertEqual((result["fyi"], result["answers"], result["closed"]), (["Read"], ["Got it"], []))
        self.assertEqual(result["calls"], [["take", {"card": "note-n1", "under": "w3"}], ["done", {"card": "note-n1", "text": "Reviewed"}], ["done", {"card": "note-n2"}],
                                           ["reply", {"card": "note-n1", "text": "Not this week", "all": True}], ["reply", {"card": "note-n1", "text": "On it"}], ["passOn", "note-n1", {"item": "note-n1"}]])
        self.assertEqual(result["taken"], ["Send the note to Claude", "Answer", "Done..."])  # Done asks what to tell Alice
        self.assertEqual(result["passed"], ["Answer", "Done..."])
        self.assertEqual(result["whoNames"], ["Alice", "Claude", "You", "Teammate"])

    def test_send_and_move_forms(self):
        script = self.team_script() + """
const card = { id: "w12", no: 12, title: "Release", state: "running" }, teamKey = "this team";
const parent = { id: "w20", no: 20, title: "Parent", state: "idle" };
state.streams = [card, parent];
(async () => {
  const result = { offered: buttons(el("div", null)) };
  const row = el("div"); row.append(...cardTeamButtons(card)); result.offered = buttons(row);
  await button(row, "Send to...").on.click();
  let form = sendForm(card);
  result.people = buttons(form);
  result.disabledEmpty = button(form, "Send").disabled;
  await button(form, "Alice").on.click(); await button(sendForm(card), "Cara").on.click();
  // Typing in the box, with no new drawing, readies Send.
  form = sendForm(card);
  const box = find(form, n => n.tag === "textarea")[0];
  box.value = "Can you check this?"; box.on.input();
  result.readyAfterTyping = !button(form, "Send to 2 people").disabled;
  result.pressed = find(form, n => n.tag === "button" && n["aria-pressed"] === "true").map(textOf);
  await button(form, "Send to 2 people").on.click(); await tick();
  sendingTo.w12 = { to: "all", text: "Heads up", waits: false };
  await button(sendForm(card), "Send to everyone").on.click(); await tick();
  await button(row, "Move under...").on.click();
  movingUnder.w12.parent = "w20";
  await button(moveForm(card), "Move").on.click(); await tick();
  // Not on a team: no Send to....
  team = { link: { state: "not joined" } };
  const alone = el("div"); alone.append(...cardTeamButtons(parent)); result.alone = buttons(alone);
  result.calls = calls;
  console.log(JSON.stringify(result));
})();
"""
        result = self.run_page_code(script)
        self.assertEqual(result["offered"], ["Send to...", "Move under..."])
        self.assertEqual(result["people"], ["Everyone", "Alice", "Cara", "Send", "Cancel"])  # never yourself
        self.assertTrue(result["disabledEmpty"])
        self.assertTrue(result["readyAfterTyping"])
        self.assertEqual(result["pressed"], ["Alice", "Cara"])
        self.assertEqual(result["calls"], [["send", {"card": "w12", "to": ["alice", "cara"], "text": "Can you check this?", "fyi": False, "track": True, "expects": "answer"}],
                                           ["send", {"card": "w12", "to": "all", "text": "Heads up", "fyi": True, "track": False}],
                                           ["moveUnder", "w12", "w20"]])
        self.assertEqual(result["alone"], ["Move under..."])

    def test_a_reply_on_a_tracking_card_and_an_empty_reply(self):
        """A reply that brought the tracking card back has Got it alone; a reply with an empty box says so."""
        script = self.team_script() + """
const track = { id: "track-n4", no: 12, sub: 1, title: "To Bob: check", state: "you", team: { noteId: "n4", role: "sender", to: [{ id: "bob", name: "Bob" }], status: {} } };
const group = { id: "note-n1", no: 7, title: "From Alice: Review", state: "incoming", team: { noteId: "n1", role: "recipient", from: { id: "alice", name: "Alice" }, to: [{ id: "bob", name: "Bob" }, { id: "cara", name: "Cara" }], fyi: false } };
state.streams = [track, group];
const item = (s, extra) => Object.assign({ id: s.id, stream: s.id, askedBy: "team", by: { id: "bob", name: "Bob" }, title: "Bob replied", blocks: [{ t: "p", v: "Done by Friday" }], status: "open" }, extra);
const hint = (node) => find(node, n => n.tag === "span" && textOf(n) === "Write the answer first").length;
(async () => {
  const shown = teamItem(item(track));
  const result = { track: buttons(shown), line: textOf(shown.children[1]) };
  await button(shown, "Got it").on.click(); await tick();
  result.before = hint(teamItem(item(group)));
  drafts["team:note-n1"] = { reply: "  ", under: "" };
  await button(teamItem(item(group)), "Answer").on.click(); await tick();
  result.afterReply = hint(teamItem(item(group)));
  drafts["team:note-n1"] = { reply: "", under: "" };
  const taken = Object.assign({}, group, { state: "idle" });
  await button(menuOf(taken), "Reply to all").on.click(); await tick();
  result.afterAll = hint(teamControls(taken, takenNote(taken)));
  result.calls = calls;
  console.log(JSON.stringify(result));
})();
"""
        result = self.run_page_code(script)
        self.assertEqual((result["track"], result["line"]), (["Got it"], "From Bob, on your note."))
        self.assertEqual((result["before"], result["afterReply"], result["afterAll"]), (0, 1, 1))
        self.assertEqual(result["calls"], [["done", {"card": "track-n4", "seen": ["undefined bob"]}]])  # the empty replies sent nothing

    def test_move_under_leaves_out_the_current_parent_and_says_why_a_move_is_refused(self):
        script = self.team_script() + """
const parent = { id: "w20", no: 20, title: "Parent", state: "idle" };
const other = { id: "w30", no: 30, title: "Other", state: "idle" };
const child = { id: "w20a", no: 20, sub: 1, parent: "w20", title: "Child", state: "idle", team: { role: "recipient", noteId: "n1" } };
state.streams = [parent, other, child];
window.board.moveUnder = async (card, under) => { calls.push(["moveUnder", card, under]); throw new Error(card + " is already under " + under); };
(async () => {
  const result = { choices: underChoices(child).map(c => c.id), options: find(moveForm(Object.assign(movingUnder, { w20a: { parent: "" } }) && child), n => n.tag === "option").map(o => o.value) };
  movingUnder.w20a = { parent: "w30" };
  await button(moveForm(child), "Move").on.click(); await tick();
  result.said = find(moveForm(child), n => n.tag === "span" && n.className === "wait").map(textOf);
  result.calls = calls;
  console.log(JSON.stringify(result));
})();
"""
        result = self.run_page_code(script)
        self.assertEqual((result["choices"], result["options"]), (["w30"], ["", "w30"]))
        self.assertEqual(result["said"], ["Not moved: w20a is already under w30."])
        self.assertEqual(result["calls"], [["moveUnder", "w20a", "w30"]])  # no "fail": the banner for lost text stays out

    def test_every_incoming_note_counts_as_needs_you(self):
        """An incoming note, FYI included, and a tracking card a reply brought back count in the header chip, the tab
        title, the app badge, the card's Needs you tab and its frame."""
        script = self.order_script() + "".join(test_board.page_function(name) for name in ["renderBar", "cardTabs"]) + """
const nodes = {};
document.getElementById = (id) => nodes[id] || (nodes[id] = Object.assign(new FakeNode("div"), { replaceChildren(...n) { this.children = []; this.append(...n); } }));
const boardTitle = () => "Board";
let badge = null;
Object.defineProperty(globalThis, "navigator", { value: { setAppBadge: async (n) => { badge = n; }, clearAppBadge: async () => { badge = 0; } }, configurable: true });
function sessionStatus() { return { text: "", look: "", title: "" }; }
function drawMirror() {} function drawLastChange() {} function fitHeader() {} function drawSessionLines() {} function boardTabs() { return []; }
const pinsOn = false;
const card = (id, state, team) => ({ id, no: 1, title: id, state, team });
state.streams = [card("note-fyi", "incoming", { role: "recipient", fyi: true }), card("note-ask", "incoming", { role: "recipient", fyi: false }),
                 card("track-n1", "you", { role: "sender" }), card("w1", "idle")];
state.talk = []; state.pins = [];
state.items = state.streams.filter(s => s.team).map(s => ({ id: s.id, stream: s.id, askedBy: "team", status: "open", fyi: s.team.fyi }));
renderBar();
const fyi = state.streams[0];
console.log(JSON.stringify({ chip: nodes.needChip.textContent, hidden: nodes.needChip.hidden, title: document.title, badge,
                             tab: cardTabs(fyi, facts(fyi), [])[1], frame: frameClasses(fyi, facts(fyi)) }));
"""
        result = self.run_page_code(script)
        self.assertEqual((result["chip"], result["hidden"], result["title"], result["badge"]), ("3 need you", False, "(3) Board", 3))
        self.assertEqual(result["tab"], ["needs", "Needs you", 1, True])
        self.assertTrue(result["frame"].startswith(" need st-incoming"), result["frame"])

    def test_grip_level_keys(self):
        """→ on a card's grip moves it under the nearest card above it in its own group (its state's) at its own level,
        ← moves it out one level and saves no order (the card keeps its place since 0.39.0), and Enter opens the card
        with its Move under picker focused."""
        page = test_board.PAGE.read_text()
        consts = [line for line in page.splitlines() if line.startswith("const STATE_ORDER")]
        names = ["canMoveUnder", "levelKey", "groupShown", "stateKey"]
        script = self.team_script() + "\n".join(consts) + "\n" + "".join(test_board.page_function(name) for name in names) + """
window.board.moveOut = async (card) => { calls.push(["moveOut", card]); };
const expanded = {}, focused = [], manualOn = true;
const saveOrder = (ids) => calls.push(["saveOrder", ids]);
const card = (id, fields) => Object.assign({ id, title: id, state: "idle" }, fields);
// On the page, in this order: w40 (running) sits between the idle cards, in a group of its own.
state.streams = [card("w20", { no: 20 }), card("w20a", { no: 20, sub: 1, parent: "w20" }), card("w40", { no: 40, state: "running" }),
                 card("w30", { no: 30 }), card("w20b", { no: 20, sub: 2, parent: "w20" }), card("note", { no: 31, state: "incoming" })];
const liveCards = () => state.streams.map(s => ({ dataset: { stream: s.id } }));
const byId = (id) => state.streams.find(s => s.id === id);
document.getElementById = (id) => id === "under-w30" ? { focus: () => focused.push(id) } : null;
(async () => {
  for (const [id, key] of [["w30", "ArrowRight"], ["w20b", "ArrowRight"], ["w20a", "ArrowRight"], ["w20", "ArrowRight"], ["w40", "ArrowRight"],
                           ["w20a", "ArrowLeft"], ["w30", "ArrowLeft"]]) levelKey(byId(id), key);
  await tick();
  levelKey(byId("w30"), "Enter");
  const result = { calls, expanded, movingUnder, focused, incoming: canMoveUnder(byId("note")), idleGroup: groupShown(byId("w30")).map(s => s.id) };
  delete window.board.moveOut;
  result.withoutMoveOut = canMoveUnder(byId("w30"));
  console.log(JSON.stringify(result));
})();
"""
        result = self.run_page_code(script)
        self.assertEqual(result["idleGroup"], ["w20", "w20a", "w30", "w20b"])
        # w30 goes under w20, not under w40, the nearer card above it in another group. w20a has no card above it at its
        # level in its group, w20 and w40 none at all, and w30 is not under a card: no call for those. ← writes no order.
        self.assertEqual(result["calls"], [["moveUnder", "w30", "w20"], ["moveUnder", "w20b", "w20a"], ["moveOut", "w20a"]])
        self.assertEqual((result["expanded"], result["movingUnder"], result["focused"]), ({"w30": True}, {"w30": {"parent": ""}}, ["under-w30"]))
        self.assertEqual((result["incoming"], result["withoutMoveOut"]), (False, False))
        # orderAfterMoveOut placed a card after the family it left; with no families on the page it is gone.
        self.assertNotIn("orderAfterMoveOut", page)

    def test_incoming_sorts_first_with_its_own_colour(self):
        script = self.order_script() + test_board.page_function("whyNoReminder") + """
const card = (id, state, fields) => Object.assign({ id, title: id, state }, fields);
state.streams = [card("idle", "idle"), card("you", "you"), card("note", "incoming"), card("run", "running"), card("done", "done")];
const order = state.streams.slice().sort(streamOrder).map(s => s.id);
const note = state.streams[2];
console.log(JSON.stringify({ order, key: stateKey(note), frame: frameClasses(note, facts(note)), dim: dimmed(note, facts(note)), remind: whyNoReminder(note, false) }));
"""
        result = self.run_page_code(script)
        self.assertEqual(result["order"], ["note", "you", "run", "idle", "done"])
        self.assertEqual((result["key"], result["frame"], result["dim"]), ("incoming", " st-incoming wasread", False))
        self.assertEqual(result["remind"], "the card is a team note")
        page = test_board.PAGE.read_text()
        self.assertIn(".st-incoming { --state-c: var(--pink); }", page)
        self.assertIn(".pill.incoming {", page)
