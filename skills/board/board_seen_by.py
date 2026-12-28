"""Who sees a card, on a board (an area, or a session's own) of a person who is on several teams or has a private board: one team, or nobody. Pure functions, no
I/O. board_memberships.py asks them, and board_team.py shares by the answer.

The rules, each of which must give the same team, and every doubt gives nobody:
1. The card's board says which team sees it: its own setting, else the `default`.
2. So does the board of every card above it (`seer`).
3. A work card on a team's card (`teamCard`) is seen by that team alone.
4. A board nobody can tell, a setting that cannot be read, a team the board is on no more, and the own board of the home session while its new name is not in the
   settings yet: nobody.
What an ordinary card needs besides (the private tick, archived, notes, secrets) stands in board_share.py, and wins over this.

The settings are {default, home, boards}: `default` for a board without a setting of its own, `home` the home session's name as they were last written for it, and
`boards` {place: the team's key, or "" for nobody}. A place is "a:<an area's id>" or "s:<a session>"."""

from collections import namedtuple

import board_areas

NOBODY = ""
OUTSIDE = "Waiting on somebody outside this team"
# What the person gave for the team that saw the card then: it does not go along to another one.
GIVEN = ("shareAnyway", "trackedBy")

# The cards ({id: fields}), the entries of the areas and the home session's name at one moment, the settings (None: they cannot be read) and the keys of the teams the board is on.
Sight = namedtuple("Sight", "cards entries home settings teams")


def in_team(named):
    """The key of the team whose people this names, "" when it does not say. `named`: `team`, `blockedBy` or `teamCard` of a card, the fields of a
    teammate's item (which say it in `note` when they have one), a line of meta/named, or a line of the chat that says what was sent."""
    if isinstance(named, dict) and isinstance(named.get("note"), dict):
        named = named["note"]
    key = named.get("inTeam") if isinstance(named, dict) else None
    return key if isinstance(key, str) else ""


# The settings.

def settings_of(data):
    """The settings as the file has them, or None when that is not what it should be."""
    if not isinstance(data, dict) or not isinstance(data.get("default"), str) or not isinstance(data.get("home"), str) or not isinstance(data.get("boards"), dict):
        return None
    if not all(isinstance(place, str) and isinstance(key, str) for place, key in data["boards"].items()):
        return None
    return {"default": data["default"], "home": data["home"], "boards": dict(data["boards"])}


def default_for(keys):
    """Who sees a board made later. On one team that team, as before there were several. On several nobody, until the person says so: the one place that decides it."""
    return keys[0] if len(keys) == 1 else NOBODY


def setting_of(place, settings):
    return settings["boards"].get(place, settings["default"]) if settings else NOBODY


# The rules.

def place_of(card, entries, home):
    """The board the card lies on, or None when nobody can tell. An area without an entry is a tag only: the card is on its session's own board."""
    area, owner = card.get("area"), card.get("owner")
    if not isinstance(area, (str, type(None))) or not isinstance(owner, (str, type(None))):
        return None
    name = board_areas.area_name(card)
    found = [entry for entry in entries if isinstance(entry, dict) and entry.get("name") == name] if name else []
    if found:
        return "a:" + found[0]["id"] if len(found) == 1 and isinstance(found[0].get("id"), str) else None
    return "s:" + (owner or home)


def own_seer(card, sight):
    """The team that sees this card, without a look at the cards above it."""
    place = place_of(card, sight.entries, sight.home)
    if place is None or sight.settings is None:
        return NOBODY
    if sight.home != sight.settings["home"] and place in ("s:" + sight.home, "s:" + sight.settings["home"]):
        return NOBODY  # which of its two names a card of the home session has is not settled yet
    key = setting_of(place, sight.settings)
    if card.get("teamCard") is not None and in_team(card["teamCard"]) != key:
        return NOBODY
    return key if key in sight.teams else NOBODY


def seer(card_id, sight):
    """The key of the team that sees this card, or NOBODY. A card under one that another team sees, or nobody, is seen by nobody: this is the one place that
    decides it. A card above that was deleted counts for nothing, as before there were several teams."""
    card = sight.cards.get(card_id)
    key = own_seer(card, sight) if card is not None else NOBODY
    seen, parent_id = {card_id}, card.get("parent") if card is not None else None
    while key and parent_id not in (None, ""):
        if not isinstance(parent_id, str) or parent_id in seen:
            return NOBODY  # cards in a circle
        parent = sight.cards.get(parent_id)
        if parent is None:
            break
        if own_seer(parent, sight) != key:
            return NOBODY
        seen.add(parent_id)
        parent_id = parent.get("parent")
    return key


def way_up(card_id, sight):
    """The boards of this card and of those above it, and the team cards they work on: what `seer` goes by, for when the settings cannot be read."""
    way, seen = [], set()
    while isinstance(card_id, str) and card_id in sight.cards and card_id not in seen:
        card = sight.cards[card_id]
        way.append((place_of(card, sight.entries, sight.home), in_team(card.get("teamCard"))))
        seen.add(card_id)
        card_id = card.get("parent")
    return way


# A change.

def without_given(card):
    """The card's fields without what holds for the team that saw it before: a public tick, "Share anyway" and who follows it."""
    kept = {field: value for field, value in card.items() if field not in GIVEN}
    if kept.get("private") is False:
        del kept["private"]
    return kept


def changed(before, after):
    """{card id: who sees it after} for the cards of before that another team sees after, or nobody. While the settings cannot be read, for those that moved
    at all: who sees them then is not known (None)."""
    both = [card_id for card_id in after.cards if card_id in before.cards]
    if after.settings is None:
        return {card_id: None for card_id in both if way_up(card_id, before) != way_up(card_id, after)}
    found = {card_id: (seer(card_id, before), seer(card_id, after)) for card_id in both}
    return {card_id: now for card_id, (was, now) in found.items() if was != now}


# What a team is told of a card that it sees.

def for_team(card, items, key, cards):
    """(the card's fields, its items) as the team `key` may be told of them: nothing that names somebody of another team, and no id of a card that is not there."""
    told = dict(card)
    blocked_by = card.get("blockedBy")
    if isinstance(blocked_by, dict) and blocked_by.get("member") and in_team(blocked_by) != key:
        del told["blockedBy"]
        told["blocked"] = OUTSIDE if card.get("state") == "blocked" else None
    for field, of in (card.get("toldOf") or {}).items() if isinstance(card.get("toldOf"), dict) else ():
        if isinstance(of, dict) and in_team(of) != key and card.get(field) == of.get("text"):
            told[field] = OUTSIDE if field == "blocked" and card.get("state") == "blocked" else None
    if card.get("parent") not in cards:
        told.pop("parent", None)
    return told, [item for item in items if item.get("askedBy") != "team" or in_team(item) in (NOBODY, key)]  # one of the board's own words names no team
