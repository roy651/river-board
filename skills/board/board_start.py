"""River Board's start page: every board of this machine, the coding agents, the Claude sessions that run, and a new board.

  python3 board_start.py [--no-open]     opens the page in the browser, and starts its server when it is not running

The command `river-board` and the icon (board_launcher.py) run this. The boards keep their own servers (board_server.py). This
one is small and ends by itself after IDLE_SECONDS without a page. It is on 127.0.0.1 only, and its port, pid and token are in
start.json in ~/.river-board ($RIVER_BOARD_HOME when that is set), which only the person can read. Each start has a token of its own.
The port stays the same while it is free, so that the browser keeps the page's colours.

Who gets in. Every answer but the empty page, its icon and the proof below needs the token, in a header. The page has it from the
address it was opened with: that holds a key which works once and for KEY_SECONDS, and the page gets the token for it. It keeps the
token in its own tab. An address without a key gives a page that says how to open it, and nothing of the person's. The key is no
argument of the command that opens the browser, since every user of the machine can read those: the browser gets a file that only the
person can read, which leads to the address and is taken away once the key was used.

The token goes only to the server that made it. A server that ended leaves its port free, where another program may listen. So
start.lock, which a server holds while it runs, is looked at first, and then the server proves that it knows the token (proof). A
board's token goes out under the same first condition.

What the page can do. It names a board by its id in this machine's list, an agent by its name, and for a new board a folder in the
person's home and a title. It never names a command: Sign in runs the one of the agent's adapter, in a terminal window (board_login.py). Nothing is started, connected or written without a press, and what an agent's
settings get is shown first: the second press sends back the mark of what was shown, and is refused when that has changed.

The boards' numbers are read from their files, so a board that sleeps stays asleep.
"""

import argparse
import concurrent.futures
import contextlib
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import shlex
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import agent
import board
import board_doctor
import board_hooks
import board_init
import board_install
import board_launcher
import board_login
import board_platform
import board_server
import board_updates
import board_watch
from board_cards import Refused

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[1]
PAGE = HERE / "start.html"
STATE, LOCK, LOG = "start.json", "start.lock", "start.log"
IDLE_SECONDS = 1800
KEY_SECONDS = 600
START_SECONDS = 10
BOARD_ID = re.compile(r"[0-9a-f]{16}")   # a file of the list of boards, as board_server.registry_file names it
TITLE_MAX = 90                           # as the board's own forms have it
FOLDERS_SHOWN = 30
ICONS = ("/icon.svg", "/icon-180.png")
OPENERS = "open-*.html"                  # the files that lead the browser to an address with a key
SHELL_SECONDS = 5
SHELL_NAMES = ("RIVER_BOARD_HOME", *(name for adapter in agent.AGENTS.values() for name in adapter.SHELL_NAMES))


def folder():
    return Path(os.environ.get("RIVER_BOARD_HOME") or Path.home() / ".river-board")


# The boards.

def listed():
    """{id: project folder} of this machine's list of boards, a folder that is in it under two spellings once."""
    found = {}
    place = board_server.registry_dir()
    for path in sorted(place.glob("*.json")) if place.is_dir() else []:
        entry = board_updates.read_json(path)
        project = entry.get("project") if isinstance(entry, dict) else None
        if BOARD_ID.fullmatch(path.stem) and isinstance(project, str) and "\0" not in project and not any(board.same_folder(Path(project), other) for other in found.values()):
            found[path.stem] = Path(project)
    return found


def project_of(board_id):
    project = listed().get(board_id) if isinstance(board_id, str) else None
    if project is None:
        raise Refused(404, "This workspace is not in the list any more.")
    return project


def presence(project):
    """"here", "gone", or "closed" for a board that is there and that this program may not read, such as one in a folder macOS guards."""
    pointer = project / ".claude" / "board.json"
    try:
        pointer.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return "gone"
    except OSError:
        return "closed"
    return "here" if board.pointer(project).get("mode") == "local" else "gone"


counted = {}   # project -> (when its folders of cards and asks changed, what was counted then)


def counts(project):
    """(how many asks wait for the person, the time of the last change), as the board's own page counts them. Every write of a board
    changes the folder it writes in, so the files are read again only then."""
    data = board.board_dir(project) / "data"
    changed = [folder.stat().st_mtime_ns if folder.is_dir() else 0 for folder in (data / "streams", data / "items")]
    if counted.get(project, (None,))[0] != changed:
        cards = {doc["id"]: doc["data"] for doc in documents(data / "streams") if doc["data"].get("archived") is not True}
        items = [doc["data"] for doc in documents(data / "items") if doc["data"].get("stream") in cards]
        needs = sum(1 for item in items if item.get("status") == "open" and item.get("askedBy") != "you")
        times = [card.get("updatedAt") for card in cards.values()] + [item.get(key) for item in items for key in ("updatedAt", "repliedAt")]
        last = max((moment for moment in map(board.parse_time, filter(None, times)) if moment), default=None)
        counted[project] = changed, (needs, board.iso(last) if last else None)
    return counted[project][1]


def documents(place):
    for path in place.glob("*.json"):
        doc = board_updates.read_json(path)
        if isinstance(doc, dict) and isinstance(doc.get("data"), dict) and "id" in doc:
            yield doc


def board_row(board_id, project):
    """What the page shows of a board. `state`: running, asleep, gone or closed. `working`: an agent the board runs is in a turn.
    A board whose files cannot be read, for whatever reason, is closed, and the other boards show all the same."""
    row = {"id": board_id, "title": project.name, "folder": board_install.tilde(project), "state": "closed", "working": False, "needs": 0, "changed": None, "url": None}
    try:
        state = presence(project)
        if state != "here":
            return dict(row, state=state)
        row["title"] = str(board.pointer(project).get("title") or project.name)
        needs, changed = counts(project)
        server, answer = running_board(project)
        return dict(row, needs=needs, changed=changed, state="running" if answer else "asleep", working=bool(answer and answer.get("working")), url=address(server) if answer else None)
    except Exception as problem:
        print("The board of " + str(project) + " was not read: " + repr(problem), file=sys.stderr, flush=True)
        return row


def held(lock, server):
    """Whether the server in the file still runs: its process is there and its lock is taken. While the process is gone the lock is not
    touched, so that this look never keeps a server from starting."""
    pid = server.get("pid") if isinstance(server, dict) else None
    if not isinstance(pid, int) or pid <= 0 or not board_platform.process_alive(pid):
        return False
    try:
        with open(lock, "r") as file:
            if not board_platform.lock_exclusive(file):
                return True
            board_platform.unlock(file)
    except OSError:
        pass
    return False


def running_board(project):
    """(server, what it answers) of a board's server that runs, or (None, None). The question carries the board's token, so none goes to
    the port of a server that ended."""
    if not held(board.board_dir(project) / "server.lock", board.read_server_file(project)):
        return None, None
    return board_install.answering_server(project)


def boards():
    """The rows, the board changed last first, and those that cannot be opened at the end."""
    entries = listed()
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        rows = list(pool.map(board_row, entries, entries.values()))
    rows.sort(key=lambda row: row["changed"] or "", reverse=True)
    return sorted(rows, key=lambda row: row["state"] in ("gone", "closed"))


def address(server):
    return "http://127.0.0.1:" + str(server["port"]) + "/"


def home_agent(project):
    """The agent a board's server is started for: the home session's by its name or by the board's record of its sessions, else the
    only one on this machine. None when that is not known."""
    name = board.pointer(project).get("session")
    named = next((adapter for adapter in agent.AGENTS.values() if name and board_install.home_name(adapter) == name), None)
    if named:
        return named
    records = [entry for entry in board_doctor.read_records(board.board_dir(project)).values() if name in (entry.get("names") or {})]
    if records:
        return agent.AGENTS.get(max(records, key=board_doctor.last_active).get("agent"))
    found = board_init.installed()
    return agent.AGENTS[found[0]] if len(found) == 1 else None


def open_board(project):
    """The address of the board's page, with a key for this browser, and with the board's server started when it sleeps. One that runs is
    left as it is, also an older one: a restart would cut off an agent at work."""
    server, answer = running_board(project)
    if answer:
        return board.with_key(server, address(server))
    state = presence(project)
    if state != "here":
        raise Refused(409, "The workspace in " + board_install.tilde(project) + (" is gone." if state == "gone" else " may not be read by River Board."))
    done = board_install.run_board(PLUGIN, project, "start", adapter=home_agent(project), quiet=True)
    if done.returncode:
        raise Refused(500, "The workspace did not start: " + last_line(done.stderr))
    server = board.read_server_file(project)
    return board.with_key(server, address(server))


def forget(board_id):
    """Takes a board that is gone off the list. Only the list's own file goes."""
    project = project_of(board_id)
    if presence(project) != "gone":
        raise Refused(409, "This workspace is there, so it stays in the list.")
    for path in board_server.registry_dir().glob("*.json"):  # also the same folder under another spelling
        entry = board_updates.read_json(path)
        if isinstance(entry, dict) and isinstance(entry.get("project"), str) and board.same_folder(Path(entry["project"]), project):
            path.unlink(missing_ok=True)


def last_line(text):
    return (text.strip().splitlines() or ["no reason given"])[-1]


# The agents.

def connected_copy(name):
    """The folder of the river-board copy that Codex or Bob runs, when it is still there."""
    copy = board_init.copy_in_use(name)
    return copy if copy and copy.is_dir() else None


def connection(adapter, project=None):
    """Whether the agent has River Board: Claude Code and Antigravity in this project, or without one for the whole machine."""
    if board_install.in_project(adapter):
        return project is not None and not adapter.hooks_missing(project)
    if adapter.RUNS_FROM_CLONE:
        return connected_copy(adapter.NAME) is not None
    return bool(adapter.installs(Path(project or Path.home()).resolve()))


def agent_row(name):
    """What the page shows of an agent. `signedIn` is None where it does not say. `perBoard`: it is connected board by board, and
    `missing` has the boards without it."""
    adapter = agent.AGENTS[name]
    row = {"agent": name, "name": adapter.DISPLAY_NAME, "found": bool(adapter.cli_executable()), "version": "", "problem": "", "signedIn": None, "signIn": adapter.SIGN_IN_COMMAND,
           "connected": False, "perBoard": board_install.in_project(adapter), "missing": [], "install": adapter.INSTALL_HINT.split(", then run init")[0] + "."}
    if not row["found"]:
        return row
    found = board_install.Found(name)
    row.update(version=found.version, problem=found.update_words() if found.too_old else found.cannot_run or found.doubt, tooOld=found.too_old, signedIn=adapter.signed_in())
    if not row["perBoard"]:
        return dict(row, connected=connection(adapter))
    here = {board_id: project for board_id, project in listed().items() if presence(project) == "here"}
    row["missing"] = [{"id": board_id, "title": str(board.pointer(project).get("title") or project.name)} for board_id, project in here.items() if not connection(adapter, project)]
    return dict(row, connected=len(here) > len(row["missing"]), boards=len(here))


def agents():
    with concurrent.futures.ThreadPoolExecutor(len(agent.AGENTS)) as pool:
        return list(pool.map(agent_row, agent.AGENTS))


def connect_preview(name, board_id):
    """What a press on Connect would do: {text, about, seen, ready}. It changes nothing. `seen` is the mark of the text, without which
    and with another one nothing is written."""
    adapter = agent.AGENTS.get(name) if isinstance(name, str) else None
    if adapter is None:
        raise Refused(400, "River Board does not know this agent.")
    if not adapter.cli_executable():
        raise Refused(409, adapter.DISPLAY_NAME + " is not on this machine.")
    if board_install.Found(name).too_old:
        raise Refused(409, board_install.Found(name).update_words())
    project = project_of(board_id) if board_install.in_project(adapter) else Path.home()
    if board_install.in_project(adapter) and presence(project) != "here":
        raise Refused(409, "The workspace in " + board_install.tilde(project) + " is gone.")

    if not adapter.RUNS_FROM_CLONE:
        text, ready = "River Board runs " + adapter.DISPLAY_NAME + "'s own command, which installs the plugin:\n" + adapter.INSTALL_COMMAND, True
    elif agent.AGENTS["claude"].keeps(PLUGIN):
        # The hooks would name this folder, which goes with Claude Code's next update.
        lines = board_updates.install_lines("--agent " + name + (" --folder " + shlex.quote(str(project)) if board_install.in_project(adapter) else ""))
        these = "This line in a terminal, in a project's folder, makes" if len(lines) == 1 else "These lines in Git Bash, one after the other, in a project's folder, make"
        text, ready = "River Board's files are Claude Code's own here, and " + adapter.DISPLAY_NAME + " needs a copy that stays. " + these + " one and connects it:\n" + "\n".join(lines), False
    else:
        text, ready = shown_by_init(board_install.run_board(PLUGIN, project, "init", "--agent", name))
    about = [words for words in (adapter.DRIVE_ABOUT, adapter.DRIVE_WARNING) if words] if adapter.DRIVE_COMMAND else []
    return {"text": text, "about": about, "ready": ready, "seen": hashlib.sha256("\0".join([name, str(project), text]).encode("utf-8")).hexdigest()}


def shown_by_init(done):
    """(the lines `board.py init` would write, whether there is something to write) from what it prints without --yes."""
    lines = done.stdout.strip().splitlines()
    lines = lines[1:] if lines and lines[0].startswith("Found: ") else lines
    ready = bool(lines) and lines[-1].startswith("Nothing changed. ")  # its last line, which names the command for a terminal
    lines = [line for line in lines[:-1] if ": init makes these changes" not in line] if ready else lines
    text = "\n".join(lines).strip()
    return text.split("\n\ndoctor for ")[0] or last_line(done.stderr), ready


def connect(name, board_id, seen):
    """The second press: writes what the first one showed. Gives what the person does next."""
    preview = connect_preview(name, board_id)
    if not preview["ready"] or not isinstance(seen, str) or not hmac.compare_digest(seen.encode("utf-8"), preview["seen"].encode("utf-8")):
        raise Refused(409, "What would be written has changed since. Look at it again.")
    adapter = agent.AGENTS[name]
    project = project_of(board_id) if board_install.in_project(adapter) else Path.home()
    if not adapter.RUNS_FROM_CLONE:
        try:
            board_install.install_claude(adapter, project)
        except board_install.Stop as problem:
            raise Refused(500, str(problem))
        return "Done. A session that is already open loads it with /reload-plugins."
    done = board_install.run_board(PLUGIN, project, "init", "--agent", name, "--yes")
    if not connection(adapter, project):
        raise Refused(500, adapter.DISPLAY_NAME + " is not connected: " + last_line(done.stderr or done.stdout))
    said = [line for line in done.stdout.splitlines() if line.startswith("Done. ")]
    return said[0] if said else "Done."


# The Claude sessions that run now.

def sessions():
    """[{title, folder, board, sessions}]: the sessions by the board their folder works on, or by their folder. Only a list."""
    adapter = agent.AGENTS["claude"]
    if not adapter.cli_executable():
        raise Refused(409, adapter.DISPLAY_NAME + " is not on this machine.")
    running = adapter.sessions_now()
    if running is None:
        raise Refused(502, adapter.DISPLAY_NAME + " did not say which sessions run. An older version cannot: update it, then look again.")
    ids = {str(project): board_id for board_id, project in listed().items()}
    groups = {}
    for session in running:
        place, known = Path(session.pop("folder")), None
        with contextlib.suppress(Exception, SystemExit):  # a folder that cannot be read, or a joined one whose board is gone: by its folder
            pointed = board.find_project(place) if place.is_dir() else None
            known = board.board_folder(pointed)[0] if pointed else None
        key = known or place
        group = groups.setdefault(key, {"title": str(board.pointer(key).get("title") or key.name) if known else board_install.tilde(place),
                                        "folder": board_install.tilde(key), "board": ids.get(str(key)) if known else None, "sessions": []})
        group["sessions"].append(session)
    return sorted(groups.values(), key=lambda group: (group["board"] is None, group["title"].lower()))


# A new board.

def suggestions():
    """The folders a new board could be for: those Claude sessions ran in, in the person's home and with no board yet."""
    home, found = Path.home().resolve(), []
    for path in map(Path, agent.AGENTS["claude"].session_folders()):
        with contextlib.suppress(OSError):
            if home in path.resolve().parents and path.is_dir() and not any(part.startswith(".") for part in path.relative_to(home).parts) and board.find_project(path) is None:
                found.append(board_install.tilde(path))
        if len(found) == FOLDERS_SHOWN:
            break
    return found


def new_board_form():
    usable = [board_install.Found(name) for name in board_init.installed()]
    return {"folders": suggestions(), "agents": [{"agent": one.name, "name": one.adapter.DISPLAY_NAME} for one in usable if not one.too_old]}


def chosen_folder(text):
    """The folder the person named, or a refusal in words. A path without / or ~ in front starts in the home folder."""
    text = text.strip() if isinstance(text, str) else ""
    if not text or "\0" in text:
        raise Refused(400, "Name the folder the workspace is for.")
    home = Path.home().resolve()
    try:
        place = (home / Path(text).expanduser()).resolve()
        there = place.is_dir()
    except (OSError, RuntimeError):
        raise Refused(400, "There is no folder " + text + ".")
    if place != home and home not in place.parents:
        raise Refused(403, "The folder has to be in your home folder.")
    if not there:
        raise Refused(400, "There is no folder " + board_install.tilde(place) + ".")
    return place


def new_board(body):
    """Makes the board and starts it. A folder that has one, or is inside one that has, opens that."""
    place = chosen_folder(body.get("folder"))
    try:
        found = board_install.Place(place, folder().resolve())
    except board_install.Stop:
        raise Refused(403, "A workspace cannot be made in " + board_install.tilde(place) + ", since you may not write there.")
    if not found.project:
        raise Refused(409, found.why_not)
    if not found.new:
        try:
            project = board.board_folder(found.project)[0]
        except SystemExit as problem:
            raise Refused(409, str(problem))
        return {"url": open_board(project), "title": str(board.pointer(project).get("title") or project.name), "there": board_install.tilde(project), "next": "", "connect": None}

    usable = {one["agent"]: agent.AGENTS[one["agent"]] for one in new_board_form()["agents"]}
    if not usable:
        raise Refused(409, "River Board needs a coding agent on this machine: see Agents.")
    adapter = usable.get(body.get("agent")) or (next(iter(usable.values())) if len(usable) == 1 else None)
    if adapter is None:
        raise Refused(400, "Say which agent the workspace is for.")
    title = body.get("title") if isinstance(body.get("title"), str) else ""
    title = " ".join("".join(letter if letter.isprintable() else " " for letter in title).split())[:TITLE_MAX] or place.name
    board_install.make_board(PLUGIN, place, title, adapter)
    url = open_board(place)
    drives = adapter.DRIVE_COMMAND and not adapter.drive_problem()
    doubt = ", if it is new enough." if board_install.Found(adapter.NAME).doubt else "."
    return {"url": url, "title": title, "there": "", "connect": None if connection(adapter, place) else adapter.NAME,
            "next": "Write your first card there. " + adapter.SHORT_NAME + " answers on it" + doubt if drives else "Next, " + adapter.FIRST_STEPS + "."}


# The server.

def page(token):
    """start.html with the board's own colours, which stay in board.html, and the token, "" for an address without a key."""
    text = board_server.PAGE.read_text(encoding="utf-8")
    start, end = board_watch.PALETTES
    once = secrets.token_urlsafe(16)
    values = {"/*COLOURS*/": text[text.index(start):text.index(end)], '"__TOKEN__"': json.dumps(token), "__NONCE__": once,
              "__VERSION__": board_server.plugin_version() or ""}
    shown = PAGE.read_text(encoding="utf-8")
    for mark, value in values.items():
        shown = shown.replace(mark, value)
    return shown


class Handler(board_server.Handler):
    """The checks of a board's server, but for the token: here it comes in the header alone, and no page has it by itself."""

    def check_caller(self):
        own = "127.0.0.1:" + str(self.server.server_port)
        if self.headers.get("Host") != own:
            raise Refused(403, "wrong Host")
        if self.headers.get("Origin") not in (None, "http://" + own):
            raise Refused(403, "wrong Origin")
        path = urlparse(self.path).path
        if path == "/api/proof" and self.command == "GET":
            return
        if path in ICONS and self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            raise Refused(403, "wrong site")
        if self.command == "GET" and path in ("/", *ICONS):
            return
        if not hmac.compare_digest((self.headers.get("X-Board-Token") or "").encode("utf-8"), self.server.token.encode("utf-8")):
            raise Refused(403, "wrong token")
        if path != "/api/ping":
            self.server.asked = time.monotonic()

    def send_json(self, status, payload):
        """In ASCII with escapes: a title or a folder can hold a letter that UTF-8 has no bytes for."""
        body = json.dumps(payload).encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def route_get(self, url):
        if url.path == "/":
            self.send_html(page(self.server.token if self.server.takes(parse_qs(url.query).get("key", [""])[0]) else ""))
        elif url.path in ICONS:
            self.send_open_file(board_server.PAGE.with_name(url.path[1:]).read_bytes(), board_server.APP_FILES[url.path])
        elif url.path == "/api/proof":
            self.send_json(200, {"proof": proof(self.server.token, parse_qs(url.query).get("for", [""])[0])})
        elif url.path == "/api/ping":
            self.send_json(200, {"version": self.server.version, "pid": os.getpid()})
        elif url.path == "/api/boards":
            self.send_json(200, {"boards": boards()})
        elif url.path == "/api/agents":
            self.send_json(200, {"agents": agents(), "signIns": self.server.sign_ins.view()})
        elif url.path == "/api/sign-in":
            self.send_json(200, {"signIns": self.server.sign_ins.view()})
        elif url.path == "/api/sessions":
            self.send_json(200, {"groups": sessions()})
        elif url.path == "/api/new":
            self.send_json(200, new_board_form())
        else:
            raise Refused(404, "no such address")

    def route_post(self, url):
        body = self.read_json()
        if url.path == "/api/key":
            self.send_json(200, self.server.new_key(with_file=body.get("file") is True))
            return
        if url.path == "/api/connect/look":
            self.send_json(200, connect_preview(body.get("agent"), body.get("board")))
            return
        if url.path == "/api/sign-in":
            if self.headers.get("Origin") is None:  # which only a browser sends, and check_caller compared
                raise Refused(403, "Only the person signs in to an agent, on this page.")
            self.send_json(200, self.server.sign_ins.press(body.get("agent"), body.get("again") is True))
            return
        with self.server.acting:  # one change at a time, so that two presses never make one board twice
            if url.path == "/api/open":
                answer = {"url": open_board(project_of(body.get("board")))}
            elif url.path == "/api/forget":
                answer = {"done": forget(body.get("board")) is None}
            elif url.path == "/api/connect":
                answer = {"next": connect(body.get("agent"), body.get("board"), body.get("seen"))}
            elif url.path == "/api/new":
                answer = new_board(body)
            elif url.path == "/api/stop":
                if body.get("pid") != os.getpid():
                    raise Refused(409, "another process")
                self.send_json(200, {"stopping": True})
                self.wfile.flush()
                self.server.end()
            else:
                raise Refused(404, "no such address")
            self.server.asked = time.monotonic()
        self.send_json(200, answer)


class StartServer(board_server.BoardHTTPServer):
    def __init__(self, port, token):
        super().__init__(("127.0.0.1", port), Handler)
        self.token, self.version = token, board_server.plugin_version()
        self.acting, self.asked = threading.Lock(), time.monotonic()
        self.sign_ins = board_login.SignIns()
        self.keys, self.keys_lock = {}, threading.Lock()   # key -> (time.monotonic() until which it works, the file that leads there or None)

    def new_key(self, with_file=False):
        """{key, file}. `file` leads the browser to the address with the key, and is there until the key is used or too old."""
        key, file = secrets.token_urlsafe(24), None
        if with_file:
            file = folder() / OPENERS.replace("*", secrets.token_hex(8))
            leads_to = address({"port": self.server_port}) + "?key=" + key
            with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as opener:
                opener.write('<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>River Board</title>'
                             '<meta http-equiv="refresh" content="0;url=' + leads_to + '"><a href="' + leads_to + '">River Board</a>\n')
        with self.keys_lock:
            self.keys[key] = time.monotonic() + KEY_SECONDS, file
        return {"key": key, "file": str(file) if file else None}

    def takes(self, key):
        """Whether the key is good, which it is once."""
        with self.keys_lock:
            until, file = self.keys.pop(key, (0, None))
        if file:
            file.unlink(missing_ok=True)
        return until > time.monotonic()

    def drop_old_keys(self):
        for key in [key for key, (until, _) in list(self.keys.items()) if until <= time.monotonic()]:
            self.takes(key)

    def end(self):
        for file in folder().glob(OPENERS):
            file.unlink(missing_ok=True)
        os._exit(0)

    def end_when_idle(self, idle_seconds):
        while True:
            time.sleep(min(30, idle_seconds / 4))
            self.drop_old_keys()
            if time.monotonic() - self.asked > idle_seconds and self.acting.acquire(blocking=False):
                self.end()


def serve(idle_seconds):
    os.chdir(Path.home())  # not the folder the command was typed in, which would be every program's that is started from here
    os.environ.pop(board_hooks.DRIVEN_VARIABLE, None)  # the boards started from here are not part of a turn that ran the command
    place = folder()
    place.mkdir(parents=True, exist_ok=True)
    lock = open(place / LOCK, "w")
    if not board_platform.lock_exclusive(lock):
        sys.exit("The start page's server runs already.")
    for file in place.glob(OPENERS):  # of a server that was killed
        file.unlink(missing_ok=True)
    port, token = board_server.previous_address(place / STATE)[0], secrets.token_urlsafe(32)
    try:
        server = StartServer(port, token)
    except OSError:
        server = StartServer(0, token)  # the old port is taken: any free one
    board_server.write_server_file(place / STATE, server.server_port, token)
    for name in ("SIGTERM", "SIGINT", "SIGHUP"):  # Windows has no SIGHUP
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda number, frame: server.end())
    threading.Thread(target=server.end_when_idle, args=(idle_seconds,), daemon=True).start()
    server.serve_forever()


# The command.

def files():
    """What the start page keeps beside the list of boards, and the files of the windows to sign in."""
    return [folder() / name for name in (STATE, LOCK, LOG)] + list(folder().glob(OPENERS)) + board_login.files()


def proof(token, question):
    """What only a program that knows the token can answer to a question made up for it."""
    return hmac.new(token.encode("utf-8"), ("river-board start page: " + question).encode("utf-8"), "sha256").hexdigest()


def proves_itself(server):
    question = secrets.token_hex(16)
    connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=2)
    try:
        connection.request("GET", "/api/proof?for=" + question)
        answer = json.loads(connection.getresponse().read(4096))
        return hmac.compare_digest(str(answer.get("proof")).encode("utf-8"), proof(server["token"], question).encode("utf-8"))
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def running():
    """(server, what it answers) of the start page's server, or (None, None). The token goes to no other program."""
    server = board_updates.read_json(folder() / STATE)
    usable = isinstance(server, dict) and isinstance(server.get("port"), int) and isinstance(server.get("token"), str)
    answer = board.ping(server) if usable and held(folder() / LOCK, server) and proves_itself(server) else None
    return (server, answer) if answer else (None, None)


def stop():
    """Ends the start page's server, when one runs."""
    server, answer = running()
    if server:
        board.ask_to_stop(dict(server, pid=answer.get("pid")))
        wait_for(lambda: running()[0] is None)


def wait_for(done):
    end = time.monotonic() + START_SECONDS
    while time.monotonic() < end:
        if done():
            return True
        time.sleep(0.1)
    return False


def connected_server():
    """The running server, started when there is none, and replaced when it is older than this copy."""
    server, answer = running()
    if server and not board.older_than_plugin(answer):
        return server
    stop()
    place = folder()
    place.mkdir(parents=True, exist_ok=True)
    with open(place / LOG, "w", encoding="utf-8") as log:
        board_platform.spawn_detached([sys.executable, "-I", "-c", board_launcher.START, str(HERE / "board_start.py"), "--serve"], log)
    if not wait_for(lambda: running()[0]):
        sys.exit("River Board's start page did not start. See " + str(place / LOG))
    return running()[0]


def take_from_login_shell():
    """An icon's program does not get what the person sets in the files of their shell. So that shell is asked once for SHELL_NAMES, which
    say where folders are, and for nothing else: no other value leaves it."""
    wanted = [name for name in SHELL_NAMES if not os.environ.get(name)]
    shell, mark = os.environ.get("SHELL") or "/bin/sh", secrets.token_hex(8)
    code = "import json, os, sys; print(sys.argv[1] + json.dumps({name: os.environ.get(name) for name in sys.argv[2:]}))"
    command = shlex.join([sys.executable, "-I", "-c", code, mark, *wanted])
    try:
        asked = subprocess.Popen([shell, "-lc", command], cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **board_platform.own_group())
    except OSError:
        return
    try:
        said = asked.communicate(timeout=SHELL_SECONDS)[0]
    except subprocess.TimeoutExpired as late:  # a shell that waits for something, or left a program running that holds its output
        said = late.output or b""
        board_platform.end_group(asked.pid)
        asked.communicate()
    said = said.decode("utf-8", errors="replace")
    try:
        found = json.loads(said.split(mark, 1)[1].splitlines()[0]) if mark in said else {}
    except (ValueError, IndexError):
        found = {}
    os.environ.update({name: value for name, value in found.items() if isinstance(value, str) and os.path.isabs(value)})


def main():
    board_platform.utf8_console()
    if os.environ.pop(board_launcher.FROM_ICON, ""):
        take_from_login_shell()
    parser = argparse.ArgumentParser(prog="river-board", description="Opens River Board's start page.")
    parser.add_argument("--no-open", action="store_true", help="print the address, and do not open the browser")
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--idle-seconds", type=float, default=IDLE_SECONDS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        serve(args.idle_seconds)
        return
    server = connected_server()
    new_key = lambda with_file: board.request(server, "POST", "/api/key", {"file": with_file})[1]
    new_address = lambda: address(server) + "?key=" + new_key(False)["key"]
    if args.no_open or os.environ.get("RIVER_BOARD_NO_BROWSER"):
        print("River Board's start page, for ten minutes and one window: " + new_address())
        return
    board_platform.open_in_browser(Path(new_key(True)["file"]).as_uri())
    print("River Board's start page is open in your browser. If it is not: " + new_address())


if __name__ == "__main__":
    main()
