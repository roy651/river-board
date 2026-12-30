"""Restart: a session that still runs an older Claude Code than the one installed now gets a dot on the page, and the person restarts it there.

- The status line says which version a session runs (board_meters.py keeps it), and `claude --version` which one is installed.
- Only the person's press restarts a session, from the page (board_server.py checks where it comes from). It names a session of the board, and the board
  finds the id itself. It never restarts all of them.
- `claude respawn` is for background sessions. One in a terminal window gets the line to type.
- "When it is quiet" waits until the session's turn has ended and no helper and no watch of it runs, since a restart ends a turn and a watch, and cuts off
  what a helper runs. Commands in the background and planned wake-ups go on after a restart, so they do not hold it up. The wish is kept in memory: a
  board's server that ends forgets it, and the page shows the dot again.
- What runs in a session comes from its hooks (board_hooks.py): each prompt begins a turn (`turn` in the session record), and each end of one
  says what goes on after it (`work`). `path` is the PATH of its start, which a restart hands back.
"""

import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import agent
import board_doctor
import board_meters
from board_cards import Refused

LOOK_SECONDS = float(os.environ.get("RIVER_BOARD_RESTART_LOOK_SECONDS", 10))   # between two looks at the versions and at what a wish waits for
ASK_SECONDS = float(os.environ.get("RIVER_BOARD_RESTART_ASK_SECONDS", 30))   # between two questions to Claude Code while a wish waits
VERSION_AGAIN_SECONDS = 1800            # the installed version is asked for again after this long, also when the program's file looks the same
QUIET_FOR = timedelta(seconds=float(os.environ.get("RIVER_BOARD_RESTART_QUIET_SECONDS", 20)))   # a session's hooks can go on with a turn right after its end
SAID_FOR = timedelta(minutes=10)        # how long the page says that a session was restarted
KINDS = ("helper", "command", "watch", "task")
ENDS_WITH_IT = ("helper", "watch", "task")      # what a restart cuts off or ends
WHAT_MAX = 80
TASKS_MOST = 20
PATH_MAX = 20000
VERSION = re.compile(r"\d+(?:\.\d+)+\Z")
PRIVATE = ("turn", "work", "path")      # of the session record: not for the page


def is_above(one, other):
    """Whether version text `one` is above `other`. A text that is no version is never above, and nothing is above it."""
    if not (VERSION.match(one or "") and VERSION.match(other or "")):
        return False
    return [int(part) for part in one.split(".")] > [int(part) for part in other.split(".")]


# What the hooks say, in the session record.

def note(entry, event, said, now):
    """A hook of the conversation reached the server. `said` is what it says of the session's work."""
    if event in ("prompt", "turn"):
        entry["turn"] = board_doctor.stamp(now)
    elif event == "stop":
        entry.pop("turn", None)
        entry["work"] = checked_work(said.get("work"))
    elif event == "start" and said.get("fresh") is True:   # not one after the conversation was shortened, which is in the middle of a turn
        entry.pop("turn", None)
        entry.pop("work", None)
    path = said.get("path")
    if isinstance(path, str) and 0 < len(path) <= PATH_MAX:
        entry["path"] = path


def checked_work(work):
    """{"tasks": [{kind, what}], "wakeups"} as a hook sent it, or None when it did not say."""
    if not isinstance(work, dict) or not isinstance(work.get("tasks"), list):
        return None
    tasks = [{"kind": task["kind"] if task.get("kind") in KINDS else "task", "what": str(task.get("what") or "")[:WHAT_MAX]} for task in work["tasks"][:TASKS_MOST] if isinstance(task, dict)]
    return {"tasks": tasks, "wakeups": work["wakeups"] if type(work.get("wakeups")) is int and work["wakeups"] >= 0 else 0}


class Restarts:
    """The page's dots, and the restarts. Its methods may be called from any thread. Nothing asks Claude Code while the store's lock is held."""

    def __init__(self, store):
        self.store = store
        self.installed = ""
        self.asked_version = None    # (the program's file, when) of the last question for the installed version
        self.wishes = {}             # session name -> {state, sid, at, why}, state: "waits", "restarting", "done" or "failed"
        self.restarted = {}          # conversation id -> when the board restarted it: what its status line said before is old
        self.asked = {}              # session name -> when Claude Code was asked last whether it is idle
        self.claiming = threading.Lock()
        self.shown = self.view()

    def start(self):
        threading.Thread(target=self.look_again_and_again, daemon=True).start()

    def look_again_and_again(self):
        while True:
            try:
                self.look()
            except Exception as error:
                print("The sessions' versions were not looked at: " + repr(error), file=sys.stderr, flush=True)
            time.sleep(LOOK_SECONDS)

    # What the page shows.

    def for_page(self):
        """{installed, sessions: {name: {runs, old, state, why}}}: `old` when the session runs an older version than the installed one."""
        return self.shown

    def view(self):
        sessions, now = {}, datetime.now(timezone.utc)
        for name, sid in self.conversations().items():
            runs, wish = self.version_of(sid), self.wishes.get(name) or {}
            if wish and (wish["sid"] != sid or wish["state"] in ("done", "failed") and now - board_doctor.parse_time(wish["at"]) > SAID_FOR):
                self.wishes.pop(name, None)
                wish = {}
            old = is_above(self.installed, runs) and self.is_open(name, sid)
            if old and wish.get("state") == "done":   # it came back on the old one: the person can try again
                self.wishes.pop(name, None)
                wish = {}
            if old or wish:
                sessions[name] = {"runs": runs, "old": old, "state": wish.get("state", ""), "why": wish.get("why", ""), "at": wish.get("at", "")}
        return {"installed": self.installed, "sessions": sessions}

    def tell(self):
        """Shows the pages what changed."""
        shown = self.view()
        if shown != self.shown:
            self.shown = shown
            self.store.announce_listening()

    def conversations(self):
        """{session name: conversation id} of the agents that have a restart."""
        with self.store.lock:
            named = dict(self.store.claude_ids, **self.store.waiter_ids)
            return {name: sid for name, sid in named.items() if hasattr(self.adapter_of(sid), "restart_session")}

    def adapter_of(self, sid):
        return agent.AGENTS.get((self.store.records.get(sid) or {}).get("agent"))

    def version_of(self, sid):
        """The version the session's status line said last, or "". What it said before a restart does not count."""
        draw = board_meters.read_version(self.store.data_dir.parent, sid)
        if not draw or sid in self.restarted and draw[0] <= self.restarted[sid]:
            return ""
        return draw[1]

    def is_open(self, name, sid):
        return sid == self.store.waiter_ids.get(name) or bool(self.store.connect and self.store.connect.runs(sid))

    # The looks.

    def look(self):
        if any(self.version_of(sid) for sid in self.conversations().values()):
            self.ask_version()
        self.tell()
        for name, wish in list(self.wishes.items()):
            if wish["state"] == "waits" and self.is_quiet(name, wish["sid"]) and self.wishes.get(name) is wish and self.claims(name, wish["sid"]):
                self.restart(name, wish["sid"], when_quiet=True)

    def ask_version(self):
        """Asks for the installed version, when the program's file changed or the last question is long ago."""
        adapter = agent.AGENTS["claude"]
        place = adapter.cli_executable()
        try:
            file = os.path.realpath(place), os.stat(place).st_mtime_ns
        except (OSError, TypeError):
            file = None
        before = self.asked_version
        if file and (before is None or before[0] != file or time.monotonic() - before[1] > VERSION_AGAIN_SECONDS):
            self.asked_version = file, time.monotonic()
            self.installed = adapter.installed_version() or self.installed

    # What runs in a session.

    def work(self, sid):
        """{turn, known, tasks, wakeups}. `known`: whether a turn's end has said what goes on. `turn`: whether one runs now."""
        with self.store.lock:
            entry = self.store.records.get(sid) or {}
            work = entry.get("work")
            return dict(work or {"tasks": [], "wakeups": 0}, known=bool(work), turn=bool(entry.get("turn")) and not entry.get("stopped"))

    def is_quiet(self, name, sid):
        """Whether a restart would end or cut off nothing now. "idle" of Claude Code says so by itself, as after a turn the person stopped, whose end no hook tells."""
        work = self.work(sid)
        with self.store.lock:
            stop = board_doctor.parse_time((self.store.records.get(sid) or {}).get("stop") or "")
        by_hooks = work["known"] and not work["turn"] and not self.holds_up(work) and stop is not None and datetime.now(timezone.utc) - stop >= QUIET_FOR
        if not by_hooks and time.monotonic() - self.asked.get(name, -ASK_SECONDS) < ASK_SECONDS:
            return False
        self.asked[name] = time.monotonic()
        now = self.adapter_of(sid).session_now(sid)
        if now == {}:   # it ended meanwhile: restart() says so
            return True
        return now is not None and (now["status"] == "idle" or by_hooks and now["status"] != "waiting")

    def holds_up(self, work):
        return [task for task in work["tasks"] if task["kind"] in ENDS_WITH_IT]

    # The person's press.

    def press(self, body):
        """{session, act}: "look" says what runs in it, for the page's question, "now" restarts it, "quiet" waits until it is quiet, "cancel" takes that back."""
        name, act = body.get("session"), body.get("act")
        sid = self.conversations().get(name) if isinstance(name, str) else None
        if sid is None:
            raise Refused(404, "the board knows no Claude Code session of that name")
        if act == "look":
            now = self.adapter_of(sid).session_now(sid)
            place = "" if now is None else "gone" if not now else "background" if now["background"] else "terminal"
            return dict(self.work(sid), place=place, waiting=bool(now) and now["status"] == "waiting", idle=bool(now) and now["status"] == "idle", sid=sid)
        if act == "cancel":
            if (self.wishes.get(name) or {}).get("state") != "restarting":
                self.wishes.pop(name, None)
        elif act == "quiet":
            if (self.wishes.get(name) or {}).get("state") != "restarting":
                self.wish(name, sid, "waits")
        elif act == "now":
            if self.claims(name, sid):
                threading.Thread(target=self.restart, args=(name, sid), daemon=True).start()
        else:
            raise Refused(400, "act is look, now, quiet or cancel")
        self.tell()
        return {}

    def wish(self, name, sid, state, why=""):
        self.wishes[name] = {"state": state, "sid": sid, "at": board_doctor.stamp(datetime.now(timezone.utc)), "why": why}

    def claims(self, name, sid):
        """Whether the caller is the one that restarts it now: a press and the wait for quiet can come at the same moment."""
        with self.claiming:
            if (self.wishes.get(name) or {}).get("state") == "restarting":
                return False
            self.wish(name, sid, "restarting")
            return True

    def restart(self, name, sid, when_quiet=False):
        self.tell()
        try:
            why = self.try_restart(sid, when_quiet)
        except Exception as error:
            why = repr(error)
        self.wish(name, sid, "waits" if why is None else "failed" if why else "done", why or "")
        self.tell()

    def try_restart(self, sid, when_quiet):
        """"" when the session was restarted, else why not. None when it is to wait on. Claude Code is asked again first: the session may have gone to a terminal, or ended."""
        adapter = self.adapter_of(sid)
        now = adapter.session_now(sid)
        if now is None:
            return "Claude Code did not answer."
        if not now:
            return "The session does not run any more."
        if not now["background"]:
            return "The session runs in a terminal window. Restart it there."
        if when_quiet and self.work(sid)["turn"] and now["status"] != "idle":
            return None   # a turn began while Claude Code was asked
        with self.store.lock:
            path = (self.store.records.get(sid) or {}).get("path")
        why = adapter.restart_session(now["id"], path)
        if not why:
            self.restarted[sid] = datetime.now(timezone.utc)
        return why
