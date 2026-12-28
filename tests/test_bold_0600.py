"""Tests of bold and code in the blocks of cards and asks (river-board 0.60.0): paragraphs, headings and lists read the marks of a chat
line, on the board's page and on the phone page. The whole pages in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_bold_0600.py
"""

import json
import unittest

import test_board
import test_mirror
from test_board import CHROME, NODE, page_function
from test_layout_0380 import card, probe_in_frame

# What was typed, and how it is drawn: `<b>` is bold, `<c>` code, `<p>` the chip of a path, `<a>` a link. A "<" in the text itself reads "{" here.
LINES = [
    ("**Now:** the shop opens", "<b>Now:</b> the shop opens"),
    ("Run `make shop` first", "Run <c>make shop</c> first"),
    ("a single ** stays", "a single ** stays"),
    ("**not closed", "**not closed"),
    ("2 ** 3 ** 4", "2 ** 3 ** 4"),
    ("f(**kwargs) and g(**opts)", "f(**kwargs) and g(**opts)"),
    ("src/**/a/**/shop.py", "src/**/a/**/shop.py"),
    ("src/**.md and lib/**.md", "src/**.md and lib/**.md"),
    ("not **/dist/** nor **/*.log", "not **/dist/** nor **/*.log"),
    ("{**/*.js,**/*.ts}", "{**/*.js,**/*.ts}"),
    ('"**/*.py","**/*.js"', '"**/*.py","**/*.js"'),
    ("globs: **/*.ts,**/*.tsx", "globs: **/*.ts,**/*.tsx"),
    ("**/*.py: **new** rule", "**/*.py: <b>new</b> rule"),
    ("Pass **kwargs on, then **Now:** run it", "Pass **kwargs on, then <b>Now:</b> run it"),
    ("**Now:** {**/*.js,**/*.ts} **then**", "<b>Now:</b> {**/*.js,**/*.ts} <b>then</b>"),
    ("**Now:** {**/a.js,**/b.ts} **then**", "<b>Now:</b> {**/a.js,**/b.ts} <b>then</b>"),
    ("**Only {**/a.js,**/b.ts} for now**", "<b>Only {**/a.js,**/b.ts} for now</b>"),
    ("**Folders src/** and lib/** are new**", "<b>Folders src/** and lib/** are new</b>"),
    ("src/** and {lib/**,**/test**/x.js}", "src/** and {lib/**,**/test**/x.js}"),
    ("**/*.js and more**", "**/*.js and more**"),
    ('"**/shop**" and **/a/b**/c**', '"**/shop**" and **/a/b**/c**'),
    ("**/shop.js, **/x and src/**", "**/shop.js, **/x and src/**"),
    ("**docs/** and **/tmp/a** are folders", "<b>docs/</b> and <b>/tmp/a</b> are folders"),
    ("**yes**/**no**", "<b>yes</b>/<b>no</b>"),
    ("**Note: f(**kwargs) is new**", "<b>Note: f(**kwargs) is new</b>"),
    ('{**a, **b} and {**a,**{"b": 1}}', '{**a, **b} and {**a,**{"b": 1}}'),
    ("**one **in** another**", "<b>one in another</b>"),
    ("**** and **,** and ***three***", "**** and **,** and *<b>three</b>*"),
    ("**All of src/**/shop.py** is new", "<b>All of src/**/shop.py</b> is new"),
    ("`**raw**` and **bold**", "<c>**raw**</c> and <b>bold</b>"),
    ("<b>typed</b> **x**", "{b}typed{/b} <b>x</b>"),
]
# No bold inside a web address, which the phone page shows as text.
ADDRESS = "https://shop.example/a.**b**.c"
# Only the board's own page makes links and chips.
PAGE_LINES = [
    ("**see docs/plan.md** and `docs/list.md`", "<b>see <p>docs/plan.md</p></b> and <p>docs/list.md</p>"),
    ("**https://shop.example/a** and [the list](https://shop.example/b)", "<b><a>https://shop.example/a</a></b> and <a>the list</a>"),
    (ADDRESS, "<a>" + ADDRESS + "</a>"),
    ("**see [the page](https://shop.example/A_(b))** now", "<b>see <a>the page</a></b> now"),
    ("[x](javascript:alert(1))", "[x](javascript:alert(1))"),
]
# Draws a node back into the notation above, without the buttons.
DRAWN = """
const drawn = (node) => [...node.childNodes].map(n => {
  if (n.nodeType === 3) return n.nodeValue.replace(/</g, "{").replace(/>/g, "}");
  if (n.matches("button, .pinbtn")) return "";
  if (n.matches(".pathchip")) return "<p>" + n.querySelector("code").textContent + "</p>";
  const name = { STRONG: "b", CODE: "c", A: "a" }[n.tagName];
  return name ? "<" + name + ">" + drawn(n) + "</" + name + ">" : drawn(n);
}).join("");
"""
RAW = "as **typed** and `so`"


# Lines of about 200,000 characters, each of one kind of mark, and the most a page may take for one, in ms. The reader of marks takes about a tenth of a
# second. One that looks through the rest of the line at each mark takes more than ten, also on a fast computer.
LONG = """
const long = ["**a ", "**", "**a** ", "`c` **a ", "(**/", "**/a,", "src/**/a ", "src/** ", "**a **b** ", "https://shop.example/**.", "[a](https://x/("].map(part => part.repeat(200000 / part.length) + "**");
const slowest = (draw) => Math.max(...long.map(line => { const start = process.hrtime.bigint(); draw(line); return Number(process.hrtime.bigint() - start) / 1e6; }));
"""
MOST_MS = 3000


def blocks_of(lines):
    texts = [text for text, _ in lines]
    return [{"t": "list", "v": texts}, {"t": "p", "v": texts[0]}, {"t": "h", "v": texts[0]}, {"t": "code", "v": RAW}, {"t": "note", "v": RAW}, {"t": "table", "head": [RAW], "rows": [[RAW]]}]


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class BoldOnTheBoardTest(unittest.TestCase):
    def probe(self, fixture, script):
        return probe_in_frame(self, 1280, fixture, DRAWN + script, ["--virtual-time-budget=20000"])

    def test_a_card_an_ask_and_a_closed_ask_draw_the_marks(self):
        lines = LINES + PAGE_LINES
        blocks = blocks_of(lines)
        items = [{"id": "open", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Which?", "status": "open", "options": ["A", "B"], "order": 1, "blocks": blocks},
                 {"id": "shut", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Before", "status": "closed", "choice": "A", "repliedAt": "2026-12-01T10:00:00Z", "order": 0, "blocks": blocks}]
        result = self.probe({"docs": {"streams": [card("w1", 1, "you", blocks=blocks)], "items": items}}, """
expanded.w1 = true; tabs.w1 = "updates"; render(); await wait(50);
const read = (box) => ({ list: [...box.querySelectorAll(":scope ul > li")].map(drawn), p: drawn([...box.querySelectorAll("p")].find(e => e.textContent)), h: drawn(box.querySelector("h4")),
  pre: [...box.querySelectorAll("pre")].map(e => e.textContent), cells: [...box.querySelectorAll("th, td")].map(drawn) });
const result = {}, face = byId("streams").querySelector(".face"), weight = (e) => Number(getComputedStyle(e).fontWeight);
result.card = read(face.querySelector(".blocks"));
result.weight = [weight(face.querySelector(".blocks strong")), weight(face.querySelector(".blocks li"))];
result.link = [...face.querySelectorAll(".blocks a")].map(a => [a.href, a.rel, a.title]).pop();
tabs.w1 = "needs"; render(); await wait(50);
result.ask = read(byId("src-w1-iopen").querySelector(".blocks"));
result.closed = read(askedFold(state.items.find(i => i.id === "shut"), "k"));
result.elsewhere = read(renderBlocks(state.streams[0].blocks));  // a colleague's card, a discussion, knowledge: blocks of no card here
// What one copies is what was typed.
Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (text) => { (result.copied = result.copied || []).push(text); } } });
for (const b of face.querySelectorAll(".blocks .codebox .copy")) b.click();
finish(result);
""")
        for place in ("card", "ask", "closed", "elsewhere"):
            with self.subTest(place):
                self.assertEqual(result[place]["list"], [shown for _, shown in lines])
                self.assertEqual((result[place]["p"], result[place]["h"]), (lines[0][1], lines[0][1]))
                self.assertEqual((result[place]["pre"], result[place]["cells"]), ([RAW, RAW], [RAW, RAW]))
        self.assertEqual(result["copied"], [RAW, RAW])
        self.assertGreater(*result["weight"])
        self.assertEqual(result["link"], ["https://shop.example/A_(b)", "noopener noreferrer", "https://shop.example/A_(b)"])

    def test_the_digests_line_keeps_its_links_to_cards_and_a_selection_pinned_from_bold_words_holds(self):
        blocks = [{"t": "p", "v": "Cold for a week: W2 The **old** plan, W3 Prices.", "cards": ["w2", "w3"]}, {"t": "p", "v": "**Now:** see [the list](https://shop.example/A_(b)) and `make` in src/**/a"}]
        result = self.probe({"docs": {"streams": [card("w1", 1, "idle", blocks=blocks), card("w2", 2, "idle"), card("w3", 3, "idle")]}}, """
const box = renderBlocks(state.streams.find(s => s.id === "w1").blocks), pin = (text) => pinSourceHolds(state.streams.find(s => s.id === "w1"), { from: "selection", block: 1, text });
finish({ line: drawn(box.children[0]), links: box.children[0].querySelectorAll("a, button").length, pins: ["Now: see the list and make in src/**/a", "**Now:** see [the list](https://shop.example/A_(b))", "Later: see"].map(pin) });
""")
        self.assertIn("<b>old</b>", result["line"])
        self.assertEqual(result["links"], 2)
        self.assertEqual(result["pins"], [True, True, False])

    def test_the_log_shows_the_words_without_their_marks(self):
        result = self.probe({"docs": {"streams": []}}, """
finish({ log: ["src/**/a/**/b.py is new. More", "**Now:** `it` runs. More", "{**/*.js,**/*.ts} changed. More", "f(**kwargs) runs. More"].map(firstSentence) });
""")
        self.assertEqual(result["log"], ["src/**/a/**/b.py is new.", "Now: it runs.", "{**/*.js,**/*.ts} changed.", "f(**kwargs) runs."])


@unittest.skipUnless(NODE, "needs node to run the pages' code")
class LongLineTest(unittest.TestCase):
    """On the real clock: in headless Chrome with virtual time the clock stands still while a script works."""

    code = test_board.PageCodeTest("structure_script")  # its helpers, which need no board

    def test_a_long_line_of_marks_stays_quick_on_the_board(self):
        ms = self.code.run_page_code(self.code.structure_script() + LONG + "console.log(JSON.stringify(slowest(line => inlineText(line, true))));")
        self.assertLess(ms, MOST_MS)

    def test_and_on_the_phone_page(self):
        page = test_mirror.PAGE.read_text()
        ms = self.code.run_page_code("\n".join(page_function(name, page) for name in ("marksOf", "addMarked")) + LONG + """
const node = () => ({ parts: [], append(...parts) { this.parts.push(...parts); } });
console.log(JSON.stringify(slowest(line => addMarked(node(), line))));""")
        self.assertLess(ms, MOST_MS)

    def test_both_pages_read_marks_with_the_same_function(self):
        phone = page_function("marksOf", test_mirror.PAGE.read_text())
        self.assertEqual(page_function("marksOf"), "\n".join(line[2:] for line in phone.split("\n")))


@unittest.skipUnless(CHROME, "needs Chrome to run the page")
class BoldOnThePhoneTest(unittest.TestCase):
    run_framed = test_mirror.CopyPageTest.run_framed

    def test_the_phone_page_draws_the_same_marks(self):
        lines = LINES + [(ADDRESS, ADDRESS)]
        blocks = blocks_of(lines)
        copy = {"copy": [{"id": "board", "data": {"title": "Shop", "order": ["c1"], "copiedAt": "2026-12-01T10:00:00Z"}}],
                "cards": [{"id": "c1", "data": {"label": "W1", "title": "Shop", "state": "you", "blocks": blocks, "asks": [{"ref": "i1", "title": "Which?", "options": ["A"], "blocks": blocks, "status": "open"}]}}], "replies": []}
        probe = "<script>(async () => { const tick = (ms) => new Promise(done => setTimeout(done, ms || 30));" + DRAWN + """
  window.fixture = FIXTURE; await tick(); feed("copy"); feed("cards"); await tick(); document.querySelector(".cardhead").click(); await tick();
  const lists = [...document.querySelectorAll(".cardbody ul:not(.replies)")].map(ul => [...ul.children].map(drawn));
  const out = { lists, heads: [...document.querySelectorAll(".cardbody h4")].map(drawn), pre: [...document.querySelectorAll(".cardbody pre")].map(e => e.textContent), cells: [...document.querySelectorAll("th, td")].map(drawn) };
  parent.postMessage(JSON.stringify(out), "*"); })().catch(e => parent.postMessage(JSON.stringify({ error: String(e.stack) }), "*"));</script>"""
        shown = self.run_framed(test_mirror.CopyPageTest.STAND_IN, probe.replace("FIXTURE", json.dumps(copy).replace("<", "\\u003c")), 390)
        self.assertNotIn("error", shown, shown.get("error"))
        self.assertEqual(shown["lists"], [[drawn for _, drawn in lines]] * 2)
        self.assertEqual(shown["heads"].count(LINES[0][1]), 2)
        self.assertEqual((shown["pre"], shown["cells"]), ([RAW] * 4, [RAW] * 4))


if __name__ == "__main__":
    unittest.main()
