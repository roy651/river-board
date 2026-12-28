"""Tests of Open and Show in Finder (0.59.0): which files the board opens and which ways out of the project's folder are closed, the page that
shows a file, the buttons on a card's paths, the Artifacts tab, and what is started to show a file in its folder. The server on its own, and the
board's page and the file's page in headless Chrome. No test starts the computer's own `open`: a stand-in is first on the PATH.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_open_file_0590.py
"""

import http.client
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

from disc_people import Person
from test_board import CHROME, BoardTest, wait_until

import board_files
from board_cards import Refused

TRAP = '</pre></script><script>parent.document.title = "ran"; document.title = "ran"; top.name = "ran"</script><img src=x onerror="document.title=\'ran\'">'


def picture(width=300, height=160):
    """A PNG of one colour."""
    chunk = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + b"\x38\x70\xc4" * width) * height)) + chunk(b"IEND", b"")


def pdf(words):
    """A PDF of one page with these words."""
    drawn = b"BT /F1 24 Tf 40 120 Td (" + words.encode() + b") Tj ET"
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
             b"<< /Length " + str(len(drawn)).encode() + b" >>\nstream\n" + drawn + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(out))
        out += str(number).encode() + b" 0 obj\n" + part + b"\nendobj\n"
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + b"xref\n0 6\n0000000000 65535 f \n" + table + b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n" + str(len(out)).encode() + b"\n%%EOF\n"


class Store:
    """What board_files asks of the board's store: the session record."""

    def __init__(self, *folders):
        self.lock, self.records = threading.RLock(), {"s" + str(n): {"folder": str(folder)} for n, folder in enumerate(folders)}


class FilesCase(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="board-files-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.project, self.outside = self.base / "web-shop", self.base / "outside"
        for folder in (self.project / "out", self.outside):
            folder.mkdir(parents=True)
        self.report = self.put("out/report.md", "# Report\n\nAll orders are in.")
        self.secret = self.outside / "private.md"
        self.secret.write_text("private")
        self.files = board_files.Files(Store(), self.project)

    def put(self, name, text="words"):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def why(self, path, files=None):
        """The reason why a path is not opened, or "opened"."""
        files = files or self.files
        try:
            found = files.find(path)
            os.close(files.open(found))
            return "opened"
        except Refused as refusal:
            return str(refusal)


class WhatMayBeOpenedTest(FilesCase):
    def test_a_file_of_the_project_by_each_way_to_write_it(self):
        for path in ("out/report.md", "./out/report.md", "out/../out/report.md", str(self.report)):
            self.assertEqual((self.why(path), self.files.find(path).real), ("opened", self.report), path)
        with mock.patch.dict(os.environ, {"HOME": str(self.base)}):
            self.assertEqual(self.why("~/web-shop/out/report.md"), "opened")
            self.assertEqual(self.why("~/outside/private.md"), board_files.OUTSIDE)

    def test_no_dots_and_no_absolute_path_lead_out(self):
        for path in ("../outside/private.md", "out/../../outside/private.md", str(self.secret), str(self.project) + "/../outside/private.md", "/etc/hosts.txt", "/", "..", ".",
                     str(self.project), str(self.project) + "-other/a.md", "//" + str(self.secret), "~root/a.md/../../../outside/private.md"):
            self.assertEqual(self.why(path), board_files.OUTSIDE, path)

    def test_a_path_outside_is_refused_without_a_look_at_the_disk(self):
        roots = self.files.roots()
        with mock.patch.object(Path, "resolve", side_effect=AssertionError("looked")), mock.patch.object(os, "stat", side_effect=AssertionError("looked")), mock.patch.object(os, "lstat", side_effect=AssertionError("looked")):
            for path in (str(self.secret), "../outside/none.md", "//server.example.com/share/a.md"):
                with self.assertRaises(Refused):
                    self.files.find(path, roots)

    def test_a_link_out_is_not_followed_and_a_link_inside_is(self):
        (self.project / "out/away.md").symlink_to(self.secret)
        (self.project / "away").symlink_to(self.outside)
        (self.project / "out/same.md").symlink_to(self.report)
        (self.project / "round.md").symlink_to(self.project / "round.md")
        self.assertEqual(self.why("out/away.md"), board_files.OUTSIDE)
        self.assertEqual(self.why("away/private.md"), board_files.OUTSIDE)
        self.assertEqual((self.why("out/same.md"), self.files.find("out/same.md").real), ("opened", self.report))
        self.assertEqual(self.why("round.md"), "It cannot be read.")

    def test_a_link_that_appears_after_the_look_leads_nowhere(self):
        found = self.files.find("out/report.md")
        self.report.unlink()
        self.report.symlink_to(self.secret)
        with self.assertRaises(Refused):
            self.files.read(found, 100)
        self.report.unlink()
        self.report.write_text("again")
        found = self.files.find("out/report.md")
        # Now a folder on the way becomes a link to one that has a file of the same name.
        (self.outside / "report.md").write_text("private")
        shutil.move(self.project / "out", self.project / "moved")
        (self.project / "out").symlink_to(self.outside)
        with self.assertRaises(Refused):
            self.files.read(found, 100)

    def test_a_pipe_that_appears_after_the_look_does_not_hold_the_server(self):
        found = self.files.find("out/report.md")
        self.report.unlink()
        os.mkfifo(self.report)
        began = time.monotonic()
        with self.assertRaises(Refused):
            self.files.read(found, 100)
        self.assertLess(time.monotonic() - began, 2)

    def test_only_a_plain_file_of_this_user(self):
        (self.project / "folder.md").mkdir()
        os.mkfifo(self.project / "pipe.md")
        self.assertEqual([self.why("folder.md"), self.why("pipe.md")], ["It is not a file."] * 2)
        self.assertEqual(self.why("out/none.md"), str(board_files.Gone()))
        self.assertEqual(self.why("out/report.md/none.md"), str(board_files.Gone()))
        with mock.patch.object(os, "geteuid", return_value=os.geteuid() + 1):
            self.assertIn("another user", self.why("out/report.md"))
        self.report.chmod(0)
        if os.geteuid():  # root reads it all the same
            self.assertEqual(self.why("out/report.md"), "It cannot be read.")

    def test_names_that_hold_secrets_in_any_letter_case(self):
        refused = [".env", ".env.local", "out/.ENV", "prod.env", "server.pem", "Server.PEM", "deploy.key", "id_ed25519", "ID_rsa.txt", "api_key.txt", "apiKey.json", "access-token.txt", "secrets.yaml", "secrets.prod.yaml",
                   "Password.md", ".ssh/config.txt", "credentials.json", ".aws/config.ini", ".npmrc", "shop.p12", ".env.d/shop.md"]
        for name in refused:
            self.put(name)
            self.assertEqual(self.why(name), board_files.SECRET, name)
        for name in ("key_findings.md", "monkey.md", "keyboard.md", "environment.md", "tokenizer.py", "video_1.md", "secretary.txt"):
            self.put(name)
            self.assertEqual(self.why(name), "opened", name)

    def test_a_link_with_a_plain_name_to_a_secret_and_the_other_way(self):
        self.put(".env")
        (self.project / "plain.md").symlink_to(self.project / ".env")
        (self.project / "deploy.key").symlink_to(self.report)
        self.assertEqual([self.why("plain.md"), self.why("deploy.key")], [board_files.SECRET] * 2)

    def test_nothing_of_git_and_of_the_board_but_its_attachments(self):
        for name in (".git/config.txt", ".GIT/notes.md", "sub/.git/notes.md", ".claude/board/server.json", ".Claude/Board/server.json", ".claude/board/data/items/a.json", "sub/.claude/board/server.json"):
            self.put(name)
            self.assertIn("own, so River Board does not open it", self.why(name), name)
            with self.assertRaises(Refused):  # already at the look, before the file is opened
                self.files.find(name)
        self.put(".claude/board/attachments/a1.png", picture())
        self.put(".claude/notes.md")
        self.assertEqual([self.why(".claude/board/attachments/a1.png"), self.why(".claude/notes.md")], ["opened"] * 2)
        self.assertIn("board's own", self.why(".claude/board/attachments/../server.json"))

    def test_strange_names(self):
        self.put('out/a "quoted" <b>\'name\'.md')
        self.put("out/two\nlines.md")
        self.put("out/turned\u202emd.exe.md")
        self.assertEqual(self.why('out/a "quoted" <b>\'name\'.md'), "opened")
        for path in ("out/two\nlines.md", "out/turned\u202emd.exe.md", "out/report.md\0", "", None, 5, "a/" * 3000 + "a.md", "out/\udcff.md"):
            self.assertEqual(self.why(path), "Its name has characters that River Board does not open.", repr(path)[:40])

    @unittest.skipUnless(sys.platform == "darwin", "the disk of a Mac does not tell letter cases apart")
    def test_a_project_named_in_another_letter_case(self):
        files = board_files.Files(Store(), str(self.project).replace("web-shop", "Web-Shop"))
        self.assertEqual(files.project, self.project)
        self.assertEqual(self.why("OUT/Report.md", files), "opened")

    def test_the_folder_of_a_session_of_this_board(self):
        (self.outside / ".git").mkdir()
        (self.outside / ".git/a.md").write_text("a")
        files = board_files.Files(Store(self.outside), self.project)
        self.assertEqual([self.why(str(self.secret), files), self.why("../outside/private.md", files)], ["opened"] * 2)
        self.assertIn("git's own", self.why(str(self.outside / ".git/a.md"), files))
        # A session in the home folder, above it, or in a folder that is gone gives nothing.
        with mock.patch.dict(os.environ, {"HOME": str(self.outside)}):
            for folder in (self.outside, self.base, "/", self.base / "gone", "outside", 7):
                self.assertEqual(self.why(str(self.secret), board_files.Files(Store(folder), self.project)), board_files.OUTSIDE, folder)
        # Nor does one inside the board's own folder open that.
        inner = self.outside / ".claude/board/data/items/a.json"
        inner.parent.mkdir(parents=True)
        inner.write_text("a")
        for folder in (inner.parent, inner.parent.parent, inner.parent.parent.parent):
            self.assertEqual(self.why(str(inner), board_files.Files(Store(folder), self.project)), board_files.OUTSIDE)

    def test_a_file_that_grows_is_read_to_the_limit(self):
        path, stop = self.put("grows.log", b"a" * 1000), threading.Event()

        def grow():
            with open(path, "ab") as file:
                while not stop.is_set():
                    file.write(b"a" * 4096)
        writer = threading.Thread(target=grow)
        writer.start()
        try:
            data, is_cut = self.files.read(self.files.find("grows.log"), 100000)
            while not is_cut:
                data, is_cut = self.files.read(self.files.find("grows.log"), 100000)
        finally:
            stop.set()
            writer.join()
        self.assertEqual((len(data), is_cut), (100000, True))


class ShownTest(FilesCase):
    def got(self, path, part="", look=""):
        address = self.files.act("open", {"path": path})["address"]
        headers, body = self.files.get(address + part, look, "http://127.0.0.1:9")
        return headers, body.decode("utf-8", "replace") if headers["Content-Type"].startswith("text/") else body

    def test_the_kinds(self):
        kinds = {"a.md": "markdown", "a.html": "text", "a.svg": "text", "run.sh": "text", "a.png": "picture", "a.JPG": "picture", "a.pdf": "pdf", "a.docx": "other", "a.bin": "other", "a": "other"}
        for name in kinds:
            self.put(name)
        self.assertEqual({name: self.files.find(name).kind for name in kinds}, kinds)
        large = self.put("large.pdf")
        os.truncate(large, board_files.PICTURE_MAX + 1)
        self.assertEqual(self.files.find("large.pdf").kind, "other")
        for name in ("a.docx", "large.pdf"):
            with self.assertRaises(Refused):
                self.files.act("open", {"path": name})

    def test_every_answer_has_its_policy(self):
        self.put("a.html", "<h1>" + TRAP)
        self.put("a.png", picture())
        self.put("a.pdf", pdf("Hello"))
        for path, part, sandbox in (("a.html", "/content", "sandbox;"), ("out/report.md", "/content", "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox;"), ("a.png", "/raw", "sandbox;"), ("a.pdf", "/raw", ""), ("a.html", "", "")):
            headers, _ = self.got(path, part)
            policy = headers["Content-Security-Policy"]
            self.assertTrue(policy.startswith(sandbox + " default-src 'none'" if sandbox else "default-src 'none'"), (path, policy))
            self.assertEqual((headers["X-Content-Type-Options"], headers["Referrer-Policy"], headers["Cache-Control"]), ("nosniff", "no-referrer", "no-store"))
            self.assertIn("frame-ancestors 'none'" if part == "" else "frame-ancestors http://127.0.0.1:9", policy)
            self.assertNotIn("allow-same-origin", policy)
        self.assertNotIn("script-src", self.got("a.html", "/content")[0]["Content-Security-Policy"])

    def test_what_could_run_is_text(self):
        for name in ("a.html", "a.svg", "a.xml", "a.js"):
            self.put(name, TRAP)
            body = self.got(name, "/content")[1]
            self.assertIn("&lt;script&gt;", body)
            self.assertNotIn("<script", body)
            self.assertNotIn("<img", body)
        self.put("trap.md", TRAP)
        body = self.got("trap.md", "/content")[1]
        self.assertEqual((body.count("<script"), body.count("</script>")), (1, 1))

    def test_a_name_is_text_on_the_page(self):
        name = "a<script>1<b>\"'__FACTS__.md"
        self.put(name)
        body = self.got(name)[1]
        self.assertIn("<title>a&lt;script&gt;1&lt;b&gt;&quot;&#x27;__FACTS__.md</title>", body)
        self.assertEqual(body.count("<script"), 1)

    def test_a_long_text_is_cut_with_a_line(self):
        self.put("long.txt", "a" * (board_files.TEXT_MAX - 1) + "\u20ac" + "after")
        self.put("whole.txt", "a" * board_files.TEXT_MAX)
        body = self.got("long.txt", "/content")[1]
        self.assertIn("only its first 2 MB are shown", body)
        self.assertNotIn("after", body[-200:])
        self.assertNotIn("are shown", self.got("whole.txt", "/content")[1])

    def test_the_first_bytes_decide_too(self):
        self.put("a.png", "<svg onload=alert(1)>")
        self.put("b.pdf", "no PDF")
        self.put("c.txt", b"\x7fELF\0\0\0")
        for name in ("a.png", "b.pdf", "c.txt"):
            self.assertIn('"kind": "other"', self.got(name)[1], name)
        for name in ("a.png", "b.pdf"):
            with self.assertRaises(Refused):
                self.got(name, "/raw")
        self.put("windows.txt", "gr\u00fcn".encode("utf-16"))
        self.assertIn("<pre>gr\u00fcn</pre>", self.got("windows.txt", "/content")[1])

    def test_an_address_is_for_one_file_and_for_a_time(self):
        address = self.files.act("open", {"path": "out/report.md"})["address"]
        get = lambda address: self.files.get(address, "", "http://127.0.0.1:9")
        self.assertIn(b"report.md", get(address)[1])
        self.assertNotEqual(address, self.files.act("open", {"path": "out/report.md"})["address"])
        for other in (address + "/../report.md", address + "/raw", address + "x", "/file/", "/file/out/report.md", "/file/" + str(self.report)):
            with self.assertRaises(Refused):
                get(other)
        # The file is looked up again at each use of the address.
        self.report.unlink()
        self.report.symlink_to(self.secret)
        with self.assertRaises(Refused):
            get(address + "/content")
        self.report.unlink()
        self.report.symlink_to(self.put("other.md"))
        with self.assertRaises(Refused):
            get(address + "/content")
        self.report.unlink()
        self.report.write_text("back")
        self.assertIn(b"back", get(address + "/content")[1])
        now = time.monotonic()
        with mock.patch.object(board_files.time, "monotonic", return_value=now + board_files.TICKET_SECONDS + 1), self.assertRaises(Refused):
            get(address)

    def test_the_name_in_a_header_is_encoded(self):
        self.put('out/b "x"; \u20ac.pdf', pdf("The bill"))
        self.assertEqual(self.got('out/b "x"; \u20ac.pdf', "/raw")[0]["Content-Disposition"], "inline; filename*=UTF-8''b%20%22x%22%3B%20%E2%82%AC.pdf")

    def test_old_addresses_go(self):
        first = self.files.act("open", {"path": "out/report.md"})["address"]
        for _ in range(board_files.TICKETS_KEPT):
            self.files.act("open", {"path": "out/report.md"})
        self.assertEqual(len(self.files.tickets), board_files.TICKETS_KEPT)
        with self.assertRaises(Refused):
            self.files.get(first, "", "")

    def test_the_colours_are_only_those_of_the_menu(self):
        self.assertEqual(board_files.look_of("dark.paper.125"), ("dark", "paper", "1.25"))
        self.assertEqual(board_files.look_of('"><script>.x"y.900'), ("system", "slate", "1.0"))

    def test_the_look_says_what_may_be_opened_and_reads_nothing(self):
        self.put("a.docx")
        self.put(".env")
        with mock.patch.object(board_files.Files, "open", side_effect=AssertionError("read")):
            answer = self.files.act("look", {"paths": ["out/report.md", str(self.report), "a.docx", "none.md", ".env", str(self.secret)]})
        self.assertEqual(answer["files"], {"out/report.md": {"path": str(self.report), "kind": "markdown"}, str(self.report): {"path": str(self.report), "kind": "markdown"},
                                           "a.docx": {"path": str(self.project / "a.docx"), "kind": "other"}, ".env": {"why": board_files.SECRET}, str(self.secret): {"why": board_files.OUTSIDE}})
        for wrong in (None, "a.md", [1]):
            with self.assertRaises(Refused):
                self.files.act("look", {"paths": wrong})


class ShowInFinderTest(FilesCase):
    def command(self, platform, path, windows=False):
        with mock.patch.object(sys, "platform", platform), mock.patch.object(board_files.board_platform, "windows", return_value=windows), \
                mock.patch.object(shutil, "which", side_effect=lambda name: "/bin/" + name), mock.patch.dict(os.environ, {"SystemRoot": "C:/Windows"}):
            return board_files.show_command(path)

    def test_the_path_is_one_argument_on_each_system(self):
        path = Path("/web shop/a, $(touch x) 'b'.md")
        self.assertEqual(self.command("darwin", path), ["/bin/open", "-R", str(path)])
        self.assertEqual(self.command("linux", path), ["/bin/xdg-open", "/web shop"])
        self.assertEqual(self.command("win32", path, windows=True), '"C:/Windows/explorer.exe" /select,"' + str(path) + '"')

    def test_nothing_is_started_for_a_dash_or_a_relative_path(self):
        for path in ("-a.md", "--args", "a.md"):
            self.assertIsNone(self.command("darwin", Path(path)))

    def test_what_is_started(self):
        folder = self.base / "programs"
        folder.mkdir()
        for name in ("open", "xdg-open"):
            (folder / name).write_text('#!/bin/sh\nprintf "%s\\n" "$#" "$@" > "' + str(self.base) + '/started"\nexit ${ANSWER:-0}\n')
            (folder / name).chmod(0o755)
        name = "out/$(touch hacked); a 'b' \"c\".docx"
        path = self.put(name)
        with mock.patch.dict(os.environ, {"PATH": str(folder) + os.pathsep + os.environ["PATH"]}):
            self.assertEqual(self.files.act("show", {"path": name}), {"shown": True})
            expected = ["2", "-R", str(path)] if sys.platform == "darwin" else ["1", str(path.parent)]
            self.assertEqual((self.base / "started").read_text().splitlines(), expected)
            (self.base / "started").unlink()
            for refused in (".env", "../outside/private.md", "none.docx"):
                with self.assertRaises(Refused):
                    self.files.act("show", {"path": refused})
            self.assertFalse((self.base / "started").exists())
            with mock.patch.dict(os.environ, {"ANSWER": "1"}), self.assertRaises(Refused):
                self.files.act("show", {"path": name})
        with mock.patch.dict(os.environ, {"PATH": str(self.outside)}), self.assertRaises(Refused):
            self.files.act("show", {"path": name})


class ServerCase(BoardTest):
    def setUp(self):
        super().setUp()
        self.project = self.project.resolve()
        self.started = self.board_home / "started"
        programs = self.board_home / "programs"
        programs.mkdir()
        for name in ("open", "xdg-open"):
            (programs / name).write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "' + str(self.started) + '"\n')
            (programs / name).chmod(0o755)
        path = mock.patch.dict(os.environ, {"PATH": str(programs) + os.pathsep + os.environ["PATH"]})
        path.start()
        self.addCleanup(path.stop)
        self.addCleanup(shutil.rmtree, self.project, ignore_errors=True)
        self.start_server()
        self.own = "http://127.0.0.1:" + str(self.info["port"])

    def put(self, name, text="words"):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path


class OverHttpTest(ServerCase):
    def post(self, path, body, **headers):
        return self.call("POST", path, dict({"page": True}, **body), headers=dict({"Origin": self.own}, **headers))

    def test_only_a_press_on_the_page_opens_a_file(self):
        self.put("a.md", "words of a.md")
        for action, body in (("look", {"paths": ["a.md"]}), ("open", {"path": "a.md"}), ("show", {"path": "a.md"})):
            path = "/api/files/" + action
            self.assertEqual(self.post(path, body)[0], 200, action)
            self.assertEqual(self.call("POST", path, dict(body, page=True))[0], 403, "no Origin")
            self.assertEqual(self.call("POST", path, body, headers={"Origin": self.own})[0], 403, "not from the page")
            self.assertEqual(self.post(path, body, Origin="http://localhost:3000")[0], 403)
            self.assertEqual(self.post(path, body, Origin="null")[0], 403)
            self.assertEqual(self.post(path, body, **{"X-Board-Token": "wrong"})[0], 403)
            self.assertIn(self.call("GET", path + "?path=a.md&paths=a.md")[0], (403, 404))
        self.assertEqual(self.post("/api/files/none", {})[0], 404)

    def raw(self, method, path, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.info["port"], timeout=10)
        connection.request(method, path, body="{}" if method == "POST" else None, headers=headers)
        response = connection.getresponse()
        body = response.read().decode("utf-8", "replace")
        connection.close()
        return response.status, dict(response.getheaders()), body

    def test_the_address_stands_for_one_file_without_the_token(self):
        self.put("a.md", "words of a.md")
        address = self.post("/api/files/open", {"path": "a.md"})[1]["address"]
        status, headers, page = self.raw("GET", address)
        self.assertEqual((status, headers["X-Content-Type-Options"], headers["Cache-Control"]), (200, "nosniff", "no-store"))
        self.assertNotIn(self.info["token"], page + address + json.dumps(headers))
        status, headers, text = self.raw("GET", address + "/content")
        self.assertEqual((status, "words of a.md" in text, self.info["token"] in text), (200, True, False))
        # Nobody else's page gets it, and an address that was not given shows nothing.
        self.assertEqual(self.raw("GET", address, **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.raw("GET", address, **{"Sec-Fetch-Site": "same-site"})[0], 403)
        self.assertEqual(self.raw("GET", address, Host="shop.example.com")[0], 403)
        status, headers, page = self.raw("GET", "/file/" + "a" * 43)
        self.assertEqual((status, headers["Content-Security-Policy"].split(";")[0]), (404, "sandbox"))
        # The ticket opens nothing else of the board, and shows in the folder only from the file's page.
        ticket = address.split("/")[-1]
        self.assertEqual(self.raw("GET", "/api/docs/streams?token=" + ticket)[0], 403)
        self.assertEqual(self.raw("POST", address + "/show")[0], 403)
        self.assertEqual(self.raw("POST", address + "/show", Origin="null")[0], 403)
        self.assertFalse(self.started.exists())
        self.assertEqual(self.raw("POST", address + "/show", Origin=self.own)[0], 200)
        self.assertTrue(self.started.exists())


class Board(Person):
    """The board's page of one test, driven with a real mouse."""

    def __init__(self, case, **size):
        super().__init__(case, case, "the board", **size)

    def go(self, hash=""):
        # The page waits for its font from the web, which is not always there.
        self.browser.send("Network.enable", self.page)
        self.browser.send("Network.setBlockedURLs", self.page, urls=["*://fonts.googleapis.com/*"])
        self.browser.send("Page.navigate", self.page, url=self.case.own + "/" + hash)
        self.until("state.loaded >= 7 && listening.home")

    def file_page(self):
        """The tab that a press opened, as the page to press on."""
        found = []
        self.case.assertTrue(wait_until(lambda: found.extend(self.browser.pages("/file/")) or found, 10), "no tab with a file")
        tab = Board.__new__(Board)
        tab.__dict__.update(self.__dict__, page=found[0], name="the file")
        tab.until("document.readyState === 'complete'")
        return tab

    def frame(self, part):
        """What a script gives in the frame of the file's text, which has an address of its own."""
        targets = []
        self.case.assertTrue(wait_until(lambda: targets.extend(found["targetId"] for found in self.browser.send("Target.getTargets")["targetInfos"] if found["type"] == "iframe" and part in found["url"]) or targets, 10), "no frame")
        return self.browser.attach(targets[0])


def line(id, text, who="claude", at="2026-12-20T10:00:00Z", **more):
    return {"op": "set", "collection": "talk", "doc_id": id, "data": dict({"stream": "w1", "who": who, "kind": "update", "at": at, "text": text}, **more)}


BUTTONS = """return [...document.querySelectorAll(".pathchip")].map(chip => [chip.firstChild.textContent, [...chip.querySelectorAll("button")].map(b => b.textContent), chip.title]);"""


@unittest.skipUnless(CHROME, "needs Chrome to open the page")
class PageTest(ServerCase):
    def lay_out(self, *writes, **card):
        streams = [{"op": "set", "collection": "streams", "doc_id": "w1", "data": dict({"no": 1, "title": "Orders", "state": "idle", "updatedAt": "2026-12-20T09:00:00Z", "readAt": "2027-01-01T00:00:00Z"}, **card)}]
        status, answer = self.write(*streams, *writes)
        self.assertEqual(status, 200, answer)

    def open_card(self, board, tab):
        board.click("#head-w1 .stream-title")
        board.click("#tab-" + tab + "-w1")
        board.until("filesOf.w1 && filesOf.w1.found.size")

    def test_a_press_opens_the_file_in_a_tab_of_its_own(self):
        path = self.put("out/report.md", "# Orders\n\nAll **in**. See [the shop](https://shop.example.com/a) and out/other.md\n\n![x](https://pictures.example.com/a.png)\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```\ncode\n```\n" + TRAP)
        self.lay_out(line("t1", "It is in out/report.md now."))
        board = Board(self)
        self.open_card(board, "talk")
        board.press("Open")
        tab = board.file_page()
        tab.until("document.querySelector('iframe')")
        self.assertEqual(tab.run("return [document.title, document.getElementById('path').textContent, window.opener, document.referrer, [...document.querySelectorAll('button')].map(b => b.textContent)];")[:3],
                         ["report.md", str(path), None])
        self.assertRegex(tab.run("return document.getElementById('when').textContent"), r"^Last changed \d+ \w+ 20\d\d.* UTC$")
        frame = tab.frame("/content")
        shown = lambda: board.browser.run(frame, "return document.getElementById('text') ? [document.querySelector('h4').textContent, document.querySelector('strong').textContent, document.querySelectorAll('td').length, document.querySelector('.codebox pre').textContent.trim(), [...document.querySelectorAll('a')].map(a => a.href), document.querySelectorAll('img, button').length, origin, document.title] : null;")
        self.assertTrue(wait_until(shown, 10))
        heading, bold, cells, code, links, others, origin, title = shown()
        self.assertEqual((heading, bold, cells, code, links, others, origin, title), ("Orders", "in", 2, "code", ["https://shop.example.com/a", "https://pictures.example.com/a.png"], 0, "null", "The file's text"))
        self.assertIn("<script>parent", board.browser.run(frame, "return document.body.innerText"))
        # What runs there cannot reach the board, or anything else.
        reached = board.browser.run(frame, """const tried = async (what) => { try { return await what(); } catch (e) { return "refused"; } };
return [await tried(async () => (await fetch('""" + self.own + """/')).status), await tried(() => parent.document.title), await tried(() => localStorage.length), await tried(() => { const s = document.createElement("script"); s.textContent = "document.title = 'ran'"; document.body.append(s); return document.title; })];""")
        self.assertEqual(reached, ["refused", "refused", "refused", "The file's text"])
        # Show in Finder on the file's page.
        self.assertFalse(self.started.exists())
        tab.click("#show")
        self.assertTrue(wait_until(self.started.exists, 5))
        self.assertIn(str(path) if sys.platform == "darwin" else str(path.parent), self.started.read_text())

    def test_html_and_its_kin_run_nothing(self):
        for name in ("page.html", "drawing.svg"):
            self.put(name, '<svg xmlns="http://www.w3.org/2000/svg" onload="document.title=1"></svg>' + TRAP)
        self.lay_out(line("t1", "See ./page.html"))
        board = Board(self)
        self.open_card(board, "talk")
        board.press("Open")
        tab = board.file_page()
        frame = tab.frame("/content")
        read = lambda: board.browser.run(frame, "return document.querySelector('pre') ? [document.title, document.scripts.length, document.querySelectorAll('svg, img').length, document.querySelector('pre').textContent.includes('</script>')] : null;")
        self.assertTrue(wait_until(read, 10))
        self.assertEqual(read(), ["The file's text", 0, 0, True])
        self.assertEqual(tab.run("return [document.title, window.name]"), ["page.html", ""])

    def test_a_picture_and_a_pdf(self):
        self.put("out/shop_1.png", picture())
        self.put("out/bill_1.pdf", pdf("The bill"))
        self.lay_out(line("t1", "A picture: out/shop_1.png"), line("t2", "And out/bill_1.pdf", at="2026-12-20T11:00:00Z"))
        board = Board(self)
        self.open_card(board, "talk")
        board.click('([...document.querySelectorAll(".pathchip")].find(c => c.textContent.includes(".png")).querySelector("button"))')
        tab = board.file_page()
        tab.until("document.querySelector('img') && document.querySelector('img').naturalWidth === 300")
        board.browser.send("Target.closeTarget", targetId=next(t["targetId"] for t in board.browser.send("Target.getTargets")["targetInfos"] if "/file/" in t["url"] and t["type"] == "page"))
        board.until("document.visibilityState")
        board.click('([...document.querySelectorAll(".pathchip")].find(c => c.textContent.includes(".pdf")).querySelector("button"))')
        self.assertTrue(wait_until(lambda: len([t for t in board.browser.send("Target.getTargets")["targetInfos"] if "/file/" in t["url"]]) > 0, 10))

    def test_which_paths_get_a_button(self):
        self.put("own.md".replace("own", "own-1"))
        self.put("sheet-1.xlsx")
        self.put(".env")
        self.put("theirs-1.md")
        item = lambda id, **data: {"op": "set", "collection": "items", "doc_id": id, "data": dict({"stream": "w1", "kind": "question", "status": "closed", "title": "One", "at": "2026-12-19T10:00:00Z"}, **data)}
        self.lay_out(line("t1", "See own-1.md, sheet-1.xlsx, none-1.md and /etc/hosts.txt"),
                     line("t2", "Look at own-1.md and theirs-1.md", who="team", kind="note", by={"id": "avery", "name": "Avery"}),
                     line("t3", "Look at own-1.md too", who="you", kind="note", at="2026-12-20T12:00:00Z"),
                     line("t4", "Started tracking: own-1.md", who="you", kind="click", at="2026-12-20T13:00:00Z"),
                     item("note-a", kind="team", askedBy="team", by={"id": "avery", "name": "Avery"}, title="From Avery: own-1.md", blocks=[{"t": "p", "v": "Look at own-1.md and theirs-1.md"}], status="open"),
                     item("q1", title="Is own-1.md right?", askedBy="claude", blocks=[{"t": "p", "v": "In own-1.md"}, {"t": "code", "v": "cat own-1.md"}], status="open"))
        board = Board(self)
        asked = []
        board.run("const look = window.board.files.look; window.asked = []; window.board.files.look = (paths) => { asked.push(paths); return look(paths); };")
        self.open_card(board, "talk")
        board.until("document.querySelector('.pathchip button[id]')")
        shown = board.run("""return [...document.querySelectorAll("#talk-w1 .pinrow")].map(row => [row.id.split("-").pop(), [...row.querySelectorAll(".pathchip")].map(chip => [chip.firstChild.textContent, chip.querySelectorAll("button").length === 2 ? chip.querySelector("button").textContent : "", !!chip.title])]);""")
        show = board_files.show_words()
        self.assertEqual({row: chips for row, chips in shown if chips}, {"tt4": [["own-1.md", "", False]], "tt3": [["own-1.md", "Open", False]], "tt2": [["own-1.md", "", False], ["theirs-1.md", "", False]],
                                         "tt1": [["own-1.md", "Open", False], ["sheet-1.xlsx", show, False], ["none-1.md", "", False], ["/etc/hosts.txt", "", True]]})
        # One request, without what only the teammate named.
        asked = board.run("return window.asked")
        self.assertEqual((len(asked), sorted(set(asked[0]))), (1, ["/etc/hosts.txt", "none-1.md", "own-1.md", "sheet-1.xlsx"]))
        board.click("#tab-needs-w1")
        needs = board.run("""return [...document.querySelectorAll(".item")].map(item => [item.id, [...item.querySelectorAll(".pathchip")].map(chip => chip.querySelectorAll("button").length)]);""")
        self.assertEqual(dict(needs), {"src-w1-inote-a": [1, 1, 1], "src-w1-iq1": [2, 2]})
        # A press on the button of a file that is no text shows it in its folder, and opens no tab.
        board.click("#tab-talk-w1")
        board.press(show)
        self.assertTrue(wait_until(self.started.exists, 5))
        self.assertEqual(board.browser.pages("/file/"), [])

    def test_a_path_between_backticks(self):
        for name in ("out/report.md", "out/two words.md", "Order checks.md", "README.md", "out/gr\u00fcn.md", ".env.py", "theirs-1.md"):
            self.put(name)
        own = {"out/report.md": "Open", str(self.project / "out/report.md"): "Open", "out/two words.md": "Open", "Order checks.md": "Open", "README.md": "Open", "out/gr\u00fcn.md": "Open",
               "out/none.md": "", "./none.py": "", "/etc/hosts.txt": "", "out/.env.py": ""}
        code = ["cat out/report.md", "python3 out/none.py --all", "./run.sh out/report.md", "/usr/bin/cat out/report.md", "console.log", "none.md", "out/none two.md", "out/report", "out/*.md", "a=out/report.md", "$HOME/a.md",
                "out/report.md:12", "out/report.md,out/none.md", ".md", "-o/a.md", "https://shop.example.com/a.md", "shop.example.com/a.md"]
        ticks = lambda names: ", ".join("`" + name + "`" for name in names)
        self.lay_out(line("t1", "Own: " + ticks(own)), line("t2", "Code: " + ticks(code) + "\n\n```\nout/report.md\n`out/report.md`\n```"),
                     line("t3", "Theirs: `out/report.md` and `theirs-1.md`", who="team", kind="note", by={"id": "avery", "name": "Avery"}),
                     blocks=[{"t": "p", "v": "See `out/report.md`."}, {"t": "code", "v": "`out/report.md`"}])
        board = Board(self)
        board.run("const look = window.board.files.look; window.asked = []; window.board.files.look = (paths) => { asked.push(paths); return look(paths); };")
        self.open_card(board, "talk")
        board.until("document.querySelectorAll('.pathchip button[id]').length === 6")
        read = """const row = document.getElementById(ID); return [[...row.querySelectorAll(".pathchip")].map(chip => [chip.firstChild.textContent, [...chip.querySelectorAll("button")].map(b => b.textContent).join(" ")]), [...row.querySelectorAll("code.inline")].map(c => c.textContent)];"""
        chips, left = board.run(read.replace("ID", "'src-w1-tt1'"))
        self.assertEqual((dict(chips), left), ({path: (word + " Copy path").strip() for path, word in own.items()}, []))
        self.assertEqual(board.run(read.replace("ID", "'src-w1-tt2'")), [[], code])
        self.assertEqual(board.run(read.replace("ID", "'src-w1-tt3'")), [[], ["out/report.md", "theirs-1.md"]])
        # One request, without what only the teammate named.
        asked = board.run("return window.asked")
        self.assertEqual((len(asked), "theirs-1.md" in asked[0], "out/report.md" in asked[0]), (1, False, True))
        # The same file under two names is one thing on the Artifacts tab.
        board.click("#tab-artifacts-w1")
        names = board.run("return [...document.querySelectorAll('.things .pathchip code')].map(c => c.textContent)")
        self.assertEqual((len(names), "Order checks.md" in names), (5, True))
        board.click("#tab-updates-w1")
        self.assertEqual(board.run("return [document.querySelectorAll('.blocks .pathchip').length, document.querySelectorAll('.blocks .codebox .pathchip').length]"), [1, 0])
        board.press("Open")
        self.assertEqual(board.file_page().run("return document.title"), "report.md")

    def test_a_file_that_went_away_says_so_at_the_press(self):
        path = self.put("own-1.md")
        self.lay_out(line("t1", "See own-1.md"))
        board = Board(self)
        self.open_card(board, "talk")
        path.unlink()
        board.press("Open")
        board.until("document.querySelector('.pathchip .err')")
        self.assertEqual(board.run("return document.querySelector('.pathchip .err').textContent"), "The file is not there any more.")
        self.assertEqual(board.browser.pages("/file/"), [])

    def test_the_artifacts_tab_and_the_split_view(self):
        for n in range(13):
            self.put("src/part_%02d.py" % n)
        self.lay_out(*[line("t%02d" % n, "Wrote src/part_%02d.py" % n, at="2026-12-20T10:%02d:00Z" % n) for n in range(13)],
                     line("t50", "Again " + str(self.project / "src/part_12.py") + " and none-1.md", at="2026-12-20T11:00:00Z"),
                     line("t51", "From Avery src/part_00.py", who="team", kind="note", by={"id": "avery", "name": "Avery"}, at="2026-12-20T08:00:00Z"))
        board = Board(self)
        board.run('setView("split");')
        board.until("document.querySelector('#tab-artifacts-w1')")
        board.click("#tab-artifacts-w1")
        read = """return [...document.querySelectorAll(".things")].map(list => [(list.closest("details") ? list.closest("details").querySelector("summary") : list.previousElementSibling).textContent,
  [...list.children].map(li => [li.querySelector(".pathchip code").textContent, li.querySelector(".pathchip button").textContent, li.querySelector(".wait").textContent])]);"""
        board.until("document.querySelectorAll('.things').length === 2")
        files, more = board.run(read)
        self.assertEqual((files[0], len(files[1]), more[0], [row[0] for row in more[1]]), ("Files and pictures", 10, "More files (3)", ["src/part_02.py", "src/part_01.py", "src/part_00.py"]))
        self.assertEqual(files[1][0], ["src/part_12.py", "Open", "Claude \u00b7 12-20 10:12 UTC \u00b7 in the chat"])
        self.assertEqual(more[1][2][2], "Claude \u00b7 12-20 10:00 UTC \u00b7 in the chat")
        self.assertEqual(board.run("return document.querySelector('#tab-artifacts-w1 .n').textContent"), "13")
        board.click('(document.querySelector(".things .pathchip button"))')
        self.assertEqual(board.file_page().run("return document.title"), "part_12.py")

    def test_two_hundred_paths_on_a_card(self):
        for n in range(200):
            self.put("src/part_%03d.py" % n)
        self.lay_out(blocks=[{"t": "list", "v": ["Wrote src/part_%03d.py" % n for n in range(200)]}])
        board = Board(self)
        took = board.run("""const look = window.board.files.look; let asked = 0; window.board.files.look = async (paths) => { asked++; const from = performance.now(); const answer = await look(paths); window.lookTook = performance.now() - from; return answer; };
tabs.w1 = "updates"; expanded.w1 = true; const from = performance.now(); render(); const drawn = performance.now() - from;
while (document.querySelectorAll(".pathchip button[id]").length < 200) await new Promise(done => setTimeout(done, 5));
const all = performance.now() - from, again = performance.now(); render(); return { drawn, lookTook, all, again: performance.now() - again, asked };""")
        print("200 paths, in ms:", {key: round(value, 1) for key, value in took.items()}, file=sys.stderr)
        self.assertEqual(took["asked"], 1)
        self.assertLess(took["lookTook"], 1500)


if __name__ == "__main__":
    unittest.main()
