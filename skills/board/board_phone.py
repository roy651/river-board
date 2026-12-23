"""The board on the phone: when the home session reads the private claude.ai page (the schedule), and what a reply
written on that page does to the board (the import). See the skill's "Board on the phone".

The schedule. A small session of its own, the helper (board_phone_helper.py), reads the page while it is alive
(helper_alive): after a push for new asks (meta/mirror.pushAt) every minute for 10 minutes, every 10 minutes up to the
hour, then every hour for as long as an ask is open. Without it the home session reads, whose
turns cost far more: after 2, 5 and 10 minutes, then as above, up to meta/settings.pollHours (8 by default). Quiet hours
(meta/settings.quietHours, off by default) drop the hourly reads inside them. No timed read while the box is off,
before the first push, when no ask is open on the copy, past the last hour, or while the board page is in use at the
Mac. The next read is the first slot after the later of the last read (polledAt) and the last slot the waiter woke for
(pollHandled), so slots missed during a pause collapse into one read.

The import. A reply is a document the page wrote once, `replies/<id>`, naming its ask by `ref` (a hash of the item
id) with `rev` (a digest of the ask's title and options) and `ans` (a digest of its answer state) as the phone saw
them. A reply is applied to the item only when the item is still open or answered and both digests still match, or
when its `ans` is that of the copy an earlier phone reply answered and the item's answer is still that reply's: a later
reply from the same copy replaces the earlier one. Otherwise it becomes a note item on the card, or a log line, for the
session to ask about. A note (`kind` "note") names a card instead of an ask, by its document id on the copy, and
becomes a note item on that card. The reply id is written on the board in the same batch as its effect (an item's `phoneReplies`,
a log line's `phoneReply`), and every reply id is looked for on the whole board first, so a reply is applied at most
once whichever path brings it.

Pure: no file, no server, no clock of its own. board.py does the reading and writing.
"""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

import board_items

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python before 3.9
    ZoneInfo = None

POLL_HOURS = 8                         # meta/settings.pollHours when absent
TURN_READ_AFTER = timedelta(minutes=60)  # outside a read window, a turn reads when the last read is this old
# A slot missed while no waiter ran is read late, but not once the window closed more than this long ago.
LATE_READ_GRACE = timedelta(minutes=5)
FLIP_READ_AFTER = timedelta(minutes=5)  # the board page coming into use reads only when the last read is this old
HELPER_AWAY = timedelta(minutes=3)      # the helper counts as alive this long after its start or since its waiter was heard
HELPER_EVERY = timedelta(hours=1)       # outside the slots after a push, the helper reads this often while an ask is open
HELPER_STARTS = ((3, timedelta(hours=1), "an hour"), (12, timedelta(days=1), "a day"))  # no more starts than this
FLIP_OUT_READ_AFTER = timedelta(minutes=1)  # and going out of use, while the page says reads wait, when it is this old
SHARED_NOTE = "The Board copy is shared, replies are not read."
WAIT_NOTE = "Reads wait while the board is open at the Mac. The next one comes soon after you leave it."
MAX_TEXT = 4000                        # characters in a reply's words
MAX_REPLIES = 50                       # replies imported in one call; the rest wait for the next read
NOTE_CHARS = 200                       # of a reply's words, kept on a log line for an unknown or invalid reply
HH_MM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
BLOCK_HEAD = "river-board replies"
# r=<12 characters> ask=<ref 8 hex>.<rev 6 hex>.<ans 4 hex> <card label and ask number> <letter or -> <words as JSON>
BLOCK_LINE = re.compile(r'^r=(r?[A-Za-z0-9]{12}) ask=([0-9a-f]{8})\.([0-9a-f]{6})\.([0-9a-f]{4}) (.*?) ?([A-Z]|-) ("(?:[^"\\]|\\.)*")$')
# A note to a card: r=<12 characters> card=<card id 8 hex> <card label> - <words as JSON>
NOTE_LINE = re.compile(r'^r=(r?[A-Za-z0-9]{12}) card=([0-9a-f]{8}) (.*?) ?- ("(?:[^"\\]|\\.)*")$')

# What the page says under a reply that did not land as an answer, by outcome.
NOTES = {
    "late": "The ask had closed. Claude got it as a note.",
    "changed": "The ask changed. Claude got it as a note. Answer again if needed.",
    "superseded": "The answer on the board changed after you sent this. Claude got it as a note and will ask which one stands.",
    "unpassed": "The ask had closed or changed, so this was not passed on. It is in the board's log.",
    "unknown": "Claude could not find this ask on the board. It got your words as a note in the log.",
    "invalid": "Claude could not take this reply: it is too long or names an option the ask does not have.",
}
UNKNOWN_CARD = "Claude could not find this card on the board. It got your words as a note in the log."
INVALID_NOTE = "Claude could not take this note: it is empty or too long."


def parse_time(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def iso_ms(moment):
    """A time as the page writes one: ISO UTC with milliseconds."""
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def iso_exact(moment):
    """A time as ISO UTC to the microsecond: a slot written back must compare equal to the slot computed again."""
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def short_hash(value, length):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:length]


# What the copy shows of an ask, so a reply can be matched to it.

def ref(item_id):
    """The ask's name on the copy: a hash of the item id, so the id never leaves the Mac."""
    return "a" + hashlib.sha256(str(item_id).encode("utf-8")).hexdigest()[:20]


def card_ref(stream_id):
    """A card's document id on the copy, the same hash as mirror.doc_id: a note from the phone names its card by it."""
    return "c" + hashlib.sha256(str(stream_id).encode("utf-8")).hexdigest()[:20]


def rev(item):
    """A digest of the ask's title and options only, so a seenAt, updated or block write does not change it."""
    options = item.get("options") if isinstance(item.get("options"), list) else []
    return short_hash([str(item.get("title") or ""), [str(o) for o in options]], 12)


def ans(item):
    """A digest of the item's answer state: it changes when anyone answers or changes the answer."""
    return short_hash([item.get("status"), item.get("choice"), item.get("reply"), item.get("repliedAt")], 8)


# The helper, as meta/mirror says it (board_phone_helper.py writes the helper* fields, the server helperListening).

def helper_alive(mirror, now):
    """Whether the helper reads the page: its waiter is connected, or it started or was heard within HELPER_AWAY (its
    waiter is away while it reads). Not once it ended or was stopped, which leaves the reason in helperWhy."""
    if not mirror.get("helperId") or mirror.get("helperWhy"):
        return False
    times = [parse_time(mirror.get(key) or "") for key in ("helperStartedAt", "helperHeard")]
    return mirror.get("helperListening") is True or any(at is not None and now - at < HELPER_AWAY for at in times)


def helper_starts(mirror, now):
    """When helpers were started within the last day."""
    kept = mirror.get("helperStarts") if isinstance(mirror.get("helperStarts"), list) else []
    return [at for at in map(parse_time, kept) if at is not None and now - at < timedelta(days=1)]


def helper_brake(mirror, now):
    """Why no other helper is started for now although nothing else speaks against it, or "": too many were started."""
    starts = helper_starts(mirror, now)
    for most, span, words in HELPER_STARTS:
        if sum(1 for at in starts if now - at < span) >= most:
            return str(most) + " were started within " + words + ", so no new one for now."
    return ""


def helper_may_start(mirror, now):
    """Whether the home session is told to start a helper: none is alive, no hold is on (helperHold: a start that never read,
    one the person stopped, a machine where none can run), and not too many were started."""
    if not box_on(mirror) or helper_alive(mirror, now) or helper_brake(mirror, now):
        return False
    hold = parse_time(mirror.get("helperHold") or "")
    return hold is None or now >= hold


# The schedule.

def poll_hours(settings):
    hours = settings.get("pollHours")
    return hours if isinstance(hours, int) and not isinstance(hours, bool) and 1 <= hours <= 24 else POLL_HOURS


def in_quiet_hours(moment, settings):
    """True when the time falls inside meta/settings.quietHours ({from, to, zone}, times HH:MM, `to` excluded), which
    may cross midnight. Absent, or not readable: never. A zone that does not read counts as UTC."""
    quiet = settings.get("quietHours")
    if not isinstance(quiet, dict) or not HH_MM.match(str(quiet.get("from"))) or not HH_MM.match(str(quiet.get("to"))):
        return False
    zone = timezone.utc
    if ZoneInfo is not None and isinstance(quiet.get("zone"), str) and quiet["zone"]:
        try:
            zone = ZoneInfo(quiet["zone"])
        except (ValueError, KeyError, OSError):
            zone = timezone.utc
    local = moment.astimezone(zone).strftime("%H:%M")
    start, end = quiet["from"], quiet["to"]
    if start <= end:
        return start <= local < end
    return local >= start or local < end


def slots(push_at, settings, helper=True):
    """The timed reads after a push for new asks, in order: every minute to +10 min (without the helper only at 2, 5 and
    10), every 10 minutes to +60 min, then every hour to pollHours, the hourly ones inside quiet hours left out."""
    minutes = [push_at + timedelta(minutes=m) for m in (range(1, 11) if helper else (2, 5, 10))]
    tens = [push_at + timedelta(minutes=m) for m in range(20, 61, 10)]
    hours = [push_at + timedelta(hours=h) for h in range(2, poll_hours(settings) + 1)]
    return minutes + tens + [slot for slot in hours if not in_quiet_hours(slot, settings)]


def hourly_read(last, settings):
    """The helper's next read an hour after `last`, or once the quiet hours it falls in are over."""
    when = last + HELPER_EVERY
    for _ in range(24 * 60):
        if not in_quiet_hours(when, settings):
            break
        when += timedelta(minutes=1)
    return when


def box_on(mirror):
    return mirror.get("wanted") is True and mirror.get("state") == "published"


def window_end(push_at, settings):
    return push_at + timedelta(hours=poll_hours(settings))


def next_poll(mirror, settings, now, active, open_asks):
    """(the next timed read, or None, and the note the page shows when it is None). `mirror` is meta/mirror,
    `settings` meta/settings, `active` whether the board page is in use, `open_asks` whether the copy holds an open or
    answered ask. A read due at once comes as a time in the past. The helper reads on every hour while an ask is open. Without it, once the window closed (LATE_READ_GRACE after its
    last hour), none, even for slots missed while no session ran."""
    push_at = parse_time(mirror.get("pushAt")) if mirror.get("pushAt") else None
    if not box_on(mirror):
        return None, "This copy is switched off."
    helper = helper_alive(mirror, now)
    if push_at is None and not helper:
        return None, "Reads start after Claude's next push."
    if not open_asks:
        return None, "No ask is open."
    if mirror.get("readRefused"):
        return None, str(mirror["readRefused"])
    if active:
        return None, WAIT_NOTE
    done = [moment for moment in (parse_time(mirror.get("polledAt") or ""), parse_time(mirror.get("pollHandled") or "")) if moment]
    last = max(done) if done else None
    if helper:
        if last is None or (push_at is not None and push_at > last):
            return push_at or now, ""
        coming = [slot for slot in slots(push_at, settings) if slot > last] if push_at is not None else []
        return min(coming + [hourly_read(last, settings)]), ""
    end = window_end(push_at, settings)
    stopped = "Reads stopped at " + end.strftime("%H:%M") + " UTC, " + str(poll_hours(settings)) + " h after the last push."
    if now > end + LATE_READ_GRACE:
        return None, stopped
    if last is None or push_at > last:
        return push_at, ""
    for slot in slots(push_at, settings, False):
        if slot > last:
            return slot, ""
    return None, stopped


def cadence(push_at, settings, slot, helper=True):
    """(how often the reads come, the time that tier ends) for a slot of the push at `push_at`: "1 min" (without the
    helper "5 min") to 10 minutes after the push, "10 min" to the hour, then "1 h" to the window's end. The page shows this, not the next slot's
    time, since a read lands up to a minute after its slot and the shown time was always about to pass."""
    if slot <= push_at + timedelta(minutes=10):
        return "1 min" if helper else "5 min", push_at + timedelta(minutes=10)
    if slot <= push_at + timedelta(minutes=60):
        return "10 min", push_at + timedelta(minutes=60)
    return "1 h", window_end(push_at, settings)


def due_slot(mirror, settings, now, active, open_asks):
    """The slot a read due now stands for: the latest slot at or before now, so that a read that fails is not followed
    at once by a wake for each slot it missed. None when no read is due."""
    first, _ = next_poll(mirror, settings, now, active, open_asks)
    if first is None or first > now:
        return None
    push_at = parse_time(mirror.get("pushAt") or "")
    passed = [push_at] + slots(push_at, settings, helper_alive(mirror, now)) if push_at is not None else []
    return max([slot for slot in passed if first <= slot <= now], default=now)


def flip_read_due(mirror, settings, now, open_asks):
    """True when the board page coming into use reads the phone page once: inside a read window, and not when the
    last read is under FLIP_READ_AFTER old, so switching tabs away and back does not read again and again."""
    last = parse_time(mirror.get("polledAt") or "")
    return in_window(mirror, settings, now, open_asks) and (last is None or now - last >= FLIP_READ_AFTER)


def flip_out_read_due(mirror, settings, now, open_asks):
    """True when the board page going out of use reads the phone page once, so the phone page stops saying reads wait:
    inside a read window, while the copy/poll the session last wrote holds WAIT_NOTE (meta/mirror.pollNote), and not
    when the last read is under FLIP_OUT_READ_AFTER old. A read made after the flip writes copy/poll without the note,
    so switching tabs away and back does not read again."""
    last = parse_time(mirror.get("polledAt") or "")
    return (in_window(mirror, settings, now, open_asks) and mirror.get("pollNote") == WAIT_NOTE
            and (last is None or now - last >= FLIP_OUT_READ_AFTER))


def in_window(mirror, settings, now, open_asks):
    """True between an ask push and its last hour, while the box is on and an ask is open."""
    push_at = parse_time(mirror.get("pushAt")) if mirror.get("pushAt") else None
    return box_on(mirror) and open_asks and push_at is not None and push_at <= now <= window_end(push_at, settings)


def turn_read_due(mirror, settings, now, active, open_asks):
    """Whether the home session reads the page at the end of a turn: inside a read window when a slot is due, outside
    one while an ask is open when the last read is more than an hour old. Never while a pause holds."""
    if active or not box_on(mirror) or not open_asks:
        return False
    if in_window(mirror, settings, now, open_asks) and not mirror.get("readRefused"):
        when, _ = next_poll(mirror, settings, now, active, open_asks)
        return when is not None and when <= now
    last = parse_time(mirror.get("polledAt") or "")
    return last is None or now - last > TURN_READ_AFTER


# The import.

def read_listing(text):
    """The replies in what db_query or db_list returned, saved as it is: its JSON lines, each document an object with
    `id`, `data`, `version` and `updatedAt` (the summary line and anything else is skipped), or one JSON object
    {"docs": [...]} or {"documents": [...]}, or a list of documents. Returns [{id, data, version, updatedAt}].

    Raises ValueError when text that is not blank cannot be trusted: fewer documents read than the summary's count, or
    no document and none of the empty answers ({"docs": []}, [], a summary with count 0). A reader that reshaped the
    tool's text would otherwise look like a read with no reply, and the waiting replies would go unseen."""
    try:
        whole = json.loads(text)
    except ValueError:
        whole = None
    if isinstance(whole, dict) and isinstance(whole.get("docs"), list):
        found, summaries = whole["docs"], [whole]
    elif isinstance(whole, dict) and isinstance(whole.get("documents"), list):
        found, summaries = whole["documents"], [whole]
    elif isinstance(whole, list):
        found, summaries = whole, []
    else:
        found = []
        for line in text.splitlines():
            try:
                found.append(json.loads(line))
            except ValueError:
                continue
        summaries = found
    replies = []
    for doc in found:
        if not (isinstance(doc, dict) and isinstance(doc.get("id"), str) and isinstance(doc.get("data"), dict)):
            continue
        version = doc.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            continue
        replies.append({"id": doc["id"].split("/")[-1], "data": doc["data"], "version": version, "updatedAt": str(doc.get("updatedAt") or "")})
    if text.strip():
        check_listing(whole, summaries, replies)
    return replies


def check_listing(whole, summaries, replies):
    """Raises ValueError when the replies read fall short of the listing's own count, or when none were read from text
    that is not one of the empty answers."""
    counts = [s["count"] for s in summaries if isinstance(s, dict) and isinstance(s.get("count"), int) and not isinstance(s["count"], bool)]
    if counts and len(replies) < counts[0]:
        raise ValueError("the listing counts " + str(counts[0]) + " documents but " + str(len(replies)) + " could be read")
    empty = whole == [] or (isinstance(whole, dict) and whole.get("docs") == []) or counts[:1] == [0]
    if not replies and not empty:
        raise ValueError("no document could be read and the text is not an empty listing")


def block_line(reply, label, number):
    """One line of the Send now block for a reply (the page builds the same line)."""
    data = reply["data"]
    rid = reply["id"][1:] if reply["id"].startswith("r") and len(reply["id"]) == 13 else reply["id"]
    if data.get("kind") == "note":
        return "r=" + rid + " card=" + str(data.get("card", ""))[1:9] + " " + label + " - " + json.dumps(str(data.get("text") or ""), ensure_ascii=False)
    where = label + (" ask " + str(number) if number else "")
    return ("r=" + rid + " ask=" + str(data.get("item", ""))[1:9] + "." + str(data.get("rev", ""))[:6] + "." + str(data.get("ans", ""))[:4]
            + " " + where + " " + (data.get("choice") or "-") + " " + json.dumps(str(data.get("text") or ""), ensure_ascii=False))


def parse_block(text):
    """(replies, unread lines) of a pasted Send now block. A reply here names its ask by the first 8 hex of its ref,
    and its rev and ans by their first 6 and 4: {id, prefix: True, data: {item, rev, ans, choice, text}}. A note names
    its card by the first 8 hex of the card's document id: {id, prefix: True, data: {kind: "note", card, text, ...}}."""
    lines = [line.rstrip("\r") for line in text.splitlines()]
    replies, unread = [], []
    for line in lines:
        if not line.strip() or line.startswith(BLOCK_HEAD):
            continue
        found, note = BLOCK_LINE.match(line.strip()), NOTE_LINE.match(line.strip())
        if not found and not note:
            unread.append(line)
            continue
        try:
            words = json.loads((found or note).groups()[-1])
        except ValueError:
            unread.append(line)
            continue
        if found:
            rid, ref8, rev6, ans4, _, letter, _ = found.groups()
            data = {"item": "a" + ref8, "rev": rev6, "ans": ans4, "choice": "" if letter == "-" else letter, "text": words}
        else:
            rid, card8 = note.group(1), note.group(2)
            data = {"kind": "note", "card": "c" + card8, "item": "", "rev": "", "ans": "", "choice": "", "text": words}
        replies.append({"id": rid if len(rid) == 13 else "r" + rid, "prefix": True, "version": None, "updatedAt": "", "data": data})
    return replies, unread


def known_replies(board):
    """{reply id: the outcome it had} for every reply id on the board: on an item's phoneReplies (an answered item:
    recorded, a note item: its phoneOutcome) or on a log line's phoneReply."""
    known = {}
    for item in board["items"]:
        for rid in item.get("phoneReplies") or []:
            known[str(rid)] = item.get("phoneOutcome") or "recorded"
    for line in board["log"]:
        if line.get("phoneReply"):
            known[str(line["phoneReply"])] = line.get("outcome") or "unknown"
    return known


def matching_items(board, reply):
    """The items the reply's ask names: by its whole ref, or for a pasted line by the ref's first 8 hex."""
    wanted = str(reply["data"].get("item") or "")
    if reply.get("prefix"):
        return [item for item in board["items"] if ref(item["id"]).startswith(wanted)]
    return [item for item in board["items"] if ref(item["id"]) == wanted]


def same(given, current, prefix):
    given = str(given or "")
    return current.startswith(given) and given != "" if prefix else given == current


def letters(item):
    options = item.get("options") if isinstance(item.get("options"), list) else []
    return [chr(ord("A") + n) for n in range(len(options))]


def words_of(reply):
    data = reply["data"]
    return " ".join(part for part in [str(data.get("choice") or ""), str(data.get("text") or "")] if part)


def log_write(reply, outcome, text, now):
    return {"op": "set", "collection": "log", "doc_id": "phone-" + reply["id"],
            "data": {"at": iso_ms(now), "text": text, "phoneReply": reply["id"], "outcome": outcome}}


def note_writes(reply, item, outcome, now):
    """A note item on the ask's card, as the person's own note (askedBy you, answered, no seenAt), so the card's
    session wakes for it, and its transcript line. Both carry the reply id."""
    title = str(item.get("title") or "")
    data = reply["data"]
    choice = str(data.get("choice") or "")
    text = str(data.get("text") or "")
    if outcome == "late":
        body = "From the phone, after this ask closed: " + title + ": " + " ".join(p for p in [choice, text] if p)
    elif outcome == "changed":
        body = "From the phone, answering an earlier version of: " + title + ": " + " ".join(p for p in [choice, text] if p)
    else:
        body = ("From the phone, on " + title + ", sent before the answer on the board changed: " + " ".join(p for p in [choice, text] if p)
                + ". Ask which one stands.")
    return phone_note(reply, item.get("stream"), body, outcome, now)


def set_aside(reply, item, outcome, now):
    """What a reply does that came late, or against another state of its ask than the board's: a note for the session
    (note_writes). One to an ask of an agent the board runs (`drive`) starts no turn: the agent does not wait for it, so
    it goes in the log in full, as outcome "unpassed"."""
    if not item.get("drive"):
        return {"outcome": outcome, "writes": note_writes(reply, item, outcome, now), "item": item}
    ask, given = str(item.get("title") or ""), str(reply["data"].get("choice") or "")
    options = item.get("options") if isinstance(item.get("options"), list) else []
    if given in letters(item):
        given = str(options[ord(given) - ord("A")])
    words = " ".join(part for part in [given, str(reply["data"].get("text") or "")] if part)
    line = "From the phone, " + {"late": "after this ask closed", "changed": "answering an earlier version", "superseded": "after another answer"}[outcome]
    return {"outcome": "unpassed", "writes": [log_write(reply, "unpassed", line + ": " + ask + ": " + words + ". It was not passed on.", now)], "item": item}


def phone_note(reply, stream, body, outcome, now):
    """The note item and talk line of note_writes, on the card `stream`, with the words `body`."""
    at = iso_ms(now)
    note = {"stream": stream, "kind": "question", "askedBy": "you", "title": body[:90], "reply": body, "status": "answered",
            "order": int(now.timestamp() * 1000), "repliedAt": at, "phoneReplies": [reply["id"]], "phoneOutcome": outcome}
    talk = {"stream": stream, "item": "", "who": "you", "kind": "note", "via": "phone", "phoneReply": reply["id"], "text": body, "at": at}
    return [{"op": "set", "collection": "items", "doc_id": "phone-" + reply["id"], "data": note},
            {"op": "set", "collection": "talk", "doc_id": "phone-" + reply["id"], "data": talk}]


def decide_note(reply, board, now):
    """What a note the person wrote to a card on the phone does: a note item and talk line on that card (note_writes's
    shape, outcome "note"), so its session wakes for it. A card not on the board (gone or archived) logs it as
    unknown; a `card` that is not a non-empty string, or words that are empty or too long, log it as invalid; a pasted
    short id that names two cards is ambiguous."""
    data = reply["data"]
    wanted, prefix, text = data.get("card"), bool(reply.get("prefix")), data.get("text")
    if not isinstance(wanted, str) or not wanted:
        line = "A note from the phone could not be taken (it names no card): " + str(text)[:NOTE_CHARS]
        return {"outcome": "invalid", "writes": [log_write(reply, "invalid", line, now)], "item": None}
    cards = [card for card in board["streams"] if not card.get("archived") and same(wanted, card_ref(card["id"]), prefix)]
    if len(cards) > 1:
        return {"outcome": "ambiguous", "writes": [], "item": None}
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        line = "A note from the phone could not be taken (empty or too long): " + str(text)[:NOTE_CHARS]
        return {"outcome": "invalid", "writes": [log_write(reply, "invalid", line, now)], "item": None}
    if not cards:
        line = "A note from the phone matched no card: " + text[:NOTE_CHARS]
        return {"outcome": "unknown", "writes": [log_write(reply, "unknown", line, now)], "item": None}
    return {"outcome": "note", "writes": phone_note(reply, cards[0]["id"], "From the phone: " + text, "note", now), "item": None}


def answered_copy(item, given, prefix):
    """The `ans` of the copy a reply answered, or None when the item's answer changed on the board since that copy.
    Either the item's `ans` now, or, while the item's answer is still the one a phone reply wrote (`phoneAnsAfter`),
    the `ans` of the copy that reply answered (`phoneAns`): two replies sent from one copy are both the person's, and
    the later one is their latest word."""
    current = ans(item)
    if same(given, current, prefix):
        return current
    earlier = item.get("phoneAns")
    if earlier and current == item.get("phoneAnsAfter") and same(given, earlier, prefix):
        return earlier
    return None


def decide(reply, board, versions, now):
    """What one reply does: {outcome, writes, item}. `board` holds each collection as a list of documents with their
    id, `versions` the items' versions ({id: version}). The writes go to the board's server as one batch; an answer is
    pinned to the item's version. Outcome "known" (with `had`, the outcome it had) writes nothing; "ambiguous" (a
    pasted ref that names two items) writes nothing and is not marked."""
    data = reply["data"]
    rid, prefix = reply["id"], bool(reply.get("prefix"))
    known = known_replies(board)
    if rid in known:
        return {"outcome": "known", "had": known[rid], "writes": [], "item": None}
    if data.get("kind") == "note":
        return decide_note(reply, board, now)
    items = matching_items(board, reply)
    if len(items) > 1:
        return {"outcome": "ambiguous", "writes": [], "item": None}
    item = items[0] if items else None
    text, choice = data.get("text"), data.get("choice")
    words = words_of(reply)
    too_long = not isinstance(text, str) or len(text) > MAX_TEXT
    bad_letter = not isinstance(choice, str) or (choice != "" and (item is None or choice not in letters(item)))
    if too_long or (item is not None and bad_letter):
        line = "A reply from the phone could not be taken (too long, or an option the ask does not have): " + words[:NOTE_CHARS]
        return {"outcome": "invalid", "writes": [log_write(reply, "invalid", line, now)], "item": item}
    if item is None:
        line = "A reply from the phone matched no ask: " + words[:NOTE_CHARS]
        return {"outcome": "unknown", "writes": [log_write(reply, "unknown", line, now)], "item": None}
    if item.get("status") == "closed" and board_items.is_read_ask(item) and choice and not text.strip():
        # Read on a digest that was read or superseded meanwhile: nothing is left to do, so only the reply's id is kept.
        noted = {"phoneReplies": [str(r) for r in item.get("phoneReplies") or []] + [rid]}
        write = {"op": "update", "collection": "items", "doc_id": item["id"], "data": noted, "if_version": versions.get(item["id"])}
        return {"outcome": "recorded", "writes": [write], "item": item}
    if item.get("status") not in ("open", "answered"):
        return set_aside(reply, item, "late", now)
    if not same(data.get("rev"), rev(item), prefix):
        return set_aside(reply, item, "changed", now)
    copy_ans = answered_copy(item, data.get("ans"), prefix)
    if copy_ans is None:
        return set_aside(reply, item, "superseded", now)

    options = item.get("options") if isinstance(item.get("options"), list) else []
    option = str(options[ord(choice) - ord("A")]) if choice else ""
    at = iso_ms(now)
    answer = {"choice": option, "reply": text, "repliedAt": at, "status": "answered"}
    # Kept so a later reply from the same copy is recorded too (answered_copy).
    answer.update(phoneAns=copy_ans, phoneAnsAfter=ans(dict(item, **answer)),
                  phoneReplies=[str(r) for r in item.get("phoneReplies") or []] + [rid])
    talk = {"stream": item.get("stream"), "item": item["id"], "who": "you", "kind": "reply", "via": "phone", "phoneReply": rid,
            "text": "\n".join(part for part in [option, text] if part), "at": at}
    writes = [{"op": "update", "collection": "items", "doc_id": item["id"], "data": answer, "if_version": versions.get(item["id"])},
              {"op": "set", "collection": "talk", "doc_id": "phone-" + rid, "data": talk}]
    return {"outcome": "recorded", "writes": writes, "item": item}


def order_replies(listed, pasted, known=()):
    """The replies to import, in the server's order (updatedAt, then id), at most MAX_REPLIES: every listed reply, and
    each pasted line whose id the listing does not hold (its write may not have landed), after them. Those the board
    knows (`known`, ids) come first and do not count: the page lists them until they are marked."""
    ids = {reply["id"] for reply in listed}
    ordered = sorted(listed, key=lambda reply: (reply["updatedAt"], reply["id"]))
    ordered += [reply for reply in pasted if reply["id"] not in ids]
    old, new = [reply for reply in ordered if reply["id"] in known], [reply for reply in ordered if reply["id"] not in known]
    return old + new[:MAX_REPLIES], new[MAX_REPLIES:]


def mark_ref(reply):
    """What the session's state keeps of a marked reply to age it (mirror.age_replies): its ask's ref, or a note's
    card id, when that is a non-empty string; else None, and the reply is deleted only at off."""
    data = reply["data"]
    found = data.get("card") if data.get("kind") == "note" else data.get("item")
    return found if isinstance(found, str) and found else None


def mark(reply, outcome, now):
    """The fields the session writes on a reply the page holds: only status fields, never the person's words."""
    fields = {"status": "received", "receivedAt": iso_ms(now), "outcome": outcome}
    is_note = reply["data"].get("kind") == "note"
    if is_note and outcome in ("unknown", "invalid"):
        fields["note"] = UNKNOWN_CARD if outcome == "unknown" else INVALID_NOTE
    elif outcome not in ("recorded", "note"):
        fields["note"] = NOTES[outcome]
    return fields
