"""Tests of texts and presses that went nowhere without a word, 0.59.2: an idea written on the team's tab, words typed while a text is on its way, Enter in the empty
text of a new backlog card, a title alone when the board leaves the team, and the clip and Open without a script of the page. Real boards, each page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_lost_words_0592.py
"""

import os
import time
import unittest

import test_buttons_0590
import test_open_file_0590
from test_ask_page_0590 import PageCase
from disc_people import PeopleCase
from test_backlog_0590 import BacklogCase
from test_board import CHROME

FORM = "return [discForm.hidden, discTitle.value, discText1.value];"
# The board's answer to `act` waits until goOn().
SLOW = 'const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === "%s") await new Promise(done => { window.goOn = done; }); return answer; };'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class LostWordsTest(BacklogCase, PeopleCase):
    def team_tab(self, view="split"):
        page = self.page(self.alice, "alice")
        page.run("setView('%s')" % view)
        page.click('[id^="tab-t:"]')
        page.until('document.getElementById("newBacklogLink")')
        return page

    def backlog(self, member=None):
        return sorted(row["title"] for row in self.rows(member or self.alice).values() if row["kind"] == "backlog")

    def test_an_idea_is_written_only_where_it_then_stands(self):
        a = self.page(self.alice, "alice")
        a.run('await window.board.changeAreas({ action: "add", name: "Shop", session: listening.home }); document.getElementById("iceFold").open = true;')
        a.until("boardTabs().length === 2")
        drawer = 'return document.getElementById("iceSec").getClientRects().length;'
        for view in ("split", "stacked"):
            a.run("setView('%s');" % view)
            for n, tab in enumerate(("null", "HOME_TAB", "boardTabs()[1].key")):
                with self.subTest(view=view, tab=tab):
                    idea = "Shoes %s %s" % (view, n)
                    a.run("chooseTab(%s); render();" % tab)
                    a.click("#iceIdea")
                    a.type(idea)
                    # The team's tab has no such drawer. What was begun waits for the person's own tabs.
                    a.click('[id^="tab-t:"]')
                    a.until("isTeamKey(shownTab)")
                    self.assertEqual(a.run(drawer), 0)
                    a.run("chooseTab(%s); render();" % tab)
                    a.click("#iceIdea")
                    a.key("Enter")
                    a.until("""document.getElementById("iceIdea").value === "" && [...document.querySelectorAll("#ice > *")].findIndex(e => e.textContent.includes("%s") && e.getClientRects().length) === 0""" % idea)
        self.assertEqual(self.backlog(), [])

    def test_enter_in_the_empty_text_makes_the_card_as_the_button_does(self):
        a = self.team_tab()
        a.click("#newBacklogLink")
        a.type("Photos")
        # An Enter held down in the title goes to the text and no further.
        for repeats in (False, True, True):
            a.browser.send("Input.dispatchKeyEvent", a.page, type="keyDown", key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r", autoRepeat=repeats)
        a.browser.send("Input.dispatchKeyEvent", a.page, type="keyUp", key="Enter", code="Enter", windowsVirtualKeyCode=13)
        self.assertEqual(a.run("return [document.activeElement.id, sendingNow.size, discForm.hidden];"), ["discText", 0, False])
        a.key("Enter")
        a.until("discForm.hidden")
        self.assertEqual(self.backlog(), ["Photos"])
        # A discussion needs its first line, as its button says.
        a.click("#newDiscLink")
        a.type("Prices")
        a.key("Enter")
        a.key("Enter")
        self.assertEqual(a.run('return [document.getElementById("discPost").disabled, sendingNow.size].concat((() => { %s })());' % FORM), [True, 0, False, "Prices", ""])

    def test_what_is_typed_while_a_new_card_is_on_its_way_stays_for_another(self):
        a = self.team_tab()
        a.run(SLOW % "put")
        a.click("#newBacklogLink")
        a.type("Photos")
        a.key("Enter")
        a.type("Of the shoes")
        a.key("Enter")
        a.until("window.goOn")
        a.type(", and the bags")
        a.run("goOn(); goOn = null;")
        a.until("!sendingNow.size")
        self.assertEqual(a.run(FORM), [False, "Photos", "Of the shoes, and the bags"])
        self.assertEqual(a.run('return document.getElementById("movedText").textContent;'), "“Photos” is made as you sent it. What you typed since is still in the form.")
        # The next press is another card, and with nothing typed meanwhile the form goes.
        a.click("#discText")
        a.key("Enter")
        a.until("window.goOn")
        a.run("goOn();")
        a.until("discForm.hidden && !sendingNow.size")
        self.assertEqual(self.backlog(), ["Photos", "Photos"])

    def test_what_is_typed_while_a_summary_is_saved_goes_on_from_it(self):
        card = self.opened(self.alice)
        a = self.team_tab()
        a.click('[data-stream="disc-%s"].splitrow' % card)
        a.click("#tab-updates-disc-" + card)
        a.press("Write the summary")
        a.type("Two drafts")
        a.run(SLOW % "summary")
        a.press("Save the summary")
        a.until("window.goOn")
        a.click("#sumtext-disc-" + card)
        a.type(", calm and loud")
        a.run("goOn(); goOn = null;")
        a.until("!sendingNow.size && discCard('disc-%s').disc.summary" % card)
        self.assertEqual(a.run('return [document.querySelector("#sumtext-disc-%s").value, !!document.querySelector("#sumpresent-disc-%s")];' % (card, card)), ["Two drafts, calm and loud", False])
        a.press("Save the summary")
        a.until("window.goOn")
        a.run("goOn();")
        a.until('!document.querySelector("#sumtext-disc-%s")' % card)
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["card"]["summary"]["blocks"][0]["v"], "Two drafts, calm and loud")

    def test_a_title_alone_is_kept_when_the_board_leaves_the_team(self):
        a = self.team_tab()
        a.click("#newBacklogLink")
        a.type("Photos of the bags")
        self.assertIn("1 text of yours for discussions is not posted yet.", a.run("return leaveQuestion(team.link)"))
        self.team(self.alice, "leave")
        a.run("await loadTeam();")
        a.until("!teamJoined()")
        self.assertEqual(a.run('return Object.entries(sendingTo).filter(([key]) => key.startsWith("left:")).map(([, f]) => [f.text, f.left]);'), [["Photos of the bags", "the backlog card “Photos of the bags”"]])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class TypedMeanwhileTest(PageCase):
    """Words typed in a form of a discussion between the press and the server's answer."""
    FOOT = 'return document.getElementById("movedText").textContent;'

    def opens(self, card, view="stacked"):
        page = self.page(self.alice, "alice")
        self.open(card, page, view)
        return page

    def test_in_an_agents_answer_they_stay_in_its_box(self):
        card = self.talk()
        self.answers(self.asks(card)["asked"], "The calm one.")
        for view in ("stacked", "split"):
            with self.subTest(view):
                a = self.opens(card, view)
                if view == "split":  # posted in the first round: asked again
                    self.answers(self.asks(card)["asked"], "The calm one.")
                a.until('[...document.querySelectorAll(".said.mine button")].some(b => b.textContent === "Change it first")')
                a.run(SLOW % "line")
                a.press("Change it first")
                a.type(" Yes.")
                posted = len(self.texts(self.blake, card))
                post = '([...document.querySelectorAll(".said.mine button")].find(b => b.textContent === "Post to the team"))'
                a.click(post)
                a.until("window.goOn")
                a.click("[id^=saytext-]")
                a.run('const t = document.activeElement; t.setSelectionRange(t.value.length, t.value.length);')
                a.type(" And tell Avery.")
                a.run("goOn(); goOn = null;")
                a.until("!sendingNow.size")
                self.until(lambda: len(self.texts(self.blake, card)) == posted + 1)
                self.assertEqual(self.texts(self.blake, card)[-1], ("Alice", "The calm one. Yes."))
                self.assertEqual(a.run('return document.querySelector("[id^=saytext-]").value;'), "The calm one. Yes. And tell Avery.")
                self.assertEqual(a.run(self.FOOT), "The answer is posted as you sent it. What you typed since is still in the form.")
                # The next press posts them, and then the answer is gone from her chat.
                a.click(post)
                a.until("window.goOn")
                a.run("goOn();")
                a.until('!document.querySelector("[id^=saytext-]") && !sendingNow.size')
                self.until(lambda: self.texts(self.blake, card)[-1] == ("Alice", "The calm one. Yes. And tell Avery."))
                self.close(a)

    def test_in_the_sentence_that_closes_they_go_into_the_box_of_the_chat(self):
        card = self.opened(self.alice)
        a = self.opens(card)
        a.run(SLOW % "close")
        a.press("Actions")
        a.press("Close...")
        a.type("The calm one")
        a.press("Close the discussion")
        a.until("window.goOn")
        a.click("#discclose-disc-" + card)
        a.run('const t = document.activeElement; t.setSelectionRange(t.value.length, t.value.length);')
        a.type(" And tell Avery")
        a.run("goOn();")
        a.until('!panel && !sendingNow.size && discCard("disc-%s").disc.state === "closed"' % card)
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["card"]["outcome"], "The calm one")
        self.tab(a, card, "talk")
        self.assertEqual(a.run('return document.querySelector("#ask-disc-%s").value;' % card), "And tell Avery")
        self.assertEqual(a.run(self.FOOT), "The discussion is closed with the sentence as you sent it. What you typed since is in the box of its chat.")

    def test_in_the_form_of_a_work_card_they_stay(self):
        gate = "const real = state.db.batch; state.db.batch = async (writes) => { const answer = await real(writes); await new Promise(done => { window.goOn = done; }); return answer; };"
        for place, slow, press, said in (("a board", gate, "Send to Claude", "Claude has the card as you sent it."), ("the team backlog", SLOW % "put", "Put it in the team backlog", "It is in the team backlog, and stands under the summary here.")):
            with self.subTest(place):
                card = self.talk("For " + place)
                a = self.opens(card)
                a.run(slow)
                a.press("Actions")
                a.press("Make a work card...")
                if place != "a board":
                    a.run('const p = document.querySelector("#workplace-disc-%s"); p.value = "backlog"; p.dispatchEvent(new Event("change"));' % card)
                a.click("#worktext-disc-" + card)
                a.type("Draw the calm one.")
                a.press(press)
                a.until("window.goOn")
                a.click("#worktext-disc-" + card)
                a.run('const t = document.activeElement; t.setSelectionRange(t.value.length, t.value.length);')
                a.type(" And the bags.")
                a.run("goOn();")
                a.until("!sendingNow.size")
                self.assertEqual(a.run('return document.querySelector("#worktext-disc-%s").value;' % card), "Draw the calm one. And the bags.")
                self.assertEqual(a.run(self.FOOT), said + " What you typed since is still in the form.")
                self.until(lambda: len(self.ask_board(self.alice, "read", card=card)["card"]["links"]) == 1)
                self.close(a)


def click_that_does_not_count(page, element):
    """A script clicks after the last press has lost its effect, five seconds on. Each look at the page counts as a press here, so nobody looks meanwhile."""
    page.run("setTimeout(() => { window.counted = navigator.userActivation.isActive; %s.click(); }, 5700);" % element)
    time.sleep(6.2)
    page.until("window.counted === false")


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class ClipTest(test_buttons_0590.AttachTest):
    NO_SCRIPT = "HTMLElement.prototype.click = HTMLInputElement.prototype.showPicker = window.open = () => null;"  # as an extension of the browser can do

    def test_the_clip_needs_no_script_to_open_the_choice(self):
        page = self.person()
        page.run(self.NO_SCRIPT)
        for view, press in (("stacked", lambda: page.click("#attach-ask-w1")), ("split", lambda: (page.run('document.getElementById("attach-ask-w1").focus();'), page.key("Enter")))):
            with self.subTest(view):
                self.show(page, view, "w1")
                page.run('window.input = document.getElementById("attach-ask-w1");')
                self.choose(page, press, "notes.txt", meanwhile="render(); render();")
                # The input whose choice is open stays the one on the card.
                self.assertTrue(page.run('return input.isConnected && input === document.getElementById("attach-ask-w1");'))
                page.until('drafts["ask:w1"].files.length === 1 && !drafts["ask:w1"].uploading')
                self.assertEqual(self.chips(page, "ask-w1"), ["notes.txt 10 B \u00d7"])
                page.run('drafts["ask:w1"].files = []; render();')

    def test_the_clip_says_that_the_browser_did_not_count_the_press(self):
        page = self.person()
        self.show(page, "stacked", "w1")
        click_that_does_not_count(page, 'document.getElementById("attach-ask-w1")')
        self.assertEqual(self.chips(page, "ask-w1"), ["The browser did not count this as a press of yours. Drop or paste the file here."])
        # A real press opens the choice, and with a file the line goes.
        self.choose(page, lambda: page.click("#attach-ask-w1"), "notes.txt")
        page.until('drafts["ask:w1"].files.length === 1 && !drafts["ask:w1"].uploading')
        self.assertEqual(self.chips(page, "ask-w1"), ["notes.txt 10 B \u00d7"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class OpenLinkTest(test_open_file_0590.PageTest):
    raw = test_open_file_0590.OverHttpTest.raw

    def card_with_a_file(self):
        self.put("out/report.md", "# Orders")
        self.lay_out(test_open_file_0590.line("t1", "It is in out/report.md now."))
        board = test_open_file_0590.Board(self)
        self.open_card(board, "talk")
        return board

    def test_open_needs_no_script_to_open_the_tab(self):
        board = self.card_with_a_file()
        board.run(ClipTest.NO_SCRIPT)
        board.press("Open")
        tab = board.file_page()
        tab.until("document.querySelector('iframe')")
        title, opener, address = tab.run("return [document.title, window.opener, location.href];")
        self.assertEqual((title, opener), ("report.md", None))
        # The address the tab keeps holds its ticket alone, neither the path nor the key of the link.
        self.assertRegex(address, r"/file/[\w-]{43}$")

    def test_open_says_beside_it_that_the_browser_did_not_count_the_press(self):
        board = self.card_with_a_file()
        click_that_does_not_count(board, 'document.querySelector(".pathchip .openfile")')
        board.until('document.querySelector(".pathchip .err")')
        self.assertEqual(board.run('return document.querySelector(".pathchip .err").textContent;'), "The browser did not count this as a press of yours. If no tab opened, open it with a right click.")

    def test_the_link_opens_its_own_file_alone_and_for_the_boards_page_alone(self):
        for name in ("a.md", "b.md", ".env"):
            self.put(name)
        address = self.call("POST", "/api/files/look", {"page": True, "paths": ["a.md"]}, headers={"Origin": self.own})[1]["files"]["a.md"]["address"]
        self.assertNotIn(self.info["token"], address)
        self.assertEqual(self.raw("GET", address)[0], 303)
        for wrong in (address.replace("a.md", "b.md"), address.replace("a.md", ".env"), address.split("&key=")[0], address[:-1] + ("0" if address[-1] != "0" else "1")):
            self.assertEqual(self.raw("GET", wrong)[0], 404, wrong)
        self.assertEqual([self.raw("GET", address, **{"Sec-Fetch-Site": site})[0] for site in ("cross-site", "same-site", "same-origin")], [403, 403, 303])
        # The links of an open page go on after a restart of the server.
        self.processes[-1].kill()
        self.processes[-1].wait()
        self.start_server()
        self.assertEqual(self.raw("GET", address)[0], 303)
        # A file that may not be opened any more is refused at the press.
        (self.project / "a.md").unlink()
        self.assertEqual(self.raw("GET", address)[0], 404)


for case, parent in ((ClipTest, test_buttons_0590.AttachTest), (OpenLinkTest, test_open_file_0590.PageTest)):
    for name in dir(parent):
        if name.startswith("test_"):
            setattr(case, name, None)  # those run in their own file
del case, parent  # else unittest finds them here once more


if __name__ == "__main__":
    unittest.main()
