"""Tests of when a session's name is free for another session: at once when the session that had it is known to be gone, since the person
closed its tab or its process ended, and else after the time a waiter may be away (board_connect.py, board_server.py).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_name_free_0531.py

No agent runs here. A sleeping process stands for Claude Code, as in test_connect_0510.py.
"""

import http.client
import json
import os
import re
import shlex
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from test_board import SKILL, wait_until
from test_connect_0510 import FIXTURE, HOOKS, ago
from test_find_0530 import FindBase
from test_sessions import ALPHA_ID, CODEX_ID, OTHER_ID, THIRD_ID

sys.path.insert(0, str(SKILL))
import board_connect  # noqa: E402
import board_offers  # noqa: E402
import board_platform  # noqa: E402
import board_server  # noqa: E402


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

    def waiter_gets(self, name, sid, process=None):
        """What a waiter that connects now gets first: the refusal's status, or the name of the event."""
        connection = http.client.HTTPConnection("127.0.0.1", self.info["port"], timeout=20)
        try:
            connection.request("GET", "/events?" + urlencode({"role": "waiter", "session": name, "claude_session": sid, "token": self.info["token"], "process": process or ""}))
            response = connection.getresponse()
            if response.status != 200:
                return response.status
            first = response.readline().decode().strip()
            response.close()   # it holds the socket too
        finally:
            connection.close()
        self.assertTrue(wait_until(lambda: name not in self.call("GET", "/api/ping")[1]["sessions"], 10), "the server still counts the closed waiter")
        return first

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
        server.terminate()
        server.wait()
        self.start_server()
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)
        self.press(OTHER_ID, answer="no")
        # Resumed, without an offer: its hook or its waiter says that it is open again.
        self.assertEqual(self.call("POST", "/api/seen", {"sid": ALPHA_ID, "event": "start", "agent": "claude"})[0], 200)
        self.assertNotIn("process", self.records()[ALPHA_ID])
        self.new_session(CODEX_ID)
        self.assertEqual(self.press(CODEX_ID, name="web-shop")[0], 409)

    def test_a_waiter_says_that_its_session_is_open_again(self):
        self.start_server()
        claude, hook = self.works_as("web-shop")
        self.rows()
        self.ends(claude, hook, True)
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


class PressTest(NameBase):
    def test_a_connect_within_the_second_of_the_one_the_session_heard_last_is_heard_too(self):
        """The hook knows a press by its time in whole seconds. On a fast machine two came within one, and the session never heard of the second."""
        self.start_server()
        hook = self.waker()
        self.waits(ALPHA_ID, hook)
        for ahead in (0, 2):  # the second is of a press that was moved on itself
            told = (datetime.now(timezone.utc) + timedelta(seconds=ahead)).strftime("%Y-%m-%dT%H:%M:%SZ")
            board_offers.write_json(board_offers.path_of(self.project, ALPHA_ID), dict(board_offers.offer_of(self.project, ALPHA_ID), told=told))
            self.assertEqual(self.press(name="web-shop")[0], 200)
            self.assertGreater(board_offers.answer_of(self.project, ALPHA_ID)["at"], told)
            # The hook that heard the first press notes it in the same file, so it has ended before the next one is set.
            self.assertEqual(self.said(hook or self.waker(session=self.claude, source=None))[0], 2)
            hook = None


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
        self.assertIn("web-shop is open in another session. Close it, or remove it from the board, or choose another name", json.dumps(self.press(OTHER_ID, name="web-shop")[1]))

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
            self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)
        waiter = self.waiter_stream("web-shop", OTHER_ID)[1]
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)
        self.close(waiter, "web-shop")
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)   # between two waiters of the new one
        self.assertEqual(self.has_the_name("web-shop"), OTHER_ID)
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")
        # The old session, whose tab was removed, is not offered by itself. Find lists it, under another name.
        self.assertNotIn(ALPHA_ID, self.rows())
        self.lists((ALPHA_ID, self.project, {}))
        row = self.find()[ALPHA_ID]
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


class GivenTest(NameBase):
    """Connect gives the name to one conversation, and no other one's waiter takes it while that one is there."""

    def resumed(self, sid=ALPHA_ID):
        """The conversation is opened again in a process of its own. Returns what its hook tells it."""
        self.waits(sid, self.waker(sid, source="resume"))
        hook = dict(FIXTURE, session_id=sid, cwd=str(self.project), source="resume")
        return subprocess.run([sys.executable, str(HOOKS), "start", "--agent", "claude"], input=json.dumps(hook), capture_output=True, text=True, cwd=str(self.project), timeout=20).stdout

    def listened(self, name, sid):
        self.close(self.waiter_stream(name, sid)[1], name)

    def test_an_ended_session_that_is_resumed_does_not_take_the_name_back(self):
        self.start_server()
        self.card_of("web-shop")
        self.ends(*self.works_as("web-shop"), True)
        self.assertIn("wait --session web-shop", self.resumed())   # while nobody else has the name
        self.claude.kill()
        self.claude.wait()
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)
        self.assertNotIn("--session web-shop", self.resumed())
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)
        self.listened("web-shop", OTHER_ID)
        self.assertNotIn("--session web-shop", self.resumed())
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)
        self.assertEqual(self.has_the_name("web-shop"), OTHER_ID)
        self.assertNotEqual(self.rows()[ALPHA_ID]["name"], "web-shop")
        self.assertEqual(self.rows()[ALPHA_ID]["state"], "new")

    def test_a_connected_session_listens_under_no_other_name_than_the_one_it_was_given(self):
        self.start_server()
        self.assertEqual(self.waiter_gets("notes", ALPHA_ID), "event: presence")   # one without a Connect is free to choose
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)
        wrong = self.run_cli(["wait", "--session", "home"], self.project, OTHER_ID)
        self.assertEqual((wrong.returncode, "home" in json.loads((self.project / ".claude" / "board" / "claude_ids.json").read_text())), (3, False))
        said, command = wrong.stdout.strip().split(" instead: ")
        self.assertEqual(said, "The person connected this session as web-shop. Run this in the background")
        self.assertEqual(command, "python3 " + str(SKILL / "board.py") + " --project " + str(self.project.resolve()) + " wait --session web-shop")
        right = self.popen(shlex.split(command)[2:], self.project, OTHER_ID)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["web-shop"], 15))
        self.assertEqual(self.waiter_gets("home", OTHER_ID), 409)   # also while it listens
        self.end(right)
        # The newest name counts.
        self.assertTrue(wait_until(lambda: not self.call("GET", "/api/ping")[1]["sessions"], 15))
        self.close_tab("web-shop")
        self.assertEqual(self.press(OTHER_ID, name="docs")[0], 200)
        self.assertEqual((self.waiter_gets("web-shop", OTHER_ID), self.waiter_gets("docs", OTHER_ID)), (409, "event: presence"))

    def test_a_session_whose_given_name_another_one_has_since_is_free_to_choose(self):
        self.start_server()
        self.works_as("web-shop")

        def taken(records):
            records[OTHER_ID] = {"agent": "claude", "names": {"web-shop": {"since": ago(seconds=-5), "heard": ago(seconds=-5)}}}
            self.set_file("claude_ids.json", {"web-shop": OTHER_ID})
        self.restarted(taken)
        self.assertEqual(self.waiter_gets("notes", ALPHA_ID), "event: presence")

    def test_the_refused_waiter_says_why_and_ends_at_once(self):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        began = time.monotonic()
        waiter = self.run_cli(["wait", "--session", "web-shop"], self.project)
        self.assertEqual(waiter.returncode, 3)
        self.assertLess(time.monotonic() - began, 10)
        self.assertIn("The person gave the name web-shop to another session with Connect", waiter.stdout)

    def test_a_restart_of_the_server_does_not_give_the_name_back(self):
        server = self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        self.waiter_stream("web-shop", OTHER_ID)
        server.kill()   # while the new session's waiter listens
        server.wait()
        records = self.records()
        records[OTHER_ID]["names"]["web-shop"]["heard"] = ago(hours=1)   # it had listened that long
        self.set_file("sessions.json", records)
        answers = board_offers.answers(self.project)
        answers[OTHER_ID]["at"] = ago(hours=1)
        self.set_file("connect/answers.json", answers)
        self.start_server()
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")

    def test_a_closed_tab_stays_closed_over_a_restart(self):
        server = self.start_server()
        self.card_of("web-shop", "running")
        self.works_as("web-shop")
        self.close_tab("web-shop")
        server.kill()
        server.wait()
        self.start_server()
        self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="web-shop")[0], 200)

    def test_after_clear_the_first_waiter_of_that_window_ends_and_the_tab_stays_closed(self):
        self.start_server()
        claude, _ = self.works_as("web-shop")
        self.rows()
        self.close_tab("web-shop")
        self.waits(OTHER_ID, self.waker(OTHER_ID, session=claude, source="clear"))
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: tabclosed")
        tabs = json.loads((self.project / ".claude" / "board" / "data" / "meta" / "tabs.json").read_text())["data"]["sessions"]
        self.assertNotIn("web-shop", tabs)

    def test_after_clear_the_new_conversation_has_the_name_that_was_given(self):
        self.start_server()
        claude, _ = self.works_as("web-shop")
        self.rows()
        self.card_of("home", "idle")
        self.waits(OTHER_ID, self.waker(OTHER_ID, session=claude, source="clear", title="web-shop"))
        self.works_as("home", CODEX_ID)   # so that the home session's name is not the one proposed
        self.assertEqual(self.rows()[OTHER_ID]["name"], "web-shop")
        self.assertEqual(self.waiter_gets("web-shop", THIRD_ID), 409)
        for _ in range(2):
            self.listened("web-shop", OTHER_ID)
            self.assertEqual(self.waiter_gets("web-shop", THIRD_ID), 409)
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)   # the conversation before, opened in another window
        self.assertEqual(self.has_the_name("web-shop"), OTHER_ID)

    def test_a_mark_ends_no_later_session_of_the_name(self):
        self.mark_left_behind(lambda: self.press(OTHER_ID, name="web-shop"))

    def test_nor_one_that_joined_by_itself(self):
        self.mark_left_behind(lambda: None)
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), "event: presence")   # the later close took the first mark away

    def mark_left_behind(self, joins):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")   # between two waiters, so a mark waits for the next one
        self.new_session()
        joins()
        events, waiter = self.waiter_stream("web-shop", OTHER_ID)
        self.assertEqual(self.close_tab("web-shop"), (200, {"ended": True}))
        self.close(waiter, "web-shop")
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")

    def test_the_first_of_two_closed_sessions_does_not_take_the_name_from_the_third(self):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        self.listened("web-shop", OTHER_ID)
        self.close_tab("web-shop")
        self.new_session(CODEX_ID)
        self.assertEqual(self.press(CODEX_ID, name="web-shop")[0], 200)
        for sid in (ALPHA_ID, OTHER_ID):
            self.assertEqual(self.waiter_gets("web-shop", sid), 409)
        self.assertEqual(self.waiter_gets("web-shop", CODEX_ID), "event: presence")

    def test_the_name_of_a_closed_tab_goes_to_the_next_waiter(self):
        self.start_server()
        self.works_as("web-shop")
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), 409)
        self.close_tab("web-shop")
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")

    def test_the_name_of_an_ended_session_goes_to_the_next_waiter(self):
        self.start_server()
        claude, hook = self.works_as("web-shop")
        self.rows()
        self.ends(claude, hook, True)
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")

    def test_a_connect_without_a_waiter_is_taken_back_with_its_tab(self):
        self.start_server()
        self.card_of("web-shop")
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        self.close_tab("web-shop")
        self.assertEqual((board_offers.connected_name(self.project, OTHER_ID), self.rows()), (None, {}))
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: tabclosed")   # its hook had told it already
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), "event: presence")

    def test_who_holds_a_name_goes_by_the_process(self):
        running, gone = self.session(), self.session()
        gone.kill()
        gone.wait()
        began = board_platform.started(running.pid)
        self.assertTrue(began)
        for what, process, more, holds in (("runs", [running.pid, began], {}, True), ("is gone", [gone.pid, began], {}, False), ("its number is another program's by now", [running.pid, "earlier"], {}, False),
                                           ("not known, as in 0.53.0", None, {}, False), ("runs, and its tab was removed", [running.pid, began], {"closed": ago(minutes=1)}, False)):
            with self.subTest(what):
                (self.project / ".claude" / "board" / "connect").mkdir(parents=True, exist_ok=True)
                self.set_file("connect/answers.json", {ALPHA_ID: {"answer": "connect", "name": "web-shop", "at": ago(hours=9)}})
                self.set_file("sessions.json", {ALPHA_ID: dict({"agent": "claude", "names": {"web-shop": dict({"since": ago(hours=9), "heard": ago(hours=8)}, **more)}}, **({"process": process} if process else {}))})
                self.set_file("claude_ids.json", {"web-shop": ALPHA_ID})
                store = board_server.Store(self.project / ".claude" / "board" / "data", self.project / ".claude" / "board.json")
                self.assertEqual(board_connect.Connect(store, self.project).holder("web-shop"), ALPHA_ID if holds else None)

    def heard_long_ago(self, sid, name="web-shop"):
        """The server is started again over a record in which the session was heard nine minutes ago."""
        self.restarted(lambda records: records[sid]["names"][name].update(heard=ago(minutes=9), since=ago(hours=1)))

    def restarted(self, change=lambda records: None, while_down=lambda: None):
        server = next(process for process in self.processes if process.pid == self.info["pid"])
        server.terminate()
        server.wait()
        while_down()
        records = self.records()
        change(records)
        self.set_file("sessions.json", records)
        return self.start_server()

    def test_a_session_of_0530_that_ended_before_the_update_does_not_block_its_name(self):
        """Its record has no process, and no hook of it is there any more."""
        self.start_server()
        self.card_of("web-shop", "running")
        claude, hook = self.works_as("web-shop")
        self.ends(claude, hook, False)
        board_offers.withdraw(self.project, ALPHA_ID)

        def as_before(records):
            records[ALPHA_ID].pop("process", None)
            records[ALPHA_ID]["names"]["web-shop"].update(heard=ago(hours=1), since=ago(hours=2))
        self.restarted(as_before)
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")

    def test_an_end_while_the_server_is_down_frees_the_name(self):
        self.start_server()
        self.card_of("web-shop", "running")
        claude, hook = self.works_as("web-shop")
        self.rows()
        self.restarted(while_down=lambda: self.ends(claude, hook, False))
        self.assertEqual(self.waiter_gets("web-shop", CODEX_ID), "event: presence")
        self.assertEqual(board_offers.offers(self.project), {})

    def test_an_open_session_keeps_its_name_for_waiters_and_for_connect_however_long_it_is_silent(self):
        self.start_server()
        self.works_as("web-shop")
        self.close_tab("web-shop")
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        self.listened("web-shop", OTHER_ID)
        self.heard_long_ago(OTHER_ID)
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID), 409)
        self.new_session(CODEX_ID)
        status, answer = self.press(CODEX_ID, name="web-shop")
        self.assertEqual((status, answer["error"]), (409, "web-shop is open in another session. Close it, or remove it from the board, or choose another name"))
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID), "event: presence")

    def test_after_clear_with_the_offers_switched_off_the_waiter_says_which_process_it_is(self):
        self.start_server()
        claude, hook = self.works_as("web-shop")
        self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"offerSessions": False}})
        self.assertEqual(self.said(hook), (0, ""))
        another = self.session()
        self.assertEqual(self.waiter_gets("web-shop", ALPHA_ID, claude.pid), "event: presence")
        self.assertEqual(self.waiter_gets("web-shop", THIRD_ID, another.pid), 409)
        self.assertEqual(self.waiter_gets("web-shop", OTHER_ID, claude.pid), "event: presence")
        self.assertEqual(self.waiter_gets("web-shop", THIRD_ID, another.pid), 409)
        claude.kill()
        claude.wait()
        self.assertEqual(self.waiter_gets("web-shop", THIRD_ID, another.pid), "event: presence")

    def test_a_waiter_tells_the_process_of_its_session(self):
        self.start_server()
        waiter = self.popen(["wait", "--session", "web-shop"], self.project)
        self.assertTrue(wait_until(lambda: "process" in self.records().get(ALPHA_ID, {}), 15))
        self.assertEqual(self.records()[ALPHA_ID]["process"], [os.getpid(), board_platform.started(os.getpid())])   # this test stands for the agent
        self.end(waiter)

    def test_the_new_session_gets_the_cards_of_the_old_one(self):
        self.start_server()
        self.card_of("web-shop")
        claude, hook = self.works_as("web-shop")
        self.rows()
        self.ends(claude, hook, True)
        self.new_session()
        self.press(OTHER_ID, name="web-shop")
        self.write({"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "w1", "kind": "note", "askedBy": "me", "title": "Look here", "status": "answered", "reply": "Hello", "repliedAt": ago(seconds=1)}})
        waiter = self.run_cli(["wait", "--session", "web-shop"], self.project, OTHER_ID)
        self.assertEqual(waiter.returncode, 0, waiter.stdout + waiter.stderr)
        self.assertIn("i1", waiter.stdout)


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
