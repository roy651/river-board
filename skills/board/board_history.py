"""A card's History: what was decided and what was learned on it, in lines that stay when the Summary is written anew.

`history` on a card is a list of {at, text, item}. `item` is there on a line that came in by itself from an ask the person answered:
the ask's title and the option they chose, never the words they typed, since the team sees the History as it sees the Summary.

Lines are only added. A write names the new ones, `{"history": "text"}` or a list of texts, and the board's server puts them after those that
are there (`kept`), so of two sessions that write at once both keep their lines, and so does a card written whole. Only the person takes a line away, on the page.
board.py read prints a card for a session that takes it up (`card_text`)."""

import re

import board_items
import snapshot
from board_cards import Refused, label_of, parse_time

LINE_MAX = 400       # characters of a line
LINES_MAX = 300      # lines of a card, beyond which only the person's answers come in
CHOICE_MAX = 150     # characters of the chosen option on a line

READ_MAX = 9000      # characters board.py read prints: Claude Code cuts what a command or a hook hands on at about 10,000
FIELD_ROOM, SUMMARY_ROOM, ASKS_ROOM, CHAT_ROOM, FILES_ROOM = 160, 2600, 1400, 1700, 400  # characters of each part of it. The History has what they leave
CHAT_LINES, CHAT_CUTS = 10, (300, 120)  # of the chat, and the characters of each: the second when they do not all fit


def one_line(text):
    return " ".join(str(text or "").split())


def cut(text, room):
    return text if len(text) <= room else text[:max(0, room - 1)] + "…"


def lines_of(card):
    """The lines of a card's History, oldest first, without what is none."""
    lines = card.get("history")
    return [line for line in lines if isinstance(line, dict) and isinstance(line.get("at"), str) and isinstance(line.get("text"), str)] if isinstance(lines, list) else []


# Writing it. The caller holds the store's lock.

def kept(held, data, written, now, by_page=False):
    """The card's fields `data` after a write, with the History the card had (`held`) and the lines that `written`, the fields of the write, adds to it.
    `by_page`: a press of the person's, which may be {"remove": {at, text}}."""
    lines, fields = lines_of(held), {key: value for key, value in data.items() if key != "history"}
    if "history" in written:
        wanted = written["history"]
        lines = without(lines, wanted["remove"], by_page) if isinstance(wanted, dict) and "remove" in wanted else with_new(lines, wanted, now)
    return dict(fields, history=lines) if lines else fields


def without(lines, gone, by_page):
    if not by_page:
        raise Refused(403, "only the person deletes a line of a card's History, on the board's page")
    if not isinstance(gone, dict):
        raise Refused(400, "remove is the line, {at, text}")
    return [line for line in lines if (line["at"], line["text"]) != (gone.get("at"), gone.get("text"))]


def with_new(lines, wanted, now):
    """The lines with the new ones after them. A line that is there already, as it stands or the same words again, is not added twice: a card can be written
    whole, and a write can be sent again."""
    wanted = [wanted] if isinstance(wanted, str) else wanted
    if not isinstance(wanted, list):
        raise Refused(400, "history is the text of a new line, or a list of them: lines are only added")
    texts = [line["text"] for line in lines]
    for entry in wanted:
        if isinstance(entry, dict) and entry in lines:
            continue
        if not isinstance(entry, str) or not entry.strip():
            raise Refused(400, "a new line of the History is a text. The server gives it its time, and the lines that are there cannot be changed")
        text = one_line(entry)
        if len(text) > LINE_MAX:
            raise Refused(400, "a line of the History has at most " + str(LINE_MAX) + " characters, and this one has " + str(len(text)) + ": " + text[:60] + "...")
        if text not in texts:
            lines, texts = lines + [{"at": now, "text": text}], texts + [text]
            if len(lines) > LINES_MAX:
                raise Refused(409, "the card's History has " + str(LINES_MAX) + " lines, the most it can have")
    return lines


def chosen(item):
    """The option the person chose on a decision an agent asked for, or "". Not on one the board asks for itself, nor for an agent whose turns it runs."""
    options, choice = item.get("options"), item.get("choice")
    asked = (item.get("kind") or "decision") == "decision" and item.get("askedBy") not in ("you", "team") and not item.get("drive") and not item.get("goOn")
    return choice if asked and item.get("status") in ("answered", "closed") and isinstance(options, list) and isinstance(choice, str) and choice in options else ""


def decision_line(item, item_id, lines, now):
    """The line for this answer, or None when the last line about the ask says it already."""
    said = [line["text"] for line in lines if line.get("item") == item_id]
    title, choice = one_line(item.get("title")), cut(one_line(chosen(item)), CHOICE_MAX)

    def words(decided):
        if not title:
            return decided
        return cut(title, LINE_MAX - len(decided) - 2) + (" " if title[-1] in "?:.!" else ": ") + decided
    if said and said[-1] in (words(choice), words("now " + choice)):
        return None
    return {"at": now, "text": words("now " + choice if said else choice), "item": item_id}


def with_decisions(store, planned, now):
    """The batch with a line in the card's History for each ask that an answer of the person's in it decides, or decides otherwise than before.
    The card's version stays: an answer must not refuse a write that a session pinned to it, and that write cannot lose the line (`kept`)."""
    written = {doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}
    changed = {}
    for collection, item_id, doc in planned:
        if collection != "items" or doc is None:
            continue
        item, before = doc["data"], (store.docs["items"].get(item_id) or {"data": {}})["data"]
        card_id = item.get("stream")
        card = changed.get(card_id) or (written[card_id] if card_id in written else store.docs["streams"].get(card_id))
        if card is None or not chosen(item) or chosen(item) == chosen(before):
            continue
        lines = lines_of(card["data"])
        line = decision_line(item, item_id, lines, now)
        if line:
            changed[card_id] = dict(card, data=dict(card["data"], history=lines + [line]))
    return [(collection, doc_id, changed.pop(doc_id, doc) if collection == "streams" else doc) for collection, doc_id, doc in planned] + [("streams", card_id, card) for card_id, card in changed.items()]


# What left the Summary, for the reminder of board.py check.

def texts_of(blocks):
    """The lines of text in a card's blocks, each once."""
    return {line.strip() for line in snapshot.blocks_to_md(blocks) if any(letter.isalnum() for letter in line)}


def has_left(before, after):
    """Whether the Summary before had a line that the one after has not."""
    return bool(texts_of(before) - texts_of(after))


def reminder(card, now, for_hours=24):
    """What check says of a card whose Summary was written anew without a line in the History since, or "". A day later it is too late to ask."""
    left = parse_time(card.get("blocksLeftAt"))
    if left is None or card.get("archived") or not 0 <= (now - left).total_seconds() < for_hours * 3600:
        return ""
    own = [parse_time(line["at"]) for line in lines_of(card) if not line.get("item")]
    if any(at and at >= left for at in own):
        return ""
    return "its Summary was written anew at " + str(card["blocksLeftAt"])[11:16] + " UTC and some of it is gone. What of that still matters goes to the History: {\"history\": \"one line\"} in an update of the card."


# board.py read.

def fitting(lines, room):
    """(the first of these lines that fit into the room together, how many did not)."""
    found = []
    for line in lines:
        room -= len(line) + 1
        if room < 0:
            break
        found.append(line)
    return found, len(lines) - len(found)


# A file's path in a text, as the page finds one (board.html FILE_EXT and pathAtStart).
FILE_EXT = "md|py|html|jsonl|json|txt|sh|toml|yaml|yml|log|js|mjs|ts|tsx|jsx|css|scss|csv|tsv|sql|ini|cfg|conf|xml|ipynb|patch|diff|pdf|png|jpg|jpeg|gif|webp|svg|docx|xlsx|pptx"
PATH = re.compile(r"(?<![\w/.:@~+-])(?:~|\.{1,2})?/?(?:[\w.@+-]+/)*[\w@+-][\w.@+-]*\.(?:" + FILE_EXT + r")(?![\w/-])", re.IGNORECASE)
ADDRESS = re.compile(r"https?://\S+", re.IGNORECASE)


def is_path(word):
    if word[0] in "~./":
        return True
    first = word.split("/")[0]
    return "." not in first if "/" in word else bool(re.search(r"[_\d-]", word[:word.rindex(".")]))


def paths_in(text):
    return [word for word in PATH.findall(ADDRESS.sub(" ", str(text or ""))) if is_path(word)]


def files_named(card, items, talk):
    """The paths of the files that a card's texts name, each once: those of the Summary and the History first, then the newest of its asks and its chat."""
    texts = snapshot.blocks_to_md(card.get("blocks")) + [line["text"] for line in reversed(lines_of(card))] + [card.get(field) for field in ("next", "running", "news", "summary")]
    texts += [text for item in reversed(items) if item.get("status") in ("open", "answered") for text in [item.get("title")] + snapshot.blocks_to_md(item.get("blocks"))]
    texts += [line.get("text") for line in reversed(talk)]
    return list(dict.fromkeys(path for text in texts for path in paths_in(text)))


def part(title, lines, more=""):
    return ["", "## " + title] + lines + ([more] if more else [])


def stamp(at):
    return str(at or "")[:16].replace("T", " ")


def card_text(board, card, agent_of, sent=()):
    """The card as one text of at most READ_MAX characters, for a session that takes it up: how it stands, the Summary, the open asks, the History, the last lines
    of the chat, and the files it names. `board`: each collection's documents as an agent sees them. `agent_of(line)`: who wrote a line of the agent's. `sent`: the paths of
    the files the person sent on it. What had no room is counted, with the command that prints it."""
    items = sorted((item for item in board["items"] if item.get("stream") == card["id"]), key=lambda item: item.get("n") or 0)
    talk = sorted((line for line in board["talk"] if line.get("stream") == card["id"]), key=lambda line: str(line.get("at") or ""))
    head = ["# " + cut(" ".join(part for part in (label_of(card), str(card.get("title") or card["id"])) if part), 200) + " (" + card["id"] + ")", "State: " + board_items.state_words(card, items, "idle")]
    head += [name + ": " + cut(one_line(card[key]), FIELD_ROOM) for name, key in (("In one line", "summary"), ("Running", "running"), ("Blocked", "blocked"), ("Next", "next"), ("Waits on", "waitingOn"), ("Due", "due"), ("Deadline", "deadline")) if card.get(key)]
    whole = "board.py get streams " + card["id"]

    summary = "\n".join(snapshot.blocks_to_md(card.get("blocks"))).strip()
    head += part("Summary", [cut(summary, SUMMARY_ROOM) or "None yet."], "(Cut. Whole: " + whole + ")" if len(summary) > SUMMARY_ROOM else "")

    asks = [ask_line(item, card) for item in items if item.get("status") in ("open", "answered") and (item.get("askedBy") != "you" or item["status"] == "answered")]
    shown, more = fitting(asks, ASKS_ROOM)
    head += part("Open asks", shown or ([] if asks else ["None."]), "(" + str(more) + " more: board.py query items stream=" + card["id"] + ")" if more else "")

    for most in CHAT_CUTS:
        shown, more = fitting([chat_line(line, agent_of, most) for line in talk[-CHAT_LINES:]][::-1], CHAT_ROOM)
        if not more:
            break
    tail = part("Chat, the last " + str(len(shown)) + " of " + str(len(talk)) + " lines", shown[::-1], "(All: board.py query talk stream=" + card["id"] + ")" if len(talk) > len(shown) else "") if talk else []
    files = ["- " + path for path in list(sent) + files_named(card, items, talk)]
    shown, more = fitting(files, FILES_ROOM)
    tail += part("Files it names", shown, "(" + str(more) + " more)" if more else "") if files else []

    lines = ["- " + stamp(line["at"]) + " " + line["text"] for line in lines_of(card)][::-1]
    room = READ_MAX - len("\n".join(head + tail)) - 150  # the heading, and the line on what had no room
    shown, more = fitting(lines, room)
    history = part("History, oldest first", shown[::-1] or ["None yet."], "(" + str(more) + " older: " + whole + ")" if more else "")
    return cut("\n".join(head + history + tail), READ_MAX)


def ask_line(item, card):
    name = board_items.ask_id(item, card) or item["id"]
    if item.get("status") == "answered":
        answer = ": ".join(str(item[key]) for key in ("choice", "reply") if item.get(key))
        return "- " + name + " answered by the person, not closed yet: " + cut(one_line(item.get("title")), 150) + " > " + cut(one_line(answer), 250)
    options = " / ".join(str(option) for option in item.get("options") or [])
    return "- " + name + ": " + cut(one_line(item.get("title")), 250) + (" [" + cut(options, 150) + "]" if options else "")


def chat_line(line, agent_of, most):
    who = {"claude": agent_of(line), "team": str((line.get("by") or {}).get("name") or "A teammate"), "board": "The board"}.get(line.get("who"), "The person")
    return "- " + stamp(line.get("at")) + " " + who + ": " + cut(one_line(line.get("text")), most)
