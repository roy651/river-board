"""Tests of the two drags of the page (0.61.0), the divider of the split view and a card's grip. A drag ends when the button is up, also in a browser that does
not give the pointer to the element (VS Code's own did not) or that never says that the button came up. And two quick presses on the divider, of which one drags it, are no double-click. The whole page in headless Chrome, with the browser's own mouse.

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

    NO_CAPTURE = "Element.prototype.setPointerCapture = () => {}; window.addEventListener('lostpointercapture', ev => ev.stopImmediatePropagation(), true);"
    FAILS = "Element.prototype.setPointerCapture = () => { throw new Error('no such pointer'); };"

    def mouse(self, page):
        """mouse(kind, x, y): "over" moves it with no button down, "press", "drag" and "release" are of the left button."""
        kinds = {"over": ("mouseMoved", {}), "press": ("mousePressed", {"button": "left", "buttons": 1, "clickCount": 1}), "drag": ("mouseMoved", {"button": "left", "buttons": 1}),
                 "release": ("mouseReleased", {"button": "left", "buttons": 0, "clickCount": 1})}
        return lambda kind, x, y: page.browser.send("Input.dispatchMouseEvent", page.page, type=kinds[kind][0], x=x, y=y, **kinds[kind][1])

    def in_each_browser(self, view, check):
        """check(page), on a page for each way in which a browser treats the capture of the pointer."""
        page = self.person()
        self.assertEqual(self.write(*self.CARDS)[0], 200)
        for name, script in (("capture", ""), ("no capture", self.NO_CAPTURE), ("capture fails", self.FAILS)):
            with self.subTest(name):
                self.assertEqual(self.write({"op": "set", "collection": "meta", "doc_id": "order", "data": {"ids": ["w1", "w2", "a", "b", "c"]}})[0], 200)
                page.go()
                page.run(script)
                self.show(page, view, "w2")
                check(page)

    def handle(self, page):
        return page.run("const r = document.getElementById('splitHandle').getBoundingClientRect(); return [r.left + r.width / 2, r.top + 200];")

    def test_the_divider_follows_the_mouse_only_while_the_button_is_down(self):
        def check(page):
            page.run("setListWidth(null); getSelection().removeAllRanges();")
            (x, y), mouse, third = self.handle(page), self.mouse(page), page.run(self.WIDTH)
            mouse("over", x, y), mouse("press", x, y)
            mouse("drag", x + 150, y + 30)  # one fast move, far beside the divider
            mouse("drag", x + 90, y + 30)
            self.assertAlmostEqual(page.run(self.WIDTH), third + 90, delta=2)
            mouse("release", x + 90, y + 30)
            for by in (140, 90, 20):  # over it and away again
                mouse("over", x + by, y)
            self.assertAlmostEqual(page.run(self.WIDTH), third + 90, delta=2)
            self.assertEqual(page.run("return getSelection().toString();"), "")

        self.in_each_browser("split", check)

    def test_a_divider_whose_release_was_not_heard_stays_where_it_was(self):
        def check(page):
            page.run("setListWidth(null);")
            (x, y), mouse, third = self.handle(page), self.mouse(page), page.run(self.WIDTH)
            for how in ("no button", "pointercancel"):
                with self.subTest(how):
                    page.run("setListWidth(null);")
                    mouse("over", x, y), mouse("press", x, y), mouse("drag", x + 60, y)
                    if how == "pointercancel":
                        page.run("document.body.dispatchEvent(new PointerEvent('pointercancel', { bubbles: true, pointerId: 1 }));")
                        mouse("drag", x + 100, y)
                    mouse("over", x + 120, y), mouse("over", x + 30, y)
                    self.assertAlmostEqual(page.run(self.WIDTH), third + 60, delta=2)
                    mouse("release", x + 30, y)

        self.in_each_browser("split", check)

    def test_a_press_on_the_divider_ends_the_drag_before_it(self):
        def check(page):
            page.run("window.hearing = 0; window.most = 0; for (const [name, by] of [['addEventListener', 1], ['removeEventListener', -1]]) for (const on of [window, document.getElementById('splitHandle')]) { "
                     "const real = on[name]; on[name] = function (...of) { if (of[0] === 'pointermove') { hearing += by; most = Math.max(most, hearing); } return real.apply(this, of); }; }")
            (x, y), mouse = self.handle(page), self.mouse(page)
            mouse("over", x, y), mouse("press", x, y), mouse("press", x, y), mouse("press", x, y), mouse("release", x, y)
            page.run("const at = document.getElementById('splitHandle'); for (const pointerId of [7, 8]) at.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, buttons: 1, pointerId }));")  # two fingers
            self.assertEqual(page.run("return [most, hearing];"), [1, 1])

        self.in_each_browser("split", check)

    CARDS = [{"op": "set", "collection": "streams", "doc_id": name, "data": {"no": n, "title": "Card " + name, "state": "idle"}} for n, name in enumerate(("a", "b", "c"), 11)]
    ORDER = "return [...document.querySelectorAll('#group-idle .stream')].map(c => c.dataset.stream);"

    def grip_dragged(self, page):
        """The third card dragged above the first, the mouse far beside the grip in the end. Gives the mouse and where it is."""
        page.run("manualOn = true; foldedStates.clear(); render(); window.saved = 0; const real = saveOrder; saveOrder = (ids) => { saved++; return real(ids); };")
        page.until("document.getElementById('grip-c')")
        x, y = page.run("const g = document.getElementById('grip-c'); g.scrollIntoView({ block: 'center' }); const r = g.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2];")
        top, mouse = page.run("return document.getElementById('head-a').getBoundingClientRect().top;") + 2, self.mouse(page)
        self.assertEqual(page.run(self.ORDER), ["a", "b", "c"])
        mouse("over", x, y), mouse("press", x, y), mouse("drag", x + 200, (y + top) / 2), mouse("drag", x + 200, top)
        self.assertEqual(page.run(self.ORDER), ["c", "a", "b"])
        return mouse, x + 200, top

    def test_a_card_is_dropped_where_the_mouse_lets_go_beside_its_grip(self):
        def check(page):
            mouse, x, y = self.grip_dragged(page)
            mouse("release", x, y), mouse("over", x, y + 200)
            page.until("!dragging && saved === 1 && !document.querySelector('.stream.dragging')")
            self.assertEqual(page.run(self.ORDER), ["c", "a", "b"])

        self.in_each_browser("stacked", check)

    def test_a_card_whose_drag_ends_in_another_way_goes_back(self):
        def check(page):
            for how in ("no button", "pointercancel"):
                with self.subTest(how):
                    mouse, x, y = self.grip_dragged(page)
                    if how == "pointercancel":
                        page.run("document.body.dispatchEvent(new PointerEvent('pointercancel', { bubbles: true, pointerId: 1 }));")
                    else:
                        mouse("over", x, y + 5)
                    page.until("!dragging && !document.querySelector('.stream.dragging') && [...document.querySelectorAll('#group-idle .stream')].map(c => c.dataset.stream).join() === 'a,b,c'")
                    mouse("release", x, y + 5)
                    self.assertEqual(page.run("return [saved, " + self.ORDER[len("return "):-1] + "];"), [0, ["a", "b", "c"]])

        self.in_each_browser("stacked", check)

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
