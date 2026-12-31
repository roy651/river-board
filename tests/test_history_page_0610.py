"""Tests of a card's History on the page: folded under the Summary, the newest line first, a line that the person deletes after a second press, what a teammate sees
of it, and "Move to the team backlog..." on a card with an open ask. Real boards and a real hub, each page in headless Chrome with a real mouse and real keys, in the
stacked and the split view.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_history_page_0610.py
"""

import os
import unittest

from disc_people import PeopleCase
from test_backlog_0590 import BacklogCase
from test_board import CHROME
from test_history_0610 import ASK

# The texts of the lines in the open card, from the top.
SHOWN = 'return [...document.querySelectorAll("#head-shop")].flatMap(head => [...head.closest(".stream").querySelectorAll(".history .histtext")].map(e => e.textContent))'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class HistoryPageTest(BacklogCase, PeopleCase):
    def setUp(self):
        super().setUp()
        self.write(self.alice, "streams", "shop", no=41, title="Web shop", state="idle", summary="Going on.", blocks=[{"t": "p", "v": "The old index stays."}])
        self.write(self.alice, "streams", "other", no=42, title="Other", state="idle")

    def open(self, person, card="shop", view="stacked"):
        person.run("setView('%s')" % view)
        person.run("openCard(state.streams.find(c => c.id === '%s'))" % card)
        person.until("document.getElementById('head-%s')" % card)

    def lines(self, member=None):
        return [line["text"] for line in (member or self.alice).card("shop").get("history", [])]

    def test_it_is_folded_under_the_summary_and_a_line_goes_after_a_second_press(self):
        self.sets(self.alice, "shop", history=["The new index was slower, see W42.", "It is built `each night`."])
        a = self.page(self.alice, "alice")
        for view in ("stacked", "split"):
            with self.subTest(view):
                self.open(a, view=view)
                fold = '([...document.querySelectorAll("details.fold > summary")].find(e => e.textContent.startsWith("History (")))'
                a.until(fold)
                self.assertTrue(a.run('const fold = %s; return fold.getBoundingClientRect().top > [...document.querySelectorAll(".face p")].find(e => e.textContent === "The old index stays.").getBoundingClientRect().bottom' % fold))
                if not a.run("return %s.parentNode.open" % fold):
                    a.click(fold)
                self.assertEqual(a.run(SHOWN)[-2:], ["It is built each night.", "The new index was slower, see W42."])
                self.assertIn("Your team sees these lines, as it sees the Summary.", a.run("return %s.parentNode.textContent" % fold))
                a.until('[...document.querySelectorAll(".history .namelink")].some(e => e.textContent === "W42")')
                # One press asks, Cancel keeps it, and the second press takes the line away, and that one alone.
                line = "Wrong, " + view
                self.sets(self.alice, "shop", history=line)
                a.until('document.querySelector(".history .histtext").textContent === "%s"' % line)
                a.click('.history li:first-child button')
                a.until('document.querySelector(".history li:first-child button").textContent === "Delete this line"')
                self.assertTrue(a.run('return document.activeElement === document.querySelector(".history li:first-child button")'))
                a.press("Cancel")
                self.assertEqual((self.lines()[-1], a.run('return document.querySelector(".history li:first-child button").textContent')), (line, "Delete"))
                a.click('.history li:first-child button')
                a.press("Delete this line")
                a.until('document.querySelector(".history .histtext").textContent !== "%s"' % line)
                self.assertEqual(self.lines(), ["The new index was slower, see W42.", "It is built `each night`."])

    def test_a_choice_of_the_person_stands_there_with_the_name_of_the_ask(self):
        self.write(self.alice, "items", "d1", **dict(ASK, stream="shop"))
        a = self.page(self.alice, "alice")
        self.open(a)
        a.until('document.querySelector("#tab-needs-shop")')
        a.click("#tab-needs-shop")
        a.press("The old one")
        a.press("Send to Claude")
        self.until(lambda: self.lines() == ["Which index? The old one"])
        a.click("#tab-updates-shop")
        a.click('([...document.querySelectorAll("details.fold > summary")].find(e => e.textContent === "History (1)"))')
        self.assertEqual(a.run('return [...document.querySelectorAll(".history li")].map(e => [e.querySelector(".histtext").textContent, e.querySelector(".askid").textContent])'), [["Which index? The old one", "W41-D1"]])

    def test_a_private_card_says_so_and_a_card_without_lines_has_none(self):
        self.sets(self.alice, "shop", history="One.", private=True)
        a = self.page(self.alice, "alice")
        self.open(a)
        a.click('([...document.querySelectorAll("details.fold > summary")].find(e => e.textContent === "History (1)"))')
        self.assertIn("Only you see these lines while this card is private.", a.run('return document.querySelector(".history").parentNode.textContent'))
        self.assertEqual(a.run("return historyPart(state.streams.find(c => c.id === 'other')).length"), 0)

    def test_a_line_from_the_private_time_has_a_lock_and_the_teammate_does_not_see_it(self):
        self.sets(self.alice, "shop", private=True)
        self.sets(self.alice, "shop", history="Cara goes in March.")
        self.sets(self.alice, "shop", private=False)
        self.sets(self.alice, "shop", history="In the open.")
        a = self.page(self.alice, "alice")
        self.open(a)
        a.click('([...document.querySelectorAll("details.fold > summary")].find(e => e.textContent === "History (2)"))')
        rows = 'return [...document.querySelectorAll(".history li")].map(e => [e.querySelector(".histtext").textContent, (e.querySelector(".histlock") || {}).title || ""])'
        self.assertEqual(a.run(rows), [["In the open.", ""], ["Cara goes in March.", "Written while this card was private. Your team does not see it."]])
        self.assertIn("Your team sees these lines, as it sees the Summary, but not those with a lock.", a.run('return document.querySelector(".history").parentNode.textContent'))
        self.assertEqual(a.run('return ownForm(state.streams.find(c => c.id === "shop")).history.lines.map(l => l.text)'), ["In the open."])

    def test_a_teammate_reads_it_on_the_teams_page_and_has_no_button(self):
        self.sets(self.alice, "shop", history=["One.", "Two."])
        self.until(lambda: "history" in (self.blake.call("GET", "/api/team/card?member=alice&id=shop")[1].get("card") or {}), 30)
        b = self.page(self.blake, "blake")
        b.run("openTeamCard('alice', 'shop')")
        b.click('([...document.querySelectorAll("#teamCard details.fold > summary")].find(e => e.textContent === "History (2)"))')
        self.assertEqual(b.run('return [[...document.querySelectorAll("#teamCard .histtext")].map(e => e.textContent), document.querySelectorAll("#teamCard .history button").length]'), [["Two.", "One."], 0])

    def test_a_card_with_an_open_ask_goes_to_the_team_backlog_in_one_press(self):
        a = self.page(self.alice, "alice")
        for view, asks in (("stacked", ["Which index?"]), ("split", ["Which index?", "Which day?"])):
            with self.subTest(view):
                card = "goes-" + view
                self.write(self.alice, "streams", card, no=50 + len(asks), title="Goes, " + view, state="you")
                for n, title in enumerate(asks):
                    self.write(self.alice, "items", card + str(n), **dict(ASK, stream=card, title=title))
                a.until("state.items.filter(i => i.stream === '%s').length === %d" % (card, len(asks)))
                self.open(a, card, view)
                a.click("#actions-" + card)
                a.press("Move to the team backlog...")
                said = a.run('return document.querySelector("#toteamcloses-%s").textContent' % card)
                self.assertEqual(said, "This closes W51-D1 “Which index?”, which Claude asks you." if len(asks) == 1 else "This closes what Claude asks you:W52-D1 “Which index?”W52-D2 “Which day?”")
                a.click("#toteamgo-" + card)
                self.until(lambda: self.alice.card(card).get("archived"))
                self.assertEqual({item["status"] for item in self.docs(self.alice, "items").values() if item["stream"] == card}, {"closed"})
                self.until(lambda: any(row["title"] == "Goes, " + view for row in self.rows(self.blake).values()))

    def test_a_card_does_not_go_while_an_answer_to_its_ask_is_typed_and_not_sent(self):
        a = self.page(self.alice, "alice")
        for view in ("stacked", "split"):
            with self.subTest(view):
                card = "typed-" + view
                self.write(self.alice, "streams", card, no=60 + (view == "split"), title="Typed, " + view, state="you")
                self.write(self.alice, "items", card, **dict(ASK, stream=card))
                a.until("state.items.some(i => i.stream === '%s')" % card)
                self.open(a, card, view)
                a.click("#tab-needs-" + card)
                a.click("#reply-" + card)
                a.type("Neither of them")
                a.click("#actions-" + card)
                a.press("Move to the team backlog...")
                said = a.run('return document.querySelector("#toteamunsent-%s").textContent' % card)
                self.assertRegex(said, r"^Your answer to W6\d-D1 is not sent\. Send it, or empty its box, before you move the card\. Open the question$")
                self.assertTrue(a.run('return document.querySelector("#toteamgo-%s").disabled' % card))
                a.press("Open the question")
                a.until('!document.querySelector("#toteamgo-%s") && document.querySelector("#reply-%s")' % (card, card))
                self.assertEqual(a.run('return document.querySelector("#reply-%s").value' % card), "Neither of them")
                # Emptied, the card goes.
                a.click("#reply-" + card)
                for _ in "Neither of them":
                    a.key("Backspace")
                self.assertEqual(a.run('return document.querySelector("#reply-%s").value' % card), "")
                a.click("#actions-" + card)
                a.press("Move to the team backlog...")
                a.click("#toteamgo-%s:enabled" % card)
                self.until(lambda: self.alice.card(card).get("archived"))


del BacklogCase, PeopleCase  # else unittest finds them here once more


if __name__ == "__main__":
    unittest.main()
