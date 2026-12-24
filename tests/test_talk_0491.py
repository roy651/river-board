"""Tests of the icon in the head of a card whose session the board runs (0.49.1): it opens the window with that conversation at the card's
last part. The board's page and the window (watch.html) in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_talk_0491.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_board import CHROME, REAL_HOME, SKILL
from test_driver_page_0420 import BOB
from test_layout_0380 import card, probe_in_frame

sys.path.insert(0, str(SKILL))
import agent_antigravity  # noqa: E402
import board_watch  # noqa: E402

DRIVABLE = {"bob": dict(BOB, problem="", about="", installed=True),
            "antigravity": dict({"agent": "antigravity", "name": "Antigravity"}, **agent_antigravity.DRIVE_FOR_THE_PAGE, installed=True, problem="", about="")}
FIXTURE = {"docs": {"streams": [card("w1", 1, "idle", owner="bob"), card("w2", 2, "idle", owner="antigravity"), card("w3", 3, "idle")], "items": [], "talk": [], "meta": []},
           "listening": {"sessions": [], "home": "home", "records": {}, "drive": {}, "drivable": DRIVABLE}}

HEADS = """
window.board.watch = (name, card) => { calls.push(["watch", [name, card]]); return true; }; render();
const icons = (id) => [...byId("head-" + id).querySelectorAll(".titletalk")].map(b => ({ title: b.title, label: b.getAttribute("aria-label"), inTail: !!b.closest(".titletail"), svg: !!b.querySelector("svg") }));
const result = { w1: icons("w1"), w2: icons("w2"), w3: icons("w3") };
byId("head-w1").querySelector(".titletalk").click(); await wait(50);
result.clicked = calls.filter(c => c[0] === "watch").map(c => c[1]); result.opened = !!byId("head-w1").getAttribute("aria-expanded") && byId("head-w1").getAttribute("aria-expanded");
setView("split"); chooseCard("w1"); await wait(100);
result.rows = document.querySelectorAll("#splitList .titletalk").length;
const pane = [...document.querySelectorAll("#splitPane .titletalk")];
result.pane = pane.map(b => ({ label: b.getAttribute("aria-label"), inHeadline: !!b.closest(".headline"), inTail: !!b.closest(".titletail") }));
byId("splitPane").querySelector(".titletalk").click(); await wait(50);
result.paneClicked = calls.filter(c => c[0] === "watch").map(c => c[1]).slice(-1)[0];
finish(result);
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class IconTest(unittest.TestCase):
    def test_the_icon_is_on_the_cards_of_agents_the_board_runs_and_on_no_other(self):
        result = probe_in_frame(self, 1280, FIXTURE, "await wait(300);\n" + HEADS, ["--virtual-time-budget=30000"])
        self.assertEqual(result["w1"], [{"title": "Read Bob's conversation", "label": "Read Bob's conversation", "inTail": True, "svg": True}])
        self.assertEqual(result["w2"], [{"title": "Read Antigravity's conversation", "label": "Read Antigravity's conversation", "inTail": True, "svg": True}])
        self.assertEqual(result["w3"], [])
        # The press asks for the window of that session at that card, and does not open the card.
        self.assertEqual(result["clicked"], [["bob", "w1"]])
        self.assertEqual(result["opened"], "false")

    def test_in_the_split_view_it_is_in_the_panes_line_of_tags_and_not_in_the_rows(self):
        result = probe_in_frame(self, 1280, FIXTURE, "await wait(300);\n" + HEADS, ["--virtual-time-budget=30000"])
        self.assertEqual(result["rows"], 0)
        self.assertEqual(result["pane"], [{"label": "Read Bob's conversation", "inHeadline": True, "inTail": False}])
        self.assertEqual(result["paneClicked"], ["bob", "w1"])


def entry(number, card_id, words):
    return {"id": number, "kind": "sent", "at": "2026-12-24T10:00:00Z", "change": number, "text": "the line", "parts": [{"card": card_id, "label": "W" + card_id[1:], "title": "Card " + card_id, "words": words}]}


def batch(entries):
    return {"change": len(entries), "oldest": 1, "dropped": False, "entries": entries, "started": "2026-12-24T09:00:00Z", "agent": "Bob", "state": "waiting"}


LOOK_AT_THE_WINDOW = """
(async () => {
  await wait(800);
  const all = [...document.querySelectorAll('.part[data-card="w2"]')], last = all[all.length - 1], main = document.getElementById("main"), empty = document.getElementById("empty");
  document.getElementById("res").textContent = JSON.stringify({ parts: all.length, top: last ? Math.round(last.getBoundingClientRect().top - main.getBoundingClientRect().top) : null,
    scrolled: main.scrollTop > 0, emptyShown: !empty.hidden, empty: empty.textContent });
})();
"""


def window_html(entries, hash):
    page = board_watch.page("tok").replace('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">', "")
    stub = "<script>const wait = (ms) => new Promise(done => setTimeout(done, ms)); window.fetch = async () => ({ ok: true, json: async () => (%s) });</script>" % json.dumps(batch(entries))
    return page.replace("<script>\nconst TOKEN", stub + "<script>\nconst TOKEN", 1).replace("</body>", '<pre id="res"></pre><script>' + LOOK_AT_THE_WINDOW + "</script></body>")


def open_window(test, entries, hash):
    folder = Path(tempfile.mkdtemp(prefix="board-talk-"))
    try:
        (folder / "watch.html").write_text(window_html(entries, hash))
        dumped = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic", "--window-size=900,500",
                                 "--virtual-time-budget=20000", "--user-data-dir=" + str(folder / "profile"), "--dump-dom", (folder / "watch.html").as_uri() + hash],
                                capture_output=True, text=True, timeout=90, env=dict(os.environ, HOME=REAL_HOME)).stdout
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    found = re.search(r'<pre id="res">(.*?)</pre>', dumped, re.S)
    test.assertTrue(found and found.group(1), dumped[-500:])
    return json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&"))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class WindowTest(unittest.TestCase):
    ENTRIES = [entry(1, "w2", "first of w2")] + [entry(n, "w1", "words of w1 " * 40) for n in range(2, 12)] + [entry(12, "w2", "last of w2")] + [entry(n, "w1", "more " * 200) for n in range(13, 20)]

    def test_it_opens_at_the_last_part_of_the_card(self):
        result = open_window(self, self.ENTRIES, "#card-w2")
        self.assertEqual((result["parts"], result["scrolled"]), (2, True))
        self.assertLess(abs(result["top"]), 40)

    def test_without_a_card_it_stays_at_the_end(self):
        result = open_window(self, self.ENTRIES, "")
        self.assertLess(result["top"], -100)  # the end of the window is far below the card's last part

    def test_a_card_with_no_part_leaves_it_at_the_end(self):
        result = open_window(self, self.ENTRIES, "#card-w9")
        self.assertEqual(result["parts"], 2)
        self.assertLess(result["top"], -100)  # the end of the window is far below the card's last part

    def test_with_nothing_in_memory_the_sentence_says_when_the_earlier_part_comes(self):
        result = open_window(self, [], "#card-w2")
        self.assertEqual((result["emptyShown"], result["parts"]), (True, 0))
        self.assertEqual(result["empty"], "Nothing of this conversation is kept yet: the board's server started at 09:00 UTC. "
                                          "The earlier part comes with the next turn, when Bob starts on your next note.")


if __name__ == "__main__":
    unittest.main()
