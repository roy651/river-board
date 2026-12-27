"""What an agent sees of a teammate's words: nothing, before the person passed them on.

A teammate's note, answer and chat line land on the person's board. The person hands them to an agent with "Send to Claude" (the agent's
name) on them (board_team.pass_on), which marks the chat line, the ask that shows it and a card made from it with `passedOn`. Until then
the board's commands and the prompts it makes say "Avery answered. Not passed on to you." in their place. `View` is the one place that knows
how. The board's server uses it for all it gives to anything but the page (/api/docs, the waiters' event stream), and what it
builds a prompt from itself (Explain, the written overview). board.py uses it for what it reads from the disk (mirror.read_data).

It is a rule of the board's commands, not a wall: the files on the disk hold the words, and an agent can read files."""

import board_share
from board_cards import Refused

NOT_PASSED = "Not passed on to you."
# What the board itself writes on a teammate's line of this kind.
BOARDS_WORDS = {"taken": "Took it", "done": "Done", "left": "Left the team"}
A_SENTENCE = 12  # characters from which a teammate's text inside a longer pin makes that pin theirs: "Yes" is in many texts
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
        if data.get("who") != "team" or data.get("passedOn") or data.get("text") == BOARDS_WORDS.get(data.get("kind")):
            return data
        return dict(data, text=name_of(data.get("by")) + " wrote here. " + NOT_PASSED)

    def item(self, item_id, data):
        waited = fields_of(data.get("waited"))
        if waited.get("blockedBy"):
            seen = self.blocker(waited["blockedBy"])
            data = data if seen is waited["blockedBy"] else dict(data, waited=dict(waited, blockedBy=seen))
        if data.get("askedBy") != "team" or not isinstance(data.get("by"), dict):
            return data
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
        if holds_team_part(data):
            seen["blocks"] = list(data.get("copyBlocks") or []) + [placeholder(TEAM_PART)]
        return dict(data, **seen) if seen else data

    def team_card(self, data, team):
        """What differs on a card that has to do with the team: one made from a note, one that follows a note or a teammate's card."""
        seen, kept = {}, {key: value for key, value in team.items() if key not in ("theirs", "area")}
        if team.get("role") == "recipient":
            note = "A note from " + name_of(team.get("from"))
            theirs = theirs_of(data, team)
            seen.update({key: note if key == "title" else note + ". " + NOT_PASSED for key in ("title", "summary") if data.get(key) and data[key] == theirs.get(key)})
            blocks = without_theirs(data.get("blocks"), placeholder(note + ". " + NOT_PASSED), name_of(team.get("from")))
            if blocks != data.get("blocks"):
                seen["blocks"] = blocks
        if isinstance(team.get("about"), dict):
            kept["about"] = {key: value for key, value in team["about"].items() if key != "title"}
        if isinstance(team.get("track"), dict):
            kept["track"] = {key: value for key, value in team["track"].items() if key != "title"}
            seen["title"] = str(data.get("title") or "").partition(": ")[0]
        answered = [name_of(entry) for entry in fields_of(team.get("status")).values() if fields_of(entry).get("answer")]
        if answered:
            kept["status"] = {key: {field: value for field, value in fields_of(entry).items() if field != "answer"} for key, entry in team["status"].items()}
            if data.get("summary"):
                seen["summary"] = " and ".join(answered) + " answered. " + NOT_PASSED
        if kept != team:
            seen["team"] = kept
        return seen

    def blocker(self, blocked_by):
        """What a card waits on, `blockedBy`, whose title can be a teammate's: that of their card, or of a card made from their note."""
        if blocked_by.get("member"):
            title = ""
        else:
            collection, doc_id = ("items", blocked_by["item"]) if blocked_by.get("item") else ("streams", blocked_by.get("card"))
            data = self.data(collection, doc_id)
            seen = self.see(collection, doc_id, data) if data else data
            title = blocked_by.get("title") if seen is data or seen.get("title") == data.get("title") else seen["title"]
        return blocked_by if blocked_by.get("title") == title or not blocked_by.get("title") else dict(blocked_by, title=title)

    def meta(self, doc_id, data):
        """The written overviews tell what is on teammates' cards. The person asked one agent for them, and reads them on the page."""
        saved = {window: dict(held, text=WRITTEN) for window, held in fields_of(data.get("saved")).items() if fields_of(held).get("text")}
        if doc_id != "overview" or not (saved or data.get("text")):
            return data
        return dict(data, **({"saved": dict(data["saved"], **saved)} if saved else {}), **({"text": WRITTEN} if data.get("text") else {}))

    def pin(self, _, data):
        """A pin keeps a copy of the text it was made from."""
        text, card_id = str(data.get("text") or "").strip(), data.get("stream")
        if card_id not in self.hidden:
            self.hidden[card_id] = self.hidden_texts(card_id)
        if not text or not any(text in words or (words in text and len(words) >= A_SENTENCE) for words in self.hidden[card_id]):
            return data
        return dict(data, text="A pin on a teammate's words. " + NOT_PASSED)

    def hidden_texts(self, card_id):
        """The teammates' texts on this card that were not passed on."""
        found = []
        for collection in ("talk", "items"):
            for doc_id, doc in self.docs.get(collection, {}).items():
                data = doc["data"]
                if data.get("stream") != card_id or self.see(collection, doc_id, data) is data:
                    continue
                found += [data.get("text")] + [reply.get("text") for reply in data.get("replies") or []] + [block.get("v") for block in data.get("blocks") or [] if isinstance(block, dict)]
        card = self.data("streams", card_id) or {}
        found += [block.get("v") for block in card.get("blocks") or [] if isinstance(block, dict) and block.get("theirs") and not fields_of(card.get("team")).get("passedOn")]
        return [text.strip() for text in found if isinstance(text, str) and text.strip()]


def holds_team_part(card):
    """Whether this is a digest that names teammates' cards or a note of theirs (`run.team`; one from before 0.55.0 has its heading), or holds the written overview."""
    if not board_share.is_run_result(card):
        return False
    headings = [str(block.get("v")) for block in card.get("blocks") or [] if isinstance(block, dict) and block.get("t") == "h"]
    written = any(isinstance(block, dict) and block.get("overview") for block in card.get("blocks") or [])
    return written or fields_of(card.get("run")).get("team") is True or any(text.startswith("Team (") for text in headings)


def theirs_of(card, team):
    """{field: the sender's words the board put there} of a card made from a note. One from before 0.55.0 does not say, and is told by how the board wrote it."""
    if isinstance(team.get("theirs"), dict):
        return team["theirs"]
    name, title, summary = name_of(team.get("from")), str(card.get("title") or ""), str(card.get("summary") or "")
    return {"title": title if title.startswith(("From " + name + ": ", "About ")) else None, "summary": summary if summary.startswith(name + "'s note: ") else None}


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


def marks(value):
    """Every `passedOn` in these fields that says that something was passed on."""
    if isinstance(value, dict):
        return ([value["passedOn"]] if value.get("passedOn") else []) + [mark for one in value.values() for mark in marks(one)]
    return [mark for one in value for mark in marks(one)] if isinstance(value, list) else []


def check_writes(store, writes, merge):
    """A session's batch, before anything is written: only the person passes a teammate's words on, so a session neither writes the mark nor takes from a
    document what makes it a teammate's. Its stand-ins for hidden words become the words again (put_back). The caller holds the store's lock."""
    view = View(store.docs)
    for write in writes:
        data, collection, doc_id = write.get("data"), write.get("collection"), str(write.get("doc_id", ""))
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
