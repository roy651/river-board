"""Tests of faults with one team, mended in 0.59.2: the private tick that a whole write took away, and what stayed of a team that the board has left.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_faults_0592.py
"""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_team import Board, board_environment
import board_server
import board_team

PAST = {"private": True}  # with `privateBy` it is a private board's tick: test_private_boards_0600


class TickTest(unittest.TestCase):
    """`private: true` goes by a press on the page alone, whoever else writes and however."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="tick-"))
        self.store = board_server.Store(folder / "data", folder / "board.json")
        self.put("w1", no=1, title="One", **PAST)
        self.put("w2", no=2, title="Two")

    def put(self, card_id, op="set", restore=False, by_page=False, **data):
        self.store.write([{"op": op, "collection": "streams", "doc_id": card_id, "data": data}], restore=restore, by_page=by_page)

    def tick(self, card_id="w1"):
        data = self.store.get("streams", card_id)["data"]
        return {field: data[field] for field in ("private", "privateBy") if field in data}

    def test_no_write_but_the_pages_opens_a_card(self):
        for restore in (False, True):
            for op in ("set", "update"):
                for given in ({}, {"private": False}, {"private": None}, {"private": "no"}, {"private": True, "privateBy": None}, {"privateBy": "somebody"}):
                    with self.subTest(op=op, restore=restore, given=given):
                        self.put("w1", op, restore, no=1, title="Another", **given)
                        self.assertEqual((self.tick(), self.store.get("streams", "w1")["data"]["title"]), (PAST, "Another"))

    def test_the_person_takes_it_off_on_the_page(self):
        self.put("w1", "update", by_page=True, private=False, privateBy=None)
        self.assertEqual(self.tick(), {"private": False, "privateBy": None})
        self.put("w1", private=True, no=1, title="One")
        self.put("w1", by_page=True, no=1, title="One")
        self.assertNotIn("private", self.tick())

    def test_only_the_page_ticks_a_card_public(self):
        """On a team whose default is private that shares it."""
        for restore in (False, True):
            for card_id, op in (("w2", "set"), ("w2", "update"), ("new-" + str(restore).lower(), "set")):
                self.put(card_id, op, restore, no=2, title="Said", private=False)
                self.assertEqual((self.tick(card_id), self.store.get("streams", card_id)["data"]["title"]), ({}, "Said"), (op, restore))
        self.put("w2", "update", by_page=True, private=False)
        self.put("w2", "update", private=False, title="Later")
        self.assertEqual(self.tick("w2"), {"private": False})   # that is the person's, and stays
        self.put("w2", no=2, title="Two")
        self.assertEqual(self.tick("w2"), {})

    def test_a_card_that_the_team_did_not_see_is_not_opened_in_two_writes(self):
        """First it is made a team card, or a digest's result, and leaves its private parent, then that is taken back."""
        for n, field in enumerate(("team", "run")):
            for op in ("update", "set"):
                with self.subTest(field, op=op):
                    card_id = field + "-" + op
                    self.put(card_id, no=1, sub=10 * n + len(op), title="Private through it", parent="w1")
                    self.put(card_id, "update", **{field: {"x": 1}, "parent": None, "no": 9, "sub": None})
                    self.put(card_id, op, **dict({field: None} if op == "update" else {}, no=9, title="Out"))
                    self.assertEqual(self.tick(card_id), {"private": True})
        self.assertEqual(self.store.not_opened([{"op": "update", "collection": "streams", "doc_id": "team-set", "data": {"private": None}}]), ["W9 stays private: only the person takes that off, on the board's page."])

    def test_a_private_card_that_is_deleted_and_made_again_is_private(self):
        self.put("w1a", no=1, sub=1, title="Private through it", parent="w1")
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": card_id} for card_id in ("w1", "w1a", "w2")])
        for card_id, private in (("w1", PAST), ("w1a", {"private": True}), ("w2", {})):
            self.put(card_id, no=5, title="Made again", private=False)
            self.assertEqual(self.tick(card_id), private)
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "w1"}])
        self.put("w1", by_page=True, no=1, title="The person's own")
        self.assertEqual(self.tick(), {})

    def test_a_private_tick_is_taken_from_everybody(self):
        self.put("w2", "update", private=True)
        self.assertEqual(self.tick("w2"), {"private": True})

    def test_a_batch_and_a_parent(self):
        """The card under it stays private through it, and gets its own tick when it leaves in the same batch in which a session would open the other."""
        self.put("w1a", no=1, sub=1, title="Under it", parent="w1")
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": False}}, {"op": "update", "collection": "streams", "doc_id": "w1a", "data": {"no": 9, "sub": None, "parent": None}}])
        self.assertEqual((self.tick(), self.tick("w1a")), (PAST, {"private": True}))


class TickOverHttpTest(unittest.TestCase):
    def setUp(self):
        board_environment(self)
        self.board = Board(self, "Ticks").start()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "Salaries", "private": True}})

    def write(self, *writes, origin=False, **more):
        connection = http.client.HTTPConnection("127.0.0.1", self.board.info["port"], timeout=10)
        headers = dict({"Content-Type": "application/json", "X-Board-Token": self.board.info["token"]}, **({"Origin": "http://127.0.0.1:" + str(self.board.info["port"])} if origin else {}))
        connection.request("POST", "/api/write", body=json.dumps(dict({"writes": list(writes)}, **more)), headers=headers)
        response = connection.getresponse()
        answer = json.loads(response.read())
        connection.close()
        self.assertEqual(response.status, 200, answer)
        return answer

    def test_the_command_says_that_it_stayed(self):
        for command in (["set", "streams", "w1", "--data", json.dumps({"no": 1, "title": "Whole"})], ["update", "streams", "w1", "--data", json.dumps({"private": False, "title": "Cleared"})]):
            done = self.board.cli(*command)
            self.assertEqual((done.returncode, done.stderr.strip()), (0, "W1 stays private: only the person takes that off, on the board's page."), done.stdout)
            self.assertIs(self.board.card("w1")["private"], True)
        self.assertEqual(self.board.card("w1")["title"], "Cleared")
        self.assertEqual(self.board.cli("update", "streams", "w1", "--data", json.dumps({"title": "More"})).stderr, "")
        done = self.board.cli("set", "streams", "w3", "--data", json.dumps({"no": 3, "title": "New", "private": False}))
        self.assertEqual((done.returncode, done.stderr.strip(), self.board.card("w3")), (0, "W3 does not become public: only the person does that, on the board's page.", {"no": 3, "title": "New"}))

    def test_moves_keep_it(self):
        self.write({"op": "set", "collection": "streams", "doc_id": "w2", "data": {"no": 2, "title": "Two"}})
        for command in (["move-under", "w1", "w2"], ["move-out", "w1"]):
            self.assertEqual(self.board.cli(*command).returncode, 0)
            self.assertIs(self.board.card("w1")["private"], True)

    def test_only_the_page_names_the_cards_that_the_team_sees(self):
        def share(answer, **more):
            origin = {"Origin": "http://127.0.0.1:" + str(self.board.info["port"])} if more.pop("origin", False) else {}
            connection = http.client.HTTPConnection("127.0.0.1", self.board.info["port"], timeout=10)
            connection.request("POST", "/api/team/share", body=json.dumps(dict({"answer": answer}, **more)), headers=dict({"Content-Type": "application/json", "X-Board-Token": self.board.info["token"]}, **origin))
            response = connection.getresponse()
            response.read()
            connection.close()
            return response.status
        # 409: this board is on no team, which is looked at after who asks.
        self.assertEqual([share("choose", cards=["w1"]), share("choose", cards=["w1"], page=True), share("choose", cards=["w1"], origin=True), share("new-only"), share("all")], [403, 409, 409, 409, 409])

    def test_who_the_page_is(self):
        clears = {"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": False}}
        for more in ({}, {"phone": True}, {"phone": True, "origin": True}, {"restore": True}, {"restore": True, "origin": True, "page": True}):
            self.write(clears, **more)
            self.assertIs(self.board.card("w1")["private"], True, more)
        for more in ({"page": True}, {"origin": True}):
            self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": True}})
            self.assertNotIn("notes", self.write(clears, **more))
            self.assertIs(self.board.card("w1")["private"], False, more)


class LinkCase(unittest.TestCase):
    """The link of a board on a team, with a stand-in for the hub, as in test_private_stays_0590."""

    def setUp(self):
        self.board_dir = Path(tempfile.mkdtemp(prefix="team-faults-"))
        self.asked, self.away = [], False
        patched = mock.patch.object(board_team, "hub_request", self.request)
        patched.start()
        self.addCleanup(patched.stop)
        self.joins()
        self.starts()

    def request(self, hub, token, method, path, body=None, timeout=10):
        if self.away:
            raise OSError("away")
        self.asked.append((path, body))
        return 200, {}

    def joins(self, hub="http://127.0.0.1:9", token="secret.first"):
        (self.board_dir / "team.json").write_text(json.dumps({"hub": hub, "token": token, "memberId": "alice", "name": "Alice", "role": "member", "team": "Platform"}))
        (self.board_dir / "team_state.json").write_text(json.dumps({"lastSeq": 0, "visibility": "public", "sharing": {"answer": "all", "at": "x"}}))

    def starts(self):
        """The board's server as after a start."""
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.link = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.link.names = {"blake": "Blake", "cara": "Cara"}

    def put(self, card_id, op="set", **data):
        self.store.write([{"op": op, "collection": "streams", "doc_id": card_id, "data": data}])

    def card(self, card_id="w1"):
        return self.store.get("streams", card_id)["data"]

    def form(self, card_id="w1"):
        """What the team is told of the card, or None."""
        return self.link.judge(card_id, self.link.view())[2]

    def waits_on_blake(self, card_id="w1", woken=True, seq=5, name="Blake", label="W12"):
        """The person blocks this card by one of a colleague's, whose card may have no number."""
        self.link.names["blake"], self.on = name, label or "auth-refactor"
        self.link.cache["cards"] = {"blake": {self.on: {"card": {"label": label, "title": "Release", "state": "running"}}}}
        self.put(card_id, no=1, title="One", state="idle")
        self.link.blockedby({"card": card_id, "member": "blake", "on": self.on})
        self.assertEqual(self.card(card_id)["blocked"], "Waiting on " + name + "'s " + self.on)
        if woken:
            self.is_done(card_id, seq)

    def is_done(self, card_id="w1", seq=5):
        self.link.on_tracked({"seq": seq, "target": card_id, "member": "blake", "card": self.on, "why": "done", "head": {}})


WHOSE = [("Blake", "W12"), ("Blake S. Reed", "W12.3"), ("Blake, Ann", "W12"), ("Blake: QA; nights", "W12"), ("Blake", "")]


class NamesTest(LinkCase):
    """The board's own words of a colleague's card stay on a card as long as it waits."""

    def test_they_go_when_the_wait_ends(self):
        ends = {"its session goes on": lambda: self.put("w1", "update", state="running"), "Unblock": lambda: self.link.unblock({"card": "w1"}),
                "blocked by another": lambda: (self.put("w2", no=2, title="Two"), self.link.blockedby({"card": "w1", "on": "w2"}))}
        for how, end in ends.items():
            for name, label in WHOSE:
                for woken in (True, False):
                    with self.subTest(how, name=name, label=label, woken=woken):
                        self.waits_on_blake(woken=woken, seq=len(self.store.docs["talk"]) + 10, name=name, label=label)
                        self.assertIn("Blake", json.dumps(self.form()))
                        end()
                        self.assertNotIn("Blake", json.dumps([self.card(), self.form()]))

    def test_they_stay_while_it_waits_and_so_does_what_others_wrote(self):
        self.waits_on_blake()
        self.link.done({"card": "w1"})   # Keep waiting
        self.assertEqual((self.card()["state"], self.card()["blocked"]), ("blocked", "Waiting on Blake's W12"))
        self.put("w1", "update", state="running", news="Blake's W12 is done, so we ship", blocked="Blake")
        self.assertEqual((self.card()["news"], self.card()["blocked"]), ("Blake's W12 is done, so we ship", "Blake"))

    def test_none_goes_along_to_the_next_team(self):
        for n, (name, label) in enumerate(WHOSE):
            self.waits_on_blake("woken-" + str(n), seq=n + 1, name=name, label=label)
            self.waits_on_blake("waits-" + str(n), woken=False, name=name, label=label)
            # The wait is over, and 0.59.1 left the words.
            self.waits_on_blake("left-" + str(n), seq=n + 50, name=name, label=label)
            fields = {key: value for key, value in self.card("left-" + str(n)).items() if key != "blockedBy"}
            self.store.write([{"op": "set", "collection": "streams", "doc_id": "left-" + str(n), "data": dict(fields, state="idle", archived=True, private=True)}])
            self.assertIn("Blake", self.card("left-" + str(n))["news"] + self.card("left-" + str(n))["blocked"])
        self.link.leave()
        self.assertNotIn("Blake", json.dumps([doc["data"] for doc in self.store.docs["streams"].values()]))

    def test_a_sentence_of_the_persons_own_stays(self):
        """Also one in the very form of the board's."""
        self.put("w3", no=3, title="Three")
        own = {"news": "The customer's W3 is done", "blocked": "Waiting on the customer's W3"}
        self.put("w4", no=4, title="Four", state="blocked", **own)
        self.put("w5", no=5, title="Five", state="idle")
        self.link.blockedby({"card": "w5", "on": "w3"})   # by a card of the person's own
        self.put("w5", "update", state="running")
        self.waits_on_blake("w6")
        self.put("w6", "update", state="running", **own)
        self.link.leave()
        self.assertEqual([(self.card(card_id)["news"], self.card(card_id)["blocked"]) for card_id in ("w4", "w6")], [tuple(own.values())] * 2)
        self.assertEqual(self.card("w5")["blocked"], "Waiting on W3")


class GivenTest(LinkCase):
    """"Share anyway" and a public tick are given for one team."""

    SECRET = "ghp_" + "a1B2" * 9   # made up

    def status(self, card_id):
        return self.link.judge(card_id, self.link.view())[0]

    def next_team(self, visibility="public"):
        self.link.leave()
        self.joins("http://127.0.0.1:8", "another.first")
        self.link.update_state(visibility=visibility)

    def given(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "held", "data": {"no": 1, "title": "One", "summary": self.SECRET}}, {"op": "set", "collection": "streams", "doc_id": "ticked", "data": {"no": 2, "title": "Two", "private": False}}], by_page=True)
        self.assertEqual(self.status("held"), "held")
        findings = [found["id"] for found in self.link.findings["held"]]
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "held", "data": {"shareAnyway": {"at": "x", "findings": findings}}}], by_page=True)
        self.assertEqual((self.status("held"), self.status("ticked")), ("shared", "shared"))
        return findings

    def test_neither_counts_in_the_next_team(self):
        self.given()
        self.next_team("private")
        self.assertEqual((self.status("ticked"), self.link.ticked_public()), ("excluded", []))
        self.link.update_state(visibility="public")
        self.assertEqual((self.status("held"), self.card("held")["summary"], self.status("ticked")), ("held", self.SECRET, "shared"))

    def test_only_the_page_says_share_anyway(self):
        findings = self.given()
        self.next_team()
        for restore in (False, True):   # a snapshot does not say for which team it was
            self.store.write([{"op": "update", "collection": "streams", "doc_id": "held", "data": {"shareAnyway": {"at": "x", "findings": findings}, "title": "Again"}}], restore=restore)
            self.assertEqual((self.status("held"), self.card("held")["title"]), ("held", "Again"))

    def test_a_join_ends_what_an_older_version_left(self):
        self.given()
        self.waits_on_blake("w1")
        (self.board_dir / "team.json").unlink()   # 0.59.1 left the team
        answer = {"member": {"id": "alice", "name": "Alice", "role": "member"}, "token": "another.first", "team": {"name": "Next", "visibility": "private"}}
        with mock.patch.object(board_team, "hub_request", lambda *given, **more: (200, answer)), mock.patch.object(self.link, "start"):
            self.link.join("http://127.0.0.1:8/join/secret")
        self.assertEqual((self.link.read_state()["ask"], self.link.ticked_public()), ("ticked", ["ticked"]))   # the person is asked about that one
        self.link.update_state(visibility="public")
        self.assertEqual((self.status("held"), self.card("held").get("shareAnyway"), self.card("w1").get("news")), ("held", None, None))

    def test_on_one_team_both_go_on(self):
        self.given()
        self.put("held", "update", title="Another title")
        self.put("ticked", "update", title="Another title")
        self.assertEqual((self.status("held"), self.status("ticked"), self.card("ticked")["private"]), ("shared", "shared", False))


class AnswerTest(LinkCase):
    """What the person says on the page of a private team."""

    def setUp(self):
        super().setUp()
        self.link.update_state(visibility="private")

    def test_the_cards_they_choose_are_ticked_public_and_no_other_answer_ticks_one(self):
        for card_id in ("a", "b"):
            self.put(card_id, title=card_id)
        for answer in ("all", "new-only"):
            self.link.share({"answer": answer})
            self.assertEqual([self.card(card_id).get("private") for card_id in ("a", "b")], [None, None] if answer == "all" else [True, True])
        for card_id in ("a", "b"):
            self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"private": None}}], by_page=True)
        self.link.share({"answer": "choose", "cards": ["a"]})
        self.assertEqual([(self.card(card_id)["private"], self.form(card_id) is None) for card_id in ("a", "b")], [(False, False), (True, True)])

    def test_a_card_from_the_backlog_with_private_cleared(self):
        backlog, by = self.link.shared.backlog, {"id": "blake", "name": "Blake"}
        card = {"id": "idea-1", "kind": "backlog", "title": "Faster search", "links": [], "summary": {"by": by, "at": "x", "blocks": [], "version": 1}}
        for press, private in (("a" * 24, False), ("b" * 24, True)):
            backlog.make({"card": dict(card, id="idea-" + press[0]), "lines": []}, press, "Search", "Start.", False, {"private": private})
            self.assertEqual((self.card(press)["private"], self.form(press) is None), (private, private))


class StoppedLeaveTest(LinkCase):
    """The server is stopped at each step of a leave: the next start brings it to its end."""

    TIE = {"id": "t1", "link": "work-1"}

    def leaves_nothing(self):
        cards = {doc["id"]: doc["data"] for doc in self.store.docs["streams"].values()}
        self.assertEqual((set(cards), cards["w1"].get("teamCard"), cards["w1"].get("trackedBy"), cards["w2"]["state"], self.store.docs["items"].get("asked")), ({"w1", "w2"}, None, None, "you", None))
        files = {path.name for path in self.board_dir.rglob("*") if path.is_file() and path.name.startswith(("team", "outbox"))}
        self.assertEqual(files - {"team_marks.json"}, set())
        self.assertEqual([line["text"] for line in self.link.shared.marks()["left"]], ["Which one?"])   # the question nobody answered, for the person to copy

    def full(self):
        self.put("w1", no=1, title="Work", teamCard=self.TIE, trackedBy=["Blake"])
        self.waits_on_blake("w2", woken=False)
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "discask-1", "data": {"title": "Asked", "team": {"role": "shared", "card": "t1"}}},
                          {"op": "set", "collection": "items", "doc_id": "asked", "data": {"stream": "discask-1", "askedBy": "you", "status": "answered", "reply": "Which one?", "passed": [{"what": "title"}]}}])
        for name in ("team_sent.json", "team_shared.json", "outbox.json"):
            (self.board_dir / name).write_text("[]" if name != "team_shared.json" else "{}")
        self.link.cache.update(teamName="Platform", members=[])
        self.link.cache_path().write_text(json.dumps(self.link.cache))

    def starts_again(self):
        self.starts()
        with mock.patch.object(threading.Thread, "start"):
            self.link.start()
        if self.link.team() is not None:
            self.assertTrue(self.link.leaving())
            self.link.finish_leave(self.link.team())

    def test_at_every_step(self):
        steps = [(self.link_part, name) for name in ("not_sent", "end_followers", "untie", "nobody_tracks", "forget_files", "read_cache")] + [(lambda: self.link.shared, name) for name in ("settle_removal", "forget", "said_changed")]
        for whose, name in steps:
            for when in ("before", "after"):
                with self.subTest(name, when=when):
                    self.setUp()
                    self.full()
                    real = getattr(whose(), name)

                    def stopped(*given):
                        if when == "after":
                            real(*given)
                        raise SystemExit
                    with mock.patch.object(whose(), name, stopped), self.assertRaises(SystemExit):
                        self.link.leave()
                    self.starts_again()
                    self.leaves_nothing()

    def link_part(self):
        return self.link

    def everything(self):
        """A board with all that follows a team."""
        self.full()
        note = lambda **more: dict({"ids": ["n1"], "to": [{"id": "blake", "name": "Blake"}], "status": {"blake": {"name": "Blake"}}, "sentAt": "x", "title": "Hi", "all": False, "expects": "answer"}, **more)
        cards = {"track-card-blake-w9": {"title": "Blake's W9", "state": "blocked", "blocked": "Tracking Blake's W9 (done)", "team": {"track": {"member": "blake", "card": "w9"}}},
                 "track-card-blake-w8": {"title": "Blake's W8", "state": "you", "team": {"track": {"member": "blake", "card": "w8"}}},
                 "track-old": {"title": "To Blake", "state": "blocked", "blocked": "Blake: not read", "team": {"role": "sender", "noteId": "old", "to": [{"id": "blake", "name": "Blake"}], "status": {"blake": {}}}},
                 "track-way": {"title": "To Blake", "state": "blocked", "blocked": "Sent", "team": {"role": "sender", "noteId": "way", "to": [], "status": {}}},
                 "track-may": {"title": "To Blake", "state": "blocked", "blocked": "Sent", "team": {"role": "sender", "noteId": "may", "to": [{"id": "blake", "name": "Blake"}], "status": {"blake": {}}}},
                 "track-put": {"title": "To Blake", "state": "blocked", "blocked": "Sent", "team": {"role": "sender", "noteId": "put", "to": [], "status": {}}},
                 "note-in": {"title": "From Blake", "state": "incoming", "team": {"role": "recipient", "noteId": "in", "from": {"id": "blake", "name": "Blake"}, "to": []}},
                 "ask-n2": {"title": "Ask Blake", "state": "idle", "private": True, "team": {"role": "asked", "noteId": "n2"}},
                 "words": {"title": "Woken once", "state": "idle", "private": False, "shareAnyway": {"findings": ["x"]}}, "asks": {"title": "Asks", "state": "idle"}, "asks-2": {"title": "Asks too", "state": "idle"}}
        items = {"track-card-blake-w8": {"stream": "track-card-blake-w8", "askedBy": "team", "status": "open", "title": "W8 is done"}, "reply-n1": {"stream": "asks", "askedBy": "team", "kind": "team", "status": "waiting", "note": note()},
                 "draft": {"stream": "asks", "askedBy": "claude", "status": "open", "kind": "action", "title": "Tell Blake", "to": "blake", "toTeam": self.link.team_key(), "blocks": [{"t": "note", "v": "Hi"}]},
                 "sent": {"stream": "asks-2", "askedBy": "claude", "status": "closed", "choice": "Send through the board", "title": "Tell Blake", "sentNotes": [{"noteId": "put", "to": "Blake"}, {"noteId": "ask", "to": "Blake"}]}}
        self.store.write([{"op": "set", "collection": "streams", "doc_id": card_id, "data": data} for card_id, data in cards.items()] + [{"op": "set", "collection": "items", "doc_id": item_id, "data": data} for item_id, data in items.items()], restore=True)
        self.link.update_state(sharing={"answer": "all", "at": "x"}, ask=None)
        self.link.restore_unasked = False
        entry = lambda client_id, path, body, **more: dict({"clientId": client_id, "path": path, "body": dict(body, clientId=client_id)}, **more)
        say = {"to": ["blake"], "text": "Hi"}
        self.waiting = [entry("way", "/api/send", say, card="asks"), entry("may", "/api/send", say, card="asks", tried=True), entry("put", "/api/send", say, card="asks-2"), entry("ask", "/api/send", say, card="asks-2"),
                        entry("rep", "/api/reply", {"noteId": "in", "text": "Yes"}), entry("rep2", "/api/reply", {"noteId": "in", "text": "Or no"}, tried=True), entry("line1", "/api/shared/line", {"card": "t1", "text": "A line", "names": []}, title="T")]
        (self.board_dir / "outbox.json").write_text(json.dumps(self.waiting))

    def outcome(self):
        """What the board has in the end, without times and ids made by chance. A line of the chat counts once: which there are, on which card."""
        times = ("updatedAt", "updated", "at", "readAt", "repliedAt", "seenAt", "n", "blocksAt")
        docs = {name: {doc_id: {key: value for key, value in doc["data"].items() if key not in times} for doc_id, doc in self.store.docs[name].items()} for name in ("streams", "items")}
        lines = sorted((str(doc["data"]["stream"]), str(doc["data"].get("text"))) for doc in self.store.docs["talk"].values())
        marks = self.link.shared.marks()
        files = sorted(path.name for path in self.board_dir.rglob("*") if path.is_file() and path.name.startswith(("team", "outbox")))
        return docs, lines, sorted(line["text"] for line in marks["left"] + marks["refused"]), files, self.link.team()

    def leaves(self, stop=None):
        """The whole leave with the hub away for what waits, stopped right after so many writes of the store or of the team's files. Gives how many there were."""
        self.setUp()
        self.everything()
        writes, store_write, file_write = [], board_server.Store.write, board_team.private_write

        def counted(real):
            def write(*given, **more):
                done = real(*given, **more)
                writes.append(1)
                if stop is not None and len(writes) >= stop:
                    raise SystemExit
                return done
            return write
        with mock.patch.object(self.link, "flush", side_effect=OSError("away")), mock.patch.object(board_server.Store, "write", counted(store_write)), mock.patch.object(board_team, "private_write", counted(file_write)):
            try:
                self.link.leave()
            except SystemExit:
                pass
        return len(writes)

    def test_after_every_single_write(self):
        """Also behind the first one that marks the cards: in the end the board is as after a leave that nothing stopped."""
        self.maxDiff = None
        number, whole = self.leaves(), self.outcome()
        cards = whole[0]["streams"]
        self.assertEqual([cards[card_id]["state"] for card_id in ("track-card-blake-w9", "track-card-blake-w8", "track-old", "track-way", "track-may", "ask-n2", "note-in")], ["done", "you", "done", "done", "done", "done", "incoming"])
        self.assertEqual((whole[3], whole[4]), (["team_marks.json"], None))
        self.assertGreater(number, 20)
        for stop in range(1, number + 1):
            with self.subTest(stop=stop, of=number):
                self.leaves(stop)
                self.starts_again()
                self.assertEqual(self.outcome(), whole)

    def test_a_card_that_an_older_stop_left_marked_is_ended(self):
        self.put("track-card-blake-w9", title="Blake's W9", state="blocked", blocked="Tracking Blake's W9 (done)", team={"track": {"member": "blake", "card": "w9"}, "teamLeft": True})
        self.put("track-card-blake-w8", title="Blake's W8", state="idle", team={"track": {"member": "blake", "card": "w8"}, "teamLeft": True})   # opened again by the person
        self.link.leave()
        self.assertEqual([self.card("track-card-blake-" + card)["state"] for card in ("w9", "w8")], ["done", "idle"])

    def test_one_that_0_59_1_was_stopped_in(self):
        self.full()
        (self.board_dir / "team.json").unlink()
        self.starts_again()
        cards = {doc["id"]: doc["data"] for doc in self.store.docs["streams"].values()}
        self.assertEqual((set(cards), cards["w1"].get("teamCard"), cards["w1"].get("trackedBy")), ({"w1", "w2"}, None, None))
        self.assertFalse((self.board_dir / "team_state.json").exists())

    def test_a_board_on_a_team_keeps_everything(self):
        self.full()
        self.starts()
        with mock.patch.object(threading.Thread, "start"):
            self.link.start()
        self.assertEqual((self.card("w1")["teamCard"], self.link.team()["memberId"], (self.board_dir / "team_state.json").exists()), (self.TIE, "alice", True))


class OddCardsTest(LinkCase):
    def test_no_card_holds_up_the_leave_or_the_join(self):
        """A write of a whole card is refused when it is parked until a day that is past, or blocked and does not say by what."""
        for card_id, no, fields in (("late", 1, {"state": "parked", "waitingOn": "a run", "due": "2026-01-01T08:00:00Z", "atDue": "check"}), ("old", 2, {"state": "blocked", "blocked": "Waiting on Cara's W7"})):
            self.store.write([{"op": "set", "collection": "talk", "doc_id": "by-" + card_id, "data": {"stream": card_id, "who": "you", "kind": "click", "text": "Blocked by Cara's W7."}}])
            self.store.write([{"op": "set", "collection": "streams", "doc_id": card_id, "data": dict(fields, no=no, title="Odd", trackedBy=["Blake"], private=False)}], restore=True)
            self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"private": False, "blocks": [{"t": "p", "v": "x"}]}}], by_page=True)
        stamps = [self.card(card_id).get("blocksAt") for card_id in ("late", "old")]
        self.link.leave()
        self.assertEqual((self.link.team(), [self.card(card_id).get(field) for card_id in ("late", "old") for field in ("trackedBy", "private")], self.card("old")["blocked"]), (None, [None] * 4, "Waiting on a teammate"))
        self.assertEqual([self.card(card_id).get("blocksAt") for card_id in ("late", "old")], stamps)


class ServerChangedTest(LinkCase):
    def test_an_event_of_the_next_server_counts_once(self):
        """Its first team is called as that of the server before, the member ids are the same, and so is the event's number."""
        self.waits_on_blake()
        self.link.leave()
        self.joins("http://127.0.0.1:8", "another.first")
        self.waits_on_blake()
        self.assertEqual(self.card()["state"], "you")
        self.link.done({"card": "w1"})   # Keep waiting
        self.is_done()   # the server sends it again
        self.assertEqual(self.card()["state"], "blocked")


if __name__ == "__main__":
    unittest.main()
