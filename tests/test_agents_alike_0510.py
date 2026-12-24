"""Tests of what the page and the phone say for each agent alike (W20.40): who runs, reads and waits by its own name, and what
only Claude Code has only with it. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_agents_alike_0510.py
"""

import unittest

from test_board import CHROME
from test_layout_0380 import card
import test_bob_alone_0440 as bob_page

import agent
import board_server

LONG_AGO = "2026-12-01T09:00:00Z"
NIGHTLY = {"every": "daily", "at": "09:00", "tz": "UTC"}


class AbilitiesTest(unittest.TestCase):
    def test_only_an_agent_that_has_them_shows_the_phone_and_the_meters(self):
        found = {name: agent.abilities(adapter) for name, adapter in agent.AGENTS.items()}
        self.assertEqual(found.pop("claude"), {"phone": True, "meters": True})
        self.assertEqual(set(found), {"bob", "antigravity", "codex"})
        for name, abilities in found.items():
            self.assertEqual(abilities, {"phone": False, "meters": False}, name)
        self.assertEqual({key: board_server.resume_fields("x", "bob", None)[key] for key in ("phone", "meters")}, {"phone": False, "meters": False})


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class NamesTest(unittest.TestCase):
    fixture, probe = bob_page.BobAlonePageTest.fixture, bob_page.BobAlonePageTest.probe

    def test_a_card_the_board_runs_has_no_session_that_listens(self):
        look = 'expanded.w1 = true; tabs.w1 = "updates"; render(); await wait(50); finish({ text: byId("streams").textContent });'
        runs = self.probe(self.fixture(home="home", agent={"name": "Claude", "repliesThroughHooks": False}), look)["text"]
        self.assertIn("The board runs Bob here: what you write starts a turn.", runs)
        self.assertNotIn("Session bob is listening", runs)
        reads = self.probe(self.fixture(on=False, home="home", agent={"name": "Claude", "repliesThroughHooks": False}), look)["text"]
        self.assertIn("Session bob reads replies at its next prompt.", reads)

    def test_a_due_run_waits_for_the_agent_by_its_name(self):
        due = lambda owner: card("w1", 1, "parked", owner=owner, waitingOn="the next run", due=LONG_AGO, atDue="check", repeat=NIGHTLY)
        look = 'finish({ note: recurringNote(state.streams[0]) });'
        self.assertIn("Bob runs it at its next prompt.", self.probe(self.fixture(streams=[due("bob")]), look)["note"])
        fixture = self.fixture(streams=[due("home")], home="home", records={}, agent={"name": "Claude", "repliesThroughHooks": False})
        self.assertIn("Waiting for Claude to run it.", self.probe(fixture, look)["note"])

    def test_the_meters_and_compact_are_claude_codes(self):
        look = """
meters = { ctx: 50, ctxAt: new Date().toISOString(), h5: 20, at: new Date().toISOString() }; drawMeters();
finish({ compact: !!document.querySelector("#meters .compact"), tips: [...document.querySelectorAll("#meters .meter")].map(m => m.title.split(",")[0]) });"""
        for on in (True, False):
            result = self.probe(self.fixture(on=on), look)
            self.assertEqual((result["compact"], result["tips"]), (False, ["Claude Code: Context window: 50% used", "Claude Code: 5 hour quota: 20% used"]))
        result = self.probe(self.fixture(home="home", records={}, agent={"name": "Claude", "repliesThroughHooks": False, "phone": True, "meters": True}), look)
        self.assertEqual((result["compact"], result["tips"]), (True, ["Context window: 50% used", "5 hour quota: 20% used"]))

    def test_a_phone_page_from_before_says_who_would_have_to_read_it(self):
        result = self.probe(self.fixture(meta=[{"id": "mirror", "wanted": True, "state": "off"}]), 'mirrorRefused = true; drawMirror(); finish({ hint: byId("mirrorHint").textContent });')
        self.assertEqual(result["hint"], "Bob has no phone page. Your choice is kept until Claude Code has the home session.")


if __name__ == "__main__":
    unittest.main()
