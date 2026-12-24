"""Tests of what the page shows of Codex: its switch in the settings menu, the way there from an ask, the folder question, and the
button for its conversation. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_codex_page_0510.py
"""

import unittest

from test_board import CHROME
from test_driver_page_0420 import BOB, LINE, NOTE
from test_layout_0380 import card, probe_in_frame
import agent_codex

DRIVE = dict({"agent": "codex", "name": "Codex"}, **agent_codex.DRIVE_FOR_THE_PAGE)
ASK = {"id": "a", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Codex asks: curl example.com", "status": "open", "order": 2, "n": 2,
       "drive": {"session": "codex", "permission": True, "since": ""}, "blocks": [{"t": "code", "v": "curl example.com"}], "options": ["Allow once", "Deny"]}


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class CodexPageTest(unittest.TestCase):
    def fixture(self, runs=True, owner="codex", items=(), talk=()):
        """W1 of the session codex. `runs`: whether the board can run it, or its version is too old."""
        known = dict(DRIVE, problem="" if runs else agent_codex.DRIVE_UPDATE_WORDS, about=agent_codex.DRIVE_INFO)
        return {"docs": {"streams": [card("w1", 1, "idle", owner=owner), card("w2", 2, "idle")], "items": list(items), "talk": list(talk), "meta": [{"id": "settings"}]},
                "listening": {"sessions": ["home"], "home": "home", "records": {}, "drive": {}, "drivable": {"bob": dict(BOB, problem="", about=""), "codex": known}}}

    def probe(self, fixture, script):
        return probe_in_frame(self, 1280, fixture, """
const open = (e) => e.getClientRects().length > 0;
""" + script, ["--virtual-time-budget=20000"])

    def test_the_switch_asks_before_it_is_on(self):
        script = """
byId("cog").click(); await wait(50);
const shown = ["bobAloneRow", "antigravityAloneRow", "codexAloneRow"].map(id => open(byId(id)));
byId("codexAlone").click(); await wait(50);
const asked = { open: open(byId("codexAloneAsk")), ticked: byId("codexAlone").checked, text: byId("codexAloneAskText").textContent, focus: document.activeElement.id };
byId("codexAloneCancel").click(); await wait(50);
finish({ shown, asked, after: open(byId("codexAloneAsk")) });
"""
        result = self.probe(self.fixture(), script)
        self.assertEqual((result["shown"], result["after"]), ([False, False, True], False))
        self.assertEqual((result["asked"]["open"], result["asked"]["ticked"], result["asked"]["focus"]), (True, False, "codexAloneCancel"))
        self.assertIn("what its sandbox does not allow", result["asked"]["text"])
        self.assertIn("On a card with a text from a teammate, and on the cards under it, Codex asks", result["asked"]["text"])
        self.assertEqual(self.probe(self.fixture(owner="home"), script.split("byId(\"codexAlone\")")[0] + "finish({ shown });")["shown"], [False, False, False])

    def test_an_ask_leads_to_the_switch(self):
        result = self.probe(self.fixture(items=[ASK]), """
expanded.w1 = true; tabs.w1 = "needs"; render(); await wait(50);
const link = [...byId("streams").querySelectorAll(".linkbtn")].find(b => b.textContent === "Let Codex work without asking");
const buttons = [...byId("streams").querySelectorAll("button")].map(b => b.textContent).filter(t => ["Allow once", "Deny"].includes(t));
link.click(); await wait(50);
finish({ focus: document.activeElement.id, buttons });
""")
        self.assertEqual((result["focus"], result["buttons"]), ("codexAlone", ["Allow once", "Deny"]))

    def test_a_reply_says_what_starts_or_why_nothing_does(self):
        script = 'expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); finish({ row: byId("talk-w1").querySelector(".row").textContent });'
        self.assertEqual(self.probe(self.fixture(items=[NOTE], talk=[LINE]), script)["row"], "The board starts Codex.")
        self.assertEqual(self.probe(self.fixture(runs=False, items=[NOTE], talk=[LINE]), script)["row"], "Codex reads this at its next prompt. " + agent_codex.DRIVE_UPDATE_WORDS + ". The board looks again every 2 minutes.")


if __name__ == "__main__":
    unittest.main()
