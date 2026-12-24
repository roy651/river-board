"""The Codex adapter: everything river-board knows about OpenAI's Codex CLI, and the only module that names it.

agent.py picks this module when $RIVER_BOARD_AGENT is "codex", or when it is unset and the shell is a Codex session's
(CODEX_SESSION_ID or CODEX_THREAD_ID set). It has the functions agent_claude.py has. Where Codex has nothing to match,
the function says so: no plugin options, no list of installed plugins (so no update dot), no status line command (so
no meters, see METERS_UNAVAILABLE), and no waiter wake (replies come through the hooks instead, REPLIES_THROUGH_HOOKS).
Every fact used here is in docs/agents/codex.md with its source, and with what a try of Codex 0.180.0 showed.
"""

import json
import os
import shutil
from pathlib import Path

import agent_claude
import board_platform

NAME = "codex"
DISPLAY_NAME = "Codex"
SHORT_NAME = "Codex"
RUNS_FROM_CLONE = True      # no plugin system: init connects the clone it runs from
BOARD_COMMAND = "$river-board open"   # what the person types to open a board
FIRST_STEPS = "start codex in this folder, type /hooks and trust river-board's three hooks, then type " + BOARD_COMMAND
INSTALL_HINT = "Install the Codex CLI (see https://developers.openai.com/codex), then run init again."
# Codex documents no way to wake an idle session when a background command ends, so the board's waiter is not used.
# The Stop hook hands waiting replies back as the next prompt, and the UserPromptSubmit hook adds them as context.
REPLIES_THROUGH_HOOKS = True
STOP_CONTINUES = True    # a Stop hook's {"decision": "block"} continues the session with the replies
DRIVE_COMMAND = None     # the board does not run this agent's turns (board_driver.py)
HOOKS_TRUST_HINT = "In Codex, check that river-board's hooks are trusted: type /hooks."
METERS_UNAVAILABLE = ("The board's meters are not available on Codex: its status line is a list of built-in items and "
                      "runs no command, so nothing can feed the board. Everything else works without them.")
SKILL_NAME = "river-board"


def in_session():
    """True in the shell of a Codex session: Codex sets CODEX_SESSION_ID and CODEX_THREAD_ID for the commands it runs."""
    return bool(os.environ.get("CODEX_SESSION_ID") or os.environ.get("CODEX_THREAD_ID"))


def session_id():
    """The Codex session id of the session's shell commands, the same id the hooks receive as session_id, or ""."""
    return os.environ.get("CODEX_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or ""


def resume_command(conversation_id, folder=None):
    """No command: docs/agents/codex.md has only the headless `codex exec resume`, and no checked command that opens a
    given session again interactively, so the person resumes it from Codex's own list of sessions."""
    return ""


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


def skills_folder():
    """The folder Codex reads the person's skills from."""
    return Path.home() / ".agents" / "skills"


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
    text = "\n\n".join(t for t in reversed(texts) if t.strip())
    last = hook.get("last_assistant_message")
    if isinstance(last, str) and last.strip() and last.strip() not in text:
        text = (text + "\n\n" + last).strip()
    return (start if isinstance(start, str) else None), text


def hook_output(event, text):
    """What a hook prints for Codex to hand `text` to the session, in the documented shapes: SessionStart and
    UserPromptSubmit add it as context; Stop continues the session with it as the next prompt. Nothing for no text."""
    if not text:
        return ""
    if event == "stop":
        return json.dumps({"decision": "block", "reason": text})
    names = {"start": "SessionStart", "prompt": "UserPromptSubmit"}
    return json.dumps({"hookSpecificOutput": {"hookEventName": names[event], "additionalContext": text}})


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
    skills folder. Whether the person trusted the hooks in /hooks is not documented anywhere a tool can read."""
    found = agent_claude.read_json(hooks_path())
    events = found.get("hooks") if isinstance(found, dict) else None
    installed = [name for name in HOOK_EVENTS if isinstance(events, dict) and any(
        is_ours(h) for group in groups(events, name) if isinstance(group, dict) for h in group.get("hooks", []))]
    current = [name for name in installed if any(h.get("command") == hook_command(hooks_script, HOOK_EVENTS[name])
                                                for group in groups(events, name) if isinstance(group, dict) for h in group.get("hooks", []) if isinstance(h, dict))]
    link = skills_folder() / SKILL_NAME
    skill = (link / "SKILL.md").is_file()
    fix = "Run: python3 " + str(Path(hooks_script).with_name("board.py")) + " init --agent codex --yes, then trust the hooks in Codex with /hooks."
    if len(installed) < len(HOOK_EVENTS) or not skill:
        missing = [name for name in HOOK_EVENTS if name not in installed] + ([] if skill else ["the " + SKILL_NAME + " skill"])
        return False, "missing in " + str(hooks_path()) + " or " + str(skills_folder()) + ": " + ", ".join(missing), fix
    if len(current) < len(HOOK_EVENTS):
        return False, "the hooks in " + str(hooks_path()) + " run another copy of river-board", fix
    ours = skill_copy(Path(hooks_script).resolve().parent.parent.parent)
    if link.is_symlink() and link.resolve() != ours.resolve():
        return False, "the skill " + str(link) + " links to another copy of river-board (" + os.readlink(link) + ")", fix
    return True, "hooks in " + str(hooks_path()) + " and the skill in " + str(skills_folder() / SKILL_NAME) + " (Codex runs the hooks once you trust them in /hooks)", ""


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
    """True or False, or None when Codex does not say: the exit code of `codex login status`, whose words are not read."""
    done = agent_claude.quiet_run([cli_executable() or "codex", "login", "status"])
    return {0: True, 1: False}.get(done.returncode) if done else None
