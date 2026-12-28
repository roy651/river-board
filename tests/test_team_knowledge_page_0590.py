"""Tests of the knowledge of the team on the page, 0.59.0: sharing an entry, the second yes, "Use it" only after the whole text was on the screen, the inbox, a change while somebody reads, what
differs in a new version, the questions in the drawer, and the group with its filters. Real boards and a real hub, each page in headless Chrome with a real mouse and real keys.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_knowledge_page_0590.py
"""

import json
import os
import unittest

from disc_people import PeopleCase
from test_board import CHROME
from test_discussions_link_0580 import press
from test_team_knowledge_0590 import FINDING, LATER, RULE, SECOND, WORD, KnowledgeCase

LONG = dict(FINDING, title="A long one", text="\n".join("Line " + str(n) + " of the long text." for n in range(1, 160)))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class TeamKnowledgePageTest(KnowledgeCase, PeopleCase):
    def tab(self, person, view="stacked"):
        person.run("setView('%s')" % view)
        person.click('[id^="tab-t:"]')

    def open(self, card, person, view="stacked"):
        self.tab(person, view)
        person.until('discCard("disc-%s")' % card)
        person.run('for (const st of ["teamknow", "knowold", "inbox"]) openedStates.add(st); render();')
        person.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
        person.until('document.querySelector("#entrystate-disc-%s")' % card)

    def text(self, person, selector):
        return person.run('const e = document.querySelector(%s); return e && e.textContent' % json.dumps(selector))

    def off(self, person, button, card):
        return person.run('const b = document.querySelector("#%s-disc-%s"); return b && b.disabled' % (button, card))

    def reads(self, person, card, button):
        """Scrolls through a short text, and waits until this button under it is on, and long enough for a press to count."""
        person.until('document.querySelector("#%s-disc-%s")' % (button, card))
        person.run("""const at = document.querySelector("#%s-disc-%s"), frame = () => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))), pane = cardPane();
document.querySelector("#entrystate-disc-%s").scrollIntoView({ block: "center" }); await frame();
for (let n = 0; n < 120 && at.isConnected && at.disabled; n++) { (pane || window).scrollBy(0, 40); await frame(); }""" % (button, card, card))
        person.until('!document.querySelector("#%s-disc-%s").disabled' % (button, card))
        person.run("await new Promise(done => setTimeout(done, 750));")

    def scroll(self, person, steps=40, by=300):
        """The wheel, turned a little at a time, as a person reads."""
        for _ in range(steps):
            person.browser.send("Input.dispatchMouseEvent", person.page, type="mouseWheel", x=900, y=400, deltaX=0, deltaY=by)
            person.run("await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));")

    def drawer(self, person, name):
        person.run('setView("stacked")')
        if not person.run('return document.getElementById("knowFold").open'):
            person.click("#knowSum")
        person.until('know && know.entries.some(e => e.name === "%s")' % name)
        person.click("#know-" + name)
        person.until('knowDialog.open && document.getElementById("knowClose")')

    def test_share_a_rule_say_yes_and_use_it(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                entry = self.keeps(self.alice, **dict(RULE, title="Ask first, " + view))
                a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
                self.drawer(a, entry["name"])
                a.press("Share with the team...")
                a.until('document.getElementById("shareText")')
                said = self.text(a, "#knowDialog")
                for words in ("Your team sees this text and your name.", "A rule needs a yes from one more person", RULE["description"], RULE["text"]):
                    self.assertIn(words, said)
                a.press("Share with the team")
                a.until('document.getElementById("knowOnTeam")')
                self.assertIn("It waits for a yes from one more person", self.text(a, "#knowBody"))
                b.until('discs.cards.some(s => s.title === "Ask first, %s")' % view)
                card = b.run('return discs.cards.find(s => s.title === "Ask first, %s").disc.id' % view)
                self.open(card, b, view)
                self.assertIsNone(self.off(b, "entryuse", card))
                self.assertIn("This text steers agents.", self.text(b, ".entrydo"))
                self.reads(b, card, "entryyes")
                b.press("Yes, offer it to the team")
                b.until('document.querySelector("#entryuse-disc-%s")' % card)
                self.assertEqual(self.own(self.blake).get(entry["name"]), None)
                self.reads(b, card, "entryuse")
                b.run("await new Promise(done => setTimeout(done, 750));")
                b.click("#entryscope-me-disc-" + card)
                b.press("Use it")
                b.until('document.querySelector("#entryown-disc-%s")' % card)
                kept = self.own(self.blake)[entry["name"]]
                self.assertEqual((kept["teamFrom"], kept["scope"], kept["confirmed"]), ("Alice", "me", True))
                b.press("Open my entry")
                b.until("knowDialog.open")
                self.assertIn("These are words of Alice, a teammate.", self.text(b, "#knowBody"))
                b.click("#knowClose")
                self.know(self.blake, action="delete", name=kept["name"], base=self.entry(self.blake, kept["name"])["hash"])
                for one in (a, b):
                    one.browser.send("Page.navigate", one.page, url="about:blank")

    def test_the_buttons_are_off_until_the_whole_text_was_on_the_screen(self):
        card = self.shares(**LONG)
        for view, height in (("stacked", 800), ("split", 800), ("stacked", 480)):
            with self.subTest(view, height=height):
                b = self.page(self.blake, "blake", height=height)
                self.open(card, b, view)
                b.run("await new Promise(done => setTimeout(done, 400));")
                self.assertTrue(self.off(b, "entryuse", card))
                self.assertIn("Scroll through the whole text first.", self.text(b, ".entrydo"))
                # To jump to its end is not to read it.
                b.run('document.querySelector("#entryuse-disc-%s").scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 300));' % card)
                self.assertTrue(self.off(b, "entryuse", card))
                b.run('document.querySelector("#entrystate-disc-%s").scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 300));' % card)
                self.scroll(b, by=height // 4, steps=60)
                self.reads(b, card, "entryuse")
                self.assertNotIn("Scroll through", self.text(b, ".entrydo"))
                # Left and opened again, it has to be read again.
                b.run('goToTab(null); await new Promise(done => setTimeout(done, 100)); goToTab(teamTab().key); await new Promise(done => setTimeout(done, 300));')
                b.until('document.querySelector("#entryuse-disc-%s")' % card)
                self.assertTrue(self.off(b, "entryuse", card))
                b.browser.send("Page.navigate", b.page, url="about:blank")
        self.assertEqual(self.own(self.blake), {})

    def test_what_nobody_can_see_does_not_count_as_read(self):
        """What lies under the card's title and tabs, a page under a dialog, and one that nobody is at."""
        card = self.shares(**LONG)
        for view in ("stacked", "split"):
            with self.subTest(view):
                b = self.page(self.blake, "blake")
                self.open(card, b, view)
                b.run('document.querySelector("#summary-disc-%s").scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 300));' % card)
                now = lambda before="": b.run(before + """; const id = "disc-%s"; delete entryRead[id]; noteEntryRead();
const text = document.getElementById("summary-" + id).getBoundingClientRect(), part = Object.values(entryRead[id] || {})[0], tabs = document.querySelector('.stream[data-stream="' + id + '"] .tabs').getBoundingClientRect();
return part ? [part[0][0] * text.height + text.top, tabs.bottom, text.top] : null""" % card)
                begins, tabs, top = now()
                self.assertLess(top, tabs - 50)   # some of the text does lie under them
                self.assertAlmostEqual(begins, tabs, delta=1)
                self.assertIsNone(now("knowDialog.showModal()"))
                self.assertIsNone(now("knowDialog.close(); lastTouched = 0"))
                self.assertTrue(now("lastTouched = Date.now()"))
                b.browser.send("Page.navigate", b.page, url="about:blank")

    def test_words_of_somebody_else_are_not_replaced_by_a_press_that_was_on_its_way(self):
        card = self.shares(**FINDING)
        name = self.name(self.alice, card)
        self.know(self.alice, action="delete", name=name, base=self.entry(self.alice, name)["hash"])   # so she changes the entry on its card
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Change it...")
        a.click("#sumtext-disc-" + card)
        a.type("Mine.")
        self.ask_board(self.blake, "suggest", card=card, version=1, press=press(), fields=dict(FINDING, text=SECOND))
        self.until(lambda: self.rows(self.alice)[card]["suggested"] == 1)
        self.ask_board(self.alice, "accept", card=card, version=1, press=press(), suggestion=self.whole(self.alice, card)["card"]["suggestions"][0]["id"])
        a.until('document.querySelector("#sumsave-disc-%s").textContent === "Save mine in its place"' % card)
        a.run('drafts["sum:disc-%s"].sawAt = Date.now(); document.querySelector("#sumsave-disc-%s").click(); await new Promise(done => setTimeout(done, 900));' % (card, card))
        self.assertEqual(self.shown(self.blake, card)["text"], SECOND)
        a.press("Save mine in its place")
        self.until(lambda: "Mine." in self.shown(self.blake, card)["text"])

    def test_what_is_typed_while_an_entry_is_saved_goes_on_from_it(self):
        card = self.shares(**FINDING)
        name = self.name(self.alice, card)
        self.know(self.alice, action="delete", name=name, base=self.entry(self.alice, name)["hash"])   # so she changes the entry on its card
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.press("Change it...")
        a.run('const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === "summary") await new Promise(done => { window.goOn = done; }); return answer; };')
        a.click("#sumtext-disc-" + card)
        a.type("Mine")
        a.press("Save it for the team")
        a.until("window.goOn")
        a.click("#sumtext-disc-" + card)
        a.type(" and more")
        a.run("goOn(); goOn = null;")
        a.until('!sendingNow.size && !document.querySelector("#sumsave-disc-%s").disabled' % card)
        self.assertEqual(a.run('return [document.querySelector("#sumtext-disc-%s").value.includes("Mine and more"), !!document.querySelector("#sumtextnow-disc-%s")];' % (card, card)), [True, False])
        a.press("Save it for the team")
        a.until("window.goOn")
        a.run("goOn();")
        self.until(lambda: "Mine and more" in self.shown(self.blake, card)["text"])

    def test_words_that_change_while_one_reads_do_not_change_under_the_hand(self):
        card = self.shares(**FINDING)
        b = self.page(self.blake, "blake")
        self.open(card, b)
        self.reads(b, card, "entryuse")
        place = lambda: b.run('const r = document.querySelector("#entryuse-disc-%s").getBoundingClientRect(); return [r.left, r.top]' % card)
        before = place()
        self.shares_change(self.alice, card, text=SECOND)
        b.until('document.querySelector("#entryshow-disc-%s")' % card)
        now = place()
        self.assertTrue(now[0] == before[0] and abs(now[1] - before[1]) < 2 and self.off(b, "entryuse", card), (before, now))
        self.assertIn(WORD, self.text(b, "#summary-disc-" + card))
        self.assertIn("Alice changed the words meanwhile.", self.text(b, ".entrydo"))
        b.press("Show it")
        b.until('document.querySelector("#summary-disc-%s").textContent.includes("%s") && !document.querySelector("#entryuse-disc-%s").disabled' % (card, SECOND, card))
        b.run("await new Promise(done => setTimeout(done, 750));")
        b.press("Use it")
        b.until('document.querySelector("#entryown-disc-%s")' % card)
        self.assertEqual(self.entry(self.blake, self.name(self.blake, card))["text"], SECOND)

    def test_the_tick_for_a_skill_is_for_the_words_that_stood_there(self):
        card = self.shares(**dict(FINDING, kind="recipe"))
        b = self.page(self.blake, "blake")
        self.open(card, b)
        tick = lambda: b.run('return document.querySelector("#entryskill-disc-%s").checked' % card)
        b.until('document.querySelector("#entryskill-disc-%s")' % card)
        self.assertFalse(tick())
        b.click("#entryskill-disc-" + card)
        self.assertTrue(tick())
        self.shares_change(self.alice, card, text=SECOND)
        b.press("Show it")
        self.assertFalse(tick())
        b.click("#entryskill-disc-" + card)
        b.run('goToTab(null); await new Promise(done => setTimeout(done, 100)); goToTab(teamTab().key);')
        b.until('document.querySelector("#entryskill-disc-%s")' % card)
        self.assertFalse(tick())
        self.reads(b, card, "entryuse")
        b.press("Use it")
        b.until('document.querySelector("#entryown-disc-%s")' % card)
        self.assertEqual(self.entry(self.blake, self.name(self.blake, card))["skill"], "")

    def test_a_yes_of_somebody_else_does_not_turn_the_button_into_use_it(self):
        avery = self.joined("Avery")
        card = self.shares()
        b = self.page(self.blake, "blake")
        self.open(card, b)
        self.reads(b, card, "entryyes")
        self.until(lambda: card in self.rows(avery))
        self.yes(avery, card)
        b.until('document.querySelector("#entryshow-disc-%s")' % card)
        self.assertEqual((self.off(b, "entryyes", card), self.off(b, "entryuse", card)), (True, None))
        b.press("Show it")
        b.until('document.querySelector("#entryuse-disc-%s")' % card)

    # The page's own calls: the act reaches the board, and its answer does not come back.
    LOSE = "const real = window.board.shared; window.board.shared = async (act, body) => { const answer = await real(act, body); if (act === '%s') { window.board.shared = real; throw new TypeError('Failed to fetch'); } return answer; };"

    def test_a_press_whose_answer_was_lost_is_the_persons_own(self):
        card = self.shares()
        b = self.page(self.blake, "blake")
        self.open(card, b)
        for act, button, words, then in (("secondyes", "entryyes", "Yes, offer it to the team", "#entryuse-disc-" + card), ("use", "entryuse", "Use it", "#entryown-disc-" + card)):
            with self.subTest(act):
                self.reads(b, card, button)
                b.run(self.LOSE % act)
                b.press(words)
                b.until('document.querySelector("%s")' % then)
                b.run("await new Promise(done => setTimeout(done, 500));")
                said = self.text(b, '[data-stream="disc-%s"]' % card)
                self.assertNotIn("somebody pressed something", said)
                self.assertIsNone(b.run('return document.querySelector("#entryshow-disc-%s, [data-stream=\'disc-%s\'] .notechanged")' % (card, card)))
        self.assertEqual(len(self.own(self.blake)), 1)

    def test_the_focus_stays_on_the_card_after_not_for_me(self):
        for view, how in (("stacked", "mouse"), ("split", "Enter")):
            with self.subTest(view):
                card = self.shares(**dict(FINDING, title="In the " + view + " view"))
                b = self.page(self.blake, "blake")
                self.open(card, b, view)
                self.reads(b, card, "entryuse")
                if how == "mouse":
                    b.press("Not for me")
                else:
                    b.run('document.querySelector("#entrynot-disc-%s").focus()' % card)
                    b.key("Enter")
                b.until('discCard("disc-%s").disc.know.status === "aside" && !sendingNow.size' % card)
                b.run("await new Promise(done => setTimeout(done, 300));")
                self.assertEqual(b.run("return document.activeElement.id"), "actions-disc-" + card)
                b.browser.send("Page.navigate", b.page, url="about:blank")

    def test_a_card_that_cannot_be_read_says_so_and_can_be_deleted_there(self):
        card, other = self.shares(**FINDING), self.shares(**dict(FINDING, title="Prices"))
        self.alice.stop()
        file = self.alice.board_dir / "data" / "team_cards" / (card + ".json")
        file.write_text(json.dumps(dict(json.loads(file.read_text()), card=dict(json.loads(file.read_text())["card"], updatedAt="\ud83d"))))
        self.alice.start()
        for view in ("stacked", "split"):
            a = self.page(self.alice, "alice")
            self.tab(a, view)
            a.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
            a.until('document.querySelector("#brokendelete-disc-%s")' % card)
            self.assertIn("Prices", self.text(a, "#group-teamknow"))
            self.assertIn("cannot be read", self.text(a, "#group-teamknow"))
            if view == "stacked":
                a.browser.send("Page.navigate", a.page, url="about:blank")
        a.click("#brokendelete-disc-" + card)
        a.press("Yes, delete it for everybody")
        self.until(lambda: set(self.rows(self.blake)) == {other})
        a.until('!discCard("disc-%s")' % card)

    def test_words_kept_as_ones_own_and_an_entry_of_another_workspace_are_named(self):
        card = self.shares(**FINDING)
        name = self.uses(self.blake, card)["entry"]
        second = self.second_board(self.blake, "Blake at home")
        self.until(lambda: card in self.rows(second))
        b = self.page(second, "blake at home")
        self.open(card, b)
        b.until('document.querySelector("#entryscope-me-disc-%s")' % card)
        self.assertIn("Your entry in the workspace “" + self.blake.project.name + "” stays as it is.", self.text(b, ".entrydo"))
        b.click("#entryscope-me-disc-" + card)
        self.assertIn("It takes the place of your entry in the workspace “" + self.blake.project.name + "”.", self.text(b, ".entrydo"))
        b.browser.send("Page.navigate", b.page, url="about:blank")
        self.ask_board(self.blake, "own", name=name, base=self.entry(self.blake, name)["hash"])
        b = self.page(self.blake, "blake")
        self.open(card, b)
        self.assertIn("You kept its words as your own entry. Your agents have them from there", self.text(b, "#entrystate-disc-" + card))
        self.assertNotIn("do not know it", self.text(b, "#entrystate-disc-" + card))

    def test_a_double_press_on_yes_is_no_use_it(self):
        card = self.shares()
        b = self.page(self.blake, "blake")
        self.open(card, b)
        self.reads(b, card, "entryyes")
        b.press("Yes, offer it to the team")
        b.until('document.querySelector("#entryuse-disc-%s")' % card)
        b.run('const use = document.querySelector("#entryuse-disc-%s"); use.disabled = false; use.click(); await new Promise(done => setTimeout(done, 300));' % card)   # as fast as nobody reads
        self.assertEqual(self.own(self.blake), {})

    def test_the_inbox_has_a_rule_by_itself_and_one_line_for_the_others(self):
        rule = self.shares()
        first, second = self.shares(**FINDING), self.shares(**dict(FINDING, title="Prices are net", kind="decision", tags="prices"))
        self.yes(self.blake, rule)
        for view in ("stacked", "split"):
            with self.subTest(view):
                b = self.page(self.blake, "blake")
                b.until("discs.cards.length === 3")
                self.assertEqual(b.run('return document.querySelector(\'[id^="tab-t:"] .n\').textContent'), "1")
                self.tab(b, view)
                b.until('document.querySelector("#newEntries")')
                self.assertEqual(self.text(b, "#newEntries"), "2 new entries from the team")
                self.assertNotIn("Nothing in the inbox", self.text(b, "#teamTop"))
                self.assertEqual(b.run('return [...document.querySelectorAll("#group-inbox [data-stream]")].map(e => e.dataset.stream)'), ["disc-" + rule])
                self.assertEqual(b.run('return [...document.querySelectorAll("#group-teamknow [data-stream]")].map(e => e.dataset.stream).sort()'), sorted(["disc-" + second, "disc-" + first]))
                b.run('setFolded("teamknow", true); entryFilter.sort = "rule"; render();')
                b.click("#newEntries")
                b.until('document.activeElement.id === document.querySelector("#group-teamknow [data-stream]").id || document.activeElement.id.startsWith("head-disc-") || chosenId.startsWith("disc-know")')
                b.browser.send("Page.navigate", b.page, url="about:blank")
        # Read, it is not new any more. Not for me takes the rule out of the inbox.
        b = self.page(self.blake, "blake")
        self.open(first, b)
        self.reads(b, first, "entryuse")   # whether it fits on the screen as it is depends on the machine
        b.until('!discCard("disc-%s").disc.know.fresh' % first)
        b.until('document.querySelector("#newEntries").textContent === "1 new entry from the team"')
        self.open(rule, b)
        self.reads(b, rule, "entryuse")
        b.press("Not for me")
        b.until('discCard("disc-%s").disc.know.status === "aside"' % rule)
        self.assertIsNone(b.run('const n = document.querySelector(\'[id^="tab-t:"] .n\'); return n && n.textContent'))
        self.assertIn("You can still take it.", self.text(b, "#entrystate-disc-" + rule))

    def test_a_new_version_shows_what_changed_beside_the_words_one_has(self):
        card = self.shares(**dict(FINDING, text="One.\nTwo.\nThree."))
        name = self.uses(self.blake, card)["entry"]
        self.shares_change(self.alice, card, text="One.\nTwo, " + SECOND + ".\nThree.", tags="search, new")
        b = self.page(self.blake, "blake")
        self.open(card, b)
        self.assertIn("Alice has changed this. Your agents keep the words you said yes to", self.text(b, "#entrystate-disc-" + card))
        self.assertEqual(b.run('return [...document.querySelectorAll("#summary-disc-%s .changed")].map(e => e.textContent)' % card), ["Two, " + SECOND + ".", "Tags: search, new"])
        b.click("(document.querySelector('#entrydecide, .face details.fold summary'))")
        self.assertEqual(b.run('return [...document.querySelectorAll(".face details.fold[open] .entrytext .changed")].map(e => e.textContent)'), ["Two.", "Tags: search"])
        self.reads(b, card, "entryuse")
        b.press("Keep the words I have")
        b.until('discCard("disc-%s").disc.know.aside' % card)
        self.assertIn("Two.", self.entry(self.blake, name)["text"])
        b.until('document.querySelector("#entryuse-disc-%s") && !document.querySelector("#entryuse-disc-%s").disabled' % (card, card))
        b.run("await new Promise(done => setTimeout(done, 750));")
        b.press("Use it")
        self.until(lambda: SECOND in self.entry(self.blake, name)["text"])

    def test_the_drawer_says_what_the_team_did_and_asks(self):
        card = self.shares(**FINDING)
        name = self.uses(self.blake, card)["entry"]
        b = self.page(self.blake, "blake")
        self.drawer(b, name)
        self.assertIn("from Alice", self.text(b, "#know-" + name))
        self.assertIsNone(self.text(b, "#knowShare"))
        self.shares_change(self.alice, card, text=SECOND)
        b.until('document.getElementById("knowNews").textContent.includes("changed on the team")')   # nothing moves in the open dialog
        b.press("Show")
        b.until('document.getElementById("knowTeamNew")')
        b.click("#knowClose")
        self.assertIn("Alice has changed this", self.text(b, "#know-" + name))
        self.assertIn("1 changed by the team", self.text(b, "#knowSum"))
        self.ask_board(self.alice, "delete", card=card, press=press())
        b.until('document.getElementById("knowSum").textContent.includes("1 to keep or not")')
        b.click("#know-" + name)
        b.until('document.getElementById("knowEnded")')
        self.assertIn("Alice deleted this for the team. Do you keep Alice's words as your own? Until you say, your agents have them.", self.text(b, "#knowEnded"))
        b.press("Keep it as mine")
        self.until(lambda: self.entry(self.blake, name)["teamCard"] == "")
        b.until('!document.getElementById("knowEnded")')
        self.assertEqual(self.entry(self.blake, name)["text"], FINDING["text"])

    def test_a_change_of_ones_own_is_offered_to_the_team_and_never_goes_by_itself(self):
        card = self.shares(**FINDING)
        name = self.name(self.alice, card)
        self.changes(self.alice, name, text=SECOND)
        a = self.page(self.alice, "alice")
        self.drawer(a, name)
        self.assertIn("changed since you shared it", self.text(a, "#know-" + name))
        a.press("Share the change...")
        a.until('document.getElementById("shareText")')
        self.assertEqual(self.shown(self.blake, card)["text"], FINDING["text"])
        self.assertEqual(a.run('return [...document.querySelectorAll("#shareText .changed")].map(e => e.textContent)'), [SECOND])
        a.press("Share the change")
        self.until(lambda: self.shown(self.blake, card)["text"] == SECOND)
        a.until('!document.getElementById("knowTeamOwn") && document.getElementById("knowOnTeam")')

    def test_an_open_card_says_that_an_entry_its_agent_read_has_changed(self):
        card = self.shares(**FINDING)
        name = self.uses(self.blake, card)["entry"]
        self.write(self.blake, "streams", "w20", no=20, title="Faster search", state="running")
        self.blake.cli("knowledge", "get", name, "--card", "w20")
        self.shares_change(self.alice, card, title="Search is " + SECOND)
        b = self.page(self.blake, "blake")
        b.until('document.getElementById("usedentry-w20-%s")' % name)
        self.assertEqual(self.text(b, '[data-stream="w20"] .relations'), "An entry you used has changed: " + FINDING["title"])
        b.click("#usedentry-w20-" + name)
        b.until('document.querySelector("#entrystate-disc-%s")' % card)

    def test_the_group_can_be_narrowed_down(self):
        rule, finding = self.shares(), self.shares(**FINDING)
        old = self.shares(**dict(FINDING, title="Long ago", tags="history"))
        self.ask_board(self.alice, "old", card=old, on=True, press=press())
        self.both(old, state="old")
        b = self.page(self.blake, "blake")
        self.tab(b)
        b.until("discs.cards.length === 3")
        shown = lambda: b.run('return [...document.querySelectorAll("#group-teamknow [data-stream]")].map(e => e.dataset.stream.slice(5))')
        self.assertEqual(shown(), [rule, finding])   # the rule that waits stands first, though the other is newer
        self.assertEqual(b.run('return document.querySelector("#band-knowold").getAttribute("aria-expanded")'), "false")
        b.click("#entrysort-finding")
        self.assertEqual(shown(), [finding])
        b.click("#entrysort-finding")
        b.click('[id="entrytag-prices"]')
        self.assertEqual(shown(), [rule])
        b.click('[id="entrytag-prices"]')
        b.click("#entryFind")
        b.type("reads all")
        self.assertEqual((shown(), b.run("return document.activeElement.id")), ([finding], "entryFind"))
        b.type(" zebra")
        self.assertIn("Nothing here fits.", self.text(b, "#group-teamknow"))

    def test_suggest_take_over_and_words_kept_when_it_is_deleted(self):
        card = self.shares(**FINDING)
        a, b = self.page(self.alice, "alice"), self.page(self.blake, "blake")
        self.open(card, b)
        self.assertEqual(b.run('return [document.querySelector("#askagent-disc-%s"), [...document.querySelectorAll("#actionsmenu-disc-%s button")].map(b => b.textContent)]' % (card, card)), [None, ["Follow"]])
        b.press("Suggest a change")
        b.click("#entrysentence-disc-" + card)
        b.type("Now " + SECOND + ". ")
        b.press("Suggest it")
        b.until('document.querySelector("#mysuggestion-disc-%s")' % card)
        self.open(card, a)
        a.until('document.querySelector(".suggestion")')
        self.assertIn(SECOND, self.text(a, ".suggestion"))
        a.press("Take it over")
        self.until(lambda: self.row(self.alice, card)["status"] == "changed")
        a.until('document.querySelector("#entryuse-disc-%s")' % card)   # his words are not in use for her agents either
        b.until('document.querySelector("#sumedit-disc-%s")' % card)
        b.press("Suggest a change")
        b.click("#sumtext-disc-" + card)
        b.type(LATER)
        self.ask_board(self.alice, "delete", card=card, press=press())
        b.until('document.body.textContent.includes("Alice deleted this entry. Your words are kept.")')
        self.assertIn(LATER, self.text(b, '[data-stream="disc-%s"]' % card))

    def test_tell_the_team_in_ones_own_words(self):
        card = self.shares(**FINDING)
        name = self.uses(self.blake, card)["entry"]
        self.blake.cli("knowledge", "used", name, "--wrong", "--why", "it is quick now")
        b = self.page(self.blake, "blake")
        self.drawer(b, name)
        b.press("Tell the team...")
        b.until('document.activeElement.id === "ask-disc-%s"' % card)
        b.type("it reads the index.")
        b.press("Post to the team")
        self.reaches(self.alice, card, 1)
        self.assertEqual(self.texts(self.alice, card), [("Blake", "This is wrong: it reads the index.")])

    def test_an_older_version_can_be_read_and_erased(self):
        card = self.shares(**FINDING)
        self.shares_change(self.alice, card, title="Clean", description="Clean.", text="Clean.", tags="")
        a = self.page(self.alice, "alice")
        self.open(card, a)
        a.click('(document.querySelector(".face details.fold summary"))')
        a.press("Read it")
        a.until('document.querySelector(".face details.fold .entrytext")')
        self.assertIn(FINDING["text"], self.text(a, ".face details.fold"))
        a.press("Erase it...")
        a.press("Erase it")
        a.until('document.querySelector(".face details.fold").textContent.includes("You erased its words, for everybody.")')
        self.assertNotIn(WORD, self.text(a, ".face details.fold"))
        self.assertNotIn(WORD, "".join(path.read_text() for path in (self.hub.data / "shared").glob(card + "*")))


if __name__ == "__main__":
    unittest.main()
