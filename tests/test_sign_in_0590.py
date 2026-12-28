"""Tests of the button Sign in (board_login.py) and of what the board asks before it starts an agent that can be signed out: nothing of
such an agent runs without a window while it is, the window runs the adapter's own command and nothing of a request, and the board
goes on once.

No real program of an agent, no real terminal and no real `open` runs here: stand-ins are first on the PATH. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_sign_in_0590.py
"""

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_board import CHROME, wait_until
from test_antigravity_0490 import AntigravityTest
from test_codex_run_0510 import CodexTest
from test_driver_0420 import DriverTest
from test_layout_0380 import card, probe_in_frame
import test_first_steps
import test_start_page
import agent
import agent_antigravity
import agent_claude
import agent_codex
import board_driver
import board_login
import board_platform
import board_steps
import board_usage
from board_cards import Refused

OPENERS = ("open", "x-terminal-emulator", "gnome-terminal", "konsole", "xterm")


def openers(folder, runs=True):
    """Stand-ins for `open` and the terminals: they note what they were given in <folder>/opened, with the names of their variables in
    <folder>/variables, and run the file as a terminal does that is open already: with nothing of the board's environment, but for
    where the stand-ins of the agents have their files."""
    folder = Path(folder)
    run = ('for last; do :; done\nenv -i HOME="$HOME" PATH=/usr/bin:/bin FAKE_AGY="$FAKE_AGY" FAKE_CODEX="$FAKE_CODEX" FAKE_BOB="$FAKE_BOB" "$last" > "' + str(folder) + '/window" 2>&1 < /dev/null\n') if runs else ""
    for name in OPENERS:
        body = 'echo "' + name + ' $*" >> "' + str(folder) + '/opened"\nenv | sed "s/=.*//" > "' + str(folder) + '/variables"\n' + run
        (folder / name).write_text("#!/bin/sh\n" + body + "exit 0\n")
        (folder / name).chmod(0o755)


def opened(folder):
    path = Path(folder) / "opened"
    return path.read_text().splitlines() if path.exists() else []


class GuardOfAntigravityTest(AntigravityTest):
    def setUp(self):
        super().setUp()
        os.environ["DISPLAY"] = ":7"   # BoardTest puts the environment back
        openers(self.bob / "bin")

    def press(self, headers=None, **body):
        origin = {"Origin": "http://127.0.0.1:" + str(self.info["port"])}
        return self.call("POST", "/api/sign-in", dict({"agent": "antigravity", "page": True}, **body), headers=origin if headers is None else headers)

    def test_signed_out_no_turn_starts_its_program(self):
        (self.fake / "signed_out").touch()
        self.write("Hello")
        (_, item), = self.open_asks()
        self.assertEqual((item["title"], item["drive"]["hold"], item["blocks"][1]["v"]), ("Sign in to Antigravity", "signin", "agy login"))
        self.assertEqual((self.heard("arguments"), len(self.heard("status")), opened(self.bob / "bin")), ([], 1, []))
        self.assertTrue(wait_until(lambda: self.store.driver.recent_turns() == [], 5))  # it takes no place in the hour: that goes back just after the ask is there

    def test_it_is_asked_once_for_each_start_and_one_that_does_not_say_is_started(self):
        self.closed(self.write("One"))
        self.assertEqual((len(self.heard("status")), len(self.heard("arguments"))), (1, 1))
        (self.fake / "no_answer").touch()
        self.closed(self.write("Two"))
        self.assertEqual((len(self.heard("status")), len(self.heard("arguments"))), (2, 2))

    def test_the_press_opens_the_window_and_the_board_goes_on_once(self):
        (self.fake / "signed_out").touch()
        note = self.write("Hello")
        (ask, _), = self.open_asks()
        with mock.patch.object(board_login, "ASK_SECONDS", 0.1):
            self.assertEqual(self.press(), (200, {"state": "waiting"}))
            self.closed(note, ask)
        login, = self.heard("login")
        self.assertEqual((login["given"], Path(login["folder"]).resolve()), (["login"], Path(os.environ["HOME"]).resolve()))
        self.assertFalse([name for name in (self.bob / "bin" / "variables").read_text().split() if name.startswith(("ANTIGRAVITY_", "RIVER_BOARD_"))])
        self.assertEqual(self.item(ask)["answer"], "You are signed in, so Antigravity went on by itself.")
        self.assertEqual((self.store.driver.sign_ins.view(), self.store.driver.sign_ins.waits()), ({}, False))
        self.stays(lambda: len(self.heard("prompt")) == 1)
        self.assertEqual((len(opened(self.bob / "bin")), self.asks()), (1, []))
        self.assertEqual((self.bob / "bin" / "window").read_text().split("\n")[0], "This window is for signing in to Antigravity. River Board opened it.")
        self.assertTrue((self.bob / "bin" / "window").read_text().rstrip().endswith("You can close this window."))

    def test_only_the_page_may_press_and_nothing_of_its_words_runs(self):
        (self.fake / "signed_out").touch()
        for headers, more in (({}, {}), (None, {"page": False}), ({"Origin": "http://127.0.0.1:1"}, {}), ({}, {"phone": True})):
            self.assertEqual(self.press(headers, **more)[0], 403)
        for name in ("agy; touch x", "../agy", "", None, ["antigravity"], {"agent": "antigravity"}):
            self.assertEqual(self.press(agent=name)[0], 400, name)
        self.assertEqual(opened(self.bob / "bin"), [])
        # What else a request says is not looked at.
        with mock.patch.object(board_login, "ASK_SECONDS", 0.1):
            self.assertEqual(self.press(command="touch x", again="; touch x", path="/x", item="; touch x"), (200, {"state": "waiting"}))
            self.assertTrue(wait_until(lambda: self.heard("login"), 5))
            self.assertTrue(wait_until(lambda: not self.store.driver.sign_ins.waits(), 5))
        self.assertNotIn("touch", (self.board_home / "sign-in-antigravity.command").read_text())

    def test_a_board_that_runs_no_agents_opens_nothing(self):
        with mock.patch.dict(os.environ, {board_driver.OFF_VARIABLE: "off"}):
            self.assertEqual(self.press()[0], 409)
        self.assertEqual(opened(self.bob / "bin"), [])

    def test_a_new_ask_begins_without_what_became_of_the_last_press(self):
        openers(self.bob / "bin", runs=False)
        (self.fake / "signed_out").touch()
        self.write("Hello")
        (ask, _), = self.open_asks()
        self.store.driver.sign_ins.note("antigravity", "stopped")
        self.answer(ask, "Try again")  # which starts it all the same, and it says itself that it is signed out
        self.assertTrue(wait_until(lambda: self.asks() and self.asks()[0][0] != ask, 10))
        self.assertEqual((self.store.driver.sign_ins.view(), [entry["given"] for entry in self.heard("arguments")], board_login.works_without()), ({}, [["acp"]], set()))
        self.store.driver.sign_ins.note("antigravity", "waiting")
        self.store.driver.sign_ins.forget("antigravity")
        self.assertTrue(self.store.driver.sign_ins.waits())

    def test_one_that_works_without_a_sign_in_is_started_after_try_again_and_asked_no_more(self):
        """As with a key in place of the Google account: its status says "not signed in", and its turns run."""
        (self.fake / "status_out").touch()
        note = self.write("Hello")
        (ask, _), = self.open_asks()
        self.assertEqual(self.heard("arguments"), [])
        self.answer(ask, "Try again")
        self.closed(note, ask)
        self.assertTrue(wait_until(lambda: board_login.works_without() == {"antigravity"}, 5))
        asked = len(self.heard("status"))
        self.closed(self.write("And now?"))
        self.assertEqual((len(self.heard("prompt")), len(self.heard("status")), self.asks()), (2, asked, []))
        self.assertFalse(board_login.signed_out(agent_antigravity))  # nor for the usage numbers
        self.assertIn("sign-in-not-needed.json", [path.name for path in board_login.files()])
        # Until its own error says that it is signed out.
        (self.fake / "signed_out").touch()
        self.write("Once more")
        self.open_asks()
        self.assertEqual((board_login.works_without(), board_login.signed_out(agent_antigravity)), (set(), True))

    def test_a_turn_that_cannot_keep_what_it_learned_is_over_all_the_same(self):
        (self.board_home / "sign-in-not-needed.json").mkdir()
        (self.fake / "status_out").touch()
        note = self.write("Hello")
        (ask, _), = self.open_asks()
        self.answer(ask, "Try again")
        self.closed(note, ask)
        self.stays(lambda: self.asks() == [] and len(self.heard("prompt")) == 1, 1)

    def test_a_turn_after_a_real_sign_in_keeps_nothing(self):
        (self.fake / "signed_out").touch()
        note = self.write("Hello")
        (ask, _), = self.open_asks()
        (self.fake / "signed_out").unlink()
        self.answer(ask, "Try again")
        self.closed(note, ask)
        self.stays(lambda: board_login.works_without() == set(), 0.5)

    def test_try_again_from_the_phone_asks_first(self):
        (self.fake / "signed_out").touch()
        self.write("Hello")
        (ask, _), = self.open_asks()
        self.put("items", ask, "update", status="answered", choice="Try again", reply="", repliedAt=self.item(ask)["at"], phoneAns="x")
        self.assertTrue(wait_until(lambda: self.asks() and self.asks()[0][0] != ask, 10))
        self.assertEqual(self.heard("arguments"), [])

    def test_only_the_open_asks_of_that_agent_close(self):
        (self.fake / "signed_out").touch()
        self.write("Hello")
        (ask, _), = self.open_asks()
        driver = self.store.driver
        driver.signed_in(agent_codex)
        self.assertEqual(self.item(ask)["status"], "open")
        with self.store.lock:  # the session's thread cannot take the answer before this looks
            self.put("items", ask, "update", status="answered", choice="Leave it", reply="", repliedAt=self.item(ask)["at"])
            driver.signed_in(agent_antigravity)
            self.assertEqual((self.item(ask)["status"], self.item(ask).get("answer")), ("answered", None))
        self.closed(ask)
        self.stays(lambda: self.heard("prompt") == [], 1)

    def test_the_server_stays_up_while_it_waits(self):
        driver = self.store.driver
        self.assertFalse(driver.busy())
        driver.sign_ins.note("antigravity", "waiting")
        self.assertTrue(driver.busy())
        driver.sign_ins.note("antigravity", "stopped")
        self.assertFalse(driver.busy())

    def test_a_server_that_starts_anew_notices_the_sign_in(self):
        (self.fake / "signed_out").touch()
        note = self.write("Hello")
        (ask, _), = self.open_asks()
        self.stop_board(self.server)
        with mock.patch.object(board_login, "ASK_SECONDS", 0.1):
            self.open_board()
            self.assertTrue(wait_until(lambda: self.store.driver.sign_ins.states, 5))
            self.assertEqual((self.store.driver.sign_ins.view(), self.store.driver.busy()), ({}, False))  # the page shows the ask as it was
            self.stays(lambda: self.item(ask)["status"] == "open", 0.5)
            (self.fake / "signed_out").unlink()
            self.closed(note, ask)
        self.assertEqual((len(self.heard("prompt")), opened(self.bob / "bin")), (1, []))

    def test_the_usage_panel_says_signed_out_and_starts_nothing(self):
        usage = board_usage.Usage(self.store, self.project / ".claude" / "board", self.project)
        (self.fake / "signed_out").touch()
        with mock.patch.object(agent_antigravity, "LIMITS", mock.Mock(return_value=None)) as limits:
            usage.start_and_ask(agent_antigravity)
            shown = {one["agent"]: one["signedOut"] for one in usage.answer()["agents"]}
            self.assertEqual((limits.called, shown["antigravity"], len(self.heard("status"))), (False, True, 1))
            usage.asked["antigravity"] = 1
            usage.ask_soon(agent_antigravity)
            self.assertEqual((usage.asked, usage.signed_out), ({}, set()))
            (self.fake / "signed_out").unlink()
            usage.start_and_ask(agent_antigravity)
            self.assertTrue(limits.called)

    def test_a_turn_that_starts_takes_signed_out_from_the_usage_panel(self):
        self.store.usage = usage = board_usage.Usage(self.store, self.project / ".claude" / "board", self.project)
        usage.signed_out.add("antigravity")
        self.closed(self.write("Hello"))
        self.assertEqual((usage.signed_out, usage.wanted.is_set()), (set(), True))

    def test_without_an_answer_the_usage_is_asked_as_before(self):
        usage = board_usage.Usage(self.store, self.project / ".claude" / "board", self.project)
        (self.fake / "no_answer").touch()
        with mock.patch.object(agent_antigravity, "LIMITS", mock.Mock(return_value=None)) as limits:
            usage.start_and_ask(agent_antigravity)
        self.assertEqual((limits.called, usage.signed_out), (True, set()))


class GuardOfCodexTest(CodexTest):
    def test_a_provider_of_the_persons_own_needs_no_login(self):
        """`codex login status` says "Not logged in" there. The app server says that it needs no OpenAI account."""
        self.flag("status_out")
        self.flag("own_provider")
        self.closed(self.write("Hello"))
        self.assertEqual((len(self.heard("prompt")), self.heard("status"), self.asks()), (1, [], []))
        usage = board_usage.Usage(self.store, self.project / ".claude" / "board", self.project)
        usage.start_and_ask(agent_codex)
        self.assertEqual((usage.signed_out, usage.limits["codex"][0]["usedPercent"]), (set(), 25))
        with mock.patch.object(agent_codex.agent_claude, "read_json", lambda path: {"x": "board_hooks.py"}):
            self.assertNotIn("signed out", agent_codex.trust_line(self.project)[2])

    def test_the_window_signs_in_to_the_folder_the_board_works_with(self):
        os.environ["DISPLAY"] = ":7"
        openers(self.bob / "bin")
        self.flag("signed_out")
        note = self.write("Hello")
        self.open_asks()
        with mock.patch.object(board_login, "ASK_SECONDS", 0.1):
            self.store.driver.sign_ins.press("codex")
            self.closed(note)
        login, = self.heard("login")
        self.assertEqual(login["codex_home"], os.environ["CODEX_HOME"])  # which the terminal does not have by itself
        self.assertNotIn("CODEX_SANDBOX_NETWORK_DISABLED", (self.bob / "bin" / "variables").read_text())


class BobTest(DriverTest):
    def test_bob_does_not_say_so_the_person_goes_on(self):
        os.environ["DISPLAY"] = ":7"
        openers(self.bob / "bin", runs=False)
        self.flag("signed_out")
        note = self.note("Go")
        ask, _ = self.the_ask("Sign in to Bob")
        self.assertEqual(self.store.driver.sign_ins.press("bob"), {"state": "opened"})
        self.assertEqual(len(opened(self.bob / "bin")), 1)
        self.flag("signed_out", False)
        self.stays(lambda: self.item(ask)["status"] == "open")
        self.answer(ask, "Try again")
        self.closed(note, ask)


class WindowTest(unittest.TestCase):
    """The file and how each system opens it, with a program and a folder whose names a shell could take for commands."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="board-window-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.bin, self.tools = self.root / "it's $(touch hit) `touch hit`; touch hit", self.root / "tools"
        for folder in (self.bin, self.tools, self.root / "home"):
            folder.mkdir()
        self.program = self.bin / "agy"
        self.program.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@" > "' + str(self.root) + '/ran"\nenv > "' + str(self.root) + '/env"\n')
        self.program.chmod(0o755)
        environment = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.root / "river"), "HOME": str(self.root / "home"), "PATH": str(self.tools) + os.pathsep + "/usr/bin:/bin", "ANTIGRAVITY_X": "1", "DISPLAY": ":7"})
        environment.start()
        self.addCleanup(environment.stop)
        openers(self.tools)
        for patched in (mock.patch.object(agent_antigravity, "cli_executable", lambda: str(self.program)), mock.patch.object(agent_antigravity, "signed_in", lambda: None)):
            patched.start()
            self.addCleanup(patched.stop)

    def press(self, system):
        with mock.patch.object(sys, "platform", system):
            return board_login.SignIns().press("antigravity")["state"]

    def test_a_mac_opens_a_file_only_the_person_can_read(self):
        self.assertEqual(self.press("darwin"), "opened")
        file = self.root / "river" / "sign-in-antigravity.command"
        self.assertEqual((opened(self.tools), stat.S_IMODE(file.stat().st_mode)), (["open " + str(file)], 0o700))
        self.assertEqual((self.root / "ran").read_text().splitlines(), [str(self.program), "login"])
        self.assertNotIn("ANTIGRAVITY_X", (self.tools / "variables").read_text())
        self.assertIn("\nPATH=/usr/bin:/bin:" + str(self.bin) + "\n", "\n" + (self.root / "env").read_text())  # beside it can lie what it needs itself
        self.assertEqual([path for path in self.root.rglob("hit")], [])
        self.assertEqual([path.name for path in board_login.files()], [file.name])  # nothing else is left, and the uninstaller knows it
        self.assertIn(file, test_start_page.board_start.files())

    def test_a_program_found_by_a_relative_path_is_named_whole(self):
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.root)
        with mock.patch.object(agent_antigravity, "cli_executable", lambda: "./tools/agy"):
            self.assertIn("\n" + shlex.quote(os.path.join(os.getcwd(), "tools", "agy")) + " login\n", board_login.window_file(agent_antigravity).read_text())

    def test_a_file_that_cannot_be_written_shows_the_command_and_leaves_nothing(self):
        (self.root / "river" / "sign-in-antigravity.command").mkdir(parents=True)
        self.assertEqual((self.press("darwin"), opened(self.tools)), ("none", []))
        self.assertEqual([path.name for path in (self.root / "river").iterdir()], ["sign-in-antigravity.command"])

    def test_a_link_in_the_files_place_is_not_written_through(self):
        (self.root / "river").mkdir()
        (self.root / "mine").write_text("mine")
        (self.root / "river" / "sign-in-antigravity.command").symlink_to(self.root / "mine")
        self.press("darwin")
        self.assertEqual((self.root / "mine").read_text(), "mine")

    def test_linux_takes_the_first_terminal_that_opens(self):
        file = str(self.root / "river" / "sign-in-antigravity.command")
        self.assertEqual((self.press("linux"), opened(self.tools)), ("opened", ["x-terminal-emulator -e " + file]))
        self.assertIn("\nread -r line\n", Path(file).read_text())  # its window would close with the last line
        (self.tools / "x-terminal-emulator").write_text("#!/bin/sh\nexit 1\n")
        self.assertEqual((self.press("linux"), opened(self.tools)[1:]), ("opened", ["gnome-terminal -- " + file]))
        (self.tools / "x-terminal-emulator").write_text("#!/bin/sh\nexec sleep 3\n")   # one that stays with its window
        self.assertEqual((self.press("linux"), len(opened(self.tools))), ("opened", 2))

    def test_without_a_terminal_the_page_hears_it(self):
        for name in OPENERS:
            (self.tools / name).write_text("#!/bin/sh\nexit 1\n")
        with mock.patch.object(board_platform, "TERMINALS", tuple(one for one in board_platform.TERMINALS if one[0] in OPENERS)):
            self.assertEqual((self.press("darwin"), self.press("linux")), ("none", "none"))
        openers(self.tools)
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            self.assertEqual((self.press("linux"), opened(self.tools)), ("none", []))

    def test_windows_gets_a_window_of_its_own(self):
        with mock.patch.object(board_platform, "windows", lambda: True), mock.patch.object(subprocess, "CREATE_NEW_CONSOLE", 16, create=True), mock.patch.object(subprocess, "Popen") as started, \
                mock.patch.object(agent_antigravity, "cli_executable", lambda: "C:\\100% it\\agy.cmd"), mock.patch.object(os.path, "abspath", lambda path: path):
            self.assertEqual(board_login.SignIns().press("antigravity"), {"state": "opened"})
        file = self.root / "river" / "sign-in-antigravity.cmd"
        self.assertEqual((started.call_args[0][0], started.call_args[1]["creationflags"]), ([str(file)], 16))
        self.assertNotIn("ANTIGRAVITY_X", started.call_args[1]["env"])
        self.assertIn('call "C:\\100%%%% it\\agy.cmd" "login"\r\n', file.read_bytes().decode())

    def test_the_command_is_the_adapters_for_every_agent(self):
        for adapter in agent.AGENTS.values():
            with mock.patch.object(adapter, "cli_executable", lambda: "/a b/program"):
                self.assertIn("\n" + shlex.join(["/a b/program", *adapter.SIGN_IN_COMMAND.split()[1:]]) + "\n", board_login.window_file(adapter).read_text())


class AnswerTest(unittest.TestCase):
    """What the two commands answer, as the real ones did on 2026-12-28, but for the account, and whether that keeps the board from a start."""

    def setUp(self):
        folder = tempfile.mkdtemp(prefix="board-registry-")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        environment = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": folder})
        environment.start()
        self.addCleanup(environment.stop)

    def answer(self, adapter, code, out="", err=""):
        folder = Path(tempfile.mkdtemp(prefix="board-answer-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        program = folder / "program"
        program.write_text("#!/bin/sh\nprintf %s " + shlex.quote(out) + "\nprintf %s " + shlex.quote(err) + " >&2\nexit " + str(code) + "\n")
        program.chmod(0o755)
        with mock.patch.object(adapter, "cli_executable", lambda: str(program)):
            return adapter.signed_in(), board_login.signed_out(adapter)

    def test_antigravity(self):
        ask = lambda *given, **more: self.answer(agent_antigravity, *given, **more)
        self.assertEqual(ask(0, out="Signed in as alice@example.com"), (True, False))
        self.assertEqual(ask(1, err="Error: not signed in; run 'agy login' to sign in"), (False, True))
        self.assertEqual(ask(1, out="Error: Not signed in"), (False, True))
        self.assertEqual(ask(1, err='Error: could not verify saved credentials: Post "https://oauth2.googleapis.com/token": dial tcp: connection refused'), (None, False))
        self.assertEqual(ask(1), (None, False))

    def test_codex(self):
        ask = lambda *given, **more: self.answer(agent_codex, *given, **more)
        self.assertEqual(ask(0, err="Logged in using ChatGPT"), (True, False))
        self.assertEqual(ask(1, err="Not logged in"), (False, False))  # it opens no login page by itself
        self.assertEqual(ask(1, err="Error loading configuration: CODEX_HOME points to a folder that is not there"), (None, False))

    def test_the_question_has_the_environment_of_a_turn(self):
        folder = Path(tempfile.mkdtemp(prefix="board-answer-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "program").write_text('#!/bin/sh\nenv > "' + str(folder) + '/env"\n')
        (folder / "program").chmod(0o755)
        with mock.patch.dict(os.environ, {"ANTIGRAVITY_X": "1", "CODEX_SANDBOX": "x", "MINE": "1"}):
            for adapter, name in ((agent_antigravity, "ANTIGRAVITY_X="), (agent_codex, "CODEX_SANDBOX=")):
                with mock.patch.object(adapter, "cli_executable", lambda: str(folder / "program")):
                    adapter.signed_in()
                self.assertEqual((name in (folder / "env").read_text(), "MINE=1" in (folder / "env").read_text()), (False, True))

    def test_a_question_that_hangs_leaves_no_program_behind(self):
        folder = Path(tempfile.mkdtemp(prefix="board-answer-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "program").write_text('#!/bin/sh\nsleep 60 &\necho $! > "' + str(folder) + '/child"\nwait\n')
        (folder / "program").chmod(0o755)
        with mock.patch.object(agent_antigravity, "cli_executable", lambda: str(folder / "program")), mock.patch.object(agent_claude, "ASK_SECONDS", 1):
            self.assertIsNone(agent_antigravity.signed_in())
        child = int((folder / "child").read_text())
        self.assertTrue(wait_until(lambda: not board_platform.process_alive(child), 5))

    def test_a_program_that_is_not_there_says_nothing(self):
        for adapter in (agent_antigravity, agent_codex):
            with mock.patch.object(adapter, "cli_executable", lambda: "/nowhere/program"):
                self.assertIsNone(adapter.signed_in())


class WaitTest(unittest.TestCase):
    """What a press does by what the agent says, with a stand-in for the window."""

    def setUp(self):
        self.says, self.opens, self.windows, self.done, self.changes = False, True, [], [], []
        for target, name, value in ((agent_antigravity, "cli_executable", lambda: "/x/agy"), (agent_antigravity, "signed_in", lambda: self.says), (board_login, "window_file", lambda adapter: "/x"),
                                    (board_platform, "open_terminal", lambda *given: self.windows.append(given) or self.opens), (board_login, "ASK_SECONDS", 0.02), (board_login, "WINDOW_PAUSE", 0)):
            patched = mock.patch.object(target, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.sign_ins = board_login.SignIns(lambda: self.changes.append(self.sign_ins.view()), self.done.append)
        self.addCleanup(time.sleep, 0.2)                  # first the waits end, then the stand-ins go: else a wait would ask the
        self.addCleanup(self.sign_ins.states.clear)       # program of whoever runs the tests

    def test_one_window_while_it_waits_and_another_only_when_asked_for(self):
        presses = [threading.Thread(target=self.sign_ins.press, args=("antigravity",)) for _ in range(5)]
        for press in presses:
            press.start()
        for press in presses:
            press.join()
        self.assertEqual((len(self.windows), self.sign_ins.press("antigravity"), self.sign_ins.waits()), (1, {"state": "waiting"}, True))
        self.sign_ins.press("antigravity", again=True)
        self.sign_ins.press("antigravity", again=True)
        self.assertEqual(len(self.windows), 3)
        self.says = True
        self.assertTrue(wait_until(lambda: self.done, 5))
        time.sleep(0.2)
        self.assertEqual((self.done, self.sign_ins.view(), self.changes[-1]), ([agent_antigravity], {}, {}))

    def test_a_wait_goes_on_when_the_question_or_another_window_fails(self):
        for says, opens in ((None, True), (None, False), (False, False)):
            self.says, self.opens = False, True
            self.done.clear()
            self.sign_ins.press("antigravity")
            self.says, self.opens = says, opens
            self.assertEqual((self.sign_ins.press("antigravity", again=True), self.sign_ins.view()), ({"state": "waiting"}, {"antigravity": "waiting"}), (says, opens))
            self.says = True
            self.assertTrue(wait_until(lambda: self.done, 5), (says, opens))
            self.assertTrue(wait_until(lambda: not self.sign_ins.view(), 5))

    def test_again_just_after_the_sign_in_opens_no_window(self):
        with mock.patch.object(board_login, "ASK_SECONDS", 1):  # so that the wait has not noticed it yet
            self.sign_ins.press("antigravity")
            self.says = True
            self.assertEqual((self.sign_ins.press("antigravity", again=True), len(self.windows)), ({"state": "waiting"}, 1))
            self.assertTrue(wait_until(lambda: self.done, 5))

    def test_two_windows_are_ten_seconds_apart(self):
        with mock.patch.object(board_login, "WINDOW_PAUSE", 10):
            self.sign_ins.press("antigravity")
            with self.assertRaises(Refused) as refused:
                self.sign_ins.press("antigravity", again=True)
            self.assertEqual((refused.exception.status, len(self.windows), self.sign_ins.waits()), (429, 1, True))
            self.sign_ins.opened["antigravity"] -= 11
            self.sign_ins.press("antigravity", again=True)
            self.assertEqual(len(self.windows), 2)

    def test_what_became_of_a_press_is_told_for_ten_minutes(self):
        self.sign_ins.note("antigravity", "stopped")
        self.assertEqual(self.sign_ins.view(), {"antigravity": "stopped"})
        self.sign_ins.states["antigravity"][1] -= board_login.WAIT_SECONDS
        self.assertEqual(self.sign_ins.view(), {})

    def test_a_wait_after_a_new_start_ends_without_a_word(self):
        with mock.patch.object(board_login, "WAIT_SECONDS", 0.2):
            self.sign_ins.watch(agent_antigravity)
            self.sign_ins.watch(agent_antigravity)
            self.assertTrue(wait_until(lambda: not self.sign_ins.states, 5))
        self.assertEqual((self.changes, self.done, self.windows), ([], [], []))

    def test_it_stops_after_its_time(self):
        with mock.patch.object(board_login, "WAIT_SECONDS", 0.2):
            self.sign_ins.press("antigravity")
            self.assertTrue(wait_until(lambda: self.changes[-1] == {"antigravity": "stopped"}, 5))
        self.says = True
        time.sleep(0.2)
        self.assertEqual((self.done, self.sign_ins.waits()), ([], False))

    def test_the_end_of_an_earlier_wait_does_not_end_a_later_one(self):
        self.sign_ins.press("antigravity")
        self.sign_ins.wait(agent_antigravity, ["waiting", time.monotonic() - 2 * board_login.WAIT_SECONDS])
        self.assertEqual(self.sign_ins.view(), {"antigravity": "waiting"})

    def test_an_answer_that_does_not_come_is_no_yes(self):
        self.sign_ins.press("antigravity")
        self.says = None
        time.sleep(0.2)
        self.assertEqual((self.done, self.sign_ins.view()), ([], {"antigravity": "waiting"}))
        self.says = True   # it could check again
        self.assertTrue(wait_until(lambda: self.done, 5))

    def test_one_who_is_signed_in_gets_a_window_only_when_they_ask_for_it(self):
        self.says = True
        self.assertEqual((self.sign_ins.press("antigravity"), self.windows), ({"state": "in"}, []))
        self.assertEqual((self.sign_ins.press("antigravity", again=True), len(self.windows)), ({"state": "opened"}, 1))
        self.assertEqual(self.done, [])  # it said so before, so it says nothing of this window

    def test_an_agent_that_is_not_here(self):
        with mock.patch.object(agent_antigravity, "cli_executable", lambda: None), self.assertRaises(Refused):
            self.sign_ins.press("antigravity")


ASK = {"id": "a1", "stream": "w1", "kind": "action", "askedBy": "claude", "title": "Sign in to Antigravity", "status": "open", "order": 1, "n": 1, "at": "2026-12-28T10:00:00Z",
       "blocks": [{"t": "p", "v": "Antigravity is signed out."}, {"t": "code", "v": "agy login"}], "options": ["Try again", "Leave it"], "drive": {"hold": "signin", "session": "antigravity", "about": [], "state": "idle"}}
LOOK = """
window.board.signIn = async (body) => { calls.push(["signIn", body]); await new Promise(done => { window.answer = done; }); if (window.fails) throw new Error("It did not open."); return { state: "waiting" }; };
expanded.w1 = true; tabs.w1 = "needs"; render(); await wait(50);
const part = () => document.querySelector("#src-w1-ia1 .signin"), press = () => byId("signin-a1");
const see = () => { const ask = byId("src-w1-ia1"), p = part(); return { button: press().textContent, off: press().getAttribute("aria-disabled") === "true", label: press().getAttribute("aria-label"), said: p.querySelector("[role=status]").textContent, wheel: !!p.querySelector("[role=status] .wheel"),
  options: [...ask.querySelectorAll(".opt")].map(o => o.textContent), command: p.querySelector("pre").textContent, folded: !!p.querySelector("details:not([open])"), blocks: ask.textContent.split("agy login").length - 1 }; };
const text = () => byId("src-w1-ia1").textContent;
const hear = async (signIns) => { listeningChanged(Object.assign({}, listening, { signIns })); await wait(30); };
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    def probe(self, script, width=1280, ask=ASK, name="antigravity"):
        adapter = agent.AGENTS[name]
        drive = {"agent": name, "name": adapter.SHORT_NAME}
        fixture = {"docs": {"streams": [card("w1", 1, "you", owner=name)], "items": [ask], "talk": [], "meta": []},
                   "listening": {"sessions": [], "home": name, "records": {}, "drive": {}, "drivable": {name: dict(drive, problem="", about="")}, "agent": {"name": "Claude", "repliesThroughHooks": False}}}
        return probe_in_frame(self, width, fixture, LOOK + script, ["--virtual-time-budget=20000"])

    def test_the_button_on_the_ask_in_both_views(self):
        for view, width in (("stacked", 400), ("split", 1280)):
            result = self.probe('setView("' + view + '"); chooseCard("w1"); render(); await wait(50);' + """
const first = see(); press().focus(); press().click(); press().click(); await wait(30); const opening = see(); window.answer(); await wait(30);
await hear({ antigravity: "waiting" }); const waits = see(), focus = document.activeElement.id; press().click(); await wait(30); window.answer(); await wait(30);
await hear({ antigravity: "stopped" }); const stopped = see(); await hear({ antigravity: "none" }); const none = see();
await hear({ antigravity: "in" }); const isIn = see();
finish({ first, opening, waits, focus, stopped, none, isIn, wide: document.documentElement.scrollWidth, view: document.documentElement.dataset.view || "" });""", width=width)
            first = result["first"]
            self.assertEqual((first["button"], first["label"], first["said"], first["options"], first["command"], first["folded"], first["blocks"]), ("Sign in", "Sign in: Antigravity", "", ["Try again", "Leave it"], "agy login", True, 1))
            self.assertEqual((result["opening"]["button"], result["opening"]["off"]), ("Opening a window", True))
            self.assertEqual((result["waits"]["said"], result["waits"]["wheel"], result["waits"]["button"], result["waits"]["options"], result["focus"]),
                             ("Waiting for your sign-in in the terminal window that opened. Then Antigravity goes on by itself.", True, "Open the window again", ["Leave it"], "signin-a1"))
            self.assertEqual((result["stopped"]["button"], result["stopped"]["options"], result["stopped"]["wheel"]), ("Sign in", ["Try again", "Leave it"], False))
            self.assertEqual((result["none"]["folded"], result["none"]["said"]), (False, "The board found no terminal to open. Run the command below in one."))
            self.assertEqual((result["isIn"]["button"], result["isIn"]["said"]), ("Open the window all the same", "Antigravity says that you are signed in. Choose Try again."))
            self.assertEqual([body for what, body in result["calls"] if what == "signIn"], [{"agent": "antigravity", "again": False}, {"agent": "antigravity", "again": True}])
            self.assertEqual((result["wide"] <= width, result["view"] == "split"), (True, view == "split"), result["view"])

    def test_the_asks_own_words_and_a_chosen_try_again_go_while_it_waits(self):
        result = self.probe("""
const chosen = () => [...document.querySelectorAll("#src-w1-ia1 .opt[aria-pressed=true]")].map(o => o.textContent), before = text().includes("is signed out");
[...document.querySelectorAll("#src-w1-ia1 .opt")][0].click(); await wait(30); const picked = chosen();
await hear({ antigravity: "waiting" }); const during = text().includes("is signed out"); await hear({ antigravity: "stopped" });
finish({ before, picked, during, after: text().includes("is signed out"), left: chosen() });""")
        self.assertEqual((result["before"], result["picked"], result["during"], result["after"], result["left"]), (True, ["Try again"], False, True, []))

    def test_no_button_where_the_page_cannot_write(self):
        result = self.probe("""state.canWrite = false; render(); await wait(30);
finish({ part: !!document.querySelector(".signin"), commands: [...document.querySelectorAll("#src-w1-ia1 pre")].map(p => p.textContent) });""")
        self.assertEqual((result["part"], result["commands"]), (False, ["agy login"]))

    def test_a_press_that_is_refused_while_it_waits_says_both(self):
        result = self.probe("""await hear({ antigravity: "waiting" }); window.fails = true; press().click(); await wait(30); window.answer(); await wait(30); const said = see().said;
await hear({ antigravity: "stopped" }); finish({ said, then: see().said });""")
        self.assertTrue(result["said"].startswith("Waiting for your sign-in") and result["said"].endswith("It did not open."), result["said"])
        self.assertNotIn("It did not open.", result["then"])

    def test_a_press_that_fails_says_why(self):
        result = self.probe("window.fails = true; press().click(); await wait(30); window.answer(); await wait(30); finish(see());")
        self.assertEqual((result["button"], result["said"], result["off"]), ("Sign in", "It did not open.", False))

    def test_bob_and_an_ask_that_is_about_something_else(self):
        bob = dict(ASK, drive=dict(ASK["drive"], session="bob"))
        said = self.probe('await hear({ bob: "opened" }); finish(see());', ask=bob, name="bob")
        self.assertEqual((said["said"], said["options"]), ("A terminal window opened. Sign in there, then choose Try again.", ["Try again", "Leave it"]))
        other = dict(ASK, drive=dict(ASK["drive"], hold="update"))
        self.assertEqual(self.probe("finish({ part: !!part(), commands: document.querySelectorAll('#src-w1-ia1 pre').length });", ask=other)["commands"], 1)
        self.assertFalse(self.probe("finish({ part: !!part() });", ask=other)["part"])

    def test_the_first_steps_have_it_with_the_command_beside_it(self):
        fixture = {"docs": {"streams": [], "items": [], "talk": [], "meta": []},
                   "listening": {"sessions": [], "home": "codex", "records": {}, "drive": {}, "drivable": test_first_steps.DRIVABLE, "agent": {"name": "Claude", "repliesThroughHooks": False}, "steps": test_first_steps.steps_for("codex")}}
        result = probe_in_frame(self, 400, fixture, """
window.board.signIn = async (body) => { calls.push(["signIn", body]); return { state: "waiting" }; }; byId("firstSteps").dataset.shown = ""; render();
const press = () => byId("signin-steps-codex"), first = [press().textContent, document.querySelector("#firstSteps details pre").textContent];
press().click(); await wait(30); listeningChanged(Object.assign({}, listening, { signIns: { codex: "waiting" } })); await wait(30);
finish({ first, then: document.querySelector("#firstSteps [role=status]").textContent, again: press().textContent, wide: document.documentElement.scrollWidth });""", ["--virtual-time-budget=20000"])
        self.assertEqual((result["first"], result["then"], result["again"]), (["Sign in", "codex login"], "Waiting for your sign-in in the terminal window that opened.", "Open the window again"))
        self.assertEqual([body for what, body in result["calls"] if what == "signIn"], [{"agent": "codex", "again": False}])
        self.assertLessEqual(result["wide"], 400)

    def test_the_usage_panel_says_signed_out(self):
        result = self.probe("""
usage = { agents: [{ agent: "antigravity", name: "Antigravity", note: "", limits: [], signedOut: true }], burn: null, sessions: [] };
finish({ text: usageQuotas().map(e => e.textContent).join("|") });""")
        self.assertIn("Signed out.", result["text"])
        self.assertNotIn("No figures yet", result["text"])


class StepsTest(unittest.TestCase):
    def test_every_step_that_names_the_command_has_the_button(self):
        for home in ("bob", "antigravity", "codex", "claude"):
            for name, sent in test_first_steps.steps_for(home)["agents"].items():
                for step in sent["steps"]:
                    self.assertEqual(step["signIn"], name if step["command"] == agent.AGENTS[name].SIGN_IN_COMMAND else "", step)


class StartPageTest(test_start_page.StartTest):
    shown, pressed = test_start_page.PageTest.shown, test_start_page.PageTest.pressed

    def machine(self, **options):
        machine = super().machine(**options)
        machine.script("codex", 'case "$1 $2" in "--version ") echo "codex-cli 0.180.0" ;; "login status") [ -e "{0}/in" ] || {{ echo "Not logged in" >&2; exit 1; }} ;; "login ") : > "{0}/in"; echo "$@" > "{0}/login" ;; esac'.format(machine.root))
        openers(machine.bin)
        plain = machine.environment
        machine.environment = lambda **more: plain(DISPLAY=":7", **more)
        return machine

    def test_the_press_opens_the_window_and_the_row_says_signed_in(self):
        machine = self.machine()
        machine.open()
        self.assertIs(machine.agents()["codex"]["signedIn"], False)
        origin = "http://127.0.0.1:" + str(machine.server()["port"])
        self.refused(machine.ask("POST", "/api/sign-in", {"agent": "codex"}), 403, "Only the person")
        self.refused(machine.ask("POST", "/api/sign-in", {"agent": "codex"}, Origin="http://127.0.0.1:1"), 403, "wrong Origin")
        self.refused(machine.ask("POST", "/api/sign-in", {"agent": "codex"}, token="x", Origin=origin), 403, "wrong token")
        self.refused(machine.ask("POST", "/api/sign-in", {"agent": "codex; touch x"}, Origin=origin), 400, "does not know")
        self.assertEqual(opened(machine.bin), [])
        self.assertEqual(machine.ask("POST", "/api/sign-in", {"agent": "codex"}, Origin=origin), (200, {"state": "waiting"}))
        self.assertTrue(wait_until(lambda: machine.ask("GET", "/api/sign-in")[1]["signIns"] == {}, 15))
        self.assertEqual(((machine.root / "login").read_text(), machine.agents()["codex"]["signedIn"], len(opened(machine.bin))), ("login\n", True, 1))

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_the_button_on_the_page(self):
        machine = self.machine()
        openers(machine.bin, runs=False)   # nobody signs in, so the row waits
        shown = self.pressed(machine, """
await wait(() => named("Sign in: Codex")); const before = [...document.querySelectorAll(".signin button")].map(b => b.textContent); named("Sign in: Codex").click();
await wait(() => named("Open the window again")); const said = document.querySelector(".signin [role=status]");
finish({ before, said: said.textContent, wheel: !!said.querySelector(".wheel") });""")
        self.assertEqual(shown, {"before": ["Sign in"], "said": "Waiting for your sign-in in the terminal window that opened.", "wheel": True})
        self.assertEqual(len(opened(machine.bin)), 1)

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_the_focus_stays_and_the_sign_in_of_one_leaves_the_others_row(self):
        machine = self.machine()
        shown = self.pressed(machine, """
await wait(() => named("Sign in: Codex")); named("Connect IBM Bob").click(); await wait(() => named("Write these lines"));
const press = named("Sign in: Codex"); press.focus(); press.click(); const during = document.activeElement === press;
await wait(() => press.getAttribute("aria-label") === "Open the window again: Codex"); const after = document.activeElement === press;
while ((await ask("/api/sign-in")).signIns.codex) await ask("/api/agents");   // the server's three seconds are real ones, the page's are not
await wait(() => !document.querySelector('[data-agent="codex"] .signin'));
finish({ during, after, preview: !!named("Write these lines"), row: document.querySelector('[data-agent="codex"]').textContent });""")
        self.assertEqual((shown["during"], shown["after"], shown["preview"]), (True, True, True))
        self.assertIn("signed in", shown["row"])
        self.assertNotIn("not signed in", shown["row"])


if __name__ == "__main__":
    unittest.main()
