"""Tests of 0.63.0: before a board refuses words for somebody who is "not on the team any more", it reads the members once more, since its copy can be from before they joined.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_members_again_0630.py
"""

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import test_board  # finds the board's own modules
import board_server
import board_team
from board_cards import Refused

PEOPLE = [{"id": "alice", "name": "Alice"}, {"id": "blake", "name": "Blake"}, {"id": "cara", "name": "Cara"}]


class MembersAgainTest(unittest.TestCase):
    """Blake wrote to Alice and Cara. Alice's board knows Cara's name, and its list of members is from before she joined."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="members-again-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        (self.folder / "data").mkdir()
        (self.folder / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "secret.first", "memberId": "alice", "name": "Alice", "role": "member", "team": "Platform"}))
        self.store = board_server.Store(self.folder / "data", self.folder / "board.json")
        self.link = board_team.TeamLink(self.store, self.folder, lambda: 0)
        self.link.names = {one["id"]: one["name"] for one in PEOPLE}
        self.link.cache["members"] = PEOPLE[:2]
        self.on_hub, self.asked, self.away = PEOPLE, [], False
        for one in (mock.patch.object(board_team, "hub_request", self.request), mock.patch.object(self.link.talks, "people", lambda conv, card: {"blake": "Blake", "cara": "Cara"})):
            one.start()
            self.addCleanup(one.stop)

    def request(self, hub, token, method, path, body=None, timeout=10):
        free = []
        looks = threading.Thread(target=lambda: free.append(self.store.lock.acquire(blocking=False)) or free[0] and self.store.lock.release())
        looks.start()
        looks.join()
        self.asked.append((path, free[0]))
        if self.away:
            raise OSError("away")
        return 200, {"members": self.on_hub, "team": {}}

    def test_an_older_list_refuses_nobody_who_is_there(self):
        with self.assertRaises(board_team.Changed):
            self.link.talks.still_fits("n1", "w1", ["blake", "cara"])
        self.link.members_again(["blake", "cara"])
        self.link.talks.still_fits("n1", "w1", ["blake", "cara"])
        self.assertTrue(self.link.full_due)  # her cards are read too

    def test_who_left_is_refused_and_so_is_everybody_unknown_while_the_server_is_away(self):
        self.on_hub = PEOPLE[:2]
        self.link.members_again(["cara"])
        self.assertRaises(board_team.Changed, self.link.talks.still_fits, "n1", "w1", ["cara"])
        self.away = True
        self.link.members_again(["cara"])
        self.assertRaises(board_team.Changed, self.link.talks.still_fits, "n1", "w1", ["cara"])

    def test_each_way_to_answer_asks_before_the_boards_lock_and_only_then(self):
        with mock.patch.object(self.link, "require_link"):
            for way in (self.link.reply, self.link.done, self.link.writeback):
                for to, wanted in ((["blake"], []), (["blake", "cara"], [("/api/members", True)])):
                    self.asked, self.link.cache["members"] = [], PEOPLE[:2]
                    self.assertRaises(Refused, way, {"card": "gone", "item": "reply-n1", "text": "Hello.", "to": to})
                    self.assertEqual(self.asked, wanted, (way.__name__, to))


if __name__ == "__main__":
    unittest.main()
