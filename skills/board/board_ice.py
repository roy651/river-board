"""The person's own backlog: cards put aside without a date, and ideas that need no session yet. Until 0.59.1 the page called it "On ice", and the field, the
command and this file keep that name.

A card there is an archived card with one more field, `onIce`, the time it went there (board_cards.is_on_ice). So all that
leaves an archived card alone leaves it alone too: the waiter and the phone's push, `check`, the counts and the tabs' numbers,
the digest's lists, the phone page and the team. A board or a hub from before this field takes it for an archived card. The
page shows it in a drawer of its own. It comes back as `reopen` (board_waits) brings any archived card back, and a card that
comes back in another way loses the field with the write that does it (board_server.Store.plan).

Only the person puts a card there, on the page; board.py backlog (or ice) is for a session that they told to."""

import board_items
import board_notes
import board_waits
from board_cards import STATES, Refused, is_on_ice, next_number, recurring

IDEA_MAX = 2000
TITLE_MAX = 90       # as the new card's form has it
IDEAS_ORDER = 0.1    # the place of a card the person opens, as the page gives it
LONGEST = 3          # the cards the digest names once a month


def act(store, body, page=True):
    if body.get("action") == "put":
        return put(store, body, page)
    if body.get("action") == "add":
        return add(store, body)
    raise Refused(400, "action is put or add")


def put(store, body, page=True):
    """An idle or a parked card goes to the backlog, {card, sid}. It loses what it waited for and its due time; its chat keeps them."""
    with store.lock:
        card = board_waits.card_named(store.docs["streams"], body.get("card"))
        data, name = card["data"], board_waits.name_of(card)
        problem = why_not(store, card)
        if problem:
            raise Refused(409, name + " " + problem)
        waiting = waiters_of(store, card)
        if waiting:
            raise Refused(409, ", ".join(waiting) + (" waits" if len(waiting) == 1 else " wait") + " on this card")
        at = board_waits.now_text()
        said = "Moved to your backlog" + (", as you asked." if not page else ".")
        if data.get("state") == "parked" and data.get("waitingOn"):
            said += " It was parked until " + str(data.get("due"))[:16].replace("T", " ") + " UTC, waiting on " + str(data["waitingOn"]) + "."
        fields = dict(board_waits.wait_ended(data), state="idle", archived=True, onIce=at, readAt=at, **board_waits.touched(at))
        # A card that leaves parking says so with a line of kind resume, whatever way it leaves (board.py check).
        kind = "resume" if data.get("state") == "parked" else "click" if page else "update"
        store.write([{"op": "update", "collection": "streams", "doc_id": card["id"], "data": fields},
                     board_waits.line(card["id"], "you" if page else "claude", kind, said, at, body.get("sid"))])
    return {"card": card["id"], "onIce": at}


def why_not(store, card):
    """Why this card cannot go to the person's backlog, after its name, or "". The page offers it by the same rule but the last one, and shows
    this text."""
    if card["data"].get("archived"):
        return "is in your backlog already" if is_on_ice(card["data"]) else "is archived"
    return at_work(store, card)


def at_work(store, card, closing=()):
    """Why this card cannot be put aside, after its name, or "": somebody works on it, or waits for something on it. `closing`: the ids of the open asks that close
    with it, which are no reason then."""
    data = card["data"]
    if recurring(card):
        return "runs on a schedule: pause it instead"
    if not board_waits.is_ordinary(card):
        return "is a team card, which follows the hub"
    state = data.get("state") or "idle"
    if board_items.nobodys_move(dict(data, id=card["id"]), [doc["data"] for doc in store.docs["items"].values()]):
        state = "idle"
    if state in STATES and state not in ("idle", "parked") and not (state == "you" and closing):
        return "is " + ("your move" if state == "you" else state) + ": only an idle or a parked card can go to a backlog"
    waiting = [doc for doc in store.docs["items"].values() if doc["data"].get("stream") == card["id"]]
    waits = board_items.waits_on(dict(data, id=card["id"]), [doc["data"] for doc in waiting])
    if waits:
        return "waits on " + waits + " for an answer: stop waiting first"
    asks = [doc for doc in waiting if doc["data"].get("status") == "open" and doc["data"].get("askedBy") != "you" and doc["id"] not in closing]
    if asks:
        return "has an open ask (" + board_waits.named(asks, card) + "): answer it or have it closed first"
    replies = [doc for doc in waiting if doc["data"].get("status") == "answered"]
    if replies:
        return "has a reply its session has not dealt with (" + board_waits.named(replies, card) + "), so it is still at work"
    return ""


def waiters_of(store, card):
    """The names of the person's cards that are blocked by this one: put aside, it would never let them go on. A card that leaves
    blocked loses its `blockedBy` (board_team.release_blocked)."""
    found = []
    for doc in store.docs["streams"].values():
        blocked_by = doc["data"].get("blockedBy")
        if not doc["data"].get("archived") and isinstance(blocked_by, dict) and blocked_by.get("card") == card["id"] and not blocked_by.get("member"):
            found.append(board_waits.name_of(doc))
    return sorted(found)


def add(store, body):
    """An idea the person wrote in the drawer, {text, owner, area, press}: a new card in their backlog. No session hears of it.
    `press` is the page's id of the press, which the card takes, so the same one again makes no second card."""
    text, press = str(body.get("text") or "").strip(), body.get("press")
    if not text or len(text) > IDEA_MAX:
        raise Refused(400, "text is 1 to " + str(IDEA_MAX) + " characters")
    with store.lock:
        if isinstance(press, str) and press in store.docs["streams"]:
            return {"card": press, "again": True}
        no, counter = next_number(store.docs["streams"], store.get("meta", "board"))
        at = board_waits.now_text()
        title = board_notes.first_line(text, TITLE_MAX)
        fields = dict({"no": no, "title": title, "state": "idle", "archived": True, "onIce": at, "createdBy": "you", "order": IDEAS_ORDER, "readAt": at},
                      **board_waits.touched(at))
        if title != text:
            fields["blocks"] = [{"t": "p", "v": text}]
        fields.update({key: body[key] for key in ("owner", "area") if isinstance(body.get(key), str) and body[key]})
        results = store.write([counter, dict({"op": "add", "collection": "streams", "data": fields}, **({"press": press} if press is not None else {}))])
    return {"card": results[1]["id"], "no": no}


def longest(cards):
    """The cards longest in the backlog, the first LONGEST of them."""
    return sorted((card for card in cards if is_on_ice(card)), key=lambda card: card["onIce"])[:LONGEST]
