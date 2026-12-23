"""The day the agent's sign-in ends, for the page's reminder.

Once a day at most, for all of the person's boards together, the board's server asks the agent (agent_claude.sign_in_ends runs
`claude auth status --text`) and keeps one line of the answer: until when the sign-in holds. The other lines name the account
and are never kept. sign_in.json in the river-board folder holds {checkedAt, from, until, words}: the first and the last day
the agent names, and its words. An answer without the line keeps no day, and the page says nothing.

It is looked up only while a page is open, on a thread of its own. RIVER_BOARD_SIGN_IN_CHECK=off turns it off."""

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone

import agent
import board_platform
import board_updates
from board_doctor import parse_time

FILE = "sign_in.json"
VARIABLE = "RIVER_BOARD_SIGN_IN_CHECK"
CHECK_EVERY = timedelta(days=1)
REMIND_BEFORE = timedelta(days=3)
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

asking = threading.Lock()  # one check at a time


def days_of(words, today):
    """(the first, the last) day in the agent's words, as "2027-01-19". "any day now, by ..." starts today."""
    days = sorted(set(DAY.findall(words or "")))
    if not days:
        return None, None
    return (today if "any day" in words else days[0]), days[-1]


def ask(now):
    """Asks the agent and keeps the answer. The time is written first, so that a check that hangs or ends with the server
    still counts as the day's one."""
    path = board_updates.folder() / FILE
    try:
        kept = {"checkedAt": board_updates.stamp(now)}
        write(path, kept)
        words = agent.current().sign_in_ends()
        first, last = days_of(words, now.strftime("%Y-%m-%d"))
        if last:
            write(path, dict(kept, words=words, **{"from": first, "until": last}))
    except OSError:
        pass
    finally:
        asking.release()


def write(path, kept):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    temporary.write_text(json.dumps(kept), encoding="utf-8")
    board_platform.replace(temporary, path)


def reminder(now=None, wait=False):
    """{from, until} when the sign-in may end within REMIND_BEFORE or is ending, else None. Starts the day's check when it is
    due; `wait` waits for it, for the tests."""
    if os.environ.get(VARIABLE) == "off" or not hasattr(agent.current(), "sign_in_ends"):
        return None
    now = now or datetime.now(timezone.utc)
    kept = board_updates.read_json(board_updates.folder() / FILE)
    kept = kept if isinstance(kept, dict) else {}
    checked = parse_time(kept.get("checkedAt"))
    if (checked is None or now - checked > CHECK_EVERY) and asking.acquire(blocking=False):
        thread = threading.Thread(target=ask, args=(now,), daemon=True)
        thread.start()
        if wait:
            thread.join()
            kept = board_updates.read_json(board_updates.folder() / FILE) or {}
    first, last = kept.get("from"), kept.get("until")
    if not (isinstance(first, str) and isinstance(last, str)):
        return None
    today = now.strftime("%Y-%m-%d")
    return {"from": first, "until": last} if (now + REMIND_BEFORE).strftime("%Y-%m-%d") >= first and today <= last else None
