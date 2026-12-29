"""Tests of private boards on the page: the choice in a board's panel and in the form for a new board, what the questions say, moves with the mouse and by
the menu, the lock on the tab and on the card. Two real boards and a real team server, the page in headless Chrome with a real mouse and real keys.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_private_boards_page_0600.py
With RIVER_BOARD_PICTURES set to a folder, the last test puts pictures there.
"""

import json
import os
import unittest
from pathlib import Path

from disc_people import PeopleCase
from test_backlog_0590 import BacklogCase
from test_board import CHROME

ASKS = 'document.getElementById("seesDialog").open'
SAID = 'return [document.getElementById("seesTitle").textContent].concat([...document.getElementById("seesBody").children].map(line => line.textContent))'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class PrivateBoardsPageTest(BacklogCase):
    """Alice's board has Hiring with two cards, and Web shop with one."""

    def setUp(self):
        super().setUp()
        self.boards = {name: self.alice.call("POST", "/api/areas", {"action": "add", "name": name, "session": "home"})[1]["areas"][-1]["id"] for name in ("Hiring", "Web shop")}
        for no, title, board, more in ((1, "Interviews", "Hiring", {}), (2, "Salaries", "Hiring", {"private": True}), (3, "Prices", "Web shop", {})):
            self.write(self.alice, "streams", "w%d" % no, no=no, title=title, area=board, state="idle", order=no, **more)
        self.until(lambda: self.seen_by_blake() == ["Interviews", "Prices", "Web shop"], 20)

    def seen_by_blake(self):
        """The titles of Alice's cards on Blake's board."""
        cards = self.blake.call("GET", "/api/team/cards?member=alice")[1].get("cards") or []
        return sorted(card.get("title") or card.get("card", {}).get("title") for card in cards)

    def page(self, view="stacked", **how):
        person = PeopleCase.page(self, self.alice, "alice", **how)
        person.run("setView('%s')" % view)
        return person

    def tab(self, a, board):
        a.click('[id="tab-a:%s"]' % self.boards[board])

    def panel(self, a, board):
        info = '[id="info-a:%s"]' % self.boards[board]
        self.tab(a, board)
        a.click(info)
        a.until('document.getElementById("sessionDialog").open')

    def asked(self, a):
        a.until(ASKS)
        return a.run(SAID)

    def tick(self, card):
        card = self.alice.card(card)
        return card.get("private"), card.get("privateBy")

    def pressed(self, a):
        return a.run('return ["sees-the-team", "sees-only-me"].filter(id => document.getElementById(id).getAttribute("aria-pressed") === "true")')

    def test_a_board_is_made_private_and_opened_again_in_its_panel(self):
        a = self.page()
        self.panel(a, "Hiring")
        self.assertEqual(a.run('return [...document.getElementById("placeSees").children].map(e => e.textContent)'), ["Visibility", "Public", "Private", "Your team sees the cards. You can make single cards private."])
        self.assertEqual(self.pressed(a), ["sees-the-team"])
        a.click("#sees-only-me")
        self.assertEqual(self.asked(a), ["Make Hiring private?", "1 card leaves the team at once. Every card on this board is private then, each new one too.", "What colleagues saw they have seen, and notes you sent them stay with them."])
        a.key("Enter")  # the keyboard is on Cancel
        a.until("!" + ASKS)
        self.assertEqual((self.pressed(a), self.tick("w1")), (["sees-the-team"], (None, None)))
        a.click("#sees-only-me")
        a.until(ASKS)
        a.key("Escape")
        a.until("!" + ASKS)
        self.assertTrue(a.run('return document.getElementById("sessionDialog").open'))  # Escape closes the question alone
        a.click("#sees-only-me")
        a.click("#sees-yes")
        a.until('document.getElementById("sees-only-me").getAttribute("aria-pressed") === "true" && document.activeElement.id === "sees-only-me"')
        self.assertEqual((self.tick("w1"), self.tick("w2")), ((True, "board"), (True, None)))
        self.until(lambda: self.seen_by_blake() == ["Prices", "Web shop"], 20)
        a.click("#placeShut")
        # The lock on the tab, and on the card, whose own tick is off.
        a.until('document.querySelector("#boardTabs .tablock").title === "Private: only you see the cards on this board"')
        self.assertEqual(a.run('return [...document.querySelectorAll("#boardTabs .tablock")].map(lock => lock.closest(".tab").textContent)'), ["Hiring"])
        a.click("#lock-w1")
        self.assertEqual(a.run('const lock = document.getElementById("lock-w1"); return [lock.title.slice(0, 26), lock.getAttribute("aria-label"), lock.classList.contains("locked")]'), ["Private, as this board is.", "Private, as this board is", True])
        self.assertEqual(self.tick("w1"), (True, "board"))
        a.click("#head-w1")
        a.until('document.querySelector("#head-w1 .sharemark").textContent === "Private, as this board is"')
        self.panel(a, "Hiring")
        a.click("#sees-the-team")
        self.assertEqual(self.asked(a), ["Make Hiring public?", "Your team will see the cards on Hiring: Blake.", "1 card becomes visible: W1.", "1 card that you made private yourself stays private."])
        self.write(self.alice, "streams", "w4", no=4, title="Made meanwhile", area="Hiring", state="idle")
        a.click("#sees-yes")
        a.until('document.getElementById("seesBody").textContent.includes("have changed since")')
        self.assertEqual(self.asked(a)[1:4], ["Not done: the cards or the people have changed since. Look at the question again.", "Your team will see the cards on Hiring: Blake.", "2 cards become visible: W1, W4."])
        self.assertEqual(self.tick("w1"), (True, "board"))
        a.click("#sees-yes")
        a.until('document.getElementById("sees-the-team").getAttribute("aria-pressed") === "true"')
        self.assertEqual((self.tick("w1"), self.tick("w2")), ((None, None), (True, None)))
        self.until(lambda: self.seen_by_blake() == ["Interviews", "Made meanwhile", "Prices", "Web shop"], 20)
        self.assertFalse(a.run('return !!document.querySelector("#boardTabs .tablock")'))

    def shut(self, a, board="Hiring"):
        a.run("await window.board.whoSees.set({ area: %s, private: true })" % json.dumps(self.boards[board]))
        a.until('document.querySelector("#boardTabs .tablock")')

    def drag(self, a, card, board):
        """The card by its six dots onto the board's tab, with the mouse."""
        place = lambda selector: a.run('const r = document.querySelector(%s).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]' % json.dumps(selector))
        x, y = place('.stream[data-stream="%s"] .grip' % card)
        send = lambda kind, at, **more: a.browser.send("Input.dispatchMouseEvent", a.page, type=kind, x=at[0], y=at[1], **more)
        send("mouseMoved", (x, y))
        send("mousePressed", (x, y), button="left", buttons=1, clickCount=1)
        to = place('[id="tab-a:%s"]' % self.boards[board])
        for at in ((x + 5, y - 5), to, to):
            send("mouseMoved", at, button="left", buttons=1)
        send("mouseReleased", to, button="left", buttons=0, clickCount=1)

    def test_a_card_moves_by_drag(self):
        a = self.page()
        self.shut(a)
        a.click('[id="tab-*"]')
        # Onto the private board: no question, and it says so. Undo brings it back, and it stays private.
        self.drag(a, "w3", "Hiring")
        a.until('document.getElementById("movedText").textContent === "W3 moved to Hiring. It is private now."')
        self.assertEqual(self.tick("w3"), (True, "board"))
        a.click("#movedUndo")
        a.until('document.getElementById("movedText").textContent === "It is back, and stays private. Its lock makes it public."')
        self.assertEqual((self.alice.card("w3")["area"], self.tick("w3")), ("Web shop", (True, None)))
        # Away from it: the page asks. Cancel leaves the card where it is.
        self.drag(a, "w1", "Web shop")
        self.assertEqual(self.asked(a), ["Make W1 public?", "It is private, as its board was.", "Your team will see the cards on Web shop: Blake.", "1 card becomes visible: W1."])
        self.assertEqual(a.run('return [document.activeElement.textContent, [...document.querySelectorAll("#seesDo button")].map(b => b.textContent)]'), ["Keep it private", ["Keep it private", "Make it public", "Cancel"]])
        a.click("#sees-cancel")
        a.until("!" + ASKS)
        self.assertEqual(self.alice.card("w1")["area"], "Hiring")
        self.drag(a, "w1", "Web shop")
        a.until(ASKS)
        a.key("Enter")
        a.until('document.getElementById("movedText").textContent === "W1 moved to Web shop."')
        self.assertEqual((self.alice.card("w1")["area"], self.tick("w1")), ("Web shop", (True, None)))
        self.assertNotIn("Interviews", self.seen_by_blake())
        # One with the person's own tick moves without a question.
        self.drag(a, "w2", "Web shop")
        a.until('document.getElementById("movedText").textContent === "W2 moved to Web shop."')
        self.assertEqual(self.tick("w2"), (True, None))

    def test_a_card_moves_by_its_menu_in_the_split_view(self):
        a = self.page("split")
        self.shut(a)
        self.tab(a, "Hiring")
        a.click('#splitList [data-stream="w1"]')
        a.click("#actions-w1")
        a.press("Move to board...")
        a.run('const pick = document.getElementById("movearea-w1"); pick.value = "a:%s"; pick.dispatchEvent(new Event("change"))' % self.boards["Web shop"])
        a.click("#moveareago-w1")
        a.until(ASKS)
        a.click("#sees-open")
        self.until(lambda: self.alice.card("w1")["area"] == "Web shop", 10)
        self.assertEqual(self.tick("w1"), (None, None))
        self.until(lambda: "Interviews" in self.seen_by_blake(), 20)

    def test_a_private_board_removed_and_made_again_in_the_form(self):
        a = self.page()
        self.shut(a)
        self.panel(a, "Hiring")
        a.click('[id="areaclose-%s"]' % self.boards["Hiring"])
        a.click("#areachange-go")
        a.until('![...document.querySelectorAll("#boardTabs .tab")].some(t => t.textContent === "Hiring")')
        a.click("#newStream")
        a.click("#addArea")
        a.type("Hiring")
        a.click("#areaAdd")
        a.until('[...document.querySelectorAll("#boardTabs .tablock")].map(lock => lock.closest(".tab").textContent).join() === "Hiring"')

    def test_a_board_renamed_to_a_private_name_says_so_first(self):
        a = self.page()
        self.shut(a)
        a.run('await window.board.changeAreas({ action: "rename", id: "%s", name: "People" })' % self.boards["Hiring"])
        self.panel(a, "Web shop")
        a.click('[id="arearename-%s"]' % self.boards["Web shop"])
        a.run('document.querySelector("#placeDo input").value = ""')
        a.type("Hiring")
        a.until('document.getElementById("placeDo").textContent.includes("A private board had this name: this one is private then.")')
        a.click("#areachange-go")
        self.until(lambda: self.tick("w3") == (True, "board"))

    def test_the_file_that_cannot_be_read(self):
        a = self.page()
        self.shut(a)
        self.alice.stop()
        (self.alice.board_dir / "private_boards.json").write_text("{")
        self.alice.start()
        a.go()
        a.until('!document.getElementById("privateStopped").hidden')
        self.assertEqual(a.run('return document.querySelector("#privateStopped span").textContent'), "Which boards are private cannot be read, so no card goes to the team now. Private by their cards, or empty: Hiring. If that is right, go on.")
        self.panel(a, "Hiring")
        a.click("#sees-the-team")
        self.assertEqual(self.asked(a)[1:], ["First look at the line on top of the page: which boards are private could not be read."])
        self.assertEqual(a.run('return [...document.querySelectorAll("#seesDo button")].map(b => b.textContent)'), ["Cancel"])
        a.click("#sees-cancel")
        a.click("#placeShut")
        a.click("#privateGoOn")
        a.until('document.getElementById("privateStopped").hidden')
        self.until(lambda: self.alice.call("GET", "/api/team")[1]["link"]["sharing"] == "on")
        self.assertEqual(self.tick("w1"), (True, "board"))

    def test_a_new_board_and_a_new_card_on_it(self):
        a = self.page()
        self.shut(a)
        a.click("#newStream")
        a.click("#addArea")
        self.assertEqual(a.run('const box = document.getElementById("areaSees"); return [box.hidden, box.value, box.labels[0].textContent, [...box.options].map(o => o.textContent)]'), [False, "team", "Visibility", ["Public", "Private"]])
        # A name that a private board had stands on "Private", until the person chooses. Another one does not.
        a.type("hiring")
        self.assertEqual(a.run('return document.getElementById("areaSees").value'), "me")
        a.run('document.getElementById("areaName").value = ""')
        a.type("Budget")
        self.assertEqual(a.run('return document.getElementById("areaSees").value'), "team")
        a.run('const box = document.getElementById("areaSees"); box.value = "me"; box.dispatchEvent(new Event("change"))')
        a.click("#areaAdd")
        a.until('[...document.querySelectorAll("#boardTabs .tablock")].map(lock => lock.closest(".tab").textContent).join() === "Hiring,Budget"')
        a.click("#newStream")
        a.click("#addCard")
        box = 'const box = document.getElementById("nsPrivate"); return [box.checked, box.disabled, document.getElementById("nsPrivateWords").textContent]'
        self.assertEqual(a.run(box), [True, True, "Private, as this board is"])
        choose = 'const select = document.getElementById("nsArea"); select.value = [...select.options].find(o => o.textContent.startsWith(%r)).value; select.dispatchEvent(new Event("change"));'
        self.assertEqual(a.run(choose % "Web shop" + box), [False, False, "Private: only you see it"])
        a.click("#nsPrivate")
        a.run(choose % "Budget")
        self.assertEqual(a.run(choose % "Web shop" + box), [True, False, "Private: only you see it"])  # the person's own tick is not lost on the way
        a.click("#nsPrivate")
        a.run(choose % "Budget" + 'document.getElementById("nsTitle").value = "Next year"; document.getElementById("nsText").value = "Collect the numbers."')
        a.click("#nsSend")
        made = lambda: [doc["data"] for doc in self.alice.docs("streams").values() if doc["data"].get("title") == "Next year"]
        self.until(made)
        self.assertEqual([(card["area"], card["private"], card["privateBy"]) for card in made()], [("Budget", True, "board")])

    def test_a_backlog_card_taken_onto_a_private_board(self):
        a = self.page()
        self.shut(a)
        card = self.put()
        a.until("state.streams.concat(discCards()).some(s => s.disc && s.disc.id === %s)" % json.dumps(card))
        words = a.run("""const s = discCards().find(s => s.disc.id === %s), d = drafts["work:" + s.id] = { reply: "", title: "T", files: [], open: true, place: "a:%s" };
discWhole[s.disc.id] = { card: { summary: { version: 1, title: "T", blocks: [], by: { id: "blake", name: "Blake" }, at: new Date().toISOString() } } };
const box = toMyBoardForm(s).querySelector('[id^="workprivate-"]'); return [box.checked, box.disabled, box.parentElement.textContent]""" % (json.dumps(card), self.boards["Hiring"]))
        self.assertEqual(words, [True, True, " Private, as this board is"])

    def test_a_board_without_a_team_has_no_setting_and_keeps_it(self):
        a = self.page()
        self.shut(a)
        self.team(self.alice, "leave")
        a.until("!teamJoined()")
        self.assertEqual(a.run('return [!!document.querySelector("#boardTabs .tablock"), !!document.getElementById("lock-w1")]'), [False, False])
        self.panel(a, "Hiring")
        self.assertEqual(a.run('return document.getElementById("placeSees").children.length'), 0)
        self.assertEqual(self.tick("w1"), (True, "board"))

    @unittest.skipUnless(os.environ.get("RIVER_BOARD_PICTURES"), "makes pictures")
    def test_pictures(self):
        folder = Path(os.environ["RIVER_BOARD_PICTURES"])
        a = self.page()
        self.shut(a)
        for look in ("light", "dark"):
            a.dark(look == "dark")
            for width in (1280, 900, 400):
                a.size(width, 800)
                for view in ("stacked", "split"):
                    name = lambda what: folder / ("privateboards_%s_%s_%d_%s.png" % (what, view, width, look))
                    a.run("setView('%s')" % view)
                    self.tab(a, "Hiring")
                    a.run('expanded.w1 = true; render()')
                    a.picture(name("board"))
                    if view == "split" and width != 1280:
                        continue
                    self.panel(a, "Hiring")
                    a.picture(name("panel"))
                    a.click("#sees-the-team")
                    a.until(ASKS)
                    a.picture(name("question"))
                    a.click("#sees-cancel")
                    a.click("#placeShut")
        a.dark(False)
        a.size(1280, 800)
        a.run("setView('stacked')")
        a.click("#newStream")
        a.click("#addArea")
        a.picture(folder / "privateboards_newboard.png")
        a.key("Escape")
        a.click('[id="tab-*"]')
        self.drag(a, "w1", "Web shop")
        a.until(ASKS)
        a.picture(folder / "privateboards_move.png")
        a.click("#sees-cancel")
        self.alice.stop()
        (self.alice.board_dir / "private_boards.json").write_text("{")
        self.alice.start()
        for width, look in ((1280, "light"), (400, "dark")):
            a.dark(look == "dark")
            a.size(width, 800)
            a.go()
            a.until('!document.getElementById("privateStopped").hidden')
            a.picture(folder / ("privateboards_stopped_%d_%s.png" % (width, look)))


if __name__ == "__main__":
    unittest.main()
