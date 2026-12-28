"""Tests of private boards (board_private.py) on the board's store: a card on one has the tick from its first moment, whoever writes it, and only the
person's press takes the board's tick off again. The board's team link alone, with a real store and a stand-in for the team's server.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_private_boards_0600.py
"""

import json
import unittest
from datetime import datetime, timezone
from unittest import mock

import test_private_stays_0590
import board_areas
import board_cards
import board_platform
import board_private
import board_server
import board_team
from board_cards import Refused

OWN, BY_BOARD, NONE = (True, None), (True, "board"), (None, None)
STAYS = "It was on the board %s that only you see, and is not any more. It stays private."


class BoardsCase(test_private_stays_0590.LinkCase):
    """The home session runs the boards Hiring and Web shop, the session ops runs Servers."""

    def setUp(self):
        self.members = [{"id": "a", "name": "Alice"}, {"id": "b", "name": "Blake"}, {"id": "c", "name": "Cara"}]
        super().setUp()
        self.named("home")
        self.areas(("h", "Hiring", "home"), ("w", "Web shop", "home"), ("s", "Servers", "ops"))

    def request(self, hub, token, method, path, body=None, timeout=10):
        status, answer = super().request(hub, token, method, path, body, timeout)
        return status, dict(answer, members=self.members) if path == "/api/members" and status == 200 else answer

    def named(self, session):
        (self.board_dir / "board.json").write_text(json.dumps({"session": session}))

    def areas(self, *entries, restore=False):
        self.store.write([{"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [dict(zip(("id", "name", "session"), entry)) for entry in entries]}}], restore=restore)

    def again(self):
        """The board's server starts anew on the same files."""
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.link = board_team.TeamLink(self.store, self.board_dir, lambda: 0)

    def close(self, **place):
        board_private.set_board(self.store, self.link, dict(place, private=True))

    def asks(self, **body):
        return board_private.ask_board(self.store, self.link, body, board_private.people_of(self.link))

    def open(self, seen=None, **place):
        board_private.set_board(self.store, self.link, dict(place, private=False, seen=seen or self.asks(private=False, **place)["seen"]))

    def card(self, card_id):
        return self.store.get("streams", card_id)["data"]

    def tick_of(self, *ids):
        found = [(self.card(card_id).get("private"), self.card(card_id).get("privateBy")) for card_id in ids]
        return found[0] if len(ids) == 1 else found

    def said(self, card_id):
        return [doc["data"]["text"] for doc in self.store.docs["talk"].values() if doc["data"]["stream"] == card_id and doc["data"]["who"] == "board"]

    def write(self, card_id, op="update", restore=False, **data):
        """A write of a session, or of a restore."""
        self.store.write([{"op": op, "collection": "streams", "doc_id": card_id, "data": data}], restore=restore)

    def presses(self, card_id, op="update", **data):
        """A write of the person's on the page, which may take a tick off."""
        self.store.write([{"op": op, "collection": "streams", "doc_id": card_id, "data": data}], by_page=True)

    def moves(self, card_id, subs=False, opens=False, **place):
        """Move to board... on the page. `opens`: Let the team see it."""
        writes = board_areas.move_area_writes(self.store.docs["streams"], self.store.areas(), card_id, place.get("area"), place.get("session"), subs, self.store.home_session(), datetime.now(timezone.utc))
        self.store.write(writes, opened=board_private.opening_by_move(self.store, self.link, writes) if opens else None)

    def on_team(self):
        for _ in range(2):
            self.cycle()
        return sorted(self.cards)


class SettingTest(BoardsCase):
    def test_a_board_made_private_ticks_its_cards_and_they_leave_the_team(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.write("w2", "set", no=2, title="Two", area="Hiring", private=True)
        self.write("w3", "set", no=3, title="Three", area="Web shop")
        self.assertEqual(self.on_team(), ["w1", "w3"])
        self.close(area="h")
        self.assertEqual((self.tick_of("w1", "w2", "w3"), self.removals()), ([BY_BOARD, OWN, NONE], ["w1"]))
        self.assertEqual(self.on_team(), ["w3"])
        self.open(area="h")
        self.assertEqual(self.tick_of("w1", "w2", "w3"), [NONE, OWN, NONE])
        self.assertEqual(self.on_team(), ["w1", "w3"])
        self.assertEqual((self.said("w1"), self.said("w2")), ([], []))

    def test_a_sessions_own_board(self):
        self.write("w1", "set", no=1, title="One")
        self.write("w2", "set", no=2, title="Two", owner="home", area="A tag that is no board")
        self.write("w3", "set", no=3, title="Three", owner="ops")
        self.close(session="home")
        self.assertEqual(self.tick_of("w1", "w2", "w3"), [BY_BOARD, BY_BOARD, NONE])
        self.close(session="ops")
        self.open(session="home")
        self.assertEqual(self.tick_of("w1", "w2", "w3"), [NONE, NONE, BY_BOARD])

    def test_the_questions(self):
        self.write("w1", "set", no=1, title="One", area="Hiring", trackedBy=["Blake"])
        self.write("w2", "set", no=2, title="Two", area="Hiring", teamCard={"id": "x", "link": "y"})
        self.write("w3", "set", no=3, title="Three", area="Hiring", archived=True)
        self.write("w4", "set", no=4, title="Four", area="Hiring", private=True)
        self.write("w5", "set", no=5, title="Five", area="Hiring", summary="token = ghp_" + "a1B2" * 9)
        self.write("w6", "set", no=1, sub=1, parent="w1", title="Under One", area="Web shop")
        self.write("w7", "set", no=7, title="A note of Blake's", area="Hiring", team={"role": "recipient"})
        self.assertEqual(self.asks(area="h", private=True), {"cards": 3, "tracked": 1, "linked": 1, "ticked": 0})  # W1, W2 and W1.1, which lies on another board
        self.close(area="h")
        asked = self.asks(area="h", private=False)
        self.assertEqual((asked["people"], [card["label"] for card in asked["cards"]], asked["held"], asked["own"]), (["Blake", "Cara"], ["W1", "W2", "W1.1"], 1, 1))

    def test_a_press_that_saw_less_is_refused(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.close(area="h")
        seen = self.asks(area="h", private=False)["seen"]
        self.write("w2", "set", no=2, title="Two", area="Hiring")  # an agent makes a card while the question stands
        for changed in (seen, "", None):
            with self.assertRaises(Refused):
                board_private.set_board(self.store, self.link, {"area": "h", "private": False, "seen": changed})
        seen = self.asks(area="h", private=False)["seen"]
        self.members = self.members + [{"id": "d", "name": "Dan"}]
        with self.assertRaises(Refused):
            self.open(seen, area="h")
        self.assertEqual(self.tick_of("w1", "w2"), [BY_BOARD, BY_BOARD])

    def test_on_a_private_team_an_opened_board_follows_the_teams_default(self):
        self.link.update_state(visibility="private")
        self.presses("w1", "set", no=1, title="One", area="Hiring", private=False)
        self.assertEqual(self.on_team(), ["w1"])
        self.close(area="h")
        self.assertEqual(self.on_team(), [])
        self.assertEqual(self.asks(area="h", private=False)["cards"], [])
        self.open(area="h")
        self.assertEqual((self.tick_of("w1"), self.on_team()), (NONE, []))

    def test_the_setting_and_the_cards_are_kept_over_a_restart_and_after_the_team_is_left(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.close(area="h")
        with self.link.link_lock:
            self.link.forget()
        self.again()
        self.write("w2", "set", no=2, title="Two", area="Hiring")
        self.assertEqual(self.tick_of("w1", "w2"), [BY_BOARD, BY_BOARD])

    def test_a_disk_that_refuses_changes_nothing(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        persist = self.store.persist

        def full(collection, doc_id, doc):
            if collection == "streams" and self.tick_of(doc_id) == NONE:
                raise OSError("no space")
            persist(collection, doc_id, doc)
        with mock.patch.object(self.store, "persist", full), self.assertRaises(Refused):
            self.close(area="h")
        self.assertEqual((self.tick_of("w1"), self.store.private_boards["areas"], board_private.read(self.board_dir / board_private.FILE)[0]["areas"]), (NONE, {}, {}))
        with mock.patch.object(board_platform, "replace", side_effect=OSError("in use")), self.assertRaises(Refused):
            self.close(area="h")
        self.assertEqual((self.tick_of("w1"), self.store.private_boards["areas"]), (NONE, {}))

    def test_the_file_is_written_before_the_cards(self):
        """The server ends in the middle: what is on the disk then may name a board private whose cards have no tick, never the other way."""
        self.write("w1", "set", no=1, title="One", area="Hiring")
        on_disk = lambda: board_private.read(self.board_dir / board_private.FILE)[0]["areas"]
        for act, wanted in ((lambda: self.close(area="h"), {"h": ["Hiring"]}), (lambda: self.open(area="h"), {})):
            seen, persist = [], self.store.persist

            def ends(collection, doc_id, doc):
                if collection == "streams":
                    seen.append(on_disk())
                persist(collection, doc_id, doc)
            with mock.patch.object(self.store, "persist", ends):
                act()
            self.assertEqual(seen, [wanted])

    def test_a_card_held_back_meanwhile_is_part_of_what_was_seen(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.close(area="h")
        seen = self.asks(area="h", private=False)["seen"]
        self.write("w2", "set", no=2, title="Two", area="Hiring", summary="token = ghp_" + "a1B2" * 9)
        with self.assertRaisesRegex(Refused, "changed since"):
            self.open(seen, area="h")

    def test_public_ticks_that_go_are_said(self):
        self.link.update_state(visibility="private")
        self.presses("w1", "set", no=1, title="One", area="Hiring", private=False)
        self.write("w2", "set", no=2, title="Two", area="Hiring")
        self.assertEqual(self.asks(area="h", private=True), {"cards": 1, "tracked": 0, "linked": 0, "ticked": 1})

    def test_nothing_leaves_while_nothing_was_shared(self):
        self.link.update_state(sharing=None, ask="join")
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.assertEqual(self.asks(area="h", private=True)["cards"], 0)

    def test_while_the_teams_server_is_away_nobody_is_let_in(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.close(area="h")
        seen = self.asks(area="h", private=False)["seen"]
        self.fails["/api/members"] = 503
        asked = self.asks(area="h", private=False)
        self.assertEqual((asked["why"], asked["people"]), (board_private.AWAY, []))
        for given in (seen, asked["seen"]):
            self.fails["/api/members"] = 503
            with self.assertRaisesRegex(Refused, "does not answer"):
                self.open(given, area="h")
        self.assertEqual(self.tick_of("w1"), BY_BOARD)

    def test_a_stop_between_the_file_and_the_cards(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.write("w2", "set", no=2, title="Two", area="Web shop")
        path = self.board_dir / board_private.FILE
        path.write_text(json.dumps({"areas": {"h": ["Hiring"]}, "sessions": [], "home": ["home"]}))  # private, and no card was ticked
        self.again()
        self.assertEqual(self.tick_of("w1", "w2"), [BY_BOARD, NONE])
        path.write_text(json.dumps(board_private.NONE))  # opened, and no tick was taken off
        self.again()
        self.assertEqual((self.tick_of("w1"), len(self.said("w1"))), (OWN, 1))


class CardTest(BoardsCase):
    """Every way a card is written."""

    def setUp(self):
        super().setUp()
        self.close(area="h")

    def test_a_new_card_whoever_makes_it(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.write("w2", "set", no=2, title="Two", area="Hiring", private=False)
        self.write("w3", "set", no=3, title="Three", area="Hiring", private=True)
        self.write("w4", "set", no=4, title="Four", area="Hiring", owner="ops")
        self.write("w5", "set", no=1, sub=1, parent="w1", title="Under One", area="Web shop")
        self.write("w6", "set", no=6, title="Six", area="Web shop")
        self.write("w7", "set", no=6, sub=1, parent="w6", title="Under Six", area="Hiring")
        self.assertEqual(self.tick_of("w1", "w2", "w3", "w4", "w7"), [BY_BOARD, BY_BOARD, OWN, BY_BOARD, BY_BOARD])
        self.assertEqual(self.on_team(), ["w6"])

    def test_no_write_takes_the_boards_tick_off(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        for data in ({"private": False}, {"private": None}, {"privateBy": None}, {"private": False, "privateBy": None}, {"private": "no"}):
            for writes in (self.write, self.presses):
                with self.subTest(writes.__name__, **data):
                    writes("w1", **data)
                    self.assertEqual(self.tick_of("w1"), BY_BOARD)
        self.write("w1", "set", no=1, title="Written whole", area="Hiring")
        self.assertEqual(self.tick_of("w1"), BY_BOARD)
        self.write("w1", "set", restore=True, no=1, title="Restored", area="Hiring")
        self.assertEqual(self.tick_of("w1"), BY_BOARD)
        self.presses("w1", area="Web shop", private=False)
        self.assertEqual((self.tick_of("w1"), self.said("w1")), (OWN, [STAYS % "Hiring"]))

    def test_nobody_turns_the_persons_tick_into_the_boards(self):
        self.write("w1", "set", no=1, title="One", area="Hiring", private=True)
        for data in ({"privateBy": "board"}, {"private": False}, {"private": None, "privateBy": "board"}):
            for writes in (self.write, self.presses):
                writes("w1", **data)
                self.assertEqual(self.tick_of("w1"), OWN)
        self.presses("w1", "set", no=1, title="Whole", area="Hiring", privateBy="board")
        self.open(area="h")
        self.assertEqual((self.tick_of("w1"), self.on_team()), (OWN, []))

    def test_a_field_of_the_board_on_a_card_of_the_team_says_nothing(self):
        self.write("w1", "set", no=1, title="One", area="Web shop", privateBy="board")
        self.assertEqual(self.tick_of("w1"), NONE)
        self.write("w1", private=True, privateBy="board")
        self.assertEqual(self.tick_of("w1"), OWN)

    def test_onto_a_private_board_and_away_from_it(self):
        self.write("w1", "set", no=1, title="One", area="Web shop")
        self.write("w2", "set", no=2, title="Two", area="Web shop", private=True)
        for card_id in ("w1", "w2"):
            self.moves(card_id, area="h")
        self.assertEqual(self.tick_of("w1", "w2"), [BY_BOARD, OWN])
        for card_id in ("w1", "w2"):
            self.moves(card_id, area="w")
        self.assertEqual((self.tick_of("w1", "w2"), self.said("w1"), self.said("w2"), self.on_team()), ([OWN, OWN], [STAYS % "Hiring"], [], []))

    def test_the_person_lets_the_team_see_it(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.write("w2", "set", no=1, sub=1, parent="w1", title="Under One", area="Hiring")
        self.write("w3", "set", no=1, sub=2, parent="w1", title="Its own tick", area="Hiring", private=True)
        self.moves("w1", area="s", subs=True, opens=True)
        self.assertEqual((self.tick_of("w1", "w2", "w3"), self.said("w1")), ([NONE, NONE, OWN], []))
        self.assertEqual(self.on_team(), ["w1", "w2"])

    def test_on_a_private_team_the_press_is_a_public_tick(self):
        self.link.update_state(visibility="private")
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.moves("w1", area="w", opens=True)
        self.assertEqual((self.tick_of("w1"), self.on_team()), ((False, None), ["w1"]))

    def test_a_sub_card_left_behind_stays_with_its_board(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.write("w2", "set", no=1, sub=1, parent="w1", title="Under One", area="Hiring")
        self.moves("w1", area="w", opens=True)
        self.assertEqual((self.tick_of("w2"), self.on_team()), (BY_BOARD, ["w1"]))

    def test_away_from_it_by_every_other_way(self):
        ways = {"by its area": lambda: self.write("w1", area=None), "by its owner": lambda: self.write("w1", owner="ops"), "by the page": lambda: self.presses("w1", area="Web shop", private=None),
                "written whole": lambda: self.write("w1", "set", no=1, title="One", area="Servers"),
                "to a session": lambda: self.store.write(board_cards.move_session_writes(self.store.docs["streams"], "w1", "ops", "home", datetime.now(timezone.utc))),
                "the board closed": lambda: self.areas(("w", "Web shop", "home"), ("s", "Servers", "ops")),
                "all boards deleted": lambda: self.store.write([{"op": "delete", "collection": "meta", "doc_id": "areas"}]),
                "restored elsewhere": lambda: self.write("w1", "set", restore=True, no=1, title="One", area="Web shop", private=False)}
        for name, way in ways.items():
            with self.subTest(name):
                self.store.private_gone.clear()  # the same id comes again below, as another card
                self.areas(("h", "Hiring", "home"), ("w", "Web shop", "home"), ("s", "Servers", "ops"))
                self.write("w1", "set", no=1, title="One", area="Hiring", owner="home")
                self.close(area="h")
                way()
                self.assertEqual((self.tick_of("w1"), self.said("w1")), (OWN, [STAYS % "Hiring"]))
                self.link.update_state(sharing={"answer": "all", "at": "x"}, ask=None)
                self.assertEqual(self.on_team(), [])
                self.store.write([{"op": "delete", "collection": name, "doc_id": doc_id} for name in ("streams", "talk", "items") for doc_id in list(self.store.docs[name])])

    def test_undo_of_a_drop_does_not_open_a_card(self):
        self.write("w1", "set", no=1, title="One", area="Web shop")
        self.assertEqual(self.on_team(), ["w1"])
        self.moves("w1", area="h")
        self.presses("w1", area="Web shop", owner=None)
        self.assertEqual((self.tick_of("w1"), self.on_team()), (OWN, []))

    def test_a_card_that_loses_its_private_parent(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.write("w2", "set", no=1, sub=1, parent="w1", title="Under One", area="Web shop")
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "w1"}])
        self.assertEqual((self.tick_of("w2"), self.on_team()), (OWN, []))

    def test_the_answer_to_the_question_of_a_join_opens_nothing(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        for answer in ("all", "new-only", "choose"):
            self.link.update_state(sharing=None, ask="join")
            self.link.share({"answer": answer, "cards": ["w1"]})
            self.assertEqual((self.tick_of("w1"), self.on_team()), (BY_BOARD, []))


class BoardsChangeTest(BoardsCase):
    def setUp(self):
        super().setUp()
        self.close(area="h")
        self.write("w1", "set", no=1, title="One", area="Hiring")

    def test_a_renamed_board_and_one_given_away_stay_private(self):
        self.areas(("h", "People", "ops"), ("w", "Web shop", "home"))
        self.write("w2", "set", no=2, title="Two", area="People")
        self.assertEqual((self.tick_of("w1", "w2"), self.card("w1")["area"], self.card("w1")["owner"], self.said("w1")), ([BY_BOARD, BY_BOARD], "People", "ops", []))

    def test_a_board_closed_and_made_again_is_private(self):
        self.areas(("w", "Web shop", "home"))
        self.again()
        self.areas(("new", "hiring", "home"), ("w", "Web shop", "home"))
        self.write("w2", "set", no=2, title="Two", area="hiring")
        self.assertEqual((self.tick_of("w1", "w2"), self.on_team()), ([OWN, BY_BOARD], []))

    def test_another_entry_of_the_same_name_in_one_batch_is_private(self):
        self.areas(("new", "Hiring", "home"))
        self.write("w2", "set", no=2, title="Two", area="Hiring")
        self.assertEqual(self.tick_of("w1", "w2"), [BY_BOARD, BY_BOARD])

    def test_no_rename_makes_the_name_of_a_private_board_the_teams(self):
        """Whoever takes the name, and however: renamed and made anew, two boards that swap names, a board of the team renamed."""
        ways = {"renamed, and another made": [(("h", "Hiring 2026", "home"),), (("h", "Hiring 2026", "home"), ("new", "Hiring", "home"))],
                "in one write": [(("h", "Hiring 2026", "home"), ("new", "Hiring", "home"))], "removed while another takes it": [(("w", "Hiring", "home"),)],
                "two that swap": [(("h", "Web shop", "home"), ("w", "Hiring", "home"))], "a later name": [(("h", "Hiring 2026", "home"),), (), (("new", "Hiring 2026", "home"),), (("new", "Hiring", "home"),)]}
        for name, steps in ways.items():
            with self.subTest(name):
                self.areas(("h", "Hiring", "home"), ("w", "Web shop", "home"))
                self.store.private_boards = {"areas": {"h": ["Hiring"]}, "sessions": [], "home": ["home"]}
                for entries in steps:
                    self.areas(*entries)
                for number, entry in enumerate(steps[-1]):
                    self.write("n%d" % number, "set", no=20 + number, title="New", area=entry[1])
                    self.assertEqual(self.tick_of("n%d" % number), BY_BOARD, entry)
                self.assertEqual(self.on_team(), [])
                for number in range(len(steps[-1])):
                    self.store.write([{"op": "delete", "collection": "streams", "doc_id": "n%d" % number}])
                self.store.private_gone.clear()

    def test_the_form_makes_the_name_the_teams(self):
        self.areas(("h", "Hiring 2026", "home"))
        entries = self.store.areas() + [{"id": "new", "name": "hiring", "session": "home"}]
        boards = board_private.with_board(self.store.private_boards, {"area": "new"}, entries, "home", False)
        self.store.write([{"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": entries}}], boards=boards)
        self.write("w2", "set", no=2, title="Two", area="hiring")
        self.assertEqual((self.tick_of("w1", "w2"), self.store.private_boards["areas"]), ([BY_BOARD, NONE], {"h": ["Hiring 2026"]}))

    def test_an_opened_board_takes_its_names_along(self):
        self.areas(("h", "Hiring 2026", "home"))
        self.open(area="h")
        self.areas(("h", "Hiring", "home"))
        self.assertEqual((self.tick_of("w1"), self.store.private_boards["areas"]), (NONE, {}))

    def test_an_older_version_that_removes_the_board_and_makes_it_again(self):
        """It writes meta/areas and knows no private board: the newer one finds another entry of the name at its start."""
        path = self.board_dir / "data" / "meta" / "areas.json"
        doc = json.loads(path.read_text())
        doc["data"]["areas"] = [{"id": "new", "name": "Hiring", "session": "home"}]
        path.write_text(json.dumps(doc))
        self.again()
        self.write("w2", "set", no=2, title="Two", area="Hiring")
        self.assertEqual((self.tick_of("w1", "w2"), self.on_team()), ([BY_BOARD, BY_BOARD], []))

    def test_a_card_that_carries_the_name_in_another_way_is_private(self):
        self.write("w2", "set", no=2, title="Two", area="hiring")
        self.write("w3", "set", no=3, title="Three", area=" HIRING ")
        self.assertEqual((self.tick_of("w2", "w3"), self.on_team()), ([BY_BOARD, BY_BOARD], []))
        self.open(area="h")
        self.assertEqual((self.tick_of("w1", "w2"), self.on_team()), ([NONE, OWN], ["w1"]))  # the question did not name it: it lies on another board

    def test_a_card_with_the_name_does_not_come_out_with_its_sessions_board(self):
        self.close(session="home")
        self.write("w2", "set", no=2, title="Two", area="hiring")
        self.write("w3", "set", no=3, title="Three")
        self.assertEqual([card["id"] for card in self.asks(session="home", private=False)["cards"]], ["w3"])
        self.open(session="home")
        self.assertEqual((self.tick_of("w2", "w3"), self.on_team()), ([BY_BOARD, NONE], ["w3"]))

    def test_a_renamed_home_session(self):
        self.close(session="home")
        self.write("w2", "set", no=2, title="Two")
        for name in ("lead", "chief"):
            self.named(name)  # while the server runs, and the next write is a card
            self.write("w3", "set", no=3, title="Three")
            self.write("w4", "set", no=4, title="Four", owner=name)
            self.write("w5", "set", no=5, title="Five", owner="home")
            self.assertEqual((self.tick_of("w2", "w3", "w4", "w5"), self.on_team()), ([BY_BOARD] * 4, []))
            self.again()
            self.assertEqual((self.tick_of("w1", "w2"), self.on_team()), ([BY_BOARD] * 2, []))
        (self.board_dir / "board.json").write_text("{")  # half written
        self.write("w6", "set", no=6, title="Six")
        self.assertEqual(self.tick_of("w6"), BY_BOARD)

    def test_the_home_sessions_board_opened_under_its_new_name(self):
        self.close(session="home")
        self.write("w2", "set", no=2, title="Two")
        for name in ("chief", "lead"):
            self.named(name)
            self.again()
        self.open(session="lead")
        self.write("w3", "set", no=3, title="Three")
        self.assertEqual(self.tick_of("w2", "w3"), [NONE, NONE])
        self.named("home")  # and it gets its old name back
        self.again()
        self.write("w4", "set", no=4, title="Four")
        self.link.reconcile_due = True  # as at every connect
        self.assertEqual((self.tick_of("w2", "w3", "w4"), self.on_team()), ([NONE] * 3, ["w2", "w3", "w4"]))

    def test_a_restore_does_not_make_an_opened_board_private_again(self):
        self.write("w2", "set", no=2, title="Two", area="Hiring")
        kept = dict(self.card("w2"))
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "w2"}])
        self.open(area="h")
        self.again()
        self.write("w2", "set", restore=True, **kept)
        self.link.share({"answer": "all"})
        self.assertEqual((self.tick_of("w1", "w2"), self.on_team()), ([NONE, OWN], ["w1"]))

    def test_a_snapshot_restored_into_another_folder(self):
        self.close(session="ops")
        self.write("w2", "set", no=2, title="Two", owner="ops")
        docs = [("meta", "areas", {"areas": self.store.areas()})] + [("streams", card_id, self.card(card_id)) for card_id in ("w1", "w2")]
        for collection, doc_id, _ in docs:
            self.store.write([{"op": "delete", "collection": collection, "doc_id": doc_id}])
        (self.board_dir / board_private.FILE).unlink()
        self.again()
        self.store.write([{"op": "set", "collection": collection, "doc_id": doc_id, "data": data} for collection, doc_id, data in docs], restore=True)
        self.write("w3", "set", no=3, title="Three", area="Hiring")
        self.write("w4", "set", no=4, title="Four", owner="ops")
        self.assertEqual(self.tick_of("w1", "w2", "w3", "w4"), [BY_BOARD] * 4)

    def test_a_card_deleted_and_made_again_on_a_board_of_the_team(self):
        """It stays private, and says nothing of the board it is on now."""
        for restore in (False, True):
            with self.subTest(restore=restore):
                self.write("w1", "set", no=1, title="One", area="Hiring")
                self.store.write([{"op": "delete", "collection": "streams", "doc_id": "w1"}])
                self.write("w1", "set", restore=restore, no=1, title="One", area="Web shop")
                self.assertEqual((self.tick_of("w1"), self.store.private_boards["areas"], self.on_team()), (OWN, {"h": ["Hiring"]}, []))
                self.store.write([{"op": "delete", "collection": "streams", "doc_id": "w1"}])

    def test_a_snapshot_from_before_the_board_was_private(self):
        self.write("w1", "set", restore=True, no=1, title="One", area="Hiring")
        self.write("w2", "set", restore=True, no=2, title="Two", area="Hiring", private=False)
        self.link.share({"answer": "all"})
        self.assertEqual((self.tick_of("w1", "w2"), self.on_team()), ([BY_BOARD, BY_BOARD], []))


class UnreadFileTest(BoardsCase):
    """private_boards.json cannot be read. Hiring is private and the own board of ops, Web shop is the team's, and Servers has no card."""

    def setUp(self):
        super().setUp()
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.write("w2", "set", no=2, title="Two", area="Hiring", private=True)
        self.write("w3", "set", no=3, title="Three", area="Web shop")
        self.write("w4", "set", no=4, title="Four", owner="ops")
        self.write("w5", "set", no=5, title="Five")
        self.close(area="h")
        self.close(session="ops")
        self.assertEqual(self.on_team(), ["w3", "w5"])
        self.posts.clear()
        self.file = self.board_dir / board_private.FILE

    def broken(self, words="{"):
        self.file.write_text(words)
        self.again()
        self.link.reconcile_due = True

    def test_the_board_works_and_nothing_goes_out_or_is_taken_away(self):
        for words in ("{", "[]", '{"areas": {}}', '{"areas": {"h": "Hiring"}, "sessions": [], "home": []}', '{"areas": [], "sessions": [], "home": []}'):
            with self.subTest(words):
                self.broken(words)
                self.assertTrue(self.store.private_problem)
                self.write("w3", title="Changed")
                self.write("w6", "set", no=6, title="Six", area="Hiring")
                self.write("w7", "set", no=7, title="Seven", area="Web shop")
                self.assertEqual((self.on_team(), self.posts, self.cards["w3"]["title"]), (["w3", "w5"], [], "Three"))
                self.assertEqual((self.link.info()["sharing"], self.tick_of("w1", "w2", "w3", "w4", "w5", "w6", "w7")), ("stopped", [BY_BOARD, OWN, NONE, BY_BOARD, NONE, BY_BOARD, NONE]))
                self.assertEqual(self.file.read_text(), words)

    def test_go_on_writes_what_the_cards_say(self):
        self.broken()
        self.assertEqual(self.store.private_boards, {"areas": {"h": ["Hiring"], "s": ["Servers"]}, "sessions": ["ops"], "home": ["home"]})
        self.write("w7", "set", no=7, title="Seven", area="Web shop")
        self.write("w8", "set", no=8, title="Eight", area="Servers")
        board_private.go_on(self.store, self.link)
        self.assertEqual((self.on_team(), self.link.info()["sharing"]), (["w3", "w5", "w7"], "on"))
        self.assertEqual(self.file.with_name(self.file.name + ".broken").read_text(), "{")
        self.again()
        self.assertEqual((self.store.private_problem, self.tick_of("w1", "w8")), ("", [BY_BOARD, BY_BOARD]))

    def test_a_board_is_not_opened_before_that_and_can_be_made_private(self):
        self.broken()
        with self.assertRaisesRegex(Refused, "could not be read"):
            self.open(area="h")
        self.close(area="w")
        self.assertEqual((self.tick_of("w3"), self.file.read_text()), (BY_BOARD, "{"))  # the person may still mend the file by hand
        self.again()
        self.assertEqual((self.on_team(), "w" in self.store.private_boards["areas"]), (["w5"], True))  # the person's own press takes it away


class NoteTest(BoardsCase):
    def test_the_name_of_a_private_board_goes_with_no_note(self):
        self.close(area="h")
        self.write("w1", "set", no=1, title="Open", area="Hiring")
        self.write("w2", "set", no=2, title="Archived", area="Hiring", archived=True)
        self.write("w3", "set", no=3, title="A note", area="Hiring", team={"role": "recipient"})
        self.write("w4", "set", no=4, title="A result", area="Hiring", run={"at": "x"})
        self.write("w5", "set", no=1, sub=1, parent="w1", title="Under it", area="Web shop")
        self.write("w6", "set", no=6, title="Of the team", area="Web shop")
        self.write("w7", "set", no=7, title="Of the team, archived", area="Web shop", archived=True)
        self.assertEqual([self.link.area_to_tell(card_id) for card_id in ("w1", "w2", "w3", "w4", "w5", "w6", "w7", None)], ["", "", "", "", "", "Web shop", "Web shop", ""])

    def test_a_note_that_waits_loses_it_when_the_board_becomes_private(self):
        entry = {"path": "/api/send", "body": {"text": "Hello", "area": "Hiring", "clientId": "c"}}
        self.assertEqual(self.link.without_private_name(entry), entry)
        self.close(area="h")
        self.areas(("h", "People", "home"))
        self.assertEqual(self.link.without_private_name(entry)["body"], {"text": "Hello", "clientId": "c"})


class OnTheWayTest(BoardsCase):
    """The board changes while cards are on their way to the team's server."""

    def test_made_private_during_the_first_put(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.during = lambda: self.close(area="h")
        self.cycle()
        self.assertEqual((sorted(self.cards), self.removals()), (["w1"], ["w1"]))
        self.cycle()
        self.assertEqual(self.cards, {})

    def test_made_private_while_the_server_does_not_answer_and_the_board_restarts(self):
        def lost():
            self.close(area="h")
            raise TimeoutError("timed out")
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.during = lost
        self.cycle()
        self.takes(self.late)  # it arrived
        self.assertEqual(sorted(self.cards), ["w1"])
        self.again()
        self.link.reconcile_due = True  # as at every connect
        self.assertEqual(self.on_team(), [])

    def test_a_card_that_moves_onto_a_private_board_between_two_batches(self):
        self.close(area="h")
        ids = ["w1", "w2", "w3"]
        for n, card_id in enumerate(ids, 1):
            self.write(card_id, "set", no=n, title=card_id, area="Web shop")
        self.during = lambda: [self.moves(card_id, area="h") for card_id in ("w1", "w3")]
        with mock.patch.object(board_team, "POST_CARDS_MAX", 1):
            self.cycle()
        self.assertEqual(sorted(self.cards), ["w2"])
        self.assertNotIn((["w3"], []), self.posts)

    def test_opened_and_private_again_while_a_put_is_on_its_way(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.close(area="h")
        self.open(area="h")
        self.during = lambda: self.close(area="h")
        self.cycle()
        self.assertEqual(self.on_team(), [])

    def test_private_and_opened_again_leaves_the_cards_with_the_team(self):
        self.write("w1", "set", no=1, title="One", area="Hiring")
        self.assertEqual(self.on_team(), ["w1"])
        self.close(area="h")
        self.open(area="h")
        self.assertEqual((self.on_team(), self.removals()), (["w1"], []))


if __name__ == "__main__":
    unittest.main()
