"""Tests of what the page shows of Antigravity: why nothing starts, tokens, and what is Bob's alone. The
whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_antigravity_page_0490.py
"""

import unittest

from test_board import CHROME
from test_driver_page_0420 import BOB, LINE, NOTE
from test_layout_0380 import card, probe_in_frame
import agent_antigravity

DRIVE = dict({"agent": "antigravity", "name": "Antigravity"}, **agent_antigravity.DRIVE_FOR_THE_PAGE)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class AntigravityPageTest(unittest.TestCase):
    def fixture(self, runs=True, home="home", owner="antigravity", streams=None, items=(), talk=()):
        """W1 of the session antigravity. `runs`: whether the board can run it, or its version is too old."""
        known = dict(DRIVE, problem="" if runs else agent_antigravity.DRIVE_UPDATE_WORDS, about=agent_antigravity.DRIVE_INFO)
        return {"docs": {"streams": [card("w1", 1, "idle", owner=owner), card("w2", 2, "idle")] if streams is None else streams, "items": list(items), "talk": list(talk), "meta": [{"id": "settings"}]},
                "listening": {"sessions": ["home"], "home": home, "records": {}, "drive": {}, "drivable": {"bob": dict(BOB, problem="", about=""), "antigravity": known}}}

    def probe(self, fixture, script, width=1280):
        return probe_in_frame(self, width, fixture, """
const open = (e) => e.getClientRects().length > 0;
""" + script, ["--virtual-time-budget=20000"])

    def test_a_reply_says_why_nothing_starts_while_it_is_too_old(self):
        script = 'expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); finish({ row: byId("talk-w1").querySelector(".row").textContent });'
        self.assertEqual(self.probe(self.fixture(runs=False, items=[NOTE], talk=[LINE]), script)["row"], "Antigravity reads this at its next prompt. " + agent_antigravity.DRIVE_UPDATE_WORDS + ". The board looks again every 2 minutes.")
        self.assertEqual(self.probe(self.fixture(items=[NOTE], talk=[LINE]), script)["row"], "The board starts Antigravity.")

    def test_a_turn_says_its_tokens(self):
        lines = [dict(LINE, id="t" + str(n), who="claude", kind="answer", at="2026-12-01T10:0" + str(n) + ":00Z", tokens=tokens) for n, tokens in ((2, 21058), (3, 900))]
        result = self.probe(self.fixture(talk=[LINE, *lines]), 'expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); finish({ who: [...byId("talk-w1").querySelectorAll(".claude .who")].map(w => w.textContent) });')
        self.assertEqual(sorted(who.split("answered · ")[1] for who in result["who"]), ["21k tokens", "900 tokens"])
        self.assertTrue(all(who.startswith("Antigravity") for who in result["who"]))

    def test_bobs_switch_is_not_for_antigravity(self):
        ask = {"id": "a", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Antigravity asks: ls", "status": "open", "order": 2, "n": 2,
               "drive": {"session": "antigravity", "permission": True, "since": ""}, "blocks": [{"t": "code", "v": "ls"}], "options": ["Allow", "Deny"]}
        script = 'byId("cog").click(); await wait(50); const bob = open(byId("bobAloneRow")); expanded.w1 = true; tabs.w1 = "needs"; render(); await wait(50); finish({ bob, text: byId("streams").textContent });'
        result = self.probe(self.fixture(items=[ask]), script)
        self.assertEqual((result["bob"], "Let Bob work without asking" in result["text"], "Antigravity asks: ls" in result["text"]), (False, False, True))
        ask = dict(ask, title="Bob asks: ls", drive=dict(ask["drive"], session="bob"))
        result = self.probe(self.fixture(owner="bob", items=[ask]), script)
        self.assertEqual((result["bob"], "Tired of these questions?" in result["text"]), (True, True))

    def test_with_antigravity_at_home_the_overview_is_the_sessions_work(self):
        result = self.probe(self.fixture(home="antigravity"), 'const made = writtenOverview(); finish({ title: made.querySelector("#overviewWrite").title, wait: overviewWait({ request: 1 }, "antigravity", "Antigravity", writesOverviews(driveOf("antigravity")), false) });')
        self.assertNotIn("coins", result["title"])
        self.assertEqual(result["wait"], "This button does not wake Antigravity: ask it for the overview in its terminal.")


if __name__ == "__main__":
    unittest.main()
