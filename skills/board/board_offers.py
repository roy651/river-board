"""The sessions that offer themselves to the board of their folder, so that no `/board` has to be typed: the files, and what of
them the hooks need. The person decides on the page (board_connect.py, the server's part), and in Claude Code the plugin's
background hook waits for it (board_waker.py).

In .claude/board/connect/:
- <session id>.json, an offer: {sid, agent, folder, joined, title, source, at, pid, began, waker, told, woke}. The session's hook writes it, and
  nobody else. `joined` is the session name a joined folder has: the server reads no folder of the person's while others wait for it. `pid` is the agent's process and `began` its start: an offer whose process is gone is over. `waker` is the process of the background
  hook, `told` the press that hook handed to the session last, and `woke` what it woke the session for, each with how
  often and when.
- answers.json, what the person said of each: {"<session id>": {"answer": "connect" or "no", "name", "at"}}. The server writes it,
  and nobody else. "removed" is the answer of a session whose tab the person removed: its hook waits on, and only Find lists it. `joins` is there when that Connect also joined the session's folder to this board, {folder, name, at, pid} of the
  session as it was found, `made`: whether the folder had no .claude before, and `joined`: whether its pointer was there
  already. It is null once the session listened by itself. `over` is there on one that joined a folder and whose name the person gave to
  another session since: it only keeps the line with Cancel. The newest answer with a name says which conversation the name was given to.
- <session id>.told, the time of such a press once the session heard of it. The hook writes it. It stays when the session ends, so that
  the conversation is not told again when it is resumed.

A waiting hook is one process per open session. So this file reads the few files it needs itself: board.py, which has the same
search for a board, would more than double the memory of each."""

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import board_platform

FOLDER = "connect"
ANSWERS_FILE = "answers.json"
ANSWERS_KEPT = 300
TOLD = ".told"
SETTING = "offerSessions"         # in meta/settings, on when it is not there
# The variables board_hooks.py names NO_TURNS_VARIABLE and DRIVEN_VARIABLE: a session the board starts itself has one of them.
STARTED_BY_THE_BOARD = ("RIVER_BOARD_NO_TURNS", "RIVER_BOARD_DRIVEN")
SESSION_ID = re.compile(r"[A-Za-z0-9-]{1,100}")
NAME_MAX = 60
TITLE_MAX = 120
WITHOUT_PROCESS = 12 * 60 * 60    # an offer whose process is not known is over after this many seconds
SHELLS = {"sh", "bash", "zsh", "dash", "fish", "env"}
ANCESTORS_MAX = 8


def read_json(path):
    """The JSON object in the file, or {}."""
    try:
        found = json.loads(board_platform.read_text(Path(path)))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def write_json(path, content):
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    temporary.write_text(json.dumps(content), encoding="utf-8")
    board_platform.replace(temporary, path)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def one_line(text, longest):
    """A name or title as one line without control characters, or "" when it is none."""
    text = " ".join(text.split()) if isinstance(text, str) else ""
    return "".join(letter for letter in text if letter.isprintable())[:longest].strip()


# The board of a folder.

def nearest_pointer(folder):
    """The nearest folder from this one up that has a .claude/board.json, as board.find_project finds it, or None."""
    folder = Path(folder).resolve()
    ceiling = Path.home().resolve().parent
    for candidate in [folder, *folder.parents]:
        if candidate == ceiling:
            return None
        if pointer_of(candidate).is_file():
            return candidate
    return None


def nearest_board(folder):
    """(the folder of the board, the session name a joined folder has there or None) for a session that works in `folder`: the
    pointer of nearest_pointer, as board.board_folder reads it. (None, None) without."""
    place = nearest_pointer(folder)
    here = read_json(pointer_of(place)) if place else {}
    joined = here.get("board")
    if here.get("mode") == "local":
        return place, None
    if here.get("mode") == "joined" and isinstance(joined, str) and read_json(pointer_of(joined)).get("mode") == "local":
        return Path(joined).resolve(), here.get("session")
    return None, None


def same_folder(one, other):
    """Whether both are one folder, also under two spellings, such as two letter cases on a disk that takes them for one."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return str(one) == str(other)


def pointer_of(folder):
    return Path(folder) / ".claude" / "board.json"


def pointer_text(project, name):
    """What .claude/board.json of a folder says that joined the board of the folder `project` under this session name."""
    return json.dumps({"mode": "joined", "board": str(project), "session": name}, indent=2, ensure_ascii=False) + "\n"


def write_pointer(folder, project, name):
    """Joins `folder` to that board. FileExistsError where a pointer is there, also one that somebody else writes at this moment."""
    here = pointer_of(folder)
    here.parent.mkdir(exist_ok=True)
    with open(here, "x", encoding="utf-8") as file:
        file.write(pointer_text(project, name))


def board_dir(project):
    return Path(project) / ".claude" / "board"


def switched_on(project):
    """"Offer new sessions to connect" in the settings menu, as the server wrote it last."""
    settings = read_json(board_dir(project) / "data" / "meta" / "settings.json").get("data")
    return not (isinstance(settings, dict) and settings.get(SETTING) is False)


# The files.

def folder_of(project):
    """The folder of the offers, made when it is missing. It keeps itself out of git."""
    folder = board_dir(project) / FOLDER
    if not folder.is_dir():
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        (folder / ".gitignore").write_text("*\n", encoding="utf-8")
    return folder


def path_of(project, sid):
    return board_dir(project) / FOLDER / (sid + ".json")


def offer_of(project, sid):
    return read_json(path_of(project, sid))


def offers(project):
    """{session id: offer} of every file there."""
    found = {path.stem: read_json(path) for path in (board_dir(project) / FOLDER).glob("*.json") if path.name != ANSWERS_FILE}
    return {sid: offer for sid, offer in found.items() if offer.get("sid") == sid and SESSION_ID.fullmatch(sid)}


def withdraw(project, sid):
    path_of(project, sid).unlink(missing_ok=True)


def answers(project):
    return read_json(board_dir(project) / FOLDER / ANSWERS_FILE)


def answer_of(project, sid):
    """What the person said of this session: {"answer", "name", "at"}, or {}."""
    found = answers(project).get(sid)
    return found if isinstance(found, dict) else {}


def write_answer(project, sid, answer):
    """The caller holds the store's lock."""
    kept = answers(project)
    kept.pop(sid, None)  # put back as the newest
    kept[sid] = answer
    kept = dict(list(kept.items())[-ANSWERS_KEPT:])
    write_json(folder_of(project) / ANSWERS_FILE, kept)
    for path in folder_of(project).glob("*" + TOLD):
        if path.stem not in kept:
            path.unlink(missing_ok=True)


def told_path(project, sid):
    return board_dir(project) / FOLDER / (sid + TOLD)


def waits_to_join(project, sid, answer):
    """Whether this Connect joined the session's folder and the session has not heard of it yet. A folder without a board had no hook
    that waits, so the press waits for the one that runs after the session's next turn."""
    if answer.get("answer") != "connect" or not isinstance(answer.get("joins"), dict):
        return False
    try:
        return board_platform.read_text(told_path(project, sid)) != answer.get("at")
    except OSError:
        return True


def connected_name(project, sid):
    """The name under which the person connected this session, or None."""
    answer = answer_of(project, sid)
    return answer.get("name") if answer.get("answer") == "connect" and not answer.get("over") else None


def given_to(project, name):
    """(the conversation the person gave the name to with Connect, when), or ("", "")."""
    for sid, answer in reversed(list(answers(project).items())):
        if isinstance(answer, dict) and answer.get("answer") == "connect" and answer.get("name") == name and not answer.get("over"):
            return sid, str(answer.get("at") or "")
    return "", ""


# An offer.

def is_alive(offer):
    """Whether the session of the offer is still open."""
    pid = offer.get("pid")
    if isinstance(pid, int):
        return board_platform.still_runs(pid, offer.get("began"))
    try:
        began = datetime.strptime(str(offer.get("at")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return False
    return time.time() - began < WITHOUT_PROCESS


def is_open(project, sid):
    """Whether this conversation is open in a session that is known to run."""
    offer = offer_of(project, sid)
    return bool(offer) and is_alive(offer)


def agent_process():
    """The process of the agent that ran this hook: the nearest above it that is no shell. None when it is not known."""
    if board_platform.windows():
        return next(reversed(board_platform.watched_ancestors(os.getpid())), None)
    pid = os.getppid()
    for _ in range(ANCESTORS_MAX):
        found = board_platform.process_of(pid) if pid > 1 else None
        if found is None:
            return None
        above, executable, _ = found
        if executable.lstrip("-") not in SHELLS:
            return pid
        pid = above
    return None


def may_offer(hook, sid):
    """Whether the hook's session is one to offer: none that the board started, and no subagent."""
    return bool(SESSION_ID.fullmatch(sid)) and not any(os.environ.get(name) for name in STARTED_BY_THE_BOARD) and not hook.get("agent_id")


def write_offer(project, sid, agent_name, folder, hook, pid, **more):
    """Writes the session's offer, keeping what an earlier one of it holds."""
    earlier = offer_of(project, sid)
    begins = {} if earlier and hook.get("source") in (None, "compact") else {"source": hook.get("source"), "at": now_iso()}
    offer = {"title": "", "source": None, **earlier, **begins, "sid": sid, "agent": agent_name, "folder": str(Path(folder).resolve()), "joined": nearest_board(folder)[1] or "", "pid": pid,
             "began": board_platform.started(pid) if pid else "", **more}
    offer["title"] = one_line(hook.get("session_title"), TITLE_MAX) or offer["title"]
    write_json(folder_of(project) / (sid + ".json"), offer)
    if pid is not None:
        withdraw_others(project, sid, pid)
    return offer


def withdraw_others(project, sid, pid):
    """A process has one conversation at a time, `sid` from now on (/clear begins another, /resume goes to another): the offers it made
    for the ones before are taken back, and with an offer goes the hook that waits for it."""
    for other, found in offers(project).items():
        if other != sid and found.get("pid") == pid:
            withdraw(project, other)


def offer_from_hook(event, hook, adapter, sid, folder):
    """The part of the hooks that end at once (board_hooks.py). An agent without a background hook offers its session here, from the
    folder with the board's pointer alone, since its other hooks work in no folder below it. In Claude Code only the name the
    person gave the session is taken in, which the prompt's hook has."""
    project = nearest_board(folder)[0] if event in ("start", "prompt") and may_offer(hook, sid) else None
    if project is None:
        return
    earlier = offer_of(project, sid)
    if not adapter.REPLIES_THROUGH_HOOKS:
        title = one_line(hook.get("session_title"), TITLE_MAX)
        if earlier and title and title != earlier.get("title"):
            write_json(path_of(project, sid), dict(earlier, title=title))
    elif (Path(folder) / ".claude" / "board.json").is_file() and switched_on(project) and not (earlier and is_alive(earlier)):
        # Also one that has its answer: the page does not show it, and the board knows by it that the session is open.
        write_offer(project, sid, adapter.NAME, folder, hook, agent_process())
