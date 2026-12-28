"""The Antigravity adapter: everything river-board knows about Google's Antigravity on the command line (`agy`, 1.6 or
later), and the only module that names it. Its facts, each with where it comes from, are in docs/agents/antigravity.md.

agent.py picks this module when $RIVER_BOARD_AGENT is "antigravity", or when it is unset and the shell is an Antigravity
session's. It has the functions agent_bob.py has, but for those of a turn without tools (DRIVE_NOT_CLOSED): Explain and the
written overview stay with Claude Code or Bob.

What differs from Bob, and shapes this module and what board_driver.py asks of it:
- On a private Google account Google may read the texts and train on them. DRIVE_WARNING says so in the installer, in the connection
  check, in the i of the session's tab and in the question at "Antigravity works without asking", and nowhere else.
- river-board's part is in the project, not in the person's home folder: .agents/plugins/river-board/ (plugin.json, hooks.json
  and the skill), which Antigravity loads by itself. Its hooks are in the format of the Agent Plugins specification.
- Its shell knows the conversation's id, and a Stop hook can go on with a turn.
- Two programs that have one conversation open lose a turn without a word. So the board looks whether another one has it open
  (conversation_file), by the name of the file alone, and ends its own process after each turn (DRIVE_ENDS_WITH_TURN).
- A Deny ends its turn without a word, so the board says it once more in words (DRIVE_DENIED).
- It asks for every command and every change, unless the person's own permission settings allow it, and has no "always".
  "Antigravity works without asking" is the board's own Allow, given to each request (DRIVE_ALONE_BOARD_ALLOWS, board_allow.py).

river-board reads nothing under ~/.gemini: no sign-in, no settings, no conversation.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import agent_claude
import agent_codex
import board_platform

NAME = "antigravity"
DISPLAY_NAME = "Antigravity"
SHORT_NAME = "Antigravity"
LETTERS = "An"
PROCESS_NAME = "agy"        # as ps shows it (agent.nearest_agent)
RUNS_FROM_CLONE = True      # river-board reads no list of its plugins: init connects the clone it runs from
BOARD_COMMAND = "/board open"
FIRST_STEPS = "start agy in this folder and type " + BOARD_COMMAND
INSTALL_HINT = "Install Antigravity's command line, 1.6 or later (see https://antigravity.google), which gives the agy command, then run init again."
REPLIES_THROUGH_HOOKS = True
STOP_CONTINUES = True       # a Stop hook's {"decision": "continue"} goes on with the replies that came meanwhile
HOOKS_TRUST_HINT = ("Antigravity loads hooks of this kind only while Google has them switched on: agy plugin validate "
                    ".agents/plugins/river-board says so.")
METERS_UNAVAILABLE = ("The board's meters are not available on Antigravity: river-board has no way to read a session's "
                      "context use. Everything else works without them.")
PLUGIN_NAME = "river-board"
MIN_VERSION = (1, 6)
SESSION_VARIABLE = "RIVER_BOARD_SESSION_ID"
SESSION_NAME = "antigravity"        # the session name board.py works as in an Antigravity shell (board.agent_session)


def in_session():
    return bool(os.environ.get("ANTIGRAVITY_CONVERSATION_ID"))


def session_id():
    """The conversation's id, which Antigravity gives its shell. A subagent has an id of its own there: the one of the
    conversation it works for counts, as in the hooks."""
    return os.environ.get(SESSION_VARIABLE) or os.environ.get("ANTIGRAVITY_ROOT_CONVERSATION_ID") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "")


NO_SESSION = {"acp", "server", "mic-serve", "mcp", "remote-control"}   # agy's commands and options that no person types in
NO_SESSION_OPTIONS = {"-p", "--print", "--prompt", "--hub"}
WITH_A_VALUE = {"--add-dir", "--agent", "--conversation", "-r", "--resume", "--effort", "--log-file", "--mode", "--model", "--output-format", "--project", "--settings"}


def is_session(words):
    """Whether this command line is Antigravity as the person types in it."""
    options, command = agent_claude.before_the_prompt(words[1:], WITH_A_VALUE)
    return Path(words[0]).name == PROCESS_NAME and not NO_SESSION_OPTIONS & options and command not in NO_SESSION


def project_dir():
    """Antigravity names no project folder for hooks: the payload gives the session's folder as cwd."""
    return None


def plugin_option(name):
    return ""


river_board_folder = agent_claude.river_board_folder   # one list of boards per machine, whichever agent a session runs


def settings_path():
    """No settings file for the meters (see METERS_UNAVAILABLE)."""
    return None


def project_settings_paths(project):
    return []


def installs(project):
    """river-board reads no list of Antigravity's plugins: no update dot from there, no What's new marks."""
    return []


def published_source(marketplace):
    return None


def resume_command(conversation_id, folder=None):
    """The command that opens the conversation again in a terminal."""
    command = "agy --conversation " + conversation_id
    if not folder:
        return command
    return 'cd /d "' + folder + '" && ' + command if board_platform.windows() else "cd " + shlex.quote(folder) + " && " + command


# The hooks. Every input has {hook_event_name, session_id, cwd}; UserPromptSubmit adds prompt, Stop continuation_active.

def hook_session(hook):
    return str(hook.get("session_id") or ""), Path(hook.get("cwd") or ".")


def turn_from_hook(hook):
    """No text: the Stop hook's input has none, and the conversation's own files are not read. So the board keeps no full text
    of a turn."""
    return None, ""


def hook_output(event, text):
    """What a hook prints to hand `text` to the session, as the Agent Plugins specification has it."""
    if not text:
        return ""
    return json.dumps({"decision": "continue", "reason": text} if event == "stop" else {"additional_context": text}, ensure_ascii=False)


# Antigravity has no waiter, as Bob has none: nothing to check, to block or to give back at a resume.

def background_commands(hook):
    return None


def stop_block(reason):
    return ""


def resume_context(hook, text):
    return ""


def typed_turn(hook):
    return None


# river-board's plugin folder, in the project.

HOOK_EVENTS = {"SessionStart": "start", "UserPromptSubmit": "prompt", "Stop": "stop"}
SKILL_FILE = "skills/board/SKILL.md"


def plugin_folder(project):
    return Path(project) / ".agents" / "plugins" / PLUGIN_NAME


def hook_handler(hooks_script, event):
    """A program and its arguments: no shell reads them, so a path with a space needs no quotes."""
    return {"command": "python3", "args": [str(hooks_script), event, "--agent", NAME]}


def hooks_config(hooks_script):
    return {"$schema": "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json",
            "hooks": {name: [hook_handler(hooks_script, event)] for name, event in HOOK_EVENTS.items()}}


def plugin_files(hooks_script):
    """{path in the plugin folder: bytes} that init writes: plugin.json and the skill from this plugin's antigravity/ folder, and
    the hooks file with the commands of this copy of river-board."""
    root = Path(hooks_script).resolve().parents[2] / "antigravity"
    return {"plugin.json": (root / "plugin.json").read_bytes(),
            "hooks.json": (json.dumps(hooks_config(hooks_script), indent=2) + "\n").encode("utf-8"),
            SKILL_FILE: (root / SKILL_FILE).read_bytes()}


def is_river_board_plugin(folder):
    manifest = agent_claude.read_json(Path(folder) / "plugin.json")
    return isinstance(manifest, dict) and manifest.get("name") == PLUGIN_NAME


def hooks_missing(project):
    """Whether init did not run in this folder: a turn there would get nothing of what the person wrote."""
    return not is_river_board_plugin(plugin_folder(project))


def hooks_script_in(folder):
    """The board_hooks.py that the plugin folder's hooks run, or None."""
    config = agent_claude.read_json(Path(folder) / "hooks.json")
    handlers = (config.get("hooks") or {}).get("UserPromptSubmit") if isinstance(config, dict) else None
    first = handlers[0] if isinstance(handlers, list) and handlers and isinstance(handlers[0], dict) else {}
    arguments = first.get("args") if isinstance(first.get("args"), list) else []
    return Path(arguments[0]) if arguments and str(arguments[0]).endswith("board_hooks.py") else None


def init_command(project, hooks_script):
    return "python3 " + board_platform.quoted_for_hooks(Path(hooks_script).with_name("board.py")) + " --project " + board_platform.quoted_for_hooks(project) + " init --agent " + NAME + " --yes"


def hooks_check(project, hooks_script):
    """(ok, what was found, the fix) for river-board's plugin folder in the project."""
    folder, fix = plugin_folder(project), "Run: " + init_command(project, hooks_script)
    if not is_river_board_plugin(folder):
        return False, "no river-board plugin in " + str(folder), fix
    script = hooks_script_in(folder)
    if script and script != Path(hooks_script):
        return False, "the hooks in " + str(folder) + " run another copy of river-board", fix
    stale = [name for name, wanted in plugin_files(hooks_script).items() if not (folder / name).is_file() or (folder / name).read_bytes() != wanted]
    if stale:
        return False, "missing or not this copy's in " + str(folder) + ": " + ", ".join(stale), fix
    return True, "the plugin in " + str(folder), ""


# Doctor's checks of Antigravity only.

def version_of(text):
    found = re.search(r"(\d+)\.(\d+)", text or "")
    return (int(found.group(1)), int(found.group(2))) if found else None


def version_text(executable):
    import board_doctor
    return board_doctor.agent_version(executable)


def version_line():
    executable = cli_executable()
    if not executable:
        return None
    text = version_text(executable)
    version = version_of(text)
    if version is None:
        return ("version", "info", "the version of " + executable + " is unknown", "river-board needs Antigravity 1.6 or later.")
    if version < MIN_VERSION:
        return ("version", "problem", "Antigravity " + text + " is older than 1.6", "Update it in a terminal: " + DRIVE_UPDATE)
    return ("version", "ok", text + " (1.6 or later)", "")


APPROVALS = "Antigravity asks before each command, each change to a file and each file outside this folder, unless its own permission settings allow it. river-board does not read those. In a turn the board runs, \"Antigravity works without asking (risky)\" in the board's settings menu allows it too."


def more_checks(project):
    return [found for found in (version_line(), ("approval", "info", APPROVALS, ""), ("account", "info", DRIVE_WARNING, "")) if found]


PUSH_TOOL = None


def phone_push(project):
    return None


# The board can run Antigravity's turns itself (board_driver.py): `agy acp` speaks the Agent Client Protocol on its standard
# input and output.
DRIVE_COMMAND = ["acp"]
DRIVE_RISK = "On a private Google account, Google may read what you write here and use it for training, so put no company work there."
DRIVE_OPT_OUT = "You can turn that use off in Antigravity: Enable Telemetry, in the app under Settings, Account, in a terminal under /config."
DRIVE_OPT_OUT_URL = "https://antigravity.google/docs/settings#data-collection-settings"
DRIVE_WARNING_FOR_THE_PAGE = DRIVE_RISK + " " + DRIVE_OPT_OUT   # the page adds a link to the address
DRIVE_WARNING = DRIVE_WARNING_FOR_THE_PAGE + " Google's page on this setting: " + DRIVE_OPT_OUT_URL   # for a terminal
DRIVE_HAD_SWITCH = True             # until 0.50.0 the board ran it only while the person had that on: see board_driver.Driver.since_of
DRIVE_ABOUT = "What you write on a card starts Antigravity. Each turn uses up some of your quota. Antigravity asks you for each command and each change that its own permission settings do not allow."
# A teammate can have written what those two get, so nothing may run in such a turn, and Antigravity has no mode for that: see the docs.
DRIVE_NOT_CLOSED = "Explain and the written overview do not run through Antigravity: a teammate can have written their texts, and it has no mode without tools."
DRIVE_INFO = "What you write on a card starts Antigravity. Each turn uses up some of your quota. " + APPROVALS + " " + DRIVE_NOT_CLOSED + " " + DRIVE_WARNING_FOR_THE_PAGE
DRIVE_SPENDS = "uses up some of your quota"
DRIVE_ALONE = []                    # no option of its own. Its mode "auto" was never tried, and what that lets through is Google's to change
DRIVE_ALONE_SETTING = "antigravityWithoutAsking"   # its switch in meta/settings
DRIVE_ALONE_BOARD_ALLOWS = True     # so the board answers each request with the option that allows it once (board_allow.py)
# What the page needs to know beside the agent's name. `alone`: its "works without asking" in meta/settings. `overview`: false, it writes none.
DRIVE_FOR_THE_PAGE = {"warning": DRIVE_WARNING_FOR_THE_PAGE, "optOutUrl": DRIVE_OPT_OUT_URL, "alone": DRIVE_ALONE_SETTING, "overview": False}
DRIVE_WHY = "Antigravity asks for what its own permission settings do not allow."
DRIVE_WHY_ALONE = "Antigravity works without asking here. The board still asks you about a request it does not know whole, about what you did not allow before, and for the rest of a turn in which you said no."
DRIVE_ALLOW = ""                    # it offers no "always allow", so there is no advice
DRIVE_MODE = "default"              # asks before edits and commands. Never "auto" or "accept-edits", which do not
DRIVE_FORM_FIELDS = True            # in its forms the question is the title of the field, and one form can have several
DRIVE_ENDS_WITH_TURN = True
DRIVE_DENIED = "The person said no to this: {what}\nIt was not done. Do not do it, and do not try another way to the same end. Go on with the rest without it, or say what you need."
DRIVE_HIDES = ("ANTIGRAVITY_",)     # variables of a session of its own that the board's server may have been started from
DRIVE_MIN_VERSION = MIN_VERSION     # the oldest one tried
DRIVE_UPDATE = "agy update"
DRIVE_UPDATE_WORDS = "The board runs Antigravity from 1.6 on. To update it, in a terminal: " + DRIVE_UPDATE
DRIVE_SIGN_IN = "agy login"
DRIVE_QUOTA = re.compile(r"quota (?:limit|reached|exhausted)|(?:exhausted your|out of) quota|usage limit reached|RESOURCE_EXHAUSTED", re.IGNORECASE)   # words in the program, not seen in a turn
DRIVE_BUSY = re.compile(r"(?!)")    # it has no error for a conversation open elsewhere: see conversation_file
DRIVE_BUSY_LINE = "Antigravity's conversation is open in another window"
DRIVE_BUSY_DO = "Close it there"
DRIVE_BUSY_HOLD = ("Antigravity's conversation is open in another window", "It has been open there for {minutes} minutes, so what you wrote still waits. With two windows on one conversation, "
                   "Antigravity loses what one of them did. Close it there, then choose Try again.")


def conversation_file(sid):
    """The file that every program with this conversation open holds open. Only for board_platform.others_with_open: no one reads it."""
    return Path.home() / ".gemini" / "antigravity-cli" / "conversations" / (sid + ".db")


def cli_executable():
    return shutil.which("agy")


def drive_problem():
    """Why the board cannot run the Antigravity on this machine, in words for the page, or "" when it can."""
    executable = cli_executable()
    if not executable:
        return "The board does not find the agy command. " + INSTALL_HINT.split(", then")[0] + "."
    version = version_of(version_text(executable))
    if version is None:
        return "The board could not read Antigravity's version. Look at what agy --version says in a terminal"
    return DRIVE_UPDATE_WORDS if version < DRIVE_MIN_VERSION else ""


# What the board's usage panel asks (board_usage.py).

LIMITS_NOTE = "your Google account's quota"
LIMITS_TIMEOUT = 10
WINDOWS = {"5h": 300, "weekly": 10080}     # a window's name in the answer: how many minutes it has


def usage_limits(folder):
    """How much of the account's quota is used, one entry per group of models and window, as agent_claude.usage_limits gives it,
    with the group's name as `group`: "Claude and GPT" for "Claude and GPT models". None when agy does not say. It starts a short process, without a model turn."""
    executable = cli_executable()
    if not executable:
        return None
    environment = {name: value for name, value in os.environ.items() if not name.startswith(DRIVE_HIDES)}
    try:
        done = subprocess.run([executable, "usage", "--json"], cwd=str(folder), env=environment, stdin=subprocess.DEVNULL, capture_output=True, timeout=LIMITS_TIMEOUT)
        return limits_in(json.loads(done.stdout)) if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return None


def limits_in(answer):
    """The limits in the answer of `agy usage --json`. Its remaining_fraction is what is left, not what is used."""
    found = []
    for group in answer["command"]["data"]["groups"]:
        buckets = [bucket for bucket in group["buckets"] if bucket.get("window") in WINDOWS and isinstance(bucket.get("remaining_fraction"), (int, float))]
        for bucket in sorted(buckets, key=lambda bucket: WINDOWS[bucket["window"]]):
            found.append({"name": bucket["id"], "group": re.sub(r"\s+models$", "", group["name"], flags=re.IGNORECASE), "minutes": WINDOWS[bucket["window"]],
                          "usedPercent": 100 * (1 - bucket["remaining_fraction"]), "resetsAt": bucket.get("reset_time")})
    return found or None


LIMITS = usage_limits


# Explain, through Claude Code's `claude` command where it is installed.

explain_executable = agent_claude.explain_executable
explain_command = agent_claude.explain_command
explain_environment = agent_claude.explain_environment


# River Board's start page (board_start.py).

SIGN_IN_COMMAND = DRIVE_SIGN_IN
OPENS_LOGIN_PAGE = True     # signed out, it opens one in the browser by itself, also when a program started it (board_login.signed_out)
SHELL_NAMES = ()     # variables that say where its folders are, which an icon's program has to ask the login shell for


def signed_in():
    """True or False by `agy login --status`, or None when Antigravity does not say. It ends with 1 both for "not signed in" and when it could
    not check, as without a network, so only those words mean False. They are looked for and not kept."""
    return agent_claude.signed_in_by([cli_executable() or "agy", "login", "--status"], "not signed in", DRIVE_HIDES)


def skills_folder(project=None):
    """Antigravity reads the same folders as Codex, since 1.5.16 (docs/agents/antigravity.md)."""
    return agent_codex.skills_folder(project)
