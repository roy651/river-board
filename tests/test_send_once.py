"""Tests of what the person sends from the page: the box is empty from the press on, the words stand below it as being sent, they go
out once however often it is pressed, and a send that fails brings them back. The whole page in headless Chrome, on a board that
answers slowly or refuses, and what the board's server makes of the one batch that a send is.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_send_once.py
"""

import json
import socket
import sys
import unittest

import test_board
import test_page_0430
import test_team3_page
from test_board import CHROME, SKILL
from test_layout_0380 import card
from test_page_0430 import NOTE, item, team_note

sys.path.insert(0, str(SKILL))
import board_server  # noqa: E402

PRESS = "0123456789abcdef01234567"


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class SendOnceTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team, board = test_team3_page.PageChromeTest.team, test_page_0430.PageTest.board

    # A board whose writes and team calls take `delay`, and fail with `refuse` while that is set.
    SLOW = """
let delay = 500, refuse = null; const sent = [];
const slowly = (what, value) => (body) => { sent.push([what, body]); const error = refuse; return new Promise((done, no) => setTimeout(() => error ? no(error) : done(value), delay)); };
state.db.batch = slowly("batch", { results: [{}, {}] });
for (const name of ["reply", "send", "done"]) window.board.team[name] = slowly(name, {});
window.board.team.sendItem = slowly("sendItem", { sent: { at: "2026-12-22T14:42:00Z", to: "Alice", by: "board", waits: true } });
window.board.reopen = slowly("reopen", {}); window.board.answer = slowly("answer", {});
const going = (key) => { const lines = byId("sending-" + key); return lines ? [...lines.children].map(l => l.textContent) : []; };
const taken = () => sent.splice(0), enter = (box) => key(box, "Enter");
for (const s of state.streams) expanded[s.id] = true; render();
"""

    def test_three_quick_presses_on_the_box_under_a_card_make_one_note(self):
        for view in ("stacked", "split"):
            for delay in (500, 3000):
                with self.subTest(view=view, delay=delay):
                    result = self.probe(self.board([card("w1", 1, "idle"), card("w2", 2, "idle")]), self.SLOW + "delay = %d; chosenId = 'w1'; setView('%s'); await wait(50);" % (delay, view) + """
const box = () => byId("ask-w1"), send = () => button(byId("notebar-w1").querySelector(".noterow"), "Send to Claude");
let drawings = 0; const drawn = render; render = () => { drawings++; drawn(); };
type(box(), "Stop the run"); enter(box()); const result = { box: box().value, line: going("w1x").concat(going("ask:w1")), drawings };
enter(box()); send().click();
await wait(100); render(); result.redrawn = [box().value, going("ask:w1")];
// The same words again while the first are on their way are the same note. Other words are another one.
type(box(), "Stop the run"); enter(box()); result.same = [box().value, sent.length, going("ask:w1").length];
type(box(), "And tell Dan"); enter(box()); result.other = [box().value, sent.length, going("ask:w1").length];
type(box(), "Half typ"); await wait(delay + 100); result.after = [box().value, going("ask:w1"), sendingNow.size];
finish(Object.assign(result, { sent: taken().map(([what, writes]) => [what, writes.map(w => [w.op, w.collection, w.data.reply || w.data.text, w.data.stream, w.press])]) }));
""")
                    self.assertEqual((result["box"], result["line"], result["drawings"]), ("", ["You, sendingStop the run"], 0))
                    self.assertEqual(result["redrawn"], ["", ["You, sendingStop the run"]])
                    self.assertEqual((result["same"], result["other"]), (["", 1, 1], ["", 2, 2]))
                    self.assertEqual(result["after"], ["Half typ", [], 0])
                    self.assertEqual([[write[:4] for write in writes] for _, writes in result["sent"]],
                                     [[["add", "items", text, "w1"], ["add", "talk", text, "w1"]] for text in ("Stop the run", "And tell Dan")])
                    presses = [{write[4] for write in writes} for _, writes in result["sent"]]
                    self.assertEqual([len(press) for press in presses], [1, 1])
                    self.assertNotEqual(*presses)

    def test_a_note_that_was_not_saved_is_back_in_its_box_with_the_reason(self):
        result = self.probe(self.board([card("w1", 1, "idle")]), self.SLOW + """
const box = () => byId("ask-w1"), file = { id: "f", name: "a.txt", type: "text/plain", size: 1 }, press = () => sent.at(-1)[1][0].press;
refuse = new Error("the disk is full"); type(box(), "Stop the run"); drafts["ask:w1"].files = [file]; enter(box()); const first = press(); await wait(600);
const result = { back: [box().value, drafts["ask:w1"].files.map(f => f.id), going("ask:w1"), state.error] };
// Nothing was changed: the same press, which the board takes once.
refuse = Object.assign(new Error("no answer"), { noAnswer: true }); enter(box()); result.again = press() === first; await wait(600); result.lost = [box().value, state.error];
// Typed on, it is another note.
refuse = null; type(box(), "Stop the run now"); enter(box()); result.changed = press() !== first; await wait(600); result.end = [box().value, state.error, taken().at(-1)[1][0].data.reply];
finish(result);
""")
        self.assertEqual(result["back"], ["Stop the run", ["f"], [], "Could not save: the disk is full. Your text is still in the box."])
        self.assertEqual((result["again"], result["lost"]), (True, ["Stop the run", "The board has not answered yet. Your text is kept: press again, it goes out once."]))
        self.assertEqual((result["changed"], result["end"]), (True, ["", "", "Stop the run now"]))

    def test_notes_without_an_answer_keep_their_words_their_press_and_their_order(self):
        result = self.probe(self.board([card("w1", 1, "idle")]), self.SLOW + """
const box = () => byId("ask-w1"), lines = () => [...document.querySelectorAll('#notebar-w1 [id^="notsent-"]')], words = () => lines().map(l => l.querySelector(".txt").textContent), again = (n, label) => button(lines()[n], label || "Send again").click();
const lost = Object.assign(new Error("no answer"), { noAnswer: true }), all = () => taken().map(([, writes]) => [writes[0].data.reply, writes[0].press]), result = {};
// Three are pressed, and the answers are lost, the last one's first.
refuse = lost; for (const [text, takes] of [["One", 900], ["Two", 600], ["Three", 300]]) { delay = takes; type(box(), text); enter(box()); } result.first = all();
await wait(450); result.early = [box().value, words()]; await wait(600); result.lost = [box().value, words()];
// Over a reload too.
keepDrafts(); const kept = JSON.parse(sessionStorage.getItem("board-drafts")).typed; for (const id of Object.keys(drafts)) delete drafts[id]; Object.assign(drafts, kept); render(); result.reload = [box().value, words()];
// Change needs an empty box. Sent again, each is the press it was, and one that fails once more takes its place again.
again(1, "Change"); result.full = [box().value, words(), state.error]; delay = 100;
enter(box()); again(0); await wait(200); result.twice = [box().value, words()]; result.second = all();
refuse = null; enter(box()); again(0); again(0); await wait(200); result.done = [box().value, words(), state.error]; result.third = all();
// Words typed since stay by themselves, and a note that is changed is another press.
refuse = lost; type(box(), "Four"); enter(box()); type(box(), "five"); await wait(200); result.apart = [box().value, words(), !!reloadWaitsFor()]; const four = all()[0][1];
refuse = null; enter(box()); await wait(200); again(0, "Change"); result.change = [box().value, words(), document.activeElement.id]; type(box(), "Four, changed"); enter(box()); await wait(200);
result.last = all().map(([text, press]) => [text, press === four]);
finish(result);
""")
        self.assertEqual([text for text, _ in result["first"]], ["One", "Two", "Three"])
        self.assertEqual((result["early"], result["lost"], result["reload"]), (["Three", []], ["One", ["Two", "Three"]], ["One", ["Two", "Three"]]))
        self.assertEqual(result["full"], ["One", ["Two", "Three"], "Send what is in the box first, or clear it."])
        self.assertEqual((result["twice"], result["done"]), (["One", ["Two", "Three"]], ["", [], ""]))
        self.assertEqual((result["second"], result["third"]), (result["first"][:2], result["first"]))
        self.assertEqual((result["apart"], result["change"]), (["five", ["Four"], True], ["Four", [], "ask-w1"]))
        self.assertEqual(result["last"], [["five", False], ["Four, changed", False]])

    def test_a_reply_to_a_teammate_without_an_answer_is_not_joined_to_the_next(self):
        note, first = team_note("note-n1", "idle")
        result = self.probe(self.board([note], [first]), self.SLOW + """
const box = () => byId("ask-note-n1"), root = () => byId("notebar-note-n1"), press = () => { aimBox(state.streams[0], "sender"); byId("send-note-n1").click(); }, lines = () => [...root().querySelectorAll('[id^="notsent-"]')], result = {};
refuse = Object.assign(new Error("no answer"), { noAnswer: true }); type(box(), "It is out"); press(); type(box(), "And the lab"); await wait(600); result.apart = [box().value, lines().map(l => l.querySelector(".txt").textContent)];
// Done would end the note with that reply not sent.
openTell(state.streams[0], ""); await wait(20); result.done = !byId("tell-note-n1") && document.body.textContent.includes("A reply on this card is not sent yet: send it again"); refuse = null;
press(); await wait(600); button(lines()[0], "Send again").click(); await wait(600); result.left = [box().value, lines().length];
finish(Object.assign(result, { sent: taken().map(([what, body]) => [what, body.text, body.clientId]) }));
""")
        self.assertEqual((result["apart"], result["done"], result["left"]), (["And the lab", ["It is out"]], True, ["", 0]))
        self.assertEqual([call[:2] for call in result["sent"]], [["reply", "It is out"], ["reply", "And the lab"], ["reply", "It is out"]])
        self.assertEqual(result["sent"][0][2], result["sent"][2][2])
        self.assertNotEqual(result["sent"][0][2], result["sent"][1][2])

    def test_the_words_of_a_done_that_failed_are_not_shown_for_the_next_reply(self):
        note, first = team_note("note-n1", "idle")
        result = self.probe(self.board([note], [first]), self.SLOW + """
const box = () => byId("telltext-note-n1") || byId("ask-note-n1"), root = () => byId("notebar-note-n1"), onTheirWay = () => [...root().querySelectorAll(".said")].map(l => l.textContent).filter(t => t.startsWith("You, sending"));
refuse = new Error("busy"); openTell(state.streams[0], ""); await wait(20); type(box(), "All done"); button(root(), "Send and mark as done").click(); await wait(600); const back = box().value; refuse = null;
button(root(), "Cancel").click(); await wait(20); aimBox(state.streams[0], "sender"); type(box(), "Not yet"); byId("send-note-n1").click(); await wait(20); finish({ back, going: onTheirWay() });
""")
        self.assertEqual((result["back"], result["going"]), ("All done", ["You, sending to AliceNot yet"]))

    def test_a_file_whose_upload_ends_after_the_note_failed_stays(self):
        for ends in ("before", "after"):
            result = self.probe(self.board([card("w1", 1, "you")], [item("q", "w1", kind="question", title="Which?")]), self.SLOW + "const ends = %s;" % json.dumps(ends) + """
const uploads = []; window.board.attach = (file) => new Promise(done => uploads.push(() => done({ id: file.name, name: file.name, type: "text/plain", size: 1 })));
const drop = (box) => { const event = new Event("drop", { bubbles: true, cancelable: true }); event.dataTransfer = { files: [new File(["x"], "b.txt", { type: "text/plain" })] }; box.dispatchEvent(event); };
const result = {};
for (const [id, key] of [["ask-w1", "ask:w1"], ["reply-q", "q"]]) {
  refuse = new Error("busy"); type(byId(id), "First"); enter(byId(id)); await wait(20); drop(byId(id)); await wait(20);
  if (ends === "before") { uploads.pop()(); await wait(600); } else { await wait(600); uploads.pop()(); await wait(20); }
  result[key] = [drafts[key].files.map(f => f.id), drafts[key].uploading, byId(id).closest(key === "q" ? ".item" : ".notebar").textContent.includes("b.txt")];
}
// The answer landed while the file was still on its way up: the box and the file stay.
refuse = null; delete drafts.q; render(); type(byId("reply-q"), "Red"); enter(byId("reply-q")); await wait(20); drop(byId("reply-q")); await wait(600); uploads.pop()(); await wait(20);
result.landed = byId("reply-q") ? drafts.q.files.map(f => f.id) : null;
finish(result);
""")
            with self.subTest(ends=ends):
                self.assertEqual([result[key] for key in ("ask:w1", "q", "landed")], [[["b.txt"], 0, True], [["b.txt"], 0, True], ["b.txt"]])

    def test_an_old_answer_is_not_added_to_the_answer_to_a_new_question(self):
        """The words typed while the first answer went out stay in the box. The first answer stays with its own question."""
        ask = item("q", "w1", kind="question", title="Which?", options=["Red", "Blue"])
        again = {"asked again, the same": {}, "another title": {"title": "And the door?"}, "other options": {"options": ["Oak", "Pine"]}, "time cleared": {"repliedAt": None}}
        for when in ("after", "during"):
            for name, change in again.items():
                with self.subTest(name, when=when):
                    result = self.probe(self.board([card("w1", 1, "you")], [ask]), self.SLOW + "const change = %s, during = %s;" % (json.dumps(change), json.dumps(when == "during")) + """
const box = () => byId("reply-q"), ask = () => byId("src-w1-iq"), q = () => state.items.find(i => i.id === "q"), answers = () => taken().map(([, writes]) => [writes[0].data.choice, writes[0].data.reply]);
button(ask(), "Red").click(); type(box(), "Not on Friday"); button(ask(), "Send to Claude").click(); await wait(20); type(box(), "Oak then");
const lands = () => { Object.assign(q(), sent[0][1][0].data); render(); }, opens = () => { Object.assign(q(), { status: "open" }, change); render(); };
if (during) { lands(); opens(); await wait(600); } else { await wait(600); lands(); }
const between = ask().textContent.includes("Not on Friday"); if (!during) opens(); taken();
const result = { between, old: ask().textContent.includes("Not on Friday"), box: box().value }; button(ask(), "Send to Claude").click(); await wait(600);
finish(Object.assign(result, { answers: answers() }));
""")
                    self.assertEqual((result["between"], result["old"], result["box"], result["answers"]), (when == "after", False, "Oak then", [["", "Oak then"]]))

    def test_an_old_answer_goes_also_when_the_page_saw_only_part_of_it(self):
        ask = item("q", "w1", kind="question", title="Which?", options=["Red", "Blue"])
        result = self.probe(self.board([card("w1", 1, "you")], [ask]), self.SLOW + """
const box = () => byId("reply-q"), ask = () => byId("src-w1-iq"), q = () => state.items.find(i => i.id === "q"), old = () => ask().textContent.includes("Not on Friday"), result = {};
const answer = async () => { Object.assign(q(), { status: "open", title: "Which?", repliedAt: null }); delete drafts.q; editing.clear(); render(); button(ask(), "Red").click(); type(box(), "Not on Friday"); button(ask(), "Send to Claude").click(); type(box(), "Oak then"); await wait(600); return sent.at(-1)[1][0].data; };
// The board's event has not come yet: still open from before. Then it comes with the answer and the ask opened again in one.
const data = await answer(); result.waits = old(); Object.assign(q(), data, { status: "open" }); render(); result.opened = [old(), box().value];
// Another title while it is still answered.
Object.assign(q(), await answer()); render(); result.landed = old(); q().title = "And the door?"; render(); result.renamed = [old(), (drafts.q || {}).sentBefore === undefined];
// A failed answer to a question that changed meanwhile: the words are back, the choice is not.
refuse = new Error("busy"); Object.assign(q(), { status: "open", title: "Which?" }); delete drafts.q; editing.clear(); render(); button(ask(), "Red").click(); type(box(), "Not on Friday"); button(ask(), "Send to Claude").click(); q().title = "And the door?"; await wait(600);
result.failed = [box().value, drafts.q.choice];
finish(result);
""")
        self.assertEqual((result["waits"], result["opened"]), (True, [False, "Oak then"]))
        self.assertEqual((result["landed"], result["renamed"], result["failed"]), (True, [False, True], ["Not on Friday", ""]))

    def test_the_options_are_locked_while_an_answer_is_on_its_way(self):
        result = self.probe(self.board([card("w1", 1, "you")], [item("q", "w1", title="Which?", options=["Red", "Blue"])]), self.SLOW + """
const ask = () => byId("src-w1-iq"), locked = () => [...ask().querySelectorAll(".opt")].map(b => b.disabled);
button(ask(), "Red").click(); button(ask(), "Send to Claude").click(); const result = { press: locked() }; render(); result.drawn = locked(); button(ask(), "Blue").click(); result.choice = drafts.q.choice;
refuse = new Error("busy"); await wait(600); refuse = null; result.free = editing.has("q") || !byId("reply-q") ? "sent" : locked(); finish(result);
""")
        self.assertEqual((result["press"], result["drawn"], result["choice"]), ([True, True], [True, True], ""))
        self.assertEqual(result["free"], [False, False])

    def test_a_server_that_is_away_is_drawn_once(self):
        """The page on the board's own stand-in, with an event stream that fails at each try of the browser's."""
        result = self.probe(self.board([card("w1", 1, "idle")]), "const standIn = " + json.dumps(board_server.STAND_IN.replace("__TOKEN__", '"t"').replace("__VERSION__", '"test"')) + ";" + """
let source; window.EventSource = class { constructor() { this.on = {}; source = this; } addEventListener(name, call) { (this.on[name] = this.on[name] || []).push(call); } say(name, data) { for (const call of this.on[name] || []) call({ data: JSON.stringify(data) }); } };
(0, eval)(standIn); state.db = await window.claude.use("db"); window.board.onListening(listeningChanged); start();
const back = () => { source.say("open"); for (const collection of COLLECTIONS) source.say("docs", { collection, docs: [] }); source.say("listening", { sessions: ["home"], home: "home" }); };
back(); await wait(15000);
let drawings = 0; const drawn = render; render = () => { drawings++; drawn(); };
const tries = async (n) => { drawings = 0; for (let i = 0; i < n; i++) { source.onerror(); await wait(100); } return drawings; };
const result = { away: await tries(8), error: state.error, sessions: listening.sessions }; back(); await wait(100); result.back = [state.error, listening.sessions]; result.again = await tries(3);
finish(result);
""")
        self.assertEqual((result["away"], result["again"], result["sessions"], result["back"]), (1, 1, [], ["", ["home"]]))
        self.assertIn("lost the connection to the board's server", result["error"])

    def test_a_reload_while_a_note_is_on_its_way_keeps_it_as_the_same_press(self):
        result = self.probe(self.board([card("w1", 1, "idle")]), self.SLOW + """
type(byId("ask-w1"), "Stop the run"); enter(byId("ask-w1")); const press = sent[0][1][0].press; keepDrafts();
const during = JSON.parse(sessionStorage.getItem("board-drafts")).typed["ask:w1"]; await wait(600); keepDrafts();
finish({ during: [during.reply, during.pressId === press], after: JSON.parse(sessionStorage.getItem("board-drafts")).typed });
""")
        self.assertEqual((result["during"], result["after"]), (["Stop the run", True], {}))

    def test_a_reply_on_an_ask(self):
        asks = [item("q", "w1", kind="question", title="Which?", options=["Red", "Blue"]), item("r", "w1", n=2, title="Do it"), item("bob", "w1", n=3, kind="question", title="Go on?", drive={"session": "home"})]
        result = self.probe(self.board([card("w1", 1, "you")], asks), self.SLOW + """
const ask = (id) => byId("src-w1-i" + id), box = (id) => byId("reply-" + id), send = (id) => button(ask(id), "Send to Claude"), result = {};
const chosen = () => [...ask("q").querySelectorAll(".opt")].map(b => b.getAttribute("aria-pressed"));
const arrives = (id, fields) => { Object.assign(state.items.find(i => i.id === id), { status: "answered", repliedAt: "2026-12-23T10:00:00Z" }, fields); render(); };
button(ask("q"), "Red").click(); type(box("q"), "But not on Friday"); send("q").click();
result.pressed = [box("q").value, chosen(), going("q"), send("q").disabled]; send("q").click(); enter(box("q"));
// The board's own event comes before its answer.
type(box("q"), "And tell Dan"); arrives("q", { choice: "Red", reply: "But not on Friday" }); result.event = [box("q").value, going("q")];
await wait(600); result.kept = [box("q").value, going("q"), ask("q").querySelector(".said").textContent]; result.first = taken();
// What was typed meanwhile is added to the answer. It does not take its place.
send("q").click(); await wait(600); result.more = taken().map(([, writes]) => writes.map(w => [w.data.choice, w.data.reply || w.data.text])); result.done = !box("q");
// Refused: the choice and the words are back.
refuse = new Error("busy"); state.items.find(i => i.id === "q").status = "open"; render(); button(ask("q"), "Blue").click(); type(box("q"), "Or not"); send("q").click(); await wait(600);
result.refused = [box("q").value, chosen(), state.error, editing.has("q")]; refuse = null; taken();
button(ask("r"), "Mark as done").click(); button(ask("r"), "Mark as done").click(); result.marks = going("r"); await wait(600); result.mark = taken().map(([, writes]) => writes.map(w => w.data.choice || w.data.kind));
// An ask of an agent the board runs is settled by its answer: what was typed since goes to the card's own box.
type(box("bob"), "Yes"); send("bob").click(); result.bob = [box("bob").value, going("bob")]; type(box("bob"), "And the door?"); await wait(600); result.own = byId("ask-w1").value;
finish(result);
""")
        self.assertEqual(result["pressed"], ["", ["false", "false"], ["You, sendingRed\nBut not on Friday"], True])
        self.assertEqual(result["event"], ["And tell Dan", ["You, sendingRed\nBut not on Friday"]])
        self.assertEqual(result["kept"], ["And tell Dan", [], "YouRed\nBut not on Friday"])
        self.assertEqual(len(result["first"]), 1)
        update, line = result["first"][0][1]
        self.assertEqual((update["op"], update["doc_id"], update["data"]["status"], update["data"]["choice"], update["data"]["reply"]), ("update", "q", "answered", "Red", "But not on Friday"))
        self.assertEqual((line["op"], line["collection"], line["data"]["item"], line["data"]["kind"], line["data"]["text"], len(line["press"])), ("add", "talk", "q", "reply", "Red\nBut not on Friday", 24))
        self.assertEqual((result["more"], result["done"]), ([[["Red", "But not on Friday\nAnd tell Dan"], [None, "Red\nBut not on Friday\nAnd tell Dan"]]], True))
        self.assertEqual(result["refused"], ["Or not", ["false", "true"], "Could not save: busy. Your text is still in the box.", False])
        self.assertEqual((result["marks"], result["mark"]), (["You, sendingdone"], [["done", "click"]]))
        self.assertEqual((result["bob"], result["own"]), (["", ["You, sendingYes"]], "And the door?"))

    def test_notes_to_a_teammate(self):
        note, first = team_note("note-n1")
        taken_note, its_item = team_note("note-n2", "you")
        held = item("held", "w1", title="Tell Alice", to="alice", blocks=[{"t": "note", "v": NOTE}])
        fixture = self.board([card("w1", 1, "you"), card("w2", 2, "idle"), card("w3", 3, "done"), note, taken_note], [held, first, its_item])
        result = self.probe(fixture, self.SLOW + """
const result = {}, said = (root) => [...root.querySelectorAll(".said")].map(l => l.textContent).filter(t => t.startsWith("You, sending"));
// Each: where it stands, the words are typed, the press, and the box of the words, there again after a refusal.
const forms = {
  reply: [() => byId("notebar-note-n2"), "ask-note-n2", () => { aimBox(state.streams.find(s => s.id === "note-n2"), "sender"); return byId("send-note-n2"); }],
  done: [() => byId("notebar-note-n1"), "ask-note-n1", () => byId("send-note-n1")],
  held: [() => byId("src-w1-iheld"), "note-held", (root) => button(root, "Send to Alice")],
  send: [() => byId("notebar-w2"), "ask-w2", () => { sendTo("w2", "Alice"); return byId("send-w2"); }],
  tell: [() => byId("tell-note-n2"), "telltext-note-n2", (root) => button(root, "Send and mark as done")],
  reopen: [() => byId("panel-w3"), "reopentext-w3", (root) => button(root, "Open again")],
};
expanded.w2 = true; render(); const open = { tell: () => openTell(state.streams.find(s => s.id === "note-n2"), ""), reopen: () => openPanel(state.streams.find(s => s.id === "w3"), "reopen") };
for (const [name, [root, id, press]] of Object.entries(forms)) {
  if (open[name]) { open[name](); await wait(20); }
  refuse = new Error("busy"); type(byId(id), "It is out"); const old = press(root()); old.click(); old.click(); await wait(20);
  const words = byId(id) ? byId(id).value : ""; render(); const during = said(root());
  await wait(600); const beside = root().querySelector(".refusedline"), back = [byId(id).value, beside ? beside.textContent : state.error, said(root())];
  refuse = null; press(root()).click(); await wait(600);
  result[name] = [words, during, back, taken().map(([what, body]) => [what, body.text])];
}
finish(result);
""")
        for name, (call, who) in {"reply": ("reply", " to Alice"), "done": ("done", " to Alice"), "held": ("sendItem", ""), "send": ("send", " to Alice"), "tell": ("done", " to Alice"), "reopen": ("reopen", "")}.items():
            with self.subTest(name):
                self.assertEqual(result[name], ["", ["You, sending" + who + "It is out"], ["It is out", "Not sent: busy." if name in ("reply", "done", "send") else "Could not save: busy. Your text is still in the box.", []], [[call, "It is out"]] * 2])

    def test_the_events_of_one_write_are_drawn_together(self):
        result = self.probe(self.board([card("w1", 1, "idle")]), self.SLOW + """
const hear = {}; state.db.collection = (name) => ({ onSnapshot: (callback) => { hear[name] = callback; callback({ docs: [] }); } }); start(); await wait(100);
let drawings = 0; const drawn = render; render = () => { drawings++; drawn(); };
const docs = (list) => ({ docs: list.map(d => ({ id: d.id, data: () => d })) });
hear.streams(docs([{ id: "w1", title: "One", state: "idle", no: 1 }])); hear.items(docs([])); hear.talk(docs([])); const at = drawings; await wait(100);
finish({ at, drawings, shown: shown() });
""")
        self.assertEqual((result["at"], result["drawings"], result["shown"]), (0, 1, ["w1"]))


class ServerTest(test_board.BoardTest):
    def test_a_note_is_one_batch_that_the_board_takes_once(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "state": "idle"}})
        batch = [{"op": "add", "collection": "items", "press": PRESS, "data": {"stream": "w1", "kind": "question", "askedBy": "you", "title": "Stop", "reply": "Stop", "status": "answered"}},
                 {"op": "add", "collection": "talk", "press": PRESS, "data": {"stream": "w1", "item": "", "who": "you", "kind": "note", "text": "Stop"}}]
        answers = [self.write(*batch) for _ in range(2)]
        self.assertEqual([[bool(made.get("again")) for made in answer["results"]] for _, answer in answers], [[False, False], [True, True]])
        for collection in ("items", "talk"):
            self.assertEqual([doc["id"] for doc in self.call("GET", "/api/docs/" + collection)[1]["docs"]], [PRESS], collection)

    def test_the_page_asks_again_a_second_after_its_connection_broke(self):
        """The browser's own time is three seconds, in which a page whose server was replaced by a newer one shows nothing new."""
        self.start_server()
        heads = {}
        for role in ("page", "waiter"):
            with socket.create_connection(("127.0.0.1", self.info["port"]), timeout=10) as connection:
                connection.sendall(("GET /events?role=%s&session=home&token=%s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % (role, self.info["token"], self.info["port"])).encode())
                lines = connection.makefile("rb")
                while lines.readline().strip():
                    pass
                heads[role] = lines.readline().decode().strip()
        self.assertEqual(heads["page"], "retry: 1000")
        self.assertTrue(heads["waiter"].startswith("event: "), heads["waiter"])


if __name__ == "__main__":
    unittest.main()
