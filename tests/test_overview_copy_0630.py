"""Tests of 0.63.0: Copy on the written overview, on Insights and on the morning digest's card: the text that is copied, and that the line for the person alone never goes along.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_overview_copy_0630.py
"""

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

import test_team3_page
from test_board import CHROME
from test_layout_0380 import card

import board_overview
import board_overview_turn

AT = "2026-12-31T07:30:00Z"
LINES = ["- **Web shop**: the calm look is chosen (W12, Avery's W3).", "Prices wait for Blake (Blake's W7.2 and W8-D3)", "",
         "* The tests (all 40) are green (W4).", "Release on Friday (with W5 if it is ready).", "Only for you: Avery has not answered since Monday (W9)"]
PLAIN = "Overview, 2026-12-31\n• Web shop: the calm look is chosen.\n• Prices wait for Blake\n• The tests (all 40) are green.\n• Release on Friday (with W5 if it is ready)."


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class CopyTest(unittest.TestCase):
    page_probe = test_team3_page.PageChromeTest.probe

    def probe(self, streams, script, meta=()):
        fixture = {"docs": {"streams": streams, "items": [], "meta": list(meta)}, "listening": {"sessions": ["home"], "home": "home"}}
        return self.page_probe(fixture, """zone = "UTC"; const copied = []; Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (text) => { copied.push(text); } } });
""" + script)

    def test_the_text_on_insights(self):
        result = self.probe([card("w1", 1, "idle")], """
const box = writtenOverview(); document.body.append(box); const b = box.querySelector("#overviewCopy-insights"), out = { hint: b.parentElement.parentElement.innerText }; b.click(); await wait(30); out.said = b.textContent; await wait(1700);
out.after = b.textContent; finish(Object.assign(out, { copied, shown: box.querySelector("#overviewText").textContent.includes("Only for you") }));""",
                            [{"id": "overview", "saved": {"today": {"text": "\n".join(LINES), "at": AT, "cards": 4}}}])
        self.assertEqual((result["copied"], result["said"], result["after"]), ([PLAIN], "Copied", "Copy"))
        self.assertEqual((result["hint"], result["shown"]), ("Copy\nWithout the line only for you", True))

    def test_the_text_on_the_digest(self):
        now = datetime(2026, 12, 31, 8, tzinfo=timezone.utc)
        blocks = board_overview.digest_blocks({"today": {"text": "\n".join(LINES), "at": AT, "cards": 4}}, now)
        streams = [card("rep", 20, "parked", repeat={"every": "day", "at": "07:30", "zone": "UTC"}), dict(card("dig", 20, "you", sub=1, parent="rep"), run={"at": AT}, blocks=blocks + [{"t": "list", "v": ["Another list (W1)"]}])]
        result = self.probe(streams, """
expanded.dig = true; tabs.dig = "updates"; render(); await wait(50); const all = [...document.querySelectorAll('[id^="overviewCopy-"]')]; all[0].click(); await wait(30); finish({ copied, n: all.length, hint: all[0].parentElement.parentElement.innerText });""")
        self.assertEqual((result["copied"], result["n"], result["hint"]), ([PLAIN], 1, "Copied\nWithout the line only for you"))

    def test_the_private_line_in_other_forms_and_none(self):
        cases = {"bold": ["One.", "- **Only for you:** answer Blake"], "heading": ["One.", "ONLY FOR YOU:", "- answer Blake", "- and Cara"], "none": ["One (W1).", "Two (W1)."], "empty": []}
        result = self.probe([card("w1", 1, "idle")], "const cases = " + json.dumps(cases) + ", start = performance.now(); overviewPlain(['(' + \"a's W1, \".repeat(3000) + 'x'], 0); finish({ of: Object.fromEntries(Object.entries(cases).map(([name, lines]) => [name, overviewPlain(lines, " + json.dumps(AT) + ")])), ms: performance.now() - start });")
        head = "Overview, 2026-12-31"
        self.assertEqual(result["of"], {"bold": {"text": head + "\n• One.", "hides": True}, "heading": {"text": head + "\n• One.", "hides": True},
                                        "none": {"text": head + "\n• One.\n• Two.", "hides": False}, "empty": {"text": head, "hides": False}})
        self.assertLess(result["ms"], 500)

    def of(self, cases):
        """{name: what is copied of these lines, without the title}, on the page of Alice Ann Lee."""
        result = self.probe([card("w1", 1, "idle")], "team = { link: { memberId: 'me' }, members: [{ id: 'me', name: 'Alice Ann Lee' }] }; finish(Object.fromEntries(Object.entries(" + json.dumps(cases)
                          + ").map(([name, lines]) => { const { text, hides } = overviewPlain(lines, 0); return [name, [text.split('\\n').slice(1), hides]]; })));")
        return {name: result[name] for name in cases}

    def test_near_wordings_numbers_and_signs_in_front(self):
        private = ["For you only: call Bob", "Only you: call Bob", "Just for you: call Bob", "For you alone: call Bob", "For you: call Bob", "1. Only for you: call Bob", "## Only for you", "> Only for you: call Bob", "(Only for you) call Bob",
                   "Private, only for you: call Bob", "Only for Alice: call Bob", "Only for Alice Ann Lee: call Bob", "Only  for   you: call Bob", "– Only for you: call Bob", "\U0001f512 Only for you: call Bob", "Shop moved. Only for you: call Bob",
                   "Shop moved (only for you: call Bob)", "**Only** for *you*: call Bob", "ONLY FOR YOU - call Bob", "Private: call Bob", "Only\u00a0for\u200b you: call Bob", "1. Shop moved. For you only, call Bob", "Call Bob, this is for you alone"]
        result = self.of({"n" + str(n): ["One.", line] for n, line in enumerate(private)})
        self.assertEqual([line for n, line in enumerate(private) if result["n" + str(n)] != [["• One."], True]], [])

    def test_what_goes_on_after_it_stays_out_and_other_bullets_do_not(self):
        result = self.of({"second line": ["One.", "Only for you: call Bob", "about the salary."], "in one": ["One.", "Only for you: call Bob\nabout the salary."], "blank": ["One.", "Only for you: call Bob", "", "about the salary."],
                          "bullets": ["- One.", "- Only for you: call Bob", "  about the salary.", "- Two."], "harmless": ["Blake waits for you.", "The shop is for your team.", "A private repository for Blake."]})
        self.assertEqual(result, {"second line": [["• One."], True], "in one": [["• One."], True], "blank": [["• One."], True], "bullets": [["• One.", "• Two."], True],
                                  "harmless": [["• Blake waits for you.", "• The shop is for your team.", "• A private repository for Blake."], False]})

    def test_labels_in_brackets_go_wherever_they_stand(self):
        cases = {"The shop (W12) waits for Blake (W7).": "The shop waits for Blake.", "(W12) The shop moved.": "The shop moved.", "It moved (W12, and W13).": "It moved.", "It moved (W12/W13), at last": "It moved, at last", "It moved (cards W12, W13)": "It moved",
                 "It moved [W12]": "It moved", "It moved (Mary Ann Smith's W12)": "It moved", "It moved (W1–W3)": "It moved", "It moved (W5 is next) (40)": "It moved (W5 is next) (40)", "W12 moved": "W12 moved"}
        self.assertEqual(self.of({line: [line] for line in cases}), {line: [["• " + plain], False] for line, plain in cases.items()})

    def test_whoever_writes_the_overview_is_told_the_words(self):
        skills = [Path(board_overview.__file__).parent / "SKILL.md"] + sorted(Path(board_overview.__file__).resolve().parents[2].glob("*/skills/*/SKILL.md"))
        self.assertEqual(len(skills), 4)
        self.assertIn("the last, which begins with exactly these words: Only for you:", board_overview_turn.ROLE)
        for skill in skills:
            self.assertIn('the last, which begins with exactly "Only for you:"', " ".join(skill.read_text(encoding="utf-8").split()), skill)


if __name__ == "__main__":
    unittest.main()
