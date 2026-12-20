"""`board.py init`: connects the coding agents installed on this machine to river-board, then runs doctor.

It finds the agents whose command is on PATH (claude, codex) and connects the one --agent names (claude, codex or all),
or, with no --agent, the only one found, or the one the person picks when it can ask.

- Claude Code: the plugin system owns river-board's hooks and skill, so init only says the install command.
- Codex: init adds river-board's three hooks (SessionStart, UserPromptSubmit, Stop: agent_codex.HOOK_EVENTS) to the
  person's Codex hooks file (agent_codex.hooks_path(), see docs/agents/codex.md), and links
  the Codex variant of the skill (codex/skills/river-board in this plugin) into Codex's skills folder
  (~/.agents/skills/river-board); a link there to another copy of river-board (a plugin since moved or updated) is
  replaced. It prints each change first, as a diff, and makes it only with --yes. It keeps what it found before its
  first run in undo_folder(), so --undo (also only with --yes) puts the hooks file back byte for byte, puts back or
  removes the link and removes any folder it made. When the hooks file was changed since init last wrote it, --undo
  removes only river-board's hooks.
"""

import difflib
import json
import os
import sys
from pathlib import Path

import agent
import board_doctor

AGENTS = agent.AGENTS
agent_claude, agent_codex = AGENTS["claude"], AGENTS["codex"]
PLUGIN_ROOT = Path(__file__).resolve().parent.parent.parent
CODEX_SKILL = PLUGIN_ROOT / "codex" / "skills" / agent_codex.SKILL_NAME


def undo_folder():
    return agent_codex.codex_home() / "river-board-init"


def read_bytes(path):
    return path.read_bytes() if path.is_file() else None


def diff(path, before, after):
    """A unified diff of a text file's change, `before` None for a new file."""
    old = (before or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    new = after.decode("utf-8", errors="replace").splitlines(keepends=True)
    return "".join(difflib.unified_diff(old, new, "/dev/null" if before is None else str(path), str(path)))


def hooks_text(config):
    return (json.dumps(config, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def missing_parents(path):
    """The folders above `path` that do not exist yet, outermost first."""
    missing = []
    for folder in path.parents:
        if folder.exists():
            break
        missing.append(folder)
    return list(reversed(missing))


# Choosing the agents.

def installed():
    return [name for name, adapter in AGENTS.items() if adapter.cli_executable()]


def chosen(found, given):
    """The agents to connect: --agent's choice among those found, the only one found, or the person's answer."""
    if given == "all":
        return found
    if given:
        return [given] if given in found else []
    if len(found) == 1:
        return found
    if not sys.stdin.isatty():
        print("Found " + " and ".join(found) + ". Say which to connect with --agent claude, --agent codex or --agent all.")
        return []
    try:
        answer = input("Connect which agent? [" + "/".join(found) + "/all] ").strip().lower()
    except EOFError:
        return []
    return found if answer == "all" else [answer] if answer in found else []


# Claude Code.

def connect_claude(project):
    ok, detail, _ = agent_claude.hooks_check(project, board_doctor.HOOKS_SCRIPT)
    print("Claude Code: the plugin system installs river-board, with its hooks and skill; init changes nothing for it.")
    if ok:
        print("  Installed: " + detail + ".")
    else:
        print("  Install it with: " + agent_claude.INSTALL_COMMAND)
        print("  A session that was already running loads it with /reload-plugins.")


# Codex.

def codex_plan():
    """(hooks path, its bytes now or None, the bytes init would write, the link, the link's target, a problem or "")."""
    path = agent_codex.hooks_path()
    before = read_bytes(path)
    try:
        config = json.loads(before) if before is not None else {}
    except ValueError:
        config = None
    if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
        return path, before, None, None, None, str(path) + " is not a hooks file init can read (a JSON object with a \"hooks\" object). Nothing was changed."
    odd = agent_codex.not_lists(config)
    if odd:
        return path, before, None, None, None, (str(path) + ": the value of " + ", ".join(odd) + " under \"hooks\" is not a list of matcher groups, "
                                                "as Codex's hooks file has. Fix it by hand, then run init again. Nothing was changed.")
    after = hooks_text(agent_codex.hooks_with_ours(config, board_doctor.HOOKS_SCRIPT))
    link = agent_codex.skills_folder() / agent_codex.SKILL_NAME
    if (link.exists() or link.is_symlink()) and not river_board_link(link):
        return path, before, after, link, CODEX_SKILL, str(link) + " exists and is not a link to river-board's skill. Move it away, then run init again. Nothing was changed."
    return path, before, after, link, CODEX_SKILL, ""


def river_board_link(link):
    """A link to the Codex skill of this or another copy of river-board."""
    return link.is_symlink() and agent_codex.is_river_board_skill(Path(link.parent, os.readlink(link)))


def connect_codex(yes):
    path, before, after, link, target, problem = codex_plan()
    if problem:
        print("Codex: " + problem)
        return False
    old_target = os.readlink(link) if link.is_symlink() else None
    link_needed = old_target is None or Path(old_target) != CODEX_SKILL
    if before == after and not link_needed:
        print("Codex: river-board's hooks and skill are in place already (" + str(path) + ", " + str(link) + ").")
        return True
    print("Codex: init makes these changes.")
    if before != after:
        print(diff(path, before, after), end="")
    if old_target is not None and link_needed:
        print("- link " + str(link) + " -> " + old_target)
    if link_needed:
        print("+ link " + str(link) + " -> " + str(target))
    if not yes:
        print("Nothing changed. Run init --agent codex --yes to make these changes.")
        return False
    # The first run's record keeps what was there before it; a later run only adds what it changes first.
    made = [str(folder) for folder in missing_parents(path) + missing_parents(link)]
    keep = undo_folder()
    try:
        record = json.loads((keep / "undo.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {"hooks": str(path), "existed": before is not None, "link": None, "linkBefore": None, "folders": []}
        keep.mkdir(parents=True, exist_ok=True)
        if before is not None:
            (keep / "hooks.json.before").write_bytes(before)
    record["written"] = after.decode("utf-8")
    if link_needed and record.get("link") is None:
        record["link"], record["linkBefore"] = str(link), old_target
    record["folders"] += [folder for folder in made if folder not in record["folders"]]
    (keep / "undo.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if before != after:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(after)
    if link_needed:
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to(target, target_is_directory=True)
    print("Done. In Codex, type /hooks and trust river-board's three hooks: Codex runs a hook only once it is trusted.")
    print("Undo with: init --undo --yes")
    return True


def undo_codex(yes):
    keep = undo_folder()
    try:
        record = json.loads((keep / "undo.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("Codex: init has nothing to undo (no " + str(keep / "undo.json") + ").")
        return False
    path, link = Path(record["hooks"]), Path(record["link"]) if record.get("link") else None
    now = read_bytes(path)
    if now is not None and now.decode("utf-8", errors="replace") != record["written"]:
        try:
            config = json.loads(now)
        except ValueError:
            config = None
        if not isinstance(config, dict):
            print("Codex: " + str(path) + " was changed since init and does not read as a JSON object. Nothing was changed.")
            return False
        after = hooks_text(agent_codex.hooks_without_ours(config))
        print("Codex: " + str(path) + " was changed since init, so only river-board's hooks are taken out of it.")
    else:
        after = read_bytes(keep / "hooks.json.before") if record["existed"] else None
        print("Codex: --undo puts " + str(path) + " back as it was before init" + ("" if record["existed"] else " (it did not exist: it is removed)") + ".")
    if after is not None and after != now:
        print(diff(path, now, after), end="")
    owned_link = link is not None and river_board_link(link)
    link_before = record.get("linkBefore")
    if owned_link:
        print("- link " + str(link))
        if link_before:
            print("+ link " + str(link) + " -> " + link_before)
    if not yes:
        print("Nothing changed. Run init --undo --yes to make these changes.")
        return False
    if after is None:
        path.unlink(missing_ok=True)
    elif after != now:
        path.write_bytes(after)
    if owned_link:
        link.unlink()
        if link_before:
            link.symlink_to(link_before, target_is_directory=True)
    (keep / "undo.json").unlink()
    (keep / "hooks.json.before").unlink(missing_ok=True)
    for folder in [keep] + list(reversed([Path(f) for f in record.get("folders", [])])):
        try:
            folder.rmdir()  # only an empty folder init made
        except OSError:
            pass
    print("Done.")
    return True


def init(project, given, yes, undo, doctor):
    """Returns the exit code: 1 when no agent was found or none was chosen, else 0. `doctor(adapter)` runs doctor for
    an agent that was connected."""
    if undo:
        return 0 if undo_codex(yes) else 1
    found = installed()
    if not found:
        print("No coding agent found on PATH: neither claude (Claude Code) nor codex (Codex).")
        print(agent_claude.INSTALL_HINT)
        print(agent_codex.INSTALL_HINT)
        return 1
    print("Found: " + ", ".join(AGENTS[name].DISPLAY_NAME + " (" + AGENTS[name].cli_executable() + ")" for name in found) + ".")
    names = chosen(found, given)
    if not names:
        if given and given != "all":
            print(AGENTS[given].DISPLAY_NAME + " is not installed here: its command is not on PATH.")
        return 1
    for name in names:
        print("")
        connected = connect_claude(project) if name == "claude" else connect_codex(yes)
        if name == "claude" or connected:
            print("")
            print("doctor for " + AGENTS[name].DISPLAY_NAME + ":")
            doctor(AGENTS[name])
    return 0
