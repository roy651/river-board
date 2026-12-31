"""Tests for several teams on one server (river_hub.py): no team ever sees another, the move of an older data folder, and
opening, listing and closing teams. On loopback, standard library only.

Run from the plugin folder:
  python3 -m unittest tests.test_hub_teams

fixtures/hub_0450 is a data folder the hub of 0.45.0 wrote: Alice (admin), Dan and Mia (manager), and Erik, removed. The
hashes of their tokens and invites were then changed to those of `made_up` below, so that a test can name them.
"""

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import signal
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_hub  # noqa: E402
from test_hub import HUB, HubFixture, river_hub, shared, wait_until  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hub_0450"
REFERENCE = HUB.parent.parent.parent / "docs" / "reference.md"
KEEP_ALL = {"RIVER_HUB_EVENT_DAYS": "100000", "RIVER_HUB_CHANGE_DAYS": "100000"}  # the fixture's lines grow old


def made_up(name, what="token"):
    """A token or an invite of the fixture. It is put together from parts, since secret scanners report one written in one piece."""
    return "-".join([name, what, "of", "0450"])


def tree(folder, leave_out=()):
    """{relative path: hash of the bytes} of every file under a folder."""
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.rglob("*"))
            if path.is_file() and path.relative_to(folder).parts[0] not in leave_out}


class ServerTest(unittest.TestCase):
    serve = test_hub.InProcessHubTest.serve

    def call(self, method, path, body=None, token=None):
        return self.hub.call(method, path, body, token=token)

    def ok(self, method, path, body=None, token=None):
        status, answer = self.call(method, path, body, token)
        self.assertEqual(status, 200, (method, path, answer))
        return answer

    def pass_token(self, owner):
        return urlparse(self.ok("POST", "/api/passes", {}, owner)["link"]).path[len("/join/"):-len(".open")]

    def new_team(self, owner, team, name):
        """(team id, first member's token) of a team opened with a pass."""
        answer = self.ok("POST", "/api/teams", {"pass": self.pass_token(owner), "team": team, "name": name})
        return answer["token"].split(".")[1], answer["token"]

    def person(self, admin, name, role="member"):
        """The token of a person who joins the admin's team."""
        link = self.ok("POST", "/api/invites", {"name": name, "role": role}, admin)["link"]
        return self.ok("POST", urlparse(link).path, {})["token"]


# One line per route of river_hub.ROUTES: the requests that name the other team's people, cards, notes and links. In them
# {other} is "one" or "two", the team that is asked about by a member of the other; {invite} and {pass} its links' secrets, {invite_id} the id of the first.
MATRIX = {
    ("GET", "/api/hello"): [("/api/hello", None)],
    ("GET", "/join/"): [("/join/{invite}.{mine}", None), ("/join/{invite}", None), ("/join/{invite}.open", None)],
    ("POST", "/join/"): [("/join/{invite}.{mine}", {}), ("/join/{invite}", {}), ("/join/{invite}.open", {})],
    ("GET", "/api/me"): [("/api/me", None)],
    ("GET", "/api/members"): [("/api/members", None)],
    ("GET", "/api/cards"): [("/api/cards?member=alice", None), ("/api/cards?member=only-{other}", None)],
    ("GET", "/api/cards/mine"): [("/api/cards/mine", None)],
    ("GET", "/api/card"): [("/api/card?member=alice&id=card-{other}", None), ("/api/card?member=only-{other}&id=card-{other}", None)],
    ("GET", "/api/overview"): [("/api/overview?since=2020-01-01T00:00:00Z", None)],
    ("GET", "/api/insights"): [("/api/insights?weeks=26", None)],
    ("GET", "/api/tracks"): [("/api/tracks", None)],
    ("GET", "/events"): [("/events", None)],
    ("POST", "/api/presence"): [("/api/presence", {"page": True})],
    ("POST", "/api/send"): [("/api/send", {"clientId": "cross-send-1", "to": ["only-{other}"], "text": "hi"}),
                            ("/api/send", {"clientId": "cross-send-2", "to": "all", "text": "hi", "about": {"member": "alice", "card": "card-{other}"}}),
                            ("/api/send", {"clientId": "cross-send-3", "to": ["dan"], "text": "hi", "answers": "note-{other}-1"})],
    ("POST", "/api/reply"): [("/api/reply", {"clientId": "cross-reply-1", "noteId": "note-{other}-1", "text": "hi", "all": True})],
    ("POST", "/api/take"): [("/api/take", {"clientId": "cross-take-1", "noteId": "note-{other}-1"})],
    ("POST", "/api/done"): [("/api/done", {"clientId": "cross-done-1", "noteId": "note-{other}-1", "text": "hi"})],
    ("POST", "/api/cards"): [("/api/cards", {"member": "only-{other}", "drop": ["card-{other}"]}), ("/api/cards", {"drop": ["card-{other}"], "reconciled": True})],
    ("POST", "/api/track"): [("/api/track", {"member": "alice", "card": "card-{other}", "target": "t", "filter": {"kind": "any"}}),
                             ("/api/track", {"member": "only-{other}", "card": "card-{other}", "target": "t", "filter": {"kind": "any"}})],
    ("POST", "/api/untrack"): [("/api/untrack", {"member": "alice", "card": "card-{other}", "target": "follow"})],
    ("GET", "/api/invites"): [("/api/invites", None)],
    ("POST", "/api/invites"): [("/api/invites", {"name": "New"})],
    ("POST", "/api/invites/remove"): [("/api/invites/remove", {"id": "{invite_id}"})],
    ("POST", "/api/invites/renew"): [("/api/invites/renew", {"id": "{invite_id}"})],
    ("POST", "/api/remove"): [("/api/remove", {"member": "only-{other}"})],
    ("POST", "/api/close"): [("/api/close", {"team": "{other_id}", "name": "Name of {other}"})],
    ("POST", "/api/role"): [("/api/role", {"member": "only-{other}", "admin": True})],
    ("POST", "/api/team"): [("/api/team", {"areas": ["Mine"], "visibility": "private", "name": "Mine"})],
    ("GET", "/api/teams"): [("/api/teams", None)],
    ("POST", "/api/teams"): [("/api/teams", {"pass": "{pass}", "team": "X", "name": "X"})],
    ("POST", "/api/teams/close"): [("/api/teams/close", {"team": "{other_id}", "name": "Name of {other}"})],
    ("GET", "/api/passes"): [("/api/passes", None)],
    ("POST", "/api/passes"): [("/api/passes", {})],
    ("POST", "/api/passes/remove"): [("/api/passes/remove", {"id": "{invite_id}"})],
    ("POST", "/api/passes/renew"): [("/api/passes/renew", {"id": "{invite_id}"})],
    ("GET", "/api/shared"): [("/api/shared", None)],
    ("GET", "/api/shared/card"): [("/api/shared/card?id=shared-{other}-1&from=1&version=1", None)],
    ("POST", "/api/shared/create"): [("/api/shared/create", {"clientId": "cross-create-1", "kind": "discussion", "title": "hi", "blocks": []})],
    ("POST", "/api/shared/line"): [("/api/shared/line", {"clientId": "cross-line-1", "card": "shared-{other}-1", "text": "hi", "names": ["only-{other}"]})],
    ("POST", "/api/shared/withdraw"): [("/api/shared/withdraw", {"clientId": "cross-withdraw-1", "card": "shared-{other}-1", "line": 1})],
    ("POST", "/api/shared/summary"): [("/api/shared/summary", {"clientId": "cross-summary-1", "card": "shared-{other}-1", "version": 1, "blocks": []})],
    ("POST", "/api/shared/suggest"): [("/api/shared/suggest", {"clientId": "cross-suggest-1", "card": "shared-{other}-1", "version": 1, "blocks": []})],
    ("POST", "/api/shared/accept"): [("/api/shared/accept", {"clientId": "cross-accept-1", "card": "shared-{other}-1", "version": 1, "suggestion": "suggest-{other}-1"})],
    ("POST", "/api/shared/follow"): [("/api/shared/follow", {"clientId": "cross-follow-01", "card": "shared-{other}-1", "on": True})],
    ("POST", "/api/shared/decline"): [("/api/shared/decline", {"clientId": "cross-decline-1", "card": "shared-{other}-1", "suggestion": "suggest-{other}-1"})],
    ("POST", "/api/shared/state"): [("/api/shared/state", {"clientId": "cross-state-1", "card": "shared-{other}-1", "state": "closed", "outcome": "hi"})],
    ("POST", "/api/shared/take"): [("/api/shared/take", {"clientId": "cross-taking-1", "card": "shared-{other}-1"})],
    ("POST", "/api/shared/giveback"): [("/api/shared/giveback", {"clientId": "cross-giveback-1", "card": "shared-{other}-1"})],
    ("POST", "/api/shared/done"): [("/api/shared/done", {"clientId": "cross-finish-1", "card": "shared-{other}-1"})],
    ("POST", "/api/shared/link"): [("/api/shared/link", {"clientId": "cross-link-1", "card": "shared-{other}-1", "link": "link-{other}-1", "state": "idle", "private": True})],
    ("POST", "/api/shared/erase"): [("/api/shared/erase", {"clientId": "cross-erase-1", "card": "shared-{other}-1", "version": 1})],
    ("POST", "/api/shared/unlink"): [("/api/shared/unlink", {"clientId": "cross-unlink-1", "card": "shared-{other}-1", "link": "link-{other}-1"})],
    ("POST", "/api/shared/delete"): [("/api/shared/delete", {"clientId": "cross-delete-1", "card": "shared-{other}-1"})],
    ("POST", "/api/shared/owner"): [("/api/shared/owner", {"clientId": "cross-owner-1", "card": "shared-{other}-1", "to": "alice"})],
    ("POST", "/api/teamoverview/allow"): [("/api/teamoverview/allow", {"on": True, "member": "only-{other}"})],
    ("POST", "/api/teamoverview/take"): [("/api/teamoverview/take", {"key": "0" * 32})],
    ("POST", "/api/teamoverview/stop"): [("/api/teamoverview/stop", {"key": "0" * 32, "why": "stopped"})],
    ("POST", "/api/teamoverview/save"): [("/api/teamoverview/save", {"key": "0" * 32, "lines": [{"text": "hi", "cards": ["c1"]}]})],
    ("POST", "/api/teamoverview/remove"): [("/api/teamoverview/remove", {"day": "2027-01-08"})],
    ("POST", "/api/teamoverview/settings"): [("/api/teamoverview/settings", {"at": "08:00"})],
    ("POST", "/api/ended"): [("/api/ended", {"clientId": "cross-ended-1", "noteId": "note-{other}-1"})],
    ("POST", "/api/leave"): [("/api/leave", {})],
}


class ApartTest(ServerTest):
    """Two teams on one server, whose people have the same ids: Alice, an admin, and Dan. Every text of a team holds the
    team's word, so an answer that shows anything of the other team holds the other's word."""

    WORD = {"one": "ONE-WORD", "two": "TWO-WORD"}

    def setUp(self):
        self.server = self.serve(FAILED_MAX=10000)
        _, owner = self.hub.member("Olga", "admin")  # owns the server, on team one
        two, alice_two = self.new_team(owner, "Name of two", "Alice")
        self.owner = owner
        self.ids = {"one": "first", "two": two}
        self.tokens = {"one": {"alice": self.hub.member("Alice", "admin")[1]}, "two": {"alice": alice_two}}
        self.ok("POST", "/api/team", {"name": "Name of one"}, owner)
        self.invites, self.invite_ids, self.passes = {}, {}, self.pass_token(owner)
        for team, tokens in self.tokens.items():
            word, admin = self.WORD[team], tokens["alice"]
            self.ok("POST", "/api/role", {"member": "alice", "manager": True}, admin)
            tokens["dan"] = self.person(admin, "Dan")
            tokens["only"] = self.person(admin, "Only " + team)
            made = self.ok("POST", "/api/invites", {"name": word}, admin)
            self.invites[team], self.invite_ids[team] = urlparse(made["link"]).path[len("/join/"):].split(".")[0], made["invite"]["id"]
            self.ok("POST", "/api/team", {"areas": [word]}, admin)
            card = shared("card-" + team, title=word, news=word, state="blocked", blocked="Waiting on Dan, " + word, area=word,
                          decisions=[{"title": word, "choice": word, "at": "2026-12-01T10:00:00Z"}], blocks=[{"t": "p", "v": word}])
            for who in ("alice", "only"):
                self.ok("POST", "/api/cards", {"put": [{"id": card["id"], "card": card}], "reconciled": True}, tokens[who])
            self.ok("POST", "/api/send", {"clientId": "note-" + team + "-1", "to": ["dan"], "text": word}, admin)
            self.ok("POST", "/api/track", {"member": "alice", "card": card["id"], "target": "follow", "filter": {"kind": "any"}}, tokens["dan"])

    def filled(self, value, mine, other):
        """A request of the matrix, with the names of the other team in it."""
        words = {"{mine}": self.ids[mine], "{other_id}": self.ids[other], "{other}": other, "{invite}": self.invites[other], "{invite_id}": self.invite_ids[other], "{pass}": self.passes}
        if isinstance(value, dict):
            return {key: self.filled(item, mine, other) for key, item in value.items()}
        if isinstance(value, list):
            return [self.filled(item, mine, other) for item in value]
        for word, text in words.items():
            value = value.replace(word, text) if isinstance(value, str) else value
        return value

    def answer(self, method, path, body, token):
        """(status, all the text of the answer); of a stream, what comes in the first moments."""
        if path == "/events" or method == "GET" and path.startswith("/join/"):  # neither is JSON
            connection = self.hub_raw("GET " + path + " HTTP/1.1\r\nHost: x\r\nX-River-Token: " + token + "\r\nX-River-Features: cards\r\n\r\n")
            return int(connection.split(b" ", 2)[1]), connection.decode()
        status, answer = self.call(method, path, body, token)
        return status, json.dumps(answer)

    def hub_raw(self, request):
        import socket
        connection = socket.create_connection(("127.0.0.1", self.hub.port), timeout=5)
        connection.sendall(request.encode())
        connection.settimeout(0.5)
        received = b""
        with contextlib.suppress(OSError):
            while chunk := connection.recv(65536):
                received += chunk
        connection.close()
        return received

    def test_every_route_is_in_the_matrix(self):
        self.assertEqual(set(MATRIX), set(river_hub.ROUTES), "a new route needs its line in MATRIX")
        served = set(re.findall(r'url\.path == "(/[^"]+)"', HUB.read_text(encoding="utf-8")))
        self.assertEqual(served - {path for _, path in river_hub.ROUTES}, set(), "a route the hub serves is not in ROUTES")

    def test_no_route_shows_or_changes_the_other_team(self):
        """Each route, asked by each member of a team about the other team's people, cards, notes and links."""
        tried = 0
        for mine, other in (("two", "one"), ("one", "two")):
            folder = self.server.teams.hubs[self.ids[other]].data
            before = tree(folder)
            for route, requests in MATRIX.items():
                for who in ("alice", "dan") if route != ("POST", "/api/leave") else ("dan", "alice"):
                    for path, body in requests:
                        path, body = self.filled(path, mine, other), self.filled(body, mine, other)
                        status, text = self.answer(route[0], path, body, self.tokens[mine][who])
                        with self.subTest(route=route, team=mine, who=who, path=path):
                            self.assertNotIn(self.WORD[other], text)
                            self.assertNotIn("Name of " + other, text)
                            self.assertNotIn("Only " + other, text)
                            self.assertLess(status, 500)
                            self.assertEqual(tree(folder), before)
                            tried += 1
        self.assertGreater(tried, 100)

    def test_a_teams_own_member_does_see_its_words(self):
        """The control of the test above: the same words are in the answers to the team's own members."""
        for path in ("/api/cards?member=alice", "/api/card?member=alice&id=card-two", "/api/overview?since=2020-01-01T00:00:00Z", "/api/insights", "/api/members", "/events"):
            self.assertIn(self.WORD["two"], self.answer("GET", path, None, self.tokens["two"]["alice" if path != "/events" else "dan"])[1], path)

    def test_a_token_opens_no_other_team(self):
        """A token with the other team's id before its secret, with no id, or with a made-up one: 401 on every route."""
        folders = {team: self.server.teams.hubs[self.ids[team]].data for team in self.ids}
        before = {team: tree(folder) for team, folder in folders.items()}
        for mine, other in (("two", "one"), ("one", "two")):
            secret = self.tokens[mine]["alice"].split(".")[0]
            for token in (secret + "." + self.ids[other], secret, secret + ".", secret + ".nowhere", secret + ".../teams/" + self.ids[mine], "." + self.ids[mine], secret + ".open", self.ids[mine] + "." + secret):
                for (method, address), requests in MATRIX.items():
                    if river_hub.ROUTES[method, address] == "anyone":
                        continue
                    path, body = requests[0]
                    with self.subTest(token=token.replace(secret, "<secret>"), route=(method, address)):
                        self.assertEqual(self.answer(method, self.filled(path, mine, other), self.filled(body, mine, other), token)[0], 401)
        self.assertEqual({team: tree(folder) for team, folder in folders.items()}, before)

    def test_the_owner_sees_the_teams_and_not_their_cards(self):
        answer = self.ok("GET", "/api/teams", token=self.owner)
        rows = {row["id"]: row for row in answer["teams"]}
        self.assertEqual({row["name"]: row["members"] for row in rows.values()}, {"Name of one": 4, "Name of two": 3})
        self.assertEqual(set(rows["first"]), {"id", "name", "members", "bytes", "lastUse", "owners"})
        self.assertEqual((rows["first"]["owners"], rows[self.ids["two"]]["owners"]), (True, False))
        self.assertGreater(rows[self.ids["two"]]["bytes"], 1000)
        self.assertLess((datetime.now(timezone.utc) - river_hub.parse_time(rows[self.ids["two"]]["lastUse"])).total_seconds(), 60)
        for route in (("GET", "/api/cards?member=only-two"), ("GET", "/api/card?member=only-two&id=card-two")):
            self.assertEqual(self.call(*route, token=self.owner)[0], 404)
        # Another admin of the owner's own team is not the owner.
        for method, path in (("GET", "/api/teams"), ("POST", "/api/passes"), ("POST", "/api/teams"), ("POST", "/api/teams/close")):
            self.assertEqual(self.call(method, path, {} if method == "POST" else None, self.tokens["one"]["alice"])[0], 403, path)

    def test_the_same_id_on_another_team_is_not_the_owner(self):
        self.assertEqual(self.hub.command("owner", "--name", "Alice").returncode, 0)  # of team one
        self.ok("GET", "/api/teams", token=self.tokens["one"]["alice"])
        for method, path in (("GET", "/api/teams"), ("POST", "/api/passes"), ("POST", "/api/teams"), ("POST", "/api/teams/close")):
            self.assertEqual(self.call(method, path, {} if method == "POST" else None, self.tokens["two"]["alice"])[0], 403, path)

    def test_events_stay_in_their_team(self):
        events = {team: self.hub.stream(self.tokens[team]["dan"], last=0, features="cards")[0] for team in self.tokens}
        self.assertTrue(wait_until(lambda: any(event["type"] == "note" for event in events["two"]), 5))
        before = list(events["two"])
        self.ok("POST", "/api/send", {"clientId": "live-note-1", "to": "all", "text": "ONE-WORD live"}, self.tokens["one"]["alice"])
        self.ok("POST", "/api/cards", {"put": [{"id": "card-one", "card": shared("card-one", title="ONE-WORD again")}]}, self.tokens["one"]["alice"])
        self.ok("POST", "/api/team", {"visibility": "private"}, self.tokens["one"]["alice"])
        self.assertTrue(wait_until(lambda: any(event["type"] == "team" for event in events["one"]), 5))
        time.sleep(0.3)
        self.assertIn("ONE-WORD live", json.dumps(events["one"]))
        self.assertEqual(events["two"], before)
        # The same person's page is open on one team only.
        self.ok("POST", "/api/presence", {"page": True}, self.tokens["one"]["dan"])
        self.assertEqual([m["presence"] for m in self.ok("GET", "/api/members", token=self.tokens["one"]["alice"])["members"] if m["id"] == "dan"], ["online"])
        self.assertEqual([m["presence"] for m in self.ok("GET", "/api/members", token=self.tokens["two"]["alice"])["members"] if m["id"] == "dan"], ["idle"])


class OpenAndCloseTest(ServerTest):
    def start(self, **limits):
        self.server = self.serve(**limits)
        self.owner = self.hub.member("Alice", "admin")[1]

    def teams(self):
        return self.server.teams.hubs

    def test_a_pass_opens_one_team_and_only_its_hash_is_kept(self):
        self.start()
        self.server.url = "https://hub.example:8443/"
        made = self.ok("POST", "/api/passes", {}, self.owner)
        self.assertRegex(made["link"], r"^https://hub\.example:8443/join/[\w-]{32}\.open$")
        days = (river_hub.parse_time(made["expiresAt"]) - datetime.now(timezone.utc)).total_seconds() / 86400
        self.assertAlmostEqual(days, 7, places=2)
        token = made["link"].rsplit("/", 1)[1].split(".")[0]
        # Pasted as an invite, into a board from before 0.48.0.
        status, answer = self.call("POST", urlparse(made["link"]).path, {})
        self.assertEqual((status, answer["error"][:33]), (400, "this link opens a new team: paste"))
        body = {"pass": token, "team": "  Platform \n team ", "name": "Mia", "timeZone": "Europe/Oslo"}
        answer = self.ok("POST", "/api/teams", body)
        self.assertEqual((answer["member"], answer["team"]["name"], answer["team"]["visibility"]), ({"id": "mia", "name": "Mia", "role": "admin"}, "Platform team", "public"))
        me = self.ok("GET", "/api/me", token=answer["token"])
        self.assertEqual((me["admin"], me["manager"], me["timeZone"]), (True, False, "Europe/Oslo"))
        self.assertEqual(self.call("POST", "/api/teams", body), (410, {"error": "this link was used already: ask the owner of the server for a new one"}))
        self.assertEqual(self.call("POST", "/api/teams", dict(body, **{"pass": "made-up"}))[0], 404)
        self.assertEqual(self.call("POST", "/api/teams", {"team": "X", "name": "X"})[0], 404)
        self.assertEqual(len(self.teams()), 2)
        written = "".join(path.read_text() for path in self.hub.root.rglob("*") if path.is_file())
        self.assertNotIn(token, written)
        self.assertNotIn(answer["token"].split(".")[0], written)

    def test_an_expired_pass_and_a_refused_name(self):
        self.start()
        token = self.pass_token(self.owner)
        for bad in ({"team": "", "name": "Mia"}, {"team": "T", "name": "  "}, {"team": "x" * 61, "name": "Mia"}, {"team": 5, "name": "Mia"}):
            self.assertEqual(self.call("POST", "/api/teams", dict(bad, **{"pass": token}))[0], 400, bad)
        [path] = (self.hub.root / "passes").glob("*.json")
        record = json.loads(path.read_text())
        self.assertIsNone(record["usedAt"])  # a refusal costs nothing
        path.write_text(json.dumps(dict(record, expiresAt="2026-01-01T00:00:00Z")))
        self.assertEqual(self.call("POST", "/api/teams", {"pass": token, "team": "T", "name": "Mia"})[0], 410)
        self.assertEqual(len(self.teams()), 1)

    def test_a_pass_used_twice_at_the_same_moment_makes_one_team(self):
        self.start()
        token, answers = self.pass_token(self.owner), []
        real = river_hub.Teams.usable_pass

        def slow(teams, wanted):
            found = real(teams, wanted)
            time.sleep(0.2)  # every other press has come by now
            return found
        with mock.patch.object(river_hub.Teams, "usable_pass", slow):
            presses = [threading.Thread(target=lambda n=n: answers.append(self.call("POST", "/api/teams", {"pass": token, "team": "Team " + str(n), "name": "Mia"})[0])) for n in range(6)]
            for press in presses:
                press.start()
            for press in presses:
                press.join(15)
        self.assertEqual(sorted(answers), [200] + [410] * 5)
        self.assertEqual(len(self.teams()), 2)
        self.assertEqual(len([path for path in (self.hub.root / "teams").iterdir()]), 2)

    def test_a_team_that_could_not_be_made_gives_the_pass_back(self):
        self.start()
        token = self.pass_token(self.owner)
        with mock.patch.object(river_hub.os, "replace", side_effect=lambda old, new, real=os.replace: (_ for _ in ()).throw(OSError("full")) if str(old).endswith(".new") else real(old, new)), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises((OSError, Exception)):
                self.call("POST", "/api/teams", {"pass": token, "team": "T", "name": "Mia"})
        self.assertEqual([path.name for path in (self.hub.root / "teams").iterdir()], ["first"])
        self.ok("POST", "/api/teams", {"pass": token, "team": "T", "name": "Mia"})

    def test_the_owner_needs_no_pass_and_the_teams_are_limited(self):
        self.start(TEAMS_MAX=2)
        token = self.pass_token(self.owner)
        self.ok("POST", "/api/teams", {"team": "Second", "name": "Alice"}, self.owner)
        status, answer = self.call("POST", "/api/teams", {"pass": token, "team": "Third", "name": "Dan"})
        self.assertEqual((status, answer["error"]), (409, "this server holds 2 teams, the most it takes: its owner can close one"))
        [second] = [team_id for team_id in self.teams() if team_id != "first"]
        self.ok("POST", "/api/teams/close", {"team": second, "name": "Second"}, self.owner)
        self.ok("POST", "/api/teams", {"pass": token, "team": "Third", "name": "Dan"})  # the refusal did not use it up

    def test_closing_a_team(self):
        self.start()
        team_id, mia = self.new_team(self.owner, "Platform", "Mia")
        dan = self.person(mia, "Dan")
        self.ok("POST", "/api/send", {"clientId": "a-note-here", "to": ["dan"], "text": "hi"}, mia)
        _, connection = self.hub.stream(dan)
        close = lambda name, token=self.owner, team=team_id: self.call("POST", "/api/teams/close", {"team": team, "name": name}, token)
        self.assertEqual(close("platform")[0], 409)
        self.assertEqual(close(None)[0], 409)
        self.assertEqual(close("Platform", mia)[0], 403)
        self.assertEqual(close("Platform", team="nowhere")[0], 404)
        self.assertEqual(close("Team", team="first"), (409, {"error": "the owner of this server is on this team: it cannot be closed"}))
        self.assertEqual(self.ok("GET", "/api/me", token=dan)["id"], "dan")
        hub, before = self.teams()[team_id], tree(self.hub.root / "teams" / team_id)
        self.assertEqual(close("Platform"), (200, {"closed": team_id, "keptDays": 30}))
        for token in (mia, dan):
            self.assertEqual(self.call("GET", "/api/me", token=token)[0], 401)
        self.assertTrue(wait_until(lambda: not hub.streams.get("dan"), 5), "Dan's stream stayed open")
        kept = self.hub.root / "closed" / (team_id + "." + datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        after = tree(kept)
        self.assertEqual(set(after) - set(before), {"closing.json"})  # who closed it, for the boards that still come
        self.assertEqual({path: after[path] for path in before}, before)
        # A request that was under way when the team was closed does not bring its folder back.
        for late in (lambda: river_hub.team_info(hub.data), lambda: hub.save_note({"id": "late"}), lambda: hub.emit("dan", {"type": "x"}),
                     lambda: hub.share({"id": "dan"}, {"put": [{"id": "w1", "card": shared("w1")}]}), lambda: river_hub.new_invite(hub.data, "X", "member")):
            with contextlib.suppress(FileNotFoundError, river_hub.Refused):
                late()
        self.assertEqual(sorted(path.name for path in (self.hub.root / "teams").iterdir()), ["first"])
        self.assertEqual([row["id"] for row in self.ok("GET", "/api/teams", token=self.owner)["teams"]], ["first"])

    def test_a_request_under_way_when_its_team_is_closed_is_told_so(self):
        self.start()
        team_id, mia = self.new_team(self.owner, "Platform", "Mia")
        real = river_hub.Hub.roster

        def closed_meanwhile(hub, viewer):
            self.server.teams.close(team_id, "Platform")
            river_hub.team_info(hub.data)
            return real(hub, viewer)
        with mock.patch.object(river_hub.Hub, "roster", closed_meanwhile):
            self.assertEqual(self.call("GET", "/api/members", token=mia)[0], 401)

    def test_a_closed_team_is_deleted_after_30_days(self):
        self.start()
        day = lambda ago: (datetime.now(timezone.utc) - timedelta(days=ago)).strftime("%Y-%m-%d")
        closed = self.hub.root / "closed"
        for name in ("aaaa." + day(31), "bbbb." + day(29), "aaaa-notes", "cccc." + day(400) + "-mine", "not-a-date.2026-99-99"):
            (closed / name).mkdir(parents=True)
        river_hub.Teams(self.hub.root)  # a restart
        self.assertEqual(sorted(path.name for path in closed.iterdir()), sorted(["bbbb." + day(29), "aaaa-notes", "cccc." + day(400) + "-mine", "not-a-date.2026-99-99"]))
        with mock.patch.object(river_hub, "TRIM_SECONDS", 0), mock.patch.object(river_hub, "CLOSED_DAYS", 20):
            self.ok("GET", "/api/me", token=self.owner)  # and once a day while it runs
        self.assertFalse((closed / ("bbbb." + day(29))).exists())

    def test_the_owner_is_the_first_admin_and_is_not_removed(self):
        self.start()
        dan = self.hub.member("Dan", "admin")[1]
        self.assertEqual(self.ok("GET", "/api/members", token=self.owner)["server"], {"owner": True, "ownerHere": "alice"})
        self.assertEqual(self.ok("GET", "/api/members", token=dan)["server"], {"owner": False, "ownerHere": "alice"})
        status, answer = self.call("POST", "/api/remove", {"member": "alice"}, dan)
        self.assertEqual((status, answer["error"]), (409, "alice owns this server: give it to someone else first (river_hub.py owner)"))
        self.assertNotEqual(self.hub.command("remove", "alice").returncode, 0)
        said = self.hub.command("owner", "--name", "Dan")
        self.assertEqual((said.returncode, said.stdout), (0, "Dan (dan) is now the owner of this server.\n"))
        self.assertEqual(self.call("GET", "/api/teams", token=self.owner)[0], 403)
        self.ok("GET", "/api/teams", token=dan)
        self.ok("POST", "/api/remove", {"member": "alice"}, dan)
        # The owner may leave. Then nobody owns the server, also not the next admin who joins, until the command names one.
        self.ok("POST", "/api/leave", {}, dan)
        mia = self.hub.member("Mia", "admin")[1]
        self.assertEqual(self.call("GET", "/api/teams", token=mia)[0], 403)
        self.assertNotEqual(self.hub.command("owner", "--name", "Nobody").returncode, 0)

    def test_a_team_keeps_its_id_when_the_files_beside_it_go(self):
        """Someone deletes the folder that stops an older hub. A new team's admin with the owner's name stays who she is."""
        self.start()
        token = self.pass_token(self.owner)
        shutil.rmtree(self.hub.root / "team.json.tmp")
        other = self.ok("POST", "/api/teams", {"pass": token, "team": "Other", "name": "Alice"})["token"]
        self.assertEqual([self.call(method, path, {} if method == "POST" else None, other)[0] for method, path in (("GET", "/api/teams"), ("POST", "/api/passes"))], [403, 403])
        self.assertEqual(self.ok("GET", "/api/members", token=self.person(other, "Zed"))["team"]["name"], "Other")

    def test_the_commands_take_a_team(self):
        self.start()
        team_id, _ = self.new_team(self.owner, "Platform", "Mia")
        made = self.hub.command("invite", "--name", "Dan", "--team", team_id, "--url", "http://127.0.0.1:" + str(self.hub.port))
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertTrue(self.hub.join(made.stdout.strip())[1]["token"].endswith("." + team_id))
        ids = lambda *args: [json.loads(line)["id"] for line in self.hub.command("members", *args).stdout.splitlines()]
        self.assertEqual((ids(), ids("--team", team_id)), (["alice"], ["dan", "mia"]))
        self.assertEqual(self.hub.command("role", "--name", "dan", "--admin", "on", "--team", team_id).returncode, 0)
        self.assertEqual(self.hub.command("remove", "mia", "--team", team_id).returncode, 0)
        self.assertEqual(ids("--team", team_id), ["dan"])
        for wrong in ("nowhere", "..", "../teams/first", ""):
            self.assertIn("no team", self.hub.command("members", "--team", wrong).stderr)

    def test_an_admin_renames_the_team(self):
        self.start()
        dan = self.hub.member("Dan")[1]
        self.assertEqual(self.call("POST", "/api/team", {"name": "X"}, dan)[0], 403)
        for bad in ("", "  ", "x" * 61, 5, None):
            self.assertEqual(self.call("POST", "/api/team", {"name": bad}, self.owner)[0], 400, bad)
        self.assertEqual(self.ok("POST", "/api/team", {"name": " Platform  team"}, self.owner)["team"]["name"], "Platform team")
        team = self.ok("GET", "/api/members", token=dan)["team"]
        self.assertEqual((team["name"], team["visibility"]), ("Platform team", "public"))

    def test_an_address_with_many_unknown_tokens_is_refused(self):
        self.start(FAILED_MAX=3)
        dan = self.hub.member("Dan")[1]  # not used from here yet
        invite = urlparse(self.hub.invite("Mia")).path
        token = self.pass_token(self.owner)
        self.assertEqual([self.call("GET", "/api/me", token="made-up.first")[0], self.call("POST", "/join/made-up.first", {})[0],
                          self.call("POST", "/api/teams", {"pass": "made-up", "team": "T", "name": "Mia"})[0]], [401, 404, 404])
        for request in (("GET", "/api/me", None, "made-up.first"), ("GET", "/api/me", None, dan), ("POST", invite, {}), ("POST", "/api/teams", {"pass": token, "team": "T", "name": "Mia"})):
            self.assertEqual(self.call(*request)[0], 429, request[1])
        # A token that was good from this address goes on: a removed board does not lock out the one beside it.
        self.ok("GET", "/api/me", token=self.owner)
        with mock.patch.object(river_hub, "FAILED_SECONDS", 0):
            self.ok("GET", "/api/me", token=dan)
            self.ok("POST", invite, {})

    def test_the_secret_check_of_older_boards_knows_the_links_and_tokens(self):
        """The two patterns of board_share.py in 0.44.0 and 0.45.0: a board that is not updated keeps a card with a link at home."""
        self.start()
        link, header = re.compile(r"/join/[A-Za-z0-9_-]{24,}"), re.compile(r"(?i)X-River-Token[\"']?\s*:\s*[\"']?([A-Za-z0-9_-]{8,})")
        team_id, mia = self.new_team(self.owner, "Platform", "Mia")
        links = [self.hub.invite("Dan"), self.ok("POST", "/api/invites", {"name": "Dan"}, mia)["link"], self.ok("POST", "/api/passes", {}, self.owner)["link"]]
        for text in links:
            secret = text.rsplit("/", 1)[1].split(".")[0]
            self.assertEqual(link.search("Use " + text + " today").group(0), "/join/" + secret)
        for token in (self.owner, mia):
            self.assertEqual(header.search("X-River-Token: " + token).group(1), token.split(".")[0])

    def test_an_answer_to_a_note_of_another_team_is_refused(self):
        """What a 0.45.0 board sends for a note it got on the team it was on before."""
        self.start()
        dan = self.hub.member("Dan")[1]
        body = {"clientId": "old-team-reply", "to": ["alice"], "text": "Re: Hi\n\nWords", "fyi": True, "answers": "a-note-of-elsewhere"}
        self.assertEqual(self.call("POST", "/api/send", body, dan), (409, {"error": "this answers a note this team does not have, so it was not sent"}))
        self.assertEqual(list((self.hub.data / "notes").glob("*")) if (self.hub.data / "notes").exists() else [], [])
        self.ok("POST", "/api/send", {"clientId": "a-note-of-here", "to": ["dan"], "text": "Hi", "fyi": True}, self.owner)
        self.ok("POST", "/api/send", dict(body, answers="a-note-of-here"), dan)

    def test_the_limits(self):
        self.assertEqual((river_hub.TEAMS_MAX, river_hub.MAX_CONNECTIONS, river_hub.CLOSED_DAYS), (20, 256, 30))


class MoveTest(unittest.TestCase):
    """The first start on the data folder of a hub of 0.45.0."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="hub-move-")) / "data"
        shutil.copytree(FIXTURE, self.root)
        self.old = tree(FIXTURE)
        environment = mock.patch.dict(os.environ, KEEP_ALL)
        environment.start()
        self.addCleanup(environment.stop)

    def python(self, code, *args):
        return subprocess.run([sys.executable, "-c", "import os, signal, sys\nsys.path.insert(0, " + repr(str(HUB.parent)) + ")\nimport river_hub\nfrom pathlib import Path\n"
                               + "root = Path(" + repr(str(self.root)) + ")\n" + code, *args], capture_output=True, text=True, timeout=30)

    def assert_moved(self):
        self.assertEqual(tree(self.root / "teams" / "first", (".moved",)), self.old)
        self.assertEqual(tree(self.root / "before-teams"), self.old)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["before-teams", "server.json", "team.json.tmp", "teams"])
        self.assertEqual([path.name for path in (self.root / "teams").iterdir()], ["first"])
        self.assertEqual(json.loads((self.root / "server.json").read_text()), {"owner": {"team": "first", "member": "alice"}})
        self.assertEqual(river_hub.move_steps(self.root), [])

    def test_the_move_and_a_second_start(self):
        self.assertEqual(self.python("river_hub.move_to_teams(root)").returncode, 0)
        self.assert_moved()
        before = {str(path): path.stat().st_mtime_ns for path in self.root.rglob("*")}
        self.assertEqual((self.python("river_hub.move_to_teams(root)").stderr), "")
        self.assertEqual({str(path): path.stat().st_mtime_ns for path in self.root.rglob("*")}, before)

    def test_a_stop_at_any_step(self):
        """The process is killed before each step in turn. Then someone starts the older hub. Either it works as ever, and what
        it takes is in the team after the move, or it does not start."""
        names = [what for what, _ in river_hub.move_steps(self.root)]
        self.assertEqual(len(names), 4 + 1 + 10)  # copy, owner, the folder, team.json away; the copy's name; the ten others
        decides = next(n for n, what in enumerate(names) if what.startswith("rename team.json"))
        for stop, name in enumerate(names):
            with self.subTest(stopped_before=name):
                shutil.rmtree(self.root)
                shutil.copytree(FIXTURE, self.root)
                killed = self.python("for n, (what, act) in enumerate(river_hub.move_steps(root)):\n    if n == " + str(stop) + ":\n        os.kill(os.getpid(), signal.SIGKILL)\n    act()")
                self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
                if stop <= decides:
                    self.assertEqual(tree(self.root, ("teams", "before-teams", "server.json", "team.json.tmp")), self.old)
                    self.assertEqual(river_hub.team_info(self.root)["areas"], ["Infra"])  # what the older hub does first
                    # It takes a note and a new member, and drops a card.
                    (self.root / "notes" / "in-between.json").write_text('{"id": "in-between"}')
                    river_hub.write_json(self.root / "members" / "noa.json", {"id": "noa", "name": "Noa", "tokenHash": river_hub.token_hash("noas")})
                    (self.root / "cards" / "alice" / "w2.json").unlink()
                    taken = tree(self.root, ("teams", "before-teams", "server.json", "team.json.tmp"))
                else:
                    self.assertEqual(dict(tree(self.root / "before-teams"), **tree(self.root, ("teams", "before-teams", "server.json", "team.json.tmp"))), self.old)
                    with self.assertRaises(OSError):
                        river_hub.team_info(self.root)
                    taken = self.old
                self.assertEqual(self.python("river_hub.move_to_teams(root)").returncode, 0)
                self.assertEqual((tree(self.root / "teams" / "first", (".moved",)), tree(self.root / "before-teams")), (taken, taken))
                self.assertEqual(river_hub.move_steps(self.root), [])

    def test_a_first_team_the_move_did_not_make_is_not_trusted(self):
        (self.root / "teams" / "first").mkdir(parents=True)
        (self.root / "teams" / "first" / "mine.txt").write_text("mine")
        self.assertEqual(self.python("river_hub.move_to_teams(root)").returncode, 0)
        self.assertEqual((self.root / "teams" / "first.aside" / "mine.txt").read_text(), "mine")
        shutil.rmtree(self.root / "teams" / "first.aside")
        self.assert_moved()
        # Moved before, and a team.json beside it: which of the two is the team only a person can say.
        shutil.copy2(FIXTURE / "team.json", self.root / "team.json")
        before = tree(self.root)
        self.assertIn("both ", self.python("river_hub.move_to_teams(root)").stderr)
        self.assertEqual(tree(self.root), before)

    def test_a_full_disk_leaves_the_older_hub_as_it_was(self):
        whole = lambda: sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*") if path.parts[-1] not in ("teams", "server.json"))
        before = whole()
        small = "river_hub.shutil.disk_usage = lambda path: type('U', (), {'free': river_hub.SPACE_MARGIN + 100000})\n"
        said = self.python(small + "try:\n    river_hub.move_to_teams(root)\nexcept river_hub.Refused as why:\n    sys.exit(str(why))")
        self.assertIn("free, there are", said.stderr)
        self.assertEqual((tree(self.root), whole()), (self.old, before))
        self.assertIn("It would refuse", self.python(small + "river_hub.say_move(root)").stdout)
        # Another program fills it meanwhile: in the copy, or when a small file is written after it.
        for broken in ("count = [0]\nreal = river_hub.shutil.copytree\ndef full(*a, **k):\n    count[0] += 1\n    if count[0] == 5: raise OSError(28, 'No space left on device')\n    return real(*a, **k)\nriver_hub.shutil.copytree = full\n",
                       "def full(*a): raise OSError(28, 'No space left on device')\nriver_hub.set_owner = full\n",
                       "real = os.replace\ndef full(a, b):\n    if str(a).endswith('team.json'): raise OSError(28, 'No space left on device')\n    return real(a, b)\nriver_hub.os.replace = full\n"):
            with self.subTest(broken[:40]):
                self.assertIn("No space left", self.python(broken + "river_hub.move_to_teams(root)").stderr)
                self.assertEqual((tree(self.root, ("server.json",)), whole()), (self.old, before))
                self.assertEqual(river_hub.team_info(self.root)["areas"], ["Infra"])
        self.assertEqual(self.python("river_hub.move_to_teams(root)").returncode, 0)
        self.assert_moved()

    def test_one_hub_on_a_data_folder(self):
        hub = self.served()
        second = lambda: subprocess.run([sys.executable, str(HUB), "serve", "--data", str(self.root), "--port", "0", "--host", "127.0.0.1"], capture_output=True, text=True, timeout=20)
        ended = second()
        self.assertEqual((ended.returncode, ended.stderr.strip()), (1, "another hub runs on " + str(self.root.resolve()) + ": stop it first"))
        self.assertEqual(hub.call("GET", "/api/me", token=made_up("alice"))[0], 200)
        hub.restart()  # killed: the lock went with the process
        hub.stop()
        # A hub before 0.48.0 holds no lock. It is found by the port and process it wrote down.
        older = subprocess.Popen([sys.executable, "-c", "import sys\nsys.path.insert(0, " + repr(str(HUB.parent)) + ")\nimport river_hub\nriver_hub.fcntl = None\nriver_hub.main()",
                                  "serve", "--data", str(self.root), "--port", "0", "--host", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(older.wait)
        self.addCleanup(older.kill)
        self.assertTrue(wait_until(lambda: json.loads((self.root / "hub.json").read_text())["pid"] == older.pid, 10))
        self.assertTrue(wait_until(lambda: "a hub runs on this data folder already, on port" in second().stderr, 10))
        older.kill()
        older.wait()
        self.served()

    def test_a_data_folder_inside_a_folder_named_teams(self):
        self.root = self.root.parent / "teams" / "hub"
        hub = HubFixture(self)
        hub.root, hub.data, hub.port = self.root, self.root / "teams" / "first", 1
        link = urlparse(hub.invite("Zoe", "admin")).path  # before the first start
        hub.start()
        status, zoe = hub.call("POST", link, {})
        self.assertEqual((status, zoe.get("token", "").endswith(".first")), (200, True), zoe)
        self.assertEqual(hub.call("GET", "/api/me", token=zoe["token"])[0], 200)

    def test_a_stop_in_the_middle_of_the_copy(self):
        killed = self.python("real, count = river_hub.shutil.copy2, [0]\ndef copy(*args, **more):\n    count[0] += 1\n    if count[0] == 12:\n        os.kill(os.getpid(), signal.SIGKILL)\n    return real(*args, **more)\n"
                             "river_hub.shutil.copy2 = copy\nriver_hub.shutil.copytree.__defaults__ = tuple(copy if value is real else value for value in river_hub.shutil.copytree.__defaults__)\nif river_hub.shutil.copytree.__kwdefaults__:\n    pass\n"
                             "river_hub.move_to_teams(root)")
        self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
        self.assertTrue(0 < len(tree(self.root / "teams" / "first.copy")) < len(self.old))
        self.assertFalse((self.root / "team.json.tmp").exists())
        self.assertEqual(tree(self.root, ("teams",)), self.old)
        self.assertEqual(self.python("river_hub.move_to_teams(root)").returncode, 0)
        self.assert_moved()

    def test_a_copy_that_does_not_match_is_not_used(self):
        code = "real = river_hub.shutil.copytree\ndef copy(old, new):\n    real(old, new)\n    (old / 'dan.json').write_text('{\"written\": \"by the older hub meanwhile\"}')\nriver_hub.shutil.copytree = copy\nriver_hub.move_to_teams(root)"
        self.assertIn("changed while it was copied", self.python(code).stderr)
        self.assertFalse((self.root / "teams" / "first").exists())
        self.assertEqual(sorted(path.name for path in self.root.iterdir() if path.name != "teams"), sorted(path.name for path in FIXTURE.iterdir()))

    def test_a_dry_run_changes_nothing(self):
        before = {str(path): path.stat().st_mtime_ns for path in self.root.rglob("*")}
        said = subprocess.run([sys.executable, str(HUB), "--dry-run-move", "--data", str(self.root)], capture_output=True, text=True, timeout=20)
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertEqual({str(path): path.stat().st_mtime_ns for path in self.root.rglob("*")}, before)
        self.assertIn("(" + str(len(self.old)) + " files, ", said.stdout)
        self.assertIn("3 members", said.stdout)
        self.assertIn("make Alice (alice), the first admin, the owner of the server", said.stdout)
        self.assertEqual(len(re.findall(r"^  \d+\. ", said.stdout, re.MULTILINE)), len(river_hub.move_steps(self.root)))
        self.python("river_hub.move_to_teams(root)")
        said = subprocess.run([sys.executable, str(HUB), "--dry-run-move", "--data", str(self.root)], capture_output=True, text=True, timeout=20)
        self.assertIn("Nothing to move", said.stdout)
        nowhere = subprocess.run([sys.executable, str(HUB), "--dry-run-move", "--data", str(self.root) + "-nowhere"], capture_output=True, text=True, timeout=20)
        self.assertNotEqual(nowhere.returncode, 0)
        self.assertFalse(Path(str(self.root) + "-nowhere").exists())

    def test_an_older_hub_does_not_start_on_moved_data(self):
        """It would answer 401 to every board, which each takes for its removal. Its first act is team_info, unchanged since."""
        self.python("river_hub.move_to_teams(root)")
        with self.assertRaises(OSError):
            river_hub.team_info(self.root)
        self.assertFalse((self.root / "team.json").exists())
        self.assertEqual([path.name for path in (self.root / "team.json.tmp").iterdir()], ["GOING-BACK.txt"])

    def test_what_an_older_command_leaves_after_the_move_is_kept_apart(self):
        """The `invite` of an older river_hub.py on moved data makes a folder invites/ beside teams/."""
        self.python("river_hub.move_to_teams(root)")
        (self.root / "invites").mkdir()
        (self.root / "invites" / "late.json").write_text("{}")
        self.python("river_hub.move_to_teams(root)")
        self.assertEqual([path.name for path in (self.root / "before-teams" / "invites-2").iterdir()], ["late.json"])
        shutil.rmtree(self.root / "before-teams" / "invites-2")
        self.assert_moved()

    def served(self):
        hub = HubFixture(self)
        hub.root, hub.data = self.root, self.root / "teams" / "first"
        return hub.start()

    def test_todays_members_go_on(self):
        hub = self.served()
        self.assert_served(hub)
        # The invite an admin made before the move, whose link names no team.
        status, noa = hub.call("POST", "/join/" + made_up("noa", "invite"), {})
        self.assertEqual((status, noa["member"]["id"]), (200, "noa"))
        self.assertTrue(noa["token"].endswith(".first"))
        self.assertEqual(hub.call("GET", "/api/teams", token=made_up("alice"))[0], 200)
        self.assertEqual(hub.call("GET", "/api/teams", token=made_up("dan"))[0], 403)

    def assert_served(self, hub):
        for member_id in ("alice", "dan", "mia"):
            self.assertEqual(hub.call("GET", "/api/me", token=made_up(member_id))[1].get("id"), member_id)
        cards = hub.call("GET", "/api/cards?member=alice", token=made_up("dan"))[1]["cards"]
        self.assertEqual([card["title"] for card in cards], ["Ship the gate", "Second card"])
        self.assertEqual(hub.call("GET", "/api/tracks", token=made_up("dan"))[1]["tracks"][0]["card"], "w1")
        old = [json.loads(line) for line in (FIXTURE / "events" / "dan.jsonl").read_text().splitlines()]
        events, connection = hub.stream(made_up("dan"), last=old[0]["seq"], features="cards")
        self.assertTrue(wait_until(lambda: len(events) >= len(old) - 1, 5))
        self.assertEqual([event["seq"] for event in events[:len(old) - 1]], [event["seq"] for event in old[1:]])
        self.assertEqual(hub.call("POST", "/join/" + made_up("erik", "invite"), {})[0], 410)

    def test_going_back_as_the_docs_say_and_forward_again(self):
        """The commands of docs/reference.md, run on a folder that was moved and then used."""
        hub = self.served()
        status, answer = hub.call("POST", "/api/send", {"clientId": "after-the-move", "to": ["mia"], "text": "New"}, token=made_up("alice"))
        self.assertEqual(status, 200, answer)
        token = hub.member("Olga")[1]
        used = tree(self.root / "teams" / "first", (".moved",))
        hub.stop()
        [commands] = re.findall(r"Going back to a hub before 0\.48\.0.*?```\n(.*?)```", REFERENCE.read_text(encoding="utf-8"), re.DOTALL)
        done = subprocess.run(["bash", "-e", "-c", commands.replace("~/river-hub", str(self.root))], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(tree(self.root, ("teams-set-aside", "before-teams", "server.json", "hub.json", "hub.lock")), used)
        self.assertEqual(river_hub.team_info(self.root)["name"], "Team")  # the older hub reads its team.json again
        self.assertIsNotNone(river_hub.member_by_token(self.root, token))  # and knows who joined since
        # Forward again: the copy of the first move is kept beside the new one.
        hub = self.served()
        self.assertEqual(hub.call("GET", "/api/me", token=token)[1].get("id"), "olga")
        self.assertEqual(tree(self.root / "before-teams-2"), self.old)
        self.assertEqual(set(tree(self.root / "before-teams")), set(used))

    def test_the_port_is_taken_before_anything_moves(self):
        """An older hub that still runs on the port keeps its data."""
        import socket
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            ended = subprocess.run([sys.executable, str(HUB), "serve", "--data", str(self.root), "--port", str(busy.getsockname()[1]), "--host", "127.0.0.1"],
                                   capture_output=True, text=True, timeout=20)
        self.assertNotEqual(ended.returncode, 0)
        self.assertEqual(tree(self.root), self.old)


if __name__ == "__main__":
    unittest.main()
