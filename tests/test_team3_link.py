"""Tests for team phase 3 on the board's side (river-board 0.36.0): the team cache and its sync, the page's team routes
answered from the cache, the poll cadence, the blocked state and its rules, tracking a teammate's card, cards blocked by
a card, and who tracks a card. The hub is a fake that follows the phase 3 contract (its events and routes), so these
tests do not depend on river_hub.py. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team3_link.py
"""

import contextlib
import http.client
import io
import json
import re
import shutil
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

from test_hub import wait_until
from test_team import Board, board_environment  # importing test_team puts the skill folder on sys.path

import board  # noqa: E402
import board_push  # noqa: E402
import board_server  # noqa: E402
import board_share  # noqa: E402
import board_team  # noqa: E402

UNREACHABLE = "http://10.255.255.1:9"  # a non-routed address: a connect there hangs until its timeout


def form(card_id, no, title, state="running", news=None):
    """A teammate's card as the hub keeps it (a shared form, enough of it for these tests)."""
    return {"id": card_id, "label": "W" + str(no), "title": title, "state": state, "news": news, "next": None, "summary": None,
            "running": None, "blocked": None, "due": None, "waitingOn": None, "recurring": False, "updatedAt": "2026-12-21T10:00:00.000Z",
            "parent": None, "blocks": [{"t": "p", "v": "work"}], "asks": 0, "decisions": [], "private": False, "sharedUnder": "public"}


class FakeHub:
    """A hub on loopback with the contract's reads and track routes. It records every request and counts the
    connections it accepted. `drop_idle` closes each connection after its answer without saying so, as a hub does that
    closes an idle kept-alive connection. `tracks` holds the tracks as the hub would after each track and untrack;
    `before_answer` runs before a request of that path is answered."""

    def __init__(self, test):
        self.requests, self.connections, self.lock = [], 0, threading.Lock()
        self.members = [{"id": "alice", "name": "Alice", "changedAt": "1"}, {"id": "bob", "name": "Bob", "changedAt": "1"},
                        {"id": "carol", "name": "Carol", "changedAt": "1"}]
        self.cards = {"alice": {}, "bob": {"w12": form("w12", 12, "Release"), "w13": form("w13", 13, "Docs")}, "carol": {"w3": form("w3", 3, "Lab")}}
        self.overview = {"since": "x", "moved": [{"member": "bob", "id": "w12", "label": "W12", "title": "Release"}], "stalled": [], "decisions": []}
        self.track_status, self.drop_idle = None, False
        self.tracks, self.before_answer = set(), {}
        hub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                with hub.lock:
                    hub.connections += 1

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.answer("GET")

            def do_POST(self):
                self.answer("POST")

            def answer(self, method):
                url = urlparse(self.path)
                query = {key: values[0] for key, values in parse_qs(url.query).items()}
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                with hub.lock:
                    hub.requests.append((method, url.path, query, body))
                if url.path in hub.before_answer:
                    hub.before_answer[url.path]()
                status, answer = hub.route(method, url.path, query, body)
                data = json.dumps(answer).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                if hub.drop_idle:
                    self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:" + str(self.server.server_port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        test.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def route(self, method, path, query, body):
        if path == "/api/members":
            return 200, {"team": {"name": "T", "visibility": "public"}, "members": self.members}
        if path == "/api/overview":
            return 200, self.overview
        if path == "/api/cards" and method == "GET":
            if query.get("member") not in self.cards:
                return 404, {"error": "no member"}
            return 200, {"member": query["member"], "cards": [dict({k: v for k, v in card.items() if k not in ("blocks", "decisions")},
                                                                   effectiveAt=card["updatedAt"], hash=board_share.form_hash(card))
                                                              for card in self.cards[query["member"]].values()]}
        if path == "/api/card":
            card = self.cards.get(query.get("member"), {}).get(query.get("id"))
            return (200, {"card": card, "effectiveAt": card["updatedAt"]}) if card else (404, {"error": "no shared card"})
        if path == "/api/track":
            if self.track_status:
                return self.track_status, {"error": "refused by the fake hub"}
            if body.get("card") not in self.cards.get(body.get("member"), {}):
                return 404, {"error": "no shared card"}
            self.tracks.add((body["member"], body["card"], body["target"]))
            return 200, {"ok": True}
        if path == "/api/untrack":
            self.tracks.discard((body.get("member"), body.get("card"), body.get("target")))
            return 200, {"ok": True}
        if path in ("/api/presence", "/api/cards", "/api/leave"):
            return 200, {"ok": True, "hashes": {}}
        if path == "/api/cards/mine":
            return 200, {"cards": {}}
        return 404, {"error": "no such address"}

    def hash_of(self, member, card_id):
        return board_share.form_hash(self.cards[member][card_id])

    def count(self, path, **query):
        with self.lock:
            return sum(1 for _, p, q, _ in self.requests if p == path and all(q.get(k) == v for k, v in query.items()))

    def posted(self, path):
        with self.lock:
            return [body for method, p, _, body in self.requests if method == "POST" and p == path]


def team_files(board_dir, hub_url, cache=None):
    board_dir.mkdir(parents=True, exist_ok=True)
    (board_dir / "team.json").write_text(json.dumps({"hub": hub_url, "token": "t", "memberId": "alice", "name": "Alice", "role": "member", "team": "T"}))
    (board_dir / "team_state.json").write_text(json.dumps({"lastSeq": 0, "visibility": "public", "sharing": {"answer": "all", "at": "x"}}))
    if cache is not None:
        (board_dir / "data").mkdir(parents=True, exist_ok=True)
        (board_dir / "data" / "team_cache.json").write_text(json.dumps(cache))


class LinkCase(unittest.TestCase):
    """Alice's team link with a real store and the fake hub; threads not started, passes and events run by hand."""

    def setUp(self):
        self.hub = FakeHub(self)
        self.board_dir = Path(tempfile.mkdtemp(prefix="team3-link-"))
        self.addCleanup(shutil.rmtree, self.board_dir, ignore_errors=True)
        team_files(self.board_dir, self.hub.url)
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.link = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.seq = 0
        quiet = contextlib.redirect_stderr(io.StringIO())  # the timing lines
        self.log = quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def sync(self):
        self.link.refresh_cache()
        self.assertTrue(self.link.hub_ok, self.link.hub_error)

    def event(self, kind, **fields):
        self.seq += 1
        self.link.apply(dict(fields, type=kind, seq=self.seq))

    def card(self, card_id):
        doc = self.store.get("streams", card_id)
        return doc["data"] if doc else None

    def item(self, item_id):
        doc = self.store.get("items", item_id)
        return doc["data"] if doc else None

    def talk(self, card_id):
        return [doc["data"] for doc in self.store.docs["talk"].values() if doc["data"].get("stream") == card_id]

    def outbox(self, path):
        file = self.board_dir / "outbox.json"
        return [entry["body"] for entry in json.loads(file.read_text()) if entry["path"] == path] if file.exists() else []

    def make(self, card_id, **data):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": card_id, "data": data}])


class CacheSyncTest(LinkCase):
    def test_first_sync_fetches_each_form_once_and_a_second_none(self):
        self.sync()
        self.assertEqual({card: self.hub.count("/api/card", id=card) for card in ("w12", "w13", "w3")}, {"w12": 1, "w13": 1, "w3": 1})
        self.assertEqual(self.hub.count("/api/overview"), 1)
        self.link.resync_cache()
        self.sync()
        self.assertEqual(self.hub.count("/api/card"), 3, "a second sync with nothing changed fetched a form")
        self.assertEqual(self.hub.count("/api/cards", member="bob"), 2)
        self.assertEqual(self.link.cached("card", {"member": "bob", "id": "w12"})["card"]["title"], "Release")

    def test_a_card_event_fetches_exactly_that_card(self):
        self.sync()
        self.hub.cards["bob"]["w13"]["title"] = "Docs, rewritten"
        self.event("card", member="bob", card="w12", hash=self.hub.hash_of("bob", "w12"))  # unchanged: nothing fetched
        self.event("card", member="bob", card="w13", hash=self.hub.hash_of("bob", "w13"))
        self.sync()
        self.assertEqual((self.hub.count("/api/card", id="w12"), self.hub.count("/api/card", id="w13"), self.hub.count("/api/card")), (1, 2, 4))
        self.assertEqual(self.hub.count("/api/cards", member="bob"), 1, "a card event read the member's whole list")
        self.assertEqual(self.link.cached("card", {"member": "bob", "id": "w13"})["card"]["title"], "Docs, rewritten")

    def test_a_removal_drops_the_card_and_a_full_sync_drops_what_the_list_lost(self):
        self.sync()
        self.event("card", member="bob", card="w12", removed=True)
        self.sync()
        with self.assertRaises(board_team.Refused) as missing:
            self.link.cached("card", {"member": "bob", "id": "w12"})
        self.assertEqual(missing.exception.status, 404)
        del self.hub.cards["carol"]["w3"]
        self.event("resync")
        self.sync()
        self.assertEqual(self.link.cached("cards", {"member": "carol"})["cards"], [])

    def test_a_cards_event_reads_one_members_list(self):
        self.sync()
        self.hub.cards["carol"]["w4"] = form("w4", 4, "New")
        self.event("cards", member="carol")
        self.sync()
        self.assertEqual((self.hub.count("/api/cards", member="carol"), self.hub.count("/api/cards", member="bob")), (2, 1))
        listed = self.link.cached("cards", {"member": "carol"})["cards"]
        self.assertEqual(([entry["id"] for entry in listed], listed[1]["hash"]), (["w3", "w4"], self.hub.hash_of("carol", "w4")))
        self.assertNotIn("blocks", listed[0])

    def test_an_event_about_a_member_who_joined_since_reads_the_roster(self):
        self.sync()
        self.hub.members.append({"id": "dan", "name": "Dan", "changedAt": "1"})
        self.hub.cards["dan"] = {"w1": form("w1", 1, "First")}
        self.event("cards", member="dan")
        self.sync()
        self.assertEqual(self.hub.count("/api/members"), 2)
        self.assertEqual(([m["name"] for m in self.link.cached_team()["members"]], self.link.names["dan"]), (["Alice", "Bob", "Carol", "Dan"], "Dan"))
        self.assertEqual(self.link.cached("card", {"member": "dan", "id": "w1"})["card"]["title"], "First")

    def test_a_poll_reads_again_the_list_of_a_member_whose_changedAt_moved(self):
        self.sync()
        self.hub.members[2]["changedAt"] = "2"
        self.link.refresh_cache(poll=True)
        self.assertEqual((self.hub.count("/api/members"), self.hub.count("/api/cards", member="carol"), self.hub.count("/api/cards", member="bob")), (2, 2, 1))

    def test_the_cache_survives_a_restart_of_the_link(self):
        self.sync()
        team_files(self.board_dir, UNREACHABLE)
        again = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.assertEqual(again.cached("card", {"member": "bob", "id": "w12"})["card"]["title"], "Release")
        cached = again.cached_team()
        self.assertEqual(([m["name"] for m in cached["members"]], cached["hubOk"]), (["Alice", "Bob", "Carol"], False))
        self.assertEqual(cached["overview"]["moved"][0]["id"], "w12")
        self.assertEqual(again.names["bob"], "Bob")
        self.assertEqual((self.board_dir / "data" / "team_cache.json").stat().st_mode & 0o777, 0o600)

    def test_one_kept_connection_and_a_timing_line_per_call(self):
        board_team.KEPT.give_back("none", http.client.HTTPConnection("127.0.0.1", 9))  # whatever another test kept goes
        self.sync()
        calls = len(self.hub.requests)
        self.assertEqual((calls, self.hub.connections), (8, 1))  # roster, overview, 3 lists, 3 cards
        lines = [line for line in self.log.getvalue().splitlines() if line.startswith("hub ")]
        self.assertEqual(len(lines), calls)
        self.assertTrue(all(re.fullmatch(r"hub GET /api/[a-z]+ \d+ ms 200", line) for line in lines), lines)
        # The hub closes the kept connection after its next answer: the call after that opens a new one and goes through.
        self.hub.drop_idle = True
        self.event("cards", member="bob")
        self.sync()
        self.event("cards", member="carol")
        self.sync()
        self.assertEqual((self.hub.count("/api/cards", member="bob"), self.hub.count("/api/cards", member="carol")), (2, 2))
        self.assertEqual(self.hub.connections, 2)

    def test_a_hub_that_does_not_answer_marks_the_cache_old_and_a_full_sync_due(self):
        self.sync()
        team_files(self.board_dir, "http://127.0.0.1:9")
        self.link.refresh_cache(poll=True)
        cached = self.link.cached_team()
        self.assertEqual((cached["hubOk"], self.link.full_due, len(cached["members"])), (False, True, 3))
        self.assertIn("The hub did not answer", cached["rosterError"])

    def test_an_event_with_kind_in_place_of_type_is_read(self):
        self.link.apply({"kind": "cards", "member": "carol", "seq": 1})
        self.assertEqual(self.link.cache_tasks, [("cards", "carol")])


class ServerRoutesTest(unittest.TestCase):
    """The page's team routes on a real board server."""

    def setUp(self):
        board_environment(self)

    def test_routes_answer_from_the_cache_with_the_hub_unreachable_and_no_wait(self):
        alice = Board(self, "Alice")
        cache = {"members": [{"id": "alice", "name": "Alice"}, {"id": "bob", "name": "Bob"}], "fetchedAt": "2026-12-21T12:04:00.000Z",
                 "overview": {"since": "x", "moved": [{"member": "bob", "id": "w12"}], "stalled": [], "decisions": []},
                 "cards": {"bob": {"w12": {"hash": "h12", "card": form("w12", 12, "Release"), "effectiveAt": "2026-12-21T10:00:00.000Z"}}}}
        team_files(alice.board_dir, UNREACHABLE, cache)
        alice.start()
        started = time.monotonic()
        status, team = alice.call("GET", "/api/team")
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual((status, team["hubOk"], team["fetchedAt"], [m["name"] for m in team["members"]]), (200, False, "2026-12-21T12:04:00.000Z", ["Alice", "Bob"]))
        self.assertEqual(team["overview"]["moved"][0]["id"], "w12")
        for path, wanted in [("/api/team/overview?since=2026-12-21T00:00:00Z", 200), ("/api/team/cards?member=bob", 200),
                             ("/api/team/card?member=bob&id=w12", 200), ("/api/team/card?member=bob&id=w99", 404), ("/api/team/cards?member=zed", 404)]:
            started = time.monotonic()
            status, answer = alice.call("GET", path)
            self.assertLess(time.monotonic() - started, 0.5, path)
            self.assertEqual(status, wanted, (path, answer))
            if status == 200:
                self.assertEqual((answer["hubOk"], answer["fetchedAt"]), (False, "2026-12-21T12:04:00.000Z"), path)
        self.assertEqual(alice.call("GET", "/api/team/cards?member=bob")[1]["cards"][0]["hash"], "h12")
        self.assertEqual(alice.call("GET", "/api/team/card?member=bob&id=w12")[1]["card"]["title"], "Release")

    def test_the_server_refuses_a_blocked_card_without_blocked(self):
        alice = Board(self, "Alice").start()

        def write(op, **data):
            return alice.call("POST", "/api/write", {"writes": [{"op": op, "collection": "streams", "doc_id": "w5", "data": data}]})
        self.assertEqual(write("set", no=5, title="Five", state="idle")[0], 200)
        status, answer = write("update", state="blocked")
        self.assertEqual(status, 400)
        self.assertIn("a blocked card needs blocked", answer["error"])
        self.assertEqual(write("update", state="blocked", blocked="  ")[0], 400)
        self.assertEqual(write("update", state="blocked", blocked="Waiting on Iris")[0], 200)
        self.assertEqual(write("update", state="blocked", summary="still")[0], 200)  # blocked stays from before
        restore = alice.call("POST", "/api/write", {"restore": True, "writes": [{"op": "set", "collection": "streams", "doc_id": "w6", "data": {"no": 6, "state": "blocked"}}]})
        self.assertEqual(restore[0], 200)  # a restore keeps cards as they were saved

    def test_the_team_routes_through_the_server(self):
        hub = FakeHub(self)
        alice = Board(self, "Alice")
        team_files(alice.board_dir, hub.url)
        alice.start()
        # The hub counts the request before the board has the answer, so wait for the card on the board itself.
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/team/card?member=bob&id=w12")[0] == 200, 10), hub.requests)
        self.assertEqual(hub.count("/api/card", member="bob", id="w12"), 1)
        status, answer = alice.call("POST", "/api/team/track", {"member": "bob", "card": "w12", "filter": {"kind": "state"}})
        self.assertEqual((status, answer), (200, {"card": "track-card-bob-w12"}))
        self.assertEqual(alice.card("track-card-bob-w12")["blocked"], "Tracking Bob's W12 (state changes)")
        self.assertEqual(alice.call("POST", "/api/team/untrack", {"card": "track-card-bob-w12"})[0], 200)
        self.assertEqual(alice.card("track-card-bob-w12")["state"], "done")
        alice.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "streams", "doc_id": "w5", "data": {"no": 5, "title": "Five", "state": "running"}}]})
        status, answer = alice.call("POST", "/api/team/blockedby", {"card": "w5", "member": "bob", "on": "w12"})
        self.assertEqual((status, answer["blocked"]), (200, "Waiting on Bob's W12"))
        self.assertEqual(hub.posted("/api/track")[-1], {"member": "bob", "card": "w12", "target": "w5", "filter": {"kind": "done"}})
        self.assertEqual(alice.call("POST", "/api/team/unblock", {"card": "w5"}), (200, {"card": "w5", "state": "idle"}))
        self.assertEqual(alice.call("POST", "/api/team/track", {"member": "bob", "card": "w12", "filter": {"kind": "nope"}})[0], 400)
        self.assertEqual(alice.call("POST", "/api/team/unblock", {"card": "nope"})[0], 404)

    def test_the_team_routes_on_a_board_with_no_team(self):
        alice = Board(self, "Alice").start()
        for path, body in [("/api/team/track", {"member": "bob", "card": "w12", "filter": {"kind": "any"}}),
                           ("/api/team/blockedby", {"card": "w5", "member": "bob", "on": "w12"})]:
            self.assertEqual(alice.call("POST", path, body)[0], 409, path)
        self.assertEqual(alice.call("POST", "/api/team/untrack", {"card": "x"})[0], 404)  # Stop tracking needs no team
        self.assertEqual(alice.call("GET", "/api/team/overview?since=x")[0], 409)
        # Blocked by one of my own cards, and unblock, need no team.
        for card_id, title in (("w5", "Five"), ("w6", "Six")):
            alice.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "streams", "doc_id": card_id, "data": {"no": int(card_id[1:]), "title": title, "state": "idle"}}]})
        self.assertEqual(alice.call("POST", "/api/team/blockedby", {"card": "w5", "on": "w6"}), (200, {"card": "w5", "blocked": "Waiting on W6"}))
        self.assertEqual(alice.call("POST", "/api/team/unblock", {"card": "w5"}), (200, {"card": "w5", "state": "idle"}))

    def test_the_poll_is_quicker_while_a_page_shows_the_team_tab(self):
        hub = FakeHub(self)
        periods = mock.patch.dict("os.environ", {"RIVER_BOARD_TEAM_POLL_TEAM_SECONDS": "0.3", "RIVER_BOARD_TEAM_POLL_SECONDS": "30"})
        periods.start()
        self.addCleanup(periods.stop)
        alice = Board(self, "Alice")
        team_files(alice.board_dir, hub.url)
        alice.start()
        self.assertTrue(wait_until(lambda: hub.count("/api/members") == 1, 10))
        time.sleep(1.5)
        self.assertEqual(hub.count("/api/members"), 1, "the roster was read again with no Team tab open")
        self.assertEqual(alice.call("POST", "/api/presence", {"page": "page-one-0", "active": True, "tab": "team"})[0], 200)
        time.sleep(1.5)
        quick = hub.count("/api/members")
        self.assertGreaterEqual(quick, 4)
        alice.call("POST", "/api/presence", {"page": "page-one-0", "active": True, "tab": "board"})
        time.sleep(1.5)
        self.assertLessEqual(hub.count("/api/members") - quick, 1)
        self.assertEqual(alice.call("POST", "/api/presence", {"page": "page-one-0", "active": True, "tab": "phone"})[0], 400)


class TrackTest(LinkCase):
    def setUp(self):
        super().setUp()
        self.sync()

    def track(self, kind="state", **extra):
        return self.link.track({"member": "bob", "card": "w12", "filter": dict({"kind": kind}, **extra)})

    def tracked(self, why, **head):
        self.event("tracked", member="bob", card="w12", target="track-card-bob-w12", why=why,
                   head=None if why == "ended" else dict({"label": "W12", "title": "Release", "state": "running", "news": None, "next": None}, **head))

    def test_track_makes_the_tracking_card_and_posts_the_track(self):
        self.assertEqual(self.track(), {"card": "track-card-bob-w12"})
        self.assertEqual(self.hub.posted("/api/track"), [{"member": "bob", "card": "w12", "target": "track-card-bob-w12", "filter": {"kind": "state"}}])
        card = self.card("track-card-bob-w12")
        self.assertEqual((card["state"], card["blocked"], card["title"]), ("blocked", "Tracking Bob's W12 (state changes)", "Bob's W12: Release"))
        self.assertEqual(card["team"], {"track": {"member": "bob", "card": "w12", "filter": {"kind": "state"}, "label": "W12", "title": "Release"}, "passedOn": None, "inTeam": self.link.team_key()})
        self.assertIsInstance(card["no"], int)
        self.track("phrase", phrase=" ship it ")
        self.assertEqual(self.card("track-card-bob-w12")["blocked"], "Tracking Bob's W12 (\"ship it\" in news or next)")
        self.track("decision")
        self.assertEqual(self.card("track-card-bob-w12")["team"]["track"]["filter"], {"kind": "decision"})  # no phrase left over

    def test_track_refusals(self):
        for body, status in [({"member": "bob", "card": "w12", "filter": {"kind": "everything"}}, 400),
                             ({"member": "bob", "card": "w12", "filter": {"kind": "phrase", "phrase": " "}}, 400),
                             ({"member": "bob", "card": "w12", "filter": {"kind": "phrase", "phrase": "x" * 101}}, 400),
                             ({"member": "alice", "card": "w1", "filter": {"kind": "any"}}, 400),
                             ({"member": "bob", "card": "w99", "filter": {"kind": "any"}}, 404)]:
            with self.assertRaises(board_team.Refused) as refused:
                self.link.track(body)
            self.assertEqual(refused.exception.status, status, body)
        self.hub.track_status = 409
        with self.assertRaises(board_team.Refused) as refused:
            self.track()
        self.assertEqual(refused.exception.status, 409)
        self.assertIsNone(self.card("track-card-bob-w12"), "a track the hub refused left a card")
        self.assertEqual(self.hub.posted("/api/track"), [{"member": "bob", "card": "w12", "target": "track-card-bob-w12", "filter": {"kind": "state"}}])

    def test_a_tracked_change_brings_the_card_to_you_and_got_it_back_to_blocked(self):
        self.track()
        self.tracked("state", news="Shipping now")
        card, item = self.card("track-card-bob-w12"), self.item("track-card-bob-w12")
        self.assertEqual((card["state"], card["news"]), ("you", "Bob's W12: moved to running"))
        self.assertEqual((item["status"], item["askedBy"], item["title"], item["options"]), ("open", "team", "Bob's W12: moved to running", ["Got it", "Stop tracking"]))
        lines = [t for t in self.talk("track-card-bob-w12") if t["who"] == "team"]
        self.assertEqual((len(lines), lines[0]["text"], lines[0]["by"]["name"]), (1, "Bob's W12: moved to running\nShipping now", "Bob"))
        self.link.apply({"type": "tracked", "seq": self.seq, "member": "bob", "card": "w12", "target": "track-card-bob-w12", "why": "state", "head": {}})
        self.assertEqual(len([t for t in self.talk("track-card-bob-w12") if t["who"] == "team"]), 1, "a replay wrote a second line")
        self.tracked("any")  # the card is already the person's: a line, no new item
        self.assertEqual(self.item("track-card-bob-w12")["title"], "Bob's W12: moved to running")
        self.assertEqual(len([t for t in self.talk("track-card-bob-w12") if t["who"] == "team"]), 2)
        self.assertEqual(self.link.done({"card": "track-card-bob-w12"}), {"done": "track-card-bob-w12"})
        self.assertEqual((self.card("track-card-bob-w12")["state"], self.item("track-card-bob-w12")["status"]), ("blocked", "closed"))
        self.assertEqual(self.card("track-card-bob-w12")["blocked"], "Tracking Bob's W12 (state changes)")

    def test_stop_tracking_closes_the_card_and_untracks(self):
        self.track()
        self.tracked("state")
        self.assertEqual(self.link.untrack({"card": "track-card-bob-w12"}), {"card": "track-card-bob-w12", "untracked": True})
        self.assertEqual((self.card("track-card-bob-w12")["state"], self.item("track-card-bob-w12")["status"]), ("done", "closed"))
        self.assertEqual([{k: v for k, v in body.items() if k != "clientId"} for body in self.outbox("/api/untrack")],
                         [{"member": "bob", "card": "w12", "target": "track-card-bob-w12"}])
        self.link.flush(self.link.team())
        self.assertEqual(len(self.hub.posted("/api/untrack")), 1)
        self.tracked("state")
        self.assertEqual(self.card("track-card-bob-w12")["state"], "done", "a done tracking card woke")

    def test_done_and_ended(self):
        self.track()
        self.tracked("done", state="done")
        card, item = self.card("track-card-bob-w12"), self.item("track-card-bob-w12")
        self.assertEqual((card["state"], item["title"], item["options"]), ("you", "Bob's W12: is done", ["Got it"]))
        self.link.done({"card": "track-card-bob-w12"})
        self.assertEqual(self.card("track-card-bob-w12")["state"], "done")
        self.assertEqual(len(self.outbox("/api/untrack")), 1)  # the hub keeps a track after done: it is dropped now
        self.link.track({"member": "bob", "card": "w13", "filter": {"kind": "any"}})
        self.event("tracked", member="bob", card="w13", target="track-card-bob-w13", why="ended")
        self.assertEqual((self.card("track-card-bob-w13")["state"], self.item("track-card-bob-w13")["title"]), ("you", "Bob's W13: is no longer shared"))
        self.link.done({"card": "track-card-bob-w13"})
        self.assertEqual(self.card("track-card-bob-w13")["state"], "done")
        # The second track flushed the first untrack; an ended track is gone on the hub already.
        self.assertEqual((len(self.hub.posted("/api/untrack")), self.outbox("/api/untrack")), (1, []))


class BlockedByTest(LinkCase):
    def setUp(self):
        super().setUp()
        self.sync()
        self.make("w5", no=5, title="Five", state="running", due="2026-12-30T09:00:00Z")
        self.make("w6", no=6, title="Six", state="idle")

    def test_blocked_by_a_teammates_card(self):
        self.assertEqual(self.link.blockedby({"card": "w5", "member": "bob", "on": "w12"}), {"card": "w5", "blocked": "Waiting on Bob's W12"})
        self.assertEqual(self.hub.posted("/api/track"), [{"member": "bob", "card": "w12", "target": "w5", "filter": {"kind": "done"}}])
        card = self.card("w5")
        self.assertEqual((card["state"], card["blockedBy"]), ("blocked", {"member": "bob", "card": "w12", "label": "W12", "title": "Release", "inTeam": self.link.team_key()}))
        self.event("tracked", member="bob", card="w12", target="w5", why="done", head={"label": "W12", "state": "done"})
        item = self.item("unblock-w5")
        self.assertEqual((self.card("w5")["state"], item["title"], item["options"], item["status"]), ("you", "Bob's W12 is done", ["Unblock", "Keep waiting"], "open"))
        self.link.done({"card": "w5"})  # Keep waiting
        self.assertEqual((self.card("w5")["state"], self.item("unblock-w5")["status"]), ("blocked", "closed"))
        self.event("tracked", member="bob", card="w12", target="w5", why="ended")
        self.assertEqual((self.card("w5")["state"], self.item("unblock-w5")["title"]), ("you", "Bob's W12 is no longer shared"))
        self.assertEqual(self.link.unblock({"card": "w5"}), {"card": "w5", "state": "idle"})
        card = self.card("w5")
        self.assertEqual((card["state"], "blocked" in card, "blockedBy" in card, "due" in card), ("idle", False, False, False))
        self.assertEqual([t["text"] for t in self.talk("w5") if t["kind"] == "resume"], ["Unblocked."])
        self.assertEqual(self.item("unblock-w5")["status"], "closed")
        self.assertEqual([body["target"] for body in self.outbox("/api/untrack")], ["w5"])

    def test_blocked_by_my_own_card_wakes_when_it_is_done(self):
        self.link.blockedby({"card": "w5", "on": "w6"})
        self.assertEqual((self.card("w5")["blocked"], self.card("w5")["blockedBy"]), ("Waiting on W6", {"card": "w6", "label": "W6", "title": "Six"}))
        self.assertEqual(self.hub.posted("/api/track"), [])
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w6", "data": {"state": "done"}}])  # any writer
        self.assertEqual((self.card("w5")["state"], self.item("unblock-w5")["title"]), ("you", "W6 is done"))
        self.link.unblock({"card": "w5"})
        self.assertEqual(self.card("w5")["state"], "idle")
        self.assertEqual(self.outbox("/api/untrack"), [])

    def test_blocked_by_refusals(self):
        self.make("w7", no=7, title="Seven", state="done")
        for body, status in [({"card": "w5", "on": "w5"}, 400), ({"card": "w5", "on": "w99"}, 404), ({"card": "w99", "on": "w6"}, 404),
                             ({"card": "w5", "on": "w7"}, 409), ({"card": "w5", "member": "bob", "on": "w99"}, 404)]:
            with self.assertRaises(board_team.Refused) as refused:
                self.link.blockedby(body)
            self.assertEqual(refused.exception.status, status, body)
        with self.assertRaises(board_team.Refused) as refused:
            self.link.unblock({"card": "w6"})
        self.assertEqual(refused.exception.status, 409)

    def test_trackers_are_written_and_never_shared(self):
        self.event("trackers", card="w5", names=["Carol", "Bob"])
        self.assertEqual(self.card("w5")["trackedBy"], ["Bob", "Carol"])
        self.assertNotIn("trackedBy", board_share.shared_form("w5", self.card("w5"), [], "public"))
        self.event("trackers", card="w5", names=[])
        self.assertEqual(self.card("w5")["trackedBy"], [])


class ReviewFixesTest(LinkCase):
    """One test per finding of the wave 1 review (REVIEW_team3_w1_link.md), each written to fail before its fix."""

    def setUp(self):
        super().setUp()
        self.sync()

    def flush(self):
        self.link.flush(self.link.team())

    def track(self, card_id="w12", kind="state"):
        return self.link.track({"member": "bob", "card": card_id, "filter": {"kind": kind}})["card"]

    def tracked(self, why, seq, target="track-card-bob-w12", **head):
        self.link.apply({"type": "tracked", "seq": seq, "member": "bob", "card": "w12", "target": target, "why": why,
                         "head": dict({"label": "W12", "title": "Release", "state": "running"}, **head)})

    def untracks(self):
        return [(body["member"], body["card"], body["target"]) for body in self.outbox("/api/untrack")]

    def test_1_a_track_after_an_untrack_holds_on_the_hub(self):
        track = self.track()
        self.flush()
        self.link.untrack({"card": track})  # the outbox is not flushed yet: the sender is in backoff
        self.track()
        self.flush()
        self.assertIn(("bob", "w12", track), self.hub.tracks)
        self.make("w5", no=5, title="Five", state="running")
        self.link.blockedby({"card": "w5", "member": "bob", "on": "w12"})
        self.flush()
        self.link.unblock({"card": "w5"})
        self.link.blockedby({"card": "w5", "member": "bob", "on": "w12"})
        self.flush()
        self.assertIn(("bob", "w12", "w5"), self.hub.tracks)

    def test_2_a_tracked_event_after_a_rejoin_is_not_taken_for_a_replay(self):
        track = self.track()
        self.tracked("state", 1)
        self.link.done({"card": track})
        self.assertEqual(self.card(track)["state"], "blocked")
        team = json.loads((self.board_dir / "team.json").read_text())
        (self.board_dir / "team.json").write_text(json.dumps(dict(team, memberId="alice2")))  # left and joined again: seq starts over
        self.tracked("state", 1, state="idle")
        self.assertEqual(self.card(track)["state"], "you", "the new membership's first event was skipped")

    def test_3_the_7_day_rule_skips_a_note_tracking_card(self):
        sender = {"id": "track-n1", "no": 3, "title": "To Bob: check", "state": "blocked", "blocked": "Waiting on Bob", "updatedAt": "2026-12-01T10:00:00Z",
                  "team": {"noteId": "n1", "role": "sender", "to": [], "status": {}}}
        self.assertEqual(board.blocked_findings(sender, [], datetime(2026, 12, 21, tzinfo=timezone.utc)), [])

    def test_4_a_deleted_target_or_a_blocked_by_card_set_running_untracks(self):
        track = self.track()
        self.assertIn(("bob", "w12", track), self.hub.tracks)
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": track}])
        self.flush()
        self.assertNotIn(("bob", "w12", track), self.hub.tracks)
        self.make("w5", no=5, title="Five", state="running")
        self.link.blockedby({"card": "w5", "member": "bob", "on": "w12"})
        self.assertIn(("bob", "w12", "w5"), self.hub.tracks)
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w5", "data": {"state": "running"}}])  # a session's write
        self.assertNotIn("blockedBy", self.card("w5"))
        self.assertEqual(self.untracks(), [("bob", "w12", "w5")])
        self.flush()
        self.assertNotIn(("bob", "w12", "w5"), self.hub.tracks)
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w5", "data": {"state": "idle"}}])
        self.assertEqual(self.untracks(), [], "a write after the card left blocked untracked again")

    def test_6_a_poll_drops_a_member_the_hub_no_longer_lists(self):
        del self.hub.members[2]
        self.link.refresh_cache(poll=True)
        with self.assertRaises(board_team.Refused) as gone:
            self.link.cached("card", {"member": "carol", "id": "w3"})
        self.assertEqual(gone.exception.status, 404)
        self.assertNotIn("carol", json.loads((self.board_dir / "data" / "team_cache.json").read_text())["cards"])

    def test_7_a_cache_write_under_way_at_a_leave_is_not_kept(self):
        self.hub.before_answer["/api/card"] = lambda: self.link.forget()
        self.link.resync_cache()
        self.hub.cards["bob"]["w12"]["title"] = "Changed"  # so the full sync fetches w12 and the leave lands inside it
        self.link.refresh_cache()
        self.assertFalse((self.board_dir / "data" / "team_cache.json").exists(), "the left team's cards were saved again")
        self.assertEqual((self.link.cache["cards"], self.link.cache["members"]), ({}, None))

    def test_7_a_leave_clears_tracked_by_and_stop_tracking_works_with_no_team(self):
        track = self.track()
        self.make("w5", no=5, title="Five", state="running", trackedBy=["Bob"])
        self.assertEqual(self.link.leave()["hubTold"], True)
        self.assertNotIn("trackedBy", self.card("w5"))
        self.assertEqual(self.link.untrack({"card": track}), {"card": track, "untracked": True})
        self.assertEqual(self.card(track)["state"], "done")

    def test_8_finished_clears_when_the_card_leaves_done(self):
        track = self.track()
        self.flush()
        self.tracked("done", 1, state="done")
        self.tracked("state", 2, state="running")  # the teammate reopened it before Got it
        self.assertEqual(self.item(track)["options"], ["Got it", "Stop tracking"])
        self.link.done({"card": track})
        self.assertEqual(self.card(track)["state"], "blocked")
        self.assertEqual(self.untracks(), [])

    def test_9_blocked_by_clears_parking_and_an_open_unblock_item_and_the_wake_item_is_an_ask(self):
        self.make("w5", no=5, title="Five", state="parked", waitingOn="a run", due="2099-01-01T09:00:00Z", atDue="check", dueHandled=None, parkedBy="you")
        self.link.blockedby({"card": "w5", "member": "bob", "on": "w12"})
        self.assertEqual([key for key in ("waitingOn", "due", "atDue", "dueHandled", "parkedBy") if key in self.card("w5")], [])
        self.link.apply({"type": "tracked", "seq": 1, "member": "bob", "card": "w12", "target": "w5", "why": "done", "head": {"label": "W12", "state": "done"}})
        self.assertNotIn("fyi", self.item("unblock-w5"))
        self.make("w6", no=6, title="Six", state="idle")
        self.link.blockedby({"card": "w5", "on": "w6"})
        self.assertEqual(self.item("unblock-w5")["status"], "closed")
        self.assertEqual(board.blocked_findings(self.card("w5"), [self.item("unblock-w5")], datetime(2026, 12, 21, tzinfo=timezone.utc)), [])


class WakePushTest(unittest.TestCase):
    """Finding 5: meta/settings.pushKinds.unblocked decides whether a wake item pushes (board.py push-text)."""

    def setUp(self):
        board_environment(self)

    def test_5_the_unblocked_kind_decides_the_wake_push(self):
        alice = Board(self, "Alice").start()
        alice.call("POST", "/api/write", {"writes": [
            {"op": "set", "collection": "streams", "doc_id": "w5", "data": {"no": 5, "title": "Five", "state": "you", "blocked": "Waiting on W6",
                                                                          "blockedBy": {"card": "w6", "label": "W6", "title": "Six"}}},
            {"op": "set", "collection": "items", "doc_id": "unblock-w5", "data": {"stream": "w5", "kind": "team", "askedBy": "team", "title": "W6 is done",
                                                                                 "options": ["Unblock", "Keep waiting"], "status": "open", "order": 1, "pushedAt": None}},
            {"op": "set", "collection": "streams", "doc_id": "track-card-bob-w1", "data": {"no": 7, "title": "Bob's W1: Lab", "state": "you",
                                                                                         "team": {"track": {"member": "bob", "card": "w1"}}}},
            {"op": "set", "collection": "items", "doc_id": "track-card-bob-w1", "data": {"stream": "track-card-bob-w1", "kind": "team", "askedBy": "team",
                                                                                        "title": "Bob's W1: moved to running", "status": "open", "order": 1, "fyi": True, "pushedAt": None}}]})
        for item_id in ("unblock-w5", "track-card-bob-w1"):
            result = alice.cli("push-text", "--session", "home", item_id)
            self.assertEqual((result.returncode, result.stdout), (0, ""), item_id)
        alice.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushKinds": {"unblocked": True}}}]})
        self.assertEqual(alice.cli("push-text", "--session", "home", "unblock-w5").stdout, "W5 unblocked: Five\n")
        self.assertEqual(alice.cli("push-text", "--session", "home", "track-card-bob-w1").stdout, "W7 unblocked: Bob's W1\n")  # the title is Bob's words


def board_of(streams, items=(), settings=None):
    return {"streams": list(streams), "items": list(items), "talk": [], "meta": [{"id": "board"}] + ([dict(settings, id="settings")] if settings else [])}


class BlockedRulesTest(unittest.TestCase):
    """board.py's check rules, the waiter's nudge and the unblocked push, as pure functions."""

    now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)

    def card(self, **data):
        return dict({"id": "w12", "no": 12, "title": "Release", "state": "blocked", "blocked": "Waiting on Iris", "updatedAt": "2026-12-21T10:00:00Z"}, **data)

    def findings(self, card, items=()):
        return board.blocked_findings(card, list(items), self.now)

    def test_the_three_check_rules(self):
        self.assertEqual(self.findings(self.card()), [])
        self.assertIn("is blocked without blocked", self.findings(self.card(blocked=""))[0])
        self.assertIn("is blocked with an open ask", self.findings(self.card(), [{"stream": "w12", "status": "open", "askedBy": "claude"}])[0])
        self.assertEqual(self.findings(self.card(), [{"stream": "w12", "status": "open", "askedBy": "you"}]), [])
        old = self.card(updatedAt="2026-12-13T10:00:00Z")
        self.assertEqual(self.findings(old), ["W12 Release is still blocked (Waiting on Iris) since 12-13. Nudge or unblock."])
        self.assertEqual(self.findings(dict(old, team={"track": {"member": "bob", "card": "w1"}})), [])  # a tracking card waits by design
        self.assertIn("W12 Release is still blocked (Waiting on Iris) since 12-13. Nudge or unblock.", board.card_findings(old, board_of([old]), self.now))

    def test_the_24_hour_stale_rule_skips_blocked_cards(self):
        old = self.card(updatedAt="2026-12-19T10:00:00Z")
        self.assertFalse(board.is_stale(old, self.now))
        self.assertTrue(board.is_stale(dict(old, state="running"), self.now))

    def test_the_waiter_wakes_at_a_nudge_due_and_leaves_the_card_blocked(self):
        due = self.card(due="2026-12-21T11:00:00Z")
        with mock.patch.object(board, "utc_now", lambda: self.now):
            self.assertEqual(board.due_cards(board_of([due]), "home", "home", self.now), [due])
            self.assertEqual(board.due_cards(board_of([dict(due, dueHandled=due["due"])]), "home", "home", self.now), [])
            self.assertEqual(board.due_cards(board_of([dict(due, due="2026-12-22T11:00:00Z")]), "home", "home", self.now), [])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                board.print_wake({}, [], [due], None, None, {"streams": {"w12": 3}, "items": {}}, Path("/tmp"))
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "1 blocked card is due for a nudge. echoReplies: off.")
        printed = json.loads(lines[1])
        self.assertEqual((printed["nudge"], printed["blocked"], printed["version"]), ("W12 is still blocked (Waiting on Iris), due 2026-12-21. It stays blocked.", "Waiting on Iris", 3))

    def test_the_unblocked_push(self):
        woken = self.card(state="you", blockedBy={"card": "w6", "label": "W6", "title": "Six"})
        tracking = self.card(id="track-card-bob-w1", no=13, title="Bob's W1: Lab", state="you", team={"track": {"member": "bob", "card": "w1"}})
        on = {"pushKinds": {"unblocked": True}}
        self.assertEqual(board_push.card_push_text(board_of([woken, tracking], settings=on), ["w12", "track-card-bob-w1"]), "W12 unblocked, W13 unblocked: Release")
        self.assertEqual(board_push.card_push_text(board_of([woken], settings={"pushKinds": {"done": True}}), ["w12"]), "")
        self.assertEqual(board_push.card_push_text(board_of([dict(tracking, state="blocked")], settings={"pushKinds": {"due": True, "unblocked": True}}), ["track-card-bob-w1"]), "")


if __name__ == "__main__":
    unittest.main()
