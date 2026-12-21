"""`board.py doctor`: whether the agent running this session is wired up to the board, one line per check, with the fix
for each problem. The board's server gives the same as GET /api/doctor for the page's settings menu, per session.

The checks: the agent's command on PATH and its version; river-board's plugin or hooks installed for the project (the
adapter's hooks_check); the session-start and end-of-turn hooks seen by the board's server (it notes each in
hooks_seen.json beside the data with its agent, see note_hook; `doctor --agent` counts only that agent's); the server answering; the waiter listening for this session (Claude
Code only: on Codex and IBM Bob replies come through the hooks); and, for information, the command Explain runs and
Claude Code's "Push when Claude decides" setting (the phone push line). An adapter with more_checks (Bob: its version,
the folder's trust, a second board skill) adds its own lines after the hooks line. A line's state is "ok", "problem",
"n/a" or "info"; only a problem makes `doctor` exit 1.

This module takes what it needs as arguments (the adapter, the server's ping answer, the sightings) and imports neither
board.py nor board_server.py, so both can use it.
"""

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import board_platform

HOOKS_SEEN = "hooks_seen.json"
SEEN_KEPT = 50                    # sessions whose hook sightings are kept, newest first
EVENTS = ("start", "stop", "prompt")
RECENT = timedelta(days=1)        # with no session id to look for, a hook seen this recently counts
BETWEEN_REPLIES = timedelta(minutes=5)  # a waiter heard this recently is restarting after a wake, not missing
VERSION_SECONDS = 10
HOOKS_SCRIPT = Path(__file__).resolve().with_name("board_hooks.py")
BOARD_SCRIPT = Path(__file__).resolve().with_name("board.py")
LABELS = {"agent": "agent", "hooks": "hooks installed", "start": "session-start hook", "stop": "end-of-turn hook",
          "server": "board server", "waiter": "waiter", "explain": "Explain command", "push": "phone push",
          "version": "agent version", "trust": "folder trust", "skills": "other skills"}


def line(check, state, detail, fix=""):
    return {"check": check, "label": LABELS[check], "state": state, "detail": detail, "fix": fix}


def parse_time(text):
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


# Sightings: {"<agent session id>": {"agent": "claude", "start": ISO, "stop": ISO, "prompt": ISO}}.

def read_seen(board_dir):
    try:
        seen = json.loads((Path(board_dir) / HOOKS_SEEN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {sid: times for sid, times in seen.items() if isinstance(times, dict)} if isinstance(seen, dict) else {}


def newest(times):
    return max((parse_time(times.get(event)) for event in EVENTS if times.get(event)), default=None, key=lambda t: t or datetime.min.replace(tzinfo=timezone.utc))


def ignore_in_git(board_dir, name):
    """Adds the file's name to .claude/board/.gitignore once (making the file when it is missing), so a board kept in
    git does not commit it."""
    path = Path(board_dir) / ".gitignore"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    if name not in lines:
        path.write_text("\n".join(lines + [name]) + "\n", encoding="utf-8")


def note_hook(board_dir, seen, sid, event, agent_name, now):
    """Adds the sighting to `seen` (the server's copy, changed in place) and writes it to hooks_seen.json, keeping the
    SEEN_KEPT sessions seen last. The first write also adds the file to the board's .gitignore. The caller holds the
    store's lock."""
    times = seen.setdefault(sid, {})
    times["agent"], times[event] = agent_name, now.isoformat(timespec="seconds").replace("+00:00", "Z")
    for old in sorted(seen, key=lambda key: newest(seen[key]) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[SEEN_KEPT:]:
        del seen[old]
    path = Path(board_dir) / HOOKS_SEEN
    temporary = path.with_name(path.name + ".tmp")
    try:
        first = not path.exists()
        temporary.write_text(json.dumps(seen, indent=1), encoding="utf-8")
        board_platform.replace(temporary, path)
        if first:
            ignore_in_git(board_dir, HOOKS_SEEN)
    except OSError:
        pass  # kept in memory until the server ends


# The checks.

def agent_line(adapter):
    executable = adapter.cli_executable()
    if not executable:
        return line("agent", "problem", adapter.DISPLAY_NAME + ": the " + adapter.NAME + " command is not on PATH", adapter.INSTALL_HINT)
    try:
        done = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=VERSION_SECONDS)
        version = (done.stdout.strip() or done.stderr.strip()).splitlines()[0] if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        version = ""
    return line("agent", "ok", adapter.DISPLAY_NAME + " " + (version or "(version unknown)") + " at " + executable)


def hooks_line(adapter, project):
    ok, detail, fix = adapter.hooks_check(project, HOOKS_SCRIPT)
    return line("hooks", "ok" if ok else "problem", detail, fix)


def hook_fix(adapter, event, server_answers, untrusted=""):
    """The fix for a hook not seen. Starting the server is advised only when it does not answer. `untrusted` is the
    fix of the adapter's folder trust line when the folder is not trusted (Bob): it comes first, in place of the
    general trust hint."""
    fix = "Start a new session in this project."
    if not server_answers:
        fix = "Start the board's server (python3 " + str(BOARD_SCRIPT) + " start), then start a new session in this project."
    if untrusted:
        fix = adapter.DISPLAY_NAME + " runs no hooks in a folder that is not trusted. " + untrusted + " " + fix
    elif adapter.REPLIES_THROUGH_HOOKS:
        fix += " " + adapter.HOOKS_TRUST_HINT
    elif event == "start":
        fix += " A session that was already running when the plugin was installed or updated needs /reload-plugins."
    return fix


def of_agent(seen, adapter):
    """The sightings of this adapter's agent sessions. A sighting with no agent is from before river-board named one,
    when it ran on Claude Code only."""
    return {sid: times for sid, times in seen.items() if (times.get("agent") or "claude") == adapter.NAME}


def seen_line(adapter, event, seen, sid, now, server_answers=True, untrusted="", by_agent=False):
    """Whether the server saw this session's hook; with no session id, whether it saw one of any session lately. With
    by_agent (doctor --agent), only the sessions of this adapter's agent count. A session that started before the
    server or the plugin has no start sighting: any other hook of it seen is enough, with a session id or without one
    (the page's check has none). A session whose other hooks were seen but no end of turn yet is in its first turn."""
    check = "start" if event == "start" else "stop"
    seen = of_agent(seen, adapter) if by_agent else seen
    if sid:
        times = seen.get(sid) or {}
        when = times.get(event)
        if when:
            return line(check, "ok", "seen for this session at " + when)
        others = [other + " at " + times[other] for other in EVENTS if other != event and times.get(other)]
        if others and event == "start":
            return line(check, "ok", "this session started before the server saw it; its other hooks were seen (" + ", ".join(others) + ")")
        if others:
            return line(check, "info", "not yet (first turn)")
        return line(check, "problem", "not seen for this session (" + sid + ")", hook_fix(adapter, event, server_answers, untrusted))
    counted = (event,) if event != "start" else EVENTS
    times = [(parse_time(times.get(kind)), key, kind) for key, times in seen.items() for kind in counted if times.get(kind)]
    times = [(when, key, kind) for when, key, kind in times if when]
    if not times:
        detail = "no " + adapter.DISPLAY_NAME + " hook seen yet" if by_agent else "never seen on this board"
        return line(check, "problem", detail, hook_fix(adapter, event, server_answers, untrusted))
    when, key, kind = max(times)
    stamp = when.isoformat(timespec="seconds").replace("+00:00", "Z")
    if now - when <= RECENT:
        how = "" if kind == event else ", a session that started before the server saw it (its " + {"stop": "end of turn", "prompt": "prompt"}[kind] + " was seen)"
        return line(check, "ok", "seen at " + stamp + " (session " + key + how + ")")
    return line(check, "problem", "last seen at " + stamp + ", more than a day ago", hook_fix(adapter, event, server_answers, untrusted))


def server_line(answer, version):
    if answer is None:
        return line("server", "problem", "not answering", "Run: python3 " + str(BOARD_SCRIPT) + " start")
    return line("server", "ok", "answering (version " + str(answer.get("version")) + ", " + str(answer.get("pages")) + " page(s) open)"
                + ("" if answer.get("version") == version else "; this plugin is " + version + ", the next board.py command restarts it"))


def waiter_line(adapter, answer, session, now=None):
    """A waiter that listens is ok. One heard in the last few minutes is restarting after a wake (it ends at each
    reply and the session starts it again): information, not a problem."""
    if adapter.REPLIES_THROUGH_HOOKS:
        return line("waiter", "n/a", "not used on " + adapter.DISPLAY_NAME + ": replies reach the session through its hooks")
    if answer is None:
        return line("waiter", "problem", "the server is not answering, so no waiter listens", "Start the server first.")
    if session and session in (answer.get("sessions") or []):
        return line("waiter", "ok", "listening for session " + session)
    heard = parse_time((answer.get("heard") or {}).get(session) or "") if session else None
    now = now or datetime.now(timezone.utc)
    if heard is not None and now - heard <= BETWEEN_REPLIES:
        return line("waiter", "info", "between replies: the waiter of session " + session + " was heard at "
                    + heard.isoformat(timespec="seconds").replace("+00:00", "Z") + " and restarts after each wake")
    return line("waiter", "problem", "no waiter listens for session " + str(session or "(no name)"),
                "In the session, start python3 " + str(BOARD_SCRIPT) + " wait --session " + str(session or "<name>") + " as a background command (the skill's Wake-up).")


def explain_line(adapter):
    executable = adapter.explain_executable()
    if executable:
        return line("explain", "ok", "Explain runs " + executable)
    return line("explain", "info", "the claude command Explain runs is not on PATH",
                "Explain needs Claude Code's claude command" + (" (" + adapter.DISPLAY_NAME + "'s headless mode is not wired up yet)" if adapter.REPLIES_THROUGH_HOOKS else "") + ". The rest of the board works without it.")


def more_lines(adapter, project):
    """The adapter's own lines (more_checks), for an agent that has checks the others do not."""
    more = getattr(adapter, "more_checks", None)
    return [line(*found) for found in more(project)] if more else []


def push_line(adapter, project):
    """Information only: whether Claude may push to the person's phone. Never a problem."""
    found = adapter.phone_push(project) if adapter.PUSH_TOOL else None
    if found is None:
        return line("push", "n/a", "not available on " + adapter.DISPLAY_NAME)
    state, where = found
    return line("push", "info", state + " (" + where + ")")


def report(adapter, project, has_board, answer, seen, session, sid, version, now=None, by_agent=False):
    """The doctor's lines for this project, session name and agent session id. `answer` is the server's ping answer,
    None when it does not answer; `seen` the server's hook sightings, of this adapter's agent only with by_agent."""
    now = now or datetime.now(timezone.utc)
    more = more_lines(adapter, project)
    lines = [agent_line(adapter), hooks_line(adapter, project)] + more
    untrusted = next((found["fix"] for found in more if found["check"] == "trust" and found["state"] != "ok"), "")
    if not has_board:
        fix = "Open a board in this project: /board in Claude Code, $river-board in Codex, /river-board:board in IBM Bob."
        return lines + [line(check, "problem", "no board in this folder or a parent", fix) for check in ("start", "stop", "server")] + [explain_line(adapter), push_line(adapter, project)]
    answers = answer is not None
    return lines + [seen_line(adapter, "start", seen, sid, now, answers, untrusted, by_agent),
                    seen_line(adapter, "stop", seen, sid, now, answers, untrusted, by_agent),
                    server_line(answer, version), waiter_line(adapter, answer, session, now), explain_line(adapter), push_line(adapter, project)]


def session_report(adapter, seen, listening, names):
    """Per agent session the server saw a hook of, newest first: its hooks' last sightings and, on Claude Code, whether
    a waiter listens for its session name (`names` maps agent session ids to session names, from the waiters)."""
    sessions = []
    for sid in sorted(seen, key=lambda key: newest(seen[key]) or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
        times = seen[sid]
        entry = {"sid": sid, "agent": times.get("agent"), "name": names.get(sid), "start": times.get("start"),
                 "stop": times.get("stop"), "prompt": times.get("prompt")}
        if not adapter.REPLIES_THROUGH_HOOKS and names.get(sid):
            entry["listening"] = names[sid] in listening
        sessions.append(entry)
    return sessions


def print_report(lines):
    """One line per check, and the fix under a problem. Returns the exit code: 1 when any check is a problem."""
    width = max(len(entry["label"]) for entry in lines)
    for entry in lines:
        print(entry["state"].ljust(8) + entry["label"].ljust(width + 2) + entry["detail"])
        if entry["fix"] and entry["state"] in ("problem", "info"):
            print(" " * (width + 10) + "Fix: " + entry["fix"])
    return 1 if any(entry["state"] == "problem" for entry in lines) else 0
