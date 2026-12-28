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
import board_trust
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
        kept = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.base / "kept")})
        kept.start()
        self.addCleanup(kept.stop)
        self.report = self.put("out/report.md", "# Report\n\nAll orders are in.")
        self.secret = self.outside / "private.md"
        self.secret.write_text("private")
        self.files = self.board()

    def board(self, *folders, project=None):
        """The board as it is after a start, with sessions in these folders."""
        project = project or self.project
        return board_files.Files(Store(*folders), project, board_trust.Trust(project))

    def allowed(self, folder, path, project=None):
        """The board once the person said yes to the folder of this file."""
        files = self.board(folder, project=project)
        files.act("allow", {"path": str(path), "folder": str(folder)})
        return files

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
        folders = self.files.folders()
        with mock.patch.object(Path, "resolve", side_effect=AssertionError("looked")), mock.patch.object(os, "stat", side_effect=AssertionError("looked")), mock.patch.object(os, "lstat", side_effect=AssertionError("looked")):
            for path in (str(self.secret), "../outside/none.md", "//server.example.com/share/a.md"):
                with self.assertRaises(Refused):
                    self.files.find(path, folders)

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
        refused = """.env .env.local out/.ENV prod.env .env.d/shop.md server.pem Server.PEM deploy.key id_ed25519 ID_rsa.txt id_ed25519_sk.pub .ssh/config.txt .aws/config.ini .npmrc shop.p12 secrets/shop.md
            api_key.txt apiKey.json access-token.txt secrets.yaml secrets.prod.yaml Password.txt credentials.json client_secret_123.apps.example.com.json credentials-prod.json secrets-prod.yaml
            secrets_backup.txt token_2026.txt password-list.txt passwords2.txt key1.txt apikeys.txt APIKey.txt privatekey.txt accesstoken.json oauth_creds.json service-account.json gh/hosts.yml
            kubeconfig.yaml terraform.tfvars.json .dockercfg.json .claude.json .vault-pass.txt credentials server.key.txt""".split()
        for name in refused:
            self.put(name)
            self.assertEqual(self.why(name), board_files.SECRET, name)
        opened = """key_findings.md key_findings.txt monkey.md monkey.txt keyboard.md environment.md tokenizer.py video_1.md hosts.yml tokens.css design-tokens.json token.py keys.md primary-key.sql foreign_key.sql
            sort-key.ts password.tsx forgot-password.html id_mapping.py id_cards.md .env.example credentials.md src/token/orders.csv""".split()
        for name in opened:
            self.put(name)
            self.assertEqual(self.why(name), "opened", name)

    def test_a_link_with_a_plain_name_to_a_secret_and_the_other_way(self):
        self.put(".env")
        (self.project / "plain.md").symlink_to(self.project / ".env")
        (self.project / "deploy.key").symlink_to(self.report)
        self.assertEqual([self.why("plain.md"), self.why("deploy.key")], [board_files.SECRET] * 2)
        # The look says so already, and does not offer what the read would refuse.
        self.assertEqual(self.files.act("look", {"paths": ["plain.md"]})["files"], {"plain.md": {"why": board_files.SECRET}})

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
        files = self.board(project=str(self.project).replace("web-shop", "Web-Shop"))
        self.assertEqual(files.project, self.project)
        self.assertEqual(self.why("OUT/Report.md", files), "opened")

    def test_an_accent_written_in_two_ways(self):
        project = self.base / "cafe\u0301"
        project.mkdir()
        (project / "a.md").write_text("a")
        files = self.board(project=project)
        self.assertEqual([self.why(str(self.base) + "/caf\u00e9/a.md", files), self.why(str(project / "a.md"), files)], ["opened"] * 2)

    def test_what_was_opened_is_compared_with_the_path(self):
        """The file is exchanged while it is opened: another file is under the handle than at the path."""
        found, other = self.files.find("out/report.md"), self.put("out/other.md", "other")
        with mock.patch.object(board_files, "walk_open", lambda root, parts: os.open(other, os.O_RDONLY)), mock.patch.object(board_files, "real_path_of", lambda handle, path: self.report):
            with self.assertRaises(Refused):
                self.files.read(found, 100)

    def test_a_project_in_the_folder_of_a_board(self):
        project = self.base / "other/.claude"
        (project / "board/attachments").mkdir(parents=True)
        for name in ("board/server.json", "board/attachments/a.md", "notes.md"):
            (project / name).write_text("x")
        files = self.board(project=project)
        self.assertEqual([self.why(name, files) for name in ("board/server.json", "board/attachments/a.md", "notes.md")], ["It is the board's own, so River Board does not open it.", "opened", "opened"])


class FolderOfASessionTest(FilesCase):
    ASKS = "Its folder is not one that you said yes to. Press Open... on its card."

    def test_a_session_alone_opens_nothing(self):
        files = self.board(self.outside)
        with mock.patch.object(os, "lstat", side_effect=lambda path: self.fail("looked at " + str(path))):
            folders = ([(str(files.project), files.project)], [(str(self.outside), self.outside)])
            with self.assertRaises(board_files.NotAllowed):
                files.find(str(self.secret), folders)
        # The page may ask about the folder. Whether the file is there is not said.
        paths = [str(self.secret), str(self.outside / "none.md"), str(self.outside / "a.xlsx"), str(self.outside / ".env"), str(self.base / "elsewhere.md")]
        self.assertEqual(list(files.act("look", {"paths": paths})["files"].values()),
                         [{"folder": str(self.outside), "kind": "markdown"}] * 2 + [{"folder": str(self.outside), "kind": "other"}, {"why": board_files.SECRET}, {"why": board_files.OUTSIDE}])
        for action in ("open", "show"):
            with self.assertRaises(board_files.NotAllowed):
                files.act(action, {"path": str(self.secret)})

    def test_the_yes_counts_for_this_folder_and_this_board_and_can_be_taken_back(self):
        (self.outside / ".git").mkdir()
        (self.outside / ".git/a.md").write_text("a")
        files = self.allowed(self.outside, self.secret)
        self.assertEqual([self.why(str(self.secret), files), self.why("../outside/private.md", files)], ["opened"] * 2)
        self.assertIn("git's own", self.why(str(self.outside / ".git/a.md"), files))
        # After a new start too, without the session, but not on another board.
        self.assertEqual(self.why(str(self.secret), self.board()), "opened")
        other = self.base / "other-shop"
        other.mkdir()
        self.assertEqual(self.why(str(self.secret), self.board(self.outside, project=other)), self.ASKS)
        # It is kept outside the project, for this person alone.
        [kept] = (self.base / "kept/trust").glob("*.json")
        self.assertEqual((kept.stat().st_mode & 0o777, list(json.loads(kept.read_text())["openFrom"])), (0o600, [str(self.outside)]))
        address = files.act("open", {"path": str(self.secret)})["address"]
        self.assertEqual(files.act("folders", {}), {"folders": [{"folder": str(self.outside), "stands": True}]})
        self.assertEqual(files.act("takeaway", {"folder": str(self.outside)}), {"folders": []})
        self.assertEqual([self.why(str(self.secret), files), self.why(str(self.secret), self.board())], [self.ASKS, board_files.OUTSIDE])
        with self.assertRaises(Refused):
            files.get(address, "", "http://127.0.0.1:9")

    def test_the_yes_is_to_the_folder_that_was_shown(self):
        files = self.board(self.outside)
        for path, folder in ((self.secret, self.base), (self.secret, None), (self.base / "a.md", self.base), (self.report, self.outside)):
            if path == self.report:
                files.act("allow", {"path": str(path), "folder": str(folder)})  # of the project: nothing to say yes to
            else:
                with self.assertRaises(Refused):
                    files.act("allow", {"path": str(path), "folder": folder and str(folder)})
        self.assertEqual(files.act("folders", {}), {"folders": []})

    def test_another_folder_at_its_place_does_not_count(self):
        folder = self.base / "sess"
        folder.mkdir()
        (folder / "private.md").write_text("fine")
        path = str(folder / "private.md")
        files = self.allowed(folder, path)
        self.assertEqual(self.why(path, files), "opened")
        shutil.move(folder, self.base / "moved")
        folder.symlink_to(self.outside)
        self.assertEqual(self.why(path, files), self.ASKS)
        folder.unlink()
        folder.mkdir()
        (folder / "private.md").write_text("another")
        self.assertEqual(self.why(path, files), self.ASKS)
        self.assertEqual(files.act("folders", {}), {"folders": [{"folder": str(folder), "stands": False}]})

    def test_folders_that_cannot_be_allowed(self):
        inner = self.outside / ".claude/board/data/items/a.json"
        inner.parent.mkdir(parents=True)
        inner.write_text("a")
        for folder in (inner.parent, inner.parent.parent, inner.parent.parent.parent):
            self.assertEqual(self.why(str(inner), self.board(folder)), board_files.OUTSIDE)
        # The .claude folder of another project can be one, and its board stays closed.
        self.assertIn("board's own", self.why(str(inner), self.board(self.outside / ".claude")))
        with mock.patch.dict(os.environ, {"HOME": str(self.outside)}):
            for folder in (self.outside, self.base, "/", self.base / "gone", "outside", 7):
                self.assertEqual(self.why(str(self.secret), self.board(folder)), board_files.OUTSIDE, folder)
            (self.base / "way").symlink_to(self.base)
            self.assertTrue(board_files.is_too_wide(self.base / "way"), "the home folder by another way")

    @unittest.skipUnless(sys.platform == "darwin", "a Mac has a second way to its disk")
    def test_the_second_way_to_the_disk_of_a_mac(self):
        self.assertTrue(board_files.is_too_wide(Path("/System/Volumes/Data")))
        self.assertTrue(board_files.is_too_wide(Path("/System/Volumes/Data/Users")) or not str(Path.home()).startswith("/Users"))


class ReadToTheLimitTest(FilesCase):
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
        for path, part, sandbox in (("a.html", "/content", "sandbox;"), ("out/report.md", "/content", "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox;"), ("a.png", "/raw", "sandbox;"), ("a.pdf", "", ""), ("a.html", "", "")):
            headers, _ = self.got(path, part)
            policy = headers["Content-Security-Policy"]
            self.assertTrue(policy.startswith(sandbox + " default-src 'none'" if sandbox else "default-src 'none'"), (path, policy))
            self.assertEqual((headers["X-Content-Type-Options"], headers["Referrer-Policy"], headers["Cache-Control"]), ("nosniff", "no-referrer", "no-store"))
            self.assertIn("frame-ancestors http://127.0.0.1:9" if part == "/content" else "frame-ancestors 'none'", policy)
            self.assertNotIn("allow-same-origin", policy)
        # The page around the file reaches its own file's addresses and nothing else of the board.
        address = self.files.act("open", {"path": "a.html"})["address"]
        policy, here = self.files.get(address, "", "http://127.0.0.1:9")[0]["Content-Security-Policy"].split("; "), "http://127.0.0.1:9" + address
        self.assertEqual([part for part in policy if part.split()[0] in ("connect-src", "img-src", "frame-src")], ["img-src " + here + "/raw", "frame-src " + here + "/content", "connect-src " + here + "/show"])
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
        self.put("c.txt", b"\x7fELF\0\0\0")
        for name in ("a.png", "c.txt"):
            self.assertIn('"kind": "other"', self.got(name)[1], name)
        self.put("b.pdf", "no PDF")
        for name, part in (("a.png", "/raw"), ("b.pdf", "")):
            with self.assertRaises(Refused):
                self.got(name, part)

    def test_a_picture_that_grew_over_the_limit_is_not_sent(self):
        path = self.put("a.png", picture())
        found = self.files.find("a.png")
        with open(path, "ab") as file:
            file.truncate(board_files.PICTURE_MAX + 1)
        with self.assertRaises(Refused):
            self.files.raw(found)

    def test_other_encodings(self):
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
        self.assertEqual(self.got('out/b "x"; \u20ac.pdf', "")[0]["Content-Disposition"], "inline; filename*=UTF-8''b%20%22x%22%3B%20%E2%82%AC.pdf")

    def test_markdown_with_too_many_marks_in_a_line_is_shown_as_written(self):
        self.put("marks.md", "` " * (board_files.TICKS_MAX + 1))
        self.put("fine.md", ("` " * 50 + "\n") * 1000)
        headers, body = self.got("marks.md", "/content")
        self.assertEqual(("<script" in body, "script-src" in headers["Content-Security-Policy"], "too many marks to draw" in body), (False, False, True))
        self.assertIn("<script", self.got("fine.md", "/content")[1])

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
        addresses = [file.pop("address", None) for file in answer["files"].values()]
        self.assertEqual([bool(address) for address in addresses], [True, True, False, False, False])  # a link for what Open shows, and for nothing else
        self.assertEqual(answer["files"], {"out/report.md": {"path": str(self.report), "kind": "markdown"}, str(self.report): {"path": str(self.report), "kind": "markdown"},
                                           "a.docx": {"path": str(self.project / "a.docx"), "kind": "other"}, ".env": {"why": board_files.SECRET}, str(self.secret): {"why": board_files.OUTSIDE}})
        many = ["out/none.md"] * board_files.LOOK_MAX + ["out/report.md"]
        self.assertEqual(self.files.act("look", {"paths": many})["files"], {}, "more than one look takes")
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
            self.put("closed.docx").chmod(0)
            for refused in (".env", "../outside/private.md", "none.docx") + (("closed.docx",) if os.geteuid() else ()):  # one that Open would not open either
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


BUTTONS = """return [...document.querySelectorAll(".pathchip")].map(chip => [chip.firstChild.textContent, [...chip.querySelectorAll("button, a")].map(b => b.textContent), chip.title]);"""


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
        self.assertEqual(tab.run("return [...document.querySelector('iframe').sandbox]"), ["allow-scripts", "allow-popups", "allow-popups-to-escape-sandbox"])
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
        self.assertEqual(tab.run("return [document.querySelector('iframe').getAttribute('sandbox')]"), [""])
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
        board.click('([...document.querySelectorAll(".pathchip")].find(c => c.textContent.includes(".png")).querySelector(".openfile"))')
        tab = board.file_page()
        tab.until("document.querySelector('img') && document.querySelector('img').naturalWidth === 300")
        board.browser.send("Target.closeTarget", targetId=next(t["targetId"] for t in board.browser.send("Target.getTargets")["targetInfos"] if "/file/" in t["url"] and t["type"] == "page"))
        board.until("document.visibilityState")
        board.click('([...document.querySelectorAll(".pathchip")].find(c => c.textContent.includes(".pdf")).querySelector(".openfile"))')
        # A PDF has the tab for itself: a link in it takes the place of nothing of the board's.
        self.assertTrue(wait_until(lambda: any(t["type"] == "page" and t["url"].endswith("/raw/bill_1.pdf") for t in board.browser.send("Target.getTargets")["targetInfos"]), 10))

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
        board.until("document.querySelector('.pathchip .openfile')")
        shown = board.run("""return [...document.querySelectorAll("#talk-w1 .pinrow")].map(row => [row.id.split("-").pop(), [...row.querySelectorAll(".pathchip")].map(chip => [chip.firstChild.textContent, chip.querySelectorAll("button, a").length === 2 ? chip.querySelector(".openfile").textContent : "", !!chip.title])]);""")
        show = board_files.show_words()
        self.assertEqual({row: chips for row, chips in shown if chips}, {"tt4": [["own-1.md", "", False]], "tt3": [["own-1.md", "Open", False]], "tt2": [["own-1.md", "", False], ["theirs-1.md", "", False]],
                                         "tt1": [["own-1.md", "Open", False], ["sheet-1.xlsx", show, False], ["none-1.md", "", False], ["/etc/hosts.txt", "", True]]})
        # One request, without what only the teammate named.
        asked = board.run("return window.asked")
        self.assertEqual((len(asked), sorted(set(asked[0]))), (1, ["/etc/hosts.txt", "none-1.md", "own-1.md", "sheet-1.xlsx"]))
        board.click("#tab-needs-w1")
        needs = board.run("""return [...document.querySelectorAll(".item")].map(item => [item.id, [...item.querySelectorAll(".pathchip")].map(chip => chip.querySelectorAll("button, a").length)]);""")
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
        board.until("document.querySelectorAll('.pathchip .openfile').length === 6")
        read = """const row = document.getElementById(ID); return [[...row.querySelectorAll(".pathchip")].map(chip => [chip.firstChild.textContent, [...chip.querySelectorAll("button, a")].map(b => b.textContent).join(" ")]), [...row.querySelectorAll("code.inline")].map(c => c.textContent)];"""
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

    def test_words_that_can_be_a_teammates(self):
        """Words the board wrote from a teammate's: no button, and not asked for."""
        for n in range(9):
            self.put("theirs-%d.md" % n)
        at = "2026-12-20T10:00:00Z"
        card = lambda id, no, **data: {"op": "set", "collection": "streams", "doc_id": id, "data": dict({"no": no, "title": id, "state": "running", "updatedAt": at, "readAt": at}, **data)}
        item = lambda id, stream, **data: {"op": "set", "collection": "items", "doc_id": id, "data": dict({"stream": stream, "kind": "question", "status": "open", "title": "One", "at": at}, **data)}
        says = lambda n: [{"t": "p", "v": "See theirs-%d.md and `out/theirs-%d.md`" % (n, n)}]
        status, answer = self.restore_write(
            card("w2", 2, blocks=says(1), team={"role": "recipient", "from": {"id": "avery", "name": "Avery"}, "to": []}), card("w3", 3, blocks=says(2), run={"at": at}), card("w4", 4, blocks=says(3), repeat={"by": "server"}), card("w5", 5, blocks=says(4) + [dict(says(5)[0], overview=True)]),
            item("go", "w5", askedBy="claude", goOn=True, title="Go on? theirs-6.md", blocks=says(6)),
            item("w5", "w5", askedBy="you", status="answered", titleBy="Avery", reply="Take this card from the backlog: theirs-7.md", repliedAt=at),
            line("t7", "Take this card from the backlog: theirs-7.md", who="you", kind="note", item="w5", stream="w5"), line("t8", "I made theirs-8.md of it", stream="w2"))
        self.assertEqual(status, 200, answer)
        board = Board(self)
        board.run("const look = window.board.files.look; window.asked = []; window.board.files.look = (paths) => { asked.push(...paths); return look(paths); };")
        board.run("""for (const id of ["w2", "w3", "w4", "w5"]) { expanded[id] = true; tabs[id] = "updates"; } render();""")
        for tab in ("needs", "talk", "updates"):
            board.run("""for (const id of ["w2", "w3", "w4", "w5"]) tabs[id] = "%s"; render();""" % tab)
            board.until("filesOf.w5 && filesOf.w5.found.size && filesOf.w2 && filesOf.w2.found.size")
            buttons = board.run("""return [...document.querySelectorAll(".pathchip .openfile")].map(b => b.closest(".pathchip").firstChild.textContent)""")
            self.assertEqual(buttons, {"needs": [], "talk": ["theirs-8.md"], "updates": ["theirs-4.md"]}[tab])
        self.assertEqual(sorted(set(board.run("return asked"))), ["out/theirs-4.md", "theirs-4.md", "theirs-8.md"])
        self.assertEqual(board.run("return [filesHere({ id: 'a' }), filesHere({ id: 'a', disc: {} })]"), [True, False])

    def test_the_focus_stays_with_its_file_when_a_line_comes(self):
        for n in (1, 2):
            self.put("own-%d.md" % n)
        self.lay_out(line("t1", "See own-1.md"), line("t2", "And own-2.md", at="2026-12-20T09:00:00Z"))
        board = Board(self)
        self.open_card(board, "talk")
        board.until("document.querySelectorAll('.pathchip .openfile').length === 2")
        board.run("document.querySelector('#talk-w1 .pathchip .openfile').focus()")
        focused = "return document.activeElement.title"
        self.assertIn("own-1.md", board.run(focused))
        self.write(line("t3", "Now own-2.md and own-3.md", at="2026-12-20T11:00:00Z"))
        board.until("document.querySelectorAll('.pathchip').length === 4")
        self.assertIn("own-1.md", board.run(focused))
        board.key("Enter")
        self.assertEqual(board.file_page().run("return document.title"), "own-1.md")

    def test_a_card_that_changed_or_is_opened_again_asks_again(self):
        for name in ("monday", "tuesday"):
            self.put("out/" + name + ".md")
        says = lambda name: dict(blocks=[{"t": "p", "v": "The report is out/" + name + ".md"}])
        self.lay_out(**says("monday"))
        board = Board(self)
        self.open_card(board, "updates")
        opens = lambda name: board.until("document.querySelector('.pathchip .openfile') && document.querySelector('.pathchip .openfile').title.includes('" + name + ".md')", 5)
        opens("monday")
        self.lay_out(updatedAt="2026-12-20T09:30:00Z", **says("tuesday"))
        opens("tuesday")
        # A file that is written after it was named: the next line of the agent finds it.
        self.lay_out(updatedAt="2026-12-20T09:40:00Z", **says("friday"))
        board.until("document.querySelector('.pathchip').textContent.includes('friday') && !document.querySelector('.pathchip .openfile')")
        self.put("out/friday.md")
        self.write(line("t1", "Done.", at="2026-12-20T09:50:00Z"))
        opens("friday")
        # And so does opening the card again.
        self.lay_out(updatedAt="2026-12-20T09:55:00Z", **says("sunday"))
        board.until("document.querySelector('.pathchip').textContent.includes('sunday') && !document.querySelector('.pathchip .openfile')")
        self.put("out/sunday.md")
        board.click("#head-w1 .stream-title")
        board.until("!document.querySelector('.pathchip')")
        board.click("#head-w1 .stream-title")
        opens("sunday")

    def test_a_session_in_another_folder(self):
        other = Path(tempfile.mkdtemp(prefix="board-other-")).resolve()
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        (other / "diary-1.md").write_text("dear diary")
        path = str(other / "diary-1.md")
        self.assertEqual(self.call("POST", "/api/seen", {"sid": "0b1e2d3c-1111-4222-8333-444455556666", "event": "prompt", "agent": "claude", "folder": str(other)})[0], 200)
        # The record of a session opens nothing.
        ask = lambda action, **body: self.call("POST", "/api/files/" + action, dict(body, page=True), headers={"Origin": self.own})
        self.assertEqual(ask("open", path=path)[0], 403)
        self.assertEqual(self.call("POST", "/api/files/allow", {"page": True, "path": path, "folder": str(other)})[0], 403)
        self.lay_out(line("t1", "It is in " + path))
        for view in ("stacked", "split"):
            with self.subTest(view=view):
                board = Board(self)
                board.run("setView('%s');" % view)
                if view == "stacked":
                    board.click("#head-w1 .stream-title")
                board.click("#tab-talk-w1")
                board.press("Open...")
                self.assertEqual(board.run("return [document.querySelector('.folderask').getAttribute('role'), document.getElementById('folderwords').textContent, document.activeElement.id]"),
                                 ["alertdialog", "Also open files from " + str(other) + "?", "folderno"])
                board.press("Cancel")
                board.until("!document.querySelector('.folderask')")
                self.assertEqual((ask("open", path=path)[0], board.browser.pages("/file/")), (403, []))
                board.press("Open...")
                board.press("Yes, this folder")
                tab = board.file_page()
                self.assertEqual(tab.run("return document.title"), "diary-1.md")
                board.until("document.querySelector('.pathchip .openfile').textContent === 'Open'")
                # The settings show the folder, with the way back.
                board.browser.send("Target.activateTarget", targetId=next(t["targetId"] for t in board.browser.send("Target.getTargets")["targetInfos"] if t["url"] == self.own + "/"))
                board.click("#cog")
                board.until("!document.getElementById('menuFilesGroup').hidden")
                self.assertEqual(board.run("return document.querySelector('#openFolders .openfolder').textContent"), str(other))
                board.press("Take away")
                board.until("document.getElementById('menuFilesGroup').hidden && document.querySelector('.pathchip .openfile').textContent === 'Open...'")
                self.assertEqual(ask("open", path=path)[0], 403)

    def test_a_redraw_during_the_press_does_not_take_it(self):
        self.put("own-1.md")
        self.lay_out(line("t1", "See own-1.md"))
        board = Board(self)
        self.open_card(board, "talk")
        board.until("document.querySelector('.pathchip .openfile')")
        board.press("Open", during=lambda: board.run("render(); render();"))
        self.assertEqual(board.file_page().run("return document.title"), "own-1.md")

    def test_a_file_that_went_away_says_so_at_the_press(self):
        path = self.put("own-1.md")
        self.lay_out(line("t1", "See own-1.md"))
        board = Board(self)
        self.open_card(board, "talk")
        path.unlink()
        board.press("Open")
        self.assertEqual(board.file_page().run("return [document.title, document.body.textContent, window.opener]"), ["Not opened", "The file is not there any more.", None])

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
  [...list.children].map(li => [li.querySelector(".pathchip code").textContent, li.querySelector(".pathchip .openfile").textContent, li.querySelector(".wait").textContent])]);"""
        board.until("document.querySelectorAll('.things').length === 2")
        files, more = board.run(read)
        self.assertEqual((files[0], len(files[1]), more[0], [row[0] for row in more[1]]), ("Files and pictures", 10, "More files (3)", ["src/part_02.py", "src/part_01.py", "src/part_00.py"]))
        self.assertEqual(files[1][0], ["src/part_12.py", "Open", "Claude \u00b7 12-20 10:12 UTC \u00b7 in the chat"])
        self.assertEqual(more[1][2][2], "Claude \u00b7 12-20 10:00 UTC \u00b7 in the chat")
        self.assertEqual(board.run("return document.querySelector('#tab-artifacts-w1 .n').textContent"), "13")
        board.click('(document.querySelector(".things .pathchip .openfile"))')
        self.assertEqual(board.file_page().run("return document.title"), "part_12.py")

    def test_two_hundred_paths_on_a_card(self):
        for n in range(200):
            self.put("src/part_%03d.py" % n)
        self.lay_out(blocks=[{"t": "list", "v": ["Wrote src/part_%03d.py" % n for n in range(200)]}])
        board = Board(self)
        took = board.run("""const look = window.board.files.look; let asked = 0; window.board.files.look = async (paths) => { asked++; const from = performance.now(); const answer = await look(paths); window.lookTook = performance.now() - from; return answer; };
tabs.w1 = "updates"; expanded.w1 = true; const from = performance.now(); render(); const drawn = performance.now() - from;
while (document.querySelectorAll(".pathchip .openfile").length < 200) await new Promise(done => setTimeout(done, 5));
const all = performance.now() - from, again = performance.now(); render(); return { drawn, lookTook, all, again: performance.now() - again, asked };""")
        print("200 paths, in ms:", {key: round(value, 1) for key, value in took.items()}, file=sys.stderr)
        self.assertEqual(took["asked"], 1)
        self.assertLess(took["lookTook"], 1500)


if __name__ == "__main__":
    unittest.main()
