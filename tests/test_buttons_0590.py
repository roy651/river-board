"""Tests of the plain buttons' tint and of the paper clip that attaches files (0.59.0): which buttons have the ground, that its states stay apart, its
contrast in every palette, and attaching with the system's choice of files against a real server. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_buttons_0590.py
"""

import itertools
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import test_board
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
const token = (name) => { const probe = document.createElement("i"); probe.style.color = "var(" + name + ")"; document.body.append(probe); const colour = getComputedStyle(probe).color; probe.remove(); return rgb(colour).join(); };
const style = (e) => getComputedStyle(e), ground = (e) => rgb(style(e).backgroundColor).join(), line = (e) => rgb(style(e).borderTopColor).join();
const look = (e) => [ground(e), line(e), style(e).color, style(e).boxShadow, style(e).opacity, style(e).outlineStyle].join(" / ");
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class TintTest(BoxCase):
    def fixture(self):
        return self.board([card("w1", 1, "you"), card("w2", 2, "running", blocks=[{"t": "code", "v": "make"}])], [item("q1", "w1", kind="decision", options=["Left", "Right"])])

    def test_each_plain_button_with_a_line_has_the_tint_and_none_without_one(self):
        script = COLOURS + """
expanded.w1 = expanded.w2 = true; setView("%s"); if (splitShown()) selectCard("w1"); render(); await wait(50);
byId("to-w1").click(); for (const id of ["menu", "addMenu", "newForm", "actionsmenu-w1"]) byId(id).hidden = false; document.querySelector("#streams").append(el("button", "knowrow", "An entry")); byId("doctorDialog").showModal(); await wait(100);
const tint = token("--button"), strong = token("--button-strong"), page = token("--bg"), wrong = [], seen = { plain: [], bare: [] };
for (const b of document.querySelectorAll("button")) {
  if (!b.getClientRects().length || b.matches('.primary, [aria-pressed="true"], [aria-selected="true"], .tab, .groupband, .pill')) continue;
  const name = b.id || b.className || b.textContent, lined = style(b).borderTopWidth !== "0px" && style(b).borderTopStyle !== "none";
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


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class AttachTest(PressCase):
    BOXES = {"ask-w1": ("w1", 'drafts["ask:w1"]'), "reply-q1": ("w2", "drafts.q1")}

    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp(prefix="board-files-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        for name, body in (("notes.txt", b"Two forms."), ("plan.pdf", b"%PDF-1.4 tiny"), ("huge.bin", bytes(FILE_LIMIT + 1))):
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
                self.assertEqual(page.run('const b = document.querySelector("%s"); return [b.title, b.getAttribute("aria-label"), b.tagName, b.type];' % button), ["Attach files", "Attach files", "BUTTON", "button"])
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
result.others = [...document.querySelectorAll(".attachbtn")].map(b => b.id); finish(result);
""")
        self.assertEqual([result[name] for name in ("agent", "person", "all", "back")], [True, False, False, True])
        self.assertEqual(sorted(result["others"]), ["attach-ask-w1", "attach-nsText"])  # not on the form of a discussion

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


if __name__ == "__main__":
    unittest.main()
