"""`board.py doctor`: whether the agent running this session is wired up to the board, one line per check, with the fix
for each problem. The board's server gives the same as GET /api/doctor for the page's settings menu, per session.

The checks: the agent's command on PATH and its version; river-board's plugin or hooks installed for the project (the
adapter's hooks_check); the session-start and end-of-turn hooks seen by the board's server (it notes each in
hooks_seen.json beside the data with its agent, see note_hook; `doctor --agent` counts only that agent's); the server answering; the waiter listening for this session (Claude
Code only: on Codex and IBM Bob replies come through the hooks); and, for information, the command Explain runs and
Claude Code's "Push when Claude decides" setting (the phone push line). An adapter with more_checks (Bob: its version,
the folder's trust, a second board skill) adds its own lines after the hooks line. A line's state is "ok", "problem",
"n/a" or "info"; only a problem makes `doctor` exit 1.

It also keeps the session record, sessions.json beside the data: one entry per agent conversation, fed by the hooks and
the waiters (see note_sighting and note_waiter), which the page, `board.py sessions` and the check of board.py read.

This module takes what it needs as arguments (the adapter, the server's ping answer, the sightings) and imports neither
board.py nor board_server.py, so both can use it.
"""

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_git
import board_platform
from board_hooks import SESSION_ID

HOOKS_SEEN = "hooks_seen.json"
SEEN_KEPT = 50                    # sessions whose hook sightings are kept, newest first
EVENTS = ("start", "stop", "prompt")
RECENT = timedelta(days=1)        # with no session id to look for, a hook seen this recently counts
# The page's rule for "not listening" (board.html notListening): a waiter heard less than a minute ago, ten while its
# session is busy (a running card, or an answered item not closed), is restarting after a wake, not missing.
NOT_LISTENING_AFTER = timedelta(minutes=1)
BUSY_AWAY = timedelta(minutes=10)
# The page's "no hooks" mark (board.html sessionMarks): a waiter listening this long with no hook of its conversation seen.
NO_HOOKS_AFTER = timedelta(minutes=10)
SESSIONS_FILE = "sessions.json"
SESSIONS_KEPT = 50                # conversations kept in the record, the ones active last
NAME_MAX = 200
FOLDER_MAX = 4096
VERSION_SECONDS = 10
HOOKS_SCRIPT = Path(__file__).resolve().with_name("board_hooks.py")
BOARD_SCRIPT = Path(__file__).resolve().with_name("board.py")
LABELS = {"agent": "agent", "hooks": "hooks installed", "start": "session-start hook", "stop": "end-of-turn hook",
          "server": "board server", "waiter": "waiter", "explain": "Explain command", "push": "phone push", "phone": "phone page",
          "board": "conversation's board", "version": "agent version", "trust": "folder trust", "approval": "approvals", "skills": "other skills", "account": "the account", "git": "board in git", "hooktrust": "hooks trusted", "sandbox": "the sandbox"}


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
    if not isinstance(seen, dict):
        return {}
    return {sid: times for sid, times in seen.items() if SESSION_ID.match(sid) and isinstance(times, dict)}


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


# The session record: {"<conversation id>": {"agent", "folder", "folderSession", "start", "prompt", "stop",
# "names": {"<name>": {"since", "heard", "folder", "previous", "changedAt", "closed"}}, "stopped", "process"}}. The hooks give the agent, the hook's
# folder and that folder's session name (folderSession); each waiter gives its session name and its folder. A
# `stopped` is there while its last turn ended with an error (board_stops), and `process` is the agent's process that has the
# conversation, [pid, its start], as its offer or its waiter said last (board_connect), and
# `closed` the time the person closed the tab of the name, until a waiter of the conversation listens under it again. A
# conversation id is stored only when it is letters, digits and dashes, since it is shown in a command to copy.

def read_records(board_dir):
    try:
        records = json.loads((Path(board_dir) / SESSIONS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(records, dict):
        return {}
    return {sid: entry for sid, entry in records.items() if SESSION_ID.match(sid) and isinstance(entry, dict)}


def stamp(now):
    return now.isoformat(timespec="seconds").replace("+00:00", "Z")


def plain_text(value, longest):
    """The value when it is a string of 1 to `longest` characters, else None."""
    return value if isinstance(value, str) and 0 < len(value) <= longest else None


def note_sighting(records, sid, event, agent_name, folder, session, now):
    """A hook of conversation `sid` reached the server, from `folder`, whose session name is `session` (both None from
    a hook older than the record). Changes `records` in place."""
    entry = records.setdefault(sid, {})
    entry["agent"], entry[event] = agent_name, stamp(now)
    entry.pop("stopped", None)
    folder, session = plain_text(folder, FOLDER_MAX), plain_text(session, NAME_MAX)
    if folder:
        entry["folder"] = folder
    if session:
        entry["folderSession"] = session


def note_waiter(records, sid, name, folder, previous, agent_name, now):
    """A waiter of conversation `sid` connected under `name`, from `folder` (None from a waiter older than the
    record). `since` stays across its reconnects. `previous` is the conversation that held the name before it: when
    it is another one, the change is noted. Changes `records` in place."""
    if not plain_text(name, NAME_MAX):
        return
    entry = records.setdefault(sid, {})
    entry.setdefault("agent", agent_name)
    held = entry.setdefault("names", {}).setdefault(name, {})
    held.pop("closed", None)
    held.setdefault("since", stamp(now))
    held["heard"] = stamp(now)
    folder = plain_text(folder, FOLDER_MAX)
    if folder:
        held["folder"] = folder
    if isinstance(previous, str) and previous != sid and SESSION_ID.match(previous):
        held["previous"], held["changedAt"] = previous, stamp(now)


def note_waiter_left(records, sid, name, now):
    """The waiter of conversation `sid` under `name` left: it was last heard now."""
    held = ((records.get(sid) or {}).get("names") or {}).get(name)
    if isinstance(held, dict):
        held["heard"] = stamp(now)


def last_active(entry):
    """The newest time in a record entry: a hook, or a waiter's connect or leave."""
    names = [held for held in (entry.get("names") or {}).values() if isinstance(held, dict)]
    times = [entry.get(event) for event in EVENTS] + [held.get(key) for held in names for key in ("since", "heard")]
    return max((moment for moment in map(parse_time, filter(None, times)) if moment), default=datetime.min.replace(tzinfo=timezone.utc))


def write_records(board_dir, records, connected=()):
    """Keeps the SESSIONS_KEPT conversations active last (in `records`, in place), and those whose waiter is connected
    (`connected`, conversation ids), and writes sessions.json whole. The first write also adds the file to the board's
    .gitignore. The caller holds the store's lock."""
    for old in sorted(records, key=lambda sid: last_active(records[sid]), reverse=True)[SESSIONS_KEPT:]:
        if old not in connected:
            del records[old]
    path = Path(board_dir) / SESSIONS_FILE
    temporary = path.with_name(path.name + ".tmp")
    try:
        first = not path.exists()
        temporary.write_text(json.dumps(records, indent=1), encoding="utf-8")
        board_platform.replace(temporary, path)
        if first:
            ignore_in_git(board_dir, SESSIONS_FILE)
    except OSError:
        pass  # kept in memory until the server ends


def busy_sessions(cards, items, home):
    """The sessions the page counts as busy (isBusy in board.html): one of its cards not archived runs, or holds an
    answered item. A card with no owner, or with the home session's name, is the home session's. `cards` and `items`
    are documents' data with their ids."""
    session_of = {card["id"]: card.get("owner") or home for card in cards if not card.get("archived")}
    busy = {session_of[card["id"]] for card in cards if card["id"] in session_of and card.get("state") == "running"}
    busy |= {session_of[item["stream"]] for item in items if item.get("stream") in session_of and item.get("status") == "answered"}
    return sorted(name for name in busy if name)


# The checks.

def agent_version(executable):
    """The first line the agent's command prints for --version, or ""."""
    try:
        done = subprocess.run([executable, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=VERSION_SECONDS)
        return (done.stdout.strip() or done.stderr.strip()).splitlines()[0] if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def agent_line(adapter):
    executable = adapter.cli_executable()
    if not executable:
        return line("agent", "problem", adapter.DISPLAY_NAME + ": the " + getattr(adapter, "PROCESS_NAME", adapter.NAME) + " command is not on PATH", adapter.INSTALL_HINT)
    version = getattr(adapter, "version_in_files", agent_version)(executable)   # Bob's comes from its files: nothing starts it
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
        fix = "Start the board's server (" + board_platform.command_line(BOARD_SCRIPT, "start") + "), then start a new session in this project."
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
        return line("server", "problem", "not answering", "Run: " + board_platform.command_line(BOARD_SCRIPT, "start"))
    return line("server", "ok", "answering (version " + str(answer.get("version")) + ", " + str(answer.get("pages")) + " page(s) open)"
                + ("" if answer.get("version") == version else "; this plugin is " + version + ", the next board.py command restarts it"))


def waiter_line(adapter, answer, session, now=None):
    """A waiter that listens is ok. One heard within the page's rule (a minute, ten while the session is busy: the
    ping's `busy`) is restarting after a wake (it ends at each reply and the session starts it again): information,
    not a problem."""
    if adapter.REPLIES_THROUGH_HOOKS:
        return line("waiter", "n/a", "not used on " + adapter.DISPLAY_NAME + ": replies reach the session through its hooks")
    if answer is None:
        return line("waiter", "problem", "the server is not answering, so no waiter listens", "Start the server first.")
    if session and session in (answer.get("sessions") or []):
        return line("waiter", "ok", "listening for session " + session)
    if session and session in (answer.get("driven") or []):
        return line("waiter", "n/a", "the board runs the turns of session " + session + " itself")
    heard = parse_time((answer.get("heard") or {}).get(session) or "") if session else None
    now = now or datetime.now(timezone.utc)
    away = BUSY_AWAY if session in (answer.get("busy") or []) else NOT_LISTENING_AFTER
    if heard is not None and now - heard < away:
        return line("waiter", "info", "between replies: the waiter of session " + session + " was heard at "
                    + heard.isoformat(timespec="seconds").replace("+00:00", "Z") + " and restarts after each wake")
    return line("waiter", "problem", "no waiter listens for session " + str(session or "(no name)"),
                "In the session, start " + board_platform.command_line(BOARD_SCRIPT) + " wait --session " + str(session or "<name>") + " as a background command (the skill's Wake-up).")


def explain_line(answer):
    """Who explains: the one the board's server says when it answers, which knows the person's choice, else the first
    installed."""
    import board_explain  # it imports the driver, which imports this file
    found, told = board_explain.explainers(), (answer or {}).get("explain") or {}
    one = next((adapter for adapter in found if adapter.NAME == told.get("by")), found[0] if found else None)
    if one is None:
        return line("explain", "info", "nothing on PATH can explain",
                    "Explain needs Claude Code's claude command or IBM Bob's bob command. The rest of the board works without it.")
    if hasattr(one, "closed_mode"):
        return line("explain", "ok", "Explain runs a turn of " + one.DISPLAY_NAME + " without tools, which costs coins")
    return line("explain", "ok", "Explain runs " + one.explain_executable())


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


def phone_lines(answer):
    """Whether the small session that reads the phone page runs, while such a page is published: information only, but for a
    page that is shared, whose replies nobody reads."""
    found = (answer or {}).get("phone")
    return [line("phone", "problem" if found.get("fix") else "ok" if found["running"] else "info", found["detail"], found.get("fix", ""))] if found else []


def report(adapter, project, has_board, answer, seen, session, sid, version, now=None, by_agent=False):
    """The doctor's lines for this project, session name and agent session id. `answer` is the server's ping answer,
    None when it does not answer; `seen` the server's hook sightings, of this adapter's agent only with by_agent."""
    now = now or datetime.now(timezone.utc)
    more = more_lines(adapter, project)
    lines = [agent_line(adapter), hooks_line(adapter, project)] + more
    untrusted = next((found["fix"] for found in more if found["check"] == "trust" and found["state"] != "ok"), "")
    kept_in_git = board_git.tracked_line(project)
    lines += [line("git", *kept_in_git)] if kept_in_git else []
    if not has_board:
        fix = "Open a board in this project: " + adapter.BOARD_COMMAND + " in " + adapter.DISPLAY_NAME + "."
        return lines + [line(check, "problem", "no board in this folder or a parent", fix) for check in ("start", "stop", "server")] + [explain_line(answer), push_line(adapter, project)]
    answers = answer is not None
    return lines + [seen_line(adapter, "start", seen, sid, now, answers, untrusted, by_agent),
                    seen_line(adapter, "stop", seen, sid, now, answers, untrusted, by_agent),
                    server_line(answer, version), waiter_line(adapter, answer, session, now), explain_line(answer), push_line(adapter, project)] + phone_lines(answer)


def session_report(adapter, seen, listening, names, records=None, home="", waiter_ids=None, now=None):
    """One row per session name and conversation behind it, from the record (`records`), the hook sightings (`seen`)
    and, for a conversation the record does not name, claude_ids.json inverted (`names`: conversation id -> session
    name). Each row has the conversation's hook times and, from its waiter, since, heard and folder. A conversation
    with no waiter is listed under its folder's session name, else under no name. The home session first, then by
    name. Under one name the waiter rows come first: the conversation whose waiter is connected now (`waiter_ids`:
    session name -> conversation id), then by that name's own since and heard; the rows from hook sightings only come
    after them, newest first. The first row of a name is its `latest`. On an agent with a waiter, a row named by a
    waiter says whether its waiter listens now; a name that listens with no known conversation id (a waiter of an
    older version) counts for the latest waiter row of that name. Every row's `noHooks` (no_hooks) says whether the page
    marks it "no hooks"."""
    records, waiter_ids, now = records or {}, waiter_ids or {}, now or datetime.now(timezone.utc)
    rows = []
    for sid in set(records) | set(seen) | set(names):
        entry, times = records.get(sid) or {}, seen.get(sid) or {}
        common = {"sid": sid, "agent": entry.get("agent") or times.get("agent")}
        common.update({event: entry.get(event) or times.get(event) for event in EVENTS})
        held = [(name, info) for name, info in (entry.get("names") or {}).items() if isinstance(info, dict)]
        if not held and sid in names:
            held = [(names[sid], {})]   # named by claude_ids.json alone: a waiter's name, from before the record
        elif not held:
            held = [(entry.get("folderSession") or "", {"byWaiter": False})]
        for name, info in held:
            row = dict(common, name=name, home=bool(name) and name == home, folder=info.get("folder") or entry.get("folder"))
            row.update({key: info.get(key) for key in ("since", "heard", "previous", "changedAt")})
            row["byWaiter"] = info.get("byWaiter", True)
            rows.append(row)
    rows.sort(key=lambda row: (not row["home"], row["name"] == "", row["name"], not row["byWaiter"],
                               waiter_ids.get(row["name"]) != row["sid"], -order_time(row)))
    named = set()
    for row in rows:
        row["latest"] = row["name"] not in named
        named.add(row["name"])
        if row.pop("byWaiter") and not adapter.REPLIES_THROUGH_HOOKS:
            connected = waiter_ids.get(row["name"])
            row["listening"] = connected == row["sid"] if connected else row["latest"] and row["name"] in listening
        row["noHooks"] = no_hooks(row, waiter_ids.get(row["name"]) == row["sid"], agent.AGENTS.get(row["agent"]) or adapter, now)
    return rows


def no_hooks(row, connected, row_adapter, now):
    """True for a row whose conversation's waiter is connected now (`connected`), on an agent with a waiter
    (`row_adapter`, the row's own agent), that has listened for more than NO_HOOKS_AFTER, and whose conversation's
    hooks were never seen: its agent runs no river-board hooks for it. The page's mark (board.html sessionMarks)
    decides the same way."""
    since = parse_time(row.get("since") or "")
    return bool(connected and not row_adapter.REPLIES_THROUGH_HOOKS and since and now - since > NO_HOOKS_AFTER
                and not any(row.get(event) for event in EVENTS))


def order_time(row):
    """The time that orders the rows under one name: a waiter row by that name's own since and heard, a row from hook
    sightings only by its newest hook."""
    if row["byWaiter"] and (row.get("since") or row.get("heard")):
        times = [parse_time(row.get(key)) for key in ("since", "heard") if row.get(key)]
        return max((moment.timestamp() for moment in times if moment), default=0)
    return row_time(row)


def row_time(row):
    """The newest time of a session row, as a timestamp: a hook, or its waiter's connect or leave."""
    times = [parse_time(row.get(key)) for key in EVENTS + ("since", "heard") if row.get(key)]
    return max((moment.timestamp() for moment in times if moment), default=0)


def print_report(lines):
    """One line per check, and the fix under a problem. Returns the exit code: 1 when any check is a problem."""
    width = max(len(entry["label"]) for entry in lines)
    for entry in lines:
        print(entry["state"].ljust(8) + entry["label"].ljust(width + 2) + entry["detail"])
        if entry["fix"] and entry["state"] in ("problem", "info"):
            print(" " * (width + 10) + "Fix: " + entry["fix"])
    return 1 if any(entry["state"] == "problem" for entry in lines) else 0
