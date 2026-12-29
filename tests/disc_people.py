"""Boards of a team with a real hub behind them, each with its page open in headless Chrome, driven with a real mouse and real keys. For
test_discussions_page_0580.py."""

import base64
import shutil
import tempfile
from pathlib import Path

from test_board import wait_until
from test_discussions_link_0580 import DiscussionCase
from test_watch import Browser

KEYS = {"Enter": 13, "Escape": 27, "Tab": 9, "ArrowDown": 40, "ArrowUp": 38, "ArrowLeft": 37, "ArrowRight": 39, "Backspace": 8}
# The place of an element, once it is in view and nothing lies over it: else what does.
PLACE = """const e = typeof SEL === "string" ? document.querySelector(SEL) : SEL; if (!e) return "not there";
if (e.closest(".face")) await Promise.allSettled(e.closest(".face").getAnimations().map(turn => turn.finished));  // a tab that turns
if (!e.isConnected) return "drawn anew";
let r = e.getBoundingClientRect(); if (r.top < 0 || r.bottom > innerHeight) { e.scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 60)); r = e.getBoundingClientRect(); }
const at = () => { r = e.getBoundingClientRect(); return [r.left + Math.min(r.width / 2, 200), r.top + r.height / 2]; }, free = (on) => on && on !== document.body && on !== document.documentElement && (e.contains(on) || on.contains(e));
let [x, y] = at(), on = document.elementFromPoint(x, y);
if (!free(on)) { e.scrollIntoView({ block: "center" }); await new Promise(done => setTimeout(done, 60)); [x, y] = at(); on = document.elementFromPoint(x, y); }  // as a person scrolls to it
// A person presses what stands still: not while the page scrolls or draws.
const was = [x, y].join(); await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))); if (!e.isConnected) return "drawn anew"; [x, y] = at(); on = document.elementFromPoint(x, y); if ([x, y].join() !== was) return "moving";
return free(on) ? [x, y] : "under " + (on && (on.id || on.className || on.tagName)) + " at " + [x, y, innerHeight];"""


class Person:
    """A member with the page of their board open."""

    def __init__(self, case, member, name, width=1280, height=800):
        self.case, self.member, self.name = case, member, name
        profile = Path(tempfile.mkdtemp(prefix="board-disc-"))
        self.browser = Browser(profile)
        case.addCleanup(shutil.rmtree, profile, ignore_errors=True)
        case.addCleanup(self.browser.close)
        if member:  # a page from a file has no server that asks for a key
            self.browser.let_in(member.info["port"], member.info["token"])
        self.page = self.browser.open("about:blank")
        self.browser.send("Page.enable", self.page)
        self.size(width, height)
        self.go()

    def size(self, width, height):
        self.browser.send("Emulation.setDeviceMetricsOverride", self.page, width=width, height=height, deviceScaleFactor=1, mobile=False)

    def go(self, hash=""):
        self.browser.send("Page.navigate", self.page, url="http://127.0.0.1:" + str(self.member.info["port"]) + "/" + hash)
        self.until("state.loaded >= 7 && teamJoined()", 40)  # a page waits for its font from the web, and a busy machine for everything
        # What the last presses hit, for a failure that shows only on another machine.
        self.run("""window.pressed = []; const at = () => Math.round(performance.now());
for (const name of ["pointerdown", "pointerup", "click", "contextmenu"]) document.addEventListener(name, ev => pressed.push([at(), name, ev.target.id || String(ev.target.className) || ev.target.tagName, Math.round(ev.clientX), Math.round(ev.clientY), ev.isTrusted].join(" ")), true);
document.addEventListener("scroll", ev => { const last = "scroll " + (ev.target.id || ev.target.className || "page"); if (!String(pressed[pressed.length - 1]).endsWith(last)) pressed.push(at() + " " + last); }, true);""")

    def dark(self, on=True):
        self.browser.send("Emulation.setEmulatedMedia", self.page, features=[{"name": "prefers-color-scheme", "value": "dark" if on else "light"}])

    def run(self, script):
        return self.browser.run(self.page, script)

    def until(self, script, seconds=15):
        said = lambda: self.run("try { return !!(" + script + "); } catch (e) { return false; }")
        self.case.assertTrue(wait_until(said, seconds), (self.name, script, self.run("return (window.pressed || []).slice(-14)"), self.run("return typeof state === 'undefined' || !document.body ? 'the page is not there yet' : [state.pressing, state.drawLater, [...sendingNow], !!panel, state.error, document.body.innerText.slice(-1500)]")))

    def click(self, selector, during=lambda: None):
        """A press with the mouse in the middle of the element, as soon as it is there and nothing lies over it. `during` runs while the button is down."""
        places = []

        def found():
            places.append(self.run(PLACE.replace("SEL", repr(selector) if not selector.startswith("(") else selector)))
            return isinstance(places[-1], list)
        self.case.assertTrue(wait_until(found, 5), (self.name, selector, places[-1]))
        x, y = places[-1]
        self.browser.send("Input.dispatchMouseEvent", self.page, type="mouseMoved", x=x, y=y)
        self.browser.send("Input.dispatchMouseEvent", self.page, type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        during()
        self.browser.send("Input.dispatchMouseEvent", self.page, type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)

    def press(self, words, during=lambda: None):
        """The visible button with these words, or the link that opens a file."""
        self.click('([...document.querySelectorAll("button, a.openfile")].find(b => b.textContent.trim() === ' + repr(words) + " && b.getClientRects().length))", during)

    def type(self, words):
        for letter in words:
            self.browser.send("Input.insertText", self.page, text=letter)

    def key(self, name, shift=False):
        more = {"text": "\r"} if name == "Enter" else {}
        self.browser.send("Input.dispatchKeyEvent", self.page, type="keyDown", key=name, code=name, windowsVirtualKeyCode=KEYS[name], modifiers=8 if shift else 0, **more)
        self.browser.send("Input.dispatchKeyEvent", self.page, type="keyUp", key=name, code=name, windowsVirtualKeyCode=KEYS[name])

    def picture(self, path):
        self.run("await new Promise(done => setTimeout(done, 400));")
        Path(path).write_bytes(base64.b64decode(self.browser.send("Page.captureScreenshot", self.page, format="png")["data"]))


class PeopleCase(DiscussionCase):
    def page(self, member, name, **how):
        return Person(self, member, name, **how)
