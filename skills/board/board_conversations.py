"""One conversation with teammates stays on one card (0.62.0).

A conversation is the notes and answers that belong together. Its id is that of its first note: `thread` on the team's server. Each board keeps the
conversation in the chat lines of the card that holds it. A line with words of one has
  conv     the conversation
  noteId   the note these words are, or the note they answer
  turn     its place in the conversation, 1 for the first note. By it the page knows who wrote last: two machines' clocks differ
  with     [{id, name}], the others who are in it by this line, without the person
  inTeam   the team it is in (TeamLink.team_key), since another team may have a member with the same id
  readBy   {member id: when}, on a line of the person's: who pressed Read on it
Lines from before have none of these. Their conversation is found by the ids of the card, the item and the line (`find`), and nothing is rewritten.
What waits for the person is the item reply-<conversation> on that card, as it was for the answers to a note."""

import board_notes
import board_waits

NOTE_CARD, SENT_LINE, REPLY_LINE = "note-", "sent-", "reply-"
ITEM = "reply-"  # + <conversation>: the item with the words the person has not read


class Conversations:
    """Where the conversations of this board are. `link` is its TeamLink, whose store's lock the callers hold."""

    def __init__(self, link):
        self.link = link

    @property
    def store(self):
        return self.link.store

    def card(self, card_id):
        return self.store.get("streams", card_id) if isinstance(card_id, str) else None

    def lines(self, conv, card_id=None):
        """The chat lines with words of this conversation, in the present team, in their order."""
        key = self.link.team_key()
        found = [doc for doc in self.store.docs["talk"].values() if doc["data"].get("conv") == conv and doc["data"].get("inTeam") == key and doc["data"].get("turn")
                 and (card_id is None or doc["data"].get("stream") == card_id)]
        return sorted(found, key=lambda doc: doc["data"]["turn"])

    def find(self, note_id):
        """(the conversation this note belongs to, the card that holds it), or None when no card here does: the note is unknown, or its card was deleted."""
        if not isinstance(note_id, str):
            return None
        key = self.link.team_key()
        named = [doc["data"] for doc in self.store.docs["talk"].values() if note_id in (doc["data"].get("noteId"), doc["data"].get("conv")) and doc["data"].get("inTeam") == key
                 and doc["data"].get("turn") and self.card(doc["data"].get("stream"))]
        if named:
            last = max(named, key=lambda line: line["turn"])
            return last["conv"], last["stream"]
        return self.find_older(note_id)

    def find_older(self, note_id):
        """The same for what a version before 0.62.0 wrote."""
        wait = self.link.wait_of(note_id)
        if wait is not None and self.card(wait["data"].get("stream")):
            return wait["id"][len(ITEM):], wait["data"]["stream"]
        if self.card(NOTE_CARD + note_id):
            return note_id, NOTE_CARD + note_id
        answers = self.store.get("items", ITEM + note_id)
        if answers is not None and self.card(answers["data"].get("stream")):
            return note_id, answers["data"]["stream"]
        sent = self.link.line_of_sent(note_id)
        return (note_id, sent["data"]["stream"]) if sent is not None and self.card(sent["data"].get("stream")) else None
