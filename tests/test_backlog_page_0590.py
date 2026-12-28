"""Tests of the team backlog on the page: the group with its line for a draft, marking one as ready, "Move to my board" with words, with the card's text or with neither, two people at
once, "Move to the team backlog", and one out of a discussion. Real boards and a real hub, each page in headless Chrome with a real mouse and real keys, in the board view and the split view.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_backlog_page_0590.py
"""

import json
import os
import time
import unittest

from disc_people import PeopleCase
from test_backlog_0590 import ABOUT, TITLE, BacklogCase
from test_board import CHROME
from test_discussions_link_0580 import WORD, press
from test_notes_clear_0550 import SECRET
from test_discussions_page_0580 import GROUP


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class BacklogPageTest(BacklogCase, PeopleCase):
    def open(self, card, person, view="stacked"):
        person.run("setView('%s')" % view)
        person.click('[id^="tab-t:"]')
        person.until('discCard("disc-%s")' % card)
        person.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
        person.until('document.querySelector("#backlogbox-disc-%s") || document.querySelector("#tab-talk-disc-%s")' % (card, card))
        if not person.run('return !!document.querySelector("#backlogbox-disc-%s") || discCard("disc-%s").disc.kind !== "backlog"' % (card, card)):
            person.click("#tab-updates-disc-" + card)

    def close(self, *people):
        for person in people:
            person.browser.send("Page.navigate", person.page, url="about:blank")

    def work(self, member, card):
        return next((doc_id for doc_id, one in self.docs(member, "streams").items() if (one.get("fromTeam") or {}).get("id") == card), None)

    def lose_one_answer(self, person, act):
        person.run("window.once = false; const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === '%s' && !window.once) { window.once = true; throw Object.assign(new Error('no answer'), { noAnswer: true }); } return answer; };" % act)

    def panel(self, person, card):
        return person.run('return document.querySelector("#panel-disc-%s").textContent' % card)

    def note(self, person):
        return person.run('return document.getElementById("movedNote").hidden ? "" : document.getElementById("movedText").textContent')

    def test_a_draft_is_marked_as_ready_and_moved_and_is_in_the_backlog_of_nobody(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
                for one in (a, b):
                    one.run("setView('%s')" % view)
                a.click("#newStream")
                a.click("#addBacklog")
                a.type("Photos, " + view)
                a.key("Enter")
                a.type("Twelve pictures.")
                a.click("#discPost")
                a.until('document.querySelector("[id^=backlogbox-]")')
                card = a.run("return chosenId.slice(5)")
                self.open(card, b, view)
                self.assertEqual(b.run('return [document.querySelector("#tomyboard-disc-%s").disabled, document.querySelector("#backlogbox-disc-%s").textContent.includes("Mark it as ready first")]' % (card, card)), [True, True])
                b.press("Actions")
                self.assertEqual(b.run('const e = [...document.querySelectorAll("#actionsmenu-disc-%s button")].find(b => b.textContent.startsWith("Move to my board")); return [e.disabled, e.textContent]' % card), [True, "Move to my board...Mark it as ready first"])
                b.key("Escape")
                b.press("Mark as ready")
                b.until("document.activeElement.id === 'tomyboard-disc-%s'" % card)
                b.press("Back to draft")
                b.until("document.activeElement.id === 'markready-disc-%s'" % card)
                b.press("Mark as ready")
                b.click("#tomyboard-disc-%s:enabled" % card)
                self.assertEqual(b.run('return [document.querySelector("#workgive-disc-%s").checked, document.querySelector("#workgo-disc-%s").textContent]' % (card, card)), [False, "Move to my board"])
                b.type("Go on with it.")
                b.press("Move and send to Claude")
                self.until(lambda: self.work(self.blake, card))
                work = self.work(self.blake, card)
                b.until('chosenId === "%s" && document.querySelector("#head-%s")' % (work, work))
                a.until('!discCard("disc-%s")' % card)
                self.assertEqual(b.run('return !!discCard("disc-%s")' % card), False)
                self.assertIn("Blake has moved it to their board.", self.note(a))
                self.assertEqual("It is on your board, and goes to Claude.", self.note(b))
                self.close(a, b)

    def test_the_group_has_two_headings_and_nothing_that_somebody_took(self):
        a = self.page(self.alice, "alice")
        a.click('[id^="tab-t:"]')
        a.until('document.querySelector("#group-backlog .empty")')
        draft, ready, moved = self.put(title="Draft", state="idea"), self.put(title="Ready"), self.put(title="Moved")
        self.take(self.blake, moved)
        self.leaves(moved)
        a.until('!discCard("disc-%s") && document.querySelectorAll("#group-backlog .groupcards > .wait").length === 2' % moved)
        self.assertEqual(a.run("return " + GROUP % "backlog"), [ready, draft])
        self.assertEqual(a.run('return [...document.querySelectorAll("#group-backlog .groupcards > .wait")].map(e => e.textContent)'), ["Ready 1", "Drafts 1"])
        self.assertEqual(a.run('return [discPills(discCard("disc-%s"))[0].textContent, discPills(discCard("disc-%s"))[0].textContent, document.querySelector("#group-backlog .sub").textContent]' % (ready, draft)), ["ready", "draft", "Team backlog"])
        self.assertLess(a.run('return document.querySelector("#group-talks").getBoundingClientRect().top'), a.run('return document.querySelector("#group-backlog").getBoundingClientRect().top'))

    def test_enter_in_the_line_adds_a_draft_for_the_team(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                a = self.page(self.alice, "alice")
                a.run("setView('%s')" % view)
                a.click('[id^="tab-t:"]')
                a.click("#draftLine")
                a.type("Shoes, " + view)
                a.key("Enter")
                a.until('document.querySelector("#group-backlog").textContent.includes("Shoes, %s") && document.getElementById("draftLine").value === ""' % view)
                self.assertEqual(a.run("return document.activeElement.id"), "draftLine")
                card, = [card for card, row in self.rows(self.alice).items() if row["title"] == "Shoes, " + view]
                self.stands(self.blake, card, "idea")
                # It is empty at the press, so the next title is a card of its own, however slow the server is.
                a.run("window.go = []; window.slow = window.board.shared; window.board.shared = async (act, body) => { if (act === 'put') await new Promise(done => go.push(done)); return slow(act, body); };")
                a.type("Hats, " + view)
                a.key("Enter")
                self.assertEqual(a.run("return document.getElementById('draftLine').value"), "")
                a.type("Gloves, " + view)
                a.key("Enter")
                a.until("go.length === 2")
                self.assertIn("Hats, " + view, a.run('return document.getElementById("draftForm").textContent'))
                a.run("go.forEach(done => done()); window.board.shared = slow;")
                titles = lambda: [row["title"] for row in self.rows(self.alice).values()]
                self.until(lambda: {"Hats, " + view, "Gloves, " + view} <= set(titles()))
                # No answer: the words are back with the reason, and a second Enter makes no second card.
                self.lose_one_answer(a, "put")
                a.type("Bags, " + view)
                a.key("Enter")
                a.until('window.once && document.querySelector("#draftForm .notechanged")')
                self.assertEqual(a.run("return document.getElementById('draftLine').value"), "Bags, " + view)
                a.click("#draftLine")
                a.key("Enter")
                a.until('document.getElementById("draftLine").value === "" && !document.querySelector("#draftForm .notechanged")')
                # The same, but she sees that it is there, and writes the next title over it: that is another card, and the first keeps its name.
                self.lose_one_answer(a, "put")
                a.type("Coats, " + view)
                a.key("Enter")
                a.until('window.once && document.querySelector("#draftForm .notechanged")')
                a.run('const line = document.getElementById("draftLine"); line.focus(); line.select();')
                a.type("Prices, " + view)
                a.key("Enter")
                self.until(lambda: "Prices, " + view in titles())
                self.assertEqual([titles().count(name + ", " + view) for name in ("Hats", "Gloves", "Bags", "Coats", "Prices")], [1] * 5)
                a.until('document.getElementById("draftLine").value === ""')
                a.type(SECRET)
                a.key("Enter")
                a.until('document.querySelector("#draftForm .heldline")')
                self.assertEqual(a.run("return document.getElementById('draftLine').value"), SECRET)
                self.assertFalse([title for title in titles() if SECRET in title])
                a.run('delete drafts[TEAM_DRAFT]')
                self.close(a)

    def test_the_line_of_ones_own_backlog_shows_the_new_card_at_once(self):
        a = self.page(self.alice, "alice")
        a.click("#iceSum")
        self.assertEqual(a.run('return [iceSum.textContent, iceIdea.placeholder]'), ["Your backlog", "Add a card to your backlog"])
        for tab in a.run('return allTabs().filter(t => !t.team).map(t => t.key).concat("")'):
            a.run('chooseTab(%s); render()' % (json.dumps(tab) if tab else "null"))
            a.click("#iceIdea")
            a.type("Later, " + tab)
            a.key("Enter")
            a.until('document.querySelector("#ice").textContent.includes(%s) && iceIdea.value === ""' % json.dumps("Later, " + tab))

    def test_what_the_agent_gets_stands_there_whole_before_the_press(self):
        for view, tick in (("stacked", True), ("split", False)):
            with self.subTest(view=view, tick=tick):
                card = self.put(title="In the " + view + " view", text="First.\n\n" + "Long. " * 400 + WORD)
                a = self.page(self.alice, "alice")
                self.open(card, a, view)
                a.press("Move to my board...")
                self.assertEqual(a.run('return [document.activeElement.id, document.querySelector("#workgive-disc-%s").checked, document.querySelector("#workquote-disc-%s").textContent.includes("%s"), document.querySelector("#workgo-disc-%s").textContent]' % (card, card, WORD, card)), ["worktext-disc-" + card, False, True, "Move to my board"])
                self.assertIn("Written by Blake", a.run('return document.querySelector("#workquote-disc-%s").textContent' % card))
                self.assertIn("It waits there. Claude is not told of it, but sees its title. The chat comes along for you alone.", self.panel(a, card))
                if tick:
                    a.click("#workgive-disc-" + card)
                    self.assertEqual(a.run('return document.querySelector("#workgo-disc-%s").textContent' % card), "Move and send to Claude")
                    a.click("#worktext-disc-" + card)
                a.type("Begin with the first.")
                self.assertEqual(a.run('return document.querySelector("#workgo-disc-%s").textContent' % card), "Move and send to Claude")
                if not tick:
                    self.assertIn("Claude gets your words and the title above, and nothing else of the card.", self.panel(a, card))
                a.press("Move and send to Claude")
                self.until(lambda: self.work(self.alice, card))
                self.assertEqual(WORD in json.dumps(self.docs(self.alice, "items")[self.work(self.alice, card)]), tick)
                self.close(a)

    def test_with_neither_it_lies_idle_and_the_person_lets_the_agent_read_it_later(self):
        card = self.put()
        self.says(self.blake, card, "Ask the printer.")
        self.reaches(self.alice, card)
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Move to my board...")
        a.press("Move to my board")
        self.until(lambda: self.work(self.alice, card))
        work = self.work(self.alice, card)
        a.until('document.querySelector("#fromteam-%s")' % work)
        self.assertEqual(self.note(a), "It is on your board.")
        self.assertEqual((self.docs(self.alice, "items"), self.alice.card(work)["state"]), ({}, "idle"))
        face = 'document.querySelector("#head-%s").parentNode' % work
        self.assertTrue(a.run("return " + face + ".textContent.includes(%s)" % json.dumps(ABOUT)))
        self.assertRegex(a.run('return document.querySelector("#fromteam-%s").textContent' % work), r"Written by Blake in the team backlog, .*Claude has not seen it\.")
        self.assertEqual(a.run("const f = [...%s.querySelectorAll('details.fold')].find(f => f.textContent.includes('From the team backlog')); return [f.open, f.querySelector('summary').textContent, f.textContent.includes('Ask the printer.')]" % face), [False, "From the team backlog: 1 line of its chat", True])
        self.assertNotIn(WORD, self.alice.cli("get", "streams", work).stdout)
        # An agent that writes its own Summary folds the text, and she can still give it.
        self.assertEqual(self.alice.cli("update", "streams", work, "--data", json.dumps({"blocks": [{"t": "p", "v": "Six are done."}]})).returncode, 0)
        a.until("[...%s.querySelectorAll('details.fold > summary')].some(f => f.textContent === 'From the team backlog, by Blake')" % face)
        self.assertTrue(a.run("return %s.textContent.includes('Six are done.') && %s.textContent.includes(%s)" % (face, face, json.dumps(ABOUT))))
        a.run("openFolds.add('fromteamtext-%s'); render()" % work)
        a.press("Let Claude read it")
        a.until('!document.querySelector("#fromteamgive-%s")' % work)
        self.assertIn(WORD, self.alice.cli("get", "streams", work).stdout)

    def test_the_second_one_reads_who_moved_it_and_keeps_the_words(self):
        card = self.put()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Move to my board...")
        a.type("I begin today.")
        a.run("const real = window.board.shared; window.board.shared = async (act, body) => { if (act === 'take') await new Promise(done => { window.goOn = done; }); return real(act, body); };")
        a.press("Move and send to Claude")
        a.until("window.goOn")
        self.take(self.blake, card)
        a.run("goOn()")
        a.until('document.querySelector("#goneoff-disc-%s")' % card)
        self.assertEqual(a.run('return [...document.querySelector("#goneoff-disc-%s").parentNode.children].map(b => b.textContent)' % card), ["Copy my words", "Discard"])  # no second card of the same title
        self.assertEqual(self.note(a), "Blake has moved it to their board. Your words are kept.")
        self.assertRegex(a.run('return document.querySelector(".stream.disc .notechanged").textContent'), "^Blake has moved it to their board. Your words are kept.$")
        self.assertIn("I begin today.", a.run('return document.querySelector(".stream.disc").textContent'))
        self.assertIsNone(self.work(self.alice, card))
        a.click("#goneoff-disc-" + card)
        a.until('!discCard("disc-%s")' % card)

    def test_words_for_a_card_that_is_on_the_board_already_are_kept(self):
        for how in ("lost answer", "two windows"):
            with self.subTest(how):
                card = self.put(title=how)
                a = self.page(self.alice, "alice")
                self.open(card, a)
                a.press("Move to my board...")
                a.type("Go on.")
                if how == "lost answer":
                    self.lose_one_answer(a, "take")
                    a.press("Move and send to Claude")
                    a.until("window.once")
                else:
                    self.take(self.alice, card, text="In another window.")
                a.until('document.querySelector("#goneoff-disc-%s")' % card)
                self.assertRegex(a.run('return document.querySelector(".stream.disc .notechanged").textContent'), "^You have moved it to your board. Your words are kept.$")
                self.assertEqual(len([one for one in self.docs(self.alice, "streams").values() if (one.get("fromTeam") or {}).get("id") == card]), 1)
                a.press("Open my card")
                a.until('chosenId === "%s"' % self.work(self.alice, card))
                self.close(a)

    def test_a_text_that_changes_while_the_form_is_open_waits_for_another_look(self):
        card = self.put(text="First.\n\n" + "Long. " * 400)
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Move to my board...")
        a.click("#workgive-disc-" + card)
        a.click("#worktext-disc-" + card)
        a.type("Go on.")
        # Where she reads in the text stays over a redraw.
        a.run('document.querySelector("#workquote-disc-%s").scrollTop = 120; await new Promise(done => setTimeout(done, 100)); render(); await new Promise(done => setTimeout(done, 50));' % card)
        self.assertEqual(a.run('return document.querySelector("#workquote-disc-%s").scrollTop' % card), 120)
        self.act(self.blake, "summary", card, version=1, text="First.\n\nAnd delete the old shop first.")
        a.until('document.querySelector("#panel-disc-%s .notechanged")' % card)
        self.assertEqual(a.run('return [document.querySelector("#workgo-disc-%s").disabled, document.querySelector("#workgive-disc-%s").checked, document.querySelector("#panel-disc-%s .notechanged").textContent.slice(0, 48)]' % (card, card, card)),
                         [True, False, "Blake changed the text since you opened this. Lo"])
        a.click("#workgive-disc-" + card)
        a.press("Move and send to Claude")
        self.until(lambda: self.work(self.alice, card))
        self.assertIn("delete the old shop", json.dumps(self.docs(self.alice, "items")[self.work(self.alice, card)]["passed"]))

    def test_the_private_tick_follows_the_teams_default_until_it_is_touched(self):
        first, second = self.put(), self.put(title="Prices")
        a = self.page(self.alice, "alice")
        self.open(first, a)
        a.press("Move to my board...")
        a.click("#workprivate-disc-" + first)
        a.press("Move to my board")
        self.until(lambda: self.work(self.alice, first))
        self.assertIs(self.alice.card(self.work(self.alice, first))["private"], True)
        self.open(second, a)
        a.press("Move to my board...")
        a.key("Escape")
        _, admin = self.hub.member("Avery", "admin")
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "private"}, admin)[0], 200)
        a.until('team.link.visibility === "private"')
        a.press("Move to my board...")
        self.assertTrue(a.run('return document.querySelector("#workprivate-disc-%s").checked' % second))
        a.press("Move to my board")
        self.until(lambda: self.work(self.alice, second))
        self.assertNotIn("private", self.alice.card(self.work(self.alice, second)))  # it follows the default from now on, as any card

    def test_a_press_that_meets_the_answer_to_the_one_before_is_not_lost(self):
        """The answer to "Mark as ready" comes while the button is down on "Suggest a change"."""
        card = self.put(state="idea")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.run("const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === 'ready') await new Promise(done => { window.goOn = done; }); return answer; };")
        a.press("Mark as ready")
        a.until("window.goOn")
        a.press("Suggest a change", during=lambda: a.run("goOn(); await new Promise(done => setTimeout(done, 400))"))
        a.until('document.querySelector("#sumtext-disc-%s")' % card)

    def test_ones_own_card_goes_to_the_team_backlog(self):
        self.write(self.alice, "streams", "photos", no=30, title="Photos", state="idle", summary="Twelve pictures.", blocks=[{"t": "h", "v": "Which"}, {"t": "list", "v": ["shoes", "hats"]}])
        self.write(self.alice, "streams", "later", no=31, title="Later", state="idle", archived=True, onIce="2026-12-01T10:00:00Z", private=True)
        for view, work in (("stacked", "photos"), ("split", "later")):
            with self.subTest(work):
                a = self.page(self.alice, "alice")
                a.run("setView('%s'); openCard(state.streams.find(c => c.id === '%s')); render()" % (view, work))
                a.click("#actions-" + work)
                a.press("Move to the team backlog...")
                form = lambda: a.run('return document.querySelector("#panel-%s").textContent' % work)
                self.assertEqual(a.run('return [toteamtitle, toteamtext].map(e => e.value)'.replace("toteamtitle", 'document.querySelector("#toteamtitle-%s")' % work).replace("toteamtext", 'document.querySelector("#toteamtext-%s")' % work)),
                                 ["Photos", "Twelve pictures.\n\n## Which\n\n- shoes\n- hats"] if work == "photos" else ["Later", ""])
                self.assertEqual("This card is private." in form(), work == "later")
                self.assertIn("Everybody on the team sees this title and this text.", form())
                a.click("#toteamtext-" + work)
                a.run('const t = document.querySelector("#toteamtext-%s"); t.setSelectionRange(t.value.length, t.value.length)' % work)
                a.type(" Until May.")
                self.lose_one_answer(a, "toteam")
                a.press("Move to the team backlog")
                a.until("window.once")
                a.until('!panel && !drafts["toteam:%s"]' % work)
                self.until(lambda: "is in the team backlog. The card is in your archive." in self.note(a))
                found = [card for card, row in self.rows(self.blake).items() if row["title"] == ("Photos" if work == "photos" else "Later")]
                self.assertEqual(len(found), 1)
                self.assertIn("Until May.", self.ask_board(self.blake, "read", card=found[0])["card"]["summary"]["blocks"][0]["v"])
                self.assertEqual((self.alice.card(work)["archived"], self.alice.card(work).get("onIce")), (True, None))
                self.close(a)

    def test_a_card_that_becomes_private_under_the_form_does_not_go_without_the_warning(self):
        self.write(self.alice, "streams", "photos", no=30, title="Photos", state="idle", summary="Twelve pictures.")
        a = self.page(self.alice, "alice")
        a.run("openCard(state.streams.find(c => c.id === 'photos'))")
        a.click("#actions-photos")
        a.press("Move to the team backlog...")
        # The page does not draw while the button is down, so she presses a form without the warning.
        a.click("#toteamgo-photos", during=lambda: (self.sets(self.alice, "photos", private=True), a.run("await new Promise(done => setTimeout(done, 400))")))
        a.until('(document.querySelector("#panel-photos") || {}).textContent.includes("is private now. Look at it again")')
        self.assertEqual((self.alice.card("photos").get("archived"), [row for row in self.rows(self.alice).values() if row["title"] == "Photos"]), (None, []))
        self.assertIn("This card is private.", a.run('return document.querySelector("#toteamprivate-photos").textContent'))
        a.press("Move to the team backlog")
        self.until(lambda: self.alice.card("photos").get("archived"))

    def test_a_late_line_stands_as_new_on_the_card(self):
        card = self.put()
        work = self.take(self.alice, card, text="", give=False)["work"]
        a = self.page(self.alice, "alice")
        time.sleep(1.1)  # the stamps have seconds
        token = json.loads((self.blake.board_dir / "team.json").read_text())["token"]
        self.hub.call("POST", "/api/shared/line", {"card": card, "text": "Only until May.", "names": [], "clientId": press()}, token)
        a.until("facts(state.streams.find(c => c.id === '%s')).unread" % work)
        a.run("openCard(state.streams.find(c => c.id === '%s'))" % work)
        a.until('document.querySelector(".newbox") && document.querySelector(".newbox").textContent.includes("Only until May.")')
        a.press("Mark read")
        a.until('!document.querySelector(".newbox")')
        self.assertTrue(a.run("return document.querySelector('#head-%s').parentNode.textContent.includes('From the team backlog: 1 line of its chat')" % work))

    def test_a_card_that_came_back_by_itself_says_so_until_the_line_is_closed(self):
        card = self.put()
        self.alice.stop()
        marks = self.alice.board_dir / "team_marks.json"
        marks.write_text(json.dumps(dict(json.loads(marks.read_text()) if marks.exists() else {}, back={card: TITLE})))
        self.alice.start()
        a = self.page(self.alice, "alice")
        a.click('[id^="tab-t:"]')
        a.until('document.querySelector("#back-%s")' % card)
        self.assertIn("is in the team backlog again. You had it, and there was no card of it on your board.", a.run('return document.querySelector("#back-%s").textContent' % card))
        a.click("#back-%s button" % card)
        a.until('!document.querySelector("#back-%s")' % card)

    def test_what_cannot_go_to_the_team_backlog_says_why(self):
        self.write(self.alice, "streams", "runs", no=30, title="Runs", state="running")
        self.write(self.alice, "streams", "asks", no=31, title="Asks", state="idle")
        self.write(self.alice, "items", "ask-1", stream="asks", kind="decision", title="Which?", askedBy="claude", status="open")
        self.write(self.alice, "streams", "over", no=32, title="Over", state="idle")
        self.write(self.alice, "streams", "under", no=32, sub=1, parent="over", title="Under", state="idle")
        self.write(self.alice, "streams", "free", no=33, title="Free", state="idle")
        self.write(self.alice, "streams", "stuck", no=34, title="Stuck", state="blocked", blocked="Waiting on W33", blockedBy={"card": "free"})
        a = self.page(self.alice, "alice")
        a.until("state.streams.length >= 6 && discs.can")
        self.assertEqual(a.run('return ["runs", "asks", "over", "under", "free", "stuck"].map(id => whyNotToTeam(state.streams.find(c => c.id === id)))'),
                         ["It is running", "It has an open question", "It has cards under it", "", "W34 waits for it", "It is blocked"])
        a.run("openCard(state.streams.find(c => c.id === 'runs')); render()")
        a.click("#actions-runs")
        self.assertEqual(a.run('const e = [...document.querySelectorAll("#actionsmenu-runs button")].find(b => b.textContent.startsWith("Move to the team backlog")); return [e.disabled, e.textContent]'), [True, "Move to the team backlog...It is running"])

    def test_a_discussion_puts_a_card_into_the_backlog(self):
        talk = self.opened(self.alice)
        self.reaches(self.blake, talk)
        a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
        self.open(talk, a), self.open(talk, b)
        a.press("Actions")
        a.press("Make a work card...")
        a.run('const p = document.querySelector("#workplace-disc-%s"); p.value = "backlog"; p.dispatchEvent(new Event("change"))' % talk)
        a.click("#worktext-disc-" + talk)
        a.type("Twelve")
        self.lose_one_answer(a, "put")
        a.press("Put it in the team backlog")
        a.until("window.once")
        a.until('document.querySelector("#worktext-disc-%s").value === "Twelve"' % talk)
        a.click("#worktext-disc-" + talk)
        a.type(" pictures.")
        a.press("Put it in the team backlog")
        a.until('document.querySelector("#workcards-disc-%s")' % talk)
        row = lambda person: person.run('return (document.querySelector("#workcards-disc-%s li") || {}).textContent || ""' % talk)
        b.click("#tab-updates-disc-" + talk)
        self.until(lambda: row(b) == "draftWhich look for the web shop?in the team backlog")
        card, = [card for card, one in self.rows(self.blake).items() if one["kind"] == "backlog"]
        self.assertEqual(self.ask_board(self.blake, "read", card=card)["card"]["summary"]["blocks"][0]["v"], "Twelve pictures.")
        self.act(self.blake, "ready", card, state="ready")
        self.take(self.blake, card)
        self.until(lambda: row(a) == "movedWhich look for the web shop?from the team backlog to Blake's board")
        self.until(lambda: row(b) == "movedWhich look for the web shop?from the team backlog to your board")

    def test_a_board_that_shows_no_backlog_is_named_as_such(self):
        card = self.put(self.alice)
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.click("#ask-disc-" + card)
        a.type("@Blake ")
        a.run('team.members.find(m => m.name === "Blake").backlog = false; document.querySelector("#ask-disc-%s").dispatchEvent(new Event("input"))' % card)
        self.assertEqual(a.run('return document.querySelector("#names-ask-disc-%s").textContent' % card), "Blake does not hear of it: that board is older and shows no backlog.")

    def test_the_forms_are_whole_in_a_low_and_in_a_narrow_window(self):
        card = self.put(text="Long. " * 300)
        self.write(self.alice, "streams", "photos", no=30, title="Photos", state="idle", summary="Long. " * 300, private=True)
        whole = """await new Promise(done => setTimeout(done, 100)); const p = document.getElementById("panel-%s"), r = p.getBoundingClientRect(), pane = cardPane();
return [r.top >= (pane ? pane.getBoundingClientRect().top : headerBottom()) - 1, r.bottom <= innerHeight + 1, r.left >= 0 && r.right <= innerWidth, p.scrollWidth <= p.clientWidth, (() => { const b = p.querySelector("[id^=%s]").getBoundingClientRect(); return b.top >= r.top && b.bottom <= r.bottom; })()];"""
        for view, width, height in (("stacked", 1280, 480), ("split", 1280, 480), ("stacked", 400, 480), ("stacked", 1280, 420), ("stacked", 400, 860)):
            with self.subTest(view=view, width=width, height=height):
                a = self.page(self.alice, "alice", width=width, height=height)
                self.open(card, a, view)
                a.press("Move to my board...")
                self.assertEqual(a.run(whole % ("disc-" + card, "workgo-")), [True] * 5)
                self.assertTrue(a.run('const p = document.getElementById("panel-disc-%s"); p.scrollTop = 0; const e = p.querySelector("[id^=workprivate-]"), t = e.getBoundingClientRect(); return document.elementFromPoint(t.left + 5, t.top + 5) === e;' % card))
                a.press("Cancel")
                a.until("!panel")
                a.run("openCard(state.streams.find(c => c.id === 'photos'))")
                a.click("#actions-photos")
                a.run("document.getElementById('action-photos-Move to the team backlog...').click()")  # which may lie below the edge of so low a menu
                self.assertEqual(a.run(whole % ("photos", "toteamgo-")), [True] * 5)
                self.close(a)


if __name__ == "__main__":
    unittest.main()
