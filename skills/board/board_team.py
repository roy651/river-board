"""The board's side of a team (see river_hub.py): the link to the hub, the outbox, and the cards that notes become.

Files in .claude/board/, all readable by the owner only, and kept out of git by .claude/board/.gitignore:
  team.json              {hub, memberId, name, role, token, team, joinedAt}, written by `board.py team join`
  team_state.json        {lastSeq, removed}: the number of the last hub event handled, sent as Last-Event-ID on a
                         reconnect, and whether the hub refused the token (the member was removed)
  outbox.json            the changes not yet taken by the hub, oldest first, each {clientId, path, body}
  team_quarantine.jsonl  one line per hub event that could not be applied, {at, seq, error, event}
  team_shared.json       the ledger of shared cards: per card {hash, status, reason}, where hash is what the hub holds
                         (or null) and status is shared, held (a secret suspected), too large, refused or over the cap
  team_removals.json     the ids of cards to take off the hub, sent first in every cycle until the hub confirms

team_state.json also keeps the team's visibility as last seen, the person's answer to the sharing question (sharing:
{answer, at}, or null while the question is open, with ask saying why it is asked), leaving while a leave waits for
the hub, and skipped, the number of hub events of a kind this version does not know.

The board's server runs one TeamLink, with its two threads once the board is on a team. Its receiver keeps one event
stream open to the hub and applies each event to the board; an event that fails goes to the quarantine file and the
next one is applied. Its sender posts, in this order, the pending removals of shared cards, the outbox, and the
cards that changed (after 5 s of quiet, 30 s at most), and tells the hub whether a page is open. Both retry with a
backoff from 1 s up to 60 s. The page never sees the member token: it asks the board's server, which asks the hub.

Shared cards (team phase 2) sync by state, not by queue: board_share.py gives each card's shared form, the ledger
keeps the hash the hub holds, and the sender sends the difference. On every (re)connect it asks the hub what it holds
for this member, compares every card and ends with reconciled, after which the hub serves this member's cards again.
Teammates' cards are never copied here: the page reads them from the hub through this board's server.

Cards (ids are fixed by the note, so an event applied twice changes nothing):
  note-<note id>   on a recipient's board: state incoming, no owner session (board.py owns() leaves it out), the
                   note as its first item (askedBy "team"), team {noteId, role "recipient", from, to, fyi}
  track-<note id>  on the sender's board, when the sender kept a tracking card: state blocked while it waits, team
                   {noteId, role "sender", to, fyi, status per recipient}; done when every recipient is done; you
                   while a reply (or an answer, or an FYI note about the card it sits under) waits for Got it
  reply-<note id>  on the sender's board, without a tracking card: a small incoming card for each reply or answer
Teammates' lines are talk lines with who "team" and by {id, name}.
"""

import http.client
import json
import os
import re
import secrets
import string
import threading
import time
import traceback
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse

import board_share
from board_cards import Refused, label_of, last_sub_write, move_under_writes, next_number, next_sub, whole

TEAM_FILE, STATE_FILE, OUTBOX_FILE, QUARANTINE_FILE = "team.json", "team_state.json", "outbox.json", "team_quarantine.jsonl"
SHARED_FILE, REMOVALS_FILE = "team_shared.json", "team_removals.json"
TEAM_FILES = (TEAM_FILE, STATE_FILE, OUTBOX_FILE, QUARANTINE_FILE, SHARED_FILE, REMOVALS_FILE)
FEATURES = "cards"         # announced on the event stream, so the hub sends this board the team event
QUIET_SECONDS = float(os.environ.get("RIVER_BOARD_TEAM_QUIET_SECONDS", 5))  # cards go out after this long without a change ...
MOST_SECONDS = 30          # ... or this long after the first change, whichever comes first
POST_CARDS_MAX = 512 * 1024
MEMBER_CARDS_MAX = 2000
REMOVED = "removed from the team"
BACKOFF_FIRST, BACKOFF_MAX = 1, 60
READ_TIMEOUT = 45          # the hub pings every 15 s: a stream silent this long is dead
PRESENCE_SECONDS = 60      # how often the sender tells the hub a page is open, besides each change
TEXT_MAX = 20000
TITLE_MAX = 80
ID_LETTERS = string.ascii_lowercase + string.digits


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc(text):
    """An ISO UTC time ("...Z") as a datetime, or None."""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")) if isinstance(text, str) else None
    except ValueError:
        return None


def touched(at):
    return {"updatedAt": at, "updated": at[5:16].replace("T", " ")}


def first_line(text, limit=TITLE_MAX):
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def names(people):
    return ", ".join(person["name"] for person in people)


def private_write(path, data):
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(json.dumps(data, indent=2, ensure_ascii=False))
    os.replace(temporary, path)


def read_file(path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def connection_to(hub, timeout):
    """A connection to the hub's address: HTTPS for https (port 443 by default), plain HTTP for http (port 80)."""
    url = urlparse(hub)
    if url.scheme == "https":
        return http.client.HTTPSConnection(url.hostname, url.port or 443, timeout=timeout)
    if url.scheme == "http":
        return http.client.HTTPConnection(url.hostname, url.port or 80, timeout=timeout)
    raise Refused(400, "a hub address starts with http:// or https://")


def hub_request(hub, token, method, path, body=None, timeout=10):
    """(status, answer) from the hub. A hub that does not answer raises OSError or HTTPException."""
    connection = connection_to(hub, timeout)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-River-Token"] = token
    try:
        # UTF-8 as is: escaping non-ASCII text triples a Hebrew card and can push a batch over the hub's 1 MB.
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        raw = response.read()
    finally:
        connection.close()
    try:
        return response.status, json.loads(raw or b"{}")
    except ValueError:
        return response.status, {"error": "the hub answered " + str(response.status) + " with no JSON"}


def public(team):
    return {key: team.get(key) for key in ("hub", "memberId", "name", "role", "team")}


class BodyTooLarge(Exception):
    """The hub answered 413 to a card POST: the body is split, never sent again as it was."""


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
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    missing = [name for name in TEAM_FILES if name not in lines]
    if missing:
        path.write_text("\n".join(lines + missing) + "\n", encoding="utf-8")


class TeamLink:
    def __init__(self, store, board_dir, pages):
        self.store, self.board_dir, self.pages = store, board_dir, pages
        self.state, self.error = "not joined", ""
        self.names = {}  # member id -> name, from the last roster read, for a new tracking card's first line
        self.wake = threading.Event()
        self.outbox_lock = threading.Lock()
        # Held by a flush from start to end, and by join and leave, so leave never deletes the outbox under a flush.
        self.link_lock = threading.Lock()
        self.started = False
        self.state_lock = threading.RLock()  # held for each read, change and write of team_state.json
        self.share_lock = threading.RLock()  # the ledger, the removals and the cards marked dirty
        self.dirty = {}                      # card id -> when it was first marked (time.monotonic())
        self.last_dirty = 0.0
        self.reconcile_due = False           # compare every card with what the hub holds, then say reconciled
        self.over_before = set()             # the cards left out for the 2,000 cap at the last compare
        self.findings = {}                   # card id -> the secret check's open findings at its last judging
        self.own_tokens = []                 # this board's server token, never shared (set by board_server.py)
        if store is not None:
            store.on_card_done = self.card_done
            store.on_write = self.cards_written
            store.busy = self.pending

    def start(self):
        """Starts the receiver and the sender, once, and only when the board is on a team."""
        with self.outbox_lock:
            if self.started or self.team() is None:
                return
            self.started = True
        ignore_team_files(self.board_dir)  # on every start, so a board that joined under an older version is covered
        threading.Thread(target=self.receive, daemon=True).start()
        threading.Thread(target=self.send_loop, daemon=True).start()

    def team(self):
        team = read_file(self.board_dir / TEAM_FILE, None)
        return team if isinstance(team, dict) and team.get("token") and team.get("hub") else None

    def removed(self):
        return self.read_state().get("removed") is True

    def read_state(self):
        state = read_file(self.board_dir / STATE_FILE, {})
        return state if isinstance(state, dict) else {}

    def update_state(self, **changes):
        """Changes team_state.json under its lock: the receiver, the sender and the person's actions all write it."""
        with self.state_lock:
            private_write(self.board_dir / STATE_FILE, dict(self.read_state(), **changes))

    def leaving(self):
        return self.read_state().get("leaving") is True

    def visibility(self):
        return "private" if self.read_state().get("visibility") == "private" else "public"

    def sharing_on(self):
        """Cards go out when the board is on a team, not removed, not leaving, and no sharing question is open (a
        join, a restore or a switch to public asks one, on either kind of team). On a private team a board that
        was never asked shares the cards ticked public."""
        if self.team() is None or self.removed() or self.leaving():
            return False
        state = self.read_state()
        if state.get("ask"):
            return False
        return isinstance(state.get("sharing"), dict) or self.visibility() == "private"

    def mark_removed(self, status):
        """The hub refused the token: the member was removed. Nothing more is sent or queued until a new join."""
        self.update_state(removed=True)
        self.state, self.error = REMOVED, "the hub refused this board's token (" + str(status) + "): leave, then join with a new invite"

    def require_link(self):
        if self.team() is None:
            raise Refused(409, "this board is not on a team: join one first")
        if self.removed():
            raise Refused(409, "this board was " + REMOVED + ": leave, then join with a new invite")
        if self.leaving():
            raise Refused(409, "this board is leaving the team: it waits for the hub to confirm")

    def info(self):
        """The link's state for the page and /api/ping: connected, retrying, removed from the team or not joined; no
        token. `quarantine` says how many hub events could not be applied, and why the last one failed."""
        team = self.team()
        with self.outbox_lock:
            waiting = len(read_file(self.board_dir / OUTBOX_FILE, []))
        state = "not joined" if team is None else REMOVED if self.removed() else "retrying" if self.state == "not joined" else self.state
        return dict(public(team) if team else {}, state=state, outbox=waiting, error=self.error, quarantine=self.quarantine_line(),
                    **(self.sharing_info() if team else {}))

    def sharing_info(self):
        """The sharing part of the link's state, for the page: whether cards go out, the open question and why it is
        asked, the team's visibility, a pending leave, skipped events, and the marks of this board's own cards
        (held, too large, refused, over the cap, removal pending)."""
        state = self.read_state()
        asking = not self.removed() and not self.leaving() and not self.sharing_on()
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
        return {"visibility": self.visibility(), "sharing": "leaving" if self.leaving() else "asking" if asking else "on" if self.sharing_on() else "off",
                "ask": state.get("ask") or "update" if asking else None, "leaving": self.leaving(),
                "shared": sum(1 for entry in ledger.values() if entry.get("hash")), "marks": marks, "cards": cards,
                "skipped": (str(skipped) + " event" + ("s" if skipped > 1 else "") + " of a newer version skipped: update river-board") if skipped else ""}

    def pending(self):
        """True while a removal or a leave waits for the hub: the board's server does not exit idle then."""
        if self.team() is None:
            return False
        with self.share_lock:
            return bool(self.removals()) or self.leaving()

    def quarantine_line(self):
        try:
            lines = (self.board_dir / QUARANTINE_FILE).read_text(encoding="utf-8").splitlines()
        except OSError:
            return ""
        if not lines:
            return ""
        try:
            last = json.loads(lines[-1]).get("error")
        except ValueError:
            last = "unreadable"
        return (str(len(lines)) + " hub event" + ("s" if len(lines) > 1 else "") + " could not be applied; kept in .claude/board/"
                + QUARANTINE_FILE + ". Last: " + str(last))

    # Joining and leaving.

    def join(self, link, zone=None):
        """Trades an invite link for a member token and writes team.json. The event count and the outbox start over.
        The name is the one the admin gave the invite. A board already on a team is refused: leave first."""
        url = urlparse(link.strip() if isinstance(link, str) else "")
        if url.scheme not in ("http", "https") or not url.hostname or not url.path.startswith("/join/"):
            raise Refused(400, "an invite link looks like http://<hub>:<port>/join/<invite> (http or https)")
        hub = url.scheme + "://" + url.netloc
        with self.link_lock:
            if self.team() is not None:
                raise Refused(409, "this board is on a team already: leave first")
            try:
                status, answer = hub_request(hub, None, "POST", url.path, {"timeZone": zone})
            except (OSError, http.client.HTTPException) as error:
                raise Refused(502, "the hub at " + hub + " did not answer: " + str(error))
            if status != 200:
                raise Refused(status, "the hub refused the invite: " + str(answer.get("error")))
            team = {"hub": hub, "memberId": answer["member"]["id"], "name": answer["member"]["name"], "role": answer["member"]["role"],
                    "token": answer["token"], "team": answer.get("team", {}).get("name"), "joinedAt": now_text()}
            visibility = "private" if answer.get("team", {}).get("visibility") == "private" else "public"
            ignore_team_files(self.board_dir)
            private_write(self.board_dir / TEAM_FILE, team)
            with self.state_lock:
                private_write(self.board_dir / STATE_FILE, {"lastSeq": 0, "visibility": visibility, "sharing": None,
                                                            "ask": "join" if visibility == "public" else None})
            with self.outbox_lock:
                private_write(self.board_dir / OUTBOX_FILE, [])
            with self.share_lock:
                for name in (SHARED_FILE, REMOVALS_FILE):
                    (self.board_dir / name).unlink(missing_ok=True)
        self.start()
        return dict(public(team), sharing="waits for your choice on the Team page" if visibility == "public" else "only cards you tick public")

    def leave(self):
        """Tells the hub this member leaves. When the hub confirms (or says the member is gone already), the board
        forgets the team at once. When it does not answer, the leave is pending: nothing more is shared, the token
        stays, and the sender retries until the hub confirms, then forgets the team. A flush under way ends first."""
        with self.link_lock:
            team = read_file(self.board_dir / TEAM_FILE, None)
            if not isinstance(team, dict):
                raise Refused(409, "this board is not on a team")
            status = None
            try:
                status = hub_request(team["hub"], team["token"], "POST", "/api/leave", {})[0]
            except (OSError, http.client.HTTPException):
                pass
            if status in (200, 401):
                self.forget()
                return {"left": team.get("team") or team["hub"], "hubTold": status == 200}
            self.update_state(leaving=True)
        self.wake.set()
        return {"left": team.get("team") or team["hub"], "hubTold": False, "pending": "Leaving, waiting for the hub"}

    def forget(self):
        """Deletes the team's files (the quarantine file stays for reading). Called with link_lock held."""
        with self.outbox_lock, self.state_lock, self.share_lock:
            for name in (TEAM_FILE, STATE_FILE, OUTBOX_FILE, SHARED_FILE, REMOVALS_FILE):
                (self.board_dir / name).unlink(missing_ok=True)
            self.dirty, self.reconcile_due = {}, False

    def roster(self):
        """The hub's roster, for the page. Its names are kept for the next tracking card."""
        members = self.ask_hub("GET", "/api/members")["members"]
        self.names = {m["id"]: m["name"] for m in members}
        return members

    def ask_hub(self, method, path, body=None):
        """A request to the hub for the page (the roster, invites), with this board's token."""
        team = self.team()
        if team is None:
            raise Refused(409, "this board is not on a team")
        try:
            status, answer = hub_request(team["hub"], team["token"], method, path, body)
        except (OSError, http.client.HTTPException) as error:
            raise HubDown(error)
        if status != 200:
            raise Refused(status, str(answer.get("error")))
        return answer

    # The receiver: one stream, events applied in order, the number of the last one kept.

    def receive(self):
        delay = BACKOFF_FIRST
        while True:
            team = self.team()
            if team is None or self.removed():
                self.state, delay = REMOVED if team else "not joined", BACKOFF_FIRST
                time.sleep(1)
                continue
            try:
                if self.listen(team):
                    delay = BACKOFF_FIRST
            except (OSError, http.client.HTTPException, ValueError) as error:
                self.error = "the hub did not answer: " + str(error)
            except Exception as error:  # anything else: the link stays alive and says so
                self.error = "the link failed: " + type(error).__name__ + ": " + str(error)
            if self.team() != team:
                continue  # left or joined again: start over at once
            self.state = "retrying"
            time.sleep(delay)
            delay = min(delay * 2, BACKOFF_MAX)

    def listen(self, team):
        """Reads the hub's stream until it ends. True when it connected."""
        connection = connection_to(team["hub"], READ_TIMEOUT)
        last = self.read_state().get("lastSeq", 0)
        try:
            connection.request("GET", "/events", headers={"X-River-Token": team["token"], "Last-Event-ID": str(last), "X-River-Features": FEATURES})
            response = connection.getresponse()
            if response.status == 401:
                self.mark_removed(401)
                return False
            if response.status != 200:
                self.error = "the hub refused the stream (" + str(response.status) + "): " + str(read_error(response))
                return False
            self.state, self.error = "connected", ""
            self.reconcile_due = True  # every (re)connect compares every card with what the hub holds
            self.wake.set()  # the outbox goes out now
            data, seq = [], None
            while self.team() == team:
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
            return True
        finally:
            connection.close()

    def handle(self, text, seq_text):
        """Applies one event. One that fails, for any reason, goes to the quarantine file; either way the event count
        moves past it, so a reconnect does not replay it and the next event is applied."""
        seq = int(seq_text) if seq_text and seq_text.isdigit() else None
        try:
            event = json.loads(text)
            seq = event["seq"]
            self.apply(event)
        except Exception as error:
            self.quarantine(text, seq, error)
        if seq is not None:
            self.update_state(lastSeq=seq)

    def quarantine(self, text, seq, error):
        why = type(error).__name__ + ": " + str(error)
        try:
            with open(self.board_dir / QUARANTINE_FILE, "a", encoding="utf-8") as file:
                file.write(json.dumps({"at": now_text(), "seq": seq, "error": why, "event": text}, ensure_ascii=False) + "\n")
            os.chmod(self.board_dir / QUARANTINE_FILE, 0o600)
        except OSError:
            self.error = "a hub event could not be applied, nor kept (a full disk?): " + why  # the page shows the quarantine file's line otherwise

    def apply(self, event):
        kind = event.get("type")
        if kind == "note":
            self.on_note(event)
        elif kind == "reply":
            self.on_answer(event, event["from"], "reply", event["text"])
        elif kind == "status":
            self.on_answer(event, event["member"], event["status"], event.get("text"))
        elif kind == "team":
            self.visibility_changed(event["visibility"])
        else:
            # A newer hub's event: skipped and counted, not quarantined (the quarantine is for events that fail).
            with self.state_lock:
                self.update_state(skipped=(self.read_state().get("skipped") or 0) + 1)

    # The sender: the outbox in order, and the page's presence.

    def send_loop(self):
        delay, told, told_at = BACKOFF_FIRST, None, 0.0
        while True:
            self.wake.wait(timeout=self.next_wait())
            self.wake.clear()
            team = self.team()
            if team is None or self.state != "connected" or self.removed():
                continue
            try:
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
            except Exception as error:
                # Any error ends this cycle only: the thread carries removals, notes and the leave, so it never stops.
                if isinstance(error, (OSError, http.client.HTTPException)):
                    self.error = "the hub did not answer: " + str(error)
                else:
                    traceback.print_exc()
                    self.error = "sharing failed: " + repr(error)
                time.sleep(delay)
                delay = min(delay * 2, BACKOFF_MAX)
                self.wake.set()

    def flush(self, team):
        """Posts the outbox, oldest first. An entry leaves the outbox when the hub took it, or refused it for good (a
        4xx other than 401). A 401 means the member was removed: the flush stops and nothing more is queued. A hub
        that does not answer stops the flush with OSError. Holds link_lock throughout, so a leave waits for it."""
        with self.link_lock:
            while self.team() == team and not self.removed():
                with self.outbox_lock:
                    outbox = read_file(self.board_dir / OUTBOX_FILE, [])
                if not outbox:
                    return
                entry = outbox[0]
                status, answer = hub_request(team["hub"], team["token"], "POST", entry["path"], entry["body"])
                if status == 401:
                    self.mark_removed(401)
                    return
                if status >= 500:
                    self.error = "the hub refused a change (" + str(status) + "): " + str(answer.get("error"))
                    raise OSError(self.error)
                if status != 200:
                    self.error = "the hub refused a change for good (" + str(status) + "): " + str(answer.get("error"))
                    self.refused(entry, self.error)
                elif entry["path"] == "/api/send":
                    self.on_sent(entry["body"]["clientId"], answer.get("to") or [])
                with self.outbox_lock:
                    outbox = read_file(self.board_dir / OUTBOX_FILE, [])
                    private_write(self.board_dir / OUTBOX_FILE, [e for e in outbox if e["clientId"] != entry["clientId"]])

    def refused(self, entry, why):
        """A change the hub refused for good shows on its card. A note: its tracking card says so, in place of what it
        waited on. A reply, a take or a done: the note card gets the line "Not delivered: ..."."""
        if entry["path"] in ("/api/reply", "/api/take", "/api/done"):
            card_id, at = "note-" + entry["body"]["noteId"], now_text()
            with self.store.lock:
                if self.store.get("streams", card_id):
                    self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": touched(at)},
                                      talk(card_id, "you", "click", "Not delivered: " + why, at)])
            return
        if entry["path"] != "/api/send":
            return
        with self.store.lock:
            if self.store.get("streams", "track-" + entry["clientId"]):
                self.store.write([{"op": "update", "collection": "streams", "doc_id": "track-" + entry["clientId"],
                                   "data": dict({"blocked": "Not sent: " + why}, **touched(now_text()))}])

    def queue(self, path, body):
        self.require_link()
        client_id = body.get("clientId") or new_id()
        body = dict(body, clientId=client_id)
        with self.outbox_lock:
            outbox = read_file(self.board_dir / OUTBOX_FILE, [])
            private_write(self.board_dir / OUTBOX_FILE, outbox + [{"clientId": client_id, "path": path, "body": body}])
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
        """The store's hook after each batch, with the cards it touched (a card, or an item through its card). Marks
        them and their descendants dirty, and queues at once the removal of any that is on the hub and may no longer
        be (private, archived, deleted, held back, moved under an excluded card). A restore asks the sharing question
        again: a restored card may have lost a later Private tick. Called with the store's lock held."""
        if self.team() is None:
            return
        try:
            if restore:
                self.update_state(sharing=None, ask="restore")
            with self.share_lock:
                cards = {card_id: doc["data"] for card_id, doc in self.store.docs["streams"].items()}
                marked = set()
                for card_id in card_ids:
                    marked |= {card_id} | descendants(cards, card_id)
                now = time.monotonic()
                for card_id in marked:
                    self.dirty.setdefault(card_id, now)
                self.last_dirty = now
                self.queue_removals(marked)
        except Exception:
            # A removal may not be queued: the next cycle compares every card with what the hub holds.
            self.reconcile_due = True
            raise
        finally:
            self.wake.set()

    def queue_removals(self, card_ids):
        """Adds to the removals each of these cards the hub holds that is no longer shared as it stands."""
        ledger = self.ledger()
        on_hub = [card_id for card_id in card_ids if (ledger.get(card_id) or {}).get("hash")]
        if not on_hub:
            return
        view = self.view()
        going = []
        for card_id in on_hub:
            status, reason, _ = self.judge(card_id, view)
            if status != "shared":
                going.append(card_id)
                if status != "excluded":
                    ledger[card_id] = dict(ledger[card_id], status=status, reason=reason)
        if going:
            private_write(self.board_dir / SHARED_FILE, ledger)
            private_write(self.board_dir / REMOVALS_FILE, list(dict.fromkeys(self.removals() + going)))

    def view(self):
        """What judging a card needs, read under the store's lock: the cards, their items, meta/board, the team's
        visibility, the tokens never to share, and the cards over the 2,000 cap (the oldest done ones first)."""
        with self.store.lock:
            docs = dict(self.store.docs["streams"])
            items = {}
            for item in self.store.docs["items"].values():
                items.setdefault(item["data"].get("stream"), []).append(item["data"])
            meta = (self.store.get("meta", "board") or {"data": {}})["data"]
        cards = {card_id: doc["data"] for card_id, doc in docs.items()}
        visibility = self.visibility()
        team = self.team() or {}
        shareable = [card_id for card_id in cards if board_share.exclusion(card_id, cards, meta, visibility) is None]
        over = set()
        if len(shareable) > MEMBER_CARDS_MAX:
            done = sorted((card_id for card_id in shareable if cards[card_id].get("state") == "done"), key=lambda card_id: str(cards[card_id].get("updatedAt") or ""))
            over = set(done[:len(shareable) - MEMBER_CARDS_MAX])
        return {"docs": docs, "cards": cards, "items": items, "meta": meta, "visibility": visibility, "over": over,
                "tokens": [token for token in self.own_tokens + [team.get("token")] if token]}

    def judge(self, card_id, view):
        """(status, reason, shared form) of one card: excluded, held, too large, over the cap, or shared."""
        reason = board_share.exclusion(card_id, view["cards"], view["meta"], view["visibility"])
        if reason:
            return "excluded", reason, None
        if card_id in view["over"]:
            return "over the cap", "over the team's 2,000 cards: the oldest done cards are left out first", None
        card, items = view["cards"][card_id], view["items"].get(card_id, [])
        form = board_share.shared_form(card_id, card, items, view["visibility"])
        whole_form = board_share.shared_form(card_id, card, items, view["visibility"], whole=True)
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
        next cycle compares every card with what the hub holds."""
        try:
            status, answer = hub_request(team["hub"], team["token"], "POST", "/api/cards", body, timeout=30)
        except Exception:
            self.reconcile_due = True
            raise
        if status == 401:
            self.mark_removed(401)
            return None
        if status != 200:
            self.reconcile_due = True
        if status == 413:
            raise BodyTooLarge(str(answer.get("error")))
        if status != 200:
            self.error = "the hub refused the cards (" + str(status) + "): " + str(answer.get("error"))
            raise OSError(self.error)
        return answer

    def send_removals(self, team):
        """Posts the pending removals, first in every cycle, so a failing note never holds one back."""
        with self.link_lock:
            with self.share_lock:
                ids = self.removals()
            if not ids or self.team() != team:
                return
            answer = self.post_cards(team, {"drop": ids})
            if answer is None:
                return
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

    def finish_leave(self, team):
        """The pending leave: the hub confirms (or says the member is gone), then the board forgets the team."""
        with self.link_lock:
            status, answer = hub_request(team["hub"], team["token"], "POST", "/api/leave", {})
            if status not in (200, 401):
                raise OSError("the hub did not confirm the leave (" + str(status) + "): " + str(answer.get("error")))
            self.forget()

    def check_visibility(self, team):
        """Reads the team's visibility from the roster, so a board that missed the team event catches up."""
        status, answer = hub_request(team["hub"], team["token"], "GET", "/api/members")
        if status == 200 and isinstance(answer.get("team"), dict):
            self.visibility_changed(answer["team"].get("visibility"))
            self.asked_since_switch(answer["team"])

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
        with self.state_lock:
            before = self.visibility()
            if before == visibility:
                return
            changes = {"visibility": visibility}
            if visibility == "public":
                changes.update(sharing=None, ask="public")
            elif self.read_state().get("ask") in ("join", "public"):
                changes.update(ask=None)  # on a private team only cards ticked public go out: that question is moot
            self.update_state(**changes)
        if self.store is not None:
            # The store's lock first, then the share lock: the order a write's hook takes them in.
            with self.store.lock, self.share_lock:
                self.queue_removals(list(self.store.docs["streams"]))
            self.reconcile_due = True
        self.wake.set()

    def sync_cards(self, team):
        """Sends the cards that changed, or after a (re)connect every card: puts in batches of at most 512 KB, drops
        for cards that are no longer shared, then reconciled. The ledger follows the hub's answers."""
        if self.reconcile_due:
            self.check_visibility(team)
        if not self.sharing_on():
            return
        full = self.reconcile_due
        if not full and not self.cards_due():
            return
        with self.link_lock:
            if self.team() != team:
                return
            with self.share_lock:
                marked, self.dirty = self.dirty, {}
            try:
                self.send_cards(team, full, marked)
            except Exception:
                with self.share_lock:
                    for card_id, at in marked.items():
                        self.dirty.setdefault(card_id, at)
                raise

    def send_cards(self, team, full, marked):
        on_hub = set()  # on a full compare: every card the hub holds, also one it lists with no hash (see river_hub)
        if full:
            status, answer = hub_request(team["hub"], team["token"], "GET", "/api/cards/mine")
            if status == 401:
                self.mark_removed(401)
                return
            if status == 404:
                self.error = "the hub does not take shared cards yet: update river_hub.py on the hub"
                return
            if status != 200:
                raise OSError("the hub did not list this board's cards (" + str(status) + ")")
            held = answer.get("cards") or {}
            on_hub = set(held)
            with self.share_lock:
                old = self.ledger()
                ledger = {card_id: dict(old.get(card_id) or {}, hash=value, status=(old.get(card_id) or {}).get("status") or "shared") for card_id, value in held.items()}
                ledger.update({card_id: dict(entry, hash=None) for card_id, entry in old.items() if card_id not in held and entry.get("status") != "shared"})
                private_write(self.board_dir / SHARED_FILE, ledger)
        view = self.view()
        with self.share_lock:
            ledger = self.ledger()
        candidates = set(view["cards"]) | set(ledger) if full else set(marked) | set(view["over"]) | self.over_before
        self.over_before = set(view["over"])
        puts, drops = [], []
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
        while waiting:
            batch, batch_drops = waiting.pop(0)
            body = {"put": [{"id": card_id, "card": form} for card_id, form in batch], "drop": batch_drops}
            if not body["put"] and not body["drop"]:
                continue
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
        with self.store.lock, self.share_lock:
            current = self.ledger()
            for card_id in candidates:
                if card_id in ledger:
                    current[card_id] = ledger[card_id]
                else:
                    current.pop(card_id, None)
            private_write(self.board_dir / SHARED_FILE, current)
            self.queue_removals([card_id for card_id, _ in puts if card_id in self.dirty])
        if full:
            if self.post_cards(team, {"reconciled": True}) is not None:
                self.reconcile_due = False

    # The sharing question and the team's default.

    def share(self, body):
        """The person's answer to the sharing question: new-only (every card with no tick of its own gets the Private
        tick, without touching updatedAt), all, or choose (with `cards`, the ids to share; the others get the tick).
        Explicit ticks are never overwritten. The ticks are written first and the answer after, so a crash between
        them leaves the question open, never sharing on with the ticks missing."""
        self.require_link()
        answer, chosen = body.get("answer"), body.get("cards")
        if answer not in ("new-only", "all", "choose"):
            raise Refused(400, "answer is new-only, all or choose")
        if answer == "choose" and not (isinstance(chosen, list) and all(isinstance(card_id, str) for card_id in chosen)):
            raise Refused(400, "choose needs cards, a list of card ids to share")
        chosen = set(chosen or [])
        visibility = self.visibility()
        with self.store.lock:
            writes = []
            for card_id, doc in self.store.docs["streams"].items():
                if isinstance(doc["data"].get("private"), bool):
                    continue
                if answer == "new-only" or (answer == "choose" and card_id not in chosen):
                    writes.append({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"private": True}})
                elif answer == "choose" and visibility == "private":
                    writes.append({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"private": False}})
            if writes:
                self.store.write(writes)
        self.update_state(sharing={"answer": answer, "at": now_text()}, ask=None)
        self.reconcile_due = True
        self.wake.set()
        return {"sharing": "on", "ticked": len(writes)}

    def set_visibility(self, body):
        """The admin's switch of the team's default, through the hub's admin route."""
        visibility = body.get("visibility")
        if visibility not in ("public", "private"):
            raise Refused(400, "visibility is public or private")
        answer = self.ask_hub("POST", "/api/team", {"visibility": visibility})
        self.visibility_changed(visibility)
        return answer

    def teammates(self, path, query):
        """A read of teammates' shared cards from the hub, for the page: the overview, a member's cards, one card."""
        return self.ask_hub("GET", path + ("?" + urlencode(query) if query else ""))

    # The person's actions, from the page or board.py, through the board's server.

    def send(self, body):
        """A note to teammates: `to` (member ids, or "all"), `text`, `fyi`, `track` (keep a tracking card, default on
        unless fyi), `card` (the card it is sent from: the tracking card goes under it), `about` ({member, card}, a
        teammate's shared card the note is about: the hub fills in its label and title, and refuses the note when the
        card is not shared)."""
        self.require_link()
        text, to, fyi, about = body.get("text"), body.get("to"), body.get("fyi") is True, body.get("about")
        if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
            raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")
        if not (to == "all" or (isinstance(to, list) and to and all(isinstance(m, str) and m for m in to))):
            raise Refused(400, "to is a list of member ids, or \"all\"")
        if about is not None and not (isinstance(about, dict) and isinstance(about.get("member"), str) and isinstance(about.get("card"), str)):
            raise Refused(400, "about is {member, card}")
        track = body.get("track") if isinstance(body.get("track"), bool) else not fyi
        source = body.get("card")
        note_id, at = new_id(), now_text()
        with self.store.lock:
            cards = self.store.docs["streams"]
            if source is not None and source not in cards:
                raise Refused(404, "no card " + str(source))
            writes = []
            if track:
                recipients = [{"id": m, "name": self.names.get(m, m)} for m in to] if to != "all" else []
                card = dict({"title": "To " + (names(recipients) or "all") + ": " + first_line(text), "state": "blocked",
                             "blocked": "Waiting on " + (names(recipients) or "the team"),
                             "team": {"noteId": note_id, "role": "sender", "to": recipients, "fyi": fyi, "all": to == "all",
                                      "status": {m["id"]: {"name": m["name"], "taken": False, "answered": False, "done": False} for m in recipients}},
                             "order": next_order(cards)}, **touched(at))
                writes += self.number(card, cards.get(source)) + [
                    {"op": "set", "collection": "streams", "doc_id": "track-" + note_id, "data": card},
                    talk("track-" + note_id, "you", "note", "Sent to " + (names(recipients) or "all") + (" (FYI)" if fyi else "") + ":\n" + text, at)]
            if source is not None:
                writes.append(talk(source, "you", "note", "Sent to the team" + (" (FYI)" if fyi else "") + ": " + text, at, doc_id="sent-" + note_id))
            if writes:
                self.store.write(writes)
        self.queue("/api/send", dict({"clientId": note_id, "to": to, "text": text, "fyi": fyi}, **({"about": {"member": about["member"], "card": about["card"]}} if about else {})))
        return {"note": note_id, "tracking": "track-" + note_id if track else None}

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
        """Takes an incoming note: the card becomes the person's (idle), the note item closes, the sender is told.
        With `under`, the card moves under that card and takes its owner (move_under_writes), so it shows in that
        card's session; without, it stays the home session's."""
        card_id, under = body.get("card"), body.get("under")
        self.require_link()
        with self.store.lock:
            card, team = self.recipient_card(card_id)
            if card["data"].get("state") != "incoming" or team["role"] != "recipient":
                raise Refused(409, "only an incoming note is taken")
            at, where = now_text(), ""
            if under:  # first, so a move the server refuses leaves the note as it was
                writes, _ = move_under_writes(self.store.docs["streams"], card_id, under)
                self.store.write(writes)
                where = " under " + label_of(self.store.get("streams", under)["data"])
            self.store.write(close_note(card_id, "Taken", at) + [
                {"op": "update", "collection": "streams", "doc_id": card_id, "data": dict({"state": "idle"}, **touched(at))},
                talk(card_id, "you", "click", "Took it" + where, at)])
        self.queue("/api/take", {"noteId": team["noteId"]})
        return {"taken": card_id}

    def reply(self, body):
        """A reply to the sender, or with `all` to the sender and the other recipients. The card stays as it is."""
        card_id, text = body.get("card"), body.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
            raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")
        self.require_link()
        with self.store.lock:
            card, team = self.recipient_card(card_id)
            if team["role"] != "recipient":
                raise Refused(409, "a reply goes from a note you received")
            to_all = body.get("all") is True and len(team.get("to") or []) > 1
            self.store.write([talk(card_id, "you", "reply", text, now_text(), to="all" if to_all else team["from"]["name"])])
        self.queue("/api/reply", {"noteId": team["noteId"], "text": text, "all": to_all})
        return {"replied": card_id}

    def done(self, body):
        """Finishes a note: the card moves to done, with the optional answer as a talk line of kind answer, and
        card_done tells the sender. On a card of answers (reply-<id>), only the card moves to done: Got it. On a
        tracking card, Got it closes the reply that brought it back (got_it)."""
        card_id, text = body.get("card"), body.get("text")
        text = text.strip() if isinstance(text, str) and text.strip() else None
        if text and len(text) > TEXT_MAX:
            raise Refused(400, "text is at most " + str(TEXT_MAX) + " characters")
        with self.store.lock:
            track = self.store.get("streams", card_id)
            if track and isinstance(track["data"].get("team"), dict) and track["data"]["team"].get("role") == "sender":
                return self.got_it(track)
            card, team = self.recipient_card(card_id)
            if card["data"].get("state") == "done":
                raise Refused(409, "the card is done already")
            if team["role"] == "recipient":
                self.require_link()
            at = now_text()
            line = talk(card_id, "you", "answer", text, at) if text else talk(card_id, "you", "done", "Got it" if team.get("fyi") or team["role"] == "answers" else "Done", at)
            self.store.write(close_note(card_id, text or "Done", at) + [
                {"op": "update", "collection": "streams", "doc_id": card_id, "data": dict({"state": "done"}, **touched(at))}, line])
        return {"done": card_id}

    def card_done(self, doc):
        """Called by the store when a card enters done, through any write: the page, board.py, a session, done above.
        A note card the person received tells the hub once, with the card's last answer line (a talk line of kind
        answer) when it has one, and its note item closes if it is still open; team.doneSent keeps it to once, also
        when the card is reopened and done again."""
        team = doc["data"].get("team")
        if not isinstance(team, dict) or team.get("role") != "recipient" or team.get("doneSent"):
            return
        if self.team() is None or self.removed():
            return
        answers = [line["data"] for line in self.store.docs["talk"].values()
                   if line["data"].get("stream") == doc["id"] and line["data"].get("kind") == "answer" and line["data"].get("who") != "team"]
        text = max(answers, key=lambda line: str(line.get("at") or ""))["text"] if answers else None
        text = text if isinstance(text, str) and text.strip() else None
        self.queue("/api/done", {"noteId": team["noteId"], "text": text})
        item = self.store.get("items", doc["id"])
        still_open = close_note(doc["id"], text or "Done", now_text()) if item and item["data"].get("status") == "open" else []
        self.store.write(still_open + [{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": {"team": {"doneSent": True}}}])

    # Events from the hub.

    def on_note(self, event):
        note = event["note"]
        card_id = "note-" + note["id"]
        with self.store.lock:
            if self.store.get("streams", card_id):
                return
            track = self.linked_track(note)
            if track is not None:
                line = talk(None, "team", "reply", note["text"], note["at"], by=note["from"], doc_id=line_id(event))
                self.answer_on_track(track, note["from"], "reply", note["text"], line, now_text())
                return
            cards = self.store.docs["streams"]
            at = now_text()
            card = dict({"title": "From " + note["from"]["name"] + ": " + first_line(note["text"]), "state": "incoming",
                         "team": {"noteId": note["id"], "role": "recipient", "from": note["from"], "to": note["to"], "fyi": note["fyi"]},
                         "order": next_order(cards)}, **touched(at))
            about = note.get("about")
            if isinstance(about, dict):
                # A note about a teammate's shared card: "About your W12: ..." on its owner's board, else "About
                # Avery's W12: ...". The owner's card can be taken under that card.
                mine = about.get("member") == (self.team() or {}).get("memberId")
                whose = "your" if mine else str(about.get("memberName") or about.get("member")) + "'s"
                card["title"] = first_line("About " + whose + " " + (about.get("label") or "card") + ": " + str(about.get("title") or ""))
                card["team"]["about"] = dict(about, mine=mine)
            counter = self.number(card, None)
            item = {"stream": card_id, "kind": "team", "askedBy": "team", "by": note["from"], "title": first_line(note["text"], 90),
                    "blocks": [{"t": "p", "v": note["text"]}], "status": "open", "order": 1, "fyi": note["fyi"], "at": note["at"], "pushedAt": None}
            self.store.write(counter + [{"op": "set", "collection": "streams", "doc_id": card_id, "data": card},
                                        {"op": "set", "collection": "items", "doc_id": card_id, "data": item},
                                        talk(card_id, "team", "note", note["text"], note["at"], by=note["from"], doc_id=line_id(event))])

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
            owing = (team.get("status") or {}).get(sender)
            if owing is not None and not owing.get("done") and not owing.get("left"):
                found.append(doc)
        return found[0] if len(found) == 1 else None

    def on_sent(self, note_id, to):
        """The hub's answer to a send names the recipients: the tracking card gets their names (and, for "all",
        learns who they are)."""
        with self.store.lock:
            card = self.store.get("streams", "track-" + note_id)
            if card is None or not to:
                return
            team = card["data"]["team"]
            status = {m["id"]: dict(team["status"].get(m["id"], {"taken": False, "answered": False, "done": False}), name=m["name"]) for m in to}
            fields = {"title": "To " + names(to) + ": " + card["data"]["title"].split(": ", 1)[-1], "team": {"to": to, "status": status}}
            self.store.write([{"op": "update", "collection": "streams", "doc_id": card["id"], "data": dict(fields, **progress(to, status, card["data"]))}])

    def on_answer(self, event, member, kind, text):
        """A reply or a status from a teammate: on the tracking card when there is one, on the note card of a
        co-recipient (reply to all), else on a small card of answers. A take without a tracking card, and anything
        on an FYI note without one, is not shown."""
        note_id, at = event["noteId"], now_text()
        line_text = {"reply": text, "taken": "Took it", "done": text or "Done", "left": "Left the team"}[kind]
        line = talk(None, "team", "reply" if kind == "reply" else kind, line_text, event.get("at") or at, by=member, doc_id=line_id(event))
        with self.store.lock:
            track = self.store.get("streams", "track-" + note_id)
            mine = self.store.get("streams", "note-" + note_id)
            if track is not None:
                self.answer_on_track(track, member, kind, text, line, at)
            elif mine is not None:
                line["data"]["stream"] = mine["id"]
                self.store.write([{"op": "update", "collection": "streams", "doc_id": mine["id"], "data": touched(at)}, line])
            elif kind in ("reply", "done") and not event.get("fyi"):
                self.answers_card(note_id, member, line, at)

    def answer_on_track(self, track, member, kind, text, line, at):
        """A teammate's reply or status on the tracking card of the person's note. A reply, or a done with an answer,
        brings the card back to the person: state you, with one open item that the latest of them rewrites (earlier
        ones stay in the chat) and Got it. A take, a done without text or a leave changes the state only through
        progress(), and never while that item is open. An event applied before (its line is there) changes nothing,
        so a replay never reopens an item after Got it."""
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
        status[member["id"]] = entry
        fields = dict({"team": {"status": status}, "news": member["name"] + " " + {"reply": "replied", "taken": "took it", "done": "is done", "left": "left the team"}[kind]},
                      **progress(data["team"]["to"], status, data), **touched(at))
        line["data"]["stream"] = track["id"]
        writes = [line]
        item = self.store.get("items", track["id"])
        if kind == "reply" or (kind == "done" and text):
            fields.update(state="you", archived=False)
            writes.append({"op": "set", "collection": "items", "doc_id": track["id"], "data": {
                "stream": track["id"], "kind": "team", "askedBy": "team", "by": {"id": member["id"], "name": member["name"]},
                "title": member["name"] + (" replied" if kind == "reply" else " is done"), "blocks": [{"t": "p", "v": text}],
                "status": "open", "order": 1, "at": line["data"]["at"], "pushedAt": None}})
        elif item and item["data"].get("status") == "open":
            fields["state"] = "you"
        self.store.write([{"op": "update", "collection": "streams", "doc_id": track["id"], "data": fields}] + writes)

    def got_it(self, card):
        """Got it on a tracking card that a reply brought back: the reply item closes and the card returns to what
        progress() says, blocked while others still owe, else done."""
        item = self.store.get("items", card["id"])
        if not item or item["data"].get("status") != "open":
            raise Refused(409, "no reply waits on " + card["id"])
        data, at = card["data"], now_text()
        self.store.write(close_note(card["id"], "Got it", at) + [
            {"op": "update", "collection": "streams", "doc_id": card["id"], "data": dict(progress(data["team"]["to"], data["team"]["status"], data), **touched(at))},
            talk(card["id"], "you", "done", "Got it", at)])
        return {"done": card["id"]}

    def answers_card(self, note_id, member, line, at):
        """The small incoming card a reply or an answer lands on when the sender kept no tracking card. A later
        answer to the same note reopens it with one more line and one more Got it."""
        card_id = "reply-" + note_id
        card = self.store.get("streams", card_id)
        writes = []
        fields = dict({"state": "incoming", "archived": False}, **touched(at))
        if card is None:
            fields.update(title="Answer from " + member["name"], team={"noteId": note_id, "role": "answers"}, order=next_order(self.store.docs["streams"]))
            writes += self.number(fields, None)
            writes.append({"op": "set", "collection": "streams", "doc_id": card_id, "data": fields})
        else:
            writes.append({"op": "update", "collection": "streams", "doc_id": card_id, "data": fields})
        line["data"]["stream"] = card_id
        writes.append({"op": "set", "collection": "items", "doc_id": card_id, "data": {
            "stream": card_id, "kind": "team", "askedBy": "team", "by": member, "title": first_line(line["data"]["text"], 90),
            "blocks": [{"t": "p", "v": line["data"]["text"]}], "status": "open", "order": 1, "fyi": True, "at": line["data"]["at"], "pushedAt": None}})
        self.store.write(writes + [line])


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


def progress(to, status, data):
    """A tracking card's fields that follow its recipients: who it still waits on, the table for a group, and done
    when everyone is done. A recipient who left the team (or was removed) counts as finished: "left" in the table."""
    to = to or [{"id": key, "name": value.get("name", key)} for key, value in status.items()]
    of = lambda member: status.get(member["id"], {})
    waiting = [m["name"] for m in to if not of(m).get("done") and not of(m).get("left")]
    gone = [m for m in to if of(m).get("left") and not of(m).get("done")]
    left = [m["name"] for m in gone]
    fields = {"state": "blocked" if waiting else "done", "blocked": "Waiting on " + ", ".join(waiting) if waiting else None}
    if len(to) > 1 or left:
        mark = lambda value: "yes" if value else ""
        rows = [[m["name"], mark(of(m).get("taken")), mark(of(m).get("answered")), "left" if m in gone else mark(of(m).get("done"))] for m in to]
        fields["blocks"] = [{"t": "table", "head": ["Recipient", "Taken", "Answered", "Done"], "rows": rows}]
    if not waiting and data.get("state") != "done":
        answers = [m["name"] + ": " + of(m)["answer"] for m in to if of(m).get("answer")]
        fields["summary"] = ("Everyone is done." if not left else "Everyone is done or has left (" + ", ".join(left) + " left the team).") + (" " + " ".join(answers) if answers else "")
    return fields


def close_note(card_id, reply, at):
    """Closes the note item of a card, when it is still open."""
    return [{"op": "update", "collection": "items", "doc_id": card_id, "data": {"status": "closed", "reply": reply, "repliedAt": at}}]


def talk(stream, who, kind, text, at, by=None, to=None, doc_id=None):
    data = {"stream": stream, "item": "", "who": who, "kind": kind, "text": text, "at": at}
    if by:
        data["by"] = {"id": by["id"], "name": by["name"]}
    if to:
        data["to"] = to
    write = {"op": "set", "collection": "talk", "doc_id": doc_id, "data": data} if doc_id else {"op": "add", "collection": "talk", "data": data}
    return write


def line_id(event):
    """A transcript line's id from the hub event it came from, so an event applied twice writes one line."""
    return "hub-" + re.sub(r"[^a-z0-9]", "", str(event.get("noteId") or event.get("note", {}).get("id")).lower())[:24] + "-" + str(event["seq"])


def next_order(cards):
    return max((doc["data"].get("order") or 0 for doc in cards.values() if isinstance(doc["data"].get("order"), (int, float))), default=0) + 1


def new_id():
    return "".join(secrets.choice(ID_LETTERS) for _ in range(20))


def read_error(response):
    try:
        return json.loads(response.read() or b"{}").get("error")
    except ValueError:
        return None
