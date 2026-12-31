"""Tests of 0.63.0 on the page: the form for a card made from a discussion says what goes along, the link on the card opens the discussion at the first new message, and the
person lets the card's agent read there and ends it. Real boards and a real hub, each page in headless Chrome, in the board view and the split view.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_disc_card_page_0630.py
"""

import os
import unittest

from test_ask_page_0590 import PageCase
from test_board import CHROME

RELATION = 'document.querySelector("#head-%s .relations").textContent'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class DiscCardPageTest(PageCase):
    def made(self, a, card, reads=False):
        """Alice makes a card in the form, and it is open on her page."""
        a.press("Actions")
        a.press("Make a work card...")
        a.click("#worktext-disc-" + card)
        a.type("Draw the calm one.")
        if reads:
            a.click("#workreads-disc-" + card)
        hint = a.run('return document.querySelector("#panel-disc-%s .hint").textContent' % card)
        a.press("Send to Claude")
        a.until('document.querySelector("#workcards-disc-%s")' % card)
        a.click('#workcards-disc-%s [id^="opencard-"]' % card)
        work = a.run('return state.streams.find(c => c.fromDisc).id')
        a.until('document.querySelector("#fordisc-%s")' % work)
        return work, hint

    def test_what_goes_along_is_said_before_and_stands_on_the_card(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                card = self.talk("In the " + view + " view", lines=("Two drafts are ready: https://shop.example/a", "And one more."))
                a = self.page(self.alice, "alice")
                self.open(card, a, view)
                work, hint = self.made(a, card)
                self.assertIn("Claude gets what you type here, and as your colleagues' words the first message, by Blake and 1 link. It gets nothing else of the discussion.", hint)
                self.assertEqual(a.run("return " + RELATION % work), "From the discussion In the " + view + " view2 messages")
                a.click("#tab-updates-" + work)
                box = a.run('const b = document.getElementById("fromdisc-%s"); return [b.textContent, b.querySelector("ul a").href, [...b.querySelectorAll("[data-whose]")].map(e => e.dataset.whose)]' % work)
                self.assertIn("Two drafts are ready: https://shop.example/aThe first message, by Blake", box[0])
                self.assertEqual(box[1:], ["https://shop.example/a", ["theirs", "theirs"]])
                self.assertFalse(a.run('return !!document.getElementById("mayread-%s")' % work))
                self.alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": work}], "page": True})
                self.close(a)

    def test_the_link_says_how_many_are_new_and_opens_the_first_of_them(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                card = self.talk("In the " + view + " view", lines=("One.", "Two."))
                a = self.page(self.alice, "alice")
                self.open(card, a, view)
                self.tab(a, card, "talk")
                a.until('discCard("disc-%s").disc.unread === 0' % card)  # both were on her screen
                work, _ = self.made(a, card)
                for n in range(3):
                    self.says(self.blake, card, "Later " + str(n) + ".")
                a.until(RELATION % work + '.endsWith("5 messages3 new")')
                a.click("#fordisc-" + work)
                a.until('document.querySelector("#line-disc-%s-3.jumpmark")' % card)
                a.until('discCard("disc-%s").disc.unread === 0' % card)
                self.alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": work}], "page": True})
                self.close(a)

    def test_the_agent_reads_only_while_the_person_allows_it(self):
        card = self.talk(lines=("Two drafts are ready.", "Take the calm one."))
        a = self.page(self.alice, "alice")
        self.open(card, a)
        work, hint = self.made(a, card, reads=True)
        self.assertIn("It may read the whole discussion, also what is written there later, and writes the card's Summary from it. It never posts there.", hint)
        self.assertEqual(a.run('return document.getElementById("mayread-%s").textContent' % work), "Claude may read this discussion. Do not allow")
        self.assertIn("Take the calm one.", self.alice.cli("discussion", work).stdout)
        a.click("#mayreadstop-" + work)
        a.until('!document.getElementById("mayread-%s")' % work)
        self.assertNotIn("Take the calm one.", self.alice.cli("discussion", work).stdout)
        entry = 'document.getElementById("mayreadbox-%s")' % work
        a.click("#actions-" + work)
        self.assertEqual(a.run("const e = %s; return [e.textContent, e.getAttribute('role'), e.getAttribute('aria-checked')]" % entry), ["Claude may read the discussion", "menuitemcheckbox", "false"])
        a.click("#mayreadbox-" + work)
        a.until('document.getElementById("mayread-%s")' % work)
        self.assertIn("Take the calm one.", self.alice.cli("discussion", work).stdout)

    def test_the_card_says_what_became_of_the_discussion(self):
        card = self.talk(lines=("Two drafts are ready.",))
        a = self.page(self.alice, "alice")
        self.open(card, a)
        work, _ = self.made(a, card, reads=True)
        self.ask_board(self.blake, "delete", card=card, press="d" * 24)
        a.until(RELATION % work + '.endsWith("deleted by Blake")')
        self.assertFalse(a.run('return !!document.getElementById("fordisc-%s") || !!document.getElementById("mayread-%s")' % (work, work)))
        a.click("#tab-updates-" + work)
        self.assertIn("Two drafts are ready.", a.run('return document.getElementById("fromdisc-%s").textContent' % work))


if __name__ == "__main__":
    unittest.main()
