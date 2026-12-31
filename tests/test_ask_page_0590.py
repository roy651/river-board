"""Tests of 0.59.0 on the page: asking one's own agent on a discussion and posting its answer, suggestions to the summary, and work cards. Real boards and a real
hub, each page in headless Chrome with a real mouse and real keys, in the board view and the split view.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_ask_page_0590.py
"""

import json
import os
import unittest

from disc_people import PeopleCase
from test_ask_claude_0590 import QUESTION, AskCase
from test_board import CHROME
from test_discussions_link_0580 import WORD, press
from test_discussions_page_0580 import TEAM_TAB
from test_notes_clear_0550 import SECRET

SAID = '[...document.querySelectorAll("#streams .talk > .said")].map(e => [e.classList.contains("mine"), e.querySelector(".who b").textContent, (e.querySelector(".txt") || {}).textContent || ""])'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class PageCase(AskCase, PeopleCase):
    def setUp(self):
        super().setUp()
        for member in (self.alice, self.blake):
            self.team(member, "share", answer="all")

    def open(self, card, person, view="stacked"):
        person.run("setView('%s')" % view)
        person.click('[id^="tab-t:"]')
        person.until('discCard("disc-%s")' % card)
        person.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
        person.until('document.querySelector("#tab-talk-disc-%s")' % card)

    def tab(self, person, card, name):
        person.click("#tab-%s-disc-%s" % (name, card))
        person.until('document.querySelector("#tab-%s-disc-%s").getAttribute("aria-selected") === "true"' % (name, card))

    def close(self, *people):
        for person in people:
            person.browser.send("Page.navigate", person.page, url="about:blank")

    def last_question(self):
        return max((item for item in self.docs(self.alice, "items").items() if item[1].get("passed")), key=lambda item: item[1]["repliedAt"])


class AskPageTest(PageCase):
    def test_ask_then_post_the_answer(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                card = self.talk("In the " + view + " view")
                a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
                self.open(card, a, view), self.open(card, b, view)
                a.until('document.querySelector("#along-disc-%s")' % card)
                self.assertEqual(a.run('return document.querySelector("#along-disc-%s span").textContent' % card), "Claude gets your question, the title and the newest message of the chat.")
                self.assertEqual(a.run('return [...document.querySelectorAll("#notebar-disc-%s .noterow > button")].map(b => [b.textContent, b.className])' % card), [["", "iconbtn attachbtn"], ["@", "atbutton"], ["Post to the team", "primary"], ["Ask Claude", ""]])
                a.click("#ask-disc-" + card)
                a.type(QUESTION)
                a.press("Ask Claude")
                a.until(SAID + ".length === 2")
                self.assertEqual(a.run("return " + SAID)[0], [True, "You", QUESTION])
                self.assertIn("Only you see this", a.run('return document.querySelector("#streams .said.mine").textContent'))
                self.assertIn("With the title and 1 message of the chat.", a.run('return document.querySelector("#streams .said.mine").textContent'))
                self.assertEqual(a.run('return document.querySelector("#ask-disc-%s").value' % card), "")

                # The answer comes while she looks at another tab: a dot says so.
                asked = self.last_question()[0]
                a.click('[id="tab-*"]')
                self.answers(asked, "**The calm one.** It has fewer colours.")
                a.until(TEAM_TAB + '.querySelector(".newdot")')
                self.assertEqual(a.run("return " + TEAM_TAB + '.querySelector(".newdot").title'), "An answer of your agent in 1 discussion")
                self.assertFalse(a.run('return state.streams.concat(state.items, state.talk).some(one => JSON.stringify(one).includes("discask-"))'))
                a.click('[id^="tab-t:"]')
                a.until('document.querySelector("#head-disc-%s .pill.running")' % card)
                if view == "stacked" and not a.run('return !!document.querySelector("#tab-talk-disc-%s")' % card):
                    a.click("#head-disc-" + card)
                self.tab(a, card, "talk")
                a.until(SAID + ".length === 3")
                self.assertEqual(a.run("return " + SAID)[0], [True, "Claude", "The calm one. It has fewer colours."])
                a.until("!" + TEAM_TAB + '.querySelector(".newdot")')

                # Nothing of it is anywhere with Blake, until she presses.
                self.assertEqual(len(b.run("return " + SAID)), 1)
                self.assertNotIn("calm", self.on_hub(card))
                a.click('([...document.querySelectorAll(".said.mine button")].find(b => b.textContent === "Post to the team"))')
                b.until(SAID + ".length === 2")
                self.assertEqual(b.run("return " + SAID)[0], [False, "Alice", "The calm one. It has fewer colours."])
                a.until("!document.querySelector('.said.mine')")
                self.close(a, b)

    def test_change_the_answer_first_and_a_secret_in_it_is_held(self):
        card = self.talk()
        self.answers(self.asks(card)["asked"], "The calm one.")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Change it first")
        self.assertIn("saytext-", a.run("return document.activeElement.id"))
        a.type(" Use " + SECRET)
        a.click('([...document.querySelectorAll(".said.mine button")].find(b => b.textContent === "Post to the team"))')
        a.until('document.querySelector(".said.mine .heldline")')
        self.assertNotIn(SECRET, self.on_hub(card))
        a.run('const t = document.querySelector("[id^=saytext-]"); t.value = "The calm one, I think."; t.dispatchEvent(new Event("input"))')
        a.click('([...document.querySelectorAll(".said.mine button")].find(b => b.textContent === "Post to the team"))')
        self.until(lambda: len(self.texts(self.blake, card)) == 2)
        self.assertEqual(self.texts(self.blake, card)[1], ("Alice", "The calm one, I think."))

    def test_ask_again_and_put_away(self):
        card = self.talk()
        self.answers(self.asks(card)["asked"], "The calm one.")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Ask again")
        self.assertEqual(a.run('return [document.activeElement.id, document.activeElement.value]'), ["ask-disc-" + card, QUESTION])
        a.type(" In one word.")
        a.press("Ask Claude")
        a.until(SAID + ".length === 4")
        self.assertEqual(self.last_question()[1]["reply"], QUESTION + " In one word.")
        for left in (2, 1):  # the pending question is taken back, then the answered one goes with its answer
            a.press("Cancel" if left == 2 else "Discard")
            a.until(SAID + ".length === %d" % (3 if left == 2 else 1))
        self.assertEqual({item["status"] for item in self.docs(self.alice, "items").values()}, {"closed"})

    def test_the_person_can_take_the_chat_out_and_choose_the_session(self):
        self.write(self.alice, "streams", "docs", no=20, title="Docs", state="idle", owner="docs")
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.until('document.querySelector("#asksession-disc-%s")' % card)
        self.assertEqual(a.run('return [...document.querySelector("#asksession-disc-%s").options].map(o => o.value)' % card), ["home", "docs"])
        a.click("#alongchat-disc-" + card)
        a.until('document.querySelector("#along-disc-%s span").textContent === "Claude gets your question and the title.".replace(" and the title", ", the title")' % card)
        a.run('const p = document.querySelector("#asksession-disc-%s"); p.value = "docs"; p.dispatchEvent(new Event("change"))' % card)
        a.click("#ask-disc-" + card)
        a.type(QUESTION)
        a.press("Ask Claude")
        self.until(lambda: self.ask_cards())
        item = self.last_question()[1]
        self.assertEqual((self.ask_cards()[item["stream"]]["owner"], [one["what"] for one in item["passed"]]), ("docs", ["title"]))
        a.until('document.querySelector("#asksession-disc-%s") && document.querySelector("#asksession-disc-%s").value === "docs"' % (card, card))
        self.assertEqual(a.run('return document.querySelector("#asksession-disc-%s").options[0].value' % card), "docs")  # the last one used first

    LOSES = """window.calls = []; const real = window.board.shared; window.board.shared = async (act, body) => { calls.push([act, body.text || ""]); const answer = await real(act, body); if (act === "ask" && !window.works) throw Object.assign(new Error("no answer"), { noAnswer: true }); return answer; };"""

    def test_a_question_whose_answer_was_lost_does_not_come_back_into_the_teams_box(self):
        """The board took it, and its answer was lost. Enter in the box after that posts nothing."""
        for reload in (False, True):
            with self.subTest(reload=reload):
                card = self.talk("Reload: " + str(reload))
                a = self.page(self.alice, "alice")
                self.open(card, a)
                a.run(self.LOSES if not reload else "const real = window.board.shared; window.board.shared = (act, body) => act === 'ask' ? new Promise(() => {}) : real(act, body);")
                a.click("#ask-disc-" + card)
                a.type("Is Blake wrong here?")
                a.press("Ask Claude")
                if reload:
                    a.go()  # it comes back to the open card
                a.until('document.querySelector("[id^=notsent-]")')
                self.assertEqual(a.run('return [document.querySelector("#ask-disc-%s").value, document.querySelector("[id^=notsent-] .who").textContent]' % card), ["", "You, not sent to Claude"])
                a.click("#ask-disc-" + card)
                a.key("Enter")
                a.run("await new Promise(done => setTimeout(done, 300))")
                # "Change" puts it into the box, and there it is still a question: Enter asks.
                a.press("Change")
                a.type(" Tell me.")
                a.key("Enter")
                a.run("window.works = true")
                self.until(lambda: any(item.get("reply") == "Is Blake wrong here? Tell me." for item in self.docs(self.alice, "items").values()))
                self.assertEqual(len(self.texts(self.blake, card)), 1)
                self.assertNotIn("wrong here", self.on_hub(card))
                self.close(a)

    def test_ask_again_and_enter_asks_and_an_emptied_box_is_the_teams_again(self):
        card = self.talk()
        self.answers(self.asks(card)["asked"], "The calm one.")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Ask again")
        self.assertEqual(a.run('return [...document.querySelectorAll("#notebar-disc-%s .noterow > button")].map(b => [b.textContent, b.className])' % card), [["Post to the team", ""], ["Ask Claude", "primary"]])
        a.key("Enter")
        self.until(lambda: sum(item.get("reply") == QUESTION for item in self.docs(self.alice, "items").values()) == 2)
        self.assertEqual(len(self.texts(self.alice, card)), 1)
        a.click('([...document.querySelectorAll(".said.mine button")].filter(b => b.textContent === "Ask again").pop())')
        a.run('const t = document.querySelector("#ask-disc-%s"); t.value = ""; t.dispatchEvent(new Event("input"))' % card)
        a.click("#ask-disc-" + card)
        a.type("For all of you.")
        a.key("Enter")
        self.reaches(self.blake, card, 2)
        self.assertEqual(self.texts(self.blake, card)[1], ("Alice", "For all of you."))

    def test_the_line_says_what_is_cut_or_left_out(self):
        card = self.talk(lines=["x" * 3000] * 4)
        a = self.page(self.alice, "alice")
        self.open(card, a)
        words = 'document.querySelector("#along-disc-%s span").textContent' % card
        a.until(words + '.endsWith("the 2 newest messages of the chat. 2 messages before them are left out: together they are too long.")')
        self.ask_board(self.blake, "summary", card=card, version=1, text="y" * 5000, press=press())
        a.until(words + '.includes("The summary is cut.")')
        self.assertTrue(next(one for one in self.item(self.asks(card)["asked"])["passed"] if one["what"] == "summary")["text"].endswith(" (cut)"))

    def test_a_question_is_no_post_while_the_discussion_is_not_read_yet(self):
        card = self.talk()
        self.answers(self.asks(card)["asked"], "The calm one.")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Ask again")
        a.run("const real = window.board.shared; window.board.shared = (act, body) => act === 'read' ? Promise.reject(new Error('not now')) : real(act, body); delete discWhole['%s']; render();" % card)
        a.until('!document.querySelector("#askagent-disc-%s")' % card)
        a.click("#ask-disc-" + card)
        a.key("Enter")
        a.run("await new Promise(done => setTimeout(done, 400))")
        self.assertEqual(a.run('return [document.querySelector("#ask-disc-%s").value, document.querySelector("#post-disc-%s").className]' % (card, card)), [QUESTION, ""])
        self.assertEqual(len(self.texts(self.blake, card)), 1)

    def test_a_changed_answer_that_stood_in_the_question_alone_stays_too(self):
        card = self.talk()
        asked = self.asks(card)["asked"]
        self.alice.cli("update", "items", asked, "--data", json.dumps({"answer": "The calm one.", "status": "closed", "seenAt": self.item(asked)["repliedAt"]}))
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Change it first")
        a.type(" I think.")
        self.says(self.alice, card, "The calm one.", asked=asked)
        a.until("state.asked.items.some(item => item.away)")
        self.assertEqual(a.run('render(); return document.querySelector("[id^=saytext-]").value'), "The calm one. I think.")

    def test_a_right_click_does_not_stop_the_drawing(self):
        a = self.page(self.alice, "alice")
        a.until("document.querySelector('#newStream')")
        x, y = a.run("const r = document.querySelector('#newStream').getBoundingClientRect(); return [r.left + 5, r.top + 5]")
        for more in ({"button": "right", "buttons": 2}, {"button": "left", "buttons": 1, "modifiers": 2}):
            a.browser.send("Input.dispatchMouseEvent", a.page, type="mousePressed", x=x, y=y, clickCount=1, **more)  # its release never comes
            self.assertFalse(a.run("return !!state.pressing"), more)
            a.browser.send("Input.dispatchMouseEvent", a.page, type="mouseReleased", x=x, y=y, clickCount=1, **dict(more, buttons=0))
        a.run("state.pressing = true; document.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true }))")
        self.assertFalse(a.run("return state.pressing"))

    def test_the_session_stays_with_the_words(self):
        self.write(self.alice, "streams", "docs", no=20, title="Docs", state="idle", owner="docs")
        card, other = self.talk(), self.talk("Prices")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.click("#ask-disc-" + card)
        a.type("Half a quest")
        self.asks(other, session="docs")  # in another window, meanwhile
        a.until("askSessions()[0] === 'docs'")
        a.type("ion")
        self.assertEqual(a.run('render(); return document.querySelector("#asksession-disc-%s").value' % card), "home")

    def test_a_changed_answer_stays_until_it_is_posted_or_dropped(self):
        card = self.talk()
        asked = self.asks(card)["asked"]
        self.answers(asked, "The calm one.")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Change it first")
        a.type(" I think.")
        a.press("Discard")
        self.assertIn("You changed this answer and have not posted it: \u201cThe calm one. I think.\u201d", a.run('return document.querySelector(".said.mine").textContent'))
        a.press("Keep them")
        self.assertEqual(a.run('return document.querySelector("[id^=saytext-]").value'), "The calm one. I think.")
        self.says(self.alice, card, "The calm one.", asked=asked)  # posted in another window
        a.until("state.asked.items.some(item => item.away)")
        self.assertEqual(a.run('render(); return document.querySelector("[id^=saytext-]").value'), "The calm one. I think.")
        a.press("Discard")
        a.press("Discard them too")
        a.until("!document.querySelector('.said.mine') && !Object.keys(drafts).some(key => key.startsWith('say:'))")

    def test_the_focus_goes_to_the_box_after_a_press_on_an_answer(self):
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        for button in ("Discard", "Post to the team"):
            self.answers(self.asks(card)["asked"], "The calm one.")
            a.until("[...document.querySelectorAll('.said.mine button')].some(b => b.textContent === 'Discard')")
            a.click('([...document.querySelectorAll(".said.mine button")].find(b => b.textContent === "%s"))' % button)
            a.until("!document.querySelector('.said.mine') && document.activeElement.id === 'ask-disc-%s'" % card)

    def test_a_write_of_an_agent_while_the_button_is_down_does_not_take_the_press(self):
        card = self.talk()
        self.answers(self.asks(card)["asked"], "The calm one.")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.until("document.querySelector('.said.mine')")
        a.click('([...document.querySelectorAll(".said.mine button")].find(b => b.textContent === "Post to the team"))',
                during=lambda: (self.write(self.alice, "streams", "w12", op="update", news="Something"), a.until("state.streams.find(s => s.id === 'w12').news === 'Something'"), a.run("await new Promise(done => setTimeout(done, 300))")))
        self.reaches(self.blake, card, 2)
        # Nor does a redraw that waits for nothing, such as the poll of the team, which comes every minute.
        self.answers(self.asks(card)["asked"], "The loud one.")
        a.until("document.querySelector('.said.mine')")
        a.click('([...document.querySelectorAll(".said.mine button")].find(b => b.textContent === "Post to the team"))', during=lambda: a.run("render(); await loadTeam();"))
        self.reaches(self.blake, card, 3)
        # A button whose end the page never hears of holds the drawing for a second and no longer, and a press on a text for no moment.
        x, y = a.run("const r = document.querySelector('#tab-updates-disc-%s').getBoundingClientRect(); return [r.left + 5, r.top + 5]" % card)
        a.browser.send("Input.dispatchMouseEvent", a.page, type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        self.assertEqual(a.run("const at = performance.now(); render(); while (state.pressing && performance.now() - at < 3000) await new Promise(done => setTimeout(done, 20)); return [state.drawLater, performance.now() - at < 1300]"), [False, True])
        a.browser.send("Input.dispatchMouseEvent", a.page, type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)
        x, y = a.run("const r = document.querySelector('#ask-disc-%s').getBoundingClientRect(); return [r.left + 20, r.top + 15]" % card)
        a.browser.send("Input.dispatchMouseEvent", a.page, type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        self.assertFalse(a.run("return !!state.pressing"))
        a.browser.send("Input.dispatchMouseEvent", a.page, type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)
        a.click("#tab-talk-disc-" + card)
        # Nothing is held for longer than the press: what waited is drawn at once when the button is up.
        a.run("window.drawn = []; const real = checkPanel; checkPanel = () => { drawn.push(performance.now()); real(); }; for (const name of ['pointerdown', 'pointerup']) addEventListener(name, () => { window[name + 'At'] = performance.now(); }, true);")
        a.click("#tab-updates-disc-" + card, during=lambda: (self.write(self.alice, "streams", "w12", op="update", news="More"), a.until("state.streams.find(s => s.id === 'w12').news === 'More'"), a.run("await new Promise(done => setTimeout(done, 300))")))
        a.until("drawn.some(at => at > pointerupAt)")
        self.assertEqual(a.run("return drawn.filter(at => at > pointerdownAt && at < pointerupAt).length"), 0)
        self.assertLess(a.run("return Math.min(...drawn.filter(at => at > pointerupAt)) - pointerupAt"), 250)

    def test_a_question_that_did_not_go_out_never_turns_into_a_post(self):
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.run("""window.calls = []; const real = window.board.shared; window.board.shared = (act, body) => { calls.push([act, body.text || ""]); if (act !== "ask" || window.works) return real(act, body);
return new Promise((done, fail) => { window.breakOff = () => fail(Object.assign(new Error("no answer"), { noAnswer: true })); }); };""")
        a.click("#ask-disc-" + card)
        a.type(QUESTION)
        a.press("Ask Claude")
        a.until("window.breakOff")
        a.click("#ask-disc-" + card)
        a.type("Words for the team")  # she writes on, and then the question comes back: it stands above the box
        a.run("breakOff(); window.works = true")
        a.until('document.querySelector("[id^=notsent-]")')
        self.assertIn("You, not sent to Claude", a.run('return document.querySelector("[id^=notsent-]").textContent'))
        a.press("Send again")
        a.until("document.querySelector('.said.mine')")
        self.assertEqual([call for call in a.run("return calls") if call[0] in ("ask", "line")], [["ask", QUESTION]] * 2)
        self.assertEqual(a.run('return document.querySelector("#ask-disc-%s").value' % card), "Words for the team")
        self.assertEqual((len(self.texts(self.alice, card)), len(self.ask_cards())), (1, 1))

    def test_a_question_of_the_agents_is_answered_there(self):
        card = self.talk()
        stream = self.item(self.asks(card)["asked"])["stream"]
        self.alice.cli("set", "items", "asks-back", "--data", json.dumps({"stream": stream, "kind": "question", "askedBy": "claude", "title": "Which two do you mean?", "options": ["The drafts", "The prices"], "status": "open", "order": 1, "at": "2099-01-01T00:00:00Z"}))
        a = self.page(self.alice, "alice")
        a.until(TEAM_TAB + '.querySelector(".n")')
        self.open(card, a)
        a.press("The drafts")
        a.press("Send to Claude")
        self.until(lambda: self.item("asks-back")["status"] == "answered")
        self.assertEqual(self.item("asks-back")["choice"], "The drafts")
        a.until("!" + TEAM_TAB + '.querySelector(".n")')
        self.assertEqual(a.run("return " + SAID)[0][1:], ["You", "The drafts"])
        self.assertEqual(len(self.texts(self.blake, card)), 1)

    def test_an_agent_that_is_not_there_is_said(self):
        card = self.talk()
        self.asks(card)
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.until('document.querySelector(".said.mine").textContent.includes("Claude is not listening now, and reads it at its next turn.")')

    def test_the_answer_on_a_deleted_discussion_stays_to_be_copied(self):
        card = self.talk()
        self.answers(self.asks(card)["asked"], "The calm one.")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        self.ask_board(self.blake, "delete", card=card, press=press())
        a.until('document.querySelector("[id^=refused-]")')
        words = a.run('return document.querySelector("[id^=refused-]").textContent')
        self.assertIn("Claude's answer to you, not posted, in Which look for the web shop?", words)
        self.assertIn("Blake deleted the discussion.", words)
        a.press("Discard")
        a.until('!document.querySelector("[id^=refused-]")')


class SuggestPageTest(PageCase):
    def test_suggest_take_over_and_put_together(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                card = self.opened(self.alice, "In the " + view + " view")
                self.ask_board(self.alice, "summary", card=card, version=1, text="Two drafts.\n\nThe loud one is cheap.", press=press())
                self.until(lambda: self.rows(self.blake).get(card, {}).get("summary"))
                a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
                self.open(card, a, view), self.open(card, b, view)
                self.tab(a, card, "updates"), self.tab(b, card, "updates")
                b.press("Suggest a change")
                b.run('const t = document.querySelector("[id^=sumtext-]"); t.value = "Two drafts.\\n\\nThe calm one is cheap."; t.dispatchEvent(new Event("input"))')
                b.press("Suggest it")
                b.until('document.querySelector("#mysuggestion-disc-%s")' % card)
                a.until('document.querySelector(".suggestion")')
                self.assertEqual(a.run('return [...document.querySelectorAll(".suggestion .changed")].map(e => e.textContent)'), ["The loud one is cheap.", "The calm one is cheap."])
                self.assertEqual(a.run("return " + TEAM_TAB + '.querySelector(".newdot").title'), "A suggestion for you in 1 discussion")
                a.press("Use this version")
                b.until('document.querySelector("#mysuggestion-disc-%s").textContent === "Alice used your suggestion."' % card)
                a.until('!document.querySelector(".suggestion")')

                # Another one, and the summary moves on meanwhile: she puts the two together.
                b.press("Suggest a change")
                b.type(" It is ready.")
                b.press("Suggest it")
                a.until('document.querySelector(".suggestion")')
                a.press("Edit the summary")
                a.type(" Until Friday.")
                a.press("Save the summary")
                a.until('!document.querySelector("[id^=sumtext-]") && document.querySelector("[id^=together-]")')
                a.press("Merge")
                self.assertIn("Until Friday.", a.run('return document.querySelector("[id^=sumpresent-]").textContent'))
                a.type(" Until Friday.")
                a.press("Save the merged version")
                b.until('document.querySelector("#mysuggestion-disc-%s") && document.querySelector("#mysuggestion-disc-%s").textContent === "Alice used your suggestion, and changed it since."' % (card, card))
                self.assertIn("It is ready. Until Friday.", b.run('return document.querySelector("#summary-disc-%s").textContent' % card))

                # And one she does not want.
                b.press("Suggest a change")
                b.type(" Or not.")
                b.press("Suggest it")
                a.press("No, thanks")
                b.until('document.querySelector("#mysuggestion-disc-%s").textContent.includes("Alice said")' % card)
                b.press("Discard")
                b.until('!document.querySelector("[id^=takesugback-]")')
                self.until(lambda: self.ask_board(self.alice, "read", card=card)["card"]["suggestions"] == [])  # her board hears of it after his
                self.close(a, b)


class WorkCardPageTest(PageCase):
    def test_a_card_out_of_a_discussion(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                card = self.talk("In the " + view + " view")
                a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
                self.open(card, a, view), self.open(card, b, view)
                a.press("Actions")
                a.press("Make a work card...")
                self.assertEqual(a.run("return [document.activeElement.id, document.activeElement.value]"), ["worktitle-disc-" + card, "In the " + view + " view"])
                a.click("#worktext-disc-" + card)
                a.type("Draw the calm one.")
                a.press("Send to Claude")
                a.until('document.querySelector("#workcards-disc-%s")' % card)
                work = a.run('return state.streams.find(c => c.teamCard && c.teamCard.id === "%s").id' % card)
                # Its agent gets what she typed and what the form said goes along, in `passed` with its writer, and nothing of it as hers.
                item = self.docs(self.alice, "items")[work]
                self.assertEqual((item["reply"], [(one["what"], one["by"]) for one in item["passed"]]), ("Draw the calm one.", [("title", "Blake"), ("first", "Blake")]))
                self.assertNotIn(WORD, json.dumps([one for one in self.docs(self.alice, "talk").values() if one["stream"] == work]))
                self.tab(b, card, "updates")
                b.until('document.querySelector("#workcards-disc-%s")' % card)
                row = lambda: b.run('return document.querySelector("#workcards-disc-%s li").textContent' % card)
                self.assertRegex(row(), r"^idleW\d+ In the " + view + " viewAlice'sRemove$")  # he opened the discussion, so he may
                self.alice.cli("update", "streams", work, "--data", '{"state": "running"}')
                b.until('document.querySelector("#workcards-disc-%s .pill.running")' % card)
                # Hers opens on her board, and says what it is for. His view of it is the one on the team's page.
                a.click('#workcards-disc-%s [id^="opencard-"]' % card)
                a.until('document.querySelector("#fordisc-%s")' % work)
                a.click("#fordisc-" + work)
                a.until('document.querySelector("#tab-talk-disc-%s")' % card)
                self.until(lambda: work in json.dumps(self.blake.call("GET", "/api/team/cards")[1]))
                b.click('#workcards-disc-%s [id^="opencard-"]' % card)
                b.until("teamOn && teamView.panel.id === '%s'" % work)
                self.close(a, b)

    def test_link_a_private_card_and_take_it_off(self):
        self.write(self.alice, "streams", "own", no=40, title="Salaries", state="idle", private=True)
        card = self.talk()
        a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
        self.open(card, a), self.open(card, b)
        self.tab(b, card, "updates")
        a.press("Actions")
        a.press("Link a card of mine...")
        self.assertEqual(a.run('return [document.querySelector("#linkcard-disc-%s").value, document.querySelector("#panel-disc-%s .hint").textContent]' % (card, card)), ["own", "The team sees that you have a card here and how it stands, not its title."])
        a.press("Link it")
        b.until('document.querySelector("#workcards-disc-%s")' % card)
        self.assertEqual(b.run('return document.querySelector("#workcards-disc-%s li").textContent' % card).replace("Remove", ""), "idlea card of Alice's")
        a.until('document.querySelector("#workcards-disc-%s")' % card)
        self.assertIn("W40 Salaries", a.run('return document.querySelector("#workcards-disc-%s li").textContent' % card))
        a.press("Remove")
        b.until('!document.querySelector("#workcards-disc-%s")' % card)
        self.until(lambda: self.alice.card("own").get("teamCard") is None)

    def test_the_forms_are_whole_in_a_low_and_in_a_narrow_window(self):
        card = self.talk()
        for view, width, height in (("stacked", 1280, 480), ("split", 1280, 480), ("stacked", 400, 480)):
            for entry in ("Make a work card...", "Link a card of mine..."):
                with self.subTest(view=view, width=width, entry=entry):
                    a = self.page(self.alice, "alice", width=width, height=height)
                    self.open(card, a, view)
                    a.click("#actions-disc-" + card)
                    a.press(entry)
                    self.assertEqual(a.run("""await new Promise(done => setTimeout(done, 100)); const p = document.getElementById("panel-disc-%s"), r = p.getBoundingClientRect(), pane = cardPane();
return [r.top >= (pane ? pane.getBoundingClientRect().top : headerBottom()) - 1, r.bottom <= innerHeight + 1, r.left >= 0 && r.right <= innerWidth, p.scrollWidth <= p.clientWidth, [...p.querySelectorAll("input.line, select.line")].every(e => e.getBoundingClientRect().width >= e.parentNode.getBoundingClientRect().width - 1)];""" % card), [True] * 5)
                    a.press("Cancel")  # the last button can be reached
                    a.until("!panel")
                    self.close(a)

    def test_words_changed_after_a_lost_answer_make_no_second_card_and_are_not_lost(self):
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Actions")
        a.press("Make a work card...")
        a.click("#worktext-disc-" + card)
        a.type("Go on.")
        a.run("const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === 'work' && !window.once) { window.once = true; throw Object.assign(new Error('no answer'), { noAnswer: true }); } return answer; };")
        a.press("Send to Claude")
        a.until("window.once && document.querySelector('.panel .notechanged')")
        a.click("#worktext-disc-" + card)
        a.type(" But only the shoes.")
        a.press("Send to Claude")
        a.until("document.querySelector('.panel .notechanged').textContent.startsWith('The work card was made at your first press')")
        self.assertEqual(a.run('return document.querySelector("#worktext-disc-%s").value' % card), "Go on. But only the shoes.")
        self.until(lambda: [one for one in self.docs(self.alice, "streams").values() if one.get("teamCard")])
        self.assertEqual(sum(one.get("title") == "Which look for the web shop?" for one in self.docs(self.alice, "streams").values()), 1)

    def test_an_untouched_private_tick_follows_the_teams_default_here_too(self):
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Actions")
        a.press("Make a work card...")
        a.key("Escape")
        _, admin = self.hub.member("Avery", "admin")
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "private"}, admin)[0], 200)
        a.until('team.link.visibility === "private"')
        a.press("Actions")
        a.press("Make a work card...")
        a.click("#worktext-disc-" + card)
        a.type("Go on.")
        a.press("Send to Claude")
        self.until(lambda: self.ask_board(self.blake, "read", card=card)["card"]["links"])
        self.assertEqual([link["title"] for link in self.ask_board(self.blake, "read", card=card)["card"]["links"]], [None])

    def test_the_private_tick_goes_onto_the_new_card(self):
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Actions")
        a.press("Make a work card...")
        a.run('const t = document.querySelector("[id^=worktitle-]"); t.value = "Salary of the cook"; t.dispatchEvent(new Event("input"))')
        a.click("#workprivate-disc-" + card)
        a.click("#worktext-disc-" + card)
        a.type("Look it up.")
        a.press("Send to Claude")
        a.until('document.querySelector("#workcards-disc-%s")' % card)
        made = next(one for one in self.docs(self.alice, "streams").values() if one.get("teamCard"))
        self.assertEqual((made["title"], made["private"]), ("Salary of the cook", True))
        self.assertNotIn("Salary", "".join(path.read_text() for path in self.hub.data.rglob("*.json*")))

    def test_the_chosen_card_does_not_change_under_the_hand(self):
        self.write(self.alice, "streams", "w40", no=40, title="Shop colours", state="idle")
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Actions")
        a.press("Link a card of mine...")
        self.write(self.alice, "streams", "w41", no=41, title="Dismissal of the cook", state="idle")
        a.until("state.streams.some(s => s.id === 'w41')")
        self.assertEqual(a.run('render(); return document.querySelector("#linkcard-disc-%s").value' % card), "w40")
        # Gone, it is replaced by none.
        self.alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": "w40"}], "page": True})
        a.until("!state.streams.some(s => s.id === 'w40')")
        self.assertEqual(a.run('render(); return [document.querySelector("#linkcard-disc-%s").value, document.querySelector("#linkgo-disc-%s").disabled]' % (card, card)), ["", True])

    def test_a_card_that_could_not_be_linked_is_made_and_it_says_so(self):
        card = self.talk()
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.run('const real = window.board.shared; window.board.shared = async (act, body) => Object.assign(await real(act, body), act === "work" ? { why: "a card has at most 50 work cards" } : {});')
        a.press("Actions")
        a.press("Make a work card...")
        a.click("#worktext-disc-" + card)
        a.type("Draw it.")
        a.press("Send to Claude")
        a.until('document.body.textContent.includes("The card is made, but it is not linked here")')
        self.assertEqual(sum(one.get("title") == "Which look for the web shop?" for one in self.docs(self.alice, "streams").values()), 1)


if __name__ == "__main__":
    unittest.main()
