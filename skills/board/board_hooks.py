"""The plugin's Stop hook. Claude Code runs it when a turn ends; the person and the session never do.

Usage (the hook's input arrives as JSON on stdin):
  python3 board_hooks.py stop

In a project folder with a board whose server is running, it reads the text Claude wrote to the person in the turn
that just ended (the agent adapter reads it from the hook's input: agent_claude.turn_from_hook) and sends it to the server's POST /api/turn with the session id and the turn's start. The server keeps
it as a `turns` document only when the session wrote at least one transcript line through board.py in that turn (see
keep_turn in board_server.py). The page shows it under those lines when "Full text" is ticked.

It never starts, restarts or replaces the server: with no server answering, it writes nothing. It prints nothing and
always exits 0, so a session never sees it. The work stops after HOOK_SECONDS. With RIVER_BOARD_NO_TURNS set in its
environment it does nothing: the board sets it for the `claude` process of Explain, and a person can set it to turn
the hook off.
"""

import json
import os
import re
import sys
import threading
from datetime import datetime, timezone

HOOK_SECONDS = 5
TURN_TEXT_MAX = 20000
CUT_NOTE_MAX = 100        # characters the note on a cut text may add
NO_TURNS_VARIABLE = "RIVER_BOARD_NO_TURNS"
SESSION_ID = re.compile(r"^[A-Za-z0-9-]{1,100}$")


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


def stop(hook):
    import agent
    import board
    if os.environ.get(NO_TURNS_VARIABLE):
        return
    adapter = agent.current()
    sid, hook_folder = adapter.hook_session(hook)
    folder = board_folder_of(hook_folder)
    server = board.read_server_file(folder) if folder else None
    if not server or not SESSION_ID.match(sid):
        return
    start, text = adapter.turn_from_hook(hook)
    if not text.strip():
        return
    now = datetime.now(timezone.utc).isoformat()
    board.request(server, "POST", "/api/turn", {"sid": sid, "start": second_of(start) or second_of(now), "text": cut(text)}, timeout=HOOK_SECONDS)


def run(event, hook):
    try:
        {"stop": stop}[event](hook)
    except BaseException:
        pass  # a hook never disturbs the session: any failure, a server that does not answer included, writes nothing


def main():
    sys.stdout = sys.stderr = open(os.devnull, "w")
    try:
        hook = json.loads(sys.stdin.read())
        event = sys.argv[1]
    except (ValueError, IndexError, OSError):
        os._exit(0)
    if not isinstance(hook, dict):
        os._exit(0)
    worker = threading.Thread(target=run, args=(event, hook), daemon=True)
    worker.start()
    worker.join(HOOK_SECONDS)
    os._exit(0)


if __name__ == "__main__":
    main()
