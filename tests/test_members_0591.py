"""Tests of 0.59.1, an admin removes a member and closes their own team: who may, on the hub, what the boards of the others are told, and what
becomes of the cards on a board whose person was taken out. And a card that goes back to its own wait once its last ask closes. A hub in
this process, and boards on loopback. The page's part is in test_members_page_0591.py.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_members_0591.py
"""

import http.client
import json
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_team
from test_backlog_0590 import BacklogCase
from test_discussions_link_0580 import DiscussionCase, press
from test_hub import river_hub
from test_hub_teams import ServerTest, tree
from test_notes_clear_0550 import NotesCase, ago
from test_team_knowledge_0590 import FINDING, KnowledgeCase
import board_backlog
import board_team
import board_teams

TODAY = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d")
IN_30_DAYS = lambda: (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d")


class HubTest(ServerTest):
    """The hub alone. Alice owns the server and is on its first team. Platform is Mia's, with Dan, an admin too, and Eve."""

    def setUp(self):
        self.server = self.serve()
        self.owner = self.hub.member("Alice", "admin")[1]
        self.id, self.mia = self.new_team(self.owner, "Platform", "Mia")
        self.dan, self.eve = self.person(self.mia, "Dan", "admin"), self.person(self.mia, "Eve")

    def remove(self, token, member):
        return self.call("POST", "/api/remove", {"member": member}, token)

    def close(self, token, name="Platform", **body):
        return self.call("POST", "/api/close", dict({"name": name}, **body), token)

    def gone(self, token):
        status, answer = self.call("GET", "/api/me", token=token)
        self.assertEqual((status, answer["error"]), (401, "unknown or revoked member token"))
        return answer.get("gone")

    def folder(self):
        return self.hub.root / "teams" / self.id


class RemoveTest(HubTest):
    def test_only_an_admin_of_that_team_removes(self):
        before = tree(self.folder())
        self.assertEqual(self.remove(self.eve, "dan"), (403, {"error": "only an admin may do this"}))
        manager = self.person(self.mia, "Finn", "manager")
        self.assertEqual(self.remove(manager, "dan")[0], 403)
        self.assertEqual(self.remove(self.owner, "dan")[0], 404)  # the owner of the server, from another team
        self.assertEqual(self.remove(None, "dan")[0], 401)
        self.assertEqual({path: found for path, found in tree(self.folder()).items() if path in before and "invites" not in path}, {path: found for path, found in before.items() if "invites" not in path})
        self.assertEqual(self.remove(self.mia, "dan"), (200, {"removed": "dan"}))

    def test_what_is_no_member_is_refused(self):
        for member in ("nobody", "../members/dan", "", None, 5, ["dan"], {"id": "dan"}):
            self.assertEqual(self.remove(self.mia, member)[0], 404, member)
        self.assertEqual(self.gone(None), None)

    def test_the_removed_one_is_told_who_did_it(self):
        self.remove(self.mia, "eve")
        gone = self.gone(self.eve)
        self.assertEqual((gone["why"], gone["by"]), ("removed", {"id": "mia", "name": "Mia"}))
        self.assertTrue(gone["at"].startswith(TODAY()[:7]))
        for method, path in (("GET", "/events"), ("POST", "/api/send"), ("POST", "/api/leave"), ("GET", "/api/shared")):
            self.assertEqual(self.call(method, path, {} if method == "POST" else None, self.eve)[1]["gone"]["why"], "removed", path)
        self.assertEqual(self.hub.command("remove", "dan", "--team", self.id).returncode, 0)  # at the server's machine nobody is named
        self.assertEqual((self.gone(self.dan)["why"], self.gone(self.dan)["by"]), ("removed", None))

    def test_a_stranger_is_told_nothing(self):
        self.remove(self.mia, "eve")
        secret = self.eve.split(".")[0]
        for token in (secret, secret + ".first", secret + ".*", secret + "..", secret + ".nowhere", "x" * 43 + "." + self.id, "." + self.id, "." + self.id + ".", secret[:-1] + "." + self.id):
            self.assertIsNone(self.gone(token), token.replace(secret, "<secret>"))

    def test_one_who_left_was_not_removed(self):
        self.ok("POST", "/api/leave", {}, self.eve)
        self.assertEqual((self.gone(self.eve)["why"], self.gone(self.eve)["by"]), ("left", None))

    def test_two_admins_who_remove_each_other_leave_one(self):
        """Both requests are past the first look at who they are before either is carried out. A third admin does not save the first two from it."""
        self.person(self.mia, "Finn", "admin")
        both, real = threading.Barrier(2), river_hub.Handler.body

        def body(handler):
            found = real(handler)
            both.wait(5)
            return found
        answers = {}
        with mock.patch.object(river_hub.Handler, "body", body):
            threads = [threading.Thread(target=lambda token=token, other=other: answers.update({other: self.remove(token, other)[0]})) for token, other in ((self.mia, "dan"), (self.dan, "mia"))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        self.assertEqual(sorted(answers.values()), [200, 401])
        there = {path.stem for path in (self.folder() / "members").glob("*.json")}
        self.assertEqual(len(there & {"mia", "dan"}), 1, there)

    def test_an_admin_who_is_none_any_more_removes_nobody(self):
        real = river_hub.Handler.body

        def body(handler):
            found = real(handler)
            river_hub.set_permissions(self.folder(), "dan", admin=False)
            return found
        with mock.patch.object(river_hub.Handler, "body", body):
            self.assertEqual(self.remove(self.dan, "eve")[0], 403)
            river_hub.set_permissions(self.folder(), "dan", admin=True)
            self.assertEqual(self.close(self.dan)[0], 403)
        self.assertEqual(self.ok("GET", "/api/me", token=self.eve)["id"], "eve")

    def test_a_yes_and_words_of_theirs_stay_with_their_name(self):
        rule = self.ok("POST", "/api/shared/create", {"clientId": "a-rule-here", "kind": "knowledge", "sort": "rule", "title": "Prices", "text": "Net prices."}, self.mia)["card"]
        self.ok("POST", "/api/shared/state", {"clientId": "a-yes-to-it", "card": rule, "state": "in use", "version": 1}, self.eve)
        self.ok("POST", "/api/shared/line", {"clientId": "a-line-of-hers", "card": rule, "text": "Good.", "names": []}, self.eve)
        self.remove(self.mia, "eve")
        found = self.ok("GET", "/api/shared/card?id=" + rule, token=self.mia)
        self.assertEqual((found["card"]["state"], found["card"]["inUse"], found["card"]["summary"]["yes"]["name"]), ("in use", 1, "Eve"))
        self.assertEqual([(line["by"]["name"], line["text"]) for line in found["lines"]], [("Eve", "Good.")])

    def test_they_come_back_as_somebody_new(self):
        self.remove(self.mia, "eve")
        again = self.person(self.mia, "Eve")
        self.assertEqual(self.ok("GET", "/api/me", token=again)["id"], "eve-2")
        self.assertEqual(self.gone(self.eve)["why"], "removed")

    def test_the_roster_says_which_member_owns_the_server(self):
        bea = self.hub.member("Bea", "admin")[1]
        self.assertEqual(self.ok("GET", "/api/members", token=bea)["server"], {"owner": False, "ownerHere": "alice"})
        self.assertEqual(self.ok("GET", "/api/members", token=self.mia)["server"], {"owner": False, "ownerHere": None})


class CloseTest(HubTest):
    def test_only_an_admin_closes_and_only_their_own_team(self):
        self.assertEqual(self.close(self.eve), (403, {"error": "only an admin may do this"}))
        self.assertEqual(self.close(None)[0], 401)
        other, nora = self.new_team(self.owner, "Other", "Nora")
        # Naming another team, by its id or its name, closes neither.
        self.assertEqual(self.close(nora, team=self.id), (409, {"error": "that is not the team's name: nothing was closed"}))
        for name in ("platform", "Plat", "", None, 5, ["Platform"]):
            self.assertEqual(self.close(self.mia, name)[0], 409, name)
        self.assertEqual({path.name for path in (self.hub.root / "teams").iterdir()}, {"first", self.id, other})
        self.assertEqual(self.close(self.mia, " Platform "), (200, {"closed": self.id, "keptDays": 30}))
        self.assertEqual({path.name for path in (self.hub.root / "teams").iterdir()}, {"first", other})
        self.assertEqual(self.ok("GET", "/api/me", token=nora)["id"], "nora")

    def test_everybody_is_told_who_closed_it_and_until_when(self):
        self.remove(self.mia, "eve")
        self.close(self.dan)
        for token in (self.mia, self.dan):
            gone = self.gone(token)
            self.assertEqual((gone["why"], gone["by"], gone["until"]), ("closed", {"id": "dan", "name": "Dan"}, IN_30_DAYS()))
        self.assertEqual(self.gone(self.eve)["why"], "removed")  # she was out before
        self.assertIsNone(self.gone("x" * 43 + "." + self.id))
        self.assertIsNone(self.gone(self.mia.split(".")[0]))

    def test_the_owner_of_the_server_is_not_named_to_another_team(self):
        self.ok("POST", "/api/teams/close", {"team": self.id, "name": "Platform"}, self.owner)
        self.assertEqual((self.gone(self.mia)["why"], self.gone(self.mia)["by"]), ("closed", None))

    def test_the_team_of_the_servers_owner_stays(self):
        bea = self.hub.member("Bea", "admin")[1]
        for token in (bea, self.owner):
            status, answer = self.close(token, "Team")
            self.assertEqual(status, 409)
            self.assertIn("the owner of this server is on this team", answer["error"])
            self.assertIn("made the owner first", answer["error"])
        self.assertEqual(self.hub.command("owner", "--name", "Mia", "--team", self.id).returncode, 0)
        self.assertEqual(self.close(bea, "Team")[0], 200)
        self.assertEqual(self.close(self.mia)[0], 409)

    def test_a_closed_team_is_whole_when_it_comes_back(self):
        """What the reference says of bringing a team back, and closing it a second time."""
        self.ok("POST", "/api/shared/create", {"clientId": "a-card-here", "kind": "discussion", "title": "Prices", "blocks": []}, self.mia)
        before = tree(self.folder(), leave_out=("clients", "events", "features"))
        self.close(self.dan)
        kept = self.hub.root / "closed" / (self.id + "." + TODAY())
        after = tree(kept, leave_out=("clients", "events", "features"))
        self.assertEqual(set(after) - set(before), {"closing.json"})
        self.assertEqual({path: after[path] for path in before}, before)
        kept.rename(self.folder())
        self.server.teams = river_hub.Teams(self.hub.root)
        self.assertEqual([card["title"] for card in self.ok("GET", "/api/shared", token=self.mia)["cards"]], ["Prices"])
        self.close(self.mia)
        self.assertEqual(self.gone(self.dan)["by"]["name"], "Mia")

    def test_a_folder_that_cannot_be_moved_leaves_the_team_open(self):
        with mock.patch.object(river_hub.os, "replace", side_effect=OSError(13, "Permission denied")), self.assertRaises(OSError):
            self.server.teams.close(self.id, "Platform")
        real = river_hub.os.replace

        def stuck(old, new):
            if "closed" in Path(new).parts:
                raise OSError(13, "Permission denied")
            return real(old, new)
        with mock.patch.object(river_hub.os, "replace", stuck), self.assertRaises(OSError):
            self.server.teams.close(self.id, "Platform")
        self.assertFalse((self.folder() / "closing.json").exists())
        self.assertEqual(self.ok("GET", "/api/me", token=self.eve)["id"], "eve")

    def test_two_who_close_it_at_once_hear_the_same(self):
        self.close(self.dan)
        self.assertEqual(self.close(self.mia)[1]["gone"]["by"]["name"], "Dan")

    def test_the_boards_of_a_closed_team_do_not_lock_out_their_address(self):
        with mock.patch.object(river_hub, "FAILED_MAX", 3):
            self.close(self.dan)
            for _ in range(5):
                self.assertEqual(self.gone(self.eve)["why"], "closed")
            fresh = self.hub.join(self.hub.invite("Gil"))
            self.assertEqual(fresh[0], 200)
            for _ in range(3):  # guesses count as before
                self.call("GET", "/api/me", token="made-up." + self.id)
            self.assertEqual(self.call("GET", "/api/me", token="made-up." + self.id)[0], 429)


class PersonsBoard(DiscussionCase):
    """Boards with a real hub. Alice, an admin and the owner of the server, opens Platform's link for Mia: Mia is its admin."""

    def setUp(self):
        super().setUp()
        self.hub.command("role", "--name", "alice", "--admin", "on")
        self.hub.command("owner", "--name", "alice")
        self.until(lambda: self.alice.call("GET", "/api/team")[1]["link"]["admin"])

    def page(self, who, action, status=200, **body):
        """What the page of this member's board gets for a press that the person alone does."""
        connection = http.client.HTTPConnection("127.0.0.1", who.info["port"], timeout=30)
        connection.request("POST", "/api/team/" + action, body=json.dumps(dict({"page": True}, **body)),
                           headers={"Content-Type": "application/json", "X-Board-Token": who.info["token"], "Origin": "http://127.0.0.1:" + str(who.info["port"])})
        response = connection.getresponse()
        answer = json.loads(response.read())
        connection.close()
        self.assertEqual(response.status, status, answer)
        return answer

    def names(self, member):
        return [one["name"] for one in member.call("GET", "/api/team")[1]["members"] or []]

    def off(self, member):
        """The words on this member's board once its cards are settled."""
        self.until(lambda: member.team_state() == "removed from the team", 20)
        self.until(lambda: json.loads((member.board_dir / "team_state.json").read_text()).get("settled"), 20)
        return member.call("GET", "/api/team")[1]["rosterError"]


class BoardTest(PersonsBoard):
    def test_the_removed_one_reads_who_and_everybody_else_sees_it(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        self.write(blake, "streams", "w3", no=3, title="Prices", state="running")
        self.assertEqual(self.page(self.alice, "remove", member="blake"), {"removed": "blake"})
        self.assertEqual(self.names(self.alice), ["Alice", "Cara"])  # from the hub's answer, at once
        self.assertEqual(self.off(blake), "Alice removed you from Team. The cards on your own board stay. To come back you need a new invite from an admin, and are somebody new there. "
                                          "Leave, under Settings, makes this board free for another team.")
        self.until(lambda: self.names(cara) == ["Alice", "Cara"])
        self.assertEqual(blake.card("w3")["state"], "running")
        self.assertIn("removed from the team", blake.cli("team", "send", "--to", "alice", "--text", "Still here?").stderr)
        blake.stop(), blake.start()
        self.assertTrue(self.off(blake).startswith("Alice removed you from Team."))
        self.team(blake, "leave")
        self.assertEqual(blake.cli("team", "join", self.hub.invite("Blake")).returncode, 0)

    def test_only_the_persons_page_does_either(self):
        self.joined("Blake")
        for action, body in (("remove", {"member": "blake"}), ("closeown", {"name": "Team"})):
            self.assertEqual(self.alice.call("POST", "/api/team/" + action, body)[0], 403)
            self.assertEqual(self.alice.call("POST", "/api/team/" + action, dict(body, page=True))[0], 403)
        self.assertEqual(self.names(self.alice), ["Alice", "Blake"])

    def test_a_member_gets_the_hubs_no(self):
        blake = self.joined("Blake")
        self.joined("Cara")
        self.assertEqual(self.page(blake, "remove", 403, member="cara"), {"error": "only an admin may do this"})
        self.assertEqual(self.page(blake, "closeown", 403, name="Team"), {"error": "only an admin may do this"})
        self.assertEqual(blake.team_state(), "connected")

    def test_the_owner_of_the_server_is_not_removed(self):
        blake = self.joined("Blake")
        self.hub.command("role", "--name", "blake", "--admin", "on")
        self.assertIn("owns this server", self.page(blake, "remove", 409, member="alice")["error"])
        self.assertIn("made the owner first", self.page(blake, "closeown", 409, name="Team")["error"])
        self.assertEqual(self.names(blake), ["Alice", "Blake"])

    def test_one_who_is_out_already_is_no_mistake(self):
        self.joined("Blake")
        self.hub.command("remove", "blake")
        self.assertEqual(self.page(self.alice, "remove", member="blake"), {"removed": "blake"})
        self.assertEqual(self.names(self.alice), ["Alice"])

    def test_without_the_server_nothing_happens_and_nothing_waits(self):
        blake = self.joined("Blake")
        self.hub.stop()
        for action, body in (("remove", {"member": "blake"}), ("closeown", {"name": "Team"})):
            self.assertIn("the hub did not answer", self.page(self.alice, action, 502, **body)["error"])
        self.assertEqual(json.loads((self.alice.board_dir / "outbox.json").read_text()), [])
        self.hub.restart()
        self.until(lambda: blake.team_state() == "connected" and self.alice.team_state() == "connected", 30)
        self.assertEqual(self.names(self.alice), ["Alice", "Blake"])

    def test_closing_a_team_from_the_board(self):
        """Mia opens a team on Alice's server, and closes it. Both of its boards say so, and Alice's team goes on."""
        mia = test_team.Board(self, "Mia").start()
        link = self.team(self.alice, "pass")["link"]
        self.team(mia, "open", link=link, team="Platform", name="Mia")
        dan = test_team.Board(self, "Dan").start()
        self.until(lambda: mia.team_state() == "connected")
        self.team(dan, "join", link=self.team(mia, "invite", name="Dan")["link"])
        self.until(lambda: dan.team_state() == "connected" and "Dan" in self.names(mia))
        self.assertEqual(self.page(mia, "closeown", 409, name="Plat"), {"error": "that is not the team's name: nothing was closed"})
        self.assertEqual(self.page(mia, "closeown", name="Platform")["keptDays"], 30)
        self.assertEqual(mia.team_state(), "removed from the team")  # at once, from the hub's answer
        words = " closed Platform. The cards on your own board stay. Its files stay on the server until " + IN_30_DAYS() + ". Until then the owner of the server can bring the team back, and everybody needs a new invite then. " \
                "Leave, under Settings, makes this board free for another team."
        self.assertEqual((self.off(mia), self.off(dan)), ("You" + words, "Mia" + words))
        self.assertIn("this team was closed", dan.cli("team", "send", "--to", "mia", "--text", "Still here?").stderr)
        self.assertEqual(self.alice.team_state(), "connected")
        self.assertEqual(self.team(dan, "leave")["left"], "Platform")

    def test_a_removal_while_the_leave_waits_ends_the_leave(self):
        """Blake left while the server was away. An admin removes them before their board gets through."""
        blake = self.joined("Blake")
        self.hub.stop()
        self.assertIn("pending", self.team(blake, "leave"))
        self.hub.command("remove", "blake")
        self.hub.restart()
        self.until(lambda: blake.team_state() == "not joined", 40)


class WaitsTest(PersonsBoard):
    def test_what_waited_for_the_team_ends_with_a_line(self):
        """Alice's cards when Blake, who is an admin too, removes her: a note that waits, a card blocked by a colleague's, a draft, an answer not read."""
        blake = self.joined("Blake")
        self.hub.command("role", "--name", "blake", "--admin", "on")
        self.hub.command("owner", "--name", "blake")
        self.write(blake, "streams", "b1", no=1, title="Look", state="running")
        self.team(blake, "share", answer="all")
        self.until(lambda: self.alice.call("GET", "/api/team/card?member=blake&id=b1")[0] == 200, 20)
        note = self.ask("blake")
        self.write(self.alice, "streams", "w13", no=13, title="Photos", state="idle")
        self.assertEqual(self.alice.call("POST", "/api/team/blockedby", {"card": "w13", "member": "blake", "on": "b1"})[0], 200)
        self.write(self.alice, "items", "draft", stream="w12", kind="ask", title="Ask Blake", status="open", to="blake", order=1, options=[], blocks=[{"t": "note", "v": "One more"}])
        self.until(lambda: self.page_admin(blake))
        self.page(blake, "remove", member="alice")
        self.off(self.alice)
        self.assertEqual((self.wait(note)["status"], self.wait(note)["reply"]), ("closed", "Not on the team any more"))
        self.assertIn("Blake removed you from Team. No more answers come to this note.", self.lines())
        self.assertEqual(self.alice.card("w13")["state"], "you")
        self.assertNotIn("blockedBy", self.alice.card("w13"))
        self.assertIn("Blake removed you from Team. This card waited on Blake's W1.", self.lines("w13"))
        self.assertEqual(self.docs(self.alice, "items")["draft"]["blocks"][0], {"t": "p", "v": "This note was for Blake of Team, a team you are not on any more."})
        before = len(self.docs(self.alice, "talk"))
        self.restarted(self.alice)
        time.sleep(1)
        self.team(self.alice, "leave")
        self.assertEqual(len(self.docs(self.alice, "talk")), before)  # said once, not again at the start or at Leave
        self.assertFalse(any("You left" in line for line in self.lines() + self.lines("w13")))

    def page_admin(self, member):
        return member.call("GET", "/api/team")[1]["link"]["admin"]

    def test_a_line_that_did_not_go_out_can_be_copied(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.hub.stop()
        self.says(blake, card, "The second one.")
        self.hub.command("remove", "blake")
        self.hub.restart()
        self.off(blake)
        left = self.ask_board(blake, "list")["left"]
        self.assertEqual([(one["text"], one["title"], one["why"]) for one in left], [("The second one.", "Which look for the web shop?", "the hub did not take it before somebody at the server's machine removed you from Team")])


class LinkWordsTest(unittest.TestCase):
    """TeamLink without a server, against answers of a hub."""

    setUp, card = test_team.NoteLinkTest.setUp, test_team.NoteLinkTest.card

    def test_an_older_hub_names_nobody_and_ends_nothing(self):
        self.write_wait_card()
        self.link.mark_removed(401, {"error": "unknown or revoked member token"})
        self.link.settle_removal()
        self.assertEqual(self.link.cached_team()["rosterError"], "This board was removed from the team.")
        self.assertIn("leave, then join with a new invite", self.link.info()["error"])
        self.assertEqual(self.card("w12")["state"], "blocked")

    def write_wait_card(self):
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"state": "blocked", "blocked": "Waiting on Bob's W1", "blockedBy": {"member": "bob", "card": "b1", "label": "W1", "title": "Look"}}}])

    def test_what_a_hub_says_is_looked_at_first(self):
        by = {"id": "bob", "name": "Bob"}
        for gone in ("x", {"why": "left", "by": by}, {"why": "other"}, [], {}):
            self.assertIsNone(board_team.gone_of({"gone": gone}), gone)
        self.assertEqual(board_team.gone_of({"gone": {"why": "closed", "by": "Bob", "until": "soon"}}), {"why": "closed", "by": None, "at": "", "until": None})
        self.link.mark_removed(401, {"gone": {"why": "removed", "by": by, "at": "2026-12-28T10:00:00Z"}})
        self.link.mark_removed(401)  # a second answer without a reason takes nothing away
        self.assertTrue(self.link.removed_words().startswith("Bob removed you from "))

    def test_an_answer_for_a_team_left_meanwhile_says_nothing_of_the_next(self):
        def changes(*args, **more):
            team = json.loads((self.board_dir / "team.json").read_text())
            (self.board_dir / "team.json").write_text(json.dumps(dict(team, token="another", memberId="x")))
            return 401, {"error": "unknown", "gone": {"why": "removed", "by": None}}
        with mock.patch.object(board_team, "hub_request", changes), self.assertRaises(board_team.Refused):
            self.link.ask_hub("GET", "/api/members")
        self.assertFalse(self.link.removed())

    def test_the_list_says_that_a_work_card_is_being_made(self):
        shared, person, at = self.link.shared, {"id": "alice", "name": "Alice"}, ago()
        card = {"id": "c1", "kind": "backlog", "title": "Photos", "state": "taken", "stamp": "x", "owner": person, "ownerAt": at, "createdBy": person, "createdAt": at, "updatedAt": at, "taker": dict(person, at=at),
                "outcome": None, "summary": {"version": 1, "blocks": []}, "suggestions": [], "links": []}
        row = lambda: shared.row({"card": card, "lines": []}, {}, [], "alice", False)["making"]
        self.assertFalse(row())
        shared.backlog.making.add("c1")
        self.assertTrue(row())

    def test_an_older_hub_closes_no_team_for_an_admin(self):
        for server in (None, {"owner": False}):
            self.link.cache["server"] = server
            with mock.patch.object(self.link, "ask_hub", side_effect=AssertionError("asked")), self.assertRaises(board_team.Refused) as refused:
                board_teams.close_own(self.link, {"name": "Team"})
            self.assertEqual((refused.exception.status, str(refused.exception)), (409, board_teams.CANNOT_CLOSE))


class OtherPartsTest(BacklogCase):
    def test_a_taken_card_is_ready_again_and_the_work_card_is_an_ordinary_one(self):
        card = self.put()
        work = self.take(self.blake, card)["work"]
        self.stands(self.alice, card, "taken")
        self.says(self.blake, card, "I begin with the shoes.")
        self.reaches(self.alice, card)
        self.hub.command("remove", "blake")
        self.until(lambda: self.blake.card(work)["teamCard"] is None, 20)
        row = self.stands(self.alice, card, "ready")
        self.assertEqual(row["taker"]["name"], "Blake")
        self.assertEqual(self.texts(self.alice, card), [("Blake", "I begin with the shoes.")])
        self.assertEqual(self.blake.card(work)["title"], "Photos for the web shop")

    def test_no_window_asks_to_give_it_back_while_the_work_card_is_made(self):
        """Another window of Alice reads the list just when the hub has said yes and the work card is not there yet."""
        card = self.put()
        seen = []
        self.assertFalse(self.rows(self.alice)[card]["making"])
        backlog = board_backlog.Backlog(mock.Mock())
        backlog.held = lambda body: {"card": {"id": card, "taker": None, "title": "T", "summary": {"version": 1}}}
        backlog.shared.press_of, backlog.shared.me = lambda body: "a" * 24, lambda: "alice"
        backlog.shared.asks.session_named = lambda name: None
        backlog.work_of = lambda card_id: []
        backlog.shared.to_hub = lambda *args, **more: seen.append(("hub", set(backlog.making)))
        backlog.make = lambda *args: (seen.append(("make", set(backlog.making))), ("w", True))[1]
        backlog.shared.said_changed = lambda: seen.append(("told", set(backlog.making)))
        self.assertEqual(backlog.take({"title": "T", "text": "Go"}), {"work": "w"})
        self.assertEqual(seen, [("hub", {card}), ("make", {card}), ("told", set())])
        backlog.shared.to_hub = mock.Mock(side_effect=board_team.Refused(502, "away"))
        with self.assertRaises(board_team.Refused):
            backlog.take({"title": "T", "text": "Go"})
        self.assertEqual(backlog.making, set())


class KnowledgeStaysTest(KnowledgeCase):
    def test_one_whose_team_was_closed_is_asked_whether_to_keep_an_entry(self):
        card = self.shares(**FINDING)
        name = self.uses(self.blake, card)["entry"]
        root = self.hub.root
        self.hub.stop()
        closed = root / "closed"
        closed.mkdir()
        folder = root / "teams" / "first"
        (folder / "closing.json").write_text(json.dumps({"at": ago(minutes=1), "by": {"id": "alice", "name": "Alice"}}))
        folder.rename(closed / ("first." + TODAY()))
        self.hub.restart()
        self.until(lambda: (self.ask_board(self.blake, "list")["kept"][name]["ended"] or {}).get("why") == "left", 40)
        self.until(lambda: "Alice closed" in self.blake.call("GET", "/api/team")[1]["rosterError"])


class OwnWaitTest(NotesCase):
    """A card with a wait of its own beside an open ask goes back to that wait when its last ask closes."""

    def sends(self, card, **fields):
        """The state of the card after its one ask, which only holds a note, was sent."""
        self.write(self.alice, "streams", card, **dict({"no": 40 + len(self.alice.docs("streams")), "title": card, "state": "you"}, **fields))
        self.write(self.alice, "items", "ask-" + card, stream=card, kind="action", title="Tell Blake", askedBy="claude", status="open", order=1, options=[], blocks=[{"t": "note", "v": "It is ready"}])
        key = self.alice.call("GET", "/api/team")[1]["link"]["key"]
        self.team(self.alice, "send-item", item="ask-" + card, how="self", to=[], inTeam=key)
        self.assertEqual(self.docs(self.alice, "items")["ask-" + card]["status"], "closed")
        return self.alice.card(card)["state"]

    def test_after_a_note(self):
        blocked = {"blocked": "Waiting on W12", "blockedBy": {"card": "w12", "label": "W12", "title": "Web shop"}}
        parked = {"waitingOn": "the photographer", "due": ago(days=-2), "atDue": "check"}
        self.assertEqual(self.sends("a", **blocked), "blocked")
        self.assertEqual(self.alice.card("a")["blockedBy"]["card"], "w12")
        self.assertEqual(self.sends("b", **parked), "parked")
        self.assertEqual(self.sends("c"), "idle")
        # A wait that is over would hold the card for good.
        self.assertEqual(self.sends("d", **dict(parked, due=ago(hours=1))), "idle")
        self.assertEqual(self.sends("e", **dict(parked, waitingOn="")), "idle")
        self.assertEqual(self.sends("f", blocked="Waiting on W99", blockedBy={"card": "w99", "label": "W99"}), "idle")
        self.write(self.alice, "streams", "w12", op="update", state="done")
        self.assertEqual(self.sends("g", **blocked), "idle")

    def test_another_open_ask_keeps_it_with_the_person(self):
        self.write(self.alice, "items", "second", stream="h", kind="question", title="Which?", askedBy="claude", status="open", order=2)
        self.assertEqual(self.sends("h", waitingOn="a run", due=ago(days=-1), atDue="check"), "you")

    def test_after_that_is_all_on_an_answer(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.write(self.alice, "streams", "w12", op="update", state="parked", waitingOn="the photographer", due=ago(days=-2), atDue="ask")
        self.arrived(blake, note)
        self.team(blake, "reply", card="note-" + note, text="Yes")
        self.answered(note)
        self.write(self.alice, "streams", "w12", op="update", state="you")
        self.team(self.alice, "done", card="w12", item="reply-" + note, seen=self.seen(note))
        self.assertEqual(self.alice.card("w12")["state"], "parked")


if __name__ == "__main__":
    unittest.main()
