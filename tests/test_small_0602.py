"""Tests of 0.60.2: Public or Private for each board when one joins a team, the arrow for Forward beside Back, and the pencil from the first letter on.
The board's store with a stand-in for the team's server, real boards with a real one, and the page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_small_0602.py
With RIVER_BOARD_PICTURES set to a folder, the last test puts pictures there.
"""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from disc_people import Person
from test_board import CHROME
from test_layout_0380 import card
from test_navigation_0600 import WIDTHS, Still, WaysCase
from test_page_0430 import item
from test_private_boards_0600 import BY_BOARD, NONE, OWN, BoardsCase
from test_private_boards_team_0600 import PrivateCase

import board_server
from board_cards import Refused


class AnswerTest(BoardsCase):
    """The answer to the question of a join, with the boards that become private."""

    def setUp(self):
        super().setUp()
        for no, title, more in ((1, "One", {"area": "Hiring"}), (2, "Two", {"area": "Web shop"}), (3, "Three", {"owner": "ops"}), (4, "Four", {"area": "Hiring", "private": True}), (5, "Five", {"area": "Hiring", "private": False})):
            self.presses("w%d" % no, "set", no=no, title=title, **more)
        self.asks_again()

    def share(self, answer, private=(), seen=None, **more):
        """The answer as the page sends it: `seen` is where the cards stand now, unless the test says otherwise."""
        self.link.share(dict({"answer": answer, "private": list(private), "seen": self.seen() if seen is None else seen}, **more))

    def seen(self):
        boards = {"Hiring": {"area": "h"}, "Web shop": {"area": "w"}, "Servers": {"area": "s"}}
        cards = {card_id: doc["data"] for card_id, doc in self.store.docs["streams"].items()}
        return [dict(boards.get(card.get("area")) or {"session": card.get("owner", "")}, cards=[card_id]) for card_id, card in cards.items()]

    def asks_again(self, ask="join", **state):
        self.link.update_state(sharing=None, ask=ask, joining=True, **state)

    def test_the_cards_of_a_private_board_stay_and_the_others_go(self):
        self.assertEqual(self.on_team(), [])
        self.share("all", [{"area": "h"}])
        self.assertEqual(self.tick_of("w1", "w2", "w3", "w4", "w5"), [BY_BOARD, NONE, NONE, OWN, BY_BOARD])
        self.assertEqual((self.on_team(), self.store.private_boards["areas"]), (["w2", "w3"], {"h": ["Hiring"]}))
        self.write("w6", "set", no=6, title="Six", area="Hiring")
        self.again()
        self.write("w7", "set", no=7, title="Seven", area="Hiring")
        self.assertEqual(self.on_team(), ["w2", "w3"])

    def test_every_answer_with_every_kind_of_board(self):
        for answer, seen in (("all", ["w1", "w2", "w5"]), ("new-only", []), ("choose", ["w2"])):
            with self.subTest(answer):
                self.share(answer, [{"session": "ops"}], cards=["w2", "w3"])
                self.assertEqual((self.on_team(), self.tick_of("w3")), (seen, BY_BOARD))
                self.setUp()

    def test_the_boards_tick_and_not_the_persons_stands_on_a_card_after_new_only(self):
        self.share("new-only", [{"area": "h"}])
        self.assertEqual(self.tick_of("w1", "w2", "w4"), [BY_BOARD, OWN, OWN])

    def test_a_board_private_from_before_stays_private_unsaid(self):
        self.close(area="h")
        self.link.share({"answer": "all"})
        self.assertEqual((self.on_team(), self.tick_of("w1")), (["w2", "w3"], BY_BOARD))

    def test_a_private_team(self):
        self.asks_again("ticked", visibility="private")
        self.presses("w2", private=False)
        self.share("all", [{"area": "h"}])
        self.assertEqual((self.on_team(), self.tick_of("w5")), (["w2"], BY_BOARD))

    def test_a_break_at_any_place_shares_nothing(self):
        answer = {"answer": "all", "private": [{"area": "h"}], "seen": self.seen()}
        persist = board_server.Store.persist

        def breaks(store, collection, doc_id, doc):
            if doc_id == "w5":
                raise OSError("the disk is full")
            persist(store, collection, doc_id, doc)
        with mock.patch.object(board_server.Store, "persist", breaks), self.assertRaises(Refused):
            self.link.share(answer)
        self.assertEqual((self.on_team(), self.tick_of("w1"), self.store.private_boards["areas"]), ([], NONE, {}))
        # The boards are private, and the answer is not written: the question is asked again, with Hiring private.
        with mock.patch.object(self.link, "update_state", side_effect=OSError("stopped")), self.assertRaises(OSError):
            self.link.share(answer)
        self.assertEqual(self.on_team(), [])
        self.again()
        self.assertEqual((self.on_team(), self.link.sharing_info()["sharing"], self.tick_of("w1")), ([], "asking", BY_BOARD))
        self.link.share({"answer": "all"})
        self.assertEqual(self.on_team(), ["w2", "w3"])

    def test_a_stop_between_the_setting_and_the_cards(self):
        """The file is written before the cards. The next start ticks them."""
        class Stopped(BaseException):
            pass
        with mock.patch.object(board_server.Store, "persist", side_effect=Stopped), self.assertRaises(Stopped):
            self.share("all", [{"area": "h"}])
        self.again()
        self.assertEqual((self.on_team(), self.link.sharing_info()["sharing"]), ([], "asking"))
        self.link.share({"answer": "all"})
        self.assertEqual((self.on_team(), self.tick_of("w1", "w5")), (["w2", "w3"], [BY_BOARD, BY_BOARD]))

    def test_what_makes_no_sense_is_refused_and_leaves_the_question_open(self):
        for wrong in ({"private": [{}]}, {"private": ["h"]}, {"private": "h"}, {"seen": "h"}, {"seen": [{"area": "h"}]}):
            with self.subTest(wrong), self.assertRaises(Refused):
                self.link.share(dict({"answer": "all", "private": [{"area": "h"}], "seen": self.seen()}, **wrong))
        with self.assertRaises(Refused):
            self.link.share({"answer": "all", "private": [{"area": "h"}]})  # without what the person saw
        self.assertEqual((self.on_team(), self.link.sharing_info()["sharing"], self.tick_of("w1")), ([], "asking", NONE))

    CAME, MADE = "It came from another board while you chose what your team sees. It stays private.", "It was made while you chose what your team sees. It stays private."

    def test_a_card_that_moved_or_was_made_since_stays_private_and_says_why(self):
        for answer in ("all", "choose"):
            with self.subTest(answer):
                seen = self.seen()
                self.presses("w1", area="Web shop")                             # from the board chosen as Private
                self.write("w2", area=None, owner="ops")                       # from one public board to another
                self.write("w6", "set", no=6, title="Six", area="Web shop")
                self.share(answer, [{"area": "h"}], seen=seen, cards=["w1", "w2", "w3", "w6"])
                self.assertEqual((self.on_team(), self.tick_of("w1", "w2", "w6")), (["w3"], [OWN, OWN, OWN]))
                self.assertEqual([self.said(one) for one in ("w1", "w2", "w3", "w6")], [[self.CAME], [self.CAME], [], [self.MADE]])
                self.setUp()

    def test_a_board_that_was_removed_since(self):
        seen = self.seen()
        self.areas(("w", "Web shop", "home"), ("s", "Servers", "ops"))
        self.share("all", [{"area": "h"}], seen=seen)
        self.assertEqual((self.on_team(), self.tick_of("w1", "w5"), self.said("w1"), self.said("w4")), (["w2", "w3"], [OWN, OWN], [self.CAME], []))

    def test_a_session_that_is_not_there(self):
        seen = [{"session": "nobody", "cards": ["w1"]}, {"area": "w", "cards": ["w2"]}]
        self.share("all", [{"session": "nobody"}], seen=seen)
        self.assertEqual(self.on_team(), ["w2"])

    def test_a_card_that_was_public_becomes_private_with_new_only_and_when_it_is_not_ticked(self):
        for ask, visibility in (("restore", "public"), ("restore", "private"), ("public", "public"), ("join", "public"), ("ticked", "private")):
            for answer, seen in (("new-only", []), ("choose", ["w2"])):
                with self.subTest(ask=ask, visibility=visibility, answer=answer):
                    self.presses("w2", private=False)
                    self.link.update_state(sharing=None, ask=ask, joining=ask in ("join", "ticked"), visibility=visibility)
                    self.share(answer, cards=["w2"])
                    self.assertEqual((self.on_team(), self.tick_of("w5")), (seen, OWN))
                    self.setUp()


class JoinTest(PrivateCase):
    """Cara joins with three boards. A stand-in in front of the team's server keeps every byte."""

    def setUp(self):
        super().setUp()
        self.cara = self.joined("Cara")
        self.own = {name: self.page("/api/areas", member=self.cara, action="add", name=name, session="home")["areas"][-1]["id"] for name in ("Salaries", "Photos")}
        for no, title, more in ((1, "Quince", {"area": "Salaries"}), (2, "Walnut", {"area": "Photos"}), (3, "Lemon", {})):
            self.write(self.cara, "streams", "c%d" % no, no=no, title=title, state="idle", **more)

    def stood(self):
        return [{"area": self.own["Salaries"], "cards": ["c1"]}, {"area": self.own["Photos"], "cards": ["c2"]}, {"session": "", "cards": ["c3"]}]

    def test_nothing_goes_before_the_answer_and_nothing_of_the_private_board_after_it(self):
        self.assertEqual(self.cara.call("GET", "/api/team")[1]["link"]["sharing"], "asking")
        self.restarted(self.cara)
        self.until(lambda: self.cara.team_state() == "connected")
        self.assertEqual([word for word in ("Quince", "Walnut", "Lemon", "Salaries") if self.wire.has(word)], [])
        self.page("/api/team/share", member=self.cara, answer="all", private=[{"area": self.own["Salaries"]}], seen=self.stood())
        self.until(lambda: self.on_server("Walnut") and self.on_server("Lemon"), 20)
        self.write(self.cara, "streams", "c4", no=4, title="Medlar", area="Salaries", state="idle")
        self.write(self.cara, "streams", "c5", no=5, title="Cherry", area="Photos", state="idle")
        self.until(lambda: self.on_server("Cherry"), 20)
        self.assertEqual([word for word in ("Quince", "Medlar", "Salaries") if self.wire.has(word)], [])

    def test_a_way_to_the_team_that_is_cut_in_between(self):
        self.wire.cuts()
        self.page("/api/team/share", member=self.cara, answer="all", private=[{"area": self.own["Salaries"]}], seen=self.stood())
        self.restarted(self.cara)
        self.assertEqual([self.cara.card(one).get("privateBy") for one in ("c1", "c2")], ["board", None])
        self.wire.cut.clear()
        self.until(lambda: self.on_server("Walnut"), 60)
        self.assertEqual([word for word in ("Quince", "Salaries") if self.wire.has(word)], [])

    def test_only_a_press_on_the_page_makes_a_board_private(self):
        place = [{"area": self.own["Salaries"]}]
        self.page("/api/team/share", 403, origin=False, member=self.cara, answer="new-only", private=place, seen=self.stood())
        self.page("/api/team/share", 403, member=self.cara, answer="new-only", private=place, seen=self.stood(), page=False)
        self.assertEqual(self.cara.call("GET", "/api/team")[1]["link"]["sharing"], "asking")

    @unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
    @unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
    def test_a_session_moves_a_card_away_from_a_board_chosen_as_private(self):
        page = Person(self, self.cara, "Cara")
        page.click('[id^="tab-t:"]')
        page.click('[id="pickPrivate-a:%s"]' % self.own["Salaries"])
        self.assertEqual(self.cara.cli("update", "streams", "c1", "--data", json.dumps({"area": "Photos"})).returncode, 0)
        page.until('document.getElementById("consentStays") && document.getElementById("consentStays").textContent === "1 card that came from a private board stays private."')
        page.click("#consent-all")
        self.until(lambda: self.on_server("Walnut") and self.on_server("Lemon"), 20)
        self.assertEqual((self.cara.card("c1")["area"], self.cara.card("c1")["private"]), ("Photos", True))
        self.assertEqual([word for word in ("Quince", "Salaries") if self.wire.has(word)], [])

    @unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
    @unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
    def test_the_press_on_the_page(self):
        page = Person(self, self.cara, "Cara")
        page.click('[id^="tab-t:"]')
        page.click('[id="pickPrivate-a:%s"]' % self.own["Salaries"])
        self.assertEqual((self.cara.card("c1").get("private"), self.wire.has("Walnut")), (None, False))
        page.click("#consent-all")
        page.until('!document.getElementById("teamConsent") && [...document.querySelectorAll("#boardTabs .tablock")].map(lock => lock.closest(".tab").textContent).join() === "Salaries"')
        self.until(lambda: self.on_server("Walnut") and self.on_server("Lemon"), 20)
        self.assertEqual([word for word in ("Quince", "Salaries") if self.wire.has(word)], [])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class QuestionTest(WaysCase):
    ROWS = """const box = document.getElementById("teamConsent"); return [...box.querySelectorAll(".boardpicks .pickname")].map(name => [name.textContent, name.nextSibling.textContent, [...name.nextSibling.nextSibling.children].filter(b => b.getAttribute("aria-pressed") === "true").map(b => b.textContent).join()]);"""
    CHOICES = 'return [...document.querySelectorAll("#teamConsent .choice button")].map(b => b.textContent);'
    SENT = 'return calls.filter(c => c[0] === "share").map(c => { const { seen, ...rest } = c[1]; return rest; });'
    SEEN = 'return calls.filter(c => c[0] === "share").map(c => Object.fromEntries(c[1].seen.map(one => ["area" in one ? "a:" + one.area : "s:" + one.session, one.cards])));'

    def asked(self, boards=(), ask="join", private=(), streams=None, **link):
        """The page with the home session's own board and these, a card on each and two on the home board."""
        streams = streams or [card("w1", 1, "idle"), card("w2", 2, "running")] + [card("b%d" % n, n + 3, "idle", area=name) for n, name in enumerate(boards)]
        fixture = self.board(streams, meta=[{"id": "areas", "areas": [{"id": "b%d" % n, "name": name, "session": "home"} for n, name in enumerate(boards)]}])
        fixture["team"]["link"].update(dict({"sharing": "asking", "ask": ask, "cards": len(streams), "ticked": sum(one.get("private") is False for one in streams)}, **link))
        fixture["listening"]["privateBoards"] = {"areas": ["b%d" % boards.index(name) for name in private], "sessions": [], "names": [name.lower() for name in private]}
        page = Still(self, fixture, height=900)
        page.run('window.board.team.share = async (body) => { calls.push(["share", JSON.parse(JSON.stringify(body))]); return {}; }; document.querySelector(\'[id^="tab-t:"]\').click();')
        page.until('document.getElementById("teamConsent")')
        return page

    def test_one_board_is_one_row(self):
        page = self.asked()
        self.assertEqual(page.run(self.ROWS), [["home", "2 cards", "Public"]])
        self.assertEqual(page.run(self.CHOICES), ["Share new cards only", "Share all my cards", "Choose..."])
        page.click('[id="pickPrivate-s:"]')
        self.assertEqual((page.run(self.ROWS), page.run(self.CHOICES)), ([["home", "2 cards", "Private"]], ["Share nothing"]))
        page.press("Share nothing")
        self.assertEqual(page.run(self.SENT), [{"answer": "new-only", "private": [{"session": "home"}]}])

    def test_three_boards_and_the_cards_to_choose_from(self):
        page = self.asked(["Hiring", "Web shop"])
        self.assertTrue(page.run('return document.getElementById("teamConsent").textContent.includes("Public: your team sees the cards. Private: only you.");'))
        page.press("Choose...")
        self.assertEqual(page.run('return document.querySelectorAll("#teamConsent input").length;'), 4)
        page.run('document.querySelectorAll("#teamConsent input").forEach(box => box.click());')
        page.click('[id="pickPrivate-a:b0"]')
        self.assertEqual(page.run("return document.activeElement.id;"), "pickPrivate-a:b0")  # the keyboard stays there
        self.assertEqual(page.run('return [...document.querySelectorAll("#teamConsent label")].map(l => l.textContent.trim());'), ["W1 Card w1", "W2 Card w2", "W4 Card b1"])
        self.assertEqual((page.run(self.SENT), page.run("return reloadWaitsFor();") != ""), ([], True))  # a press on a row sends nothing
        page.press("Share the ticked cards")
        self.assertEqual(page.run(self.SENT), [{"answer": "choose", "cards": ["w1", "w2", "b1"], "private": [{"area": "b0"}]}])

    def test_twelve_boards_fit_one_screen(self):
        names = ["Board %d" % n for n in range(1, 11)] + ["The board with a rather long name of 40 c"[:40]]
        for width in (1280, 400):
            page = self.asked(names)
            page.size(width, 900)
            page.wait(100)
            self.assertEqual(len(page.run(self.ROWS)), 12)
            self.assertTrue(page.run("return document.documentElement.scrollWidth <= innerWidth;"), width)
            box = page.run('const r = document.getElementById("teamConsent").getBoundingClientRect(); return [r.height, Math.max(...[...document.querySelectorAll("#teamConsent *")].map(e => e.getBoundingClientRect().right)) <= r.right];')
            self.assertTrue(box[0] < 900 and box[1], (width, box))

    def test_a_board_private_from_before_stays_private_there(self):
        page = self.asked(["Hiring", "Web shop"], private=["Hiring"])
        self.assertEqual(page.run(self.ROWS), [["home", "2 cards", "Public"], ["Hiring", "1 card", "Private"], ["Web shop", "1 card", "Public"]])
        self.assertTrue(page.run('return document.getElementById("pickPublic-a:b0").disabled;'))
        page.press("Share all my cards")
        self.assertEqual(page.run(self.SENT), [{"answer": "all"}])

    def test_a_private_team_starts_with_private_boards(self):
        streams = [card("w1", 1, "idle", private=False), card("w2", 2, "idle"), card("b0", 3, "idle", area="Hiring", private=False)]
        page = self.asked(["Hiring"], ask="ticked", streams=streams, visibility="private")
        self.assertTrue(page.run('return document.getElementById("teamConsent").textContent.startsWith("Your team sees only the cards you make public. 2 cards are public from before you joined. Nothing is shared until you answer.");'))
        self.assertEqual((page.run(self.ROWS), page.run(self.CHOICES)), ([["home", "2 cards, 1 public", "Private"], ["Hiring", "1 card, 1 public", "Private"]], ["Share nothing"]))
        page.click('[id="pickPublic-a:b0"]')
        self.assertEqual(page.run(self.CHOICES), ["Share none of them", "Share it", "Choose..."])
        page.press("Share it")
        self.assertEqual(page.run(self.SENT), [{"answer": "all", "private": [{"session": "home"}]}])

    def test_a_restore_and_a_team_made_public_keep_the_boards_as_they_are(self):
        for ask, says in (("restore", "This board was restored from a snapshot"), ("public", "The admin made the team's cards public by default.")):
            for visibility in ("public", "private")[:1 + (ask == "restore")]:
                with self.subTest(ask=ask, visibility=visibility):
                    page = self.asked(["Hiring", "Web shop"], ask=ask, private=["Hiring"], visibility=visibility)
                    self.assertTrue(page.run('return document.getElementById("teamConsent").textContent;').startswith(says))
                    self.assertEqual([row[2] for row in page.run(self.ROWS)], ["Public", "Private", "Public"])
                    self.assertEqual(page.run('return document.getElementById("teamConsent").textContent.includes("Public: your team sees the cards you make public.");'), visibility == "private")

    STAYS = 'const line = document.getElementById("consentStays"); return line && line.textContent;'

    def test_the_cards_of_a_board_that_was_removed_stay_private(self):
        page = self.asked(["Hiring", "Web shop"])
        page.click('[id="pickPrivate-a:b0"]')
        gone = 'state.meta.find(m => m.id === "areas").areas.shift(); delete state.streams.find(s => s.id === "b0").area; render();'
        page.run(gone)
        self.assertEqual((page.run(self.ROWS), page.run(self.STAYS)), ([["home", "3 cards", "Public"], ["Web shop", "1 card", "Public"]], "1 card that came from a private board stays private."))
        page.press("Choose...")
        self.assertEqual(page.run('return document.querySelectorAll("#teamConsent input").length;'), 3)
        page.click("#consent-all")
        self.assertEqual((page.run(self.SENT), page.run(self.SEEN)), ([{"answer": "all"}], [{"s:": ["w1", "w2"], "a:b0": ["b0"], "a:b1": ["b1"]}]))
        # On a private team a board starts as Private: nobody pressed it, and its cards stay back as well.
        streams = [card("w1", 1, "idle", private=False), card("b0", 3, "idle", area="Hiring", private=False)]
        page = self.asked(["Hiring"], ask="ticked", streams=streams, visibility="private")
        page.click('[id="pickPublic-s:"]')
        page.run(gone)
        self.assertEqual((page.run(self.ROWS), page.run(self.CHOICES), page.run(self.STAYS)), ([["home", "2 cards, 1 public", "Public"]], ["Share none of them", "Share it", "Choose..."], "1 card that came from a private board stays private."))
        page.press("Share it")
        self.assertEqual(page.run(self.SEEN), [{"s:": ["w1"], "a:b0": ["b0"]}])

    def test_a_board_made_public_again_in_the_question_frees_its_cards(self):
        page = self.asked(["Hiring", "Web shop"])
        page.click('[id="pickPrivate-a:b0"]')
        page.run('state.streams.find(s => s.id === "b0").area = "Web shop"; render();')
        self.assertIsNotNone(page.run(self.STAYS))
        page.click('[id="pickPublic-a:b0"]')
        self.assertIsNone(page.run(self.STAYS))
        page.press("Share all my cards")
        self.assertEqual(page.run(self.SEEN), [{"s:": ["w1", "w2"], "a:b1": ["b0", "b1"]}])

    def test_the_words_of_a_private_team_after_a_restore(self):
        streams = [card("w1", 1, "idle", private=False), card("w2", 2, "idle")]
        page = self.asked(ask="restore", streams=streams, visibility="private")
        self.assertEqual((page.run(self.ROWS), page.run(self.CHOICES)), ([["home", "2 cards, 1 public", "Public"]], ["Share none of them", "Share it", "Choose..."]))

    def test_an_archived_card_that_is_public_is_counted_alike_everywhere(self):
        streams = [card("w1", 1, "idle", private=False), card("w2", 2, "done", archived=True, private=False)]
        page = self.asked(ask="ticked", streams=streams, visibility="private")
        page.click('[id="pickPublic-s:"]')
        self.assertEqual((page.run(self.ROWS), page.run(self.CHOICES)[1]), ([["home", "2 cards, 2 public", "Public"]], "Share all 2"))
        page.press("Choose...")
        self.assertEqual(page.run('return [...document.querySelectorAll("#teamConsent label")].map(l => l.textContent.trim());'), ["W1 Card w1", "W2 Card w2 (archived)"])

    def test_a_home_session_without_a_name_cannot_make_its_board_private(self):
        page = self.asked(ask="ticked", streams=[card("w1", 1, "idle", private=False)], visibility="private")
        page.run('listening.home = ""; listening.sessions = []; render();')
        self.assertEqual((page.run(self.ROWS)[0][1:], page.run('return document.getElementById("pickPrivate-s:").disabled;')), (["1 card, 1 public", "Public"], True))
        page.press("Share none of them")
        self.assertEqual((page.run(self.SENT), page.run(self.SEEN)), ([{"answer": "new-only"}], [{"s:": ["w1"]}]))

    def test_the_line_under_public_and_private(self):
        page = self.asked(["Hiring"])
        page.run('window.board.whoSees = {}; render();')
        words = lambda visibility, sharing: page.run("Object.assign(team.link, { visibility: '%s', sharing: '%s' }); return [visibilityWords(false), visibilityWords(true)];" % (visibility, sharing))
        waits = " Nothing is shared before you answer the question on the team's tab."
        public, private, only = "Your team sees the cards. You can make single cards private.", "Your team sees only the cards you make public.", "Only you see the cards."
        self.assertEqual([words("public", "on"), words("private", "on"), words("public", "asking"), words("private", "asking")], [[public, only], [private, only], [public + waits, only], [private + waits, only]])
        # In the form for a new board, and in a board's panel.
        page.run('Object.assign(team.link, { visibility: "private", sharing: "on" }); render();')
        page.click("#newStream")
        page.click("#addArea")
        self.assertEqual(page.run('return document.getElementById("areaSeesWords").textContent;'), private)
        page.run('const pick = document.getElementById("areaSees"); pick.value = "me"; pick.dispatchEvent(new Event("change"));')
        self.assertEqual(page.run('return document.getElementById("areaSeesWords").textContent;'), only)
        page.key("Escape")
        page.click('[id="tab-a:b0"]')
        page.click('[id="info-a:b0"]')
        page.until('document.getElementById("placeSees").textContent.endsWith("' + private + '")')


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class ForwardTest(WaysCase):
    ARROWS = """return ["stepBack", "stepForward"].map(id => { const b = document.getElementById(id); return b.hidden || !b.getClientRects().length ? "none" : b.disabled ? "grey" : "on"; });"""

    def app(self, page):
        page.run("Object.defineProperty(asApp, 'matches', { value: true }); drawSteps();")

    def test_back_forward_and_a_new_step(self):
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.cards(), width=width)
                page.view(view)
                if view == "split":
                    page.press_card("w4")
                start = page.open_cards()
                self.app(page)
                at_first = page.run(self.ARROWS)
                self.assertEqual(at_first[1], "none" if at_first[0] == "none" else "grey")
                page.press_card("w2")
                there = page.open_cards()
                self.assertEqual(page.run(self.ARROWS), ["on", "grey"])
                page.click("#stepBack")
                page.wait(300)
                self.assertEqual((page.open_cards(), page.run(self.ARROWS)[1]), (start, "on"))
                self.assertTrue(page.run("return document.documentElement.scrollWidth <= innerWidth;"))
                page.click("#stepForward")
                page.wait(300)
                self.assertEqual((page.open_cards(), page.run(self.ARROWS)), (there, ["on", "grey"]))
                # A new step after Back: what was ahead is gone.
                page.click("#stepBack")
                page.wait(300)
                page.press_card("w3")
                self.assertEqual(page.run(self.ARROWS), ["on", "grey"])

    def test_the_way_ahead_is_there_after_a_reload(self):
        page = Still(self, self.cards())
        page.press_card("w3")
        page.press_card("w4")
        page.back()
        page.again()
        self.app(page)
        self.assertEqual((page.open_cards(), page.run(self.ARROWS)), (["w3"], ["on", "on"]))
        page.click("#stepForward")
        page.wait(400)
        self.assertEqual((sorted(page.open_cards()), page.run(self.ARROWS)), (["w3", "w4"], ["on", "grey"]))

    def test_a_card_deleted_since_is_no_way_ahead(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                page = Still(self, self.cards())
                page.view(view)
                page.press_card("w3")
                page.press_card("w4")
                if view == "stacked":
                    page.press_card("w3")  # closed, so that w4 alone is open there
                    page.press_card("w1")
                page.back(-1)
                self.app(page)
                self.assertEqual(page.run(self.ARROWS)[1], "on")
                gone = "w1" if view == "stacked" else "w4"
                page.run('state.streams = state.streams.filter(s => s.id !== "%s"); render(); drawSteps();' % gone)
                before = page.open_cards()
                self.assertEqual((page.run(self.ARROWS)[1] in ("grey", "none"), page.open_cards()), (True, before))
                page.run("history.forward(); await new Promise(done => setTimeout(done, 300));")  # the browser's own key
                self.assertEqual(page.open_cards(), before)

    def test_a_tab_of_the_browser_has_no_arrows(self):
        page = Still(self, self.cards())
        page.press_card("w3")
        page.back()
        self.assertEqual(page.run(self.ARROWS), ["none", "none"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class PencilAtOnceTest(WaysCase):
    WHERE = """return [...document.querySelectorAll(".wordspen")].filter(p => p.getClientRects().length).map(p => (p.closest(".splitrow") ? "row " : "head ") + p.closest("[data-stream]").dataset.stream).sort();"""

    def test_from_the_first_letter_until_the_box_is_empty(self):
        for view, width in WIDTHS:
            with self.subTest(view=view, width=width):
                page = Still(self, self.cards(), width=width)
                page.view(view)
                both = lambda name: ["head " + name] + (["row " + name] if view == "split" else [])
                page.press_card("w4")
                page.click("#ask-w4")
                page.type("H")
                self.assertEqual(page.run(self.WHERE), both("w4"))
                # 180 letters without a pause between them: no drawing of the page, and the same box with the cursor at its end.
                rest = "ello, this is typed at speed. " * 6
                typed = page.run("""let drawn = 0; const was = render, box = document.getElementById("ask-w4"); render = () => { drawn++; was(); };
for (const letter of %s) document.execCommand("insertText", false, letter);
render = was; return [box === document.activeElement, box.value, box.selectionStart === box.value.length, drawn];""" % json.dumps(rest))
                self.assertEqual((typed, page.run(self.WHERE)), ([True, "H" + rest, True, 0], both("w4")))
                page.run("render();")
                self.assertEqual(page.run(self.WHERE), both("w4"))
                page.run('const now = document.getElementById("ask-w4"); now.select();')
                page.key("Backspace")
                self.assertEqual((page.run('return document.getElementById("ask-w4").value;'), page.run(self.WHERE)), ("", []))

    def test_a_press_on_an_option_and_the_send(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                page = Still(self, self.board([card("w1", 1, "you"), card("w2", 2, "idle")], [item("q1", "w1", kind="decision", options=["Left", "Right"])]))
                page.view(view)
                if view == "stacked" or page.open_cards() != ["w1"]:
                    page.press_card("w1")
                both = ["head w1"] + (["row w1"] if view == "split" else [])
                page.press("Left")
                self.assertEqual(page.run(self.WHERE), both)
                page.press("Left")
                self.assertEqual(page.run(self.WHERE), [])
                page.press("Right")
                page.click("#reply-q1")
                page.type("Because")
                self.assertEqual(page.run(self.WHERE), both)
                page.press("Send to Claude")
                page.until('document.querySelectorAll(".wordspen").length === 0')

    def test_the_title_and_a_letter_in_another_box(self):
        page = Still(self, self.cards())
        page.press_card("w4")
        page.run('renaming.w4 = "Card w4"; render(); document.getElementById("rename-w4").focus();')
        self.assertEqual(page.run(self.WHERE), [])
        page.type("!")
        self.assertEqual(page.run(self.WHERE), ["head w4"])
        self.assertEqual(page.run("return document.activeElement.id;"), "rename-w4")

    @unittest.skipUnless(os.environ.get("RIVER_BOARD_PICTURES"), "makes pictures")
    def test_pictures(self):
        folder = Path(os.environ["RIVER_BOARD_PICTURES"])
        asked = lambda *args, **more: QuestionTest.asked(self, *args, **more)
        pages = {"join3": asked(["Hiring", "Web shop"]), "join12": asked(["Board %d" % n for n in range(1, 11)] + ["A board with a rather long name"], private=["Board 2"]),
                 "jointicked": asked(["Hiring"], ask="ticked", visibility="private", streams=[card("w1", 1, "idle", private=False), card("b0", 3, "idle", area="Hiring", private=False)])}
        pages["join3"].click('[id="pickPrivate-a:b0"]')
        pages["jointicked"].click('[id="pickPublic-a:b0"]')
        header = pages["header"] = Still(self, self.cards())
        header.run("Object.defineProperty(asApp, 'matches', { value: true });")
        header.press_card("w3")
        header.press_card("w4")
        header.back()
        header.press_card("w4")
        header.click("#ask-w4")
        header.type("Not sent")
        pages["pencilsplit"] = Still(self, self.cards())
        pages["pencilsplit"].view("split")
        pages["pencilsplit"].press_card("w4")
        pages["pencilsplit"].click("#ask-w4")
        pages["pencilsplit"].type("Not sent")
        for name, page in pages.items():
            for look in ("light", "dark"):
                page.dark(look == "dark")
                for width in (1280, 400):
                    page.size(width, 900)
                    page.run("window.scrollTo(0, 0);")
                    page.picture(folder / ("small0602_%s_%d_%s.png" % (name, width, look)))


if __name__ == "__main__":
    unittest.main()
