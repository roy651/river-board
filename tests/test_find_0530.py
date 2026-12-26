"""Tests of "Find running sessions" on the whole machine: which sessions it shows and with what, Connect for a session whose folder has
no board, and its Cancel (board_found.py, board_connect.py, board_waker.py and the page's lines).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_find_0530.py

No agent runs here. A script stands for the `claude` command, and shells with the names of Codex, Bob and Antigravity, in terminals of
their own, stand for those. The folders are all in temporary ones, and what else runs on the machine is left out of the checks.
"""

import fcntl
import json
import os
import pty
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_page_0430
import test_team3_page
from test_board import CHROME, SKILL, wait_until
from test_connect_0510 import CONNECT_STUB, STAND_IN_CLAUDE, ConnectBase, ago, offer
from test_layout_0380 import card, probe_in_frame
from test_sessions import ALPHA_ID, CODEX_ID, OTHER_ID, THIRD_ID

sys.path.insert(0, str(SKILL))
import agent  # noqa: E402
import board_found  # noqa: E402
import board_offers  # noqa: E402
import board_platform  # noqa: E402

POSIX = os.name == "posix"


class FindBase(ConnectBase):
    def setUp(self):
        super().setUp()
        self.place = Path(tempfile.mkdtemp(prefix="board-claude-")).resolve()
        (self.place / "claude").write_text(STAND_IN_CLAUDE % (self.place / "asked", self.place / "listed.json"))
        (self.place / "claude").chmod(0o755)
        os.environ["PATH"] = str(self.place) + os.pathsep + os.environ["PATH"]  # put back by BoardTest's patch
        self.home = Path(os.environ["HOME"]).resolve()
        self.private = self.home / "Development" / "private"
        self.private.mkdir(parents=True)

    def lists(self, *entries):
        """What `claude agents --json` says: (session id, folder, more) each. Without a pid it is this test's process."""
        found = [dict({"sessionId": sid, "cwd": str(folder), "kind": "interactive", "name": "n-" + sid[:1], "startedAt": 1782990000000 + 60000 * number, "status": "idle", "pid": os.getpid()}, **more)
                 for number, (sid, folder, more) in enumerate(entries)]
        (self.place / "listed.json").write_text(json.dumps(found))

    def find(self):
        """The rows of the sessions this test made, by session id, after a press on Find running sessions."""
        status, answer = self.call("POST", "/api/connect/find", {"page": True})
        self.assertEqual(status, 200, answer)
        self.answer = answer
        return self.rows()

    def rows(self):
        return {row["sid"]: row for row in self.offers()}

    def another_board(self, title="Garden", **files):
        """A board of this machine in a folder of its own, listed as its server lists it."""
        other = Path(tempfile.mkdtemp(prefix="board-other-")).resolve()
        (other / ".claude" / "board" / "data" / "meta").mkdir(parents=True)
        (other / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": title, "session": "garden"}))
        (self.board_home / "boards").mkdir(exist_ok=True)
        (self.board_home / "boards" / (other.name + ".json")).write_text(json.dumps({"project": str(other)}))
        return other

    def pointer(self, folder=None):
        return (folder or self.private) / ".claude" / "board.json"


class FindEverywhereTest(FindBase):
    def test_a_session_in_a_folder_without_a_board_shows_what_connect_means_there(self):
        for name in ("zoo", "Alpha", "beta", "gamma", "delta"):
            (self.private / name / ".git").mkdir(parents=True)
        (self.private / "zoo" / ".git").rmdir()
        (self.private / "zoo" / ".claude").mkdir()
        (self.private / "notes").mkdir()                                       # no work in it
        (self.private / "own" / ".claude").mkdir(parents=True)
        (self.private / "own" / ".claude" / "board.json").write_text("{}")     # a board of its own
        (self.private / "deep" / "er" / ".git").mkdir(parents=True)            # two levels down
        (self.private / "linked").symlink_to(self.private / "beta")
        self.lists((ALPHA_ID, self.project, {}), (OTHER_ID, self.private, {"name": "private-6c"}))
        self.start_server()
        rows = self.find()
        self.assertEqual((self.answer, list(rows)), ({"found": 2, "missed": []}, [OTHER_ID, ALPHA_ID]))   # the newest first
        row = rows[OTHER_ID]
        self.assertEqual((row["place"], row["folder"], row["title"], row["doing"], row["state"], row["reached"]), ("elsewhere", "~/Development/private", "private-6c", "idle", "new", False))
        self.assertEqual((row["below"], row["more"], row["why"], row["name"]), (["Alpha", "beta", "delta"], 2, "", "private"))
        self.assertEqual((rows[ALPHA_ID]["place"], rows[ALPHA_ID]["folder"], rows[ALPHA_ID]["type"]), ("here", "", "/reload-plugins"))
        self.assertFalse((self.private / ".claude").exists())

    def test_what_is_on_a_board_already_or_no_session_of_a_person_is_not_shown(self):
        other = self.another_board()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"garden": THIRD_ID}))
        (other / ".claude" / "board" / "data" / "meta" / "mirror.json").write_text(json.dumps({"id": "mirror", "data": {"helperId": "abcd1234"}}))
        helper, printing = "abcd1234-0000-4000-8000-000000000000", "eeeeeeee-0000-4000-8000-000000000000"
        script = self.place / "asks"
        script.write_text("while :; do sleep 1; done\n")
        prints = subprocess.Popen(["claude", str(script), "-p", "words"], executable="/bin/sh")
        self.processes.append(prints)
        self.lists((ALPHA_ID, other, {}), (THIRD_ID, self.private, {}), (helper, other, {}), (printing, self.private, {"pid": prints.pid}))
        self.start_server()
        rows = self.find()
        self.assertEqual(set(rows), {ALPHA_ID})
        self.assertEqual((rows[ALPHA_ID]["place"], rows[ALPHA_ID]["board"], rows[ALPHA_ID]["name"]), ("other", "Garden", ""))
        self.assertEqual(self.press(ALPHA_ID, name="docs")[0], 409)
        self.assertEqual(json.loads(self.pointer(other).read_text())["mode"], "local")

    def test_where_connect_does_not_join_the_folder_and_why(self):
        why = lambda folder: board_found.why_not_to_join(Path(folder).resolve())
        self.assertIn("is your home folder", why(self.home))
        self.assertIn("Your home folder is in its folder", why(self.home.parent))
        self.assertIn("Your home folder is in its folder", why("/"))
        with mock.patch.dict(os.environ, {"HOME": "/nowhere/at/all"}):   # the home folder of a test is in the one for temporary files
            self.assertIn("temporary files", why(tempfile.gettempdir()))
            self.assertIn("temporary files", why("/tmp"))
        self.assertIn("is gone", why(self.home / "nowhere"))
        self.assertEqual(why(self.private), "")
        (self.private / "settings").mkdir()
        (self.private / ".claude").symlink_to(self.private / "settings")
        self.assertIn("a link", why(self.private))
        (self.private / ".claude").unlink()
        (self.private / ".claude").mkdir()
        self.pointer().symlink_to(self.private / "nowhere")
        self.assertIn("board.json already", why(self.private))
        self.pointer().unlink()
        for folder in (self.private / ".claude", self.private):
            folder.chmod(0o500)
            try:
                if os.geteuid() != 0:
                    self.assertIn("may not write", why(self.private))
            finally:
                folder.chmod(0o700)
            if folder != self.private:
                folder.rmdir()

    def test_the_page_is_told_why_and_a_press_all_the_same_changes_nothing(self):
        self.lists((ALPHA_ID, self.home, {}))
        self.start_server()
        row = self.find()[ALPHA_ID]
        self.assertIn("is your home folder", row["why"])
        self.assertEqual((row["below"], row["place"]), ([], "elsewhere"))
        status, answer = self.press(name="docs")
        self.assertEqual(status, 409)
        self.assertIn("is your home folder", json.dumps(answer))
        self.assertEqual([place.name for place in self.home.iterdir()], ["Development"])

    def test_without_ps_the_others_are_said_to_be_missing(self):
        (self.place / "ps").write_text("#!/bin/sh\nexit 1\n")
        (self.place / "ps").chmod(0o755)
        self.lists((ALPHA_ID, self.private, {}))
        self.start_server()
        self.assertEqual(set(self.find()), {ALPHA_ID})
        self.assertEqual(self.answer, {"found": 1, "missed": ["Codex, Bob and Antigravity could not be looked for."]})


class ConnectElsewhereTest(FindBase):
    def found_in_private(self, folder=None, sid=ALPHA_ID, **more):
        """A session that runs in ~/Development/private, found, with a process of its own."""
        self.claude = self.session()
        self.lists((sid, folder or self.private, dict({"pid": self.claude.pid}, **more)))
        self.start_server()
        return self.find()[sid]

    def test_the_press_joins_the_folder_and_the_session_hears_of_it_after_its_next_turn_once(self):
        self.found_in_private()
        self.assertEqual(self.said(self.waker(session=self.claude, folder=self.private)), (0, ""))  # it began in a folder without a board
        self.assertEqual(self.press(name=" my  notes ")[0], 200)
        self.assertEqual(json.loads(self.pointer().read_text()), {"mode": "joined", "board": str(self.project.resolve()), "session": "my notes"})
        time.sleep(1.1)  # the hook begins later than the press, by the second
        row = self.rows()[ALPHA_ID]
        self.assertEqual((row["state"], row["name"], row["folder"], row["type"]), ("joining", "my notes", "~/Development/private", ""))
        code, text = self.said(self.waker(session=self.claude, folder=self.private, source=None))
        self.assertEqual(code, 2)
        self.assertIn("pressed Connect for this session on their board Test", text)
        self.assertIn("on that board now as my notes, one of its sessions", text)
        self.assertEqual(self.rows()[ALPHA_ID]["state"], "connecting")
        # Neither after its next turn nor when the conversation is opened again.
        again = self.waker(session=self.claude, folder=self.private, source=None)
        time.sleep(2.5)
        self.assertIsNone(again.poll())
        self.claude.kill()
        self.claude.wait()
        self.assertEqual(self.said(again), (0, ""))
        resumed = self.waker(folder=self.private, source="resume")
        time.sleep(2.5)
        self.assertIsNone(resumed.poll())
        self.assertEqual(self.press(answer="cancel")[0], 409)
        self.assertTrue(self.pointer().exists())

    def test_a_session_resumed_before_it_heard_of_the_press_is_told(self):
        self.found_in_private()
        self.press(name="docs")
        self.claude.kill()
        self.claude.wait()
        self.assertEqual(self.rows()[ALPHA_ID]["state"], "ended")
        time.sleep(1.1)
        self.assertEqual(self.said(self.waker(folder=self.private, source="resume"))[0], 2)

    def test_a_session_that_listened_after_the_press_by_itself_is_not_told(self):
        self.found_in_private()
        self.press(name="docs")
        _, waiter = self.waiter_stream("docs", ALPHA_ID)   # the person typed /board
        hook = self.waker(session=self.claude, folder=self.private, source=None)
        time.sleep(2.5)
        self.assertIsNone(hook.poll())
        self.assertEqual((self.rows(), self.press(answer="cancel")[0]), ({}, 409))
        self.close(waiter, "docs")

    def test_a_hook_of_an_older_version_gets_the_press_by_try_again(self):
        """It offers the session and takes the press for one of an earlier time."""
        self.found_in_private()
        self.press(name="docs")
        answers = board_offers.answers(self.project)
        answers[ALPHA_ID]["at"] = ago(minutes=9)
        self.set_file("connect/answers.json", answers)
        self.assertEqual((self.rows()[ALPHA_ID]["state"], self.rows()[ALPHA_ID]["type"]), ("joining", "/reload-plugins"))
        old = dict(sid=ALPHA_ID, agent="claude", folder=str(self.private), title="", source=None, pid=self.claude.pid, waker=1)
        board_offers.write_json(board_offers.path_of(self.project, ALPHA_ID), dict(old, at=ago(seconds=30)))
        self.assertEqual(self.rows()[ALPHA_ID]["state"], "connecting")
        board_offers.write_json(board_offers.path_of(self.project, ALPHA_ID), dict(old, at=ago(minutes=3)))
        row = self.rows()[ALPHA_ID]
        self.assertEqual((row["state"], row["type"]), ("late", "Work on the board as docs"))
        self.assertEqual(self.press(name="docs")[0], 200)
        self.assertNotIn("joins", board_offers.answer_of(self.project, ALPHA_ID))

    def test_a_session_below_the_joined_folder_shows_as_a_new_one(self):
        self.found_in_private()
        self.press(name="docs")
        below = self.private / "site"
        below.mkdir()
        hook = self.waker(OTHER_ID, folder=below)
        self.offered(OTHER_ID)
        row = self.rows()[OTHER_ID]
        self.assertEqual((row["state"], row["reached"], row["folder"], row["name"]), ("new", True, "~/Development/private/site", "site"))
        self.assertEqual(self.press(OTHER_ID, name="docs")[0], 409)  # the first one joins under it
        self.assertEqual(self.press(OTHER_ID, name="site")[0], 200)
        self.assertEqual(self.said(hook)[0], 2)

    def test_names_that_are_refused(self):
        row = self.found_in_private()
        self.assertEqual(row["name"], "private")
        for name, status in (("home", 409), (" \n", 400), (None, 400)):
            self.assertEqual(self.press(name=name)[0], status, name)
        _, waiter = self.waiter_stream("docs", OTHER_ID)
        self.assertEqual(self.press(name="docs")[0], 409)
        self.close(waiter, "docs")
        self.assertEqual(self.call("POST", "/api/connect", {"sid": ALPHA_ID, "answer": "connect", "name": "notes"})[0], 403)
        self.assertFalse((self.private / ".claude").exists())

    def test_the_page_cannot_name_a_folder(self):
        self.found_in_private()
        self.assertEqual(self.press(name="notes", folder=str(self.home), cwd=str(self.home), place="here")[0], 200)
        self.assertTrue(self.pointer().exists())
        self.assertFalse(self.pointer(self.home).exists())

    def test_of_two_presses_at_once_one_joins_the_folder(self):
        self.claude = self.session()
        self.lists(*[(sid, self.private, {"pid": self.claude.pid}) for sid in (ALPHA_ID, OTHER_ID)])
        self.start_server()
        self.find()
        found, gate = [], threading.Barrier(4)

        def press(sid, name):
            gate.wait()
            found.append((self.press(sid, name=name)[0], name))
        threads = [threading.Thread(target=press, args=(sid, name)) for sid, name in ((ALPHA_ID, "one"), (ALPHA_ID, "two"), (OTHER_ID, "three"), (OTHER_ID, "four"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(status for status, _ in found), [200, 409, 409, 409])
        self.assertEqual(json.loads(self.pointer().read_text())["session"], next(name for status, name in found if status == 200))

    def test_a_pointer_that_came_after_the_look_stays(self):
        self.found_in_private()
        self.pointer().parent.mkdir()
        self.pointer().write_text('{"mode": "joined", "board": "/nowhere", "session": "x"}')
        self.assertEqual(self.press(name="docs")[0], 409)
        self.assertIn("/nowhere", self.pointer().read_text())
        with self.assertRaises(FileExistsError):
            board_offers.write_pointer(self.private, self.project, "docs")

    def test_a_folder_that_went_meanwhile_is_not_made_again(self):
        self.found_in_private()
        self.private.rmdir()
        status, answer = self.press(name="docs")
        self.assertEqual((status, "is gone" in json.dumps(answer)), (409, True))
        self.assertFalse(self.private.exists())

    def test_a_linked_folder_is_joined_at_its_real_place(self):
        link = self.home / "work"
        link.symlink_to(self.private)
        self.assertEqual(self.found_in_private(link)["folder"], "~/Development/private")
        self.assertEqual(self.press(name="docs")[0], 200)
        self.assertTrue(self.pointer().is_file())
        time.sleep(1.1)
        self.assertEqual(self.said(self.waker(session=self.claude, folder=link, source=None))[0], 2)

    def test_cancel_takes_back_only_what_connect_wrote(self):
        self.found_in_private()
        self.press(name="docs")
        self.assertEqual(self.press(name="docs")[0], 409)          # it joins already
        self.assertEqual(self.press(answer="cancel"), (200, {"answer": "cancel", "said": ""}))
        self.assertFalse((self.private / ".claude").exists())
        self.assertEqual((self.rows()[ALPHA_ID]["state"], self.rows()[ALPHA_ID]["place"]), ("new", "elsewhere"))
        self.assertEqual(self.said(self.waker(session=self.claude, folder=self.private, source=None)), (0, ""))
        # A .claude folder with files of the person stays.
        self.pointer().parent.mkdir()
        (self.private / ".claude" / "settings.json").write_text("{}")
        self.press(name="docs")
        self.press(answer="cancel")
        self.assertEqual([path.name for path in (self.private / ".claude").iterdir()], ["settings.json"])

    def test_cancel_leaves_a_pointer_that_was_changed_since(self):
        self.found_in_private()
        self.press(name="docs")
        changed = self.pointer().read_text().replace('"docs"', '"mine"')
        self.pointer().write_text(changed)
        self.assertIn("changed since", json.dumps(self.press(answer="cancel")[1]))   # a refusal when the board saw the change by itself before the press
        self.assertEqual(self.pointer().read_text(), changed)
        self.assertNotEqual(self.rows().get(ALPHA_ID, {}).get("state"), "joining")

    def test_not_this_one_before_a_connect_changes_no_file(self):
        self.found_in_private()
        self.assertEqual(self.press(answer="no")[0], 200)
        self.assertEqual(self.rows(), {})
        self.assertEqual((list(self.private.iterdir()), board_offers.answers(self.project)), ([], {}))
        self.assertEqual(set(self.find()), {ALPHA_ID})

    def test_a_session_that_waits_to_join_outlives_the_answer_of_the_search_and_the_server(self):
        server = self.found_in_private() and self.processes[-1]
        self.press(name="docs")
        self.call("POST", "/api/connect/find", {"page": True, "forget": True})
        server.terminate()
        server.wait()
        self.start_server()
        self.assertEqual(self.rows()[ALPHA_ID]["state"], "joining")
        # Another conversation in the same window: the press was for the one before.
        self.waker(OTHER_ID, session=self.claude, folder=self.private, source="clear")
        self.offered(OTHER_ID)
        self.assertEqual({sid: row["state"] for sid, row in self.rows().items()}, {OTHER_ID: "new"})
        self.assertTrue(self.pointer().exists())

    def test_the_folder_of_a_session_that_ended_can_be_kept(self):
        self.found_in_private()
        self.press(name="docs")
        self.claude.kill()
        self.claude.wait()
        self.assertEqual(self.rows()[ALPHA_ID]["state"], "ended")
        self.assertEqual(self.press(answer="no")[0], 200)
        self.assertEqual((self.rows(), self.pointer().exists()), ({}, True))


@unittest.skipUnless(POSIX, "there is no list of terminals to read on Windows")
class ProgramsTest(FindBase):
    def setUp(self):
        super().setUp()
        self.terminals = []

    def tearDown(self):
        for master in self.terminals:  # first: a program does not end while its terminal holds words that nobody reads
            os.close(master)
        super().tearDown()

    def program(self, name, folder, *arguments, terminal=True, starter=None):
        """A shell that ps shows as `name` with these arguments. The first is a file in the folder, which it runs."""
        script = folder / arguments[0]
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(starter or "while :; do sleep 1; done\n")
        options = {}
        if terminal:
            master, slave = pty.openpty()
            self.terminals.append(master)
            options = {"stdin": slave, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "preexec_fn": lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0)}
        process = subprocess.Popen([name, *arguments], executable="/bin/bash", cwd=str(folder), start_new_session=True, **options)
        if terminal:
            os.close(slave)
        self.processes.append(process)
        self.addCleanup(board_platform.end_group, process.pid)
        return process

    def starts_codex(self, name, folder, script):
        """A program that starts Codex in its own terminal."""
        (folder / "words").write_text("while :; do sleep 1; done\n")
        process = self.program(name, folder, script, starter="(exec -a codex /bin/bash ./words) & wait\n")
        started = lambda: [kind for parent, _, _, kind in board_platform.programs_of_the_person(board_found.kind_of).values() if parent == process.pid] == ["codex"]
        self.assertTrue(wait_until(started, 10), "it started no Codex")
        return process

    def folder(self, name):
        (self.private / name).mkdir(exist_ok=True)
        return self.private / name

    def mine(self, rows):
        """The rows in this test's folders: whatever runs on this machine is not its business."""
        return {(row["agent"], row["folder"]): row for row in rows.values() if row["folder"].startswith("~/Development") or row["folder"] in ("", "src")}

    def test_agents_in_a_terminal_show_with_what_to_type(self):
        self.lists()
        self.program("codex", self.folder("my shop"), "fix")
        self.program("node", self.folder("garden"), "bin/bob")
        (self.project / "src").mkdir()
        self.program("agy", self.project / "src", "chat")
        self.start_server()
        rows = self.mine(self.find())
        self.assertEqual(set(rows), {("Codex", "~/Development/private/my shop"), ("Bob", "~/Development/private/garden"), ("Antigravity", "src")})
        shop = rows["Codex", "~/Development/private/my shop"]
        self.assertEqual((shop["place"], shop["reached"], shop["terminal"], shop["name"], shop["why"]), ("program", False, True, "", ""))
        self.assertEqual(shop["type"], "cd '" + str(self.private / "my shop") + "' && curl -fsSL https://raw.githubusercontent.com/roy651/river-board/main/install.sh | sh -s -- --agent codex")
        self.assertRegex(shop["at"], r"^20\d\d-\d\d-\d\dT")
        self.assertEqual((rows["Antigravity", "src"]["type"], rows["Antigravity", "src"]["terminal"]), (agent.AGENTS["antigravity"].BOARD_COMMAND, False))
        self.assertEqual(self.press(shop["sid"], name="docs")[0], 409)
        self.assertEqual(self.press(shop["sid"], answer="no")[0], 200)
        self.assertNotIn(("Codex", "~/Development/private/my shop"), self.mine(self.rows()))
        self.assertEqual(board_offers.answers(self.project), {})

    def test_those_a_board_or_an_app_started_and_those_that_answer_and_end_do_not_show(self):
        self.lists()
        self.program("codex", self.folder("a"), "app-server")
        self.program("codex", self.folder("b"), "exec", "words")
        self.program("codex", self.folder("c"), "fix", terminal=False)
        self.program("node", self.folder("d"), "bob", "acp")
        self.program("agy", self.folder("e"), "chat", "--print")
        self.starts_codex("python3", self.folder("f"), "board_server.py")
        self.program("codex", self.folder("seen"), "fix")
        self.start_server()
        self.assertEqual(set(self.mine(self.find())), {("Codex", "~/Development/private/seen")})

    def test_one_with_an_offer_on_this_board_does_not_show_twice_and_a_program_it_started_not_at_all(self):
        self.lists()
        self.starts_codex("node", self.folder("garden"), "bob")
        second = self.program("codex", self.folder("shop"), "fix")
        self.start_server()
        self.assertEqual(set(self.mine(self.find())), {("Bob", "~/Development/private/garden"), ("Codex", "~/Development/private/shop")})
        board_offers.write_offer(self.project, CODEX_ID, "codex", self.project, {"source": "startup"}, second.pid)
        self.assertEqual(set(self.mine(self.find())), {("Bob", "~/Development/private/garden"), ("Codex", "")})

    def test_the_words_of_a_command_line_stay_in_the_look(self):
        self.program("codex", self.folder("shop"), "fix", "SECRET-WORDS")
        table = board_platform.programs_of_the_person(board_found.kind_of)
        self.assertNotIn("SECRET", repr(table))
        self.assertIn("codex", {kind for _, _, _, kind in table.values()})

    def test_which_command_lines_are_a_session(self):
        for line, kind in (("codex", "codex"), ("/opt/bin/codex -m gpt resume", "codex"), ("codex -c a=b exec words", ""), ("codex app-server", ""), ("codex-helper", ""), ("bob", "bob"), ("node /opt/bin/bob chat", "bob"),
                           ("node --no-warnings /x/dist/bob.js", "bob"), ("node server.js bob", ""), ("node", ""), ("node /opt/bin/bob acp --log-level error", ""), ("node /opt/bin/bob -p words", ""), ("agy", "antigravity"),
                           ("agy acp", ""), ("agy -p words", ""), ("claude --model x -p words", board_found.PRINTS_ONLY), ("claude", ""), ("python3 /x/board_server.py --project /y", board_found.BOARD_SERVER), ("vim bob", "")):
            self.assertEqual(board_found.kind_of(line.split()), kind, line)

    def test_a_folder_with_letters_beyond_ascii(self):
        process = self.program("codex", self.folder("Gärten שלום"), "fix")
        self.assertEqual(board_platform.working_folders([process.pid]), {process.pid: str(self.private / "Gärten שלום")})
        with mock.patch.object(board_platform.os, "name", "nt"):
            self.assertIsNone(board_platform.programs_of_the_person(board_found.kind_of))


LONG = "~/Development/a-folder-with-a-rather-long-name/" + "and-more-of-it-" * 6


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    team = test_team3_page.PageChromeTest.team
    board = test_page_0430.PageTest.board

    def look(self, offers, script, width=1280):
        fixture = self.board([card("w1", 1, "running")])
        fixture["listening"]["offers"] = offers
        stub = CONNECT_STUB.replace("return {}; }", 'return { said: body.answer === "cancel" ? "It stays." : "" }; }').replace("found: 2 }", "found: 1, missed: [\"Codex could not be looked for.\"] }")
        with mock.patch.object(test_team3_page, "STUBS", test_team3_page.STUBS + stub):
            return probe_in_frame(self, width, fixture, script, ["--virtual-time-budget=20000"])

    def test_each_line_says_what_it_means_and_has_its_buttons(self):
        elsewhere = dict(place="elsewhere", reached=False, type="", folder="~/Development/private", title="private-6c")
        lines = {"elsewhere": offer("s1", **dict(elsewhere, name="private", below=["alpha", "beta", "delta"], more=2)), "alone": offer("s2", **dict(elsewhere, below=["alpha"])), "why": offer("s3", **dict(elsewhere, why="Its folder is your home folder.")),
                 "joining": offer("s4", **dict(elsewhere, state="joining", name="docs")), "slow": offer("s5", **dict(elsewhere, state="joining", name="docs", type="/reload-plugins")), "ended": offer("s6", **dict(elsewhere, state="ended", name="docs")),
                 "other": offer("s7", **dict(elsewhere, place="other", board="Garden")),
                 "program": offer("s8", place="program", reached=False, agent="Codex", folder="~/shop", type="cd x && curl", terminal=True, wakes=False),
                 "board": offer("s9", place="program", reached=False, agent="Bob", folder="~/garden", type="/open", board="Garden", wakes=False)}
        result = self.look(list(lines.values()), """
byId("offersMore").click(); await wait(50);
const rows = [...byId("offers").querySelectorAll(".offer")], result = { words: rows.map(r => r.querySelector(".offerwords").textContent), does: rows.map(r => r.querySelector(".offerdo").textContent), buttons: rows.map(r => buttons(r)) };
const box = byId("offerName-s1"); box.focus(); type(box, "notes"); key(box, "Enter"); await wait(50);
byId("offerName-s1").focus(); offers = offers.map(o => o.sid === "s1" ? Object.assign({}, o, { state: "joining" }) : o); drawOffers();
result.focus = document.activeElement.id;
byId("offerCancel-s4").focus(); byId("offerCancel-s4").click(); await wait(50); result.said = byId("offers").lastChild.textContent;
byId("newStream").click(); byId("findSessions").click(); await wait(50); result.found = byId("offers").lastChild.textContent;
finish(result);
""")
        words, does, shown = (dict(zip(lines, result[key])) for key in ("words", "does", "buttons"))
        self.assertIn("Running, on no board: private-6c Claude, in ~/Development/private, since ", words["elsewhere"])
        self.assertIn("Its folder ~/Development/private joins this board, and with it every folder below that has no board of its own (now: alpha, beta, delta and 2 others).", words["elsewhere"])
        self.assertIn("(now: alpha).", words["alone"])
        self.assertIn("Waiting for private-6c to join as docs. Write any message in that session once, then it joins.", words["joining"])
        self.assertIn("Nothing happens after a message?", words["slow"])
        self.assertIn("ended before it joined as docs", words["ended"])
        self.assertIn("belongs to the board Garden", words["other"])
        self.assertIn("Its folder has no board. This line in a terminal opens one there and connects Codex.", words["program"])
        self.assertIn("Bob joins the board Garden when you type this in it.", words["board"])
        self.assertIn("your home folder", words["why"])
        self.assertEqual((does["program"][:18], does["board"][:10]), ("Type in a terminal", "Type in it"))
        self.assertEqual(shown, {"elsewhere": ["Connect", "Not this one"], "alone": ["Connect", "Not this one"], "why": ["Not this one"], "joining": ["Cancel"], "slow": ["Copy", "Cancel"], "ended": ["Cancel", "Keep the folder"],
                                 "other": ["Not this one"], "program": ["Copy", "Not this one"], "board": ["Copy", "Not this one"]})
        self.assertEqual([body for name, body in result["calls"] if name == "answer"], [{"sid": "s1", "answer": "connect", "name": "notes"}, {"sid": "s4", "answer": "cancel"}])
        self.assertEqual(result["focus"], "offerCancel-s1")
        self.assertEqual((result["said"], result["found"]), ("It stays.Close", "Found 1 running session that is not on a board. Codex could not be looked for.Close"))

    def test_long_folders_fit_a_wide_and_a_narrow_page(self):
        rows = [offer("s1", place="elsewhere", reached=False, type="", folder=LONG, title="A long title " * 6, below=["b" * 60, "c" * 60, "d" * 60], more=9),
                offer("s2", place="elsewhere", reached=False, folder=LONG, state="joining", type="/reload-plugins", name="n" * 60),
                offer("s3", place="program", reached=False, agent="Codex", folder=LONG, type="cd " + LONG + " && curl -fsSL https://example.org/install.sh | sh", terminal=True, wakes=False)]
        for width in (1280, 430):
            with self.subTest(width):
                result = self.look(rows, """
const over = [...byId("offers").querySelectorAll(".offer *")].filter(n => n.getBoundingClientRect().right > n.closest(".offer").getBoundingClientRect().right + 1).map(n => n.tagName + n.className);
finish({ wide: document.documentElement.scrollWidth - innerWidth, over, shown: byId("offers").querySelectorAll(".offer").length });""", width)
                self.assertEqual((result["wide"] <= 0, result["over"], result["shown"]), (True, [], 3))


if __name__ == "__main__":
    unittest.main()
