"""River Board with IBM Bob on a real Windows machine: the one line in Git Bash, the hooks as Bob starts them, a turn, the command
river-board, an update and the uninstall. GitHub's Windows machine runs it (.github/workflows/river-board-tests.yml). It is in a folder of its own,
since the ordinary run takes a file in which every test is skipped for a fault.

The home folder has a space and letters outside the old code page in its name. Python is there as `python` only, as python.org installs
it: `python3` is at most the stand-in that opens the Microsoft Store. Bob is fake_bob.py behind a bob.cmd like the one npm makes. Standard
library only.

Run from the plugin folder:
  python -m unittest discover -s tests/windows
"""

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPT = PLUGIN / "install.sh"
WINDOWS = os.name == "nt"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
# What Bob's own hook runner does (Bob 2.2.0): Node's exec, which starts cmd, with the event as UTF-8 on the standard input.
AS_BOB = """const {exec} = require("child_process");
const [command, folder, given] = JSON.parse(require("fs").readFileSync(0, "utf8"));
const child = exec(command, {cwd: folder, timeout: 10000, windowsHide: true}, (error, out, err) =>
  process.stdout.write(JSON.stringify({code: error ? error.code : 0, out, err})));
child.stdin.end(given);"""


def git(folder, *arguments):
    return subprocess.run([*GIT, *arguments], cwd=folder, check=True, capture_output=True, encoding="utf-8").stdout.strip()


def git_bash():
    """The bash of Git for Windows: the one in system32 belongs to the Subsystem for Linux."""
    found = Path(shutil.which("git")).resolve()
    return next(folder / "bin" / "bash.exe" for folder in found.parents if (folder / "bin" / "bash.exe").is_file())


class Machine:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="board-windows-")).resolve()
        self.home, self.bin, self.bob, self.github = self.root / "Avery שלום Smith", self.root / "bin", self.root / "bob", self.root / "github"
        self.project = self.home / "work" / "Dana's shop"
        for folder in (self.project, self.bin, self.bob, self.home / "Temp"):
            folder.mkdir(parents=True)
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(self.root / "python")], check=True)  # it has a python and no python3
        self.python = self.root / "python" / "Scripts" / "python.exe"
        (self.bin / "bob.cmd").write_bytes(('@ECHO off\r\n"' + str(self.python) + '" "' + str(PLUGIN / "tests" / "fake_bob.py") + '" %*\r\n').encode("ascii"))
        self.plan([])
        self.app = self.home / ".river-board" / "app"
        self.copy = self.app / "plugins" / "river-board"
        self.plugin = self.home / ".bob" / "plugins" / "river-board"
        shutil.copytree(PLUGIN, self.github, ignore=shutil.ignore_patterns(".git", "media", "tests", "__pycache__"))
        git(self.github, "init", "-q", "-b", "main")
        self.publish()

    def publish(self, version=None):
        if version:
            manifest = self.github / ".claude-plugin" / "plugin.json"
            manifest.write_text(json.dumps(dict(json.loads(manifest.read_text(encoding="utf-8")), version=version)), encoding="utf-8")
        git(self.github, "add", "-A")
        git(self.github, "commit", "-q", "-m", "a version")

    def plan(self, *turns):
        (self.bob / "plan.json").write_text(json.dumps({"version": "2.2.0", "hooks": True, "turns": list(turns)}))

    def environment(self, python=True):
        folders = [self.bin] + ([self.python.parent] if python else []) + [Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WindowsApps"]
        folders += [Path(shutil.which(name)).parent for name in ("git", "node", "cmd", "powershell")]
        kept = {name: value for name, value in os.environ.items() if not name.upper().startswith(("RIVER_BOARD", "PYTHON", "BOB_")) and name.upper() not in ("PATH", "HOME")}
        return dict(kept, PATH=os.pathsep.join(map(str, folders)), HOME=str(self.home), USERPROFILE=str(self.home), TEMP=str(self.home / "Temp"), TMP=str(self.home / "Temp"),
                    FAKE_BOB=str(self.bob), RIVER_BOARD_SOURCE=self.github.as_posix(), RIVER_BOARD_NO_BROWSER="1", RIVER_BOARD_DIGEST_CARD="off")

    def start(self, command, given="", **more):
        done = subprocess.run(command, input=given, cwd=self.project, env=self.environment(**more), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace", timeout=180)
        return done.returncode, done.stdout

    def line(self, *options, **more):
        """The one line, in Git Bash without a terminal. Gives (exit code, all it printed)."""
        return self.start([str(git_bash()), "-c", 'sh -s -- "$@"', "sh", *options], SCRIPT.read_text(encoding="utf-8"), **more)

    def board(self, *words):
        return self.start([str(self.python), str(self.copy / "skills" / "board" / "board.py"), "--project", str(self.project), *words])

    def hook(self, event, **given):
        """Runs the plugin's hook for the event as Bob does. Gives {code, out, err}."""
        command = json.loads((self.plugin / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"][event][0]["hooks"][0]["command"]
        payload = json.dumps(dict(given, session_id="0123456789abcdef0123456789abcdef", cwd=str(self.project), hook_event_name=event), ensure_ascii=False)
        return json.loads(self.start(["node", "-e", AS_BOB], json.dumps([command, str(self.project), payload]))[1])

    def call(self, method, path, body=None):
        server = json.loads((self.project / ".claude" / "board" / "server.json").read_text())
        connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=20)
        connection.request(method, path, body=body and json.dumps(body), headers={"Content-Type": "application/json", "X-Board-Token": server["token"]})
        answer = connection.getresponse()
        raw = answer.read()
        connection.close()
        return json.loads(raw) if answer.getheader("Content-Type", "").startswith("application/json") else raw.decode("utf-8")

    def write(self, collection, data, **more):
        return self.call("POST", "/api/write", {"page": True, "writes": [dict(more, collection=collection, data=data)]})["results"][0]["id"]

    def kept(self):
        """What tells why a turn did not go as it should."""
        board = self.project / ".claude" / "board"
        places = (self.bob / "log.jsonl", board / "server.log", board / "drive.json", board / "update.log", board / "update.json")
        return "".join("\n--- " + place.name + "\n" + place.read_text(encoding="utf-8", errors="replace")[-3000:] for place in places if place.is_file())

    def close(self):
        for kept in (self.project / ".claude" / "board" / "server.json", self.home / ".river-board" / "start.json"):
            if kept.is_file():
                subprocess.run(["taskkill", "/PID", str(json.loads(kept.read_text())["pid"]), "/T", "/F"], capture_output=True)
        shutil.rmtree(self.root, ignore_errors=True)


def now():
    """As the page writes it. The board leaves out what came before its server started, so the milliseconds count."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@unittest.skipUnless(WINDOWS, "a Windows machine")
class InstalledTest(unittest.TestCase):
    """What works once the one line ran."""

    @classmethod
    def setUpClass(cls):
        cls.machine = Machine()
        cls.addClassCleanup(cls.machine.close)
        cls.code, cls.said = cls.machine.line("--yes", "--agent", "bob", "--no-open")

    def setUp(self):
        self.assertEqual(self.code, 0, self.said)

    def test_the_line_opens_a_board(self):
        self.assertIn("River Board " + json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"], self.said)
        self.assertIn("Go on there: write your first card. Bob answers on it.", self.said)
        self.assertNotIn("Traceback", self.said)
        self.assertIn("<!doctype html>", self.machine.call("GET", "/"))
        code, said = self.machine.board("doctor", "--agent", "bob")
        self.assertRegex(said, r"ok +hooks installed")
        self.assertRegex(said, r"ok +board server")

    def test_the_hooks_as_bob_starts_them(self):
        started = self.machine.hook("SessionStart", source="startup")
        self.assertEqual((started["code"], started["err"]), (0, ""), started)
        self.assertIn("this folder works on a board as session bob", started["out"])
        self.assertIn("(run python '" + (self.machine.copy / "skills" / "board" / "board.py").as_posix() + "' <command>)", started["out"])
        card = self.machine.write("streams", {"title": "A card", "state": "idle", "owner": "bob"}, op="add")
        self.machine.write("talk", {"stream": card, "who": "claude", "kind": "update", "at": now(), "text": "Said."}, op="add")
        self.machine.hook("UserPromptSubmit", prompt="Go on, שלום")
        self.assertEqual(self.machine.hook("Stop", last_assistant_message="Done: שלום, “fine” 😀"), {"code": 0, "out": "", "err": ""})
        self.assertEqual(self.machine.hook("PostCompact", trigger="auto", compact_summary="s")["code"], 0)

    def test_a_note_starts_a_turn_and_the_answer_comes_on_the_card(self):
        self.machine.plan([{"say": "Three files, שלום."}])
        card = self.machine.write("streams", {"title": "How many", "state": "idle", "owner": "bob"}, op="add")
        self.machine.write("items", {"stream": card, "kind": "question", "askedBy": "you", "title": "How many?", "reply": "How many?", "status": "answered", "repliedAt": now()}, op="add")
        end, lines = time.monotonic() + 40, []
        while time.monotonic() < end and not lines:
            time.sleep(0.5)
            lines = [doc["data"]["text"] for doc in self.machine.call("GET", "/api/docs/talk")["docs"] if doc["data"]["stream"] == card and doc["data"]["who"] == "claude"]
        self.assertEqual(lines, ["Three files, שלום."], json.dumps(self.machine.call("GET", "/api/docs/items"), indent=1) + self.machine.kept())

    def test_the_command_in_every_shell(self):
        path = self.machine.home / ".river-board" / "bin" / "river-board.cmd"
        for shell in (["cmd", "/c", str(path)], ["powershell", "-NoProfile", "-Command", "& '" + str(path) + "'"], [str(git_bash()), "-c", "~/.river-board/bin/river-board.cmd"]):
            with self.subTest(shell[0]):
                code, said = self.machine.start(shell)
                self.assertEqual(code, 0, said)
                log = self.machine.home / ".river-board" / "start.log"
                self.assertRegex(said, r"http://127\.0\.0\.1:\d+/\?key=", log.read_text(encoding="utf-8") if log.is_file() else "no log")
        self.assertEqual(json.loads(self.machine.start(["cmd", "/c", str(path), "get", "meta", "board"])[1])["data"]["title"], "Dana's shop")
        self.assertEqual(self.machine.start(["cmd", "/c", str(path), "get", "meta"])[0], 2)


@unittest.skipUnless(WINDOWS, "a Windows machine")
class LineTest(unittest.TestCase):
    def setUp(self):
        self.machine = Machine()
        self.addCleanup(self.machine.close)

    def left(self):
        folder = self.machine.home / ".river-board"
        return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []

    def test_an_update_while_the_board_runs_and_the_uninstall(self):
        self.assertEqual(self.machine.line("--yes", "--no-open")[0], 0)
        self.machine.publish("9.0.0")
        code, said = self.machine.line("--yes", "--no-open")
        self.assertEqual((code, self.machine.call("GET", "/api/ping")["version"]), (0, "9.0.0"), said)
        self.assertEqual([name for name in self.left() if name.startswith(".")], [], "an update left a folder")
        # What Update now on the page starts, from a server whose PATH has git and no sh.
        self.machine.publish("9.0.1")
        (self.machine.project / ".claude" / "board" / "update.log").touch()
        script = self.machine.copy / "skills" / "board" / "board_update_now.py"
        code, said = self.machine.start([str(self.machine.python), str(script), "--project", str(self.machine.project), "--how", "app", "--version", "9.0.1", "--agent", "bob"])
        self.assertEqual((code, self.machine.call("GET", "/api/ping")["version"]), (0, "9.0.1"), said + self.machine.kept())
        code, said = self.machine.line("--uninstall", "--yes")
        self.assertEqual(code, 0, said)
        self.assertIn("a plugin for IBM Bob", said)
        self.assertEqual((self.left(), self.machine.plugin.exists()), ([], False), said)
        self.assertTrue((self.machine.project / ".claude" / "board.json").is_file())

    def test_the_question(self):
        """install.sh gives the terminal as the standard input. Here a pipe stands for the terminal, as it
        does in Git Bash's own window."""
        command = [str(self.machine.python), "-B", str(PLUGIN / "skills" / "board" / "board_install.py"), "--terminal", "--no-open"]
        for typed in ("n\r\n", ""):
            code, said = self.machine.start(command, typed)
            self.assertEqual((code, self.left()), (1, []), said)
            self.assertIn("Go on? [Y/n]", said)
            self.assertIn("Nothing was changed. Run the line again when you like.", said)
        code, said = self.machine.start(command, "\r\n")
        self.assertEqual(code, 0, said)
        self.assertIn('The board "Dana\'s shop" is at http://', said)

    def test_from_powershell_as_the_page_for_agents_says(self):
        """Bob's own shell is PowerShell. A file stands for the download."""
        line = "cat " + SCRIPT.as_posix() + " | sh -s -- --dry-run --agent bob"
        code, said = self.machine.start(["powershell", "-NoProfile", "-Command", "& '" + str(git_bash()) + "' -c '" + line + "'"])
        self.assertEqual(code, 0, said)
        self.assertIn('It makes a board for this folder, "Dana\'s shop"', said)
        self.assertEqual(self.left(), [])

    def test_what_is_missing_is_one_sentence(self):
        code, said = self.machine.line("--no-open")
        self.assertEqual(code, 1)
        self.assertIn("there is no terminal here to ask you", said)
        code, said = self.machine.line("--yes", python=False)
        self.assertEqual(code, 1)
        self.assertEqual(said.strip(), "River Board needs python3, and it is not on this machine. Install it from https://www.python.org/downloads "
                         '(tick "Add python.exe to PATH" there, and open a new Git Bash after it), then run this line again.')
        self.assertEqual(self.left(), [])


if __name__ == "__main__":
    unittest.main()
