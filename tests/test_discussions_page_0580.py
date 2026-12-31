"""Tests of the discussions of 0.58.0 on the page: the group on the team's tab, the card with its three tabs, the chat and whom a line names, new
lines, the summary and two edits at once, closing, opening again, deleting, and what the page does while the team's server is away. Real boards and
a real hub, each page in headless Chrome with a real mouse and real keys, in the board view and the split view, also in a low window.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_discussions_page_0580.py
"""

import json
import os
import time
import unittest
from unittest import mock

import test_team3_page
from disc_people import PeopleCase
from test_board import CHROME
from test_discussions_link_0580 import press
from test_layout_0380 import card
from test_notes_clear_0550 import SECRET

TITLE, FIRST = "Which look for the web shop?", "Two drafts are ready."
LINES = '[...document.querySelectorAll("#streams .talk > .said")].map(e => [e.querySelector(".who b").textContent, (e.querySelector(".txt") || e.querySelector(".wait")).textContent, (e.querySelector(".newtag") || {}).textContent || ""])'
TEAM_TAB = '[...document.querySelectorAll("#boardTabs [role=tab]")].find(t => t.id.startsWith("tab-t:"))'
GROUP = '[...document.querySelectorAll("#group-%s [data-stream]")].map(e => e.dataset.stream.slice(5))'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class PressTest(PeopleCase):
    def setUp(self):
        super().setUp()
        self.blake = self.joined("Blake")
        for member in (self.alice, self.blake):
            self.team(member, "share", answer="all")

    def discussion(self, member, card, page):
        """Goes to the team's tab and opens this discussion there."""
        page.click('[id^="tab-t:"]')
        page.until('discCard("disc-%s")' % card)
        page.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
        page.until('document.querySelector("#tab-talk-disc-%s")' % card)

    def box(self, card):
        return "#ask-disc-" + card

    def test_two_people_talk_and_one_names_the_other(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
                for one in (a, b):
                    one.run("setView('%s')" % view)
                a.click("#newStream")
                a.click("#addDisc")
                a.type(TITLE)
                a.key("Enter")
                a.type(FIRST + " @bl")
                a.until('document.querySelector("#atlist [aria-selected=true]").textContent === "Blake"')
                a.key("Enter")  # takes the name, and sends nothing
                self.assertEqual(a.run('return [document.getElementById("discText").value, discForm.hidden]'), [FIRST + " @Blake ", False])
                a.press("Post to the team")
                a.until("document.querySelector('#streams .talk')")
                card = a.run("return chosenId.slice(5)")
                self.assertEqual(a.run("return [discForm.hidden, " + LINES + "]"), [True, [["You", FIRST + " @Blake", ""]]])

                # Blake sees from any tab that a line names him, and reads it.
                b.until(TEAM_TAB + '.querySelector(".n")')
                self.assertEqual(b.run("return " + TEAM_TAB + '.querySelector(".n").textContent'), "1")
                self.discussion(self.blake, card, b)
                b.until(LINES + ".length === 1")
                self.assertEqual(b.run("return " + LINES), [["Alice", FIRST + " @Blake", "new, names you"]])
                b.click('#line-disc-%s-1' % card)  # the line in the Inbox takes room above, so the message may stand below the window
                b.until("!" + TEAM_TAB + '.querySelector(".n")')

                # He answers, and Alice, whose card is open, sees the line as new. It counts as read once she moves.
                b.click(self.box(card))
                b.type("The calm one.")
                b.key("Enter")
                a.until(LINES + ".length === 2")
                self.assertEqual(a.run("return " + LINES)[0], ["Blake", "The calm one.", "new"])
                a.until('discCard("disc-%s").disc.new === 0' % card)
                self.assertEqual(a.run("return " + LINES)[0][2], "new")  # it says so until she leaves the card
                self.assertEqual(b.run('return [document.querySelector("%s").value, document.activeElement.id]' % self.box(card)), ["", "ask-disc-" + card])
                self.ask_board(self.alice, "delete", card=card, press=press())
                a.browser.send("Page.navigate", a.page, url="about:blank"), b.browser.send("Page.navigate", b.page, url="about:blank")

    def test_new_lines_show_on_the_tab_until_the_chat_was_seen(self):
        card = self.opened(self.alice)
        b = self.page(self.blake, "blake")
        b.until("discCards().length")
        self.assertFalse(b.run("return !!" + TEAM_TAB + '.querySelector(".newdot")'))  # a card of others
        self.discussion(self.blake, card, b)
        b.press("Actions")
        b.press("Follow")
        b.until('discCards()[0].disc.follows')
        # While the Summary shows, a line is not read, whatever the mouse does. On the Chat it is.
        b.click("#tab-updates-disc-" + card)
        self.says(self.alice, card, "A third one came.")
        b.until(TEAM_TAB + '.querySelector(".newdot")')
        self.assertEqual(b.run('return document.querySelector("#head-disc-%s").textContent' % card).count("1 new"), 1)
        b.click("#tab-updates-disc-" + card)
        b.run("await new Promise(done => setTimeout(done, 300))")
        self.assertEqual(self.rows(self.blake)[card]["new"], 1)
        b.click("#tab-talk-disc-" + card)
        b.until("!" + TEAM_TAB + '.querySelector(".newdot")')
        self.assertEqual(self.rows(self.blake)[card]["new"], 0)
        # Muted, a new line shows nothing.
        b.press("Actions")
        b.press("Mute")
        b.until('discCards()[0].disc.muted')
        b.click('[id="tab-*"]')
        self.says(self.alice, card, "And a fourth.")
        self.reaches(self.blake, card, 3)
        b.until('discCards()[0].disc.lines === 3')
        self.assertFalse(b.run("return !!" + TEAM_TAB + '.querySelector(".newdot")'))

    def test_a_line_that_comes_while_the_mouse_is_down_does_not_take_the_press(self):
        card = self.opened(self.alice)
        self.reaches(self.blake, card)
        b = self.page(self.blake, "blake")
        self.discussion(self.blake, card, b)
        b.until(LINES + ".length === 1")
        for lines in range(2, 6):
            held = []

            def comes():
                held.append(time.monotonic())
                self.says(self.alice, card, "One more.")
                b.until('discCards()[0].disc.lines === %d' % lines)
                b.run("await new Promise(done => setTimeout(done, 200))")
                held.append(time.monotonic())
            b.press("Actions", during=comes)
            b.until(LINES + ".length === %d" % lines)  # the line shows once the button is up
            if not b.run('return document.getElementById("actionsmenu-disc-%s").hidden' % card):
                return
            # The page waits a second for the button to come up (PRESS_HOLDS_MS). On a slow machine the line takes longer: once more.
            self.assertGreater(held[1] - held[0], 0.8, "the press was lost")
        self.fail("no line came within a second")

    def test_a_line_below_the_window_is_not_read(self):
        cards = [self.opened(self.alice, "Topic " + str(n)) for n in range(3)]
        for card in cards:
            self.reaches(self.blake, card)
        b = self.page(self.blake, "blake", height=520)
        b.click('[id^="tab-t:"]')
        b.until("discCards().length === 3")
        b.run("for (const s of discCards()) expanded[s.id] = true; render(); window.scrollTo(0, 0);")
        b.until('document.querySelectorAll(".talk").length === 3')
        b.browser.send("Input.dispatchMouseEvent", b.page, type="mouseMoved", x=300, y=300)
        b.run("await new Promise(done => setTimeout(done, 400))")
        last = b.run('return [...document.querySelectorAll(".stream.disc")].pop().dataset.stream.slice(5)')
        self.assertEqual(self.rows(self.blake)[last]["read"], 0)
        b.click("#line-disc-" + last + "-1")
        self.until(lambda: self.rows(self.blake)[last]["read"] == 1)

    def test_words_on_a_discussion_somebody_deletes_stay_in_its_place(self):
        b = self.page(self.blake, "blake")
        for view in ("stacked", "split"):
            with self.subTest(view):
                card, other = self.opened(self.alice), self.opened(self.alice, "Prices", "Net or gross?")
                self.reaches(self.blake, card), self.reaches(self.blake, other)
                b.run("setView('%s')" % view)
                self.discussion(self.blake, card, b)
                b.click(self.box(card))
                b.type("The calm one, because")
                self.ask_board(self.alice, "delete", card=card, press=press())
                b.until('document.querySelector("#gonenew-disc-%s")' % card)
                here = 'document.querySelector("#streams [data-stream=disc-%s]")' % card
                self.assertEqual(b.run("return [%s.querySelector('.notechanged').textContent, %s.querySelector('pre').textContent, wordsNotSent(), %s.querySelectorAll('.copy').length]" % (here, here, here)),
                                 ["Alice deleted this discussion. Your words are kept.", "The calm one, because", True, 1])
                b.run("await new Promise(done => setTimeout(done, 400))")
                b.go()  # a reload keeps them too
                b.until('document.querySelector("#gonenew-disc-%s")' % card)
                b.click("#gonenew-disc-" + card)
                self.assertEqual(b.run("return [discForm.hidden, discTitle.value, discText1.value, !!%s]" % here), [False, TITLE, "The calm one, because", False])
                b.press("Cancel")
                self.ask_board(self.alice, "delete", card=other, press=press())

    def test_a_changed_summary_and_a_closing_sentence_are_kept_too(self):
        card = self.opened(self.alice)
        self.ask_board(self.alice, "summary", card=card, version=1, text="Two drafts.", press=press())
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        a.click("#tab-updates-disc-" + card)
        a.press("Edit the summary")
        self.assertEqual(a.run('return discWords("disc-%s")' % card), [])  # nothing of the person's yet
        a.type(" Calm wins.")
        a.press("Actions")
        a.press("Close...")
        a.type("We take the calm one")
        self.ask_board(self.alice, "delete", card=card, press=press())
        a.until('document.querySelector("#goneoff-disc-%s")' % card)
        self.assertEqual(a.run('return document.querySelector("[data-stream=disc-%s] pre").textContent' % card), "We take the calm one\n\nTwo drafts. Calm wins.")
        a.press("Discard")
        a.until("!discCards().length && !document.querySelector('.stream.disc')")

    def test_a_line_that_names_one_is_read_when_it_was_on_the_screen(self):
        b = self.page(self.blake, "blake")
        for view in ("stacked", "split"):
            with self.subTest(view):
                card = self.opened(self.alice, "In the " + view + " view")
                for n in range(2):
                    self.says(self.alice, card, "@Blake, question " + str(n), names=["blake"])
                for n in range(8):
                    self.says(self.alice, card, "More of it, line " + str(n))
                self.reaches(self.blake, card, 11)
                b.run("setView('%s')" % view)
                self.discussion(self.blake, card, b)
                b.click("#line-disc-%s-11" % card)
                self.until(lambda: self.rows(self.blake)[card]["read"] == 11)
                b.until('!discCard("disc-%s").disc.new' % card)
                self.assertEqual(self.rows(self.blake)[card]["named"], [2, 3])
                self.assertEqual(b.run('return [document.querySelector("#named-disc-%s").textContent, %s.querySelector(".n").textContent]' % (card, TEAM_TAB)), ["2 name you", "2"])
                b.click("#named-disc-" + card)
                b.until('document.querySelector("#line-disc-%s-2.jumpmark")' % card)
                self.until(lambda: 2 not in self.rows(self.blake)[card]["named"])
                b.click("#line-disc-%s-3" % card)
                b.until("!" + TEAM_TAB + '.querySelector(".n")')

    def test_a_folded_group_says_that_one_names_the_person_and_the_number_opens_it(self):
        card, other = self.opened(self.alice, text="@Blake?", names=["blake"]), self.opened(self.alice, "Prices", "Net or gross?")
        self.ask_board(self.alice, "close", card=card, outcome="The calm one.", press=press())
        self.until(lambda: self.rows(self.blake).get(card, {}).get("state") == "closed" and other in self.rows(self.blake))
        for view in ("stacked", "split"):
            with self.subTest(view):
                b = self.page(self.blake, "blake")
                b.run("setView('%s')" % view)
                b.click('[id^="tab-t:"] .teamname')
                b.until('document.querySelector("#band-closed .pill.you")')
                self.assertEqual(b.run('return [document.querySelector("#band-closed .pill.you").textContent, document.querySelector("#band-closed").getAttribute("aria-expanded")]'), ["one names you", "false"])
                b.click('[id="tab-*"]')
                b.click('[id^="tab-t:"] .n')
                b.until('document.querySelector("#band-closed").getAttribute("aria-expanded") === "true"')
                self.assertEqual(b.run("return " + GROUP % "closed"), [card])
                b.browser.send("Page.navigate", b.page, url="about:blank")

    def test_new_discussion_shows_its_form_on_the_teams_page_too(self):
        self.reaches(self.alice, self.opened(self.alice))
        a = self.page(self.alice, "alice")
        a.until("discs.can")
        a.click('[id^="info-t:"]')
        a.until("teamOn")
        a.click("#newStream")
        a.click("#addDisc")
        self.assertEqual(a.run("const r = discTitle.getBoundingClientRect(); return [document.activeElement.id, r.height > 0 && r.top >= 0 && r.bottom <= innerHeight]"), ["discTitle", True])
        a.type("Prices")
        a.key("Enter")
        a.type("Net or gross?")
        a.key("Enter")
        a.until("!teamOn && [...document.querySelectorAll('#streams .talk .txt')].some(e => e.textContent === 'Net or gross?')")

    def test_collapse_all_and_expand_all_take_them_along(self):
        card = self.opened(self.alice)
        a = self.page(self.alice, "alice")
        a.click('[id^="tab-t:"]')
        a.until("discCards().length")
        for button, state in (("#expandAll", "true"), ("#collapseAll", "false")):
            a.click(button)
            self.assertEqual(a.run('return document.querySelector("#head-disc-%s").getAttribute("aria-expanded")' % card), state)

    def test_leaving_says_what_is_not_posted_and_it_can_be_copied_then(self):
        card = self.opened(self.alice)
        self.reaches(self.blake, card)
        self.blake.stop()
        (self.blake.board_dir / "team_marks.json").write_text(json.dumps({"cards": {}, "refused": [
            {"press": press(), "card": card, "title": TITLE, "text": "One line too many", "why": "a card holds at most 2000 lines", "at": "2026-12-01T10:00:00Z"}]}))
        self.blake.start()
        self.until(lambda: self.blake.team_state() == "connected")
        b = self.page(self.blake, "blake")
        self.discussion(self.blake, card, b)
        b.click(self.box(card))
        b.type("Half a thought")
        self.assertIn("2 texts of yours for discussions are not posted yet.", b.run("return leaveQuestion(team.link)"))
        b.run("window.confirm = () => true")
        b.click('[id^="info-t:"]')
        b.click("#teamTab-settings")
        b.press("Leave")
        b.until('document.querySelectorAll(".leftnote").length === 2')
        self.assertEqual(sorted(b.run('return [...document.querySelectorAll(".leftnote pre")].map(e => e.textContent)')), ["Half a thought", "One line too many"])
        b.click('([...document.querySelectorAll("[id^=leftline-] button")].find(e => e.textContent === "Discard"))')
        b.until('document.querySelectorAll(".leftnote").length === 1')

    def test_a_panel_in_a_low_window_lies_under_the_header_and_is_whole(self):
        """The menu's panel is the shared one: that of an ordinary card is measured too."""
        card = self.opened(self.alice)
        for view, width, height in (("stacked", 1280, 480), ("stacked", 900, 420), ("split", 1280, 480), ("stacked", 400, 480)):
            with self.subTest(view=view, width=width, height=height):
                a = self.page(self.alice, "alice", width=width, height=height)
                a.run("setView('%s')" % view)
                self.discussion(self.alice, card, a)
                self.whole_panel(a, "disc-" + card, "Close...")
                a.press("Cancel")
                a.click('[id="tab-*"]')
                a.run('chooseCard("w12"); expanded.w12 = true; openedStates.add("idle"); render();')
                self.whole_panel(a, "w12", "Move under...")
                a.browser.send("Page.navigate", a.page, url="about:blank")

    def whole_panel(self, person, id, entry):
        person.click("#actions-" + id)
        person.press(entry)
        look = person.run("""await new Promise(done => setTimeout(done, 100)); const p = document.getElementById("panel-%s"), r = p.getBoundingClientRect(), head = p.querySelector(".sub") || p.firstElementChild; p.scrollTop = 0; const h = head.getBoundingClientRect(), on = document.elementFromPoint(h.left + 5, h.top + h.height / 2);
const pane = cardPane(); return [r.top >= (pane ? pane.getBoundingClientRect().top : headerBottom()) - 1, r.bottom <= innerHeight + 1, p.contains(on)];""" % id)
        self.assertEqual(look, [True, True, True], (id, person.run("return innerHeight")))

    def test_one_who_joined_a_moment_ago_is_named_all_the_same(self):
        with mock.patch.dict(os.environ, {"RIVER_BOARD_TEAM_POLL_SECONDS": "3600", "RIVER_BOARD_TEAM_POLL_TEAM_SECONDS": "3600"}):
            self.restarted(self.alice)
        self.until(lambda: self.alice.team_state() == "connected")
        card = self.opened(self.alice)
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        a.until("team.members.length === 2")
        # At once after the last letter: the page asks before the line goes out.
        avery, token = self.hub.member("Avery")
        a.click(self.box(card))
        a.type("@Avery, which one?")
        a.key("Enter")
        self.reaches(self.alice, card, 2)
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["lines"][1]["names"], ["avery"])
        # In a new discussion too, and the list offers one who joined while the person typed.
        self.hub.member("Cara")
        a.click("#newDiscLink")
        a.type("Prices")
        a.key("Enter")
        a.type("Net or gross, @Ca")
        a.until('document.querySelector("#atlist") && document.querySelector("#atlist").textContent.startsWith("Cara")')
        a.key("Enter")
        a.click("#discPost")
        self.until(lambda: len(self.rows(self.alice)) == 2)
        prices = next(row for row in self.rows(self.alice).values() if row["title"] == "Prices")["id"]
        self.reaches(self.alice, prices, 1)
        self.assertEqual(self.ask_board(self.alice, "read", card=prices)["lines"][0]["names"], ["cara"])

    def test_a_name_that_fits_nobody_is_said_before_the_press_and_the_line_goes_out(self):
        card = self.opened(self.alice)
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        under = 'document.querySelector("#names-ask-disc-%s").textContent' % card
        a.click(self.box(card))
        a.type("@Bla")
        a.run("await new Promise(done => setTimeout(done, 900))")
        self.assertEqual(a.run("return " + under), "")  # it can still become Blake
        a.type("ke and @Avry, mail avery@example.com")
        a.until(under + ' === "Nobody on the team is called Avry."')
        a.key("Enter")
        self.reaches(self.alice, card, 2)
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["lines"][1]["names"], ["blake"])
        self.assertTrue(a.run('return document.getElementById("movedNote").hidden'))
        # Pressed before the page could say it, it says so after.
        a.type("@Avry and @Carra?")
        a.key("Enter")
        a.until('document.getElementById("movedText").textContent === "Posted. Nobody on the team is called Avry or Carra."')

    def test_two_edits_of_the_summary_stand_side_by_side(self):
        card = self.opened(self.alice)
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        a.click("#tab-updates-disc-" + card)
        a.press("Write the summary")
        a.type("Two drafts, calm and loud.")
        # From another window of hers.
        self.ask_board(self.alice, "summary", card=card, version=1, text="We look at two drafts.", press=press())
        a.until('document.querySelector("#sumpresent-disc-%s")' % card)
        look = a.run('return [document.querySelector("#sumpresent-disc-%s").textContent, document.querySelector("#sumtext-disc-%s").value, document.activeElement.id]' % (card, card))
        self.assertIn("We look at two drafts.", look[0])
        self.assertEqual(look[1:], ["Two drafts, calm and loud.", "sumtext-disc-" + card])
        a.type(" We look at both.")
        a.press("Replace it with mine")
        a.until('!document.querySelector("#sumtext-disc-%s")' % card)
        a.until('document.querySelector("#summary-disc-%s").textContent.includes("Two drafts, calm and loud. We look at both.")' % card)
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["card"]["summary"]["version"], 3)
        # A reload in the middle of an edit keeps the words.
        a.press("Edit the summary")
        a.type("Later: ")
        a.run("await new Promise(done => setTimeout(done, 400))")
        a.go()
        a.until('document.querySelector("#sumtext-disc-%s")' % card)
        self.assertIn("Later: ", a.run('return document.querySelector("#sumtext-disc-%s").value' % card))

    def test_close_open_again_and_delete_in_a_low_window(self):
        card = self.opened(self.alice)
        self.reaches(self.blake, card)
        self.says(self.blake, card, "The calm one.")
        self.reaches(self.alice, card, 2)
        for view, width, height in (("stacked", 1280, 520), ("split", 900, 520), ("stacked", 400, 560)):
            with self.subTest(view=view, width=width):
                a = self.page(self.alice, "alice", width=width, height=height)
                a.run("setView('%s')" % view)
                self.discussion(self.alice, card, a)
                a.press("Actions")
                a.press("Close...")
                a.type("We take the calm one")
                a.press("Close the discussion")
                a.until('discCards()[0].disc.state === "closed"')
                # It stays where it was while it is open, and is in the folded group once she left it.
                self.assertEqual(a.run("return " + GROUP % "talks"), [card])
                a.click("#tab-updates-disc-" + card)
                self.assertEqual(a.run('return document.querySelector("#outcome-disc-%s p").textContent' % card), "We take the calm one")
                a.press("Actions")
                a.press("Open again")
                a.until('discCards()[0].disc.state === "open"')
                a.browser.send("Page.navigate", a.page, url="about:blank")
        b = self.page(self.blake, "blake", width=1280, height=520)
        self.discussion(self.blake, card, b)
        b.press("Actions")
        self.assertEqual(b.run('return [...document.querySelectorAll("#actionsmenu-disc-%s button")].map(e => e.textContent)' % card), ["Mute", "Make a work card...", "Link a card of mine..."])  # no Close and no Delete: it is not his
        b.key("Escape")
        a = self.page(self.alice, "alice", width=900, height=480)
        self.discussion(self.alice, card, a)
        a.press("Actions")
        a.press("Delete...")
        self.assertIn("2 people wrote on it: you and Blake.", a.run('return document.querySelector("#panel-disc-%s").textContent' % card))
        a.press("Yes, delete it")
        for one in (a, b):
            one.until("discCards().length === 0")
        self.assertEqual(a.run('return document.querySelector("#group-talks .empty").textContent.slice(0, 19)'), "No open discussion.")

    def test_a_closed_one_is_folded_under_the_open_ones(self):
        first, second = self.opened(self.alice), self.opened(self.alice, "Prices", "Net or gross?")
        self.ask_board(self.alice, "close", card=first, outcome="The calm one.", press=press())
        b = self.page(self.blake, "blake")
        b.click('[id^="tab-t:"]')
        b.until("discCards().length === 2")
        self.assertEqual(b.run("return [...document.querySelectorAll('#streams > .stategroup')].map(g => [g.id, g.querySelector('.groupband').textContent])"), [["group-talks", "Disc1"], ["group-closed", "Closed discussions1"], ["group-backlog", "Back0"], ["group-teamknow", "Know0"]])
        b.click("#band-closed")
        self.assertEqual(b.run("return [%s, %s]" % (GROUP % "talks", GROUP % "closed")), [[second], [first]])
        self.discussion(self.blake, first, b)
        b.until(LINES + ".length" if b.run('return tabs["disc-%s"]' % first) == "talk" else 'document.querySelector("#outcome-disc-%s")' % first)
        b.click(self.box(first))  # everybody goes on writing on a closed one
        b.type("Good.")
        b.key("Enter")
        self.reaches(self.alice, first, 2)
        b.press("Actions")
        b.press("Open again")
        b.until('discCard("disc-%s").disc.state === "open"' % first)

    def test_while_the_teams_server_is_away_a_line_waits_and_the_rest_keeps_its_words(self):
        card = self.opened(self.alice)
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        a.until(LINES + ".length === 1")
        self.hub.stop()
        a.until("!discs.hubOk")
        a.click(self.box(card))
        a.type("Written on the train.")
        a.press("Post to the team")
        a.until(LINES + ".length === 2")
        self.assertIn("waits for the team's server", a.run('return document.querySelector("#talk-disc-%s .who").textContent' % card))
        a.click("#tab-updates-disc-" + card)
        a.press("Write the summary")
        a.type("Two drafts.")
        a.press("Save the summary")
        a.until('document.querySelector(".discform .notechanged")')
        self.assertEqual(a.run('return [document.querySelector(".discform .notechanged").textContent, document.querySelector("#sumtext-disc-%s").value]' % card), ["Not done: the team's server does not answer. Your text is kept.", "Two drafts."])
        self.hub.restart()
        a.until("discs.hubOk", 30)
        a.press("Save the summary")
        a.until('document.querySelector("#summary-disc-%s")' % card)
        self.reaches(self.blake, card, 2)
        a.click("#tab-talk-disc-" + card)
        a.until('!document.querySelector("#talk-disc-%s .who").textContent.includes("waits")' % card)

    def test_a_secret_is_held_and_goes_out_with_post_anyway(self):
        card = self.opened(self.alice)
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        a.click(self.box(card))
        a.type("Key " + SECRET)
        a.press("Post to the team")
        a.until('document.querySelector("#notebar-disc-%s .heldline")' % card)
        self.assertEqual(a.run('return document.querySelector("%s").value' % self.box(card)), "Key " + SECRET)
        a.press("Post anyway")
        self.reaches(self.alice, card, 2)
        a.until('document.querySelector("%s").value === "" && !document.querySelector(".heldline")' % self.box(card))

    def test_a_line_is_taken_back_after_a_question(self):
        card = self.opened(self.alice)
        a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
        self.discussion(self.alice, card, a), self.discussion(self.blake, card, b)
        b.until(LINES + ".length === 1")
        self.assertFalse(b.run('return !!document.querySelector(".takeback")'))
        a.click(".takeback")
        a.press("Cancel")
        a.click(".takeback")
        a.click('[id^="takebackyes-"]')
        b.until("(" + LINES + ')[0][1] === "Alice withdrew this message."')
        self.assertEqual(a.run("return " + LINES), [["You", "You withdrew this message.", ""]])

    def test_nothing_of_it_can_be_pinned_or_explained_and_ask_is_the_one_way_to_an_agent(self):
        card = self.opened(self.alice)
        self.ask_board(self.alice, "summary", card=card, version=1, text="Two drafts.\n\nCalm and loud.", press=press())
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        for tab, inside in (("talk", ".said .txt"), ("updates", '[id^="summary-"]')):
            a.click("#tab-" + tab + "-disc-" + card)
            a.until("document.querySelector('.disc " + inside + "')")
            found = a.run("""pinsOn = true; render(); document.activeElement.blur(); const sel = getSelection(), range = document.createRange(); range.selectNodeContents(document.querySelector('.disc %s')); sel.removeAllRanges(); sel.addRange(range);
await new Promise(done => setTimeout(done, 200)); const box = document.querySelector(".stream.disc");
return [sel.toString().length > 5, pinSel.hidden, askSel.hidden, box.querySelectorAll(".pinrow, .pinbtn, .askbtn, .keepicon").length];""" % inside)
            self.assertEqual(found, [True, True, True, 0], tab)
            # One button names the agent, and the line that says what goes along. Without these two nothing here speaks of one.
            ways = a.run("""const box = document.querySelector(".stream.disc"), named = [...box.querySelectorAll("button, a, [role=menuitem]")].filter(e => /Claude/.test(e.textContent + e.title)).map(e => e.id), rest = box.cloneNode(true);
rest.querySelectorAll("[id^=askagent-], .alongline").forEach(e => e.remove()); return [named, /Claude|Needs you|Remind/.test(rest.textContent)];""")
            self.assertEqual(ways, [["askagent-disc-" + card], False], tab)
        # Looking, marking and choosing handed nobody anything.
        self.assertEqual([one for one in self.docs(self.alice, "items").values() if one.get("passed")], [])

    def test_words_begun_in_a_team_one_leaves_are_kept_for_the_person(self):
        card = self.opened(self.alice)
        self.reaches(self.blake, card)
        b = self.page(self.blake, "blake")
        self.discussion(self.blake, card, b)
        b.click(self.box(card))
        b.type("Half a thought")
        self.team(self.blake, "leave")
        b.run("await loadTeam()")
        found = b.run('return [discCards().length, !!document.getElementById("group-talks"), Object.values(sendingTo).map(f => [f.left, f.text]), Object.keys(drafts).filter(key => key.includes("disc-"))]')
        self.assertEqual(found, [0, False, [["the discussion \u201c" + TITLE + "\u201d", "Half a thought"]], []])

    def test_a_line_that_was_refused_goes_back_into_the_box(self):
        card = self.opened(self.alice)
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        self.alice.stop()
        (self.alice.board_dir / "team_marks.json").write_text(json.dumps({"cards": {}, "refused": [
            {"press": press(), "card": card, "title": TITLE, "text": "One line too many", "why": "a card holds at most 2000 lines", "at": "2026-12-01T10:00:00Z"},
            {"press": press(), "card": "another-card", "title": "Prices", "text": "Gross.", "why": "no such team card", "at": "2026-12-01T10:00:00Z"}]}))
        self.alice.start()
        a.go()
        a.until('document.querySelectorAll(".said.refused").length === 2')
        self.assertIn("You, not posted, in Prices", a.run('return document.querySelector("#group-talks > .groupcards > .refused").textContent'))
        a.press("Edit")
        a.until('document.querySelector("%s").value === "One line too many"' % self.box(card))
        a.press("Discard")
        a.until('!document.querySelector(".said.refused")')

    def test_the_links_of_it_are_its_artifacts(self):
        card = self.opened(self.alice, text="The calm one: https://claude.ai/public/artifacts/0a1b2c3d-1111-2222-3333-444455556666")
        self.ask_board(self.alice, "summary", card=card, version=1, text="Prices as on https://example.com/prices", press=press())
        a = self.page(self.alice, "alice")
        self.discussion(self.alice, card, a)
        a.until('document.querySelector("#tab-artifacts-disc-%s")' % card)
        a.click("#tab-artifacts-disc-" + card)
        self.assertEqual(a.run('return [...document.querySelectorAll(".things a")].map(e => [e.href, e.rel])'), [["https://claude.ai/public/artifacts/0a1b2c3d-1111-2222-3333-444455556666", "noopener noreferrer"], ["https://example.com/prices", "noopener noreferrer"]])
        a.press("in the chat")
        a.until('document.querySelector(".jumpmark") && tabs["disc-%s"] === "talk"' % card)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class OlderHubTest(unittest.TestCase):
    """The page of a board whose team server keeps no discussions."""

    probe, team = test_team3_page.PageChromeTest.probe, test_team3_page.PageChromeTest.team

    def test_there_is_no_group_and_no_entry(self):
        result = self.probe({"docs": {"streams": [card("w1", 1, "idle")]}, "team": self.team()}, """
window.board.shared = async (act) => ({ can: false, cards: [], refused: [], hubOk: true }); await readDiscs();
goToTab(teamTab().key); byId("newStream").click(); await wait(50);
finish({ group: !!byId("group-talks"), entry: byId("addDisc").hidden, form: byId("discForm").hidden });
""")
        self.assertEqual((result["group"], result["entry"], result["form"]), (False, True, True))


if __name__ == "__main__":
    unittest.main()
