"""The one line a session pushes to the person's phone (the skill's "Phone push"), built from the board's data files
by `board.py push-text`. For new asks it names the cards in the board's order and, unless
meta/settings.pushNumbersOnly is true, the readable id and the title of the first ask. For cards done, result cards, parked cards due and
blocked cards an event woke (unblocked), it pushes only the kinds meta/settings.pushKinds turns on (new asks always
push). The phone page's link ends the line
while the page is published, and the title is cut first to make room for it: the whole line stays under 200
characters.
"""

import board_items
import board_share
import mirror

LIMIT = 199  # under 200 characters
# The kinds of push besides new asks, each off unless meta/settings.pushKinds turns it on, and their word.
CARD_KINDS = {"results": "result", "done": "done", "due": "due", "unblocked": "unblocked"}
# The kind "quota", a limit about to be used up, is of no card: board_usage.push_line.


def settings_of(board):
    return next((m for m in board["meta"] if m["id"] == "settings"), {})


def with_title(head, title, link, settings):
    """head, then ": <title>" cut to fit, then the link, under LIMIT. The title goes first when room runs out, then the
    link."""
    tail = " " + link if link and len(head) + 1 + len(link) <= LIMIT else ""
    room = LIMIT - len(head) - len(": ") - len(tail)
    if settings.get("pushNumbersOnly") is True or not title or room < 10:
        return head + tail
    return head + ": " + (title if len(title) <= room else title[:room - 3].rstrip() + "...") + tail


def push_text(board, item_ids, link="", finished=()):
    """The push for these items, or "" when none of them is an open ask of the session's on a card under You
    (mirror.place_of: whatever its state, but done or archived). `finished`: the ids of cards that are done beside them, named after them
    as far as there is room."""
    wanted = set(item_ids)
    asks = [item for item in board["items"]
            if item["id"] in wanted and item.get("status") == "open" and item.get("askedBy") != "you" and not board_items.is_read_ask(item)
            and not board_items.is_teammates(item)]
    cards = [card for card, _ in mirror.open_cards(board)
             if mirror.place_of(card, board["items"]) == "you" and any(ask.get("stream") == card["id"] for ask in asks)]
    if not cards:
        return ""

    labels = [mirror.card_label(card) or "a card" for card in cards]
    head = names(labels)
    for card in board["streams"]:
        done = ", " + (mirror.card_label(card) or "a card") + " done"
        if card["id"] in finished and card not in cards and len(head) + len(done) <= LIMIT:
            head += done
    first_card = [ask for ask in asks if ask.get("stream") == cards[0]["id"]]
    first = min(first_card, key=lambda ask: ask.get("order") or 0)
    ask = board_items.ask_id(first, cards[0])
    title = " ".join(((ask + " " if ask else "") + str(first.get("title") or "")).split())
    return with_title(head, title, link, settings_of(board))


def wake_items(board, item_ids):
    """{item id: card id} of the items among these that woke a card from blocked: the hub's item on a tracking card,
    and the unblock item of a card blocked by a card. They push as the card's kind unblocked, not as asks."""
    cards = {card["id"]: card for card in board["streams"]}
    wanted = set(item_ids)
    woken = {}
    for item in board["items"]:
        card = cards.get(item.get("stream"))
        if item["id"] in wanted and item.get("askedBy") == "team" and card is not None:
            tracking = isinstance(card.get("team"), dict) and isinstance(card["team"].get("track"), dict)
            if tracking or (isinstance(card.get("blockedBy"), dict) and not board_items.is_teammates(item)):
                woken[item["id"]] = card["id"]
    return woken


def is_result(card, cards):
    """A run's card: the server's own runs say so on it (`run`), a session's card is numbered under a card that runs on a schedule."""
    parent = cards.get(card.get("parent")) or {}
    return board_share.is_run_result(card) or isinstance(parent.get("repeat"), dict)


def card_kind(card, cards):
    """results for a run's result card (`cards`: every card by its id), done for a card done, due for a parked card,
    unblocked for a card an event woke from blocked (a tracking card or a card the person blocked by a card, now you), else
    None. A card its session blocked is never woken to `you`: it asks something, and keeps its wait beside that."""
    tracking = isinstance(card.get("team"), dict) and isinstance(card["team"].get("track"), dict)
    blocked_by = card.get("blockedBy")
    if card.get("state") == "you" and (tracking or isinstance(blocked_by, dict) and blocked_by.get("by") != "session"):
        return "unblocked"
    if is_result(card, cards):
        return "results"
    if card.get("state") == "done":
        return "done"
    if card.get("state") == "parked":
        return "due"
    return None


def card_push_text(board, card_ids, link="", results=()):
    """The push for these cards, in the order given: "W35 done, W63.1 result: <the first card's title>", only the kinds
    meta/settings.pushKinds turns on, or "" when none is, but always those of `results`, whose recurring card is ticked. Team cards are left out, except a tracking card unblocked."""
    settings = settings_of(board)
    kinds = settings.get("pushKinds") if isinstance(settings.get("pushKinds"), dict) else {}
    found = {card["id"]: card for card in board["streams"]}
    # A card its session finished pushes as done: it is, and waits only for the person's Read.
    finished = {item.get("stream") for item in board["items"] if item.get("status") == "open" and board_items.is_finish_ask(item)}
    kinds_of = {card_id: "results" if card_id in results else "done" if card_id in finished else card_kind(card, found) for card_id, card in found.items()}
    cards = [found[card_id] for card_id in dict.fromkeys(card_ids) if card_id in found]
    cards = [card for card in cards if not card.get("archived") and (card.get("team") is None or kinds_of[card["id"]] == "unblocked")
             and kinds_of[card["id"]] and (kinds.get(kinds_of[card["id"]]) is True or card["id"] in results)]
    if not cards:
        return ""
    words = [(mirror.card_label(card) or "a card") + " " + CARD_KINDS[kinds_of[card["id"]]] for card in cards]
    head = ", ".join(words)
    while len(head) > LIMIT - 20 and len(words) > 1:
        words = words[:-1]
        head = ", ".join(words) + " and more"
    title = " ".join(str(cards[0].get("title") or "").split())
    return with_title(head, title, link, settings)


def names(labels):
    """"W35 needs you" or "W35, W41 need you"; past the limit, as many labels as fit and how many more."""
    for shown in range(len(labels), 0, -1):
        more = len(labels) - shown
        text = ", ".join(labels[:shown]) + (" and " + str(more) + " more" if more else "")
        text += " needs you" if len(labels) == 1 else " need you"
        if len(text) <= LIMIT:
            return text
    return str(len(labels)) + " cards need you"
