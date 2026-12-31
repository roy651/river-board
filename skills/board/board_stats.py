"""Usage counters: how often the board's features are used, per day.

What is counted: events only, each a stat name from STATS with attributes from its small fixed lists, and a number.
No text, title, name, path or id is ever written. Where it is kept: <project>/.claude/board/stats/<UTC day>.jsonl,
one line per count, for 30 days. board_send.py sends them to a statistics server, only after the person said yes.

The server and board.py both append, one line at a time under a lock on stats/lock: Windows does not keep the appends
of two processes apart by itself, and lines are lost without it. A count that does not get the lock soon is dropped. With
RIVER_BOARD_TELEMETRY=off or DO_NOT_TRACK=1 nothing is counted.
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import board_platform

FOLDER = "stats"
KEEP_DAYS = 30
LOCK_SECONDS = 0.05  # the server counts while it holds the board's lock: a board.py that stands still must not stall it

ASK_KINDS = ("decision", "action", "question", "other")
SIZES = ("lt100k", "lt1m", "lt10m", "ge10m")
# The first part of a request's path after /api/, with _ for -, for rb.health.errors. Anything else is "other".
ROUTES = ("acquire", "answer", "areas", "attach", "attachments", "block", "close", "connect", "count", "docs", "explain", "files", "finish", "ice",
          "knowledge", "move_area", "move_out", "move_session", "move_under", "presence", "reopen", "session", "shared", "sign_in",
          "stop", "team", "turn", "unblock", "update", "usage", "who_sees", "work", "write", "other")
# The closed lists of the stats that only the page counts (POST /api/count).
CARD_TABS = ("needs", "updates", "chat", "artifacts", "pins")
# The entries of a card's Actions menu, by a fixed key. An entry the page does not know counts as "other".
MENU_ENTRIES = ("open", "remind", "pause", "run_now", "schedule", "got_it", "done_tell", "move_under", "move_board", "unblock", "untrack", "stop_waiting",
                "blocked_by", "done", "backlog", "team_backlog", "deadline", "off_backlog", "archive", "bring_back", "reopen", "follow",
                "close_discussion", "work_card", "link_card", "delete", "to_board", "ready", "old", "other")
# The most entries one request of the page may carry, and the most one entry may add up to: seconds of focus, or clicks.
PAGE_ENTRIES = 200
FOCUS_STAT = "rb.use.focus_exact"
MOST_SECONDS = 3600
MOST_CLICKS = 1000
CODES = (400, 401, 403, 404, 409, 410, 413, 429, 500, 502, 503, 504, 507)

# Every stat there is: its attributes and the values each may have. A new stat is one line here.
STATS = {
    "rb.card.ice": {"action": ("on", "off", "idea")},
    "rb.card.moved_under_out": {"action": ("under", "out")},
    "rb.card.attachments": {"via": ("drop", "paste", "button", "other"), "size": SIZES},
    "rb.knowledge.actions": {"action": ("draft", "keep", "begin", "save", "ice", "unice", "drop", "delete", "true", "putback", "takeover", "get", "used", "word", "right")},
    "rb.ask.created": {"kind": ASK_KINDS},
    "rb.ask.answered": {"kind": ASK_KINDS, "channel": ("page", "phone", "session")},
    "rb.use.minutes": {},
    "rb.model.compacts": {"step": ("asked", "handled")},
    "rb.board.sessions_joined": {"answer": ("accepted", "refused")},
    "rb.team.notes": {"action": ("sent", "replied", "taken", "done", "passed", "added", "taken_back")},
    "rb.team.sharing_actions": {"action": ("share", "private", "share_anyway", "private_new")},
    "rb.team.discussions": {"action": ("opened", "replied", "read", "taken_back", "deleted")},
    "rb.phone.replies_pushes": {"event": ("reply", "push")},
    "rb.cli.meters_setup": {"action": ("setup", "undo")},
    "rb.cli.digest_overview": {"action": ("digest", "overview")},
    "rb.cli.knowledge": {"action": ("find", "get", "used", "draft", "compare")},
    "rb.health.errors": {"route": ROUTES, "code": CODES},
    "rb.health.restarts": {"event": ("start", "stop", "idle_stop")},
    "rb.health.quarantine": {},
    "rb.ui.view_split": {"view": ("split", "stacked")},
    "rb.ui.expand_collapse_all": {"action": ("expand", "collapse")},
    "rb.ui.search_used": {"action": ("opened", "shortcut", "archived", "ask_opened")},
    "rb.ui.look_settings": {"setting": ("theme", "palette", "size", "width"),
                            "value": ("light", "dark", "system", "slate", "paper", "ocean", "contrast", "100", "110", "125", "140", "150", "narrow", "wide", "full", "other")},
    "rb.ui.view_settings": {"setting": ("log", "pins", "sticky", "alerts", "chat", "zone"), "value": ("on", "off", "short", "full", "session", "utc", "device", "other")},
    "rb.ui.first_steps_opened": {"action": ("reopened", "closed")},
    "rb.ui.app_installed": {"step": ("pressed", "accepted")},
    "rb.ui.settings_opened": {"what": ("menu", "tip")},
    "rb.ui.desktop_alerts_shown": {},
    "rb.ui.copy_pressed": {"what": ("text", "path", "ask_id", "card_label", "note", "link")},
    "rb.card.tab_opened": {"tab": CARD_TABS, "via": ("mouse", "keys")},
    "rb.card.expanded": {"state": ("opened", "closed")},
    "rb.card.actions_menu": {"entry": MENU_ENTRIES},
    "rb.card.work_list_opened": {},
    "rb.card.usage_panel": {"what": ("strip", "compact")},
    "rb.card.drawers_opened": {"drawer": ("archive", "ice", "log", "log_older")},
    FOCUS_STAT: {},
    "rb.team.view_tabs": {"tab": ("cards", "people", "insights", "settings")},
    "rb.team.table_use": {"what": ("sort", "filter", "search", "panel")},
    "rb.health.page_js_errors": {},
}


def switched_off():
    return os.environ.get("RIVER_BOARD_TELEMETRY", "").strip().lower() == "off" or os.environ.get("DO_NOT_TRACK", "").strip() == "1"


def ask_kind(kind):
    return kind if kind in ASK_KINDS else "other"


def size_of(length):
    return "lt100k" if length < 100_000 else "lt1m" if length < 1_000_000 else "lt10m" if length < 10_000_000 else "ge10m"


def route_of(path):
    name = path[len("/api/"):].split("/")[0].replace("-", "_") if path.startswith("/api/") else ""
    return name if name in ROUTES else "other"


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def day_file(board_dir, day):
    return Path(board_dir) / FOLDER / (day + ".jsonl")


def count(board_dir, stat, n=1, **attrs):
    """Appends one count. A stat or attribute that STATS does not allow is dropped. Never raises: counting must not
    break what it counts. The board's folder is not made here, so a folder without a board gets nothing."""
    allowed = STATS.get(stat)
    if allowed is None or switched_off() or set(attrs) != set(allowed) or any(value not in allowed[key] for key, value in attrs.items()):
        return
    line = (json.dumps({"stat": stat, "attrs": attrs, "n": n}, sort_keys=True) + "\n").encode("utf-8")
    try:
        path = day_file(board_dir, today())
        path.parent.mkdir(exist_ok=True)
        append(path, line)
    except Exception:  # not only OSError: a lock helper that cannot load on this system must not break a board action either
        pass


def page_counts(entries):
    """(stat, n, attrs) of each entry of the page's request that can be counted: a stat of STATS with its own attribute names, and a
    number in its bounds. The others are left out, and count() still checks the values."""
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        stat, attrs, n = entry.get("stat"), entry.get("attrs"), entry.get("n")
        if not isinstance(stat, str) or stat not in STATS or not isinstance(attrs, dict) or set(attrs) != set(STATS[stat]):
            continue
        if type(n) is int and 0 < n <= (MOST_SECONDS if stat == FOCUS_STAT else MOST_CLICKS):
            yield stat, n, attrs


def append(path, line):
    with open(path.with_name("lock"), "ab") as lock:
        deadline = time.monotonic() + LOCK_SECONDS
        while not board_platform.lock_exclusive(lock):
            if time.monotonic() >= deadline:
                return  # a lost count is fine, a board that waits for one is not
            time.sleep(0.001)
        with open(path, "ab", buffering=0) as file:
            file.write(line)
        board_platform.unlock(lock)


def day_totals(board_dir, day):
    """[{stat, attrs, value}] of one UTC day (YYYY-MM-DD). A line that cannot be read, as after a torn write, is skipped."""
    try:
        lines = day_file(board_dir, day).read_bytes().splitlines()
    except OSError:
        return []
    totals = {}
    for line in lines:
        try:
            entry = json.loads(line)
            key = (entry["stat"], tuple(sorted(entry["attrs"].items())))
            totals[key] = totals.get(key, 0) + entry["n"]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return [{"stat": stat, "attrs": dict(attrs), "value": value} for (stat, attrs), value in sorted(totals.items())]


def prune(board_dir, keep_days=KEEP_DAYS):
    """Deletes the day files older than `keep_days` days."""
    oldest = (datetime.now(timezone.utc) - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    try:
        for path in (Path(board_dir) / FOLDER).glob("????-??-??.jsonl"):
            if path.stem < oldest:
                path.unlink()
    except OSError:
        pass
