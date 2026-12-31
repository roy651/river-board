"""A card's History: what was decided and what was learned on it, in lines that stay when the Summary is written anew.

`history` on a card is a list of {at, text, item, private}. `item` is there on a line that came in by itself from an ask the person answered:
the ask's title and the option they chose, never the words they typed, since the team sees the History as it sees the Summary. When they take the
choice back, a line says that too: of the lines about one ask the newest counts. `private` is there on a line that was written while the card was private
(board_private.mark_history). It stays on this board, also when the card becomes public.

Lines are only added. A write names the new ones, `{"history": "text"}` or a list of texts, and the board's server puts them after those that
are there (`kept`), so of two sessions that write at once both keep their lines, and so does a card written whole. Only the person takes a line away, on the page."""

import board_items
import snapshot
from board_cards import Refused, parse_time

LINE_MAX = 400       # characters of a line
LINES_MAX = 300      # lines of a card, beyond which only the person's answers come in
CHOICE_MAX = 150     # characters of the chosen option on a line
BACK = "taken back"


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
    `by_page`: a press of the person's, which may be {"remove": {at, text, item}}."""
    lines, fields = lines_of(held), {key: value for key, value in data.items() if key != "history"}
    if "history" in written:
        wanted = written["history"]
        lines = without(lines, wanted["remove"], by_page) if isinstance(wanted, dict) and "remove" in wanted else with_new(lines, wanted, now)
    return dict(fields, history=lines) if lines else fields


def without(lines, gone, by_page):
    if not by_page:
        raise Refused(403, "only the person deletes a line of a card's History, on the board's page")
    if not isinstance(gone, dict):
        raise Refused(400, "remove is the line, {at, text}, with its item when it has one")
    alike = [line for line in lines if (line["at"], line["text"]) == (gone.get("at"), gone.get("text"))]
    found = next((line for line in alike if line.get("item") == gone.get("item")), alike[0] if alike else None)  # two asks with one title, answered at once, are told apart by it
    return [line for line in lines if line is not found]


def is_old_line(entry):
    """Whether this is a line as the server gave it once: a session writes a card whole as it read it, and the person may have deleted the line since."""
    return isinstance(entry, dict) and parse_time(entry.get("at")) is not None and isinstance(entry.get("text"), str)


def left_out(wanted, card):
    """What a write says of the lines it sent as old ones that are not on the card, or "": they were not added, and one that was meant as new must not be lost in silence."""
    there = {(line["at"], line["text"]) for line in lines_of(card)}
    gone = [entry for entry in wanted if is_old_line(entry) and (entry["at"], entry["text"]) not in there] if isinstance(wanted, list) else []
    return "" if not gone else (str(len(gone)) + " line" + (" of the History you sent is" if len(gone) == 1 else "s of the History you sent are") + " not on the card and "
                                + ("was" if len(gone) == 1 else "were") + " not added: the person deleted them, or you meant a new one, which is a plain text without a time.")


def with_new(lines, wanted, now):
    """The lines with the new ones after them. A line that is there already, as it stands or the same words again, is not added twice: a card can be written
    whole, and a write can be sent again. An old line that is not there any more does not come back (`left_out` says so)."""
    wanted = [wanted] if isinstance(wanted, str) else wanted
    if not isinstance(wanted, list):
        raise Refused(400, "history is the text of a new line, or a list of them: lines are only added")
    texts = [line["text"] for line in lines]
    for entry in wanted:
        if is_old_line(entry):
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


def taken_back(item, before):
    """Whether the choice this ask had is none any more: the person took it off, or the ask is open again."""
    return bool(chosen(before)) and not chosen(item) and (item.get("choice") != before.get("choice") or item.get("status") not in ("answered", "closed"))


def back_line(item, before, item_id, lines, now):
    """The line that says so, or None when no line about the ask is there. It is as private as the line it is about."""
    last = next((line for line in reversed(lines) if line.get("item") == item_id), None)
    title = one_line(item.get("title") or before.get("title"))
    text = cut(title, LINE_MAX - len(BACK) - 2) + (" " if title[-1:] in ("?", ":", ".", "!") else ": ") + BACK if title else BACK
    return None if last is None or last["text"] == text else dict({"at": now, "text": text, "item": item_id}, **({"private": True} if last.get("private") else {}))


def with_decisions(store, planned, now):
    """The batch with a line in the card's History for each ask that an answer of the person's in it decides, decides otherwise than before, or leaves undecided again.
    The card's version stays: an answer must not refuse a write that a session pinned to it, and that write cannot lose the line (`kept`)."""
    written = {doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}
    changed = {}
    for collection, item_id, doc in planned:
        if collection != "items" or doc is None:
            continue
        item, before = doc["data"], (store.docs["items"].get(item_id) or {"data": {}})["data"]
        card_id = item.get("stream")
        card = changed.get(card_id) or (written[card_id] if card_id in written else store.docs["streams"].get(card_id))
        if card is None or not taken_back(item, before) and chosen(item) in ("", chosen(before)):
            continue
        lines = lines_of(card["data"])
        line = decision_line(item, item_id, lines, now) if chosen(item) else back_line(item, before, item_id, lines, now)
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
