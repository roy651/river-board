"""Tests of the hub's two permissions, admin and manager (river-board 0.40.0): what each caller's token gets at the
hub's API, the migration of a member file from before, the last admin, the command line, invites, the board's link and
the page's Settings.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_roles_0400.py
"""

import json
import unittest
from unittest import mock

import test_team3_link
import test_team_w2_page
from test_board import CHROME
from test_hub import river_hub, shared
from test_hub_w2 import HubTest
from test_team_w2_link import LinkCase as LinkW2Case

import board_team  # noqa: E402  (test_team3_link put the skill's folder on the path)

SAME = "2026-12-01T10:00:00Z"   # a card's updatedAt is part of its hash
WORK = {"commits": 4, "added": 612, "removed": 140, "reviews": 2, "tests": "919 OK"}


class RolesFixture(HubTest):
    """Alice and Bob are members, Mona a manager, Adam an admin only, Roy both. Alice shares a card with work, blocked by
    Bob's card."""

    def setUp(self):
        super().setUp()
        self.mona = self.hub.member("Mona", "manager")[1]
        self.adam = self.hub.member("Adam", "admin")[1]
        self.roy = self.hub.member("Roy", "manager,admin")[1]
        super().put(self.alice)  # the first reconcile; the puts below are changes, not a full upload
        super().put(self.bob)
        self.put(self.bob, shared("b1", label="W1", title="Bob's"))
        self.put(self.alice, shared("w1", label="W1", state="blocked", blocked="Waiting on Bob", blockedBy={"member": "bob", "card": "b1"}, work=WORK, updatedAt=SAME))

    def put(self, token, *cards, **extra):
        return super().put(token, *cards, reconciled=False, **extra)

    def file_of(self, member_id):
        return json.loads((self.hub.data / "members" / (member_id + ".json")).read_text())

    def set_role(self, token, member, **wanted):
        return self.hub.call("POST", "/api/role", dict(wanted, member=member), token=token)


class WhoSeesWhatTest(RolesFixture):
    """At the hub's API, with each caller's own token."""

    def get(self, path, token):
        status, answer = self.hub.call("GET", path, token=token)
        self.assertEqual(status, 200, answer)
        return answer

    def test_only_a_manager_gets_rows_per_person_and_the_waits_of_others(self):
        everyone = ["adam", "alice", "bob", "mona", "roy"]
        for name, token, rows, waits in (("a manager", self.mona, everyone, 1), ("both", self.roy, everyone, 1), ("an admin only", self.adam, ["adam"], 0),
                                         ("the card's owner", self.alice, ["alice"], 1), ("the one waited on", self.bob, ["bob"], 1)):
            with self.subTest(caller=name):
                answer = self.get("/api/insights", token)
                self.assertEqual(([row["member"] for row in answer["people"]], len(answer["waits"])), (rows, waits))
                # The team's totals are the same for everyone.
                self.assertEqual(answer["team"]["work"], {"commits": 4, "added": 612, "removed": 140, "reviews": 2})
                self.assertEqual(answer["manager"], rows == everyone)

    def test_a_members_own_row_holds_their_work_and_deadlines(self):
        self.put(self.alice, shared("w2", label="W2", deadline="2020-01-01"))
        [row] = self.get("/api/insights", self.alice)["people"]
        self.assertEqual((row["work"]["commits"], [d["card"] for d in row["deadlines"]]), (4, ["w2"]))
        self.assertNotIn("W2", json.dumps(self.get("/api/insights", self.bob)["people"]))

    def test_the_roster_tells_managers_only_that_counts_changed(self):
        changed = lambda token: {m["id"]: m["changedAt"] for m in self.get("/api/members", token)["members"]}["alice"]
        with mock.patch.object(river_hub, "now_text", lambda: "2030-01-01T00:00:00Z"):
            self.put(self.alice, shared("w1", label="W1", state="blocked", blocked="Waiting on Bob", blockedBy={"member": "bob", "card": "b1"}, work=dict(WORK, commits=5), updatedAt=SAME))
        self.assertEqual(changed(self.mona), "2030-01-01T00:00:00Z")
        self.assertLess(changed(self.bob), "2030-01-01T00:00:00Z")
        with mock.patch.object(river_hub, "now_text", lambda: "2031-01-01T00:00:00Z"):
            self.put(self.alice, shared("w1", label="W1", news="moved", work=dict(WORK, commits=6)))
        self.assertEqual((changed(self.mona), changed(self.bob)), ("2031-01-01T00:00:00Z",) * 2)

    def test_only_a_manager_gets_a_cards_work_counts(self):
        for name, token, seen in (("a manager", self.mona, True), ("both", self.roy, True), ("an admin only", self.adam, False), ("a member", self.bob, False)):
            with self.subTest(caller=name):
                listed = self.get("/api/cards?member=alice", token)["cards"][0]
                whole = self.get("/api/card?member=alice&id=w1", token)["card"]
                self.assertEqual((listed.get("work"), whole.get("work")), (WORK, WORK) if seen else (None, None))
                self.assertEqual(("work" in listed, "work" in whole), (seen, seen))

    def test_nothing_else_the_hub_answers_a_member_carries_the_counts(self):
        """Every GET route a member may call, and the member's stored events, searched for the counts."""
        self.hub.call("POST", "/api/track", {"member": "alice", "card": "w1", "target": "t1", "filter": {"kind": "any"}}, token=self.bob)
        self.put(self.alice, shared("w1", label="W1", news="moved", work=dict(WORK, commits=5, added=777)))
        self.assertIn('"added": 777', json.dumps(self.get("/api/cards?member=alice", self.mona)))  # as a manager's answer has it
        since = "2026-01-01T00:00:00Z"
        for token, member_id in ((self.bob, "bob"), (self.adam, "adam")):
            answers = [self.get(path, token) for path in ("/api/me", "/api/members", "/api/cards?member=alice", "/api/card?member=alice&id=w1",
                                                          "/api/overview?since=" + since, "/api/tracks", "/api/cards/mine")]
            text = json.dumps(answers) + (self.hub.data / "events" / (member_id + ".jsonl")).read_text()
            self.assertIn("moved", text)  # the search reads real answers
            for secret in ('"work"', '"added": 777', "919 OK"):
                self.assertNotIn(secret, text)

    def test_a_change_of_the_counts_alone_is_told_to_managers_only(self):
        """Neither an event nor a changed hash tells a member that a teammate's counts moved."""
        def cards(member_id):
            return [event["hash"] for event in self.events(member_id, "card") if event["card"] == "w1"]
        before = {member_id: len(cards(member_id)) for member_id in ("bob", "adam", "mona", "roy")}
        hash_before = self.get("/api/cards?member=alice", self.bob)["cards"][0]["hash"]
        self.hub.call("POST", "/api/track", {"member": "alice", "card": "w1", "target": "t1", "filter": {"kind": "any"}}, token=self.bob)
        lines = len(self.changes("alice"))
        form = shared("w1", label="W1", state="blocked", blocked="Waiting on Bob", blockedBy={"member": "bob", "card": "b1"}, work=dict(WORK, commits=5), updatedAt=SAME)
        stored = self.put(self.alice, form)["hashes"]["w1"]
        self.assertEqual({member_id: len(cards(member_id)) - n for member_id, n in before.items()}, {"bob": 0, "adam": 0, "mona": 1, "roy": 1})
        self.assertEqual(self.tracked("bob"), [])
        self.assertEqual(self.get("/api/cards?member=alice", self.bob)["cards"][0]["hash"], hash_before)
        # Each viewer's hash in the event is the one its list gives, so a board fetches a card once.
        self.assertEqual((cards("mona")[-1], self.get("/api/cards?member=alice", self.mona)["cards"][0]["hash"]), (stored, stored))
        self.put(self.alice, dict(form, news="new"))
        self.assertEqual(cards("bob")[-1], self.get("/api/cards?member=alice", self.bob)["cards"][0]["hash"])
        self.assertNotEqual(cards("bob")[-1], cards("mona")[-1])
        # The counts' own line in the change log is no change of the card.
        self.assertEqual([sorted(line) for line in self.changes("alice")[lines:]][0], ["at", "card", "work"])

    def test_a_permission_counts_from_the_next_request(self):
        self.assertEqual(self.set_role(self.roy, "bob", manager=True)[0], 200)
        self.assertEqual(len(self.get("/api/insights", self.bob)["people"]), 5)
        self.assertEqual(self.get("/api/card?member=alice&id=w1", self.bob)["card"]["work"], WORK)
        self.set_role(self.roy, "bob", manager=False)
        self.assertEqual([row["member"] for row in self.get("/api/insights", self.bob)["people"]], ["bob"])
        self.assertNotIn("work", self.get("/api/card?member=alice&id=w1", self.bob)["card"])

    def test_only_an_admin_changes_settings_and_people(self):
        for name, token, status in (("a manager", self.mona, 403), ("a member", self.bob, 403), ("an admin only", self.adam, 200)):
            with self.subTest(caller=name):
                self.assertEqual(self.hub.call("GET", "/api/invites", token=token)[0], status)
                self.assertEqual(self.hub.call("POST", "/api/invites", {"name": "Eve"}, token=token)[0], status)
                self.assertEqual(self.hub.call("POST", "/api/team", {"areas": ["UI"]}, token=token)[0], status)
                self.assertEqual(self.set_role(token, "alice", manager=False)[0], status)
        self.assertEqual(self.set_role("no-token", "alice", manager=True)[0], 401)


class MigrationTest(RolesFixture):
    def old_file(self, member_id, role):
        """Rewrites a member's file as a hub before 0.40.0 wrote it: a role and no booleans."""
        member = {key: value for key, value in self.file_of(member_id).items() if key not in ("admin", "manager")}
        river_hub.write_json(self.hub.data / "members" / (member_id + ".json"), dict(member, role=role))

    def test_an_admin_from_before_holds_both_and_a_member_neither(self):
        self.old_file("roy", "admin")
        self.old_file("bob", "member")
        self.server.hub = river_hub.Hub(self.server.data)
        me = lambda token: self.hub.call("GET", "/api/me", token=token)[1]
        self.assertEqual([me(self.roy)[key] for key in ("role", "admin", "manager")], ["admin", True, True])
        self.assertEqual([me(self.bob)[key] for key in ("role", "admin", "manager")], ["member", False, False])
        self.assertEqual(len(self.hub.call("GET", "/api/insights", token=self.roy)[1]["people"]), 5)
        self.assertEqual(self.hub.call("GET", "/api/invites", token=self.roy)[0], 200)
        # Taking one permission writes both, so the old role never gives it back.
        self.set_role(self.roy, "roy", manager=False)
        self.assertEqual([self.file_of("roy")[key] for key in ("role", "admin", "manager")], ["admin", True, False])
        self.assertEqual([row["member"] for row in self.hub.call("GET", "/api/insights", token=self.roy)[1]["people"]], ["roy"])

    def test_role_stays_written_for_older_boards(self):
        roles = {m["id"]: (m["role"], m["admin"], m["manager"]) for m in self.hub.call("GET", "/api/members", token=self.bob)[1]["members"]}
        self.assertEqual(roles, {"alice": ("member", False, False), "bob": ("member", False, False), "mona": ("member", False, True),
                                 "adam": ("admin", True, False), "roy": ("admin", True, True)})

    def test_an_invite_from_before_joins_with_both(self):
        invite, token = river_hub.new_invite(self.hub.data, "Olga", "admin")
        old = {key: value for key, value in invite.items() if key not in ("admin", "manager")}
        river_hub.write_json(self.hub.data / "invites" / (invite["id"] + ".json"), old)
        self.assertEqual(self.hub.call("POST", "/join/" + token, {})[0], 200)
        self.assertEqual([self.file_of("olga")[key] for key in ("role", "admin", "manager")], ["admin", True, True])


class LastAdminTest(RolesFixture):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.set_role(self.adam, "roy", admin=False)[0], 200)  # Adam is the last one now

    def test_the_api_keeps_the_last_admin(self):
        status, answer = self.set_role(self.adam, "adam", admin=False)
        self.assertEqual((status, answer["error"]), (409, "adam is the team's last admin: make someone else an admin first"))
        self.assertEqual(self.hub.call("POST", "/api/remove", {"member": "adam"}, token=self.adam)[0], 409)
        self.assertTrue(self.file_of("adam")["admin"])
        # Another permission of the last admin may change, and with a second admin the first may go.
        self.assertEqual(self.set_role(self.adam, "adam", manager=True)[0], 200)
        self.assertEqual(self.set_role(self.adam, "bob", admin=True)[0], 200)
        self.assertEqual(self.set_role(self.adam, "adam", admin=False)[0], 200)
        river_hub.set_owner(self.hub.root, "first", "bob")  # Adam came first, so the server is his, and its owner is not removed
        self.assertEqual(self.hub.call("POST", "/api/remove", {"member": "adam"}, token=self.bob)[0], 200)

    def test_the_command_line_keeps_the_last_admin(self):
        for command in (("role", "--name", "Adam", "--admin", "off"), ("remove", "adam")):
            with self.subTest(command=command[0]):
                result = self.hub.command(*command)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("adam is the team's last admin", result.stderr)
        self.assertTrue(self.file_of("adam")["admin"])

    def test_bad_requests_are_refused(self):
        self.assertEqual(self.set_role(self.adam, "nobody", admin=True)[0], 404)
        self.assertEqual(self.set_role(self.adam, "../members/bob", admin=True)[0], 404)
        self.assertEqual(self.set_role(self.adam, "bob", admin="on")[0], 400)
        self.assertEqual(self.set_role(self.adam, "bob")[0], 400)


class CommandLineTest(RolesFixture):
    def test_role_sets_each_permission_by_name_or_id_while_the_hub_runs(self):
        result = self.hub.command("role", "--name", "bob", "--manager", "on")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "Bob (bob) is now: manager."))
        self.assertEqual(len(self.hub.call("GET", "/api/insights", token=self.bob)[1]["people"]), 5)
        result = self.hub.command("role", "--name", "Bob", "--admin", "on", "--manager", "off")
        self.assertEqual(result.stdout.strip(), "Bob (bob) is now: admin.")
        self.assertEqual(self.hub.command("role", "--name", "bob", "--admin", "off").stdout.strip(), "Bob (bob) is now: member.")

    def test_role_refuses_an_unknown_name_two_of_one_name_and_nothing_to_change(self):
        self.hub.member("Bob")
        for args, why in ((("--name", "Zed", "--admin", "on"), "no member Zed"), (("--name", "BOB", "--admin", "on"), "several members are named BOB: say which by id, bob, bob-2"),
                          (("--name", "alice"), "say admin, manager or both")):
            with self.subTest(args=args):
                result = self.hub.command("role", *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(why, result.stderr)
        self.assertEqual(self.hub.command("role", "--name", "bob", "--admin", "on").returncode, 0)  # an id wins over a name

    def test_an_invite_takes_each_role(self):
        for name, role, flags in (("Ann", "member", (False, False)), ("Ben", "manager", (False, True)), ("Cy", "admin", (True, False)), ("Di", "manager,admin", (True, True))):
            with self.subTest(role=role):
                member_id = self.hub.member(name, role)[0]
                self.assertEqual((self.file_of(member_id)["admin"], self.file_of(member_id)["manager"]), flags)
        self.assertNotEqual(self.hub.command("invite", "--name", "Eve", "--role", "owner").returncode, 0)
        status, answer = self.hub.call("POST", "/api/invites", {"name": "Eve", "role": "owner"}, token=self.adam)
        self.assertEqual((status, answer["error"]), (400, "role is member, manager, admin or manager,admin"))


class LinkRolesTest(LinkW2Case):
    """The board's side: this member's permissions, and what a change of them reads again."""

    def test_the_links_permissions_come_from_the_roster(self):
        self.assertEqual(self.link.permissions(), {"admin": False, "manager": False})  # team.json's role, before a roster read
        for row, wanted in ((dict(role="admin"), (True, True)), (dict(role="admin", admin=True, manager=False), (True, False)),
                            (dict(role="member", admin=False, manager=True), (False, True)), (dict(role="member"), (False, False))):
            with self.subTest(row=row):
                self.hub.members[0] = dict({key: value for key, value in self.hub.members[0].items() if key not in ("role", "admin", "manager")}, **row)
                self.link.refresh_cache(poll=True)
                self.assertEqual((self.link.info()["admin"], self.link.info()["manager"]), wanted)

    def test_a_change_of_permission_reads_insights_and_every_card_again(self):
        self.hub.members[0].update(role="member", admin=False, manager=True)
        self.link.refresh_cache(poll=True, insights=True)
        self.link.refresh_cache(poll=True)
        self.assertEqual((self.link.insights_due(poll=False), self.link.full_due), (False, False))
        self.hub.members[0].update(manager=False)
        self.link.refresh_cache(poll=True)
        self.assertEqual((self.link.insights_due(poll=False), self.link.full_due), (True, True))

    def test_a_lost_permission_clears_the_copy_at_once_and_a_failed_read_leaves_it_cleared(self):
        self.hub.members[0].update(role="member", admin=False, manager=True)
        secret = {"commits": 777, "added": 1, "removed": 1, "reviews": 0, "tests": None}
        [card_id] = list(self.hub.cards["bob"])[:1]
        self.hub.cards["bob"][card_id]["work"] = secret
        insights = {"team": {}, "people": [{"member": "alice", "name": "Alice"}, {"member": "bob", "name": "Bob secret row"}]}
        fake = self.hub.route
        real = lambda method, path, query, body: (200, insights) if path == "/api/insights" else fake(method, path, query, body)
        self.hub.route = real
        self.link.refresh_cache(poll=True, insights=True)
        kept = lambda: self.link.cache_path().read_text()
        self.assertIn('"commits": 777', kept())  # the number alone may stand in a time
        self.assertIn("Bob secret row", kept())
        self.hub.members[0].update(manager=False)
        down = []

        def failing(method, path, query, body):
            if path in ("/api/insights", "/api/cards", "/api/card"):
                down.append(path)
                return 503, {"error": "down"}
            return real(method, path, query, body)
        self.hub.route = failing
        for _ in range(3):
            self.link.refresh_cache(poll=True, insights=True)
            self.assertNotIn('"commits": 777', kept())
            self.assertNotIn("Bob secret row", kept())
        self.assertTrue(down)
        self.assertIsNone(self.link.cached("insights", {})["insights"])
        self.hub.route = real
        del self.hub.cards["bob"][card_id]["work"]  # what the hub now sends this member
        self.link.refresh_cache(poll=True, insights=True)
        self.assertIsNotNone(self.link.cached("insights", {})["insights"])
        self.assertIn(card_id, self.link.cache["cards"]["bob"])

    def test_a_hub_older_than_0_40_0_has_no_roles_to_set(self):
        with self.assertRaises(board_team.Refused) as refused:
            self.link.set_role({"member": "bob", "manager": True})
        self.assertEqual((refused.exception.status, str(refused.exception)), (409, "the hub is older than 0.40.0"))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class RolesPageTest(unittest.TestCase):
    """Settings and People on the page."""

    probe = test_team_w2_page.TeamTabsPageTest.probe
    team = test_team_w2_page.TeamTabsPageTest.team
    board = test_team_w2_page.TeamTabsPageTest.board
    insights = test_team_w2_page.TeamTabsPageTest.insights

    SETTINGS = """
window.board.team.setRole = async (body) => { calls.push(["setRole", body]); if (fixture.setRoleError) throw new Error(fixture.setRoleError); return {}; };
const boxes = () => [...document.querySelectorAll("#teamRoles tr[data-member]")].map(r => [r.dataset.member, ...[...r.querySelectorAll("input")].map(i => i.checked)]);
"""

    def fixture(self, admin, manager, flags=True):
        fixture = self.board()
        fixture["team"]["link"].update(admin=admin, manager=manager, role="admin" if admin else "member")
        for member, held in zip(fixture["team"]["members"], ((True, True), (admin, manager), (False, True))):
            member["role"] = "admin" if held[0] else "member"
            if flags:
                member.update(admin=held[0], manager=held[1])
        return fixture

    def test_an_admin_sets_two_toggles_per_person(self):
        result = self.probe(self.fixture(True, False), self.SETTINGS + """
const result = { before: boxes(), link: byId("teamLinkLine").textContent };
document.querySelector('#teamRoles tr[data-member="cara"] input[data-role="admin"]').click(); await wait(50);
result.roles = [...byId("teamInviteRole").querySelectorAll("option")].map(o => o.value);
finish(result);
""", hash="#team/settings")
        self.assertEqual(result["before"], [["alice", True, True], ["bob", True, False], ["cara", False, True]])
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "setRole"], [{"member": "cara", "admin": True}])
        self.assertIn("as Bob (admin)", result["link"])
        self.assertEqual(result["roles"], ["member", "manager", "admin", "manager,admin"])

    def test_a_refusal_shows_under_the_toggles_and_the_box_goes_back(self):
        fixture = dict(self.fixture(True, False), setRoleError="bob is the team's last admin: make someone else an admin first")
        result = self.probe(fixture, self.SETTINGS + """
document.querySelector('#teamRoles tr[data-member="bob"] input[data-role="admin"]').click(); await wait(100);
finish({ after: boxes()[1], error: byId("teamRolesError").textContent });
""", hash="#team/settings")
        self.assertEqual(result["after"], ["bob", True, False])
        self.assertIn("bob is the team's last admin", result["error"])

    def test_a_manager_who_is_no_admin_has_no_settings_and_an_older_hub_no_toggles(self):
        script = self.SETTINGS + "finish({ roles: !!byId('teamRoles'), areas: !!byId('teamAreaNew'), text: byId('teamBody').textContent });"
        manager = self.probe(self.fixture(False, True), script, hash="#team/settings")
        self.assertEqual((manager["roles"], manager["areas"]), (False, False))
        self.assertIn("as Bob (manager)", manager["text"])
        older = self.probe(self.fixture(True, True, flags=False), script, hash="#team/settings")
        self.assertEqual((older["roles"], older["areas"]), (False, True))
        self.assertIn("needs a hub of river-board 0.40.0", older["text"])

    def leave(self, admins):
        fixture = self.fixture(True, True)
        for member in fixture["team"]["members"]:
            member["admin"] = member["id"] in admins
        return self.probe(fixture, """
let asked = ""; window.confirm = (text) => { asked = text; return false; };
button(byId("teamLinkLine"), "Leave").click(); await wait(50);
finish({ asked });
""", hash="#team/settings")["asked"]

    def test_the_last_admin_is_told_what_the_team_loses(self):
        asked = self.leave(["bob"])
        self.assertIn("You are the team's last admin", asked)
        for lost in ("invite", "remove", "visibility", "boards", "permissions", "hub's command line"):
            self.assertIn(lost, asked)
        self.assertNotIn("last admin", self.leave(["bob", "alice"]))

    def test_a_member_sees_their_own_row_and_who_sees_the_others(self):
        fixture = dict(self.fixture(False, False), insights=dict(self.insights([("bob", "Bob")]), manager=False))
        fixture["insights"]["team"]["work"] = {"commits": 12, "added": 1612, "removed": 140, "reviews": 3}
        result = self.probe(fixture, "finish({ people: !!byId('insightsPeople'), text: byId('teamBody').textContent });", hash="#team/insights")
        self.assertTrue(result["people"])
        self.assertIn("Only the team's managers see other people's numbers.", result["text"])
        self.assertIn("Work: 12 commits, +1612 -140, 3 reviews.", result["text"])


if __name__ == "__main__":
    unittest.main()
