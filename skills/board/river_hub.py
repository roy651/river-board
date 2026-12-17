"""The team hub: who is on the team, and the notes its members send each other between their boards.

Usage:
  python3 river_hub.py serve --data <folder> --port <port> [--host <address>]
  python3 river_hub.py invite --data <folder> --name <name> [--role member|admin] [--days 7] [--url http://<host>:<port>]
  python3 river_hub.py remove --data <folder> <member id>
  python3 river_hub.py members --data <folder>

`serve` runs the hub. `invite` prints a one-time link a person trades for a member token with `board.py team join
<link>`; it is valid for --days days. `remove` revokes a member's token at once. `invite`, `remove` and `members` work
on the data folder directly, also while the hub runs: the hub reads members and invites from their files at every
request.

The data folder holds team.json, members/<id>.json, invites/<id>.json, notes/<id>.json, an event log per member
(events/<id>.jsonl, with its last number in events/<id>.seq) and the answers already given per member to each client
id in the last 30 days (clients/<id>.json). A removed member leaves a tombstone, removed/<id>.json, and its event log
and client ids move beside it: its id is never given again. Tokens are never stored: a member and an invite keep only
the SHA-256 of their token.

Each member's board server keeps one event stream open (GET /events with the member's token in X-River-Token). The
events are deltas, numbered per member; a reconnect sends Last-Event-ID and the hub replays what came after it. Every
POST that changes something carries a client id, and a POST that repeats one gets the first answer again, so a board
that resends after a lost answer delivers nothing twice.

Phase 1 speaks plain HTTP, inside the VPN. It must run behind TLS before anyone outside that network joins.
"""

import argparse
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

PING_SECONDS = 15          # a stream gets a ping, and its token is checked again, this often
SOCKET_TIMEOUT = 30        # a connection that sends or takes nothing this long is closed (a stream's writes too)
MAX_CONNECTIONS = 64       # connections served at once; one more is closed at once
STREAM_QUEUE = 1000        # events waiting for one stream; a stream that falls this far behind is closed
CLIENT_DAYS = 30           # how long the answer to a client id is kept
MAX_BODY = 1024 * 1024
TEXT_MAX = 20000
INVITE_DAYS = 7
ONLINE_SECONDS = 300  # a member whose page was active this recently, with its stream connected, is online
ID_SAFE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def read_json(path, fallback=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def write_json(path, data):
    """Writes the file whole, readable by the owner only, through a temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(json.dumps(data, indent=2, ensure_ascii=False))
    os.replace(temporary, path)


class Refused(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# The data folder: members and invites are read from their files every time, so the commands can change them while
# the hub runs.

def members(data):
    found = [read_json(path) for path in sorted((data / "members").glob("*.json"))]
    return [member for member in found if isinstance(member, dict)]


def member_by_token(data, token):
    wanted = token_hash(token or "")
    return next((member for member in members(data) if hmac.compare_digest(member.get("tokenHash", ""), wanted)), None)


def member_id_for(data, name):
    """A readable id from the name, such as "avery", with -2, -3 ... when it is taken, now or by a removed member."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "member"
    taken = {path.stem for path in (data / "members").glob("*.json")} | {path.stem for path in (data / "removed").glob("*.json")}
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = base + "-" + str(n), n + 1
    return candidate


def new_invite(data, name, role, days=INVITE_DAYS):
    """Writes an invite and returns (invite, token). The token is shown once; the file keeps its hash."""
    if role not in ("member", "admin"):
        raise Refused(400, "role is member or admin")
    if not isinstance(name, str) or not name.strip():
        raise Refused(400, "an invite needs a name")
    token = secrets.token_urlsafe(24)
    invite = {"id": secrets.token_hex(8), "name": name.strip()[:60], "role": role, "createdAt": now_text(),
              "expiresAt": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z"),
              "usedAt": None, "tokenHash": token_hash(token)}
    write_json(data / "invites" / (invite["id"] + ".json"), invite)
    return invite, token


def public_invite(invite):
    return {key: invite.get(key) for key in ("id", "name", "role", "createdAt", "expiresAt", "usedAt")}


def remove_member(data, member_id):
    """Revokes a member: a tombstone keeps its id from being given again, its file goes, and its event log and client
    ids move beside the tombstone. The running hub finishes the removal at its next request (Hub.settle_removed)."""
    path = data / "members" / (member_id + ".json")
    if not ID_SAFE.fullmatch(member_id or "") or not path.is_file():
        raise Refused(404, "no member " + str(member_id))
    member = read_json(path, {}) or {}
    removed = data / "removed"
    write_json(removed / (member_id + ".json"), {"id": member_id, "name": member.get("name"), "removedAt": now_text(), "settled": False})
    path.unlink()
    for old, new in ((data / "events" / (member_id + ".jsonl"), removed / (member_id + ".events.jsonl")),
                     (data / "events" / (member_id + ".seq"), removed / (member_id + ".seq")),
                     (data / "clients" / (member_id + ".json"), removed / (member_id + ".clients.json"))):
        if old.exists():
            os.replace(old, new)


def is_removed(data, member_id):
    return (data / "removed" / (member_id + ".json")).exists()


def team_info(data):
    team = read_json(data / "team.json")
    if not isinstance(team, dict):
        team = {"name": "Team", "mode": "hub", "visibility": "public"}
        write_json(data / "team.json", team)
    return team


class Stream:
    """The events waiting for one open stream. A stream that falls STREAM_QUEUE events behind is closed: the board
    reconnects and the hub replays the rest from the log."""

    def __init__(self):
        self.queue = queue.Queue(maxsize=STREAM_QUEUE)
        self.closed = False

    def put(self, event):
        if self.closed:
            return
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
    """The notes, the event logs and the open streams, in memory and on disk, under one lock."""

    def __init__(self, data):
        self.data = data
        self.lock = threading.RLock()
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
        self.settle_removed()

    def log(self, member_id):
        """The member's events. A line that does not parse (a torn write) is skipped and counted on stderr."""
        if member_id not in self.logs:
            events, bad = [], 0
            try:
                lines = (self.data / "events" / (member_id + ".jsonl")).read_text(encoding="utf-8").splitlines()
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
        removed member gets nothing more."""
        with self.lock:
            if is_removed(self.data, member_id):
                return
            events = self.log(member_id)
            seq = self.seqs[member_id] + 1
            event = dict(event, seq=seq)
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

    def once(self, member_id, client_id, action):
        """Runs `action` once per client id of this member and keeps its answer for CLIENT_DAYS days, so a resend
        gets the same answer."""
        if not isinstance(client_id, str) or not CLIENT_ID.fullmatch(client_id):
            raise Refused(400, "every change needs a clientId of 8 to 64 letters, digits, - or _")
        with self.lock:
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
        caches and streams go, and on every note it had not finished it counts as "left", which the sender is told."""
        for path in sorted((self.data / "removed").glob("*.json")):
            tombstone = read_json(path)
            if not isinstance(tombstone, dict) or tombstone.get("settled") is not False or path.name.count(".") != 1:
                continue
            member_id = tombstone["id"]
            with self.lock:
                for cache in (self.logs, self.seqs, self.clients, self.seen):
                    cache.pop(member_id, None)
                for stream in self.streams.pop(member_id, []):
                    stream.close()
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
            # Refused, not renamed: a note's id is also a file name, and a card id on every board it reaches.
            if any(other.lower() == note_id.lower() for other in self.notes):
                raise Refused(409, "a note with this id exists (ids that differ only in case count as one)")
            note = {"id": note_id, "from": person(member), "to": [person(m) for m in to], "text": text, "fyi": fyi, "at": now_text(),
                    "status": {m["id"]: {"taken": False, "answered": False, "done": False} for m in to}}
            self.save_note(note)
            for m in to:
                self.emit(m["id"], {"type": "note", "note": {key: note[key] for key in ("id", "from", "to", "text", "fyi", "at")}})
            return {"note": note_id, "to": note["to"]}
        return self.once(member["id"], body.get("clientId"), deliver)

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
        def deliver():
            note = self.note_for(member, body)
            text = body.get("text") if isinstance(body.get("text"), str) and body.get("text").strip() else None
            if text:
                check_text(text)
            mine = note["status"][member["id"]]
            mine["taken"] = True
            if status == "done":
                mine["done"] = True
                if text:
                    mine["answered"], mine["answer"] = True, text
            self.save_note(note)
            event = {"type": "status", "noteId": note["id"], "fyi": note["fyi"], "member": person(member), "status": status, "at": now_text(), "statuses": note["status"]}
            if text:
                event["text"] = text
            self.emit(note["from"]["id"], event)
            return {"ok": True}
        return self.once(member["id"], body.get("clientId"), deliver)

    # Streams and presence.

    def open_stream(self, member_id, after):
        """A Stream that first holds the events after `after`, then every new one. When more than STREAM_QUEUE
        events wait, it holds the first ones and closes: the board reconnects for the rest."""
        stream = Stream()
        with self.lock:
            for event in self.log(member_id):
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

    def roster(self):
        entries = []
        for m in members(self.data):
            state, last_seen = self.presence(m["id"])
            entries.append(dict({key: m.get(key) for key in ("id", "name", "timeZone", "role", "joinedAt")}, presence=state, lastSeen=last_seen))
        return entries


def check_text(text):
    if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
        raise Refused(400, "text is 1 to " + str(TEXT_MAX) + " characters")


def person(member):
    return {"id": member["id"], "name": member["name"]}


class HubServer(ThreadingHTTPServer):
    """Serves at most MAX_CONNECTIONS connections at once; one more is closed without an answer."""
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
        try:
            self.server.hub.settle_removed()
            route(urlparse(self.path))
        except Refused as refusal:
            self.close_connection = True  # a body left unread must not be read as the next request
            self.send_json(refusal.status, {"error": str(refusal)})

    def member(self, admin=False):
        member = member_by_token(self.server.data, self.headers.get("X-River-Token"))
        if member is None:
            raise Refused(401, "unknown or revoked member token")
        if admin and member.get("role") != "admin":
            raise Refused(403, "only an admin may do this")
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
        hub, data = self.server.hub, self.server.data
        if url.path == "/api/hello":
            self.send_json(200, {"hub": "river-hub", "team": team_info(data).get("name")})
        elif url.path == "/api/me":
            member = self.member()
            self.send_json(200, {key: member.get(key) for key in ("id", "name", "timeZone", "role", "joinedAt")})
        elif url.path == "/api/members":
            self.member()
            self.send_json(200, {"team": team_info(data), "members": hub.roster()})
        elif url.path == "/api/invites":
            self.member(admin=True)
            invites = [read_json(path) for path in sorted((data / "invites").glob("*.json"))]
            self.send_json(200, {"invites": [public_invite(i) for i in invites if isinstance(i, dict)]})
        elif url.path == "/events":
            self.send_events(self.member())
        else:
            raise Refused(404, "no such address")

    def route_post(self, url):
        hub, data = self.server.hub, self.server.data
        if url.path.startswith("/join/"):
            self.send_json(200, self.join(unquote(url.path[len("/join/"):]), self.body()))
            return
        # The token is checked before the body is read, so a stranger cannot make the hub wait on a body.
        member = self.member(admin=url.path in ("/api/invites", "/api/remove"))
        body = self.body()
        if url.path == "/api/invites":
            invite, token = new_invite(data, body.get("name"), body.get("role") or "member")
            # The address members reach the hub at: serve's --url when given, else what this request was sent to.
            base = getattr(self.server, "url", None) or "http://" + str(self.headers.get("Host"))
            self.send_json(200, {"invite": public_invite(invite), "link": base.rstrip("/") + "/join/" + token})
            return
        if url.path == "/api/remove":
            remove_member(data, body.get("member"))
            hub.settle_removed()
            self.send_json(200, {"removed": body.get("member")})
            return
        if url.path == "/api/presence":
            with hub.lock:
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
        elif url.path == "/api/leave":
            remove_member(data, member["id"])
            hub.settle_removed()
            self.send_json(200, {"left": member["id"]})
        else:
            raise Refused(404, "no such address")

    def join(self, token, body):
        """Trades a one-time invite for a member token. An unknown, used or expired invite is refused."""
        data = self.server.data
        with self.server.hub.lock:
            wanted = token_hash(token)
            invites = [i for i in (read_json(path) for path in (data / "invites").glob("*.json")) if isinstance(i, dict)]
            invite = next((i for i in invites if hmac.compare_digest(i.get("tokenHash", ""), wanted)), None)
            if invite is None:
                raise Refused(404, "no such invite")
            if invite.get("usedAt"):
                raise Refused(410, "this invite was used already")
            if datetime.fromisoformat(invite["expiresAt"].replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                raise Refused(410, "this invite has expired")
            name = invite["name"]  # the admin named the person; the joiner cannot change it in phase 1
            zone = body.get("timeZone") if isinstance(body.get("timeZone"), str) else None
            member_token = secrets.token_urlsafe(32)
            member = {"id": member_id_for(data, name), "name": name, "timeZone": zone, "role": invite["role"],
                      "tokenHash": token_hash(member_token), "joinedAt": now_text()}
            write_json(data / "members" / (member["id"] + ".json"), member)
            invite["usedAt"] = member["joinedAt"]
            write_json(data / "invites" / (invite["id"] + ".json"), invite)
        return {"member": {key: member[key] for key in ("id", "name", "role")}, "token": member_token, "team": team_info(data)}

    def send_events(self, member):
        hub = self.server.hub
        try:
            after = int(self.headers.get("Last-Event-ID") or 0)
        except ValueError:
            after = 0
        stream = hub.open_stream(member["id"], after)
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
                    if member_by_token(self.server.data, self.headers.get("X-River-Token")) is None:
                        break  # removed while connected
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
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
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
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--data", required=True)
    serve.add_argument("--port", type=int, required=True)
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--url", help="the address members reach the hub at, for the links `invite` prints")
    invite = commands.add_parser("invite")
    invite.add_argument("--data", required=True)
    invite.add_argument("--name", required=True)
    invite.add_argument("--role", choices=["member", "admin"], default="member")
    invite.add_argument("--days", type=int, default=INVITE_DAYS)
    invite.add_argument("--url")
    remove = commands.add_parser("remove")
    remove.add_argument("--data", required=True)
    remove.add_argument("member")
    commands.add_parser("members").add_argument("--data", required=True)
    args = parser.parse_args()
    data = Path(args.data).expanduser().resolve()
    data.mkdir(parents=True, exist_ok=True)
    os.chmod(data, 0o700)
    try:
        if args.command == "serve":
            team_info(data)
            server = HubServer((args.host, args.port), Handler)
            server.data, server.hub, server.url = data, Hub(data), args.url
            write_json(data / "hub.json", {"port": server.server_port, "url": args.url, "pid": os.getpid()})
            print("river hub on " + args.host + ":" + str(server.server_port) + ", data in " + str(data), flush=True)
            server.serve_forever()
        elif args.command == "invite":
            invite, token = new_invite(data, args.name, args.role, args.days)
            print(invite_link(data, token, args.url))
            print("For " + invite["name"] + " (" + invite["role"] + "), once, until " + invite["expiresAt"] + ". Join with: board.py team join <link>", file=sys.stderr)
        elif args.command == "remove":
            remove_member(data, args.member)
            print("Removed " + args.member + ": its token no longer works.")
        elif args.command == "members":
            for m in members(data):
                print(json.dumps({key: m.get(key) for key in ("id", "name", "role", "timeZone", "joinedAt")}, ensure_ascii=False))
    except Refused as refusal:
        sys.exit(str(refusal))


if __name__ == "__main__":
    main()
