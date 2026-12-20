"""The one line a session pushes to the person's phone when its turn left new asks (the skill's "Phone push"), built
from the board's data files by `board.py push-text <item ids>`. It names the cards in the board's order and, unless
meta/settings.pushNumbersOnly is true, the title of the first ask, in under 200 characters.
"""

import mirror

LIMIT = 199  # under 200 characters


def push_text(board, item_ids):
    """The push for these items, or "" when none of them is an open ask of the session's on a card in state you."""
    wanted = set(item_ids)
    asks = [item for item in board["items"]
            if item["id"] in wanted and item.get("status") == "open" and item.get("askedBy") != "you"]
    cards = [card for card, _ in mirror.open_cards(board)
             if card.get("state") == "you" and any(ask.get("stream") == card["id"] for ask in asks)]
    if not cards:
        return ""

    labels = [mirror.card_label(card) or "a card" for card in cards]
    head = names(labels)
    settings = next((m for m in board["meta"] if m["id"] == "settings"), {})
    first_card = [ask for ask in asks if ask.get("stream") == cards[0]["id"]]
    title = " ".join(str(min(first_card, key=lambda ask: ask.get("order") or 0).get("title") or "").split())
    room = LIMIT - len(head) - len(": ")
    if settings.get("pushNumbersOnly") is True or not title or room < 10:
        return head
    return head + ": " + (title if len(title) <= room else title[:room - 3].rstrip() + "...")


def names(labels):
    """"W35 needs you" or "W35, W41 need you"; past the limit, as many labels as fit and how many more."""
    for shown in range(len(labels), 0, -1):
        more = len(labels) - shown
        text = ", ".join(labels[:shown]) + (" and " + str(more) + " more" if more else "")
        text += " needs you" if len(labels) == 1 else " need you"
        if len(text) <= LIMIT:
            return text
    return str(len(labels)) + " cards need you"
