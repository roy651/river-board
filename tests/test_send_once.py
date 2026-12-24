"""Tests of what the person sends from the page: the box is empty from the press on, the words stand below it as being sent, they go
out once however often it is pressed, and a send that fails brings them back. The whole page in headless Chrome, on a board that
answers slowly or refuses, and what the board's server makes of the one batch that a send is.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_send_once.py
"""

import json
import socket
import unittest

import test_board
import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card
from test_page_0430 import NOTE, item, team_note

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
const box = () => byId("ask-w1"), send = () => button(byId("notebar-w1").querySelector(".noterow"), "Send");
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
// With words typed since, those stay, behind the ones that came back.
type(box(), "One"); drafts["ask:w1"].files = []; enter(box()); type(box(), "two"); await wait(600); result.both = box().value;
refuse = null; enter(box()); await wait(600); result.end = [box().value, state.error, taken().at(-1)[1][0].data.reply];
finish(result);
""")
        self.assertEqual(result["back"], ["Stop the run", ["f"], [], "Could not save: the disk is full. Your text is still in the box."])
        self.assertEqual((result["again"], result["lost"]), (True, ["Stop the run", "The board has not answered yet. Your text is kept: press again, it goes out once."]))
        self.assertEqual((result["both"], result["end"]), ("One\ntwo", ["", "", "One\ntwo"]))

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
const ask = (id) => byId("src-w1-i" + id), box = (id) => byId("reply-" + id), send = (id) => button(ask(id), "Send"), result = {};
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
button(ask("r"), "Mark done").click(); button(ask("r"), "Mark done").click(); result.marks = going("r"); await wait(600); result.mark = taken().map(([, writes]) => writes.map(w => w.data.choice || w.data.kind));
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
  reply: [() => byId("src-note-n1-inote-n1"), "teamtext-note-n1", (root) => button(root, "Reply to Alice")],
  done: [() => byId("src-note-n1-inote-n1"), "teamtext-note-n1", (root) => button(root, "Done")],
  held: [() => byId("src-w1-iheld"), "note-held", (root) => button(root, "Send through the board")],
  send: [() => byId("panel-w2"), "sendtext-w2", (root) => button(root, "Send")],
  tell: [() => byId("tell-note-n2"), "telltext-note-n2", (root) => button(root, "Send and done")],
  reopen: [() => byId("panel-w3"), "reopentext-w3", (root) => button(root, "Open again")],
};
const open = { send: () => { openPanel(state.streams.find(s => s.id === "w2"), "send"); button(byId("panel-w2"), "Alice").click(); }, tell: () => openTell(state.streams.find(s => s.id === "note-n2"), ""), reopen: () => openPanel(state.streams.find(s => s.id === "w3"), "reopen") };
for (const [name, [root, id, press]] of Object.entries(forms)) {
  if (open[name]) { open[name](); await wait(20); }
  refuse = new Error("busy"); type(byId(id), "It is out"); const old = press(root()); old.click(); old.click(); await wait(20);
  const words = byId(id) ? byId(id).value : ""; render(); const during = said(root());
  await wait(600); const back = [byId(id).value, state.error.startsWith("Could not save: busy"), said(root())];
  refuse = null; press(root()).click(); await wait(600);
  result[name] = [words, during, back, taken().map(([what, body]) => [what, body.text])];
}
finish(result);
""")
        for name, (call, who) in {"reply": ("reply", ""), "done": ("done", " to Alice"), "held": ("sendItem", ""), "send": ("send", " to Alice"), "tell": ("done", " to Alice"), "reopen": ("reopen", "")}.items():
            with self.subTest(name):
                self.assertEqual(result[name], ["", ["You, sending" + who + "It is out"], ["It is out", True, []], [[call, "It is out"]] * 2])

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
