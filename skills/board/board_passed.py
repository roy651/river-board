"""What an agent sees of a teammate's words: nothing, before the person passed them on.

A teammate's note, answer and chat line land on the person's board. The person hands them to an agent with "Send to Claude" (the agent's
name) on them (board_team.pass_on), which marks the chat line, the ask that shows it and a card made from it with `passedOn`. Until then
the board's commands and the prompts it makes say "Avery answered. Not passed on to you." in their place. `View` is the one place that knows
how. The board's server uses it for all it gives to anything but the page (/api/docs, the waiters' event stream), and what it
builds a prompt from itself (Explain, the written overview). board.py uses it for what it reads from the disk (mirror.read_data).

It is a rule of the board's commands, not a wall: the files on the disk hold the words, and an agent can read files."""

import re

import board_items
import board_notes
import board_share
from board_cards import Refused

NOT_PASSED = "Not passed on to you."
# What the board itself writes on a teammate's line of this kind.
BOARDS_WORDS = {"taken": ("Made it a card", "Took it"), "done": ("Done",), "left": ("Left the team",)}  # "Took it" before 0.63.0
PIN_RUN = 16    # letters and digits in a row that a pin shares with a teammate's text, from which it counts as theirs
PIN_WORDS = 6   # a shorter text of theirs inside a longer pin counts from this many: "Yes" is in many texts
WRITTEN = "The written overview is on the board. " + NOT_PASSED
TEAM_PART = "The team part is on the board. " + NOT_PASSED


def fields_of(value):
    return value if isinstance(value, dict) else {}


def name_of(member):
    return str(fields_of(member).get("name") or "A teammate")


def placeholder(words):
    return {"t": "p", "v": words}


class View:
    """The board as an agent sees it. `docs` maps a collection to {id: document}, each with its fields under `data`."""

    def __init__(self, docs):
        self.docs = docs
        self.hidden = {}  # card id -> hidden_texts of it

    def data(self, collection, doc_id):
        doc = self.docs.get(collection, {}).get(doc_id) if isinstance(doc_id, str) else None
        return doc["data"] if doc else None

    def see(self, collection, doc_id, data):
        """The fields of this document as an agent sees them: the same object when nothing is hidden."""
        look = {"talk": self.line, "items": self.item, "streams": self.card, "pins": self.pin, "meta": self.meta}.get(collection)
        return look(doc_id, data) if look else data

    def line(self, _, data):
        if data.get("who") != "team" or data.get("passedOn") or data.get("text") in BOARDS_WORDS.get(data.get("kind"), ()):
            return data
        return dict(data, text=name_of(data.get("by")) + " wrote here. " + NOT_PASSED)

    def item(self, item_id, data):
        waited = fields_of(data.get("waited"))
        if waited.get("blockedBy"):
            seen = self.blocker(waited["blockedBy"])
            data = data if seen is waited["blockedBy"] else dict(data, waited=dict(waited, blockedBy=seen))
        if data.get("askedBy") != "team" or not isinstance(data.get("by"), dict):
            return data
        if "undo" in data or "received" in data:  # of a note the person added to a card (board_conversations.add): the note's own card and its words stand in it
            data = {key: value for key, value in data.items() if key not in ("undo", "received")}
        if item_id.startswith("reply-left-"):  # the board's own words, but for the title of a card in its text, before 0.55.0
            return {key: value for key, value in data.items() if key != "blocks"}
        replies = [reply for reply in data.get("replies") or [] if isinstance(reply, dict)]
        hidden = [reply for reply in replies if not reply.get("passedOn")]
        if not hidden and (replies or data.get("passedOn")):
            return data
        names = list(dict.fromkeys(name_of(reply.get("by")) for reply in hidden)) or [name_of(data["by"])]
        did = " wrote a note" if item_id.startswith("note-") else "'s card changed" if item_id.startswith("track-card-") else " answered"
        title = " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names) + did
        blocks = [block for reply in replies if reply.get("passedOn") for block in ({"t": "h", "v": name_of(reply.get("by"))}, placeholder(reply.get("text")))]
        seen = dict(data, title=title, blocks=blocks + [placeholder(title + ". " + NOT_PASSED)])
        if replies:
            seen["replies"] = [reply if reply.get("passedOn") else {key: reply.get(key) for key in ("id", "by", "at", "passedOn")} for reply in replies]
        return seen

    def card(self, _, data):
        seen = {}
        team = fields_of(data.get("team"))
        if team and not team.get("passedOn"):
            seen = self.team_card(data, team)
        if isinstance(data.get("blockedBy"), dict):
            blocked_by = self.blocker(data["blockedBy"])
            if blocked_by is not data["blockedBy"]:
                seen["blockedBy"] = blocked_by
        came = fields_of(data.get("fromTeam"))
        if came.get("lines") or came.get("text"):  # from the team's backlog (board_backlog.py). The chat it had there is for the person alone
            seen["fromTeam"] = {key: value for key, value in came.items() if key not in ("lines", "earlier")}
            if came.get("text") and came.get("theirs") and not came.get("passedOn"):
                seen["fromTeam"]["text"] = [placeholder("The text of this card is " + name_of(came.get("by")) + "'s, from the team backlog. " + NOT_PASSED)]
        if holds_team_part(data):
            seen["blocks"] = list(data.get("copyBlocks") or []) + [placeholder(TEAM_PART)]
        return dict(data, **seen) if seen else data

    def team_card(self, data, team):
        """What differs on a card that has to do with the team: one made from a note, one that follows a note or a teammate's card."""
        title = self.title(data)
        seen, kept = {}, {key: value for key, value in team.items() if key not in ("theirs", "area")}
        if team.get("role") == "recipient":
            note = "A note from " + name_of(team.get("from"))
            if is_theirs("summary", data.get("summary"), team):
                seen["summary"] = note + ". " + NOT_PASSED
            blocks = without_theirs(data.get("blocks"), placeholder(note + ". " + NOT_PASSED), name_of(team.get("from")))
            if blocks != data.get("blocks"):
                seen["blocks"] = blocks
        if isinstance(team.get("about"), dict):
            kept["about"] = {key: value for key, value in team["about"].items() if key != "title"}
        if isinstance(team.get("track"), dict):
            kept["track"] = {key: value for key, value in team["track"].items() if key != "title"}
        answered = [name_of(entry) for entry in fields_of(team.get("status")).values() if fields_of(entry).get("answer")]
        if answered:
            kept["status"] = {key: {field: value for field, value in fields_of(entry).items() if field != "answer"} for key, entry in team["status"].items()}
            if data.get("summary"):
                seen["summary"] = " and ".join(answered) + " answered. " + NOT_PASSED
        if title != data.get("title"):
            seen["title"] = title
        if kept != team:
            seen["team"] = kept
        return seen

    @staticmethod
    def title(card):
        """The one rule for a card's title, wherever it is shown: what the board made of a teammate's words is hidden until they were passed on, and what somebody here wrote
        in its place is not. A copy of a title that something else keeps is never shown: the title of now is (blocker)."""
        title, team = card.get("title"), fields_of(card.get("team"))
        if not title or not team or team.get("passedOn"):
            return title
        if team.get("role") == "recipient":
            return "A note from " + name_of(team.get("from")) if is_theirs("title", title, team) else title
        label = fields_of(team.get("track")).get("label")
        followed = re.match(r".{1,200}?'s " + (re.escape(str(label)) if label else "[^:]{1,40}") + "(?=: )", str(title)) if team.get("track") else None  # "Avery's W12: <their title>"
        return followed.group(0) if followed else title

    def blocker(self, blocked_by):
        """What a card waits on, `blockedBy`, with the title that this card or ask has now for an agent, and none when it is gone or a teammate's own."""
        if not blocked_by.get("title"):
            return blocked_by
        if blocked_by.get("member"):
            title = ""
        elif blocked_by.get("item"):
            ask = self.data("items", blocked_by["item"]) or {}
            title = "" if board_items.is_teammates(ask) else str(ask.get("title") or "")
        else:
            title = str(self.title(self.data("streams", blocked_by.get("card")) or {}) or "")
        return blocked_by if blocked_by["title"] == title else dict(blocked_by, title=title)

    def meta(self, doc_id, data):
        """The written overviews tell what is on teammates' cards. The person asked one agent for them, and reads them on the page."""
        saved = {window: dict(held, text=WRITTEN) for window, held in fields_of(data.get("saved")).items() if fields_of(held).get("text")}
        if doc_id != "overview" or not (saved or data.get("text")):
            return data
        return dict(data, **({"saved": dict(data["saved"], **saved)} if saved else {}), **({"text": WRITTEN} if data.get("text") else {}))

    def pin(self, _, data):
        """A pin keeps a copy of what was marked on the page: a paragraph, a title, or a part that begins in one text and ends in another. It is a teammate's as soon as it
        shares PIN_RUN letters in a row with a text of theirs, or is a part of one."""
        text, card_id = letters(data.get("text")), data.get("stream")
        if card_id not in self.hidden:
            self.hidden[card_id] = self.hidden_texts(card_id)
        if not shares(text, self.hidden[card_id]):
            return data
        return dict(data, text="A pin on a teammate's words. " + NOT_PASSED)

    def hidden_texts(self, card_id):
        """Every text on this card that an agent does not see, by its letters."""
        found = set()
        docs = [("streams", card_id, self.data("streams", card_id) or {})]
        docs += [(collection, doc_id, doc["data"]) for collection in ("talk", "items") for doc_id, doc in self.docs.get(collection, {}).items() if doc["data"].get("stream") == card_id]
        for collection, doc_id, data in docs:
            seen = self.see(collection, doc_id, data)
            found |= set() if seen is data else set(texts_in(data)) - set(texts_in(seen))
        return [text for text in map(letters, found) if text]


def letters(text):
    """The text without spaces, signs and case: the page shows it without the marks of its formatting."""
    return "".join(sign for sign in str(text or "").casefold() if sign.isalnum())


def shares(text, theirs):
    """Whether `text`, by its letters, is a part of one of these texts, holds one, or has PIN_RUN letters in a row with one."""
    runs = [text[at:at + PIN_RUN] for at in range(len(text) - PIN_RUN + 1)]
    return bool(text) and any(text in words or (words in text and len(words) >= PIN_WORDS) or any(run in words for run in runs) for words in theirs)


def is_of(text, theirs):
    """Whether somebody else's words are in this text, also when it was cut or written on."""
    return shares(letters(text), [words for words in map(letters, theirs) if words])


def texts_in(value):
    if isinstance(value, str):
        return [value]
    parts = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return [text for part in parts for text in texts_in(part)]


def holds_team_part(card):
    """Whether an agent must not see all of this digest (`run.team`, board_digest.run_card), or it holds the written overview. One from before 0.55.0 does not say: there it is its heading, or a
    line that its own part has not."""
    if not board_share.is_run_result(card):
        return False
    headings = [str(block.get("v")) for block in card.get("blocks") or [] if isinstance(block, dict) and block.get("t") == "h"]
    written = any(isinstance(block, dict) and block.get("overview") for block in card.get("blocks") or [])
    said = card["run"].get("team")
    return written or said is True or any(text.startswith("Team (") for text in headings) or (said is None and "copyBlocks" in card and card["copyBlocks"] != card.get("blocks"))


def is_theirs(field, text, team):
    """Whether a card made from a note has this title or summary from the note, and nobody here changed it since: it is what the board noted down then (`team.theirs`), or has the form in
    which any version of the board writes it, since a version before 0.55.0 noted nothing."""
    name = name_of(team.get("from"))
    forms = {"title": ("From " + name + ": ", "About "), "summary": (name + "'s note: ",)}[field]
    return bool(text) and (text == fields_of(team.get("theirs")).get(field) or str(text).startswith(forms))


def without_theirs(blocks, in_place, name):
    """The blocks with those of the sender's words gone, and one that says so where they began. On a card from before 0.55.0 these are the paragraphs under the
    heading the board wrote over them."""
    if not isinstance(blocks, list):
        return blocks
    marked = any(isinstance(block, dict) and block.get("theirs") for block in blocks)
    kept, under, said = [], False, False
    for block in blocks:
        heading = isinstance(block, dict) and block.get("t") == "h"
        if heading:
            under = not marked and str(block.get("v")).startswith("Note from " + name)
        if (isinstance(block, dict) and block.get("theirs")) or (under and not heading):
            kept += [] if said else [in_place]
            said = True
        else:
            kept.append(block)
    return kept


# What an agent writes back.

def put_back(value, seen, held):
    """What an agent wrote, with what it was shown in place of a teammate's words turned into those words again: an agent that reads a card and writes it whole
    must not lose them."""
    if value == seen:
        return held
    if isinstance(value, dict) and isinstance(seen, dict) and isinstance(held, dict):
        return {key: put_back(one, seen[key], held.get(key)) if key in seen else one for key, one in value.items()}
    if isinstance(value, list) and isinstance(seen, list) and isinstance(held, list):
        stand_ins, hidden, there = [block for block in seen if block not in held], [block for block in held if block not in seen], []
        for block in value:
            if block in stand_ins:
                there, hidden = there + hidden, []  # all of them where the first stand-in is
            else:
                there.append(block)
        return there
    return value


STAMPED = ("pushedAt", "n")  # what a command of the board writes on such an ask: that its push went out


def waits_for_the_person(item):
    return board_items.is_teammates(item) and item.get("status") in ("open", board_notes.WAITING)


def marks(value):
    """Every `passedOn` in these fields that says that something was passed on."""
    if isinstance(value, dict):
        return ([value["passedOn"]] if value.get("passedOn") else []) + [mark for one in value.values() for mark in marks(one)]
    return [mark for one in value for mark in marks(one)] if isinstance(value, list) else []


def check_writes(store, writes, merge):
    """A session's batch, before anything is written: only the person passes a teammate's words on, so a session neither writes the mark nor takes from a
    document what makes it a teammate's. Its stand-ins for hidden words become the words again (put_back). The caller holds the store's lock."""
    view = View(store.docs)
    deleted = {str(write.get("doc_id", "")) for write in writes if write.get("collection") == "streams" and write.get("op") == "delete"}
    for write in writes:
        data, collection, doc_id = write.get("data"), write.get("collection"), str(write.get("doc_id", ""))
        ask = view.data("items", doc_id) if collection == "items" and write.get("op") != "add" else None
        if ask is not None and waits_for_the_person(ask) and ask.get("stream") not in deleted:
            after = {} if write["op"] == "delete" or not isinstance(data, dict) else merge(ask, data) if write["op"] == "update" else data
            seen = view.see("items", doc_id, ask)
            if any(after.get(key) not in (ask.get(key), seen.get(key)) for key in set(ask) | set(after) if key not in STAMPED):
                raise Refused(403, "items/" + doc_id + " is between the person and their team: it waits for a teammate's answer, or holds one the person has not read. Leave it as it is. "
                              "They answer it on the page, and your work on the card goes on without it")
        if collection not in ("talk", "items", "streams", "pins") or write.get("op") not in ("set", "update", "add") or not isinstance(data, dict):
            continue
        held = view.data(collection, doc_id) if write["op"] != "add" else None
        if any(mark not in marks(held or {}) for mark in marks(data)):
            raise Refused(403, "passedOn: only the person passes a teammate's words on to an agent, with the button on them")
        seen = view.see(collection, doc_id, held) if held else held
        if seen is held:
            continue
        write["data"] = {key: put_back(value, seen[key], held.get(key)) if key in seen else value for key, value in data.items()}
        after = merge(held, write["data"]) if write["op"] == "update" else write["data"]
        deciding = {"talk": ("who", "by", "kind", "text"), "items": ("askedBy", "by", "replies"), "streams": ("team", "run"), "pins": ("stream", "text")}[collection]
        if any(after.get(key) != held.get(key) for key in deciding):
            raise Refused(403, collection + "/" + doc_id + " holds a teammate's words, which the person has not passed on to you: leave its " + ", ".join(deciding) + " as they are")
