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
import board_team  # noqa: E402
import board_uses  # noqa: E402

FINDING = {"title": "Search is slow", "description": "The search reads all pages.", "text": "Use the index.", "tags": "search", "kind": "finding", "scope": "workspace"}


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


if __name__ == "__main__":
    unittest.main()
