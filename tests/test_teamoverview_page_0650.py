"""Tests of the team's morning overview on the page (0.65.0): the person's yes and its end, what the team's page says at each time, the notice while the
agent writes, removing it, the digest's card with Copy, and the admin's settings. Boards and a hub on loopback, with the pages in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_teamoverview_page_0650.py
"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import disc_people
from test_board import CHROME
from test_teamoverview_link_0650 import ONLY_LINES, TeamOverviewCase
from test_watch import Browser

BOX = 'document.getElementById("morningBox")'
SETTINGS = 'document.getElementById("morningSettingsBox")'


class Tab(disc_people.Person):
    """A person's page as a tab of the one browser the test has. The tab that is asked something comes to the front."""

    def __init__(self, case, member, name, width=1280, height=800):
        self.case, self.member, self.name, self.browser = case, member, name, case.browser
        self.browser.let_in(member.info["port"], member.info["token"])
        self.page = self.browser.open("about:blank")
        self.browser.send("Page.enable", self.page)
        self.size(width, height)
        self.go()

    def run(self, script):
        self.browser.send("Page.bringToFront", self.page)
        return super().run(script)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class PageTest(TeamOverviewCase):
    def setUp(self):
        super().setUp()
        profile = Path(tempfile.mkdtemp(prefix="board-overview-"))
        self.browser = Browser(profile)
        self.addCleanup(shutil.rmtree, profile, ignore_errors=True)
        self.addCleanup(self.browser.close)

    def page(self, member, name, tab="", **how):
        person = Tab(self, member, name, **how)
        if tab:
            self.tab(person, tab)
        return person

    @staticmethod
    def tab(person, tab):
        person.run('showTeamPage(true, "' + tab + '")')
        person.until("morning.now")

    @staticmethod
    def text(person, element=BOX):
        return person.run("return " + element + " && " + element + ".innerText.replace(/\\s+/g, ' ')")

    def shows(self, person, words, element=BOX):
        person.until(element + " && " + element + ".innerText.replace(/\\s+/g, ' ').includes(" + json.dumps(words) + ")")

    def test_the_yes_its_end_and_the_waiting_day(self):
        self.until(lambda: self.read(self.alice)["view"])
        a = self.page(self.alice, "Alice", "settings")
        text = self.text(a, SETTINGS)
        for words in ("It goes to the team without asking you first, with your name on it.", "none of your private cards", "Without your yes, your agent is never used for this.", "May write: nobody"):
            self.assertIn(words, text)
        self.tab(a, "cards")
        self.assertIsNone(self.text(a))  # nobody allowed it yet
        self.tab(a, "settings")
        a.click("#morningWrite")
        self.shows(a, "Your agent may write it from", SETTINGS)
        self.shows(a, "May write: Alice", SETTINGS)
        self.assertTrue(self.read(self.alice)["write"])
        self.tab(a, "cards")
        self.shows(a, "No overview yet. The first one comes")
        self.tab(a, "settings")
        a.click("#morningOff")
        self.shows(a, "Turned off. Your agent is not used for this any more.", SETTINGS)
        self.assertEqual((self.read(self.alice)["write"], self.kept()["writers"]), (False, {}))
        a.click("#morningOnly")
        self.until(lambda: self.read(self.alice)["only"])

    def test_a_day_that_waits_promises_nothing(self):
        blake = self.joined("Blake")
        self.act(blake, "write", on=True)
        self.on_the_hub("Web shop")
        a = self.page(self.alice, "Alice", "cards")
        view = dict(self.read(self.alice)["view"], state="waiting")
        a.run("morning.now.view = " + json.dumps(view) + "; render()")
        self.assertIn("No overview yet today. No agent has begun it yet.", self.text(a))
        self.assertIn("at most 3 on a day", a.run('return yourYesParts({ write: false }, morning.now.view).map(e => e.textContent).join(" ")'))

    def test_from_the_notice_to_the_overview_and_its_removal(self):
        blake = self.joined("Blake")
        self.says(self.alice, {"lines": [{"text": "Checkout: <b>the form</b> is **done**, see W99.", "cards": ["c1"]}]})
        self.ready(self.alice)
        self.on_the_hub("Web shop")
        self.holds(self.alice)
        a, b = self.page(self.alice, "Alice"), self.page(blake, "Blake", "cards")
        self.due_now()
        a.run("openInbox()")
        self.shows(a, "Your agent is writing the team's overview. It reads 1 card the team shares.", 'document.getElementById("morningNotice")')
        self.shows(b, "Alice's agent has been writing it since")
        self.shows(b, "Your agent is not used today.")
        self.holds(self.alice, False)
        a.until('!document.getElementById("morningNotice")')
        self.shows(b, "Checkout: <b>the form</b> is **done**, see W99.")  # as typed
        self.shows(b, "Written by Alice's agent, today,")
        self.assertIsNone(b.run('return document.getElementById("morningRemove")'))
        b.click("#morningHide")
        b.until("!" + BOX + ".innerText.includes('Checkout')")
        b.go("#team/cards")
        b.until(BOX + " && document.getElementById('morningHide').textContent === 'Show'")
        self.assertNotIn("Checkout", self.text(b))
        b.click("#morningHide")
        self.shows(b, "Checkout")
        b.click("#morningBox .overcards .linkbtn")
        b.until('teamView.panel && teamView.panel.member === "alice" && teamView.panel.id === "w12"')
        self.tab(a, "cards")
        a.click("#morningRemove")
        self.shows(a, "Remove it for everybody?")
        a.click("#morningCancel")
        a.click("#morningRemove")
        a.click("#morningRemoveGo")
        self.shows(a, "Alice removed the overview of today.")
        self.shows(b, "Alice removed the overview of today.")

    def test_the_digests_card_and_copy(self):
        blake = self.joined("Blake")
        self.digest(blake)
        self.act(blake, "only", on=True)
        self.ready(self.alice)
        self.on_the_hub("Web shop")
        self.due_now()
        self.until(lambda: len(self.first_part(blake)) == 4)
        b = self.page(blake, "Blake")
        b.run('window.copied = []; Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (text) => { copied.push(text); } } }); expanded.dig = true; tabs.dig = "updates"; render();')
        b.until('document.querySelector(".foryou")')
        self.assertIn(ONLY_LINES[0], b.run('return document.querySelector(".foryou").innerText'))
        self.assertEqual(b.run('return document.getElementById("overviewCopy-digest-dig").parentElement.parentElement.innerText.replace(/\\s+/g, " ")'), "Copy Without the line only for you")
        b.click("#overviewCopy-digest-dig")
        b.until("copied.length")
        day = self.read(blake)["view"]["today"]
        [copied] = b.run("return copied")
        self.assertEqual(copied, "Overview, " + day + "\n• Checkout: the form is done.")
        # Neither part has a pin, which every session could read.
        self.assertEqual(b.run('return [document.querySelector(".foryou"), document.querySelector(".blocks .overcards")].map(e => !!e.closest(".pinrow"))'), [False, False])

    def test_an_admin_sets_it_and_turns_it_off_for_the_team(self):
        blake = self.joined("Blake")
        self.ready(blake)
        a, b = self.page(self.alice, "Alice", "settings"), self.page(blake, "Blake", "settings")
        self.assertIsNone(b.run('return document.getElementById("morningTeamOff") || document.getElementById("morningAt")'))
        a.run('const pick = document.getElementById("morningAt"); pick.value = "07:30"; pick.dispatchEvent(new Event("change"))')
        self.until(lambda: self.kept()["at"] == "07:30")
        a.click("#morningTeamOff")
        self.shows(a, "Turn off the overview for the whole team?", SETTINGS)
        a.click("#morningTeamOffGo")
        self.shows(a, "Off for the whole team.", SETTINGS)
        self.shows(b, "Off for the whole team.", SETTINGS)
        self.assertFalse(self.kept()["on"])
        a.click("#morningTeamOn")
        self.shows(a, "May write: Blake", SETTINGS)


if __name__ == "__main__":
    unittest.main()
