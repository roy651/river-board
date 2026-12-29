"""Card numbers, shared by the board's server, board.py and the team link (board_team.py): a card's label, the next
sub under a number, the batch that moves a card under another card, and the batch that moves a card to another
session. Also Refused, the error the server answers
with, kept here so every module that the server loads raises the same class."""

from datetime import datetime, timezone


# The states of a card. The page groups the cards by them; a card without one is idle.
STATES = ("you", "running", "blocked", "idle", "parked", "done", "incoming")


def state_problem(state):
    """What is wrong with a card's state, with what to write in its place, or None."""
    if state is None or state in STATES:
        return None
    return ("the board does not know the state " + repr(state) + ". A state is one of " + ", ".join(STATES) + ". The agent works on it: running. "
            "The person has to act: you. It waits for a person or a card: blocked")


class Refused(Exception):
    """A request the server turns down, with the HTTP status to answer."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def parse_time(text):
    """An ISO time as a UTC datetime, or None. A time without a zone counts as UTC."""
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_on_ice(data):
    """A card in the ice box (board_ice.py): archived, with the time it went there."""
    return data.get("archived") is True and isinstance(data.get("onIce"), str)


def recurring(doc):
    """A card's repeat when it is a recurring card, else None."""
    return doc["data"].get("repeat") if isinstance(doc["data"].get("repeat"), dict) else None


def next_sub(cards, no, parent):
    """The next sub under the number `no`: one more than every sub any card with that number holds, and than the
    highest sub the parent ever gave (see last_sub_write), so no label is given twice, also after a child is deleted."""
    kept = [parent["data"].get("lastSub"), (recurring(parent) or {}).get("lastSub")] if parent else []
    taken = [doc["data"].get("sub") for doc in cards.values() if doc["data"].get("no") == no] + kept
    return max([sub for sub in taken if whole(sub)] + [0]) + 1


def last_sub_write(parent, sub):
    """The parent's update that keeps `sub` as the highest sub given under it, pinned on the parent's version. A card
    keeps it in one place: a recurring card in repeat.lastSub, where its runs read and write it, any other card in
    lastSub."""
    data = {"repeat": {"lastSub": sub}} if recurring(parent) else {"lastSub": sub}
    return {"op": "update", "collection": "streams", "doc_id": parent["id"], "data": data, "if_version": parent["version"]}


def next_number(cards, meta):
    """The next card number, and the write of meta/board.lastNo that takes it, pinned on meta/board's version. `meta`
    is meta/board's document or None."""
    counter = meta["data"].get("lastNo") if meta else 0
    highest = max((doc["data"]["no"] for doc in cards.values() if whole(doc["data"].get("no"))), default=0)
    no = max(counter if whole(counter) else 0, highest) + 1
    if meta:
        return no, {"op": "update", "collection": "meta", "doc_id": "board", "data": {"lastNo": no}, "if_version": meta["version"]}
    return no, {"op": "set", "collection": "meta", "doc_id": "board", "data": {"lastNo": no}}


def label_of(data):
    """A card's label, W<no> or W<no>.<sub>, or "" for a card without a number."""
    no, sub = data.get("no"), data.get("sub")
    if not whole(no):
        return ""
    return "W" + str(no) + ("." + str(sub) if whole(sub) else "")


def move_under_writes(cards, card_id, parent_id):
    """The batch that moves a card under another card, and what it does. `cards` maps each card's id to its document.

    The card gets parent, the parent's no, the next sub under that number, and formerNo, its label before the move
    (when it had one). Its children, and theirs, follow it: each gets the same no, a next sub of its own (so no two
    cards share a label) and its own formerNo. Every write is pinned on the version it was computed from, and so are
    the new parent, which keeps the highest sub given (last_sub_write, as new_child_card does), and the old parent,
    which gets an empty update that only checks its version. A card that comes back under the number it was moved
    away from takes back its old label (formerNo W9.1 under W9 gives W9.1 again) when no card holds it: only this card
    can have held that label, since every other card under W9 got a sub above the parent's highest. A team note's card
    (one with `team`) and its children take the parent's owner and area, so the note shows in that card's tab. Refuses
    a card or parent that does not exist, a parent without a number, a move under the card itself or one of its
    children, and a move under the parent the card already has."""
    card, parent = cards.get(card_id), cards.get(parent_id)
    if card is None:
        raise Refused(404, "no card " + card_id)
    if parent is None or not whole(parent["data"].get("no")):
        raise Refused(400, "no card " + parent_id + " with a number to move under")
    moving, index = [card], 0
    while index < len(moving):  # the card, then its children, then theirs: each after its own parent
        moving += [doc for doc in cards.values() if doc["data"].get("parent") == moving[index]["id"]]
        index += 1
    if parent_id in {doc["id"] for doc in moving}:
        raise Refused(400, "a card cannot move under itself or one of its own children")
    if card["data"].get("parent") == parent_id:
        raise Refused(400, card_id + " is already under " + parent_id)

    no = parent["data"]["no"]
    last = next_sub(cards, no, parent) - 1
    back = old_sub(cards, card, no)
    if back:  # the parent's highest stays at least the label given back, so no later card takes it again
        last = max(last, back)
    writes, moved = [], []
    team_note = isinstance(card["data"].get("team"), dict)
    for doc in moving:
        if doc is card and back:
            sub = back
        else:
            last += 1
            sub = last
        fields = {"no": no, "sub": sub}
        if doc is card:
            fields.update(leaves_the_team(card), parent=parent_id)
        if label_of(doc["data"]):
            fields["formerNo"] = label_of(doc["data"])
        if team_note:
            fields["owner"] = parent["data"].get("owner")
            if parent["data"].get("area") or doc["data"].get("area"):
                fields["area"] = parent["data"].get("area")
        writes.append({"op": "update", "collection": "streams", "doc_id": doc["id"], "data": fields, "if_version": doc["version"]})
        moved.append({"id": doc["id"], "no": no, "sub": sub, "formerNo": fields.get("formerNo")})
    writes.append(last_sub_write(parent, last))
    old_parent = cards.get(card["data"].get("parent"))
    if old_parent is not None:
        writes.append({"op": "update", "collection": "streams", "doc_id": old_parent["id"], "data": {}, "if_version": old_parent["version"]})
    return writes, moved


def old_sub(cards, card, no):
    """The sub of the card's old label under the number `no` (formerNo W<no>.<sub>) when no card holds that label now,
    else None."""
    former = str(card["data"].get("formerNo") or "")
    head, _, sub = former.partition(".")
    if head != "W" + str(no) or not sub.isdigit():
        return None
    taken = any(doc["data"].get("no") == no and doc["data"].get("sub") == int(sub) for doc in cards.values())
    return None if taken else int(sub)


def move_out_writes(cards, meta, card_id):
    """The batch that moves a card out one level, and what it does. `cards` maps each card's id to its document;
    `meta` is meta/board's document or None.

    A card under a card that is itself under another moves under that one (move_under_writes). A card under a top card
    becomes a top card: it takes back its own number from before it was moved under (formerNo, such as W57) when it had
    one and no card holds that number now, else the next number (next_number, which takes it in meta/board). It loses
    parent and sub, and its formerNo becomes its label before the move. Its children, and theirs, follow it: each gets
    the new number, a next sub of its own and its own formerNo, and the card keeps the highest sub given. Every write
    is pinned on the version it was computed from, and so is the old parent, which gets an empty update. Refuses a
    card that does not exist and a card that is not under a card."""
    card = cards.get(card_id)
    if card is None:
        raise Refused(404, "no card " + card_id)
    parent = cards.get(card["data"].get("parent"))
    if parent is None:
        raise Refused(400, card_id + " is not under a card")
    if parent["data"].get("parent") in cards:
        return move_under_writes(cards, card_id, parent["data"]["parent"])

    moving, index = [card], 0
    while index < len(moving):  # the card, then its children, then theirs: each after its own parent
        moving += [doc for doc in cards.values() if doc["data"].get("parent") == moving[index]["id"]]
        index += 1
    former = str(card["data"].get("formerNo") or "")
    old = int(former[1:]) if former[:1] == "W" and former[1:].isdigit() else None
    writes = []
    if old is not None and not any(doc["data"].get("no") == old for doc in cards.values()):
        no = old
    else:
        no, counter = next_number(cards, meta)
        writes.append(counter)

    last = next_sub(cards, no, card) - 1
    moved, card_fields = [], None
    for doc in moving:
        fields = {"no": no}
        if doc is card:
            fields.update(parent=None, sub=None)
            card_fields = fields
        else:
            last += 1
            fields["sub"] = last
        if label_of(doc["data"]):
            fields["formerNo"] = label_of(doc["data"])
        writes.append({"op": "update", "collection": "streams", "doc_id": doc["id"], "data": fields, "if_version": doc["version"]})
        moved.append({"id": doc["id"], "no": no, "sub": fields.get("sub"), "formerNo": fields.get("formerNo")})
    if len(moving) > 1:  # the card keeps the highest sub given under it, in its own write (a batch names it once)
        card_fields.update({"repeat": dict(recurring(card), lastSub=last)} if recurring(card) else {"lastSub": last})
    writes.append({"op": "update", "collection": "streams", "doc_id": parent["id"], "data": {}, "if_version": parent["version"]})
    return writes, moved


def leaves_the_team(card):
    """The fields that make a card with what the person asked the team (role asked) one like any other, once they move it to a board or
    under a card. It stays private, and its wait stays on it."""
    team = card["data"].get("team")
    return {"team": None} if isinstance(team, dict) and team.get("role") == "asked" else {}


def move_session_writes(cards, card_id, session, home, now):
    """The batch of the page's "Move to session...": the card's owner becomes `session`, and an answered item of kind
    `moved` on the card wakes that session's waiter, which wakes for an answered item not seen on a card it owns. A
    card with no owner is the home session's. `now` is the move's time, a UTC datetime. Refuses a card that is not on
    the board, an archived card, an incoming team note (it belongs to no session until the person takes it), a name
    that is not a session name, and the session the card belongs to already. Only the card itself moves, not its
    sub-cards or result cards."""
    card = cards.get(card_id)
    if card is None:
        raise Refused(404, "no card " + card_id)
    if card["data"].get("archived"):
        raise Refused(400, "an archived card moves to no session")
    if card["data"].get("state") == "incoming":
        raise Refused(400, "an incoming team note belongs to no session until it is taken")
    if not isinstance(session, str) or not session.strip() or len(session) > 200:
        raise Refused(400, "session must be a session name of 1 to 200 characters")
    old = card["data"].get("owner") or home
    if session == old:
        raise Refused(409, "the card is the session " + session + "'s already")
    item = {"stream": card_id, "kind": "moved", "askedBy": "you", "title": "Moved to " + session + " from " + (old or "the home session"),
            "status": "answered", "order": int(now.timestamp() * 1000),
            "repliedAt": now.isoformat(timespec="milliseconds").replace("+00:00", "Z")}
    return [{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"owner": session}},
            {"op": "add", "collection": "items", "data": item}]
