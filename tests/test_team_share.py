"""Tests for shared cards on team boards (team phase 2): a hub and boards on loopback, and the team link alone.
Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_share.py
"""

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_board
from test_hub import HubFixture, wait_until
from test_team import SKILL, Board, board_environment

sys.path.insert(0, str(SKILL))
import board_server  # noqa: E402
import board_cards  # noqa: E402
import board_share  # noqa: E402
import board_team  # noqa: E402

GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
SYNC = 15  # seconds: a put waits 5 s of quiet, then the sender's next cycle


def write(member, card_id, **data):
    op = "update" if card_id in member.docs("streams") else "set"
    status, answer = member.call("POST", "/api/write", {"writes": [{"op": op, "collection": "streams", "doc_id": card_id, "data": data}], "personSaidSo": True, "page": True})
    assert status == 200, answer
    return answer


def seen(viewer, member):
    """The ids of a member's cards a teammate's page sees, through its own board's server."""
    status, answer = viewer.call("GET", "/api/team/cards?member=" + member)
    return sorted(card["id"] for card in answer.get("cards", [])) if status == 200 else None


def link(member):
    return member.call("GET", "/api/ping")[1]["team"]


class SharingTest(unittest.TestCase):
    """A hub, Alice (admin), Bob and Cara."""

    def setUp(self):
        board_environment(self)
        self.hub = HubFixture(self).start()

    def joined(self, name, role="member", cards=()):
        member = Board(self, name).start()
        for card_id, data in cards:
            write(member, card_id, **data)
        result = member.cli("team", "join", self.hub.invite(name, role), "--tz", "Europe/London")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["sharing"], "waits for your choice on the team's tab")
        self.assertTrue(wait_until(lambda: member.team_state() == "connected", 10))
        ignored = set((member.board_dir / ".gitignore").read_text().splitlines())
        self.assertTrue({"team_shared.json", "team_removals.json"} <= ignored, ignored)
        return member

    def answered(self, member, *args):
        result = member.cli("team", "share", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def ledger_matches_hub(self, member, member_id):
        ledger = json.loads((member.board_dir / "team_shared.json").read_text())
        on_hub = {path.stem: json.loads(path.read_text())["hash"] for path in (self.hub.data / "cards" / member_id).glob("*.json")}
        return {card_id: entry["hash"] for card_id, entry in ledger.items() if entry.get("hash")} == on_hub

    def test_share_edit_private_archive_delete_and_held_back(self):
        alice = self.joined("Alice", "admin", [("w1", {"no": 1, "title": "Parent", "state": "running"}),
                                               ("w1a", {"no": 1, "sub": 1, "parent": "w1", "title": "Child", "state": "idle"}),
                                               ("w2", {"no": 2, "title": "Other", "state": "blocked", "blocked": "IT"}),
                                               ("w3", {"no": 3, "title": "Third", "state": "done"})])
        bob = self.joined("Bob")
        # Nothing is shared before the answer.
        time.sleep(2)
        self.assertEqual(seen(bob, "alice"), [])
        self.assertEqual(link(alice)["sharing"], "asking")
        self.assertEqual(self.answered(alice, "--all")["sharing"], "on")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w1", "w1a", "w2", "w3"], 10), seen(bob, "alice"))
        # An edit goes out after the debounce.
        write(alice, "w2", title="Other, renamed")
        self.assertTrue(wait_until(lambda: bob.call("GET", "/api/team/card?member=alice&id=w2")[1].get("card", {}).get("title") == "Other, renamed", SYNC))
        # Private on the parent removes it and its child at once, with no debounce.
        started = time.monotonic()
        write(alice, "w1", private=True)
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w2", "w3"], 5), seen(bob, "alice"))
        self.assertLess(time.monotonic() - started, 0.5)  # under the 0.5 s of quiet board_environment sets
        # A new child of the private parent stays private with it.
        write(alice, "w1b", no=1, sub=2, parent="w1", title="New child", state="running")
        # Archive and delete remove.
        write(alice, "w3", archived=True)
        self.assertEqual(alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": "w2"}]})[0], 200)
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == [], 5), seen(bob, "alice"))
        # A card that turns held back is removed, and says why on Alice's board; the token never reaches the hub.
        write(alice, "w4", no=4, title="Fourth", state="running")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w4"], SYNC), seen(bob, "alice"))
        write(alice, "w4", blocks=[{"t": "code", "v": "export GH=" + GITHUB_TOKEN}])
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == [], 5))
        # Alice's board writes the mark once the hub has answered, so Bob may see the card go a moment before.
        self.assertTrue(wait_until(lambda: link(alice)["marks"]["w4"]["status"] == "held", 5), link(alice)["marks"])
        mark = link(alice)["marks"]["w4"]
        self.assertEqual((mark["status"], mark["reason"], [f["approvable"] for f in mark["findings"]]), ("held", "looks like a GitHub token in a code block", [True]))
        time.sleep(1)
        self.assertNotIn("w1b", seen(bob, "alice"))
        leaked = [path for path in self.hub.root.rglob("*") if path.is_file() and GITHUB_TOKEN in path.read_text(errors="replace")]
        self.assertEqual(leaked, [])
        # Share anyway approves the findings shown, and only those: a second token added later holds the card again.
        status, _ = alice.call("POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w4",
                                                                 "data": {"shareAnyway": {"at": "2026-12-17T23:00:00Z", "findings": [mark["findings"][0]["id"]]}}}], "page": True})
        self.assertEqual(status, 200)
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w4"], SYNC), seen(bob, "alice"))
        other = "ghp_" + "Q7x2Lm9Pz4" * 3 + "Rt0Abc"
        write(alice, "w4", blocks=[{"t": "code", "v": "export GH=" + GITHUB_TOKEN}, {"t": "code", "v": "export GH2=" + other}])
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == [], SYNC), seen(bob, "alice"))
        self.assertTrue(wait_until(lambda: link(alice)["marks"]["w4"]["status"] == "held", 5), link(alice)["marks"])
        self.assertEqual(len(link(alice)["marks"]["w4"]["findings"]), 1)
        write(alice, "w4", blocks=[{"t": "code", "v": "export GH=" + GITHUB_TOKEN}])
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w4"], SYNC), seen(bob, "alice"))
        self.assertTrue(wait_until(lambda: self.ledger_matches_hub(alice, "alice"), 5))

    def test_hub_down_then_up_and_wiped_then_restored_by_reconcile(self):
        alice = self.joined("Alice", "admin", [("w1", {"no": 1, "title": "One", "state": "running"}), ("w2", {"no": 2, "title": "Two", "state": "idle"})])
        bob = self.joined("Bob")
        self.answered(alice, "--all")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w1", "w2"], 10))
        self.hub.stop()
        self.assertTrue(wait_until(lambda: alice.team_state() == "retrying", 10))
        write(alice, "w2", title="Two, changed while the hub was down")
        write(alice, "w3", no=3, title="Three", state="idle")
        self.assertEqual(alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": "w1"}]})[0], 200)
        shutil.rmtree(self.hub.data / "cards")
        self.hub.restart()
        # Hidden until Alice's board reconciles, then her cards as they stand now.
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w2", "w3"], 70), seen(bob, "alice"))
        self.assertEqual(bob.call("GET", "/api/team/card?member=alice&id=w2")[1]["card"]["title"], "Two, changed while the hub was down")
        self.assertTrue(wait_until(lambda: self.ledger_matches_hub(alice, "alice"), 5))

    def test_the_three_answers(self):
        """After a join (0.48.0) a card ticked public before it counts as one with no tick: the tick may be from another
        team. A private tick stays."""
        cards = [("w1", {"no": 1, "title": "Plain", "state": "running", "updatedAt": "2026-12-01T00:00:00Z"}),
                 ("w2", {"no": 2, "title": "Ticked public", "state": "idle", "private": False}),
                 ("w3", {"no": 3, "title": "Ticked private", "state": "idle", "private": True})]
        alice = self.joined("Alice", "admin", cards)
        bob = self.joined("Bob", cards=cards)
        cara = self.joined("Cara", cards=cards)
        self.answered(alice, "--new-only")
        plain = alice.card("w1")
        self.assertEqual((plain["private"], plain["updatedAt"]), (True, "2026-12-01T00:00:00Z"))  # nothing shows as new
        self.assertEqual((alice.card("w2")["private"], alice.card("w3")["private"]), (True, True))
        write(alice, "w4", no=4, title="New after the answer", state="running")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w4"], SYNC), seen(bob, "alice"))
        self.answered(bob, "--all")
        self.assertTrue(wait_until(lambda: seen(alice, "bob") == ["w1", "w2"], 10), seen(alice, "bob"))
        status, answer = cara.call("POST", "/api/team/share", {"answer": "choose", "cards": ["w1"], "page": True})
        self.assertEqual((status, answer["ticked"]), (200, 1))  # w1 is chosen and shares by default; w2 is not chosen
        self.assertTrue(wait_until(lambda: seen(alice, "cara") == ["w1"], 10), seen(alice, "cara"))

    def test_a_restore_asks_again_and_shares_nothing_new_until_answered(self):
        alice = self.joined("Alice", "admin", [("w1", {"no": 1, "title": "One", "state": "running"})])
        bob = self.joined("Bob")
        self.answered(alice, "--all")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w1"], 10))
        status, _ = alice.call("POST", "/api/write", {"restore": True, "writes": [{"op": "set", "collection": "streams", "doc_id": "w9",
                                                                                   "data": {"no": 9, "title": "Restored", "state": "idle"}}]})
        self.assertEqual(status, 200)
        self.assertEqual((link(alice)["sharing"], link(alice)["ask"]), ("asking", "restore"))
        time.sleep(3)  # a put goes out 0.5 s after the last change in these tests (board_environment)
        self.assertEqual(seen(bob, "alice"), ["w1"])
        self.answered(alice, "--all")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w1", "w9"], 10))

    def test_a_restore_on_a_private_team_shares_nothing_until_answered(self):
        # On a private team only a public tick shares a card, and the person gives it before the answer. (A snapshot opens no card: test_team_faults_0592.)
        alice = self.joined("Alice", "admin", [("w1", {"no": 1, "title": "One", "state": "running", "private": False})])
        bob = self.joined("Bob")
        self.answered(alice, "--all")
        self.assertEqual(alice.cli("team", "visibility", "private").returncode, 0)
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w1"], SYNC), seen(bob, "alice"))
        write(alice, "w1", private=None)
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == [], SYNC), seen(bob, "alice"))
        status, _ = alice.call("POST", "/api/write", {"restore": True, "writes": [{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"title": "Restored"}}]})
        self.assertEqual(status, 200)
        write(alice, "w1", private=False)
        self.assertEqual((link(alice)["sharing"], link(alice)["ask"]), ("asking", "restore"))
        time.sleep(3)  # a put goes out 0.5 s after the last change in these tests (board_environment)
        self.assertEqual(seen(bob, "alice"), [])
        self.answered(alice, "--all")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w1"], SYNC), seen(bob, "alice"))

    def test_hebrew_cards_go_out_as_utf8_under_the_hubs_limit(self):
        # The review's probe: ASCII escaping made 500 KB of Hebrew 1.4 MB on the wire, over the hub's 1 MB.
        hebrew = [("h" + str(n), {"no": n + 1, "title": "כרטיס " + str(n), "state": "idle", "blocks": [{"t": "p", "v": "שלום " * 5000}]}) for n in range(10)]
        alice = self.joined("Alice", "admin", hebrew)
        bob = self.joined("Bob")
        self.answered(alice, "--all")
        self.assertTrue(wait_until(lambda: len(seen(bob, "alice")) == 10, SYNC), seen(bob, "alice"))
        self.assertTrue(wait_until(lambda: self.ledger_matches_hub(alice, "alice"), 5))

    def test_visibility_switch_each_way(self):
        alice = self.joined("Alice", "admin", [("w1", {"no": 1, "title": "Alice's", "state": "running"})])
        bob = self.joined("Bob", cards=[("b1", {"no": 1, "title": "Bob's", "state": "running"}),
                                        ("b2", {"no": 2, "title": "Bob's public", "state": "idle", "private": False})])
        self.answered(alice, "--all")
        self.answered(bob, "--all")
        self.assertTrue(wait_until(lambda: seen(alice, "bob") == ["b1", "b2"], 10))
        self.assertNotEqual(bob.cli("team", "visibility", "private").returncode, 0)  # members may not
        result = alice.cli("team", "visibility", "private")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Bob's card with no tick goes; his public tick is put again under the new setting.
        self.assertTrue(wait_until(lambda: seen(alice, "bob") == ["b2"], SYNC), seen(alice, "bob"))
        self.assertTrue(wait_until(lambda: link(bob)["visibility"] == "private", 5))
        self.assertEqual(link(bob)["sharing"], "on")
        self.assertEqual(alice.cli("team", "visibility", "public").returncode, 0)
        # Private to public: each board asks again, and nothing new is shared meanwhile.
        self.assertTrue(wait_until(lambda: (link(bob)["sharing"], link(bob)["ask"]) == ("asking", "public"), 10))
        self.assertEqual((link(alice)["sharing"], link(alice)["ask"]), ("asking", "public"))
        time.sleep(3)
        self.assertEqual(seen(alice, "bob"), [])  # b2 was put under "private": hidden until put again
        self.answered(bob, "--all")
        self.assertTrue(wait_until(lambda: seen(alice, "bob") == ["b1", "b2"], 10), seen(alice, "bob"))
        self.assertEqual(link(bob)["quarantine"], "")

    def test_leave_with_the_hub_down_completes_when_it_is_back(self):
        alice = self.joined("Alice", "admin")
        bob = self.joined("Bob", cards=[("b1", {"no": 1, "title": "Bob's", "state": "running"})])
        self.answered(bob, "--all")
        self.assertTrue(wait_until(lambda: seen(alice, "bob") == ["b1"], 10))
        self.hub.stop()
        result = bob.cli("team", "leave")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["pending"], "Leaving, waiting for the hub")
        self.assertEqual((link(bob)["sharing"], link(bob)["leaving"]), ("leaving", True))
        self.assertTrue((bob.board_dir / "team.json").exists())
        self.hub.restart()
        self.assertTrue(wait_until(lambda: not (bob.board_dir / "team.json").exists(), 70))
        self.assertFalse((self.hub.data / "cards" / "bob").exists())
        # The board deletes its team files one after the other, team.json first.
        self.assertTrue(wait_until(lambda: not (bob.board_dir / "team_shared.json").exists(), 5))
        # Alice's board drops Bob once its copy of the roster catches up: the leave reaches it as events or at the
        # next roster poll, so wait for it rather than expect it at once.
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/team/cards?member=bob")[0] == 404, 70))

    def test_a_note_about_a_card_and_refused_once_it_turns_private(self):
        alice = self.joined("Alice", "admin", [("w12", {"no": 12, "title": "Collector batch limit", "state": "running"})])
        bob = self.joined("Bob")
        self.answered(alice, "--all")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w12"], 10))
        status, sent = bob.call("POST", "/api/team/send", {"to": ["alice"], "text": "Is 4 MB enough?", "about": {"member": "alice", "card": "w12"}})
        self.assertEqual(status, 200, sent)
        note = "note-" + sent["note"]
        self.assertTrue(wait_until(lambda: alice.card(note) is not None, 10))
        card = alice.card(note)
        self.assertEqual((card["title"], card["team"]["about"]["card"], card["team"]["about"]["mine"]), ("About your W12: Collector batch limit", "w12", True))
        write(alice, "w12", private=True)
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == [], 5))
        status, sent = bob.call("POST", "/api/team/send", {"to": ["alice"], "text": "And now?", "about": {"member": "alice", "card": "w12"}})
        self.assertEqual(status, 200)
        waits = lambda: bob.docs("items")[sent["waits"]]["data"]
        self.assertTrue(wait_until(lambda: waits()["title"] == "Your note was not sent", 10), waits())
        self.assertIn("not shared", str(waits()["blocks"]))

    def test_a_note_about_my_card_answers_my_open_note_to_its_sender(self):
        """W12 waits for Bob's answer to Alice's note. Bob's note about W12, from the Team page, comes to it as that answer, and no card of
        its own is made."""
        alice = self.joined("Alice", "admin", [("w12", {"no": 12, "title": "Collector batch limit", "state": "running"})])
        bob = self.joined("Bob")
        self.answered(alice, "--all")
        self.assertTrue(wait_until(lambda: seen(bob, "alice") == ["w12"], 10))
        sent = json.loads(alice.cli("team", "send", "--to", "bob", "--text", "Can you check the limit?", "--card", "w12").stdout)
        wait = lambda: alice.docs("items")[sent["waits"]]["data"]
        self.assertTrue(wait_until(lambda: not wait()["note"]["onItsWay"], 10))
        status, about = bob.call("POST", "/api/team/send", {"to": ["alice"], "text": "test", "fyi": True, "about": {"member": "alice", "card": "w12"}})
        self.assertEqual(status, 200, about)
        self.assertTrue(wait_until(lambda: wait()["status"] == "open", 10), wait())
        self.assertEqual((wait()["stream"], wait()["blocks"]), ("w12", [{"t": "p", "v": "test"}]))
        self.assertIsNone(alice.card("note-" + about["note"]))

    def test_gitignore_repaired_on_start(self):
        alice = self.joined("Alice", "admin")
        alice.stop()
        (alice.board_dir / ".gitignore").write_text("team.json\n")
        alice.start()
        ignored = lambda: set((alice.board_dir / ".gitignore").read_text().splitlines())
        self.assertTrue(wait_until(lambda: set(board_team.TEAM_FILES) <= ignored(), 5), ignored())


class ShareLinkTest(unittest.TestCase):
    """The team link alone, with a real store and a fake hub."""

    def setUp(self):
        self.board_dir = Path(tempfile.mkdtemp(prefix="team-share-"))
        self.addCleanup(shutil.rmtree, self.board_dir, ignore_errors=True)
        (self.board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "member-token-xyz", "memberId": "a", "name": "A", "role": "member"}))
        (self.board_dir / "team_state.json").write_text(json.dumps({"lastSeq": 0, "visibility": "public", "sharing": {"answer": "all", "at": "x"}}))
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.link = board_team.TeamLink(self.store, self.board_dir, lambda: 0)

    def test_a_removal_goes_out_while_the_outbox_holds_a_failing_note(self):
        (self.board_dir / "team_shared.json").write_text(json.dumps({"w1": {"hash": "h1", "status": "shared", "reason": None}}))
        (self.board_dir / "outbox.json").write_text(json.dumps([{"clientId": "failingnote1", "path": "/api/send", "body": {"clientId": "failingnote1"}}]))
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "private": True}}])
        self.assertEqual(json.loads((self.board_dir / "team_removals.json").read_text()), ["w1"])
        self.assertTrue(self.link.pending())
        posted = []

        def hub(hub_url, token, method, path, body=None, timeout=10):
            posted.append((path, body))
            if path == "/api/send":
                return 503, {"error": "busy"}
            return 200, {"hashes": {}, "dropped": body.get("drop", []), "refused": {}}
        with mock.patch.object(board_team, "hub_request", hub):
            team = self.link.team()
            self.link.send_removals(team)
            with self.assertRaises(OSError):
                self.link.flush(team)
        self.assertEqual(posted[0], ("/api/cards", {"drop": ["w1"]}))
        self.assertEqual(json.loads((self.board_dir / "team_removals.json").read_text()), [])
        self.assertEqual(json.loads((self.board_dir / "team_shared.json").read_text()), {})
        self.assertFalse(self.link.pending())

    def test_a_private_tick_during_the_first_put_queues_the_removal(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One"}}])
        self.link.dirty = {}

        def hub(hub_url, token, method, path, body=None, timeout=10):
            if path == "/api/cards/mine":
                return 200, {"cards": {}}
            if body.get("put"):
                # The person ticks the card private while its put is on the way: the ledger holds no hash yet.
                self.store.write([{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": True}}])
                return 200, {"hashes": {"w1": "h1"}, "dropped": [], "refused": {}}
            return 200, {"hashes": {}, "dropped": [], "refused": {}}
        with mock.patch.object(board_team, "hub_request", hub):
            self.link.send_cards(self.link.team(), True, {})
        self.assertEqual(json.loads((self.board_dir / "team_removals.json").read_text()), ["w1"])

    def test_a_lost_answer_to_a_put_leads_to_a_full_compare(self):
        # The review's probe: the hub took the put but its answer was lost; the card then turned private.
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One"}}])
        self.link.dirty = {}
        posted = []

        def lost(hub_url, token, method, path, body=None, timeout=10):
            if path == "/api/cards/mine":
                return 200, {"cards": {}}
            raise TimeoutError("timed out")
        with mock.patch.object(board_team, "hub_request", lost):
            with self.assertRaises(OSError):
                self.link.send_cards(self.link.team(), True, {})
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": True}}])
        self.assertTrue(self.link.reconcile_due)

        def hub(hub_url, token, method, path, body=None, timeout=10):
            posted.append((path, body))
            if path == "/api/cards/mine":
                return 200, {"cards": {"w1": "h1"}}
            if path == "/api/members":
                return 200, {"team": {"visibility": "public"}}
            return 200, {"hashes": {}, "dropped": (body or {}).get("drop", []), "refused": {}}
        with mock.patch.object(board_team, "hub_request", hub):
            self.link.sync_cards(self.link.team())
        self.assertIn(("/api/cards", {"put": [], "drop": ["w1"], "seed": True}), posted)  # a full compare's batch is a seed

    def restores(self, **data):
        """A snapshot is restored, which opens the sharing question. With `data`, those fields of w1 come back."""
        write = {"op": "update", "doc_id": "w1", "data": data} if data else {"op": "set", "doc_id": "w9", "data": {"no": 9, "title": "Nine", "private": True}}
        self.store.write([dict(write, collection="streams")], restore=True)
        self.assertEqual((self.link.read_state()["ask"], self.link.sharing_on()), ("restore", False))

    def test_a_restore_does_not_undo_a_removal_while_the_put_is_on_its_way(self):
        """The team was just switched, so the hub lists w1 with no hash. While w1 is put again the person ticks it private, and a
        restore brings the public tick back: that waits for the answer, so w1 leaves the hub."""
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "private": False}}], by_page=True)
        self.link.dirty, on_hub = {}, {"w1"}

        def hub(hub_url, token, method, path, body=None, timeout=10):
            if path == "/api/cards/mine":
                return 200, {"cards": {"w1": None}}
            if body.get("put"):
                self.store.write([{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": True}}])
                self.restores(private=False)
            on_hub.difference_update(body.get("drop", []))
            on_hub.update(entry["id"] for entry in body.get("put", []))
            return 200, {"hashes": {entry["id"]: "h1" for entry in body.get("put", [])}, "dropped": [], "refused": {}}
        with mock.patch.object(board_team, "hub_request", hub):
            self.link.send_cards(self.link.team(), True, {})
            self.assertEqual(on_hub, {"w1"})
            self.link.send_removals(self.link.team())
        self.assertEqual(on_hub, set())

    def test_an_open_question_holds_no_removal_back_after_a_lost_answer(self):
        """The hub took w1 and its answer was lost, so the board does not know that w1 is there. Then a restore asks the sharing
        question. The private tick comes before the restore, right after it, or once the board has asked the hub."""
        for when in ("before", "after", "later"):
            with self.subTest(when):
                self.setUp()
                self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One"}}])
                self.link.dirty, self.link.reconcile_due, on_hub, team = {}, True, set(), self.link.team()

                def hub(hub_url, token, method, path, body=None, timeout=10):
                    if path == "/api/members":
                        return 200, {"team": {"visibility": "public"}}
                    if path == "/api/cards/mine":
                        return 200, {"cards": {card_id: "h1" for card_id in on_hub}}
                    if (body or {}).get("put"):
                        on_hub.add("w1")
                        raise TimeoutError("timed out")
                    on_hub.difference_update((body or {}).get("drop", []))
                    return 200, {}

                def cycle():
                    self.link.send_removals(team)
                    self.link.sync_cards(team)

                def tick():
                    self.store.write([{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": True}}])
                with mock.patch.object(board_team, "hub_request", hub):
                    with self.assertRaises(OSError):
                        cycle()
                    self.assertEqual(on_hub, {"w1"})
                    if when == "before":
                        tick()
                    self.restores()
                    if when == "after":
                        tick()
                    cycle()
                    if when == "later":
                        self.assertEqual(on_hub, {"w1"})  # shared before the question: it stays until the person takes it away
                        tick()
                    cycle()
                self.assertEqual(on_hub, set())
                self.assertFalse(self.link.sharing_on())

    def test_a_compare_with_the_question_open_only_takes_away(self):
        """As after a restart: the hub holds a card that is private by now, and one put before the team's last switch that is private too."""
        self.store.write([{"op": "set", "collection": "streams", "doc_id": card_id, "data": {"no": n, "title": card_id, "private": private}}
                          for n, (card_id, private) in enumerate((("w1", True), ("w2", True), ("w3", False), ("w4", False)), 1)])
        self.link.update_state(sharing=None, ask="restore")
        self.link.reconcile_due, posted = True, []

        def hub(hub_url, token, method, path, body=None, timeout=10):
            if path == "/api/cards":
                posted.append(body)
            return 200, {"cards": {"w1": "h1", "w2": None, "w3": "h3"}} if path == "/api/cards/mine" else {"team": {"visibility": "public"}}
        with mock.patch.object(board_team, "hub_request", hub):
            for _ in range(2):
                self.link.send_removals(self.link.team())
                self.link.sync_cards(self.link.team())
        self.assertEqual([dict(body, drop=sorted(body["drop"])) for body in posted], [{"drop": ["w1", "w2"]}])

    def test_a_body_the_hub_finds_too_large_is_split_never_sent_again_as_is(self):
        for n in range(4):
            self.store.write([{"op": "set", "collection": "streams", "doc_id": "w" + str(n), "data": {"no": n + 1, "title": "Card " + str(n)}}])
        bodies = []

        def hub(hub_url, token, method, path, body=None, timeout=10):
            if path == "/api/cards/mine":
                return 200, {"cards": {}}
            bodies.append(json.dumps(body, sort_keys=True))
            if len(body.get("put", [])) > 1:
                return 413, {"error": "too large"}
            return 200, {"hashes": {entry["id"]: "h" for entry in body.get("put", [])}, "dropped": [], "refused": {}}
        with mock.patch.object(board_team, "hub_request", hub):
            self.link.send_cards(self.link.team(), True, {})
        self.assertEqual(len(bodies), len(set(bodies)))  # no body sent twice
        self.assertEqual(sorted(card_id for card_id, entry in self.link.ledger().items() if entry.get("hash")), ["w0", "w1", "w2", "w3"])

    def test_a_switch_to_public_while_stopped_asks_again(self):
        def members(at):
            return lambda hub_url, token, method, path, body=None, timeout=10: (200, {"team": {"visibility": "public", "visibilityAt": at}})
        with mock.patch.object(board_team, "hub_request", members("2026-12-17T09:00:00.000000Z")):  # before the answer
            self.link.check_visibility(self.link.team())
        self.assertEqual(self.link.read_state().get("ask"), None)
        self.link.update_state(sharing={"answer": "all", "at": "2026-12-17T10:00:00.000Z"})
        with mock.patch.object(board_team, "hub_request", members("2026-12-17T11:00:00.000000Z")):  # public, private, public since
            self.link.check_visibility(self.link.team())
        self.assertEqual((self.link.read_state().get("ask"), self.link.read_state().get("sharing")), ("public", None))
        self.assertFalse(self.link.sharing_on())

    def test_a_digest_result_moved_out_of_the_digest_card_stays_unshared(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "dg", "data": {"no": 63, "title": "Morning digest", "state": "idle",
                                                                                        "repeat": {"every": "daily", "by": "server", "at": "09:00", "tz": "UTC"}}},
                          {"op": "set", "collection": "streams", "doc_id": "r2", "data": {"no": 63, "sub": 2, "parent": "dg", "title": "Morning digest, 2026-12-19",
                                                                                        "state": "done", "run": {"at": "2026-12-19T09:00:00Z", "missed": 0}}},
                          {"op": "set", "collection": "meta", "doc_id": "board", "data": {"lastNo": 63, "digestCard": "dg"}}])
        self.assertEqual(self.link.judge("r2", self.link.view())[0], "excluded")
        writes, _ = board_cards.move_out_writes(self.store.docs["streams"], self.store.get("meta", "board"), "r2")
        self.store.write(writes)
        moved = self.store.docs["streams"]["r2"]["data"]
        self.assertEqual((moved.get("parent"), moved.get("formerNo")), (None, "W63.2"))
        self.assertEqual(self.link.judge("r2", self.link.view())[:2], ("excluded", "a digest result"))

    def test_moving_a_shared_card_under_and_out_re_puts_it_under_the_same_id(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "state": "running"}},
                          {"op": "set", "collection": "streams", "doc_id": "w2", "data": {"no": 2, "title": "Two", "state": "idle"}}])
        self.link.dirty = {}
        puts = []

        def hub(hub_url, token, method, path, body=None, timeout=10):
            if path == "/api/cards/mine":
                return 200, {"cards": {}}
            puts.extend((entry["id"], entry["card"]["label"], entry["card"]["parent"]) for entry in body.get("put", []))
            return 200, {"hashes": {entry["id"]: board_share.form_hash(entry["card"]) for entry in body.get("put", [])}, "dropped": body.get("drop", []), "refused": {}}
        with mock.patch.object(board_team, "hub_request", hub):
            self.link.send_cards(self.link.team(), True, {})
            writes, _ = board_cards.move_under_writes(self.store.docs["streams"], "w2", "w1")
            self.store.write(writes)
            self.link.send_cards(self.link.team(), False, dict(self.link.dirty))
            writes, _ = board_cards.move_out_writes(self.store.docs["streams"], self.store.get("meta", "board"), "w2")
            self.store.write(writes)
            self.link.send_cards(self.link.team(), False, dict(self.link.dirty))
        self.assertEqual([put for put in puts if put[0] == "w2"], [("w2", "W2", None), ("w2", "W1.1", "w1"), ("w2", "W2", None)])
        self.assertEqual(json.loads((self.board_dir / "team_removals.json").read_text()) if (self.board_dir / "team_removals.json").exists() else [], [])

    def test_the_idle_exit_waits_while_a_removal_is_pending(self):
        (self.board_dir / "team_removals.json").write_text(json.dumps(["w1"]))
        stopped = []
        self.store.quiet_since = time.monotonic() - 10000
        for pending, expected in ((True, []), (False, [True])):
            if not pending:
                (self.board_dir / "team_removals.json").write_text("[]")
            with mock.patch.object(board_server, "stop_between_writes", lambda store: stopped.append(True)), \
                    mock.patch.object(board_server.time, "sleep", side_effect=[None, StopIteration]), \
                    mock.patch.object(self.store, "idle_seconds", lambda: 10000):
                with self.assertRaises(StopIteration):
                    board_server.stop_when_idle(self.store, 60)
            self.assertEqual(stopped, expected)

    def test_an_unknown_event_kind_is_skipped_not_quarantined(self):
        self.link.handle(json.dumps({"type": "stats", "seq": 4}), "4")
        self.assertFalse((self.board_dir / "team_quarantine.jsonl").exists())
        state = json.loads((self.board_dir / "team_state.json").read_text())
        self.assertEqual((state["skipped"], state["lastSeq"]), (1, 4))
        self.assertEqual(self.link.info()["skipped"], "1 event of a newer version skipped: update river-board")

    def test_a_crash_between_the_ticks_and_the_answer_leaves_the_question_open(self):
        (self.board_dir / "team_state.json").write_text(json.dumps({"lastSeq": 0, "visibility": "public", "sharing": None, "ask": "join"}))
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One"}},
                          {"op": "set", "collection": "streams", "doc_id": "w2", "data": {"no": 2, "title": "Two", "private": False}}], by_page=True)
        real = self.link.update_state

        def crash(**changes):
            if "sharing" in changes:
                raise OSError("disk full")
            return real(**changes)
        with mock.patch.object(self.link, "update_state", crash), self.assertRaises(OSError):
            self.link.share({"answer": "new-only"})
        self.assertEqual((self.store.get("streams", "w1")["data"]["private"], self.store.get("streams", "w2")["data"]["private"]), (True, True))
        self.assertEqual(self.link.info()["sharing"], "asking")
        self.assertFalse(self.link.sharing_on())
        self.link.share({"answer": "new-only"})  # asked again: the ticks are there
        self.assertTrue(self.link.sharing_on())

    def test_team_state_writes_are_locked(self):
        """The receiver's event count and a removal, written at once, both survive."""
        threads = [threading.Thread(target=lambda n=n: self.link.update_state(lastSeq=n)) for n in range(50)]
        threads.append(threading.Thread(target=self.link.mark_removed, args=(401,)))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertTrue(json.loads((self.board_dir / "team_state.json").read_text())["removed"])


class PageShareTest(test_board.BoardTest):
    """The page's own-board sharing parts under node, their writes going through a real board server."""

    def test_lock_share_anyway_and_the_new_card_tick_round_trip(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "state": "running"}},
                   {"op": "set", "collection": "streams", "doc_id": "w1a", "data": {"no": 1, "sub": 1, "parent": "w1", "title": "Child", "state": "idle"}},
                   {"op": "set", "collection": "streams", "doc_id": "w2", "data": {"no": 2, "title": "Two", "state": "running"}})
        page = test_board.PAGE.read_text()
        el_line = next(line for line in page.splitlines() if line.startswith("const el = "))
        names = ["teamJoined", "sharingShown", "ownPrivate", "sharedBlock", "privateBy", "lockIcon", "titleLock", "isPrivateBoard", "boardsTick", "shareMarkText", "shareButtons", "shareMarks",
                 "newStreamPrivacy", "drawPrivateChoice", "hasNumber", "cardLabel"]
        script = test_board.PageCodeTest.NODE_PRELUDE + test_board.PageCodeTest.FAKE_DOM + el_line + "\n" + """
globalThis.fetch = (path, options) => realFetch(base + path, options);
eval(fs.readFileSync(standInPath, "utf8"));
""" + "\n".join(test_board.page_function(name, page) for name in names) + """
FakeNode.prototype.addEventListener = function (type, handler) { (this.on = this.on || {})[type] = handler; };
FakeNode.prototype.setAttribute = function (k, v) { this[k] = v; };
document.createElementNS = (ns, tag) => new FakeNode(tag);
const failures = []; function fail(e) { failures.push(String(e && e.message || e)); } function clearSendFailure() {} function loadTeam() {}
let team = { link: { state: "connected", sharing: "on", visibility: "public", marks: { w2: { status: "held", reason: "looks like a GitHub token in a code block", findings: [{ id: "f1", reason: "looks like a GitHub token in a code block", approvable: true }] } } } };
const listening = {}, tabOf = () => "s:";  // no board is private here (test_private_boards_page_0600)
const nodes = { nsPrivateRow: new FakeNode("label"), nsPrivate: new FakeNode("input") };
nodes.nsPrivateRow.hidden = true; nodes.nsPrivate.dataset = {};
document.getElementById = (id) => nodes[id];
(async () => {
  const state = { db: await window.claude.use("db"), canWrite: true, streams: [] };
  globalThis.state = state;
  const read = async () => { state.streams = (await (await realFetch(base + "/api/docs/streams", { headers: { "X-Board-Token": TOKEN } })).json()).docs.map(d => Object.assign({ id: d.id, version: d.version }, d.data)); };
  await read();
  const one = state.streams.find(s => s.id === "w1");
  const lock = titleLock(one);
  const before = [lock.title.startsWith("Public: your team sees this card."), lock["aria-pressed"]];
  await lock.on.click({ stopPropagation() {} });
  await read();
  const child = state.streams.find(s => s.id === "w1a");
  const after = [state.streams.find(s => s.id === "w1").private, sharedBlock(child), shareMarks(child).map(textOf)];
  const [anyway, makePrivate] = shareButtons(state.streams.find(s => s.id === "w2"), team.link.marks.w2);
  const version = state.streams.find(s => s.id === "w2").version;
  await anyway.on.click();
  await read();
  const two = state.streams.find(s => s.id === "w2");
  const ownToken = shareButtons(two, { status: "held", reason: "looks like this board's own token in a paragraph", findings: [{ id: "f2", reason: "x", approvable: false }] }).map(textOf);
  drawPrivateChoice();
  const tick = [nodes.nsPrivateRow.hidden, nodes.nsPrivate.checked, JSON.stringify(newStreamPrivacy())];
  nodes.nsPrivate.checked = true;
  const ticked = JSON.stringify(newStreamPrivacy());
  team.link.visibility = "private"; drawPrivateChoice();
  const onPrivateTeam = [nodes.nsPrivate.checked, JSON.stringify(newStreamPrivacy())];
  nodes.nsPrivate.checked = false;
  console.log(JSON.stringify({ before, after, anyway: [two.shareAnyway.findings, two.version, version], ownToken, tick, ticked, onPrivateTeam, failures,
                               markText: shareMarkText(team.link.marks.w2) }));
})();
"""
        script = script.replace("TOKEN", json.dumps(self.info["token"]))
        result = self.run_node(script)
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["before"], [True, "false"])
        self.assertEqual(result["after"], [True, "private through W1", ["private through W1"]])
        # Share anyway approves the findings shown, by id; a finding of this board's own token offers no Share anyway.
        self.assertEqual(result["anyway"], [["f1"], result["anyway"][2] + 1, result["anyway"][2]])
        self.assertEqual(result["ownToken"], ["Make private"])
        self.assertEqual(result["tick"], [False, False, "{}"])
        self.assertEqual(result["ticked"], '{"private":true}')
        self.assertEqual(result["onPrivateTeam"], [True, "{}"])
        self.assertEqual(result["markText"], "Not shared: looks like a GitHub token in a code block.")


if __name__ == "__main__":
    unittest.main()
