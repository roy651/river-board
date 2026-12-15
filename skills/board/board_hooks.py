"""The plugin's Stop hook. Claude Code runs it when a turn ends; the person and the session never do.

Usage (the hook's input arrives as JSON on stdin):
  python3 board_hooks.py stop

In a project folder with a board whose server is running, it reads the text Claude wrote to the person in the turn
that just ended and sends it to the server's POST /api/turn with the session id and the turn's start. The server keeps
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
from pathlib import Path

HOOK_SECONDS = 5
TURN_TEXT_MAX = 20000
CUT_NOTE_MAX = 100        # characters the note on a cut text may add
NO_TURNS_VARIABLE = "RIVER_BOARD_NO_TURNS"
SESSION_ID = re.compile(r"^[A-Za-z0-9-]{1,100}$")
READ_CHUNK = 1024 * 1024
READ_MAX = 20 * 1024 * 1024   # bytes read back from the end of a transcript at most


# The turn in the transcript. Claude Code writes one JSON record per line. A turn starts at a `user` record that is a
# prompt: typed by the person, or sent by Claude Code as one (a task notification). A tool's result also comes as a
# `user` record, a skill's text as a `user` record marked isMeta, and the summary of a compaction as one marked
# isCompactSummary and isVisibleInTranscriptOnly: none of them starts a turn. Each block of Claude's answer is an
# `assistant` record of its own; only its `text` blocks are kept, never tool calls or thinking.

def is_prompt(record):
    if record.get("type") != "user" or record.get("isMeta") or record.get("isCompactSummary") or record.get("isVisibleInTranscriptOnly"):
        return False
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    return isinstance(content, list) and not any(isinstance(part, dict) and part.get("type") == "tool_result" for part in content)


def assistant_text(record):
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    parts = content if isinstance(content, list) else []
    return "\n\n".join(part["text"] for part in parts if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str))


def lines_from_end(path):
    """The transcript's lines, last first, read backwards in chunks so only the tail is in memory. Stops after READ_MAX
    bytes; the line cut by that limit is left out. A file that cannot be read gives no lines."""
    try:
        file = open(path, "rb")
    except (OSError, TypeError):
        return
    with file:
        position = file.seek(0, os.SEEK_END)
        read, rest = 0, b""
        while position > 0 and read < READ_MAX:
            size = min(READ_CHUNK, position, READ_MAX - read)
            position -= size
            read += size
            file.seek(position)
            pieces = (file.read(size) + rest).split(b"\n")
            rest = pieces[0]
            for piece in reversed(pieces[1:]):
                yield piece.decode("utf-8", errors="replace")
        if position == 0:
            yield rest.decode("utf-8", errors="replace")


def turn_of(lines_last_first, last_message):
    """The start time of the last turn (None when its prompt is not found) and the text Claude wrote in it, from the
    transcript's lines given last first, which are parsed only as far back as the turn's prompt. A line that is not JSON
    is skipped. Claude Code may not have written the turn's last message to the transcript yet when the hook runs: the
    hook's `last_assistant_message` is added when the text does not hold it."""
    texts, start = [], None
    for line in lines_last_first:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("isSidechain"):
            continue
        if record.get("type") == "assistant":
            texts.append(assistant_text(record))
        elif is_prompt(record):
            start = record.get("timestamp")
            break
    text = "\n\n".join(t for t in reversed(texts) if t.strip())
    if isinstance(last_message, str) and last_message.strip() and last_message.strip() not in text:
        text = (text + "\n\n" + last_message).strip()
    return start, text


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
    import board
    if os.environ.get(NO_TURNS_VARIABLE):
        return
    sid = str(hook.get("session_id") or "")
    folder = board_folder_of(Path(os.environ.get("CLAUDE_PROJECT_DIR") or hook.get("cwd") or "."))
    server = board.read_server_file(folder) if folder else None
    if not server or not SESSION_ID.match(sid):
        return
    start, text = turn_of(lines_from_end(hook.get("transcript_path")), hook.get("last_assistant_message"))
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
