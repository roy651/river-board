"""The board's side of a team (see river_hub.py): the link to the hub, the outbox, and the cards that notes become.

Files in .claude/board/, all readable by the owner only, and kept out of git by .claude/board/.gitignore:
  team.json              {hub, memberId, name, role, token, team, joinedAt}, written by `board.py team join`
  team_links.json        {id: {kind, link, expiresAt}}: the links this board made for people who come to the team (kept_links)
  team_state.json        {lastSeq, removed}: the number of the last hub event handled, sent as Last-Event-ID on a
                         reconnect, and whether the hub refused the token (the member was removed)
  outbox.json            the changes not yet taken by the hub, oldest first, each {clientId, path, body}
  team_quarantine.jsonl  one line per hub event that could not be applied, {at, seq, error, event}
  team_shared.json       the ledger of shared cards: per card {hash, status, reason}, where hash is what the hub holds
                         (or null) and status is shared, held (a secret suspected), too large, refused or over the cap
  team_sent.json         the FYI notes the person sent, newest last, each {id, to, card, title, at}: where an answer to one
                         belongs. `card` is null for one from the Team page
  team_removals.json     the ids of cards to take off the hub, sent first in every cycle until the hub confirms
  data/team_cards/, data/team_cards.json, team_marks.json
                         the discussions, and what the person read, follows and muted of them (board_shared.py)
  team_restored          empty, there only while a restore's sharing question could not be written into team_state.json
  data/team_cache.json   the team cache: the roster, the overview, teammates' shared cards and the insights (see below)

team_state.json also keeps the team's visibility as last seen, the person's answer to the sharing question (sharing:
{answer, at}, or null while the question is open, with ask saying why it is asked), leaving while a leave waits for
the hub, and skipped, the number of hub events of a kind this version does not know (more of them in board_late.py). When the hub says who took the member
out, or closed the team: gone, as the hub said it ({why, by, at, until}), and settled once the cards say so (settle_removal).

The board's server runs one TeamLink, with its two threads once the board is on a team. Its receiver keeps one event
stream open to the hub and applies each event to the board; an event that fails (twice, when a file of the board could
not be written or read) goes to the quarantine file and the next one is applied. Its sender posts, in this order, the
pending removals of shared cards, the outbox, and the
cards that changed (after 5 s of quiet, 30 s at most), and tells the hub whether a page is open. Both retry with a
backoff from 1 s up to 60 s. The page never sees the member token: it asks the board's server, which asks the hub.

Shared cards (team phase 2) sync by state, not by queue: board_share.py gives each card's shared form, the ledger
keeps the hash the hub holds, and the sender sends the difference. On every (re)connect it asks the hub what it holds
for this member, compares every card and ends with reconciled, after which the hub serves this member's cards again.
The team cache (team phase 3) keeps the roster, the overview and every teammate's shared card whole, with its hash,
in memory and in data/team_cache.json, so the page never waits on the hub. Its own thread feeds it: a full sync at
every stream (re)connect and on a resync or team event (the roster, the overview and each member's list; only cards
whose hash differs are fetched; cards the lists no longer have are dropped), one card on a card event, one member's
list on a cards event or when the roster says the member changed, and the roster and overview every 15 s while a page
shows the Team tab, else every 60 s. The hub's insights (8 weeks, filtered there by the person's permissions) are read at
the first poll, then at a poll at least 5 minutes after the last read while the Team tab shows, else 30 minutes.
Every hub call goes over one kept-alive connection and writes a timing line.

Cards (ids are fixed by the note or the card they follow, so an event applied twice changes nothing):
  note-<note id>   on a recipient's board: state incoming, no owner session (board.py owns() leaves it out), the
                   note as its first item (askedBy "team"), team {noteId, role "recipient", from, to, fyi, area (of the
                   card it was sent from)}
  track-<note id>  on the sender's board, when the sender kept a tracking card: state blocked while it waits, with
                   where each recipient stands in `blocked`, team {noteId, role "sender", to, fyi, expects, status per
                   recipient}; done when no recipient owes anything (board_notes.has_ended); you while a reply (or an
                   answer, or an FYI note about the card it sits under) waits for Read
  reply-<note id>  on the sender's board, without a tracking card: a small incoming card for each reply or answer. The answers to
                   an FYI note come to the card it was sent from, as the item reply-<note id> there
  track-card-<member>-<card>
                   on a tracker's board, following a teammate's shared card: state blocked, team {track: {member, card,
                   filter, label, title}}; you with one open item when a tracked change comes, done after Stop tracking
A card of the person's may be blocked by a card (blockedBy {member?, card, label, title}): a teammate's through a hub
track with the filter done, one of the person's own when it enters done (card_done). Either wakes it to you.
Teammates' lines are talk lines with who "team" and by {id, name}.

A card of a team the board has left carries team.teamLeft: true (end_followers). Its people are known by ids of that team,
and the next team may have a member with the same id, so nothing goes out from such a card any more.
"""

import hashlib
import contextlib
import http.client
import json
import os
import re
import secrets
import selectors
import string
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse

import agent
import board_areas
import board_private
import board_close
import board_conversations
import board_items
import board_late
import board_notes
import board_platform
import board_share
import board_teamfiles
import board_links
import board_shared
import board_team_overview
import board_waits
import board_work
from board_cards import Refused, label_of, last_sub_write, move_under_writes, next_number, next_sub, recurring, whole
from board_notes import first_line, progress
from snapshot import DOC_ID

TEAM_FILE, STATE_FILE, OUTBOX_FILE, QUARANTINE_FILE = "team.json", "team_state.json", "outbox.json", "team_quarantine.jsonl"
SHARED_FILE, REMOVALS_FILE, SENT_FILE = "team_shared.json", "team_removals.json", "team_sent.json"
SENT_KEPT = 500            # FYI notes remembered, the newest
LINKS_FILE = "team_links.json"
LINKS_FILES = (LINKS_FILE, LINKS_FILE + ".tmp")  # the second: of a write that was stopped (private_write)
RESTORED_FILE = "team_restored"  # there while a restore's sharing question is not in team_state.json yet
CACHE_FILE = "team_cache.json"  # in data/; its name in .gitignore matches it there
TEAM_FILES = (TEAM_FILE, STATE_FILE, OUTBOX_FILE, QUARANTINE_FILE, SHARED_FILE, REMOVALS_FILE, SENT_FILE, RESTORED_FILE, *LINKS_FILES, CACHE_FILE, board_team_overview.FILE, "team_cards/", "team_cards.json", "team_marks.json")  # the last three: board_shared.py
FEATURES = "cards,shared,backlog,knowledge,thread,ended"  # announced on the event stream, so the hub sends this board the team event, those of discussions, the conversation of a note, and who has read an answer
QUIET_SECONDS = float(os.environ.get("RIVER_BOARD_TEAM_QUIET_SECONDS", 5))  # cards go out after this long without a change ...
COMPARE_LATER_SECONDS = 300  # after a put whose answer was lost: its bytes may reach the hub after a removal of the same card
MOST_SECONDS = 30          # ... or this long after the first change, whichever comes first
POST_CARDS_MAX = 512 * 1024
MEMBER_CARDS_MAX = 2000
REMOVED = "removed from the team"
BACKOFF_FIRST, BACKOFF_MAX = 1, 60
STREAM_HELD_SECONDS = 30  # a stream open for this long worked, also without an event
READ_TIMEOUT = 45          # the hub pings every 15 s: a stream silent this long is dead
UNREACHED_TOLD_SECONDS = 60  # the page is told the hub does not answer after this long, so a flap is not told
EVENT_RETRY_SECONDS = 2    # an event that failed on a file of the board is tried once more after this long
UNREAD_TOLD_SECONDS = 2    # the page is told that a file cannot be read after this long, so one in use for a moment is not told
FILE_WORDS = "a file of the board could not be written or read: "
PRESENCE_SECONDS = 60      # how often the sender tells the hub a page is open, besides each change
TEXT_MAX = 20000
REFUSAL_MAX = 200          # characters of a hub's refusal on a card
ID_LETTERS = string.ascii_lowercase + string.digits
# How often the cache reads the roster and the overview: while a page shows the Team tab, and otherwise.
POLL_TEAM_SECONDS = float(os.environ.get("RIVER_BOARD_TEAM_POLL_TEAM_SECONDS", 15))
POLL_SECONDS = float(os.environ.get("RIVER_BOARD_TEAM_POLL_SECONDS", 60))
# How often the cache reads the hub's insights (at a roster poll that comes after this long): while a page shows the
# Team tab, and otherwise. The first poll after a start reads them too.
INSIGHTS_TEAM_SECONDS = float(os.environ.get("RIVER_BOARD_TEAM_INSIGHTS_TEAM_SECONDS", 300))
INSIGHTS_SECONDS = float(os.environ.get("RIVER_BOARD_TEAM_INSIGHTS_SECONDS", 1800))
INSIGHTS_WEEKS = 8
TRACK_PREFIX = "track-card-"   # + <member>-<card>: the tracker's card that follows a teammate's card
BLOCKED_BY = "Blocked by "      # + whom: the chat line of a block by the person, by which the board knows its own words again (boards_words)
OWN_LABEL = re.compile(r"W\d+(?:\.\d+)?")  # of a card of the person's own
UNBLOCK_PREFIX = board_waits.UNBLOCK_PREFIX    # + <card id>: the item that says what a blocked card waited on is done
ASK_PREFIX = "ask-"            # + <note id>: the card for a note that waits and was sent from no card
READ = "Read"                  # the person's press on a colleague's words, which tells them that they were read
ANSWER_PREFIX = "reply-"       # + <note id>: the item with the answers on the card a note was sent from, or a card of answers
PARK_FIELDS = ("waitingOn", "due", "atDue", "dueHandled", "parkedBy")  # a park's fields, which Blocked by ends
FILTER_WORDS = {"any": "any change", "state": "state changes", "decision": "new decisions", "phrase": None, "done": "done only"}
PHRASE_MAX = 100
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")  # the page's id of one press, which the hub knows a repeat by (river_hub.CLIENT_ID)
SAME_REPLY_SECONDS = 60        # the same words again from one person on one note within this long are the same reply
NOT_ON_TEAM = "not on the team: "  # river_hub.send's refusal of ids it does not know, the ids after it
SENT_BY_BOARD = "Send through the board"  # the choice on an ask that a send closed
KNOWN_NOTE = "a note with this id exists"  # river_hub.send's refusal of a note it has already
PASS_END = ".open"             # what the link that opens a team ends in (river_hub.PASS_END)
BEGUN_ELSEWHERE = "this note was begun in another team, where these people are others: look at whom it goes to again"
OLDER_PAGE = "This page is older than the board. Reload it, then send again."
OF_A_TEAM_LEFT = "this note came from a team you have left: no words can go out to its people"


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc(text):
    """An ISO UTC time ("...Z") as a datetime, or None: also for a day alone, which Python reads as a time without a zone, and that compares with none of ours."""
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00")) if isinstance(text, str) else None
    except ValueError:
        return None
    return moment if moment is not None and moment.tzinfo is not None else None


def touched(at):
    return {"updatedAt": at, "updated": at[5:16].replace("T", " ")}


def names(people):
    return ", ".join(person["name"] for person in people)


class LocalFile(OSError):
    """A file of the board on this machine could not be written or read. The hub has no part in it."""

    def __init__(self, path, error):
        super().__init__(FILE_WORDS + (str(error) if error.filename else str(path) + ": " + str(error)))


class Held(Refused):
    """A note that seems to hold a secret was not sent. `held` names the findings, which Send anyway sends back."""

    def __init__(self, message, held):
        super().__init__(409, message)
        self.held = held


class Changed(Refused):
    """Words were not sent, since somebody they were for is not there any more. `changed`: their names."""

    def __init__(self, message, changed):
        super().__init__(409, message)
        self.changed = changed


class NotWoken(Refused):
    """A card is done, and the cards that wait on it could not be written."""

    def __init__(self, card_id, refusal):
        super().__init__(refusal.status, str(refusal))
        self.card_id = card_id


HELD = threading.local()  # .once: this thread is inside files_once


@contextlib.contextmanager
def files_once(once=True):
    """In here a team file that is in use is not waited for: it fails at once. For code that holds a lock others wait for."""
    before = getattr(HELD, "once", False)
    HELD.once = once
    try:
        yield
    finally:
        HELD.once = before


def files_tried(work):
    """What work() returns. It takes its locks itself, and when a team file is in use on Windows it runs again from its start, as long
    as board_platform.replace tries: so nobody waits for a lock meanwhile. Work that failed must be able to run again. Inside
    files_once, or another files_tried, it runs once, and the outer one tries again."""
    tries = 1 if getattr(HELD, "once", False) or not board_platform.windows() else board_platform.REPLACE_TRIES
    for left in reversed(range(tries)):
        try:
            with files_once():
                return work()
        except LocalFile:
            if not left:
                raise
        time.sleep(board_platform.REPLACE_PAUSE)


def of_a_file(error):
    """Whether the error is one of the board's own files: of the team's, or of the store's, whose write refuses the batch then."""
    return isinstance(error, LocalFile) or (isinstance(error, Refused) and isinstance(error.__cause__, OSError))


def file_words(error):
    return str(error) if isinstance(error, LocalFile) else FILE_WORDS + str(error)


def private_write(path, data):
    """Every file has one lock that its writers hold (team.json: link_lock), so no two of them share the temporary file."""
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.unlink(missing_ok=True)
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            file.write(json.dumps(data, indent=2, ensure_ascii=False))
        board_platform.replace(temporary, path, once=getattr(HELD, "once", False))
    except OSError as error:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)  # it may hold a secret
        raise LocalFile(path, error) from error


def read_file(path, fallback):
    """The file's JSON, or the fallback when it is missing or no JSON. One that is there and cannot be read raises LocalFile: with
    the fallback in its place, the next write would lose what the file holds."""
    try:
        return json.loads(board_platform.read_text(path, once=getattr(HELD, "once", False)))
    except (FileNotFoundError, ValueError):
        return fallback
    except OSError as error:
        raise LocalFile(path, error) from error


def connection_to(hub, timeout):
    """A connection to the hub's address: HTTPS for https (port 443 by default), plain HTTP for http (port 80)."""
    url = urlparse(hub)
    if url.scheme == "https":
        return http.client.HTTPSConnection(url.hostname, url.port or 443, timeout=timeout)
    if url.scheme == "http":
        return http.client.HTTPConnection(url.hostname, url.port or 80, timeout=timeout)
    raise Refused(400, "a hub address starts with http:// or https://")


class KeptConnection:
    """The one kept-alive connection to the hub that every call reuses, opened again after a failure. A call that comes
    while another thread uses it opens a connection of its own, closed after that call."""

    def __init__(self):
        self.lock = threading.Lock()
        self.idle = None  # (hub, connection) while no call uses it

    def take(self, hub, timeout):
        """(connection, reused): the kept one when it is free, for this hub and not closed by it meanwhile, else a new one."""
        with self.lock:
            idle, self.idle = self.idle, None
        if idle and idle[0] == hub and not closed_by_hub(idle[1]):
            connection = idle[1]
            connection.timeout = timeout
            if connection.sock is not None:
                connection.sock.settimeout(timeout)
            return connection, True
        if idle:
            idle[1].close()
        return connection_to(hub, timeout), False

    def give_back(self, hub, connection):
        with self.lock:
            if self.idle is None:
                self.idle = (hub, connection)
                return
        connection.close()


def closed_by_hub(connection):
    """Whether the hub closed this connection while no call used it: there is something to read then, its end."""
    if connection.sock is None:
        return False
    with selectors.DefaultSelector() as selector:
        selector.register(connection.sock, selectors.EVENT_READ)
        return bool(selector.select(0))


KEPT = KeptConnection()
# What a kept connection the hub closed while it sat idle raises: the request is sent once more on a new one.
CLOSED_WHILE_IDLE = (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError)


class NotReached(OSError):
    """There was no connection to the hub, so nothing went out. After any other error of a request the hub may have it."""


def hub_request(hub, token, method, path, body=None, timeout=10):
    """(status, answer) from the hub, over the kept connection. A hub that does not answer raises OSError (NotReached when there
    was no connection) or HTTPException. Each call writes one line to the server's log: the route, how long it took and the status."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-River-Token"] = token
    # UTF-8 as is: escaping non-ASCII text triples a Hebrew card and can push a batch over the hub's 1 MB.
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    started, status = time.monotonic(), "no answer"
    try:
        for attempt in (1, 2):
            connection, reused = KEPT.take(hub, timeout)
            if connection.sock is None:
                try:
                    connection.connect()
                except OSError as error:
                    connection.close()
                    if attempt == 1:
                        raise NotReached(*error.args) from error
                    raise  # the first attempt went out, over the kept connection
            try:
                connection.request(method, path, body=data, headers=headers)
                response = connection.getresponse()
                raw = response.read()
            except CLOSED_WHILE_IDLE:
                connection.close()
                if reused and attempt == 1:
                    continue
                raise
            except BaseException:
                connection.close()
                raise
            if response.will_close:
                connection.close()
            else:
                KEPT.give_back(hub, connection)
            status = response.status
            break
    finally:
        route = "/join/..." if path.startswith("/join/") else path.split("?")[0]  # an invite is a secret, also one that is used up
        print("hub " + method + " " + route + " " + str(round((time.monotonic() - started) * 1000)) + " ms " + str(status),
              file=sys.stderr, flush=True)
    try:
        return response.status, json.loads(raw or b"{}")
    except ValueError:
        return response.status, {"error": "the hub answered " + str(response.status) + " with no JSON"}


def public(team):
    return {key: team.get(key) for key in ("hub", "memberId", "name", "role", "team")}


class BodyTooLarge(Exception):
    """The hub answered 413 to a card POST: the body is split, never sent again as it was."""


class CacheDropped(Exception):
    """The team was left during a cache pass: what the pass read is not kept."""


class HubDown(Refused):
    """A request the hub never answered (a connection failure), not one it refused."""

    def __init__(self, error):
        super().__init__(502, "the hub did not answer: " + str(error))
        self.reason = str(error)


def roster_error(refusal):
    """The Team view's sentence for a roster request that failed. A 401 is the hub's answer that this board's member
    token is unknown or revoked."""
    if refusal.status == 401:
        return "This board was removed from the team."
    if isinstance(refusal, HubDown):
        return "The hub did not answer: " + refusal.reason
    return "The hub refused (" + str(refusal.status) + "): " + str(refusal)


def ignore_team_files(board_dir):
    """Adds the team's files to .claude/board/.gitignore, so a board kept in git never commits the token or notes."""
    path = board_dir / ".gitignore"
    try:
        lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines()  # the person's own file, in whatever letters
    except OSError:
        lines = []
    missing = [name for name in TEAM_FILES if name not in lines]
    if missing:
        path.write_text("\n".join(lines + missing) + "\n", encoding="utf-8", errors="surrogateescape")


def only_to_send(item):
    """Whether the ask is there only for its notes: an action without a command to run. Options such as "Sent" and "Change it" on it are no
    choice that is left once the note is out, so they do not keep it open."""
    return item.get("kind") == "action" and not any(isinstance(block, dict) and block.get("t") == "code" for block in item.get("blocks") or [])


class TeamLink:
    @property
    def state(self):
        return self._state

    @state.setter
    def state(self, value):
        """Also notes since when the hub does not answer: from the first "retrying" until the next "connected"."""
        self._state = value
        if value != "retrying":
            self.unreached_at = None
        elif self.unreached_at is None:
            self.unreached_at = time.time()

    def __init__(self, store, board_dir, pages):
        self.store, self.board_dir, self.pages = store, board_dir, pages
        self.unreached_at = None
        self.state, self.error = "not joined", ""
        self.last_info = None  # what info last answered, for when a file of the team cannot be read
        self.unread_since = None  # since when it cannot (time.monotonic())
        # What a write of the store or an event left over because a file was in use: the sender does it first in every cycle (catch_up).
        self.restore_unasked = (board_dir / RESTORED_FILE).exists()  # a restore whose sharing question is not in the file yet
        self.unjudged = set()  # cards whose removal could not be queued
        self.untracks = []     # (member, card, target): tracks to drop that could not go into the outbox
        self.unwoken = None    # a card that an event made done, while the cards that wait on it could not be written
        self.names = {}  # member id -> name, from every roster read, for a new tracking card's first line and for one who left
        self.server_row = None  # {owner: whether this member owns the hub's server}, from the same read; None from a hub before 0.48.0
        self.wake = threading.Event()
        self.stream_opened, self.event_kept = 0.0, False  # of the last open stream: when (time.monotonic()), and whether an event's count was saved
        self.outbox_lock = threading.Lock()
        # Held by a flush from start to end, and by join and leave, so leave never deletes the outbox under a flush.
        self.link_lock = threading.Lock()
        self.started = False
        self.state_lock = threading.RLock()  # held for each read, change and write of team_state.json
        self.share_lock = threading.RLock()  # the ledger, the removals and the cards marked dirty
        self.dirty = {}                      # card id -> when it was first marked (time.monotonic())
        self.last_dirty = 0.0
        self.reconcile_due = False           # compare every card with what the hub holds, then say reconciled
        self.perhaps_on_hub = set()          # cards the hub has or may get while the ledger holds no hash of them; under the store's lock
        self.compare_later = None            # when to compare once more (time.monotonic()), after a put whose answer was lost
        self.over_before = set()             # the cards left out for the 2,000 cap at the last compare
        self.findings = {}                   # card id -> the secret check's open findings at its last judging
        self.hub_fields = set()              # the optional form keys the hub takes, from its hello at each full compare
        self.files_made = set()              # the lines for files that the person put on their words, since the start (board_teamfiles.Folders)
        self.server_tokens = []              # this board's server token and its page's key, never shared (set by board_server.py)
        # The team cache (see the module's docstring). cache_lock guards `cache` and `cache_tasks` and is never held
        # across a hub call. hub_ok: the last hub read answered; fetchedAt in the cache: when it last did.
        self.cache_lock = threading.Lock()
        self.cache = self.read_cache()
        self.names.update({m["id"]: m["name"] for m in self.cache["members"] or []})
        self.cache_tasks = []                # ("card", member, card, hash), ("drop", member, card), ("cards", member)
        self.full_due = True                 # a full sync waits for the next pass
        self.cache_wake = threading.Event()
        self.poll_soon = False               # set by the page's reads: poll if the last one is older than 15 s
        self.insights_read_at = float("-inf")  # time.monotonic() of the hub's last answer to the insights read
        self.hub_ok, self.hub_error = False, ""
        self.cache_generation = 0            # bumped by forget: a cache pass begun before a leave keeps nothing
        self.pass_generation = 0
        self.shared = board_shared.SharedCards(self)
        self.late = board_late.Late(self)
        self.talks = board_conversations.Conversations(self)
        self.overview = board_team_overview.TeamOverview(self, sys.modules[__name__])
        self.overview_view = None            # what the last read of the roster said of the team's overview
        if store is not None:
            store.team_key = self.team_key
            store.on_card_done = self.card_done
            store.on_card_deleted = self.card_deleted
            store.on_write = self.cards_written
            store.busy = self.pending
            store.team_visibility = self.careful_visibility
            store.teammates_end = self.teammates_end

    def start(self, joined=False):
        """Starts the receiver and the sender, once, and only when the board is on a team."""
        if not joined:
            try:
                self.finish_forgetting()
                self.settle_drafts()
            except (OSError, Refused) as error:
                print("What is left of a team, and the drafts for teammates, wait for the next start: " + str(error), file=sys.stderr, flush=True)
        with self.outbox_lock:
            if self.started:
                return
            try:
                if self.team() is None:
                    return
            except LocalFile:
                pass  # there is a team.json: the threads read it again
            self.started = True
        try:
            ignore_team_files(self.board_dir)  # on every start, so a board that joined under an older version is covered
        except OSError as error:
            print("The team's files are not in .gitignore: " + str(error), file=sys.stderr, flush=True)
        threading.Thread(target=self.receive, daemon=True).start()
        threading.Thread(target=self.send_loop, daemon=True).start()
        threading.Thread(target=self.cache_loop, daemon=True).start()
        threading.Thread(target=self.shared.loop, daemon=True).start()

    def team(self):
        team = read_file(self.board_dir / TEAM_FILE, None)
        return team if isinstance(team, dict) and team.get("token") and team.get("hub") else None

    def team_key(self):
        """A short name of the team this board is on, "" on none: what a note for a person of the team is kept with
        (toTeam of a draft, inTeam of a form), since another team may have a member with the same id. A token without a dot is
        of the server's first team, from before it had several."""
        team = self.team()
        if team is None:
            return ""
        _, dot, team_id = team["token"].rpartition(".")
        return hashlib.sha256((str(team["hub"]) + "/" + (team_id if dot else "first")).encode("utf-8")).hexdigest()[:12]

    def removed(self):
        return self.read_state().get("removed") is True

    def read_state(self):
        """`joining` in it: the board joined this team and has not answered the sharing question since, whatever the reason
        the question is asked for now (`ask`). A team without this file is a join that was stopped before it wrote it."""
        state = read_file(self.board_dir / STATE_FILE, None)
        if isinstance(state, dict):
            return state
        return {} if self.team() is None else {"joining": True, "ask": "join"}

    def joining(self):
        """Whether the sharing question of the join is still open. A board before 0.48.0 wrote only the reason."""
        state = self.read_state()
        return state.get("joining", state.get("ask") == "join") is True

    def update_state(self, **changes):
        """Changes team_state.json under its lock: the receiver, the sender and the person's actions all write it."""
        def change():
            with self.state_lock:
                private_write(self.board_dir / STATE_FILE, dict(self.read_state(), **changes))
        files_tried(change)

    def read_outbox(self):
        def read():
            with self.outbox_lock:
                return read_file(self.board_dir / OUTBOX_FILE, [])
        return files_tried(read)

    def change_outbox(self, change):
        """Writes what change(outbox) gives in place of the outbox, under its lock. Returns the outbox as it was."""
        def rewrite():
            with self.outbox_lock:
                outbox = read_file(self.board_dir / OUTBOX_FILE, [])
                private_write(self.board_dir / OUTBOX_FILE, change(outbox))
                return outbox
        return files_tried(rewrite)

    def leaving(self):
        return self.read_state().get("leaving") is True

    def visibility(self):
        return "private" if self.read_state().get("visibility") == "private" else "public"

    def careful_visibility(self):
        """The team's default for a write of the store, which waits for no file: private when its file is in use."""
        try:
            with files_once():
                return self.visibility()
        except LocalFile:
            return "private"

    def ticked_public(self):
        """The person's cards ticked public. A tick made for one team says nothing about the next: a join asks (ask
        "ticked" on a private team), and new-only takes those ticks away."""
        if self.store is None:
            return []
        with self.store.lock:
            return [doc["id"] for doc in self.store.docs["streams"].values()
                    if doc["data"].get("private") is False and doc["data"].get("team") is None]  # an archived one can come back

    def sharing_on(self):
        """Cards go out when the board is on a team, not removed, not leaving, and no sharing question is open (a
        join, a restore or a switch to public asks one, on either kind of team). On a private team a board that
        was never asked shares the cards ticked public."""
        if self.team() is None or self.removed() or self.leaving() or self.restore_unasked or self.private_unread():
            return False
        state = self.read_state()
        if state.get("ask"):
            return False
        return isinstance(state.get("sharing"), dict) or self.visibility() == "private"

    def private_unread(self):
        """Whether the board cannot tell which of its boards are private (board_private.py). No card goes out then, and no work card changes."""
        return self.store is not None and bool(self.store.private_problem)

    def mark_removed(self, status, answer=None, team=None):
        """The hub refused the token of `team`: the member was removed. Nothing more is sent or queued until a new join. A hub since
        0.59.1 says in its answer who did it, or who closed the team. Then the cards that wait for the team end too (settle_removal).
        An answer that comes when the board is on another team already says nothing of that one: `forget` and this take one lock."""
        gone = gone_of(answer)
        with self.state_lock:
            if team is not None and not self.still_on(team):
                return
            self.update_state(removed=True, **({"gone": gone} if gone else {}))
            self.delete_links()
            self.state, self.error = REMOVED, "" if self.gone() else "the hub refused this board's token (" + str(status) + "): leave, then join with a new invite"
        self.shared.wake.set()  # its copy goes
        self.wake.set()
        if self.store is not None:
            self.store.tell_pages(board_shared.FEATURE, {})  # an open page drops what it shows of the team

    def gone(self):
        """How this board's member was taken off the team, as the hub said it, or None: also while the board leaves by itself."""
        state = self.read_state()
        return state.get("gone") if state.get("removed") is True and state.get("leaving") is not True else None

    def how_it_ended(self):
        """"Blake removed you from Platform", "Blake closed Platform" or "you left Platform", for the cards that end with it."""
        gone, name = self.gone(), str(self.team_name())
        if gone is None:
            return "you left " + name
        by = gone.get("by")
        mine = by is not None and by["id"] == (self.team() or {}).get("memberId")
        if gone["why"] == "closed":
            return ("you" if mine else by["name"] if by else "the owner of the server") + " closed " + name
        return ("you" if mine else by["name"] if by else "somebody at the server's machine") + " removed you from " + name

    def removed_words(self):
        """What the page and board.py say on a board whose member was removed, or whose team was closed."""
        gone, how = self.gone(), sentence(self.how_it_ended())
        if gone is None:
            return roster_error(Refused(401, REMOVED))
        back = "To come back you need a new invite from an admin, and are somebody new there." if gone["why"] == "removed" else \
            "Its files stay on the server" + (" until " + gone["until"] if gone.get("until") else " for 30 days") + ". Until then the owner of the server can bring the team back, and everybody needs a new invite then."
        return how + ". The cards on your own board stay. " + back + " Leave makes this board free for another team."

    def unsettled(self):
        """Whether settle_removal has still to run: the copy of the discussions stays that long, for the titles in what is said."""
        return self.gone() is not None and not self.read_state().get("settled")

    def settle_removal(self):
        """The hub said who took this member out, or closed the team, so nothing comes from there any more: what waited to go out says
        that it did not, and the cards that wait for the team end with a line, as when the person leaves (forget). The board stays
        on the team, with these words, until its person leaves. A stop in the middle: the next start does the rest."""
        with self.link_lock:
            if self.store is None or self.team() is None or not self.unsettled():
                return
            self.not_sent()
            self.end_followers(self.team_name())
            self.shared.settle_removal(sentence(self.how_it_ended()) + ".")
            self.nobody_tracks()
            self.update_state(settled=True)
        self.shared.wake.set()

    def drop_colleagues(self, team):
        """Nothing of the colleagues stays in the copy of a team the board was taken off, in memory or on the disk: their cards, the roster, the
        day's overview and the numbers. Its name stays, for the page. A pass of the cache that is under way keeps nothing (keep_pass)."""
        with self.link_lock, self.cache_lock:
            emptied = dict(self.cache, members=None, overview=None, cards={}, areas=[], insights=None, insightsAt=None, fetchedAt=None, server=None)
            if emptied == self.cache or not self.still_on(team):
                return
            self.cache_generation += 1
            self.cache_tasks, self.full_due = [], True
            private_write(self.cache_path(), emptied)  # first: when the file is in use, the next cycle does it
            self.cache = emptied

    def require_link(self):
        if self.team() is None:
            raise Refused(409, "this board is not on a team: join one first")
        if self.removed():
            closed = (self.gone() or {}).get("why") == "closed"
            raise Refused(409, "this team was closed: leave, then join another" if closed else "this board was " + REMOVED + ": leave, then join with a new invite")
        if self.leaving():
            raise Refused(409, "this board is leaving the team: it waits for the hub to confirm")

    def settle_drafts(self, restored=False):
        """A draft for a teammate from before 0.48.0 does not say which team it is for. At the first start of this version it is
        the present team's. On a board on no team then, and when a restore brings one back, nobody knows, and it loses its
        receiver. So none is left for a later start, when the board may be on another team."""
        if self.store is None:
            return
        with self.store.lock:
            drafts = [doc for doc in self.store.docs["items"].values() if board_notes.names_receivers(doc["data"]) and "toTeam" not in doc["data"]]
            if not drafts:
                return
            if restored or self.team() is None:
                # By the id alone: the name it has on the present team may be another person's. What went out stays as it is.
                words = lambda to: "This note was for " + named(to) + ". Nobody knows of which team any more."
                self.store.write([{"op": "update", "collection": "items", "doc_id": doc["id"],
                                   "data": board_notes.without_receivers(doc["data"], words) if board_notes.has_unsent_receivers(doc["data"]) else {"toTeam": ""}} for doc in drafts])
            else:
                self.store.write([{"op": "update", "collection": "items", "doc_id": doc["id"], "data": {"toTeam": self.team_key()}} for doc in drafts])

    def info(self):
        """The link's state for the page, as read_info gives it. While a file of the team cannot be read: the last answer, after
        UNREAD_TOLD_SECONDS with that as its error. The page and board.py ask often and do not wait long, so nothing is tried again here."""
        try:
            with files_once():
                self.last_info = self.read_info()
        except LocalFile as error:
            now = time.monotonic()
            self.unread_since = now if self.unread_since is None else self.unread_since
            if self.last_info is None:
                raise
            return dict(self.last_info, error=str(error)) if now - self.unread_since >= UNREAD_TOLD_SECONDS else self.last_info
        self.unread_since = None
        return self.last_info

    def info_for_ping(self):
        """info for /api/ping, which always answers: a server that does not is taken for a dead one."""
        try:
            return self.info()
        except LocalFile as error:
            return {"state": "retrying", "connected": True, "since": "", "outbox": 0, "unsent": 0, "error": str(error), "quarantine": "", "quarantineUpTo": ""}

    def file_failed(self, error):
        self.error = file_words(error)

    def files_work(self):
        """The files can be written and read again: an error that said otherwise goes."""
        if self.error.startswith(FILE_WORDS):
            self.error = ""

    def still_on(self, team):
        """Whether the board is on this team as before. A team.json that cannot be read now says nothing else."""
        try:
            return self.team() == team
        except LocalFile:
            return True

    def read_info(self):
        """The link's state: connected, retrying, removed from the team or not joined; no token. `quarantine` says how
        many hub events could not be applied, and why the last one failed (Late.told)."""
        team = self.team()
        with self.outbox_lock:
            outbox = read_file(self.board_dir / OUTBOX_FILE, [])
        waiting = len(outbox)
        state = "not joined" if team is None else REMOVED if self.removed() else "retrying" if self.state == "not joined" else self.state
        # `connected` goes false only when the hub has not answered for UNREACHED_TOLD_SECONDS; `since` is then when it stopped.
        lost = team is not None and not self.removed() and self.unreached_at is not None and time.time() - self.unreached_at >= UNREACHED_TOLD_SECONDS
        since = datetime.fromtimestamp(self.unreached_at, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if lost else ""
        return dict(public(team) if team else {}, state=state, connected=not lost, since=since, outbox=waiting, error=self.error, **self.late.told(),
                    joinedAt=(team or {}).get("joinedAt"), unsent=sum(1 for entry in outbox if carries_words(entry)), posts=sum(1 for entry in outbox if entry["path"] == board_shared.LINE), key=self.team_key(),
                    **(dict(self.sharing_info(), **self.permissions()) if team else {}))

    def permissions(self):
        """This member's {admin, manager} from the last roster read, else from the role the join gave."""
        with self.cache_lock:
            mine = member_row(self.cache["members"], self.cache["memberId"])
        return permissions_of(mine or self.team() or {})

    def sharing_info(self):
        """The sharing part of the link's state, for the page: whether cards go out, the open question and why it is
        asked, the team's visibility, a pending leave, skipped events, and the marks of this board's own cards
        (held, too large, refused, over the cap, removal pending)."""
        state = self.read_state()
        asking = not self.removed() and not self.leaving() and not self.sharing_on() and (not self.private_unread() or bool(state.get("ask")))
        skipped = state.get("skipped") or 0
        with self.share_lock:
            ledger, removals = self.ledger(), self.removals()
        marks = {card_id: {"status": entry["status"], "reason": entry.get("reason")} for card_id, entry in ledger.items() if entry.get("status") != "shared"}
        for card_id, mark in marks.items():
            if mark["status"] == "held":
                mark["findings"] = self.findings.get(card_id) or []
        for card_id in removals:
            marks[card_id] = {"status": "removal pending", "reason": "the hub has not confirmed yet"}
        cards = 0
        if self.store is not None:
            with self.store.lock:
                cards = sum(1 for doc in self.store.docs["streams"].values() if not doc["data"].get("archived") and doc["data"].get("team") is None)
        return {"visibility": self.visibility(), "ticked": len(self.ticked_public()), "sharing": "leaving" if self.leaving() else "asking" if asking else "on" if self.sharing_on() else "stopped" if self.private_unread() else "off",
                "ask": ("restore" if self.restore_unasked else state.get("ask") or "update") if asking else None, "leaving": self.leaving(),
                "shared": sum(1 for entry in ledger.values() if entry.get("hash")), "marks": marks, "cards": cards,
                "skipped": (str(skipped) + " event" + ("s" if skipped > 1 else "") + " of a newer version skipped: update river-board") if skipped else ""}

    def pending(self):
        """True while a removal or a leave waits for the hub, or something for a file (catch_up), or the agent writes the overview: the board's
        server does not exit idle then."""
        if self.overview.turn:
            return True
        try:
            with files_once():
                if self.team() is None:
                    return False
                if self.restore_unasked or self.unjudged or self.untracks:
                    return True
                with self.share_lock:
                    return bool(self.removals()) or self.leaving()
        except LocalFile:
            return True  # not known: the server stays

    # Joining and leaving.

    def join(self, link, zone=None, opening=None):
        """Trades an invite link for a member token and writes team.json. The event count and the outbox start over.
        The name is the one the admin gave the invite. A board already on a team is refused: leave first. With `opening`
        ({team, name}) the link is the server owner's, to open a new team, and the person becomes its admin."""
        url = urlparse(link.strip() if isinstance(link, str) else "")
        if url.scheme not in ("http", "https") or not url.hostname or not url.path.startswith("/join/"):
            raise Refused(400, "a link to open a team looks like http://<hub>:<port>/join/<pass>.open (http or https)" if opening else
                          "an invite link looks like http://<hub>:<port>/join/<invite> (http or https)")
        if url.path.endswith(PASS_END) != bool(opening):
            raise Refused(400, "this link joins a team: paste it under Join with a link" if opening else "this link opens a new team: paste it under Open a new team")
        hub = url.scheme + "://" + url.netloc
        with self.link_lock:
            if self.team() is not None:
                raise Refused(409, "this board is on a team already: leave first")
            try:
                if opening:
                    status, answer = hub_request(hub, None, "POST", "/api/teams", dict(opening, timeZone=zone, **{"pass": url.path[len("/join/"):-len(PASS_END)]}))
                else:
                    status, answer = hub_request(hub, None, "POST", url.path, {"timeZone": zone})
            except (OSError, http.client.HTTPException) as error:
                raise Refused(502, "the hub at " + hub + " did not answer: " + str(error))
            if status != 200:
                raise Refused(status, "the hub refused the " + ("new team" if opening else "invite") + ": " + str(answer.get("error")))
            team = {"hub": hub, "memberId": answer["member"]["id"], "name": answer["member"]["name"], "role": answer["member"]["role"],
                    "token": answer["token"], "team": answer.get("team", {}).get("name"), "joinedAt": now_text()}
            visibility = "private" if answer.get("team", {}).get("visibility") == "private" else "public"
            ignore_team_files(self.board_dir)
            if self.store is not None:
                self.only_for_this_team(ticks=False)
            private_write(self.board_dir / TEAM_FILE, team)
            ask = "join" if visibility == "public" else "ticked" if self.ticked_public() else None
            with self.state_lock:
                private_write(self.board_dir / STATE_FILE, {"lastSeq": 0, "visibility": visibility, "sharing": None, "ask": ask, "joining": ask is not None})
            with self.outbox_lock:
                private_write(self.board_dir / OUTBOX_FILE, [])
            with self.share_lock:
                for name in (SHARED_FILE, REMOVALS_FILE, RESTORED_FILE):
                    (self.board_dir / name).unlink(missing_ok=True)
            self.restore_unasked = False
        self.insights_read_at = float("-inf")  # the new team's insights at the cache's next pass
        self.start(joined=True)
        return dict(public(team), sharing="only cards you make public" if self.sharing_on() else "waits for your choice on the team's tab")

    def leave(self):
        """Tells the hub this member leaves. When the hub confirms (or says the member is gone already), the board
        forgets the team at once. When it does not answer, the leave is pending: nothing more is shared, the token
        stays, and the sender retries until the hub confirms, then forgets the team. What the person sent goes out before the
        leave. What the hub did not take by then is not sent any more, and its card says so (not_sent)."""
        team = self.team()
        if team is not None and not self.removed() and not self.leaving():
            try:
                self.shared.work.before_leaving()
                self.flush(team)
            except LocalFile:
                self.shared.work.leaving = False
                raise  # nothing was left yet: the person hears it and can press again
            except (OSError, http.client.HTTPException):
                pass  # the hub is away
        with self.link_lock:
            team = read_file(self.board_dir / TEAM_FILE, None)
            if not isinstance(team, dict):
                raise Refused(409, "this board is not on a team")
            if self.gone() is not None:  # the hub has said it, and need not be there again
                self.forget()
                return {"left": team.get("team") or team["hub"], "hubTold": False}
            status = None
            try:
                status = hub_request(team["hub"], team["token"], "POST", "/api/leave", {})[0]
            except (OSError, http.client.HTTPException):
                pass
            if status in (200, 401):
                self.forget()
                return {"left": team.get("team") or team["hub"], "hubTold": status == 200}
            self.update_state(leaving=True)
            self.delete_links()
            self.not_sent()
        self.wake.set()
        return {"left": team.get("team") or team["hub"], "hubTold": False, "pending": "Leaving, waiting for the hub"}

    def forget(self):
        """Ends what followed the team on the cards, first: when the server stops in between, the board is still leaving the team, and the next start does it
        again. Then the files go (forget_files). Called with link_lock held."""
        if self.store is not None:
            if self.gone() is None:
                self.update_state(leaving=True)  # nothing more is taken for this team
            self.not_sent()
            self.end_followers(self.team_name())
            with self.store.lock:
                self.perhaps_on_hub = set()  # of this team's hub: the next one gets no removal for them
            self.untie()
        self.forget_files()

    def untie(self):
        """The person's agent answers no more about a discussion, their work cards are like any other, and nobody tracks their cards."""
        self.shared.settle_removal("You left the team.")
        self.nobody_tracks()

    def forget_files(self):
        """Deletes the team's files (the quarantine file stays for reading): team.json first, since with it the board would be on the team, and team_state.json last, since it says to the next start that a
        stop came in between (finish_forgetting)."""
        with self.outbox_lock, self.state_lock, self.share_lock:
            for name in (TEAM_FILE, *LINKS_FILES, OUTBOX_FILE, SHARED_FILE, REMOVALS_FILE, SENT_FILE, RESTORED_FILE):
                (self.board_dir / name).unlink(missing_ok=True)
            self.dirty, self.reconcile_due, self.compare_later = {}, False, None
            self.restore_unasked, self.unjudged, self.untracks, self.unwoken = False, set(), [], None
        with self.cache_lock:
            self.cache_path().unlink(missing_ok=True)
            self.cache, self.cache_tasks, self.full_due = self.read_cache(), [], True
            self.cache_generation += 1
        self.shared.forget()
        self.overview.forget()
        self.names = {}  # the next team may have others with these ids
        self.insights_read_at = float("-inf")
        with self.state_lock:
            (self.board_dir / STATE_FILE).unlink(missing_ok=True)

    def finish_forgetting(self):
        """At a start: the server was stopped while the board left a team, and team.json is gone. A version before 0.59.2 deleted the files before it was done with the cards."""
        with self.link_lock:
            if self.team() is None and not (self.board_dir / TEAM_FILE).exists() and (self.board_dir / STATE_FILE).exists():
                if self.store is not None:
                    self.untie()
                self.forget_files()

    def nobody_tracks(self):
        """Who tracked the person's cards was of the team that the board is off."""
        if self.store is not None:
            with self.store.lock:
                tracked = [doc for doc in self.store.docs["streams"].values() if doc["data"].get("trackedBy") is not None]
                if tracked:
                    self.store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": {"trackedBy": None}} for doc in tracked])

    def team_name(self):
        return self.cache.get("teamName") or (self.team() or {}).get("team") or "the team"

    def not_sent(self):
        """Empties the outbox of a board that leaves, and says on the cards what did not go out: one entry after the other, which goes once its card says so. After a stop in between it is said once
        more, in the same lines. A note's tracking card ends
        with that; the words stay in its chat. The ask a note went out from is open again (refused). What went to the hub without
        an answer may have arrived, and is told apart (not_confirmed)."""
        for entry in self.read_outbox():
            self.say_not_sent(entry)
            self.change_outbox(lambda outbox: [one for one in outbox if one["clientId"] != entry["clientId"]])

    def say_not_sent(self, entry):
        how = self.how_it_ended()
        why = "the hub did not take it before " + how
        if entry["path"] == board_shared.LINE:
            self.shared.refused(entry, "it may have arrived: the team's server did not answer before " + how if entry.get("tried") else why)
        if self.store is None or not carries_words(entry):
            return
        if entry.get("tried"):
            self.not_confirmed(entry)
            return
        track_id = "track-" + entry["clientId"]
        with self.store.lock:
            track = self.store.get("streams", track_id) if entry["path"] == "/api/send" else None
            again = track and track["data"].get("archived") and str(track["data"].get("summary")).startswith(board_notes.NOT_SENT)  # its ask was opened again, before a stop
            if track and not again and not self.ask_of_note(entry["clientId"]):
                line, at = "Not sent: " + why + ".", now_text()
                self.store.write([{"op": "update", "collection": "streams", "doc_id": track_id,
                                   "data": dict({"state": "done", "blocked": None, "summary": line, "readAt": at}, **touched(at))},
                                  talk(track_id, "you", "click", line, at, doc_id="unsent-" + entry["clientId"])])
            else:
                self.refused(entry, why)

    def not_confirmed(self, entry):
        """A note or reply that the hub may have taken, when the board leaves and cannot ask any more. The ask stays as sent, or it
        would go out twice: its record says `unsure`. The tracking card ends with the same words, and the card it went from gets them
        as a line of the board's."""
        note_id, at = entry["clientId"], now_text()
        with self.store.lock:
            is_note = entry["path"] == "/api/send"
            track, ask = self.store.get("streams", "track-" + note_id) if is_note else None, self.ask_of_note(note_id)
            card = self.store.get("streams", entry.get("card") or "note-" + entry["body"]["noteId"]) if entry.get("card") or not is_note else None
            wait = self.wait_of(note_id) if is_note else None
            if is_note:
                to = entry["body"].get("to")
                who = "nobody" if to == "all" else named(to, {**self.names, **{one["id"]: one["name"] for one in (track["data"]["team"]["to"] if track else wait["data"]["note"]["to"] if wait else [])}})
            else:
                who = str(((card["data"].get("team") or {}).get("from") or {}).get("name") or "the hub") if card else "the hub"
            words, writes = "It may not have arrived: " + who + (" confirmed it." if who == "nobody" else " did not confirm it."), []
            if track:
                writes += [{"op": "update", "collection": "streams", "doc_id": track["id"], "data": dict({"state": "done", "blocked": None, "summary": words}, **touched(at))},
                           talk(track["id"], "board", "update", words, at, doc_id="unsure-track-" + note_id)]
            if ask:
                unsure = lambda record: dict(record, unsure=True) if isinstance(record, dict) and record.get("noteId") == note_id else record
                writes.append({"op": "update", "collection": "items", "doc_id": ask["id"], "data": {"sentNotes": [unsure(record) for record in ask["data"]["sentNotes"]], "sent": unsure(ask["data"].get("sent"))}})
            if card:
                writes += [{"op": "update", "collection": "streams", "doc_id": card["id"], "data": touched(at)},
                           talk(card["id"], "board", "update", ("Your note: " if is_note else "Your answer: ") + words[0].lower() + words[1:], at, doc_id="unsure-" + note_id)]
            if writes:
                self.store.write(writes)

    def end_followers(self, team_name):
        """The board left the team, or was taken off it, so no word comes from it any more. A card that waited for one ends with a line: a note's
        tracking card and a tracked teammate's card are done, but one with something not read yet stays until Read. Received
        notes stay. A card of the person's that waits on a teammate's card waits no more, and comes to them (end_wait). A
        draft for a teammate loses its receiver. First every team card gets its mark, so that nothing goes out from one, and one with something unread its line. After a stop
        in between, the mark is there and the end is not: a marked card that still waits is ended too."""
        said, reply = sentence(self.how_it_ended()) + ". ", "Left the team" if self.gone() is None else "Not on the team any more"
        with self.store.lock:
            team_cards = [doc for doc in self.store.docs["streams"].values() if isinstance(doc["data"].get("team"), dict)]
            of_the_team = [doc for doc in team_cards if not doc["data"]["team"].get("teamLeft")]
            follows = lambda doc: doc["data"]["team"].get("role") == "sender" or tracked_of(doc) is not None
            line_of = lambda doc: said + ("No more answers come to this note." if doc["data"]["team"].get("role") == "sender" else "This card is not followed any more.")
            unread = [doc for doc in of_the_team if follows(doc) and doc["data"].get("state") != "done" and is_open(self.store.get("items", doc["id"]))]
            ends = [doc for doc in of_the_team if doc not in unread] + [doc for doc in team_cards if doc["data"]["team"].get("teamLeft") and (doc["data"].get("state") in ("blocked", "parked") if follows(doc) else board_waits.role_of(doc) == "asked")]
            marks = [{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": dict({"team": {"teamLeft": True}}, **(touched(now_text()) if doc in unread else {}))} for doc in of_the_team]
            marks += [{"op": "update", "collection": "items", "doc_id": doc["id"], "data": board_notes.without_receivers(doc["data"], lambda to: self.was_for(to, str(team_name)))}
                      for doc in self.store.docs["items"].values() if doc["data"].get("status") in ("open", "answered") and board_notes.has_unsent_receivers(doc["data"])]
            marks += [talk(doc["id"], "you", "click", line_of(doc), now_text()) for doc in unread]
            if marks:
                self.store.write(marks)
            for wait in [doc for doc in self.store.docs["items"].values() if board_notes.is_wait(doc["data"]) and not doc["data"]["note"].get("teamLeft")]:
                note, waits = dict(wait["data"]["note"], teamLeft=True), wait["data"].get("status") == board_notes.WAITING or wait["data"]["note"].get("quiet")
                at, line = now_text(), talk(wait["data"]["stream"], "you", "click", said + "No more answers come to this note.", now_text())
                if waits:
                    wait = dict(wait, data=self.closed_wait(wait["data"], note, reply, at))
                self.write_wait(wait, note, line if waits else None)
            for doc in [doc for doc in self.store.docs["streams"].values() if isinstance(doc["data"].get("blockedBy"), dict) and doc["data"]["blockedBy"].get("member")]:
                self.end_wait(doc, said)
            self.only_for_this_team()
            for doc in ends:
                card_id, at = doc["id"], now_text()
                self.store.write(self.ask_is_over(doc, set()))
                if follows(doc) and doc["data"].get("state") != "done":
                    self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": dict({"state": "done", "blocked": None, "summary": line_of(doc), "readAt": at}, **touched(at))},
                                      talk(card_id, "you", "click", line_of(doc), at)])

    def only_for_this_team(self, ticks=True):
        """Takes off every card what the next team must not read, or was not given: the board's words of a teammate's card (without_words), "Share anyway" and a public tick. A join does it once more, for a
        board that left a team in an older version, but leaves the public ticks (`ticks`), which the sharing question is about then."""
        with self.store.lock:
            words = self.boards_words()
            changed = [(doc["id"], doc["data"], board_share.without_given(self.without_words(doc["data"], words.get(doc["id"])), ticks)) for doc in self.store.docs["streams"].values() if doc["data"].get("team") is None]
            # An update of these fields alone: a card written whole is refused when it is parked until a day that is past, and that would hold up the leave.
            fields = [(card_id, before, {field: None for field in before if field not in after}) for card_id, before, after in changed if after != before]
            writes = [{"op": "update", "collection": "streams", "doc_id": card_id, "data": dict(gone, blocked="Waiting on a teammate") if "blocked" in gone and before.get("state") == "blocked" else gone}
                      for card_id, before, gone in fields]
            if writes:
                self.store.write(writes, by_page=True)

    def was_for(self, to, team_name):
        """Whom a draft was for, in words, on a board that leaves the team."""
        with self.cache_lock:
            strangers = board_notes.receivers(to, self.cache["members"] or [], (self.team() or {}).get("memberId"))[1]
        people, left = [name for name in (to if isinstance(to, list) else [to]) if isinstance(name, str) and name.strip() not in strangers], self.gone() is None
        if not people:
            return "This note was for " + named(strangers) + ". You " + ("have left " + team_name + " since." if left else "are not on " + team_name + " any more.")
        return "This note was for " + named(people, self.names) + " of " + team_name + ", a team you " + ("have left" if left else "are not on any more") + (", and for " + named(strangers) if strangers else "") + "."

    def end_wait(self, doc, said):
        """A card that waits on a teammate's card, when the team is left: it waits no more and is the person's, with an open
        item that says whom it waited on. Only the item and the chat say it: news and `blocked` are shared with the next team."""
        card_id, blocked_by, at = doc["id"], doc["data"]["blockedBy"], now_text()
        name = self.names.get(blocked_by["member"], blocked_by["member"])
        what = "This card waited on " + name + "'s " + str(blocked_by.get("label") or "card")
        kept = {key: value for key, value in doc["data"].items() if key not in ("blocked", "blockedBy", "due")}
        woken = close_note(UNBLOCK_PREFIX + card_id, "You left the team" if self.gone() is None else "Not on the team any more", at) if is_open(self.store.get("items", UNBLOCK_PREFIX + card_id)) else []
        line = talk(card_id, "you", "click", said + what + ".", at)  # without the card's title: an agent reads the chat (board_passed.py)
        title = ", " + str(blocked_by["title"]) if blocked_by.get("title") else ""
        # Like an answer to a note on this card (answer_item), so that Read closes it and gives the card back.
        self.store.write(woken + [
            {"op": "set", "collection": "streams", "doc_id": card_id, "data": dict(kept, state="you", archived=False, **touched(at))}, line,
            {"op": "set", "collection": "items", "doc_id": ANSWER_PREFIX + "left-" + card_id, "data": {
                "stream": card_id, "kind": "team", "askedBy": "team", "by": {"id": blocked_by["member"], "name": name}, "title": said + "Nobody follows what this card waited on", "fyi": True,
                "blocks": [{"t": "p", "v": what + title + ". Go on with it, or say what it waits on now."}], "status": "open", "order": 1, "at": at, "pushedAt": None}}])

    def roster(self):
        """The hub's roster and its team.json (name, visibility, areas), for the cache. Its names are kept for the
        next tracking card."""
        answer = self.hub_read("/api/members")
        members = answer["members"]
        self.names.update({m["id"]: m["name"] for m in members})
        self.server_row = answer.get("server") if isinstance(answer.get("server"), dict) else None
        self.overview_view = answer.get("overview") if isinstance(answer.get("overview"), dict) else None
        return members, answer.get("team")

    def members_again(self, to):
        """Before words go to `to` (ids): when one of them seems to be gone, the members are read once more, since the copy can be from before that person joined. Never called with the
        store's lock held, as the hub is asked. When it does not answer, the copy counts (board_conversations.still_fits)."""
        with self.cache_lock:
            there = {member["id"] for member in self.cache["members"] or []}
        if not there or not isinstance(to, list) or all(one in there for one in to if isinstance(one, str) and one in self.names):
            return
        try:
            members = self.roster()[0]
            with self.cache_lock:
                self.keep_pass()
                self.cache["members"] = members
                self.save_cache()
        except (Refused, OSError, http.client.HTTPException, CacheDropped):
            return
        self.resync_cache()  # the new one's cards, too

    def ask_hub(self, method, path, body=None):
        """A request to the hub for the page (the roster, invites), with this board's token."""
        team = self.team()
        if team is None:
            raise Refused(409, "this board is not on a team")
        try:
            status, answer = hub_request(team["hub"], team["token"], method, path, body)
        except (OSError, http.client.HTTPException) as error:
            raise HubDown(error)
        if status == 401:
            self.mark_removed(401, answer, team)
        if status != 200:
            raise Refused(status, str(answer.get("error")))
        return answer

    # The links this board made for others: an invite, and for the server's owner a link that opens a team. The hub keeps only their
    # hashes, so this file is the one place that can show a link again. Each lets somebody onto the team. It goes to the person's
    # press on the page and nowhere else, and leaves the file once it is of no use. state_lock is held for each change of the file.

    @property
    def own_tokens(self):
        """What lets somebody into this board or onto its team, and so never leaves it."""
        return self.server_tokens + board_share.link_tokens(self.kept_links())

    def kept_links(self):
        """{id: {kind: "invites" or "passes", link, expiresAt}} of those that have not run out."""
        ends = {link_id: (one, parse_utc(one.get("expiresAt"))) for link_id, one in board_share.links_in(read_file(self.board_dir / LINKS_FILE, {})).items()}
        return {link_id: one for link_id, (one, end) in ends.items() if end is not None and end > datetime.now(timezone.utc)}

    def keep_link(self, team, link_id, kind, link, expires_at):
        """Keeps a link the hub just made for `team`, unless the person has left that team meanwhile."""
        with self.state_lock:
            if self.still_on(team) and not self.removed() and not self.leaving():
                private_write(self.board_dir / LINKS_FILE, dict(self.kept_links(), **{link_id: {"kind": kind, "link": link, "expiresAt": expires_at}}))

    def drop_links(self, ids=()):
        """Takes these links out of the file, and those that ran out."""
        with self.state_lock:
            path = self.board_dir / LINKS_FILE
            before, left = read_file(path, {}), {link_id: one for link_id, one in self.kept_links().items() if link_id not in ids}
            if left and left != before:
                private_write(path, left)
            elif not left:
                path.unlink(missing_ok=True)

    def delete_links(self):
        """All of them. A file that is in use for a moment, on Windows, goes with the others when the board forgets the team (forget_files)."""
        with self.state_lock, contextlib.suppress(OSError):
            for name in LINKS_FILES:
                (self.board_dir / name).unlink(missing_ok=True)

    def read_links(self, kind):
        """The hub's list of the invites, or of the links that open a team, each with `kept`: whether this board can show the link again.
        The one made first comes first. One that the list has not, or has as used, goes from the file. A link made while the hub answered is not in the list yet, and stays."""
        before = self.kept_links()
        answer = self.ask_hub("GET", "/api/" + kind)
        usable = {row["id"] for row in answer[kind] if not row.get("usedAt")}
        self.drop_links([link_id for link_id, one in before.items() if one["kind"] == kind and link_id not in usable])
        kept = self.kept_links()
        return dict(answer, **{kind: [dict(row, kept=row["id"] in kept) for row in sorted(answer[kind], key=lambda row: str(row.get("createdAt")))]})

    def look_after_links(self):
        """With each poll of the cache: a link that was used, taken back by somebody else, or ran out goes from the file."""
        self.drop_links()
        for kind in sorted({one["kind"] for one in self.kept_links().values()}):
            try:
                self.read_links(kind)
            except Refused:
                pass  # the hub is away, or this person is no admin now: the next poll looks again

    # The receiver: one stream, events applied in order, the number of the last one kept.

    def receive(self):
        delay = BACKOFF_FIRST
        while True:
            try:
                team = self.team()
                off = team is None or self.removed()
                if not off:
                    self.late.start()
            except LocalFile as error:
                self.file_failed(error)
                time.sleep(1)
                continue
            if off:
                self.state, delay = REMOVED if team else "not joined", BACKOFF_FIRST
                time.sleep(1)
                continue
            own_file = False
            try:
                self.listen(team)
            except LocalFile as error:
                own_file = True
                self.file_failed(error)
            except (OSError, http.client.HTTPException, ValueError) as error:
                self.error = "the hub did not answer: " + str(error)
            except Exception as error:  # anything else: the link stays alive and says so
                self.error = "the link failed: " + type(error).__name__ + ": " + str(error)
            self.hub_ok = False  # the page says "as of" until the cache reads the hub again
            if not self.still_on(team):
                continue  # left or joined again: start over at once
            if self.state == "connected" and (self.event_kept or time.monotonic() - self.stream_opened >= STREAM_HELD_SECONDS):
                delay = BACKOFF_FIRST  # the stream worked. One that ends at once, as in a folder that takes no writes, is opened less and less often
            self.state = "retrying"
            if own_file:
                self.unreached_at = None  # the page must not say that the hub is away
            time.sleep(delay)
            delay = min(delay * 2, BACKOFF_MAX)

    def listen(self, team):
        """Reads the hub's stream until it ends. `state` is "connected" from when it is open."""
        connection = connection_to(team["hub"], READ_TIMEOUT)
        last = self.late.ask_from(team, self.read_state().get("lastSeq", 0))
        try:
            connection.request("GET", "/events", headers={"X-River-Token": team["token"], "Last-Event-ID": str(last), "X-River-Features": FEATURES})
            response = connection.getresponse()
            if response.status == 401:
                self.mark_removed(401, read_answer(response), team)
                return
            if response.status != 200:
                self.error = "the hub refused the stream (" + str(response.status) + "): " + str(read_error(response))
                return
            self.stream_opened, self.event_kept = time.monotonic(), False
            self.state, self.error = "connected", ""
            self.reconcile_due = True  # every (re)connect compares every card with what the hub holds
            self.wake.set()  # the outbox goes out now
            self.resync_cache()  # and the team cache syncs in full
            self.shared.compare_all()
            data, seq = [], None
            while self.still_on(team):
                line = response.fp.readline()
                if not line:
                    break
                line = line.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("id: "):
                    seq = line[4:]
                elif line.startswith("data: "):
                    data.append(line[6:])
                elif line == "" and data:
                    self.handle("\n".join(data), seq)
                    data, seq = [], None
                elif line == ": ping":
                    self.late.replayed()  # the hub has nothing more to send now
        finally:
            connection.close()

    def handle(self, text, seq_text):
        """Applies one event. One that fails on a file of the board is tried once more after EVENT_RETRY_SECONDS, while the next
        ones wait. One that fails for any other reason, or again, goes to the quarantine file. Either way the event count moves past
        it, so a reconnect does not replay it and the next event is applied. A count that cannot be saved does not end the stream:
        the next event saves a higher one, and after a reconnect before that the hub sends this event again, which changes nothing.
        An event that is neither applied nor kept in the quarantine file, as on a full disk, ends the stream (LocalFile) and its count
        is not saved, nor a higher one: the hub sends it again at the next connect. An event that was handled before comes again
        while the board asks for skipped ones (board_late.py)."""
        seq = int(seq_text) if seq_text and seq_text.isdigit() else None
        if self.late.comes_again(text, seq):
            return
        membership = self.cache_generation
        for tries_left in (1, 0):
            try:
                event = json.loads(text)
                seq = event["seq"]
                files_tried(lambda: self.apply(event))
                self.wake_unwoken()  # what the first try left, since the second one finds the event applied
                break
            except Exception as error:
                if isinstance(error, NotWoken):
                    self.unwoken = error.card_id
                if not tries_left or not of_a_file(error):
                    self.quarantine(text, seq, error)
                    self.unwoken = None
                    break
                print("Hub event " + str(seq) + " is tried again: " + str(error), file=sys.stderr, flush=True)
            time.sleep(EVENT_RETRY_SECONDS)
            if self.cache_generation != membership:
                return  # the board left the team meanwhile
        if seq is not None:
            try:
                self.update_state(lastSeq=seq)
            except OSError as error:
                self.file_failed(error)
                return
            self.event_kept = True
            self.files_work()

    def quarantine(self, text, seq, error):
        """Keeps the event in the quarantine file, or raises LocalFile."""
        why = why_failed(error)
        try:
            self.late.keep(text, seq, why)
        except OSError as not_kept:
            print("A hub event could not be applied, nor kept: " + why, file=sys.stderr, flush=True)
            raise LocalFile(self.board_dir / QUARANTINE_FILE, not_kept) from not_kept

    def apply(self, event):
        # Events carry their kind in `type`; the phase 3 contract writes it `kind`, so either is read.
        kind = event.get("type") or event.get("kind")
        if kind == "note":
            self.on_note(event)
        elif kind == "reply":
            self.on_answer(event, event["from"], "reply", event["text"])
        elif kind == "status":
            self.on_answer(event, event["member"], event["status"], event.get("text"))
        elif kind == "team":
            self.visibility_changed(event["visibility"])
            self.resync_cache()
        elif kind == "card":
            self.queue_cache(("drop", event["member"], event["card"]) if event.get("removed") else ("card", event["member"], event["card"], event["hash"]))
        elif kind == "cards":
            self.queue_cache(("cards", event["member"]))
        elif kind == "resync":
            self.resync_cache()
            self.shared.compare_all()
        elif kind == board_shared.FEATURE:
            self.shared.heard(event)
        elif kind == "tracked":
            self.on_tracked(event)
        elif kind == "trackers":
            self.on_trackers(event)
        elif kind == "ended":
            self.talks.on_ended(event)
        else:
            # A newer hub's event: skipped and counted, not quarantined (the quarantine is for events that fail).
            self.late.skip(event.get("seq"))

    # The sender: the outbox in order, and the page's presence.

    def send_loop(self):
        delay, told, told_at = BACKOFF_FIRST, None, 0.0
        while True:
            self.wake.wait(timeout=self.next_wait())
            self.wake.clear()
            try:
                team = self.team()
                if team is None:
                    continue
                if self.removed():
                    if self.leaving():
                        self.finish_leave(team)  # the leave had arrived, or an admin was quicker
                    else:
                        self.settle_removal()
                        self.drop_colleagues(team)
                    continue
                self.catch_up()
                if self.state != "connected":
                    continue
                self.send_removals(team)
                if self.leaving():
                    self.finish_leave(team)
                    continue
                self.flush(team)
                page = self.pages() > 0
                if page != told or time.monotonic() - told_at > PRESENCE_SECONDS:
                    hub_request(team["hub"], team["token"], "POST", "/api/presence", {"page": page})
                    told, told_at = page, time.monotonic()
                self.sync_cards(team)
                delay = BACKOFF_FIRST
                self.files_work()
            except Exception as error:
                # Any error ends this cycle only: the thread carries removals, notes and the leave, so it never stops.
                if of_a_file(error):
                    self.file_failed(error)
                elif isinstance(error, (OSError, http.client.HTTPException)):
                    self.error = "the hub did not answer: " + str(error)
                else:
                    traceback.print_exc()
                    self.error = "sharing failed: " + repr(error)
                time.sleep(delay)
                delay = min(delay * 2, BACKOFF_MAX)
                self.wake.set()

    def catch_up(self):
        """Does what a write of the store left over because a file was in use."""
        self.ask_after_restore()
        if self.unjudged:
            files_tried(lambda: self.judge_removals(()))
        while self.untracks:
            member_id, card_id, target = track = self.untracks.pop(0)
            try:
                self.queue("/api/untrack", {"member": member_id, "card": card_id, "target": target})
            except Refused:
                pass  # as in queue_untrack
            except LocalFile:
                self.untracks.insert(0, track)
                raise

    def flush(self, team):
        """Posts the outbox, oldest first. An entry leaves the outbox when the hub took it, or refused it for good (a
        4xx other than 401). A 401 means the member was removed: the flush stops and nothing more is queued. A hub
        that does not answer stops the flush with OSError. Holds link_lock throughout, so a leave waits for it."""
        with self.link_lock:
            while self.team() == team and not self.removed():
                outbox = [entry for entry in self.read_outbox() if not (self.private_unread() and entry["path"] == board_links.LINK)]
                if not outbox:
                    return
                entry = self.without_private_name(self.shared.work.as_now(outbox[0]))
                try:
                    status, answer = hub_request(team["hub"], team["token"], "POST", entry["path"], entry["body"])
                except (OSError, http.client.HTTPException) as error:
                    if not isinstance(error, NotReached):
                        self.note_tried(entry)
                    raise
                if status == 401:
                    self.mark_removed(401, answer, team)
                    return
                if status >= 500 or status == 429:  # 429: too many for now; it stays and goes at the next flush
                    self.error = "the hub refused a change (" + str(status) + "): " + str(answer.get("error"))
                    if status >= 500:
                        self.note_tried(entry)
                    raise OSError(self.error)
                if entry["path"] == "/api/send" and status == 409 and KNOWN_NOTE in str(answer.get("error")):
                    status, answer = 200, {}  # it went out before, and the hub no longer remembers the press: only its answer was lost
                if entry["path"] == "/api/send" and self.goes_to_the_rest(entry, status, answer):
                    continue
                if entry["path"] == board_shared.LINE and self.shared.goes_without(entry, status, answer):
                    continue
                if entry["path"] in board_links.PATHS:
                    self.shared.work.answered(entry, status)
                elif status != 200 and entry.get("mark"):
                    pass
                elif status != 200:
                    self.error = "the hub refused a change for good (" + str(status) + "): " + str(answer.get("error"))
                    self.refused(entry, self.error)
                elif entry["path"] == "/api/send":
                    self.on_sent(entry["body"]["clientId"], answer.get("to") or [])
                elif entry["path"] == board_shared.LINE:
                    self.shared.took(entry)
                self.change_outbox(lambda outbox: [e for e in outbox if e["clientId"] != entry["clientId"]])

    def without_private_name(self, entry):
        """An entry of the outbox without the name of a board that became private while it waited."""
        area = entry["body"].get("area")
        if area is None or self.store is None or not (self.private_unread() or board_private.is_name_of_one(self.store.private_boards, area)):
            return entry
        return dict(entry, body={key: value for key, value in entry["body"].items() if key != "area"})

    def note_tried(self, entry):
        """This change went to the hub and no answer came, so the hub may have it. The next flush finds out. A leave before that
        cannot (not_sent)."""
        self.change_outbox(lambda outbox: [dict(e, tried=True) if e["clientId"] == entry["clientId"] else e for e in outbox])

    def goes_to_the_rest(self, entry, status, answer):
        """The hub refused a note because some of its receivers are no longer on the team: it goes to the others, once, and
        the ask it came from, its tracking card and the chat say who did not get it. False for any other answer, and when
        nobody is left. What is said comes first: after a crash it is said again in the same places."""
        note_id, to, error = entry["body"]["clientId"], entry["body"].get("to"), str(answer.get("error"))
        if status != 400 or not error.startswith(NOT_ON_TEAM) or entry.get("rest") or not isinstance(to, list):
            return False
        gone = [member for member in to if member in error[len(NOT_ON_TEAM):].split(", ")]
        rest = [member for member in to if member not in gone]
        if not gone or not rest:
            return False
        with self.store.lock:
            track, wait, at = self.store.get("streams", "track-" + note_id), self.wait_of(note_id), now_text()
            known = {member["id"]: member["name"] for member in (track["data"]["team"]["to"] if track else wait["data"]["note"]["to"] if wait else [])}
            name = lambda member: known.get(member) or self.names.get(member, member)
            writes, missed = [], [name(member) for member in gone]
            if track:
                writes.append({"op": "update", "collection": "streams", "doc_id": track["id"], "data": {"team": {"status": {member: {"left": True} for member in gone}}}})
            if wait:
                status = {**wait["data"]["note"]["status"], **{member: dict(wait["data"]["note"]["status"].get(member) or board_notes.no_sign(name(member)), left=True) for member in gone}}
                writes.append({"op": "update", "collection": "items", "doc_id": wait["id"], "data": {"note": {"status": status}}})
            ask = self.ask_of_note(note_id)
            if ask:
                told = lambda record: dict(record, to=", ".join(name(member) for member in rest), missed=missed)
                writes.append({"op": "update", "collection": "items", "doc_id": ask["id"], "data": {
                    "sentNotes": [told(record) if record.get("noteId") == note_id else record for record in ask["data"]["sentNotes"]],
                    "sent": told(ask["data"]["sent"]) if (ask["data"].get("sent") or {}).get("noteId") == note_id else ask["data"].get("sent")}})
            if entry.get("card") and self.store.get("streams", entry["card"]):
                writes.append(talk(entry["card"], "you", "note", " and ".join(missed) + " did not get the note: no longer on the team.", at, doc_id="missed-" + note_id))
            if writes:
                self.store.write(writes)
        self.change_outbox(lambda outbox: [dict(e, body=dict(e["body"], to=rest), rest=True) if e["clientId"] == entry["clientId"] else e for e in outbox])
        return True

    def ask_of_note(self, note_id):
        """The ask this note went out from, or None. Called with the store's lock."""
        return next((doc for doc in self.store.docs["items"].values()
                     if any(record.get("noteId") == note_id for record in doc["data"].get("sentNotes") or [])), None)

    def opened_again(self, note_id):
        """The writes that take back, on the ask of a note nobody got, that it was sent. The ask is open again when the send closed it,
        or the card did as the person marked it done: with an answer of the person's in it, it is answered again. A card that is done
        or archived comes back to the person, or nobody would see that the note did not go out."""
        ask = self.ask_of_note(note_id)
        if ask is None:
            return []
        data = ask["data"]
        fields = {"sentNotes": [record for record in data["sentNotes"] if record.get("noteId") != note_id]}
        if (data.get("sent") or {}).get("noteId") == note_id:
            fields["sent"] = None
        writes = [{"op": "update", "collection": "items", "doc_id": ask["id"], "data": fields}]
        with_the_card = data.get("answer") == board_close.CLOSED
        if data.get("status") == "closed" and (data.get("choice") == SENT_BY_BOARD or with_the_card):
            fields.update(status="open", choice=None, repliedAt=None, seenAt=None)
            if with_the_card:
                fields["answer"] = None
                if data.get("choice") != SENT_BY_BOARD and (data.get("choice") or data.get("reply") or data.get("files")):
                    fields.update(status="answered", choice=data.get("choice"), repliedAt=data.get("repliedAt"))
        card = self.store.get("streams", data.get("stream"))
        if card and (card["data"].get("state") == "done" or card["data"].get("archived")):
            writes.append({"op": "update", "collection": "streams", "doc_id": card["id"], "data": {"state": "you", "archived": False}})
        return writes

    def refused(self, entry, why):
        """A change the hub refused for good shows on its card. A note or an answer from an ask: the ask is open again, and its tracking card
        ends. Any other note: its tracking card says so, in place of what it waited on. A reply, a take, a done, or a note without
        a tracking card: the card it went from gets the board's own line "Not delivered: ...". The words are the hub's, so they are
        cut, and never stand as the person's. A line of a discussion is on no card: board_shared keeps it."""
        path, at, why = entry["path"], now_text(), first_line(why, REFUSAL_MAX)
        if path == board_shared.LINE:
            self.shared.refused(entry, why)
            return
        with self.store.lock:
            asked = self.opened_again(entry["clientId"]) if path in ("/api/send", "/api/reply") else []
            wait = self.wait_of(entry["clientId"]) if path == "/api/send" else None
            if wait:
                self.wait_refused(wait, why, bool(asked))
            track = self.store.get("streams", "track-" + entry["clientId"]) if path == "/api/send" else None
            if track and not asked and str(track["data"].get("summary")).startswith(board_notes.NOT_SENT):
                pass  # it ended so before a stop
            elif track:
                fields = {"state": "done", "archived": True, "blocked": None, "summary": board_notes.NOT_SENT + why} if asked else {"blocked": board_notes.NOT_SENT + why}
                if track["data"]["team"].get("stopped") and not asked:
                    fields["state"] = "blocked"  # the person stopped waiting for an answer to a note that nobody got
                self.store.write([{"op": "update", "collection": "streams", "doc_id": track["id"], "data": dict(fields, **touched(at))}] + asked)
                if not asked:
                    return
            elif asked:
                self.store.write(asked)  # apart from the line below, which writes the same card
            card_id = entry.get("card") or ("note-" + entry["body"]["noteId"] if path in ("/api/reply", "/api/take", "/api/done") else None)
            if self.store.get("talk", "reply-" + entry["clientId"]):  # nobody can read it, and it is no last word
                self.store.write([{"op": "update", "collection": "talk", "doc_id": "reply-" + entry["clientId"], "data": {"notSent": True}}])
            if card_id and self.store.get("streams", card_id):
                self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": touched(at)},
                                  talk(card_id, "board", "update", "Not delivered: " + why, at, doc_id="undelivered-" + entry["clientId"])])

    def wait_refused(self, wait, why, asked):
        """Nobody got the note this wait is about. From an ask, which is open again with the note in it, the wait goes. Else it becomes an ask
        that says so, also on a card that is done or archived, which comes back for it."""
        if asked and len(wait["data"]["note"]["ids"]) == 1:
            self.store.write([{"op": "delete", "collection": "items", "doc_id": wait["id"]}])
            return
        card = self.store.get("streams", wait["data"]["stream"])
        back = card is not None and (card["data"].get("state") == "done" or card["data"].get("archived"))
        if board_notes.replies_of(wait["data"]):  # an answer to an earlier note is there: the wait is as before the press, and the line in the chat says what did not go out
            note, before = wait["data"]["note"], wait["data"]["note"].get("before") or {}
            self.write_wait(wait, dict(note, status={**note["status"], **{key: entry for key, entry in (before.get("status") or {}).items() if entry}}, onItsWay=None, before=None))
            return
        item = self.boards_ask(wait, dict(wait["data"]["note"], refused=True, onItsWay=None, before=None), "Your note was not sent", [{"t": "p", "v": "Not sent: " + why}])
        self.store.write([{"op": "set", "collection": "items", "doc_id": wait["id"], "data": item}]
                         + ([{"op": "update", "collection": "streams", "doc_id": card["id"], "data": {"state": "you", "archived": False}}] if back else []))

    def queue(self, path, body, card=None, title=None, mark=False):
        """Adds a change to the outbox. `card` is the card a refusal is told on, for a note without a tracking card, and `title` that of the discussion a line is for. `mark`: it only says that
        the person read something, and a refusal is told nowhere. The link is asked
        about with the outbox held: a leave marks the board as leaving before it empties the outbox (not_sent), so a change is in
        there by then or is refused."""
        board_teamfiles.words_go_out()
        client_id = body.get("clientId") or new_id()
        body = dict(body, clientId=client_id)
        if isinstance(body.get("text"), str):  # whoever wrote it: only the person's press puts a file on words (board_teamfiles.py)
            body["text"] = board_teamfiles.plain(body["text"], self.files_made)

        def added(outbox):
            self.require_link()
            return outbox + [dict({"clientId": client_id, "path": path, "body": body}, **({"card": card} if card else {}), **({"title": title} if title else {}), **({"mark": True} if mark else {}))]
        self.change_outbox(added)
        self.wake.set()
        return client_id

    # Shared cards: the ledger, the removals, and the sync by state.

    def ledger(self):
        ledger = read_file(self.board_dir / SHARED_FILE, {})
        return ledger if isinstance(ledger, dict) else {}

    def removals(self):
        removals = read_file(self.board_dir / REMOVALS_FILE, [])
        return removals if isinstance(removals, list) else []

    def cards_written(self, card_ids, restore=False):
        """The store's hook after each batch, with the cards it touched (a card, its work, or an item through its card).
        Marks them and their descendants dirty, and queues at once the removal of any that is on the hub and may no longer
        be (private, archived, deleted, held back, moved under an excluded card). A restore asks the sharing question
        again: a restored card may have lost a later Private tick. First, a blocked-by card these writes took out of
        blocked is released (release_blocked). Called with the store's lock held, so no file is waited for: what one that is in use
        keeps from being done, the sender does (catch_up)."""
        self.restore_unasked = self.restore_unasked or restore
        with files_once():
            try:
                if restore:
                    self.settle_drafts(restored=True)
                else:
                    self.release_blocked(card_ids)
                if self.team() is None:
                    self.restore_unasked = False
                    return
                self.shared.cards_written(self.with_descendants(card_ids))  # a card is private through its parent too
                self.ask_after_restore()
                with self.share_lock:
                    marked, now = self.with_descendants(card_ids), time.monotonic()
                    for card_id in marked:
                        self.dirty.setdefault(card_id, now)
                    self.last_dirty = now
                    self.judge_removals(marked)
            except Exception:
                if self.restore_unasked:
                    with contextlib.suppress(OSError):
                        (self.board_dir / RESTORED_FILE).touch()  # keeps it over a restart
                # A removal may not be queued: the next cycle does it, and compares every card with what the hub holds.
                self.unjudged |= self.with_descendants(card_ids)
                self.reconcile_due = True
                raise
            finally:
                self.wake.set()

    def with_descendants(self, card_ids):
        cards = {card_id: doc["data"] for card_id, doc in self.store.docs["streams"].items()}
        return set(card_ids).union(*(descendants(cards, card_id) for card_id in card_ids))

    def judge_removals(self, card_ids):
        """queue_removals for these cards and for those it failed for before."""
        # The store's lock first, then the share lock: the order a write's hook takes them in.
        with self.store.lock, self.share_lock:
            self.unjudged |= set(card_ids)
            self.queue_removals(list(self.unjudged))
            self.unjudged = set()

    def ask_after_restore(self):
        """Asks the sharing question again after a restore. Until that is written the board shares nothing (sharing_on)."""
        if self.restore_unasked:
            self.update_state(sharing=None, ask="restore")
            self.restore_was_asked()

    def restore_was_asked(self):
        self.restore_unasked = False
        with contextlib.suppress(OSError):
            (self.board_dir / RESTORED_FILE).unlink(missing_ok=True)

    def queue_removals(self, card_ids):
        """Adds to the removals each of these cards the hub holds, or may get by a put on its way, that is no longer shared as
        it stands. Called with the store's lock."""
        ledger = self.ledger()
        on_hub = [card_id for card_id in card_ids if (ledger.get(card_id) or {}).get("hash") or card_id in self.perhaps_on_hub]
        if not on_hub:
            return
        view = self.view()
        going = []
        for card_id in on_hub:
            status, reason, _ = self.judge(card_id, view)
            if status != "shared":
                going.append(card_id)
                if status != "excluded":
                    ledger[card_id] = dict(ledger.get(card_id) or {"hash": None}, status=status, reason=reason)
        if going:
            private_write(self.board_dir / SHARED_FILE, ledger)
            private_write(self.board_dir / REMOVALS_FILE, list(dict.fromkeys(self.removals() + going)))

    def view(self):
        """What judging a card needs, read under the store's lock: the cards, their items and work counts, meta/board,
        the team's visibility, the tokens never to share, and the cards over the 2,000 cap (the oldest done ones first)."""
        with self.store.lock:
            docs = dict(self.store.docs["streams"])
            items = {}
            for item in self.store.docs["items"].values():
                items.setdefault(item["data"].get("stream"), []).append(item["data"])
            work = {doc["id"]: board_work.counts(doc["data"]) for doc in self.store.docs[board_work.COLLECTION].values()}
            meta = (self.store.get("meta", "board") or {"data": {}})["data"]
        cards = {card_id: doc["data"] for card_id, doc in docs.items()}
        visibility = self.visibility()
        team = self.team() or {}
        shareable = [card_id for card_id in cards if board_share.exclusion(card_id, cards, meta, visibility) is None]
        over = set()
        if len(shareable) > MEMBER_CARDS_MAX:
            done = sorted((card_id for card_id in shareable if cards[card_id].get("state") == "done"), key=lambda card_id: str(cards[card_id].get("updatedAt") or ""))
            over = set(done[:len(shareable) - MEMBER_CARDS_MAX])
        return {"docs": docs, "cards": cards, "items": items, "work": work, "meta": meta, "visibility": visibility, "over": over,
                "tokens": self.secret_tokens(team)}

    def judge(self, card_id, view):
        """(status, reason, shared form) of one card: excluded, held, too large, over the cap, or shared."""
        reason = board_share.exclusion(card_id, view["cards"], view["meta"], view["visibility"])
        if reason:
            return "excluded", reason, None
        if card_id in view["over"]:
            return "over the cap", "over the team's 2,000 cards: the oldest done cards are left out first", None
        card, items, work = view["cards"][card_id], view["items"].get(card_id, []), view["work"].get(card_id)
        form = board_share.shared_form(card_id, card, items, view["visibility"], work=work)
        form = board_share.for_hub(form, self.hub_fields)
        whole_form = board_share.for_hub(board_share.shared_form(card_id, card, items, view["visibility"], whole=True, work=work), self.hub_fields)
        status, reason, found = board_share.verdict(view["docs"][card_id], form, view["tokens"], whole_form)
        self.findings[card_id] = found
        return status, reason, form

    def next_wait(self):
        """How long the sender sleeps: until the dirty cards are due, 5 s at most."""
        with self.share_lock:
            if not self.dirty:
                return 5
            first = min(self.dirty.values())
            due = min(self.last_dirty + QUIET_SECONDS, first + MOST_SECONDS)
        return max(0.1, min(5, due - time.monotonic()))

    def cards_due(self):
        with self.share_lock:
            if not self.dirty:
                return False
            now = time.monotonic()
            return now - self.last_dirty >= QUIET_SECONDS or now - min(self.dirty.values()) >= MOST_SECONDS

    def post_cards(self, team, body):
        """Posts puts and drops. Any failure, an answer lost on the way included, leaves the hub's copy unknown: the
        next cycle compares every card with what the hub holds. A put may still arrive after that, so one more compare
        follows some minutes later."""
        try:
            status, answer = hub_request(team["hub"], team["token"], "POST", "/api/cards", body, timeout=30)
        except Exception as error:
            self.reconcile_due = True
            if body.get("put") and not isinstance(error, NotReached):
                self.compare_later = time.monotonic() + COMPARE_LATER_SECONDS
            raise
        if status == 401:
            self.mark_removed(401, answer, team)
            return None
        if status == 413:  # the hub took nothing, and send_cards handles it: no reason to compare again
            raise BodyTooLarge(str(answer.get("error")))
        if status != 200:
            self.reconcile_due = True
            self.error = "the hub refused the cards (" + str(status) + "): " + str(answer.get("error"))
            raise OSError(self.error)
        return answer

    def send_removals(self, team):
        """Posts the pending removals, first in every cycle, so a failing note never holds one back."""
        with self.link_lock:
            if self.team() == team:
                self.post_removals(team)

    def post_removals(self, team):
        """The pending removals that still hold: the ids of the cards taken off the hub, or None when this member was removed. Called
        with link_lock."""
        ids = files_tried(self.removals_that_hold)
        if not ids:
            return []
        with self.store.lock:
            docs = self.store.docs["streams"]
            archived = [card_id for card_id in ids if card_id in docs and docs[card_id]["data"].get("archived") is True]
        answer = self.post_cards(team, dict({"drop": ids}, **({"archived": archived} if archived else {})))
        if answer is None:
            return None

        def keep():
            with self.share_lock:
                private_write(self.board_dir / REMOVALS_FILE, [card_id for card_id in self.removals() if card_id not in ids])
                ledger = self.ledger()
                for card_id in ids:
                    entry = ledger.get(card_id)
                    if entry is None:
                        continue
                    if entry.get("status") == "shared":
                        del ledger[card_id]
                    else:
                        ledger[card_id] = dict(entry, hash=None)
                private_write(self.board_dir / SHARED_FILE, ledger)
        files_tried(keep)
        return ids

    def removals_that_hold(self):
        """The queue, without the cards that are shared again by now, such as one ticked private and back: those stay on the hub and are
        looked at like any changed card. With the sharing question open every removal holds, since nothing would put the card again."""
        with self.store.lock, self.share_lock:
            ids = self.removals()
            if not ids or not self.sharing_on():
                return ids
            view = self.view()
            back = {card_id for card_id in ids if card_id in view["cards"] and self.judge(card_id, view)[0] == "shared"}
            if back:
                ids = [card_id for card_id in ids if card_id not in back]
                private_write(self.board_dir / REMOVALS_FILE, ids)
                now = time.monotonic()
                for card_id in back:
                    self.dirty.setdefault(card_id, now)
                self.last_dirty = now
            return ids

    def finish_leave(self, team):
        """The pending leave: the hub confirms (or says the member is gone), then the board forgets the team."""
        with self.link_lock:
            if self.team() != team:
                return  # the person pressed Leave again meanwhile, and may be on another team
            status, answer = hub_request(team["hub"], team["token"], "POST", "/api/leave", {})
            if status not in (200, 401):
                raise OSError("the hub did not confirm the leave (" + str(status) + "): " + str(answer.get("error")))
            self.forget()

    def check_visibility(self, team):
        """Reads the team's visibility from the roster, so a board that missed the team event catches up."""
        status, answer = hub_request(team["hub"], team["token"], "GET", "/api/members")
        if status == 200 and isinstance(answer.get("team"), dict):
            with self.link_lock:  # which a leave and a join take
                if self.team() != team:
                    return
                files_tried(lambda: self.visibility_changed(answer["team"].get("visibility")))
                files_tried(lambda: self.asked_since_switch(answer["team"]))

    def asked_since_switch(self, hub_team):
        """A switch there and back while the board was stopped leaves the visibility as it was, but the team went
        public after the person's answer: the question is asked again."""
        switched = parse_utc(hub_team.get("visibilityAt"))
        with self.state_lock:
            state = self.read_state()
            sharing = state.get("sharing")
            answered = parse_utc(sharing.get("at")) if isinstance(sharing, dict) else None
            if hub_team.get("visibility") == "public" and switched and answered and switched > answered and not state.get("ask"):
                self.update_state(sharing=None, ask="public")

    def visibility_changed(self, visibility):
        """The admin changed the team's default. Every card's sharedUnder changes, so every card is compared again;
        cards no longer shared are removed. From private to public the person is asked again: the switch never shares
        anything on its own."""
        visibility = "private" if visibility == "private" else "public"
        ticked_public = self.ticked_public()  # before state_lock: a write's hook holds the store's lock and then takes state_lock
        with self.state_lock:
            before = self.visibility()
            if before == visibility:
                return
            changes = {"visibility": visibility}
            if visibility == "public":
                changes.update(sharing=None, ask="join" if self.joining() else "public")
            elif self.read_state().get("ask") in ("join", "public"):
                # On a private team only cards ticked public go out. After a join those ticks may be from another team.
                ticked = self.joining() and bool(ticked_public)
                changes.update(ask="ticked" if ticked else None, joining=ticked)
            self.update_state(**changes)
        if self.store is not None:
            self.reconcile_due = True  # first, since a second try finds the visibility changed and ends above
            self.wake.set()
            self.shared.cards_written(list(self.store.docs["streams"]))
            self.judge_removals(list(self.store.docs["streams"]))

    def sync_cards(self, team):
        """Sends the cards that changed, or after a (re)connect every card: puts in batches of at most 512 KB, drops
        for cards that are no longer shared, then reconciled. The ledger follows the hub's answers."""
        if self.compare_later is not None and time.monotonic() >= self.compare_later:
            self.compare_later, self.reconcile_due = None, True
        full, self.reconcile_due = self.reconcile_due, False  # before the hub is asked, so that a request made meanwhile stays
        if full:
            try:
                self.check_visibility(team)
                self.read_hub_fields(team)
            except Exception:
                self.reconcile_due = True
                raise
        if not self.sharing_on():
            # Nothing is due before the person answers the sharing question. The answer asks for a full compare (share), as do a
            # switch of the team and the next connect. Taking away does not wait for it: a compare that is due does that part.
            with self.share_lock:
                self.dirty = {}
            if full:
                self.take_away(team)
            return
        if not full and not self.cards_due():
            return
        with self.link_lock:
            if self.team() != team:
                return
            with self.share_lock:
                marked, self.dirty = self.dirty, {}
            reconciled = False
            try:
                reconciled = self.send_cards(team, full, marked)
            except Exception:
                with self.share_lock:
                    for card_id, at in marked.items():
                        self.dirty.setdefault(card_id, at)
                raise
            finally:
                if full and not reconciled:
                    self.reconcile_due = True

    def take_away(self, team):
        """The part of a full compare that shares nothing: the removal of each card the hub holds and that may not be there."""
        with self.link_lock:
            if self.team() != team:
                return
            try:
                held = self.read_held(team)
                if held:
                    files_tried(lambda: self.judge_removals(held))
                    self.wake.set()  # the removals go out first in the next cycle
            except Exception:
                self.reconcile_due = True
                raise

    def read_held(self, team):
        """What the hub holds of this board's cards, {card id: hash, or None for one put before the last switch of the team}, and the
        ledger follows it. None when the hub cannot say."""
        status, answer = hub_request(team["hub"], team["token"], "GET", "/api/cards/mine")
        if status == 401:
            self.mark_removed(401, answer, team)
            return None
        if status == 404:
            self.error = "the hub does not take shared cards yet: update river_hub.py on the hub"
            return None
        if status != 200:
            raise OSError("the hub did not list this board's cards (" + str(status) + ")")
        held = answer.get("cards") or {}

        def follow_hub():
            with self.store.lock, self.share_lock:
                old = self.ledger()
                ledger = {card_id: dict(old.get(card_id) or {}, hash=value, status=(old.get(card_id) or {}).get("status") or "shared") for card_id, value in held.items()}
                ledger.update({card_id: dict(entry, hash=None) for card_id, entry in old.items() if card_id not in held and entry.get("status") != "shared"})
                private_write(self.board_dir / SHARED_FILE, ledger)
                self.perhaps_on_hub = {card_id for card_id, value in held.items() if not value}
        files_tried(follow_hub)
        return held

    def read_hub_fields(self, team):
        """The optional form keys the hub takes, from its hello, read before the full compare of every (re)connect. A
        hub before 0.37.0 lists none and refuses a card with an unknown key, so the puts leave them out. A hub updated
        since is read at the next (re)connect, whose full compare then puts again the cards that have them."""
        status, answer = hub_request(team["hub"], team["token"], "GET", "/api/hello")
        fields = answer.get("fields") if status == 200 else None
        known = set(board_share.OPTIONAL_KEYS) | {board_share.DECISION_IDS}
        self.hub_fields = known.intersection(field for field in fields if isinstance(field, str)) if isinstance(fields, list) else set()

    def send_cards(self, team, full, marked):
        """Sends the marked cards, or compares every card (`full`). True when the hub took a full compare as complete."""
        on_hub = set()  # on a full compare: every card the hub holds, also one it lists with no hash (see river_hub)
        if full:
            held = self.read_held(team)
            if held is None:
                return
            on_hub = set(held)
        view = self.view()
        ledger = files_tried(self.ledger)
        candidates = set(view["cards"]) | set(ledger) if full else set(marked) | set(view["over"]) | self.over_before
        self.over_before = set(view["over"])
        puts, drops, archived = [], [], set()
        for card_id in sorted(candidates):
            entry = ledger.get(card_id) or {}
            status, reason, form = self.judge(card_id, view) if card_id in view["cards"] else ("excluded", "deleted", None)
            if status == "shared":
                value = board_share.form_hash(form)
                if entry.get("hash") != value:
                    puts.append((card_id, form))
                else:
                    ledger[card_id] = dict(entry, status="shared", reason=None)
                continue
            if entry.get("hash") or card_id in on_hub:
                drops.append(card_id)
                if reason == "archived":
                    archived.add(card_id)  # the hub keeps counting it in Insights
            if status == "excluded":
                ledger.pop(card_id, None)
            else:
                ledger[card_id] = dict(entry, status=status, reason=reason)
        # Batches of at most 512 KB as sent (UTF-8 JSON). A body the hub still finds too large is split in half; a
        # single card it refuses that way is marked refused.
        batches, size = [[]], len(json.dumps(drops, ensure_ascii=False).encode("utf-8"))
        for card_id, form in puts:
            bytes_ = len(json.dumps({"id": card_id, "card": form}, ensure_ascii=False).encode("utf-8")) + 1
            if batches[-1] and size + bytes_ > POST_CARDS_MAX:
                batches.append([])
                size = 0
            batches[-1].append((card_id, form))
            size += bytes_
        waiting = [(batch, drops if index == 0 else []) for index, batch in enumerate(batches)]
        left_here, first = False, True
        while waiting:
            if not first:  # a card made private meanwhile does not wait for the rest of a long upload
                gone = self.post_removals(team)
                if gone is None:
                    return
                kept = files_tried(self.ledger) if gone else {}
                for card_id in gone:
                    if card_id in kept:
                        ledger[card_id] = kept[card_id]
                    else:
                        ledger.pop(card_id, None)
            first = False
            batch, batch_drops = waiting.pop(0)
            judged, batch = batch, self.still_shared(batch)
            left_here = left_here or len(batch) < len(judged)
            body = {"put": [{"id": card_id, "card": form} for card_id, form in batch], "drop": batch_drops}
            if not body["put"] and not body["drop"]:
                continue
            if archived & set(batch_drops):
                body["archived"] = [card_id for card_id in batch_drops if card_id in archived]
            if full:
                body["seed"] = True  # a full upload: the hub does not count these lines as cards opened
            try:
                answer = self.post_cards(team, body)
            except BodyTooLarge as error:
                if len(batch) > 1:
                    half = len(batch) // 2
                    waiting[0:0] = [(batch[:half], batch_drops), (batch[half:], [])]
                elif batch and batch_drops:
                    waiting[0:0] = [([], batch_drops), (batch, [])]
                elif batch:
                    ledger[batch[0][0]] = dict(ledger.get(batch[0][0]) or {"hash": None}, status="refused", reason="too large for the hub: " + str(error))
                else:
                    raise OSError("the hub refused the drops as too large: " + str(error))
                continue
            if answer is None:
                return
            for card_id in body["drop"]:
                if card_id in ledger:
                    ledger[card_id] = dict(ledger[card_id], hash=None)
            for card_id, value in (answer.get("hashes") or {}).items():
                ledger[card_id] = {"hash": value, "status": "shared", "reason": None}
            for card_id, why in (answer.get("refused") or {}).items():
                ledger[card_id] = dict(ledger.get(card_id) or {"hash": None}, status="refused", reason=str(why))
        # Merge only the entries this send decided, so marks the write hook set meanwhile on other cards stay. A card
        # written while its put was on the way had no hash when the hook looked: it is judged again now.
        def merge():
            with self.store.lock, self.share_lock:
                current = self.ledger()
                for card_id in candidates:
                    if card_id in ledger:
                        current[card_id] = ledger[card_id]
                    else:
                        current.pop(card_id, None)
                private_write(self.board_dir / SHARED_FILE, current)
                self.perhaps_on_hub -= {card_id for card_id, _ in puts}  # the ledger says it now
                self.queue_removals([card_id for card_id, _ in puts if card_id in self.dirty])
        files_tried(merge)
        return full and not left_here and self.post_cards(team, {"reconciled": True}) is not None

    def still_shared(self, batch):
        """The cards of a batch that may go out at this moment, as they stand now. Since they were judged the person may have
        made one private, or a restore may have opened the sharing question. The store's lock is held for the whole look, as it
        is for every write and its hook, so a card is never judged by half of a change. From here on the hub may get them, so a write
        that ends the sharing of one queues its removal."""
        if not batch:
            return []
        with self.store.lock:
            if not self.sharing_on():
                return []
            view = self.view()
            judged = [(card_id, *self.judge(card_id, view)) for card_id, _ in batch if card_id in view["cards"]]
            going = [(card_id, form) for card_id, status, _, form in judged if status == "shared"]
            self.perhaps_on_hub |= {card_id for card_id, _ in going}
        return going

    # The sharing question and the team's default.

    def share(self, body):
        """The person's answer to the sharing question: new-only (every card gets the Private tick, also one that was public when the question came,
        without touching updatedAt), all, or choose (with `cards`, the ids to share; the others get the tick). No answer takes a Private
        tick off. The ticks are written first and the answer after, so a crash between
        them leaves the question open, never sharing on with the ticks missing. `private`: the boards that become private with the answer,
        each {area} or {session}. They are written in one batch with the ticks, so none of their cards is ever shared.
        `seen`, which goes with `private`: which card stood on which board as the person saw it (board_private.seen_on). A card made or moved since
        gets the tick whatever the answer is, and a line in its chat. So do the cards of a board that was removed meanwhile."""
        self.require_link()
        answer, chosen = body.get("answer"), body.get("cards")
        if answer not in ("new-only", "all", "choose"):
            raise Refused(400, "answer is new-only, all or choose")
        if answer == "choose" and not (isinstance(chosen, list) and all(isinstance(card_id, str) for card_id in chosen)):
            raise Refused(400, "choose needs cards, a list of card ids to share")
        closed = body.get("private", [])
        if not (isinstance(closed, list) and all(isinstance(place, dict) for place in closed)):
            raise Refused(400, "private is a list of boards")
        if closed and "seen" not in body:
            raise Refused(400, "private needs seen: the cards on each board")
        chosen = set(chosen or [])
        visibility = self.visibility()
        asking = not self.sharing_on()  # the same answer once more, when nothing is asked, leaves the cards that are public by then
        with self.store.lock:
            writes, lines, boards, entries, home = [], [], self.store.private_boards, self.store.areas(), self.store.home_session()
            seen = board_private.seen_on(body["seen"], home) if "seen" in body else None
            for place in closed:
                if place.get("area") and not any(entry["id"] == place["area"] for entry in entries):
                    continue  # removed meanwhile: its cards stand on another board than the person saw
                boards = board_private.with_board(boards, board_private.place_of(self.store, place), entries, home, True)
            for card_id, doc in self.store.docs["streams"].items():
                if board_private.is_on_one(boards, doc["data"], entries, home):
                    continue  # its board ticks it
                private = doc["data"].get("private")
                if private is True or (private is False and not asking):
                    continue
                changed = seen is not None and doc["data"].get("team") is None and seen.get(card_id) != board_private.key_of(doc["data"], entries, home)
                if changed and not board_share.is_private(doc["data"], visibility):
                    lines.append({"op": "set", "collection": "talk", "doc_id": self.store.new_id("talk"), "data": {"stream": card_id, "item": "", "who": "board", "kind": "update", "at": now_text(),
                                  "text": ("It came from another board" if card_id in seen else "It was made") + " while you chose what your team sees. It stays private."}})
                if changed or answer == "new-only" or (answer == "choose" and card_id not in chosen):
                    writes.append({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"private": True}})
                elif answer == "choose" and visibility == "private" and private is None:
                    writes.append({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"private": False}})
            if writes or closed:
                self.store.write(writes + lines, by_page=answer == "choose", boards=boards)  # which the page alone sends (board_server.team_action)
        self.update_state(sharing={"answer": answer, "at": now_text()}, ask=None, joining=False)
        self.restore_was_asked()
        self.reconcile_due = True
        self.wake.set()
        self.shared.cards_written(list(self.store.docs["streams"]))  # what the team sees of a card, it sees of a work card
        return {"sharing": "on", "ticked": len(writes)}

    def set_visibility(self, body):
        """The admin's switch of the team's default, through the hub's admin route."""
        visibility = body.get("visibility")
        if visibility not in ("public", "private"):
            raise Refused(400, "visibility is public or private")
        answer = self.ask_hub("POST", "/api/team", {"visibility": visibility})
        files_tried(lambda: self.visibility_changed(visibility))
        return answer

    def set_areas(self, body):
        """The admin's list of areas, through the hub's admin route: the hub checks the list and refuses a member
        (403), and its answer or refusal goes back to the page as it is. The roster is read again at once, so the
        cache holds the new list; when that read fails, the next poll brings it."""
        if "area" not in self.hub_fields:  # not read since the start, or a hub before 0.37.0
            team = self.team()
            if team is None:
                raise Refused(409, "this board is not on a team")
            try:
                self.read_hub_fields(team)
            except (OSError, http.client.HTTPException) as error:
                raise HubDown(error)
            if "area" not in self.hub_fields:
                raise Refused(409, "the hub is older than 0.37.0")
        answer = self.ask_hub("POST", "/api/team", {"areas": body.get("areas")})
        self.read_roster_now()
        return answer

    def set_role(self, body):
        """A person's permissions ({member, admin, manager}), through the hub's admin route: the hub refuses a caller who
        is no admin (403), and taking the last admin's permission (409)."""
        try:
            answer = self.ask_hub("POST", "/api/role", {key: body[key] for key in ("member", "admin", "manager") if key in body})
        except Refused as refusal:
            if refusal.status == 404 and str(refusal) == "no such address":
                raise Refused(409, "the hub is older than 0.40.0")
            raise
        self.read_roster_now()
        return answer

    def read_roster_now(self):
        """Reads the roster again after the person changed the team; when that fails, the next poll brings it."""
        try:
            self.poll_roster(reread=False)
        except (Refused, CacheDropped):
            pass

    # The team cache: the roster, the overview and teammates' shared cards, so the page never waits on the hub.

    def cache_path(self):
        return self.board_dir / "data" / CACHE_FILE

    def read_cache(self):
        """The cache as data/team_cache.json last kept it: members (the roster), overview, cards (member id -> card id
        -> {hash, card, effectiveAt}, every member's list) and fetchedAt (the last good hub read); areas (the team's
        list, from the roster read) and memberId (this board's member, so the digest can tell teammates' cards from
        the person's own); insights (the hub's answer for 8 weeks, or null) and insightsAt (when it was read); teamName
        and server ({owner}, null from a hub before 0.48.0), from the roster read, and folder ({now, before}, the team's folder for files, null from a hub that keeps none)."""
        try:
            cache = read_file(self.cache_path(), {})
        except LocalFile:
            cache = {}  # only a copy, which the next full sync reads from the hub again
        cache = cache if isinstance(cache, dict) else {}
        return {"members": cache.get("members"), "overview": cache.get("overview"), "cards": cache.get("cards") or {},
                "fetchedAt": cache.get("fetchedAt"), "areas": cache.get("areas") or [], "memberId": cache.get("memberId"),
                "insights": cache.get("insights"), "insightsAt": cache.get("insightsAt"), "teamName": cache.get("teamName"), "server": cache.get("server"), "folder": cache.get("folder")}

    def save_cache(self):
        """Called with cache_lock held."""
        self.cache_path().parent.mkdir(parents=True, exist_ok=True)
        private_write(self.cache_path(), self.cache)

    def queue_cache(self, task):
        with self.cache_lock:
            self.cache_tasks.append(task)
        self.cache_wake.set()

    def wake_poll(self):
        self.poll_soon = True
        self.cache_wake.set()

    def resync_cache(self):
        self.full_due = True
        self.cache_wake.set()

    def team_tab_open(self):
        """Whether a page shows the Team tab: it says so with its presence."""
        return self.store is not None and hasattr(self.store, "team_tab_open") and self.store.team_tab_open()

    def poll_seconds(self):
        """15 s while a page shows the Team tab, else 60 s."""
        return POLL_TEAM_SECONDS if self.team_tab_open() else POLL_SECONDS

    def insights_seconds(self):
        """5 minutes while a page shows the Team tab, else 30 minutes."""
        return INSIGHTS_TEAM_SECONDS if self.team_tab_open() else INSIGHTS_SECONDS

    def insights_due(self, poll):
        """Whether this pass reads the insights: at a poll once their period has passed, or at any pass when they
        were never read for this membership (a start, a leave, a join, a role change seen at the roster poll)."""
        never = self.insights_read_at == float("-inf")
        return (poll or never) and time.monotonic() >= self.insights_read_at + self.insights_seconds()

    def cache_loop(self):
        """The cache's thread: each pass runs what is due, and the roster and overview poll when its time came."""
        polled_at = float("-inf")  # never: time.monotonic() may start near 0
        while True:
            self.cache_wake.wait(timeout=max(0.1, polled_at + self.poll_seconds() - time.monotonic()))
            self.cache_wake.clear()
            try:
                off = self.team() is None or self.removed()
            except LocalFile as error:
                self.file_failed(error)
                off = True
            if off:
                time.sleep(1)
                continue
            # The page read the cache or turned to the Team tab: the poll comes once 15 s have passed.
            soon, self.poll_soon = self.poll_soon, False
            poll = time.monotonic() >= polled_at + (POLL_TEAM_SECONDS if soon else self.poll_seconds())
            if poll:
                polled_at = time.monotonic()
            insights = self.insights_due(poll)
            try:
                self.refresh_cache(poll, insights)
                if poll:
                    self.look_after_links()
            except LocalFile as error:  # the hub is fine: its last answer stays, and the next pass syncs in full
                self.full_due = True
                self.file_failed(error)
            except Exception as error:  # an answer of an unexpected shape: the thread stays, the next pass syncs in full
                traceback.print_exc()
                self.full_due, self.hub_ok, self.hub_error = True, False, "the team cache failed: " + type(error).__name__ + ": " + str(error)

    def refresh_cache(self, poll=False, insights=False):
        """One pass: a full sync when one is due, else the tasks the events queued, then the poll when asked; then the
        insights when asked. A pass that fails marks a full sync due, so nothing it missed stays missed. A leave
        during the pass drops it."""
        with self.cache_lock:
            self.pass_generation = self.cache_generation
        try:
            if self.full_due:
                self.full_due = False
                with self.cache_lock:
                    self.cache_tasks = []
                self.full_sync()
            else:
                while True:
                    with self.cache_lock:
                        if not self.cache_tasks:
                            break
                        task = self.cache_tasks.pop(0)
                    self.run_cache_task(task)
                if poll:
                    self.poll_roster()
            if insights:
                self.refresh_insights()
        except Refused as refusal:
            self.full_due, self.hub_ok, self.hub_error = True, False, roster_error(refusal)
        except CacheDropped:
            pass

    def keep_pass(self):
        """Called with cache_lock held before a pass changes the cache: refuses when the team was left since the pass
        began, so a left team's cards are not saved again."""
        if self.pass_generation != self.cache_generation:
            raise CacheDropped()

    def hub_read(self, path, query=None):
        """A GET of the hub's for the cache. An answer (a 404 included) counts as the hub heard."""
        try:
            answer = self.ask_hub("GET", path + ("?" + urlencode(query) if query else ""))
        except Refused as refusal:
            if refusal.status == 404:
                self.heard_hub()
            raise
        self.heard_hub()
        return answer

    def heard_hub(self):
        with self.cache_lock:
            self.keep_pass()
            self.cache["fetchedAt"] = now_text()
        self.hub_ok, self.hub_error = True, ""

    def poll_roster(self, reread=True):
        """The roster, the team's areas and today's overview; a member the roster no longer lists leaves the cache
        with their cards. With reread, the list of each member whose changedAt moved is read again, so the cache
        follows a hub that sends no card events."""
        with self.cache_lock:
            before = {m["id"]: m.get("changedAt") for m in self.cache["members"] or []}
            row_before = member_row(self.cache["members"], self.cache["memberId"])
        members, hub_team = self.roster()
        me = (self.team() or {}).get("memberId")
        row = member_row(members, me)
        if row_before is not None and row is not None and permissions_of(row) != permissions_of(row_before):
            # The hub filters insights and the cards' work counts by permission: both are read again.
            self.insights_read_at = float("-inf")
            self.resync_cache()
        overview = self.hub_read("/api/overview", {"since": local_midnight()})
        areas = hub_team.get("areas") if isinstance(hub_team, dict) and isinstance(hub_team.get("areas"), list) else []
        with self.cache_lock:
            self.keep_pass()
            for member_id in set(self.cache["cards"]) - {m["id"] for m in members}:
                del self.cache["cards"][member_id]
            if row_before is not None and row is not None and permissions_of(row_before)["manager"] and not permissions_of(row)["manager"]:
                self.clear_manager_data()
            self.cache.update(members=members, overview=overview, areas=areas, memberId=(self.team() or {}).get("memberId"),
                              teamName=hub_team.get("name") if isinstance(hub_team, dict) else None, server=self.server_row,
                              folder={"now": hub_team["folder"], "before": hub_team.get("foldersBefore")} if isinstance(hub_team, dict) and "folder" in hub_team else None)
            self.save_cache()
        self.overview.heard(self.overview_view)
        if reread:
            for member in members:
                if member["id"] not in before or before[member["id"]] != member.get("changedAt"):
                    self.sync_member(member["id"])
        return members

    def clear_manager_data(self):
        """What only a manager may keep goes from the copy at once: the insights, and the work counts of every shared
        card. The hash goes with the counts, so each card is read again. Called with cache_lock held."""
        self.cache.update(insights=None, insightsAt=None)
        for held in self.cache["cards"].values():
            for entry in held.values():
                if "work" in entry["card"]:
                    entry["hash"] = None
                    del entry["card"]["work"]

    def full_sync(self):
        """The roster, the overview and every member's list, fetching only the cards whose hash changed."""
        for member in self.poll_roster(reread=False):
            self.sync_member(member["id"])

    def refresh_insights(self):
        """The hub's insights for the last 8 weeks, kept whole with the time they were read. A hub before 0.37.0 has
        no such route (404): the cache keeps null. Any other failure (a refusal, no answer, a timeout) keeps the old
        copy with its insightsAt until the next read is due, and leaves the hub's state alone: the roster and the
        cards may be fine."""
        self.insights_read_at = time.monotonic()
        try:
            answer = self.hub_read("/api/insights", {"weeks": INSIGHTS_WEEKS})
        except Refused as refusal:
            if refusal.status != 404:
                return
            answer = None
        with self.cache_lock:
            self.keep_pass()
            self.cache.update(insights=answer, insightsAt=now_text() if answer is not None else None)
            self.save_cache()

    def sync_member(self, member_id):
        """One member's list: a card whose hash differs from the cache's is fetched whole, one the list no longer
        has is dropped. A list entry without a hash (a hub before 0.36.0) is compared by the entry itself."""
        try:
            listing = self.hub_read("/api/cards", {"member": member_id})["cards"]
        except Refused as refusal:
            if refusal.status != 404:
                raise
            listing = []  # the member is gone
        with self.cache_lock:
            held = dict(self.cache["cards"].get(member_id) or {})
        kept = {}
        for entry in listing:
            key = entry.get("hash") or board_share.form_hash(entry)
            if (held.get(entry["id"]) or {}).get("hash") == key:
                kept[entry["id"]] = held[entry["id"]]
            else:
                fetched = self.fetch_card(member_id, entry["id"], key)
                if fetched is None:
                    continue
                kept[entry["id"]] = fetched
            if "reconciled" in entry:  # false: the owner's board has not reconnected since the hub started
                kept[entry["id"]] = dict(kept[entry["id"]], reconciled=entry["reconciled"])
        with self.cache_lock:
            self.keep_pass()
            self.cache["cards"][member_id] = kept
            self.save_cache()

    def fetch_card(self, member_id, card_id, key):
        """{hash, card, effectiveAt} of one card read whole, or None when the hub no longer shows it."""
        try:
            answer = self.hub_read("/api/card", {"member": member_id, "id": card_id})
        except Refused as refusal:
            if refusal.status == 404:
                return None
            raise
        return {"hash": key, "card": answer["card"], "effectiveAt": answer.get("effectiveAt")}

    def run_cache_task(self, task):
        with self.cache_lock:
            known = any(m["id"] == task[1] for m in self.cache["members"] or [])
        if not known:
            self.poll_roster(reread=False)  # a member who joined since the last roster read
        if task[0] == "cards":
            self.sync_member(task[1])
            return
        member_id, card_id = task[1], task[2]
        with self.cache_lock:
            held = (self.cache["cards"].get(member_id) or {}).get(card_id)
        if task[0] == "card" and held and held.get("hash") == task[3]:
            return
        fetched = self.fetch_card(member_id, card_id, task[3]) if task[0] == "card" else None
        if fetched is not None and held and "reconciled" in held:
            fetched["reconciled"] = held["reconciled"]  # the member's list says it; a card event does not
        with self.cache_lock:
            self.keep_pass()
            cards = self.cache["cards"].setdefault(member_id, {})
            if fetched is None:
                cards.pop(card_id, None)
            else:
                cards[card_id] = fetched
            self.save_cache()

    # The page's reads, answered from the cache at once.

    def cached_team(self):
        """GET /api/team's part from the cache: members, rosterError (why the last hub read failed), overview,
        fetchedAt and hubOk. A board removed from the team shows none of it. The call also wakes the cache's thread,
        which reads the hub when its last poll is older than 15 s: the page's own refresh keeps the copy fresh."""
        if self.info()["state"] == REMOVED:
            return {"members": None, "rosterError": self.removed_words(), "overview": None, "fetchedAt": None, "hubOk": False, "areas": []}
        self.wake_poll()
        with self.cache_lock:
            return {"members": self.cache["members"], "rosterError": "" if self.hub_ok else self.hub_error,
                    "overview": self.cache["overview"], "fetchedAt": self.cache["fetchedAt"], "hubOk": self.hub_ok, "areas": self.cache["areas"],
                    "name": self.cache["teamName"], "server": self.cache["server"]}

    def cached_server(self):
        """{owner} as the hub last said it, or None: a hub before 0.48.0, or one not read yet."""
        with self.cache_lock:
            return self.cache["server"]

    def cached(self, what, query):
        """GET /api/team/overview, /cards?member=, /cards (every member's list), /card?member=&id= or /insights from
        the cache. Each but insights comes with fetchedAt and hubOk; insights come with insightsAt. The overview is
        today's, whatever `since` the page sends."""
        self.require_team()
        if self.removed():
            raise Refused(409, "this board was " + REMOVED)
        with self.cache_lock:
            seen = {"fetchedAt": self.cache["fetchedAt"], "hubOk": self.hub_ok}
            members, cards = self.cache["members"], self.cache["cards"]
            if what == "overview":
                if self.cache["overview"] is None:
                    raise Refused(503, "the hub has not been read yet")
                return dict(self.cache["overview"], **seen)
            if what == "insights":
                return {"insights": self.cache["insights"], "insightsAt": self.cache["insightsAt"]}
            member = query.get("member")
            if what == "cards":
                if members is None:
                    raise Refused(503, "the hub has not been read yet")
                if member is None:
                    return dict({"cards": {member_id: [list_entry(entry) for entry in held.values()] for member_id, held in cards.items()}}, **seen)
                if not any(m["id"] == member for m in members):
                    raise Refused(404, "no member " + str(member))
                return dict({"member": member, "cards": [list_entry(entry) for entry in (cards.get(member) or {}).values()]}, **seen)
            entry = (cards.get(member) or {}).get(query.get("id"))
            if entry is None:
                raise Refused(404, "no shared card " + str(query.get("id")))
            return dict({"card": entry["card"], "effectiveAt": entry.get("effectiveAt")}, **seen)

    def require_team(self):
        if self.team() is None:
            raise Refused(409, "this board is not on a team")

    def cached_form(self, member_id, card_id):
        with self.cache_lock:
            entry = (self.cache["cards"].get(member_id) or {}).get(card_id)
        return entry["card"] if entry else None

    # The person's actions, from the page or board.py, through the board's server.

    def send(self, body, with_note=None):
        """A note to teammates: `to` (member ids, or "all"), `text`, `fyi`, `track` (wait for the answers, default on
        unless fyi), `card` (the card it is sent from), `about` ({member, card}, a
        teammate's shared card the note is about: the hub fills in its label and title, and refuses the note when the
        card is not shared), `title` (that of the card a note from no card gets), and `expects`, what ends the wait: "answer", "done", or "read", which
        makes the note an FYI. The wait is an item on `card` (board_notes.new_wait). A note from no card, or from one that takes no
        answers (takes_answers), gets a small private card for it (ask_card). An answer comes to its `card`. `clientId` is the page's id of the press: a second one with it
        changes nothing. `sendAnyway`: see refuse_secret. `with_note` gives further writes for the same batch, from the note's id and time.

        When everybody it is for is in a conversation on `card`, the words go on in the newest such one (board_conversations.write_on), whatever was said of waiting. `first`: the page showed
        that this is a first note, with the choice whether to wait, so it is one."""
        self.require_link()
        text, to, about, expects = body.get("text"), body.get("to"), body.get("about"), body.get("expects")
        if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
            raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")
        if not (to == "all" or (isinstance(to, list) and to and all(isinstance(m, str) and m for m in to))):
            raise Refused(400, "to is a list of member ids, or \"all\"")
        if isinstance(body.get("inTeam"), str) and body["inTeam"] != self.team_key():
            raise Refused(409, BEGUN_ELSEWHERE)
        if about is not None and not (isinstance(about, dict) and isinstance(about.get("member"), str) and isinstance(about.get("card"), str)):
            raise Refused(400, "about is {member, card}")
        if expects is not None and expects not in board_notes.EXPECTS:
            raise Refused(400, "expects is answer, done or read")
        fyi = body.get("fyi") is True or expects == "read"
        track = body.get("track") if isinstance(body.get("track"), bool) else not fyi or expects == "read"
        title, source = first_line(str(body.get("title") or "")), body.get("card")
        note_id, at = body["clientId"].lower() if self.is_press(body.get("clientId")) else new_id(), now_text()
        with self.store.lock:
            if self.store.get("streams", ASK_PREFIX + note_id) or self.store.get("talk", "sent-" + note_id) or self.store.get("talk", "reply-" + note_id):
                return dict(self.sent_answer(note_id), again=True)
            cards = self.store.docs["streams"]
            if source is not None and source not in cards:
                raise Refused(404, "no card " + str(source))
            conv = None if source is None or about is not None or body.get("first") is True else self.talks.newest_with(source, self.chosen(to))
            if conv is not None:
                return self.talks.write_on(conv, source, self.chosen(to), dict(body, clientId=note_id), with_note)
            out = self.outgoing(source, dict({"clientId": note_id, "to": to, "text": text, "fyi": fyi}, **({"about": {"member": about["member"], "card": about["card"]}} if about else {})), body)
            recipients = [{"id": m, "name": self.names.get(m, m)} for m in to] if to != "all" else []
            writes, waits_on = [], source
            if track and not fyi:
                if source is None or not self.takes_answers(cards[source]):
                    waits_on = ASK_PREFIX + note_id
                    writes += self.ask_card(waits_on, note_id, title or "Ask " + (names(recipients) or "everyone") + ": " + first_line(text), source, at)
                wait = board_notes.new_wait(waits_on, note_id, recipients, to == "all", text, expects, at)
                writes.append({"op": "set", "collection": "items", "doc_id": ANSWER_PREFIX + note_id, "data": wait})
            # The words stand in the chat of the card they were sent from, and of the one that waits.
            for card_id in dict.fromkeys(card for card in (source, waits_on) if card is not None):
                line = self.sent_line(card_id, note_id, text, fyi, recipients, at, again=card_id != (source or waits_on))
                if card_id == waits_on:  # that card holds the conversation which this note begins
                    line["data"].update(self.talks.marks(note_id, note_id, recipients, first=True))
                writes.append(line)
            writes += with_note(note_id, at) if with_note else []
            if fyi:
                self.remember_fyi({"id": note_id, "to": to, "card": source, "title": board_notes.item_title(text), "at": at})
            self.goes_out(source, out, writes)
        return self.sent_answer(note_id)

    def chosen(self, to):
        """The ids of those a note goes to, also for "all"."""
        with self.cache_lock:
            return [member["id"] for member in self.cache["members"] or [] if member["id"] != (self.team() or {}).get("memberId")] if to == "all" else list(dict.fromkeys(to))

    def ask_card(self, card_id, note_id, title, source, at):
        """The writes of the card for a note that waits and has no card to wait on: sent from none, or from one that takes no answers
        (`source`, which the page links to). Small, private and on the team's tab, with the wait on it as on any card. It ends with
        Read, and it is a card like any other once the person moves it to a board."""
        cards = self.store.docs["streams"]
        card = dict({"title": first_line(title), "state": "idle", "private": True, "readAt": at, "order": next_order(cards),
                     "team": dict({"noteId": note_id, "role": "asked"}, **({"sentFrom": source} if source else {}))}, **touched(at))
        if source is not None and cards[source]["data"].get("owner"):
            card["owner"] = cards[source]["data"]["owner"]  # whose session knows what the note is about
        return self.number(card, None) + [{"op": "set", "collection": "streams", "doc_id": card_id, "data": card}]

    def ask_is_over(self, card, closed):
        """The write that ends a card with what the person asked, when nothing goes on there besides the items `closed` now: an
        answer that is not read, a wait, an ask, or something the person wrote to the agent. Else none."""
        others = [doc for doc in self.store.docs["items"].values() if doc["data"].get("stream") == card["id"] and doc["id"] not in closed
                  and doc["data"].get("status") in ("open", "answered", board_notes.WAITING)]
        if board_waits.role_of(card) != "asked" or others or (card["data"].get("state") or "idle") not in ("idle", "you"):
            return []
        at = now_text()
        return [{"op": "update", "collection": "streams", "doc_id": card["id"], "data": dict({"state": "done", "readAt": at}, **touched(at))}]

    def sent_answer(self, note_id):
        """What a send answers: the note's id, the card that the board made for it, and the item that waits, or None for each."""
        found = lambda collection, doc_id: doc_id if self.store.get(collection, doc_id) else None
        return {"note": note_id, "tracking": found("streams", ASK_PREFIX + note_id), "waits": found("items", ANSWER_PREFIX + note_id) if self.wait_of(note_id) else None}

    @staticmethod
    def sent_line(card_id, note_id, text, fyi, recipients, at, again=False):
        """The line sent-<note id> of the card a note was sent from. `again`: a second one, on the card made for it."""
        return talk(card_id, "you", "note", "Sent to " + (names(recipients) or "the team") + (" (FYI)" if fyi else "") + ": " + text, at, doc_id=None if again else "sent-" + note_id)

    def outgoing(self, card_id, note, body):
        """The note as it goes to the hub, with the area of the card it is sent from, once none of its texts is held (refuse_secret). Called with the store's lock."""
        area = self.area_to_tell(card_id)
        out = dict(note, **({"area": area} if area else {}))
        self.refuse_secret([out["text"]] + ([area] if area else []), body)
        return out

    def goes_out(self, card_id, note, writes):
        """Queues a note sent from this card, or from none, and writes what the board shows of it. The outbox first: the board never says
        that a note was sent which is nowhere. Called with the store's lock."""
        self.queue("/api/send", note, card=card_id)
        try:
            if writes:
                self.store.write(one_update_each(writes))
        except Exception:
            self.unqueue(note["clientId"])
            raise

    @staticmethod
    def takes_answers(card):
        """Whether an answer comes to this card: one in play that a session works on. An answer to a note from another gets a card of its own."""
        return card is not None and not card["data"].get("archived") and card["data"].get("state") not in ("done", "incoming") and board_waits.is_ordinary(card)

    def secret_tokens(self, team):
        """This board's own tokens, which nothing that goes to the team may hold."""
        return [token for token in self.own_tokens + [str(team.get("token") or "").rpartition(".")[0], team.get("token")] if token]

    def refuse_secret(self, texts, body, done="sent"):
        """Holds texts for teammates, all that leave the board with this press, of which one seems to hold a secret, as a shared card with one (board_share.verdict). `sendAnyway` names the
        findings the person was shown and sends all the same. One that would let others into this board or the team's server never goes."""
        found = [(kind, board_share.finding_id(kind, matched)) for text in texts for kind, matched in board_share.secrets_in(text, self.secret_tokens(self.team() or {}))]
        never = [kind for kind, _ in found if kind in board_share.NEVER_APPROVED]
        if never:
            raise Refused(409, "Not " + done + ": the text holds " + never[0] + ", which would let others in. Remove it first")
        shown = body.get("sendAnyway") if isinstance(body.get("sendAnyway"), list) else []
        if [key for _, key in found if key not in shown]:
            raise Held("Not " + done + ": the text looks like it holds " + board_close.and_words(list(dict.fromkeys(kind for kind, _ in found))), [key for _, key in found])

    def fyis_sent(self):
        sent = read_file(self.board_dir / SENT_FILE, [])
        return [entry for entry in sent if isinstance(entry, dict)] if isinstance(sent, list) else []

    def remember_fyi(self, entry):
        """Called with the store's lock."""
        board_teamfiles.words_go_out()
        private_write(self.board_dir / SENT_FILE, (self.fyis_sent() + [entry])[-SENT_KEPT:])

    def unqueue(self, client_id):
        with files_once(False):  # waited for also inside files_tried: a note left there would go out beside the one of the next try
            self.change_outbox(lambda outbox: [entry for entry in outbox if entry["clientId"] != client_id])

    def area_to_tell(self, card_id):
        """The area a note from this card carries: none from a private card or one under it, whose area can say what it is about. That counts also for one that the team
        does not see for another reason, such as an archived one or a note made a card."""
        cards, area = {key: doc["data"] for key, doc in self.store.docs["streams"].items()}, self.area_of(card_id)
        if not area or self.private_unread() or board_private.is_name_of_one(self.store.private_boards, area):
            return ""
        return "" if board_share.is_private(cards[card_id], self.visibility()) or board_share.private_above(card_id, cards, self.visibility())[1] else area

    @staticmethod
    def is_press(client_id):
        return isinstance(client_id, str) and CLIENT_ID.fullmatch(client_id) is not None

    def area_of(self, card_id):
        """The name of the area a card is in, "" for its session's own area, which has none. Called with the store's lock."""
        card = self.store.get("streams", card_id) if card_id else None
        entry = board_areas.entry_of(card["data"], self.store.areas()) if card else None
        return entry["name"] if entry else ""

    def send_item(self, body):
        """The two buttons on a note an ask holds: {item, draft, to, text, how, waits, keepOpen}. `draft` is the note the page
        showed, {v, to} as the session wrote them (board_notes.drafts_of): one that was changed meanwhile is refused, so nothing
        goes out that the person did not see. `to` is who is ticked, a list of member ids or "all"; one wait on the ask's card is for
        them all. `inTeam` is the team whose people were shown to tick. A page from before 0.48.0 does not say it and is refused, since
        its ticks may be from a team the board has left. `waits` is the choice the page showed: the person waits for an answer, or it is an FYI. A page from before
        0.45.0 sends none, so the draft's own `fyi` and `expects` say it. "board" sends the note from the ask's card, once: a
        second press finds it sent, and changes nothing. "self" only notes that the person sends it another way, to
        teammates or to anyone else. In a conversation on the ask's card it goes on there (`goesOn`), and `first` is as in send. The ask then closes, unless it has options to choose from (only_to_send), another note, or an answer the
        person has begun (`keepOpen`). The page alone calls this, at the person's press."""
        how = body.get("how")
        if how not in ("board", "self"):
            raise Refused(400, "how is board or self")
        with self.store.lock:
            doc = self.store.get("items", body.get("item")) if isinstance(body.get("item"), str) else None
            if doc is None:
                raise Refused(404, "no ask " + str(body.get("item")))
            item = doc["data"]
            drafts, shown = board_notes.drafts_of(item), body.get("draft")
            draft = board_notes.draft_shown(drafts, shown) if isinstance(shown, dict) else drafts[0] if drafts else None
            if (draft and draft["sent"]) or (item.get("sent") and item.get("status") != "open"):
                sent = draft and draft["sent"] or item["sent"]
                return {"sent": {key: value for key, value in sent.items() if key != "draft"}, "open": item.get("status") == "open", "again": True}
            if item.get("status") != "open" or item.get("askedBy") in ("you", "team") or item.get("drive") or not drafts:
                raise Refused(409, "this ask holds no note to send any more")
            if draft is None:
                raise self.changed_note(item)
            key = self.team_key()  # whether the hub takes a note now, `send` asks
            if not isinstance(body.get("inTeam"), str):
                raise Refused(409, OLDER_PAGE)
            if body["inTeam"] != key:
                raise Refused(409, BEGUN_ELSEWHERE)
            elsewhere = board_notes.names_someone(draft["to"]) and item.get("toTeam") != key
            text = body["text"] if isinstance(body.get("text"), str) else draft["v"]
            with self.cache_lock:
                members, me = list(self.cache["members"] or []), (self.team() or {}).get("memberId")
            to = [body["to"]] if isinstance(body.get("to"), str) and body["to"] != "all" else body.get("to")
            if to != "all":
                to = list(dict.fromkeys(member for member in to if isinstance(member, str))) if isinstance(to, list) else []
                unknown = [member for member in to if member == me or not member_row(members, member)]
                if unknown:
                    raise Refused(409, ", ".join(unknown) + (" is" if len(unknown) == 1 else " are") + " not on the team")
            if how == "board" and not to:
                raise Refused(400, "tick who gets the note")
            if to == "all" and members and not [member for member in members if member["id"] != me]:
                raise Refused(409, "nobody else is on the team")
            who = ["everyone"] if to == "all" else [member_row(members, member)["name"] for member in to]
            if how == "self" and not elsewhere:  # also to those the draft names who are not on the team
                who += board_notes.receivers(draft["to"], members, me)[1]
            who = ", ".join(who)

            # A conversation on the card that everybody chosen is in goes on, unless the page showed that this is a first note, with the choice whether to wait.
            goes_on = how == "board" and body.get("first") is not True and self.talks.newest_with(item.get("stream"), self.chosen(to)) is not None
            if body.get("answer") is True and how == "board" and not goes_on:  # a page from before 0.62.0
                raise Refused(409, "the note this answers is closed by now, or is from somebody else. Look at who gets it")

            expects, waits = item.get("expects") if item.get("expects") in board_notes.EXPECTS else None, body.get("waits")
            if isinstance(waits, bool):
                kind = {"fyi": not waits, "track": waits, "expects": ("done" if expects == "done" else "answer") if waits else None}
            else:
                kind = {"fyi": item.get("fyi") is True, "expects": None if item.get("fyi") is True else expects}
                waits = not kind["fyi"] and expects != "read"

            present = {"n": draft["n"], "v": draft["v"], "to": draft["to"]}
            others = [one for one in drafts if not one["sent"] and one["n"] != draft["n"]]
            stays = (bool(item.get("options")) and not only_to_send(item)) or bool(others) or body.get("keepOpen") is True

            def noted(note_id, at):
                sent = {"at": at, "to": who, "by": how, "noteId": note_id}
                if goes_on:
                    sent["goesOn"] = True
                elif how == "board":
                    sent["waits"] = waits
                fields = {"sent": sent, "sentNotes": (item.get("sentNotes") or []) + [dict(sent, draft=present)]}
                if not stays:
                    fields.update(status="closed", choice=SENT_BY_BOARD if how == "board" else "I send it myself", repliedAt=at, seenAt=at)
                return [{"op": "update", "collection": "items", "doc_id": doc["id"], "data": fields}] + ([] if stays else self.settled_card(doc, at))
            if how == "board":
                # The same press after a crash gives the same id, which the hub takes once. A line with that id is of another ask, deleted since: the words
                # of a press and what this ask says of it are written together.
                press = hashlib.sha256((doc["id"] + ":" + str(doc["version"]) + ":" + json.dumps(to) + ":" + text + (":answer" if goes_on else "")).encode("utf-8")).hexdigest()[:24]
                while self.store.get("talk", "sent-" + press) or self.store.get("talk", "reply-" + press):
                    press = hashlib.sha256(press.encode("utf-8")).hexdigest()[:24]
                self.send(dict(kind, clientId=press, to=to, text=text, card=item["stream"], title=item.get("title"), inTeam=key, first=not goes_on, sendAnyway=body.get("sendAnyway")), noted)
            else:
                at = now_text()
                self.store.write(noted(None, at) + [talk(item["stream"], "you", "note", "I send this " + ("to " + who + " " if who else "") + "myself:\n" + text, at)])
            return {"sent": self.store.get("items", doc["id"])["data"]["sent"], "open": stays}

    def changed_note(self, item):
        """The refusal of a note that is not the one the page showed, with the name of the agent behind the ask's card."""
        card = self.store.get("streams", item.get("stream"))
        session = (card["data"].get("owner") if card else None) or self.store.home_session()
        name = next((row["shortName"] for row in self.store.session_rows() if row["name"] == session and row["latest"]), agent.current().SHORT_NAME)
        return Refused(409, name + " changed this note, look at it again")

    def settled_card(self, item, at):
        """The write that ends the person's move on the ask's card when nothing else there is open for them: back to its own wait, or idle, or to what it was before a colleague's words
        brought it back (goesBackTo). Then its state alone changes: its time is shared with the whole team, and nothing happened that they should look at."""
        card = self.store.get("streams", item["data"].get("stream"))
        others = [doc for doc in self.store.docs["items"].values() if doc["id"] != item["id"] and doc["data"].get("stream") == item["data"].get("stream")
                  and doc["data"].get("status") == "open" and doc["data"].get("askedBy") != "you"]
        if card is None or card["data"].get("state") != "you" or others:
            return []
        back = self.goes_back(card)
        return [{"op": "update", "collection": "streams", "doc_id": card["id"], "data": back or dict({"state": self.at_rest(card), "readAt": at}, **touched(at))}]

    def goes_back(self, card):
        """The fields that make a card again what it was before a colleague's words brought it back, or None: it was at rest, or its agent got something to do meanwhile."""
        back = card["data"].get("goesBackTo")
        works = any(doc["data"].get("stream") == card["id"] and doc["data"].get("status") == "answered" for doc in self.store.docs["items"].values())
        return dict({"state": "idle"}, **back, goesBackTo=None) if isinstance(back, dict) and not works else None

    def at_rest(self, card):
        """The state of a card that is the person's no more: the wait it had beside its ask, blocked by a card or parked until a date, else idle.
        One whose wait ended meanwhile goes on, or asks the person, in the write that calls it blocked (board_waits.is_back_in_wait), and one
        whose date passed falls due. Nobody would wake a card that waits on an archived one, or on one that waits on this one by now."""
        data, blocked_by = card["data"], card["data"].get("blockedBy")
        if isinstance(blocked_by, dict) and str(data.get("blocked") or "").strip():
            streams, items = self.store.docs["streams"], self.store.docs["items"]
            if board_waits.how_it_ended(self.store, blocked_by, streams, items):
                if blocked_by.get("member"):
                    self.queue_untrack(blocked_by["member"], blocked_by["card"], card["id"])
                return "blocked"
            other = streams.get(blocked_by.get("card"))
            over = not blocked_by.get("member") and (bool(other["data"].get("archived")) or board_waits.waits_in_a_loop(streams, items, card["id"], other["id"]))
            return "idle" if over else "blocked"
        due = parse_utc(data.get("due")) if str(data.get("due")).endswith("Z") else None
        waits = str(data.get("waitingOn") or "").strip() and data.get("atDue") in ("check", "ask")  # what the store asks of a parked card
        return "parked" if waits and due and (due > datetime.now(timezone.utc) or data.get("dueHandled") != data["due"]) else "idle"

    def teammates_end(self, blocked_by):
        """How the wait on a teammate's card ended, in words, "" while it stands or while the board does not know the team's cards."""
        form, name = self.cached_form(blocked_by["member"], blocked_by.get("card")), self.names.get(blocked_by["member"], blocked_by["member"])
        ended = " is finished" if form and form.get("state") == "done" else " is no longer shared" if form is None and self.cache["members"] is not None else ""
        return name + "'s " + str(blocked_by.get("label")) + ended if ended else ""

    def number(self, card, parent):
        """Gives a new card its number, in place: under `parent` when it has one (W<n>.<k>), else the next number.
        Returns the write that keeps the number taken: the parent's highest sub, or the board's counter."""
        cards = self.store.docs["streams"]
        if parent is not None and whole(parent["data"].get("no")):
            card.update(no=parent["data"]["no"], sub=next_sub(cards, parent["data"]["no"], parent), parent=parent["id"])
            return [last_sub_write(parent, card["sub"])]
        no, counter = next_number(cards, self.store.get("meta", "board"))
        card["no"] = no
        return [counter]

    def recipient_card(self, card_id):
        card = self.store.get("streams", card_id)
        team = card["data"].get("team") if card else None
        if not isinstance(team, dict) or team.get("role") not in ("recipient", "answers"):
            raise Refused(404, "no team note card " + str(card_id))
        return card, team

    def take(self, body):
        """Takes an incoming note: the card becomes the person's (idle), the note item closes, the sender is told. With
        `under`, the card moves under that card and takes its owner and area (move_under_writes). Without, it lands in the
        area of the person's card the note is about, else in the one chosen in the note's form (`area`, an entry's id, or
        `session` for that session's own), else in the home session's own area."""
        card_id, under = body.get("card"), body.get("under")
        with self.store.lock:
            card, team = self.recipient_card(card_id)
            if not team.get("teamLeft"):  # a note of a team the board has left is the person's all the same, and nobody is told
                self.require_link()
            if card["data"].get("state") != "incoming" or team["role"] != "recipient":
                raise Refused(409, "only an incoming note is taken")
            at, where, moves = now_text(), "", []
            if under:
                moves, _ = move_under_writes(self.store.docs["streams"], card_id, under)
                where = " under " + label_of(self.store.get("streams", under)["data"])
            place = {} if under else self.place_of_taken(team, body)
            note = self.store.get("items", card_id)
            from_note = board_notes.taken_card(self.store.get("streams", card_id)["data"], note["data"] if note else None)
            if from_note.get("summary"):
                from_note["team"] = {"theirs": {"summary": from_note["summary"]}}
            # The outbox first, as in send, and the card in one write: work that failed leaves the note as it was, and can run again (files_tried).
            told = None if team.get("teamLeft") else self.queue("/api/take", {"noteId": team["noteId"]})
            try:
                self.store.write(one_update_each(moves + close_note(card_id, "Taken", at) + [
                    {"op": "update", "collection": "streams", "doc_id": card_id, "data": dict({"state": "idle"}, **place, **from_note, **touched(at))},
                    talk(card_id, "you", "click", "Made it a card" + where, at)]))
            except Exception:
                if told:
                    self.unqueue(told)
                raise
            return self.place_of(card_id)

    def place_of(self, card_id):
        """What the page says of a note that is a card now: its label, and where it is."""
        taken = self.store.get("streams", card_id)["data"]
        return {"taken": card_id, "label": label_of(taken), "area": self.area_of(card_id), "session": taken.get("owner") or self.store.home_session()}

    def take_and_send(self, body):
        """Send to <agent> on a note in the inbox, one press: the note becomes a card on the place chosen, as with `take`, and the card's agent gets the
        person's words (`text`, `files`), and the sender's too only with `withNote`, the tick on the page. A press that comes again (`clientId`) changes
        nothing, and does the rest after a stop in between. A note that is a card already, made in another window, stays where it is, and one that was
        answered or read there is over: then nothing goes to the agent."""
        card_id, text, with_note = body.get("card"), body["text"].strip() if isinstance(body.get("text"), str) else "", body.get("withNote") is True
        press = body["clientId"].lower() if self.is_press(body.get("clientId")) else new_id()
        if len(text) > TEXT_MAX or not (text or with_note):
            raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")
        with self.store.lock:
            card, _ = self.recipient_card(card_id)
            if self.store.get("talk", press) or self.store.get("talk", "pass-" + press):
                return dict(self.place_of(card_id), again=True)
            if card["data"].get("state") == "incoming":
                self.take(body)
            elif card["data"].get("state") == "done" or card["data"].get("archived"):
                raise Refused(409, "this note was answered or read already, so nothing was sent")
            files = [file for file in body["files"] if isinstance(file, dict)] if isinstance(body.get("files"), list) else []
            sent = {}
            if with_note:
                sent = self.pass_on({"card": card_id, "item": body["item"] if isinstance(body.get("item"), str) else card_id, "seen": body.get("seen"), "text": text, "files": files, "clientId": press})
            else:  # as the page writes a note from a card's box
                at, more = now_text(), {"files": files} if files else {}
                note = {"stream": card_id, "kind": "question", "askedBy": "you", "title": text[:90], "reply": text, "status": "answered", "order": board_waits.order_now(), "repliedAt": at}
                line = {"stream": card_id, "item": "", "who": "you", "kind": "note", "text": text, "at": at}
                self.store.write([{"op": "add", "collection": "items", "press": press, "data": dict(note, **more)}, {"op": "add", "collection": "talk", "press": press, "data": dict(line, **more)}])
            return dict(self.place_of(card_id), **{key: sent[key] for key in ("there",) if key in sent})

    def place_of_taken(self, team, body):
        """{owner, area} for a taken note that goes under no card. The owner is written with the area, so nobody wakes."""
        about = team.get("about") if isinstance(team.get("about"), dict) and team["about"].get("mine") else {}
        card = self.store.get("streams", about.get("card")) if about.get("card") else None
        if card is not None:
            return {"owner": card["data"].get("owner"), "area": card["data"].get("area")}
        entry = next((entry for entry in self.store.areas() if entry["id"] == body.get("area")), None)
        if entry is not None:
            return {"owner": entry["session"], "area": entry["name"]}
        return {"owner": body["session"]} if isinstance(body.get("session"), str) and body["session"].strip() else {}

    def reply(self, body):
        """The person's words on the card of a note they received, to its sender, or to those named in `to` (board_conversations.write_on). The card stays as it is.
        `clientId` is the page's id of the press: a second one with it changes nothing, here and on the hub."""
        card_id = body.get("card")
        self.require_link()
        self.members_again(body.get("to"))
        with self.store.lock:
            card, team = self.recipient_card(card_id)
            if team["role"] != "recipient":
                raise Refused(409, "a reply goes from a note you received")
            if team.get("teamLeft"):
                raise Refused(409, OF_A_TEAM_LEFT)
            conv = self.talks.of(team["noteId"])
            answer = self.talks.write_on(conv, card_id, self.named_in(body, team), body)
        return dict({"replied": card_id}, **{key: answer[key] for key in ("again", "left") if key in answer})

    def named_in(self, body, team):
        """The ids of those the person's words on the card of a note go to: `to`, the names on the button. A page from before 0.62.0 sends none, and with `all` it showed the people of the note."""
        if isinstance(body.get("to"), list):
            return list(dict.fromkeys(one for one in body["to"] if isinstance(one, str)))
        me = (self.team() or {}).get("memberId")
        return list(dict.fromkeys([team["from"]["id"]] + ([member["id"] for member in team.get("to") or [] if member["id"] != me] if body.get("all") is True else [])))

    def done(self, body):
        """Finishes a note at the person's press: the card moves to done, and the sender is told, with the person's text as the
        answer when they gave one. Nothing else ever goes along. A card opened again tells the sender a second time only with
        a text. A board that left the team finishes its notes too, without a word. On a card of answers (reply-<id>), only the
        card moves to done: Read. On a tracking card, Read closes the reply that brought it back (got_it). An answer to an FYI
        note on the card it was sent from is read with its `item`. `seen` names the replies the page showed: the press reads those
        alone (read_replies). Without an `item`, a call that has no words and is not the page's question what to tell the sender (`tell`) only reads
        such answers while there are some: it can be "Got it" on a page from before 0.45.0, and must not tell a sender anything.
        `inbox`: the text comes from the box of a note in the inbox. When the note is a card meanwhile, made in another window, it goes out as a reply, and the
        card goes on. `clientId` is the page's id of that press, as in reply."""
        card_id, text = body.get("card"), body.get("text")
        press = body["clientId"].lower() if self.is_press(body.get("clientId")) else None
        text = text.strip() if isinstance(text, str) and text.strip() else None
        if text and len(text) > TEXT_MAX:
            raise Refused(400, "text is at most " + str(TEXT_MAX) + " characters")
        if text:
            self.members_again(body.get("to"))
        with self.store.lock:
            track = self.store.get("streams", card_id)
            if body.get("item"):
                answers = self.note_answers(card_id, body["item"])
                if not answers:  # pressed twice: the card itself is not what was meant
                    raise Refused(409, "no answer waits under " + str(body["item"]))
                return self.read_answers(track, answers, body.get("seen"))
            if track and isinstance(track["data"].get("team"), dict) and track["data"]["team"].get("role") == "sender":
                return self.got_it(track, body.get("seen"))
            if track and tracked_of(track) is not None:
                return self.track_got_it(track)
            if track and isinstance(track["data"].get("blockedBy"), dict) and is_open(self.store.get("items", UNBLOCK_PREFIX + card_id)):
                return self.keep_waiting(track)
            answers = self.note_answers(card_id) if not text and body.get("tell") is not True and not (track and track["data"].get("state") == "incoming") else []
            if answers:
                return self.read_answers(track, answers)
            card, team = self.recipient_card(card_id)
            if press and self.store.get("talk", "reply-" + press):
                return {"done": card_id, "again": True}
            if body.get("inbox") is True and text and card["data"].get("state") not in ("incoming", "done"):
                return self.reply(body)
            if card["data"].get("state") == "done":
                raise Refused(409, "the card is done already")
            conv = self.talks.of(team["noteId"]) if not team.get("teamLeft") else None
            further = self.talks.item(conv, card_id) if conv else None  # what came after the first note, or an answer
            further = further if is_open(further) else None
            seen = body.get("seen") if isinstance(body.get("seen"), list) or team["role"] == "answers" else []  # a page that says nothing showed none of it
            unseen = board_notes.not_shown(further["data"], seen) if further else []
            tells_read = self.talks.told_read([reply for reply in board_notes.replies_of(further["data"]) if reply not in unseen], unseen) if further and not text else []
            if team["role"] == "answers" and unseen:
                writes, left = self.read_replies(further, seen, now_text())
                self.with_marks(tells_read, writes + [talk(card_id, "you", "done", READ + ".", now_text())])
                return {"done": card_id, "left": left}
            if text:
                self.require_link()
                if team.get("teamLeft"):
                    raise Refused(409, OF_A_TEAM_LEFT)
            linked = self.on_this_team() and not team.get("teamLeft")
            at, changes = now_text(), []
            if team["role"] == "recipient" and linked and text:
                # The answer to the note ends it in one change. To several people, or once the conversation went on, the words go as anywhere else, and that the note is done apart from them.
                sender, to, press = team["from"]["id"], self.named_in(body, team), press or new_id()
                if sender not in to and not team.get("fyi") and not team.get("doneSent") and not self.talks.has_answered(conv, card_id):
                    return dict(self.talks.write_on(conv, card_id, to, dict(body, clientId=press)), done=None)  # the one who asked still waits: the note stays
                self.talks.still_fits(conv, card_id, to)
                path, change = self.talks.way(conv, card_id, to, text, press)
                if len(change["text"]) > TEXT_MAX:
                    raise Refused(400, "the note is too long by " + str(len(change["text"]) - TEXT_MAX) + " characters")
                self.refuse_secret([change["text"]], body)
                if to == [sender] and (path == "/api/reply" or not self.talks.has_answered(conv, card_id)):
                    changes, path = [("/api/done", {"noteId": team["noteId"], "text": text, "clientId": press})], "/api/done"
                else:
                    changes = [(path, change)] + ([] if team.get("doneSent") else [("/api/done", {"noteId": team["noteId"], "text": None})])
                said = self.talks.line_out(conv, card_id, to, text, at, press, path, kind="answer")
            else:
                changes = [("/api/done", {"noteId": team["noteId"], "text": None})] if team["role"] == "recipient" and linked and not team.get("doneSent") else []
                said = talk(card_id, "you", "done", READ + "." if further or team.get("fyi") or team["role"] == "answers" else "Done", at)
            # Words of another conversation on this card that nobody read yet keep it with the person, and it is finished once they have (goes_back).
            others = [doc for doc in self.note_answers(card_id) if not further or doc["id"] != further["id"]]
            ends = {"state": card["data"]["state"]} if unseen else {"state": "you", "goesBackTo": {"state": "done"}} if others else {"state": "done"}
            writes = [{"op": "update", "collection": "streams", "doc_id": card_id,
                       "data": dict(ends, readAt=at, **({"team": {"doneSent": True}} if changes else {}), **touched(at))}, said]
            if is_open(self.store.get("items", card_id)) and not (further and further["id"] == card_id):
                writes += close_note(card_id, text or "Done", at)
            if further:
                writes += self.read_replies(further, seen, at, "Wrote back" if text else READ)[0]
            for doc in self.store.docs["items"].values():  # the session's own Finished on the card
                if doc["data"].get("stream") == card_id and board_items.is_finish_ask(doc["data"]) and is_open(doc):
                    writes.append({"op": "update", "collection": "items", "doc_id": doc["id"], "data": {"status": "closed", "choice": board_items.READ, "repliedAt": at, "seenAt": at}})
            self.with_marks(tells_read, writes, changes)
        return dict({"done": card_id}, **({"left": len(unseen)} if unseen else {}))

    def with_marks(self, marks, writes, changes=()):
        """Queues what the person wrote (`changes`), and that they have read a colleague's words (`marks`, board_conversations.told_read), and then writes what the board shows of it: the outbox
        first, as in send. A mark that the server does not take is nothing the person has to know of."""
        queued = []
        try:
            for path, body in changes:
                queued.append(self.queue(path, body, card=writes[0]["doc_id"] if writes[0]["collection"] == "streams" else None))
            for path, body in marks:
                queued.append(self.queue(path, body, mark=True))
            self.store.write(writes)
        except Exception:
            for client_id in queued:
                self.unqueue(client_id)
            raise

    def note_answers(self, card_id, item_id=None):
        """The open items on a card that hold answers to FYI notes sent from it: the one named, or all of them."""
        return [doc for doc in self.store.docs["items"].values() if doc["data"].get("stream") == card_id and doc["id"] != card_id and doc["id"].startswith(ANSWER_PREFIX)
                and is_open(doc) and item_id in (None, doc["id"])]

    def read_answers(self, card, answers, seen=None, word=READ, say=True):
        """Read, on the words that came to a card: they close, their writers hear that they were read, and a wait goes on while others owe an answer. A card they brought to the person goes
        back to what it was when nothing else there is open for them: done when it was finished (goes_back), or when its session had finished it and the person pressed Read, else at_rest."""
        at, writes, left, marks = now_text(), [], 0, []
        for item in answers:
            note, unseen = item["data"].get("note"), board_notes.not_shown(item["data"], seen)
            if word == READ and self.on_this_team():
                marks += self.talks.told_read([reply for reply in board_notes.replies_of(item["data"]) if reply not in unseen], unseen)
            if note and board_notes.goes_on(note) and not unseen:
                writes.append({"op": "set", "collection": "items", "doc_id": item["id"], "data": board_notes.waiting_item(card["id"], dict(note, quiet=None), note["sentAt"])})
                continue
            read, more = self.read_replies(item, seen, at, word)
            writes, left = writes + read, left + more
        ids = {item["id"] for item in answers}
        mine = [doc for doc in self.store.docs["items"].values() if doc["data"].get("stream") == card["id"] and doc["id"] not in ids and doc["data"].get("askedBy") != "you"]
        if card["data"].get("state") == "you" and not left and not any(is_open(doc) for doc in mine):
            asks = [doc["data"] for doc in mine if not board_items.is_teammates(doc["data"])]
            last = max(asks, key=lambda item: item.get("n") or 0, default={})
            finished = board_items.is_finish_ask(last) and last.get("choice") == board_items.READ
            writes.append({"op": "update", "collection": "streams", "doc_id": card["id"], "data": self.goes_back(card) or (dict({"state": "done"}, readAt=at) if finished else {"state": self.at_rest(card)})})
        if word == READ and not left and not any(write["op"] == "set" for write in writes):  # a "set" is a wait that goes on
            writes = one_update_each(writes + self.ask_is_over(card, ids))
        self.with_marks(marks, writes + ([talk(card["id"], "you", "done", word + ".", at)] if say else []))
        return {"done": card["id"], "left": left}

    def on_this_team(self):
        """Whether something can go to the team now."""
        return self.team() is not None and not self.removed() and not self.leaving()

    def card_done(self, doc):
        """Called by the store when a card enters done, through any write: the cards the person blocked by it wake. A note
        card tells its sender from done above only, at the person's press."""
        try:
            self.wake_blocked_by(doc)
        except Refused as error:
            if not of_a_file(error):
                raise
            raise NotWoken(doc["id"], error) from error.__cause__

    def wake_unwoken(self):
        """Wakes the cards that wait on a card an event made done, when they could not be written then. Those that were are not
        blocked any more."""
        if self.unwoken is None:
            return
        self.wake_waiting(self.unwoken)
        self.unwoken = None

    def wake_waiting(self, card_id):
        with self.store.lock:
            doc = self.store.get("streams", card_id)
            if doc is not None and doc["data"].get("state") == "done":
                self.wake_blocked_by(doc)

    # Tracking a teammate's card, and cards blocked by a card.

    def track(self, body):
        """Tracks a teammate's shared card (`member`, `card`, `filter`): the hub takes the track first, then the
        tracking card track-card-<member>-<card> is made, or its filter changed. A card done before (stopped or
        finished) is blocked again."""
        member_id, card_id, wanted = body.get("member"), body.get("card"), track_filter(body.get("filter"))
        if not (isinstance(member_id, str) and member_id and isinstance(card_id, str) and card_id):
            raise Refused(400, "track is {member, card, filter}")
        self.require_link()
        if member_id == self.team()["memberId"]:
            raise Refused(400, "a card of your own is not tracked: block a card by it instead")
        form = self.cached_form(member_id, card_id)
        if form is None:
            raise Refused(404, "no shared card " + card_id)
        track_id = self.track_card_id(member_id, card_id)
        if not DOC_ID.match(track_id):
            raise Refused(400, "the tracking card's id would be too long: " + track_id)
        self.post_track({"member": member_id, "card": card_id, "target": track_id, "filter": wanted})
        name, label, title = self.names.get(member_id, member_id), form.get("label") or card_id, form.get("title") or ""
        words, at = filter_words(wanted), now_text()
        track = {"member": member_id, "card": card_id, "filter": wanted, "label": label, "title": title}
        fields = dict({"blocked": "Tracking " + name + "'s " + label + " (" + words + ")", "team": {"track": track, "passedOn": None}}, **touched(at))
        with self.store.lock:
            doc = self.store.get("streams", track_id)
            if doc is None:
                card = dict(fields, title=first_line(name + "'s " + label + ": " + title), state="blocked", order=next_order(self.store.docs["streams"]))
                writes = self.number(card, None) + [{"op": "set", "collection": "streams", "doc_id": track_id, "data": card},
                                                    talk(track_id, "you", "click", "Started tracking: " + words, at)]
            else:
                data = dict(doc["data"], **fields)  # team replaced whole, so an old filter's phrase does not stay
                if data.get("state") == "done":
                    data.update(state="blocked", archived=False)
                writes = [{"op": "set", "collection": "streams", "doc_id": track_id, "data": data},
                          talk(track_id, "you", "click", "Tracking now: " + words, at)]
            self.store.write(writes)
        return {"card": track_id}

    def track_card_id(self, member_id, card_id):
        """The id of the card that tracks this one: a new one beside the card of a team the board has left, whose member and
        card may have the same ids."""
        with self.store.lock:
            track_id, n = TRACK_PREFIX + member_id + "-" + card_id, 2
            while (doc := self.store.get("streams", track_id)) and (doc["data"].get("team") or {}).get("teamLeft"):
                track_id, n = TRACK_PREFIX + member_id + "-" + card_id + "-" + str(n), n + 1
        return track_id

    def post_track(self, body):
        """POST /api/track, sent direct so its refusal reaches the page, after the outbox is flushed: untracks are
        queued, and a track sent before an untrack queued earlier would be dropped by it."""
        try:
            self.catch_up()  # an untrack may wait there
            self.flush(self.team())
        except LocalFile:
            raise
        except (OSError, http.client.HTTPException) as error:
            raise HubDown(error)
        self.ask_hub("POST", "/api/track", body)

    def untrack(self, body):
        """Stop tracking: the tracking card is done and the hub drops the track (through the outbox, when the board is
        still on a team)."""
        card_id = body.get("card")
        with self.store.lock:
            doc = self.store.get("streams", card_id) if isinstance(card_id, str) else None
            track = tracked_of(doc) if doc else None
            if track is None:
                raise Refused(404, "no tracking card " + str(card_id))
            at = now_text()
            writes = close_note(card_id, "Stop tracking", at) if is_open(self.store.get("items", card_id)) else []
            self.store.write(writes + [{"op": "update", "collection": "streams", "doc_id": card_id, "data": dict({"state": "done"}, **touched(at))},
                                       talk(card_id, "you", "click", "Stopped tracking.", at)])
        self.queue_untrack(track["member"], track["card"], card_id)
        return {"card": card_id, "untracked": True}

    def stopwaiting(self, body):
        """Stop waiting: the card of a note the person sent is done, whoever still owes an answer. The hub is told nothing, so a late
        answer comes as before and brings the card back to the person (answer_on_track). Read then makes it done again. With an `item`, the
        wait on a card of the person's ends (stop_wait)."""
        if body.get("item"):
            return self.stop_wait(body)
        card_id = body.get("card")
        with self.store.lock:
            doc = self.store.get("streams", card_id) if isinstance(card_id, str) else None
            team = doc["data"].get("team") if doc else None
            if not isinstance(team, dict) or team.get("role") != "sender":
                raise Refused(404, "no card of a note you sent: " + str(card_id))
            data = doc["data"]
            if data.get("state") == "done":
                raise Refused(409, label_of(data) + " is done already")
            if is_open(self.store.get("items", card_id)):
                raise Refused(409, "an answer came on " + label_of(data) + ": press Read on it first")
            at, not_sent = now_text(), str(data.get("blocked") or "")
            still = [member["name"] for member in board_notes.owing(team.get("to") or [], team.get("status") or {}, data)]
            line = "You stopped waiting for " + (board_close.and_words(still) if still else "an answer") + "."
            fields = {**board_waits.wait_ended(data), "state": "done", "blocked": None, "summary": not_sent if not_sent.startswith(board_notes.NOT_SENT) else line, "readAt": at, "team": {"stopped": True}}
            self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": dict(fields, **touched(at))},
                              talk(card_id, "you", "resume" if data.get("state") == "parked" else "click", "Stopped waiting.", at)])
        return {"card": card_id}

    def track_got_it(self, doc):
        """Read on a tracking card a change brought back: blocked again, or done when the card it followed is done
        or no longer shared. After a done, the hub's track is dropped too."""
        if not is_open(self.store.get("items", doc["id"])):
            raise Refused(409, "no change waits on " + doc["id"])
        track, at = tracked_of(doc), now_text()
        finished = track.get("finished") or ("left" if doc["data"]["team"].get("teamLeft") else None)
        self.store.write(close_note(doc["id"], "Read", at) + [
            {"op": "update", "collection": "streams", "doc_id": doc["id"], "data": dict({"state": "done" if finished else "blocked"}, **touched(at))},
            talk(doc["id"], "you", "done", "Read.", at)])
        if finished == "done":
            self.queue_untrack(track["member"], track["card"], doc["id"])
        return {"done": doc["id"]}

    def blockedby(self, body):
        """Blocks one of the person's cards (`card`) by another card (`on`): a teammate's shared card (`member`),
        followed through a hub track with the filter done, or one of the person's own cards."""
        card_id, member_id, on = body.get("card"), body.get("member"), body.get("on")
        if not (isinstance(card_id, str) and isinstance(on, str) and (member_id is None or isinstance(member_id, str))):
            raise Refused(400, "blockedby is {card, on, member (absent for one of your own cards)}")
        if member_id == (self.team() or {}).get("memberId"):
            member_id = None
        if member_id is not None:
            self.require_link()
            form = self.cached_form(member_id, on)
            if form is None:
                raise Refused(404, "no shared card " + on)
            name = self.names.get(member_id, member_id)
            label, title, state = form.get("label") or on, form.get("title") or "", form.get("state")
            waiting, repeats = name + "'s " + label, form.get("recurring") is True
        with self.store.lock:
            doc = self.store.get("streams", card_id)
            if doc is None:
                raise Refused(404, "no card " + card_id)
            if isinstance(doc["data"].get("team"), dict):
                raise Refused(409, card_id + " is a team card: it follows the hub")
            if member_id is None:
                other = self.store.get("streams", on)
                if other is None:
                    raise Refused(404, "no card " + on)
                if on == card_id:
                    raise Refused(400, "a card cannot be blocked by itself")
                label, title, state = label_of(other["data"]), other["data"].get("title") or "", other["data"].get("state")
                waiting, repeats = label, recurring(other) is not None
                if board_waits.waits_in_a_loop(self.store.docs["streams"], self.store.docs["items"], card_id, on):
                    raise Refused(409, waiting + " waits on this card already: neither would ever go on")
        if repeats:
            raise Refused(409, waiting + " runs on a schedule and is never done")
        if state == "done":
            raise Refused(409, waiting + " is done already")
        if member_id is not None:
            self.post_track({"member": member_id, "card": on, "target": card_id, "filter": {"kind": "done"}})
        blocked_by = dict({"member": member_id} if member_id else {}, card=on, label=label, title=title)
        with self.store.lock:
            doc = self.store.get("streams", card_id)
            before, at = doc["data"].get("blockedBy"), now_text()
            kept = {key: value for key, value in self.without_words(doc["data"], self.boards_words().get(card_id)).items() if key not in PARK_FIELDS}  # a parked card is no longer parked
            data = dict(kept, state="blocked", blocked="Waiting on " + waiting, blockedBy=blocked_by, **touched(at))
            woken = close_note(UNBLOCK_PREFIX + card_id, "Blocked by " + waiting, at) if is_open(self.store.get("items", UNBLOCK_PREFIX + card_id)) else []
            self.store.write(woken + [{"op": "set", "collection": "streams", "doc_id": card_id, "data": data},
                                      talk(card_id, "you", "click", BLOCKED_BY + waiting + ".", at)])
        if isinstance(before, dict) and before.get("member") and (before.get("member"), before.get("card")) != (member_id, on):
            self.queue_untrack(before["member"], before["card"], card_id)
        return {"card": card_id, "blocked": data["blocked"]}

    def unblock(self, body):
        """Unblock: the card goes back to idle without blocked, blockedBy and its nudge due, with a resume line; a
        teammate's card it waited on is no longer tracked."""
        card_id = body.get("card")
        with self.store.lock:
            doc = self.store.get("streams", card_id) if isinstance(card_id, str) else None
            if doc is None:
                raise Refused(404, "no card " + str(card_id))
            data = doc["data"]
            if not board_waits.is_ordinary(doc):
                raise Refused(409, card_id + " is a team card: it follows the hub (Stop tracking, or Read)")
            if data.get("state") != "blocked" and not isinstance(data.get("blockedBy"), dict):
                raise Refused(409, card_id + " is not blocked")
            at = now_text()
            writes = close_note(UNBLOCK_PREFIX + card_id, "Unblock", at) if is_open(self.store.get("items", UNBLOCK_PREFIX + card_id)) else []
            kept = {key: value for key, value in self.without_words(data, self.boards_words().get(card_id)).items() if key not in ("blocked", "blockedBy", "due")}
            self.store.write(writes + [{"op": "set", "collection": "streams", "doc_id": card_id, "data": dict(kept, state="idle", **touched(at))},
                                       talk(card_id, "you", "resume", "Unblocked.", at)])
        before = data.get("blockedBy")
        if isinstance(before, dict) and before.get("member"):
            self.queue_untrack(before["member"], before["card"], card_id)
        return {"card": card_id, "state": "idle"}

    def keep_waiting(self, doc):
        """Keep waiting on a blocked card that was woken: the item closes and the card is blocked again."""
        at = now_text()
        self.store.write(close_note(UNBLOCK_PREFIX + doc["id"], "Keep waiting", at) + [
            {"op": "update", "collection": "streams", "doc_id": doc["id"], "data": dict({"state": "blocked"}, **touched(at))},
            talk(doc["id"], "you", "click", "Keep waiting.", at)])
        return {"done": doc["id"]}

    def card_deleted(self, doc):
        """Called by the store when a card is deleted: a hub track that followed into it (a tracking card, or a card
        blocked by a teammate's card) is dropped."""
        track, blocked_by = tracked_of(doc), doc["data"].get("blockedBy")
        self.shared.work.deleted(doc)
        if track is not None:
            self.queue_untrack(track["member"], track["card"], doc["id"])
        elif isinstance(blocked_by, dict) and blocked_by.get("member"):
            self.queue_untrack(blocked_by["member"], blocked_by["card"], doc["id"])

    def boards_words(self):
        """{card id: {"news": texts, "blocked": texts}}: what the board wrote there of a teammate's card, "Blake's W12 is done" and "Waiting on Blake's W12". The card's chat has a line of the board's for each
        (on_tracked, blockedby), so no text of anybody else's is taken for one. Called with the store's lock."""
        labels, found = {label_of(doc["data"]) for doc in self.store.docs["streams"].values()}, {}
        for line_id, doc in self.store.docs["talk"].items():
            data = doc["data"]
            text, card = str(data.get("text")), data.get("stream")
            if line_id.startswith("hub-tracked-") and text.endswith("."):
                found.setdefault(card, {}).setdefault("news", set()).add(text[:-1])
            elif data.get("who") == "you" and data.get("kind") == "click" and text.startswith(BLOCKED_BY) and text.endswith("."):
                on = text[len(BLOCKED_BY):-1]
                if on not in labels and not OWN_LABEL.fullmatch(on):
                    found.setdefault(card, {}).setdefault("blocked", set()).add("Waiting on " + on)
        return found

    @staticmethod
    def without_words(data, words):
        """The card's fields without these words of the board's (boards_words of the card). Teammates read both fields, and what they say holds only as long as the wait."""
        return {field: value for field, value in data.items() if not (field in ("news", "blocked") and value in (words or {}).get(field, ()))}

    def release_blocked(self, card_ids):
        """A blocked-by card that left blocked through a write other than Unblock (a session set it running, it was
        parked or done) is no longer blocked by its card: blockedBy goes, an open wake item closes, and the hub track
        of a teammate's card is dropped. A card the person blocked and an event woke (you) still waits on Unblock or Keep
        waiting. One a session blocked, and that is the person's for an ask, keeps its wait too, and goes back to it after (at_rest)."""
        for card_id in card_ids:
            doc = self.store.get("streams", card_id)
            blocked_by = doc["data"].get("blockedBy") if doc else None
            if not isinstance(blocked_by, dict) or doc["data"].get("state") in ("blocked", "you"):
                continue
            woken = close_note(UNBLOCK_PREFIX + card_id, "No longer blocked", now_text()) if is_open(self.store.get("items", UNBLOCK_PREFIX + card_id)) else []
            self.store.write(woken + [{"op": "set", "collection": "streams", "doc_id": card_id,
                                       "data": {key: value for key, value in (self.without_words(doc["data"], self.boards_words().get(card_id)) if blocked_by.get("member") else doc["data"]).items() if key != "blockedBy"}}])
            if blocked_by.get("member"):
                self.queue_untrack(blocked_by["member"], blocked_by["card"], card_id)

    def queue_untrack(self, member_id, card_id, target):
        """Drops a hub track through the outbox, when the board is still on a team."""
        try:
            self.queue("/api/untrack", {"member": member_id, "card": card_id, "target": target})
        except Refused:
            pass  # not on a team any more: the hub dropped this member's tracks with it
        except LocalFile:  # the card's own write is done and goes on, and the sender drops the track (catch_up)
            self.untracks.append((member_id, card_id, target))

    def wake_blocked(self, doc, what, line):
        """A blocked card turns to you: a talk line, and one open item that offers Unblock and Keep waiting."""
        at = now_text()
        self.store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": dict({"state": "you", "archived": False, "news": what}, **touched(at))},
                          line,
                          {"op": "set", "collection": "items", "doc_id": UNBLOCK_PREFIX + doc["id"], "data": {
                              "stream": doc["id"], "kind": "team", "askedBy": "team", "title": what, "blocks": [{"t": "p", "v": what + "."}],
                              "options": ["Unblock", "Keep waiting"], "status": "open", "order": 1, "at": at, "pushedAt": None}}])

    def wake_blocked_by(self, doc):
        """One of the person's cards entered done: each card the person blocked by it (no member) wakes. A card a session
        blocked goes on, or waits, by board_waits.carried_on alone."""
        what = label_of(doc["data"]) + " is done"
        for other in list(self.store.docs["streams"].values()):
            blocked_by = other["data"].get("blockedBy")
            if isinstance(blocked_by, dict) and blocked_by.get("card") == doc["id"] and not blocked_by.get("member") and blocked_by.get("by") != board_waits.SESSION and other["data"].get("state") == "blocked":
                self.wake_blocked(other, what, talk(other["id"], "you", "click", what + ".", now_text()))

    def on_tracked(self, event):
        """A change of a tracked card, sent to the card that follows it (`target`): a tracking card, or a card
        blocked by it. An event applied before (its line is there) changes nothing. The line's id holds this board's
        member id, since a new membership's events count from 1 again, and the team's key: another team may give the
        person the same id, and every server calls its first team the same."""
        line_doc = self.tracked_lines() + str(event["seq"])
        with self.store.lock:
            doc = self.store.get("streams", event["target"])
            if doc is None or self.store.get("talk", line_doc):
                return
            name = self.names.get(event["member"], event["member"])
            track, blocked_by = tracked_of(doc), doc["data"].get("blockedBy")
            if track is not None and (track["member"], track["card"]) == (event["member"], event["card"]):
                self.tracked_change(doc, track, event, name, line_doc)
            elif (isinstance(blocked_by, dict) and (blocked_by.get("member"), blocked_by.get("card")) == (event["member"], event["card"])
                  and event.get("why") in ("done", "ended") and doc["data"].get("state") == "blocked"):
                label = (event.get("head") or {}).get("label") or blocked_by.get("label")
                what = name + "'s " + str(label) + (" is done" if event["why"] == "done" else " is no longer shared")
                self.wake_blocked(doc, what, talk(doc["id"], "team", "note", what + ".", now_text(), by={"id": event["member"], "name": name}, doc_id=line_doc))

    def tracked_lines(self):
        """What the ids of the chat lines of on_tracked begin with, before the event's number."""
        return "hub-tracked-" + self.team_key() + "-" + str((self.team() or {}).get("memberId")) + "-"

    def tracked_change(self, doc, track, event, name, line_doc):
        """The tracking card hears of a change: a talk line, news, and (unless the change is `any` and the card is
        already the person's) state you with one open item. Done or ended leaves only Read, after which it is done."""
        if doc["data"].get("state") == "done":
            return
        why, head, at = event.get("why"), event.get("head") or {}, now_text()
        label = head.get("label") or track.get("label") or event["card"]
        title = first_line(name + "'s " + label + ": " + change_words(why, head, track.get("filter") or {}), 90)
        text = title + ("\n" + head["news"] if head.get("news") else "")
        latest = {"label": label, "title": head.get("title") or track.get("title")}
        if why in ("done", "ended"):
            latest["finished"] = why
        elif head.get("state") != "done":
            latest["finished"] = None  # the card was reopened or shared again: Read blocks the card again
        fields = dict({"news": title, "team": {"track": latest}}, **touched(at))
        writes = [talk(doc["id"], "team", "note", text, at, by={"id": event["member"], "name": name}, doc_id=line_doc)]
        if not (why == "any" and doc["data"].get("state") == "you"):
            fields.update(state="you", archived=False)
            writes.append({"op": "set", "collection": "items", "doc_id": doc["id"], "data": {
                "stream": doc["id"], "kind": "team", "askedBy": "team", "by": {"id": event["member"], "name": name}, "title": title,
                "blocks": [{"t": "p", "v": text}], "options": ["Read"] if why in ("done", "ended") else ["Read", "Stop tracking"],
                "status": "open", "order": 1, "fyi": True, "at": at, "pushedAt": None, "passedOn": None}})
        self.store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": fields}] + writes)

    def on_trackers(self, event):
        """Who tracks one of the person's shared cards: trackedBy on the card, never shared (shared_form builds its
        fields one by one and has no trackedBy)."""
        with self.store.lock:
            doc = self.store.get("streams", event["card"])
            tracked_by = sorted(str(name) for name in event.get("names") or [])
            if doc is not None and doc["data"].get("trackedBy") != tracked_by:
                self.store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": {"trackedBy": tracked_by}}])

    # Events from the hub.

    def on_note(self, event):
        note = event["note"]
        card_id = "note-" + note["id"]
        with self.store.lock:
            if self.store.get("streams", card_id) or self.store.get("talk", line_id(event)):
                return  # applied before: as a card, or on the card of its conversation, which the person may have read since
            track = self.linked_track(note)
            if track is not None:
                line = talk(None, "team", "reply", note["text"], note["at"], by=note["from"], doc_id=line_id(event))
                self.answer_on_track(track, note["from"], "reply", note["text"], line, now_text())
                return
            wait, conv, source = self.linked_wait(note), note["id"], None
            earlier = [wait["data"]["note"]["ids"][0]] if wait else self.notes_before(note)
            words = note["text"] if wait or not earlier else board_notes.further_words(note["text"])
            line = talk(None, "team", "note", words, note["at"], by=note["from"], doc_id=line_id(event))
            line["data"]["noteId"] = note["id"]
            for earlier_id in earlier:
                track = self.store.get("streams", "track-" + earlier_id)
                if track is not None:
                    line["data"].update(kind="reply")
                    self.answer_on_track(track, note["from"], "reply", words, line, now_text())
                    return
                found = self.talks.find(earlier_id)
                if found and not self.talks.moved_to_team(found[1]):
                    self.talks.arrive(*found, note["from"], line, others=note["to"])
                    return
                if found:
                    conv, source = found
                elif conv == note["id"]:
                    conv = self.talks.of(earlier_id)
            # The first note of a conversation, or a further one whose card is gone: from now on this card holds it.
            cards = self.store.docs["streams"]
            at = now_text()
            card = dict({"title": "From " + note["from"]["name"] + ": " + first_line(words), "state": "incoming",
                         "team": {"noteId": note["id"], "role": "recipient", "from": note["from"], "to": note["to"], "fyi": note["fyi"], "passedOn": None, **({"sentFrom": source} if source else {})},
                         "order": next_order(cards)}, **touched(at))
            about = note.get("about")
            if isinstance(about, dict):
                # A note about a teammate's shared card: "About your W12: ..." on its owner's board, else "About
                # Avery's W12: ...". The owner's card can be taken under that card.
                mine = about.get("member") == (self.team() or {}).get("memberId")
                whose = "your" if mine else str(about.get("memberName") or about.get("member")) + "'s"
                card["title"] = first_line("About " + whose + " " + (about.get("label") or "card") + ": " + str(about.get("title") or ""))
                card["team"]["about"] = dict(about, mine=mine)
            if isinstance(note.get("area"), str) and note["area"].strip():
                card["team"]["area"] = note["area"].strip()[:board_share.AREA_MAX]
            card["team"]["theirs"] = {"title": card["title"]}  # the sender's words on the card, for board_passed.py
            counter = self.number(card, None)
            item = {"stream": card_id, "kind": "team", "askedBy": "team", "by": note["from"], "title": board_notes.item_title(words),
                    "blocks": [{"t": "p", "v": words}], "status": "open", "order": 1, "fyi": note["fyi"], "at": note["at"], "pushedAt": None, "passedOn": None}
            line["data"].update(stream=card_id, **self.talks.marks(conv, note["id"], note["to"], first=conv == note["id"]))
            self.store.write(counter + [{"op": "set", "collection": "streams", "doc_id": card_id, "data": card},
                                        {"op": "set", "collection": "items", "doc_id": card_id, "data": item}, line])

    def notes_before(self, note):
        """The ids of the notes this one goes on from: the first of its conversation, and the one it answers. A hub, or a board, from before says less (fyi_answered)."""
        if note.get("about") is not None:
            return []
        named = [note[field] for field in ("thread", "answers") if isinstance(note.get(field), str)]
        return named or [found for found in [self.fyi_answered(note)] if found and note.get("fyi") is True]

    def fyi_answered(self, note):
        """The id of the person's FYI note this one answers, for one that does not name it, or None. It is found by the title the answer starts with, among the notes that went
        to the writer, and only when all of that title belong to the same card: a guess could put a teammate's words on a card they are not about."""
        writer = note["from"]["id"]
        found = [entry for entry in self.fyis_sent() if (entry.get("to") == "all" or writer in (entry.get("to") or [])) and board_notes.answered_words(str(entry.get("title")), note["text"]) is not None]
        homes = {"track-" + entry["id"] if self.store.get("streams", "track-" + entry["id"]) else entry.get("card") for entry in found}
        return found[-1]["id"] if len(homes) == 1 and None not in homes else None

    def line_of_sent(self, note_id):
        """The chat line of a note of the person's, on the card it went out from, or None. Words back on an FYI are a note too (reply)."""
        return self.store.get("talk", "sent-" + note_id) or self.store.get("talk", "reply-" + note_id)

    def answer_item(self, item_id, card_id, member, line, title=None, **fields):
        """The open item for a teammate's words on the person's note, with those before it that the person has not read."""
        held = self.store.get("items", item_id)
        said = line["data"]
        reply = {"id": line["doc_id"], "by": {"id": member["id"], "name": member["name"]}, "at": said["at"], "text": said["text"], "title": title or "New from " + member["name"],
                 "passedOn": None}
        return dict({"stream": card_id, "kind": "team", "askedBy": "team", "status": "open", "order": 1, "pushedAt": None, "passedOn": None}, **fields,
                    **board_notes.showing(board_notes.replies_of(held["data"] if held else None) + [reply]))

    def read_replies(self, item, seen, at, word=READ):
        """(the writes of Read on an item with replies, how many stay). Only the replies the page showed (`seen`) are read: one
        that came just before the press stays open, alone."""
        left = board_notes.not_shown(item["data"], seen)
        if left:
            return [{"op": "update", "collection": "items", "doc_id": item["id"], "data": dict(board_notes.showing(left), **({"undo": None} if item["data"].get("undo") else {}))}], len(left)
        writes = close_note(item["id"], word, at)
        if item["data"].get("undo"):
            writes[0]["data"]["undo"] = None
        return writes, 0

    def linked_track(self, note):
        """The tracking card an FYI note about one of the person's cards answers, or None: the one tracking card under
        that card that is not done and still waits on the note's sender. Zero or several such cards: None, and the
        note gets a card of its own. A note that asks for an answer always gets its own card, so the person can take
        it or press Done and the sender hears so."""
        about, sender = note.get("about"), note["from"]["id"]
        if note.get("fyi") is not True or not isinstance(about, dict) or about.get("member") != (self.team() or {}).get("memberId"):
            return None
        found = []
        for doc in self.store.docs["streams"].values():
            data, team = doc["data"], doc["data"].get("team")
            if data.get("parent") != about.get("card") or data.get("state") == "done" or not isinstance(team, dict) or team.get("role") != "sender":
                continue
            if team.get("teamLeft"):
                continue  # its sender is another person, whatever the id
            owing = (team.get("status") or {}).get(sender)
            if owing is not None and not owing.get("done") and not owing.get("left"):
                found.append(doc)
        return found[0] if len(found) == 1 else None

    def on_sent(self, note_id, to):
        """The hub's answer to a send names the recipients: the wait or the tracking card gets their names (and, for "all",
        learns who they are)."""
        with self.store.lock:
            for line in self.talks.lines(note_id):  # a first note to everyone: now it is known who that is
                if to and line["data"]["noteId"] == note_id and line["data"]["who"] == "you":
                    self.store.write([{"op": "update", "collection": "talk", "doc_id": line["id"], "data": {"with": [{"id": member["id"], "name": member["name"]} for member in to]}}])
            wait = self.wait_of(note_id)
            if wait is not None:
                note = wait["data"]["note"]
                known = {**{member["id"]: member for member in note["to"]}, **{member["id"]: {"id": member["id"], "name": member["name"]} for member in to}}
                status = {key: dict(note["status"].get(key) or board_notes.no_sign(member["name"]), name=member["name"]) for key, member in known.items()}
                sent = (note.get("before") or {}).get("id") in (None, note_id)
                self.write_wait(wait, dict(note, to=list(known.values()), status=status, **({"onItsWay": None, "before": None} if sent else {})))
                # The card made for the note is named after them too, unless the person gave it another title.
                card, called = self.store.get("streams", wait["data"]["stream"]), "Ask " + names(note["to"]) + ": "
                if note["to"] and board_waits.role_of(card) == "asked" and str(card["data"].get("title")).startswith(called):
                    title = first_line("Ask " + names(list(known.values())) + ": " + card["data"]["title"][len(called):])
                    if title != card["data"]["title"]:
                        self.store.write([{"op": "update", "collection": "streams", "doc_id": card["id"], "data": {"title": title}}])
                return
            card = self.store.get("streams", "track-" + note_id)
            if card is None:
                return
            team = card["data"]["team"]
            # Who left before it went out stays on the card, which says so (goes_to_the_rest).
            left = [member for member in team["to"] if (team["status"].get(member["id"]) or {}).get("left")]
            to = to + [member for member in left if member["id"] not in {one["id"] for one in to}] if to else team["to"]
            if not to:  # to everyone, and the hub did not say who that is
                if team.get("stopped"):
                    return
                self.store.write([{"op": "update", "collection": "streams", "doc_id": card["id"], "data": dict({"blocked": board_notes.SENT}, **touched(now_text()))}])
                return
            status = {m["id"]: dict(team["status"].get(m["id"], {"taken": False, "answered": False, "done": False}), name=m["name"]) for m in to}
            fields = {"team": {"to": to, "status": status}}
            if not team.get("titled"):
                fields["title"] = "To " + names(to) + ": " + card["data"]["title"].split(": ", 1)[-1]
            fields.update(progress(to, status, card["data"]))
            if is_open(self.store.get("items", card["id"])):
                fields["state"] = "you"  # a reply was here first: the hub hands a note on before its answer to the send arrives
            self.store.write([{"op": "update", "collection": "streams", "doc_id": card["id"], "data": fields}])

    def on_answer(self, event, member, kind, text):
        """A reply or a status from a teammate. Words go to the card that holds the conversation (board_conversations.arrive), on the board of whoever wrote the note and of all who got
        it, or to a card of a note from before 0.55.0 (answer_on_track). When no card here has it, they get a small one (answers_card). Without words, a sign counts for the wait
        (answer_on_wait), and a done says that they have read a further word. A done on a first FYI note, and a take that nobody waits for, are not shown."""
        note_id, at = event["noteId"], now_text()
        words = kind == "reply" or (kind == "done" and bool(text))
        line = talk(None, "team", "reply" if kind == "reply" else kind, {"reply": text, "taken": "Made it a card", "done": text or "Done", "left": "Left the team"}[kind], event.get("at") or at, by=member, doc_id=line_id(event))
        line["data"]["noteId"] = note_id
        with self.store.lock:
            if self.store.get("talk", line["doc_id"]):
                return  # applied before
            track = self.store.get("streams", "track-" + note_id)
            if track is not None:
                if kind != "reply" or not self.said_before(track["id"], line["data"], line["doc_id"]):
                    self.answer_on_track(track, member, kind, text, line, at)
                return
            found, source = self.talks.find(note_id), None
            if found and self.talks.moved_to_team(found[1]):
                found, source = None, found[1]
            if kind == "reply" and self.said_before(found[1] if found else ANSWER_PREFIX + note_id, line["data"], line["doc_id"]):
                return
            if found is None:
                if words or (kind == "done" and not event.get("fyi")):
                    self.answers_card(note_id, member, line, at, source)
                return
            wait = self.wait_of(note_id)
            if words:
                had = [one for one in self.talks.had(*found, note_id) if one["id"] != member["id"]] if kind == "reply" and event.get("all") is True else []
                self.talks.arrive(*found, member, line, others=had)
            elif wait is not None:
                self.answer_on_wait(wait, member, kind, line, note_id)
            elif kind == "done" and event.get("fyi"):
                self.talks.note_was_read(found[0], note_id, member, line["data"]["at"])
            elif kind == "done":  # a session sent the note without a wait, and the person hears how it ended all the same
                self.talks.arrive(*found, member, line)

    def said_before(self, card_id, line, line_doc):
        """Whether the same words of the same person came on this note SAME_REPLY_SECONDS ago at most: a board of 0.42.0 or
        older sent a reply once more for every press. Such a line makes no news and wakes nobody. The line that is there says
        how often it came (`times`), so that nothing goes without a trace."""
        said_at, of_the_note = parse_utc(line["at"]), line_doc.rpartition("-")[0] + "-"  # a card can wait for the answers to several notes
        for doc in list(self.store.docs["talk"].values()):
            data = doc["data"]
            same = (data.get("stream"), data.get("who"), data.get("kind"), data.get("text")) == (card_id, "team", "reply", line["text"]) and doc["id"].startswith(of_the_note)
            if not same or (data.get("by") or {}).get("id") != line["by"]["id"]:
                continue
            before = parse_utc(data.get("at"))
            if said_at and before and abs((said_at - before).total_seconds()) <= SAME_REPLY_SECONDS:
                self.store.write([{"op": "update", "collection": "talk", "doc_id": doc["id"], "data": {"times": (data.get("times") or 1) + 1}}])
                return True
        return False

    # The wait for an answer, an item on the card the note was sent from (board_notes.new_wait).

    def wait_of(self, note_id):
        """The item that waits for the answers to this note, also one that stopped waiting, or None."""
        return next((doc for doc in self.store.docs["items"].values() if board_notes.is_wait(doc["data"]) and note_id in doc["data"]["note"]["ids"]), None)

    def write_wait(self, wait, note, line=None):
        """Writes the note of a wait, whose names can have changed, and leaves what the item shows as it is. `line`: a line for the chat."""
        fields = {"note": note, **({"title": "Waits on " + board_notes.wait_names(note)} if wait["data"].get("status") == board_notes.WAITING else {})}
        self.store.write([{"op": "set", "collection": "items", "doc_id": wait["id"], "data": dict(wait["data"], **fields)}] + ([line] if line else []))

    def linked_wait(self, note):
        """The wait an FYI note about one of the person's cards answers, or None: the one wait on that card for its sender. The same rule as
        linked_track has."""
        about, sender = note.get("about"), note["from"]["id"]
        if note.get("fyi") is not True or not isinstance(about, dict) or about.get("member") != (self.team() or {}).get("memberId"):
            return None
        found = [doc for doc in self.store.docs["items"].values() if board_notes.is_wait(doc["data"]) and doc["data"].get("stream") == about.get("card")
                 and board_notes.goes_on(doc["data"]["note"]) and any(member["id"] == sender for member in board_notes.still_owe(doc["data"]["note"]))]
        return found[0] if len(found) == 1 else None

    @staticmethod
    def signed(note, member, kind, words, at):
        """The note of a wait with a teammate's sign on it: they took it, answered, marked it done, or left."""
        entry = dict(note["status"].get(member["id"]) or board_notes.no_sign(member["name"]), name=member["name"])
        if kind == "taken":
            entry.update(taken=True, takenAt=entry.get("takenAt") or at)
        elif kind == "left":
            entry["left"] = True
        else:
            entry.update(answered=entry["answered"] or bool(words), done=entry["done"] or kind == "done")
        known = note["to"] if any(one["id"] == member["id"] for one in note["to"]) else note["to"] + [{"id": member["id"], "name": member["name"]}]
        return dict(note, to=known, status=dict(note["status"], **{member["id"]: entry}), lastSign=now_text(), onItsWay=None)

    def answer_on_wait(self, wait, member, kind, line, note_id):
        """A teammate's sign without words, on the card that waits for them. It is only noted, but when nobody else owes an answer: then the board asks, in its own words, since the person
        still waits. The card's own fields stay as they are: its news and its time are shared with the whole team, and it stands under You for its open ask alone. `note_id`: the note
        it is a sign on. Before 0.62.0 a further word could wait too (`asked`), and one who closes an earlier note without a word then ends nothing: only the chat has it."""
        note = wait["data"]["note"]
        here = self.takes_answers(self.store.get("streams", wait["data"]["stream"]))
        before = note["status"].get(member["id"]) or board_notes.no_sign(member["name"])
        line["data"]["stream"] = wait["data"]["stream"]
        if kind == "done" and before.get("asked") not in (None, note_id):
            self.store.write([line])
            return
        note = self.signed(note, member, kind, None, line["data"]["at"])
        if board_notes.replies_of(wait["data"]) or note.get("stopped") or not here or (board_notes.is_over(note, before) and not board_notes.goes_on(note)):
            self.write_wait(wait, note, line)  # nothing to show: a Done after the answer, for one, is no news
            return
        if board_notes.goes_on(note):
            item = board_notes.waiting_item(wait["data"]["stream"], dict(note, quiet=None), note["sentAt"])
        else:
            item = self.boards_ask(wait, note, member["name"] + (" left the team, without an answer" if kind == "left" else " marked it as done" + ("" if note["status"][member["id"]]["answered"] else ", without a reply")))
        self.store.write([{"op": "set", "collection": "items", "doc_id": wait["id"], "data": item}, line])

    @staticmethod
    def boards_ask(wait, note, title, blocks=()):
        """The wait as an ask in the board's own words."""
        return dict({"stream": wait["data"]["stream"], "kind": "team", "askedBy": "team", "status": "open", "title": title, "order": 1, "at": now_text(), "note": note},
                    **({"blocks": list(blocks)} if blocks else {}))

    def ask_quiet_waits(self, now=None):
        """Asks the person about each wait of QUIET_AFTER without a sign: Write again, Keep waiting or Stop waiting. The server's minute loop
        calls it, and no session wakes for it."""
        now = now or datetime.now(timezone.utc)
        with self.store.lock:
            for wait in list(self.store.docs["items"].values()):
                data = wait["data"]
                if data.get("status") != board_notes.WAITING or not board_notes.is_wait(data) or not self.takes_answers(self.store.get("streams", data.get("stream"))):
                    continue
                last = parse_utc(data["note"].get("lastSign"))
                if last is None or now - last < board_notes.QUIET_AFTER:
                    continue
                owing = [member["name"] for member in board_notes.still_owe(data["note"])]
                title = "No reply so far from " + (board_notes.and_words(owing) or "the team")
                self.store.write([{"op": "set", "collection": "items", "doc_id": wait["id"], "data": self.boards_ask(wait, dict(data["note"], quiet=True), title)}])

    def wait_named(self, body):
        """The wait that the page's button is about, {card, item}."""
        wait = self.store.get("items", body.get("item")) if isinstance(body.get("item"), str) else None
        if wait is None or not board_notes.is_wait(wait["data"]) or wait["data"].get("stream") != body.get("card"):
            raise Refused(404, "no wait " + str(body.get("item")))
        if wait["data"].get("status") not in (board_notes.WAITING, "open"):
            raise Refused(409, "the wait is over already")
        return wait

    def keepwaiting(self, body):
        """Keep waiting, on the ask after three quiet days: the wait goes on, and the next ask comes after as long again."""
        with self.store.lock:
            wait, at = self.wait_named(body), now_text()
            if not wait["data"]["note"].get("quiet"):
                raise Refused(409, "there is an answer meanwhile: look at the card")
            note = dict(wait["data"]["note"], quiet=None, lastSign=at)
            self.store.write([{"op": "set", "collection": "items", "doc_id": wait["id"], "data": board_notes.waiting_item(body["card"], note, note["sentAt"])},
                              talk(body["card"], "you", "click", "Keep waiting.", at)])
        return {"card": body["card"]}

    def stop_wait(self, body):
        """Stop waiting, on the line or the ask of a wait. The hub is told nothing, so a late answer still comes to the card."""
        with self.store.lock:
            wait, at = self.wait_named(body), now_text()
            if board_notes.replies_of(wait["data"]):
                raise Refused(409, "an answer came: read it first")
            note = dict(wait["data"]["note"], stopped=True, quiet=None)
            owing = [member["name"] for member in board_notes.still_owe(note)]
            self.store.write([{"op": "set", "collection": "items", "doc_id": wait["id"], "data": self.closed_wait(wait["data"], note, "Stop waiting", at)},
                              *self.ask_is_over(self.store.get("streams", body["card"]), {wait["id"]}),
                              talk(body["card"], "you", "click", "You stopped waiting for " + (board_notes.and_words(owing) or "an answer") + ".", at)])
        return {"card": body["card"]}

    @staticmethod
    def closed_wait(data, note, reply, at):
        return dict(data, status="closed", reply=reply, repliedAt=at, note=note)

    def writeback(self, body):
        """The person's further word in the conversation that `item` (reply-<its id>) names: {card, item, text, to, seen, clientId, sendAnyway}. The item itself is there only when a colleague's words
        came to the card, or are waited for. `to` is whom the form named (writes_to), `seen` the words it stood under: see board_conversations.write_on. When nobody got the first note, this is it."""
        self.require_link()
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")
        self.members_again(body.get("to"))
        with self.store.lock:
            card = self.store.get("streams", body.get("card")) if isinstance(body.get("card"), str) else None
            conv = body["item"][len(ANSWER_PREFIX):] if isinstance(body.get("item"), str) and body["item"].startswith(ANSWER_PREFIX) else None
            press = body["clientId"].lower() if self.is_press(body.get("clientId")) else new_id()
            if self.store.get("talk", "sent-" + press) or self.store.get("talk", "reply-" + press):
                return dict(self.sent_answer(press), again=True)
            held = self.store.get("items", body["item"]) if conv else None
            if held and (held["data"].get("note") or {}).get("teamLeft"):
                raise Refused(409, OF_A_TEAM_LEFT)
            if card is None or conv is None:
                raise Refused(409, "there is nothing to write back to here any more")
            if self.talks.never_went_out(conv, card["id"]):
                over = [{"op": "set", "collection": "items", "doc_id": held["id"], "data": self.closed_wait(held["data"], dict(held["data"]["note"], stopped=True), "Wrote again", now_text())}]
                to = self.writes_to(body, held["data"]["note"], [])
                return self.send({"card": card["id"], "to": to, "text": text, "expects": "answer", "clientId": press, "first": True, "sendAnyway": body.get("sendAnyway")}, lambda note_id, at: over)
            if conv not in self.talks.on_card(card["id"]):
                raise Refused(409, "there is nothing to write back to here any more")
            item = self.talks.item(conv, card["id"])
            seen = body["seen"] if isinstance(body.get("seen"), list) else []
            read = [reply for reply in board_notes.replies_of(item["data"]) if reply not in board_notes.not_shown(item["data"], seen)] if item else []
            note = (item["data"].get("note") if item else None) or {"to": [], "status": {}}
            people = [{"id": member, "name": name} for member, name in self.talks.people(conv, card["id"]).items()]
            to = self.writes_to(body, dict(note, to=people), read)
            answer = self.talks.write_on(conv, card["id"], to, dict(body, clientId=press))
        return dict(answer, left=answer.get("left", 0))

    @staticmethod
    def writes_to(body, note, read):
        """The ids of those a further word goes to: those the form named (`to`, ids), and without that the one colleague there is."""
        known = {**{member["id"]: member for member in note["to"]}, **{reply["by"]["id"]: {"id": reply["by"]["id"], "name": reply["by"]["name"]} for reply in read}}
        if isinstance(body.get("to"), list):
            return list(dict.fromkeys(member for member in body["to"] if isinstance(member, str)))  # whether they are there, board_conversations.still_fits asks
        if len(known) != 1:
            raise Refused(409, "the team's server has not said yet who got the first note" if not known else "say who gets it: `to`, a list of member ids")
        return list(known)

    def title_of_fyi(self, item_id):
        """The title of the person's FYI note that this item holds the answers to."""
        note_id = item_id[len(ANSWER_PREFIX):]
        line = self.store.get("talk", "sent-" + note_id)
        first = board_notes.item_title(str(line["data"].get("text")).split(": ", 1)[-1]) if line else "your answer"
        return next((str(entry["title"]) for entry in self.fyis_sent() if entry.get("id") == note_id and entry.get("title")), first)

    def pass_on(self, body):
        """Send to <agent>, on a teammate's words: the only way by which an agent gets to see them (board_passed.py). {card, item or line, seen, text, files}: the
        words of an ask (those the page showed, `seen`) or of one line in the chat, with what the person says of them. The card's session gets
        both in a note of the person's, each word once: `there` says that it has them already, and `again` that this press (`clientId`) came before. The ask of an answer is read with that."""
        text = body["text"].strip() if isinstance(body.get("text"), str) else ""
        if len(text) > TEXT_MAX:
            raise Refused(400, "text is at most " + str(TEXT_MAX) + " characters")
        with self.store.lock:
            card = self.store.get("streams", body.get("card")) if isinstance(body.get("card"), str) else None
            if card is None or card["data"].get("state") == "incoming" or board_waits.role_of(card) == "answers":
                raise Refused(409, "no agent works on this card: make it a card first")
            item = self.store.get("items", body.get("item")) if isinstance(body.get("item"), str) else None
            wanted = [body["line"]] if isinstance(body.get("line"), str) else self.lines_of_ask(card["id"], item, body.get("seen")) if item else []
            lines = [line for line in (self.store.get("talk", line_id) for line_id in wanted) if line and line["data"].get("stream") == card["id"] and line["data"].get("who") == "team"]
            if not lines:
                raise Refused(404, "no words of a teammate to send")
            press = "pass-" + body["clientId"].lower() if self.is_press(body.get("clientId")) else None
            if press and self.store.get("talk", press):
                return {"card": card["id"], "passed": 0, "again": True}
            lines = [line for line in lines if not line["data"].get("passedOn")]  # each once: a press on another place that shows them wakes nobody
            if not lines:
                return {"card": card["id"], "passed": 0, "there": True}
            at, ids = now_text(), {line["id"] for line in lines}
            writes = [{"op": "update", "collection": "talk", "doc_id": line["id"], "data": {"passedOn": at}} for line in lines]
            writes += self.marked_passed(card, ids, at)
            who = board_notes.and_words(list(dict.fromkeys(str((line["data"].get("by") or {}).get("name") or "a teammate") for line in lines)))
            said = "Passed on what " + who + " wrote."
            passed = [{"by": (line["data"].get("by") or {}).get("name"), "at": line["data"].get("at"), "text": line["data"].get("text")} for line in sorted(lines, key=lambda line: str(line["data"].get("at")))]
            reply = {"stream": card["id"], "kind": "question", "askedBy": "you", "title": (text or said)[:90], "reply": text or said, "status": "answered", "order": board_waits.order_now(),
                     "repliedAt": at, "passed": passed}
            files = [file for file in body["files"] if isinstance(file, dict)] if isinstance(body.get("files"), list) else []
            told = talk(card["id"], "you", "note", (text + "\n\n" if text else "") + said, at, doc_id=press)
            if files:  # what the person attached to their own words, as on any note
                reply["files"] = told["data"]["files"] = files
            self.store.write(writes + [{"op": "add", "collection": "items", "data": reply}, told])
            waiting = self.note_answers(card["id"], item["id"]) if item and board_waits.is_ordinary(card) else []
            left = self.read_answers(card, waiting, body.get("seen"), "Sent to the agent", say=False)["left"] if waiting else 0
        return {"card": card["id"], "passed": len(lines), "left": left}

    def lines_of_ask(self, card_id, item, seen):
        """The ids of the chat lines whose words this ask shows: those of its answers, or of the note a card was made from."""
        if item["data"].get("stream") != card_id:
            return []
        replies = [reply["id"] for reply in board_notes.replies_of(dict(item["data"], status="open")) if reply.get("id")]
        if item["data"].get("replies"):
            return [key for key in replies if not isinstance(seen, list) or key in seen]
        # The note a card was made from: by its id, since a further word can have come within the same second.
        note_id = ((self.store.get("streams", card_id) or {"data": {}})["data"].get("team") or {}).get("noteId")
        own = [line["id"] for line in self.store.docs["talk"].values() if item["id"] == card_id and line["data"].get("stream") == card_id and line["data"].get("who") == "team" and line["data"].get("noteId") == note_id
               and line["data"].get("kind") == "note"]
        if own:
            return own
        return [line["id"] for line in self.store.docs["talk"].values() if line["data"].get("stream") == card_id and line["data"].get("who") == "team"
                and line["data"].get("at") == item["data"].get("at") and (line["data"].get("by") or {}).get("id") == (item["data"].get("by") or {}).get("id")]

    def marked_passed(self, card, ids, at):
        """The writes that mark the asks of this card which show these lines, and the card, when it was made from one of them."""
        writes = []
        for item in self.store.docs["items"].values():
            if item["data"].get("stream") != card["id"] or not isinstance(item["data"].get("by"), dict):
                continue
            if item["data"].get("replies"):
                if any(reply.get("id") in ids for reply in item["data"]["replies"]):
                    replies = [dict(reply, passedOn=at) if reply.get("id") in ids else reply for reply in item["data"]["replies"]]
                    writes.append({"op": "update", "collection": "items", "doc_id": item["id"], "data": {"replies": replies}})
            elif ids & set(self.lines_of_ask(card["id"], item, None)):
                writes.append({"op": "update", "collection": "items", "doc_id": item["id"], "data": {"passedOn": at}})
                if item["id"] == card["id"] and isinstance(card["data"].get("team"), dict):
                    writes.append({"op": "update", "collection": "streams", "doc_id": card["id"], "data": {"team": {"passedOn": at}}})
        return writes

    def answer_on_track(self, track, member, kind, text, line, at):
        """A teammate's reply or status on the tracking card of the person's note. A reply, or a done with an answer,
        brings the card back to the person: state you, with one open item that holds every one the person has not read
        yet, oldest first, and Read. A take, a done without text or a leave changes the state only through
        progress(), and never while that item is open. An event applied before (its line is there) changes nothing,
        so a replay never reopens an item after Read."""
        if self.store.get("talk", line["doc_id"]):
            return
        data = track["data"]
        status = dict(data["team"]["status"])
        entry = dict(status.get(member["id"], {"taken": False, "answered": False, "done": False}), name=member["name"])
        entry["taken"] = entry["taken"] or kind != "left"
        entry["answered"] = entry["answered"] or kind == "reply" or bool(text)
        entry["done"] = entry["done"] or kind == "done"
        if kind == "left":
            entry["left"] = True
        if kind == "done" and text:
            entry["answer"] = text
        entry["endedAt"] = line["data"]["at"]
        status[member["id"]] = entry
        fields = dict({"team": {"status": status}, "news": member["name"] + " " + ("read it" if kind == "done" and data["team"].get("expects") == "read" else {"reply": "replied", "taken": "made it a card", "done": "is done", "left": "left the team"}[kind])},
                      **progress(data["team"]["to"], status, data), **touched(at))
        line["data"]["stream"] = track["id"]
        writes = [line]
        item = self.store.get("items", track["id"])
        if kind == "reply" or (kind == "done" and text):
            fields.update(state="you", archived=False)
            writes.append({"op": "set", "collection": "items", "doc_id": track["id"],
                           "data": self.answer_item(track["id"], track["id"], member, line, title=member["name"] + (" replied" if kind == "reply" else " is done"))})
        elif item and item["data"].get("status") == "open":
            fields["state"] = "you"
        self.store.write([{"op": "update", "collection": "streams", "doc_id": track["id"], "data": fields}] + writes)

    def got_it(self, card, seen=None):
        """Read on a tracking card that a reply brought back: the reply item closes and the card returns to what
        progress() says, blocked while others still owe, else done. With a reply the page had not shown, it stays."""
        item = self.store.get("items", card["id"])
        if not item or item["data"].get("status") != "open":
            raise Refused(409, "no reply waits on " + card["id"])
        data, at = card["data"], now_text()
        writes, left = self.read_replies(item, seen, at)
        if not left:
            ended = {"state": "done", "blocked": None} if data["team"].get("teamLeft") else progress(data["team"]["to"], data["team"]["status"], data)
            writes.append({"op": "update", "collection": "streams", "doc_id": card["id"], "data": dict(ended, **touched(at))})
        self.store.write(writes + [talk(card["id"], "you", "done", "Read.", at)])
        return {"done": card["id"], "left": left}

    def answers_card(self, note_id, member, line, at, source=None):
        """The small incoming card that words land on when no card here has their conversation. It holds it from then on. `source`: the card that had it and went to the team's
        backlog, which the page links to."""
        conv = self.talks.of(note_id)
        card_id = "reply-" + conv
        card = self.store.get("streams", card_id)
        writes = []
        fields = dict({"state": "incoming", "archived": False}, **touched(at))
        if card is None:
            fields.update(title="Answer from " + member["name"], team=dict({"noteId": conv, "role": "answers", "passedOn": None}, **({"sentFrom": source} if source else {})), order=next_order(self.store.docs["streams"]))
            writes += self.number(fields, None)
            writes.append({"op": "set", "collection": "streams", "doc_id": card_id, "data": fields})
        else:
            writes.append({"op": "update", "collection": "streams", "doc_id": card_id, "data": fields})
        line["data"].update(stream=card_id, **self.talks.marks(conv, line["data"].pop("noteId"), ()))
        writes.append({"op": "set", "collection": "items", "doc_id": card_id, "data": self.answer_item(card_id, card_id, member, line, inTeam=self.talks.key(), fyi=True)})
        self.store.write(writes + [line])


def member_row(members, member_id):
    return next((m for m in members or [] if m["id"] == member_id), None)


def permissions_of(row):
    """{admin, manager} of a roster row or team.json. A hub before 0.40.0 sends only `role`, and its admin does both."""
    was_admin = row.get("role") == "admin"
    return {key: row[key] if isinstance(row.get(key), bool) else was_admin for key in ("admin", "manager")}


def local_midnight():
    """Today's 00:00 on this machine, in UTC: the overview's `since`, as the page asks it."""
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def list_entry(entry):
    """A cached card in the hub's list form: every field but blocks, decisions and the History, with effectiveAt and hash."""
    card = {key: value for key, value in entry["card"].items() if key not in ("blocks", "decisions", "history")}
    return dict(card, effectiveAt=entry.get("effectiveAt"), hash=entry.get("hash"), **({"reconciled": entry["reconciled"]} if "reconciled" in entry else {}))


def descendants(cards, card_id):
    """The ids of every card under this one, at any depth."""
    children = {}
    for other_id, card in cards.items():
        if isinstance(card.get("parent"), str):
            children.setdefault(card["parent"], []).append(other_id)
    found, waiting = set(), list(children.get(card_id, []))
    while waiting:
        other_id = waiting.pop()
        if other_id not in found and other_id != card_id:
            found.add(other_id)
            waiting.extend(children.get(other_id, []))
    return found


def tracked_of(doc):
    """A tracking card's team.track {member, card, filter, label, title}, or None for any other card."""
    team = doc["data"].get("team")
    track = team.get("track") if isinstance(team, dict) else None
    return track if isinstance(track, dict) and isinstance(track.get("member"), str) and isinstance(track.get("card"), str) else None


def is_open(item):
    return item is not None and item["data"].get("status") == "open"


def track_filter(value):
    """A track's filter as the hub takes it, or 400."""
    if not isinstance(value, dict) or value.get("kind") not in FILTER_WORDS:
        raise Refused(400, "filter is {kind: any, state, decision, phrase or done, phrase: 1 to " + str(PHRASE_MAX) + " characters for phrase}")
    if value["kind"] != "phrase":
        return {"kind": value["kind"]}
    phrase = value.get("phrase").strip() if isinstance(value.get("phrase"), str) else ""
    if not 1 <= len(phrase) <= PHRASE_MAX:
        raise Refused(400, "a phrase filter needs a phrase of 1 to " + str(PHRASE_MAX) + " characters")
    return {"kind": "phrase", "phrase": phrase}


def filter_words(wanted):
    return FILTER_WORDS[wanted["kind"]] or "\"" + wanted["phrase"] + "\" in news or next"


def change_words(why, head, wanted):
    """What changed, in words, for the tracking card's line and item."""
    if why == "state":
        return "moved to " + str(head.get("state"))
    if why == "decision":
        return "a new decision"
    if why == "phrase":
        return "\"" + str(wanted.get("phrase")) + "\" in news or next"
    if why == "done":
        return "is done"
    if why == "ended":
        return "is no longer shared"
    return "changed"


def gone_of(answer):
    """What a hub says beside its 401 to a board that was removed or whose team was closed: {why, by, at, until}, else None."""
    gone = answer.get("gone") if isinstance(answer, dict) else None
    if not isinstance(gone, dict) or gone.get("why") not in ("removed", "closed"):
        return None
    by, until = gone.get("by"), gone.get("until")
    by = {"id": str(by["id"]), "name": str(by["name"])[:60]} if isinstance(by, dict) and by.get("id") and by.get("name") else None
    return {"why": gone["why"], "by": by, "at": str(gone.get("at") or ""), "until": until if board_share.is_date(until) else None}


def sentence(text):
    return text[:1].upper() + text[1:]


def close_note(card_id, reply, at):
    """Closes the note item of a card, when it is still open."""
    return [{"op": "update", "collection": "items", "doc_id": card_id, "data": {"status": "closed", "reply": reply, "repliedAt": at}}]


def one_update_each(writes):
    """The batch with the updates of one document joined, since a batch names a document once: a note's source card keeps
    its highest sub and changes its state in one write."""
    joined, first = [], {}
    for write in writes:
        key = (write["collection"], write.get("doc_id"))
        if write["op"] == "update" and key in first:
            first[key]["data"].update(write["data"])
            continue
        joined.append(dict(write, data=dict(write["data"])))
        if write["op"] == "update":
            first[key] = joined[-1]
    return joined


def why_failed(error):
    """What the quarantine file says of an event that could not be applied."""
    return type(error).__name__ + ": " + str(error)


def talk(stream, who, kind, text, at, by=None, to=None, doc_id=None):
    data = {"stream": stream, "item": "", "who": who, "kind": kind, "text": text, "at": at}
    if by:
        data["by"] = {"id": by["id"], "name": by["name"]}
    if who == "team":
        data["passedOn"] = None  # when the person passed it on to their agent (pass_on)
    if to:
        data["to"] = to
    write = {"op": "set", "collection": "talk", "doc_id": doc_id, "data": data} if doc_id else {"op": "add", "collection": "talk", "data": data}
    return write


def line_id(event):
    """A transcript line's id from the hub event it came from, so an event applied twice writes one line."""
    return "hub-" + re.sub(r"[^a-z0-9]", "", str(event.get("noteId") or event.get("note", {}).get("id")).lower())[:24] + "-" + str(event["seq"])


def next_order(cards):
    return max((doc["data"].get("order") or 0 for doc in cards.values() if isinstance(doc["data"].get("order"), (int, float))), default=0) + 1


def named(to, names=()):
    """The receivers a draft's `to` holds, for a line: by the names given, else as they are written there."""
    found = [name.strip() for name in (to if isinstance(to, list) else [to]) if isinstance(name, str) and name.strip()]
    return "everyone" if "all" in found else ", ".join(dict(names).get(name, name) for name in found)


def carries_words(entry):
    """Whether this change in the outbox is something the person wrote to a teammate."""
    return entry.get("path") in ("/api/send", "/api/reply") or (entry.get("path") == "/api/done" and bool((entry.get("body") or {}).get("text")))


def new_id():
    return "".join(secrets.choice(ID_LETTERS) for _ in range(20))


def read_answer(response):
    try:
        answer = json.loads(response.read() or b"{}")
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def read_error(response):
    return read_answer(response).get("error")
