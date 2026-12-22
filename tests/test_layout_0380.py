"""Tests of the page's 0.39.0 layout: groups by state, the parent and child lines, the order inside a group, the search
box in the title row and the jump to a match, area tabs, the Actions menu and the text boxes. Standard library, with
node and headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p 'test_layout_0380.py'

The Chrome tests load the whole page with the board's store and the board server's shim stood in for
(test_team3_page.STUBS), so they need no board server.
"""

import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import test_board
import test_team3_page
from test_board import CHROME, NODE, page_function

PAGE = test_board.PAGE
READ = {"updatedAt": "2026-12-01T10:00:00Z", "readAt": "2026-12-01T10:00:00Z"}


def card(id, no, state, **extra):
    return dict({"id": id, "no": no, "title": "Card " + id, "state": state}, **READ, **extra)


# A board with every group: two that need the person, two running, one blocked, three idle (one a child of w2), two
# parked, a done card and an incoming team note; no card is in another state.
BOARD = [card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running"), card("w4", 4, "blocked", blocked="Waiting on Iris"),
         card("w5", 5, "idle"), card("w2-1", 2, "idle", sub=1, parent="w2"), card("w6", 6, "idle"),
         card("w7", 7, "parked", waitingOn="a run", due="2027-01-01T09:00:00Z", atDue="check"), card("w8", 8, "parked"),
         card("w9", 9, "done"), card("w10", 10, "you"), card("note-n1", 11, "incoming", team={"noteId": "n1", "role": "recipient", "from": {"id": "alice", "name": "Alice"}})]


def probe_in_frame(test, width, fixture, script, flags, extra=""):
    page = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\n', "", PAGE.read_text())
    inner = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><script>' + test_team3_page.STUBS.replace("__FIXTURE__", json.dumps(fixture)) + "</script>\n"
             + page + '\n<pre id="out"></pre><script>' + test_team3_page.PROBE_HELPERS + "(async () => { await wait(300);\n" + script
             + "\n})().catch(e => { byId('out').textContent = JSON.stringify({ probeError: String(e && e.stack || e), calls }); })"
             + ".then(() => { parent.document.getElementById('out').textContent = byId('out').textContent; });</script></html>")
    outer = ('<!doctype html><body style="margin:0"><pre id="out"></pre>' + extra + '<iframe id="frame" width="%d" height="800" style="border:0;display:block"></iframe><script>'
             'document.getElementById("frame").srcdoc = %s;</script>' % (width, json.dumps(inner).replace("</", "<\\/")))
    folder = Path(tempfile.mkdtemp(prefix="board-0380-"))
    try:
        (folder / "outer.html").write_text(outer)
        dumped = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic",
                                 "--window-size=1280,900", *flags, "--user-data-dir=" + str(folder / "profile"),
                                 "--dump-dom", (folder / "outer.html").as_uri()], capture_output=True, text=True, timeout=90).stdout
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    found = re.search(r'<pre id="out">(.*?)</pre>', dumped, re.S)
    test.assertTrue(found and found.group(1), dumped[-800:])
    result = json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))
    test.assertNotIn("probeError", result, result.get("probeError"))
    test.assertEqual([c for c in result["calls"] if c[0] == "error"], [])
    return result


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class LayoutChromeTest(unittest.TestCase):
    """The whole page in headless Chrome, as test_team3_page's probe runs it."""

    probe = test_team3_page.PageChromeTest.probe

    def probe_at(self, width, fixture, script):
        """The probe in a frame `width` px wide (headless Chrome keeps its window at least 500 px wide): the page runs in
        a srcdoc frame, which shares the file's origin, and copies its result into the outer page."""
        return probe_in_frame(self, width, fixture, script, ["--virtual-time-budget=20000"])

    def probe_in_real_time(self, width, fixture, script):
        """probe_at on the real clock, so CSS transitions run (under virtual time they do not). Chrome dumps the page at
        its load event, which waits for an image that a small server holds back until the script has had its 4 s."""
        class HeldImage(BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(4)
                self.send_error(404)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), HeldImage)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            return probe_in_frame(self, width, fixture, script, [], '<img src="http://127.0.0.1:%d/held.png" alt="">' % server.server_port)
        finally:
            server.shutdown()
            server.server_close()

    # 1. Groups by state.

    GROUPS = """
const groups = () => [...document.querySelectorAll("#streams > .stategroup")].map(g => {
  const band = g.querySelector(".groupband");
  return [g.id, g.classList.contains("folded"), band.textContent, band.getAttribute("aria-label"), band.title, band.getAttribute("aria-expanded"),
          [...g.querySelectorAll(".stream")].map(c => c.dataset.stream)];
});
"""

    def test_groups_go_by_state_with_counts_and_idle_and_parked_folded(self):
        result = self.probe({"docs": {"streams": BOARD}, "folds": "default"}, self.GROUPS + """
const result = { groups: groups(), stored: localStorage.getItem("board-folded-states") };
const band = byId("band-running"), r = band.getBoundingClientRect(), first = byId("group-running").querySelector(".stream").getBoundingClientRect();
const style = getComputedStyle(band), probe = document.createElement("i"); probe.style.color = "var(--accent)"; document.body.append(probe);
result.band = { leftOfCards: r.right <= first.left, top: Math.abs(r.top - first.top) < 1, edge: style.borderLeftColor, accent: getComputedStyle(probe).color };
// Split view: the list's rows in the same groups.
setView("split"); await wait(50);
result.split = [...document.querySelectorAll("#splitList > .stategroup")].map(g => [g.id, g.classList.contains("folded"), [...g.querySelectorAll(".splitrow")].map(r => r.dataset.stream)]);
result.archiveAfter = byId("splitList").lastElementChild.id;
finish(result);
""")
        # Incoming team notes first: they wait for an answer.
        self.assertEqual(result["groups"], [
            ["group-incoming", False, "In1", "Incoming, 1 card", "Incoming, 1 card. Fold the group", "true", ["note-n1"]],
            ["group-you", False, "You2", "Needs you, 2 cards", "Needs you, 2 cards. Fold the group", "true", ["w1", "w10"]],
            ["group-running", False, "Run2", "Running, 2 cards", "Running, 2 cards. Fold the group", "true", ["w2", "w3"]],
            ["group-blocked", False, "Blk1", "Blocked, 1 card", "Blocked, 1 card. Fold the group", "true", ["w4"]],
            ["group-idle", True, "Idle3", "Idle, 3 cards", "Idle, 3 cards. Open the group", "false", []],
            ["group-parked", True, "Park2", "Parked, 2 cards", "Parked, 2 cards. Open the group", "false", []],
            ["group-done", False, "Done1", "Done, 1 card", "Done, 1 card. Fold the group", "true", ["w9"]]])
        self.assertIsNone(result["stored"])
        # The band at the group's left, level with its first card, its edge in the state's colour.
        self.assertEqual((result["band"]["leftOfCards"], result["band"]["top"]), (True, True))
        self.assertEqual(result["band"]["edge"], result["band"]["accent"])
        self.assertEqual(result["split"], [["group-incoming", False, ["note-n1"]], ["group-you", False, ["w1", "w10"]], ["group-running", False, ["w2", "w3"]], ["group-blocked", False, ["w4"]],
                                           ["group-idle", True, []], ["group-parked", True, []], ["group-done", False, ["w9"]]])
        self.assertEqual(result["archiveAfter"], "logSec")

    def test_a_fold_is_kept_across_a_reload_and_an_empty_state_has_no_group(self):
        script = self.GROUPS + """
byId("band-running").click(); await wait(30);
byId("band-idle").click(); await wait(30);
finish({ groups: groups().map(g => [g[0], g[1], g[6]]), stored: JSON.parse(localStorage.getItem("board-folded-states")) });
"""
        first = self.probe({"docs": {"streams": BOARD[:6]}, "folds": "default"}, script)
        self.assertEqual(first["groups"], [["group-you", False, ["w1"]], ["group-running", True, []], ["group-blocked", False, ["w4"]], ["group-idle", False, ["w5", "w2-1"]]])
        self.assertEqual(sorted(first["stored"]), ["parked", "running"])
        # The next load, with what this browser kept: Running folded, Idle open.
        again = self.probe({"docs": {"streams": BOARD[:6]}, "folds": first["stored"]}, self.GROUPS + "finish({ groups: groups().map(g => [g[0], g[1]]) });")
        self.assertEqual(again["groups"], [["group-you", False], ["group-running", True], ["group-blocked", False], ["group-idle", False]])

    def test_a_search_shows_matches_in_their_groups_folded_ones_open_until_cleared(self):
        result = self.probe({"docs": {"streams": BOARD}, "folds": "default"}, self.GROUPS + """
type(byId("boardSearch"), "card w"); await wait(50);
const during = groups().map(g => [g[0], g[1], g[6].length]);
byId("band-you").click(); await wait(30);
const foldedDuring = [byId("group-you").classList.contains("folded"), localStorage.getItem("board-folded-states")];
type(byId("boardSearch"), ""); await wait(50);
finish({ during, foldedDuring, after: groups().map(g => [g[0], g[1]]) });
""")
        self.assertEqual(result["during"], [["group-incoming", False, 1], ["group-you", False, 2], ["group-running", False, 2], ["group-blocked", False, 1], ["group-idle", False, 3],
                                            ["group-parked", False, 2], ["group-done", False, 1]])
        # A fold made during the search lasts until it is cleared, and is not kept.
        self.assertEqual(result["foldedDuring"], [True, None])
        self.assertEqual(dict(result["after"]), {"group-you": False, "group-running": False, "group-blocked": False, "group-idle": True, "group-parked": True,
                                                 "group-incoming": False, "group-done": False})

    # 2. The parent and child lines.

    def test_the_child_line_and_the_parent_line_link_to_each_other(self):
        result = self.probe({"docs": {"streams": BOARD}, "folds": "default"}, """
const result = { parent: byId("head-w2").querySelector(".childline").textContent, childShown: !!byId("head-w2-1") };
byId("head-w2").querySelector(".childline .famlink").click(); await wait(300);
result.child = { shown: !!byId("head-w2-1"), open: byId("head-w2-1").getAttribute("aria-expanded"), idleOpen: !byId("group-idle").classList.contains("folded"),
                 under: byId("head-w2-1").querySelector(".underline").textContent, underFirst: byId("head-w2-1").firstElementChild.className };
byId("head-w2-1").querySelector(".underline .famlink").click(); await wait(300);
result.parentOpen = byId("head-w2").getAttribute("aria-expanded");
result.parentLead = byId("head-w2").closest(".stream").querySelector(".lead .childline").textContent;
finish(result);
""")
        self.assertEqual(result["parent"], "W2.1")
        self.assertFalse(result["childShown"])
        self.assertEqual(result["child"], {"shown": True, "open": "true", "idleOpen": True, "under": "Parent: W2 Card w2", "underFirst": "familyline underline"})
        self.assertEqual(result["parentOpen"], "true")
        self.assertEqual(result["parentLead"], "W2.1")

    def test_a_child_has_one_parent_line_and_a_result_card_its_dated_one(self):
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "paused": False}
        streams = [card("p", 1, "running", repeat=repeat), card("kid", 1, "running", sub=1, parent="p"),
                   card("run", 1, "running", sub=2, parent="p", run={"at": "2026-12-01T09:00:00Z"}), card("lost", 1, "running", sub=3, parent="gone")]
        result = self.probe({"docs": {"streams": streams}}, """
const lines = (id) => [...byId("head-" + id).querySelectorAll(".underline, .stream-line")].map(l => l.textContent).filter(t => /^(Parent:|From) /.test(t));
finish({ kid: lines("kid"), run: lines("run"), lost: lines("lost") });
""")
        self.assertEqual(result["kid"], ["Parent: W1 Card p"])
        # A result card keeps the line that also names its run, and only that one.
        self.assertEqual(len(result["run"]), 1)
        self.assertRegex(result["run"][0], r"^From W1 Card p, run .*12-01")
        self.assertEqual(result["lost"], ["From a card that is gone."])

    def test_the_child_line_has_no_space_before_its_commas(self):
        streams = [card("p", 1, "running")] + [card("k%d" % n, 1, "idle", sub=n, parent="p") for n in (1, 2, 3)]
        result = self.probe({"docs": {"streams": streams}}, """
const line = byId("head-p").querySelector(".childline"), gaps = [];
for (const node of line.childNodes) if (node.nodeType === 3) { const r = document.createRange(); r.selectNodeContents(node); gaps.push(r.getBoundingClientRect().left - node.previousSibling.getBoundingClientRect().right); }
finish({ text: line.textContent, gaps });
""")
        self.assertEqual(result["text"], "W1.1, W1.2, W1.3")
        self.assertEqual(len(result["gaps"]), 2)
        self.assertLess(max(result["gaps"]), 0.5)

    def test_a_link_changes_the_tab_and_opens_the_group_that_hide_its_card(self):
        listening = {"sessions": ["home", "zed"], "home": "home"}
        streams = [card("kid", 1, "running", sub=1, parent="p", area="Infra", owner="zed"), card("other", 2, "running", area="Infra", owner="zed"),
                   card("p", 1, "idle", area="UI"), card("kid2", 3, "running", sub=1, parent="bare", area="Infra"), card("bare", 3, "parked")]
        result = self.probe({"docs": {"streams": streams}, "listening": listening, "folds": "default"}, """
const chosen = (row) => { const t = byId(row).querySelector('[aria-selected="true"]'); return t ? t.id : null; };
const follow = async (from) => { const head = byId("head-" + from); (head || document).querySelector(".underline .famlink").click(); await wait(300); };
const state_ = (id, row) => ({ open: !!byId("head-" + id) && byId("head-" + id).getAttribute("aria-expanded"), tab: chosen(row), stored: localStorage.getItem("board-folded-states") });
const result = {};
for (const view of ["stacked", "split"]) {
  setView(view); openedStates.clear();
  tabsMode = "area"; chooseArea("Infra"); chooseCard("kid"); render(); await wait(30);
  await follow("kid"); result[view + " area"] = state_("p", "areaTabs");
  result[view + " pane"] = view === "split" ? [shown(), byId("row-p").getAttribute("aria-current")] : [shown().includes("p")];
  chooseArea("Infra"); chooseCard("kid2"); render(); await wait(30);
  await follow("kid2"); result[view + " no area"] = state_("bare", "areaTabs");
  openedStates.clear(); tabsMode = "session"; chooseSession("zed"); chooseCard("kid"); render(); await wait(30);
  await follow("kid"); result[view + " session"] = state_("p", "sessionTabs");
}
// The person's own click on the band folds the group a link opened.
setView("stacked"); await wait(30); byId("band-idle").focus(); byId("band-idle").click(); await wait(30);
result.bandFocus = document.activeElement.id + " " + document.querySelectorAll("#band-idle").length;
result.foldedAgain = byId("group-idle").classList.contains("folded");
// A log line's card in a folded group shows too.
openFromLog(streamOf("p")); await wait(100); result.log = !!byId("head-p");
finish(result);
function streamOf(id) { return state.streams.find(s => s.id === id); }
""")
        for view in ("stacked", "split"):
            self.assertEqual(result[view + " area"], {"open": "true", "tab": "areatab-UI", "stored": None}, view)
            # A card without an area is found on All.
            self.assertEqual(result[view + " no area"], {"open": "true", "tab": "areatab-*", "stored": None}, view)
            self.assertEqual(result[view + " session"], {"open": "true", "tab": "sessiontab-home", "stored": None}, view)
        self.assertEqual(result["split pane"], [["p"], "true"])
        self.assertEqual(result["stacked pane"], [True])
        self.assertEqual(result["bandFocus"], "band-idle 1")
        self.assertTrue(result["foldedAgain"])
        self.assertTrue(result["log"])

    # 3. The order inside a group.

    ORDERED = {"docs": {"streams": [card("a", 1, "idle"), card("b", 2, "running"), card("c", 3, "idle"), card("d", 4, "running"), card("e", 5, "idle")],
                        "meta": [{"id": "order", "ids": ["a", "b", "c", "d", "e"]}]}}

    def test_a_drag_moves_a_card_within_its_group_and_writes_the_global_order(self):
        result = self.probe(dict(self.ORDERED, folds=[]), """
localStorage.setItem("board-manual-order", "on"); manualOn = true; render(); await wait(30);
Element.prototype.setPointerCapture = function () {};
const grip = byId("grip-e"), middle = (id) => { const r = byId("head-" + id).getBoundingClientRect(); return r.top + r.height / 2; };
const at = (name, y) => grip.dispatchEvent(new PointerEvent(name, { bubbles: true, button: 0, pointerId: 1, clientX: 40, clientY: y }));
const before = shown();
at("pointerdown", middle("e")); at("pointermove", middle("a") - 5);
const during = [...byId("group-idle").querySelectorAll(".stream")].map(c => c.dataset.stream);
at("pointerup", middle("a") - 5); await wait(50);
finish({ before, during, writes: calls.filter(c => c[0] === "set meta/order").map(c => c[1].ids) });
""")
        # Running first (b, d), then idle (a, c, e), each in the stored order.
        self.assertEqual(result["before"], ["b", "d", "a", "c", "e"])
        # e passes c and a, its group's cards, and lands first: first in the stored order too; the rest keep theirs.
        self.assertEqual(result["during"], ["e", "a", "c"])
        self.assertEqual(result["writes"], [["e", "a", "b", "c", "d"]])

    def test_arrow_keys_move_within_the_group_and_right_goes_under_the_card_above_in_the_group(self):
        result = self.probe(dict(self.ORDERED, folds=[]), """
localStorage.setItem("board-manual-order", "on"); manualOn = true; render(); await wait(30);
window.board.moveUnder = async (id, parent) => { calls.push(["moveUnder", [id, parent]]); return {}; };
key(byId("grip-a"), "ArrowUp"); await wait(30);
key(byId("grip-c"), "ArrowUp"); await wait(30);
key(byId("grip-d"), "ArrowRight"); await wait(30);
key(byId("grip-c"), "ArrowRight"); await wait(30);
finish({ writes: calls.filter(c => c[0] === "set meta/order").map(c => c[1].ids), under: calls.filter(c => c[0] === "moveUnder").map(c => c[1]) });
""")
        # a, at the top of its group already, stays; c goes above a, first in its group: first in the order too.
        self.assertEqual(result["writes"], [["c", "a", "b", "d", "e"]])
        # d goes under b, the card above it in its group, not under a or c (idle, above it on the page's order of ids).
        # c, first in its group now, has no card above it there.
        self.assertEqual(result["under"], [["d", "b"]])

    def test_a_drag_during_a_search_stops_at_the_archived_matches(self):
        streams = [card("a", 1, "idle"), card("b", 2, "idle"), card("old", 3, "idle", archived=True)]
        fixture = {"docs": {"streams": streams, "meta": [{"id": "order", "ids": ["a", "b"]}]}}
        result = self.probe(fixture, """
manualOn = true; Element.prototype.setPointerCapture = function () {};
type(byId("boardSearch"), "card"); byId("searchArchived").click(); await wait(50);
const before = shown(), grip = byId("grip-a"), below = byId("head-old").getBoundingClientRect().bottom + 20;
const at = (name, y) => grip.dispatchEvent(new PointerEvent(name, { bubbles: true, button: 0, pointerId: 1, clientX: 40, clientY: y }));
at("pointerdown", grip.getBoundingClientRect().top); at("pointermove", below);
const during = shown();
at("pointerup", below); await wait(50);
finish({ before, during, writes: calls.filter(c => c[0] === "set meta/order").map(c => c[1].ids) });
""")
        self.assertEqual(result["before"], ["a", "b", "old"])
        self.assertEqual(result["during"], ["b", "a", "old"])
        self.assertEqual(result["writes"], [["b", "a"]])

    # 4. The search box in the title row and the jump to a match.

    HEADER = """
const header = document.querySelector("header.top"), out = [];
for (const n of document.querySelectorAll("#pageHead *")) {
  const r = n.getBoundingClientRect();
  if (!r.width || getComputedStyle(n).visibility === "hidden") continue;
  if (r.right > innerWidth + 0.5 || r.left < -0.5) out.push(n.id || n.className || n.tagName);
}
const box = byId("boardSearch"), shownBox = box.getClientRects().length > 0, magnifier = byId("searchOpen").getClientRects().length > 0;
const result = { width: innerWidth, clipped: out, pageWide: document.documentElement.scrollWidth <= innerWidth, classes: header.className, shownBox, magnifier,
                 placeholder: box.placeholder, inTitleRow: !!box.closest("header.top"), searchRow: !!document.getElementById("searchRow") };
// The box widens on focus.
const narrow = box.getBoundingClientRect().width;
// The placeholder's room to spare in the box, negative when it is cut.
const spare = () => { const s = getComputedStyle(box), pen = document.createElement("canvas").getContext("2d"); pen.font = s.font; return box.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - pen.measureText(box.placeholder).width; };
result.spareNarrow = spare();
key(document.body, "/"); await wait(30);
result.wide = [box.placeholder, spare() >= 0];
result.slash = [document.activeElement === box, box.getClientRects().length > 0, header.classList.contains("searching")];
result.widens = box.getBoundingClientRect().width > narrow;
"""

    def header_fixture(self):
        return {"docs": {"streams": BOARD[:4], "meta": [{"id": "board", "title": "River Board for the team", "clocks": [{"label": "daily update", "utcHour": 20}]}]}}

    def test_the_header_at_1280_px_holds_the_search_box(self):
        result = self.probe(self.header_fixture(), self.HEADER + "finish(result);")
        self.assertEqual(result["width"], 1280)
        self.assertEqual(result["clipped"], [])
        self.assertTrue(result["pageWide"])
        self.assertEqual((result["shownBox"], result["magnifier"], result["inTitleRow"], result["searchRow"]), (True, False, True, False))
        # The placeholder fits: the short one in the narrow box, the whole hint in the wide one.
        self.assertEqual(result["placeholder"], "Search (press /)")
        self.assertGreaterEqual(result["spareNarrow"], 0)
        self.assertEqual(result["wide"], ["Search the board (press / to jump here)", True])
        self.assertEqual(result["slash"], [True, True, False])
        self.assertTrue(result["widens"])

    def test_the_header_at_390_px_clips_nothing_and_the_magnifier_opens_the_box(self):
        result = self.probe_at(390, self.header_fixture(), self.HEADER + """
key(box, "Escape"); key(box, "Escape"); box.blur(); await wait(30);
result.closed = [header.classList.contains("searching"), box.getClientRects().length > 0];
byId("searchOpen").click(); await wait(30);
const r = box.getBoundingClientRect();
result.opened = [document.activeElement === box, header.classList.contains("searching"), r.left >= 0 && r.right <= innerWidth];
finish(result);
""")
        self.assertEqual(result["width"], 390)
        self.assertEqual(result["clipped"], [])
        self.assertTrue(result["pageWide"])
        self.assertIn("nosearch", result["classes"].split())
        self.assertEqual((result["shownBox"], result["magnifier"]), (False, True))
        # / opens the box over the title row, and the focus leaving it closes it again.
        self.assertEqual(result["slash"], [True, True, True])
        self.assertEqual(result["wide"], ["Search the board (press / to jump here)", True])
        self.assertTrue(result["widens"])
        self.assertEqual(result["closed"], [False, False])
        self.assertEqual(result["opened"], [True, True, True])

    def test_focusing_the_search_box_does_not_fit_the_header_again_and_again(self):
        """The box widens on focus and shrinks a long title, whose observer calls fitHeader. With an animated width each
        call started the animation again, and the header flickered without end."""
        fixture = self.header_fixture()
        fixture["docs"]["meta"][0]["title"] = "River Board for the team, with a title long enough to give way to the search box beside it in the row"
        result = self.probe_in_real_time(1280, fixture, """
const fits = [], add = DOMTokenList.prototype.add, box = byId("boardSearch"), title = byId("boardTitle");
DOMTokenList.prototype.add = function (...names) { if (names.includes("fitting")) fits.push(performance.now()); return add.apply(this, names); };
const animated = document.createElement("div"); animated.style.cssText = "width:0;height:1px;transition:width 0.1s"; document.body.append(animated); animated.getBoundingClientRect(); animated.style.width = "50px";
await wait(300);
const before = [box.getBoundingClientRect().width, title.getBoundingClientRect().width], from = performance.now(); fits.length = 0;
openSearch(); await wait(1500);
finish({ clockRuns: animated.getBoundingClientRect().width === 50, fits: fits.length, late: fits.filter(t => t - from > 500).length, focused: document.activeElement === box,
         widened: box.getBoundingClientRect().width > before[0], titleGaveWay: title.getBoundingClientRect().width < before[1] });
""")
        # The harness runs transitions, and the title does give way: without both, the loop could not show here.
        self.assertEqual((result["clockRuns"], result["titleGaveWay"], result["widened"], result["focused"]), (True, True, True, True))
        self.assertEqual(result["late"], 0)
        self.assertLessEqual(result["fits"], 5)

    def test_a_match_link_jumps_to_a_talk_line_and_a_block_and_next_and_previous_move(self):
        streams = [card("m", 1, "running", blocks=[{"t": "p", "v": "Nothing here"}, {"t": "p", "v": "The canary flaked in the gate."}])]
        talk = [{"id": "t" + str(n), "stream": "m", "who": "claude", "at": "2026-12-01T09:%02d:00Z" % n, "text": "Line %d of the run." % n} for n in range(9)]
        talk[1]["text"] = "The canary is back."
        result = self.probe({"docs": {"streams": streams, "talk": talk}}, """
type(byId("boardSearch"), "canary"); await wait(50);
const line = () => byId("head-m").querySelector(".searchline");
const result = { line: line().textContent, closed: byId("head-m").getAttribute("aria-expanded"), count: byId("searchCount").textContent };
const marked = () => [...document.querySelectorAll(".jumpmark")].map(n => n.id);
const visible = (id) => { const r = byId(id).getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; };
byId("searchjump-m").click(); await wait(600);
result.first = { open: byId("head-m").getAttribute("aria-expanded"), tab: byId("tab-updates-m").getAttribute("aria-selected"), marked: marked(), visible: visible("src-m-b1"), line: line().textContent };
byId("searchnext-m").click(); await wait(600);
result.next = { tab: byId("tab-talk-m").getAttribute("aria-selected"), marked: marked(), visible: visible("src-m-tt1"), line: line().querySelector(".searchjump").textContent };
byId("searchnext-m").click(); await wait(300);
result.wrapped = marked();
byId("searchprev-m").click(); await wait(300);
result.prev = marked();
result.fades = getComputedStyle(document.querySelector(".jumpmark")).animationDuration;
finish(result);
""")
        self.assertEqual(result["line"], "in the card's text: The canary flaked in the gate.2 matches‹›")
        self.assertEqual((result["closed"], result["count"]), ("false", "1 card"))
        # The link opens the card at the block and marks it; the talk line (the second of nine, past the last five)
        # opens on Chat, scrolled to and marked. Next wraps around, previous goes back.
        self.assertEqual(result["first"], {"open": "true", "tab": "true", "marked": ["src-m-b1"], "visible": True,
                                           "line": "in the card's text: The canary flaked in the gate.2 matches‹›"})
        self.assertEqual(result["next"], {"tab": "true", "marked": ["src-m-tt1"], "visible": True, "line": "in a talk line, 12-01: The canary is back."})
        self.assertEqual(result["wrapped"], ["src-m-b1"])
        self.assertEqual(result["prev"], ["src-m-tt1"])
        self.assertEqual(result["fades"], "4s")

    def test_a_split_row_shows_its_count_of_matches(self):
        streams = [card("m", 1, "running", summary="canary one", next="canary two"), card("n", 2, "running", title="One canary")]
        result = self.probe({"docs": {"streams": streams}}, """
setView("split"); await wait(30);
type(byId("boardSearch"), "canary"); await wait(50);
finish({ counts: [...document.querySelectorAll(".splitrow .hitcount")].map(n => [n.closest(".splitrow").dataset.stream, n.textContent]) });
""")
        self.assertEqual(result["counts"], [["m", "2 matches"], ["n", "1 match"]])

    # 6. Area tabs.

    def test_the_tabs_choice_none_by_session_by_area_and_the_older_setting(self):
        streams = [card("a", 1, "you", area="Infra"), card("b", 2, "idle", area="UI", owner="zed"), card("c", 3, "running")]
        items = [{"id": "i1", "stream": "a", "status": "open", "askedBy": "claude", "title": "Which?"}]
        script = """
const tabs = (id) => byId(id).hidden ? null : [...byId(id).querySelectorAll(".tab")].map(t => [t.textContent, t.getAttribute("aria-selected")]);
const pressed = () => [...document.querySelectorAll("[data-tabs-choice]")].filter(b => b.getAttribute("aria-pressed") === "true").map(b => b.dataset.tabsChoice);
const result = { start: [pressed(), tabs("sessionTabs"), tabs("areaTabs")] };
document.querySelector('[data-tabs-choice="area"]').click(); await wait(30);
result.area = [pressed(), tabs("sessionTabs"), tabs("areaTabs"), localStorage.getItem("board-tabs")];
byId("areatab-UI").click(); await wait(30);
result.ui = [shown(), localStorage.getItem("board-area-tab")];
byId("areatab-").click(); await wait(30);
result.noArea = [shown(), localStorage.getItem("board-area-tab")];
document.querySelector('[data-tabs-choice="none"]').click(); await wait(30);
result.none = [pressed(), tabs("sessionTabs"), tabs("areaTabs"), shown()];
finish(result);
"""
        result = self.probe({"docs": {"streams": streams, "items": items}, "folds": []}, script)
        self.assertEqual(result["start"], [["none"], None, None])
        self.assertEqual(result["area"], [["area"], None, [["All1", "true"], ["Infra1", "false"], ["UI", "false"], ["No area", "false"]], "area"])
        self.assertEqual(result["ui"], [["b"], "UI"])
        self.assertEqual(result["noArea"], [["c"], ""])
        self.assertEqual(result["none"], [["none"], None, None, ["a", "c", "b"]])

    def test_an_older_group_sessions_setting_starts_by_session(self):
        page = PAGE.read_text()
        script = page_function("storedChoice", page) + page_function("storedOn", page) + """
const stored = {};
globalThis.localStorage = { getItem: (k) => k in stored ? stored[k] : null };
const TAB_MODES = ["none", "session", "area"];
const mode = () => storedChoice("board-tabs", TAB_MODES, storedOn("board-session-tabs") ? "session" : "none");
const fresh = mode();
stored["board-session-tabs"] = "on"; const older = mode();
stored["board-session-tabs"] = "off"; const olderOff = mode();
stored["board-tabs"] = "area"; stored["board-session-tabs"] = "on"; const chosen = mode();
console.log(JSON.stringify({ fresh, older, olderOff, chosen }));
"""
        self.assertIn('let tabsMode = storedChoice("board-tabs", TAB_MODES, storedOn("board-session-tabs") ? "session" : "none");', page)
        self.assertEqual(test_board.PageCodeTest.run_page_code(self, script), {"fresh": "none", "older": "session", "olderOff": "none", "chosen": "area"})

    def test_new_area_through_the_plus_opens_a_new_card_in_that_area(self):
        streams = [card("a", 1, "you", area="Infra")]
        result = self.probe({"docs": {"streams": streams}}, """
localStorage.setItem("board-tabs", "area"); tabsMode = "area"; render(); await wait(30);
byId("newStream").click(); await wait(30);
const result = { menu: [!byId("addMenu").hidden, buttons(byId("addMenu"))], formHidden: byId("newForm").hidden };
byId("addArea").click(); await wait(30);
result.focus = document.activeElement.id;
byId("areaName").value = "Lab"; byId("areaForm").requestSubmit(); await wait(30);
result.tabs = [...byId("areaTabs").querySelectorAll(".tab")].map(t => [t.textContent, t.getAttribute("aria-selected")]);
result.kept = [localStorage.getItem("board-new-areas"), localStorage.getItem("board-area-tab"), byId("addMenu").hidden];
byId("newStream").click(); await wait(30); byId("addCard").click(); await wait(30);
result.form = [byId("newForm").hidden, byId("nsAreaRow").textContent];
byId("nsTitle").value = "Lab work"; byId("nsText").value = "Set up the lab"; byId("newForm").requestSubmit(); await wait(200);
finish(result);
""")
        self.assertEqual(result["menu"], [True, ["New card", "New area", "Add"]])
        self.assertTrue(result["formHidden"])
        self.assertEqual(result["focus"], "areaName")
        self.assertEqual(result["tabs"], [["All", "false"], ["Infra", "false"], ["Lab", "true"], ["No area", "false"]])
        self.assertEqual(result["kept"], ['["Lab"]', "Lab", True])
        self.assertEqual(result["form"], [False, "In the area Lab."])
        added = [c[1] for c in result["calls"] if c[0] == "add" and "title" in c[1] and "no" in c[1]]
        self.assertEqual([(c["title"], c["area"]) for c in added], [("Lab work", "Lab")])

    def test_a_card_dropped_on_an_area_tab_gets_that_area(self):
        streams = [card("a", 1, "you", area="Infra"), card("b", 2, "you", area="UI")]
        result = self.probe({"docs": {"streams": streams}}, """
localStorage.setItem("board-tabs", "area"); tabsMode = "area"; render(); await wait(30);
Element.prototype.setPointerCapture = function () {};
const drop = async (id, tabId) => {
  const grip = byId("grip-" + id), g = grip.getBoundingClientRect(), t = byId(tabId).getBoundingClientRect();
  const at = (name, x, y) => grip.dispatchEvent(new PointerEvent(name, { bubbles: true, button: 0, pointerId: 1, clientX: x, clientY: y }));
  at("pointerdown", g.left + 2, g.top + 2); at("pointermove", t.left + t.width / 2, t.top + t.height / 2);
  const marked = byId(tabId).classList.contains("droptarget");
  at("pointerup", t.left + t.width / 2, t.top + t.height / 2); await wait(50);
  return marked;
};
const result = { grip: !!byId("grip-a"), manual: manualOn, marked: [await drop("a", "areatab-UI"), await drop("b", "areatab-")] };
result.left = document.querySelectorAll(".droptarget").length;
finish(result);
""")
        # Manual order off: the grip is there to drop a card on an area's tab, and the drop writes no order.
        self.assertEqual((result["grip"], result["manual"], result["marked"], result["left"]), (True, False, [True, True], 0))
        writes = [c[1][0] for c in result["calls"] if c[0] == "batch"]
        self.assertEqual([(w["doc_id"], w["data"]["area"]) for w in writes], [("a", "UI"), ("b", None)])
        self.assertEqual([c for c in result["calls"] if c[0] == "set meta/order"], [])

    def test_a_team_notes_card_dropped_on_an_area_tab_is_not_written(self):
        note = {"noteId": "n1", "role": "sender", "to": [{"id": "alice", "name": "Alice"}]}
        streams = [card("mine", 1, "running", area="UI"), card("sent", 2, "running", team=note)]
        result = self.probe({"docs": {"streams": streams, "meta": [{"id": "order", "ids": ["mine", "sent"]}]}}, """
manualOn = true; tabsMode = "area"; render(); await wait(30);
Element.prototype.setPointerCapture = function () {};
const grip = byId("grip-sent"), g = grip.getBoundingClientRect(), t = byId("areatab-UI").getBoundingClientRect();
const at = (name, x, y) => grip.dispatchEvent(new PointerEvent(name, { bubbles: true, button: 0, pointerId: 1, clientX: x, clientY: y }));
at("pointerdown", g.left + 2, g.top + 2); at("pointermove", t.left + 5, t.top + 5);
const lit = document.querySelectorAll(".droptarget").length;
at("pointerup", t.left + 5, t.top + 5); await wait(50);
finish({ lit, shown: shown() });
""")
        self.assertEqual(result["lit"], 0)
        self.assertEqual([c for c in result["calls"] if c[0] in ("batch", "set meta/order")], [])
        self.assertEqual(result["shown"], ["mine", "sent"])

    # 7. The Actions menu.

    def test_every_button_of_the_note_row_is_in_the_actions_menu_with_its_handler(self):
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "paused": False}
        streams = [card("idle", 1, "idle"), card("blk", 2, "blocked", blocked="Waiting"), card("rep", 3, "parked", repeat=repeat, due="2027-01-01T09:00:00Z"),
                   card("fin", 4, "done"), card("old", 5, "done", archived=True)]
        result = self.probe({"team": self.team(), "docs": {"streams": streams}, "folds": []}, """
for (const id of ["idle", "blk", "rep", "fin"]) byId("head-" + id).click();
byId("archiveFold").open = true; byId("head-old").click(); await wait(50);
const menuOf = (id) => byId("actionsmenu-" + id);
const result = { rows: {}, entries: {} };
for (const id of ["idle", "blk", "rep", "fin", "old"]) {
  result.rows[id] = [...byId("notebar-" + id).querySelector(".noterow").children].map(n => n.tagName === "TEXTAREA" ? "box" : n.querySelector(".actionsbtn") ? "Actions" : n.textContent);
  result.entries[id] = [buttons(menuOf(id)), menuOf(id).hidden, [...menuOf(id).querySelectorAll("button")].every(b => b.getAttribute("role") === "menuitem")];
}
const press = async (id, label) => { byId("actions-" + id).click(); await wait(30); const open = !menuOf(id).hidden; button(menuOf(id), label).click(); await wait(50); return [open, menuOf(id) ? menuOf(id).hidden : null]; };
result.pressed = {
  remind: [await press("idle", "Remind me"), !!byId("notebar-idle").querySelector(".remindform")],
  under: [await press("idle", "Move under..."), !!byId("under-idle")],
  unblock: [await press("blk", "Unblock")],
  schedule: [await press("rep", "Edit schedule"), !!byId("notebar-rep").querySelector(".remindform, .schedrow")],
  archive: [await press("fin", "Move to archive")],
  back: [await press("old", "Bring back to the board")],
};
finish(result);
""")
        rows, entries = result["rows"], result["entries"]
        # The note row: the box, Send, Actions; the old buttons all in the menu, in their old order, closed.
        for id in ["idle", "blk", "rep", "fin", "old"]:
            self.assertEqual(rows[id], ["box", "Send", "Actions"], id)
            self.assertTrue(entries[id][1] and entries[id][2], id)
        self.assertEqual(entries["idle"][0], ["Remind me", "Send to...", "Move under...", "Blocked by...", "Deadline...", "Area..."])
        self.assertEqual(entries["blk"][0], ["Remind me", "Send to...", "Move under...", "Unblock", "Deadline...", "Area..."])
        self.assertEqual(entries["rep"][0], ["Pause", "Run now", "Edit schedule", "Send to...", "Move under...", "Deadline...", "Area..."])
        self.assertEqual(entries["fin"][0], ["Send to...", "Move under...", "Deadline...", "Area...", "Move to archive"])
        self.assertEqual(entries["old"][0], ["Bring back to the board"])
        pressed = result["pressed"]
        # Each opens the menu, runs its own handler, and the menu closes.
        self.assertEqual(pressed["remind"], [[True, True], True])
        self.assertEqual(pressed["under"], [[True, True], True])
        self.assertEqual(pressed["schedule"], [[True, True], True])
        self.assertEqual(pressed["unblock"][0][0], True)
        self.assertIn(["unblock", {"card": "blk"}], result["calls"])
        self.assertIn(["update streams/fin", {"archived": True}], result["calls"])
        self.assertIn(["update streams/old", {"archived": False}], result["calls"])

    team = test_team3_page.PageChromeTest.team

    def test_the_menu_stays_in_view_at_the_bottom_and_escape_and_the_keyboard_work(self):
        blocks = [{"t": "p", "v": "A long card, line %d." % n} for n in range(80)]
        result = self.probe({"docs": {"streams": [card("long", 1, "idle", blocks=blocks)]}, "folds": []}, """
byId("head-long").click(); await wait(50);
window.scrollTo(0, 600); await wait(50);
const trigger = byId("actions-long"), menu = () => byId("actionsmenu-long");
const result = { bar: Math.round(trigger.getBoundingClientRect().bottom) <= innerHeight && trigger.getBoundingClientRect().bottom > innerHeight - 80 };
trigger.focus(); trigger.click(); await wait(50);
const r = menu().getBoundingClientRect();
result.open = { up: menu().classList.contains("up"), inView: r.top >= 0 && r.bottom <= innerHeight, expanded: byId("actions-long").getAttribute("aria-expanded"), focus: document.activeElement.textContent };
key(menu(), "ArrowDown"); result.down = document.activeElement.textContent;
key(menu(), "ArrowUp"); result.up = document.activeElement.textContent;
key(document.activeElement, "Escape"); await wait(30);
result.escape = [menu().hidden, document.activeElement.id];
byId("actions-long").click(); await wait(30);
document.body.click(); await wait(30);
result.outside = menu().hidden;
finish(result);
""")
        self.assertTrue(result["bar"])
        self.assertEqual(result["open"], {"up": True, "inView": True, "expanded": "true", "focus": "Remind me"})
        self.assertEqual((result["down"], result["up"]), ("Move under...", "Remind me"))
        self.assertEqual(result["escape"], [True, "actions-long"])
        self.assertTrue(result["outside"])

    def test_deadline_and_area_are_menu_entries_that_write_the_same_fields(self):
        streams = [card("mine", 1, "running")]
        result = self.probe({"docs": {"streams": streams}}, """
byId("head-mine").click(); await wait(50);
const result = { body: [!!byId("deadline-mine"), !!byId("area-mine"), !!document.querySelector(".planrow")] };
button(byId("actionsmenu-mine"), "Deadline...").click(); await wait(50);
result.deadline = [document.activeElement.id, byId("deadline-mine").type, byId("actionsmenu-mine").hidden];
byId("deadline-mine").value = "2027-02-01"; byId("deadline-mine").dispatchEvent(new Event("change")); await wait(50);
button(byId("actionsmenu-mine"), "Area...").click(); await wait(50);
result.area = [document.activeElement.id, !!byId("deadline-mine")];
byId("area-mine").value = " Lab "; byId("area-mine").dispatchEvent(new Event("change")); await wait(50);
key(byId("area-mine"), "Escape"); await wait(30);
result.closed = [!!byId("area-mine"), document.activeElement.id];
finish(result);
""")
        self.assertEqual(result["body"], [False, False, False])
        self.assertEqual(result["deadline"], ["deadline-mine", "date", True])
        self.assertEqual(result["area"], ["area-mine", False])
        self.assertEqual(result["closed"], [False, "actions-mine"])
        writes = [c[1][0] for c in result["calls"] if c[0] == "batch"]
        self.assertEqual([(w["op"], w["doc_id"], {k: v for k, v in w["data"].items() if k in ("deadline", "area")}) for w in writes],
                         [("update", "mine", {"deadline": "2027-02-01"}), ("update", "mine", {"area": "Lab"})])

    def test_the_menu_gives_the_focus_back_and_takes_arrow_down_from_its_button(self):
        streams = [card("mine", 1, "idle"), card("blk", 2, "blocked", blocked="Waiting")]
        result = self.probe({"docs": {"streams": streams}, "listening": {"sessions": ["home", "zed"], "home": "home"}, "folds": []}, """
window.board.moveToSession = async (id, to) => { calls.push(["moveToSession", [id, to]]); return {}; };
let answer; window.board.team.unblock = () => new Promise(done => { answer = done; });
byId("head-mine").click(); byId("head-blk").click(); await wait(50);
const focus = () => document.activeElement === document.body ? "body" : document.activeElement.id || document.activeElement.textContent;
const text = () => document.activeElement.textContent;
const press = async (id, label) => { const b = byId("actions-" + id); b.focus(); b.click(); await wait(30); const e = button(byId("actionsmenu-" + id), label); e.focus(); e.click(); await wait(30); };
const result = {};
// The arrows: from the button into the menu, and inside it, also after a render.
byId("actions-mine").focus(); key(byId("actions-mine"), "ArrowDown"); result.closed = focus();
byId("actions-mine").dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 })); await wait(30); result.mouse = focus();
key(document.activeElement, "ArrowDown"); result.first = text();
key(document.activeElement, "ArrowDown"); result.second = text();
render(); result.rendered = text();
key(document.activeElement, "ArrowUp"); result.back = text();
key(document.activeElement, "Escape"); await wait(30);
await press("mine", "Move under..."); result.under = focus();
await press("mine", "Area..."); result.area = focus();
await press("mine", "Remind me"); result.remind = focus();
await press("mine", "Move to session..."); result.session = focus();
button(byId("movesession-mine").closest(".teamform"), "Cancel").focus(); button(byId("movesession-mine").closest(".teamform"), "Cancel").click(); await wait(30); result.cancelled = focus();
await press("mine", "Move to session...");
const pick = byId("movesession-mine"); pick.value = "zed"; pick.dispatchEvent(new Event("change")); await wait(30);
const move = button(byId("movesession-mine").closest(".teamform"), "Move"); move.focus(); move.click(); await wait(50); result.moved = focus();
// Unblock stays disabled while the server has not answered, also in a menu opened again.
await press("blk", "Unblock"); result.unblock = focus();
const disabled = () => button(byId("actionsmenu-blk"), "Unblock").disabled;
byId("actions-blk").click(); await wait(30); result.disabled = [disabled()];
answer({}); await wait(30); result.disabled.push(disabled());
finish(result);
""")
        self.assertEqual((result["closed"], result["mouse"]), ("actions-mine", "actions-mine"))
        self.assertEqual((result["first"], result["second"], result["rendered"], result["back"]), ("Remind me", "Move under...", "Move under...", "Remind me"))
        # A form that takes the focus keeps it; after any other entry it is on the Actions button.
        self.assertEqual((result["area"], result["remind"]), ("area-mine", "remind-wait-mine"))
        for step, card_id in [("under", "mine"), ("session", "mine"), ("cancelled", "mine"), ("moved", "mine"), ("unblock", "blk")]:
            self.assertEqual(result[step], "actions-" + card_id, step)
        self.assertEqual(result["disabled"], [True, False])

    # With 0.38.0's sessions: Move to session... in the Actions menu, and the session tabs under Tabs, By session.

    def test_move_to_session_is_an_actions_entry_with_its_own_rule(self):
        streams = [card("mine", 1, "idle"), card("note-n1", 2, "incoming", team={"noteId": "n1", "role": "recipient", "from": {"id": "alice", "name": "Alice"}})]
        listening = {"sessions": ["home", "zed"], "home": "home"}
        result = self.probe({"docs": {"streams": streams}, "listening": listening, "folds": []}, """
const entries = (id) => byId("actionsmenu-" + id) ? buttons(byId("actionsmenu-" + id)) : [];
byId("head-mine").click(); byId("head-note-n1").click(); await wait(50);
const result = { without: entries("mine") };
window.board.moveToSession = async (id, to) => { calls.push(["moveToSession", [id, to]]); return {}; };
render(); await wait(30);
result.mine = entries("mine"); result.incoming = entries("note-n1");
byId("actions-mine").click(); await wait(30);
button(byId("actionsmenu-mine"), "Move to session...").click(); await wait(50);
result.form = [byId("notebar-mine").querySelector('[aria-label="Move to session"]') !== null, byId("actionsmenu-mine").hidden, entries("mine").includes("Move to session...")];
const pick = byId("movesession-mine"); pick.value = "zed"; pick.dispatchEvent(new Event("change")); await wait(30);
button(byId("notebar-mine"), "Move").click(); await wait(50);
finish(result);
""")
        # Only with the board server's moveToSession, never on a team note's card, and gone while its form is open.
        self.assertNotIn("Move to session...", result["without"])
        self.assertIn("Move to session...", result["mine"])
        self.assertNotIn("Move to session...", result["incoming"])
        self.assertEqual(result["form"], [True, True, False])
        self.assertIn(["moveToSession", ["mine", "zed"]], result["calls"])

    def test_session_tabs_with_their_record_show_by_session_only(self):
        streams = [card("a", 1, "you"), card("b", 2, "idle", owner="zed")]
        record = {"agent": "claude", "agentName": "Claude Code", "folder": "/work/proj", "stop": "2026-12-21T10:05:00Z",
                  "names": {"zed": {"listening": True, "since": "2026-12-21T10:00:00Z"}}}
        listening = {"sessions": ["home", "zed"], "home": "home", "records": {"abcdef1234567890": record}}
        result = self.probe({"docs": {"streams": streams}, "listening": listening, "folds": []}, """
const tabs = () => byId("sessionTabs").hidden ? null : [...byId("sessionTabs").querySelectorAll(".tab")].map(t => t.id);
const result = { none: tabs() };
document.querySelector('[data-tabs-choice="session"]').click(); await wait(30);
result.session = tabs();
result.info = [...byId("sessionTabs").querySelectorAll(".infobtn")].map(b => b.getAttribute("aria-label"));
result.hover = byId("sessiontab-zed").title;
byId("sessiontab-zed").click(); await wait(30);
result.zed = shown();
result.chips = [...document.querySelectorAll("#streams .chip.owner")].map(c => c.textContent);
document.querySelector('[data-tabs-choice="area"]').click(); await wait(30);
result.area = [tabs(), byId("areaTabs").hidden, shown()];
finish(result);
""")
        self.assertIsNone(result["none"])
        self.assertEqual(result["session"], ["sessiontab-*", "sessiontab-home", "sessiontab-zed"])
        self.assertEqual(result["info"], ["The conversation of session zed"])
        self.assertTrue(result["hover"].startswith("abcdef12 · Claude Code · listening since"), result["hover"])
        self.assertEqual(result["zed"], ["b"])
        self.assertEqual(result["chips"], ["zed"])
        # By area the session tabs go, and so does the chosen session's filter.
        self.assertEqual(result["area"], [None, False, ["a", "b"]])

    # 8. Text boxes.

    def test_a_dragged_text_box_size_is_kept_after_a_render_and_every_box_has_a_grip(self):
        streams = [card("t", 1, "you")]
        items = [{"id": "i1", "stream": "t", "status": "open", "askedBy": "claude", "title": "Which way?"}]
        result = self.probe({"docs": {"streams": streams, "items": items}}, """
byId("head-t").click(); await wait(50);
const ask = byId("ask-t"), reply = byId("reply-i1");
const result = { look: [...document.querySelectorAll("#streams textarea")].map(t => { const s = getComputedStyle(t); return [t.id, s.resize, s.maxWidth, s.backgroundImage.startsWith("linear-gradient")]; }) };
const row = ask.closest(".noterow").getBoundingClientRect(), full = Math.round(ask.getBoundingClientRect().width);
// The browser writes a dragged size on the box's style.
ask.style.width = "300px"; ask.style.height = "140px"; reply.style.height = "120px"; await wait(100);
result.atOnce = [full > 300, Math.round(ask.getBoundingClientRect().width)];
render(); await wait(50);
const again = byId("ask-t");
result.kept = [again !== ask, again.style.width, again.style.height, Math.round(again.getBoundingClientRect().width), byId("reply-i1").style.height];
// Wider than the room beside Send and Actions: the buttons go to the next line, the box stays inside its row.
again.style.width = Math.round(row.width) + "px"; await wait(100); render(); await wait(50);
const wide = byId("ask-t").getBoundingClientRect(), send = button(byId("notebar-t").querySelector(".noterow"), "Send").getBoundingClientRect();
result.wide = [wide.right <= row.right + 1, send.top >= wide.bottom - 1];
// The corner's mark in the muted colour, in light and dark.
const mark = () => getComputedStyle(byId("ask-t")).backgroundImage;
document.documentElement.dataset.theme = "light"; const light = mark();
document.documentElement.dataset.theme = "dark"; const dark = mark();
result.themes = light !== dark;
finish(result);
""")
        for box_id, resize, max_width, mark in result["look"]:
            self.assertEqual((resize, max_width, mark), ("both", "100%", True), box_id)
        self.assertEqual({r[0] for r in result["look"]}, {"ask-t", "reply-i1"})
        # A width narrower than the stretched box shows before any render.
        self.assertEqual(result["atOnce"], [True, 300])
        self.assertEqual(result["kept"], [True, "300px", "140px", 300, "120px"])
        self.assertEqual(result["wide"], [True, True])
        self.assertTrue(result["themes"])


@unittest.skipUnless(NODE, "needs node to run the page's code")
class LayoutCodeTest(unittest.TestCase):
    run_page_code = test_board.PageCodeTest.run_page_code

    def test_stored_folds_default_to_idle_and_parked(self):
        page = PAGE.read_text()
        consts = [line for line in page.splitlines() if line.startswith("const FOLDED_DEFAULT")]
        script = "\n".join(consts) + "\n" + page_function("storedFolds", page) + """
let stored = {};
globalThis.localStorage = { getItem: (k) => k in stored ? stored[k] : null };
const none = storedFolds();
stored["board-folded-states"] = "[]"; const empty = storedFolds();
stored["board-folded-states"] = '["running"]'; const one = storedFolds();
stored["board-folded-states"] = "not json"; const broken = storedFolds();
stored["board-folded-states"] = '{"a": 1}'; const other = storedFolds();
console.log(JSON.stringify({ none, empty, one, broken, other }));
"""
        self.assertEqual(self.run_page_code(script), {"none": ["idle", "parked"], "empty": [], "one": ["running"], "broken": ["idle", "parked"], "other": ["idle", "parked"]})


if __name__ == "__main__":
    unittest.main()
