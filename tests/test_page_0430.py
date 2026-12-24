"""Tests of the page of river-board 0.43.0, the whole page in headless Chrome at 1280 and 390 px: finished and waiting cards,
the note an ask holds, notes between teammates, the panel of the Actions menu, and each area remembering where the person was.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_page_0430.py
"""

import unittest

import test_team3_page
from test_areas_0410 import LAB, OPS
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

READ_ASK = {"id": "fin", "stream": "w2", "kind": "action", "askedBy": "claude", "title": "Finished: Released, all green", "options": ["Read"], "finish": True, "status": "open", "order": 1, "n": 5}
NOTE = "The release is out.\nTell me when you have it."


def item(id, stream, **extra):
    return dict({"id": id, "stream": stream, "kind": "action", "askedBy": "claude", "title": "Ask " + id, "status": "open", "order": 1, "n": 1}, **extra)


def team_note(id, state="incoming", fyi=False, **team):
    """A teammate's note on this board, as (card, item)."""
    return (card(id, 80, state, title="From Alice: Look at this", team=dict({"noteId": id[5:], "role": "recipient", "from": {"id": "alice", "name": "Alice"}, "to": [{"id": "bob", "name": "Bob"}], "fyi": fyi}, **team)),
            {"id": id, "stream": id, "kind": "team", "askedBy": "team", "by": {"id": "alice", "name": "Alice"}, "title": "Look at this", "blocks": [{"t": "p", "v": "Look at this"}],
             "status": "open" if state == "incoming" else "closed", "order": 1, "fyi": fyi, "at": "2026-12-01T10:00:00Z", "n": 1})


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team

    def board(self, streams, items=(), **docs):
        return {"docs": dict({"streams": list(streams), "items": list(items)}, **docs), "team": self.team(), "listening": {"sessions": ["home"], "home": "home"}}

    def small(self, fixture, script):
        return probe_in_frame(self, 390, fixture, script, ["--virtual-time-budget=20000"])

    # Finished cards.

    def test_a_finished_card_waits_below_the_real_questions_with_one_button(self):
        long = [{"t": "p", "v": "Line " + str(n)} for n in range(60)]
        streams = [card("w1", 1, "you"), dict(card("w2", 2, "you", blocks=long), updatedAt="2026-12-05T10:00:00Z"), card("w3", 3, "you")]
        fixture = self.board(streams, [item("q1", "w1"), READ_ASK, item("q3", "w3")])
        script = """
const pills = (id) => [...document.querySelectorAll('.stream[data-stream="' + id + '"] .pill')].map(p => p.textContent);
const result = { order: shown(), finished: pills("w2"), asks: pills("w1"), need: frame("w2").includes(" need") };
manualOn = true; state.meta = [{ id: "order", ids: ["w2", "w1", "w3"] }]; render(); result.manual = shown(); manualOn = false; render();
byId("head-w2").click(); await wait(50);
// It opens on what there is to read, with the button in reach however long that is.
const row = byId("read-fin").closest(".actions"), at = row.getBoundingClientRect();
result.opens = [byId("tab-updates-w2").getAttribute("aria-selected"), row.textContent, at.bottom <= innerHeight, document.querySelector(".stream .face").getBoundingClientRect().bottom > innerHeight];
byId("tab-needs-w2").click(); await wait(50);
const ask = byId("src-w2-ifin");
result.ask = [ask.querySelector(".item-title").textContent, buttons(ask).slice(1), !!ask.querySelector("textarea")];
byId("read-fin").click(); await wait(50);
finish(result);
"""
        result = self.probe(fixture, script)
        self.assertEqual((result["order"], result["manual"]), (["w1", "w3", "w2"], ["w1", "w3", "w2"]))
        self.assertEqual((result["finished"], result["asks"], result["need"]), (["finished, unread", "new"], ["your move", "1 needs you"], False))
        self.assertEqual(result["opens"], ["true", "ReadFinished: Released, all green", True, True])
        self.assertEqual(result["ask"], ["Finished: Released, all green", ["Read"], False])
        self.assertEqual([write["data"]["choice"] for name, writes in result["calls"] if name == "batch" for write in writes if write.get("doc_id") == "fin"], ["Read"])
        small = self.small(fixture, script)
        self.assertEqual((small["order"], small["opens"][2:]), (["w1", "w3", "w2"], [True, True]))

    def test_read_on_a_teammates_note_asks_first_what_to_tell_them(self):
        note, first = team_note("note-n1", "you")
        fixture = self.board([note], [first, dict(READ_ASK, id="fin", stream="note-n1")])
        result = self.probe(fixture, """
let answer; window.board.team.done = (body) => { calls.push(["done", body]); return new Promise(done => { answer = done; }); };
byId("head-note-n1").click(); await wait(50);
const result = { before: buttons(byId("notebar-note-n1").querySelector(".teamform")) };
byId("read-fin").click(); await wait(50);
const form = byId("tell-note-n1");
result.form = [form.firstChild.textContent, byId("telltext-note-n1").value, buttons(form), document.activeElement.id];
type(byId("telltext-note-n1"), "  "); result.empty = button(form, "Send and done").disabled;
type(byId("telltext-note-n1"), "It is out"); render();
button(byId("tell-note-n1"), "Cancel").click(); await wait(20); result.back = byId("teamtext-note-n1").value; byId("read-fin").click(); await wait(20); result.again = byId("telltext-note-n1").value;
const send = button(byId("tell-note-n1"), "Send and done"); send.click(); await wait(30);
result.waiting = [buttons(byId("tell-note-n1")), byId("tell-note-n1").textContent];
send.click(); answer({}); await wait(30);
result.gone = !byId("tell-note-n1");
finish(result);
""")
        self.assertEqual(result["before"], ["Reply to Alice", "Done..."])
        self.assertEqual(result["form"], ["Tell Alice it is done?", "Released, all green", ["Send and done", "Done without a word", "Cancel"], "telltext-note-n1"])
        self.assertEqual((result["back"], result["again"]), ("It is out", "It is out"))
        self.assertEqual((result["empty"], result["waiting"], result["gone"]), (True, [[], "You, sending to AliceIt is out"], True))
        self.assertEqual([call for call in result["calls"] if call[0] in ("done", "batch")], [["done", {"card": "note-n1", "text": "It is out", "tell": True}]])

    def test_open_again_on_a_done_and_an_archived_card(self):
        fixture = self.board([card("w1", 1, "done"), card("w2", 2, "idle", archived=True), card("w3", 3, "idle")])
        result = self.probe(fixture, """
window.board.reopen = record("reopen", {});
const open = async (id) => { byId("head-" + id).click(); await wait(30); byId("actions-" + id).click(); await wait(30); };
byId("archiveFold").open = true;
await open("w1"); const result = { done: buttons(byId("actionsmenu-w1")).includes("Open again...") };
button(byId("actionsmenu-w1"), "Open again...").click(); await wait(30);
const hint = () => byId("panel-w1").querySelector(".hint").textContent;
result.quiet = hint(); type(byId("reopentext-w1"), "One case is missing"); result.wakes = hint();
byId("reopengo-w1").click(); await wait(50); result.closed = !byId("panel-w1");
await open("w3"); result.idle = buttons(byId("actionsmenu-w3")).includes("Open again...");
await open("w2"); result.archived = buttons(byId("actionsmenu-w2")).slice(-2);
finish(result);
""")
        self.assertEqual((result["done"], result["idle"], result["archived"], result["closed"]), (True, False, ["Bring back to the board", "Open again..."], True))
        self.assertEqual((result["quiet"], result["wakes"]), ("The card goes back to idle. Nobody wakes without a text.", "The card goes back to idle, and Claude gets this as a note."))
        self.assertEqual([call for call in result["calls"] if call[0] == "reopen"], [["reopen", {"card": "w1", "text": "One case is missing"}]])

    # Waiting cards.

    def test_the_pill_of_a_blocked_card_links_to_what_it_waits_on_and_that_card_says_who_waits(self):
        by = lambda card_id, **more: dict({"by": "session", "card": card_id, "label": "OLD", "title": "Commit it"}, **more)
        fixture = self.board([card("w1", 20, "you", sub=10), card("w2", 20, "blocked", sub=11, blocked="Waiting on OLD. The page is new", blockedBy=by("w1", item="ask")),
                              card("w3", 3, "blocked", blocked="Waiting on W20.10", blockedBy=by("w1")), card("w4", 4, "blocked", blocked="Waiting on W20.10", blockedBy=by("w1")),
                              card("w5", 5, "blocked", blocked="Waiting on Iris"), card("w6", 6, "blocked", blocked="Waiting on Alice's W12", blockedBy={"member": "alice", "card": "a12", "label": "W12", "title": "Ship"})], [item("ask", "w1", n=3)])
        script = """
const pill = (id) => document.querySelector('.stream[data-stream="' + id + '"] .pill.blocked');
const result = { title: headLines("w2")[0], pills: ["w2", "w3", "w5", "w6"].map(id => [pill(id).textContent, pill(id).tagName]), waiters: [...byId("head-w1").querySelectorAll(".waiters")].map(l => l.textContent), wide: document.documentElement.scrollWidth };
pill("w2").click(); await wait(80);
result.jumped = [expanded.w1 === true, expanded.w2 === true, byId("src-w1-iask").classList.contains("jumpmark")];
byId("head-w1").querySelector(".waiters .famlink").click(); await wait(80); result.back = expanded.w2 === true;
finish(result);
"""
        result = self.probe(fixture, script)
        self.assertEqual(result["title"], "Blocked. Waiting on OLD, Commit it. The page is new.")  # the title is this page's own addition
        self.assertEqual(result["pills"], [["blocked by W20.10-A3", "BUTTON"], ["blocked by W20.10", "BUTTON"], ["blocked", "SPAN"], ["blocked by Alice's W12", "BUTTON"]])
        self.assertEqual(sorted(result["waiters"]), ["W20.11 waits on W20.10-A3", "W3, W4 wait on this"])
        self.assertEqual((result["jumped"], result["back"]), ([True, False, True], True))
        self.assertLessEqual(self.small(fixture, script)["wide"], 390)

    # Notes.

    def test_the_note_an_ask_holds_goes_out_as_it_was_edited_at_one_press(self):
        held = item("ask", "w1", title="Tell Alice", to="alice", options=["Skip it"], blocks=[{"t": "p", "v": "Draft:"}, {"t": "note", "v": NOTE}])
        track = card("track-n9", 1, "blocked", sub=1, parent="w1", team={"role": "sender", "to": [{"id": "alice", "name": "Alice"}]}, blocked="Sent, not opened yet")
        fixture = self.board([card("w1", 1, "you"), track], [held, dict(held, id="stranger", to="dora", n=2), dict(held, id="old", n=3, status="closed", sent={"at": "2026-12-22T14:42:00Z", "to": "Alice", "by": "board", "noteId": "n9"})])
        script = """
const sends = []; let refuse = true;
window.board.team.sendItem = (body) => { sends.push(body); return new Promise((done, no) => setTimeout(() => refuse ? no(new Error("busy")) : done({ sent: { at: "2026-12-22T14:42:00Z", to: "Alice", by: body.how, noteId: "n9" } }), 100)); };
byId("head-w1").click(); await wait(50);
const ask = () => byId("src-w1-iask"), strange = byId("src-w1-istranger");
const answers = button(ask(), "Answer Claude"), result = { second: [answers.className, byId("reply-ask").placeholder, ask().querySelectorAll("button.primary").length], buttons: buttons(ask()).slice(1), stranger: [button(strange, "Send through the board").disabled, strange.querySelectorAll("textarea").length], text: byId("note-ask").value };
type(byId("note-ask"), "Edited here"); render(); result.kept = byId("note-ask").value;
const old = byId("noteboard-ask"); old.click(); await wait(20); render(); old.click();
result.waiting = [!byId("noteboard-ask"), !byId("noteself-ask")]; await wait(200);  // the note stands there as being sent
result.after = [byId("note-ask").value, byId("noteboard-ask").disabled];  // refused: the text stays
refuse = false; byId("noteboard-ask").click(); await wait(200);
result.said = byId("movedText").textContent; result.undo = byId("movedUndo").hidden;
const line = byId("src-w1-iold").querySelector(".wait"); result.line = line.textContent; line.querySelector(".famlink").click(); await wait(50); result.track = expanded["track-n9"] === true;
finish(Object.assign(result, { sends: sends.map(({ draft, keepOpen, ...body }) => body) }));
"""
        result = self.probe(fixture, script)
        self.assertEqual(result["buttons"], ["Everyone", "Alice", "Cara", "Send through the board", "I send it myself", "Skip it", "Answer Claude", "Mark done"])
        self.assertEqual(result["second"], ["", "An answer to Claude about this. It does not go out with the note", 1])
        self.assertEqual((result["stranger"], result["text"], result["kept"]), ([True, 2], NOTE, "Edited here"))
        self.assertEqual((result["waiting"], result["after"]), ([True, True], ["Edited here", False]))
        self.assertEqual(result["sends"], [{"item": "ask", "to": ["alice"], "text": "Edited here", "how": "board", "waits": True}] * 2)
        self.assertEqual((result["said"], result["undo"], result["line"], result["track"]), ("Sent to Alice at 14:42.", True, "Sent to Alice at 14:42. W1.1", True))
        self.assertEqual(self.small(fixture, script)["said"], "Sent to Alice at 14:42.")

    def test_a_reply_empties_the_box_and_goes_once_however_often_it_is_pressed(self):
        note, first = team_note("note-n1")
        line = {"id": "r", "stream": "note-n1", "item": "", "who": "you", "kind": "reply", "text": "It is", "at": "2026-12-22T16:44:59Z"}
        result = self.probe(self.board([note], [first]), """
const sends = []; let answer, refuse;
window.board.team.reply = (body) => { sends.push(body); return new Promise((done, no) => { answer = done; refuse = no; }); };
byId("head-note-n1").click(); await wait(50);
const box = () => byId("teamtext-note-n1"), press = () => button(byId("src-note-n1-inote-n1"), "Reply to Alice").click();
type(box(), "It is"); press();
// The board's event draws the card again before the answer is here: on 12-22 the text and an enabled button came back so.
state.talk = [""" + str(line).replace("'", '"') + """]; render();
const result = { pressed: [box().value, button(byId("src-note-n1-inote-n1"), "Reply to Alice").disabled] };
press(); press(); answer({}); await wait(30); result.after = [box().value, document.querySelector(".replied").textContent]; press(); result.asked = byId("src-note-n1-inote-n1").textContent.includes("Write the reply first");
// A lost answer: the text comes back, and the same text goes again under the same id. With words typed since it stands above them.
type(box(), "And the lab"); press(); refuse(new Error("lost")); await wait(30); result.back = box().value; press(); answer({}); await wait(30);
type(box(), "One"); press(); type(box(), "two"); refuse(new Error("lost")); await wait(30); result.both = [box().value, document.querySelector('[id^="notsent-"] .txt').textContent];
// The same words again on purpose, after they went out, are a new reply. One the board had already says so.
type(box(), "Any news?"); press(); answer({}); await wait(30); type(box(), "Any news?"); press(); answer({ again: true }); await wait(30); result.again = byId("movedText").textContent;
finish(Object.assign(result, { sends }));
""")
        self.assertEqual((result["pressed"], result["after"][0], result["asked"], result["back"], result["both"]), (["", True], "", True, "And the lab", ["two", "One"]))
        self.assertIn("16:44: It is", result["after"][1])
        self.assertEqual([send["text"] for send in result["sends"]], ["It is", "And the lab", "And the lab", "One", "Any news?", "Any news?"])
        ids = [send["clientId"] for send in result["sends"]]
        self.assertEqual((ids[1] == ids[2], len(set(ids)), result["again"]), (True, 5, "This had gone out already, so it was not sent again."))

    def test_an_fyi_note_can_be_answered_and_shows_the_area_it_came_from(self):
        note, first = team_note("note-n1", fyi=True, area="Board development")
        result = self.probe(self.board([note], [first]), """
byId("head-note-n1").click(); await wait(50);
const title = document.querySelector("#head-note-n1 .stream-title"), form = byId("src-note-n1-inote-n1");
const result = { chip: title.firstElementChild.textContent, title: state.streams[0].title, buttons: buttons(form).filter(t => t.length > 1).slice(1) };
const now = () => byId("src-note-n1-inote-n1");
type(byId("teamtext-note-n1"), "Thanks"); button(form, "Got it").click(); await wait(30); result.unsent = [byId("teamtext-note-n1").value, now().textContent.includes("Your reply is not sent")];
button(now(), "Reply to Alice").click(); await wait(30); button(now(), "Got it").click(); await wait(30);
setView("split"); await wait(30); result.row = byId("row-note-n1").querySelector(".areatag").textContent;
finish(result);
""")
        self.assertEqual((result["chip"], result["row"], result["title"], result["buttons"]), ("Board development", "Board development", "From Alice: Look at this", ["Got it", "Reply to Alice"]))
        self.assertEqual(result["unsent"], ["Thanks", True])
        self.assertEqual([(name, body.get("text")) for name, body in result["calls"] if name in ("reply", "done")], [("reply", "Thanks"), ("done", None)])

    def test_take_it_goes_to_the_chosen_tabs_area_and_opens_the_card(self):
        note, first = team_note("note-n1")
        about, second = team_note("note-n2", about={"mine": True, "card": "w1", "label": "W1", "title": "Mine", "member": "bob"})
        fixture = self.board([note, about, card("w1", 1, "idle", area="Ops")], [first, second], meta=[{"id": "areas", "areas": [LAB, OPS]}])
        fixture["folds"] = "default"
        result = self.probe(fixture, """
window.board.team.take = record("take", { taken: "note-n1", label: "W80", area: "Lab", session: "beta" });
goToTab("a:lab"); goToTab(null); goToTab("s:"); byId("head-note-n1").click(); await wait(50);
const result = { choice: byId("takearea-note-n1").value };
delete drafts["team:note-n1"]; goToTab(null); byId("head-note-n1").click(); await wait(50); result.inAll = byId("takearea-note-n1").value;
byId("takearea-note-n1").value = "a:lab"; byId("takearea-note-n1").dispatchEvent(new Event("change"));
button(byId("src-note-n1-inote-n1"), "Take it").click(); await wait(80);
result.said = byId("movedText").textContent; result.open = !!byId("head-note-n1") && expanded["note-n1"];
byId("head-note-n2").click(); await wait(50); result.about = [!!byId("takearea-note-n2"), byId("under-note-n2").value];
finish(result);
""")
        self.assertEqual((result["choice"], result["inAll"], result["said"], result["open"], result["about"]), ("s:", "s:", "It is W80 now, in Lab.", True, [False, "w1"]))
        self.assertEqual([body for name, body in result["calls"] if name == "take"], [{"card": "note-n1", "area": "lab"}])

    def test_a_tracking_card_shows_a_line_for_each_person(self):
        track = card("track-n1", 9, "blocked", team={"role": "sender", "to": []}, blocked="Avery: taken, no answer yet\nIris: sent, not opened yet")
        line = {"id": "t", "stream": "track-n1", "item": "", "who": "team", "by": {"id": "iris", "name": "Iris"}, "kind": "reply", "text": "It is", "at": "2026-12-22T16:44:59Z", "times": 3}
        result = self.probe(self.board([track], talk=[line]), 'const lines = headLines("track-n1"); expanded["track-n1"] = true; tabs["track-n1"] = "talk"; render(); finish({ lines, who: document.querySelector("#talk-track-n1 .who").textContent });')
        self.assertEqual(result["lines"], ["Avery: taken, no answer yet", "Iris: sent, not opened yet"])
        self.assertTrue(result["who"].endswith(" · reply · came 3 times, shown once"), result["who"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PanelTest(PageTest):
    """The forms of the Actions menu, in a panel of their own (PageTest's tests do not run again here)."""

    PRESS = """
const open = async (id, label) => { byId("actions-" + id).click(); await wait(30); button(byId("actionsmenu-" + id), label).click(); await wait(30); };
const outside = () => byId("boardTitle").dispatchEvent(new MouseEvent("click", { bubbles: true }));
byId("head-w1").click(); await wait(30);
"""

    def fixture(self):
        return self.board([card("w1", 1, "idle", area="Ops"), card("w2", 2, "idle")], meta=[{"id": "areas", "areas": [LAB, OPS]}])

    def test_it_closes_on_a_click_outside_on_escape_and_when_the_card_changes_its_area(self):
        script = self.PRESS + """
const result = { shut: [] };
for (const [label, id] of [["Move to area...", "movearea-w1"], ["Move under...", "under-w1"], ["Send to...", "sendtext-w1"]]) {
  await open("w1", label); const there = !!byId(id) && !!byId(id).closest(".popmenu.panel"), focused = document.activeElement.id;
  byId(id).click(); await wait(20); const stays = !!byId("panel-w1");
  outside(); await wait(20); const clicked = !byId("panel-w1");
  await open("w1", label); key(document.activeElement, "Escape"); await wait(20);
  result.shut.push([there, focused === id, stays, clicked, !byId("panel-w1"), document.activeElement.id]);
}
await open("w1", "Move to area..."); const box = byId("panel-w1").getBoundingClientRect();
result.inside = box.left >= 0 && box.right <= innerWidth && box.width > 200 || [box.left, box.right, box.width, innerWidth];
state.streams.find(s => s.id === "w1").area = "Lab"; render(); result.moved = !byId("panel-w1");  // a drop, or another window
result.wide = document.documentElement.scrollWidth;
finish(result);
"""
        for result in (self.probe(self.fixture(), script), self.small(self.fixture(), script)):
            self.assertEqual(result["shut"], [[True, True, True, True, True, "actions-w1"]] * 3)
            self.assertEqual((result["inside"], result["moved"]), (True, True))
        self.assertLessEqual(result["wide"], 390)

    def test_a_note_begun_and_left_is_still_there_and_goes_once(self):
        result = self.probe(self.fixture(), self.PRESS + """
let answer; window.board.team.send = (body) => { calls.push(["send", body]); return new Promise(done => { answer = done; }); };
await open("w1", "Send to..."); button(byId("panel-w1"), "Alice").click(); type(byId("sendtext-w1"), "Half a no"); outside(); await wait(20);
byId("actions-w1").click(); await wait(20); const result = { entry: buttons(byId("actionsmenu-w1")).filter(t => t.startsWith("Send to")) }; byId("actions-w1").click(); await wait(20);
await open("w1", "Send to... (begun)"); result.text = byId("sendtext-w1").value; type(byId("sendtext-w1"), "Half a note");
const send = button(byId("panel-w1"), "Send"); send.click(); render(); result.waiting = !button(byId("panel-w1"), "Send"); send.click(); answer({}); await wait(30);
result.gone = [!byId("panel-w1"), "w1" in sendingTo];
finish(result);
""")
        self.assertEqual((result["entry"], result["text"], result["waiting"], result["gone"]), (["Send to... (begun)"], "Half a no", True, [True, False]))
        sends = [body for name, body in result["calls"] if name == "send"]
        self.assertEqual([(body["card"], body["to"], body["text"]) for body in sends], [("w1", ["alice"], "Half a note")])
        self.assertRegex(sends[0]["clientId"], r"^[0-9a-f]{24}$")


for name in [name for name in dir(PageTest) if name.startswith("test_") and name not in PanelTest.__dict__]:
    setattr(PanelTest, name, None)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PlacesTest(unittest.TestCase):
    """Each area remembers where the person was."""

    probe = test_team3_page.PageChromeTest.probe

    def fixture(self):
        long = [{"t": "p", "v": "Line " + str(n)} for n in range(90)]
        streams = [card("a%d" % n, n, "running", area="Lab", owner="beta", blocks=long) for n in range(1, 31)] + [card("h%d" % n, 100 + n, "running", blocks=long) for n in range(1, 31)]
        lines = [{"id": "t" + s["id"], "stream": s["id"], "who": "claude", "kind": "update", "at": "2026-11-01T10:00:00Z", "text": "Said"} for s in streams]
        return {"docs": {"streams": streams, "talk": lines, "meta": [{"id": "areas", "areas": [LAB]}]}, "listening": {"sessions": ["home", "beta"], "home": "home"}}

    HELPERS = """
const tab = async (id) => { byId(id).dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); byId(id).click(); await wait(400); };
const inCard = (id) => { const t = [...document.querySelectorAll('.stream[data-stream="' + id + '"] > .tabs .tab')].find(t => t.getAttribute("aria-selected") === "true"); return t ? t.id.split("-")[1] : ""; };
const at = () => splitShown() ? [chosenId, inCard(chosenId), byId("splitList").scrollTop, byId("splitPane").scrollTop] : [Object.keys(expanded).filter(id => expanded[id] && byId("head-" + id)).sort(), Math.round(scrollY)];
"""

    def test_split_view_comes_back_to_the_card_its_tab_and_both_scrolls_also_after_a_reload(self):
        result = self.probe(self.fixture(), self.HELPERS + """
if (sessionStorage.getItem("phase")) {
  const kept = JSON.parse(sessionStorage.getItem("phase"));
  kept.reloaded = at(); kept.draft = drafts["ask:a7"] && drafts["ask:a7"].reply; tabs.a7 = "talk"; render(); kept.box = byId("ask-a7").value;
  await tab("tab-*"); kept.allReloaded = at();
  finish(kept); return;
}
const result = {}; setView("split"); await wait(50);
await tab("tab-a:lab"); byId("row-a7").click(); await wait(30); byId("tab-updates-a7").click(); await wait(30);
document.dispatchEvent(new WheelEvent("wheel", { bubbles: true }));  // as a person scrolls: from then on the page no longer goes back by itself
byId("splitList").scrollTop = 140; byId("splitPane").scrollTop = 600; type(byId("ask-a7"), "Half typed"); await wait(400); result.lab = at();
await tab("tab-*"); byId("row-h9").click(); await wait(30); byId("tab-talk-h9").click(); await wait(400); byId("splitList").scrollTop = 900; await wait(400); result.all = at();
// The card gets an ask and news meanwhile: the tab the person was on all the same.
state.items = [{ id: "new", stream: "a7", kind: "decision", askedBy: "claude", title: "New", status: "open", n: 1 }]; state.streams.find(s => s.id === "a7").updatedAt = "2099-01-01T00:00:00Z"; render();
await tab("tab-a:lab"); result.back = at(); result.typed = byId("ask-a7").value; result.mark = byId("tab-needs-a7").textContent; state.items = []; render();
await tab("tab-*"); result.allBack = at(); await tab("tab-a:lab");
sessionStorage.setItem("phase", JSON.stringify(result)); location.reload(); await wait(100000);
""")
        self.assertEqual(result["lab"][:3], ["a7", "updates", 140])
        self.assertGreater(result["lab"][3], 300)
        self.assertEqual((result["back"], result["typed"], result["mark"]), (result["lab"], "Half typed", "Needs you1"))
        self.assertEqual((result["all"][:3], result["allBack"]), (["h9", "talk", 900], result["all"]))
        self.assertEqual((result["reloaded"], result["draft"], result["box"], result["allReloaded"]), (result["lab"], "Half typed", "Half typed", result["all"]))

    def test_stacked_view_comes_back_to_the_open_cards_and_the_scroll(self):
        result = self.probe(self.fixture(), self.HELPERS + """
const result = {};
await tab("tab-a:lab"); byId("head-a3").click(); byId("head-a5").click(); await wait(30); byId("tab-talk-a5").click(); await wait(30); window.scrollTo(0, 700); await wait(400); result.lab = at();
await tab("tab-s:"); byId("head-h2").click(); await wait(30); window.scrollTo(0, 60); await wait(400); result.home = at();
await tab("tab-a:lab"); result.back = [at(), inCard("a5")];
await tab("tab-s:"); result.homeBack = at();
// The Team page and back.
byId("teamToggle").click(); await wait(300); window.scrollTo(0, 0); await wait(300); byId("boardTab").click(); await wait(300); result.afterTeam = at();
finish(result);
""")
        self.assertEqual(result["lab"], [["a3", "a5"], 700])
        self.assertEqual((result["back"], result["home"]), ([result["lab"], "talk"], [["h2"], 60]))
        self.assertEqual((result["homeBack"], result["afterTeam"]), (result["home"], result["home"]))

    def test_a_card_that_left_gives_its_place_to_the_next_and_a_link_wins(self):
        result = self.probe(self.fixture(), self.HELPERS + """
const result = {}; setView("split"); await wait(50);
await tab("tab-a:lab"); result.order = [...document.querySelectorAll("#splitList .splitrow")].map(r => r.dataset.stream);
byId("row-a7").click(); await wait(400); await tab("tab-s:");
state.streams.find(s => s.id === "a7").area = null; state.streams.find(s => s.id === "a7").owner = "home"; state.streams.find(s => s.id === "a8").archived = true; render();
await tab("tab-a:lab"); result.moved = at();
// Archived while it shows: the next one again.
state.streams.find(s => s.id === result.moved[0]).archived = true; render(); await wait(300); result.archived = chosenId;
// A link to a card of the area, pressed elsewhere: it shows, and is where the area comes back to.
await tab("tab-s:"); openCard(state.streams.find(s => s.id === "a20")); await wait(600); result.link = [chosenTab(), chosenId];
await tab("tab-*"); await tab("tab-a:lab"); result.linkBack = chosenId;
finish(result);
""")
        order = [card_id for card_id in result["order"] if card_id not in ("a7", "a8")]
        after = [card_id for card_id in result["order"][result["order"].index("a7") + 1:] if card_id != "a8"]
        self.assertEqual((result["moved"][0], result["archived"]), (after[0], after[1]), order)
        self.assertEqual((result["link"], result["linkBack"]), (["a:lab", "a20"], "a20"))

    def test_another_window_does_not_move_this_one(self):
        result = self.probe(self.fixture(), self.HELPERS + """
const result = {}; setView("split"); await wait(50); await tab("tab-a:lab"); byId("row-a7").click(); await wait(400);
// What another window writes to the browser's store while both are open.
localStorage.setItem("board-tab", "s:"); localStorage.setItem("board-places", JSON.stringify({ "a:lab": { card: "a2", list: 0, pane: 0 } })); localStorage.setItem("board-split-selected", "h1");
render(); result.here = [chosenTab(), chosenId]; await tab("tab-*"); await tab("tab-a:lab"); result.back = chosenId;
finish(result);
""")
        self.assertEqual((result["here"], result["back"]), (["a:lab", "a7"], "a7"))


if __name__ == "__main__":
    unittest.main()
