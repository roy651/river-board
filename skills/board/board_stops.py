"""Why a session stopped: a turn that ended with an error of the agent's service, such as a sign-in that ran out.

Claude Code runs the hook event StopFailure then, in place of Stop. The plugin's hook (board_hooks.py failed) leaves a small
file in stops/ beside the board's data, and sends nothing: so it takes no longer with the board's server down or hanging.
The server reads the files every few seconds and at its start (Store.take_stops), deletes them, and keeps the stop in the
session record (sessions.json, `stopped`) until the session is heard again: by another hook, by a line it writes on the
board, or by a waiter it starts.

A stop is {agent, error, at, resets}: the agent's adapter, the error's name, the UTC time, and for a usage limit when it resets,
in the agent's own words.
Nothing else of the agent's message is kept, since it can name the account."""

import json
import os
import re
import time

import agent
import board_platform
from board_doctor import NAME_MAX, ignore_in_git, parse_time, plain_text

FOLDER = "stops"
FILES_KEPT = 100  # with no server to read them, the oldest go
RESETS = re.compile(r"\bresets?\s+(?:at\s+|on\s+)?((?=[^\n·|]*\d)[^\n·|]{2,60})", re.IGNORECASE)


def reset_time(message):
    """When a limit resets, as the message says it, up to its closing bracket or first comma ("3pm (Europe/London)"), or None."""
    found = RESETS.search(message) if isinstance(message, str) else None
    if not found:
        return None
    words = re.match(r"[^,)]*\)?", found.group(1)).group(0)
    return re.split(r"\.(?:\s|$)", words)[0].strip()


def leave(board_dir, sid, stop):
    """The hook's part: one new file per stop, moved into place whole, so that the server never reads or deletes half of one."""
    folder = board_dir / FOLDER
    if not folder.is_dir():
        folder.mkdir(mode=0o700, exist_ok=True)
        ignore_in_git(board_dir, FOLDER + "/")
    name = str(time.time_ns()) + "-" + str(os.getpid())
    temporary = folder / (name + ".tmp")
    temporary.write_text(json.dumps(dict(stop, sid=sid)), encoding="utf-8")
    board_platform.replace(temporary, folder / (name + ".json"))
    for old in sorted(folder.glob("*.json"))[:-FILES_KEPT]:
        old.unlink(missing_ok=True)


def read(path):
    try:
        stop = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return stop if isinstance(stop, dict) else {}


def forget(board_dir, sid):
    """Another hook of the conversation ran, so it works again: the stops no server has read yet are of no use."""
    for path in (board_dir / FOLDER).glob("*.json"):
        if read(path).get("sid") == sid:
            path.unlink(missing_ok=True)


def take_in(board_dir):
    """The stops left since the last call, oldest first, each {sid, agent, error, at, resets}. Their files are deleted."""
    found = []
    for path in sorted((board_dir / FOLDER).glob("*.json")):
        stop = read(path)
        path.unlink(missing_ok=True)
        knows = hasattr(agent.AGENTS.get(stop.get("agent")), "stop_words")
        if knows and plain_text(stop.get("error"), NAME_MAX) and parse_time(stop.get("at")):
            found.append(stop)
    return found


def is_after(time_text, stop):
    """Whether this time is later than the last time the session was seen to stop."""
    moment, last = parse_time(time_text), parse_time(stop["last"])
    return moment is not None and moment > last


def note(entry, stop):
    """Puts a stop into the session's record entry. A session that keeps failing keeps the time it first stopped."""
    held = entry.get("stopped")
    first = held["at"] if held and held["error"] == stop["error"] else stop["at"]
    entry["stopped"] = {"agent": stop["agent"], "error": stop["error"], "at": first, "last": stop["at"], "resets": plain_text(stop.get("resets"), NAME_MAX)}


def for_page(stopped):
    """{at, why, cure} of a record's `stopped`, in words."""
    why, cure = agent.AGENTS[stopped["agent"]].stop_words(stopped)
    return {"at": stopped["at"], "why": why, "cure": cure}
