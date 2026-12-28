"""Private boards: the boards of the page (an area, or a session's own) whose cards only the person sees.

A private board ticks its cards: each has `private: true`, with `privateBy: "board"` when the board and not the person put it there. So
all that keeps a private card from the team works for them as well, also in an older version. Store.commit runs `settle` on every batch, a
restore's and the one at the start too, so that a card and its tick are written together. The tick of the board goes in one way only: the
person's press on the page that names who will see the card (`opened`). A card that leaves a private board in any other way keeps its tick,
which counts as the person's from then on, and a line in its chat says why.

Which boards are private stands in a file of its own, since an older version refuses an unknown field in meta/areas, and a restore takes the
documents of a snapshot: private_boards.json, {areas: {id: name}, sessions: [name], home}. `home` is the home session's name when the file was
last written: its own board stays private when the session is renamed. An area that was closed stays in the file with its name, so
that one made anew under that name is private too, unless the person says otherwise in the form for a new board."""

import copy
import hashlib
import json
import sys

import board_areas
import board_share
from board_cards import Refused, label_of
from board_links import link_of

FILE = "private_boards.json"
BY, BOARD = "privateBy", "board"
NONE = {"areas": {}, "sessions": [], "home": ""}
ONLY_THE_PERSON = "only the person says who sees a board or a card, on the board's page"


def read(path):
    """What the file says. One that cannot be read stops the server, as a broken document does: the team would see the cards otherwise."""
    if not path.exists():
        return copy.deepcopy(NONE)
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
        if set(held) == set(NONE) and all(isinstance(held[key], type(NONE[key])) for key in NONE):
            return held
        why = "not {areas, sessions, home}"
    except (OSError, ValueError, TypeError) as error:
        why = str(error)
    sys.exit("The board does not start, since it cannot tell which of its boards are private: " + str(path) + ": " + why)


def own_board_is(held, session, home):
    """Whether this session's own board is private. The home session's may have another name than when the file was written."""
    return session in held["sessions"] or (session == home and held["home"] in held["sessions"])


def is_on_one(held, card, entries, home):
    """Whether the card is on a private board."""
    entry = board_areas.entry_of(card, entries)
    return entry["id"] in held["areas"] if entry else own_board_is(held, card.get("owner") or home, home)


def for_page(held, entries, home):
    """{areas: ids, sessions: names} of the private boards."""
    own = held["sessions"] + ([home] if own_board_is(held, home, home) and home not in held["sessions"] else [])
    return {"areas": [entry["id"] for entry in entries if entry["id"] in held["areas"]], "sessions": own}


def with_board(held, place, entries, home, private):
    """The setting after the person's press on one board: `place` is {area: id} or {session: name}."""
    after = copy.deepcopy(held)
    if place.get("area"):
        name = next(entry["name"] for entry in entries if entry["id"] == place["area"])
        after["areas"] = {area: known for area, known in held["areas"].items() if area != place["area"] and known.casefold() != name.casefold()}
        if private:
            after["areas"][place["area"]] = name
        return after
    session = place["session"]
    names = {session, held["home"]} if session == home else {session}
    after["sessions"] = [name for name in held["sessions"] if name not in names] + ([session] if private else [])
    after["home"] = home or held["home"]
    return after


def followed(held, before, after, home):
    """The setting after a change of the areas or of the home session's name, which nobody made to show a card."""
    now = copy.deepcopy(held)
    if home and held["home"] != home and held["sessions"]:
        if own_board_is(held, home, home) and home not in held["sessions"]:
            now["sessions"].append(home)
        now["home"] = home
    there, stood = {entry["id"] for entry in after}, {entry["id"] for entry in before}
    closed = {area: name.casefold() for area, name in held["areas"].items() if area not in there}
    for entry in after:
        if entry["id"] in held["areas"]:
            now["areas"][entry["id"]] = entry["name"]
        elif entry["name"].casefold() in closed.values():
            if entry["id"] in stood:  # a board of the team took the name: it is no private one made anew
                now["areas"] = {area: name for area, name in now["areas"].items() if closed.get(area) != entry["name"].casefold()}
            else:
                now["areas"][entry["id"]] = entry["name"]
    return now


def told_by_a_snapshot(held, planned, known, entries, home):
    """The setting with the boards of restored cards that were ticked by their board: the snapshot has no other word of them. One of the `known`
    cards, there or deleted since the start, keeps the tick of the board it was on, so it says nothing of the one the snapshot puts it on."""
    now = copy.deepcopy(held)
    for collection, doc_id, doc in planned:
        if collection != "streams" or doc is None or doc_id in known or doc["data"].get(BY) != BOARD or doc["data"].get("private") is not True:
            continue
        entry, session = board_areas.entry_of(doc["data"], entries), doc["data"].get("owner") or home
        if entry:
            now["areas"][entry["id"]] = entry["name"]
        elif isinstance(session, str) and session not in now["sessions"]:
            now["sessions"].append(session)
            now["home"] = now["home"] or home
    return now


def ticks(stored, card, now_private, was_private, opened):
    """(`private`, whether the board put it there) for a card after a write. `stored` holds its fields before, {} for a new card. The person's own
    tick stays the person's, whoever writes the card."""
    kept = stored.get("private") is True
    by_board = stored.get(BY) == BOARD if kept else card.get("private") is not True or card.get(BY) == BOARD
    if now_private:
        return True, by_board
    if kept and stored.get(BY) == BOARD and opened:
        return opened["private"], False
    if kept and (was_private or stored.get(BY) == BOARD):
        return True, False
    return card.get("private"), False


def settle(planned, streams, was, held, before, after, home, opened, everything):
    """(the batch with each card's tick as its board wants it, {card id: the private board it left and stays private for}). `was` and `held` are the
    setting before and after, `before` and `after` the areas. `opened`: {card id: {private: what its tick becomes}}. `everything`:
    every card is looked at, not those of the batch alone."""
    written = {doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}
    changed, left = {}, {}
    for card_id, doc in (dict(streams, **written) if everything else written).items():
        if doc is None:
            continue
        card, stored = doc["data"], (streams.get(card_id) or {"data": {}})["data"]
        was_private = bool(stored) and is_on_one(was, stored, before, home)
        private, by_board = ticks(stored, card, is_on_one(held, card, after, home), was_private, opened.get(card_id))
        if stored.get(BY) == BOARD and private is True and not by_board:
            entry = board_areas.entry_of(stored, before)
            left[card_id] = (entry["name"] if entry else stored.get("owner") or home) if was_private else ""
        if (card.get("private"), card.get(BY)) == (private, BOARD if by_board else None):
            continue
        data = {key: value for key, value in card.items() if key not in ("private", BY)}
        if private is not None:
            data["private"] = private
        if by_board:
            data[BY] = BOARD
        changed[card_id] = dict(doc, data=data, version=doc["version"] + (0 if card_id in written else 1))
    kept = [(collection, doc_id, changed.pop(doc_id, doc) if collection == "streams" else doc) for collection, doc_id, doc in planned]
    return kept + [("streams", doc_id, doc) for doc_id, doc in changed.items()], left


def line_of(board):
    return "It was on " + ("the board " + board if board else "a board") + " that only you see, and is not any more. It stays private."


# The person's press, on the page alone.

def place_of(store, body):
    """{area: id} or {session: name} of the board that a request names."""
    if body.get("area"):
        if not any(entry["id"] == body["area"] for entry in store.areas()):
            raise Refused(404, "no such board")
        return {"area": body["area"]}
    if not isinstance(body.get("session"), str) or not body["session"].strip():
        raise Refused(400, "name the board: area, its id, or session, for a session's own board")
    return {"session": body["session"]}


def people_of(link):
    """[(name, id)] of the others on the team, or None while the team was not read yet. Not to be called with the store's lock."""
    me, members = (link.team() or {}).get("memberId"), link.cached_team()["members"]
    return None if members is None else sorted((str(member["name"]), str(member["id"])) for member in members if member["id"] != me)


def cards_on(store, place):
    entries, home, found = store.areas(), store.home_session(), []
    for card_id, doc in store.docs["streams"].items():
        entry = board_areas.entry_of(doc["data"], entries)
        if (entry["id"] == place.get("area") if entry else (doc["data"].get("owner") or home) == place.get("session")):
            found.append(card_id)
    return found


def opening(store, card_ids, tick=None):
    """`opened` for these cards: off comes the tick of their board, never the person's."""
    return {card_id: {"private": tick} for card_id in card_ids if store.docs["streams"][card_id]["data"].get(BY) == BOARD}


def opening_by_move(store, link, writes):
    """The same for a move. On a team whose cards are private by default the press becomes a public tick: it named who will see the card."""
    ids = [write["doc_id"] for write in writes if write["collection"] == "streams"]
    return opening(store, ids, False if link.visibility() == "private" else None)


def question(store, link, people, place, moved, opened):
    """What the page asks with before the team may see cards. `moved` maps the ids of the cards to their fields after the press, but for the tick
    (`opened`). {people: names, or None while the team was not read yet, cards: those that become visible, held: how many more stay back for
    what looks like a secret, own: how many stay private by the person's own tick, seen}. `seen` stands for these cards and people: the
    press brings it back, and is refused when it is another by then."""
    without = lambda card: {key: value for key, value in card.items() if key != BY}
    moved = {card_id: dict(without(card), **opened[card_id]) if card_id in opened else card for card_id, card in moved.items()}
    view = link.view()
    after = dict(view, cards=dict(view["cards"], **moved))
    hidden = lambda card_id, seen_as: board_share.exclusion(card_id, seen_as["cards"], view["meta"], view["visibility"])
    fresh = [card_id for card_id in after["cards"] if hidden(card_id, view) and not hidden(card_id, after)]
    shown = [card_id for card_id in fresh if link.judge(card_id, after)[0] == "shared"]
    facts = json.dumps([place, sorted(fresh), sorted(shown), people])
    return {"people": None if people is None else [name for name, _ in people],
            "cards": [{"id": card_id, "label": label_of(view["cards"][card_id]), "title": view["cards"][card_id].get("title")} for card_id in shown],
            "held": len(fresh) - len(shown), "own": sum(1 for card in moved.values() if card.get("private") is True and not card.get("archived")),
            "seen": hashlib.sha256(facts.encode("utf-8")).hexdigest()}


def ask_board(store, link, body, people):
    """The question before a board is opened or made private: {area or session, private}. Of one that becomes private: how many open cards it has, how
    many of them a colleague tracks, and how many are work cards of the team."""
    with store.lock:
        place, streams = place_of(store, body), store.docs["streams"]
        moved = {card_id: streams[card_id]["data"] for card_id in cards_on(store, place)}
        if body.get("private") is not True:
            return question(store, link, people, place, moved, opening(store, moved))
        cards = [card for card in moved.values() if not card.get("archived")]
        return {"cards": len(cards), "tracked": sum(1 for card in cards if card.get("trackedBy")), "linked": sum(1 for card in cards if link_of(card))}


def set_board(store, link, body):
    """The press: {area or session, private, seen}."""
    private, people = body.get("private"), people_of(link)
    if not isinstance(private, bool):
        raise Refused(400, "private is true or false")
    with store.lock:
        place = place_of(store, body)
        if not private:
            check_seen(ask_board(store, link, body, people), body)
        store.write([], boards=with_board(store.private_boards, place, store.areas(), store.home_session(), private),
                    opened={} if private else opening(store, cards_on(store, place)))
    return {"private": private}


def ask_move(store, link, writes, people):
    """The question before cards move to a board of the team. `writes`: the batch of board_areas.move_area_writes."""
    moved = {write["doc_id"]: dict(store.docs["streams"][write["doc_id"]]["data"], **write["data"]) for write in writes if write["collection"] == "streams"}
    return question(store, link, people, sorted((card_id, card.get("area"), card.get("owner")) for card_id, card in moved.items()), moved, opening_by_move(store, link, writes))


def check_seen(asked, body):
    if asked["seen"] != body.get("seen"):
        raise Refused(409, "the cards or the people have changed since. Look at the question again")
