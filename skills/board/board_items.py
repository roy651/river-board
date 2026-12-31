"""The readable id of an ask: `W20.10-D23` is the card's label, a letter for the item's kind and the item's number on its
card. Shared by the board's server, which writes the numbers, and by every place that shows or reads the id.

The number is the item's field `n`: 1, 2, 3 per card over all kinds, written by the server when the item is created and
never given twice on a card. meta/itemNumbers `last` keeps the highest number each card ever gave, so the number of an
item deleted or put on another card stays its own. The counter is not a field of the card, since each new item would
then move the card's version on and refuse the writes a session pinned to it. The id is put together where it is shown,
so an item follows its card's label, and a change of kind changes the letter only."""

import re

import board_notes
from board_cards import STATES, is_on_ice, label_of, parse_time, whole

LETTERS = {"decision": "D", "action": "A", "question": "Q"}  # any other kind shows without a letter: W12-5
COUNTERS = "itemNumbers"  # the document in `meta`
ASK_ID = re.compile(r"\s*(W\d+(?:\.\d+)?)-([A-Z]?)(\d+)\s*", re.IGNORECASE)


def ask_id(item, card):
    """The readable id of an item on its card, or "" when the item or the card has no number."""
    label = label_of(card) if card else ""
    if not label or not whole(item.get("n")):
        return ""
    return label + "-" + LETTERS.get(item.get("kind") or "decision", "") + str(item["n"])


# The asks with one button, Read, which makes the card done with no session (board_server.with_read_digests): the morning
# digest's, and the one of a card its session finished (board_waits.finish).
READ = "Read"
READ_TITLE = "Read this digest"
FINISHED = "Finished: "


def read_ask(card_id, at):
    return {"stream": card_id, "kind": "action", "askedBy": "claude", "title": READ_TITLE, "options": [READ], "runFindings": True,
            "status": "open", "order": 1, "at": at}


def finish_ask(card_id, text, at):
    return {"stream": card_id, "kind": "action", "askedBy": "claude", "title": FINISHED + text, "options": [READ], "finish": True,
            "status": "open", "order": 1, "at": at}


def is_finish_ask(item):
    return item.get("kind") == "action" and item.get("finish") is True and item.get("options") == [READ]


def is_read_ask(item):
    return is_finish_ask(item) or (item.get("kind") == "action" and item.get("runFindings") is True and item.get("options") == [READ])


def is_teammates(item):
    """What the person has with their team, for them alone: a teammate's note, an answer to one of theirs, also on a card of their own,
    or the wait for one (`note`, board_notes.is_wait). No session handles it, and it never leaves this machine for the phone page."""
    return item.get("askedBy") == "team" and (isinstance(item.get("by"), dict) or isinstance(item.get("note"), dict))


def parks_itself(card, items):
    """Whether an idle card shows as parked, since all there is to do on it waits for a teammate's answer: it has a wait, no open
    ask, and no reply its session has not dealt with. The page's rule (board.html parksItself). The stored state stays idle."""
    mine = [item for item in items if item.get("stream") == card["id"]]
    return (not card.get("archived") and (card.get("state") == "idle" or card.get("state") not in STATES or nobodys_move(card, items))
            and any(item.get("status") == board_notes.WAITING for item in mine)
            and not any(item.get("status") == "answered" or (item.get("status") == "open" and item.get("askedBy") != "you") for item in mine))


def waits_on(card, items):
    """The teammates whose answer the card waits for, in words, or ""."""
    notes = [item["note"] for item in items if item.get("stream") == card["id"] and item.get("status") == board_notes.WAITING and board_notes.is_wait(item)]
    return board_notes.and_words(list(dict.fromkeys(board_notes.wait_names(note) for note in notes))) if notes else ""


def moves_up(card, items):
    """Whether the card stands under You for its open asks alone: one that runs, is blocked, idle or parked and has an item
    open for the person. The page's rule (board.html movedUp). The card's stored state does not change."""
    return (not card.get("archived") and card.get("state") not in ("incoming", "you", "done")
            and any(item.get("stream") == card["id"] and item.get("status") == "open" and item.get("askedBy") != "you" for item in items))


def unseen(item):
    """A reply Claude has not read yet: Claude stamps seenAt when it reads one. Times are compared as times,
    and strictly: a session stamps the repliedAt it read, so an answer changed after that, also within the same second, is new
    again."""
    if item.get("status") != "answered":
        return False
    seen, replied = parse_time(item.get("seenAt")), parse_time(item.get("repliedAt"))
    return seen is None or (replied is not None and replied > seen)


def nobodys_move(card, items, asks=None):
    """Whether the card is stored as the person's move and nothing on it is: no open ask, no Read to press, and no reply on its way to the
    agent. So it is once the person closed the last ask by sending a note, which wakes no agent. It shows as idle until the agent writes a new state.
    The page's rule (board.html nobodysMove). `asks` as in `place`."""
    if card.get("archived") or card.get("state") != "you":
        return False
    mine = [item for item in items if item.get("stream") == card["id"]]
    shown = [item for item in (mine if asks is None else asks) if item.get("stream") == card["id"]]
    return not any(item.get("status") == "open" and item.get("askedBy") != "you" for item in shown) and not any(unseen(item) for item in mine)


def works_on_reply(card, items, asks=None):
    """Whether the card's agent has read a reply on it and not closed it yet. A card that is the person's for another ask stays theirs.
    The page's rule (board.html worksOnReply)."""
    mine = [item for item in items if item.get("stream") == card["id"]]
    others = [item for item in (mine if asks is None else asks) if item.get("stream") == card["id"] and item.get("status") == "open" and item.get("askedBy") != "you" and not is_finish_ask(item)]
    return any(item.get("status") == "answered" and not unseen(item) for item in mine) and not (card.get("state") == "you" and others)


def place(card, items, asks=None):
    """Where the card stands: the group the page has it in (board.html ownPlace), whatever state its agent stored. All that the server says of it goes by this: the
    digest, `check`, `status`, the phone's copy and what the team sees. `asks`: the open items that count as asks, where not all do (mirror.place_of)."""
    if moves_up(card, items if asks is None else asks):
        return "you"
    if works_on_reply(card, items, asks):
        return "running"
    if parks_itself(card, items):
        return "parked"
    if not card.get("archived") and card.get("state") == "blocked" and isinstance(card.get("team"), dict) and card["team"].get("track"):
        return "following"
    if nobodys_move(card, items, asks):
        return "idle"
    return card["state"] if card.get("state") in STATES else "idle"


def state_words(card, items, unknown):
    """The card's stored state for a line of text, or `unknown` without one, and where the page has it when that is elsewhere.
    A card in the person's backlog says that instead."""
    if is_on_ice(card):
        return "in the backlog since " + card["onIce"][:10]
    stands, state = place(card, items), str(card.get("state") or unknown)
    if stands == "parked" and state != "parked":
        return "parked, waits on " + waits_on(card, items)
    elsewhere = {"you": " (the person's move)", "running": " (shown under Running: a reply is read and not closed)"}
    if state == "you" and stands == "idle":
        return state + " (shown as idle: nothing on it waits for the person)"
    return state + (elsewhere.get(stands, "") if stands != state else "")


def takes_a_button_only(item):
    """An ask of an agent the board runs (`drive`, see board_driver.py) that is no question: one of its options is the whole
    answer, so the page and the phone show no box for words."""
    return bool(item.get("drive")) and item.get("kind") != "question"


def looks_like_ask_id(text):
    return isinstance(text, str) and ASK_ID.fullmatch(text) is not None


def find_item(text, cards, items):
    """The item a readable id names, or None. The letter is not compared: the label and the number name one item, and a
    kind can have changed since the id was written. `cards` and `items` are documents as fields with their id."""
    match = ASK_ID.fullmatch(text) if isinstance(text, str) else None
    if not match:
        return None
    on = {card["id"] for card in cards if label_of(card) == match.group(1).upper()}
    return next((item for item in items if item.get("stream") in on and item.get("n") == int(match.group(3))), None)


def counters_of(meta_doc):
    last = meta_doc["data"].get("last") if meta_doc else None
    return {card: n for card, n in last.items() if whole(n)} if isinstance(last, dict) else {}


def is_counters(data):
    return set(data) == {"last"} and isinstance(data["last"], dict) and all(whole(n) and n > 0 for n in data["last"].values())


def highest_given(card_id, counters, items):
    """The highest number the card gave: its counter. The numbers its items hold count too, for a counter that was lost
    with its file."""
    held = [item["data"]["n"] for item in items if item["data"].get("stream") == card_id and whole(item["data"].get("n"))]
    return max([counters.get(card_id, 0)] + held)


def doubled(items):
    """The items, given in the order they were created, whose number an earlier item of their card has too. Only an older
    server makes them, by putting an item on another card."""
    seen, later = set(), []
    for doc in items:
        place = (doc["data"].get("stream"), doc["data"].get("n"))
        if whole(place[1]) and place in seen:
            later.append(doc)
        seen.add(place)
    return later


def creation_order(items, talk, parse_time):
    """Items sorted by when they were created: their `at`, or the page's `order` (the time in ms), else their first
    transcript line, else the earliest other time they carry. One with no time at all comes first, by the session's
    order: only the oldest items have none."""
    first_line = {}
    for line in talk:
        item, at = line["data"].get("item"), parse_time(line["data"].get("at"))
        if item and at and (item not in first_line or at < first_line[item]):
            first_line[item] = at

    def created(doc):
        data, order = doc["data"], doc["data"].get("order")
        at = parse_time(data.get("at"))
        if at:
            return at.timestamp()
        if isinstance(order, (int, float)) and order > 1e11:
            return order / 1000
        if doc["id"] in first_line:
            return first_line[doc["id"]].timestamp()
        others = [parse_time(data.get(field)) for field in ("repliedAt", "answeredAt", "updatedAt")]
        return min((moment.timestamp() for moment in others if moment), default=0)

    def place(doc):
        order = doc["data"].get("order")
        return created(doc), order if isinstance(order, (int, float)) else 0, doc["id"]
    return sorted(items, key=place)
