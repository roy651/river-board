"""The board's morning digest: what waits on the person, built from the board's documents with no model call.

`board.py digest` prints it. The board's server also writes it each morning as a result card under the recurring
card "Morning digest", a card the server runs itself (repeat.by "server"), so it arrives with no session up.

A digest has these sections, in this order, each left out when empty:
  Since you last read   cards updated after their read mark, with their news
  Waiting on you        open asks, oldest first, with their age
  Today                 parked cards due in the next 24 hours, overdue ones, recurring cards that run or ran
  Stalled               running cards with no update for a day; blocked or parked cards waiting more than 3 days
  Team                  on a team only: the person's cards with a deadline overdue or within 3 days, then teammates'
                        cards that changed since the last digest, newest first, from the board's team cache
  Your backlog          once a month, one line: the three cards longest in it, "still wanted?"
  What you keep         one line, when old entries of the person's knowledge ask whether they are still true
  Meters                one line, when a meters file exists
With "Overview in the morning digest" on (meta/settings.overviewInDigest), each run also asks the home session for a
written overview, and the card starts with the latest one of the last 24 hours (board_overview.py). On a day with an overview of the team it asks for
none: that one comes first on the card (board_team_overview.sync_digest). The digest itself never calls a model.
Every section but Waiting on you and Team lists its cards in board order. The digest card and its result cards are
left out. Notes waiting, tracked changes and blocked cards are cards on the board, so they show in the other sections.
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import board
import board_ask
import board_cards
import board_ice
import board_items
import board_overview
import board_share
import board_usage

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python before 3.9
    ZoneInfo = None

DAY = timedelta(days=1)
STALLED_RUNNING = DAY
STALLED_WAITING = timedelta(days=3)
REASON_CHARS_MAX = 120
BLOCK_ENTRIES_MAX = 4     # entries per section on the result card: with every section full, 28 of check's 30 lines
TEAM_BLOCK_ENTRIES_MAX = 3  # the same when the digest has a Team section: with all five full, 28 lines again
TEAM_DEADLINES_MAX = 2    # deadline lines in the Team section on the card, so teammates' moves still show
DEADLINE_SOON = timedelta(days=3)
CLOCK_SLACK = timedelta(hours=1)  # a short time text up to this far ahead of now still counts as today's
ICE_TITLE_MAX = 50
RUN_LINES_MAX = 20
TITLE = "Morning digest"


# Times and zones.

def machine_zone():
    """This machine's zone as zoneinfo spells it: $TZ when it names a listed zone, else the zone /etc/localtime links
    to, else UTC with a line on stderr. A posix/ or right/ prefix is dropped and case is ignored, since a
    case-insensitive disk would also load a misspelled name."""
    candidates = [os.environ.get("TZ", "").lstrip(":")]
    link = os.path.realpath("/etc/localtime")
    if "zoneinfo/" in link:
        candidates.append(link.split("zoneinfo/", 1)[1])
    try:
        import zoneinfo
        listed = {name.lower(): name for name in zoneinfo.available_timezones()}
    except ImportError:
        listed = {}
    for name in candidates:
        for prefix in ("posix/", "right/"):
            if name.startswith(prefix):
                name = name[len(prefix):]
        if name.lower() in listed:
            return listed[name.lower()]
    print("This machine's time zone is not one zoneinfo lists: the morning digest uses UTC.", file=sys.stderr)
    return "UTC"


def zone_of(name):
    if ZoneInfo is None:
        return None
    try:
        return ZoneInfo(name)
    except Exception:
        return None


def shown(moment, zone):
    """MM-DD HH:MM in the zone."""
    return moment.astimezone(zone).strftime("%m-%d %H:%M")


def age(since, now):
    """How long ago, in whole days, hours or minutes."""
    seconds = max(0, int((now - since).total_seconds()))
    if seconds >= 86400:
        return str(seconds // 86400) + " d"
    if seconds >= 3600:
        return str(seconds // 3600) + " h"
    return str(seconds // 60) + " min"


def item_time(item, asked_at, now):
    """When an ask was written: the `at` of its `ask` transcript line (asked_at, ISO), else its updatedAt, else its
    `updated`, short text in UTC read in the common forms ("HH:MM", "MM-DD HH:MM", "YYYY-MM-DD HH:MM", each with or
    without " UTC"; a date without a year or a time without a date is the latest one not after now), else None."""
    for text in (asked_at, item.get("updatedAt")):
        moment = board.parse_time(text) if text else None
        if moment is not None:
            return moment
    text = str(item.get("updated") or "").strip()
    text = text[:-4].strip() if text.endswith(" UTC") else text
    for form, filled in (("%Y-%m-%d %H:%M", text), ("%Y-%m-%d %H:%M", str(now.year) + "-" + text), ("%Y-%m-%d %H:%M", now.strftime("%Y-%m-%d ") + text)):
        try:
            moment = datetime.strptime(filled, form).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if moment > now + CLOCK_SLACK and filled != text:  # no year or no date: the latest such time not after now
            moment = moment - DAY if len(text) <= 5 else moment.replace(year=now.year - 1)
        return moment
    return None


def short(text):
    """The first line of a text, cut to REASON_CHARS_MAX characters."""
    line = str(text or "").strip().split("\n", 1)[0].strip()
    return line if len(line) <= REASON_CHARS_MAX else line[:REASON_CHARS_MAX - 3].rstrip() + "..."


# The cards.

def is_server_card(card):
    return isinstance(card.get("repeat"), dict) and card["repeat"].get("by") == "server"


def digest_card(cards, meta):
    """The board's digest card: the one meta/board.digestCard names, else the first card the server runs, else None."""
    named = next((card for card in cards if card["id"] == meta.get("digestCard")), None)
    return named or next((card for card in cards if is_server_card(card)), None)


def board_order(cards, meta_docs):
    """The cards as the page lists them: with a manual order (meta/order), cards it does not name first, newest
    number first, then the rest in its order; without one, by card number."""
    order = next((doc for doc in meta_docs if doc["id"] == "order"), {}).get("ids")
    if not isinstance(order, list):
        return sorted(cards, key=board.number_key)
    place = {card_id: index for index, card_id in enumerate(order)}
    unnamed = sorted((card for card in cards if card["id"] not in place), key=board.number_key, reverse=True)
    return unnamed + sorted((card for card in cards if card["id"] in place), key=lambda card: place[card["id"]])


def entry(card, reason):
    """One line of the digest. `team` marks one that may hold a teammate's words: a card with `team` (a note, a tracking
    card, a card of answers), or one blocked by a teammate's card, whose text names that card (see own_part)."""
    line = {"id": card["id"], "card": board.card_label(card), "title": str(card.get("title") or card["id"]), "reason": reason}
    blocked_by = card.get("blockedBy") if isinstance(card.get("blockedBy"), dict) else {}
    if card.get("team") is not None or blocked_by.get("member"):
        line["team"] = True
    return line


def own_part(digest):
    """The digest without the Team section and every entry that may hold a teammate's words: what the phone page may show, without
    the lines quoted from a chat, which that page never holds either,
    since the copy leaves this machine (see mirror.copied_blocks)."""
    def own(item):
        return dict(item, reason="a new line in its chat") if item.get("fromChat") else item
    sections = [dict(section, entries=[own(item) for item in section["entries"] if not item.get("team")]) for section in digest["sections"] if section["key"] != "team"]
    return dict(digest, ice=None, kept=None, sections=[section for section in sections if section["entries"]])  # what lies in the backlog, and what the person keeps, is not on that page


def default_since(board_docs, now):
    """The previous digest's time (the digest card's repeat.lastRunAt), else 24 hours before now."""
    cards = board_docs.get("streams", [])
    card = digest_card(cards, board.meta_board(board_docs))
    last = board.parse_time(card["repeat"].get("lastRunAt")) if card and card["repeat"].get("lastRunAt") else None
    return last or now - DAY


# The digest.

def build(board_docs, now, since, meters=None, team=None, to_confirm=0):
    """The digest of a board. `board_docs` maps each collection to its documents, each its fields with the id added,
    as board.py's read_board gives them. `meters` is what GET /api/meters answers, or None. `team` is the board's
    team cache (board_team.py, data/team_cache.json), or None when the board is on no team. `to_confirm`: how many old entries of what the person keeps ask whether they are
    still true (board_uses.to_confirm)."""
    meta = board.meta_board(board_docs)
    cards = board_docs.get("streams", [])
    ours = digest_card(cards, meta)
    zone_name = ours["repeat"].get("tz") if ours else machine_zone()
    zone = zone_of(zone_name) or timezone.utc
    # The digest card, and the one meta/board names even after it was deleted, with their result cards.
    left_out = {card_id for card_id in (ours["id"] if ours else None, meta.get("digestCard")) if isinstance(card_id, str)}
    live = [card for card in board_order(cards, board_docs.get("meta", []))
            if not card.get("archived") and card["id"] not in left_out and card.get("parent") not in left_out and not board_share.is_run_result(card)]
    reads = {doc["id"]: doc.get("at") for doc in board_docs.get("reads", [])}
    sections = [
        ("unread", "Since you last read", unread_entries(live, reads, board_docs.get("talk", []), board_docs.get("items", []))),
        ("waiting", "Waiting on you", waiting_entries(live, board_docs.get("items", []), board_docs.get("talk", []), now)),
        ("today", "Today", today_entries(live, cards, now, since, zone)),
        ("stalled", "Stalled", stalled_entries(live, now, board_docs.get("items", []))),
        ("team", "Team", team_entries(live, team, now, since, zone) if team is not None else []),
    ]
    return {"board": str(meta.get("title") or ""), "at": board.iso(now), "since": board.iso(since), "zone": zone_name,
            "sections": [{"key": key, "title": title, "entries": entries} for key, title, entries in sections if entries],
            "ice": ice_line(cards, board_docs.get("items", []), ours, now, zone), "kept": kept_line(to_confirm), "meters": meters_line(meters, zone, board_usage.running_out(board_docs.get("meta", []), now))}


def ice_line(cards, items, ours, now, zone):
    """In the first digest of a month, {text, cards}: the line about the cards longest in the person's backlog and their ids, else None. While no
    digest with the line was read this month, the next one has it again, since a new digest closes the one before. A digest card
    that never ran has no month before this one, so it does not ask."""
    last = board.parse_time(ours["repeat"].get("lastRunAt")) if ours and ours["repeat"].get("lastRunAt") else None
    found = board_ice.longest(cards)
    if not found or last is None:
        return None
    month = lambda moment: moment.astimezone(zone).strftime("%Y-%m")
    if month(last) == month(now):
        asked = {card["id"] for card in cards if card.get("parent") == ours["id"] and board_share.is_run_result(card)
                 and month(board.parse_time(card["run"].get("at")) or now) == month(now) and any(block.get("cards") for block in card.get("blocks") or [])}
        if not asked or any(item.get("stream") in asked and item.get("choice") for item in items):
            return None
    names = [(board.card_label(card) + " " + board_share.cut_text(card.get("title") or card["id"], ICE_TITLE_MAX)).strip() + " (since " + card["onIce"][:10] + ")" for card in found]
    return {"text": "In your backlog longest: " + ", ".join(names) + ". Still wanted?", "cards": [card["id"] for card in found]}


def kept_line(count):
    return (str(count) + (" old knowledge item asks" if count == 1 else " old knowledge items ask") + ": still true? See Your knowledge, below the cards.") if count else None


def unread_entries(live, reads, talk, items=()):
    """Cards with news after their read mark (the later of the card's readAt and its reads document): an updatedAt
    after it, or a transcript line of Claude's after it, as the page counts them (board.html `facts`). Each says what changed:
    the card's news, else the newest line in its chat, else its state."""
    newest_line = {}
    for line in talk:
        if line.get("who") == "claude" and line.get("at"):
            before = newest_line.get(line.get("stream"))
            newest_line[line.get("stream")] = line if before is None or str(line["at"]) >= str(before["at"]) else before
    found = []
    for card in live:
        mark = max(str(card.get("readAt") or ""), str(reads.get(card["id"]) or ""))
        updated = board.parse_time(card.get("updatedAt")) is not None and str(card["updatedAt"]) > mark
        line = newest_line.get(card["id"])
        line = line if line and str(line["at"]) > mark and board.parse_time(line["at"]) is not None else None
        if updated and short(card.get("news")):
            found.append(entry(card, short(card["news"])))
        elif line and short(line.get("text")):
            found.append(dict(entry(card, short(line["text"])), fromChat=True))
        elif updated or line:
            found.append(entry(card, state_words(card, items)))
    return found


def state_words(card, items=()):
    """Where a card stands (board_items.place) as the digest says it, with the card's own words for it."""
    state, place = str(card.get("state") or "idle"), board_items.place(card, items)
    if place != state and place in ("you", "running"):
        return {"you": "now needs you", "running": "now running"}[place]
    if place == "parked" != state:
        return "now parked, waits on " + board_items.waits_on(card, items)
    state = place if state == "you" else state
    if state == "parked":
        return "now parked" + (", waiting on " + short(card["waitingOn"]) if card.get("waitingOn") else "")
    if state not in board_cards.STATES:
        return "has a state the board does not know, " + short(state)
    words = short(card.get({"running": "running", "blocked": "blocked", "idle": "next"}.get(state)))
    return {"you": "now needs you", "idle": "now idle"}.get(state, "now " + state) + ((": next, " if state == "idle" else ": ") + words if words else "")


def waiting_entries(live, items, talk, now):
    """Open asks of Claude on cards in play, oldest first. An ask with no readable time goes last."""
    cards = {card["id"]: card for card in live}
    asked_at = {}
    for line in talk:
        if line.get("kind") == "ask" and line.get("item") and line.get("at"):
            asked_at[line["item"]] = min(asked_at.get(line["item"], line["at"]), line["at"])
    asks = [(item_time(item, asked_at.get(item["id"]), now), item) for item in items
            if item.get("stream") in cards and item.get("status") == "open" and item.get("askedBy") != "you"]
    asks.sort(key=lambda pair: (pair[0] is None, pair[0] or now))
    def reason(asked, item):
        ask = board_items.ask_id(item, cards[item["stream"]])
        title = short(item.get("title"))
        return (ask + " " if ask else "") + title + (" " if title.endswith("?") else ", ") + (age(asked, now) if asked else "age unknown")
    return [dict(entry(cards[item["stream"]], reason(asked, item)), item=item["id"], ask=board_items.ask_id(item, cards[item["stream"]]),
                 **({"team": True} if item.get("askedBy") == "team" else {})) for asked, item in asks]


def today_entries(live, cards, now, since, zone):
    """Parked cards overdue or due within a day, and recurring cards whose next run is within a day or whose last run
    came after `since`, with their last result card."""
    found = []
    for card in live:
        due = board.parse_time(card.get("due")) if card.get("state") == "parked" and card.get("due") else None
        waiting = ", waiting on " + str(card.get("waitingOn")) if card.get("waitingOn") else ""
        if board.is_recurring(card):
            reason = recurring_reason(card, due, cards, now, since, zone)
            if reason:
                found.append(entry(card, reason))
        elif due is not None and due <= now:
            found.append(entry(card, "overdue since " + shown(due, zone) + waiting))
        elif due is not None and due <= now + DAY:
            found.append(entry(card, "due " + shown(due, zone) + waiting))
    return found


def recurring_reason(card, due, cards, now, since, zone):
    repeat = card["repeat"]
    if repeat.get("paused"):
        return None
    last_run = board.parse_time(repeat.get("lastRunAt")) if repeat.get("lastRunAt") else None
    ran = last_run is not None and last_run > since
    if not ran and (due is None or due > now + DAY):
        return None
    parts = []
    if due is not None:
        parts.append(("overdue since " if due <= now else "next run ") + shown(due, zone))
    if ran:
        results = [other for other in cards if other.get("parent") == card["id"]]
        newest = max(results, key=lambda other: board.whole_number(other.get("sub")), default=None)
        parts.append("last run " + shown(last_run, zone) + (": " + board.card_name(newest) if newest else ""))
    return ", ".join(parts) or None


def stalled_entries(live, now, items=()):
    """Cards without an update for long. One whose agent works on a reply it has read does not stand still."""
    found = []
    for card in live:
        updated = board.parse_time(card.get("updatedAt")) if card.get("updatedAt") else None
        quiet = now - updated if updated else None
        state = card.get("state")
        if state == "blocked" and isinstance(card.get("team"), dict) and card["team"].get("track"):
            continue  # it follows a teammate's card, and waits for nothing
        if state != "running" and board_items.place(card, items) == "running":
            continue
        if state == "running" and (quiet is None or quiet > STALLED_RUNNING):
            found.append(entry(card, "running, no update for " + (age(updated, now) if updated else "an unknown time")))
        elif state == "blocked" and (quiet is None or quiet > STALLED_WAITING):
            found.append(entry(card, "blocked for " + (age(updated, now) if updated else "an unknown time") + (": " + short(card.get("blocked")) if card.get("blocked") else "")))
        elif state == "parked" and not board.is_recurring(card) and (quiet is None or quiet > STALLED_WAITING):
            found.append(entry(card, "parked for " + (age(updated, now) if updated else "an unknown time") + (", waiting on " + str(card["waitingOn"]) if card.get("waitingOn") else "")))
    return found


def without_titles(team):
    """The team cache with no words of a teammate in it, for `board.py digest`: an agent reads what that prints, and the person has not passed their cards on
    (board_passed.py). The digest on the board's own card names them."""
    if team is None:
        return None
    bare = lambda cached: dict(cached, card={key: value for key, value in (cached.get("card") or {}).items() if key in ("id", "label", "state")})
    return dict(team, backlogReady=0, cards={member: {card_id: bare(cached) for card_id, cached in held.items()} for member, held in (team.get("cards") or {}).items()})


def team_entries(live, team, now, since, zone):
    """The person's cards with a deadline overdue or within 3 days (by date in the digest's zone), then teammates'
    cards whose effectiveAt (when the hub took their change) is after `since`, newest first, as "<Name>: <label>
    <title> is now <state>", or "now needs <Name>" for a card in state you. The person's own cards in the cache are left out by memberId."""
    found = []
    today = now.astimezone(zone).date()
    for card in live:
        deadline = card.get("deadline")
        if card.get("state") == "done" or not board_share.is_date(deadline):
            continue
        day = datetime.strptime(deadline, "%Y-%m-%d").date()
        if day < today:
            found.append(entry(card, "overdue since " + deadline))
        elif day <= today + DEADLINE_SOON:
            found.append(entry(card, "due " + deadline))
    names = {member.get("id"): member.get("name") for member in team.get("members") or []}
    moved = []
    for member_id, held in (team.get("cards") or {}).items():
        if member_id == team.get("memberId"):
            continue
        for cached in held.values():
            at = board.parse_time(cached.get("effectiveAt")) if isinstance(cached.get("effectiveAt"), str) else None
            if at is None or at <= since:
                continue
            card = cached.get("card") or {}
            name = str(names.get(member_id) or member_id)
            state = str(card.get("state") or "idle")
            now_text = " now needs " + name if state == "you" else " is now " + state
            line = " ".join(part for part in (str(card.get("label") or ""), short(card.get("title"))) if part) + now_text
            moved.append((at, {"id": card.get("id"), "member": member_id, "card": "", "title": name, "reason": line}))
    moved.sort(key=lambda pair: pair[0], reverse=True)
    ready = team.get("backlogReady") or 0  # their number alone. An agent does not read even that (without_titles)
    waits = [{"id": None, "member": "", "card": "", "title": "Team backlog", "reason": "1 card is ready" if ready == 1 else str(ready) + " cards are ready"}] if ready else []
    return found + waits + [line for _, line in moved]


def meters_line(meters, zone, running_out=()):
    """One line of the meters, with the limits about to be used up (board_usage.running_out), or None when there are none."""
    warned = [one["name"] + "'s " + one["label"] + " used up about " + shown(board.parse_time(one["usedUp"]), zone) for one in running_out]
    if not meters or not meters.get("at"):
        return ", ".join(warned) or None
    parts = []
    if meters.get("ctx") is not None:
        parts.append("context " + str(meters["ctx"]) + "%")
    if meters.get("h5") is not None:
        reset = board.parse_time(meters.get("h5reset")) if isinstance(meters.get("h5reset"), str) else None
        parts.append("5 h " + str(meters["h5"]) + "%" + (" (resets " + shown(reset, zone) + ")" if reset else ""))
    if meters.get("d7") is not None:
        parts.append("7 d " + str(meters["d7"]) + "%")
    at = board.parse_time(meters["at"])
    return ", ".join(parts + warned) + (", as of " + shown(at, zone) if at else "") if parts or warned else None


# Rendering.

def entry_line(item):
    return (item["card"] + " " if item["card"] else "") + item["title"] + ": " + item["reason"]


def heading(digest):
    at = board.parse_time(digest["at"])
    zone = zone_of(digest["zone"]) or timezone.utc
    return TITLE + (" of " + digest["board"] if digest["board"] else "") + ", " + at.astimezone(zone).strftime("%Y-%m-%d %H:%M") + " " + digest["zone"]


def render_md(digest):
    zone = zone_of(digest["zone"]) or timezone.utc
    lines = ["# " + heading(digest), "", "Since " + shown(board.parse_time(digest["since"]), zone) + "."]
    for section in digest["sections"]:
        lines += ["", "## " + section["title"] + " (" + str(len(section["entries"])) + ")"]
        lines += ["- " + entry_line(item) for item in section["entries"]]
    if digest.get("ice"):
        lines += ["", "## Your backlog", digest["ice"]["text"]]
    if digest.get("kept"):
        lines += ["", "## Your knowledge", digest["kept"]]
    if digest["meters"]:
        lines += ["", "## Meters", digest["meters"]]
    if not digest["sections"]:
        lines += ["", "Nothing waits on you."]
    return "\n".join(lines)


def render_blocks(digest):
    """The digest as a card's blocks: a heading per section, Waiting on you as a table, the others as lists, at most
    BLOCK_ENTRIES_MAX entries each (TEAM_BLOCK_ENTRIES_MAX when there is a Team section)."""
    zone = zone_of(digest["zone"]) or timezone.utc
    blocks = [{"t": "p", "v": "Since " + shown(board.parse_time(digest["since"]), zone) + " " + digest["zone"] + "."}]
    on_team = any(section["key"] == "team" for section in digest["sections"])
    cap = TEAM_BLOCK_ENTRIES_MAX if on_team else BLOCK_ENTRIES_MAX
    for section in digest["sections"]:
        entries = section["entries"]
        kept = team_kept(entries, cap) if section["key"] == "team" else entries[:cap]
        more = len(entries) - len(kept)
        blocks.append({"t": "h", "v": section["title"] + " (" + str(len(entries)) + ")"})
        if section["key"] == "waiting":
            rows = [[item["card"], item["title"], item["reason"]] for item in kept]
            blocks.append({"t": "table", "head": ["Card", "Title", "Ask, age"], "rows": rows})
        else:
            blocks.append({"t": "list", "v": [entry_line(item) for item in kept]})
        if more > 0:
            blocks.append({"t": "p", "v": "... and " + str(more) + " more."})
    if digest.get("ice"):
        blocks.append({"t": "p", "v": digest["ice"]["text"], "cards": digest["ice"]["cards"]})  # the page links them
    if digest.get("kept"):
        blocks.append({"t": "p", "v": digest["kept"]})
    if digest["meters"]:
        blocks.append({"t": "p", "v": "Meters: " + digest["meters"]})
    if not digest["sections"]:
        blocks.append({"t": "p", "v": "Nothing waits on you."})
    return blocks


def team_kept(entries, cap):
    """The Team entries the card shows: at most TEAM_DEADLINES_MAX deadlines, then teammates' moves (entries with a
    member) up to the cap."""
    deadlines = [item for item in entries if "member" not in item][:TEAM_DEADLINES_MAX]
    moves = [item for item in entries if "member" in item]
    return deadlines + moves[:max(0, cap - len(deadlines))]


def summary(digest):
    """The result card's summary: the task in a few words, then how the run went."""
    counts = [str(len(section["entries"])) + ((" change" if len(section["entries"]) == 1 else " changes") if section["key"] == "unread" else " " + section["title"].lower())
              for section in digest["sections"]]
    return "Morning digest since your last read: " + (", ".join(counts) if counts else "nothing waits on you") + "."


def news_line(digest, label, day):
    """The recurring card's news: the last run, with what in it asks for the person (waiting on them, stalled)."""
    counts = [str(len(section["entries"])) + " " + section["title"].lower() for section in digest["sections"] if section["key"] in ("waiting", "stalled")]
    return "Last digest: " + label + " (" + day + "): " + (", ".join(counts) if counts else "nothing waits on you") + "."


# The recurring card's summary and "What it does" section say the task and its schedule. A run rewrites them from the
# schedule as it is (so Edit schedule shows) and never puts the last run there: that goes in news and the Runs list.

def task_summary(repeat, team=False):
    """`team`: the board is on a team, so the digest has its Team part."""
    words = board.schedule_words(repeat)
    return (words[:1].upper() + words[1:] + ": the board's server writes a digest of this board (since your last read, waiting on you,"
            " today, stalled" + (", team" if team else "") + ") on a card under this one.")


def what_it_does(no, team=False):
    parts = ("The digest has five parts: what changed since you last read the board, what waits on you, what is due or runs today, what has stalled,"
             " and on the team your deadlines and teammates' cards that changed, then the meters." if team else
             "The digest has four parts: what changed since you last read the board, what waits on you, what is due or runs today, and what has stalled, then the meters.")
    return [{"t": "h", "v": "What it does"},
            {"t": "list", "v": ["Each run writes a digest of this board on a new card under this one (W" + str(no) + ".n), which waits for you with one button, Read. No session is needed.",
                                parts,
                                "Read finishes the digest's card. A new digest finishes one you did not read, so at most one waits. Pause or archive this card to stop the digests; Edit schedule changes the time."]}]


def runs_of(card):
    """The run lines: the first list under a heading that starts with "Runs", before the next heading. A person may
    have renamed the heading ("Runs (newest first)") or put a line of text above the list."""
    under_runs = False
    for block in card.get("blocks") or []:
        if block.get("t") == "h":
            under_runs = str(block.get("v") or "").startswith("Runs")
        elif under_runs and block.get("t") == "list":
            return list(block.get("v") or [])
    return []


# The server's side. The board's server calls make_digest_card once at its start and run_due at its start and once a
# minute, each with the server's Store. They write through the Store, so the usual checks apply.

def board_docs_of(store, agents=False):
    """Without the cards of what the person asked on a discussion (board_ask.py)."""
    return board_ask.without({name: [dict(doc["data"], id=doc["id"]) for doc in (store.for_agents(name) if agents else store.listing(name))] for name in ("meta", "streams", "items", "reads", "talk")})


def schedule_of(repeat):
    """The fields of a schedule. The server keeps the schedule it parked the card for, so it sees an edited one."""
    return {key: repeat.get(key) for key in ("every", "hours", "at", "day", "tz")}


def period(repeat):
    return {"hours": timedelta(hours=repeat.get("hours") or 1), "daily": DAY}.get(repeat.get("every"), 7 * DAY)


def next_due(repeat, now, due=None):
    """The next run after now, counted from the due just handled (so an hours schedule keeps its beat). After a run
    that came more than a quarter interval late, the first scheduled time at least a quarter interval after now: a
    server back at 08:30 runs the missed 09:00 of yesterday then and skips today's 09:00; back at 22:00, it keeps
    tomorrow's 09:00."""
    quarter = period(repeat) / 4
    after = now + quarter if due is not None and now - due > quarter else now
    return board.next_run(repeat, after, anchor=due)


def parking(repeat, now, due=None):
    """The fields that park a server card for its next run."""
    return {"state": "parked", "waitingOn": "the next run", "due": board.iso(next_due(repeat, now, due)), "atDue": "check",
            "dueHandled": None, "parkedBy": None, "serverSchedule": schedule_of(repeat)}


def make_digest_card(store, now):
    """Makes the board's digest card once: never when meta/board names one already (so a card the person deleted or
    archived stays so), and not on a board without a numbered card (the person's first card is W1). Daily at 09:00
    in this machine's zone. The card number is taken as new_card takes it, pinned on meta/board's version. Not with
    RIVER_BOARD_DIGEST_CARD=off, which the test suite sets so its boards hold only the cards its tests write."""
    if os.environ.get("RIVER_BOARD_DIGEST_CARD") == "off":
        return None
    with store.lock:
        meta = store.get("meta", "board")
        if meta and "digestCard" in meta["data"]:
            return None
        streams = [doc["data"] for doc in store.listing("streams")]
        if not any(board.has_number(card) for card in streams):
            return None
        counter = meta["data"].get("lastNo") if meta else 0
        no = max([board.whole_number(counter)] + [card["no"] for card in streams if board.has_number(card)]) + 1
        card_id = store.new_id("streams")
        repeat = {"every": "daily", "hours": None, "at": "09:00", "day": None, "tz": machine_zone(), "by": "server",
                  "paused": False, "running": False, "runStartedAt": None, "lastRunAt": None, "missed": 0, "lastSub": 0}
        card = dict(parking(repeat, now), no=no, title=TITLE, repeat=repeat,
                    order=max((card.get("order") or 0 for card in streams), default=0) + 1,
                    updatedAt=board.iso(now), updated=board.iso(now)[5:16].replace("T", " "),
                    summary=task_summary(repeat), blocks=what_it_does(no),
                    news="New: a morning digest of the board, written by the board's server.")
        counter_write = ({"op": "update", "collection": "meta", "doc_id": "board", "data": {"lastNo": no, "digestCard": card_id}, "if_version": meta["version"]}
                         if meta else {"op": "set", "collection": "meta", "doc_id": "board", "data": {"lastNo": no, "digestCard": card_id}})
        store.write([counter_write, {"op": "set", "collection": "streams", "doc_id": card_id, "data": card}])
        return card_id


def run_due(store, now=None, meters=None, team=None, to_confirm=None):
    """For each card the server runs, not archived and not paused: parked and past its due, write the digest as a
    result card and park the card for its next run; parked for another schedule (after Edit schedule), or idle with no
    due (after Resume), park it for its next run. Any other state is left as the person or a session set it. Several
    missed runs give one digest. `now` is read inside the store's lock unless given (the tests give a fake one).
    `meters` is a function that returns the meters, or None; `team` one that returns the team cache, or None when
    the board is on no team. First, an overview a digest still waits for is asked for (board_overview.py). Returns the
    ids of the result cards written."""
    written = []
    with store.lock:
        clock = (lambda: now) if now else (lambda: datetime.now(timezone.utc))
        ask = board_overview.waiting_digest_request([dict(doc["data"], id=doc["id"]) for doc in store.listing("meta")], clock())
        if ask:
            store.write([ask])
        for doc in store.listing("streams"):
            if not is_server_card(doc["data"]) or doc["data"].get("archived") or doc["data"]["repeat"].get("paused"):
                continue
            try:
                written += run_one(store, doc, clock(), meters, team, to_confirm)
            except Exception as error:
                # The store refuses a parked card whose due is not in the future: a scheduled time passed between
                # reading the clock and the write. Once more with the time as it is now.
                if getattr(error, "status", None) != 400 or "a parked card needs" not in str(error):
                    raise
                written += run_one(store, doc, clock(), meters, team, to_confirm)
    return written


def run_one(store, doc, now, meters, team=None, to_confirm=None):
    card = doc["data"]
    due = board.parse_time(card.get("due")) if card.get("state") == "parked" and card.get("due") else None
    if due is not None and due <= now:
        return [run_card(store, doc, due, now, meters() if meters else None, team() if team else None, to_confirm() if to_confirm else 0)]
    resumed = card.get("state") == "idle" and card.get("due") is None
    if resumed or (due is not None and card.get("serverSchedule") != schedule_of(card["repeat"])):
        on_team = team is not None and team() is not None
        store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "if_version": doc["version"],
                      "data": dict(parking(card["repeat"], now), repeat={"running": False, "runStartedAt": None}, summary=task_summary(card["repeat"], on_team))}])
    return []


def run_card(store, doc, due, now, meters, team_cache=None, to_confirm=0):
    """One run: the result card and the parked recurring card in one batch, pinned on the recurring card's version."""
    card, repeat = doc["data"], doc["data"]["repeat"]
    board_docs = board_docs_of(store)
    last = board.parse_time(repeat.get("lastRunAt")) if repeat.get("lastRunAt") else None
    digest = build(board_docs, now, last or now - DAY, meters, team_cache, to_confirm)
    # The same digest of the board as an agent sees it. Where one line differs, an agent sees the own part alone (board_passed.holds_team_part), which is made
    # from this one, so that no line of any kind can bring it a teammate's words.
    for_agents = build(board_docs_of(store, agents=True), now, last or now - DAY, meters, without_titles(team_cache), to_confirm)
    on_team = team_cache is not None
    zone = zone_of(digest["zone"]) or timezone.utc
    streams = board_docs["streams"]
    sub = max([board.whole_number(other.get("sub")) for other in streams if other.get("parent") == doc["id"]] + [board.whole_number(repeat.get("lastSub"))]) + 1
    label = "W" + str(card["no"]) + "." + str(sub)
    missed = board.missed_runs(repeat, due, now)
    covers = [{"t": "p", "v": "Covers " + str(missed) + (" missed run." if missed == 1 else " missed runs.")}] if missed else []
    ask_overview, overview = board_overview.in_digest(board_docs["meta"]) and not (team_cache or {}).get("overviewComes"), board_overview.overview_doc(board_docs["meta"])
    written = board_overview.digest_blocks(board_overview.texts_of(overview), now) if ask_overview else []
    result = {"no": card["no"], "sub": sub, "parent": doc["id"], "title": TITLE + ", " + now.astimezone(zone).strftime("%Y-%m-%d"),
              "state": "you", "blocks": written + covers + render_blocks(digest), "copyBlocks": covers + render_blocks(own_part(for_agents)), "summary": summary(digest), "news": summary(digest),
              "run": dict({"at": board.iso(now), "missed": missed}, **({} if digest["sections"] else {"quiet": True}), team=render_blocks(digest) != render_blocks(for_agents)), "order": max((other.get("order") or 0 for other in streams), default=0) + 1,
              "updatedAt": board.iso(now), "updated": board.iso(now)[5:16].replace("T", " ")}
    for field in ("owner", "area"):
        if card.get(field):
            result[field] = card[field]
    line = shown(now, timezone.utc) + " UTC opened " + label + (" (covers " + str(missed) + " missed runs)" if missed else "")
    parent = dict(parking(repeat, now, due),
                  repeat={"lastRunAt": board.iso(now), "lastSub": sub, "missed": 0, "running": False, "runStartedAt": None},
                  blocks=what_it_does(card["no"], on_team) + [{"t": "h", "v": "Runs"}, {"t": "list", "v": ([line] + runs_of(card))[:RUN_LINES_MAX]}],
                  summary=task_summary(repeat, on_team), news=news_line(digest, label, now.astimezone(zone).strftime("%m-%d")))
    card_id = store.new_id("streams")
    store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "if_version": doc["version"], "data": parent},
                 {"op": "set", "collection": "streams", "doc_id": card_id, "data": result},
                 {"op": "add", "collection": "items", "data": board_items.read_ask(card_id, board.iso(now))}]
                + superseded(board_docs, doc["id"], now.astimezone(zone).strftime("%Y-%m-%d"), now)
                + ([board_overview.digest_request(overview, now)] if ask_overview else []))
    return card_id


def superseded(board_docs, digest_id, day, now):
    """The writes that finish the digests the person did not read, so at most one waits: the item closes with a line on
    the digest that takes its place, and the card is done."""
    cards = {card["id"]: card for card in board_docs["streams"] if card.get("parent") == digest_id and board_share.is_run_result(card)}
    writes = []
    for item in board_docs["items"]:
        if item.get("stream") not in cards or item.get("status") != "open" or not board_items.is_read_ask(item):
            continue
        writes.append({"op": "update", "collection": "items", "doc_id": item["id"],
                       "data": {"status": "closed", "answer": "Superseded by the digest of " + day + ".", "updatedAt": board.iso(now)}})
        if cards[item["stream"]].get("state") == "you":
            writes.append({"op": "update", "collection": "streams", "doc_id": item["stream"], "data": {"state": "done"}})
    return writes
