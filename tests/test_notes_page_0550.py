"""Tests of the page of 0.55.0, notes made clear, the whole page in headless Chrome: the line of a wait beside the card's state, the answer
with its buttons, what goes to the agent, and the hold on a note that looks like it holds a secret.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_notes_page_0550.py
"""

import unittest

import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card
from test_page_0430 import NOTE, item, team_note

ALICE, CARA = {"id": "alice", "name": "Alice"}, {"id": "cara", "name": "Cara"}
AT = "2026-12-01T10:00:00Z"


def wait(stream, *people, status="waiting", signs=None, **more):
    """The item of a wait, as board_notes.new_wait makes it. `signs`: {member id: the fields of their sign}."""
    note = dict({"ids": ["n-" + stream], "to": list(people), "expects": "answer", "title": "Does it work on your fork?", "sentAt": AT, "lastSign": AT,
                 "status": {one["id"]: dict({"name": one["name"], "taken": False, "answered": False, "done": False}, **(signs or {}).get(one["id"], {})) for one in people}}, **more.pop("note", {}))
    return dict({"id": "reply-n-" + stream, "stream": stream, "kind": "team", "askedBy": "team", "status": status, "title": "Waits", "order": 1, "n": 1, "at": AT, "note": note}, **more)


def answer(stream, by, *people, **more):
    reply = {"id": "hub-l-" + stream, "by": by, "at": AT, "text": "Yes, on both.", "title": by["name"] + " answered", "passedOn": None}
    return wait(stream, *people, status="open", by=by, title=by["name"] + " answered", blocks=[{"t": "p", "v": "Yes, on both."}], replies=[reply], signs={by["id"]: {"answered": True}}, **more)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class NotesPageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    board, small = test_page_0430.PageTest.board, test_page_0430.PageTest.small

    HELPERS = """
const calls2 = []; let refuse = null;
for (const name of ["done", "writeBack", "stopWaiting", "keepWaiting", "passOn", "send", "reply", "sendItem"]) window.board.team[name] = async (body) => { calls2.push([name, body]); if (refuse) { const e = refuse; refuse = null; throw e; } return {}; };
const lines = (id) => [...byId("head-" + id).querySelectorAll(".waitline")].map(l => l.firstChild.textContent), pills = (id) => [...byId("head-" + id).querySelectorAll(".pill")].map(p => p.textContent);
const group = (id) => byId("head-" + id).closest(".stategroup").id, held = () => Object.assign(new Error("Not sent: the text looks like it holds a GitHub token"), { held: ["f1"] });
"""

    def test_the_line_stands_beside_the_state_whatever_that_is(self):
        both = lambda signs, **more: dict(signs=signs, **more)
        cards = [("one", "idle", wait("one", ALICE)), ("works", "running", wait("works", ALICE, signs={"alice": {"taken": True, "takenAt": AT}})), ("none", "you", wait("none", ALICE, CARA)),
                 ("some", "blocked", wait("some", ALICE, CARA, signs={"alice": {"answered": True}})), ("way", "idle", wait("way", ALICE, note={"onItsWay": True})),
                 ("left", "idle", wait("left", ALICE, CARA, signs={"alice": {"left": True}})), ("all", "idle", wait("all", note={"to": [], "status": {}})),
                 ("replied", "idle", answer("replied", ALICE, ALICE, CARA, note={"status": {"alice": {"answered": True}, "cara": {"answered": True}}})), ("single", "idle", answer("single", ALICE, ALICE)),
                 ("many", "idle", wait("many", *[{"id": "p" + str(n), "name": "P" + str(n)} for n in range(6)], signs={"p1": {"done": True}}))]
        fixture = self.board([card(name, n, state, **({"blocked": "Waiting on W3"} if state == "blocked" else {})) for n, (name, state, _) in enumerate(cards, 1)], [one for _, _, one in cards])
        script = self.HELPERS + "applyZone('UTC'); render(); const result = {}; for (const c of state.streams) result[c.id] = [lines(c.id), pills(c.id), group(c.id)]; result.wide = document.documentElement.scrollWidth - innerWidth; finish(result);"
        result = self.probe(fixture, script)
        said = {name: result[name][0] for name, _, _ in cards}
        self.assertEqual(said, {"one": ["Waits on Alice: no answer yet."], "works": ["Waits on Alice: works on it since 12-01 10:00."], "none": ["Waits on Alice and Cara: no replies so far."], "some": ["Alice replied, Cara not yet."],
                                "way": ["Waits on Alice: on its way, the team's server has not taken it yet."], "left": ["Waits on Alice and Cara: no replies so far, Alice left the team."], "all": ["Waits on the team: no replies so far."],
                                "replied": ["All replied."], "single": [], "many": ["Waits on 6 people: 1 of 6 replied."]})
        self.assertEqual({name: (result[name][1][0], result[name][2]) for name in ("one", "works", "none", "some", "single")},
                         {"one": ("parked", "group-parked"), "works": ("running", "group-running"), "none": ("your move", "group-you"), "some": ("blocked", "group-blocked"), "single": ("your move", "group-you")})
        self.assertLessEqual(self.small(fixture, script)["wide"], 0)

    def test_an_answer_has_that_is_all_and_write_back_and_goes_to_the_agent_only_by_a_press(self):
        line = {"id": "hub-l-w1", "stream": "w1", "item": "", "who": "team", "kind": "reply", "by": ALICE, "text": "Yes, on both.", "at": AT, "passedOn": None}
        passed = dict(line, id="hub-old", text="Seen by the agent", passedOn=AT)
        fixture = self.board([card("w1", 1, "running")], [answer("w1", ALICE, ALICE)], talk=[line, passed, dict(line, id="hub-took", kind="taken", text="Took it")])
        result = self.probe(fixture, self.HELPERS + """
byId("head-w1").click(); await wait(50); const root = () => byId("src-w1-ireply-n-w1"), result = { text: root().textContent, buttons: buttons(root()).slice(1) };
button(root(), "That is all").click(); await wait(20);
type(byId("passtext-reply-n-w1"), "Try it on the test shop"); button(root(), "Send to Claude").click(); await wait(20);
button(root(), "Write back").click(); await wait(20); result.focus = document.activeElement.id; result.form = buttons(root()).slice(-2);
type(byId("writetext-reply-n-w1"), "Which version?"); refuse = held(); button(root(), "Send to Alice").click(); await wait(30);
result.held = [root().querySelector(".heldline").textContent, byId("writetext-reply-n-w1").value, state.error]; button(root(), "Send anyway").click(); await wait(30); result.gone = !byId("writetext-reply-n-w1");
byId("tab-talk-w1").click(); await wait(50); result.links = [...document.querySelectorAll('[id^="passline-"]')].map(b => b.id); byId("passline-hub-l-w1").click(); await wait(20);
finish(Object.assign(result, { sent: calls2.map(([name, body]) => { const { clientId, ...rest } = body; return [name, rest]; }), presses: calls2.filter(c => c[0] === "writeBack").map(c => c[1].clientId) }));
""")
        self.assertIn("You asked: Does it work on your fork?", result["text"])
        self.assertIn("Claude does not see this answer before you send it on.", result["text"])
        self.assertEqual((result["buttons"][-3:], result["form"], result["focus"]), (["That is all", "Write back", "Send to Claude"], ["Send to Alice", "Cancel"], "writetext-reply-n-w1"))
        self.assertEqual(result["held"], ["Not sent: the text looks like it holds a GitHub token. Take it out, or send it as it is.Send anyway", "Which version?", ""])
        seen, item_id = ["hub-l-w1"], "reply-n-w1"
        back = {"card": "w1", "item": item_id, "text": "Which version?", "waits": True, "to": ["alice"], "seen": seen}
        self.assertEqual(result["sent"], [["done", {"card": "w1", "item": item_id, "seen": seen}], ["passOn", {"card": "w1", "item": item_id, "text": "Try it on the test shop", "seen": seen}],
                                          ["writeBack", back], ["writeBack", dict(back, sendAnyway=["f1"])], ["passOn", {"card": "w1", "line": "hub-l-w1"}]])
        self.assertEqual((len(set(result["presses"])), result["gone"], result["links"]), (1, True, ["passline-hub-l-w1"]))

    def test_the_buttons_of_a_quiet_wait_at_the_ask_and_at_the_line(self):
        quiet = wait("w1", ALICE, status="open", title="No reply so far from Alice", note={"quiet": True})
        result = self.probe(self.board([card("w1", 1, "idle"), card("w2", 2, "idle"), card("w3", 3, "idle", archived=False)], [quiet, wait("w2", ALICE), wait("w3", ALICE, status="open", title="Your note was not sent", note={"refused": True}, blocks=[{"t": "p", "v": "Not sent: x"}])]), self.HELPERS + """
for (const id of ["w1", "w2", "w3"]) byId("head-" + id).click(); await wait(50); const ask = byId("src-w1-ireply-n-w1"), result = { ask: buttons(ask).filter(t => t.length > 1).slice(-3), refused: buttons(byId("src-w3-ireply-n-w3")).slice(-2), line: buttons(byId("head-w2")).filter(t => t.includes("a")), closed: expanded.w2 };
button(ask, "Keep waiting").click(); await wait(20); button(byId("src-w1-ireply-n-w1"), "Stop waiting").click(); await wait(20);
button(byId("head-w2"), "Stop waiting").click(); await wait(20); button(byId("head-w2"), "Write again").click(); await wait(30); result.open = expanded.w2;
type(byId("writetext-reply-n-w2"), "Did you see this?"); byId("writesend-reply-n-w2").click(); await wait(30);
finish(Object.assign(result, { sent: calls2.map(([name, body]) => [name, body.item, body.waits, body.to, body.seen].filter(x => x !== undefined)) }));
""")
        self.assertEqual((result["ask"], result["refused"], result["line"]), (["Write again", "Keep waiting", "Stop waiting"], ["Write again", "Stop waiting"], ["Write again", "Stop waiting"]))
        self.assertEqual((result["closed"], result["open"]), (True, True))  # a press on the line does not fold the card
        self.assertEqual(result["sent"], [["keepWaiting", "reply-n-w1"], ["stopWaiting", "reply-n-w1"], ["stopWaiting", "reply-n-w2"], ["writeBack", "reply-n-w2", True, ["alice"], []]])  # no answer was shown

    def test_a_done_card_offers_no_write_again_and_what_went_on_no_second_send(self):
        line = {"id": "hub-l-w2", "stream": "w2", "item": "", "who": "team", "kind": "reply", "by": ALICE, "text": "Yes, on both.", "at": AT, "passedOn": AT}
        passed = answer("w2", ALICE, ALICE)
        passed["replies"][0]["passedOn"] = AT
        result = self.probe(self.board([card("w1", 1, "done"), card("w2", 2, "idle"), card("w3", 3, "idle")], [wait("w1", ALICE), passed, answer("w3", ALICE, ALICE)], talk=[line]), self.HELPERS + """
openedStates.add("done"); for (const s of state.streams) expanded[s.id] = true; foldedStates.clear(); render(); await wait(50);
const result = { done: buttons(byId("head-w1")).filter(t => t.includes("wait") || t.includes("Write")), passed: buttons(byId("src-w2-ireply-n-w2")).slice(-2), links: document.querySelectorAll('[id^="passline-"]').length };
// It went on from the chat of another page a moment before: the words typed here stay.
window.board.team.passOn = async () => ({ there: true }); type(byId("passtext-reply-n-w3"), "Try it"); byId("pass-reply-n-w3").click(); await wait(30);
finish(Object.assign(result, { kept: byId("passtext-reply-n-w3").value, said: byId("movedText").textContent }));
""")
        self.assertEqual((result["done"], result["passed"], result["links"]), (["Stop waiting"], ["That is all", "Write back"], 0))
        self.assertEqual((result["kept"], result["said"]), ("Try it", "Claude has it already. Your words did not go out: write them in the box at the bottom of the card."))

    def test_a_secret_holds_a_note_from_every_form_until_send_anyway(self):
        note, first = team_note("note-n1")
        taken, second = team_note("note-n2", "idle")
        draft = item("held", "w1", title="Tell Alice", to="alice", blocks=[{"t": "note", "v": NOTE}])
        result = self.probe(self.board([card("w1", 1, "you"), card("w2", 2, "idle"), note, taken], [draft, first, second]), self.HELPERS + """
for (const s of state.streams) expanded[s.id] = true; render(); openPanel(state.streams.find(s => s.id === "w2"), "send"); button(byId("panel-w2"), "Alice").click(); await wait(20);
const forms = { send: [() => byId("panel-w2"), "sendtext-w2", "Send to Alice"], draft: [() => byId("src-w1-iheld"), "note-held", "Send through the board"], inbox: [() => byId("src-note-n1-inote-n1"), "teamtext-note-n1", "Answer"], card: [() => byId("notebar-note-n2"), "teamtext-note-n2", "Answer"] };
const result = {};
for (const [name, [root, id, label]] of Object.entries(forms)) {
  calls2.length = 0; type(byId(id), "The token is x"); refuse = held(); button(root(), label).click(); await wait(40);
  const kept = byId(id).value; button(root(), "Send anyway").click(); await wait(40);
  result[name] = [kept, calls2.map(([what, body]) => [what, body.text, body.sendAnyway || null])];
}
finish(result);
""")
        for name, call in {"send": "send", "draft": "sendItem", "inbox": "done", "card": "reply"}.items():
            with self.subTest(name):
                self.assertEqual(result[name], ["The token is x", [[call, "The token is x", None], [call, "The token is x", ["f1"]]]])


if __name__ == "__main__":
    unittest.main()
