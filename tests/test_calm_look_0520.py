"""Tests of 0.52.0's calmer look: the three rows of a card, its chips and pills, the tabs with the panel behind their i, the header's
agents, and the same room around the title line on Board and Team. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_calm_look_0520.py
"""

import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import test_board
import test_layout_0380
import test_slim_0511
import test_team3_page
import test_watch
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

NEWS = {"readAt": "2026-11-01T10:00:00Z"}
LONG = "Look at the two old credentials, write to everybody who used them, and switch both off when nobody needs them any more, one after the other"
REPEAT = {"every": "daily", "at": "08:30", "tz": "UTC", "paused": False}
AREAS = {"id": "areas", "areas": [{"id": "lab", "name": "Lab", "session": "home"}, {"id": "docs", "name": "Docs", "session": "docs"}]}


def ask(id, stream, **extra):
    return dict({"id": id, "stream": stream, "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "order": 1, "n": 1}, **extra)


# A page with a mouse, and one on a touch screen: a machine without a mouse would say "hover: none" by itself.
MOUSE = ("--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4",)
TOUCH = ("--blink-settings=primaryHoverType=1,availableHoverTypes=1,primaryPointerType=2,availablePointerTypes=2",)


# A card of every kind that could start its title somewhere else.
KINDS = [dict(card("new", 1, "running", title=LONG, area="Lab"), **NEWS), card("asks", 2, "you", area="Lab"), dict(card("both", 3, "idle"), **NEWS), card("child", 1, "idle", sub=1, parent="new", formerNo="W57"),
         card("often", 4, "parked", due="2027-01-01T08:30:00Z", repeat=REPEAT), card("parked", 5, "parked", waitingOn="a run", due="2027-01-01T09:00:00Z", atDue="check"),
         card("stuck", 6, "blocked", blocked="Waiting on Mia"), card("late", 7, "running", deadline="2026-11-01", title=LONG, area="Lab"), card("done", 8, "done", title=LONG), dict(card("bare", 0, "idle"), no=None),
         card("note-n1", 9, "incoming", team={"noteId": "n1", "role": "recipient", "area": "Platform", "from": {"id": "alice", "name": "Alice"}}), card("old", 10, "done", archived=True, title=LONG)]
ASKS = [ask("a1", "asks"), ask("a2", "both"), ask("a3", "both")]

LOOK = """
const box = (e) => e.getBoundingClientRect(), near = (a, b) => Math.abs(a - b) < 0.6;
const texts = (root, name) => [...root.querySelectorAll(name)].map(e => e.textContent);
// Where the titles start, per list: the archive's cards have no group's band beside them.
const lefts = (roots, name) => ["#archive, #splitList .fold", ""].map(archive => new Set(roots.filter(r => !!r.closest("#archive, #splitList .fold") === !!archive).map(r => Math.round(10 * box(r.querySelector(name)).left) / 10)).size);
const lines = (e) => Math.round(e.offsetHeight / parseFloat(getComputedStyle(e).lineHeight));
// What is wrong with one card's head or one row of the list: parts over each other, out of it, or not at the right.
const wrongIn = (root, titleName) => {
  const wrong = [], edge = box(root), title = root.querySelector(titleName), number = root.querySelector(".numbered"), date = root.querySelector(".chiprow > .stream-meta"), chips = root.querySelector(".chips");
  const text = title.querySelector(".titletext"), tail = title.querySelector(".titletail");
  if (text && tail && box(text).right > box(tail).left + 0.6) wrong.push("the title is over its buttons");
  if (box(title).right > box(number).left) wrong.push("the title is over the number");
  if (!near(box(number).right, box(date).right)) wrong.push("the number and the date do not end at the same place");
  // On a card too narrow for both the date is under the chips.
  if (box(chips).right > box(date).left && box(chips).bottom > box(date).top + 0.6) wrong.push("the chips are over the date");
  const pill = chips.querySelector(".pill"); if (pill.scrollWidth > pill.clientWidth + 1) wrong.push("the state is cut");
  if (box(root.querySelector(".toprow")).bottom > box(root.querySelector(".chiprow")).top + 0.6) wrong.push("the title is over the chips");
  for (const e of root.querySelectorAll(".toprow *, .chiprow, .chips, .chips > *")) if (box(e).width && box(e).right > edge.right + 0.6 && !e.closest(".splitrow .chips > *, .titletext")) wrong.push("out of the head: " + e.className);
  return wrong;
};
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class CalmLookTest(unittest.TestCase):
    def probe(self, width, script, streams=KINDS, items=ASKS, meta=(AREAS,), sessions=("home", "docs"), flags=MOUSE, **more):
        fixture = dict({"docs": {"streams": list(streams), "items": list(items), "talk": [], "meta": [{"id": "settings"}, *meta]},
                        "listening": {"sessions": list(sessions), "home": "home"}, "folds": []}, **more)
        result = probe_in_frame(self, width, fixture, LOOK + script, ["--virtual-time-budget=120000", *flags])
        result.pop("calls")
        return result


class RowsTest(CalmLookTest):
    """1. The title, the chips, the relations."""

    def test_every_title_starts_at_the_same_place_and_nothing_overlaps(self):
        for width in (1280, 900, 430):
            result = self.probe(width, """
byId("archiveFold").open = true; const out = {};
for (const size of [100, 150]) for (const hand of [false, true]) {
  applySize(size); manualOn = hand; render(); await wait(30);
  const heads = [...document.querySelectorAll(".stream-head")];
  out[size + (hand ? " by hand" : "")] = { heads: heads.length, grips: document.querySelectorAll(".grip").length, lefts: lefts(heads, ".stream-title"),
    wrong: heads.flatMap(h => wrongIn(h, ".stream-title").map(w => h.id + ": " + w)), notOneLine: heads.filter(h => lines(h.querySelector(".stream-title")) !== 1).map(h => h.id),
    under: heads.filter(h => ["chiprow", "relations"].some(n => h.querySelector("." + n) && !near(box(h.querySelector("." + n)).left, box(h.querySelector(".stream-title")).left))).map(h => h.id), wide: document.documentElement.scrollWidth - innerWidth };
}
// Open and being renamed, in the same list.
applySize(100); expanded.new = true; renaming.asks = "Card asks"; render(); await wait(30);
out.lefts = lefts([...document.querySelectorAll(".stream-head")], ".stream-title"); finish(out);
""")
            self.assertEqual(result.pop("lefts"), [1, 1], width)
            for case, look in result.items():
                with self.subTest(width=width, case=case):
                    self.assertEqual((look["heads"], look["grips"] > 0), (len(KINDS), True))
                    self.assertEqual((look["lefts"], look["wrong"], look["notOneLine"], look["under"], look["wide"]), ([1, 1], [], [], [], 0), look)

    def test_the_rows_of_the_list_too(self):
        for width in (1280, 900):
            result = self.probe(width, """
setView("split"); byId("archiveFold").open = true; render(); const out = {};
for (const size of [100, 150]) { applySize(size); render(); if (!splitShown()) continue; for (const px of [500, 416, 320, 250, 200, 120]) {
  setListWidth(px); await wait(30); const rows = [...document.querySelectorAll(".splitrow")].filter(r => box(r).width), seen = (e) => box(e).width > 0;
  const titled = rows.filter(r => seen(r.querySelector(".rowtitle")));
  out[size + " " + px] = { rows: rows.length, lefts: lefts(titled, ".rowtitle"), wrong: px > 300 ? rows.flatMap(r => wrongIn(r, ".rowtitle").map(w => r.id + ": " + w)) : [],
    over: titled.filter(r => box(r.querySelector(".rowtitle")).right > box(r.querySelector(".numbered")).left + 0.6).map(r => r.id), numbers: rows.filter(r => r.querySelector(".wno") && !seen(r.querySelector(".wno"))).map(r => r.id) };
} }
finish(out);
""")
            self.assertGreater(len(result), 5)
            for case, look in result.items():
                with self.subTest(width=width, case=case):
                    self.assertEqual((look["rows"], look["lefts"], look["wrong"], look["over"], look["numbers"]), (len(KINDS), [1, 1] if not case.endswith(" 120") else [0, 1], [], [], []))

    def test_a_long_title_is_cut_and_wraps_on_the_open_card_only(self):
        result = self.probe(900, """
const cut = (e) => e.scrollWidth > e.clientWidth && getComputedStyle(e).textOverflow === "ellipsis", head = () => byId("head-new"), title = () => head().querySelector(".stream-title");
const out = { closed: [cut(title().querySelector(".titletext")), lines(title()), title().title], pen: box(head().querySelector(".titlepen")).right <= box(head().querySelector(".numbered")).left };
head().click(); await wait(30); out.open = [lines(title()) > 1, title().textContent, title().scrollWidth <= title().clientWidth + 1, title().title.split("\\n")[0]];
head().click(); await wait(30); out.again = lines(title());
setView("split"); chooseCard("new"); render(); await wait(30); const row = byId("row-new").querySelector(".rowtitle");
finish(Object.assign(out, { row: [cut(row), lines(row), byId("row-new").title.split("\\n")[0]], pane: [lines(title()) > 1, title().textContent, getComputedStyle(title()).fontSize] }));
""")
        self.assertEqual((result["closed"], result["pen"]), ([True, 1, LONG], True))
        self.assertEqual((result["open"], result["again"]), ([True, LONG, True, LONG], 1))
        self.assertEqual((result["row"], result["pane"]), ([True, 1, LONG], [True, LONG, "19px"]))

    def test_the_order_of_the_rows_and_the_parent_is_a_link(self):
        result = self.probe(1280, """
const order = (root) => [...root.children].map(e => e.className.split(" ")[0]);
const child = byId("head-child"), out = { child: order(child), parked: order(byId("head-parked")), parent: child.querySelector(".relations").textContent, dot: byId("head-new").querySelector(".numbered").textContent };
child.querySelector(".relations .famlink").click(); await wait(300); out.followed = byId("head-new").getAttribute("aria-expanded");
setView("split"); await wait(30); chooseCard("child"); render(); await wait(30);
out.row = order(byId("row-child")); out.pane = order(byId("head-child"));
byId("row-child").querySelector(".relations .famlink").click(); await wait(300); out.chosen = chosenId; finish(out);
""")
        self.assertEqual(result["child"], ["grip", "toprow", "chiprow", "relations"])
        self.assertEqual((result["row"], result["pane"]), (["toprow", "chiprow", "relations"],) * 2)
        self.assertEqual(result["parked"], ["grip", "toprow", "chiprow", "stream-line"])
        self.assertEqual((result["parent"], result["followed"], result["chosen"]), ("Parent: W1 " + LONG, "true", "new"))

    def test_the_head_still_opens_renames_and_moves_and_a_match_stays_shown(self):
        result = self.probe(1280, """
const out = {}; byId("head-asks").querySelector(".chiprow").click(); await wait(30); out.open = byId("head-asks").getAttribute("aria-expanded");
byId("head-asks").querySelector(".numbered .wno").click(); await wait(30); out.number = byId("head-asks").getAttribute("aria-expanded");
byId("head-asks").querySelector(".titlepen:not(.titlearchive)").click(); await wait(30); const field = byId("rename-asks"); out.box = [document.activeElement === field, field.value];
key(field, "Escape"); await wait(30); out.kept = byId("head-asks").querySelector(".stream-title").textContent;
byId("head-asks").click(); await wait(30); out.shut = byId("head-asks").getAttribute("aria-expanded");
manualOn = true; state.meta = state.meta.concat({ id: "order", ids: ["new", "late"] }); render(); key(byId("grip-late"), "ArrowUp"); await wait(30);
const order = state.meta.find(m => m.id === "order").ids; out.moved = order.indexOf("late") < order.indexOf("new");
type(byId("boardSearch"), "a run"); await wait(300); out.head = byId("head-parked").querySelector(".searchline").textContent.length > 0;
setView("split"); await wait(30); const hit = byId("row-parked").querySelector(".hitcount"); out.row = [hit.textContent, box(hit).width > 0]; finish(out);
""")
        self.assertEqual((result["open"], result["number"], result["shut"]), ("true", "true", "false"))
        self.assertEqual((result["box"], result["kept"]), ([True, "Card asks"], "Card asks"))
        self.assertEqual((result["moved"], result["head"], result["row"]), (True, True, ["2 matches", True]))


class ChipsTest(CalmLookTest):
    """2. The dot, one yellow pill, the session's red chip, one area chip."""

    def test_new_is_a_dot_with_a_name(self):
        result = self.probe(1280, """
const look = (root) => [...root.querySelectorAll(".newdot")].map(d => [d.title, d.getAttribute("role"), d.getAttribute("aria-label"), d.nextElementSibling.className, box(d).width]);
const out = { news: look(byId("head-new")), read: look(byId("head-asks")), frame: byId("head-new").parentElement.className.includes(" unread"), weight: getComputedStyle(byId("head-new").querySelector(".stream-title")).fontWeight, words: document.querySelectorAll(".pill.new").length };
setView("split"); await wait(30); out.row = look(byId("row-new")); finish(out);
""")
        dot = [["New since you last read", "img", "New since you last read", "wno", 8]]
        self.assertEqual((result["news"], result["row"], result["read"]), (dot, dot, []))
        self.assertEqual((result["frame"], result["weight"], result["words"]), (True, "600", 0))

    def test_one_yellow_pill_for_each_card_that_asks(self):
        streams = [card("one", 1, "you"), card("two", 2, "you"), card("moved", 3, "running"), card("sent", 4, "you"), card("fin", 5, "you"), card("done", 6, "done"), card("quiet", 7, "you"),
                   card("note-n1", 8, "incoming", team={"noteId": "n1", "role": "recipient", "from": {"id": "alice", "name": "Alice"}})]
        items = [ask("a1", "one"), ask("a2", "two"), ask("a3", "two"), ask("a4", "moved"), ask("a5", "moved"), ask("a6", "sent"), ask("a7", "sent", status="answered", reply="Yes", repliedAt="2026-12-01T10:00:00Z"),
                 ask("a8", "fin", kind="action", options=["Read"], finish=True), ask("a9", "done"), ask("a10", "note-n1")]
        result = self.probe(1280, """
const ids = %s, pills = (root) => [...root.querySelectorAll(".pill")].map(p => p.textContent + (p.classList.contains("doing") ? " (small)" : "")), out = { heads: Object.fromEntries(ids.map(id => [id, pills(byId("head-" + id))])) };
setView("split"); await wait(30); out.rows = Object.fromEntries(ids.map(id => [id, pills(byId("row-" + id))])); finish(out);
""" % [c["id"] for c in streams], streams, items, meta=(), sessions=("home",))
        expected = {"one": ["your move"], "two": ["your move · 2"], "moved": ["your move · 2", "running (small)"], "sent": ["your move", "sent to Claude (small)"], "fin": ["finished, unread"],
                    "done": ["done", "your move"], "quiet": ["your move"], "note-n1": ["incoming"]}
        self.assertEqual(result["heads"], expected)
        self.assertEqual(result["rows"], expected)

    def test_a_red_chip_only_for_a_session_that_needs_a_look(self):
        streams = [card("mine", 1, "idle"), card("deaf", 2, "idle", owner="docs"), card("well", 3, "idle", owner="mia")]
        script = """
await wait(61000); render(); const chips = (root) => [...root.querySelectorAll(".chip.owner")].map(c => [c.textContent, c.title]), red = getComputedStyle(document.documentElement).getPropertyValue("--bad").trim(), out = {};
for (const id of ["mine", "deaf", "well"]) out[id] = chips(byId("head-" + id));
const chip = byId("head-deaf").querySelector(".chip.owner"), probe = document.createElement("i"); probe.style.color = red; document.body.append(probe);
out.red = chip && getComputedStyle(chip).color === getComputedStyle(probe).color; setView("split"); await wait(30); out.row = chips(byId("row-deaf")); finish(out);
"""
        result = self.probe(1280, script, streams, (), (), ("home", "mia"))
        away = [["docs not listening", "No waiter of docs is connected: replies wait until it listens again."]]
        self.assertEqual((result["mine"], result["well"], result["deaf"], result["row"], result["red"]), ([], [], away, away, True))
        # A board with one session says it in the header.
        alone = self.probe(1280, "await wait(61000); render(); finish({ chips: document.querySelectorAll('.chip.owner').length, header: byId('listening').textContent });", [card("mine", 1, "idle")], (), (), ())
        self.assertEqual(alone, {"chips": 0, "header": "not listening"})

    def test_one_area_chip_and_none_where_it_says_nothing(self):
        script = """
const tags = (root) => [...root.querySelectorAll(".areatag")].map(t => t.textContent), all = () => Object.fromEntries([...document.querySelectorAll("#streams .stream-head")].map(h => [h.id.slice(5), tags(h)]));
const out = { all: all() }; chooseTab("a:lab"); render(); out.lab = all(); chooseTab(null); setView("split"); await wait(30); out.row = tags(byId("row-asks")); finish(out);
"""
        streams = [card("asks", 1, "idle", area="Lab"), card("own", 2, "idle"), card("other", 3, "idle", owner="docs"), KINDS[-2]]
        labels = {"id": "sessionLabels", "labels": {"docs": "Writing"}}
        result = self.probe(1280, script, streams, (), (AREAS, labels))
        self.assertEqual(result["all"], {"asks": ["Lab"], "own": ["home"], "other": ["Writing"], "note-n1": ["from Alice's Platform"]})
        self.assertEqual((result["lab"], result["row"]), ({"asks": []}, ["Lab"]))
        alone = self.probe(1280, script, [card("asks", 1, "idle"), card("own", 2, "idle")], (), (), ("home",))
        self.assertEqual((alone["all"], alone["row"]), ({"asks": [], "own": []}, []))


RECORDS = {"5b1f3e62-aaaa": {"agent": "claude", "agentName": "Claude Code", "folder": "/work/docs", "names": {"docs": {"since": "2026-12-01T09:00:00Z", "heard": "2026-12-01T09:00:00Z", "listening": True}},
                             "repliesThroughHooks": True, "resume": "claude --resume 5b1f3e62-aaaa"}}
PANEL = """
const tab = (key) => byId("tab-" + key), info = (key) => byId("info-" + key), open = () => sessionDialog.open;
const facts_ = () => [...byId("placeFacts").children].map(e => e.textContent), actions = () => texts(byId("placeDo"), "button");
const bring = async (key) => { info(key).focus(); info(key).click(); await wait(30); }, press = async (id) => { byId(id).click(); await wait(50); }, at = () => document.activeElement.id;
const escape = async () => { key(document.activeElement, "Escape"); await wait(50); };
"""


class TabsTest(CalmLookTest):
    """3. A tab is its name, its count and its i. The rest is in the i's panel."""

    def test_the_i_shows_on_focus_or_a_touch_screen_and_moves_nothing(self):
        script = PANEL + """
const wrap = info("a:lab").parentElement, seen = () => getComputedStyle(info("a:lab")).opacity, widths = () => [...document.querySelectorAll("#boardTabs > *")].map(t => box(t).left).join();
const out = { tabs: [...document.querySelectorAll("#boardTabs .tab")].map(t => t.textContent), parts: [...wrap.children].map(e => e.className), rest: seen() }, before = widths();
tab("a:lab").focus({ focusVisible: true }); out.tabFocus = seen(); info("a:lab").focus({ focusVisible: true }); out.focus = seen(); info("a:lab").blur(); out.left = seen(); out.moved = widths() !== before;
out.rule = [...document.styleSheets].flatMap(s => [...s.cssRules]).some(r => /\\.sessiontab:hover \\.infobtn/.test(r.selectorText || "") && r.style.opacity === "1");
out.after = box(info("a:lab")).left >= box(tab("a:lab")).left && box(info("a:lab")).right <= box(wrap).right; finish(out);
"""
        mouse, touch = self.probe(1280, script), self.probe(1280, script, flags=TOUCH)
        self.assertEqual(mouse["tabs"], ["All2", "home1", "Lab1", "docs", "Docs"])
        self.assertEqual(mouse["parts"], ["tab hot", "infobtn"])
        self.assertEqual([mouse[k] for k in ("rest", "tabFocus", "focus", "left", "moved", "rule", "after")], ["0", "1", "1", "0", False, True, True])
        self.assertEqual((touch["rest"], touch["moved"]), ("1", False))

    def test_not_listening_stays_on_the_tab_in_red(self):
        result = self.probe(1280, PANEL + """
await wait(61000); render(); const mark = tab("s:docs").querySelector(".deafmark"), probe = document.createElement("i"); probe.style.color = "var(--bad)"; document.body.append(probe);
const red = getComputedStyle(mark).color === getComputedStyle(probe).color; await bring("s:docs"); const err = byId("placeFacts").querySelector(".err");
finish({ words: mark.textContent, red, facts: facts_(), err: err && err.textContent });
""", [card("deaf", 2, "idle", owner="docs")], (), (), ("home",))
        self.assertEqual((result["words"], result["red"]), ("not listening", True))
        self.assertEqual((result["facts"], result["err"]), (["Session", "docs, not listening", "Cards", "1 open"], "not listening"))

    def test_what_the_panel_says_and_offers(self):
        result = self.probe(1280, PANEL + """
listening.records = %s; render(); const out = {};
for (const key of ["a:lab", "a:docs", "s:docs", "s:"]) { await bring(key); const p = box(sessionDialog), t = box(info(key).parentElement);
  out[key] = { title: byId("sessionTitle").textContent, facts: facts_(), actions: actions(), body: byId("sessionBody").innerText.replace(/\\s+/g, " "), under: p.top >= t.bottom && p.top - t.bottom < 12 && near(p.left, t.left), label: info(key).getAttribute("aria-label"), expanded: info(key).getAttribute("aria-expanded"), focus: at() };
  await escape(); }
finish(out);
""" % json.dumps(RECORDS))
        lab, docs, session, home = (result[key] for key in ("a:lab", "a:docs", "s:docs", "s:"))
        self.assertEqual((lab["title"], lab["facts"], lab["actions"], lab["body"]), ("Lab", ["Run by", "home, listening", "Cards", "3 open, 1 needs you"], ["Rename", "Give to another session", "Remove board"], ""))
        self.assertEqual((docs["title"], docs["facts"]), ("Docs", ["Run by", "docs, listening", "Cards", "0 open"]))
        self.assertEqual((session["title"], session["facts"], session["actions"]), ("docs", ["Session", "docs, listening", "Cards", "0 open"], ["Rename", "Remove session"]))
        for words in ("5b1f3e62-aaaa", "Claude Code", "/work/docs", "claude --resume 5b1f3e62-aaaa"):
            self.assertIn(words, session["body"])
        self.assertEqual((home["facts"][3], home["actions"], home["body"]), ("8 open, 1 needs you", ["Rename"], "No conversation is recorded for this session yet."))    # the home session's tab never closes
        for look in result.values():
            self.assertEqual((look["under"], look["expanded"], look["focus"]), (True, "true", "sessionDialog"))
        self.assertEqual((lab["label"], session["label"]), ("About the board Lab", "About session docs"))

    def test_the_keyboard_and_a_click_beside_it_close_it_and_go_back_to_the_i(self):
        result = self.probe(1280, PANEL + """
const out = {}; await bring("a:lab"); await escape(); out.plain = [open(), at()];
await bring("a:lab"); await press("arearename-lab"); type(byId("areachange-lab"), "Half"); out.typing = [at(), sessionDialog.contains(document.activeElement)]; render(); out.redrawn = [at(), byId("areachange-lab").value]; await escape(); out.form = [open(), at(), areaChange];
await bring("s:docs"); await press("tabrename-docs"); type(byId("sessionlabel-docs"), "Half"); await escape(); await wait(50); out.label = [open(), at(), Object.keys(relabeling).length, calls.filter(c => c[0] === "batch").length];
await bring("s:docs"); await press("tabclose-docs"); out.ask = [document.querySelector("#placeDo .tabask").textContent, at()]; await press("tabclose-cancel"); out.cancel = [open(), at(), actions()];
const r = box(sessionDialog); const pressAt = (x) => { for (const type of ["pointerdown", "click"]) sessionDialog.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX: x, clientY: r.top + 4 })); };
pressAt(r.left + 4); out.inside = open(); pressAt(r.right + 40); await wait(50); out.beside = [open(), at()];
await bring("a:lab"); await press("placeShut"); await wait(50); out.x = [open(), at()];
finish(out);
""")
        shut = [False, "info-a:lab"]
        self.assertEqual((result["plain"], result["beside"]), (shut, [False, "info-s:docs"]))
        self.assertEqual(result["x"], shut)
        self.assertEqual((result["typing"], result["redrawn"], result["form"]), (["areachange-lab", True], ["areachange-lab", "Half"], shut + [None]))
        self.assertEqual(result["label"], [False, "info-s:docs", 0, 0])
        self.assertEqual((result["ask"][1], result["cancel"], result["inside"]), ("tabclose-cancel", [True, "tabclose-docs", ["Rename", "Remove session"]], True))
        self.assertTrue(result["ask"][0].startswith("docs still runs Docs."), result["ask"])

    def test_a_close_by_the_browser_puts_all_back_too(self):
        """As with the back gesture of a phone. The browser tells of it with its next frame, and draws none under virtual time."""
        fixture = {"docs": {"streams": KINDS, "items": ASKS, "talk": [], "meta": [{"id": "settings"}, AREAS]}, "listening": {"sessions": ["home", "docs"], "home": "home"}}
        result = test_layout_0380.LayoutChromeTest.probe_in_real_time(self, 1280, fixture, LOOK + PANEL + """
await bring("a:lab"); await press("arearename-lab"); sessionDialog.close(); await wait(300); finish({ closed: [open(), at(), panelKey, areaChange] });""")
        self.assertEqual(result["closed"], [False, "info-a:lab", None, None])

    def test_its_actions_write_what_the_tab_s_wrote(self):
        result = self.probe(1280, PANEL + """
const wrote = () => calls.filter(c => c[0] === "changeAreas").map(c => c[1]), out = {}; window.board.changeAreas = async (body) => { calls.push(["changeAreas", body]); if (body.action === "close") { state.meta = state.meta.filter(m => m.id !== "areas"); render(); } return {}; };
await bring("a:lab"); await press("arearename-lab"); type(byId("areachange-lab"), "Works"); await press("areachange-go"); out.renamed = [open(), at()];
await press("areagive-lab"); const pick = byId("areachange-lab"); pick.value = "docs"; pick.dispatchEvent(new Event("change")); await wait(30); out.says = document.querySelector("#placeDo .tabask span").textContent; await press("areachange-go"); out.given = open();
await press("areaclose-lab"); out.asks = document.querySelector("#placeDo .tabask span").textContent; await press("areachange-go"); await wait(50); out.closed = [open(), at()];
await bring("s:docs"); await press("tabrename-docs"); type(byId("sessionlabel-docs"), "Writing"); key(byId("sessionlabel-docs"), "Enter"); out.label = [open(), at(), !!byId("sessionlabel-docs")]; await wait(50);
finish(Object.assign(out, { wrote: wrote(), labels: calls.filter(c => c[0] === "batch").map(c => c[1][0].data.labels) }));
""")
        self.assertEqual((result["label"], result["labels"]), ([True, "tabrename-docs", False], [{"docs": "Writing"}]))
        self.assertEqual(result["wrote"], [{"action": "rename", "id": "lab", "name": "Works"}, {"action": "give", "id": "lab", "session": "docs"}, {"action": "close", "id": "lab"}])
        self.assertEqual((result["renamed"], result["given"], result["closed"]), ([True, "arearename-lab"], True, [False, "tab-*"]))
        self.assertTrue(result["says"].startswith("docs runs Lab then.") and result["asks"].startswith("Remove the board Lab?"), result)

    def test_it_stays_inside_a_narrow_or_enlarged_page(self):
        for width, size in ((430, 100), (430, 150), (900, 150)):
            result = self.probe(width, PANEL + """
applySize(%d); listening.records = %s; render(); const out = [];
for (const b of document.querySelectorAll("#boardTabs .infobtn")) { b.click(); await wait(30); const r = box(sessionDialog); out.push([b.id, r.left >= 0, r.right <= innerWidth + 0.5, r.bottom <= innerHeight + 0.5, r.height > 60]); closePlacePanel(); }
finish({ out });
""" % (size, json.dumps(RECORDS)))
            self.assertEqual([look for look in result["out"] if not all(look[1:])], [], (width, size))
            self.assertEqual(len(result["out"]), 4)

    def test_without_tabs_the_i_is_in_the_header(self):
        result = self.probe(1280, PANEL + """
listening.records = { "s-1": Object.assign({}, Object.values(%s)[0], { names: { home: { since: "2026-12-01T09:00:00Z", heard: "2026-12-01T09:00:00Z" } } }) }; render();
const out = { tabs: byId("boardTabs").hidden, seen: box(byId("homeInfo")).width > 0 }; byId("homeInfo").click(); await wait(30);
Object.assign(out, { facts: facts_(), actions: actions(), folder: byId("sessionBody").textContent.includes("/work/docs") }); await escape(); finish(Object.assign(out, { closed: [open(), at()] }));
""" % json.dumps(RECORDS), [card("w1", 1, "idle")], (), (), ("home",))
        self.assertEqual(result, {"tabs": True, "seen": True, "facts": ["Session", "home, listening", "Cards", "1 open"], "actions": [], "folder": True, "closed": [False, "homeInfo"]})


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class HeaderTest(unittest.TestCase):
    """4. The agents by name while there is room, then by two letters."""

    limit, usage, four_agents, probe = (getattr(test_slim_0511.HeaderTest, name) for name in ("limit", "usage", "four_agents", "probe"))

    def test_the_names_give_way_after_the_time_and_before_the_signs(self):
        result = self.probe(1800, """
const names = () => [...document.querySelectorAll(".usagestrip .agentname")].filter(seen).map(e => e.textContent), letters = () => [...document.querySelectorAll(".usagestrip .agentbox")].filter(seen).map(e => e.textContent), steps = [];
draw({ clocks: false }); document.querySelector(".wrap").style.maxWidth = "none";
for (let width = 1700; width > 400; width -= 6) {
  document.querySelector(".wrap").style.width = width + "px"; fitHeader();
  const now = [seen(byId("clock")), names().join(), letters().join(), !top_.classList.contains("signs")]; if (JSON.stringify(steps[steps.length - 1]) !== JSON.stringify(now)) steps.push(now);
}
finish({ steps: steps.slice(0, 5), curve: document.querySelectorAll(".usagestrip .bars").length, panel: (showUsage(true), !!byId("usagePanel").querySelector(".usehours")) });
""")
        names, letters = "Claude,Codex,Antigravity,Bob", "Cl,Cx,An,Bo"
        self.assertEqual(result["steps"][:4], [[True, names, "", True], [False, names, "", True], [False, "", letters, True], [False, "", letters, False]])
        self.assertEqual((result["curve"], result["panel"]), (0, True))     # the last hours are in the panel only

    def test_a_thin_line_stands_between_two_agents(self):
        result = self.probe(1440, """
const look = () => [...document.querySelectorAll(".usagestrip > span")].filter(seen).map(s => parseFloat(getComputedStyle(s).borderLeftWidth)), out = {};
draw({}); out.four = look(); draw({ agents: 1 }); out.one = look(); draw({}); top_.classList.add("nonames", "signs", "noml"); out.kept = look(); top_.classList.add("nousage"); out.icon = look(); finish(out);
""")
        self.assertEqual({key: result[key] for key in ("four", "one", "kept", "icon")}, {"four": [0, 1, 1, 1], "one": [0], "kept": [0], "icon": [0]})


class SpacingTest(CalmLookTest):
    """5. The room above and below the title's line, and down to the content."""

    ROOM = """
// In the page's own pixels: the top of the title, the line under it, the first thing below the header.
const room = () => {
  const zoom = pageZoom(), head = box(document.querySelector("header.top")), title = box(byId("boardTitle")), below = [...document.querySelector(".wrap").children].slice(1).find(e => box(e).height > 0);
  return [title.top, head.bottom - title.bottom, box(below).top - head.bottom].map(v => Math.round(v / zoom * 100) / 100).concat(below.id || below.className);
};
const team_ = async (on) => { showTeamPage(on); await wait(50); window.scrollTo(0, 0); };
"""

    def test_it_is_the_same_on_board_and_team_in_both_views(self):
        for width in (1280, 900):
            result = self.probe(width, self.ROOM + """
const out = {};
for (const size of [100, 150]) for (const view of ["stacked", "split"]) for (const tabs of [true, false]) for (const sticky of [true, false]) {
  applySize(size); byId("pageHead").classList.toggle("sticky", sticky); state.streams = tabs ? STREAMS : STREAMS.filter(s => !s.owner && !s.area); listening.sessions = tabs ? ["home", "docs"] : ["home"]; state.meta = tabs ? META : [];
  setView(view); await wait(30); window.scrollTo(0, 0); const board = room(); await team_(true); const team = room(); await team_(false);
  out[[size, view, tabs ? "tabs" : "no tabs", sticky ? "in view" : "scrolls"].join(", ")] = { board, team, back: room() };
}
finish(out);
""".replace("const out", "const STREAMS = state.streams, META = state.meta, out", 1), [*KINDS, card("other", 12, "idle", owner="docs")])
            self.assertEqual(len(result), 16)
            for case, look in result.items():
                with self.subTest(width=width, case=case):
                    self.assertEqual(look["team"][:3], look["board"][:3])
                    self.assertEqual((look["back"], look["team"][3]), (look["board"], "teamSec" if "no tabs" in case else "boardTabs"))  # the tabs stay on the team's page
                    self.assertNotEqual(look["board"][3], "teamSec")
                    # 0.51.1 had 28 px or more above the title.
                    self.assertLessEqual(look["board"][0], 18)


class ReviewTest(CalmLookTest):
    """What the review of 0.52.0 found."""

    # The server's answer to a write and the change that comes back to every page arrive in either order.
    ECHO = """
const later = (fn) => setTimeout(fn, 40), out = {};
const setLabels = (labels) => { state.meta = state.meta.filter(m => m.id !== "sessionLabels").concat({ id: "sessionLabels", labels }); render(); };
const setName = (name) => { state.meta = state.meta.map(m => m.id === "areas" ? Object.assign({}, m, { areas: m.areas.map(a => a.id === "lab" ? Object.assign({}, a, { name }) : a) }) : m); render(); };
const wrote = () => calls.filter(c => c[0] === "batch" || c[0] === "changeAreas").length;
"""

    def test_rename_offers_the_new_name_whichever_comes_first(self):
        result = self.probe(1280, PANEL + self.ECHO + """
for (const first of ["echo", "answer"]) {
  setLabels({}); setName("Lab"); calls.length = 0;
  state.db.batch = async (writes) => { calls.push(["batch", writes]); const echo = () => setLabels(writes[0].data.labels); if (first === "echo") echo(); else later(echo); };
  window.board.changeAreas = async (body) => { calls.push(["changeAreas", body]); if (first === "echo") setName(body.name); else later(() => setName(body.name)); return {}; };
  await bring("s:docs"); await press("tabrename-docs"); type(byId("sessionlabel-docs"), "Writing"); key(byId("sessionlabel-docs"), "Enter"); await wait(100);
  await press("tabrename-docs"); const label = byId("sessionlabel-docs").value; key(byId("sessionlabel-docs"), "Enter"); await wait(100); await escape();
  await bring("a:lab"); await press("arearename-lab"); type(byId("areachange-lab"), "Works"); await press("areachange-go"); await wait(100);
  await press("arearename-lab"); const name = byId("areachange-lab").value; await press("areachange-go"); await wait(100); await escape();
  out[first] = [label, name, wrote()];
}
finish(out);
""")
        self.assertEqual(result, {"echo": ["Writing", "Works", 2], "answer": ["Writing", "Works", 2]})

    def test_a_name_left_as_it_was_is_not_written_over_a_newer_one(self):
        """The box was opened before the change came in, from this page's own write or from another window."""
        result = self.probe(1280, PANEL + self.ECHO + """
await bring("s:docs"); await press("tabrename-docs"); setLabels({ docs: "Writing" }); out.label = byId("sessionlabel-docs").value; key(byId("sessionlabel-docs"), "Enter"); await wait(100); await escape();
await bring("a:lab"); await press("arearename-lab"); setName("Works"); out.name = byId("areachange-lab").value; await press("areachange-go"); await wait(100); await escape();
finish(Object.assign(out, { wrote: wrote() }));
""")
        self.assertEqual(result, {"label": "docs", "name": "Lab", "wrote": 0})

    def test_on_a_tab_only_that_area_has_no_chip(self):
        streams = [card("own", 1, "idle"), card("lab", 2, "idle", area="Lab"), card("stray", 3, "idle", area="Old tag"), card("other", 4, "idle", owner="docs", area="Old tag")]
        result = self.probe(1280, """
const tags = () => Object.fromEntries([...document.querySelectorAll("#streams .stream-head")].map(h => [h.id.slice(5), texts(h, ".areatag")])), out = {};
for (const key of [null, "s:", "a:lab", "s:docs"]) { chooseTab(key); render(); out[key || "all"] = tags(); } finish(out);
""", streams, ())
        self.assertEqual(result, {"all": {"own": ["home"], "lab": ["Lab"], "stray": ["Old tag"], "other": ["Old tag"]}, "s:": {"own": [], "stray": ["Old tag"]}, "a:lab": {"lab": []}, "s:docs": {"other": ["Old tag"]}})

    # The session named here does not listen: 61 s after the page opened it is marked so.
    DEAF = """
await wait(61000); render(); await wait(30);
// All of a node's box is inside its row's line of chips.
const whole = (e, box_) => { const r = box(e), b = box(box_); return r.width > 0 && r.left >= b.left - 0.6 && r.right <= b.right + 0.6 && r.top >= b.top - 0.6 && r.bottom <= b.bottom + 1.6; };
const uncut = (e) => e.scrollWidth <= e.clientWidth + 1;
"""

    def test_the_red_chip_outlasts_the_area_and_the_small_pill_in_the_list(self):
        streams = [card("w1", 1, "parked", owner="docs", area="A rather long area name"), card("w2", 2, "blocked", owner="docs", area="Docs")]
        items = [ask("a1", "w1"), ask("a2", "w1"), ask("a3", "w2")]
        result = self.probe(1280, self.DEAF + """
setView("split"); const out = {};
for (const px of [560, 416, 400, 320, 250]) { setListWidth(px); await wait(30); for (const id of ["w1", "w2"]) {
  const row = byId("row-" + id), chips = row.querySelector(".chips"), shown = (name) => [...row.querySelectorAll(name)].every(e => whole(e, chips));
  out[px + " " + id] = { state: whole(row.querySelector(".pill"), chips), red: shown(".chip.owner"), later: [".pill.doing", ".areatag"].filter(name => row.querySelector(name) && box(row.querySelector(name)).width && shown(name)), hover: row.title.includes("docs not listening") };
} }
finish(out);
""", streams, items, (), ("home",))
        for case, look in result.items():
            with self.subTest(case):
                self.assertEqual((look["state"], look["hover"]), (True, True))
                self.assertTrue(look["red"] or not look["later"], look)     # the others are gone before it
        self.assertEqual([result[case]["red"] for case in ("560 w1", "560 w2", "416 w1", "416 w2")], [True] * 4)

    def test_a_long_session_name_is_cut_and_the_words_after_it_are_not(self):
        name = "the-session-that-writes-the-documentation-of-the-whole-platform-and-its-release-notes"
        for width, size in ((1280, 100), (430, 100), (430, 150)):
            result = self.probe(width, self.DEAF + """
applySize(%d); render(); const look = (root) => { const chip = root.querySelector(".chip.owner"), words = chip.querySelector(".deafmark"); return [chip.textContent.endsWith(" not listening"), whole(words, chip), whole(chip, root), uncut(words)]; }, out = { head: look(byId("head-w1")) };
if (splitFits()) { setView("split"); setListWidth(416); await wait(30); out.row = look(byId("row-w1")); } finish(out);
""" % size, [card("w1", 1, "you", owner=name)], (), (), ("home",))
            self.assertEqual(set(map(tuple, result.values())), {(True,) * 4}, (width, size, result))

    def test_the_line_of_a_result_card_is_a_relation_like_the_parent(self):
        streams = [card("digest", 63, "parked", title="Morning digest", due="2027-01-01T08:30:00Z", repeat=REPEAT), card("run", 63, "you", sub=1, parent="digest", title="Morning digest: 12-01", run={"at": "2026-12-01T08:30:00Z"}),
                   card("new", 1, "idle"), card("child", 1, "idle", sub=1, parent="new"), card("gone", 9, "idle", sub=1, parent="nobody", run={"at": "2026-12-01T08:30:00Z"})]
        result = self.probe(1280, """
const look = (id, prefix) => { const line = byId(prefix + id).querySelector(".relations > *"), s = getComputedStyle(line), link = line.querySelector(".famlink"), l = link && getComputedStyle(link); return { text: line.textContent, style: [s.fontSize, s.color, l && l.color, l && l.fontSize], link: link && link.textContent }; };
const rows = (id) => [...byId("head-" + id).children].map(e => e.className.split(" ")[0]).filter(c => c !== "grip"), out = { run: look("run", "head-"), child: look("child", "head-"), gone: byId("head-gone").querySelector(".relations").textContent, rows: rows("run") };
byId("head-run").querySelector(".relations .famlink").click(); await wait(300); out.opened = [byId("head-digest").getAttribute("aria-expanded"), byId("head-run").getAttribute("aria-expanded")];
setView("split"); await wait(30); out.row = look("run", "row-"); finish(out);
""", streams, ())
        words = "From W63 Morning digest, run 2026-12-01 08:30 UTC."
        self.assertEqual((result["run"]["text"], result["run"]["link"], result["row"]["text"]), (words, "W63 Morning digest", words))
        self.assertEqual(result["run"]["style"], result["child"]["style"])
        self.assertEqual((result["rows"], result["opened"]), (["toprow", "chiprow", "relations"], ["true", "false"]))
        self.assertEqual(result["gone"], "From a card that is gone, run 2026-12-01 08:30 UTC.")


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class MouseTest(unittest.TestCase):
    """The panel with a real mouse, over Chrome's debugging pipe."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="board-calm-"))
        self.browser = test_watch.Browser(folder / "profile")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.addCleanup(self.browser.close)
        fixture = {"docs": {"streams": KINDS, "items": ASKS, "talk": [], "meta": [{"id": "settings"}, AREAS]}, "listening": {"sessions": ["home", "docs"], "home": "home"}, "folds": []}
        page = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\n', "", test_board.PAGE.read_text())
        (folder / "page.html").write_text('<!doctype html><html lang="en"><head><meta charset="utf-8"><script>' + test_team3_page.STUBS.replace("__FIXTURE__", json.dumps(fixture)) + "</script>\n"
                                          + page + '<pre id="out" hidden></pre><script>' + test_team3_page.PROBE_HELPERS + "</script></html>")
        self.page = self.browser.open((folder / "page.html").as_uri())
        self.assertTrue(test_board.wait_until(lambda: self.run_("return typeof wait === 'function' && !!document.getElementById('info-a:lab')"), 20))

    def run_(self, script):
        return self.browser.run(self.page, script)

    def mouse(self, kind, point, **more):
        self.browser.send("Input.dispatchMouseEvent", self.page, type=kind, x=point[0], y=point[1], **more)

    def drag(self, start, end):
        self.mouse("mousePressed", start, button="left", buttons=1, clickCount=1)
        self.mouse("mouseMoved", end, button="left", buttons=1)
        self.mouse("mouseReleased", end, button="left", clickCount=1)
        return self.run_("await wait(50); const box = document.getElementById('areachange-lab'); return [sessionDialog.open, box && box.value]")

    def test_only_a_press_that_also_began_beside_the_panel_closes_it(self):
        inside, outside = self.run_("""document.getElementById("info-a:lab").click(); document.getElementById("arearename-lab").click(); type(document.getElementById("areachange-lab"), "Half a name"); await wait(50);
const b = document.getElementById("areachange-lab").getBoundingClientRect(), p = sessionDialog.getBoundingClientRect(); return [[b.left + 20, b.top + b.height / 2], [p.right + 60, b.top + b.height / 2]];""")
        self.assertEqual(self.drag(inside, outside), [True, "Half a name"])     # as when text is selected
        self.assertEqual(self.drag(outside, inside), [True, "Half a name"])
        self.assertEqual(self.drag(outside, outside), [False, None])


if __name__ == "__main__":
    unittest.main()
