"""Tests of 0.62.0, one conversation with a colleague stays on one card (board_conversations.py): the board's side alone, with a real store and
the hub's events as they come. Two real boards and a hub are in test_conversations_link_0620.py, the page in test_conversations_page_0620.py.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_conversations_0620.py
"""

import unittest

from test_windows_files_0491 import BOB, LinkCase
import board_notes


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


if __name__ == "__main__":
    unittest.main()
