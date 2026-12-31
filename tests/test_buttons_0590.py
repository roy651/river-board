"""Tests of the plain buttons' tint and of the paper clip that attaches files (0.59.0): which buttons have the ground, that its states stay apart, its
contrast in every palette, and attaching with the system's choice of files against a real server. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_buttons_0590.py
"""

import itertools
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import test_board
import test_usage
from disc_people import Person
from test_board import CHROME, SKILL, wait_until
from test_layout_0380 import card, probe_in_frame
from test_one_box_0560 import BoxCase
from test_page_0430 import item

PALETTES = ("slate", "paper", "ocean", "contrast")
START = SKILL / "start.html"
FILE_LIMIT = 25 * 1024 * 1024

# What a colour is on the screen, how far two are apart, and what a button looks like.
COLOURS = """
const pen = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true });
const rgb = (colour) => { pen.clearRect(0, 0, 1, 1); pen.fillStyle = colour; pen.fillRect(0, 0, 1, 1); return [...pen.getImageData(0, 0, 1, 1).data]; };
const bright = (colour) => { const [r, g, b] = rgb(colour).slice(0, 3).map(v => v / 255).map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const contrast = (one, other) => { const [low, high] = [bright(one), bright(other)].sort((a, b) => a - b); return (high + 0.05) / (low + 0.05); };
const token = (name) => { const probe = document.createElement("i"); probe.style.color = name.startsWith("--") ? "var(" + name + ")" : name; document.body.append(probe); const colour = getComputedStyle(probe).color; probe.remove(); return rgb(colour).join(); };
const style = (e) => getComputedStyle(e), ground = (e) => rgb(style(e).backgroundColor).join(), line = (e) => rgb(style(e).borderTopColor).join();
const look = (e) => [ground(e), line(e), style(e).color, style(e).boxShadow, style(e).opacity, style(e).outlineStyle].join(" / ");
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class TintTest(BoxCase):
    limit = test_usage.UsagePageTest.limit

    def fixture(self):
        return self.board([card("w1", 1, "you"), card("w2", 2, "running", blocks=[{"t": "code", "v": "make"}])], [item("q1", "w1", kind="decision", options=["Left", "Right"])])

    def test_each_plain_button_with_a_line_has_the_tint_and_none_without_one(self):
        script = COLOURS + """
expanded.w1 = expanded.w2 = true; setView("%s"); if (splitShown()) selectCard("w1"); render(); await wait(50);
byId("to-w1").click(); for (const id of ["menu", "addMenu", "newForm", "actionsmenu-w1"]) byId(id).hidden = false; document.querySelector("#streams").append(el("button", "knowrow", "An entry")); byId("doctorDialog").showModal(); await wait(100);
const tint = token("--button"), strong = token("--button-strong"), page = token("--bg"), wrong = [], seen = { plain: [], bare: [] };
for (const b of document.querySelectorAll("button, .attachbtn")) {
  if (!b.getClientRects().length || b.matches('.primary, [aria-pressed="true"], [aria-selected="true"], .tab, .groupband, .pill')) continue;
  const name = (b.matches(".attachbtn") ? b.querySelector("input") : b).id || b.className || b.textContent, lined = style(b).borderTopWidth !== "0px" && style(b).borderTopStyle !== "none";
  // A row that holds a whole card or entry is no button to look at: it has the page's ground, and the chosen card's its own.
  const wanted = b.matches('.splitrow[aria-current="true"]') ? [token("--accent-soft")] : b.matches(".splitrow, .knowrow") ? [page] : b.matches(".tobtn") ? [strong] : lined ? [tint] : ["0,0,0,0", page];
  seen[lined ? "plain" : "bare"].push(name);
  if (!wanted.includes(ground(b))) wrong.push([name, lined, ground(b)]);
}
const boxes = [...document.querySelectorAll("textarea, input.line")].filter(e => e.getClientRects().length);
finish({ wrong, seen, boxes: [boxes.length > 1, boxes.every(e => ground(e) === page)], frame: ground(byId("to-w1").parentElement) === tint, apart: new Set([page, tint, strong, token("--button-held")]).size });
"""
        for view in ("stacked", "split"):
            with self.subTest(view):
                result = self.probe(self.fixture(), script % view)
                self.assertEqual(result["wrong"], [])
                self.assertTrue({"cog", "newStream", "actions-w1", "attach-ask-w1", "attach-reply-q1", "opt", "nsCancel", "doctorClose", "to-w1", "newsOpen", "knowrow"} <= set(result["seen"]["plain"]), result["seen"])
                self.assertTrue({"addCard", "send-w1", "tochoice-1-w1"} <= set(result["seen"]["bare"]), result["seen"])
                self.assertEqual((result["boxes"], result["frame"], result["apart"]), ([True, True], True, 4))

    def test_the_usage_bar_and_the_compact_menu(self):
        """The bar's empty part stands apart from the tint of the strip around it, and the menu's two entries are buttons with a line."""
        usage = test_usage.UsagePageTest.usage(self, [self.limit("5h", 40)])
        result = self.probe(self.fixture(), COLOURS + """
window.board.usage = async () => (%s); loadMeters(); await wait(80); byId("usageOpen").click(); await wait(50); byId("compactOpen").click(); await wait(50);
const entries = [...document.querySelectorAll(".compact .popmenu > button")], strip = byId("usageOpen");
finish({ strip: ground(strip) === token("--button"), bar: ground(strip.querySelector(".usebar")) === token("--bg"), count: entries.length, tint: entries.every(b => ground(b) === token("--button")), line: entries.every(b => style(b).borderTopWidth === "1px" && line(b) === token("--button-line")) });
""" % json.dumps(usage))
        self.assertEqual([result[key] for key in ("strip", "bar", "tint", "line")], [True] * 4)
        self.assertGreaterEqual(result["count"], 1)

    def test_the_contrast_of_text_and_line_in_each_palette(self):
        """The text of a button that is only hovered or held counts too, and the quiet and the warning colours that stand on some of them."""
        result = self.probe(self.fixture(), COLOURS + """
const result = {}, root = document.documentElement;
const said = (name) => "rgba(" + token(name) + ")";
for (const palette of """ + json.dumps(PALETTES) + """) for (const theme of ["light", "dark"]) {
  if (palette === "slate") delete root.dataset.palette; else root.dataset.palette = palette;
  root.dataset.theme = theme;
  const text = {}; for (const on of ["--button", "--button-strong", "--button-held"]) for (const ink of ["--fg", "--muted"]) text[on + " " + ink] = contrast(said(on), said(ink));
  for (const ink of ["--warn", "--bad", "--accent"]) text["--button " + ink] = contrast(said("--button"), said(ink));
  text.deep = contrast(said("--button-deep"), said("--fg"));
  for (const [ink, more] of [["--accent-over", 9], ["--accent-held", 18]]) {
    text["primary " + ink] = contrast(said(ink), said("--bg"));
    text["chosen " + ink] = contrast(said("color-mix(in srgb, var(--accent) " + more + "%, var(--accent-soft))"), said(ink));
  }
  for (const pink of [12, 24, 32, 40]) text["teammate " + pink] = contrast(said("color-mix(in srgb, var(--pink) " + pink + "%, var(--bg))"), said("--fg"));
  result[palette + " " + theme] = { text, line: contrast(said("--button-line"), said("--bg")), chosen: contrast(said("--accent"), said("--bg")) };
}
finish({ result });
""")["result"]
        self.assertEqual(len(result), 8)
        for name, found in result.items():
            with self.subTest(name):
                self.assertEqual({where: value for where, value in found["text"].items() if value < 4.5}, {})
                self.assertGreaterEqual(found["line"], 3)
                self.assertGreaterEqual(found["chosen"], 3)

    def test_a_button_on_a_tinted_ground_stands_apart_from_it(self):
        """As in the answer of one's own agent on a discussion, which only the person sees."""
        result = self.probe(self.fixture(), COLOURS + """
const result = {}, root = document.documentElement, places = ["said mine", "said resume", "newbox", "updatedone"].map(name => { const place = el("div", name); place.append(el("button", null, "Put away")); document.body.append(place); return place; });
for (const palette of """ + json.dumps(PALETTES) + """) for (const theme of ["light", "dark"]) {
  if (palette === "slate") delete root.dataset.palette; else root.dataset.palette = palette;
  root.dataset.theme = theme;
  for (const place of places) { const b = place.firstChild, on = style(place).backgroundColor; result[[palette, theme, place.className]] = [contrast(style(b).backgroundColor, on), contrast(style(b).borderTopColor, on), contrast(style(b).backgroundColor, style(b).color)]; }
}
finish({ result });
""")["result"]
        self.assertEqual(len(result), 32)
        self.assertEqual({where: found for where, found in result.items() if found[0] < 1.08 or found[1] < 3 or found[2] < 4.5}, {})

    def test_the_start_page_has_the_same_rules(self):
        """Its colours are the board's (board_start.page), its rules its own."""
        rules = lambda text: [line for line in text.splitlines() if re.match(r"button(:hover|:where\()? ?", line) and ("--button" in line or line.startswith("button:hover"))]
        board, start = rules((SKILL / "board.html").read_text()), rules(START.read_text())
        self.assertEqual(len(start), 4)
        self.assertEqual(start, board)


class Own(Person):
    """The person's own board, without a team."""

    def go(self, hash=""):
        self.browser.send("Page.navigate", self.page, url="http://127.0.0.1:" + str(self.member.info["port"]) + "/" + hash)
        self.until("state.loaded >= 7 && state.canWrite && state.streams.length")


class PressCase(test_board.BoardTest):
    def person(self, **size):
        self.start_server()
        ask = {"stream": "w2", "kind": "decision", "askedBy": "claude", "title": "Which form?", "status": "open", "options": ["Left", "Right"], "order": 1}
        streams = [{"op": "set", "collection": "streams", "doc_id": name, "data": {"no": n, "title": "Card " + name, "state": state}} for n, (name, state) in enumerate((("w1", "running"), ("w2", "you")), 1)]
        status, answer = self.write(*streams, {"op": "set", "collection": "items", "doc_id": "q1", "data": ask})
        self.assertEqual(status, 200, answer)
        return Own(self, self, "The person", **size)

    def show(self, page, view, card_id):
        page.run('setView("%s"); if (splitShown()) selectCard("%s"); else if (!expanded["%s"]) { expanded["%s"] = true; render(); }' % ((view,) + (card_id,) * 3))
        page.until('document.getElementById("ask-%s")' % card_id)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class StatesTest(PressCase):
    def test_a_buttons_states_stay_apart_in_light_and_dark(self):
        """With a real mouse. The way a disabled one looks under the mouse is its own too."""
        page = self.person()
        self.show(page, "stacked", "w2")
        read = COLOURS + "const all = [...document.querySelectorAll('.opt')], b = all.find(e => e.textContent === 'Left'); return look(b);"
        rest = lambda: page.browser.send("Input.dispatchMouseEvent", page.page, type="mouseMoved", x=2, y=2)
        left = "([...document.querySelectorAll('.opt')].find(e => e.textContent === 'Left'))"
        for dark in (False, True):
            with self.subTest(dark=dark):
                page.dark(dark)
                rest()
                looks = {"plain": page.run(read)}
                held = []
                page.click(left, during=lambda: held.append(page.run(read)))
                looks["held"] = held[0]
                rest()
                looks["chosen"] = page.run("document.activeElement.blur(); " + read)
                page.click(left)  # no longer chosen, and the mouse is over it
                looks["hovered"] = page.run("document.activeElement.blur(); " + read)
                page.run(left[1:-1] + ".disabled = true;")
                looks["disabled"] = page.run(read)
                rest()
                page.run(left[1:-1] + ".disabled = false;")
                page.run("document.getElementById('cog').focus();")
                page.key("Tab", shift=True)
                page.key("Tab")
                looks["focused"] = page.run(COLOURS + "return look(document.activeElement);")
                for (one, first), (other, second) in itertools.combinations(looks.items(), 2):
                    self.assertNotEqual(first, second, one + " and " + other)
                # Not by the ground alone: in the light palettes the chosen one's is near the plain one's.
                self.assertIn("inset", looks["chosen"])
                self.assertEqual([name for name, found in looks.items() if "inset" in found], ["chosen"])

    TEAM = """const given = { link: { state: "connected", team: "Core", name: "Bob", memberId: "bob", sharing: "on", marks: {} }, members: [{ id: "alice", name: "Alice" }, { id: "bob", name: "Bob" }] }; window.board.team.info = async () => given; await loadTeam();"""  # by the page's own read: else its next one, after 15 seconds, looks like a change of team, and drops who was chosen

    def test_send_to_primary_and_chosen_buttons_have_all_their_states(self):
        """Plain, hovered and held down by the ground alone, each part of "Send to" on its own, also when the words go to a teammate, and a chosen option."""
        page = self.person()
        self.show(page, "stacked", "w2")
        page.until("teamKey !== undefined")  # the page's first read is over, which knows of no team
        page.run(self.TEAM)
        page.until("document.getElementById('to-w2')")
        page.click("([...document.querySelectorAll('.opt')].find(e => e.textContent === 'Right'))")
        send, inner = "document.getElementById('send-w2')", "document.getElementById('to-w2')"
        frame = send + ".parentElement"
        plain = "[...document.querySelectorAll('.opt')].find(e => e.textContent === 'Left')"
        kinds = {"plain": (plain, plain), "outer": (send, frame), "inner": (inner, inner), "primary": ("[...document.querySelectorAll('.item .primary')][0]",) * 2, "chosen": ("document.querySelector('.item .opt[aria-pressed=\"true\"]')",) * 2}
        rest = lambda: page.browser.send("Input.dispatchMouseEvent", page.page, type="mouseMoved", x=2, y=2)

        def looks(at, of):
            ground = lambda: page.run(COLOURS + "return [ground(%s), Math.min(contrast(style(%s).backgroundColor, style(%s).color), 9)];" % (of, of, of))
            rest()
            found = [ground()]
            x, y = page.run("const r = %s.getBoundingClientRect(); return [r.left + 9, r.top + r.height / 2];" % at)
            mouse = lambda kind, **more: page.browser.send("Input.dispatchMouseEvent", page.page, type=kind, x=x, y=y, **more)
            mouse("mouseMoved")
            found.append(ground())
            mouse("mousePressed", button="left", buttons=1, clickCount=1)
            found.append(ground())
            page.browser.send("Input.dispatchMouseEvent", page.page, type="mouseMoved", x=2, y=2, button="left", buttons=1)
            page.browser.send("Input.dispatchMouseEvent", page.page, type="mouseReleased", x=2, y=2, button="left", buttons=0, clickCount=1)
            return found

        with self.subTest("a disabled one keeps its ground"):
            page.run(plain + ".disabled = true;")
            self.assertEqual(len({ground for ground, _ in looks(plain, plain)}), 1)
            page.run(plain + ".disabled = false;")
        for whom, dark in itertools.product(("agent", "teammate"), (False, True)):
            page.dark(dark)
            if whom == "teammate":
                page.run("%s.click(); [...document.querySelectorAll('#tolist-w2 [role=option]')].find(b => b.textContent === 'Alice').click();" % inner)
                page.run("await loadTeam();")  # as every 15 seconds: who was chosen stays
                self.assertEqual(page.run("return %s.textContent" % inner), "Alice")
            for kind in kinds if whom == "agent" else ("outer", "inner"):
                with self.subTest(whom=whom, dark=dark, kind=kind):
                    found = looks(*kinds[kind])
                    self.assertEqual(len({ground for ground, _ in found}), 3, found)
                    self.assertGreaterEqual(min(contrast for _, contrast in found), 4.5, found)
            with self.subTest("the inner part goes along with the outer one, and not the other way", whom=whom, dark=dark):
                self.assertEqual(len({ground for ground, _ in looks(send, inner)}), 3)
                self.assertEqual(len({ground for ground, _ in looks(inner, frame)}), 1)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class AttachTest(PressCase):
    BOXES = {"ask-w1": ("w1", 'drafts["ask:w1"]'), "reply-q1": ("w2", "drafts.q1")}

    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp(prefix="board-files-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        for name, body in (("notes.txt", b"Two forms."), ("plan.pdf", b"%PDF-1.4 tiny"), ("huge.bin", bytes(FILE_LIMIT + 1)), ("film.bin", bytes(FILE_LIMIT + 1))):
            (self.folder / name).write_bytes(body)

    def choose(self, page, press, *names, meanwhile=""):
        """Opens the system's choice by `press`, and takes these files in it. Gives how many it lets take."""
        browser = page.browser
        browser.send("Page.setInterceptFileChooserDialog", page.page, enabled=True)
        opened = lambda: [e["params"] for e in browser.events if e["method"] == "Page.fileChooserOpened"]
        before = len(opened())
        press()
        self.assertTrue(wait_until(lambda: len(opened()) > before, 5), "no choice of files opened")
        if meanwhile:
            page.run(meanwhile)
        browser.send("DOM.setFileInputFiles", page.page, files=[str(self.folder / name) for name in names], backendNodeId=opened()[-1]["backendNodeId"])
        return opened()[-1]["mode"]

    def chips(self, page, box):
        return page.run('const root = document.getElementById("%s").closest(".notebar, .item, form"); return [...root.querySelectorAll(".pending > *")].map(e => e.innerText.replace(/\\s+/g, " ").trim());' % box)

    def test_files_chosen_with_the_button_go_the_way_of_pasted_ones(self):
        page = self.person()
        for view, box in itertools.product(("stacked", "split"), self.BOXES):
            with self.subTest(view=view, box=box):
                card_id, draft = self.BOXES[box]
                self.show(page, view, card_id)
                button = "#attach-" + box
                self.assertEqual(page.run('const b = document.querySelector("%s"); return [b.title, b.getAttribute("aria-label"), b.tagName, b.type];' % button), ["Attach files", "Attach files", "INPUT", "file"])
                # Two at once, while the card is drawn anew behind the choice.
                self.assertEqual(self.choose(page, lambda: page.click(button), "notes.txt", "plan.pdf", meanwhile="render();"), "selectMultiple")
                page.until(draft + ".files.length === 2 && !" + draft + ".uploading")
                self.assertEqual(self.chips(page, box), ["notes.txt 10 B ×", "plan.pdf 13 B ×"])
                # One too large says so, and nothing of it is kept.
                self.choose(page, lambda: page.click(button), "huge.bin")
                page.until(draft + ".fileNote")
                self.assertEqual(self.chips(page, box)[2:], ["huge.bin was not attached: a file may be at most 25 MB."])
                # Off again, and the same one twice more, by the keyboard: the second time is no change of the choice.
                page.click("(document.getElementById('%s').closest('.notebar, .item').querySelector('.pendingfile button'))" % box)
                page.until(draft + ".files.length === 1")
                for count in (2, 3):
                    self.choose(page, lambda: (page.run('document.querySelector("%s").focus();' % button), page.key("Enter")), "notes.txt")
                    page.until(draft + ".files.length === " + str(count) + " && !" + draft + ".uploading")
                self.assertEqual(page.run("return document.activeElement.id;"), "attach-" + box)
                self.assertEqual(self.chips(page, box), ["plan.pdf 13 B ×", "notes.txt 10 B ×", "notes.txt 10 B ×"])
                page.run(draft + ".files = []; " + draft + '.fileNote = ""; render();')
        kept = self.project / ".claude" / "board" / "attachments"
        self.assertEqual(sorted({file.stat().st_size for file in kept.iterdir()}), [10, 13])

    def test_each_refused_file_is_named_whatever_the_order_until_the_next_choice_or_send(self):
        page = self.person()
        large = lambda name: name + " was not attached: a file may be at most 25 MB."
        for box in self.BOXES:
            with self.subTest(box):
                card_id, draft = self.BOXES[box]
                self.show(page, "stacked", card_id)
                self.choose(page, lambda: page.click("#attach-" + box), "huge.bin", "notes.txt", "film.bin", "plan.pdf")
                page.until(draft + ".files.length === 2 && !" + draft + ".uploading")
                self.assertEqual(self.chips(page, box)[2:], [large("huge.bin"), large("film.bin")])
                page.run("render();")
                self.assertEqual(len(self.chips(page, box)), 4)
                self.choose(page, lambda: page.click("#attach-" + box), "film.bin")
                page.until(draft + ".fileNote && !" + draft + '.fileNote.includes("huge")')
                self.assertEqual(self.chips(page, box)[2:], [large("film.bin")])
                page.run('document.getElementById("%s").focus();' % box)
                page.type("Look")
                page.key("Enter")
                page.until("!(%s && (%s.fileNote || %s.files.length))" % ((draft.replace("drafts.q1", '(drafts.q1 || { files: [] })'),) * 3))
                self.assertEqual(page.run("return document.body.innerText.includes('was not attached');"), False)

    def test_files_for_an_ask_that_closed_meanwhile_are_named(self):
        page = self.person()
        self.show(page, "stacked", "w2")
        said = 'document.getElementById("movedText").textContent'

        def close():
            page.click("#attach-reply-q1")
            self.write({"op": "update", "collection": "items", "doc_id": "q1", "data": {"status": "closed"}})
            page.until('!document.getElementById("reply-q1")')
        self.choose(page, close, "notes.txt", "huge.bin")
        page.until(said + '.includes("closed")')
        self.assertEqual(page.run("return " + said), "This ask is closed, notes.txt and huge.bin were not attached.")
        self.assertFalse((self.project / ".claude" / "board" / "attachments").exists())

    def test_the_tab_key_goes_as_the_eye_does(self):
        """Box, paper clip, what sends: also in a narrow window."""
        page = self.person()
        for width in (400, 1280):
            page.size(width, 800)
            for box, after in (("ask-w1", "Send to Claude"), ("reply-q1", "Send to Claude"), ("nsText", "Send to Claude")):
                with self.subTest(width=width, box=box):
                    if box == "nsText":
                        page.run('document.getElementById("newForm").hidden = false;')
                    else:
                        self.show(page, "stacked", self.BOXES[box][0])
                    page.run('document.getElementById("%s").focus();' % box)
                    page.key("Tab")
                    clip = page.run("const r = document.activeElement.getBoundingClientRect(), b = document.getElementById('%s').getBoundingClientRect(); return [document.activeElement.id, r.left >= b.right, r.bottom <= b.bottom + 1];" % box)
                    page.key("Tab")
                    self.assertEqual((clip, page.run("return document.activeElement.textContent;")), (["attach-" + box, True, True], after))

    def test_the_answer_carries_them_and_the_form_of_a_new_card_takes_them_too(self):
        page = self.person()
        self.show(page, "stacked", "w2")
        self.choose(page, lambda: page.click("#attach-reply-q1"), "notes.txt", "plan.pdf")
        page.until("drafts.q1.files.length === 2 && !drafts.q1.uploading")
        page.click("([...document.querySelectorAll('.item .primary')].find(b => b.textContent === 'Send to Claude'))")
        stored = lambda: self.call("GET", "/api/docs/items/q1")[1]["data"]
        self.assertTrue(wait_until(lambda: stored().get("status") == "answered", 5), stored())
        self.assertEqual([(f["name"], f["size"]) for f in stored()["files"]], [("notes.txt", 10), ("plan.pdf", 13)])

        page.run('document.getElementById("newForm").hidden = false;')
        self.choose(page, lambda: page.click("#attach-nsText"), "notes.txt", "huge.bin")
        page.until("newStreamDraft.files.length === 1 && !newStreamDraft.uploading")
        self.assertEqual(self.chips(page, "nsText"), ["notes.txt 10 B ×", "huge.bin was not attached: a file may be at most 25 MB."])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PlaceTest(BoxCase):
    def test_a_box_for_a_teammate_has_no_paper_clip(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); const clip = () => !!byId("attach-ask-w1"), result = { agent: clip() }; choose("w1", "Alice"); result.person = clip(); choose("w1", "Everyone"); result.all = clip(); choose("w1", "Claude"); result.back = clip();
result.others = [...document.querySelectorAll(".attachbtn input")].map(b => b.id); finish(result);
""")
        self.assertEqual([result[name] for name in ("agent", "person", "all", "back")], [True, False, False, True])
        self.assertEqual(sorted(result["others"]), ["attach-ask-w1", "attach-nsText"])  # not on the form of a discussion

    def test_an_ask_of_an_agent_the_board_runs_takes_no_files(self):
        """Neither with the paper clip, nor pasted or dropped: its question has a box for words alone."""
        asks = [item("q1", "w1", kind="question", drive={"session": "home"}, options=["Red"]), item("q2", "w1", kind="question", options=["Red"])]
        result = self.look(self.board([card("w1", 1, "you")], asks), """
let taken = 0; window.board.attach = async (file) => { taken++; return { id: "a", name: file.name, type: "", size: 1 }; }; await open("w1"); const result = {};
for (const id of ["q1", "q2"]) {
  taken = 0;
  for (const [kind, place] of [["paste", "clipboardData"], ["drop", "dataTransfer"]]) { const event = new Event(kind, { bubbles: true, cancelable: true }); event[place] = { files: [new File(["x"], "b.txt")], getData: () => "" }; byId("reply-" + id).dispatchEvent(event); await wait(20); }
  result[id] = [!!byId("attach-reply-" + id), taken];
}
finish(result);
""")
        self.assertEqual((result["q1"], result["q2"]), ([False, 0], [True, 2]))

    def test_a_page_that_can_keep_no_files_has_none(self):
        result = self.look(self.board([card("w1", 1, "idle")]), 'delete window.board.attach; await open("w1"); finish({ clip: !!byId("attach-ask-w1"), box: !!box("w1") });')
        self.assertEqual((result["clip"], result["box"]), (False, True))

    def test_the_button_that_sends_and_actions_stay_on_one_line_in_a_narrow_window(self):
        """The paper clip stands beside the box there, also with a long name of an agent. Without it, for a teammate, the box has its whole line."""
        script = self.HELPERS + """
if ("%s") agentName = () => "Antigravity"; setView("%s"); if (splitShown()) selectCard("w1"); else await open("w1"); render(); await wait(50);
const at = (e) => e.getBoundingClientRect(), middle = (r) => Math.round(r.top + r.height / 2), send = () => at(go("w1").closest(".sendinto") || go("w1")), words = at(box("w1")), clip = at(byId("attach-ask-w1")), menu = at(byId("actions-w1"));
const result = { name: go("w1").parentElement.textContent, line: [middle(send()), middle(menu)], order: words.right <= clip.left && clip.bottom <= send().top && send().right <= menu.left, foot: Math.round(words.bottom - clip.bottom), wide: document.documentElement.scrollWidth - innerWidth, clip: [clip.width, clip.height] };
if (pick("w1")) { choose("w1", "Alice"); await wait(20); result.alone = [Math.round(at(box("w1")).right - clip.right), middle(send()) - middle(at(byId("actions-w1")))]; }
finish(result);
"""
        alone = dict(self.board([card("w1", 1, "idle")]), team={"link": {"state": "not joined"}, "members": []})
        for fixture, name, view in itertools.product((self.board([card("w1", 1, "idle")]), alone), ("", "long"), ("stacked", "split")):
            with self.subTest(team=fixture is not alone, name=name, view=view):
                result = probe_in_frame(self, 400, fixture, script % (name, view), ["--virtual-time-budget=20000"])
                self.assertEqual("Antigravity" in result["name"], bool(name), result["name"])
                self.assertLessEqual(abs(result["line"][0] - result["line"][1]), 6, result)
                self.assertEqual((result["order"], abs(result["foot"]) <= 1, result["wide"] <= 0), (True, True, True), result)
                self.assertGreaterEqual(min(result["clip"]), 40)  # for a finger
                if "alone" in result:
                    self.assertLessEqual(max(map(abs, result["alone"])), 1, result)

    ROOM = """
applySize(%d); if ("%s") agentName = () => "Antigravity"; setView("%s"); if (splitShown()) selectCard("w1"); else await open("w1"); render(); await wait(80);
const zoom = pageZoom(), at = (e) => { const r = e.getBoundingClientRect(); return { left: r.left / zoom, right: r.right / zoom, top: r.top / zoom, bottom: r.bottom / zoom }; }, middle = (r) => (r.top + r.bottom) / 2, result = {};
const measure = (name, words, clip, last, row) => { const [b, c, s, l, r] = [words, clip, ...last, row].map(at);
  result[name] = { room: Math.round(r.right - r.left), box: Math.round(b.right - b.left), clip: Math.round(c.right - c.left), beside: c.left >= b.right && Math.abs(c.bottom - b.bottom) <= 1, line: Math.abs(middle(s) - middle(l)) <= 6, inside: Math.max(b.right, c.right, s.right, l.right) <= r.right + 1 }; };
measure("card", box("w1"), byId("attach-ask-w1").parentElement, [go("w1").closest(".sendinto") || go("w1"), byId("actions-w1")], bar("w1").querySelector(".noterow"));
const ask = byId("reply-q1").closest(".item"); measure("ask", byId("reply-q1"), byId("attach-reply-q1").parentElement, [button(ask, go("w1").closest(".sendinto") ? go("w1").getAttribute("aria-label") : go("w1").textContent), button(ask, "Mark as done")], byId("reply-q1").parentElement);
finish(result);
"""

    def test_the_rows_go_by_their_own_width_at_each_size(self):
        """An ask with Mark done, and the card's box. The clip never takes a line from the buttons, and the box keeps room to write in."""
        team = self.board([card("w1", 1, "you")], [item("q1", "w1", kind="action", title="Look")])
        alone = dict(team, team={"link": {"state": "not joined"}, "members": []})
        for size, width, name, view, fixture in ((100, 400, "", "stacked", team), (100, 400, "", "split", alone), (100, 560, "", "stacked", alone), (100, 800, "long", "split", alone), (150, 521, "", "stacked", alone),
                                                 (150, 560, "", "stacked", team), (150, 560, "", "stacked", alone), (150, 600, "", "stacked", team), (150, 1280, "", "split", team), (100, 1280, "", "stacked", team)):
            with self.subTest(size=size, width=width, name=name, view=view, team=fixture is team):
                result = probe_in_frame(self, width, fixture, self.HELPERS + self.ROOM % (size, name, view), ["--virtual-time-budget=20000"])
                for row in ("card", "ask"):
                    found = result[row]
                    self.assertEqual((found["line"], found["inside"], found["beside"]), (found["room"] >= 209 or row == "card", True, found["room"] > 168 + found["clip"]), result)  # narrower, Mark done never fitted beside Send
        for width in (320, 360, 400):  # a phone with a large Size: the box has the whole line, the clip stands with the buttons
            with self.subTest(size=150, width=width):
                result = probe_in_frame(self, width, team, self.HELPERS + self.ROOM % (150, "", "stacked"), ["--virtual-time-budget=20000"])
                self.assertEqual([(result[row]["box"] >= result[row]["room"] - 1, result[row]["beside"]) for row in ("card", "ask")], [(True, False)] * 2, result)


if __name__ == "__main__":
    unittest.main()
