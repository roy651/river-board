"""Restart: a session that still runs an older Claude Code than the one installed now gets a dot on the page, and the person restarts it there.

- The status line says which version a session runs (board_meters.py keeps it), and `claude --version` which one is installed.
- Only the person's press restarts a session, from the page (board_server.py checks where it comes from). The press brings the mark of what the page showed:
  the conversation and what was at work in it. The board looks anew at that moment and restarts nothing when either is another by then. It never restarts all of them.
- `claude respawn` is for background sessions. One in a terminal window gets the line to type, and so does one whose start the board's hooks did not see.
- What runs in a session comes from its hooks (board_hooks.py): each prompt begins a turn (`turn` in the session record), and each end of one
  says what goes on after it (`work`). `path` is the PATH of its start, which a restart hands back.
- There is no "restart when it is quiet": Claude Code says "busy" of a session as long as its waiter runs, so nothing says for sure that a turn is over.
"""

import hashlib
import json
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

LOOK_SECONDS = float(os.environ.get("RIVER_BOARD_RESTART_LOOK_SECONDS", 10))   # between two looks at the versions
VERSION_AGAIN_SECONDS = 1800            # the installed version is asked for again after this long, also when the program's file looks the same
RESTART_SECONDS = float(os.environ.get("RIVER_BOARD_RESTART_SECONDS", 120))    # so long a restart may still be going: no second one meanwhile
IDLE_AFTER = timedelta(seconds=5)       # a turn that began this shortly before Claude Code said "idle" counts as running
SAID_FOR = timedelta(minutes=10)        # how long the page says what became of a restart
KINDS = ("helper", "command", "watch", "task")
WHAT_MAX = 80
TASKS_MOST = 20
PATH_MAX = 20000
VERSION = re.compile(r"\d+(?:\.\d+)+\Z")
PRIVATE = ("turn", "work", "path", "restarting")   # of the session record: not for the page
CHANGED = "Something has changed, look again."
NOT_SEEN_AGAIN = "The session did not start again within two minutes. Look at it with claude agents."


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
    """The page's dots, and the restarts, each by the id of its conversation, whatever names that listens under. Its methods may be called from any thread. Nothing asks
    Claude Code while the store's lock is held."""

    def __init__(self, store):
        self.store = store
        self.installed = ""
        self.asked_version = None    # (the program's file, when) of the last question for the installed version
        self.states = {}             # conversation id -> {state, at, why}, state: "restarting", "done" or "failed"
        self.restarted = {}          # conversation id -> when it started again: what its status line said before is old
        self.claiming = threading.Lock()
        for sid, entry in store.records.items():   # one that was going when this board's server started anew
            if board_doctor.parse_time(entry.get("restarting") or ""):
                self.states[sid] = {"state": "restarting", "at": entry["restarting"], "why": ""}
        self.shown = self.view()

    def start(self):
        threading.Thread(target=self.look_again_and_again, daemon=True).start()

    def look_again_and_again(self):
        while True:
            try:
                if any(self.version_of(sid) for sid in self.conversations().values()):
                    self.ask_version()
                self.tell()
            except Exception as error:
                print("The sessions' versions were not looked at: " + repr(error), file=sys.stderr, flush=True)
            time.sleep(LOOK_SECONDS)

    # What the page shows.

    def for_page(self):
        """{installed, sessions: {name: {runs, old, state, why, at}}}: `old` when the session runs an older version than the installed one."""
        return self.shown

    def view(self):
        sessions = {}
        for name, sid in self.conversations().items():
            state = self.state_of(sid)
            old = self.is_old(sid) and self.is_open(name, sid)
            if old and state.get("state") == "done":   # it came back on the old one: the person can try again
                state = {}
            if old or state:
                sessions[name] = {"runs": self.version_of(sid), "old": old, "state": state.get("state", ""), "why": state.get("why", ""), "at": state.get("at", "")}
        return {"installed": self.installed, "sessions": sessions}

    def state_of(self, sid):
        """What became of its restart, or {}. One that is going ends here when the session was not seen again in time."""
        with self.claiming:
            state = self.states.get(sid)
            if not state:
                return {}
            since = datetime.now(timezone.utc) - board_doctor.parse_time(state["at"])
            if state["state"] == "restarting" and since.total_seconds() >= RESTART_SECONDS:
                state = self.keep(sid, "failed", NOT_SEEN_AGAIN)
            elif state["state"] != "restarting" and since > SAID_FOR:
                self.states.pop(sid)
                return {}
            return state

    def keep(self, sid, state, why=""):
        """Called with `claiming` held. A restart that is going stands in the session record too, for a server that starts meanwhile."""
        self.states[sid] = {"state": state, "at": board_doctor.stamp(datetime.now(timezone.utc)), "why": why}
        with self.store.lock:
            entry = self.store.records.get(sid)
            if entry is not None:
                entry.pop("restarting", None)
                if state == "restarting":
                    entry["restarting"] = self.states[sid]["at"]
                board_doctor.write_records(self.store.data_dir.parent, self.store.records, set(self.store.waiter_ids.values()))
        return self.states[sid]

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

    def is_old(self, sid):
        return is_above(self.installed, self.version_of(sid))

    def is_open(self, name, sid):
        return sid == self.store.waiter_ids.get(name) or bool(self.store.connect and self.store.connect.runs(sid))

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

    def look(self, sid):
        """What the page shows of the session before a restart: {sid, place, id, seen, waiting, turn, known, tasks, wakeups, mark}. `place`: background, terminal, gone,
        or "" when Claude Code does not say. `seen`: whether the board's hooks saw it start. `known`: whether a turn's end has said what goes on. `mark` stands for all of it."""
        asked_at = datetime.now(timezone.utc)
        now = self.adapter_of(sid).session_now(sid)
        with self.store.lock:
            entry = json.loads(json.dumps(self.store.records.get(sid) or {}))
        work, turn = entry.get("work"), None if entry.get("stopped") else entry.get("turn")
        if now and now["status"] == "idle":   # so also after a turn the person stopped, whose end no hook tells
            work = {"tasks": [], "wakeups": (work or {}).get("wakeups", 0)}
            turn = turn if turn and board_doctor.parse_time(turn) > asked_at - IDLE_AFTER else None
        found = dict(work or {"tasks": [], "wakeups": 0}, sid=sid, id=now["id"] if now else "", place="" if now is None else "gone" if not now else "background" if now["background"] else "terminal",
                     seen=bool(entry.get("path")), waiting=bool(now) and now["status"] == "waiting", known=bool(work), turn=turn or "")
        return dict(found, mark=hashlib.sha256(json.dumps(found, sort_keys=True).encode("utf-8")).hexdigest())

    # The person's press.

    def press(self, body):
        """{session, act, mark}: "look" says what runs in it, "now" restarts it when that is still what the page showed, which `mark` tells. Else the answer has the
        new state, with `changed`, and nothing is restarted."""
        name, act = body.get("session"), body.get("act")
        sid = self.conversations().get(name) if isinstance(name, str) else None
        if sid is None:
            raise Refused(404, "the board knows no Claude Code session of that name")
        if act not in ("look", "now"):
            raise Refused(400, "act is look or now")
        found = self.look(sid)
        if act == "look":
            return found
        if body.get("mark") != found["mark"] or not self.is_old(sid):
            self.tell()
            return dict(found, changed=CHANGED)
        if found["place"] != "background" or not found["seen"]:
            raise Refused(409, "the board cannot restart this session")
        with self.claiming:
            if (self.states.get(sid) or {}).get("state") == "restarting":
                return found   # one restart at a time, also from a second window or under a second name
            self.keep(sid, "restarting")
        threading.Thread(target=self.restart, args=(sid, found["id"]), daemon=True).start()
        self.tell()
        return found

    def restart(self, sid, background_id):
        """Only a clear no ends the state here. A command that ended well or was given up on may still be at it: started_again or the time ends that."""
        with self.store.lock:
            path = (self.store.records.get(sid) or {}).get("path")
        try:
            worked, why = self.adapter_of(sid).restart_session(background_id, path)
        except Exception as error:
            worked, why = False, repr(error)
        if worked is False:
            with self.claiming:
                if self.states[sid]["state"] == "restarting":
                    self.keep(sid, "failed", why)
        self.tell()

    def started_again(self, sid):
        """The hook of the session's start came."""
        with self.claiming:
            going = (self.states.get(sid) or {}).get("state") == "restarting"
            if going:
                self.restarted[sid] = datetime.now(timezone.utc)
                self.keep(sid, "done")
        if going:
            self.tell()
