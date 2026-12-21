"""The plugin's hooks. The agent runs them; the person and the session never do.

Usage (the hook's input arrives as JSON on stdin):
  python3 board_hooks.py stop | start | prompt [--agent <name>]

stop, when a turn ends: in a project folder with a board whose server is running, it reads the text the agent wrote to
the person in the turn that just ended (the agent adapter reads it from the hook's input: turn_from_hook) and sends it
to the server's POST /api/turn with the session id and the turn's start. The server keeps it as a `turns` document
only when the session wrote at least one transcript line through board.py in that turn (see keep_turn in
board_server.py). The page shows it under those lines when "Full text" is ticked.

start, when a session starts, and prompt, when the person sends a prompt: they tell the server the hook ran (POST
/api/seen), for `board.py doctor`, with the hook's folder and that folder's session name, for the session record
(see board_doctor). stop sends /api/seen too, after /api/turn when there was text: /api/turn carries neither the
folder nor the session, since an older server refuses a turn with other fields.

On an agent whose replies come through the hooks (the adapter's REPLIES_THROUGH_HOOKS: Codex and IBM Bob, which have
no waiter wake), the hooks also hand the board to the session, in the shape the adapter's hook_output gives: start the
board's status and the replies waiting, prompt the replies waiting. Where a Stop hook can continue the session (the
adapter's STOP_CONTINUES: Codex), stop hands the replies waiting when one of them was not handed to this session
before (by any of its hooks: HANDED_FILE beside the data remembers what each session was handed) and the turn was not
already continued by it. So a reply the session leaves open blocks its Stop hook once, not every turn. Elsewhere (Bob)
stop only keeps the turn's text, and the replies wait for the next prompt. On Claude Code they print nothing. --agent
names the adapter for a hook whose environment does not tell (Codex's hooks.json passes --agent codex, Bob's plugin
--agent bob).

An agent whose shell has no session id (the adapter has note_session: Bob) learns it from start and prompt, which note
the session as the folder's latest (note_session below).
An agent that names its own sessions (the adapter has SESSION_NAME: Bob) works as the session board.agent_session
gives, and say so in the first line of start, and of prompt when it hands something over: "You work on this board as
the session bob."

They never start, restart or replace the server: with no server answering, they write nothing. They always exit 0, so
a session never sees a failure. The work stops after HOOK_SECONDS. With RIVER_BOARD_NO_TURNS set in their environment
they do nothing: the board sets it for the `claude` process of Explain, and a person can set it to turn the hooks off.
"""

import contextlib
import io
import json
import os
import re
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

HOOK_SECONDS = 5
TURN_TEXT_MAX = 20000
CUT_NOTE_MAX = 100        # characters the note on a cut text may add
NO_TURNS_VARIABLE = "RIVER_BOARD_NO_TURNS"
SESSION_ID = re.compile(r"^[A-Za-z0-9-]{1,100}\Z")
BOARD_SCRIPT = Path(__file__).resolve().with_name("board.py")
HANDED_FILE = "hooks_handed.json"
HANDED_SESSIONS = 50      # sessions whose handed things are kept
HANDED_KEYS = 200         # things kept per session, the newest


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


def server_of(hook):
    """The adapter, the session id, the board's server (None when the folder has no board or its server file), the
    board's folder, the session's name on it and the hook's folder."""
    import agent
    import board
    adapter = agent.current()
    sid, hook_folder = adapter.hook_session(hook)
    folder = board_folder_of(hook_folder)
    if not folder or not SESSION_ID.match(sid):
        return adapter, sid, None, None, None, hook_folder
    session = board.agent_session(hook_folder.resolve()) or board.board_folder(hook_folder.resolve())[1]
    return adapter, sid, board.read_server_file(folder), folder, session, hook_folder


def session_line(adapter, session):
    """The line that tells a session of an agent that names its own sessions (Bob) which session it works as, or ""."""
    if not getattr(adapter, "SESSION_NAME", None):
        return ""
    return "You work on this board as the session " + str(session) + "."


def seen(server, sid, event, hook_folder, session):
    import agent
    import board
    body = {"sid": sid, "event": event, "agent": agent.current().NAME, "folder": str(hook_folder), "session": session}
    board.request(server, "POST", "/api/seen", body, timeout=HOOK_SECONDS)


def captured(function, *args):
    """What the function prints, as text."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        function(*args)
    return printed.getvalue().strip()


def wake_keys(woken):
    """One key per thing that wakes the session, changing when the thing changes: a reply by its item and reply time,
    a due card by its card and wake time, a compact request by its counter, a mirror request by its wish and time."""
    import board
    _, replies, due, compact, copy, _ = woken
    keys = ["reply " + str(item.get("id")) + " " + str(item.get("repliedAt")) for _, item in replies]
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


def note_handed(board_dir, handed, sid, keys):
    """Adds the keys to what this session was handed and writes the file, keeping the sessions handed something last.
    The first write also adds the file to the board's .gitignore."""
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


def replies_text(server, folder, session, sid, only_new=False):
    """The replies, due cards and requests waiting for this session, as the waiter prints them, or "". With only_new,
    "" also when this session (agent session id `sid`) was handed every one of them before."""
    import board
    import snapshot
    docs = {name: board.list_docs(server, name) for name in snapshot.COLLECTIONS}
    board_docs = {name: [dict(doc["data"], id=doc["id"]) for doc in found] for name, found in docs.items()}
    versions = {name: {doc["id"]: doc["version"] for doc in found} for name, found in docs.items()}
    woken = board.wake_reasons(board_docs, session, board.pointer(folder).get("session"), versions)
    if not woken:
        return ""
    keys, handed = wake_keys(woken), read_handed(board.board_dir(folder))
    if only_new and set(keys) <= set(handed.get(sid) or []):
        return ""
    note_handed(board.board_dir(folder), handed, sid, keys)
    waiting = captured(board.print_wake, board.meta_board(woken[0]), *woken[1:], board.board_dir(folder) / "attachments")
    return ("river-board: something waits on the board for session " + str(session) + ". Handle it as the board skill's "
            "\"Reading replies\" says, and stamp seenAt on each reply you read.\n" + waiting)


def note_session(adapter, folder, hook):
    """Notes the hook's session for the board.py commands of its shell, on an agent whose shell has no session id."""
    import board
    note = getattr(adapter, "note_session", None)
    if note and folder:
        note(board.board_dir(folder), hook)


def start(hook):
    import board
    adapter, sid, server, folder, session, hook_folder = server_of(hook)
    note_session(adapter, folder, hook)
    if not server:
        return ""
    try:
        seen(server, sid, "start", hook_folder, session)
    except OSError:
        if adapter.REPLIES_THROUGH_HOOKS:
            return adapter.hook_output("start", "river-board: this folder has a board, but its server is not running. "
                                       "Run: python3 " + str(BOARD_SCRIPT) + " start")
        return ""
    if not adapter.REPLIES_THROUGH_HOOKS:
        return ""
    status = captured(board.status, board.read_board(server), session, board.pointer(folder).get("session"))
    text = ("river-board: this folder works on a board as session " + str(session) + ". The board's scripts folder is "
            + str(BOARD_SCRIPT.parent) + " (run python3 " + str(BOARD_SCRIPT) + " <command>). Its status:\n" + status)
    waiting = replies_text(server, folder, session, sid)
    named = session_line(adapter, session)
    return adapter.hook_output("start", (named + "\n" if named else "") + text + ("\n\n" + waiting if waiting else ""))


def prompt(hook):
    adapter, sid, server, folder, session, hook_folder = server_of(hook)
    note_session(adapter, folder, hook)
    if not server:
        return ""
    seen(server, sid, "prompt", hook_folder, session)
    if not adapter.REPLIES_THROUGH_HOOKS:
        return ""
    waiting = replies_text(server, folder, session, sid)
    named = session_line(adapter, session)
    return adapter.hook_output("prompt", (named + "\n" if named and waiting else "") + waiting)


def stop(hook):
    import board
    if os.environ.get(NO_TURNS_VARIABLE):
        return ""
    adapter, sid, server, folder, session, hook_folder = server_of(hook)
    if not server:
        return ""
    start_time, text = adapter.turn_from_hook(hook)
    if text.strip():
        now = datetime.now(timezone.utc).isoformat()
        board.request(server, "POST", "/api/turn", {"sid": sid, "start": second_of(start_time) or second_of(now), "text": cut(text)}, timeout=HOOK_SECONDS)
    # After a turn too: only /api/seen carries the folder and its session (see the module docstring).
    seen(server, sid, "stop", hook_folder, session)
    if not adapter.STOP_CONTINUES or hook.get("stop_hook_active") is True:
        return ""
    return adapter.hook_output("stop", replies_text(server, folder, session, sid, only_new=True))


def run(event, hook, said):
    """Runs the event's hook and keeps what it prints for the agent in said[0]."""
    try:
        if os.environ.get(NO_TURNS_VARIABLE):
            return
        said[0] = {"stop": stop, "start": start, "prompt": prompt}[event](hook) or ""
    except BaseException:
        pass  # a hook never disturbs the session: any failure, a server that does not answer included, writes nothing


def main():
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
            pass
    os._exit(0)


if __name__ == "__main__":
    main()
