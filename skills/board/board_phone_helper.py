"""The helper: a small session of its own that reads the phone page, so that the home session, whose every turn takes
its whole conversation along, is woken only when an answer came (see the skill's "Board on the phone").

`board.py phone-helper start` starts it in the background, in the board's folder. How such a session is started, listed and
stopped, what it may do and what its tools return, the agent's adapter knows (its helper_ names, see agent_claude.py). An agent
whose adapter has none, Codex and IBM Bob, has no helper. It cannot write to the page: the home session does, as before.

A round of it is three calls in one message: a query for the replies that wait, one for the page's read mode, and
`board.py wait --phone` in the background. Its own hooks (`board.py phone-helper hook`) put what the first two return into
files and give the model the word "Saved." instead, so a reply's words never reach it. The waiter first imports
those files (take_read), as the home session's own read does (board.read_page), then waits for the next read: it ends with
exit code 0 when one is due and with END when the helper is to stop. What the import means to write on the page, the marks on
the replies, waits in MARKS_FILE for the home session's next `board.py mirror`.

It reads on, every hour at least, while an ask is on the page, and ends once none was for NO_ASK.

What the board knows of it is on meta/mirror: helperId, helperName, helperStartedAt, helperReads, helperMisses (reads that
brought nothing, in a row), helperWhy (why it does not run, else ""), helperStarts (the last day's starts), helperHold (no start
before this time) and, from the server, helperListening and helperHeard. It is no session of the board: its waiter's role on the event stream is `phone`.
"""

import contextlib
import http.client
import io
import json
import shlex
import socket
import sys
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

import agent
import board_doctor
import board_phone
import board_platform
import board_stats
import mirror

# board is imported inside the functions that use it: board.py imports this file.

FOLDER = "phone_helper"          # in .claude/board: the settings, the prompt and the last read
MARKS_FILE = "marks.json"        # in FOLDER: {"slug", "marks": {path: db_write's update op}}
REPLIES, ARTIFACT, FAILED = "replies.txt", "artifact.txt", "failed.txt"
END = 4                          # the waiter's exit code that tells the helper to stop
READS_MAX = 60                   # after that many reads, or HOURS_MAX, a new helper takes over, so that none grows large
HOURS_MAX = timedelta(hours=12)
NO_ASK = timedelta(minutes=30)   # with no ask on the page this long it ends: not at once, since the next ask often comes soon
RETRY = timedelta(hours=1)       # no new start this long after one that never read the page
STOPPED = timedelta(hours=6)     # nor this long after the person stopped one
CANNOT = timedelta(days=1)       # nor this long where none can run
MISSES_MAX = 3                   # reads in a row that brought nothing before it gives up
LOCK_SECONDS = 10
SHARED_FIX = "Make the page private again on claude.ai. It is looked at once an hour, and the reads go on by themselves."


def with_helpers():
    """The adapter of this shell's agent when such an agent can have a helper, else None."""
    adapter = agent.current()
    return adapter if hasattr(adapter, "helper_start") else None


def folder_of(project):
    import board
    return board.board_dir(project) / FOLDER


def command(project, *words):
    """A board.py command line for this board."""
    return shlex.join(["python3", str(Path(__file__).resolve().with_name("board.py")), "--project", str(project)] + list(words))


def mirror_doc(server):
    import board
    doc = board.get_doc(server, "meta", "mirror")
    return doc["data"] if doc else {}


# Starting and stopping it.

def start_line(project, copy, now):
    """The command that starts a helper, for the home session, or None when none is to be started now."""
    return command(project, "phone-helper", "start") if with_helpers() and board_phone.helper_may_start(copy, now) else None


def take_away(copy):
    """Ends the helper the board knows, if any. Never another session."""
    adapter = with_helpers()
    if adapter and copy.get("helperId"):
        adapter.helper_take_away(copy["helperId"])


@contextlib.contextmanager
def one_at_a_time(folder):
    """Two starts at once would make two helpers."""
    folder.mkdir(parents=True, exist_ok=True)
    board_doctor.ignore_in_git(folder.parent, FOLDER + "/")
    deadline = time.monotonic() + LOCK_SECONDS
    with open(folder / "start.lock", "a") as lock:  # closing the file gives the lock back
        while not board_platform.lock_exclusive(lock):
            if time.monotonic() > deadline:
                sys.exit("Another start of the phone helper is under way.")
            time.sleep(0.1)
        yield


def no_page(copy):
    """Why there is nothing to read, or ""."""
    if not board_phone.box_on(copy) or not copy.get("slug"):
        return "No phone page is published, so there is nothing to read."
    if copy.get("format") != "db" or not copy.get("shellVersion"):
        return "The phone page is one of an older version. Publish it again first."
    return ""


def held(now, span):
    return board_phone.iso_ms(now + span)


def start(project):
    """Starts the helper, unless one is alive. Returns the exit code."""
    import board
    adapter, server, folder = with_helpers(), board.connect(project), folder_of(project)
    with one_at_a_time(folder):
        copy, now = mirror_doc(server), board.utc_now()
        if board_phone.helper_alive(copy, now):
            print("The phone helper runs already: " + str(copy.get("helperName")) + " (" + copy["helperId"] + ").")
            return 0
        nothing, problem = no_page(copy), adapter.helper_cannot_run()
        if nothing:
            print(nothing)
            return 1
        if problem:
            board.update_mirror_meta(server, {"helperWhy": problem, "helperHold": held(now, CANNOT)})
            print(problem + " The home session reads the page.")
            return 1
        if copy.get("helperId") and not copy.get("helperWhy") and adapter.helper_was_stopped(copy["helperId"]):
            why = "You stopped it in " + adapter.HELPER_LIST + "."
            board.update_mirror_meta(server, {"helperId": "", "helperWhy": why, "helperHold": held(now, STOPPED)})
            print(why + " No other is started for " + str(STOPPED // timedelta(hours=1)) + " hours. The home session reads the page.")
            return 1
        brake = board_phone.helper_brake(copy, now)
        if brake:
            print(brake + " The home session reads the page.")
            return 1
        take_away(copy)
        for name in (REPLIES, ARTIFACT, FAILED):
            (folder / name).unlink(missing_ok=True)
        name = str(board.pointer(project).get("title") or project.name) + " phone"
        fresh = {"helperId": "", "helperName": name, "helperReads": 0, "helperMisses": 0, "helperWhy": "", "helperHold": held(now, RETRY),
                 "helperStarts": [board_phone.iso_ms(at) for at in board_phone.helper_starts(copy, now) + [now]]}
        board.update_mirror_meta(server, fresh)
        found, why, too_old = adapter.helper_start(folder, project, name, copy["slug"], command(project, "wait", "--phone"), command(project, "phone-helper", "hook"))
        if not found:
            why = "It could not be started: " + why
            board.update_mirror_meta(server, dict({"helperWhy": why}, **({"helperHold": held(now, CANNOT)} if too_old else {})))
            print(why)
            return 1
        board.update_mirror_meta(server, {"helperId": found, "helperStartedAt": board_phone.iso_ms(board.utc_now())})
    board_stats.count(board.board_dir(project), "rb.phone.helper", event="started")
    print("Started the phone helper: " + name + " (" + found + "). It reads the phone page. You see it in " + adapter.HELPER_LIST + ".")
    return 0


def stop(project, why="It was stopped.", hold=STOPPED):
    """Ends the helper. No other is started for the time of `hold`, unless somebody runs start."""
    import board
    server = board.connect(project)
    copy = mirror_doc(server)
    if not copy.get("helperId"):
        print("No phone helper runs.")
        return 0
    take_away(copy)
    board.update_mirror_meta(server, {"helperId": "", "helperWhy": why, "helperHold": held(board.utc_now(), hold)})
    board_stats.count(board.board_dir(project), "rb.phone.helper", event="stopped")
    print("Stopped the phone helper.")
    return 0


def stop_with_the_page(project, copy):
    """The page is being switched off: its helper goes first, so that none reads a page that is being wiped."""
    if copy.get("helperId"):
        with contextlib.redirect_stdout(io.StringIO()):
            stop(project, "The phone page was switched off.", timedelta(0))


def view(copy, now):
    """{running, detail, fix} for `status` and the doctor, or None while no phone page is published, or for an agent that
    has none. `fix` is there when the person has to do something."""
    adapter = with_helpers()
    if not adapter or not board_phone.box_on(copy):
        return None
    if copy.get("readRefused"):
        return {"running": board_phone.helper_alive(copy, now), "detail": "the phone page is shared, so no reply on it is read", "fix": SHARED_FIX}
    last = board_phone.parse_time(copy.get("polledAt") or "")
    read = "last read " + (last.strftime("%m-%d %H:%M") + " UTC" if last else "never")
    failed = copy.get("pollError")
    if isinstance(failed, dict) and failed.get("reason"):
        read += ", the last try failed: " + str(failed["reason"])
    if board_phone.helper_alive(copy, now):
        return {"running": True, "detail": "a small session reads the page: " + str(copy.get("helperName")) + " (" + copy["helperId"] + " in " + adapter.HELPER_LIST + "), "
                + read + ", " + str(copy.get("helperReads") or 0) + " reads"}
    why = " ".join(filter(None, [copy.get("helperWhy"), board_phone.helper_brake(copy, now)])) or "none was started, or it is gone"
    return {"running": False, "detail": "no small session reads the page (" + why.rstrip(".") + "): the home session does, less often, " + read}


def status(project):
    import board
    found = view(mirror_doc(board.connect(project)), board.utc_now())
    print(found["detail"][0].upper() + found["detail"][1:] + "." + (" " + found["fix"] if found.get("fix") else "") if found else "No phone page is published.")
    return 0


# What the helper's calls returned.

def hook(project):
    """The helper's own hook, after a call to the page: its answer goes into a file and the model gets the word the adapter has
    for it."""
    folder = folder_of(project)
    folder.mkdir(parents=True, exist_ok=True)
    what, text, said = with_helpers().helper_answer(json.loads(sys.stdin.read()))
    if what:
        (folder / {"replies": REPLIES, "artifact": ARTIFACT, "failed": FAILED}[what]).write_text(text, encoding="utf-8")
    if said:
        print(said)
    return 0


def read_mode_in(text):
    """The page's read mode in what the page's own record says, or None."""
    for line in text.splitlines():
        with contextlib.suppress(ValueError):
            found = json.loads(line)
            if isinstance(found, dict) and isinstance(found.get("read"), str):
                return found["read"]
    return None


def take_read(project):
    """Imports what the last round read. A round that brought nothing is a miss, with its reason in meta/mirror.pollError."""
    import board
    folder, server = folder_of(project), board.connect(project)
    copy, texts = mirror_doc(server), {}
    for name in (REPLIES, ARTIFACT, FAILED):
        if (folder / name).is_file():
            texts[name] = (folder / name).read_text(encoding="utf-8")
    mode = read_mode_in(texts.get(ARTIFACT, ""))
    problem = ""
    if FAILED in texts or REPLIES not in texts or mode is None:
        problem = texts.get(FAILED) or "the small session could not call the tools that read the page"
        board.update_mirror_meta(server, {"pollError": {"reason": problem, "at": board_phone.iso_ms(board.utc_now())}})
        board_stats.count(board.board_dir(project), "rb.phone.helper", event="read_error")
    else:
        try:
            board.read_page(project, None, board.pointer(project).get("session"), str(folder / REPLIES), None, mode, False, None, helper=True)
        except SystemExit as refused:  # read_page noted it
            problem = str(refused)
    for name in texts:
        (folder / name).unlink(missing_ok=True)
    if problem:  # tried again at the next slot, not at once
        counted = {"helperMisses": board.whole_number(copy.get("helperMisses")) + 1, "pollHandled": board_phone.iso_ms(board.utc_now())}
    else:
        counted = {"helperReads": board.whole_number(copy.get("helperReads")) + 1, "helperMisses": 0, "helperHold": None}
    board.update_mirror_meta(server, counted)


# The marks: what the replies' documents on the page are to say, for the home session to write.

def read_marks(project, slug):
    try:
        kept = json.loads((folder_of(project) / MARKS_FILE).read_text(encoding="utf-8"))
        return kept["marks"] if kept.get("slug") == slug and isinstance(kept.get("marks"), dict) else {}
    except (OSError, ValueError, KeyError, AttributeError):
        return {}


def write_marks(project, slug, marks):
    path = folder_of(project) / MARKS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(MARKS_FILE + ".tmp")
    temporary.write_text(json.dumps({"slug": slug, "marks": marks}), encoding="utf-8")
    board_platform.replace(temporary, path)


def keep_marks(project, slug, ops):
    """After a read, the marks of every reply it found waiting: all there is to mark. One kept before stays as it was, with
    the time the reply came."""
    earlier = read_marks(project, slug)
    write_marks(project, slug, {op["path"]: earlier[op["path"]] if (earlier.get(op["path"]) or {}).get("ifVersion") == op["ifVersion"] else op for op in ops})


def marks_to_send(project, slug, known):
    """The marks the page does not hold yet, by the versions the home session recorded (`known`)."""
    return [op for path, op in sorted(read_marks(project, slug).items()) if (known.get(path) or {}).get("version", 0) <= op["ifVersion"]]


def forget_marks(project, slug, listing):
    """After a listing of the page's replies ({id, version}), drops the marks of those that are gone or changed."""
    versions = {"replies/" + doc["id"]: doc["version"] for doc in listing}
    marks = read_marks(project, slug)
    if marks:
        write_marks(project, slug, {path: op for path, op in marks.items() if versions.get(path) == op["ifVersion"]})


# The helper's waiter.

def why_end(copy, now, sid):
    """Why this helper stops, or ""."""
    started = board_phone.parse_time(copy.get("helperStartedAt") or "")
    if not board_phone.box_on(copy):
        return "The phone page was switched off."
    if copy.get("helperWhy"):
        return copy["helperWhy"]
    if copy.get("helperId") and sid and not sid.startswith(copy["helperId"]):
        return "Another session reads the page."
    if (copy.get("helperMisses") or 0) >= MISSES_MAX:
        return "It could not read the page " + str(MISSES_MAX) + " times in a row."
    if (copy.get("helperReads") or 0) >= READS_MAX or (started is not None and now - started >= HOURS_MAX):
        return "It ended after " + str(copy.get("helperReads") or 0) + " reads, to stay small. The next one starts when an ask needs it."
    return ""


def due_now(copy, settings_doc, now, active, has_ask, flipped):
    """The slot of the read due now, or None. A shared page is looked at once an hour, to see whether it is private again."""
    if copy.get("readRefused"):
        return now if board_phone.turn_read_due(copy, settings_doc, now, active, has_ask) else None
    return flipped or board_phone.due_slot(copy, settings_doc, now, active, has_ask)


def seconds_to_wait(copy, settings_doc, now, active, has_ask, no_ask_end=None):
    """Until the next read or the helper's end, at most the time a stream may be silent. `no_ask_end`: when it ends because
    no ask is on the page."""
    import board
    coming = [board_phone.next_poll(copy, settings_doc, now, active, has_ask)[0]]
    started, read = (board_phone.parse_time(copy.get(key) or "") for key in ("helperStartedAt", "polledAt"))
    coming.append(started + HOURS_MAX if started else None)
    coming.append(read + board_phone.TURN_READ_AFTER if read and copy.get("readRefused") else None)
    coming.append(no_ask_end)
    waits = [(moment - now).total_seconds() + board.DUE_MARGIN for moment in coming if moment is not None and moment > now]
    return min([board.STREAM_TIMEOUT] + waits)


def follow(server, sid, processes, asked):
    """Follows the board's event stream until a read is due or the helper is to stop. Returns (the slot, "") or (None, why),
    or (None, "") when the session that started it is gone.
    `asked` holds in its one place when an ask was last seen on the page."""
    import board
    connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=board.STREAM_TIMEOUT)
    connection.request("GET", "/events?role=phone&token=" + quote(server["token"], safe=""))
    sock = connection.sock
    response = connection.getresponse()
    if response.status == 409:
        connection.close()
        raise board.NameTaken()
    if response.status != 200:
        raise ConnectionError("the board server refused the stream: " + str(response.status))
    docs, active, flipped, wait = {}, False, None, board.STREAM_TIMEOUT
    events = board.stream_events(response)
    try:
        while True:
            sock.settimeout(wait)
            silent = False
            try:
                name, payload = next(events)
            except (TimeoutError, socket.timeout):  # one class from Python 3.10, two before
                name, payload, silent = "", None, True
            if not board.alive(processes):
                return None, ""
            if name == "docs":
                docs[payload["collection"]] = [dict(doc["data"], id=doc["id"]) for doc in payload["docs"]]
            if not all(collection in docs for collection in ("meta", "streams", "items")):
                active = payload.get("active") is True if name == "presence" else active
                if silent:
                    raise ConnectionError("the board server says nothing")
                continue
            meta, now = {doc["id"]: doc for doc in docs["meta"]}, board.utc_now()
            copy, settings_doc, has_ask = meta.get("mirror") or {}, meta.get("settings") or {}, mirror.has_copied_ask(docs)
            if name == "presence":
                was, active = active, payload.get("active") is True
                if active and not was and board_phone.flip_read_due(copy, settings_doc, now, has_ask):
                    flipped = now
            if has_ask:
                asked[0] = now
            why = why_end(copy, now, sid) or ("No ask is on the page. The next one starts with the next ask." if now - asked[0] >= NO_ASK else "")
            slot = None if why else due_now(copy, settings_doc, now, active, has_ask, flipped)
            if why or slot is not None:
                return slot, why
            if silent and wait >= board.STREAM_TIMEOUT:
                raise ConnectionError("the board server says nothing")
            wait = seconds_to_wait(copy, settings_doc, now, active, has_ask, None if has_ask else asked[0] + NO_ASK)
    finally:
        connection.close()


def wait_phone(project):
    """`board.py wait --phone`: imports the read before it, then waits for the next. Exit code 0 when a read is due, END
    when the helper is to stop, which it notes for the board."""
    import board
    processes, sid = board.watched_processes(), agent.current().session_id()
    take_read(project)
    refused_until = time.monotonic() + LOCK_SECONDS  # the server can take a moment to see that the waiter before this one left
    asked = [board.utc_now()]
    while True:
        if board.pointer(project).get("mode") != "local":
            print(board.no_board())  # it is gone: nothing here makes it again
            return END
        server = board.connect(project)
        try:
            slot, why = follow(server, sid, processes, asked)
            break
        except board.NameTaken:
            if time.monotonic() > refused_until:
                print("Another waiter reads the phone page already.")  # the helper goes on with that one
                return END
            time.sleep(1)
        except (OSError, http.client.HTTPException, StopIteration):
            if not board.alive(processes):
                return END
            time.sleep(board.RECONNECT_SECONDS)
    if slot is not None:
        board.mark_read_handled(server, slot)
        print("A phone read is due.")
        return 0
    if not why:  # it broke off or was stopped: `start` finds out which (the adapter's helper_was_stopped)
        return END
    copy = mirror_doc(server)
    if copy.get("helperId") and sid.startswith(copy["helperId"]) and not copy.get("helperWhy"):
        gave_up = {"helperHold": held(board.utc_now(), RETRY)} if (copy.get("helperMisses") or 0) >= MISSES_MAX else {}
        board.update_mirror_meta(server, dict({"helperWhy": why}, **gave_up))
    print(why)
    return END
