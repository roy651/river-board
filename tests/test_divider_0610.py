"""Tests of the divider of the split view under quick presses (0.61.0): a double-click puts the list back to a third of the page, two quick presses of
which one drags the divider do not. The whole page in headless Chrome, with the browser's own mouse.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_divider_0610.py
"""

import os
import unittest

from test_board import CHROME
from test_buttons_0590 import PressCase


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class DividerTest(PressCase):
    WIDTH = "return Math.round(document.getElementById('splitList').getBoundingClientRect().width);"

    def pressed_twice(self, page, *moves):
        """The list's width after two quick presses on the divider, each moved by so many pixels while the button is down."""
        for count, by in enumerate(moves, 1):
            x, y = page.run("const r = document.getElementById('splitHandle').getBoundingClientRect(); return [r.left + r.width / 2, r.top + 200];")
            mouse = lambda kind, at, **more: page.browser.send("Input.dispatchMouseEvent", page.page, type=kind, x=at, y=y, **more)
            mouse("mouseMoved", x)
            mouse("mousePressed", x, button="left", buttons=1, clickCount=count)
            if by:
                mouse("mouseMoved", x + by / 2, button="left", buttons=1)
                mouse("mouseMoved", x + by, button="left", buttons=1)
            mouse("mouseReleased", x + by, button="left", buttons=0, clickCount=count)
        return page.run(self.WIDTH)

    def test_only_a_double_click_without_a_drag_puts_the_list_back(self):
        page = self.person()
        self.show(page, "split", "w2")
        page.run("window.doubles = 0; document.getElementById('splitHandle').addEventListener('dblclick', () => { doubles++; });")
        third = page.run(self.WIDTH)
        for moves in ((0, 80), (80, 0), (60, 20)):
            with self.subTest(moves=moves):
                page.run("setListWidth(null);")
                self.assertAlmostEqual(self.pressed_twice(page, *moves), third + sum(moves), delta=2)
        self.assertEqual(page.run("return doubles;"), 3)  # the browser called each of them a double-click
        for moves in ((0, 0), (0, 2)):  # a hand is not quite still
            with self.subTest(moves=moves):
                page.run("setListWidth(%d);" % (third + 90))
                self.assertAlmostEqual(self.pressed_twice(page, *moves), third, delta=1)


del PressCase  # else unittest finds it here once more


if __name__ == "__main__":
    unittest.main()
