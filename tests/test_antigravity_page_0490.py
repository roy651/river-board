"""Tests of what the page shows of Antigravity: the switch with its question, the tab it gives, tokens, and what is Bob's alone. The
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
    def fixture(self, on=None, home="home", owner="antigravity", installed=True, streams=None, items=(), talk=()):
        """W1 of the session antigravity. `on`: the switch, None where it was never touched."""
        settings = [] if on is None else [{"id": "settings", "runAntigravity": on}]
        known = dict(DRIVE, installed=installed, problem="" if on else agent_antigravity.DRIVE_OFF, about=agent_antigravity.DRIVE_INFO)
        return {"docs": {"streams": [card("w1", 1, "idle", owner=owner), card("w2", 2, "idle")] if streams is None else streams, "items": list(items), "talk": list(talk), "meta": settings},
                "listening": {"sessions": ["home"], "home": home, "records": {}, "drive": {}, "drivable": {"bob": dict(BOB, problem="", about=""), "antigravity": known}}}

    def probe(self, fixture, script, width=1280):
        return probe_in_frame(self, width, fixture, """
const box = byId("runAntigravity"), ask = byId("runAntigravityAsk"), open = (e) => e.getClientRects().length > 0;
const saved = () => calls.filter(c => /meta\\/settings/.test(c[0])).map(c => c[1]);
const seen = () => ({ row: open(byId("runAntigravityRow")), asks: open(ask), on: box.checked, saved: saved().length, focus: document.activeElement.id });
const tabNames = () => [...document.querySelectorAll("#boardTabs .tab")].map(t => t.firstChild.textContent);
""" + script, ["--virtual-time-budget=20000"])

    def test_ticking_it_says_the_sentence_and_waits_for_turn_on(self):
        for width in (1280, 390):
            result = self.probe(self.fixture(), """
window.confirm = () => { throw new Error("a dialog of the browser"); };
byId("cog").click(); await wait(50);
const out = { before: seen() }; box.click(); await wait(30); out.asked = seen(); out.text = ask.textContent;
byId("runAntigravityCancel").click(); await wait(30); out.cancelled = seen();
box.click(); await wait(30); byId("cog").click(); byId("cog").click(); await wait(30); out.closed = seen();
box.click(); await wait(30); byId("runAntigravityOn").click(); await wait(80); out.on = seen(); out.first = saved()[0];
box.click(); await wait(80); out.off = seen(); out.last = saved()[1]; out.wide = document.documentElement.scrollWidth;
finish(out);
""", width)
            state = lambda **more: dict({"row": True, "asks": False, "on": False, "saved": 0, "focus": result["before"]["focus"]}, **more)
            self.assertEqual(result["before"], state())
            self.assertEqual(result["asked"], state(asks=True, focus="runAntigravityCancel"))
            self.assertIn(agent_antigravity.DRIVE_WARNING_FOR_THE_PAGE, result["text"])
            self.assertEqual(result["cancelled"], state(focus="runAntigravity"))
            self.assertEqual((result["closed"]["asks"], result["closed"]["saved"]), (False, 0))
            self.assertEqual((result["on"], result["first"]), (state(on=True, saved=1, focus="runAntigravity"), {"runAntigravity": True}))
            self.assertEqual((result["off"]["on"], result["off"]["asks"], result["last"]), (False, False, {"runAntigravity": False}))
            self.assertLessEqual(result["wide"], width)

    def test_the_switch_shows_where_the_command_is(self):
        look = 'byId("cog").click(); await wait(50); finish(seen());'
        self.assertFalse(self.probe(self.fixture(installed=False, owner="home"), look)["row"])
        self.assertTrue(self.probe(self.fixture(installed=False, on=True), look)["row"])  # so that it can be turned off

    def test_switched_on_it_has_a_tab_before_its_first_card(self):
        script = 'finish({ tabs: tabNames(), closes: [...document.querySelectorAll(".tabclose")].map(b => b.getAttribute("aria-label")), choices: [...byId("nsArea").options].map(o => o.textContent) });'
        plain = [card("w2", 2, "idle")]
        self.assertEqual(self.probe(self.fixture(streams=plain), script)["tabs"], [])
        result = self.probe(self.fixture(on=True, streams=plain), script)
        self.assertEqual((result["tabs"], result["closes"], result["choices"]), (["All", "home", "antigravity"], [], ["home", "antigravity"]))
        self.assertEqual(self.probe(self.fixture(on=True), script)["closes"], ["Close the tab of session antigravity"])

    def test_a_reply_says_why_nothing_starts_while_it_is_off(self):
        script = 'expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); finish({ row: byId("talk-w1").querySelector(".row").textContent });'
        self.assertEqual(self.probe(self.fixture(items=[NOTE], talk=[LINE]), script)["row"], "Antigravity reads this at its next prompt. " + agent_antigravity.DRIVE_OFF + ".")
        self.assertEqual(self.probe(self.fixture(on=True, items=[NOTE], talk=[LINE]), script)["row"], "The board starts Antigravity.")

    def test_a_turn_says_its_tokens(self):
        lines = [dict(LINE, id="t" + str(n), who="claude", kind="answer", at="2026-12-01T10:0" + str(n) + ":00Z", tokens=tokens) for n, tokens in ((2, 21058), (3, 900))]
        result = self.probe(self.fixture(on=True, talk=[LINE, *lines]), 'expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); finish({ who: [...byId("talk-w1").querySelectorAll(".claude .who")].map(w => w.textContent) });')
        self.assertEqual(sorted(who.split("answered · ")[1] for who in result["who"]), ["21k tokens", "900 tokens"])
        self.assertTrue(all(who.startswith("Antigravity") for who in result["who"]))

    def test_bobs_switch_and_its_offer_are_not_for_antigravity(self):
        ask = {"id": "a", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Antigravity asks: ls", "status": "open", "order": 2, "n": 2,
               "drive": {"session": "antigravity", "permission": True, "since": ""}, "blocks": [{"t": "code", "v": "ls"}], "options": ["Allow", "Deny"]}
        script = 'byId("cog").click(); await wait(50); const bob = open(byId("bobAloneRow")); expanded.w1 = true; tabs.w1 = "needs"; render(); await wait(50); finish({ bob, text: byId("streams").textContent });'
        result = self.probe(self.fixture(on=True, items=[ask]), script)
        self.assertEqual((result["bob"], "Tired of these questions?" in result["text"], "Antigravity asks: ls" in result["text"]), (False, False, True))
        ask = dict(ask, title="Bob asks: ls", drive=dict(ask["drive"], session="bob"))
        result = self.probe(self.fixture(on=True, owner="bob", items=[ask]), script)
        self.assertEqual((result["bob"], "Tired of these questions?" in result["text"]), (True, True))

    def test_with_antigravity_at_home_the_overview_is_the_sessions_work(self):
        result = self.probe(self.fixture(on=True, home="antigravity"), 'const made = writtenOverview(); finish({ title: made.querySelector("#overviewWrite").title, wait: overviewWait({ request: 1 }, "antigravity", "Antigravity", writesOverviews(driveOf("antigravity")), false) });')
        self.assertNotIn("coins", result["title"])
        self.assertEqual(result["wait"], "This button does not wake Antigravity: ask your session for the overview.")


if __name__ == "__main__":
    unittest.main()
