"""Tests of the split view's titles on a line of their own (0.49.0): the order of the parts of a row of the list and of the
pane's head, the title cut at two lines, and what goes at narrow list widths. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_split_titles_0490.py
"""

import unittest

from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

LONG = "Look at the two old credentials, write to everybody who used them, and switch both off when nobody needs them any more, one after the other"


def ask(id, stream):
    return {"id": id, "stream": stream, "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "order": 1, "n": 1}


# w1: two open asks, an area and a long title. w2: one ask. w3: parked, due in the future. w4: parked, overdue.
STREAMS = [
    card("w1", 1, "you", title=LONG, area="Mia", summary="A summary.", next="Then this."),
    card("w2", 2, "you", title="One ask", area="Mia"),
    card("w3", 3, "parked", title="Wait for the review", waitingOn="the review", atDue="check", due="2027-12-27T09:00:00Z"),
    card("w4", 4, "parked", title="Late", waitingOn="a reply", atDue="check", due="2026-12-01T09:00:00Z"),
]
ITEMS = [ask("a1", "w1"), ask("a2", "w1"), ask("a3", "w2")]

# What each row shows at a list width: the classes of the first line's parts that are visible, and whether any is cut by
# the line's edge or the line is more than one line high.
MEASURE = """
const visible = (n) => getComputedStyle(n).display !== "none" && n.getClientRects().length > 0;
const rowsAt = (px) => {
  setListWidth(px);
  return Object.fromEntries([...document.querySelectorAll("#splitList .splitrow")].map(row => {
    const head = row.querySelector(".rowhead"), edge = getComputedStyle(head).display === "contents" ? row.getBoundingClientRect().right : head.getBoundingClientRect().right;
    const parts = [...head.children].filter(visible);
    return [row.dataset.stream, { parts: parts.map(n => n.className.split(" ")[0] === "pill" ? "pill" : n.className.split(" ")[0]),
      cut: parts.filter(n => n.classList.contains("pill") || n.classList.contains("wno")).some(n => n.getBoundingClientRect().right > edge + 0.5),
      title: visible(row.querySelector(".rowtitle")), titleHeight: Math.round(row.querySelector(".rowtitle").getBoundingClientRect().height) }];
  }));
};
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class SplitTitlesTest(unittest.TestCase):
    def probe(self, script):
        fixture = {"docs": {"streams": STREAMS, "items": ITEMS, "talk": [], "meta": []}}
        return probe_in_frame(self, 1280, fixture, MEASURE + "setView('split');\n" + script, ["--virtual-time-budget=20000"])

    def test_the_parts_of_a_row_in_order_and_the_title_on_its_own_line(self):
        result = self.probe("""
setListWidth(560); const row = (id) => byId("row-" + id), kinds = (id) => [...row(id).querySelector(".rowhead").children].filter(n => !n.classList.contains("rowdot")).map(n => n.className.split(" ")[0]);
finish({ w1: kinds("w1"), w2: kinds("w2"), w3: kinds("w3"), w4: kinds("w4"), second: row("w1").children[1].className, count: row("w1").children.length,
  needs: row("w1").querySelector(".pill.needs").textContent, until: [row("w3").querySelector(".rowuntil").textContent, row("w4").querySelector(".rowuntil").textContent],
  colors: [getComputedStyle(row("w3").querySelector(".rowuntil")).color, getComputedStyle(row("w4").querySelector(".rowuntil")).color, getComputedStyle(document.documentElement).getPropertyValue("--warn").trim()],
  tip: row("w1").title.split("\\n"), summaryLines: row("w1").querySelectorAll(".rowtext").length });
""")
        self.assertEqual(result["w1"], ["wno", "pill", "pill", "areatag", "stream-meta"])
        self.assertEqual(result["w2"], ["wno", "pill", "areatag", "stream-meta"])  # one ask: no "need you" count
        self.assertEqual(result["w3"][:3], ["wno", "pill", "rowuntil"])
        self.assertEqual(result["w3"][-1], "stream-meta")
        self.assertEqual((result["second"], result["count"]), ("rowtitle", 2))
        self.assertEqual(result["needs"], "2 need you")
        self.assertEqual(result["until"], ["until 12-27", "until 12-01"])
        self.assertEqual(result["summaryLines"], 0)
        self.assertEqual(result["tip"], [LONG, "A summary.", "Then this."])
        # The overdue date is in the warning colour, a date to come is not.
        self.assertNotEqual(result["colors"][0], result["colors"][1])

    def test_the_title_is_cut_after_two_lines(self):
        result = self.probe("""
setListWidth(300); const heights = Object.fromEntries(["w1", "w2"].map(id => { const t = byId("row-" + id).querySelector(".rowtitle"), r = t.getBoundingClientRect();
  return [id, { height: r.height, line: parseFloat(getComputedStyle(t).lineHeight) || 19, cut: t.scrollHeight > t.clientHeight + 1 }]; }));
finish(heights);
""")
        long, short = result["w1"], result["w2"]
        self.assertTrue(long["cut"])
        self.assertLessEqual(long["height"], 2.2 * short["height"])
        self.assertGreater(long["height"], 1.5 * short["height"])
        self.assertFalse(short["cut"])

    def test_what_goes_at_each_list_width(self):
        result = self.probe("""
const at = {}; for (const px of [520, 320, 280, 240, 160]) at[px] = rowsAt(px); finish({ at });
""")
        at = result["at"]
        # 520: everything on the first line. 320: the area has gone, the date stays. 240: the number and the title
        # (the dot for an open ask); 160: the number alone.
        self.assertEqual(at["520"]["w1"]["parts"], ["wno", "pill", "pill", "areatag", "stream-meta"])
        self.assertEqual(at["320"]["w1"]["parts"], ["wno", "pill", "pill", "stream-meta"])
        self.assertEqual(at["320"]["w3"]["parts"], ["wno", "pill", "rowuntil", "stream-meta"])
        # Between 240 and 300 the date has gone too, the pill stays.
        self.assertEqual(at["280"]["w2"]["parts"], ["wno", "pill"])
        self.assertEqual(at["240"]["w1"]["parts"], ["wno", "rowdot"])
        # The title of the narrow form is one line, as the wide one is two.
        self.assertGreater(at["520"]["w1"]["titleHeight"], 1.5 * at["240"]["w1"]["titleHeight"])
        self.assertEqual((at["240"]["w3"]["parts"], at["240"]["w3"]["title"]), (["wno"], True))
        self.assertEqual((at["160"]["w1"]["parts"], at["160"]["w1"]["title"]), (["wno", "rowdot"], False))
        for width in at.values():
            for row in width.values():
                self.assertFalse(row["cut"], row)

    def test_the_head_of_the_pane_has_the_title_under_its_parts(self):
        result = self.probe("""
chooseCard("w1"); render(); const head = byId("head-w1"), line = head.querySelector(".headline"), title = head.querySelector(".stream-title");
finish({ kinds: [...line.children].map(n => n.className.split(" ")[0]), text: [...line.children].map(n => n.textContent),
  tops: [line.getBoundingClientRect().bottom, title.getBoundingClientRect().top], size: getComputedStyle(title).fontSize, titleText: title.textContent,
  lastRight: [line.lastElementChild.getBoundingClientRect().right, line.getBoundingClientRect().right], parts: title.querySelectorAll(".wno, .pill, .areatag, .stream-meta").length });
""")
        self.assertEqual(result["kinds"][:2], ["wno", "pill"])
        self.assertEqual(result["kinds"][-2:], ["pill", "stream-meta"])
        self.assertIn("areatag", result["kinds"])
        self.assertLessEqual(result["tops"][0], result["tops"][1])
        self.assertEqual(result["size"], "19px")
        self.assertEqual(result["parts"], 0)
        self.assertEqual(result["titleText"], LONG)
        # The date is at the right end of its line.
        self.assertAlmostEqual(result["lastRight"][0], result["lastRight"][1], delta=1)


if __name__ == "__main__":
    unittest.main()
