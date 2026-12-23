"""Tests for the full compare of a team board's cards with the hub: what asks for another one, and what does not.
The team link alone, with a real store and a stand-in for the hub. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_compare_again.py
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "board"))
import board_server  # noqa: E402
import board_share  # noqa: E402
import board_team  # noqa: E402


class StandInHub:
    """Answers the board's calls and holds its cards. `on_reconciled` runs when the board says a compare is complete.
    `fails` makes one call fail once: its name ("list" or "reconciled") and a status, or an error to raise."""

    def __init__(self):
        self.visibility, self.cards, self.puts, self.compares = "public", {}, [], 0
        self.on_reconciled, self.fails, self.too_large = None, None, set()

    def failure(self, call):
        if self.fails is None or self.fails[0] != call:
            return None
        (_, how), self.fails = self.fails, None
        if isinstance(how, Exception):
            raise how
        return how, {"error": "not now"}

    def request(self, hub, token, method, path, body=None, timeout=10):
        if path == "/api/members":
            return 200, {"team": {"visibility": self.visibility}}
        if path == "/api/cards/mine":
            return self.failure("list") or (200, {"cards": {card_id: board_share.form_hash(card) for card_id, card in self.cards.items()}})
        if path != "/api/cards":
            return 200, {}
        if body.get("reconciled"):
            if self.on_reconciled:
                self.on_reconciled()
            failed = self.failure("reconciled")
            self.compares += 0 if failed else 1
            return failed or (200, {})
        put = {entry["id"]: entry["card"] for entry in body["put"]}
        if self.too_large & set(put):
            return 413, {"error": "the body is too large"}
        self.puts += [(card_id, card["sharedUnder"]) for card_id, card in put.items()]
        self.cards.update(put)
        for card_id in body["drop"]:
            self.cards.pop(card_id, None)
        return 200, {"hashes": {card_id: board_share.form_hash(card) for card_id, card in put.items()}, "refused": {}}


class CompareAgainTest(unittest.TestCase):
    def board(self):
        """A board that shares one card, w1, ticked public, and has just connected to a new hub."""
        self.folder = Path(tempfile.mkdtemp(prefix="compare-again-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        (self.folder / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "member-token", "memberId": "a", "name": "A", "role": "member"}))
        (self.folder / "team_state.json").write_text(json.dumps({"lastSeq": 0, "visibility": "public", "sharing": {"answer": "all", "at": "x"}}))
        self.hub = StandInHub()
        requests = mock.patch.object(board_team, "hub_request", self.hub.request)
        requests.start()
        self.addCleanup(requests.stop)
        store = board_server.Store(self.folder / "data", self.folder / "board.json")
        self.link = board_team.TeamLink(store, self.folder, lambda: 0)
        store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "private": False}}])
        self.link.dirty = {}  # only a compare sends the card
        self.link.reconcile_due = True

    def cycle(self):
        """One cycle of the sender, as send_loop runs it. An error ends the cycle only."""
        try:
            self.link.sync_cards(self.link.team())
        except OSError:
            pass

    def test_a_switch_of_the_visibility_during_a_compare_leads_to_another(self):
        self.board()

        def switch():
            self.hub.on_reconciled = None
            self.hub.visibility = "private"
            self.link.visibility_changed("private")
        self.hub.on_reconciled = switch
        self.cycle()
        self.assertEqual(self.hub.puts, [("w1", "public")])
        # The hub hides w1 until it is put again under the new setting.
        self.cycle()
        self.assertEqual(self.hub.puts, [("w1", "public"), ("w1", "private")])
        self.cycle()
        self.assertEqual(self.hub.compares, 2, "a compare nobody asked for")

    def test_a_failed_compare_is_asked_for_again(self):
        for call in ("list", "reconciled"):
            for how in (TimeoutError("timed out"), 503, 404):
                with self.subTest(call=call, how=how):
                    self.board()
                    self.hub.fails = (call, how)
                    self.cycle()
                    self.assertEqual((self.hub.fails, self.hub.compares), (None, 0))
                    self.cycle()
                    self.assertEqual((self.hub.compares, sorted(self.hub.cards)), (1, ["w1"]))
                    self.cycle()
                    self.assertEqual(self.hub.compares, 1, "a compare nobody asked for")

    def test_a_card_too_large_for_the_hub_does_not_ask_for_another(self):
        self.board()
        self.hub.too_large = {"w1"}
        self.cycle()
        self.assertEqual(json.loads((self.folder / "team_shared.json").read_text())["w1"]["status"], "refused")
        self.cycle()
        self.assertEqual(self.hub.compares, 1, "each cycle compares every card again")


if __name__ == "__main__":
    unittest.main()
