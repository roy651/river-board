"""The team hub: who is on the team, and the notes its members send each other between their boards.

Usage:
  python3 river_hub.py serve --data <folder> --port <port> [--host <address>]
  python3 river_hub.py invite --data <folder> --name <name> [--role member|manager|admin|manager,admin] [--days 7]
                       [--url http://<host>:<port>] [--team <id>]
  python3 river_hub.py role --data <folder> --name <name or member id> [--admin on|off] [--manager on|off] [--team <id>]
  python3 river_hub.py remove --data <folder> [--team <id>] <member id>
  python3 river_hub.py members --data <folder> [--team <id>]
  python3 river_hub.py owner --data <folder> --name <name or member id> [--team <id>]
  python3 river_hub.py --dry-run-move --data <folder>

`serve` runs the hub. `invite` prints a one-time link a person trades for a member token with `board.py team join
<link>`; it is valid for --days days. `role` gives or takes a member's two permissions. `remove` revokes a member's token
at once. `invite`, `role`, `remove` and `members` work on the data folder directly, also while the hub runs: the hub
reads members and invites from their files at every request. They speak of the first team, unless --team names another.

One server holds several teams, each in a folder of its own, teams/<team id>/, with its own Hub and lock (see "Several
teams on one server"). A token names its team, `<secret>.<team id>`; one without a dot is of the first team, whose id is
"first". `owner` says which member owns the server: the owner sees the list of teams, hands out the one-time links that
open a new one, and closes one. An admin closes their own team, but for the team the owner is on. The data folder of a hub before 0.48.0 is moved at the first start;
`--dry-run-move` says what that would do.

A member holds two permissions, neither, one or both. `admin`: the team's settings (invites, removals, the default, the
areas, people's permissions, and closing the team). `manager`: the numbers per person, that is Insights' row per person, the waits of
others, and the `work` counts on a card (commits, lines, reviews, the last test line). Everyone gets the team's
totals and their own row. A member file from before 0.40.0 has only `role`: its admin holds both. `role` stays written, "admin" or
"member", for older boards. The hub keeps at least one admin: it refuses to take the last one's permission or to remove
them (a leave is not refused; `role` then makes an admin again).

A team's folder holds team.json (with the team's visibility, public or private, and visibilityAt, when an admin last
changed it, and its folder for files with those it had before, see set_folder), members/<id>.json, invites/<id>.json, notes/<id>.json, an event log per member (events/<id>.jsonl, with
its last number in events/<id>.seq), the answers already given per member to each client id in the last 30 days
(clients/<id>.json), the latest version of each card a member shares (cards/<member id>/<card id>.json) and a line per
change of a member's shared cards in the last 190 days (changes/<id>.jsonl). A removed member leaves a tombstone,
removed/<id>.json, and its event log, change log and client ids move beside it: its id is never given again. Its
shared cards are deleted. Tokens are never stored: a member, a tombstone and an invite keep only the SHA-256 of their token.
An invite that an admin took back keeps its file too, with `removedAt`, so that whoever comes with the link reads why.
A token that was good and is not any more gets a 401 with `gone` {why, by, at}: removed, left, or closed (with `until`).

Shared cards: a member's board sends its cards' shared forms with POST /api/cards (puts and drops, keyed by card id,
so a resend changes nothing) and asks what the hub holds with GET /api/cards/mine. Teammates read them with
GET /api/cards?member=, GET /api/card and GET /api/overview. The hub serves a card only when its owner is a current
member, the card is not private, and it was put under the team's current visibility since that last changed. A card
whose owner's board has not reconciled since the hub started is served as the hub last held it, marked
"reconciled": false. An admin changes the visibility, and the team's list of areas, with POST /api/team.
GET /api/insights?weeks=N computes the team's insights from the change log, the visible cards and notes/, filtered by
the caller's permissions.

Each member's board server keeps one event stream open (GET /events with the member's token in X-River-Token). The
events are deltas, numbered per member; a reconnect sends Last-Event-ID and the hub replays what came after it. Every
POST that changes something carries a client id, and a POST that repeats one gets the first answer again, so a board
that resends after a lost answer delivers nothing twice. At start and once a day the hub drops events older than 30
days from each log (notes/ is kept); a reconnect from before the oldest kept event gets a `resync` event first.

Card events: a put that changes what teammates see of a card, or a drop of one they saw, sends `card` to every other
member; a board that reconciles sends `cards` ("re-read this member's list"). A member tracks a teammate's card with
POST /api/track (tracks/<tracker>.json): each put of that card is matched against the track's filter and a match sends
`tracked` to the tracker; a drop, a card made private or the owner's removal sends `tracked` with why "ended" and
deletes the track. The owner is sent `trackers` whenever the set of members tracking one of its cards changes.

Team cards (0.55.0): discussions, backlog and knowledge belong to the team, not to a member. They lie in shared/, a record
<card id>.json, its chat <card id>.jsonl and its older summaries <card id>.versions.jsonl, and stay when a member leaves
(class TeamCards). GET /api/shared lists them, GET /api/shared/card reads one, POST /api/shared/<act> changes one. Each
change sends `shared` {card, rev, stamp} to the connected boards that say they know it.

The morning overview (class TeamOverviews) is one text a day, written by the agent of one member who allowed it from the cards every member sees. Its
state is overview.json. GET /api/members carries it, and POST /api/teamoverview/<act> changes it.

Phase 1 speaks plain HTTP, inside the VPN. It must run behind TLS before anyone outside that network joins.
"""

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import shutil
import socket
import sys
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import urlopen

try:
    import fcntl
except ImportError:
    fcntl = None  # Windows

PING_SECONDS = float(os.environ.get("RIVER_HUB_PING_SECONDS", 15))  # a stream gets a ping, and its token is checked again, this often
EVENT_DAYS = float(os.environ.get("RIVER_HUB_EVENT_DAYS", 30))        # events older than this are dropped from the logs
TRIM_SECONDS = float(os.environ.get("RIVER_HUB_TRIM_SECONDS", 86400))  # the logs are trimmed at start and this often after
SOCKET_TIMEOUT = 30        # a connection that sends or takes nothing this long is closed (a stream's writes too)
MAX_CONNECTIONS = 256      # connections served at once; one more is closed at once
STREAM_QUEUE = 1000        # events waiting for one stream; a stream that falls this far behind is closed
CLIENT_DAYS = 30           # how long the answer to a client id is kept
MAX_BODY = 1024 * 1024
TEXT_MAX = 20000
INVITE_DAYS = 7
ONLINE_SECONDS = 300  # a member whose page was active this recently, with its stream connected, is online
ID_SAFE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")

# Shared cards. Sizes count the bytes of canonical(card).
CARD_ID = re.compile(r"(?!\.\.?$)[A-Za-z0-9_\-.~:@+]{1,200}")  # the board's document ids, also file names here
CARD_MAX = 64 * 1024                    # bytes per card
MEMBER_CARDS_MAX = 2000                 # cards held per member
MEMBER_BYTES_MAX = 20 * 1024 * 1024     # bytes held per member
POST_CARDS_MAX = 512 * 1024             # bytes of cards in one POST
BLOCKS_MAX = 200
DECISIONS_MAX = 20
MOVED_MAX = 30                          # cards listed under "moved" in the overview; the rest are counted
OVERVIEW_LIST_MAX = 50                  # stalled cards and decisions listed in the overview; the rest are counted
STALLED_RUNNING_SECONDS = 86400         # board_digest.py's STALLED_RUNNING; a test keeps them equal
STALLED_WAITING_SECONDS = 3 * 86400     # board_digest.py's STALLED_WAITING
CARD_TEXTS = ("summary", "news", "next", "running", "blocked", "waitingOn")
CARD_KEYS = {"id", "label", "title", "state", "due", "updatedAt", "parent", "recurring", "blocks", "asks", "decisions",
             "private", "sharedUnder"} | set(CARD_TEXTS)
CARD_OPTIONAL_KEYS = ("deadline", "area", "blockedBy", "work", "history")  # sent only when the card has them; GET /api/hello lists them
DECISION_IDS = "decisionIds"  # in the same list: a decision may carry `id`, its readable id (W12-D3)
WORK_COUNTS = ("commits", "added", "removed", "reviews")  # a card's `work`: these whole numbers and `tests`, a line or null
WORK_COUNT_MAX = 10 ** 9
WORK_TESTS_MAX = 100
HISTORY_LINES_MAX = 300                 # lines of a card's History, and the characters of one
HISTORY_LINE_MAX = 400
AREA_MAX = 40                           # characters of a card's area, and of each of the team's areas
AREAS_MAX = 30                          # areas in the team's list
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FOLDER_ID = re.compile(r"[0-9a-f]{16}")  # of the team's folder for files, see folder_problem
FOLDER_NAME_MAX = 80
FOLDER_LINK_MAX = 500
FOLDERS_BEFORE_MAX = 20

# The change log (changes/<member>.jsonl) and what GET /api/insights computes from it.
CHANGE_DAYS = float(os.environ.get("RIVER_HUB_CHANGE_DAYS", 190))  # change-log lines older than this are trimmed; 26 weeks fit
INSIGHTS_WEEKS_MAX = 26
INSIGHTS_WEEKS_DEFAULT = 8
STALE_SECONDS = 7 * 86400               # a card not done and not changed this long is stale
DEADLINE_SOON_DAYS = 14
WAITS_MAX = 50
DECISIONS_LIST_MAX = 200
TRACK_CALLS_PER_HOUR = int(os.environ.get("RIVER_HUB_TRACK_CALLS_PER_HOUR", 60))  # POST /api/track per member; untrack is never limited

# Team cards (teams/<id>/shared/). The states of each kind, the one it is made in first; see TeamCards.
SHARED_STATES = {"discussion": ("open", "closed"), "backlog": ("idea", "ready", "taken", "done"), "knowledge": ("waiting", "in use", "old")}
SORTS = ("rule", "decision", "recipe", "finding")  # of knowledge
SHARED_CARDS_MAX = 2000                 # cards of a team
SHARED_BYTES_MAX = 50 * 1024 * 1024     # bytes of the files in shared/
SHARED_LINES_MAX = 2000                 # chat lines of a card
SHARED_LINKS_MAX = 50                   # work cards linked on a card
SHARED_ANSWER_MAX = 1024 * 1024         # bytes of chat lines in one answer; `next` says where to go on
SUMMARIES_KEPT = 20                     # older summaries kept of a discussion or a backlog card; of an entry all are
PRESSES_KEPT = 20                       # presses whose answers a card's record keeps (TeamCards.save)
OWNER_SILENT_SECONDS = 7 * 86400        # after this long without a sign of its owner, every member may do what the owner may
TITLE_MAX = 500
OUTCOME_MAX = 500

PERMISSIONS = ("admin", "manager")
ROLES = {"member": (), "manager": ("manager",), "admin": ("admin",), "manager,admin": PERMISSIONS, "admin,manager": PERMISSIONS}

# Tracks: a member follows a teammate's card, with a filter on what counts as news.
TRACKS_MAX = 50                         # tracks per member
TRACK_KINDS = ("any", "state", "decision", "phrase", "done")
PHRASE_MAX = 100


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def utc_text(moment, precise=False):
    """A UTC time as ISO text. Precise to the microsecond for the times the hub compares (receivedAt, visibilityAt)."""
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds" if precise else "seconds").replace("+00:00", "Z")


def parse_time(text):
    """An ISO time as a UTC datetime, or None when the text is not one. A time without a zone counts as UTC."""
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def canonical(form):
    """The bytes a shared card is hashed and measured by: the same lines as board_share.canonical."""
    return json.dumps(form, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def kb(size):
    return str((size + 1023) // 1024) + " KB"


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def read_json(path, fallback=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def write_json(path, data):
    """Writes the file whole, readable by the owner only, through a temporary file. It makes the folder the file goes
    into, but no folder above that and never a team's own (teams/<id>/): a request still under way when its team is
    closed must not bring the team back."""
    if path.parent.parent.name != "teams":
        path.parent.mkdir(exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(json.dumps(data, indent=2, ensure_ascii=False))
    os.replace(temporary, path)


def append_line(path, data):
    """Adds one line, as bytes, to a file of lines, and gives the file's size then. A write that fails is taken back, so that
    nothing of it is read later."""
    with open(path, "a+b", buffering=0) as file:
        size = file.seek(0, os.SEEK_END)
        data += b"\n"
        if size:
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":
                data = b"\n" + data  # an earlier append was torn: start on a fresh line
        try:
            if file.write(data) != len(data):  # a full disk takes a part first
                raise OSError("only a part of the line was written")
        except OSError:
            file.truncate(size)
            raise
        return size + len(data)


def write_whole(path, data):
    """Writes a file of shared/ whole, through a temporary file, and gives its size."""
    path.parent.mkdir(exist_ok=True)  # not the team's folder above it (write_json)
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(data)
    os.replace(temporary, path)
    return len(data)


def new_stamp():
    return secrets.token_hex(8)


UNKNOWN_TOKEN = "unknown or revoked member token"
ADMINS_ONLY = "only an admin may do this"
OWNER_ONLY = "only the owner of this server may do this"


class Refused(Exception):
    """A request the hub does not do. `more`: what the answer carries beside `error`."""

    def __init__(self, status, message, **more):
        super().__init__(message)
        self.status, self.more = status, more


# The data folder: members and invites are read from their files every time, so the commands can change them while
# the hub runs.

def members(data):
    found = [read_json(path) for path in sorted((data / "members").glob("*.json"))]
    return [with_permissions(member) for member in found if isinstance(member, dict)]


def with_permissions(record):
    """A member or an invite with its `admin` and `manager` booleans. One written before 0.40.0 has only `role`: an
    admin of then did what both cover, so it gets both."""
    was_admin = record.get("role") == "admin"
    return dict(record, **{key: record[key] if isinstance(record.get(key), bool) else was_admin for key in PERMISSIONS})


def permission_fields(admin, manager):
    """What a member or invite file keeps: the two booleans, and `role` as boards before 0.40.0 read it."""
    return {"admin": admin, "manager": manager, "role": "admin" if admin else "member"}


def role_words(record):
    return ", ".join(key for key in PERMISSIONS if record.get(key)) or "member"


def still_admin(data, member):
    """Refuses a member who was removed, or is no admin any more, since the request came in. Called with the hub's lock held."""
    now = next((m for m in members(data) if m["id"] == member["id"] and not is_removed(data, m["id"])), None)
    if now is None:
        raise Refused(401, UNKNOWN_TOKEN)
    if not now["admin"]:
        raise Refused(403, ADMINS_ONLY)


def keep_an_admin(data, member_id):
    """Refuses when this member is the team's only admin."""
    admins = [member["id"] for member in members(data) if member["admin"]]
    if admins == [member_id]:
        raise Refused(409, member_id + " is the team's last admin: make someone else an admin first")


def set_permissions(data, member_id, admin=None, manager=None):
    """Gives or takes a member's permissions; None leaves one as it is. Returns the member's file as written."""
    path = data / "members" / (str(member_id) + ".json")
    if not ID_SAFE.fullmatch(str(member_id)) or not path.is_file():
        raise Refused(404, "no member " + str(member_id))
    if admin is None and manager is None:
        raise Refused(400, "say admin, manager or both, each on or off")
    member = with_permissions(read_json(path, {}) or {})
    admin = member["admin"] if admin is None else admin
    manager = member["manager"] if manager is None else manager
    if not admin:
        keep_an_admin(data, member_id)
    member.update(permission_fields(admin, manager))
    write_json(path, member)
    return member


def member_named(data, name):
    """The member with this id, else the one with this name, case ignored. Several with one name are refused."""
    team = members(data)
    found = [m for m in team if m["id"] == name] or [m for m in team if str(m.get("name")).casefold() == name.casefold()]
    if not found:
        raise Refused(404, "no member " + name)
    if len(found) > 1:
        raise Refused(400, "several members are named " + name + ": say which by id, " + ", ".join(sorted(m["id"] for m in found)))
    return found[0]


def member_by_token(data, token):
    """The member the token belongs to. A removed member's id never matches, even if its member file came back."""
    wanted = token_hash(token or "")
    return next((member for member in members(data)
                 if hmac.compare_digest(member.get("tokenHash", ""), wanted) and not is_removed(data, member.get("id", ""))), None)


def has_features(data, member_id):
    """True when the member's board said it takes the `team` event (features/<id>.json, kept apart from the member
    file so that noting it never writes the member file)."""
    return "cards" in noted_features(data, member_id)


def noted_features(data, member_id):
    kept = read_json(data / "features" / (member_id + ".json"), [])
    return kept if isinstance(kept, list) else []


def member_id_for(data, name):
    """A readable id from the name, such as "avery", with -2, -3 ... when it is taken, now or by a removed member."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "member"
    taken = {path.stem for path in (data / "members").glob("*.json")} | {path.stem for path in (data / "removed").glob("*.json")}
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = base + "-" + str(n), n + 1
    return candidate


def new_invite(data, name, role, days=INVITE_DAYS, team_id="first", by=None):
    """Writes an invite and returns (invite, token). The token is shown once; the file keeps its hash. `team_id` is the
    team's, which the token names: the caller knows it, and nothing on the disk decides it. `by` is the id of the admin who
    makes it, and the invite works as long as they are one (Handler.join). One made with the command has none."""
    if not isinstance(role, str) or role not in ROLES:
        raise Refused(400, "role is member, manager, admin or manager,admin")
    if not isinstance(name, str) or not name.strip():
        raise Refused(400, "an invite needs a name")
    token = secrets.token_urlsafe(24) + "." + team_id
    invite = {"id": secrets.token_hex(8), "name": name.strip()[:60], "createdAt": now_text(),
              "expiresAt": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z"),
              "usedAt": None, "tokenHash": token_hash(token), "by": by}
    invite.update(permission_fields("admin" in ROLES[role], "manager" in ROLES[role]))
    write_json(data / "invites" / (invite["id"] + ".json"), invite)
    return invite, token


def public_invite(invite):
    invite = with_permissions(invite)
    return {key: invite.get(key) for key in ("id", "name", "role", "admin", "manager", "createdAt", "expiresAt", "usedAt")}


# An invite (invites/) and a link that opens a team (passes/) are files of the same shape: id, tokenHash, expiresAt, usedAt, and
# `removedAt` once somebody took it back.

INVITE_TAKEN_BACK = "This invite was taken back. Ask an admin of the team for a new one."
PASS_TAKEN_BACK = "This link was taken back. Ask the owner of the server for a new one."
# What a browser shows of a link that was not taken back. It says nothing of whether the link is good: the board does, once it is pasted there.
INVITE_OPENED = "This is an invite to a River Board team. On your board press the plus button, choose \"Join a team\", and paste this link."
PASS_OPENED = "This link opens a new team on a River Board server. On your board press the plus button, choose \"Open a new team\", and paste this link."


def link_records(folder):
    return [record for record in (read_json(path) for path in sorted(folder.glob("*.json"))) if isinstance(record, dict)]


def listed_links(folder):
    """Those a list shows: one that was taken back is not among them."""
    return [record for record in link_records(folder) if not record.get("removedAt")]


def link_record(folder, token):
    """The record of the link with this token, or None."""
    wanted = token_hash(token)
    return next((record for record in link_records(folder) if hmac.compare_digest(record.get("tokenHash", ""), wanted)), None)


def take_back(folder, record_id):
    """Ends a link nobody used, and gives its record as it was before. Called with the lock that a join, or the opening of a team,
    takes. The file stays with its hash, so that whoever comes with the link reads why. A hub before 0.60.1 does not know
    `removedAt`: it refuses the link as one that ran out."""
    record = next((one for one in link_records(folder) if one.get("id") == record_id), None)
    if record is None:
        raise Refused(404, "no such link")
    if record.get("usedAt"):
        raise Refused(409, "this link was used already")
    if not record.get("removedAt"):
        at = now_text()
        write_json(folder / (record["id"] + ".json"), dict(record, removedAt=at, expiresAt=at))
    return record


def take_back_for_new(folder, record_id):
    """take_back, before a new link takes the old one's place. Of two who ask at once, one gets the new link."""
    record = take_back(folder, record_id)
    if record.get("removedAt"):
        raise Refused(409, "this link was taken back already")
    return record


def role_of(invite):
    """The role an invite was made with, as new_invite takes it."""
    held = with_permissions(invite)
    return next(role for role, permissions in ROLES.items() if all(held[key] == (key in permissions) for key in PERMISSIONS))


def remove_member(data, member_id, by=None, left=False):
    """Revokes a member: a tombstone keeps its id from being given again, its file goes, and its event log, change log
    and client ids move beside the tombstone. The running hub finishes the removal at its next request
    (Hub.settle_removed). The tombstone keeps who did it (`by`, a person, or None for the command; `left` when the
    member left) and the hash of the token, so that the board which comes with that token is told (removal_of)."""
    if not isinstance(member_id, str) or not ID_SAFE.fullmatch(member_id) or not (data / "members" / (member_id + ".json")).is_file():
        raise Refused(404, "no member " + str(member_id))
    path = data / "members" / (member_id + ".json")
    member = read_json(path, {}) or {}
    removed = data / "removed"
    write_json(removed / (member_id + ".json"), {"id": member_id, "name": member.get("name"), "removedAt": now_text(), "settled": False,
                                                 "by": by, "left": left, "tokenHash": member.get("tokenHash")})
    path.unlink()
    features = data / "features" / (member_id + ".json")
    if features.exists():
        features.unlink()
    for old, new in ((data / "events" / (member_id + ".jsonl"), removed / (member_id + ".events.jsonl")),
                     (data / "events" / (member_id + ".seq"), removed / (member_id + ".seq")),
                     (data / "changes" / (member_id + ".jsonl"), removed / (member_id + ".changes.jsonl")),
                     (data / "clients" / (member_id + ".json"), removed / (member_id + ".clients.json"))):
        if old.exists():
            os.replace(old, new)


def holder_of(folder, wanted):
    """The member file or tombstone in this folder that holds the hash of a token, or None."""
    records = (read_json(path) for path in folder.glob("*.json"))
    return next((record for record in records if isinstance(record, dict) and hmac.compare_digest(str(record.get("tokenHash") or ""), wanted)), None)


def removal_of(data, wanted):
    """What a board is told whose member was removed, or left: {why, by, at}, or None when nobody of them had this token."""
    found = holder_of(data / "removed", wanted)
    return {"why": "left" if found.get("left") else "removed", "by": found.get("by"), "at": found.get("removedAt")} if found else None


def is_removed(data, member_id):
    return (data / "removed" / (member_id + ".json")).exists()


def is_folder_name(name):
    """Whether the team's folder may have this name. The boards ask the same before they show it here (board_teamfiles.folder_name): a space of any width is fine, a sign that nobody
    sees is not. A sign that this Python does not know yet counts as seen."""
    unseen = any(unicodedata.category(letter) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") or 0xFDD0 <= ord(letter) <= 0xFDEF or ord(letter) & 0xFFFE == 0xFFFE for letter in name)
    return not unseen and name == unicodedata.normalize("NFC", name).strip() and name.strip(" .") != "" and len(name) <= FOLDER_NAME_MAX and "/" not in name and "\\" not in name


def folder_problem(folder):
    """What is wrong with the team's folder for files, {id, name, link}, or "". The files are in a folder that Box Drive, OneDrive or the like shows on each member's
    computer, and never here: the hub keeps the folder's name, its link on the web and the id that the boards know it by, and refuses anything that looks like a place on
    somebody's computer."""
    if not isinstance(folder, dict) or set(folder) != {"id", "name", "link"} or not all(isinstance(value, str) for value in folder.values()) or not folder["link"].isprintable():
        return "folder is {id, name, link}, or null"
    if not FOLDER_ID.fullmatch(folder["id"]):
        return "the folder's id is 16 of 0 to 9 and a to f"
    if not is_folder_name(folder["name"]):
        return "the folder's name is 1 to " + str(FOLDER_NAME_MAX) + " characters, without a slash or signs that nobody sees"
    try:
        link = urlparse(folder["link"])
        good = link.scheme == "https" and bool(link.hostname) and "@" not in link.netloc and " " not in folder["link"] and len(folder["link"]) <= FOLDER_LINK_MAX
    except ValueError:
        good = False
    return "" if good else "the folder's link begins with https:// and has at most " + str(FOLDER_LINK_MAX) + " characters"


def team_info(data):
    team = read_json(data / "team.json")
    if not isinstance(team, dict):
        team = {"name": "Team", "mode": "hub", "visibility": "public"}
        write_json(data / "team.json", team)
    team.setdefault("areas", [])  # a team.json from before areas has none
    team.setdefault("folder", None)  # by these two a board knows that this hub keeps the folder for files
    team.setdefault("foldersBefore", [])
    return team


# A shared card's form: exactly the known fields (the optional ones only when the card has them), each of its type and
# length. The board builds it; the hub checks it again, so a member cannot store anything else here.

def is_text(value, most, null=False):
    return (null and value is None) or (isinstance(value, str) and len(value) <= most)


def is_texts(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def is_date(value):
    """True for a "YYYY-MM-DD" text that is a real date."""
    return isinstance(value, str) and DATE.fullmatch(value) is not None and as_date(value) is not None


def as_date(text):
    """The date of a "YYYY-MM-DD" text (is_date checks the shape first), or None when it is not a real date."""
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def is_card_link(value):
    """True for a Blocked-by link, {member, card}, each an id of its kind."""
    return (isinstance(value, dict) and set(value) == {"member", "card"} and isinstance(value["member"], str)
            and ID_SAFE.fullmatch(value["member"]) is not None and isinstance(value["card"], str) and CARD_ID.fullmatch(value["card"]) is not None)


def is_work(value):
    """True for a card's work counts: whole numbers from 0, and the last test line, a short text or null."""
    return (isinstance(value, dict) and set(value) == set(WORK_COUNTS) | {"tests"} and is_text(value["tests"], WORK_TESTS_MAX, null=True)
            and all(isinstance(value[key], int) and not isinstance(value[key], bool) and 0 <= value[key] <= WORK_COUNT_MAX for key in WORK_COUNTS))


def is_history(value):
    """True for a card's History: its newest lines, {at, text} each, and how many earlier ones the owner's board keeps."""
    return (isinstance(value, dict) and set(value) == {"lines", "earlier"} and is_count(value["earlier"]) and isinstance(value["lines"], list)
            and len(value["lines"]) <= HISTORY_LINES_MAX
            and all(isinstance(line, dict) and set(line) == {"at", "text"} and is_text(line["at"], 40) and is_text(line["text"], HISTORY_LINE_MAX) for line in value["lines"]))


def block_problem(block):
    kind = block.get("t") if isinstance(block, dict) else None
    if kind in ("p", "h", "code"):
        fits = set(block) <= {"t", "v", "label"} and isinstance(block.get("v"), str) and isinstance(block.get("label", ""), str)
    elif kind == "list":
        fits = set(block) == {"t", "v"} and is_texts(block["v"])
    elif kind == "table":
        fits = set(block) == {"t", "head", "rows"} and is_texts(block["head"]) and isinstance(block["rows"], list) and all(is_texts(row) for row in block["rows"])
    else:
        return "unknown block type " + json.dumps(kind)
    return None if fits else "a " + kind + " block has the wrong shape"


def card_problem(card_id, card):
    """Why a put's card is refused, or None when it has the known shape."""
    if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
        return "not a card id"
    if not isinstance(card, dict):
        return "a card is a JSON object"
    unknown, missing = sorted(set(card) - CARD_KEYS - set(CARD_OPTIONAL_KEYS)), sorted(CARD_KEYS - set(card))
    if unknown:
        return "unknown fields: " + ", ".join(unknown)
    if missing:
        return "missing fields: " + ", ".join(missing)
    if card["id"] != card_id:
        return "the card's id is not the put's id"
    checks = [("label", is_text(card["label"], 20)), ("title", is_text(card["title"], 500)), ("state", is_text(card["state"], 20)),
              ("due", is_text(card["due"], 40, null=True)), ("updatedAt", is_text(card["updatedAt"], 40, null=True)),
              ("parent", card["parent"] is None or (isinstance(card["parent"], str) and CARD_ID.fullmatch(card["parent"]) is not None)),
              ("recurring", isinstance(card["recurring"], bool)), ("private", isinstance(card["private"], bool)),
              ("asks", isinstance(card["asks"], int) and not isinstance(card["asks"], bool) and card["asks"] >= 0),
              ("sharedUnder", card["sharedUnder"] in ("public", "private"))]
    checks += [(name, is_text(card[name], 4000, null=True)) for name in CARD_TEXTS]
    checks += [(name, fits) for name, fits in (("deadline", is_date(card.get("deadline"))), ("area", is_text(card.get("area"), AREA_MAX)),
                                               ("blockedBy", is_card_link(card.get("blockedBy"))), ("work", is_work(card.get("work"))), ("history", is_history(card.get("history")))) if name in card]
    wrong = [name for name, fits in checks if not fits]
    if wrong:
        return "wrong type or length: " + ", ".join(wrong)
    if not isinstance(card["blocks"], list) or len(card["blocks"]) > BLOCKS_MAX:
        return "blocks is a list of at most " + str(BLOCKS_MAX)
    for block in card["blocks"]:
        problem = block_problem(block)
        if problem:
            return problem
    if not isinstance(card["decisions"], list) or len(card["decisions"]) > DECISIONS_MAX:
        return "decisions is a list of at most " + str(DECISIONS_MAX)
    for decision in card["decisions"]:
        if not (isinstance(decision, dict) and set(decision) - {"id"} == {"title", "choice", "at"} and is_text(decision["title"], 300)
                and is_text(decision["choice"], 300) and is_text(decision["at"], 40, null=True) and is_text(decision.get("id", ""), 40)):
            return "a decision is {title, choice, at} and optionally id, title and choice at most 300 characters"
    return None


def effective_at(updated_at, stored, now):
    """When a card counts as moved. A new updatedAt gives the earlier of it and now, so a time in the future is clamped
    once; the same updatedAt as the stored card keeps the stored time, so a re-put never looks like movement."""
    if stored is not None and stored["card"].get("updatedAt") == updated_at and stored.get("effectiveAt"):
        return stored["effectiveAt"]
    moment = parse_time(updated_at) if updated_at is not None else None
    return utc_text(min(moment, now) if moment else now)


# Who sees a card's `work` counts: a manager only. Everything the hub sends of a card goes through these two.

def shown_card(card, viewer):
    """The card as this member may read it."""
    return card if viewer["manager"] else {key: value for key, value in card.items() if key != "work"}


def shown_hash(entry, viewer):
    """The hash of the card as this member may read it, so a hash never tells that the counts changed, or which."""
    if viewer["manager"] or "work" not in entry["card"]:
        return entry.get("hash")
    return hashlib.sha256(canonical(shown_card(entry["card"], viewer))).hexdigest()


# Tracks.

def track_filter(wanted):
    """The filter a track keeps: {kind} or, for "phrase", {kind, phrase}. Refused with 400 when it is not one."""
    kind = wanted.get("kind") if isinstance(wanted, dict) else None
    if kind not in TRACK_KINDS:
        raise Refused(400, "filter is {kind: " + " | ".join(TRACK_KINDS) + "}")
    if kind != "phrase":
        return {"kind": kind}
    phrase = wanted.get("phrase")
    if not isinstance(phrase, str) or not phrase.strip() or len(phrase) > PHRASE_MAX:
        raise Refused(400, "a phrase filter needs a phrase of 1 to " + str(PHRASE_MAX) + " characters")
    return {"kind": kind, "phrase": phrase}


def has_phrase(card, phrase):
    """True when the phrase, case ignored, is in the card's news or next."""
    wanted = phrase.casefold()
    return any(wanted in (card.get(name) or "").casefold() for name in ("news", "next"))


def track_view(card):
    """What a track keeps of the form it was last matched against: the fields the filters read, and a digest of the
    rest for `any`. The digest leaves sharedUnder and the work counts out (content_hash), so a change of those alone
    never counts as `any`, and the History, which arrives on many old cards at once when a hub before 0.61.0 is updated. A decision's readable id is left out of both: it changes with the card's label, and it
    arrives on every old decision at once when a board of 0.41.0 connects."""
    return {"state": card["state"], "decisions": without_ids(card["decisions"]), "news": card.get("news"), "next": card.get("next"),
            "digest": content_hash({key: value for key, value in card.items() if key != "history"})}


def without_ids(decisions):
    return [{key: value for key, value in decision.items() if key != "id"} for decision in decisions]


def content_hash(card):
    """The hash of a form with sharedUnder and work left out: a change of the first alone is a team switch the board
    followed, of the second alone counts only a manager sees. The decisions count without their ids (track_view)."""
    kept = {key: None if key == "sharedUnder" else value for key, value in card.items() if key != "work"}
    return hashlib.sha256(canonical(dict(kept, decisions=without_ids(card["decisions"])))).hexdigest()


def work_added(old, new, starts):
    """What a put added to the card's work counts, or None. `starts`: counts the hub did not hold before are where
    counting starts, not work done now (a full upload, or a card shared again)."""
    if new is None or "work" not in new["card"]:
        return None
    before = (old["card"].get("work") if old else None) or {}
    if starts and not before:
        return None
    added = {key: new["card"]["work"][key] - before.get(key, 0) for key in WORK_COUNTS}
    return added if any(added.values()) else None


def match(wanted, old, new):
    """Why a put of a tracked card concerns the track, the track's view of the card (track_view) against the new
    one, or None. The first that applies, in this order: done (whatever the filter), state, decision, phrase, any."""
    kind = wanted["kind"]
    if new["state"] == "done" and old["state"] != "done":
        return "done"
    if kind in ("state", "any") and new["state"] != old["state"]:
        return "state"
    if kind in ("decision", "any") and any(decision not in old["decisions"] for decision in new["decisions"]):
        return "decision"
    if kind == "phrase" and has_phrase(new, wanted["phrase"]) and not has_phrase(old, wanted["phrase"]):
        return "phrase"
    if kind == "any" and new["digest"] != old["digest"]:
        return "any"
    return None


def head(card):
    """What a `tracked` event says of the card as it is now."""
    return {key: card.get(key) for key in ("label", "title", "state", "news", "next")}


# The event log's trim.

def event_time(event):
    """When the event was logged: its `at`, or for a note event logged before the hub stamped every event, its note's."""
    at = event.get("at")
    if not isinstance(at, str) and isinstance(event.get("note"), dict):
        at = event["note"].get("at")
    return parse_time(at) if isinstance(at, str) else None


def write_lines(path, events):
    """Writes an event log whole, one event per line, through a temporary file."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write("".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events))
    os.replace(temporary, path)


FEATURES = ("cards", "shared", "thread", "ended", "backlog", "knowledge")  # what a board may say it knows, in the header X-River-Features
# The kinds of event a board gets only when it said so. A board of 0.32.x or older would quarantine the first six, a board of
# 0.33 to 0.54 would count the last two as skipped.
KIND_FEATURE = dict({kind: "cards" for kind in ("team", "card", "cards", "resync", "tracked", "trackers")}, shared="shared", ended="ended")


class Stream:
    """The events waiting for one open stream. A stream that falls STREAM_QUEUE events behind is closed: the board
    reconnects and the hub replays the rest from the log. `features` is what its board said it knows: it never gets a
    kind of event that needs another feature (KIND_FEATURE), and a note's `thread` only when it knows that."""

    def __init__(self, features=()):
        self.queue = queue.Queue(maxsize=STREAM_QUEUE)
        self.closed = False
        self.features = features

    def put(self, event):
        needed = KIND_FEATURE.get(event.get("type"))
        if self.closed or (needed and needed not in self.features):
            return
        if event.get("type") == "note" and "thread" in event["note"] and "thread" not in self.features:
            event = dict(event, note={key: value for key, value in event["note"].items() if key != "thread"})
        try:
            self.queue.put_nowait(event)
        except queue.Full:
            self.closed = True

    def close(self):
        self.closed = True
        try:
            self.queue.put_nowait(None)  # wakes the writer
        except queue.Full:
            pass


class Hub:
    """The notes, the event logs, the open streams and the shared cards, in memory and on disk, under one lock."""

    def __init__(self, data, team_id="first"):
        self.data = data
        self.id = team_id  # as Teams gives it, never read from the disk: the owner of the server is known by it
        self.closed = False  # set once the owner of the server closed the team (Teams.close)
        self.lock = threading.RLock()
        (data / "cards").mkdir(exist_ok=True)  # write_json makes only the last folder of cards/<member>/
        self.notes = {}
        for path in (data / "notes").glob("*.json"):
            note = read_json(path)
            if isinstance(note, dict):
                self.notes[note["id"]] = note
        self.logs = {}       # member id -> [events], loaded on first use
        self.seqs = {}       # member id -> the last event number given, which never goes back
        self.clients = {}    # member id -> {client id: {"at", "answer"}}
        self.streams = {}    # member id -> [Stream]
        self.seen = {}       # member id -> {"lastSeen", "pageAt"}
        self.cards = {}      # member id -> {card id: {"card", "hash", "receivedAt", "effectiveAt"}}
        self.reconciled = set()  # members whose boards reconciled their cards since the hub started
        self.knows = {}          # member id -> what the boards that connected since the start know (note_features)
        self.changed_at = {}     # member id -> when its shared cards last changed, as every member may know
        self.counts_changed_at = {}  # member id -> the same, a change of work counts alone included: managers are told this
        self.tracks = {}         # tracker id -> [{"member", "card", "target", "filter", "since", "seen"}]
        self.changes = {}        # member id -> [(epoch seconds, change-log line)], oldest first, loaded on first use
        self.track_calls = {}    # member id -> time.monotonic() of its track and untrack calls in the last hour
        self.trimmed_at = None   # time.monotonic() of the last trim
        self.load_tracks()
        self.shared = TeamCards(self)
        self.overviews = TeamOverviews(self)
        self.settle_removed()
        self.shared.settle()  # also what a removal under an older hub left
        self.load_cards()
        self.trim()

    def log(self, member_id):
        """The member's events. A line that does not parse (a torn write) is skipped and counted on stderr."""
        if member_id not in self.logs:
            events, bad = [], 0
            try:
                lines = (self.data / "events" / (member_id + ".jsonl")).read_text(encoding="utf-8").split("\n")  # not splitlines: a text may hold U+2028
            except OSError:
                lines = []
            for line in lines:
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    event = None
                if isinstance(event, dict) and isinstance(event.get("seq"), int):
                    events.append(event)
                else:
                    bad += 1
            if bad:
                print("river hub: skipped " + str(bad) + " unreadable line(s) in events/" + member_id + ".jsonl", file=sys.stderr, flush=True)
            self.logs[member_id] = events
            counter = read_json(self.data / "events" / (member_id + ".seq"), 0)
            self.seqs[member_id] = max([counter if isinstance(counter, int) else 0] + [event["seq"] for event in events])
        return self.logs[member_id]

    def emit(self, member_id, event):
        """Adds an event to the member's log with the next number, and hands it to the member's open streams. A
        removed member gets nothing more. An event without its own `at` gets the hub's time, which the trim reads."""
        with self.lock:
            if is_removed(self.data, member_id):
                return
            events = self.log(member_id)
            seq = self.seqs[member_id] + 1
            event = dict({"at": now_text()}, **event, seq=seq)
            folder = self.data / "events"
            write_json(folder / (member_id + ".seq"), seq)  # first, so a torn append never gives its number again
            self.seqs[member_id] = seq
            with open(folder / (member_id + ".jsonl"), "a+b") as file:
                if file.tell() > 0:
                    file.seek(-1, os.SEEK_END)
                    if file.read(1) != b"\n":
                        file.write(b"\n")  # an earlier append was torn: start on a fresh line
                file.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            events.append(event)
            streams = self.streams.get(member_id, [])
            for stream in streams:
                stream.put(event)
            self.streams[member_id] = [stream for stream in streams if not stream.closed]

    def trim(self):
        """Drops the events older than EVENT_DAYS from the start of each member's log, and the change-log lines older
        than CHANGE_DAYS. The .seq files stay, so numbers never go back; notes/ is not touched. An event whose time
        cannot be read stops the trim of that log."""
        oldest = datetime.now(timezone.utc) - timedelta(days=EVENT_DAYS)
        with self.lock:
            for path in sorted((self.data / "events").glob("*.jsonl")):
                events = self.log(path.stem)
                cut = 0
                while cut < len(events) and (event_time(events[cut]) or oldest) < oldest:
                    cut += 1
                if cut:
                    write_lines(path, events[cut:])
                    self.logs[path.stem] = events[cut:]
            oldest_change = time.time() - CHANGE_DAYS * 86400
            for path in sorted((self.data / "changes").glob("*.jsonl")):
                lines = self.change_log(path.stem)
                cut = 0
                while cut < len(lines) and lines[cut][0] < oldest_change:
                    cut += 1
                if cut:
                    write_lines(path, [line for _, line in lines[cut:]])
                    self.changes[path.stem] = lines[cut:]
            self.trimmed_at = time.monotonic()

    def change_log(self, member_id):
        """The member's change-log lines with their times, oldest first. A line that does not parse, or has no time
        or card, is skipped and counted on stderr."""
        if member_id not in self.changes:
            lines, bad = [], 0
            try:
                texts = (self.data / "changes" / (member_id + ".jsonl")).read_text(encoding="utf-8").split("\n")  # not splitlines: a text may hold U+2028
            except OSError:
                texts = []
            for text in texts:
                if not text.strip():
                    continue
                try:
                    line = json.loads(text)
                except ValueError:
                    line = None
                moment = parse_time(line["at"]) if isinstance(line, dict) and isinstance(line.get("at"), str) else None
                if moment is not None and isinstance(line.get("card"), str):
                    lines.append((moment.timestamp(), line))
                else:
                    bad += 1
            if bad:
                print("river hub: skipped " + str(bad) + " unreadable line(s) in changes/" + member_id + ".jsonl", file=sys.stderr, flush=True)
            self.changes[member_id] = lines
        return self.changes[member_id]

    def record_changes(self, owner_id, written, archived, seed):
        """Appends a change-log line per put whose form changed, sharedUnder aside (a re-put after a team switch
        logs nothing), marked `seed` when the put is part of a full upload; and a `removed` line per drop. A drop of a
        card teammates saw that the board names as archived is marked `archived`, with the card's sharedUnder, so
        Insights keep counting the card. A put that raised the card's work counts logs what it added in a line of its
        own, {at, card, work} (work_added), which is no change of the card. Under the lock."""
        if not written:
            return
        now = datetime.now(timezone.utc)
        at = utc_text(now)
        visibility, switched = self.team_view()
        lines = []
        held = self.change_log(owner_id)  # loaded before the append, so the new lines are not read twice
        known = {line["card"] for _, line in held}
        for card_id, old, new in written:
            if new is None:
                line = {"at": at, "card": card_id, "removed": True}
                if card_id in archived and self.serves(old, visibility, switched):
                    line.update(archived=True, sharedUnder=old["card"]["sharedUnder"])
                lines.append(line)
            elif old is None or content_hash(old["card"]) != content_hash(new["card"]):
                card = new["card"]
                line = {"at": at, "card": card_id, "state": card["state"], "prevState": old["card"]["state"] if old else None,
                        "asks": card["asks"], "decisions": len(card["decisions"]), "deadline": card.get("deadline"), "area": card.get("area")}
                if seed:
                    line["seed"] = True
                lines.append(line)
            added = work_added(old, new, seed or (old is None and card_id in known))
            if added:
                lines.append({"at": at, "card": card_id, "work": added})
        if not lines:
            return
        path = self.data / "changes" / (owner_id + ".jsonl")
        path.parent.mkdir(exist_ok=True)
        with open(path, "a+b") as file:
            if file.tell() > 0:
                file.seek(-1, os.SEEK_END)
                if file.read(1) != b"\n":
                    file.write(b"\n")  # an earlier append was torn: start on a fresh line
            file.write("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines).encode("utf-8"))
        moment = parse_time(at).timestamp()  # the time the line says, to the second, as a reload reads it
        held += [(moment, line) for line in lines]

    def trim_when_due(self):
        """Trims once TRIM_SECONDS have passed since the last trim; called on every request."""
        if time.monotonic() - self.trimmed_at >= TRIM_SECONDS:
            self.trim()

    def once(self, member_id, client_id, action):
        """Runs `action` once per client id of this member and keeps its answer for CLIENT_DAYS days, so a resend
        gets the same answer."""
        if not isinstance(client_id, str) or not CLIENT_ID.fullmatch(client_id):
            raise Refused(400, "every change needs a clientId of 8 to 64 letters, digits, - or _")
        with self.lock:
            self.still_here(member_id)
            oldest = time.time() - CLIENT_DAYS * 86400
            if member_id not in self.clients:
                kept = read_json(self.data / "clients" / (member_id + ".json"), {}) or {}
                self.clients[member_id] = {key: value for key, value in kept.items() if isinstance(value, dict) and isinstance(value.get("at"), (int, float))}
            answers = self.clients[member_id]
            if client_id in answers and answers[client_id]["at"] >= oldest:
                return answers[client_id]["answer"]
            answer = action()
            for key in [key for key, value in answers.items() if value["at"] < oldest]:
                del answers[key]
            answers[client_id] = {"at": time.time(), "answer": answer}
            write_json(self.data / "clients" / (member_id + ".json"), answers)
            return answer

    def settle_removed(self):
        """Finishes each removal not finished yet, whether `remove`, the admin route or a leave made it: the member's
        caches, streams and shared cards go, and on every note it had not finished it counts as "left", which the
        sender is told. Each card of its that teammates saw is dropped from their boards at once (a `card` event with
        `removed`). Its own tracks go (their cards' owners are told), and the tracks on its cards end."""
        for path in sorted((self.data / "removed").glob("*.json")):
            tombstone = read_json(path)
            if not isinstance(tombstone, dict) or tombstone.get("settled") is not False or path.name.count(".") != 1:
                continue
            member_id = tombstone["id"]
            with self.lock:
                visibility, switched = self.team_view()
                seen = sorted(card_id for card_id, entry in self.cards.get(member_id, {}).items() if self.serves(entry, visibility, switched))
                for viewer in [m["id"] for m in members(self.data)] if seen else []:
                    for card_id in seen:
                        self.emit(viewer, {"type": "card", "member": member_id, "card": card_id, "removed": True})
                for cache in (self.logs, self.seqs, self.clients, self.seen, self.cards, self.changed_at, self.counts_changed_at, self.changes, self.track_calls):
                    cache.pop(member_id, None)
                self.reconciled.discard(member_id)
                shutil.rmtree(self.data / "cards" / member_id, ignore_errors=True)  # content, not delivery records: deleted
                for stream in self.streams.pop(member_id, []):
                    stream.close()
                self.drop_tracker(member_id)
                for card_id in sorted({track["card"] for _, track in self.all_tracks() if track["member"] == member_id}):
                    self.end_tracks(member_id, card_id)
                self.shared.settle()
                for note in list(self.notes.values()):
                    mine = note["status"].get(member_id)
                    if mine is None or mine.get("done") or mine.get("left"):
                        continue
                    mine["left"] = True
                    self.save_note(note)
                    self.emit(note["from"]["id"], {"type": "status", "noteId": note["id"], "fyi": note["fyi"], "status": "left", "at": now_text(),
                                                   "member": {"id": member_id, "name": tombstone.get("name") or member_id}, "statuses": note["status"]})
                write_json(path, dict(tombstone, settled=True))

    def save_note(self, note):
        self.notes[note["id"]] = note
        write_json(self.data / "notes" / (note["id"] + ".json"), note)

    # The four changes a member makes.

    # Each change is checked inside the action `once` runs, so a resend gets its first answer even when the team has
    # changed since.

    def send(self, member, body):
        def deliver():
            text, fyi, note_id = body.get("text"), body.get("fyi") is True, body.get("clientId")
            check_text(text)
            team = {m["id"]: m for m in members(self.data)}
            wanted = body.get("to")
            if wanted == "all":
                to = [m for m in team.values() if m["id"] != member["id"]]
            elif isinstance(wanted, list) and wanted and all(isinstance(m, str) for m in wanted):
                unknown = [m for m in wanted if m not in team]
                if unknown:
                    raise Refused(400, "not on the team: " + ", ".join(unknown))
                to = [team[m] for m in dict.fromkeys(wanted) if m != member["id"]]
            else:
                raise Refused(400, "to is a list of member ids, or \"all\"")
            if not to:
                raise Refused(400, "nobody to send to")
            about = self.about(body["about"]) if body.get("about") is not None else None
            # Refused, not renamed: a note's id is also a file name, and a card id on every board it reaches.
            if any(other.lower() == note_id.lower() for other in self.notes):
                raise Refused(409, "a note with this id exists (ids that differ only in case count as one)")
            note = {"id": note_id, "from": person(member), "to": [person(m) for m in to], "text": text, "fyi": fyi, "at": now_text(),
                    "status": {m["id"]: {"taken": False, "answered": False, "done": False} for m in to}}
            if about:
                note["about"] = about
            if is_text(body.get("area"), AREA_MAX) and body["area"].strip():
                note["area"] = body["area"].strip()  # of the card it was sent from; one that is no name is left out, not refused
            answered = self.notes.get(body.get("answers")) if isinstance(body.get("answers"), str) else None
            if answered is None and isinstance(body.get("answers"), str):
                # A board that changed its team: the ids of people are of the old team, and mean others here.
                raise Refused(409, "this answers a note this team does not have, so it was not sent")
            if answered and member["id"] in answered["status"] and [m["id"] for m in to] == [answered["from"]["id"]]:
                note["answers"] = answered["id"]  # the FYI note this one answers, when its writer received it from this recipient
            first = self.first_note(member["id"], body.get("thread"))
            if first:
                note["thread"] = first["id"]
            self.save_note(note)
            for m in to:
                known = ("thread",) if first and has_part(m["id"], first) else ()  # its id is for nobody else
                self.emit(m["id"], {"type": "note", "note": {key: note[key] for key in ("id", "from", "to", "text", "fyi", "at", "about", "area", "answers") + known if key in note}})
            return {"note": note_id, "to": note["to"]}
        return self.once(member["id"], body.get("clientId"), deliver)

    def first_note(self, member_id, note_id):
        """The first note of the exchange that this note belongs to, or None when the member has no part in it."""
        note = self.notes.get(note_id) if isinstance(note_id, str) else None
        if note is None or not has_part(member_id, note):
            return None
        first = self.notes.get(note.get("thread"))
        return first if first and has_part(member_id, first) else note

    def note_for(self, member, body):
        """The note `body` names, when this member is one of its recipients."""
        note = self.notes.get(body.get("noteId"))
        if note is None or member["id"] not in note["status"]:
            raise Refused(404, "no note " + str(body.get("noteId")) + " for " + member["id"])
        return note

    def reply(self, member, body):
        def deliver():
            note, text = self.note_for(member, body), body.get("text")
            check_text(text)
            note["status"][member["id"]]["answered"] = True
            self.save_note(note)
            event = {"type": "reply", "noteId": note["id"], "fyi": note["fyi"], "from": person(member), "text": text, "at": now_text(), "all": body.get("all") is True}
            others = [m["id"] for m in note["to"] if m["id"] != member["id"]] if body.get("all") is True else []
            for target in [note["from"]["id"]] + others:
                self.emit(target, event)
            return {"ok": True}
        return self.once(member["id"], body.get("clientId"), deliver)

    def mark(self, member, body, status):
        """POST /api/take and /api/done. The note's record keeps when this member first took it and first marked it
        done (takenAt, doneAt); a done also counts as taken."""
        def deliver():
            note = self.note_for(member, body)
            text = body.get("text") if isinstance(body.get("text"), str) and body.get("text").strip() else None
            if text:
                check_text(text)
            mine, at = note["status"][member["id"]], now_text()
            mine["taken"] = True
            mine.setdefault("takenAt", at)  # first time only: the response time Insights reads
            if status == "done":
                mine["done"] = True
                mine.setdefault("doneAt", at)
                if text:
                    mine["answered"], mine["answer"] = True, text
            self.save_note(note)
            event = {"type": "status", "noteId": note["id"], "fyi": note["fyi"], "member": person(member), "status": status, "at": now_text(), "statuses": note["status"]}
            if text:
                event["text"] = text
            self.emit(note["from"]["id"], event)
            return {"ok": True}
        return self.once(member["id"], body.get("clientId"), deliver)

    def end_wait(self, member, body):
        """POST /api/ended {noteId, to}: the note's sender waits no more ("That is all", "Stop waiting"), for all of its
        recipients or for those in `to`. Each is told first and noted then: after a stop in between the press comes again
        and tells them a second time, which does no harm. The note keeps when, apart from its `status`, which older boards
        are sent as it is."""
        def deliver():
            note = self.notes.get(body["noteId"]) if isinstance(body.get("noteId"), str) else None
            if note is None or note["from"]["id"] != member["id"]:
                raise Refused(404, "you sent no such note")
            to = body.get("to", list(note["status"]))
            if not isinstance(to, list) or not to or not all(isinstance(m, str) and m in note["status"] for m in to):
                raise Refused(400, "to is a list of ids of the note's recipients")
            at = now_text()
            told = [m for m in dict.fromkeys(to) if m not in note.get("ended", {})]
            for m in told:
                self.emit(m, {"type": "ended", "noteId": note["id"], "from": person(member), "at": at})
            self.save_note(dict(note, ended=dict(note.get("ended", {}), **{m: at for m in told})))
            return {"ok": True}
        return self.once(member["id"], body.get("clientId"), deliver)

    # Streams and presence.

    def open_stream(self, member_id, after, features=()):
        """A Stream that first holds the events after `after`, then every new one. When more than STREAM_QUEUE
        events wait, it holds the first ones and closes: the board reconnects for the rest. When the trim dropped
        events the board has not had, a `resync` comes first, numbered as the last dropped event, so the board
        redoes its full sync once and the replay goes on from the oldest kept event."""
        stream = Stream(features)
        with self.lock:
            events = self.log(member_id)
            first = events[0]["seq"] if events else self.seqs[member_id] + 1
            if after < first - 1:
                stream.put({"type": "resync", "at": now_text(), "seq": first - 1})
            for event in events:
                if event["seq"] > after:
                    stream.put(event)
            if not stream.closed:
                self.streams.setdefault(member_id, []).append(stream)
            self.seen.setdefault(member_id, {})["lastSeen"] = now_text()
        return stream

    def close_stream(self, member_id, stream):
        with self.lock:
            self.streams[member_id] = [s for s in self.streams.get(member_id, []) if s is not stream]
            self.seen.setdefault(member_id, {})["lastSeen"] = now_text()

    def presence(self, member_id):
        """online: its stream is connected and its page was active in the last 5 minutes; idle: connected; else away."""
        with self.lock:
            seen = self.seen.get(member_id, {})
            if not self.streams.get(member_id):
                return "away", seen.get("lastSeen")
            page_at = seen.get("pageAt")
            recent = page_at is not None and time.time() - page_at <= ONLINE_SECONDS
            return ("online" if recent else "idle"), now_text()

    def roster(self, viewer):
        """Each member with its presence, its visible cards, the open asks on them, when its cards last changed (a
        change of work counts alone only for a manager) and whether its board has reconciled since the hub started
        (false: its cards are as the hub last held them)."""
        changed_at = self.counts_changed_at if viewer["manager"] else self.changed_at
        counts = {}
        for owner, _, entry in self.visible():
            asks = entry["card"].get("asks")
            cards, open_asks = counts.get(owner["id"], (0, 0))
            counts[owner["id"]] = (cards + 1, open_asks + (asks if isinstance(asks, int) else 0))
        entries = []
        for m in members(self.data):
            state, last_seen = self.presence(m["id"])
            cards, open_asks = counts.get(m["id"], (0, 0))
            entries.append(dict({key: m.get(key) for key in ("id", "name", "timeZone", "role", "admin", "manager", "joinedAt")}, presence=state, lastSeen=last_seen,
                                cards=cards, asks=open_asks, changedAt=changed_at.get(m["id"]), reconciled=m["id"] in self.reconciled, shared=self.shows(m["id"], "shared"), backlog=self.shows(m["id"], "backlog"), knowledge=self.shows(m["id"], "knowledge")))
        return entries

    def note_features(self, member_id, features):
        """Records what the member's board knows, when its stream says so: with several boards, what one of those connected knows."""
        with self.lock:
            if not (self.data / "members" / (member_id + ".json")).is_file() or is_removed(self.data, member_id):
                return
            others = {feature for stream in self.streams.get(member_id, []) if not stream.closed for feature in stream.features}
            known = self.knows[member_id] = [feature for feature in FEATURES if feature in features or feature in others]
            if known and known != noted_features(self.data, member_id):
                write_json(self.data / "features" / (member_id + ".json"), known)

    def shows(self, member_id, what):
        """Whether the member's board shows discussions ("shared"), the backlog or the team's knowledge: None when no board of theirs has connected since the hub started, unless it said so
        before. A hub before 0.58.0 wrote down the first of the features alone."""
        known = self.knows.get(member_id)
        return what in known if known is not None else what in noted_features(self.data, member_id) or None

    # Shared cards.

    def load_cards(self):
        """Loads the cards of current members, and deletes the cards of anyone else (removed or unknown)."""
        current = {m["id"] for m in members(self.data)}
        folder = self.data / "cards"
        for member_folder in sorted(folder.iterdir()) if folder.is_dir() else []:
            if not member_folder.is_dir():
                continue
            if member_folder.name not in current:
                shutil.rmtree(member_folder, ignore_errors=True)
                continue
            held = {}
            for path in member_folder.glob("*.json"):
                entry = read_json(path)
                if isinstance(entry, dict) and isinstance(entry.get("card"), dict):
                    held[path.stem] = entry
            self.cards[member_folder.name] = held

    def is_current(self, member_id):
        return (self.data / "members" / (member_id + ".json")).is_file() and not is_removed(self.data, member_id)

    def still_here(self, member_id):
        """Refuses a member who was removed, or left, since their request came in: the token is looked at before the body is read, and the
        body can take its time. Called with the lock held, by all that a member changes."""
        if not self.is_current(member_id):
            raise Refused(401, UNKNOWN_TOKEN)

    def share(self, member, body):
        """POST /api/cards: drops first, then puts, each card checked alone (a bad one is refused by id, the rest
        applied), then `reconciled`, then the events these changes send (announce). A put is the card's whole latest
        state, so sending it twice changes nothing and sends nothing."""
        member_id = member["id"]
        if "member" in body and body["member"] != member_id:
            raise Refused(403, "a member writes only its own cards")
        puts, drops = body.get("put", []), body.get("drop", [])
        if not isinstance(puts, list) or not all(isinstance(item, dict) for item in puts) or not isinstance(drops, list):
            raise Refused(400, "put is a list of {id, card}, drop a list of card ids")
        archived = body.get("archived", [])
        if not isinstance(archived, list) or not all(isinstance(card_id, str) for card_id in archived):
            raise Refused(400, "archived is a list of card ids, the drops made because the card was archived")
        size = sum(len(canonical(item.get("card"))) for item in puts)
        if size > POST_CARDS_MAX:
            raise Refused(413, "the cards of one POST come to " + kb(size) + ", at most " + kb(POST_CARDS_MAX))
        hashes, dropped, refused, changed = {}, [], {}, False
        written = []  # (card id, the entry before, the entry after or None for a drop)
        with self.lock:
            self.still_here(member_id)
            held = self.cards.setdefault(member_id, {})
            folder = self.data / "cards" / member_id
            # A board's full upload (it connects, joins or turns sharing on) seeds the change log: those lines are
            # not where a card started.
            seed = body.get("seed") is True or body.get("reconciled") is True or member_id not in self.reconciled
            for card_id in drops:
                if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
                    refused[str(card_id)] = "not a card id"
                    continue
                old = held.pop(card_id, None)
                if old is not None:
                    (folder / (card_id + ".json")).unlink(missing_ok=True)
                    written.append((card_id, old, None))
                    changed = True
                dropped.append(card_id)
            total = sum(len(canonical(entry["card"])) for entry in held.values())
            for item in puts:
                card_id, card = item.get("id"), item.get("card")
                problem = card_problem(card_id, card)
                if problem:
                    refused[str(card_id)] = problem
                    continue
                form = canonical(card)
                digest = hashlib.sha256(form).hexdigest()
                stored = held.get(card_id)
                old_size = len(canonical(stored["card"])) if stored else 0
                if len(form) > CARD_MAX:
                    refused[card_id] = "too large (" + kb(len(form)) + "), at most " + kb(CARD_MAX)
                elif stored is not None and stored.get("hash") == digest and not self.before_switch(stored):
                    hashes[card_id] = digest  # unchanged: nothing is written
                elif stored is None and len(held) >= MEMBER_CARDS_MAX:
                    refused[card_id] = "a member shares at most " + str(MEMBER_CARDS_MAX) + " cards"
                elif total - old_size + len(form) > MEMBER_BYTES_MAX:
                    refused[card_id] = "a member shares at most " + kb(MEMBER_BYTES_MAX) + " of cards"
                else:
                    now = datetime.now(timezone.utc)
                    entry = {"card": card, "hash": digest, "receivedAt": utc_text(now, precise=True),
                             "effectiveAt": effective_at(card["updatedAt"], stored, now)}
                    write_json(folder / (card_id + ".json"), entry)
                    held[card_id] = entry
                    total += len(form) - old_size
                    hashes[card_id] = digest
                    written.append((card_id, stored, entry))
                    changed = True
            was_reconciled = member_id in self.reconciled
            if body.get("reconciled") is True and not was_reconciled:
                self.reconciled.add(member_id)
                changed = True
            if changed:
                self.counts_changed_at[member_id] = now_text()
                if not written or not all(self.only_counts(old, new) for _, old, new in written):
                    self.changed_at[member_id] = self.counts_changed_at[member_id]
            self.record_changes(member_id, written, set(archived), seed)
            self.announce(member_id, written, was_reconciled)
            return {"hashes": hashes, "dropped": dropped, "refused": refused, "reconciled": member_id in self.reconciled}

    def only_counts(self, old, new):
        """True for a put that changed only work counts, or the ids of decisions, of a card served before and after it."""
        visibility, switched = self.team_view()
        served = old is not None and new is not None and self.serves(old, visibility, switched) and self.serves(new, visibility, switched)
        return served and content_hash(old["card"]) == content_hash(new["card"])

    def announce(self, owner_id, written, was_reconciled):
        """The events a share sends, under the lock. To every other member: `cards` when the owner has just
        reconciled (its list may have changed while its board was away: re-read it whole), else `card` for each card
        whose view changed: its new hash when
        it is served now, `removed` when it was served before and is not now. `removed` goes out also before the owner has
        reconciled, which waits for the owner's answer to the sharing question. To each tracker of a written card: the
        match of its filter (`tracked`), or `ended` when the card was dropped or made private. A card put under the
        old visibility, before its board followed a team switch, is hidden only until it is put again: that ends no
        track and is not matched. The next served put is matched against the form the track saw last, so a change
        made in between still counts."""
        reconciled = owner_id in self.reconciled
        viewers = [m for m in members(self.data) if m["id"] != owner_id]
        if reconciled and not was_reconciled:
            for viewer in viewers:
                self.emit(viewer["id"], {"type": "cards", "member": owner_id})
        visibility, switched = self.team_view()
        for card_id, old, new in written:
            seen_before = old is not None and self.serves(old, visibility, switched)
            seen_now = new is not None and self.serves(new, visibility, switched)
            for viewer in viewers:
                if seen_now and was_reconciled:
                    digest = shown_hash(new, viewer)
                    if not seen_before or shown_hash(old, viewer) != digest:  # equal: only counts this member may not see changed
                        self.emit(viewer["id"], {"type": "card", "member": owner_id, "card": card_id, "hash": digest})
                elif seen_before and not seen_now:
                    self.emit(viewer["id"], {"type": "card", "member": owner_id, "card": card_id, "removed": True})
            if new is None or new["card"]["private"] is True:
                self.end_tracks(owner_id, card_id)
            elif self.serves(new, visibility, switched):
                self.match_tracks(owner_id, card_id, new["card"])

    def before_switch(self, entry):
        """True for a card put before the team's visibility last changed: it stays hidden until put again. Such a
        card is listed with no hash in GET /api/cards/mine, so a reconcile puts it again even when its form did not
        change (a board that missed a switch there and back), and that put refreshes receivedAt."""
        team = team_info(self.data)
        switched = parse_time(team["visibilityAt"]) if isinstance(team.get("visibilityAt"), str) else None
        received = parse_time(entry["receivedAt"]) if isinstance(entry.get("receivedAt"), str) else None
        return switched is not None and (received is None or received < switched)

    def visible(self, member_id=None):
        """(owner, card id, entry) for each card the hub serves, of one member or all: the owner is a current member,
        the card is not private, and it was put under the team's visibility since that last changed. An owner whose
        board has not reconciled since the hub started still has its cards served, as the hub last held them, so an
        offline teammate's cards stay in view after a hub restart."""
        visibility, switched = self.team_view()
        current = {m["id"]: m for m in members(self.data)}
        with self.lock:
            held = [(owner_id, card_id, entry) for owner_id, cards in sorted(self.cards.items()) for card_id, entry in sorted(cards.items())
                    if owner_id in current and member_id in (None, owner_id)]
        return [(current[owner_id], card_id, entry) for owner_id, card_id, entry in held if self.serves(entry, visibility, switched)]

    def team_view(self):
        """The team's visibility and when it last changed (None when never), which decide which cards are served."""
        team = team_info(self.data)
        switched = parse_time(team["visibilityAt"]) if isinstance(team.get("visibilityAt"), str) else None
        return team.get("visibility") or "public", switched

    @staticmethod
    def serves(entry, visibility, switched):
        """True when a held card may be served, its owner aside: not private, and put under the team's visibility
        since that last changed."""
        card = entry["card"]
        if card.get("private") is True or card.get("sharedUnder") != visibility:
            return False
        if switched is not None:
            received = parse_time(entry["receivedAt"]) if isinstance(entry.get("receivedAt"), str) else None
            if received is None or received < switched:
                return False
        return True

    # Tracks, under the lock.

    def load_tracks(self):
        for path in sorted((self.data / "tracks").glob("*.json")):
            tracks = read_json(path)
            if isinstance(tracks, list):
                self.tracks[path.stem] = [track for track in tracks if isinstance(track, dict)]

    def save_tracks(self, tracker_id):
        path = self.data / "tracks" / (tracker_id + ".json")
        if self.tracks.get(tracker_id):
            write_json(path, self.tracks[tracker_id])
        else:
            self.tracks.pop(tracker_id, None)
            path.unlink(missing_ok=True)

    def all_tracks(self):
        """(tracker id, track) for every track on the hub."""
        return [(tracker_id, track) for tracker_id, tracks in sorted(self.tracks.items()) for track in tracks]

    def send_trackers(self, owner_id, card_id):
        """Tells the owner who tracks its card now, by display name."""
        names = {m["id"]: m.get("name") or m["id"] for m in members(self.data)}
        trackers = {tracker_id for tracker_id, track in self.all_tracks() if (track["member"], track["card"]) == (owner_id, card_id)}
        self.emit(owner_id, {"type": "trackers", "card": card_id, "names": sorted(names.get(t, t) for t in trackers)})

    def match_tracks(self, owner_id, card_id, new):
        """Sends `tracked` to each tracker of the card whose filter the change matches, one event per put. Each track
        is matched against the form it saw last (its `seen`), not the hub's previous put, which a team switch may
        have hidden; then it keeps the new form."""
        view = track_view(new)
        for tracker_id, track in self.all_tracks():
            if (track["member"], track["card"]) != (owner_id, card_id):
                continue
            why = match(track["filter"], track["seen"], view)
            if why:
                self.emit(tracker_id, {"type": "tracked", "member": owner_id, "card": card_id, "target": track["target"], "why": why, "head": head(new)})
            if track["seen"] != view:
                track["seen"] = view
                self.save_tracks(tracker_id)

    def end_tracks(self, owner_id, card_id):
        """The card is gone from its trackers' view: each tracker is sent `ended`, its track is deleted, and the owner
        is told the card has no trackers left."""
        ended = [(tracker_id, track) for tracker_id, track in self.all_tracks() if (track["member"], track["card"]) == (owner_id, card_id)]
        for tracker_id, track in ended:
            self.tracks[tracker_id].remove(track)
            self.save_tracks(tracker_id)
            self.emit(tracker_id, {"type": "tracked", "member": owner_id, "card": card_id, "target": track["target"], "why": "ended"})
        if ended:
            self.send_trackers(owner_id, card_id)

    def drop_tracker(self, tracker_id):
        """Deletes a removed member's tracks and tells each card's owner."""
        cards = sorted({(track["member"], track["card"]) for track in self.tracks.get(tracker_id, [])})
        self.tracks[tracker_id] = []
        self.save_tracks(tracker_id)
        for owner_id, card_id in cards:
            self.send_trackers(owner_id, card_id)

    def track(self, member, body):
        """POST /api/track: follows a teammate's card the caller can see, or replaces the filter of its track on it."""
        owner_id, card_id, target = body.get("member"), body.get("card"), body.get("target")
        if not isinstance(owner_id, str) or not isinstance(card_id, str) or not isinstance(target, str) or not CARD_ID.fullmatch(target):
            raise Refused(400, "member, card and target are ids")
        wanted = track_filter(body.get("filter"))
        with self.lock:
            self.still_here(member["id"])
            entry = next((entry for _, shown, entry in self.visible(owner_id) if shown == card_id), None)
            if entry is None:
                raise Refused(404, "no shared card " + card_id + " of " + owner_id)
            mine = self.tracks.setdefault(member["id"], [])
            same = next((t for t in mine if (t["member"], t["card"], t["target"]) == (owner_id, card_id, target)), None)
            if same is not None:
                same["filter"] = wanted
                self.save_tracks(member["id"])
                return {"ok": True}
            if len(mine) >= TRACKS_MAX:
                raise Refused(409, "a member tracks at most " + str(TRACKS_MAX) + " cards")
            before = {t["member"] + "/" + t["card"] for t in mine}
            mine.append({"member": owner_id, "card": card_id, "target": target, "filter": wanted, "since": now_text(),
                         "seen": track_view(entry["card"])})
            self.save_tracks(member["id"])
            if owner_id + "/" + card_id not in before:
                self.send_trackers(owner_id, card_id)
        return {"ok": True}

    def count_track_call(self, member_id):
        """Counts one POST /api/track, refused with 429 once the member made TRACK_CALLS_PER_HOUR of them in the
        last hour: each track change writes to the owner's event log (`trackers`), so churn must not grow it without
        end. An untrack is never limited, so a board can always end a track it no longer has. Kept in memory: a
        restart starts the count again."""
        with self.lock:
            self.still_here(member_id)
            hour_ago = time.monotonic() - 3600
            calls = [at for at in self.track_calls.get(member_id, []) if at > hour_ago]
            if len(calls) >= TRACK_CALLS_PER_HOUR:
                self.track_calls[member_id] = calls
                raise Refused(429, "too many track changes, try later")
            self.track_calls[member_id] = calls + [time.monotonic()]

    def untrack(self, member, body):
        """POST /api/untrack: ends the caller's track, whether or not it existed."""
        owner_id, card_id, target = body.get("member"), body.get("card"), body.get("target")
        with self.lock:
            self.still_here(member["id"])
            mine = self.tracks.get(member["id"], [])
            gone = [t for t in mine if (t["member"], t["card"], t["target"]) == (owner_id, card_id, target)]
            if not gone:
                return {"ok": True}
            mine.remove(gone[0])
            self.save_tracks(member["id"])
            if not any((t["member"], t["card"]) == (owner_id, card_id) for t in mine):
                self.send_trackers(owner_id, card_id)
        return {"ok": True}

    def about(self, about):
        """What a note about a card carries, filled from the hub's own copy; refused unless the card is visible."""
        if not isinstance(about, dict) or not isinstance(about.get("member"), str) or not isinstance(about.get("card"), str):
            raise Refused(400, "about is {member, card}")
        for owner, card_id, entry in self.visible(about["member"]):
            if card_id == about["card"]:
                return {"member": owner["id"], "memberName": owner["name"], "card": card_id,
                        "label": entry["card"].get("label"), "title": entry["card"].get("title")}
        raise Refused(409, "that card is not shared")

    def set_team(self, member, body):
        """POST /api/team: the team's name, its visibility, its list of areas and its folder for files (null takes it away), any of them. All are
        checked before one is written."""
        if "visibility" not in body and "areas" not in body and "name" not in body and "folder" not in body:
            raise Refused(400, "visibility is public or private")
        name = clean_name(body["name"], "a team") if "name" in body else None
        if "visibility" in body and body["visibility"] not in ("public", "private"):
            raise Refused(400, "visibility is public or private")
        areas = body.get("areas")
        if "areas" in body and not (isinstance(areas, list) and len(areas) <= AREAS_MAX
                                    and all(isinstance(area, str) and area.strip() and len(area) <= AREA_MAX for area in areas)):
            raise Refused(400, "the team's boards are a list of at most " + str(AREAS_MAX) + " texts of 1 to " + str(AREA_MAX) + " characters")
        if body.get("folder") is not None and folder_problem(body["folder"]):
            raise Refused(400, folder_problem(body["folder"]))
        with self.lock:
            if name is not None:
                write_json(self.data / "team.json", dict(team_info(self.data), name=name))
            if "folder" in body:
                self.set_folder(member, body["folder"])
            if "areas" in body:
                write_json(self.data / "team.json", dict(team_info(self.data), areas=list(dict.fromkeys(areas))))
            if "visibility" in body:
                return self.set_visibility(body["visibility"])
            return {"team": team_info(self.data)}

    def set_folder(self, member, folder):
        """Keeps the team's folder for files, with who set it and when. The one it had goes to foldersBefore, so that the files sent until then keep their meaning."""
        team, at = team_info(self.data), now_text()
        old, before = team["folder"], team["foldersBefore"]
        if folder is None and old is None:
            return
        if old and (folder is None or folder["id"] != old["id"]):
            before = before + [dict(old, until=at, endedBy=person(member))]
        if folder is not None:
            before = [one for one in before if one["id"] != folder["id"]]
            folder = dict(folder, by=person(member), at=at)
        write_json(self.data / "team.json", dict(team, folder=folder, foldersBefore=before[-FOLDERS_BEFORE_MAX:]))

    def set_visibility(self, visibility):
        """The team's visibility, and when it changed. Cards put before then stay hidden until their boards put them
        again under the new setting. Only boards that take the `team` event are sent one."""
        with self.lock:
            team = team_info(self.data)
            if (team.get("visibility") or "public") == visibility:
                return {"team": team}  # no change: a new time would hide every card, and no board would put it again
            at = utc_text(datetime.now(timezone.utc), precise=True)
            team = dict(team, visibility=visibility, visibilityAt=at)
            write_json(self.data / "team.json", team)
            for m in members(self.data):
                if has_features(self.data, m["id"]):
                    self.emit(m["id"], {"type": "team", "visibility": visibility, "at": at})
        return {"team": team}

    def overview(self, since):
        """Moved, stalled and decisions taken, from the visible cards as they are now. Each card is read alone: one
        that fails is skipped and counted, and the rest still show."""
        now = datetime.now(timezone.utc)
        moved, stalled, decisions, unreadable = [], [], [], 0
        for owner, card_id, entry in self.visible():
            try:
                card = entry["card"]
                head = {"member": owner["id"], "memberName": owner["name"], "id": card_id, "label": card["label"]}
                card_moved, card_stalled, card_decisions = [], [], []
                effective = parse_time(entry["effectiveAt"])
                if effective >= since:
                    card_moved.append((effective, dict(head, title=card["title"], state=card["state"], news=card["news"], effectiveAt=entry["effectiveAt"])))
                updated = parse_time(card["updatedAt"]) if card["updatedAt"] is not None else None
                quiet = (now - updated).total_seconds() if updated else None  # no time counts as stalled
                state = card["state"]
                if state == "running":
                    limit = STALLED_RUNNING_SECONDS
                elif state == "blocked" or (state == "parked" and not card["recurring"]):
                    limit = STALLED_WAITING_SECONDS
                else:
                    limit = None
                if limit is not None and (quiet is None or quiet > limit):
                    card_stalled.append(dict(head, title=card["title"], state=state, updatedAt=card["updatedAt"], quietSeconds=None if quiet is None else int(quiet)))
                received = parse_time(entry["receivedAt"])
                for decision in card["decisions"]:
                    at, shown = (parse_time(decision["at"]) if decision["at"] is not None else None), decision["at"]
                    if at is not None and at > received:
                        at, shown = received, entry["receivedAt"]  # no decision is newer than the put that brought it
                    if at is not None and at >= since:
                        card_decisions.append((at, dict(head, cardTitle=card["title"], title=decision["title"], choice=decision["choice"], at=shown, **decision_id(decision))))
            except Exception:
                unreadable += 1
                continue
            moved += card_moved
            stalled += card_stalled
            decisions += card_decisions
        moved.sort(key=lambda found: found[0], reverse=True)
        stalled.sort(key=lambda found: float("inf") if found["quietSeconds"] is None else found["quietSeconds"], reverse=True)
        decisions.sort(key=lambda found: found[0], reverse=True)
        return {"since": utc_text(since), "moved": [found for _, found in moved[:MOVED_MAX]], "movedMore": max(0, len(moved) - MOVED_MAX),
                "stalled": stalled[:OVERVIEW_LIST_MAX], "stalledMore": max(0, len(stalled) - OVERVIEW_LIST_MAX),
                "decisions": [found for _, found in decisions[:OVERVIEW_LIST_MAX]], "decisionsMore": max(0, len(decisions) - OVERVIEW_LIST_MAX),
                "unreadable": unreadable}

    # Insights: computed per request from the change log, the visible cards and notes/, nothing stored.

    def insights(self, caller, weeks, now=None):
        """GET /api/insights: the team's totals per week and now, a row per person, who waits on whom and the
        decision log, over the last `weeks` weeks (Monday to Sunday, UTC, the current week last). Only visible cards
        count, and archived ones from their change log (opened, moved, done, days to done, hours in, areas done) while
        the team's visibility is the one they were shared under. A manager gets every person's row and every wait; anyone
        else gets its own row and the waits it is on either side of. The team totals, `work` (what the cards' work counts
        gained in the window) included, are the same for all."""
        now = now or datetime.now(timezone.utc)
        today = now.astimezone(timezone.utc).date()
        mondays = [today - timedelta(days=today.weekday() + 7 * back) for back in range(weeks - 1, -1, -1)]
        window = (datetime(mondays[0].year, mondays[0].month, mondays[0].day, tzinfo=timezone.utc).timestamp(), now.timestamp())
        team_members = members(self.data)
        names = {m["id"]: m.get("name") or m["id"] for m in team_members}
        shown = self.visible()
        with self.lock:
            logs = {member_id: list(self.change_log(member_id)) for member_id in names}
            reconciled = set(self.reconciled)
            note_waits, note_hours = self.note_insights(names, window, shown)

        people = {member_id: new_person(weeks) for member_id in names}
        cards_of = {}
        for owner, card_id, entry in shown:
            cards_of.setdefault(owner["id"], {})[card_id] = entry
        visibility, _ = self.team_view()
        team_areas = team_info(self.data).get("areas") or []
        areas = {area: [0, 0] for area in team_areas}
        deadline_counts = {"overdue": 0, "next14": 0}
        waits = list(note_waits)
        for member_id in names:
            cards = cards_of.get(member_id, {})
            histories, work_lines = {}, {}
            for moment, line in logs.get(member_id, []):
                (work_lines if "work" in line else histories).setdefault(line["card"], []).append((moment, line))
            for card_id, history in histories.items():
                if card_id not in cards and is_archived_for(history, visibility):
                    count_work(people[member_id], work_lines.get(card_id, []), window)
                    stats = card_insights(history, window)
                    count_history(people[member_id], stats)
                    if isinstance(stats["area"], str) and stats["doneAt"] is not None:
                        areas.setdefault(stats["area"], [0, 0])[1] += 1
            for card_id, entry in cards.items():
                count_work(people[member_id], work_lines.get(card_id, []), window)
                history = histories.get(card_id, [])
                stats = card_insights(history, window)
                card = entry["card"]
                kinds = deadline_kinds(card, today)
                count_card(people[member_id], stats, card, entry, now, today, kinds)
                if isinstance(card.get("area"), str):
                    counts = areas.setdefault(card["area"], [0, 0])
                    counts[0] += card["state"] != "done"
                    counts[1] += stats["doneAt"] is not None
                for kind in kinds:
                    deadline_counts[kind] += 1
                if card["state"] == "blocked":
                    waits += card_waits(member_id, card_id, card, history, entry, names)

        for member_id, hours in note_hours.items():
            people[member_id]["noteMedianHours"] = {kind: median(found, 1) for kind, found in hours.items()}
        rows = [person_row(member_id, names[member_id], member_id in reconciled, people[member_id]) for member_id in names]
        team = {"perWeek": [{kind: sum(person["perWeek"][week][kind] for person in people.values()) for kind in ("opened", "moved", "done")}
                            for week in range(weeks)],
                "medianDaysToDone": median([days for person in people.values() for days in person["toDone"]], 1),
                "stale": sum(row["stale"] for row in rows), "openAsks": sum(row["openAsks"] for row in rows),
                "running": sum(row["running"] for row in rows),
                "work": {key: sum(row["work"][key] for row in rows) for key in WORK_COUNTS},
                "areas": [{"area": area, "open": areas[area][0], "doneInWindow": areas[area][1]}
                          for area in team_areas + sorted(area for area in areas if area not in team_areas)],  # the team's list first
                "deadlines": deadline_counts}

        if not caller["manager"]:
            rows = [row for row in rows if row["member"] == caller["id"]]
            waits = [wait for wait in waits if caller["id"] in (wait["from"], wait["on"])]
        waits.sort(key=lambda wait: parse_time(wait["since"] or "") or now)
        return {"weeks": [monday.isoformat() for monday in mondays], "asOf": utc_text(now), "role": caller.get("role"), "manager": caller["manager"],
                "team": team, "people": rows, "waits": waits[:WAITS_MAX], "decisions": decision_log(shown)}

    def note_insights(self, names, window, visible):
        """From notes/, under the lock: the waits of notes sent and not done (not FYIs, not on a member who left),
        and per recipient the hours from a note sent in the window to its first take and its first done. A note's
        card is named only when it is visible."""
        waits, hours = [], {}
        shown = {(owner["id"], card_id): entry for owner, card_id, entry in visible}
        for note in self.notes.values():
            sender, sent = note["from"]["id"], parse_time(note.get("at") or "")
            about = note.get("about") or {}
            entry = shown.get((about.get("member"), about.get("card")))
            for member_id, status in note["status"].items():
                if member_id not in names:
                    continue
                if not note.get("fyi") and sender in names and member_id != sender and not status.get("done") and not status.get("left"):
                    waits.append({"from": sender, "card": about.get("card") if entry else None, "label": entry["card"]["label"] if entry else None,
                                  "on": member_id, "since": note["at"], "via": "note"})
                if sent is None or not window[0] <= sent.timestamp() <= window[1]:
                    continue
                for kind, key in (("take", "takenAt"), ("done", "doneAt")):
                    answered = parse_time(status.get(key) or "")
                    if answered is not None:
                        hours.setdefault(member_id, {"take": [], "done": []})[kind].append((answered - sent).total_seconds() / 3600)
        return waits, hours


# The checks of what lies in shared/. A file damaged outside, or of a later version, is found at the start and not by a request.

def is_person(value):
    return isinstance(value, dict) and isinstance(value.get("id"), str) and isinstance(value.get("name"), str)


def is_count(value):
    return type(value) is int and value >= 0


def is_written(value):
    """True for {by, at, ...}: who wrote something, and when."""
    return isinstance(value, dict) and is_person(value.get("by")) and isinstance(value.get("at"), str)


def has_content(kind, value):
    return isinstance(value.get("text"), str) if kind == "knowledge" else isinstance(value.get("blocks"), list)


def is_mark(card):
    """True for what stays of a deleted card."""
    return isinstance(card, dict) and is_written(card.get("deleted")) and is_count(card.get("rev")) and all(isinstance(card.get(key), str) for key in ("id", "kind", "stamp"))


def is_record(card):
    """True for a card's record as TeamCards writes it."""
    kind = card.get("kind") if isinstance(card, dict) else None
    if not isinstance(kind, str) or kind not in SHARED_STATES or card.get("state") not in SHARED_STATES[kind]:
        return False
    if not all(isinstance(card.get(key), str) for key in ("id", "stamp", "ownerAt", "createdAt", "updatedAt")) or not is_count(card.get("rev")):
        return False
    if not all(isinstance(card.get(key), list) and all(isinstance(one, dict) for one in card[key]) for key in ("suggestions", "links", "presses")):
        return False
    owner, taker, summary = card.get("owner"), card.get("taker"), card.get("summary")
    checks = [is_person(card.get("createdBy")), owner is None or is_person(owner), taker is None or (is_person(taker) and isinstance(taker.get("at"), str)),
              taker is not None or card["state"] not in ("taken", "done"), is_written(summary) and is_count(summary.get("version")) and isinstance(summary.get("title"), str) and has_content(kind, summary)]
    checks += [is_written(one) and isinstance(one.get("id"), str) and is_count(one.get("version")) and is_text(one.get("title"), TITLE_MAX, null=True) and has_content(kind, one)
               and ("declined" not in one or is_written(one["declined"])) for one in card["suggestions"]]
    checks += [isinstance(one.get("id"), str) and is_person(one.get("member")) for one in card["links"]]
    checks += [isinstance(one.get("by"), str) and isinstance(one.get("id"), str) and isinstance(one.get("answer"), dict) for one in card["presses"]]
    if kind == "knowledge":
        checks += [card.get("sort") in SORTS, is_count(card.get("inUse"))]
    follows = card.get("follows", {})
    checks.append(isinstance(follows, dict) and all(isinstance(on, bool) for on in follows.values()))
    return all(checks)


def is_chat_line(line):
    return (is_written(line) and is_count(line.get("n")) and is_count(line.get("rev")) and isinstance(line.get("id"), str) and isinstance(line.get("stamp"), str)
            and is_text(line.get("text"), TEXT_MAX, null=True) and is_texts(line.get("names")) and ("withdrawn" not in line or is_written(line["withdrawn"])))


class Versions:
    """The older summaries of a card, shared/<card id>.versions.jsonl, a line each. The file is only appended to: an erased
    version gets a second line, which counts in place of the first, and TeamCards.tidy takes the first one away. In memory are
    the heads, without what a summary holds, and where each line lies."""

    def __init__(self, path, present):
        """Reads the file. A line of the present version, or a later one, is of a press that was cut off: it does not count."""
        self.path = path
        self.heads = {}  # version -> the line without text and blocks
        self.spans = {}  # version -> (where its line begins, its length without the newline)
        self.bad = 0
        data = path.read_bytes() if path.exists() else b""
        self.size = len(data)
        start = 0
        for text in data.split(b"\n"):
            if text.strip():
                try:
                    line = json.loads(text)
                except ValueError:
                    line = None
                if not is_written(line) or not is_count(line.get("version")) or not is_text(line.get("title"), TITLE_MAX, null=True):
                    self.bad += 1
                elif line["version"] < present:
                    self.put(line, start, len(text))
            start += len(text) + 1

    def put(self, line, start, length):
        self.heads[line["version"]] = {key: value for key, value in line.items() if key not in ("text", "blocks")}
        self.spans[line["version"]] = (start, length)

    def append(self, line):
        data = canonical(line)
        self.size = append_line(self.path, data)
        self.put(line, self.size - len(data) - 1, len(data))

    def drop(self, number):
        del self.heads[number], self.spans[number]

    def whole(self, number):
        """One version with what it holds, read from its place in the file."""
        start, length = self.spans[number]
        with open(self.path, "rb") as file:
            file.seek(start)
            return json.loads(file.read(length))

    def waste(self):
        """Bytes of the file that no version needs any more."""
        return self.size - sum(length + 1 for _, length in self.spans.values())


class TeamCards:
    """The cards that belong to the team: discussions, backlog and knowledge. All of it runs under the hub's lock, but for
    the long part of `tidy`.

    A card is a record, shared/<card id>.json, its chat, <card id>.jsonl, and its older summaries, <card id>.versions.jsonl.
    docs/reference.md ("Team cards") has the forms in full. A chat line carries the `rev` and the `stamp` it gave the card, so
    the record need not be written with it, and `load` puts the two together. Of a deleted card a mark stays in its record's
    place.

    Each act tells the others first and writes then. A stop or a full disk in between costs a board one needless look; the
    other way round nobody would be told, since the press that comes again finds everything done.

    Everybody may write in the chat and suggest a change. The summary, closing and the ownership are the owner's, and
    everybody's once the owner left or gave no sign for OWNER_SILENT_SECONDS. A sign is anything the owner does on the card.
    Deleting and erasing are for the owner and the admins alone."""

    def __init__(self, hub):
        self.hub, self.folder = hub, hub.data / "shared"
        self.cards = {}     # card id -> its record
        self.chats = {}     # card id -> its chat lines
        self.versions = {}  # card id -> its Versions
        self.marks = {}     # card id -> what stays of a deleted card
        self.sizes = {}     # card id -> [bytes of the record or the mark, bytes of the chat], as they lie on the disk
        self.load()

    # Reading the disk, and writing it.

    def file_of(self, card_id, end=".json"):
        return self.folder / (card_id + end)

    def load(self):
        """A record that is not what it should be is left out and named on stderr, without its text. So is a line."""
        for left in self.folder.glob("*.tmp"):
            left.unlink(missing_ok=True)  # of a write that was cut off. It may hold what was erased since
        for path in sorted(self.folder.glob("*.json")):
            try:
                known = self.load_card(path)
            except Exception:  # whatever is wrong with one file, the other cards and teams go on
                known = False
            if not known:
                print("river hub: left out the unreadable card shared/" + path.name, file=sys.stderr, flush=True)
        for card_id in list(self.cards):
            with contextlib.suppress(OSError):
                self.tidy(card_id)  # of an erasing that was cut off

    def load_card(self, path):
        """Loads a card or a mark. False when the file is neither."""
        card, size = read_json(path), path.stat().st_size
        if is_mark(card) and card["id"] == path.stem:
            self.marks[card["id"]], self.sizes[card["id"]] = card, [size, 0]
            self.remove_texts(card["id"])  # of a delete that was cut off
            return True
        if not is_record(card) or card["id"] != path.stem:
            return False
        lines, chat_size = self.load_chat(card["id"])
        for line in lines:
            signs = [line] + ([line["withdrawn"]] if "withdrawn" in line else [])
            if line["rev"] > card["rev"]:
                card["rev"], card["stamp"] = line["rev"], line["stamp"]
            card["updatedAt"] = max([card["updatedAt"]] + [sign["at"] for sign in signs])
            card["ownerAt"] = max([card["ownerAt"]] + [sign["at"] for sign in signs if card["owner"] and sign["by"]["id"] == card["owner"]["id"]])
        versions = Versions(self.file_of(card["id"], ".versions.jsonl"), card["summary"]["version"])
        self.say_bad(versions.bad, versions.path)
        if card.get("inUse") and card["inUse"] != card["summary"]["version"] and "erased" in versions.heads.get(card["inUse"], {"erased": None}):
            card["inUse"] = 0  # its erasing was cut off before the record was written
        self.cards[card["id"]], self.chats[card["id"]], self.versions[card["id"]], self.sizes[card["id"]] = card, lines, versions, [size, chat_size]
        return True

    def load_chat(self, card_id):
        """(the chat's lines, its size on the disk)."""
        path = self.file_of(card_id, ".jsonl")
        data = path.read_bytes() if path.exists() else b""
        lines, bad = [], 0
        for text in data.split(b"\n"):
            if not text.strip():
                continue
            try:
                line = json.loads(text)
            except ValueError:
                line = None
            if is_chat_line(line):
                lines.append(line)
            else:
                bad += 1
        self.say_bad(bad, path)
        return lines, len(data)

    @staticmethod
    def say_bad(bad, path):
        if bad:
            print("river hub: skipped " + str(bad) + " unreadable line(s) in shared/" + path.name, file=sys.stderr, flush=True)

    def follow(self, member, card, body):
        """{on}: whether this member follows the card (0.63.0): true once they pressed Follow, false once they pressed Mute, null for neither, when they follow what they started, wrote in or
        were named in. It stands in the card's `follows`, {member id: on}. The others see who pressed Follow there, and nobody sees another's Mute (`read`). It is no change of the card: its time and the owner's sign stay."""
        on = body.get("on")
        if on is not None and not isinstance(on, bool):
            raise Refused(400, "on is true, false or null")
        follows = {member_id: kept for member_id, kept in (card.get("follows") or {}).items() if member_id != member["id"] and self.hub.is_current(member_id)}
        if on is not None:
            follows[member["id"]] = on
        if follows == (card.get("follows") or {}):
            return {"card": card["id"], "rev": card["rev"], "stamp": card["stamp"]}
        return self.save(card, None, follows=follows, updatedAt=card["updatedAt"])

    def save(self, card, member, press=None, answer=None, older=None, **changes):
        """Tells the others, writes the card with these changes as its next rev, and gives the press its answer. `older` is a
        line for the versions, which goes first. The record keeps the last answers: when the hub stops before `once` has
        written one, the press that comes again finds it here (press)."""
        at, stamp, versions = now_text(), new_stamp(), self.versions[card["id"]]
        answer = dict({"card": card["id"], "rev": card["rev"] + 1, "stamp": stamp}, **(answer or {}))
        new = dict(card, **changes)
        new.update(rev=answer["rev"], stamp=stamp, updatedAt=changes.get("updatedAt", at))
        if member is not None:
            new["presses"] = (card["presses"] + [{"by": member["id"], "id": press, "answer": answer}])[-PRESSES_KEPT:]
            if new["owner"] and new["owner"]["id"] == member["id"]:
                new["ownerAt"] = at
        self.tell(new)
        if older:
            versions.append(older)
        try:
            self.sizes[card["id"]][0] = write_whole(self.file_of(card["id"]), canonical(new))
        except OSError:
            if older and older["version"] == card["summary"]["version"]:
                versions.drop(older["version"])  # it is the present one still
            raise
        self.cards[card["id"]] = new
        return answer

    def tell(self, card):
        """To every member with a board connected that knows the kind, the one who pressed included: it may be on two boards.
        Nobody else is even kept an event for, since a board lists the cards when it connects."""
        for member in members(self.hub.data):
            if any("shared" in stream.features and not stream.closed for stream in self.hub.streams.get(member["id"], [])):
                self.hub.emit(member["id"], {"type": "shared", "card": card["id"], "rev": card["rev"], "stamp": card["stamp"]})

    def tidy(self, card_id):
        """Writes a card's versions anew when the file holds what no version needs any more: an erased one's text, or those
        beyond SUMMARIES_KEPT. The long copy is made without the lock. What was appended meanwhile follows under it, and when
        a version was erased or dropped meanwhile, it begins again."""
        while True:
            with self.hub.lock:
                versions = self.versions.get(card_id)
                if versions is None or versions.waste() <= 0:
                    return
                spans = dict(versions.spans)
                old = open(versions.path, "rb")
            new = versions.path.with_name(versions.path.name + "." + new_stamp() + ".tmp")
            try:
                placed = {}
                with old, open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as copy:
                    self.copy_versions(old, copy, spans, placed)
                with self.hub.lock:
                    if self.versions.get(card_id) is versions and all(versions.spans.get(number) == span for number, span in spans.items()):
                        with open(versions.path, "rb") as old, open(new, "ab") as copy:
                            self.copy_versions(old, copy, {number: span for number, span in versions.spans.items() if number not in spans}, placed)
                        os.replace(new, versions.path)
                        versions.spans, versions.size = placed, versions.path.stat().st_size
                        return
            finally:
                new.unlink(missing_ok=True)

    @staticmethod
    def copy_versions(old, copy, spans, placed):
        """Copies these lines, and notes in `placed` where each lies now."""
        for number, (start, length) in sorted(spans.items()):
            old.seek(start)
            placed[number] = (copy.tell(), length)
            copy.write(old.read(length) + b"\n")

    def remove_texts(self, card_id):
        for end in (".jsonl", ".versions.jsonl"):
            self.file_of(card_id, end).unlink(missing_ok=True)

    def settle(self):
        """After a member left: their cards have no owner, and what they had taken is ready again, with their name still
        on it."""
        with self.hub.lock:
            for card in list(self.cards.values()):
                changes = {}
                if card["owner"] and not self.hub.is_current(card["owner"]["id"]):
                    changes["owner"] = None
                if card["state"] == "taken" and not self.hub.is_current(card["taker"]["id"]):
                    changes["state"] = "ready"
                # The team keeps their work cards, and no title of a card that left with them. A link to a card of the backlog names a card of the team.
                links = [link if self.hub.is_current(link["member"]["id"]) or link.get("private") is True or link.get("label") == "backlog" else dict(link, private=True, card=None, label=None, title=None) for link in card["links"]]
                if links != card["links"]:
                    changes["links"] = links
                if changes:
                    self.save(card, None, **changes)

    # What members read.

    def shown_title(self, card):
        """The title of the version that is in use, or of the present one."""
        in_use = card.get("inUse")
        return self.versions[card["id"]].heads[in_use]["title"] if in_use and in_use != card["summary"]["version"] else card["summary"]["title"]

    def head(self, card):
        """A card in the list."""
        return dict({key: card[key] for key in ("id", "kind", "sort", "state", "rev", "stamp", "owner", "taker", "inUse", "createdBy", "createdAt", "updatedAt") if key in card},
                    title=self.shown_title(card), version=card["summary"]["version"], lines=len(self.chats[card["id"]]))

    def listed(self):
        with self.hub.lock:
            return {"cards": [self.head(card) for _, card in sorted(self.cards.items())] + [mark for _, mark in sorted(self.marks.items())]}

    def read(self, member, card_id, start, version):
        """GET /api/shared/card?id=&from=&version=: the card, its lines from number `from` on, at most SHARED_ANSWER_MAX bytes
        of them (`next` says where to go on), the numbers of all withdrawn lines, and one version of the summary when asked."""
        for number in (start, version):
            if number is not None and not re.fullmatch(r"[0-9]{1,6}", number):
                raise Refused(400, "from and version are numbers")
        if start is not None and int(start) < 1:
            raise Refused(400, "the first line is number 1")
        with self.hub.lock:
            if card_id in self.marks:
                return {"card": self.marks[card_id], "lines": [], "next": None, "withdrawn": []}
            card, versions = self.card(card_id), self.versions.get(card_id)
            shown = dict({key: value for key, value in card.items() if key != "presses"}, title=self.shown_title(card),
                         versions=[head for _, head in sorted(versions.heads.items())], lines=len(self.chats[card_id]))
            if "follows" in card:
                shown["follows"] = {member_id: on for member_id, on in card["follows"].items() if on or member_id == member["id"]}
            answer = {"card": shown, "lines": [], "next": None, "withdrawn": [line["n"] for line in self.chats[card_id] if "withdrawn" in line]}
            size = 0
            for line in self.chats[card_id]:
                if line["n"] < int(start or 1):
                    continue
                size += len(canonical(line))
                if answer["lines"] and size > SHARED_ANSWER_MAX:
                    answer["next"] = line["n"]
                    break
                answer["lines"].append(line)
            if version is not None:
                number = int(version)
                if number != card["summary"]["version"] and number not in versions.heads:
                    raise Refused(404, "no such version")
                answer["version"] = card["summary"] if number == card["summary"]["version"] else versions.whole(number)
            return answer

    def card(self, card_id):
        """The card, or 404 in the same words for one that is not there, was deleted, is another team's, or is no id at all."""
        card = self.cards.get(card_id) if isinstance(card_id, str) else None
        if card is None:
            raise Refused(404, "no such team card")
        return card

    # What members do: POST /api/shared/<act>, each a press with a client id (Hub.once).

    def press(self, member, act, body):
        acts = {"line": self.line, "withdraw": self.withdraw, "summary": self.summary, "suggest": self.suggest, "accept": self.accept, "decline": self.decline, "erase": self.erase, "state": self.state,
                "follow": self.follow, "take": self.take, "giveback": self.give_back, "done": self.done, "link": self.link, "unlink": self.unlink, "owner": self.hand_over, "delete": self.delete}

        def deliver():
            try:
                canonical(body)
            except UnicodeEncodeError:
                raise Refused(400, "a text holds half a character")
            if act == "create":
                return self.create(member, body)
            mark = self.marks.get(body["card"]) if act == "delete" and isinstance(body.get("card"), str) else None
            if mark and mark["deleted"]["by"]["id"] == member["id"]:
                self.remove_texts(mark["id"])  # the same press again, after a stop in the middle
                return {"card": mark["id"], "rev": mark["rev"], "stamp": mark["stamp"]}
            card = self.card(body.get("card"))
            done = next((one["answer"] for one in card["presses"] if (one["by"], one["id"]) == (member["id"], body["clientId"])), None)
            return done or acts[act](member, card, body)
        answer = self.hub.once(member["id"], body.get("clientId"), deliver)
        self.tidy(answer.get("card"))  # after an erasing: the answer goes out once the text is off the disk
        return answer

    def create(self, member, body):
        card_id, kind, sort = body["clientId"], body.get("kind"), body.get("sort")
        there = self.cards.get(card_id)
        if there and there["createdBy"]["id"] == member["id"]:
            return {"card": card_id, "rev": there["rev"], "stamp": there["stamp"]}  # the same press again
        # On a disk that ignores case two ids that differ only in it are one file. A record that was left out is in no list.
        if any(other.lower() == card_id.lower() for other in list(self.cards) + list(self.marks)) or self.file_of(card_id).exists():
            raise Refused(409, "a card with this id exists")
        if kind not in tuple(SHARED_STATES):
            raise Refused(400, "kind is " + ", ".join(SHARED_STATES))
        if (sort not in SORTS) if kind == "knowledge" else (sort is not None):
            raise Refused(400, "knowledge has a sort, the others none: " + ", ".join(SORTS))
        state = body.get("state", SHARED_STATES[kind][0])
        if state != SHARED_STATES[kind][0] and (kind, state) != ("backlog", "ready"):
            raise Refused(400, "only a backlog card is made in another state, idea or ready")
        at = now_text()
        summary = dict(self.content(kind, body), version=1, title=self.title(body.get("title")), by=person(member), at=at)
        card = {"id": card_id, "kind": kind, "state": state, "owner": person(member), "ownerAt": at, "createdBy": person(member), "createdAt": at, "updatedAt": at,
                "rev": 1, "stamp": new_stamp(), "summary": summary, "suggestions": [], "links": [], "taker": None, "outcome": None, "presses": []}
        if kind == "knowledge":
            card.update(sort=sort, state="waiting" if sort == "rule" else "in use", inUse=0 if sort == "rule" else 1)
        if len(self.cards) >= SHARED_CARDS_MAX:
            raise Refused(409, "a team holds at most " + str(SHARED_CARDS_MAX) + " cards: its owner or an admin can delete one")
        self.check_size(summary)
        self.check_room(card)
        self.tell(card)
        self.sizes[card_id] = [write_whole(self.file_of(card_id), canonical(card)), 0]
        self.cards[card_id], self.chats[card_id], self.versions[card_id] = card, [], Versions(self.file_of(card_id, ".versions.jsonl"), 1)
        return {"card": card_id, "rev": 1, "stamp": card["stamp"]}

    def delete(self, member, card, body):
        """The mark that stays takes the record's place, in one write, and the chat and the versions go after it."""
        self.check_owns(member, card)
        card_id = card["id"]
        mark = {"id": card_id, "kind": card["kind"], "rev": card["rev"] + 1, "stamp": new_stamp(), "deleted": {"by": person(member), "at": now_text()}}
        self.tell(mark)
        self.sizes[card_id] = [write_whole(self.file_of(card_id), canonical(mark)), 0]
        self.marks[card_id] = mark
        del self.cards[card_id], self.chats[card_id], self.versions[card_id]
        self.remove_texts(card_id)
        return {"card": card_id, "rev": mark["rev"], "stamp": mark["stamp"]}

    # The chat.

    def line(self, member, card, body):
        lines, press = self.chats[card["id"]], body["clientId"]
        same = next((line for line in lines if line["id"] == press), None)
        if same and same["by"]["id"] == member["id"]:
            return self.chat_answer(card, same)
        if same:
            raise Refused(409, "a line with this id exists")
        check_text(body.get("text"))
        names = body.get("names", [])
        if not is_texts(names) or not set(names) <= {m["id"] for m in members(self.hub.data)}:
            raise Refused(400, "names is a list of ids of members")
        if len(lines) >= SHARED_LINES_MAX:
            raise Refused(409, "a card holds at most " + str(SHARED_LINES_MAX) + " lines: go on on a new one")
        line = {"id": press, "n": lines[-1]["n"] + 1 if lines else 1, "rev": card["rev"] + 1, "stamp": new_stamp(), "by": person(member), "at": now_text(),
                "text": body["text"], "names": list(dict.fromkeys(names))}
        self.check_room(line)
        new = self.after_chat(card, line, line)
        self.tell(new)
        size = append_line(self.file_of(card["id"], ".jsonl"), canonical(line))
        self.keep_chat(new, lines + [line], size)
        return self.chat_answer(card, line)

    def withdraw(self, member, card, body):
        """Takes the text of a chat line away, or a suggestion: one's own, an admin anybody's. That a line was there stays."""
        if "suggestion" in body:
            wanted = self.suggestion(card, body, declined=True)
            self.check_withdraw(member, wanted)
            return self.save(card, member, body["clientId"], suggestions=[one for one in card["suggestions"] if one is not wanted])
        lines, number = self.chats[card["id"]], body.get("line")
        line = next((one for one in lines if one["n"] == number), None) if type(number) is int else None
        if line is None:
            raise Refused(404, "no such line")
        self.check_withdraw(member, line)
        if "withdrawn" in line:
            return self.chat_answer(card, line)
        gone = dict(line, rev=card["rev"] + 1, stamp=new_stamp(), text=None, names=[], withdrawn={"by": person(member), "at": now_text()})
        lines = [gone if one is line else one for one in lines]
        new = self.after_chat(card, gone, gone["withdrawn"])
        self.tell(new)
        self.keep_chat(new, lines, write_whole(self.file_of(card["id"], ".jsonl"), b"".join(canonical(one) + b"\n" for one in lines)))
        return self.chat_answer(card, gone)

    @staticmethod
    def after_chat(card, line, sign):
        """The card after a write of its chat alone, as `load` reads it. `sign` says who wrote, and when."""
        owns = card["owner"] and card["owner"]["id"] == sign["by"]["id"]
        return dict(card, rev=line["rev"], stamp=line["stamp"], updatedAt=sign["at"], ownerAt=sign["at"] if owns else card["ownerAt"])

    def keep_chat(self, card, lines, size):
        self.cards[card["id"]], self.chats[card["id"]], self.sizes[card["id"]][1] = card, lines, size

    @staticmethod
    def chat_answer(card, line):
        return {"card": card["id"], "rev": line["rev"], "stamp": line["stamp"], "n": line["n"]}

    @staticmethod
    def check_withdraw(member, written):
        if written["by"]["id"] != member["id"] and not member["admin"]:
            raise Refused(403, "only " + written["by"]["name"] + " or an admin withdraws this")

    # The summary, its versions, and the suggestions for it.

    def summary(self, member, card, body):
        """The next version. With `erase` the replaced one is not kept, for a text that must not stay anywhere."""
        erase = body.get("erase", False)
        if not isinstance(erase, bool):
            raise Refused(400, "erase is true or false")
        self.check_owns(member, card) if erase else self.check_leads(member, card)
        self.check_version(card, body)
        content = dict(self.content(card["kind"], body), title=self.title(body["title"]) if "title" in body else card["summary"]["title"])
        if len(canonical(content)) >= len(canonical({key: card["summary"][key] for key in content})):
            self.check_room(content)
        return self.new_version(member, card, body, content, person(member), erase=erase)

    def suggest(self, member, card, body):
        """A member has one suggestion waiting on a card: a new one takes its place. Its id is made of the member and the press,
        so that nobody can put another text under an id that the owner has read."""
        version = body.get("version")
        if type(version) is not int or not 1 <= version <= card["summary"]["version"]:
            raise Refused(400, "version is the number of the summary the change began from")
        content = dict(self.content(card["kind"], body), title=self.title(body["title"]) if "title" in body else None)
        self.check_size(dict(content, title=content["title"] or card["summary"]["title"]))
        wanted = dict(content, id=token_hash(member["id"] + "/" + body["clientId"])[:32], by=person(member), at=now_text(), version=version)
        before = next((one for one in card["suggestions"] if one["by"]["id"] == member["id"]), None)
        if before is None or len(canonical(wanted)) >= len(canonical(before)):
            self.check_room(wanted)
        others = [one for one in card["suggestions"] if one is not before]
        return self.save(card, member, body["clientId"], {"suggestion": wanted["id"]}, suggestions=others + [wanted])

    def accept(self, member, card, body):
        """The suggestion becomes the summary's next version. Its writer stays that version's author. It takes no more room than
        before: the suggestion leaves the record."""
        self.check_leads(member, card)
        wanted = self.suggestion(card, body)
        self.check_version(card, body)
        content = dict({key: wanted[key] for key in ("text", "blocks") if key in wanted}, title=wanted["title"] or card["summary"]["title"], takenOverBy=person(member))
        return self.new_version(member, card, body, content, wanted["by"], suggestions=[one for one in card["suggestions"] if one is not wanted])

    def decline(self, member, card, body):
        """"No, thanks" to a suggestion (0.59.0). It stays as its writer's, with who said so in `declined`, so that they see it, until they
        withdraw it or suggest another."""
        self.check_leads(member, card)
        wanted = self.suggestion(card, body)
        said = dict(wanted, declined={"by": person(member), "at": now_text()})
        return self.save(card, member, body["clientId"], suggestions=[said if one is wanted else one for one in card["suggestions"]])

    def new_version(self, member, card, body, content, author, erase=False, **changes):
        present = card["summary"]
        number = present["version"] + 1
        changes["summary"] = dict(content, version=number, by=author, at=now_text())
        self.check_size(changes["summary"])
        if card["kind"] == "knowledge" and card["state"] == "in use":
            if card["sort"] == "rule":
                changes["state"] = "waiting"  # for a second yes to this version. `inUse` still names the one before
            else:
                changes["inUse"] = number
        if erase and card.get("inUse") == present["version"] and "inUse" not in changes:
            changes["inUse"] = 0
        answer = self.save(card, member, body["clientId"], {"version": number}, older=self.erased(member, present) if erase else present, **changes)
        if card["kind"] != "knowledge":
            versions = self.versions[card["id"]]
            for old in sorted(versions.heads)[:-SUMMARIES_KEPT]:
                versions.drop(old)
        return answer

    @staticmethod
    def erased(member, version):
        """What stays of a version: its number, its author, and who erased it."""
        return {"version": version["version"], "title": None, "by": version["by"], "at": version["at"], "erased": {"by": person(member), "at": now_text()}}

    def erase(self, member, card, body):
        """Takes the text and the title of an older version away. A rule of which it was in use has none in use then."""
        self.check_owns(member, card)
        number = body.get("version")
        if type(number) is int and number == card["summary"]["version"]:
            raise Refused(409, "that is the present version: replace it with another text and `erase`")
        old = self.versions[card["id"]].heads.get(number) if type(number) is int else None
        if old is None:
            raise Refused(404, "no such version")
        changes = {"inUse": 0} if card.get("inUse") == number else {}
        return self.save(card, member, body["clientId"], {"version": number}, older=None if "erased" in old else self.erased(member, old), **changes)

    @staticmethod
    def suggestion(card, body, declined=False):
        """The suggestion the body names. One that was declined is there for its writer alone, who may still withdraw it (`declined`)."""
        found = next((one for one in card["suggestions"] if one["id"] == body.get("suggestion")), None)
        if found is None:
            raise Refused(404, "no such suggestion: it was replaced, taken over or withdrawn")
        if "declined" in found and not declined:
            raise Refused(409, found["declined"]["by"]["name"] + " said no to it already")
        return found

    # The states.

    def state(self, member, card, body):
        """Closes a discussion and opens it again, makes an idea ready and back, and sets knowledge in use or old. Taking a
        backlog card and what follows from it have acts of their own."""
        kind, now, wanted = card["kind"], card["state"], body.get("state")
        if wanted not in SHARED_STATES[kind] or wanted in ("taken", "done"):
            raise Refused(400, "the state of this card is " + ", ".join(state for state in SHARED_STATES[kind] if state not in ("taken", "done")))
        changes = {"state": wanted}
        if wanted == now:
            raise Refused(409, "it is " + now + " already")
        if kind == "discussion" and wanted == "closed":
            self.check_leads(member, card)
            changes["outcome"] = " ".join(body["outcome"].split()) if isinstance(body.get("outcome"), str) else ""
            if not 1 <= len(changes["outcome"]) <= OUTCOME_MAX:
                raise Refused(400, "closing takes one sentence, what came out, of at most " + str(OUTCOME_MAX) + " characters")
        elif kind == "backlog":
            if now == "taken":
                raise Refused(409, card["taker"]["name"] + " has it since " + card["taker"]["at"], taker=card["taker"])
            changes["taker"] = None
        elif kind == "knowledge":
            rule = card["sort"] == "rule"
            if wanted == "in use" and now == "waiting":
                return self.second_yes(member, card, body)
            if wanted == "waiting" and (now != "old" or not rule):
                raise Refused(409, "only an old rule goes back to waiting")
            if wanted == "in use" and rule:
                raise Refused(409, "an old rule needs a second yes again: its owner sets it to waiting first")
            self.check_leads(member, card)
            changes["inUse"] = card["summary"]["version"] if wanted == "in use" else 0
            if wanted == "waiting":
                changes["summary"] = {key: value for key, value in card["summary"].items() if key != "yes"}  # it was for the time before
        return self.save(card, member, body["clientId"], **changes)

    def second_yes(self, member, card, body):
        """A rule is in use once somebody other than the author of this version said yes to it. The yes names the version, so
        that it never counts for a text its giver has not read."""
        if card["summary"]["by"]["id"] == member["id"]:
            raise Refused(403, "the second yes comes from somebody else than the author of this version")
        self.check_version(card, body)
        summary = dict(card["summary"], yes=dict(person(member), at=now_text()))
        return self.save(card, member, body["clientId"], state="in use", inUse=summary["version"], summary=summary)

    # The backlog.

    def take(self, member, card, body):
        """The first one gets it. Whoever finished it may take it again: their work card was opened again."""
        taker = card["taker"]
        self.check_backlog(card)
        if card["state"] == "taken" and taker["id"] != member["id"]:
            raise Refused(409, taker["name"] + " has it since " + taker["at"], taker=taker)
        if card["state"] == "idea" or (card["state"] == "done" and taker["id"] != member["id"]):
            raise Refused(409, "it is " + card["state"] + ", not ready")
        taker = taker if card["state"] == "taken" else dict(person(member), at=now_text())
        return self.save(card, member, body["clientId"], {"state": "taken", "taker": taker}, state="taken", taker=taker)

    def give_back(self, member, card, body):
        self.check_has_it(member, card)
        return self.save(card, member, body["clientId"], state="ready", taker=None)

    def done(self, member, card, body):
        self.check_has_it(member, card)
        return self.save(card, member, body["clientId"], state="done")

    @staticmethod
    def check_backlog(card):
        if card["kind"] != "backlog":
            raise Refused(409, "only a backlog card is taken, given back or done")

    def check_has_it(self, member, card):
        """The one who took it, or anybody when that one left the team: the card is ready then, with their name on it."""
        self.check_backlog(card)
        taker = card["taker"]
        if card["state"] not in ("taken", "ready") or taker is None:
            raise Refused(409, "nobody has it")
        if taker["id"] != member["id"] and self.hub.is_current(taker["id"]):
            raise Refused(403, taker["name"] + " has it since " + taker["at"])

    # Work cards, and the ownership.

    def link(self, member, card, body):
        """A member's own work card on the team card, or its news. Of a private one the state alone is kept: not even its id,
        which may say what it is about. So a link has an id of its own, which the member's board makes up."""
        link_id, private = body.get("link"), body.get("private", False)
        if not isinstance(link_id, str) or not CLIENT_ID.fullmatch(link_id):
            raise Refused(400, "link is an id of 8 to 64 letters, digits, - or _")
        there = next((one for one in card["links"] if one["id"] == link_id), None)
        if there and there["member"]["id"] != member["id"]:
            raise Refused(403, "that is a work card of " + there["member"]["name"])
        if there is None and card["kind"] == "backlog" and (card["taker"] is None or card["taker"]["id"] != member["id"]):
            raise Refused(403, "a backlog card gets the work card of the one who took it")
        if not isinstance(private, bool) or not is_text(body.get("state"), 20):
            raise Refused(400, "a work card has a state, a text of at most 20 characters, and is private or not")
        link = {"id": link_id, "member": person(member), "card": None, "label": None, "title": None, "state": body["state"], "private": private, "at": now_text()}
        if not private:
            link.update(card=body.get("workCard"), label=body.get("label"), title=body.get("title"))
            if not (isinstance(link["card"], str) and CARD_ID.fullmatch(link["card"]) and is_text(link["label"], 20) and is_text(link["title"], TITLE_MAX)):
                raise Refused(400, "a work card that is not private has workCard, label and title")
        if there is None and len(card["links"]) >= SHARED_LINKS_MAX:
            raise Refused(409, "a card holds at most " + str(SHARED_LINKS_MAX) + " work cards")
        if there is None or len(canonical(link)) >= len(canonical(there)):
            self.check_room(link)
        return self.save(card, member, body["clientId"], links=[link if one is there else one for one in card["links"]] + ([] if there else [link]))

    def unlink(self, member, card, body):
        """Takes a work card off: the one who linked it, the owner of the team card, or an admin."""
        there = next((one for one in card["links"] if one["id"] == body.get("link")), None)
        if there is None:
            raise Refused(404, "no such work card")
        if there["member"]["id"] != member["id"]:
            self.check_owns(member, card)
        return self.save(card, member, body["clientId"], links=[one for one in card["links"] if one is not there])

    def hand_over(self, member, card, body):
        self.check_leads(member, card)
        to = next((m for m in members(self.hub.data) if m["id"] == body.get("to")), None)
        if to is None:
            raise Refused(400, "to is the id of a member")
        return self.save(card, member, body["clientId"], owner=person(to), ownerAt=now_text())

    # Checks.

    @staticmethod
    def check_owns(member, card):
        """For what cannot be undone: the owner or an admin, however long the owner was silent."""
        if not member["admin"] and (card["owner"] is None or card["owner"]["id"] != member["id"]):
            raise Refused(403, "this is for the card's owner or an admin")

    @staticmethod
    def check_leads(member, card):
        """Refuses unless the member owns the card, or its owner left or gave no sign for OWNER_SILENT_SECONDS."""
        owner = card["owner"]
        if owner is None or owner["id"] == member["id"]:  # none once the owner left (settle)
            return
        last = parse_time(card["ownerAt"])
        if last and (datetime.now(timezone.utc) - last).total_seconds() < OWNER_SILENT_SECONDS:
            raise Refused(403, "this is for " + owner["name"] + ", who owns the card, or for everybody after " + str(OWNER_SILENT_SECONDS // 86400) + " days without a sign of " + owner["name"])

    @staticmethod
    def check_version(card, body):
        """Refuses a change that began from another version than the present one, and gives that one along."""
        if type(body.get("version")) is not int or body["version"] != card["summary"]["version"]:
            raise Refused(409, "the summary has changed: it is version " + str(card["summary"]["version"]) + " now", present=card["summary"])

    @staticmethod
    def title(title):
        title = " ".join(title.split()) if isinstance(title, str) else ""
        if not 1 <= len(title) <= TITLE_MAX:
            raise Refused(400, "a card needs a title of 1 to " + str(TITLE_MAX) + " characters")
        return title

    @staticmethod
    def content(kind, body):
        """What a summary holds: an entry of knowledge a text, which the hub never looks into, the others blocks."""
        if kind == "knowledge":
            if not isinstance(body.get("text"), str) or not body["text"].strip():
                raise Refused(400, "an entry of knowledge needs its text")
            return {"text": body["text"]}
        blocks = body.get("blocks")
        if not isinstance(blocks, list) or len(blocks) > BLOCKS_MAX:
            raise Refused(400, "blocks is a list of at most " + str(BLOCKS_MAX) + " blocks")
        for block in blocks:
            problem = block_problem(block)
            if problem:
                raise Refused(400, problem)
        return {"blocks": blocks}

    @staticmethod
    def check_size(summary):
        """What a summary holds, with its title. The links have a limit of their own, so that nobody can fill the owner's room
        with them."""
        size = len(canonical({key: summary[key] for key in ("title", "text", "blocks") if key in summary}))
        if size > CARD_MAX:
            raise Refused(413, "the title and the summary come to " + kb(size) + ", at most " + kb(CARD_MAX))

    def check_room(self, added):
        """Refuses what would grow the files of the team's cards beyond their limit. Acts that make something smaller do not ask,
        and neither do closing, taking and the like."""
        used = sum(record + chat for record, chat in self.sizes.values()) + sum(versions.size for versions in self.versions.values())
        if used + len(canonical(added)) > SHARED_BYTES_MAX:
            raise Refused(413, "the cards of a team hold at most " + kb(SHARED_BYTES_MAX) + " with their chats and versions, and these are full: a card can be deleted, an old version erased")


# The team's morning overview (0.65.0): one text a day for the whole team, written by the agent of one member who allowed it.

OVERVIEW_MINUTES = 20                   # a board has the task this long
OVERVIEW_FIRST_SECONDS = 120            # so long only the member who wrote longest ago is asked, then anybody
OVERVIEW_TRIES = 3                      # after so many failed tries there is none that day
OVERVIEW_DAYS_KEPT = 7
OVERVIEW_CARDS_MAX = 60
OVERVIEW_BYTES_MAX = 40000              # bytes of the input as JSON
OVERVIEW_FIELD_MAX = 600                # characters of each text of a card in the input
OVERVIEW_LINES_MAX = 10
OVERVIEW_LINE_MAX = 300
OVERVIEW_LATE_SECONDS = 86400           # a change made this long before the last overview, which came here only after it, is new too
OVERVIEW_FILE = "overview.json"
OVERVIEW_NOTHING = "No card the team shares has changed since the last overview."
OVERVIEW_UNREADABLE = "The cards that changed since the last overview could not be read."
OVERVIEW_KEY = re.compile(r"[0-9a-f]{32}")
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
# A web address, an address of a mail, or a place on a computer. The overview is plain text, so a line with one is left out.
LINK_OR_PATH = re.compile(r"://|\bhttps?:|\bwww\.|\bmailto:|\S@\S+\.\w|\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|dev|ai|app|co|info|biz|xyz|eu|uk|de|fr|es|nl|ch|il|ru|cn|jp|br|link|site|online)\b(?!\.\w)"
                          r"|(?:^|[\s(\"'])(?:~|\.{1,2})?/[\w.~-]+|\b[A-Za-z]:\\|\\\\\w|\b[\w-]+(?:\.[\w-]+)+/\S", re.IGNORECASE)
ONLY_FOR_YOU = re.compile(r"[\W_]*only for you\b", re.IGNORECASE)  # each board adds a part of this name, from the person's own agent

VARIATION = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef]")
EMPTY_LETTERS = "\u115f\u1160\u3164\uffa0"  # letters by name that show as nothing
MARKS_MAX = 3


def clock_now():
    return datetime.now(timezone.utc)


def zone_named(name):
    """The zone, or None when this machine does not know it."""
    try:
        from zoneinfo import ZoneInfo
        return timezone.utc if name == "UTC" else ZoneInfo(name)
    except Exception:
        return None


def plain_line(text):
    """The text on one line, without the marks no one sees that turn or hide letters, and with at most MARKS_MAX strokes on a letter. "" when nothing of it can be read."""
    kept, marks = [], 0
    for letter in text:
        marks = marks + 1 if unicodedata.category(letter) in ("Mn", "Me") else 0
        if marks <= MARKS_MAX and not VARIATION.match(letter):
            kept.append(letter if letter.isprintable() else " ")
    line = " ".join("".join(kept).split())
    return line if any(letter.isalnum() and letter not in EMPTY_LETTERS for letter in line) else ""


def cut_field(text):
    return text if len(text) <= OVERVIEW_FIELD_MAX else text[:OVERVIEW_FIELD_MAX - 1].rstrip() + "…"


class TeamOverviews:
    """The team's morning overview, in overview.json of the team's folder, which a hub before 0.65.0 leaves alone:

      on, at, days ("weekdays" or "daily"), zone, zoneBy   when it comes. `zoneBy` is the member whose zone it is
      notBefore      no task before this time: the first one due after the first yes, or after an admin turned it on
      writers        {member id: since when they allow their agent to write}, each by a press on their own page
      wrote          {member id: when they last wrote}
      today          {day, tries, freedAt, failed: [{by, at, why}], out: [member ids that pressed Stop]}
      task           {day, member, name, key, at, until, visibilityAt, since, from, leftOut, cards: {name in the input: {member, id, name, label}}}
      readUpTo       when the cards of the last overview were read
      overviews      of the last 7 days, oldest first: {day, over, at, by, from, leftOut, key, visibilityAt, lines: [{text, cards}], removed}, where `over` is
                     the end of that day in the zone of then, so that another zone brings no second one

    A day has one overview: a task is given only for a day that has none, to one board at a time, and only the key of that
    task brings one. The board makes the key, and the hub keeps its hash, so that a board whose answer was lost asks again.
    All times are the hub's. The file is read at every request, under the hub's lock."""

    def __init__(self, hub):
        self.hub, self.path = hub, hub.data / OVERVIEW_FILE

    # What is kept.

    def read(self):
        """The file's content, with every part there, and without what is over: a task out of time, members who left, and lines on
        cards the team does not see any more."""
        kept = read_json(self.path)
        kept = kept if isinstance(kept, dict) else {}
        found = {"on": kept.get("on") is not False, "at": kept.get("at") or "09:00", "days": kept.get("days") or "weekdays", "zone": kept.get("zone"), "zoneBy": kept.get("zoneBy"),
                 "notBefore": kept.get("notBefore"), "writers": kept.get("writers") or {}, "wrote": kept.get("wrote") or {}, "today": kept.get("today") or {}, "task": kept.get("task"),
                 "readUpTo": kept.get("readUpTo"), "overviews": kept.get("overviews") or []}
        before = canonical(found)
        self.settle(found)
        if kept and canonical(found) != before:  # a team in which nobody ever allowed it has no file
            self.save(found)
        return found

    def save(self, found):
        write_json(self.path, found)

    def settle(self, found):
        now, people = clock_now(), {m["id"]: m for m in members(self.hub.data) if self.hub.is_current(m["id"])}
        found["writers"] = {member_id: since for member_id, since in found["writers"].items() if member_id in people}
        today = self.today(found, now)
        if found["today"].get("day") != today:
            found["today"] = {"day": today, "tries": 0, "freedAt": None, "failed": [], "out": []}
        task = found["task"]
        if task and (task["member"] not in found["writers"] or not found["on"]):
            self.free(found, None)
        elif task and not timedelta(0) < parse_time(task["until"]) - now <= timedelta(minutes=OVERVIEW_MINUTES):  # also after a changed clock
            self.free(found, "time")
        # What lies far ahead was written while this machine's clock was wrong.
        oldest, newest = [(date.fromisoformat(today) + timedelta(days=days)).isoformat() for days in (1 - OVERVIEW_DAYS_KEPT, OVERVIEW_DAYS_KEPT)]
        found["overviews"] = [one for one in found["overviews"] if oldest <= one["day"] <= newest]
        if found["notBefore"] and parse_time(found["notBefore"]) > now + timedelta(days=OVERVIEW_DAYS_KEPT):
            found["notBefore"] = None
        self.without_hidden(found)

    def without_hidden(self, found):
        """Takes away for good the lines that name a card the team does not see any more, and every line written under another
        visibility of the team."""
        if not any(one["lines"] for one in found["overviews"]):
            return
        shown, visibility_at = self.shown_cards(), team_info(self.hub.data).get("visibilityAt")
        for one in found["overviews"]:
            if not one["lines"]:
                continue
            left = [] if one["visibilityAt"] != visibility_at else [line for line in one["lines"] if all((card["member"], card["id"]) in shown for card in line["cards"])]
            if len(left) < len(one["lines"]):
                one["lines"] = left
                if not left:
                    one["removed"] = {"by": None, "at": utc_text(clock_now())}

    def shown_cards(self):
        return {(owner["id"], card_id) for owner, card_id, _ in self.hub.visible()}

    def free(self, found, why):
        """Takes the task back. `why`: "time" or "error" count as a failed try; None does not."""
        task, found["task"] = found["task"], None
        if why is None or task["day"] != found["today"]["day"]:
            return
        today = found["today"]
        today.update(tries=today["tries"] + 1, freedAt=utc_text(clock_now()), failed=today["failed"] + [{"by": {"id": task["member"], "name": task["name"]}, "at": utc_text(clock_now()), "why": why}])

    # When.

    def zone(self, found):
        """(its name, the zone). Until an admin sets the time it is the first admin's."""
        for name in (found["zone"], next((m.get("timeZone") for m in members(self.hub.data) if m["admin"] and m.get("timeZone")), None)):
            zone = zone_named(name) if name else None
            if zone is not None:
                return name, zone
        return "UTC", timezone.utc

    def today(self, found, now):
        return now.astimezone(self.zone(found)[1]).date().isoformat()

    def due_at(self, found, day):
        """When the overview of this day is due, in UTC, or None on a day without one."""
        if found["days"] == "weekdays" and day.weekday() > 4:
            return None
        hour, minute = map(int, found["at"].split(":"))
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=self.zone(found)[1]).astimezone(timezone.utc)

    def next_due(self, found, after):
        """The first time after this moment that an overview is due, one that has its day already left out."""
        if found["overviews"]:
            after = max(after, parse_time(found["overviews"][-1]["over"]) - timedelta(seconds=1))
        day = after.astimezone(self.zone(found)[1]).date()
        times = [self.due_at(found, day + timedelta(days=n)) for n in range(9)]
        return next(at for at in times if at is not None and at > after)

    def written_today(self, found, now):
        """Whether today has its overview, a removed one too. A later day that has one counts as well: then the clock was set back."""
        return any(one["day"] >= found["today"]["day"] or now < parse_time(one["over"]) for one in found["overviews"])

    def due_since(self, found, now):
        """Since when the task of today waits for a board, or None: not due yet, written, out of tries, or being written."""
        at = self.due_at(found, date.fromisoformat(found["today"]["day"]))
        if not found["on"] or not found["writers"] or found["task"] or at is None or now < at or self.written_today(found, now) or found["today"]["tries"] >= OVERVIEW_TRIES:
            return None
        not_before = parse_time(found["notBefore"]) if found["notBefore"] else None
        if not_before and now < not_before:
            return None
        return max(filter(None, (at, not_before, parse_time(found["today"]["freedAt"]) if found["today"]["freedAt"] else None)))

    def asked(self, found, member_id, now):
        """Whether this member's board may take the task now: at first only that of the member who wrote longest ago, among those open."""
        since, out = self.due_since(found, now), found["today"]["out"]
        if since is None or member_id not in found["writers"] or member_id in out:
            return False
        if now - since >= timedelta(seconds=OVERVIEW_FIRST_SECONDS):
            return True
        failed = [one["by"]["id"] for one in found["today"]["failed"]]
        here = [other for other in found["writers"] if other not in out and (other == member_id or any(not stream.closed for stream in self.hub.streams.get(other, [])))]
        return member_id == min(here, key=lambda other: (failed.count(other), found["wrote"].get(other) or "", found["writers"][other], other))

    # What a member's board is told.

    def view(self, member):
        with self.hub.lock:
            found, now = self.read(), clock_now()
            zone, task, today = self.zone(found)[0], found["task"], found["today"]
            names = {m["id"]: m["name"] for m in members(self.hub.data)}
            coming = self.coming(found, now)
            view = {"on": found["on"], "at": found["at"], "days": found["days"], "zone": zone, "zoneBy": names.get(found["zoneBy"]),
                    "writers": [{"id": member_id, "name": names[member_id]} for member_id in sorted(found["writers"], key=names.get)], "mine": member["id"] in found["writers"], "wroteAt": found["wrote"].get(member["id"]),
                    "today": today["day"], "state": self.state(found, now, coming), "next": utc_text(coming), "asked": self.asked(found, member["id"], now), "writing": None, "failed": today["failed"],
                    "overviews": []}
            if not found["on"]:
                return view
            if task:
                view["writing"] = {"by": {"id": task["member"], "name": task["name"]}, "at": task["at"], "cards": task["from"]}
            fields = ("day", "at", "by", "from", "leftOut", "lines", "removed")
            view["overviews"] = [{key: one.get(key) for key in fields} for one in found["overviews"][::-1]]  # all that are kept: the digests of those days follow them
            return view

    def coming(self, found, now):
        """When the next one is due."""
        not_before = parse_time(found["notBefore"]) if found["notBefore"] else now
        return not_before if not_before > now else self.next_due(found, now)

    def state(self, found, now, coming):
        """What the team's page says of today: off, nobody (may write), written, removed, writing, ended (out of tries, or everybody who may write stopped it), waiting (for a board), before (it comes later today) or none."""
        today = found["today"]
        if not found["on"] or not found["writers"]:
            return "nobody" if found["on"] else "off"
        if found["task"]:
            return "writing"
        if self.written_today(found, now):
            last = found["overviews"][-1]
            return "removed" if not last["lines"] else "written"
        if today["tries"] >= OVERVIEW_TRIES or set(found["writers"]) <= set(today["out"]):
            return "ended"
        if self.due_since(found, now) is not None:
            return "waiting"
        return "before" if self.today(found, coming) == today["day"] else "none"

    # What a member does.

    def press(self, member, act, body):
        with self.hub.lock:
            self.hub.still_here(member["id"])
            if act == "settings":
                still_admin(self.hub.data, member)
            answer = {"allow": self.allow, "take": self.take, "stop": self.stop, "save": self.bring, "remove": self.remove, "settings": self.change}[act](member, self.read(), body)
            return dict(answer or {}, overview=self.view(member))

    def allow(self, member, found, body):
        """The member's own yes, or its end, from a press on their page. The first yes of a team starts the overviews, from the next time on."""
        if not isinstance(body.get("on"), bool):
            raise Refused(400, "on is true or false")
        if not body["on"]:
            found["writers"].pop(member["id"], None)
            if found["task"] and found["task"]["member"] == member["id"]:
                self.free(found, None)
        elif member["id"] not in found["writers"]:
            if not found["writers"]:
                self.settle_time(found)
            found["writers"][member["id"]] = utc_text(clock_now())
        self.save(found)

    def settle_time(self, found):
        """The next overview comes at the next time from now on, and in the zone of an admin."""
        if not found["zone"]:
            admin = next((m for m in members(self.hub.data) if m["admin"] and zone_named(m.get("timeZone") or "")), None)
            found.update(zone=self.zone(found)[0], zoneBy=admin["id"] if admin else None)
        found["notBefore"] = utc_text(self.next_due(found, clock_now()))

    def change(self, member, found, body):
        """An admin sets when it comes ({at, days, zone}), or turns it off or on for the team ({on}). Off takes the texts away. The
        members' own choices stay."""
        if set(body) - {"on", "at", "days", "zone"} or not isinstance(body.get("on", True), bool) or not CLOCK.fullmatch(str(body.get("at", "09:00"))) or body.get("days", "daily") not in ("weekdays", "daily"):
            raise Refused(400, "the settings are on (true or false), at (HH:MM), days (weekdays or daily) and zone")
        if "zone" in body and (not isinstance(body["zone"], str) or zone_named(body["zone"]) is None):
            raise Refused(400, "the team server does not know the time zone " + str(body["zone"])[:60])
        waits = found["notBefore"] and parse_time(found["notBefore"]) > clock_now() or body.get("on") is True and not found["on"]
        found.update(body, **({"zoneBy": member["id"]} if "zone" in body else {}))
        if not found["on"]:
            for one in found["overviews"]:
                if one["lines"]:
                    one.update(lines=[], removed={"by": {"id": member["id"], "name": member["name"]}, "at": utc_text(clock_now())})
        if waits:
            self.settle_time(found)
        self.settle(found)
        self.save(found)

    @staticmethod
    def hashed(key):
        if not isinstance(key, str) or not OVERVIEW_KEY.fullmatch(key):
            raise Refused(400, "key is 32 of 0 to 9 and a to f, made by the board")
        return token_hash(key)

    def take(self, member, found, body):
        """Gives this board the task and what the overview is written from. The same key gets the same task again."""
        key, now = self.hashed(body.get("key")), clock_now()
        task = found["task"]
        if not (task and task["key"] == key and task["member"] == member["id"]):
            if member["id"] not in found["writers"]:
                raise Refused(403, "this member has not allowed their agent to write the team's overview")
            if not self.asked(found, member["id"], now):
                raise Refused(409, "there is no overview for this board to write now")
            since = self.since(found, now)
            cards, moved = self.input(since)
            if not cards:
                self.keep(found, {"day": found["today"]["day"], "key": key, "from": 0, "leftOut": 0, "at": utc_text(clock_now())}, None, [{"text": OVERVIEW_UNREADABLE if moved else OVERVIEW_NOTHING, "cards": []}])
                return {"nothing": True}
            task = found["task"] = {"day": found["today"]["day"], "member": member["id"], "name": member["name"], "key": key, "at": utc_text(now), "until": utc_text(now + timedelta(minutes=OVERVIEW_MINUTES)),
                                    "visibilityAt": team_info(self.hub.data).get("visibilityAt"), "since": utc_text(since), "from": len(cards), "leftOut": moved - len(cards), "cards": {name: place for name, place, _ in cards}}
            self.save(found)
        else:
            names = {(place["member"], place["id"]): name for name, place in task["cards"].items()}
            cards = [(names[owner["id"], card_id], None, self.entry(names[owner["id"], card_id], owner, card_id, entry, parse_time(task["since"]))) for owner, card_id, entry in self.hub.visible() if (owner["id"], card_id) in names]
        return {"input": {"day": task["day"], "cards": [said for _, _, said in cards if said is not None], "leftOut": task["leftOut"]}}

    @staticmethod
    def since(found, now):
        """The cards that moved from here on are new: since the last overview read them, but at most as many days as overviews are kept. For the first one, since yesterday."""
        read = parse_time(found["readUpTo"]) if found["readUpTo"] else None
        return max(read, now - timedelta(days=OVERVIEW_DAYS_KEPT)) if read and read <= now else now - timedelta(days=1)

    def input(self, since):
        """([(name in the input, where the card is, what is said of it)], how many cards moved since the last overview): those with open questions first, then the
        newest, as many as there is room for. Only cards every member can see, as every member sees them, and nothing of the discussions."""
        moved = []
        for owner, card_id, entry in self.hub.visible():
            try:
                effective, received = parse_time(entry["effectiveAt"]), parse_time(entry["receivedAt"])
                if effective >= since or received >= since and effective >= since - timedelta(seconds=OVERVIEW_LATE_SECONDS):
                    moved.append((entry["card"]["asks"] > 0, effective, owner, card_id, entry))
            except (TypeError, ValueError, KeyError, AttributeError) as error:
                self.unreadable(card_id, error)
        moved.sort(key=lambda card: card[:2], reverse=True)
        cards, room = [], OVERVIEW_BYTES_MAX - 200
        for _, _, owner, card_id, entry in moved[:OVERVIEW_CARDS_MAX]:
            name = "c" + str(len(cards) + 1)
            said = self.entry(name, owner, card_id, entry, since)
            if said is None:
                continue
            room -= len(json.dumps(said, ensure_ascii=False).encode("utf-8")) + 2
            if room < 0:
                break
            cards.append((name, {"member": owner["id"], "id": card_id, "name": owner["name"], "label": entry["card"]["label"]}, said))
        return cards, len(moved)

    @staticmethod
    def unreadable(card_id, error):
        print("river hub: the card " + card_id + " is left out of the team's overview: " + repr(error), file=sys.stderr, flush=True)

    def entry(self, name, owner, card_id, entry, since):
        """What is said of this card, or None when it cannot be read: one broken card never stops the overview."""
        try:
            return self.described(name, owner, entry["card"], since)
        except (TypeError, ValueError, KeyError, AttributeError) as error:
            self.unreadable(card_id, error)
            return None

    @staticmethod
    def described(name, owner, card, since):
        waits_on = card["blocked"] if card["state"] == "blocked" else card["waitingOn"] if card["state"] == "parked" else None
        times = [(parse_time(decision["at"]) if decision["at"] else None, decision) for decision in card["decisions"]]  # a board may send any text as the time
        decided = [decision["title"] + ": " + decision["choice"] for at, decision in times if at is not None and at >= since]
        texts = {"title": card["title"], "summary": card["summary"], "news": card["news"], "next": card["next"], "waitsOn": waits_on, "board": card.get("area"), "deadline": card.get("deadline"),
                 "decided": "; ".join(decided)}
        return dict({"card": name, "owner": owner["name"], "state": "waits for " + owner["name"] if card["state"] == "you" else card["state"], "openQuestions": card["asks"]},
                    **{key: cut_field(text) for key, text in texts.items() if text})

    def stop(self, member, found, body):
        """The board gives the task back: "stopped" by the person, who is not asked again that day, or after an "error"."""
        task, why = found["task"], body.get("why")
        if why not in ("stopped", "error"):
            raise Refused(400, "why is stopped or error")
        if task and task["key"] == self.hashed(body.get("key")) and task["member"] == member["id"]:
            if why == "stopped":
                found["today"]["out"].append(member["id"])
                found["today"]["freedAt"] = utc_text(clock_now())
            self.free(found, "error" if why == "error" else None)
            self.save(found)

    def bring(self, member, found, body):
        """The overview, as [{text, cards: [names in the input]}]. Only the key of the present task brings one, and only while its member allows it."""
        key, task = self.hashed(body.get("key")), found["task"]
        if any(one.get("key") == key for one in found["overviews"]):
            return  # it came before, and only the answer was lost
        if not task or task["key"] != key or task["member"] != member["id"]:
            raise Refused(409, "this task is over: the overview comes from another board, or not at all")
        if task["visibilityAt"] != team_info(self.hub.data).get("visibilityAt"):
            self.free(found, None)
            self.save(found)
            raise Refused(409, "the team's visibility changed meanwhile")
        lines = self.good_lines(body.get("lines"), task["cards"])
        if not lines:
            self.free(found, "error")
            self.save(found)
            raise Refused(422, "the overview has no line that is plain text of at most " + str(OVERVIEW_LINE_MAX) + " characters and names a card it was written from")
        found["task"] = None
        found["wrote"][member["id"]] = utc_text(clock_now())
        self.keep(found, task, {"id": member["id"], "name": member["name"]}, lines)

    def good_lines(self, lines, cards):
        """The lines the team gets: plain text without links or places on a computer, each with the cards it comes from that the team still sees."""
        shown, good = self.shown_cards(), []
        for line in lines if isinstance(lines, list) else []:
            text = plain_line(line["text"]) if isinstance(line, dict) and isinstance(line.get("text"), str) else ""
            named = line["cards"] if text and isinstance(line.get("cards"), list) else []
            places = [cards[name] for name in dict.fromkeys(name for name in named if isinstance(name, str)) if name in cards]
            if not places or len(text) > OVERVIEW_LINE_MAX or LINK_OR_PATH.search(text) or ONLY_FOR_YOU.match(text):
                continue
            if all((place["member"], place["id"]) in shown for place in places):
                good.append({"text": text, "cards": places})
        return good[:OVERVIEW_LINES_MAX]

    def keep(self, found, task, by, lines):
        day = date.fromisoformat(task["day"]) + timedelta(days=1)
        over = datetime(day.year, day.month, day.day, tzinfo=self.zone(found)[1])
        found["overviews"].append({"day": task["day"], "over": utc_text(over), "at": utc_text(clock_now()), "by": by, "from": task["from"], "leftOut": task["leftOut"], "key": task["key"],
                                   "visibilityAt": team_info(self.hub.data).get("visibilityAt"), "lines": lines, "removed": None})
        found["readUpTo"] = task["at"]
        self.save(found)

    def remove(self, member, found, body):
        """Takes the text of a day away for everybody. The day keeps its place, so no other is written for it."""
        one = next((one for one in found["overviews"] if one["day"] == body.get("day")), None)
        if one is None or not one["lines"]:
            raise Refused(404, "there is no overview of that day")
        if not member["admin"] and (one["by"] or {}).get("id") != member["id"]:
            raise Refused(403, "only the one whose agent wrote it, or an admin, may remove it")
        one.update(lines=[], removed={"by": {"id": member["id"], "name": member["name"]}, "at": utc_text(clock_now())})
        self.save(found)


def count_history(person, stats):
    """Adds what a card's change log gives (per week, days to done, hours in) to its owner's row."""
    for week, kind in stats["counts"]:
        person["perWeek"][week][kind] += 1
    if stats["daysToDone"] is not None:
        person["toDone"].append(stats["daysToDone"])
    for state, seconds in stats["seconds"].items():
        person["seconds"][state] += seconds


def count_work(person, lines, window):
    """Adds what a card's work counts gained in the window to its owner's row."""
    for moment, line in lines:
        if window[0] <= moment <= window[1]:
            for key in WORK_COUNTS:
                person["work"][key] += line["work"].get(key, 0)


def count_card(person, stats, card, entry, now, today, deadline_kinds):
    """Adds one visible card's numbers to its owner's row; deadline_kinds is the card's deadline_kinds()."""
    count_history(person, stats)
    last = stats["lastAt"] if stats["lastAt"] is not None else (parse_time(entry.get("effectiveAt") or "") or now).timestamp()
    person["stale"] += card["state"] != "done" and now.timestamp() - last > STALE_SECONDS
    person["openAsks"] += card["asks"]
    person["running"] += card["state"] == "running"
    if deadline_kinds:
        person["deadlines"].append({"card": card["id"], "label": card["label"], "title": card["title"], "deadline": card["deadline"],
                                    "overdue": as_date(card["deadline"]) < today})


HOURS_STATES = ("running", "blocked", "parked", "you")
WEEK_SECONDS = 7 * 86400


def new_person(weeks):
    return {"perWeek": [{"opened": 0, "moved": 0, "done": 0} for _ in range(weeks)], "toDone": [],
            "seconds": {state: 0.0 for state in HOURS_STATES}, "stale": 0, "openAsks": 0, "running": 0, "deadlines": [],
            "noteMedianHours": {"take": None, "done": None}, "work": dict.fromkeys(WORK_COUNTS, 0)}


def person_row(member_id, name, reconciled, person):
    return {"member": member_id, "name": name, "reconciled": reconciled, "perWeek": person["perWeek"],
            "medianDaysToDone": median(person["toDone"], 1),
            "hoursIn": {state: round(seconds / 3600, 1) for state, seconds in person["seconds"].items()},
            "stale": person["stale"], "openAsks": person["openAsks"], "running": person["running"],
            "noteMedianHours": person["noteMedianHours"], "work": person["work"], "deadlines": sorted(person["deadlines"], key=lambda d: (d["deadline"], d["label"]))}


def median(values, digits):
    """The median, rounded, or None when there is nothing to take it of."""
    if not values:
        return None
    ordered, middle = sorted(values), len(values) // 2
    found = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return round(found, digits)


def card_insights(history, window):
    """One card's numbers in the window, from its change-log lines, oldest first:
    counts, (week, kind) for opened (its start: the first line with no prevState that is not a seed), moved (a state
    other than prevState) and done (entering done); daysToDone, from its start to its last done line in the window,
    only for a card whose start is in the log (a card shared before 0.37.0 has none); seconds per state, from each
    line to the next (or a drop, or now when it is the last), cut to the window; lastAt, its last line's time;
    doneAt; area, its last line's."""
    start, end = window
    counts, seconds = [], dict.fromkeys(HOURS_STATES, 0.0)
    first = done_at = last_at = area = None
    state = since = None

    def close(until):
        if state in seconds:
            seconds[state] += max(0.0, min(until, end) - max(since, start))

    for moment, line in history:
        last_at = moment
        close(moment)
        if line.get("removed"):
            state = None
            continue
        week = int((moment - start) // WEEK_SECONDS) if start <= moment <= end else None
        area = line.get("area")
        if first is None and line.get("prevState") is None and not line.get("seed"):
            first = moment
            if week is not None:
                counts.append((week, "opened"))
        if week is not None and line.get("state") != line.get("prevState"):
            counts.append((week, "moved"))
        if week is not None and line.get("state") == "done" and line.get("prevState") != "done":
            counts.append((week, "done"))
            done_at = moment
        state, since = line.get("state"), moment
    close(end)
    started = first is not None and done_at is not None and done_at >= first
    return {"counts": counts, "daysToDone": round((done_at - first) / 86400, 3) if started else None,
            "seconds": seconds, "lastAt": last_at, "doneAt": done_at, "area": area}


def is_archived_for(history, visibility):
    """True when the card's last line is a drop for an archive, of a card shared under the team's visibility: it
    counts in Insights from its change log, as when it was dropped."""
    last = history[-1][1]
    return last.get("archived") is True and last.get("sharedUnder") == visibility


def deadline_kinds(card, today):
    """["overdue"] or ["next14"] for a card not done whose deadline is past or within DEADLINE_SOON_DAYS, else []."""
    deadline = as_date(card["deadline"]) if is_date(card.get("deadline")) else None
    if deadline is None or card["state"] == "done":
        return []
    if deadline < today:
        return ["overdue"]
    return ["next14"] if (deadline - today).days <= DEADLINE_SOON_DAYS else []


def names_in(text, names, owner_id):
    """The members other than the owner whose name is in the text as a whole word, case ignored."""
    found = []
    for member_id, name in names.items():
        if member_id != owner_id and text and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.IGNORECASE):
            found.append(member_id)
    return found


def card_waits(owner_id, card_id, card, history, entry, names):
    """Who a blocked card waits on: its Blocked-by link's member, else each member its blocked text names. Since it
    last entered blocked by the change log, else its effectiveAt."""
    entered = [moment for moment, line in history if line.get("state") == "blocked" and line.get("prevState") != "blocked"]
    since = utc_text(datetime.fromtimestamp(entered[-1], timezone.utc)) if entered else entry.get("effectiveAt")
    head = {"from": owner_id, "card": card_id, "label": card["label"]}
    link = card.get("blockedBy")
    if isinstance(link, dict) and link.get("member") in names and link["member"] != owner_id:
        return [dict(head, on=link["member"], since=since, via="blockedBy")]
    return [dict(head, on=member_id, since=since, via="blocked") for member_id in names_in(card.get("blocked"), names, owner_id)]


def decision_id(decision):
    """The readable id, under its own name: a listed decision's `id` is the card's."""
    return {"ask": decision["id"]} if decision.get("id") else {}


def decision_log(shown):
    """Every decision on the visible cards, newest first, at most DECISIONS_LIST_MAX. No decision is newer than the
    put that brought it (as in the overview); one without a time comes last."""
    found = []
    for owner, card_id, entry in shown:
        card, received = entry["card"], parse_time(entry["receivedAt"])
        for decision in card["decisions"]:
            at, shown_at = (parse_time(decision["at"]) if decision["at"] is not None else None), decision["at"]
            if at is not None and received is not None and at > received:
                at, shown_at = received, entry["receivedAt"]
            found.append((at, {"member": owner["id"], "card": card_id, "label": card["label"], "title": decision["title"],
                               "choice": decision["choice"], "at": shown_at, **decision_id(decision)}))
    found.sort(key=lambda item: item[0].timestamp() if item[0] else float("-inf"), reverse=True)
    return [item for _, item in found[:DECISIONS_LIST_MAX]]


def check_text(text):
    if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
        raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")


def has_part(member_id, note):
    """True for a note's sender and its recipients."""
    return member_id == note["from"]["id"] or member_id in note["status"]


def person(member):
    return {"id": member["id"], "name": member["name"]}


def query_value(url, name):
    return parse_qs(url.query).get(name, [None])[0]


# Several teams on one server.
#
# The data folder of the server holds:
#   teams/<team id>/       one team: every file named in this module's docstring. The first team's id is "first"
#   closed/<id>.<date>/    a closed team's folder, deleted CLOSED_DAYS after that date
#   passes/<id>.json       the one-time links that open a new team: {id, tokenHash, createdAt, expiresAt, usedAt, team}
#   server.json            {owner: {team, member}}, the member who owns the server
#   hub.json               the port, --url and pid of the hub that runs
#   hub.lock               held while a hub runs here, so that there is one
#   before-teams/          what a hub before 0.48.0 kept, as it was when this version moved it. Nothing reads it
#   team.json.tmp/         a folder, where that hub puts a file at its start, so that it does not start here (see move_steps)

FIRST_TEAM = "first"
TEAM_ID = re.compile(r"[a-z0-9]{1,16}")
# A token, and an invite, is <secret>.<team id>, and a pass's link ends in .open, which no team's id is. The secret comes
# first so that the secret check of every board, those before 0.48.0 too, knows them and keeps the card at home.
PASS_END = ".open"
CLOSED_NAME = re.compile(r"[a-z0-9]{1,16}\.(\d{4}-\d{2}-\d{2})")
TEAMS_MAX = 20             # teams open at once
CLOSED_DAYS = 30           # how long a closed team's folder is kept
OWNERS_TEAM_STAYS = ". Its members can leave it. Or a member of another team is made the owner first, on the server's machine (river_hub.py owner)"
CLOSING = "closing.json"   # in a closed team's folder: {at, by}, where `by` is the admin who closed it, or null for the owner of the server
NAME_MAX = 60              # characters of a team's name and of a person's
FAILED_MAX = 30            # unknown tokens, invites and passes from one address in FAILED_SECONDS; then it is refused
FAILED_SECONDS = 600
OLD_ENTRIES = ("team.json", "members", "invites", "notes", "events", "clients", "cards", "changes", "removed", "features", "tracks", "shared")
OLDER_HUB_STOP = "team.json.tmp"
MOVED = ".moved"           # in teams/first: the move put it there whole. Nothing else that is there is trusted
SPACE_MARGIN = 20 * 1024 * 1024  # free bytes the move wants beside the copy
GOING_BACK = """This folder holds several teams, each in teams/<team id>/. A hub before 0.48.0 cannot read it. It would find no
members here and refuse every board, so this folder stands where it writes at its start, and it ends there.
How to go back to it: docs/reference.md of river-board, "Several teams on one server".
"""

# Who may use each address. "owner or pass": the owner of the server, or anyone who brings a one-time pass in the body.
# "/join/" stands for every address that starts with it. tests/test_hub_teams.py tries each row with another team's token.
ROUTES = {
    ("GET", "/api/hello"): "anyone",
    ("GET", "/join/"): "anyone",
    ("POST", "/join/"): "anyone",
    ("GET", "/api/me"): "member",
    ("GET", "/api/members"): "member",
    ("GET", "/api/cards"): "member",
    ("GET", "/api/cards/mine"): "member",
    ("GET", "/api/card"): "member",
    ("GET", "/api/overview"): "member",
    ("GET", "/api/insights"): "member",
    ("GET", "/api/tracks"): "member",
    ("GET", "/events"): "member",
    ("POST", "/api/presence"): "member",
    ("POST", "/api/send"): "member",
    ("POST", "/api/reply"): "member",
    ("POST", "/api/take"): "member",
    ("POST", "/api/done"): "member",
    ("POST", "/api/cards"): "member",
    ("POST", "/api/track"): "member",
    ("POST", "/api/untrack"): "member",
    ("GET", "/api/shared"): "member",
    ("GET", "/api/shared/card"): "member",
    ("POST", "/api/shared/create"): "member",
    ("POST", "/api/shared/line"): "member",
    ("POST", "/api/shared/withdraw"): "member",
    ("POST", "/api/shared/summary"): "member",
    ("POST", "/api/shared/suggest"): "member",
    ("POST", "/api/shared/accept"): "member",
    ("POST", "/api/shared/decline"): "member",
    ("POST", "/api/shared/follow"): "member",
    ("POST", "/api/shared/erase"): "member",
    ("POST", "/api/shared/state"): "member",
    ("POST", "/api/shared/take"): "member",
    ("POST", "/api/shared/giveback"): "member",
    ("POST", "/api/shared/done"): "member",
    ("POST", "/api/shared/link"): "member",
    ("POST", "/api/shared/unlink"): "member",
    ("POST", "/api/shared/owner"): "member",
    ("POST", "/api/shared/delete"): "member",
    ("POST", "/api/ended"): "member",
    ("POST", "/api/teamoverview/allow"): "member",
    ("POST", "/api/teamoverview/take"): "member",
    ("POST", "/api/teamoverview/stop"): "member",
    ("POST", "/api/teamoverview/save"): "member",
    ("POST", "/api/teamoverview/remove"): "member",
    ("POST", "/api/teamoverview/settings"): "admin",
    ("POST", "/api/leave"): "member",
    ("GET", "/api/invites"): "admin",
    ("POST", "/api/invites"): "admin",
    ("POST", "/api/invites/remove"): "admin",
    ("POST", "/api/invites/renew"): "admin",
    ("POST", "/api/remove"): "admin",
    ("POST", "/api/close"): "admin",
    ("POST", "/api/role"): "admin",
    ("POST", "/api/team"): "admin",
    ("GET", "/api/teams"): "owner",
    ("POST", "/api/teams"): "owner or pass",
    ("POST", "/api/teams/close"): "owner",
    ("GET", "/api/passes"): "owner",
    ("POST", "/api/passes"): "owner",
    ("POST", "/api/passes/remove"): "owner",
    ("POST", "/api/passes/renew"): "owner",
}


def team_folder(root, team_id):
    """A team's folder, for the commands. Until the first start moves the files, the first team is in the data folder itself."""
    folder = root / "teams" / str(team_id)
    if team_id == FIRST_TEAM and ((root / "team.json").is_file() or not (root / OLDER_HUB_STOP).is_dir()):
        return root
    if TEAM_ID.fullmatch(str(team_id)) and folder.is_dir():
        return folder
    raise Refused(404, "no team " + str(team_id) + " (the teams are the folders in " + str(root / "teams") + ")")


def clean_name(name, whose):
    """The name of a team or a person in one line, or 400."""
    name = " ".join(name.split()) if isinstance(name, str) else ""
    if not 1 <= len(name) <= NAME_MAX:
        raise Refused(400, whose + " needs a name of 1 to " + str(NAME_MAX) + " characters")
    return name


def server_owner(root):
    """{team, member} of the member who owns the server, or {}."""
    record = read_json(root / "server.json", {})
    owner = record.get("owner") if isinstance(record, dict) else None
    return owner if isinstance(owner, dict) else {}


def set_owner(root, team_id, member_id):
    write_json(root / "server.json", {"owner": {"team": team_id, "member": member_id}})


def keep_the_owner(root, team_id, member_id):
    """Refuses to remove the member who owns the server: nobody could then open or close a team."""
    if server_owner(root) == {"team": team_id, "member": member_id}:
        raise Refused(409, member_id + " owns this server: give it to someone else first (river_hub.py owner)")


def first_admin(data):
    """The admin who joined first, or None."""
    return min((member for member in members(data) if member["admin"]), key=lambda member: str(member.get("joinedAt")), default=None)


# The move of a data folder from before 0.48.0, at the first start.

def free_path(path):
    """This path, or with -2, -3 ... when something is there."""
    candidate, n = path, 2
    while candidate.exists():
        candidate, n = path.with_name(path.name + "-" + str(n)), n + 1
    return candidate


def files_in(path):
    """{relative path: size} of a file, or of every file under a folder."""
    found = [path] if path.is_file() else [file for file in path.rglob("*") if file.is_file()]
    return {str(file.relative_to(path.parent)): file.stat().st_size for file in found}


def space_for_copy(root, names):
    """Refuses when the disk could fill during the copy: a full disk would also stop the older hub."""
    sizes = [size for name in names for size in files_in(root / name).values()]
    needed, free = sum(sizes) + 4096 * len(sizes) + SPACE_MARGIN, shutil.disk_usage(root).free
    if free < needed:
        raise Refused(507, "the move copies the data first and needs " + kb(needed) + " free, there are " + kb(free) + ". Nothing was changed: the older hub still works here")


def move_steps(root):
    """What is left of the move, as [(what it does, the function that does it)], in order; empty when it is done.

    One rename decides: team.json goes to before-teams/. Before it the older files are where they were, an older hub
    starts on them as ever, and the copy counts for nothing: a stop there means that the next start copies again, with what
    came in meanwhile. After it no older hub starts here: without a team.json its first act is to write one through
    team.json.tmp, and a folder stands there. It would find no members and answer 401, and every board would count as
    removed. What is left then is renames, which need no space, and the next start does the ones a stop left out."""
    first, copy, kept = root / "teams" / FIRST_TEAM, root / "teams" / (FIRST_TEAM + ".copy"), root / "before-teams"
    team_file, stop = root / "team.json", root / OLDER_HUB_STOP
    old = [name for name in OLD_ENTRIES if (root / name).exists()]
    copied = not team_file.exists() and (copy / MOVED).exists()  # team.json went away only once the copy was whole
    begins = team_file.exists() or (bool(old) and not copied and not stop.is_dir())
    if begins and (first / MOVED).exists():
        raise Refused(409, "both " + str(team_file) + " and " + str(first) + " hold a team. The second was moved there before. Put one of them away and start again: see Several teams on one server in docs/reference.md")
    steps = []

    def copy_old():
        shutil.rmtree(copy, ignore_errors=True)  # of a move that was stopped
        copy.mkdir(parents=True)
        for name in OLD_ENTRIES:
            if not (root / name).exists():
                continue
            if (root / name).is_dir():
                shutil.copytree(root / name, copy / name)
            else:
                shutil.copy2(root / name, copy / name)
            if files_in(root / name) != files_in(copy / name):
                raise Refused(500, name + " changed while it was copied: stop the older hub first, then start this one again")
        (copy / MOVED).write_text(now_text(), encoding="utf-8")
        if hasattr(os, "sync"):
            os.sync()  # the copy is on the disk before it counts

    def name_owner(member):
        set_owner(root, FIRST_TEAM, member["id"])

    def stop_older_hub():
        kept.mkdir(exist_ok=True)
        if stop.is_file():
            stop.unlink()  # of a write of the older hub that was cut off
        stop.mkdir(exist_ok=True)
        (stop / "GOING-BACK.txt").write_text(GOING_BACK, encoding="utf-8")

    def set_aside(path):
        steps.append(("rename " + str(path.relative_to(root)) + ", which is not of this move, to " + free_path(path.with_name(path.name + ".aside")).name,
                      lambda: os.replace(path, free_path(path.with_name(path.name + ".aside")))))

    def put_away(name):
        kept.mkdir(exist_ok=True)
        os.replace(root / name, free_path(kept / name))

    if begins:
        if first.exists():
            set_aside(first)
        if kept.exists():
            steps.append(("rename before-teams, of an earlier move, to " + free_path(kept).name, lambda: os.replace(kept, free_path(kept))))
        if not team_file.exists():
            steps.append(("write team.json, which is missing", lambda: team_info(root)))
        steps.append(("copy " + ", ".join(old) + " to teams/" + copy.name, copy_old))
        owner = server_owner(root)
        if owner.get("team") != FIRST_TEAM or not (root / "members" / (str(owner.get("member")) + ".json")).is_file():
            admin = first_admin(root)
            if admin:
                steps.append(("make " + admin["name"] + " (" + admin["id"] + "), the first admin, the owner of the server", lambda: name_owner(admin)))
        steps.append(("make the folder " + OLDER_HUB_STOP + "/, so that a hub before 0.48.0 does not start here any more", stop_older_hub))
        steps.append(("rename team.json to before-teams/team.json: from here on the copy counts", lambda: put_away("team.json")))
    elif not copied and not (first / MOVED).exists() and not stop.is_dir():  # a new server
        if first.exists():
            set_aside(first)
        steps.append(("make teams/" + FIRST_TEAM, lambda: (copy.mkdir(parents=True, exist_ok=True), (copy / MOVED).write_text(now_text(), encoding="utf-8"))))
    if copied and first.exists():
        set_aside(first)
    if copied or steps:
        steps.append(("rename teams/" + copy.name + " to teams/" + FIRST_TEAM, lambda: os.replace(copy, first)))
    if not begins and not stop.is_dir():
        steps.append(("make the folder " + OLDER_HUB_STOP + "/, so that a hub before 0.48.0 does not start here", lambda: (stop.mkdir(), (stop / "GOING-BACK.txt").write_text(GOING_BACK, encoding="utf-8"))))
    for name in old:
        if name != "team.json":
            steps.append(("rename " + name + " to before-teams/" + name, lambda name=name: put_away(name)))
    return steps


def move_to_teams(root):
    """The move at the start. When it cannot get to the rename that decides, it takes away what it made, so that the older
    hub finds its data, its disk and its start as they were."""
    names = [name for name in OLD_ENTRIES if (root / name).exists()]
    moving = (root / "team.json").exists()
    steps = move_steps(root)
    if moving:
        space_for_copy(root, names)
    try:
        for what, act in steps:
            if names:  # a new server has nothing to say
                print("river hub, move to several teams: " + what, file=sys.stderr, flush=True)
            act()
    except (OSError, Refused):
        if moving and (root / "team.json").exists():
            shutil.rmtree(root / "teams" / (FIRST_TEAM + ".copy"), ignore_errors=True)
            shutil.rmtree(root / OLDER_HUB_STOP, ignore_errors=True)
            try:
                (root / "before-teams").rmdir()  # made for the rename that did not come; one that holds something stays
            except OSError:
                pass
        raise


# One hub on a data folder: two would each keep their own copy in memory, and write over each other.

def hold_data(root):
    """Holds hub.lock, and gives the open file: the lock ends with the process, however it ends. Refuses when another hub
    has it. Without fcntl (Windows) there is no such lock."""
    if fcntl is None:
        return None
    file = open(root / "hub.lock", "a+", encoding="utf-8")
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        raise Refused(409, "another hub runs on " + str(root) + ": stop it first")
    return file


def refuse_beside_older_hub(root, own_port):
    """A hub before 0.48.0 holds no lock. It wrote its port and process into hub.json: when that process lives and a hub
    answers on that port of this machine, this one does not start."""
    served = read_json(root / "hub.json", {}) or {}
    port, pid = served.get("port"), served.get("pid")
    if not isinstance(port, int) or not isinstance(pid, int) or port == own_port or pid == os.getpid():
        return
    try:
        if os.name == "posix":
            os.kill(pid, 0)
    except ProcessLookupError:
        return
    except OSError:
        pass  # of another user, so it lives
    try:
        with urlopen("http://127.0.0.1:" + str(port) + "/api/hello", timeout=3) as answer:
            running = json.loads(answer.read()).get("hub") == "river-hub"
    except (OSError, ValueError, AttributeError):
        return
    if running:
        raise Refused(409, "a hub runs on this data folder already, on port " + str(port) + ": stop it first")


def say_move(root):
    """--dry-run-move: the steps, and nothing changed."""
    if not root.is_dir():
        raise SystemExit("no data folder at " + str(root))
    try:
        steps = move_steps(root)
    except Refused as refusal:
        raise SystemExit("The first start would refuse: " + str(refusal))
    if not steps:
        print("Nothing to move: " + str(root) + " holds its teams in teams/ already.")
        return
    sizes = [size for name in OLD_ENTRIES if (root / name).exists() for size in files_in(root / name).values()]
    print("The first start would move " + str(root) + " (" + str(len(sizes)) + " files, " + kb(sum(sizes)) + ", " + str(len(members(root))) + " members; "
          + kb(shutil.disk_usage(root).free) + " free):")
    if (root / "team.json").exists():
        try:
            space_for_copy(root, [name for name in OLD_ENTRIES if (root / name).exists()])
        except Refused as refusal:
            print("  It would refuse: " + str(refusal) + ".")
    for n, (what, _) in enumerate(steps, 1):
        print("  " + str(n) + ". " + what)
    print("Dry run: nothing was changed.")


class Teams:
    """The teams of one server: a Hub for each folder in teams/, the passes that open a new one, and the owner. A Hub never
    sees another one. The lock guards the list of teams and the passes; it is taken before a Hub's lock, never after."""

    def __init__(self, root):
        self.root = root
        self.lock = threading.RLock()
        self.failed_lock = threading.Lock()
        self.failed = {}      # address -> time.monotonic() of its failed tokens in the last FAILED_SECONDS
        self.known = set()    # (address, token hash) of the member tokens that were good from there
        for left in (root / "teams").glob("*.new"):
            shutil.rmtree(left, ignore_errors=True)  # of a stop while a team was made
        self.hubs = {path.name: Hub(path, path.name) for path in sorted((root / "teams").iterdir()) if path.is_dir() and TEAM_ID.fullmatch(path.name)}
        self.tidy()

    def hub_of(self, token):
        """The Hub of the team a token, an invite or a missing token (the first team) names, or None. It says nothing
        about whether the token is good."""
        _, dot, team_id = (token or "").rpartition(".")
        return self.hubs.get(team_id if dot else FIRST_TEAM)

    # Failed tokens. An address with too many is refused before its token is looked at, except a token that was good
    # from there: one removed board must not lock out the others behind the same address.

    def check_address(self, address, token):
        with self.failed_lock:
            if token and (address, token_hash(token)) in self.known:
                return
            since = time.monotonic() - FAILED_SECONDS
            if len([at for at in self.failed.get(address, []) if at > since]) >= FAILED_MAX:
                raise Refused(429, "too many unknown tokens from this address: try again in " + str(round(FAILED_SECONDS / 60)) + " minutes")

    def count_failed(self, address):
        with self.failed_lock:
            since = time.monotonic() - FAILED_SECONDS
            self.failed = {key: times for key, times in self.failed.items() if times[-1] > since}
            self.failed[address] = [at for at in self.failed.get(address, []) if at > since] + [time.monotonic()]

    def passed(self, address, token):
        with self.failed_lock:
            self.known.add((address, token_hash(token)))

    def gone(self, token):
        """Why a token is good no more, for the board that comes with it: its member was removed, or its team was closed (`until`: the
        last day it can be brought back). None for a token no member ever had: a stranger is told nothing."""
        secret, dot, team_id = (token or "").rpartition(".")
        team_id, wanted = team_id if dot else FIRST_TEAM, token_hash(token or "")
        if not secret and dot or not token or not TEAM_ID.fullmatch(team_id):
            return None
        hub = self.hubs.get(team_id)
        removed = removal_of(hub.data, wanted) if hub else None
        if removed:
            return removed
        for folder in sorted((self.root / "closed").glob(team_id + ".*"), reverse=True):
            closed_on = as_date(folder.name[len(team_id) + 1:]) if CLOSED_NAME.fullmatch(folder.name) else None
            if closed_on is None:
                continue
            if holder_of(folder / "members", wanted):
                closing = read_json(folder / CLOSING, {}) or {}
                return {"why": "closed", "by": closing.get("by"), "at": closing.get("at"), "until": (closed_on + timedelta(days=CLOSED_DAYS)).isoformat()}
            removed = removal_of(folder, wanted)
            if removed:
                return removed
        return None

    # The owner.

    def is_owner(self, team_id, member_id):
        return server_owner(self.root) == {"team": team_id, "member": member_id}

    def first_owner(self, team_id, member):
        """On a new server the first admin who joins the first team becomes its owner."""
        with self.lock:
            if team_id == FIRST_TEAM and member["admin"] and not (self.root / "server.json").exists():
                set_owner(self.root, team_id, member["id"])

    def listed(self):
        """The teams as the owner sees them: no member's name, and nothing of what the team shares."""
        with self.lock:  # so that no team is closed meanwhile
            return [self.row(hub) for hub in self.hubs.values()]

    def row(self, hub):
        files = []
        for path in hub.data.rglob("*"):
            try:
                files += [path.stat()] if path.is_file() else []
            except OSError:
                pass  # a temporary file that its write has renamed since
        with hub.lock:
            seen = [parse_time(entry["lastSeen"]) for entry in hub.seen.values() if entry.get("lastSeen")]
        last = max([datetime.fromtimestamp(file.st_mtime, timezone.utc) for file in files] + seen)
        return {"id": hub.id, "name": team_info(hub.data).get("name"), "members": len(members(hub.data)), "bytes": sum(file.st_size for file in files),
                "lastUse": utc_text(last), "owners": server_owner(self.root).get("team") == hub.id}

    # Opening and closing a team.

    def new_pass(self):
        """A one-time pass and its token. Only its hash is stored."""
        token = secrets.token_urlsafe(24)
        made = {"id": secrets.token_hex(8), "tokenHash": token_hash(token), "createdAt": now_text(),
                "expiresAt": utc_text(datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)), "usedAt": None, "team": None}
        self.save_pass(made)
        return made, token

    @property
    def passes(self):
        return self.root / "passes"

    def save_pass(self, record):
        write_json(self.passes / (record["id"] + ".json"), record)

    def usable_pass(self, token):
        found = link_record(self.passes, token)
        if found is None:
            raise Refused(404, "no such link to open a team")
        if found.get("removedAt"):
            raise Refused(410, PASS_TAKEN_BACK)
        if found.get("usedAt"):
            raise Refused(410, "this link was used already: ask the owner of the server for a new one")
        if parse_time(found["expiresAt"]) <= datetime.now(timezone.utc):
            raise Refused(410, "this link has expired: ask the owner of the server for a new one")
        return found

    def open(self, body, pass_token=None):
        """Makes a team and its first admin. The pass is used up under the same lock, and first: a stop in between
        costs the pass, never gives two teams. The folder is made under another name and renamed when it is whole."""
        with self.lock:
            used = self.usable_pass(pass_token) if pass_token is not None else None
            team_name, person_name = clean_name(body.get("team"), "a team"), clean_name(body.get("name"), "the person who opens a team")
            if len(self.hubs) >= TEAMS_MAX:
                raise Refused(409, "this server holds " + str(TEAMS_MAX) + " teams, the most it takes: its owner can close one")
            team_id = secrets.token_hex(4)
            while team_id in self.hubs or any((self.root / "closed").glob(team_id + ".*")):
                team_id = secrets.token_hex(4)
            token, at = secrets.token_urlsafe(32) + "." + team_id, now_text()
            member = {"name": person_name, "timeZone": body.get("timeZone") if isinstance(body.get("timeZone"), str) else None, "tokenHash": token_hash(token), "joinedAt": at}
            member.update(permission_fields(True, False))
            if used:
                self.save_pass(dict(used, usedAt=at, team=team_id))
            folder, new = self.root / "teams" / team_id, self.root / "teams" / (team_id + ".new")
            try:
                new.mkdir()
                member["id"] = member_id_for(new, person_name)
                write_json(new / "team.json", {"name": team_name, "mode": "hub", "visibility": "public", "openedAt": at})
                write_json(new / "members" / (member["id"] + ".json"), member)
                os.replace(new, folder)
                self.hubs[team_id] = Hub(folder, team_id)
            except Exception:
                shutil.rmtree(new, ignore_errors=True)
                if used and not folder.exists():
                    self.save_pass(used)
                raise
        return {"member": {key: member[key] for key in ("id", "name", "role")}, "token": token, "team": team_info(folder)}

    def owner_on(self, team_id):
        """The id of the member who owns the server when they are on this team, else None: also when they left it."""
        owner, hub = server_owner(self.root), self.hubs.get(team_id)
        return owner.get("member") if owner.get("team") == team_id and hub and hub.is_current(str(owner.get("member"))) else None

    @contextlib.contextmanager
    def still_owner(self, hub, member):
        """For what only the owner of the server does: looks again, with the locks held, whether the one who asks still is."""
        with self.lock, hub.lock:
            hub.still_here(member["id"])
            if not self.is_owner(hub.id, member["id"]):
                raise Refused(403, OWNER_ONLY)
            yield

    def close(self, team_id, name, admin=None):
        """Closes a team, whose name says that it is meant. POST /api/teams/close: the owner of the server closes another team.
        POST /api/close: an admin (`admin`) closes their own. Its tokens stop at once, and its folder is kept, renamed, for
        CLOSED_DAYS. In it CLOSING says who closed it, for the boards that still come with a token of it (gone)."""
        with self.lock:
            hub = self.hubs.get(team_id) if isinstance(team_id, str) else None
            if hub is None:
                raise Refused(401, UNKNOWN_TOKEN) if admin else Refused(404, "no such team")
            if self.owner_on(team_id):
                raise Refused(409, "the owner of this server is on this team: it cannot be closed" + (OWNERS_TEAM_STAYS if admin else ""))
            (self.root / "closed").mkdir(exist_ok=True)
            with hub.lock:
                if admin:
                    still_admin(hub.data, admin)
                if not isinstance(name, str) or name.split() != str(team_info(hub.data).get("name")).split():
                    raise Refused(409, "that is not the team's name: nothing was closed")
                at = now_text()
                write_json(hub.data / CLOSING, {"at": at, "by": person(admin) if admin else None})
                hub.closed = True  # first: a request under way that finds the folder gone is told so (Handler.safely)
                try:
                    os.replace(hub.data, self.root / "closed" / (team_id + "." + at[:10]))
                except OSError:
                    hub.closed = False
                    (hub.data / CLOSING).unlink(missing_ok=True)
                    raise
                del self.hubs[team_id]
                for streams in hub.streams.values():
                    for stream in streams:
                        stream.close()
        return {"closed": team_id, "keptDays": CLOSED_DAYS}

    def tidy_when_due(self):
        if time.monotonic() - self.tidied_at >= TRIM_SECONDS:
            self.tidy()

    def tidy(self):
        """Deletes the folders of teams closed more than CLOSED_DAYS ago, at the start and once a day."""
        self.tidied_at = time.monotonic()
        oldest = (datetime.now(timezone.utc) - timedelta(days=CLOSED_DAYS)).date()
        for folder in (self.root / "closed").glob("*"):
            name = CLOSED_NAME.fullmatch(folder.name)
            closed_on = as_date(name.group(1)) if name else None
            if closed_on is not None and closed_on < oldest and folder.is_dir() and not folder.is_symlink():
                shutil.rmtree(folder, ignore_errors=True)



class HubServer(ThreadingHTTPServer):
    """Serves the teams in `teams` (a Teams, set by `serve`), at most MAX_CONNECTIONS connections at once; one more is closed without an answer."""
    daemon_threads = True

    def __init__(self, address, handler):
        super().__init__(address, handler)
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        self.timeout = SOCKET_TIMEOUT  # read here, not at import, so a test can shorten it
        super().setup()

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.safely(self.route_get)

    def do_POST(self):
        self.safely(self.route_post)

    def safely(self, route):
        teams = self.server.teams
        # The team the token names. Whether the token is good is checked by the route (enter), and every answer is
        # made from this one hub.
        self.hub = teams.hub_of(self.headers.get("X-River-Token"))
        try:
            teams.tidy_when_due()
            if self.hub is not None:
                self.hub.settle_removed()
                self.hub.trim_when_due()
            route(urlparse(self.path))
        except Refused as refusal:
            self.close_connection = True  # a body left unread must not be read as the next request
            self.send_json(refusal.status, dict({"error": str(refusal)}, **refusal.more, **self.why_gone(refusal.status)))
        except FileNotFoundError:
            if self.hub is None or not self.hub.closed:
                raise
            self.close_connection = True  # the team was closed while this request was under way: its folder is gone
            self.send_json(401, dict({"error": UNKNOWN_TOKEN}, **self.why_gone(401)))

    def why_gone(self, status):
        """{gone} beside a 401 for a token that was a member's: the board says to its person who took them out, or closed the team."""
        gone = self.server.teams.gone(self.headers.get("X-River-Token")) if status == 401 else None
        return {"gone": gone} if gone else {}

    def enter(self, method, path):
        """The member who asks, checked against the route's row in ROUTES before the body is read; None on a route
        that takes no member token. An address without a row is refused, so no route is open by an oversight."""
        access = ROUTES.get((method, "/join/" if path.startswith("/join/") else path))
        if access is None:
            raise Refused(404, "no such address")
        token = self.headers.get("X-River-Token")
        if access == "anyone" or (access == "owner or pass" and token is None):
            return None
        teams, address = self.server.teams, self.client_address[0]
        teams.check_address(address, token)
        member = member_by_token(self.hub.data, token) if self.hub is not None else None
        if member is None:
            if not teams.gone(token):  # one that was good is no guess: the boards of a closed team do not lock out their address
                teams.count_failed(address)
            raise Refused(401, UNKNOWN_TOKEN)
        teams.passed(address, token)
        if access == "admin" and not member["admin"]:
            raise Refused(403, ADMINS_ONLY)
        if access in ("owner", "owner or pass") and not teams.is_owner(self.hub.id, member["id"]):
            raise Refused(403, OWNER_ONLY)
        return member

    def body(self):
        text = (self.headers.get("Content-Length") or "0").strip()
        if not text.isdigit() or int(text) > MAX_BODY:
            raise Refused(413 if text.isdigit() else 400, "the body needs a Content-Length of at most 1 MB")
        try:
            body = json.loads(self.rfile.read(int(text)) or b"{}")
        except ValueError:
            raise Refused(400, "the body is not JSON")
        if not isinstance(body, dict):
            raise Refused(400, "the body must be a JSON object")
        return body

    def route_get(self, url):
        member = self.enter("GET", url.path)
        if url.path.startswith("/join/"):
            self.opened_in_browser(unquote(url.path[len("/join/"):]))
            return
        if url.path == "/api/hello":  # no token needed, so it names no team
            self.send_json(200, {"hub": "river-hub", "fields": list(CARD_OPTIONAL_KEYS) + [DECISION_IDS], "can": ["shared", "thread", "ended", "decline", "follow"]})
            return
        hub, data = self.hub, self.hub.data
        if url.path == "/api/me":
            self.send_json(200, {key: member.get(key) for key in ("id", "name", "timeZone", "role", "admin", "manager", "joinedAt")})
        elif url.path == "/api/members":
            # `server`: whether this member owns the server, and which member of this team does (`ownerHere`, or null). A hub before 0.48.0 sends
            # none, and knows no rename. One before 0.59.1 sends no `ownerHere`, and lets no admin close their team.
            owner = self.server.teams.owner_on(hub.id)
            self.send_json(200, {"team": team_info(data), "members": hub.roster(member), "server": {"owner": owner == member["id"], "ownerHere": owner},
                                 "overview": hub.overviews.view(member)})  # a hub before 0.65.0 sends none
        elif url.path == "/api/invites":
            # `canRemove`: this hub takes an invite back. One before 0.60.1 does not send it.
            self.send_json(200, {"invites": [public_invite(invite) for invite in listed_links(data / "invites")], "canRemove": True})
        elif url.path == "/events":
            self.send_events(member)
        elif url.path == "/api/cards/mine":
            with hub.lock:
                held = dict(hub.cards.get(member["id"], {}))
            self.send_json(200, {"cards": {card_id: None if hub.before_switch(entry) else entry.get("hash") for card_id, entry in held.items()}})
        elif url.path == "/api/cards":
            owner = query_value(url, "member")
            if not any(m["id"] == owner for m in members(data)):
                raise Refused(404, "no member " + str(owner))
            reconciled = owner in hub.reconciled
            cards = [dict({key: value for key, value in shown_card(entry["card"], member).items() if key not in ("blocks", "decisions", "history")},
                          effectiveAt=entry.get("effectiveAt"), hash=shown_hash(entry, member), reconciled=reconciled)
                     for _, _, entry in hub.visible(owner)]
            self.send_json(200, {"member": owner, "cards": cards})
        elif url.path == "/api/card":
            owner, wanted = query_value(url, "member"), query_value(url, "id")
            found = [entry for _, card_id, entry in hub.visible(owner) if card_id == wanted] if owner else []
            if not found:
                raise Refused(404, "no shared card " + str(wanted))
            self.send_json(200, {"card": shown_card(found[0]["card"], member), "effectiveAt": found[0].get("effectiveAt")})
        elif url.path == "/api/overview":
            since = parse_time(query_value(url, "since") or "")
            if since is None:
                raise Refused(400, "since is a UTC ISO time")
            self.send_json(200, hub.overview(since))
        elif url.path == "/api/insights":
            text = query_value(url, "weeks")
            if text is not None and not (re.fullmatch(r"\d{1,2}", text) and 1 <= int(text) <= INSIGHTS_WEEKS_MAX):
                raise Refused(400, "weeks is 1 to " + str(INSIGHTS_WEEKS_MAX))
            self.send_json(200, hub.insights(member, INSIGHTS_WEEKS_DEFAULT if text is None else int(text)))
        elif url.path == "/api/tracks":
            with hub.lock:
                tracks = [{key: value for key, value in track.items() if key != "seen"} for track in hub.tracks.get(member["id"], [])]
            self.send_json(200, {"tracks": tracks})
        elif url.path == "/api/shared":
            self.send_json(200, hub.shared.listed())
        elif url.path == "/api/shared/card":
            self.send_json(200, hub.shared.read(member, *[query_value(url, name) for name in ("id", "from", "version")]))
        elif url.path == "/api/teams":
            self.send_json(200, {"teams": self.server.teams.listed(), "most": TEAMS_MAX})
        elif url.path == "/api/passes":
            self.send_json(200, {"passes": [{key: made.get(key) for key in ("id", "createdAt", "expiresAt", "usedAt")} for made in listed_links(self.server.teams.passes)]})
        else:
            raise Refused(404, "no such address")

    def route_post(self, url):
        # The token is checked before the body is read, so a stranger cannot make the hub wait on a body.
        member = self.enter("POST", url.path)
        if url.path.startswith("/join/"):
            self.send_json(200, self.join(unquote(url.path[len("/join/"):]), self.body()))
            return
        body = self.body()
        if url.path == "/api/teams":
            self.send_json(200, self.open_team(member, body))
            return
        hub, data = self.hub, self.hub.data
        if url.path == "/api/invites":
            with hub.lock:
                still_admin(data, member)
                invite, token = new_invite(data, body.get("name"), body.get("role") or "member", team_id=hub.id, by=member["id"])
            self.send_invite(invite, token)
            return
        if url.path == "/api/invites/remove":
            with hub.lock:
                still_admin(data, member)
                take_back(data / "invites", body.get("id"))
            self.send_json(200, {"removed": body.get("id")})
            return
        if url.path == "/api/invites/renew":
            with hub.lock:
                still_admin(data, member)
                old = take_back_for_new(data / "invites", body.get("id"))
                invite, token = new_invite(data, old["name"], role_of(old), team_id=hub.id, by=member["id"])
            self.send_invite(invite, token)
            return
        if url.path == "/api/remove":
            with hub.lock:
                still_admin(data, member)
                keep_an_admin(data, body.get("member"))
                keep_the_owner(self.server.teams.root, hub.id, body.get("member"))
                remove_member(data, body.get("member"), person(member))
            hub.settle_removed()
            self.send_json(200, {"removed": body.get("member")})
            return
        if url.path == "/api/close":
            self.send_json(200, self.server.teams.close(hub.id, body.get("name"), member))
            return
        if url.path == "/api/role":
            wanted = {key: body[key] for key in PERMISSIONS if key in body}
            if not all(isinstance(value, bool) for value in wanted.values()):
                raise Refused(400, "admin and manager are true or false")
            with hub.lock:
                still_admin(data, member)
                changed = set_permissions(data, body.get("member"), **wanted)
            self.send_json(200, {"member": {key: changed[key] for key in ("id", "name", "role") + PERMISSIONS}})
            return
        if url.path == "/api/presence":
            with hub.lock:
                hub.still_here(member["id"])
                seen = hub.seen.setdefault(member["id"], {})
                seen["lastSeen"] = now_text()
                if body.get("page") is True:
                    seen["pageAt"] = time.time()
            self.send_json(200, {"ok": True})
        elif url.path == "/api/send":
            self.send_json(200, hub.send(member, body))
        elif url.path == "/api/reply":
            self.send_json(200, hub.reply(member, body))
        elif url.path == "/api/take":
            self.send_json(200, hub.mark(member, body, "taken"))
        elif url.path == "/api/done":
            self.send_json(200, hub.mark(member, body, "done"))
        elif url.path == "/api/cards":
            self.send_json(200, hub.share(member, body))
        elif url.path == "/api/team":
            with hub.lock:
                still_admin(data, member)
                changed = hub.set_team(member, body)
            self.send_json(200, changed)
        elif url.path == "/api/track":
            hub.count_track_call(member["id"])
            self.send_json(200, hub.track(member, body))
        elif url.path == "/api/untrack":
            self.send_json(200, hub.untrack(member, body))
        elif url.path == "/api/ended":
            self.send_json(200, hub.end_wait(member, body))
        elif url.path.startswith("/api/teamoverview/"):
            self.send_json(200, hub.overviews.press(member, url.path[len("/api/teamoverview/"):], body))
        elif url.path.startswith("/api/shared/"):  # the acts that have a row in ROUTES: `enter` let no other through
            self.send_json(200, hub.shared.press(member, url.path[len("/api/shared/"):], body))
        elif url.path == "/api/leave":
            with hub.lock:
                hub.still_here(member["id"])
                remove_member(data, member["id"], left=True)
            hub.settle_removed()
            self.send_json(200, {"left": member["id"]})
        elif url.path == "/api/passes":
            with self.server.teams.still_owner(hub, member):
                made, token = self.server.teams.new_pass()
            self.send_pass(made, token)
        elif url.path == "/api/passes/remove":
            with self.server.teams.still_owner(hub, member):
                take_back(self.server.teams.passes, body.get("id"))
            self.send_json(200, {"removed": body.get("id")})
        elif url.path == "/api/passes/renew":
            with self.server.teams.still_owner(hub, member):
                take_back_for_new(self.server.teams.passes, body.get("id"))
                made, token = self.server.teams.new_pass()
            self.send_pass(made, token)
        elif url.path == "/api/teams/close":
            with self.server.teams.still_owner(hub, member):
                answer = self.server.teams.close(body.get("team"), body.get("name"))
            self.send_json(200, answer)
        else:
            raise Refused(404, "no such address")

    def join(self, token, body):
        """Trades a one-time invite for a member token of the invite's team. An unknown, used or expired invite is
        refused."""
        teams, address = self.server.teams, self.client_address[0]
        if token.endswith(PASS_END):  # pasted into a board from before 0.48.0, or into the other box
            raise Refused(400, "this link opens a new team: paste it under Open a new team, on a board of river-board 0.48.0 or later")
        teams.check_address(address, None)
        hub = self.hub = teams.hub_of(token)
        if hub is None:
            teams.count_failed(address)
            raise Refused(404, "no such invite")
        data = hub.data
        with hub.lock:
            invite = link_record(data / "invites", token)
            if invite is None:
                teams.count_failed(address)
                raise Refused(404, "no such invite")
            if invite.get("removedAt"):
                raise Refused(410, INVITE_TAKEN_BACK)
            if invite.get("usedAt"):
                raise Refused(410, "this invite was used already")
            if datetime.fromisoformat(invite["expiresAt"].replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                raise Refused(410, "this invite has expired")
            if invite.get("by") and not any(m["id"] == invite["by"] and m["admin"] and hub.is_current(m["id"]) for m in members(data)):
                raise Refused(410, "whoever made this invite is no admin of the team any more: ask an admin for a new link")
            name = invite["name"]  # the admin named the person; the joiner cannot change it in phase 1
            zone = body.get("timeZone") if isinstance(body.get("timeZone"), str) else None
            member_token = secrets.token_urlsafe(32) + "." + hub.id
            member = {"id": member_id_for(data, name), "name": name, "timeZone": zone,
                      "tokenHash": token_hash(member_token), "joinedAt": now_text()}
            allowed = with_permissions(invite)
            member.update(permission_fields(allowed["admin"], allowed["manager"]))
            write_json(data / "members" / (member["id"] + ".json"), member)
            invite["usedAt"] = member["joinedAt"]
            write_json(data / "invites" / (invite["id"] + ".json"), invite)
        teams.first_owner(hub.id, member)
        return {"member": {key: member[key] for key in ("id", "name", "role")}, "token": member_token, "team": team_info(data)}

    def opened_in_browser(self, token):
        """GET /join/<token>: a person opened the link in place of pasting it on their board. One that was taken back says so. Any
        other says what to do with it, in the same words whether it is good or not, and is not used up."""
        teams = self.server.teams
        if not token:
            raise Refused(404, "no such address")
        if token.endswith(PASS_END):
            record, words = link_record(teams.passes, token[:-len(PASS_END)]), PASS_TAKEN_BACK
        else:
            hub = teams.hub_of(token)
            record, words = link_record(hub.data / "invites", token) if hub else None, INVITE_TAKEN_BACK
        taken_back = record is not None and bool(record.get("removedAt"))
        if not taken_back:
            words = PASS_OPENED if token.endswith(PASS_END) else INVITE_OPENED
        self.send_body(410 if taken_back else 200, "text/plain; charset=utf-8", words.encode("utf-8"))

    def send_invite(self, invite, token):
        self.send_json(200, {"invite": public_invite(invite), "link": self.address() + "/join/" + token})

    def send_pass(self, made, token):
        self.send_json(200, {"id": made["id"], "link": self.address() + "/join/" + token + PASS_END, "expiresAt": made["expiresAt"]})

    def open_team(self, owner, body):
        """POST /api/teams {team, name, timeZone, pass}: a new team and its first admin's token, answered as a join is.
        `owner` is the owner of the server, who needs no pass, or None."""
        teams, address = self.server.teams, self.client_address[0]
        if owner is not None:
            with teams.still_owner(self.hub, owner):
                return teams.open(body)
        teams.check_address(address, None)
        try:
            return teams.open(body, body.get("pass") if isinstance(body.get("pass"), str) else "")
        except Refused as refusal:
            if refusal.status == 404:
                teams.count_failed(address)
            raise

    def address(self):
        """The address members reach the hub at: serve's --url when given, else what this request was sent to."""
        return (getattr(self.server, "url", None) or "http://" + str(self.headers.get("Host"))).rstrip("/")

    def send_events(self, member):
        hub = self.hub
        try:
            after = int(self.headers.get("Last-Event-ID") or 0)
        except ValueError:
            after = 0
        # A board says what it knows, and is never sent anything else.
        said = [part.strip() for part in (self.headers.get("X-River-Features") or "").split(",")]
        features = [feature for feature in FEATURES if feature in said]
        hub.note_features(member["id"], features)
        stream = hub.open_stream(member["id"], after, features)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            checked = time.monotonic()
            while not (stream.closed and stream.queue.empty()):
                # The token is checked again every PING_SECONDS, however busy the stream is.
                wait = PING_SECONDS - (time.monotonic() - checked)
                if wait <= 0:
                    if member_by_token(hub.data, self.headers.get("X-River-Token")) is None:
                        break  # removed while connected, or the team was closed
                    checked, wait = time.monotonic(), PING_SECONDS
                try:
                    event = stream.queue.get(timeout=wait)
                except queue.Empty:
                    event = "ping"
                if event is None:
                    break  # closed by a removal
                text = ": ping\n\n" if event == "ping" else "id: " + str(event["seq"]) + "\nevent: " + event["type"] + "\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                self.wfile.write(text.encode("utf-8"))
                self.wfile.flush()
        except OSError:
            pass
        finally:
            hub.close_stream(member["id"], stream)
            self.close_connection = True

    def send_json(self, status, payload):
        self.send_body(status, "application/json", json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def send_body(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def invite_link(data, token, url):
    """The join link: --url when given, else the address `serve` wrote to hub.json, else this machine's name."""
    if not url:
        served = read_json(data / "hub.json", {}) or {}
        url = served.get("url") or "http://" + socket.getfqdn() + ":" + str(served.get("port", "<port>"))
    return url.rstrip("/") + "/join/" + token


def main():
    parser = argparse.ArgumentParser(description="The team hub of river-board.")
    parser.add_argument("--dry-run-move", action="store_true", help="say what the first start would do with a data folder from before 0.48.0, and change nothing")
    parser.add_argument("--data", dest="move_data", help="the data folder, with --dry-run-move")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve")
    serve.add_argument("--data", required=True)
    serve.add_argument("--port", type=int, required=True)
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--url", help="the address members reach the hub at, for the links `invite` prints")
    invite = commands.add_parser("invite")
    invite.add_argument("--data", required=True)
    invite.add_argument("--name", required=True)
    invite.add_argument("--role", choices=list(ROLES), metavar="member|manager|admin|manager,admin", default="member")
    invite.add_argument("--days", type=int, default=INVITE_DAYS)
    invite.add_argument("--url")
    role = commands.add_parser("role")
    role.add_argument("--data", required=True)
    role.add_argument("--name", required=True, help="the member's name or id")
    role.add_argument("--admin", choices=["on", "off"])
    role.add_argument("--manager", choices=["on", "off"])
    remove = commands.add_parser("remove")
    remove.add_argument("--data", required=True)
    remove.add_argument("member")
    commands.add_parser("members").add_argument("--data", required=True)
    owner = commands.add_parser("owner")
    owner.add_argument("--data", required=True)
    owner.add_argument("--name", required=True, help="the member's name or id")
    for name in ("invite", "role", "remove", "members", "owner"):
        commands.choices[name].add_argument("--team", default=FIRST_TEAM, help="the team's id, the name of its folder in teams/; the first team when absent")
    args = parser.parse_args()
    if args.dry_run_move and args.command is None and args.move_data:
        say_move(Path(args.move_data).expanduser().resolve())
        return
    if args.command is None or args.dry_run_move:
        parser.error("give a command, or --dry-run-move --data <folder>")
    data = Path(args.data).expanduser().resolve()
    data.mkdir(parents=True, exist_ok=True)
    os.chmod(data, 0o700)
    try:
        team = team_folder(data, args.team) if args.command != "serve" else None
        if args.command == "serve":
            server = HubServer((args.host, args.port), Handler)  # first: a hub that still runs on this port stops the move
            server.held = hold_data(data)
            refuse_beside_older_hub(data, server.server_port)
            move_to_teams(data)
            server.teams, server.url = Teams(data), args.url
            write_json(data / "hub.json", {"port": server.server_port, "url": args.url, "pid": os.getpid()})
            print("river hub on " + args.host + ":" + str(server.server_port) + ", data in " + str(data), flush=True)
            server.serve_forever()
        elif args.command == "invite":
            invite, token = new_invite(team, args.name, args.role, args.days, args.team)
            print(invite_link(data, token, args.url))
            print("For " + invite["name"] + " (" + role_words(invite) + "), once, until " + invite["expiresAt"] + ". Join with: board.py team join <link>", file=sys.stderr)
        elif args.command == "role":
            wanted = {key: getattr(args, key) == "on" for key in PERMISSIONS if getattr(args, key) is not None}
            changed = set_permissions(team, member_named(team, args.name)["id"], **wanted)
            print(changed["name"] + " (" + changed["id"] + ") is now: " + role_words(changed) + ".")
        elif args.command == "remove":
            keep_an_admin(team, args.member)
            keep_the_owner(data, args.team, args.member)
            remove_member(team, args.member)
            print("Removed " + args.member + ": its token no longer works.")
        elif args.command == "members":
            for m in members(team):
                print(json.dumps({key: m.get(key) for key in ("id", "name", "role", "admin", "manager", "timeZone", "joinedAt")}, ensure_ascii=False))
        elif args.command == "owner":
            member = member_named(team, args.name)
            set_owner(data, args.team, member["id"])
            print(member["name"] + " (" + member["id"] + ") is now the owner of this server.")
    except Refused as refusal:
        sys.exit(str(refusal))


if __name__ == "__main__":
    main()
