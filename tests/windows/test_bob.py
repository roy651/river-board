"""River Board with IBM Bob on a real Windows machine: the one line in Git Bash, the hooks as Bob starts them, a turn, the command
river-board, an update and the uninstall. GitHub's Windows machine runs it (.github/workflows/river-board-tests.yml). It is in a folder of its own,
since the ordinary run takes a file in which every test is skipped for a fault.

The home folder has a space, an apostrophe and letters outside the old code page in its name. Python is in it and there as `python` only, as
python.org installs it for one person: `python3` is at most the stand-in that opens the Microsoft Store. Bob is fake_bob.py behind a package and a bob.cmd as npm makes them. Standard
library only.

Run from the plugin folder:
  python -m unittest discover -s tests/windows
"""

import contextlib
import functools
import http.client
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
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


# What npm makes for Bob, word for word, and a program behind it that stands for his. It notes each environment it is started with. With no word
# behind it, it is the Bob a person signs in to: that one notes what window it has.
BOB = r"""@ECHO off
GOTO start
:find_dp0
SET dp0=%~dp0
EXIT /b
:start
SETLOCAL
CALL :find_dp0

IF EXIST "%dp0%\node.exe" (
  SET "_prog=%dp0%\node.exe"
) ELSE (
  SET "_prog=node"
  SET PATHEXT=%PATHEXT:;.JS;=;%
)

endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\node_modules\@ibm\bob\dist\bob.js" %*
"""
PROGRAM = """const [window, fake] = %s, given = process.argv.slice(2);
require("fs").appendFileSync(window + ".environment.txt", JSON.stringify(process.env) + "\\n");
process.exit(require("child_process").spawnSync("python", given.length ? [fake, ...given] : [window], {stdio: "inherit"}).status);
"""
WINDOW = """import json, os, sys
with open(os.path.join(os.environ["FAKE_BOB"], "window.json"), "w") as file:
    json.dump({"terminal": sys.stdin.isatty() and sys.stdout.isatty(), "folder": os.getcwd()}, file)
"""

# Started in a console window of its own: runs a command there, waits until its output holds a question, and types the answer on the keyboard.
TYPE = """import ctypes, json, subprocess, sys, time
from ctypes import wintypes
command, output, typed = json.loads(sys.argv[1])

class Key(ctypes.Structure):
    _fields_ = [("down", wintypes.BOOL), ("repeat", wintypes.WORD), ("key", wintypes.WORD), ("scan", wintypes.WORD), ("letter", wintypes.WCHAR), ("state", wintypes.DWORD)]

class Record(ctypes.Structure):
    _fields_ = [("kind", wintypes.WORD), ("key", Key)]

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.GetStdHandle.restype = wintypes.HANDLE
kernel.WriteConsoleInputW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Record), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
keyboard = kernel.GetStdHandle(wintypes.DWORD(-10))
with open(output, "wb") as screen:
    child = subprocess.Popen(command, stdout=screen, stderr=subprocess.STDOUT)
    while child.poll() is None and b"[Y/n]" not in open(output, "rb").read():
        time.sleep(0.1)
    time.sleep(0.5)
    for letter in typed:
        for down in (1, 0):
            record = Record(1, Key(down, 1, 13 if letter == "\\r" else ord(letter.upper()), 0, letter, 0))
            if not kernel.WriteConsoleInputW(keyboard, ctypes.byref(record), 1, ctypes.byref(wintypes.DWORD())):
                screen.write(b"could not type")
    code = child.wait()
with open(output + ".code", "w") as file:
    file.write(str(code))
"""


def git(folder, *arguments):
    return subprocess.run([*GIT, *arguments], cwd=folder, check=True, capture_output=True, encoding="utf-8").stdout.strip()


def git_bash():
    """The bash of Git for Windows: the one in system32 belongs to the Subsystem for Linux."""
    found = Path(shutil.which("git")).resolve()
    return next(folder / "bin" / "bash.exe" for folder in found.parents if (folder / "bin" / "bash.exe").is_file())


class Machine:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="board-windows-")).resolve()
        self.home, self.bin, self.bob, self.github = self.root / "Avery O'Brien שלום", self.root / "bin", self.root / "bob", self.root / "github"
        self.project = self.home / "work" / "Dana's shop"
        for folder in (self.project, self.bin, self.bob, self.home / "Temp"):
            folder.mkdir(parents=True)
        place = self.home / "AppData" / "Local" / "Programs" / "Python"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(place)], check=True)  # it has a python and no python3
        self.python = place / "Scripts" / "python.exe"
        (self.bin / "window.py").write_text(WINDOW)
        (self.bin / "bob.cmd").write_text(BOB)
        self.package = self.bin / "node_modules" / "@ibm" / "bob"
        (self.package / "dist").mkdir(parents=True)
        (self.package / "dist" / "bob.js").write_text(PROGRAM % json.dumps([str(self.bin / "window.py"), str(PLUGIN / "tests" / "fake_bob.py")]))
        self.version("2.2.0")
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

    def version(self, number):
        (self.package / "package.json").write_text(json.dumps({"name": "@ibm/bob", "version": number}))

    def bobs_starts(self):
        """The environment of each start of Bob, a line for each."""
        noted = self.bin / "window.py.environment.txt"
        return noted.read_text(encoding="utf-8").splitlines() if noted.is_file() else []

    def plan(self, *turns):
        (self.bob / "plan.json").write_text(json.dumps({"version": "2.2.0", "hooks": True, "turns": list(turns)}))

    def environment(self, python=True, **more):
        folders = [self.bin] + ([self.python.parent] if python else []) + [Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WindowsApps"]
        folders += [git_bash().parent.parent / "cmd"] + [Path(shutil.which(name)).parent for name in ("node", "cmd", "powershell")]   # Git for Windows puts only its folder cmd on PATH
        kept = {name: value for name, value in os.environ.items() if not name.upper().startswith(("RIVER_BOARD", "PYTHON", "BOB_")) and name.upper() not in ("PATH", "HOME")}
        return dict(dict(kept, PATH=os.pathsep.join(map(str, folders)), HOME=str(self.home), USERPROFILE=str(self.home), TEMP=str(self.home / "Temp"), TMP=str(self.home / "Temp"),
                    FAKE_BOB=str(self.bob), RIVER_BOARD_SOURCE=self.github.as_posix(), RIVER_BOARD_NO_BROWSER="1", RIVER_BOARD_DIGEST_CARD="off"), **more)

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

    def typed(self, line, answer):
        """Runs a line in Git Bash in a console window, and types the answer to its question. Gives (exit code, all it printed)."""
        output, script = self.root / "typed.txt", self.root / "type.py"
        output.with_name("typed.txt.code").unlink(missing_ok=True)
        script.write_text(TYPE, encoding="utf-8")
        window = subprocess.Popen([sys.executable, str(script), json.dumps([[str(git_bash()), "-c", line], str(output), answer])], cwd=self.project, env=self.environment(),
                                  creationflags=subprocess.CREATE_NEW_CONSOLE)
        try:
            window.wait(150)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(window.pid), "/T", "/F"], capture_output=True)
        code = output.with_name("typed.txt.code")
        return int(code.read_text()) if code.is_file() else "no end", output.read_text(encoding="utf-8", errors="replace") if output.is_file() else "no output"

    def told(self, command, shell):
        """Types a command that the board told somebody, in PowerShell or in Git Bash."""
        return self.start(["powershell", "-NoProfile", "-Command", command + "; exit $LASTEXITCODE"] if shell == "powershell" else [str(git_bash()), "-c", command])

    def call(self, method, path, body=None):
        server = json.loads((self.project / ".claude" / "board" / "server.json").read_text())
        connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=20)
        connection.request(method, path, body=body and json.dumps(body), 
                           headers={"Content-Type": "application/json", "X-Board-Token": server["token"], "Origin": "http://127.0.0.1:" + str(server["port"])})
        answer = connection.getresponse()
        raw = answer.read()
        connection.close()
        return json.loads(raw) if answer.getheader("Content-Type", "").startswith("application/json") else raw.decode("utf-8")

    def write(self, collection, data, **more):
        return self.call("POST", "/api/write", {"page": True, "writes": [dict(more, collection=collection, data=data)]})["results"][0]["id"]

    def ask(self, words):
        """A new card with that note on it, as the page writes it. Gives the card's id."""
        card = self.write("streams", {"title": "A card", "state": "idle", "owner": "bob"}, op="add")
        self.write("items", {"stream": card, "kind": "question", "askedBy": "you", "title": words, "reply": words, "status": "answered", "repliedAt": now()}, op="add")
        return card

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


class Files(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def until(true, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if true():
            return True
        time.sleep(0.1)
    return False


class Scanner(threading.Thread):
    """Stands for a virus scanner: it reads each board.html in River Board's folder, again and again, a second each time. While it does, Windows
    renames no folder above the file."""

    def __init__(self, machine):
        super().__init__(daemon=True)
        self.machine, self.over, self.read = machine, threading.Event(), 0

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.join()

    def run(self):
        while not self.over.is_set():
            held = []
            for path in (self.machine.home / ".river-board").glob("**/skills/board/board.html"):
                with contextlib.suppress(OSError):
                    held.append(open(path, "rb"))
            self.read += len(held)
            self.over.wait(1 if held else 0.02)
            for file in held:
                file.close()
            self.over.wait(0.2 if held else 0)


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
        told = re.search(r"\(run (.*) <command>\)", started["out"]).group(1)
        self.assertEqual(told, 'python "' + (self.machine.copy / "skills" / "board" / "board.py").as_posix() + '"')
        for shell in ("powershell", "bash"):
            code, said = self.machine.told(told + " status", shell)
            self.assertEqual(code, 0, said)
            self.assertIn("Board 'Dana's shop', session bob", said)
        card = self.machine.write("streams", {"title": "A card", "state": "idle", "owner": "bob"}, op="add")
        self.machine.write("talk", {"stream": card, "who": "claude", "kind": "update", "at": now(), "text": "Said."}, op="add")
        self.machine.hook("UserPromptSubmit", prompt="Go on, שלום")
        self.assertEqual(self.machine.hook("Stop", last_assistant_message="Done: שלום, “fine” 😀"), {"code": 0, "out": "", "err": ""})
        self.assertEqual(self.machine.hook("PostCompact", trigger="auto", compact_summary="s")["code"], 0)

    def test_a_note_starts_a_turn_and_the_answer_comes_on_the_card(self):
        self.machine.plan([{"say": "Three files, שלום."}])
        card = self.machine.ask("How many?")
        end, lines = time.monotonic() + 40, []
        while time.monotonic() < end and not lines:
            time.sleep(0.5)
            lines = [doc["data"]["text"] for doc in self.machine.call("GET", "/api/docs/talk")["docs"] if doc["data"]["stream"] == card and doc["data"]["who"] == "claude"]
        self.assertEqual(lines, ["Three files, שלום."], json.dumps(self.machine.call("GET", "/api/docs/items"), indent=1) + self.machine.kept())

    def test_a_command_with_the_projects_folder(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import board_platform, pathlib; print(board_platform.command_line(pathlib.Path(sys.argv[1], 'board.py'), '--project', pathlib.Path(sys.argv[2]), 'get', 'meta', 'board'))"
        done, told = self.machine.start([str(self.machine.python), "-X", "utf8", "-c", code, str(self.machine.copy / "skills" / "board"), str(self.machine.project)])
        self.assertEqual(done, 0, told)
        for shell in ("powershell", "bash"):
            done, said = self.machine.told(told.strip(), shell)
            self.assertEqual(done, 0, told + said)
            self.assertEqual(json.loads(said)["data"]["title"], "Dana's shop")

    def test_sign_in_opens_a_window_with_bob(self):
        self.assertEqual(self.machine.call("POST", "/api/sign-in", {"page": True, "agent": "bob"}), {"state": "opened"})
        window = self.machine.bob / "window.json"
        self.assertTrue(until(window.is_file, 20), self.machine.kept())
        time.sleep(0.5)
        self.assertEqual(json.loads(window.read_text()), {"terminal": True, "folder": str(self.machine.home)})

    def test_a_recipe_is_a_skill_and_goes_again(self):
        fields = {"title": "Pack the release notes", "description": "How they are packed, שלום.", "text": "One line each.", "tags": "release", "kind": "recipe", "skill": True}
        for scope, folder in (("me", self.machine.home), ("workspace", self.machine.project)):
            answer = self.machine.call("POST", "/api/knowledge", {"page": True, "action": "save", "fields": dict(fields, scope=scope, title=fields["title"] + " " + scope)})
            self.assertEqual(answer.get("problems"), [], answer)
            name = answer["entry"]["name"]
            files = [folder / place / "skills" / name / "SKILL.md" for place in (".claude", ".agents")]
            self.assertEqual([path.is_file() for path in files], [True, True], answer)
            self.assertIn("שלום", files[1].read_text(encoding="utf-8"))
            self.assertEqual(files[1].read_bytes().count(b"\r"), 0)
        code, said = self.machine.board("knowledge", "skills")
        self.assertIn("~/.agents/skills/pack-the-release-notes-me", said)
        code, said = self.machine.board("knowledge", "skills", "--remove")
        self.assertEqual((code, list(self.machine.home.glob(".a*/skills/*")), list(self.machine.project.glob(".a*/skills/*"))), (0, [], []), said)

    def test_show_in_explorer(self):
        (self.machine.project / "notes, first.txt").write_text("words")
        self.assertEqual(self.machine.call("POST", "/api/files/show", {"page": True, "path": "notes, first.txt"}), {"shown": True})
        address = self.machine.call("POST", "/api/files/open", {"page": True, "path": "notes, first.txt"})["address"]
        self.assertIn("Show in Explorer", self.machine.call("GET", address))

    def test_the_command_in_every_shell(self):
        path = self.machine.home / ".river-board" / "bin" / "river-board.cmd"
        for shell in (["cmd", "/c", str(path)], ["powershell", "-NoProfile", "-Command", "& \"" + str(path) + "\""], [str(git_bash()), "-c", "~/.river-board/bin/river-board.cmd"]):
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

    def test_the_three_lines_of_the_readme(self):
        """Each typed as it stands there, but that a server on this machine has the file. The last one asks, and the answer comes from the keyboard."""
        lines = re.search(r"```\n(curl [^`]* -o [^`]*)```", (PLUGIN / "README.md").read_text(encoding="utf-8")).group(1).splitlines()
        self.assertEqual(len(lines), 3)
        with contextlib.closing(http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Files, directory=str(PLUGIN)))) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            address = re.search(r"https://\S+/main/", lines[0]).group(0)
            code, said = self.machine.start([str(git_bash()), "-c", lines[0].replace(address, "http://127.0.0.1:" + str(server.server_address[1]) + "/")])
            server.shutdown()
        self.assertEqual((code, said), (0, ""))
        self.assertEqual((self.machine.home / "river-board-install.sh").read_bytes(), SCRIPT.read_bytes())
        code, said = self.machine.start([str(git_bash()), "-c", lines[1]])
        self.assertEqual((code, said.replace("\r\n", "\n")), (0, SCRIPT.read_text(encoding="utf-8")))
        for typed, wanted, words in (("n\r", 1, "Nothing was changed. Run the line again when you like."), ("\r", 0, 'The board "Dana\'s shop" is at http://')):
            code, said = self.machine.typed(lines[2] + " --no-open", typed)
            self.assertEqual((code, said.count("Go on? [Y/n]")), (wanted, 1), said)
            self.assertIn(words, said)
            self.assertEqual(self.machine.plugin.exists(), wanted == 0)
        self.assertEqual(self.machine.start([str(git_bash()), "-c", "sh ~/river-board-install.sh --uninstall --yes"])[0], 0)
        self.assertEqual((self.left(), self.machine.bobs_starts()), ([], []))

    def test_the_line_run_from_a_file_starts_no_bob(self):
        """A Bob that starts may update itself."""
        shutil.copy(SCRIPT, self.machine.home / "river-board-install.sh")
        run = [str(git_bash()), "-c", 'sh ~/river-board-install.sh --agent bob "$@"', "sh"]
        for options in (["--dry-run"], ["--yes", "--no-open"], ["--yes", "--no-open"]):
            code, said = self.machine.start(run + options)
            self.assertEqual(code, 0, said)
            self.assertIn("Found: IBM Bob 2.2.0 and Python", said)
        self.assertIn("<!doctype html>", self.machine.call("GET", "/"))
        time.sleep(5)   # the board's server looks which agents are there
        self.assertEqual(self.machine.call("GET", "/api/ping")["version"], json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"])
        self.machine.version("1.9.3")
        code, said = self.machine.start(run + ["--yes", "--no-open"])
        self.assertEqual((code, said.strip().splitlines()[-1]), (1, "IBM Bob 1.9.3 is older than 2.0, which River Board needs. Update it the way your company or "
                         "IBM's page (https://bob.ibm.com/download) says. Then run the line again."), said)
        self.assertEqual(self.machine.line("--uninstall", "--yes")[0], 0)
        self.assertEqual(self.machine.bobs_starts(), [])

    def test_a_scanner_holds_a_file_for_a_moment(self):
        with Scanner(self.machine) as scanner:
            for version, options in (("9.0.0", ["--yes", "--no-open"]), ("9.0.1", ["--yes", "--no-open"]), ("9.0.2", ["--uninstall", "--yes"])):
                with self.subTest(" ".join(options)):
                    code, said = self.machine.line(*options)
                    self.assertEqual(code, 0, said)
                    self.machine.publish(version)
        self.assertGreater(scanner.read, 2)
        self.assertEqual(self.left(), [])

    def test_a_file_that_stays_open_is_named(self):
        self.assertEqual(self.machine.line("--yes", "--no-open")[0], 0)
        self.machine.publish("9.0.0")
        said_so = "It stopped, since another program has ~/.river-board/app/plugins/river-board/skills/board/board.html open. Close that program, or wait a minute. Then run the line again."
        with open(self.machine.copy / "skills" / "board" / "board.html", "rb"):
            for options in (["--yes", "--no-open"], ["--uninstall", "--yes"]):
                code, said = self.machine.line(*options)
                self.assertEqual((code, said.strip().splitlines()[-1]), (1, said_so), said)
                self.assertTrue((self.machine.copy / "skills" / "board" / "board.py").is_file())
        with subprocess.Popen([str(self.machine.python), "-c", "input()"], cwd=self.machine.copy, stdin=subprocess.PIPE) as terminal:   # somebody stands in the folder
            time.sleep(1)
            code, said = self.machine.line("--uninstall", "--yes")
            self.assertIn("another program has ~/.river-board/app/plugins/river-board open.", said)
            terminal.communicate(b"\n")
        code, said = self.machine.line("--uninstall", "--yes")
        self.assertEqual((code, self.left(), self.machine.plugin.exists()), (0, [], False), said)

    def test_what_a_stopped_uninstall_left_goes(self):
        self.assertEqual(self.machine.line("--yes", "--no-open")[0], 0)
        self.assertEqual(self.machine.start(["cmd", "/c", str(self.machine.home / ".river-board" / "bin" / "river-board.cmd")])[0], 0)  # its server holds two files
        self.assertEqual(self.machine.line("--uninstall", "--yes")[0], 0)
        self.assertEqual(self.left(), [])
        old = self.machine.home / ".river-board" / ".river-board-old-999999"
        (old / "plugins").mkdir(parents=True)
        (old.parent / "boards").mkdir()
        code, said = self.machine.line("--uninstall", "--yes")
        self.assertIn("It takes out what an earlier try left in ~/.river-board.", said)
        self.assertEqual((code, self.left()), (0, []), said)

    def test_the_invite_link_comes_in_the_environment_and_goes_no_further(self):
        """As install.sh hands it over in Git Bash. No team server answers there."""
        command = [str(self.machine.python), "-B", str(PLUGIN / "skills" / "board" / "board_install.py"), "--terminal", "--join", "--no-open"]
        invite = "Invite-that-nobody-reads"
        code, said = self.machine.start(command, "\r\n", RIVER_BOARD_LINK="http://127.0.0.1:9/join/" + invite)
        self.assertIn("on the team server http://127.0.0.1:9.", said)
        self.assertIn("The board did not join the team: ", said.splitlines()[-1])
        self.assertTrue((self.machine.project / ".claude" / "board.json").is_file())
        self.assertEqual(self.machine.bobs_starts(), [])
        self.machine.plan([{"say": "Hello."}])   # Bob gets the environment of the board's server, and that one the installer's
        self.machine.ask("Hello?")
        self.assertTrue(until(self.machine.bobs_starts, 40), self.machine.kept())
        environment = "".join(self.machine.bobs_starts())
        self.assertIn("FAKE_BOB", environment)
        self.assertNotIn("RIVER_BOARD_LINK", environment)
        self.assertNotIn(invite, environment + said)

    def test_a_python_too_old_does_not_hide_the_newer_one(self):
        first = self.machine.root / "first"
        first.mkdir()
        path = str(first) + os.pathsep + self.machine.environment(python=False)["PATH"]
        (first / "python").write_bytes(('#!/bin/sh\nif [ "$1" = --version ]; then echo "Python 3.8.10"; exit; fi\ncase "$*" in *executable*) printf %s "$0" ;; esac\ncase "$*" in *version_info*) exit 1 ;; esac\n').encode("utf-8"))
        code, said = self.machine.line("--dry-run", PATH=path)
        self.assertEqual(code, 1)
        self.assertIn("River Board needs Python 3.9 or later, and python3 here is Python 3.8.10.", said)
        (first / "py").write_bytes(("#!/bin/sh\nexec \"" + self.machine.python.as_posix() + "\" \"$@\"\n").encode("utf-8"))
        code, said = self.machine.line("--dry-run", PATH=path)
        self.assertEqual(code, 0, said)
        self.assertIn("Nothing was changed: this was a dry run.", said)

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
        shutil.copy(SCRIPT, self.machine.home / "river-board-install.sh")
        line = "sh ~/river-board-install.sh --dry-run --agent bob"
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
