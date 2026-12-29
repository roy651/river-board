"""What install.sh starts: installs River Board for the agents on this machine, updates it, takes it out again, and opens
the board of a project folder.

install.sh fetches a copy into a temporary folder and runs this file from there. It says what it found and what it will
write, asks once on the terminal, and then:

- puts the copy in plugins/river-board of ~/.river-board/app (--app names another place), as a whole folder renamed into place, with a record
  of its source, commit and files (board_updates.INSTALL_RECORD). A folder there that this file did not make, or one with
  changes of its own, is left as it is, and nothing is done.
- connects Codex and IBM Bob from there with `board.py init` (see board_init.py). Hooks that run another copy of
  river-board now are named in the plan and move to this one.
- lets Claude Code install its own plugin, with its own command. With Claude Code alone there is no ~/.river-board/app.
- makes the command `river-board`, which opens the start page with every board of the machine, and, when the person says yes to
  a second question at the first install or gives --icon, an icon for it (board_launcher.py).
- opens the board of the folder. One without a board gets one, titled after the folder, its home session the agent's.
  The home folder and / get none.
- with --join, lets that board join the team of an invite link (board_join.py).

--uninstall undoes the connections that run this copy, stops the boards' servers that run from it and removes it. A board
is a folder in its project (.claude/board), and nothing here removes one.

The board runs IBM Bob, Antigravity and Codex, and each turn costs coins or quota: the plan says so before the question (the adapter's
DRIVE_ABOUT). On Antigravity Google may read what is written there: the line above the question says that (DRIVE_WARNING). Its part
is in the project (board_init_antigravity.py), so it is added for the folder's board only.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import agent
import board
import board_doctor
import board_driver
import board_git
import board_hooks
import board_init
import board_init_antigravity
import board_join
import board_launcher
import board_platform
import board_skills
import board_steps
import board_trust
import board_updates

HERE = Path(__file__).resolve().parent
COPY = HERE.parents[1]                                  # the repository this file is in
PLUGIN = Path("plugins/river-board")                     # its place in the app folder: the hooks of versions before 0.50.0 name it
SKILL = PLUGIN / HERE.relative_to(COPY)
RECORD = board_updates.INSTALL_RECORD
NOT_OURS = ("__pycache__", ".DS_Store", RECORD, ".git")  # what may be in the folder without being a change of the person's
CONNECTS = {"bob": "a plugin for IBM Bob", "codex": "hooks and a skill for Codex", "antigravity": "a plugin for Antigravity"}   # what board.py init writes
PLUGIN_SECONDS = 300
TURN_SECONDS = 600                                      # how long an update waits for a turn of an agent the board runs
BUILDING, OLD = ".river-board-new-", ".river-board-old-"   # beside the app folder, with the number of the process
AGAIN = "Then run the line again."
LATER = "Nothing was changed. Run the line again when you like."
NO_DESKTOP = "It makes no icon: there is no desktop here."


class Stop(Exception):
    """What went wrong, and in its last sentence what the person can do."""


def tilde(path):
    """The path as the person writes it, with ~ for the home folder."""
    try:
        return "~/" + Path(path).relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return str(path)


def in_project(adapter):
    """Whether the agent's hooks are in the project, not in the person's home folder."""
    return hasattr(adapter, "hooks_missing")


def places(name, project):
    """What `board.py init` writes for the agent."""
    return [agent.AGENTS[name].plugin_folder(project)] if name == "antigravity" else board_init.places(name)


def copy_in_use(name, project):
    """The folder of the river-board copy whose hooks the agent runs now, or None."""
    if name != "antigravity":
        return board_init.copy_in_use(name)
    script = agent.AGENTS[name].hooks_script_in(agent.AGENTS[name].plugin_folder(project)) if project else None
    return script.parents[2] if script else None


def listed(names):
    return " and ".join(part for part in (", ".join(names[:-1]), names[-1]) if part)


def ask(question):
    """The person's answer. The terminal is asked, since the script itself comes on the standard input. None without one."""
    if board_platform.windows():
        return ask_on_windows(question) if TERMINAL_GIVEN else None
    import termios
    try:
        with open("/dev/tty", "r+b", buffering=0) as terminal:
            termios.tcflush(terminal, termios.TCIFLUSH)  # what was typed before the question is no answer to it
            terminal.write((question + " ").encode("utf-8"))
            answer = terminal.readline().decode("utf-8", errors="replace")
    except OSError:
        return None
    except KeyboardInterrupt:
        answer = ""
    return answer_in(answer)


TERMINAL_GIVEN = []   # on Windows, once install.sh gave the terminal as the standard input (--terminal)


def ask_on_windows(question):
    """The same on Windows, where Python can open no /dev/tty and no console in Git Bash's own window."""
    print(question + " ", end="", flush=True)
    try:
        return answer_in(sys.stdin.readline())
    except KeyboardInterrupt:
        return answer_in("")


def answer_in(line):
    if not line:  # Ctrl-C or Ctrl-D, where Enter gives a line end
        print("")
        raise Stop(LATER)
    return line.strip().lower()


# The agents.

class Found:
    """An agent on this machine, with its version: Bob's from its files, so that nothing starts it, and what the command of another one prints."""

    def __init__(self, name):
        self.name, self.adapter = name, agent.AGENTS[name]
        read = getattr(self.adapter, "version_in_files", board_doctor.agent_version)
        text = re.search(r"\d+(\.\d+)+", read(self.adapter.cli_executable()))
        self.version = text.group(0) if text else ""
        numbers = tuple(int(part) for part in self.version.split(".") if part)
        self.too_old = bool(numbers) and numbers < getattr(self.adapter, "MIN_VERSION", ())
        self.cannot_run = self.adapter.drive_problem() if self.adapter.DRIVE_COMMAND and not self.too_old else ""
        self.doubt = self.adapter.version_doubt() if hasattr(self.adapter, "version_doubt") else ""
        self.shown = self.adapter.DISPLAY_NAME + (" " + self.version if self.version else " (its version is not known)" if self.doubt else "")

    def update_words(self):
        oldest = ".".join(str(part) for part in self.adapter.MIN_VERSION)
        return self.shown + " is older than " + oldest + ", which River Board needs. " + getattr(self.adapter, "UPDATE_HOW", "Update it in a terminal: " + self.adapter.DRIVE_UPDATE + ".")


def find_agents(asked):
    """(the agents to connect, those too old for it), or a Stop that says what to install. `asked` are those named with --agent."""
    names = board_init.installed()
    for wanted in asked:
        if wanted not in names:
            raise Stop(agent.AGENTS[wanted].DISPLAY_NAME + " is not on this machine: there is no " + getattr(agent.AGENTS[wanted], "PROCESS_NAME", wanted) + " command. "
                       + agent.AGENTS[wanted].INSTALL_HINT.replace("run init again", "run the line again"))
    if not names:
        raise Stop("No coding agent is on this machine: there is no bob, codex or claude command. "
                   + agent.AGENTS["bob"].INSTALL_HINT.replace("run init again", "run the line again"))
    found = [Found(name) for name in names if not asked or name in asked]
    # First the ones a card can start with no terminal. Codex came to those last, so the first choice of a machine stays what it was.
    found.sort(key=lambda one: (one.adapter.DRIVE_COMMAND is None, one.name == "codex"))
    usable, old = [one for one in found if not one.too_old], [one for one in found if one.too_old]
    if not usable:
        raise Stop(" ".join(one.update_words() for one in old) + " " + AGAIN)
    return usable, old


# The folder River Board's files are kept in.

def git(folder, *arguments):
    """What a git command prints in the folder, or None when git is missing or says no."""
    try:
        done = subprocess.run(["git", "--no-optional-locks", "-C", str(folder), *arguments], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def repository_in(app):
    """The folder of the app folder that is the git clone: the plugin's, or the app folder itself as versions before 0.50.0 made it."""
    return app / PLUGIN if (app / PLUGIN / ".git").exists() else app


def commit_of(folder, archive=None):
    """The commit of a copy: git's, the one in its record, or the one GitHub writes into an archive's header."""
    if (folder / ".git").exists():
        return (git(folder, "rev-parse", "HEAD") or "").strip()
    kept = board_updates.read_json(folder / RECORD)
    if isinstance(kept, dict):
        return str(kept.get("commit") or "")
    try:
        with tarfile.open(archive) as packed:
            return packed.pax_headers.get("comment", "")
    except (OSError, TypeError, tarfile.TarError):
        return ""


def version_in(plugin):
    manifest = board_updates.read_json(plugin / ".claude-plugin" / "plugin.json")
    return str(manifest.get("version") or "") if isinstance(manifest, dict) else ""


def named(plugin, commit):
    return version_in(plugin) + (" (commit " + commit[:7] + ")" if commit else "")


def files_in(folder):
    """{path: its content's hash} of every file River Board or the person put there."""
    found = {}
    for path in sorted(folder.rglob("*")):
        inside = path.relative_to(folder)
        if path.is_file() and not any(part in NOT_OURS for part in inside.parts):
            found[inside.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def own_changes(app, record):
    """What the person changed in the folder: files, and with git also commits and stashes that are nowhere else. A copy the
    person pulled with git is no change."""
    clone = repository_in(app)
    state = git(clone, "status", "--porcelain", "--ignored", "--untracked-files=all") if (clone / ".git").exists() else None
    if state is None:
        kept, now = record.get("files") or {}, files_in(app)
        return sorted(name for name in {**kept, **now} if kept.get(name) != now.get(name))
    inside = "" if clone == app else PLUGIN.as_posix() + "/"
    names = [inside + line[3:].strip('"') for line in state.splitlines()] + [name for name in files_in(app) if not name.startswith(inside)]
    changed = [name for name in names if not any(part in NOT_OURS for part in name.split("/"))]
    return changed + (["commits or a stash of your own"] if git(clone, "rev-list", "-n", "1", "--all", "HEAD", "--not", "--remotes") else [])


def app_folder(args):
    return Path(args.app or Path.home() / ".river-board" / "app").expanduser().resolve()


def app_record(app):
    """The record of the folder, None when nothing is there, or a Stop when it is not one this file made."""
    if not app.exists() or (app.is_dir() and not any(app.iterdir())):
        return None
    record = board_updates.read_json(app / RECORD)
    if not isinstance(record, dict):
        raise Stop(tilde(app) + " is there already and this installer did not make it. Move it away, or name another place with --app. " + AGAIN)
    return record


def refuse_changed(app, record):
    changed = own_changes(app, record)
    if changed:
        raise Stop(tilde(app) + " has changes of your own (" + ", ".join(changed[:3]) + (", ..." if len(changed) > 3 else "")
                   + "), so nothing was changed. Move the folder away to keep them. " + AGAIN)


def put_app(app, commit):
    """Copies the fetched folder beside the place and renames it in, so that the place always holds a whole copy."""
    building, old = (app.with_name(name + str(os.getpid())) for name in (BUILDING, OLD))
    app.parent.mkdir(parents=True, exist_ok=True)
    clear_leftovers(app)
    try:
        try:
            shutil.copytree(COPY, building / PLUGIN, symlinks=True)
        except shutil.Error as error:  # it lists every file; the first reason stands for all
            raise OSError(error.args[0][0][2])
        record = {"source": os.environ.get("RIVER_BOARD_SOURCE") or board_updates.SOURCE, "commit": commit, "files": files_in(building)}
        (building / RECORD).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        if app.exists():
            board_platform.patiently(app.rename, old)
        try:
            board_platform.patiently(building.rename, app)
        except BaseException:  # Ctrl-C too: without this the place would stay empty
            if old.exists():
                board_platform.patiently(old.rename, app)
            raise
    finally:
        board_platform.remove_tree(building, ignore_errors=True)
        board_platform.remove_tree(old, ignore_errors=True)


def leftovers(app):
    """What an install or an uninstall that was stopped left beside the place."""
    found = [(left, left.name[len(name):]) for name in (BUILDING, OLD) for left in app.parent.glob(name + "*")]
    return [left for left, number in found if number.isdigit() and not board_platform.process_alive(int(number))]


def clear_leftovers(app):
    for left in leftovers(app):
        board_platform.remove_tree(left, ignore_errors=True)


# The project folder and its board.

class Place:
    """The folder the line was run in: `project` is the folder of the board to open, None for no board, and `why_not` says
    why. `new` is true when the board is to be made."""

    def __init__(self, folder, app):
        self.project, self.new, self.why_not = board.find_project(folder), False, ""
        if self.project:
            mode = board.pointer(self.project).get("mode")
            if mode not in ("local", "joined"):
                self.project, self.why_not = None, "The board of " + tilde(self.project) + " is not on this machine."
        elif folder in (Path.home().resolve(), Path(folder.anchor)):
            self.why_not = "This is " + ("your home folder" if folder == Path.home().resolve() else str(folder)) + ", not a project's."
        elif app == folder or app in folder.parents:
            self.why_not = "This is River Board's own folder, not a project's."
        else:
            self.project, self.new = folder, True
            kept = (folder / ".claude" / "board").parent
            if not os.access(kept if kept.exists() else folder, os.W_OK | os.X_OK) or (kept.exists() and not kept.is_dir()):
                raise Stop("A board cannot be made in " + tilde(folder) + ", since you may not write there. Nothing was changed. Run the line in another folder.")

    def title(self):
        return (not self.new and board.pointer(self.project).get("title")) or self.project.name

    def home(self):
        """The agent an existing board belongs to, by its home session's name or as the only agent here, else None."""
        session, names = board.pointer(self.project).get("session"), board_init.installed()
        return next((adapter for adapter in agent.AGENTS.values() if home_name(adapter) == session), agent.AGENTS[names[0]] if len(names) == 1 else None)


def home_name(adapter):
    return getattr(adapter, "SESSION_NAME", None) or adapter.NAME


def choose_home(usable):
    """The agent a new board belongs to: the only one, or the person's choice."""
    if len(usable) == 1:
        return usable[0].adapter
    question = "Which agent is this folder's board for? " + ", ".join(str(n) + " " + one.adapter.DISPLAY_NAME for n, one in enumerate(usable, 1)) + " [1]"
    while True:
        answer = ask(question)
        if answer is None:
            raise Stop("There is more than one agent here. Say which one this folder's board is for, with --agent " + " or --agent ".join(one.name for one in usable) + ".")
        chosen = [one for n, one in enumerate(usable, 1) if answer in (str(n), one.name) or (not answer and n == 1)]
        if chosen:
            return chosen[0].adapter


def run_board(plugin, project, *arguments, adapter=None, quiet=False):
    """Runs a command of that copy's board.py for the project. `adapter` is the agent the board's server is started for."""
    environment = dict(os.environ)
    if adapter:
        environment[agent.VARIABLE] = adapter.NAME
    if quiet:
        environment["RIVER_BOARD_NO_BROWSER"] = "1"
    return subprocess.run([sys.executable, str(plugin / "skills" / "board" / "board.py"), "--project", str(project), *arguments],
                          stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", env=environment)


def make_board(plugin, project, title, adapter):
    """What `/board open` writes for a new board: its pointer, and its first document."""
    pointer = project / ".claude" / "board.json"
    pointer.parent.mkdir(exist_ok=True)
    beside = pointer.with_name("board.json." + str(os.getpid()))
    beside.write_text(json.dumps({"mode": "local", "title": title, "session": home_name(adapter)}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    board_platform.replace(beside, pointer)
    if run_board(plugin, project, "get", "meta", "board", adapter=adapter).returncode:  # data of an earlier board stays
        run_board(plugin, project, "set", "meta", "board", "--data", json.dumps({"title": title, "lastNo": 0}), adapter=adapter)


def open_board(plugin, place, adapter, quiet):
    """Makes the board when it is new, starts its server and opens the page. Gives (address, whether a page is open)."""
    if place.new:
        make_board(plugin, place.project, place.project.name, adapter)
    done = run_board(plugin, place.project, "start", adapter=adapter, quiet=quiet)
    if done.returncode:
        raise Stop("River Board is installed, but the board did not open: " + (done.stderr.strip().splitlines() or ["no reason given"])[-1] + " " + AGAIN)
    address, _, state = done.stdout.strip().partition(" ")
    return address, "not opened" not in state


# A turn of an agent the board runs.

def answering_server(project):
    """(server, what it answers) of the board's running server, or (None, None)."""
    server = board.read_server_file(project)
    usable = isinstance(server, dict) and isinstance(server.get("port"), int) and server.get("token")
    answer = board.ping(server) if usable else None
    return (server, answer) if answer else (None, None)


def at_work(project):
    """Whether the board runs a turn of an agent now. A server older than 0.46.0 does not say so: there the turns it keeps for
    a restart tell (board_driver.STATE_FILE)."""
    answer = answering_server(project)[1]
    if answer is None or "working" in answer:
        return bool(answer and answer["working"])
    kept = board_updates.read_json(board.board_dir(project) / board_driver.STATE_FILE)
    return isinstance(kept, dict) and bool(kept.get("turns"))


def let_turns_end(projects, asks):
    """Ending a board's server ends the turn it runs, and the next one hands the same words to the agent again. So an update
    or an uninstall waits for it, when the person wants that."""
    busy = [project for project in projects if at_work(project)]
    if not busy:
        return
    names = listed(['"' + str(board.pointer(project).get("title") or project.name) + '"' for project in busy])
    print("The agent of the board " + names + " is at work now, and this would cut it off.")
    if asks and ask("Wait until it is done? [Y/n]") not in ("", "y", "yes"):
        raise Stop(LATER)
    print("Waiting until it is done. If it asks you something on the board, answer there...")
    end = time.monotonic() + TURN_SECONDS
    while any(at_work(project) for project in busy):
        if time.monotonic() > end:
            raise Stop("The agent is still at work, so nothing was changed. Run the line again when it is done.")
        time.sleep(1)


# Installing.

class Plan:
    """What an install would do on this machine and in this folder. Making one changes nothing."""

    def __init__(self, args):
        self.args = args
        self.app = app_folder(args)
        folder = Path(args.folder or ".").expanduser().resolve()
        if not folder.is_dir():
            raise Stop("There is no folder " + str(folder) + ". Name the project's folder with --folder, or run the line in it.")
        self.usable, self.old = find_agents(args.agent)
        self.folder, self.place = folder, Place(folder, self.app)
        if args.join and not self.place.project:
            raise Stop("Nothing was changed. " + self.place.why_not + " A board joins the team, and a board belongs to a project: go to its folder (cd), then run the line there.")
        self.join = board_join.Join(args.join, self.place.project) if args.join else None
        self.hooked = [one for one in self.usable if one.name != "claude"]
        self.claude = next((one for one in self.usable if one.name == "claude" and not one.adapter.installs(folder)), None)

        self.commit = commit_of(COPY, args.archive)
        if args.commit and not (len(args.commit) >= 7 and self.commit.startswith(args.commit.lower())):
            raise Stop("What comes now is " + (named(COPY, self.commit) or "unknown") + ", not commit " + args.commit
                       + ". Nothing was changed. Look at it again with --dry-run, then go on with the commit that shows.")
        self.record = app_record(self.app) if self.hooked else None
        self.kept = self.record is not None and (COPY == self.app / PLUGIN or bool(self.commit) and commit_of(repository_in(self.app)) == self.commit)
        if self.record and not self.kept:
            refuse_changed(self.app, self.record)
        self.plugin = self.app / SKILL.parents[1]
        script = self.app / SKILL / "board_hooks.py"
        # What is in the project goes in the board's folder, where the board starts the agent, and nowhere without a board.
        self.connect = [one for one in self.hooked if not (self.kept and one.adapter.hooks_check(self.folder_for(one), script)[0]) and (self.place.project or not in_project(one.adapter))]
        for one in self.connect:
            problem = (board_init_antigravity.plan(self.folder_for(one))[3] if one.name == "antigravity" else board_init.bob_plan()[3] if one.name == "bob" else board_init.codex_plan()[5])
            if problem:
                raise Stop(one.adapter.DISPLAY_NAME + ": " + problem.replace("run init again", "run the line again"))
        self.commands = board_launcher.script_path().exists()  # there before: its text is written again, without a question
        self.new_command = not self.commands and not args.by_board  # Update now shows what it does, and a new command is not in that
        self.writes = bool(self.connect or self.claude or (self.hooked and not self.kept) or self.place.new or (self.join and not self.join.why_not) or self.new_command or args.icon)
        # The agents that come to a board that is there: its page shows their first steps. One the board's own update brings up to date is no new one.
        self.added = [] if self.place.new or not self.place.project or args.by_board else [
            one.name for one in self.usable if one.name in args.agent or one is self.claude or one in self.connect and not copy_in_use(one.name, self.folder_for(one))]

    def folder_for(self, one):
        return self.place.project or self.folder if in_project(one.adapter) else self.folder

    def lines(self, home):
        """What the person reads before the question: at most six lines, one on what a turn of an agent the board runs costs, and
        its warning, which comes last."""
        lines = ["River Board " + named(COPY, self.commit) + ": a page on this machine with a card for each piece of work you give your agent.",
                 "Found: " + listed([one.shown for one in self.usable] + ["Python " + platform.python_version()]) + "."
                 + "".join(" " + one.update_words() for one in self.old) + "".join(" " + one.cannot_run + "." for one in self.usable if one.cannot_run) + "".join(" " + one.doubt for one in self.usable if one.doubt)]
        files = ([] if self.kept else ["its files to " + tilde(self.app) + (" (now " + named(self.plugin, commit_of(repository_in(self.app))) + ")" if self.record else "")])
        files += [CONNECTS[one.name] + " to " + listed([tilde(path) for path in places(one.name, self.folder_for(one))]) for one in self.connect]
        if self.hooked and files:
            lines.append("It writes " + listed(files) + ".")
        elsewhere = [(one, copy_in_use(one.name, self.folder_for(one))) for one in self.connect]
        moved = [one.adapter.DISPLAY_NAME + " runs River Board" + (" " + version_in(copy) if version_in(copy) else "") + " from " + tilde(copy) + " now, and moves to the new files. The old ones stay."
                 for one, copy in elsewhere if copy and copy != self.plugin]
        if moved:
            lines.append(" ".join(moved))
        if self.claude:
            lines.append("For Claude Code it runs Claude's own command: " + self.claude.adapter.INSTALL_COMMAND)
        if self.new_command:
            lines.append(board_launcher.plan_line())
        if self.args.icon:
            lines.append("It makes an icon for that page, " + tilde(board_launcher.icon_place()) + "." if board_launcher.icon_place() else NO_DESKTOP)
        lines.append(self.board_line(home))
        lines += [self.join.line()] if self.join else []
        lines += [one.adapter.DRIVE_ABOUT for one in self.usable if one.adapter.DRIVE_COMMAND and not one.cannot_run]
        lines += [one.adapter.DRIVE_WARNING for one in self.usable if one.adapter.DRIVE_COMMAND and one.adapter.DRIVE_WARNING]
        return lines

    def board_line(self, home):
        if not self.place.project:
            return self.place.why_not + " No board is opened."
        title = '"' + self.place.title() + '"'
        opens = " and starts it" if self.args.no_open else " and opens it in your browser"
        if not self.place.new:
            where = "this folder" if self.place.project == self.folder else tilde(self.place.project) + ", which holds this folder,"
            return "The board " + title + " of " + where + " is there already." + (" It starts it." if self.args.no_open else " It opens in your browser.")
        return "It makes a board for this folder, " + title + ", " + ("for " + home.DISPLAY_NAME + ", " if home and len(self.usable) > 1 else "") + "in .claude/board.json and .claude/board" + self.git_words() + ", notes it in " + tilde(self.boards_list(home)) + ", keeps what you allow its agents in " + tilde(board_trust.place()) + "," + opens + "."

    def boards_list(self, adapter):
        """Where the board's server notes the board: this machine's list of boards."""
        return board.registry_dir() if os.environ.get("RIVER_BOARD_HOME") else agent.shared_folder(adapter) / "boards"

    def git_words(self):
        return " (kept out of git by a line in .git/info/exclude)" if board_git.in_repository(self.folder) else ""


def install(args):
    plan = Plan(args)
    place = plan.place
    if place.new:
        home = None if args.dry_run and len(plan.usable) > 1 else choose_home(plan.usable)
    else:
        home = place.home() if place.project else None
    print("\n".join(plan.lines(home)))
    if args.dry_run:
        print("Nothing was changed: this was a dry run.")
        return 0
    if plan.writes and not args.yes:
        answer = ask("Go on? [Y/n]")
        if answer is None:
            raise Stop("Nothing was changed: there is no terminal here to ask you. To go on without the question, add --yes to the options of the line.")
        if answer not in ("", "y", "yes"):
            raise Stop(LATER)
    icon = wants_icon(plan)

    running = board.board_folder(place.project)[0] if place.project and not place.new else None
    if running and board.older_than_plugin(answering_server(running)[1] or {"version": None}):
        let_turns_end([running], asks=not args.yes)
    if plan.hooked and not plan.kept:
        put_app(plan.app, plan.commit)
    for one in plan.connect:
        run_board(plan.plugin, plan.folder_for(one), "init", "--agent", one.name, "--yes")
        ok, detail, fix = one.adapter.hooks_check(plan.folder_for(one), plan.app / SKILL / "board_hooks.py")
        if not ok:
            raise Stop(one.adapter.DISPLAY_NAME + " is not connected: " + detail + ". " + fix)
    if plan.claude:
        install_claude(plan.claude.adapter, plan.folder)
    plugin = plan.plugin if plan.hooked else claude_copy(agent.AGENTS["claude"], plan.folder)
    if plan.commands or plan.new_command:
        board_launcher.make_command(plan.plugin)
    no_icon = board_launcher.make_icon(board_launcher.icon_place(), plugin / "skills" / "board" / "icon-512.png") if icon else ""
    print("")
    if place.project:
        show_board(plan, plugin, home)
        note_added(plugin, place.project, [name for name in plan.added if not home or name != home.NAME])
    else:
        print(place.why_not + " To open a board, go to a project's folder (cd) and run the same line there: the arrow up brings it back.")
    if plan.commands or plan.new_command:
        print((no_icon + " " if no_icon else "") + board_launcher.how_to_start() + (" Or open its icon, " + tilde(board_launcher.icon_place()) + "." if icon and not no_icon else ""))
    print("River Board " + named(plugin, plan.commit if plan.hooked else "") + " is installed" + (" in " + tilde(plan.app) if plan.hooked else "") + ".")
    if plan.join and not plan.join.why_not:
        joined, said = plan.join.go()
        if not joined:
            raise Stop(said)
        print(said)
    return 0


def note_added(plugin, project, names):
    """Notes in meta/steps which agents came to the board, so that its page shows what to do first (board_steps.py)."""
    if names:
        added = json.dumps({"added": {name: board.iso(board.utc_now()) for name in names}})
        if run_board(plugin, project, "update", "meta", board_steps.DOCUMENT, "--data", added).returncode:  # there is none yet
            run_board(plugin, project, "set", "meta", board_steps.DOCUMENT, "--data", added)


def wants_icon(plan):
    """Whether to make the icon. The person is asked once, when the command is new. --yes makes none: --icon does."""
    place = board_launcher.icon_place()
    if plan.args.icon or plan.args.yes or not plan.new_command or not place:
        return bool(plan.args.icon and place)
    return ask("Make an icon for the page with all your boards too, " + tilde(place) + "? [Y/n]") in ("", "y", "yes")


def install_claude(adapter, folder):
    """Claude Code's own install, with the command the person would type."""
    try:
        done = subprocess.run(shlex.split(adapter.INSTALL_COMMAND), cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=PLUGIN_SECONDS)
        said = (done.stderr.strip() or done.stdout.strip()).splitlines()
    except (OSError, subprocess.SubprocessError) as error:
        said = [str(error)]
    if not adapter.installs(folder):
        raise Stop("Claude Code did not install its plugin" + (": " + said[-1] if said else "") + ". Run it yourself to see why: " + adapter.INSTALL_COMMAND)


def claude_copy(adapter, folder):
    """The folder Claude Code keeps river-board in."""
    paths = [Path(str(entry.get("installPath"))) for _, entry in adapter.installs(folder) if entry.get("installPath")]
    found = next((path for path in paths if (path / "skills" / "board" / "board.py").is_file()), None)
    if not found:
        raise Stop("Claude Code has River Board, but its files were not found. To open a board, " + adapter.FIRST_STEPS + ".")
    return found


def show_board(plan, plugin, adapter):
    """Opens the board and says what to do on it, the last thing the person reads in the terminal."""
    title, new = plan.place.title(), plan.place.new
    address, opened = open_board(plugin, plan.place, adapter, plan.args.no_open)
    print('The board "' + title + '" is ' + ("open in your browser: " if opened else "at ") + address)
    if new and adapter.DRIVE_COMMAND and not any(one.cannot_run for one in plan.usable if one.adapter is adapter):
        print("Go on there: write your first card. " + adapter.SHORT_NAME + " answers on it" + (", if it is new enough." if any(one.doubt for one in plan.usable if one.adapter is adapter) else "."))
    elif new:
        print("Next, " + adapter.FIRST_STEPS + ".")
    print("To open it another time, run the same line in this folder" + (", or type " + adapter.BOARD_COMMAND + " in " + adapter.DISPLAY_NAME if adapter else "") + ". The line also updates River Board.")


# Uninstalling.

def listed_boards():
    """The projects in this machine's list of boards."""
    folder = board.registry_dir()
    entries = [board_updates.read_json(path) for path in (sorted(folder.glob("*.json")) if folder.is_dir() else [])]
    return [Path(str(entry.get("project"))) for entry in entries if isinstance(entry, dict)]


def running_boards(plugin):
    """(project, server) of each board whose server runs from this copy."""
    for project in listed_boards():
        server, answer = answering_server(project)
        if answer and plugin in Path(str(answer.get("board"))).parents:
            yield project, server


def uninstall(args):
    app = app_folder(args)
    plugin = app / SKILL.parents[1]
    record = app_record(app)
    if record:
        refuse_changed(app, record)
    connected = [name for name in ("codex", "bob") if board_init.copy_in_use(name) == plugin]
    projects = [project for project in listed_boards() if copy_in_use("antigravity", project) == plugin]
    claude = agent.AGENTS["claude"].installs(Path.cwd())
    launchers = board_launcher.made(plugin)
    stays = claude or any(board_init.copy_in_use(name) not in (None, plugin) for name in ("codex", "bob"))   # River Board, for another agent: then the recipes stay skills
    skills = [] if stays else board_skills.written_now()
    stopped = leftovers(app)
    if not record and not connected and not projects and not launchers and not skills and not stopped:
        print("River Board is not in " + tilde(app) + ": there is nothing to take out.")
    else:
        takes = ["its files in " + tilde(app)] if record else ["what an earlier try left in " + tilde(app.parent)] if stopped else []
        takes += [CONNECTS[name] for name in connected] + [CONNECTS["antigravity"] + " in " + tilde(project) for project in projects] + launchers
        takes += ["the skills it wrote from your recipes, " + listed(skills)] if skills else []
        print("It takes out " + listed(takes) + ". Your boards stay: each is in its project, in .claude/board.")
        if args.dry_run:
            print("Nothing was changed: this was a dry run.")
            return 0
        answer = "y" if args.yes else ask("Take River Board out? [y/N]")
        if answer is None:
            raise Stop("Nothing was changed: there is no terminal here to ask you. To go on without the question, add --yes to the options of the line.")
        if answer not in ("y", "yes"):
            raise Stop(LATER)
        let_turns_end([project for project, _ in running_boards(plugin)], asks=not args.yes)
        changed = [] if stays else board_skills.remove_all()[1]
        for name in connected:
            run_board(HERE.parents[1], Path.cwd(), "init", "--undo", "--agent", name, "--yes")
        for project in projects:
            run_board(HERE.parents[1], project, "init", "--undo", "--agent", "antigravity", "--yes")
        left = [name for name in connected if board_init.copy_in_use(name)]
        if left:
            raise Stop("The hooks of " + listed([agent.AGENTS[name].DISPLAY_NAME for name in left]) + " were not taken out. Look at " + listed([tilde(path) for name in left for path in board_init.places(name)]) + ".")
        for project, server in list(running_boards(plugin)):
            board.stop_server(project, server)
        stuck = board_launcher.remove() if launchers else []
        if record:
            leaving = app.with_name(OLD + str(os.getpid()))
            board_platform.patiently(app.rename, leaving)
            board_platform.remove_tree(leaving)
        for left in stopped:
            board_platform.remove_tree(left)
        own = Path.home().resolve() / ".river-board"
        if app.parent == own:
            if not claude and not any(board_init.copy_in_use(name) for name in ("codex", "bob")):
                board_platform.remove_tree(own / "boards", ignore_errors=True)  # the list only: a board enters itself again when it is opened
                board_platform.remove_tree(own / board_trust.FOLDER, ignore_errors=True)  # so a board that is opened again asks as at first
                board_platform.patiently((own / board_updates.CACHE_FILE).unlink, missing_ok=True)
        board_init.remove_empty(own)
        print("River Board is taken out" + (", but for " + listed(stuck) + ", which could not be removed. Take it away yourself" if stuck else "") + ".")
        if changed:
            print("Left: " + listed(changed) + ". Somebody changed what River Board wrote there, or it could not be removed. Your agents go on reading it as a skill until you take it away.")
    if stays and board_skills.stay_line():
        print(board_skills.stay_line() + (". Do that before the plugin goes." if claude else ""))
    if claude:
        print("Claude Code's plugin stays. To take it out: claude plugin uninstall river-board@" + claude[0][0])
    return 0


def what_stopped(error, app):
    """The last sentence after an error of the system's."""
    places = [Path(place) for place in (error.filename, error.filename2, app) if isinstance(place, (str, Path))]
    held = next(filter(None, map(board_platform.held_file, places)), None)
    if held:
        return "It stopped, since another program has " + tilde(held) + " open. Close that program, or wait a minute. " + AGAIN
    return "It stopped: " + str(error) + ". Look at the disk's space and your rights there. " + AGAIN


def main():
    parser = argparse.ArgumentParser(prog="install.sh", description="Installs or updates River Board, and opens the board of a project folder.")
    parser.add_argument("--dry-run", action="store_true", help="say what it would do, and change nothing")
    parser.add_argument("--yes", action="store_true", help="do not ask")
    parser.add_argument("--agent", action="append", default=[], choices=sorted(agent.AGENTS), help="only this one, in place of every agent found. Can be given more than once")
    parser.add_argument("--folder", help="the project to open a board for, in place of this folder")
    parser.add_argument("--icon", action="store_true", help="make an icon for the page with all your boards, without asking")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    parser.add_argument("--commit", help="install only when this is the commit that comes, as a dry run showed it")
    parser.add_argument("--app", help="where River Board's files go, in place of ~/.river-board/app")
    parser.add_argument("--join", action="store_true", help="the board joins the team of the invite link that comes on the standard input, where install.sh puts it")
    parser.add_argument("--uninstall", action="store_true", help="take River Board out again; the boards stay")
    parser.add_argument("--by-board", action="store_true", help=argparse.SUPPRESS)  # the board's own Update now (board_update_now.py)
    parser.add_argument("--archive", help=argparse.SUPPRESS)
    parser.add_argument("--terminal", action="store_true", help=argparse.SUPPRESS)  # on Windows: the standard input is the terminal, and the invite link is in the environment
    args = parser.parse_args()
    board_platform.utf8_console()
    link = os.environ.pop("RIVER_BOARD_LINK", "")
    if args.terminal:
        TERMINAL_GIVEN.append(True)
    sys.stdout.reconfigure(line_buffering=True)  # what goes wrong is on the other stream, and comes after
    if hasattr(os, "geteuid") and os.geteuid() == 0 and os.environ.get("SUDO_USER"):
        print("Nothing was changed: River Board belongs to you, not to the system. Run the line again without sudo.", file=sys.stderr)
        return 1
    try:
        if os.environ.get(board_hooks.DRIVEN_VARIABLE):
            raise Stop("Nothing was changed: the board runs this turn, and the installer would end the board's server and this turn with it. "
                       "The person has to run it in a terminal of their own: " + board_updates.how_to_install())
        if args.join:
            if args.uninstall:
                raise Stop("Nothing was changed: --uninstall and --join do not go together.")
            args.join, problem = board_join.read_link(link if args.terminal else None)
            if problem:
                raise Stop(problem)
        if args.uninstall and args.agent:
            raise Stop("Nothing was changed: --uninstall takes River Board out whole, for every agent. For one agent alone, run its undo: "
                       + board_platform.command_line(app_folder(args) / SKILL / "board.py", "init", "--undo", "--agent", args.agent[0], "--yes"))
        return uninstall(args) if args.uninstall else install(args)
    except Stop as stop:
        print(str(stop), file=sys.stderr)
    except KeyboardInterrupt:
        print("Stopped before it was done. Run the line again: it goes on from there.", file=sys.stderr)
    except OSError as error:
        print(what_stopped(error, app_folder(args)), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
