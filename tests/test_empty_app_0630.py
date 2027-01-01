"""Tests of the page that stayed empty in the installed app, loaded again after steps between cards, and of the sentence on a page that draws nothing (guard.js).
The page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_empty_app_0630.py
"""

import json
import os
import subprocess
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
                self.assertTrue(wait_until(lambda: "w2" in page.open_cards(), 15))  # the page is there a moment before its card
                page.until("!document.getElementById('stepBack').hidden")
                page.click("#stepBack")
                self.assertTrue(wait_until(lambda: "w1" in page.open_cards() and "w2" not in page.open_cards(), 15), page.open_cards())


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class GuardTest(KeyCase):
    """The sentence on a page that draws nothing. The server is a copy with changes put into its page or its program. Those in the page work while localStorage has `broken`."""

    DRAWS = "  const sb = document.getElementById(\"streams\");\n  let fellBack"
    STREAM = "        store = self.server.store\n        stream = store.open_stream(role,"

    def start_copy(self, page=(), server=()):
        copy = self.skill_copy("9.9.9")
        for path, changes in ((copy.with_name("board.html"), page), (copy, server)):
            text = path.read_text()
            for before, added in changes:
                self.assertEqual(text.count(before), 1, before)
                text = text.replace(before, added + before)
            path.write_text(text)
        self.board(copy)
        self.file = self.project / ".claude" / "board" / "not_drawn.jsonl"

    def throws(self, message, when="true"):
        return "if (localStorage.getItem('broken') && %s) throw new Error('%s');\n" % (when, message)

    def page(self, until=LOADED):
        page = Person.__new__(Person)
        page.go = lambda: page.browser.send("Page.navigate", page.page, url=self.home)
        page.__init__(self, SimpleNamespace(info=self.info), "The person")
        page.until(until)
        return page

    def breaks(self, page):
        page.run("localStorage.setItem('broken', '1');")
        page.browser.send("Page.reload", page.page)
        page.until("document.getElementById('notDrawn')", 40)
        self.assertTrue(wait_until(self.file.exists, 5))
        return json.loads(self.file.read_text().splitlines()[-1])

    def test_a_page_that_stops_says_so_and_reload_brings_the_board(self):
        self.start_copy([('const STEPS_KEPT = "board-steps"', self.throws('Stopped at "Refund for Blake" here'))])
        page = self.page()
        told = self.breaks(page)
        self.assertEqual((told["version"], told["page"]["runs"], told["page"]["errors"][0]["message"]), ("9.9.9", False, 'Uncaught Error: Stopped at "..." here'))
        self.assertTrue(told["page"]["errors"][0]["stack"])
        for hidden in ("Refund", TITLE, self.key(), self.info["token"]):
            self.assertNotIn(hidden, self.file.read_text())
        notices = page.run("await new Promise(done => setTimeout(done, 2500)); return document.querySelectorAll('#notDrawn').length;")
        self.assertEqual((notices, len(self.file.read_text().splitlines())), (1, 1), "said once, and the page is not loaded again by itself")
        page.run("localStorage.removeItem('broken');")
        page.press("Reload")
        page.until(LOADED + " && window.boardDrawn && !document.getElementById('notDrawn')")

    def test_a_reply_that_was_typed_is_kept_when_the_page_stops_before_it_reads_it(self):
        self.start_copy([("\nreadDrafts();\n", "\n" + self.throws("stopped"))])
        page = self.page()
        page.run("drafts.w1 = { reply: 'My long answer', files: [] };")
        self.breaks(page)
        page.run("localStorage.removeItem('broken');")
        page.press("Reload")
        page.until(LOADED + " && window.boardDrawn")
        self.assertEqual(page.run("return drafts.w1 && drafts.w1.reply;"), "My long answer")

    def test_a_slow_board_that_works_gets_no_message(self):
        """8 seconds without data, with an error that stops nothing and the browser's own notice: the page says that it loads."""
        self.start_copy(server=[(self.STREAM, "        if role == 'page':\n            time.sleep(8)\n")])
        page = self.page("document.readyState === 'complete' && window.boardScriptEnded")
        page.run("""window.notices = 0; new MutationObserver(() => { if (document.getElementById('notDrawn')) notices++; }).observe(document.body, { childList: true });
            Promise.reject(new Error('small')); window.dispatchEvent(new ErrorEvent('error', { message: 'ResizeObserver loop completed with undelivered notifications.' }));""")
        self.assertIn("Loading the board", page.run("await new Promise(done => setTimeout(done, 5000)); return document.getElementById('streams').textContent;"))
        page.until(LOADED + " && window.boardDrawn")
        self.assertEqual((page.run("return notices;"), self.file.exists()), (0, False))

    def test_the_message_goes_when_the_board_is_drawn_after_all(self):
        self.start_copy([(self.DRAWS, self.throws("not yet", "state.loaded >= 7"))])
        page = self.page()
        self.assertEqual(self.breaks(page)["page"]["runs"], True)
        page.run("localStorage.removeItem('broken'); render();")
        page.until("!document.getElementById('notDrawn')")

    def test_no_message_over_cards_that_are_drawn(self):
        """What comes after the cards in a drawing fails each time."""
        self.start_copy([("  carryOldAreas();\n  keepPlaceSoon();", "  " + self.throws("late", "state.loaded >= 7"))])
        page = self.page()
        page.run("localStorage.setItem('broken', '1');")
        page.browser.send("Page.reload", page.page)
        page.until("document.querySelector('.stream')")
        self.assertTrue(page.run("return window.boardDrawn;"))

    def test_an_error_of_the_connection_at_the_start_does_not_end_the_guard(self):
        self.start_copy([(self.DRAWS, self.throws("drawing", "state.loaded >= 7"))],
                        [(self.STREAM, "        if role == 'page' and (self.server.project / 'refuse').exists():\n            self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers(); self.close_connection = True\n            return\n")])
        page = self.page()
        (self.project / "refuse").touch()
        page.run("localStorage.setItem('broken', '1');")
        page.browser.send("Page.reload", page.page)
        page.until("document.getElementById('err').textContent && !document.getElementById('err').hidden", 20)
        self.assertFalse(page.run("return !!window.boardDrawn;"))
        (self.project / "refuse").unlink()
        page.until("document.getElementById('notDrawn')", 40)

    def test_the_file(self):
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        board_dir = self.project / ".claude" / "board"
        (board_dir / "data").mkdir(parents=True)
        (board_dir / "data" / "kept.txt").write_text("a board that was put into git\n")
        subprocess.run(["git", "-C", str(self.project), "add", "."], check=True)
        self.start_copy()
        for n in range(23):
            self.assertEqual(self.call("POST", "/api/not-drawn", {"looks": n})[0], 200)
        self.assertEqual([json.loads(line)["page"]["looks"] for line in self.file.read_text().splitlines()], list(range(3, 23)))
        for text in ("cut \ud83d", "two\u2028lines"):
            self.assertEqual(self.call("POST", "/api/not-drawn", {"text": text})[0], 200)
            self.assertEqual((json.loads(self.file.read_text().splitlines()[-1])["page"]["text"], len(self.file.read_text().splitlines())), (text, 20))
        self.assertEqual(self.call("POST", "/api/not-drawn", {"looks": "x" * 21000})[0], 413)
        self.assertEqual(self.ask("POST", "/api/not-drawn", {})[0], 403)
        listed = subprocess.run(["git", "-C", str(self.project), "status", "--porcelain", "-uall"], capture_output=True, text=True, check=True).stdout
        self.assertIn("server.json", listed, "this board is kept in git")
        self.assertNotIn("not_drawn", listed)


if __name__ == "__main__":
    unittest.main()
