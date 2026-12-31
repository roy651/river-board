"""Tests of 0.60.1, the links that let somebody onto a team: a link that was made is copied again, one nobody used is removed, or gets a new one in
its place. The same three for the links that open a team. A hub in this process, boards on loopback, and a hub and a board of 0.59.1. The
page's part is in test_invites_page_0601.py.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_invites_0601.py
"""

import http.client
import json
import re
import subprocess
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

import test_hub
import test_team
from test_backlog_0590 import before_the_backlog
from test_hub import river_hub
from test_hub_teams import tree
from test_members_0591 import HubTest, PersonsBoard
import board_share
import board_team
import board_teams
import board_git
import mirror

RELEASED = "65181e4"  # 0.59.1
INVITE_WORDS = "This invite was taken back. Ask an admin of the team for a new one."
PASS_WORDS = "This link was taken back. Ask the owner of the server for a new one."
SERVER = test_team.SERVER


def in_days(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z")


def token_of(link):
    return link.rsplit("/join/", 1)[1]


def at_once(*acts):
    """What each act gave, all started at the same moment."""
    start, given = threading.Barrier(len(acts)), [None] * len(acts)

    def run(number, act):
        start.wait(5)
        given[number] = act()
    threads = [threading.Thread(target=run, args=one) for one in enumerate(acts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    return given


class HubLinksTest(HubTest):
    """Alice owns the server and is on its first team. Platform is Mia's, with Dan, an admin too, and Eve."""

    def made(self, token, name="Gil", role="member"):
        answer = self.ok("POST", "/api/invites", {"name": name, "role": role}, token)
        return answer["invite"]["id"], answer["link"]

    def invites(self, token=None):
        return {one["id"]: one for one in self.ok("GET", "/api/invites", token=token or self.mia)["invites"]}

    def remove_invite(self, token, invite):
        return self.call("POST", "/api/invites/remove", {"id": invite}, token)

    def renew(self, token, invite):
        return self.call("POST", "/api/invites/renew", {"id": invite}, token)

    def opened(self, link):
        """(status, kind, text) for a link that somebody opens in a browser."""
        connection = http.client.HTTPConnection("127.0.0.1", self.hub.port, timeout=10)
        connection.request("GET", urlparse(link).path)
        answer = connection.getresponse()
        text = answer.read().decode()
        connection.close()
        return answer.status, answer.getheader("Content-Type"), text

    def people(self):
        return {path.stem for path in (self.folder() / "members").glob("*.json")}

    def slowly(self):
        """Every look at the links takes a moment after it was read, so that two acts without a lock both see an unused one."""
        real = river_hub.link_records

        def read(folder):
            found = real(folder)
            time.sleep(0.05)
            return found
        return mock.patch.object(river_hub, "link_records", read)

    def test_a_removed_invite_never_works_again(self):
        invite, link = self.made(self.mia)
        self.assertTrue(self.ok("GET", "/api/invites", token=self.mia)["canRemove"])
        self.assertEqual(self.remove_invite(self.dan, invite), (200, {"removed": invite}))  # any admin, not only the one who made it
        self.assertEqual(self.hub.join(link), (410, {"error": INVITE_WORDS}))
        self.assertEqual(self.opened(link), (410, "text/plain; charset=utf-8", INVITE_WORDS))
        self.assertNotIn(invite, self.invites())
        self.assertEqual(self.people(), {"mia", "dan", "eve"})
        self.assertEqual(self.remove_invite(self.mia, invite)[0], 200)  # once more is no mistake
        self.assertEqual(self.renew(self.mia, invite), (409, {"error": "this link was taken back already"}))
        self.assertEqual(self.hub.join(link)[0], 410)
        written = "".join(path.read_text() for path in self.hub.root.rglob("*") if path.is_file())
        self.assertNotIn(token_of(link).split(".")[0], written)

    def test_who_may(self):
        invite, link = self.made(self.mia)
        manager = self.person(self.mia, "Finn", "manager")
        demoted = self.person(self.mia, "Gus", "admin")
        self.ok("POST", "/api/role", {"member": "gus", "admin": False}, self.mia)
        gone = self.person(self.mia, "Hal", "admin")
        self.ok("POST", "/api/remove", {"member": "hal"}, self.mia)
        before = tree(self.folder() / "invites")
        for act in (self.remove_invite, self.renew):
            for who, token, status in (("a member", self.eve, 403), ("a manager", manager, 403), ("one who was an admin", demoted, 403), ("a removed admin", gone, 401), ("nobody", None, 401),
                                       ("the owner of the server, from another team", self.owner, 404)):
                with self.subTest(who):
                    self.assertEqual(act(token, invite)[0], status)
            for wrong in ("nobody", "", None, 5, [invite], {"id": invite}, "../members/dan", "../invites/" + invite, invite.upper() + "x"):
                with self.subTest(wrong=wrong):
                    self.assertEqual(act(self.mia, wrong)[0], 404)
        self.assertEqual(tree(self.folder() / "invites"), before)
        self.assertEqual(self.hub.join(link)[0], 200)

    def test_a_used_invite_stays_and_one_that_ran_out_can_go(self):
        used, link = self.made(self.mia, "Gil")
        self.assertEqual(self.hub.join(link)[0], 200)
        for act in (self.remove_invite, self.renew):
            self.assertEqual(act(self.mia, used), (409, {"error": "this link was used already"}))
        self.assertTrue(self.invites()[used]["usedAt"])
        self.assertEqual(self.hub.join(link), (410, {"error": "this invite was used already"}))
        old = river_hub.new_invite(self.folder(), "Ina", "member", days=-1, team_id=self.team_id)[0]["id"]
        self.assertIn(old, self.invites())
        self.assertEqual(self.remove_invite(self.mia, old)[0], 200)
        self.assertNotIn(old, self.invites())

    def test_a_new_link_takes_the_place_of_the_old_one(self):
        for role, allowed in (("member", (False, False)), ("manager", (False, True)), ("admin", (True, False)), ("manager,admin", (True, True))):
            with self.subTest(role):
                invite, link = self.made(self.mia, "Gil " + role[:3], role)
                status, answer = self.renew(self.dan, invite)
                self.assertEqual(status, 200, answer)
                self.assertNotIn(invite, self.invites())
                self.assertEqual({key: answer["invite"][key] for key in ("name", "admin", "manager")}, {"name": "Gil " + role[:3], "admin": allowed[0], "manager": allowed[1]})
                self.assertEqual(self.hub.join(link), (410, {"error": INVITE_WORDS}))
                status, joined = self.hub.join(answer["link"])
                self.assertEqual(status, 200)
                me = self.ok("GET", "/api/me", token=joined["token"])
                self.assertEqual((me["name"], me["admin"], me["manager"]), ("Gil " + role[:3],) + allowed)

    def test_the_new_link_is_of_the_admin_who_asked_for_it(self):
        invite = self.made(self.mia)[0]
        link = self.renew(self.dan, invite)[1]["link"]
        self.ok("POST", "/api/remove", {"member": "dan"}, self.mia)
        self.assertEqual(self.hub.join(link)[0], 410)

    def test_an_invite_from_before_the_two_permissions(self):
        """0.39.0 wrote the role alone, and its admin did what both do."""
        invite = self.made(self.mia, "Gil", "admin")[0]
        path = self.folder() / "invites" / (invite + ".json")
        record = json.loads(path.read_text())
        del record["admin"], record["manager"], record["by"]
        path.write_text(json.dumps(record))
        made = self.renew(self.mia, invite)[1]["invite"]
        self.assertEqual((made["admin"], made["manager"]), (True, True))

    def test_a_join_and_a_removal_at_the_same_moment(self):
        """One of them wins, never both."""
        for act in (self.remove_invite, self.renew):
            for _ in range(8):
                invite, link = self.made(self.mia, "Gil")
                before = self.people()
                with self.slowly():
                    (joined, _), (ended, answer) = at_once(lambda: self.hub.join(link), lambda: act(self.mia, invite))
                self.assertIn((joined, ended), {(200, 409), (410, 200)}, answer)
                self.assertEqual(len(self.people() - before), 1 if joined == 200 else 0)
                self.assertEqual(self.hub.join(link)[0], 410)

    def test_two_admins_ask_for_a_new_link_at_the_same_moment(self):
        invite = self.made(self.mia)[0]
        with self.slowly():
            answers = at_once(lambda: self.renew(self.mia, invite), lambda: self.renew(self.dan, invite))
        self.assertEqual(sorted(status for status, _ in answers), [200, 409])
        self.assertEqual(len([one for one in self.invites().values() if one["name"] == "Gil"]), 1)

    def test_a_link_opened_in_a_browser_is_not_used_up_and_says_nothing_of_itself(self):
        link, ran_out = self.made(self.mia)[1], "http://x/join/" + river_hub.new_invite(self.folder(), "Ina", "member", days=-1, team_id=self.team_id)[1]
        plain, no_address = "text/plain; charset=utf-8", (404, "application/json", '{"error": "no such address"}')
        found = {self.opened(one) for one in (link, ran_out, "http://x/join/made-up", "http://x/join/made-up." + self.team_id, "http://x/join/made-up.nowhere")}
        self.assertEqual(found, {(200, plain, 'This is an invite to a River Board team. On your board press the plus button, choose "Join a team", and paste this link.')})
        opens_a_team = self.ok("POST", "/api/passes", {}, self.owner)["link"]
        self.assertEqual({self.opened(one) for one in (opens_a_team, "http://x/join/made-up.open")},
                         {(200, plain, 'This link opens a new team on a River Board server. On your board press the plus button, choose "Open a new team", and paste this link.')})
        self.assertEqual(self.opened("http://x/join/"), no_address)
        self.assertEqual(self.hub.join(link)[0], 200)

    # The links that open a team.

    def passes(self):
        return {one["id"]: one for one in self.ok("GET", "/api/passes", token=self.owner)["passes"]}

    def open_team(self, link):
        return self.call("POST", "/api/teams", {"pass": token_of(link)[:-len(".open")], "team": "Shop", "name": "Kim"})

    def test_a_link_that_opens_a_team_is_listed_removed_and_made_new(self):
        [first] = self.passes().values()  # the one that opened Platform
        self.assertTrue(first["usedAt"])
        self.assertEqual(set(first), {"id", "createdAt", "expiresAt", "usedAt"})
        for act in ("remove", "renew"):
            self.assertEqual(self.call("POST", "/api/passes/" + act, {"id": first["id"]}, self.owner), (409, {"error": "this link was used already"}))
        made = self.ok("POST", "/api/passes", {}, self.owner)
        self.assertIn(made["id"], self.passes())
        for token, status in ((self.mia, 403), (self.eve, 403), (None, 401)):
            for method, path, body in (("GET", "/api/passes", None), ("POST", "/api/passes/remove", {"id": made["id"]}), ("POST", "/api/passes/renew", {"id": made["id"]})):
                self.assertEqual(self.call(method, path, body, token)[0], status, path)
        new = self.ok("POST", "/api/passes/renew", {"id": made["id"]}, self.owner)
        self.assertEqual(self.open_team(made["link"]), (410, {"error": PASS_WORDS}))
        self.assertEqual(self.opened(made["link"]), (410, "text/plain; charset=utf-8", PASS_WORDS))
        self.assertEqual(set(self.passes()), {first["id"], new["id"]})
        for _ in range(2):
            self.ok("POST", "/api/passes/remove", {"id": new["id"]}, self.owner)
        self.assertEqual(self.open_team(new["link"]), (410, {"error": PASS_WORDS}))
        self.assertEqual(len(self.server.teams.hubs), 2)
        self.assertEqual(self.call("POST", "/api/passes/remove", {"id": self.made(self.mia)[0]}, self.owner)[0], 404)  # an invite is no such link

    def test_a_team_is_opened_and_its_link_removed_at_the_same_moment(self):
        for _ in range(6):
            made, teams = self.ok("POST", "/api/passes", {}, self.owner), len(self.server.teams.hubs)
            with self.slowly():
                (opened, _), (removed, _) = at_once(lambda: self.open_team(made["link"]), lambda: self.call("POST", "/api/passes/remove", {"id": made["id"]}, self.owner))
            self.assertIn((opened, removed), {(200, 409), (410, 200)})
            self.assertEqual(len(self.server.teams.hubs) - teams, 1 if opened == 200 else 0)

    def test_an_older_hub_on_the_same_folder_refuses_a_removed_link(self):
        """Somebody goes back to 0.59.1, which does not know that a link can be taken back."""
        invite, link = self.made(self.mia)
        made = self.ok("POST", "/api/passes", {}, self.owner)
        self.remove_invite(self.mia, invite)
        self.ok("POST", "/api/passes/remove", {"id": made["id"]}, self.owner)
        self.server.shutdown()
        with mock.patch.object(test_hub, "HUB", before_the_backlog(self, RELEASED) / "river_hub.py"):
            older = test_hub.HubFixture(self)
            older.root = self.hub.root
            older.start()
        self.assertEqual(older.join(link), (410, {"error": "this invite has expired"}))
        self.assertEqual(older.call("POST", "/api/teams", {"pass": token_of(made["link"])[:-len(".open")], "team": "Shop", "name": "Kim"})[0], 410)


class KeptTest(unittest.TestCase):
    """The board's file of links, without a server: a stand-in for the hub's answers."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="team-links-")) / "board"
        self.folder.mkdir()
        self.link = board_team.TeamLink(None, self.folder, lambda: 0)
        self.team = {"hub": "http://hub:8790", "memberId": "alice", "token": "s" * 43 + ".first", "team": "Core"}
        board_team.private_write(self.folder / "team.json", self.team)
        self.rows, self.asked = {"invites": [], "passes": []}, []
        self.link.ask_hub = self.hub

    def hub(self, method, path, body=None):
        self.asked.append(path)
        return {path.rsplit("/", 1)[1]: self.rows[path.rsplit("/", 1)[1]]}

    def keep(self, link_id, kind="invites", expires=3, team=None):
        self.link.keep_link(team or self.team, link_id, kind, "http://hub:8790/join/" + link_id * 16 + ".first", in_days(expires))

    def file(self):
        path = self.folder / "team_links.json"
        return sorted(json.loads(path.read_text())) if path.exists() else None

    def test_the_file_is_the_persons_alone(self):
        self.keep("a1")
        self.assertEqual(oct((self.folder / "team_links.json").stat().st_mode & 0o777), "0o600")
        board_team.ignore_team_files(self.folder)
        self.assertIn("team_links.json", (self.folder / ".gitignore").read_text().splitlines())

    def test_a_used_a_removed_and_a_run_out_link_leave_the_file(self):
        for link_id, kind in (("a1", "invites"), ("b2", "invites"), ("c3", "invites"), ("d4", "passes"), ("e5", "passes")):
            self.keep(link_id, kind)
        self.keep("f6", expires=-1)
        self.assertNotIn("f6", self.link.kept_links())
        self.rows = {"invites": [{"id": "a1", "usedAt": None}, {"id": "b2", "usedAt": in_days(0)}, {"id": "z9", "usedAt": None}], "passes": [{"id": "d4", "usedAt": None}]}
        self.assertEqual([(row["id"], row["kept"]) for row in self.link.read_links("invites")["invites"]], [("a1", True), ("b2", False), ("z9", False)])
        self.assertEqual(self.file(), ["a1", "d4", "e5"])  # the other kind is not touched by this list
        self.link.look_after_links()
        self.assertEqual(self.file(), ["a1", "d4"])
        self.rows["invites"] = self.rows["passes"] = []
        self.link.look_after_links()
        self.assertIsNone(self.file())
        self.asked.clear()
        self.link.look_after_links()
        self.assertEqual(self.asked, [])  # without a kept link the hub is not asked

    def test_a_link_that_ran_out_goes_while_the_hub_is_away(self):
        self.keep("a1", expires=-1)
        self.keep("b2")
        path = self.folder / "team_links.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), a1={"kind": "invites", "link": "http://hub/join/x", "expiresAt": in_days(-1)})))
        self.link.ask_hub = mock.Mock(side_effect=board_team.HubDown("away"))
        self.link.look_after_links()
        self.assertEqual(self.file(), ["b2"])

    def test_a_link_made_while_the_list_was_read_stays(self):
        self.keep("a1")
        self.rows["invites"] = [{"id": "a1", "usedAt": None}]
        real = self.link.ask_hub

        def answer(*given):
            found = real(*given)
            self.keep("b2")  # the person's press, after the hub has made its list
            return found
        self.link.ask_hub = answer
        self.link.read_links("invites")
        self.assertEqual(self.file(), ["a1", "b2"])

    def test_a_link_that_comes_after_the_team_was_left_is_not_kept(self):
        for left in (lambda: self.link.forget_files(), lambda: self.link.mark_removed(401, {}, self.team)):
            with self.subTest(left):
                board_team.private_write(self.folder / "team.json", self.team)
                (self.folder / "team_state.json").unlink(missing_ok=True)
                self.keep("a1")
                left()
                self.assertIsNone(self.file())
                self.keep("b2")
                self.assertIsNone(self.file())
        other = dict(self.team, token="t" * 43 + ".ab12cd34")
        board_team.private_write(self.folder / "team.json", other)
        (self.folder / "team_state.json").unlink(missing_ok=True)
        self.keep("c3")  # for the team before
        self.assertIsNone(self.file())

    def test_a_full_disk_does_not_take_the_new_link_from_the_person(self):
        made = {"invite": {"id": "a1", "expiresAt": in_days(7)}, "link": "http://hub:8790/join/" + "x" * 32 + ".first"}
        self.link.ask_hub = lambda *given: made
        with mock.patch.object(board_team, "private_write", side_effect=board_team.LocalFile("team_links.json", OSError("No space left"))):
            self.assertEqual(board_teams.make_invite(self.link, {"name": "Blake"})["link"], made["link"])

    def test_the_list_goes_by_the_time_the_links_were_made(self):
        """The server's order is that of the random ids."""
        self.rows["passes"] = [{"id": "a1", "createdAt": "2026-12-29T09:40:00Z", "usedAt": None}, {"id": "b2", "createdAt": "2026-12-29T09:20:00Z", "usedAt": None}, {"id": "c3", "createdAt": "2026-12-28T10:00:00Z", "usedAt": None}]
        self.assertEqual([row["id"] for row in self.link.read_links("passes")["passes"]], ["c3", "b2", "a1"])

    def test_a_file_of_another_shape_costs_nobody_the_new_link(self):
        made = {"invite": {"id": "b2", "expiresAt": in_days(7)}, "link": "http://hub:8790/join/" + "b2" * 16 + ".first"}
        good = {"kind": "invites", "link": "http://hub:8790/join/" + "a1" * 16 + ".first", "expiresAt": in_days(3)}
        for found in ([], "x", 5, {"a": 5}, {"a": []}, {"a": {"kind": "invites", "link": good["link"]}}, {"a": dict(good, expiresAt=5)}, {"a": dict(good, expiresAt="soon")}, {"a": dict(good, link=None)}, {"a": dict(good, kind=["x"])}):
            with self.subTest(found=found):
                (self.folder / "team_links.json").write_text(json.dumps(dict(found, a1=good) if isinstance(found, dict) else found))
                self.link.ask_hub = lambda *given: made
                self.assertEqual(board_teams.make_invite(self.link, {"name": "Blake"})["link"], made["link"])
                self.assertEqual(self.file(), ["a1", "b2"] if isinstance(found, dict) else ["b2"])
                (self.folder / "team_links.json").write_text(json.dumps(dict(found, a1=good) if isinstance(found, dict) else found))
                for tokens in (self.link.own_tokens, mirror.own_tokens(self.folder / "data")):
                    self.assertEqual("a1" * 16 in tokens, isinstance(found, dict))  # one bad entry does not hide the good one
                self.link.ask_hub = self.hub
                self.link.look_after_links()

    def test_nothing_of_a_write_that_failed_stays(self):
        with mock.patch.object(board_team.board_platform, "replace", side_effect=OSError("No space left")):
            with self.assertRaises(board_team.LocalFile):
                self.keep("a1")
        self.assertEqual([path.name for path in self.folder.glob("team_links*")], [])
        # A stop in the middle of a write leaves it: it goes with the team, and git does not see it.
        for left in (self.link.forget_files, lambda: self.link.mark_removed(401, {}, self.team)):
            board_team.private_write(self.folder / "team.json", self.team)
            (self.folder / "team_links.json.tmp").write_text("{}")
            left()
            self.assertEqual([path.name for path in self.folder.glob("team_links*")], [])
        board_team.ignore_team_files(self.folder)
        self.assertIn("team_links.json.tmp", (self.folder / ".gitignore").read_text().splitlines())

    def test_doctor_names_the_file_when_git_tracks_it(self):
        project = Path(tempfile.mkdtemp(prefix="tracked-links-"))
        (project / ".claude" / "board").mkdir(parents=True)
        git = lambda *words: subprocess.run(["git", "-C", str(project), *words], check=True, capture_output=True)
        git("init", "-q")
        for name, says in (("team_links.json", "among them team_links.json, which holds a token: who has it can join your team"),
                           ("server.json", "among them server.json and team_links.json, which hold tokens: who has them can write to this board and join your team")):
            (project / ".claude" / "board" / name).write_text("{}")
            git("add", "-f", ".claude/board/" + name)
            state, detail, _ = board_git.tracked_line(project)
            self.assertEqual(state, "problem")
            self.assertIn(says, detail)

    def test_its_links_count_as_the_boards_secrets(self):
        self.keep("a1")
        token = "a1" * 16
        for text in ("The word is " + token, "http://hub:8790/join/" + token + ".first", token + ".first"):
            self.assertIsNotNone(board_share.secret_in(text, self.link.own_tokens), text)
            self.assertIsNotNone(board_share.secret_in(text, self.link.secret_tokens(self.team)), text)
            self.assertIsNotNone(board_share.secret_in(text, mirror.own_tokens(self.folder / "data")), text)
        self.link.drop_links(["a1"])
        self.assertIsNone(board_share.secret_in("The word is " + token, self.link.own_tokens))


class BoardLinksTest(PersonsBoard):
    """Boards with a real hub. Alice is an admin and owns the server."""

    def file(self, member):
        path = member.board_dir / "team_links.json"
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:  # no link is left. The board's poll can remove the file at any moment
            return {}

    def invite(self, member, name="Blake", role="member"):
        made = self.page(member, "invite", name=name, role=role)
        return made["invite"]["id"], made["link"]

    def rows(self, member, kind="invites"):
        return {row["id"]: row["kept"] for row in member.call("GET", "/api/team/" + kind)[1][kind]}

    def admin(self, name):
        member = self.joined(name)
        self.hub.command("role", "--name", name.lower(), "--admin", "on")
        self.until(lambda: member.call("GET", "/api/team")[1]["link"]["admin"], 20)
        return member

    def test_a_link_is_given_again_to_the_persons_page_alone(self):
        invite, link = self.invite(self.alice)
        opens = self.page(self.alice, "pass")
        self.assertEqual((self.rows(self.alice)[invite], self.rows(self.alice, "passes")[opens["id"]]), (True, True))
        self.alice.stop(), self.alice.start()
        self.until(lambda: self.alice.team_state() == "connected")
        again = self.page(self.alice, "copylink", id=invite)
        self.assertEqual(again["link"], link)
        self.assertIn(link, again["line"])
        self.assertEqual(self.page(self.alice, "copylink", id=opens["id"]), {"link": opens["link"]})
        for action, body in (("copylink", {"id": invite}), ("removelink", {"kind": "invites", "id": invite}), ("renewlink", {"kind": "invites", "id": invite}), ("invite", {"name": "Cara"}), ("pass", {})):
            for more in ({}, {"page": True}):
                status, answer = self.alice.call("POST", "/api/team/" + action, dict(body, **more))
                self.assertEqual((status, "link" in answer), (403, False), action)
        self.assertEqual(self.rows(self.alice)[invite], True)
        blake = self.admin("Bo")
        self.assertEqual(self.rows(blake)[invite], False)  # another admin's board has it not
        self.page(blake, "copylink", 404, id=invite)

    def test_a_link_leaves_the_board_when_somebody_joins_with_it(self):
        """Nobody looks at the page: the board hears it at its next read of the hub."""
        _, link = self.invite(self.alice)
        self.assertEqual(len(self.file(self.alice)), 1)
        self.assertEqual(self.hub.join(link)[0], 200)
        self.until(lambda: not (self.alice.board_dir / "team_links.json").exists(), 20)

    def test_what_another_admin_took_back_is_not_copied(self):
        invite, link = self.invite(self.alice)
        blake = self.admin("Blake")
        with_it = self.file(self.alice)
        self.assertEqual(self.page(blake, "removelink", kind="invites", id=invite), {"removed": invite})
        (self.alice.board_dir / "team_links.json").write_text(json.dumps(with_it))  # as before its next read
        self.assertEqual(self.page(self.alice, "copylink", 404, id=invite)["error"], "this link was used, has run out or was removed")
        self.assertFalse(self.file(self.alice))
        cara = test_team.Board(self, "Cara").start()
        self.assertEqual(self.team(cara, "join", 410, link=link)["error"], "the hub refused the invite: " + INVITE_WORDS)
        self.assertIn(INVITE_WORDS, cara.cli("team", "join", link).stderr)

    def test_a_new_link_is_kept_in_place_of_the_old_one(self):
        blake = self.admin("Blake")
        invite, link = self.invite(blake, "Cara", "admin")
        made = self.page(self.alice, "renewlink", kind="invites", id=invite)
        self.assertEqual((made["invite"]["name"], made["invite"]["admin"]), ("Cara", True))
        self.assertIn(made["link"], made["line"])
        self.assertEqual(self.page(self.alice, "copylink", id=made["invite"]["id"])["link"], made["link"])
        self.assertEqual((self.hub.join(link)[0], self.hub.join(made["link"])[0]), (410, 200))
        opens = self.page(self.alice, "pass")
        new = self.page(self.alice, "renewlink", kind="passes", id=opens["id"])
        self.assertEqual({link_id for link_id, one in self.file(self.alice).items() if one["kind"] == "passes"}, {new["id"]})
        self.page(self.alice, "removelink", kind="passes", id=new["id"])
        self.assertNotIn(new["id"], self.file(self.alice))
        for kind in (None, "teams", ["invites"], "../invites"):
            self.page(self.alice, "removelink", 400, kind=kind, id=invite)

    def test_without_the_server_a_kept_link_is_given_and_none_is_removed(self):
        invite, link = self.invite(self.alice)
        self.hub.stop()
        self.assertEqual(self.page(self.alice, "copylink", id=invite)["link"], link)
        for action in ("removelink", "renewlink"):
            self.assertIn("the hub did not answer", self.page(self.alice, action, 502, kind="invites", id=invite)["error"])
        self.assertIn(invite, self.file(self.alice))
        self.assertEqual(json.loads((self.alice.board_dir / "outbox.json").read_text()), [])

    def test_the_links_go_with_the_team(self):
        blake = self.admin("Blake")
        self.invite(blake, "Cara"), self.invite(self.alice, "Dan")
        self.page(self.alice, "remove", member="blake")
        self.until(lambda: blake.team_state() == "removed from the team", 20)
        self.assertFalse((blake.board_dir / "team_links.json").exists())
        self.team(self.alice, "leave")
        self.assertFalse((self.alice.board_dir / "team_links.json").exists())

    def test_the_links_go_at_leave_also_when_the_server_is_away(self):
        invite, link = self.invite(self.alice)
        team = json.loads((self.alice.board_dir / "team.json").read_text())
        self.hub.stop()
        self.assertEqual(self.team(self.alice, "leave")["pending"], "Leaving, waiting for the hub")
        self.assertFalse((self.alice.board_dir / "team_links.json").exists())
        self.page(self.alice, "copylink", 404, id=invite)
        self.alice.stop()
        late = board_team.TeamLink(None, self.alice.board_dir, lambda: 0)  # the answer for a link comes after the press on Leave
        late.keep_link(team, "a1", "invites", link, in_days(3))
        self.assertFalse((self.alice.board_dir / "team_links.json").exists())

    def test_nothing_but_that_press_shows_a_link(self):
        """Two links are on the board. Everything it answers, prints and writes is searched for them."""
        self.alice.stop()
        log = Path(tempfile.mkdtemp(prefix="team-log-")) / "log.txt"
        real = subprocess.Popen
        with open(log, "w") as out, mock.patch.object(test_team.subprocess, "Popen", lambda *given, **how: real(*given, **dict(how, stdout=out, stderr=out))):
            self.alice.start()
        self.until(lambda: self.alice.team_state() == "connected")
        links = {}
        links["invites"], links["passes"] = self.invite(self.alice, "Gil")[1], self.page(self.alice, "pass")["link"]
        secret = {kind: token_of(link).split(".")[0] for kind, link in links.items()}
        self.write(self.alice, "streams", "w7", no=7, title="Say " + secret["invites"], state="you", summary="Open it with " + links["passes"])
        self.write(self.alice, "items", "a7", stream="w7", kind="action", askedBy="home", title="Send " + secret["passes"], status="open", options=["Yes"], at=in_days(0))
        self.write(self.alice, "streams", "w8", no=8, title="Without", state="idle")
        self.team(self.alice, "share", answer="all")
        self.until(lambda: self.alice.call("GET", "/api/team")[1]["link"]["marks"].get("w7", {}).get("status") == "held", 20)
        for kind, link in links.items():  # what the board does with them, for the log
            row = next(link_id for link_id, one in self.file(self.alice).items() if one["link"] == link)
            self.page(self.alice, "copylink", id=row)
            self.page(self.alice, "copylink", 404, id="none")
        # The phone's copy holds the card, without them.
        copied = json.dumps(mirror.wanted_docs(self.alice.board_dir / "data")[0])
        self.assertIn("Without", copied)
        # The person's own words stay on their card. From here on the board itself is searched.
        for collection, doc_id in (("items", "a7"), ("streams", "w7")):
            self.alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": collection, "doc_id": doc_id}], "page": True, "personSaidSo": True})
        found = {"the phone's copy": copied, "the log": log.read_text()}
        served = set(re.findall(r'url\.path == "(/api/[^"]+)"', SERVER.read_text(encoding="utf-8"))) | {"/api/team/" + name for name in ("overview?since=2026-01-01T00:00:00Z", "cards", "insights")}
        for path in sorted(served | {"/api/docs/" + name + "?whole=1" for name in ("streams", "items", "talk", "log", "meta")}):
            found[path] = json.dumps(self.alice.call("GET", path)[1])
        self.assertIn('"kept": true', found["/api/team/invites"])
        for command in (["team"], ["doctor"], ["read"], ["status"], ["check"], ["digest"], ["snapshot"], ["sessions"], ["--help"]):
            ran = self.alice.cli(*command)
            found["board.py " + " ".join(command)] = ran.stdout + ran.stderr
        for path in self.alice.board_dir.rglob("*"):
            if path.is_file() and path.name != "team_links.json":
                found[str(path.relative_to(self.alice.board_dir))] = path.read_bytes().decode("utf-8", "replace")
        self.assertIn("snapshot.json", found)
        for path in self.hub.root.rglob("*"):
            if path.is_file():
                found["the server's " + path.name] = path.read_text()
        for where, text in found.items():
            for kind, word in secret.items():
                self.assertFalse(word in text, (kind, where))  # not assertNotIn: a failure would print the link
        self.assertTrue(all(word in json.dumps(self.file(self.alice)) for word in secret.values()))


class OlderHubTest(PersonsBoard):
    def setUp(self):
        older = mock.patch.object(test_hub, "HUB", before_the_backlog(self, RELEASED) / "river_hub.py")
        older.start()
        self.addCleanup(older.stop)
        super().setUp()

    def test_a_server_of_0591_gives_what_it_has(self):
        made = self.page(self.alice, "invite", name="Blake")
        listed = self.alice.call("GET", "/api/team/invites")[1]
        self.assertEqual(([row["kept"] for row in listed["invites"] if row["id"] == made["invite"]["id"]], listed.get("canRemove")), ([True], None))
        self.assertEqual(self.page(self.alice, "copylink", id=made["invite"]["id"])["link"], made["link"])
        for action in ("removelink", "renewlink"):
            self.assertEqual(self.page(self.alice, action, 409, kind="invites", id=made["invite"]["id"])["error"], "the team's server is older than 0.60.1: update it first")
        self.assertTrue(self.page(self.alice, "pass")["link"].endswith(".open"))
        self.assertEqual(self.alice.call("GET", "/api/team/passes"), (404, {"error": "no such address"}))
        self.assertEqual(self.hub.join(made["link"])[0], 200)
        self.until(lambda: not (self.alice.board_dir / "team_links.json").exists(), 20)


class OlderBoardTest(PersonsBoard):
    def test_a_board_of_0591_lists_makes_and_joins(self):
        old = before_the_backlog(self, RELEASED)
        with mock.patch.object(test_team, "SERVER", old / "board_server.py"), mock.patch.object(test_team, "CLI", old / "board.py"):
            dan = self.joined("Dan")
            cara = test_team.Board(self, "Cara").start()
        self.hub.command("role", "--name", "dan", "--admin", "on")
        self.until(lambda: dan.call("GET", "/api/team")[1]["link"]["admin"], 20)
        gil, link = self.page(self.alice, "invite", name="Gil"), self.team(dan, "invite", name="Cara")["link"]
        names = lambda: {row["name"] for row in dan.call("GET", "/api/team/invites")[1]["invites"] if not row["usedAt"]}
        self.assertEqual(names(), {"Gil", "Cara"})
        self.page(self.alice, "removelink", kind="invites", id=gil["invite"]["id"])
        self.assertEqual(names(), {"Cara"})
        self.assertEqual(self.team(cara, "join", 410, link=gil["link"])["error"], "the hub refused the invite: " + INVITE_WORDS)
        self.team(cara, "join", link=link)


if __name__ == "__main__":
    unittest.main()
