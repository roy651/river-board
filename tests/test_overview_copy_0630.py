"""Tests of 0.63.0: Copy on the written overview, on Insights and on the morning digest's card: the text that is copied, and that the line for the person alone never goes along.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_overview_copy_0630.py
"""

import json
import unittest
from datetime import datetime, timezone

import test_team3_page
from test_board import CHROME
from test_layout_0380 import card

import board_overview

AT = "2026-12-31T07:30:00Z"
LINES = ["- **Web shop**: the calm look is chosen (W12, Avery's W3).", "Prices wait for Blake (Blake's W7.2 and W8-D3)", "Only for you: Avery has not answered since Monday (W9)", "",
         "* The tests (all 40) are green (W4).", "Release on Friday (with W5 if it is ready)."]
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
const box = writtenOverview(); document.body.append(box); const b = box.querySelector("#overviewCopy-insights"), out = { hint: b.parentElement.textContent }; b.click(); await wait(30); out.said = b.textContent; await wait(1700);
out.after = b.textContent; finish(Object.assign(out, { copied, shown: box.querySelector("#overviewText").textContent.includes("Only for you") }));""",
                            [{"id": "overview", "saved": {"today": {"text": "\n".join(LINES), "at": AT, "cards": 4}}}])
        self.assertEqual((result["copied"], result["said"], result["after"]), ([PLAIN], "Copied", "Copy"))
        self.assertEqual((result["hint"], result["shown"]), ("Copywithout the line for you", True))

    def test_the_text_on_the_digest(self):
        now = datetime(2026, 12, 31, 8, tzinfo=timezone.utc)
        blocks = board_overview.digest_blocks({"today": {"text": "\n".join(LINES), "at": AT, "cards": 4}}, now)
        streams = [card("rep", 20, "parked", repeat={"every": "day", "at": "07:30", "zone": "UTC"}), dict(card("dig", 20, "you", sub=1, parent="rep"), run={"at": AT}, blocks=blocks + [{"t": "list", "v": ["Another list (W1)"]}])]
        result = self.probe(streams, """
expanded.dig = true; tabs.dig = "updates"; render(); await wait(50); const all = [...document.querySelectorAll('[id^="overviewCopy-"]')]; all[0].click(); await wait(30); finish({ copied, n: all.length, hint: all[0].parentElement.textContent });""")
        self.assertEqual((result["copied"], result["n"], result["hint"]), ([PLAIN], 1, "Copiedwithout the line for you"))

    def test_the_private_line_in_other_forms_and_none(self):
        cases = {"bold": ["One.", "- **Only for you:** answer Blake"], "heading": ["One.", "ONLY FOR YOU:", "- answer Blake", "- and Cara"], "none": ["One (W1).", "Two, only for you to know."], "empty": []}
        result = self.probe([card("w1", 1, "idle")], "const cases = " + json.dumps(cases) + ", start = performance.now(); overviewPlain(['(' + \"a's W1, \".repeat(3000) + 'x'], 0); finish({ of: Object.fromEntries(Object.entries(cases).map(([name, lines]) => [name, overviewPlain(lines, " + json.dumps(AT) + ")])), ms: performance.now() - start });")
        head = "Overview, 2026-12-31"
        self.assertEqual(result["of"], {"bold": {"text": head + "\n• One.", "hides": True}, "heading": {"text": head + "\n• One.", "hides": True},
                                        "none": {"text": head + "\n• One.\n• Two, only for you to know.", "hides": False}, "empty": {"text": head, "hides": False}})
        self.assertLess(result["ms"], 500)


if __name__ == "__main__":
    unittest.main()
