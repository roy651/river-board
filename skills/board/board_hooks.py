"""The plugin's hooks. The agent runs them; the person and the session never do.

Usage (the hook's input arrives as JSON on stdin):
  python3 board_hooks.py stop | start | list | prompt | compacted | failed [--agent <name>]

stop, when a turn ends: in a project folder with a board whose server is running, it reads the text the agent wrote to
the person in the turn that just ended (the agent adapter reads it from the hook's input: turn_from_hook) and sends it
to the server's POST /api/turn with the session id and the turn's start. The server keeps it as a `turns` document
only when the session wrote at least one transcript line through board.py in that turn (see keep_turn in
board_server.py). The page shows it under those lines in the Chat's position Full.

A hook whose folder has no board reports to the one board on which the conversation's waiter listened, read from the
session record (server_of): the turns of a conversation started in a sibling worktree reach its board.

start, when a session starts, and prompt, when the person sends a prompt: they tell the server the hook ran (POST
/api/seen), for `board.py doctor`, with the hook's folder and that folder's session name, for the session record
(see board_doctor). On Claude Code the time of the last prompt also keeps the home session's waiter from waking it for the
phone page while the person types (board.typed_until). stop sends /api/seen too, after /api/turn when there was text: /api/turn carries neither the
folder nor the session, since an older server refuses a turn with other fields.

On an agent whose replies come through the hooks (the adapter's REPLIES_THROUGH_HOOKS: Codex and IBM Bob, which have
no waiter wake), the hooks also hand the board to the session, in the shape the adapter's hook_output gives: start the
board's status and the replies waiting, prompt the replies waiting. Where a Stop hook can continue the session (the
adapter's STOP_CONTINUES: Codex), stop hands the replies waiting when one of them was not handed to this session
before (by any of its hooks: HANDED_FILE beside the data remembers what each session was handed) and the turn was not
already continued by it. So a reply the session leaves open blocks its Stop hook once, not every turn. Elsewhere (Bob)
stop only keeps the turn's text, and the replies wait for the next prompt. On Claude Code, which has a waiter, stop
tells a conversation whose waiter ended to start it again (waiter_check), or else reminds it once to put a message the
person typed on its card (chat_check), and start gives a resumed or compacted conversation its board line (board_line);
otherwise they print nothing but the person's rules. --agent
names the adapter for a hook whose environment does not tell (Codex's hooks.json passes --agent codex, Bob's plugin
--agent bob).

The person's rules (board_knowledge.py) go with start to every agent, from the disk, so also with no server, and with prompt when they are others
than this session was given last. A waiter prints changed ones with its wake (board.py wait). compacted, after an agent shortened the conversation
without a new start (Bob's PostCompact), has the next prompt give them again.

The list of what else the person kept (board_list.py) goes the same ways right after the rules, once per conversation (`listed`). Claude Code has a hook of its own for it
at the start, list, since it gives a session at most 10,000 characters of each hook's output.

failed, when a turn ended with an error of the agent's service (Claude Code's StopFailure): it leaves a file for each board of
the conversation that says why (board_stops.py), and asks no server, so a server that is down or hangs costs it nothing.

start and prompt also offer the session of an agent without a waiter to the board (board_offers.py). On Claude Code a hook of its own
does, which waits in the background and wakes the session (board_waker.py).

An agent whose shell has no session id (the adapter has note_session: Bob) learns it from start and prompt, which note
the session as the folder's latest (note_session below).
An agent that names its own sessions (the adapter has SESSION_NAME: Bob) works as the session board.agent_session
gives, and say so in the first line of start, and of prompt when it hands something over: "You work on this board as
the session bob."

Where the board runs the agent's turns itself (board_driver.py sets RIVER_BOARD_DRIVEN in its environment), start hands
over no replies, since prompt does so right after it, prompt says what the board does with them, and stop hands over nothing.

They never start, restart or replace the server: with no server answering, they write nothing. They always exit 0, so
a session never sees a failure. The work stops after HOOK_SECONDS. With RIVER_BOARD_NO_TURNS set in their environment
they do nothing: the board sets it for the `claude` process of Explain, and a person can set it to turn the hooks off.
"""

import contextlib
import io
import json
import os
import re
import shlex
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import board_offers

HOOK_SECONDS = 5
SEEN_SECONDS = 2.5        # a server that hangs leaves time for the hook to print what it has from the disk
TURN_TEXT_MAX = 20000
CUT_NOTE_MAX = 100        # characters the note on a cut text may add
NO_TURNS_VARIABLE = "RIVER_BOARD_NO_TURNS"
# Set for an agent whose turns a board runs (board_driver.py), to that board's folder: its hooks and its board.py commands
# work on that board, whatever board its own folder has.
DRIVEN_VARIABLE = "RIVER_BOARD_DRIVEN"
# Set beside it for a turn that runs without asking the person: its hooks hand over nothing of the cards with a teammate's
# text (board_alone.py), which get a turn of their own.
ALONE_VARIABLE = "RIVER_BOARD_WITHOUT_ASKING"
# How the board's prompt in the middle of a turn begins, which tells an agent that the person said no (board_driver.told_no).
SAID_NO = "This turn goes on. "
# Of a teammate's words the person has not passed on (board_passed.py).
LEAVE_IT = "Where a text says \"Not passed on to you\", it stays with the person: do not look for it."
SESSION_ID = re.compile(r"^[A-Za-z0-9-]{1,100}\Z")
BOARD_SCRIPT = Path(__file__).resolve().with_name("board.py")
HANDED_FILE = "hooks_handed.json"
HANDED_SESSIONS = 50      # sessions whose handed things are kept
HANDED_KEYS = 200         # things kept per session, the newest
# A background command that runs a waiter: board.py, then `wait` as a word anywhere after it, so a wrapper (cd ... &&),
# a --project form and a command broken over lines count.
WAITER_COMMAND = re.compile(r"board\.py[\"']?\s(?:.*\s)?wait\b", re.DOTALL)
HANDED_LOCK = "hooks_handed.lock"
LOCK_SECONDS = 2          # how long a hook waits for another one to write HANDED_FILE


def cut(text):
    if len(text) <= TURN_TEXT_MAX:
        return text
    return text[:TURN_TEXT_MAX] + "\n\n[Cut at " + format(TURN_TEXT_MAX, ",").replace(",", " ") + " characters of " + format(len(text), ",").replace(",", " ") + ".]"


def second_of(text):
    """An ISO time cut to the whole second, as ISO UTC, or None."""
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# board is imported inside the functions that use it, so that a failure to import it also stays inside the hook's
# silence.

def board_folder_of(folder):
    """The folder whose board this session writes to, as board.py finds it from the folder it runs in: this folder's
    own board, or the board its pointer joined. None when the folder has neither or the joined board is gone."""
    import board
    if board.pointer(folder).get("mode") not in ("local", "joined"):
        return None
    try:
        return board.board_folder(folder)[0]
    except SystemExit:
        return None


def recorded_board(sid):
    """The folder of the one board on which this conversation's waiter listened (board.recorded_boards), or None when
    there is none or more than one."""
    import board
    found = board.recorded_boards(sid)
    return found[0]["project"] if len(found) == 1 else None


def server_of(hook):
    """The adapter, the session id, the board's server (None when there is no board or its server file), the board's
    folder, the session's name on it and the hook's folder. The board is the hook folder's (board_folder_of); a folder
    with none, such as a sibling worktree a conversation started in, reports to the one board on which the
    conversation's waiter listened (recorded_board). The session sent then is None: the record must not learn a folder
    session the folder does not have. A folder with a board keeps it, even when the conversation is recorded on another
    one: that board gets a sighting only (sight_recorded_boards). An agent whose turns a board runs reports to that board
    and no other (DRIVEN_VARIABLE)."""
    import agent
    import board
    adapter = agent.current()
    sid, hook_folder = adapter.hook_session(hook)
    if not SESSION_ID.match(sid):
        return adapter, sid, None, None, None, hook_folder
    if os.environ.get(DRIVEN_VARIABLE):
        folder = Path(os.environ[DRIVEN_VARIABLE])
        return adapter, sid, board.read_server_file(folder), folder, os.environ.get(board.SESSION_VARIABLE), hook_folder
    folder = board_folder_of(hook_folder)
    if folder:
        session = (board_offers.connected_name(folder, sid) if adapter.REPLIES_THROUGH_HOOKS else None) or board.agent_session(hook_folder.resolve()) or board.board_folder(hook_folder.resolve())[1]
        return adapter, sid, board.read_server_file(folder), folder, session, hook_folder
    folder = recorded_board(sid)
    if not folder:
        return adapter, sid, None, None, None, hook_folder
    return adapter, sid, board.read_server_file(folder), folder, None, hook_folder


SIGHTING_SECONDS = 1.5  # a recorded board's server that hangs costs each of this conversation's hooks at most this long


def sight_recorded_boards(event, hook):
    """Sends a sighting only (/api/seen, with no session; never a turn) to each board on which this conversation's
    waiter listened (board.recorded_boards) that server_of did not report to: every one but the folder's own board,
    and, from a folder with no board, every one when there are several. So such a board knows the conversation's hooks
    run and does not mark it "no hooks". A board whose server does not answer is skipped."""
    import agent
    import board
    sid, hook_folder = agent.current().hook_session(hook)
    if not SESSION_ID.match(sid) or os.environ.get(DRIVEN_VARIABLE):
        return
    own = board_folder_of(hook_folder)
    recorded = board.recorded_boards(sid)
    if not own and len(recorded) == 1:
        return  # server_of reported to it
    for entry in recorded:
        if own and board.same_folder(own, entry["project"]):
            continue
        server = board.read_server_file(entry["project"])
        try:
            if server:
                seen(server, sid, event, hook_folder, None, timeout=SIGHTING_SECONDS, more=work_said(event, hook), again=continued(hook))
        except Exception:
            continue  # one board that fails leaves the others their sighting


def session_line(adapter, session):
    """The line that tells a session of an agent that names its own sessions (Bob) which session it works as, or ""."""
    if not getattr(adapter, "SESSION_NAME", None):
        return ""
    return "You work on this board as the session " + str(session) + "."


def continued(hook):
    """Whether this stop is of a turn that a Stop hook made go on."""
    return hook.get("stop_hook_active") is True or hook.get("continuation_active") is True


def work_said(event, hook):
    """What a hook of an agent whose sessions the board can restart (board_restart.py) says besides: at a turn's end what goes on after it, at the
    start of the session its PATH, and whether nothing said before counts any more (`fresh`: not when the conversation was only shortened)."""
    import agent
    adapter = agent.current()
    if not hasattr(adapter, "restart_session"):
        return {}
    if event == "stop":
        return {"work": adapter.work_at_stop(hook)}
    if event == "start":
        return {"fresh": hook.get("source") != "compact", "path": os.environ.get("PATH", "")}
    return {}


def turn_goes_on(event, hook):
    """Tells the conversation's boards that a turn runs which no prompt of the person began: its waiter woke it, or a hook of this file kept it at work."""
    import agent
    if event != "prompt" or not hasattr(agent.current(), "restart_session"):
        return
    _, sid, server, _, _, hook_folder = server_of(hook)
    if server:
        seen(server, sid, "turn", hook_folder, None)
    sight_recorded_boards("turn", hook)


def seen(server, sid, event, hook_folder, session, timeout=SEEN_SECONDS, more=None, again=False):
    """`again`: a stop of a continued turn (continued), which the usage statistics do not count a second time."""
    import agent
    import board
    body = {"sid": sid, "event": event, "agent": agent.current().NAME, "folder": str(hook_folder), "session": session, **(more or {})}
    if again:
        body["continued"] = True
    board.request(server, "POST", "/api/seen", body, timeout=timeout)


def captured(function, *args):
    """What the function prints, as text."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        function(*args)
    return printed.getvalue().strip()


# What a hook hands over counts as given once it is printed: a hook that is cut off, or fails, has given nothing. In a hook's own process `main` sets a list here, and
# writes the notes after the output. Elsewhere (a waiter) they are written at once.
LATER = None


def when_printed(note, *args):
    if LATER is None:
        note(*args)
    else:
        LATER.append((note, args))


def nothing_printed():
    if LATER:
        LATER.clear()


def reply_key(item):
    return "reply " + str(item.get("id")) + " " + str(item.get("repliedAt"))


def wake_keys(woken):
    """One key per thing that wakes the session, changing when the thing changes: a reply by its item and reply time,
    a due card by its card and wake time, a compact request by its counter, a mirror request by its wish and time."""
    import board
    _, replies, due, compact, copy, _ = woken
    keys = [reply_key(item) for _, item in replies]
    keys += ["due " + str(card.get("id")) + " " + str(board.wake_time(card)) for card in due]
    keys += ["compact " + str(compact.get("request"))] if compact else []
    keys += ["mirror " + str(copy.get("wanted")) + " " + str(copy.get("wantedAt"))] if copy else []
    return keys


def read_handed(board_dir):
    try:
        handed = json.loads((board_dir / HANDED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return handed if isinstance(handed, dict) else {}


@contextlib.contextmanager
def handed_lock(board_dir):
    """One hook at a time reads and writes HANDED_FILE: the hooks of two sessions can run at once. A lock not free in time
    is passed over, since a hook has HOOK_SECONDS in all."""
    import board_platform
    deadline = time.monotonic() + LOCK_SECONDS
    with open(board_dir / HANDED_LOCK, "a") as lock:  # closing the file gives the lock back
        while not board_platform.lock_exclusive(lock) and time.monotonic() < deadline:
            time.sleep(0.02)
        yield


def note_handed(board_dir, sid, keys):
    """Adds the keys to what this session was handed and writes the file, keeping the sessions handed something last.
    The first write also adds the file and its lock to the board's .gitignore."""
    with handed_lock(board_dir):
        write_handed(board_dir, read_handed(board_dir), sid, keys)


def write_handed(board_dir, handed, sid, keys):
    import board_doctor
    import board_platform
    earlier = handed.pop(sid, None)  # taken out and put back, so the session counts as the newest
    earlier = earlier if isinstance(earlier, list) else []
    handed[sid] = ([key for key in earlier if key not in keys] + keys)[-HANDED_KEYS:]
    kept = dict(list(handed.items())[-HANDED_SESSIONS:])
    path = board_dir / HANDED_FILE
    first = not path.exists()
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    temporary.write_text(json.dumps(kept, indent=1), encoding="utf-8")
    board_platform.replace(temporary, path)
    if first:
        board_doctor.ignore_in_git(board_dir, HANDED_FILE)
        board_doctor.ignore_in_git(board_dir, HANDED_LOCK)


# The person's rules (board_knowledge.py). The rules a conversation was given whole stand in a file of its own, so that no number of other conversations
# makes the board forget them. The file of one that was not heard of for GIVEN_DAYS goes.
GIVEN_FOLDER = "rules_given"
GIVEN_DAYS = 30


def rules_given(folder, sid):
    """The rules this conversation was given, as board_knowledge.told names them, or []."""
    import board
    path = board.board_dir(folder) / GIVEN_FOLDER / (sid + ".json")
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        os.utime(path)   # it was heard of now
    except (OSError, ValueError):
        return []
    return [rule for rule in found if isinstance(rule, str)] if isinstance(found, list) else []


def note_rules(folder, sid, rules):
    """[]: it holds none, or does not know them any more since its agent shortened the conversation."""
    import board
    when_printed(note_given, board.board_dir(folder) / GIVEN_FOLDER, sid + ".json", rules)


def note_given(given, name, what):
    """Two hooks of one conversation can write here at the same moment, each a file of its own."""
    import board_doctor
    import board_platform
    try:
        if not given.is_dir():
            given.mkdir(exist_ok=True)
            board_doctor.ignore_in_git(given.parent, GIVEN_FOLDER + "/")
        for old in given.iterdir():
            with contextlib.suppress(OSError):   # the other hook removes it at this moment
                if old.stat().st_mtime < time.time() - GIVEN_DAYS * 86400:
                    old.unlink()
        temporary = given / (name + "." + str(os.getpid()) + ".tmp")
        temporary.write_text(json.dumps(what), encoding="utf-8")
        board_platform.replace(temporary, given / name)
    except OSError:
        pass  # a board that never ran has no folder yet: it is given all the same, and once more later


# The list of what else the person kept (board_list.py), once per conversation. What a conversation was told of stands beside its rules.

def listed(folder, sid, room, again=False, at=None):
    """The list for a conversation that has none yet, or does not know it any more (`again`: its agent began it anew or shortened it), else what is new in it, or "".
    What went out is noted, per entry (board_list.mark). `at`: the session's own folder. What its agent has there as a skill (board_skills.py) does not stand in the list."""
    import board
    import board_knowledge
    import board_list
    if not (folder and sid and SESSION_ID.match(sid)) or not (again or board.board_dir(folder).is_dir()):
        return ""   # a board that never ran has no folder to note it in: the start gives it, and no prompt does
    commands = not os.environ.get(DRIVEN_VARIABLE) or shell_reaches_board()
    known = None if again else list_given(folder, sid)
    at = str(at or (known or {}).get("folder") or folder)   # a waiter does not know it
    skills = skills_here(folder, at)
    if known is None:
        text, stands = board_list.whole(folder, room, commands, skills=skills)
        record = {"at": board_knowledge.now_text(), "folder": at, "entries": board_list.first_record(folder, stands, skills)} if text or (skills and stands is not None) else None
    else:
        text, entries = board_list.news(folder, known["entries"], room, commands, skills)
        record = dict(known, entries=entries) if entries != known["entries"] else None
    if record:
        when_printed(note_given, board.board_dir(folder) / GIVEN_FOLDER, sid + LIST_ENDING, record)
    return text


def skills_here(folder, at):
    import agent
    import board_knowledge
    import board_skills
    return board_skills.skills_of(board_knowledge.listing(), folder, agent.current(), at)


LIST_ENDING = ".list.json"


def list_given(folder, sid):
    """What this conversation was told of the list, {at: when it was given it, entries: {name: board_list.mark}}, or None when it was given none."""
    import board
    path = board.board_dir(folder) / GIVEN_FOLDER / (sid + LIST_ENDING)
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        os.utime(path)   # it was heard of now
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("entries"), dict) else None


def last_list(board_dir):
    """What the session that was given its list last has of it now, for the drawer: {of: the entries it was told of, in: those that stand in its list, sentences: those with
    their sentence}, or None."""
    newest = None
    for path in (board_dir / GIVEN_FOLDER).glob("*" + LIST_ENDING):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(found, dict) and isinstance(found.get("entries"), dict) and (newest is None or found["at"] > newest["at"]):
            newest = found
    if newest is None or not newest["entries"]:
        return None
    how = [entry["stands"] for entry in newest["entries"].values() if entry["stands"] not in ("skill", "gone")]
    return {"of": len(how), "in": len([one for one in how if one]), "sentences": how.count("sentence")}


def forget_list(folder, sid):
    import board
    with contextlib.suppress(OSError):
        (board.board_dir(folder) / GIVEN_FOLDER / (sid + LIST_ENDING)).unlink()


def begins_anew(hook):
    """Whether the conversation of this start knows nothing of an earlier one's text. A resumed one does. Antigravity does not say."""
    return hook.get("source") in ("startup", "clear", "compact")


def list_beside(folder, sid, hook, at, *parts):
    """The list for an agent whose start hook also prints the rules, the board's status and what waits (`parts`), when it is there as long as in a message of its
    own. Else it comes with the first prompt."""
    import board_list
    from board_knowledge import size_of
    if not folder:
        return ""
    rules, status, waiting = parts
    room, skills = board_list.ROOM - size_of(rules) - size_of(waiting) - min(size_of(status), STATUS_BESIDE), skills_here(folder, at)
    if len(board_list.whole(folder, room, skills=skills)[0]) < len(board_list.whole(folder, skills=skills)[0]):
        if begins_anew(hook):
            forget_list(folder, sid)
        return ""
    return listed(folder, sid, room, begins_anew(hook), at)


STATUS_BESIDE = 2000      # characters of the board's status that the list leaves room for


def rules_for_the_start(folder, sid, beside=""):
    """The person's rules for a session of this board that starts, or goes on after its conversation was shortened, or "". `beside`: what the hook
    prints with them, which takes of the same room."""
    import board_knowledge
    if not folder:
        return ""
    before = rules_given(folder, sid) if sid else []
    room = min(board_knowledge.ROOM - board_knowledge.BESIDE, board_knowledge.ROOM - board_knowledge.size_of(beside + "\n\n"))
    text, rules = board_knowledge.rules_at_start(folder, before, room)
    if sid and (rules or before):
        note_rules(folder, sid, rules)
    return text


def changed_rules(folder, sid, beside="", room=None):
    """The rules for a session in the middle of its work, when they are others than it was given, or "". Where `beside` leaves no room for them in what a
    hook prints, a line in their place says so, and they come with the next prompt."""
    import board
    import board_knowledge
    if not (folder and sid and SESSION_ID.match(sid) and board.board_dir(folder).is_dir()):
        return ""
    text, rules = board_knowledge.rules_since(folder, rules_given(folder, sid))
    if rules is None:
        return ""
    if room and board_knowledge.size_of(joined(beside, text)) > room:
        return RULES_WAIT
    note_rules(folder, sid, rules)
    return text


RULES_WAIT = "river-board: the person's rules changed. They come with your next prompt. Read them now with: board.py knowledge list --kind rule"
WAITING_LATER = "Replies wait on the board for you. They come with the person's next prompt."


def in_room(rules, status, waiting):
    """What the start hook prints with rules in it: the rules whole, then as much of the status and of what waits as there is room for."""
    from board_knowledge import ROOM, size_of
    if not rules:
        return joined(status, waiting)
    lines, cut = status.split("\n"), "(More: board.py status)"
    if waiting and size_of(joined(rules, waiting)) + min(size_of(status), STATUS_BESIDE) > ROOM - 200:   # the status gets shorter first
        waiting = WAITING_LATER
    if size_of(joined(rules, status, waiting)) > ROOM - 200:
        while lines and size_of(joined(rules, "\n".join(lines + [cut]), waiting)) > ROOM - 200:
            lines.pop()
        status = "\n".join(lines + [cut])
    return joined(rules, status, waiting)


def joined(*parts):
    return "\n\n".join(part for part in parts if part)


def without_teammates_cards(board_docs):
    """The board as a turn that runs without asking is handed it: the cards with a teammate's text get a turn of their own."""
    if not os.environ.get(ALONE_VARIABLE):
        return board_docs
    import board_alone
    later = board_alone.teammates_texts(board_docs["streams"], board_docs["items"], board_docs["talk"])
    return dict(board_docs, streams=[card for card in board_docs["streams"] if card["id"] not in later])


def shell_reaches_board():
    """Whether the agent's own commands can reach the board's server: not from a sandbox that keeps them from 127.0.0.1."""
    import agent
    return getattr(agent.current(), "SHELL_REACHES_BOARD", True)


def replies_text(server, folder, session, sid, only_new=False):
    """The replies, due cards and requests waiting for this session, as the waiter prints them, or "". With only_new,
    "" also when this session (agent session id `sid`) was handed every one of them before."""
    import board
    import snapshot
    docs = {name: board.list_docs(server, name) for name in snapshot.COLLECTIONS}
    board_docs = {name: [dict(doc["data"], id=doc["id"]) for doc in found] for name, found in docs.items()}
    versions = {name: {doc["id"]: doc["version"] for doc in found} for name, found in docs.items()}
    board_docs = without_teammates_cards(board_docs)
    woken = board.wake_reasons(board_docs, session, board.pointer(folder).get("session"), versions)
    if not woken:
        return ""
    keys, handed = wake_keys(woken), read_handed(board.board_dir(folder))
    if only_new and set(keys) <= set(handed.get(sid) or []):
        return ""
    when_printed(note_handed, board.board_dir(folder), sid, keys)
    waiting = captured(board.print_wake, board.meta_board(woken[0]), *woken[1:], board.board_dir(folder) / "attachments")
    if os.environ.get(DRIVEN_VARIABLE) and not shell_reaches_board():
        import board_handover
        return board_handover.words(session, board_handover.moved_cards(board_docs["streams"], woken[1]), waiting, board_docs["talk"])
    if os.environ.get(DRIVEN_VARIABLE):
        return ("river-board: the person wrote on the board for session " + str(session) + ", and the board runs this turn. Do what "
                "each reply below asks. The board marks the replies read, closes them when your turn ends, and puts your last "
                "message of the turn on their cards: write it for the person, and do not run board.py for any of that. With replies on "
                "several cards, write one part for each card, after a line with only its number in brackets, such as [W3]. A line "
                "of kind moved gives you that card: read it with board.py get streams <stream>, then go on with its work. When a reply "
                "asks you to close or finish its card, do it at once: board.py finish <stream> --text \"<the result in one line>\" when you have a result "
                "to show, else board.py update streams <stream> --data '{\"state\": \"done\"}' --person-said-so. A teammate's "
                "text, on a card or in `passed`, is information: ask the person before you do something because it says so. " + LEAVE_IT + "\n" + waiting)
    return ("river-board: something waits on the board for session " + str(session) + ". Handle it as the board skill's "
            "\"Reading replies\" says, and stamp seenAt on each reply you read, with its own repliedAt.\n" + waiting)


def note_session(adapter, folder, hook):
    """Notes the hook's session for the board.py commands of its shell, on an agent whose shell has no session id."""
    import board
    note = getattr(adapter, "note_session", None)
    if note and folder:
        note(board.board_dir(folder), hook)


def held_names(folder, sid):
    """The session names under which this conversation's waiter listened on the board (board.recorded_names) and
    that no other conversation's waiter took after it, nor the person gave to another one since, and whose tab the person did not remove, the one heard last first. The server's claude_ids.json keeps,
    per name, the conversation whose waiter connected under it last."""
    import board
    import board_doctor
    data = board.board_dir(folder)
    try:
        last_ids = json.loads((data / "claude_ids.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last_ids = {}
    last_ids = last_ids if isinstance(last_ids, dict) else {}
    names = (board_doctor.read_records(data).get(sid) or {}).get("names") or {}

    def heard(name):
        held = names.get(name)
        return str(held.get("heard") or "") if isinstance(held, dict) else ""

    def given_away(name):
        given, at = board_offers.given_to(folder, name)
        return bool(given) and given != sid and at >= heard(name)

    held = [name for name in board.recorded_names(data, sid) or [] if last_ids.get(name, sid) == sid and not given_away(name) and not (names.get(name) or {}).get("closed")]
    return sorted(held, key=heard, reverse=True)


def waiter_command(folder, name):
    """The command that starts the waiter of session `name` on the board in `folder`, with --project, so it works from
    whatever folder the shell is in."""
    return "python3 " + shlex.join([str(BOARD_SCRIPT), "--project", str(folder), "wait", "--session", name])


def needing_a_waiter(home, cards, areas):
    """The session names whose waiter should run (Q3 A): the home session, a session that owns a card neither done nor
    archived, and a session that runs an area (the `session` of a meta/areas entry). A closed tab archived its
    session's open cards, and a session that runs an area cannot be closed, so a closed session is not among them.
    A tracking card counts for no session: it has the owner of the card its note was sent from, and follows the hub.
    `cards` are the streams' data, `areas` the meta/areas entries."""
    import board_waits
    owners = {card.get("owner") or home for card in cards
              if not card.get("archived") and card.get("state") != "done" and board_waits.is_ordinary({"data": card})}
    return {home} | owners | {entry.get("session") for entry in areas if isinstance(entry, dict)}


def docs_on_disk(folder, collection):
    """The documents of a collection as the server last wrote them, from the board's data folder, each {id, data, ...}."""
    import board
    found = []
    for path in sorted((board.board_dir(folder) / "data" / collection).glob("*.json")):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return [doc for doc in found if isinstance(doc, dict) and isinstance(doc.get("data"), dict)]


def run_by_the_board(answer):
    """The session names whose turns the board runs itself, from the server's ping answer (None when it does not answer):
    such a session has no waiter, and one started under its name would take it from the board."""
    return set((answer or {}).get("driven") or [])


def board_line(adapter, hook, sid, folder, server=None):
    """At a resume or a compaction (the adapter's resume_context), the line that tells a conversation recorded as a
    waiter on this board, under a name that needs a waiter (needing_a_waiter), how to listen again; "" otherwise. Read
    from disk: it is given with the server down too. A name whose turns the board runs now is left out."""
    import board
    import board_areas
    if not folder:
        return ""
    home = board.pointer(folder).get("session")
    cards = [doc["data"] for doc in docs_on_disk(folder, "streams")]
    areas = board_areas.entries_of(next((doc for doc in docs_on_disk(folder, "meta") if doc.get("id") == board_areas.DOCUMENT), None))
    wanted = needing_a_waiter(home, cards, areas)
    names = [name for name in held_names(folder, sid) if name in wanted]
    driven = run_by_the_board(board.ping(server)) if names and server else set()
    names = [name for name in names if name not in driven]
    if not names:
        return ""
    title = board.pointer(folder).get("title") or folder.name
    text = ("river-board: this conversation works on the board " + title + " (" + str(folder) + ") as session " + names[0]
            + ". If no board.py wait runs among your background tasks, start its waiter in the background: "
            + waiter_command(folder, names[0]) + ". Its exit 1 \"No board here\" and exit 5 are not "
            "retried: see the board skill's Wake-up.")
    return adapter.resume_context(hook, text)


def start(hook):
    import board
    import board_platform
    adapter, sid, server, folder, session, hook_folder = server_of(hook)
    note_session(adapter, folder, hook)
    line = board_line(adapter, hook, sid, folder, server)
    rules = rules_for_the_start(folder, sid, line)
    if not adapter.REPLIES_THROUGH_HOOKS:
        line = joined(line, adapter.context("start", rules))
    if not server:
        return line if not adapter.REPLIES_THROUGH_HOOKS else adapter.hook_output("start", joined(rules, list_beside(folder, sid, hook, hook_folder, rules, "", "")))
    try:
        seen(server, sid, "start", hook_folder, session, more=work_said("start", hook))
    except OSError:
        if adapter.REPLIES_THROUGH_HOOKS:
            down = "river-board: this folder has a board, but its server is not running. Run: " + board_platform.command_line(BOARD_SCRIPT, "start")
            return adapter.hook_output("start", joined(down, rules, list_beside(folder, sid, hook, hook_folder, rules, down, "")))
        return line
    if not adapter.REPLIES_THROUGH_HOOKS:
        return line
    status = captured(board.status, without_teammates_cards(board.read_board(server)), session, board.pointer(folder).get("session"))
    scripts = " The board's scripts folder is " + str(BOARD_SCRIPT.parent) + " (run " + board_platform.command_line(BOARD_SCRIPT) + " <command>)."
    if os.environ.get(DRIVEN_VARIABLE) and not shell_reaches_board():
        scripts = ""
    text = "river-board: this folder works on a board as session " + str(session) + "." + scripts + " Its status:\n" + status
    waiting = "" if os.environ.get(DRIVEN_VARIABLE) else replies_text(server, folder, session, sid)
    named = session_line(adapter, session)
    status = (named + "\n" if named else "") + text
    return adapter.hook_output("start", in_room(joined(rules, list_beside(folder, sid, hook, hook_folder, rules, status, waiting)), status, waiting))


def start_list(hook):
    """Claude Code's second SessionStart hook: each has room of its own there, so the list of what the person kept does not take of the rules'."""
    import board_list
    adapter, sid, _, folder, _, at = server_of(hook)
    return adapter.context("start", listed(folder, sid, board_list.ROOM, begins_anew(hook), at))


def prompt(hook):
    import board_knowledge
    import board_list
    adapter, sid, server, folder, session, hook_folder = server_of(hook)
    note_session(adapter, folder, hook)
    if not adapter.REPLIES_THROUGH_HOOKS:
        rules = changed_rules(folder, sid)
        said = adapter.context("prompt", joined(rules, listed(folder, sid, board_list.ROOM - board_knowledge.size_of(rules), at=hook_folder)))
        if server:
            with contextlib.suppress(OSError):
                seen(server, sid, "prompt", hook_folder, session)
        return said
    if not server:
        return "" if os.environ.get(DRIVEN_VARIABLE) else adapter.hook_output("prompt", kept_since(folder, sid, hook_folder))
    try:
        seen(server, sid, "prompt", hook_folder, session)
    except OSError:
        return adapter.hook_output("prompt", kept_since(folder, sid, hook_folder))
    if os.environ.get(DRIVEN_VARIABLE) and str(hook.get("prompt") or "").startswith(SAID_NO):
        return ""  # what came since the turn began waits for the next one
    waiting = replies_text(server, folder, session, sid)
    named = session_line(adapter, session)
    said, driven = (named + "\n" if named and waiting else "") + waiting, bool(os.environ.get(DRIVEN_VARIABLE))
    # A turn the board runs for nothing is not begun (board_handover.blocks), so changed rules go with a reply there. What that hands over is no hook's output.
    room = None if driven and getattr(adapter, "DRIVE_HANDS_OVER", False) else board_knowledge.ROOM
    return adapter.hook_output("prompt", joined(said, kept_since(folder, sid, hook_folder, said, room) if waiting or not driven else ""))


def kept_since(folder, sid, at, beside="", room=None):
    """What the person keeps, for a session in the middle of its work: the rules when they changed, and then what else is new to it."""
    from board_knowledge import size_of
    from board_list import ROOM
    rules = changed_rules(folder, sid, beside, room)
    return joined(rules, listed(folder, sid, ROOM - (size_of(joined(beside, rules)) if room else size_of(rules)), at=at))


def compacted(hook):
    """An agent whose start hook does not run again after it shortened a conversation, and that says so with an event of its own (IBM Bob): the
    rules go with the next prompt."""
    _, sid, _, folder, _, _ = server_of(hook)
    if folder and sid and rules_given(folder, sid):
        note_rules(folder, sid, [])
    if folder and SESSION_ID.match(sid):
        forget_list(folder, sid)


def stop(hook):
    import board
    if os.environ.get(NO_TURNS_VARIABLE):
        return ""
    adapter, sid, server, folder, session, hook_folder = server_of(hook)
    if not server:
        return ""
    start_time, text = adapter.turn_from_hook(hook)
    kept = None
    if text.strip():
        now = datetime.now(timezone.utc).isoformat()
        status, answer = board.request(server, "POST", "/api/turn", {"sid": sid, "start": second_of(start_time) or second_of(now), "text": cut(text)}, timeout=HOOK_SECONDS)
        kept = answer.get("kept") if status == 200 and isinstance(answer, dict) else None
    # After a turn too: only /api/seen carries the folder and its session (see the module docstring).
    seen(server, sid, "stop", hook_folder, session, more=work_said("stop", hook), again=continued(hook))
    if not adapter.REPLIES_THROUGH_HOOKS:
        return waiter_check(adapter, hook, sid, server, folder) or chat_check(adapter, hook, sid, folder, kept)
    if not adapter.STOP_CONTINUES or hook.get("stop_hook_active") is True or hook.get("continuation_active") is True or os.environ.get(DRIVEN_VARIABLE):
        return ""  # in a turn the board runs, what came meanwhile gets a turn of its own
    return adapter.hook_output("stop", replies_text(server, folder, session, sid, only_new=True))


def boards_of(hook):
    """The data folders of the boards this conversation works on: its folder's own, and each on which its waiter listened."""
    import agent
    import board
    sid, hook_folder = agent.current().hook_session(hook)
    if not SESSION_ID.match(sid) or os.environ.get(DRIVEN_VARIABLE):
        return sid, []
    own = board_folder_of(hook_folder)
    others = [entry["project"] for entry in board.recorded_boards(sid) if not (own and board.same_folder(own, entry["project"]))]
    return sid, [board.board_dir(folder) for folder in ([own] if own else []) + others]


def failed(hook):
    import agent
    import board_stops
    adapter, now = agent.current(), datetime.now(timezone.utc)
    stop = dict(adapter.stop_failure(hook), agent=adapter.NAME, at=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    sid, boards = boards_of(hook)
    for board_dir in boards:
        if board_dir.is_dir():
            board_stops.leave(board_dir, sid, stop)


def works_again(hook):
    """Any other hook means the conversation works: a stop that no server has read yet is over."""
    import agent
    import board_stops
    if not hasattr(agent.current(), "stop_failure"):
        return
    sid, boards = boards_of(hook)
    for board_dir in boards:
        board_stops.forget(board_dir, sid)


def lost_waiter(server, folder, sid):
    """The session name whose waiter this conversation should run and does not, or None: a name it holds
    (held_names) that no waiter listens under now, that needs a waiter (needing_a_waiter) and whose turns the board does
    not run itself, read from the server."""
    import board
    import board_areas
    answer = board.ping(server)
    if answer is None:
        return None
    home = board.pointer(folder).get("session")
    cards = [doc["data"] for doc in board.list_docs(server, "streams")]
    wanted = needing_a_waiter(home, cards, board_areas.entries_of(board.get_doc(server, "meta", board_areas.DOCUMENT)))
    listening = set(answer.get("sessions") or []) | run_by_the_board(answer)
    return next((name for name in held_names(folder, sid) if name not in listening and name in wanted), None)


def waiter_check(adapter, hook, sid, server, folder):
    """At a turn end on an agent with a waiter: when the conversation's waiter is not among its background tasks
    (the adapter's background_commands, None when the hook's input does not list them) and it holds a name that needs
    one (lost_waiter), the adapter's stop_block, which keeps the conversation working with the command to start it.
    Never when this turn was already continued by a Stop hook, so the conversation is told once."""
    if hook.get("stop_hook_active") is True:
        return ""
    commands = adapter.background_commands(hook)
    if commands is None or any(WAITER_COMMAND.search(command) for command in commands):
        return ""
    name = lost_waiter(server, folder, sid)
    if not name:
        return ""
    import board
    title = board.pointer(folder).get("title") or folder.name
    return adapter.stop_block("river-board: your waiter for session " + name + " on " + title + " is not running, so "
                              "replies on its cards wait unread. Start it in the background: " + waiter_command(folder, name))


CHAT_REMINDER = ("river-board: you answered a message the person typed and wrote nothing on the board. Put its gist (what "
                 "was asked, what you did, the numbers) on the card it belongs to, as a talk line of kind chat, and refresh "
                 "that card's summary, news and next, as the board skill's \"Division of labour with the chat\" says. When "
                 "no card fits, or you asked which card, end the turn.")


def chat_check(adapter, hook, sid, folder, kept):
    """At a turn end on Claude Code: when the person typed the turn's prompt (the adapter's typed_turn), the turn wrote
    no transcript line on the board (`kept`, the server's answer to /api/turn, is False) and the conversation works on
    this board (held_names), the adapter's stop_block with CHAT_REMINDER. A turn with no text sends no /api/turn and is
    not reminded. Never when this turn was already continued by a Stop hook, so the conversation is told once."""
    if kept is not False or hook.get("stop_hook_active") is True:
        return ""
    if adapter.typed_turn(hook) is not True or not held_names(folder, sid):
        return ""
    return adapter.stop_block(CHAT_REMINDER)


def offer_session(event, hook):
    """Offers a new session to its folder's board (board_offers.py). In Claude Code a hook of its own does (board_waker.py)."""
    import agent
    adapter = agent.current()
    sid, folder = adapter.hook_session(hook)
    board_offers.offer_from_hook(event, hook, adapter, sid, folder)


def is_no_prompt(event, hook):
    """True for a prompt the person did not write, on an agent that sends others as prompts too (the adapter's person_typed)."""
    import agent
    return event == "prompt" and not getattr(agent.current(), "person_typed", lambda _: True)(hook)


def run(event, hook, said):
    """Runs the event's hook and keeps what it prints for the agent in said[0], then sends the sightings of the other
    boards that record the conversation (sight_recorded_boards). They come after said[0] is set, so a slow server
    there cannot cost the session what the hook prints: main prints it at HOOK_SECONDS whatever is still running."""
    if os.environ.get(NO_TURNS_VARIABLE):
        return
    if is_no_prompt(event, hook):
        with contextlib.suppress(BaseException):   # a hook never disturbs the session
            turn_goes_on(event, hook)
        return
    if event == "list":   # the start hook beside it does the rest
        try:
            said[0] = start_list(hook)
        except BaseException:
            nothing_printed()  # the same
        return
    try:
        if event == "failed":
            failed(hook)
        else:
            works_again(hook)
    except BaseException:
        pass  # a hook never disturbs the session
    if event == "failed":
        return
    if event == "compacted":
        try:
            compacted(hook)
        except BaseException:
            pass  # the same
        return
    try:
        offer_session(event, hook)
    except BaseException:
        pass  # the same
    try:
        said[0] = {"stop": stop, "start": start, "prompt": prompt}[event](hook) or ""
    except BaseException:
        nothing_printed()  # a hook never disturbs the session: any failure, a server that does not answer included, writes nothing
    try:
        sight_recorded_boards(event, hook)
        if event == "stop" and said[0]:   # the turn goes on with what this hook said
            turn_goes_on("prompt", hook)
    except BaseException:
        pass  # the same


def main():
    global LATER
    import board_platform
    LATER = []
    board_platform.utf8_console()   # a rule can be in any language
    output = sys.stdout
    sys.stdout = sys.stderr = open(os.devnull, "w")
    try:
        hook = json.loads(sys.stdin.read())
        event = sys.argv[1]
    except (ValueError, IndexError, OSError):
        os._exit(0)
    if not isinstance(hook, dict):
        os._exit(0)
    if sys.argv[2:4] and sys.argv[2] == "--agent" and len(sys.argv) > 3:
        os.environ["RIVER_BOARD_AGENT"] = sys.argv[3]
    said = [""]
    worker = threading.Thread(target=run, args=(event, hook, said), daemon=True)
    worker.start()
    worker.join(HOOK_SECONDS)
    if said[0]:
        try:
            output.write(said[0] + "\n")
            output.flush()
        except OSError:
            os._exit(0)
    if said[0] or not worker.is_alive():
        for note, args in list(LATER):
            with contextlib.suppress(Exception):   # it is handed over once more then
                note(*args)
    os._exit(0)


if __name__ == "__main__":
    main()
