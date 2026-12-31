"""Private boards: the boards of the page (an area, or a session's own) whose cards only the person sees.

A private board ticks its cards: each has `private: true`, with `privateBy: "board"` when the board and not the person put it there. So
all that keeps a private card from the team works for them as well, also in an older version. Store.commit runs `settle` on every batch, a
restore's and the one at the start too, so that a card and its tick are written together. The tick of the board goes in one way only: the
person's press on the page that names who will see the card (`opened`). A card that leaves a private board in any other way keeps its tick,
which counts as the person's from then on, and a line in its chat says why.

Which boards are private stands in a file of its own, since an older version refuses an unknown field in meta/areas, and a restore takes the
documents of a snapshot: private_boards.json, {areas: {id: [name]}, sessions: [name], home: [name]}. The name of a private board is private as well. An
area keeps every name it had while it was private, also after it was closed: a board that gets one of them, made anew or renamed, is private too, unless the
person makes it the team's in the form for a new board. `home` holds the home session's names since its own board is private, which stays so when the session is renamed.

A file that cannot be read stops the sharing and not the board (Store.private_problem): no card goes to the team and none is taken off for it, until the person says
on the page that the boards are right as `by_the_cards` reads them from the ticks (`go_on`)."""

import copy
import hashlib
import json

import board_areas
import board_history
import board_links
import board_share
from board_cards import Refused, label_of
from board_tabs import sessions_in

FILE = "private_boards.json"
BY, BOARD = "privateBy", "board"
NONE = {"areas": {}, "sessions": [], "home": []}
ONLY_THE_PERSON = "only the person makes a board or a card public or private, on the board's page"
AWAY = "The team's server does not answer, so nobody can say who would see it. Try again when it does."
STOPPED = "First look at the line on top of the page: which boards are private could not be read."


def read(path):
    """(what the file says, why it cannot be read or "")."""
    if not path.exists():
        return copy.deepcopy(NONE), ""
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
        texts = lambda found: isinstance(found, list) and all(isinstance(name, str) for name in found)
        if set(held) == set(NONE) and isinstance(held["areas"], dict) and all(texts(found) for found in [*held["areas"].values(), held["sessions"], held["home"]]):
            return held, ""
        return copy.deepcopy(NONE), "it does not hold what it should"
    except (OSError, ValueError, TypeError) as error:
        return copy.deepcopy(NONE), str(error)


def by_the_cards(docs, entries, home):
    """The setting as the cards tell it, when the file cannot be read. Every card on a private board has a tick, so a board with one that has none is the team's.
    All others count as private, those without a card too."""
    open_cards = [doc["data"] for doc in docs["streams"].values() if doc["data"].get("private") is not True]
    teams = [((board_areas.entry_of(card, entries) or {}).get("id"), card.get("owner") or home) for card in open_cards]
    sessions = sessions_in((name, doc_id, doc) for name in ("streams", "meta") for doc_id, doc in docs[name].items()) | ({home} if home else set())
    return {"areas": {entry["id"]: [entry["name"]] for entry in entries if entry["id"] not in [area for area, _ in teams]},
            "sessions": sorted(session for session in sessions if (None, session) not in teams), "home": [home] if home else []}


def names_of(held):
    """The names that private boards have or had, for comparing."""
    return {name.casefold() for names in held["areas"].values() for name in names}


def is_name_of_one(held, name):
    return isinstance(name, str) and name.strip().casefold() in names_of(held)


def own_board_is(held, session, home):
    """Whether this session's own board is private. The home session may have another name than when the file was written."""
    return session in held["sessions"] or (session == home and any(name in held["sessions"] for name in held["home"]))


def is_on_one(held, card, entries, home):
    """Whether the card is on a private board, or carries the name of one that no board has now, as a tag."""
    entry = board_areas.entry_of(card, entries)
    if entry:
        return entry["id"] in held["areas"]
    return own_board_is(held, card.get("owner") or home, home) or is_name_of_one(held, board_areas.area_name(card))


def for_page(held, entries, home):
    """{areas: ids, sessions: names} of the private boards, and `names`, which a new board does not get without being private."""
    own = held["sessions"] + ([home] if own_board_is(held, home, home) and home not in held["sessions"] else [])
    return {"areas": [entry["id"] for entry in entries if entry["id"] in held["areas"]], "sessions": own, "names": sorted({name.lower() for names in held["areas"].values() for name in names})}


def with_board(held, place, entries, home, private):
    """The setting after the person's press on one board: `place` is {area: id} or {session: name}."""
    after = copy.deepcopy(held)
    if place.get("area"):
        name = next(entry["name"] for entry in entries if entry["id"] == place["area"])
        if private:
            after["areas"].setdefault(place["area"], []).append(name)
            return after
        after["areas"].pop(place["area"], None)  # with all the names it had
        after["areas"] = {area: [other for other in names if other.casefold() != name.casefold()] for area, names in after["areas"].items()}
        return after
    session = place["session"]
    names = {session, *(held["home"] if session == home else [])}
    after["sessions"] = [name for name in held["sessions"] if name not in names] + ([session] if private else [])
    after["home"] = [home] if home and (session == home or not held["home"]) else held["home"]
    return after


def followed(held, entries, home):
    """The setting after a change of the areas or of the home session's name, which nobody made to show a card."""
    now, names = copy.deepcopy(held), names_of(held)
    if home and held["sessions"] and home not in held["home"]:
        private = own_board_is(held, home, home)
        now["home"] = (held["home"] if private else []) + [home]
        if private and home not in held["sessions"]:
            now["sessions"].append(home)
    for entry in entries:
        if entry["id"] in held["areas"] or entry["name"].casefold() in names:
            had = now["areas"].setdefault(entry["id"], [])
            if entry["name"] not in had:
                had.append(entry["name"])
    return now


def told_by_a_snapshot(held, planned, entries, home):
    """The setting with the boards of restored cards that were ticked by their board. For a folder that has no setting yet: the snapshot has no other word of them."""
    now = copy.deepcopy(held)
    for collection, _, doc in planned:
        if collection != "streams" or doc is None or doc["data"].get(BY) != BOARD or doc["data"].get("private") is not True:
            continue
        entry, session = board_areas.entry_of(doc["data"], entries), doc["data"].get("owner") or home
        if entry:
            now["areas"][entry["id"]] = [entry["name"]]
        elif isinstance(session, str) and session not in now["sessions"]:
            now["sessions"].append(session)
            now["home"] = [home] if home else []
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


def mark_history(planned, streams, visibility):
    """The batch with `private` on each new line in the History of a card that is private before or after it: by its own tick, its board's, a card above it, or the team's default
    (`visibility`, asked only when there is a new line). Run it once every card of the batch has its tick."""
    new_lines = {}
    for collection, card_id, doc in planned:
        if collection == "streams" and doc is not None and doc["data"].get("history"):
            held = board_history.lines_of((streams.get(card_id) or {"data": {}})["data"])
            new_lines[card_id] = [line for line in board_history.lines_of(doc["data"]) if line not in held]
    if not any(new_lines.values()):
        return planned
    before = {card_id: doc["data"] for card_id, doc in streams.items()}
    after = {**before, **{card_id: doc["data"] for collection, card_id, doc in planned if collection == "streams" and doc is not None}}
    default, marked = visibility(), {}
    for card_id, lines in new_lines.items():
        if lines and any(card_id in cards and (board_share.is_private(cards[card_id], default) or board_share.private_above(card_id, cards, default)[1]) for cards in (before, after)):
            marked[card_id] = [dict(line, private=True) if line in lines else line for line in board_history.lines_of(after[card_id])]
    return [(collection, doc_id, dict(doc, data=dict(doc["data"], history=marked[doc_id])) if collection == "streams" and doc_id in marked else doc) for collection, doc_id, doc in planned]


def key_of(card, entries, home):
    """The board a card stands on, for comparing: ("area", its id) or ("session", whose own board it is)."""
    entry = board_areas.entry_of(card, entries)
    return ("area", entry["id"]) if entry else ("session", card.get("owner") or home)


def seen_on(seen, home):
    """{card id: the board it stood on}, from what the page showed when the person answered: [{area or session, cards}]. A session of "" is the home session."""
    if not (isinstance(seen, list) and all(isinstance(one, dict) and isinstance(one.get("cards"), list) and all(isinstance(card_id, str) for card_id in one["cards"]) for one in seen)):
        raise Refused(400, "seen is a list of boards, each with its cards")
    return {card_id: ("area", one["area"]) if one.get("area") else ("session", one.get("session") or home) for one in seen for card_id in one["cards"]}


def line_of(board):
    return "It was on " + ("the private board " + board if board else "a private board") + ", and is not any more. It stays private."


# The person's press, on the page alone.

def place_of(store, body):
    """{area: id} or {session: name} of the board that a request names."""
    if body.get("area"):
        if not any(entry["id"] == body["area"] for entry in store.areas()):
            raise Refused(404, "no such board")
        return {"area": body["area"]}
    if not isinstance(body.get("session"), str) or not body["session"].strip():
        raise Refused(400, "say which board: its id, or a session for its own board")
    return {"session": body["session"]}


def people_of(link):
    """[(name, id)] of the others on the team as its server has them now, None when it does not answer. Not to be called with the store's lock."""
    if link.team() is None:
        return []
    try:
        members = link.roster()[0]
    except (Refused, OSError):
        return None
    return sorted((str(member["name"]), str(member["id"])) for member in members if member["id"] != link.team()["memberId"])


def cards_on(store, place):
    entries, home, found = store.areas(), store.home_session(), []
    for card_id, doc in store.docs["streams"].items():
        entry = board_areas.entry_of(doc["data"], entries)
        if (entry["id"] == place.get("area") if entry else (doc["data"].get("owner") or home) == place.get("session")):
            found.append(card_id)
    return found


def opening(store, card_ids, tick=None, boards=None):
    """`opened` for these cards: off comes the tick of their board, never the person's. `boards`: the setting after it, under which a card may still be private."""
    entries, home = store.areas(), store.home_session()
    cards = {card_id: store.docs["streams"][card_id]["data"] for card_id in card_ids}
    return {card_id: {"private": tick} for card_id, card in cards.items() if card.get(BY) == BOARD and not (boards and is_on_one(boards, card, entries, home))}


def opening_by_move(store, link, writes):
    """The same for a move. On a team whose cards are private by default the press becomes a public tick: it named who will see the card."""
    ids = [write["doc_id"] for write in writes if write["collection"] == "streams"]
    return opening(store, ids, False if link.visibility() == "private" else None)


def difference(link, moved):
    """(the cards the team sees after this and not now, how many more would be seen but for what looks like a secret or their size, the cards it sees now and
    not after). `moved` maps card ids to their fields after it. A card under one of them counts, on whatever board."""
    view = link.view()
    after = dict(view, cards=dict(view["cards"], **moved))
    hidden = lambda card_id, seen_as: board_share.exclusion(card_id, seen_as["cards"], view["meta"], view["visibility"])
    comes = [card_id for card_id in after["cards"] if hidden(card_id, view) and not hidden(card_id, after)]
    shown = [card_id for card_id in comes if link.judge(card_id, after)[0] == "shared"]
    there = None if link.sharing_on() else {card_id for card_id, entry in link.ledger().items() if entry.get("hash")}  # what is with the team while nothing goes out
    goes = [card_id for card_id in after["cards"] if not hidden(card_id, view) and hidden(card_id, after) and link.judge(card_id, view)[0] == "shared" and (there is None or card_id in there)]
    return shown, len(comes) - len(shown), goes


def question(store, link, people, place, moved, opened):
    """What the page asks with before the team may see cards. `moved` maps the ids of the cards to their fields after the press, but for the tick
    (`opened`). {why: why the team cannot be let in now, or "", people: names, cards: those that become visible, held: how many more stay back for
    what looks like a secret, own: how many stay private by the person's own tick, seen}. `seen` stands for these cards and people: the
    press brings it back, and is refused when it is another by then."""
    without = lambda card: {key: value for key, value in card.items() if key != BY}
    moved = {card_id: dict(without(card), **opened[card_id]) if card_id in opened else card for card_id, card in moved.items()}
    shown, held, _ = difference(link, moved)
    cards = {card_id: store.docs["streams"][card_id]["data"] for card_id in shown}
    facts = json.dumps([place, sorted(shown), held, people])
    return {"why": STOPPED if store.private_problem else AWAY if people is None else "", "people": [name for name, _ in people or []],
            "cards": [{"id": card_id, "label": label_of(card), "title": card.get("title")} for card_id, card in cards.items()],
            "held": held, "own": sum(1 for card in moved.values() if card.get("private") is True and not card.get("archived")),
            "seen": hashlib.sha256(facts.encode("utf-8")).hexdigest()}


def ask_board(store, link, body, people):
    """The question before a board is opened or made private: {area or session, private}. Of one that becomes private: how many cards leave the team, how
    many of them a colleague tracks, how many are work cards of the team, and how many on the board lose a public tick that counts."""
    with store.lock:
        place, streams = place_of(store, body), store.docs["streams"]
        moved = {card_id: streams[card_id]["data"] for card_id in cards_on(store, place)}
        if body.get("private") is not True:
            return question(store, link, people, place, moved, opening(store, moved, boards=with_board(store.private_boards, place, store.areas(), store.home_session(), False)))
        goes = [streams[card_id]["data"] for card_id in difference(link, {card_id: dict(card, private=True) for card_id, card in moved.items()})[2]]
        ticked = sum(1 for card in moved.values() if card.get("private") is False) if link.visibility() == "private" else 0
        return {"cards": len(goes), "tracked": sum(1 for card in goes if card.get("trackedBy")), "linked": sum(1 for card in goes if board_links.link_of(card)), "ticked": ticked}


def set_board(store, link, body):
    """The press: {area or session, private, seen}."""
    private = body.get("private")
    if not isinstance(private, bool):
        raise Refused(400, "private is true or false")
    people = None if private else people_of(link)
    with store.lock:
        place = place_of(store, body)
        boards = with_board(store.private_boards, place, store.areas(), store.home_session(), private)
        if not private:
            check_seen(ask_board(store, link, body, people), body)
        store.write([], boards=boards, opened={} if private else opening(store, cards_on(store, place), boards=boards))
    return {"private": private}


def ask_move(store, link, writes, people):
    """The question before cards move to a board of the team. `writes`: the batch of board_areas.move_area_writes."""
    moved = {write["doc_id"]: dict(store.docs["streams"][write["doc_id"]]["data"], **write["data"]) for write in writes if write["collection"] == "streams"}
    return question(store, link, people, sorted((card_id, card.get("area"), card.get("owner")) for card_id, card in moved.items()), moved, opening_by_move(store, link, writes))


def go_on(store, link):
    """The person looked at the boards that count as private while the file could not be read: they are written, and cards go to the team again."""
    store.write_private_boards_anew()
    link.reconcile_due = True
    link.wake.set()
    return {}


def check_seen(asked, body):
    if asked["why"]:
        raise Refused(409, asked["why"])
    if asked["seen"] != body.get("seen"):
        raise Refused(409, "the cards or the people have changed since. Look at the question again")
