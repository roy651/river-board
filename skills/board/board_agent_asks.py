"""The phone push for an agent the board runs (board_driver.py: IBM Bob, Antigravity, Codex): what it asks the person, and a card it finished.

Such an agent has no tool that pushes, and neither has the board's server. So the server marks each of its asks as waiting for its
push: `agentAskAt`, the time it opened, and `pushedAt` null. The home session's waiter wakes for those nobody pushed, where that
session is one of Claude Code: only its sessions have a waiter. board.py push-text gives one line for all of them and stamps
`pushedAt`. A finished card counts only when the person ticked the push for cards done.

The waiter lets WAKE_AFTER pass, so that several asks of one turn make one push, and does not wake while the person is at the
board's page. What they read or answered there needs no push. With no such session listening an ask waits, and is dropped after
PUSH_WITHIN."""

import os
from datetime import timedelta

import board_items
import board_waits
from board_doctor import parse_time

PUSH_WITHIN = timedelta(hours=12)
WAKE_AFTER = timedelta(seconds=float(os.environ.get("RIVER_BOARD_ASK_WAKE_SECONDS", 20)))
TODO = ("An agent the board runs asks the person something or finished a card, and cannot push itself. Do as \"Phone push\" says for new asks: bring the phone page up to date "
        "when it is published, then send the line this prints with PushNotification, as it is, and nothing when it prints none. The answer is the person's alone. board.py push-text --session ")


def with_push(store, planned, now):
    """The batch with the mark on each ask of such an agent that opens in it. One that opens again after an answer is marked anew."""
    cards = {**store.docs["streams"], **{doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}}

    def marked(collection, doc_id, doc):
        if collection != "items" or doc is None or not is_ask(doc["data"]):
            return doc
        item, before = doc["data"], (store.docs["items"].get(doc_id) or {"data": {}})["data"]
        if before.get("status") == "open":
            kept = {key: before[key] for key in ("agentAskAt", "pushedAt") if is_marked(before) and key not in item}  # `set` writes the whole item
            return dict(doc, data=dict(item, **kept)) if kept else doc
        card = cards.get(item.get("stream"))
        if card is None or not (item.get("drive") or board_waits.is_driven(store, card)):
            return doc
        return dict(doc, data=dict(item, agentAskAt=now, pushedAt=None))
    return [(collection, doc_id, marked(collection, doc_id, doc)) for collection, doc_id, doc in planned]


def is_ask(item):
    """An open ask of a session's, or its finished card. Not a run's result, which has a push of its own (board_results), and not a digest to read."""
    return (item.get("status") == "open" and item.get("askedBy") == "claude" and "resultAt" not in item
            and (board_items.is_finish_ask(item) or not board_items.is_read_ask(item)))


def is_marked(item):
    return isinstance(item.get("agentAskAt"), str)


def waiting(board, now):
    """The (card, item) of each that waits for its push. `board` maps each collection to its documents' fields."""
    cards = {card["id"]: card for card in board["streams"]}
    reads = {doc["id"]: str(doc.get("at") or "") for doc in board["reads"]}
    kinds = next((doc.get("pushKinds") for doc in board["meta"] if doc["id"] == "settings"), None)
    done_ticked = isinstance(kinds, dict) and kinds.get("done") is True

    def waits(item):
        card, opened = cards.get(item.get("stream")), parse_time(item.get("agentAskAt"))
        if not is_marked(item) or not is_ask(item) or item.get("pushedAt") is not None or opened is None or now - opened > PUSH_WITHIN:
            return False
        if card is None or card.get("archived") or card.get("state") == "done" or card.get("team") is not None:  # the phone holds no team card
            return False
        if board_items.is_finish_ask(item) and not done_ticked:
            return False
        read = parse_time(max(str(card.get("readAt") or ""), reads.get(card["id"], "")))
        return read is None or read < opened
    return [(cards[item["stream"]], item) for item in board["items"] if waits(item)]


def is_due(item, now):
    return now - parse_time(item["agentAskAt"]) >= WAKE_AFTER
