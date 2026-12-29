"""Tests of 0.60.1 on the page: Copy link, New link and Remove beside an invite in Team > Settings, and beside a link that opens a team. Real boards
and a real hub, the page in headless Chrome with a real mouse and real keys.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_invites_page_0601.py

INVITES_PICTURES=<folder> also takes pictures at three widths, light and dark.
"""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

import test_hub
import test_members_page_0591
from test_backlog_0590 import before_the_backlog
from test_board import CHROME
from test_hub import river_hub
from test_invites_0601 import INVITE_WORDS, RELEASED

ROWS = '[...document.querySelectorAll("#%s tr")].slice(1).map(r => [r.children[0].textContent, r.children[%d].textContent, [...r.querySelectorAll("button")].map(b => b.textContent).join(" ")])'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class InvitesPageCase(test_members_page_0591.PersonsBoard, test_members_page_0591.PeopleCase):
    older = test_members_page_0591.MembersPageTest  # its helpers, not its tests
    settings, page_of, away = older.settings, older.page_of, older.away
    del older

    def rows(self, person, *wanted):
        """Waits until the list of invites shows these, in any order: (name, the buttons)."""
        self.until(lambda: sorted((name, buttons) for name, _, buttons in person.run("return " + ROWS % ("teamInvites", 2))) == sorted(wanted), 15)

    def copies(self, person):
        """The page's copies go into window.copied: headless Chrome has no clipboard for a page without the focus."""
        person.run("window.copied = []; navigator.clipboard.writeText = async (text) => { copied.push(text); };")

    def invite(self, member, name="Blake", role="member"):
        made = self.page(member, "invite", name=name, role=role)
        return made["invite"]["id"], made["link"]

    def by_command(self, name):
        """A link that no board has: made on the server's machine."""
        return self.hub.invite(name)

    def focus(self, person, wanted):
        person.until("document.activeElement.id === " + json.dumps(wanted))


class InvitesPageTest(InvitesPageCase):
    def made_at(self, folder, record_id, at):
        path = self.hub.root / folder / (record_id + ".json")
        path.write_text(json.dumps(dict(json.loads(path.read_text()), createdAt=at)))

    def test_two_links_of_one_day_are_told_apart(self):
        """The owner made one for Kim and one for Lee, and takes back Kim's."""
        times = ["2026-12-29T09:21:07Z", "2026-12-29T09:40:10Z", "2026-12-29T09:40:52Z"]
        passes = [self.page(self.alice, "pass") for _ in times]
        for made, at in zip(passes, reversed(times)):  # the last one made says the earliest time, so no other order fits by chance
            self.made_at("passes", made["id"], at)
        blakes = [self.invite(self.alice)[0] for _ in range(2)]
        for invite, at in zip(blakes, times):
            self.made_at("teams/first/invites", invite, at)
        a = self.settings(self.alice, "alice")
        shown = self.wait_rows(a, 3, "serverPasses", 1)
        self.assertEqual([first for first, _, _ in shown], ["2026-12-29 09:21", "2026-12-29 09:40:10", "2026-12-29 09:40:52"])
        a.click("#link-remove-" + passes[2]["id"])
        self.assertIn("Remove the link made on 2026-12-29 09:21?", a.run('return document.getElementById("linkQuestion").textContent'))
        a.click("#linkGo")
        a.until('document.getElementById("linkDone") && document.getElementById("linkDone").textContent === "Removed: the link made on 2026-12-29 09:21."')
        gone = [self.hub.call("POST", "/api/teams", {"pass": made["link"].rsplit("/", 1)[1][:-len(".open")], "team": "", "name": ""})[0] for made in passes]
        self.assertEqual(gone, [400, 400, 410])  # the other two still open a team
        # Two invites for one name say when they were made. One name alone does not.
        self.assertEqual([first for first, _, _ in self.wait_rows(a, 3) if first != "Alice"], ["Blake, made 2026-12-29 09:21", "Blake, made 2026-12-29 09:40"])
        a.click("#link-remove-" + blakes[1])
        self.assertIn("Remove the invite for Blake, made 2026-12-29 09:40?", a.run('return document.getElementById("linkQuestion").textContent'))
        a.click("#linkGo")
        self.rows(a, ("Alice", ""), ("Blake", "Copy link Remove..."))

    def test_a_question_that_is_gone_does_not_hold_the_page(self):
        """An update waits with its reload for what is open on the page, and for no more."""
        invite, link = self.invite(self.alice)
        a = self.settings(self.alice, "alice")
        a.click("#link-remove-" + invite)
        a.until('document.getElementById("linkQuestion")')
        a.until('(() => { window.scrollTo(0, 0); return reloadWaitsFor() === "the Team page"; })()')
        self.assertEqual(self.hub.join(link)[0], 200)
        a.run("await loadInvites()")
        a.until('!document.getElementById("linkQuestion")')
        a.until('(() => { window.scrollTo(0, 0); return reloadWaitsFor() === ""; })()')
        # A copy that was refused.
        second, link = self.invite(self.alice, "Cara")
        a.run("await loadInvites()")
        self.assertEqual(self.hub.join(link)[0], 200)
        a.click("#link-copy-" + second)
        a.until('document.getElementById("teamEndError")')
        a.until('(() => { window.scrollTo(0, 0); return reloadWaitsFor() === ""; })()')

    def test_the_list_stays_while_the_server_is_away(self):
        invite, link = self.invite(self.alice)
        a = self.settings(self.alice, "alice")
        self.rows(a, ("Alice", ""), ("Blake", "Copy link Remove..."))
        self.copies(a)
        self.hub.stop()
        for count in (1, 2):
            a.click("#link-copy-" + invite)
            a.until("copied.length === " + str(count) + " && !sendingNow.size")
        self.assertEqual(a.run("return copied"), [link] * 2)
        a.click("#link-remove-" + invite)
        a.click("#linkGo")
        a.until('document.getElementById("teamEndError") && document.getElementById("teamEndError").textContent.startsWith("The team\'s server did not answer.")')
        self.focus(a, "linkGo")
        self.hub.restart()
        self.invite(self.alice, "Cara")
        self.rows(a, ("Alice", ""), ("Blake", "Copy link Remove..."), ("Cara", "Copy link Remove..."))  # it is read again by itself
        a.click("#linkGo")
        self.rows(a, ("Alice", ""), ("Cara", "Copy link Remove..."))
        self.assertEqual(self.hub.join(link)[0], 410)

    def test_copy_a_link_again(self):
        invite, link = self.invite(self.alice)
        for view in ("stacked", "split"):
            with self.subTest(view):
                a = self.settings(self.alice, "alice", view)
                self.rows(a, ("Alice", ""), ("Blake", "Copy link Remove..."))
                self.assertNotIn(link, a.run("return document.documentElement.innerHTML + JSON.stringify([teamForm, serverForm, team])"))  # the list holds none
                self.copies(a)
                a.run('document.getElementById("link-copy-%s").focus()' % invite)
                a.key("Enter")
                a.until("copied.length === 1")
                self.assertEqual(a.run("return copied"), [link])
                a.until('document.getElementById("linkDone").textContent === "Copied: the invite for Blake."')
                self.focus(a, "link-copy-" + invite)
                # A browser that does not let it: the link shows, with its own Copy.
                a.run('navigator.clipboard.writeText = async () => { throw new Error("no"); };')
                a.click("#link-copy-" + invite)
                a.until('document.getElementById("teamBody").textContent.includes(%s)' % json.dumps(link))
                self.assertIn("One use, for Blake", a.run('return document.getElementById("teamBody").textContent'))
                self.away(a)

    def test_remove_asks_first_and_names_whose_it_is(self):
        invite, link = self.invite(self.alice)
        for view in ("stacked", "split"):
            with self.subTest(view):
                a = self.settings(self.alice, "alice", view, width=400)
                self.rows(a, ("Alice", ""), ("Blake", "Copy link Remove..."))
                self.assertLessEqual(a.run("return document.documentElement.scrollWidth"), 400)
                a.click("#link-remove-" + invite)
                self.focus(a, "linkNo")
                said = a.run('return document.getElementById("linkQuestion").textContent')
                self.assertIn("Remove the invite for Blake?The link stops working at once.", said)
                a.key("Enter")  # the keyboard is on Cancel
                a.until('!document.getElementById("linkQuestion")')
                self.focus(a, "link-remove-" + invite)
                self.assertEqual(len(self.alice.call("GET", "/api/team/invites")[1]["invites"]), 2)
                if view == "stacked":
                    self.away(a)
        a.key("Enter")
        self.focus(a, "linkNo")
        a.key("Tab", shift=True)
        self.focus(a, "linkGo")
        a.key("Enter")
        a.until('document.getElementById("linkDone") && document.getElementById("linkDone").textContent === "Removed: the invite for Blake."')
        self.focus(a, "linkDone")
        self.rows(a, ("Alice", ""))
        self.assertEqual(self.hub.join(link), (410, {"error": INVITE_WORDS}))

    def test_a_link_made_elsewhere_gets_a_new_one(self):
        old = self.by_command("Cara")
        a = self.settings(self.alice, "alice")
        self.rows(a, ("Alice", ""), ("Cara", "New link Remove..."))
        a.click('[id^="link-renew-"]')
        self.focus(a, "linkNo")
        said = a.run('return document.getElementById("linkQuestion").textContent')
        self.assertIn("Make a new link in place of the invite for Cara?The link you or somebody sent stops working.", said)
        self.assertEqual(self.hub.call("POST", "/api/invites", {})[0], 401)
        a.click("#linkGo")
        a.until("teamForm.made")
        self.focus(a, "linkDone")
        self.rows(a, ("Alice", ""), ("Cara", "Copy link Remove..."))
        new = a.run("return teamForm.made.link")
        shown = a.run('return document.getElementById("teamBody").textContent')
        self.assertIn(new, shown)
        self.assertIn("The old link does not work any more.", shown)
        self.assertEqual(self.hub.join(old)[0], 410)
        # The new link leaves the page with its invite.
        a.click('[id^="link-remove-"]')
        a.click("#linkGo")
        self.rows(a, ("Alice", ""))
        self.assertNotIn(new, a.run("return document.documentElement.innerHTML"))
        self.assertEqual(self.hub.join(new)[0], 410)

    def test_used_and_run_out_invites(self):
        river_hub.new_invite(self.hub.data, "Dan", "member", days=-1)
        invite, link = self.invite(self.alice, "Blake")
        a = self.settings(self.alice, "alice")
        found = {first: (expires, buttons) for first, expires, buttons in self.wait_rows(a, 3)}
        self.assertEqual((found["Alice"][1], found["Dan"]), ("", ("Ran out", "Remove...")))
        self.assertEqual(self.hub.join(link)[0], 200)  # Blake joins while the list still offers the link
        a.click("#link-remove-" + invite)
        a.click("#linkGo")
        a.until('document.getElementById("teamEndError") && document.getElementById("teamEndError").textContent === "The server refused: this link was used already."')
        self.focus(a, "teamEndError")
        self.assertEqual({first: buttons for first, _, buttons in self.wait_rows(a, 3)}["Blake"], "")
        a.click('[id^="link-remove-"]')
        self.assertIn("Remove the invite for Dan?The link has run out already.", a.run('return document.getElementById("linkQuestion").textContent'))
        a.click("#linkGo")
        self.wait_rows(a, 2)

    def wait_rows(self, person, count, table="teamInvites", column=2):
        person.until(ROWS % (table, column) + ".length === " + str(count))
        return person.run("return " + ROWS % (table, column))

    def test_the_links_that_open_a_team(self):
        a = self.settings(self.alice, "alice")
        a.click("#serverPass")
        a.until("serverForm.made")
        [[_, _, buttons]] = self.wait_rows(a, 1, "serverPasses", 1)
        self.assertEqual(buttons, "Copy link Remove...")
        first = a.run("return serverForm.made.link")
        self.copies(a)
        a.click('#serverPasses [id^="link-copy-"]')
        a.until("copied.length === 1")
        self.assertEqual(a.run("return copied"), [first])
        a.click('#serverPasses [id^="link-remove-"]')
        self.focus(a, "linkNo")
        self.assertRegex(a.run('return document.querySelector("#teamServer #linkQuestion").textContent'), r"^Remove the link made on \d{4}-\d\d-\d\d \d\d:\d\d\?The link stops working at once")
        a.click("#linkGo")
        a.until('!document.getElementById("serverPasses") && !serverForm.made')
        self.assertEqual(self.hub.call("POST", "/api/teams", {"pass": first.rsplit("/", 1)[1][:-len(".open")], "team": "Shop", "name": "Kim"})[0], 410)
        # One that another board of the owner made.
        _, token = river_hub.Teams.new_pass(mock.Mock(save_pass=lambda made: river_hub.write_json(self.hub.root / "passes" / (made["id"] + ".json"), made)))
        a.click("#teamTab-people"), a.click("#teamTab-settings")
        self.assertEqual(self.wait_rows(a, 1, "serverPasses", 1)[0][2], "New link Remove...")
        a.click('#serverPasses [id^="link-renew-"]')
        a.click("#linkGo")
        a.until("serverForm.made && serverForm.made.link")
        self.assertEqual(self.hub.call("POST", "/api/teams", {"pass": token, "team": "Shop", "name": "Kim"})[0], 410)

    @unittest.skipUnless(os.environ.get("INVITES_PICTURES"), "pictures on demand")
    def test_pictures(self):
        folder = Path(os.environ["INVITES_PICTURES"])
        river_hub.new_invite(self.hub.data, "Dan", "member", days=-1)
        self.by_command("Cara")
        invite, _ = self.invite(self.alice, "Blake", "manager,admin")
        self.page(self.alice, "pass")
        for width in (1280, 900, 400):
            for view in ("stacked", "split"):
                a = self.settings(self.alice, "alice", view, width=width)
                self.wait_rows(a, 4)
                a.click("#link-remove-" + invite)
                for dark in (False, True):
                    a.dark(dark)
                    a.run('document.getElementById("teamInvites").scrollIntoView({ block: "start" })')
                    a.picture(folder / ("invites_%d_%s_%s.png" % (width, view, "dark" if dark else "light")))
                self.away(a)


class OlderHubPageTest(InvitesPageCase):
    def setUp(self):
        older = mock.patch.object(test_hub, "HUB", before_the_backlog(self, RELEASED) / "river_hub.py")
        older.start()
        self.addCleanup(older.stop)
        super().setUp()

    def test_a_server_of_0591_copies_what_the_board_has_and_says_what_it_needs(self):
        _, link = self.invite(self.alice)
        self.by_command("Cara")
        a = self.settings(self.alice, "alice")
        a.until(ROWS % ("teamInvites", 2) + ".length === 3")
        self.assertEqual({first: buttons for first, _, buttons in a.run("return " + ROWS % ("teamInvites", 2))}, {"Alice": "", "Blake": "Copy link", "Cara": ""})
        self.assertEqual(a.run('return document.getElementById("teamInvitesOld").textContent'),
                         "To remove an invite from here, the team's server needs river-board 0.60.1 or newer. Whoever runs the server updates it.")
        a.until("serverForm.passes === false")
        self.assertIn("this server needs river-board 0.60.1 or newer", a.run('return document.getElementById("teamServer").textContent'))
        self.copies(a)
        a.click('[id^="link-copy-"]')
        a.until("copied.length === 1")
        self.assertEqual(a.run("return copied"), [link])


if __name__ == "__main__":
    unittest.main()
