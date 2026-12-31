"""Tests of the team's morning overview (0.65.0) written by IBM Bob, in a turn in which it can only answer (board_team_overview_turn.py), with the fake `bob`
(fake_bob.py), and of the agents that cannot write it.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_teamoverview_bob_0650.py
"""

import json
import threading
import unittest

import test_driver_0420
import test_overview_0440
from test_board import wait_until
import board_team_overview_turn as turn
from board_closed import Failed, Stopped

GIVEN = {"day": "2027-01-08", "cards": [{"card": "c1", "owner": "Alice", "title": "Checkout page"}], "leftOut": 0}


class BobTest(test_driver_0420.DriverTest):
    home, says = test_overview_0440.OverviewTurnTest.home, test_overview_0440.OverviewTurnTest.says

    def test_bob_writes_it_and_can_only_answer(self):
        self.home("bob")
        lines = [{"text": "Checkout: the form is done.", "cards": ["c1"]}]
        self.says({"say": json.dumps({"lines": lines})})
        self.assertEqual(turn.team_lines(self.store, GIVEN, lambda: False), lines)
        [new], [prompt], [gone] = self.log("new"), self.log("prompt"), self.log("deleted")
        self.assertEqual((new["groups"], new["servers"], new["role"], gone["sid"]), ([], [], turn.TEAM_ROLE, new["sid"]))
        self.assertIn("Checkout page", prompt["prompt"][0]["text"])

    def test_a_turn_of_bob_ends_when_the_person_stops_it(self):
        self.home("bob")
        self.says({"until": "never"}, {"say": "too late"})
        ended, stopped = [], threading.Event()

        def ask():
            try:
                turn.team_lines(self.store, GIVEN, stopped.is_set)
            except (Stopped, Failed) as error:
                ended.append(type(error))
        threading.Thread(target=ask, daemon=True).start()
        self.assertTrue(wait_until(lambda: self.log("prompt"), 10))
        stopped.set()
        self.assertTrue(wait_until(lambda: ended, 40))  # the board lets a Bob delete the conversation and end by itself, up to a limit
        self.assertEqual(ended, [Stopped])

    def test_codex_and_antigravity_do_not_write_it_and_the_reason_is_said(self):
        for session, name in (("codex", "Codex"), ("antigravity", "Antigravity")):
            self.home(session)
            self.assertEqual(turn.writer(self.store)[1], name + " cannot do this yet: the board has no way to ask it without giving it tools.")
            with self.assertRaises(Failed):
                turn.team_lines(self.store, GIVEN, lambda: False)


if __name__ == "__main__":
    unittest.main()
