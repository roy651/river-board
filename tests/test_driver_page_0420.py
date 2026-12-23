"""Tests of what the page shows of an agent whose turns the board runs (0.42.0): the switch in the settings menu, the
session chip, a reply's status with its button, the busy and sign-in lines, and a turn's cost. The whole page in headless
Chrome, at 1280 and 390 px.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_driver_page_0420.py
"""

import unittest

from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

BOB = {"setting": "runBob", "name": "Bob"}
RECORDS = {"b0b0b0b0-1": {"agent": "bob", "agentName": "IBM Bob", "folder": "/work/app", "folderSession": "bob", "prompt": "2026-12-01T09:00:00Z", "names": {},
                          "repliesThroughHooks": True, "resume": "", "shortName": "Bob", "drive": BOB}}
NOTE = {"id": "n1", "stream": "w1", "kind": "question", "askedBy": "you", "title": "Look at it", "reply": "Look at it", "status": "answered", "order": 1, "repliedAt": "2026-12-01T10:00:00Z", "n": 1}
LINE = {"id": "t1", "stream": "w1", "item": "", "who": "you", "kind": "note", "text": "Look at it", "at": "2026-12-01T10:00:00Z"}

SEE = """
const chat = async () => { expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); return byId("talk-w1"); };
const see = () => ({
  chip: byId("listening").textContent, tabs: [...document.querySelectorAll("#boardTabs .tab")].map(t => t.textContent),
  owner: [...document.querySelectorAll("#streams .chip.owner")].map(c => c.textContent), deaf: document.querySelectorAll(".deafmark, .notlistening").length,
  head: headLines("w1"),
});
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class DriverPageTest(unittest.TestCase):
    def fixture(self, on, note=NOTE, items=(), talk=(LINE,), drive=None, records=RECORDS, home="home", streams=None):
        """A board with W1 of session bob and W2 of the home session, both without a waiter."""
        return {"docs": {"streams": streams or [card("w1", 1, "idle", owner="bob"), card("w2", 2, "idle")], "items": [note, *items], "talk": list(talk),
                         "meta": [{"id": "settings", "runBob": on}]},
                "listening": {"sessions": [], "home": home, "records": records, "drive": drive or {}, "drivable": {"bob": BOB}}}

    def probe(self, fixture, script, width=1280):
        return probe_in_frame(self, width, fixture, SEE + script, ["--virtual-time-budget=90000"])

    def test_switched_off_a_reply_says_when_bob_reads_it_and_offers_the_switch(self):
        result = self.probe(self.fixture(False), """
const talk = await chat(), row = talk.querySelector(".row");
await wait(61000); render();
const late = see();
byId("cog").click();
const box = byId("runBob"), menu = { shown: !byId("runBobRow").hidden, checked: box.checked };
button(byId("talk-w1"), "Let the board run Bob").click(); await wait(30);
box.click(); await wait(30);
finish({ row: row.textContent, late, menu });
""")
        self.assertEqual(result["row"], "Bob reads this at its next prompt.Let the board run Bob")
        self.assertEqual((result["late"]["chip"], result["late"]["owner"]), ("not listening", ["bob", "home"]))
        self.assertEqual(result["menu"], {"shown": True, "checked": False})
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "set meta/settings"], [{"runBob": True}] * 2)

    def test_switched_on_the_board_runs_it_in_place_of_not_listening(self):
        result = self.probe(self.fixture(True), """
window.board.answer = record("answer", { passedOn: true });
const talk = await chat(), row = talk.querySelector(".row").textContent;
state.items = [];  // a session with a reply not closed gets ten minutes before the mark
await wait(61000); render();
const late = see();
tabs.w1 = "updates"; render();
finish({ row, late, updates: byId("streams").querySelector(".face").textContent, checked: byId("runBob").checked });
""")
        self.assertEqual(result["row"], "The board starts Bob.")
        self.assertEqual(result["late"]["owner"], ["bobthe board runs it", "home"])
        self.assertEqual((result["late"]["tabs"], result["late"]["deaf"]), (["All", "homenot listening", "bobthe board runs it"], 3))  # home's tab, chip and the header's
        self.assertIn("Session bob: the board runs it.", result["updates"])
        self.assertTrue(result["checked"])

    def test_a_home_session_the_board_runs_and_a_bob_no_conversation_is_known_of(self):
        result = self.probe(self.fixture(True, records={}, home="bob"), "await wait(61000); render(); finish(see());")
        self.assertEqual((result["chip"], result["deaf"]), ("the board runs it", 0))

    def test_an_old_waiter_under_the_name_does_not_hide_bob(self):
        old = {"01d0-1": {"agent": "claude", "agentName": "Claude Code", "shortName": "Claude", "drive": None, "repliesThroughHooks": False,
                          "names": {"bob": {"since": "2026-11-30T08:00:00Z", "heard": "2026-11-30T09:00:00Z", "listening": False},
                                    "home": {"since": "2026-11-30T08:00:00Z", "heard": "2026-11-30T09:01:00Z", "listening": False}}}}  # which alone would mark it "two names"
        look = """state.items = []; await wait(601000); render(); const out = see(); out.marks = document.querySelectorAll('#tab-s\\\\:bob .deafmark, [id="tab-s:bob"] .deafmark').length; out.name = agentName("bob"); finish(out);"""
        result = probe_in_frame(self, 1280, self.fixture(True, records=dict(RECORDS, **old)), SEE + look, ["--virtual-time-budget=700000"])
        self.assertEqual((result["tabs"][-1], result["owner"][0], result["marks"], result["name"]), ("bobthe board runs it", "bobthe board runs it", 0, "Bob"))

    def test_a_board_without_such_a_session_shows_none_of_it(self):
        fixture = self.fixture(False, streams=[card("w1", 1, "idle"), card("w2", 2, "idle")], records={})
        result = self.probe(fixture, 'const talk = await chat(); byId("cog").click(); finish({ hidden: byId("runBobRow").hidden, status: talk.querySelector(".wait").textContent });')
        self.assertEqual((result["hidden"], result["status"]), (True, "Waiting for Claude's next turn"))

    def test_busy_signed_out_working_and_a_turns_cost(self):
        rows = {}
        hold = {"id": "h", "stream": "w1", "kind": "action", "askedBy": "claude", "title": "Sign in to Bob", "status": "open", "order": 2, "n": 2,
                "blocks": [{"t": "p", "v": "Bob is signed out."}, {"t": "code", "v": "bob"}], "drive": {"session": "bob", "hold": "signin"}}
        seen = dict(NOTE, seenAt="2026-12-01T10:01:00Z")
        view = lambda state, line="": {"bob": {"state": state, "line": line, "cards": ["w1"]}}
        for name, fixture in {"busy": self.fixture(True, drive=view("busy", "Bob is busy in another window")), "held": self.fixture(True, items=[hold], drive=view("held")),
                              "working": self.fixture(True, note=seen, drive=view("running")), "read": self.fixture(True, note=seen, drive=view("waiting"))}.items():
            rows[name] = self.probe(fixture, 'const talk = await chat(); finish({ row: talk.querySelector(".row").textContent, head: headLines("w1") });')
        self.assertEqual((rows["busy"]["row"], rows["busy"]["head"]), ("Bob is busy in another window. The board tries again.", ["Bob is busy in another window"]))
        self.assertEqual((rows["held"]["row"], rows["held"]["head"]), ("Waits for your answer: W1-A2 Sign in to Bob.", []))
        self.assertEqual((rows["working"]["row"], rows["read"]["row"]), ("Bob is working on this.", "Bob has read this."))
        answers = [dict(LINE, id="t" + str(n), who="claude", kind="answer", text="An answer", at="2026-12-01T10:0" + str(n) + ":00Z", **more) for n, more in ((2, {"cost": 0.136}), (3, {"cost": 0.004}), (4, {}))]
        result = self.probe(self.fixture(True, note=dict(NOTE, status="closed"), talk=[LINE, *answers]), 'const talk = await chat(); finish({ who: [...talk.querySelectorAll(".claude .who")].map(w => w.textContent) });')
        self.assertEqual([who.split("answered")[1] for who in result["who"]], ["", " · cost under 0.01", " · cost 0.14"])

    def test_an_ask_of_bobs_is_answered_on_a_narrow_page(self):
        ask = {"id": "a", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Bob asks: date -u", "status": "open", "order": 2, "n": 2, "drive": {"session": "bob", "state": "running"},
               "blocks": [{"t": "code", "v": "date -u"}], "options": ["Allow once", "Always allow", "Reject"]}
        sent = dict(ask, id="b", n=3, status="answered", choice="Reject", repliedAt="2026-12-01T10:02:00Z")
        result = self.probe(self.fixture(True, items=[ask, sent]), """
window.board.answer = record("answer", { passedOn: true });
expanded.w1 = true; tabs.w1 = "needs"; render(); await wait(50);
const item = byId("src-w1-ia"), look = see();
button(item, "Allow once").click(); await wait(30);
button(byId("src-w1-ia"), "Send").click(); await wait(30);
finish({ text: item.textContent, sent: byId("src-w1-ib").querySelector(".row").textContent, wide: document.documentElement.scrollWidth, look, box: !!byId("reply-a") });
""", 390)
        self.assertIn("W1-D2Bob asks: date -u", result["text"])
        self.assertEqual((result["sent"], result["look"]["owner"][0]), ("Sent to Bob.Change", "bobthe board runs it"))
        self.assertLessEqual(result["wide"], 390)
        self.assertFalse(result["box"])  # Bob takes a button and no words
        # The answer goes to the board's server, which writes the item and the chat line: no write of the page's own.
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "answer"], [{"item": "a", "choice": "Allow once", "reply": ""}])
        self.assertEqual([c[0] for c in result["calls"] if c[0].startswith(("update items", "add"))], [])

    def test_a_question_of_bobs_takes_words_and_no_files(self):
        ask = {"id": "a", "stream": "w1", "kind": "question", "askedBy": "claude", "title": "Bob asks: Which?", "status": "open", "order": 2, "drive": {"session": "bob"}, "options": ["red"]}
        plain = dict(ask, id="p", drive=None, order=3)
        result = self.probe(self.fixture(True, items=[ask, plain]), """
window.board.attach = record("attach", { id: "x.png", name: "x.png" });
expanded.w1 = true; tabs.w1 = "needs"; render(); await wait(50);
const drop = async (id) => { const data = new DataTransfer(); data.items.add(new File(["x"], "x.png", { type: "image/png" }));
  byId("reply-" + id).dispatchEvent(new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true })); await wait(30); return calls.filter(c => c[0] === "attach").length; };
finish({ onBobs: await drop("a"), onPlain: await drop("p") });
""")
        self.assertEqual((result["onBobs"], result["onPlain"]), (0, 1))

    def test_a_card_names_its_own_agent(self):
        """Bob on a Bob card, Codex on a Codex card, and on each the agent of the conversation that wrote the line."""
        codex = {"c0de-1": {"agent": "codex", "agentName": "Codex", "shortName": "Codex", "folderSession": "cx", "prompt": "2026-12-01T09:00:00Z", "names": {}, "repliesThroughHooks": True, "drive": None},
                 "c1a0de-1": {"agent": "claude", "agentName": "Claude Code", "shortName": "Claude", "names": {}, "folderSession": "home"}}
        ask = {"stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Which?", "blocks": [{"t": "p", "v": "Two ways."}], "n": 2, "order": 2}
        items = [dict(ask, id="open", status="open", recommend="A", answer="As said."), dict(ask, id="shut", n=3, status="closed", choice="A", answer="Done so.")]
        lines = [LINE, dict(LINE, id="t2", who="claude", kind="answer", text="Mine", at="2026-12-01T10:02:00Z"),
                 dict(LINE, id="t3", who="claude", kind="answer", text="Before the move", at="2026-12-01T10:03:00Z", sid="c1a0de-1"), dict(LINE, id="t4", item="shut", kind="reply", text="A", at="2026-12-01T10:04:00Z")]
        for owner, name in (("bob", "Bob"), ("cx", "Codex"), (None, "Claude")):
            streams = [card("w1", 1, "idle", owner=owner), card("w2", 2, "idle")]
            result = self.probe(self.fixture(False, items=items, talk=lines, records=dict(RECORDS, **codex), streams=streams), """
const talk = await chat(), out = { box: byId("ask-w1").placeholder, who: [...talk.querySelectorAll(".claude .who b")].map(b => b.textContent), pill: document.querySelector('[data-stream="w1"] .pill.doing').textContent };
talk.querySelectorAll("details").forEach(d => { d.open = true; }); out.fold = talk.querySelector("details summary").textContent;
tabs.w1 = "needs"; render(); await wait(30); out.needs = byId("src-w1-iopen").textContent;
out.claude = document.querySelector("#streams .stream").textContent.includes("Claude");
finish(out);
""")
            self.assertEqual((result["box"].split(" about")[0], result["who"], result["pill"], result["fold"]), ("Write to " + name, ["Claude", name], "sent to " + name, "What " + name + " wrote"))
            self.assertIn(name + " recommends: A", result["needs"])
            self.assertEqual(result["claude"], name == "Claude", name)

    def test_a_card_whose_agent_waits_for_an_answer_says_your_move(self):
        ask = {"id": "a", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Bob asks: ls", "status": "open", "order": 2, "drive": {"session": "bob"}, "options": ["Allow once"]}
        for note in (dict(NOTE, seenAt="2026-12-01T10:01:00Z"), NOTE):
            pills = {}
            for state, items in (("you", [ask]), ("running", [])):
                streams = [card("w1", 1, state, owner="bob"), card("w2", 2, "idle")]
                result = self.probe(self.fixture(True, note=note, items=items, streams=streams), """finish({ pill: document.querySelector('[data-stream="w1"] .pill').textContent, group: document.querySelector('[data-stream="w1"]').closest(".stategroup").id });""")
                pills[state] = [result["pill"], result["group"]]
            self.assertEqual(pills, {"you": ["your move", "group-you"], "running": ["running" if note.get("seenAt") else "sent to Bob", "group-running"]})

    def test_a_card_moved_to_bob_says_when_bob_reads_it(self):
        streams = [card("w1", 1, "idle", owner="bob"), card("w2", 2, "idle")]
        for on, says in ((True, "bob wakes for it."), (False, "bob reads it at its next prompt.")):
            result = self.probe(self.fixture(on, streams=streams), """
expanded.w2 = true; render(); openPanel(state.streams.find(s => s.id === "w2"), "area"); const to = movingArea.w2.to = boardTabs().find(t => t.session === "bob").key; render(); await wait(30);
const form = byId("movearea-w2").closest(".teamform").textContent;
await dropOnTab("w2", to); finish({ form, moved: byId("movedText").textContent });
""")
            self.assertTrue(result["form"].endswith("the card becomes bob's, and " + says), result["form"])
            self.assertTrue(result["moved"].endswith("It is bob's now, and " + says), result["moved"])


if __name__ == "__main__":
    unittest.main()
