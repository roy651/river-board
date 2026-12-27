"""Tests for the team hub alone (river_hub.py), on loopback. Standard library only.

Run from the plugin folder:
  python3 -m unittest tests.test_hub
"""

import hashlib
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

HUB = Path(__file__).resolve().parent.parent / "skills" / "board" / "river_hub.py"
sys.path.insert(0, str(HUB.parent))
import river_hub  # noqa: E402


def wait_until(condition, seconds, step=0.05):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(step)
    return False


class OneTeamServer(river_hub.HubServer):
    """A server in this process. `hub` and `data` are its first team's, and setting `hub` stands for a restart."""

    def __init__(self, root):
        super().__init__(("127.0.0.1", 0), river_hub.Handler)
        river_hub.move_to_teams(root)
        self.teams = river_hub.Teams(root)
        self.data = root / "teams" / river_hub.FIRST_TEAM

    @property
    def hub(self):
        return self.teams.hubs[river_hub.FIRST_TEAM]

    @hub.setter
    def hub(self, hub):
        self.teams.hubs[river_hub.FIRST_TEAM] = hub


class HubFixture:
    """One hub in a temporary data folder, and helpers to talk to it. `root` is its data folder, `data` its first team's."""

    def __init__(self, test):
        self.test = test
        self.root = Path(tempfile.mkdtemp(prefix="hub-test-"))
        self.data = self.root / "teams" / river_hub.FIRST_TEAM
        self.process = None

    def start(self):
        self.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.root), "--port", "0", "--host", "127.0.0.1"],
                                        stdout=subprocess.DEVNULL)
        self.test.addCleanup(self.stop)

        def served():
            try:
                return json.loads((self.root / "hub.json").read_text())["pid"] == self.process.pid
            except (OSError, ValueError, KeyError):
                return False
        self.test.assertTrue(wait_until(served, 5), "the hub wrote no hub.json")
        self.port = json.loads((self.root / "hub.json").read_text())["port"]
        return self

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()

    def restart(self, stderr=None):
        """Stops the hub and serves the same data folder on the same port again."""
        self.stop()
        self.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.root), "--port", str(self.port), "--host", "127.0.0.1"],
                                        stdout=subprocess.DEVNULL, stderr=stderr)
        self.test.assertTrue(wait_until(lambda: self.answers(), 10), "the hub did not come back")

    def answers(self):
        try:
            return self.call("GET", "/api/hello")[0] == 200
        except OSError:
            return False

    def command(self, *args):
        return subprocess.run([sys.executable, str(HUB), *args, "--data", str(self.root)], capture_output=True, text=True, timeout=20)

    def invite(self, name, role="member", days=7):
        result = self.command("invite", "--name", name, "--role", role, "--days", str(days), "--url", "http://127.0.0.1:" + str(self.port))
        self.test.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def call(self, method, path, body=None, token=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        sent = {"Content-Type": "application/json"}
        if token:
            sent["X-River-Token"] = token
        sent.update(headers or {})
        connection.request(method, path, body=None if body is None else json.dumps(body), headers=sent)
        response = connection.getresponse()
        answer = json.loads(response.read() or b"{}")
        connection.close()
        return response.status, answer

    def join(self, link, **body):
        return self.call("POST", urlparse(link).path, body)

    def member(self, name, role="member"):
        status, answer = self.join(self.invite(name, role))
        self.test.assertEqual(status, 200, answer)
        return answer["member"]["id"], answer["token"]

    def stream(self, token, last=None, features=None):
        """The member's event stream read on a thread: (events, socket). Shut the socket down to end it."""
        connection = socket.create_connection(("127.0.0.1", self.port), timeout=30)
        head = ("GET /events HTTP/1.1\r\nHost: 127.0.0.1\r\nX-River-Token: " + token + "\r\n" + ("Last-Event-ID: " + str(last) + "\r\n" if last is not None else "")
                + ("X-River-Features: " + features + "\r\n" if features else "") + "\r\n")
        connection.sendall(head.encode())
        lines = connection.makefile("rb")
        self.test.assertIn(b" 200 ", lines.readline())
        events = []

        def read():
            try:
                for line in lines:
                    line = line.decode().rstrip("\r\n")
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))
            except (OSError, ValueError):
                pass
        threading.Thread(target=read, daemon=True).start()
        self.test.addCleanup(self.close, connection)
        return events, connection

    @staticmethod
    def close(connection):
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # the test ended it already
        connection.close()


class HubTest(unittest.TestCase):
    def setUp(self):
        self.hub = HubFixture(self).start()

    def test_invite_is_used_once(self):
        link = self.hub.invite("Avery")
        self.assertRegex(link, r"^http://127\.0\.0\.1:\d+/join/[\w-]+\.first$")
        status, answer = self.hub.join(link, timeZone="Asia/Jerusalem")
        self.assertEqual(status, 200)
        self.assertEqual(answer["member"], {"id": "avery", "name": "Avery", "role": "member"})
        self.assertEqual(self.hub.call("POST", urlparse(link).path, {})[0], 410)
        self.assertEqual(self.hub.call("POST", "/join/not-a-real-invite", {})[0], 404)
        # The files keep hashes only: neither token is written anywhere in the data folder.
        written = "".join(path.read_text() for path in self.hub.root.rglob("*.json") if path.is_file())
        self.assertNotIn(answer["token"], written)
        self.assertNotIn(urlparse(link).path.rsplit("/", 1)[1], written)
        status, me = self.hub.call("GET", "/api/me", token=answer["token"])
        self.assertEqual((status, me["id"], me["timeZone"]), (200, "avery", "Asia/Jerusalem"))

    def test_expired_invite_refused(self):
        link = self.hub.invite("Iris", days=0)
        status, answer = self.hub.join(link)
        self.assertEqual((status, answer["error"]), (410, "this invite has expired"))

    def test_removed_member_refused(self):
        member_id, token = self.hub.member("Iris")
        self.assertEqual(self.hub.call("GET", "/api/me", token=token)[0], 200)
        result = self.hub.command("remove", member_id)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.hub.call("GET", "/api/me", token=token)[0], 401)
        self.assertEqual(self.hub.call("GET", "/api/me", token="made-up")[0], 401)
        self.assertEqual(self.hub.call("GET", "/api/me")[0], 401)

    def test_admin_routes(self):
        _, admin = self.hub.member("Roy", "admin")
        _, member = self.hub.member("Avery")
        self.assertEqual(self.hub.call("GET", "/api/invites", token=member)[0], 403)
        self.assertEqual(self.hub.call("POST", "/api/invites", {"name": "X"}, token=member)[0], 403)
        status, made = self.hub.call("POST", "/api/invites", {"name": "Iris", "role": "member"}, token=admin)
        self.assertEqual(status, 200)
        self.assertEqual(self.hub.join(made["link"])[0], 200)
        status, listed = self.hub.call("GET", "/api/invites", token=admin)
        self.assertEqual(sorted(i["name"] for i in listed["invites"]), ["Avery", "Iris", "Roy"])
        self.assertTrue(all(i["usedAt"] for i in listed["invites"]))
        self.assertNotIn("tokenHash", listed["invites"][0])
        status, roster = self.hub.call("GET", "/api/members", token=member)
        self.assertEqual([(m["id"], m["presence"]) for m in roster["members"]], [("avery", "away"), ("iris", "away"), ("roy", "away")])
        self.assertNotIn("tokenHash", roster["members"][0])
        self.assertEqual(self.hub.call("POST", "/api/remove", {"member": "iris"}, token=admin)[0], 200)

    def test_replay_after_reconnect(self):
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        for n in range(2):
            status, _ = self.hub.call("POST", "/api/send", {"clientId": "note000" + str(n), "to": ["bob"], "text": "note " + str(n)}, token=alice)
            self.assertEqual(status, 200)
        events, connection = self.hub.stream(bob)
        self.assertTrue(wait_until(lambda: len(events) == 2, 5))
        self.assertEqual([(e["seq"], e["note"]["text"]) for e in events], [(1, "note 0"), (2, "note 1")])
        connection.shutdown(socket.SHUT_RDWR)
        # Offline: a third note waits on the hub, and the reconnect from seq 1 replays 2 and 3, then a live one.
        self.hub.call("POST", "/api/send", {"clientId": "note0002", "to": ["bob"], "text": "note 2"}, token=alice)
        events, _ = self.hub.stream(bob, last=1)
        self.assertTrue(wait_until(lambda: len(events) == 2, 5))
        self.hub.call("POST", "/api/send", {"clientId": "note0003", "to": "all", "text": "note 3"}, token=alice)
        self.assertTrue(wait_until(lambda: len(events) == 3, 5))
        self.assertEqual([e["seq"] for e in events], [2, 3, 4])
        self.assertEqual(events[2]["note"]["to"], [{"id": "bob", "name": "Bob"}])

    def test_client_ids_make_resends_idempotent(self):
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        body = {"clientId": "same-id-1", "to": ["bob"], "text": "once"}
        first = self.hub.call("POST", "/api/send", body, token=alice)
        again = self.hub.call("POST", "/api/send", body, token=alice)
        self.assertEqual(first, again)
        reply = {"clientId": "reply-id-1", "noteId": "same-id-1", "text": "ok"}
        self.assertEqual(self.hub.call("POST", "/api/reply", reply, token=bob)[0], 200)
        self.assertEqual(self.hub.call("POST", "/api/reply", reply, token=bob)[0], 200)
        bob_events, _ = self.hub.stream(bob)
        alice_events, _ = self.hub.stream(alice)
        self.assertTrue(wait_until(lambda: bob_events and alice_events, 5))
        time.sleep(0.3)
        self.assertEqual([e["type"] for e in bob_events], ["note"])
        self.assertEqual([(e["type"], e["text"]) for e in alice_events], [("reply", "ok")])
        # A change without a client id, or on a note the member did not get, is refused.
        self.assertEqual(self.hub.call("POST", "/api/send", {"to": ["bob"], "text": "x"}, token=alice)[0], 400)
        self.assertEqual(self.hub.call("POST", "/api/take", {"clientId": "take-id-1", "noteId": "same-id-1"}, token=alice)[0], 404)

    def test_group_note_with_mixed_answers(self):
        _, alice = self.hub.member("Alice")
        tokens = {name: self.hub.member(name)[1] for name in ("Bob", "Cara", "Dan")}
        self.hub.call("POST", "/api/send", {"clientId": "group-note-1", "to": ["bob", "cara", "dan"], "text": "Who can review?"}, token=alice)
        self.hub.call("POST", "/api/take", {"clientId": "bob-take-1", "noteId": "group-note-1"}, token=tokens["Bob"])
        self.hub.call("POST", "/api/reply", {"clientId": "cara-reply-1", "noteId": "group-note-1", "text": "Not me", "all": True}, token=tokens["Cara"])
        self.hub.call("POST", "/api/done", {"clientId": "cara-done-1", "noteId": "group-note-1"}, token=tokens["Cara"])
        self.hub.call("POST", "/api/done", {"clientId": "dan-done-1", "noteId": "group-note-1", "text": "Done it"}, token=tokens["Dan"])
        events, _ = self.hub.stream(alice)
        self.assertTrue(wait_until(lambda: len(events) == 4, 5))
        self.assertEqual([(e["type"], e.get("member", e.get("from"))["id"], e.get("status"), e.get("text")) for e in events],
                         [("status", "bob", "taken", None), ("reply", "cara", None, "Not me"), ("status", "cara", "done", None), ("status", "dan", "done", "Done it")])
        dan = dict(events[-1]["statuses"]["dan"])
        taken_at, done_at = dan.pop("takenAt"), dan.pop("doneAt")
        self.assertIsNotNone(taken_at)
        self.assertEqual(taken_at, done_at)  # a done without a take counts as both, at once
        self.assertEqual(dan, {"taken": True, "answered": True, "done": True, "answer": "Done it"})
        # Reply to all reaches the other recipients too, not Cara herself.
        bob_events, _ = self.hub.stream(tokens["Bob"])
        cara_events, _ = self.hub.stream(tokens["Cara"])
        self.assertTrue(wait_until(lambda: len(bob_events) == 2 and len(cara_events) == 1, 5))
        self.assertEqual(bob_events[1]["text"], "Not me")

    def test_case_twin_note_id_refused(self):
        """Note ids that differ only in case would share a file on the hub and a card id on a board: the second is
        refused (the hub does not rename it)."""
        _, alice = self.hub.member("Alice")
        self.hub.member("Bob")
        self.assertEqual(self.hub.call("POST", "/api/send", {"clientId": "ProbeNoteAAAA", "to": "all", "text": "one"}, token=alice)[0], 200)
        status, answer = self.hub.call("POST", "/api/send", {"clientId": "probenoteaaaa", "to": "all", "text": "two"}, token=alice)
        self.assertEqual(status, 409)
        self.assertIn("differ only in case", answer["error"])

    def test_removed_id_is_never_given_again(self):
        _, alice = self.hub.member("Alice")
        self.hub.member("Bob")
        self.hub.member("Iris")
        self.hub.call("POST", "/api/send", {"clientId": "note-for-iris", "to": ["bob", "iris"], "text": "Old note"}, token=alice)
        self.assertEqual(self.hub.command("remove", "iris").returncode, 0)
        self.assertTrue((self.hub.data / "removed" / "iris.json").exists())
        self.assertTrue((self.hub.data / "removed" / "iris.events.jsonl").exists())
        self.assertFalse((self.hub.data / "events" / "iris.jsonl").exists())
        # The next Iris gets a new id and none of the old notes.
        new_id, new_token = self.hub.member("Iris")
        self.assertEqual(new_id, "iris-2")
        events, _ = self.hub.stream(new_token)
        time.sleep(0.5)
        self.assertEqual(events, [])
        # The sender hears that the removed recipient left: the note counts her as finished.
        alice_events, _ = self.hub.stream(alice)
        self.assertTrue(wait_until(lambda: alice_events, 5))
        self.assertEqual([(e["type"], e["status"], e["member"]["id"]) for e in alice_events], [("status", "left", "iris")])
        self.assertTrue(alice_events[0]["statuses"]["iris"]["left"])
        # A leave counts the same way, and is settled at once.
        _, bob = self.hub.member("Bobby")
        self.hub.call("POST", "/api/send", {"clientId": "note-for-bobby", "to": ["bobby"], "text": "Hi"}, token=alice)
        self.assertEqual(self.hub.call("POST", "/api/leave", {}, token=bob)[0], 200)
        self.assertTrue(wait_until(lambda: len(alice_events) == 2, 5))
        self.assertEqual((alice_events[1]["status"], alice_events[1]["member"]["id"]), ("left", "bobby"))

    def test_join_keeps_the_invites_name(self):
        status, answer = self.hub.join(self.hub.invite("Avery"), name="Mallory")
        self.assertEqual((status, answer["member"]["name"], answer["member"]["id"]), (200, "Avery", "avery"))

    def test_torn_log_line_is_skipped_and_numbers_never_go_back(self):
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        for n in range(2):
            self.hub.call("POST", "/api/send", {"clientId": "torn-note-" + str(n), "to": ["bob"], "text": "note " + str(n)}, token=alice)
        log = self.hub.data / "events" / "bob.jsonl"
        first = log.read_text().splitlines()[0]
        self.hub.stop()
        log.write_text(first + "\n" + '{"type": "note", "se')  # the second event's line, torn
        errors = self.hub.root.parent / (self.hub.root.name + "-stderr.txt")
        with open(errors, "w") as stderr:
            self.hub.restart(stderr=stderr)
        self.hub.call("POST", "/api/send", {"clientId": "torn-note-2", "to": ["bob"], "text": "note 2"}, token=alice)
        events, _ = self.hub.stream(bob)
        self.assertTrue(wait_until(lambda: len(events) == 2, 5))
        time.sleep(0.2)
        self.assertEqual([(e["seq"], e["note"]["text"]) for e in events], [(1, "note 0"), (3, "note 2")])
        self.assertEqual(log.read_text().splitlines()[1:], ['{"type": "note", "se', json.dumps(events[1], ensure_ascii=False)])
        self.assertIn("skipped 1 unreadable line(s) in events/bob.jsonl", errors.read_text())

    def test_old_client_ids_are_dropped(self):
        _, alice = self.hub.member("Alice")
        self.hub.member("Bob")
        kept = {"old-client-1": {"at": time.time() - 31 * 86400, "answer": {"ok": True}},
                "new-client-1": {"at": time.time() - 86400, "answer": {"ok": True}}}
        (self.hub.data / "clients").mkdir(exist_ok=True)
        (self.hub.data / "clients" / "alice.json").write_text(json.dumps(kept))
        self.assertEqual(self.hub.call("POST", "/api/send", {"clientId": "fresh-note-1", "to": ["bob"], "text": "x"}, token=alice)[0], 200)
        self.assertEqual(sorted(json.loads((self.hub.data / "clients" / "alice.json").read_text())), ["fresh-note-1", "new-client-1"])


def read_to_end(connection, seconds):
    """Everything the hub sends until it closes the connection, or None when it is still open after `seconds`."""
    connection.settimeout(seconds)
    received = b""
    try:
        while True:
            chunk = connection.recv(65536)
            if not chunk:
                return received
            received += chunk
    except (TimeoutError, socket.timeout):
        return None
    except ConnectionResetError:
        return received


class InProcessHubTest(unittest.TestCase):
    """The hub's limits, on a hub served in this process so a test can shorten them."""

    def serve(self, **limits):
        for name, value in limits.items():
            patcher = mock.patch.object(river_hub, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        root = Path(tempfile.mkdtemp(prefix="hub-test-"))
        server = OneTeamServer(root)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.hub = HubFixture(self)
        self.hub.root, self.hub.data, self.hub.port = root, server.data, server.server_port
        return server

    def raw(self):
        connection = socket.create_connection(("127.0.0.1", self.hub.port), timeout=10)
        self.addCleanup(connection.close)
        return connection

    def test_token_is_checked_before_the_body(self):
        self.serve()
        connection = self.raw()
        connection.sendall(b"POST /api/send HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 500000\r\n\r\n")
        connection.settimeout(5)
        self.assertIn(b" 401 ", connection.recv(4096))

    def test_made_link_uses_the_configured_url(self):
        server = self.serve()
        _, admin = self.hub.member("Roy", "admin")
        status, made = self.hub.call("POST", "/api/invites", {"name": "Iris"}, token=admin)
        self.assertEqual(status, 200)
        self.assertTrue(made["link"].startswith("http://127.0.0.1:" + str(self.hub.port) + "/join/"), made["link"])  # no --url: the Host
        server.url = "https://hub.example:8443/"
        status, made = self.hub.call("POST", "/api/invites", {"name": "Dora"}, token=admin)
        self.assertRegex(made["link"], r"^https://hub\.example:8443/join/[\w-]+\.first$")

    def test_idle_connection_is_closed(self):
        self.serve(SOCKET_TIMEOUT=0.5)
        self.assertEqual(read_to_end(self.raw(), 5), b"")

    def test_connections_are_capped(self):
        self.serve(MAX_CONNECTIONS=2)
        idle = [self.raw(), self.raw()]
        time.sleep(0.3)
        self.assertEqual(read_to_end(self.raw(), 5), b"")  # the third is closed at once
        for connection in idle:
            connection.close()
        self.assertTrue(wait_until(self.hub.answers, 5))

    def test_stream_that_falls_behind_is_closed_and_replays_the_rest(self):
        self.serve(STREAM_QUEUE=3)
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        for n in range(5):
            self.hub.call("POST", "/api/send", {"clientId": "queue-note-" + str(n), "to": ["bob"], "text": "note " + str(n)}, token=alice)
        connection = self.raw()
        connection.sendall(("GET /events HTTP/1.1\r\nHost: 127.0.0.1\r\nX-River-Token: " + bob + "\r\n\r\n").encode())
        received = read_to_end(connection, 5)
        self.assertIsNotNone(received, "the stream stayed open")
        self.assertEqual(received.count(b"\ndata: "), 3)
        events, _ = self.hub.stream(bob, last=3)
        self.assertTrue(wait_until(lambda: len(events) == 2, 5))
        self.assertEqual([e["seq"] for e in events], [4, 5])

    def test_stream_token_is_checked_again_under_traffic(self):
        server = self.serve(PING_SECONDS=0.3)
        self.hub.member("Bob")
        bob = self.hub.member("Bobby")[1]
        connection = self.raw()
        connection.sendall(("GET /events HTTP/1.1\r\nHost: 127.0.0.1\r\nX-River-Token: " + bob + "\r\n\r\n").encode())
        stop = threading.Event()
        self.addCleanup(stop.set)

        def traffic():
            while not stop.is_set():
                server.hub.emit("bobby", {"type": "tick"})
                time.sleep(0.05)
        threading.Thread(target=traffic, daemon=True).start()
        time.sleep(0.5)
        member_file = self.hub.data / "members" / "bobby.json"
        member_file.write_text(json.dumps(dict(json.loads(member_file.read_text()), tokenHash="revoked")))
        self.assertIsNotNone(read_to_end(connection, 5), "the stream of a revoked token stayed open under traffic")



def iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def shared(card_id, **fields):
    """A card's shared form with every field, as a board sends it."""
    form = {"id": card_id, "label": "W1", "title": "A card", "state": "running", "summary": None, "news": None, "next": None,
            "running": None, "blocked": None, "waitingOn": None, "due": None, "updatedAt": iso(datetime.now(timezone.utc)),
            "parent": None, "recurring": False, "blocks": [], "asks": 0, "decisions": [], "private": False, "sharedUnder": "public"}
    form.update(fields)
    return form


class LockGate:
    """Stands in for the hub's lock and says when a request is waiting on it."""

    def __init__(self, lock):
        self.lock, self.waiting = lock, threading.Event()

    def __enter__(self):
        self.waiting.set()
        self.lock.acquire()
        return self

    def __exit__(self, *exception):
        self.lock.release()


class CardsTest(unittest.TestCase):
    """Shared cards on a hub served in this process, so a test can lower the caps and restart the hub's memory."""

    serve = InProcessHubTest.serve

    def put(self, token, *cards, drop=(), reconciled=True, **body):
        return self.hub.call("POST", "/api/cards", dict({"put": [{"id": c["id"], "card": c} for c in cards], "drop": list(drop), "reconciled": reconciled}, **body), token=token)

    def listed(self, token, member):
        status, answer = self.hub.call("GET", "/api/cards?member=" + member, token=token)
        self.assertEqual(status, 200, answer)
        return [card["id"] for card in answer["cards"]]

    def restart(self, server):
        """A new hub on the same data folder: what a restart of the process keeps."""
        server.hub = river_hub.Hub(server.data)

    def test_put_twice_is_idempotent(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        card = shared("W1-card", news="Raised to 4 MB")
        status, first = self.put(alice, card)
        self.assertEqual(status, 200, first)
        self.assertEqual(first, {"hashes": {"W1-card": hashlib.sha256(river_hub.canonical(card)).hexdigest()}, "dropped": [], "refused": {}, "reconciled": True})
        path = self.hub.data / "cards" / "alice" / "W1-card.json"
        written, stamp = path.read_text(), os.stat(path).st_mtime_ns
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        time.sleep(0.05)
        self.assertEqual(self.put(alice, card), (200, first))
        self.assertEqual((path.read_text(), os.stat(path).st_mtime_ns), (written, stamp))

    def test_drop(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        self.put(alice, shared("one"), shared("two"))
        status, answer = self.put(alice, drop=["one", "never-held"])
        self.assertEqual((status, answer["dropped"], answer["refused"]), (200, ["one", "never-held"], {}))
        self.assertFalse((self.hub.data / "cards" / "alice" / "one.json").exists())
        self.assertEqual(sorted(self.hub.call("GET", "/api/cards/mine", token=alice)[1]["cards"]), ["two"])

    def test_malformed_cards_are_refused_by_id_and_the_rest_applied(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        decision = {"title": "Kafka size", "choice": "4 MB", "at": None}
        status, answer = self.put(alice, shared("good"), dict(shared("extra"), pins=[]), shared("block", blocks=[{"t": "note", "v": "draft"}]),
                                  shared("decided", decisions=[decision] * 21), shared("../x"))
        self.assertEqual(status, 200)
        self.assertEqual(list(answer["hashes"]), ["good"])
        self.assertEqual(answer["refused"], {"extra": "unknown fields: pins", "block": 'unknown block type "note"',
                                             "decided": "decisions is a list of at most 20", "../x": "not a card id"})
        self.assertEqual(sorted(self.hub.call("GET", "/api/cards/mine", token=alice)[1]["cards"]), ["good"])

    def test_card_size_counts_bytes(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        card = shared("hebrew", blocks=[{"t": "p", "v": "א" * 11000}] * 3)
        text = json.dumps(card, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self.assertLess(len(text), 64 * 1024)
        self.assertGreater(len(text.encode("utf-8")), 64 * 1024)
        status, answer = self.put(alice, card, shared("small"))
        self.assertEqual(status, 200)
        self.assertEqual(answer["refused"], {"hebrew": "too large (65 KB), at most 64 KB"})
        self.assertEqual(list(answer["hashes"]), ["small"])

    def test_member_and_post_caps(self):
        self.serve(MEMBER_CARDS_MAX=3, MEMBER_BYTES_MAX=3000, POST_CARDS_MAX=4000)
        _, alice = self.hub.member("Alice")
        answer = self.put(alice, *[shared("c" + str(n)) for n in range(4)])[1]
        self.assertEqual((sorted(answer["hashes"]), answer["refused"]), (["c0", "c1", "c2"], {"c3": "a member shares at most 3 cards"}))
        self.assertEqual(self.put(alice, shared("c0", news="changed"))[1]["refused"], {})  # a held card may change
        self.put(alice, drop=["c0", "c1", "c2"])
        big = [shared("b" + str(n), summary="x" * 1000) for n in range(3)]
        self.assertTrue(all(1000 < len(river_hub.canonical(card)) < 1500 for card in big))
        answer = self.put(alice, *big)[1]
        self.assertEqual((sorted(answer["hashes"]), answer["refused"]), (["b0", "b1"], {"b2": "a member shares at most 3 KB of cards"}))
        # Over the POST's cap the whole POST is refused, and nothing in it applied.
        status, answer = self.put(alice, shared("p1", summary="y" * 2500), shared("p2", summary="z" * 2500), drop=["b0"])
        self.assertEqual(status, 413, answer)
        self.assertEqual(sorted(self.hub.call("GET", "/api/cards/mine", token=alice)[1]["cards"]), ["b0", "b1"])

    def test_members_write_only_their_own_cards(self):
        server = self.serve()
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        status, answer = self.put(alice, shared("mine"), member="bob")
        self.assertEqual((status, answer["error"]), (403, "a member writes only its own cards"))
        self.assertEqual(self.put(alice, shared("mine"), member="alice")[0], 200)
        # Another member reads them, but holds none of them.
        self.assertEqual(self.listed(bob, "alice"), ["mine"])
        self.assertEqual(self.hub.call("GET", "/api/card?member=alice&id=mine", token=bob)[1]["card"]["id"], "mine")
        self.assertEqual(self.hub.call("GET", "/api/cards/mine", token=bob)[1], {"cards": {}})
        self.assertEqual(self.hub.call("GET", "/api/cards?member=nobody", token=bob)[0], 404)
        self.assertEqual(self.hub.call("GET", "/api/cards?member=alice")[0], 401)
        # A put that reaches the lock while a removal goes in is refused once the removal is in.
        real = server.hub.lock
        real.acquire()
        server.hub.lock = gate = LockGate(real)
        answers = []
        racing = threading.Thread(target=lambda: answers.append(self.put(bob, shared("late"))))
        racing.start()
        self.assertTrue(gate.waiting.wait(5))
        time.sleep(0.1)
        river_hub.remove_member(self.hub.data, "bob")
        real.release()
        racing.join(10)
        server.hub.lock = real
        self.assertEqual(answers[0][0], 401)
        self.assertFalse((self.hub.data / "cards" / "bob").exists())
        self.assertNotIn("late", server.hub.cards.get("bob", {}))

    def test_private_card_is_never_served(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        answer = self.put(alice, shared("open"), shared("secret", private=True, updatedAt=None))[1]
        self.assertEqual(sorted(answer["hashes"]), ["open", "secret"])
        self.assertEqual(self.listed(bob, "alice"), ["open"])
        self.assertEqual(self.hub.call("GET", "/api/card?member=alice&id=secret", token=bob)[0], 404)
        overview = self.hub.call("GET", "/api/overview?since=" + iso(datetime.now(timezone.utc) - timedelta(hours=1)), token=bob)[1]
        self.assertEqual([found["id"] for found in overview["moved"]], ["open"])
        self.assertEqual(overview["stalled"], [])  # its missing updatedAt would count as stalled if it were seen
        self.assertEqual(sorted(self.hub.call("GET", "/api/cards/mine", token=alice)[1]["cards"]), ["open", "secret"])

    def test_visibility_switch_hides_cards_until_put_again(self):
        self.serve()
        _, roy = self.hub.member("Roy", "admin")
        _, alice = self.hub.member("Alice")
        self.put(alice, shared("one"), shared("two"))
        self.assertEqual(self.listed(roy, "alice"), ["one", "two"])
        status, answer = self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.assertEqual((status, answer["team"]["visibility"]), (200, "private"))
        switched = json.loads((self.hub.data / "team.json").read_text())["visibilityAt"]
        self.assertEqual(self.listed(roy, "alice"), [])
        self.put(alice, shared("one", sharedUnder="private"))
        self.assertEqual(self.listed(roy, "alice"), ["one"])
        self.assertEqual(self.hub.call("GET", "/api/members", token=alice)[1]["team"]["visibility"], "private")
        # Setting the same visibility again changes nothing: a new time would hide cards no board puts again.
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.assertEqual(json.loads((self.hub.data / "team.json").read_text())["visibilityAt"], switched)
        self.assertEqual(self.listed(roy, "alice"), ["one"])

    def test_a_switch_there_and_back_is_healed_by_a_reconcile(self):
        """A board that missed a switch to private and back holds an unchanged hash: GET /api/cards/mine lists the
        card with no hash, so the board puts it again, and that put makes it visible."""
        self.serve()
        _, roy = self.hub.member("Roy", "admin")
        _, alice = self.hub.member("Alice")
        self.put(alice, shared("one"))
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.hub.call("POST", "/api/team", {"visibility": "public"}, token=roy)
        self.assertEqual(self.listed(roy, "alice"), [])
        self.assertEqual(self.hub.call("GET", "/api/cards/mine", token=alice)[1]["cards"], {"one": None})
        self.put(alice, shared("one"))
        self.assertEqual(self.listed(roy, "alice"), ["one"])
        self.assertIsNotNone(self.hub.call("GET", "/api/cards/mine", token=alice)[1]["cards"]["one"])

    def test_restart_serves_cards_marked_not_reconciled(self):
        server = self.serve()
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        self.put(alice, shared("one"))
        self.restart(server)

        def reconciled():
            return [card["reconciled"] for card in self.hub.call("GET", "/api/cards?member=alice", token=bob)[1]["cards"]]
        self.assertEqual((self.listed(bob, "alice"), reconciled()), (["one"], [False]))
        self.assertEqual(self.hub.call("GET", "/api/card?member=alice&id=one", token=bob)[0], 200)
        self.assertEqual(list(self.hub.call("GET", "/api/cards/mine", token=alice)[1]["cards"]), ["one"])
        status, answer = self.put(alice, reconciled=False)
        self.assertEqual((status, answer["reconciled"]), (200, False))
        self.assertEqual(self.put(alice)[1]["reconciled"], True)
        self.assertEqual((self.listed(bob, "alice"), reconciled()), (["one"], [True]))

    def test_effective_at(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        now = datetime.now(timezone.utc)

        def effective(card_id):
            return self.hub.call("GET", "/api/card?member=alice&id=" + card_id, token=alice)[1]["effectiveAt"]
        earlier = iso(now - timedelta(hours=2))
        self.put(alice, shared("past", updatedAt=earlier))
        self.assertEqual(effective("past"), earlier)
        self.put(alice, shared("past", updatedAt=earlier, sharedUnder="public", news="re-put, same time"))
        self.assertEqual(effective("past"), earlier)
        # A future updatedAt is clamped to the time the hub got it, once.
        later = iso(now + timedelta(days=1))
        self.put(alice, shared("future", updatedAt=later))
        clamped = effective("future")
        self.assertLessEqual(river_hub.parse_time(clamped), datetime.now(timezone.utc))
        self.assertGreaterEqual(river_hub.parse_time(clamped), now - timedelta(seconds=1))
        time.sleep(1.1)
        self.put(alice, shared("future", updatedAt=later, news="edited, same updatedAt"))
        self.assertEqual(effective("future"), clamped)
        self.put(alice, shared("future", updatedAt=None))
        self.assertGreater(river_hub.parse_time(effective("future")), river_hub.parse_time(clamped))

    def test_team_event_only_to_streams_with_the_feature(self):
        self.serve()
        _, roy = self.hub.member("Roy", "admin")
        _, bob = self.hub.member("Bob")
        _, cara = self.hub.member("Cara")
        bob_events, _ = self.hub.stream(bob, features="cards")
        cara_events, _ = self.hub.stream(cara)
        self.assertTrue(wait_until(lambda: river_hub.has_features(self.hub.data, "bob"), 5))
        self.assertFalse(river_hub.has_features(self.hub.data, "cara"))
        self.assertNotIn("features", json.loads((self.hub.data / "members" / "bob.json").read_text()))
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.hub.call("POST", "/api/send", {"clientId": "after-switch", "to": ["bob", "cara"], "text": "hi"}, token=roy)
        self.assertTrue(wait_until(lambda: len(bob_events) == 2 and len(cara_events) == 1, 5))
        self.assertEqual([(e["type"], e.get("visibility")) for e in bob_events], [("team", "private"), ("note", None)])
        self.assertEqual([e["type"] for e in cara_events], ["note"])
        # Bob's log holds the event, but a stream opened without the header is not given it on replay.
        plain_events, _ = self.hub.stream(bob, last=0)
        self.assertTrue(wait_until(lambda: plain_events, 5))
        time.sleep(0.2)
        self.assertEqual([e["type"] for e in plain_events], ["note"])

    def test_team_route_is_for_admins(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "private"}, token=alice)[0], 403)
        _, roy = self.hub.member("Roy", "admin")
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "secret"}, token=roy)[0], 400)
        self.assertEqual(json.loads((self.hub.data / "team.json").read_text())["visibility"], "public")

    def test_leave_remove_and_start_delete_cards(self):
        server = self.serve()
        _, roy = self.hub.member("Roy", "admin")
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        self.put(alice, shared("one"))
        self.put(bob, shared("two"))
        folder = self.hub.data / "cards"
        self.assertEqual(self.hub.call("POST", "/api/leave", {}, token=bob)[0], 200)
        self.assertFalse((folder / "bob").exists())
        self.assertEqual(self.hub.call("POST", "/api/remove", {"member": "alice"}, token=roy)[0], 200)
        self.assertFalse((folder / "alice").exists())
        self.assertEqual((server.hub.cards, server.hub.reconciled), ({}, set()))
        # At start, the cards of anyone not on the team go.
        (folder / "ghost").mkdir()
        (folder / "ghost" / "x.json").write_text("{}")
        self.restart(server)
        self.assertFalse((folder / "ghost").exists())

    def test_overview(self):
        self.serve(MOVED_MAX=2)
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        now = datetime.now(timezone.utc)
        ago = lambda **delta: iso(now - timedelta(**delta))  # noqa: E731
        self.put(alice, shared("new1", updatedAt=ago(minutes=30), news="first"), shared("new2", updatedAt=ago(minutes=10)),
                 shared("new3", updatedAt=ago(minutes=20)),
                 shared("run2d", updatedAt=ago(days=2)), shared("run1h", state="running", updatedAt=ago(hours=1, minutes=5)),
                 shared("blk2d", state="blocked", updatedAt=ago(days=2)), shared("blk4d", state="blocked", updatedAt=ago(days=4)),
                 shared("park4d", state="parked", updatedAt=ago(days=4, hours=1)), shared("rec4d", state="parked", recurring=True, updatedAt=ago(days=4)),
                 shared("timeless", updatedAt=None, state="running"),
                 shared("decided", state="done", updatedAt=ago(days=5), decisions=[{"title": "Kafka size", "choice": "4 MB", "at": ago(minutes=5)},
                                                                                    {"title": "Old", "choice": "x", "at": ago(days=5)}]))
        status, overview = self.hub.call("GET", "/api/overview?since=" + ago(hours=1), token=bob)
        self.assertEqual(status, 200, overview)
        self.assertEqual([found["id"] for found in overview["moved"]], ["timeless", "new2"])  # timeless: put now, no time of its own
        self.assertEqual(overview["movedMore"], 2)
        self.assertEqual([(found["id"], found["memberName"]) for found in overview["stalled"]],
                         [("timeless", "Alice"), ("park4d", "Alice"), ("blk4d", "Alice"), ("run2d", "Alice")])
        self.assertIsNone(overview["stalled"][0]["quietSeconds"])
        self.assertEqual([(d["id"], d["title"], d["choice"]) for d in overview["decisions"]], [("decided", "Kafka size", "4 MB")])
        self.assertEqual(overview["unreadable"], 0)
        self.assertEqual(self.hub.call("GET", "/api/overview?since=yesterday", token=bob)[0], 400)
        self.assertEqual(self.hub.call("GET", "/api/overview", token=bob)[0], 400)

    def test_overview_caps_stalled_and_decisions_and_clamps_a_decision_time(self):
        self.serve(OVERVIEW_LIST_MAX=1)
        _, alice = self.hub.member("Alice")
        now = datetime.now(timezone.utc)
        self.put(alice, shared("s1", state="blocked", updatedAt=iso(now - timedelta(days=4))), shared("s2", state="blocked", updatedAt=iso(now - timedelta(days=5))),
                 shared("d1", decisions=[{"title": "Ahead", "choice": "x", "at": iso(now + timedelta(days=30))},
                                         {"title": "Now", "choice": "y", "at": iso(now - timedelta(minutes=1))}]))
        status, overview = self.hub.call("GET", "/api/overview?since=" + iso(now - timedelta(hours=1)), token=alice)
        self.assertEqual(status, 200, overview)
        self.assertEqual((len(overview["stalled"]), overview["stalledMore"]), (1, 1))
        self.assertEqual((len(overview["decisions"]), overview["decisionsMore"]), (1, 1))
        received = json.loads((self.hub.data / "cards" / "alice" / "d1.json").read_text())["receivedAt"]
        self.assertEqual((overview["decisions"][0]["title"], overview["decisions"][0]["at"]), ("Ahead", received))

    def test_a_removal_is_never_undone_by_noting_features(self):
        server = self.serve()
        _, alice = self.hub.member("Alice")
        member_file = self.hub.data / "members" / "alice.json"
        saved = member_file.read_text()
        river_hub.remove_member(self.hub.data, "alice")  # as the remove command does, from another process
        server.hub.note_features("alice", ["cards"])
        self.assertFalse(member_file.exists())
        member_file.write_text(saved)  # a member file brought back by any race still does not authenticate
        self.assertEqual(self.hub.call("GET", "/api/members", token=alice)[0], 401)

    def test_overview_skips_a_card_it_cannot_read(self):
        server = self.serve()
        _, alice = self.hub.member("Alice")
        self.put(alice, shared("good"))
        bad = shared("bad", decisions=[{"title": "Broken", "choice": "x", "at": 5}])
        river_hub.write_json(self.hub.data / "cards" / "alice" / "bad.json", {"card": bad, "hash": "x", "receivedAt": iso(datetime.now(timezone.utc)), "effectiveAt": iso(datetime.now(timezone.utc))})
        self.restart(server)
        self.put(alice)
        status, overview = self.hub.call("GET", "/api/overview?since=" + iso(datetime.now(timezone.utc) - timedelta(hours=1)), token=alice)
        self.assertEqual((status, overview["unreadable"], [found["id"] for found in overview["moved"]]), (200, 1, ["good"]))

    def test_stalled_limits_match_the_digest(self):
        import board_digest
        self.assertEqual(timedelta(seconds=river_hub.STALLED_RUNNING_SECONDS), board_digest.STALLED_RUNNING)
        self.assertEqual(timedelta(seconds=river_hub.STALLED_WAITING_SECONDS), board_digest.STALLED_WAITING)

    def test_canonical_matches_the_board(self):
        import board_share
        form = shared("W20.3", title="Team boards: שלום, café, naïve 🚀", blocks=[{"t": "list", "v": ["ñ", "日本", "👩‍💻"]}])
        self.assertEqual(river_hub.canonical(form), board_share.canonical(form))
        self.assertEqual(hashlib.sha256(river_hub.canonical(form)).hexdigest(), board_share.form_hash(form))
        self.serve()
        _, alice = self.hub.member("Alice")
        self.assertEqual(self.put(alice, form)[1]["hashes"]["W20.3"], board_share.form_hash(form))

    def test_note_about_a_card(self):
        self.serve()
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        self.put(alice, shared("w12", label="W12", title="Collector batch limit"), shared("hidden", private=True))
        body = {"clientId": "about-note-1", "to": ["alice"], "text": "Can I help?", "about": {"member": "alice", "card": "w12", "label": "forged"}}
        self.assertEqual(self.hub.call("POST", "/api/send", body, token=bob)[0], 200)
        events, _ = self.hub.stream(alice)
        self.assertTrue(wait_until(lambda: events, 5))
        about = {"member": "alice", "memberName": "Alice", "card": "w12", "label": "W12", "title": "Collector batch limit"}
        self.assertEqual(events[0]["note"]["about"], about)
        self.assertEqual(json.loads((self.hub.data / "notes" / "about-note-1.json").read_text())["about"], about)
        status, answer = self.hub.call("POST", "/api/send", dict(body, clientId="about-note-2", about={"member": "alice", "card": "hidden"}), token=bob)
        self.assertEqual((status, answer["error"]), (409, "that card is not shared"))

    def test_roster_counts_visible_cards(self):
        server = self.serve()
        _, alice = self.hub.member("Alice")
        _, bob = self.hub.member("Bob")
        self.put(alice, shared("one", asks=2), shared("two", asks=1), shared("private", private=True, asks=5))
        roster = {m["id"]: m for m in self.hub.call("GET", "/api/members", token=bob)[1]["members"]}
        self.assertEqual((roster["alice"]["cards"], roster["alice"]["asks"]), (2, 3))
        self.assertIsNotNone(roster["alice"]["changedAt"])
        self.assertEqual((roster["bob"]["cards"], roster["bob"]["asks"], roster["bob"]["changedAt"]), (0, 0, None))
        self.assertEqual(roster["alice"]["reconciled"], True)
        self.restart(server)
        roster = {m["id"]: m for m in self.hub.call("GET", "/api/members", token=bob)[1]["members"]}
        # Served as the hub held them, before alice's board reconciles again.
        self.assertEqual((roster["alice"]["cards"], roster["alice"]["changedAt"], roster["alice"]["reconciled"]), (2, None, False))


if __name__ == "__main__":
    unittest.main()
