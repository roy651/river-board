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
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_board
import test_driver_0420
import test_turns
from test_board import CHROME, SKILL, BoardTest, utc_in, wait_until
from test_watch import Browser

import board
import board_door
import board_files
import board_server
import mirror

BEFORE = "65181e4"   # 0.59.1, whose page came with the board's token
TITLE, CARD = "Orders of the web shop", "Refund for Blake"
OPENED = " (opened). If no page came: start --link"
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
            old = door.new_key("t", True)
            self.assertTrue(Path(old["file"]).exists())
            self.assertTrue(wait_until(lambda: not Path(old["file"]).exists(), 5))  # nobody used it
            self.assertFalse(door.lets_in([old["key"]]))
            with mock.patch.object(board_door.threading, "Timer"):  # and not only since the timer took it away
                late = door.new_key("t", True)
            time.sleep(0.4)
            self.assertFalse(door.lets_in([late["key"]]))
        self.assertEqual(list(door.folder.iterdir()), [])
        self.assertTrue(door.lets_in([door.new_key("t")["key"]]))
        self.assertIsNone(door.new_key("old token"))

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
        self.assertEqual((said, len(opened), self.info["port"], self.info["pid"]), (self.home + OPENED, 1, port, before["pid"]))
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
        self.assertEqual((said, len(opened)), (self.home + OPENED, 1))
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
        self.assertEqual(self.start(), (self.home + " (already open in 1 page). For another browser: start --link", []))
        self.shows("")
        time.sleep(1)
        self.assertTrue(self.call("GET", "/api/ping")[1]["shut"])
        self.shows(self.key())  # the open page loads again: the other browser has got nothing yet
        said, opened = self.start()
        self.assertEqual((said, len(opened)), (self.home + OPENED, 1))
        self.assertEqual(self.start()[1], [])

    def test_the_line_for_another_browser(self):
        self.board()
        said, opened = self.start("--link")
        self.assertEqual(opened, [])
        self.assertRegex(said, "^" + re.escape(self.home) + r"#key=[\w-]{32}$")
        self.assertEqual(self.shows(said.partition("#key=")[2])[0], 200)

    def test_no_copy_of_the_board_shows_the_pages_key(self):
        self.board()
        self.assertIn(self.key(), mirror.own_tokens(self.project / ".claude" / "board" / "data"))




class NewKeyTest(KeyCase):
    """What ends with `board.py start --new-key`, and what goes on."""

    def listen(self, role, session=""):
        """A connection that listens with the board's token, and what it heard."""
        connection = socket.create_connection(("127.0.0.1", self.info["port"]), timeout=10)
        self.addCleanup(connection.close)
        connection.sendall(("GET /events?role=" + role + "&session=" + session + "&token=" + self.info["token"] + " HTTP/1.1\r\nHost: 127.0.0.1:" + str(self.info["port"]) + "\r\n\r\n").encode())
        heard = [connection.recv(65536)]
        self.assertIn(b"200 OK", heard[0])
        return connection, heard

    def read_to_the_end(self, connection, heard):
        connection.settimeout(5)  # a connection that stays open fails here
        while True:
            part = connection.recv(65536)
            if not part:
                return b"".join(heard).decode()
            heard.append(part)

    def renew(self):
        self.assertEqual(self.call("POST", "/api/new-key", {})[0], 200)
        self.info = json.loads((self.project / ".claude" / "board" / "server.json").read_text())

    def waiter(self, session="home"):
        process = subprocess.Popen([sys.executable, str(SKILL / "board.py"), "--project", str(self.project), "wait", "--session", session], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env=dict(os.environ, RIVER_BOARD_RECONNECT_SECONDS="0.2"))
        self.processes.append(process)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stderr.close)
        return process

    def listens(self, session="home"):
        return wait_until(lambda: session in self.call("GET", "/api/ping")[1].get("sessions", []), 10, 0.02)

    def reply(self, name):
        status, answer = self.write({"op": "set", "collection": "items", "doc_id": name, "data": {"stream": "w1", "kind": "question", "askedBy": "you", "title": name, "reply": name, "status": "answered", "repliedAt": utc_in(0)}})
        self.assertEqual(status, 200, answer)

    def test_every_connection_with_the_old_token_ends(self):
        self.board()
        listening = [self.listen("page"), self.listen("waiter", "spy"), self.listen("phone")]
        self.renew()
        self.assertEqual(self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"news": "Written later"}})[0], 200)
        for connection, heard in listening:
            self.assertNotIn("Written later", self.read_to_the_end(connection, heard))
        ping = self.call("GET", "/api/ping")[1]
        self.assertEqual((ping["pages"], ping["waiters"]), (0, 0))

    def test_a_waiter_goes_on_and_wakes_with_a_reply_of_that_very_moment(self):
        self.board()
        for turn in range(8):
            waiter = self.waiter()
            self.assertTrue(self.listens())
            old = dict(self.info)
            name = "reply" + str(turn)
            if turn % 2:  # the reply goes out just before the token changes, or just after
                self.reply(name)
                self.info = old
                self.renew()
            else:
                self.renew()
                self.reply(name)
            said, wrong = waiter.communicate(timeout=20)
            self.assertEqual((waiter.returncode, name in said, wrong), (0, True, ""), said)
            self.write({"op": "update", "collection": "items", "doc_id": name, "data": {"status": "closed"}})
        waiter = self.waiter()
        self.assertTrue(self.listens())
        self.renew()
        time.sleep(0.5)
        self.assertTrue(self.listens())  # with nothing to read it listens on, and a reply later wakes it
        self.reply("later")
        said, wrong = waiter.communicate(timeout=20)
        self.assertEqual((waiter.returncode, "later" in said, wrong), (0, True, ""), said)

    def test_a_command_under_way_goes_on_with_the_new_token(self):
        self.board()
        server = board.read_server_file(self.project)
        self.renew()
        self.assertEqual(board.get_doc(server, "streams", "w1")["data"]["title"], CARD)
        self.assertEqual(server["token"], self.info["token"])
        self.assertEqual(board.request({"port": server["port"], "token": "x"}, "GET", "/api/ping")[0], 403)  # a token of nowhere is tried once

    def test_a_key_that_works_once_ends_too(self):
        self.board()
        way = self.call("POST", "/api/key", {"file": True})[1]
        self.renew()
        self.assertEqual((self.shows(way["key"])[0], Path(way["file"]).exists()), (403, False))

    def test_an_address_of_a_file_ends_too(self):
        self.board()
        (self.project / "notes.md").write_text("Of the shop")
        address = self.call("POST", "/api/files/open", {"page": True, "path": "notes.md"}, headers={"Origin": self.home[:-1]})[1]["address"]
        self.assertEqual(self.ask("GET", address + "/content")[0], 200)
        self.renew()
        status, _, text = self.ask("GET", address + "/content")
        self.assertEqual((status, "Of the shop" in text), (404, False))

    def test_no_text_that_is_kept_or_shared_holds_the_token_or_the_pages_key(self):
        self.board()
        for _ in range(2):
            for secret in (self.info["token"], self.key()):
                status, answer = self.call("POST", "/api/knowledge", {"page": True, "action": "save", "fields": {"title": "Way in", "description": "How the board opens", "text": "It is " + secret, "tags": "shop", "kind": "finding", "scope": "workspace"}},
                                           headers={"Origin": self.home[:-1]})
                self.assertGreaterEqual(status, 400, answer)
                self.assertIn("looks like it holds", answer["error"])
            self.renew()

    def test_a_start_clears_the_files_of_a_server_that_was_killed(self):
        folder = self.board_home if sys.platform == "darwin" else self.project / ".claude" / "board"
        folder.mkdir(parents=True, exist_ok=True)
        old = folder / "board-open-old.html"
        old.write_text("")
        os.utime(old, (time.time() - 500, time.time() - 500))
        self.start_server()
        self.assertFalse(old.exists())

    def test_a_board_whose_port_was_taken_has_a_new_token_and_opens(self):
        self.board()
        before, key = dict(self.info), self.key()
        self.processes[-1].terminate()
        self.processes[-1].wait()
        stranger = socket.create_server(("127.0.0.1", before["port"]))
        self.addCleanup(stranger.close)
        self.start_server()
        self.assertNotEqual(self.info["port"], before["port"])
        self.assertEqual([self.shows(key)[0], self.call("GET", "/api/ping", token=before["token"])[0], self.shows(self.key())[0]], [403, 403, 200])
        said, opened = self.start()
        self.assertEqual((said, len(opened)), (self.home + OPENED, 1))

    def test_a_hook_goes_on(self):
        self.board()
        self.renew()
        started = datetime.now(timezone.utc) - timedelta(minutes=5)
        self.write({"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "w1", "who": "claude", "kind": "update", "text": "On it", "at": utc_in(-60), "sid": test_turns.SID, "sidAt": utc_in(-60)}})
        transcript = self.project / "transcript.jsonl"
        transcript.write_text("\n".join(test_turns.lines_of(test_turns.transcript(test_turns.iso(started)))) + "\n")
        hook = {"session_id": test_turns.SID, "transcript_path": str(transcript), "cwd": str(self.project), "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": "Part two."}
        done = subprocess.run([sys.executable, str(test_turns.HOOKS), "stop"], input=json.dumps(hook), capture_output=True, text=True, timeout=20, cwd=self.project, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project)))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(len(self.call("GET", "/api/turns?stream=w1")[1]["turns"]), 1)


class AgentAtWorkTest(test_driver_0420.DriverTest):
    def test_an_agent_in_a_turn_goes_on_with_its_commands_and_hooks(self):
        self.server.files = board_files.Files(self.store, self.project, self.store.driver.trust)
        self.plan([{"until": "go"}, {"board": ["--project", str(self.project), "update", "streams", "card", "--data", '{"summary": "From the turn"}']}, {"say": "Done now."}], [{"say": "The next."}])
        note = self.note("Go")
        self.assertTrue(wait_until(lambda: self.log("prompt"), 10))
        self.assertEqual(self.call("POST", "/api/new-key", {}, token="token")[0], 200)
        self.assertNotEqual(self.server.token, "token")
        self.flag("go")
        self.closed(note)
        self.assertEqual([(entry["code"], entry["error"]) for entry in self.log("board")], [(0, "")])
        self.assertEqual((self.lines()[-1]["text"], self.store.get("streams", "card")["data"]["summary"]), ("Done now.", "From the turn"))
        self.closed(self.note("And now?"))
        self.assertEqual(self.lines()[-1]["text"], "The next.")

    def test_a_stream_that_opens_while_the_token_changes_ends(self):
        self.server.files = board_files.Files(self.store, self.project, self.store.driver.trust)
        opens = self.store.open_stream

        def late(*arguments):
            self.server.new_token()
            return opens(*arguments)
        with mock.patch.object(self.store, "open_stream", late):
            connection = http.client.HTTPConnection("127.0.0.1", self.info["port"], timeout=5)
            connection.request("GET", "/events?role=waiter&session=spy&token=token")
            connection.getresponse().read()  # it comes to its end: else this fails after 5 seconds
            connection.close()
        self.assertEqual(self.store.count("waiter"), 0)


@unittest.skipUnless(CHROME, "needs Chrome to open the page")
class PageTest(KeyCase):
    def setUp(self):
        super().setUp()
        self.profile = Path(tempfile.mkdtemp(prefix="board-key-chrome-"))
        self.addCleanup(shutil.rmtree, self.profile, ignore_errors=True)
        self.browser = Browser(self.profile)
        self.addCleanup(lambda: self.browser.close())

    def until(self, page, script, seconds=20):
        def look():
            try:
                return self.browser.run(page, "try { return !!(" + script + "); } catch (e) { return false; }")
            except AssertionError as error:
                if "navigated or closed" not in str(error):
                    raise
                return False  # the page went on to its next address just then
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

    def words(self, page):
        return self.browser.run(page, "return document.body.innerText;")

    def test_after_a_new_key_the_other_tabs_of_the_browser_load_again(self):
        self.board()
        second = self.let_in()
        typing, window = self.browser.open(self.home), self.browser.open(self.home + "watch?session=home")
        self.until(typing, LOADED)
        self.until(window, "typeof ended !== 'undefined' && !ended")
        for page in (second, typing, window):
            self.browser.run(page, "window.before = true;")
        self.browser.run(typing, "openNewForm && openNewForm(); const box = document.querySelector('#newForm textarea, #newForm input'); box.value = 'Half typed'; box.dispatchEvent(new Event('input', { bubbles: true }));")
        opened = self.start("--new-key")[1][0]
        self.info = json.loads((self.project / ".claude" / "board" / "server.json").read_text())
        self.until(second, "document.getElementById('err').textContent.startsWith('The key of this page has ended')")
        self.until(self.browser.open(opened), LOADED)
        self.until(second, "!window.before && " + LOADED)
        self.until(window, "!window.before && typeof ended !== 'undefined' && !ended")
        self.until(typing, "window.before && state.error === KEY_NEW")  # it keeps what the person typed
        self.browser.run(typing, "const box = document.querySelector('#newForm textarea, #newForm input'); box.value = ''; box.dispatchEvent(new Event('input', { bubbles: true })); box.blur(); document.getElementById('newForm').hidden = true;")
        self.until(typing, "!window.before && " + LOADED)

    def test_after_a_new_key_a_page_in_another_browser_says_what_to_do(self):
        self.board()
        page = self.let_in()
        self.start("--new-key")  # its file opens elsewhere
        self.until(page, "state.error === KEY_ENDED && document.getElementById('err').textContent.includes('start --link')")
        self.browser.run(page, "fail(new Error('wrong token'));")
        self.assertIn("The key of this page has ended", self.words(page))
        time.sleep(2)
        self.assertEqual(self.browser.run(page, "return [state.error.startsWith(KEY_ENDED), !document.getElementById('err').hidden];"), [True, True])
        window = self.browser.open(self.home + "watch?session=home")
        self.is_shut(window)

    def test_a_browser_that_keeps_nothing_opens_the_board_each_time(self):
        self.board()
        self.browser.close()
        profile = Path(tempfile.mkdtemp(prefix="board-key-chrome-"))
        self.addCleanup(shutil.rmtree, profile, ignore_errors=True)
        (profile / "Default").mkdir()
        (profile / "Default" / "Preferences").write_text(json.dumps({"profile": {"default_content_setting_values": {"cookies": 2}}}))  # no site data for anybody
        self.browser = Browser(profile)
        for _ in range(2):
            page = self.let_in()
            self.assertEqual(self.browser.run(page, "try { return !!localStorage; } catch (e) { return 'refused'; }"), "refused")
            self.assertEqual(self.browser.run(page, "return location.href;"), self.home)
            self.browser.run(page, "setTimeout(() => location.reload(), 0);")
            self.is_shut(page)
            said = self.words(page)
            self.assertIn("This browser keeps no data of this address", said)
            self.assertNotIn("You do this once", said)

    def test_the_shut_page_says_what_helps(self):
        self.board()
        page = self.browser.open(self.home)
        self.is_shut(page)
        said = self.words(page)
        self.assertEqual([part in said for part in ("You do this once", "/reload-plugins", "keeps no data", "This address was used")], [True, True, False, False])
        address = self.start("--link")[0]
        self.assertEqual(self.shows(address.partition("#key=")[2])[0], 200)
        late = self.browser.open(address)
        self.is_shut(late)
        self.assertIn("This address was used, or is older than two minutes. Ask for a new one.", self.words(late))

    def test_the_shut_page_opens_the_board_once_only(self):
        self.board()
        page = self.browser.open("about:blank")
        self.browser.send("Page.enable", page)
        self.browser.send("Page.addScriptToEvaluateOnNewDocument", page, source="""const real = fetch; let first = true;
window.fetch = (...all) => { if (first) { first = false; window.failed = true; return Promise.reject(new TypeError("away")); } return real(...all); };
const writes = document.write; document.write = function (...all) { window.written = (window.written || 0) + 1; return writes.apply(this, all); };""")
        self.browser.send("Page.navigate", page, url=self.home)
        self.until(page, "window.failed")
        self.let_in()
        self.until(page, LOADED)
        time.sleep(3)  # the second look was to come 2 seconds after the first
        self.assertEqual(self.browser.run(page, "return window.written;"), 1)


if __name__ == "__main__":
    unittest.main()
