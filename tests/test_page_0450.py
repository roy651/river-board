"""Tests of the page of river-board 0.45.0, the whole page in headless Chrome at 1280 and 390 px: a session that stopped and the
sign-in reminder, the one choice wherever a note goes out, unread replies, a state the board does not know, and the tick for a
run's result on the phone.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_page_0450.py
"""

import json
import unittest
from datetime import datetime, timedelta, timezone

import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame
from test_page_0430 import NOTE, item

A, B = "a0000000-0000-4000-8000-000000000001", "b0000000-0000-4000-8000-000000000002"
LONG_AGO = "2026-12-01T07:00:00Z"


def utc(**time):
    return (datetime.now(timezone.utc) + timedelta(**time)).strftime("%Y-%m-%dT%H:%M:%SZ")


def conversation(name, listening=False, **more):
    return dict({"agent": "claude", "agentName": "Claude Code", "shortName": "Claude", "repliesThroughHooks": False, "start": LONG_AGO, "resume": "claude --resume x",
                 "names": {name: {"since": LONG_AGO, "heard": LONG_AGO, "listening": listening}}}, **more)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    board, small = test_page_0430.PageTest.board, test_page_0430.PageTest.small

    # A session that stopped.

    def test_a_stopped_session_says_why_on_its_chip_its_tab_and_under_the_tabs(self):
        at = utc(minutes=-90)
        stop = {"at": at, "why": "its sign-in has run out", "cure": "Type /login in its terminal, then write to it again."}
        fixture = self.board([card("w1", 1, "running"), card("w2", 2, "idle", owner="beta"), card("w3", 3, "idle", owner="gamma")], meta=[{"id": "areas", "areas": [{"id": "lab", "name": "Lab", "session": "beta"}]}])
        records = lambda stopped: {A: conversation("home", listening=True, **stopped), B: conversation("beta", **stopped)}
        # The waiter of a stopped session still runs, and its card still says running.
        fixture["listening"] = {"sessions": ["home"], "home": "home", "records": records({"stopped": stop})}
        script = """
const texts = (root, name) => [...root.querySelectorAll(name)].map(e => e.textContent), look = () => ({ chip: [byId("listening").textContent, byId("listening").className, byId("listening").title], marks: byId("homeMarks").textContent,
  tabs: [...document.querySelectorAll("#boardTabs .tab")].map(t => t.textContent), lab: [...document.querySelectorAll("#boardTabs .tab")].find(t => t.textContent.startsWith("Lab")).title,
  lines: [...byId("sessionLines").children].map(l => l.firstChild.textContent), wide: document.documentElement.scrollWidth - innerWidth, card: texts(byId("head-w2"), ".owner").join() });
const result = { stopped: look() };
openSessionInfo("home"); result.info = byId("sessionBody").textContent; closePlacePanel();
byId("sessionLines").firstChild.dataset.same = "1"; render(); result.same = byId("sessionLines").firstChild.dataset.same;
byId("stopHide-beta").click(); const lines = () => [...byId("sessionLines").children].map(l => l.firstChild.textContent); result.hidden = [lines().length, look().tabs.filter(t => t.includes("stopped")).length];
listeningChanged(Object.assign({}, listening, { records: """ + json.dumps(records({"stopped": dict(stop, at=LONG_AGO)})) + """ })); result.next = lines().length;
listeningChanged(Object.assign({}, listening, { records: """ + json.dumps(records({})) + """ })); result.again = look();
finish(result);
"""
        result = self.probe(fixture, script)
        when = "stopped at " + at[11:16]
        full = when + ": its sign-in has run out. Type /login in its terminal, then write to it again."
        seen = result["stopped"]
        self.assertEqual(seen["chip"], [when, "sessionchip notlistening", "It " + full])
        self.assertEqual(seen["marks"], "")  # said once in the header
        self.assertEqual([text for text in seen["tabs"] if when in text], ["home" + when, "beta" + when])
        self.assertIn(when, seen["lab"])
        self.assertIn(when, seen["card"])
        self.assertEqual(seen["lines"], ["Session home " + full, "Session beta " + full])
        self.assertIn("It " + full, result["info"])
        # Hidden, the line comes back when that session stops again. The chip and the tab go on saying it.
        self.assertEqual((result["hidden"], result["next"]), ([1, 2], 2))
        self.assertEqual(result["same"], "1")  # the same words are not drawn, nor read aloud, again
        self.assertEqual((result["again"]["chip"][0], result["again"]["lines"]), ("running", []))
        self.assertNotIn("stopped", json.dumps(result["again"]))
        self.assertLessEqual(self.small(fixture, script)["stopped"]["wide"], 0)

    def test_the_sign_in_reminder_can_be_hidden_until_the_next_end(self):
        fixture = self.board([card("w1", 1, "idle")])
        result = self.probe(fixture, """
const lines = () => byId("sessionLines").textContent, result = { none: lines() };
let signIn = { from: "2027-01-19", until: "2027-01-22" };
window.board.ping = async () => ({ signIn }); checkInstalled(); await wait(50); result.said = lines();
byId("signInHide").click(); result.hidden = lines(); checkInstalled(); await wait(50); result.stays = lines();
signIn = { from: "2027-02-20", until: "2027-02-20" }; checkInstalled(); await wait(50); result.next = lines();
signIn = null; checkInstalled(); await wait(50); result.gone = lines();
finish(result);
""")
        self.assertEqual((result["none"], result["hidden"], result["stays"], result["gone"]), ("", "", "", ""))
        self.assertEqual(result["said"], "Your Claude sign-in ends between 19 January and 22 January. Type /login in a session's terminal before that, or your sessions stop.Hide")
        self.assertTrue(result["next"].startswith("Your Claude sign-in ends on 20 February."))

    # The one choice.

    CHOICE = """
const choice = (root) => { const box = root.querySelector(".waitchoice"); return { words: box.textContent.trim(), picked: [...box.querySelectorAll("input")].map(i => i.checked), types: [...box.querySelectorAll("input")].map(i => i.type).join(), hint: box.nextSibling.textContent, ticks: root.querySelectorAll("input[type=checkbox]").length }; };
"""
    WORDS = "I wait for an answer Just so you know (FYI)"

    def test_send_to_and_the_team_page_have_the_choice(self):
        # Running cards stand above the first, so that its form opens upwards, over its own title and tabs.
        theirs = {"id": "a12", "label": "W12", "title": "Ship it", "state": "running", "updatedAt": LONG_AGO}
        fixture = dict(self.board([card("w1", 1, "idle")] + [card("r" + str(n), n, "running") for n in range(2, 14)]), cards={"alice": [theirs]}, card={"alice/a12": {"card": theirs}})
        script = self.CHOICE + """
const sends = []; window.board.team.send = async (body) => { sends.push(body); return {}; };
byId("head-w1").click(); await wait(50); window.scrollTo(0, document.documentElement.scrollHeight); await wait(50);
byId("actions-w1").click(); button(byId("actionsmenu-w1"), "Send to...").click(); await wait(50);
const form = () => byId("panel-w1"), result = { start: choice(form()) };
// The card's sticky title and tabs lie where the form is, and must not cover it.
const area = form().getBoundingClientRect(), bar = byId("tab-needs-w1").getBoundingClientRect(), y = bar.top + bar.height / 2;
result.over = area.top < y && y < area.bottom && y < innerHeight; result.onTop = form().contains(document.elementFromPoint(area.left + area.width / 2, y));
button(form(), "Alice").click(); type(byId("sendtext-w1"), "Ready?"); render(); button(form(), "Send to Alice").click(); await wait(50); result.waits = byId("movedText").textContent; result.closed = !byId("panel-w1");
byId("actions-w1").click(); button(byId("actionsmenu-w1"), "Send to...").click(); await wait(50);
button(form(), "Everyone").click(); byId("fyi-w1").click(); type(byId("sendtext-w1"), "It is out"); render(); result.fyi = choice(form()); button(form(), "Send to everyone").click(); await wait(50); result.told = byId("movedText").textContent;
showTeamPage(true, "cards"); await wait(100); openTeamCard("alice", "a12"); await wait(100); byId("teamSendAbout").click(); await wait(50);
result.about = choice(byId("teamPanel")); byId("fyi-about:alice:a12").click(); result.aboutHint = choice(byId("teamPanel")).hint; result.wide = document.documentElement.scrollWidth - innerWidth;
type(byId("sendtext-about:alice:a12"), "Nice"); button(byId("teamPanel"), "Send to Alice").click(); await wait(50);
finish(Object.assign(result, { sends: sends.map(({ clientId, ...body }) => body) }));
"""
        result = self.probe(fixture, script)
        self.assertEqual(result["start"], {"words": self.WORDS, "picked": [True, False], "types": "radio,radio", "ticks": 0, "hint": "This card shows whom it waits on, and the answer comes to it. You can go on with it meanwhile."})
        self.assertEqual((result["fyi"]["picked"], result["fyi"]["hint"]), ([False, True], "Nothing waits on your board. An answer still comes to this card."))
        self.assertEqual((result["about"]["words"], result["about"]["picked"]), (self.WORDS, [True, False]))
        self.assertEqual(result["aboutHint"], "Nothing waits on your board. An answer still comes to the team's tab, as a card of its own.")
        self.assertRegex(result["waits"], r"^Sent to Alice at \d\d:\d\d, and you wait for an answer\.$")
        self.assertRegex(result["told"], r"^Sent to everyone at \d\d:\d\d as an FYI: nothing waits\.$")
        self.assertTrue(result["closed"])
        self.assertEqual((result["over"], result["onTop"]), (True, True))
        self.assertEqual(result["sends"], [{"card": "w1", "to": ["alice"], "text": "Ready?", "fyi": False, "track": True, "expects": "answer"},
                                           {"card": "w1", "to": "all", "text": "It is out", "fyi": True, "track": False},
                                           {"about": {"member": "alice", "card": "a12"}, "to": ["alice"], "text": "Nice", "fyi": True, "track": False}])
        self.assertLessEqual(self.small(fixture, script)["wide"], 0)

    def test_a_sessions_draft_presets_the_choice_and_the_person_changes_it(self):
        held = lambda key, **more: item(key, "w1", title="Tell Alice " + key, to="alice", blocks=[{"t": "note", "v": NOTE}], **more)
        drafts = [held("plain"), held("answer", expects="answer", n=2), held("done", expects="done", n=3), held("read", expects="read", n=4), held("fyi", fyi=True, n=5)]
        old = held("old", n=6, status="closed", sent={"at": "2026-12-22T14:42:00Z", "to": "Alice", "by": "board", "noteId": "n9"})
        result = self.probe(self.board([card("w1", 1, "you")], drafts + [old, dict(old, id="told", n=7, sent=dict(old["sent"], waits=False)), dict(old, id="asked", n=8, sent=dict(old["sent"], waits=True))]), self.CHOICE + """
const sends = []; let refuse = true; window.board.team.sendItem = async (body) => { sends.push(body); if (refuse) throw new Error("busy"); return { sent: { at: "2026-12-22T14:42:00Z", to: "Alice", by: body.how, waits: body.waits } }; };
byId("head-w1").click(); await wait(50);
const ask = (key) => byId("src-w1-i" + key), result = { preset: {} };
for (const key of ["plain", "answer", "done", "read", "fyi"]) { const c = choice(ask(key)); result.preset[key] = [c.picked[0], c.hint]; }
byId("fyi-done").click(); type(byId("note-done"), "Only so you know"); render(); result.kept = choice(ask("done")).picked;
byId("noteboard-done").click(); await wait(50); result.refused = [choice(ask("done")).picked, byId("note-done").value];  // the text and the choice stay
refuse = false; byId("noteboard-done").click(); await wait(50); result.said = byId("movedText").textContent;
result.lines = ["old", "told", "asked"].map(key => ask(key).querySelector(".wait").textContent);
finish(Object.assign(result, { sends: sends.map(({ draft, keepOpen, ...body }) => body) }));
""")
        waits = "This card shows whom it waits on, and the answer comes to it. You can go on with it meanwhile."
        self.assertEqual(result["preset"], {"plain": [True, waits], "answer": [True, waits], "done": [True, waits],
                                            "read": [False, "Nothing waits on your board. An answer still comes to this card."], "fyi": [False, "Nothing waits on your board. An answer still comes to this card."]})
        self.assertEqual((result["kept"], result["refused"]), ([False, True], [[False, True], "Only so you know"]))
        self.assertEqual(result["sends"], [{"item": "done", "to": ["alice"], "text": "Only so you know", "how": "board", "waits": False}] * 2)
        self.assertEqual(result["said"], "Sent to Alice at 14:42 as an FYI: nothing waits.")
        self.assertEqual(result["lines"], ["Sent to Alice at 14:42.", "Sent to Alice at 14:42 as an FYI: nothing waits.", "Sent to Alice at 14:42, and you wait for an answer."])

    def test_a_form_open_since_before_the_update_keeps_its_text_its_choice_and_its_press(self):
        """What the 0.44.0 page kept in the window before the reload: the two boxes in place of the choice, and for one note a
        press whose answer was lost."""
        said = json.dumps({"to": ["alice"], "text": "Ready?", "fyi": False, "track": True}, separators=(",", ":"))
        notes = {"w1": {"to": ["alice"], "text": "Ready?", "fyi": False, "track": True, "sentAs": said, "pressId": "0123456789abcdef01234567"},
                 "w2": {"to": "all", "text": "It is out", "fyi": True, "track": False}, "w3": {"to": ["cara"], "text": "No card", "fyi": False, "track": False}}
        kept = {"typed": {"ask": {"reply": "", "choice": "", "files": [], "note": "My own words"}}, "notes": notes, "editing": []}
        fixture = self.board([card("w1", 1, "you"), card("w2", 2, "idle"), card("w3", 3, "idle")], [item("ask", "w1", to="alice", blocks=[{"t": "note", "v": NOTE}])])
        result = self.probe(fixture, self.CHOICE + """
sessionStorage.setItem("board-drafts", JSON.stringify(""" + json.dumps(kept) + """)); readDrafts(); render();
const sends = []; window.board.team.send = async (body) => { sends.push(body); return { again: body.card === "w1" }; }; window.board.team.sendItem = record("sendItem", {});
const result = {};
for (const id of ["w1", "w2", "w3"]) { expanded[id] = true; openPanel(state.streams.find(s => s.id === id), "send"); await wait(50); result[id] = [byId("sendtext-" + id).value, choice(byId("panel-" + id)).picked[0]]; button(byId("panel-" + id), { w1: "Send to Alice", w2: "Send to everyone", w3: "Send to Cara" }[id]).click(); await wait(50); if (id === "w1") result.again = byId("movedText").textContent; }
result.note = byId("note-ask").value;
// And over a reload of the new page: the choice stays with the text.
type(byId("note-ask"), "Changed"); byId("fyi-ask").click(); openPanel(state.streams[1], "send"); await wait(20); type(byId("sendtext-w2"), "Begun"); byId("fyi-w2").click(); keepDrafts();
for (const key of Object.keys(drafts)) delete drafts[key]; for (const key of Object.keys(sendingTo)) delete sendingTo[key];
readDrafts(); render(); result.reload = [drafts.ask.note, drafts.ask.waits, sendingTo.w2.text, sendingTo.w2.waits];
finish(Object.assign(result, { sends }));
""")
        self.assertEqual([result[key] for key in ("w1", "w2", "w3")], [["Ready?", True], ["It is out", False], ["No card", True]])
        self.assertEqual(result["sends"][0]["clientId"], "0123456789abcdef01234567")  # the same press, so it cannot go out twice
        self.assertEqual(result["again"], "This had gone out already, so it was not sent again.")
        self.assertEqual([(body["fyi"], body["track"]) for body in result["sends"]], [(False, True), (True, False), (False, True)])
        self.assertEqual(result["note"], "My own words")
        self.assertEqual(result["reload"], ["Changed", False, "Begun", False])

    def test_one_press_sends_once_however_often_the_button_is_hit(self):
        """The board's own event draws the card again before the answer of the write is here: on 12-23 the Send button came back
        with the text still in the box, and a second hit 0.26 s later made a second note."""
        ask = item("q", "w1", kind="question", title="Which?", options=["Red", "Blue"])
        act = item("a", "w2", title="Do it", n=1)
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "paused": False}
        fixture = self.board([card("w1", 1, "you"), card("w2", 2, "you"), card("w3", 3, "parked", repeat=repeat, waitingOn="the next run", due="2099-01-01T09:00:00Z", atDue="check")], [ask, act])
        result = self.probe(fixture, """
const writes = []; let answers = [];
const slow = (what) => new Promise((done, no) => { writes.push(what); answers.push([done, no]); });
state.db = { collection: (name) => ({ add: (data, press) => slow([name, data.text || data.reply || data.title, press]) }), batch: (all) => all.some(w => w.press) ? Promise.all(all.map(w => slow([w.doc_id ? w.collection + "/" + w.doc_id : w.collection, w.data.text || w.data.reply || w.data.choice || w.data.title, w.press]))).then(done => ({ results: done })) : slow(["batch", all.length]),
  doc: (path) => ({ get: async () => ({ exists: true, data: () => ({ lastNo: 9 }), version: 1 }), update: (data) => slow([path, data.choice || data.reply]), acquire: async () => ({ acquired: true }), set: (data) => slow([path, "set"]) }) };
const answer = async (value) => { const now = answers; answers = []; for (const [done] of now) done(value || { id: "x" }); await wait(20); };
const lose = async () => { const now = answers; answers = []; for (const [, no] of now) no(new TypeError("no answer")); await wait(20); };
const taken = () => writes.splice(0), enter = (box) => key(box, "Enter");
for (const id of ["w1", "w2", "w3"]) expanded[id] = true; render();
let ran = 0; for (let n = 0; n < 3; n++) sendOnce("k", async () => { ran++; await wait(10); }); await wait(40);
const result = { ran }, send = (id) => button(byId("notebar-" + id).querySelector(".noterow"), "Send to Claude");

// The note: a click, the event's drawing, a click and Enter.
type(byId("ask-w1"), "Stop the run"); send("w1").click(); render(); result.off = [send("w1").disabled, byId("ask-w1").value];
send("w1").click(); enter(byId("ask-w1")); await wait(20); await answer(); await answer(); result.note = taken(); result.empty = [byId("ask-w1").value, send("w1").disabled];
// The same words again on purpose are another note.
type(byId("ask-w1"), "Stop the run"); send("w1").click(); await wait(20); await answer(); await answer(); result.second = taken();
// A lost answer: the text stays, and the same press goes again under the same id. The board has it already and says so.
type(byId("ask-w1"), "Once more"); send("w1").click(); await wait(20); await lose(); result.lost = [byId("ask-w1").value, send("w1").disabled];
send("w1").click(); await wait(20); await answer({ id: "x", again: true }); await answer(); result.retry = taken(); result.said = byId("movedText").textContent;
// What was typed while a note went out stays.
const files = (name) => ({ id: name, name, type: "text/plain", size: 1 }), lines = []; const plain = talkLine; talkLine = (...all) => { lines.push(all[4]); return plain(...all); };
type(byId("ask-w1"), "First"); drafts["ask:w1"].files = [files("a.txt")]; send("w1").click(); type(byId("ask-w1"), "And more"); drafts["ask:w1"].files.push(files("b.txt")); await answer(); await answer();
result.typed = [byId("ask-w1").value, drafts["ask:w1"].files.map(f => f.id), lines.map(all => all.map(f => f.id))]; taken();

// An answer, Mark done, a schedule's button and a new card.
const q = () => byId("src-w1-iq"); type(byId("reply-q"), "Red it is"); button(q(), "Send to Claude").click(); render(); result.answerOff = button(q(), "Send to Claude").disabled; button(q(), "Send to Claude").click(); enter(byId("reply-q")); await answer(); result.answer = taken(); await answer();
const a = () => byId("src-w2-ia"); button(a(), "Mark done").click(); render(); result.doneOff = [button(a(), "Mark done").disabled, button(a(), "Send to Claude").disabled]; button(a(), "Mark done").click(); await answer(); result.done = taken(); await answer();
const pause = () => [...byId("notebar-w3").querySelectorAll("button")].find(b => b.textContent === "Pause"); pause().click(); render(); result.pauseOff = pause().disabled; pause().click(); await answer(); result.pause = taken();
byId("newStream").click(); byId("addCard").click(); byId("nsTitle").value = "New one"; type(byId("nsText"), "Do this"); byId("nsSend").click(); await wait(20); drawNewStreamFiles(); result.newOff = byId("nsSend").disabled; byId("nsSend").click(); enter(byId("nsText"));
for (let n = 0; n < 5; n++) await answer(); result.card = taken().filter(w => ["streams", "items", "talk"].includes(w[0])); result.closed = [byId("newForm").hidden, byId("nsSend").disabled];
finish(result);
""")
        def ids(writes):
            return {write[2] for write in writes}
        self.assertEqual(result["ran"], 1)
        self.assertEqual((result["off"], result["empty"]), ([False, ""], ["", False]))  # nothing is left in it to send again
        self.assertEqual([write[:2] for write in result["note"]], [["items", "Stop the run"], ["talk", "Stop the run"]])
        self.assertEqual((len(ids(result["note"])), len(ids(result["second"]))), (1, 1))
        self.assertRegex(next(iter(ids(result["note"]))), r"^[0-9a-f]{24}$")
        self.assertNotEqual(ids(result["note"]), ids(result["second"]))
        self.assertEqual(result["lost"], ["Once more", False])
        self.assertEqual(([write[0] for write in result["retry"]], len(ids(result["retry"]))), (["items", "talk"] * 2, 1))
        self.assertEqual((result["said"], result["typed"]), ("This had gone out already, so it was not sent again.", ["And more", ["b.txt"], [["a.txt"]]]))
        self.assertEqual((result["answerOff"], [write[:2] for write in result["answer"]]), (True, [["items/q", "Red it is"], ["talk", "Red it is"]]))
        self.assertEqual((result["doneOff"], [write[:2] for write in result["done"]]), ([True, True], [["items/a", "done"], ["talk", "done"]]))
        self.assertEqual((result["pauseOff"], result["pause"]), (True, [["batch", 2]]))
        self.assertEqual((result["newOff"], [write[0] for write in result["card"]], len(ids(result["card"]))), (True, ["streams", "items", "talk"], 1))
        self.assertEqual(result["closed"], [True, False])

    SLOW = """
const writes = []; let answers = [], there = {};
const slow = (what) => new Promise((done, no) => { writes.push(what); answers.push([done, no]); });
state.db = { collection: (name) => ({ add: (data, press) => slow([name, data, press]) }), batch: (all) => slow(["batch", all]),
  doc: (path) => ({ get: async () => ({ exists: path === "meta/board" || !!there[path], data: () => ({ lastNo: 9 }), version: 1 }), update: async (data) => path.startsWith("meta") ? {} : slow([path, data]), acquire: async () => ({ acquired: true }), set: async () => ({}) }) };
const answer = async (value) => { const now = answers; answers = []; for (const [done] of now) done(value || { id: "x", results: [{}] }); await wait(20); };
const lose = async () => { const now = answers; answers = []; for (const [, no] of now) no(Object.assign(new Error("no answer"), { noAnswer: true })); await wait(20); };
const taken = () => writes.splice(0);
"""

    def test_a_new_card_changed_after_a_press_without_an_answer(self):
        fixture = self.board([card("w1", 1, "idle"), card("w2", 2, "idle", owner="beta")], meta=[{"id": "areas", "areas": [{"id": "lab", "name": "Lab", "session": "beta"}]}])
        result = self.probe(fixture, self.SLOW + """
const form = () => { byId("newStream").click(); byId("addCard").click(); byId("nsTitle").value = "New one"; type(byId("nsText"), "Do this"); }, press = async () => { byId("nsSend").click(); await wait(50); };
const card = () => { const all = taken().find(w => w[0] === "batch")[1]; return { press: [...new Set(all.map(w => w.press))], parts: all.map(w => w.collection), area: all[0].data.area || "", private: all[0].data.private, repeat: !!all[0].data.repeat, stream: all[1].data.stream }; };
const change = () => { byId("nsPrivateRow").hidden = false; byId("nsPrivate").checked = !byId("nsPrivate").checked; byId("nsArea").value = [...byId("nsArea").options].find(o => o.textContent.includes("Lab")).value; };
const result = {};
form(); await press(); result.first = card(); await lose(); result.line = [state.error, byId("nsSend").disabled, byId("nsText").value];
// The same form again is the same press.
await press(); result.same = card(); await lose();
// Changed, and the first one is there: it is shown, nothing is written, and the form stays.
there["streams/" + result.first.press[0]] = true; change(); await press();
result.found = [taken().length, byId("movedText").textContent, byId("newForm").hidden, byId("nsText").value, expanded[result.first.press[0]] === true];
await press(); result.second = card(); await answer(); result.cleared = [byId("newForm").hidden, byId("nsText").value];
// Changed, and the first one never came: the changed form is the card.
form(); await press(); const lost = card(); await lose(); change(); await press(); const now = card(); result.fresh = [now.press[0] !== lost.press[0], now.area]; await answer();
// The same press, and its card is there already: said, not made again.
form(); await press(); taken(); await lose(); await press(); taken(); await answer({ results: [{ again: true }] }); result.again = byId("movedText").textContent;
// Typed on while the card was made: the form keeps it.
form(); await press(); type(byId("nsText"), "Do this, and that"); await answer(); result.typed = [byId("newForm").hidden, byId("nsText").value];
finish(result);
""")
        first = result["first"]
        self.assertEqual((first["parts"], len(first["press"]), first["stream"], first["area"]), (["streams", "items", "talk"], 1, first["press"][0], ""))
        self.assertEqual(result["line"], ["The board has not answered yet. Your text is kept: press again, it goes out once.", False, "Do this"])
        self.assertEqual(result["same"]["press"], first["press"])
        self.assertEqual(result["found"], [0, "The card was made at your first press, as the form was then. What you changed is still in the form: change the card, or press again for a second one.", False, "Do this", True])
        self.assertNotEqual(result["second"]["press"], first["press"])
        self.assertEqual((result["second"]["area"], isinstance(result["second"]["private"], bool)), ("Lab", True))
        self.assertEqual((result["cleared"], result["fresh"]), ([True, ""], [True, "Lab"]))
        self.assertEqual(result["again"], "The card was made already at your first press.")
        self.assertEqual(result["typed"], [False, "Do this, and that"])

    def test_words_typed_while_an_answer_is_on_the_way_are_kept(self):
        ask = lambda key, **more: item(key, "w1", kind="question", title="Which " + key, **more)
        result = self.probe(self.board([card("w1", 1, "you")], [ask("q"), ask("r", n=2), ask("s", n=3), ask("bob", n=4, drive={"session": "home"})]), self.SLOW + """
window.board.answer = (body) => slow(["answer", body]); byId("head-w1").click(); await wait(50);
const box = (id) => byId("reply-" + id), send = (id) => button(byId("src-w1-i" + id), "Send to Claude"), arrives = (id) => { Object.assign(state.items.find(i => i.id === id), { status: "answered", repliedAt: "2026-12-23T10:00:00Z", reply: "Red" }); render(); };
const result = {};
// The board's event comes first: the box stays, with its button off.
type(box("q"), "Red"); send("q").click(); arrives("q"); result.box = [!!box("q"), send("q").disabled];
type(box("q"), "But not on Friday"); await answer(); result.kept = [(box("q") || {}).value, send("q").disabled]; await answer();
send("q").click(); await wait(20); result.change = taken().map(([, all]) => all[0].data.reply); await answer(); await answer(); result.sent = !box("q");
// Nothing typed: the answer shows as sent.
type(box("r"), "Red"); send("r").click(); arrives("r"); await answer(); await answer(); result.plain = !box("r"); taken();
// No answer in time, though it had arrived: text and button are back, and the same press goes again.
type(box("s"), "Red"); send("s").click(); arrives("s"); await lose(); result.lost = [box("s").value, send("s").disabled, state.error]; send("s").click(); await wait(20); await answer(); await answer(); result.done = [!box("s"), state.error];
// Its session closes an ask while the person still has it open to change: it is no open ask any more.
editing.add("s"); state.items.find(i => i.id === "s").status = "answered"; const before = facts(state.streams[0]).open.length; state.items.find(i => i.id === "s").status = "closed"; result.closed = before - facts(state.streams[0]).open.length; editing.delete("s");
const talks = taken().map(([, all]) => all[1].press); result.lines = new Set(talks).size;
// An ask of an agent the board runs is settled by its answer: the words go to the card's own box.
type(box("bob"), "Red"); send("bob").click(); type(box("bob"), "And the door?"); await answer(); result.own = byId("ask-w1").value;
finish(result);
""")
        self.assertEqual((result["box"], result["kept"]), ([True, True], ["But not on Friday", False]))
        self.assertEqual((result["change"], result["sent"], result["plain"]), (["Red", "Red\nBut not on Friday"], True, True))
        self.assertEqual(result["lost"], ["Red", False, "The board has not answered yet. Your text is kept: press again, it goes out once."])
        self.assertEqual(result["closed"], 1)
        self.assertEqual((result["done"], result["lines"], result["own"]), ([True, ""], 1, "And the door?"))

    def test_a_tracking_card_does_not_make_its_session_not_listening(self):
        track = card("track-n1", 1, "blocked", sub=1, parent="w1", owner="beta", blocked="Sent, not opened yet", team={"role": "sender", "to": []})
        result = self.probe(self.board([card("w1", 1, "idle"), track, card("w2", 2, "idle", owner="gamma")]), """
leftAt.beta = leftAt.gamma = 0; render(); finish({ beta: notListening("beta"), gamma: notListening("gamma") });
""")
        self.assertEqual((result["beta"], result["gamma"]), (False, True))

    # Replies.

    def test_unread_replies_and_an_answer_to_an_fyi_on_its_card(self):
        by = lambda name: {"id": name.lower(), "name": name}
        reply = lambda name, at, text: {"id": "hub-" + name, "by": by(name), "at": at, "text": text}
        blocks = [{"t": "h", "v": "Alice, 12-23 09:10 UTC"}, {"t": "p", "v": "test"}, {"t": "h", "v": "Cara, 12-23 09:12 UTC"}, {"t": "p", "v": "dfdffd"}]
        two = {"id": "track-n1", "stream": "track-n1", "kind": "team", "askedBy": "team", "by": by("Cara"), "title": "2 replies from Alice and Cara", "status": "open", "order": 1, "n": 1, "at": "2026-12-23T09:12:00Z",
               "blocks": blocks, "replies": [reply("Alice", "2026-12-23T09:10:00Z", "test"), reply("Cara", "2026-12-23T09:12:00Z", "dfdffd")]}
        answer = {"id": "reply-n2", "stream": "note-n5", "kind": "team", "askedBy": "team", "by": by("Cara"), "title": "Cara replied", "status": "open", "order": 1, "fyi": True, "n": 2, "at": "2026-12-23T09:12:00Z", "blocks": [{"t": "p", "v": "Thanks"}]}
        # The card the FYI went out from is itself a note the person took, with a reply begun in its box.
        taken, first = test_page_0430.team_note("note-n5", "you")
        fixture = self.board([card("track-n1", 9, "you", team={"role": "sender", "to": [by("Alice"), by("Cara")]}), taken], [answer, two, first])
        result = self.probe(fixture, """
byId("head-track-n1").click(); await wait(50);
const text = (id) => byId(id).textContent, result = { two: text("src-track-n1-itrack-n1"), buttons: buttons(byId("src-track-n1-itrack-n1")).slice(1) };
window.board.team.passOn = record("passOn", {}); window.board.team.done = async (body) => { calls.push(["done", body]); result.seen = result.seen || body.seen; return { left: 1 }; };
button(byId("src-track-n1-itrack-n1"), "Got it").click(); await wait(50); result.said = byId("movedText").textContent; calls.pop();
byId("head-note-n5").click(); await wait(50); type(byId("ask-note-n5"), "Begun to Alice"); byId("to-note-n5").value = "sender"; byId("to-note-n5").dispatchEvent(new Event("change"));
const answer = byId("src-note-n5-ireply-n2"); result.answer = [text("src-note-n5-ireply-n2"), buttons(answer).slice(1)];
button(answer, "That is all").click(); await wait(50); result.box = [byId("ask-note-n5").value, byId("to-note-n5").value];
finish(result);
""")
        for words in ("From Alice, Cara, on your note.", "Alice, 12-23 09:10 UTC", "test", "dfdffd"):
            self.assertIn(words, result["two"])
        self.assertLess(result["two"].index("test"), result["two"].index("dfdffd"))
        self.assertIn("From Cara, on your note.", result["answer"][0])
        self.assertEqual(result["answer"][1][-3:], ["That is all", "Write back", "Send to Claude"])
        self.assertEqual(result["said"], "One more reply came meanwhile. It is still here.")
        self.assertEqual([body for name, body in result["calls"] if name == "done"], [{"card": "note-n5", "seen": ["2026-12-23T09:12:00Z cara"], "item": "reply-n2"}])
        self.assertEqual(result["seen"], ["hub-Alice", "hub-Cara"])
        self.assertEqual(result["box"], ["Begun to Alice", "sender"])  # the reply to the note's sender is still there

    def test_a_card_being_renamed_keeps_its_date_inside(self):
        fixture = self.board([card("w1", 1, "you", title="A title that is long enough to fill the row of a card"), card("w2", 2, "idle")], [item("q", "w1")])
        fixture["docs"]["streams"][0]["updatedAt"] = "2026-12-23T10:00:00Z"
        script = """
const over = (id) => { const edge = document.querySelector('.stream[data-stream="' + id + '"]').getBoundingClientRect().right; return [...byId("head-" + id).querySelectorAll("*")].filter(e => e.getBoundingClientRect().right > edge).length; };
renaming.w1 = state.streams[0].title; renaming.w2 = "Short"; render();
finish({ boxes: document.querySelectorAll(".titlebox").length, over: [over("w1"), over("w2")], wide: document.documentElement.scrollWidth - innerWidth });
"""
        for width in (1280, 760, 390):
            result = probe_in_frame(self, width, fixture, script, ["--virtual-time-budget=20000"])
            self.assertEqual((result["boxes"], result["over"], result["wide"]), (2, [0, 0], 0), width)

    # States and the phone's tick.

    def test_a_state_the_board_does_not_know(self):
        result = self.probe(self.board([card("w1", 1, "claude"), card("w2", 2, "idle")]), """
finish({ pill: byId("head-w1").querySelector(".pill").textContent, look: byId("head-w1").querySelector(".pill").className, band: byId("band-idle").getAttribute("aria-label"), other: byId("head-w2").querySelector(".pill").textContent });
""")
        self.assertEqual((result["pill"], result["look"], result["band"], result["other"]), ("unknown state claude", "pill idle", "Idle, 2 cards", "idle"))

    def test_the_tick_for_a_runs_result(self):
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "hours": None, "day": None, "paused": False}
        cards = [card("w1", 1, "parked", repeat=repeat, waitingOn="the next run", due="2099-01-01T09:00:00Z", atDue="check")]
        script = """
const open = async () => { button(byId("notebar-w1") || document, "Edit schedule").click(); await wait(50); };
byId("head-w1").click(); await wait(50); await open();
const tick = () => byId("sched-push-w1"), result = { offered: !!tick() };
if (tick()) {
  result.text = [tick().checked, tick().parentElement.textContent.trim(), tick().parentElement.nextSibling.textContent];
  tick().click(); button(document, "Save schedule").click(); await wait(50);
  Object.assign(state.streams[0].repeat, { push: true }); render(); await open(); result.on = tick().checked;
  type(byId("sched-at-w1"), "10:00"); button(document, "Save schedule").click(); await wait(50);
  byId("newStream").click(); byId("addCard").click(); await wait(20); byId("nsRepeat").click(); await wait(20); result.fresh = byId("sched-push-new").checked;
  byId("sched-push-new").click(); byId("nsAttention").value = "x"; byId("nsAttention").dispatchEvent(new Event("input", { bubbles: true })); result.made = newRecurringCard("T", "Do it").card.repeat.push;
}
finish(result);
"""
        result = self.probe(self.board(cards), script)
        self.assertEqual(result["text"], [False, "Tell my phone when a run has something for me", "The home session sends it, so a Claude session has to listen: the board itself cannot push. Without one it waits, up to 12 hours."])
        batches = [body for name, body in result["calls"] if name == "batch"]
        # The tick alone is no new schedule: no note, so no session wakes.
        self.assertEqual([write["data"].get("repeat") for write in batches[0] if write["collection"] == "streams"], [{"push": True}])
        self.assertEqual([write["collection"] for write in batches[0]], ["streams", "talk"])
        self.assertEqual([write["data"]["repeat"] for write in batches[1] if write["collection"] == "streams"], [{"every": "daily", "hours": None, "at": "10:00", "day": None, "tz": "UTC"}])
        self.assertIn("items", [write["collection"] for write in batches[1]])
        self.assertEqual((result["on"], result["fresh"], result["made"]), (True, False, True))
        without = self.board(cards)
        without["listening"] = {"sessions": [], "home": "bob", "agent": {"name": "Bob", "repliesThroughHooks": True}}
        self.assertFalse(self.probe(without, script)["offered"])


if __name__ == "__main__":
    unittest.main()
