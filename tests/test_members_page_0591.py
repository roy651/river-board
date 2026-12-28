"""Tests of 0.59.1 on the page: Remove beside a name and "Close this team..." in Team > Settings, who sees them, what they ask, what stands on the
board of one who was taken out, and a second window of the one who takes a backlog card. Real boards and a real hub, the page in headless Chrome
with a real mouse and real keys.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_members_page_0591.py
"""

import json
import os
import unittest

import test_team
from disc_people import PeopleCase
from test_backlog_0590 import BacklogCase
from test_board import CHROME
from test_members_0591 import IN_30_DAYS, PersonsBoard

ROWS = 'return [...document.querySelectorAll("#teamRoles tr[data-member]")].map(r => [r.dataset.member, r.lastElementChild.textContent])'
BODY = 'return document.getElementById("teamBody").textContent'


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class MembersPageTest(PersonsBoard, PeopleCase):
    def settings(self, member, name, view="stacked", **how):
        """The team's settings on this member's page."""
        person = self.page_of(member, name, **how)
        person.run("setView('%s')" % view)
        person.click('[id^="tab-t:"]')
        person.click('[id^="info-t:"]')
        person.click("#teamTab-settings")
        return person

    def page_of(self, member, name, **how):
        return PeopleCase.page(self, member, name, **how)

    def away(self, person):
        person.browser.send("Page.navigate", person.page, url="about:blank")

    def people(self, person, *wanted):
        person.until("JSON.stringify((() => { " + ROWS + " })()) === " + json.dumps(json.dumps([list(one) for one in wanted], separators=(",", ":"))))

    def platform(self):
        """Mia's team on Alice's server, with Dan."""
        mia, dan = test_team.Board(self, "Mia").start(), test_team.Board(self, "Dan").start()
        self.team(mia, "open", link=self.team(self.alice, "pass")["link"], team="Platform", name="Mia")
        self.until(lambda: mia.team_state() == "connected")
        self.team(dan, "join", link=self.team(mia, "invite", name="Dan")["link"])
        self.until(lambda: dan.team_state() == "connected" and "Dan" in self.names(mia))
        for member in (mia, dan):
            self.team(member, "share", answer="all")
        return mia, dan

    def test_an_admin_removes_somebody_and_they_read_who(self):
        blake = self.joined("Blake")
        self.joined("Cara")
        self.write(blake, "streams", "w3", no=3, title="Prices", state="running")
        self.team(blake, "share", answer="all")
        self.until(lambda: any(one["id"] == "blake" and one["cards"] == 1 for one in self.alice.call("GET", "/api/team")[1]["members"]), 20)
        a = self.settings(self.alice, "alice")
        self.people(a, ("alice", ""), ("blake", "Remove..."), ("cara", "Remove..."))  # not beside one's own name
        a.click("#remove-blake")
        a.until('document.activeElement.id === "memberRemoveNo"')
        said = a.run('return document.getElementById("memberRemove").textContent')
        for words in ("Remove Blake from Team?", "Their board leaves the team at once, and says that you removed them.", "Their 1 shared card and the notes to them go from the team.",
                      "What they wrote on the team's cards stays, with their name.", "The cards on their own board stay with them", "They can come back with a new invite, as somebody new."):
            self.assertIn(words, said)
        a.key("Enter")  # the keyboard is on Cancel, so this asks nothing more and removes nobody
        a.until('!document.getElementById("memberRemove") && document.activeElement.id === "remove-blake"')
        self.assertEqual(self.names(self.alice), ["Alice", "Blake", "Cara"])
        a.click("#remove-blake")
        a.click("#memberRemoveGo")
        self.people(a, ("alice", ""), ("cara", "Remove..."))
        a.until('document.getElementById("memberRemoved").textContent === "Blake is off the team."')
        self.away(a)

        self.off(blake)
        b = self.page_of(blake, "blake")
        b.until('document.querySelector(".sessiontabs .askmark")')
        self.assertEqual(b.run('return document.querySelector(".sessiontabs .askmark").textContent'), "ended")
        for view in ("stacked", "split"):
            b.run("setView('%s')" % view)
            b.click('[id^="tab-t:"]')
            b.until('document.getElementById("teamTopBody").textContent.startsWith("Alice removed you from Team. The cards on your own board stay.")')
            self.assertEqual(b.run('return [...document.querySelectorAll("#teamTopBody button")].map(e => e.textContent)'), ["Leave"])  # beside the words that name it
        b.click('[id^="info-t:"]')
        self.assertIn("Alice removed you from Team.", b.run(BODY))
        self.assertEqual(b.run('return [...document.querySelectorAll("#teamBody button")].map(e => e.textContent)'), ["Leave"])  # no tab either: they had nothing to show but "Reading the cards"
        self.assertIn("You are not on it any more. This board forgets the team, and is free for another one.", b.run("return leaveQuestion(team.link)"))
        b.run("window.confirm = () => true")
        b.press("Leave")
        b.until('document.getElementById("teamJoinBox")')
        self.assertEqual(blake.card("w3")["title"], "Prices")

    def test_an_open_page_drops_the_colleagues_when_the_board_hears_it(self):
        """Blake reads a card of Alice's on the team's page, and has begun a note about it and a line on a discussion, when she removes him."""
        blake = self.joined("Blake")
        for member in (self.alice, blake):
            self.team(member, "share", answer="all")
        self.write(self.alice, "streams", "w41", no=41, title="A quiet merger", state="running", summary="All of it is settled")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.until(lambda: blake.call("GET", "/api/team/card?member=alice&id=w41")[0] == 200, 20)
        for view in ("stacked", "split"):
            with self.subTest(view):
                b = self.page_of(blake, "blake")
                b.run("setView('%s')" % view)
                b.click('[id^="tab-t:"]')
                b.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (card, card))
                b.until('document.querySelector("#ask-disc-%s")' % card)
                b.click("#ask-disc-" + card)
                b.type("Not yet posted")
                b.click('[id^="info-t:"]')
                b.click("#teamTab-cards")
                b.until('teamView.all && teamView.all.alice && teamView.all.alice.length')
                b.run('openTeamCard("alice", "w41")')
                b.until('document.getElementById("teamBody").textContent.includes("All of it is settled")')
                b.press("Send to Alice about this...")
                b.until("Object.keys(sendingTo).length")
                b.run("Object.values(sendingTo)[0].text = 'Which day?'; render();")
                self.page(self.alice, "remove", member="blake" if view == "stacked" else "blake-2")
                self.until(lambda: blake.team_state() == "removed from the team", 20)
                b.until("offTeam(team.link)", 5)  # it is told, and does not wait for its next look
                seen = b.run("return document.body.innerText + JSON.stringify([teamView, team.members, discWhole])")
                self.assertNotIn("quiet merger", seen)
                self.assertNotIn("is settled", seen)
                words = b.run(BODY)
                self.assertIn("Which day?", words)       # what he wrote himself waits there, to be copied
                self.assertIn("Not yet posted", words)
                b.click('[id^="tab-t:"]')
                self.assertNotIn("quiet merger", b.run("return document.body.innerText"))
                b.go("#team/cards")
                self.assertNotIn("Reading the", b.run(BODY))
                b.run("window.confirm = () => true")
                b.press("Leave")
                b.until('document.getElementById("teamJoinBox")')
                self.assertEqual(blake.cli("team", "join", self.hub.invite("Blake")).returncode, 0)
                self.until(lambda: blake.team_state() == "connected", 20)
                b.run("await loadTeam(); await loadTeam();")
                self.assertTrue(b.run('return teamJoined() && !offTeam(team.link)'))  # the words that waited do not stop the page on the next team
                self.away(b)
                self.team(blake, "share", answer="all")
                self.until(lambda: blake.call("GET", "/api/team/card?member=alice&id=w41")[0] == 200 and card in self.rows(blake), 20)

    def test_the_owner_of_the_server_and_who_is_no_admin(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        self.hub.command("role", "--name", "blake", "--admin", "on")
        self.hub.command("role", "--name", "cara", "--manager", "on")
        self.until(lambda: blake.call("GET", "/api/team")[1]["link"]["admin"] and cara.call("GET", "/api/team")[1]["link"]["manager"], 20)
        b = self.settings(blake, "blake")
        self.people(b, ("alice", "owns the server"), ("blake", ""), ("cara", "Remove..."))
        self.assertIn("Alice owns this server and cannot be removed.", b.run('return document.querySelector("#teamRoles .hint").title'))
        self.assertEqual(b.run('return [teamClose.disabled, teamCloseWhy.textContent]'), [True, "Alice owns this server, and the owner's team stays open. The members can leave it. "
                                                                                                "Or a member of another team is made the owner first, on the server's machine (river_hub.py owner)."])
        # A page that does not know it yet hears it from the server.
        b.run('teamForm.removing = "alice"; render();')
        b.click("#memberRemoveGo")
        b.until('document.getElementById("teamEndError")')
        self.assertEqual(b.run("return teamEndError.textContent"), "The server refused: alice owns this server: give it to someone else first (river_hub.py owner).")
        b.click("#memberRemoveNo")
        self.assertEqual(self.names(blake), ["Alice", "Blake", "Cara"])
        # A hub before 0.59.1 does not say who owns it, and closes no team for an admin.
        self.assertEqual(b.run('team.server = { owner: false }; render(); return [!!document.getElementById("teamClose"), teamCloseWhy.textContent, document.getElementById("remove-alice").textContent]'),
                         [False, "To close the team from here, its server needs river-board 0.59.1 or newer. Whoever runs the server updates it.", "Remove..."])
        self.away(b)
        for role in ("on", "off"):  # a manager, then a member
            self.hub.command("role", "--name", "cara", "--manager", role)
            self.until(lambda: cara.call("GET", "/api/team")[1]["link"]["manager"] is (role == "on"), 20)
            c = self.settings(cara, "cara")
            self.assertEqual(c.run('return [...document.querySelectorAll("#teamBody button:not([role=tab])")].map(e => e.textContent).filter(t => /Remove|Close/.test(t))'), [], role)
            self.away(c)

    def test_an_admin_closes_the_team(self):
        mia, dan = self.platform()
        m = self.settings(mia, "mia", view="split")
        m.click("#teamClose")
        m.until('document.activeElement.id === "teamCloseName" && teamCloseGo.disabled')
        said = m.run("return teamCloseForm.textContent")
        for words in ("Close Platform?", "You and 1 other member are off the team at once, and every board says that you closed it.", "are gone for everybody", "The cards on everybody's own board stay, and the notes they got. No more answers come.",
                      "The server keeps the team's files for 30 days. Until then its owner can bring the team back, and everybody needs a new invite then.", "To close it, type its name."):
            self.assertIn(words, said)
        m.type("Platfor")
        m.until("teamForm.closeName === 'Platfor' && teamCloseGo.disabled")
        self.assertEqual(m.run("render(); teamCloseName.blur(); return [teamCloseName.value, reloadWaitsFor()]"), ["Platfor", "words not sent"])  # a redraw keeps it, and no update reloads the page over it
        m.click("#teamCloseName")
        m.type("m")
        m.until("!teamCloseGo.disabled")
        # The server is away: nothing is closed, and nothing waits to go out.
        self.hub.stop()
        m.click("#teamCloseGo")
        m.until('document.getElementById("teamEndError")', 30)
        self.assertEqual(m.run("return teamEndError.textContent"), "The team's server did not answer. Nothing waits here to be sent later: press again once it answers.")
        self.assertEqual((json.loads((mia.board_dir / "outbox.json").read_text()), m.run("return teamCloseName.value")), ([], "Platform"))
        self.hub.restart()
        self.until(lambda: mia.team_state() == "connected" and dan.team_state() == "connected", 30)
        self.assertEqual(self.names(mia), ["Dan", "Mia"])
        m.click("#teamCloseGo")
        m.until('document.getElementById("teamBody").textContent.includes("You closed Platform. ")', 20)
        self.assertEqual(m.run('return [...document.querySelectorAll("#teamBody button:not([role=tab])")].map(e => e.textContent)'), ["Leave"])  # nothing of an admin's is left
        self.away(m)
        self.off(dan)
        d = self.page_of(dan, "dan", width=400)
        d.click('[id^="tab-t:"]')
        d.until('document.getElementById("teamTopBody").textContent.includes("Mia closed Platform.")')
        self.assertIn("until " + IN_30_DAYS() + ".", d.run("return teamTopBody.textContent"))

    def test_the_question_says_what_this_server_does(self):
        """An admin's invite links stop with them. A server before 0.59.1 stops no link and names nobody, and the question promises neither."""
        self.joined("Blake"), self.joined("Cara")
        self.hub.command("role", "--name", "blake", "--admin", "on")
        self.until(lambda: any(one["id"] == "blake" and one["admin"] for one in self.alice.call("GET", "/api/team")[1]["members"]), 20)
        a = self.settings(self.alice, "alice")
        links, named, unnamed = "Invite links that they made and nobody used stop working.", "says that you removed them", "says that it was removed. What waits there for the team ends when they press Leave."
        asks = lambda member, server="": a.run('%s teamForm.removing = "%s"; render(); return document.getElementById("memberRemove").textContent' % (server, member))
        blake, cara, older = asks("blake"), asks("cara"), asks("blake", "team.server = { owner: true };")
        self.assertEqual([[words in said for words in (links, named, unnamed)] for said in (blake, cara, older)], [[True, True, False], [False, True, False], [False, False, True]])
        self.assertIn("Invite links that you made and nobody used stop working.", a.run("team.server = { owner: false, ownerHere: null }; return leaveQuestion(team.link)"))

    def test_one_who_is_no_admin_any_more_removes_nobody(self):
        self.joined("Blake")
        a = self.settings(self.alice, "alice")
        a.click("#remove-blake")
        self.hub.command("role", "--name", "blake", "--admin", "on")
        self.hub.command("role", "--name", "alice", "--admin", "off")
        a.click("#memberRemoveGo")
        a.until('!document.getElementById("teamRoles")')  # she is no admin any more, and the page says so by what it shows
        self.assertEqual(self.names(self.alice), ["Alice", "Blake"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class SecondWindowTest(BacklogCase, PeopleCase):
    def test_a_second_window_does_not_ask_to_give_it_back(self):
        """Alice takes a card in one window. Her other one, which has the card open, never asks "Give it back?" on the way to the work card."""
        cards = [self.put(title="Card " + str(n)) for n in range(6)]
        a = self.page(self.alice, "alice")
        a.click('[id^="tab-t:"]')
        a.until('discCard("disc-%s")' % cards[-1])
        a.run("window.asked = []; const was = render; render = (...how) => { const drawn = was(...how); for (const s of discCards()) if (isBacklog(s) && backlogAsks(s)) asked.push(s.title); return drawn; };")
        for card in cards:
            self.take(self.alice, card)
            a.until('discCard("disc-%s").disc.state === "taken" && workCardOf(discCard("disc-%s")) && !discCard("disc-%s").disc.making' % (card, card, card))
        self.assertEqual(a.run("return asked"), [])
        work = next(doc_id for doc_id, one in self.docs(self.alice, "streams").items() if (one.get("teamCard") or {}).get("id") == cards[0])
        self.write(self.alice, "streams", work, op="update", archived=True)
        a.until("asked.includes('Card 0')")  # one that is really unfinished asks
        # The moment itself is too short to be met each time: what the page does in it, with the same card.
        asks = 'const s = discCard("disc-%s"), loaded = state.loaded; ' % cards[0]
        self.assertEqual(a.run(asks + 'const found = [backlogAsks(s)]; s.disc.making = true; found.push(backlogAsks(s)); s.disc.making = false; state.loaded = 1; found.push(backlogAsks(s)); state.loaded = loaded; return found;'), [True, False, False])


if __name__ == "__main__":
    unittest.main()
