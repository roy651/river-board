"""One conversation with teammates stays on one card (0.62.0).

A conversation is the notes and answers that belong together. Its id is that of its first note: `thread` on the team's server. Each board keeps the
conversation in the chat lines of the card that holds it. A line with words of one has
  conv     the conversation
  noteId   the note these words are, or the note they answer
  turn     its place in the conversation, 1 for the first note. By it the page knows who wrote last: two machines' clocks differ
  with     [{id, name}], the others who are in it by this line, without the person
  inTeam   the membership it is of (`key`): another team may have a member with the same id, and to leave a team ends its conversations
  readBy   {member id: when}, on a line of the person's: who pressed Read on it
Lines from before have none of these. Their conversation is found by the ids of the card, the item and the line (`find`), and nothing is rewritten.
What waits for the person is the item reply-<conversation> on that card, as it was for the answers to a note. On a card to which the person added a note from the
inbox (`add`) it also has `received`, what the note's own card knew of it, and `undo`, that card as it was, until the person did something with the note."""

import board_items
import board_notes
import board_team
import board_waits
from board_cards import Refused, is_on_ice, label_of

NOTE_CARD, SENT_LINE, REPLY_LINE = "note-", "sent-", "reply-"
ITEM = "reply-"  # + <conversation>: the item with the words the person has not read
ADDED = "added-"  # + <conversation>: the line that says the person added a note to the card
TEXT_MAX = 20000
LEFT = "reply-left-"  # board_team.end_wait: the board's own words on a team that was left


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
        key = self.key()
        found = [doc for doc in self.store.docs["talk"].values() if doc["data"].get("conv") == conv and doc["data"].get("inTeam") == key and doc["data"].get("turn")
                 and (card_id is None or doc["data"].get("stream") == card_id)]
        return sorted(found, key=lambda doc: doc["data"]["turn"])

    def find(self, note_id):
        """(the conversation this note belongs to, the card that holds it), or None when no card here does: the note is unknown, or its card was deleted."""
        if not isinstance(note_id, str):
            return None
        key = self.key()
        named = [doc["data"] for doc in self.store.docs["talk"].values() if note_id in (doc["data"].get("noteId"), doc["data"].get("conv")) and doc["data"].get("inTeam") == key
                 and doc["data"].get("turn") and self.card(doc["data"].get("stream"))]
        if named:
            last = max(named, key=lambda line: line["turn"])
            return last["conv"], last["stream"]
        return self.find_older(note_id)

    def of(self, note_id):
        """The conversation of this note, also when no card holds it any more."""
        found = self.find(note_id)
        return found[0] if found else next((doc["data"]["conv"] for doc in self.store.docs["talk"].values() if doc["data"].get("noteId") == note_id and doc["data"].get("turn") and doc["data"].get("inTeam") == self.key()), note_id)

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

    # Who and what a conversation is.

    def key(self):
        """The team and the person's id in it, which the server gives nobody again, also when they come back. The page puts it together the same way (talksOf)."""
        return self.link.team_key() + ":" + str(self.me())

    def me(self):
        return (self.link.team() or {}).get("memberId")

    def item(self, conv, card_id):
        """The item of this conversation on this card, open or not, or None. One of a team that the board has left is of nobody here."""
        item = self.store.get("items", ITEM + conv)
        if item is None or item["data"].get("stream") != card_id or (item["data"].get("note") or {}).get("teamLeft"):
            return None
        return None if item["data"].get("inTeam", self.key()) != self.key() else item

    def received(self, conv, card_id):
        """What this board knows of the note a colleague began the conversation with, as `team` of the card made from it: {noteId, from, to, fyi}, or None when
        somebody here began it."""
        item, card = self.item(conv, card_id), self.card(card_id)
        if item is not None and isinstance(item["data"].get("received"), dict):
            return item["data"]["received"]
        team = card["data"].get("team") if card else None
        return team if isinstance(team, dict) and team.get("role") == "recipient" and team.get("noteId") == conv and not team.get("teamLeft") else None

    def people(self, conv, card_id):
        """{id: name} of everybody in this conversation but the person."""
        found, item, received = {}, self.item(conv, card_id), self.received(conv, card_id) or {}
        said = [one for line in self.lines(conv, card_id) for one in (line["data"].get("with") or []) + [line["data"].get("by")]]
        note = (item["data"].get("note") or {}) if item else {}
        replies = [reply.get("by") for reply in board_notes.replies_of(item["data"])] if item else []
        sent = [{"id": member, "name": self.link.names.get(member, member)} for entry in self.link.fyis_sent() if entry.get("id") == conv and isinstance(entry.get("to"), list) for member in entry["to"]]
        for one in said + [received.get("from")] + (received.get("to") or []) + (note.get("to") or []) + replies + sent:
            if isinstance(one, dict) and one.get("id") and one["id"] != self.me():
                found.setdefault(one["id"], one.get("name") or one["id"])
        return found

    def on_card(self, card_id):
        """The ids of the conversations on this card, the one with the newest word first."""
        newest, key, card = {}, self.key(), self.card(card_id)
        for doc in self.store.docs["talk"].values():
            data = doc["data"]
            if data.get("stream") == card_id and data.get("conv") and data.get("turn") and data.get("inTeam") == key:
                newest[data["conv"]] = max(newest.get(data["conv"], ""), str(data.get("at")))
        for doc in self.store.docs["items"].values():  # from before 0.62.0: a wait, or answers
            data = doc["data"]
            if data.get("stream") == card_id and doc["id"].startswith(ITEM) and not doc["id"].startswith(LEFT) and board_items.is_teammates(data) and self.item(doc["id"][len(ITEM):], card_id):
                newest.setdefault(doc["id"][len(ITEM):], str(data.get("at")))
        for entry in self.link.fyis_sent():
            if entry.get("card") == card_id and entry.get("id") and self.find(entry["id"]) == (entry["id"], card_id):
                newest.setdefault(entry["id"], str(entry.get("at")))
        team = (card["data"].get("team") if card else None) or {}
        if team.get("role") == "recipient" and not team.get("teamLeft") and self.find(team["noteId"]) == (team["noteId"], card_id):
            newest.setdefault(team["noteId"], "")
        return sorted((conv for conv in newest if not self.never_went_out(conv, card_id)), key=lambda conv: newest[conv], reverse=True)

    def never_went_out(self, conv, card_id):
        """Whether the team's server refused the first note, so that nobody has it."""
        item = self.item(conv, card_id)
        return bool(item) and bool((item["data"].get("note") or {}).get("refused"))

    def newest_with(self, card_id, chosen):
        """The newest conversation on this card that everybody of `chosen` (ids) is in, or None: they then get a first note."""
        return next((conv for conv in self.on_card(card_id) if chosen and set(chosen) <= set(self.people(conv, card_id))), None)

    def title(self, conv, card_id):
        """The first line of the first note."""
        item, note, lines = self.item(conv, card_id), self.store.get("items", NOTE_CARD + conv), self.lines(conv, card_id)
        if item is not None and (item["data"].get("note") or {}).get("title"):
            return item["data"]["note"]["title"]
        if note is not None and note["data"].get("title"):
            return note["data"]["title"]
        first = lines[0]["data"] if lines and lines[0]["data"]["turn"] == 1 else None
        if first:
            return board_notes.item_title(first["text"] if first["who"] == "team" else first["text"].split(": ", 1)[-1])
        return self.link.title_of_fyi(ITEM + conv)

    def marks(self, conv, note_id, others, first=False):
        """The fields of a chat line with words of this conversation. `others`: whom it names besides the person, {id, name}."""
        last = max((line["data"]["turn"] for line in self.lines(conv)), default=0 if first else 1)
        return {"conv": conv, "noteId": note_id, "turn": last + 1, "inTeam": self.key(), "with": [{"id": one["id"], "name": one["name"]} for one in others if one["id"] != self.me()]}

    def had(self, conv, card_id, note_id):
        """Those who had this note, its writer among them, as [{id, name}]: an answer "to all" went to them."""
        note = next((line for line in self.lines(conv) if line["data"]["noteId"] == note_id and (line["data"]["kind"] == "note" or line["id"] == REPLY_LINE + note_id)), None)
        if note is not None:
            return (note["data"].get("with") or []) + ([note["data"]["by"]] if note["data"].get("by") else [])
        return [{"id": member, "name": name} for member, name in self.people(conv, card_id).items()]

    def still_fits(self, conv, card_id, to):
        """Refuses words for somebody who is not in this conversation, or not on the team any more: they go to exactly those whose names the person saw at the press, or nowhere. Somebody whom no
        roster named yet is new, and may be written to."""
        people, names = self.people(conv, card_id), self.link.names
        with self.link.cache_lock:
            there = {member["id"] for member in self.link.cache["members"] or []}
        called = lambda ids: board_notes.and_words([people.get(one) or names.get(one, one) for one in ids])
        gone, strangers = [one for one in to if there and one in names and one not in there], [one for one in to if one not in people]
        if gone or strangers or not to:
            said = called(gone) + (" is" if len(gone) == 1 else " are") + " not on the team any more" if gone else called(strangers) + (" is" if len(strangers) == 1 else " are") + " not in this conversation" if strangers else "nobody is chosen"
            raise board_team.Changed("Not sent: " + said + ". Your words are kept. Choose who gets them.", [people.get(one) or names.get(one, one) for one in gone or strangers])

    # Words that arrive.

    def moved_to_team(self, card_id):
        """Whether the card went to the team's backlog: it is no card of the person's any more."""
        data = self.card(card_id)["data"]
        return bool(data.get("toTeam")) and bool(data.get("archived"))

    def arrive(self, conv, card_id, member, line, others=()):
        """A colleague's words come to the card that holds the conversation: into the chat, and into the one item with what the person has not read. The card comes
        up for it (raised). Its news and its time stay, since the whole team sees them."""
        data, item = line["data"], self.item(conv, card_id)
        held = item["data"] if item else {}
        note_id = data.pop("noteId")
        data.update(stream=card_id, **self.marks(conv, note_id, others))
        kept = {key: held[key] for key in ("received", "undo") if held.get(key) and (key != "undo" or held.get("status") == "open")}  # a note that was closed here meanwhile stays here
        if board_notes.is_wait(held):
            kept["note"] = dict(self.link.signed(held["note"], member, data["kind"], data["text"], data["at"]), quiet=None, refused=None)
        new = self.link.answer_item(ITEM + conv, card_id, member, line, inTeam=self.key(), **kept)
        self.store.write(self.raised(self.card(card_id)) + [{"op": "set", "collection": "items", "doc_id": ITEM + conv, "data": new}, line])

    def raised(self, card):
        """The writes that bring a card back for the words that came. A finished or archived one is the person's again, and `goesBackTo` keeps what it was, for when they have read them.
        One that never was more than a note in the inbox comes back there. One in the person's own backlog stays, and shows them there."""
        data, role = card["data"], board_waits.role_of(card)
        if is_on_ice(data) or not (data.get("state") == "done" or data.get("archived")):
            return []
        if role == "answers" or (role == "recipient" and not self.was_taken(card)):
            fields = {"state": "incoming", "archived": False}
        else:
            fields = {"state": "you", "archived": False, "goesBackTo": {key: data[key] for key in ("state", "archived", "doneAt", "doneBy") if data.get(key)}}
        return [{"op": "update", "collection": "streams", "doc_id": card["id"], "data": fields}]

    def was_taken(self, card):
        """Whether the person made this note a card."""
        note = self.store.get("items", card["id"])
        return note is None or note["data"].get("reply") == "Taken"

    # Who has read what. "Read" is a press of the reader's, never that a card was open.

    def mark_read(self, member, at, lines):
        """Notes on the person's own lines that this colleague has read them. A first note alone says nothing: it has its wait, or asks for nothing."""
        self.store.write([{"op": "update", "collection": "talk", "doc_id": line["id"], "data": {"readBy": {member["id"]: at}}} for line in lines
                          if line["data"].get("who") == "you" and line["data"]["turn"] > 1 and member["id"] not in (line["data"].get("readBy") or {})])

    def note_was_read(self, conv, note_id, member, at):
        self.mark_read(member, at, [line for line in self.lines(conv) if line["data"]["noteId"] == note_id])

    def on_ended(self, event):
        """The writer of a note has read an answer to it. The sign does not say which, and of several one can have been on its way still: the oldest alone counts, which says too little at times and
        never something false. One that had not left this board by then is another one."""
        with self.store.lock:
            found = self.find(event["noteId"])
            if found is None:
                return
            waiting = {REPLY_LINE + entry["clientId"] for entry in self.link.read_outbox()}
            answers = [line for line in self.lines(found[0]) if line["data"]["noteId"] == event["noteId"] and line["data"]["who"] == "you" and line["data"]["kind"] != "note"
                       and line["id"] not in waiting and not line["data"].get("notSent") and event["from"]["id"] not in (line["data"].get("readBy") or {})]
            self.mark_read(event["from"], event["at"], answers[:1])

    # Words that go out.

    def way(self, conv, card_id, to, words, press):
        """(the path on the team's server, the change) for words to these people (`to`, ids). The answer to a colleague's note that still waits, or that they did not go on from, is
        a reply to it, as every version knows it. Anything else is a further note of the conversation, for information, since nobody asks in a conversation whether an answer
        is wanted. Its text begins with "Re: <title>" for boards and servers from before 0.62.0, where it comes as a note of its own, and `answers` tells those which one it answers."""
        received = self.received(conv, card_id)
        if received and not received.get("fyi") and not received.get("teamLeft"):
            sender = received["from"]["id"]
            with self.link.cache_lock:
                there = {member["id"] for member in self.link.cache["members"] or []}
            others = [member["id"] for member in received.get("to") or [] if member["id"] != self.me()]
            everyone = {sender} | {one for one in others if not (there and one in self.link.names and one not in there)}
            if (set(to) in ({sender}, everyone)) and (not self.has_answered(conv, card_id) or self.newest_note(conv, card_id, sender) == conv):
                return "/api/reply", {"clientId": press, "noteId": conv, "text": words, "all": len(to) > 1}
        body = {"clientId": press, "to": list(to), "text": board_notes.answer_text(self.title(conv, card_id), words), "fyi": True, "thread": conv}
        answered = self.newest_note(conv, card_id, to[0]) if len(to) == 1 else None
        return "/api/send", dict(body, **({"answers": answered} if answered else {}))

    def has_answered(self, conv, card_id):
        """Whether the person wrote to the one who began the conversation."""
        older = conv if card_id == NOTE_CARD + conv else None  # a line from before 0.62.0, on the card of the note itself
        return any(doc["data"].get("stream") == card_id and doc["data"].get("who") == "you" and doc["data"].get("kind") in ("reply", "answer") and doc["data"].get("conv", older) == conv
                   for doc in self.store.docs["talk"].values())

    def newest_note(self, conv, card_id, member_id):
        """The id of the last note of this conversation that this colleague sent, or None when they only answered."""
        found = [line["data"]["noteId"] for line in self.lines(conv, card_id) if line["data"]["who"] == "team" and line["data"]["kind"] == "note" and line["data"]["by"]["id"] == member_id]
        received = self.received(conv, card_id)
        return found[-1] if found else conv if received and received["from"]["id"] == member_id else None

    def line_out(self, conv, card_id, to, words, at, press, path, kind="reply"):
        """The chat line of the person's words to these people."""
        people = self.people(conv, card_id)
        others = [{"id": member, "name": people.get(member) or self.link.names.get(member, member)} for member in to]
        line = {"stream": card_id, "item": "", "who": "you", "kind": kind, "text": words, "at": at, "to": board_notes.and_words([one["name"] for one in others]),
                **self.marks(conv, press if path == "/api/send" else conv, others)}
        return {"op": "set", "collection": "talk", "doc_id": REPLY_LINE + press, "data": line}

    def write_on(self, conv, card_id, to, body, with_note=None):
        """The person's further word in a conversation: {text, seen, clientId, sendAnyway} to `to`, ids of people who are in it. `seen`: the words the page showed, which are read with this.
        What came meanwhile, and what those it does not go to wrote, stays unread. `with_note`: as in TeamLink.send."""
        link, words = self.link, body.get("text")
        link.require_link()
        if not isinstance(words, str) or not words.strip():
            raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")
        with self.store.lock:
            press = body["clientId"].lower() if link.is_press(body.get("clientId")) else board_team.new_id()
            if self.store.get("talk", REPLY_LINE + press) or self.store.get("talk", SENT_LINE + press):
                return dict(link.sent_answer(press), again=True)
            if self.card(card_id) is None:
                raise Refused(404, "no card " + str(card_id))
            self.still_fits(conv, card_id, to)
            path, out = self.way(conv, card_id, to, words, press)
            if len(out["text"]) > TEXT_MAX:
                raise Refused(400, "the note is too long by " + str(len(out["text"]) - TEXT_MAX) + " characters")
            link.refuse_secret([out["text"]], body)
            at = board_team.now_text()
            read, left = self.read_by_writing(conv, card_id, to, body.get("seen"), at)
            line = self.line_out(conv, card_id, to, words, at, press, path)
            # The outbox first: the board never says that a note was sent which is nowhere.
            link.queue(path, out, card=card_id)
            try:
                self.store.write(board_team.one_update_each(read + [line] + (with_note(press, at) if with_note else [])))
            except Exception:
                link.unqueue(press)
                raise
        return dict(link.sent_answer(press), conversation=conv, left=left)

    def read_by_writing(self, conv, card_id, to, seen, at):
        """(the writes for the item of a conversation that the person wrote on in, how many words stay unread)."""
        item, card = self.item(conv, card_id), self.card(card_id)
        if item is None or item["data"].get("status") not in ("open", board_notes.WAITING):
            return [], 0
        data = {key: value for key, value in item["data"].items() if key != "undo"}  # with an answer, a note that was added to this card stays here
        unseen = board_notes.not_shown(data, seen if isinstance(seen, list) else [])
        left = [reply for reply in board_notes.replies_of(data) if reply in unseen or (reply.get("by") or {}).get("id") not in to]
        if data.get("note"):
            data["note"] = dict(data["note"], quiet=None, lastSign=at)
        if left:
            after = dict(data, **board_notes.showing(left))
        elif data.get("note") and board_notes.goes_on(data["note"]):
            after = dict(board_notes.waiting_item(card_id, data["note"], data["note"]["sentAt"]), inTeam=self.key())
        else:
            after = dict(data, status="closed", reply="Wrote back", repliedAt=at)
        writes = [{"op": "set", "collection": "items", "doc_id": item["id"], "data": after}]
        if left:
            return writes, len(left)
        if board_waits.role_of(card) == "answers":
            return writes + [{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"state": "done", "readAt": at}}], 0
        return writes + self.link.settled_card(item, at) + (self.link.ask_is_over(card, {item["id"]}) if after["status"] == "closed" else []), 0

    # Read.

    def told_read(self, read, left):
        """The changes that tell the writers of these words (`read`, of an item's replies) that the person has read them: [(path, body)]. `left`: words that stay unread. The server keeps one
        such sign for each answer to a note, so it is not given while another answer of the same colleague to that note is unread."""
        where = lambda reply: (self.store.get("talk", reply.get("id") or "") or {"data": {}})["data"]
        unread, found = {(line.get("noteId"), (line.get("by") or {}).get("id")) for line in map(where, left)}, []
        for line in map(where, read):
            if not line.get("turn") or line.get("inTeam") != self.key() or (line["noteId"], line["by"]["id"]) in unread:
                continue
            if line["kind"] == "note":
                change = ("/api/done", {"noteId": line["noteId"]})
            elif any(own["data"]["noteId"] == line["noteId"] and own["data"]["who"] == "you" and (own["data"]["kind"] == "note" or own["id"] == REPLY_LINE + line["noteId"]) for own in self.lines(line["conv"])):
                change = ("/api/ended", {"noteId": line["noteId"], "to": [line["by"]["id"]]})
            else:
                continue  # an answer to somebody else's note: the server tells only the writer of that note
            if change not in found:
                found.append(change)
        return found

    # A note in the inbox that belongs to a card of the person's.

    def add(self, body):
        """Add to a card: {card: the note's, to: the card it goes to}. The words and their writer go there, as if they had come there, and so does all that comes in that conversation. The card
        of the note is gone. Its sender hears what they hear when it is made a card, and never which card. A wait of that card for the same colleague counts as answered."""
        link = self.link
        with self.store.lock:
            card, team = link.recipient_card(body.get("card"))
            if card["data"].get("state") != "incoming" or card["data"].get("archived") or team["role"] != "recipient":
                raise Refused(409, "only a note in the inbox goes to another card")
            if team.get("teamLeft"):
                raise Refused(409, board_team.OF_A_TEAM_LEFT)
            link.require_link()
            target = self.card(body.get("to"))
            if target is None or target["id"] == card["id"] or target["data"].get("archived") or target["data"].get("state") in ("done", "incoming") or not board_waits.is_ordinary(target):
                raise Refused(409, "a note goes to an open card of your own")
            conv, at, sender = self.of(team["noteId"]), board_team.now_text(), team["from"]
            items = {doc["id"]: doc["data"] for doc in self.store.docs["items"].values() if doc["data"].get("stream") == card["id"]}
            lines = [doc for doc in self.store.docs["talk"].values() if doc["data"].get("stream") == card["id"]]
            note, further, marks, first = items.get(card["id"]) or {}, items.get(ITEM + conv) or {}, {}, []
            if note.get("status") == "open":
                line_id = next(iter(link.lines_of_ask(card["id"], self.store.get("items", card["id"]), None)), None)
                first = [{"id": line_id, "by": sender, "at": note["at"], "text": note["blocks"][0]["v"], "title": "New from " + sender["name"], "passedOn": None}]
                if line_id and not self.store.get("talk", line_id)["data"].get("turn"):  # it came before 0.62.0
                    marks[line_id] = self.marks(conv, team["noteId"], team.get("to") or [], first=True)
            wait = self.answered_by_adding(target, sender, at)
            undo = {"card": card["id"], "data": card["data"], "items": items, "lines": [line["id"] for line in lines], "first": first[0]["id"] if first else None, **({"wait": wait} if wait else {})}
            item = dict({"stream": target["id"], "kind": "team", "askedBy": "team", "status": "open", "order": 1, "pushedAt": note.get("pushedAt", at), "passedOn": None, "inTeam": self.key(),
                         "received": {key: team[key] for key in ("noteId", "from", "to", "fyi") if key in team}, "undo": undo}, **board_notes.showing(first + board_notes.replies_of(further)))
            writes = [{"op": "delete", "collection": "streams", "doc_id": card["id"]}, {"op": "set", "collection": "items", "doc_id": ITEM + conv, "data": item}]
            writes += [{"op": "delete", "collection": "items", "doc_id": item_id} for item_id in items if item_id != ITEM + conv]
            writes += [{"op": "update", "collection": "talk", "doc_id": line["id"], "data": dict(marks.get(line["id"], {}), stream=target["id"])} for line in lines]
            writes += [{"op": "set", "collection": "items", "doc_id": wait["id"], "data": wait["after"]}] if wait else []
            writes.append(board_team.talk(target["id"], "you", "click", "Added " + sender["name"] + "'s note to this card.", at, doc_id=ADDED + conv))
            told = None if team.get("doneSent") else link.queue("/api/take", {"noteId": team["noteId"]}, card=target["id"])
            try:
                self.store.write(writes)
            except Exception:
                if told:
                    link.unqueue(told)
                raise
        return {"card": target["id"], "label": label_of(target["data"]), "item": ITEM + conv}

    def answered_by_adding(self, target, sender, at):
        """The wait of this card for the note's sender, the newest one, as {id, before, after: its data}, or None."""
        waits = [doc for doc in self.store.docs["items"].values() if doc["data"].get("stream") == target["id"] and board_notes.is_wait(doc["data"]) and doc["data"].get("status") in ("open", board_notes.WAITING)
                 and board_notes.goes_on(doc["data"]["note"]) and any(member["id"] == sender["id"] for member in board_notes.still_owe(doc["data"]["note"]))]
        if not waits:
            return None
        wait = max(waits, key=lambda doc: str(doc["data"]["note"].get("sentAt")))
        data, note = wait["data"], dict(self.link.signed(wait["data"]["note"], sender, "reply", True, at), quiet=None)
        if board_notes.replies_of(data):
            after = dict(data, note=note)
        else:
            after = dict(board_notes.waiting_item(target["id"], note, note["sentAt"]), **({"n": data["n"]} if "n" in data else {})) if board_notes.goes_on(note) else self.link.closed_wait(data, note, "Answered with a note of its own", at)
        return {"id": wait["id"], "before": data, "after": after}

    def take_back(self, body):
        """Undo of Add to a card, {card, item}: the note is in the inbox again as it was, with what came to it meanwhile. Until the person answered it, read it, or passed it on to an agent."""
        with self.store.lock:
            item = self.store.get("items", body.get("item")) if isinstance(body.get("item"), str) else None
            undo = item["data"].get("undo") if item and item["data"].get("stream") == body.get("card") and item["data"].get("status") == "open" else None
            replies = board_notes.replies_of(item["data"]) if undo else []
            if not undo or any(reply.get("passedOn") for reply in replies):
                raise Refused(409, "you have answered or read this note, or passed it on: it stays on this card")
            conv, back = item["id"][len(ITEM):], undo["card"]
            lines = [doc["id"] for doc in self.store.docs["talk"].values() if doc["data"].get("stream") == body["card"] and (doc["data"].get("conv") == conv or doc["id"] in undo["lines"])]
            writes = [{"op": "set", "collection": "streams", "doc_id": back, "data": undo["data"]}]
            writes += [{"op": "set", "collection": "items", "doc_id": item_id, "data": data} for item_id, data in undo["items"].items() if item_id != item["id"]]
            meanwhile = [reply for reply in replies if reply.get("id") != undo["first"]]
            if meanwhile:
                data = {key: value for key, value in item["data"].items() if key not in ("undo", "received", "n")}
                writes.append({"op": "set", "collection": "items", "doc_id": item["id"], "data": dict(data, stream=back, **board_notes.showing(meanwhile))})
            else:
                writes.append({"op": "delete", "collection": "items", "doc_id": item["id"]})
            writes += [{"op": "update", "collection": "talk", "doc_id": line_id, "data": {"stream": back}} for line_id in lines]
            if self.store.get("talk", ADDED + conv):
                writes.append({"op": "delete", "collection": "talk", "doc_id": ADDED + conv})
            wait = undo.get("wait")
            if wait and (self.store.get("items", wait["id"]) or {}).get("data") == wait["after"]:  # else something came to it meanwhile, which stays
                writes.append({"op": "set", "collection": "items", "doc_id": wait["id"], "data": wait["before"]})
            else:
                wait = None
            if not (wait and wait["before"].get("status") == "open") and self.card(body["card"])["data"].get("goesBackTo"):
                writes += self.link.settled_card(item, board_team.now_text())
            self.store.write(writes)
        return {"card": back}
