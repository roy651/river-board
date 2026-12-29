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

    def asks_again(self, ask="join", **state):
        self.link.update_state(sharing=None, ask=ask, joining=True, **state)

    def test_the_cards_of_a_private_board_stay_and_the_others_go(self):
        self.assertEqual(self.on_team(), [])
        self.link.share({"answer": "all", "private": [{"area": "h"}]})
        self.assertEqual(self.tick_of("w1", "w2", "w3", "w4", "w5"), [BY_BOARD, NONE, NONE, OWN, BY_BOARD])
        self.assertEqual((self.on_team(), self.store.private_boards["areas"]), (["w2", "w3"], {"h": ["Hiring"]}))
        self.write("w6", "set", no=6, title="Six", area="Hiring")
        self.again()
        self.write("w7", "set", no=7, title="Seven", area="Hiring")
        self.assertEqual(self.on_team(), ["w2", "w3"])

    def test_every_answer_with_every_kind_of_board(self):
        for answer, seen in (("all", ["w1", "w2", "w5"]), ("new-only", []), ("choose", ["w2"])):
            with self.subTest(answer):
                self.link.share({"answer": answer, "cards": ["w2", "w3"], "private": [{"session": "ops"}]})
                self.assertEqual((self.on_team(), self.tick_of("w3")), (seen, BY_BOARD))
                self.setUp()

    def test_the_boards_tick_and_not_the_persons_stands_on_a_card_after_new_only(self):
        self.link.share({"answer": "new-only", "private": [{"area": "h"}]})
        self.assertEqual(self.tick_of("w1", "w2", "w4"), [BY_BOARD, OWN, OWN])

    def test_a_board_private_from_before_stays_private_unsaid(self):
        self.close(area="h")
        self.link.share({"answer": "all"})
        self.assertEqual((self.on_team(), self.tick_of("w1")), (["w2", "w3"], BY_BOARD))

    def test_a_private_team(self):
        self.asks_again("ticked", visibility="private")
        self.presses("w2", private=False)
        self.link.share({"answer": "all", "private": [{"area": "h"}]})
        self.assertEqual((self.on_team(), self.tick_of("w5")), (["w2"], BY_BOARD))

    def test_a_break_at_any_place_shares_nothing(self):
        answer = {"answer": "all", "private": [{"area": "h"}]}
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
            self.link.share({"answer": "all", "private": [{"area": "h"}]})
        self.again()
        self.assertEqual((self.on_team(), self.link.sharing_info()["sharing"]), ([], "asking"))
        self.link.share({"answer": "all"})
        self.assertEqual((self.on_team(), self.tick_of("w1", "w5")), (["w2", "w3"], [BY_BOARD, BY_BOARD]))

    def test_a_board_that_is_gone_refuses_the_whole_answer(self):
        for wrong in ([{"area": "h"}, {"area": "gone"}], [{}], ["h"], "h"):
            with self.subTest(wrong), self.assertRaises(Refused):
                self.link.share({"answer": "all", "private": wrong})
        self.assertEqual((self.on_team(), self.link.sharing_info()["sharing"], self.tick_of("w1")), ([], "asking", NONE))


class JoinTest(PrivateCase):
    """Cara joins with three boards. A stand-in in front of the team's server keeps every byte."""

    def setUp(self):
        super().setUp()
        self.cara = self.joined("Cara")
        self.own = {name: self.page("/api/areas", member=self.cara, action="add", name=name, session="home")["areas"][-1]["id"] for name in ("Salaries", "Photos")}
        for no, title, more in ((1, "Quince", {"area": "Salaries"}), (2, "Walnut", {"area": "Photos"}), (3, "Lemon", {})):
            self.write(self.cara, "streams", "c%d" % no, no=no, title=title, state="idle", **more)

    def test_nothing_goes_before_the_answer_and_nothing_of_the_private_board_after_it(self):
        self.assertEqual(self.cara.call("GET", "/api/team")[1]["link"]["sharing"], "asking")
        self.restarted(self.cara)
        self.until(lambda: self.cara.team_state() == "connected")
        self.assertEqual([word for word in ("Quince", "Walnut", "Lemon", "Salaries") if self.wire.has(word)], [])
        self.page("/api/team/share", member=self.cara, answer="all", private=[{"area": self.own["Salaries"]}])
        self.until(lambda: self.on_server("Walnut") and self.on_server("Lemon"), 20)
        self.write(self.cara, "streams", "c4", no=4, title="Medlar", area="Salaries", state="idle")
        self.write(self.cara, "streams", "c5", no=5, title="Cherry", area="Photos", state="idle")
        self.until(lambda: self.on_server("Cherry"), 20)
        self.assertEqual([word for word in ("Quince", "Medlar", "Salaries") if self.wire.has(word)], [])

    def test_a_way_to_the_team_that_is_cut_in_between(self):
        self.wire.cuts()
        self.page("/api/team/share", member=self.cara, answer="all", private=[{"area": self.own["Salaries"]}])
        self.restarted(self.cara)
        self.assertEqual([self.cara.card(one).get("privateBy") for one in ("c1", "c2")], ["board", None])
        self.wire.cut.clear()
        self.until(lambda: self.on_server("Walnut"), 60)
        self.assertEqual([word for word in ("Quince", "Salaries") if self.wire.has(word)], [])

    def test_only_a_press_on_the_page_makes_a_board_private(self):
        place = [{"area": self.own["Salaries"]}]
        self.page("/api/team/share", 403, origin=False, member=self.cara, answer="new-only", private=place)
        self.page("/api/team/share", 403, member=self.cara, answer="new-only", private=place, page=False)
        self.assertEqual(self.cara.call("GET", "/api/team")[1]["link"]["sharing"], "asking")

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
    SENT = 'return calls.filter(c => c[0] === "share").map(c => c[1]);'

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

    def test_a_board_that_goes_away_asks_for_a_new_look(self):
        page = self.asked(["Hiring", "Web shop"])
        page.click('[id="pickPrivate-a:b0"]')
        page.click('[id="pickPrivate-a:b1"]')
        page.run('state.meta.find(m => m.id === "areas").areas.shift(); delete state.streams.find(s => s.id === "b0").area; render();')
        self.assertEqual(page.run(self.ROWS), [["home", "3 cards", "Public"], ["Web shop", "1 card", "Public"]])
        self.assertEqual(page.run('return document.querySelector("#teamConsent .err").textContent;'), "Your boards have changed. Choose again.")
        page.click('[id="pickPrivate-a:b1"]')
        self.assertEqual(page.run('return document.querySelectorAll("#teamConsent .err").length;'), 0)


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
