"""Tests of 0.52.0's calmer look: the three rows of a card, its chips and pills, the tabs with the panel behind their i, the header's
agents, and the same room around the title line on Board and Team. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_calm_look_0520.py
"""

import unittest

from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

NEWS = {"readAt": "2026-11-01T10:00:00Z"}
LONG = "Look at the two old credentials, write to everybody who used them, and switch both off when nobody needs them any more, one after the other"
REPEAT = {"every": "daily", "at": "08:30", "tz": "UTC", "paused": False}
AREAS = {"id": "areas", "areas": [{"id": "lab", "name": "Lab", "session": "home"}, {"id": "docs", "name": "Docs", "session": "docs"}]}


def ask(id, stream, **extra):
    return dict({"id": id, "stream": stream, "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "order": 1, "n": 1}, **extra)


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
  if (box(chips).right > box(date).left) wrong.push("the chips are over the date");
  if (box(root.querySelector(".toprow")).bottom > box(root.querySelector(".chiprow")).top + 0.6) wrong.push("the title is over the chips");
  for (const e of root.querySelectorAll(".toprow *, .chiprow, .chips, .chips > *")) if (box(e).width && box(e).right > edge.right + 0.6 && !e.closest(".splitrow .chips > *, .titletext")) wrong.push("out of the head: " + e.className);
  return wrong;
};
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class CalmLookTest(unittest.TestCase):
    def probe(self, width, script, streams=KINDS, items=ASKS, meta=(AREAS,), sessions=("home", "docs"), **more):
        fixture = dict({"docs": {"streams": list(streams), "items": list(items), "talk": [], "meta": [{"id": "settings"}, *meta]},
                        "listening": {"sessions": list(sessions), "home": "home"}, "folds": []}, **more)
        result = probe_in_frame(self, width, fixture, LOOK + script, ["--virtual-time-budget=120000"])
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
        self.assertEqual(result["all"], {"asks": ["Lab"], "own": ["home"], "other": ["Writing"], "note-n1": ["Platform"]})
        self.assertEqual((result["lab"], result["row"]), ({"asks": []}, ["Lab"]))
        alone = self.probe(1280, script, [card("asks", 1, "idle"), card("own", 2, "idle")], (), (), ("home",))
        self.assertEqual((alone["all"], alone["row"]), ({"asks": [], "own": []}, []))


if __name__ == "__main__":
    unittest.main()
