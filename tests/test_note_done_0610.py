"""Tests of a colleague's note that is closed without a reply (0.61.0): "Mark as done (without reply)" on a note that waits, what its sender sees, and the box that says
"Reply to" while it goes to the one who wrote. The page in headless Chrome, and real boards with a hub, one of them of 0.60.3.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_note_done_0610.py
"""

import json
import unittest

from test_fyi_notes_0601 import InboxPageTest
from test_layout_0380 import card
from test_notes_clear_0550 import NotesCase
from test_notes_older_0550 import OlderBoardTest
from test_notes_page_0550 import ALICE, CARA, wait
from test_one_box_0560 import BOB, BoxCase
from test_page_0430 import PageTest
import mirror

BOARD_0603 = "fd29561"
DONE, CLOSED = "Mark as done (without reply)", "Blake marked it as done, without a reply"


class NoteDonePageTest(BoxCase):
    HELPERS, fixture, small = InboxPageTest.HELPERS, InboxPageTest.fixture, PageTest.small

    def test_a_note_that_waits_is_closed_with_one_press_and_no_words(self):
        result = self.look(self.fixture(False), 'await open(id); const press = button(ask(), "' + DONE + '"); press.click(); press.click(); await wait(30); finish({ sent: sent() });')
        self.assertEqual(result["sent"], [["done", {"card": "note-n1", "seen": []}]])

    def test_words_in_the_box_are_not_lost(self):
        result = self.look(self.fixture(False), """
await open(id); type(box(id), "Half a thought"); button(ask(), \"""" + DONE + """\").click(); await wait(30); const result = { kept: [calls2.length, box(id).value, state.error] };
choose(id, "Claude"); button(ask(), \"""" + DONE + """\").click(); await wait(30); result.agent = [calls2.length, box(id).value]; finish(result);
""")
        self.assertEqual(result["kept"], [0, "Half a thought", "Your words in the box are not sent yet. Send them, or clear the box first."])
        self.assertEqual(result["agent"], [0, "Half a thought"])

    def test_the_box_says_reply_only_while_it_goes_to_the_one_who_wrote(self):
        for fyi in (True, False):
            with self.subTest(fyi=fyi):
                result = self.look(self.fixture(fyi), """
await open(id); const says = () => [go(id).textContent, ...look(id).slice(0, 3)], result = { first: says() };
choose(id, "Cara"); result.cara = says(); choose(id, "Everyone"); result.all = says(); choose(id, "Claude"); result.agent = says().slice(0, 3); choose(id, "Alice"); result.back = says();
type(box(id), "On my way"); key(box(id), "Enter"); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
                reply = ["Reply to", "Alice", "Reply to Alice", "Reply to Alice..."]
                self.assertEqual((result["first"], result["back"]), (reply, reply))
                self.assertEqual(result["cara"], ["Send to", "Cara", "Send to Cara", "Your note to Cara"])
                self.assertEqual((result["all"][0], result["agent"]), ("Send to", ["Send to", "Claude", "Send to Claude"]))
                self.assertEqual(result["sent"], [["done", {"card": "note-n1", "text": "On my way", "inbox": True, "to": ["alice"], "seen": []}]])

    def test_the_buttons_fit_a_narrow_window(self):
        result = self.small(self.fixture(False), self.HELPERS + 'await open(id); const at = byId("inboxdone-" + id).getBoundingClientRect(); finish({ inside: at.width > 0 && at.right <= innerWidth, wide: document.documentElement.scrollWidth - innerWidth });')
        self.assertEqual((result["inside"], result["wide"] <= 0), (True, True))

    def test_the_line_of_a_wait_tells_a_reply_from_a_done_without_one(self):
        done, many = {"done": True, "taken": True}, [{"id": "p" + str(n), "name": "P" + str(n)} for n in range(6)]
        waits = [wait("w1", BOB, CARA, signs={"bob": done}), wait("w2", ALICE, BOB, CARA, signs={"alice": {"answered": True}, "bob": done}), wait("w3", *many, signs={"p1": done, "p2": {"answered": True}})]
        result = self.look(self.board([card(name, n, "idle") for n, name in enumerate(("w1", "w2", "w3"), 1)], waits), 'finish({ lines: ["w1", "w2", "w3"].map(id => lines(id)[0]) });')
        self.assertEqual(result["lines"], ["Waits on Bob and Cara: no replies so far, Bob marked it as done without a reply.", "Alice replied, Bob marked it as done without a reply, Cara not yet.",
                                           "Waits on 6 people: 1 of 6 replied, 1 marked it as done without a reply."])

    def test_a_further_word_on_a_note_that_waits_asks_nothing(self):
        """Since 0.62.0 there is no choice for a further word: the conversation goes on, and the first note waits as before."""
        result = self.look(self.board([card("w1", 1, "idle")], [wait("w1", ALICE)]), """
await open("w1"); choose("w1", "Alice"); await wait(20); const result = { choice: !!bar("w1").querySelector(".waitchoice"), again: buttons(byId("head-w1")) }; type(box("w1"), "The file is in the shop"); go("w1").click(); await wait(30);
finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["choice"], [label for label in result["again"] if "again" in label]), (False, []))
        self.assertEqual(result["sent"], [["writeBack", {"card": "w1", "item": "reply-n-w1", "text": "The file is in the shop", "to": ["alice"], "seen": []}]])


class NoteDoneTest(NotesCase):
    def test_the_note_is_gone_here_and_its_sender_waits_no_more(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        waiting = lambda: mirror.wanted_docs(blake.board_dir / "data")[1]["teamNotes"]  # what the phone page counts
        in_digest = lambda: {entry["id"] for section in json.loads(blake.cli("digest", "--format", "json").stdout)["sections"] for entry in section["entries"]}
        self.assertEqual((waiting(), in_digest()), (1, {"note-" + note}))
        self.team(blake, "done", card="note-" + note)
        self.assertEqual((blake.card("note-" + note)["state"], blake.docs("items")["note-" + note]["data"]["status"]), ("done", "closed"))
        self.assertEqual((waiting(), in_digest()), (0, set()))
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual((self.wait(note)["title"], self.wait(note).get("blocks"), self.shown()), (CLOSED, None, "you"))
        self.team(self.alice, "done", card="w12", item="reply-" + note)  # Read
        self.assertEqual((self.wait(note)["status"], self.shown()), ("closed", "idle"))

    def test_with_several_receivers_it_ends_only_this_ones_part(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake", "cara")
        self.arrived(blake, note), self.arrived(cara, note)
        self.team(blake, "done", card="note-" + note)
        self.until(lambda: self.wait(note)["note"]["status"]["blake"]["done"])
        self.assertEqual((self.wait(note)["status"], self.shown(), cara.card("note-" + note)["state"]), ("waiting", "parked", "incoming"))
        self.team(cara, "done", card="note-" + note, text="It works.")
        self.assertEqual(self.answered(note)["title"], "New from Cara")

    def test_a_note_closed_after_a_further_word_ends_the_wait_and_says_that_both_were_read(self):
        blake = self.joined("Blake")
        first = self.ask("blake")
        self.arrived(blake, first)
        again = self.team(self.alice, "writeback", card="w12", item="reply-" + first, text="And on the phone?", seen=[], to=["blake"])["note"]
        self.assertEqual((self.wait(first)["status"], self.shown()), ("waiting", "parked"))
        self.until(lambda: "reply-" + first in blake.docs("items"))
        self.team(blake, "done", card="note-" + first, seen=[reply["id"] for reply in blake.docs("items")["reply-" + first]["data"]["replies"]])
        self.assertEqual((blake.card("note-" + first)["state"], {doc["data"]["status"] for doc in blake.docs("items").values()}), ("done", {"closed"}))
        self.until(lambda: self.wait(first)["status"] == "open")
        self.assertEqual(self.wait(first)["title"], CLOSED)
        self.until(lambda: list(self.docs(self.alice, "talk")["reply-" + again].get("readBy") or {}) == ["blake"])


class NoteDoneOlderTest(NotesCase):
    older = OlderBoardTest.older

    def test_a_board_of_0603_in_both_directions(self):
        blake = self.older("Blake", BOARD_0603)
        self.assertEqual(blake.call("GET", "/api/ping")[1]["version"], "0.60.3")
        self.write(blake, "streams", "b1", no=1, title="Theirs", state="idle")
        theirs = lambda note: blake.docs("items")["reply-" + note]["data"]
        note = self.team(blake, "send", to=["alice"], text="Is it out?", card="b1", expects="answer")["note"]
        self.arrived(self.alice, note)
        self.team(self.alice, "done", card="note-" + note)
        self.until(lambda: theirs(note)["status"] == "open")
        self.assertEqual((theirs(note)["title"], self.alice.card("note-" + note)["state"]), ("Alice is done, without an answer", "done"))
        note = self.ask("blake")
        self.arrived(blake, note)
        self.team(blake, "done", card="note-" + note)
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual(self.wait(note)["title"], CLOSED)


del InboxPageTest, PageTest, OlderBoardTest, NotesCase, BoxCase  # else unittest finds them here once more


if __name__ == "__main__":
    unittest.main()
