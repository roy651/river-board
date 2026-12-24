"""Tests of 0.51.1: the agent a short usage strip keeps, the names of Antigravity's groups, the renewal of the copied status line
scripts, and the slimmer title row. Standard library, with headless Chrome for the page.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p 'test_slim_0511.py'
"""

import json
import os
import unittest
import unittest.mock
from pathlib import Path

import test_board
import test_usage
from test_board import CHROME, wait_until

import agent_claude
import board
import board_meters


@unittest.skipIf(os.name == "nt", "the copied scripts are not renewed on Windows")
class RenewedScriptsTest(test_board.BoardTest):
    """The copies in the temporary home that BoardTest gives each test, never in the person's."""

    def setUp(self):
        super().setUp()
        home = Path(os.environ["HOME"])
        self.assertNotEqual(home.resolve(), Path(test_board.REAL_HOME).resolve())
        self.folder, self.settings = home / ".claude" / "river-board", home / ".claude" / "settings.json"
        self.folder.mkdir(parents=True)
        self.settings.write_text(json.dumps({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}}))
        self.settings_before = self.settings.read_bytes()
        self.make_old()

    def make_old(self):
        for name in ("board_meters.py", "statusline.py"):
            (self.folder / name).write_text("an older version")

    def copies(self):
        return [(self.folder / name).read_text() for name in ("board_meters.py", "statusline.py")]

    def renewed(self):
        return self.copies() == [Path(board_meters.__file__).read_text(), agent_claude.STATUS_LINE_SCRIPT]

    def old(self):
        return self.copies() == ["an older version"] * 2

    def test_a_server_that_starts_renews_them(self):
        self.start_server()
        self.assertTrue(wait_until(self.renewed, 10))
        self.assertEqual(self.settings.read_bytes(), self.settings_before)

    def test_board_py_start_renews_them_beside_a_running_server(self):
        self.start_server()
        self.assertTrue(wait_until(self.renewed, 10))
        self.make_old()
        with unittest.mock.patch.dict(os.environ, {"RIVER_BOARD_NO_BROWSER": "1"}):
            result = self.cli("start")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.renewed())
        self.assertEqual(self.settings.read_bytes(), self.settings_before)

    def test_they_stay_where_the_meters_are_not_set_up_or_declined_or_switched_off(self):
        board.renew_scripts()
        self.assertTrue(self.renewed())     # so each case below differs from this one in one thing
        self.make_old()
        with unittest.mock.patch.dict(os.environ, {"RIVER_BOARD_NO_METERS": "1"}):
            board.renew_scripts()
        self.assertTrue(self.old())
        with unittest.mock.patch("board_platform.windows", return_value=True):
            board.renew_scripts()
        self.assertTrue(self.old())
        (self.folder / board.DECLINED).write_text("")
        board.renew_scripts()
        self.assertTrue(self.old())
        (self.folder / board.DECLINED).unlink()
        self.settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-own-line"}}))
        board.renew_scripts()
        self.assertTrue(self.old())


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class FullestAgentTest(unittest.TestCase):
    """The agent that a short strip keeps."""

    limit, usage, probe = test_usage.UsagePageTest.limit, test_usage.UsagePageTest.usage, test_usage.UsagePageTest.probe

    def kept(self, *cases):
        """For each case, given as the limits of Claude, Codex and Antigravity, the agents whose part is not `more`, with their percent."""
        usages = [self.usage(claude, [{"agent": name.lower(), "name": name, "note": "", "limits": limits} for name, limits in (("Codex", codex), ("Antigravity", antigravity))]) for claude, codex, antigravity in cases]
        return self.probe(usages[0], """
finish({ kept: %s.map(one => { usage = one; return usageStrip(false).filter(p => p.words && !p.node.classList.contains("more")).map(p => p.words.replace(/ of .*/, "")); }) });
""" % json.dumps(usages))["kept"]

    def test_the_fullest_agent_stays(self):
        five, week = self.limit("5h", 36, 81.7), dict(self.limit("7d", 95), resets=None)
        begun, busy = self.limit("5h", 0, 3.1), self.limit("5h", 41, 50)
        kept = self.kept(
            ([five, week], [busy], [begun]),                                                     # 0 percent, just begun, beside 95
            ([self.limit("5h", 60, 90)], [self.limit("5h", 20, 50, "used_up", at=5)], [begun]),  # the worse level before the fuller one
            ([self.limit("5h", 80, 90, read=40)], [busy], [begun]),                              # an old figure after a fresh one
            ([self.limit("5h", 80, 90, read=40)], [], [begun]),                                  # but one in use before 0 percent
            ([self.limit("5h", 0, 3), self.limit("7d", 12, 90)], [], []))                        # within one agent too
        self.assertEqual(kept, [["Claude: 95%"], ["Codex: 20%"], ["Codex: 41%"], ["Claude: 80%"], ["Claude: 12%"]])


if __name__ == "__main__":
    unittest.main()
