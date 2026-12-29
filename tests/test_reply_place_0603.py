"""Tests of where a card stands while its agent works on a reply it has read (0.60.3): the pill says "running", and the card's group, its
colour, the group's count and its order go with it, in both views, on All and on a board. Its stored state stays as it is.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_reply_place_0603.py
"""

import json
import unittest

import test_team3_page
import test_your_move
from test_board import CHROME
from test_layout_0380 import card
from test_your_move import ask

DUE = "2027-01-01T09:00:00Z"
REPLIED, SEEN = "2026-12-01T10:00:00Z", "2026-12-01T10:01:00Z"
STATES = ("you", "running", "blocked", "idle", "parked", "done")


def note(id, stream, **extra):
    """A note of the person's to the card's agent, not read yet."""
    return ask(id, stream, **dict({"askedBy": "you", "status": "answered", "reply": "Look at it", "repliedAt": REPLIED}, **extra))


def answer(id, stream, **extra):
    """An ask of the agent's with the person's answer, not read yet."""
    return note(id, stream, askedBy="claude", **extra)


LOOK = """
const node = (id) => byId("row-" + id) || document.querySelector('#streams .stream[data-stream="' + id + '"]');
const group = (id) => { const c = node(id), g = c && c.closest(".stategroup"); return g ? g.id.slice(6) : null; };
const pills = (id) => [...node(id).querySelectorAll(byId("row-" + id) ? ".pill" : ".stream-head .pill")].map(p => p.textContent);
const colour = (id) => (node(id).className.match(/ st-(\\S+)/) || [])[1];
const count = (st) => { const n = byId("band-" + st); return n ? n.querySelector(".bandcount").textContent : null; };
const all = (id) => [group(id), colour(id), pills(id).join(" + ")];
const change = (collection, id, fields) => { Object.assign(state[collection].find(d => d.id === id), fields); render(); };
const reads = (id) => change("items", id, { seenAt: '""" + SEEN + """' });
const press = (n) => { n.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); if (n.focus) n.focus(); n.click(); };
const open = (id) => press(byId("row-" + id) || byId("head-" + id));
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PlaceTest(unittest.TestCase):
    page_probe = test_team3_page.PageChromeTest.probe

    def probe(self, streams, items, script, meta=(), split=False, **more):
        fixture = dict({"docs": {"streams": list(streams), "items": list(items), "meta": list(meta)}, "listening": {"sessions": ["home"], "home": "home"}}, **more)
        return self.page_probe(fixture, LOOK + ("setView('split'); await wait(30);\n" if split else "") + script)

    def both(self, *args, **more):
        """What the script finds in the stacked view and in the split view."""
        return [self.probe(*args, split=split, **more) for split in (False, True)]

    # 1. The group, the colour, the count and the pill say the same.

    def test_a_card_stands_under_running_from_the_read_reply_to_its_end(self):
        """Whatever state is stored. Before the agent has read the reply the card stands where it was, and after it was closed again."""
        cards = [card("other", 90, "you")] + [card(st, n, st, blocked="Waiting on a run", waitingOn="a run", due=DUE, atDue="check") for n, st in enumerate(STATES, 1)]
        items = [note("n-" + st, st) for st in STATES]
        script = "const ids = " + json.dumps(STATES) + """, look = () => Object.fromEntries(ids.map(id => [id, all(id)])), counts = () => Object.fromEntries(ids.map(st => [st, count(st)]));
const out = { sent: look(), sentCounts: counts() };
for (const id of ids) reads("n-" + id); out.read = look(); out.counts = counts(); out.dim = ids.filter(id => node(id).classList.contains("dim"));
for (const id of ids) change("items", "n-" + id, { status: "closed" }); out.closed = look();
out.stored = ids.map(id => state.streams.find(s => s.id === id).state); finish(out);"""
        for result in self.both(cards, items, script):
            self.assertEqual(result["sent"], {st: [st, st, "sent to Claude"] for st in STATES})
            self.assertEqual(result["sentCounts"], dict({st: "1" for st in STATES}, you="2"))
            self.assertEqual(result["read"], {st: ["running", "running", "running"] for st in STATES})
            self.assertEqual(result["counts"], dict({st: None for st in STATES}, you="1", running="6"))
            self.assertEqual(result["dim"], [])  # as any running card
            self.assertEqual(result["closed"], {st: [st, st, "your move" if st == "you" else st] for st in STATES})
            # The page wrote no state.
            self.assertEqual((result["stored"], [c for c in result["calls"] if c[0].startswith(("update", "set", "batch"))]), (list(STATES), []))

    def test_an_answered_ask_moves_the_card_too(self):
        """The operator's case: the card's one ask is answered, and the agent has picked it up."""
        for state in ("you", "blocked", "idle"):
            for result in self.both([card("other", 9, "running"), card("w1", 1, state)], [answer("a", "w1")], """
open("other"); await wait(30); const out = { sent: all("w1"), counted: count("you") }; reads("a"); out.read = all("w1"); out.count = [count("you"), count("running")]; finish(out);"""):
                self.assertEqual(result["sent"], [state, state, "sent to Claude"])
                self.assertEqual(result["counted"], "1" if state == "you" else None)
                self.assertEqual((result["read"], result["count"]), (["running"] * 3, [None, "2"]))

    def test_another_open_ask_keeps_it_under_you(self):
        cards = [card(st, n, st) for n, st in enumerate(("you", "running", "blocked", "idle", "parked"), 1)]
        items = [item for c in cards for item in (answer("a-" + c["id"], c["id"], seenAt=SEEN), ask("b-" + c["id"], c["id"]))]
        for result in self.both(cards, items, "finish({ of: " + json.dumps([c["id"] for c in cards]) + ".map(all), count: count('you') });"):
            self.assertEqual((result["of"], result["count"]), ([["you", "you", "your move + running"]] * 5, "5"))

    def test_the_first_pill_says_where_it_stands(self):
        """What asks nothing of the agent: Read on a finished card. A reply that is not read beside one that is. An answer that is being changed."""
        read = {"kind": "action", "options": ["Read"], "finish": True}
        cards = [card("finished", 1, "you"), card("over", 2, "done"), card("two", 3, "idle"), card("edited", 4, "you")]
        items = [ask("f", "finished", **read), note("fn", "finished", seenAt=SEEN), ask("o", "over"), note("on", "over", seenAt=SEEN),
                 note("t1", "two", seenAt=SEEN), note("t2", "two"), answer("e", "edited", seenAt=SEEN)]
        for result in self.both(cards, items, "const out = { of: ['finished', 'over', 'two', 'edited'].map(all) }; editing.add('e'); render(); out.edited = all('edited'); finish(out);"):
            self.assertEqual(result["of"], [["running", "running", "running"], ["running", "running", "running + your move"], ["idle", "idle", "sent to Claude"], ["running", "running", "running"]])
            self.assertEqual(result["edited"], ["running", "running", "running + your move"])

    def test_the_order_in_the_group_is_the_one_of_running_cards(self):
        """A parked card is no more at the place of its due time."""
        cards = [dict(card("w" + str(n), n, state, **extra), updatedAt="2026-12-0" + str(n) + "T10:00:00Z", readAt="2026-12-09T10:00:00Z")
                 for n, state, extra in ((1, "running", {}), (2, "parked", {"due": DUE}), (3, "running", {}), (4, "you", {}))]
        for result in self.both(cards, [note("n2", "w2", seenAt=SEEN), note("n4", "w4", seenAt=SEEN)], "finish({ order: [...document.querySelectorAll('#group-running [data-stream]')].map(n => n.dataset.stream) });"):
            self.assertEqual(result["order"], ["w4", "w3", "w2", "w1"])

    # 2. Everywhere a card's place shows.

    def test_on_all_on_each_board_and_in_a_search(self):
        areas = {"id": "areas", "areas": [{"id": "shop", "name": "Web shop", "session": "home"}]}
        cards = [card("w1", 1, "blocked", area="Web shop"), card("w2", 2, "idle", owner="lab"), card("w3", 3, "idle")]
        items = [note("n" + str(n), "w" + str(n), seenAt=SEEN) for n in (1, 2, 3)]
        for result in self.both(cards, items, """
const out = { all: ["w1", "w2", "w3"].map(all), count: count("running"), tabs: {} };
for (const [key, id] of [["a:shop", "w1"], ["s:lab", "w2"], ["s:", "w3"]]) { goToTab(key); await wait(30); out.tabs[id] = [all(id), count("running"), [...document.querySelectorAll(".stategroup")].length]; }
goToTab(ALL_TABS); await wait(30); type(byId("boardSearch"), "Card w"); await wait(400); out.search = ["w1", "w2", "w3"].map(group); finish(out);""", meta=[areas], listening={"sessions": ["home", "lab"], "home": "home"}):
            self.assertEqual((result["all"], result["count"]), ([["running"] * 3] * 3, "3"))
            self.assertEqual(result["tabs"], {id: [["running"] * 3, "1", 1] for id in ("w1", "w2", "w3")})
            self.assertEqual(result["search"], ["running"] * 3)

    def test_the_chip_and_the_links_to_the_card(self):
        cards = [card("w1", 1, "you"), card("w1-1", 1, "idle", sub=1, parent="w1", owner="lab"), card("w1-2", 1, "blocked", sub=2, parent="w1")]
        result = self.probe(cards, [note("n", "w1-1"), ask("b", "w1-2"), note("bn", "w1-2")], """
const line = () => { const l = document.querySelector('.stream[data-stream="w1"] .childline'); return [l.textContent, l.querySelector(".famlink").className]; };
const chip = () => byId("listening").textContent, out = { sent: [chip(), ...line()] }; reads("n"); out.read = [chip(), ...line()];
change("streams", "w1-1", { archived: true }); out.archived = chip(); finish(out);""", listening={"sessions": ["home", "lab"], "home": "home"})
        self.assertEqual(result["sent"], ["listening", "W1.1, W1.2 needs you", "famlink st-idle"])
        self.assertEqual(result["read"], ["running", "W1.1 running, W1.2 needs you", "famlink st-running"])
        self.assertEqual(result["archived"], "listening")

    def test_on_the_teams_tab(self):
        """A card with what the person asked the team, also while a colleague's answer is still out."""
        team = {"role": "asked", "to": [{"id": "alice", "name": "Alice"}]}
        cards = [card("other", 9, "idle", team=team)] + [card(id, n, state, team=team) for n, (id, state) in enumerate((("waits", "idle"), ("over", "done"), ("free", "idle")), 1)]
        wait = ask("w", "waits", askedBy="team", status="waiting", note={"to": [{"id": "alice", "name": "Alice"}], "status": {}, "expects": "answer"})
        joined = test_team3_page.PageChromeTest.team(None)
        for result in self.both(cards, [wait] + [note("n-" + c["id"], c["id"]) for c in cards[1:]], """
goToTab(teamTab().key); await wait(50); open("other"); await wait(30); const ids = ["waits", "over", "free"], out = { sent: ids.map(group) };
for (const id of ids) reads("n-" + id); out.read = ids.map(all); out.count = count("running");
goToTab(ALL_TABS); await wait(30); out.all = ids.map(group); finish(out);""", team=joined):
            self.assertEqual(result["sent"], ["sent", "over", "idle"])
            self.assertEqual((result["read"], result["count"], result["all"]), ([["running"] * 3] * 3, "3", ["running"] * 3))

    # 3. The card the person has open does not go away under their hands. In the split view it is in the pane, which does not move: its row goes at once.

    def test_the_row_of_the_open_card_goes_to_running_and_the_pane_stays_as_it_is(self):
        """As the person had it: the split view, a decision is answered, the agent reads the answer, and the card stays the chosen one."""
        for state in ("you", "running", "idle"):
            many = [card("m" + str(n), 20 + n, "running") for n in range(20)]
            result = self.probe([card("w1", 1, state), card("w2", 2, "you")] + many, [ask("a", "w1", kind="decision", options=["Ship", "Wait"]), ask("b", "w2")], """
state.db.batch = async (writes) => { for (const w of writes) if (w.collection === "items") Object.assign(state.items.find(i => i.id === w.doc_id), w.data); render(); };
open("w1"); await wait(30); press([...byId("src-w1-ia").querySelectorAll(".opt")].find(b => b.textContent === "Ship")); await wait(30); press(button(byId("src-w1-ia"), "Send to Claude")); await wait(50);
const list = byId("splitList"), out = { sent: [group("w1"), pills("w1").join(" + "), count("you"), state.items[0].status] };
const box = byId("ask-w1"); press(box); type(box, "One more thing"); box.setSelectionRange(3, 6); list.scrollTop = 40;
const pane = () => { const b = document.activeElement; return [chosenId, b.id, b.value, b.selectionStart, b.selectionEnd, Math.round(b.getBoundingClientRect().top)]; }, before = pane(), scrolled = list.scrollTop;
state.items[0].seenAt = new Date(Date.now() + 1000).toISOString(); render(); await wait(50);
Object.assign(out, { read: all("w1"), counts: [count("you"), count("running")], marked: list.querySelector("[aria-current]").dataset.stream, pane: [before, pane()], scrolled: [scrolled, list.scrollTop], stored: state.streams[0].state });
finish(out);""", split=True)
            self.assertEqual(result["sent"], ["you", "sent to Claude", "2", "answered"], state)
            self.assertEqual((result["read"], result["counts"], result["marked"]), (["running"] * 3, ["1", "21"], "w1"), state)
            self.assertEqual(result["pane"][0][:5], ["w1", "ask-w1", "One more thing", 3, 6])
            self.assertEqual(result["pane"][1], result["pane"][0])
            self.assertEqual(result["scrolled"], [40, 40])
            self.assertEqual(result["stored"], state)  # the page wrote no state

    LIST = """
const pointer = (name) => byId("splitList").dispatchEvent(new PointerEvent(name)), order = () => [...byId("splitList").querySelectorAll(".splitrow")].map(r => r.dataset.stream);
"""

    def test_the_list_stands_still_while_the_pointer_or_the_keyboard_is_in_it(self):
        cards = [card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")]
        comes = 'pointer("pointerenter");', 'pointer("pointerleave");'
        keys = 'byId("row-w2").focus(); key(byId("row-w2"), "Shift");', 'byId("ask-w1").focus();'
        for enter, leave in (comes, keys):
            result = self.probe(cards, [note("n", "w1")], self.LIST + """
open("w1"); await wait(30); """ + enter + """ const out = { before: order() }; reads("n"); change("streams", "w3", { updatedAt: "2026-12-09T10:00:00Z", news: "New" });
out.still = [order(), group("w1"), count("you"), pills("w1").pop()]; """ + leave + """ await wait(50); out.left = [order(), group("w1"), count("running")]; finish(out);""", split=True)
            self.assertEqual(result["still"], [result["before"], "you", "1", "running"], enter)
            self.assertEqual(result["left"], [["w3", "w1", "w2"], "running", "3"], enter)

    def test_the_list_does_not_wait_for_a_row_that_was_pressed_or_for_somebody_who_went_away(self):
        """A press leaves the focus on the row while the person reads in the pane, and a pointer can lie in the list for hours."""
        result = self.probe([card("w1", 1, "you"), card("w2", 2, "running")], [note("n", "w1")], self.LIST + test_your_move.PageTest.CLOCK + """
open("w1"); await wait(30); const out = { focus: document.activeElement.id }; reads("n"); out.pressed = group("w1");
change("items", "n", { status: "closed" }); pointer("pointerenter"); change("items", "n", { status: "answered" }); out.pointer = group("w1"); after(61); out.away = group("w1"); finish(out);""", split=True)
        self.assertEqual((result["focus"], result["pressed"], result["pointer"], result["away"]), ("row-w1", "running", "you", "running"))

    def test_the_card_being_read_holds_its_place_until_the_person_leaves_it(self):
        for state in ("you", "idle", "done"):
            for how in ("open('w2')", "press(document.body)"):
                if state == "done" and how != "open('w2')":
                    continue
                for result in [self.probe([card("w1", 1, state), card("w2", 2, "running")], [note("n", "w1")], """
open("w1"); await wait(30); reads("n"); const out = { read: [group("w1"), pills("w1").pop()] };
render(); await wait(50); render(); out.still = group("w1"); """ + how + """; await wait(30); render(); out.left = all("w1"); out.count = count("running"); finish(out);""")]:
                    self.assertEqual((result["read"], result["still"]), ([state, "running"], state))
                    self.assertEqual((result["left"], result["count"]), (["running"] * 3, "2"), how)

    def test_you_says_that_the_card_which_holds_its_place_is_answered(self):
        for result in [self.probe([card("w1", 1, "you"), card("w2", 2, "you")], [note("n", "w1"), ask("b", "w2")], """
open("w1"); await wait(30); const out = { before: count("you") }; reads("n"); out.read = [group("w1"), count("you"), byId("band-you").getAttribute("aria-label")]; finish(out);""")]:
            self.assertEqual((result["before"], result["read"]), ("2", ["you", "2", "Needs you, 2 cards, 1 of them answered"]))

    def test_words_being_typed_stay(self):
        """Running is folded: the card would leave the page with its box."""
        for result in self.both([card("w1", 1, "idle"), card("w2", 2, "you")], [note("n", "w1")], """
open("w1"); await wait(30); const box = byId("ask-w1"); press(box); type(box, "Half a thou"); reads("n");
const look = () => [group("w1"), document.activeElement.id, (byId("ask-w1") || {}).value], out = { read: look() };
change("items", "n", { status: "closed" }); out.closed = look(); finish(out);""", folds=["running"]):
            self.assertEqual((result["read"], result["closed"]), (["idle", "ask-w1", "Half a thou"],) * 2)

    def test_a_state_its_session_writes_moves_it_as_before(self):
        """The hold is for the read reply alone. The session that writes `running` as well has the card there at once."""
        for result in [self.probe([card("w1", 1, "you"), card("w2", 2, "running")], [note("n", "w1")], """
open("w1"); await wait(30); reads("n"); const out = { read: group("w1") }; change("streams", "w1", { state: "running" }); out.running = all("w1");
change("items", "n", { status: "closed" }); out.closed = group("w1"); finish(out);""")]:
            self.assertEqual((result["read"], result["running"], result["closed"]), ("you", ["running"] * 3, "running"))

    def test_the_end_of_the_reply_does_not_take_an_open_card_away(self):
        """The group it goes back to is folded. A card nobody has open goes there."""
        cards = [card("w1", 1, "idle"), card("w2", 2, "running"), card("w3", 3, "parked")]
        for result in [self.probe(cards, [note("n", "w1", seenAt=SEEN), note("m", "w3", seenAt=SEEN)], """
open("w1"); await wait(30); const out = { open: group("w1") }; change("items", "m", { status: "closed" }); change("items", "n", { status: "closed" }); render();
out.closed = [group("w1"), group("w3")]; open("w2"); await wait(30); out.left = [group("w1"), count("idle"), count("running")]; finish(out);""", folds="default")]:
            self.assertEqual((result["open"], result["closed"], result["left"]), ("running", ["running", None], [None, "1", "1"]))

    # 4. The hold ends when the person goes on, whatever is left on the card.

    READ = """
state.db.batch = async (writes) => { for (const w of writes) if (w.collection === "items") Object.assign(state.items.find(i => i.id === w.doc_id), w.data); render(); };
const goOn = async () => { press(button(node("w1").closest("main") || document.body, "Read")); await wait(30); change("items", "f", { status: "closed" }); change("streams", "w1", { state: "done", readAt: "2026-12-29T10:00:00Z" }); await wait(30);
  open("w2"); await wait(30); const box = byId("ask-w2"); press(box); type(box, "Something else"); await wait(30); change("streams", "w3", { state: "blocked", news: "Waits" }); await wait(3000); render(); };
"""

    def test_a_card_that_was_read_goes_to_done(self):
        """Done is folded. An older ask of the card was closed by its session after the person had begun an answer, and what was begun is still in the
        page's memory. The card shows no pencil for it, and nothing can be sent there any more."""
        cards = [card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")]
        items = [ask("f", "w1", kind="action", options=["Read"], finish=True, n=2), ask("old", "w1", kind="decision", options=["A", "B"], status="closed")]
        for left in ("null", '{ reply: "", choice: "A", files: [] }', '{ reply: "Half", choice: "", files: [] }', '{ reply: "", choice: "", files: [], to: ["alice"], waits: false }'):
            for result in self.both(cards, items, self.READ + "if (" + left + ") drafts.old = " + left + """; open("w1"); await wait(30); await goOn();
finish({ at: group("w1"), you: count("you"), done: count("done"), typed: byId("ask-w2").value });""", folds=["done"]):
                self.assertEqual((result["at"], result["you"], result["done"], result["typed"]), (None, None, "1", "Something else"), left)

    def test_words_not_sent_keep_it_in_sight_and_it_has_the_pencil(self):
        """The one reason to stay: in a folded group nobody would find the words again."""
        for result in self.both([card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "running")], [ask("f", "w1", kind="action", options=["Read"], finish=True)], self.READ + """
open("w1"); await wait(30); type(byId("ask-w1"), "Half a thought"); await wait(30); change("streams", "w1", { state: "done" }); change("items", "f", { status: "closed" });
open("w2"); await wait(30); render(); const out = { held: [group("w1"), count("you"), !!node("w1").querySelector(".wordspen")] };
if (!byId("ask-w1")) open("w1"); await wait(30); type(byId("ask-w1"), ""); open("w2"); await wait(30); render(); out.cleared = group("w1"); finish(out);""", folds=["done"]):
            self.assertEqual((result["held"], result["cleared"]), (["you", "1", True], None))

    def test_another_card_chosen_without_a_press_ends_the_hold_too(self):
        """A search without the card brings another one into the pane, which stays there when the search is cleared."""
        result = self.probe([card("w1", 1, "idle"), card("w2", 2, "running")], [ask("a", "w1")], """
open("w1"); await wait(30); change("items", "a", { status: "answered", repliedAt: "2026-12-01T10:00:00Z" }); const out = { held: [group("w1"), chosenId] };
type(byId("boardSearch"), "w2"); await wait(400); type(byId("boardSearch"), ""); await wait(400); out.after = [group("w1"), count("you"), chosenId]; finish(out);""", split=True)
        self.assertEqual((result["held"], result["after"]), (["you", "w1"], ["idle", None, "w2"]))

    def test_the_number_beside_a_group_is_that_of_the_cards_in_it(self):
        """Also with a card whose answer is on its way, and with one that is held, as in the stacked view."""
        cards = [card("w1", 1, "you"), card("w2", 2, "running"), card("w3", 3, "you"), card("w4", 4, "idle")]
        for result, held in zip(self.both(cards, [answer("a", "w1"), ask("b", "w2"), ask("c", "w3"), note("d", "w4")], """
const same = () => [...document.querySelectorAll(".stategroup")].every(g => Number(g.querySelector(".bandcount").textContent) === g.querySelectorAll(".groupcards > [data-stream]").length);
open("w2"); await wait(30); const out = { sent: [count("you"), same()] }; change("items", "b", { status: "closed" }); out.held = [group("w2"), count("you"), same()]; reads("a"); reads("d"); out.read = [count("you"), count("running"), same()];
out.says = byId("band-you").getAttribute("aria-label"); finish(out);"""), (True, False)):
            self.assertEqual((result["sent"], result["held"], result["read"]), (["3", True], ["you", "3", True] if held else ["running", "2", True], ["2", "2", True] if held else ["1", "3", True]))
            self.assertEqual(result["says"], "Needs you, 2 cards, 1 of them answered" if held else "Needs you, 1 card")


if __name__ == "__main__":
    unittest.main()
