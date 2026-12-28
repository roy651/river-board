"""One board on two teams, with real servers: Alice's, on Platform with Blake and on Web shop with Cara, and a stand-in in front of the hub that keeps what goes to it. For test_several_teams_0600.py."""

import json
import re
import socket
import threading
import time
from pathlib import Path
from unittest import mock

import test_hub
import test_notes_clear_0550
import test_team
from test_team_knowledge_0590 import KnowledgeCase

PRESSES = Path(__file__).resolve().parent / "several_teams_server.py"


class Relay:
    """Stands in front of a hub. It passes every request on, and keeps each with its body, also one that the hub refuses: {method, path, team, token, body}, with the id of the team in the token or the link.
    `hold`: a request for which it is true waits until it is not. `lose`: the hub gets it, and its answer is lost. `away`: nothing gets through."""

    def __init__(self, port):
        self.port_of_hub, self.requests, self.lock = port, [], threading.Lock()
        self.hold = self.lose = lambda request: False
        self.away, self.open = False, set()
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                board, _ = self.server.accept()
            except OSError:
                return
            if self.away:
                board.close()
                continue
            threading.Thread(target=self.serve, args=(board,), daemon=True).start()

    def serve(self, board):
        try:
            hub = socket.create_connection(("127.0.0.1", self.port_of_hub), timeout=10)
        except OSError:
            board.close()
            return
        hub.settimeout(None)
        lost = threading.Event()
        with self.lock:
            self.open |= {board, hub}
        threading.Thread(target=self.answers, args=(hub, board, lost), daemon=True).start()
        try:
            reader = board.makefile("rb")
            while True:
                head = b""
                while not head.endswith(b"\r\n\r\n"):
                    line = reader.readline()
                    if not line:
                        return
                    head += line
                text = head.decode("latin-1")
                length = re.search(r"(?i)\r\ncontent-length: *(\d+)", text)
                body = reader.read(int(length.group(1))) if length else b""
                request = self.kept(text, body)
                while self.hold(request):
                    time.sleep(0.02)
                if self.lose(request):
                    lost.set()
                hub.sendall(head + body)
        except (OSError, ValueError):
            pass
        finally:
            self.shut(board, hub)

    def answers(self, hub, board, lost):
        try:
            while True:
                data = hub.recv(65536)
                if not data or lost.is_set():
                    return
                board.sendall(data)
        except OSError:
            pass
        finally:
            self.shut(board, hub)

    def shut(self, *sockets):
        for one in sockets:
            try:
                one.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            one.close()
        with self.lock:
            self.open -= set(sockets)

    def kept(self, head, body):
        method, path = head.split(" ")[:2]
        token = re.search(r"(?i)\r\nx-river-token: *(\S+)", head)
        named = token.group(1) if token else path if path.startswith("/join/") else ""
        request = {"method": method, "path": path, "team": named.rpartition(".")[2], "token": token.group(1) if token else "", "body": body.decode("utf-8", "replace")}
        with self.lock:
            self.requests.append(request)
        return request

    def goes_away(self):
        self.away = True
        with self.lock:
            there = list(self.open)
        self.shut(*there)

    def sent(self, team, token=None):
        """All that went to this team, or that this member sent there."""
        with self.lock:
            return [request for request in self.requests if request["team"] == team and token in (None, request["token"])]


class HubBehindRelay(test_hub.HubFixture):
    """A hub whose links lead to the stand-in. The test itself talks to the hub."""

    def start(self):
        super().start()
        self.relay = Relay(self.port)
        self.test.addCleanup(self.relay.server.close)
        return self

    def invite(self, name, role="member", days=7):
        return super().invite(name, "admin" if name == "Alice" else role, days).replace(":" + str(self.port) + "/", ":" + str(self.relay.port) + "/")


class TwoTeams(KnowledgeCase):
    """Alice's board is on Platform, the hub's first team, with Blake, and on Web shop with Cara and with Blake S., whose id is Blake's on Platform. `ONE_HUB`: both on one server, else each on its own."""

    ONE_HUB = True

    def setUp(self):
        for where, name, by in ((test_team, "SERVER", PRESSES), (test_notes_clear_0550, "HubFixture", HubBehindRelay)):
            patched = mock.patch.object(where, name, by)
            patched.start()
            self.addCleanup(patched.stop)
        super().setUp()
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "all"})
        self.ok(self.blake, "POST", "/api/team/share", {"answer": "all"})
        self.until(lambda: self.alice.call("GET", "/api/team")[1].get("server") is not None)
        self.ok(self.alice, "POST", "/api/team/rename", {"name": "Platform"})
        self.platform = self.key(self.alice)
        self.cara = test_notes_clear_0550.Board(self, "Cara").start()
        if self.ONE_HUB:
            self.shop_hub = self.hub
            link = self.ok(self.alice, "POST", "/api/team/pass", {})["link"]
            self.ok(self.cara, "POST", "/api/team/open", {"link": link, "team": "Web shop", "name": "Cara", "timeZone": "Europe/Oslo"})
        else:
            self.shop_hub = HubBehindRelay(self).start()
            self.ok(self.cara, "POST", "/api/team/join", {"link": self.shop_hub.invite("Cara", "admin")})
        self.until(lambda: self.cara.team_state() == "connected")
        self.shop = self.key(self.cara)
        self.shop_team = self.token(self.cara).rpartition(".")[2]
        self.ok(self.cara, "POST", "/api/team/share", {"answer": "all"})
        self.other_blake = self.shop_hub.call("POST", "/join/" + self.invited("Blake").rsplit("/", 1)[1], {})[1]
        self.assertEqual(self.other_blake["member"]["id"], "blake")
        row = self.shop_hub.root / "teams" / self.shop_team / "members" / "blake.json"
        row.write_text(json.dumps(dict(json.loads(row.read_text()), name="Blake S.")))

    def invited(self, name):
        return self.ok(self.cara, "POST", "/api/team/invite", {"name": name})["link"]

    BOARDS = {"p": "Pipelines", "s": "Shop front", "n": "My notes"}

    def beside(self):
        """Alice's board joins Web shop too. Her boards: p, which Platform sees, s, which Web shop sees, n of nobody, and her session's own, which Platform sees."""
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [
            {"id": area, "name": name, "session": "home"} for area, name in self.BOARDS.items()]}}], "page": True})
        self.ok(self.alice, "POST", "/test/beside", {"link": self.invited("Alice")})
        self.until(lambda: [team["state"] for team in self.teams()] == ["connected", "connected"])
        self.until(lambda: [one["name"] for one in self.ok(self.alice, "GET", "/api/team?inTeam=" + self.shop)["members"] or []] == ["Alice", "Blake S.", "Cara"])
        self.sees("a:n", "")
        self.sees("a:s", self.shop)

    def ask_board(self, member, act, status=200, origin=True, **body):
        """On Alice's board every press names its team: Platform, unless said otherwise."""
        return super().ask_board(member, act, status, origin, **(dict({"inTeam": self.platform}, **body) if self.names_team(member) else body))

    def team(self, member, action, status=200, **body):
        return super().team(member, action, status, **(dict({"inTeam": self.platform}, **body) if self.names_team(member) else body))

    def names_team(self, member):
        return hasattr(self, "platform") and member is self.alice

    def teams(self):
        return self.ok(self.alice, "GET", "/api/team")["teams"]

    def sees(self, board, key, **more):
        """From now on this team sees this board of Alice's, or nobody."""
        return self.ok(self.alice, "POST", "/test/set", dict({"board": board, "key": key}, **more))

    def seen(self):
        return self.ok(self.alice, "POST", "/test/seen", {})

    def ok(self, member, method, path, body=None):
        status, answer = member.call(method, path, body)
        self.assertEqual(status, 200, (path, answer))
        return answer

    @staticmethod
    def key(member):
        return member.call("GET", "/api/ping")[1]["team"]["key"]

    @staticmethod
    def token(member, folder=None):
        return json.loads(((folder or member.board_dir) / "team.json").read_text())["token"]

    def folder(self, key):
        """Where Alice's board keeps the files of this team."""
        return self.alice.board_dir / "teams" / key

    def hub_has(self, key, card_id=None):
        """What this team's hub holds of Alice's cards, as it hands them to a colleague."""
        hub, member = (self.hub, self.blake) if key == self.platform else (self.shop_hub, self.cara)
        token = self.token(member)
        if card_id is None:
            return sorted(card["id"] for card in hub.call("GET", "/api/cards?member=alice", token=token)[1]["cards"])
        status, answer = hub.call("GET", "/api/card?member=alice&id=" + card_id, token=token)
        return answer["card"] if status == 200 else None
