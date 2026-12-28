"""The Codex adapter: everything river-board knows about OpenAI's Codex CLI, and the only module that names it.

agent.py picks this module when $RIVER_BOARD_AGENT is "codex", or when it is unset and the shell is a Codex session's
(CODEX_SESSION_ID or CODEX_THREAD_ID set). It has the functions agent_claude.py has. Where Codex has nothing to match,
the function says so: no plugin options, no list of installed plugins (so no update dot), no status line command (so
no meters, see METERS_UNAVAILABLE), and no waiter wake (replies come through the hooks instead, REPLIES_THROUGH_HOOKS).
Codex runs a session's commands in a sandbox that keeps them from the board's server: see SANDBOX_WAYS.
Every fact used here is in docs/agents/codex.md with its source, and with what a try of Codex 0.180.0 showed.
"""

import json
import os
import re
import shlex
import shutil
from pathlib import Path

import agent_claude
import board_platform
import board_trust

NAME = "codex"
DISPLAY_NAME = "Codex"
SHORT_NAME = "Codex"
LETTERS = "Cx"
RUNS_FROM_CLONE = True      # no plugin system: init connects the clone it runs from
BOARD_COMMAND = "$river-board open"   # what the person types to open a board
FIRST_STEPS = ('start codex in this folder, press Enter at "Folder access", choose "Trust all and continue" at "Hooks need review" '
               "(river-board has three hooks), and type " + BOARD_COMMAND)
INSTALL_HINT = "Install the Codex CLI (see https://developers.openai.com/codex), then run init again."
# Codex documents no way to wake an idle session when a background command ends, so the board's waiter is not used: the board
# runs a turn itself (DRIVE_COMMAND). In a session the person types in, the Stop hook hands waiting replies back as the next prompt, and
# the UserPromptSubmit hook adds them as context.
REPLIES_THROUGH_HOOKS = True
STOP_CONTINUES = True    # a Stop hook's {"decision": "block"} continues the session with the replies
HOOKS_TRUST_HINT = 'Codex asks at its start: "Hooks need review". If you passed that by, type /hooks in Codex and press t to trust them.'
METERS_UNAVAILABLE = ("The board's meters are not available on Codex: its status line is a list of built-in items and "
                      "runs no command, so nothing can feed the board. Everything else works without them.")
SKILL_NAME = "river-board"
SESSION_NAME = "codex"             # the session name board.py works as in a Codex shell (board.agent_session)
WAS_THE_HOME_SESSION = True         # until 0.50.0 it had no name of its own: see board.was_home
SESSION_VARIABLE = "RIVER_BOARD_SESSION_ID"
SHELL_REACHES_BOARD = False        # the sandbox, see SANDBOX_WAYS: in a turn the board runs, no word of ours names a command of the board
# Said where the sandbox is met. The board changes neither: both give Codex's commands more than they have.
SANDBOX_WAYS = ("Two ways, and you choose: let Codex run board.py outside its sandbox when it asks, or start it with "
                "codex -c sandbox_workspace_write.network_access=true, which opens the whole network to every command of that session.")


def in_session():
    """True in the shell of a Codex session: Codex sets CODEX_SESSION_ID and CODEX_THREAD_ID for the commands it runs."""
    return bool(os.environ.get("CODEX_SESSION_ID") or os.environ.get("CODEX_THREAD_ID"))


def session_id():
    """The Codex session id of the session's shell commands, the same id the hooks receive as session_id, or ""."""
    return os.environ.get("CODEX_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or ""


WITH_A_VALUE = {"-c", "--config", "-m", "--model", "-p", "--profile", "-C", "--cd", "-s", "--sandbox", "-a", "--ask-for-approval", "-i", "--image", "--add-dir"}   # options of codex whose value is the next word
NO_SESSION = {"exec", "e", "app-server", "exec-server", "mcp-server", "remote-control"}  # its commands that run on without a person at them


def is_session(words):
    """Whether this command line is Codex as the person types in it. "Find running sessions" asks this of every program."""
    return Path(words[0]).name == NAME and agent_claude.before_the_prompt(words[1:], WITH_A_VALUE)[1] not in NO_SESSION


def sandbox_blocks():
    """Why board.py cannot reach the board's server from here, with what the person can do, or "": Codex's sandbox lets a
    command neither connect to 127.0.0.1 nor listen there, and says so in this variable."""
    if not os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED"):
        return ""
    return "Codex's sandbox keeps this command from the board's server, which may well be running. " + SANDBOX_WAYS


def resume_command(conversation_id, folder=None):
    """The command that opens the session again in a terminal."""
    command = "codex resume " + conversation_id
    if not folder:
        return command
    return 'cd /d "' + folder + '" && ' + command if board_platform.windows() else "cd " + shlex.quote(folder) + " && " + command


def project_dir():
    """Codex names no project folder for hooks: they run in the session's folder, which the payload gives as cwd."""
    return None


def plugin_option(name):
    """Codex has no plugin options: every option counts as not given."""
    return ""


def river_board_folder():
    """river-board's own folder: the same one as on Claude Code, so the registry of boards and the update check's files
    are one per machine whichever agent a session runs."""
    return Path.home() / ".claude" / "river-board"


def codex_home():
    """Codex's folder: $CODEX_HOME, else ~/.codex."""
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def hooks_path():
    """The person's Codex hooks file, where `board.py init` adds river-board's hooks."""
    return codex_home() / "hooks.json"


def skills_folder(project=None):
    """The folder Codex reads the person's skills from, or those of a project."""
    return (Path.home() if project is None else Path(project)) / ".agents" / "skills"


def settings_path():
    """No settings file for the meters on Codex (see METERS_UNAVAILABLE)."""
    return None


def project_settings_paths(project):
    return []


def installs(project):
    """Codex keeps no list of installed plugins that river-board can read: no update dot, no What's new marks."""
    return []


def published_source(marketplace):
    return None


# The hooks' input. Every Codex command hook gets {session_id, transcript_path, cwd, hook_event_name, model} on stdin;
# Stop adds turn_id, stop_hook_active and last_assistant_message.

def hook_session(hook):
    """The session id and the folder of a hook's input: Codex runs hooks in the session's folder and gives it as cwd."""
    return str(hook.get("session_id") or ""), Path(hook.get("cwd") or ".")


READ_MAX = 20 * 1024 * 1024   # bytes read back from the end of a rollout file at most


def rollout_tail(path):
    """The rollout file's last READ_MAX bytes as lines, last first. The first line, cut by the limit, is left out when
    the file is longer. A file that cannot be read, or a compressed one, gives no lines."""
    if not isinstance(path, str) or path.endswith(".zst"):
        return []
    try:
        with open(path, "rb") as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(0, size - READ_MAX))
            lines = file.read().decode("utf-8", errors="replace").split("\n")
    except OSError:
        return []
    if size > READ_MAX:
        lines = lines[1:]
    return list(reversed(lines))


def message_in(event):
    """The agent's message in a rollout event, or None: an `item_completed` with an AgentMessage item, or before Codex 0.180 an
    `agent_message`."""
    if event.get("type") == "agent_message":
        return event.get("message")
    item = event.get("item") if event.get("type") == "item_completed" else None
    if not isinstance(item, dict) or item.get("type") != "AgentMessage":
        return None
    return "".join(part["text"] for part in item.get("content") or [] if isinstance(part, dict) and isinstance(part.get("text"), str))


def turn_from_hook(hook):
    """The start time of the turn that just ended (None when it is not found) and the text Codex wrote in it. The
    rollout file the Stop hook's input names holds one {timestamp, type, payload} object per line; a turn starts at an
    event_msg `task_started` (or `turn_started`) with the hook's turn_id, and the messages after it (message_in) are to the
    person, those of a turn the Stop hook continued included. The hook's last_assistant_message is added when the text does not hold it, and is the whole
    text when the rollout cannot be read (its format is not a stable interface)."""
    turn_id, texts, start = hook.get("turn_id"), [], None
    for line in rollout_tail(hook.get("transcript_path")):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        payload = record.get("payload") if isinstance(record, dict) and record.get("type") == "event_msg" else None
        if not isinstance(payload, dict):
            continue
        message = message_in(payload)
        if isinstance(message, str):
            texts.append(message)
        elif payload.get("type") in ("task_started", "turn_started"):
            if not turn_id or payload.get("turn_id") == turn_id:
                start = record.get("timestamp")
            else:
                texts = []  # the start of another turn: the rollout is not this turn's, keep only the hook's message
            break
    text = agent_claude.BETWEEN_MESSAGES.join(t for t in reversed(texts) if t.strip())
    last = hook.get("last_assistant_message")
    if isinstance(last, str) and last.strip() and last.strip() not in text:
        text = (text + agent_claude.BETWEEN_MESSAGES + last).strip() if text else last.strip()
    return (start if isinstance(start, str) else None), text


def conversation_path(sid, folder):
    """The rollout file of a conversation, or None. A compressed one is not read."""
    return next((codex_home() / "sessions").glob("*/*/*/rollout-*-" + sid + ".jsonl"), None)


def conversation_parts(record):
    """What a line of the rollout says to the Chat tab's position Session, as agent_claude.conversation_parts gives it. The commands and files stand in
    the file as items since Codex 0.180. An older file has the messages alone."""
    event = record.get("payload") if record.get("type") == "event_msg" else None
    if not isinstance(event, dict):
        return []
    if event.get("type") in ("task_started", "turn_started"):
        return [{"kind": "turn", "id": str(event.get("turn_id") or record.get("timestamp"))}]
    message = message_in(event)
    if isinstance(message, str):
        return [{"kind": "text", "text": message}] if message.strip() else []
    if event.get("type") == "user_message":
        return [{"kind": "you", "text": str(event.get("message") or ""), "images": 0}]
    item = event.get("item") if event.get("type") == "item_completed" and isinstance(event.get("item"), dict) else {}
    kind = item.get("type")
    if kind == "UserMessage":
        parts = [part for part in item.get("content") or [] if isinstance(part, dict)]
        return [{"kind": "you", "text": "\n\n".join(str(part["text"]) for part in parts if part.get("text")), "images": sum(1 for part in parts if "image" in str(part.get("type")).lower())}]
    if kind == "CommandExecution":
        command = item.get("command")
        words = str(command[-1]) if isinstance(command, list) and command else str(command or "")  # ["/bin/zsh", "-lc", the command]
        return [{"kind": "step", "text": "Ran", "detail": words, "path": False, "command": True, "input": {"command": words}}]
    if kind == "FileChange":
        return [{"kind": "step", "text": "Edited", "detail": str(path), "path": True, "input": {}} for path in item.get("changes") or {}]
    if kind == "McpToolCall":
        return [{"kind": "step", "text": str(item.get("server")) + " - " + str(item.get("tool")), "detail": "", "path": False, "input": {}}]
    if kind == "WebSearch":
        return [{"kind": "step", "text": "Searched", "detail": str(item.get("query") or ""), "path": False, "input": {}}]
    return []


def hook_output(event, text):
    """What a hook prints for Codex to hand `text` to the session, in the documented shapes: SessionStart and
    UserPromptSubmit add it as context; Stop continues the session with it as the next prompt. Nothing for no text."""
    if not text:
        return ""
    if event == "stop":
        return json.dumps({"decision": "block", "reason": text}, ensure_ascii=False)
    names = {"start": "SessionStart", "prompt": "UserPromptSubmit"}
    return json.dumps({"hookSpecificOutput": {"hookEventName": names[event], "additionalContext": text}}, ensure_ascii=False)


# A Claude Code conversation is told at a turn end that its waiter ended, and given its board line at a resume (see
# board_hooks); Codex has no waiter, and its start hook hands the board over every time.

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


# The hooks `board.py init` installs, in hooks.json's documented format. The commands name this plugin's
# board_hooks.py by its absolute path, and pass --agent codex, since a hook's environment has no Codex session id.

HOOK_EVENTS = {"SessionStart": "start", "UserPromptSubmit": "prompt", "Stop": "stop"}
HOOK_TIMEOUT = 10


def hook_command(hooks_script, event):
    return "python3 " + board_platform.quoted_for_hooks(hooks_script) + " " + event + " --agent codex"


def is_ours(handler):
    """A handler river-board installed: its command runs board_hooks.py with --agent codex."""
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and "board_hooks.py" in command and "--agent codex" in command


def groups(events, name):
    """The event's matcher groups; an event whose value is not a list (not a hooks file Codex documents) has none."""
    found = events.get(name, [])
    return found if isinstance(found, list) else []


def not_lists(config):
    """The events in a hooks config whose value is not a list of matcher groups."""
    events = config.get("hooks", {}) if isinstance(config, dict) else {}
    return [name for name, value in events.items() if not isinstance(value, list)] if isinstance(events, dict) else []


def skill_copy(plugin_root):
    """A river-board plugin folder's Codex skill."""
    return Path(plugin_root) / "codex" / "skills" / SKILL_NAME


def is_river_board_skill(folder):
    """A folder that is river-board's Codex skill, of any copy of the plugin: its SKILL.md names the river-board skill.
    A folder that is gone (a plugin copy since moved or removed) counts when its path ends in codex/skills/river-board."""
    folder = Path(folder)
    try:
        head = (folder / "SKILL.md").read_text(encoding="utf-8")[:200]
    except OSError:
        return not folder.exists() and folder.parts[-3:] == ("codex", "skills", SKILL_NAME)
    return head.startswith("---\nname: " + SKILL_NAME + "\n")


def hooks_with_ours(config, hooks_script):
    """The hooks config with river-board's three hooks in it, each in a matcher group of its own, replacing any of
    ours already there (an older plugin path) and keeping every other hook as it is."""
    config = json.loads(json.dumps(config))
    events = config.setdefault("hooks", {})
    for name, event in HOOK_EVENTS.items():
        kept = [group for group in groups(events, name) if not (isinstance(group, dict) and any(is_ours(h) for h in group.get("hooks", [])))]
        kept.append({"hooks": [{"type": "command", "command": hook_command(hooks_script, event), "timeout": HOOK_TIMEOUT}]})
        events[name] = kept
    return config


def hooks_without_ours(config):
    config = json.loads(json.dumps(config))
    events = config.get("hooks", {})
    for name in [name for name in events if isinstance(events[name], list)]:
        events[name] = [group for group in events[name] if not (isinstance(group, dict) and any(is_ours(h) for h in group.get("hooks", [])))]
        if not events[name]:
            del events[name]
    return config


def hooks_check(project, hooks_script):
    """(ok, what was found, the fix) for river-board's hooks in the person's hooks.json and its skill in Codex's
    skills folder. Whether the person trusts the hooks is a line of its own (more_checks)."""
    found = agent_claude.read_json(hooks_path())
    events = found.get("hooks") if isinstance(found, dict) else None
    installed = [name for name in HOOK_EVENTS if isinstance(events, dict) and any(
        is_ours(h) for group in groups(events, name) if isinstance(group, dict) for h in group.get("hooks", []))]
    current = [name for name in installed if any(h.get("command") == hook_command(hooks_script, HOOK_EVENTS[name])
                                                for group in groups(events, name) if isinstance(group, dict) for h in group.get("hooks", []) if isinstance(h, dict))]
    link = skills_folder() / SKILL_NAME
    skill = (link / "SKILL.md").is_file()
    fix = "Run: python3 " + str(Path(hooks_script).with_name("board.py")) + " init --agent codex --yes, then start codex and trust the hooks when it asks."
    if len(installed) < len(HOOK_EVENTS) or not skill:
        missing = [name for name in HOOK_EVENTS if name not in installed] + ([] if skill else ["the " + SKILL_NAME + " skill"])
        return False, "missing in " + str(hooks_path()) + " or " + str(skills_folder()) + ": " + ", ".join(missing), fix
    if len(current) < len(HOOK_EVENTS):
        return False, "the hooks in " + str(hooks_path()) + " run another copy of river-board", fix
    ours = skill_copy(Path(hooks_script).resolve().parent.parent.parent)
    if link.is_symlink() and link.resolve() != ours.resolve():
        return False, "the skill " + str(link) + " links to another copy of river-board (" + os.readlink(link) + ")", fix
    return True, "hooks in " + str(hooks_path()) + " and the skill in " + str(skills_folder() / SKILL_NAME), ""


# Doctor's checks of Codex only. Whether the hooks are trusted is Codex's to say: a short `codex app-server` is asked for it, with no
# conversation and no turn, and only when the person runs the check.

TRUST_WORDS = {"untrusted": "not trusted yet", "modified": "changed since you trusted them, so Codex asks again", "missing": "not read by Codex"}


def ask_codex(method, params, folder):
    """The answer of a `codex app-server` started for this one question, or None when there is none."""
    import app_server_client
    executable = cli_executable()
    if not executable:
        return None
    try:
        return app_server_client.ask_once([executable, "app-server"], str(folder), method, params)
    except (app_server_client.AgentError, app_server_client.AgentGone, OSError):
        return None


def trust_of_hooks(project):
    """{event: "trusted" | "managed" | "untrusted" | "modified" | "missing"} of river-board's three hooks as Codex sees them in this
    folder, or None when it did not say."""
    answer = ask_codex("hooks/list", {"cwds": [str(project)]}, project)
    if answer is None:
        return None
    listed = [hook for entry in answer.get("data") or [] for hook in entry.get("hooks") or [] if is_ours(hook)]
    found = {str(hook.get("eventName")).lower(): str(hook.get("trustStatus")) for hook in listed}
    return {name: found.get(name.lower(), "missing") for name in HOOK_EVENTS}


def trust_line(project):
    installed = agent_claude.read_json(hooks_path())
    if not isinstance(installed, dict) or "board_hooks.py" not in json.dumps(installed):
        return None  # the hooks line says so
    trust = trust_of_hooks(project)
    if trust is None:
        return ("hooktrust", "info", "Codex did not say whether river-board's hooks are trusted", HOOKS_TRUST_HINT)
    waiting = {name: state for name, state in trust.items() if state not in ("trusted", "managed")}
    if not waiting:
        return ("hooktrust", "ok", "you trust river-board's three hooks", "")
    return ("hooktrust", "problem", "Codex does not run these hooks: " + ", ".join(name + " (" + TRUST_WORDS.get(state, state) + ")" for name, state in waiting.items()), HOOKS_TRUST_HINT)


def more_checks(project):
    """Doctor's lines that only Codex has, as (check, state, detail, fix)."""
    sandbox = ("sandbox", "info", "in a session you type in, Codex's sandbox keeps board.py from the board's server. " + SANDBOX_WAYS, "")
    return [found for found in (trust_line(project), sandbox) if found]


# The board can run Codex's turns itself (board_driver.py), over the app server Codex has for programs. app_server_client.py makes of its
# messages what the driver knows. The conversation belongs to one program at a time: Codex refuses a second one.

DRIVE_COMMAND = ["app-server"]
DRIVE_HANDS_OVER = True             # the replies come with the prompt, so no hook has to be trusted for that (board_handover.py)
DRIVE_HAD_SWITCH = True             # until 0.50.0 the board did not run it: see board_driver.Driver.since_of
DRIVE_WARNING = ""
APPROVALS = ("Codex works in its sandbox: there it changes files in this folder and runs commands without a question. It asks you for what the sandbox does not allow, "
             "such as the network or a file elsewhere. Your own Codex settings can make both narrower. That it never asks, has no sandbox or has the network open does not count here.")
DRIVE_ABOUT = "What you write on a card starts Codex. Each turn uses up some of your plan's limits. " + APPROVALS
DRIVE_INFO = DRIVE_ABOUT
DRIVE_SPENDS = "uses up some of your plan's limits"
DRIVE_ALONE = []                    # no option of its own: "never ask" would refuse what the sandbox does not allow, and "no sandbox" is more than was asked for
DRIVE_ALONE_SETTING = "codexWithoutAsking"   # its switch in meta/settings
DRIVE_ALONE_BOARD_ALLOWS = True     # the board answers each request with the option that allows it once (board_allow.py)
DRIVE_FOR_THE_PAGE = {"alone": DRIVE_ALONE_SETTING, "overview": False}
DRIVE_REQUEST_KEYS = {"reason"}     # what its requests may hold beside the usual: why it wants it, which the person sees
DRIVE_ONLY_ITS_NAME = True          # the board runs it for its own session, and the home session only where that was always its (board_home.py)
DRIVE_WHY = "Codex asks for what its sandbox does not allow, such as the network or a file outside this folder."
DRIVE_WHY_ALONE = ("Codex works without asking here. The board still asks you about a request it does not know whole, about what you did not allow before, "
                   "and for the rest of a turn in which you said no.")
DRIVE_ALLOW = ""                    # what its "always" lets through later is not plain, so the board does not offer it
DRIVE_MODE = None
DRIVE_FORM_FIELDS = True            # each question is a field of the form, with the question as its title
DRIVE_ENDS_WITH_TURN = True         # so that the person can open the conversation in a terminal
DRIVE_DENIED = None                 # it goes on by itself after a Deny
DRIVE_HIDES = ("CODEX_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SANDBOX")   # of a session that the board's server may have been started from
DRIVE_MIN_VERSION = (0, 180)        # the oldest one tried
DRIVE_UPDATE = "codex update"
DRIVE_UPDATE_WORDS = "The board runs Codex from 0.180 on, the oldest version it was tried with. To update it, in a terminal: " + DRIVE_UPDATE
DRIVE_SIGN_IN = "codex login"
DRIVE_BUSY = re.compile(r"already has an active writer")
DRIVE_QUOTA = re.compile(r"^Its usage limit is reached")   # as app_server_client.error_of begins such an error, by its kind and not by Codex's words
DRIVE_BUSY_LINE = "Codex's conversation is open in another window"
DRIVE_BUSY_DO = "Close it there"
DRIVE_BUSY_HOLD = ("Codex's conversation is open in another window", "It has been open there for {minutes} minutes, so what you wrote still waits. Codex lets only one "
                   "window work with a conversation. Close it there, then choose Try again.")


def error_words(text):
    """An error in Codex's own words: the board says by itself that the limit is reached."""
    return text.replace("Its usage limit is reached. ", "", 1)


def drive_client():
    import app_server_client
    return app_server_client.AppServerClient


def version_of(text):
    found = re.search(r"(\d+)\.(\d+)", text or "")
    return (int(found.group(1)), int(found.group(2))) if found else None


def drive_problem():
    """Why the board cannot run the Codex on this machine, in words for the page, or "" when it can."""
    import board_doctor
    executable = cli_executable()
    if not executable:
        return "The board does not find the codex command. " + INSTALL_HINT.split(", then")[0] + "."
    version = version_of(board_doctor.agent_version(executable))
    if version is None:
        return "The board could not read Codex's version. Look at what codex --version says in a terminal"
    return DRIVE_UPDATE_WORDS if version < DRIVE_MIN_VERSION else ""


def handed_text(output):
    """The text in what a hook printed for Codex (hook_output), or ""."""
    said = json.loads(output) if output.strip() else {}
    return str((said.get("hookSpecificOutput") or {}).get("additionalContext") or "")


def trust_target(folder):
    """What Codex notes as trusted when it takes this folder for trusted: the whole git checkout it is in, for a worktree the repository
    that belongs to, and without git the folder itself. A submodule counts for itself."""
    folder = Path(folder).resolve()
    for place in [folder, *folder.parents]:
        git = place / ".git"
        if not git.exists():
            continue
        named = git.read_text(encoding="utf-8", errors="replace").partition("gitdir:")[2].strip() if git.is_file() else ""
        kept = (place / named).resolve() if named else git   # of a worktree <repository>/.git/worktrees/<name>
        return kept.parents[2] if kept.parent.name == "worktrees" and kept.parents[1].name == ".git" else place
    return folder


def holds_the_home_folder(target):
    """A yes there would count for everything the person has."""
    home = Path.home().resolve()
    return target == home or target in home.parents


def folder_question(target):
    """What the person has to know before their yes, by what Codex does with it (trust_target)."""
    noted = (target / ".git").exists() or (target / ".codex").exists()
    return ("Codex has no decision of yours for this folder yet. With your yes it changes files in the project and runs commands in its sandbox"
            + (", and it notes the whole folder above, with everything in it, as trusted: that counts in the terminal too, where it then follows the folder's own Codex settings and hooks."
               if noted else ". The board notes your yes, and Codex notes nothing.") + " Until then nothing starts.")


FOLDER_TOO_WIDE = ("Codex would trust this whole folder, and it is your home folder or holds it, so the board does not offer that. Give the project a git repository "
                   "of its own (git init in its folder), or open the board in a folder that has one. Then choose Try again.")


def folder_place(client, folder, allowed):
    """What a conversation in this folder is opened with, beside the folder, or None when the person has to be asked first: a
    conversation that may write notes the folder as trusted in Codex's settings, without a question. `allowed` is their yes on the
    board. All of it is named each time, since a conversation keeps what was chosen for it in a terminal, such as to never ask."""
    config = client.call("config/read", {"cwd": str(folder)}, 30).get("config") or {}
    projects = config.get("projects") if isinstance(config.get("projects"), dict) else {}
    decided = {str(Path(path).resolve()): entry["trust_level"] for path, entry in projects.items() if isinstance(entry, dict) and entry.get("trust_level")}
    level = next((decided[place] for place in (str(Path(folder).resolve()), str(trust_target(folder))) if place in decided), None)
    if level is None and not allowed:
        return None
    return dict(sandbox_in(config, folder), approvalPolicy=policy_in(config, level))


def policy_in(config, level):
    """Codex asks for what its sandbox does not allow, or for more where the person's settings, or their word on the folder, say so. Never less, so
    that "never" in the settings is no way around the person. What the board does not know is taken for the one that asks most."""
    known = config.get("approval_policy") in (None, "on-request", "on-failure", "never") and level in (None, "trusted")
    return "on-request" if known else "untrusted"


def sandbox_in(config, folder):
    """The sandbox by the person's settings, but never none, and never with the network: a command could give the board an answer to its own request
    there (app_server_client.CLOSED). {sandbox, sandboxRoots}, the second the folders their settings add to it. There are two ways to set it, and the
    narrower counts. What the board does not know gives the one that can only read."""
    more = config.get("sandbox_workspace_write") or {}
    writes = config.get("sandbox_mode") in (None, "workspace-write", "danger-full-access") and config.get("default_permissions") in (None, ":workspace", ":danger-full-access")
    if not writes or not isinstance(more, dict) or set(more) - {"network_access", "writable_roots", "exclude_tmpdir_env_var", "exclude_slash_tmp"}:
        return {"sandbox": "read-only", "sandboxRoots": []}
    roots = list(more.get("writable_roots") or [])
    if any(board_trust.is_within(root) for root in [folder] + roots):
        return {"sandbox": "read-only", "sandboxRoots": []}   # it could write there what the person allowed
    return {"sandbox": "workspace-write", "sandboxRoots": roots}


def rate_limits(folder):
    """How much of the plan's limits is used: [{name, usedPercent, minutes, resetsAt}], the short window first, or None when Codex does
    not say, as for an API key. For the meters. It starts a short process, so not for a loop of seconds."""
    answer = ask_codex("account/rateLimits/read", {}, folder)
    limits = (answer or {}).get("rateLimits") or {}
    windows = [(name, limits[name]) for name in ("primary", "secondary") if isinstance(limits.get(name), dict)]
    return [{"name": name, "usedPercent": window.get("usedPercent"), "minutes": window.get("windowDurationMins"), "resetsAt": window.get("resetsAt")} for name, window in windows] or None


LIMITS, LIMITS_NOTE = rate_limits, "ChatGPT plan"     # its row in the usage panel (board_usage.py)


# Codex has no tool that pushes to the person's phone, so the skill's "Phone push" is skipped there.
PUSH_TOOL = None


def phone_push(project):
    """Codex has no phone push setting river-board can read."""
    return None


def cli_executable():
    """The `codex` command's path, or None."""
    return shutil.which("codex")


# Explain: Codex's headless mode is not wired up yet (docs/agents/codex.md, Headless mode), so a Codex board explains
# with Claude Code's `claude` command when it is installed, and says it is not found otherwise.

explain_executable = agent_claude.explain_executable
explain_command = agent_claude.explain_command
explain_environment = agent_claude.explain_environment


# River Board's start page (board_start.py).

SIGN_IN_COMMAND = "codex login"
SHELL_NAMES = ("CODEX_HOME",)     # variables that say where its folders are, which an icon's program has to ask the login shell for


def signed_in():
    """True or False by `codex login status`, or None when Codex does not say. It fails for other reasons too, such as settings it cannot
    read, so only its words "Not logged in" mean False. They are looked for and not kept. It says them too where a provider of the person's own
    needs no login, so no start hangs on it: app_server_client.check_signed_in knows better, before each turn."""
    return agent_claude.signed_in_by([cli_executable() or "codex", "login", "status"], "not logged in", DRIVE_HIDES)
