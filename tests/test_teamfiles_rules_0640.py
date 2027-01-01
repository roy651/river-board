"""Tests of the rules for files in the team's shared folder (board_teamfiles.py): names, pointers, what gets a button, the ways out of the folder that
are closed, that nothing there is written over, and how the folder is found. They run on every system, on Windows through tests/windows/test_teamfiles.py. The folder
is one of the test's own, and nothing starts: the computer's own programs are stand-ins.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_teamfiles_rules_0640.py
"""

import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "board"))
import board_documents as documents  # noqa: E402
import board_files  # noqa: E402
import board_teamfiles as teamfiles  # noqa: E402
import board_trust  # noqa: E402
from board_cards import Refused  # noqa: E402

TEAM, OTHER = "0123456789abcdef", "fedcba9876543210"
WINDOWS = os.name == "nt"
PDF = b"%PDF-1.4\nprices"
FILES_FOR = {"team": "team-1", "folder": TEAM}


RELATION = documents.OFFICE_RELATIONS[0]
MAIN = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}


def relations(*all_of_them):
    """A .rels file. Each: (type, target) or (type, target, "External")."""
    lines = ['<Relationship Id="r%d" Type="%s" Target="%s"%s/>' % (n, one[0] if ":" in one[0] else RELATION + one[0], one[1], ' TargetMode="%s"' % one[2] if len(one) > 2 else "") for n, one in enumerate(all_of_them)]
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="%s">%s</Relationships>' % (documents.RELATIONS, "".join(lines))


def office(ending="docx", uses=(), types=(), main_type=None, parts=(), text="", without=()):
    """A plain Office file, made here, with what a test adds: `uses`, relationships of its document, `types`, (part, content type), and `parts`, (name, content)."""
    main, folder = MAIN[ending], MAIN[ending].split("/")[0]
    overrides = "".join('<Override PartName="/%s" ContentType="%s"/>' % one for one in ((main, main_type or documents.MAIN_TYPES[ending]),) + tuple(types))
    whole = [("[Content_Types].xml", '<Types xmlns="%s"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>%s</Types>' % (documents.TYPES, overrides)),
             ("_rels/.rels", relations(("officeDocument", main))), (main, '<w:document xmlns:w="w">%s</w:document>' % text), (folder + "/_rels/" + main.split("/")[1] + ".rels", relations(("styles", "styles.xml"), *uses))]
    data, named = io.BytesIO(), dict(parts)
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as file, warnings.catch_warnings():
        warnings.simplefilter("ignore")  # a name that is there twice
        for name, content in [(name, named.pop(name, content)) for name, content in whole if name not in without] + [one for one in parts if one[0] not in dict(whole)]:
            file.writestr(name, content)
    return data.getvalue()


class Link:
    """What Folders asks of the board's link to the team."""

    def __init__(self, now=("team files", TEAM), before=(), admin=True):
        named = lambda name, folder_id: {"id": folder_id, "name": name, "link": "https://box.example/s/1", "by": {"id": "alice", "name": "Alice"}, "at": "2026-12-31T14:00:00Z"}
        self.cache_lock, self.store, self.told, self.admin = threading.Lock(), types.SimpleNamespace(lock=threading.RLock()), [], admin
        self.cache = {"folder": {"now": named(*now) if now else None, "before": [named(*one) for one in before]}}

    def permissions(self):
        return {"admin": self.admin, "manager": False}

    def ask_hub(self, method, path, body):
        self.told.append(body)

    def read_roster_now(self):
        pass

    def require_link(self):
        pass

    def team_key(self):
        return "team-1"

    @staticmethod
    def is_press(press_id):
        return isinstance(press_id, str)

    def refuse_secret(self, texts, body):
        self.checked = texts


class FolderCase(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="board-teamfiles-")))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.home, self.shared, self.outside, self.kept = self.base / "home", self.base / "home" / "Box" / "team files", self.base / "outside", self.base / "attachments"
        for folder in (self.shared, self.outside, self.kept):
            folder.mkdir(parents=True)
        self.secret = self.outside / "private.pdf"
        self.secret.write_bytes(PDF)
        self.mark(self.shared)
        for changed in (mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.base / "kept"), "RIVER_BOARD_FOLDER_PLACES": str(self.home / "Box"), "HOME": str(self.home), "USERPROFILE": str(self.home)}),
                        mock.patch.object(teamfiles, "start", side_effect=lambda path: self.started.append(Path(path))),
                        mock.patch.object(board_files, "show", side_effect=lambda found: self.showed.append(Path(found.real)) or {"shown": True}),
                        mock.patch.object(teamfiles.Folders, "ask_window", side_effect=AssertionError("a test opens no window of this computer")),
                        mock.patch.object(teamfiles, "this_month", return_value="2026-12")):
            changed.start()
            self.addCleanup(changed.stop)
        self.started, self.showed = [], []
        self.folders = self.board()

    def board(self, mapped=True, **link):
        folders = teamfiles.Folders(Link(**link), board_trust.Trust(self.base / "web-shop"), self.kept)
        if mapped:
            folders.keep(TEAM, self.shared)
        return folders

    @staticmethod
    def mark(folder, folder_id=TEAM):
        (folder / teamfiles.MARKER).write_text(teamfiles.MARKER_WORDS + folder_id + "\n", encoding="utf-8")

    def lies(self, name, data=PDF, month="2026-12"):
        """Puts a file into the folder as a sync program does, and gives its pointer."""
        path = self.shared / month / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return self.pointer(name, data, month)

    @staticmethod
    def pointer(name, data=PDF, month="2026-12", folder=TEAM):
        return teamfiles.pointer_line("team files", month, name, len(data), folder, teamfiles.checksum(io.BytesIO(data)))

    def chosen(self, name, data=PDF):
        """A file that the person put on a note."""
        file_id = "%020d" % len(list(self.kept.iterdir()))
        (self.kept / file_id).write_bytes(data)
        return {"id": file_id, "name": name}

    def put(self, *files, text="Here they are."):
        return self.folders.put(list(files), {"text": text, "filesFor": FILES_FOR})

    def state(self, line, folders=None):
        return (folders or self.folders).act("look", {"lines": [line]})["lines"].get(line)

    def why(self, act, **body):
        try:
            return self.folders.act(act, body)
        except Refused as refusal:
            return str(refusal)

    def everything(self):
        """Every file under the shared folder and outside, with what it holds."""
        return {str(path.relative_to(self.base)): path.read_bytes() for root in (self.shared, self.outside) for path in root.rglob("*") if path.is_file()}

    def link_to(self, link, target, is_folder=False):
        try:
            link.symlink_to(target, target_is_directory=is_folder)
        except OSError as error:
            self.skipTest("this account makes no links: " + str(error))


class NameTest(unittest.TestCase):
    def test_a_name_that_some_system_cannot_store_is_changed(self):
        for name, safe in {"prices.pdf": "prices.pdf", "a:b?.pdf": "a-b-.pdf", "..\\..\\x.pdf": "-..-x.pdf", "../../x.pdf": "-..-x.pdf", "CON.pdf": "_CON.pdf", "con": "_con", "Lpt1 .txt": "_Lpt1.txt", "com\u00b9.txt": "_com\u00b9.txt",
                           "nul.tar.gz": "_nul.tar.gz", "x.pdf. . ": "x.pdf", " x  y.pdf": "x y.pdf", ".pdf": "pdf", "": "file", "...": "file", "a\r\nb.pdf": "ab.pdf", "price\u202efdp.exe": "pricefdp.exe",
                           "e\u0301.pdf": "\u00e9.pdf", "a\u200b.pdf": "a.pdf", "contract.pdf": "contract.pdf", "\u05de\u05d7\u05d9\u05e8.pdf": "\u05de\u05d7\u05d9\u05e8.pdf"}.items():
            self.assertEqual(teamfiles.safe_name(name), safe, repr(name))

    def test_every_python_gives_a_new_sign_the_same_name(self):
        """Python 3.9 does not know the signs that came after Unicode 13: as this one here with one that no Python knows."""
        for sign in ("\U0001fae0", "\U0001fbff"):
            self.assertEqual((teamfiles.safe_name("party" + sign + ".pdf"), teamfiles.folder_name("party" + sign)), ("party" + sign + ".pdf", "party" + sign))
        self.assertEqual(teamfiles.safe_name("a\ue000\uffff\ufdd0.pdf"), "a.pdf")

    def test_a_number_in_a_long_name_keeps_it_readable(self):
        dice, signs = random.Random(8), ["a", ".", " ", "-", "\u05de", "\U0001f600", "\u0301", "n" * 113, "\u05de" * 105, ".pdf"]
        for _ in range(5000):
            name = teamfiles.safe_name("".join(dice.choice(signs) for _ in range(dice.randint(1, 9))))
            for number in (2, 10, 1000):
                called = teamfiles.numbered(name, number)
                self.assertEqual((teamfiles.safe_name(called), " (%d)" % number in called), (called, True), repr(name))

    def test_a_long_name_keeps_its_ending(self):
        for name in ("n" * 300 + ".pdf", "\u05de" * 300 + ".pdf", "\U0001f600" * 200 + ".xlsx"):
            safe = teamfiles.safe_name(name)
            self.assertTrue(len(safe) <= teamfiles.NAME_MAX + 1 and len(safe.encode()) <= teamfiles.NAME_BYTES + 1 and safe.endswith(name[-4:]), safe)

    def test_a_safe_name_stays_as_it_is(self):
        dice, signs = random.Random(7), list("ab.. -_:/\\?*\"<>|\t\r\n") + ["con", "nul", ".exe", "\u202e", "\u0301", "\u0344", "\uff0e", "\u2028", "\u00e9", "\u1100", "\u1161", "x" * 60, "\U0001f600"]
        for _ in range(20000):
            name = teamfiles.safe_name("".join(dice.choice(signs) for _ in range(dice.randint(0, 9))))
            self.assertEqual(teamfiles.safe_name(name), name)
            self.assertFalse(set(name) & set('/\\:\r\n') or name.startswith(".") or name.endswith((".", " ")), repr(name))

    def test_programs_get_nothing_macros_show_only_and_documents_open(self):
        for name in ("a.exe", "a.EXE", "a.pdf.exe", "a.sh", "a.command", "a.lnk", "a.url", "a.webloc", "a.js", "a.py", "a.app", "a.scr", "a.desktop", "a.dmg", "a.reg", "a.hta", *("a." + ending for ending in "ahk msh xbap vsto saver wsb ppkg rdp iqy oqy dqy slk udl elc nu".split()), "desktop.ini", "server.pem", ".env", "passwords.txt", "id_rsa"):
            self.assertEqual(teamfiles.kind_of(name), "none", name)
        for name in ("a.html", "a.svg", "a.zip", "a.docm", "a.xlsm", "a.doc", "a.xls", "a.ppt", "a.dotm", "a.rtf", "a", "a.psd", "a.pdf.zip", "a.mp4", "a.json"):
            self.assertEqual(teamfiles.kind_of(name), "show", name)
        for name in ("a.pdf", "a.PDF", "a.docx", "a.xlsx", "a.pptx", "a.txt", "a.md", "a.csv", "a.png", "a.jpeg", "a.heic"):
            self.assertEqual(teamfiles.kind_of(name), "open", name)


class PointerTest(FolderCase):
    def test_only_a_month_and_a_safe_name_is_a_pointer(self):
        good = self.pointer("prices.pdf")
        self.assertEqual((teamfiles.Pointer(good).name, teamfiles.Pointer(good).size), ("prices.pdf", len(PDF)))
        for name in ("../x.pdf", "..", "a/b.pdf", "a\\b.pdf", "C:x.pdf", "x.pdf:stream", "CON.pdf", "x.pdf ", ".x.pdf", "a\u202e.pdf", "e\u0301.pdf", "a\u2028b.pdf", "a\0.pdf", "prices.pdf\n", "PRICES~1.PDF:$DATA"):
            with self.assertRaises(Refused, msg=repr(name)):
                teamfiles.Pointer(self.pointer(name))
        for month in ("..", "2026-13", "2026-00", "/etc", "C:", "2026-12/x", "\u0662\u0660\u0662\u0666-12", "2026-12 "):
            with self.assertRaises(Refused, msg=month):
                teamfiles.Pointer(self.pointer("prices.pdf", month=month))
        for line in (None, 7, "", "File: x", good + "\n", " " + good, good.replace("File", "file"), good.replace("team files", "..")):
            with self.assertRaises(Refused, msg=repr(line)):
                teamfiles.Pointer(line)

    def test_a_line_that_no_press_made_is_plain(self):
        line, other = self.pointer("a.pdf"), self.pointer("b.pdf")
        text = "Look:\n" + line + "\n" + other + "\r\nFile: a thing of mine"
        self.assertEqual(teamfiles.plain(text, {line}), "Look:\n" + line + "\nFile, not attached: " + other[6:] + "\r\nFile: a thing of mine")

    def test_what_the_team_s_server_says_is_checked(self):
        for name in ("../x", "a/b", "a\\b", "", "..", "a\u202eb", " a", "n" * 81, None):
            self.assertIsNone(self.board(now=(name, TEAM)).of_team()[1], repr(name))
        for folder_id in ("../../etc", "x" * 16, "", None):
            self.assertIsNone(self.board(now=("team files", folder_id)).of_team()[1], repr(folder_id))
        for link in ("javascript:alert(1)", "http://box.example/x", "https://", "https://a@b.example/", "https://box.example/a b", "https://box.example/\n", "file:///etc", 7, "https://[x"):
            self.assertEqual(teamfiles.web_link(link), "", repr(link))


class WaysOutTest(FolderCase):
    def test_a_file_in_the_folder_opens_and_is_shown(self):
        line = self.lies("prices.pdf")
        self.assertEqual({key: self.state(line)[key] for key in ("state", "path", "kind", "changed")}, {"state": "here", "path": "team files/2026-12/prices.pdf", "kind": "open", "changed": False})
        self.assertEqual((self.why("open", line=line), self.why("show", line=line)), ({"opened": True}, {"shown": True}))
        self.assertEqual((self.started, self.showed), ([self.shared / "2026-12" / "prices.pdf"],) * 2)

    def refused_everywhere(self, line, state="missing"):
        self.assertEqual(self.state(line)["state"], state)
        for act in ("open", "show"):
            self.assertIsInstance(self.why(act, line=line, sure=True), str)
        self.assertEqual((self.started, self.showed), ([], []))

    def test_a_link_in_the_folder_is_not_followed(self):
        (self.shared / "2026-12").mkdir()
        self.link_to(self.shared / "2026-12" / "prices.pdf", self.secret)
        self.refused_everywhere(self.pointer("prices.pdf"))
        self.link_to(self.shared / "2026-11", self.outside, is_folder=True)
        self.refused_everywhere(self.pointer("private.pdf", month="2026-11"))
        self.lies("real.pdf")
        self.link_to(self.shared / "2026-12" / "same.pdf", self.shared / "2026-12" / "real.pdf")
        self.refused_everywhere(self.pointer("same.pdf"))

    @unittest.skipUnless(WINDOWS, "a junction is Windows' own")
    def test_a_junction_is_not_followed(self):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.shared / "2026-11"), str(self.outside)], check=True, stdout=subprocess.DEVNULL)
        self.refused_everywhere(self.pointer("private.pdf", month="2026-11"))
        with mock.patch.object(teamfiles, "this_month", return_value="2026-11"), self.assertRaises(Refused):
            self.put(self.chosen("prices.pdf"))
        self.assertEqual([path.name for path in self.outside.iterdir()], ["private.pdf"])

    @unittest.skipUnless(WINDOWS, "short names are Windows' own")
    def test_a_short_name_names_no_file(self):
        self.lies("a very long name of prices.pdf")
        self.refused_everywhere(self.pointer("AVERYL~1.PDF"))

    def test_a_name_in_another_letter_case_is_another_name(self):
        self.lies("prices.pdf")
        self.assertEqual(self.state(self.pointer("PRICES.pdf"))["state"], "missing")
        self.assertIsInstance(self.why("open", line=self.pointer("PRICES.pdf")), str)
        self.assertEqual(self.started, [])

    def test_the_folder_swapped_for_another_one_is_away(self):
        line = self.lies("private.pdf")
        self.shared.rename(self.base / "moved")
        self.refused_everywhere(line, "away")
        self.link_to(self.shared, self.base / "moved", is_folder=True)
        if not WINDOWS:
            self.refused_everywhere(line, "away")
        self.shared.unlink()
        self.shared.mkdir()
        (self.shared / "2026-12").mkdir()
        shutil.copy(self.secret, self.shared / "2026-12")
        self.refused_everywhere(line, "away")        # no id
        self.mark(self.shared, OTHER)
        self.refused_everywhere(line, "away")        # the id of another
        with self.assertRaises(Refused):
            self.put(self.chosen("prices.pdf"))

    @unittest.skipIf(WINDOWS, "a file there is not opened from its folder: the next test is about that")
    def test_a_month_swapped_between_the_look_and_the_use(self):
        line, true_open = self.lies("private.pdf"), os.open

        def swapped(path, flags, *more, **where):
            if path == "private.pdf":  # the month's folder is open already: what now stands at its path does not count
                (self.shared / "2026-12").rename(self.base / "away")
                (self.shared / "2026-12").symlink_to(self.outside)
            return true_open(path, flags, *more, **where)
        with mock.patch.object(os, "open", side_effect=swapped), mock.patch.object(os, "supports_dir_fd", os.supports_dir_fd | {os.open}):
            self.assertIsInstance(self.why("show", line=line), str)
        self.assertEqual(self.showed, [])

    @unittest.skipUnless(WINDOWS, "the test before is the one for the other systems")
    def test_nobody_puts_another_folder_in_the_place_of_one_in_use(self):
        """Windows opens a file by its path alone, so the folders stay where they are meanwhile."""
        self.lies("private.pdf")
        with teamfiles.Opened(self.shared, TEAM) as opened, opened.month("2026-12"):
            for folder in (self.shared / "2026-12", self.shared):
                with self.assertRaises(PermissionError):
                    folder.rename(self.base / "away")
        (self.shared / "2026-12").rename(self.base / "away")

    def test_a_file_swapped_while_it_is_read_does_not_open(self):
        line, says = self.lies("prices.pdf"), documents.why_only_shown

        def swaps(file, name):
            answer = says(file, name)
            path = self.shared / "2026-12" / name
            try:
                path.rename(self.base / "old.pdf")
            except PermissionError:
                self.skipTest("Windows keeps an open file where it is")
            path.write_bytes(b"MZ")
            return answer
        with mock.patch.object(documents, "why_only_shown", side_effect=swaps):
            self.assertEqual(self.why("open", line=line), board_files.CHANGED)
        self.assertEqual(self.started, [])

    def test_a_folder_or_a_pipe_with_the_name_of_a_document(self):
        (self.shared / "2026-12" / "prices.pdf").mkdir(parents=True)
        self.refused_everywhere(self.pointer("prices.pdf"))
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.shared / "2026-12" / "pipe.pdf")
            self.refused_everywhere(self.pointer("pipe.pdf"))

    def test_a_program_has_no_button_and_does_not_open_under_another_name(self):
        for name in ("setup.exe", "run.command", "go.lnk", "server.pem"):
            line = self.lies(name)
            self.assertEqual((self.state(line)["kind"], self.why("open", line=line), self.why("show", line=line)), ("none", teamfiles.NOT_THIS_KIND, teamfiles.NOT_THIS_KIND))
        page = self.lies("page.html")
        self.assertEqual((self.why("open", line=page), self.why("show", line=page)), (teamfiles.NOT_THIS_KIND, {"shown": True}))
        for name, data in (("a.pdf", b"MZ\x90"), ("b.txt", b"#!/bin/sh\n"), ("c.txt", b"a\0b"), ("d.docx", b"PK\x03\x04broken"), ("f.docx", b"\xd0\xcf\x11\xe0"), ("g.png", PDF)):
            self.assertEqual(self.why("open", line=self.lies(name, data)), {"only": documents.NOT_WHAT_IT_SAYS}, name)
        self.assertEqual(self.started, [])
        for name, data in (("a.xlsx", office("xlsx")), ("b.txt", "\u05de".encode()), ("c.csv", b""), ("d.csv", "a;b".encode("utf-16"))):
            self.assertEqual(self.why("open", line=self.lies(name, data)), {"opened": True}, name)

    def test_a_folder_that_the_person_did_not_name_opens_nothing(self):
        line = self.lies("prices.pdf")
        for folders, state in ((self.board(mapped=False), "unmapped"), (self.board(mapped=False, now=("else", OTHER)), "unknown"), (self.board(mapped=False, now=None, before=[("team files", TEAM)]), "unmapped")):
            folders.trust.kept["teamFolders"].clear()
            self.assertEqual(self.state(line, folders)["state"], state)
            with self.assertRaises(Refused):
                folders.act("open", {"line": line})

    def test_a_file_that_was_changed_asks_first(self):
        line = self.lies("prices.pdf")
        (self.shared / "2026-12" / "prices.pdf").write_bytes(b"%PDF-1.4\nPRICES")
        self.assertEqual((self.why("open", line=line), self.started), ({"changed": True}, []))
        self.assertEqual((self.why("open", line=line, sure=True), len(self.started)), ({"opened": True}, 1))

    def test_not_there_yet_and_not_there_any_more(self):
        line = self.pointer("prices.pdf")
        self.assertEqual((self.state(line)["state"], self.state(line)["seen"]), ("missing", False))
        self.lies("prices.pdf")
        self.assertEqual(self.state(line)["state"], "here")
        (self.shared / "2026-12" / "prices.pdf").unlink()
        self.assertEqual((self.state(line)["state"], self.state(line, self.board())["seen"]), ("missing", True))

    def test_a_folder_that_does_not_answer(self):
        line, done = self.lies("prices.pdf"), threading.Event()
        self.addCleanup(done.set)
        with mock.patch.object(teamfiles, "LOOK_SECONDS", 0.1), mock.patch.object(teamfiles.Opened, "read_marker", side_effect=lambda: done.wait(20)):
            self.assertEqual(self.state(line)["state"], "silent")


class PlainDocumentTest(FolderCase):
    """What Open gives to another program, by what is in it. The files are made here and never opened."""

    def opens(self, name, data):
        self.started.clear()
        answer = self.why("open", line=self.lies(name, data))
        self.assertEqual(bool(self.started), answer == {"opened": True})
        return answer.get("only", "")

    def test_plain_office_files_open(self):
        for ending in MAIN:
            self.assertEqual(self.opens("a." + ending, office(ending)), "", ending)
        plain = office(uses=(("hyperlink", "https://example.com/linked", "External"), ("hyperlink", "mailto:a@example.com", "External"), ("image", "media/a.png"), ("package", "embeddings/a.xlsx")),
                       types=(("word/header1.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"),), parts=(("word/header1.xml", "<h/>"),),
                       text='<w:r><w:instrText> TOC \\o "1-3" \\h </w:instrText></w:r><w:r><w:instrText> HYPERLINK "https://embedded.example/quotes" </w:instrText></w:r><w:t>DDEAUTO is a word here</w:t>')
        self.assertEqual(self.opens("b.docx", plain), "")

    def test_what_runs_or_loads_is_only_shown(self):
        macro = "application/vnd.ms-office.vbaProject"
        for name, data in {
                "macros.docx": office(uses=(("http://schemas.microsoft.com/office/2006/relationships/vbaProject", "vbaProject.bin"),)),
                "renamed.docx": office(types=(("word/data.bin", macro),), parts=(("word/data.bin", "x"),)),
                "main.docx": office(main_type="application/vnd.ms-word.document.macroEnabled.main+xml"),
                "template.docx": office(parts=(("word/_rels/settings.xml.rels", relations(("attachedTemplate", "https://example.com/t.dotm", "External"))),)),
                "template inside.docx": office(uses=(("attachedTemplate", "t.dotx"),)),
                "object.docx": office(uses=(("oleObject", "mhtml:https://example.com/x!x", "External"),)),
                "object inside.docx": office(uses=(("oleObject", "embeddings/oleObject1.bin"),)),
                "strict.docx": office(uses=((documents.OFFICE_RELATIONS[1] + "oleObject", "embeddings/o.bin"),)),
                "picture.docx": office(uses=(("image", "file://///host/share/a.png", "External"),)),
                "picture on the web.docx": office(uses=(("image", "https://example.com/a.png", "External"),)),
                "without a mode.docx": office(uses=(("image", "\\\\host\\a.png"),)),
                "chunk.docx": office(uses=(("aFChunk", "a.mht"),)),
                "control.pptx": office("pptx", uses=(("control", "activeX/a.xml"),)),
                "program.pptx": office("pptx", uses=(("hyperlink", "file:///C:/Windows/System32/cmd.exe", "External"),)),
                "script.pptx": office("pptx", uses=(("hyperlink", "java&#10;script:x", "External"),)),
                "sheet.xlsx": office("xlsx", types=(("xl/worksheets/sheet9.xml", "application/vnd.ms-excel.macrosheet+xml"),)),
                "dde.xlsx": office("xlsx", uses=(("externalLink", "externalLinks/externalLink1.xml"),)),
                "data.xlsx": office("xlsx", uses=(("connections", "connections.xml"),)),
                "field.docx": office(text="<w:r><w:instrText> DD</w:instrText></w:r><w:r><w:instrText>EAUTO c:\\x </w:instrText></w:r>"),
                "simple field.docx": office(text='<w:fldSimple w:instr="INCLUDEPICTURE x"/>'),
                "two fields.docx": office(text="<w:r><w:instrText>PAGE</w:instrText></w:r><w:r><w:fldChar/></w:r><w:r><w:instrText>DDE x</w:instrText></w:r>")}.items():
            self.assertEqual(self.opens(name, data), documents.LOADS_MORE, name)

    def test_a_package_that_two_programs_could_read_in_two_ways(self):
        good, doctype = office(), '<!DOCTYPE x [<!ENTITY a "b">]>'
        with zipfile.ZipFile(io.BytesIO(good)) as package:
            types, document_relations = package.read("[Content_Types].xml").decode(), package.read("word/_rels/document.xml.rels").decode()
        inside = io.BytesIO()
        with zipfile.ZipFile(inside, "w") as package:
            package.writestr("a.txt", "x")
        renamed = bytearray(good)
        renamed[good.index(b"word/document.xml")] = ord("W")  # the name before the part's bytes is another one than in the list
        for name, data in {
                "any zip.docx": inside.getvalue(), "other kind.docx": office("xlsx"), "no types.docx": office(without=("[Content_Types].xml",)), "no document.docx": office(without=("word/document.xml",)),
                "doctype.docx": office(parts=(("[Content_Types].xml", doctype + types),)), "doctype in relations.docx": office(parts=(("word/_rels/document.xml.rels", doctype + document_relations),)),
                "twice.docx": office(parts=(("WORD/document.xml", "<a/>"),)), "twice in types.docx": office(types=(("word/document.xml", "application/xml"),)), "coded twice.docx": office(parts=(("word/document%2Exml", "<a/>"),)),
                "two documents.docx": office(parts=(("_rels/.rels", relations(("officeDocument", "word/document.xml"), ("officeDocument", "word/other.xml"))),)),
                "pieces.docx": office(parts=(("word/x.xml/[0].piece", "x"),)), "out.docx": office(parts=(("word/../x.xml", "x"),)),
                "other element.docx": office(parts=(("word/_rels/document.xml.rels", document_relations.replace("<Relationship ", "<Other ")),)), "broken.docx": office(parts=(("word/_rels/document.xml.rels", "<a"),)),
                "words before.docx": good[:4] + b"x" + good[4:], "words behind.docx": good + b"x", "cut.docx": good[:-1], "another list.docx": good + inside.getvalue(), "another zip before.docx": inside.getvalue() + good, "renamed.docx": bytes(renamed)}.items():
            self.assertEqual(self.opens(name, data), documents.NOT_WHAT_IT_SAYS, name)

    def test_what_is_too_much_to_check_is_only_shown(self):
        with mock.patch.object(documents, "XML_MAX", 2000):
            self.assertEqual(self.opens("large.docx", office(text=" " * 3000)), documents.NOT_CHECKED)
        with mock.patch.object(documents, "PARTS_MAX", 5):
            self.assertEqual(self.opens("many.docx", office(parts=(("a", "x"), ("b", "x")))), documents.NOT_CHECKED)
        self.assertEqual(self.opens("signs.docx", office(text="x", parts=(("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="iso-8859-1"?><a/>'),))), documents.NOT_CHECKED)

    def test_a_table_with_formulas_is_only_shown(self):
        for cells in ("=cmd|'/c calc'!A0", 'a,"=1+1"', "a;b\nc; =WEBSERVICE(\"http://example.com\")", "a\t@SUM(1)", "a|-2+3+cmd|' /C calc'!A0", "+cmd", "a,\u00a0=1", "a,\uff1d1", '-5"+cmd', "a\r=1", "x" * 9000 + ",=1"):
            for name, data in (("a.csv", cells.encode()), ("b.tsv", b"\xef\xbb\xbf" + cells.encode()), ("c.csv", cells.encode("utf-16"))):
                self.assertEqual(self.opens(name, data), documents.FORMULAS, repr(cells[-40:]) + name)
        for cells in ("ID;P\nC;X1;Y1;E", "ID,name\n1,a", "sep=x\nax=1"):
            self.assertEqual(self.opens("d.csv", cells.encode()), documents.OTHER_FORMAT, cells)
        for cells in ("", "name,ID\n-5,+3.5", "a;-1.234,50;-5 %;-$20;-1e5;-.5;+49 30 1234", '"-5","a-b=c"', "a@example.com;x=1", "\u05de,1"):
            self.assertEqual(self.opens("e.csv", cells.encode()), "", cells)

    def test_a_long_table_is_read_in_time(self):
        for piece in (b"\t", b",", b" ", b"- ", b"\"", b"+1 "):
            begun = time.monotonic()
            self.opens("a.csv", piece * (3 << 20))
            self.assertLess(time.monotonic() - begun, 20, piece)

    @unittest.skipUnless(sys.platform == "darwin", "only a Mac keeps such attributes")
    def test_a_file_that_names_its_program_is_only_shown(self):
        for attribute in ("com.apple.LaunchServices.OpenWith", "com.apple.ResourceFork"):
            line = self.lies("a.txt", b"words")
            self.assertEqual(self.why("open", line=line), {"opened": True})
            subprocess.run(["/usr/bin/xattr", "-w", attribute, "x", str(self.shared / "2026-12" / "a.txt")], check=True)
            self.assertEqual((self.why("open", line=line), self.why("show", line=line)), ({"only": documents.OWN_PROGRAM}, {"shown": True}))
            (self.shared / "2026-12" / "a.txt").unlink()
        self.assertEqual(len(self.started), 2)

    def test_a_very_large_file_is_not_read(self):
        line = self.lies("a.pdf")
        with open(self.shared / "2026-12" / "a.pdf", "r+b") as file:
            file.truncate(teamfiles.FILE_MAX + 1)
        with mock.patch.object(teamfiles, "checksum", side_effect=AssertionError("it was read")):
            self.assertEqual(self.why("open", line=line, sure=True), {"only": documents.TOO_LARGE})
        self.assertTrue(self.state(line)["large"])


class SendTest(FolderCase):
    def test_a_second_file_with_a_long_name_can_be_opened(self):
        for name in ("n" * 113 + ".pdf", "\u05de" * 105 + ".pdf"):
            for data in (PDF, PDF + b"2", PDF + b"3"):
                line, = self.put(self.chosen(name, data))
                self.assertEqual((self.state(line) or {}).get("state"), "here", name[:3])

    def test_a_copy_that_took_too_long_is_waited_for_and_not_begun_again(self):
        file, going, true_copy = self.chosen("prices.pdf"), threading.Event(), teamfiles.copy_in
        self.addCleanup(going.set)
        body = {"text": "Here.", "teamFiles": [file], "filesFor": FILES_FOR, "clientId": "a" * 24}
        act, sent = lambda action, body: teamfiles.words_go_out() or sent.append(body["text"]) or {}, []
        with mock.patch.object(teamfiles, "copy_in", side_effect=lambda *all_of_it: going.wait(20) and true_copy(*all_of_it)) as copies:
            with mock.patch.object(teamfiles, "COPY_SECONDS", 0.1), self.assertRaises(Refused):
                self.folders.around("send", body, True, act)
            self.assertEqual((self.folders.act("going", {"press": "a" * 24}), sent), ({"going": True, "sent": False}, []))
            going.set()
            self.folders.around("send", body, True, act)
        self.assertEqual((copies.call_count, len(sent), self.folders.act("going", {"press": "a" * 24})), (1, 1, {"going": False, "sent": True}))

    def test_a_copy_that_ends_before_the_next_press_is_not_made_twice(self):
        going, true_copy = threading.Event(), teamfiles.copy_in
        self.addCleanup(going.set)
        body = {"text": "Here.", "teamFiles": [self.chosen("prices.pdf")], "filesFor": FILES_FOR, "clientId": "a" * 24}
        act, sent = lambda action, body: teamfiles.words_go_out() or sent.append(body["text"]) or {}, []
        with mock.patch.object(teamfiles, "copy_in", side_effect=lambda *all_of_it: going.wait(20) and true_copy(*all_of_it)) as copies:
            with mock.patch.object(teamfiles, "COPY_SECONDS", 0.1), self.assertRaises(Refused):
                self.folders.around("send", body, True, act)
            going.set()
            self.folders.presses["a" * 24].copy.thread.join(20)
            self.assertEqual(self.folders.act("going", {"press": "a" * 24}), {"going": False, "sent": False})
            self.folders.around("send", dict(body, teamFiles=[self.chosen("other.pdf")], clientId="b" * 24), True, act)  # another note in between
            self.folders.around("send", body, True, act)
        self.assertEqual((copies.call_count, len(sent)), (2, 2))
        self.assertEqual(sorted(path.name for path in self.shared.rglob("*.pdf")), ["other.pdf", "prices.pdf"])

    def test_a_second_press_waits_until_the_first_has_gone_out(self):
        body, sent, reached, going = {"text": "Here.", "teamFiles": [self.chosen("prices.pdf")], "filesFor": FILES_FOR, "clientId": "a" * 24}, [], threading.Event(), threading.Event()
        self.addCleanup(going.set)

        def act(action, body):
            if sent:
                return {"again": True}
            teamfiles.words_go_out()
            reached.set()
            going.wait(20)
            sent.append(body["text"])
            return {}
        with mock.patch.object(teamfiles, "copy_in", side_effect=teamfiles.copy_in) as copies:
            presses = [threading.Thread(target=self.folders.around, args=("send", body, True, act)) for _ in range(2)]
            presses[0].start()
            self.assertTrue(reached.wait(20))
            presses[1].start()
            presses[1].join(0.5)
            going.set()
            for one in presses:
                one.join(20)
        self.assertEqual((copies.call_count, len(sent)), (1, 1))

    def test_a_board_that_left_the_team_meanwhile_sends_nothing(self):
        body, sent = {"text": "Here.", "teamFiles": [self.chosen("prices.pdf")], "filesFor": FILES_FOR}, []
        true_put = self.folders.put

        def leaves(*all_of_it):
            lines = true_put(*all_of_it)
            self.folders.link.team_key = lambda: "team-2"
            return lines
        with mock.patch.object(self.folders, "put", side_effect=leaves), self.assertRaises(Refused):
            self.folders.around("send", body, True, lambda action, body: teamfiles.words_go_out() or sent.append(body))
        self.assertEqual(sent, [])

    def test_a_copy_lies_in_the_month_and_the_pointer_names_it(self):
        line, = self.put(self.chosen("prices.pdf"))
        self.assertEqual(line, self.pointer("prices.pdf"))
        self.assertEqual((self.shared / "2026-12" / "prices.pdf").read_bytes(), PDF)
        self.assertEqual(self.state(line)["state"], "here")
        self.assertNotIn(str(self.base), line)

    def test_nothing_there_is_written_over(self):
        self.lies("prices.pdf", b"%PDF-older")
        self.lies("Prices (2).PDF", b"%PDF-second")
        before = self.everything()
        names = [teamfiles.Pointer(self.put(self.chosen("prices.pdf", data))[0]).name for data in (PDF, PDF, b"%PDF-new")]
        self.assertEqual(names, ["prices (3).pdf", "prices (3).pdf", "prices (4).pdf"])
        self.assertEqual({name: data for name, data in self.everything().items() if name in before}, before)
        self.assertEqual(teamfiles.Pointer(self.put(self.chosen("prices.pdf", b"%PDF-older"))[0]).name, "prices.pdf")

    def test_a_name_that_comes_in_the_same_moment_is_not_written_over(self):
        self.lies("prices.pdf", b"%PDF-theirs")
        with mock.patch.object(teamfiles.Opened, "names", return_value=set()):
            line, = self.put(self.chosen("prices.pdf"))
        self.assertEqual((teamfiles.Pointer(line).name, (self.shared / "2026-12" / "prices.pdf").read_bytes()), ("prices (2).pdf", b"%PDF-theirs"))

    def test_a_link_with_the_name_leads_nowhere(self):
        (self.shared / "2026-12").mkdir()
        self.link_to(self.shared / "2026-12" / "new.pdf", self.outside / "new.pdf")
        with mock.patch.object(teamfiles.Opened, "names", return_value=set()):
            self.assertEqual(teamfiles.Pointer(self.put(self.chosen("new.pdf"))[0]).name, "new (2).pdf")
        self.link_to(self.shared / "2026-11", self.outside, is_folder=True)
        with mock.patch.object(teamfiles, "this_month", return_value="2026-11"), self.assertRaises(Refused):
            self.put(self.chosen("prices.pdf"))
        self.assertEqual([path.name for path in self.outside.iterdir()], ["private.pdf"])

    def test_what_is_not_sent(self):
        before = self.everything()
        for name, data, words in (("setup.exe", b"x", "is a program"), ("go.sh. ", b"x", "is a program"), ("letter.txt", b"#!/bin/sh", "is a program"), ("prices", b"MZ\x90\0", "is a program"), ("id_rsa", b"x", "secret"), (".env", b"x", "secret")):
            with self.assertRaises(Refused, msg=name) as refused:
                self.put(self.chosen("good.pdf"), self.chosen(name, data))
            self.assertIn(words, str(refused.exception))
        for files, text in (([{"id": "../outside/private.pdf", "name": "a.pdf"}], "x"), ([{"id": "a" * 20, "name": "a.pdf"}], "x"), ([self.chosen("a.pdf")] * 11, "x"), ([self.chosen("a.pdf")], " "), ([self.chosen("a.pdf")], "x" * 19000), ("a", "x")):
            with self.assertRaises(Refused, msg=str(files)[:60]):
                self.folders.put(files, {"text": text, "filesFor": FILES_FOR})
        self.assertEqual(self.everything(), before)

    def test_the_page_hears_why_a_file_cannot_go_before_it_is_sent(self):
        files = {name: self.chosen(name, data) for name, data in (("good.pdf", PDF), ("run.sh", b"echo"), ("letter", b"#!/bin/sh"), ("id_rsa", b"x"))}
        whys = self.folders.act("fits", {"files": [*files.values(), {"id": "../outside/private.pdf", "name": "a"}, {"id": "z" * 20, "name": "gone.pdf"}, 7]})["whys"]
        self.assertEqual(whys, {files["run.sh"]["id"]: "run.sh is a program, a script or a shortcut, and those cannot be sent.", files["letter"]["id"]: "letter is a program, a script or a shortcut, and those cannot be sent.",
                                files["id_rsa"]["id"]: "The name id_rsa says that the file may hold a secret.", "z" * 20: "gone.pdf is not on the board any more. Add it again."})
        self.assertFalse((self.shared / "2026-12").exists())

    def test_a_secret_in_the_note_is_found_before_a_copy(self):
        self.folders.link.refuse_secret = mock.Mock(side_effect=Refused(409, "held"))
        with self.assertRaises(Refused):
            self.put(self.chosen("prices.pdf"))
        self.assertFalse((self.shared / "2026-12").exists())

    def test_around_puts_the_lines_after_the_words(self):
        sent, forged = [], self.pointer("forged.pdf")
        act = lambda action, body: teamfiles.words_go_out() or sent.append((action, body)) or {}
        body = {"page": True, "text": "Here.\n" + forged, "teamFiles": [self.chosen("prices.pdf")], "filesFor": FILES_FOR}
        self.folders.around("send", body, True, act)
        self.assertEqual(sent[0][1], {"page": True, "text": "Here.\nFile, not attached: " + forged[6:] + "\n\n" + self.pointer("prices.pdf")})
        self.assertIn(self.pointer("prices.pdf"), self.folders.link.files_made)
        for action, by_page in (("send", False), ("send-item", True)):
            with self.assertRaises(Refused):
                self.folders.around(action, body, by_page, act)
        self.folders.around("take", {"text": forged}, False, act)
        self.assertEqual([action for action, _ in sent], ["send", "take"])


class WhereTest(FolderCase):
    def test_the_folder_is_found_by_its_name_and_its_id(self):
        folders = self.board(mapped=False)
        self.assertEqual(folders.act("find", {"id": TEAM}), {"path": str(self.shared)})
        folders.act("yes", {"id": TEAM, "path": str(self.shared)})
        self.assertEqual((folders.where(TEAM), folders.act("where", {})), (str(self.shared), {"places": {TEAM: str(self.shared)}}))
        self.assertEqual(self.board(mapped=False).where(TEAM), str(self.shared))  # after a start
        # Deeper by one, as a shared drive has it, and another folder with the same name beside it.
        deeper = self.home / "Box" / "Shared" / "team files"
        deeper.parent.mkdir()
        self.shared.rename(deeper)
        self.shared.mkdir()
        self.mark(self.shared, OTHER)
        self.assertEqual(folders.act("find", {"id": TEAM}), {"path": str(deeper)})
        shutil.rmtree(deeper)
        self.assertEqual(folders.act("find", {"id": TEAM}), {"path": None})

    def test_yes_counts_for_the_path_that_was_shown(self):
        folders = self.board(mapped=False)
        folders.trust.kept["teamFolders"].clear()
        for path in (str(self.shared), str(self.outside), None, ""):
            with self.assertRaises(Refused):
                folders.act("yes", {"id": TEAM, "path": path})
        folders.act("find", {"id": TEAM})
        self.mark(self.shared, OTHER)  # another folder by now
        with self.assertRaises(Refused):
            folders.act("yes", {"id": TEAM, "path": str(self.shared)})
        self.assertIsNone(folders.where(TEAM))

    def test_a_folder_that_is_not_the_team_s_is_not_taken(self):
        for typed in (str(self.outside), str(self.home), str(Path(self.base.anchor)), str(self.base / "none"), "team files"):
            self.assertIsInstance(self.why("choose", id=TEAM, typed=typed), str, typed)
        self.assertEqual(self.why("choose", id=TEAM, typed=str(self.shared))["path"], str(self.shared))

    def test_an_admin_sets_the_folder_and_it_gets_its_file(self):
        folders, new = self.board(mapped=False, now=None), self.home / "Box" / "web shop files"
        new.mkdir()
        folders.act("choose", {"new": True, "typed": str(new)})
        for body in ({"path": str(self.shared), "link": "https://box.example/x"}, {"path": str(new), "link": "http://box.example/x"}, {"link": "https://box.example/x"}):
            with self.assertRaises(Refused):
                folders.act("set", body)
        self.assertEqual((list(new.iterdir()), folders.link.told), ([], []))
        made = folders.act("set", {"path": str(new), "link": "https://box.example/x"})["folder"]
        self.assertEqual((folders.link.told, made["name"], teamfiles.id_of(new)), ([{"folder": made}], "web shop files", made["id"]))
        self.assertNotIn(str(self.base), json.dumps(folders.link.told))
        self.assertEqual(teamfiles.marked(new), made["id"])  # chosen again, it keeps its id
        folders.link.admin = False
        with self.assertRaises(Refused):
            folders.act("set", {"path": str(new), "link": "https://box.example/x"})

    def test_a_file_of_somebody_else_with_the_marker_s_name_stays(self):
        new = self.home / "Box" / "other"
        new.mkdir()
        (new / teamfiles.MARKER).write_text("mine")
        with self.assertRaises(Refused):
            teamfiles.marked(new)
        self.assertEqual((new / teamfiles.MARKER).read_text(), "mine")

    def test_what_a_program_with_the_token_can_read_has_no_path(self):
        self.assertNotIn(json.dumps(str(self.base))[1:-1], json.dumps(self.folders.for_page()))
        self.assertEqual(self.folders.for_page()["mapped"], [TEAM])

    @unittest.skipUnless(WINDOWS, "Windows")
    def test_the_window_and_the_places_on_windows(self):
        words = 'Choose "team files"; Remove-Item $x'
        command = teamfiles.choose_command(words)
        self.assertTrue(Path(command[0]).exists() and words not in " ".join(command))
        check = subprocess.run(command[:2] + ["-Command", "[void][scriptblock]::Create($env:WHOLE); Add-Type -AssemblyName System.Windows.Forms; [void](New-Object System.Windows.Forms.FolderBrowserDialog); 'good'"],
                               env=dict(os.environ, WHOLE=teamfiles.CHOOSE_ON_WINDOWS), capture_output=True, text=True, timeout=60)
        self.assertEqual(check.stdout.strip(), "good", check.stderr)
        with mock.patch.dict(os.environ, {"OneDrive": str(self.home / "OneDrive - Web shop")}):
            del os.environ["RIVER_BOARD_FOLDER_PLACES"]
            (self.home / "OneDrive - Web shop").mkdir()
            self.assertEqual(teamfiles.find("team files", TEAM), self.shared)
            self.shared.rename(self.home / "OneDrive - Web shop" / "team files")
            self.assertEqual(teamfiles.find("team files", TEAM), self.home / "OneDrive - Web shop" / "team files")

    @unittest.skipUnless(sys.platform == "darwin", "a Mac")
    def test_the_window_on_a_mac_gets_its_words_as_an_argument(self):
        words = 'Choose "team files" & (do shell script "x")'
        command = teamfiles.choose_command(words)
        self.assertEqual((command[-1], [part for part in command[:-1] if words in part]), (words, []))


if __name__ == "__main__":
    unittest.main()
