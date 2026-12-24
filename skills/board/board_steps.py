"""First steps: what the person does once so that an agent works with this board, shown on a new board in place of the empty page.

The page gets the steps with every `listening` event and ticks each by itself once the board noticed it (board.html,
"First steps"). `tick` says what counts:

- "hook": a hook of that agent reached the board, so it runs in the folder and its hooks are trusted
- "waiter": a session of that agent listened on the board
- "card": a card was written on that agent's session, or it wrote a line on one
- "": nothing: a hint beside the steps

The page shows them for the home session's agent on a board without a card, and for an agent that is added later: the installer
notes that one in meta/steps (note_added), `{added: {agent: ISO time}, closed: {agent: ISO time}}`. `closed` is the page's: the
person put the panel away.
"""

import shlex

import agent
import board_platform

DOCUMENT = "steps"  # in `meta`


def in_folder(project, command):
    """The command as the person types it in any terminal, started in the board's folder."""
    if board_platform.windows():
        return 'cd /d "' + str(project) + '" && ' + command
    return "cd " + shlex.quote(str(project)) + " && " + command


def step(text, tick, command="", note=""):
    return {"text": text, "tick": tick, "command": command, "note": note}


def claude_steps(project):
    return [step("Start Claude Code in this folder, in a terminal.", "hook", in_folder(project, "claude"), "In a session that is open already, type /reload-plugins first."),
            step("Connect the session: press Connect when the board shows it, or type this in it.", "waiter", "/board open")]


def codex_steps(project):
    return [step("Start Codex in this folder, in a terminal.", "hook", in_folder(project, "codex -c sandbox_workspace_write.network_access=true"),
                 "Codex's sandbox blocks the board's address on this machine. With this option it does not, and that opens the whole network to the commands of this session."),
            step("Codex asks whether you trust the folder: press Enter.", "hook"),
            step("Codex asks about three new hooks, which are River Board's: press 2, Trust all and continue.", "hook",
                 note="They tell the board that Codex is at work, and hand Codex what you wrote on the board. They run outside Codex's sandbox. If Codex does not ask, type /hooks."),
            step("Type this in Codex.", "card", "$river-board open",
                 "The steps above get their ticks when you send it, and this one when Codex writes on the board.")]


def driven_steps(adapter, at_home):
    """An agent whose turns the board runs: a card starts it, so there is no terminal in the way unless it is signed out."""
    name = adapter.SHORT_NAME
    where = "in the form below" if at_home else "on the tab " + adapter.SESSION_NAME
    return [step("Write your first card " + where + ". " + name + " starts as soon as you send it.", "card"),
            step("Signed out of " + name + ", or not sure? Run this in a terminal first, and sign in when it asks.", "", adapter.DRIVE_SIGN_IN)]


def started_by_hand(adapter, project):
    """An agent the board could run, on another session's board: it has no tab there until it was started in the folder once."""
    return [step("Start " + adapter.SHORT_NAME + " in this folder, in a terminal, and trust the folder when it asks.", "hook", in_folder(project, getattr(adapter, "PROCESS_NAME", adapter.NAME))),
            step("Type this in " + adapter.SHORT_NAME + ".", "card", adapter.BOARD_COMMAND)]


def steps_of(adapter, project, at_home):
    if adapter.NAME == "claude":
        return claude_steps(project)
    if adapter.NAME == "codex":
        return codex_steps(project)
    has_tab = at_home or hasattr(adapter, "hooks_missing")  # hooks in the project give it a tab (board_tabs.py)
    return driven_steps(adapter, at_home) if has_tab else started_by_hand(adapter, project)


def home_agent(store):
    """The agent the board is made for: the one of the conversation behind the home session, else the one the session is named
    after, as the installer names it, else the one this server was started for."""
    home = store.home_session()
    known = store.driver.newest_record(home)[1].get("agent") if store.driver else None
    if known in agent.AGENTS:
        return agent.AGENTS[known]
    return next((adapter for adapter in agent.AGENTS.values() if home and home == getattr(adapter, "SESSION_NAME", adapter.NAME)), agent.current())


def for_page(store, project):
    """{home: the agent the board is for, agents: {name: {name, session, steps}}}, for every agent the board knows."""
    home = home_agent(store)
    return {"home": home.NAME,
            "agents": {name: {"name": adapter.DISPLAY_NAME, "session": getattr(adapter, "SESSION_NAME", ""), "steps": steps_of(adapter, project, adapter is home)}
                       for name, adapter in agent.AGENTS.items()}}
