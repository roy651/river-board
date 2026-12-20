"""The board's side of a team (see river_hub.py): the link to the hub, the outbox, and the cards that notes become.

Files in .claude/board/, all readable by the owner only, and kept out of git by .claude/board/.gitignore:
  team.json              {hub, memberId, name, role, token, team, joinedAt}, written by `board.py team join`
  team_state.json        {lastSeq, removed}: the number of the last hub event handled, sent as Last-Event-ID on a
                         reconnect, and whether the hub refused the token (the member was removed)
  outbox.json            the changes not yet taken by the hub, oldest first, each {clientId, path, body}
  team_quarantine.jsonl  one line per hub event that could not be applied, {at, seq, error, event}

The board's server runs one TeamLink, with its two threads once the board is on a team. Its receiver keeps one event
stream open to the hub and applies each event to the board; an event that fails goes to the quarantine file and the
next one is applied. Its sender posts the outbox in order and tells the hub whether a page is open. Both retry with a
backoff from 1 s up to 60 s. The page never sees the member token: it asks the board's server, which asks the hub.

Cards (ids are fixed by the note, so an event applied twice changes nothing):
  note-<note id>   on a recipient's board: state incoming, no owner session (board.py owns() leaves it out), the
                   note as its first item (askedBy "team"), team {noteId, role "recipient", from, to, fyi}
  track-<note id>  on the sender's board, when the sender kept a tracking card: state blocked while it waits, team
                   {noteId, role "sender", to, fyi, status per recipient}; done when every recipient is done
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
from datetime import datetime, timezone
from urllib.parse import urlparse

from board_cards import Refused, label_of, last_sub_write, move_under_writes, next_number, next_sub, whole

TEAM_FILE, STATE_FILE, OUTBOX_FILE, QUARANTINE_FILE = "team.json", "team_state.json", "outbox.json", "team_quarantine.jsonl"
REMOVED = "removed from the team"
BACKOFF_FIRST, BACKOFF_MAX = 1, 60
READ_TIMEOUT = 45          # the hub pings every 15 s: a stream silent this long is dead
PRESENCE_SECONDS = 60      # how often the sender tells the hub a page is open, besides each change
TEXT_MAX = 20000
TITLE_MAX = 80
ID_LETTERS = string.ascii_lowercase + string.digits


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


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
        connection.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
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
    missing = [name for name in (TEAM_FILE, STATE_FILE, OUTBOX_FILE, QUARANTINE_FILE) if name not in lines]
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
        if store is not None:
            store.on_card_done = self.card_done

    def start(self):
        """Starts the receiver and the sender, once, and only when the board is on a team."""
        with self.outbox_lock:
            if self.started or self.team() is None:
                return
            self.started = True
        threading.Thread(target=self.receive, daemon=True).start()
        threading.Thread(target=self.send_loop, daemon=True).start()

    def team(self):
        team = read_file(self.board_dir / TEAM_FILE, None)
        return team if isinstance(team, dict) and team.get("token") and team.get("hub") else None

    def removed(self):
        return read_file(self.board_dir / STATE_FILE, {}).get("removed") is True

    def mark_removed(self, status):
        """The hub refused the token: the member was removed. Nothing more is sent or queued until a new join."""
        state = read_file(self.board_dir / STATE_FILE, {})
        private_write(self.board_dir / STATE_FILE, dict(state, removed=True))
        self.state, self.error = REMOVED, "the hub refused this board's token (" + str(status) + "): leave, then join with a new invite"

    def require_link(self):
        if self.team() is None:
            raise Refused(409, "this board is not on a team: join one first")
        if self.removed():
            raise Refused(409, "this board was " + REMOVED + ": leave, then join with a new invite")

    def info(self):
        """The link's state for the page and /api/ping: connected, retrying, removed from the team or not joined; no
        token. `quarantine` says how many hub events could not be applied, and why the last one failed."""
        team = self.team()
        with self.outbox_lock:
            waiting = len(read_file(self.board_dir / OUTBOX_FILE, []))
        state = "not joined" if team is None else REMOVED if self.removed() else "retrying" if self.state == "not joined" else self.state
        return dict(public(team) if team else {}, state=state, outbox=waiting, error=self.error, quarantine=self.quarantine_line())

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
            ignore_team_files(self.board_dir)
            private_write(self.board_dir / TEAM_FILE, team)
            private_write(self.board_dir / STATE_FILE, {"lastSeq": 0})
            with self.outbox_lock:
                private_write(self.board_dir / OUTBOX_FILE, [])
        self.start()
        return public(team)

    def leave(self):
        """Tells the hub this member leaves (best effort) and forgets the team. A flush under way ends first."""
        with self.link_lock:
            team = read_file(self.board_dir / TEAM_FILE, None)
            if not isinstance(team, dict):
                raise Refused(409, "this board is not on a team")
            told = False
            try:
                told = hub_request(team["hub"], team["token"], "POST", "/api/leave", {})[0] == 200
            except (OSError, http.client.HTTPException):
                pass
            with self.outbox_lock:
                for name in (TEAM_FILE, STATE_FILE, OUTBOX_FILE):
                    (self.board_dir / name).unlink(missing_ok=True)
        return {"left": team.get("team") or team["hub"], "hubTold": told}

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
        last = read_file(self.board_dir / STATE_FILE, {}).get("lastSeq", 0)
        try:
            connection.request("GET", "/events", headers={"X-River-Token": team["token"], "Last-Event-ID": str(last)})
            response = connection.getresponse()
            if response.status == 401:
                self.mark_removed(401)
                return False
            if response.status != 200:
                self.error = "the hub refused the stream (" + str(response.status) + "): " + str(read_error(response))
                return False
            self.state, self.error = "connected", ""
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
            state = read_file(self.board_dir / STATE_FILE, {})
            private_write(self.board_dir / STATE_FILE, dict(state, lastSeq=seq))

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
        else:
            raise ValueError("an event of a kind this board does not know: " + str(kind))

    # The sender: the outbox in order, and the page's presence.

    def send_loop(self):
        delay, told, told_at = BACKOFF_FIRST, None, 0.0
        while True:
            self.wake.wait(timeout=5)
            self.wake.clear()
            team = self.team()
            if team is None or self.state != "connected" or self.removed():
                continue
            try:
                self.flush(team)
                page = self.pages() > 0
                if page != told or time.monotonic() - told_at > PRESENCE_SECONDS:
                    hub_request(team["hub"], team["token"], "POST", "/api/presence", {"page": page})
                    told, told_at = page, time.monotonic()
                delay = BACKOFF_FIRST
            except (OSError, http.client.HTTPException) as error:
                self.error = "the hub did not answer: " + str(error)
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
        """A note the hub refused for good: its tracking card says so, in place of what it waited on."""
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

    # The person's actions, from the page or board.py, through the board's server.

    def send(self, body):
        """A note to teammates: `to` (member ids, or "all"), `text`, `fyi`, `track` (keep a tracking card, default on
        unless fyi), `card` (the card it is sent from: the tracking card goes under it)."""
        self.require_link()
        text, to, fyi = body.get("text"), body.get("to"), body.get("fyi") is True
        if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
            raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")
        if not (to == "all" or (isinstance(to, list) and to and all(isinstance(m, str) and m for m in to))):
            raise Refused(400, "to is a list of member ids, or \"all\"")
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
        self.queue("/api/send", {"clientId": note_id, "to": to, "text": text, "fyi": fyi})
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
        With `under`, the card moves under that card."""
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
        card_done tells the sender. On a card of answers (reply-<id>), only the card moves to done: Got it."""
        card_id, text = body.get("card"), body.get("text")
        text = text.strip() if isinstance(text, str) and text.strip() else None
        if text and len(text) > TEXT_MAX:
            raise Refused(400, "text is at most " + str(TEXT_MAX) + " characters")
        with self.store.lock:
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
            cards = self.store.docs["streams"]
            at = now_text()
            card = dict({"title": "From " + note["from"]["name"] + ": " + first_line(note["text"]), "state": "incoming",
                         "team": {"noteId": note["id"], "role": "recipient", "from": note["from"], "to": note["to"], "fyi": note["fyi"]},
                         "order": next_order(cards)}, **touched(at))
            counter = self.number(card, None)
            item = {"stream": card_id, "kind": "team", "askedBy": "team", "by": note["from"], "title": first_line(note["text"], 90),
                    "blocks": [{"t": "p", "v": note["text"]}], "status": "open", "order": 1, "fyi": note["fyi"], "at": note["at"]}
            self.store.write(counter + [{"op": "set", "collection": "streams", "doc_id": card_id, "data": card},
                                        {"op": "set", "collection": "items", "doc_id": card_id, "data": item},
                                        talk(card_id, "team", "note", note["text"], note["at"], by=note["from"], doc_id=line_id(event))])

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
                self.store.write([{"op": "update", "collection": "streams", "doc_id": track["id"], "data": fields}, line])
            elif mine is not None:
                line["data"]["stream"] = mine["id"]
                self.store.write([{"op": "update", "collection": "streams", "doc_id": mine["id"], "data": touched(at)}, line])
            elif kind in ("reply", "done") and not event.get("fyi"):
                self.answers_card(note_id, member, line, at)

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
            "blocks": [{"t": "p", "v": line["data"]["text"]}], "status": "open", "order": 1, "fyi": True, "at": line["data"]["at"]}})
        self.store.write(writes + [line])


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
