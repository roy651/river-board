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
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import board_cards
import board_items
import board_platform

FOLDER = "stats"
KEEP_DAYS = 30
LOCK_SECONDS = 0.05  # the server counts while it holds the board's lock: a board.py that stands still must not stall it

ASK_KINDS = ("decision", "action", "question", "other")
SIZES = ("lt100k", "lt1m", "lt10m", "ge10m")
# The first part of a request's path after /api/, with _ for -, for rb.health.errors. Anything else is "other".
ROUTES = ("acquire", "answer", "areas", "attach", "attachments", "block", "close", "connect", "count", "docs", "explain", "files", "finish", "ice",
          "knowledge", "move_area", "move_out", "move_session", "move_under", "presence", "reopen", "restart", "session", "shared", "sign_in",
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
# How old a card is when it becomes done, counted from its first transcript line, and how many of its History lines came from an answer.
DONE_AGES = ("lt1h", "lt1d", "lt1w", "lt30d", "ge30d", "unknown")
DECISION_COUNTS = ("0", "1", "2_4", "5_plus")
CODES = (400, 401, 403, 404, 409, 410, 413, 429, 500, 502, 503, 504, 507)

AGENT_NAMES = ("claude", "bob", "codex", "antigravity", "other")
# The error names of board_stops by group. A name that is not here is "other".
ERROR_GROUPS = {"authentication_failed": "authentication", "oauth_org_not_allowed": "authentication", "cloud_credential_error": "authentication",
                "account_on_hold": "account", "billing_error": "billing", "rate_limit": "rate_limit", "invalid_request": "invalid_request",
                "model_not_found": "model_not_found", "server_error": "server_error", "max_output_tokens": "max_output_tokens"}
ERROR_CATEGORIES = tuple(sorted(set(ERROR_GROUPS.values()))) + ("other",)
# board.py's subcommands (its parse_arguments).
CLI_COMMANDS = ("start", "get", "boards", "sessions", "doctor", "init", "team", "join", "list", "query", "set", "update", "batch", "block",
                "unblock", "finish", "reopen", "backlog", "ice", "knowledge", "wait", "phone-helper", "status", "new-card", "move-under",
                "move-out", "next-due", "check", "digest", "snapshot", "mirror", "push-text", "restore", "meters-setup", "work",
                "overview-input", "overview-save", "read")
# The keys of board_doctor.LABELS, the doctor's checks.
DOCTOR_CHECKS = ("agent", "hooks", "start", "stop", "server", "waiter", "explain", "push", "phone", "board", "version", "trust", "approval",
                 "skills", "account", "git", "hooktrust", "sandbox", "none", "other")
# The keys of meta/settings (and echoReplies of meta/board) the page writes, and the name each is counted under.
SHARED_SETTINGS = {"overviewInDigest": "overview_in_digest", "offerSessions": "offer_sessions", "echoReplies": "echo_replies",
                   "pushNumbersOnly": "push_numbers_only", "pushKinds": "push_kinds", "pollHours": "poll_hours", "quietHours": "quiet_hours",
                   "explainWith": "explain_with"}
ALONE_SETTINGS = {"bobWithoutAsking": "bob", "codexWithoutAsking": "codex", "antigravityWithoutAsking": "antigravity"}
SCHEDULE_FIELDS = ("every", "hours", "at", "day", "tz", "push")
ON_OFF = ("on", "off", "set")
MEMBERSHIP_ACTIONS = ("join", "leave", "invite", "role", "rename", "pass", "close")
WAIT_ACTIONS = ("track", "untrack", "stopwaiting", "keepwaiting", "writeback")

# The daily snapshot: how the board stands.
CARD_STATES = board_cards.STATES + ("archived", "on_ice", "child")
AGES = ("lt1h", "lt1d", "lt7d", "ge7d")
AGE_STEPS = (3600, 86400, 7 * 86400)  # seconds
SIZE_STEPS = {"cards": (10, 50, 200), "items": (10, 50, 200), "talk": (100, 1000, 10000)}
SIZE_NAMES = {"cards": ("lt10", "lt50", "lt200", "ge200"), "items": ("lt10", "lt50", "lt200", "ge200"), "talk": ("lt100", "lt1k", "lt10k", "ge10k")}
TAB_SIZES = ("0", "lt3", "lt6", "ge6")
BOARD_COUNTS = ("lt2", "lt4", "lt8", "ge8")
ZONE_COUNTS = ("1", "2", "lt6", "ge6")
FEATURES = ("schedules", "phone", "meters", "team", "digest")
OS_FAMILIES = ("mac", "windows", "linux", "other")
PYTHONS = ("3.10", "3.11", "3.12", "3.13", "3.14", "other")
PRESENCES = ("online", "idle", "away")
TEAM_ROLES = ("admins", "managers", "members")
TEAM_MIN = 5  # a smaller team's figures could be read back to its people
TEAM_SIZES = ("none", "1-5", "6-20", "more")  # how many members: a number of 1 could point at a person
METERS_FRESH_SECONDS = 7 * 86400  # meter files stay after `meters-setup --undo`: older ones do not mean the meters are on
MOST_BUSY_SECONDS = 4 * 3600      # a longer time from a prompt to its stop is a turn broken off without one, such as by Esc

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
    "rb.ui.shared_settings": {"setting": tuple(SHARED_SETTINGS.values()), "value": ON_OFF},
    "rb.ui.agents_without_asking": {"agent": AGENT_NAMES, "value": ON_OFF},
    "rb.ui.manual_order": {},
    "rb.ui.title_countdowns_changed": {"what": ("title", "countdowns")},
    "rb.ui.tab_renamed_closed": {"action": ("renamed", "closed")},
    "rb.ui.whats_new_opened": {},
    "rb.ui.doctor_opened": {},
    "rb.card.archive_restore": {"action": ("archive", "restore")},
    "rb.card.reopened": {"by": ("person", "session")},
    "rb.card.marked_done": {},
    "rb.card.done_after": {"age": DONE_AGES, "decisions": DECISION_COUNTS},
    "rb.card.moved_area_session": {"action": ("area", "session", "undo")},
    "rb.card.blocked_unblocked": {"action": ("block", "unblock", "keep_waiting")},
    "rb.card.reminder_set": {},
    "rb.card.schedule_actions": {"action": ("run_now", "pause", "resume", "edit")},
    "rb.card.note_to_session": {"files": ("yes", "no")},
    "rb.card.ask_edited": {},
    "rb.card.mark_read": {"card": ("digest", "finished")},
    "rb.card.pins": {"action": ("pin", "unpin")},
    "rb.card.full_text_read": {},
    "rb.card.explain": {"question": ("yes", "no"), "agent": AGENT_NAMES},
    "rb.card.watch_opened": {},
    "rb.ask.closed_unanswered": {"kind": ASK_KINDS},
    "rb.ask.permission": {"answer": ("allowed", "refused")},
    "rb.model.turns": {"agent": AGENT_NAMES},
    "rb.model.prompts_typed": {"agent": AGENT_NAMES},
    "rb.model.busy_seconds": {"agent": AGENT_NAMES},
    "rb.model.turns_with_board_lines": {"agent": AGENT_NAMES},
    "rb.model.turn_errors": {"category": ERROR_CATEGORIES},
    "rb.model.driven_tool_calls": {"agent": AGENT_NAMES},
    "rb.model.driven_turns": {"event": ("started", "ended", "failed", "stopped"), "agent": AGENT_NAMES},
    "rb.board.boards_changed": {"action": ("add", "rename", "close")},
    "rb.team.membership_actions": {"action": MEMBERSHIP_ACTIONS},
    "rb.team.wait_actions": {"action": WAIT_ACTIONS},
    "rb.phone.helper": {"event": ("started", "stopped", "read_error")},
    "rb.cli.commands": {"command": CLI_COMMANDS},
    "rb.cli.refusals": {"route": ROUTES, "code": CODES},
    "rb.cli.doctor": {"check": DOCTOR_CHECKS},
    "rb.cli.init": {"action": ("init", "undo"), "agent": AGENT_NAMES, "result": ("ok", "failed")},
    "rb.cli.snapshot_restore": {"action": ("snapshot", "restore")},
    "rb.cli.work": {"action": ("add", "note", "sync", "matched")},
    "rb.health.upgrades": {"event": ("version_changed", "update_pressed", "update_done", "update_failed")},
    "rb.health.not_listening": {},
    "rb.health.sign_in_warnings": {},
    "rb.use.view_minutes": {"view": ("board", "team")},
    "rb.use.pages_max": {},
    "rb.use.page_open_minutes_idle": {},
    "rb.use.browser_class": {"browser": ("desktop", "phone")},
    "rb.snap.cards_by_state": {"state": CARD_STATES},
    "rb.snap.open_asks": {"age": AGES},
    "rb.snap.board_size": {"what": tuple(SIZE_STEPS), "size": tuple(dict.fromkeys(name for names in SIZE_NAMES.values() for name in names))},
    "rb.snap.features_on": {"feature": FEATURES, "value": ("on", "off")},
    "rb.snap.sessions": {"agent": AGENT_NAMES, "listening": ("yes", "no")},
    "rb.snap.tabs": {"size": TAB_SIZES},
    "rb.snap.boards_on_machine": {"which": ("registered", "running"), "size": BOARD_COUNTS},
    "rb.snap.agents_used": {"agent": AGENT_NAMES},
    "rb.snap.version": {"os": OS_FAMILIES, "python": PYTHONS},
    "rb.snap.team_presence": {"presence": PRESENCES, "size": TEAM_SIZES},
    "rb.snap.team_roles": {"role": TEAM_ROLES, "size": TEAM_SIZES},
    "rb.snap.team_timezones": {"size": ZONE_COUNTS},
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


def agent_name(name):
    """An agent's adapter name or short name as one of AGENT_NAMES."""
    found = str(name or "").strip().lower()
    return found if found in AGENT_NAMES else "other"


def error_category(error):
    return ERROR_GROUPS.get(error, "other")


def browser_class(user_agent):
    return "phone" if any(word in str(user_agent or "") for word in ("Mobile", "Android", "iPhone", "iPad")) else "desktop"


def turn_event(over, whole):
    """How a turn the board ran came out: ended by itself, stopped before that, or failed."""
    if not over:
        return "failed"
    return "ended" if whole else "stopped"


def on_off(value):
    if value is True:
        return "on"
    return "off" if value is False or value is None else "set"


# What the person did, seen in a written batch of the page or the phone page.

def page_batch(changes, cards=None, items=()):
    """(stat, attrs) of each thing the person did in one batch. `changes`: (collection, id, data before or None, data after or None).
    `cards`, by id, and `items`: the board's, to tell what kind of card was marked read."""
    scheduled = any(collection == "streams" and before and isinstance(before.get("repeat"), dict) for collection, _, before, _ in changes)
    found = []
    for collection, doc_id, before, after in changes:
        if collection == "meta" and after is not None:
            found += meta_changes(doc_id.lower(), before or {}, after)
        elif collection == "streams" and before and after:
            found += card_changes(before, after)
        elif collection == "items" and after is not None:
            found += item_changes(before, after, scheduled)
        elif collection == "reads" and after is not None:  # "Mark read" on a card's Summary tab
            found += read_changes((cards or {}).get(doc_id), [item for item in items if item.get("stream") == doc_id])
        elif collection == "pins" and (before is None) != (after is None):
            found.append(("rb.card.pins", {"action": "pin" if before is None else "unpin"}))
    return found


def read_changes(card, items):
    """A finished or a digest card marked read. Another card's news is not counted."""
    if card is None:
        return []
    asks = [item for item in items if board_items.is_read_ask(item)]
    if "run" in card or any(not board_items.is_finish_ask(item) for item in asks):  # a read digest is done too: tell it first
        return [("rb.card.mark_read", {"card": "digest"})]
    finished = card.get("state") == "done" or card.get("archived") or any(item.get("status") == "open" for item in asks)
    return [("rb.card.mark_read", {"card": "finished"})] if finished else []


def meta_changes(doc_id, before, after):
    changed = [key for key in after if after.get(key) != before.get(key)]
    found = []
    if doc_id in ("settings", "board"):
        found += [("rb.ui.shared_settings", {"setting": SHARED_SETTINGS[key], "value": on_off(after[key])}) for key in changed if key in SHARED_SETTINGS]
        found += [("rb.ui.agents_without_asking", {"agent": ALONE_SETTINGS[key], "value": on_off(after[key])}) for key in changed if key in ALONE_SETTINGS]
    if doc_id == "board":
        found += [("rb.ui.title_countdowns_changed", {"what": what}) for key, what in (("title", "title"), ("clocks", "countdowns")) if key in changed]
    if doc_id == "order" and "ids" in changed:
        found.append(("rb.ui.manual_order", {}))
    if doc_id == "sessionlabels" and "labels" in changed:
        found.append(("rb.ui.tab_renamed_closed", {"action": "renamed"}))
    return found


def card_changes(before, after):
    found = []
    if bool(before.get("archived")) != bool(after.get("archived")):
        found.append(("rb.card.archive_restore", {"action": "archive" if after.get("archived") else "restore"}))
    if (before.get("owner"), before.get("area")) != (after.get("owner"), after.get("area")):
        found.append(("rb.card.moved_area_session", {"action": "undo"}))  # a move itself has a route of its own
    repeat, now = before.get("repeat"), after.get("repeat")
    if isinstance(repeat, dict) and isinstance(now, dict):
        if bool(repeat.get("paused")) != bool(now.get("paused")):
            found.append(("rb.card.schedule_actions", {"action": "pause" if now.get("paused") else "resume"}))
        elif any(repeat.get(field) != now.get(field) for field in SCHEDULE_FIELDS):
            found.append(("rb.card.schedule_actions", {"action": "edit"}))
        elif after.get("due") and after.get("due") != before.get("due"):
            found.append(("rb.card.schedule_actions", {"action": "run_now"}))
    elif after.get("state") == "parked" and after.get("parkedBy") == "you" and after.get("due") != before.get("due"):
        found.append(("rb.card.reminder_set", {}))
    return found


def item_changes(before, after, scheduled):
    if before is None:
        # A schedule's Resume and Edit write a note of their own, which is counted as the schedule action.
        if after.get("askedBy") == "you" and after.get("status") == "answered" and not scheduled:
            return [("rb.card.note_to_session", {"files": "yes" if after.get("files") else "no"})]
        return []
    pressed = after.get("status") in ("answered", "closed") and after.get("choice") in (board_items.READ, "done")
    if board_items.is_read_ask(before) and before.get("status") == "open" and pressed:
        return [("rb.card.mark_read", {"card": "finished" if board_items.is_finish_ask(before) else "digest"})]
    answered_twice = before.get("status") == "answered" and after.get("status") == "answered" and before.get("askedBy") != "you"
    if answered_twice and any(before.get(key) != after.get(key) for key in ("reply", "choice", "files")):
        return [("rb.card.ask_edited", {})]
    return []


def closed_unanswered(before, after):
    """Whether an ask of an agent was closed or withdrawn without a reply."""
    return (before.get("status") == "open" and after.get("status") in ("closed", "withdrawn") and after.get("askedBy") not in ("you", "team")
            and not (after.get("reply") or after.get("choice")))


def not_listening(busy, listening, driven, heard, now, away):
    """The busy sessions whose waiter was heard before but not for `away`. A session never heard runs no waiter."""
    quiet = set()
    for session in set(busy) - set(listening) - set(driven):
        try:
            last = datetime.fromisoformat(str(heard[session]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if now - last > away:
            quiet.add(session)
    return quiet


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def day_file(board_dir, day):
    return Path(board_dir) / FOLDER / (day + ".jsonl")


def count(board_dir, stat, n=1, **attrs):
    """Appends one count, and says whether it was written. A stat or attribute that STATS does not allow is dropped. Never
    raises: counting must not break what it counts. The board's folder is not made here, so a folder without a board gets nothing."""
    allowed = STATS.get(stat)
    if allowed is None or switched_off() or set(attrs) != set(allowed) or any(value not in allowed[key] for key, value in attrs.items()):
        return False
    line = (json.dumps({"stat": stat, "attrs": attrs, "n": n}, sort_keys=True) + "\n").encode("utf-8")
    try:
        path = day_file(board_dir, today())
        path.parent.mkdir(exist_ok=True)
        return append(path, line)
    except Exception:  # not only OSError: a lock helper that cannot load on this system must not break a board action either
        return False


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
                return False  # a lost count is fine, a board that waits for one is not
            time.sleep(0.001)
        with open(path, "ab", buffering=0) as file:
            file.write(line)
        board_platform.unlock(lock)
        return True


day_values_lock = threading.Lock()
day_values = {}  # board folder -> (day, {(stat, attributes): total}), for the two functions below: the day file is read once a day


def values_of_today(board_dir):
    """The caller holds day_values_lock."""
    day, held = today(), day_values.get(str(board_dir))
    if held is None or held[0] != day:
        held = day_values[str(board_dir)] = day, {(total["stat"], tuple(sorted(total["attrs"].items()))): total["value"] for total in day_totals(board_dir, day)}
    return held[1]


def count_once_a_day(board_dir, stat, **attrs):
    """Counts a stat with these attributes, unless it was counted today."""
    if switched_off():
        return
    with day_values_lock:
        values, key = values_of_today(board_dir), (stat, tuple(sorted(attrs.items())))
        if key not in values and count(board_dir, stat, **attrs):  # a line not written is tried again at the next call
            values[key] = 1


def count_day_maximum(board_dir, stat, value):
    """Keeps today's total of a stat without attributes at the largest value seen: adds only what is above it."""
    if switched_off():
        return
    with day_values_lock:
        values = values_of_today(board_dir)
        total = values.get((stat, ()), 0)
        if value > total and count(board_dir, stat, value - total):
            values[stat, ()] = value


def note_version(board_dir, version):
    """Counts a server start with another version than the start before."""
    if switched_off():
        return
    path = Path(board_dir) / FOLDER / "version"
    try:
        path.parent.mkdir(exist_ok=True)
        before = path.read_text(encoding="utf-8") if path.exists() else None
        if before != str(version):
            path.write_text(str(version), encoding="utf-8")
            if before is not None:
                count(board_dir, "rb.health.upgrades", event="version_changed")
    except OSError:
        pass


def doctor_run(board_dir, lines):
    """One count for each check that found a problem, or one for none."""
    failing = {entry["check"] if entry["check"] in DOCTOR_CHECKS else "other" for entry in lines if entry["state"] == "problem"}
    for check in sorted(failing) or ["none"]:
        count(board_dir, "rb.cli.doctor", check=check)


# The daily snapshot.

def bucket(value, steps, names):
    return names[sum(value >= step for step in steps)]


def done_after(card, talk, now):
    """The attributes of rb.card.done_after for a card that just became done, or None for a recurring card or a run's result card.
    `talk`: the card's transcript lines. The board keeps no creation time of its own, so the first line stands for it."""
    if card.get("repeat") or card.get("run"):
        return None
    ages = [seconds_since(line.get("at"), now) for line in talk]
    ages = [age for age in ages if age is not None and age >= 0]
    age = bucket(max(ages), (3600, 86400, 7 * 86400, 30 * 86400), DONE_AGES[:5]) if ages else "unknown"
    history = card.get("history") if isinstance(card.get("history"), list) else []
    decisions = sum(isinstance(line, dict) and bool(line.get("item")) for line in history)
    return {"age": age, "decisions": bucket(decisions, (1, 2, 5), DECISION_COUNTS)}


def seconds_since(text, now):
    try:
        return (now - datetime.fromisoformat(str(text).replace("Z", "+00:00"))).total_seconds()
    except (ValueError, TypeError):
        return None


def boards_on_machine(registry):
    """(boards registered, those with a server that runs). Only the process id of a board's server.json is read."""
    registered, running = 0, 0
    for path in Path(registry).glob("*.json"):
        try:
            project = Path(json.loads(path.read_text(encoding="utf-8"))["project"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        registered += 1
        try:
            pid = json.loads((project / ".claude" / "board" / "server.json").read_text(encoding="utf-8"))["pid"]
            running += 1 if board_platform.process_alive(pid) else 0
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return registered, running


def card_counts(cards):
    found = dict.fromkeys(CARD_STATES, 0)
    for data in cards:
        if data.get("archived"):
            found["on_ice" if board_cards.is_on_ice(data) else "archived"] += 1
            continue
        found[data.get("state") if data.get("state") in board_cards.STATES else "idle"] += 1
        found["child"] += 1 if data.get("parent") else 0
    return [("rb.snap.cards_by_state", n, {"state": state}) for state, n in found.items()]


def ask_counts(items, now):
    found = dict.fromkeys(AGES, 0)
    for data in items:
        age = seconds_since(data.get("at"), now)
        if data.get("status") == "open" and data.get("askedBy") not in ("you", "team") and age is not None:  # "team": a colleague's note or a wait
            found[bucket(age, AGE_STEPS, AGES)] += 1
    return [("rb.snap.open_asks", n, {"age": age}) for age, n in found.items()]


def feature_states(cards, meta, meters, team):
    repeats = [data["repeat"] for data in cards if not data.get("archived") and isinstance(data.get("repeat"), dict) and not data["repeat"].get("paused")]
    on = {"schedules": any(repeat.get("by") != "server" for repeat in repeats), "digest": any(repeat.get("by") == "server" for repeat in repeats),
          "phone": ((meta.get("mirror") or {}).get("data") or {}).get("wanted") is True, "meters": meters, "team": team}
    return [("rb.snap.features_on", 1, {"feature": feature, "value": "on" if on[feature] else "off"}) for feature in FEATURES]


def team_counts(members):
    """Nothing for a team of fewer than TEAM_MIN members, or with no roster. Who is how is said as a range, in `size`, with the value 1."""
    if not members or len(members) < TEAM_MIN:
        return []
    size = lambda n: bucket(n, (1, 6, 21), TEAM_SIZES)
    found = [("rb.snap.team_presence", 1, {"presence": presence, "size": size(sum(member.get("presence") == presence for member in members))}) for presence in PRESENCES]
    roles = {"admins": sum(bool(member.get("admin")) for member in members), "managers": sum(bool(member.get("manager")) for member in members),
             "members": sum(not member.get("admin") and not member.get("manager") for member in members)}
    found += [("rb.snap.team_roles", 1, {"role": role, "size": size(n)}) for role, n in roles.items()]
    zones = len({member.get("timeZone") for member in members if member.get("timeZone")})
    if zones:
        found.append(("rb.snap.team_timezones", 1, {"size": bucket(zones, (2, 3, 6), ZONE_COUNTS)}))
    return found


def version_counts():
    family = {"darwin": "mac", "win32": "windows"}.get(sys.platform, "linux" if sys.platform.startswith("linux") else "other")
    python = str(sys.version_info[0]) + "." + str(sys.version_info[1])
    return [("rb.snap.version", 1, {"os": family, "python": python if python in PYTHONS else "other"})]


def meters_on(at, now):
    """Whether the newest meter file, written `at`, is recent enough for the meters to count as on."""
    age = seconds_since(at, now)
    return age is not None and age < METERS_FRESH_SECONDS


def snapshot_counts(now, docs, sessions, tabs, boards, meters, team, members):
    """(stat, n, attrs) of how the board stands. `docs`: the store's streams, items, talk and meta by id;
    `sessions`: (agent, listening) of each session; `boards`: boards_on_machine; `members`: the team's roster, or None."""
    cards = [doc["data"] for doc in docs["streams"].values()]
    found = card_counts(cards) + ask_counts([doc["data"] for doc in docs["items"].values()], now)
    sizes = {"cards": len(cards), "items": len(docs["items"]), "talk": len(docs["talk"])}
    found += [("rb.snap.board_size", 1, {"what": what, "size": bucket(n, SIZE_STEPS[what], SIZE_NAMES[what])}) for what, n in sizes.items()]
    found += feature_states(cards, docs["meta"], meters, team)
    found += [("rb.snap.sessions", 1, {"agent": agent_name(name), "listening": "yes" if listening else "no"}) for name, listening in sessions]
    found.append(("rb.snap.tabs", 1, {"size": bucket(tabs, (1, 3, 6), TAB_SIZES)}))
    found += [("rb.snap.boards_on_machine", 1, {"which": which, "size": bucket(n, (2, 4, 8), BOARD_COUNTS)})
              for which, n in zip(("registered", "running"), boards)]
    return found + version_counts() + team_counts(members)


def snapshot_due(board_dir):
    return not switched_off() and not (Path(board_dir) / FOLDER / ("snapshot-" + today())).exists()


def snapshot(board_dir, **inputs):
    """Writes how the board stands (snapshot_counts) once per UTC day. The marker is written before the lines: when it cannot be written,
    nothing is, and the next try does not add the same lines again."""
    if not snapshot_due(board_dir):
        return
    now = datetime.now(timezone.utc)
    found = snapshot_counts(now, **inputs)
    marker = Path(board_dir) / FOLDER / ("snapshot-" + today())
    marker.parent.mkdir(exist_ok=True)
    marker.touch()
    for stat, n, attrs in found:
        if n:
            count(board_dir, stat, n, **attrs)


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
        for marker in (Path(board_dir) / FOLDER).glob("snapshot-????-??-??"):
            if marker.name[len("snapshot-"):] < oldest:
                marker.unlink()
    except OSError:
        pass
