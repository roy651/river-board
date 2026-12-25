"""Tests of the thin title of a card that was read (0.48.0): by `unread` alone, in the card's head, the split view's list and its
pane, and with no change of height. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_read_titles_0480.py
"""

import unittest

from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

NEW = {"readAt": "2026-11-01T10:00:00Z"}
LONG = "Look at the two old credentials, write to everybody who used them, and switch both off when nobody needs them any more"


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class ReadTitlesTest(unittest.TestCase):
    def probe(self, streams, script):
        ask = {"id": "a1", "stream": "w1", "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "order": 1, "n": 1}
        return probe_in_frame(self, 1280, {"docs": {"streams": streams, "items": [ask], "talk": [], "meta": []}}, """
const weight = (root, name) => Number(getComputedStyle(root.querySelector(name)).fontWeight);
const heads = () => Object.fromEntries([...document.querySelectorAll("#streams .stream")].map(c => [c.dataset.stream, weight(c, ".stream-title")]));
const rows = () => Object.fromEntries([...document.querySelectorAll("#splitList .splitrow")].map(r => [r.dataset.stream, weight(r, ".rowtitle")]));
""" + script, ["--virtual-time-budget=20000"])

    def test_by_unread_alone_in_the_head_the_list_and_the_pane(self):
        streams = [card("w1", 1, "you"), dict(card("w2", 2, "running"), **NEW), card("w3", 3, "running"), dict(card("w4", 4, "you"), **NEW), card("w5", 5, "done")]
        result = self.probe(streams, """
const stacked = heads(), waits = [frame("w1"), byId("head-w1").querySelector(".pill").textContent];
setView("split"); const list = rows(), pane = {};
for (const id of ["w1", "w2"]) { chooseCard(id); render(); Object.assign(pane, heads()); }
state.reads = [{ id: "w2", at: "2027-01-01T00:00:00Z" }]; render(); finish({ stacked, waits, list, pane, afterRead: [heads().w2, rows().w2] });
""")
        weights = {"w1": 400, "w2": 600, "w3": 400, "w4": 600, "w5": 400}
        self.assertEqual((result["stacked"], result["list"]), (weights, weights))
        self.assertEqual((result["pane"], result["afterRead"]), ({"w1": 400, "w2": 600}, [400, 400]))
        # A card that waits for the person and was read keeps its frame and its pill.
        self.assertIn(" need ", result["waits"][0])
        self.assertEqual(result["waits"][1], "your move")

    def test_the_title_keeps_the_height_it_had_with_news(self):
        result = self.probe([dict(card("w1", 1, "running"), title=LONG)], """
setView("split"); chooseCard("w1"); const seen = [];
for (let px = 200; px <= 620; px += 10) {
  setListWidth(px); keepTitleHeights();
  const head = byId("head-w1"), title = head.querySelector(".stream-title"), read = title.offsetHeight;
  title.style.minHeight = ""; const thin = title.offsetHeight; head.classList.add("measuring"); const news = title.offsetHeight; head.classList.remove("measuring");
  title.style.minHeight = news + "px"; seen.push([read, thin, news]);
}
finish({ seen });
""")
        self.assertEqual([read for read, _, _ in result["seen"]], [news for _, _, news in result["seen"]])
        self.assertTrue(any(thin < news for _, thin, news in result["seen"]), "at none of these widths would the thin title be lower")


if __name__ == "__main__":
    unittest.main()
