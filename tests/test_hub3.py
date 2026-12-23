"""Tests for the hub's card events, event log trim and tracks (river_hub.py, team phase 3), on loopback.

Run from the plugin folder:
  python3 -m unittest tests.test_hub3
"""

import json
import os
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_hub  # noqa: E402
from test_hub import HubFixture, iso, river_hub, shared, wait_until  # noqa: E402


class HubTest(unittest.TestCase):
    """A hub served in this process (test_hub's InProcessHubTest.serve), so a test can lower limits and restart it."""

    serve = test_hub.InProcessHubTest.serve

    def setUp(self):
        self.server = self.serve()
        self.alice = self.hub.member("Alice")[1]
        self.bob = self.hub.member("Bob")[1]

    def put(self, token, *cards, drop=(), reconciled=True):
        status, answer = self.hub.call("POST", "/api/cards", {"put": [{"id": c["id"], "card": c} for c in cards], "drop": list(drop),
                                                               "reconciled": reconciled}, token=token)
        self.assertEqual(status, 200, answer)
        return answer

    def events(self, member_id, *kinds):
        """The member's logged events of these kinds, read from its log file."""
        path = self.hub.data / "events" / (member_id + ".jsonl")
        found = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [event for event in found if event["type"] in kinds]

    def track(self, token, card="w1", kind="any", target="track-card-alice-w1", **extra):
        return self.hub.call("POST", "/api/track", {"member": "alice", "card": card, "target": target, "filter": dict({"kind": kind}, **extra)}, token=token)

    def tracked(self, member_id="bob"):
        return [event["why"] for event in self.events(member_id, "tracked")]


class ListHashTest(HubTest):
    def test_list_carries_the_owners_hash(self):
        self.put(self.alice, shared("w1", news="first"), shared("w2"))
        mine = self.hub.call("GET", "/api/cards/mine", token=self.alice)[1]["cards"]
        listed = self.hub.call("GET", "/api/cards?member=alice", token=self.bob)[1]["cards"]
        self.assertEqual({card["id"]: card["hash"] for card in listed}, mine)
        self.assertEqual(len(mine), 2)


class CardEventTest(HubTest):
    def setUp(self):
        super().setUp()
        self.cara = self.hub.member("Cara")[1]
        self.w1 = shared("w1")
        self.put(self.alice, self.w1)  # the first reconcile: `cards`, no `card`

    def test_changed_put_goes_to_every_viewer_not_the_owner(self):
        answer = self.put(self.alice, shared("w1", news="changed"))
        wanted = [{"type": "card", "member": "alice", "card": "w1", "hash": answer["hashes"]["w1"]}]
        for member_id in ("bob", "cara"):
            self.assertEqual([{k: e[k] for k in ("type", "member", "card", "hash")} for e in self.events(member_id, "card")], wanted)
            self.assertEqual(set(self.events(member_id, "card")[0]), {"type", "member", "card", "hash", "at", "seq"})  # no form
        self.assertEqual(self.events("alice", "card", "cards"), [])

    def test_unchanged_put_sends_nothing(self):
        self.put(self.alice, self.w1)  # the same form: a new one has the time of now
        self.assertEqual(self.events("bob", "card"), [])

    def test_drop_sends_removed(self):
        self.put(self.alice, drop=["w1", "never-held"])
        self.assertEqual([(e["card"], e.get("removed"), "hash" in e) for e in self.events("bob", "card")], [("w1", True, False)])
        self.assertEqual(self.events("alice", "card"), [])

    def test_a_card_nobody_may_see_sends_nothing_and_one_made_private_is_removed(self):
        self.put(self.alice, shared("secret", private=True), shared("secret2", private=True))
        self.put(self.alice, shared("secret", private=True, news="still private"), drop=["secret2"])
        self.assertEqual(self.events("bob", "card"), [])
        self.put(self.alice, shared("w1", private=True))
        self.assertEqual([(e["card"], e.get("removed")) for e in self.events("bob", "card")], [("w1", True)])

    def test_a_put_after_a_team_switch_shows_the_card_again(self):
        roy = self.hub.member("Roy", "admin")[1]
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.hub.call("POST", "/api/team", {"visibility": "public"}, token=roy)
        answer = self.put(self.alice, shared("w1"))  # the same form, put again after the switch there and back
        self.assertEqual([(e["card"], e.get("hash")) for e in self.events("bob", "card")], [("w1", answer["hashes"]["w1"])])


class CardsEventTest(HubTest):
    def test_reconcile_after_a_restart_sends_cards_to_the_others(self):
        self.put(self.alice, shared("w1"))
        self.assertEqual([(e["type"], e["member"]) for e in self.events("bob", "cards")], [("cards", "alice")])
        self.server.hub = river_hub.Hub(self.server.data)
        self.put(self.alice, reconciled=False)
        self.assertEqual(len(self.events("bob", "cards")), 1)  # not reconciled yet
        self.put(self.alice, shared("w1"))
        self.assertEqual([e["member"] for e in self.events("bob", "cards")], ["alice", "alice"])
        self.assertEqual(self.events("bob", "card"), [])
        self.assertEqual(self.events("alice", "cards"), [])


class TrimFixture(HubTest):
    """Notes to Bob and a hub restarted after his log has aged."""

    def send(self, n):
        status, answer = self.hub.call("POST", "/api/send", {"clientId": "note000" + str(n), "to": ["bob"], "text": "note " + str(n)}, token=self.alice)
        self.assertEqual(status, 200, answer)

    def age_bob_log(self, count):
        """Makes bob's first `count` events 40 days old; the first loses its own `at`, as a note event logged before
        the hub stamped every event, so its note's time counts."""
        path = self.hub.data / "events" / "bob.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines()]
        old = iso(datetime.now(timezone.utc) - timedelta(days=40))
        for n, event in enumerate(events[:count]):
            event["at"] = old
            if n == 0:
                del event["at"]
                event["note"]["at"] = old
        path.write_text("".join(json.dumps(event) + "\n" for event in events))

    def trimmed(self):
        """Bob's three notes, the first two aged, on a hub restarted on the same folder (the trim at start)."""
        for n in range(3):
            self.send(n)
        self.age_bob_log(2)
        self.server.hub = river_hub.Hub(self.server.data)


class TrimTest(TrimFixture):
    def test_start_drops_old_events_keeps_notes_and_numbers_rise(self):
        self.trimmed()
        path = self.hub.data / "events" / "bob.jsonl"
        self.assertEqual([json.loads(line)["seq"] for line in path.read_text().splitlines()], [3])
        self.assertEqual(len(list((self.hub.data / "notes").glob("*.json"))), 3)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.send(3)
        self.assertEqual([json.loads(line)["seq"] for line in path.read_text().splitlines()], [3, 4])

    def test_reconnect_from_before_the_oldest_kept_event_gets_resync_first(self):
        self.trimmed()
        events, _ = self.hub.stream(self.bob, last=1, features="cards")
        self.assertTrue(wait_until(lambda: len(events) == 2, 5))
        self.assertEqual([(e["type"], e["seq"]) for e in events], [("resync", 2), ("note", 3)])
        self.assertEqual(self.events("bob", "resync"), [])  # sent, not logged

    def test_reconnect_from_a_kept_event_gets_no_resync(self):
        self.trimmed()
        events, _ = self.hub.stream(self.bob, last=2)
        self.assertTrue(wait_until(lambda: len(events) == 1, 5))
        self.send(3)
        self.assertTrue(wait_until(lambda: len(events) == 2, 5))
        self.assertEqual([(e["type"], e["seq"]) for e in events], [("note", 3), ("note", 4)])

    def test_untimed_event_stops_the_trim(self):
        for n in range(2):
            self.send(n)
        path = self.hub.data / "events" / "bob.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines()]
        del events[0]["at"], events[0]["note"]["at"]
        events[1]["at"] = iso(datetime.now(timezone.utc) - timedelta(days=40))
        path.write_text("".join(json.dumps(event) + "\n" for event in events))
        self.server.hub = river_hub.Hub(self.server.data)
        self.assertEqual(len(path.read_text().splitlines()), 2)


class PeriodicTrimTest(unittest.TestCase):
    """The trim's two settings come from the environment, read at the hub's start, as RIVER_HUB_PING_SECONDS is."""

    def test_trim_runs_again_after_its_period(self):
        settings = {"RIVER_HUB_EVENT_DAYS": str(1 / 86400), "RIVER_HUB_TRIM_SECONDS": "0.5"}  # events live 1 s
        with mock.patch.dict(os.environ, settings):
            hub = HubFixture(self).start()
        alice, bob = hub.member("Alice")[1], hub.member("Bob")[1]
        hub.call("POST", "/api/send", {"clientId": "periodic1", "to": ["bob"], "text": "one"}, token=alice)
        path = hub.data / "events" / "bob.jsonl"
        self.assertEqual(len(path.read_text().splitlines()), 1)
        time.sleep(1.6)
        hub.call("GET", "/api/me", token=bob)  # the first request after the period trims
        self.assertEqual(path.read_text(), "")
        hub.call("POST", "/api/send", {"clientId": "periodic2", "to": ["bob"], "text": "two"}, token=alice)
        self.assertEqual([json.loads(line)["seq"] for line in path.read_text().splitlines()], [2])


class OldBoardStreamTest(TrimFixture):
    def test_a_board_without_the_cards_feature_gets_none_of_the_new_kinds(self):
        self.trimmed()
        old, _ = self.hub.stream(self.bob, last=1)
        new, _ = self.hub.stream(self.bob, last=1, features="cards")
        self.put(self.alice, shared("w1"))  # the reconcile after the restart: `cards`
        self.put(self.alice, shared("w1", news="changed"))  # `card`
        self.send(3)
        self.assertTrue(wait_until(lambda: len(new) == 5, 5))
        self.assertEqual([e["type"] for e in new], ["resync", "note", "cards", "card", "note"])
        self.assertTrue(wait_until(lambda: [e["type"] for e in old].count("note") == 2, 5))
        self.assertEqual([e["type"] for e in old], ["note", "note"])


class OldBoardTrackStreamTest(HubTest):
    def note(self, sender, to, n):
        status, answer = self.hub.call("POST", "/api/send", {"clientId": "mark000" + str(n), "to": [to], "text": "mark"}, token=sender)
        self.assertEqual(status, 200, answer)

    def test_a_board_without_the_cards_feature_gets_no_tracked_or_trackers(self):
        self.put(self.alice, shared("w1"))
        alice_old, _ = self.hub.stream(self.alice)
        bob_old, _ = self.hub.stream(self.bob)
        alice_new, _ = self.hub.stream(self.alice, features="cards")
        bob_new, _ = self.hub.stream(self.bob, features="cards")
        self.track(self.bob)  # `trackers` to Alice
        self.put(self.alice, shared("w1", state="idle"))  # `card` and `tracked` to Bob
        self.note(self.bob, "alice", 1)
        self.note(self.alice, "bob", 2)
        self.assertTrue(wait_until(lambda: "note" in [e["type"] for e in alice_new], 5))
        self.assertEqual([e["type"] for e in alice_new], ["trackers", "note"])
        self.assertTrue(wait_until(lambda: "note" in [e["type"] for e in bob_new], 5))
        self.assertEqual([e["type"] for e in bob_new][-3:], ["card", "tracked", "note"])
        self.assertTrue(wait_until(lambda: "note" in [e["type"] for e in alice_old], 5))
        self.assertTrue(wait_until(lambda: "note" in [e["type"] for e in bob_old], 5))
        self.assertEqual([e["type"] for e in alice_old], ["note"])
        self.assertEqual([e["type"] for e in bob_old], ["note"])


class TrackRouteTest(HubTest):
    def setUp(self):
        super().setUp()
        self.put(self.alice, shared("w1"), shared("w2"), shared("secret", private=True))

    def test_track_answers(self):
        self.assertEqual(self.track(self.bob, card="nope")[0], 404)
        self.assertEqual(self.track(self.bob, card="secret")[0], 404)
        self.assertEqual(self.hub.call("POST", "/api/track", {"member": "nobody", "card": "w1", "target": "t", "filter": {"kind": "any"}}, token=self.bob)[0], 404)
        for bad in ({"kind": "everything"}, {"kind": "phrase"}, {"kind": "phrase", "phrase": " "}, {"kind": "phrase", "phrase": "x" * 101}):
            status, answer = self.hub.call("POST", "/api/track", {"member": "alice", "card": "w1", "target": "t", "filter": bad}, token=self.bob)
            self.assertEqual(status, 400, (bad, answer))
        self.assertEqual(self.hub.call("POST", "/api/track", {"member": "alice", "card": "w1", "target": "../x", "filter": {"kind": "any"}}, token=self.bob)[0], 400)
        self.assertEqual(self.track(self.bob, kind="phrase", phrase="x" * 100), (200, {"ok": True}))
        self.assertEqual(self.hub.call("GET", "/api/tracks", token=self.alice)[1], {"tracks": []})

    def test_repeat_replaces_the_filter(self):
        self.track(self.bob, kind="state")
        since = self.hub.call("GET", "/api/tracks", token=self.bob)[1]["tracks"][0]["since"]
        self.assertEqual(self.track(self.bob, kind="phrase", phrase="Kafka")[0], 200)
        self.assertEqual(self.hub.call("GET", "/api/tracks", token=self.bob)[1]["tracks"],
                         [{"member": "alice", "card": "w1", "target": "track-card-alice-w1", "filter": {"kind": "phrase", "phrase": "Kafka"}, "since": since}])
        stored = json.loads((self.hub.data / "tracks" / "bob.json").read_text())
        self.assertEqual(len(stored), 1)

    def test_cap_and_untrack(self):
        with mock.patch.object(river_hub, "TRACKS_MAX", 2):
            self.assertEqual(self.track(self.bob, card="w1")[0], 200)
            self.assertEqual(self.track(self.bob, card="w2")[0], 200)
            status, answer = self.track(self.bob, card="w1", target="another")
            self.assertEqual((status, answer["error"]), (409, "a member tracks at most 2 cards"))
            self.assertEqual(self.track(self.bob, card="w1", kind="done")[0], 200)  # a repeat at the cap replaces
        untrack = {"member": "alice", "card": "w1", "target": "track-card-alice-w1"}
        self.assertEqual(self.hub.call("POST", "/api/untrack", untrack, token=self.bob), (200, {"ok": True}))
        self.assertEqual(self.hub.call("POST", "/api/untrack", untrack, token=self.bob), (200, {"ok": True}))
        self.assertEqual([t["card"] for t in self.hub.call("GET", "/api/tracks", token=self.bob)[1]["tracks"]], ["w2"])
        self.hub.call("POST", "/api/untrack", dict(untrack, card="w2", target="track-card-alice-w1"), token=self.bob)
        self.assertFalse((self.hub.data / "tracks" / "bob.json").exists())

    def test_tracks_survive_a_restart(self):
        self.track(self.bob)
        self.server.hub = river_hub.Hub(self.server.data)
        self.put(self.alice, shared("w1", state="idle"))
        self.assertEqual(self.tracked(), ["state"])


class MatchTest(HubTest):
    def setUp(self):
        super().setUp()
        self.put(self.alice, shared("w1", news="started"))

    def test_each_why_with_an_any_track(self):
        self.track(self.bob)
        decision = {"title": "Kafka size", "choice": "4 MB", "at": None}
        self.put(self.alice, shared("w1", news="started", state="blocked"))
        self.put(self.alice, shared("w1", news="started", state="blocked", decisions=[decision]))
        self.put(self.alice, shared("w1", news="moving on", state="blocked", decisions=[decision]))
        self.put(self.alice, shared("w1", news="moving on", state="done", decisions=[decision]))
        self.assertEqual(self.tracked(), ["state", "decision", "any", "done"])
        last = self.events("bob", "tracked")[-1]
        self.assertEqual({k: last[k] for k in ("member", "card", "target")}, {"member": "alice", "card": "w1", "target": "track-card-alice-w1"})
        self.assertEqual(last["head"], {"label": "W1", "title": "A card", "state": "done", "news": "moving on", "next": None})

    def test_phrase_counts_once_it_appears(self):
        self.track(self.bob, kind="phrase", phrase="KAFKA")
        self.put(self.alice, shared("w1", news="started", next="raise the kafka limit"))
        self.put(self.alice, shared("w1", news="Kafka at 4 MB", next=None))  # in the old next already: no event
        self.put(self.alice, shared("w1", news="done with it"))
        self.put(self.alice, shared("w1", news="kafka again"))
        self.assertEqual(self.tracked(), ["phrase", "phrase"])

    def test_a_state_track_ignores_news_but_gets_done(self):
        self.track(self.bob, kind="state")
        self.put(self.alice, shared("w1", news="something new"))
        self.put(self.alice, shared("w1", news="something new", decisions=[{"title": "t", "choice": "c", "at": None}]))
        self.assertEqual(self.tracked(), [])
        self.put(self.alice, shared("w1", news="something new", state="idle"))
        self.track(self.bob, kind="decision")  # a done-only change still comes through any filter
        self.put(self.alice, shared("w1", news="something new", state="done"))
        self.assertEqual(self.tracked(), ["state", "done"])

    def test_one_event_per_put(self):
        self.track(self.bob)
        self.put(self.alice, shared("w1", news="all at once", state="blocked", decisions=[{"title": "t", "choice": "c", "at": None}]))
        self.assertEqual(self.tracked(), ["state"])

    def test_unchanged_put_and_a_followed_team_switch_are_not_news(self):
        roy = self.hub.member("Roy", "admin")[1]
        at = iso(datetime.now(timezone.utc))  # one time for every put: a new second between them would be news
        self.put(self.alice, shared("w1", news="started", updatedAt=at))
        self.track(self.bob)
        self.put(self.alice, shared("w1", news="started", updatedAt=at))
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.put(self.alice, shared("w1", news="started", updatedAt=at, sharedUnder="private"))
        self.assertEqual(self.tracked(), [])
        self.assertEqual(len(self.hub.call("GET", "/api/tracks", token=self.bob)[1]["tracks"]), 1)


    def test_a_change_put_under_the_old_visibility_still_counts_after_the_switch(self):
        roy = self.hub.member("Roy", "admin")[1]
        self.track(self.bob, kind="done")
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.put(self.alice, shared("w1", news="started", state="done"))  # before the board follows the switch: hidden
        self.assertEqual(self.tracked(), [])
        self.put(self.alice, shared("w1", news="started", state="done", sharedUnder="private"))
        self.assertEqual(self.tracked(), ["done"])

    def test_the_form_a_track_was_matched_against_survives_a_restart(self):
        roy = self.hub.member("Roy", "admin")[1]
        self.track(self.bob, kind="state")
        self.hub.call("POST", "/api/team", {"visibility": "private"}, token=roy)
        self.put(self.alice, shared("w1", news="started", state="blocked"))  # hidden
        self.server.hub = river_hub.Hub(self.server.data)
        self.put(self.alice, shared("w1", news="started", state="blocked", sharedUnder="private"))
        self.assertEqual(self.tracked(), ["state"])

class EndedTest(HubTest):
    def setUp(self):
        super().setUp()
        self.put(self.alice, shared("w1"))
        self.track(self.bob)

    def assert_ended(self):
        ended = self.events("bob", "tracked")
        self.assertEqual([(e["why"], e["target"], "head" in e) for e in ended], [("ended", "track-card-alice-w1", False)])
        self.assertEqual(self.hub.call("GET", "/api/tracks", token=self.bob)[1], {"tracks": []})

    def test_drop_ends_the_track(self):
        self.put(self.alice, drop=["w1"])
        self.assert_ended()

    def test_a_card_made_private_ends_the_track(self):
        self.put(self.alice, shared("w1", private=True))
        self.assert_ended()

    def test_the_owners_removal_ends_the_track(self):
        self.assertEqual(self.hub.call("POST", "/api/leave", {}, token=self.alice)[0], 200)
        self.assert_ended()

    def test_the_trackers_removal_deletes_its_tracks(self):
        river_hub.remove_member(self.hub.data, "bob")
        self.hub.call("GET", "/api/me", token=self.alice)  # the next request settles the removal
        self.assertFalse((self.hub.data / "tracks" / "bob.json").exists())
        self.assertEqual(self.server.hub.tracks, {})
        self.assertEqual([e["names"] for e in self.events("alice", "trackers")], [["Bob"], []])


class TrackersTest(HubTest):
    def test_owner_is_told_each_change_of_its_cards_trackers(self):
        cara = self.hub.member("Cara")[1]
        self.put(self.alice, shared("w1"))
        self.track(self.bob)
        self.track(cara)
        self.track(self.bob, kind="done")  # a new filter, the same trackers: nothing
        self.track(self.bob, target="blocked-card")  # a second track of Bob's on it: the same trackers
        self.hub.call("POST", "/api/untrack", {"member": "alice", "card": "w1", "target": "track-card-alice-w1"}, token=self.bob)
        self.hub.call("POST", "/api/untrack", {"member": "alice", "card": "w1", "target": "blocked-card"}, token=self.bob)
        self.put(self.alice, drop=["w1"])
        self.assertEqual([(e["card"], e["names"]) for e in self.events("alice", "trackers")],
                         [("w1", ["Bob"]), ("w1", ["Bob", "Cara"]), ("w1", ["Cara"]), ("w1", [])])
        self.assertEqual(self.tracked("cara"), ["ended"])


if __name__ == "__main__":
    unittest.main()
