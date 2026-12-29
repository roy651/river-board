"""Tests of a draft that is the answer to a colleague's note (0.60.3): on a card made from the note, an ask of the agent with a `note` block for the colleague alone
goes out as the answer to that note, once, and the card goes on. The page in headless Chrome, and real boards with a hub, one of them of 0.59.1.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_draft_answers_0603.py
"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_hub
import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card
from test_notes_clear_0550 import NotesCase
from test_notes_older_0550 import OlderBoardTest
from test_page_0430 import team_note
from test_windows_files_0491 import LinkCase
from board_cards import Refused

DRAFT = "It works on my fork."


class DraftCase(NotesCase):
    def setUp(self):
        super().setUp()
        self.blake = self.joined("Blake")

    def taken(self, fyi=False, member=None, to=("blake",)):
        """A note of Alice's that is a card of Blake's now: (its id, the card's)."""
        member = member or self.blake
        note = self.team(self.alice, "send", to=list(to), text="Does it work?", card="w12", **({"fyi": True} if fyi else {"expects": "answer"}))["note"]
        self.arrived(member, note)
        self.team(member, "take", card="note-" + note)
        self.until(lambda: self.outbox(member) == 0)  # the sender is told of the take first
        return note, "note-" + note

    def draft(self, card_id, item_id="ask", member=None, **data):
        """The agent's ask with a draft, which makes the card the person's."""
        member = member or self.blake
        self.write(member, "items", item_id, **dict({"stream": card_id, "kind": "action", "askedBy": "claude", "title": "Tell Alice", "status": "open", "to": "alice", "blocks": [{"t": "note", "v": DRAFT}]}, **data))
        self.write(member, "streams", card_id, op="update", state="you")

    def press(self, item_id="ask", status=200, member=None, **body):
        member = member or self.blake
        key = member.call("GET", "/api/team")[1]["link"]["key"]
        return self.team(member, "send-item", status=status, **dict({"inTeam": key, "item": item_id, "how": "board", "to": ["alice"], "text": DRAFT, "waits": True, "answer": True}, **body))

    def item(self, item_id="ask", member=None):
        return self.docs(member or self.blake, "items").get(item_id)

    def outbox(self, member):
        return member.call("GET", "/api/ping")[1]["team"]["outbox"]


class ServerTest(DraftCase):
    def test_it_stands_at_the_senders_note_and_ends_the_wait(self):
        for fyi in (False, True):
            with self.subTest(fyi=fyi):
                note, card_id = self.taken(fyi)
                self.draft(card_id, "ask-" + note)
                sent = self.press("ask-" + note)["sent"]
                self.assertEqual((sent["to"], sent["by"], sent["answers"], "waits" in sent), ("Alice", "board", True, False))
                self.until(lambda: (self.wait(note) or {}).get("status") == "open")
                wait = self.wait(note)
                self.assertEqual((wait["stream"], wait["blocks"], len(wait["replies"])), ("w12", [{"t": "p", "v": DRAFT}], 1))
                # Nobody waits for the other, no second card came, and Blake's card goes on.
                self.assertEqual([key for key in self.docs(self.alice, "streams") if key != "w12"], [])
                self.assertEqual([key for key, one in self.docs(self.blake, "items").items() if one["status"] == "waiting"], [])
                self.assertEqual((self.blake.card(card_id)["state"], self.item("ask-" + note)["status"]), ("idle", "closed"))
                # The words stand once in the card's chat.
                lines = [line for line in self.docs(self.blake, "talk").values() if line["stream"] == card_id and line.get("text", "").endswith(DRAFT)]
                self.assertEqual([(line["who"], line["kind"], line["to"]) for line in lines], [("you", "reply", "Alice")])
                self.team(self.alice, "done", card="w12", item="reply-" + note)

    def test_once_also_after_a_lost_answer(self):
        note, card_id = self.taken()
        self.draft(card_id)
        self.hub.stop()
        first = self.press()
        again = self.press()
        self.assertEqual((again["again"], again["sent"]), (True, first["sent"]))
        self.assertTrue(self.press(answer=False)["again"])  # and not as a new note either
        self.hub.restart()
        self.until(lambda: self.wait(note)["status"] == "open" and self.outbox(self.blake) == 0, 30)
        self.assertEqual((len(self.wait(note)["replies"]), list(self.docs(self.alice, "streams"))), (1, ["w12"]))

    def test_as_a_new_note_it_does_what_it_did(self):
        note, card_id = self.taken()
        self.draft(card_id)
        sent = self.press(answer=False)["sent"]
        self.assertEqual((sent["waits"], "answers" in sent), (True, False))
        self.arrived(self.alice, sent["noteId"])
        self.assertEqual((self.wait(note)["status"], self.item("reply-" + sent["noteId"])["stream"]), ("waiting", card_id))

    def test_what_is_no_answer_is_refused_and_nothing_goes_out(self):
        self.joined("Cara")
        self.until(lambda: len(self.blake.call("GET", "/api/team")[1]["members"]) == 3)
        note, card_id = self.taken()
        self.draft(card_id)
        for to in (["alice", "cara"], ["cara"], "all"):
            self.press(status=409, to=to)
        self.write(self.blake, "streams", "b1", no=1, title="Theirs", state="idle")
        self.draft("b1", "own")
        self.press("own", status=409)  # a card made from no note
        # The sender has heard that it is done, and the card was opened again: its next draft is a new note.
        self.team(self.blake, "done", card=card_id, text="Done")
        self.write(self.blake, "streams", card_id, op="update", state="idle")
        self.draft(card_id, "late")
        self.assertIn("closed by now", self.press("late", status=409)["error"])
        self.assertEqual((self.item()["status"], self.item("late")["status"], self.item("own")["status"]), ("open",) * 3)
        self.assertEqual(self.press("late", answer=False)["sent"]["to"], "Alice")

    def test_a_secret_is_held_until_the_person_says_so(self):
        note, card_id = self.taken()
        self.draft(card_id)
        text = "The password is password=Tr0ub4dor-and-3-horses"
        held = self.press(status=409, text=text)
        self.assertTrue(held["held"], held)
        self.assertEqual((self.item()["status"], self.outbox(self.blake)), ("open", 0))
        self.press(text=text, sendAnyway=held["held"])
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual(self.wait(note)["blocks"], [{"t": "p", "v": text}])

    def test_i_send_it_myself_sends_nothing(self):
        note, card_id = self.taken()
        self.draft(card_id)
        self.assertEqual(self.press(how="self")["sent"]["by"], "self")
        self.assertEqual((self.outbox(self.blake), self.wait(note)["status"], self.item()["status"]), (0, "waiting", "closed"))

    def test_an_answer_the_hub_refuses_opens_the_ask_again(self):
        note, card_id = self.taken()
        self.draft(card_id)
        for path in self.hub.data.rglob(note + ".json"):
            path.unlink()
        self.hub.stop()
        self.press()
        self.hub.restart()
        self.until(lambda: self.item()["status"] == "open", 30)
        self.assertEqual((self.item()["sentNotes"], self.item()["sent"]), ([], None))
        self.assertTrue([line for line in self.docs(self.blake, "talk").values() if line["stream"] == card_id and str(line.get("text")).startswith("Not delivered: ")])

    older = OlderBoardTest.older

    def test_an_older_board_and_an_older_hub_get_it_at_the_note(self):
        dora = self.older("Dora", "ba06b0e")
        self.assertEqual(dora.call("GET", "/api/ping")[1]["version"], "0.59.1")
        self.write(dora, "streams", "d1", no=1, title="Theirs", state="idle")
        self.until(lambda: len(self.blake.call("GET", "/api/team")[1]["members"]) == 3)
        for fyi in (False, True):
            with self.subTest(fyi=fyi):
                note = self.team(dora, "send", to=["blake"], text="Does it work?", card="d1", **({"fyi": True} if fyi else {"expects": "answer"}))["note"]
                self.arrived(self.blake, note)
                self.team(self.blake, "take", card="note-" + note)
                self.draft("note-" + note, "ask-" + note, to="dora")
                self.press("ask-" + note, to=["dora"])
                item = lambda: self.docs(dora, "items").get("reply-" + note) or {}
                self.until(lambda: item().get("status") == "open")
                self.assertEqual((item()["stream"], item()["blocks"], list(dora.docs("streams"))), ("d1", [{"t": "p", "v": DRAFT}], ["d1"]))


class OlderHubTest(DraftCase):
    def setUp(self):
        found = subprocess.run(["git", "-C", str(test_hub.HUB.parent), "archive", "ba06b0e", "."], capture_output=True, check=True).stdout
        folder = Path(tempfile.mkdtemp(prefix="older-hub-"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(folder)]))
        subprocess.run(["tar", "-x", "-C", str(folder)], input=found, check=True)
        older = mock.patch.object(test_hub, "HUB", folder / "river_hub.py")
        older.start()
        self.addCleanup(older.stop)
        super().setUp()

    def test_a_hub_of_0591_takes_it_as_the_answer(self):
        for fyi in (False, True):
            note, card_id = self.taken(fyi)
            self.draft(card_id, "ask-" + note)
            self.press("ask-" + note)
            self.until(lambda: (self.wait(note) or {}).get("status") == "open")
            self.assertEqual((self.wait(note)["blocks"], list(self.docs(self.alice, "streams"))), ([{"t": "p", "v": DRAFT}], ["w12"]))


class BusyStoreTest(LinkCase):
    def test_a_card_that_cannot_be_written_sends_nothing(self):
        """The outbox comes first: what stayed there would go out beside the answer of the next press."""
        self.link.apply(self.note(4, "n1"))
        self.link.take({"card": "note-n1"})
        before = self.read("outbox.json")
        with mock.patch.object(self.store, "write", side_effect=Refused(503, "busy")), self.assertRaises(Refused):
            self.link.reply({"card": "note-n1", "text": DRAFT}, lambda note_id, at: [])
        self.assertEqual(self.read("outbox.json"), before)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team, board = test_team3_page.PageChromeTest.team, test_page_0430.PageTest.board

    LOOK = """
const sends = []; window.board.team.sendItem = async (body) => { sends.push(body); return { sent: { at: "2026-12-22T14:42:00Z", to: "Alice", by: body.how, ...(body.answer ? { answers: true } : { waits: body.waits }) }, open: false }; };
const box = (id) => byId("note-" + id).closest(".teamform"), look = (id) => { const line = box(id).querySelector(".answerline"); return [line ? line.textContent : null, !!box(id).querySelector(".waitchoice")]; };
const tick = (id) => byId("noteasnew-" + id), open = async (id) => { (byId("row-" + id) || byId("head-" + id)).click(); await wait(50); if (byId("tab-needs-" + id)) byId("tab-needs-" + id).click(); await wait(30); };
"""
    ANSWER, NEW = ["Your answer to Alice's note Send as a new note", False], ["A new note to Alice Send as a new note", True]

    def held(self, id, stream, **more):
        return dict({"id": id, "stream": stream, "kind": "action", "askedBy": "claude", "title": "Tell Alice", "status": "open", "order": 2, "n": 2, "to": "alice", "blocks": [{"t": "note", "v": DRAFT}]}, **more)

    def note_card(self, state="idle", **team):
        note, first = team_note("note-n1", state, **team)
        return note, first

    def test_the_line_says_that_it_is_the_answer_and_one_tick_makes_it_a_new_note(self):
        note, first = self.note_card()
        for view in ("", "setView('split'); await wait(30);"):
            result = self.probe(self.board([note], [first, self.held("q", "note-n1", expects="answer")]), self.LOOK + view + """
await open("note-n1"); const out = { first: look("q"), left: box("q").firstElementChild.className }; tick("q").focus(); tick("q").click(); await wait(30); out.asNew = look("q"); out.focus = document.activeElement.id;
keepDrafts(); delete drafts.q; readDrafts(); render(); out.reload = look("q"); tick("q").click(); await wait(30); out.back = look("q");
sendTo("draft-q", "Cara"); out.cara = look("q"); sendTo("draft-q", "Alice", "Cara"); out.two = look("q"); sendTo("draft-q", "Everyone"); out.all = look("q"); sendTo("draft-q", "Alice"); out.again = look("q");
type(byId("note-q"), "In my words"); byId("noteboard-q").click(); await wait(50); out.said = byId("movedText").textContent; finish(Object.assign(out, { sends }));""")
            self.assertEqual((result["first"], result["asNew"], result["focus"], result["reload"], result["back"], result["again"]), (self.ANSWER, self.NEW, "noteasnew-q", self.NEW, self.ANSWER, self.ANSWER))
            self.assertIn("answerline", result["left"])  # above the box
            self.assertEqual((result["cara"], result["two"], result["all"]), ([None, True],) * 3)
            self.assertEqual([(one["to"], one["text"], one.get("answer")) for one in result["sends"]], [(["alice"], "In my words", True)])
            self.assertRegex(result["said"], r"^Sent to Alice at \d\d:42, as your answer to their note\.$")

    def test_a_draft_that_wants_an_answer_says_that_it_does_not_wait(self):
        note, first = self.note_card()
        drafts = [self.held("a", "note-n1", expects="answer"), self.held("d", "note-n1", expects="done", n=3), self.held("p", "note-n1", n=4), self.held("f", "note-n1", fyi=True, n=5)]
        result = self.probe(self.board([note], [first] + drafts), self.LOOK + """
await open("note-n1"); const says = (id) => box(id).textContent.includes("It does not wait for an answer. Send it as a new note to wait."), out = { first: ["a", "d", "p", "f"].map(says) };
tick("a").click(); await wait(30); out.asNew = says("a"); tick("a").click(); await wait(30); byId("noteboard-a").click(); await wait(50); finish(Object.assign(out, { sends }));""")
        self.assertEqual((result["first"], result["asNew"], result["sends"][0]["answer"]), ([True, True, False, False], False, True))

    def test_a_new_note_goes_out_as_before(self):
        note, first = self.note_card()
        result = self.probe(self.board([note], [first, self.held("q", "note-n1")]), self.LOOK + """
await open("note-n1"); tick("q").click(); await wait(30); byId("fyi-q").click(); byId("noteboard-q").click(); await wait(50); finish({ sends });""")
        self.assertEqual([(one["to"], one["waits"], "answer" in one) for one in result["sends"]], [(["alice"], False, False)])

    def test_where_it_is_no_answer(self):
        """A card of the person's own, one whose note was closed, one of a team that was left, and a draft for somebody else."""
        cases = {"plain": (card("note-n1", 1, "idle"), {}), "closed": (self.note_card(doneSent=True)[0], {}), "left": (self.note_card(teamLeft=True)[0], {}), "other": (self.note_card()[0], {"to": "cara"}), "both": (self.note_card()[0], {"to": ["alice", "cara"]})}
        for name, (note, more) in cases.items():
            with self.subTest(name):
                result = self.probe(self.board([note], [self.held("q", "note-n1", **more)]), self.LOOK + 'await open("note-n1"); byId("noteboard-q").click(); await wait(50); finish({ look: look("q"), sends });')
                self.assertEqual((result["look"][0], ["answer" in one for one in result["sends"]]), (None, [False]))

    def test_send_anyway_and_another_draft(self):
        note, first = self.note_card()
        result = self.probe(self.board([note], [first, self.held("q", "note-n1")]), self.LOOK + """
await open("note-n1"); const real = window.board.team.sendItem; window.board.team.sendItem = async (body) => { sends.push(body); window.board.team.sendItem = real; throw Object.assign(new Error("Not sent: the text looks like it holds a password"), { held: ["k1"] }); };
byId("noteboard-q").click(); await wait(50); const out = { held: look("q") }; button(box("q"), "Send anyway").click(); await wait(50); out.sends = sends.map(s => [s.answer, s.sendAnyway || null]);
Object.assign(state.items.find(i => i.id === "q"), { status: "open" }); render(); await open("note-n1"); await open("note-n1"); if (!tick("q")) await open("note-n1"); tick("q").click(); await wait(30); out.asNew = look("q");
Object.assign(state.items.find(i => i.id === "q"), { blocks: [{ t: "note", v: "Other words" }] }); render(); out.changed = look("q"); finish(out);""")
        self.assertEqual((result["held"], result["sends"]), (self.ANSWER, [[True, None], [True, ["k1"]]]))
        self.assertEqual((result["asNew"], result["changed"]), (self.NEW, self.ANSWER))  # what was chosen for the older draft does not hold


del DraftCase, LinkCase, NotesCase, OlderBoardTest  # else unittest finds them here once more


if __name__ == "__main__":
    unittest.main()
