"""Tests of files on notes between boards: real boards and a hub on loopback, and a folder that each member has in a home of their own (teamfiles_people.py).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_teamfiles_link_0640.py
"""

import json
import os
import re
import secrets
import shutil
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from test_hub import wait_until
from test_notes_clear_0550 import SECRET, NotesCase
from teamfiles_people import LINK, attach, files_for, in_folder, lines_of, make_place, only_stand_ins, opened, place, press, set_folder, show_folder, stand_ins, sync
import board_teamfiles
import river_hub

PDF = b"%PDF-1.4\nprices"


class FilesCase(NotesCase):
    def setUp(self):
        stand_ins(self)
        only_stand_ins()  # the boards take over this PATH
        super().setUp()
        self.blake = self.joined("Blake")
        self.assertEqual(self.hub.command("role", "--name", "Alice", "--admin", "on").returncode, 0)
        self.until(lambda: self.alice.call("GET", "/api/team")[1]["link"]["admin"])

    def shared(self, *members):
        """The team has its folder, and these members said where it lies."""
        folder_id = set_folder(self.alice)
        for member in members:
            make_place(member)
            sync(self.alice, member)
            self.until(lambda: (self.files(member)["folder"] or {}).get("id") == folder_id)
            show_folder(member, folder_id)
        return folder_id

    def files(self, member):
        return member.call("GET", "/api/team")[1]["files"]

    def sends(self, member, *files, action="send", status=200, **body):
        """A press on Send in a box that goes to a colleague."""
        return press(member, "/api/team/" + action, status, **dict({"teamFiles": list(files), "filesFor": files_for(member), "clientId": secrets.token_hex(12)}, **body))

    def note(self, member, text):
        """(the note's card on this board, its words), once it came."""
        found = lambda: next(((card, item["blocks"][0]["v"]) for card, item in self.docs(member, "items").items() if card.startswith("note-") and item["blocks"][0]["v"].startswith(text)), None)
        self.assertTrue(wait_until(found, 10))
        return found()


class StandInTest(unittest.TestCase):
    def test_no_test_of_the_files_can_open_a_real_window(self):
        with self.assertRaises(AssertionError):
            press(None, "choose", new=True)  # before any board hears of it
        stand_ins(self)
        only_stand_ins()
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin" + os.pathsep + os.environ["PATH"]}):
            if shutil.which("open") == "/usr/bin/open":
                self.assertRaises(AssertionError, only_stand_ins)


class NoteTest(FilesCase):
    def test_a_file_goes_out_with_a_note_and_opens_on_the_other_side(self):
        self.shared(self.blake)
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), to=["blake"], text="Here are the new prices.", card="w12", first=True, expects="answer", inTeam=self.key())
        card, words = self.note(self.blake, "Here are")
        line, = lines_of(words)
        self.assertEqual(words, "Here are the new prices.\n\n" + line)
        month = board_teamfiles.Pointer(line).month
        self.assertEqual((place(self.alice) / month / "prices.pdf").read_bytes(), PDF)
        look = lambda: press(self.blake, "look", lines=[line])["lines"][line]
        self.assertEqual((look()["state"], look()["seen"]), ("missing", False))
        press(self.blake, "open", 404, line=line)
        sync(self.alice, self.blake)
        self.assertEqual(look()["state"], "here")
        self.assertEqual(opened(self.blake), [])
        press(self.blake, "open", line=line)
        press(self.blake, "show", line=line)
        self.assertEqual(opened(self.blake)[0], str(place(self.blake) / month / "prices.pdf"))
        self.assertIn(opened(self.blake)[-1], (str(place(self.blake) / month / "prices.pdf"), str(place(self.blake) / month)))
        # An answer takes a file along too, and comes to the card.
        self.sends(self.blake, attach(self.blake, "mine.xlsx", b"PK\x03\x04"), action="done", card=card, text="With mine.", inbox=True, to=["alice"])
        self.until(lambda: any(lines_of(line) for line in self.lines() if line.startswith("With mine.")))

    def key(self):
        return self.alice.call("GET", "/api/team")[1]["link"]["key"]

    def test_no_place_on_a_computer_leaves_it(self):
        self.shared(self.blake)
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), to=["blake"], text="Here.", card="w12", first=True, inTeam=self.key())
        self.note(self.blake, "Here.")
        kept = b"".join(path.read_bytes() for path in self.hub.root.rglob("*") if path.is_file())
        theirs = b"".join(path.read_bytes() for path in self.blake.board_dir.rglob("*") if path.is_file())
        own = b"".join(path.read_bytes() for path in self.alice.board_dir.rglob("*") if path.is_file())
        for home, read in ((self.alice.home, kept + theirs + own), (self.blake.home, kept + own + theirs)):
            self.assertNotIn(home.name.encode(), read)
        for member in (self.alice, self.blake):  # nor does a program with the board's token hear it
            self.assertNotIn(member.home.name, json.dumps(member.call("GET", "/api/team")[1]))

    def test_only_a_press_on_the_page_reaches_the_files(self):
        folder_id = self.shared()
        for act, body in (("look", {"lines": []}), ("where", {}), ("find", {"id": folder_id}), ("choose", {"new": True}), ("set", {}), ("open", {}), ("show", {}), ("folder", {"id": folder_id})):
            press(self.alice, act, 403, origin=False, **body)
            press(self.alice, act, 403, page=False, **body)
        press(self.alice, "/api/team/send", 403, origin=False, teamFiles=[attach(self.alice, "a.pdf", PDF)], to=["blake"], text="x")
        self.assertEqual([path.name for path in place(self.alice).iterdir()], [board_teamfiles.MARKER])

    def test_an_agent_s_line_is_no_file(self):
        self.shared(self.blake)
        line = board_teamfiles.pointer_line("team files", "2026-12", "prices.pdf", 5, "0" * 16, "1" * 16)
        self.team(self.alice, "send", to=["blake"], text="Look.\n" + line, card="w12", fyi=True)
        words = self.note(self.blake, "Look.")[1]
        self.assertEqual((lines_of(words), "File, not attached: team files" in words), ([], True))


class RefusedTest(FilesCase):
    def test_what_is_refused_copies_and_sends_nothing(self):
        good = attach(self.alice, "a.pdf", PDF)
        note = dict(to=["blake"], card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        self.assertIn("no folder", self.sends(self.alice, good, status=409, text="x", **note)["error"])
        self.shared()
        self.assertIn("program", self.sends(self.alice, good, attach(self.alice, "setup.exe", b"MZ"), status=409, text="x", **note)["error"])
        self.assertTrue(self.sends(self.alice, good, status=409, text="The token is " + SECRET, **note)["held"])
        self.assertEqual([path.name for path in place(self.alice).iterdir()], [board_teamfiles.MARKER])
        self.assertEqual((self.lines(), self.docs(self.blake, "items")), ([], {}))
        place(self.alice).rename(place(self.alice, "away"))
        self.assertIn("not on this computer", self.sends(self.alice, good, status=409, text="x", **note)["error"])
        self.assertEqual(self.lines(), [])

    def test_a_send_that_the_board_refuses_copies_nothing(self):
        """The finding: each of these left its file in the folder, for anyone who can open it."""
        folder_id = self.shared(self.blake)
        key, file = self.alice.call("GET", "/api/team")[1]["link"]["key"], attach(self.alice, "a.pdf", PDF)
        send = dict(to=["blake"], card="w12", first=True, inTeam=key)
        line = lambda **body: press(self.alice, "/api/shared/line", **dict({"status": 404, "teamFiles": [file], "filesFor": files_for(self.alice), "text": "x", "press": secrets.token_hex(12)}, **body))
        self.until(lambda: press(self.alice, "/api/shared/list")["can"])
        self.sends(self.alice, file, status=409, text="x", **dict(send, inTeam="0" * 12))
        self.sends(self.alice, file, status=409, text="x", to=["blake"], card="w12")
        self.sends(self.alice, file, status=400, text="x", **dict(send, to=[]))
        self.sends(self.alice, file, status=404, text="x", **dict(send, card="gone"))
        self.sends(self.alice, file, action="reply", status=404, text="x", card="gone")
        self.sends(self.alice, file, action="done", status=404, text="x", card="gone", inbox=True)
        self.sends(self.alice, file, action="writeback", status=409, text="x", card="w12", item="reply-gone", to=["blake"])
        line(card="gone")
        for wrong in ({"team": "0" * 12, "folder": folder_id}, {"team": key, "folder": "0" * 16}, None):
            self.assertIn("Not sent", self.sends(self.alice, file, status=409, text="x", filesFor=wrong, **send)["error"])
        self.assertEqual((in_folder(self.alice), self.lines(), self.docs(self.blake, "items")), ([], [], {}))
        self.sends(self.alice, file, text="Good.", **send)
        self.assertEqual(in_folder(self.alice), ["a.pdf"])

    def test_two_presses_at_once_copy_and_send_once(self):
        """The first copy takes long, and the person presses again."""
        self.shared(self.blake)
        press_id, file = secrets.token_hex(12), attach(self.alice, "big.pdf", b"%PDF-1.4\n" + b"x" * (60 << 20))
        body = dict(to=["blake"], text="Once.", card="w12", first=True, clientId=press_id, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        with ThreadPoolExecutor(3) as pool:
            first = pool.submit(lambda: self.sends(self.alice, file, **body))
            self.until(lambda: in_folder(self.alice) or first.done())
            answers = [first] + [pool.submit(lambda: self.sends(self.alice, file, **body)) for _ in range(2)]
            self.assertEqual([one.result().get("again", False) for one in answers], [False, True, True])
        self.assertEqual((in_folder(self.alice), len(self.lines())), (["big.pdf"], 1))
        self.assertEqual(press(self.alice, "going", press=press_id), {"going": False, "sent": True})

    def test_a_press_that_comes_again_sends_and_copies_once(self):
        self.shared(self.blake)
        file, press_id = attach(self.alice, "a.pdf", PDF), secrets.token_hex(12)
        for _ in range(2):
            self.sends(self.alice, file, to=["blake"], text="Once.", card="w12", first=True, clientId=press_id, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        self.note(self.blake, "Once.")
        self.assertEqual(len([path for path in place(self.alice).rglob("*.pdf")]), 1)
        self.assertEqual(len(self.lines()), 1)


class FolderTest(FilesCase):
    def test_an_admin_alone_sets_the_folder_and_every_board_hears_of_it(self):
        self.assertEqual({key: self.files(self.blake)[key] for key in ("can", "folder", "before", "mapped")}, {"can": True, "folder": None, "before": [], "mapped": []})
        make_place(self.blake)
        press(self.blake, "choose", new=True, typed=str(place(self.blake)))
        press(self.blake, "set", 403, path=str(place(self.blake)), link=LINK)
        folder_id = self.shared()
        self.until(lambda: self.files(self.blake)["folder"])
        self.assertEqual({key: self.files(self.blake)["folder"][key] for key in ("id", "name", "link", "by")}, {"id": folder_id, "name": "team files", "link": LINK, "by": "Alice"})
        self.assertEqual((self.files(self.alice)["mapped"], self.files(self.blake)["mapped"]), ([folder_id], []))
        # It is there after a start, and gone from the page with the team.
        self.restarted(self.alice)
        self.until(lambda: self.alice.team_state() == "connected")
        self.assertEqual(self.files(self.alice)["mapped"], [folder_id])
        self.team(self.blake, "leave")
        self.until(lambda: self.blake.team_state() == "not joined")
        self.assertNotIn("files", self.blake.call("GET", "/api/team")[1])

    def test_the_hub_takes_no_folder_that_looks_like_a_place(self):
        token = json.loads((self.alice.board_dir / "team.json").read_text())["token"]
        good = {"id": "0123456789abcdef", "name": "team files", "link": LINK}
        set_to = lambda folder: self.hub.call("POST", "/api/team", {"folder": folder}, token=token)
        for wrong in ({"name": "/Users/alice/Box"}, {"name": "C:\\Box"}, {"name": ""}, {"name": ".."}, {"name": "a\nb"}, {"name": "n" * 81}, {"link": "http://box.example"}, {"link": "javascript:alert(1)"}, {"link": "file:///x"}, {"id": "x"}, {"path": "/x"}):
            self.assertEqual(set_to(dict(good, **wrong))[0], 400, wrong)
        self.assertEqual(set_to("x")[0], 400)
        self.assertEqual(set_to(good)[0], 200)
        blake = json.loads((self.blake.board_dir / "team.json").read_text())["token"]
        self.assertEqual(self.hub.call("POST", "/api/team", {"folder": None}, token=blake)[0], 403)

    def test_a_folder_of_before_keeps_its_meaning(self):
        self.shared(self.blake)
        key = self.alice.call("GET", "/api/team")[1]["link"]["key"]
        self.sends(self.alice, attach(self.alice, "a.pdf", PDF), to=["blake"], text="Old.", card="w12", first=True, inTeam=key)
        line, = lines_of(self.note(self.blake, "Old.")[1])
        sync(self.alice, self.blake)
        new = set_folder(self.alice, "web shop files")
        self.until(lambda: (self.files(self.blake)["folder"] or {}).get("id") == new)
        files = self.files(self.blake)
        self.assertEqual(([one["name"] for one in files["before"]], files["before"][0]["endedBy"], files["mapped"]), (["team files"], "Alice", [files["before"][0]["id"]]))
        self.assertEqual(press(self.blake, "look", lines=[line])["lines"][line]["state"], "here")
        press(self.blake, "open", line=line)
        # Back to the first one: it has its id still, and is no folder of before.
        first = set_folder(self.alice, "team files")
        self.assertEqual(([one["name"] for one in self.files(self.alice)["before"]], first), (["web shop files"], files["before"][0]["id"]))


    def test_a_folder_that_is_removed_takes_no_new_file_and_the_old_ones_open(self):
        self.shared(self.blake)
        key = self.alice.call("GET", "/api/team")[1]["link"]["key"]
        self.sends(self.alice, attach(self.alice, "a.pdf", PDF), to=["blake"], text="Old.", card="w12", first=True, inTeam=key)
        line, = lines_of(self.note(self.blake, "Old.")[1])
        sync(self.alice, self.blake)
        before = sorted(str(path) for path in place(self.alice).rglob("*"))
        press(self.blake, "remove", 403)
        press(self.alice, "remove")
        self.until(lambda: self.files(self.blake)["folder"] is None)
        self.assertEqual((self.files(self.blake)["before"][0]["endedBy"], sorted(str(path) for path in place(self.alice).rglob("*"))), ("Alice", before))
        self.assertIn("no folder", self.sends(self.alice, attach(self.alice, "b.pdf", PDF), status=409, to=["blake"], text="New.", card="w12", first=True, inTeam=key)["error"])
        press(self.blake, "open", line=line)


    def test_a_team_that_was_left_opens_nothing_here(self):
        """The folder of a team that the board has left lies on this computer still, and a line could name a file in it."""
        folder_id = self.shared(self.blake)
        self.sends(self.alice, attach(self.alice, "a.pdf", PDF), to=["blake"], text="Old.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        line, = lines_of(self.note(self.blake, "Old.")[1])
        sync(self.alice, self.blake)
        press(self.blake, "open", line=line)
        self.team(self.blake, "leave")
        self.until(lambda: self.blake.team_state() == "not joined")
        self.assertEqual(press(self.blake, "look", lines=[line])["lines"][line]["state"], "unknown")
        press(self.blake, "open", 409, line=line)
        press(self.blake, "show", 409, line=line)
        press(self.blake, "folder", 404, id=folder_id)
        self.assertEqual(len(opened(self.blake)), 1)

    def test_the_hub_and_the_boards_have_one_rule_for_the_name(self):
        for name in ("team files", "\u00c9quipe\u00a0fichiers", "\u30c1\u30fc\u30e0\u3000\u5171\u6709", "party\U0001fae0", " a", "a ", "\u00a0a", ". .", "..", "", "a/b", "a\\b", "a\u202eb", "a\u200bb", "a\nb", "a\u2028b", "e\u0301", "n" * 80, "n" * 81, "a\ue000", "a\uffff"):
            self.assertEqual(river_hub.is_folder_name(name), bool(board_teamfiles.folder_name(name)), repr(name))
        folder = {"id": "0" * 16, "name": "\u00c9quipe\u00a0fichiers", "link": LINK}
        self.assertEqual((river_hub.folder_problem(folder), river_hub.folder_problem(dict(folder, name="a\u202eb")) != ""), ("", True))


class DiscussionFileTest(FilesCase):
    def test_a_line_takes_a_file_along(self):
        self.shared(self.blake)
        ask = lambda member, act, **body: press(member, "/api/shared/" + act, **body)
        self.until(lambda: ask(self.alice, "list")["can"] and ask(self.blake, "list")["can"])
        card = ask(self.alice, "create", title="How do the orders go?", text="This month?", press=secrets.token_hex(12))["card"]
        forged = board_teamfiles.pointer_line("team files", "2026-12", "x.pdf", 5, "0" * 16, "1" * 16)
        ask(self.alice, "line", card=card, text="See the list.\n" + forged, press=secrets.token_hex(12), teamFiles=[attach(self.alice, "orders.xlsx", b"PK\x03\x04")], filesFor=files_for(self.alice))
        words = lambda: [line["text"] for line in ask(self.blake, "read", card=card)["lines"]] if any(row["id"] == card for row in ask(self.blake, "list")["cards"]) else []
        self.until(lambda: len(words()) == 2)
        line, = lines_of(words()[1])
        self.assertEqual((board_teamfiles.Pointer(line).name, "File, not attached" in words()[1]), ("orders.xlsx", True))


class AgentCopyTest(FilesCase):
    def test_the_agent_gets_a_copy_with_the_tick_alone(self):
        self.shared(self.blake)
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), attach(self.alice, "setup notes.txt", b"words"), to=["blake"], text="Here.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        card, words = self.note(self.blake, "Here.")
        line, other = lines_of(words)
        sync(self.alice, self.blake)
        hand = lambda status=200, **body: press(self.blake, "/api/team/takeandsend", status, **dict({"card": card, "text": "Compare them.", "withNote": True, "clientId": secrets.token_hex(12)}, **body))
        hand(403, withFiles=[line], page=False)
        forged = board_teamfiles.pointer_line("team files", board_teamfiles.Pointer(line).month, "prices.pdf", len(PDF), board_teamfiles.Pointer(line).folder, "1" * 16)
        hand(404, withFiles=[forged])
        attachments = self.blake.board_dir / "attachments"
        self.assertEqual((list(attachments.glob("*")) if attachments.exists() else [], self.docs(self.blake, "streams")[card]["state"]), ([], "incoming"))
        hand(withFiles=[line])
        files = [item["files"] for item in self.docs(self.blake, "items").values() if item.get("askedBy") == "you" and item.get("files")]
        self.assertEqual([(file["name"], file["type"], file["size"]) for file in files[0]], [("prices.pdf", "application/pdf", len(PDF))])
        self.assertEqual((attachments / files[0][0]["id"]).read_bytes(), PDF)
        self.assertNotIn(self.blake.home.name, json.dumps(self.docs(self.blake, "items")))
        self.assertEqual(other in words, True)

    def test_a_file_that_was_changed_is_not_handed_on(self):
        self.shared(self.blake)
        self.sends(self.alice, attach(self.alice, "prices.pdf", PDF), to=["blake"], text="Here.", card="w12", first=True, inTeam=self.alice.call("GET", "/api/team")[1]["link"]["key"])
        card, words = self.note(self.blake, "Here.")
        sync(self.alice, self.blake)
        next(place(self.blake).rglob("prices.pdf")).write_bytes(b"%PDF other")
        self.assertIn("not the file that was sent", press(self.blake, "/api/team/takeandsend", 409, card=card, text="x", withNote=True, withFiles=lines_of(words))["error"])


class OlderHubTest(FilesCase):
    def test_an_older_server_is_named(self):
        """A hub that keeps no folder sends none in its team.json."""
        self.until(lambda: self.files(self.alice)["can"])
        self.alice.stop()
        path = self.alice.board_dir / "data" / "team_cache.json"
        cache = json.loads(path.read_text())
        self.hub.stop()
        path.write_text(json.dumps(dict(cache, folder=None)))
        self.alice.start()
        self.assertFalse(self.files(self.alice)["can"])
        make_place(self.alice)
        press(self.alice, "choose", new=True, typed=str(place(self.alice)))
        self.assertTrue(re.search(r"older than \d", press(self.alice, "set", 409, path=str(place(self.alice)), link=LINK)["error"]))


if __name__ == "__main__":
    unittest.main()
