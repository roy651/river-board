"""Tests of 0.63.0: who follows a discussion and notices a new message, as the hub keeps it and as each board says it, the lines of those that name the person, "@everyone" and
the button with "@", and the message in the Inbox. Boards and a hub on loopback, pages in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_named_0630.py
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_hub
from disc_people import PeopleCase
from test_board import CHROME
from test_team import Board
from test_discussions_link_0580 import WORD, DiscussionCase, press


class FollowCase(DiscussionCase):
    def setUp(self):
        super().setUp()
        self.blake, self.cara = self.joined("Blake"), self.joined("Cara")
        self.card = self.opened(self.alice, text="Two drafts are ready.")
        for member in (self.blake, self.cara):
            self.reaches(member, self.card)
        self.until(lambda: all(len(self.ask_board(member, "people")["members"]) == 3 for member in (self.alice, self.blake, self.cara)))

    def followers(self, member):
        return self.ask_board(member, "read", card=self.card)["followers"]

    def on_hub(self):
        return json.loads((self.hub.data / "shared" / (self.card + ".json")).read_text()).get("follows")


class FollowersTest(FollowCase):
    def test_who_started_wrote_was_named_or_pressed_follow(self):
        self.assertEqual((self.followers(self.blake), self.followers(self.alice)), (["Alice"], []))
        self.says(self.blake, self.card, "The calm one.")
        self.until(lambda: self.followers(self.alice) == ["Blake"])
        self.ask_board(self.cara, "mark", card=self.card, follow=True)
        self.until(lambda: self.followers(self.alice) == ["Blake", "Cara"])
        self.assertEqual((self.followers(self.cara), self.on_hub()), (["Alice", "Blake"], {"cara": True}))

    def test_a_mute_is_told_to_no_colleague(self):
        self.says(self.blake, self.card, "The calm one.")
        self.until(lambda: self.followers(self.alice) == ["Blake"])
        self.ask_board(self.cara, "mark", card=self.card, follow=True)
        self.ask_board(self.blake, "mark", card=self.card, mute=True)
        self.until(lambda: self.on_hub() == {"blake": False, "cara": True})
        rev = lambda member: self.ask_board(member, "read", card=self.card)["card"]
        self.until(lambda: rev(self.blake).get("follows") == {"blake": False, "cara": True})
        now = rev(self.blake)["rev"]
        self.until(lambda: rev(self.alice)["rev"] == now and rev(self.cara)["rev"] == now)
        self.assertEqual([rev(member)["follows"] for member in (self.alice, self.cara)], [{"cara": True}, {"cara": True}])
        self.assertEqual(self.followers(self.alice), ["Blake", "Cara"])
        self.ask_board(self.blake, "mark", card=self.card, mute=False)
        self.until(lambda: self.on_hub() == {"cara": True})

    def test_following_changes_neither_the_time_nor_the_order_of_the_discussion(self):
        before = self.ask_board(self.alice, "read", card=self.card)["card"]
        self.ask_board(self.alice, "mark", card=self.card, mute=True)  # its owner
        self.until(lambda: self.on_hub() == {"alice": False})
        self.until(lambda: self.ask_board(self.blake, "read", card=self.card)["card"].get("follows") == {})
        after = self.ask_board(self.blake, "read", card=self.card)["card"]
        self.assertEqual([after[key] for key in ("updatedAt", "ownerAt", "summary")], [before[key] for key in ("updatedAt", "ownerAt", "summary")])

    def test_pressed_while_the_hub_is_away_the_last_press_goes_out_later(self):
        self.hub.stop()
        self.until(lambda: not self.ask_board(self.cara, "list")["hubOk"], 30)
        for on in ({"follow": True}, {"mute": True}, {"mute": False}):
            self.ask_board(self.cara, "mark", card=self.card, **on)
        waiting = [entry for entry in json.loads((self.cara.board_dir / "outbox.json").read_text()) if entry["path"].endswith("/follow")]
        self.assertEqual([entry["body"]["on"] for entry in waiting], [True])
        self.hub.restart()
        self.until(lambda: self.on_hub() == {"cara": True}, 40)
        self.until(lambda: self.followers(self.alice) == ["Cara"], 40)

    def test_what_the_hub_takes_as_an_answer(self):
        token = self.alice.token() if hasattr(self.alice, "token") else json.loads((self.alice.board_dir / "team.json").read_text())["token"]
        for on, status in ((True, 200), (None, 200), ("yes", 400), (1, 400)):
            self.assertEqual(self.hub.call("POST", "/api/shared/follow", {"card": self.card, "on": on, "clientId": press()}, token)[0], status, on)


class NamedLinesTest(FollowCase):
    def test_a_message_that_names_one_is_a_line_with_its_first_words_until_it_is_marked(self):
        self.says(self.blake, self.card, "@Alice " + WORD + "\nand " + "x" * 300, names=["alice"])
        self.until(lambda: self.rows(self.alice)[self.card]["namedLines"])
        line = self.rows(self.alice)[self.card]["namedLines"][0]
        self.assertEqual((line["n"], line["by"], line["text"][:len(WORD) + 11]), (2, "Blake", "@Alice " + WORD + " and"))
        self.assertLessEqual(len(line["text"]), 160)
        for command in (["status"], ["check"], ["push-text", "--named"]):
            self.assertNotIn(WORD, self.alice.cli(*command).stdout, command)
        self.assertNotIn(WORD, json.dumps([self.alice.call("GET", "/api/docs/" + name + "?whole=1")[1] for name in ("streams", "items", "talk", "meta")]))
        self.ask_board(self.alice, "mark", card=self.card, names=[2])
        self.assertEqual(self.rows(self.alice)[self.card]["namedLines"], [])


class OlderTeamServerTest(FollowCase):
    """The team's server is still 0.62.0, taken from this repository's history: it keeps nobody's Follow."""

    def setUp(self):
        old = subprocess.run(["git", "-C", str(test_hub.HUB.parent), "show", "3fe1b0e:./river_hub.py"], capture_output=True)
        self.assertEqual(old.returncode, 0, old.stderr)
        folder = Path(tempfile.mkdtemp(prefix="hub-0620-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "river_hub.py").write_bytes(old.stdout)
        older = mock.patch.object(test_hub, "HUB", folder / "river_hub.py")
        older.start()
        self.addCleanup(older.stop)
        super().setUp()

    def test_who_wrote_or_was_named_is_known_and_the_rest_works(self):
        self.says(self.blake, self.card, "@Cara, the calm one.", names=["cara"])
        self.until(lambda: self.followers(self.alice) == ["Blake", "Cara"])
        self.ask_board(self.cara, "mark", card=self.card, mute=True)
        self.assertTrue(self.rows(self.cara)[self.card]["muted"])
        self.assertEqual([entry for entry in json.loads((self.cara.board_dir / "outbox.json").read_text())], [])
        self.assertIsNone(self.on_hub())
        # Once the team's server is updated, it hears of it.
        new = Path(test_hub.__file__).resolve().parent.parent / "skills" / "board" / "river_hub.py"
        with mock.patch.object(test_hub, "HUB", new):
            self.hub.restart()
        self.until(lambda: self.on_hub() == {"cara": False}, 40)


class TwoBoardsTest(FollowCase):
    """The same membership on two boards, as after a project folder was copied."""

    def rev(self):
        """The number of the hub's writes of this card. Its file does not have the last one when that was a message."""
        token = json.loads((self.alice.board_dir / "team.json").read_text())["token"]
        return self.hub.call("GET", "/api/shared/card?id=" + self.card, None, token)[1]["card"]["rev"]

    def settled(self, wrote, most):
        """The hub's writes of this card since `wrote`, once no more came for three seconds."""
        time.sleep(3)
        now = self.rev()
        time.sleep(3)
        self.assertEqual(self.rev(), now, "the two boards still write")
        self.assertLessEqual(now - wrote, most)
        return now

    def copied(self, member):
        """A second board with the same project folder."""
        member.stop()
        other = Board(self, "Copy")
        shutil.rmtree(other.project)
        shutil.copytree(member.project, other.project)
        for one in (member, other):
            one.start()
        self.until(lambda: self.reads(member) and self.reads(other))
        return other

    def reads(self, member):
        return self.rows(member).get(self.card) and member.team_state() == "connected"

    def test_a_press_is_one_write_also_with_other_presses_on_the_other(self):
        other = self.copied(self.blake)
        before = self.rev()
        self.ask_board(self.blake, "mark", card=self.card, follow=True)
        self.until(lambda: self.on_hub() == {"blake": True})
        self.assertEqual(self.settled(before, 1), before + 1)
        self.ask_board(other, "mark", card=self.card, mute=True)
        self.until(lambda: self.on_hub() == {"blake": False})
        self.assertEqual(self.settled(before, 2), before + 2)

    def test_a_linked_card_that_stands_otherwise_on_each(self):
        self.write(self.blake, "streams", "w5", title="Draw the shop", state="idle", no=5)
        self.team(self.blake, "share", answer="all")
        self.ask_board(self.blake, "link", card=self.card, work="w5", press=press())
        self.until(lambda: self.blake.card("w5").get("teamCard"))
        other = self.copied(self.blake)
        before = self.settled(self.rev(), 2)
        self.write(self.blake, "streams", "w5", "update", state="running", running="Drawing")
        state = lambda: json.loads((self.hub.data / "shared" / (self.card + ".json")).read_text())["links"][0]["state"]
        self.until(lambda: state() == "running")
        self.assertEqual(self.settled(before, 1), before + 1)
        self.write(other, "streams", "w5", "update", state="blocked", blocked="Paper")
        self.until(lambda: state() == "blocked")
        self.assertEqual(self.settled(before, 2), before + 2)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class PageTest(FollowCase, PeopleCase):
    def setUp(self):
        super().setUp()
        for member in (self.alice, self.blake, self.cara):
            self.team(member, "share", answer="all")

    def opens(self, member, name, view):
        page = self.page(member, name)
        page.run("setView('%s')" % view)
        page.click('[id^="tab-t:"]')
        page.until('discCard("disc-%s")' % self.card)
        return page

    def looks_elsewhere(self, page, member):
        """This page shows another discussion, since a message that stands on the screen is seen."""
        other = next((card for card, row in self.rows(member).items() if card != self.card), None) or self.opened(self.alice, "Prices", "Net or gross?")
        page.until('discCard("disc-%s")' % other)
        page.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (other, other))
        page.until('document.querySelector("#tab-talk-disc-%s")' % other)

    def discussion(self, page):
        page.click('[data-stream="disc-%s"].splitrow, #head-disc-%s' % (self.card, self.card))
        page.until('document.querySelector("#tab-talk-disc-%s")' % self.card)

    def test_named_with_the_button_it_stands_in_the_inbox_and_goes_when_it_was_seen(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                a, b = self.opens(self.alice, "alice", view), self.opens(self.blake, "blake", view)
                self.looks_elsewhere(b, self.blake)
                self.discussion(a)
                a.until('document.querySelector("#followers-disc-%s")' % self.card)
                self.assertTrue(a.run('return document.querySelector("#notify-disc-%s").textContent' % self.card).startswith("Type @ to notify somebody, or @everyone. "))
                a.click("#ask-disc-" + self.card)
                a.type("Which one?")
                a.click("#atbtn-ask-disc-" + self.card)
                a.until('document.querySelector("#atlist")')
                self.assertEqual(a.run('return [...document.querySelectorAll("#atlist button")].map(e => e.textContent)'), ["Blake", "Cara", "everyone all 3 on the team"])
                a.press("Blake")
                self.assertEqual(a.run('return document.querySelector("#ask-disc-%s").value' % self.card), "Which one? @Blake ")
                a.press("Post to the team")
                b.until('document.querySelector(".namedrow")')
                self.assertRegex(b.run('return [...document.querySelectorAll(".namedrow")].map(e => e.innerText).join("|")').replace("\n", " "), r"^Alice named you in “Which look for the web shop\?” ?.* Which one\? @Blake Open Mark as done$")
                self.assertEqual(b.run('return [document.querySelector("#band-inbox .bandcount").textContent, document.querySelector(\'[id^="tab-t:"] .n\').textContent]'), ["1", "1"])
                line = b.run('return discCard("disc-%s").disc.named[0]' % self.card)
                b.click("#namedopen-%s-%s" % (self.card, line))
                b.until('document.querySelector("#line-disc-%s-%s.jumpmark")' % (self.card, line))
                b.until('!document.querySelector(".namedrow")')
                for page in (a, b):
                    page.browser.send("Page.navigate", page.page, url="about:blank")

    def test_everyone_names_all_the_others_and_mark_as_done_takes_the_line_away(self):
        a, b, c = self.opens(self.alice, "alice", "stacked"), self.opens(self.blake, "blake", "stacked"), self.opens(self.cara, "cara", "split")
        self.looks_elsewhere(c, self.cara)
        self.discussion(a)
        a.click("#ask-disc-" + self.card)
        a.type("Lunch? @everyone")
        self.assertEqual(a.run('return document.querySelector("#names-ask-disc-%s").textContent' % self.card), "")
        a.press("Post to the team")
        self.until(lambda: self.ask_board(self.alice, "read", card=self.card)["lines"][-1]["names"] == ["blake", "cara"])
        for page in (b, c):
            page.until('document.querySelector(".namedrow")')
            page.press("Mark as done")
            page.until('!document.querySelector(".namedrow") && !document.querySelector(\'[id^="tab-t:"] .n\')')
        self.assertEqual(self.rows(self.blake)[self.card]["named"], [])

    def test_somebody_of_that_name_is_meant_and_nobody_else(self):
        a = self.opens(self.alice, "alice", "stacked")
        self.assertEqual(a.run("""const out = [namedIn("@everyone!").length, namedIn("a@everyone.example"), strangers("@everyone @Everyones")];
team.members.push({ id: "e", name: "Everyone" }); out.push(namedIn("@everyone")); return out;"""), [2, [], ["Everyones"], ["e"]])

    def test_the_first_message_of_a_new_one_has_the_button_too(self):
        a = self.opens(self.alice, "alice", "stacked")
        a.click("#newDiscLink")
        a.click("#discTitle")
        a.type("Prices")
        a.click("#atbtn-discText")
        a.press("Cara")
        self.assertEqual(a.run('return [document.getElementById("discText").value, document.getElementById("discNotify").innerText.replace("\\n", " ")]'), ["@Cara ", "@ Type @ to notify somebody, or @everyone."])
        a.type("net or gross?")
        a.click("#discPost")
        self.until(lambda: any(row["title"] == "Prices" and row["namedLines"] for row in self.rows(self.cara).values()))


if __name__ == "__main__":
    unittest.main()
