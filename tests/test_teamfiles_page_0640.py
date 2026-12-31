"""Tests of files on notes on the page: real boards and a hub, their pages in one headless Chrome, driven with a real mouse. The ways through asking for a folder, setting it, showing where it
lies, sending a file, and what the other side sees while it cannot open it.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_teamfiles_page_0640.py
"""

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from disc_people import Person
from test_board import CHROME
from test_teamfiles_link_0640 import PDF, FilesCase
from test_watch import Browser
import board_teamfiles
from teamfiles_people import attach, files_for, make_place, only_stand_ins, opened, place, press, sync

ROWS = '[...document.querySelectorAll(".teamfile")].filter(e => e.getClientRects().length)'


class OnePerson(Person):
    """The page of a member, in the one browser of the test."""

    def __init__(self, case, member, name, width=1280, height=900):
        self.case, self.member, self.name, self.browser = case, member, name, case.browser
        self.browser.let_in(member.info["port"], member.info["token"])
        self.page = self.browser.open("about:blank")
        self.browser.send("Page.enable", self.page)
        self.size(width, height)
        only_stand_ins()
        self.go()

    def front(self):
        self.browser.send("Page.bringToFront", self.page)
        return self

    def says(self, words):
        self.until("document.body.innerText.includes(" + json.dumps(words) + ")")

    def choose_file(self, box, name, data=PDF):
        """What the browser's own window for choosing a file gives."""
        self.until("document.getElementById('attach-" + box + "')")
        self.run("const input = document.getElementById('attach-" + box + "'), files = new DataTransfer(); files.items.add(new File([new Uint8Array(" + json.dumps(list(data)) + ")], " + json.dumps(name) + ")); input.files = files.files; input.dispatchEvent(new Event('change'));")

    def write_to(self, card, who, words):
        """Opens the card, chooses the colleague for its box, and types."""
        self.until("state.streams.some(s => s.id === '%s')" % card)
        self.run("const s = state.streams.find(one => one.id === '%s'); openCard(s); chooseWho(boxOf(s), boxPeople(s, boxOf(s)).find(p => p.name === '%s')); render();" % (card, who))
        self.click("#ask-" + card)
        self.type(words)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageCase(FilesCase):
    def setUp(self):
        super().setUp()
        profile = Path(tempfile.mkdtemp(prefix="board-files-page-"))
        self.browser = Browser(profile)
        self.addCleanup(shutil.rmtree, profile, ignore_errors=True)
        self.addCleanup(self.browser.close)
        self.write(self.blake, "streams", "w21", no=21, title="New prices for spring", state="idle")

    def page(self, member, name, **how):
        return OnePerson(self, member, name, **how)

    def arrived_card(self, page, words):
        """Goes to the note with these words in the inbox."""
        page.front().until("state.items.some(i => i.askedBy === 'team' && JSON.stringify(i.blocks || []).includes(" + json.dumps(words) + "))")
        page.run("if (teamOn) showTeamPage(false); const item = state.items.find(i => i.askedBy === 'team' && JSON.stringify(i.blocks || []).includes(" + json.dumps(words) + ")); openCard(state.streams.find(s => s.id === item.stream));")


    def discussion(self, page, card):
        """Goes to the team's tab and opens this discussion there."""
        page.front().click('[id^="tab-t:"]')
        page.until('discCard("disc-%s")' % card)
        page.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
        page.click("#tab-talk-disc-" + card)


class StoryTest(PageCase):
    def test_from_no_folder_to_an_open_file(self):
        make_place(self.blake)
        shared = make_place(self.alice)
        b = self.page(self.blake, "blake")
        b.write_to("w21", "Alice", "Here are the new prices.")
        b.click("#clip-ask-w21")
        b.says("Your team has no folder for files yet")
        self.assertEqual(b.run("return document.querySelector('#attach-ask-w21')"), None)
        b.press("Ask Alice")
        b.says("You asked Alice for a folder at")

        # Alice gets the question, and the folder is set with the computer's own window.
        a = self.page(self.alice, "alice")
        self.arrived_card(a, "Can you set up a folder")
        (self.alice.home / "chosen").write_text(str(shared) + "\n")
        a.press("Set up the folder")
        a.press("Choose the folder...")
        a.says("Only you see this line.")
        a.click("#folderLink")
        a.type("https://box.example/s/team-files")
        a.press("Save")
        a.says("ready")
        sync(self.alice, self.blake)

        # Blake hears of it, shows where it lies, adds the file and sends it.
        b.front().says("Alice set up the folder")
        b.press("Add a file")
        b.says("River Board found it by itself.")
        self.assertIn(str(place(self.blake)), b.run("return document.querySelector('.tfplace').textContent"))
        b.press("Yes, this one")
        b.choose_file("ask-w21", "prices.pdf")
        b.says("Only Alice gets the note.")
        self.assertEqual(list(place(self.blake).rglob("*.pdf")), [])  # nothing goes there before Send
        b.click("#send-w21")
        self.until(lambda: list(place(self.blake).rglob("prices.pdf")))
        b.click("#tab-talk-w21")
        b.until(ROWS + ".some(e => e.textContent.includes('prices.pdf') && e.textContent.includes('Open'))")
        self.assertEqual(b.run("return document.getElementById('ask-w21').value"), "")

        # On her side it is not there yet, then it is, and it opens with her press alone.
        self.arrived_card(a, "Here are the new prices")
        a.says("Not on your computer yet.")
        sync(self.alice, self.blake)
        self.assertEqual(opened(self.alice), [])
        a.press("Look again")
        a.press("Open")
        self.until(lambda: opened(self.alice))
        self.assertEqual(opened(self.alice), [str(next(shared.rglob("prices.pdf")))])
        self.assertNotIn("sum ", a.run("return document.querySelector('.teamfiles').closest('.item').innerText"))

    def test_a_file_that_is_there_and_one_that_is_gone(self):
        self.shared(self.blake)
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), attach(self.alice, "list.zip", b"PK\x05\x06"), to=["blake"], text="Two files.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        sync(self.alice, self.blake)
        b = self.page(self.blake, "blake")
        self.arrived_card(b, "Two files.")
        b.until(ROWS + ".length >= 2 && document.body.innerText.includes('Open')")
        labels = b.run("return " + ROWS + ".slice(0, 2).map(e => [...e.querySelectorAll('button')].map(x => x.textContent))")
        self.assertEqual(labels[0], ["Open"])
        self.assertRegex(labels[1][0], "^Show ")
        # Somebody deletes it: it says so, and Blake asks for it.
        next(place(self.blake).rglob("prices.pdf")).unlink()
        b.press("Open")
        b.says("It is not in the folder any more.")
        b.press("Ask Alice for it")
        self.until(lambda: any("Can you send it again?" in line for line in self.lines()))


class UnmappedTest(PageCase):
    def test_what_a_file_shows_before_the_folder_is_shown(self):
        folder_id = self.shared()
        self.until(lambda: self.files(self.blake)["folder"])
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), to=["blake"], text="Here.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        b = self.page(self.blake, "blake")
        self.arrived_card(b, "Here.")
        b.says("You cannot open it yet.")
        self.assertFalse(b.run("return " + ROWS + ".some(e => [...e.querySelectorAll('button')].some(x => x.textContent === 'Open'))"))
        b.press("I do not have this folder")
        self.assertEqual(b.run("const a = document.querySelector('.tflink'); return [a.href, a.rel, a.target]"), ["https://box.example/s/team-files", "noopener noreferrer", "_blank"])
        # The wrong folder is refused, and the right one, chosen in the computer's window, counts.
        make_place(self.blake)
        (self.blake.home / "chosen").write_text(str(place(self.blake)))
        b.press("Choose the folder...")
        b.says("is not on this computer yet")
        sync(self.alice, self.blake)
        b.press("Choose the folder...")
        b.press("Yes, this one")
        b.press("Open")
        self.until(lambda: opened(self.blake))
        self.assertEqual(self.files(self.blake)["mapped"], [folder_id])


class DiscussionTest(PageCase):
    def test_a_file_in_a_discussion_and_a_copy_for_the_agent(self):
        self.shared(self.blake)
        list_of = lambda member: press(member, "/api/shared/list")
        self.until(lambda: list_of(self.alice)["can"] and list_of(self.blake)["can"])
        card = press(self.alice, "/api/shared/create", title="How do the orders go?", text="This month?", press="a" * 24)["card"]
        self.until(lambda: any(row["id"] == card and row["lines"] for row in list_of(self.blake)["cards"]))
        a = self.page(self.alice, "alice")
        self.discussion(a, card)
        a.click("#ask-disc-" + card)
        a.type("The orders are in this list.")
        a.choose_file("ask-disc-" + card, "orders.zip", b"PK\x05\x06")
        a.says("When you post, a copy goes into")
        a.press("Remove")
        a.until("!document.body.innerText.includes('orders.zip')")
        self.assertEqual(a.run("return document.getElementById('ask-disc-%s').value" % card), "The orders are in this list.")
        a.choose_file("ask-disc-" + card, "orders.zip", b"PK\x05\x06")
        a.says("When you post, a copy goes into")
        a.press("Post to the team")
        a.until(ROWS + ".some(e => /Show /.test(e.textContent))")
        self.until(lambda: list(place(self.alice).rglob("orders.zip")))
        sync(self.alice, self.blake)
        b = self.page(self.blake, "blake")
        self.discussion(b, card)
        b.until(ROWS + ".some(e => /Show /.test(e.textContent))")

        # A note with a file: the agent gets a copy with the tick, and the page says so before.
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), to=["blake"], text="The prices.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        self.until(lambda: list(place(self.alice).rglob("prices.pdf")))
        sync(self.alice, self.blake)
        self.arrived_card(b, "The prices.")
        b.press("Open", lambda: None)
        note = b.run("const s = state.streams.find(s => s.state === 'incoming'); chooseWho(boxOf(s), null); render(); return s.id")
        b.says("With Alice's note")
        b.click("#with-" + note + "-" + note)
        b.says("And a copy of prices.pdf")
        self.assertFalse(b.run("return document.querySelector('.withfile input').checked"))  # the file goes with its own tick alone
        b.click(".withfile input")
        b.says("does not hear where the folder lies.")
        b.click("#send-" + note)
        self.until(lambda: any(item.get("files") for item in self.docs(self.blake, "items").values()))


class RefusedOnThePageTest(PageCase):
    """The finding: run.sh on a note, Send pressed, and 2.5 seconds later nothing on the page said why it did not go."""

    def refused(self, page, box, send, words):
        """A script in this box says at once that it cannot go. After the press the reason stands beside the box, until something changes there."""
        line = "document.querySelector('#notebar-" + box + " .refusedline')"
        page.choose_file("ask-" + box, "run.sh", b"echo hello")
        page.until("[...document.querySelectorAll('.teamfile.wont')].some(e => e.textContent.includes('run.sh is a program, a script or a shortcut, and those cannot be sent.') && e.textContent.includes('Remove'))")
        self.assertFalse(page.run("return !!" + line))
        page.click(send)
        page.until(line)
        time.sleep(3)
        self.assertIn("Not sent: run.sh is a program", page.run("return " + line + ".textContent"))
        self.assertTrue(page.run("const at = " + line + ".getBoundingClientRect(); return at.height > 0 && at.top >= 0 && at.bottom <= innerHeight"))
        self.assertEqual(page.run("return document.getElementById('ask-" + box + "').value"), words)
        page.click("#ask-" + box)
        page.type(" More.")
        page.until("!" + line)
        page.press("Remove")
        page.until("!document.querySelector('.teamfile.wont')")

    def test_in_the_box_of_a_card_for_every_reason(self):
        self.shared(self.blake)
        b = self.page(self.blake, "blake")
        b.write_to("w21", "Alice", "Run this.")
        self.refused(b, "w21", "#send-w21", "Run this.")
        # The other reasons come from the server at the press.
        line = "(document.querySelector('#notebar-w21 .refusedline') || {}).textContent"
        for name, words in (("passwords.txt", "may hold a secret"), ("prices.pdf", "the folder is not on this computer now")):
            b.choose_file("ask-w21", name)
            b.until("[...document.querySelectorAll('#notebar-w21 .teamfile')].some(e => e.textContent.includes(" + json.dumps(name) + "))")
            if name == "prices.pdf":
                place(self.blake).rename(place(self.blake, "away"))
            b.click("#send-w21")
            b.until("(" + line + " || '').includes(" + json.dumps(words) + ")")
            time.sleep(3)
            self.assertIn(words, b.run("return " + line))
            b.press("Remove")
            b.until("!" + line)
        self.assertEqual(self.docs(self.alice, "items"), {})

    def test_in_an_answer_in_the_inbox(self):
        self.shared(self.blake)
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), to=["blake"], text="The prices.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        b = self.page(self.blake, "blake")
        self.arrived_card(b, "The prices.")
        note = b.run("return state.streams.find(s => s.state === 'incoming').id")
        b.click("#ask-" + note)
        b.type("Run this.")
        self.refused(b, note, "#send-" + note, "Run this.")

    def test_in_a_discussion(self):
        self.shared(self.blake)
        self.until(lambda: press(self.alice, "/api/shared/list")["can"] and press(self.blake, "/api/shared/list")["can"])
        card = press(self.alice, "/api/shared/create", title="How do the orders go?", text="This month?", press="a" * 24)["card"]
        self.until(lambda: any(row["id"] == card and row["lines"] for row in press(self.blake, "/api/shared/list")["cards"]))
        b = self.page(self.blake, "blake")
        self.discussion(b, card)
        b.click("#ask-disc-" + card)
        b.type("Run this.")
        self.refused(b, "disc-" + card, "#post-disc-" + card, "Run this.")


class RepairedTest(PageCase):
    def note_with(self, *files):
        """The note with these files on Blake's page, once they lie in both folders."""
        self.shared(self.blake)
        self.sends(self.alice, *[attach(self.alice, name, data) for name, data in files], to=["blake"], text="The prices.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        sync(self.alice, self.blake)
        b = self.page(self.blake, "blake")
        self.arrived_card(b, "The prices.")
        b.until(ROWS + ".length >= " + str(len(files)))
        return b

    def test_a_changed_file_stays_behind_and_the_note_goes_to_the_agent(self):
        b = self.note_with(("prices.pdf", PDF), ("orders.pdf", PDF + b"2"))
        next(place(self.blake).rglob("prices.pdf")).write_bytes(PDF + b" changed since")
        note = b.run("forgetLooks(); const s = state.streams.find(s => s.state === 'incoming'); chooseWho(boxOf(s), null); render(); return s.id")
        b.until("Object.values(fileLooks).some(look => look.changed)")
        b.click("#with-" + note + "-" + note)
        b.says("It was changed since it was sent.")
        self.assertEqual(b.run("return [...document.querySelectorAll('.withfile input')].map(tick => [tick.disabled, tick.checked])"), [[True, False], [False, False]])
        b.click(".withfile input:not(:disabled)")
        b.click("#send-" + note)
        self.until(lambda: any(item.get("files") for item in self.docs(self.blake, "items").values()))
        self.assertEqual([[file["name"] for file in item["files"]] for item in self.docs(self.blake, "items").values() if item.get("files")], [["orders.pdf"]])

    def test_a_file_that_is_no_plain_document_is_only_shown(self):
        b = self.note_with(("list.csv", b"a,=1+1"),)
        b.press("Open")
        b.says("It has cells that begin like a formula")
        labels = b.run("return [..." + ROWS + "[0].querySelectorAll('button')].map(x => x.textContent)")
        self.assertEqual(len(labels), 1)
        self.assertRegex(labels[0], "^Show ")
        self.assertEqual(opened(self.blake), [])

    def test_more_files_than_one_question_takes(self):
        b = self.note_with(("prices.pdf", PDF))
        lines = [board_teamfiles.pointer_line("team files", "2026-12", "n%d.pdf" % n, 5, self.files(self.blake)["folder"]["id"], "1" * 16) for n in range(305)]
        b.run("window.many = " + json.dumps(lines) + "; many.forEach(line => filesWanted.add(line)); lookAtFiles();")
        b.until("many.every(line => (fileLooks[line] || {}).state)")
        self.assertEqual(b.run("return [...new Set(many.map(line => fileLooks[line].state))]"), ["missing"])

    def test_a_long_copy_is_waited_for_and_its_file_stays_on_the_note(self):
        self.shared(self.blake)
        b = self.page(self.blake, "blake")
        b.write_to("w21", "Alice", "Here are the new prices.")
        b.choose_file("ask-w21", "prices.pdf")
        b.says("Only Alice gets the note.")
        # The answer never comes, as while a large file is copied.
        b.run("window.asked = []; const real = window.fetch; window.fetch = (path, how) => path === '/api/team/send' ? (asked.push({ limit: !!(how || {}).signal, body: JSON.parse(how.body) }), new Promise(() => {})) : real(path, how);")
        b.click("#send-w21")
        b.until("asked.length")
        sent = b.run("return asked[0]")
        self.assertEqual((sent["limit"], sent["body"]["filesFor"]), (False, files_for(self.blake)))
        # The page is loaded again: the words are in their box. The board says that the press still runs.
        b.run("keepDrafts()")
        b.go()
        b.until("state.streams.some(s => s.id === 'w21')")
        b.run("openCard(state.streams.find(one => one.id === 'w21')); const real = window.fetch; window.pressNow = { going: true, sent: false }; window.fetch = (path, how) => path === '/api/teamfiles/going' ? (window.pressAsked = JSON.parse(how.body).press, Promise.resolve(new Response(JSON.stringify(pressNow)))) : real(path, how);")
        b.says("Only Alice gets the note.")
        b.press("Remove")
        b.says("prices.pdf is already on its way, with your words.")
        self.assertEqual((b.run("return [pressAsked, drafts['ask:w21'].files.length]")), [sent["body"]["clientId"], 1])
        b.run("pressNow.going = false")
        b.press("Remove")
        b.until("!drafts['ask:w21'].files.length")


class SettingsTest(PageCase):
    def test_the_folder_changes_and_goes(self):
        self.shared(self.blake)
        new = make_place(self.alice, "web shop files")
        (self.alice.home / "chosen").write_text(str(new))
        a = self.page(self.alice, "alice")
        a.run("showTeamPage(true, 'settings')")
        a.press("Change...")
        a.press("Choose another folder..." if a.run("return [...document.querySelectorAll('button')].some(b => b.textContent === 'Choose another folder...')") else "Choose the folder...")
        a.says('Files sent before stay in "team files".')
        a.press("Change the folder")
        a.says("web shop files")
        self.until(lambda: self.files(self.alice)["folder"]["name"] == "web shop files")
        make_place(self.blake, "web shop files")
        sync(self.alice, self.blake, name="web shop files")
        b = self.page(self.blake, "blake")
        b.run("showTeamPage(true)")
        b.says('Alice changed the folder for files to "web shop files".')
        b.press("Choose my folder...")
        b.press("Yes, this one")
        self.until(lambda: len(self.files(self.blake)["mapped"]) == 2)
        b.until("!document.querySelector('.tfnotice')")
        self.assertEqual(b.run("showTeamPage(true, 'settings'); return [...document.querySelectorAll('#teamFolder button')].map(x => x.textContent)"), ["Choose another place..."])
        a.front().press("Remove folder...")
        a.press("Remove it")
        a.says('Alice removed "web shop files" on')
        self.assertTrue((new / "River Board folder.txt").exists())


if __name__ == "__main__":
    unittest.main()
