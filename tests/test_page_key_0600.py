"""The board's page asks for a key (0.60.0, board_door.py): another user of the computer who finds the address gets nothing of the board, and
the person notices nothing. With a real server, and the page in headless Chrome."""

import contextlib
import http.client
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_board
from test_board import CHROME, SKILL, BoardTest, wait_until
from test_watch import Browser

import board_door
import board_server

BEFORE = "65181e4"   # 0.59.1, whose page came with the board's token
TITLE, CARD = "Orders of the web shop", "Refund for Blake"
LOADED = "state.loaded >= 7 && state.streams.length === 1"
SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15"


class KeyCase(BoardTest):
    def setUp(self):
        super().setUp()
        self.stand_in_browser()

    def board(self, server=test_board.SERVER):
        self.start_server(server=server)
        status, answer = self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": TITLE, "lastNo": 1}},
                                    {"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": CARD, "state": "idle"}})
        self.assertEqual(status, 200, answer)

    @property
    def home(self):
        return "http://127.0.0.1:" + str(self.info["port"]) + "/"

    def key(self):
        return board_door.page_key(self.info["token"])

    def stand_in_browser(self):
        """What `board.py start` gives to the browser goes into a file, on a Mac (`open`) and on Linux ($BROWSER)."""
        folder = Path(tempfile.mkdtemp(prefix="board-open-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.opened = folder / "opened"
        (folder / "open").write_text('#!/bin/sh\necho "$1" >> "' + str(self.opened) + '"\n')
        (folder / "open").chmod(0o755)
        os.environ.update(PATH=str(folder) + os.pathsep + os.environ["PATH"], BROWSER=str(folder / "open") + " %s")

    def start(self, *options):
        """(what `board.py start` said, what it gave to the browser)."""
        self.opened.write_text("")
        done = subprocess.run([sys.executable, str(SKILL / "board.py"), "--project", str(self.project), "start", *options], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip(), self.opened.read_text().split()

    def ask(self, method, path, body=None, headers=None):
        """(status, headers, text) of a request without a token."""
        connection = http.client.HTTPConnection("127.0.0.1", self.info["port"], timeout=10)
        connection.request(method, path, None if body is None else json.dumps(body), headers or {})
        response = connection.getresponse()
        text = response.read().decode("utf-8", "replace")
        connection.close()
        return response.status, response.headers, text

    def form(self, body, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.info["port"], timeout=10)
        connection.request("POST", "/open", body, headers)
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        return response.status, text

    def shows(self, *keys, path="/"):
        return self.ask("POST", "/api/page", {"path": path, "keys": list(keys)})


class DoorTest(KeyCase):
    def test_who_has_no_key_gets_nothing_of_the_board(self):
        self.board()
        token = self.info["token"]
        hidden = [TITLE, CARD, token, self.key(), board_door.manifest_mark(token), self.project.name]
        addresses = ["/", "/#key=" + "a" * 32, "/?key=x", "/watch?session=home", "/manifest.webmanifest", "/manifest.webmanifest?for=x", "/manifest.webmanifest?token=x",
                     "/offline.html", "/sw.js", "/icon.svg", "/api/ping", "/api/docs/streams", "/api/docs/meta", "/events", "/events?role=page&token=x", "/open", "/api/page", "/api/key", "/file/x", "/server.json"]
        for headers in ({}, {"User-Agent": SAFARI, "Sec-Fetch-Site": "same-origin"}, {"X-Board-Token": "x"}):
            for path in addresses:
                status, given, text = self.ask("GET", path, headers=headers)
                self.assertEqual([word for word in hidden if word in text + str(given)], [], path)
                self.assertEqual(status, 200 if path[:2] in ("/", "/#", "/?") or path.split("?")[0] in ("/watch", "/offline.html", "/sw.js", "/icon.svg") else 404 if path == "/file/x" else 403, path)
        for path, body in (("/api/page", {}), ("/api/page", {"keys": []}), ("/api/page", {"keys": ["", "x", None, 3, ["x"], "\ud800", token]}), ("/api/page", {"keys": "x"}),
                           ("/api/page", {"path": "/watch", "keys": ["x"]}), ("/api/key", {"file": True}), ("/api/new-key", {})):
            status, given, text = self.ask("POST", path, body)
            self.assertEqual((status, [word for word in hidden if word in text + str(given)]), (403, []), (path, body))

    def test_a_key_works_once(self):
        self.board()
        status, way = self.call("POST", "/api/key", {})
        self.assertEqual((status, way["file"]), (200, None))
        status, headers, page = self.shows("", way["key"])
        self.assertEqual((status, headers["X-Page-Key"], headers["Cache-Control"]), (200, self.key(), "no-store"))
        self.assertIn(self.key(), page)
        self.assertNotIn(self.info["token"], page)
        self.assertEqual(self.shows("", way["key"])[0], 403)
        # A browser that has the page's key already uses up the other one too.
        way = self.call("POST", "/api/key", {})[1]
        self.assertEqual([self.shows(self.key(), way["key"])[0], self.shows("", way["key"])[0]], [200, 403])

    def test_a_key_works_for_a_short_time_only_and_takes_its_file_along(self):
        server = mock.Mock(token="t", server_port=7)
        door = board_door.Door(server)
        door.folder = Path(tempfile.mkdtemp(prefix="board-door-"))
        self.addCleanup(shutil.rmtree, door.folder, ignore_errors=True)
        with mock.patch.object(board_door, "KEY_SECONDS", 0.3):
            old = door.new_key(True)
            self.assertTrue(Path(old["file"]).exists())
            self.assertTrue(wait_until(lambda: not Path(old["file"]).exists(), 5))  # nobody used it
            self.assertFalse(door.lets_in([old["key"]]))
            with mock.patch.object(board_door.threading, "Timer"):  # and not only since the timer took it away
                late = door.new_key(True)
            time.sleep(0.4)
            self.assertFalse(door.lets_in([late["key"]]))
        self.assertEqual(list(door.folder.iterdir()), [])
        self.assertTrue(door.lets_in([door.new_key(False)["key"]]))

    def test_a_start_leaves_the_file_of_another_board_that_is_still_to_be_used(self):
        door = board_door.Door(mock.Mock(token="t", server_port=7))
        door.folder = Path(tempfile.mkdtemp(prefix="board-door-"))
        self.addCleanup(shutil.rmtree, door.folder, ignore_errors=True)
        fresh, old = door.folder / "board-open-a.html", door.folder / "board-open-b.html"
        fresh.write_text("")
        old.write_text("")
        os.utime(old, (time.time() - 500, time.time() - 500))
        door.clear_files()
        self.assertEqual(list(door.folder.iterdir()), [fresh])

    def test_the_pages_key_opens_the_board_and_makes_no_other_key(self):
        self.board()
        key = self.key()
        self.assertEqual(self.call("GET", "/api/docs/streams", token=key)[0], 200)
        for path in ("/api/key", "/api/new-key"):
            self.assertEqual(self.call("POST", path, {}, token=key)[0], 403)
        self.assertEqual(self.shows(key)[0], 200)

    def test_the_key_stays_after_a_restart_and_ends_with_a_new_one(self):
        self.board()
        key, port = self.key(), self.info["port"]
        self.processes[-1].terminate()
        self.processes[-1].wait()
        self.start_server()
        self.assertEqual((self.info["port"], self.shows(key)[0]), (port, 200))
        waiting, connection = self.open_stream("page")
        self.addCleanup(connection.close)
        before = dict(self.info)
        said, opened = self.start("--new-key")
        self.info = json.loads((self.project / ".claude" / "board" / "server.json").read_text())
        self.assertEqual((said, len(opened), self.info["port"], self.info["pid"]), (self.home + " (opened)", 1, port, before["pid"]))
        self.assertEqual((self.shows(key)[0], self.shows(self.key())[0]), (403, 200))
        self.assertEqual([self.call("GET", "/api/ping", token=old)[0] for old in (key, before["token"])], [403, 403])
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["pages"] == 0, 5))  # a page that was open hears nothing more

    def test_a_ping_of_a_page_from_before_brings_a_cookie_that_works_once_and_no_other_does(self):
        self.board()
        ping = lambda token, **headers: self.ask("GET", "/api/ping", headers=dict({"X-Board-Token": token}, **headers))[1]["Set-Cookie"]
        token, page = self.info["token"], {"Sec-Fetch-Site": "same-origin"}
        self.assertEqual([ping(token), ping(self.key(), **page), ping("x", **page)], [None, None, None])
        self.assertTrue(ping(token, Referer=self.home))
        cookie, _, limits = ping(token, **page).partition("; ")
        self.assertEqual(limits, "Path=/api/page; Max-Age=120; HttpOnly; SameSite=Strict")
        name, _, key = cookie.partition("=")
        self.assertEqual((name, key == self.key()), ("river-board-" + str(self.info["port"]), False))
        show = lambda cookie: self.ask("POST", "/api/page", {"path": "/", "keys": [""]}, {"Cookie": cookie})[0]
        self.assertEqual([show("river-board-1=" + key), show("a=b; " + cookie), show(cookie)], [403, 200, 403])

    def test_an_app_of_safari_starts_with_the_key_and_no_other_browsers(self):
        self.board()
        for agent, start in ((SAFARI, "/#key=" + self.key()), (SAFARI.replace("Version/26.0", "Chrome/145.0.0.0"), "/")):
            page = self.ask("POST", "/api/page", {"path": "/", "keys": [self.key()]}, {"User-Agent": agent})[2]
            address = re.search(r'<link rel="manifest" href="([^"]+)">', page).group(1)
            status, _, text = self.ask("GET", address, headers={"Sec-Fetch-Site": "same-origin"})
            manifest = json.loads(text)
            self.assertEqual((status, manifest["name"], manifest["start_url"], manifest["id"]), (200, TITLE, start, "/"))

    def test_start_gives_the_browser_a_file_that_only_the_person_reads(self):
        self.board()
        said, opened = self.start()
        self.assertEqual((said, len(opened)), (self.home + " (opened)", 1))
        self.assertTrue(opened[0].startswith("file:///"))
        file = Path(opened[0][len("file://"):])
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.assertIn('action="' + self.home + 'open"', file.read_text())
        key = re.search(r'name="key" value="([\w-]+)"', file.read_text()).group(1)
        self.assertNotIn(key, said + opened[0])
        send = lambda key, **headers: self.form("key=" + key, **headers)
        self.assertEqual(send("x"), (303, ""))
        self.assertEqual(send(key, Host="board.example")[0], 403)
        status, page = send(key, Origin="null")
        self.assertEqual((status, self.key() in page, self.info["token"] in page), (200, True, False))
        self.assertFalse(file.exists())
        self.assertEqual(send(key), (303, ""))

    def test_start_opens_the_board_beside_an_open_page_for_a_browser_that_got_nothing(self):
        self.board()
        _, connection = self.open_stream("page")
        self.addCleanup(connection.close)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["pages"] == 1, 5))
        self.assertEqual(self.start(), (self.home + " (already open in 1 page)", []))
        self.shows("")
        said, opened = self.start()
        self.assertEqual((said, len(opened)), (self.home + " (opened)", 1))
        self.assertEqual(self.start()[1], [])

    def test_the_line_for_another_browser(self):
        self.board()
        said, opened = self.start("--link")
        self.assertEqual(opened, [])
        self.assertRegex(said, "^" + re.escape(self.home) + r"#key=[\w-]{32}$")
        self.assertEqual(self.shows(said.partition("#key=")[2])[0], 200)

    def test_no_copy_of_the_board_shows_the_pages_key(self):
        self.board()
        self.assertIn(self.key(), board_door_tokens(self.project))


def board_door_tokens(project):
    import mirror
    return mirror.own_tokens(project / ".claude" / "board" / "data")


@unittest.skipUnless(CHROME, "needs Chrome to open the page")
class PageTest(KeyCase):
    def setUp(self):
        super().setUp()
        self.profile = Path(tempfile.mkdtemp(prefix="board-key-chrome-"))
        self.addCleanup(shutil.rmtree, self.profile, ignore_errors=True)
        self.browser = Browser(self.profile)
        self.addCleanup(lambda: self.browser.close())

    def until(self, page, script, seconds=20):
        look = lambda: self.browser.run(page, "try { return !!(" + script + "); } catch (e) { return false; }")
        self.assertTrue(wait_until(look, seconds), (script, self.browser.run(page, "return location.href + ' ' + (document.body ? document.body.innerText.slice(0, 600) : '')")))

    def let_in(self):
        """This browser, once `board.py start` opened the board in it."""
        page = self.browser.open(self.start()[1][0])
        self.until(page, LOADED)
        return page

    def is_shut(self, page):
        self.until(page, "!document.getElementById('shut').hidden")

    def restart(self, server=test_board.SERVER):
        self.processes[-1].terminate()
        self.processes[-1].wait()
        self.start_server(server=server)

    def test_the_key_of_the_address_is_gone_at_once(self):
        self.board()
        page = self.let_in()
        entries = self.browser.send("Page.getNavigationHistory", page)["entries"]
        self.assertEqual(self.browser.run(page, "return [location.href, document.title === " + json.dumps(TITLE) + ", document.compatMode, document.referrer.includes('key')];"), [self.home, True, "CSS1Compat", False])
        self.assertEqual([entry["url"] for entry in entries if "key" in entry["url"].replace("board-key", "")], [])
        self.assertEqual(self.browser.run(page, "return localStorage.getItem('river-board-key');"), self.key())
        self.assertNotIn(self.info["token"], self.browser.run(page, "return document.documentElement.outerHTML + JSON.stringify(localStorage) + JSON.stringify(sessionStorage) + document.cookie;"))

    def test_from_then_on_the_board_opens_by_itself(self):
        self.board()
        page = self.let_in()
        self.browser.run(page, "window.before = true; setTimeout(() => location.reload(), 0);")
        self.until(page, "!window.before && " + LOADED)
        second = self.browser.open(self.home)          # a bookmark, a second tab
        self.until(second, LOADED)
        card = self.browser.open(self.home + "#card-w1")  # the link in a session's text
        self.until(card, LOADED + " && expanded.w1")
        self.restart()
        self.until(page, LOADED)
        third = self.browser.open(self.home)
        self.until(third, LOADED)
        newer = self.skill_copy("9.0.0")
        self.browser.run(second, "window.before = true;")
        self.restart(newer)
        self.until(second, "!window.before && window.board.version === '9.0.0' && " + LOADED, 90)  # an open page reloads by itself
        # Chrome was closed, and the board is opened from a bookmark.
        self.browser.send("Browser.close")
        self.browser.process.wait(20)
        [kept] = self.profile.rglob("History")
        with contextlib.closing(sqlite3.connect(kept)) as history:
            visited = [url for url, in history.execute("select url from urls")]
        self.assertEqual((self.home in visited, [url for url in visited if "key=" in url]), (True, []))
        self.browser = Browser(self.profile)
        self.until(self.browser.open(self.home), LOADED)

    def test_a_browser_without_a_key_says_how_and_opens_once_another_tab_has_one(self):
        self.board()
        shut = self.browser.open(self.home + "#card-w1")
        self.is_shut(shut)
        self.assertNotIn(TITLE, self.browser.run(shut, "return document.documentElement.outerHTML;"))
        self.assertIn("board.py start", self.browser.run(shut, "return document.body.innerText;"))
        self.let_in()
        self.until(shut, LOADED + " && expanded.w1")

    def test_an_address_with_a_key_pasted_over_the_shut_or_the_open_page(self):
        self.board()
        page = self.browser.open(self.home)
        self.is_shut(page)
        for _ in range(2):
            address = self.start("--link")[0]
            self.browser.run(page, "window.before = true; location.href = " + json.dumps(address) + ";")
            self.until(page, "!location.hash && " + LOADED)
            self.assertEqual(self.shows(address.partition("#key=")[2])[0], 403)

    def test_the_app_of_safari_keeps_the_key_it_starts_with(self):
        self.board()
        for _ in range(2):  # each start of the app has it in the address
            app = self.browser.open(self.home + "#key=" + self.key())
            self.until(app, LOADED)
            self.assertEqual(self.browser.run(app, "return [location.href, localStorage.getItem('river-board-key')];"), [self.home, self.key()])

    def test_two_tabs_at_once(self):
        self.board()
        address = self.start("--link")[0]
        for page in [self.browser.open(address), self.browser.open(address), self.browser.open(self.home)]:
            self.until(page, LOADED)

    def test_the_browser_offers_the_app(self):
        self.board()
        page = self.let_in()
        self.browser.send("Page.enable", page)
        found = lambda: self.browser.send("Page.getAppManifest", page)
        self.assertTrue(wait_until(lambda: TITLE in (found().get("data") or ""), 10), found())
        self.assertEqual((found()["errors"], self.browser.send("Page.getInstallabilityErrors", page)["installabilityErrors"]), ([], []))
        self.assertEqual(json.loads(found()["data"])["start_url"], "/")

    def test_the_window_of_an_agent_needs_the_key_too(self):
        self.board()
        shut = self.browser.open(self.home + "watch?session=home")
        self.is_shut(shut)
        self.let_in()
        self.until(shut, "typeof started === 'string' && document.getElementById('state')")

    def test_a_page_of_0591_goes_on_through_the_update_without_a_press(self):
        old = subprocess.run(["git", "-C", str(SKILL.parents[1]), "archive", BEFORE, "skills/board", ".claude-plugin"], capture_output=True)
        self.assertEqual(old.returncode, 0, old.stderr)
        folder = Path(tempfile.mkdtemp(prefix="river-board-0591-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with tarfile.open(fileobj=io.BytesIO(old.stdout)) as packed:
            packed.extractall(folder)
        self.board(folder / "skills" / "board" / "board_server.py")
        page = self.browser.open(self.home)
        self.until(page, LOADED)
        self.browser.run(page, "window.before = true;")
        impatient = self.browser.open(self.home)
        self.until(impatient, LOADED)
        self.browser.run(impatient, "window.before = true; window.streams = 0; new EventSource('/events?role=page&token=" + self.info["token"] + "').addEventListener('open', () => { window.streams++; });")
        self.until(impatient, "window.streams === 1")
        self.restart(self.skill_copy("9.0.0"))
        self.until(impatient, "window.streams === 2 || !window.before")
        self.browser.run(impatient, "setTimeout(() => location.reload(), 0);")  # by hand, before the page asked for the version
        for one in (impatient, page):
            self.until(one, "!window.before && window.board.version === '9.0.0' && " + LOADED, 90)
        self.assertEqual(self.browser.run(page, "return localStorage.getItem('river-board-key');"), self.key())
        self.until(self.browser.open(self.home), LOADED)  # and so does an app of this browser


if __name__ == "__main__":
    unittest.main()
