"""Tests of the backlog on the page, 0.59.0: the group, a new card, taking one with the card's text or without it, two people at once, how it stands with the others, giving it back, and
one out of a discussion. Real boards and a real hub, each page in headless Chrome with a real mouse and real keys, in the board view and the split view.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_backlog_page_0590.py
"""

import json
import os
import unittest

from disc_people import PeopleCase
from test_backlog_0590 import ABOUT, TITLE, BacklogCase
from test_board import CHROME
from test_discussions_link_0580 import WORD, press
from test_discussions_page_0580 import GROUP, TEAM_TAB

HEAD = 'document.querySelector("#head-disc-%s .chips").textContent'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class BacklogPageTest(BacklogCase, PeopleCase):
    def open(self, card, person, view="stacked"):
        person.run("setView('%s')" % view)
        person.click('[id^="tab-t:"]')
        person.until('discCard("disc-%s")' % card)
        person.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
        person.until('document.querySelector("#taken-disc-%s") || document.querySelector("#tab-talk-disc-%s")' % (card, card))
        if not person.run('return !!document.querySelector("#taken-disc-%s") || discCard("disc-%s").disc.kind !== "backlog"' % (card, card)):
            person.click("#tab-updates-disc-" + card)

    def close(self, *people):
        for person in people:
            person.browser.send("Page.navigate", person.page, url="about:blank")

    def work(self, member, card):
        return next((doc_id for doc_id, one in self.docs(member, "streams").items() if (one.get("teamCard") or {}).get("id") == card), None)

    def test_each_takes_one_and_finishes_it_and_the_other_sees_it(self):
        """What the person asked for: each took a card and finished it, and the others saw that without asking."""
        for view in ("stacked", "split"):
            with self.subTest(view):
                people = {"Alice": (self.alice, self.page(self.alice, "alice")), "Blake": (self.blake, self.page(self.blake, "blake"))}
                a = people["Alice"][1]
                for _, one in people.values():
                    one.run("setView('%s')" % view)
                a.click("#newStream")
                a.click("#addBacklog")
                a.type("Photos, " + view)
                a.key("Enter")
                a.type("Twelve pictures.")
                self.assertEqual(a.run('return [document.getElementById("discHeading").textContent, discStateBox.value]'), ["New backlog card", "idea"])
                a.press("Put it in the backlog")
                a.until('document.querySelector(".takenbox")')
                first = a.run("return chosenId.slice(5)")
                second = self.put(self.blake, title="Prices, " + view)
                for name, other, card in (("Blake", "Alice", first), ("Alice", "Blake", second)):
                    member, page = people[name]
                    seen = people[other][1]
                    self.open(card, page, view)
                    if card == first:
                        self.assertIn("An idea.", page.run('return document.querySelector("#taken-disc-%s").textContent' % card))
                        page.press("Make it ready")
                    page.until('document.querySelector("#take-disc-%s")' % card)
                    page.press("I take it...")
                    page.type("Go on with it.")
                    page.press("I take it")
                    seen.until('discCard("disc-%s") && %s.includes("taken by %s")' % (card, HEAD % card, name) if view == "stacked" else 'discCard("disc-%s").disc.taker && discCard("disc-%s").disc.taker.name === "%s"' % (card, card, name))
                    self.until(lambda: self.work(member, card))  # the team hears of it before the work card is made
                    work = self.work(member, card)
                    member.cli("update", "streams", work, "--data", '{"state": "running"}')
                    seen.until('(discCard("disc-%s").disc.work || {}).state === "running"' % card)
                    self.sets(member, work, state="done")
                    seen.until('discCard("disc-%s").disc.state === "done"' % card)
                    self.assertEqual(seen.run('const s = discCard("disc-%s"); return [discPills(s)[0].textContent, discPlace(s)]' % card)[0], "done by " + name)
                self.close(*(one for _, one in people.values()))

    def test_the_group_stands_in_its_order_and_done_is_folded(self):
        a = self.page(self.alice, "alice")
        a.click('[id^="tab-t:"]')
        a.until('document.querySelector("#group-backlog .empty")')
        idea, ready, taken, done = self.put(title="Idea", state="idea"), self.put(title="Ready"), self.put(title="Taken"), self.put(title="Done")
        self.take(self.blake, taken)
        self.sets(self.blake, self.take(self.blake, done)["work"], state="done")
        self.stands(self.alice, done, "done")
        a.until('document.querySelector("#band-backdone")')
        self.assertEqual(a.run("return " + GROUP % "backlog"), [ready, taken, idea])
        self.assertEqual(a.run('return [...document.querySelectorAll("#group-backlog .groupcards > .wait")].map(e => e.textContent)'), ["Ready 1", "Taken 1", "Ideas 1"])
        self.assertEqual(a.run('return [document.querySelector("#band-backdone").getAttribute("aria-expanded"), document.querySelector("#band-backdone").textContent]'), ["false", "Done in the backlog1"])
        self.assertLess(a.run('return document.querySelector("#group-talks").getBoundingClientRect().top'), a.run('return document.querySelector("#group-backlog").getBoundingClientRect().top'))

    def test_what_the_agent_gets_stands_there_whole_before_the_press(self):
        for view, tick in (("stacked", True), ("split", False)):
            with self.subTest(view=view, tick=tick):
                card = self.put(title="In the " + view + " view", text="First.\n\n" + "Long. " * 400 + WORD)
                a = self.page(self.alice, "alice")
                self.open(card, a, view)
                a.press("I take it...")
                self.assertEqual(a.run('return [document.activeElement.id, document.querySelector("#workgive-disc-%s").checked, document.querySelector("#workquote-disc-%s").textContent.includes("%s")]' % (card, card, WORD)), ["worktext-disc-" + card, True, True])
                self.assertIn("Written by Blake", a.run('return document.querySelector("#workquote-disc-%s").textContent' % card))
                a.type("Begin with the first.")
                if not tick:
                    a.click("#workgive-disc-" + card)
                    self.assertIn("Claude gets your words and the title above, and nothing else of the card.", a.run('return document.querySelector("#panel-disc-%s").textContent' % card))
                a.press("I take it")
                a.until('document.querySelector("#openwork-disc-%s")' % card)
                work = self.work(self.alice, card)
                self.assertEqual(WORD in json.dumps(self.docs(self.alice, "items")[work]), tick)
                a.press("Open my card")
                a.until('document.querySelector("#fordisc-%s")' % work)
                self.assertIn("From the backlog: ", a.run('return document.querySelector("#fordisc-%s").parentNode.textContent' % work))
                self.close(a)

    def test_the_second_one_reads_who_has_it_and_keeps_the_words(self):
        card = self.put()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("I take it...")
        a.type("I begin today.")
        a.run("const real = window.board.shared; window.board.shared = async (act, body) => { if (act === 'take') await new Promise(done => { window.goOn = done; }); return real(act, body); };")
        a.press("I take it")
        a.until("window.goOn")
        self.take(self.blake, card)
        a.run("goOn()")
        a.until('document.querySelector("#panel-disc-%s .notechanged")' % card)
        self.assertRegex(a.run('return document.querySelector("#panel-disc-%s .notechanged").textContent' % card), r"^Blake has it since \d\d:\d\d\. Yours are kept:$")
        self.assertIsNone(self.work(self.alice, card))
        # Closed, they are found again, to be copied, until she puts them away.
        a.key("Escape")
        a.press("Actions")
        a.press("Your words for it...")
        self.assertEqual(a.run('return document.querySelector("#workwords-disc-%s pre").textContent' % card), "I begin today.")
        a.press("Put them away")
        a.press("Actions")
        self.assertFalse(a.run('return [...document.querySelectorAll("#actionsmenu-disc-%s button")].some(b => b.textContent.startsWith("Your words"))' % card))

    def test_words_for_a_work_card_that_is_there_already_are_kept(self):
        for how in ("lost answer", "two windows"):
            with self.subTest(how):
                card = self.put(title=how)
                a = self.page(self.alice, "alice")
                self.open(card, a)
                a.press("I take it...")
                a.type("Go on.")
                if how == "lost answer":
                    a.run("const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === 'take' && !window.once) { window.once = true; throw Object.assign(new Error('no answer'), { noAnswer: true }); } return answer; };")
                    a.press("I take it")
                    a.until("window.once")
                else:
                    self.take(self.alice, card, text="In another window.")
                a.until('document.querySelector("#workwords-disc-%s")' % card)
                self.assertEqual(a.run('return [document.querySelector("#panel-disc-%s .notechanged").textContent, document.querySelector("#workwords-disc-%s pre").textContent, !!document.querySelector("#workgo-disc-%s")]' % (card, card, card)),
                                 ["Your work card for it is there already, with other words. Yours are kept:", "Go on.", False])
                a.click("#wordsopen-disc-" + card)
                a.until('document.querySelector("#fordisc-%s")' % self.work(self.alice, card))
                self.close(a)

    def test_a_text_that_changes_while_the_form_is_open_waits_for_another_look(self):
        card = self.put(text="First.\n\n" + "Long. " * 400)
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("I take it...")
        a.type("Go on.")
        # Where she reads in the text stays over a redraw.
        a.run('document.querySelector("#workquote-disc-%s").scrollTop = 120; await new Promise(done => setTimeout(done, 100)); render(); await new Promise(done => setTimeout(done, 50));' % card)
        self.assertEqual(a.run('return document.querySelector("#workquote-disc-%s").scrollTop' % card), 120)
        self.act(self.blake, "summary", card, version=1, text="First.\n\nAnd delete the old shop first.")
        a.until('document.querySelector("#panel-disc-%s .notechanged")' % card)
        self.assertEqual(a.run('return [document.querySelector("#workgo-disc-%s").disabled, document.querySelector("#workgive-disc-%s").checked, document.querySelector("#panel-disc-%s .notechanged").textContent.slice(0, 48)]' % (card, card, card)),
                         [True, False, "Blake changed the text since you opened this. Lo"])
        a.click("#workgive-disc-" + card)
        a.press("I take it")
        a.until('document.querySelector("#openwork-disc-%s")' % card)
        self.assertIn("delete the old shop", json.dumps(self.docs(self.alice, "items")[self.work(self.alice, card)]["passed"]))

    def test_an_untouched_private_tick_follows_the_teams_default(self):
        card = self.put()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("I take it...")
        a.key("Escape")
        _, admin = self.hub.member("Avery", "admin")
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "private"}, admin)[0], 200)
        a.until('team.link.visibility === "private"')
        a.press("I take it...")
        self.assertTrue(a.run('return document.querySelector("#workprivate-disc-%s").checked' % card))
        a.press("I take it")
        a.until('document.querySelector("#openwork-disc-%s")' % card)
        self.assertNotIn("private", self.alice.card(self.work(self.alice, card)))  # it follows the default from now on, as any card
        self.stands(self.blake, card, "taken", "idle")
        self.assertEqual(self.titles(card), [None])

    def test_a_press_that_meets_the_answer_to_the_one_before_is_not_lost(self):
        """The answer to "Make it ready" comes while the button is down on "Suggest a change"."""
        card = self.put(state="idea")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.run("const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === 'ready') await new Promise(done => { window.goOn = done; }); return answer; };")
        a.press("Make it ready")
        a.until("window.goOn")
        a.press("Suggest a change", during=lambda: a.run("goOn(); await new Promise(done => setTimeout(done, 400))"))
        a.until('document.querySelector("#sumtext-disc-%s")' % card)

    def test_a_corrected_new_card_is_one_card_with_the_words_of_now(self):
        talk = self.opened(self.alice)
        for how in ("from the group", "out of a discussion"):
            with self.subTest(how):
                a = self.page(self.alice, "alice")
                self.open(talk, a)
                a.run("const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === 'put' && !window.once) { window.once = true; throw Object.assign(new Error('no answer'), { noAnswer: true }); } return answer; };")
                if how == "from the group":
                    a.click("#newBacklogLink")
                    a.type("Photos")
                    a.key("Enter")
                    box, state = "#discText", "#discState"
                else:
                    a.press("Actions")
                    a.press("Make a work card...")
                    a.run('const p = document.querySelector("#workplace-disc-%s"); p.value = "backlog"; p.dispatchEvent(new Event("change"))' % talk)
                    box, state = "#worktext-disc-" + talk, "#workstate-disc-" + talk
                a.click(box)
                a.type("Old words")
                before = {card for card, row in self.rows(self.alice).items() if row["kind"] == "backlog"}
                a.press("Put it in the backlog")
                a.until("window.once")
                a.until('document.querySelector("%s").value === "Old words"' % box)
                a.click(box)
                a.type(", and new ones")
                a.run('const p = document.querySelector("%s"); p.value = "ready"; p.dispatchEvent(new Event("change"))' % state)
                a.press("Put it in the backlog")
                a.until('!document.querySelector("%s") || discForm.hidden && !panel' % box)
                made, = {card for card, row in self.rows(self.alice).items() if row["kind"] == "backlog"} - before
                self.assertEqual(self.stands(self.blake, made, "ready")["state"], "ready")
                self.assertEqual(self.ask_board(self.blake, "read", card=made)["card"]["summary"]["blocks"][0]["v"], "Old words, and new ones")
                self.close(a)

    def test_private_ticked_in_the_form_is_on_the_work_card(self):
        card = self.put()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("I take it...")
        a.click("#workprivate-disc-" + card)
        a.press("I take it")
        a.until('document.querySelector("#openwork-disc-%s")' % card)
        self.assertIs(self.alice.card(self.work(self.alice, card))["private"], True)

    def test_a_work_card_on_ice_asks_nothing(self):
        card = self.put()
        work = self.take(self.alice, card)["work"]
        a = self.page(self.alice, "alice")
        self.open(card, a)
        self.sets(self.alice, work, archived=True, onIce="2026-12-28T10:00:00Z")
        self.stands(self.blake, card, "taken", "on ice")
        a.until('document.querySelector("#taken-disc-%s").textContent.includes("on ice")' % card)
        self.assertEqual(a.run('return [backlogAsks(discCard("disc-%s")), !!document.querySelector("#taken-disc-%s.asks")]' % (card, card)), [False, False])

    def test_who_deletes_a_card_reads_who_has_it(self):
        card = self.put()
        self.take(self.alice, card)
        b = self.page(self.blake, "blake")
        self.open(card, b)
        b.until('discCard("disc-%s").disc.taker' % card)
        b.press("Actions")
        b.press("Delete...")
        self.assertRegex(b.run('return document.querySelector("#panel-disc-%s").textContent' % card), r"Nobody wrote on it yet\. Alice has it since \d\d:\d\d\. It goes for everybody")

    def test_the_focus_stays_with_the_card_after_a_press(self):
        card = self.put(state="idea")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Make it ready")
        a.until("document.activeElement.id === 'take-disc-%s'" % card)
        self.take(self.alice, card)
        a.until('document.querySelector("#giveback-disc-%s")' % card)
        a.press("Give it back")
        a.until("document.activeElement.id === 'take-disc-%s'" % card)

    def test_a_work_card_that_is_gone_or_unfinished_asks_its_person_and_nobody_else(self):
        a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
        for how, answer, state in (("deleted", "Give it back", "ready"), ("archived", "It is done", "done"), ("deleted", "Make the work card...", "taken")):
            with self.subTest(how=how, answer=answer):
                card = self.put(title=how + ", " + answer)
                work = self.take(self.alice, card)["work"]
                self.stands(self.blake, card, "taken", "idle")
                self.open(card, a), self.open(card, b)
                a.until("!" + TEAM_TAB + '.querySelector(".n")')
                if how == "deleted":
                    self.alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": work}], "page": True})
                else:
                    self.sets(self.alice, work, archived=True)
                a.until('document.querySelector("#taken-disc-%s.asks")' % card)
                self.assertEqual(a.run("return " + TEAM_TAB + '.querySelector(".n").textContent'), "1")
                self.assertIn("Give it back?", a.run('return document.querySelector("#taken-disc-%s").textContent' % card))
                self.assertIn("Alice has it since", b.run('return document.querySelector("#taken-disc-%s").textContent' % card))
                a.press(answer)
                if state == "taken":
                    a.press("Make the work card")
                    a.until('!document.querySelector("#taken-disc-%s.asks")' % card)
                    self.until(lambda: self.work(self.alice, card))  # the page asks nothing from the press on
                self.stands(self.blake, card, state)
                a.until("!" + TEAM_TAB + '.querySelector(".n")')

    def test_a_discussion_puts_a_card_into_the_backlog(self):
        talk = self.opened(self.alice)
        self.reaches(self.blake, talk)
        a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
        self.open(talk, a), self.open(talk, b)
        a.press("Actions")
        a.press("Make a work card...")
        a.run('const p = document.querySelector("#workplace-disc-%s"); p.value = "backlog"; p.dispatchEvent(new Event("change"))' % talk)
        a.click("#worktext-disc-" + talk)
        a.type("Twelve pictures.")
        a.press("Put it in the backlog")
        a.until('document.querySelector("#workcards-disc-%s")' % talk)
        row = lambda: b.run('return (document.querySelector("#workcards-disc-%s li") || {}).textContent || ""' % talk)
        b.click("#tab-updates-disc-" + talk)
        self.until(lambda: row() == "ideaWhich look for the web shop?in the backlog")
        card = next(card for card, one in self.rows(self.blake).items() if one["kind"] == "backlog")
        self.act(self.blake, "ready", card, state="ready")
        self.take(self.blake, card)
        a.until('document.querySelector("#workcards-disc-%s li").textContent.startsWith("taken by Blake")' % talk)  # as that card stands, not as it did
        a.click('#workcards-disc-%s [id^="opencard-"]' % talk)
        a.until('document.querySelector("#taken-disc-%s")' % card)
        self.assertEqual([one for one in self.docs(self.alice, "streams").values() if one.get("teamCard")], [])  # nothing on her board

    def test_two_weeks_without_a_change_are_said_quietly(self):
        card = self.put()
        self.take(self.alice, card)
        self.stands(self.blake, card, "taken", "idle")
        b = self.page(self.blake, "blake")
        self.open(card, b)
        self.assertFalse(b.run('return document.querySelector("#taken-disc-%s").textContent.includes("No change")' % card))
        # Taken long ago; its work card changed so many days ago.
        old = lambda days: b.run('const c = discCard("disc-%s").disc, ago = (n) => new Date(Date.now() - n * 86400000).toISOString(); c.taker = Object.assign({}, c.taker, { at: ago(40) }); c.work = Object.assign({}, c.work, { at: ago(%d) }); render(); return quietDays(discCard("disc-%s"))' % (card, days, card))
        self.assertEqual([old(13), old(16)], [0, 16])
        self.assertRegex(b.run('return document.querySelector("#head-disc-%s").textContent' % card), r"No change for \d+ days")
        self.assertFalse(b.run("return !!" + TEAM_TAB + '.querySelector(".n, .newdot")'))

    def test_a_board_that_shows_no_backlog_is_named_as_such(self):
        card = self.put(self.alice)
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.click("#ask-disc-" + card)
        a.type("@Blake ")
        a.run('team.members.find(m => m.name === "Blake").backlog = false; document.querySelector("#ask-disc-%s").dispatchEvent(new Event("input"))' % card)
        self.assertEqual(a.run('return document.querySelector("#names-ask-disc-%s").textContent' % card), "Blake does not hear of it: that board is older and shows no backlog.")

    def test_the_form_is_whole_in_a_low_and_in_a_narrow_window(self):
        card = self.put(text="Long. " * 300)
        for view, width, height in (("stacked", 1280, 480), ("split", 1280, 480), ("stacked", 400, 480), ("stacked", 1280, 420)):
            with self.subTest(view=view, width=width, height=height):
                a = self.page(self.alice, "alice", width=width, height=height)
                self.open(card, a, view)
                a.press("I take it...")
                self.assertEqual(a.run("""await new Promise(done => setTimeout(done, 100)); const p = document.getElementById("panel-disc-%s"), r = p.getBoundingClientRect(), pane = cardPane();
return [r.top >= (pane ? pane.getBoundingClientRect().top : headerBottom()) - 1, r.bottom <= innerHeight + 1, r.left >= 0 && r.right <= innerWidth, p.scrollWidth <= p.clientWidth, (() => { const b = p.querySelector("[id^=workgo-]").getBoundingClientRect(); return b.top >= r.top && b.bottom <= r.bottom; })(),
(() => { const order = [...p.querySelectorAll("[id]")].map(e => e.id.split("-disc-")[0]); return order.indexOf("workprivate") < order.indexOf("workgive"); })(),
(() => { p.scrollTop = 0; const t = p.querySelector("[id^=workprivate-]").getBoundingClientRect(), over = document.elementFromPoint(t.left + 5, t.top + 5); return over === p.querySelector("[id^=workprivate-]"); })()];""" % card), [True] * 7)
                a.press("Cancel")
                a.until("!panel")
                self.close(a)


if __name__ == "__main__":
    unittest.main()
