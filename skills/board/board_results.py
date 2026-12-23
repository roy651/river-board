"""The phone push of a recurring card's result, for a card whose `repeat.push` the person ticked.

The board's server cannot push: only a session has the tool. So when a run opens a result card, or adds its findings to one,
the server marks the run's ask as waiting for its push: `resultAt`, the time, and `pushedAt` null. board.py push-text gives the
line and stamps `pushedAt`, so that a result is pushed once, whoever asks for the line first. The session whose run it was does
so at the end of its turn. The home session's waiter wakes only for a result still not pushed after WAKE_AFTER: a digest's, which
no session wrote, or one whose session ended. With no session listening it waits, until the person has read the card or it is
older than PUSH_WITHIN."""

import os
from datetime import timedelta

import board_share
from board_doctor import parse_time

PUSH_WITHIN = timedelta(hours=12)
WAKE_AFTER = timedelta(seconds=float(os.environ.get("RIVER_BOARD_RESULT_WAKE_SECONDS", 180)))


def with_push(store, planned, now):
    """The batch with the mark on each ask of a run it makes, under a recurring card that is ticked. A digest with nothing in it
    (`run.quiet`) has nothing for the person."""
    cards = {**store.docs["streams"], **{doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}}

    def data_of(card_id):
        return (cards.get(card_id) or {"data": {}})["data"]

    def marked(collection, doc_id, doc):
        if collection != "items" or doc is None or doc_id in store.docs["items"]:
            return doc
        item, card = doc["data"], data_of(doc["data"].get("stream"))
        repeat = data_of(card.get("parent")).get("repeat")
        found = item.get("runFindings") is True and item.get("status") == "open" and isinstance(repeat, dict) and repeat.get("push") is True
        quiet = board_share.is_run_result(card) and card["run"].get("quiet") is True
        return dict(doc, data=dict(item, resultAt=now, pushedAt=None)) if found and not quiet else doc
    return [(collection, doc_id, marked(collection, doc_id, doc)) for collection, doc_id, doc in planned]


def is_result(item):
    return isinstance(item.get("resultAt"), str)


def waiting(board, now):
    """The (card, item) of each result that waits for its push. `board` maps each collection to its documents' fields."""
    cards = {card["id"]: card for card in board["streams"]}
    reads = {doc["id"]: str(doc.get("at") or "") for doc in board["reads"]}

    def waits(item):
        card, made = cards.get(item.get("stream")) or {}, parse_time(item.get("resultAt"))
        if not is_result(item) or item.get("pushedAt") is not None or item.get("status") != "open" or made is None or now - made > PUSH_WITHIN:
            return False
        if card.get("archived") or card.get("state") == "done" or ((cards.get(card.get("parent")) or {}).get("repeat") or {}).get("push") is not True:
            return False
        read = parse_time(max(str(card.get("readAt") or ""), reads.get(card["id"], "")))
        return read is None or read < made
    return [(cards[item["stream"]], item) for item in board["items"] if waits(item)]


def made_at(item):
    return parse_time(item["resultAt"])
