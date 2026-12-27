"""Areas: the tabs of the board. An area has one session behind it, and a session can run several.

meta/areas holds `{areas: [{id, name, session}]}`, in the order of the tabs. A session's own area needs no entry: it holds
the session's cards that are in no other area. A card says its area by name (`area`, the field a team board shares) and
keeps its `owner`. The server keeps the two in step on every write (`keep_in_step`): with an entry, the owner is the
entry's session. A name without an entry is a tag only, and the card sits in its owner's own area."""

import re

from board_cards import Refused, leaves_the_team, move_session_writes, whole

DOCUMENT = "areas"  # in `meta`
HOME = "homeSession"  # in `meta`: the home session's name as the areas were last written for it (Store.follow_home)
NAME_MAX = 40
AREAS_MAX = 100
SESSION_MAX = 200
AREA_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")


def entries_of(meta_doc):
    """The entries of meta/areas's document, or []."""
    areas = meta_doc["data"].get("areas") if meta_doc else None
    return areas if isinstance(areas, list) else []


def areas_problem(data):
    """What is wrong with a meta/areas document, or None."""
    areas = data.get("areas")
    if set(data) != {"areas"} or not isinstance(areas, list) or len(areas) > AREAS_MAX:
        return "meta/areas holds only boards, a list of at most " + str(AREAS_MAX) + " entries {id, name, session}"
    names, ids = set(), set()
    for entry in areas:
        if not isinstance(entry, dict) or set(entry) != {"id", "name", "session"}:
            return "a board is {id, name, session}"
        if not isinstance(entry["id"], str) or not AREA_ID.fullmatch(entry["id"]) or entry["id"] in ids:
            return "a board's id is 1 to 40 letters, digits, _ or -, and no two boards share one"
        name, session = entry["name"], entry["session"]
        if not isinstance(name, str) or not name.strip() or name != name.strip() or len(name) > NAME_MAX:
            return "a board's name is 1 to " + str(NAME_MAX) + " characters, with no space at its ends"
        if name.casefold() in names:
            return "there is a board named " + name + " already"
        if not isinstance(session, str) or not session.strip() or len(session) > SESSION_MAX:
            return "a board's session is a session name of 1 to " + str(SESSION_MAX) + " characters"
        ids.add(entry["id"])
        names.add(name.casefold())
    return None


def area_name(card):
    return card["area"].strip() if isinstance(card.get("area"), str) else ""


def entry_of(card, entries):
    """The entry of the card's area, or None: the card then sits in its owner's own area."""
    name = area_name(card)
    return next((entry for entry in entries if entry["name"] == name), None) if name else None


def find_area(name, entries):
    return next((entry for entry in entries if entry["name"].casefold() == str(name).strip().casefold()), None)


def in_step(before, data, entries, home):
    """The card's fields after a write, with owner and area in step. `before` holds its fields before, {} for a new
    card. A write of the area, or of both, takes the entry's session as the owner. A write of the owner alone takes the
    card out of an area another session runs."""
    entry = entry_of(data, entries)
    if entry is None or (data.get("owner") or home) == entry["session"]:
        return data
    owner_only = before and (before.get("owner") or home) != (data.get("owner") or home) and area_name(before) == area_name(data)
    if owner_only:
        return dict(data, area=None)
    return dict(data, owner=entry["session"])


def renames(before, after):
    """{an old name: its new name, or None when the area was closed}, for the entries that changed."""
    now = {entry["id"]: entry["name"] for entry in after}
    held = {entry["name"] for entry in after}
    changed = {entry["name"]: now.get(entry["id"]) for entry in before if now.get(entry["id"]) != entry["name"]}
    # A closed area whose name another entry has now: its cards stay with that name.
    return {old: new for old, new in changed.items() if new is not None or old not in held}


def out_of_step(card, entries, home):
    """The entry whose session differs from the card's owner, or None. For `board.py check`: the server prevents it, but
    not in files changed by hand or by an older version."""
    entry = entry_of(card, entries)
    return entry if entry and (card.get("owner") or home) != entry["session"] else None


def taken_by_rename(before, after, streams, home):
    """Why an area cannot get its new name, or None: cards of other sessions carry that name, and would go to this area's
    session without anyone moving them."""
    held = {entry["id"]: entry["name"] for entry in before}
    for entry in after:
        if entry["id"] not in held or held[entry["id"]] == entry["name"]:
            continue
        counts = {}
        for doc in streams.values():
            session = doc["data"].get("owner") or home
            if area_name(doc["data"]) == entry["name"] and session != entry["session"]:
                counts[session] = counts.get(session, 0) + 1
        if counts:
            said = " and ".join(str(count) + (" card" if count == 1 else " cards") + " of " + session for session, count in sorted(counts.items()))
            return said + (" carries" if list(counts.values()) == [1] else " carry") + " the name " + entry["name"] + ". Choose another name, or move them with Move to board... first"
    return None


def wake_item(card_id, title, now):
    """An answered item of kind `moved`: the waiter of the card's session wakes for it."""
    return {"stream": card_id, "kind": "moved", "askedBy": "you", "title": title, "status": "answered",
            "order": int(now.timestamp() * 1000), "repliedAt": now.isoformat(timespec="milliseconds").replace("+00:00", "Z")}


def number_place(card):
    return card.get("no") if whole(card.get("no")) else 10 ** 9, card.get("sub") if whole(card.get("sub")) else 0


def is_open(card):
    return not card.get("archived") and card.get("state") != "done"


def keep_in_step(planned, streams, before, after, home, now):
    """(the cards to write, the wake items) that a batch leads to. `planned` maps the ids of the cards the batch writes
    to their documents (None for a delete), `streams` holds the stored cards, `before` and `after` the areas' entries. A
    change of the areas takes their cards along: a renamed area's cards get the new name, a closed one's go to their
    session's own area, and an area given to another session, or made for a name that cards of another session have,
    gives that session its cards, with one wake item per session. So does a write of a card's area alone that makes the
    card another session's. A rename to a name that cards of another session carry is refused (taken_by_rename)."""
    changed, arrived = {}, {}
    for card_id, doc in planned.items():
        if doc is None:
            continue
        stored = (streams.get(card_id) or {"data": {}})["data"]
        data = in_step(stored, doc["data"], after, home)
        if data == doc["data"]:
            continue
        changed[card_id] = dict(doc, data=data)
        by_area = data.get("owner") != doc["data"].get("owner")  # not a write of the owner, which took the card out of its area
        if stored and by_area and (stored.get("owner") or home) != data["owner"] and is_open(data):
            arrived.setdefault((data["owner"], area_name(data)), []).append(card_id)
    items = [wake_item(cards[0], "Moved to " + session + ", to the board " + name + ("" if len(cards) == 1 else ": " + str(len(cards)) + " cards"), now)
             for (session, name), cards in sorted(arrived.items())]
    if before == after:
        return changed, items

    refused = taken_by_rename(before, after, streams, home)
    if refused:
        raise Refused(409, refused)
    names, given = renames(before, after), {}
    written = {card_id: doc for card_id, doc in planned.items() if doc is not None}
    for card_id, stored in {**streams, **written, **changed}.items():
        if card_id in planned and planned[card_id] is None:
            continue
        data = stored["data"]
        if area_name(data) in names:
            data = dict(data, area=names[area_name(data)])
        entry = entry_of(data, after)
        if entry and (data.get("owner") or home) != entry["session"]:
            data = dict(data, owner=entry["session"])
            if is_open(data):
                given.setdefault((entry["session"], entry["name"]), []).append((number_place(data), card_id))
        if data != stored["data"]:
            changed[card_id] = dict(stored, data=data, version=stored["version"] + (0 if card_id in planned else 1))
    woken = {}
    for (session, name), cards in sorted(given.items()):
        woken.setdefault(session, []).append((name, sorted(cards)))
    for session, areas in woken.items():
        said = " and ".join(name + " (" + str(len(cards)) + (" card)" if len(cards) == 1 else " cards)") for name, cards in areas)
        items.append(wake_item(areas[0][1][0][1], "Now " + session + "'s: the board " + said, now))
    return changed, items


# What the page asks for. Each gives the writes of one batch; the store then keeps the cards in step.

def changed_areas(entries, body, new_id):
    """The entries after one action of the page: add {name, session}, rename {id, name}, give {id, session}, close {id}."""
    action, area_id = body.get("action"), body.get("id")
    name = body["name"].strip() if isinstance(body.get("name"), str) else body.get("name")
    if action == "add":
        return entries + [{"id": new_id, "name": name, "session": body.get("session")}]
    if action not in ("rename", "give", "close"):
        raise Refused(400, "a board's action is add, rename, give or close")
    if not any(entry["id"] == area_id for entry in entries):
        raise Refused(404, "no such board")
    if action == "close":
        return [entry for entry in entries if entry["id"] != area_id]
    change = {"name": name} if action == "rename" else {"session": body.get("session")}
    return [dict(entry, **change) if entry["id"] == area_id else entry for entry in entries]


def open_descendants(cards, card_id):
    """The open cards under a card, and under those, without incoming team notes."""
    found, queue = [], [card_id]
    while queue:
        parent = queue.pop(0)
        below = sorted((doc for doc in cards.values() if doc["data"].get("parent") == parent and doc["id"] not in found and doc["id"] != card_id),
                       key=lambda doc: number_place(doc["data"]))
        queue += [doc["id"] for doc in below]
        found += [doc["id"] for doc in below]
    return [doc_id for doc_id in found if is_open(cards[doc_id]["data"]) and cards[doc_id]["data"].get("state") != "incoming"]


def move_area_writes(cards, entries, card_id, area_id, session, with_subs, home, now):
    """The batch of "Move to area...": into the entry `area_id`, or with none into `session`'s own area. Within one
    session only the area changes. To another session it is move_session_writes, whose `moved` item wakes that session.
    `with_subs` takes the card's open sub-cards along, with no item of their own."""
    entry = next((entry for entry in entries if entry["id"] == area_id), None)
    if area_id and entry is None:
        raise Refused(404, "no such board")
    card = cards.get(card_id)
    if card is None:
        raise Refused(404, "no card " + card_id)
    target, name = entry["session"] if entry else session, entry["name"] if entry else None
    from_team = leaves_the_team(card)
    subs = open_descendants(cards, card_id) if with_subs else []
    if target == (card["data"].get("owner") or home):
        if card["data"].get("archived"):
            raise Refused(400, "an archived card moves to no board")
        if (area_name(card["data"]) or None) == name and not subs and not from_team:
            raise Refused(409, "the card is on that board already")
        writes = [{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"area": name}}]
    else:
        writes = move_session_writes(cards, card_id, target, home, now)
        writes[0]["data"]["area"] = name
        along = " with " + str(len(subs)) + (" sub-card" if len(subs) == 1 else " sub-cards") if subs else ""
        writes[1]["data"]["title"] += (", to the board " + name if name else "") + along
    writes[0]["data"].update(from_team)
    for sub in subs:
        fields = {"area": name}
        if (cards[sub]["data"].get("owner") or home) != target:
            fields["owner"] = target
        writes.append({"op": "update", "collection": "streams", "doc_id": sub, "data": fields})
    return writes
