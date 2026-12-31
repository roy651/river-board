"""Tests for the hub's wave 2 (river-board 0.37.0): the optional card keys, the change log, note times, the team's
areas, GET /api/insights, card drops on a member's removal, the track call limit and offline members' cards.

Run from the plugin folder:
  python3 -m unittest tests.test_hub_w2
"""

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_hub3  # noqa: E402
from test_hub import iso, river_hub, shared, wait_until  # noqa: E402

FIXED_HASH = "a77dc25329e43209358d496b13848a1d41f10b1147b5e3b40c8ee1e429a5c859"  # this form's hash on main adbb8eb (0.36.0)


class HubTest(test_hub3.HubTest):
    """test_hub3's in-process hub with Alice and Bob, served with the class's `limits`."""

    limits = {}

    def setUp(self):
        self.server = self.serve(**self.limits)
        self.alice = self.hub.member("Alice")[1]
        self.bob = self.hub.member("Bob")[1]

    def post(self, token, body):
        status, answer = self.hub.call("POST", "/api/cards", body, token=token)
        self.assertEqual(status, 200, answer)
        return answer

    def refused(self, token, card):
        return self.put(token, card)["refused"].get(card["id"])

    def changes(self, member_id, folder="changes", name=None):
        path = self.hub.data / folder / (name or member_id + ".jsonl")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class FormKeysTest(HubTest):
    def test_a_card_without_the_new_keys_keeps_its_hash(self):
        answer = self.put(self.alice, shared("W7-fixed", updatedAt="2026-12-01T09:00:00Z", news="Fixed form"))
        self.assertEqual(answer["hashes"], {"W7-fixed": FIXED_HASH})

    def test_each_new_key_is_accepted_in_shape(self):
        card = shared("w1", deadline="2026-12-31", area="UI", blockedBy={"member": "bob", "card": "W2.task:x"})
        self.assertIsNone(self.refused(self.alice, card))
        held = self.hub.call("GET", "/api/card?member=alice&id=w1", token=self.bob)[1]["card"]
        self.assertEqual((held["deadline"], held["area"], held["blockedBy"]), ("2026-12-31", "UI", {"member": "bob", "card": "W2.task:x"}))
        self.assertIsNone(self.refused(self.alice, shared("w2", area="x" * 40)))

    def test_each_bad_shape_is_refused_with_its_name(self):
        bad = [("deadline", "2026-02-30"), ("deadline", "2026-12-31T00:00:00Z"), ("deadline", 20261231), ("deadline", None),
               ("area", "x" * 41), ("area", 5), ("area", None),
               ("blockedBy", {"member": "Bob!", "card": "w2"}), ("blockedBy", {"member": "bob"}), ("blockedBy", "bob/w2"),
               ("blockedBy", {"member": "bob", "card": "w2", "extra": 1}), ("blockedBy", {"member": "bob", "card": ".."})]
        for name, value in bad:
            with self.subTest(name=name, value=value):
                self.assertEqual(self.refused(self.alice, shared("w1", **{name: value})), "wrong type or length: " + name)

    def test_an_unknown_key_is_still_refused(self):
        self.assertEqual(self.refused(self.alice, shared("w1", pins=[])), "unknown fields: pins")

    def test_hello_lists_the_fields(self):
        self.assertEqual(self.hub.call("GET", "/api/hello")[1]["fields"], ["deadline", "area", "blockedBy", "work", "history", "decisionIds"])


class ChangeLogTest(HubTest):
    def test_a_line_per_changed_put_and_none_for_an_unchanged_one(self):
        at = "2026-12-01T09:00:00Z"  # fixed, so the second put is the same form
        self.put(self.alice, shared("w1", asks=1, updatedAt=at))  # the first upload: a seed
        self.put(self.alice, shared("w1", asks=1, updatedAt=at), reconciled=False)
        self.put(self.alice, shared("w1", state="done", deadline="2026-12-31", area="UI",
                                    decisions=[{"title": "Ship it", "choice": "yes", "at": None}]), reconciled=False)
        lines = self.changes("alice")
        keys = {"at", "card", "state", "prevState", "asks", "decisions", "deadline", "area"}
        self.assertEqual([set(line) for line in lines], [keys | {"seed"}, keys])
        self.assertEqual([(l["card"], l["state"], l["prevState"], l["asks"], l["decisions"], l["deadline"], l["area"]) for l in lines],
                         [("w1", "running", None, 1, 0, None, None), ("w1", "done", "running", 0, 1, "2026-12-31", "UI")])
        self.assertEqual(self.changes("bob"), [])

    def test_a_drop_writes_a_removed_line(self):
        self.put(self.alice, shared("w1"))
        self.put(self.alice, drop=["w1", "never-held"])
        self.assertEqual([{k: v for k, v in line.items() if k != "at"} for line in self.changes("alice")[1:]],
                         [{"card": "w1", "removed": True}])

    def write_aged(self, *days):
        lines = [{"at": iso(datetime.now(timezone.utc) - timedelta(days=age)), "card": "w" + str(age), "state": "running",
                  "prevState": None, "asks": 0, "decisions": 0, "deadline": None, "area": None} for age in days]
        (self.hub.data / "changes").mkdir(exist_ok=True)
        (self.hub.data / "changes" / "alice.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))

    def test_lines_older_than_190_days_are_trimmed(self):
        self.write_aged(200, 185, 5)
        self.server.hub = river_hub.Hub(self.server.data)  # the trim at start
        self.assertEqual([line["card"] for line in self.changes("alice")], ["w185", "w5"])
        with mock.patch.object(river_hub, "CHANGE_DAYS", 10):
            self.server.hub.trim()
        self.assertEqual([line["card"] for line in self.changes("alice")], ["w5"])
        self.assertEqual([line["card"] for _, line in self.server.hub.change_log("alice")], ["w5"])

    def test_a_reput_after_a_visibility_switch_logs_nothing(self):
        roy = self.hub.member("Roy", "admin")[1]
        at = "2026-12-01T09:00:00Z"
        self.put(self.alice, shared("w1", updatedAt=at))
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.put(self.alice, shared("w1", updatedAt=at, sharedUnder="private"), reconciled=False)
        self.assertEqual(len(self.changes("alice")), 1)

    def test_the_log_moves_with_a_removed_member(self):
        roy = self.hub.member("Roy", "admin")[1]
        self.put(self.alice, shared("w1"))
        self.assertEqual(self.hub.call("POST", "/api/remove", {"member": "alice"}, token=roy)[0], 200)
        self.assertFalse((self.hub.data / "changes" / "alice.jsonl").exists())
        self.assertEqual([line["card"] for line in self.changes("alice", "removed", "alice.changes.jsonl")], ["w1"])
        self.assertNotIn("alice", self.server.hub.changes)


class NoteTimesTest(HubTest):
    def mark(self, route, client_id, at):
        with mock.patch.object(river_hub, "now_text", return_value=at):
            status, answer = self.hub.call("POST", route, {"clientId": client_id, "noteId": "note-times-1"}, token=self.bob)
        self.assertEqual(status, 200, answer)
        return json.loads((self.hub.data / "notes" / "note-times-1.json").read_text())["status"]["bob"]

    def test_take_and_done_keep_their_first_time(self):
        self.hub.call("POST", "/api/send", {"clientId": "note-times-1", "to": ["bob"], "text": "Review?"}, token=self.alice)
        self.assertEqual(self.mark("/api/take", "take-0001", "2026-12-01T10:00:00Z")["takenAt"], "2026-12-01T10:00:00Z")
        bob = self.mark("/api/take", "take-0002", "2026-12-01T11:00:00Z")
        self.assertEqual((bob["takenAt"], "doneAt" in bob), ("2026-12-01T10:00:00Z", False))
        bob = self.mark("/api/done", "done-0001", "2026-12-01T12:00:00Z")
        self.assertEqual((bob["takenAt"], bob["doneAt"]), ("2026-12-01T10:00:00Z", "2026-12-01T12:00:00Z"))
        self.assertEqual(self.mark("/api/done", "done-0002", "2026-12-01T13:00:00Z")["doneAt"], "2026-12-01T12:00:00Z")


class AreasTest(HubTest):
    def setUp(self):
        super().setUp()
        self.roy = self.hub.member("Roy", "admin")[1]

    def team(self, body, token=None):
        return self.hub.call("POST", "/api/team", body, token=token or self.roy)

    def areas(self):
        return self.hub.call("GET", "/api/members", token=self.bob)[1]["team"]["areas"]

    def test_an_admin_sets_the_areas_and_every_member_reads_them(self):
        self.assertEqual(self.areas(), [])  # a team.json from before areas
        status, answer = self.team({"areas": ["UI", "lab"]})
        self.assertEqual((status, answer["team"]["areas"], answer["team"]["visibility"]), (200, ["UI", "lab"], "public"))
        self.assertEqual(self.areas(), ["UI", "lab"])
        status, answer = self.team({"areas": ["ops"], "visibility": "private"})
        self.assertEqual((status, answer["team"]["areas"], answer["team"]["visibility"]), (200, ["ops"], "private"))

    def test_a_member_gets_403(self):
        self.assertEqual(self.team({"areas": ["UI"]}, token=self.bob)[0], 403)
        self.assertEqual(self.areas(), [])

    def test_limits_are_refused_with_400_and_nothing_is_written(self):
        self.team({"areas": ["UI"]})
        for areas in (["a" + str(n) for n in range(31)], ["x" * 41], ["UI", ""], "UI", [5]):
            with self.subTest(areas=areas):
                self.assertEqual(self.team({"areas": areas})[0], 400)
        self.assertEqual(self.team({"areas": ["UI"], "visibility": "secret"})[0], 400)
        self.assertEqual(self.team({})[0], 400)
        self.assertEqual(self.areas(), ["UI"])
        self.assertEqual(self.team({"areas": ["a" + str(n) for n in range(29)] + ["x" * 40]})[0], 200)  # 30 x 40 fits


NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)  # a Wednesday: weeks=2 gives Mondays 12-07 and 12-14


def line(at, card, state, previous, **rest):
    return dict({"at": at, "card": card, "state": state, "prevState": previous, "asks": 0, "decisions": 0, "deadline": None, "area": None}, **rest)


class InsightsFixture(HubTest):
    """Four members, seven cards and four notes with fixed times, each number in the answer worked out by hand in the
    comments. alice: a1 (done in 2 days), a2 (running since before the window, stale, overdue), a3 (blocked by bob's
    b1, due in 4 days), a4 (private: counts nowhere). bob: b1 (blocked, its text names Alice), b2 (done in 6 days),
    b3 (dropped and put again)."""

    limits = {"CHANGE_DAYS": 100000}  # the fixed times must outlive the trim whenever this runs

    def setUp(self):
        super().setUp()
        self.cara = self.hub.member("Cara")[1]
        self.roy = self.hub.member("Roy", "manager,admin")[1]
        self.hub.call("POST", "/api/team", {"areas": ["UI", "lab", "ops"]}, token=self.roy)
        decision = {"title": "Use Kafka", "choice": "yes", "at": "2026-12-11T09:00:00Z"}
        self.put(self.alice, shared("a1", label="A1", title="First", state="done"),
                 shared("a2", label="A2", title="Second", deadline="2026-12-15", area="UI"),
                 shared("a3", label="A3", title="Third", state="blocked", blocked="waiting on Cara", asks=2, deadline="2026-12-20",
                        area="lab", blockedBy={"member": "bob", "card": "b1"}),
                 shared("a4", label="A4", title="Private", private=True, asks=5, deadline="2026-12-01", area="UI", state="blocked",
                        blocked="waiting on Bob", decisions=[dict(decision, title="Secret")]))
        self.put(self.bob, shared("b1", label="B1", title="Kafka", state="blocked", blocked="Waiting for alice's review", asks=1,
                                  deadline="2027-01-10", decisions=[decision]),
                 shared("b2", label="B2", title="Drop v1", state="done", area="UI", deadline="2026-12-01",
                        decisions=[{"title": "Drop v1", "choice": "no", "at": "2026-12-14T00:00:00Z"}]),
                 shared("b3", label="B3", title="Again", state="parked"))
        self.write_changes("alice", [
            line("2026-12-01T12:00:00Z", "a2", "running", None),
            line("2026-12-07T10:00:00Z", "a1", "running", None),
            line("2026-12-07T11:00:00Z", "a4", "running", None),
            line("2026-12-08T10:00:00Z", "a1", "blocked", "running"),
            line("2026-12-09T10:00:00Z", "a1", "done", "blocked"),
            line("2026-12-14T08:00:00Z", "a3", "parked", None),
            line("2026-12-15T08:00:00Z", "a3", "blocked", "parked")])
        self.write_changes("bob", [
            line("2026-12-08T00:00:00Z", "b2", "running", None),
            line("2026-12-09T00:00:00Z", "b3", "running", None),
            {"at": "2026-12-10T00:00:00Z", "card": "b3", "removed": True},
            line("2026-12-10T00:00:00Z", "b1", "running", None),
            line("2026-12-11T00:00:00Z", "b3", "parked", None),
            line("2026-12-12T00:00:00Z", "b1", "blocked", "running"),
            line("2026-12-14T00:00:00Z", "b2", "done", "running")])
        self.write_note("n-review", "alice", ["cara"], "2026-12-08T10:00:00Z",
                        {"cara": {"taken": True, "answered": False, "done": True, "takenAt": "2026-12-08T12:00:00Z", "doneAt": "2026-12-09T10:00:00Z"}})
        self.write_note("n-open", "bob", ["cara"], "2026-12-15T10:00:00Z", {"cara": {"taken": False, "answered": False, "done": False}})
        self.write_note("n-fyi", "alice", ["bob"], "2026-12-15T11:00:00Z", {"bob": {"taken": False, "answered": False, "done": False}}, fyi=True)
        self.write_note("n-old", "roy", ["alice"], "2026-11-01T09:00:00Z",
                        {"alice": {"taken": True, "answered": False, "done": False, "takenAt": "2026-11-01T10:00:00Z"}},
                        about={"member": "bob", "card": "b1"})
        self.server.hub = river_hub.Hub(self.server.data)  # reads the files above; nobody has reconciled since

    def write_changes(self, member_id, lines):
        (self.hub.data / "changes" / (member_id + ".jsonl")).write_text("".join(json.dumps(l) + "\n" for l in lines))

    def write_note(self, note_id, sender, to, at, status, fyi=False, about=None):
        note = {"id": note_id, "from": {"id": sender, "name": sender.title()}, "to": [{"id": m, "name": m.title()} for m in to],
                "text": "A note", "fyi": fyi, "at": at, "status": status}
        if about:
            note["about"] = about
        (self.hub.data / "notes").mkdir(exist_ok=True)
        (self.hub.data / "notes" / (note_id + ".json")).write_text(json.dumps(note))

    def insights(self, member_id, weeks=2):
        caller = json.loads((self.hub.data / "members" / (member_id + ".json")).read_text())
        return self.server.hub.insights(caller, weeks, now=NOW)


ZERO_WEEKS = [{"opened": 0, "moved": 0, "done": 0}] * 2
NO_WORK = {"commits": 0, "added": 0, "removed": 0, "reviews": 0}  # test_work_0400 has the work counts' own tests
ZERO_HOURS = {"running": 0.0, "blocked": 0.0, "parked": 0.0, "you": 0.0}
ALICE = {"member": "alice", "name": "Alice", "reconciled": False,
         # week 1: a1 opened, moved 3 times, done; week 2: a3 opened, moved twice. a2's line is before the window.
         "perWeek": [{"opened": 1, "moved": 3, "done": 1}, {"opened": 1, "moved": 2, "done": 0}],
         "medianDaysToDone": 2.0,  # a1: 12-07 10:00 to 12-09 10:00
         # running: a1 24 h + a2 from the window's start 12-07 00:00 to now 12-16 12:00, 228 h; blocked: a1 24 h + a3 28 h
         "hoursIn": {"running": 252.0, "blocked": 52.0, "parked": 24.0, "you": 0.0},
         "stale": 1, "openAsks": 2, "running": 1,  # a2 last changed 12-01; a3's asks; a2 runs
         "work": NO_WORK, "noteMedianHours": {"take": None, "done": None},  # roy's note was sent before the window
         "deadlines": [{"card": "a2", "label": "A2", "title": "Second", "deadline": "2026-12-15", "overdue": True},
                       {"card": "a3", "label": "A3", "title": "Third", "deadline": "2026-12-20", "overdue": False}]}
BOB = {"member": "bob", "name": "Bob", "reconciled": False,
       # week 1: b2, b3, b1 opened; moved: b2, b3, b3 put again, b1, b1 blocked; week 2: b2 done
       "perWeek": [{"opened": 3, "moved": 5, "done": 0}, {"opened": 0, "moved": 1, "done": 1}],
       "medianDaysToDone": 6.0,  # b2: 12-08 to 12-14
       # running: b2 144 h + b3 24 h (until its drop) + b1 48 h; blocked: b1 12-12 to now, 108 h; parked: b3 12-11 to now, 132 h
       "hoursIn": {"running": 216.0, "blocked": 108.0, "parked": 132.0, "you": 0.0},
       "stale": 0, "openAsks": 1, "running": 0,
       "work": NO_WORK, "noteMedianHours": {"take": None, "done": None},
       "deadlines": []}  # b1 is due in 25 days, b2 is done
CARA = {"member": "cara", "name": "Cara", "reconciled": False, "perWeek": ZERO_WEEKS, "medianDaysToDone": None, "hoursIn": ZERO_HOURS,
        "stale": 0, "openAsks": 0, "running": 0, "work": NO_WORK, "noteMedianHours": {"take": 2.0, "done": 24.0}, "deadlines": []}
ROY = dict(CARA, member="roy", name="Roy", noteMedianHours={"take": None, "done": None})
TEAM = {"perWeek": [{"opened": 4, "moved": 8, "done": 1}, {"opened": 1, "moved": 3, "done": 1}],
        "medianDaysToDone": 4.0, "stale": 1, "openAsks": 3, "running": 1, "work": NO_WORK,
        "areas": [{"area": "UI", "open": 1, "doneInWindow": 1}, {"area": "lab", "open": 1, "doneInWindow": 0},
                  {"area": "ops", "open": 0, "doneInWindow": 0}],
        "deadlines": {"overdue": 1, "next14": 1}}
WAITS = [  # longest first
    {"from": "roy", "card": "b1", "label": "B1", "on": "alice", "since": "2026-11-01T09:00:00Z", "via": "note"},
    {"from": "bob", "card": "b1", "label": "B1", "on": "alice", "since": "2026-12-12T00:00:00Z", "via": "blocked"},
    {"from": "alice", "card": "a3", "label": "A3", "on": "bob", "since": "2026-12-15T08:00:00Z", "via": "blockedBy"},
    {"from": "bob", "card": None, "label": None, "on": "cara", "since": "2026-12-15T10:00:00Z", "via": "note"}]
DECISIONS = [{"member": "bob", "card": "b2", "label": "B2", "title": "Drop v1", "choice": "no", "at": "2026-12-14T00:00:00Z"},
             {"member": "bob", "card": "b1", "label": "B1", "title": "Use Kafka", "choice": "yes", "at": "2026-12-11T09:00:00Z"}]


class InsightsTest(InsightsFixture):
    def test_a_manager_gets_every_number(self):
        answer = self.insights("roy")
        self.assertEqual((answer["weeks"], answer["asOf"], answer["role"]), (["2026-12-07", "2026-12-14"], "2026-12-16T12:00:00Z", "admin"))
        self.assertEqual(answer["team"], TEAM)
        for found, wanted in zip(answer["people"], [ALICE, BOB, CARA, ROY]):
            self.assertEqual(found, wanted)
        self.assertEqual(len(answer["people"]), 4)
        self.assertEqual(answer["waits"], WAITS)
        self.assertEqual(answer["decisions"], DECISIONS)

    def test_a_member_gets_its_own_row_and_its_waits_and_the_same_team(self):
        for member_id, row, waits in (("bob", BOB, WAITS[1:]), ("cara", CARA, WAITS[3:]), ("alice", ALICE, WAITS[:3])):
            with self.subTest(member=member_id):
                answer = self.insights(member_id)
                self.assertEqual((answer["role"], answer["people"], answer["waits"]), ("member", [row], waits))
                self.assertEqual((answer["team"], answer["decisions"]), (TEAM, DECISIONS))

    def test_the_waits_are_capped(self):
        with mock.patch.object(river_hub, "WAITS_MAX", 2):
            self.assertEqual(self.insights("roy")["waits"], WAITS[:2])

    def test_a_card_nobody_may_see_counts_nowhere(self):
        """a4 is private: its line, asks, deadline, area, decision and blocked text appear nowhere above. Made public,
        it counts."""
        answer = self.insights("roy")
        self.assertNotIn("a4", json.dumps(answer))
        self.put(self.alice, shared("a4", label="A4", title="Private", asks=5, deadline="2026-12-01", area="UI", state="blocked", blocked="waiting on Bob"))
        answer = self.insights("roy")
        self.assertEqual((answer["team"]["openAsks"], answer["team"]["deadlines"]["overdue"]), (8, 2))
        self.assertIn(("alice", "a4", "bob"), [(w["from"], w["card"], w["on"]) for w in answer["waits"]])

    def test_the_route_checks_weeks(self):
        for weeks in ("0", "27", "x", "-1", "1.5"):
            with self.subTest(weeks=weeks):
                self.assertEqual(self.hub.call("GET", "/api/insights?weeks=" + weeks, token=self.bob)[0], 400)
        status, answer = self.hub.call("GET", "/api/insights", token=self.bob)
        self.assertEqual((status, len(answer["weeks"]), len(answer["team"]["perWeek"])), (200, 8, 8))
        self.assertEqual(len(self.hub.call("GET", "/api/insights?weeks=26", token=self.roy)[1]["weeks"]), 26)
        self.assertEqual(self.hub.call("GET", "/api/insights?weeks=2", token="not-a-token")[0], 401)

    def test_the_route_filters_by_permission(self):
        manager = self.hub.call("GET", "/api/insights?weeks=2", token=self.roy)[1]
        member = self.hub.call("GET", "/api/insights?weeks=2", token=self.bob)[1]
        self.assertEqual(([p["member"] for p in manager["people"]], [p["member"] for p in member["people"]]), (["alice", "bob", "cara", "roy"], ["bob"]))
        self.assertEqual(manager["team"], member["team"])


class ArchivedTest(HubTest):
    """A card dropped because it was archived keeps counting in Insights from its change log."""

    def setUp(self):
        super().setUp()
        self.roy = self.hub.member("Roy", "manager,admin")[1]
        self.put(self.alice)  # the first reconcile, before any card: the puts below are not seeds

    def admin(self):
        caller = json.loads((self.hub.data / "members" / "roy.json").read_text())
        return self.server.hub.insights(caller, 2)

    def totals(self):
        return {kind: sum(week[kind] for week in self.admin()["team"]["perWeek"]) for kind in ("opened", "moved", "done")}

    def test_an_archived_card_keeps_counting_but_leaves_the_decision_log(self):
        decision = [{"title": "Ship it", "choice": "yes", "at": None}]
        self.put(self.alice, shared("w1", area="UI"), reconciled=False)
        self.put(self.alice, shared("w1", state="done", area="UI", decisions=decision), reconciled=False)
        self.assertEqual(len(self.admin()["decisions"]), 1)
        self.post(self.alice, {"put": [], "drop": ["w1"], "archived": ["w1"]})
        self.assertEqual({k: v for k, v in self.changes("alice")[-1].items() if k != "at"},
                         {"card": "w1", "removed": True, "archived": True, "sharedUnder": "public"})
        answer = self.admin()
        self.assertEqual(self.totals(), {"opened": 1, "moved": 2, "done": 1})
        self.assertEqual(answer["team"]["medianDaysToDone"], 0.0)
        self.assertEqual(answer["team"]["areas"], [{"area": "UI", "open": 0, "doneInWindow": 1}])
        self.assertEqual(answer["decisions"], [])

    def test_a_private_or_plain_drop_counts_nowhere(self):
        self.put(self.alice, shared("w2", private=True), shared("w3"), reconciled=False)
        self.post(self.alice, {"put": [], "drop": ["w2"], "archived": ["w2", "never-held"]})  # w2 was private
        self.post(self.alice, {"put": [], "drop": ["w3"]})  # deleted, not archived
        self.assertEqual([set(line) for line in self.changes("alice")[-2:]], [{"at", "card", "removed"}] * 2)
        self.assertEqual(self.totals(), {"opened": 0, "moved": 0, "done": 0})

    def test_an_archived_card_follows_the_teams_visibility(self):
        self.put(self.alice, shared("w1", state="done"), reconciled=False)
        self.post(self.alice, {"put": [], "drop": ["w1"], "archived": ["w1"]})
        self.assertEqual(self.totals()["done"], 1)
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=self.roy)
        self.assertEqual(self.totals()["done"], 0)

    def test_archived_must_be_a_list_of_ids(self):
        status, answer = self.hub.call("POST", "/api/cards", {"put": [], "drop": [], "archived": "w1"}, token=self.alice)
        self.assertEqual(status, 400, answer)


class SeedTest(HubTest):
    """Lines of a board's full upload are seeds: they never count as opened, nor in days to done."""

    def card(self, card_id, state="running"):
        return {"id": card_id, "card": shared(card_id, state=state)}

    def test_seeds_are_marked_and_never_open(self):
        self.post(self.alice, {"put": [self.card("w1", "done")], "drop": []})  # alice has not reconciled since the hub started
        self.post(self.alice, {"put": [self.card("w2")], "drop": [], "reconciled": True})
        self.post(self.alice, {"put": [self.card("w3")], "drop": [], "seed": True})  # a full upload of a board already reconciled
        self.post(self.alice, {"put": [self.card("w4")], "drop": []})
        self.post(self.alice, {"put": [self.card("w4", "done")], "drop": []})
        self.assertEqual([line.get("seed") for line in self.changes("alice")], [True, True, True, None, None])
        caller = json.loads((self.hub.data / "members" / "bob.json").read_text())
        answer = self.server.hub.insights(caller, 2)
        totals = {kind: sum(week[kind] for week in answer["team"]["perWeek"]) for kind in ("opened", "moved", "done")}
        self.assertEqual(totals, {"opened": 1, "moved": 5, "done": 2})  # opened: w4; done: w1 (a seed) and w4
        self.assertEqual(answer["team"]["medianDaysToDone"], 0.0)  # w4 only

    def test_the_change_days_default_reaches_26_weeks(self):
        if "RIVER_HUB_CHANGE_DAYS" not in os.environ:
            self.assertEqual(river_hub.CHANGE_DAYS, 190)
        self.assertGreaterEqual(river_hub.CHANGE_DAYS, river_hub.INSIGHTS_WEEKS_MAX * 7 + 6)


class RemovalDropsTest(HubTest):
    def test_a_removed_members_cards_leave_every_viewer_at_once(self):
        roy = self.hub.member("Roy", "admin")[1]
        self.put(self.alice, shared("w1"), shared("w2"), shared("secret", private=True))
        events, _ = self.hub.stream(self.bob, features="cards")
        self.assertEqual(self.hub.call("POST", "/api/remove", {"member": "alice"}, token=roy)[0], 200)
        self.assertTrue(wait_until(lambda: len([e for e in events if e["type"] == "card"]) == 2, 5))
        self.assertEqual([(e["member"], e["card"], e["removed"]) for e in events if e["type"] == "card"], [("alice", "w1", True), ("alice", "w2", True)])
        self.assertEqual([e["card"] for e in self.events("roy", "card")], ["w1", "w2"])


class TrackLimitTest(HubTest):
    limits = {"TRACK_CALLS_PER_HOUR": 3}

    def untrack(self, token):
        return self.hub.call("POST", "/api/untrack", {"member": "alice", "card": "w1", "target": "track-card-alice-w1"}, token=token)[0]

    def test_track_is_limited_per_member_and_untrack_never(self):
        self.put(self.alice, shared("w1"))
        answers = [self.track(self.bob)[0], self.untrack(self.bob), self.untrack(self.bob), self.untrack(self.bob),
                   self.track(self.bob)[0], self.track(self.bob)[0]]
        self.assertEqual(answers, [200] * 6)  # three tracks: the untracks do not count
        status, answer = self.track(self.bob)
        self.assertEqual((status, answer), (429, {"error": "too many track changes, try later"}))
        self.assertEqual(self.untrack(self.bob), 200)
        cara = self.hub.member("Cara")[1]
        self.assertEqual(self.track(cara)[0], 200)  # counted per member


class OfflineCardsTest(HubTest):
    def test_a_restarted_hub_serves_an_offline_members_cards_marked_not_reconciled(self):
        self.put(self.alice, shared("w1"), shared("secret", private=True))
        self.server.hub = river_hub.Hub(self.server.data)  # alice's board has not come back
        listed = self.hub.call("GET", "/api/cards?member=alice", token=self.bob)[1]["cards"]
        self.assertEqual([(card["id"], card["reconciled"]) for card in listed], [("w1", False)])
        roster = {m["id"]: m for m in self.hub.call("GET", "/api/members", token=self.bob)[1]["members"]}
        self.assertEqual((roster["alice"]["cards"], roster["alice"]["reconciled"]), (1, False))
        self.put(self.alice, shared("w1"))  # the reconcile: `cards` to the others, as before
        self.assertEqual([e["member"] for e in self.events("bob", "cards")], ["alice", "alice"])
        listed = self.hub.call("GET", "/api/cards?member=alice", token=self.bob)[1]["cards"]
        self.assertEqual([(card["id"], card["reconciled"]) for card in listed], [("w1", True)])

    def test_a_card_taken_away_after_a_restart_is_told_before_its_owner_has_reconciled(self):
        """A board with an open sharing question does not reconcile, but it takes away."""
        self.put(self.alice, shared("w1"), shared("w2"))
        self.server.hub = river_hub.Hub(self.server.data)
        self.put(self.alice, drop=["w1"], reconciled=False)
        self.assertEqual([(event["card"], event.get("removed")) for event in self.events("bob", "card")], [("w1", True)])
        self.assertEqual(len(self.events("bob", "cards")), 1)  # that of the first upload


if __name__ == "__main__":
    unittest.main()
