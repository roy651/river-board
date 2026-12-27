"""Tests of the red flag for a team server that does not answer (0.49.1) and of where Antigravity's warning says how to turn Google's
use of the texts off: the words, the installer, the flag on the team's tab, the box above its cards and on each tab of the Team page, and the link in the
question at "works without asking" and in the i of Antigravity's tab. The pages run in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_flag_0491.py
"""

import sys
import unittest

from test_agent_antigravity import WARNING
import test_antigravity_page_0490 as agy_page
from test_board import CHROME, SKILL
from test_install_0460 import Machine
from test_layout_0380 import card, probe_in_frame
from test_unreached_0490 import TEAM

sys.path.insert(0, str(SKILL))
import agent_antigravity  # noqa: E402

ADDRESS = "https://antigravity.google/docs/settings#data-collection-settings"
OPT_OUT = "You can turn that use off in Antigravity: Enable Telemetry, in the app under Settings, Account, in a terminal under /config."


class WordsTest(unittest.TestCase):
    def test_the_warning_keeps_its_sentence_and_adds_how_to_turn_it_off(self):
        page, terminal = agent_antigravity.DRIVE_WARNING_FOR_THE_PAGE, agent_antigravity.DRIVE_WARNING
        self.assertEqual(page, "On a private Google account, " + WARNING + " " + OPT_OUT)
        # A terminal cannot link: it gets the plain address. The page gets a link, so the address is not in its text.
        self.assertEqual(terminal, page + " Google's page on this setting: " + ADDRESS)
        self.assertNotIn("https://", page)
        self.assertEqual(agent_antigravity.DRIVE_FOR_THE_PAGE["optOutUrl"], ADDRESS)
        self.assertEqual(agent_antigravity.DRIVE_FOR_THE_PAGE["warning"], page)
        self.assertIn(page, agent_antigravity.DRIVE_INFO)
        self.assertNotIn("nobody", terminal.lower())

    def test_the_installer_says_it_with_the_plain_address(self):
        machine = Machine(self, ("bob", "agy"))
        machine.plugin = machine.project / ".agents" / "plugins" / "river-board"
        machine.script("agy", "echo 1.6.2")
        code, said = machine.run("--dry-run")
        self.assertEqual(code, 0, said)
        self.assertIn(OPT_OUT + " Google's page on this setting: " + ADDRESS, said)


LOOK_AT_THE_FLAG = """
const mark = () => byId("tab-t:team"), toggle = mark(), after = getComputedStyle(toggle, "::after"), red = document.createElement("span");
red.style.color = "var(--bad)"; document.body.append(red);
const result = { flagged: toggle.classList.contains("unreached"), tip: toggle.title, label: toggle.getAttribute("aria-label"),
  shape: after.webkitMaskImage.startsWith("url(") && after.width === "12px" && after.height === "12px", red: after.backgroundColor === getComputedStyle(red).color };
toggle.click(); await wait(100);
result.pressed = mark().getAttribute("aria-selected"); result.top = [byId("teamTopUnreached").textContent, byId("teamTopUnreached").getClientRects().length > 0];
byId("info-t:team").click(); await wait(100);
const boxes = {};
for (const tab of ["cards", "people", "insights", "settings"]) {
  chooseTeamTab(tab); await wait(150);
  const box = byId("teamUnreached");
  boxes[tab] = { text: box.textContent, role: box.getAttribute("role"), shown: box.getClientRects().length > 0, edge: getComputedStyle(box).borderLeftColor === getComputedStyle(red).color,
                 first: box.querySelector("strong").textContent, above: box.compareDocumentPosition(byId("teamBody")) === Node.DOCUMENT_POSITION_FOLLOWING, twice: [...document.querySelectorAll(".warnbox")].filter(b => b.getClientRects().length).length };
}
result.boxes = boxes;
const kept = byId("teamUnreached").firstChild; drawTeam(); drawTeam();
result.notRewritten = byId("teamUnreached").firstChild === kept;
team.link.connected = true; render();
result.after = { text: byId("teamUnreached").textContent, shown: byId("teamUnreached").getClientRects().length > 0, flagged: mark().classList.contains("unreached"),
                 tip: mark().title, label: mark().getAttribute("aria-label") };
finish(result);
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class FlagPageTest(unittest.TestCase):
    def test_the_flag_and_the_box_while_the_hub_does_not_answer_and_after(self):
        fixture = {"docs": {"streams": [card("w1", 1, "idle")], "items": [], "talk": [], "meta": []}, "team": TEAM}
        result = probe_in_frame(self, 1280, fixture, "await wait(300);\n" + LOOK_AT_THE_FLAG, ["--virtual-time-budget=30000"])
        tip = "The team server does not answer since 14:05. Usually the VPN."
        self.assertEqual((result["flagged"], result["tip"], result["label"]), (True, tip, "Team: Core. " + tip))
        self.assertEqual((result["shape"], result["red"], result["pressed"]), (True, True, "true"))
        self.assertEqual(sorted(result["boxes"]), ["cards", "insights", "people", "settings"])
        self.assertEqual(result["top"], ["Not connected to the team server since 14:05Usually the VPN is off. Your notes wait here and go out by themselves.", True])
        for tab, box in result["boxes"].items():
            self.assertEqual(box, {"text": "Not connected to the team server since 14:05Usually the VPN is off. Your notes wait here and go out by themselves.", "role": "status",
                                   "shown": True, "edge": True, "first": "Not connected to the team server since 14:05", "above": True, "twice": 1}, tab)
        self.assertTrue(result["notRewritten"])
        self.assertEqual(result["after"], {"text": "", "shown": False, "flagged": False, "tip": "Notes from colleagues, and what you asked them", "label": None})


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class LinkTest(unittest.TestCase):
    """The question at "Antigravity works without asking" and the i of Antigravity's tab have the link, which opens in a new tab."""

    LINK = 'const link = (root) => [...root.querySelectorAll("a")].map(a => ({ text: a.textContent, href: a.getAttribute("href"), target: a.target, rel: a.rel }));'
    WANTED = [{"text": "Google's page on this setting", "href": ADDRESS, "target": "_blank", "rel": "noopener"}]

    def setUp(self):
        self.page = agy_page.AntigravityPageTest()  # only for its fixture()

    def probe(self, fixture, script):
        return probe_in_frame_for(self, fixture, script)

    def test_the_question_has_the_sentence_and_the_link(self):
        result = self.probe(self.page.fixture(), self.LINK + 'byId("cog").click(); await wait(50); box.click(); await wait(30); finish({ text: ask.textContent, links: link(ask) });')
        self.assertIn(agent_antigravity.DRIVE_WARNING_FOR_THE_PAGE + " Google's page on this setting", result["text"])
        self.assertEqual(result["links"], self.WANTED)

    def test_the_i_has_the_link_when_the_board_runs_it(self):
        result = self.probe(self.page.fixture(), self.LINK + 'openSessionInfo("antigravity"); finish({ text: byId("sessionBody").textContent, links: link(byId("sessionBody")) });')
        self.assertIn("The board runs it. ", result["text"])
        self.assertIn(OPT_OUT + " Google's page on this setting", result["text"])
        self.assertEqual(result["links"], self.WANTED)

    def test_no_link_on_the_i_while_the_board_does_not_run_it(self):
        result = self.probe(self.page.fixture(runs=False), self.LINK + 'openSessionInfo("antigravity"); finish({ links: link(byId("sessionBody")) });')
        self.assertEqual(result["links"], [])


def probe_in_frame_for(test, fixture, script):
    return probe_in_frame(test, 1280, fixture, """
const box = byId("antigravityAlone"), ask = byId("antigravityAloneAsk");
""" + script, ["--virtual-time-budget=20000"])


if __name__ == "__main__":
    unittest.main()
