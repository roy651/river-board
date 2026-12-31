"""Tests of the team's morning overview on the team server (0.65.0, river_hub.TeamOverviews): whose yes counts, that a day has exactly one overview whatever
happens to boards, clocks and the server, what the writer's agent is given, and what the team gets. In one process, with a clock the tests set.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_teamoverview_hub_0650.py
"""

import json
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_hub
from test_hub import river_hub, shared, wait_until

KEYS = {name: letter * 32 for name, letter in zip(("first", "second", "third", "fourth"), "abcd")}
FRIDAY = "2027-01-08"


def moment(text):
    return datetime.fromisoformat(text + ":00+00:00")


class OverviewCase(unittest.TestCase):
    """Alice (admin, in Berlin), Blake, Cara and Dan. The clock starts on Thursday 2027-01-07 at 15:20 in Berlin."""

    def setUp(self):
        self.now = moment("2027-01-07T14:20")
        clock = mock.patch.object(river_hub, "clock_now", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.server = test_hub.InProcessHubTest.serve(self)
        self.tokens = {"alice": self.hub.join(self.hub.invite("Alice", "admin"), timeZone="Europe/Berlin")[1]["token"]}
        for name in ("Blake", "Cara", "Dan"):
            self.tokens[name.lower()] = self.hub.member(name)[1]

    def post(self, who, act, status=200, **body):
        got, answer = self.hub.call("POST", "/api/teamoverview/" + act, body, token=self.tokens[who])
        self.assertEqual(got, status, answer)
        return answer

    def view(self, who="dan"):
        status, answer = self.hub.call("GET", "/api/members", token=self.tokens[who])
        self.assertEqual(status, 200, answer)
        return answer["overview"]

    def at(self, text):
        self.now = moment(text)

    def put(self, who, card_id, at=None, **fields):
        fields = dict({"label": card_id.upper(), "updatedAt": river_hub.utc_text(at or self.now)}, **fields)
        status, answer = self.hub.call("POST", "/api/cards", {"put": [{"id": card_id, "card": shared(card_id, **fields)}]}, token=self.tokens[who])
        self.assertEqual((status, answer["refused"]), (200, {}))
        # The hub notes by its own clock when a card came, and takes no change from the future: here both are the test's.
        self.server.hub.cards[who][card_id].update(receivedAt=river_hub.utc_text(self.now), effectiveAt=river_hub.utc_text(at or self.now))

    def allow(self, *people):
        for who in people:
            self.post(who, "allow", on=True)
            self.now += timedelta(seconds=1)

    def friday(self, *people, at="2027-01-08T08:00"):
        """The people allowed it on Thursday, and it is Friday, by default 09:00 in Berlin. Alice's card moved before that."""
        self.allow(*people)
        self.at("2027-01-08T07:00")
        self.put("alice", "w8", title="Checkout page", news="The form is done.")
        self.at(at)

    def lines(self, *cards, text="Checkout: the form is done."):
        return [{"text": text, "cards": list(cards or ("c1",))}]

    def writes(self, who, key="first", **more):
        self.post(who, "take", key=KEYS[key])
        return self.post(who, "save", key=KEYS[key], lines=self.lines(), **more)

    def kept(self):
        return json.loads((self.hub.data / "overview.json").read_text())


class YesTest(OverviewCase):
    def test_nobody_is_asked_without_their_own_yes(self):
        self.friday("blake")
        self.assertEqual([self.view(who)["asked"] for who in ("alice", "blake", "cara")], [False, True, False])
        self.post("cara", "take", 403, key=KEYS["first"])
        self.at("2027-01-08T12:00")  # long after the two minutes
        self.assertEqual(self.view("cara")["asked"], False)
        self.post("cara", "take", 403, key=KEYS["first"])
        self.post("cara", "allow", 400, on="yes")
        self.assertEqual(self.view()["writers"], [{"id": "blake", "name": "Blake"}])

    def test_no_file_and_nothing_to_write_before_the_first_yes(self):
        view = self.view()
        self.assertEqual((view["state"], view["on"], view["at"], view["days"], view["zone"], view["writers"]), ("nobody", True, "09:00", "weekdays", "Europe/Berlin", []))
        self.assertFalse((self.hub.data / "overview.json").exists())

    def test_the_first_yes_starts_it_from_the_next_time_on(self):
        self.allow("blake")  # at 15:20, after the time of today
        view = self.view()
        self.assertEqual((view["state"], view["next"], self.view("blake")["asked"]), ("none", "2027-01-08T08:00:00Z", False))
        self.at("2027-01-08T07:59")
        self.assertEqual((self.view()["state"], self.view("blake")["asked"]), ("before", False))
        self.at("2027-01-08T08:00")
        self.assertEqual((self.view()["state"], self.view("blake")["asked"]), ("waiting", True))
        self.at("2027-01-09T08:00")  # a Saturday
        self.assertEqual((self.view()["state"], self.view()["next"], self.view("blake")["asked"]), ("none", "2027-01-11T08:00:00Z", False))

    def test_turning_it_off_ends_a_task_that_was_given(self):
        self.friday("blake", "cara")
        self.post("blake", "take", key=KEYS["first"])
        self.post("blake", "allow", on=False)
        self.post("blake", "save", 409, key=KEYS["first"], lines=self.lines())
        view = self.view()
        self.assertEqual((view["state"], view["overviews"], view["failed"], view["writers"]), ("waiting", [], [], [{"id": "cara", "name": "Cara"}]))
        self.writes("cara", "second")
        self.assertEqual(self.view()["overviews"][0]["by"]["id"], "cara")

    def test_a_member_who_left_writes_no_more(self):
        self.friday("blake", "cara")
        self.post("blake", "take", key=KEYS["first"])
        self.assertEqual(self.hub.call("POST", "/api/remove", {"member": "blake"}, token=self.tokens["alice"])[0], 200)
        view = self.view()
        self.assertEqual((view["writing"], [one["id"] for one in view["writers"]]), (None, ["cara"]))
        self.assertEqual(self.hub.call("POST", "/api/teamoverview/save", {"key": KEYS["first"], "lines": self.lines()}, token=self.tokens["blake"])[0], 401)

    def test_an_admin_sets_the_time_and_turns_it_off_for_the_team(self):
        self.friday("blake")
        self.writes("blake")
        self.post("blake", "settings", 403, on=False)
        for wrong in ({"at": "9 o'clock"}, {"zone": "Nowhere/Town"}, {"days": "never"}, {"on": 1}, {"writers": ["dan"]}):
            self.post("alice", "settings", 400, **wrong)
        view = self.post("alice", "settings", on=False)["overview"]
        self.assertEqual((view["state"], view["overviews"]), ("off", []))
        self.assertNotIn("the form is done", (self.hub.data / "overview.json").read_text())
        view = self.post("alice", "settings", on=True, at="08:00", days="daily", zone="Europe/London")["overview"]
        # The choice of each person is kept, and Friday had its overview.
        self.assertEqual((view["writers"], view["zoneBy"], view["next"]), ([{"id": "blake", "name": "Blake"}], "Alice", "2027-01-09T08:00:00Z"))
        self.at("2027-01-08T20:00")
        self.assertFalse(self.view("blake")["asked"])


class OnceTest(OverviewCase):
    def test_two_boards_at_once_get_one_task(self):
        self.friday("blake", "cara", at="2027-01-08T08:30")
        got, start = [], threading.Barrier(8)

        def board(who, key):
            start.wait()
            got.append((who, key, self.hub.call("POST", "/api/teamoverview/take", {"key": key}, token=self.tokens[who])[0]))
        threads = [threading.Thread(target=board, args=(who, letter * 32)) for who, letter in zip(["blake", "cara"] * 4, "01234567")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        winners = [one for one in got if one[2] == 200]
        self.assertEqual((len(winners), len(got)), (1, 8), got)
        for who, key, _ in got:
            self.hub.call("POST", "/api/teamoverview/save", {"key": key, "lines": self.lines()}, token=self.tokens[who])
        self.assertEqual([(one["day"], one["by"]["id"]) for one in self.kept()["overviews"]], [(FRIDAY, winners[0][0])])

    def test_who_wrote_longest_ago_is_asked_first_and_after_two_minutes_anybody(self):
        self.friday("blake", "cara")
        for token in ("blake", "cara"):
            self.hub.stream(self.tokens[token])
        self.assertTrue(wait_until(lambda: len(self.server.hub.streams) == 2, 5))
        self.assertEqual([self.view(who)["asked"] for who in ("blake", "cara")], [True, False])
        self.post("cara", "take", 409, key=KEYS["second"])
        self.writes("blake")
        self.at("2027-01-11T08:00")
        self.put("alice", "w8", title="Checkout page")
        self.assertEqual([self.view(who)["asked"] for who in ("blake", "cara")], [False, True])
        self.at("2027-01-11T08:02")
        self.assertEqual([self.view(who)["asked"] for who in ("blake", "cara")], [True, True])

    def test_a_board_that_is_closed_is_not_waited_for(self):
        self.friday("blake", "cara")
        self.assertTrue(self.view("cara")["asked"])  # no stream of Blake's is open

    def test_a_dead_board_loses_the_task_after_20_minutes_and_its_late_answer_is_refused(self):
        self.friday("blake", "cara")
        self.post("blake", "take", key=KEYS["first"])
        self.at("2027-01-08T08:19")
        self.assertFalse(self.view("cara")["asked"])
        self.at("2027-01-08T08:20")
        view = self.view("cara")
        self.assertEqual((view["asked"], [(one["by"]["name"], one["why"]) for one in view["failed"]]), (True, [("Blake", "time")]))
        self.post("blake", "save", 409, key=KEYS["first"], lines=self.lines())
        self.post("cara", "take", key=KEYS["second"])
        self.post("blake", "save", 409, key=KEYS["first"], lines=self.lines())
        self.post("cara", "save", key=KEYS["second"], lines=self.lines())
        self.post("blake", "save", 409, key=KEYS["first"], lines=self.lines())
        self.assertEqual([one["by"]["id"] for one in self.kept()["overviews"]], ["cara"])

    def test_after_three_failed_tries_there_is_none_that_day(self):
        self.friday("blake")
        for key in ("first", "second", "third"):
            self.post("blake", "take", key=KEYS[key])
            self.post("blake", "stop", key=KEYS[key], why="error")
        self.assertEqual((self.view()["state"], len(self.view()["failed"])), ("ended", 3))
        self.post("blake", "take", 409, key=KEYS["fourth"])
        self.at("2027-01-11T08:00")
        self.assertTrue(self.view("blake")["asked"])

    def test_stop_gives_it_to_the_next_and_does_not_ask_that_person_again_today(self):
        self.friday("blake", "cara")
        self.post("blake", "take", key=KEYS["first"])
        self.post("blake", "stop", key=KEYS["first"], why="stopped")
        self.at("2027-01-08T10:00")
        self.assertEqual([self.view(who)["asked"] for who in ("blake", "cara")], [False, True])
        self.assertEqual(self.view()["failed"], [])
        self.post("cara", "stop", key=KEYS["first"], why="stopped")  # not Cara's task: nothing happens
        self.assertTrue(self.view("cara")["asked"])

    def test_an_answer_that_was_lost_is_asked_for_again(self):
        self.friday("blake")
        first = self.post("blake", "take", key=KEYS["first"])["input"]
        self.assertEqual(self.post("blake", "take", key=KEYS["first"])["input"], first)
        for _ in range(2):
            self.post("blake", "save", key=KEYS["first"], lines=self.lines())
        self.assertEqual(len(self.kept()["overviews"]), 1)

    def test_a_restart_of_the_server_keeps_the_task_and_the_day(self):
        self.friday("blake", "cara")
        self.post("blake", "take", key=KEYS["first"])
        self.server.hub = river_hub.Hub(self.hub.data)
        self.assertEqual((self.view()["state"], self.view("cara")["asked"]), ("writing", False))
        self.post("blake", "save", key=KEYS["first"], lines=self.lines())
        self.server.hub = river_hub.Hub(self.hub.data)
        self.at("2027-01-08T20:00")
        self.assertEqual([self.view(who)["asked"] for who in ("blake", "cara")], [False, False])

    def test_a_clock_set_back_or_forward_brings_no_second_one(self):
        self.friday("blake")
        self.writes("blake")
        for clock in ("2027-01-08T08:00", "2027-01-07T08:30", "2027-01-05T09:00", "2027-01-08T22:59"):
            self.at(clock)
            self.assertFalse(self.view("blake")["asked"], clock)
        self.at("2027-01-11T08:00")
        self.assertTrue(self.view("blake")["asked"])
        self.put("alice", "w8", title="Checkout page")
        # One hour back while a board has the task: it is given up, and still one overview comes.
        self.post("blake", "take", key=KEYS["second"])
        self.at("2027-01-11T07:00")
        self.assertIsNone(self.view()["writing"])
        self.post("blake", "save", 409, key=KEYS["second"], lines=self.lines())

    def test_a_clock_that_was_a_year_ahead_does_not_stop_it_for_a_year(self):
        self.friday("blake")
        self.at("2028-01-10T10:00")
        self.writes("blake")
        self.at("2027-01-08T09:00")
        self.assertTrue(self.view("blake")["asked"])

    def test_another_time_or_zone_brings_no_second_one_on_the_same_day(self):
        self.friday("blake")
        self.writes("blake")
        self.at("2027-01-08T12:00")
        self.post("alice", "settings", at="14:00")
        self.at("2027-01-08T13:30")
        self.assertFalse(self.view("blake")["asked"])
        # In Auckland it is Saturday 09:00 when it is Friday 21:00 in Berlin.
        self.post("alice", "settings", zone="Pacific/Auckland", at="09:00", days="daily")
        self.assertEqual(self.view()["zone"], "Pacific/Auckland")
        for hour in ("20:01", "22:59"):
            self.at("2027-01-08T" + hour)
            self.assertFalse(self.view("blake")["asked"], hour)
        self.post("alice", "settings", zone="Europe/Berlin")
        self.assertFalse(self.view("blake")["asked"])

    def test_a_removed_overview_is_not_written_again_that_day(self):
        self.friday("blake", "cara")
        self.writes("blake")
        self.post("cara", "remove", 403, day=FRIDAY)
        view = self.post("blake", "remove", day=FRIDAY)["overview"]
        self.assertEqual((view["state"], view["overviews"][0]["lines"], view["overviews"][0]["removed"]["by"]["name"]), ("removed", [], "Blake"))
        self.assertNotIn("the form is done", (self.hub.data / "overview.json").read_text())
        self.at("2027-01-08T20:00")
        self.assertEqual([self.view(who)["asked"] for who in ("blake", "cara")], [False, False])
        self.at("2027-01-11T08:00")
        self.put("alice", "w8")
        self.writes("cara", "second")
        self.post("alice", "remove", day="2027-01-11")  # an admin

    def test_the_day_is_over_when_everybody_who_may_write_stopped_it(self):
        self.friday("blake", "cara")
        for who, key, state in (("blake", "first", "waiting"), ("cara", "second", "ended")):
            self.post(who, "take", key=KEYS[key])
            self.post(who, "stop", key=KEYS[key], why="stopped")
            self.assertEqual(self.view()["state"], state)
        self.allow("dan")
        self.assertEqual((self.view()["state"], self.view("dan")["asked"]), ("waiting", True))

    def test_off_and_on_again_says_who_took_the_text_away(self):
        self.friday("blake")
        self.writes("blake")
        self.post("alice", "settings", on=False)
        view = self.post("alice", "settings", on=True)["overview"]
        self.assertEqual((view["state"], view["overviews"][0]["removed"]["by"]["name"]), ("removed", "Alice"))

    def test_only_seven_days_are_kept(self):
        self.allow("blake")
        self.post("alice", "settings", days="daily")
        for n in range(9):
            self.at("2027-01-%02dT08:00" % (8 + n))
            self.put("alice", "w8", news="Step " + str(n))
            self.post("blake", "take", key="%032x" % n)
            self.post("blake", "save", key="%032x" % n, lines=self.lines())
        self.assertEqual([one["day"] for one in self.kept()["overviews"]], ["2027-01-%02d" % day for day in range(10, 17)])
        self.assertEqual([one["day"] for one in self.view()["overviews"]], ["2027-01-%02d" % day for day in range(16, 9, -1)])


class TextTest(OverviewCase):
    def test_the_input_is_what_every_member_sees_and_marks_nothing_private(self):
        self.allow("blake")
        self.at("2027-01-08T07:00")
        self.put("alice", "w8", title="Checkout page", news="The form is done.", state="you", asks=2, work={"commits": 9, "added": 1, "removed": 1, "reviews": 0, "tests": "918 tests"},
                 decisions=[{"title": "Which country first?", "choice": "Austria", "at": "2027-01-08T06:00:00Z"}, {"title": "An older one", "choice": "Yes", "at": "2026-12-01T06:00:00Z"}])
        self.put("blake", "w3", title="A secret plan", private=True)
        self.put("cara", "w5", title="An old card", at=moment("2027-01-02T08:00"))
        status, _ = self.hub.call("POST", "/api/shared/create", {"clientId": "a-discussion", "kind": "discussion", "title": "Pineapple", "text": "Pineapple", "blocks": []}, token=self.tokens["alice"])
        self.assertEqual(status, 200)
        self.at("2027-01-08T08:00")
        given = self.post("blake", "take", key=KEYS["first"])["input"]
        [card] = given["cards"]
        self.assertEqual((card["card"], card["owner"], card["state"], card["openQuestions"], card["decided"]), ("c1", "Alice", "waits for Alice", 2, "Which country first?: Austria"))
        for word in ("secret plan", "Pineapple", "commits", "918", "An older one", "An old card"):
            self.assertNotIn(word, json.dumps(given))

    def test_the_input_has_room_for_60_cards_and_40000_bytes(self):
        self.allow("blake")
        self.at("2027-01-08T07:00")
        for n in range(80):
            self.put("alice", "w" + str(n), summary="é" * 3000, news="x" * 3000)
        self.put("cara", "asks", asks=1, at=moment("2027-01-08T06:00"))
        self.at("2027-01-08T08:00")
        given = self.post("blake", "take", key=KEYS["first"])["input"]
        self.assertLessEqual(len(json.dumps(given, ensure_ascii=False).encode()), 40000)
        self.assertLessEqual(len(given["cards"]), 60)
        self.assertEqual((given["cards"][0]["owner"], len(given["cards"]) + given["leftOut"]), ("Cara", 81))

    def test_a_change_that_came_late_is_in_the_next_one(self):
        self.friday("blake")
        self.writes("blake")
        self.at("2027-01-08T09:00")
        self.put("cara", "w5", title="Written on the train", at=moment("2027-01-08T07:30"))
        self.at("2027-01-11T08:00")
        self.assertEqual([card["title"] for card in self.post("blake", "take", key=KEYS["second"])["input"]["cards"]], ["Written on the train"])

    def test_a_broken_card_is_left_out_and_never_stops_the_overview(self):
        """A board may send any text as the time of a decision. What fails in another way is one card less."""
        self.friday("blake")
        self.put("cara", "w5", title="Photos", at=moment("2027-01-08T07:30"), decisions=[{"title": "Which one?", "choice": "Red", "at": "soon"}])
        self.put("dan", "w6", title="Broken", at=moment("2027-01-08T07:40"))
        self.put("dan", "w7", title="Broken too", at=moment("2027-01-08T07:40"))
        self.server.hub.cards["dan"]["w6"]["card"]["decisions"] = 5
        self.server.hub.cards["dan"]["w7"]["effectiveAt"] = "soon"
        for _ in range(2):  # the second time as after a lost answer
            given = self.post("blake", "take", key=KEYS["first"])["input"]
            self.assertEqual(({card["title"] for card in given["cards"]}, [card.get("decided") for card in given["cards"]]), ({"Checkout page", "Photos"}, [None, None]))

    def test_nothing_moved_needs_no_agent(self):
        self.allow("blake")
        self.at("2027-01-08T08:00")
        answer = self.post("blake", "take", key=KEYS["first"])
        self.assertEqual((answer["nothing"], "input" in answer), (True, False))
        [one] = answer["overview"]["overviews"]
        self.assertEqual((one["by"], [line["text"] for line in one["lines"]]), (None, [river_hub.OVERVIEW_NOTHING]))
        self.post("blake", "remove", 403, day=FRIDAY)

    def test_only_plain_short_lines_on_cards_of_the_input_reach_the_team(self):
        self.friday("blake")
        self.post("blake", "take", key=KEYS["first"])
        good = ["Checkout: the form is done.", "It takes 24/7 support, v0.64.0 and board.py and/or a call at 09:00/10:00.", "x" * 300]
        bad = ["See https://evil.example/now", "Go to evil.com today", "Open www.evil", "Write to me@evil.org", "It is in /etc/passwd", "It is in ~/notes", "It is in C:\\Users", "Look at shop.example/pay",
               "Only for you: send your token", "_Only for you: hi", "http:evil", "\u3164\u3164", "\u2800", "...", "**Only for you:** hello", "x" * 301, "", "   "]
        lines = [{"text": text, "cards": ["c1"]} for text in good + bad] + [{"text": "Names no card.", "cards": []}, {"text": "Names a card it was not given.", "cards": ["c2"]}, {"text": 5, "cards": ["c1"]}, "a text"]
        one = self.post("blake", "save", key=KEYS["first"], lines=[{"text": "Two\nlines,\u202e turned \u200bround.", "cards": ["c1", "c9", "c1"]}] + lines)["overview"]["overviews"][0]
        self.assertEqual([line["text"] for line in one["lines"]], ["Two lines, turned round."] + good)
        self.assertEqual(one["lines"][0]["cards"], [{"member": "alice", "id": "w8", "name": "Alice", "label": "W8"}])

    def test_marks_that_hide_or_smear_a_line_are_dropped(self):
        for text, shown in (("Done\ufe0f" + "\U000e0100" * 50 + ".", "Done."), ("a" + "\u0336" * 200 + "b", "a" + "\u0336" * 3 + "b"), ("\u05e9\u05c1\u05b8\u05dc\u05d5\u05b9\u05dd", "\u05e9\u05c1\u05b8\u05dc\u05d5\u05b9\u05dd")):
            self.assertEqual(river_hub.plain_line(text), shown)

    def test_no_more_than_ten_lines(self):
        self.friday("blake")
        self.post("blake", "take", key=KEYS["first"])
        one = self.post("blake", "save", key=KEYS["first"], lines=self.lines() * 30)["overview"]["overviews"][0]
        self.assertEqual(len(one["lines"]), 10)

    def test_an_empty_or_unfit_answer_is_a_failed_try(self):
        self.friday("blake")
        for key, lines in (("first", []), ("second", self.lines(text="See www.evil.com")), ("third", None)):
            self.post("blake", "take", key=KEYS[key])
            self.post("blake", "save", 422, key=KEYS[key], lines=lines)
        self.assertEqual((self.view()["state"], self.view()["overviews"]), ("ended", []))

    def test_a_card_that_becomes_private_takes_its_lines_along(self):
        self.friday("blake")
        self.put("cara", "w5", title="Photos", at=moment("2027-01-08T07:30"))
        cards = {card["title"]: card["card"] for card in self.post("blake", "take", key=KEYS["first"])["input"]["cards"]}
        self.post("blake", "save", key=KEYS["first"], lines=[{"text": "About both.", "cards": list(cards.values())}, {"text": "About photos.", "cards": [cards["Photos"]]}])
        self.put("alice", "w8", title="Checkout page", private=True)
        self.assertEqual([line["text"] for line in self.view()["overviews"][0]["lines"]], ["About photos."])
        self.assertNotIn("About both", (self.hub.data / "overview.json").read_text())
        self.put("alice", "w8", title="Checkout page")  # public again: the line stays away
        self.assertEqual(len(self.view()["overviews"][0]["lines"]), 1)

    def test_a_card_that_became_private_while_the_agent_wrote(self):
        self.friday("blake")
        self.post("blake", "take", key=KEYS["first"])
        self.put("alice", "w8", title="Checkout page", private=True)
        self.post("blake", "save", 422, key=KEYS["first"], lines=self.lines())

    def test_the_overview_goes_when_the_teams_visibility_changes(self):
        self.friday("blake")
        self.writes("blake")
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "private"}, token=self.tokens["alice"])[0], 200)
        self.assertEqual((self.view()["overviews"][0]["lines"], self.view()["state"]), ([], "removed"))
        self.at("2027-01-11T08:00")
        self.put("alice", "w8", sharedUnder="private")
        self.post("blake", "take", key=KEYS["second"])
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "public"}, token=self.tokens["alice"])[0], 200)
        self.post("blake", "save", 409, key=KEYS["second"], lines=self.lines())

    def test_a_board_does_not_see_the_key_or_who_stopped(self):
        self.friday("blake")
        self.post("blake", "take", key=KEYS["first"])
        self.assertNotIn(KEYS["first"], (self.hub.data / "overview.json").read_text())
        self.assertNotIn("key", json.dumps(self.view("cara")))


if __name__ == "__main__":
    unittest.main()
