"""Tests of install.sh and board_install.py (0.46.0): the one line that installs River Board, updates it and takes it out.

Each test has a machine of its own: a scratch HOME, a PATH with stand-ins for bob, codex and claude and the system's tools,
and a local copy of this checkout in place of GitHub, as a git repository and as the archive GitHub gives. Questions are
answered on a pseudo terminal, with the script on the standard input as `curl ... | sh` has it. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_install_0460.py
"""

import fcntl
import io
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from test_board import bobs_package, wait_until

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN / "install.sh"
FAKE_BOB = PLUGIN / "tests" / "fake_bob.py"
sys.path.insert(0, str(PLUGIN / "skills" / "board"))
import agent_bob  # noqa: E402
import agent_codex  # noqa: E402
import board_install  # noqa: E402
import board_launcher  # noqa: E402
import board_server  # noqa: E402
import board_updates  # noqa: E402

TOOLS = ("sh", "env", "uname", "mktemp", "rm", "mkdir", "curl", "tar", "gzip", "head", "tail", "grep", "cat", "ps", "xcode-select", "git")
VERSION = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"]
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null"]
ICON_QUESTION = re.compile(r"Make an icon .*\? \[Y/n\] $")
CLAUDE = """#!/bin/sh
echo "$@" >> "{log}"
if [ "$1" = --version ]; then echo "2.1.351 (Claude Code)"; exit; fi
{install}
"""


def git(folder, *arguments):
    environment = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")
    return subprocess.run([*GIT, *arguments], cwd=folder, env=environment, check=True, capture_output=True, text=True).stdout.strip()


class Machine:
    """A person's machine. `github` stands for the repository the line fetches from."""

    def __init__(self, test, agents=("bob",), tools=TOOLS, home="home"):
        self.test = test
        self.root = Path(tempfile.mkdtemp(prefix="board-install-")).resolve()
        self.home, self.bin, self.github, self.bob = (self.root / name for name in (home, "bin", "github", "bob"))
        self.project = self.home / "work" / "Dana's shop"
        for folder in (self.project, self.bin, self.bob, self.github):
            folder.mkdir(parents=True)
        test.addCleanup(self.clean)
        for tool in tools:
            if shutil.which(tool):
                (self.bin / tool).symlink_to(shutil.which(tool))
        self.script("python3", 'exec "' + sys.executable + '" "$@"')
        for name in agents:
            self.agent(name)
        self.app = self.home / ".river-board" / "app"
        self.copy = self.app / "plugins" / "river-board"
        self.hooks = self.home / ".bob" / "plugins" / "river-board" / "hooks" / "hooks.json"
        self.publish()

    def clean(self):
        for server in self.home.rglob(".claude/board/server.json"):
            try:
                os.kill(json.loads(server.read_text())["pid"], signal.SIGKILL)
            except (OSError, ValueError):
                pass
        shutil.rmtree(self.root, ignore_errors=True)

    def script(self, name, body):
        (self.bin / name).unlink(missing_ok=True)
        (self.bin / name).write_text("#!/bin/sh\n" + body + "\n")
        (self.bin / name).chmod(0o755)

    def agent(self, name, version="2.2.0"):
        if name == "bob":
            (self.bob / "plan.json").write_text(json.dumps({"version": version, "turns": [[{"say": "Hello from Bob."}]]}))
            self.script("bob", 'echo "$@" >> "' + str(self.bob / "starts") + '"\nexec python3 "' + str(FAKE_BOB) + '" "$@"')
            bobs_package(self.bin / "bob", version)
        else:
            self.script(name, "echo '" + name + " 1.5.0'")

    def bobs_starts(self):
        """The words Bob was started with, a line for each time."""
        return (self.bob / "starts").read_text().splitlines() if (self.bob / "starts").exists() else []

    def claude(self, install="exit 0"):
        self.script("claude", "")
        (self.bin / "claude").write_text(CLAUDE.format(log=self.root / "claude.log", install=install))
        return self.root / "claude.log"

    def publish(self, version=None):
        """What GitHub holds: this checkout, or a later version of it. Gives the commit."""
        if not (self.github / ".git").exists():
            shutil.copytree(PLUGIN, self.github, ignore=shutil.ignore_patterns(".git", "media", "tests", "__pycache__", ".DS_Store"), dirs_exist_ok=True)
            (self.github / ".gitignore").write_text(".DS_Store\n__pycache__/\n/archive/\n")
            git(self.github, "init", "-q", "-b", "main")
        if version:
            manifest = self.github / ".claude-plugin" / "plugin.json"
            manifest.write_text(json.dumps(dict(json.loads(manifest.read_text()), version=version)))
        git(self.github, "add", "-A")
        git(self.github, "commit", "-q", "-m", "a version")
        (self.github / "archive").mkdir(exist_ok=True)
        git(self.github, "archive", "--format=tar.gz", "--prefix=river-board-main/", "-o", "archive/HEAD.tar.gz", "HEAD")
        return git(self.github, "rev-parse", "HEAD")

    def environment(self, **more):
        return dict({"HOME": str(self.home), "PATH": str(self.bin), "TMPDIR": str(self.root), "FAKE_BOB": str(self.bob), "GIT_CONFIG_GLOBAL": "/dev/null",
                     "PYTHONDONTWRITEBYTECODE": "1", "RIVER_BOARD_DIGEST_CARD": "off", "RIVER_BOARD_SOURCE": self.github.as_uri()}, **more)

    def run(self, *options, folder=None, no_open=True, script=None, **more):
        """The line with no terminal. Gives (exit code, all it printed)."""
        options = ([] if not no_open or "--uninstall" in options else ["--no-open"]) + list(options)
        done = subprocess.run([str(self.bin / "sh"), "-s", "--", *options], input=script or SCRIPT.read_text(), cwd=folder or self.project, env=self.environment(**more),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True, timeout=120)
        return done.returncode, done.stdout

    def on_terminal(self, answers, *options, folder=None, before=""):
        """The line as typed on a terminal, with `answers` given in turn, one per question, and `before` typed as soon as it
        runs. Gives (exit code, the screen)."""
        ours, theirs = pty.openpty()

        def attach():
            os.setsid()
            fcntl.ioctl(theirs, termios.TIOCSCTTY, 0)
        line = 'cat "' + str(SCRIPT) + '" | sh -s -- "$@"'
        running = subprocess.Popen([str(self.bin / "sh"), "-c", line, "sh", *options], cwd=folder or self.project, env=self.environment(RIVER_BOARD_NO_BROWSER="1"),
                                   stdin=theirs, stdout=theirs, stderr=theirs, preexec_fn=attach)
        os.close(theirs)
        screen, left, deadline = "", list(answers), time.time() + 120
        if before:
            os.write(ours, before.encode())
        try:
            while time.time() < deadline:
                if select.select([ours], [], [], 0.2)[0]:
                    try:
                        read = os.read(ours, 4096)
                    except OSError:
                        break
                    if not read:
                        break
                    screen += read.decode("utf-8", errors="replace").replace("\r\n", "\n")
                if ICON_QUESTION.search(screen):  # only where there is a desktop: test_launcher.py has the icon
                    os.write(ours, b"n\n")
                    screen += "\n"
                elif left and re.search(r"\[(Y/n|y/N|1)\] $", screen):
                    os.write(ours, left.pop(0).encode())
                    screen += "\n"
            return running.wait(30), screen
        finally:
            running.kill()
            running.wait()
            os.close(ours)

    def files(self):
        """What is in the home folder, without what Apple's Python and the board's server keep there, and the lock of git's own
        upkeep, which comes and goes in the background."""
        return {str(path.relative_to(self.home)): path.read_bytes() if path.is_file() else None for path in self.home.rglob("*")
                if "Library" not in path.parts and path.name != "maintenance.lock"}

    def changed(self, before):
        """The names whose file came, went or changed since `before`."""
        now = self.files()
        return sorted(name for name in {**before, **now} if before.get(name, "none") != now.get(name, "none"))

    def pointer(self, project=None):
        return json.loads(((project or self.project) / ".claude" / "board.json").read_text())

    def first_card(self):
        """A card, as the page writes it."""
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 1))  # a reply from before the board's first start starts no turn
        self.request("POST", "/api/write", {"page": True, "writes": [
            {"op": "set", "collection": "streams", "doc_id": "c1", "data": {"no": 1, "title": "A shop page", "state": "idle", "updatedAt": at}},
            {"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "c1", "kind": "question", "askedBy": "you", "title": "Make a page", "reply": "Make a page",
                                                                         "status": "answered", "order": 1, "repliedAt": at}}]})

    def request(self, method, path, body=None):
        server = json.loads((self.project / ".claude" / "board" / "server.json").read_text())
        asked = urllib.request.Request("http://127.0.0.1:" + str(server["port"]) + path, method=method, data=json.dumps(body).encode() if body else None,
                                       headers={"X-Board-Token": server["token"], "Content-Type": "application/json"})
        with urllib.request.urlopen(asked, timeout=10) as answer:
            return json.loads(answer.read())

    def docs(self, collection):
        return {doc["id"]: doc["data"] for doc in self.request("GET", "/api/docs/" + collection)["docs"]}


class InstallTest(unittest.TestCase):
    def test_a_dry_run_says_what_it_would_do_in_six_lines_and_changes_nothing(self):
        machine = Machine(self)
        real = os.readlink(machine.bin / "mktemp")
        machine.script("mktemp", real + ' "$@" | "' + str(machine.bin / "tee") + '" -a "' + str(machine.root / "made") + '"')
        (machine.bin / "tee").symlink_to(shutil.which("tee"))
        before = machine.files()
        code, said = machine.run("--dry-run", no_open=False)
        lines = said.strip().splitlines()
        self.assertEqual((code, machine.changed(before)), (0, []))
        self.assertLessEqual(len(lines[1:-1]), 6)
        self.assertIn("Found: IBM Bob 2.2.0 and Python ", said)
        self.assertIn("It writes its files to ~/.river-board/app and a plugin for IBM Bob to ~/.bob/plugins/river-board.", lines)
        self.assertIn('It makes a board for this folder, "Dana\'s shop", in .claude/board.json and .claude/board, notes it in ~/.river-board/boards, keeps what you allow its agents in ~/.river-board/trust, and opens it in your browser.', lines)
        self.assertEqual(lines[-1], "Nothing was changed: this was a dry run.")
        fetched = Path((machine.root / "made").read_text().strip())
        self.assertEqual((fetched.parent.resolve(), fetched.exists()), (machine.root, False))  # it was there, and it is gone

    def test_without_a_terminal_it_asks_nobody_and_changes_nothing(self):
        machine = Machine(self)
        before = machine.files()
        code, said = machine.run()
        self.assertEqual((code, machine.changed(before)), (1, []))
        self.assertTrue(said.strip().endswith("To go on without the question, add --yes to the options of the line."), said)

    def test_enter_installs_and_opens_a_board_of_the_folder(self):
        machine = Machine(self)
        code, screen = machine.on_terminal(["\n"])
        self.assertEqual(code, 0, screen)
        commit = git(machine.github, "rev-parse", "HEAD")
        self.assertTrue(screen.strip().endswith("River Board " + VERSION + " (commit " + commit[:7] + ") is installed in ~/.river-board/app."), screen)
        self.assertIn("Go on there: write your first card. Bob answers on it.", screen)
        self.assertEqual(machine.pointer(), {"mode": "local", "title": "Dana's shop", "session": "bob"})
        self.assertEqual(machine.docs("meta")["board"]["title"], "Dana's shop")
        self.assertIn("What you write on a card starts Bob. Each turn costs coins, about 0.1 for a small one.", screen.split("Go on? [Y/n]")[0])
        self.assertEqual(sorted(path.name for path in machine.app.parent.iterdir()), ["app", "bin", "boards", "trust"])
        command = json.loads(machine.hooks.read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        self.assertIn(str(machine.app / "plugins" / "river-board" / "skills" / "board" / "board_hooks.py"), command)
        given = json.dumps({"session_id": "a" * 32, "cwd": str(machine.project), "hook_event_name": "SessionStart"})
        handed = subprocess.run(["/bin/sh", "-c", command], input=given, capture_output=True, text=True, cwd=machine.project, env=machine.environment())
        self.assertIn("You work on this board as the session bob.", handed.stdout, handed.stderr)

    def test_no_and_an_ended_terminal_change_nothing(self):
        machine = Machine(self)
        before = machine.files()
        for answer in ("n\n", "\x04", "\x03"):
            code, screen = machine.on_terminal([answer])
            self.assertNotEqual(code, 0)
            self.assertEqual(machine.changed(before), [], repr(answer))
        self.assertIn("Nothing was changed. Run the line again when you like.", machine.on_terminal(["n\n"])[1])

    def test_from_the_line_to_bobs_first_answer(self):
        machine = Machine(self)
        self.assertEqual(machine.run("--yes")[0], 0)
        machine.first_card()
        self.assertTrue(wait_until(lambda: any(line["text"] == "Hello from Bob." and line["stream"] == "c1" for line in machine.docs("talk").values()), 40), machine.docs("talk"))

    def test_the_same_line_updates_and_keeps_the_board(self):
        machine = Machine(self)
        machine.run("--yes")
        data = {name: content for name, content in machine.files().items() if "/.claude/board/data/" in name}
        code, said = machine.run()  # nothing to write: nothing to ask
        self.assertEqual(code, 0, said)
        self.assertNotIn("[Y/n]", said)
        self.assertIn('The board "Dana\'s shop" of this folder is there already.', said)

        commit = machine.publish("9.0.0")
        self.assertEqual(machine.run()[0], 1)  # an update asks
        code, screen = machine.on_terminal(["y\n"])
        self.assertEqual(code, 0, screen)
        self.assertIn("It writes its files to ~/.river-board/app (now " + VERSION + " (commit ", screen)
        self.assertIn("River Board 9.0.0 (commit " + commit[:7] + ") is installed", screen)
        self.assertEqual(git(machine.copy, "rev-parse", "HEAD"), commit)
        self.assertEqual(machine.request("GET", "/api/ping")["version"], "9.0.0")  # the board of this folder moved along
        self.assertEqual({name: content for name, content in machine.files().items() if "/.claude/board/data/" in name}, data)
        self.assertEqual(sorted(path.name for path in machine.app.parent.iterdir()), ["app", "bin", "boards", "trust"])

    def test_an_install_with_changes_of_the_persons_own_is_left_alone(self):
        machine = Machine(self)
        machine.run("--yes")
        machine.publish("9.0.0")
        skill = machine.app / "plugins" / "river-board" / "skills" / "board"
        (skill / "__pycache__").mkdir(exist_ok=True)
        (skill / "__pycache__" / "x.pyc").write_text("no change of the person's")

        def refused(name):
            before = machine.files()
            for options in (("--yes",), ("--uninstall", "--yes")):
                code, said = machine.run(*options)
                self.assertEqual((code, machine.changed(before)), (1, []), said)
                self.assertIn("~/.river-board/app has changes of your own (" + name, said)

        (skill / "mine.py").write_text("mine")
        refused("plugins/river-board/skills/board/mine.py")
        (skill / "mine.py").unlink()
        (skill / "sw.js").write_text("changed")
        refused("plugins/river-board/skills/board/sw.js")
        git(machine.copy, "stash")
        refused("commits or a stash of your own")
        git(machine.copy, "stash", "drop")
        git(machine.copy, "commit", "-q", "--allow-empty", "-m", "mine")
        refused("commits or a stash of your own")
        git(machine.copy, "reset", "-q", "--hard", "origin/main")
        git(machine.copy, "pull", "-q")  # what the person pulled with git is no change of theirs
        machine.publish("9.0.1")
        self.assertEqual(machine.run("--yes")[0], 0)

    def test_a_copy_from_before_the_move_is_updated_in_its_place(self):
        """Before 0.50.0 the app folder itself was the git clone, with River Board in plugins/river-board. The hooks stay as they are."""
        machine = Machine(self, agents=("bob", "codex"))
        self.assertEqual(machine.run("--agent", "bob", "--yes")[0], 0)
        self.assertEqual(machine.run("--agent", "codex", "--yes")[0], 0)
        old = machine.root / "old"
        shutil.copytree(machine.github, old / "plugins" / "river-board", ignore=shutil.ignore_patterns(".git", "archive"))
        git(old, "init", "-q", "-b", "main")
        git(old, "add", "-A")
        git(old, "commit", "-q", "-m", "before the move")
        shutil.rmtree(machine.app)
        git(machine.root, "clone", "-q", "--depth", "1", old.as_uri(), str(machine.app))
        record = {"source": "https://github.com/roy651/cc-plugins", "commit": git(old, "rev-parse", "HEAD"), "files": board_install.files_in(machine.app)}
        (machine.app / board_updates.INSTALL_RECORD).write_text(json.dumps(record))
        hooks = {path: path.read_bytes() for path in (machine.hooks, machine.home / ".codex" / "hooks.json")}
        (machine.app / "mine.txt").write_text("mine")
        self.assertIn("has changes of your own (mine.txt)", machine.run("--agent", "bob", "--yes")[1])
        (machine.app / "mine.txt").unlink()

        commit = machine.publish("9.0.0")
        code, said = machine.run("--agent", "bob", "--yes")
        self.assertEqual(code, 0, said)
        self.assertIn("River Board 9.0.0 (commit " + commit[:7] + ") is installed", said)
        self.assertEqual((git(machine.copy, "rev-parse", "HEAD"), (machine.app / ".git").exists()), (commit, False))
        self.assertEqual({path: path.read_bytes() for path in hooks}, hooks)  # Codex too, which --agent bob does not connect
        self.assertTrue((machine.copy / "skills" / "board" / "board_hooks.py").is_file())
        (machine.app / "mine.txt").write_text("mine")
        machine.publish("9.0.1")
        self.assertIn("has changes of your own (mine.txt)", machine.run("--agent", "bob", "--yes")[1])

    def test_where_git_is_missing_the_archive_does(self):
        machine = Machine(self, tools=[tool for tool in TOOLS if tool != "git"])
        commit = git(machine.github, "rev-parse", "HEAD")
        code, said = machine.run("--yes")
        self.assertEqual(code, 0, said)
        self.assertIn("(commit " + commit[:7] + ") is installed", said)
        self.assertFalse((machine.copy / ".git").exists())
        self.assertEqual(machine.run()[0], 0)  # known to be the same one: nothing to ask

        commit = machine.publish("9.0.0")
        script = machine.app / "plugins" / "river-board" / "skills" / "board" / "sw.js"
        kept = script.read_bytes()
        script.write_text("changed")
        code, said = machine.run("--yes")
        self.assertEqual((code, script.read_text()), (1, "changed"))
        self.assertIn("has changes of your own (plugins/river-board/skills/board/sw.js)", said)
        script.write_bytes(kept)
        self.assertIn("River Board 9.0.0 (commit " + commit[:7] + ") is installed", machine.run("--yes")[1])

    @unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/git").exists(), "only a Mac has the stand-in git")
    def test_a_mac_without_the_command_line_tools_does_not_start_apples_git(self):
        machine = Machine(self, tools=[tool for tool in TOOLS if tool != "git"])
        machine.script("xcode-select", "exit 2")
        machine.script("python3", 'exec "' + sys.executable + '" "$@"')
        code, said = machine.run("--yes", PATH=str(machine.bin) + ":/usr/bin")
        self.assertEqual(code, 0, said)
        self.assertFalse((machine.copy / ".git").exists())

    def test_hooks_of_another_copy_are_named_before_they_move(self):
        machine = Machine(self, agents=("bob", "codex"))
        other = machine.home / "my plugins" / "river-board"
        shutil.copytree(machine.github, other, ignore=shutil.ignore_patterns(".git", "archive"))
        subprocess.run([sys.executable, str(other / "skills" / "board" / "board.py"), "init", "--agent", "all", "--yes"], env=machine.environment(), check=True, capture_output=True)
        kept = {name: content for name, content in machine.files().items() if name.startswith("my plugins")}
        code, said = machine.run("--agent", "bob", "--dry-run")
        self.assertIn("IBM Bob runs River Board " + VERSION + " from ~/my plugins/river-board now, and moves to the new files. The old ones stay.", said)
        self.assertIn("my plugins", machine.hooks.read_text())
        self.assertEqual(machine.run("--agent", "bob", "--yes")[0], 0)
        self.assertIn(str(machine.app), machine.hooks.read_text())
        codex = (machine.home / ".codex" / "hooks.json").read_text()
        self.assertIn("my plugins", codex)  # --agent bob: Codex keeps its copy
        self.assertEqual({name: content for name, content in machine.files().items() if name.startswith("my plugins")}, kept)
        # An uninstall takes out only what runs this copy.
        code, said = machine.run("--uninstall", "--yes")
        self.assertEqual((code, machine.hooks.exists(), (machine.home / ".codex" / "hooks.json").read_text()), (0, False, codex), said)

    def test_uninstall_asks_and_leaves_the_boards(self):
        machine = Machine(self, agents=("bob", "codex"))
        (machine.home / ".codex").mkdir()
        (machine.home / ".codex" / "hooks.json").write_text('{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}')
        before = machine.files()
        self.assertEqual(machine.on_terminal(["1\n", "\n"])[0], 0)
        board = {name: content for name, content in machine.files().items() if name.startswith("work/")}
        pid = json.loads((machine.project / ".claude" / "board" / "server.json").read_text())["pid"]
        whole = machine.files()
        self.assertEqual(machine.on_terminal(["\n"], "--uninstall")[0], 1)  # Enter is no here
        self.assertEqual(machine.changed(whole), [])
        code, screen = machine.on_terminal(["y\n"], "--uninstall")
        self.assertEqual(code, 0, screen)
        self.assertIn("Your boards stay", screen)
        after = machine.files()
        self.assertEqual({name: after[name] for name in after if not name.startswith("work/")}, {name: before[name] for name in before if not name.startswith("work/")})
        self.assertEqual({name for name in board if "/data" in name or name.endswith("board.json")} - set(after), set())
        with self.assertRaises(OSError):  # the board's server ran from the folder that is gone
            for _ in range(50):
                os.kill(pid, 0)
                time.sleep(0.1)
        self.assertIn("there is nothing to take out", machine.run("--uninstall", "--yes")[1])

    def test_no_board_in_the_home_folder_nor_in_its_own(self):
        machine = Machine(self)
        code, said = machine.run("--yes", folder=machine.home)
        self.assertEqual(code, 0, said)
        self.assertIn("This is your home folder, not a project's. To open a board, go to a project's folder (cd) and run the same line there", said)
        self.assertIn("This is River Board's own folder", machine.run("--yes", folder=machine.app / "plugins")[1])
        self.assertEqual(list(machine.home.rglob("board.json")), [])

    def test_a_folder_with_a_board_or_a_joined_one_opens_that(self):
        machine = Machine(self)
        machine.run("--yes")
        port = json.loads((machine.project / ".claude" / "board" / "server.json").read_text())["port"]
        joined, inside = machine.home / "work" / "api", machine.project / "src"
        for folder in (joined / ".claude", inside):
            folder.mkdir(parents=True)
        (joined / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(machine.project), "session": "api"}))
        for folder in (joined, inside):
            code, said = machine.run(folder=folder)
            self.assertEqual(code, 0, said)
            self.assertIn("http://127.0.0.1:" + str(port) + "/", said)
        self.assertIn("of ~/work/Dana's shop, which holds this folder, is there already", said)
        self.assertEqual(machine.pointer(joined)["mode"], "joined")
        self.assertFalse((inside / ".claude").exists())

    def test_two_agents_and_the_question_whose_board_it_is(self):
        machine = Machine(self, agents=("bob", "codex"))
        before = machine.files()
        code, said = machine.run("--yes")
        self.assertEqual((code, machine.changed(before)), (1, []))
        self.assertIn("with --agent bob or --agent codex", said)
        code, screen = machine.on_terminal(["7\n", "2\n", "\n"])
        self.assertEqual(code, 0, screen)
        self.assertEqual(screen.count("Which agent is this folder's board for? 1 IBM Bob, 2 Codex [1]"), 2)
        self.assertEqual(machine.pointer()["session"], "codex")
        self.assertIn("Go on there: write your first card. Codex answers on it.", screen)
        self.assertIn("What you write on a card starts Codex.", screen)
        self.assertTrue(machine.hooks.exists() and (machine.home / ".codex" / "hooks.json").exists())  # both are connected

    def test_a_bob_too_old_is_said_without_a_command(self):
        machine = Machine(self)
        machine.agent("bob", "1.9.3")
        before = machine.files()
        code, said = machine.run("--yes")
        self.assertEqual((code, machine.changed(before)), (1, []))
        self.assertTrue(said.strip().endswith("IBM Bob 1.9.3 is older than 2.0, which River Board needs. Update it the way your company or IBM's page (https://bob.ibm.com/download) says. Then run the line again."), said)
        machine.agent("bob", "2.1.0")
        code, said = machine.run("--yes")
        self.assertEqual(code, 0, said)
        self.assertIn("The board runs Bob from Bob Shell 2.2.0 on. Update Bob the way your company or IBM's page (https://bob.ibm.com/download) says.", said)
        self.assertNotIn("npm", said)
        self.assertIn("Next, start bob in this folder, trust the folder when Bob asks, and type /river-board:board open.", said)

    def test_no_part_of_the_line_starts_bob(self):
        """A Bob that starts may update itself. Only a card starts it, or the person who signs in."""
        machine = Machine(self)
        for options in (["--dry-run"], ["--yes"], ["--yes"], ["--uninstall", "--yes"]):
            code, said = machine.run(*options)
            self.assertEqual((code, machine.bobs_starts()), (0, []), " ".join(options) + said)
            if options != ["--uninstall", "--yes"]:
                self.assertIn("Found: IBM Bob 2.2.0 and Python", said)
        shutil.rmtree(machine.root / "lib" / "node_modules" / "@ibm")  # now it is a command nobody knows the package of
        machine.script("bob", 'echo "$@" >> "' + str(machine.bob / "starts") + '"\necho 2.2.0')
        code, said = machine.run("--yes")
        self.assertEqual((code, machine.bobs_starts()), (0, []), said)
        self.assertIn("Found: IBM Bob (its version is not known) and Python", said)
        self.assertIn(". The board needs Bob 2.2 or later, and no file says which version this one is.", said)
        another = machine.home / "work" / "garden"
        another.mkdir()
        self.assertIn("Go on there: write your first card. Bob answers on it, if it is new enough.", machine.run("--yes", folder=another)[1])

    def test_claude_code_installs_its_own_plugin(self):
        machine = Machine(self, agents=())
        plugins = machine.home / ".claude" / "plugins"
        copy = plugins / "cache" / "river-board"
        entry = json.dumps({"plugins": {"river-board@cc-plugins": [{"scope": "user", "version": VERSION, "installPath": str(copy)}]}})
        log = machine.claude('mkdir -p "' + str(plugins / "cache") + '"\n/bin/cp -R "' + str(machine.github) + '" "' + str(copy) + '"\ncat > "'
                             + str(plugins / "installed_plugins.json") + "\" <<'EOF'\n" + entry + "\nEOF")
        code, said = machine.run("--yes")
        self.assertEqual(code, 0, said)
        self.assertEqual(log.read_text().splitlines().count("plugin install river-board --marketplace roy651/river-board"), 1)
        self.assertFalse(machine.app.exists())  # no second way beside Claude's own
        self.assertEqual(machine.pointer()["session"], "claude")
        self.assertEqual(machine.request("GET", "/api/ping")["board"], str(copy / "skills" / "board" / "board.py"))
        self.assertIn("Next, start Claude Code in this folder and type /board", said)
        self.assertEqual(machine.run()[0], 0)
        self.assertEqual(log.read_text().count("plugin install"), 1)

    def test_a_claude_code_that_does_not_install_is_told_with_its_own_words(self):
        machine = Machine(self, agents=())
        machine.claude("echo 'the marketplace did not answer' >&2; exit 1")
        code, said = machine.run("--yes")
        self.assertEqual(code, 1)
        self.assertIn("Claude Code did not install its plugin: the marketplace did not answer. Run it yourself to see why: claude plugin install river-board", said)
        self.assertFalse((machine.project / ".claude").exists())

    def test_what_is_missing_is_said_in_one_sentence_with_what_to_do(self):
        machine = Machine(self, agents=())
        before = machine.files()
        said = [machine.run("--yes")[1]]
        machine.agent("bob")
        said += [machine.run("--yes", "--agent", "codex")[1], machine.run("--yes", RIVER_BOARD_SOURCE="file:///nowhere")[1], machine.run("--yes", "--folder", "/nowhere")[1]]
        old = 'if [ "$1" = -c ]; then exec "' + sys.executable + '" -c "import sys; sys.version_info = (3, 8, 1); $2"; fi\necho Python 3.8.1'
        machine.script("python3", old)
        said.append(machine.run("--yes")[1])
        (machine.bin / "python3").unlink()
        said.append(machine.run("--yes")[1])
        wanted = ["No coding agent is on this machine: there is no bob, codex or claude command. Install IBM Bob's shell", "Codex is not on this machine: there is no codex command. Install the Codex CLI",
                  "River Board could not be fetched from file:///nowhere", "There is no folder /nowhere", "River Board needs Python 3.9 or later, and python3 here is Python 3.8.1.", "River Board needs python3, and it is not on this machine."]
        for text, start in zip(said, wanted):
            self.assertIn(start, text)
        self.assertEqual(machine.changed(before), [])

    def test_a_folder_the_installer_did_not_make_is_not_touched(self):
        machine = Machine(self)
        machine.app.mkdir(parents=True)
        (machine.app / "mine.txt").write_text("mine")
        before = machine.files()
        for options in (("--yes",), ("--uninstall", "--yes")):
            code, said = machine.run(*options)
            self.assertEqual((code, machine.changed(before)), (1, []))
            self.assertIn("~/.river-board/app is there already and this installer did not make it.", said)
        elsewhere = machine.home / "tools" / "river board"
        self.assertEqual(machine.run("--yes", "--app", str(elsewhere))[0], 0)
        self.assertIn(str(elsewhere), machine.hooks.read_text())

    def test_a_download_that_breaks_off_runs_nothing(self):
        machine = Machine(self)
        whole = SCRIPT.read_text()
        end = whole.rindex("}")
        for cut in range(whole.rindex("{ main"), end + 1):
            code, said = machine.run("--yes", script=whole[:cut])
            self.assertNotIn("Fetching", said, whole[:cut][-30:])
        self.assertFalse(machine.app.exists())


    def test_a_bob_the_board_runs_does_not_end_the_board(self):
        machine = Machine(self)
        machine.run("--yes")
        machine.publish("9.0.0")
        whole = machine.files()
        line = 'cat "' + str(SCRIPT) + '" | sh -s -- --yes --no-open --agent bob --folder "$PWD" 2>&1'
        (machine.bob / "plan.json").write_text(json.dumps({"version": "2.2.0", "turns": [[{"shell": line}]]}))
        machine.first_card()
        self.assertTrue(wait_until(lambda: any("The person has to run it in a terminal of their own: curl" in line["text"] for line in machine.docs("talk").values()), 60), machine.docs("talk"))
        self.assertEqual([name for name in machine.changed(whole) if name.startswith(".river-board/app")], [])
        self.assertEqual(machine.run("--uninstall", "--yes", RIVER_BOARD_DRIVEN=str(machine.project))[0], 1)
        self.assertTrue(machine.app.exists() and machine.hooks.exists())

    def test_what_was_typed_before_the_question_is_no_answer(self):
        machine = Machine(self)
        before = machine.files()
        code, screen = machine.on_terminal(["n\n"], before="\ny\n")
        self.assertEqual((code, machine.changed(before)), (1, []), screen)

    def test_a_home_folder_with_other_letters(self):
        for name in ("José", "a$b"):
            machine = Machine(self, agents=("bob", "codex"), home=name)
            code, said = machine.run("--yes", "--agent", "bob")
            self.assertEqual(code, 0, said)
            command = json.loads(machine.hooks.read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            ran = subprocess.run(["/bin/sh", "-c", command], input="{}", capture_output=True, text=True, cwd=machine.project, env=machine.environment())
            self.assertEqual((ran.returncode, ran.stderr), (0, ""))
            self.assertEqual(machine.run("--uninstall", "--yes")[0], 0)
            self.assertFalse(machine.hooks.exists() or machine.app.exists(), name)

    def test_the_updates_line_connects_no_other_agent(self):
        machine = Machine(self, agents=("bob", "codex"))
        machine.run("--yes", "--agent", "bob")
        machine.publish("9.0.0")
        options = board_updates.update_lines(machine.app, machine.project, "bob")[0].split("sh -s -- ")[1].split(" --app")[0].split()
        code, said = machine.run("--yes", *options)
        self.assertEqual((code, (machine.home / ".codex").exists()), (0, False), said)
        self.assertNotIn("Codex", said)

    def test_uninstall_is_for_all_agents(self):
        machine = Machine(self, agents=("bob", "codex"))
        machine.run("--yes", "--agent", "bob")
        whole = machine.files()
        code, said = machine.run("--uninstall", "--agent", "bob", "--yes")
        self.assertEqual((code, machine.changed(whole)), (1, []))
        self.assertIn("board.py init --undo --agent bob --yes", said)

    def test_a_folder_the_person_may_not_write_in(self):
        machine = Machine(self)
        before = machine.files()
        machine.project.chmod(0o555)
        self.addCleanup(machine.project.chmod, 0o755)
        code, said = machine.run("--yes")
        self.assertEqual((code, machine.changed(before)), (1, []))
        self.assertIn("A board cannot be made in ~/work/Dana's shop, since you may not write there.", said)

    def test_every_place_it_writes_is_named(self):
        machine = Machine(self, agents=("bob", "codex"))
        git(machine.project, "init", "-q")
        before = machine.files()
        code, screen = machine.on_terminal(["1\n", "\n"])
        said = " ".join(screen.split())
        named = ["~/.river-board/app", "~/.river-board/bin", "~/.river-board/boards", "~/.river-board/trust", "~/.bob/plugins/river-board", "~/.codex/hooks.json", "~/.codex/river-board-init", "~/.agents/skills/river-board"]
        self.assertEqual([place for place in named if place not in said], [])
        self.assertIn("in .claude/board.json and .claude/board (kept out of git by a line in .git/info/exclude)", said)
        inside = tuple(place[2:] for place in named) + ("work/Dana's shop/.claude", "work/Dana's shop/.git/info/exclude")
        made = [name for name in machine.changed(before) if (machine.home / name).is_file()]
        self.assertEqual([name for name in made if not name.startswith(inside)], [])
        git(machine.project, "add", "-A")
        self.assertEqual(git(machine.project, "status", "--short"), "")

    def test_an_update_waits_for_a_turn(self):
        machine = Machine(self)
        machine.run("--yes")
        (machine.bob / "plan.json").write_text(json.dumps({"version": "2.2.0", "turns": [[{"until": "go"}, {"say": "The first run."}], [{"say": "A second run."}]]}))
        machine.first_card()
        prompts = lambda: [entry for entry in map(json.loads, (machine.bob / "log.jsonl").read_text().splitlines()) if entry["what"] == "prompt"]
        self.assertTrue(wait_until(lambda: (machine.bob / "log.jsonl").exists() and prompts(), 40))
        machine.publish("9.0.0")
        whole = machine.app / "plugins" / "river-board" / ".claude-plugin" / "plugin.json"
        code, screen = machine.on_terminal(["y\n", "n\n"])
        self.assertEqual((code, json.loads(whole.read_text())["version"]), (1, VERSION))
        self.assertIn('The agent of the board "Dana\'s shop" is at work now, and this would cut it off.', screen)
        later = threading.Timer(6, (machine.bob / "go").write_text, [""])
        later.start()
        self.addCleanup(later.cancel)
        self.assertEqual(machine.run("--yes")[0], 0)
        self.assertEqual(machine.request("GET", "/api/ping")["version"], "9.0.0")
        self.assertEqual((len(prompts()), [line["text"] for line in machine.docs("talk").values() if line["who"] == "claude"]), (1, ["The first run."]))

    def test_a_dry_runs_commit_is_what_gets_installed(self):
        machine = Machine(self)
        seen = re.search(r"\(commit (\w+)\)", machine.run("--dry-run")[1]).group(1)
        machine.publish("9.0.0")
        before = machine.files()
        code, said = machine.run("--yes", "--commit", seen)
        self.assertEqual((code, machine.changed(before)), (1, []))
        self.assertIn(", not commit " + seen + ". Nothing was changed. Look at it again with --dry-run", said)
        seen = re.search(r"\(commit (\w+)\)", machine.run("--dry-run")[1]).group(1)
        self.assertEqual(machine.run("--yes", "--commit", seen)[0], 0)

    def test_a_download_that_hangs_asks_or_is_a_web_page(self):
        machine = Machine(self)
        log = machine.root / "git.log"
        machine.script("git", 'echo "$GIT_TERMINAL_PROMPT|$GIT_ASKPASS|$GIT_SSH_COMMAND|$*" >"' + str(log) + '"\nexec /bin/sleep 300')
        started = time.time()
        code, said = machine.run("--dry-run", RIVER_BOARD_PATIENCE="1")
        self.assertEqual(code, 0, said)  # the archive took its place
        self.assertLess(time.time() - started, 60)
        self.assertIn("0|true|ssh -o BatchMode=yes -o ConnectTimeout=15|-c credential.helper= clone", log.read_text())
        (machine.github / "archive" / "HEAD.tar.gz").write_text("<!DOCTYPE html>\n<html><body>Sign in to the network</body></html>")
        code, said = machine.run("--yes", RIVER_BOARD_PATIENCE="1")
        self.assertEqual((code, machine.app.exists()), (1, False))
        self.assertIn("(a web page came in its place, as a proxy or a sign-in page sends it). Check the connection, then run this line again.", said)

    def test_the_folder_above_another_place_stays(self):
        machine = Machine(self)
        app = machine.home / "disk" / "rb"
        machine.run("--yes", "--app", str(app))
        self.assertEqual(machine.run("--uninstall", "--yes", "--app", str(app))[0], 0)
        self.assertEqual((app.exists(), app.parent.exists()), (False, True))


class PutAppTest(unittest.TestCase):
    """The swap of the folder, in this process: what stops it in the middle."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="board-app-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.app, self.copy = self.root / "rb" / "app", self.root / "copy"
        self.copy.mkdir()
        (self.copy / "a.txt").write_text("new")
        self.app.mkdir(parents=True)
        (self.app / "a.txt").write_text("old")
        patched = mock.patch.object(board_install, "COPY", self.copy)
        patched.start()
        self.addCleanup(patched.stop)

    def beside(self):
        return sorted(path.name for path in self.app.parent.iterdir())

    def test_ctrl_c_between_the_two_renames(self):
        real = Path.rename

        def rename(path, target):
            if path.name.startswith(board_install.BUILDING):
                raise KeyboardInterrupt
            return real(path, target)
        with mock.patch.object(Path, "rename", rename), self.assertRaises(KeyboardInterrupt):
            board_install.put_app(self.app, "")
        self.assertEqual(((self.app / "a.txt").read_text(), self.beside()), ("old", ["app"]))

    def test_what_a_killed_install_left_goes_and_a_running_ones_stays(self):
        gone = subprocess.Popen(["/bin/sh", "-c", "exit"])
        gone.wait()
        for number in (gone.pid, os.getppid()):
            (self.app.parent / (board_install.BUILDING + str(number))).mkdir()
        (self.app.parent / (board_install.OLD + "notes")).mkdir()  # no number: not one of ours
        board_install.put_app(self.app, "")
        self.assertEqual((self.app / board_install.PLUGIN / "a.txt").read_text(), "new")
        self.assertEqual(self.beside(), sorted([board_install.BUILDING + str(os.getppid()), board_install.OLD + "notes", "app"]))

    def test_a_full_disk_is_one_reason(self):
        for number in range(200):
            (self.copy / ("file" + str(number))).write_text("x")
        with mock.patch.object(shutil, "copyfile", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError) as stopped:
            board_install.put_app(self.app, "")
        self.assertIn("No space left on device", str(stopped.exception))
        self.assertLess(len(str(stopped.exception)), 300)
        self.assertEqual((self.app / "a.txt").read_text(), "old")


class AtWorkTest(unittest.TestCase):
    def test_what_an_older_server_keeps_tells_too(self):
        project = Path(tempfile.mkdtemp(prefix="board-work-"))
        self.addCleanup(shutil.rmtree, project, True)
        (project / ".claude" / "board").mkdir(parents=True)
        kept = project / ".claude" / "board" / "drive.json"
        for answer, turns, works in (({"working": True}, {}, True), ({"working": False}, {"bob": {}}, False), ({}, {"bob": {}}, True), ({}, {}, False), (None, {"bob": {}}, False)):
            kept.write_text(json.dumps({"turns": turns}))
            with mock.patch.object(board_install, "answering_server", return_value=(None, answer)):
                self.assertIs(board_install.at_work(project), works, (answer, turns))


class ScriptTest(unittest.TestCase):
    def test_the_shell_reads_it(self):
        for shell in filter(None, (shutil.which("dash"), shutil.which("sh"))):
            self.assertEqual(subprocess.run([shell, "-n", str(SCRIPT)], capture_output=True, text=True).stderr, "")
        if shutil.which("shellcheck"):
            checked = subprocess.run(["shellcheck", "-s", "sh", str(SCRIPT)], capture_output=True, text=True)
            self.assertEqual(checked.stdout, "")

    def test_the_page_for_agents_names_the_options_there_are(self):
        page = (PLUGIN / "INSTALL.md").read_text()
        self.assertLessEqual(len(page.splitlines()), 25)
        shown = subprocess.run([sys.executable, str(PLUGIN / "skills" / "board" / "board_install.py"), "--help"], capture_output=True, text=True).stdout
        used = set(re.findall(r"--[a-z][a-z-]+", page))
        self.assertTrue({"--dry-run", "--yes", "--agent", "--folder"} <= used)
        self.assertEqual({option for option in used if option not in shown}, set())
        self.assertEqual({option for option in re.findall(r"^#   (--[a-z-]+)", SCRIPT.read_text(), re.M) if option not in shown}, set())
        self.assertIn(board_updates.INSTALL_LINE, SCRIPT.read_text())
        self.assertIn(board_updates.INSTALL_LINE, (PLUGIN / "README.md").read_text())

    def test_on_windows_it_is_three_steps_everywhere(self):
        """Download, look, run, as the README has them. The pipe is for the Mac and Linux, and for an invite, which can go to anybody."""
        steps = re.search(r"```\n(curl [^`]* > ~[^`]*)```", (PLUGIN / "README.md").read_text()).group(1).splitlines()
        address = "https://github.com/roy651/river-board/blob/main/docs/reference.md#on-windows"
        with mock.patch.object(board_updates.board_platform, "windows", return_value=True), mock.patch.dict(os.environ, {"HOME": "/home/avery"}):
            self.assertEqual(board_updates.install_lines("--agent bob"), steps)
            self.assertEqual(board_updates.update_lines(Path("/home/avery/.river-board/app"), "/work/my shop", "bob"), steps[:2] + ["cd '/work/my shop' && " + steps[2]])
            self.assertIn("Install it again: in Git Bash, as " + address + " says.", board_launcher.script_text(PLUGIN))
            compile(board_launcher.script_text(PLUGIN).split("\n", 1)[1], "river-board.cmd", "exec")
            said = io.StringIO()
            with mock.patch.dict(os.environ, {board_install.board_hooks.DRIVEN_VARIABLE: "/work"}), mock.patch.object(sys, "argv", ["install.sh", "--yes"]), mock.patch.object(sys, "stdout"), mock.patch.object(board_install.board_platform, "utf8_console"), \
                    mock.patch.object(sys, "stderr", said):
                self.assertEqual(board_install.main(), 1)
            self.assertIn("in a terminal of their own: in Git Bash, as " + address + " says.", said.getvalue())
        self.assertIn(address.split("/main/")[1], (PLUGIN / "INSTALL.md").read_text())
        users = {path.name for path in (PLUGIN / "skills" / "board").glob("*.py") if re.search(r"\bINSTALL_LINE\b", path.read_text(encoding="utf-8"))}
        self.assertEqual(users, {"board_updates.py", "board_join.py"})

    def test_not_as_the_system(self):
        with mock.patch.object(os, "geteuid", return_value=0), mock.patch.dict(os.environ, {"SUDO_USER": "dana"}), mock.patch.object(sys, "argv", ["install.sh", "--yes"]), \
                mock.patch.object(board_install, "install") as installed:
            self.assertEqual(board_install.main(), 1)
        installed.assert_not_called()

    def test_the_update_dot_gives_the_same_line(self):
        home = Path(tempfile.mkdtemp(prefix="board-home-")).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        project = home / "Dana's shop"
        for app in (home / ".river-board" / "app", home / "else where"):
            plugin = app / "plugins" / "river-board"
            for folder, content in ((plugin, {"version": "0.46.0"}), (app, {})):
                (folder / ".claude-plugin").mkdir(parents=True)
                (folder / ".claude-plugin" / ("plugin.json" if content else "marketplace.json")).write_text(json.dumps(content))
            (app / board_updates.INSTALL_RECORD).write_text(json.dumps({"source": board_updates.SOURCE, "commit": "", "files": {}}))
            with mock.patch.dict(os.environ, {"HOME": str(home), "RIVER_BOARD_AGENT": "bob", "RIVER_BOARD_HOME": str(home / "rb")}), \
                    mock.patch.object(board_server, "PLUGIN_ROOT", plugin), mock.patch.object(board_updates, "published_at"):
                _, clone = board_server.published_and_clone(project)
                self.assertEqual(board_updates.clone_of(plugin), (str(app), board_updates.RAW_HOST + "/roy651/river-board/HEAD/"))
            place = "" if app.name == "app" else " --app '" + str(app) + "'"
            self.assertEqual(clone["commands"], ["cd '" + str(home) + "/Dana'\"'\"'s shop' && " + board_updates.INSTALL_LINE + " -s -- --agent bob" + place])

    def test_the_copy_an_agent_runs(self):
        home = Path(tempfile.mkdtemp(prefix="board-home-")).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        script = Path("/x/my copy/plugins/river-board/skills/board/board_hooks.py")
        with mock.patch.dict(os.environ, {"HOME": str(home), "CODEX_HOME": str(home / "codex")}):
            self.assertIsNone(board_install.board_init.copy_in_use("bob"))
            for adapter, path in ((agent_bob, agent_bob.plugin_folder() / "hooks" / "hooks.json"), (agent_codex, agent_codex.hooks_path())):
                path.parent.mkdir(parents=True)
                config = agent_bob.hooks_config(script) if adapter is agent_bob else agent_codex.hooks_with_ours({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}, script)
                path.write_text(json.dumps(config))
                self.assertEqual(board_install.board_init.copy_in_use(adapter.NAME), Path("/x/my copy/plugins/river-board"))


if __name__ == "__main__":
    unittest.main()
