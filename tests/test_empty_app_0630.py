"""Tests of the page that stayed empty in the installed app, loaded again after steps between cards, and of the sentence on a page that draws nothing (guard.js).
The page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_empty_app_0630.py
"""

import json
import os
import unittest
from types import SimpleNamespace

from disc_people import Person
from test_board import CHROME, wait_until
from test_navigation_0600 import Still, WaysCase
from test_page_key_0600 import LOADED, TITLE, KeyCase

AS_APP = "const real = window.matchMedia; window.matchMedia = (query) => query.includes('display-mode: standalone') ? { matches: true, addEventListener() {} } : real.call(window, query);"


class ReloadTest(WaysCase):
    def test_the_app_loaded_again_after_steps_between_cards(self):
        for view in ("stacked", "split"):
            with self.subTest(view):
                page = Still(self, self.cards(), width=1280)
                page.browser.send("Page.addScriptToEvaluateOnNewDocument", page.page, source=AS_APP)
                page.again()
                page.view(view)
                page.press_card("w1")
                page.press_card("w2")
                page.again()
                self.assertFalse(page.run("return document.getElementById('stepBack').hidden;"))
                page.click("#stepBack")
                page.until("(splitShown() ? chosenId === 'w1' : !expanded.w2)")
                self.assertIn("w1", page.open_cards())


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class GuardTest(KeyCase):
    """The sentence on a page that draws nothing. The server is a copy whose page stops, or never reads the board, while the window keeps a certain place."""

    def setUp(self):
        super().setUp()
        server = self.skill_copy("9.9.9")
        page = server.with_name("board.html")
        text, stops, waits = page.read_text(), 'const STEPS_KEPT = "board-steps"', "function start() {\n"
        self.assertEqual((text.count(stops), text.count(waits)), (1, 1))
        text = text.replace(stops, """if (sessionStorage.getItem("board-steps") === '"stop"') throw new Error('Stopped at "Refund for Blake" here');\n""" + stops)
        page.write_text(text.replace(waits, waits + """  if (sessionStorage.getItem("board-steps") === '"wait"') return;\n"""))
        self.board(server)
        self.file = self.project / ".claude" / "board" / "not_drawn.jsonl"
        self.member = SimpleNamespace(info=self.info)

    def page(self):
        page = Person.__new__(Person)
        page.go = lambda: page.browser.send("Page.navigate", page.page, url=self.home)
        page.__init__(self, self.member, "The person")
        page.until(LOADED)
        return page

    def breaks(self, page, how):
        page.run("sessionStorage.setItem('board-drafts', '{\"typed\":{}}'); window.addEventListener('pagehide', () => sessionStorage.setItem('board-steps', '\"%s\"'));" % how)
        page.browser.send("Page.reload", page.page)
        page.until("document.getElementById('notDrawn')", 40)
        self.assertTrue(wait_until(self.file.exists, 5))
        return json.loads(self.file.read_text().splitlines()[-1])

    def test_a_page_that_an_error_stops_says_so_and_reload_brings_the_board(self):
        page = self.page()
        told = self.breaks(page, "stop")
        self.assertEqual((told["version"], told["page"]["errors"][0]["message"]), ("9.9.9", 'Uncaught Error: Stopped at "..." here'))
        self.assertTrue(told["page"]["errors"][0]["stack"])
        self.assertIn("board-steps", told["page"]["kept"])
        for hidden in ("Refund", TITLE, self.key(), self.info["token"]):
            self.assertNotIn(hidden, self.file.read_text())
        notices = page.run("await new Promise(done => setTimeout(done, 2500)); return document.querySelectorAll('#notDrawn').length;")
        self.assertEqual((notices, len(self.file.read_text().splitlines())), (1, 1), "said once, and the page is not loaded again by itself")
        page.press("Reload")
        page.until(LOADED + " && window.boardDrawn && !document.getElementById('notDrawn')")
        self.assertTrue(page.run("return sessionStorage.getItem('board-drafts') !== null;"))

    def test_a_page_that_waits_without_an_error_says_so_too(self):
        told = self.breaks(self.page(), "wait")
        self.assertEqual(told["page"]["errors"], [])

    def test_a_board_that_is_drawn_says_nothing(self):
        page = self.page()
        page.run("await new Promise(done => setTimeout(done, 1500)); setTimeout(() => { throw new Error('later'); }); await new Promise(done => setTimeout(done, 4500));")
        self.assertEqual((page.run("return !!document.getElementById('notDrawn');"), self.file.exists()), (False, False))

    def test_the_file_keeps_the_newest(self):
        for n in range(23):
            self.assertEqual(self.call("POST", "/api/not-drawn", {"looks": n})[0], 200)
        self.assertEqual([json.loads(line)["page"]["looks"] for line in self.file.read_text().splitlines()], list(range(3, 23)))
        self.assertEqual(self.call("POST", "/api/not-drawn", {"looks": "x" * 9000})[0], 413)
        self.assertEqual(self.ask("POST", "/api/not-drawn", {})[0], 403)


if __name__ == "__main__":
    unittest.main()
