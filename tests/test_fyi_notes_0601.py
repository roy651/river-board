"""Tests of a colleague's note in the inbox (0.60.1): a note for information has the box of every card and can become a card, as one that waits for an answer.
The box starts with the one who wrote. Choosing the agent makes the note a card and hands over the person's words, the colleague's only with the tick.
The page in headless Chrome, and two real boards with a hub, one of them of 0.59.1.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_fyi_notes_0601.py
"""

import json
import unittest
from unittest import mock

from test_layout_0380 import card
from test_notes_clear_0550 import NotesCase
from test_notes_older_0550 import OlderBoardTest
from test_notes_page_0550 import ALICE, AT, CARA
from test_one_box_0560 import ALL, BOB, BoxCase
from test_page_0430 import team_note
from test_team import of_the_page
from test_windows_files_0491 import LinkCase, on_windows, swaps_refused
import board_team
from board_cards import Refused

LAB = {"id": "lab", "name": "Lab", "session": "beta"}
PRESS = "a1b2c3d4e5f6a1b2c3d4e5f6"


class InboxPageTest(BoxCase):
    HELPERS = BoxCase.HELPERS + """
for (const name of ["take", "takeAndSend"]) window.board.team[name] = async (body) => { calls2.push([name, body]); if (refuse) { const e = refuse; refuse = null; throw e; } return Object.assign({ taken: body.card, label: "W80", area: "Lab", session: "beta" }, again); };
let again = {}; const id = "note-n1", ask = () => byId("src-note-n1-inote-n1"), row = () => [...ask().querySelectorAll(".actions > *")].map(e => e.tagName === "SELECT" ? e.selectedOptions[0].textContent : e.textContent);
const note = () => state.streams.find(s => s.id === id), hint = () => [...bar(id).querySelectorAll(".hint")].map(h => h.textContent).filter(Boolean);
"""

    def fixture(self, fyi, **more):
        note, first = team_note("note-n1", fyi=fyi, **more)
        found = self.board([note, card("w1", 1, "idle")], [first], meta=[{"id": "areas", "areas": [LAB]}])
        found["listening"] = {"sessions": ["home", "beta"], "home": "home"}
        return found

    def test_both_kinds_of_note_have_the_box_and_become_a_card(self):
        for fyi, buttons in ((True, ["Read", "Make it a card"]), (False, ["Mark as done (without reply)", "Make it a card"])):
            with self.subTest(fyi=fyi):
                result = self.look(self.fixture(fyi), """
await open(id); const result = { row: row(), look: look(id), names: names(id), boxes: document.querySelectorAll('.stream[data-stream="note-n1"] textarea').length, menu: !!byId("actions-" + id) };
for (const tab of ["updates", "talk"]) { byId("tab-" + tab + "-" + id).click(); await wait(30); result[tab] = !!box(id); }
byId("tab-needs-" + id).click(); await wait(30); go(id).click(); await wait(30); result.empty = bar(id).textContent.includes("Write the answer first"); type(box(id), "Thank you"); go(id).click(); await wait(30); result.after = look(id);
finish(Object.assign(result, { sent: sent(), said: byId("movedText").textContent }));
""")
                self.assertEqual(result["row"], buttons)  # where the card goes is asked after the press
                self.assertEqual(result["look"], ["Alice", "Reply to Alice", "Reply to Alice...", "", True])
                self.assertEqual((result["names"], result["boxes"], result["menu"], result["updates"], result["talk"]), (["Claude", "Alice", "Cara"] + ALL, 1, False, True, True))
                self.assertEqual((result["empty"], result["said"], result["after"]), (True, "Your answer went to Alice.", result["look"]))
                self.assertEqual(result["sent"], [["done", {"card": "note-n1", "text": "Thank you", "inbox": True, "to": ["alice"], "seen": []}]])

    def test_split_view_and_a_narrow_window_have_the_same(self):
        result = self.look(self.fixture(True), 'setView("split"); selectCard(id); await wait(50); finish({ row: row(), look: look(id) });')
        self.assertEqual((result["row"][:2], result["look"][0]), (["Read", "Make it a card"], "Alice"))

    def test_read_sends_no_words_and_does_not_lose_any(self):
        result = self.look(self.fixture(True), """
await open(id); type(box(id), "Half a thought"); button(ask(), "Read").click(); await wait(30); const result = { kept: [calls2.length, box(id).value, state.error] };
type(box(id), ""); const read = button(ask(), "Read"); read.click(); read.click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual(result["kept"], [0, "Half a thought", "Your words in the box are not sent yet. Send them, or clear the box first."])
        self.assertEqual(result["sent"], [["done", {"card": "note-n1", "seen": []}]])

    def test_the_agent_gets_the_persons_words_and_the_note_only_with_the_tick(self):
        result = self.look(self.fixture(True), """
await open(id); choose(id, "Claude"); const result = { look: look(id), tick: [tick(id).checked, bar(id).querySelector(".check").textContent], hint: hint() };
go(id).click(); await wait(30); result.empty = [calls2.length, bar(id).textContent.includes("Write the note first")];
byId("inboxtake-" + id).click(); await wait(20); byId("takearea-" + id).value = "a:lab"; byId("takearea-" + id).dispatchEvent(new Event("change")); await wait(20); result.moved = hint();
type(box(id), "Put it on the shop"); go(id).click(); await wait(80); result.said = byId("movedText").textContent; result.state = note().state; result.first = look(id); result.open = expanded[id];
finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual(result["look"], ["Claude", "Send to Claude", "Write to Claude about this stream: a question, a decision, a correction", "", False])
        self.assertEqual((result["tick"], result["hint"], result["moved"]), ([False, "With Alice's noteClaude does not see it otherwise."], ["The note becomes a card first, on home."], ["The note becomes a card first, on Lab (beta)."]))
        self.assertEqual((result["empty"], result["said"], result["state"], result["open"]), ([0, True], "It is W80 now, on Lab. Sent to Claude.", "idle", True))
        self.assertEqual(result["first"][0], "Claude")  # a card like any other now
        self.assertEqual(result["sent"], [["takeAndSend", {"card": "note-n1", "text": "Put it on the shop", "area": "lab"}]])
        result = self.look(self.fixture(False), """
await open(id); choose(id, "Claude"); tick(id).click(); await wait(20); byId("inboxtake-" + id).click(); await wait(20); byId("under-" + id).value = "w1"; byId("under-" + id).dispatchEvent(new Event("change")); await wait(20); const where = hint();
go(id).click(); await wait(80); finish({ where, sent: sent() });
""")
        self.assertEqual((result["where"], result["sent"]), (["The note becomes a card first, under W1."], [["takeAndSend", {"card": "note-n1", "text": "", "under": "w1", "withNote": True}]]))

    def test_words_that_did_not_go_out_come_back_for_the_one_they_were_for(self):
        """The box starts with the sender again after each press, and words for the agent must not end there."""
        result = self.look(self.fixture(False), """
await open(id); choose(id, "Claude"); type(box(id), "Only between us"); refuse = Object.assign(new Error("no answer"), { noAnswer: true }); go(id).click(); await wait(30);
const result = { back: look(id) }; keepDrafts(); const kept = JSON.parse(sessionStorage.getItem("board-drafts")).typed["ask:" + id]; result.kept = [kept.whom, kept.reply];
// It had arrived: the note is a card when the page hears of it, and the same press goes out as that of the card's box.
Object.assign(note(), { state: "idle" }); render(); result.card = look(id); go(id).click(); await wait(30); const [, writes] = calls.filter(c => c[0] === "batch").pop();
result.same = writes.every(w => w.press === calls2[0][1].clientId); result.left = look(id);
finish(result);
""")
        self.assertEqual((result["back"][0], result["back"][3], result["kept"]), ("Claude", "Only between us", ["", "Only between us"]))
        self.assertEqual((result["card"][0], result["card"][3], result["same"], result["left"][3]), ("Claude", "Only between us", True, ""))

    def test_the_keyboard_alone_reaches_everybody_in_the_box(self):
        result = self.look(self.fixture(True), """
await open(id); pick(id).focus(); pick(id).click(); const at = () => document.activeElement.textContent, result = { first: at() }; key(document.activeElement, "ArrowUp"); result.up = at(); key(document.activeElement, "Escape"); result.escape = document.activeElement.id;
pick(id).click(); key(document.activeElement, "ArrowUp"); document.activeElement.click(); await wait(20); result.chosen = [look(id)[0], document.activeElement.id];
choose(id, "Alice"); type(box(id), "Thanks"); key(box(id), "Enter"); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["first"], result["up"], result["escape"], result["chosen"]), ("Alice", "Claude", "to-note-n1", ["Claude", "to-note-n1"]))
        self.assertEqual(result["sent"], [["done", {"card": "note-n1", "text": "Thanks", "inbox": True, "to": ["alice"], "seen": []}]])

    def test_once_it_is_a_card_the_box_is_the_agents_and_typed_words_stay_the_senders(self):
        script = 'await open(id); %s Object.assign(note(), { state: "idle" }); state.items = []; render(); await wait(20); const result = look(id); go(id).click(); await wait(20); finish({ look: result, sent: sent() });'
        empty, typed = (self.look(self.fixture(False), script % words) for words in ("", 'type(box(id), "For Alice");'))
        self.assertEqual((empty["look"][0], empty["sent"]), ("Claude", []))
        self.assertEqual((typed["look"][0], typed["look"][3], typed["sent"]), ("Alice", "For Alice", [["reply", {"card": "note-n1", "text": "For Alice", "to": ["alice"], "seen": []}]]))

    def test_words_wait_while_the_team_is_not_read_and_a_left_team_offers_the_agent_alone(self):
        fixture = self.fixture(True)
        result = self.look(fixture, """
team = null; render(); byId("head-note-n1").click(); await wait(30); const result = { unread: [look(id), go(id).disabled, bar(id).textContent.includes("Reading the team")] }; finish(result);
""")
        self.assertEqual((result["unread"][0][0], result["unread"][1:]), ("Alice", [True, True]))
        result = self.look(self.fixture(True, teamLeft=True), 'await open(id); finish({ row: row(), agent: go(id).textContent, tick: !!tick(id) });')
        self.assertEqual((result["row"][:2], result["agent"], result["tick"]), (["Read", "Make it a card"], "Send to Claude", True))

    def test_what_was_begun_in_the_inbox_before_the_update_is_in_the_box(self):
        result = self.look(self.fixture(False), 'drafts["team:" + id] = { reply: "Begun before", under: "" }; const unsent = [...unsentTexts()].map(([card, at]) => [card, at.box]); await open(id); finish({ unsent, look: look(id), old: !!drafts["team:" + id] });')
        self.assertEqual((result["unsent"], result["look"][0], result["look"][3], result["old"]), ([["note-n1", "ask-note-n1"]], "Alice", "Begun before", False))

    def test_an_answer_whose_card_is_finished_can_be_written_back_to(self):
        reply = {"id": "hub-l-1", "by": ALICE, "at": AT, "text": "When do we meet?", "title": "Alice replied", "passedOn": None}
        answers = card("reply-n5", 84, "incoming", title="Answer from Alice", team={"noteId": "n5", "role": "answers", "sentFrom": "w9"})
        said = {"id": "reply-n5", "stream": "reply-n5", "kind": "team", "askedBy": "team", "by": ALICE, "title": "When do we meet?", "blocks": [{"t": "p", "v": "When do we meet?"}], "replies": [reply], "status": "open", "order": 1, "fyi": True, "at": AT, "n": 1}
        result = self.look(self.board([answers, card("w9", 9, "done")], [said]), """
await open("reply-n5"); const result = { look: look("reply-n5"), names: names("reply-n5"), buttons: buttons(byId("src-reply-n5-ireply-n5")).slice(-1) };
result.choice = !!bar("reply-n5").querySelector(".waitchoice"); type(box("reply-n5"), "At noon"); go("reply-n5").click(); await wait(30); finish(Object.assign(result, { sent: sent(), after: look("reply-n5")[0] }));
""")
        self.assertEqual((result["look"], result["names"], result["buttons"]), (["Alice", "Reply to Alice", "Reply to Alice...", "", True], ["Alice", "Cara"] + ALL, ["Read"]))
        self.assertEqual((result["choice"], result["sent"]), (False, [["writeBack", {"card": "reply-n5", "item": "reply-n5", "text": "At noon", "to": ["alice"], "seen": ["hub-l-1"]}]]))
        self.assertEqual(result["after"], "Alice")


    def test_words_typed_for_the_agent_do_not_change_to_the_colleague_when_the_card_comes_back(self):
        """An answer was read, and words for the agent stand in its box, when the colleague answers once more."""
        result = self.look(self.board([card("reply-n5", 84, "incoming", title="Answer from Alice", team={"noteId": "n5", "role": "answers"})], []), """
const s = state.streams[0], at = () => { const d = boxOf(s), people = boxPeople(s, d); settleBox(s, d, people, []); return [d.whom, d.reply]; }; s.state = "done"; at(); boxOf(s).reply = "Only for Claude"; const result = { before: at() };
s.state = "incoming"; result.after = at(); render(); await open(s.id); result.look = look(s.id); result.off = go(s.id).disabled; key(box(s.id), "Enter"); await wait(30); result.none = calls2.length;
const own = state.streams[0]; own.team = { noteId: "n5", role: "recipient", from: { id: "alice", name: "Alice" }, to: [] }; delete boxOf(own).whom; result.note = at(); finish(result);
""")
        self.assertEqual(result["after"], ["new:", "Only for Claude"])
        self.assertEqual((result["look"][3], result["off"], result["none"], result["note"]), ("Only for Claude", True, 0, ["", "Only for Claude"]))

    def test_what_is_typed_while_words_go_to_the_agent_is_the_agents(self):
        result = self.look(self.fixture(False), """
await open(id); choose(id, "Claude"); let arrive; const real = window.board.team.takeAndSend; window.board.team.takeAndSend = async (body) => { await new Promise(done => { arrive = done; }); return real(body); };
type(box(id), "First"); go(id).click(); await wait(20); const result = { during: look(id)[0] }; type(box(id), "Second"); arrive(); await wait(80); result.after = [look(id)[0], look(id)[3], note().state];
finish(result);
""")
        self.assertEqual((result["during"], result["after"]), ("Claude", ["Claude", "Second", "idle"]))


class EveryCardTest(BoxCase):
    def test_every_kind_of_card_has_the_box(self):
        def of(role, **team):
            return dict({"role": role, "noteId": "x"}, **team)
        track = {"member": "alice", "card": "a1", "label": "W1", "title": "Theirs", "filter": {"kind": "any"}}
        cards = {"plain": card("plain", 1, "idle"), "finished": card("finished", 2, "done"), "archived": card("archived", 3, "done", archived=True), "ice": card("ice", 4, "idle", archived=True, ice=AT),
                 "recurring": card("recurring", 5, "parked", repeat={"every": "daily", "at": "09:00", "tz": "UTC"}, due="2099-01-01T09:00:00Z", waitingOn="its run", atDue="check"),
                 "result": card("result", 5, "you", sub=1, parent="recurring", run={"of": "digest", "team": True}), "sender": card("sender", 6, "blocked", blocked="Sent", team=of("sender", to=[ALICE], status={})),
                 "asked": card("asked", 7, "idle", team=of("asked")), "follows": card("follows", 8, "blocked", blocked="Alice's W1", team={"track": track}), "taken": card("taken", 9, "idle", team=of("recipient", **{"from": ALICE}, to=[BOB])),
                 "note": card("note", 10, "incoming", team=of("recipient", **{"from": ALICE}, to=[BOB], fyi=True)), "answers": card("answers", 11, "incoming", team=of("answers"))}
        result = self.look(self.board(cards.values()), 'const found = {}; for (const s of state.streams) { const bar = noteBox(s, false); found[s.id] = [!!(bar && bar.querySelector("textarea")), bar && bar.querySelector(".toname") ? bar.querySelector(".toname").textContent : null]; } finish({ found });')
        self.assertEqual({name: found for name, found in result["found"].items() if not found[0]}, {})
        self.assertEqual((result["found"]["note"], result["found"]["plain"], result["found"]["follows"]), ([True, "Alice"], [True, "Claude"], [True, "Claude"]))


class InboxCase(NotesCase):
    def fyi(self, *to, text="The build is green"):
        note = self.team(self.alice, "send", to=list(to), text=text, card="w12", fyi=True, first=True)["note"]
        self.until(lambda: self.alice.call("GET", "/api/ping")[1]["team"]["outbox"] == 0)
        return note

    def press(self, member, action, status=200, **body):
        got, answer = of_the_page(member, action, **body)
        self.assertEqual(got, status, answer)
        return answer

    def notes_of(self, member, card_id):
        """What the person wrote to the agent on this card."""
        return [item for item in self.docs(member, "items").values() if item["stream"] == card_id and item["askedBy"] == "you"]


class InboxServerTest(InboxCase):
    def test_words_back_on_an_fyi_arrive_once_and_at_its_card(self):
        blake = self.joined("Blake")
        note = self.fyi("blake")
        self.arrived(blake, note)
        for _ in range(2):  # the second one after a lost answer
            answer = self.team(blake, "done", card="note-" + note, text="Thank you", inbox=True, clientId=PRESS)
        self.assertEqual((answer, blake.card("note-" + note)["state"]), ({"done": "note-" + note, "again": True}, "done"))
        self.until(lambda: (self.wait(note) or {}).get("status") == "open")
        self.assertEqual((self.wait(note)["stream"], self.wait(note)["blocks"], len(self.wait(note)["replies"])), ("w12", [{"t": "p", "v": "Thank you"}], 1))
        self.assertEqual([key for key in self.alice.docs("streams") if key != "w12"], [])

    def test_words_for_a_note_that_another_window_made_a_card_do_not_finish_it(self):
        blake = self.joined("Blake")
        for n, note in enumerate((self.fyi("blake"), self.ask("blake"))):
            self.arrived(blake, note)
            self.team(blake, "take", card="note-" + note)
            self.team(blake, "done", card="note-" + note, text="Thank you", inbox=True, clientId=PRESS + str(n))
            self.assertEqual(blake.card("note-" + note)["state"], "idle")
            self.until(lambda: (self.wait(note) or {}).get("status") == "open")
            self.assertEqual(self.wait(note)["blocks"], [{"t": "p", "v": "Thank you"}])

    def test_the_agent_gets_the_persons_words_on_the_new_card_and_not_the_colleagues(self):
        blake = self.joined("Blake")
        self.write(blake, "streams", "b1", no=1, title="Web shop", state="idle")
        note = self.fyi("blake", text="The token cache is broken")
        card_id = "note-" + note
        self.arrived(blake, note)
        self.team(blake, "takeandsend", status=403, card=card_id, text="Look at it", withNote=True)  # a command is not the person
        for _ in range(2):
            answer = self.press(blake, "takeandsend", card=card_id, under="b1", text="Look at the cache", clientId=PRESS)
        self.assertEqual((answer["label"], answer.get("again"), blake.card(card_id)["parent"], blake.card(card_id)["state"]), ("W1.1", True, "b1", "idle"))
        self.assertEqual([(item["reply"], item["status"], "passed" in item) for item in self.notes_of(blake, card_id)], [("Look at the cache", "answered", False)])
        shown = json.dumps(blake.call("GET", "/api/docs/streams")[1]) + json.dumps(blake.call("GET", "/api/docs/items")[1]) + json.dumps(blake.call("GET", "/api/docs/talk")[1])
        self.assertIn("Look at the cache", shown)
        self.assertNotIn("token cache", shown)  # what a session is shown
        self.until(lambda: blake.call("GET", "/api/ping")[1]["team"]["outbox"] == 0)
        self.assertIsNone(self.wait(note))  # the one who wrote hears nothing

    def test_with_the_tick_the_note_goes_along_once(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        card_id = "note-" + note
        self.arrived(blake, note)
        self.press(blake, "takeandsend", card=card_id, text="", withNote=True, clientId=PRESS)
        found = self.notes_of(blake, card_id)
        self.assertEqual([[one["text"] for one in item["passed"]] for item in found], [["Does the update work on your fork?"]])
        self.assertTrue(blake.card(card_id)["team"]["passedOn"])
        self.until(lambda: self.wait(note)["note"]["status"]["blake"]["taken"])
        # Another window had the same note open: its words do not go out with nothing said.
        answer = self.press(blake, "takeandsend", card=card_id, text="And hurry", withNote=True, clientId=PRESS[::-1])
        self.assertEqual((answer["there"], len(self.notes_of(blake, card_id))), (True, 1))

    def test_after_a_stop_between_the_card_and_the_words_the_press_does_the_rest(self):
        blake = self.joined("Blake")
        note = self.fyi("blake")
        self.arrived(blake, note)
        self.team(blake, "take", card="note-" + note)
        self.press(blake, "takeandsend", card="note-" + note, text="Go on", clientId=PRESS)
        self.assertEqual([item["reply"] for item in self.notes_of(blake, "note-" + note)], ["Go on"])
        # One that is over gets nothing more, and an empty press makes no card.
        other = self.fyi("blake")
        self.arrived(blake, other)
        self.press(blake, "takeandsend", status=400, card="note-" + other, text=" ", clientId=PRESS[::-1])
        self.assertEqual(blake.card("note-" + other)["state"], "incoming")
        self.team(blake, "done", card="note-" + other)
        self.press(blake, "takeandsend", status=409, card="note-" + other, text="Go on", clientId=PRESS[::-1])
        self.assertEqual((blake.card("note-" + other)["state"], self.notes_of(blake, "note-" + other)), ("done", []))

    def test_words_back_on_words_back_come_to_the_card_they_are_about(self):
        """Blake made an FYI a card and wrote back. Alice's card is finished: it comes back with his words, and she answers them there."""
        blake = self.joined("Blake")
        note = self.fyi("blake")
        self.arrived(blake, note)
        self.write(self.alice, "streams", "w12", op="update", state="done")
        self.team(blake, "take", card="note-" + note)
        self.team(blake, "reply", card="note-" + note, text="Which build?", clientId=PRESS)
        self.answered(note)
        self.assertEqual((self.wait(note)["blocks"], self.alice.card("w12")["state"]), ([{"t": "p", "v": "Which build?"}], "you"))
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="The one of today", seen=self.seen(note))
        item = lambda: self.docs(blake, "items").get("reply-" + note) or {}
        self.until(lambda: item().get("status") == "open")
        self.assertEqual((item()["stream"], item()["blocks"], set(blake.docs("streams")), set(self.alice.docs("streams"))), ("note-" + note, [{"t": "p", "v": "The one of today"}], {"note-" + note}, {"w12"}))
        self.assertEqual(self.alice.card("w12")["state"], "done")

    def test_a_note_of_a_team_the_board_has_left_becomes_a_card_all_the_same(self):
        blake = self.joined("Blake")
        note = self.fyi("blake")
        self.arrived(blake, note)
        self.team(blake, "leave")
        self.press(blake, "takeandsend", card="note-" + note, text="Keep it in mind", clientId=PRESS)
        self.assertEqual((blake.card("note-" + note)["state"], len(self.notes_of(blake, "note-" + note))), ("idle", 1))


class BusyFileTest(LinkCase):
    """The outbox is in use at the moment of the press. Windows is stood in for."""

    def test_the_one_who_asked_still_hears_that_the_note_was_taken(self):
        self.link.apply(self.note(4, "n1"))
        body = {"card": "note-n1", "text": "Look at it", "clientId": PRESS, "under": "w12"}
        with on_windows(), swaps_refused("outbox.json", lambda n: n == 1):
            answer = board_team.files_tried(lambda: self.link.take_and_send(body))
        self.assertEqual(([entry["path"] for entry in self.read("outbox.json")], answer["label"], self.store.get("streams", "note-n1")["data"]["state"]), (["/api/take"], "W12.1", "idle"))

    def test_a_card_that_cannot_be_written_leaves_the_note_as_it_was_and_tells_nobody(self):
        self.link.apply(self.note(4, "n1"))
        body = {"card": "note-n1", "under": "w12"}
        with mock.patch.object(self.store, "write", side_effect=Refused(503, "busy")), self.assertRaises(Refused):
            self.link.take(body)
        self.assertEqual((self.read("outbox.json"), self.store.get("streams", "note-n1")["data"]["state"], self.store.get("streams", "note-n1")["data"].get("parent")), ([], "incoming", None))
        self.link.take(body)
        self.assertEqual((len(self.read("outbox.json")), self.store.get("streams", "note-n1")["data"]["parent"]), (1, "w12"))


class OlderSenderTest(InboxCase):
    older = OlderBoardTest.older

    def test_a_sender_on_0591_gets_the_words_once_at_its_card(self):
        blake = self.older("Blake", "ba06b0e")
        self.assertEqual(blake.call("GET", "/api/ping")[1]["version"], "0.59.1")
        self.write(blake, "streams", "b1", no=1, title="Theirs", state="idle")
        for fyi in (True, False):
            with self.subTest(fyi=fyi):
                note = self.team(blake, "send", to=["alice"], text="Out now" if fyi else "Is it out?", card="b1", fyi=fyi)["note"]
                self.arrived(self.alice, note)
                self.team(self.alice, "done", card="note-" + note, text="Thank you", inbox=True, clientId=PRESS if fyi else PRESS[::-1])
                item = lambda: self.docs(blake, "items").get("reply-" + note) or {}
                self.until(lambda: item().get("status") == "open")
                self.assertEqual((item()["stream"], item()["blocks"], len(item()["replies"])), ("b1", [{"t": "p", "v": "Thank you"}], 1))
                self.assertEqual((list(blake.docs("streams")), self.alice.card("note-" + note)["state"]), (["b1"], "done"))


del BoxCase, LinkCase, NotesCase, OlderBoardTest, InboxCase  # else unittest finds them here once more


if __name__ == "__main__":
    unittest.main()
