"""The part of the usage statistics that sends: the daily counts of board_stats.py go to a statistics server, once the person
says yes and gives the server's line, <address>#<token>.

The choice and the line are one per machine, in stats.json of river-board's own folder (river_board_folder), which is never
shared or mirrored. The token is kept there alone: no route gives it out. What was sent is kept per board, in
<project>/.claude/board/stats/sent.json, beside the board's random id for the server, in `install`.

The server's thread (send_loop) sends one request for each complete day (before today, UTC) that is not sent yet, oldest first.
A server that cannot be reached is tried again after 1, 2, 4, 8 and then every 24 hours, without a word. One that refuses (4xx)
is tried at the same times, and the page says why. With RIVER_BOARD_TELEMETRY=off or DO_NOT_TRACK=1 nothing is sent and nothing
is asked. A day is stored only when the answer is the collector's own, a JSON object: the 200 of a sign-in page does not count.
A redirect is not followed: it would take the token elsewhere. The choice and the line are read again before each day, so a
no stops what was not sent yet.
"""

import contextlib
import http.client
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import agent_claude
import board_platform
import board_stats
from board_cards import Refused
from board_team import private_write, read_file

CHOICES_FILE = "stats.json"
SENT_FILE = "sent.json"
INSTALL_FILE = "install"
WAKE_SECONDS = 600
TIMEOUT_SECONDS = 10
ANSWER_BYTES = 65536  # more than any answer of a collector
RETRY_HOURS = (1, 2, 4, 8, 24)  # after the first failure in a row, the second, and so on; the last one from then on
ASK_AGAIN = timedelta(days=7)
ASK_AGAIN_AFTER_NO = timedelta(days=30)
SENT_KEPT_DAYS = 31
LOCK_SECONDS = 5  # how long a change waits for the one of another board


def utc_now():
    return datetime.now(timezone.utc)


def moment(text):
    return datetime.fromisoformat(text) if text else None


# The line

def parse_line(line):
    """(url, token, host) of <http or https address>#<token>. ValueError says what is wrong, without repeating the line."""
    url, _, token = line.strip().partition("#")
    if not token or not all("!" <= letter <= "~" for letter in token):
        raise ValueError("the line is <address>#<token>, without spaces")
    try:
        parts = urlsplit(url)
        parts.port  # raises when the port is no number
    except ValueError:
        raise ValueError("the address cannot be read") from None
    plain = all("!" <= letter <= "~" for letter in url)
    if not plain or parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None or parts.query:
        raise ValueError("the address is http://host or https://host, with a port and a path if it has one")
    return url.rstrip("/"), token, parts.netloc


def server_of(choices):
    """parse_line of the stored line, or None when there is none that can be read."""
    try:
        return parse_line(choices["line"])
    except ValueError:
        return None


# The machine's choice

def choices_path():
    return agent_claude.river_board_folder() / CHOICES_FILE


def read_choices():
    choices = {"choice": None, "line": "", "lineAt": None, "answeredAt": None, "dismissedAt": None}
    stored = read_file(choices_path(), {})
    if isinstance(stored, dict):
        choices.update(stored)
    return choices


@contextlib.contextmanager
def choices_locked():
    """The one lock of stats.json for all board servers of the machine, to be held from the read to the write: they would else
    undo each other's changes, and share the temporary file."""
    choices_path().parent.mkdir(parents=True, exist_ok=True)
    with open(choices_path().with_name(CHOICES_FILE + ".lock"), "ab") as lock:
        deadline = time.monotonic() + LOCK_SECONDS
        while not board_platform.lock_exclusive(lock):
            if time.monotonic() >= deadline:
                raise Refused(503, "another board is writing the choice: try again")
            time.sleep(0.01)
        try:
            yield
        finally:
            board_platform.unlock(lock)


def last_answer(choices):
    """When the person last answered or closed the question, or None."""
    return max((moment(choices[key]) for key in ("answeredAt", "dismissedAt") if choices[key]), default=None)


def ask_now(choices, now):
    """Whether the time to ask has come: never after a yes with a line, monthly after a no, else weekly."""
    if choices["choice"] == "yes" and server_of(choices):
        return False
    last = last_answer(choices)
    pause = ASK_AGAIN_AFTER_NO if choices["choice"] == "no" else ASK_AGAIN
    return last is None or now - last >= pause


# The routes

def status(board_dir, now=None):
    """What GET /api/statistics answers. The token is not in it."""
    now = now or utc_now()
    switched_off = board_stats.switched_off()
    choices = read_choices()
    ask = not switched_off and ask_now(choices, now)
    server = server_of(choices)
    refused = None
    if not switched_off and choices["choice"] == "yes" and server:
        refused = read_sent(board_dir, choices["lineAt"])["refused"]
    if refused:
        refused = dict(refused, reason=reason_of(refused["code"]))
    return {"choice": choices["choice"], "lineSet": bool(server), "host": server[2] if server else "",
            "switchedOff": switched_off, "askNow": ask, "refused": refused}


def change(board_dir, body, now=None):
    """POST /api/statistics: {choice: "yes" or "no"}, {line: "<address>#<token>", or "" for none}, {dismiss: true}, or
    several of them. Answers as status does."""
    now = now or utc_now()
    choice, line, dismiss = body.get("choice"), body.get("line"), body.get("dismiss")
    if (choice not in (None, "yes", "no") or not (line is None or isinstance(line, str)) or not (dismiss is None or dismiss is True)
            or (choice, line, dismiss) == (None, None, None)):
        raise Refused(400, "statistics takes {choice: yes or no}, {line: address#token} or {dismiss: true}")
    if line is not None:
        line = line.strip()
        if line:
            try:
                parse_line(line)
            except ValueError as error:
                raise Refused(400, str(error))
    with choices_locked():
        choices = read_choices()
        if choice:
            choices.update(choice=choice, answeredAt=now.isoformat())
        if line is not None and line != choices["line"]:
            choices.update(line=line, lineAt=now.isoformat())
        if dismiss:
            choices["dismissedAt"] = now.isoformat()
        private_write(choices_path(), choices)
    return status(board_dir, now)


# What this board sent

def sent_path(board_dir):
    return Path(board_dir) / board_stats.FOLDER / SENT_FILE


def read_sent(board_dir, line_at):
    """What this board sent. The failures and the refusal under an earlier line (`line_at` is when the line last changed)
    are forgotten."""
    sent = {"days": {}, "failures": 0, "nextTryAt": None, "refused": None, "lineAt": None}
    stored = read_file(sent_path(board_dir), {})
    if isinstance(stored, dict):
        sent.update(stored)
    if sent["lineAt"] != line_at:
        sent.update(lineAt=line_at, failures=0, nextTryAt=None, refused=None)
    return sent


def write_sent(board_dir, sent, now):
    oldest = (now - timedelta(days=SENT_KEPT_DAYS)).date().isoformat()
    sent["days"] = {day: at for day, at in sent["days"].items() if day >= oldest}
    private_write(sent_path(board_dir), sent)


def install_id(board_dir):
    """This board's random id for the server, made at its first send. Per board, not per machine: two boards of one machine
    would else replace each other's counts."""
    path = Path(board_dir) / board_stats.FOLDER / INSTALL_FILE
    try:
        found = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        found = ""
    if not found:
        found = secrets.token_hex(16)
        path.write_text(found + "\n", encoding="ascii")
    return found


def unsent_days(board_dir, sent_days, now):
    """The complete days with a counter file that are not sent, oldest first, as far back as the counter files are kept."""
    today = now.astimezone(timezone.utc).date()
    oldest = today - timedelta(days=board_stats.KEEP_DAYS)
    days = []
    for path in (Path(board_dir) / board_stats.FOLDER).glob("????-??-??.jsonl"):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if oldest <= day < today and path.stem not in sent_days:
            days.append(path.stem)
    return sorted(days)


# The request

def unix_nanos(when):
    return str(int(when.timestamp() * 1_000_000) * 1000)


def attribute(key, value):
    return {"key": key, "value": {"intValue": str(value)} if isinstance(value, int) else {"stringValue": value}}


def payload(day, totals, install, team, version, now):
    """The OTLP/HTTP JSON body of one day: a sum metric for each stat, a data point for each set of its attributes."""
    start = unix_nanos(datetime.fromisoformat(day).replace(tzinfo=timezone.utc))
    points = {}
    for total in totals:
        attributes = [attribute("day", day)] + [attribute(key, value) for key, value in sorted(total["attrs"].items())]
        points.setdefault(total["stat"], []).append(
            {"attributes": attributes, "startTimeUnixNano": start, "timeUnixNano": unix_nanos(now), "asInt": str(total["value"])})
    metrics = [{"name": stat, "sum": {"aggregationTemporality": 1, "isMonotonic": True, "dataPoints": of_stat}}
               for stat, of_stat in points.items()]
    resource = {"service.name": "river-board", "rb.install": install, "rb.team": team, "rb.version": version}
    return {"resourceMetrics": [{"resource": {"attributes": [attribute(key, value) for key, value in resource.items()]},
                                 "scopeMetrics": [{"scope": {"name": "river-board"}, "metrics": metrics}]}]}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *arguments):
        return None


def from_collector(response):
    """Whether a 2xx answer is the collector's own: a JSON object, said to be JSON. A sign-in page or the like is not."""
    if response.headers.get_content_type() != "application/json":
        return False
    try:
        return isinstance(json.loads(response.read(ANSWER_BYTES)), dict)
    except ValueError:
        return False


def post(url, token, body):
    """200 when the collector stored the day, the status code of a server that refused or failed, or None when no collector
    answered."""
    request = urllib.request.Request(url + "/v1/metrics", data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT_SECONDS) as response:
            return 200 if from_collector(response) else None
    except urllib.error.HTTPError as error:
        error.close()
        return error.code
    except (OSError, http.client.HTTPException, ValueError):
        return None


def reason_of(code):
    if code in (401, 403):
        return "the server refused the token"
    return "wrong address" if code == 404 else "the server answered " + str(code)


def note_failure(sent, code, now):
    """Sets when to try again, and for a refusal what the page says. Any other failure leaves an earlier refusal in place."""
    sent["failures"] += 1
    hours = RETRY_HOURS[min(sent["failures"], len(RETRY_HOURS)) - 1]
    sent["nextTryAt"] = (now + timedelta(hours=hours)).isoformat()
    if code is not None and 400 <= code < 500:
        sent["refused"] = {"code": code, "at": now.isoformat()}


# Sending

def send_due(board_dir, team_key, version, now=None):
    """Sends what is due, after a yes and with a line: one request for each complete day not sent yet, oldest first, up to the
    first that is not stored. A day without counts is marked sent without a request."""
    now = now or utc_now()
    choices = read_choices()
    server = server_of(choices)
    if board_stats.switched_off() or choices["choice"] != "yes" or not server:
        return
    sent = read_sent(board_dir, choices["lineAt"])
    if sent["nextTryAt"] and now < moment(sent["nextTryAt"]):
        return
    url, token, _ = server
    for day in unsent_days(board_dir, sent["days"], now):
        current = read_choices()
        if current["choice"] != "yes" or current["line"] != choices["line"]:
            return  # the person said no, or gave another line, while the days before were sent
        totals = board_stats.day_totals(board_dir, day)
        if totals:
            code = post(url, token, payload(day, totals, install_id(board_dir), team_key() or "", version or "", now))
            if code != 200:
                note_failure(sent, code, now)
                write_sent(board_dir, sent, now)
                return
            sent.update(failures=0, nextTryAt=None, refused=None)
        sent["days"][day] = now.isoformat()
        write_sent(board_dir, sent, now)


def send_loop(board_dir, team_key, version):
    """The server's thread: send_due at the start and then every WAKE_SECONDS."""
    while True:
        try:
            send_due(board_dir, team_key, version)
        except Exception as error:
            print("The usage statistics were not sent: " + repr(error), file=sys.stderr, flush=True)
        time.sleep(WAKE_SECONDS)
