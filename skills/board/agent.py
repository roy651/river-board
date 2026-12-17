"""Picks the agent adapter: the module that knows how the coding agent running the board's sessions works (its
environment variables, files, hook payloads and command line). The rest of the board asks the adapter and never reads
those itself.

$RIVER_BOARD_AGENT names the agent, in any case; left out, it is "claude", the only one there is so far
(agent_claude.py). A name river-board does not know gets one warning on stderr per process, and the Claude Code adapter.
"""

import os
import sys

import agent_claude

AGENTS = {"claude": agent_claude}
VARIABLE = "RIVER_BOARD_AGENT"
warned = False


def current():
    global warned
    name = (os.environ.get(VARIABLE) or "claude").lower()
    if name in AGENTS:
        return AGENTS[name]
    if not warned:
        warned = True
        print("river-board: " + VARIABLE + " is " + repr(name) + ", which river-board does not know (it knows "
              + ", ".join(sorted(AGENTS)) + "). Using claude.", file=sys.stderr)
    return agent_claude
