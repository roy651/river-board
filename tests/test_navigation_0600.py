"""Tests of the ways around the board of river-board 0.60.0, the whole page in headless Chrome at 1280 and 400 px, in the stacked and the split view, with a real mouse
and real keys: names of cards and asks as links, Back and Forward, and the pencil on a card that holds text that was not sent.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_navigation_0600.py
"""

import json
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import test_board
import test_team3_page
from disc_people import PeopleCase, Person
from test_backlog_0590 import BacklogCase
from test_board import CHROME, wait_until
from test_buttons_0590 import PressCase
from test_layout_0380 import card
from test_page_0430 import item, team_note

LONG = [{"t": "p", "v": "Paragraph %d of a long text." % n} for n in range(60)]
WIDTHS = (("stacked", 1280), ("split", 1280), ("stacked", 400))


def said(id, stream, text, who="claude", at="2026-12-05T10:00:00Z", **more):
    return dict({"id": id, "stream": stream, "who": who, "kind": "update", "at": at, "text": text}, **more)


class Still(Person):
    """The page from a file, with the board's store and server stood in for (test_team3_page.STUBS)."""

    def __init__(self, case, fixture, **size):
        page = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\n', "", test_board.PAGE.read_text())
        folder = Path(tempfile.mkdtemp(prefix="board-ways-"))
        case.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.file = folder / "page.html"
        self.file.write_text('<!doctype html><html lang="en"><head><meta charset="utf-8"><script>' + test_team3_page.STUBS.replace("__FIXTURE__", json.dumps(fixture)) + "</script>\n" + page + "</html>")
        self.hash = size.pop("hash", "")
        super().__init__(case, None, "The person", **size)

    def go(self, hash=None):
        self.browser.send("Page.navigate", self.page, url=self.file.as_uri() + (self.hash if hash is None else hash))
        self.until("state.loaded >= COLLECTIONS.length && document.getElementById('streams').children.length")
        self.wait(300)

    def wait(self, ms):
        self.run("await new Promise(done => setTimeout(done, %d));" % ms)

    def again(self):
        """Loads the page again, as the browser's button does."""
        self.run("window.isOld = true;")
        self.browser.send("Page.reload", self.page)
        self.until("!window.isOld && typeof state !== 'undefined' && state.loaded >= COLLECTIONS.length && document.getElementById('streams').children.length")
        self.wait(300)

    def back(self, steps=-1):
        at = self.run("return stepAt.step")
        self.run("history.go(%d);" % steps)
        self.until("stepAt.step !== %d" % at)
        self.wait(120)

    def view(self, view):
        self.run("setView('%s');" % view)

    def link(self, name, within="body"):
        """A press on the link with this name, once it is in view: only there the page makes one of it."""
        self.run('if (![...document.querySelectorAll("%s .namelink")].some(a => a.textContent === "%s")) { const one = namesWaiting.find(({ node }) => node.data.includes("%s") && node.parentElement.closest("%s") && node.parentElement.getClientRects().length); if (one) one.node.parentElement.scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 120)); }'
                 % (within, name, name, within))
        self.click('([...document.querySelectorAll("%s .namelink")].find(a => a.textContent === "%s" && a.getClientRects().length))' % (within, name))

    def names(self, within="body"):
        return self.run('return [...document.querySelectorAll("%s .namelink")].map(a => a.textContent + " " + a.hash);' % within)

    def open_cards(self):
        """The cards that show open, in split view the one in the pane."""
        return self.run('return teamOn ? ["team " + teamView.tab] : splitShown() ? [chosenId] : [...document.querySelectorAll(".stream-head[aria-expanded=true]")].map(h => h.id.slice(5));')

    def opens(self, card_id):
        """Waits until this card alone shows open: after a reload the page is there a moment before its card."""
        self.case.assertTrue(wait_until(lambda: self.open_cards() == [card_id], 15), (card_id, self.open_cards()))

    def scrolled(self):
        return self.run("return scrolledTo();")

    def top(self, card_id):
        return self.run("return Math.round(document.querySelector('.stream[data-stream=\"%s\"]').getBoundingClientRect().top);" % card_id)

    def press_card(self, card_id):
        self.click('#row-%s' % card_id if self.run("return splitShown();") else '#head-%s .stream-meta' % card_id)
        self.wait(80)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class WaysCase(unittest.TestCase):
    team = test_team3_page.PageChromeTest.team

    def board(self, streams, items=(), **docs):
        return {"docs": dict({"streams": list(streams), "items": list(items)}, **docs), "team": self.team(), "listening": {"sessions": ["home"], "home": "home"}}

    def cards(self, first=(), **docs):
        """Six cards, w1 with links in a long text, w5 in the archive, w6 in the backlog, and a settled ask on w3."""
        blocks = LONG[:30] + [{"t": "p", "v": "Goes on in W2 and W3-D1, also W5 and W6."}] + LONG[30:]
        streams = [card("w1", 1, "running", blocks=blocks, summary="After W4."), card("w2", 2, "running", blocks=LONG), card("w3", 3, "running", blocks=LONG), card("w4", 4, "running"),
                   card("w5", 5, "done", archived=True, blocks=LONG), card("w6", 6, "idle", archived=True, onIce="2026-12-01")]
        items = [item("q1", "w3", kind="decision", status="closed", reply="Left"), item("q2", "w3", kind="decision", n=2), item("q3", "w4", kind="decision")]
        return self.board(list(first) + streams, items, **docs)


class NamesTest(WaysCase):
    def test_a_name_is_a_link_wherever_the_page_draws_a_text(self):
        note = "Look at W2."
        streams = [dict(card("w1", 1, "running"), summary="After W2.", news="W3 is done", next="W2-D1, then W3", running="W3", blocks=[{"t": "p", "v": "One: W2."}, {"t": "list", "v": ["**W2** and W3"]}, {"t": "table", "head": ["W2"], "rows": [["W2-D1"]]}],
                        updatedAt="2026-12-09T10:00:00Z"), card("w2", 2, "idle"), card("w3", 3, "done", archived=True)]
        items = [item("q0", "w1", title="Does W3 wait?", blocks=[{"t": "p", "v": "It names W2-D1."}], status="closed", reply="No, W2 does", answer="Then W2-D1."), item("d1", "w2", kind="decision")]
        talk = [said("t1", "w1", note), said("t2", "w1", "As in W2-D1", who="you", kind="reply", item="q0"), said("t3", "w2", "Again W2 and W1")]
        page = Still(self, self.board(streams, items, talk=talk), width=1280, height=900)
        page.press_card("w1")
        page.until('document.querySelector("#tab-updates-w1[aria-selected=true]")')
        card_1 = '.stream[data-stream=\\"w1\\"]'
        self.assertEqual(page.names(card_1 + " .lead"), ["W3 #W3", "W2 #W2"])
        # The new line of the chat, Running, Next, and the card's blocks.
        self.assertEqual(page.names(card_1 + " .face"), ["W2 #W2", "W3 #W3", "W2-D1 #W2-D1", "W3 #W3", "W2 #W2", "W2 #W2", "W3 #W3", "W2 #W2", "W2-D1 #W2-D1"])
        page.click("#tab-needs-w1")
        page.click(".stream .face summary")
        self.assertEqual(page.names(card_1 + " .face"), ["W3 #W3", "W2-D1 #W2-D1", "W2 #W2", "W2-D1 #W2-D1"])
        page.click("#tab-talk-w1")
        self.assertEqual(sorted(set(page.names(card_1 + " .talk"))), ["W2 #W2", "W2-D1 #W2-D1", "W3 #W3"])
        # A card's own name leads nowhere, on the card and in its lines in the log.
        page.click("#logFold > summary")
        page.until('document.querySelector("#log .namelink")')
        self.assertEqual(sorted(page.names("#log")), ["W1 #W1", "W2 #W2", "W2-D1 #W2-D1"])
        # A line of the log still opens its own card, around the name.
        page.run('for (const day of document.querySelectorAll("#log details")) day.open = true;')
        page.click("#log-t-t3")
        self.assertIn("w2", page.open_cards())

    def test_what_is_no_name_stays_text(self):
        none = ["work/W2", "W2-fix", "W2.md", "xW2", "W22", "W9-D1", "W2-D9", "https://example.com/W2", "shop.example.com/a#W2", "$W2", "W2_old", "fix-W2", "a@W2", "W2/notes", "`W2`", "W2.5", "docs\\W2", "W2…", "W2#3", "?card=W2", "**W2**-fix", "**W2**.md", "work/**W2**", "W2:3", "- `W2`\n- `W2-D1` too", "**W2**-D1"]
        some = {"(W2)": ["W2"], "W2's": ["W2"], "W2/W3": ["W2", "W3"], "W2-W3": ["W2", "W3"], "W2, W3.": ["W2", "W3"], "#W2": ["W2"], "“W2”": ["W2"], "W2-D1:": ["W2-D1"], "W2-1": ["W2-1"], "W3.1": ["W3.1"], "Bob's W2": ["W2"], "today's W2": ["W2"],
                "Alice's W2": [], "Nora's W2": [], "**Nora**'s W2": [], "Alice's W2 and W3": [], "Alice's cards W2, W3": [], "Alice's W2. Then W3": ["W3"], "Alice: W2 after W3 is done": [], "Nora's W2 and W3": [], "Nora's cards W2, W3": [], "Done: W2": ["W2"],
                "It's W2-D1 that waits": ["W2-D1"], "That's W2": ["W2"], "What's W2?": ["W2"], "Let's W2": ["W2"], "Monday's W2": ["W2"], "Chrome's tab in W2": ["W2"], "Alice's W2, and Bob's W3": ["W3"], "**W2** and **see W3**": ["W2", "W3"], "W2–W3": ["W2", "W3"]}
        texts = [(text, []) for text in none] + list(some.items())
        blocks = [{"t": "p", "v": text} for text, _ in texts] + [{"t": "code", "v": "W2 in code"}, {"t": "note", "v": "W2 in a note"}, {"t": "p", "v": "see\n```\nW2\n```\nand"}]
        streams = [card("w1", 1, "running", blocks=blocks), card("w2", 2, "idle"), card("w3", 3, "idle"), card("w3-1", 3, "idle", sub=1)]
        page = Still(self, self.board(streams, [item("d1", "w2", kind="decision")], talk=[said("t1", "w1", "In a line `W2`, and\n- `W2-D1`\n- W3")]), height=3000)
        page.press_card("w1")
        found = page.run('return [...document.querySelectorAll(".face .blocks > *")].map(row => [...row.querySelectorAll(".namelink")].map(a => a.textContent));')
        self.assertEqual(dict(zip([text for text, _ in texts], found)), dict(texts))
        self.assertEqual(found[len(texts):], [[], [], []])
        page.click("#tab-talk-w1")
        page.wait(100)
        self.assertEqual(page.names("#talk-w1"), ["W3 #W3"])

    def test_a_colleagues_words_lead_to_no_card_of_the_persons(self):
        note, words = team_note("note-n1")
        words = dict(words, title="W2 and Bob's W2", blocks=[{"t": "p", "v": "My W2 waits for Bob's W3."}])
        talk = [said("t1", "w1", "W2 is ready, Bob's W3 is not", who="team", kind="note", by={"id": "alice", "name": "Alice"}), said("t2", "w1", "Mine is W2", who="you", kind="note", at="2026-12-06T10:00:00Z")]
        page = Still(self, self.board([note, card("w1", 1, "running", blocks=[{"t": "p", "v": "W2 of the backlog", "theirs": True}]), card("w2", 2, "idle"), card("w3", 3, "idle")], [words], talk=talk), height=1000)
        page.run('goToTab(null); expanded["note-n1"] = expanded.w1 = true; tabs["note-n1"] = "needs"; tabs.w1 = "talk"; render();')
        self.assertEqual(page.names("#src-note-n1-inote-n1"), ["W2 #W2", "W3 #W3"])
        self.assertEqual(page.names("#talk-w1"), ["W2 #W2", "W3 #W3"])
        page.run('tabs.w1 = "updates"; render();')
        self.assertEqual(page.names('.stream[data-stream=\\"w1\\"]'), [])
        self.assertEqual(page.run('document.getElementById("logFold").open = true; await new Promise(done => setTimeout(done, 50)); return [...document.querySelectorAll("#log .namelink")].map(a => a.textContent);'), ["W2", "W3"])
        # A pin of such a line, and a card that follows a colleague's.
        page.run('pinsOn = true; state.pins = [{ id: "p1", stream: "w1", from: "talk", talk: "t1", text: "W2 is ready, Bob\'s W3 is not", at: "2026-12-06T10:00:00Z" }]; tabs.w1 = "pins"; state.streams.find(s => s.id === "w2").summary = "After W3"; expanded.w2 = true; render();')
        self.assertEqual((page.names(".pin"), page.names('.stream[data-stream=\\"w2\\"]')), (["W3 #W3"], ["W3 #W3"]))
        # A pin whose line is gone, and one of the agent's words.
        page.run('state.pins[0].talk = "gone"; render();')
        self.assertEqual(page.names(".pin"), ["W3 #W3"])
        page.run('state.streams.find(s => s.id === "w2").team = { role: "track", track: { member: "alice", card: "a1", kind: "done" } }; render();')
        self.assertEqual(page.names('.stream[data-stream=\\"w2\\"]'), [])

    def test_a_card_from_a_note_has_links_in_the_agents_own_lines_alone(self):
        """The server writes the sender's words into the summary, the news and other fields of such a card, and says it nowhere."""
        note, words = team_note("note-n1", "running")
        note.update(summary="Alice's note: W2 waits for my W3", news="Alice marked it done at 10:00 UTC: W2 is merged", updatedAt="2026-12-09T10:00:00Z", blocks=[{"t": "h", "v": "Note from Alice"}, {"t": "p", "v": "W2 waits for my W3"}])
        sent = dict(card("w4", 4, "done"), team={"role": "sender", "to": [{"id": "alice", "name": "Alice"}], "status": {}}, summary="Alice marked it done at 10:00 UTC: W2 is merged")
        talk = [said("t1", "note-n1", "I look at W2 first"), said("t2", "note-n1", "Alice took W3 back", who="board"), said("t3", "note-n1", "Yes, W2", who="you", kind="note"), said("t4", "note-n1", "done", who="you", kind="click", item="note-n1")]
        page = Still(self, self.board([note, sent, card("w2", 2, "idle"), card("w3", 3, "idle")], [words], talk=talk), height=1400)
        page.run('goToTab(null); expanded["note-n1"] = expanded.w4 = true; render();')
        self.assertEqual(page.names('[data-stream=\\"w4\\"]'), [])
        self.assertEqual(page.names('.stream[data-stream=\\"note-n1\\"]'), ["W2 #W2"])
        page.run('tabs["note-n1"] = "talk"; chatOf("note-n1").first = "all"; render();')
        self.assertEqual(page.names("#talk-note-n1"), ["W2 #W2", "W2 #W2"])

    def test_the_digest_links_the_cards_its_lines_begin_with(self):
        blocks = [{"t": "p", "v": "On W2 it goes on, Alice's W3 waits.", "overview": True}, {"t": "h", "v": "Waiting on you (1)"}, {"t": "table", "head": ["Card", "Title", "Ask, age"], "rows": [["W2", "W3 from Alice", "W3-D1, 2 h"]]},
                  {"t": "h", "v": "Team (3)"}, {"t": "list", "v": ["W3 Follow-up to W2: due 2026-12-30", "Alice: W12 Follow-up to W3 is now running", "Dan: W2 Ship is now running"]}]
        streams = [dict(card("d", 5, "parked"), repeat={"every": "daily", "by": "server"}), dict(card("d-1", 5, "you", sub=1, parent="d", blocks=blocks), run={"at": "2026-12-09T09:00:00Z", "missed": 0}), card("w2", 2, "idle"), card("w3", 3, "idle"),
                   dict(card("n-1", 6, "you", sub=1, parent="n", blocks=[{"t": "p", "v": "The run after W2"}]), run={"at": "2026-12-09T09:00:00Z", "missed": 0})]
        page = Still(self, self.board(streams), height=1400)
        page.run('expanded["d-1"] = expanded["n-1"] = true; render();')
        self.assertEqual(page.names('.stream[data-stream=\\"d-1\\"]'), ["W2 #W2", "W2 #W2", "W3 #W3"])
        self.assertEqual(page.names('.stream[data-stream=\\"n-1\\"]'), ["W2 #W2"], "a run of a session's own")

    def test_only_the_names_in_view_become_links(self):
        """Thousands of lines can be open. Each drawing makes the page anew, so it links what shows, and the rest on the way there."""
        talk = [said("t%d" % n, "w1", "Line %d, after W2." % n, at="2026-12-%02dT%02d:%02d:00Z" % (10 + n // 1440, n // 60 % 24, n % 60)) for n in range(1500)]
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.board([card("w1", 1, "running"), card("w2", 2, "idle")], talk=talk), width=width)
                page.view(view)
                page.press_card("w1")
                shown = "const on = (e) => { const r = e.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; }; return [document.querySelectorAll('.newbox .namelink').length, [...document.querySelectorAll('.newbox li')].filter(li => on(li) && !li.querySelector('.namelink')).length, [...document.querySelectorAll('.newbox li')].filter(on).length > 5];"
                linked, plain, some = page.run(shown)
                self.assertTrue(0 < linked < 150, linked)
                self.assertEqual((plain, some), (0, True))
                tall = page.run("return document.querySelector('.newbox').getBoundingClientRect().height;")
                page.run("scrollCards(cardPane(), 20000); await new Promise(done => setTimeout(done, 100));")
                self.assertEqual(page.run(shown)[1:], [0, True])
                self.assertEqual(page.run("return document.querySelector('.newbox').getBoundingClientRect().height;"), tall, "a link takes the room of the words")

    def test_a_marked_text_stays_marked_and_a_link_keeps_the_focus_over_a_drawing(self):
        page = Still(self, self.cards())
        page.press_card("w1")
        page.run("""findNames(); const at = [...document.querySelectorAll(".face p")].find(p => p.textContent.startsWith("Goes on")); at.replaceChildren(at.textContent); getSelection().selectAllChildren(at); at.scrollIntoView({ block: "center" }); findNames(); linkNames();""")
        page.wait(100)
        self.assertEqual(page.run("return [getSelection().toString(), document.querySelectorAll('.face .namelink').length];"), ["Goes on in W2 and W3-D1, also W5 and W6.", 0])
        page.run("getSelection().removeAllRanges(); await new Promise(done => setTimeout(done, 100));")
        self.assertEqual(len(page.names(".face")), 4)
        page.run('[...document.querySelectorAll(".namelink")].find(a => a.textContent === "W5").focus({ preventScroll: true }); render();')
        self.assertEqual(page.run("return document.activeElement.textContent;"), "W5")

    def test_the_focus_goes_along_with_a_link(self):
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.cards(), width=width)
                page.view(view)
                for name, there in (("W2", "head-w2"), ("W3-D1", "src-w3-iq1")):
                    page.run('expanded.w1 = true; chooseCard("w1"); render(); [...document.querySelectorAll(".namelink")].find(a => a.textContent === "%s") || document.querySelector(".face p").scrollIntoView();' % name)
                    page.run('[...document.querySelectorAll(".face p")].find(p => p.textContent.startsWith("Goes on")).scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 100)); [...document.querySelectorAll(".namelink")].find(a => a.textContent === "%s").focus();' % name)
                    page.key("Enter")
                    page.wait(600)
                    page.run("render();")
                    self.assertEqual(page.run("const r = document.activeElement.getBoundingClientRect(); return [document.activeElement.id, r.bottom > 0 && r.top < innerHeight];"), [there, True])

    def test_a_press_opens_archived_settled_and_put_aside_ones(self):
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.cards(), width=width)
                page.view(view)
                for name, opens in (("W2", "w2"), ("W3-D1", "w3"), ("W5", "w5"), ("W6", "w6")):
                    page.run('expanded.w1 = true; chooseCard("w1"); render();')
                    page.link(name)
                    page.wait(700)
                    self.assertIn(opens, page.open_cards())
                    self.assertTrue(page.run("const r = document.getElementById('%s').getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight;" % ("src-w3-iq1" if name == "W3-D1" else "head-" + opens)), name)
                    if name == "W3-D1":
                        self.assertEqual(page.run('return [...document.querySelectorAll(".jumpmark")].map(e => e.id);'), ["src-w3-iq1"])

    def test_a_knowledge_item_names_cards_and_the_dialog_closes_with_the_press(self):
        page = Still(self, self.cards())
        page.run("""const entry = { name: "e1", kind: "decision", title: "Photos", description: "As in W2.", text: "Said on W3-D1.", tags: [], scope: "workspace", workspace: "shop", here: true, confirmed: true, hash: "h", copies: [], fromBy: "you", fromWorkspace: "shop" };
window.entry = entry; know = { entries: [entry], drafts: [], tags: [], rules: null, workspace: "shop" }; window.board.knowledge = async (name) => name ? { entry: window.entry, versions: [] } : know; window.board.keepKnowledge = async () => ({}); await showEntry("e1");""")
        self.assertEqual(page.names("#knowBody"), ["W2 #W2", "W3-D1 #W3-D1"])
        page.run('window.entry = Object.assign({}, entry, { here: false }); await showEntry("e1");')
        self.assertEqual(page.names("#knowBody"), [])
        for more in ('teamFrom: "Alice"', 'fromWords: "Alice"', 'fromWorkspace: "other"'):
            page.run('window.entry = Object.assign({}, entry, { here: true, teamFrom: "", fromWords: "", fromWorkspace: "shop", %s }); await showEntry("e1");' % more)
            self.assertEqual(page.names("#knowBody"), [], more)
        page.run('window.entry = Object.assign({}, entry, { here: true, teamFrom: "", fromWords: "", fromWorkspace: "shop" }); await showEntry("e1");')
        page.link("W2")
        page.wait(100)
        self.assertEqual((page.run("return knowDialog.open;"), page.open_cards()), (False, ["w2"]))
        # Back under an open dialog closes it, and what was typed in its form is kept.
        page.run('formOf(entry, entry);')
        page.click("#knowText")
        page.type("More words. ")
        page.back()
        self.assertEqual((page.run("return knowDialog.open;"), page.open_cards()), (False, []))
        page.run('formOf(entry, entry);')
        self.assertIn("More words.", page.run('return document.getElementById("knowText").value;'))

    def test_the_address_opens_a_card_and_an_ask_at_the_start_and_later(self):
        for hash, opens in (("#W2", "w2"), ("#w3-d1", "w3"), ("#W5", "w5"), ("#W6", "w6")):
            page = Still(self, self.cards(), hash=hash)
            self.assertEqual((page.open_cards(), page.run("return [location.hash, stepLine.length];")), ([opens], ["", 1]), hash)
        page.run('location.hash = "#W2";')
        page.wait(200)
        self.assertIn("w2", page.open_cards())
        page.run('location.hash = "#W99";')
        page.wait(100)
        self.assertEqual(page.run('return document.getElementById("err").textContent'), "No card W99 on this board.")
        # The typed address is an entry of its own: Back leads to the place before it, over the one that opened nothing.
        page.back()
        page.wait(200)
        self.assertEqual(page.open_cards(), ["w6"])

    def test_a_copied_text_has_the_names_as_words(self):
        page = Still(self, self.cards())
        page.press_card("w4")
        page.run('expanded.w1 = true; render(); [...document.querySelectorAll(".face p")].find(p => p.textContent.startsWith("Goes on")).scrollIntoView({ block: "center" });')
        page.wait(100)
        copied = page.run("""const at = [...document.querySelectorAll(".face p")].find(p => p.textContent.startsWith("Goes on")), range = document.createRange(), data = new DataTransfer(), found = [];
for (const node of [at, at.querySelector(".namelink").firstChild]) { range.selectNodeContents(node); getSelection().removeAllRanges(); getSelection().addRange(range);
  const ev = new ClipboardEvent("copy", { clipboardData: data, bubbles: true, cancelable: true }); at.dispatchEvent(ev); found.push([ev.defaultPrevented, data.getData("text/plain"), data.getData("text/html")]); }
return found;""")
        self.assertEqual([one[:2] for one in copied], [[True, "Goes on in W2 and W3-D1, also W5 and W6."], [True, "W2"]])
        self.assertNotIn("href", copied[0][2])
        # The words of a line in the log are buttons, and stay.
        page = Still(self, self.board([card("w1", 1, "running"), card("w2", 2, "idle")], talk=[said("t1", "w1", "See W2 now please"), said("t2", "w1", "No name here", at="2026-12-05T10:01:00Z")]))
        page.click("#logFold > summary")
        page.wait(100)
        page.run('for (const day of document.querySelectorAll("#log details")) day.open = true; await new Promise(done => setTimeout(done, 100));')
        html = page.run("""getSelection().selectAllChildren(document.getElementById("log")); const data = new DataTransfer(); document.getElementById("log").dispatchEvent(new ClipboardEvent("copy", { clipboardData: data, bubbles: true, cancelable: true }));
const box = document.createElement("div"); box.innerHTML = data.getData("text/html"); return [box.textContent, box.querySelectorAll("a").length];""")
        self.assertIn("See W2 now please", html[0])
        self.assertIn("No name here", html[0])
        self.assertEqual(html[1], 0)

    def test_the_overview_names_asks_too(self):
        overview = {"id": "overview", "text": "- W4-D1 waits, (W2) moved, W3-D9 is none. Alice's W12 and W2 too.", "window": "today", "at": test_team3_page.utc_in(-3600), "by": "home", "cards": 3, "request": 1, "handled": 1}
        fixture = dict(self.cards(meta=[overview]), cards={"alice": [{"id": "a12", "label": "W12", "title": "Ship it", "state": "running"}, {"id": "a2", "label": "W2", "title": "Test it", "state": "running"}]})
        page = Still(self, fixture, hash="#team/insights")
        page.until('document.querySelector("#overviewText .linkbtn")')
        self.assertEqual(page.run('return [...document.querySelectorAll("#overviewText .linkbtn")].map(b => b.textContent);'), ["W4-D1", "W2", "W12", "W2"])
        page.click('([...document.querySelectorAll("#overviewText .linkbtn")][3])')
        page.until('teamView.panel && teamView.panel.id === "a2"')
        page.back()
        page.press("W4-D1")
        page.wait(100)
        self.assertEqual(page.open_cards(), ["w4"])
        page.back()
        self.assertEqual(page.open_cards(), ["team insights"])
        page.press("W12")
        page.until('document.getElementById("teamCard")')
        page.back()
        self.assertEqual(page.run("return [teamOn, teamView.tab, teamView.panel, location.hash];"), [True, "insights", None, "#team/insights"])


class BackTest(WaysCase):
    def test_back_and_forward_go_through_the_places_with_their_scroll(self):
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.cards(), width=width)
                page.view(view)
                if view == "split":
                    page.press_card("w4")
                page.press_card("w1")
                page.run('[...document.querySelectorAll(".face p")].find(p => p.textContent.startsWith("Goes on")).scrollIntoView({ block: "center" });')
                page.wait(80)
                left = page.scrolled(), page.top("w1")
                page.link("W2")
                page.wait(700)
                self.assertIn("w2", page.open_cards())
                there = page.scrolled()
                page.back()
                self.assertEqual((page.open_cards(), page.scrolled(), page.top("w1")), (["w1"], *left))
                # The link that was pressed has the focus again.
                self.assertEqual(page.run("return document.activeElement.textContent;"), "W2")
                page.back(1)
                self.assertIn("w2", page.open_cards())
                self.assertAlmostEqual(page.scrolled(), there, delta=2)
                page.back(-2)
                self.assertEqual(page.open_cards(), ["w4"] if view == "split" else [])

    def test_a_menu_typing_and_a_drawing_leave_no_step(self):
        page = Still(self, self.cards())
        page.press_card("w4")
        at = page.run("return history.length;")
        page.run('tabs.w4 = "updates"; render();')
        page.click("#ask-w4")
        page.type("Some words")
        page.click("#actions-w4")
        page.key("Escape")
        page.click("#cog")
        page.click("#cog")
        page.run("render(); state.streams.find(s => s.id === 'w2').state = 'you'; render();")
        page.press_card("w4")  # closes it
        self.assertEqual(page.run("return history.length;"), at)

    def test_a_card_opened_and_closed_again_costs_no_press(self):
        page = Still(self, self.cards())
        page.press_card("w1")
        for _ in range(4):  # opens and closes it twice
            page.press_card("w4")
        self.assertEqual(page.open_cards(), ["w1"])
        page.back()
        page.wait(200)
        self.assertEqual((page.open_cards(), page.run("return stepLine.indexOf(stepAt.step);")), ([], 0))
        page.back(1)
        page.wait(200)
        self.assertEqual(page.open_cards(), ["w1"])

    def test_a_second_press_on_a_link_to_the_same_place_is_a_step_too(self):
        streams = [card("w1", 1, "running", blocks=[{"t": "p", "v": "First W2 and W1-D1."}] + LONG + [{"t": "p", "v": "Second W2."}] + LONG[:20]), card("w2", 2, "running", blocks=LONG)]
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.board(streams, [item("q1", "w1", kind="decision")], talk=[said("t1", "w1", "See W1-D1", at="2026-12-01T09:00:00Z")]), width=width)
                page.view(view)
                page.run('expanded.w1 = true; tabs.w1 = "updates"; chooseCard("w1"); render();')
                page.link("W2")
                page.wait(600)
                page.run('%s [...document.querySelectorAll(".face p")].find(p => p.textContent === "Second W2.").scrollIntoView({ block: "center" });' % ('selectCard("w1");' if view == "split" else ""))
                page.wait(150)
                left = page.scrolled()
                page.click('([...document.querySelectorAll(".face p")].find(p => p.textContent === "Second W2.").querySelector(".namelink"))')
                page.wait(1200)
                page.back()
                page.wait(150)
                self.assertEqual((page.open_cards()[0], page.scrolled()), ("w1", left))
                # The same ask from two tabs of its card.
                page.run('tabs.w1 = "updates"; render(); scrollCards(cardPane(), -9999);')
                page.link("W1-D1")
                page.wait(600)
                page.click("#tab-talk-w1")
                page.wait(300)
                page.link("W1-D1", "#talk-w1")
                page.wait(1200)
                page.back()
                self.assertEqual(page.run('return drawnTab.w1;'), "talk")

    def test_a_tab_the_search_an_ask_and_the_arrow_keys(self):
        fixture = self.cards()
        fixture["docs"]["meta"] = [{"id": "areas", "areas": [{"id": "x1", "name": "Lab", "session": "home"}]}]
        fixture["docs"]["streams"][3]["area"] = "Lab"
        page = Still(self, fixture)
        page.view("split")
        page.press_card("w1")
        tab = page.run('return [...document.querySelectorAll("#boardTabs [role=tab]")].find(t => t.textContent.startsWith("Lab")).id;')
        page.click('(document.getElementById("%s"))' % tab)
        page.wait(80)
        self.assertEqual(page.run("return [chosenTab() !== null, chosenId];"), [True, "w4"])
        page.back()
        self.assertEqual(page.run("return [chosenTab(), chosenId];"), [None, "w1"])
        # The search: Enter opens the ask, and Back shows the search again.
        page.click("#boardSearch")
        page.type("W3-D1")
        page.key("Enter")
        page.wait(500)
        self.assertEqual(page.run("return [chosenId, state.query];"), ["w3", ""])
        page.back()
        self.assertEqual(page.run("return state.query;"), "W3-D1")
        page.click("#boardSearch")
        page.key("Escape")
        page.key("Escape")
        # Down the list by keys is one step.
        page.press_card("w1")
        page.run('document.getElementById("row-w1").focus();')
        page.run("window.pushed = 0; const push = history.pushState.bind(history); history.pushState = (...entry) => { pushed++; push(...entry); };")
        for _ in range(3):
            page.key("ArrowDown")
        page.wait(50)
        self.assertEqual(page.run("return [pushed, chosenId];"), [1, "w4"])
        page.back()
        self.assertEqual(page.open_cards(), ["w1"])

    def test_back_keeps_what_was_typed_everywhere(self):
        page = Still(self, self.cards())
        for view in ("stacked", "split"):
            with self.subTest(view):
                page.view(view)
                page.press_card("w1") if "w1" not in page.open_cards() else None
                page.press_card("w4") if "w4" not in page.open_cards() else None
                page.run('tabs.w4 = "needs"; render();')
                page.click("#reply-q3")
                page.type("An answer")
                page.click("#ask-w4")
                page.type("A question")
                page.back()
                self.assertNotIn("w4", page.open_cards())
                self.assertEqual(page.run('return [drafts.q3.reply, drafts["ask:w4"].reply];'), ["An answer", "A question"])
                page.back(1)
                self.assertEqual(page.run('return [document.getElementById("reply-q3").value, document.getElementById("ask-w4").value];'), ["An answer", "A question"])
                page.run('drafts.q3.reply = drafts["ask:w4"].reply = ""; render();')

    def test_a_reload_keeps_the_steps(self):
        page = Still(self, self.cards())
        page.view("split")
        for name in ("w1", "w2", "w3"):
            page.press_card(name)
        page.wait(300)  # a slow machine hands the last press on a moment later
        page.again()
        page.opens("w3")
        page.back()
        page.opens("w2")
        # The browser leaves the page, and comes back to another entry than the one it left.
        page.browser.send("Page.navigate", page.page, url="about:blank")
        entries = page.browser.send("Page.getNavigationHistory", page.page)
        page.browser.send("Page.navigateToHistoryEntry", page.page, entryId=entries["entries"][entries["currentIndex"] - 2]["id"])
        page.until("state.loaded >= COLLECTIONS.length && document.getElementById('streams').children.length")
        page.opens("w1")

    def test_after_a_reload_back_opens_the_group_and_the_archive_of_its_card(self):
        fixture = dict(self.board([card("w1", 1, "running", blocks=[{"t": "p", "v": "W4, W5 and W2"}]), card("w2", 2, "running"), card("w4", 4, "idle"), card("w5", 5, "done", archived=True)]), folds=["sent", "following", "over", "idle"])
        page = Still(self, fixture)
        for name, id in (("W4", "w4"), ("W5", "w5")):
            with self.subTest(name):
                page.run("for (const s of state.streams) expanded[s.id] = false; expanded.w1 = true; render(); window.scrollTo(0, 0);")
                page.link(name)
                page.wait(600)
                page.run('document.getElementById("head-w1").scrollIntoView();')
                page.link("W2")
                page.wait(600)
                page.again()
                self.assertFalse(page.run('const e = document.getElementById("head-%s"); return !!e && e.checkVisibility({ contentVisibilityAuto: true }) && document.getElementById("archiveFold").open;' % id))
                page.back()
                self.assertTrue(page.run('const e = document.getElementById("head-%s"); return !!e && e.checkVisibility() && (!e.closest("details") || e.closest("details").open);' % id))

    def test_the_chats_positions_come_back_where_they_were_read(self):
        """Short with all lines shown, and Session, which draws its turns by itself."""
        talk = [said("t%d" % n, "w1", "Line %d.\nMore of it.\n\nSee W2." % n, at="2026-12-05T10:%02d:00Z" % n) for n in range(40)]
        page = Still(self, self.cards(talk=talk))
        page.run("""const turns = Array.from({ length: 40 }, (_, n) => ({ id: "s" + n, mark: "m", at: "2026-12-05T10:00:00Z", last: "2026-12-05T10:00:00Z", you: [], items: [], lines: [], steps: 0, entries: [{ kind: "text", text: "Turn " + n + ".\\n\\nMore of it.\\n\\nSee W2." }, { kind: "step", text: "git log W2" }] }));
window.board.session = async ({ only }) => only ? { why: "" } : { why: "", turns, more: false, whole: true, since: "" }; window.board.turns = async () => [];""")
        for view in ("stacked", "split"):
            for position in ("short", "session"):
                with self.subTest(view=view, position=position):
                    page.run('chatView = "%s"; chatOf("w1").first = "all"; tabs.w1 = "talk"; setView("%s"); if (splitShown()) { if (chosenId !== "w1") selectCard("w1"); } else { expanded.w1 = true; expanded.w2 = false; render(); }' % (position, view))
                    box = "#session-w1" if position == "session" else "#talk-w1"
                    entry = 'document.querySelectorAll("%s [data-lines]")[20]' % box
                    page.until('document.querySelectorAll("%s [data-lines]").length === 40' % box)
                    page.wait(300)
                    page.run(entry + '.scrollIntoView({ block: "center" });')
                    page.wait(150)
                    where = "return Math.round(%s.getBoundingClientRect().top);" % entry
                    left = page.run(where)
                    page.click('(%s.querySelector(".namelink"))' % entry)
                    page.wait(600)
                    self.assertIn("w2", page.open_cards())
                    page.back()
                    page.wait(300)
                    self.assertAlmostEqual(page.run(where), left, delta=2)

    def test_the_address_of_the_teams_tab_leads_there_each_time_and_back_from_there(self):
        note, words = team_note("note-n1")
        fixture = self.cards([note])
        fixture["docs"]["items"].append(words)
        page = Still(self, fixture, hash="#team")
        self.assertEqual(page.run("return [isTeamKey(chosenTab()), location.hash, stepLine.length];"), [True, "", 1])
        page.run("goToTab(null);")
        page.press_card("w4")
        for _ in range(2):  # the same address again
            page.run('location.hash = "#team"; await new Promise(done => setTimeout(done, 150));')
            self.assertEqual(page.run("return [isTeamKey(chosenTab()), location.hash];"), [True, ""])
            page.back()
            page.wait(100)
            self.assertEqual((page.run("return [chosenTab(), location.hash];"), page.open_cards()), ([None, ""], ["w4"]))

    def test_going_back_before_a_jump_has_ended_ends_it(self):
        page = Still(self, self.cards())
        page.press_card("w1")
        page.run('expanded.w3 = true; tabs.w3 = "needs"; openFolds.add("closed-w3"); render();')  # so the ask is on the page before and after
        page.run('[...document.querySelectorAll(".face p")].find(p => p.textContent.startsWith("Goes on")).scrollIntoView({ block: "center" });')
        page.wait(80)
        left = page.scrolled()
        page.run('[...document.querySelectorAll(".namelink")].find(a => a.textContent === "W3-D1").click(); await new Promise(done => setTimeout(done, 20)); history.back();')
        page.wait(1500)
        self.assertEqual((page.open_cards(), page.scrolled(), page.run("return document.querySelectorAll('.jumpmark').length;")), (["w3", "w1"], left, 0))

    def test_the_installed_app_has_an_arrow_while_there_is_a_step_back(self):
        for width in (1280, 400):
            with self.subTest(width):
                page = Still(self, self.cards(), width=width)
                shown = "const b = document.getElementById('stepBack'); return !b.hidden && !b.disabled && b.getClientRects().length > 0;"
                page.press_card("w1")
                self.assertFalse(page.run(shown), "in a tab of the browser")
                page.run("Object.defineProperty(asApp, 'matches', { value: true }); drawSteps();")
                self.assertTrue(page.run(shown))
                self.assertTrue(page.run("return document.documentElement.scrollWidth <= innerWidth;"))
                page.click("#stepBack")
                page.wait(150)
                self.assertEqual((page.open_cards(), page.run(shown)), ([], False))

    def test_the_arrow_shows_only_while_it_leads_somewhere(self):
        page = Still(self, self.cards())
        page.run("Object.defineProperty(asApp, 'matches', { value: true });")
        shown = "const b = document.getElementById('stepBack'); return !b.hidden && !b.disabled;"
        page.press_card("w4")
        self.assertTrue(page.run(shown))
        page.press_card("w4")
        page.wait(400)
        self.assertFalse(page.run(shown), "opened and closed again")
        page.press_card("w3")
        self.assertTrue(page.run(shown))
        page.click("#stepBack")
        page.wait(500)
        self.assertEqual((page.open_cards(), page.run(shown)), ([], False))
        # A browser keeps 50 entries: the arrow goes with the last of them.
        page.view("split")
        for n in range(60):
            page.run('selectCard("w%d");' % (n % 4 + 1))
        presses = 0
        while page.run(shown) and presses < 60:
            page.run('const at = stepAt.step; document.getElementById("stepBack").click(); for (let n = 0; n < 40 && stepAt.step === at; n++) await new Promise(done => setTimeout(done, 10)); drawSteps(); window.stuck = stepAt.step === at;')
            self.assertFalse(page.run("return stuck;"), presses)
            presses += 1
        self.assertGreater(presses, 40)
        self.assertFalse(page.run(shown))

    def test_the_teams_page_and_a_colleagues_card(self):
        page = Still(self, dict(self.cards(), cards={"alice": [{"id": "a12", "label": "W12", "title": "Ship it", "state": "running"}]}))
        page.press_card("w1")
        page.run("openTeamPage();")
        page.wait(100)
        page.run('openTeamCard("alice", "a12");')
        page.wait(100)
        page.run('chooseTeamTab("people");')
        page.back()
        self.assertEqual(page.run('return [teamView.tab, teamView.panel.id, !!document.getElementById("teamCard"), location.hash];'), ["cards", "a12", True, "#team/cards"])
        page.back()
        self.assertEqual(page.run("return [teamOn, teamView.panel];"), [True, None])
        page.back()
        self.assertEqual((page.open_cards(), page.run("return location.hash;")), (["w1"], ""))
        page.back(3)
        self.assertEqual(page.open_cards(), ["team people"])


class PencilTest(WaysCase):
    PENS = """return Object.fromEntries([...document.querySelectorAll(".wordspen")].filter(p => p.getClientRects().length).map(p => [(p.closest(".stream, .splitrow") || { dataset: {} }).dataset.stream, p.title]));"""

    def test_a_closed_card_with_text_shows_the_pencil_and_opens_there(self):
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.cards(), width=width)
                page.view(view)
                close = lambda: page.press_card("w1") if view == "split" else page.run('for (const s of state.streams) expanded[s.id] = false; render();')
                page.press_card("w3")
                page.click("#tab-needs-w3")
                page.click("#reply-q2")
                page.type("Not sent")
                self.assertEqual(page.run(self.PENS), {"w3": "Not sent yet"}, "the open card has it too")
                close()
                self.assertEqual(page.run(self.PENS), {"w3": "Not sent yet"})
                page.run('tabs.w3 = "updates";')
                page.press_card("w3")
                page.wait(500)
                self.assertTrue(page.run('const r = document.getElementById("reply-q2").getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight;'))
                page.run('const box = document.getElementById("reply-q2"); box.value = ""; box.dispatchEvent(new Event("input", { bubbles: true }));')
                close()
                self.assertEqual(page.run(self.PENS), {}, "cleared")
                # A file, and the box of the card.
                page.run('drafts["ask:w4"] = { reply: "", files: [{ id: "a.png", name: "a.png", type: "image/png", size: 9 }] }; render();')
                self.assertEqual(page.run(self.PENS), {"w4": "Not sent yet"})
                page.press_card("w4")
                self.assertTrue(page.run('return document.getElementById("ask-w4").getClientRects().length > 0;'))

    def test_the_forms_of_the_actions_count_once_something_was_typed(self):
        streams = [card("w1", 1, "done"), card("w2", 2, "idle"), card("w3", 3, "running")]
        for view in ("stacked", "split"):
            with self.subTest(view):
                page = Still(self, self.board(streams))
                page.run("window.board.reopen = async () => ({}); render();")
                page.view(view)
                close = lambda: page.press_card("w3") if view == "split" else page.run('for (const s of state.streams) expanded[s.id] = false; render();')
                page.press_card("w1")
                page.press("Actions")
                page.press("Open again...")
                self.assertEqual(page.run("return document.activeElement.id;"), "reopentext-w1")
                close()
                self.assertEqual(page.run(self.PENS), {})
                page.press_card("w1")
                page.press("Actions")
                page.press("Open again...")
                page.type("One more thing")
                close()
                page.wait(50)
                self.assertEqual(page.run(self.PENS), {"w1": "Not sent yet"})
                page.press_card("w1")
                page.until('document.getElementById("reopentext-w1")')
                self.assertEqual(page.run('return document.getElementById("reopentext-w1").value;'), "One more thing")
                page.press("Cancel")
                # Remind me, whose form stands over the card's box.
                page.press_card("w2")
                page.press("Actions")
                page.press("Remind me")
                close()
                self.assertEqual(page.run(self.PENS), {})
                page.press_card("w2")
                page.run('document.getElementById("remind-wait-w2").focus();')
                page.type("a run")
                close()
                self.assertEqual(page.run(self.PENS), {"w2": "Not sent yet"})

    def test_what_can_be_sent_no_more_and_what_was_not_changed_show_none(self):
        items = [item("q1", "w1", kind="decision", status="closed"), item("q2", "w2", kind="decision", status="answered", reply="Left"), item("q3", "w3", kind="decision", options=["Left"]), item("q4", "w4", kind="decision", status="answered", reply="Left")]
        page = Still(self, self.board([card("w%d" % n, n, "you") for n in range(1, 6)], items))
        page.run("""drafts.q1 = { reply: "Too late", choice: "", files: [] };                                 // the ask is closed
editing.add("q2"); drafts.q2 = { reply: "Left", choice: "", files: [] };                                     // opened to be changed, and as it went out
editing.add("q4"); drafts.q4 = { reply: "Right", choice: "", files: [] };
drafts.q3 = { reply: "", choice: "", files: [] };
drafts["toteam:w5"] = { reply: "The card's own words", was: "The card's own words", title: "Card w5", wasTitle: "Card w5", files: [] };
render();""")
        self.assertEqual(page.run(self.PENS), {"w4": "Not sent yet"})
        # A note that an ask holds, once its words differ from the agent's.
        page.run('drafts.q3.note = "As written"; drafts.q3.draft = JSON.stringify(["As written", null]); render();')
        self.assertEqual(page.run(self.PENS), {"w4": "Not sent yet"})
        page.run('drafts.q3.note = "In my words"; render();')
        self.assertEqual(page.run(self.PENS), {"w3": "Not sent yet", "w4": "Not sent yet"})
        self.assertEqual(page.run('return unsentOn.get("w3");'), {"box": "note-q3", "tab": "needs", "panel": ""})

    def test_a_send_that_failed_and_a_reload(self):
        page = Still(self, self.cards())
        page.run('drafts["ask:w4"] = { reply: "", files: [], notSent: [{ said: "x", press: "p", at: 1, shown: { reply: "Not out" }, fromBox: { reply: "Not out", choice: "", files: [] } }] }; render();')
        self.assertEqual(page.run(self.PENS), {"w4": "Not sent yet"})
        # A title being changed and the text of Remind me are there after a reload, with their pencil.
        page.run('delete drafts["ask:w4"]; window.noteBoxesOff = true; reminding.w2 = { due: "", waitingOn: "a run", edit: false, was: JSON.stringify({ due: "", waitingOn: "", edit: false }) }; state.streams.find(s => s.id === "w2").state = "idle"; renaming.w4 = "Another title"; render();')
        self.assertEqual(page.run(self.PENS), {"w2": "Not sent yet", "w4": "Not sent yet"})
        page.again()
        self.assertEqual(page.run("return [reminding.w2.waitingOn, renaming.w4, document.getElementById('rename-w4').value];"), ["a run", "Another title", "Another title"])
        self.assertEqual(page.run(self.PENS), {"w2": "Not sent yet", "w4": "Not sent yet"})

    def test_a_narrow_list_shows_it_too(self):
        page = Still(self, self.cards())
        page.view("split")
        page.press_card("w1")
        page.run('drafts["ask:w4"] = { reply: "Words", files: [] }; render();')
        for wide in (56, 200, 320):
            page.run("setListWidth(%d);" % wide)
            page.wait(80)
            inside = page.run('const p = document.querySelector("#row-w4 .wordspen").getBoundingClientRect(), r = document.getElementById("row-w4").getBoundingClientRect(), n = document.querySelector("#row-w4 .wno").getBoundingClientRect(); return [p.left >= r.left && p.right <= r.right && p.top >= r.top && p.bottom <= r.bottom, p.right <= n.left + 1 || p.top >= n.bottom - 4 || p.left >= n.right - 1];')
            self.assertEqual(inside, [True, True], wide)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class DoorTest(PressCase):
    """With a real server, whose address gives a door that asks for the page's key and then puts the page in its place."""

    def test_the_address_and_the_steps_go_through_the_door(self):
        page = self.person()
        page.browser.send("Page.navigate", page.page, url="about:blank")
        page.go("#W2")
        page.until("expanded.w2 === true")
        self.assertEqual(page.run("return [location.hash, stepLine.length];"), ["", 1])
        page.click("#head-w1 .stream-meta")
        page.until("expanded.w1 === true")
        page.run("window.isOld = true;")
        page.browser.send("Page.reload", page.page)
        page.until("!window.isOld && state.loaded >= COLLECTIONS.length && expanded.w1 === true")
        self.assertEqual(page.run("return stepLine.length;"), 2)
        # An address with a key, pasted into the open page: the page loads again, and the key is in no entry.
        key = page.run('return localStorage.getItem("river-board-key");')
        page.run('window.isOld = true; location.hash = "#key=%s";' % key)
        page.until("!window.isOld && state.loaded >= COLLECTIONS.length && expanded.w1 === true")
        self.assertNotIn(key, json.dumps(page.browser.send("Page.getNavigationHistory", page.page)) + page.run("return JSON.stringify([history.state, Object.assign({}, sessionStorage)]);"))
        # Back goes on to the places before.
        for _ in range(2):
            at = page.run("const at = stepAt.step; history.back(); return at;")
            page.until("state.loaded >= COLLECTIONS.length && stepAt.step < %d" % at)
            time.sleep(0.3)
        self.assertEqual(page.run('return [...document.querySelectorAll(".stream-head[aria-expanded=true]")].map(h => h.id);'), ["head-w2"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class TeamTest(BacklogCase, PeopleCase):
    """With a real hub and two boards."""

    def test_a_discussion_and_a_backlog_card(self):
        self.write(self.alice, "streams", "w1", op="set", no=1, title="Photos", state="running")
        talk, draft = self.opened(self.blake, text="W1 waits, Alice's W1 I mean."), self.put(self.blake, state="idea")
        self.write(self.alice, "streams", "w2", op="set", no=2, title="Shoes", state="running", fromTeam={"id": "gone", "by": {"id": "blake", "name": "Blake"}, "at": "2026-12-09T10:00:00Z", "theirs": True, "text": [{"t": "p", "v": "After W1"}],
                                                                                                          "lines": [{"by": "Blake", "at": "2026-12-09T10:00:00Z", "text": "W1 is late"}]}, blocks=[{"t": "p", "v": "W1 comes before it"}])
        self.says(self.alice, talk, "Then W1 goes first")
        self.reaches(self.blake, talk, 2)
        self.reaches(self.alice, talk, 2)
        pens = 'return [...document.querySelectorAll(".wordspen")].filter(p => p.getClientRects().length).map(p => p.closest(".stream, .splitrow").dataset.stream).sort();'
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = self.page(self.alice, "Alice", width=width)
                page.run("setView('%s'); sessionStorage.removeItem('board-drafts');" % view)
                opens = lambda card: (page.click("#row-disc-%s" % card) if view == "split" else page.click("#head-disc-%s .stream-title" % card), page.until('document.getElementById("ask-disc-%s")' % card))
                shut = lambda card: page.run('expanded["disc-%s"] = false; if (splitShown()) selectCard("disc-%s"); render();' % (card, draft if card == talk else talk))
                # A card from the team backlog: its text and the lines of its chat there are a colleague's, the card's own words are not.
                page.run('goToTab(null); expanded.w2 = true; if (splitShown()) selectCard("w2"); openFolds.add("fromteam-w2"); openFolds.add("fromteamtext-w2"); render();')
                page.until('document.querySelector(".stream[data-stream=w2] .face .said")')
                page.run('document.querySelector(".stream[data-stream=w2] .face .said").scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 200));')
                self.assertEqual(page.run('return [...document.querySelectorAll(".stream[data-stream=w2] .namelink")].map(a => a.closest("p, .txt").textContent);'), ["W1 comes before it"])
                page.click('[id^="tab-t:"]')
                page.until('document.getElementById("%s-disc-%s")' % ("row" if view == "split" else "head", talk))
                for card in (draft, talk):
                    if page.run('return splitShown() && chosenId === "disc-%s"' % card):
                        shut(card)
                    opens(card)
                    page.run('drafts["ask:disc-%s"] = { reply: "Not posted", files: [] }; render();' % card)
                    shut(card)
                    self.assertEqual(page.run(pens), ["disc-" + card])
                    opens(card)
                    self.assertEqual(page.run('return document.getElementById("ask-disc-%s").value' % card), "Not posted")
                    page.run('drafts["ask:disc-%s"].reply = ""; render();' % card)
                # In a colleague's words only "Alice's W1" is hers, in her own words each.
                page.click("#tab-talk-disc-" + talk)
                page.until('document.querySelectorAll("#talk-disc-%s .namelink").length === 2' % talk)
                page.click("#talk-disc-%s .said:not(.team) .namelink" % talk)
                page.until('!isTeamKey(chosenTab()) && (splitShown() ? chosenId : expanded.w1 && "w1") === "w1"')
                page.run("history.back();")
                page.until('isTeamKey(chosenTab()) && document.getElementById("talk-disc-%s")' % talk)
                # The summary being changed counts for the pencil once it differs.
                for words, found in (("As it was", []), ("In other words", ["disc-" + talk])):
                    page.run('drafts["sum:disc-%s"] = { reply: "%s", was: "As it was", title: "T", wasTitle: "T", version: 1, open: true, files: [] };' % (talk, words))
                    shut(talk)
                    self.assertEqual(page.run(pens), found)
                page.run('delete drafts["sum:disc-%s"];' % talk)
                opens(talk)
                # The words of a colleague's suggestion are theirs, beside a summary of one's own.
                self.assertEqual(page.run("""const s = discCard("disc-%s"), whole = { card: { summary: { title: "T", version: 1, blocks: [{ t: "p", v: "W1 now" }] } } }, box = suggestionBox(s, whole, { id: "g", version: 1, title: "T", by: { id: "blake", name: "Blake" }, at: "2026-12-09T10:00:00Z", blocks: [{ t: "p", v: "W1 later" }] });
const place = wordsOf(document.createElement("div"), "own"); place.append(box); document.getElementById("streams").prepend(place); window.scrollTo(0, 0); findNames(); linkNames(); const found = [...box.querySelectorAll(".namelink")].map(a => a.closest(".pinrow, p").textContent); place.remove(); return found;""" % talk), ["W1 now"])
                # So are those of a summary that a colleague wrote.
                for mine, found in ((False, 0), (True, 1)):
                    page.run('const whole = discWhole["%s"]; whole.card.summary = Object.assign({}, whole.card.summary, { blocks: [{ t: "p", v: "W1 comes first" }], by: %s }); tabs["disc-%s"] = "updates"; render();'
                             % (talk, '{ id: myId(), name: "Alice" }' if mine else '{ id: "blake", name: "Blake" }', talk))
                    self.assertEqual(page.run('return document.querySelectorAll("#summary-disc-%s .namelink").length;' % talk), found)
                page.browser.send("Page.navigate", page.page, url="about:blank")


if __name__ == "__main__":
    unittest.main()
