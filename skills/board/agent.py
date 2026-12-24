"""Picks the agent adapter: the module that knows how the coding agent running the board's sessions works (its
environment variables, files, hook payloads and command line). The rest of the board asks the adapter and never reads
those itself.

$RIVER_BOARD_AGENT names the agent, in any case: "claude" (agent_claude.py), "codex" (agent_codex.py) or "bob"
(agent_bob.py, IBM Bob). Left out, the shell tells: a Bob session's shell (agent_bob.in_session) is Bob's, whatever
else it has, since Bob runs as `node` and no process walk finds it; a Codex session's shell is Codex's, anything else
Claude Code's. A shell with both Codex's and Claude Code's variables (one started from the other's shell) belongs to
the agent whose process is the nearest above this one.
A name river-board does not know gets one warning on stderr per process, and the Claude Code adapter.

Bob's adapter has three names the others lack, asked for only where present: note_session (the hooks note Bob's
session id, which its shell does not have), more_checks (doctor's lines for Bob only) and SESSION_NAME (the session
name board.py works as in a Bob shell, see board.agent_session). Claude Code's has stop_failure and stop_words (why a turn failed,
board_stops.py), sign_in_ends (board_sign_in.py) and the helper_ names (the small session that reads the
phone page, board_phone_helper.py). An adapter whose DRIVE_COMMAND is not None has the other
DRIVE_ names too, and drive_problem: how the board runs that agent's turns (board_driver.py). One with closed_mode can answer in
a turn without tools (board_closed.py), and has CLOSED_COMMAND, CLOSED_WITHOUT, closed_place and closed_text beside it.
"""

import os
import sys
from pathlib import Path

import agent_bob
import agent_claude
import agent_codex
import board_platform

AGENTS = {"claude": agent_claude, "codex": agent_codex, "bob": agent_bob}
VARIABLE = "RIVER_BOARD_AGENT"
GITHUB_URL = agent_claude.GITHUB_URL   # a git remote on GitHub, for any agent
warned = False
nearest = []   # the nearest agent process's name, once looked up


def nearest_agent():
    """The name of the nearest agent process above this one, or None; looked up once per process."""
    if not nearest:
        nearest.append(board_platform.nearest_ancestor(set(AGENTS))[0])
    return nearest[0]


def by_shell():
    """The agent whose session's shell this is: Bob's when its variable is set, else Codex's or Claude Code's, the
    nearest agent process deciding when the shell has both."""
    if agent_bob.in_session():
        return agent_bob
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
