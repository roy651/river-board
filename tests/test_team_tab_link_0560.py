"""Tests of the boards behind the team's tab of 0.56.0: a note sent from no card gets a small private card with the wait on it, the answer to
a finished card says which card that was, and what a board says of a card that is only followed. Two boards and a hub on loopback.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_tab_link_0560.py
"""

import unittest
from datetime import datetime, timedelta, timezone

from test_notes_clear_0550 import NotesCase
import board_digest
import mirror

LAB = {"id": "lab", "name": "Lab", "session": "beta"}


class AskCardTest(NotesCase):
    def asks(self, text="Which version runs on your fork?", status=200, **body):
        """(the note's id, the card made for it) of a note Alice sends from no card, once it reached everybody."""
        sent = self.team(self.alice, "send", status, to=["blake"], text=text, **dict({"track": True, "expects": "answer"}, **body))
        if sent["waits"]:
            self.until(lambda: not self.wait(sent["note"])["note"].get("onItsWay"))
        return sent["note"], sent["tracking"]

    def test_it_waits_as_any_card_and_ends_with_that_is_all(self):
        blake = self.joined("Blake")
        note, card_id = self.asks()
        card = self.alice.card(card_id)
        self.assertEqual((card_id, card["title"], card["state"], card["private"], card["team"]), ("ask-" + note, "Ask Blake: Which version runs on your fork?", "idle", True, {"noteId": note, "role": "asked"}))
        self.assertEqual((self.wait(note)["stream"], self.wait(note)["status"], self.shown(card_id)), (card_id, "waiting", "parked"))
        self.assertEqual(self.lines(card_id), ["Sent to Blake: Which version runs on your fork?"])
        self.assertEqual([key for key in self.docs(self.alice, "streams") if key.startswith("track-")], [])  # no blocked card that follows the note
        # The session it belongs to has nothing to do about it, and the phone page leaves it out: it names a colleague.
        self.assertIn("parked, waits on Blake", self.alice.cli("status").stdout)
        self.assertEqual(self.alice.cli("check").stdout.splitlines()[0], "No findings.")
        board = {name: [dict(data, id=key) for key, data in self.docs(self.alice, name).items()] for name in ("streams", "items", "meta", "talk")}
        self.assertEqual([one["id"] for one, _ in mirror.open_cards(board)], ["w12"])

        self.arrived(blake, note)
        self.team(blake, "done", card="note-" + note, text="0.55, since noon.")
        self.answered(note)
        self.assertEqual(self.shown(card_id), "you")
        self.team(self.alice, "done", card=card_id, item="reply-" + note, seen=self.seen(note))
        self.assertEqual((self.wait(note)["status"], self.alice.card(card_id)["state"]), ("closed", "done"))

    def test_it_stays_while_something_goes_on_there(self):
        blake = self.joined("Blake")
        note, card_id = self.asks()
        self.arrived(blake, note)
        self.team(blake, "reply", card="note-" + note, text="0.55")
        self.answered(note)
        # Written back to, it waits again.
        self.team(self.alice, "writeback", card=card_id, item="reply-" + note, text="And on the other one?", waits=True, seen=self.seen(note))
        self.assertEqual((self.alice.card(card_id)["state"], self.wait(note)["status"]), ("idle", "waiting"))
        # Stop waiting ends it, but not while the agent has something to do on it.
        self.write(self.alice, "items", "q1", stream=card_id, kind="question", askedBy="you", title="Look at it", reply="Look at it", status="answered", order=1)
        self.team(self.alice, "stopwaiting", card=card_id, item="reply-" + note)
        self.assertEqual((self.wait(note)["status"], self.alice.card(card_id)["state"]), ("closed", "idle"))

    def test_stop_waiting_ends_it_and_a_late_answer_links_to_it(self):
        blake = self.joined("Blake")
        note, card_id = self.asks()
        self.arrived(blake, note)
        self.team(self.alice, "stopwaiting", card=card_id, item="reply-" + note)
        self.assertEqual(self.alice.card(card_id)["state"], "done")
        self.team(blake, "reply", card="note-" + note, text="Sorry, 0.55.")
        self.until(lambda: "reply-" + note in self.docs(self.alice, "streams"))
        self.assertEqual(self.alice.card("reply-" + note)["team"], {"noteId": note, "role": "answers", "passedOn": None, "sentFrom": card_id})

    def test_a_note_from_a_finished_card_and_an_answer_to_one_say_which_it_was(self):
        blake = self.joined("Blake")
        self.write(self.alice, "streams", "w13", no=13, title="Release", state="done", owner="beta", area="Lab")
        note, card_id = self.asks(card="w13")
        card = self.alice.card(card_id)
        self.assertEqual((card["team"]["sentFrom"], card["owner"], card.get("parent"), card.get("area")), ("w13", "beta", None, None))
        self.assertEqual((self.lines("w13"), self.lines(card_id)), (["Sent to Blake: Which version runs on your fork?"],) * 2)
        # From a card that finishes before the answer comes.
        first = self.ask("blake")
        self.arrived(blake, first)
        self.write(self.alice, "streams", "w12", op="update", state="done")
        self.team(blake, "reply", card="note-" + first, text="Yes.")
        self.until(lambda: "reply-" + first in self.docs(self.alice, "streams"))
        self.assertEqual(self.alice.card("reply-" + first)["team"]["sentFrom"], "w12")

    def test_a_word_to_one_of_them_leaves_the_answer_of_the_other_unread(self):
        """Avery answered, Blake did not. Alice asks Blake again: Avery's answer still waits for her, and Blake's comes beside it."""
        avery, blake = self.joined("Avery"), self.joined("Blake")
        note = self.ask("avery", "blake")
        self.arrived(avery, note), self.arrived(blake, note)
        self.team(avery, "reply", card="note-" + note, text="Yes.")
        self.answered(note)
        # Also from a page that says that she saw it.
        again = self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Blake, are you there?", to=["blake"], waits=True, seen=self.seen(note))
        self.assertEqual((self.wait(note)["status"], [reply["text"] for reply in self.wait(note)["replies"]], again["left"]), ("open", ["Yes."], 1))
        self.arrived(blake, again["note"])
        self.team(blake, "reply", card="note-" + again["note"], text="Now I am.")
        self.assertEqual([reply["text"] for reply in self.answered(note, 2)["replies"]], ["Yes.", "Now I am."])
        # Written back to, Avery's is read, and Blake's stays.
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Thanks", to=["avery"], waits=False, seen=self.seen(note))
        self.assertEqual([reply["text"] for reply in self.wait(note)["replies"]], ["Now I am."])
        self.team(self.alice, "done", card="w12", item="reply-" + note, seen=self.seen(note))
        self.assertEqual(self.wait(note)["status"], "closed")

    def test_a_last_word_that_asks_nothing_ends_the_card(self):
        blake = self.joined("Blake")
        note, card_id = self.asks()
        self.arrived(blake, note)
        self.team(blake, "reply", card="note-" + note, text="0.55")
        self.answered(note)
        self.team(self.alice, "writeback", card=card_id, item="reply-" + note, text="Thanks", waits=False, seen=self.seen(note))
        self.assertEqual((self.wait(note)["status"], self.alice.card(card_id)["state"]), ("closed", "done"))

    def test_a_file_goes_along_with_the_words_the_person_passes_on(self):
        """The card's one box takes files for the agent also when a colleague's note goes along."""
        blake, files = self.joined("Blake"), [{"id": "f1", "name": "plan.txt", "type": "text/plain", "size": 3}]
        note = self.team(blake, "send", to=["alice"], text="Look at the plan")["note"]
        self.arrived(self.alice, note)
        self.team(self.alice, "take", card="note-" + note)
        self.team(self.alice, "passon", card="note-" + note, item="note-" + note, text="Compare it with mine", files=files + ["no file"], page=True, clientId="press-0123456789")
        [reply] = [item for item in self.docs(self.alice, "items").values() if item.get("passed")]
        line = self.docs(self.alice, "talk")["pass-press-0123456789"]
        self.assertEqual((reply["reply"], [one["text"] for one in reply["passed"]], reply["files"], line["files"]), ("Compare it with mine", ["Look at the plan"], files, files))

    def test_an_fyi_from_no_card_makes_none(self):
        self.joined("Blake")
        for body in ({"fyi": True}, {"fyi": True, "track": True}, {"expects": "read"}, {"expects": "read", "track": True}):  # the page, and board.py with each of its options
            sent = self.team(self.alice, "send", to=["blake"], text="The release is out.", **body)
            self.assertEqual((sent["tracking"], sent["waits"]), (None, None), body)
        self.assertEqual(set(self.docs(self.alice, "streams")), {"w12"})

    def test_the_same_press_makes_one_card(self):
        self.joined("Blake")
        press = "press-0123456789"
        first, again = (self.team(self.alice, "send", to=["blake"], text="Which version?", track=True, expects="answer", clientId=press) for _ in range(2))
        self.assertEqual((again.get("again"), again["tracking"], first["tracking"]), (True, "ask-" + press, "ask-" + press))
        self.assertEqual(set(self.docs(self.alice, "streams")), {"w12", "ask-" + press})

    def test_moved_to_a_board_or_under_a_card_it_is_a_card_like_any_other(self):
        self.joined("Blake")
        self.write(self.alice, "meta", "areas", areas=[LAB])
        note, card_id = self.asks()
        # Also to the board of the session that has it already: it leaves the team's tab.
        self.assertEqual(self.alice.call("POST", "/api/move-area", {"card": card_id, "session": "home"})[0], 200)
        card = self.alice.card(card_id)
        self.assertEqual((card["team"], card["private"], card["state"], self.wait(note)["status"]), (None, True, "idle", "waiting"))
        self.assertEqual(self.alice.call("POST", "/api/move-area", {"card": card_id, "session": "home"})[0], 409)
        note, card_id = self.asks()
        self.assertEqual(self.alice.call("POST", "/api/move-area", {"card": card_id, "area": "lab"})[0], 200)
        card = self.alice.card(card_id)
        self.assertEqual((card["team"], card["owner"], card["area"]), (None, "beta", "Lab"))
        note, card_id = self.asks()
        self.assertEqual(self.alice.call("POST", "/api/move-under", {"card": card_id, "parent": "w12"})[0], 200)
        self.assertEqual((self.alice.card(card_id)["team"], self.alice.card(card_id)["parent"]), (None, "w12"))
        # The phone page has it then, as any private card.
        board = {name: [dict(data, id=key) for key, data in self.docs(self.alice, name).items()] for name in ("streams", "items", "meta", "talk")}
        self.assertIn(card_id, [one["id"] for one, _ in mirror.open_cards(board)])

    def test_it_is_never_shared_and_leaving_the_team_ends_it(self):
        blake = self.joined("Blake")
        self.team(self.alice, "share", answer="all")
        self.until(lambda: [one["id"] for one in blake.call("GET", "/api/team/cards?member=alice")[1].get("cards", [])] == ["w12"])
        _, card_id = self.asks()
        self.write(self.alice, "streams", "w12", op="update", title="Web shop, renamed")
        self.until(lambda: [one["title"] for one in blake.call("GET", "/api/team/cards?member=alice")[1].get("cards", [])] == ["Web shop, renamed"])
        self.assertEqual(self.alice.cli("team", "leave").returncode, 0)
        self.until(lambda: self.alice.card(card_id)["state"] == "done")
        self.assertTrue(self.alice.card(card_id)["team"]["teamLeft"])


class FollowingTest(unittest.TestCase):
    def test_the_digest_does_not_call_a_followed_card_stalled(self):
        now = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)
        old = (now - timedelta(days=9)).isoformat()
        cards = [{"id": "track-card-alice-a1", "no": 1, "title": "Alice's W1", "state": "blocked", "blocked": "Tracking Alice's W1 (any change)", "updatedAt": old, "team": {"track": {"member": "alice", "card": "a1"}}},
                 {"id": "w2", "no": 2, "title": "Release", "state": "blocked", "blocked": "Waiting on W3", "updatedAt": old}]
        [line] = board_digest.stalled_entries(cards, now)
        self.assertIn("Waiting on W3", str(line))


if __name__ == "__main__":
    unittest.main()
