"""Tests of the order in which the board's server takes its locks. Two threads that take two locks in another order wait for each other for ever, and the board answers nobody until its server
is started again.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_lock_order.py
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "board"))
import board_knowledge  # noqa: E402
import board_server  # noqa: E402
import board_shared  # noqa: E402
import board_team  # noqa: E402
import board_uses  # noqa: E402
import test_team  # noqa: E402
from test_discussions_link_0580 import press  # noqa: E402
from test_team_knowledge_0590 import KnowledgeCase  # noqa: E402

FINDING = {"title": "Search is slow", "description": "The search reads all pages.", "text": "Use the index.", "tags": "search", "kind": "finding", "scope": "workspace"}


def circles(pairs):
    """The locks from which one comes back to the same lock along the pairs: threads that take them so can wait for each other."""
    def after(lock):
        found, look = set(), [lock]
        while look:
            for second in [second for first, second in pairs if first == look[0] and second not in found]:
                found.add(second)
                look.append(second)
            look.pop(0)
        return found
    return {lock for lock, _ in pairs if lock in after(lock)}


class ListTest(unittest.TestCase):
    def setUp(self):
        project = Path(tempfile.mkdtemp(prefix="lock-order-"))
        self.addCleanup(shutil.rmtree, project, ignore_errors=True)
        home = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(project / "river")})
        home.start()
        self.addCleanup(home.stop)
        board_dir = project / ".claude" / "board"
        board_dir.mkdir(parents=True)
        (board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "t", "memberId": "alice", "name": "Alice", "role": "member"}))
        self.store = board_server.Store(board_dir / "data", board_dir / "board.json")
        self.shared = board_team.TeamLink(self.store, board_dir, lambda: 0).shared
        # An entry of Blake's that Alice uses: for such a one the list looks at the cards that read it, which takes the store's lock.
        team = {"teamCard": "know-1", "teamKey": self.shared.link.team_key(), "teamVersion": 1, "teamFrom": "Blake"}
        self.entry = board_knowledge.save(FINDING, project, source={"fromBy": "Blake", "fromWords": "Blake"}, team=team)["name"]

    def test_the_list_waits_for_the_store_without_the_lock_of_the_discussions(self):
        """The end of a discussion holds the store's lock and takes the other one (board_ask.end, for the lines that the person would lose)."""
        asked, lists, cards_that_read = threading.Event(), [], board_uses.cards_that_read

        def says_so(*args):
            asked.set()
            return cards_that_read(*args)

        page = threading.Thread(target=lambda: lists.append(self.shared.list({})), daemon=True)
        with mock.patch.object(board_uses, "cards_that_read", says_so):
            with self.store.lock:
                page.start()
                self.assertTrue(asked.wait(10))
                free = self.shared.lock.acquire(timeout=1)
                if free:
                    self.shared.lock.release()
            page.join(10)
        self.assertTrue(free, "the list holds the lock of the discussions while it waits for the store's")
        self.assertEqual(list(lists[0]["kept"]), [self.entry])

    def test_a_press_does_not_wait_until_every_card_of_the_team_is_read(self):
        """A first compare reads each card with a request of its own. A press on one of them comes before the rest."""
        alice, at, cards = {"id": "alice", "name": "Alice"}, "2026-12-29T01:00:00Z", ["card-" + str(number) * 8 for number in range(5)]
        closed, read, reached, goes_on = set(), [], threading.Event(), threading.Event()
        card = lambda card_id: {"id": card_id, "kind": "discussion", "title": "Shoes", "state": "closed" if card_id in closed else "open", "stamp": "2" if card_id in closed else "1", "owner": alice, "ownerAt": at,
                                "createdBy": alice, "createdAt": at, "updatedAt": at, "summary": {"version": 1, "title": "Shoes", "blocks": [], "by": alice, "at": at}}

        def hub(address, token, method, path, body=None, timeout=10):
            if method == "POST":
                closed.add(body["card"])
                return 200, {"card": body["card"]}
            if path in ("/api/hello", "/api/shared"):
                return 200, {"can": [board_shared.FEATURE], "cards": [card(card_id) for card_id in cards]}
            read.append(path.split("id=")[1])
            if len(read) == 2:
                reached.set()
                goes_on.wait(10)
            return 200, {"card": card(read[-1]), "lines": [], "withdrawn": []}

        self.shared.link.state = "connected"
        with mock.patch.object(board_team, "hub_request", hub), mock.patch.object(board_shared, "PRESS_WAITS", 0.1):
            loop, page = (threading.Thread(target=act, daemon=True) for act in (self.shared.follow_hub, lambda: self.shared.act("close", {"card": cards[0], "outcome": "Done", "press": "p" * 24})))
            loop.start()
            self.assertTrue(reached.wait(10))
            page.start()
            page.join(5)
            waits = page.is_alive()
            goes_on.set()
            loop.join(10)
        self.assertFalse(waits, "the press waits for the whole compare")
        self.assertEqual(read, cards[:2] + cards[:1] + cards[2:])
        self.assertEqual(self.shared.one({"card": cards[0]})["card"]["state"], "closed")


class OrderTest(KnowledgeCase):
    """Two boards on a team, whose servers note the order of their locks (watched_server.py). The order shows without the two threads meeting, so this fails each time and not once in many runs."""

    def setUp(self):
        self.orders = Path(tempfile.mkdtemp(prefix="lock-orders-")) / "orders"
        self.addCleanup(shutil.rmtree, self.orders.parent, ignore_errors=True)
        for watched in (mock.patch.object(test_team, "SERVER", Path(__file__).with_name("watched_server.py")), mock.patch.dict(os.environ, {"LOCK_ORDERS": str(self.orders)})):
            watched.start()
            self.addCleanup(watched.stop)
        super().setUp()

    def test_no_two_locks_are_taken_in_both_orders(self):
        entry = self.uses(self.blake, self.shares(**FINDING))["entry"]
        discussion, other = self.opened(self.alice), self.opened(self.blake, title="Which shoes?")
        self.says(self.blake, discussion, "The first one.")
        self.reaches(self.alice, discussion, 2)
        self.write(self.blake, "streams", "w1", no=1, title="Photos", state="running")
        self.ask_board(self.blake, "link", card=discussion, work="w1", press=press())
        self.write(self.blake, "streams", "w1", op="update", private=True)
        self.write(self.blake, "streams", "w1", op="delete")
        self.ask_board(self.alice, "delete", card=discussion, press=press())
        self.until(lambda: discussion not in self.rows(self.blake))
        self.team(self.blake, "leave")
        self.until(lambda: self.ask_board(self.blake, "list")["kept"][entry]["ended"])
        self.until(lambda: other in self.rows(self.alice))

        pairs = {(first, second): where for first, second, where in map(json.loads, self.orders.read_text().splitlines())}
        named = {lock.split()[0] for pair in pairs for lock in pair}
        self.assertLessEqual({"Store", "SharedCards", "TeamLink"}, named)   # else nothing was watched
        wrong = circles(pairs)
        self.assertFalse(wrong, "\n" + "\n".join(first + " -> " + second + "\n    " + ", ".join(where) for (first, second), where in pairs.items() if first in wrong and second in wrong))


if __name__ == "__main__":
    unittest.main()
