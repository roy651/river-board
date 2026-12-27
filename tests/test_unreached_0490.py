"""Tests of the mark for a team server that does not answer (0.49.0): what the board's server tells (`connected`, `since`) for a hub
that goes away and comes back, for a flap shorter than a minute and for a board without a team; and the mark on the Team button
and the line on the Team page, in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_unreached_0490.py
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_board import CHROME, SKILL
from test_layout_0380 import card, probe_in_frame

sys.path.insert(0, str(SKILL))
import board_team  # noqa: E402

JOINED = {"hub": "http://127.0.0.1:9", "token": "t", "memberId": "alice", "name": "Alice", "role": "member"}


class LinkToldTest(unittest.TestCase):
    def link(self, joined=True):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        if joined:
            (folder / "team.json").write_text(json.dumps(JOINED))
        return board_team.TeamLink(None, folder, lambda: 0)

    def told(self, link, at):
        with mock.patch.object(board_team.time, "time", return_value=at):
            info = link.info()
        return info["connected"], info["since"]

    def test_a_hub_that_goes_away_and_comes_back(self):
        link = self.link()
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_000):
            link.state = "connected"
        self.assertEqual(self.told(link, 1_800_000_100), (True, ""))
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_200):
            link.state = "retrying"
        # Not told before a minute has passed, then told with the time it stopped (1_800_000_200 is 2027-01-15 08:03:20 UTC).
        self.assertEqual(self.told(link, 1_800_000_230), (True, ""))
        self.assertEqual(self.told(link, 1_800_000_261), (False, "2027-01-15T08:03:20Z"))
        # A second failed try keeps the first time.
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_300):
            link.state = "retrying"
        self.assertEqual(self.told(link, 1_800_000_400), (False, "2027-01-15T08:03:20Z"))
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_500):
            link.state = "connected"
        self.assertEqual(self.told(link, 1_800_000_501), (True, ""))

    def test_a_flap_under_a_minute_is_never_told(self):
        link = self.link()
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_000):
            link.state = "connected"
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_010):
            link.state = "retrying"
        self.assertEqual(self.told(link, 1_800_000_040), (True, ""))
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_050):
            link.state = "connected"
        # The next loss counts from its own start, not from the flap's.
        with mock.patch.object(board_team.time, "time", return_value=1_800_000_100):
            link.state = "retrying"
        self.assertEqual(self.told(link, 1_800_000_150), (True, ""))

    def test_a_board_without_a_team_tells_nothing(self):
        link = self.link(joined=False)
        link.state = "retrying"
        self.assertEqual(self.told(link, link.unreached_at + 3600), (True, ""))


TEAM = {"link": {"state": "retrying", "team": "Core", "hub": "http://hub:8790", "name": "Alice", "memberId": "alice", "role": "member",
                 "sharing": "on", "visibility": "public", "marks": {}, "connected": False, "since": "2027-01-15T14:05:00Z"},
        "members": [{"id": "alice", "name": "Alice", "presence": "online", "timeZone": "UTC", "cards": 1, "asks": 0}], "overview": None, "hubOk": False}

LOOK = """
const tab = byId("tab-t:team"), mark = tab && getComputedStyle(tab, "::after");
const result = { mark: !!mark && mark.content !== "none" && mark.content !== "normal", tip: tab && tab.title };
showTeamPage(true); await wait(300);
result.line = byId("teamUnreached").textContent;
finish(result);
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class UnreachedPageTest(unittest.TestCase):
    def look(self, team):
        fixture = {"docs": {"streams": [card("w1", 1, "idle")], "items": [], "talk": [], "meta": []}}
        if team is not None:
            fixture["team"] = team
        return probe_in_frame(self, 1280, fixture, "await wait(300);\n" + LOOK, ["--virtual-time-budget=20000"])

    def test_the_mark_and_the_line_while_the_hub_does_not_answer(self):
        result = self.look(TEAM)
        self.assertTrue(result["mark"])
        self.assertEqual(result["tip"], "The team server does not answer since 14:05. Usually the VPN.")
        self.assertEqual(result["line"], "Not connected to the team server since 14:05Usually the VPN is off. Your notes wait here and go out by themselves.")

    def test_nothing_while_it_answers_or_on_a_board_without_a_team(self):
        answering = json.loads(json.dumps(TEAM))
        answering["link"].update(state="connected", connected=True, since="")
        for team in (answering, {"link": {"state": "not joined", "connected": False, "since": "2027-01-15T14:05:00Z"}}):
            result = self.look(team)
            tip = "Notes from colleagues, and what you asked them" if "hub" in team["link"] else None  # without a team there is no tab
            self.assertEqual((result["mark"], result["tip"], result["line"]), (False, tip, ""), team)


if __name__ == "__main__":
    unittest.main()
