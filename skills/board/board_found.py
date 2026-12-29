"""What "Find running sessions" finds (board_connect.py): the sessions on this machine that are on no board, whatever their folder.
Claude Code lists its own. Codex, Bob and Antigravity have no command for that, so theirs come from the list of programs: only what
runs in a terminal, and of its command line nothing but which agent it is.

Each comes as {sid, agent, folder, name, at, doing, pid, place, board, why, below, more}. `place` says what the page can do with it:
- "here": its folder belongs to this board, and its hook offers it.
- "elsewhere": its folder belongs to no board. Connect joins the folder, unless `why` says why not. `below` names the folders with work in
  them that would join too, and `more` counts the others.
- "other": its folder belongs to the board named `board`.
- "program": an agent without a list of its own. Where its folder has a board, `type` is what the person types in it. Else `terminal` is
  true: the line for a terminal joins the folder to this board (join_line) and ends with `setup`, and `alone` opens a board there instead.
`joined` is the session name that a joined folder has."""

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_init
import board_offers
import board_platform
import board_updates
import board_waker

BELOW_NAMED = 3
BOARD_SERVER, PRINTS_ONLY = "a board's server", "answers and ends"   # kinds of programs, beside the names of the agents
PLUGIN = Path(__file__).resolve().parents[2]
APP = (".river-board", "app")   # where the installer keeps River Board, in the home folder
START_THERE = " Start the session in the folder of its work, then look again."


def kind_of(words):
    """What a program is, from the words of its command line."""
    if any(os.path.basename(word) == "board_server.py" for word in words):
        return BOARD_SERVER
    if agent.AGENTS["claude"].prints_only(words):
        return PRINTS_ONLY
    return next((name for name, adapter in agent.AGENTS.items() if hasattr(adapter, "is_session") and adapter.is_session(words)), "")


def above(programs, pid):
    """The program and those that started it, the nearest first."""
    chain = []
    while pid in programs and pid not in chain:
        chain.append(pid)
        pid = programs[pid][0]
    return chain


def in_terminals(programs, offered):
    """The pids of the sessions of Codex, Bob and Antigravity that a person opened in a terminal and whose hook did not reach a board:
    `offered` are the processes of those. An agent can run as a program that starts another one: the first of them counts."""
    is_agent = lambda pid: programs[pid][3] in agent.AGENTS
    reached = {pid for one in offered for pid in above(programs, one)}
    found = []
    for pid, (_, _, in_terminal, _) in programs.items():
        starters = above(programs, pid)[1:]
        if is_agent(pid) and in_terminal and pid not in reached and not any(is_agent(one) or programs[one][3] == BOARD_SERVER for one in starters):
            found.append(pid)
    return found


# The boards of this machine.

class OtherBoards:
    """What the other boards of this machine have already, from their files."""

    def __init__(self, project):
        self.conversations, self.helpers, self.processes = set(), set(), set()
        for other in board_waker.boards_known():
            if board_offers.same_folder(other, project):
                continue
            folder = board_offers.board_dir(other)
            self.conversations |= {sid for sid in board_offers.read_json(folder / "claude_ids.json").values() if isinstance(sid, str)}
            mirror = board_offers.read_json(folder / "data" / "meta" / "mirror.json").get("data")
            self.helpers |= {str(mirror["helperId"])} if isinstance(mirror, dict) and mirror.get("helperId") else set()
            self.processes |= {offer.get("pid") for sid, offer in board_offers.offers(other).items() if board_offers.connected_name(other, sid)}


# The folder of a session.

def in_words(folder):
    """The folder as the person writes it, with ~ for the home folder."""
    try:
        below = Path(folder).relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return str(folder)
    return "~" if below == "." else "~/" + below


def why_not_to_join(folder):
    """Why the page does not join this folder to the board, with what the person can do, or ""."""
    home, pointer = Path.home().resolve(), board_offers.pointer_of(folder)
    if not folder.is_dir():
        return "Its folder is gone." + START_THERE
    if any(board_offers.same_folder(folder, place) for place in [home, *home.parents]):
        return ("Its folder is your home folder" if board_offers.same_folder(folder, home) else "Your home folder is in its folder") + ", and every folder below would join the board." + START_THERE
    if any(board_offers.same_folder(folder, place) for place in (tempfile.gettempdir(), "/tmp", "/var/tmp")):
        return "Its folder is where this machine keeps temporary files, and every folder there would join the board." + START_THERE
    if pointer.parent.resolve() != pointer.parent:
        return "The .claude folder there is a link to another place." + START_THERE
    if os.path.lexists(pointer):
        return "Its folder has a .claude/board.json already, whose board is gone. Delete that file, then look again."
    if not os.access(pointer.parent if pointer.parent.exists() else folder, os.W_OK | os.X_OK):
        return "The board may not write in its folder." + START_THERE
    return ""


def folders_below(folder):
    """The names of the folders directly in this one that join with it and have work in them: a git repository or a .claude folder. One
    with a board of its own does not join, nor does a link, whose folder is elsewhere. One that cannot be read is left out."""
    def joins(place):
        try:
            works_in = not place.is_symlink() and ((place / ".git").exists() or board_offers.pointer_of(place).parent.is_dir())
            return works_in and not board_offers.pointer_of(place).exists()
        except OSError:
            return False
    try:
        return sorted((place.name for place in folder.iterdir() if joins(place)), key=str.lower)
    except OSError:
        return []


def place(entry, project):
    """Adds to a session that was found where it stands: `place` and what goes with it. A folder that cannot be read has no Connect."""
    entry.update(place="elsewhere" if entry["agent"] == "claude" else "program", board="", why="", below=[], more=0, joined="", type="", terminal=False, setup="", alone="")
    try:
        find_place(entry, project)
    except (OSError, RuntimeError):  # RuntimeError: links that lead to each other, before Python 3.13
        entry["why"] = "The board may not read its folder." + START_THERE
    return entry


def find_place(entry, project):
    adapter, folder = agent.AGENTS[entry["agent"]], Path(entry["folder"]).resolve()
    entry["folder"] = str(folder)
    board, name = board_offers.nearest_board(folder)
    here = board is not None and board_offers.same_folder(board, project)
    if board and not here:
        entry["board"] = board_waker.board_words(board)[0]
    if entry["place"] == "elsewhere" and board:
        entry.update(place="here" if here else "other", joined=name or "")
    elif board:
        entry["type"] = adapter.BOARD_COMMAND
    else:
        entry["why"] = why_not_to_join(folder)
    if board or entry["why"]:
        return
    below = folders_below(folder)
    entry.update(below=below[:BELOW_NAMED], more=len(below[BELOW_NAMED:]))
    if entry["place"] == "program":
        entry.update(terminal=True, setup=setup_for(adapter, folder), alone=install_line(folder, adapter))


# The lines for a terminal, for an agent without Connect.

def install_line(folder, adapter):
    """The installer's line, in this folder."""
    return board_updates.update_lines(Path.home().joinpath(*APP), folder, adapter.NAME)[0]   # never on Windows, where no programs are looked at


def in_folder(copy, folder):
    """The start of a line that runs that copy's board.py for the folder."""
    return board_platform.command_line(copy / "skills" / "board" / "board.py", "--project", folder)


def join_line(folder, project, name):
    """What joins the folder to this board, as the person types it."""
    return in_folder(PLUGIN, folder) + " join " + board_platform.typed(project) + " --session " + board_platform.typed(name)


def setup_for(adapter, folder):
    """What stands behind join_line, so that the agent has River Board's hooks there: "" where it has them. An agent's hooks name
    the copy they run from, so that has to be one that stays. Without one the installer gets it."""
    in_use = None if hasattr(adapter, "hooks_missing") else board_init.copy_in_use(adapter.NAME)
    if not adapter.hooks_missing(folder) if hasattr(adapter, "hooks_missing") else in_use and (in_use / "skills" / "board" / "board_hooks.py").is_file():
        return ""
    copies = [copy for copy in (PLUGIN, Path.home().joinpath(*APP)) if (copy / "skills" / "board" / "board.py").is_file() and not agent.AGENTS["claude"].keeps(copy)]
    return " && " + (in_folder(copies[0], folder) + " init --agent " + adapter.NAME + " --yes" if copies else install_line(folder, adapter))


# The look.

def look(lister, project):
    """(the sessions, what could not be looked for, as sentences). (None, ...) when nothing could."""
    listed = lister.running_sessions()
    programs = board_platform.programs_of_the_person(kind_of)
    others = OtherBoards(project)
    found = [dict(entry, agent=lister.NAME) for entry in listed or []
             if entry["sid"] not in others.conversations and not any(entry["sid"].startswith(helper) for helper in others.helpers)
             and (programs or {}).get(entry["pid"], ("", 0, True, ""))[3] != PRINTS_ONLY]
    offered = {offer.get("pid") for offer in board_offers.offers(project).values()} | others.processes
    in_terminal = in_terminals(programs, offered) if programs else []
    folders = board_platform.working_folders(in_terminal) if programs is not None else None
    if in_terminal and not folders and any(board_platform.process_alive(pid) for pid in in_terminal):
        folders = None
    now = datetime.now(timezone.utc)
    for pid in in_terminal:
        if pid in (folders or {}):
            _, run_for, _, name = programs[pid]
            found.append({"sid": name + "-" + str(pid), "agent": name, "folder": folders[pid], "name": "", "at": (now - timedelta(seconds=run_for)).strftime("%Y-%m-%dT%H:%M:%SZ"), "doing": "", "pid": pid})
    missed = [lister.DISPLAY_NAME + " did not say which sessions run."] if listed is None else []
    if folders is None:
        missed.append("Codex, Bob and Antigravity could not be looked for.")
    if listed is None and not found:
        return None, missed
    return [place(entry, project) for entry in found], missed
