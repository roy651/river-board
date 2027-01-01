"""The session's side of the board: reads and writes through the board's local server, waits for replies, and does
the board's clerk work without a model.

Usage: python3 board.py [--project <folder>] <command> ...

  start [--link] [--new-key]    start the server when it is not running, and open the page when no page is open. --link
                                prints an address that opens the board in any browser of this computer, once and within
                                two minutes; --new-key ends the keys of all browsers that open this board
  get <collection> <id>         one document as {"id", "data", "version"}. This and every other command shows a teammate's words only
                                once the person passed them on (board_passed.py)
  read <card>                   a card as one text of at most 9,000 characters, for a session that takes it up: how it stands, its Summary, its
                                History, the open asks with their ids, the last ten chat lines and the files it names. <card> is its id or its label
  list <collection>             every document of a collection, one per line
  query <collection> [field=value ...]
                                the documents whose fields equal the values (a value is read as JSON when it can be)
  set <collection> <id> (--data <json> | --file <path>) [--if-version <n>]
  update <collection> <id> (--data <json> | --file <path>) [--if-version <n>]
                                an update merges nested objects; --if-version refuses the write when the document moved on.
                                The answer for an item also gives its readable id as "ask" (W20.10-D23). `get`,
                                `update`, `push-text`, a batch's updates and deletes and the `item` of a transcript
                                line take the readable id too. `set` refuses one: it would replace that ask
  batch <writes.json>           a list of {"op": "set" | "update" | "delete", "collection", "doc_id", "data" or
                                "file_path", "if_version"}, written all or nothing
  wait --session <name>         ends when a reply waits, a parked card falls due, a blocked card's nudge date comes, or
                                a recurring card's run is past its timeout, on a card that session owns, and prints
                                them; the home session's waiter
                                also ends for a requested overview, for each new team note or answer not pushed yet (an open
                                item askedBy team with pushedAt null; the line says who wrote, and no word of it), for asks of agents the board runs that nobody
                                pushed (board_agent_asks.py), and when a read of the phone page is due (see board_phone.py), for
                                which it writes meta/mirror.pollHandled, and once for each limit about to be used up, where the
                                person ticked that for the phone (board_usage.py)
  status [--session <name>]     open and answered items per owned card, parked cards with their due time, stale
                                cards, cards without a number
  new-card <id> <title> [--area <name>] [--owner <name>] [--parent <id>]
                                makes a card with the next card number, in the own area of the session that runs the
                                command (--owner names another), or in the area --area names, whose session then owns
                                it; with --parent, a result card numbered under that card (W<n>.<k>), in the parent's
                                area and of its session unless --area or --owner says otherwise
  move-under <id> <parent id>   moves a card under another card: it takes the parent's number and the next sub
                                (W57 becomes W20.7), keeps its old label as formerNo, and its children move with it
  move-out <id>                 moves a card out one level: under its grandparent, or to the top with its old number
                                back (W20.7 that was W57 becomes W57) or the next number; its children move with it
  block <card> --by <card | ask> [--note <text>]
                                blocks a card until another card of this board is finished (W20.10) or an ask closes
                                (W20.10-A11). It then goes on by itself: state running, and its session's waiter ends
  unblock <card>                takes that block, or a plain `blocked`, off again: the card is idle
  finish <card> --text <text>   the card's work is done: it asks the person with one button, Read, which makes it done.
                                No other command of a session sets a card to done, but for set, update and batch with
                                --person-said-so, when the person asked in the chat to close the card
  reopen <card>                 opens a done or archived card again (idle), or takes one out of the backlog, when the person said so
  backlog <card>                puts an idle or a parked card into the person's own backlog, when the person said so (ice does the same)
  next-due <id>                 for a recurring card: {"stream", "due" (the next run strictly after now, ISO UTC),
                                "missed" (runs that fell between the card's due and now), "duringRun" (runs that fell
                                due since the run marked running started), "running" (null, "alive" or "dead": a run
                                marked running past its timeout)}
  check [--session <name>]      the checks of the skill's "Before a report" that need no judgement
  digest [--since <ISO>] [--format md|json]
                                the board's digest (see board_digest.py); --since defaults to the last digest, else 24 h ago
  snapshot                      writes open.md, archived.md and snapshot.json into .claude/board/; the last holds everything, for restore
  mirror [--off] [--slug <slug>] [--record <file> ...]
                                plans the database writes of the phone page on claude.ai (the page --slug names, else
                                meta/mirror.slug) and prints the plan, {"ops", "cards", "asks", "changed", "slug",
                                "read", "shellVersion"}, "republish" or "newPage" when the page's shell is older than
                                the plugin's, and "migrate" for an old HTML copy (a JSON list of such plans past 50
                                ops); --off plans the switched-off page, or for an old HTML copy writes its
                                switched-off page to .claude/board/mirror/index.html; --record stores what db_write
                                returned, or what db_list found ({"collection", "docs"}, several files taken
                                together), in .claude/board/mirror/state.json, kept per slug. It never writes to
                                claude.ai and, without --session, never writes the board
  mirror --session <home> --replies <file | none> [--paste <file>] [--read-mode <mode>] [--off]
                                a read of the phone page by the home session: imports the replies db_query listed
                                (and the lines of a pasted Send now block), writes meta/mirror.polledAt, and prints
                                the plan that marks them received and writes copy/poll, then one line of counts
  wait --phone                  the waiter of the helper, the small Claude session that reads the phone page: imports its
                                last read, then ends when the next one is due (see board_phone_helper.py)
  phone-helper start | status | stop
                                starts that session with `claude --bg`, unless one runs, says how it does, or ends it
                                (`hook` is for its own hooks)
  mirror --session <home> --poll-error <reason>
                                notes a read of the phone page that failed, in meta/mirror.pollError
  push-text [--session <name>] [--card <id> ...] <item id> ...
                                the one line to push to the person's phone for these new asks (or, with none, for
                                these cards done, results or due, as meta/settings.pushKinds allows), with the phone
                                page's link, or nothing; stamps pushedAt on the team notes among them, so the waiter
                                does not wake for them again, and meta/mirror.pushAt for an ask push while the page
                                is published (and polledAt, run by the home session)
  push-text --quota <agent>:<window>
                                the one line for a limit about to be used up, or nothing where the person did not tick it
  push-text --named             the one line that somebody named the person in a discussion of the team, or that their agent answered them
                                on one, or nothing when they have seen it. It says who, and no word of it
  restore <snapshot.json>       loads a snapshot into a board that has no cards and no items
  meters-setup [--undo] [--yes] [--hook]
                                makes the status line feed the board's meters (see "Session meters" in the skill);
                                --undo puts the previous status line back; --hook is the plugin's SessionStart hook
  team join <link> [--tz <zone>]
                                joins the team of a hub (see river_hub.py) with a one-time invite link; on a team
                                that shares by default, nothing is shared until the person answers on the team's tab
                                (or with team share)
  team leave                    leaves the team; when the hub does not answer, the leave waits for it ("pending")
  team share --new-only | --all
                                answers the sharing question: --new-only makes every card that is there private
                                (again later: but for those the person made public since),
                                --all shares every card that is not private
  team visibility public|private
                                whether the team sees a card nobody made public or private (admin only, through the hub)
  team send --to <id,id | all> --text <text> [--fyi] [--card <id>] [--no-track] [--title <title>]
            [--expects answer|done|read]
                                a note to teammates. The card --card names waits for the answers unless --fyi or --no-track; without a
                                card the note gets a small private one on the team's tab, named --title. --expects says when the wait ends: at an
                                answer (the default), when it is marked done, or never begins (read: the note is then an FYI)
  doctor [--session <name>] [--agent claude|codex|bob|antigravity]
                                whether this session's agent is wired up to the board: one line per check (agent,
                                hooks installed, session-start and end-of-turn hooks seen, server, waiter, Explain),
                                each problem with its fix; exits 1 on a problem. It starts no server. --agent
                                checks that agent instead of the one running this session
  init [--agent claude|codex|bob|antigravity|all] [--yes] [--undo]
                                connects the agents installed here: says Claude Code's plugin install command, and
                                for Codex adds river-board's hooks to its hooks file and links the skill, for IBM Bob
                                writes river-board's plugin folder, for Antigravity one in this project, each change shown first and made only with --yes;
                                --undo puts them back (for --agent's agent only, else every agent). Then runs doctor
  work add <card> --repo <path> --subject <text>
                                records a commit command handed to the person: its subject, exactly as in the command
  work note <card> [--review <text>] [--tests <text>]
                                records a review's result, a test run's, or both
  work sync                     looks for the handed commits in their repositories now (the server does it every 10
                                minutes) and prints {"matched", "notFound", "open", "failed"}
  work backfill                 once: records the commit commands already in the board's items and talk lines, then
                                syncs; run again it adds nothing
  overview-input --since today|7d
                                the cards that changed, as one JSON of at most 40 KB, to write the overview from
  overview-save <file> [--session <name>]
                                stores the written overview, which answers the request (see "Written overview" in the
                                skill)
  boards                        the other boards of this user on this machine, one JSON line each
  sessions                      one line per session name of this board, the home session first: the conversation
                                behind it last (the session record, .claude/board/sessions.json), its agent, whether
                                its waiter listens or when it was last heard, its folder, and the command that
                                resumes the conversation
  join <folder> --session <name>
                                makes this folder work on the board of <folder>, as the session <name>

The project folder is the one --project names, else the nearest folder that holds .claude/board.json, the current
folder first and then its parents (as git finds a repository). Inside the home folder the search stops at the home
folder; outside it, it goes up to /. A symlinked folder is searched by its real path. With no such folder, every
command but meters-setup, boards, join, doctor and init refuses, and starts no server and creates nothing. boards,
join, doctor, init and meters-setup work on the current folder, or the one --project names. In a folder that joined another folder's board,
every command but meters-setup works on that board. Every command but meters-setup, boards, join, mirror and
push-text starts the server when it is not running, and restarts it when it runs an older version of the plugin.
mirror without --session reads the data files only. mirror with --session and push-text write through the server,
and start it like every other command when they write.
In an IBM Bob shell, status, check, push-text and new-card (without --parent) with no --session or --owner work as the
session bob, not as the home session (see agent_session; $RIVER_BOARD_SESSION names another).

The session record checks the folder's board. When no --project is given and the agent gives this conversation's id,
every command but meters-setup, boards, join, doctor and init first reads, from the disk of each registered board,
which boards record the id (in sessions.json or claude_ids.json). When the folder's board is not one of them and
another is, the command ends with exit code 5 and prints the --project command for both. When no folder holds a
pointer, the command works on the one board that records the id, and says so on stderr; with several it lists them
and ends with exit code 1.
"""

import argparse
import contextlib
import functools
import http.client
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

BEGIN_AGAIN_SECONDS = float(os.environ.get("RIVER_BOARD_BEGIN_AGAIN_SECONDS", 5))
SECOND_TRY = "RIVER_BOARD_SECOND_TRY"   # set for the second try of a waiter alone


def begin_again(kind, error, trace):
    """A waiter that starts in the middle of an update can find new files of the plugin beside old ones, so that they do not load together. It waits some
    seconds and starts once more, in its own place: its session goes on waiting for the same command. The second time the error shows as it is."""
    if "wait" not in sys.argv[1:] or os.environ.get(SECOND_TRY) or not issubclass(kind, (ImportError, AttributeError, NameError, SyntaxError)):
        sys.__excepthook__(kind, error, trace)
        return
    time.sleep(BEGIN_AGAIN_SECONDS)
    os.environ[SECOND_TRY] = "1"
    command = [sys.executable, *sys.argv]
    if os.name == "nt":   # an exec there ends this process at once, and the session would take the waiter for ended
        import subprocess
        os._exit(subprocess.run(command).returncode)
    os.execv(sys.executable, command)


if __name__ == "__main__":
    sys.excepthook = begin_again   # until everything below is loaded

import agent
import board_areas
import board_ask
import board_doctor
import board_history
import board_hooks
import board_items
import board_keep
import board_knowledge
import board_skills
import board_stats
import board_notes
import board_offers
import board_overview
import board_phone
import board_phone_helper
import board_platform
import board_push
import board_read
import board_agent_asks
import board_results
import board_share
import board_shared
import board_updates
import board_usage
import board_waits
import mirror
import snapshot
from board_cards import Refused, is_on_ice, last_sub_write, move_out_writes, move_under_writes, next_sub, parse_time, state_problem
from board_items import unseen
from board_server import ATTACHMENT_NAME, highest_install, parkable, plugin_version, registry_dir

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python before 3.9
    ZoneInfo = None

if __name__ == "__main__":
    sys.excepthook = sys.__excepthook__
    os.environ.pop(SECOND_TRY, None)   # not for what this one starts

HERE = Path(__file__).resolve().parent
STREAM_TIMEOUT = 30       # seconds without a line from the server, pings included, before the waiter reconnects
DUE_MARGIN = 0.1          # seconds the waiter reads past a due time, so the card counts as due when the read ends
NAME_TAKEN_SECONDS = float(os.environ.get("RIVER_BOARD_NAME_TAKEN_SECONDS", 15))  # a dead session's waiter holds its name until the server's next ping, up to 10 s
RECONNECT_SECONDS = float(os.environ.get("RIVER_BOARD_RECONNECT_SECONDS", 2))  # the waiter's pause before it starts a vanished server again
STOP_SECONDS = 12   # longer than an agent the server ends may take (AppServerClient.END_SECONDS)
STALE_AFTER = timedelta(hours=24)
BLOCKED_STALE_AFTER = timedelta(days=7)  # a blocked card with no change this long: nudge or unblock
BLOCK_LINES_MAX = 30
P_BLOCK_CHARS_MAX = 400         # a p block longer than this reads as a wall of text: the write and check name it
UNBROKEN_TEXT_CHARS_MAX = 600   # an item's answer or a transcript line longer than this with no line break, the same
LINES_BEHIND_MAX = 5      # Claude's transcript lines after the last write of a card's blocks before check reports it
# A `resume` line written in the same batch that takes a card out of parking carries the session's time, which comes
# before the server's `unparkedAt` stamp. A line up to this long before the stamp still counts.
RESUME_MARGIN = timedelta(minutes=5)
STATUS_LINES_MAX = 40
SAID_DONE_FOR = timedelta(days=7)  # how long status names a card the person marked done, and at most how many
SAID_DONE_MOST = 10
COMPACT_MAX_AGE = timedelta(minutes=30)  # a compact request older than this is not acted on
# The times a session writes as text, which the page and the waiter compare with the clock (see correct_future_times).
SESSION_TIMES = ("at", "updatedAt", "seenAt", "handledAt")
FUTURE_MARGIN = timedelta(minutes=2)  # a session time further ahead of the clock than this is replaced with the clock
# A recurring card's run still marked running after twice its period, kept between these bounds, counts as dead.
RUN_TIMEOUT_MIN = timedelta(hours=1)
RUN_TIMEOUT_MAX = timedelta(hours=6)
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]  # repeat.day 0 to 6
TYPING_HOLD = timedelta(minutes=3)       # after a prompt the person typed, the home session is not woken to read the phone page
SESSION_VARIABLE = "RIVER_BOARD_SESSION"  # in a Bob shell, the session name board.py works as (see agent_session)
NOT_ITS_BOARD = 5         # the exit code of a command whose folder finds a board this conversation is not recorded on


# The server.

def board_dir(project):
    return project / ".claude" / "board"


def read_server_file(project):
    """{port, pid, token} and `file`, where they stand, or None."""
    path = board_dir(project) / "server.json"
    try:
        server = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return dict(server, file=str(path)) if isinstance(server, dict) else None


def has_new_token(server):
    """Whether the board has another token since `server` was read, as after `start --new-key`. `server` has it then."""
    try:
        fresh = json.loads(Path(server["file"]).read_text(encoding="utf-8"))
        if fresh["token"] == server["token"]:
            return False
        server.update(fresh)
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def request(server, method, path, body=None, timeout=30):
    connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=timeout)
    headers = {"X-Board-Token": server["token"], "Content-Type": "application/json"}
    connection.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
    response = connection.getresponse()
    answer = json.loads(response.read() or b"{}")
    connection.close()
    if response.status == 403 and answer.get("error") == "wrong token" and has_new_token(server):
        return request(server, method, path, body, timeout)
    return response.status, answer


def ping(server):
    """The server's answer to a ping, or None when it does not answer."""
    try:
        status, answer = request(server, "GET", "/api/ping", timeout=2)
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return answer if status == 200 else None


def version_tuple(text):
    try:
        return tuple(int(part) for part in text.split("."))
    except (AttributeError, ValueError):
        return None


def older_than_plugin(ping_answer):
    """True when the running server's version is below this plugin's. A ping with no version comes from a server
    older than versions in the ping. An unreadable version on either side counts as not older."""
    mine = version_tuple(plugin_version())
    if mine is None:
        return False
    if "version" not in ping_answer:
        return True
    theirs = version_tuple(ping_answer["version"])
    return theirs is not None and theirs < mine


def key_for_browser(server, with_file):
    """A key that opens the board in a browser, once: {key, file} (board_door.py). None from a server that has none, as one from before 0.60.0."""
    try:
        status, answer = request(server, "POST", "/api/key", {"file": with_file}, timeout=5)
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return answer if status == 200 else None


def with_key(server, url):
    """The board's address with such a key."""
    way = key_for_browser(server, with_file=False)
    return url + "#key=" + way["key"] if way else url


def lock_free(project):
    with open(board_dir(project) / "server.lock", "a") as lock:
        if not board_platform.lock_exclusive(lock):
            return False
        board_platform.unlock(lock)
        return True


def ask_to_stop(server):
    """Asks the server to stop between two writes. True when it took the request, or when nothing listens any more
    (the connection is refused, or closed before the answer: another command stopped it first). False when the server
    answering on that address is another process. None when it does not know the request (a server older than
    0.20.0) or does not answer in time."""
    try:
        status, _ = request(server, "POST", "/api/stop", {"pid": server["pid"]}, timeout=5)
    except (ConnectionRefusedError, ConnectionResetError):
        return True  # RemoteDisconnected, a closed connection before the answer, is a ConnectionResetError
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return {200: True, 409: False}.get(status)


def stop_server(project, server):
    """Stops a server that has just answered the ping, and waits until it no longer answers and its lock is free.
    Another command may replace the server in the meantime: a server that answers and is not older ends the wait.
    A server that does not know the stop request is ended from outside: with SIGTERM on POSIX, which it handles
    between two writes, and with taskkill on Windows."""
    if ask_to_stop(server) is None:
        board_platform.terminate(server["pid"])
    for _ in range(STOP_SECONDS * 10):
        time.sleep(0.1)
        answer = ping(server)
        if answer is not None and not older_than_plugin(answer):
            return
        if answer is None and lock_free(project):
            return
    sys.exit("The old board server (pid " + str(server["pid"]) + ") did not stop within " + str(STOP_SECONDS) + " seconds. Stop it and run the command again.")


def server_script(project):
    """The board_server.py a command starts: the installed copy's when the highest install that reaches this project
    (board_server.highest_install) is newer than this code, by the version in the copy's own plugin.json, and its file
    is there; else this code's own. So a waiter that outlived an update starts the updated server, and a development
    copy newer than the install keeps its own (starting the installed one there would have older_than_plugin stop it
    again at every command). A copy whose plugin.json is missing or unreadable is not started."""
    install = highest_install(project)
    if not install or not isinstance(install[1].get("installPath"), str):
        return HERE / "board_server.py"
    copy = Path(install[1]["installPath"])
    try:
        installed = version_tuple(json.loads((copy / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version"))
    except (OSError, ValueError, AttributeError):
        installed = None
    mine = version_tuple(plugin_version())
    script = copy / "skills" / "board" / "board_server.py"
    if installed is not None and (mine is None or installed > mine) and script.is_file():
        return script
    return HERE / "board_server.py"


def connect(project):
    """The running server's port and token. Starts the server when none answers (the newer of this code's and the
    installed copy's, see server_script), and replaces a running server older than this plugin."""
    server = read_server_file(project)
    running = ping(server) if server else None
    if running is not None and not older_than_plugin(running):
        return server
    if running is not None:
        stop_server(project, server)
    blocked = getattr(agent.current(), "sandbox_blocks", lambda: "")()
    if blocked:
        sys.exit(blocked)
    board_dir(project).mkdir(parents=True, exist_ok=True)
    log = open(board_dir(project) / "server.log", "a")
    board_platform.spawn_detached([sys.executable, str(server_script(project)), "--project", str(project)], log)
    for _ in range(50):
        time.sleep(0.1)
        server = read_server_file(project)
        started = ping(server) if server else None
        if started is not None:
            if running is not None:
                print("Restarted the board server: version " + str(running.get("version", "0.8.0 or older")) + " to " + str(started.get("version", "0.8.0 or older")) + ".", file=sys.stderr)
            return server
    sys.exit("The board server did not start. See " + str(board_dir(project) / "server.log"))


def checked(status, answer):
    if status != 200:
        sys.exit("Refused (" + str(status) + "): " + str(answer.get("error")))
    return answer


def get_doc(server, collection, doc_id):
    status, answer = request(server, "GET", "/api/docs/" + collection + "/" + quote(doc_id, safe=""))
    return None if status == 404 else checked(status, answer)


def list_docs(server, collection, whole=False):
    """`whole`: also the teammates' words that the person has not passed on (board_passed.py), for a command that keeps or changes them and shows none."""
    return checked(*request(server, "GET", "/api/docs/" + collection + ("?whole=1" if whole else "")))["docs"]


def write(server, writes, person_said_so=False):
    """`person_said_so` lets a write set a card to done, which otherwise only the person does (board_waits.check_done)."""
    answer = checked(*request(server, "POST", "/api/write", dict({"writes": writes}, **({"personSaidSo": True} if person_said_so else {}))))
    if answer.get("notes"):
        print("\n".join(answer["notes"]), file=sys.stderr)
    return answer["results"]


def news_lines(server, writes):
    """A transcript line for each card whose `news` these writes change without saying it in the transcript.

    "New since you last read" falls back to a card's `news` when no transcript line came with the update. `news`
    is one field, overwritten by the next update, so without a line of its own that text would be gone once read.
    """
    spoken = {w["data"].get("stream") for w in writes
              if w.get("collection") == "talk" and w.get("op") == "set" and (w.get("data") or {}).get("who") == "claude"}
    lines = []
    for index, entry in enumerate(writes):
        data = entry.get("data") or {}
        news = data.get("news")
        stream = entry.get("doc_id")
        if entry.get("collection") != "streams" or entry.get("op") not in ("set", "update") or not news or stream in spoken:
            continue
        current = get_doc(server, "streams", stream)
        if current is not None and current["data"].get("news") == news:
            continue
        at = data.get("updatedAt") or iso(utc_now())
        doc_id = "news-" + stream[:12] + "-" + "".join(c for c in at if c.isdigit()) + "-" + str(index)
        lines.append({"op": "set", "collection": "talk", "doc_id": doc_id,
                      "data": {"stream": stream, "who": "claude", "kind": "update", "at": at, "text": news}})
        spoken.add(stream)
    return lines


def correct_future_times(writes, now):
    """Replaces, in place, each of SESSION_TIMES in these writes that lies more than FUTURE_MARGIN after `now` with
    `now`, and returns one line per time replaced. A session takes the time from the machine's clock (`date -u`), so a
    later time is a guess: it would keep an answer listed as new after it was read, and a `seenAt` ahead of the clock
    would hide the person's next reply from the waiter. A card's `updated`, the short form of its updatedAt, follows
    the corrected time. `due` and schedule times are meant to be in the future and are not looked at."""
    written = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    notes = []
    for entry in writes:
        data = entry.get("data")
        if not isinstance(data, dict):
            continue
        for field in SESSION_TIMES:
            moment = parse_time(data[field]) if isinstance(data.get(field), str) else None
            if moment is None or moment - now <= FUTURE_MARGIN:
                continue
            minutes = int((moment - now).total_seconds() // 60)
            notes.append(str(entry.get("collection")) + "/" + str(entry.get("doc_id")) + ": " + field + " " + data[field] + " was "
                         + str(minutes) + " min ahead of the clock; written as " + written + ". Take times from `date -u`.")
            data[field] = written
            if field == "updatedAt" and "updated" in data:
                data["updated"] = written[5:16].replace("T", " ")
    return notes


def stamp_session(writes):
    """Stamps each of Claude's transcript lines these writes add with `sid`, the agent's session id (see
    agent.current().session_id), and `sidAt`, the time of this write. The plugin's Stop hook keeps a turn's full text
    only for a session that wrote a line during the turn, found by these two fields. Without a session id the writes
    stay as they are."""
    sid = agent.current().session_id()
    written = utc_now().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    for entry in writes if sid else []:
        data = entry.get("data")
        if entry.get("collection") == "talk" and entry.get("op") in ("set", "add") and isinstance(data, dict) and data.get("who") == "claude":
            data["sid"], data["sidAt"] = sid, written
    return writes


def read_board(server, whole=False):
    """Every collection as a list of documents, each its fields with the id added. `whole`: see list_docs."""
    return {name: [dict(doc["data"], id=doc["id"]) for doc in list_docs(server, name, whole)] for name in snapshot.COLLECTIONS}


def pointer(project):
    """The folder's .claude/board.json, or {} when there is none or it is not a JSON object."""
    try:
        found = json.loads((project / ".claude" / "board.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def board_folder(project):
    """The folder whose board the commands work on, and the session status and check default to. A folder whose
    pointer has mode "joined" works on the board of the folder it names, as the session it names."""
    here = pointer(project)
    if here.get("mode") != "joined":
        return project, here.get("session")
    joined = here.get("board")
    joined_mode = pointer(Path(joined)).get("mode") if isinstance(joined, str) else None
    if joined_mode == "joined":
        sys.exit("The board this folder joined (" + joined + ") is itself joined to another board. Write the home board's folder as \"board\" in .claude/board.json here.")
    if joined_mode != "local":
        sys.exit("The board this folder joined (" + str(joined) + ") is gone. Delete .claude/board.json here to open a new board.")
    return Path(joined).resolve(), here.get("session")


def agent_session(folder):
    """The session name of a shell whose agent names its own sessions (an adapter with SESSION_NAME: IBM Bob), or None
    in any other shell. `folder` holds the pointer. A joined folder keeps the name it joined as. In the board's own
    folder the name is $RIVER_BOARD_SESSION when set, else the agent's SESSION_NAME. So a Bob session on a board another
    agent opened works as the session bob, not as the home session; a board Bob opened names its home session bob (the
    Bob skill says so), and there the two are one."""
    adapter = agent.current()
    own = getattr(adapter, "SESSION_NAME", None)
    if adapter.REPLIES_THROUGH_HOOKS and not os.environ.get(SESSION_VARIABLE):
        connected = connected_as(folder, adapter.session_id())
        if connected:
            return connected
    if not own:
        return None
    here = pointer(folder)
    if here.get("mode") == "joined":
        return here.get("session")
    given = (os.environ.get(SESSION_VARIABLE) or "").strip()
    if not given and getattr(adapter, "WAS_THE_HOME_SESSION", False) and was_home(folder, adapter, here.get("session")):
        return here.get("session")
    return given or own


def connected_as(folder, conversation_id):
    """The name the person gave this conversation with Connect on the page (board_connect.py), or None."""
    project = board_offers.nearest_board(folder)[0] if conversation_id else None
    return board_offers.connected_name(project, conversation_id) if project else None


def was_home(folder, adapter, home):
    """Whether this agent was always the home session here, as before it had a name of its own (board_home.py). It keeps that name then, else
    the cards it has there would lose it."""
    import board_home
    data = board_dir(Path(folder))
    try:
        waiters = json.loads((data / "claude_ids.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        waiters = {}
    return board_home.always_its(adapter, home, board_doctor.read_records(data), waiters, [doc["data"] for doc in board_hooks.docs_on_disk(folder, "talk")])


# Other boards of this user, and joining one.

def same_folder(one, other):
    """True for one folder under two spellings, such as two letter cases on a case-insensitive disk."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return one == other


def is_running(server):
    """True when a server file names a port and a token, and its server answers the ping."""
    usable = isinstance(server, dict) and isinstance(server.get("port"), int) and isinstance(server.get("token"), str)
    return usable and ping(server) is not None


def list_boards(project):
    """Prints the registered boards other than this folder's, one JSON line each, with title and home session read
    fresh from their pointers. An entry whose folder has no local board any more is removed. A folder registered
    under two spellings is printed once, the first by sorted path. Starts no server."""
    folder = registry_dir()
    entries = []
    for path in folder.glob("*.json") if folder.is_dir() else []:
        try:
            entries.append((Path(json.loads(path.read_text(encoding="utf-8"))["project"]).resolve(), path))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # unreadable: left as it is
    found = []
    for other, path in sorted(entries, key=lambda entry: str(entry[0])):
        if same_folder(other, project) or any(same_folder(other, Path(entry["project"])) for entry in found):
            continue
        other_pointer = pointer(other)
        if other_pointer.get("mode") != "local":
            path.unlink(missing_ok=True)
            continue
        found.append({"project": str(other), "title": other_pointer.get("title"), "session": other_pointer.get("session"),
                      "running": is_running(read_server_file(other))})
    for entry in found:
        print(json.dumps(entry, ensure_ascii=False))


def join(project, folder_text, session):
    """Writes this folder's pointer to the board of another folder. Starts no server."""
    here = project / ".claude" / "board.json"
    if here.exists():
        sys.exit("This folder has a .claude/board.json already. Nothing was changed.")
    joined = Path(folder_text).expanduser().resolve()
    if joined == project:
        sys.exit("A folder cannot join its own board. Nothing was changed.")
    joined_pointer = pointer(joined)
    if joined_pointer.get("mode") != "local":
        sys.exit(str(joined) + " has no local board to join. Nothing was changed.")
    session = session.strip()
    if not session:
        sys.exit("Give this session a name with --session. Nothing was changed.")
    if session == joined_pointer.get("session"):
        sys.exit(session + " is the home session of that board. Choose another name. Nothing was changed.")
    here.parent.mkdir(parents=True, exist_ok=True)
    try:
        board_offers.write_pointer(project, joined, session)
    except FileExistsError:
        sys.exit("This folder has a .claude/board.json already. Nothing was changed.")
    print("Joined the board '" + str(joined_pointer.get("title") or "") + "' of " + str(joined) + " as the session " + session + ".")


# Cards, items and ownership, as the skill defines them.

def owns(card, session, home):
    """A card with no owner belongs to the home session. An incoming team note belongs to no session: it waits for the
    person, so it never wakes a waiter and `check` and `status` leave it out."""
    if card.get("state") == "incoming":
        return False
    return (card.get("owner") or home) == session


def waits_for_due(card):
    """A parked card in play with a due time the session has not handled yet: at the wake-up it writes the due text it
    handles as dueHandled."""
    if card.get("state") != "parked" or card.get("archived"):
        return False
    return parse_time(card.get("due")) is not None and card.get("dueHandled") != card.get("due")


def waits_for_nudge(card):
    """A blocked card in play with a nudge date (`due`) the session has not handled yet. The wake is a nudge only: the
    card stays blocked, and the session writes the due text it handled as dueHandled."""
    if card.get("state") != "blocked" or card.get("archived"):
        return False
    return parse_time(card.get("due")) is not None and card.get("dueHandled") != card.get("due")


def is_server_card(card):
    """A recurring card the board's server runs itself (repeat.by "server"), never a session."""
    return is_recurring(card) and card["repeat"].get("by") == "server"


def is_overdue(card, now):
    """A due the session has to handle. A card the server runs is never one."""
    return waits_for_due(card) and parse_time(card["due"]) <= now and not is_server_card(card)


def has_number(card):
    return isinstance(card.get("no"), int) and not isinstance(card.get("no"), bool)


def card_label(card):
    """W<no>, or W<no>.<sub> for a result card numbered under its recurring card. Empty for a card without a number."""
    if not has_number(card):
        return ""
    sub = card.get("sub")
    return "W" + str(card["no"]) + ("." + str(sub) if isinstance(sub, int) and not isinstance(sub, bool) else "")


def number_key(card):
    """Sorts cards by number, a recurring card before its result cards, and cards without a number last."""
    return (not has_number(card), card["no"] if has_number(card) else 0, whole_number(card.get("sub")))


def card_name(card):
    return (card_label(card) + " " if has_number(card) else "") + str(card.get("title") or card["id"])


def meta_board(board):
    return next((m for m in board["meta"] if m["id"] == "board"), {})


def utc_now():
    return datetime.now(timezone.utc)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


STARTED_AT = iso(utc_now())  # tells the server a new waiter from one that connects again


# Recurring cards. A card with `repeat` runs on a schedule: every N hours (elapsed hours), or daily or weekly at a wall
# time in a named zone. Only this code turns a schedule into a due time; the page never does.

class ScheduleError(Exception):
    """A schedule that cannot be turned into a time: no zoneinfo, an unknown zone, or a bad shape."""


def schedule_zone(repeat):
    if ZoneInfo is None:
        raise ScheduleError("This Python has no zoneinfo (it came with Python 3.9), so a schedule cannot be turned into a time. Run board.py with Python 3.9 or later.")
    name = repeat.get("tz")
    try:
        return ZoneInfo(name)
    except Exception:
        raise ScheduleError("The schedule's zone " + json.dumps(name) + " is not a zone this machine knows. On Windows, install the tzdata package; else write an IANA name such as Europe/London.")


def wall_time(day, at, zone):
    """The UTC moment of a wall time HH:MM on a day in a zone. A wall time that occurs twice (clocks going back) is the
    first one. A wall time that does not exist (clocks going forward) moves to the first moment after it, the end of
    the gap."""
    hour, minute = (int(part) for part in at.split(":"))
    wall = datetime(day.year, day.month, day.day, hour, minute)
    moment = wall.replace(tzinfo=zone).astimezone(timezone.utc)  # fold 0: the first of two, or past the gap
    if moment.astimezone(zone).replace(tzinfo=None) == wall:
        return moment
    # In a gap, fold 1 reads the wall time with the offset after the change, which lands before the gap. The gap's
    # end is the first whole minute from there whose wall time is past the one asked for.
    moment = wall.replace(tzinfo=zone, fold=1).astimezone(timezone.utc)
    while moment.astimezone(zone).replace(tzinfo=None) <= wall:
        moment += timedelta(minutes=1)
    return moment


def next_run(repeat, after, anchor=None):
    """The first run of the schedule strictly after `after`, as a UTC datetime. An hours schedule counts whole periods
    from `anchor` (the card's previous due) so its runs do not drift, or from `after` when there is no anchor."""
    zone = schedule_zone(repeat)
    every = repeat.get("every")
    if every == "hours":
        step = timedelta(hours=repeat["hours"])
        if anchor is None:
            return after + step
        return anchor + step * ((after - anchor) // step + 1)
    if every not in ("daily", "weekly"):
        raise ScheduleError("repeat.every is " + json.dumps(every) + ", not hours, daily or weekly.")
    today = after.astimezone(zone).date()
    for offset in range(9):
        day = today + timedelta(days=offset)
        if every == "weekly" and day.weekday() != repeat["day"]:
            continue
        moment = wall_time(day, repeat["at"], zone)
        if moment > after:
            return moment
    raise ScheduleError("No run found in the next week for " + json.dumps(repeat) + ".")


def missed_runs(repeat, due, now, since=None):
    """How many runs of the schedule fell after `since` (the due being handled when not given) and up to now. An hours
    schedule counts its runs from `due`."""
    count, moment = 0, since or due
    while True:
        moment = next_run(repeat, moment, anchor=due)
        if moment > now:
            return count
        count += 1


def is_recurring(card):
    return isinstance(card.get("repeat"), dict)


def run_timeout(repeat):
    period = {"hours": timedelta(hours=repeat.get("hours") or 1), "daily": timedelta(days=1)}.get(repeat.get("every"), timedelta(days=7))
    return min(max(2 * period, RUN_TIMEOUT_MIN), RUN_TIMEOUT_MAX)


def run_dead_at(card):
    """When the run a recurring card marks as running counts as dead: its start plus the timeout, or the earliest time
    for a start that does not read. None for an archived card or one with no run marked running."""
    if not is_recurring(card) or card.get("archived") or not card["repeat"].get("running"):
        return None
    started = parse_time(card["repeat"].get("runStartedAt"))
    return started + run_timeout(card["repeat"]) if started else datetime.min.replace(tzinfo=timezone.utc)


def run_is_dead(repeat, now):
    """True for a run marked running that started longer ago than its timeout, or at no readable time."""
    if not repeat.get("running"):
        return False
    started = parse_time(repeat.get("runStartedAt"))
    return started is None or now - started > run_timeout(repeat)


def schedule_words(repeat):
    """The schedule as the page says it: "every 6 hours", "daily at 09:00 Europe/London", "weekly on Monday at ..."."""
    every = repeat.get("every")
    if every == "hours":
        hours = repeat.get("hours")
        return "every hour" if hours == 1 else "every " + str(hours) + " hours"
    day = repeat.get("day")
    on = " on " + DAY_NAMES[day] if every == "weekly" and isinstance(day, int) and 0 <= day <= 6 else ""
    return str(every) + on + " at " + str(repeat.get("at")) + " " + str(repeat.get("tz"))


def next_due_report(card, now):
    """What `board.py next-due` prints for a recurring card: the next due strictly after now; the runs missed between
    the card's current due and now; the runs that fell due after the start of the run marked running, by the schedule
    as it is now (never below 0, also after a change of schedule); and the state of that run (null, "alive" or
    "dead")."""
    repeat = card.get("repeat")
    if not isinstance(repeat, dict):
        raise ScheduleError(card_name(card) + " has no repeat: it is not a recurring card.")
    due = parse_time(card.get("due"))
    missed = missed_runs(repeat, due, now) if due is not None and due <= now else 0
    started = parse_time(repeat.get("runStartedAt")) if repeat.get("running") else None
    during = missed_runs(repeat, due, now, since=started) if started is not None and started <= now else 0
    running = None if not repeat.get("running") else "dead" if run_is_dead(repeat, now) else "alive"
    return {"stream": card["id"], "due": iso(next_run(repeat, now, anchor=due)), "missed": missed, "duringRun": during, "running": running}


# Readable item ids (see board_items).

def item_ids_resolved(server, texts):
    """{a readable id among these texts: the id of its item}. A text that is a document's id stays as it is. Ends the
    command for a readable id no item has, before anything is written."""
    readable = [text for text in dict.fromkeys(texts) if board_items.looks_like_ask_id(text)]
    if not readable:
        return {}
    items = [dict(doc["data"], id=doc["id"]) for doc in list_docs(server, "items")]
    cards = [dict(doc["data"], id=doc["id"]) for doc in list_docs(server, "streams")]
    return ids_among(readable, cards, items)


def ids_among(texts, cards, items):
    held, found = {item["id"] for item in items}, {}
    for text in texts:
        if text in held or not board_items.looks_like_ask_id(text):
            continue
        item = board_items.find_item(text, cards, items)
        if item is None:
            sys.exit("No item " + text.strip() + " on the board.")
        found[text] = item["id"]
    return found


def resolve_written_items(server, writes):
    """Puts the document's id in place of each readable id these writes give: an item updated or deleted, and the `item`
    of a transcript line. A `set` writes a whole document, so a readable id there would replace the ask that has it: it
    is refused, before anything is written, unless a document has that very id."""
    held = None
    for entry in writes:
        if entry.get("collection") == "items" and entry.get("op") == "set" and board_items.looks_like_ask_id(entry.get("doc_id")):
            held = held if held is not None else {doc["id"] for doc in list_docs(server, "items")}
            if entry["doc_id"] not in held:
                sys.exit(entry["doc_id"] + " is the shape of a readable id, which the board gives an ask itself. Nothing was written."
                         " For a new ask, choose another document id. To change the ask " + entry["doc_id"] + ", use update.")
    given = [entry.get("doc_id") for entry in writes if entry.get("collection") == "items" and entry.get("op") != "set"]
    given += [entry["data"].get("item") for entry in writes if entry.get("collection") == "talk" and isinstance(entry.get("data"), dict)]
    found = item_ids_resolved(server, [text for text in given if isinstance(text, str)])
    for entry in writes if found else []:
        if entry.get("collection") == "items" and entry.get("op") != "set":
            entry["doc_id"] = found.get(entry.get("doc_id"), entry.get("doc_id"))
        elif entry.get("collection") == "talk" and isinstance(entry.get("data"), dict) and entry["data"].get("item") in found:
            entry["data"]["item"] = found[entry["data"]["item"]]
    refuse_driven_asks(server, writes)


def refuse_driven_asks(server, writes):
    """Ends the command, before anything is written, when a write is on an ask of an agent the board runs (`drive`, see
    board_driver.py): only the person answers it, or the agent could allow its own request. The server refuses it too."""
    for entry in writes:
        if entry.get("collection") != "items":
            continue
        held = get_doc(server, "items", entry["doc_id"]) if isinstance(entry.get("doc_id"), str) and entry["doc_id"] else None
        data = entry.get("data") if isinstance(entry.get("data"), dict) else {}
        if "drive" in data or (held and held["data"].get("drive")):
            sys.exit("items/" + str(entry.get("doc_id")) + " is an ask of an agent the board runs. Only the person answers it, on the page or"
                     " the phone page, and the board closes it. Nothing was written.")


def item_name(item, card):
    """How the checks name an item: its readable id, else its document's id."""
    return board_items.ask_id(item, card) or "item " + str(item["id"])


def named_asks(items, card):
    """" (W20.10-D23, W20.10-A24)", or "" when none has a number."""
    ids = [ask for ask in (board_items.ask_id(item, card) for item in items) if ask]
    return " (" + ", ".join(ids) + ")" if ids else ""


# The waiter.

def watched_processes():
    """The shell that started the waiter and the process above it, the session. The waiter ends when either is gone.
    On Windows the processes between the waiter and the session stay, so there it watches all of them."""
    if board_platform.windows():
        return board_platform.watched_ancestors(os.getpid())
    parent = os.getppid()
    above = board_platform.parent_of(parent)
    return [parent] + ([above] if above and above > 1 else [])


def alive(processes):
    """True while every watched process runs. On POSIX a parent pid that changed means the shell is gone. On Windows
    os.getppid() keeps the dead parent's pid, so there every watched process is checked the same way."""
    if board_platform.windows():
        return all(board_platform.process_alive(pid) for pid in processes)
    if os.getppid() != processes[0]:
        return False
    return all(board_platform.process_alive(pid) for pid in processes[1:])


def stream_events(response):
    """The server's events as (name, payload). A ping comes as ("ping", None), so the caller checks in regularly."""
    name, data = "message", []
    while True:
        line = response.readline()
        if not line:
            raise ConnectionError("the board server closed the stream")
        line = line.decode("utf-8").rstrip("\n")
        if line.startswith(":"):
            yield "ping", None
        elif line.startswith("event: "):
            name = line[len("event: "):]
        elif line.startswith("data: "):
            data.append(line[len("data: "):])
        elif line == "" and data:
            yield name, json.loads("\n".join(data))
            name, data = "message", []


def waiting_replies(board, session, home):
    """The replies on the session's cards it has not read. An answer to an ask the board put up for an agent it runs
    (`drive`, see board_driver.py) goes to that agent, not to a session."""
    cards = {card["id"]: card for card in board["streams"] if owns(card, session, home)}
    found = [(cards[item["stream"]], item) for item in board["items"] if item.get("stream") in cards and unseen(item) and not item.get("drive")]
    if session == home:   # a new entry of the person's knowledge belongs to no card (board_keep.ask_the_agent)
        found += [({"id": "", "title": "the person's knowledge"}, item) for item in board["items"] if item.get("keep") and not item.get("stream") and unseen(item)]
    return sorted(found, key=lambda pair: str(pair[1].get("repliedAt") or ""))


def wake_time(card):
    """When the waiter wakes for a card: its due time while it waits for one, else when its run counts as dead. A
    session that died during a run leaves the card running for good; this wake lets the next session clear it.
    Never for a card the board's server runs itself (repeat.by "server")."""
    if is_server_card(card):
        return None
    if waits_for_due(card) or waits_for_nudge(card):
        return parse_time(card["due"])
    return run_dead_at(card)


def due_cards(board, session, home, now):
    """The owned cards whose due time came, and the recurring cards whose run is past its timeout."""
    found = [card for card in board["streams"] if owns(card, session, home) and wake_time(card) is not None and wake_time(card) <= now]
    return sorted(found, key=wake_time)


def phone_state(board):
    """(meta/mirror, meta/settings, whether the copy shows an ask) once the waiter holds the board, the phone page is on
    and no helper reads it (board_phone_helper.py), else None."""
    if not all(collection in board for collection in ("meta", "streams", "items")):
        return None
    meta = {m["id"]: m for m in board["meta"]}
    copy = meta.get("mirror") or {}
    if not board_phone.box_on(copy):  # the default: no phone work at all on a board without the page
        return None
    if board_phone.helper_alive(copy, utc_now()):
        return None
    return copy, meta.get("settings") or {}, mirror.has_copied_ask(board)


def next_phone_read(board, session, home, active):
    """When the home session's next read of the phone page is due (a time in the past for one due now), else None.
    Never for another session, nor while the board page is in use."""
    found = phone_state(board) if session == home else None
    if found is None:
        return None
    copy, settings, has_ask = found
    return board_phone.next_poll(copy, settings, utc_now(), active, has_ask)[0]


def typed_until(folder):
    """Until when the person counts as typing in this conversation's terminal: TYPING_HOLD after its last prompt, which the
    prompt hook noted in the session record of the board whose data folder is `folder`. None when they do not."""
    typed = parse_time((board_doctor.read_records(folder).get(agent.current().session_id()) or {}).get("prompt") or "")
    return typed + TYPING_HOLD if typed is not None and utc_now() < typed + TYPING_HOLD else None


def read_timeout(board, session, home, active=False, held_until=None):
    """How long the next read of the stream may wait: STREAM_TIMEOUT, or less when a parked card falls due sooner, a
    read of the phone page is due sooner or may go on (`held_until`), or a run's result has waited long enough for its push."""
    now = utc_now()
    coming = [wake_time(card) for card in board.get("streams", []) if owns(card, session, home) and wake_time(card) is not None and wake_time(card) > now]
    read_at = next_phone_read(board, session, home, active)
    if read_at is not None and read_at > now:
        coming.append(read_at)
    if held_until is not None:
        coming.append(held_until)
    results = [board_results.made_at(item) + board_results.WAKE_AFTER for _, item in results_coming(board, session, home)]
    coming += [wake_at for wake_at in results if wake_at > now]
    if not coming:
        return STREAM_TIMEOUT
    return min(STREAM_TIMEOUT, (min(coming) - now).total_seconds() + DUE_MARGIN)


def whole_number(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def open_compact_request(board, session, home):
    """meta/compact when it holds a request the home session has not answered: its counter `request` above
    `handled` (absent counts as 0), else None. Only the home session is asked. Counters, not clocks, so the page's
    and the session's clocks never need to agree."""
    compact = next((m for m in board["meta"] if m["id"] == "compact"), {})
    if session != home or whole_number(compact.get("request")) <= whole_number(compact.get("handled")):
        return None
    return compact


def is_old_request(compact):
    """A request older than COMPACT_MAX_AGE, or with no readable requestedAt, is dropped: the person has moved on."""
    requested = parse_time(compact.get("requestedAt"))
    return requested is None or utc_now() - requested > COMPACT_MAX_AGE


def compact_request(board, session, home):
    """An open compact request young enough to act on, else None."""
    compact = open_compact_request(board, session, home)
    return compact if compact and not is_old_request(compact) else None


def new_team_notes(board, session, home):
    """The (card, item) of each note, answer or change of the team's that the home session has not pushed to the phone yet: an open item askedBy
    team with pushedAt null (board_team.py writes it so). An item without pushedAt came before 0.34.3 and counts as pushed. Only the home session is asked, for the push alone:
    its line names who wrote and the card's number, and no word of theirs (who_wrote)."""
    if session != home:
        return []
    cards = {card["id"]: card for card in board["streams"] if not card.get("archived") or is_on_ice(card)}
    return [(cards[item["stream"]], item) for item in board["items"]
            if item.get("stream") in cards and item.get("askedBy") == "team" and item.get("status") == "open"
            and "pushedAt" in item and item["pushedAt"] is None]


def new_results(board, session, home):
    """The (card, item) of each result of a run that still waits for its phone push some minutes after it came
    (board_results), for the home session."""
    now = utc_now()
    return [(card, item) for card, item in results_coming(board, session, home) if now - board_results.made_at(item) >= board_results.WAKE_AFTER]


def results_coming(board, session, home):
    """Every result that waits for its push, for the home session. The read marks come last on the stream: before them it is not
    known whether the person has read a result."""
    return board_results.waiting(board, utc_now()) if session == home and "reads" in board else []


def new_agent_asks(board, session, home):
    """The (card, item) of each ask of an agent the board runs that nobody pushed (board_agent_asks), for the home session."""
    return board_agent_asks.waiting(board, utc_now()) if session == home and "reads" in board else []


def mirror_request(board, session, home):
    """meta/mirror when the person ticked or cleared the read-only copy in the cog and the home session has not acted
    on it yet: `wanted` differs from `handledWanted` (absent counts as false), else None. Only the home session is
    asked."""
    copy = next((m for m in board["meta"] if m["id"] == "mirror"), {})
    if session != home or (copy.get("wanted") is True) == (copy.get("handledWanted") is True):
        return None
    return copy


def shared_page(board, session, home):
    """True when the phone page is shared, so that no reply on it is read, and the home session was not told yet
    (meta/mirror.refusedTold)."""
    copy = next((m for m in board["meta"] if m["id"] == "mirror"), {})
    return session == home and board_phone.box_on(copy) and bool(copy.get("readRefused")) and copy.get("refusedTold") is not True


def wake_reasons(board, session, home, versions):
    """(board, replies, due cards, compact request, mirror request, versions) when a reply waits, a parked card is
    due, a compact is requested or the read-only copy was switched on or off, else None."""
    if not all(collection in board for collection in ("meta", "streams", "items")):
        return None
    replies, due = waiting_replies(board, session, home), due_cards(board, session, home, utc_now())
    compact, copy = compact_request(board, session, home), mirror_request(board, session, home)
    return (board, replies, due, compact, copy, versions) if replies or due or compact or copy else None


def waiter_wake(board, session, home, versions, read=None, active=False, pushes=lambda: True):
    """What ends the waiter: wake_reasons with the new team notes, runs' results and asks of agents the board runs, the phone read, the overview request, whether the
    phone page is shared, the limits about to be used up and the lines of discussions that name the person added, (board, replies, due cards, compact request, mirror request, versions, notes, read, overview, shared, quota, named), else None. `read` is the
    slot of a phone read due now, or None, and `active` whether the person is at the board's page, where they see such an ask and a team note: neither ends the
    waiter then, and what is still open once they leave the page is pushed. Only the waiter wakes for these: team notes and results for their phone push, phone
    reads, and an overview, which the page asks for only while the home session's waiter is connected. The Codex hooks
    (board_hooks.py) use wake_reasons alone. `pushes` says whether a push can go out at all: without one, nothing that only wants to be
    pushed wakes."""
    if not all(collection in board for collection in ("meta", "streams", "items")):
        return None
    woken, notes = wake_reasons(board, session, home, versions), ([] if active else new_team_notes(board, session, home)) + new_results(board, session, home)
    quota = board_usage.to_tell(board["meta"]) if session == home and "reads" in board else []  # with the asks, which need the reads
    overview = board_overview.open_request(board["meta"], utc_now()) if session == home else None
    shared = shared_page(board, session, home)
    asks = [] if active else new_agent_asks(board, session, home)
    named = board_shared.to_tell(board["meta"]) if session == home and not active else []  # at the board, the team's tab says it
    # The first that is due takes the others along, and so does any other reason to wake: one push for all.
    if (notes or asks or quota or named) and not pushes():
        notes, asks, quota, named = [], [], [], []
    if woken or notes or read or overview or shared or quota or named or any(board_agent_asks.is_due(item, utc_now()) for _, item in asks):
        notes = notes + asks
    if woken:
        return woken + (notes, read, overview, shared, quota, named)
    return (board, [], [], None, None, versions, notes, read, overview, shared, quota, named) if notes or read or overview or shared or quota or named else None


def due_read(board, session, home, active, flipped_at):
    """The slot of the phone read due now: the time the board page came into use or went out of use inside a read
    window (one read then: coming into use, so phone replies sent just before land before a desk answer; going out of
    use while the phone page says reads wait, so it stops saying so), else the latest slot that came while the page is
    not in use."""
    found = phone_state(board) if session == home else None
    if found is None:
        return None
    if flipped_at is not None:
        return flipped_at
    copy, settings, has_ask = found
    return board_phone.due_slot(copy, settings, utc_now(), active, has_ask)


def came_into_use(board, session, home):
    """True when a flip of presence to active reads the home session's phone page (board_phone.flip_read_due)."""
    found = phone_state(board) if session == home else None
    return found is not None and board_phone.flip_read_due(found[0], found[1], utc_now(), found[2])


def went_out_of_use(board, session, home):
    """True when a flip of presence to inactive reads the home session's phone page (board_phone.flip_out_read_due)."""
    found = phone_state(board) if session == home else None
    return found is not None and board_phone.flip_out_read_due(found[0], found[1], utc_now(), found[2])


@functools.lru_cache(maxsize=None)
def agent_process():
    """The process of the session this waiter belongs to (board_offers.agent_process). It stays the same, so it is looked up once."""
    return board_offers.agent_process()


class NameTaken(Exception):
    """The server refused the stream: a waiter under the same session name already listens."""


class NameGiven(Exception):
    """The server refused the stream by the names the person gave with Connect. The text says which name is whose."""


class TabClosed(Exception):
    """The person closed this session's tab on the board: the server sent `tabclosed`."""


def can_push(project):
    """Whether the person has not switched this agent's phone pushes off. Where no settings file says, they may be on."""
    found = agent.current().phone_push(project)
    return found is None or found[0] != "off"


def wait_once(server, session, home, processes, connected=None, typed=lambda: None, pushes=lambda: True):
    """Follows the event stream. Returns what waiter_wake gives when the waiter ends, or None when the session is
    gone. Each read is bounded by the next due time, so a card falls due, or a phone read, with no event from the
    server. `presence` events say whether the board page is in use: unknown until the first one, which the server
    sends at once, and inactive when none comes. `connected` is called once the server accepted the stream. `typed` says
    until when the person counts as typing in the session's terminal (typed_until): the home session reads no phone page then. `pushes`: see waiter_wake."""
    connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=STREAM_TIMEOUT)
    # The session's agent id, when its shell has one, tells the server which status line file holds this
    # session's context window, and with the waiter's folder it goes into the session record.
    claude_id = agent.current().session_id()
    claude_part = "&claude_session=" + quote(claude_id, safe="") + "&started=" + quote(STARTED_AT, safe="") if claude_id else ""
    claude_part += "&process=" + str(agent_process() or "") if claude_id else ""
    try:
        claude_part += "&folder=" + quote(str(Path.cwd()), safe="")
    except OSError:
        pass  # the folder was removed: the record goes without it
    connection.request("GET", "/events?role=waiter&session=" + quote(session, safe="") + claude_part + "&token=" + quote(server["token"], safe=""))
    sock = connection.sock  # the response reads through this socket, so its timeout bounds each read
    response = connection.getresponse()
    if response.status == 409:
        try:
            refusal = json.loads(response.read())
        except ValueError:
            refusal = {}
        connection.close()
        raise NameGiven(refusal.get("error")) if refusal.get("given") else NameTaken()
    if response.status != 200:
        raise ConnectionError("the board server refused the stream: " + str(response.status))
    if connected:
        connected()
    board, versions = {}, {}
    active, flipped_at = None, None

    def held_until():
        return typed() if session == home and phone_state(board) is not None else None

    def read_now():
        return None if held_until() is not None else due_read(board, session, home, active is True, flipped_at)
    events = stream_events(response)
    try:
        while True:
            held = held_until()
            sock.settimeout(read_timeout(board, session, home, active is True or held is not None, held))
            try:
                name, payload = next(events)
            except (TimeoutError, socket.timeout):  # one class from Python 3.10, two before
                woken = waiter_wake(board, session, home, versions, read_now(), active is True, pushes)
                if woken:
                    return woken
                raise  # no line within STREAM_TIMEOUT: the caller reconnects
            if not alive(processes):
                return None
            if name == "tabclosed":
                raise TabClosed()
            if name == "docs":
                board[payload["collection"]] = [dict(doc["data"], id=doc["id"]) for doc in payload["docs"]]
                versions[payload["collection"]] = {doc["id"]: doc["version"] for doc in payload["docs"]}
            if name == "presence":
                was, active = active, payload.get("active") is True
                if was is False and active and came_into_use(board, session, home):
                    flipped_at = utc_now()
                if was is True and not active and went_out_of_use(board, session, home):
                    flipped_at = utc_now()
            woken = waiter_wake(board, session, home, versions, read_now(), active is True, pushes)
            if woken:
                return woken
    finally:
        connection.close()


def wait(given, session):
    """Waits from the folder the command was run in, or the one --project names (`given`). The pointer is looked up
    again at every pass, and a join resolved again: a waiter whose pointer is gone exits with no_board, and one whose
    home board is gone exits with the reason. Neither starts a server in its folder. A waiter whose folder has no
    pointer takes the board the session record gives at its first pass only, and keeps it as if --project named it.
    After its first connect it prints, once, the board it listens on (listening_line)."""
    processes = watched_processes()
    refused_since = None
    first_line = []   # the line, once it is printed
    first_pass = True
    while True:
        project, _ = command_board(given, listening=True, use_record=first_pass)
        if first_pass and given is None and find_project(Path.cwd()) is None:
            given = str(project)   # found through the session record: later passes keep this board
        first_pass = False
        home = pointer(project).get("session")
        line = first_line[0] if first_line else listening_line(project, session)

        def say_where():
            if not first_line:
                first_line.append(line)
                print(line, flush=True)
        server = connect(project)
        try:
            result = wait_once(server, session, home, processes, say_where, lambda: typed_until(board_dir(project)), lambda: can_push(project))
        except NameTaken:
            refused_since = refused_since or time.monotonic()
            if not alive(processes):
                result = None
            elif time.monotonic() - refused_since > NAME_TAKEN_SECONDS:
                print("A session named " + session + " already listens on this board. Start this session under its own name: work on the board as <name>.")
                sys.exit(3)
            else:
                time.sleep(1)
                continue
        except NameGiven as refusal:
            print(refusal)
            sys.exit(3)
        except TabClosed:
            print("The person closed this session's tab on the board: stop listening.")
            sys.exit(4)
        except (OSError, http.client.HTTPException):
            refused_since = None
            if not alive(processes):
                result = None
            else:
                time.sleep(RECONNECT_SECONDS)  # the server went away: start it again and follow the new stream
                continue
        if result is None:
            print("The session that started this waiter is gone. Nothing to read.")
            sys.exit(2)
        board, replies, due, compact, copy, versions, notes, read, overview, shared, quota, named = result
        if shared:
            update_mirror_meta(server, {"refusedTold": True})
        if quota:
            write(server, [board_usage.told_write(board["meta"], quota)])
        if named:
            stamp_named(server, named, "told")
        if read is not None:
            mark_read_handled(server, read)
        print_wake(meta_board(board), replies, due, compact, copy, versions, board_dir(project) / "attachments", notes,
                   phone_read(project, board, read), overview, shared, home, quota, named)
        kept = board_hooks.kept_since(project, agent.current().session_id(), None)
        if kept:
            print(kept)
        return


def phone_read(project, board, slot):
    """What print_wake says of a phone read due at `slot`: the page's slug, the slot, and the command that starts the helper
    in the home session's place, when one may start. (None, None, None) without a read."""
    if slot is None:
        return None, None, None
    copy = next((m for m in board["meta"] if m["id"] == "mirror"), {})
    return copy.get("slug"), slot, board_phone_helper.start_line(project, copy, utc_now())


def listening_line(project, session):
    """The waiter's first line: the board, the session name, and since when this conversation listens there under
    that name, read from the session record before the waiter connects, or that it is the first time."""
    title = pointer(project).get("title") or project.name
    conversation = agent.current().session_id()
    held = ((board_doctor.read_records(board_dir(project)).get(conversation) or {}).get("names") or {}).get(session) if conversation else None
    since = parse_time(held.get("since")) if isinstance(held, dict) else None
    where = "since " + since.astimezone(timezone.utc).strftime("%m-%d %H:%M") + " UTC" if since else "first time on this board"
    return "Listening on " + title + " (" + str(project) + ") as " + session + ", " + where


def mark_read_handled(server, slot):
    """The waiter's only write: meta/mirror.pollHandled, the slot it woke for, so a read that fails does not wake it
    again at once; the next wake comes at the next slot."""
    checked(*request(server, "POST", "/api/write", {"writes": [{"op": "update", "collection": "meta", "doc_id": "mirror",
                                                                 "data": {"pollHandled": board_phone.iso_exact(slot)}}]}))


def reply_files(item, attachments):
    """The files the person sent with a reply, as {path, name, type}, so the session can open each. An entry whose id
    is not one the server gives is left out, so no path outside the attachments folder is printed."""
    files = item.get("files") if isinstance(item.get("files"), list) else []
    return [{"path": str(attachments / f["id"]), "name": f.get("name"), "type": f.get("type")}
            for f in files if isinstance(f, dict) and isinstance(f.get("id"), str) and ATTACHMENT_NAME.fullmatch(f["id"])]


HELPER_TODO = "Run the command in helper instead of reading the page yourself: it starts a small session that reads it from now on."
# What a session does with a result, in full, since the one that is woken can have read an older skill.
RESULT_TODO = "The person asked to hear of this on their phone. Send the line this prints with PushNotification, as it is, and nothing when it prints none: board.py push-text "


QUOTA_TODO = "The person asked to hear of this on their phone, and nothing else is to do. Send the line this prints with PushNotification, as it is, and nothing when it prints none: board.py push-text --quota "


NAMED_TODO = "Send the line this prints with PushNotification, as it is, and nothing when it prints none. Do nothing else: a discussion is the team's, and you do not read it or write in it: board.py push-text --named"


NOTE_TODO = "Send the line this prints with PushNotification, as it is, and nothing when it prints none. Do nothing else with it, it is the person's: board.py push-text "


def who_wrote(item, card):
    """"Avery wrote to you (W21)", "Avery answered (W13)": all that a wake line and a push say of a teammate's note, answer or changed card."""
    writers = [str(fields.get("name") or "A teammate") for fields in (reply.get("by") or {} for reply in item.get("replies") or [item])]
    did = " wrote to you" if item["id"].startswith("note-") else "'s card changed" if item["id"].startswith("track-card-") else " answered"
    return board_notes.and_words(list(dict.fromkeys(writers))) + did + " (" + (card_label(card) or "a card") + ")"


HANDED_FIRST = 2000  # characters of a longer text that are printed
HANDED_MOST = 8000  # characters of the words handed over that a wake prints. An agent's hooks hand on about 10,000 in one piece, and what waits behind them would be lost


def handed_over(item):
    """`passed` of a reply as the wake prints it: of a long text its beginning, its size and the command that prints the rest. An agent whose commands cannot reach the board gets it whole."""
    if os.environ.get(board_hooks.DRIVEN_VARIABLE) and not board_hooks.shell_reaches_board():
        return item["passed"]
    room, found = HANDED_MOST, []
    for one in item["passed"]:
        text = str(one.get("text") or "")
        fits = len(text) <= room
        room -= len(text) if fits else 0
        found.append(one if fits else dict(one, text=text[:HANDED_FIRST] + "\n(The first " + str(HANDED_FIRST) + " of " + str(len(text)) + " characters. The rest: board.py get items " + item["id"] + ")"))
    return found


def print_wake(meta, replies, due, compact, copy, versions, attachments, notes=(), read=(None, None, None), overview=None, shared=False, home="", quota=(), named=()):
    echo = "on" if meta.get("echoReplies") is True else "off"
    counts = []
    going_on = sum(1 for _, item in replies if item.get("kind") == board_waits.UNBLOCKED)
    if len(replies) > going_on:
        counts.append(str(len(replies) - going_on) + (" reply waits." if len(replies) - going_on == 1 else " replies wait."))
    if going_on:
        counts.append(str(going_on) + (" blocked card goes on." if going_on == 1 else " blocked cards go on."))
    now = utc_now()
    dead = [card for card in due if run_is_dead(card.get("repeat") or {}, now)]
    nudges = [card for card in due if card.get("state") == "blocked" and card not in dead]
    parked = len(due) - len(dead) - len(nudges)
    if parked:
        counts.append(str(parked) + (" parked card is due." if parked == 1 else " parked cards are due."))
    if nudges:
        counts.append(str(len(nudges)) + (" blocked card is due for a nudge." if len(nudges) == 1 else " blocked cards are due for a nudge."))
    if dead:
        counts.append(str(len(dead)) + (" recurring card has a run past its timeout." if len(dead) == 1 else " recurring cards have a run past its timeout."))
    if compact:
        counts.append("A compact is requested.")
    if copy:
        counts.append("The mirror is requested." if copy.get("wanted") is True else "The mirror is switched off.")
    if overview:
        counts.append("An overview is requested.")
    results = [pair for pair in notes if board_results.is_result(pair[1])]
    asks = [pair for pair in notes if board_agent_asks.is_marked(pair[1])]
    notes = [pair for pair in notes if pair not in results and pair not in asks]
    if notes:
        counts.append(str(len(notes)) + (" team note waits for its phone push." if len(notes) == 1 else " team notes wait for their phone push."))
    if results:
        counts.append(str(len(results)) + (" result of a recurring card waits for its phone push." if len(results) == 1 else " results of recurring cards wait for their phone push."))
    if asks:
        counts.append(str(len(asks)) + (" ask of an agent the board runs waits for its phone push." if len(asks) == 1 else " asks of agents the board runs wait for their phone push."))
    slug, slot, helper = read
    if slot is not None:
        counts.append("A phone read is due.")
    if shared:
        counts.append("The phone page is shared.")
    if quota:
        counts.append("A limit is about to be used up.")
    if named:
        counts.append("The person was named in a discussion of the team." if any(not line.get("agent") for line in named) else "An agent answered the person on a discussion of the team.")
    print(" ".join(counts) + " echoReplies: " + echo + ".")
    if slot is not None:
        print(json.dumps(dict({"poll": True, "slug": slug, "slot": board_phone.iso_exact(slot)}, **({"helper": helper, "todo": HELPER_TODO} if helper else {}))))
    if shared:
        print(json.dumps({"shared": True, "todo": "Tell the person once: the phone page is shared, so no reply on it is read. " + board_phone_helper.SHARED_FIX}))
    for warned in quota:
        print(json.dumps({"quota": True, "agent": warned["name"], "window": warned["label"], "usedUp": warned["usedUp"], "resets": warned["resets"],
                          "todo": QUOTA_TODO + warned["agent"] + ":" + warned["id"]}))
    if named:
        print(json.dumps({"named": True, "by": list(dict.fromkeys(line["by"] for line in named)), "todo": NAMED_TODO}, ensure_ascii=False))
    if compact:
        print(json.dumps({"compact": True, "request": compact.get("request"), "requestedAt": compact.get("requestedAt")}))
    if overview:
        window = board_overview.request_window(overview)
        print(json.dumps({"overview": True, "request": overview.get("request"), "window": window, "todo": board_overview.todo(window)}))
    for card, item in replies:
        fields = {"ask": board_items.ask_id(item, card), "card": card_name(card), "stream": card["id"], "item": item["id"], "kind": item.get("kind"),
                  "askedBy": item.get("askedBy"), "title": item.get("title"), "choice": item.get("choice"),
                  "reply": item.get("reply"), "repliedAt": item.get("repliedAt"), "version": versions["items"].get(item["id"])}
        files = reply_files(item, attachments)
        if files:
            fields["files"] = files
        if item.get("passed"):  # a teammate's words, which the person hands over with this reply (board_team.pass_on, board_ask.py)
            fields.update({key: item[key] for key in ("todo", "passedSays") if item.get(key)}, passed=handed_over(item))
        if isinstance(item.get("keep"), dict):  # Keep this: the person wrote title and sentence, and the session fills in the rest
            fields.update(board_keep.wake_fields(item["keep"], board_platform.command_line(Path(__file__).resolve(), "--project", attachments.parents[2])))
        if isinstance(item.get("waited"), dict):  # a card that goes on, by itself or because the person said so
            by = (item.get("waited") or {}).get("blockedBy") or {}
            fields.update(unblocked=True, by=(str(by.get("label") or "") + " " + str(by.get("title") or "")).strip())
        print(json.dumps(fields, ensure_ascii=False))
    for card, item in results:
        print(json.dumps({"result": True, "ask": board_items.ask_id(item, card), "card": card_name(card), "stream": card["id"], "item": item["id"], "todo": RESULT_TODO + item["id"]}, ensure_ascii=False))
    for card, item in asks:  # one command for all of them, on the first line
        fields = {"agentAsk": True, "ask": board_items.ask_id(item, card), "card": card_name(card), "stream": card["id"], "item": item["id"]}
        if (card, item) == asks[0]:
            fields["todo"] = board_agent_asks.TODO + home + " " + " ".join(ask["id"] for _, ask in asks)
        print(json.dumps(fields, ensure_ascii=False))
    for card, item in notes:
        said = {"says": who_wrote(item, card)} if isinstance(item.get("by"), dict) else {"ask": board_items.ask_id(item, card), "card": card_name(card)}
        print(json.dumps(dict({"teamNote": True}, **said, item=item["id"], todo=NOTE_TODO + item["id"]), ensure_ascii=False))
    for card in due:
        fields = {"card": card_name(card), "stream": card["id"], "waitingOn": card.get("waitingOn"), "due": card.get("due"),
                  "atDue": card.get("atDue"), "version": versions["streams"].get(card["id"])}
        if is_recurring(card):
            fields["repeat"] = card["repeat"]
        if card in dead:
            fields["deadRun"] = True
        if card in nudges:
            fields["blocked"] = card.get("blocked")
            fields["nudge"] = (card_label(card) or card["id"]) + " is still blocked (" + str(card.get("blocked")) + "), due " + str(card["due"])[:10] + ". It stays blocked."
        print(json.dumps(fields, ensure_ascii=False))


# Clerk work.

def is_stale(card, now):
    """A card still in play whose last update is more than a day old, or has no readable time. A recurring card is
    never stale: between runs it is parked or paused, and waits on no one. Nor is a tracking card of a team note,
    which waits on teammates, nor a blocked card, which has its own 7-day rule in check."""
    team_role = card.get("team").get("role") if isinstance(card.get("team"), dict) else None
    if card.get("archived") or card.get("state") in ("done", "parked", "blocked") or is_recurring(card) or team_role in ("sender", board_ask.ROLE):
        return False
    updated = parse_time(card.get("updatedAt"))
    return updated is None or now - updated > STALE_AFTER


def is_passed(item):
    """Whether the person passed all of a teammate's words in this ask on (board_passed.py)."""
    return all(reply.get("passedOn") for reply in item.get("replies") or [item])


def status(board, session, home):
    now = utc_now()
    owned = sorted((c for c in board["streams"] if owns(c, session, home)), key=number_key)
    live = [c for c in owned if not c.get("archived")]
    lines = []
    for card in live:
        mine = [i for i in board["items"] if i.get("stream") == card["id"]]
        open_items = [i for i in mine if i.get("status") == "open" and i.get("askedBy") != "you" and not board_items.is_teammates(i)]
        theirs = [i for i in mine if i.get("status") == "open" and board_items.is_teammates(i)]
        waits = board_items.waits_on(card, mine)
        answered = [i for i in mine if i.get("status") == "answered"]
        stale = is_stale(card, now) and not waits
        parked = card.get("state") == "parked"
        if not (open_items or theirs or waits or answered or stale or parked or is_recurring(card)):
            continue
        line = card_name(card) + ": " + board_items.state_words(card, mine, "no state") + ", " + str(len(open_items)) + " open" + named_asks(open_items, card) + ", " + str(len(answered)) + " answered" + named_asks(answered, card)
        waiting = sum(1 for i in answered if unseen(i))
        if waiting:
            line += " (" + str(waiting) + " not read yet)"
        for item in theirs:  # the title is as an agent may see it
            line += ", " + str(item.get("title")) + (" (the person has not passed it on to you)" if item.get("by") and not is_passed(item) else "")
        if waits and not board_items.parks_itself(card, mine):
            line += ", waits on " + waits
        if parked and parkable(card):
            line += ", waiting on " + card["waitingOn"] + ", due " + card["due"] + (", OVERDUE" if is_overdue(card, now) else "")
        if is_recurring(card):
            line += ", repeats " + schedule_words(card["repeat"]) + (", paused" if card["repeat"].get("paused") else "")
            line += ", DEAD RUN (started " + str(card["repeat"].get("runStartedAt")) + ", past its timeout)" if run_is_dead(card["repeat"], now) else ""
        if stale:
            line += ", stale since " + str(card.get("updatedAt") or "no time")
        lines.append(line)
    quiet = len(live) - len(lines)
    unnumbered = [c["id"] for c in board["streams"] if not has_number(c) and not board_ask.is_ask_card(c)]

    iced = sum(1 for card in owned if is_on_ice(card))
    head = ["Board '" + str(meta_board(board).get("title") or "") + "', session " + str(session) + ": " + str(len(live)) + " open cards, " + str(len(owned) - len(live) - iced) + " archived"
            + (", " + str(iced) + " in the backlog" if iced else "") + "."]
    closed = [card for card in owned if card.get("doneBy") == "you" and card.get("state") == "done" and now - (parse_time(card.get("doneAt")) or now) < SAID_DONE_FOR]
    if closed:
        closed = sorted(closed, key=lambda card: str(card.get("doneAt")))[-SAID_DONE_MOST:]
        head.append("The person marked done: " + ", ".join(card_name(card) + " (" + str(card.get("doneAt"))[5:16].replace("T", " ") + " UTC)" for card in closed) + ". Leave " + ("it." if len(closed) == 1 else "them."))
    areas = [entry["name"] for entry in board_entries(board) if entry["session"] == session]
    if areas:
        head.append("Boards of this session, besides its own: " + ", ".join(areas) + ".")
    compact = open_compact_request(board, session, home)
    if compact and is_old_request(compact):
        head.append("An old compact request was dropped (request " + str(compact.get("request")) + ", " + str(compact.get("requestedAt")) + "). Do not act on it.")
    elif compact:
        head.append("A compact is requested (request " + str(compact.get("request")) + ", since " + str(compact.get("requestedAt")) + "). Handle it as the skill's \"Compact request\" says.")
    overview = board_overview.open_request(board["meta"], now) if session == home else None
    if overview:
        head.append("An overview is requested (request " + str(overview.get("request")) + ", " + board_overview.request_window(overview) + "). Write it as the skill's \"Written overview\" says.")
    tail =[str(quiet) + (" other open card has" if quiet == 1 else " other open cards have") + " nothing waiting."] if quiet else []
    if unnumbered:
        tail.append("Cards without a number: " + ", ".join(unnumbered))
    room = STATUS_LINES_MAX - len(head) - len(tail)
    if len(lines) > room:
        lines = lines[:room - 1] + ["... and " + str(len(lines) - room + 1) + " more cards with something waiting."]
    print("\n".join(head + lines + tail))


def board_entries(board):
    """The entries of meta/areas (see board_areas)."""
    doc = next((m for m in board["meta"] if m["id"] == board_areas.DOCUMENT), None)
    return board_areas.entries_of({"data": doc}) if doc else []


def block_lines(blocks):
    """About how many lines a card's blocks take on the page, a digest card's written overview left out."""
    count = 0
    for block in blocks if isinstance(blocks, list) else []:
        if board_overview.is_overview_block(block):
            continue
        kind = block.get("t") if isinstance(block, dict) else None
        if kind == "list":
            count += len(block.get("v") or [])
        elif kind in ("code", "note"):
            count += str(block.get("v", "")).count("\n") + 1
        elif kind == "table":
            count += len(block.get("rows") or block.get("v") or []) + 1
        else:
            count += 1
    return count


def lines_behind(card, talk):
    """How many of Claude's transcript lines on the card came after the server last stamped its blocks (blocksAt), all
    of them when it never did."""
    stamped = parse_time(card.get("blocksAt"))
    mine = [t for t in talk if t.get("stream") == card["id"] and t.get("who") == "claude"]
    if stamped is None:
        return len(mine)
    return sum(1 for t in mine if (parse_time(t.get("at")) or stamped) > stamped)


def has_resume_line(card, talk):
    """True when the card never left parking (no unparkedAt), or has a `resume` transcript line written at or after
    it, with RESUME_MARGIN of slack for a line in the same batch."""
    unparked = parse_time(card.get("unparkedAt"))
    if unparked is None:
        return True
    for line in talk:
        written = parse_time(line.get("at"))
        if line.get("stream") == card["id"] and line.get("kind") == "resume" and written and written >= unparked - RESUME_MARGIN:
            return True
    return False


def is_on_team(server):
    """Whether the board is on a team, as its server says."""
    return (checked(*request(server, "GET", "/api/ping")).get("team") or {}).get("state", "not joined") != "not joined"


def note_findings(card, board, on_team):
    """What `check` reports on the notes that the card's open asks hold for other people."""
    asks = [item for item in board["items"] if item.get("stream") == card["id"] and item.get("status") == "open" and item.get("askedBy") not in ("you", "team")]
    return [item_name(item, card) + " " + problem + "." for item, problem in ((item, board_notes.draft_problem(item, on_team)) for item in asks) if problem]


def check(board, session, home, on_team=False):
    board = board_ask.without(board)  # the server keeps those cards
    now = utc_now()
    findings = []
    numbers = {}
    for card in sorted(board["streams"], key=number_key):
        if has_number(card):
            numbers.setdefault(card_label(card), []).append(card["id"])
        else:
            findings.append("Card " + card["id"] + " has no number.")
    for label, ids in numbers.items():
        if len(ids) > 1:
            findings.append(label + " is held by more than one card: " + ", ".join(ids) + ".")
    last_no = meta_board(board).get("lastNo")
    highest = max((card["no"] for card in board["streams"] if has_number(card)), default=0)
    if highest > (last_no if isinstance(last_no, int) else 0):
        findings.append("meta/board.lastNo is " + str(last_no) + ", below the highest card number W" + str(highest) + ".")

    for card in board["streams"]:
        if owns(card, session, home):
            findings += card_findings(card, board, now)
            findings += long_block_findings(card, board) + note_findings(card, board, on_team)
            reminder = "" if is_recurring(card) else board_history.reminder(card, now)  # each run writes the Summary of a recurring card anew
            findings += [card_name(card) + ": " + reminder] if reminder else []
        entry = board_areas.out_of_step(card, board_entries(board), home)
        if entry and session in (entry["session"], card.get("owner") or home):
            findings.append(card_name(card) + " is on the board " + entry["name"] + ", which " + entry["session"] + " runs, but belongs to "
                            + str(card.get("owner") or home) + ". Write its `area` again (board.py update streams " + card["id"] + "): the server puts the two in step.")

    print("\n".join(findings) if findings else "No findings.")
    print("Still yours: cards older than the last decision in the chat, and asks in a card's next or blocks without an open item.")


def team_cache_file(project):
    """The board's team cache (data/team_cache.json, see board_team.py), for the digest's Team section, or None when
    there is none: the board is on no team (leaving deletes it) or its link has not read the hub yet. A cache from
    before 0.37.0 has no memberId until the first roster poll: team.json's stands in."""
    def read(path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    cache = read(board_dir(project) / "data" / "team_cache.json")
    if cache is not None and not cache.get("memberId"):
        cache["memberId"] = (read(board_dir(project) / "team.json") or {}).get("memberId")
    return cache


def removed_from_team(project):
    """True when the hub refused this board's token: its copy of the team stays on disk until the person leaves."""
    try:
        return json.loads((board_dir(project) / "team_state.json").read_text(encoding="utf-8")).get("removed") is True
    except (OSError, ValueError, AttributeError):
        return False


def card_findings(card, board, now):
    """What `check` reports about one card, whoever owns it. The write commands print the same lines."""
    findings = []
    if "deadline" in card and card["deadline"] is not None and not board_share.is_date(card["deadline"]):
        findings.append(card_name(card) + " has deadline " + json.dumps(card["deadline"]) + ", not a date: write it as YYYY-MM-DD, or remove it. Teammates do not see it.")
    if isinstance(card.get("area"), str) and len(card["area"].strip()) > board_share.AREA_MAX:
        findings.append(card_name(card) + " is on a board with a name of " + str(len(card["area"].strip())) + " characters, over " + str(board_share.AREA_MAX) + ": shorten it. Teammates do not see it.")
    mine = [i for i in board["items"] if i.get("stream") == card["id"]]
    pending = [i for i in mine if i.get("status") in ("open", "answered")]
    if pending and (card.get("archived") or card.get("state") == "done"):
        findings.append(card_name(card) + " is done or archived but has " + str(len(pending)) + " open or answered items" + named_asks(pending, card) + ".")
    if card.get("state") == "you" and board_items.place(card, mine) == "you" and not any(i.get("status") == "open" for i in mine):
        findings.append(card_name(card) + " waits on the person but has no open item.")
    if card.get("state") == "parked" and not card.get("archived"):
        if not parkable(card):
            findings.append(card_name(card) + " is parked without waitingOn, due (ISO UTC) and atDue (check or ask).")
        elif is_overdue(card, now):
            findings.append(card_name(card) + " is overdue since " + card["due"] + ", waiting on " + card["waitingOn"] + " (atDue " + card["atDue"] + "). Handle it first.")
        elif is_server_card(card) and now - parse_time(card["due"]) > timedelta(days=1):
            last = card["repeat"].get("lastRunAt")
            findings.append("For information, nothing to do: " + card_name(card) + (" has not run since " + str(last)[:10] if last else " has not run yet") + "; the board's server runs it at its next start.")
        elif card.get("dueHandled") == card["due"] and parse_time(card["due"]) <= now:
            findings.append(card_name(card) + " was woken for its due time " + card["due"] + " but is still parked with it. Give it a new state or a new due.")
        if any(i.get("status") == "open" and i.get("askedBy") != "you" and not board_items.is_teammates(i) for i in mine):
            findings.append(card_name(card) + " is parked with an open ask" + named_asks([i for i in mine if i.get("status") == "open" and i.get("askedBy") != "you" and not board_items.is_teammates(i)], card) + ". Close it, or take the card out of parking.")
        if any(i.get("status") == "answered" for i in mine):
            findings.append(card_name(card) + " is parked and the person wrote on it" + named_asks([i for i in mine if i.get("status") == "answered"], card) + ". Read it, then take the card out of parking or park it again.")
    if card.get("state") == "blocked" and not card.get("archived"):
        findings += blocked_findings(card, mine, now)
        findings += block_target_findings(card, board)
    if state_problem(card.get("state")):
        findings.append(card_name(card) + ": " + state_problem(card["state"]) + ". The page shows it under Idle.")
    waits = board_items.waits_on(card, mine)  # it says itself what it waits on
    if card.get("state") in ("idle", "running") and not card.get("archived") and not is_recurring(card) and board_waits.is_ordinary({"data": card}) and not waits:
        findings += waiting_words(card, board)
    if not card.get("archived") and card.get("state") not in ("done", "parked"):
        behind = lines_behind(card, board["talk"])
        if behind >= LINES_BEHIND_MAX:
            findings.append(card_name(card) + ": its Summary tab was last rewritten at " + str(card.get("blocksAt") or "never stamped") + ", " + str(behind) + " transcript lines ago. Rewrite them as the current state.")
    if not card.get("archived") and block_lines(card.get("blocks")) > BLOCK_LINES_MAX:
        findings.append(card_name(card) + ": its Summary tab runs to about " + str(block_lines(card.get("blocks"))) + " lines. Compact it.")
    # A recurring card leaves parking at every run; its run lines say what happened, so a quiet run writes no line.
    if not is_recurring(card) and not has_resume_line(card, board["talk"]):
        findings.append(card_name(card) + " left parking at " + str(card["unparkedAt"]) + " without a resume line. Add a talk line of kind resume: what it waited on, what happened, where it stands, the next move.")
    if is_recurring(card) and not card.get("archived") and run_is_dead(card["repeat"], now):
        findings.append(card_name(card) + " has a run marked running since " + str(card["repeat"].get("runStartedAt") or "no time") + ", past its timeout of " + str(int(run_timeout(card["repeat"]).total_seconds() // 3600)) + " h. Count it as dead, as the skill's \"Recurring cards\" says: clear repeat.running, add a run line saying it did not finish, and park the card for its next run.")
    updated = parse_time(card.get("updatedAt"))
    if updated and updated > now + timedelta(minutes=5):
        findings.append(card_name(card) + " has updatedAt in the future: " + str(card["updatedAt"]) + ".")
    return findings


def blocked_findings(card, items, now):
    """The blocked rules: blocked names who or what it waits on; an open ask belongs to the person, so the card is
    you; and a card blocked with no change for 7 days gets a nudge or an unblock. A team card (a note's tracking
    card, a card that tracks a teammate's card) waits on the hub by design and is left out of the 7-day rule."""
    findings = []
    blocked = card.get("blocked") if isinstance(card.get("blocked"), str) and card["blocked"].strip() else None
    if blocked is None:
        findings.append(card_name(card) + " is blocked without blocked (who or what it waits on). Write it, or give the card another state.")
    if any(i.get("status") == "open" and i.get("askedBy") != "you" and not board_items.is_teammates(i) for i in items):
        findings.append(card_name(card) + " is blocked with an open ask" + named_asks([i for i in items if i.get("status") == "open" and i.get("askedBy") != "you" and not board_items.is_teammates(i)], card) + ". The ask is the person's move: set the card to you, or close the ask.")
    team_card = isinstance(card.get("team"), dict)
    updated = parse_time(card.get("updatedAt"))
    if not team_card and updated is not None and now - updated > BLOCKED_STALE_AFTER:
        findings.append(card_name(card) + " is still blocked" + (" (" + blocked + ")" if blocked else "") + " since " + str(card["updatedAt"])[5:10] + ". Nudge or unblock.")
    return findings


def block_target_findings(card, board):
    """A card its session blocked by a card or an ask that can no longer end the wait."""
    blocked_by = card.get("blockedBy") if isinstance(card.get("blockedBy"), dict) else {}
    if blocked_by.get("by") != board_waits.SESSION:
        return []
    target = next((other for other in board["streams"] if other["id"] == blocked_by.get("card")), None)
    gone = target is None or (blocked_by.get("item") and not any(item["id"] == blocked_by["item"] for item in board["items"]))
    if gone or target.get("archived"):
        why = "gone" if gone else "archived"
    elif blocked_by.get("item"):
        why = "closed already" if next(item for item in board["items"] if item["id"] == blocked_by["item"]).get("status") not in ("open", "answered") else ""
    else:  # the wait ended while this card was in the archive
        why = "finished already" if board_waits.is_finished({"id": target["id"], "data": target}, [{"data": item} for item in board["items"]]) else ""
    return [card_name(card) + " waits on " + str(blocked_by.get("label")) + ", which is " + why + ": unblock it, or block it by something else."] if why else []


# Words of a card's `next` or `running` that say it waits, for the check of idle and running cards.
CARD_OR_ASK = re.compile(r"\bW\d+(?:\.\d+)?(?:-[A-Z]?\d+)?\b")
WAIT_WORDS_MAX = 100  # characters of them the finding quotes
WAIT_WORDS = re.compile(r"\b(?:once|after|when)\b(?:[^.;]|\.(?=\S))*", re.IGNORECASE)
DAY_OR_TIME = r"(?:\d{4}-\d{2}-\d{2}|(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b(?!-)|(?:[01]?\d|2[0-3]):[0-5]\d|tomorrow|tonight)"
A_DATE = re.compile(r"(?<![\d.-])" + DAY_OR_TIME, re.IGNORECASE)
NOTHING_NEXT = re.compile(r"\s*(?:nothing|none|no )", re.IGNORECASE)
UNTIL = re.compile(r"\b(?:until|till)\s+(?:about |around |after )?" + DAY_OR_TIME + r"|\bwait(?:s|ing)?\s+(?:for|on|until)\b"
                   r"|\b(?:result|results|answer|reply|report|run)\b[^.;,]{0,20}?\b(?:at|about|around|by|due)\s+" + DAY_OR_TIME, re.IGNORECASE)
A_PERSONS_MOVE = re.compile(r"\s*(?:your|\w+'s)\s+(?:answer|reply|call|decision|word|pick|check|review|read|ok|yes)\b", re.IGNORECASE)


def waiting_words(card, board):
    """An idle card whose `next` waits on a card, an ask, a date or an event, and a running card whose text only waits.
    Judged by their words, so narrow on purpose: a `next` that starts with Nothing waits on nothing, a card named there
    counts while it is not done and is none of the card's own sub-cards, and of a running card only the first part of a text says what happens now."""
    said = str(card.get("next") or "")
    if card["state"] == "idle":
        on = waits_on(card, said, board) if not NOTHING_NEXT.match(said) else ""
        return [card_name(card) + " says idle but waits on " + on + ": block it (board.py block) or park it."] if on else []
    now_text, first = str(card.get("running") or ""), lambda text: re.split(r"[;.] |, then ", text, maxsplit=1)[0]
    waits = UNTIL.search(first(now_text)) or UNTIL.search(first(said)) or (not now_text.strip() and A_PERSONS_MOVE.match(said))
    return [card_name(card) + " says running but only waits: park it or block it (board.py block)."] if waits else []


def waits_on(card, text, board):
    """What a text waits on, in words for the finding, or ""."""
    cards = {card_label(other): other for other in board.get("streams", []) if has_number(other)}
    for name in CARD_OR_ASK.findall(text):
        other = cards.get(name.split("-")[0])
        if other and other["id"] != card["id"] and other.get("state") != "done" and not other.get("archived") and other.get("parent") != card["id"]:
            return name
    found = WAIT_WORDS.search(text) or A_DATE.search(text)
    words = found.group(0).strip() if found else ""
    return "\"" + (words if len(words) <= WAIT_WORDS_MAX else words[:WAIT_WORDS_MAX - 3].rstrip() + "...") + "\"" if words else ""


def written_cards(writes, results, board):
    """The ids of the cards a write touched: every card written, and the card of every item written, read from the item
    as stored after the write (from the write's own data when the item is gone)."""
    stored_items = {item["id"]: item for item in board["items"]}
    cards = set()
    for entry, result in zip(writes, results):
        if entry.get("collection") == "streams":
            cards.add(result["id"])
        elif entry.get("collection") == "items":
            item = stored_items.get(result["id"]) or entry.get("data") or {}
            cards.add(item.get("stream"))
    return cards


def long_p_blocks(blocks, where):
    """A finding, without its card's name, for each p block in `blocks` longer than P_BLOCK_CHARS_MAX characters.
    `where` says whose blocks they are."""
    findings = []
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict) or block.get("t") != "p":
            continue
        length = len(str(block.get("v") or ""))
        if length > P_BLOCK_CHARS_MAX:
            findings.append("a p block of " + str(length) + " characters in " + where + ". Split it into h, p and list blocks.")
    return findings


def unbroken_text(text, what, advice="Add line breaks; '- ' lines show as a list."):
    """A finding, without its card's name, when `text` is longer than UNBROKEN_TEXT_CHARS_MAX characters and has no
    line break."""
    text = str(text or "")
    if len(text) > UNBROKEN_TEXT_CHARS_MAX and "\n" not in text:
        return [what + " runs " + str(len(text)) + " characters with no line break. " + advice]
    return []


def long_text_in_write(entry, result):
    """The long unbroken text one write carries: p blocks in a card's or an item's blocks, an item's answer, a
    transcript line's text. Only the write's own data, so old content is not named again on every write."""
    data = entry.get("data")
    if not isinstance(data, dict):
        return []
    doc_id = str(result.get("id"))
    if entry.get("collection") == "streams":
        return long_p_blocks(data.get("blocks"), "its blocks")
    if entry.get("collection") == "items":
        name = result.get("ask") or "item " + doc_id
        return long_p_blocks(data.get("blocks"), name) + unbroken_text(data.get("answer"), name + "'s answer")
    if entry.get("collection") == "talk":
        if doc_id.startswith("news-"):  # a line news_lines made from the card's `news`
            return unbroken_text(data.get("text"), "its news", "Keep news to one short line; the detail goes in a transcript line.")
        return unbroken_text(data.get("text"), "transcript line " + doc_id)
    return []


def long_block_findings(card, board):
    """What `check` reports on a card's current text: long p blocks in its blocks and in the blocks of its open items."""
    if card.get("archived"):
        return []
    findings = long_p_blocks(card.get("blocks"), "its blocks")
    for item in board["items"]:
        if item.get("stream") == card["id"] and item.get("status") == "open":
            findings += long_p_blocks(item.get("blocks"), item_name(item, card))
    return [card_name(card) + ": " + finding for finding in findings]


def stored_doc(entry, result, board):
    """The item or transcript line a write left, as stored after the write; the write's own data when it is gone."""
    stored = next((doc for doc in board.get(entry.get("collection"), []) if doc["id"] == result.get("id")), None)
    return stored or entry.get("data") or {}


def written_card_name(entry, result, board):
    """The name of the card a write to streams, items or talk belongs to; an item or a transcript line is read as
    stored after the write. The card's id when no such card exists."""
    if entry.get("collection") == "streams":
        card_id = result["id"]
    else:
        card_id = stored_doc(entry, result, board).get("stream")
    card = next((card for card in board["streams"] if card["id"] == card_id), None)
    return card_name(card) if card else str(card_id)


def print_corrected(notes):
    """Prints on stderr the session times correct_future_times replaced, after the write's results."""
    if notes:
        sys.stdout.flush()
        print("Times ahead of the clock, corrected:\n" + "\n".join(notes), file=sys.stderr)


def print_write_findings(server, writes, results):
    """After a write, prints on stderr what `check` finds on the cards it touched, and the long unbroken text the write
    carries. The write has succeeded already, so a failure here prints nothing and never fails the command."""
    long_text = [(entry, result, finding) for entry, result in zip(writes, results) for finding in long_text_in_write(entry, result)]
    if not long_text and not any(entry.get("collection") in ("streams", "items") for entry in writes):
        return
    try:
        board = board_ask.without(read_board(server))
        cards = written_cards(writes, results, board)
        now, on_team = utc_now(), is_on_team(server)
        findings = [line for card in board["streams"] if card["id"] in cards for line in card_findings(card, board, now) + note_findings(card, board, on_team)]
        # The person's own words, recorded as transcript lines, stay as they were written.
        long_text = [(entry, result, finding) for entry, result, finding in long_text
                     if entry.get("collection") != "talk" or stored_doc(entry, result, board).get("who") == "claude"]
        findings += [written_card_name(entry, result, board) + ": " + finding for entry, result, finding in long_text]
        for entry, result in zip(writes, results):
            said = board_history.left_out(entry["data"].get("history"), stored_doc(entry, result, board)) if entry.get("collection") == "streams" and isinstance(entry.get("data"), dict) else ""
            findings += [written_card_name(entry, result, board) + ": " + said] if said else []
    except (Exception, SystemExit):
        return
    if findings:
        sys.stdout.flush()
        print("Check on what you just wrote:\n" + "\n".join(findings), file=sys.stderr)


def new_child_card(server, card_id, title, owner, parent_id, area=None, opener=None):
    """Writes a result card numbered under its parent: the parent's `no`, and as `sub` one more than the highest sub
    under that number and than the highest the parent ever gave (board_cards.next_sub), so a number is never reused.
    The parent keeps the new highest in the same batch, pinned on its version (board_cards.last_sub_write)."""
    for _ in range(5):
        parent = get_doc(server, "streams", parent_id)
        if parent is None or not has_number(parent["data"]):
            sys.exit("No card " + parent_id + " with a number to put the new card under.")
        streams = list_docs(server, "streams")
        if any(doc["id"] == card_id for doc in streams):
            sys.exit("A card with the id " + card_id + " exists already.")
        sub = next_sub({doc["id"]: doc for doc in streams}, parent["data"]["no"], parent)
        now = utc_now()
        card = {"no": parent["data"]["no"], "sub": sub, "parent": parent_id, "title": title, "state": "idle",
                "order": max((doc["data"].get("order") or 0 for doc in streams), default=0) + 1,
                "updatedAt": iso(now), "updated": iso(now)[5:16].replace("T", " ")}
        # The parent's area goes with its session: a card for another session (--owner) lands in that session's own.
        same_session = not owner or owner == parent["data"].get("owner")
        for field, value in (("owner", owner or parent["data"].get("owner")), ("area", area["name"] if area else parent["data"].get("area") if same_session else None)):
            if value:
                card[field] = value
        writes = [last_sub_write(parent, sub), {"op": "set", "collection": "streams", "doc_id": card_id, "data": card}] + arrival(card_id, area, opener)
        status, answer = request(server, "POST", "/api/write", {"writes": writes})
        if status == 409:
            continue  # another writer changed the parent first: read again
        checked(status, answer)
        print(json.dumps({"id": card_id, "no": card["no"], "sub": sub}))
        return
    sys.exit("The parent card kept changing. Try again.")


def area_named(server, name, owner):
    """The area a new card goes to, by its name. Ends the command when the board has none by that name, or when another
    session than --owner runs it."""
    entries = board_areas.entries_of(get_doc(server, "meta", board_areas.DOCUMENT))
    entry = board_areas.find_area(name, entries)
    if entry is None:
        known = "The boards: " + ", ".join(found["name"] for found in entries) + "." if entries else "There are no boards besides each session's own."
        sys.exit("No board named " + name + ". " + known + " The person adds one on the page (+, New board).")
    if owner and owner != entry["session"]:
        sys.exit("The board " + entry["name"] + " is " + entry["session"] + "'s, not " + owner + "'s: leave out --owner.")
    return entry


def opening_session(project, default_session):
    """The session a card opened by this command belongs to: the one name this conversation's waiter listened under on
    the board, else the folder's."""
    conversation = agent.current().session_id()
    names = recorded_names(board_dir(project), conversation) if conversation else None
    return names[0] if names and len(names) == 1 else default_session


def arrival(card_id, area, opener):
    """The write of the item that wakes the session whose area a new card is opened in, when another session opens it."""
    if area is None or area["session"] == opener:
        return []
    title = "Opened on the board " + area["name"] + " by " + str(opener or "the home session")
    return [{"op": "add", "collection": "items", "data": board_areas.wake_item(card_id, title, utc_now())}]


def new_card(server, card_id, title, owner, parent_id=None, area=None, opener=None):
    """Takes the next card number and writes the card, in one batch pinned on meta/board's version. `area` is the entry
    of --area, `opener` the session that runs the command."""
    if parent_id:
        new_child_card(server, card_id, title, owner, parent_id, area, opener)
        return
    for _ in range(5):
        meta = get_doc(server, "meta", "board")
        streams = list_docs(server, "streams")
        if any(doc["id"] == card_id for doc in streams):
            sys.exit("A card with the id " + card_id + " exists already.")
        counter = meta["data"].get("lastNo") if meta else 0
        highest = max((doc["data"]["no"] for doc in streams if has_number(doc["data"])), default=0)
        no = max(counter if isinstance(counter, int) else 0, highest) + 1
        now = utc_now()
        card = {"no": no, "title": title, "state": "idle", "order": max((doc["data"].get("order") or 0 for doc in streams), default=0) + 1,
                "updatedAt": iso(now), "updated": iso(now)[5:16].replace("T", " ")}
        if owner:
            card["owner"] = owner
        if area:
            card["area"] = area["name"]
        counter_write = {"op": "update", "collection": "meta", "doc_id": "board", "data": {"lastNo": no}, "if_version": meta["version"]} if meta else {"op": "set", "collection": "meta", "doc_id": "board", "data": {"lastNo": no}}
        status, answer = request(server, "POST", "/api/write", {"writes": [counter_write, {"op": "set", "collection": "streams", "doc_id": card_id, "data": card}]
                                                                    + arrival(card_id, area, opener)})
        if status == 409:
            continue  # another writer took a number first: read again
        checked(status, answer)
        print(json.dumps({"id": card_id, "no": no}))
        return
    sys.exit("The card counter kept moving. Try again.")


def move_under(server, card_id, parent_id):
    """Moves a card under another card (board_server.move_under_writes): one batch pinned on the versions it read. A
    409 means another writer changed one of those cards first: read again, up to five times."""
    for _ in range(5):
        cards = {doc["id"]: doc for doc in list_docs(server, "streams")}
        try:
            writes, moved = move_under_writes(cards, card_id, parent_id)
        except Refused as refusal:
            sys.exit(str(refusal))
        status, answer = request(server, "POST", "/api/write", {"writes": writes})
        if status == 409:
            continue
        checked(status, answer)
        print(json.dumps({"moved": moved}))
        return
    sys.exit("The cards kept changing. Try again.")


def move_out(server, card_id):
    """Moves a card out one level (board_cards.move_out_writes): one batch pinned on the versions it read, meta/board's
    included when the card takes a new number. A 409 means another writer changed one of them first: read again, up to
    five times."""
    for _ in range(5):
        cards = {doc["id"]: doc for doc in list_docs(server, "streams")}
        try:
            writes, moved = move_out_writes(cards, get_doc(server, "meta", "board"), card_id)
        except Refused as refusal:
            sys.exit(str(refusal))
        status, answer = request(server, "POST", "/api/write", {"writes": writes})
        if status == 409:
            continue
        checked(status, answer)
        print(json.dumps({"moved": moved}))
        return
    sys.exit("The cards kept changing. Try again.")


def team_command(server, args):
    """team join, leave, send, share and visibility, through the board's server, which holds the member token (see board_team.py)."""
    if args.team_command == "join":
        body = {"link": args.link, "timeZone": args.tz}
    elif args.team_command == "leave":
        body = {}
    elif args.team_command == "share":
        body = {"answer": "all" if args.all else "new-only"}
    elif args.team_command == "visibility":
        body = {"visibility": args.visibility}
    else:
        to = "all" if args.to == "all" else [member.strip() for member in args.to.split(",") if member.strip()]
        body = {"to": to, "text": args.text, "fyi": args.fyi, "card": args.card, "title": args.title, "expects": args.expects}
        if args.no_track:
            body["track"] = False
    print(json.dumps(checked(*request(server, "POST", "/api/team/" + args.team_command, body)), ensure_ascii=False))


def work_command(server, args):
    """work add, note, sync and backfill, through the board's server, which keeps the records (see board_work.py)."""
    if args.work_command == "add":
        body = {"card": args.card, "repo": str(Path(args.repo).expanduser().resolve()), "subject": args.subject}
    elif args.work_command == "note":
        body = {"card": args.card, "review": args.review, "tests": args.tests}
    else:
        body = {}
    # A sync reads each repository's log, and a backfill may read all of them.
    print(json.dumps(checked(*request(server, "POST", "/api/work/" + args.work_command, body, timeout=600)), ensure_ascii=False))


def overview_input(docs, project, window, now, home, work):
    """What the overview is written from, with the team's cards from the cache beside the board's data: only while the person's request for it is open, since
    that press, or their tick for the morning digest, is what hands those cards to the agent (see board_passed.py)."""
    asked = board_overview.unanswered(board_overview.overview_doc(docs["meta"]), now)
    team = team_cache_file(project) if asked and not removed_from_team(project) else None
    return board_overview.build_input(docs, window, now, home, team, work)


def print_overview_input(server, project, window, home):
    """Prints the overview's input, and marks the request as being written, so the waiter does not wake for it again."""
    board, now = board_ask.without(read_board(server)), utc_now()
    work = checked(*request(server, "GET", "/api/work"))["work"]
    answer = overview_input(board, project, window, now, home, work)
    write(server, [board_overview.input_write(board_overview.overview_doc(board["meta"]), answer, now)])
    print(board_overview.text_of(answer))


def save_overview(server, path, session):
    text = path.read_text(encoding="utf-8")
    problem = board_overview.text_problem(text)
    if problem:
        sys.exit(problem)
    writes = board_overview.save_writes(read_board(server, whole=True), text, session, utc_now())  # it changes the digest's card, and must lose nothing on it
    if writes is None:
        sys.exit("Run board.py overview-input first: the overview is written from it.")
    write(server, writes)
    print("Saved: the overview is on Insights, on the team's page" + (" and on the morning digest's card." if len(writes) > 1 else "."))


def agent_names(server):
    """What names the agent behind a card or a chat line in a snapshot, as the page does (board.html lineAgent): the line's own
    conversation, else the conversation last heard under the card's session, else the agent this board runs on."""
    answer = checked(*request(server, "GET", "/api/sessions"))
    home, names = answer["home"], {row["name"]: row["shortName"] for row in answer["rows"] if row["latest"]}

    def name_of(card, sid=None):
        record = answer["records"].get(sid) or {}
        return record.get("shortName") or names.get(card.get("owner") or home) or agent.current().SHORT_NAME
    return name_of


def card_read(server, project, name):
    """A card for a session that takes it up (board_read.card_text)."""
    board = board_ask.without(read_board(server))
    try:
        card_id = board_waits.card_named({card["id"]: {"id": card["id"], "data": card} for card in board["streams"]}, name)["id"]
    except Refused as error:
        sys.exit(str(error) + " on this board.")
    card, name_of = next(card for card in board["streams"] if card["id"] == card_id), agent_names(server)
    said = sorted((doc for name in ("talk", "items") for doc in board[name] if doc.get("stream") == card_id), key=lambda doc: str(doc.get("at") or doc.get("repliedAt") or ""), reverse=True)
    sent = [file["path"] for doc in said for file in reply_files(doc, board_dir(project) / "attachments")]
    return board_read.card_text(board, card, lambda line: name_of(card, line.get("sid")), list(dict.fromkeys(sent)))


def write_snapshot(server, project):
    """Without what the person asked on a team's discussion: it holds colleagues' words, which stay in the copy of the discussion (board_ask.py)."""
    whole = read_board(server)
    board = board_ask.without(whole)
    left_out = {name: {doc["id"] for doc in whole[name]} - {doc["id"] for doc in board[name]} for name in whole}
    title = str(meta_board(board).get("title") or "Board")
    taken_at = iso(utc_now())
    folder = board_dir(project)
    open_cards = [s for s in board["streams"] if not s.get("archived")]
    archived_cards = [s for s in board["streams"] if s.get("archived")]
    names = agent_names(server)
    snapshot.write_md(folder / "open.md", title + ": open cards, " + taken_at, open_cards, board["items"], board["talk"], names)
    snapshot.write_md(folder / "archived.md", title + ": archived cards, " + taken_at, archived_cards, board["items"], board["talk"], names)
    # The same shape the claude.ai board's snapshot had, so `restore` reads either.
    collections = {name: [{"id": doc["id"], "data": doc["data"]} for doc in list_docs(server, name, whole=True) if doc["id"] not in left_out[name]] for name in snapshot.COLLECTIONS}
    saved = {"title": title, "takenAt": taken_at, "collections": collections}
    (folder / "snapshot.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
    counts = ", ".join(name + " " + str(len(docs)) for name, docs in collections.items())
    print("Wrote open.md (" + str(len(open_cards)) + " cards), archived.md (" + str(len(archived_cards)) + " cards) and snapshot.json (" + counts + ") in " + str(folder) + ".")


def mirror_state(project, slug):
    """(the board's data folder, meta/mirror, the slug, whether it is an old HTML copy, state.json's path, its pages,
    the state of this slug's page). A folder with no board is refused, so no plan empties the copy for it."""
    data_dir = board_dir(project) / "data"
    if not (project / ".claude" / "board.json").is_file() or not data_dir.is_dir():
        sys.exit("No board in " + str(project) + ": it has no .claude/board.json or no .claude/board/data. Nothing was written.")
    copy = next((m for m in mirror.read_data(data_dir)["meta"] if m["id"] == "mirror"), {})
    slug = str(copy.get("slug") or "") if slug is None else slug
    # A page published by version 0.31 or older: HTML card text, no database.
    old_page = bool(slug) and slug == copy.get("slug") and copy.get("format") != "db"
    # One entry per page, by slug: a page the file does not know starts with nothing known.
    path = board_dir(project) / "mirror" / "state.json"
    pages = json.loads(path.read_text(encoding="utf-8")).get("pages", {}) if path.is_file() else {}
    return data_dir, copy, slug, old_page, path, pages, pages.get(slug) or {"docs": {}, "pending": []}


def save_state(path, pages, slug, state):
    pages[slug] = state
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pages": pages}, indent=2), encoding="utf-8")


def page_active(project):
    """Whether the board page is in use at the Mac, as the running server knows it (presence). No server: not."""
    server = read_server_file(project)
    answer = ping(server) if server else None
    return bool(answer and answer.get("active") is True)


def record_poll_note(project, copy, slug, written):
    """Keeps the note of the copy/poll a recorded plan wrote in meta/mirror.pollNote, so the waiter knows whether the
    phone page says reads wait (board_phone.flip_out_read_due). A plan without copy/poll leaves it as it is."""
    polls = [op for op in written if op["path"] == mirror.POLL_PATH]
    if not polls or not copy or slug != copy.get("slug"):
        return
    last = polls[-1]
    note = ""  # a delete of copy/poll: the page is off
    if last["op"] == "set":
        note = (last.get("data") or {}).get("note") or ""
    if note != (copy.get("pollNote") or ""):
        update_mirror_meta(connect(project), {"pollNote": note})


def poll_doc(copy, settings, has_ask, active):
    """copy/poll as the page shows it: the session's last read, its next timed read with how often reads come and until
    when (board_phone.cadence), and why there is none."""
    shown = dict(copy, state="published")  # computed for a page that is being written, so the box counts as on
    helper = board_phone.helper_alive(copy, utc_now())
    # The helper cannot write here, so while it lives this says what is true for all of its reads, whatever the moment: also
    # that the board is in use now. Its nextPollAt, which the page shows nowhere, is late only once the helper is over.
    when, note = board_phone.next_poll(shown, settings, utc_now(), active and not helper, has_ask)
    if when is not None and helper:
        started = board_phone.parse_time(copy.get("helperStartedAt") or "")
        over = board_phone.iso_ms(started + board_phone_helper.HOURS_MAX) if started else None
        note = ("A helper reads every 1 to 10 minutes in the hour after a push, then every 60 minutes. A reply reaches the board then, "
                "and shows here as received after Claude's next turn.")
        return {"polledAt": copy.get("polledAt"), "nextPollAt": over, "every": None, "until": None, "note": note}
    if when is None:
        return {"polledAt": copy.get("polledAt"), "nextPollAt": None, "every": None, "until": None, "note": note}
    every, until = board_phone.cadence(board_phone.parse_time(copy["pushAt"]), settings, when, helper)
    return {"polledAt": copy.get("polledAt"), "nextPollAt": board_phone.iso_ms(when), "every": every, "until": board_phone.iso_ms(until), "note": ""}


def print_plans(ops, cards, asks, extra):
    plans = mirror.split(ops)
    shown = [dict({"ops": [mirror.without_hash(op) for op in part], "cards": cards, "asks": asks, "changed": True}, **extra) for part in plans]
    print(json.dumps(shown if len(shown) > 1 else shown[0] if shown else dict({"ops": [], "cards": cards, "asks": asks, "changed": False}, **extra)))
    return plans


def write_mirror(project, off, records, slug):
    """Prints the plan of database writes that brings the phone page up to the board's data files (see mirror.py), or
    with off to the switched-off page, and keeps it in .claude/board/mirror/state.json, for that page's slug, until the
    session records what db_write returned. A plan for no slug (no page yet) is printed and not kept. It also says
    whether a turn read of the page is due (`read`, see board_phone.turn_read_due; never while the helper reads it), the
    command that starts the helper (`helper`) when an ask is open and none runs, the cards kept back because their text
    seems to hold a secret (`withheld`), and whether the page's shell is
    older than the plugin's: `republish` for a page of 0.35.0 or later, `newPage` for one from before, on and off
    alike (the person deletes that page: it is never written again, and a new page takes its place)."""
    data_dir, copy, slug, old_page, path, pages, state = mirror_state(project, slug)
    folder = board_dir(project) / "mirror"
    if off and old_page and not records:
        page = folder / "index.html"
        folder.mkdir(parents=True, exist_ok=True)
        page.write_text(mirror.old_off_page(data_dir, utc_now()), encoding="utf-8")
        print(json.dumps({"format": "html", "path": str(page), "slug": slug}))
        return

    if records:
        if not slug:
            sys.exit("No page to record for: give --slug <slug>. Nothing was recorded.")
        given = [json.loads(Path(record).read_text(encoding="utf-8")) for record in records]
        listings = [found for found in given if isinstance(found, dict) and "collection" in found]
        try:
            if listings and len(listings) < len(given):
                raise ValueError("Give db_write results or db_list listings, not both.")
            if listings:
                mirror.record_listings(state, listings)
                replies = [doc for listing in listings if listing["collection"] == "replies" for doc in listing["docs"]]
                if any(listing["collection"] == "replies" for listing in listings):
                    board_phone_helper.forget_marks(project, slug, replies)
            else:
                written = []
                for result in given:
                    written += (state.get("pending") or [[]])[0]
                    mirror.record_result(state, result)
        except ValueError as refused:
            sys.exit(str(refused) + " Nothing was recorded.")
        save_state(path, pages, slug, state)
        if not listings:
            record_poll_note(project, copy, slug, written)
        print(json.dumps({"slug": slug, "recorded": len(state["docs"]), "waiting": len(state["pending"])}))
        return

    shell = copy.get("shellVersion")
    shell = shell if isinstance(shell, int) and not isinstance(shell, bool) else None
    if is_old_page(copy, slug):
        print(json.dumps(old_page_answer(copy, slug)))
        return
    board = mirror.read_data(data_dir)
    settings = next((m for m in board["meta"] if m["id"] == "settings"), {})
    now, active, has_ask = utc_now(), page_active(project), mirror.has_copied_ask(board)
    if off and slug == copy.get("slug"):
        board_phone_helper.stop_with_the_page(project, copy)
    mirror.age_replies(state["docs"], mirror.copied_refs(data_dir), now)
    poll = None if off else {"data": poll_doc(copy, settings, has_ask, active), "always": False}
    marks = [] if off else board_phone_helper.marks_to_send(project, slug, state["docs"])
    ops, cards, asks = mirror.plan(data_dir, state["docs"], now, off, poll, marks)
    extra = {"slug": slug, "shellVersion": mirror.SHELL_VERSION, **({"migrate": True} if old_page and not off else {})}
    if not off:
        extra["read"] = board_phone.turn_read_due(copy, settings, now, active, has_ask) and not board_phone.helper_alive(copy, now)
        helper = board_phone_helper.start_line(project, copy, now) if has_ask else None
        if helper:
            extra["helper"] = helper
        withheld = mirror.withheld(ops)
        if withheld:
            extra["withheld"] = withheld
    if shell is not None and shell < mirror.SHELL_VERSION and not off:
        extra["republish"] = True
    plans = print_plans(ops, cards, asks, extra)
    if slug:
        state["pending"] = plans
        save_state(path, pages, slug, state)


def board_with_versions(server):
    """Every collection as a list of documents (fields with the id added), and {collection: {id: version}}."""
    board, versions = {}, {}
    for name in snapshot.COLLECTIONS:
        docs = list_docs(server, name)
        board[name] = [dict(doc["data"], id=doc["id"]) for doc in docs]
        versions[name] = {doc["id"]: doc["version"] for doc in docs}
    return board, versions


def update_mirror_meta(server, fields):
    checked(*request(server, "POST", "/api/write", {"writes": [{"op": "update", "collection": "meta", "doc_id": "mirror", "data": fields}]}))


def import_reply(server, reply, now):
    """Applies one reply to the board (board_phone.decide) and returns its outcome: "known:<outcome>" for a reply the
    board holds already, "ambiguous", or None when its pinned write was refused twice (the item kept changing): the
    reply then stays waiting on the page, with a log line, for the next read."""
    for attempt in (1, 2):
        board, versions = board_with_versions(server)
        decision = board_phone.decide(reply, board, versions["items"], now)
        if decision["outcome"] == "known":
            return "known:" + decision["had"]
        if not decision["writes"]:
            return decision["outcome"]
        status, answer = request(server, "POST", "/api/write", {"writes": decision["writes"], "phone": True})
        if status != 409:
            checked(status, answer)
            return decision["outcome"]
    text = "A reply from the phone was not applied: its ask changed twice while it was read. It is read again next time."
    write(server, [{"op": "add", "collection": "log", "data": {"at": board_phone.iso_ms(now), "text": text}}])
    return None


def read_page(project, slug, session, replies, paste, read_mode, off, poll_error, helper=False):
    """A read of the phone page by the home session (see the skill's "Board on the phone"): imports the replies db_query
    listed (`replies`, a file or "none") and the lines of a pasted block, writes meta/mirror.polledAt, and prints the
    plan that marks the listed replies received and writes copy/poll; then one line of counts. With off, or while the
    box is off, it imports every waiting reply and plans only the switched-off page, deleting the listed replies it
    imported. With poll_error it only notes a failed read. `helper`: the helper's read, which plans nothing, since only
    the home session writes to the page: it keeps the marks for that session's next plan."""
    home = pointer(project).get("session")
    if session != home:
        sys.exit("Only the home session (" + str(home) + ") reads the phone page; this is " + session + ". Nothing was written.")
    data_dir, copy, slug, _, path, pages, state = mirror_state(project, slug)
    server = connect(project)
    now = utc_now()
    if poll_error is not None:
        update_mirror_meta(server, {"pollError": {"reason": poll_error, "at": board_phone.iso_ms(now)}})
        board_stats.count(board_dir(project), "rb.phone.helper", event="read_error")
        print("Noted the failed read of the phone page: " + poll_error + ". The next read comes at the next slot.")
        return
    if not slug:
        sys.exit("No phone page to read: meta/mirror has no slug. Nothing was written.")
    if is_old_page(copy, slug):
        print(json.dumps(old_page_answer(copy, slug)))
        return

    box_off = not board_phone.box_on(copy)
    off_plan = off or box_off  # the box off: nothing but the switched-off page is written, so no card text goes back
    try:
        listed = [] if replies in (None, "none") else board_phone.read_listing(Path(replies).read_text(encoding="utf-8"))
    except ValueError as error:  # noted as a failed read, so the page and the next read do not take it for an empty one
        update_mirror_meta(server, {"pollError": {"reason": "the replies file could not be read: " + str(error), "at": board_phone.iso_ms(now)}})
        sys.exit("The replies file could not be read (" + str(error) + "): nothing was imported. Save db_query's text exactly as it came back and read again.")
    pasted, unread = board_phone.parse_block(Path(paste).read_text(encoding="utf-8")) if paste else ([], [])
    on_board = board_phone.known_replies(board_with_versions(server)[0]) if listed or pasted else {}
    batch, later = board_phone.order_replies([r for r in listed if r["data"].get("status") == "waiting"], pasted, on_board)
    if off_plan:  # every waiting reply is read before the page is wiped
        batch, later = batch + later, []
    if off:
        board_phone_helper.stop_with_the_page(project, copy)
    if (batch or helper) and read_mode != "owner":
        if read_mode is None:
            sys.exit("Replies wait: give the page's read mode from get_artifact as --read-mode. Nothing was written.")
        if off:
            sys.exit("The phone page is shared (read mode " + read_mode + "): its replies are not read. Wipe it with the bare "
                     "board.py mirror --off, and tell the person the waiting replies were not read. Nothing was written.")
        if not copy.get("readRefused"):
            write(server, [{"op": "add", "collection": "log", "data": {"at": board_phone.iso_ms(now), "text": "The phone page is shared, so no reply on it is read. " + board_phone_helper.SHARED_FIX}}])
        # The helper cannot tell the person: the home session's waiter wakes for it, once.
        update_mirror_meta(server, dict({"error": board_phone.SHARED_NOTE, "readRefused": board_phone.SHARED_NOTE}, **({} if helper else {"refusedTold": True})))
        copy = dict(copy, readRefused=board_phone.SHARED_NOTE)
        batch, later, pasted, unread = [], [], [], []
        refused = "The phone page is shared (read mode " + read_mode + "): no reply was imported, and reads stop until it is private again. Tell the person."
    else:
        refused = ""

    counts, marks, said, kept = {}, [], [], set()
    for reply in batch:
        outcome = "known:" + on_board[reply["id"]] if reply["id"] in on_board else import_reply(server, reply, now)
        if outcome == "ambiguous":
            kept.add(reply["id"])
            if reply["data"].get("kind") == "note":
                said.append("The pasted note " + reply["id"] + " names two cards (card " + reply["data"]["card"][1:] + "): ask the person which card.")
            else:
                said.append("The pasted line " + reply["id"] + " names two asks (ref " + reply["data"]["item"][1:] + "): ask the person which card.")
            continue
        if outcome is None:
            kept.add(reply["id"])
            said.append("Reply " + reply["id"] + " was left waiting: its ask kept changing.")
            continue
        known = outcome.startswith("known:")
        outcome = outcome.split(":", 1)[-1]
        counts["already known" if known else outcome] = counts.get("already known" if known else outcome, 0) + 1
        if reply["version"] is not None and not off_plan:
            marks.append({"op": "update", "path": "replies/" + reply["id"], "data": board_phone.mark(reply, outcome, now),
                          "ifVersion": reply["version"], "hash": None, "ref": board_phone.mark_ref(reply)})
        elif reply["version"] is None:
            said.append("Reply " + reply["id"] + " came from the pasted block only: " + ("already recorded." if known else outcome + "."))

    fields = {"polledAt": board_phone.iso_ms(now), "pollError": None}
    if read_mode == "owner" and copy.get("readRefused"):
        fields.update(readRefused=None, error=None, refusedTold=None)
    update_mirror_meta(server, fields)
    counted = ("Replies: " + ", ".join(str(counts.get(name, 0)) + " " + name for name in
                                       ["recorded", "late", "changed", "superseded", "unpassed", "unknown", "invalid", "note", "already known"]) + "."
               + (" " + str(len(later)) + " more wait for the next read." if later else ""))
    if helper:
        board_phone_helper.keep_marks(project, slug, marks)
        print("\n".join([counted] + ([refused] if refused else []) + said))
        return
    board = board_with_versions(server)[0]
    copy = next((m for m in board["meta"] if m["id"] == "mirror"), {})
    settings = next((m for m in board["meta"] if m["id"] == "settings"), {})
    answer = ping(server) or {}
    if off:
        mirror.record_listings(state, [{"collection": "replies", "docs": [{"id": r["id"], "version": r["version"]} for r in listed]}])
    for reply_id in kept:  # a reply not imported stays on the page, for the next tick of the box
        state["docs"].pop("replies/" + reply_id, None)
    mirror.age_replies(state["docs"], mirror.copied_refs(data_dir), now)
    poll = None if off_plan else {"data": poll_doc(copy, settings, mirror.has_copied_ask(board), answer.get("active") is True), "always": True}
    ops, cards, asks = mirror.plan(data_dir, state["docs"], now, off_plan, poll, marks)
    state["pending"] = print_plans(ops, cards, asks, {"slug": slug, "shellVersion": mirror.SHELL_VERSION})
    save_state(path, pages, slug, state)
    print(counted)
    if box_off and not off:
        print("The phone box is off: no card text was planned for the page, only its switched-off state.")
    for line in ([refused] if refused else []) + said + ["A pasted line did not read: " + line for line in unread]:
        print(line)


def is_old_page(copy, slug):
    """True for meta/mirror's own page when it is a database page from before 0.35.0 (no shellVersion): the person
    deletes it, and it is never written again."""
    shell = copy.get("shellVersion")
    has_shell = isinstance(shell, int) and not isinstance(shell, bool)
    return bool(slug) and slug == copy.get("slug") and copy.get("format") == "db" and not has_shell


def old_page_answer(copy, slug):
    """What a plan or a read prints for a page from before 0.35.0: no ops, a new page to make, and the old page to
    keep as orphanSlug and name to the person once, since it still holds card text."""
    url = str(copy.get("url") or "")
    return {"ops": [], "cards": 0, "asks": 0, "changed": False, "slug": slug, "newPage": True, "shellVersion": mirror.SHELL_VERSION,
            "orphanSlug": slug, "orphanUrl": url,
            "tell": "The phone page from before 0.35.0 is no longer written and still holds card text: delete it on claude.ai"
                    + (" (" + url + ")" if url else "") + "."}


def team_push_text(board, item_ids):
    """The push line for the team notes among these items, when none of them is another ask: board_push leaves team
    cards out. "Bob wrote to you (W5)" for a note, "Bob answered (W12)" for an answer, wherever it came to, as many as fit; with numbers only "W5, W12 need you".
    Never a word of a teammate or a title."""
    wanted = set(item_ids)
    cards = {card["id"]: card for card in board["streams"] if not card.get("archived") or is_on_ice(card)}
    found = [(cards[item["stream"]], item) for item in board["items"] if item["id"] in wanted and item.get("askedBy") == "team" and isinstance(item.get("by"), dict)
             and item.get("status") == "open" and item.get("stream") in cards]
    if not found:
        return ""
    settings = next((m for m in board["meta"] if m["id"] == "settings"), {})
    said = [who_wrote(item, card) for card, item in found]
    while len(said) > 1 and len(", ".join(said)) > board_push.LIMIT:
        said.pop()
    if settings.get("pushNumbersOnly") is True or len(", ".join(said)) > board_push.LIMIT:
        return board_push.names(list(dict.fromkeys(card_label(card) or "a card" for card, _ in found)))
    return ", ".join(said)


def print_push_text(project, item_ids, card_ids, session):
    """Prints the push line for these items (see board_push.py), or, when none of them asks the person, for these
    cards (done, results, due, unblocked, as meta/settings.pushKinds allows), or nothing. An item that woke a blocked
    card (wake_items) pushes only as its card's kind unblocked, and the ask of a run whose recurring card is ticked as its card's
    kind results (board_results). The results, the asks of agents the board runs and the team notes among them that the
    waiter woke for (pushedAt null) get pushedAt, so it does not wake for them again. A line for new asks or a run's, while the
    phone page is published, writes meta/mirror.pushAt, the start of the read schedule; run by the home session, which
    has just refreshed the page, also polledAt, so the waiter does not read again at once."""
    data_dir = board_dir(project) / "data"
    if not data_dir.is_dir():
        sys.exit("No board data in " + str(project) + ".")
    versions = read_versions(data_dir, "items")  # first: a version older than the text read only refuses the stamp
    data = mirror.read_data(data_dir)
    readable = ids_among(item_ids, data["streams"], data["items"])
    item_ids = [readable.get(item_id, item_id) for item_id in item_ids]
    copy = next((m for m in data["meta"] if m["id"] == "mirror"), {})
    published = board_phone.box_on(copy)
    link = str(copy.get("url") or "") if published and str(copy.get("url") or "").startswith("https://") else ""
    woken = board_push.wake_items(data, item_ids)  # these push only as the kind unblocked
    # A run's result goes out as the kind results, whatever the cog says, and once: by its ask or its card, whichever comes first.
    marked = {item["id"]: item["stream"] for item in data["items"] if board_results.is_result(item) and (item["id"] in item_ids or item.get("stream") in card_ids)}
    due = {item["id"]: item for _, item in board_results.waiting(data, utc_now()) if item["id"] in marked}
    # Asks of agents the board runs (board_agent_asks): once each. A card one finished goes out as the kind done.
    agents = {item["id"]: item for item in data["items"] if item["id"] in item_ids and board_agent_asks.is_marked(item)}
    agents_due = {item["id"]: card for card, item in board_agent_asks.waiting(data, utc_now()) if item["id"] in agents}
    finished = [card["id"] for item_id, card in agents_due.items() if board_items.is_finish_ask(agents[item_id])]
    asked = [item_id for item_id in item_ids if item_id not in woken and item_id not in marked and (item_id not in agents or item_id in agents_due)]
    card_ids = [card_id for card_id in card_ids if card_id not in marked.values()]
    ask_line = board_push.push_text(data, asked, link, finished)
    team_line = "" if ask_line else team_push_text(data, asked)
    results = [marked[item_id] for item_id in due]
    # The phone can answer a run's ask, but for a digest's Read: its line starts the reads as an ask's does.
    starts_reads = ask_line or (not team_line and any(not board_items.is_read_ask(item) for item in due.values()))
    line = ask_line or team_line or board_push.card_push_text(data, card_ids + list(woken.values()) + results + finished, link, results)
    if ask_line or team_line:  # a result on another card waits for a line of its own
        asked_on = {item["stream"] for item in data["items"] if item["id"] in asked}
        marked = {item_id: card_id for item_id, card_id in marked.items() if card_id in asked_on or item_id not in due}
    if line:
        print(line)
        board_stats.count(board_dir(project), "rb.phone.replies_pushes", event="push")
    unpushed = {item["id"]: versions.get(item["id"]) for item in data["items"]
                if "pushedAt" in item and item["pushedAt"] is None and (item["id"] in marked or item["id"] in agents or (item["id"] in item_ids and item.get("askedBy") == "team"))}
    if unpushed:
        stamp_pushed(connect(project), unpushed)
    if starts_reads and published:
        at = board_phone.iso_ms(utc_now())
        update_mirror_meta(connect(project), dict({"pushAt": at}, **({"polledAt": at} if session and session == pointer(project).get("session") else {})))


def read_versions(data_dir, collection):
    """{id: version} of a collection's documents in the board's data files."""
    folder = data_dir / collection
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    return {doc["id"]: doc["version"] for doc in (json.loads(f.read_text(encoding="utf-8")) for f in files)}


def stamp_pushed(server, versions):
    """Stamps pushedAt on each item ({id: the version its pushed text was read at}), pinned on that version. An item
    that changed since (a second reply rewrote it) is refused and stays unstamped, so the next wake pushes its new
    text."""
    at = iso(utc_now())
    for item_id, version in versions.items():
        status, answer = request(server, "POST", "/api/write", {"writes": [{"op": "update", "collection": "items", "doc_id": item_id, "data": {"pushedAt": at}, "if_version": version}]})
        if status != 409:
            checked(status, answer)


def stamp_named(server, lines, field):
    """Sets `told` or `pushed` on these lines of meta/named. The server adds lines to it meanwhile, so the write is pinned on the version read."""
    for _ in range(5):
        doc = get_doc(server, "meta", board_shared.NAMED)
        if doc is None:
            return
        write = {"op": "update", "collection": "meta", "doc_id": board_shared.NAMED, "data": {"lines": board_shared.stamped(doc["data"].get("lines") or [], lines, field)}, "if_version": doc["version"]}
        status, answer = request(server, "POST", "/api/write", {"writes": [write]})
        if status != 409:
            checked(status, answer)
            return


def restore(server, snapshot_path):
    collections = snapshot.check_snapshot(snapshot_path, json.loads(snapshot_path.read_text(encoding="utf-8")))
    board = read_board(server)
    if board["streams"] or board["items"]:
        sys.exit("Refusing to restore: the board is not empty (streams " + str(len(board["streams"])) + ", items " + str(len(board["items"])) + "). Restore only into a board that has no cards and no items.")
    writes = [{"op": "set", "collection": name, "doc_id": doc["id"], "data": doc["data"]} for name, docs in collections.items() for doc in docs]
    # Marked as a restore, so the server keeps cards parked before parking needed its fields.
    checked(*request(server, "POST", "/api/write", {"writes": writes, "restore": True}))
    for name in snapshot.COLLECTIONS:
        expected = len(collections.get(name, []))
        print(name + ": " + str(len(list_docs(server, name))) + " documents, snapshot " + str(expected))


# The meters' feed. The agent passes the context window and the quotas only to the status line command, so
# meters-setup points the person's status line at a small script that feeds the board and then shows the status line
# they had, unchanged. The settings file, the folder, the command and the script come from the agent adapter (Claude
# Code's only so far). It asks before it changes anything.

OUR_SCRIPT = "river-board/statusline.py"  # a status line command that names it is ours, however its path is spelled
OLD_LINE_NOTE = ("If a status line script of yours still has the line from an older river-board that writes the meters with jq "
                 "(it contains .claude/board/meters), you can delete it. The board reads that file too until you do.")



def is_ours(line):
    return isinstance(line, dict) and OUR_SCRIPT in str(line.get("command") or "")


def read_settings(path):
    """The bytes of settings.json (None when there is no file) and its object. Stops on a file that is not a JSON
    object."""
    raw = path.read_bytes() if path.exists() else None
    try:
        settings = json.loads(raw) if raw is not None else {}
    except ValueError:
        settings = None
    if not isinstance(settings, dict):
        sys.exit(str(path) + " is not a valid JSON object. Fix it, then run meters-setup again. Nothing was changed.")
    return raw, settings


def read_wrapped(path):
    """The status line saved in wrapped.json, or None when there is none. Stops on a file that is not JSON."""
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except ValueError:
        sys.exit(str(path) + " does not read as JSON. Nothing was changed.")


def unwritable(paths):
    """The first of these paths, or of the folders that would hold them, that cannot be written, or None."""
    for path in paths:
        while not path.exists():
            path = path.parent
        if not os.access(path, os.W_OK):
            return path
    return None


def confirmed(yes):
    if yes:
        return True
    try:
        return input("Proceed? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def stop_if_changed(path, raw):
    """settings.json must still hold the bytes the plan was built on, or a change made meanwhile would be lost."""
    if (path.read_bytes() if path.exists() else None) != raw:
        sys.exit(str(path) + " changed while you were answering. Nothing was changed. Run meters-setup again.")


def replace_file(path, data):
    """Writes the bytes to a temporary file of its own beside the file, with the file's mode when it exists, then
    renames it onto the file: no reader sees half a file, and two writers at once never share a temporary file."""
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".river-board.tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        if path.exists():
            shutil.copymode(path, temporary)
        board_platform.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def write_settings(path, settings):
    """Every key kept in its order, 2 space indent, a final newline. The link is followed, so a link stays a link."""
    real = path.resolve()
    real.parent.mkdir(parents=True, exist_ok=True)
    replace_file(real, (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def install_scripts(folder, adapter=None):
    """Each copy is replaced whole, so a status line draw never runs half a file."""
    folder.mkdir(parents=True, exist_ok=True)
    replace_file(folder / "board_meters.py", (HERE / "board_meters.py").read_bytes())
    replace_file(folder / "statusline.py", (adapter or agent.current()).STATUS_LINE_SCRIPT.encode("utf-8"))
    replace_file(folder / SCRIPTS_VERSION, (plugin_version() or "").encode("utf-8"))


@contextlib.contextmanager
def settings_lock(folder):
    """Held while settings.json is read again and changed, so setups that run at once (sessions that start together)
    take turns. Waits up to LOCK_SECONDS for the one before."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "settings.lock", "a") as lock:
        deadline = time.monotonic() + LOCK_SECONDS
        while not board_platform.lock_exclusive(lock):
            if time.monotonic() > deadline:
                sys.exit("Another river-board setup kept " + str(folder / "settings.lock") + " for " + str(LOCK_SECONDS) + " seconds. Nothing was changed. Run meters-setup again.")
            time.sleep(0.05)
        try:
            yield
        finally:
            board_platform.unlock(lock)


def project_notes(project, user_settings):
    """A project's own statusLine wins over the user's, so the board is not fed in that project: one note for each of
    the project's settings files that sets one."""
    notes = []
    for path in agent.current().project_settings_paths(project):
        if path.resolve() == user_settings.resolve():
            continue
        try:
            line = json.loads(path.read_text(encoding="utf-8")).get("statusLine")
        except (OSError, ValueError, AttributeError):
            continue
        if line is not None and not is_ours(line):
            notes.append("Note: " + str(path) + " sets its own statusLine. It wins over your user settings in this project, so the board's meters are not fed here.")
    return notes


def print_project_note(project, user_settings):
    for note in project_notes(project, user_settings):
        print(note)


def refresh_setup(project, folder, settings_path):
    """The meters are set up already: refresh the copied scripts, and drop a wrapped.json that names our own script."""
    install_scripts(folder)
    (folder / HOOK_FAILED).unlink(missing_ok=True)
    print("The board's meters are set up already in " + str(settings_path) + ". Refreshed " + str(folder / "board_meters.py") + " and " + str(folder / "statusline.py") + ".")
    wrapped_path = folder / "wrapped.json"
    if is_ours(read_wrapped(wrapped_path)):
        wrapped_path.unlink()
        print("Dropped " + str(wrapped_path) + ": it named river-board's own status line, which would call itself.")
    print_project_note(project, settings_path)


def decline(folder):
    """The person's undo: the hook does not set the meters up while this file exists."""
    (folder / DECLINED).write_text(utc_now().isoformat() + "\n", encoding="utf-8")
    (folder / HOOK_FAILED).unlink(missing_ok=True)
    print(DECLINED_NOTE)


def meters_setup(project, undo, yes):
    """Prints the change, asks, and makes it. Returns {"backup": the backup of settings.json, or None when there was no
    settings.json} when it pointed the status line at the meters script, else None. The change is made under
    settings_lock, after settings.json is read again: a setup that finds the meters set up meanwhile only refreshes."""
    if board_platform.windows():
        sys.exit("The board's meters are not available on Windows in this version. Everything else works without them.")
    adapter = agent.current()
    if adapter.METERS_UNAVAILABLE:
        sys.exit(adapter.METERS_UNAVAILABLE)
    folder, settings_path = adapter.river_board_folder(), adapter.settings_path()
    wrapped_path = folder / "wrapped.json"
    raw, settings = read_settings(settings_path)
    current = settings.get("statusLine")
    ours = is_ours(current)
    if undo and not ours:
        print("\n".join(["The board's meters are not set up in " + str(settings_path) + ". Your status line stays as it is.",
                         "writes:", "  " + str(folder / DECLINED) + "  (so that the plugin's install option does not set the meters up)"]))
        blocked = unwritable([folder])
        if blocked:
            sys.exit("Cannot write " + str(blocked) + ": it is read-only. Nothing was changed.")
        if not confirmed(yes):
            print("Nothing changed.")
            return None
        folder.mkdir(parents=True, exist_ok=True)
        print("Done.")
        decline(folder)
        return None
    blocked = unwritable([settings_path.resolve(), settings_path.resolve().parent, folder])
    if blocked:
        sys.exit("Cannot write " + str(blocked) + ": it is read-only. Nothing was changed.")
    # Microseconds in the name, so two runs within a second never share a backup.
    backup = settings_path.with_name(settings_path.name + ".before-river-board-" + utc_now().strftime("%Y%m%dT%H%M%S%fZ"))
    backup_line = ["  " + str(backup) + "  (a copy of settings.json as it is now)"] if raw is not None else []

    if undo:
        previous = read_wrapped(wrapped_path)
        dropped = is_ours(previous)
        if dropped:
            previous = None
        print("\n".join(["This changes statusLine in " + str(settings_path),
                         "  from: " + json.dumps(current, ensure_ascii=False),
                         "  to:   " + (json.dumps(previous, ensure_ascii=False) if previous is not None else "none (the key is removed)"),
                         "writes:"] + backup_line + ["  " + str(folder / DECLINED) + "  (so that the plugin's install option does not set the meters up again)",
                                                     "and removes " + str(wrapped_path) + ". The scripts in " + str(folder) + " and the backups stay."]))
        if dropped:
            print("wrapped.json names river-board's own status line, which would call itself, so it is not put back.")
        if not confirmed(yes):
            print("Nothing changed.")
            return None
        with settings_lock(folder):
            stop_if_changed(settings_path, raw)
            if raw is not None:
                backup.write_bytes(raw)
            if previous is None:
                del settings["statusLine"]
            else:
                settings["statusLine"] = previous
            write_settings(settings_path, settings)
            wrapped_path.unlink(missing_ok=True)
            print("Done. The previous status line is back.")
            board_stats.count(board_dir(project), "rb.cli.meters_setup", action="undo")
            decline(folder)
        return None

    if ours:
        refresh_setup(project, folder, settings_path)
        return None
    if current is not None and not isinstance(current, dict):
        sys.exit("statusLine in " + str(settings_path) + " is not an object. Nothing was changed.")
    command = adapter.STATUS_LINE_COMMAND
    new = {"type": "command", "command": command} if current is None else dict(current, command=command)
    wrapped_line = ["  " + str(wrapped_path) + "  (your status line as it is now, which statusline.py keeps showing)"] if current is not None else []
    print("\n".join(["This changes statusLine in " + str(settings_path),
                     "  from: " + (json.dumps(current, ensure_ascii=False) if current is not None else "none"),
                     "  to:   " + json.dumps(new, ensure_ascii=False),
                     "writes:"] + backup_line + ["  " + str(folder / "board_meters.py"), "  " + str(folder / "statusline.py")] + wrapped_line))
    if not confirmed(yes):
        print("Nothing changed.")
        return None
    with settings_lock(folder):
        if is_ours(read_settings(settings_path)[1].get("statusLine")):
            refresh_setup(project, folder, settings_path)  # another setup, a session that started at the same time, came first
            return None
        stop_if_changed(settings_path, raw)
        if raw is not None:
            backup.write_bytes(raw)
        install_scripts(folder)
        if current is not None:
            wrapped_path.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            wrapped_path.unlink(missing_ok=True)  # left from an earlier setup whose status line was removed by hand
        settings["statusLine"] = new
        write_settings(settings_path, settings)
        (folder / DECLINED).unlink(missing_ok=True)
        (folder / HOOK_FAILED).unlink(missing_ok=True)
    print("Done. The board's meters show after the status line's next draw, in every project with a board. Undo with: meters-setup --undo")
    board_stats.count(board_dir(project), "rb.cli.meters_setup", action="setup")
    if current is not None:
        print(OLD_LINE_NOTE)
    print_project_note(project, settings_path)
    return {"backup": backup if raw is not None else None}


# The plugin's SessionStart hook. With the feed_meters option on, it sets the meters up as `meters-setup --yes` would,
# unless the person undid them: the undo writes DECLINED, and only a later meters-setup removes it. With the meters
# set up, it refreshes the two copied scripts when they differ from this plugin's, so an update needs nothing. It never
# undoes anything. A failure that stays (a read-only settings.json, say) would repeat at every start, resume, clear and
# compact: HOOK_FAILED keeps its reason, and the hook says a reason only when it differs from the one kept there.

OPTION = "feed_meters"
DECLINED = "declined"
SCRIPTS_VERSION = "scripts_version"   # the plugin version that wrote the two copied scripts
DECLINED_NOTE = "The plugin's install option will not set the meters up again. To turn them back on: /river-board:board meters"
HOOK_FAILED = "hook_failed"
LOCK_SECONDS = 5


def option_on():
    """The option's string form is not documented: true, 1 and yes count, in any case."""
    return agent.current().plugin_option(OPTION).strip().lower() in ("true", "1", "yes")


def copies_differ(folder, adapter=None):
    """True when a copied script is missing or is not this plugin's."""
    try:
        return ((folder / "board_meters.py").read_bytes() != (HERE / "board_meters.py").read_bytes()
                or (folder / "statusline.py").read_text(encoding="utf-8") != (adapter or agent.current()).STATUS_LINE_SCRIPT)
    except OSError:
        return True


def failure_is_new(folder, reason):
    """Keeps the reason in HOOK_FAILED. False when it holds this reason already: the person has been told."""
    path = folder / HOOK_FAILED
    try:
        if path.read_text(encoding="utf-8") == reason:
            return False
    except OSError:
        pass
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(reason, encoding="utf-8")
    except OSError:
        pass  # a folder that cannot be written: the reason is said again at the next start
    return True


def newer_scripts_there(folder):
    """True when a newer plugin wrote the copies: a session that did not reload its plugin still runs the older one."""
    try:
        theirs = version_tuple((folder / SCRIPTS_VERSION).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    mine = version_tuple(plugin_version())
    return theirs is not None and mine is not None and theirs > mine


def renew_scripts():
    """Replaces the two copied scripts when they are not this plugin's, for `start` and for a server that starts: after an
    update with /reload-plugins no session starts, so the hook below does not run. Like the hook only where the meters are
    set up, and settings.json is only read. It is Claude Code's status line, whichever agent this runs for. A failure is
    left to the hook, which says it."""
    if board_platform.windows() or os.environ.get("RIVER_BOARD_NO_METERS"):
        return
    adapter = agent.AGENTS["claude"]
    folder = adapter.river_board_folder()
    try:
        current = json.loads(adapter.settings_path().read_text(encoding="utf-8")).get("statusLine")
        if is_ours(current) and not (folder / DECLINED).exists() and copies_differ(folder, adapter) and not newer_scripts_there(folder):
            install_scripts(folder, adapter)
    except (OSError, ValueError, AttributeError):
        pass


def meters_hook(project):
    """Prints nothing when there is nothing to do or nothing to say, else one line of hook JSON whose systemMessage
    tells the person what it did, or why it could not. Any failure ends here: the session is never blocked."""
    if board_platform.windows() or os.environ.get("RIVER_BOARD_NO_METERS"):
        return  # RIVER_BOARD_NO_METERS: set by the scenario tests, whose conversations run in the person's own home folder
    folder, settings_path = agent.current().river_board_folder(), agent.current().settings_path()
    try:
        try:
            current = json.loads(settings_path.read_text(encoding="utf-8")).get("statusLine")
        except (OSError, ValueError, AttributeError):
            current = None  # a settings.json that does not read: the setup below says why, when the option is on
        if is_ours(current):
            if copies_differ(folder):
                install_scripts(folder)
            return
        if not option_on() or (folder / DECLINED).exists():
            return
        with contextlib.redirect_stdout(io.StringIO()):
            done = meters_setup(project, False, True)
        if done is None:
            return  # another session set the meters up first
        backup_text = " (backup: " + str(done["backup"]) + ")" if done["backup"] else ""
        message = "\n".join(["river-board pointed your status line at its meters script" + backup_text + ". Undo: /river-board:board meters off."]
                            + project_notes(project, settings_path))
    except BaseException as error:  # meters_setup stops with SystemExit and a reason
        reason = str(error.code if isinstance(error, SystemExit) else (str(error) or type(error).__name__))
        if not failure_is_new(folder, reason):
            return
        message = "river-board could not set up the board's meters: " + reason
    print(json.dumps({"systemMessage": message}))


# The command line.

def data_argument(args):
    if (args.data is None) == (args.file is None):
        sys.exit("Give the data with --data or with --file, not both.")
    data = json.loads(args.data) if args.data is not None else json.loads(Path(args.file).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        sys.exit("The data must be a JSON object.")
    return data


def batch_writes(path):
    writes = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(writes, list):
        sys.exit("A batch file holds a JSON list of writes.")
    for entry in writes:
        if "file_path" in entry:
            entry["data"] = json.loads(Path(entry.pop("file_path")).read_text(encoding="utf-8"))
    return writes


def query_value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def parse_arguments():
    parser = argparse.ArgumentParser(description="The session's side of the board.")
    parser.add_argument("--project")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("--link", action="store_true", help="print an address that opens the board in any browser of this computer, once and within two minutes")
    start.add_argument("--new-key", action="store_true", help="end the keys of all browsers that open this board, and the board's token")
    get = commands.add_parser("get")
    get.add_argument("collection")
    get.add_argument("doc_id")
    commands.add_parser("read").add_argument("card")
    commands.add_parser("list").add_argument("collection")
    query = commands.add_parser("query")
    query.add_argument("collection")
    query.add_argument("conditions", nargs="*")
    for name in ("set", "update"):
        command = commands.add_parser(name)
        command.add_argument("collection")
        command.add_argument("doc_id")
        command.add_argument("--data")
        command.add_argument("--file")
        command.add_argument("--if-version", type=int)
        command.add_argument("--person-said-so", action="store_true")
    batch = commands.add_parser("batch")
    batch.add_argument("file")
    batch.add_argument("--person-said-so", action="store_true")
    block = commands.add_parser("block")
    block.add_argument("card")
    block.add_argument("--by", required=True)
    block.add_argument("--note")
    commands.add_parser("unblock").add_argument("card")
    finish = commands.add_parser("finish")
    finish.add_argument("card")
    finish.add_argument("--text", required=True)
    commands.add_parser("reopen").add_argument("card")
    for name in ("backlog", "ice"):
        commands.add_parser(name).add_argument("card")
    knowledge = commands.add_parser("knowledge").add_subparsers(dest="knowledge_command", required=True)
    knowledge.add_parser("list").add_argument("--kind", choices=board_knowledge.KINDS)
    knowledge.add_parser("find").add_argument("words")
    know_get = knowledge.add_parser("get")
    know_used = knowledge.add_parser("used")
    for one in (know_get, know_used):
        one.add_argument("name")
        one.add_argument("--card")
    know_word = know_used.add_mutually_exclusive_group(required=True)
    for said in ("helped", "wrong"):
        know_word.add_argument("--" + said, dest="said", action="store_const", const=said)
    know_used.add_argument("--why")
    knowledge.add_parser("compare")
    knowledge.add_parser("skills").add_argument("--remove", action="store_true")
    know_draft = knowledge.add_parser("draft")
    know_draft.add_argument("--draft")
    know_draft.add_argument("--entry")
    know_draft.add_argument("--card")
    for name in ("--title", "--sentence", "--tags", "--text"):
        know_draft.add_argument(name)
    know_draft.add_argument("--kind", choices=board_knowledge.KINDS)
    know_draft.add_argument("--scope", choices=board_knowledge.SCOPES)
    waiting = commands.add_parser("wait").add_mutually_exclusive_group(required=True)
    waiting.add_argument("--session")
    waiting.add_argument("--phone", action="store_true")  # the helper's waiter, see board_phone_helper.py
    commands.add_parser("phone-helper").add_argument("action", choices=["start", "status", "stop", "hook"])
    commands.add_parser("status").add_argument("--session")
    card = commands.add_parser("new-card")
    card.add_argument("doc_id")
    card.add_argument("title")
    card.add_argument("--owner")
    card.add_argument("--area", "--board")  # a board on the page is an area in the code
    card.add_argument("--parent")
    under = commands.add_parser("move-under")
    under.add_argument("doc_id")
    under.add_argument("parent")
    commands.add_parser("move-out").add_argument("doc_id")
    commands.add_parser("next-due").add_argument("doc_id")
    commands.add_parser("check").add_argument("--session")
    digest = commands.add_parser("digest")
    digest.add_argument("--since")
    digest.add_argument("--format", choices=["md", "json"], default="md")
    commands.add_parser("snapshot")
    copy_command = commands.add_parser("mirror")
    copy_command.add_argument("--off", action="store_true")
    copy_command.add_argument("--slug")
    copy_command.add_argument("--record", nargs="+")
    copy_command.add_argument("--session")
    copy_command.add_argument("--replies")
    copy_command.add_argument("--paste")
    copy_command.add_argument("--read-mode")
    copy_command.add_argument("--poll-error")
    push = commands.add_parser("push-text")
    push.add_argument("item_ids", nargs="*")
    push.add_argument("--card", action="append", default=[])
    push.add_argument("--session")
    push.add_argument("--quota", metavar="AGENT:WINDOW")
    push.add_argument("--named", action="store_true")
    commands.add_parser("restore").add_argument("file")
    setup = commands.add_parser("meters-setup")
    setup.add_argument("--undo", action="store_true")
    setup.add_argument("--yes", action="store_true")
    setup.add_argument("--hook", action="store_true")
    work = commands.add_parser("work").add_subparsers(dest="work_command", required=True)
    work_add = work.add_parser("add")
    work_add.add_argument("card")
    work_add.add_argument("--repo", required=True)
    work_add.add_argument("--subject", required=True)
    work_note = work.add_parser("note")
    work_note.add_argument("card")
    work_note.add_argument("--review")
    work_note.add_argument("--tests")
    work.add_parser("sync")
    work.add_parser("backfill")
    commands.add_parser("overview-input").add_argument("--since", choices=list(board_overview.WINDOWS), required=True)
    save = commands.add_parser("overview-save")
    save.add_argument("file")
    save.add_argument("--session")
    commands.add_parser("boards")
    commands.add_parser("sessions")
    checkup = commands.add_parser("doctor")
    checkup.add_argument("--session")
    checkup.add_argument("--agent", choices=sorted(agent.AGENTS))
    initialize = commands.add_parser("init")
    initialize.add_argument("--agent", choices=sorted(agent.AGENTS) + ["all"])
    initialize.add_argument("--yes", action="store_true")
    initialize.add_argument("--undo", action="store_true")
    team = commands.add_parser("team").add_subparsers(dest="team_command", required=True)
    team_join = team.add_parser("join")
    team_join.add_argument("link")
    team_join.add_argument("--tz")
    team.add_parser("leave")
    team_share = team.add_parser("share").add_mutually_exclusive_group(required=True)
    team_share.add_argument("--new-only", action="store_true")
    team_share.add_argument("--all", action="store_true")
    team.add_parser("visibility").add_argument("visibility", choices=["public", "private"])
    team_send = team.add_parser("send")
    team_send.add_argument("--to", required=True)
    team_send.add_argument("--text", required=True)
    team_send.add_argument("--fyi", action="store_true")
    team_send.add_argument("--card")
    team_send.add_argument("--no-track", action="store_true")
    team_send.add_argument("--title")
    team_send.add_argument("--expects", choices=board_notes.EXPECTS)
    joining = commands.add_parser("join")
    joining.add_argument("folder")
    joining.add_argument("--session", required=True)
    return parser.parse_args()


def knowledge_command(server, args, session):
    """What the person keeps, for a session: list, find and get show what they said yes to, used says whether it helped, and draft writes something for them to look at.
    compare is for the person: what a search by words would have offered, beside what was opened (board_uses.py)."""
    if args.knowledge_command == "draft":
        fields = {"title": args.title, "description": args.sentence, "tags": args.tags, "text": args.text, "kind": args.kind, "scope": args.scope}
        body = {"action": "draft", "draft": args.draft, "entry": args.entry, "card": args.card, "agent": agent.current().SHORT_NAME, "fields": fields}
        held = checked(*request(server, "POST", "/api/knowledge", body))["draft"]
        if held.get("begun"):
            print("Filled in: " + ", ".join(held["filled"]) + ". The person sees it now, and saves it or not. Nothing is left to do for it.")
            return
        print("Draft " + held["id"] + ": " + (held["fields"]["title"] or held["fields"]["description"]).rstrip(".") + ". It is kept once the person says yes to it on the page.")
        return
    if args.knowledge_command == "get":
        found = checked(*request(server, "POST", "/api/knowledge", {"action": "get", "name": args.name, "card": args.card, "session": session}))
        entry = found["entry"]
        print("\n".join([entry_line(entry), "From: " + ", ".join(part for part in (entry["fromCard"], entry["fromBy"], entry["fromDate"]) if part)]
                        + (["It has to do with words of " + entry["fromWords"] + ", a teammate."] if entry["fromWords"] else []) + (["Not in use since " + entry["onIce"][:10] + ": old, do not go by it."] if entry["onIce"] else [])
                        + PERSONS_WORD.get((entry["uses"]["yours"] or {}).get("said"), []) + (["", entry["text"]] if entry["text"] else [])))
        if found["counted"]:
            print("(Not counted as opened: " + found["counted"] + ".)", file=sys.stderr)
        elif not found["card"]:
            print(NO_CARD, file=sys.stderr)
        return
    if args.knowledge_command == "used":
        body = {"action": "used", "name": args.name, "said": args.said, "why": args.why, "card": args.card, "session": session, "agent": agent.current().SHORT_NAME}
        noted = checked(*request(server, "POST", "/api/knowledge", body))
        print("Noted." + (" The person is asked about it in their drawer." if noted["asks"] else " The person said that it is right: go by it." if noted["right"] else ""))
        if not noted["card"]:
            print(NO_CARD, file=sys.stderr)
        return
    if args.knowledge_command == "compare":
        print_compared(checked(*request(server, "GET", "/api/knowledge?compare=1")))
        return
    words = args.words if args.knowledge_command == "find" else ""
    found = checked(*request(server, "GET", "/api/knowledge" + ("?find=" + quote(words, safe="") if words else "")))["entries"]
    if not words:
        found = [entry for entry in found if entry["confirmed"] and entry["here"] and not entry["onIce"] and args.kind in (None, entry["kind"])]
    print("\n".join(entry_line(entry) + (" (more: knowledge get)" if entry["hasText"] else "") for entry in found) or "Nothing is kept" + (" with these words" if words else "") + ".")


NO_CARD = "(Counted for no card, since it is not clear which one this is for. Say it with --card <card>.)"
PERSONS_WORD = {"wrong": ["The person says that this is wrong, and has not changed it yet: do not go by it."], "helped": ["The person says that this helped."]}


def print_compared(found):
    print("Since " + found["since"] + ", what a search by words would have offered beside what agents opened. Nobody was shown the offers.")
    for name, words in (("offeredAndOpened", "Offered and opened"), ("offeredOnly", "Offered and not opened"), ("openedOnly", "Opened and not offered")):
        print(words + ": " + str(len(found[name])))
        for card, entry in found[name]:
            print("  " + card + " " + entry)
    print("Opened for no card that is known: " + str(found["noCard"]))
    if found["silentCards"] or found["silent"]:
        print("Left out: " + str(found["silentCards"]) + (" card" if found["silentCards"] == 1 else " cards") + " of an agent that cannot say what it opened" + (" (" + ", ".join(found["silent"]) + ")" if found["silent"] else "") + ".")


def entry_line(entry):
    return entry["name"] + " | " + entry["kind"] + ", " + entry["updated"][:10] + " | " + (entry["title"] + ": " if entry["title"] else "") + entry["description"] + (" [" + ", ".join(entry["tags"]) + "]" if entry["tags"] else "")


def doctor(given, session, adapter, by_agent=False):
    """Prints doctor's lines for the board this folder works on, or the one --project names, as `adapter`'s agent
    sees it, and, for information, the boards that record this conversation when the folder's board is not one of
    them. With by_agent (doctor --agent), the hook lines count only that agent's sessions. Starts no server.
    Returns the exit code."""
    start = Path(given or ".").resolve()
    found = (start if (start / ".claude" / "board.json").is_file() else None) if given else find_project(start)
    folder, default_session = board_folder(found) if found else (start, None)
    server = read_server_file(folder) if found else None
    answer = ping(server) if server else None
    seen = board_doctor.read_seen(board_dir(folder)) if found else {}
    print("river-board doctor: " + adapter.DISPLAY_NAME + ", " + (str(folder) + (" (joined from " + str(found) + ")" if folder != found else "") if found else "no board found from " + str(start)))
    lines = board_doctor.report(adapter, found or start, found is not None, answer, seen, session or default_session,
                                adapter.session_id(), plugin_version(), by_agent=by_agent)
    if found:
        board_stats.doctor_run(board_dir(folder), lines)
    recorded = recorded_boards(adapter.session_id()) if given is None else []
    on_this_board = found and (any(same_folder(folder, entry["project"]) for entry in recorded)
                               or recorded_names(board_dir(folder), adapter.session_id()) is not None)
    if recorded and not on_this_board:
        here = "not on the board found from this folder" if found else "and no board is found from this folder"
        lines.append(board_doctor.line("board", "info", "This conversation is " + "; ".join(board_names(entry) for entry in recorded) + ", " + here + "."))
    return board_doctor.print_report(lines)


def find_project(start):
    """The nearest folder that holds .claude/board.json: `start`, else the nearest of its parents, by real path. The
    search stops at the home folder, so a board.json in the home folder's parent or above is never found from inside
    it. Outside the home folder it goes up to /. None when no folder holds one. Only board.py's commands search
    upward: the meters feed and the Stop hook take their folder as it is, so the sessions in the folders below a
    board do not feed it."""
    ceiling = Path.home().resolve().parent
    folder = Path(start).resolve()
    for candidate in [folder, *folder.parents]:
        if candidate == ceiling:
            return None
        if (candidate / ".claude" / "board.json").is_file():
            return candidate
    return None


def no_board():
    return "No board here or in a parent folder. Open one with " + agent.current().BOARD_COMMAND + ", or join one."


def board_project(given):
    """The folder with the board's pointer: the folder --project names, else the nearest one from the current folder
    up. Exits with no_board when that folder has no pointer, before anything is started or written."""
    if given is not None:
        project = Path(given).resolve()
        found = project if (project / ".claude" / "board.json").is_file() else None
    else:
        found = find_project(Path.cwd())
    if found is None:
        sys.exit(no_board())
    return found


# The session record of every registered board, read from disk: which boards record this conversation.

def recorded_boards(conversation_id):
    """The registered boards whose folder still holds a local pointer and on which this conversation's waiter has
    listened, read from disk (recorded_names): {"project", "title", "names"} each, by folder. A board registered under
    two spellings counts once. Starts no server and makes no request."""
    folder = registry_dir()
    found = []
    for path in sorted(folder.glob("*.json")) if conversation_id and folder.is_dir() else []:
        try:
            project = Path(json.loads(path.read_text(encoding="utf-8"))["project"]).resolve()
        except (OSError, ValueError, KeyError, TypeError):
            continue
        local = pointer(project)
        if local.get("mode") != "local" or any(same_folder(project, entry["project"]) for entry in found):
            continue
        names = recorded_names(board_dir(project), conversation_id)
        if names is not None:
            found.append({"project": project, "title": local.get("title") or project.name, "names": names})
    return sorted(found, key=lambda entry: str(entry["project"]))


def recorded_names(folder, conversation_id):
    """The session names under which the conversation's waiter listened on the board whose data folder is `folder`,
    from its session record and its claude_ids.json (an older server writes only that one), or None when there are
    none. A conversation the record knows only from its hooks is not recorded there: in a workspace whose sessions all
    start in one folder, every conversation's hooks reach that folder's board."""
    entry = board_doctor.read_records(folder).get(conversation_id)
    try:
        claude_ids = json.loads((folder / "claude_ids.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        claude_ids = {}
    names = {name for name, sid in claude_ids.items() if sid == conversation_id} if isinstance(claude_ids, dict) else set()
    names |= set((entry or {}).get("names") or {})
    return sorted(names) if names else None


def board_names(entry):
    """"alpha on Test (/folder)" for an entry of recorded_boards."""
    return " and ".join(entry["names"] or ["a session with no name"]) + " on " + entry["title"] + " (" + str(entry["project"]) + ")"


def command_with_project(project):
    """The command this process runs, with --project <project> in front of it."""
    return board_platform.command_line(HERE / "board.py", "--project", Path(project), *sys.argv[1:])


told_no_pointer = []   # the line of a board found through the record, once it is printed


def command_board(given, listening=False, use_record=True):
    """The board folder and default session a command works on: board_folder of board_project, with the session
    record's check when no --project is given (`given`) and the agent gives this conversation's id. A folder whose
    board does not record the conversation, while another board does, ends the command with NOT_ITS_BOARD and the
    --project command for each ("listen" for a waiter, `listening`). A folder with no pointer works on the one board
    that records it, said once on stderr (stdout carries the command's JSON), with the conversation's name there as
    the default session when it has one name; several are listed, and none is no_board. Without `use_record` (a
    waiter's later passes) a folder with no pointer is no_board. Ends before anything is started or written."""
    conversation = agent.current().session_id() if given is None else ""
    if not conversation:
        return board_folder(board_project(given))
    found = find_project(Path.cwd())
    if found is None and not use_record:
        sys.exit(no_board())
    recorded = recorded_boards(conversation)
    if found is None and len(recorded) == 1:
        if not told_no_pointer:
            told_no_pointer.append(True)
            print("No board here or above: using " + recorded[0]["title"] + " (" + str(recorded[0]["project"]) + "), where this conversation is "
                  + " and ".join(recorded[0]["names"] or ["a session with no name"]), file=sys.stderr, flush=True)
        project, session = board_folder(recorded[0]["project"])
        return project, recorded[0]["names"][0] if len(recorded[0]["names"]) == 1 else session
    if found is None and recorded:
        lines = ["No board here or in a parent folder, and this conversation is on several boards. Run the command with --project:"]
        lines += ["  " + " and ".join(entry["names"] or ["a session with no name"]) + " on " + entry["title"] + ": " + command_with_project(entry["project"])
                  for entry in recorded]
        print("\n".join(lines), file=sys.stderr)
        sys.exit(1)
    if found is None:
        sys.exit(no_board())
    project, session = board_folder(found)
    if (recorded and not any(same_folder(project, entry["project"]) for entry in recorded)
            and recorded_names(board_dir(project), conversation) is None):
        verb = "listen" if listening else "run it"
        lines = ["This conversation is " + "; ".join(board_names(entry) for entry in recorded) + ", and " + (pointer(project).get("title") or project.name)
                 + " (" + str(project) + "), the board found from this folder, has no record of it."]
        lines += ["To " + verb + " on its own board: " + command_with_project(entry["project"]) for entry in recorded]
        lines += ["To " + verb + " on this one: " + command_with_project(found)]
        print("\n".join(lines), file=sys.stderr)
        sys.exit(NOT_ITS_BOARD)
    return project, session


def print_sessions(server, home):
    """board.py sessions: the latest row of each session name (board_doctor.session_report through the server), the
    home session first."""
    rows = [row for row in checked(*request(server, "GET", "/api/sessions"))["rows"] if row["latest"]]
    if home and not any(row["home"] for row in rows):
        print(home + home_words(agent.current().NAME) + " · no conversation recorded yet")
    for row in rows:
        print(session_line(row))


def home_words(agent_name):
    """Only an agent with a waiter reads the phone page."""
    adapter = agent.AGENTS.get(agent_name) or agent.current()
    return " (the home session)" if adapter.REPLIES_THROUGH_HOOKS else " (the home session: it reads the phone page)"


def session_line(row):
    def stamp(text):
        moment = parse_time(text)
        return moment.astimezone(timezone.utc).strftime("%m-%d %H:%M") + " UTC" if moment else "never"
    name = (row["name"] or "(no name)") + (home_words(row["agent"]) if row["home"] else "")
    if row.get("listening"):
        state = "listening"
    elif row.get("heard"):
        state = "last heard " + stamp(row["heard"])
    else:
        state = "hooks seen " + stamp(max((row[event] for event in board_doctor.EVENTS if row.get(event)), default=None))
    parts = [name, row["sid"], row["agentName"], state] + (["folder " + row["folder"]] if row.get("folder") else [])
    parts += ["no hooks: type /reload-plugins in that conversation"] if row.get("noHooks") else []
    parts.append("resume: " + row["resume"] if row["resume"] else "resume it from " + row["agentName"] + "'s list of sessions")
    return " · ".join(parts)


def count_command(args):
    """Counts which subcommand ran, on the board this folder works on. Never ends the command: a folder without a board counts nothing."""
    with contextlib.suppress(OSError, ValueError):
        found = Path(args.project).resolve() if args.project else find_project(Path.cwd())
        if found:
            here = pointer(found)
            folder = Path(here["board"]) if here.get("mode") == "joined" and isinstance(here.get("board"), str) else found
            board_stats.count(board_dir(folder), "rb.cli.commands", command=args.command)


def main():
    board_platform.utf8_console()
    args = parse_arguments()
    count_command(args)
    # boards, join and meters-setup need no board: they work on the folder itself.
    project = Path(args.project or ".").resolve()
    if args.command == "meters-setup" and args.hook:
        # The SessionStart hook also records the check_updates option for the board's server (see board_updates).
        board_updates.record_choice()
        meters_hook(Path(agent.current().project_dir() or project).resolve())
        return
    if args.command == "meters-setup":
        meters_setup(project, args.undo, args.yes)
        return
    if args.command == "boards":
        list_boards(project)
        return
    if args.command == "knowledge" and args.knowledge_command == "skills":
        board_skills.command(args.remove)
        return
    if args.command == "doctor":
        sys.exit(doctor(args.project, args.session, agent.AGENTS[args.agent] if args.agent else agent.current(), bool(args.agent)))
    if args.command == "init":
        import board_init
        sys.exit(board_init.init(project, args.agent, args.yes, args.undo, lambda adapter: doctor(args.project, None, adapter)))
    if args.command == "join":
        join(project, args.folder, args.session)
        return
    if args.command == "phone-helper" or (args.command == "wait" and args.phone):
        project = board_folder(board_project(args.project))[0]
        if args.command == "wait":
            sys.exit(board_phone_helper.wait_phone(project))
        if not board_phone_helper.with_helpers():
            sys.exit(agent.current().DISPLAY_NAME + " cannot read the phone page: only Claude Code has the tools for it.")
        sys.exit({"start": board_phone_helper.start, "status": board_phone_helper.status, "stop": board_phone_helper.stop, "hook": board_phone_helper.hook}[args.action](project))
    if args.command == "wait":
        wait(args.project, args.session)
        return
    if args.project is None:
        args.project = os.environ.get(board_hooks.DRIVEN_VARIABLE) or None  # an agent whose turns a board runs works on that board
    project, default_session = command_board(args.project)
    pointer_folder = Path(args.project).resolve() if args.project is not None else (find_project(Path.cwd()) or project)
    named = agent_session(pointer_folder)  # None outside a Bob shell
    default_session = named or default_session
    if args.command == "mirror" and (args.session or args.replies or args.paste or args.poll_error is not None):
        if not args.session or (args.poll_error is None and args.replies is None and args.paste is None):
            sys.exit("A read of the phone page is mirror --session <home> --replies <file | none> [--paste <file>], or --poll-error <reason>.")
        if agent.current().DRIVE_COMMAND:
            sys.exit("Only a Claude Code session reads the phone page: " + agent.current().DISPLAY_NAME + " cannot open it, and an answer to its own"
                     " asks must come from the person.")
        read_page(project, args.slug, args.session, args.replies, args.paste, args.read_mode, args.off, args.poll_error)
        return
    if args.command == "mirror":
        write_mirror(project, args.off, args.record, args.slug)
        return
    if args.command == "push-text" and args.named:
        meta = mirror.read_data(board_dir(project) / "data")["meta"]
        line = board_shared.push_line(meta)
        if line:
            print(line)
            board_stats.count(board_dir(project), "rb.phone.replies_pushes", event="push")
            stamp_named(connect(project), board_shared.to_push(meta), "pushed")
        return
    if args.command == "push-text" and args.quota:
        import board_digest
        line = board_usage.push_line(mirror.read_data(board_dir(project) / "data")["meta"], args.quota, board_digest.zone_of(board_digest.machine_zone()) or timezone.utc)
        if line:
            print(line)
            board_stats.count(board_dir(project), "rb.phone.replies_pushes", event="push")
        return
    if args.command == "push-text":
        print_push_text(project, args.item_ids, args.card, args.session or named)
        return
    server = connect(project)
    home = pointer(project).get("session")

    if args.command == "start":
        renew_scripts()
        if args.new_key:
            checked(*request(server, "POST", "/api/new-key", {}))
            server = read_server_file(project)
        url = "http://127.0.0.1:" + str(server["port"]) + "/"
        if args.link:
            print(with_key(server, url))
            return
        answer = checked(*request(server, "GET", "/api/ping"))
        pages = 0 if answer.get("shut") or args.new_key else answer["pages"]  # an open page does not help the browser that got none
        quiet = bool(os.environ.get("RIVER_BOARD_NO_BROWSER"))  # set by the scenario tests, whose boards are not the person's
        if pages == 0 and not quiet:
            way = key_for_browser(server, with_file=True)
            board_platform.open_in_browser(Path(way["file"]).as_uri() if way else url)
        if pages == 0:
            print(url + (" (not opened: RIVER_BOARD_NO_BROWSER is set)" if quiet else " (opened). If no page came: start --link"))
        else:
            print(url + " (already open in " + str(pages) + " page" + ("" if pages == 1 else "s") + "). For another browser: start --link")
    elif args.command == "get":
        if args.collection == "items":
            args.doc_id = item_ids_resolved(server, [args.doc_id]).get(args.doc_id, args.doc_id)
        doc = get_doc(server, args.collection, args.doc_id)
        if doc is None:
            sys.exit("No document " + args.collection + "/" + args.doc_id + ".")
        print(json.dumps(doc, ensure_ascii=False))
    elif args.command == "read":
        print(card_read(server, project, args.card))
    elif args.command in ("list", "query"):
        conditions = [c.split("=", 1) for c in getattr(args, "conditions", [])]
        if any(len(c) != 2 for c in conditions):
            sys.exit("Write each condition as field=value.")
        for doc in list_docs(server, args.collection):
            if all(doc["data"].get(field) in (query_value(value), value) for field, value in conditions):
                print(json.dumps(doc, ensure_ascii=False))
    elif args.command in ("set", "update"):
        entry = {"op": args.command, "collection": args.collection, "doc_id": args.doc_id, "data": data_argument(args), "if_version": args.if_version}
        resolve_written_items(server, [entry])
        corrected = correct_future_times([entry], utc_now())
        writes = stamp_session([entry] + news_lines(server, [entry]))
        results = write(server, writes, args.person_said_so)
        print(json.dumps(results[0]))
        print_corrected(corrected)
        print_write_findings(server, writes, results)
    elif args.command == "batch":
        writes = batch_writes(Path(args.file))
        resolve_written_items(server, writes)
        corrected = correct_future_times(writes, utc_now())
        writes = stamp_session(writes + news_lines(server, writes))
        results = write(server, writes, args.person_said_so)
        for result in results:
            print(json.dumps(result))
        print_corrected(corrected)
        print_write_findings(server, writes, results)
    elif args.command in ("block", "unblock", "finish", "reopen", "backlog", "ice"):
        body = {key: getattr(args, key) for key in ("card", "by", "note", "text") if getattr(args, key, None) is not None}
        body["sid"] = agent.current().session_id()
        if args.command in ("reopen", "backlog", "ice"):
            body["by"] = "session"
        if args.command in ("backlog", "ice"):
            body["action"] = "put"
        path = "/api/" + args.command.replace("backlog", "ice")
        print(json.dumps(checked(*request(server, "POST", path, body)), ensure_ascii=False))
    elif args.command == "knowledge":
        knowledge_command(server, args, named or opening_session(project, default_session))
        if args.knowledge_command in board_stats.STATS["rb.cli.knowledge"]["action"]:
            board_stats.count(board_dir(project), "rb.cli.knowledge", action=args.knowledge_command)
    elif args.command == "status":
        status(read_board(server), args.session or default_session, home)
    elif args.command == "new-card":
        # A card under another (--parent) keeps its parent's owner, and one in an area (--area) gets the area's session.
        entry = area_named(server, args.area, args.owner) if args.area else None
        opener = named or opening_session(project, default_session)
        owner = args.owner or (entry["session"] if entry else opener if not args.parent else None)
        new_card(server, args.doc_id, args.title, owner if owner != home or args.owner else None, args.parent, entry, opener or home)
    elif args.command == "team":
        team_command(server, args)
    elif args.command == "move-under":
        move_under(server, args.doc_id, args.parent)
    elif args.command == "move-out":
        move_out(server, args.doc_id)
    elif args.command == "next-due":
        doc = get_doc(server, "streams", args.doc_id)
        if doc is None:
            sys.exit("No card streams/" + args.doc_id + ".")
        try:
            print(json.dumps(next_due_report(dict(doc["data"], id=doc["id"]), utc_now())))
        except ScheduleError as error:
            sys.exit(str(error))
    elif args.command == "check":
        check(read_board(server), args.session or default_session, home, is_on_team(server))
    elif args.command == "digest":
        import board_digest  # here, not at the top: board_digest imports this file
        board_docs, now = board_ask.without(read_board(server)), utc_now()
        since = parse_time(args.since) if args.since else board_digest.default_since(board_docs, now)
        if since is None:
            sys.exit("--since is an ISO time, such as 2026-12-17T07:00:00Z.")
        digest = board_digest.build(board_docs, now, since, checked(*request(server, "GET", "/api/meters")), board_digest.without_titles(None if removed_from_team(project) else team_cache_file(project)), checked(*request(server, "GET", "/api/knowledge")).get("toConfirm", 0))
        print(json.dumps(digest, ensure_ascii=False) if args.format == "json" else board_digest.render_md(digest))
        board_stats.count(board_dir(project), "rb.cli.digest_overview", action="digest")
    elif args.command == "work":
        work_command(server, args)
    elif args.command == "overview-input":
        print_overview_input(server, project, args.since, home)
    elif args.command == "overview-save":
        save_overview(server, Path(args.file), args.session or default_session)
        board_stats.count(board_dir(project), "rb.cli.digest_overview", action="overview")
    elif args.command == "snapshot":
        write_snapshot(server, project)
        board_stats.count(board_dir(project), "rb.cli.snapshot_restore", action="snapshot")
    elif args.command == "sessions":
        print_sessions(server, home)
    elif args.command == "restore":
        restore(server, Path(args.file))
        board_stats.count(board_dir(project), "rb.cli.snapshot_restore", action="restore")


if __name__ == "__main__":
    main()
