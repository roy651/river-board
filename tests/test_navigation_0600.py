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
import unittest
from pathlib import Path

import test_board
import test_team3_page
from disc_people import PeopleCase, Person
from test_backlog_0590 import BacklogCase
from test_board import CHROME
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
        """A press on the link with this name."""
        self.click('([...document.querySelectorAll("%s .namelink")].find(a => a.textContent === "%s" && a.getClientRects().length))' % (within, name))

    def names(self, within="body"):
        return self.run('return [...document.querySelectorAll("%s .namelink")].map(a => a.textContent + " " + a.hash);' % within)

    def open_cards(self):
        """The cards that show open, in split view the one in the pane."""
        return self.run('return teamOn ? ["team " + teamView.tab] : splitShown() ? [chosenId] : [...document.querySelectorAll(".stream-head[aria-expanded=true]")].map(h => h.id.slice(5));')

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
        page.click("#logopen-t-t3")
        self.assertIn("w2", page.open_cards())

    def test_what_is_no_name_stays_text(self):
        none = ["work/W2", "W2-fix", "W2.md", "xW2", "W22", "W9-D1", "W2-D9", "https://example.com/W2", "shop.example.com/a#W2", "$W2", "W2_old", "fix-W2", "a@W2", "W2/notes", "`W2`", "W2.5", "docs\\W2", "W2…", "W2#3", "?card=W2"]
        some = {"(W2)": ["W2"], "W2's": ["W2"], "W2/W3": ["W2", "W3"], "W2-W3": ["W2", "W3"], "W2, W3.": ["W2", "W3"], "#W2": ["W2"], "“W2”": ["W2"], "W2-D1:": ["W2-D1"], "W2-1": ["W2-1"], "W3.1": ["W3.1"], "Bob's W2": ["W2"], "today's W2": ["W2"],
                "Alice's W2": [], "Nora's W2": [], "**Nora**'s W2": [], "Alice's W2 and W3": ["W3"], "Alice: W2 is done": [], "Done: W2": ["W2"], "W2–W3": ["W2", "W3"]}
        texts = [(text, []) for text in none] + list(some.items())
        blocks = [{"t": "p", "v": text} for text, _ in texts] + [{"t": "code", "v": "W2 in code"}, {"t": "note", "v": "W2 in a note"}, {"t": "p", "v": "see\n```\nW2\n```\nand"}]
        streams = [card("w1", 1, "running", blocks=blocks), card("w2", 2, "idle"), card("w3", 3, "idle"), card("w3-1", 3, "idle", sub=1)]
        page = Still(self, self.board(streams, [item("d1", "w2", kind="decision")]))
        page.press_card("w1")
        found = page.run('return [...document.querySelectorAll(".face .blocks > *")].map(row => [...row.querySelectorAll(".namelink")].map(a => a.textContent));')
        self.assertEqual(dict(zip([text for text, _ in texts], found)), dict(texts))
        self.assertEqual(found[len(texts):], [[], [], []])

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
        page.run('state.streams.find(s => s.id === "w2").team = { role: "track", track: { member: "alice", card: "a1", kind: "done" } }; render();')
        self.assertEqual(page.names('.stream[data-stream=\\"w2\\"]'), [])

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
        page.run('window.entry = Object.assign({}, entry, { here: true }); await showEntry("e1");')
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
            self.assertEqual((page.open_cards(), page.run("return [location.hash, stepAt.step - stepAt.first];")), ([opens], ["", 0]), hash)
        page.run('location.hash = "#W2";')
        page.wait(200)
        self.assertIn("w2", page.open_cards())
        page.run('location.hash = "#W99";')
        page.wait(100)
        self.assertEqual(page.run('return document.getElementById("err").textContent'), "No card W99 on this board.")
        # The typed address is an entry of its own: Back leads to the place before it.
        page.back()
        page.back()
        self.assertEqual(page.open_cards(), ["w6"])

    def test_a_copied_text_has_the_names_as_words(self):
        page = Still(self, self.cards())
        page.press_card("w4")
        page.run('expanded.w1 = true; render();')
        copied = page.run("""const at = [...document.querySelectorAll(".face p")].find(p => p.textContent.startsWith("Goes on")), range = document.createRange(), data = new DataTransfer(), found = [];
for (const node of [at, at.querySelector(".namelink").firstChild]) { range.selectNodeContents(node); getSelection().removeAllRanges(); getSelection().addRange(range);
  const ev = new ClipboardEvent("copy", { clipboardData: data, bubbles: true, cancelable: true }); at.dispatchEvent(ev); found.push([ev.defaultPrevented, data.getData("text/plain"), data.getData("text/html")]); }
return found;""")
        self.assertEqual([one[:2] for one in copied], [[True, "Goes on in W2 and W3-D1, also W5 and W6."], [True, "W2"]])
        self.assertNotIn("href", copied[0][2])

    def test_the_overview_names_asks_too(self):
        overview = {"id": "overview", "text": "- W4-D1 waits, (W2) moved, Alice's W12 too, W3-D9 is none.", "window": "today", "at": test_team3_page.utc_in(-3600), "by": "home", "cards": 3, "request": 1, "handled": 1}
        fixture = dict(self.cards(meta=[overview]), cards={"alice": [{"id": "a12", "label": "W12", "title": "Ship it", "state": "running"}]})
        page = Still(self, fixture, hash="#team/insights")
        page.until('document.querySelector("#overviewText .linkbtn")')
        self.assertEqual(page.run('return [...document.querySelectorAll("#overviewText .linkbtn")].map(b => b.textContent);'), ["W4-D1", "W2", "W12"])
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
                page.run('[...document.querySelectorAll(".namelink")].find(a => a.textContent === "W2").scrollIntoView({ block: "center" });')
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
        self.assertEqual((page.open_cards(), page.run("return stepAt.step - stepAt.first;")), ([], 0))
        page.back(1)
        page.wait(200)
        self.assertEqual(page.open_cards(), ["w1"])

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
        page.again()
        self.assertEqual(page.open_cards(), ["w3"])
        page.back()
        self.assertEqual(page.open_cards(), ["w2"])
        # The browser leaves the page, and comes back to another entry than the one it left.
        page.browser.send("Page.navigate", page.page, url="about:blank")
        entries = page.browser.send("Page.getNavigationHistory", page.page)
        page.browser.send("Page.navigateToHistoryEntry", page.page, entryId=entries["entries"][entries["currentIndex"] - 2]["id"])
        page.until("state.loaded >= COLLECTIONS.length && document.getElementById('streams').children.length")
        page.wait(300)
        self.assertEqual(page.open_cards(), ["w1"])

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
                    page.until('document.querySelectorAll("%s .namelink").length === 40' % ("#session-w1" if position == "session" else "#talk-w1"))
                    page.wait(300)
                    page.run('const e = document.querySelectorAll("%s .namelink")[20]; e.scrollIntoView({ block: "center" });' % ("#session-w1" if position == "session" else "#talk-w1"))
                    page.wait(150)
                    where = "return Math.round(document.querySelectorAll('%s .namelink')[20].getBoundingClientRect().top);" % ("#session-w1" if position == "session" else "#talk-w1")
                    left = page.run(where)
                    page.click('(document.querySelectorAll("%s .namelink")[20])' % ("#session-w1" if position == "session" else "#talk-w1"))
                    page.wait(600)
                    self.assertIn("w2", page.open_cards())
                    page.back()
                    page.wait(300)
                    self.assertAlmostEqual(page.run(where), left, delta=2)

    def test_going_back_before_a_jump_has_ended_ends_it(self):
        page = Still(self, self.cards())
        page.press_card("w1")
        page.run('expanded.w3 = true; tabs.w3 = "needs"; openFolds.add("closed-w3"); render();')  # so the ask is on the page before and after
        page.run('[...document.querySelectorAll(".namelink")].find(a => a.textContent === "W3-D1").scrollIntoView({ block: "center" });')
        page.wait(80)
        left = page.scrolled()
        page.run('[...document.querySelectorAll(".namelink")].find(a => a.textContent === "W3-D1").click(); await new Promise(done => setTimeout(done, 20)); history.back();')
        page.wait(1500)
        self.assertEqual((page.open_cards(), page.scrolled(), page.run("return document.querySelectorAll('.jumpmark').length;")), (["w3", "w1"], left, 0))

    def test_the_installed_app_has_an_arrow_while_there_is_a_step_back(self):
        for width in (1280, 400):
            with self.subTest(width):
                page = Still(self, self.cards(), width=width)
                shown = "const b = document.getElementById('stepBack'); return !b.hidden && b.getClientRects().length > 0;"
                page.press_card("w1")
                self.assertFalse(page.run(shown), "in a tab of the browser")
                page.run("Object.defineProperty(asApp, 'matches', { value: true }); drawStepBack();")
                self.assertTrue(page.run(shown))
                self.assertTrue(page.run("return document.documentElement.scrollWidth <= innerWidth;"))
                page.click("#stepBack")
                page.wait(150)
                self.assertEqual((page.open_cards(), page.run(shown)), ([], False))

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
                self.assertEqual(page.run(self.PENS), {}, "the open card has none")
                close()
                self.assertEqual(page.run(self.PENS), {"w3": "Unsent text"})
                page.run('tabs.w3 = "updates";')
                page.press_card("w3")
                page.wait(500)
                self.assertTrue(page.run('const r = document.getElementById("reply-q2").getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight;'))
                page.run('const box = document.getElementById("reply-q2"); box.value = ""; box.dispatchEvent(new Event("input", { bubbles: true }));')
                close()
                self.assertEqual(page.run(self.PENS), {}, "cleared")
                # A file, and the box of the card.
                page.run('drafts["ask:w4"] = { reply: "", files: [{ id: "a.png", name: "a.png", type: "image/png", size: 9 }] }; render();')
                self.assertEqual(page.run(self.PENS), {"w4": "Unsent text"})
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
                self.assertEqual(page.run(self.PENS), {"w1": "Unsent text"})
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
                self.assertEqual(page.run(self.PENS), {"w2": "Unsent text"})

    def test_what_can_be_sent_no_more_and_what_was_not_changed_show_none(self):
        items = [item("q1", "w1", kind="decision", status="closed"), item("q2", "w2", kind="decision", status="answered", reply="Left"), item("q3", "w3", kind="decision", options=["Left"]), item("q4", "w4", kind="decision", status="answered", reply="Left")]
        page = Still(self, self.board([card("w%d" % n, n, "you") for n in range(1, 6)], items))
        page.run("""drafts.q1 = { reply: "Too late", choice: "", files: [] };                                 // the ask is closed
editing.add("q2"); drafts.q2 = { reply: "Left", choice: "", files: [] };                                     // opened to be changed, and as it went out
editing.add("q4"); drafts.q4 = { reply: "Right", choice: "", files: [] };
drafts.q3 = { reply: "", choice: "Left", files: [] };                                                        // a choice is no text
drafts["toteam:w5"] = { reply: "The card's own words", was: "The card's own words", title: "Card w5", wasTitle: "Card w5", files: [] };
render();""")
        self.assertEqual(page.run(self.PENS), {"w4": "Unsent text"})
        # A note that an ask holds, once its words differ from the agent's.
        page.run('drafts.q3.note = "As written"; drafts.q3.draft = JSON.stringify(["As written", null]); render();')
        self.assertEqual(page.run(self.PENS), {"w4": "Unsent text"})
        page.run('drafts.q3.note = "In my words"; render();')
        self.assertEqual(page.run(self.PENS), {"w3": "Unsent text", "w4": "Unsent text"})
        self.assertEqual(page.run('return unsentOn.get("w3");'), {"box": "note-q3", "tab": "needs", "panel": ""})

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
class TeamTest(BacklogCase, PeopleCase):
    """With a real hub and two boards."""

    def test_a_discussion_and_a_backlog_card(self):
        self.write(self.alice, "streams", "w1", op="set", no=1, title="Photos", state="running")
        talk, draft = self.opened(self.blake, text="W1 waits, Alice's W1 I mean."), self.put(self.blake, state="idea")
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
                # So are those of a summary that a colleague wrote.
                for mine, found in ((False, 0), (True, 1)):
                    page.run('const whole = discWhole["%s"]; whole.card.summary = Object.assign({}, whole.card.summary, { blocks: [{ t: "p", v: "W1 comes first" }], by: %s }); tabs["disc-%s"] = "updates"; render();'
                             % (talk, '{ id: myId(), name: "Alice" }' if mine else '{ id: "blake", name: "Blake" }', talk))
                    self.assertEqual(page.run('return document.querySelectorAll("#summary-disc-%s .namelink").length;' % talk), found)
                page.browser.send("Page.navigate", page.page, url="about:blank")


if __name__ == "__main__":
    unittest.main()
