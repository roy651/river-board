"""Tests of the start page (board_start.py and start.html): what it shows of the boards, the agents and the Claude sessions, what a
press does, who gets in, and the real page in headless Chrome.

Each test has a machine of its own: a scratch HOME, and a PATH with stand-ins for claude, codex, bob and agy. No agent of the
person's is started and nothing of theirs is read. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_start_page.py
"""

import html
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import unquote, urlparse

from test_board import CHROME, bobs_package, wait_until  # puts the skill's folder on the path
import board_start

PLUGIN = Path(__file__).resolve().parent.parent
SKILL = PLUGIN / "skills" / "board"
TOOLS = ("sh", "env", "cat", "ps", "git", "node", "uname", "mkdir", "xcode-select")
ACCOUNT = "alice@example.com"
CLAUDE = """#!/bin/sh
echo "$@" >> "{root}/claude.log"
case "$1 $2" in
  "--version ") echo "2.1.358 (Claude Code)" ;;
  "auth status") echo '{{"loggedIn": true, "email": "{account}", "orgName": "Alice and Co"}}' ;;
  "agents --json") cat "{root}/sessions.json" ;;
  "plugin install") mkdir -p "$HOME/.claude/plugins"; cat "{root}/installed.json" > "$HOME/.claude/plugins/installed_plugins.json" ;;
esac
"""
AT = "2026-12-20T10:00:00Z"


def listen(test, port):
    """Another program on that port. Gives the list it writes each request's path and token to."""
    heard = []

    class Listener(BaseHTTPRequestHandler):
        def do_GET(self):
            heard.append((self.path, self.headers.get("X-Board-Token")))
            self.send_error(404)
        do_POST = do_GET

        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", port), Listener)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return heard


def another_program(test):
    """The number of a program that has nothing to do with River Board."""
    program = subprocess.Popen(["/bin/sleep", "300"])
    test.addCleanup(program.wait)
    test.addCleanup(program.kill)
    return program.pid


class Machine:
    def __init__(self, test, agents=("claude", "codex", "bob", "agy")):
        self.root = Path(tempfile.mkdtemp(prefix="board-start-")).resolve()
        self.home, self.bin = self.root / "home", self.root / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        test.addCleanup(self.clean)
        for tool in TOOLS:
            if shutil.which(tool):
                (self.bin / tool).symlink_to(shutil.which(tool))
        self.script("python3", 'exec "' + sys.executable + '" "$@"')
        bodies = {"codex": 'if [ "$1" = --version ]; then echo "codex-cli 0.180.0"; else echo "' + ACCOUNT + '"; echo "Not logged in" >&2; exit 1; fi',
                  "bob": "echo 2.2.0", "agy": 'if [ "$1" = --version ]; then echo 1.6.2; else exit 0; fi'}
        for name in agents:
            if name == "claude":
                self.script(name, "")
                (self.bin / name).write_text(CLAUDE.format(root=self.root, account=ACCOUNT))
            else:
                self.script(name, bodies[name])
            if name == "bob":
                bobs_package(self.bin / name, "2.2.0")
        (self.root / "sessions.json").write_text("[]")
        (self.root / "installed.json").write_text(json.dumps({"plugins": {"river-board@river-board": [{"scope": "user", "version": "0.50.0", "installPath": str(PLUGIN)}]}}))
        self.list = self.home / ".river-board" / "boards"
        self.list.mkdir(parents=True)
        self.state = self.home / ".river-board" / "start.json"
        self.ids = {}

    def script(self, name, body):
        (self.bin / name).write_text("#!/bin/sh\n" + body + "\n")
        (self.bin / name).chmod(0o755)

    def clean(self):
        for server in [*self.home.rglob(".claude/board/server.json"), self.state]:
            try:
                port = json.loads(server.read_text())
                pid = port.get("pid")
                os.kill(pid, signal.SIGKILL)
            except (OSError, ValueError, TypeError):
                pass
        shutil.rmtree(self.root, ignore_errors=True)

    def environment(self, **more):
        return dict({"HOME": str(self.home), "PATH": str(self.bin), "GIT_CONFIG_GLOBAL": "/dev/null", "PYTHONDONTWRITEBYTECODE": "1", "RIVER_BOARD_DIGEST_CARD": "off",
                     "RIVER_BOARD_NO_BROWSER": "1"}, **more)

    def board(self, name, title=None, asks=0, session="bob", listed=True):
        """A board as its server leaves it on the disk: one card in play with that many open asks, and what does not count."""
        project = self.home / "work" / name
        for collection in ("streams", "items", "meta"):
            (project / ".claude" / "board" / "data" / collection).mkdir(parents=True)
        (project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": title or name, "session": session}))
        self.doc(project, "meta", "board", {"title": title or name, "lastNo": 2})
        self.doc(project, "streams", "c1", {"no": 1, "title": "In play", "state": "idle", "updatedAt": AT})
        self.doc(project, "streams", "c2", {"no": 2, "title": "Archived", "state": "done", "archived": True, "updatedAt": "2026-12-23T10:00:00Z"})
        for number in range(asks):
            self.doc(project, "items", "ask" + str(number), {"stream": "c1", "status": "open", "askedBy": "claude", "kind": "question", "title": "Which one?"})
        self.doc(project, "items", "mine", {"stream": "c1", "status": "open", "askedBy": "you", "title": "A note of the person's"})
        self.doc(project, "items", "answered", {"stream": "c1", "status": "answered", "askedBy": "claude", "title": "Done", "repliedAt": "2026-12-21T10:00:00Z"})
        self.doc(project, "items", "old", {"stream": "c2", "status": "open", "askedBy": "claude", "title": "On an archived card"})
        if listed:
            self.enter(project)
        return project

    def doc(self, project, collection, doc_id, data):
        (project / ".claude" / "board" / "data" / collection / (doc_id + ".json")).write_text(json.dumps({"id": doc_id, "data": data, "version": 1}))

    def enter(self, project):
        file = self.list / board_start.board_server.registry_file(project).name
        file.write_text(json.dumps({"project": str(project), "title": project.name, "session": "bob"}))
        self.ids[project.name] = file.stem
        return file

    def start_board(self, project):
        done = subprocess.run([sys.executable, str(SKILL / "board.py"), "--project", str(project), "start"], env=self.environment(), capture_output=True, text=True, timeout=60)
        return done.stdout.split(" ")[0]

    def command(self, *options, **more):
        return subprocess.run([sys.executable, str(SKILL / "board_start.py"), *options], env=self.environment(**more), capture_output=True, text=True, timeout=60)

    def open(self):
        """The address of a new window, with its key."""
        done = self.command()
        found = re.search(r"http://\S+", done.stdout)
        assert found, done.stdout + done.stderr
        return found.group(0)

    def server(self):
        return json.loads(self.state.read_text())

    def ask(self, method, path, body=None, token=None, **headers):
        """(status, the answer) of the start page's server. `token` "" sends none."""
        server = self.server()
        given = dict({} if token == "" else {"X-Board-Token": token or server["token"]}, **{key.replace("_", "-"): value for key, value in headers.items()})
        connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=60)
        connection.request(method, path, None if body is None else json.dumps(body), given)
        response = connection.getresponse()
        text = response.read().decode("utf-8")
        connection.close()
        return response.status, json.loads(text) if response.headers["Content-Type"] == "application/json" else text

    def rows(self):
        return {row["title"]: row for row in self.ask("GET", "/api/boards")[1]["boards"]}

    def agents(self):
        return {row["agent"]: row for row in self.ask("GET", "/api/agents")[1]["agents"]}


class StartTest(unittest.TestCase):
    def machine(self, **options):
        machine = Machine(self, **options)
        return machine

    def refused(self, answer, status, words):
        self.assertEqual(answer[0], status, answer)
        self.assertIn(words, answer[1]["error"])


class BoardsTest(StartTest):
    def test_three_boards_one_asleep_one_gone_one_running(self):
        machine = self.machine()
        shop, garden, gone = machine.board("shop", "The shop", asks=2), machine.board("garden", asks=1), machine.board("gone")
        address = machine.start_board(garden)
        shutil.rmtree(gone)
        machine.open()
        rows = machine.rows()
        self.assertEqual({title: (row["state"], row["needs"], row["folder"]) for title, row in rows.items()},
                         {"The shop": ("asleep", 2, "~/work/shop"), "garden": ("running", 1, "~/work/garden"), "gone": ("gone", 0, "~/work/gone")})
        self.assertEqual((rows["garden"]["url"], rows["The shop"]["url"]), (address, None))
        self.assertEqual(rows["The shop"]["changed"], "2026-12-21T10:00:00Z")   # the archived card changed later, and does not count
        self.assertEqual(machine.ask("GET", "/api/boards")[1]["boards"][-1]["title"], "gone")
        self.assertFalse((shop / ".claude" / "board" / "server.json").exists())  # looking at a board that sleeps does not wake it

    def test_one_board_with_an_odd_file_hides_no_other(self):
        machine = self.machine()
        machine.board("shop", asks=1)
        odd, letter = machine.board("odd"), machine.board("letter")
        machine.doc(odd, "items", "i", {"stream": ["c1"], "status": "open"})
        (letter / ".claude" / "board.json").write_text('{"mode": "local", "title": "half a letter \\ud800"}')
        (machine.list / ("0" * 16 + ".json")).write_text(json.dumps({"project": "/a\0b"}))
        machine.open()
        rows = {row["folder"]: row["state"] for row in machine.ask("GET", "/api/boards")[1]["boards"]}
        self.assertEqual(rows, {"~/work/shop": "asleep", "~/work/letter": "asleep", "~/work/odd": "closed"})

    def test_a_boards_token_goes_to_no_program_on_the_port_of_a_server_that_ended(self):
        machine = self.machine()
        shop = machine.board("shop")
        machine.start_board(shop)
        server = json.loads((shop / ".claude" / "board" / "server.json").read_text())
        os.kill(server["pid"], signal.SIGKILL)
        self.assertTrue(wait_until(lambda: not board_start.board_platform.process_alive(server["pid"]), 10))
        heard = listen(self, server["port"])
        machine.open()
        self.assertEqual(machine.rows()["shop"]["state"], "asleep")
        # Its number can be another program's by now.
        (shop / ".claude" / "board" / "server.json").write_text(json.dumps(dict(server, pid=another_program(self))))
        self.assertEqual((machine.rows()["shop"]["state"], heard), ("asleep", []))

    def test_a_board_whose_agent_is_in_a_turn_says_so(self):
        project = self.machine().board("shop")
        for answer, wanted in (({"working": True}, ("running", True, "http://127.0.0.1:7/")), ({"working": False}, ("running", False, "http://127.0.0.1:7/")), (None, ("asleep", False, None))):
            with mock.patch.object(board_start, "running_board", return_value=({"port": 7}, answer)):
                row = board_start.board_row("0" * 16, project)
            self.assertEqual((row["state"], row["working"], row["url"]), wanted)

    def test_the_counts_follow_the_files(self):
        machine = self.machine()
        shop = machine.board("shop", asks=1)
        machine.open()
        self.assertEqual(machine.rows()["shop"]["needs"], 1)
        machine.doc(shop, "items", "one more", {"stream": "c1", "status": "open", "askedBy": "claude", "title": "And this?", "updatedAt": "2026-12-22T10:00:00Z"})
        self.assertEqual((machine.rows()["shop"]["needs"], machine.rows()["shop"]["changed"]), (2, "2026-12-22T10:00:00Z"))

    def test_open_starts_a_board_that_sleeps_and_leaves_one_that_runs(self):
        machine = self.machine()
        shop = machine.board("shop")
        machine.open()
        status, answer = machine.ask("POST", "/api/open", {"board": machine.ids["shop"]})
        self.assertEqual(status, 200, answer)
        self.assertEqual((machine.rows()["shop"]["state"], machine.rows()["shop"]["url"]), ("running", answer["url"].partition("#key=")[0]))
        pid = json.loads((shop / ".claude" / "board" / "server.json").read_text())["pid"]
        again = machine.ask("POST", "/api/open", {"board": machine.ids["shop"]})[1]["url"]
        self.assertEqual(again.partition("#key=")[0], answer["url"].partition("#key=")[0])
        self.assertNotEqual(again, answer["url"])  # each with a key of its own
        self.assertEqual(json.loads((shop / ".claude" / "board" / "server.json").read_text())["pid"], pid)

    def test_a_board_that_is_gone_leaves_the_list_and_one_that_is_there_does_not(self):
        machine = self.machine()
        machine.board("shop")
        moved = machine.board("moved")
        (moved / ".claude" / "board.json").unlink()   # the folder is there, its board is not
        kept = sorted(str(path) for path in moved.rglob("*"))
        machine.open()
        self.refused(machine.ask("POST", "/api/open", {"board": machine.ids["moved"]}), 409, "is gone")
        self.refused(machine.ask("POST", "/api/forget", {"board": machine.ids["shop"]}), 409, "stays in the list")
        self.assertEqual(machine.ask("POST", "/api/forget", {"board": machine.ids["moved"]})[0], 200)
        self.assertEqual(([path.stem for path in machine.list.iterdir()], sorted(str(path) for path in moved.rglob("*"))), ([machine.ids["shop"]], kept))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root may read everything")
    def test_a_board_that_may_not_be_read_is_not_called_gone(self):
        machine = self.machine()
        folder = machine.board("shop") / ".claude"
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)
        machine.open()
        self.assertEqual(machine.rows()["shop"]["state"], "closed")
        self.refused(machine.ask("POST", "/api/forget", {"board": machine.ids["shop"]}), 409, "stays in the list")

    def test_the_page_names_a_board_by_its_id_only(self):
        machine = self.machine()
        hidden = machine.board("hidden", listed=False)
        machine.open()
        for named in (str(hidden), "../boards/x", "0" * 16, None, {"project": str(hidden)}):
            self.refused(machine.ask("POST", "/api/open", {"board": named}), 404, "not in the list")
        self.assertFalse((hidden / ".claude" / "board" / "server.json").exists())


class AgentsTest(StartTest):
    def test_what_is_found_and_no_name_of_an_account(self):
        machine = self.machine(agents=("claude", "codex", "bob"))
        machine.open()
        said = machine.ask("GET", "/api/agents")[1]
        rows = {row["agent"]: row for row in said["agents"]}
        self.assertEqual({name: (row["found"], row["version"], row["signedIn"], row["connected"]) for name, row in rows.items()},
                         {"claude": (True, "2.1.358", True, False), "codex": (True, "0.180.0", False, False), "bob": (True, "2.2.0", None, False), "antigravity": (False, "", None, False)})
        self.assertNotIn(ACCOUNT, json.dumps(said))
        shutil.rmtree(machine.root / "lib" / "node_modules" / "@ibm")
        (machine.bin / "bob").unlink()
        machine.script("bob", "exit 1")
        self.assertEqual(machine.agents()["bob"]["problem"], "The board needs Bob 2.2 or later, and no file says which version this one is.")
        self.assertNotIn("Alice", json.dumps(said))
        self.assertEqual((rows["codex"]["signIn"], rows["antigravity"]["install"][:21]), ("codex login", "Install Antigravity's"))

    def test_connect_shows_the_lines_and_the_second_press_writes_them(self):
        machine = self.machine()
        machine.open()
        for name, file in (("bob", ".bob/plugins/river-board/hooks/hooks.json"), ("codex", ".codex/hooks.json")):
            hooks = machine.home / file
            status, shown = machine.ask("POST", "/api/connect/look", {"agent": name})
            self.assertEqual((status, shown["ready"], hooks.exists()), (200, True, False), shown)
            self.assertIn("+++ " + str(hooks), shown["text"])
            self.assertIn(str(SKILL / "board_hooks.py"), shown["text"])
            self.assertNotIn("--yes", shown["text"])
            self.refused(machine.ask("POST", "/api/connect", {"agent": name}), 409, "Look at it again")
            self.refused(machine.ask("POST", "/api/connect", {"agent": name, "seen": "0" * 64}), 409, "Look at it again")
            self.assertFalse(hooks.exists())
            status, answer = machine.ask("POST", "/api/connect", {"agent": name, "seen": shown["seen"]})
            self.assertEqual((status, hooks.exists(), machine.agents()[name]["connected"]), (200, True, True), answer)
            self.assertTrue(answer["next"].startswith("Done. "), answer)
        self.assertIn("costs coins", machine.ask("POST", "/api/connect/look", {"agent": "bob"})[1]["about"][0])

    def test_a_change_between_the_two_presses_is_shown_first(self):
        machine = self.machine()
        machine.open()
        seen = machine.ask("POST", "/api/connect/look", {"agent": "codex"})[1]["seen"]
        (machine.home / ".codex").mkdir()
        mine = '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}'
        (machine.home / ".codex" / "hooks.json").write_text(mine)
        self.refused(machine.ask("POST", "/api/connect", {"agent": "codex", "seen": seen}), 409, "has changed since")
        self.assertEqual((machine.home / ".codex" / "hooks.json").read_text(), mine)

    def test_claude_code_runs_its_own_command_after_the_second_press(self):
        machine = self.machine()
        machine.open()
        shown = machine.ask("POST", "/api/connect/look", {"agent": "claude"})[1]
        self.assertTrue(shown["text"].endswith("\nclaude plugin install river-board --marketplace roy651/river-board"), shown)
        log = machine.root / "claude.log"
        self.assertNotIn("plugin install", log.read_text())
        self.assertEqual(machine.ask("POST", "/api/connect", {"agent": "claude", "seen": shown["seen"]})[0], 200)
        self.assertEqual(log.read_text().count("plugin install river-board --marketplace roy651/river-board"), 1)
        self.assertTrue(machine.agents()["claude"]["connected"])

    def test_antigravity_is_connected_board_by_board(self):
        machine = self.machine()
        shop, garden = machine.board("shop"), machine.board("garden")
        machine.open()
        self.assertEqual({board["title"] for board in machine.agents()["antigravity"]["missing"]}, {"shop", "garden"})
        named = {"agent": "antigravity", "board": machine.ids["shop"]}
        shown = machine.ask("POST", "/api/connect/look", named)[1]
        self.assertIn("Google may read", " ".join(shown["about"]))
        self.refused(machine.ask("POST", "/api/connect", {"agent": "antigravity", "board": machine.ids["garden"], "seen": shown["seen"]}), 409, "Look at it again")
        self.assertEqual(machine.ask("POST", "/api/connect", dict(named, seen=shown["seen"]))[0], 200)
        self.assertEqual(((shop / ".agents").exists(), (garden / ".agents").exists()), (True, False))
        row = machine.agents()["antigravity"]
        self.assertEqual((row["connected"], row["boards"], [board["title"] for board in row["missing"]]), (True, 2, ["garden"]))

    def test_hooks_never_name_the_copy_claude_code_keeps(self):
        machine = self.machine()
        copy = machine.home / ".claude" / "plugins" / "cache" / "river-board" / "river-board" / "0.50.0"
        shutil.copytree(PLUGIN, copy, ignore=shutil.ignore_patterns(".git", "tests", "media", "__pycache__"))
        done = subprocess.run([sys.executable, str(copy / "skills" / "board" / "board_start.py")], env=machine.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        shown = machine.ask("POST", "/api/connect/look", {"agent": "codex"})[1]
        self.assertFalse(shown["ready"])
        self.assertIn("install.sh | sh -s -- --agent codex", shown["text"])
        self.refused(machine.ask("POST", "/api/connect", {"agent": "codex", "seen": shown["seen"]}), 409, "Look at it again")
        self.assertFalse((machine.home / ".codex").exists())

    def test_an_agent_too_old_and_one_that_is_not_known(self):
        machine = self.machine()
        bobs_package(machine.bin / "bob", "1.9.3")
        machine.open()
        self.assertTrue(machine.agents()["bob"]["tooOld"])
        self.refused(machine.ask("POST", "/api/connect/look", {"agent": "bob"}), 409, "is older than 2.0")
        for name in ("rm -rf", None, ["codex"]):
            self.refused(machine.ask("POST", "/api/connect/look", {"agent": name}), 400, "does not know this agent")


class SessionsTest(StartTest):
    def test_the_sessions_by_board_and_by_folder(self):
        machine = self.machine()
        shop = machine.board("shop", "The shop")
        joined, alone = machine.home / "work" / "api", machine.home / "notes"
        (joined / ".claude").mkdir(parents=True)
        (joined / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(shop), "session": "api"}))
        alone.mkdir()
        (machine.root / "sessions.json").write_text(json.dumps([
            {"cwd": str(shop), "kind": "interactive", "name": "prices", "pid": 1, "sessionId": "a", "startedAt": 1766570000000, "status": "busy"},
            {"cwd": str(joined), "kind": "background", "status": "waiting", "waitingFor": "permission prompt", "startedAt": 1766570000000},
            {"cwd": str(alone), "kind": "interactive", "name": 7, "status": "idle"}, "odd", {"kind": "interactive"}]))
        machine.open()
        self.assertNotIn("agents", (machine.root / "claude.log").read_text() if (machine.root / "claude.log").exists() else "")  # only on a press
        groups = machine.ask("GET", "/api/sessions")[1]["groups"]
        self.assertEqual([(group["title"], group["folder"], group["board"], [(one["name"], one["status"], one["waitingFor"]) for one in group["sessions"]]) for group in groups],
                         [("The shop", "~/work/shop", machine.ids["shop"], [("prices", "busy", ""), ("", "waiting", "permission prompt")]),
                          ("~/notes", "~/notes", None, [("", "idle", "")])])

    def test_one_odd_session_hides_no_other(self):
        machine = self.machine()
        shut = machine.home / "shut"
        (shut / "in").mkdir(parents=True)
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o755)
        (machine.root / "sessions.json").write_text('[{"cwd": "/a\\u0000b", "name": "odd"}, {"cwd": "' + str(shut / "in") + '", "startedAt": Infinity}, {"cwd": "' + str(machine.home) + '", "name": "good \\ud800"}]')
        machine.open()
        status, answer = machine.ask("GET", "/api/sessions")
        self.assertEqual((status, len(answer["groups"])), (200, 3), answer)
        self.assertEqual({one["startedAt"] for group in answer["groups"] for one in group["sessions"]}, {None})

    def test_a_claude_that_does_not_say(self):
        machine = self.machine()
        (machine.root / "sessions.json").write_text("error: unknown option '--json'")
        machine.open()
        self.refused(machine.ask("GET", "/api/sessions"), 502, "did not say which sessions run")


class NewBoardTest(StartTest):
    def test_a_new_board_is_what_open_writes(self):
        machine = self.machine()
        shop = machine.home / "work" / "Dana's shop"
        shop.mkdir(parents=True)
        machine.open()
        status, made = machine.ask("POST", "/api/new", {"folder": "~/work/Dana's shop", "title": "  The\n shop ", "agent": "bob"})
        self.assertEqual(status, 200, made)
        self.assertEqual(json.loads((shop / ".claude" / "board.json").read_text()), {"mode": "local", "title": "The shop", "session": "bob"})
        self.assertEqual(json.loads((shop / ".claude" / "board" / "data" / "meta" / "board.json").read_text())["data"], {"title": "The shop", "lastNo": 0})
        self.assertEqual((made["connect"], made["next"]), ("bob", "Write your first card there. Bob answers on it."))
        self.assertEqual((machine.rows()["The shop"]["state"], machine.rows()["The shop"]["url"]), ("running", made["url"].partition("#key=")[0]))

        inside = shop / "src"
        inside.mkdir()
        for folder in (shop, inside):  # a folder with a board, or inside one with a board, opens that
            again = machine.ask("POST", "/api/new", {"folder": str(folder), "title": "Another", "agent": "bob"})[1]
            self.assertEqual((again["url"].partition("#key=")[0], again["title"], again["there"]), (made["url"].partition("#key=")[0], "The shop", "~/work/Dana's shop"))
        self.assertFalse((inside / ".claude").exists())

    def test_only_a_folder_that_is_there_and_in_the_home_folder(self):
        machine = self.machine()
        outside = machine.root / "outside"
        outside.mkdir()
        (machine.home / "way out").symlink_to(outside)
        machine.open()
        cases = [(str(outside), 403, "in your home folder"), ("~/way out", 403, "in your home folder"), ("../outside", 403, "in your home folder"), ("/", 403, "in your home folder"),
                 ("~/nowhere", 400, "There is no folder ~/nowhere"), ("", 400, "Name the folder"), (None, 400, "Name the folder"), ("~", 409, "This is your home folder"),
                 (str(machine.home / ".river-board" / "boards"), 409, "River Board's own folder")]
        for folder, status, words in cases:
            self.refused(machine.ask("POST", "/api/new", {"folder": folder, "title": "x", "agent": "bob"}), status, words)
        self.assertEqual([path for path in machine.root.rglob("board.json")], [])

    def test_the_folders_claude_sessions_ran_in(self):
        machine = self.machine()
        shop, notes, old = machine.board("shop"), machine.home / "notes", machine.home / "old one"
        for number, folder in enumerate((old, notes)):
            folder.mkdir()
            ran = machine.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder))
            ran.mkdir(parents=True)
            os.utime(ran, (1000 + number, 1000 + number))
        named = [old, notes, shop, machine.home, machine.home / "gone", machine.root, machine.home / ".river-board"]
        (machine.home / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": ACCOUNT}, "projects": {str(path): {"lastPrompt": "secret"} for path in named}}))
        machine.open()
        form = machine.ask("GET", "/api/new")[1]
        self.assertEqual(form["folders"], ["~/notes", "~/old one"])
        self.assertEqual([one["agent"] for one in form["agents"]], ["claude", "codex", "bob", "antigravity"])
        self.assertNotIn(ACCOUNT, json.dumps(form))

    def test_with_several_agents_it_has_to_be_said_which(self):
        machine = self.machine()
        (machine.home / "shop").mkdir()
        machine.open()
        self.refused(machine.ask("POST", "/api/new", {"folder": "~/shop", "agent": "rm"}), 400, "which agent")
        self.assertFalse((machine.home / "shop" / ".claude").exists())


class WhoGetsInTest(StartTest):
    def test_a_page_without_the_token_gets_nothing(self):
        machine = self.machine()
        machine.board("shop", "Secret plans", asks=1)
        address = machine.open()
        token = machine.server()["token"]
        for path in ("/", "/?key=wrong"):
            status, text = machine.ask("GET", path, token="")
            self.assertEqual((status, token in text, "Secret plans" in text), (200, False, False))
        for method, path in [("GET", path) for path in ("/api/ping", "/api/boards", "/api/agents", "/api/sessions", "/api/new", "/api/boards?token=" + token, "/start.html")] + [
                ("POST", path) for path in ("/", "/api/key", "/api/open", "/api/forget", "/api/connect/look", "/api/connect", "/api/new", "/api/stop")]:
            for given in ("", "wrong"):
                self.refused(machine.ask(method, path, None if method == "GET" else {}, token=given), 403, "wrong token")
        query = address[address.index("/?"):]
        self.assertIn(token, machine.ask("GET", query, token="")[1])      # the key in the address works
        self.assertNotIn(token, machine.ask("GET", query, token="")[1])   # and once

    def test_another_sites_page_gets_nothing(self):
        machine = self.machine()
        address = machine.open()
        for headers in ({"Host": "evil.example"}, {"Origin": "http://evil.example"}, {"Origin": "http://127.0.0.1:1"}):
            for path in ("/api/boards", address[address.index("/?"):]):
                self.assertEqual(machine.ask("GET", path, **headers)[0], 403, headers)
        self.assertEqual(machine.ask("GET", "/icon.svg", token="", Sec_Fetch_Site="cross-site")[0], 403)
        self.assertEqual(machine.ask("GET", "/icon.svg", token="")[0], 200)

    def test_the_key_is_in_a_file_of_the_persons_and_in_no_argument(self):
        machine = self.machine()
        name = "open" if sys.platform == "darwin" else "xdg-open"
        machine.script(name, 'printf "%s\\n" "$@" >> "' + str(machine.root / "opened") + '"')
        for _ in range(2):
            done = machine.command(RIVER_BOARD_NO_BROWSER="", BROWSER=str(machine.bin / name) + " %s")
            self.assertEqual(done.returncode, 0, done.stderr)
        given = (machine.root / "opened").read_text().split()
        self.assertEqual(([path for path in given if "key=" in path or "http" in path], len(given)), ([], 2), given)
        file, other = (Path(unquote(urlparse(path).path)) for path in given)
        self.assertEqual((file.parent, file.stat().st_mode & 0o777), (machine.state.parent, 0o600))
        self.assertIn(machine.server()["token"], machine.ask("GET", re.search(r"/\?key=[\w-]+", file.read_text()).group(0), token="")[1])
        self.assertEqual((file.exists(), other.exists()), (False, True))  # gone with its key
        machine.ask("POST", "/api/stop", {"pid": machine.server()["pid"]})
        self.assertTrue(wait_until(lambda: not other.exists(), 10))

    def test_the_token_goes_to_no_program_on_the_port_of_a_server_that_ended(self):
        machine = self.machine()
        machine.open()
        server = machine.server()
        os.kill(server["pid"], signal.SIGKILL)
        self.assertTrue(wait_until(lambda: not board_start.board_platform.process_alive(server["pid"]), 10))
        heard = listen(self, server["port"])
        for lock_is_held in (False, True):
            machine.state.write_text(json.dumps(dict(server, pid=another_program(self))))
            with open(machine.state.with_name("start.lock"), "a") as lock, mock.patch.dict(os.environ, {"HOME": str(machine.home)}):
                if lock_is_held:
                    board_start.board_platform.lock_exclusive(lock)
                self.assertEqual(board_start.running(), (None, None))
            self.assertEqual([token for _, token in heard if token], [])
            self.assertEqual([path[:15] for path, _ in heard], ["/api/proof?for="] if lock_is_held else [])
        machine.open()
        self.assertNotIn(machine.server()["port"], (server["port"],))

    def test_the_file_with_the_token_is_the_persons_alone(self):
        machine = self.machine()
        machine.open()
        self.assertEqual(machine.state.stat().st_mode & 0o777, 0o600)


class ServerTest(StartTest):
    def test_a_second_window_takes_the_same_server_and_a_later_one_the_same_port(self):
        machine = self.machine()
        first, server = machine.open(), machine.server()
        second = machine.open()
        self.assertEqual((first.split("?")[0], machine.server()), (second.split("?")[0], server))
        self.assertNotEqual(first, second)
        self.assertEqual(machine.ask("POST", "/api/stop", {"pid": server["pid"]})[0], 200)
        self.assertTrue(wait_until(lambda: not board_start.board_platform.process_alive(server["pid"]), 10))
        machine.open()
        self.assertEqual(machine.server()["port"], server["port"])
        self.assertNotEqual(machine.server()["token"], server["token"])
        self.refused(machine.ask("GET", "/api/boards", token=server["token"]), 403, "wrong token")

    def test_it_ends_by_itself_without_a_page(self):
        machine = self.machine()
        started = subprocess.Popen([sys.executable, str(SKILL / "board_start.py"), "--serve", "--idle-seconds", "2"], env=machine.environment(), stderr=subprocess.PIPE)
        self.addCleanup(started.stderr.close)
        self.addCleanup(started.kill)
        self.assertTrue(wait_until(machine.state.exists, 20))
        end = time.monotonic() + 5
        while time.monotonic() < end:  # a page that asks keeps it
            self.assertEqual(machine.ask("GET", "/api/boards")[0], 200)
            time.sleep(0.3)
        self.assertEqual(started.wait(20), 0)

    def test_the_boards_it_starts_are_no_part_of_an_agents_turn(self):
        machine = self.machine()
        machine.board("shop")
        machine.command(RIVER_BOARD_DRIVEN=str(machine.home / "work" / "shop"))
        self.assertEqual(machine.ask("POST", "/api/open", {"board": machine.ids["shop"]})[0], 200)
        pid = json.loads((machine.home / "work" / "shop" / ".claude" / "board" / "server.json").read_text())["pid"]
        shown = subprocess.run(["ps", "eww", "-p", str(pid)], capture_output=True, text=True).stdout
        self.assertIn("board_server.py", shown)
        self.assertNotIn("RIVER_BOARD_DRIVEN", shown)


class PageTest(StartTest):
    def shown(self, address, size="1200,1000", seconds=8):
        """The page's document after `seconds` of its own time."""
        profile = tempfile.mkdtemp(prefix="board-chrome-")
        self.addCleanup(shutil.rmtree, profile, True)
        done = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic", "--user-data-dir=" + profile,
                               "--window-size=" + size, "--virtual-time-budget=" + str(seconds * 1000), "--dump-dom", address], capture_output=True, text=True, timeout=90)
        return done.stdout

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_the_page_shows_boards_and_agents(self):
        machine = self.machine()
        machine.board("shop", "<b>The shop</b>", asks=2)
        shutil.rmtree(machine.board("gone"))
        text = self.shown(machine.open())
        body = text[text.index("<body>"):]
        self.assertIn("&lt;b&gt;The shop&lt;/b&gt;", body)
        self.assertIn(">2 need you<", body)
        self.assertIn('aria-label="Take gone off the list"', body)
        self.assertIn('aria-label="Connect Codex"', body)
        self.assertIn("<title>(2) River Board</title>", text)
        self.assertNotIn(ACCOUNT, text)

    def pressed(self, machine, script):
        """What the page's own code gives back in `finish`, from a copy of River Board whose page runs `script` at its end."""
        copy = machine.root / "copy"
        shutil.copytree(PLUGIN, copy, ignore=shutil.ignore_patterns(".git", "tests", "media", "__pycache__"))
        file = copy / "skills" / "board" / "start.html"
        file.write_text(file.read_text().replace("\n</script>", """
const wait = (done) => new Promise(go => { const look = setInterval(() => { if (done()) { clearInterval(look); go(); } }, 50); });
const named = (label) => [...document.querySelectorAll("button")].find(b => b.getAttribute("aria-label") === label || b.textContent === label);
const finish = (result) => { const out = el("pre", null, JSON.stringify(result)); out.id = "result"; document.body.append(out); };
const opened = []; window.open = () => ({ closed: false, close() { this.closed = true; opened.push("closed"); }, location: { replace: (url) => opened.push(url) } });
(async () => { """ + script + """ })();
</script>"""))
        done = subprocess.run([sys.executable, str(copy / "skills" / "board" / "board_start.py")], env=machine.environment(), capture_output=True, text=True, timeout=60)
        text = self.shown(re.search(r"http://\S+", done.stdout).group(0), seconds=20)
        found = re.search(r'<pre id="result">(.*?)</pre>', text, re.S)
        self.assertTrue(found, text[text.index("<body>"):][:3000])
        return json.loads(html.unescape(found.group(1)))

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_the_presses_of_connect(self):
        machine = self.machine()
        said = self.pressed(machine, """
await wait(() => named("Connect Codex")); named("Connect Codex").click(); await wait(() => named("Write these lines"));
const shown = document.querySelector(".below pre").textContent; const before = (await ask("/api/agents")).agents.find(a => a.agent === "codex").connected;
named("Cancel").click(); const cancelled = !named("Connect Codex").hidden && document.querySelectorAll(".below:not([hidden])").length;
named("Connect Codex").click(); await wait(() => named("Write these lines")); named("Write these lines").click();
await wait(() => byId("agentsWait").textContent.startsWith("Codex is connected"));
finish({ shown, before, cancelled, after: byId("agentsWait").textContent, button: !!named("Connect Codex") });
""")
        self.assertIn('"SessionStart"', said["shown"])
        self.assertNotIn("init", said["shown"].splitlines()[0])
        self.assertEqual((said["before"], said["cancelled"], said["button"]), (False, 0, False))
        self.assertIn("type /hooks and trust river-board's three hooks", said["after"])

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_the_form_of_a_new_board_and_open(self):
        machine = self.machine(agents=("bob",))
        (machine.home / "shop").mkdir()
        said = self.pressed(machine, """
await wait(() => !byId("noBoards").hidden); byId("newButton").click(); await wait(() => byId("newAgent").options.length);
const oneAgent = byId("newAgentLabel").hidden; const send = () => byId("newForm").requestSubmit();
byId("newFolder").value = "~/nowhere"; send(); await wait(() => !byId("newError").hidden); const refused = byId("newError").textContent;
byId("newFolder").value = "~/shop"; byId("newTitle").value = "The shop"; send(); await wait(() => !byId("said").hidden); await wait(() => named("Open The shop"));
const made = byId("said").textContent; named("Open The shop").click(); await wait(() => opened.length === 3);
finish({ oneAgent, refused, made, opened, form: byId("newForm").hidden, none: byId("noBoards").hidden });
""")
        self.assertEqual((said["oneAgent"], said["refused"], said["form"], said["none"]), (True, "There is no folder ~/nowhere.", True, True))
        self.assertEqual(said["made"], "The shop is open. First connect IBM Bob below, under Agents. Then: Write your first card there. Bob answers on it.")
        first, second = said["opened"][1:3]
        self.assertEqual((said["opened"][0], first.partition("#")[0]), ("closed", second.partition("#")[0]))
        self.assertRegex(first, r"^http://127\.0\.0\.1:\d+/#key=[\w-]{32}$")
        self.assertNotEqual(first, second)

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_an_address_without_a_key_says_how_to_open_it(self):
        machine = self.machine()
        machine.board("shop", "Secret plans")
        text = self.shown(machine.open().split("?")[0], seconds=2)
        self.assertIn("This page needs its own address. Open it with the command river-board", text)
        self.assertNotIn("Secret plans", text)

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_the_file_leads_the_browser_to_the_page(self):
        machine = self.machine()
        machine.open()
        file = machine.ask("POST", "/api/key", {"file": True})[1]["file"]
        profile = tempfile.mkdtemp(prefix="board-chrome-")
        self.addCleanup(shutil.rmtree, profile, True)
        chrome = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic", "--user-data-dir=" + profile,
                                   "--remote-debugging-port=0", Path(file).as_uri()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(chrome.wait)
        self.addCleanup(chrome.kill)
        self.assertTrue(wait_until(lambda: not Path(file).exists(), 30))  # the server takes it away when the key comes

    @unittest.skipUnless(CHROME, "needs Chrome to run the page")
    def test_without_a_board_there_is_one_sentence_and_the_button(self):
        text = self.shown(self.machine(agents=()).open(), seconds=3)
        self.assertRegex(text, r'<p id="noBoards">There is no workspace on this machine yet')
        self.assertRegex(text, r'<button id="newButton"[^>]*class="primary"')


if __name__ == "__main__":
    unittest.main()
