"""Tests of a card that asks the person something while it runs, is blocked, idle or parked: it stands under You and says "your
move" on the page, on the phone page, in the status and in the snapshot, and its stored state stays as it is. And the version
the doctor names for a plugin loaded from a folder.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_your_move.py
"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_mirror
import test_team3_page
from test_board import CHROME, PAGE, BoardTest
from test_layout_0380 import card, probe_in_frame
from test_mirror import NOW, write_docs

import agent_claude
import board
import board_digest
import board_items
import board_links
import board_push
import board_share
import mirror
import snapshot

DUE = "2027-01-01T09:00:00Z"


def ask(id, stream, **extra):
    return dict({"id": id, "stream": stream, "kind": "question", "askedBy": "claude", "title": "Ask " + id, "status": "open", "order": 1, "n": 1}, **extra)


# One card in each state with an open ask, one in each without, and the cards that keep their place whatever is open on them.
ASKING = [card("run", 1, "running"), card("blk", 2, "blocked", blocked="Waiting on W9", blockedBy={"by": "session", "card": "plain-run", "label": "W9", "title": "x"}),
          card("idl", 3, "idle"), card("prk", 4, "parked", waitingOn="a run", due=DUE, atDue="check")]
PLAIN = [card("mine", 8, "you"), card("plain-run", 9, "running"), card("plain-idl", 10, "idle"), card("plain-prk", 11, "parked", waitingOn="a run", due=DUE, atDue="check")]
KEPT = [card("fin", 12, "done"), card("old", 13, "running", archived=True),
        card("note-n1", 14, "incoming", team={"noteId": "n1", "role": "recipient", "from": {"id": "alice", "name": "Alice"}})]
ITEMS = [ask("a-" + id, id) for id in ("run", "blk", "idl", "prk", "mine", "fin", "old", "note-n1")]
# Items that ask the person nothing: the person's own note, one with an answer its agent works on (the card stands under Running), a closed one.
ITEMS += [ask("n1", "plain-run", askedBy="you", status="open"), ask("n2", "plain-idl", status="answered", choice="Yes", repliedAt="2026-12-01T10:00:00Z", seenAt="2026-12-01T10:00:00Z"),
          ask("n3", "plain-prk", status="closed")]

LOOK = """
const place = (id) => { const c = document.querySelector('.stream[data-stream="' + id + '"]'), g = c && c.closest(".stategroup"); return g ? g.id.slice(6) : c ? "archive" : null; };
const pills = (id) => [...document.querySelectorAll('.stream[data-stream="' + id + '"] .pill, #row-' + id + ' .pill')].map(p => p.textContent);
const band = () => byId("band-you").getAttribute("aria-label");
const change = (collection, id, fields) => { Object.assign(state[collection].find(d => d.id === id), fields); render(); };
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    page_probe = test_team3_page.PageChromeTest.probe

    def probe(self, streams, items, script, meta=(), **more):
        fixture = dict({"docs": {"streams": list(streams), "items": list(items), "meta": list(meta)}, "listening": {"sessions": ["home"], "home": "home"}}, **more)
        return self.page_probe(fixture, LOOK + script)

    # 1. Place and pills.

    def test_a_card_that_asks_stands_under_you_and_says_what_it_does(self):
        ids = [c["id"] for c in ASKING + PLAIN + KEPT]
        result = self.probe(ASKING + PLAIN + KEPT, ITEMS, "const ids = " + json.dumps(ids) + """;
document.getElementById("archiveFold").open = true;
finish({ place: Object.fromEntries(ids.map(id => [id, place(id)])), pills: Object.fromEntries(ids.map(id => [id, pills(id)])), band: band(), chip: byId("needChip").textContent,
  edge: [frame("run"), frame("plain-run")], link: byId("blocker-blk").className, parked: headLines("prk"), stored: state.streams.find(s => s.id === "run").state });""")
        self.assertEqual(result["place"], {"run": "you", "blk": "you", "idl": "you", "prk": "you", "mine": "you", "plain-run": "running", "plain-idl": "running", "plain-prk": "parked",
                                           "fin": "done", "old": "archive", "note-n1": "incoming"})
        self.assertEqual({id: result["pills"][id] for id in ("run", "blk", "idl", "prk", "mine")},
                         {"run": ["your move", "running"], "blk": ["your move", "blocked by W9"], "idl": ["your move"], "prk": ["your move", "parked"], "mine": ["your move"]})
        self.assertEqual({id: result["pills"][id] for id in ("plain-run", "plain-prk", "fin", "old", "note-n1")},
                         {"plain-run": ["running"], "plain-prk": ["parked"], "fin": ["done", "your move"], "old": ["running", "your move"], "note-n1": ["incoming"]})
        self.assertEqual(result["band"], "Needs you, 5 cards")
        self.assertIn(" st-you", result["edge"][0])
        self.assertIn(" st-running", result["edge"][1])
        self.assertEqual(result["link"], "pill blocked doing")  # still the button to what it waits on
        self.assertTrue(result["parked"][0].startswith("Parked. Waiting on a run."), result["parked"])
        # The page wrote no state.
        self.assertEqual((result["stored"], [c for c in result["calls"] if c[0].startswith(("update", "set", "batch"))]), ("running", []))

    def test_inside_the_group_news_and_the_newest_change_order_it_as_the_others(self):
        cards = [dict(card("w1", 1, "you"), updatedAt="2026-12-03T10:00:00Z", readAt="2026-12-09T10:00:00Z"), dict(card("w2", 2, "running"), updatedAt="2026-12-04T10:00:00Z", readAt="2026-12-09T10:00:00Z"),
                 dict(card("w3", 3, "parked", due=DUE), updatedAt="2026-12-02T10:00:00Z", readAt="2026-12-09T10:00:00Z"), dict(card("w4", 4, "idle"), updatedAt="2026-12-01T10:00:00Z", readAt="")]
        result = self.probe(cards, [ask("a" + c["id"], c["id"]) for c in cards], "finish({ order: shown() });")
        self.assertEqual(result["order"], ["w4", "w2", "w1", "w3"])

    # 2. Everywhere the order is made.

    def test_the_split_views_list_has_it_there_too(self):
        result = self.probe(ASKING + PLAIN, ITEMS, """setView("split"); await wait(50);
const groups = Object.fromEntries([...document.querySelectorAll("#splitList > .stategroup")].map(g => [g.id, [...g.querySelectorAll(".splitrow")].map(r => r.dataset.stream).sort()]));
finish({ groups, row: [...byId("row-run").querySelectorAll(".pill")].map(p => p.textContent), chosen: byId("splitList").querySelector("[aria-current]").dataset.stream });""")
        self.assertEqual(result["groups"], {"group-you": ["blk", "idl", "mine", "prk", "run"], "group-running": ["plain-idl", "plain-run"], "group-parked": ["plain-prk"]})
        self.assertEqual(result["row"], ["your move", "running"])

    def test_an_areas_tab_and_a_search_have_it_there_too(self):
        areas = {"id": "areas", "areas": [{"id": "lab", "name": "Lab", "session": "home"}]}
        cards = [card("w1", 1, "running", area="Lab"), card("w2", 2, "running", area="Lab"), card("w3", 3, "idle")]
        result = self.probe(cards, [ask("a", "w1"), ask("b", "w3")], """
const tab = [...document.querySelectorAll("#boardTabs .tab")].find(t => t.textContent.startsWith("Lab")); const out = { label: tab.textContent };
tab.click(); await wait(50); out.tab = [place("w1"), place("w2"), place("w3")];
goToTab(ALL_TABS); await wait(30); type(byId("boardSearch"), "Card w"); await wait(400); out.search = [place("w1"), place("w2"), place("w3")]; finish(out);""", meta=[areas])
        self.assertEqual(result["label"], "Lab1")
        self.assertEqual(result["tab"], ["you", "running", None])
        self.assertEqual(result["search"], ["you", "running", "you"])

    def test_a_link_from_the_parent_opens_the_group_it_is_in(self):
        cards = [card("w1", 1, "running"), card("w1-1", 1, "idle", sub=1, parent="w1"), card("w1-2", 1, "running", sub=2, parent="w1")]
        result = self.probe(cards, [ask("a", "w1-1")], """
const line = document.querySelector('[data-stream="w1"] .childline'), out = { line: line.textContent, look: line.querySelector(".famlink").className, before: place("w1-1") };
line.querySelector(".famlink").click(); await wait(50);
Object.assign(out, { after: place("w1-1"), folded: byId("group-you").classList.contains("folded"), opened: [...openedStates] }); finish(out);""", folds=["you", "idle"])
        self.assertEqual((result["line"], result["look"], result["before"]), ("W1.1 needs you, W1.2 running", "famlink st-you", None))
        self.assertEqual((result["after"], result["folded"], result["opened"]), ("you", False, ["you"]))

    def test_links_to_it_and_the_order_by_hand_know_its_place(self):
        cards = [card("w1", 1, "running"), card("w1-1", 1, "idle", sub=1, parent="w1"), card("w2", 2, "you"), card("w3", 3, "running"),
                 card("track-n8", 4, "blocked", team={"role": "sender", "noteId": "n8"}, blocked="Alice: answered")]
        result = self.probe(cards, [ask("a", "w1"), ask("b", "w2"), ask("c", "track-n8")], """
const of = (id) => state.streams.find(s => s.id === id);
finish({ parent: document.querySelector('[data-stream="w1-1"] .underline .famlink').className, note: sentLine({ sent: { at: "2026-12-01T10:00:00Z", to: "Alice", by: "board", noteId: "n8", waits: true } }).lastChild.className,
  beside: groupShown(of("w1")).map(s => s.id).sort(), others: groupShown(of("w3")).map(s => s.id) });""")
        self.assertEqual((result["parent"], result["note"]), ("famlink st-you", "famlink st-you"))
        self.assertEqual((result["beside"], result["others"]), (["track-n8", "w1", "w2"], ["w3"]))

    # The card being read stays when its last ask closes, until the person goes on.

    def test_an_answered_card_goes_back_once_the_person_leaves_it(self):
        cards = [card("w1", 1, "you"), card("w2", 2, "idle"), card("w3", 3, "running")]
        result = self.probe(cards, [ask("a", "w1"), ask("b", "w2"), ask("c", "w3")], """
state.db.batch = async (writes) => { Object.assign(state.items.find(d => d.id === writes[0].doc_id), writes[0].data); render(); }; state.db.doc = () => ({ set: async () => {} });
byId("head-w2").click(); await wait(50); const box = byId("reply-b"), press = button(byId("src-w2-ib"), "Send to Claude");
type(box, "Go"); press.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); press.click(); await wait(100);
const out = { answered: [state.items.find(i => i.id === "b").status, place("w2"), band(), pills("w2")[0]] };
document.querySelector('.stream[data-stream="w2"] .tabs').click(); await wait(3000); render(); out.within = place("w2");
byId("head-w1").click(); await wait(50); out.left = [place("w2"), band()];
// A card the person does not read goes back at once.
change("items", "c", { status: "closed" }); out.other = place("w3"); finish(out);""")
        self.assertEqual(result["answered"], ["answered", "you", "Needs you, 3 cards, 1 of them answered", "sent to Claude"])
        self.assertEqual((result["within"], result["left"], result["other"]), ("you", ["idle", "Needs you, 2 cards"], "running"))

    def test_a_card_open_before_the_person_stays_when_its_session_closes_the_ask(self):
        """Idle is folded, as at the first start: without the hold the card would vanish while it is read. In the split view the pane keeps it, and its row goes."""
        cards = [card("w1", 1, "you"), card("w2", 2, "idle")]
        for split in (False, True):
            result = self.probe(cards, [ask("a", "w1"), ask("b", "w2")], ("setView('split'); byId('row-w2').click();" if split else "byId('head-w2').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); byId('head-w2').click();") + """ await wait(50);
const at = () => { const c = byId("row-w2") || document.querySelector('.stream[data-stream="w2"]'), g = c && c.closest(".stategroup"); return g ? g.id : null; };
const out = { open: at() }; change("items", "b", { status: "closed" }); out.closed = [at(), band()]; out.pane = !!document.querySelector('.stream[data-stream="w2"] .tabs');
document.body.click(); await wait(50); out.left = at(); finish(out);""", folds="default")
            self.assertEqual(result, {"open": "group-you", "closed": [None, "Needs you, 1 card"] if split else ["group-you", "Needs you, 2 cards, 1 of them answered"], "pane": True, "left": None, "calls": result["calls"]}, "split" if split else "stacked")

    def test_a_closed_card_goes_back_at_once(self):
        """Also the one pressed last: folded shut, it is not being read."""
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running")], [ask("a", "w1"), ask("b", "w2")], """
byId("head-w2").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); byId("head-w2").click(); await wait(30); byId("head-w2").click(); await wait(30);
const before = place("w2"); change("items", "b", { status: "closed" }); finish({ before, after: place("w2") });""")
        self.assertEqual((result["before"], result["after"]), ("you", "running"))

    def test_a_done_card_leaves_you_although_it_is_read(self):
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running")], [ask("a", "w1"), ask("b", "w2")], """
byId("head-w2").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); byId("head-w2").click(); await wait(30);
change("items", "b", { status: "closed" }); const held = place("w2"); change("streams", "w2", { state: "done" }); finish({ held, done: place("w2") });""")
        self.assertEqual((result["held"], result["done"]), ("you", "done"))
        # Also when the ask and the card close in one drawing.
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running")], [ask("a", "w1"), ask("b", "w2")], self.HAND + """
press(byId("head-w2")); await wait(30); Object.assign(state.items.find(i => i.id === "b"), { status: "closed" }); change("streams", "w2", { state: "done" }); finish({ done: group("w2") });""")
        self.assertEqual(result["done"], "done")

    # What the review of 12-23 found: a card in hand stays where it is, and the band never leaves out a card that asks.

    HAND = """
const press = (node) => { node.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); if (node.focus) node.focus(); node.click(); };
const group = (id) => { const c = byId("row-" + id) || document.querySelector('.stream[data-stream="' + id + '"]'), g = c && c.closest(".stategroup"); return g ? g.id.slice(6) : null; };
const more = (id, stream, fields) => { state.items.push(Object.assign({ id, stream, kind: "question", askedBy: "claude", title: "More", status: "open", order: 5, n: 5 }, fields)); render(); };
"""

    def test_the_band_says_no_more_that_the_card_is_answered_when_its_session_hands_it_over(self):
        """The session ends its turn and sets `you`, as SKILL.md says; also after an answer and with a new ask, and with Read."""
        for split in (False, True):
            result = self.probe([card("w1", 1, "running"), card("w2", 2, "idle")], [ask("a", "w1")], self.HAND + ("setView('split'); await wait(30); press(byId('row-w1'));" if split else "press(byId('head-w1'));") + """ await wait(30);
const look = () => [group("w1"), byId("band-you") && band(), byId("needChip").textContent], out = {};
change("streams", "w1", { state: "you" }); out.over = look();
change("streams", "w1", { state: "running" }); change("items", "a", { status: "closed" }); out.closed = look();
Object.assign(state.streams[0], { state: "you" }); more("b", "w1"); out.again = look();
change("streams", "w1", { state: "running" }); change("items", "b", { status: "closed" }); const held = group("w1");
Object.assign(state.streams[0], { state: "you" }); more("c", "w1", { kind: "action", options: ["Read"], finish: true }); out.finished = look().concat(held, pills("w1")[0]); finish(out);""")
            one = ["you", "Needs you, 1 card", "1 needs you"]
            self.assertEqual({key: result[key] for key in ("over", "closed", "again", "finished")},
                             {"over": one, "closed": ["running", None, "0 need you"] if split else ["you", "Needs you, 1 card, 1 of them answered", "0 need you"], "again": one, "finished": one + ["running" if split else "you", "finished, unread"]}, "split" if split else "stacked")

    def test_a_card_typed_in_stays_when_its_session_asks(self):
        """You is folded: the card would leave the page with its box and the focus."""
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")], [ask("a", "w1")], self.HAND + """
press(byId("head-w2")); await wait(30); const box = byId("ask-w2"); press(box); type(box, "Half a thou"); await wait(30);
const look = () => [group("w2"), pills("w2").slice(0, 3), byId("needChip").textContent, document.activeElement.id, (byId("ask-w2") || {}).value], out = {};
more("b", "w2"); out.asked = look();
change("streams", "w2", { state: "you" }); out.handed = [group("w2"), document.activeElement.id];
// Left with the words in the box: under You it would be out of sight, so it still stays.
document.activeElement.blur(); press(byId("head-w3")); await wait(30); out.left = [group("w2"), byId("ask-w2").value];
type(byId("ask-w2"), ""); press(byId("head-w3")); await wait(30); out.cleared = group("w2"); finish(out);""", folds=["you"])
        self.assertEqual(result["asked"], ["running", ["your move", "running"], "2 need you", "ask-w2", "Half a thou"])
        self.assertEqual((result["handed"], result["left"], result["cleared"]), (["running", "ask-w2"], ["running", "Half a thou"], None))

    def test_a_card_with_the_focus_moves_to_you_once_it_is_left(self):
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")], [ask("a", "w1")], self.HAND + """
press(byId("head-w2")); await wait(30); more("b", "w2"); const out = { asked: [group("w2"), byId("needChip").textContent] };
press(document.querySelector('.stream[data-stream="w2"] .tabs')); await wait(30); out.inside = group("w2");
press(byId("head-w3")); await wait(30); out.left = [group("w2"), band()];
more("c", "w1"); more("d", "w3"); change("items", "d", { status: "closed" }); out.quiet = group("w3"); finish(out);""")
        self.assertEqual((result["asked"], result["inside"], result["left"], result["quiet"]), (["running", "2 need you"], "running", ["you", "Needs you, 2 cards"], "running"))

    def test_words_not_sent_keep_a_card_out_of_a_folded_group(self):
        """Whatever moves it there: its session, or its last ask. In a group that is open it moves as any card does."""
        for state in ("idle", "done"):
            for folds, after in (([state], "you"), ([], state)):
                result = self.probe([card("w1", 1, "you"), card("w2", 2, "you")], [ask("a", "w1"), ask("b", "w2")], self.HAND + """
press(byId("head-w2")); await wait(30); type(byId("ask-w2"), "Half"); document.activeElement.blur(); press(byId("head-w1")); await wait(30);
Object.assign(state.items.find(i => i.id === "b"), { status: "closed" }); change("streams", "w2", { state: '""" + state + """' });
finish({ moved: group("w2"), text: (byId("ask-w2") || {}).value });""", folds=folds)
                self.assertEqual((result["moved"], result["text"]), (after, "Half"), (state, folds))
        # An answer being changed is such words too.
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")], [ask("a", "w1"), ask("b", "w2", status="answered", reply="Go", repliedAt="2026-12-01T10:00:00Z")], self.HAND + """
editing.add("b"); drafts.b = { reply: "Go on", choice: "", files: [] }; expanded.w2 = true; render(); more("c", "w2"); const kept = group("w2"); drafts.b.reply = ""; press(document.body); await wait(30); finish({ kept, after: group("w2") });""", folds=["you"])
        self.assertEqual((result["kept"], result["after"]), ("running", None))

    def test_a_state_its_session_sets_moves_a_card_in_hand_only_where_it_can_be_seen(self):
        """As before for a group that is open, and for done; not into a folded one."""
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "you")], [ask("a", "w1")], self.HAND + """
press(byId("head-w2")); await wait(30); const out = { empty: band() };
more("b", "w2"); const asked = group("w2"); change("items", "b", { status: "closed" }); change("streams", "w2", { state: "blocked" }); out.open = [asked, group("w2")];
change("streams", "w2", { state: "idle" }); out.folded = group("w2");
change("streams", "w2", { state: "you" }); more("c", "w2"); press(document.body); await wait(30); press(byId("head-w2")); await wait(30); const you = group("w2");
Object.assign(state.items.find(i => i.id === "c"), { status: "closed" }); change("streams", "w2", { state: "done" }); out.done = [you, group("w2")]; finish(out);""", folds=["idle"])
        self.assertEqual(result["empty"], "Needs you, 1 card")  # W3 says `you` with no ask on it, and is nobody's move
        self.assertEqual((result["open"], result["folded"], result["done"]), (["running", "blocked"], "blocked", ["you", "done"]))

    def test_a_card_kept_for_its_words_does_not_redraw_the_page_at_every_click(self):
        """A drawing would undo a selection the person just made."""
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")], [ask("a", "w1")], self.HAND + """
press(byId("head-w2")); await wait(30); type(byId("ask-w2"), "Half"); await wait(30); more("b", "w2"); document.activeElement.blur(); press(document.body); await wait(30);
const head = byId("head-w3"); press(document.body); await wait(30); finish({ kept: group("w2"), same: head === byId("head-w3") });""", folds=["you"])
        self.assertEqual((result["kept"], result["same"]), ("running", True))

    # The person who walked away: the focus alone keeps a card for a minute without a key, a press, the wheel or the mouse.

    CLOCK = """
let ahead = 0; const realNow = Date.now.bind(Date), realTimeout = window.setTimeout.bind(window), timers = [];
Date.now = () => realNow() + ahead * 1000;
window.setTimeout = (run, ms, ...rest) => { if (ms > 5000) { timers.push(run); return -timers.length; } return realTimeout(run, ms, ...rest); };
const after = (seconds) => { ahead += seconds; for (const run of timers.splice(0)) run(); };
"""

    def test_the_focus_alone_keeps_a_card_for_a_minute(self):
        cards = [card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")]
        for touch in ("", "key(document.body, 'Shift')", "document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))",
                      "document.dispatchEvent(new WheelEvent('wheel'))", "document.body.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }))"):
            result = self.probe(cards, [ask("a", "w1")], self.HAND + self.CLOCK + """
press(byId("head-w2")); await wait(30); more("b", "w2"); const out = { asked: group("w2") }; after(50); out.soon = group("w2");
""" + touch + """; after(15); out.later = group("w2"); after(61); out.away = group("w2");
// Away already when the next ask comes: the focus is on that card's head, and it does not wait.
press(byId("head-w3")); await wait(30); after(300); more("c", "w3"); out.gone = [document.activeElement.id, group("w3")]; finish(out);""")
            self.assertEqual((result["asked"], result["soon"], result["later"], result["away"]), ("running", "running", "running" if touch else "you", "you"), touch)
            self.assertEqual(result["gone"], ["head-w3", "you"])

    def test_words_not_sent_keep_it_longer_than_a_minute(self):
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")], [ask("a", "w1")], self.HAND + self.CLOCK + """
press(byId("head-w2")); await wait(30); press(byId("ask-w2")); type(byId("ask-w2"), "Half"); more("b", "w2"); after(61); after(600); const out = { kept: group("w2") };
type(byId("ask-w2"), ""); after(61); out.cleared = group("w2");
// The words were there before the ask, and the person long gone.
press(byId("head-w3")); await wait(30); press(byId("ask-w3")); type(byId("ask-w3"), "Half"); after(600); more("c", "w3"); out.late = [group("w3"), byId("ask-w3").value]; finish(out);""")
        self.assertEqual((result["kept"], result["cleared"], result["late"]), ("running", "you", ["running", "Half"]))

    def test_the_minute_counts_from_the_last_touch_also_when_the_focus_is_gone(self):
        """A drawing can take the focus away without the person leaving the card."""
        for words, later in (("", "you"), ("Half", "running")):
            result = self.probe([card("w1", 1, "you"), card("w2", 2, "running")], [ask("a", "w1")], self.HAND + self.CLOCK + """
press(byId("head-w2")); await wait(30); type(byId("ask-w2"), '""" + words + """'); more("b", "w2"); byId("head-w2").focus(); document.activeElement.blur();
const out = { asked: group("w2") }; after(50); out.soon = group("w2"); after(15); out.later = group("w2"); finish(out);""")
            self.assertEqual((result["asked"], result["soon"], result["later"]), ("running", "running", later), words)

    def test_an_answered_card_that_is_read_has_no_such_limit(self):
        """Reading takes longer than a minute, and Idle is folded: the card would vanish under the reader's eyes."""
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "idle")], [ask("a", "w1"), ask("b", "w2")], self.HAND + self.CLOCK + """
press(byId("head-w2")); await wait(30); change("items", "b", { status: "closed" }); after(61); after(600); render(); finish({ still: group("w2") });""", folds="default")
        self.assertEqual(result["still"], "you")

    def test_a_link_in_the_card_itself_leaves_it_too(self):
        """The focus is still on the link when the other card opens."""
        cards = [card("w1", 1, "running"), card("w1-1", 1, "idle", sub=1, parent="w1"), card("w2", 2, "you")]
        result = self.probe(cards, [ask("b", "w2")], self.HAND + """
const link = () => document.querySelector('.stream[data-stream="w1"] .childline .famlink'); byId("head-w1").focus(); more("a", "w1"); const asked = group("w1");
link().focus(); const on = document.activeElement === link(); link().click(); await wait(50); finish({ asked, on, left: group("w1") });""")
        self.assertEqual((result["asked"], result["on"], result["left"]), ("running", True, "you"))

    def test_changing_an_answer_moves_no_card(self):
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running")], [ask("a", "w1"), ask("b", "w2", status="answered", reply="Go", repliedAt="2026-12-01T10:00:00Z")], """
byId("head-w2").click(); await wait(30); byId("tab-needs-w2").click(); await wait(30); const out = { before: place("w2") };
const edit = [...document.querySelectorAll("button")].find(b => b.textContent === "Change"); if (!edit) { byId("tab-talk-w2").click(); await wait(30); }
editing.add("b"); render(); Object.assign(out, { editing: place("w2"), up: movedUp(state.streams.find(s => s.id === "w2")), pill: pills("w2")[0] }); finish(out);""")
        self.assertEqual((result["before"], result["editing"], result["up"], result["pill"]), ("running", "running", False, "sent to Claude"))

    def test_of_two_open_cards_the_one_in_view_stays_too(self):
        """The focus is still on the first card's head, and the person has scrolled on to the second."""
        long = [{"t": "p", "v": "Line " + str(n)} for n in range(30)]
        cards = [dict(card("w1", 1, "you", blocks=long), updatedAt="2026-12-05T10:00:00Z", readAt="2026-12-06T10:00:00Z"), dict(card("w2", 2, "idle", blocks=long), readAt="2026-12-06T10:00:00Z")]
        result = self.probe(cards, [ask("a", "w1"), ask("b", "w2")], self.HAND + """
press(byId("head-w2")); await wait(30); byId("tab-updates-w2").click(); press(byId("head-w1")); await wait(30); byId("tab-updates-w1").click(); await wait(30); byId("head-w1").focus();
document.dispatchEvent(new WheelEvent("wheel", { bubbles: true })); window.scrollTo(0, scrollY + byId("head-w2").getBoundingClientRect().top - 320); await wait(50);
const out = { focus: document.activeElement.id, top: Math.round(byId("head-w2").getBoundingClientRect().top), first: Math.round(document.querySelector('.stream[data-stream="w1"]').getBoundingClientRect().bottom) };
change("items", "b", { status: "closed" }); out.second = group("w2"); change("items", "a", { status: "closed" }); change("streams", "w1", { state: "you" }); finish(out);""", folds="default")
        self.assertEqual(result["focus"], "head-w1")
        self.assertGreater(result["first"], 100)  # both are on the screen
        self.assertEqual(result["second"], "you")

    def test_choosing_another_card_without_a_click_lets_the_first_go(self):
        cards = [card("w1", 1, "running"), card("w1-1", 1, "idle", sub=1, parent="w1"), card("w2", 2, "you")]
        for how in ('key(byId("splitList"), "ArrowDown");', 'document.querySelector("#splitPane .childline .famlink").click();'):  # the first by the keys: the list stands still until they leave it
            result = self.probe(cards, [ask("a", "w1"), ask("b", "w2")], self.HAND + """
setView("split"); await wait(30); press(byId("row-w1")); await wait(30); change("items", "a", { status: "answered", repliedAt: "2026-12-01T10:00:00Z" });
const out = { held: group("w1"), was: chosenId }; """ + how + """ await wait(50); Object.assign(out, { chosen: chosenId }); byId("ask-" + chosenId).focus(); await wait(50); Object.assign(out, { after: group("w1"), band: band() }); finish(out);""")
            self.assertEqual((result["held"], result["was"]), ("you", "w1"))
            self.assertNotEqual(result["chosen"], "w1")
            self.assertEqual((result["after"], result["band"]), ("running", "Needs you, 1 card"), how)

    # 3. The special cards.

    def test_the_special_cards(self):
        repeat = {"every": "day", "at": "07:30", "zone": "UTC"}
        track = {"role": "sender", "noteId": "n9", "to": [{"id": "alice", "name": "Alice"}]}
        finish_ask = board_items.finish_ask("fin", "All built.", "2026-12-01T10:00:00Z")
        cards = [card("bob", 1, "parked", owner="bob", repeat=repeat, due=DUE, waitingOn="the next run", atDue="check"), card("fin", 2, "you"), card("again", 3, "parked", repeat=repeat, due=DUE, waitingOn="the next run", atDue="check"),
                 card("track-n9", 4, "blocked", team=track, blocked="Alice: not read yet"), card("reply", 5, "blocked", team=dict(track, noteId="n8"), blocked="Alice: answered"),
                 card("from", 6, "running")]
        items = [ask("a", "bob", kind="decision", options=["Allow once"], drive={"session": "bob"}), dict(finish_ask, id="b", n=1), ask("d", "reply", askedBy="team", by={"id": "alice", "name": "Alice"}),
                 # The note this ask held is out: the ask is closed, and nothing waits for the person.
                 ask("e", "from", status="closed", to="alice", blocks=[{"t": "note", "v": "Look"}], sent={"at": "2026-12-01T10:00:00Z", "to": "Alice", "by": "board", "noteId": "n9", "waits": True})]
        result = self.probe(cards, items, "finish({ of: Object.fromEntries(" + json.dumps([c["id"] for c in cards]) + ".map(id => [id, [place(id), pills(id)[0], pills(id)[1] || ''] ])) });")
        self.assertEqual(result["of"], {"bob": ["you", "your move", "scheduled"], "fin": ["you", "finished, unread", ""], "again": ["parked", "scheduled", ""],
                                        "track-n9": ["blocked", "blocked", ""], "reply": ["you", "your move", "blocked"], "from": ["running", "running", ""]})

    def test_it_fits_a_narrow_page(self):
        fixture = {"docs": {"streams": ASKING + PLAIN, "items": ITEMS}, "listening": {"sessions": ["home"], "home": "home"}}
        result = probe_in_frame(self, 390, fixture, LOOK + "finish({ pills: pills('blk'), over: document.documentElement.scrollWidth - innerWidth });", ["--virtual-time-budget=20000"])
        self.assertEqual((result["pills"][:2], result["over"]), (["your move", "blocked by W9"], 0))
        # Beside the split view's list the pills at the right go under each other, and the title keeps its room.
        fixture["docs"]["streams"] = [dict(c, title="Release 0.46.0, joined from four builds") for c in ASKING]
        result = probe_in_frame(self, 760, fixture, "setView('split'); byId('row-blk').click(); await wait(50);"
                                " finish({ title: byId('head-blk').querySelector('.stream-title').getBoundingClientRect().width });", ["--virtual-time-budget=20000"])
        self.assertGreaterEqual(result["title"], 150)

    # The rule of the page and the rule of the Python side are one.

    def test_the_page_and_the_server_side_agree_on_every_card(self):
        cards, items = [], []
        kinds = {"none": {}, "open": {}, "mine": {"askedBy": "you"}, "team": {"askedBy": "team", "by": {"id": "alice", "name": "Alice"}}, "answered": {"status": "answered"}, "closed": {"status": "closed"}}
        for state in ("incoming", "you", "running", "blocked", "idle", "parked", "done", "claude", None):
            for kind, fields in kinds.items():
                for archived in (False, True):
                    id = "-".join([str(state), kind, str(archived)])
                    cards.append(card(id, len(cards) + 1, state, archived=archived))
                    items += [] if kind == "none" else [ask("i-" + id, id, **fields)]
        result = self.probe(cards, items, "finish({ up: state.streams.filter(s => movedUp(s)).map(s => s.id) });")
        up = [c["id"] for c in cards if board_items.moves_up(c, items)]
        self.assertEqual(result["up"], up)
        self.assertEqual(up, [state + "-" + kind + "-False" for state in ("running", "blocked", "idle", "parked", "claude", "None") for kind in ("open", "team")])

    # A card stored as the person's move with nothing on it for them.

    def test_a_card_that_is_nobodys_move_stands_where_the_server_has_it(self):
        """Stored `you`: with each thing that can be on it, on the page and by board_items.place."""
        at = "2026-12-01T10:00:00Z"
        kinds = {"none": {}, "open": {}, "read": dict(board_items.finish_ask("x", "Built.", at)), "own-note": {"askedBy": "you"}, "team": {"askedBy": "team", "by": {"id": "alice", "name": "Alice"}}, "closed": {"status": "closed"},
                 "on-its-way": {"status": "answered", "repliedAt": at}, "taken-up": {"status": "answered", "repliedAt": at, "seenAt": at}, "waiting": {"status": "waiting", "askedBy": "team", "note": {"to": [{"id": "alice", "name": "Alice"}]}}}
        cards = [card(kind, n + 1, "you") for n, kind in enumerate(kinds)]
        items = [dict(ask("i-" + kind, kind), **dict(fields, stream=kind)) for kind, fields in kinds.items() if kind != "none"]
        result = self.probe(cards, items, "finish({ place: Object.fromEntries(state.streams.map(s => [s.id, ownPlace(s)])), pill: Object.fromEntries(state.streams.map(s => [s.id, pills(s.id)[0]])), band: band(), note: whyNotToTeam(state.streams.find(s => s.id === 'closed')), shared: Object.fromEntries(state.streams.map(s => [s.id, sharedState(s)])) });")
        self.assertEqual(result["shared"], {c["id"]: board_share.shared_state(c["id"], c, items) for c in cards})
        self.assertEqual(result["place"], {c["id"]: board_items.place(c, items) for c in cards})
        self.assertEqual(result["place"], {"none": "idle", "open": "you", "read": "you", "own-note": "idle", "team": "you", "closed": "idle", "on-its-way": "you", "taken-up": "running", "waiting": "parked"})
        self.assertEqual({kind: result["pill"][kind] for kind in ("none", "closed", "waiting", "on-its-way", "read")}, {"none": "idle", "closed": "idle", "waiting": "parked", "on-its-way": "sent to Claude", "read": "finished, unread"})
        self.assertEqual((result["band"], result["note"]), ("Needs you, 4 cards, 1 of them answered", ""))

    def test_a_card_whose_last_ask_the_person_closed_goes_once_they_leave_it(self):
        """A note to a colleague answers the ask and wakes no agent, so no agent writes a new state."""
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "you"), card("w3", 3, "running")], [ask("a", "w1"), ask("b", "w2")], self.HAND + """
press(byId("head-w1")); await wait(50); change("items", "a", { status: "closed" }); await wait(50);
const out = { there: place("w1") }; press(byId("head-w2")); await wait(80); out.left = [place("w1"), pills("w1")[0], band(), state.streams.find(s => s.id === "w1").state]; finish(out);""")
        self.assertEqual((result["there"], result["left"]), ("you", ["idle", "idle", "Needs you, 1 card", "you"]))


class PhoneTest(unittest.TestCase):
    """The phone page's copy: the tab a card is in, and the page that draws it."""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="board-yourmove-")) / "data"
        self.addCleanup(shutil.rmtree, self.data.parent, ignore_errors=True)

    def copy(self, streams, items):
        fields = lambda doc: {key: value for key, value in doc.items() if key != "id"}
        write_docs(self.data, [("meta", "board", {"title": "Sample board"})] + [("streams", c["id"], fields(c)) for c in streams] + [("items", i["id"], fields(i)) for i in items])
        docs, head, _, _ = mirror.wanted_docs(self.data)
        return [docs["cards/" + id] for id in head["order"]]

    def test_the_copy_has_it_under_you_with_what_it_does(self):
        cards = self.copy(ASKING + PLAIN + KEPT, ITEMS)
        self.assertEqual({c["label"]: (c["state"], c.get("doing")) for c in cards},
                         {"W1": ("you", "running"), "W2": ("you", "blocked"), "W3": ("you", None), "W4": ("you", "parked"), "W8": ("you", None), "W9": ("running", None), "W10": ("running", None), "W11": ("parked", None)})
        self.assertEqual({c["label"] for c in cards[:5]}, {"W1", "W2", "W3", "W4", "W8"})  # first in the order, as on the board
        self.assertEqual([c["waiting"] for c in cards if c["label"] == "W4"], ["Waiting on a run. Due 2027-01-01 09:00 UTC."])

    def test_a_teammates_answer_alone_leaves_it_in_its_own_tab(self):
        """The phone never shows a teammate's words, so there would be nothing to answer. On the board Got it is there to press."""
        items = [ask("t", "w1", askedBy="team", by={"id": "alice", "name": "Alice"}), ask("u", "w2", askedBy="team", by={"id": "alice", "name": "Alice"}), ask("q", "w2")]
        cards = [card("w1", 1, "running"), card("w2", 2, "running")]
        self.assertEqual([(c["label"], c["state"], c.get("doing"), len(c["asks"])) for c in self.copy(cards, items)], [("W2", "you", "running", 1), ("W1", "running", None, 0)])
        self.assertEqual([board_items.moves_up(c, items) for c in cards], [True, True])
        # Stored as the person's move, it is theirs on the phone as well: the answer waits for them on the board.
        self.assertEqual([c["state"] for c in self.copy([card("w1", 1, "you")], items[:1]) if c["label"] == "W1"], ["you"])

    def test_a_card_that_is_nobodys_move_is_idle_on_the_phone_for_the_team_and_in_the_digest(self):
        cards, items = [card("w1", 1, "you"), card("w2", 2, "you")], [ask("a", "w1", status="closed"), ask("b", "w2")]
        self.assertEqual([(c["label"], c["state"]) for c in self.copy(cards, items)], [("W2", "you"), ("W1", "idle")])
        for card_id, stands, digest in (("w1", "idle", "now idle"), ("w2", "you", "now needs you")):
            one, its = next(c for c in cards if c["id"] == card_id), [i for i in items if i["stream"] == card_id]
            self.assertEqual((board_share.shared_state(card_id, one, its), board_links.state_of(card_id, one, its), board_digest.state_words(one, items)), (stands, stands, digest))
        self.assertEqual(board_items.state_words(cards[0], items, ""), "you (shown as idle: nothing on it waits for the person)")
        said = board.card_findings(cards[0], {"streams": cards, "items": items, "meta": [], "talk": []}, NOW)
        self.assertIn("waits on the person but has no open item. The board shows it as idle: give it the state it is in.", " ".join(said))

    def test_the_newest_change_leads_there_also_on_a_parked_card(self):
        cards = [dict(card("w1", 1, "running"), updatedAt="2026-12-02T10:00:00Z"), dict(card("w2", 2, "parked", due=DUE), updatedAt="2026-12-03T10:00:00Z"), dict(card("w3", 3, "you"), updatedAt="2026-12-01T10:00:00Z")]
        self.assertEqual([c["label"] for c in self.copy(cards, [ask("a" + c["id"], c["id"]) for c in cards])], ["W2", "W1", "W3"])

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_the_phone_page_draws_it_under_needs_you(self):
        self.copy(ASKING + PLAIN, ITEMS)
        ops, _, _ = mirror.plan(self.data, {}, NOW)
        fixture = {name: [{"id": op["path"].split("/")[1], "data": op["data"]} for op in ops if op["path"].startswith(name + "/")] for name in ("copy", "cards")}
        probe = """<script>(async () => { const tick = () => new Promise(done => setTimeout(done, 30));
  window.fixture = Object.assign(FIXTURE, { replies: [] }); await tick(); feed("copy"); feed("cards"); await tick();
  const seen = () => ({ tabs: [...document.querySelectorAll("#tabs button")].map(b => b.textContent), over: document.documentElement.scrollWidth - innerWidth,
    states: Object.fromEntries([...document.querySelectorAll(".cardhead")].map(h => [h.querySelector(".no").textContent, [...h.querySelectorAll(".state")].map(s => s.textContent)])) });
  const out = { first: seen() };
  // The running card's one ask gets a reply: it goes to Sent, as a card in state you does.
  const ask = window.fixture.cards.map(c => c.data).find(c => c.label === "W1").asks[0];
  window.fixture.replies = [{ id: "rAAAAAAAAAAAA", data: { item: ask.ref, ans: ask.ans, rev: ask.rev, choice: "", text: "Go", at: "2026-12-09T10:00:00Z", status: "waiting" } }]; feed("replies"); await tick();
  document.querySelector("#tabs [data-tab=sent]").click(); await tick(); out.sent = seen();
  parent.postMessage(JSON.stringify(out), "*"); })();</script>"""
        result = test_mirror.CopyPageTest.run_framed(self, test_mirror.CopyPageTest.STAND_IN, probe.replace("FIXTURE", json.dumps(fixture).replace("<", "\\u003c")), 390)
        shown = result["first"]
        self.assertEqual(shown["tabs"], ["Needs you 5", "Running 2", "Blocked 0", "Idle 0", "Parked 1", "All 8"])
        self.assertEqual(shown["states"], {"W1": ["your move", "running"], "W2": ["your move", "blocked"], "W3": ["your move"], "W4": ["your move", "parked"], "W8": ["your move"]})
        self.assertLessEqual(shown["over"], 0)
        self.assertEqual((result["sent"]["tabs"][:2], result["sent"]["states"]), (["Needs you 4", "Sent 1"], {"W1": ["sent", "running"]}))


class PushTest(unittest.TestCase):
    """A new ask is pushed wherever its card stands under You, and only there."""

    def test_an_ask_on_any_card_under_you_is_pushed(self):
        board = {"meta": [], "streams": ASKING + PLAIN + KEPT, "items": ITEMS}
        lines = {i["id"]: board_push.push_text(board, [i["id"]]) for i in ITEMS}
        self.assertEqual({id: line for id, line in lines.items() if line}, {"a-" + id: no + " needs you: " + no + "-Q1 Ask a-" + id
                         for id, no in (("run", "W1"), ("blk", "W2"), ("idl", "W3"), ("prk", "W4"), ("mine", "W8"))})
        self.assertEqual(board_push.push_text(board, [i["id"] for i in ITEMS]).split(":")[0], "W1, W2, W3, W4, W8 need you")

    def test_a_digests_read_and_a_teammates_words_stay_out(self):
        items = [dict(board_items.read_ask("run", "2026-12-01T10:00:00Z"), id="r", n=1), ask("t", "idl", askedBy="team", by={"id": "alice", "name": "Alice"})]
        self.assertEqual(board_push.push_text({"meta": [], "streams": ASKING, "items": items}, ["r", "t"]), "")


class WordsTest(BoardTest):
    """What a session and a file say of such a card: its stored state, and whose move it is."""

    def test_status_and_snapshot_say_whose_move_it_is(self):
        self.start_server()
        fields = lambda doc: {key: value for key, value in doc.items() if key not in ("id", "readAt")}
        self.restore_write(*[{"op": "set", "collection": "streams", "doc_id": c["id"], "data": fields(c)} for c in (ASKING[0], ASKING[2], PLAIN[0], PLAIN[2])],
                           *[{"op": "set", "collection": "items", "doc_id": i["id"], "data": fields(i)} for i in ITEMS if i["stream"] in ("run", "idl", "mine", "plain-idl")])
        status = self.cli("status").stdout
        for line in ("W1 Card run: running (the person's move), 1 open", "W3 Card idl: idle (the person's move), 1 open", "W8 Card mine: you, 1 open", "W10 Card plain-idl: idle (shown under Running: a reply is read and not closed), 0 open"):
            self.assertIn(line, status)
        self.cli("snapshot")
        written = (self.project / ".claude/board/open.md").read_text()
        states = {part.split("\n")[0]: part.split("State: ")[1].split(". Updated")[0] for part in written.split("\n## ")[1:]}
        self.assertEqual(states, {"Card run": "running (the person's move)", "Card idl": "idle (the person's move)", "Card mine": "you", "Card plain-idl": "idle (shown under Running: a reply is read and not closed)"})
        # The lossless snapshot, which restore reads, holds the stored state.
        kept = json.loads((self.project / ".claude/board/snapshot.json").read_text())["collections"]["streams"]
        self.assertEqual({doc["id"]: doc["data"]["state"] for doc in kept}, {"run": "running", "idl": "idle", "mine": "you", "plain-idl": "idle"})

    def test_push_text_gives_one_line_for_a_parked_card_that_asks(self):
        """The ask's line, not also the card's as due, which the person ticked."""
        self.start_server()
        fields = lambda doc: {key: value for key, value in doc.items() if key not in ("id", "readAt")}
        self.restore_write({"op": "set", "collection": "streams", "doc_id": "prk", "data": fields(ASKING[3])}, {"op": "set", "collection": "items", "doc_id": "a-prk", "data": fields(ask("a-prk", "prk"))},
                           {"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushKinds": {"due": True}}})
        self.assertEqual(self.cli("push-text", "a-prk", "--card", "prk").stdout, "W4 needs you: W4-Q1 Ask a-prk\n")
        self.assertEqual(self.cli("push-text", "--card", "prk").stdout, "W4 due: Card prk\n")

    def test_a_card_without_a_state_reads_as_before(self):
        self.assertIn("State: . Updated: ", "\n".join(snapshot.stream_to_md({"id": "x"}, [], [], snapshot.claude)))

    def test_the_skills_say_it(self):
        for path in ("skills/board/SKILL.md", "codex/skills/river-board/SKILL.md", "bob/skills/board/SKILL.md"):
            text = " ".join((PAGE.parents[2] / path).read_text().split())
            self.assertIn("The page has a card with an open ask under You, whatever its `state`; still set `you` yourself when nothing but the person's answer is needed.", text, path)


class LoadedVersionTest(unittest.TestCase):
    """The doctor's line on the installed plugin names the version Claude Code loads."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="board-yourmove-home-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def installed(self, source, folder_version="0.45.0", listed="./plugins/river-board"):
        plugins, market = self.home / ".claude" / "plugins", self.home / "market"
        plugin = market / "plugins" / "river-board" / ".claude-plugin"
        for folder in (plugins, market / ".claude-plugin", plugin):
            folder.mkdir(parents=True, exist_ok=True)
        (market / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"plugins": [{"name": "river-board", "source": listed}]}))
        (plugin / "plugin.json").write_text(json.dumps({"version": folder_version}) if folder_version else "{")
        (plugins / "known_marketplaces.json").write_text(json.dumps({"mk": {"source": source, "installLocation": str(market)}}))
        (plugins / "installed_plugins.json").write_text(json.dumps({"plugins": {"river-board@mk": [{"scope": "user", "version": "0.35.1"}]}}))
        ok, words, fix = agent_claude.hooks_check(self.home, PAGE.with_name("board_hooks.py"))
        self.assertEqual((ok, fix), (True, ""))
        return words

    def test_a_folder_marketplace_names_the_folders_version(self):
        folder = {"source": "directory", "path": str(self.home / "market")}
        self.assertEqual(self.installed(folder), "river-board 0.45.0 from mk (user scope)")
        # Nothing to read in the folder, or river-board from elsewhere: the list's version, as before.
        self.assertEqual(self.installed(folder, folder_version=None), "river-board 0.35.1 from mk (user scope)")
        self.assertEqual(self.installed(folder, listed={"source": "github", "repo": "a/b"}), "river-board 0.35.1 from mk (user scope)")

    def test_a_published_marketplace_names_the_installed_copys(self):
        """Its folder is the newest clone of the marketplace, and what runs is the copy made at the install."""
        self.assertEqual(self.installed({"source": "github", "repo": "owner/repo"}), "river-board 0.35.1 from mk (user scope)")


if __name__ == "__main__":
    unittest.main()
