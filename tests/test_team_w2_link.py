"""Tests for team phase 3 wave 2 on the board's side (river-board 0.37.0): the three optional keys of the shared form,
the puts to a hub before 0.37.0, the insights and areas in the team cache, the page's new team routes and shim
methods, a member gone from the roster leaving the cache, and the check of a card's deadline and area. The hub is a
fake that follows the wave 2 contract, so these tests do not depend on river_hub.py. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_w2_link.py
"""

import json
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from test_hub import wait_until
from test_team import Board, board_environment  # importing test_team puts the skill folder on sys.path
from test_team3_link import UNREACHABLE, FakeHub, LinkCase, form, team_files

import board  # noqa: E402
import board_server  # noqa: E402
import board_share  # noqa: E402
import board_team  # noqa: E402
from test_board import NODE  # noqa: E402

# The hash of this card's form at adbb8eb (0.36.0), before the optional keys: computed with that commit's
# board_share.py. A card without the new keys must keep it, or every card would be put again at the upgrade.
PLAIN_CARD = {"no": 7, "title": "Release notes", "state": "blocked", "blocked": "Waiting on Bob", "summary": "Draft ready.",
              "updatedAt": "2026-12-21T09:00:00Z"}
PLAIN_ITEMS = [{"kind": "decision", "title": "Format", "choice": "Markdown", "repliedAt": "2026-12-20T10:00:00Z"}, {"status": "open"}]
PLAIN_HASH = "ed2c00ab7101acd86949aabd8e9a525f1ca8912f1da808f42ee9c76bca30f80e"
OLD_KEYS = ["id", "label", "title", "state", "summary", "news", "next", "running", "blocked", "due", "waitingOn", "recurring", "updatedAt",
            "parent", "blocks", "asks", "decisions", "private", "sharedUnder"]
INSIGHTS = {"weeks": ["2026-11-02"], "asOf": "2026-12-21T12:00:00Z", "role": "member",
            "team": {"perWeek": [{"opened": 1, "moved": 2, "done": 1}], "medianDaysToDone": 2.5, "stale": 0, "openAsks": 1, "running": 1,
                     "areas": [], "deadlines": {"overdue": 0, "next14": 1}},
            "people": [], "waits": [], "decisions": []}


class W2Hub(FakeHub):
    """The fake hub with wave 2's routes: a hello that lists the optional keys (none when `fields` is None, as a hub
    before 0.37.0 answers), the insights (404 when `insights` is None), and the areas, for an admin only. `status`
    makes a path answer that status; `reconciled` gives each member's list entries their flag; `mine` is what
    /api/cards/mine lists."""

    def __init__(self, test, fields=("deadline", "area", "blockedBy"), insights=INSIGHTS, role="admin"):
        super().__init__(test)
        self.fields, self.insights, self.role, self.areas = fields, insights, role, ["UI"]
        self.status, self.reconciled, self.mine = {}, {}, {}

    def route(self, method, path, query, body):
        if path in self.status:
            return self.status[path], {"error": "the fake hub answers " + str(self.status[path])}
        if path.startswith("/join/"):
            return 200, {"member": {"id": "alice", "name": "Alice", "role": "member"}, "token": "t2", "team": {"name": "T2", "visibility": "public"}}
        if path == "/api/cards/mine":
            return 200, {"cards": self.mine}
        if path == "/api/cards" and method == "GET":
            status, answer = super().route(method, path, query, body)
            for entry in answer.get("cards") or []:
                entry["reconciled"] = self.reconciled.get(query["member"], True)
            return status, answer
        if path == "/api/hello":
            return 200, dict({"hub": "river-hub", "team": "T"}, **({"fields": list(self.fields)} if self.fields is not None else {}))
        if path == "/api/insights":
            return (200, dict(self.insights, weeksAsked=query.get("weeks"))) if self.insights is not None else (404, {"error": "no such address"})
        if path == "/api/members":
            return 200, {"team": {"name": "T", "visibility": "public", "areas": self.areas}, "members": self.members}
        if path == "/api/team" and method == "POST":
            if self.role != "admin":
                return 403, {"error": "only an admin may do this"}
            self.areas = body["areas"]
            return 200, {"team": {"name": "T", "areas": self.areas}}
        return super().route(method, path, query, body)


# Step 1: the shared form.

class OptionalFormTest(unittest.TestCase):
    def test_a_card_without_the_new_fields_keeps_the_adbb8eb_form(self):
        form = board_share.shared_form("w7", PLAIN_CARD, PLAIN_ITEMS, "public")
        self.assertEqual(sorted(form), sorted(OLD_KEYS))
        self.assertEqual(board_share.form_hash(form), PLAIN_HASH)

    def test_each_new_field_when_set(self):
        card = dict(PLAIN_CARD, deadline="2026-12-24", area=" UI ", blockedBy={"member": "bob", "card": "w12", "label": "W12", "title": "Release"})
        form = board_share.shared_form("w7", card, PLAIN_ITEMS, "public")
        self.assertEqual(sorted(form), sorted(OLD_KEYS + ["deadline", "area", "blockedBy"]))
        self.assertEqual((form["deadline"], form["area"], form["blockedBy"]), ("2026-12-24", "UI", {"member": "bob", "card": "w12"}))
        only = lambda **data: {key: value for key, value in board_share.shared_form("w7", dict(PLAIN_CARD, **data), [], "public").items() if key in board_share.OPTIONAL_KEYS}
        self.assertEqual(only(deadline="2026-12-24"), {"deadline": "2026-12-24"})
        self.assertEqual(only(area="lab"), {"area": "lab"})

    def test_values_the_hub_would_refuse_are_left_out(self):
        only = lambda **data: {key: value for key, value in board_share.shared_form("w7", dict(PLAIN_CARD, **data), [], "public").items() if key in board_share.OPTIONAL_KEYS}
        for deadline in ("2026-02-30", "2026-12-24T10:00:00Z", "next week", 20261224, None):
            self.assertEqual(only(deadline=deadline), {}, deadline)
        self.assertEqual(only(area="x" * 41), {})
        self.assertEqual(only(area="x" * 40), {"area": "x" * 40})
        self.assertEqual(only(area="   "), {})

    def test_blocked_by_goes_only_while_blocked_and_only_for_a_teammates_card(self):
        link = {"member": "bob", "card": "w12", "label": "W12", "title": "Release"}
        only = lambda **data: {key: value for key, value in board_share.shared_form("w7", dict(PLAIN_CARD, **data), [], "public").items() if key in board_share.OPTIONAL_KEYS}
        self.assertEqual(only(blockedBy=link), {"blockedBy": {"member": "bob", "card": "w12"}})
        self.assertEqual(only(blockedBy=link, state="you"), {})  # woken: no longer blocked
        self.assertEqual(only(blockedBy={"card": "w3", "label": "W3", "title": "Mine"}), {})  # one of the person's own cards


# Step 2: a hub before 0.37.0.

class OldHubTest(LinkCase):
    def put_forms(self, hub):
        team_files(self.board_dir, hub.url)
        self.make("w7", no=7, title="Release notes", state="blocked", blocked="Waiting on Bob", deadline="2026-12-24", area="UI",
                  blockedBy={"member": "bob", "card": "w12", "label": "W12", "title": "Release"})
        self.link.reconcile_due = True  # as after a (re)connect: the hello is read before the full compare
        self.link.sync_cards(self.link.team())
        return [put["card"] for body in hub.posted("/api/cards") for put in body.get("put") or []]

    def test_puts_leave_the_new_keys_out_when_the_hello_lists_none(self):
        puts = self.put_forms(W2Hub(self, fields=None))
        self.assertEqual(len(puts), 1)
        self.assertEqual(sorted(puts[0]), sorted(OLD_KEYS))
        ledger = json.loads((self.board_dir / "team_shared.json").read_text())
        self.assertNotIn("w7", {card_id for card_id, entry in ledger.items() if entry.get("status") == "refused"})

    def test_puts_carry_the_new_keys_when_the_hello_lists_them(self):
        puts = self.put_forms(W2Hub(self))
        self.assertEqual((puts[0]["deadline"], puts[0]["area"], puts[0]["blockedBy"]), ("2026-12-24", "UI", {"member": "bob", "card": "w12"}))

    def test_the_fake_hub_of_wave_1_has_no_hello_and_gets_no_new_keys(self):
        puts = self.put_forms(self.hub)  # FakeHub answers 404 to /api/hello
        self.assertEqual(sorted(puts[0]), sorted(OLD_KEYS))


# Steps 3 and 5: the cache.

class W2CacheTest(LinkCase):
    def setUp(self):
        super().setUp()
        self.hub = W2Hub(self)
        team_files(self.board_dir, self.hub.url)

    def test_the_first_pass_reads_the_insights_and_a_reload_keeps_them(self):
        self.link.refresh_cache(poll=True, insights=True)
        self.assertEqual((self.hub.count("/api/insights"), self.hub.count("/api/insights", weeks="8")), (1, 1))
        answer = self.link.cached("insights", {})
        self.assertEqual(answer["insights"]["team"]["perWeek"], INSIGHTS["team"]["perWeek"])
        self.assertIsNotNone(board.parse_time(answer["insightsAt"]))
        team_files(self.board_dir, UNREACHABLE)
        again = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.assertEqual(again.cached("insights", {}), answer)

    def test_a_hub_that_does_not_answer_keeps_the_old_copy(self):
        self.link.refresh_cache(poll=True, insights=True)
        before = self.link.cached("insights", {})
        team_files(self.board_dir, "http://127.0.0.1:9")
        self.link.refresh_cache(poll=True, insights=True)
        self.assertFalse(self.link.hub_ok)
        self.assertEqual(self.link.cached("insights", {}), before)

    def test_a_hub_before_0_37_0_leaves_insights_null_and_the_cache_well(self):
        self.hub.insights = None
        self.link.refresh_cache(poll=True, insights=True)
        self.assertEqual(self.link.cached("insights", {}), {"insights": None, "insightsAt": None})
        self.assertEqual((self.link.hub_ok, self.link.full_due), (True, False))

    def test_the_insights_period_follows_the_team_tab(self):
        self.assertEqual(self.link.insights_seconds(), 1800)
        self.store.set_presence("page-one-0", True, "team")
        self.assertEqual(self.link.insights_seconds(), 300)
        self.store.set_presence("page-one-0", True, "board")
        self.assertEqual(self.link.insights_seconds(), 1800)

    def test_the_cache_holds_every_members_list_and_the_areas(self):
        self.sync()
        self.assertEqual(sorted(self.link.cache["cards"]), ["alice", "bob", "carol"])
        answer = self.link.cached("cards", {})
        self.assertEqual({member: sorted(entry["id"] for entry in entries) for member, entries in answer["cards"].items()},
                         {"alice": [], "bob": ["w12", "w13"], "carol": ["w3"]})
        self.assertNotIn("blocks", answer["cards"]["bob"][0])
        self.assertEqual((answer["hubOk"], answer["fetchedAt"]), (True, self.link.cache["fetchedAt"]))
        self.assertEqual((self.link.cached_team()["areas"], self.link.cache["memberId"]), (["UI"], "alice"))
        cached = json.loads((self.board_dir / "data" / "team_cache.json").read_text())
        self.assertEqual(sorted(cached), ["areas", "cards", "fetchedAt", "folder", "insights", "insightsAt", "memberId", "members", "overview", "server", "teamName"])

    def test_a_member_gone_from_the_roster_leaves_the_cache_at_the_poll(self):
        self.sync()
        self.assertEqual(self.link.cached("card", {"member": "carol", "id": "w3"})["card"]["title"], "Lab")
        self.hub.members = [m for m in self.hub.members if m["id"] != "carol"]
        self.link.refresh_cache(poll=True)
        self.assertEqual(self.link.full_due, False)  # the poll alone, no full sync
        self.assertNotIn("carol", self.link.cache["cards"])
        with self.assertRaises(board_team.Refused) as gone:
            self.link.cached("card", {"member": "carol", "id": "w3"})
        self.assertEqual(gone.exception.status, 404)
        self.assertNotIn("carol", json.loads((self.board_dir / "data" / "team_cache.json").read_text())["cards"])

    def test_set_areas_passes_the_hubs_answer_and_reads_the_roster_again(self):
        self.sync()
        self.assertEqual(self.link.set_areas({"areas": ["UI", "lab"]}), {"team": {"name": "T", "areas": ["UI", "lab"]}})
        self.assertEqual(self.hub.posted("/api/team"), [{"areas": ["UI", "lab"]}])
        self.assertEqual(self.link.cached_team()["areas"], ["UI", "lab"])
        self.hub.role = "member"
        with self.assertRaises(board_team.Refused) as refused:
            self.link.set_areas({"areas": ["x"]})
        self.assertEqual((refused.exception.status, str(refused.exception)), (403, "only an admin may do this"))


# Fix round (contract 8).

class FixRoundTest(LinkCase):
    def setUp(self):
        super().setUp()
        self.hub = W2Hub(self)
        team_files(self.board_dir, self.hub.url)

    def test_link_1_a_failed_insights_read_keeps_the_copy_and_leaves_the_hub_ok(self):
        self.link.refresh_cache(poll=True, insights=True)
        before, read_at = self.link.cached("insights", {}), self.link.insights_read_at
        self.hub.status["/api/insights"] = 500
        self.link.refresh_cache(poll=True, insights=True)
        self.assertEqual((self.link.hub_ok, self.link.full_due, self.link.cached_team()["rosterError"]), (True, False, ""))
        self.assertEqual(self.link.cached("insights", {}), before)
        self.assertGreater(self.link.insights_read_at, read_at)
        lists = self.hub.count("/api/cards")
        self.link.refresh_cache(poll=True)
        self.assertEqual(self.hub.count("/api/cards"), lists, "a failed insights read led to a full sync")

    def test_link_4_cached_entries_carry_reconciled_and_a_change_alone_updates_them(self):
        self.sync()
        self.assertEqual({entry["reconciled"] for entry in self.link.cached("cards", {})["cards"]["bob"]}, {True})
        fetched = self.hub.count("/api/card")
        self.hub.reconciled["bob"] = False
        self.event("cards", member="bob")
        self.sync()
        self.assertEqual({entry["reconciled"] for entry in self.link.cached("cards", {})["cards"]["bob"]}, {False})
        self.assertEqual(self.link.cached("cards", {"member": "bob"})["cards"][0]["reconciled"], False)
        self.assertEqual(self.hub.count("/api/card"), fetched)  # same hashes: nothing fetched again

    def test_link_5_forget_and_a_join_reset_the_insights_timer(self):
        self.link.refresh_cache(poll=True, insights=True)
        self.assertFalse(self.link.insights_due(poll=True))
        self.link.forget()
        self.assertTrue(self.link.insights_due(poll=False))
        self.link.insights_read_at = time.monotonic()
        with mock.patch.object(self.link, "start"):
            self.link.join(self.hub.url + "/join/x")
        self.assertTrue(self.link.insights_due(poll=False))

    def test_link_5_a_role_change_reads_insights_at_the_next_pass(self):
        self.hub.members[0]["role"] = "member"
        self.link.refresh_cache(poll=True, insights=True)
        self.link.refresh_cache(poll=True)
        self.assertFalse(self.link.insights_due(poll=False))
        self.hub.members[0]["role"] = "admin"
        self.link.refresh_cache(poll=True)
        self.assertTrue(self.link.insights_due(poll=False))

    def test_link_8_areas_on_a_hub_older_than_0_37_0_is_refused_before_the_hub(self):
        self.hub.fields = None
        with self.assertRaises(board_team.Refused) as refused:
            self.link.set_areas({"areas": ["UI"]})
        self.assertEqual((refused.exception.status, str(refused.exception)), (409, "the hub is older than 0.37.0"))
        self.assertEqual(self.hub.posted("/api/team"), [])

    def test_hub_1_drops_of_archived_cards_say_so(self):
        self.make("w7", no=7, title="Seven", state="running")
        self.make("w8", no=8, title="Eight", state="running")
        ledger = {card_id: {"hash": "h", "status": "shared", "reason": None} for card_id in ("w7", "w8")}
        (self.board_dir / "team_shared.json").write_text(json.dumps(ledger))
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w7", "data": {"archived": True}},
                          {"op": "update", "collection": "streams", "doc_id": "w8", "data": {"private": True}}])
        self.link.send_removals(self.link.team())
        body = self.hub.posted("/api/cards")[-1]
        self.assertEqual((sorted(body["drop"]), body["archived"], sorted(body)), (["w7", "w8"], ["w7"], ["archived", "drop"]))
        # The full compare drops an archived card the hub still holds, and says so too.
        self.make("w9", no=9, title="Nine", state="running", archived=True)
        self.hub.mine = {"w9": "h9"}
        self.link.send_cards(self.link.team(), True, {})
        self.assertIn({"put": [], "drop": ["w9"], "archived": ["w9"], "seed": True}, self.hub.posted("/api/cards"))

    def test_hub_2_a_full_uploads_batches_are_seeds_and_a_change_batch_is_not(self):
        self.make("w7", no=7, title="Seven", state="running")
        self.link.send_cards(self.link.team(), True, {})
        full = [body for body in self.hub.posted("/api/cards") if "put" in body]
        self.assertEqual([(len(body["put"]), body.get("seed")) for body in full], [(1, True)])
        self.assertIn({"reconciled": True}, self.hub.posted("/api/cards"))
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w7", "data": {"title": "Seven, renamed"}}])
        self.link.send_cards(self.link.team(), False, {"w7": time.monotonic()})
        change = self.hub.posted("/api/cards")[-1]
        self.assertEqual((change["put"][0]["card"]["title"], "seed" in change), ("Seven, renamed", False))

    def test_hub_3_an_outbox_call_answered_429_stays_and_goes_at_the_next_flush(self):
        self.link.queue("/api/untrack", {"member": "bob", "card": "w12", "target": "t1"})
        self.hub.status["/api/untrack"] = 429
        with self.assertRaises(OSError):
            self.link.flush(self.link.team())
        self.assertEqual(len(self.outbox("/api/untrack")), 1)
        del self.hub.status["/api/untrack"]
        self.link.flush(self.link.team())
        self.assertEqual(self.outbox("/api/untrack"), [])
        self.assertEqual(len(self.hub.posted("/api/untrack")), 2)


# Step 4: the page's routes and the shim, on a real board server.

class W2ServerRoutesTest(unittest.TestCase):
    def setUp(self):
        board_environment(self)

    def test_routes_answer_from_the_cache_without_a_hub_call(self):
        hub = W2Hub(self)
        alice = Board(self, "Alice")
        team_files(alice.board_dir, hub.url)
        alice.start()
        self.assertTrue(wait_until(lambda: hub.count("/api/insights") == 1 and hub.count("/api/card") == 3, 10), hub.requests)
        time.sleep(0.3)
        reads = lambda: [path for method, path, _, _ in hub.requests if method == "GET"]
        before = reads()
        status, cards = alice.call("GET", "/api/team/cards")
        self.assertEqual(status, 200, cards)
        self.assertEqual({member: sorted(entry["id"] for entry in entries) for member, entries in cards["cards"].items()},
                         {"alice": [], "bob": ["w12", "w13"], "carol": ["w3"]})
        status, insights = alice.call("GET", "/api/team/insights")
        self.assertEqual((status, insights["insights"]["asOf"]), (200, INSIGHTS["asOf"]))
        self.assertEqual(reads(), before, "a page route asked the hub")
        self.assertEqual(alice.call("GET", "/api/team")[1]["areas"], ["UI"])

    def test_routes_answer_at_once_with_the_hub_unreachable(self):
        alice = Board(self, "Alice")
        cache = {"members": [{"id": "alice", "name": "Alice"}, {"id": "bob", "name": "Bob"}], "fetchedAt": "2026-12-21T12:04:00.000Z",
                 "overview": None, "areas": ["UI"], "memberId": "alice", "insights": INSIGHTS, "insightsAt": "2026-12-21T12:00:00.000Z",
                 "cards": {"bob": {"w12": {"hash": "h12", "card": form("w12", 12, "Release"), "effectiveAt": "2026-12-21T10:00:00.000Z"}}}}
        team_files(alice.board_dir, UNREACHABLE, cache)
        alice.start()
        for path in ("/api/team/cards", "/api/team/insights", "/api/team"):
            started = time.monotonic()
            status, answer = alice.call("GET", path)
            self.assertLess(time.monotonic() - started, 0.5, path)
            self.assertEqual(status, 200, (path, answer))
        self.assertEqual(alice.call("GET", "/api/team/cards")[1]["cards"]["bob"][0]["hash"], "h12")
        self.assertEqual(alice.call("GET", "/api/team/insights")[1], {"insights": INSIGHTS, "insightsAt": "2026-12-21T12:00:00.000Z"})

    def test_areas_goes_to_the_hub_and_its_403_comes_back(self):
        hub = W2Hub(self, role="member")
        alice = Board(self, "Alice")
        team_files(alice.board_dir, hub.url)
        alice.start()
        status, answer = alice.call("POST", "/api/team/areas", {"areas": ["UI", "lab"]})
        self.assertEqual((status, answer), (403, {"error": "only an admin may do this"}))
        hub.role = "admin"
        self.assertEqual(alice.call("POST", "/api/team/areas", {"areas": ["UI", "lab"]}), (200, {"team": {"name": "T", "areas": ["UI", "lab"]}}))
        self.assertEqual(alice.call("GET", "/api/team")[1]["areas"], ["UI", "lab"])

    def test_the_insights_read_follows_the_team_tab(self):
        hub = W2Hub(self)
        periods = mock.patch.dict("os.environ", {"RIVER_BOARD_TEAM_POLL_TEAM_SECONDS": "0.2", "RIVER_BOARD_TEAM_POLL_SECONDS": "0.2",
                                                 "RIVER_BOARD_TEAM_INSIGHTS_TEAM_SECONDS": "0.5", "RIVER_BOARD_TEAM_INSIGHTS_SECONDS": "30"})
        periods.start()
        self.addCleanup(periods.stop)
        alice = Board(self, "Alice")
        team_files(alice.board_dir, hub.url)
        alice.start()
        self.assertTrue(wait_until(lambda: hub.count("/api/insights") == 1, 10), "no insights read at the start")
        time.sleep(1.5)
        self.assertEqual(hub.count("/api/insights"), 1, "insights read again with no Team tab open")
        self.assertGreaterEqual(hub.count("/api/members"), 4)  # the poll itself kept going
        self.assertEqual(alice.call("POST", "/api/presence", {"page": "page-one-0", "active": True, "tab": "team"})[0], 200)
        time.sleep(1.8)
        self.assertGreaterEqual(hub.count("/api/insights"), 3)


@unittest.skipUnless(NODE, "needs node")
class ShimTest(unittest.TestCase):
    def test_the_shims_new_team_methods_call_their_routes(self):
        """The served stand-in, run in node with a fetch that records each call."""
        script = """
        globalThis.window = globalThis;
        globalThis.document = { addEventListener() {}, visibilityState: "visible" };
        globalThis.EventSource = class { constructor() {} addEventListener() {} close() {} };
        const calls = [];
        globalThis.fetch = async (path, options) => { calls.push([options.method, path, options.body ? JSON.parse(options.body) : null]);
                                                      return { ok: true, status: 200, json: async () => ({}) }; };
        STAND_IN
        (async () => {
          await window.board.team.allCards();
          await window.board.team.insights();
          await window.board.team.setAreas(["UI", "lab"]);
          console.log(JSON.stringify(calls));
        })();
        """.replace("STAND_IN", board_server.STAND_IN.replace("__TOKEN__", '"t"').replace("__VERSION__", '"0"'))
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as file:
            file.write(script)
        self.addCleanup(Path(file.name).unlink)
        result = subprocess.run([NODE, file.name], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.strip().splitlines()[-1]),
                         [["GET", "/api/team/cards", None], ["GET", "/api/team/insights", None], ["POST", "/api/team/areas", {"areas": ["UI", "lab"]}]])


# Step 6: board.py check.

class DeadlineAreaCheckTest(unittest.TestCase):
    NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def findings(self, **data):
        card = dict({"id": "w5", "no": 5, "title": "Five", "state": "idle"}, **data)
        return [line for line in board.card_findings(card, {"items": [], "talk": []}, self.NOW) if "deadline" in line or "on a board" in line]

    def test_a_deadline_that_is_not_a_date_is_flagged(self):
        for deadline in ("2026-02-30", "2026-12-24T10:00:00Z", "Friday", 5):
            self.assertEqual(len(self.findings(deadline=deadline)), 1, deadline)
        self.assertIn("W5 Five has deadline \"Friday\", not a date: write it as YYYY-MM-DD", self.findings(deadline="Friday")[0])
        self.assertEqual(self.findings(deadline="2026-12-24"), [])
        self.assertEqual(self.findings(deadline=None), [])  # cleared by the page

    def test_an_area_over_40_characters_is_flagged(self):
        self.assertEqual(self.findings(area="x" * 41), ["W5 Five is on a board with a name of 41 characters, over 40: shorten it. Teammates do not see it."])
        self.assertEqual(self.findings(area="x" * 40), [])


if __name__ == "__main__":
    unittest.main()
