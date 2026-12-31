"""Tests for several teams on one server, from the boards: opening a team with the owner's link, the owner's part, the
rename, and what leaving a team does to a board. Real board servers and a hub on loopback, and the whole page in headless
Chrome at 1280 and 760 px.

Run from the plugin folder:
  python3 -m unittest tests.test_teams_board
"""

import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_team3_page  # noqa: E402
from test_board import CHROME  # noqa: E402
from test_hub import HubFixture, shared, wait_until  # noqa: E402
from test_team import Board, board_environment, of_the_page, older  # noqa: E402


class BoardsTest(unittest.TestCase):
    """Alice, the owner of the server, and Dan on the first team."""

    def setUp(self):
        board_environment(self)
        self.hub = HubFixture(self).start()
        self.alice = self.board("Alice")
        self.join(self.alice, "admin")

    def board(self, title):
        board = Board(self, title).start()
        board.title = title
        return board

    def connected(self, board):
        self.assertTrue(wait_until(lambda: board.team_state() == "connected", 10), board.call("GET", "/api/ping")[1]["team"])
        return board

    def join(self, board, role="member", link=None):
        self.ok(board, "POST", "/api/team/join", {"link": link or self.hub.invite(board.title, role)})
        return self.connected(board)

    def ok(self, board, method, path, body=None):
        status, answer = board.call(method, path, body)
        self.assertEqual(status, 200, (path, answer))
        return answer

    def link(self, board, action, **body):
        """A link that the person makes on this board's page: an "invite", or a "pass", which opens a team."""
        status, answer = of_the_page(board, action, **body)
        self.assertEqual(status, 200, (action, answer))
        return answer["link"]

    def refused(self, board, path, body):
        status, answer = board.call("POST", path, body)
        self.assertGreaterEqual(status, 400, answer)
        return status, answer["error"]

    def team(self, board, wanted=lambda answer: answer.get("server") is not None):
        """GET /api/team, once the board has read the roster as wanted."""
        found = []

        def read():
            found[:] = [self.ok(board, "GET", "/api/team")]
            return wanted(found[0])
        self.assertTrue(wait_until(read, 25, 0.2), found[0])
        return found[0]

    def opened(self, title, team):
        """A new board on a new team, opened with a link Alice made."""
        board = self.board(title)
        link = self.link(self.alice, "pass")
        self.ok(board, "POST", "/api/team/open", {"link": link, "team": team, "name": title, "timeZone": "Europe/Oslo"})
        return self.connected(board)

    def write(self, board, card_id, **data):
        self.ok(board, "POST", "/api/write", {"writes": [{"op": "set", "collection": "streams", "doc_id": card_id, "data": data}], "page": True})

    def lines(self, board, card_id):
        return [doc["data"]["text"] for doc in board.docs("talk").values() if doc["data"].get("stream") == card_id]


class OpenTest(BoardsTest):
    def test_opening_a_team_from_a_board(self):
        board, link = self.board("Mia"), self.link(self.alice, "pass")
        self.assertRegex(link, r"/join/[\w-]{32}\.open$")
        self.assertEqual(self.refused(board, "/api/team/open", {"link": link, "team": " ", "name": "Mia"}), (400, "a new team needs a name for the team"))
        self.assertEqual(self.refused(board, "/api/team/open", {"link": link, "team": "Platform"}), (400, "a new team needs a name for you"))
        self.assertEqual(self.refused(board, "/api/team/join", {"link": link}), (400, "this link opens a new team: paste it under Open a new team"))
        invite = self.hub.invite("Mia")
        self.assertEqual(self.refused(board, "/api/team/open", {"link": invite, "team": "Platform", "name": "Mia"}), (400, "this link joins a team: paste it under Join with a link"))
        self.assertEqual(self.refused(board, "/api/team/open", {"link": "nonsense", "team": "Platform", "name": "Mia"})[0], 400)
        made = self.ok(board, "POST", "/api/team/open", {"link": link, "team": "Platform", "name": "Mia", "timeZone": "Europe/Oslo"})
        self.assertEqual((made["team"], made["name"], made["role"]), ("Platform", "Mia", "admin"))
        self.assertNotIn("token", made)
        self.connected(board)
        team = self.team(board)
        self.assertEqual((team["name"], team["server"], [m["name"] for m in team["members"]], team["link"]["sharing"]), ("Platform", {"owner": False, "ownerHere": None}, ["Mia"], "asking"))
        self.assertEqual(oct((board.board_dir / "team.json").stat().st_mode & 0o777), "0o600")
        other = self.board("Dan")
        self.assertEqual(self.refused(other, "/api/team/open", {"link": link, "team": "Again", "name": "Dan"})[0], 410)
        self.assertEqual(self.refused(board, "/api/team/open", {"link": link, "team": "Again", "name": "Mia"}), (409, "this board is on a team already: leave first"))
        # Two boards of two teams: neither sees the other's people.
        self.assertEqual([m["name"] for m in self.team(self.alice)["members"]], ["Alice"])

    def test_the_owners_part_and_the_rename(self):
        mia = self.opened("Mia", "Platform")
        self.assertEqual(self.team(self.alice)["server"], {"owner": True, "ownerHere": "alice"})
        teams = {row["name"]: row for row in self.ok(self.alice, "GET", "/api/team/server")["teams"]}
        self.assertEqual({name: row["members"] for name, row in teams.items()}, {"Team": 1, "Platform": 1})
        self.assertEqual(mia.call("GET", "/api/team/server")[0], 403)
        self.assertEqual(of_the_page(mia, "pass"), (403, {"error": "only the owner of this server may do this"}))
        self.ok(self.alice, "POST", "/api/team/rename", {"name": "Core"})
        self.assertEqual(self.team(self.alice, lambda answer: answer["name"] == "Core")["name"], "Core")
        self.assertEqual(self.team(mia)["name"], "Platform")
        self.assertEqual(of_the_page(self.alice, "close", team=teams["Platform"]["id"], name="Plat")[0], 409)
        self.assertEqual(self.alice.call("POST", "/api/team/close", {"team": teams["Platform"]["id"], "name": "Platform"})[0], 403)  # a call that is not the page's
        self.assertEqual(of_the_page(self.alice, "close", team=teams["Platform"]["id"], name="Platform")[0], 200)
        self.assertTrue(wait_until(lambda: mia.team_state() == "removed from the team", 10))
        # The board of a closed team leaves it, and is free for another.
        self.assertEqual(self.ok(mia, "POST", "/api/team/leave", {})["hubTold"], False)
        self.join(mia)

    def test_an_older_hub_cannot_rename(self):
        """An older hub sends no `server` with the roster."""
        import board_team
        import board_teams
        import tempfile
        link = board_team.TeamLink(None, Path(tempfile.mkdtemp(prefix="team-link-")), lambda: 0)
        with self.assertRaises(board_team.Refused) as refused:
            board_teams.rename(link, {"name": "Core"})
        self.assertEqual((refused.exception.status, str(refused.exception)), (409, "the hub is older than 0.48.0"))


class LeaveTest(BoardsTest):
    def setUp(self):
        super().setUp()
        self.dan = self.join(self.board("Dan"))
        self.ok(self.dan, "POST", "/api/team/share", {"answer": "all"})
        self.write(self.dan, "w3", no=3, title="Dan's gate", state="running")
        self.write(self.dan, "w4", no=4, title="Dan's other", state="running")
        self.write(self.alice, "w1", no=1, title="Release", state="idle")
        self.write(self.alice, "w2", no=2, title="Deploy", state="idle")
        self.team(self.alice, lambda answer: any(m["id"] == "dan" and m["cards"] for m in answer["members"] or []))
        self.assertTrue(wait_until(lambda: all(self.alice.call("GET", "/api/team/card?member=dan&id=" + card)[0] == 200 for card in ("w3", "w4")), 10))

    def between(self):
        """What Alice does while she is on no team. A tick of the team before is gone with it, so one the next team asks about was made here, or by a version before 0.59.2."""

    def next_team(self):
        """Mia's team, with another Dan. Gives (his board, a function that makes Alice leave and join it)."""
        self.mia = self.opened("Mia", "Platform")
        invite = lambda name: self.link(self.mia, "invite", name=name)
        dan = self.join(self.board("Dan"), link=invite("Dan"))

        def change(board=self.alice, name="Alice"):
            self.ok(board, "POST", "/api/team/leave", {})
            self.between()
            self.join(board, link=invite(name))
            self.team(board, lambda answer: any(m["id"] == "mia" for m in answer["members"] or []))
        return dan, change

    def draft(self, item_id, **more):
        data = dict({"stream": "w1", "kind": "ask", "title": "Send Dan this", "status": "open", "to": "dan", "order": 1, "options": [],
                     "blocks": [{"t": "note", "v": "Only for the first Dan"}]}, **more)
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "set", "collection": "items", "doc_id": item_id, "data": data}]})

    def item(self, item_id):
        return self.alice.docs("items")[item_id]["data"]

    def got(self, board):
        return [doc["data"]["title"] for card_id, doc in board.docs("streams").items() if card_id.startswith("note-")]

    def test_a_draft_goes_to_nobody_of_the_next_team(self):
        self.draft("open")
        self.draft("closed", status="closed")
        self.assertEqual(self.item("open")["toTeam"], self.team(self.alice)["link"]["key"])
        other_dan, change = self.next_team()
        change()
        self.assertEqual((self.item("open")["to"], self.item("open")["toTeam"]), (None, None))
        self.assertEqual(self.item("open")["blocks"], [{"t": "p", "v": "This note was for Dan of Team, a team you have left."}, {"t": "note", "v": "Only for the first Dan"}])
        press = lambda item_id, **page: self.alice.call("POST", "/api/team/send-item", dict({"item": item_id, "to": ["dan"], "how": "board"}, **page))
        # A page from before 0.48.0 ticks by the ids of the draft, and says no team.
        older = (409, {"error": "This page is older than the board. Reload it, then send again."})
        self.assertEqual(press("open"), older)
        # A closed ask that its session opens again, with the receiver of then.
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "items", "doc_id": "closed", "data": {"status": "open"}}]})
        self.assertEqual(press("closed"), older)
        here = self.team(self.alice)["link"]["key"]
        self.assertNotEqual(self.item("closed")["toTeam"], here)  # by which the page ticks nobody
        # One written now is for the Dan of this team.
        self.draft("new", blocks=[{"t": "note", "v": "For the other Dan"}])
        self.assertEqual(press("new", inTeam=here)[0], 200)
        self.assertTrue(wait_until(lambda: self.got(other_dan), 10))
        self.assertEqual(self.got(other_dan), ["From Alice: For the other Dan"])

    def restart(self, board):
        board.stop()
        board.start()
        self.connected(board)

    def old_draft(self, item_id):
        """A draft as a board before 0.48.0 keeps it: it does not say its team. Written into the files of a stopped board."""
        self.draft(item_id)
        self.alice.stop()
        path = self.alice.board_dir / "data" / "items" / (item_id + ".json")
        doc = json.loads(path.read_text())
        del doc["data"]["toTeam"]
        path.write_text(json.dumps(doc))

    def test_a_draft_that_does_not_say_its_team(self):
        press = lambda item_id: self.alice.call("POST", "/api/team/send-item", {"item": item_id, "to": ["dan"], "how": "board", "inTeam": self.team(self.alice)["link"]["key"],
                                                                                            "draft": {"v": "Only for the first Dan", "to": "dan"}})[0]
        # At the first start of this version it is for the team the board is on.
        self.old_draft("here")
        self.alice.start()
        self.connected(self.alice)
        self.assertEqual(self.item("here")["toTeam"], self.team(self.alice)["link"]["key"])
        self.assertEqual(press("here"), 200)
        # On a board that is on no team at that start, it is for nobody, also after a join and another start.
        other_dan, _ = self.next_team()
        self.ok(self.alice, "POST", "/api/team/leave", {})
        self.old_draft("no-team")
        self.alice.start()
        self.assertIsNone(self.item("no-team")["to"])
        self.join(self.alice, link=self.link(self.mia, "invite", name="Alice"))
        # So is one that an old snapshot brings back.
        restored = {"stream": "w1", "kind": "ask", "title": "Send Dan this", "status": "open", "to": "dan", "order": 1, "options": [], "blocks": [{"t": "note", "v": "Only for the first Dan"}]}
        self.ok(self.alice, "POST", "/api/write", {"restore": True, "writes": [{"op": "set", "collection": "items", "doc_id": "restored", "data": restored}]})
        self.assertIsNone(self.item("restored")["to"])
        self.restart(self.alice)
        self.team(self.alice, lambda answer: any(m["id"] == "dan" for m in answer["members"] or []))
        self.assertEqual([press("no-team"), press("restored")], [409, 409])
        self.assertIn("This note was for dan.", self.item("restored")["blocks"][0]["v"])
        self.assertEqual(self.got(other_dan), [])

    def private_team_with_a_tick(self, **card):
        """Alice joins Mia's private team with a card ticked public before. Gives the function that asks what Mia reads."""
        self.between = lambda: self.write(self.alice, "p1", no=21, title="Only for the first team", state="idle", private=False, **card)
        _, change = self.next_team()
        self.ok(self.mia, "POST", "/api/team/visibility", {"visibility": "private"})
        change()
        return lambda: self.mia.call("GET", "/api/team/card?member=alice&id=p1")[0]

    def test_a_restore_before_the_answer_keeps_the_earlier_ticks_out(self):
        reads = self.private_team_with_a_tick()
        self.ok(self.alice, "POST", "/api/write", {"restore": True, "writes": [{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "Release", "state": "idle"}}]})
        self.assertEqual(self.ok(self.alice, "GET", "/api/team")["link"]["ask"], "restore")
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "new-only"})
        self.assertIs(self.alice.card("p1")["private"], True)
        time.sleep(2)
        self.assertEqual(reads(), 404)

    def test_an_archived_card_ticked_public_is_asked_about(self):
        reads = self.private_team_with_a_tick(archived=True)
        link = self.team(self.alice)["link"]
        self.assertEqual((link["ask"], link["ticked"]), ("ticked", 1))
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "p1", "data": {"archived": False}}]})
        time.sleep(2)
        self.assertEqual(reads(), 404)

    def test_a_stop_inside_the_join_leaves_the_question_open(self):
        reads = self.private_team_with_a_tick()
        self.alice.stop()
        (self.alice.board_dir / "team_state.json").unlink()  # team.json is written first
        self.alice.start()
        self.connected(self.alice)
        self.assertTrue(wait_until(lambda: self.ok(self.alice, "GET", "/api/team")["link"]["ask"] == "ticked", 10), self.ok(self.alice, "GET", "/api/team")["link"])
        time.sleep(2)
        self.assertEqual(reads(), 404)

    def test_a_form_begun_in_another_team_is_not_sent(self):
        key = self.team(self.alice)["link"]["key"]
        _, change = self.next_team()
        change()
        self.assertEqual(self.refused(self.alice, "/api/team/send", {"to": ["dan"], "text": "For the first Dan", "inTeam": key})[0], 409)
        self.ok(self.alice, "POST", "/api/team/send", {"to": ["dan"], "text": "Hi", "inTeam": self.team(self.alice)["link"]["key"]})

    def test_notes_on_their_way_go_out_before_the_leave(self):
        outbox = json.dumps([{"clientId": "waits-in-outbox", "path": "/api/send", "body": {"clientId": "waits-in-outbox", "to": ["dan"], "text": "Please stop the release", "fyi": False}}])
        (self.alice.board_dir / "outbox.json").write_text(outbox)
        self.assertEqual(self.team(self.alice)["link"]["unsent"], 1)
        self.ok(self.alice, "POST", "/api/team/leave", {})  # at once: the outbox goes by itself only every few seconds
        self.assertTrue(wait_until(lambda: self.got(self.dan), 20))

    def test_a_note_the_hub_never_took_says_so(self):
        self.hub.stop()
        self.assertTrue(wait_until(lambda: self.alice.team_state() == "retrying", 15))
        note, told = self.send(self.alice, "Please stop the release"), self.send(self.alice, "It is out", card="w2", fyi=True)
        self.assertEqual(self.ok(self.alice, "GET", "/api/team")["link"]["unsent"], 2)
        self.assertIn("pending", self.ok(self.alice, "POST", "/api/team/leave", {}))
        waits, line = note["tracking"], "Not sent: the hub did not take it before you left Team"
        for moment in ("while the leave waits", "after it"):
            with self.subTest(moment):
                card = self.alice.card(waits)
                item = self.alice.docs("items")[note["waits"]]["data"]
                self.assertEqual((card["state"], item["title"], item["blocks"]), ("idle", "Your note was not sent", [{"t": "p", "v": line}]))  # it stays, with the words, until the person read that
                self.assertIn("Not delivered: the hub did not take it before you left Team", self.lines(self.alice, "w2"))
            if moment == "while the leave waits":
                self.hub.restart()
                self.assertTrue(wait_until(lambda: self.alice.team_state() == "not joined", 40))
        time.sleep(1)
        self.assertEqual(self.got(self.dan), [])
        self.assertIsNone(told["tracking"])

    def test_a_reply_of_an_older_board_does_not_reach_the_next_team(self):
        """A 0.45.0 board has no mark on the note, and names it in what it sends: the hub refuses."""
        told = "note-" + self.send(self.dan, "Just so you know", to=["alice"], fyi=True)["note"]
        self.assertTrue(wait_until(lambda: told in self.alice.docs("streams"), 10))
        other_dan, change = self.next_team()
        change()
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": told, "data": {"team": {"teamLeft": None}}}], "page": True})
        self.ok(self.alice, "POST", "/api/team/reply", {"card": told, "text": "For the first Dan"})
        self.assertTrue(wait_until(lambda: any("this answers a note this team does not have" in line for line in self.lines(self.alice, told)), 10), self.lines(self.alice, told))
        self.assertEqual(self.got(other_dan), [])

    def test_cards_ticked_public_wait_for_an_answer_in_the_next_team(self):
        _, change = self.next_team()
        self.ok(self.mia, "POST", "/api/team/visibility", {"visibility": "private"})
        self.between = lambda: [self.write(self.alice, card_id, no=20 + int(card_id[1]), title="Only for the first team", state="idle", private=False) for card_id in ("p1", "p2")]
        change()
        link = self.team(self.alice)["link"]
        self.assertEqual((link["sharing"], link["ask"], link["ticked"], link["visibility"]), ("asking", "ticked", 2, "private"))
        reads = lambda card_id: self.mia.call("GET", "/api/team/card?member=alice&id=" + card_id)[0]
        time.sleep(3)  # the quiet time of the tests is half a second
        self.assertEqual([reads("p1"), reads("p2")], [404, 404])
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "choose", "cards": ["p2"], "page": True})
        self.assertTrue(wait_until(lambda: reads("p2") == 200, 10))
        self.assertEqual((reads("p1"), self.alice.card("p1")["private"], self.alice.card("p2")["private"]), (404, True, False))

    def test_new_only_after_a_join_counts_earlier_ticks_for_nothing(self):
        self.between = lambda: self.write(self.alice, "p1", no=21, title="Only for the first team", state="idle", private=False)
        _, change = self.next_team()
        change()
        link = self.team(self.alice)["link"]
        self.assertEqual((link["ask"], link["ticked"]), ("join", 1))
        # The admin makes the team private before Alice answers: her tick of before still waits for her.
        self.ok(self.mia, "POST", "/api/team/visibility", {"visibility": "private"})
        self.assertTrue(wait_until(lambda: self.ok(self.alice, "GET", "/api/team")["link"]["ask"] == "ticked", 10))
        self.ok(self.mia, "POST", "/api/team/visibility", {"visibility": "public"})
        self.assertTrue(wait_until(lambda: self.ok(self.alice, "GET", "/api/team")["link"]["ask"] == "join", 10))
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "new-only"})
        self.assertIs(self.alice.card("p1")["private"], True)
        # Later the same answer leaves her own ticks alone.
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "p1", "data": {"private": False}}], "page": True})
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "new-only"})
        self.assertIs(self.alice.card("p1")["private"], False)

    def test_tracking_the_same_ids_in_the_next_team_makes_a_new_card(self):
        track = {"member": "dan", "card": "w3", "filter": {"kind": "any"}}
        old = self.ok(self.alice, "POST", "/api/team/track", track)["card"]
        other_dan, change = self.next_team()
        self.ok(other_dan, "POST", "/api/team/share", {"answer": "all"})
        self.write(other_dan, "w3", no=3, title="Another gate", state="running")
        change()
        self.assertTrue(wait_until(lambda: self.alice.call("GET", "/api/team/card?member=dan&id=w3")[0] == 200, 20))
        new = self.ok(self.alice, "POST", "/api/team/track", track)["card"]
        self.assertEqual((old, new), ("track-card-dan-w3", "track-card-dan-w3-2"))
        self.assertEqual((self.alice.card(new)["title"], self.alice.card(new)["state"], self.alice.card(old)["state"]), ("Dan's W3: Another gate", "blocked", "done"))
        self.assertEqual(self.ok(self.alice, "POST", "/api/team/track", dict(track, filter={"kind": "done"}))["card"], new)
        self.ok(other_dan, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w3", "data": {"state": "done"}}], "personSaidSo": True})
        self.assertTrue(wait_until(lambda: self.alice.card(new)["state"] == "you", 15))

    def test_a_card_with_a_link_or_a_token_stays_at_home(self):
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "all"})
        token = json.loads((self.alice.board_dir / "team.json").read_text())["token"]
        texts = {"s1": self.link(self.alice, "invite", name="Noa", role="admin"), "s2": self.link(self.alice, "pass"),
                 "s3": "X-River-Token: " + "aB3dE5" * 7 + ".first", "s4": token.split(".")[0]}
        for n, (card_id, text) in enumerate(texts.items()):
            self.write(self.alice, card_id, no=30 + n, title="With a secret", state="idle", summary="Send Noa " + text + " today")
        self.write(self.alice, "s9", no=39, title="Without", state="idle")
        self.assertTrue(wait_until(lambda: self.dan.call("GET", "/api/team/card?member=alice&id=s9")[0] == 200, 15))
        marks = self.team(self.alice)["link"]["marks"]
        self.assertEqual({card_id: (marks[card_id]["status"], all(found["approvable"] for found in marks[card_id]["findings"])) for card_id in texts}, dict.fromkeys(texts, ("held", False)))  # Share anyway cannot let it go
        self.assertEqual([self.dan.call("GET", "/api/team/card?member=alice&id=" + card_id)[0] for card_id in texts], [404] * 4)

    def send(self, board, text, to=("dan",), **more):
        return self.ok(board, "POST", "/api/team/send", dict({"to": list(to), "text": text}, **more))

    def test_leaving_ends_what_followed_the_team(self):
        alice, dan = self.alice, self.dan
        waits, answered = older(alice, self.send(alice, "Can you review?"))["tracking"], older(alice, self.send(alice, "And this?"))
        self.assertTrue(wait_until(lambda: "note-" + answered["note"] in dan.docs("streams"), 10))
        self.ok(dan, "POST", "/api/team/reply", {"card": "note-" + answered["note"], "text": "Yes, tomorrow"})
        self.assertTrue(wait_until(lambda: alice.card(answered["tracking"])["state"] == "you", 10))
        follows = self.ok(alice, "POST", "/api/team/track", {"member": "dan", "card": "w3", "filter": {"kind": "any"}})["card"]
        self.ok(alice, "POST", "/api/team/blockedby", {"card": "w2", "member": "dan", "on": "w3"})
        note = "note-" + self.send(dan, "A question for you", to=["alice"])["note"]
        told = "note-" + self.send(dan, "Just so you know", to=["alice"], fyi=True)["note"]
        self.assertTrue(wait_until(lambda: {note, told} <= set(alice.docs("streams")), 10))
        gone = self.ok(alice, "POST", "/api/team/track", {"member": "dan", "card": "w4", "filter": {"kind": "any"}})["card"]
        self.ok(alice, "POST", "/api/team/untrack", {"card": gone})
        self.assertEqual({card: alice.card(card)["state"] for card in (waits, follows, "w2")}, {waits: "blocked", follows: "blocked", "w2": "blocked"})

        self.ok(alice, "POST", "/api/team/leave", {})
        cards = {card_id: doc["data"] for card_id, doc in alice.docs("streams").items()}
        for card_id, line in ((waits, "You left Team. No more answers come to this note."), (follows, "You left Team. This card is not followed any more.")):
            self.assertEqual((cards[card_id]["state"], cards[card_id]["summary"], cards[card_id]["blocked"]), ("done", line, None))
            self.assertIn(line, self.lines(alice, card_id))
            self.assertEqual(cards[card_id]["readAt"], cards[card_id]["updatedAt"])  # the person's own act is no news to them
        # A reply not read yet stays, and Got it ends the card, although Dan has not marked it done.
        self.assertEqual((cards[answered["tracking"]]["state"], alice.docs("items")[answered["tracking"]]["data"]["status"]), ("you", "open"))
        self.ok(alice, "POST", "/api/team/done", {"card": answered["tracking"]})
        self.assertEqual(alice.card(answered["tracking"])["state"], "done")
        # Her own card that waited on Dan's waits no more, and is hers. What it says of the old team is not on the card itself,
        # whose news and `blocked` the next team reads.
        self.assertEqual([cards["w2"].get(key) for key in ("state", "blockedBy", "blocked", "news")], ["you", None, None, None])
        self.assertIn("You left Team. This card waited on Dan's W3.", self.lines(alice, "w2"))
        left = alice.docs("items")["reply-left-w2"]["data"]
        self.assertEqual((left["status"], left["title"]), ("open", "You left Team. Nobody follows what this card waited on"))
        self.assertIn("This card waited on Dan's W3, Dan's gate.", left["blocks"][0]["v"])
        self.ok(alice, "POST", "/api/team/done", {"card": "w2", "item": "reply-left-w2"})
        self.assertEqual(alice.card("w2")["state"], "idle")
        self.assertTrue(cards[gone]["team"]["teamLeft"])  # also of a card stopped before, so that it is not taken up again
        # Notes she received stay as they were.
        self.assertEqual((cards[note]["state"], cards[told]["state"]), ("incoming", "incoming"))
        self.assertEqual(cards["w1"]["state"], "idle")
        self.assertNotIn("teamLeft", json.dumps(cards["w1"]))

    def test_a_tracked_change_not_read_yet_ends_with_got_it(self):
        follows = self.ok(self.alice, "POST", "/api/team/track", {"member": "dan", "card": "w3", "filter": {"kind": "any"}})["card"]
        self.ok(self.dan, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w3", "data": {"news": "Half way"}}]})
        self.assertTrue(wait_until(lambda: self.alice.card(follows)["state"] == "you", 15))
        self.ok(self.alice, "POST", "/api/team/leave", {})
        self.assertEqual(self.alice.card(follows)["state"], "you")
        self.ok(self.alice, "POST", "/api/team/done", {"card": follows})
        self.assertEqual(self.alice.card(follows)["state"], "done")

    def test_nothing_of_the_old_team_goes_to_the_next(self):
        """Alice goes on to a team with another Dan, whose id is "dan" too."""
        alice = self.alice
        note = "note-" + self.send(self.dan, "A question for you", to=["alice"])["note"]
        told = "note-" + self.send(self.dan, "Just so you know", to=["alice"], fyi=True)["note"]
        quiet = "note-" + self.send(self.dan, "And another", to=["alice"])["note"]
        self.assertTrue(wait_until(lambda: {note, told, quiet} <= set(alice.docs("streams")), 10))
        self.ok(alice, "POST", "/api/team/take", {"card": note})
        mia = self.opened("Mia", "Platform")
        invite = lambda name: self.link(mia, "invite", name=name)
        other_dan = self.join(self.board("Dan"), link=invite("Dan"))
        self.ok(alice, "POST", "/api/team/leave", {})
        self.join(alice, link=invite("Alice"))
        self.assertEqual((json.loads((alice.board_dir / "team.json").read_text())["memberId"], sorted(m["id"] for m in self.team(alice)["members"])), ("alice", ["alice", "dan", "mia"]))
        left = "this note came from a team you have left: no words can go out to its people"
        self.assertEqual(self.refused(alice, "/api/team/reply", {"card": note, "text": "For the first Dan"}), (409, left))
        self.assertEqual(self.refused(alice, "/api/team/reply", {"card": told, "text": "For the first Dan"}), (409, left))
        self.assertEqual(self.refused(alice, "/api/team/done", {"card": note, "text": "For the first Dan"}), (409, left))
        self.ok(alice, "POST", "/api/team/done", {"card": note})
        self.ok(alice, "POST", "/api/team/take", {"card": quiet})
        self.ok(alice, "POST", "/api/team/done", {"card": quiet})
        self.ok(alice, "POST", "/api/team/done", {"card": told})
        # A note of the new team, which arrives after anything the calls above could have sent.
        last = "note-" + self.send(alice, "Hello, other Dan")["note"]
        self.assertTrue(wait_until(lambda: last in other_dan.docs("streams"), 10))
        self.assertEqual([card for card in other_dan.docs("streams") if card.startswith("note-")], [last])
        self.assertNotIn("Not delivered", json.dumps(alice.docs("talk")))
        [folder] = [path for path in (self.hub.root / "teams").iterdir() if path.name != "first"]
        self.assertNotIn("first Dan", "".join(path.read_text() for path in folder.rglob("*") if path.is_file()))

    def test_a_tracked_change_of_the_next_team_is_not_taken_for_an_old_one(self):
        """Events count from 1 on every team, and Alice's id is the same on both. The lines stand for those of the first
        team, from before a token named its team."""
        track = {"member": "dan", "card": "w3", "filter": {"kind": "any"}}
        change = lambda board, news: self.ok(board, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w3", "data": {"news": news}}]})
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "set", "collection": "talk", "doc_id": "hub-tracked-alice-" + str(n), "data": {
            "stream": "w1", "item": "", "who": "team", "kind": "note", "text": "Old", "at": "2026-12-01T10:00:00Z"}} for n in range(1, 40)]})
        mia = self.opened("Mia", "Platform")
        invite = lambda name: self.link(mia, "invite", name=name)
        other_dan = self.join(self.board("Dan"), link=invite("Dan"))
        self.ok(other_dan, "POST", "/api/team/share", {"answer": "all"})
        self.write(other_dan, "w3", no=3, title="Another gate", state="running")
        self.ok(self.alice, "POST", "/api/team/leave", {})
        self.join(self.alice, link=invite("Alice"))
        self.assertTrue(wait_until(lambda: self.alice.call("GET", "/api/team/card?member=dan&id=w3")[0] == 200, 20))
        self.ok(self.alice, "POST", "/api/team/track", track)
        change(other_dan, "Second team")
        self.assertTrue(wait_until(lambda: any("Second team" in line for line in self.lines(self.alice, "track-card-dan-w3")), 15), self.lines(self.alice, "track-card-dan-w3"))


# The page.

SHIM = """
const asked = (name, answer) => { window.board.team[name] = async (body) => { calls.push([name, body === undefined ? null : body]); if (fixture.refuse && fixture.refuse[name]) throw new Error(fixture.refuse[name]); return answer; }; };
for (const [name, answer] of Object.entries({ join: {}, open: {}, rename: {}, leave: {}, close: {}, pass: { link: "http://hub:8790/join/secret.open", expiresAt: "2026-12-30T10:00:00Z" }, server: fixture.serverTeams })) asked(name, answer);
let said = []; window.confirm = (text) => { said.push(text); return true; };
const button = (root, label) => [...root.querySelectorAll("button")].find(b => b.textContent === label);
const wide = () => document.documentElement.scrollWidth - innerWidth;
teamRefresh();  // the page read the server before these stood in
"""
TEAMS = {"most": 20, "teams": [{"id": "first", "name": "Core", "members": 3, "bytes": 2500000, "lastUse": "2026-12-23T10:00:00Z", "owners": True},
                               {"id": "ab12cd34", "name": "Platform", "members": 2, "bytes": 90000, "lastUse": "2026-12-22T10:00:00Z", "owners": False}]}


OTHER_TEAM = "These words were for Alice in another team. Your words are kept. Choose who gets them."


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team

    def at_both_widths(self, fixture, script):
        """The script's result at 1280 px, after the same one at 760 px, neither wider than the window."""
        for width in (760, 1280):
            result = self.probe(fixture, SHIM + script, hash="#team/settings", width=width)
            self.assertLessEqual(result["wide"], 0, width)
        return result

    def test_a_board_on_no_team_has_two_ways(self):
        result = self.at_both_widths({}, """
const join = byId("teamJoinBox"), open = byId("teamOpenBox");
const result = { heads: [...byId("teamBody").querySelectorAll(".sub")].map(h => h.textContent), wide: wide() };
result.says = open.textContent.includes("Whoever runs this server can read the cards your team shares, and its notes and replies.") && join.textContent.includes("notes and replies");
type(byId("teamOpenLink"), " http://hub:8790/open/x "); type(byId("teamOpenTeam"), "Platform"); type(byId("teamOpenName"), "Mia");
render(); result.kept = [byId("teamOpenLink").value, byId("teamOpenTeam").value, byId("teamOpenName").value];
button(byId("teamOpenBox"), "Open the team").click(); await wait(100); result.cleared = byId("teamOpenTeam").value;
type(byId("teamJoinLink"), "http://hub:8790/join/y"); button(byId("teamJoinBox"), "Join").click(); await wait(100);
result.sent = calls.filter(c => c[0] === "open" || c[0] === "join").map(([name, body]) => [name, Object.assign({}, body, { timeZone: typeof body.timeZone })]);
finish(result);
""")
        self.assertEqual(result["heads"], ["Join with a link", "Open a new team"])
        self.assertTrue(result["says"])
        self.assertEqual((result["kept"], result["cleared"]), ([" http://hub:8790/open/x ", "Platform", "Mia"], ""))
        self.assertEqual(result["sent"], [["open", {"link": "http://hub:8790/open/x", "team": "Platform", "name": "Mia", "timeZone": "string"}], ["join", {"link": "http://hub:8790/join/y", "timeZone": "string"}]])

    def owners(self, **extra):
        team = self.team(name="Core", server={"owner": True}, **extra)
        team["link"].update(admin=True, manager=False, team="Its old name")
        return {"team": team, "serverTeams": TEAMS}

    def test_the_owner_sees_the_server(self):
        result = self.at_both_widths(self.owners(), """
await wait(100);
const box = () => byId("teamServer"), rows = () => [...byId("serverTeams").querySelectorAll("tr")].slice(1).map(r => [...r.children].map(c => c.textContent));
const result = { rows: rows().map(r => [r[0], r[1], r[2], r[4]]), wide: wide(), line: byId("teamLinkLine").textContent };
button(box(), "Let someone open a team").click(); await wait(100); result.link = box().textContent.includes("http://hub:8790/join/secret.open");
button(box(), "Close...").click(); await wait(100); result.focus = document.activeElement.id; result.tall = byId("serverCloseName").offsetHeight;
const go = () => button(byId("serverClose"), "Close the team"); result.asks = byId("serverClose").textContent;
result.off = go().disabled; type(byId("serverCloseName"), "Platfor"); result.half = go().disabled; type(byId("serverCloseName"), "Platform"); result.named = go().disabled;
render(); result.redrawn = go().disabled; result.wide = Math.max(result.wide, wide()); go().click(); await wait(100); result.closed = !byId("serverClose");
result.sent = calls.filter(c => ["close", "pass"].includes(c[0]));
finish(result);
""")
        self.assertEqual(result["rows"], [["Core", "3", "2.4 MB", "your team"], ["Platform", "2", "88 KB", "Close..."]])
        self.assertTrue(result["line"].startswith("Core on http://hub:8790, as Bob (admin)"), result["line"])
        self.assertTrue(result["link"])
        self.assertEqual(result["focus"], "serverCloseName")
        self.assertLess(result["tall"], 60)
        self.assertIn("Its 2 members are off the team at once", result["asks"])
        self.assertIn("kept for 30 days", result["asks"])
        self.assertEqual((result["off"], result["half"], result["named"], result["redrawn"], result["closed"]), (True, True, False, False, True))
        self.assertEqual(result["sent"], [["pass", None], ["close", {"team": "ab12cd34", "name": "Platform"}]])

    def test_who_does_not_own_the_server_sees_none_of_it(self):
        look = """
await wait(100);
finish({ server: !!byId("teamServer"), rename: !!byId("teamRename"), read: calls.some(c => c[0] === "server"), wide: wide() });
"""
        for server, admin, wanted in (({"owner": False}, True, [False, True, False]), ({"owner": False}, False, [False, False, False]), (None, True, [False, False, False])):
            fixture = self.owners()
            fixture["team"].update(server=server)
            fixture["team"]["link"].update(admin=admin)
            result = self.probe(fixture, SHIM + look, hash="#team/settings")
            self.assertEqual([result["server"], result["rename"], result["read"]], wanted, (server, admin))

    def test_an_admin_renames_the_team(self):
        result = self.at_both_widths(self.owners(), """
await wait(100);
const result = { shows: byId("teamRename").value, wide: wide() };
byId("teamRenameSave").click(); await wait(50); result.same = calls.some(c => c[0] === "rename");
type(byId("teamRename"), " Platform team "); render(); result.kept = byId("teamRename").value; byId("teamRenameSave").click(); await wait(100);
result.sent = calls.filter(c => c[0] === "rename"); result.after = byId("teamRename").value;
finish(result);
""")
        self.assertEqual((result["shows"], result["same"], result["kept"], result["after"]), ("Core", False, " Platform team ", "Core"))
        self.assertEqual(result["sent"], [["rename", {"name": "Platform team"}]])

    def test_leaving_says_first_what_happens(self):
        fixture = self.owners()
        fixture["docs"] = {"streams": [
            {"id": "track-a", "no": 1, "title": "To Alice", "state": "blocked", "blocked": "Sent", "team": {"role": "sender", "to": [], "status": {}}},
            {"id": "track-card-alice-a12", "no": 2, "title": "Alice's W12", "state": "blocked", "blocked": "Tracking", "team": {"track": {"member": "alice", "card": "a12", "filter": {"kind": "any"}}}},
            {"id": "track-b", "no": 3, "title": "Ended", "state": "done", "team": {"role": "sender", "to": [], "status": {}}},
            {"id": "note-c", "no": 4, "title": "From Alice", "state": "idle", "team": {"role": "recipient", "from": {"id": "alice", "name": "Alice"}}}]}
        script = SHIM + """
await wait(100); button(byId("teamLinkLine"), "Leave").click(); await wait(100);
finish({ said, left: calls.some(c => c[0] === "leave") });
"""
        result = self.probe(fixture, script, hash="#team/settings")
        self.assertTrue(result["left"])
        [said] = result["said"]
        self.assertTrue(said.startswith("Leave Core?\n\nTeammates no longer see your cards once the server confirms it. No notes come to this board any more, and the ones you have stay on it. "
                                        "2 cards that follow a note or a teammate's card end, with a line that says so.\n\nYou own this server."), said)
        fixture["team"]["server"]["owner"], fixture["docs"] = False, {}
        [said] = self.probe(fixture, script, hash="#team/settings")["said"]
        self.assertNotIn("own this server", said)
        self.assertNotIn("on the way", said)
        fixture["team"]["link"]["unsent"] = 2
        self.assertIn("2 notes of yours are still on the way. They go out first. If the server does not answer, they are not sent", self.probe(fixture, script, hash="#team/settings")["said"][0])
        self.assertNotIn(" end", said)

    def test_nothing_of_a_team_stays_in_the_page_after_a_change(self):
        fixture = self.owners()
        fixture["team"]["link"].update(key="team-a", joinedAt="2026-12-01T10:00:00Z")
        fixture["docs"] = {"streams": [{"id": "w1", "no": 1, "title": "One", "state": "idle"}, {"id": "w2", "no": 2, "title": "Two", "state": "idle"}],
                           "meta": [{"id": "overview", "text": "Words of team A", "at": "2026-12-20T10:00:00Z", "window": "today"}]}
        result = self.at_both_widths(fixture, """
await wait(100);
let invites = [{ id: "i1", name: "Noa of team A", role: "member", admin: false, manager: false, expiresAt: "2026-12-30T10:00:00Z", usedAt: null }], info = team;
window.board.team.invites = async () => ({ invites }); window.board.team.info = async () => info;
window.board.team.invite = async (b) => ({ invite: { name: b.name, expiresAt: "2026-12-30T10:00:00Z" }, link: "http://hub:8790/join/LINK-OF-TEAM-A" });
await loadInvites(); type(byId("teamInviteName"), "Noa of team A"); button(byId("teamBody"), "New link").click(); await wait(200);
type(byId("teamRename"), "Half a name"); teamView.filter.people = ["alice"]; Object.assign(boxOf(state.streams[0]), { whom: "new:alice", toName: "Alice", inTeam: teamKey, reply: "For Alice of A" });
sendingTo["about:alice:a12"] = { to: ["alice"], text: "About hers", waits: true, inTeam: teamKey, about: { member: "alice", card: "a12" } };
const seen = () => byId("teamBody").textContent, result = { before: [seen().includes("LINK-OF-TEAM-A"), seen().includes("Noa of team A"), !!overviewOf(overviewDoc(), "today")], wide: wide() };
invites = []; info = Object.assign({}, info, { name: "Platform", server: { owner: false }, link: Object.assign({}, info.link, { team: "Platform", key: "team-b", joinedAt: "2026-12-23T10:00:00Z" }) });
await loadTeam(); await wait(200);
result.after = [seen().includes("LINK-OF-TEAM-A"), seen().includes("Noa of team A"), !!overviewOf(overviewDoc(), "today")]; result.name = byId("teamRename").value; result.people = teamView.filter.people;
const held = (id) => { const s = state.streams.find(c => c.id === id), bar = noteBox(s); return [bar.querySelector("textarea").value, bar.querySelector(".sendpart").disabled, bar.querySelector("[role=alert]").textContent]; }; result.form = held("w1"); result.about = "about:alice:a12" in sendingTo; result.server = serverForm.teams;
// A form kept over a reload of the window, from a page of team A.
Object.assign(boxOf(state.streams[1]), { whom: "new:alice", toName: "Alice", inTeam: "team-a 2026-12-01T10:00:00Z bob", reply: "Kept" }); await loadTeam(); result.kept = held("w2");
finish(result);
""")
        self.assertEqual((result["before"], result["after"]), ([True] * 3, [False] * 3))
        self.assertEqual((result["name"], result["people"], result["server"], result["about"]), ("Platform", [], None, False))
        self.assertEqual((result["form"], result["kept"]), (["For Alice of A", True, OTHER_TEAM], ["Kept", True, OTHER_TEAM]))

    def test_the_question_about_cards_ticked_before(self):
        fixture = {"team": self.team(server={"owner": False}), "docs": {"streams": [
            {"id": "p1", "no": 1, "title": "Ticked one", "state": "idle", "private": False}, {"id": "p2", "no": 2, "title": "Ticked two", "state": "idle", "private": False}, {"id": "w3", "no": 3, "title": "No tick", "state": "idle"}]}}
        fixture["team"]["link"].update(sharing="asking", ask="ticked", ticked=2, visibility="private", cards=3)
        result = self.at_both_widths(fixture, """
const box = () => byId("teamConsent"), all = [...box().querySelectorAll("button")].map(b => b.textContent); byId("pickPublic-s:").click(); await wait(30); const result = { all, says: box().firstChild.textContent, buttons: [...box().querySelectorAll(".choice button")].map(b => b.textContent), first: box().querySelector("button.primary").textContent, wide: wide() };
button(box(), "Choose...").click(); await wait(50); result.list = [...box().querySelectorAll("label")].map(l => l.textContent.trim());
box().querySelector("input").click(); button(box(), "Share the ticked cards").click(); button(box(), "Share none of them").click(); await wait(50);
result.sent = calls.filter(c => c[0] === "share").map(c => c[1]); finish(result);
""".replace("const box = ", "asked(\"share\", {}); const box = ", 1))
        self.assertEqual(result["says"], "Your team sees only the cards you make public. 2 cards are public from before you joined. Nothing is shared until you answer.")
        self.assertEqual(result["all"], ["Public", "Private", "Share nothing"])  # the boards of a private team start private
        self.assertEqual((result["buttons"], result["first"]), (["Share none of them", "Share all 2", "Choose..."], "Share none of them"))
        self.assertEqual(result["list"], ["W1 Ticked one", "W2 Ticked two"])
        stood = [{"session": "", "cards": ["p1", "p2", "w3"]}]
        self.assertIn({"answer": "new-only", "seen": stood}, result["sent"])
        self.assertIn({"answer": "choose", "cards": ["p1"], "seen": stood}, result["sent"])

    def test_a_card_that_followed_a_team_left_does_not_say_tracking(self):
        track = {"member": "alice", "card": "a12", "filter": {"kind": "any"}, "label": "W12"}
        cards = [{"id": "track-card-alice-a12", "no": 1, "title": "Alice's W12", "state": "done", "summary": "You left Core.", "team": {"track": track, "teamLeft": True}},
                 {"id": "track-card-alice-a13", "no": 2, "title": "Alice's W13", "state": "done", "team": {"track": dict(track, card="a13")}}]
        result = self.probe({"team": self.team(), "docs": {"streams": cards}}, """
const says = (id) => byId("head-" + id).textContent.includes("Tracking");
finish({ left: says("track-card-alice-a12"), stopped: says("track-card-alice-a13") });
""")
        self.assertEqual((result["left"], result["stopped"]), (False, True))

    def test_a_note_of_a_team_left_takes_no_words(self):
        fixture = {"team": self.team(), "docs": {
            "streams": [{"id": "note-a", "no": 1, "title": "From Dan", "state": "idle", "team": {"noteId": "a", "role": "recipient", "from": {"id": "dan", "name": "Dan"}, "teamLeft": True}}],
            "items": [{"id": "note-a", "stream": "note-a", "askedBy": "team", "status": "closed", "title": "Hi", "blocks": []}]}}
        result = self.probe(fixture, """
drafts["tell:note-a"] = { reply: "Words", proposal: "", open: true };
const form = tellForm(state.streams[0]);
finish({ off: [...form.querySelectorAll("button")].map(b => [b.textContent, b.disabled]), says: form.textContent });
""")
        self.assertEqual(result["off"], [["Send and mark as done", True], ["Mark as done (without reply)", False], ["Cancel", False]])
        self.assertIn("not on the team any more", result["says"])


if __name__ == "__main__":
    unittest.main()
