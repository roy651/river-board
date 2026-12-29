"""The IBM Bob adapter: everything river-board knows about IBM Bob's shell (`bob`, 2.0 or later), and the only module
that names it.

agent.py picks this module when $RIVER_BOARD_AGENT is "bob", or when it is unset and the shell is a Bob session's
(BOB_SESSION is "1"). It has the functions agent_claude.py has. Where Bob has nothing to match, the function says so,
as on Codex: no plugin options, no list of installed plugins, no meters, no phone push, no waiter wake.

Bob differs from Codex in two ways that shape this module (both from Bob 2.1.0's bundle and one recorded session):
- Its Stop hook cannot continue a session (STOP_CONTINUES is False), so replies reach the session only at its next
  prompt, through the UserPromptSubmit hook: the person's, or the board's own (see DRIVE_COMMAND).
- Its shell has no session id: the id reaches only the hooks, on stdin. So the SessionStart and UserPromptSubmit hooks
  note it in the board's data, one note per folder (note_session), and session_id() reads the note of the folder its
  board.py command runs in. Two Bob sessions in the same folder share a note: the last prompter wins.

init installs river-board as a Bob plugin folder, ~/.bob/plugins/river-board/ (plugin.json, hooks/hooks.json and the
skill), made from the bob/ template of this plugin. Bob reads every folder there by itself, with no enable step, and
runs its hooks only in folders the person trusted (~/.bob/trustedFolders.json).
"""

import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent_claude
import agent_codex
import board_platform

NAME = "bob"
DISPLAY_NAME = "IBM Bob"
SHORT_NAME = "Bob"
LETTERS = "Bo"
RUNS_FROM_CLONE = True      # Bob lists no installs: init connects the clone it runs from
BOARD_COMMAND = "/river-board:board open"   # what the person types to open a board
FIRST_STEPS = "start bob in this folder, trust the folder when Bob asks, and type " + BOARD_COMMAND
# How the person gets or updates Bob. The installer and doctor say it, and an agent may be the one that reads them: so it holds no command.
THE_WAY = "the way your company or IBM's page (https://bob.ibm.com/download) says"
UPDATE_HOW = "Update it " + THE_WAY + "."
INSTALL_HINT = "Install IBM Bob's shell, 2.0 or later, " + THE_WAY + ", then run init again."
REPLIES_THROUGH_HOOKS = True    # no waiter: Bob does not wake an idle session when a background command ends
STOP_CONTINUES = False          # Bob ignores what a Stop hook prints and its exit code: a turn's end hands nothing over
HOOKS_TRUST_HINT = ("In IBM Bob, check that this folder is trusted (the folder trust line) and that no Bob settings file "
                    "sets disableGlobalHooks.")
METERS_UNAVAILABLE = ("The board's meters are not available on IBM Bob: river-board has no way to read a Bob session's "
                      "context use. Everything else works without them.")
LIMITS = None                   # Bob says nothing of a limit: the person types the month's coins (board_usage.py)
COUNTS_COINS = True             # what its conversations cost, in coins, goes into the board's ledger (board_coins.py)
PLUGIN_NAME = "river-board"
MIN_VERSION = (2, 0)
SESSION_VARIABLE = "RIVER_BOARD_SESSION_ID"
SESSION_NAME = "bob"               # the session name board.py works as in a Bob shell (board.agent_session)
SESSIONS_FOLDER = "agent_sessions"
SESSION_HOURS = 12               # a noted session id older than this is not used


def in_session():
    """True in the shell of a Bob session: Bob sets BOB_SESSION to "1" for the commands it runs (a flag, not an id)."""
    return os.environ.get("BOB_SESSION") == "1"


NO_SESSION = {"run", "acp", "mcp", "extension", "plugin"}   # bob's commands that no person types in


def is_session(words):
    """Whether this command line is Bob as the person types in it. `bob` is a script, so the program is node, with the script's path
    as the first word that is no option."""
    if Path(words[0]).name in ("node", "nodejs"):
        while len(words) > 1 and words[1].startswith("-"):
            words = words[:1] + words[2:]
        words = words[1:]
    options, command = agent_claude.before_the_prompt(words[1:], {"--workspace"})
    return bool(words) and Path(words[0]).name in (NAME, "bob.js") and not {"-p", "--prompt"} & options and command not in NO_SESSION


def project_dir():
    """Bob names no project folder for hooks: they run in the session's folder, which the payload gives as cwd."""
    return None


def plugin_option(name):
    """Bob has no plugin options river-board reads: every option counts as not given."""
    return ""


def river_board_folder():
    """river-board's own folder: the same one as on Claude Code and Codex, so the registry of boards and the update
    check's files are one per machine whichever agent a session runs."""
    return Path.home() / ".claude" / "river-board"


def bob_home():
    return Path.home() / ".bob"


def plugin_folder():
    """The plugin folder init writes: Bob loads every folder in ~/.bob/plugins/ that holds a plugin.json."""
    return bob_home() / "plugins" / PLUGIN_NAME


def settings_path():
    """No settings file for the meters on Bob (see METERS_UNAVAILABLE)."""
    return None


def project_settings_paths(project):
    return []


def installs(project):
    """Bob keeps no list of installed plugins that river-board reads: no update dot, no What's new marks."""
    return []


def published_source(marketplace):
    return None


# The session id. Bob gives it to hooks only, so the hooks note it beside the board's data, one note per folder:
# <board data>/agent_sessions/bob/<sha1 of the folder's path, 12 hex digits>.json = {"session", "cwd", "at"}.

def board_data(folder):
    """The data folder (.claude/board) of the board that `folder` works on, its own or the one it joined, or None."""
    import board
    if board.pointer(Path(folder)).get("mode") not in ("local", "joined"):
        return None
    try:
        return board.board_dir(board.board_folder(Path(folder))[0])
    except SystemExit:
        return None


def session_file(data, folder):
    """The note of the Bob session in `folder`. One file per folder, so the folders that work on one board (its own
    and the joined ones) keep their sessions apart."""
    name = hashlib.sha1(str(Path(folder).resolve()).encode("utf-8")).hexdigest()[:12]
    return Path(data) / SESSIONS_FOLDER / NAME / (name + ".json")


def read_noted(data, folder):
    """The folder's noted session {session, cwd, at} with `at` as a time, or None when there is none, it does not read
    or it is another folder's."""
    try:
        noted = json.loads(session_file(data, folder).read_text(encoding="utf-8"))
        at = datetime.fromisoformat(noted["at"].replace("Z", "+00:00"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(noted.get("session"), str) or noted.get("cwd") != str(Path(folder).resolve()):
        return None
    return dict(noted, at=at if at.tzinfo else at.replace(tzinfo=timezone.utc))


def note_session(data, hook):
    """Notes the hook's session as the latest one in its folder (the SessionStart and UserPromptSubmit hooks call it),
    so that the board.py commands of that session find their id, and the Stop hook finds when the turn began. The
    first write also keeps the notes out of git."""
    import board_doctor
    import board_platform
    sid, folder = hook_session(hook)
    path = session_file(data, folder)
    first = not (Path(data) / SESSIONS_FOLDER).exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    noted = {"session": sid, "cwd": str(folder.resolve()), "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    temporary.write_text(json.dumps(noted) + "\n", encoding="utf-8")
    board_platform.replace(temporary, path)
    if first:
        board_doctor.ignore_in_git(data, SESSIONS_FOLDER + "/")


def session_id():
    """The Bob session id of the session's shell commands, or "": $RIVER_BOARD_SESSION_ID when set, else the id the
    hooks noted for the folder the command runs in, or the nearest parent up to the folder with the board's pointer,
    when they noted it less than SESSION_HOURS ago."""
    given = os.environ.get(SESSION_VARIABLE)
    if given:
        return given
    import board
    import board_hooks
    here, driven = Path.cwd().resolve(), os.environ.get(board_hooks.DRIVEN_VARIABLE)
    project = Path(driven) if driven else board.find_project(here)
    data = board_data(project) if project else None
    noted = None
    for folder in [here, *here.parents] if data else []:
        noted = read_noted(data, folder)
        if noted or board.same_folder(folder, project):
            break
    if not noted:
        return ""
    if datetime.now(timezone.utc) - noted["at"] >= timedelta(hours=SESSION_HOURS):
        return ""
    return noted["session"]


def resume_command(conversation_id, folder=None):
    """The command that opens the conversation again in a terminal. Bob refuses one that belongs to another folder, so it starts in
    the conversation's own."""
    command = "bob --resume " + conversation_id
    if not folder:
        return command
    return 'cd /d "' + folder + '" && ' + command if board_platform.windows() else "cd " + shlex.quote(folder) + " && " + command


# The hooks' input. Every Bob hook gets {session_id, cwd, hook_event_name} on stdin; SessionStart adds source,
# UserPromptSubmit prompt, Stop last_assistant_message (a string or null). There is no transcript path and no turn id.

def hook_session(hook):
    """The session id and the folder of a hook's input: Bob runs hooks in the session's folder and gives it as cwd."""
    return str(hook.get("session_id") or ""), Path(hook.get("cwd") or ".")


def turn_from_hook(hook):
    """The start time of the turn that just ended and the text Bob wrote in it. The text is the payload's last
    assistant message, the only one Bob gives. The start is the time this session's last prompt (or session start) was
    noted; None when another session prompted in this folder since."""
    import board_hooks
    sid, folder = hook_session(hook)
    data = board_data(os.environ.get(board_hooks.DRIVEN_VARIABLE) or folder)  # where note_session wrote it
    noted = read_noted(data, folder) if data else None
    start = noted["at"].strftime("%Y-%m-%dT%H:%M:%SZ") if noted and noted["session"] == sid else None
    last = hook.get("last_assistant_message")
    return start, (last if isinstance(last, str) else "")


def hook_output(event, text):
    """What a hook prints for Bob to hand `text` to the session: plain text, which Bob adds to the model's context for
    SessionStart and UserPromptSubmit. Nothing for Stop, which Bob does not read."""
    return text if text and event in ("start", "prompt") else ""


# A Claude Code conversation is told at a turn end that its waiter ended, and given its board line at a resume (see
# board_hooks); IBM Bob has no waiter, and its start hook hands the board over every time.

def background_commands(hook):
    """None: the hook's input lists no background tasks to check for a waiter."""
    return None


def stop_block(reason):
    return ""


def resume_context(hook, text):
    return ""


def typed_turn(hook):
    """None: the chat reminder at a turn end is Claude Code's only (see board_hooks.chat_check)."""
    return None


# The plugin folder init writes. Its hooks file has Bob's settings shape, {"hooks": {Event: [group]}}; Bob checks it
# strictly, and one unknown event or key makes it skip every hook in the file.

HOOK_EVENTS = {"SessionStart": "start", "UserPromptSubmit": "prompt", "Stop": "stop", "PostCompact": "compacted"}
HOOK_TIMEOUT = 10
BOB_EVENTS = ("SessionStart", "UserPromptSubmit", "PreCompact", "PostCompact", "PreToolUse", "PostToolUse",
              "PermissionRequest", "PermissionResolved", "Notification", "Stop", "SessionEnd")
GROUP_KEYS = {"matcher", "fileSystems", "hooks"}
HANDLER_KEYS = {"command": {"type", "command", "env", "timeout", "disabled"},
                "http": {"type", "url", "headers", "allowedEnvVars", "timeout", "disabled"}}


def hook_command(hooks_script, event):
    """Bob runs it with `sh -c`, on Windows with `cmd /c`. There it names the Python that runs this, since `python3` is often none."""
    python = board_platform.quoted_for_hooks(sys.executable) if board_platform.windows() else "python3"
    return python + " " + board_platform.quoted_for_hooks(hooks_script) + " " + event + " --agent bob"


def runs_copy(command, hooks_script, event):
    """Whether a hook's command is the one init writes. On Windows with any Python that is still on the machine."""
    wanted = hook_command(hooks_script, event)
    if not board_platform.windows():
        return command == wanted
    given, needed = (re.fullmatch(r'"([^"]*)"( .*)', text) for text in (str(command), wanted))
    return bool(given) and given.group(2) == needed.group(2) and os.path.isfile(given.group(1))


def hooks_config(hooks_script):
    """river-board's hooks file for the plugin folder: its three hooks, no matcher (Bob has none for these events)."""
    return {"hooks": {name: [{"hooks": [{"type": "command", "command": hook_command(hooks_script, event), "timeout": HOOK_TIMEOUT}]}]
                      for name, event in HOOK_EVENTS.items()}}


def json_bytes(config):
    return (json.dumps(config, indent=2) + "\n").encode("utf-8")


def template(plugin_root):
    """This plugin's template of the Bob plugin folder."""
    return Path(plugin_root) / "bob"


def plugin_files(hooks_script):
    """{path in the plugin folder: bytes} that init writes: plugin.json and the skill from the template, and the hooks
    file with the commands of this copy of river-board. The skill is a copy, not a link: Bob skips a linked folder."""
    root = template(Path(hooks_script).resolve().parent.parent.parent)
    return {"plugin.json": (root / "plugin.json").read_bytes(),
            "hooks/hooks.json": json_bytes(hooks_config(hooks_script)),
            "skills/board/SKILL.md": (root / "skills" / "board" / "SKILL.md").read_bytes()}


def is_ours(handler):
    """A handler river-board installed: its command runs board_hooks.py with --agent bob."""
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and "board_hooks.py" in command and "--agent bob" in command


def is_river_board_plugin(folder):
    """A plugin folder whose plugin.json names river-board."""
    manifest = agent_claude.read_json(Path(folder) / "plugin.json")
    return isinstance(manifest, dict) and manifest.get("name") == PLUGIN_NAME


def handler_problem(handler):
    kind = handler.get("type") if isinstance(handler, dict) else None
    if kind not in HANDLER_KEYS:
        return "a hook whose type is not command or http"
    unknown = sorted(set(handler) - HANDLER_KEYS[kind])
    if unknown:
        return "a " + kind + " hook with the unknown key " + ", ".join(unknown)
    if kind == "command" and not (isinstance(handler.get("command"), str) and handler["command"].strip()):
        return "a command hook with no command"
    timeout = handler.get("timeout", 1)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        return "a hook whose timeout is not a number of seconds"
    return ""


def hooks_problem(config):
    """Why Bob would skip the hooks file, as its schema checks it, or "": `hooks` an object of known events, each a list
    of groups with known keys and at least one hook, each hook of a known type with known keys."""
    events = config.get("hooks", {}) if isinstance(config, dict) else None
    if not isinstance(events, dict):
        return "\"hooks\" is not an object"
    for name, groups in events.items():
        if name not in BOB_EVENTS:
            return "the unknown event " + name
        if not isinstance(groups, list):
            return name + " is not a list of groups"
        for group in groups:
            if not isinstance(group, dict) or set(group) - GROUP_KEYS:
                return name + " has a group with an unknown key"
            if not isinstance(group.get("hooks"), list) or not group["hooks"]:
                return name + " has a group with no hooks"
            found = next((handler_problem(handler) for handler in group["hooks"] if handler_problem(handler)), "")
            if found:
                return name + " has " + found
    return ""


def hooks_check(project, hooks_script):
    """(ok, what was found, the fix) for river-board's plugin folder: its plugin.json, a hooks file Bob accepts with
    this copy's three hooks, and the skill as this copy makes it. Whether Bob runs the hooks in this folder is the
    folder trust check (more_checks)."""
    folder, wanted = plugin_folder(), plugin_files(hooks_script)
    hooks_file, skill = folder / "hooks" / "hooks.json", folder / "skills" / "board" / "SKILL.md"
    fix = "Run: " + board_platform.command_line(Path(hooks_script).with_name("board.py"), "init", "--agent", "bob", "--yes")
    if not is_river_board_plugin(folder):
        return False, "no river-board plugin in " + str(folder) + " (its plugin.json is missing or names another plugin)", fix
    config = agent_claude.read_json(hooks_file)
    if not isinstance(config, dict):
        return False, str(hooks_file) + " is missing or is not a JSON object", fix
    problem = hooks_problem(config)
    if problem:
        return False, str(hooks_file) + " has " + problem + ", so IBM Bob skips every hook in it", fix
    groups = config.get("hooks", {})
    handlers = {name: [h for group in groups.get(name, []) for h in group["hooks"]] for name in HOOK_EVENTS}
    missing = [name for name in HOOK_EVENTS if not any(is_ours(h) for h in handlers[name])]
    if missing or not skill.is_file():
        return False, "missing in " + str(folder) + ": " + ", ".join(missing + ([] if skill.is_file() else ["the board skill"])), fix
    if any(not any(runs_copy(h.get("command"), hooks_script, event) for h in handlers[name]) for name, event in HOOK_EVENTS.items()):
        return False, "the hooks in " + str(hooks_file) + " run another copy of river-board", fix
    if skill.read_bytes() != wanted["skills/board/SKILL.md"]:
        return False, "the skill in " + str(skill) + " is not this copy's (river-board changed since init)", fix
    return True, "the plugin in " + str(folder) + " (IBM Bob runs its hooks in trusted folders only)", ""


# Doctor's checks of Bob only: the version, the folder's trust and a second river-board skill.

def version_of(text):
    found = re.search(r"(\d+)\.(\d+)", text or "")
    return (int(found.group(1)), int(found.group(2))) if found else None


PACKAGES = ("@ibm/bob", "bobshell")     # npm's name of Bob's shell, and the one it had until 2.0.6
# In the small script a package manager writes for `bob`, on Windows always and with pnpm elsewhere too: the program it starts, from the
# script's own folder or by its full path. Yarn's names a second such script. pnpm 11 and later say the full path in the last line.
BEHIND = re.compile(r'"(?:(?:%~?dp0%?|\$basedir)(?P<beside>[^"]*)|(?P<full>/[^"]*|[A-Za-z]:[^"]*))"|^# cmd-shim-target=(?P<target>.+)$', re.MULTILINE)
SCRIPT_MAX = 20000


def version_in_files(executable):
    """The version in the package.json of the Bob that the command starts, or "" when it is not found. It starts nothing: a Bob that starts
    may update itself."""
    program = Path(executable)
    for _ in range(3):
        program = Path(os.path.realpath(program))
        for folder in list(program.parents)[:3]:
            package = agent_claude.read_json(folder / "package.json")
            if isinstance(package, dict) and package.get("name") in PACKAGES:
                return str(package.get("version") or "")
        program = program_behind(program)
        if program is None:
            return ""
    return ""


def program_behind(script):
    try:
        with open(script, "rb") as file:
            text = file.read(SCRIPT_MAX).decode("utf-8", errors="replace")
    except OSError:
        return None
    for named in BEHIND.finditer(text):
        path = Path(named["full"] or named["target"] or str(script.parent) + "/" + named["beside"].replace("\\", "/").lstrip("/"))
        if path.stem.lower() == "bob" and os.path.isfile(path):   # Path.is_file raises for a folder one may not read, before Python 3.14
            return path
    return None


def version_doubt():
    """What the person has to know where no file tells the version, or "". The board finds out when it starts Bob, and a Bob 1 only ends then."""
    executable = cli_executable()
    if not executable or version_of(version_in_files(executable)):
        return ""
    return "The board needs Bob " + ".".join(map(str, DRIVE_MIN_VERSION)) + " or later, and no file says which version this one is."


def version_line():
    executable = cli_executable()
    if not executable:
        return None
    text = version_in_files(executable)
    version = version_of(text)
    if version is None:
        return ("version", "info", "the version of " + executable + " is not known: no file of Bob's package was found from there", "river-board needs IBM Bob 2.0 or later.")
    if version < MIN_VERSION:
        return ("version", "problem", "IBM Bob " + text + " is older than 2.0", UPDATE_HOW)
    return ("version", "ok", text + " (2.0 or later)", "")


def trust_of(folder):
    """How ~/.bob/trustedFolders.json ({"folders": {path: TRUST_FOLDER | TRUST_PARENT | DONT_TRUST}}) rates the folder,
    as Bob reads it: (True, entry) when the folder is a trusted one or inside it (TRUST_PARENT trusts the entry's
    parent), (False, entry) for a DONT_TRUST entry of the folder itself, (None, "") when no entry decides."""
    found = agent_claude.read_json(bob_home() / "trustedFolders.json")
    entries = found.get("folders") if isinstance(found, dict) else None
    entries = entries if isinstance(entries, dict) else {}
    folder = Path(folder).resolve()
    for path, level in entries.items():
        root = Path(path).resolve() if level == "TRUST_FOLDER" else Path(path).resolve().parent if level == "TRUST_PARENT" else None
        if root is not None and (folder == root or root in folder.parents):
            return True, path
    for path, level in entries.items():
        if level == "DONT_TRUST" and Path(path).resolve() == folder:
            return False, path
    return None, ""


def trust_line(project):
    trusted, entry = trust_of(project)
    listed = str(bob_home() / "trustedFolders.json")
    fix = "Start bob in " + str(project) + " and choose to trust the folder, or start it once with bob --trust."
    if trusted:
        return ("trust", "ok", str(project) + " is trusted (" + entry + " in " + listed + ")", "")
    if trusted is False:
        return ("trust", "problem", str(project) + " is marked DONT_TRUST in " + listed + ", so IBM Bob runs no hooks here", fix)
    return ("trust", "info", str(project) + " is not in " + listed + ": IBM Bob asks at the first session here, and runs "
            "river-board's hooks only once it is trusted", fix)


def skills_line():
    """A warning when Codex's river-board skill is in ~/.agents/skills, which Bob also reads."""
    codex_skill = Path.home() / ".agents" / "skills" / "river-board"
    if not (codex_skill / "SKILL.md").is_file():
        return None
    return ("skills", "info", "IBM Bob also reads " + str(codex_skill.parent) + ", where Codex's river-board skill is, so it "
            "lists two board skills", "Use river-board:board, the one from the Bob plugin. On a machine without Codex, "
            "init --undo --agent codex --yes takes the Codex skill out.")


# The person's own approvals decide what Bob asks: river-board says where they are, and never reads them.
APPROVALS = ("What Bob does without asking you is its own setting: \"Tool Auto-approval\" in the IBM Bob app's Settings, or "
             "\"approval\" in ~/.bob/settings/settings.json where there is no app.")


def more_checks(project):
    """Doctor's lines that only Bob has, as (check, state, detail, fix)."""
    return [found for found in (version_line(), trust_line(project), ("approval", "info", APPROVALS, ""), skills_line()) if found]


# Bob has no tool that pushes to the person's phone.
PUSH_TOOL = None


def phone_push(project):
    return None


# The board can run Bob's turns itself (board_driver.py): `bob acp` speaks the Agent Client Protocol on its standard
# input and output. The plugin's hooks run there too. The shell of such a Bob has no BOB_SESSION, so the board names
# the agent in RIVER_BOARD_AGENT.
DRIVE_COMMAND = ["acp", "--log-level", "error"]
# What the person must know of it, for the installer, and with where the approvals are for the info of the session's tab.
DRIVE_ABOUT = "What you write on a card starts Bob. Each turn costs coins, about 0.1 for a small one. Bob asks you only for what its own approval settings do not allow."
DRIVE_INFO = DRIVE_ABOUT + " " + APPROVALS
# With the option below Bob runs what its own check does not hold back: protected operations, risky commands, its own folder, outside the
# workspace. The deny list holds too. Never --trust, which is about the folder.
DRIVE_ALONE = ["--auto-approve"]
DRIVE_ALONE_SETTING = "bobWithoutAsking"   # its switch in meta/settings
DRIVE_ALONE_BOARD_ALLOWS = False    # the option above does it: the board answers no request itself
# On the ask for a permission: why Bob asks, as far as the board can know it, and the way to allow a command for good. {here}
# is the option that does it, when Bob offers one.
DRIVE_WHY = "Bob asks for what its own approval settings do not allow, and for what it finds risky. The board does not read those settings, so it cannot say which part it is."
DRIVE_WHY_ALONE = "Bob works without asking here. It still asks for what it finds risky or protected."
DRIVE_SPENDS = "costs coins"
DRIVE_WARNING = ""                  # nothing beyond DRIVE_ABOUT
DRIVE_HAD_SWITCH = False
DRIVE_FOR_THE_PAGE = {}
DRIVE_MODE = None                   # its own
DRIVE_FORM_FIELDS = False           # the question of a form is its message
DRIVE_ENDS_WITH_TURN = False
DRIVE_DENIED = None                 # it goes on by itself after a Reject
DRIVE_HIDES = ()
DRIVE_ALLOW = "To allow a command for good: {here}add its first word in Bob's settings, Execute, Allowed commands. Every part of a chain needs its own entry."
DRIVE_MIN_VERSION = (2, 2)          # 2.1 and older send no follow-up forms and were not tried
DRIVE_UPDATE = "npm install -g @ibm/bob@latest"   # on the page alone, for the person to copy
DRIVE_UPDATE_WORDS = "The board runs Bob from Bob Shell 2.2.0 on. Update Bob " + THE_WAY
DRIVE_SIGN_IN = "bob"               # Bob asks to sign in when it starts signed out
DRIVE_QUOTA = re.compile(r"BudgetExceededError|TrialExpiredError")   # Bob 2.2.0's errors for coins that are used up, or a plan that ended
DRIVE_BUSY = re.compile(r"is currently running|is running in another window")   # Bob 2.2.0's two errors for it
DRIVE_BUSY_LINE = "Bob is busy in another window"
DRIVE_BUSY_DO = "Let it finish there, or stop it"
DRIVE_BUSY_HOLD = (DRIVE_BUSY_LINE, "Its conversation has been at work there for {minutes} minutes, so what you wrote still waits. Bob does one turn of a conversation at a time. "
                   "Let it finish there, or stop it, then choose Try again.")


def error_words(text):
    """What an error of Bob's says. Some come as a name and data: 'BudgetExceededError: {"title": ..., "description": ...}'."""
    found = re.match(r"\w+: (\{.*\})\s*$", text, re.DOTALL)
    try:
        data = json.loads(found.group(1)) if found else {}
    except ValueError:
        data = {}
    return str(data.get("description") or data.get("title") or text)


def cli_executable():
    """The `bob` command's path, or None. A running Bob shows as `node` in ps (bob is a node script), so agent.py's
    process walk does not find it."""
    return shutil.which("bob")


def drive_problem():
    """Why the board cannot run the Bob on this machine, in words for the page, or "" when it can."""
    executable = cli_executable()
    if not executable:
        return "The board does not find the bob command. " + INSTALL_HINT.split(", then")[0] + "."
    version = version_of(version_in_files(executable))   # not known: Bob says it at the first turn (board_driver.py), and nothing starts it before
    return DRIVE_UPDATE_WORDS if version and version < DRIVE_MIN_VERSION else ""


# A turn in which Bob can only answer (board_closed.py), for Explain and the written overview: a teammate can have written
# the text it gets. A permission request is no protection there: Bob reads files, and does what the person allowed in its
# settings, without one. So the turn runs in a mode made for it, with no tool groups, in its own folder: Bob then offers the
# model none of its own tools that do something, refuses one it calls all the same, and has none to leave the mode. It
# refuses a conversation in a mode it does not know, so a Bob that did not read the mode is not asked.
# A package can bring a tool without a group, which the mode would let through: against that stands that the board ends Bob
# at the first tool call. Extensions of others load only with the variable below. IBM's premium packages load by what the
# person's account has, whatever the environment.
CLOSED_COMMAND = DRIVE_COMMAND + ["--disable-mcp", "--disable-subagents"]
CLOSED_WITHOUT = {"BOB_EXTENSIONS"}   # lets Bob load extensions of others
SKILL_NAMED = re.compile(r"\$(?=[a-z])")


def closed_mode(folder, role):
    """Writes the mode into the turn's folder and gives its id, new each time so that no mode of the person has it. The
    file is JSON, which YAML reads."""
    mode = "river-board-closed-" + secrets.token_hex(6)
    path = Path(folder) / ".bob" / "custom_modes.yaml"
    path.parent.mkdir()
    path.write_text(json.dumps({"customModes": [{"slug": mode, "name": "River Board", "roleDefinition": role, "groups": []}]}), encoding="utf-8")
    return mode


def closed_place(mode):
    """What `session/new` takes to open the conversation in that mode."""
    return {"_meta": {"bob/mode": mode}}


def closed_text(text):
    """The prompt with a mark no one sees after each "$" before a small letter: Bob puts a skill named as $name in a prompt."""
    return SKILL_NAMED.sub("$\u200b", text)


# Explain through Claude Code's `claude` command, when that is what explains.

explain_executable = agent_claude.explain_executable
explain_command = agent_claude.explain_command
explain_environment = agent_claude.explain_environment


# River Board's start page (board_start.py).

SIGN_IN_COMMAND = DRIVE_SIGN_IN
SHELL_NAMES = ()     # variables that say where its folders are, which an icon's program has to ask the login shell for


def signed_in():
    """None: Bob has no command that says it. A Bob that is signed out says so at its first turn."""
    return None


def skills_folder(project=None):
    """Bob reads the folders of Codex and of Claude Code too, and a name in both once. The board writes to the first, so one copy serves both."""
    return agent_codex.skills_folder(project)
