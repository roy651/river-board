"""Tests of the one text box of a card (0.56.0): it stands at the card's foot, and beside it who gets the words. The whole page in headless
Chrome: the choices, what goes to whom, what goes along to the agent, what stays typed, and that nothing on a card lies over anything.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_one_box_0560.py
"""

import json
import unittest

import test_notes_page_0550
import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame
from test_notes_page_0550 import ALICE, AT, CARA, answer, wait
from test_page_0430 import READ_ASK, item, team_note

BOB, LONG = {"id": "bob", "name": "Bob"}, {"id": "long", "name": "Bartholomew Featherstonehaugh-Cholmondeley"}
ALL = ["Everyone", "Several people..."]  # how each list ends on a team of more than two
LINE = {"id": "hub-l-w1", "stream": "w1", "item": "", "who": "team", "kind": "reply", "by": ALICE, "text": "Yes, on both.", "at": AT, "passedOn": None}


def made(id="note-n1", by=ALICE, to=(BOB,), **team):
    """A card the person made from a teammate's note, with its item."""
    note, first = team_note(id, "idle", **dict({"to": list(to), "from": by}, **team))
    first.update(reply="Taken", by=by)
    return note, first


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class BoxCase(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    board = test_page_0430.PageTest.board

    HELPERS = test_notes_page_0550.NotesPageTest.HELPERS + """
const bar = (id) => byId("notebar-" + id), box = (id) => byId("ask-" + id), pick = (id) => byId("to-" + id), list = (id) => { if (!byId("tolist-" + id)) pick(id).click(); return [...byId("tolist-" + id).querySelectorAll('[role="option"]')]; }, go = (id) => byId("send-" + id);
const names = (id) => { if (!pick(id)) return null; const found = list(id).map(b => b.textContent); pick(id).click(); return found; };
const choose = (id, name) => list(id).find(b => b.textContent === name).click();
const look = (id) => [pick(id) ? pick(id).querySelector(".toname").textContent : null, go(id).getAttribute("aria-label") || go(id).textContent, box(id).placeholder, box(id).value, bar(id).classList.contains("toperson")];
const tick = (id) => bar(id).querySelector(".check input"), open = async (id) => { byId("head-" + id).click(); await wait(50); };
const sent = () => calls2.map(([name, body]) => { const { clientId, ...rest } = body; return [name, rest]; });
"""

    def look(self, fixture, script, **how):
        return self.probe(fixture, self.HELPERS + script, **how)


class ChoiceTest(BoxCase):
    def test_a_card_on_a_board_without_a_team_has_the_plain_button(self):
        fixture = dict(self.board([card("w1", 1, "idle")]), team={"link": {"state": "not joined"}, "members": []})
        result = self.look(fixture, 'await open("w1"); finish({ look: look("w1"), row: [...bar("w1").querySelector(".noterow").children].map(n => n.matches(".attachbtn") ? n.querySelector("input[type=file]").getAttribute("aria-label") : n.tagName), shown: [...bar("w1").children].filter(n => n.getClientRects().length && n.textContent).length });')
        self.assertEqual((result["look"], result["row"], result["shown"]), ([None, "Send to Claude", "Write to Claude about this stream: a question, a decision, a correction", "", False], ["TEXTAREA", "Attach files", "BUTTON", "SPAN"], 1))  # the paper clip by its name, Send, and the menu

    def test_a_card_made_from_a_note_has_one_box_for_the_agent_the_sender_and_all(self):
        note, first = made(to=(BOB, CARA))
        result = self.look(self.board([note], [first]), """
await open("note-n1"); const id = "note-n1", result = { names: names(id), first: look(id), boxes: document.querySelectorAll('.stream[data-stream="note-n1"] textarea').length };
type(box(id), "On it"); choose(id, "Alice"); result.alice = look(id); choose(id, "Alice and Cara"); result.all = look(id); choose(id, "Claude"); result.back = look(id);
choose(id, "Alice"); go(id).click(); await wait(30); result.after = look(id); type(box(id), "For both"); choose(id, "Alice and Cara"); go(id).click(); await wait(30);
choose(id, "Alice"); go(id).click(); await wait(30); result.empty = [bar(id).textContent.includes("Write the answer first"), document.activeElement.id];
byId("actions-" + id).click(); result.menu = buttons(byId("actionsmenu-" + id)); result.bar = buttons(bar(id)).filter(t => !result.menu.includes(t)); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["names"], result["boxes"]), (["Claude", "Alice", "Cara", "Alice and Cara"] + ALL, 1))
        self.assertEqual(result["first"], ["Claude", "Send to Claude", "Write to Claude about this stream: a question, a decision, a correction", "", False])
        self.assertEqual(result["alice"], ["Alice", "Reply to Alice", "Reply to Alice...", "On it", True])
        self.assertEqual(result["all"], ["Alice and Cara", "Reply to Alice and Cara", "Reply to Alice and Cara...", "On it", True])
        self.assertEqual((result["back"][3:], result["after"]), (["On it", False], result["first"]))  # the choice goes back to the agent
        self.assertEqual(result["sent"], [["reply", {"card": "note-n1", "text": "On it", "to": ["alice"], "seen": []}], ["reply", {"card": "note-n1", "text": "For both", "to": ["alice", "cara"], "seen": []}]])
        self.assertEqual(result["empty"], [True, "ask-note-n1"])
        self.assertIn("Mark as done, tell Alice...", result["menu"])
        self.assertEqual([entry for entry in result["menu"] + result["bar"] if entry in ("Reply to all", "Done...", "Send the note to Claude", "Answer")], [])

    def test_the_note_goes_along_with_a_tick_and_never_without_one(self):
        note, first = made()
        result = self.look(self.board([note], [first]), """
await open("note-n1"); const id = "note-n1", result = { line: bar(id).querySelector(".check").textContent, off: tick(id).checked };
type(box(id), "Look at the lab"); go(id).click(); await wait(30); result.plain = calls.filter(c => c[0] === "batch").length; key(box(id), "Enter"); await wait(20); result.nothing = calls2.length;
tick(id).click(); await wait(20); result.asks = box(id).placeholder; choose(id, "Alice"); result.person = !!tick(id); choose(id, "Claude"); result.kept = tick(id).checked;
key(box(id), "Enter"); await wait(30); result.after = tick(id).checked; tick(id).click(); type(box(id), "Do this"); drafts["ask:" + id].files = [{ id: "f", name: "a.txt" }]; render(); go(id).click(); await wait(30);
state.streams[0].team.passedOn = "2026-12-27T10:00:00Z"; render(); result.passed = !!tick(id); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["line"], result["off"], result["plain"], result["nothing"]), ("With Alice's noteClaude does not see it otherwise.", False, 1, 0))
        self.assertEqual((result["asks"], result["person"], result["kept"], result["after"], result["passed"]), ("What Claude should do with it (optional)", False, True, False, False))
        self.assertEqual(result["sent"], [["passOn", {"card": "note-n1", "item": "note-n1", "text": ""}], ["passOn", {"card": "note-n1", "item": "note-n1", "text": "Do this", "files": [{"id": "f", "name": "a.txt"}]}]])

    def test_an_answer_keeps_three_buttons_and_sets_the_box(self):
        result = self.look(self.board([card("w1", 1, "running")], [answer("w1", ALICE, ALICE, CARA)], talk=[LINE]), """
await open("w1"); const ask = () => byId("src-w1-ireply-n-w1"), result = { buttons: buttons(ask()).slice(-3), boxes: ask().querySelectorAll("textarea").length, names: names("w1") };
type(box("w1"), "Which version?"); button(ask(), "Reply").click(); await wait(20); choose("w1", "Alice"); result.back = look("w1"); result.focus = document.activeElement.id.replace("to-w1", "ask-w1"); result.choice = !!bar("w1").querySelector(".waitchoice");
go("w1").click(); await wait(30); result.then = [look("w1")[0], !!bar("w1").querySelector(".waitchoice")];
button(ask(), "Send to Claude").click(); await wait(20); result.aimed = [tick("w1").checked, document.activeElement.id, calls2.length]; button(ask(), "Send to Claude").click(); await wait(30);
choose("w1", "Cara"); type(box("w1"), "And you?"); go("w1").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["buttons"], result["boxes"], result["names"]), (["Read", "Reply", "Send to Claude"], 0, ["Claude", "Alice", "Cara", "Alice and Cara"] + ALL))
        self.assertEqual((result["back"], result["focus"], result["choice"]), (["Alice", "Reply to Alice", "Reply to Alice...", "Which version?", True], "ask-w1", False))
        self.assertEqual((result["then"], result["aimed"]), (["Claude", False], [True, "ask-w1", 1]))
        seen, base = ["hub-l-w1"], {"card": "w1", "item": "reply-n-w1"}
        self.assertEqual(result["sent"], [["writeBack", dict(base, text="Which version?", to=["alice"], seen=seen)], ["passOn", dict(base, text="", seen=seen)],
                                          ["writeBack", dict(base, text="And you?", to=["cara"], seen=[])]])  # Alice's answer is not read by a word to Cara

    def test_whom_a_note_goes_to_stays_while_answers_come(self):
        """The person writes to both again, and one of them answers meanwhile. The words still go to both, and nobody's answer counts as read."""
        both = json.dumps(answer("w1", ALICE, ALICE, CARA))
        result = self.look(self.board([card("w1", 1, "idle")], [wait("w1", ALICE, CARA)]), """
await open("w1"); choose("w1", "Alice and Cara"); await wait(20); type(box("w1"), "Did you see this?"); state.items = [""" + both + """]; render(); const result = { look: look("w1"), names: names("w1") };
go("w1").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["look"][:2], result["names"]), (["Alice and Cara", "Reply to Alice and Cara"], ["Claude", "Alice", "Cara", "Alice and Cara"] + ALL))
        self.assertEqual([(body["to"], body["seen"]) for _, body in result["sent"]], [(["alice", "cara"], [])])  # the answer that came while she was written to stays unread

    def test_what_did_not_go_out_comes_back_for_the_one_it_was_for(self):
        note, first = made()
        result = self.look(self.board([note, card("w2", 2, "idle")], [first]), """
const id = "note-n1"; await open(id); choose(id, "Alice"); type(box(id), "The token is x"); refuse = held(); go(id).click(); await wait(30); const result = { held: [look(id), bar(id).querySelector(".heldline").textContent] };
button(bar(id), "Send anyway").click(); await wait(30); result.out = look(id)[0];
choose(id, "Alice"); type(box(id), "Lost"); refuse = Object.assign(new Error("no answer"), { noAnswer: true }); go(id).click(); type(box(id), "for the agent"); await wait(30); result.apart = [look(id)[0], look(id)[3], bar(id).querySelector('[id^="notsent-"]').textContent];
keepDrafts(); const kept = JSON.parse(sessionStorage.getItem("board-drafts")).typed["ask:" + id]; result.kept = kept.notSent[0].shown.target; button(bar(id), "Send again").click(); await wait(30);
type(box(id), ""); choose(id, "Alice"); drafts["ask:" + id].files = [{ id: "f", name: "a.txt" }]; type(box(id), "See this"); go(id).click(); await wait(20); result.files = bar(id).textContent.includes("Files do not go to a teammate");
finish(Object.assign(result, { sent: calls2.map(([name, body]) => [name, body.text, body.sendAnyway || null]), presses: calls2.map(c => c[1].clientId) }));
""")
        self.assertEqual(result["held"], [["Alice", "Reply to Alice", "Reply to Alice...", "The token is x", True], "Not sent: the text looks like it holds a GitHub token. Remove it, or send it as it is.Send anyway"])
        self.assertEqual((result["out"], result["apart"][:2]), ("Claude", ["Claude", "for the agent"]))
        self.assertTrue(result["apart"][2].startswith("You, not sent to AliceLost"), result["apart"])
        self.assertEqual((result["kept"], result["files"]), ({"reply": True, "name": "Alice", "to": ["alice"], "seen": []}, True))
        self.assertEqual(result["sent"], [["reply", "The token is x", None], ["reply", "The token is x", ["f1"]], ["reply", "Lost", None], ["reply", "Lost", None]])
        self.assertEqual((result["presses"][0] == result["presses"][1], result["presses"][2] == result["presses"][3]), (True, True))

    def test_words_typed_in_the_boxes_of_before_and_words_for_the_agent_find_the_one_box(self):
        note, first = made()
        result = self.look(self.board([note, card("w1", 1, "idle")], [first, answer("w1", ALICE, ALICE)]), """
drafts["team:note-n1"] = { reply: "Begun on the note", under: "" }; drafts["write:reply-n-w1"] = { reply: "Begun under the answer", asks: true }; await open("note-n1"); await open("w1");
const result = { note: look("note-n1").slice(0, 4), answer: look("w1").slice(0, 4) }; forAgent("note-n1", "And the door?"); render(); result.apart = [look("note-n1")[3], bar("note-n1").querySelector('[id^="notsent-"] .txt').textContent];
button(bar("note-n1"), "Send again").click(); await wait(30); result.went = calls.filter(c => c[0] === "batch").map(c => c[1][0].data.reply); finish(result);
""")
        self.assertEqual((result["note"], result["answer"]), (["Alice", "Reply to Alice", "Reply to Alice...", "Begun on the note"], ["Alice", "Reply to Alice", "Reply to Alice...", "Begun under the answer"]))
        self.assertEqual((result["apart"], result["went"]), (["Begun on the note", "And the door?"], ["And the door?"]))  # a colleague never gets what was meant for the agent

    def test_done_tells_the_sender_from_a_form_of_the_menu(self):
        note, first = made()
        fyi, second = made("note-n2", fyi=True)
        result = self.look(self.board([note, fyi], [first, second]), """
const id = "note-n1"; await open(id); choose(id, "Alice"); type(box(id), "It is out"); byId("actions-" + id).click(); button(byId("actionsmenu-" + id), "Mark as done, tell Alice...").click(); await wait(30);
const result = { form: [byId("panel-" + id).contains(byId("tell-" + id)), byId("telltext-" + id).value, document.activeElement.id] }; button(byId("tell-" + id), "Send and mark as done").click(); await wait(30); result.after = [!!byId("tell-" + id), look(id)[3]];
await open("note-n2"); result.fyi = names("note-n2"); byId("actions-note-n2").click(); button(byId("actionsmenu-note-n2"), "Mark as done").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["form"], result["after"]), ([True, "It is out", "telltext-note-n1"], [False, ""]))
        self.assertEqual((result["fyi"], result["sent"]), (["Claude", "Alice", "Cara"] + ALL, [["done", {"card": "note-n1", "text": "It is out", "tell": True, "seen": []}], ["done", {"card": "note-n2", "tell": True, "seen": []}]]))


class KeptTest(BoxCase):
    """Words in the box belong to whom they were written for, and the page never changes that by itself."""

    OVER = "This conversation is over. Your words are kept. Choose who gets them."
    AGAIN = """
const id = "note-n1", phase = JSON.parse(sessionStorage.getItem("phase") || "null"), again = async (kept) => { sessionStorage.setItem("phase", JSON.stringify(kept)); location.reload(); await wait(9000); };
"""

    def test_the_person_chosen_stays_over_a_reload_also_while_the_team_is_not_read(self):
        note, first = made()
        fixture = self.board([note, card("w1", 1, "idle")], [first, answer("w1", ALICE, ALICE)])
        # After the reload the board's server answers the first read of the team late, and the page is looked at before.
        script = self.AGAIN + """
if (!phase) { await open(id); await open("w1"); choose(id, "Alice"); type(box(id), "for Alice only"); byId("talkreply-reply-n-w1").click(); type(box("w1"), "and this"); keepDrafts(); await again({}); return; }
const shown = team; team = null; render(); await open(id); await open("w1"); const line = (card) => bar(card).querySelector(".wait, [role=alert]").textContent;
const result = { before: look(id), line: line(id), off: [go(id).disabled, go("w1").disabled] }; key(box(id), "Enter"); await wait(20); result.nothing = calls.filter(c => c[0] === "batch").length + calls2.length;
team = shown; render(); result.after = [look(id), look("w1")]; go(id).click(); go("w1").click(); await wait(40); finish(Object.assign(result, { sent: sent() }));
"""
        result = self.look(fixture, script)
        aimed = ["Alice", "Reply to Alice", "Reply to Alice...", "for Alice only", True]
        self.assertEqual((result["before"], result["line"], result["off"], result["nothing"]), (aimed, "Reading the team. Your words wait for Alice.", [True, True], 0))
        self.assertEqual(result["after"], [aimed, ["Alice", "Reply to Alice", "Reply to Alice...", "and this", True]])
        self.assertEqual(result["sent"], [["reply", {"card": "note-n1", "text": "for Alice only", "to": ["alice"], "seen": []}], ["writeBack", {"card": "w1", "item": "reply-n-w1", "text": "and this", "to": ["alice"], "seen": ["hub-l-w1"]}]])

    def test_a_failed_read_of_the_team_changes_nothing_and_shows_after_a_minute(self):
        note, first = made()
        incoming, second = team_note("note-n5")
        result = self.look(self.board([note, incoming], [first, second]), """
const id = "note-n1"; await open(id); choose(id, "Alice"); type(box(id), "for Alice only"); byId("tab-t:team").click(); window.board.team.info = async () => { throw new Error("no answer"); };
const tabs = () => [...byId("boardTabs").querySelectorAll('[role="tab"]')].map(t => t.textContent), before = tabs(); await loadTeam(); const result = { same: JSON.stringify(tabs()) === JSON.stringify(before), chosen: chosenTab(), mark: byId("tab-t:team").classList.contains("unreached") };
byId("tab-s:").click(); result.box = look(id); teamUnreadSince -= 61000; render(); result.later = [byId("tab-t:team").classList.contains("unreached"), look(id)[0]]; window.board.team.info = async () => fixture.team; await loadTeam(); result.again = byId("tab-t:team").classList.contains("unreached"); finish(result);
""")
        self.assertEqual((result["same"], result["chosen"], result["mark"]), (True, "t:team", False))
        self.assertEqual((result["box"][0], result["box"][3], result["later"], result["again"]), ("Alice", "for Alice only", [True, "Alice"], False))

    def test_an_exchange_that_ends_keeps_the_words_for_the_person_until_somebody_is_chosen(self):
        note, first = made()
        result = self.look(self.board([note, card("w1", 1, "idle")], [first, answer("w1", ALICE, ALICE)]), """
await open("w1"); const result = { ends: {}, goes: {} }, goes = { read: () => { state.items[1].status = "closed"; }, done: () => { state.streams[1].state = "done"; openedStates.add("done"); } }, ends = { left: () => { state.items[1].note.teamLeft = true; } };
for (const [how, end] of Object.entries(goes)) {
  const kept = JSON.stringify([state.items, state.streams]); choose("w1", "Alice"); type(box("w1"), "Alice, just for you"); end(); render();
  result.goes[how] = [look("w1"), go("w1").disabled, names("w1")]; [state.items, state.streams] = JSON.parse(kept); type(box("w1"), ""); render(); choose("w1", "Claude");
}
for (const [how, end] of Object.entries(ends)) {
  const kept = JSON.stringify([state.items, state.streams]); choose("w1", "Alice"); type(box("w1"), "Alice, just for you"); end(); render(); key(box("w1"), "Enter"); go("w1").click(); await wait(20);
  result.ends[how] = [look("w1"), go("w1").disabled, bar("w1").querySelector('[role="alert"]').textContent, names("w1"), calls2.length + calls.filter(c => c[0] === "batch").length];
  if (how === "left") { choose("w1", "Claude"); result.chosen = [look("w1"), go("w1").disabled]; } type(box("w1"), ""); render(); result.empty = look("w1")[1]; [state.items, state.streams] = JSON.parse(kept); render(); type(box("w1"), "");
}
finish(result);
""")
        for how, found in result["goes"].items():  # a conversation goes on when it was read, and when its card is finished
            self.assertEqual(found, [["Alice", "Reply to Alice", "Reply to Alice...", "Alice, just for you", True], False, ["Claude", "Alice", "Cara"] + ALL], how)
        for how, found in result["ends"].items():
            self.assertEqual(found, [["Alice", "Send to Alice", "Your note to Alice", "Alice, just for you", True], True, self.OVER, ["Claude", "Alice", "Cara"] + ALL, 0], how)
        self.assertEqual(result["chosen"][1], False)
        self.assertEqual((result["chosen"][0][1], result["empty"]), ("Send to Claude", "Send to Claude"))

    def test_what_was_begun_in_0550_comes_over_with_its_person(self):
        note, first = made(to=(BOB, CARA))
        cards = [note, card("w1", 1, "idle"), card("w2", 2, "idle")]
        over = dict(answer("w2", ALICE, ALICE), status="closed")
        kept = {"team:note-n1": {"reply": "", "under": "", "notSent": [{"said": "Lost", "press": "a" * 24, "at": 1, "shown": {"reply": "Lost", "all": False}, "fromBox": {"reply": "Lost", "choice": "", "files": []}},
                                                                        {"said": "all:Both", "press": "b" * 24, "at": 2, "shown": {"reply": "Both", "all": True}, "fromBox": {"reply": "Both", "choice": "", "files": []}}]},
                "write:reply-n-w1": {"reply": "Begun to Alice", "asks": False}, "write:reply-n-w2": {"reply": "Too late", "asks": True}, "ask:w1": {"reply": "For the agent", "files": []}}
        result = self.look(self.board(cards, [first, answer("w1", ALICE, ALICE), over]), """
const shown = team; team = null; Object.assign(drafts, """ + json.dumps(kept) + """); await open("note-n1"); await open("w1"); await open("w2"); const result = { waits: drafts["write:reply-n-w1"].reply }; team = shown; render();
const unsentLines = (id) => [...bar(id).querySelectorAll('[id^="notsent-"]')].map(l => l.textContent); result.note = [look("note-n1")[3], unsentLines("note-n1")]; result.own = [look("w1").slice(0, 4), unsentLines("w1")]; result.over = [look("w2")[0], look("w2")[3], go("w2").disabled];
for (const again of [...bar("note-n1").querySelectorAll("button")].filter(b => b.textContent === "Send again")) { button(bar("note-n1"), "Send again").click(); await wait(40); } button(bar("w1"), "Change").click(); await wait(20); type(box("w1"), ""); button(bar("w1"), "Change").click(); await wait(20); result.changed = look("w1"); go("w1").click(); await wait(30);
finish(Object.assign(result, { sent: calls2.map(([name, body]) => [name, body.text, !!body.all, body.waits, body.clientId[0]]) }));
""")
        self.assertEqual(result["waits"], "Begun to Alice")  # nothing is moved before the team is read
        self.assertEqual(result["note"], ["", ["You, not sent to AliceLostSend againChange", "You, not sent to Alice and CaraBothSend againChange"]])
        self.assertEqual(result["own"], [["Claude", "Send to Claude", "Write to Claude about this stream: a question, a decision, a correction", "For the agent"], ["You, not sent to AliceBegun to AliceSend againChange"]])
        self.assertEqual((result["over"], result["changed"][:2], result["changed"][3]), (["Alice", "Too late", False], ["Alice", "Reply to Alice"], "Begun to Alice"))
        self.assertEqual([call[:4] for call in result["sent"]], [["reply", "Lost", False, None], ["reply", "Both", True, None], ["writeBack", "Begun to Alice", False, None]])
        self.assertEqual([call[4] for call in result["sent"][:2]], ["a", "b"])  # the same press, so the hub takes it once

    def test_the_done_panel_offers_the_agents_result_by_its_name_and_keeps_the_persons_words(self):
        note, first = made()
        finished = dict(READ_ASK, id="fin", stream="note-n1", title="Finished: the numbers are wrong")
        result = self.look(self.board([dict(note, state="you")], [first, finished]), """
const id = "note-n1", panel_ = () => byId("tell-" + id), text = () => byId("telltext-" + id).value, result = {}; await open(id); byId("read-fin").click(); await wait(50);
result.first = [text(), panel_().querySelector(".resultline").textContent, button(panel_(), "Send and mark as done").disabled]; document.body.click(); await wait(20); result.shut = [!!panel_(), Object.keys(drafts).includes("tell:" + id)];
state.items[1].title = "Finished: all right after the fix"; render(); type(box(id), "for the agent"); byId("read-fin").click(); await wait(50); result.second = panel_().querySelector(".resultline").textContent; type(byId("telltext-" + id), "In my words"); button(panel_(), "Cancel").click(); await wait(20);
result.box = look(id)[3]; byId("actions-" + id).click(); button(byId("actionsmenu-" + id), "Mark as done, tell Alice...").click(); await wait(30); result.again = text(); byId("telltake-" + id).click(); await wait(20); result.taken = [text(), !!panel_().querySelector(".resultline")]; button(panel_(), "Send and mark as done").click(); await wait(30);
finish(Object.assign(result, { sent: sent(), left: look(id)[3] }));
""")
        self.assertEqual((result["first"], result["shut"]), (["", "Claude's result: the numbers are wrongUse this text", True], [False, False]))
        self.assertEqual((result["second"], result["box"], result["again"]), ("Claude's result: all right after the fixUse this text", "for the agent", "In my words"))
        self.assertEqual((result["taken"], result["left"]), (["In my words\nall right after the fix", False], "for the agent"))
        self.assertEqual(result["sent"], [["done", {"card": "note-n1", "text": "In my words\nall right after the fix", "tell": True, "seen": []}]])


class OverlapTest(BoxCase):
    """No button and no box of a card lies over another, at each width, in both views, with long names, at 150 %, and in a low window."""

    MEASURE = """
const controls = (root) => [...root.querySelectorAll("button, textarea, select, input")].filter(e => e.getClientRects().length && !e.closest("[hidden]") && getComputedStyle(e).visibility !== "hidden");
const bars = ".notebar, .stream-head.stick, .tabs.stick";  // what stands still while the card is scrolled under it is one thing for itself
const over = (id) => {
  const all = controls(document.querySelector('.stream[data-stream="' + id + '"]')), found = [];
  all.forEach((a, n) => all.slice(n + 1).forEach(b => {
    if (a.contains(b) || b.contains(a) || a.closest(bars) !== b.closest(bars)) return;
    const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
    if (Math.min(p.right, q.right) - Math.max(p.left, q.left) > 2 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 2) found.push([a, b].map(e => e.id || e.textContent.slice(0, 20)).join(" | "));
  }));
  const edge = document.querySelector('.stream[data-stream="' + id + '"]').getBoundingClientRect().right;
  for (const e of controls(bar(id))) if (e.getBoundingClientRect().right > edge + 1) found.push("beyond the edge: " + (e.id || e.textContent));
  return found;
};
// The browser of a test draws seldom, and only then tells the page how high its sticking parts are and that it was scrolled. This says it now, once
// nothing moves any more.
const drawn = async () => {
  for (let same = 0, before = ""; same < 3;) { await wait(40); const now = JSON.stringify([...whereAll()]); same = now === before ? same + 1 : 0; before = now; }
  for (const part of document.querySelectorAll(".stream-head.stick, .tabs.stick, .chatfind, .notebar:not(.intop)")) part.parentElement.style.setProperty(PART_HEIGHTS[part.classList[0]], part.getBoundingClientRect().height / pageZoom() + "px");
  document.dispatchEvent(new Event("scroll"));
};
// Where everything on the page is, but for the list, each by its place in the document, since the page may be drawn again meanwhile.
const whereAll = () => {
  const found = new Map(), walk = (node, path) => [...node.children].forEach((e, n) => {
    if (e.matches("#pickRoot, #out, script")) return;
    const r = e.getBoundingClientRect(), here = path + " " + n + (e.id ? "#" + e.id : "." + (e.className.baseVal === undefined ? e.className : ""));
    if (e.getClientRects().length) found.set(here, [r.left, r.top, r.width, r.height].join(" "));
    walk(e, here);
  });
  walk(document.body, ""); return found;
};
// The line that says what was sent, over the box and the choice that stands in it.
const lineOver = (id) => { const line = byId("movedNote"), p = line.getBoundingClientRect(), q = bar(id).getBoundingClientRect(); return !line.hidden && Math.min(p.right, q.right) > Math.max(p.left, q.left) && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 1 ? ["the line about what was sent lies over the box"] : []; };
// Scrolls what holds the cards, as a wheel does, which also ends the page's own way back to the place of the last visit, until the element stands in the middle of the window.
const bring = (e) => { personActed(); const r = e.getBoundingClientRect(); scrollCards(cardPane(), (r.top + r.bottom - innerHeight) / 2); };
const moved = (before) => { const now = whereAll(); return [...before].filter(([e, at]) => now.get(e) !== at).slice(0, 3).map(([e, at]) => "moved: " + e.split(" ").slice(-2).join(" ") + " from " + at + " to " + now.get(e)); };
// What of the open list is cut: by the window, or by something that lies over it. The point of each choice's middle and of its corners is its own.
const cut = (key) => {
  const list = byId("tolist-" + key), all = list.getBoundingClientRect(), wrong = [];
  if (all.left < 0 || all.top < 0 || all.right > innerWidth + 0.5 || all.bottom > innerHeight + 0.5) wrong.push("the list leaves the window");
  for (const b of list.querySelectorAll("button")) {
    const r = b.getBoundingClientRect();
    if (list.scrollHeight <= list.clientHeight + 1) for (const [x, y] of [[r.left + 3, r.top + 3], [(r.left + r.right) / 2, (r.top + r.bottom) / 2], [r.right - 3, r.bottom - 3]]) if (!b.contains(document.elementFromPoint(x, y))) wrong.push("covered: " + b.textContent);
    if (b.scrollWidth > b.clientWidth + 1) wrong.push("cut off: " + b.textContent);
  }
  return wrong;
};
"""

    def cards(self):
        note, first = made(by=LONG, to=(BOB, CARA))
        incoming, second = team_note("note-n5", to=[BOB, CARA], **{"from": LONG})
        quiet = wait("w2", ALICE, CARA, status="open", title="No reply so far from Alice and Cara", note={"quiet": True})
        streams = [note, card("w1", 1, "running", summary="Words. " * 30), card("w2", 2, "idle"), incoming, card("w3", 3, "you")]
        own = item("q", "w3", kind="decision", title="Which one?", options=["The first one", "The second one", "Neither"], recommend="The first one")
        return streams, [first, answer("w1", LONG, LONG, CARA), quiet, second, own]

    def measure(self, width, height, view, size, theme):
        streams, items = self.cards()
        script = self.HELPERS + self.MEASURE + """
document.documentElement.dataset.theme = "%s"; applySize(%d); setView("%s"); const result = {};
for (const s of state.streams.slice()) {
  if (splitShown()) selectCard(s.id); else { for (const other of state.streams) expanded[other.id] = other.id === s.id; render(); }
  await wait(60); result[s.id] = over(s.id);
  if (!pick(s.id)) continue;
  bring(pick(s.id)); await drawn(); const places = whereAll(); list(s.id); await drawn();
  result[s.id + " with the list open"] = over(s.id).concat(moved(places), cut(s.id)); pick(s.id).click(); await drawn(); result[s.id + " with the list closed"] = moved(places);
  for (const option of names(s.id)) { sayBelow("Sent to Alice at 10:42, and you wait for an answer."); if (option === "Several people...") continue; choose(s.id, option); type(box(s.id), "Words that are not sent yet"); await wait(40); result[s.id + " to " + option] = over(s.id).concat(lineOver(s.id)); }
}
result.wide = document.documentElement.scrollWidth - innerWidth > 1 ? ["the page is wider than the window"] : []; finish(result);
""" % (theme, size, view)
        # The frame of the probe is 800 px high. A low window is one for the media queries too.
        found = probe_in_frame(self, width, self.board(streams, items), script.replace('setView("', 'parent.document.getElementById("frame").height = %d; await wait(50); setView("' % height, 1), ["--virtual-time-budget=60000"])
        found.pop("calls")
        lies = {name: over for name, over in found.items() if over}
        self.assertTrue(lies or len(found) > 12, found)  # with each choice, not only each card
        return lies

    def test_nothing_lies_over_anything(self):
        for width, height, view, size, theme in ((1280, 900, "stacked", 100, "light"), (1280, 600, "split", 100, "dark"), (1280, 900, "split", 150, "light"), (900, 900, "split", 150, "light"), (900, 900, "split", 100, "light"), (900, 600, "split", 100, "dark"),
                                                 (900, 900, "stacked", 150, "dark"), (400, 900, "stacked", 100, "light"), (400, 600, "stacked", 150, "dark"), (400, 900, "stacked", 150, "light")):
            with self.subTest(width=width, height=height, view=view, size=size):
                lies = self.measure(width, height, view, size, theme)
                self.assertEqual(lies, {}, json.dumps(lies))

    def test_nothing_of_a_tab_stands_outside_its_tab(self):
        """The chosen tab has a ground of its own: its name, its number, its marks and its i all stand on that, one beside the other."""
        script = self.HELPERS + """
const s = team.link; s.sharing = "asking"; teamUnreadSince = Date.now() - 61000; applySize(%d); setView("%s"); const result = { seen: [] };
const inside = (p, q) => p.left >= q.left - 0.5 && p.right <= q.right + 0.5 && p.top >= q.top - 0.5 && p.bottom <= q.bottom + 0.5;
for (const key of [...document.querySelectorAll("#boardTabs .tab")].map(t => t.id)) {
  byId(key).click(); await wait(40); const wrong = [];
  for (const t of document.querySelectorAll("#boardTabs .tab")) {
    const ground = t.getBoundingClientRect(), info = t.parentElement.matches(".sessiontab") ? t.nextElementSibling : null, parts = [...t.children, ...(info ? [info] : [])];
    parts.forEach((e, n) => { const r = e.getBoundingClientRect(); if (!inside(r, ground)) wrong.push(t.id + ": " + e.className + " stands outside"); if (n && r.left < parts[n - 1].getBoundingClientRect().right - 0.5) wrong.push(t.id + ": " + e.className + " lies over the part before it"); });
    // The mark of a server that does not answer is drawn after the words, as part of the tab's own content.
    if (info && info.getBoundingClientRect().left < ground.right - parseFloat(getComputedStyle(t).paddingRight) * pageZoom() - 0.5) wrong.push(t.id + ": the i lies over the words or the mark");
    if (t.id === key) result.seen.push(parts.map(e => e.className));
  }
  result[key] = wrong;
}
finish(result);
"""
        for width, view, size in ((1440, "stacked", 100), (1440, "split", 100), (900, "stacked", 150), (400, "stacked", 100)):
            with self.subTest(width=width, view=view, size=size):
                found = probe_in_frame(self, width, self.board(*self.cards()), script % (size, view), ["--virtual-time-budget=30000"])
                found.pop("calls")
                self.assertIn(["teamname", "n", "askmark", "infobtn"], found.pop("seen"))
                self.assertEqual({key: wrong for key, wrong in found.items() if wrong}, {})


if __name__ == "__main__":
    unittest.main()
