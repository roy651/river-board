"""Tests of when a session's name is free for another session: at once when the session that had it is known to be gone, since the person
closed its tab or its process ended, and else after the time a waiter may be away (board_connect.py, board_server.py).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_name_free_0531.py

No agent runs here. A sleeping process stands for Claude Code, as in test_connect_0510.py.
"""

import http.client
import json
import re
import sys
import time
import unittest
from urllib.parse import urlencode

from test_board import SKILL, wait_until
from test_find_0530 import FindBase
from test_sessions import ALPHA_ID, CODEX_ID, OTHER_ID

sys.path.insert(0, str(SKILL))
import board_connect  # noqa: E402
import board_offers  # noqa: E402


class NameBase(FindBase):
    def works_as(self, name, sid=ALPHA_ID, folder=None):
        """A session connected under the name, whose waiter left just now, as at every reply. Returns its process and its hook."""
        hook = self.waker(sid, folder=folder)
        self.waits(sid, hook)
        self.assertEqual(self.press(sid, name=name)[0], 200)
        self.assertEqual(self.said(hook)[0], 2)
        hook = self.waker(sid, session=self.claude, folder=folder, source=None)
        self.close(self.waiter_stream(name, sid)[1], name)
        self.waits(sid, hook)
        return self.claude, hook

    def waits(self, sid, hook):
        """The offer is this hook's, not one of an earlier hook of the same session."""
        self.assertTrue(wait_until(lambda: board_offers.offer_of(self.project, sid).get("waker") == hook.pid, 10), "the hook does not wait")

    def new_session(self, sid=OTHER_ID, folder=None):
        """Another session offers itself. Returns its row on the page."""
        self.waits(sid, self.waker(sid, folder=folder))
        return self.rows()[sid]

    def ends(self, claude, hook, hook_first):
        """The session ends. Its hook ends with it (`hook_first`), or sees it and takes the offer back."""
        if hook_first:
            hook.kill()
        claude.kill()
        claude.wait()
        if not hook_first:
            self.assertEqual(self.said(hook), (0, ""))

    def close_tab(self, name):
        return self.call("POST", "/api/end-waiter", {"session": name})

    def waiter_gets(self, name, sid):
        """What a waiter that connects now gets first: the refusal's status, or the name of the event."""
        connection = http.client.HTTPConnection("127.0.0.1", self.info["port"], timeout=20)
        try:
            connection.request("GET", "/events?" + urlencode({"role": "waiter", "session": name, "claude_session": sid, "token": self.info["token"]}))
            response = connection.getresponse()
            return response.readline().decode().strip() if response.status == 200 else response.status
        finally:
            connection.close()

    def has_the_name(self, name):
        return json.loads((self.project / ".claude" / "board" / "claude_ids.json").read_text())[name]

    def card_of(self, owner, state="idle"):
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "Shop front", "state": state, "no": 1, "owner": owner}})


class GoneTest(NameBase):
    def test_a_closed_tab_frees_the_name_at_once_also_while_its_session_is_open(self):
        self.start_server()
        self.card_of("web-shop", "running")
        self.works_as("web-shop")
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 409)
        self.assertEqual(self.close_tab("web-shop"), (200, {"ended": False}))
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)

    def test_a_tab_closed_while_its_waiter_listens_frees_the_name_once_that_waiter_ended(self):
        self.start_server()
        claude, hook = self.works_as("web-shop")
        events, waiter = self.waiter_stream("web-shop", ALPHA_ID)
        self.assertEqual(self.close_tab("web-shop"), (200, {"ended": True}))
        self.assertTrue(wait_until(lambda: any(name == "tabclosed" for name, _ in events), 10))
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 409)   # it listens still
        self.close(waiter, "web-shop")
        self.ends(claude, hook, True)
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)

    def test_a_session_that_ended_frees_the_name_at_once_with_its_tab_open(self):
        for hook_first in (True, False):
            with self.subTest("its hook ended with it" if hook_first else "its hook took the offer back"):
                if hook_first:
                    self.start_server()
                    self.card_of("web-shop", "running")
                claude, hook = self.works_as("web-shop", ALPHA_ID if hook_first else CODEX_ID)
                self.rows()   # the server's timer sees the offer too, every 15 seconds
                self.new_session()
                self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 409)
                self.ends(claude, hook, hook_first)
                self.assertEqual(self.rows()[OTHER_ID]["state"], "new")
                self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)
                self.press(OTHER_ID, answer="no")
                board_offers.write_answer(self.project, OTHER_ID, {})

    def test_that_a_session_ended_outlives_the_server_until_the_session_is_heard_again(self):
        server = self.start_server()
        claude, hook = self.works_as("web-shop")
        self.rows()
        self.ends(claude, hook, False)
        self.rows()
        self.assertIn("ended", self.records()[ALPHA_ID])
        server.terminate()
        server.wait()
        self.start_server()
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)
        self.press(OTHER_ID, answer="no")
        # Resumed, without an offer: its hook or its waiter says that it is open again.
        self.assertEqual(self.call("POST", "/api/seen", {"sid": ALPHA_ID, "event": "start", "agent": "claude"})[0], 200)
        self.assertNotIn("ended", self.records()[ALPHA_ID])
        self.new_session(CODEX_ID)
        self.assertEqual(self.press(CODEX_ID, name="web-shop")[0], 409)

    def test_a_waiter_says_that_its_session_is_open_again(self):
        self.start_server()
        claude, hook = self.works_as("web-shop")
        self.rows()
        self.ends(claude, hook, True)
        self.rows()
        self.assertIn("ended", self.records()[ALPHA_ID])
        self.close(self.waiter_stream("web-shop", ALPHA_ID)[1], "web-shop")
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 409)

    def test_the_proposed_name_is_that_of_the_session_that_is_gone(self):
        folder = self.project / "web-shop"
        folder.mkdir()
        for how in ("closed", "ended"):
            with self.subTest(how):
                if how == "closed":
                    self.start_server()
                    self.card_of("web-shop")
                    self.works_as("home", CODEX_ID)   # so that the home session's name is not the one proposed
                claude, hook = self.works_as("web-shop", folder=folder)
                self.rows()
                self.assertEqual(self.new_session(folder=folder)["name"], "web-shop 2")
                if how == "closed":
                    self.close_tab("web-shop")
                    self.card_of("web-shop")   # a change of its card gives the name its tab back
                else:
                    self.ends(claude, hook, True)
                self.assertEqual(self.rows()[OTHER_ID]["name"], "web-shop")
                self.press(OTHER_ID, answer="no")
                board_offers.write_answer(self.project, OTHER_ID, {})


class GraceTest(NameBase):
    def test_a_live_session_keeps_its_name_between_two_waiters(self):
        """One without an offer, as from before the hooks: nothing says that it is gone, and nothing that it is not."""
        self.start_server()
        self.close(self.waiter_stream("web-shop", ALPHA_ID)[1], "web-shop")
        self.new_session()
        time.sleep(2)   # so that less than a minute is left in any case
        status, answer = self.press(OTHER_ID, name="web-shop")
        self.assertEqual(status, 409)
        said = re.search(r"web-shop was heard (\d+) seconds? ago\. If that session is closed, try again in (\d+) seconds, or choose another name", json.dumps(answer))
        self.assertTrue(said, answer)
        self.assertEqual(int(said[1]) + int(said[2]), 60)
        # One with a card that runs may be away for ten minutes.
        self.card_of("web-shop", "running")
        answer = json.dumps(self.press(OTHER_ID, name="web-shop")[1])
        self.assertRegex(answer, r"web-shop was heard \d+ seconds? ago, and it has a card that runs or a reply that is still open\. If that session is closed, try again in 10 minutes, or choose another name")
        # The session came back: no time to wait for is said.
        waiter = self.waiter_stream("web-shop", ALPHA_ID)[1]
        self.assertIn("another session works as web-shop: choose another name", json.dumps(self.press(OTHER_ID, name="web-shop")[1]))
        self.close(waiter, "web-shop")

    def test_an_open_session_keeps_its_name_however_long_its_waiter_is_away(self):
        self.start_server()
        self.works_as("web-shop")
        self.new_session()
        self.assertIn("another session works as web-shop: choose another name", json.dumps(self.press(OTHER_ID, name="web-shop")[1]))

    def test_the_words_for_the_time_left(self):
        words = board_connect.time_words
        self.assertEqual([words(seconds) for seconds in (0, 1, 40, 59.2, 60, 61, 121, 600)],
                         ["1 second", "1 second", "40 seconds", "1 minute", "1 minute", "2 minutes", "3 minutes", "10 minutes"])


class MarkTest(NameBase):
    def test_the_mark_of_a_closed_tab_never_ends_the_new_sessions_waiter(self):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")
        self.assertEqual(self.has_the_name("web-shop"), OTHER_ID)

    def test_the_old_session_does_not_take_the_name_back(self):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        for _ in range(2):   # before the new session listened, also when it asks again
            self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), "event: tabclosed")
        waiter = self.waiter_stream("web-shop", OTHER_ID)[1]
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)
        self.close(waiter, "web-shop")
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), "event: tabclosed")   # between two waiters of the new one
        self.assertEqual(self.has_the_name("web-shop"), OTHER_ID)
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")
        # The page offers the old session as one that is not on the board, under another name.
        row = self.rows()[ALPHA_ID]
        self.assertEqual((row["state"], row["name"] == "web-shop"), ("new", False))

    def test_without_another_session_the_old_one_ends_once_and_then_comes_back(self):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), "event: tabclosed")
        self.new_session()
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), "event: presence")   # the person had it join again
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 409)

    def test_the_person_can_connect_the_old_session_again(self):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        new = self.claude
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")
        self.rows()
        new.kill()
        new.wait()
        self.assertEqual(self.press(ALPHA_ID, name="web-shop")[0], 200)
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), "event: presence")


class JoinedFolderTest(NameBase):
    def joined(self):
        """A session found in ~/Development/private, which joined as private and listened."""
        self.claude = self.session()
        self.lists((ALPHA_ID, self.private, {"pid": self.claude.pid}))
        self.start_server()
        self.assertEqual(self.find()[ALPHA_ID]["name"], "private")
        self.assertEqual(self.press(name="private")[0], 200)
        hook = self.waker(session=self.claude, folder=self.private, source=None)
        self.assertEqual(self.said(hook)[0], 2)
        hook = self.waker(session=self.claude, folder=self.private, source=None)
        self.waits(ALPHA_ID, hook)
        self.close(self.waiter_stream("private", ALPHA_ID, folder=str(self.private))[1], "private")
        self.rows()
        return self.claude, hook

    def test_a_new_session_in_a_joined_folder_gets_its_name_again(self):
        """As reported: the tab closed, the session closed, a new one in the same folder."""
        claude, hook = self.joined()
        self.close_tab("private")
        self.ends(claude, hook, True)
        self.assertEqual(self.new_session(folder=self.private)["name"], "private")
        self.assertEqual(self.press(OTHER_ID, name="private")[0], 200)
        self.assertEqual(self.waiter_gets("private", OTHER_ID), "event: presence")

    def test_the_same_when_the_session_only_ended(self):
        claude, hook = self.joined()
        self.ends(claude, hook, False)
        self.assertEqual(self.new_session(folder=self.private)["name"], "private")
        self.assertEqual(self.press(OTHER_ID, name="private")[0], 200)

    def test_a_folder_joins_under_the_name_of_a_session_that_is_gone(self):
        self.start_server()
        self.works_as("private")
        one = self.session()
        self.lists((OTHER_ID, self.private, {"pid": one.pid}))
        self.assertNotEqual(self.find()[OTHER_ID]["name"], "private")
        self.assertEqual(self.press(OTHER_ID, name="private")[0], 409)
        self.close_tab("private")
        self.assertEqual(self.rows()[OTHER_ID]["name"], "private")
        self.assertEqual(self.press(OTHER_ID, name="private")[0], 200)
        self.assertEqual(json.loads(self.pointer().read_text())["session"], "private")

    def test_a_pointer_to_this_board_with_this_name_is_no_obstacle_and_cancel_leaves_it(self):
        self.start_server()
        one = self.session()
        self.lists((ALPHA_ID, self.private, {"pid": one.pid}))
        self.find()
        self.pointer().parent.mkdir()
        board_offers.write_pointer(self.private, self.project.resolve(), "private")   # since the look, as `board.py join` does
        self.assertEqual(self.press(name="notes")[0], 409)
        self.assertEqual(self.press(name="private")[0], 200)
        self.assertEqual(self.rows()[ALPHA_ID]["state"], "joining")
        self.assertEqual(self.press(answer="cancel"), (200, {"answer": "cancel", "said": ""}))
        self.assertTrue(self.pointer().exists())


if __name__ == "__main__":
    unittest.main()
