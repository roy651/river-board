"""The sandbox a scenario runs in: real Claude Code conversations on this checkout's river-board, on scratch boards.

A scenario starts conversations with `start`, types to them with `say`, runs board.py as one of them with `cli`, and
records what it checked with `check`. Everything lives under one scratch folder: the boards, their registry
(RIVER_BOARD_HOME) and the project folders. The person's own boards, settings and installed plugins are not used:

- each conversation runs `claude --setting-sources project,local --plugin-dir <this checkout's plugin>`, so the
  river-board installed from the marketplace (enabled in ~/.claude/settings.json) is not loaded;
- RIVER_BOARD_NO_BROWSER keeps `board.py start` from opening the scratch boards in the person's browser;
- with `hint` on, the system prompt names this checkout's SKILL.md, topics.md and board.py by their full path, and
  every scenario checks that each board.py command the conversations ran used this checkout's copy.

Each conversation runs in a detached `screen` session (the terminal multiplexer that ships with macOS), so it keeps
its background waiter between turns as a person's conversation does. `cleanup` ends the conversations, the scratch
boards' servers and waiters, deletes the scratch folder and the conversations' transcripts under ~/.claude/projects.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SKILL_FOLDER = PLUGIN / "skills" / "board"
BOARD_PY = SKILL_FOLDER / "board.py"
PAGE_CHECK = Path(__file__).resolve().parent / "page_check.js"
TRANSCRIPTS = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"

# The tools a scenario conversation may use without asking. A permission prompt stops the scenario (see wait_idle).
ALLOWED_TOOLS = ["Bash(python3:*)", "Bash(cd:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(echo:*)",
                 "Bash(date:*)", "Bash(grep:*)", "Bash(mkdir:*)", "Read", "Glob", "Grep", "Write", "Edit", "Skill"]

HINT = ("River-board under test: this conversation tests the river-board plugin in {plugin}. Its board skill is "
        "{skill}/SKILL.md, with topics.md beside it, and its script is {skill}/board.py. When the board skill applies, "
        "read and run only these files. Ignore any other river-board copy on this machine, for example under "
        "~/.claude/plugins/cache.")

BUSY_MARK = "esc to interrupt"     # Claude Code's status line while a turn runs
PERMISSION_MARKS = ["Do you want to proceed?", "Do you want to make this edit", "Do you want to create"]
# Claude Code asks this at /exit while a background shell (the waiter) runs: 1. Exit and stop tasks (the default),
# 2. Move to background and exit, 3. Stay.
EXIT_DIALOG_MARK = "Background work is running"
TRUST_MARK = "Yes, I trust this folder"   # Claude Code's first-visit dialog; its default answer is "No, exit"


class Failed(Exception):
    """A step the rest of the scenario depends on did not happen."""


def pause(seconds):
    time.sleep(seconds)


class Conversation:
    def __init__(self, label, folder, sid, screen_name):
        self.label, self.folder, self.sid, self.screen = label, folder, sid, screen_name


class Box:
    def __init__(self, scenario, model="sonnet", hint=True, keep=False, log=print):
        self.scenario, self.model, self.hint, self.keep, self.log = scenario, model, hint, keep, log
        self.root = Path(tempfile.mkdtemp(prefix="rb-scenario-")).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.conversations = {}
        self.results = []   # (check name, "PASS" | "FAIL" | "SKIP", detail)
        self.stopped = False  # set by cleanup: the scenario's next step ends it

    # Folders and board.py

    def folder(self, name):
        path = self.root / name
        path.mkdir(exist_ok=True)
        return path

    def environment(self, sid=None):
        """The runner's environment without the variables of a Claude Code session it may run in (CLAUDECODE,
        CLAUDE_CODE_SESSION_ID, the IDE and messaging ports, ...): a scenario conversation is no child of that session.
        The sign-in variables stay. RIVER_BOARD_NO_METERS keeps the SessionStart hook off the person's status line."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("RIVER_BOARD_") and not self.session_variable(k)}
        env.update(RIVER_BOARD_HOME=str(self.home), RIVER_BOARD_NO_BROWSER="1", RIVER_BOARD_NO_METERS="1", RIVER_BOARD_RUN_AGENTS="off")
        if sid:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        return env

    @staticmethod
    def session_variable(name):
        if name in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN") or name.startswith(("CLAUDE_CODE_USE_", "CLAUDE_CODE_SKIP_", "CLAUDE_CODE_CLIENT_")):
            return False
        return name == "CLAUDECODE" or name.startswith("CLAUDE_")

    def cli(self, folder, *args, as_label=None, timeout=60):
        """board.py run in `folder`, as the conversation `as_label` when given (its id in CLAUDE_CODE_SESSION_ID, as
        Claude Code gives it to the conversation's shell commands)."""
        sid = self.conversations[as_label].sid if as_label else None
        return subprocess.run([sys.executable, str(BOARD_PY), *args], cwd=folder, env=self.environment(sid),
                              capture_output=True, text=True, timeout=timeout)

    def open_board(self, folder):
        """A board in `folder` opened as the skill's "Open a board" steps 4 and 6 do, by no conversation: the pointer,
        then board.py start."""
        (folder / ".claude").mkdir(exist_ok=True)
        (folder / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": folder.name, "session": folder.name}))
        return self.cli(folder, "start")

    def server(self, folder):
        return json.loads((folder / ".claude" / "board" / "server.json").read_text())

    def api(self, folder, method, path, body=None):
        """A request to a scratch board's server with its token, as the page sends it."""
        server = self.server(folder)
        request = urllib.request.Request("http://127.0.0.1:" + str(server["port"]) + path, method=method,
                                         data=json.dumps(body).encode() if body is not None else None,
                                         headers={"X-Board-Token": server["token"], "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            return json.loads(answer.read() or b"null")

    def session_record(self, folder):
        path = folder / ".claude" / "board" / "sessions.json"
        return json.loads(path.read_text()) if path.exists() else {}

    # Conversations

    def start(self, label, folder):
        if self.stopped:
            raise Failed("stopped")
        sid = str(uuid.uuid4())
        screen_name = "rbsc-" + self.root.name.split("-")[-1] + "-" + label
        command = ["claude", "--setting-sources", "project,local", "--plugin-dir", str(PLUGIN), "--model", self.model,
                   "--session-id", sid, "--allowedTools", *ALLOWED_TOOLS]
        if self.hint:
            command += ["--append-system-prompt", HINT.format(plugin=PLUGIN, skill=SKILL_FOLDER)]
        subprocess.run(["screen", "-U", "-dmS", screen_name, *command], cwd=folder, env=self.environment(), check=True)
        conversation = Conversation(label, folder, sid, screen_name)
        self.conversations[label] = conversation
        self.log("  started " + label + " in " + folder.name + ": screen -r " + screen_name + " (conversation " + sid + ")")
        deadline = time.time() + 60
        while time.time() < deadline:
            pause(2)
            text = self.screen_text(label)
            if TRUST_MARK in text:
                self.keys(label, "\x1b[B")   # down to "Yes, I trust this folder"
                pause(0.5)
                self.keys(label, "\r")
                continue
            if "Claude Code" in text and not self.busy(text):
                pause(2)
                return conversation
        raise Failed(label + " did not show its prompt within 60 s:\n" + self.screen_text(label, history=True)[-2000:])

    def screen_text(self, label, history=False):
        if self.stopped:
            raise Failed("stopped")
        target = self.root / ("screen-" + label + ".txt")
        args = ["screen", "-S", self.conversations[label].screen, "-p", "0", "-X", "hardcopy"] + (["-h"] if history else []) + [str(target)]
        subprocess.run(args, capture_output=True)
        pause(0.3)
        return target.read_text(errors="replace") if target.exists() else ""

    @staticmethod
    def busy(text):
        """Claude Code's busy mark, also when the 80-column screen wrapped it."""
        return BUSY_MARK in " ".join(text.split())

    def keys(self, label, text):
        if self.stopped:
            raise Failed("stopped")
        subprocess.run(["screen", "-S", self.conversations[label].screen, "-p", "0", "-X", "stuff", text], check=True)

    def say(self, label, text, wait=420):
        """Types `text` into the conversation and waits until its turn ends."""
        self.log("  " + label + " <- " + text)
        self.keys(label, text)
        pause(0.7)
        typed = " ".join(text.split())[:25]
        if typed not in " ".join(self.screen_text(label).split()):
            raise Failed(label + ": the text did not arrive in the input box as typed: " + typed)
        self.keys(label, "\r")
        self.wait_idle(label, wait)

    def wait_idle(self, label, wait=420, first_pause=4):
        """Waits until the conversation's turn has ended: no busy mark on two looks in a row. A permission prompt
        ends the scenario, since nobody is there to answer it."""
        deadline, quiet = time.time() + wait, 0
        pause(first_pause)
        while time.time() < deadline:
            text = self.screen_text(label)
            if any(mark in text for mark in PERMISSION_MARKS):
                raise Failed(label + " asks for a permission the scenario does not give:\n" + text[-1500:])
            quiet = 0 if self.busy(text) else quiet + 1
            if quiet >= 2:
                return
            pause(3)
        raise Failed(label + " was still working after " + str(wait) + " s:\n" + self.screen_text(label)[-1500:])

    def wait_busy(self, label, wait=120):
        """Waits until the conversation starts a turn by itself (its waiter woke it). False when it did not."""
        deadline = time.time() + wait
        while time.time() < deadline:
            if self.busy(self.screen_text(label)):
                return True
            pause(2)
        return False

    def end(self, label):
        """Ends the conversation as a person does, with /exit, and waits for its screen session to close."""
        self.log("  " + label + " <- /exit")
        self.keys(label, "/exit")
        pause(0.7)
        self.keys(label, "\r")
        deadline, answered = time.time() + 30, False
        while time.time() < deadline and self.screen_alive(label):
            if not answered and EXIT_DIALOG_MARK in self.screen_text(label):
                self.keys(label, "\r")   # its default, "1. Exit and stop tasks": the waiter ends with the conversation
                answered = True
            pause(1)
        if self.screen_alive(label):
            raise Failed(label + " did not end within 30 s of /exit:\n" + self.screen_text(label)[-1500:])

    def screen_alive(self, label):
        listed = subprocess.run(["screen", "-ls"], capture_output=True, text=True).stdout
        return "." + self.conversations[label].screen + "\t" in listed or "." + self.conversations[label].screen + " " in listed

    # Transcripts

    def transcript(self, label):
        found = list(TRANSCRIPTS.glob("*/" + self.conversations[label].sid + ".jsonl"))
        return found[0] if found else None

    def board_commands(self, label):
        """The Bash commands of the conversation that name a board.py."""
        path = self.transcript(label)
        commands = []
        for line in (path.read_text(errors="replace").splitlines() if path else []):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            content = (entry.get("message") or {}).get("content")
            for part in content if isinstance(content, list) else []:
                if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") == "Bash":
                    command = str((part.get("input") or {}).get("command", ""))
                    if "board.py" in command:
                        commands.append(command)
        return commands

    def check_own_copy(self, label):
        """Every board.py command the conversation ran is this checkout's: the command names this checkout's skill
        folder and no other skills/board folder. A command that reaches board.py through a variable or a cd names the
        folder where the variable is set or the cd is, in the same command, as the skill tells Claude to run it."""
        commands = self.board_commands(label)
        own = str(SKILL_FOLDER)
        others = [c for c in commands if own not in c or any(folder != own for folder in re.findall(r"[^\s\"'=]*/skills/board(?=/|\b)", c))]
        self.check(label + " ran only this checkout's board.py", bool(commands) and not others,
                   (str(len(commands)) + " board.py commands" if not others else "other copies: " + " | ".join(others[:3])))

    def check_server_code(self, folder):
        """The board's server runs this checkout's code: its ping names the board.py beside its page."""
        board = self.api(folder, "GET", "/api/ping").get("board")
        self.check("the server of " + folder.name + " runs this checkout's code", board == str(BOARD_PY), str(board))

    # Results

    def check(self, name, ok, detail=""):
        verdict = "PASS" if ok else "FAIL"
        self.results.append((name, verdict, detail))
        self.log("  " + verdict + " " + name + (": " + detail if detail else ""))
        return ok

    def skip(self, name, reason):
        self.results.append((name, "SKIP", reason))
        self.log("  SKIP " + name + ": " + reason)

    def require(self, name, ok, detail=""):
        if not self.check(name, ok, detail):
            raise Failed(name)

    # The page (optional: Node with Playwright)

    def page_check(self, folder, session, wait_seconds):
        """What a page opened on the board shows for `session` after `wait_seconds`: whether it marks the session
        not listening, and its tooltip. None when Node or Playwright is missing."""
        node = shutil.which("node")
        if not node:
            return None
        address = subprocess.run([sys.executable, str(BOARD_PY), "--project", str(folder), "start", "--link"], capture_output=True, text=True, timeout=60).stdout.strip()
        result = subprocess.run([node, str(PAGE_CHECK), address, session, str(wait_seconds)],
                                capture_output=True, text=True, timeout=wait_seconds + 90, env=os.environ.copy())
        if result.returncode == 3:
            return None   # Playwright not found
        if result.returncode != 0:
            raise Failed("the page check failed: " + result.stderr[-1500:])
        return json.loads(result.stdout.strip().splitlines()[-1])

    # Cleanup

    def cleanup(self):
        """Safe to call twice, and from another thread than the scenario's (run.py calls it on Ctrl-C)."""
        self.stopped = True
        for conversation in list(self.conversations.values()):
            subprocess.run(["screen", "-S", conversation.screen, "-X", "quit"], capture_output=True)
        pause(1)
        for pid in self.own_processes():
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        if self.keep:
            self.log("  kept " + str(self.root))
            return
        for conversation in list(self.conversations.values()):
            path = self.transcript(conversation.label)
            if path:
                shutil.rmtree(path.with_suffix(""), ignore_errors=True)   # the conversation's subagent and tool files
                path.unlink(missing_ok=True)
        prefix = re.sub(r"[^A-Za-z0-9]", "-", str(self.root))
        for folder in TRANSCRIPTS.glob(prefix + "*"):
            shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)

    def own_processes(self):
        """This scenario's board servers and waiters: processes running this checkout's skill scripts whose working
        folder is inside the scratch folder. No other process is touched."""
        listing = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True, text=True).stdout
        commands = dict(line.strip().partition(" ")[::2] for line in listing.splitlines())
        pids = []
        for server_file in self.root.glob("*/.claude/board/server.json"):
            try:
                pid = str(json.loads(server_file.read_text()).get("pid", ""))
            except (OSError, ValueError):
                continue   # removed by a cleanup running at the same time
            if "board_server" in commands.get(pid, "") and str(self.root) in commands.get(pid, ""):
                pids.append(int(pid))
        for line in listing.splitlines():
            pid, _, command = line.strip().partition(" ")
            if str(SKILL_FOLDER) not in command or not pid.isdigit() or int(pid) == os.getpid():
                continue
            cwd = subprocess.run(["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"], capture_output=True, text=True).stdout
            if any(row.startswith("n" + str(self.root)) for row in cwd.splitlines()):
                pids.append(int(pid))
        return sorted(set(pids))
