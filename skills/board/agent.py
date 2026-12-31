"""Picks the agent adapter: the module that knows how the coding agent running the board's sessions works (its
environment variables, files, hook payloads and command line). The rest of the board asks the adapter and never reads
those itself.

$RIVER_BOARD_AGENT names the agent, in any case: "claude" (agent_claude.py), "codex" (agent_codex.py), "bob"
(agent_bob.py, IBM Bob) or "antigravity" (agent_antigravity.py). Left out, the shell tells: a Bob session's shell (agent_bob.in_session) is Bob's, whatever
else it has, since Bob runs as `node` and no process walk finds it; an Antigravity session's shell is Antigravity's, a Codex
session's Codex's, anything else Claude Code's. A shell with the variables of several of these (one started from the other's
shell) belongs to the agent whose process is the nearest above this one.
A name river-board does not know gets one warning on stderr per process, and the Claude Code adapter.

Bob's adapter has four names the others lack, asked for only where present: error_words (what an error of Bob's says, board_unable.py), note_session (the hooks note Bob's
session id, which its shell does not have), more_checks (doctor's lines for Bob only) and SESSION_NAME (the session
name board.py works as in a Bob shell, see board.agent_session). Claude Code's has stop_failure and stop_words (why a turn failed,
board_stops.py), sign_in_ends (board_sign_in.py), update_commands and update_environment (board_update_now.py), background_hook_session and
running_sessions and prints_only (Connect, board_waker.py and board_found.py), and the helper_ names (the small session that reads the
phone page, board_phone_helper.py), and installed_version, session_now, restart_session and work_at_stop (board_restart.py). An adapter whose DRIVE_COMMAND is not None has the other
DRIVE_ names too, and drive_problem: how the board runs that agent's turns (board_driver.py). Where it has conversation_file, the board looks before a turn
whether another program has that file open. Codex's has drive_client (its own protocol), folder_place, trust_target, holds_the_home_folder and folder_question (a folder it does not know), and handed_text
(what its hooks print, board_handover.py). One with closed_mode can answer in
a turn without tools (board_closed.py), and has CLOSED_COMMAND, CLOSED_WITHOUT, closed_place and closed_text beside it.
The others have is_session, which knows the agent by its command line (board_found.py).
For the start page (board_start.py) every adapter has signed_in, SIGN_IN_COMMAND and SHELL_NAMES. Claude Code's also has sessions_now,
session_folders, keeps and NEWEST_COPY.
For the usage panel (board_usage.py) one with LIMITS says how much of its limits is used, with LIMITS_SECONDS and LIMITS_NOTE beside it, one
with usage_files and usage_of has the tokens of its conversations in files, and one with COUNTS_COINS tells the coins a turn cost.
For the Chat tab's position Session (board_session.py) one with conversation_path and conversation_parts keeps its conversations in files the
board can read.
"""

import os
import sys
from pathlib import Path

import agent_antigravity
import agent_bob
import agent_claude
import agent_codex
import board_platform

AGENTS = {"claude": agent_claude, "codex": agent_codex, "bob": agent_bob, "antigravity": agent_antigravity}
VARIABLE = "RIVER_BOARD_AGENT"
GITHUB_URL = agent_claude.GITHUB_URL   # a git remote on GitHub, for any agent
warned = False
nearest = []   # the nearest agent process's name, once looked up


def nearest_agent():
    """The name of the nearest agent process above this one, or None; looked up once per process."""
    if not nearest:
        nearest.append(board_platform.nearest_ancestor(set(AGENTS) | {agent_antigravity.PROCESS_NAME})[0])
    return nearest[0]


def by_shell():
    """The agent whose session's shell this is: Bob's when its variable is set, else Antigravity's, Codex's or Claude Code's,
    the nearest agent process deciding when the shell has the variables of several."""
    if agent_bob.in_session():
        return agent_bob
    others = agent_codex.in_session() or agent_claude.in_session()
    if agent_antigravity.in_session() and (not others or nearest_agent() == agent_antigravity.PROCESS_NAME):
        return agent_antigravity
    if not agent_codex.in_session():
        return agent_claude
    if not agent_claude.in_session():
        return agent_codex
    return agent_codex if nearest_agent() == agent_codex.NAME else agent_claude


def shared_folder(adapter=None):
    """The folder of what a machine has once, whichever agent runs a session: the list of boards and the update check's
    files. It is .river-board in the home folder where that has the list, or where an agent other than Claude Code (`adapter`, or the one of this shell) starts it.
    Every machine that has the list in Claude Code's folder already (the adapters' river_board_folder) keeps it there."""
    adapter = adapter or current()
    old, new = adapter.river_board_folder(), Path.home() / ".river-board"
    if (new / "boards").is_dir() or (adapter is not agent_claude and not (old / "boards").is_dir()):
        return new
    return old


def abilities(adapter):
    """What the page shows only for a session of an agent that has it: the `phone` page with its pushes, and the `meters` with
    Compact."""
    return {"phone": adapter.PUSH_TOOL is not None, "meters": not adapter.METERS_UNAVAILABLE}


def current():
    global warned
    name = (os.environ.get(VARIABLE) or "").lower()
    if not name:
        return by_shell()
    if name in AGENTS:
        return AGENTS[name]
    if not warned:
        warned = True
        print("river-board: " + VARIABLE + " is " + repr(name) + ", which river-board does not know (it knows "
              + ", ".join(sorted(AGENTS)) + "). Using claude.", file=sys.stderr)
    return agent_claude
