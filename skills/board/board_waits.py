"""Cards that wait for something on this board, and cards that finish: what a session asks for with board.py block, unblock,
finish and reopen, and the page with Open again. Each function computes the writes from the store's documents and writes
them under the store's lock.

A card a session blocked has `blockedBy` {by: "session", card, item (when it waits on an ask), label, title}. When that card
is finished, or that ask closes, the blocked card goes on in the same batch (`carried_on`): state running, a resume line, and
an answered item of kind `unblocked`, which ends the waiter of the card's session. The item keeps what the card waited on
(`waited`): when the finished card is opened again before that session has read the item, the card is blocked again. While such a
card is `you` for an ask it keeps `blockedBy`, counts as the person's, and goes back to the wait after (board_team.at_rest). When the
wait ended meanwhile, it goes on in that same batch (`is_back_in_wait`, `how_it_ended`); one the person blocked, or whose blocker is gone,
asks "Go on with this card?". A card
the person blocked has no `by`: it asks them instead, once the other card is done (board_team.wake_blocked). So does the
card of a session whose turns the board runs (board_driver.py), since each turn costs: it goes to `you` with the ask
"W12 is finished. Go on with this card?", and only the person's Go on starts a turn.

Only the person sets a card to done. A session finishes its card (`finish`): one ask with the button Read, which makes it
done on the server (board_server.with_read_digests). `check_done` turns down any other write of a session that does it."""

from datetime import datetime, timezone
from pathlib import Path

import board_items
import board_passed
import board_platform
from board_cards import Refused, is_on_ice, label_of, recurring

SESSION = "session"  # blockedBy.by of a card a session blocked
UNBLOCK_PREFIX = "unblock-"  # before a card's id: its ask with Unblock and Keep waiting (board_team.wake_blocked)
GONE = "The card it waited for is gone"
PARK_FIELDS = ("waitingOn", "due", "atDue", "dueHandled", "parkedBy")
WAIT_FIELDS = PARK_FIELDS + ("blocked", "blockedBy")
UNBLOCKED = "unblocked"  # the kind of the item that tells a session its card goes on
GO_ON, NOT_NOW = "Go on", "Not now"  # the options of the ask in its place, an item with `goOn`
RESULT_MAX = 300
TEXT_MAX = 20000


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def touched(at):
    return {"updatedAt": at, "updated": at[5:16].replace("T", " ")}


def order_now():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def line(card_id, who, kind, text, at, sid=None):
    """The write of a transcript line. `sid`, the conversation that ran the command, links it to that turn's full text."""
    data = {"stream": card_id, "item": "", "who": who, "kind": kind, "text": text, "at": at}
    if who == "claude" and isinstance(sid, str) and sid:
        data.update(sid=sid, sidAt=at)
    return {"op": "add", "collection": "talk", "data": data}


def with_id(docs):
    return [dict(doc["data"], id=doc["id"]) for doc in docs.values()]


def card_named(streams, text):
    """The card with this document id or this label (W20.10)."""
    card = streams.get(text) if isinstance(text, str) else None
    card = card or next((doc for doc in streams.values() if label_of(doc["data"]) and label_of(doc["data"]) == str(text).strip().upper()), None)
    if card is None:
        raise Refused(404, "no card " + str(text))
    return card


def name_of(card):
    return label_of(card["data"]) or str(card["data"].get("title") or card["id"])


def role_of(card):
    """A team card's role: recipient, asked (the person's own card for a note sent from no card), sender or answers, "track" for a card that
    follows a teammate's, else ""."""
    team = card["data"].get("team") if card else None
    return (team.get("role") or "track") if isinstance(team, dict) else ""


def is_ordinary(card):
    """A card a session works on: no team card, a teammate's note the person took, or a card with what the person asked."""
    return role_of(card) in ("", "recipient", "asked")


def is_settled(item):
    return item["data"].get("status") not in ("open", "answered")


def asks_on(store, card, statuses=("open",)):
    """The asks on this card in one of these states, without a finished card's Read and a teammate's words."""
    return [doc for doc in store.docs["items"].values() if doc["data"].get("stream") == card["id"] and doc["data"].get("status") in statuses
            and doc["data"].get("askedBy") != "you" and not board_items.is_finish_ask(doc["data"]) and not board_items.is_teammates(doc["data"])]


def named(items, card):
    return ", ".join(board_items.ask_id(item["data"], card["data"]) or item["id"] for item in items)


def without_wait(data):
    return {key: value for key, value in data.items() if key not in WAIT_FIELDS}


def wait_ended(data):
    """The fields of an update that takes the card's wait off. For a write that leaves the rest of the card alone, since one
    that names a number and a parent is refused when the parent is gone."""
    return {key: None for key in WAIT_FIELDS if key in data}


# Blocked by a card or an ask.

def target_of(store, text):
    """(the card, the ask or None) a session names after --by: an ask's id, a card's label, or a document's id."""
    streams, items = store.docs["streams"], store.docs["items"]
    if board_items.looks_like_ask_id(text) or (text in items and text not in streams):
        found = items.get(text) or items.get((board_items.find_item(text, with_id(streams), with_id(items)) or {}).get("id"))
        card = streams.get(found["data"].get("stream")) if found else None
        if card is None:
            raise Refused(404, "no ask " + str(text))
        return card, found
    return card_named(streams, text), None


def waits_in_a_loop(streams, items, card_id, target_id):
    """Whether the target waits, through the cards it is blocked by, on this card. A card that went on and whose session has
    not read so counts as waiting still, since it is blocked again when the finished card is opened again (take_back)."""
    pending = {item["data"].get("stream"): item["data"]["waited"].get("blockedBy") for item in items.values() if is_pending(item)}
    seen = set()
    while target_id not in seen and target_id in streams:
        if target_id == card_id:
            return True
        seen.add(target_id)
        data = streams[target_id]["data"]
        blocked_by = data.get("blockedBy") if data.get("state") == "blocked" else pending.get(target_id)
        if not isinstance(blocked_by, dict) or blocked_by.get("member"):
            return False
        target_id = blocked_by.get("card")
    return False


def is_pending(item):
    """The item of a card that went on, before anyone acted on it: its session has not read it, or the person has not
    answered whether the card goes on."""
    data = item["data"]
    if not isinstance(data.get("waited"), dict):
        return False
    return data.get("status") == "open" if data.get("goOn") else data.get("status") == "answered" and not data.get("seenAt")


def block(store, body):
    """Blocks a session's card until a card of this board is finished, or an ask on it closes: {card, by, note, sid}."""
    note = " ".join(str(body.get("note") or "").split())
    with store.lock:
        card = card_named(store.docs["streams"], body.get("card"))
        data, name = card["data"], name_of(card)
        if data.get("archived") or data.get("state") in ("done", "incoming") or recurring(card) or not is_ordinary(card):
            raise Refused(409, name + " cannot be blocked: it is " + ("a team card" if not is_ordinary(card) or data.get("state") == "incoming" else "a recurring card" if recurring(card) else "archived or done"))
        if data.get("state") == "blocked" and isinstance(data.get("blockedBy"), dict) and data["blockedBy"].get("by") != SESSION:
            raise Refused(409, "the person blocked " + name + " by " + str(data["blockedBy"].get("label")) + ": only they change that")
        asks = asks_on(store, card)
        if asks:
            raise Refused(409, name + " has an open ask (" + named(asks, card) + "): that is the person's move, so the card is `you`. Close the ask first")

        other, ask = target_of(store, body.get("by"))
        label = (board_items.ask_id(ask["data"], other["data"]) or ask["id"]) if ask else name_of(other)
        if other["id"] == card["id"]:
            raise Refused(400, name + " cannot be blocked by itself")
        if ask and is_settled(ask):
            raise Refused(409, label + " is closed already")
        if other["data"].get("archived"):
            raise Refused(409, name_of(other) + " is " + ("in the backlog" if is_on_ice(other["data"]) else "archived"))
        if recurring(other) and not ask:
            raise Refused(409, name_of(other) + " runs on a schedule and is never finished: name one of its asks, or park this card")
        if other["data"].get("state") == "done" if ask else is_finished(other, store.docs["items"].values()):
            raise Refused(409, name_of(other) + " is finished already")
        if waits_in_a_loop(store.docs["streams"], store.docs["items"], card["id"], other["id"]):
            raise Refused(409, name_of(other) + " waits on " + name + " already: neither would ever go on")

        shown = board_passed.View(store.docs).see("items" if ask else "streams", (ask or other)["id"], (ask or other)["data"])  # the session reads the title again
        title, at = str(shown.get("title") or ""), now_text()
        blocked_by = {"by": SESSION, "card": other["id"], "label": label, "title": title}
        if ask:
            blocked_by["item"] = ask["id"]
        blocked = "Waiting on " + label + (". " + note if note else "")  # no title: teammates see this line, and the other card may be private
        said = "Blocked by " + label + (", " + title if title else "") + "." + (" " + note if note else "")
        store.write([{"op": "set", "collection": "streams", "doc_id": card["id"],
                      "data": dict(without_wait(data), state="blocked", blocked=blocked, blockedBy=blocked_by, **touched(at))},
                     line(card["id"], "claude", "resume" if data.get("state") == "parked" else "update", said, at, body.get("sid"))])
    return {"card": card["id"], "blocked": blocked}


def unblock(store, body):
    """Takes a session's own block, or a plain `blocked`, off a card: idle, as Unblock on the page leaves it."""
    with store.lock:
        card = card_named(store.docs["streams"], body.get("card"))
        data, name = card["data"], name_of(card)
        if not is_ordinary(card):
            raise Refused(409, name + " is a team card: it follows the hub")
        if data.get("state") != "blocked":
            raise Refused(409, name + " is not blocked")
        if isinstance(data.get("blockedBy"), dict) and data["blockedBy"].get("by") != SESSION:
            raise Refused(409, "the person blocked " + name + ": they unblock it on the page")
        at = now_text()
        store.write([{"op": "set", "collection": "streams", "doc_id": card["id"], "data": dict(without_wait(data), state="idle", **touched(at))},
                     line(card["id"], "claude", "resume", "Unblocked.", at, body.get("sid"))])
    return {"card": card["id"], "state": "idle"}


def is_finished(card, items):
    """Done, or finished by its session and waiting for the person's Read."""
    if card["data"].get("state") == "done":
        return True
    return card["data"].get("state") == "you" and any(item["data"].get("stream") == card["id"] and board_items.is_finish_ask(item["data"]) and not is_settled(item)
                                                      for item in items)


def how_it_ended(store, blocked_by, streams, items):
    """How a wait ended, in the words its card says it with, or "" while it stands. A session's block ends when the other card is
    finished, the person's when it is done. A card put away unfinished ends no wait."""
    if blocked_by.get("member"):
        return store.teammates_end(blocked_by)
    target, label = streams.get(blocked_by.get("card")), str(blocked_by.get("label"))
    if target is None:
        return GONE
    is_done = target["data"].get("state") == "done"
    if blocked_by.get("item"):
        ask = items.get(blocked_by["item"])
        return "The ask it waited for is gone" if ask is None else label + " is closed" if is_settled(ask) else label + " got no answer, and its card is done" if is_done else ""
    return label + " is finished" if is_done or (blocked_by.get("by") == SESSION and is_finished(target, items.values())) else ""


def park_kept(before, data, written):
    """The card's fields after a write of `written`, without a park that is over. A park lasts while the card is parked, or the person's for an ask
    beside it. Once the card does anything else its date is gone for good, so that it never comes back as overdue. A recurring card keeps its
    own, from which its next run is counted."""
    state, was, stays = data.get("state"), before.get("state"), ("parked", "you")
    if isinstance(data.get("repeat"), dict) or state == was or state == "parked" or (state in stays and was in stays) or not data.get("waitingOn"):
        return data
    named = written if state in ("you", "blocked") else ()  # a park this write gives, or the date to nudge a blocked card on
    return {key: value for key, value in data.items() if key not in PARK_FIELDS or key in named}


class Batch:
    """A planned batch with documents changed and added on the way: `docs` holds a collection as the batch leaves it."""

    def __init__(self, store, planned):
        self.store, self.planned = store, planned
        self.written = {(collection, doc_id): doc for collection, doc_id, doc in planned}

    def docs(self, collection):
        kept = {**self.store.docs[collection], **{doc_id: doc for (name, doc_id), doc in self.written.items() if name == collection}}
        return {doc_id: doc for doc_id, doc in kept.items() if doc}

    def change(self, collection, doc, data):
        stored = self.store.docs[collection].get(doc["id"])
        self.written[collection, doc["id"]] = dict(doc, data=data, version=(stored["version"] if stored else 0) + 1)

    def add(self, collection, data):
        doc_id = self.store.new_id(collection)
        self.written[collection, doc_id] = {"id": doc_id, "data": data, "version": 1}

    def result(self):
        """The batch, the documents its writer named first and in their order, since the answer gives their versions."""
        return [(collection, doc_id, doc) for (collection, doc_id), doc in self.written.items()]


def carried_on(store, planned):
    """The batch with what it means for the cards a session blocked. Those that waited on a card finished here, or on an ask
    closed here, go on. Those that went on for a card that is opened again here are blocked again, or say so when their
    session has started."""
    cards = {doc_id for collection, doc_id, doc in planned if collection == "streams" and doc}
    cards |= {doc["data"].get("stream") for collection, _, doc in planned if collection == "items" and doc and board_items.is_finish_ask(doc["data"])}
    planned = not_now(store, planned)
    closed = {doc_id: doc["data"] for collection, doc_id, doc in planned if collection == "items" and doc and is_settled(doc)
              and (store.docs["items"].get(doc_id) or {"data": {}})["data"].get("status") in ("open", "answered")}
    if not cards and not closed:
        return planned
    batch = Batch(store, planned)
    items_before, items_after = store.docs["items"], batch.docs("items")
    was = {card_id for card_id in cards if card_id in store.docs["streams"] and is_finished(store.docs["streams"][card_id], items_before.values())}
    now = {card_id for card_id in cards if card_id in batch.docs("streams") and is_finished(batch.docs("streams")[card_id], items_after.values())}

    done = {card_id for card_id in now if batch.docs("streams")[card_id]["data"].get("state") == "done"
            and (store.docs["streams"].get(card_id) or {"data": {}})["data"].get("state") != "done"}
    # Read is the end of a finished card, also of one that stays with the person for another ask.
    read = {item["stream"] for item in closed.values() if board_items.is_finish_ask(item) and item.get("choice") == board_items.READ}

    for doc in batch.docs("streams").values():
        if waits_for(doc, now - was, done, closed):
            go_on(batch, doc, closed.get(doc["data"]["blockedBy"].get("item")) or {})
        elif doc["id"] in cards and is_back_in_wait(batch, doc):
            blocked_by = doc["data"]["blockedBy"]
            ask, ended = items_after.get(blocked_by.get("item")), how_it_ended(store, blocked_by, batch.docs("streams"), items_after)
            if ended:
                go_on(batch, doc, ask["data"] if ask and is_settled(ask) else {}, ended)
    for card_id in sorted(cards & set(batch.docs("streams"))):
        card = batch.docs("streams")[card_id]
        if card["data"].get("state") != "you":
            close_own_asks(batch, card)
        if card_id in was - now - read:
            take_back(batch, card)
    return batch.result()


def not_now(store, planned):
    """The batch with a press of Not now carried out: the ask closes and the card is idle, with no turn. With words it is a
    reply like any other."""
    written = {(collection, doc_id): doc for collection, doc_id, doc in planned}
    for (collection, item_id), doc in list(written.items()):
        item = doc["data"] if collection == "items" and doc else {}
        if not item.get("goOn") or item.get("status") != "answered" or item.get("choice") != NOT_NOW or item.get("reply") or item.get("files"):
            continue
        card_id, at = item.get("stream"), now_text()
        written[collection, item_id] = dict(doc, data=dict(item, status="closed", seenAt=at))
        card = written.get(("streams", card_id)) or store.docs["streams"].get(card_id)
        if card and card["data"].get("state") == "you":
            version = card["version"] + (0 if ("streams", card_id) in written else 1)
            written["streams", card_id] = dict(card, data=dict(card["data"], state="idle", readAt=at, **touched(at)), version=version)
    return [(collection, doc_id, doc) for (collection, doc_id), doc in written.items()]


def close_own_asks(batch, card):
    """A card that is done, or taken up again, asks for no Read and no Go on any more. An answer of the person stays, for
    its session to read."""
    for item in batch.docs("items").values():
        if item["data"].get("stream") == card["id"] and (board_items.is_finish_ask(item["data"]) or item["data"].get("goOn")) and item["data"].get("status") == "open":
            batch.change("items", item, dict(item["data"], status="closed", answer="Done." if card["data"].get("state") == "done" else "The card was taken up again."))


def waits_for(card, finished, done, closed):
    """Whether this is a card on the board that a session blocked by one of these cards or asks. One that waits on an ask
    goes on too when the ask's card is done with the ask open: nobody will answer it any more."""
    data = card["data"]
    blocked_by = data.get("blockedBy")
    if data.get("state") != "blocked" or data.get("archived") or not isinstance(blocked_by, dict) or blocked_by.get("by") != SESSION:
        return False
    if blocked_by.get("item"):
        return blocked_by["item"] in closed or blocked_by.get("card") in done
    return blocked_by.get("card") in finished


def is_back_in_wait(batch, card):
    """Whether this batch puts a card that was the person's back to the wait it had beside their ask. When that wait ended meanwhile (how_it_ended),
    nothing else would wake it any more. Keep waiting, on the ask that told them of the end, is their answer already."""
    data, before = card["data"], batch.store.docs["streams"].get(card["id"])
    if data.get("state") != "blocked" or data.get("archived") or not isinstance(data.get("blockedBy"), dict) or ("items", UNBLOCK_PREFIX + card["id"]) in batch.written:
        return False
    return before is not None and before["data"].get("state") == "you"


def is_driven(store, card):
    """Whether the board runs the turns of the card's session now."""
    driver, session = store.driver, card["data"].get("owner") or store.home_session()
    adapter = driver.adapter_of(session) if driver and session else None
    return adapter is not None and driver.can_run(adapter)


def go_on(batch, card, answer, ended=""):
    """The card runs, and its session wakes for an item with what the person answered on the ask it waited on (`answer`). A
    card of a session the board runs asks the person first. With `ended`, how a wait ended while the card was the person's, so do
    a card they blocked themselves and one whose wait has nothing left to go on from."""
    data, at = card["data"], now_text()
    blocked_by = board_passed.View(batch.store.docs).blocker(data["blockedBy"])  # its title goes into what the session reads
    what = ended or str(blocked_by.get("label")) + (" is finished" if not blocked_by.get("item") else " is closed" if answer else " got no answer, and its card is done")
    waited = {key: data[key] for key in WAIT_FIELDS if data.get(key) is not None}
    if is_driven(batch.store, card) or blocked_by.get("by") != SESSION or ended.endswith(" is gone"):
        ask = what + ". Go on with this card?"
        said = "\n".join(str(answer[key]) for key in ("choice", "reply") if answer.get(key))
        blocks = [{"t": "p", "v": "It waited on " + str(blocked_by.get("label")) + (", " + str(blocked_by["title"]) if blocked_by.get("title") else "") + "."}]
        blocks += [{"t": "p", "v": "Your answer there: " + said}] if said else []
        batch.change("streams", card, dict(without_wait(data), state="you", news=ask, **touched(at)))
        batch.add("talk", line(card["id"], "claude", "ask", ask, at)["data"])
        batch.add("items", {"stream": card["id"], "kind": "decision", "askedBy": "claude", "title": ask, "blocks": blocks, "options": [GO_ON, NOT_NOW], "goOn": True,
                            "waited": waited, "status": "open", "order": 1, "at": at})
        return
    batch.change("streams", card, dict(without_wait(data), state="running", news=what + ", so this card goes on.", **touched(at)))
    batch.add("talk", line(card["id"], "claude", "resume", what + ", so this card goes on.", at)["data"])
    item = {"stream": card["id"], "kind": UNBLOCKED, "askedBy": "you", "title": what + (": " + str(blocked_by["title"]) if blocked_by.get("title") else ""),
            "waited": waited, "status": "answered", "order": order_now(), "repliedAt": at, "bySession": True}
    item.update({key: answer[key] for key in ("choice", "reply", "files") if answer.get(key)})
    batch.add("items", item)


def made_at(item):
    return str(item["data"].get("at") or item["data"].get("repliedAt") or "")


def take_back(batch, target):
    """A finished card was opened again. Each card that went on for it is blocked again while its session has not read so.
    One whose session has started keeps running, with a line in its chat."""
    at, name = now_text(), name_of(target)
    latest = {}  # the last item of each card that went on for this one
    for item in batch.docs("items").values():
        blocked_by = (item["data"].get("waited") or {}).get("blockedBy") or {}
        if blocked_by.get("card") == target["id"] and not blocked_by.get("item") and not blocked_by.get("member"):
            held = latest.get(item["data"]["stream"])
            if held is None or made_at(item) > made_at(held):
                latest[item["data"]["stream"]] = item
    for card_id, item in latest.items():
        card = batch.docs("streams").get(card_id)
        if card is None or card["data"].get("archived") or is_finished(card, batch.docs("items").values()):
            continue
        data = card["data"]
        if item["data"].get("goOn") and item["data"].get("status") == "closed":
            continue  # Not now: the card waits for the person, not for the other card
        loop = waits_in_a_loop(batch.docs("streams"), {}, card_id, target["id"])
        if data.get("state") == ("you" if item["data"].get("goOn") else "running") and is_pending(item) and not loop:
            batch.change("streams", card, dict(without_wait(data), state="blocked", news=name + " was opened again, so this card waits again.", **item["data"]["waited"], **touched(at)))
            batch.change("items", item, dict(item["data"], status="closed", answer=name + " was opened again before this card started."))
            batch.add("talk", line(card_id, "claude", "update", name + " was opened again, so this card waits again.", at)["data"])
        elif data.get("state") != "blocked":
            batch.add("talk", line(card_id, "claude", "update", name + ", which this card waited on, was opened again. This card goes on.", at)["data"])


# Finished by the session, done by the person.

def finish(store, body):
    """A session's card is finished, {card, text, sid}: it waits in state you with one ask, whose button Read makes it done.
    A second finish of a card not read yet replaces the text. The replies an agent the board runs answers in this turn
    (Driver.answering) are closed with it: the board closes them only at the turn's end."""
    text = " ".join(str(body.get("text") or "").split())
    if not text or len(text) > RESULT_MAX:
        raise Refused(400, "text is the result in one line, 1 to " + str(RESULT_MAX) + " characters")
    with store.lock:
        card = card_named(store.docs["streams"], body.get("card"))
        data, name = card["data"], name_of(card)
        if recurring(card) or not is_ordinary(card) or data.get("state") == "incoming":
            raise Refused(409, name + " is not finished this way: " + ("a recurring card is paused or archived" if recurring(card) else "it is a team card that waits for the person or the hub"))
        if data.get("archived") or data.get("state") == "done":
            raise Refused(409, name + " is " + ("archived" if data.get("archived") else "done") + " already")
        waiting = [item for item in asks_on(store, card, ("open", "answered")) if item["data"].get("askedBy") != "team"]
        # What the person wrote, a note or words on an earlier Finished, is read and closed first.
        waiting += [doc for doc in store.docs["items"].values() if doc["data"].get("stream") == card["id"] and doc["data"].get("status") == "answered"
                    and (doc["data"].get("askedBy") == "you" or board_items.is_finish_ask(doc["data"]))]
        now_answered = store.driver.answering(card["id"]) if store.driver else []
        waiting = [doc for doc in waiting if doc["id"] not in now_answered]
        if waiting:
            raise Refused(409, name + " has asks or replies that are not closed (" + named(waiting, card) + "): close them first")

        at = now_text()
        ask = board_items.finish_ask(card["id"], text, at)
        old = next((doc for doc in store.docs["items"].values() if doc["data"].get("stream") == card["id"] and board_items.is_finish_ask(doc["data"]) and not is_settled(doc)), None)
        closed = [{"op": "update", "collection": "items", "doc_id": item_id, "data": {"status": "closed"}} for item_id in now_answered if not old or item_id != old["id"]]
        results = store.write([{"op": "set", "collection": "items", "doc_id": old["id"], "data": ask} if old else {"op": "add", "collection": "items", "data": ask},
                               {"op": "set", "collection": "streams", "doc_id": card["id"], "data": dict(without_wait(data), state="you", news=ask["title"], **touched(at))},
                               line(card["id"], "claude", "resume" if data.get("state") == "parked" else "ask", ask["title"], at, body.get("sid"))] + closed)
    return {"card": card["id"], "item": results[0]["id"], "ask": results[0].get("ask"), "state": "you"}


def reopen(store, body, page=True):
    """A done or archived card goes back to idle and out of the archive, {card, text, sid}. The person's text goes to the card's
    session as a note, which wakes it; without a text no session wakes. On a teammate's note nothing goes to the sender. A card
    in the backlog comes out of it in the same way."""
    text = body["text"].strip() if isinstance(body.get("text"), str) else ""
    if len(text) > TEXT_MAX:
        raise Refused(400, "text is at most " + str(TEXT_MAX) + " characters")
    with store.lock:
        card = card_named(store.docs["streams"], body.get("card"))
        data, name = card["data"], name_of(card)
        if recurring(card) or not is_ordinary(card):
            raise Refused(409, name + " is not opened again: " + ("a recurring card has Resume" if recurring(card) else "the board's server runs it"))
        if data.get("state") != "done" and not data.get("archived"):
            raise Refused(409, name + " is neither done nor archived")
        at = now_text()
        fields = dict(wait_ended(data), state="idle", archived=False, **touched(at))
        if page:
            fields["readAt"] = at  # the person's own act is no news to them
        kind = "resume" if data.get("state") == "parked" else "click" if page else "update"
        said = "Moved out of the backlog" if is_on_ice(data) else "Opened again"
        writes = [{"op": "update", "collection": "streams", "doc_id": card["id"], "data": fields},
                  line(card["id"], "you" if page else "claude", kind, said + ("." if page else ", as you asked."), at, body.get("sid"))]
        if text:
            note = {"stream": card["id"], "kind": "question", "askedBy": "you", "title": text[:90], "reply": text, "status": "answered", "order": order_now(), "repliedAt": at}
            writes += [{"op": "add", "collection": "items", "data": note}, line(card["id"], "you", "note", text, at)]
        store.write(writes)
    return {"card": card["id"], "state": "idle", "woke": bool(text)}


def note_writer(store, writes, person):
    """Says on every item these writes answer whether a session did it (`bySession`): only the person's own words and presses
    start a turn that costs (board_driver.starts_a_turn). `person`: the page, or the import from the phone page. Refuses a
    session that presses Read or Go on itself. The caller holds the store's lock."""
    for write in writes:
        data = write.get("data")
        if write.get("collection") != "items" or not isinstance(data, dict) or data.get("status") != "answered":
            continue
        stored = (store.docs["items"].get(str(write.get("doc_id", ""))) or {"data": {}})["data"]
        if person or "phoneReplies" in data:  # which a board.py before 0.42.0 sends without saying that it is an import
            if stored.get("bySession"):
                data["bySession"] = None
            continue
        if board_items.is_read_ask(dict(stored, **data)) or stored.get("goOn"):
            raise Refused(403, "only the person answers this ask, on the page or the phone page. A session closes it, or leaves it")
        data["bySession"] = True


def was_seen(store, card_id):
    """Whether the person answered Seen, and nothing else, on a recurring card's result card: its session then finishes it."""
    runs = [doc["data"] for doc in store.docs["items"].values() if doc["data"].get("stream") == card_id and doc["data"].get("runFindings") is True]
    return any(item.get("choice") == "Seen" and not item.get("reply") for item in runs)


def check_done(store, writes, said_so=False):
    """Refuses, before anything is written, a batch from outside the server that sets a card to done. Allowed: the
    person said so in the chat (`said_so`), but for a teammate's note, whose end the sender hears of; and a result card
    answered with Seen. The caller holds the store's lock."""
    for write in writes:
        data = write.get("data")
        if write.get("collection") != "streams" or not isinstance(data, dict) or data.get("state") != "done":
            continue
        card = store.docs["streams"].get(str(write.get("doc_id", "")))
        if card and card["data"].get("state") == "done":
            continue
        name = name_of(card) if card else "the new card"
        # The whole path: the session may run an older copy of board.py, which does not know the command.
        script = board_platform.python_name() + " " + board_platform.quoted_for_hooks(Path(__file__).resolve().with_name("board.py"))
        command = script + " finish " + str(write.get("doc_id") or "<card>") + " --text \"<the result in one line>\""
        if card and role_of(card) == "recipient":
            raise Refused(403, name + " is a teammate's note: only the person finishes it, since the sender hears of it. Run " + command + ": the page asks them what to tell the sender")
        if said_so or (card and was_seen(store, card["id"])):
            continue
        raise Refused(403, "only the person sets a card to done. Run " + command + ": " + name + " then waits for their Read. When they asked in the chat to close it, run your command with that same board.py and --person-said-so")
