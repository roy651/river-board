"""Tests for the team hub alone (river_hub.py), on loopback. Standard library only.

Run from the plugin folder:
  python3 -m unittest tests.test_hub
"""

import http.client
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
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


class HubFixture:
    """One hub in a temporary data folder, and helpers to talk to it."""

    def __init__(self, test):
        self.test = test
        self.data = Path(tempfile.mkdtemp(prefix="hub-test-"))
        self.process = None

    def start(self):
        self.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.data), "--port", "0", "--host", "127.0.0.1"],
                                        stdout=subprocess.DEVNULL)
        self.test.addCleanup(self.stop)

        def served():
            try:
                return json.loads((self.data / "hub.json").read_text())["pid"] == self.process.pid
            except (OSError, ValueError, KeyError):
                return False
        self.test.assertTrue(wait_until(served, 5), "the hub wrote no hub.json")
        self.port = json.loads((self.data / "hub.json").read_text())["port"]
        return self

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()

    def restart(self, stderr=None):
        """Stops the hub and serves the same data folder on the same port again."""
        self.stop()
        self.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.data), "--port", str(self.port), "--host", "127.0.0.1"],
                                        stdout=subprocess.DEVNULL, stderr=stderr)
        self.test.assertTrue(wait_until(lambda: self.answers(), 10), "the hub did not come back")

    def answers(self):
        try:
            return self.call("GET", "/api/hello")[0] == 200
        except OSError:
            return False

    def command(self, *args):
        return subprocess.run([sys.executable, str(HUB), *args, "--data", str(self.data)], capture_output=True, text=True, timeout=20)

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

    def stream(self, token, last=None):
        """The member's event stream read on a thread: (events, socket). Shut the socket down to end it."""
        connection = socket.create_connection(("127.0.0.1", self.port), timeout=30)
        head = "GET /events HTTP/1.1\r\nHost: 127.0.0.1\r\nX-River-Token: " + token + "\r\n" + ("Last-Event-ID: " + str(last) + "\r\n" if last is not None else "") + "\r\n"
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
        self.assertRegex(link, r"^http://127\.0\.0\.1:\d+/join/[\w-]+$")
        status, answer = self.hub.join(link, timeZone="Asia/Jerusalem")
        self.assertEqual(status, 200)
        self.assertEqual(answer["member"], {"id": "avery", "name": "Avery", "role": "member"})
        self.assertEqual(self.hub.call("POST", urlparse(link).path, {})[0], 410)
        self.assertEqual(self.hub.call("POST", "/join/not-a-real-invite", {})[0], 404)
        # The files keep hashes only: neither token is written anywhere in the data folder.
        written = "".join(path.read_text() for path in self.hub.data.rglob("*.json"))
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
        self.assertEqual(events[-1]["statuses"]["dan"], {"taken": True, "answered": True, "done": True, "answer": "Done it"})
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
        errors = self.hub.data.parent / (self.hub.data.name + "-stderr.txt")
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
        data = Path(tempfile.mkdtemp(prefix="hub-test-"))
        server = river_hub.HubServer(("127.0.0.1", 0), river_hub.Handler)
        server.data, server.hub = data, river_hub.Hub(data)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.hub = HubFixture(self)
        self.hub.data, self.hub.port = data, server.server_port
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
        self.assertRegex(made["link"], r"^https://hub\.example:8443/join/[\w-]+$")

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


if __name__ == "__main__":
    unittest.main()
