"""Update now: the board updates River Board itself, at one press of the person in What's new.

Two kinds of copies can be updated so:

- the folder install.sh keeps (~/.river-board/app): its installer runs again, for the agents that run from that folder and for no
  other. It puts the new copy in place as a whole, brings the agents' files up to date and restarts this board's server
- Claude Code's plugin: Claude's own two commands run, then this board's server restarts from the new copy

A git clone is the person's: the page shows its commands and nothing here runs them.

The page names only the version it saw. What runs is put together here. The work is done by this file as a process of its own, since
it ends the server that started it. It leaves what the commands printed in update.log and how it went in update.json, both in the
board's folder, and the server that runs then reads them. The new copy takes the old one's place only when it is whole, so an
update that failed leaves the old one at work.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import agent
import board_doctor
import board_launcher
import board_platform
import board_stats
import board_updates

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parents[1]
STATE_FILE = "update.json"   # {state: running, done or failed, how, version, startedAt, pid, reason, sessions}
LOG_FILE = "update.log"
LOG_SHOWN = 8000             # characters of the log the page gets, its end
COMMAND_SECONDS = 1200       # the installer waits up to 10 minutes for a turn of an agent
TURN_SECONDS = 600
BEGIN_SECONDS = 60           # from the press until the process has written that it runs
APP, CLAUDE = "app", "claude"
INTERRUPTED = "It was interrupted. Press Update now to do it again."

starting = threading.Lock()  # one press at a time


class NotNow(Exception):
    """Why an update cannot start, in words for the page."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# How the last update went.

def board_dir(project):
    return Path(project) / ".claude" / "board"


def write_state(project, **fields):
    path = board_dir(project) / STATE_FILE
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    temporary.write_text(json.dumps(fields), encoding="utf-8")
    board_platform.replace(temporary, path)


def last_update(project):
    """What update.json holds, or None. One that says it runs while its process is gone was interrupted."""
    kept = board_updates.read_json(board_dir(project) / STATE_FILE)
    if not isinstance(kept, dict) or kept.get("state") not in ("running", "done", "failed"):
        return None
    if kept["state"] == "running":
        pid = kept.get("pid")
        began = board_doctor.parse_time(kept.get("startedAt") or "")
        age = (datetime.now(timezone.utc) - began).total_seconds() if began else float("inf")
        runs = board_platform.process_alive(pid) if isinstance(pid, int) else age < BEGIN_SECONDS
        if not runs or age > COMMAND_SECONDS + TURN_SECONDS:
            return dict(kept, state="failed", reason=INTERRUPTED)
    return kept


def log_end(project):
    try:
        return (board_dir(project) / LOG_FILE).read_text(encoding="utf-8", errors="replace")[-LOG_SHOWN:]
    except OSError:
        return ""


# What can be updated, and with what.

def app_folder():
    """The folder install.sh keeps, when this copy is in one, else None."""
    return PLUGIN_ROOT.parent.parent if board_updates.install_record(PLUGIN_ROOT).get("source") else None


def source():
    """Where the update comes from: where this copy was installed from, which can be a fork."""
    return os.environ.get("RIVER_BOARD_SOURCE") or board_updates.install_record(PLUGIN_ROOT).get("source") or board_updates.SOURCE


def agents_of_app(project):
    """(the agents to update, those left out): the ones whose hooks run from this copy, or the board's own when there are none.
    The installer stops at an agent whose command it does not find, so one that was removed from the machine is left out."""
    import board_init
    import board_install
    names = [name for name in agent.AGENTS if name != "claude" and board_install.copy_in_use(name, project) == PLUGIN_ROOT] or [agent.current().NAME]
    here = board_init.installed()
    return [name for name in names if name in here], [name for name in names if name not in here]


def app_command(project, names):
    asked = [word for name in names for word in ("--agent", name)]
    return [board_platform.git_sh(), str(PLUGIN_ROOT / "install.sh"), "--yes", "--no-open", "--by-board", "--folder", str(project), "--app", str(app_folder()), *asked]


def offer(project, install, published, clone, working):
    """What the page shows under What's new: {how, version, lines, commands, working, last, log}. `how` is "app" or "claude" for an
    update the board can run, "commands" for one the person types, "" for none. `install`, `published` and `clone` are as
    board_server finds them for the ping, `working` the agents the board runs a turn of now."""
    last = last_update(project)
    answer = {"how": "", "version": (published or {}).get("version"), "lines": [], "commands": [], "working": working,
              "last": last, "log": log_end(project) if last else ""}
    running = (clone or {}).get("version") or (install[1].get("version") if install else None)
    if not is_above(answer["version"], running):
        return answer
    if clone:
        if app_folder():
            names, gone = agents_of_app(project)
            if names:
                answer.update(how=APP, lines=app_lines(project, running, answer["version"], names, gone), commands=clone["commands"])
            else:
                answer.update(how="commands", lines=["The board cannot update itself: it does not find the command of " + display_names(gone) + ", the only one that uses this copy. Install it again, or start this board where its command is found."])
        return answer  # a clone of the person's: the dot has its commands
    adapter = agent.current()
    if install and hasattr(adapter, "update_commands"):
        commands = adapter.update_commands(*install)
        answer["commands"] = [" && ".join(" ".join(command) for command in commands)]
        answer["how"] = CLAUDE if adapter.cli_executable() else "commands"
        answer["lines"] = (["It runs Claude Code's own two commands, which install the newest version" + when_looked(answer["version"]) + ", and then restarts this board. Your cards and settings stay."] if answer["how"] == CLAUDE else
                           ["The board does not find the claude command, so run this once in a terminal. Then type /reload-plugins in your open sessions."])
    return answer


def when_looked(version):
    """The version on the page is the one of the daily check. A newer one can have come since, and then that one is installed."""
    return " (" + version + " when the board last looked)"


def display_names(names):
    import board_install
    return board_install.listed([agent.AGENTS[name].DISPLAY_NAME for name in names])


def app_lines(project, running, version, names, gone):
    import board_install
    files = [board_install.tilde(path) for name in names for path in board_install.places(name, project)]
    command = board_launcher.script_path()
    return ["It fetches the newest River Board" + when_looked(version) + " from " + source() + " and puts it in " + board_install.tilde(app_folder()) + ", in place of " + running + ".",
            "It brings the files of " + display_names(names) + " up to date: " + board_install.listed(files) + ".",
            *(["It leaves out " + display_names(gone) + ", whose command the board does not find."] if gone else []),
            *(["It writes the command " + board_launcher.NAME + " again: " + board_install.tilde(command) + "."] if command.exists() else []),
            "Then this board restarts and the page reloads. Your cards and settings stay."]


def is_above(one, other):
    """Whether version text `one` is above `other`. Text that is not a version never is."""
    if not all(isinstance(text, str) and board_updates.VERSION.fullmatch(text) for text in (one, other)):
        return False
    return [int(part) for part in one.split(".")] > [int(part) for part in other.split(".")]


def start(project, found, version):
    """Starts the update the page offered as `found` (see offer) and the person pressed for."""
    with starting:
        last = last_update(project)  # read here: `found` can be from before another press
        if last and last["state"] == "running":
            raise NotNow("an update runs already")
        if found["how"] not in (APP, CLAUDE) or version != found["version"]:
            raise NotNow("there is no such update any more: open What's new again")
        if found["working"]:
            raise NotNow(" and ".join(found["working"]) + " is at work, and the update would cut it off. Press again when the turn is over")
        folder = board_dir(project)
        for name in (STATE_FILE, LOG_FILE):
            board_doctor.ignore_in_git(folder, name)
        write_state(project, state="running", how=found["how"], version=version, startedAt=now())
        with open(folder / LOG_FILE, "w", encoding="utf-8") as log:
            board_platform.spawn_detached([sys.executable, str(Path(__file__).resolve()), "--project", str(project), "--how", found["how"], "--version", version,
                                           "--agent", agent.current().NAME], log)


# The process that does it.

class Failed(Exception):
    """Why the update did not go through, in words for the page."""


def run(command, project, environment=None):
    """Runs one command with its output in the log, which this process has as its own output. Its last line says why it failed."""
    before = (board_dir(project) / LOG_FILE).stat().st_size
    try:
        code = subprocess.run(command, cwd=project, env=environment, stdin=subprocess.DEVNULL, timeout=COMMAND_SECONDS).returncode
    except subprocess.TimeoutExpired:
        raise Failed("it did not end within " + str(COMMAND_SECONDS // 60) + " minutes")
    except OSError as error:
        raise Failed(str(error))
    if code:
        with open(board_dir(project) / LOG_FILE, encoding="utf-8", errors="replace") as log:
            log.seek(before)
            said = [line.strip() for line in log.read().splitlines() if line.strip()]
        raise Failed(said[-1] if said else "it ended with code " + str(code))


def start_board(project, plugin):
    """The board's server on that copy, as `board.py start` does it, with no page opened."""
    run([sys.executable, str(plugin / "skills" / "board" / "board.py"), "--project", str(project), "start"], project, dict(os.environ, RIVER_BOARD_NO_BROWSER="1"))


def update_app(project, version):
    command = app_command(project, agents_of_app(project)[0])
    folder = tempfile.mkdtemp(prefix="river-board-update-")
    try:
        if board_platform.windows():  # it moves no folder in which a file is open, and sh has the script open to the end
            command[1] = shutil.copy(command[1], folder)
        run(command, project, dict(os.environ, RIVER_BOARD_SOURCE=source()))
    finally:
        board_platform.remove_tree(folder, ignore_errors=True)
    return manifest_version(PLUGIN_ROOT)


def update_claude(project, version):
    adapter = agent.current()
    market, entry = highest(adapter, project)
    environment = adapter.update_environment(os.environ)
    for command in adapter.update_commands(market, entry):
        print("$ " + " ".join(command), flush=True)
        run([adapter.cli_executable(), *command[1:]], project, environment)
    _, entry = highest(adapter, project)
    if not is_above(entry["version"], manifest_version(PLUGIN_ROOT)) and entry["version"] != version:
        raise Failed("Claude Code has " + str(entry["version"]) + " installed, not " + version)
    wait_for_turns(project)
    start_board(project, Path(entry["installPath"]))
    return entry["version"]


def highest(adapter, project):
    import board_server
    found = board_server.highest_install(project)
    if not found or not isinstance(found[1].get("installPath"), str):
        raise Failed(adapter.DISPLAY_NAME + " does not list River Board any more")
    return found


def manifest_version(plugin):
    manifest = board_updates.read_json(Path(plugin) / ".claude-plugin" / "plugin.json")
    return str(manifest.get("version") or "") if isinstance(manifest, dict) else ""


def wait_for_turns(project):
    """A turn that began after the press ends first: the restart would cut it off."""
    import board
    end = time.monotonic() + TURN_SECONDS
    while (board.ping(board.read_server_file(project) or {"port": 0, "token": ""}) or {}).get("working"):
        if time.monotonic() > end:
            raise Failed("it is installed, but an agent of this board is still at work. The board moves to it at the next start")
        time.sleep(1)


def keep_running(project):
    """The board answers after an update that failed too: with the copy that is in place, when its server is gone."""
    import board
    server = board.read_server_file(project)
    if not (server and board.ping(server)):
        try:
            start_board(project, PLUGIN_ROOT)
        except Failed as failure:
            print("The board did not start again: " + str(failure), flush=True)


def main():
    parser = argparse.ArgumentParser(description="What Update now starts. The board's server gives the arguments.")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--how", required=True, choices=(APP, CLAUDE))
    parser.add_argument("--version", required=True)
    parser.add_argument("--agent", required=True, choices=sorted(agent.AGENTS))
    args = parser.parse_args()
    import board, board_hooks, board_server  # noqa: F401, E401  before the folder they come from is replaced
    os.environ[agent.VARIABLE] = args.agent
    os.environ.pop(board_hooks.DRIVEN_VARIABLE, None)  # a server can have been started from a turn it runs
    fields = {"how": args.how, "version": args.version, "startedAt": now(), "pid": os.getpid()}
    write_state(args.project, state="running", **fields)
    try:
        version = (update_app if args.how == APP else update_claude)(args.project, args.version)
    except Exception as error:
        if not isinstance(error, Failed):
            print(repr(error), flush=True)
        keep_running(args.project)
        write_state(args.project, state="failed", reason=str(error) or repr(error), **fields)
        board_stats.count(board_dir(args.project), "rb.health.upgrades", event="update_failed")
        return 1
    write_state(args.project, state="done", **dict(fields, version=version), sessions=args.how == CLAUDE)
    board_stats.count(board_dir(args.project), "rb.health.upgrades", event="update_done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
