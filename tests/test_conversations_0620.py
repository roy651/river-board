"""Tests of 0.62.0, one conversation with a colleague stays on one card (board_conversations.py): the board's side alone, with a real store and
the hub's events as they come. Two real boards and a hub are in test_conversations_link_0620.py, the page in test_conversations_page_0620.py.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_conversations_0620.py
"""

import unittest

from test_windows_files_0491 import BOB, LinkCase
import board_close
import board_notes
import board_team


class TalkCase(LinkCase):
    """Alice's board with the card w12."""

    def set(self, collection, doc_id, **data):
        self.store.write([{"op": "set", "collection": collection, "doc_id": doc_id, "data": data}])

    def data(self, collection, doc_id):
        doc = self.store.get(collection, doc_id)
        return doc["data"] if doc else None

    def find(self, note_id):
        with self.store.lock:
            return self.link.talks.find(note_id)


class FindTest(TalkCase):
    def test_what_an_older_version_wrote_is_found_by_its_ids(self):
        self.assertIsNone(self.find("n1"))
        self.assertIsNone(self.find(None))
        # A note that was written back to twice: each of its notes is of the first one.
        wait = board_notes.new_wait("w12", "n1", [BOB], False, "Is it out?", "answer", "2026-12-20T14:00:00.000Z")
        wait["note"]["ids"] += ["n2", "n3"]
        self.set("items", "reply-n1", **wait)
        self.assertEqual([self.find(note) for note in ("n1", "n2", "n3")], [("n1", "w12")] * 3)
        # A note that came, an FYI that went out, and an answer to one.
        self.handle(self.note(1, "n4"))
        self.set("talk", "sent-n5", stream="w12", who="you", kind="note", text="Sent to Bob (FYI): Live", at="2026-12-20T14:00:00.000Z")
        self.set("talk", "reply-n6", stream="note-n4", who="you", kind="reply", text="Thanks", at="2026-12-20T14:00:00.000Z")
        self.assertEqual([self.find(note) for note in ("n4", "n5", "n6")], [("n4", "note-n4"), ("n5", "w12"), ("n6", "note-n4")])

    def test_a_deleted_card_holds_nothing(self):
        self.set("talk", "sent-n5", stream="w12", who="you", kind="note", text="Sent to Bob (FYI): Live", at="2026-12-20T14:00:00.000Z")
        self.handle(self.note(1, "n4"))
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": card} for card in ("w12", "note-n4")])
        self.assertEqual([self.find("n5"), self.find("n4")], [None, None])

    def test_lines_of_a_conversation_name_its_card_and_only_in_their_team(self):
        words = dict(who="team", kind="note", text="Hello", at="2026-12-20T14:00:00.000Z", conv="n1", inTeam=self.link.talks.key())
        self.set("streams", "w13", no=13, title="Shop", state="idle")
        self.set("talk", "l1", stream="w12", noteId="n1", turn=1, **words)
        self.set("talk", "l2", stream="w13", noteId="n2", turn=2, **words)
        self.set("talk", "l3", stream="w12", noteId="n7", turn=1, **dict(words, conv="n7", inTeam="other"))
        self.assertEqual([self.find("n1"), self.find("n2"), self.find("n7")], [("n1", "w13"), ("n1", "w13"), None])


ALICE, CARA, DAN = {"id": "alice", "name": "Alice"}, {"id": "cara", "name": "Cara"}, {"id": "dan", "name": "Dan"}
AT = "2026-12-20T14:10:00Z"


class ExactCase(TalkCase):
    """Alice's board on a team with Bob, Cara and Dan."""

    def setUp(self):
        super().setUp()
        self.team(BOB, CARA, DAN)
        self.seq = 10

    def team(self, *people):
        self.link.cache["members"] = [ALICE, *people]
        self.link.names.update({one["id"]: one["name"] for one in people})

    def came(self, note_id, text, by=BOB, to=(ALICE,), at=AT, **more):
        """A note that arrives, and the card that has its words."""
        self.seq += 1
        self.handle({"type": "note", "seq": self.seq, "note": dict({"id": note_id, "from": by, "to": list(to), "text": text, "fyi": False, "at": at}, **more)})
        return self.find(note_id)[1]

    def replied(self, note_id, text, by=BOB, everybody=False):
        self.seq += 1
        self.handle({"type": "reply", "seq": self.seq, "noteId": note_id, "fyi": False, "from": by, "text": text, "at": AT, "all": everybody})

    def out(self):
        """What went into the outbox since the last look: (the path, whom it goes to, its first words)."""
        found = self.read("outbox.json") if (self.board_dir / "outbox.json").exists() else []
        self.write("outbox.json", [])
        return [(entry["path"], entry["body"].get("to") or ("everybody" if entry["body"].get("all") else "writer" if entry["body"].get("text") else None), (entry["body"].get("text") or "").split("\n\n")[-1]) for entry in found]

    def line(self, text):
        return next(doc["data"] for doc in self.store.docs["talk"].values() if doc["data"].get("text") == text)

    def unread(self, item_id):
        item = self.data("items", item_id)
        return [reply["text"] for reply in board_notes.replies_of(item)] if item else []


class ExactlyThoseTest(ExactCase):
    """Words go to the people whose names stand on the button at the press: no one more, and no one else."""

    def made_from_a_later_word(self):
        """Bob wrote to Alice, Cara and Dan. Alice deleted her card. A word of his to Alice and Cara made her a new one, and then he wrote to all."""
        self.came("n1", "All four", to=(ALICE, CARA, DAN))
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "note-n1"}])
        card = self.came("n2", "Only us three", to=(ALICE, CARA), fyi=True, thread="n1")
        self.assertEqual((card, self.came("n3", "All again", to=(ALICE, CARA, DAN), fyi=True, thread="n1")), ("note-n2", card))
        self.assertEqual(set(self.link.talks.people("n1", card)), {"bob", "cara", "dan"})
        return card

    def test_the_names_of_the_button_and_nobody_the_conversation_has_beside_them(self):
        card = self.made_from_a_later_word()
        self.link.reply({"card": card, "text": "To two", "to": ["bob", "cara"]})
        self.link.reply({"card": card, "text": "From an older page", "all": True})  # it showed the people of the note
        self.link.done({"card": card, "text": "In the inbox", "inbox": True, "to": ["bob", "cara"], "seen": self.shown("reply-n1")})
        self.assertEqual([(to, text) for _, to, text in self.out() if text], [(["bob", "cara"], "To two"), (["bob", "cara"], "From an older page"), (["bob", "cara"], "In the inbox")])
        self.assertEqual(self.data("streams", card)["state"], "done")

    def shown(self, item_id):
        return [reply["id"] for reply in board_notes.replies_of(self.data("items", item_id))]

    def test_somebody_who_is_gone_or_is_no_part_of_it_stops_the_words(self):
        card = self.came("n1", "All four", to=(ALICE, CARA, DAN))
        self.link.take({"card": card})
        self.out()
        self.team(BOB, CARA)  # Dan left, and the page does not know it yet
        for act in (lambda to: self.link.reply({"card": card, "text": "Hello", "to": to}), lambda to: self.link.writeback({"card": card, "item": "reply-n1", "text": "Hello", "to": to})):
            with self.assertRaises(board_team.Changed) as refused:
                act(["bob", "cara", "dan"])
            self.assertEqual((str(refused.exception), refused.exception.changed), ("Not sent: Dan is not on the team any more. Your words are kept. Choose who gets them.", ["Dan"]))
            with self.assertRaises(board_team.Changed) as refused:
                act(["bob", "eve"])
            self.assertEqual(refused.exception.changed, ["eve"])
        self.assertEqual((self.out(), [doc for doc in self.store.docs["talk"].values() if doc["data"]["text"] == "Hello"]), ([], []))
        self.link.reply({"card": card, "text": "Hello", "to": ["bob", "cara"]})  # those who are there: the note's own reply to all
        self.assertEqual(self.out(), [("/api/reply", "everybody", "Hello")])

    def test_a_group_never_goes_by_default(self):
        card = self.came("n1", "All four", to=(ALICE, CARA, DAN))
        self.assertRaises(board_team.Refused, self.link.writeback, {"card": card, "item": "reply-n1", "text": "Hello"})

    def test_a_line_knows_whom_the_word_went_to(self):
        self.came("n1", "All four", to=(ALICE, CARA, DAN))
        self.replied("n1", "To all of you", CARA, everybody=True)
        self.came("n2", "Between us", thread="n1", fyi=True)
        self.came("n3", "To you and Dan", to=(ALICE, DAN), thread="n1", fyi=True)
        said = {text: [one["id"] for one in self.line(text)["with"]] for text in ("All four", "To all of you", "Between us", "To you and Dan")}
        self.assertEqual({text: sorted(ids) for text, ids in said.items()}, {"All four": ["cara", "dan"], "To all of you": ["bob", "dan"], "Between us": [], "To you and Dan": ["dan"]})
        # An answer to a note of the person's that went to two: to her alone, and to both.
        note = self.link.send({"card": "w12", "to": ["bob", "cara"], "text": "Ready?"})["note"]
        self.replied(note, "I am", BOB)
        self.replied(note, "Me too", CARA, everybody=True)
        self.assertEqual([[one["id"] for one in self.line(text)["with"]] for text in ("I am", "Me too")], [[], ["bob"]])


class ReadTest(ExactCase):
    def test_one_sign_marks_one_answer_the_oldest(self):
        card = self.came("n1", "Ready?")
        self.link.take({"card": card})
        for text in ("First answer", "Second answer"):
            self.link.reply({"card": card, "text": text, "to": ["bob"]})
        self.out()
        self.handle({"type": "ended", "seq": 30, "noteId": "n1", "from": BOB, "at": AT})
        self.assertEqual([self.line(text).get("readBy") for text in ("First answer", "Second answer")], [{"bob": AT}, None])

    def test_a_page_that_says_nothing_of_a_further_word_has_not_shown_it(self):
        for text in (None, "Fine by me"):
            with self.subTest(text):
                name = "n" + str(len(str(text)))
                card = self.came(name, "Please do it")
                self.came(name + "x", "Stop, do not do it", thread=name, fyi=True)
                self.out()
                self.assertEqual(self.link.done({"card": card, **({"text": text, "inbox": True, "to": ["bob"]} if text else {})})["left"], 1)
                self.assertEqual((self.data("streams", card)["state"], self.unread("reply-" + name)), ("incoming", ["Stop, do not do it"]))
                self.assertEqual([path for path, _, _ in self.out()], ["/api/done"])  # of the first note alone
                self.link.done({"card": card, "seen": [reply["id"] for reply in self.data("items", "reply-" + name)["replies"]]})
                self.assertEqual((self.data("streams", card)["state"], self.unread("reply-" + name)), ("done", []))

    def test_two_words_of_one_second_are_passed_on_one_by_one(self):
        card = self.came("n1", "The note")
        self.came("n2", "The second word", thread="n1", fyi=True)
        self.link.take({"card": card})
        self.link.pass_on({"card": card, "item": card, "text": ""})
        self.assertEqual([[one["text"] for one in doc["data"]["passed"]] for doc in self.store.docs["items"].values() if doc["data"].get("passed")], [["The note"]])
        self.assertEqual((self.line("The second word")["passedOn"], self.unread("reply-n1")), (None, ["The second word"]))

    def test_a_note_finished_with_other_words_unread_stays_with_the_person(self):
        card = self.came("n1", "The note")
        self.link.take({"card": card})
        other = self.came("n5", "Another matter")
        self.link.talks.add({"card": other, "to": card})
        self.link.done({"card": card, "text": "Finished", "tell": True, "to": ["bob"], "seen": []})
        self.assertEqual((self.data("streams", card)["state"], self.unread("reply-n5")), ("you", ["Another matter"]))
        self.link.done({"card": card, "item": "reply-n5", "seen": [reply["id"] for reply in self.data("items", "reply-n5")["replies"]]})
        self.assertEqual(self.data("streams", card)["state"], "done")


class UndoTest(ExactCase):
    def added(self):
        self.set("streams", "w7", no=7, title="Price list", state="idle")
        self.link.talks.add({"card": self.came("n1", "The note"), "to": "w7"})

    def test_after_the_card_was_closed_the_note_stays_and_so_does_a_new_word(self):
        self.added()
        asked = board_close.close(self.store, {"card": "w7"})
        board_close.close(self.store, {"card": "w7", "sure": asked["sure"]})
        self.came("n2", "NEW WORD", thread="n1", fyi=True)
        self.assertEqual((self.data("streams", "w7")["state"], self.unread("reply-n1"), "undo" in self.data("items", "reply-n1")), ("you", ["NEW WORD"], False))
        self.assertRaises(board_team.Refused, self.link.talks.take_back, {"card": "w7", "item": "reply-n1"})

    def test_undo_on_a_card_that_came_back_puts_the_card_back_too(self):
        self.added()
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w7", "data": {"state": "done"}}])
        self.came("n2", "NEW WORD", thread="n1", fyi=True)
        self.link.talks.take_back({"card": "w7", "item": "reply-n1"})
        self.assertEqual((self.data("streams", "w7")["state"], self.data("streams", "note-n1")["state"], self.unread("reply-n1"), self.data("items", "note-n1")["status"]), ("done", "incoming", ["NEW WORD"], "open"))


if __name__ == "__main__":
    unittest.main()
