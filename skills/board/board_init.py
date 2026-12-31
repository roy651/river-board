"""`board.py init`: connects the coding agents installed on this machine to river-board, then runs doctor.

It finds the agents whose command is on PATH (claude, codex, bob, agy) and connects the one --agent names (claude, codex,
bob, antigravity or all), or, with no --agent, the only one found, or the one the person picks when it can ask.

- Claude Code: the plugin system owns river-board's hooks and skill, so init only says the install command.
- Codex: init adds river-board's three hooks (SessionStart, UserPromptSubmit, Stop: agent_codex.HOOK_EVENTS) to the
  person's Codex hooks file (agent_codex.hooks_path(), see docs/agents/codex.md), and links
  the Codex variant of the skill (codex/skills/river-board in this plugin) into Codex's skills folder
  (~/.agents/skills/river-board); a link there to another copy of river-board (a plugin since moved or updated) is
  replaced. It prints each change first, as a diff, and makes it only with --yes. It keeps what it found before its
  first run in undo_folder(), so --undo (also only with --yes) puts the hooks file back byte for byte, puts back or
  removes the link and removes any folder it made. When the hooks file was changed since init last wrote it, --undo
  removes only river-board's hooks.
- IBM Bob: init writes river-board's plugin folder in Bob's plugins folder (agent_bob.plugin_folder): plugin.json,
  hooks/hooks.json with the four hooks, and the Bob variant of the skill (bob/skills/board in this plugin), copied.
  It builds the folder beside Bob's plugins folder and renames it into place, so Bob sees it whole; a Bob session
  already open picks it up after a restart. It prints each change first and makes it only with --yes; a folder of
  that name that is not river-board's is left alone. --undo (also only with --yes) removes the files init wrote, the
  folder, the empty data folder Bob makes for a plugin, and the folders above that init made (kept in UNDO_FILE).
- Antigravity: init writes river-board's plugin folder in the project (board_init_antigravity.py).

--undo works on the agent --agent names only (nothing for claude), else on every agent init has something to undo
for.
"""

import difflib
import json
import os
import re
import shutil
import sys
from pathlib import Path

import agent
import board_doctor
import board_init_antigravity
import board_platform
import board_skills
import board_stats

AGENTS = agent.AGENTS
agent_claude, agent_codex, agent_bob = AGENTS["claude"], AGENTS["codex"], AGENTS["bob"]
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
        print("Found " + " and ".join(found) + ". Say which to connect with " + ", ".join("--agent " + name for name in AGENTS) + " or --agent all.")
        return []
    try:
        answer = input("Connect which agent? [" + "/".join(found) + "/all] ").strip().lower()
    except EOFError:
        return []
    return found if answer == "all" else [answer] if answer in found else []


SLASH = r"(?:/|\\\\)"   # earlier versions wrote a path of Windows with its backslashes, each twice
COPY_NAMED = re.compile(r'(?:"((?:[^"\\]|\\.)*)|\s(/\S*))' + SLASH + "skills" + SLASH + "board" + SLASH + r"board_hooks\.py")   # river-board's folder in a hook's command


def copy_in_use(name):
    """The folder of the river-board copy whose hooks the agent runs now, or None. Not for Claude Code, whose plugin system
    knows it."""
    path = agent_bob.plugin_folder() / "hooks" / "hooks.json" if name == "bob" else agent_codex.hooks_path()
    config = agent_claude.read_json(path)
    events = config.get("hooks") if isinstance(config, dict) else None
    for groups in events.values() if isinstance(events, dict) else []:
        for group in groups if isinstance(groups, list) else []:
            for handler in group.get("hooks") or [] if isinstance(group, dict) else []:
                found = COPY_NAMED.search(handler["command"]) if AGENTS[name].is_ours(handler) else None
                if found:
                    return Path(board_platform.path_in_hook(found.group(1) or found.group(2)))
    return None


def places(name):
    """What init writes for the agent, for the installer's list."""
    return [agent_bob.plugin_folder()] if name == "bob" else [agent_codex.hooks_path(), agent_codex.skills_folder() / agent_codex.SKILL_NAME, undo_folder()]


def put_file(path, data):
    """The person's own file, whole at every moment: written beside it and renamed onto it. A link stays a link."""
    import board
    board.replace_file(path.resolve(), data)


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
        put_file(path, after)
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
        put_file(path, after)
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


# IBM Bob.

UNDO_FILE = "river-board-init.json"   # in the plugin folder: the folders above it that init made


def bob_plan():
    """(the plugin folder, {path in it: bytes now or None}, {path: bytes init writes}, a problem or "")."""
    folder, wanted = agent_bob.plugin_folder(), agent_bob.plugin_files(board_doctor.HOOKS_SCRIPT)
    before = {name: read_bytes(folder / name) for name in wanted}
    if (folder.exists() or folder.is_symlink()) and not (folder.is_dir() and not folder.is_symlink() and agent_bob.is_river_board_plugin(folder)):
        return folder, before, wanted, str(folder) + " exists and is not river-board's plugin folder. Move it away, then run init again. Nothing was changed."
    return folder, before, wanted, ""


def show_file_change(path, before, after):
    """A JSON file's change as a diff; the skill, long and generated, as one line."""
    if path.suffix == ".json":
        print(diff(path, before, after), end="")
    else:
        print(("+ file " if before is None else "~ file ") + str(path) + " (" + str(after.count(b"\n")) + " lines)")


def connect_bob(yes):
    folder, before, wanted, problem = bob_plan()
    if problem:
        print(agent_bob.DISPLAY_NAME + ": " + problem)
        return False
    changed = [name for name in wanted if before[name] != wanted[name]]
    if not changed:
        print(agent_bob.DISPLAY_NAME + ": river-board's plugin is in place already (" + str(folder) + ").")
        return True
    print(agent_bob.DISPLAY_NAME + ": init makes these changes.")
    for name in changed:
        show_file_change(folder / name, before[name], wanted[name])
    if not yes:
        print("Nothing changed. Run init --agent bob --yes to make these changes.")
        return False
    put_plugin_folder(folder, wanted)
    print("Done. IBM Bob loads the plugin folder by itself and runs its hooks only in folders you trust. A Bob session "
          "that is already open picks it up after a restart.")
    print("Undo with: init --undo --agent bob --yes")
    return True


def put_plugin_folder(folder, wanted):
    """Writes the plugin folder whole in a temporary folder beside Bob's plugins folder, then renames it into place.
    Bob notices a plugin folder only when it appears (it watches the plugins folder's entries, not the files inside),
    so the folder must appear with every file in it. An existing folder is copied first (it keeps UNDO_FILE and any
    file of the person's), then swapped out and removed."""
    plugins = folder.parent
    building = plugins.parent / (".river-board-init-" + str(os.getpid()))
    old = plugins.parent / (".river-board-old-" + str(os.getpid()))
    if folder.exists():
        shutil.copytree(folder, building, symlinks=True)
    else:
        made = [str(path) for path in missing_parents(folder)]
        building.mkdir(parents=True)
        (building / UNDO_FILE).write_text(json.dumps({"folders": made}, indent=2) + "\n", encoding="utf-8")
    for name, data in wanted.items():
        (building / name).parent.mkdir(parents=True, exist_ok=True)
        (building / name).write_bytes(data)
    plugins.mkdir(exist_ok=True)
    if folder.exists():
        board_platform.patiently(folder.rename, old)
    board_platform.patiently(building.rename, folder)
    board_platform.remove_tree(old, ignore_errors=True)


def remove_empty(folder):
    try:
        folder.rmdir()
        return True
    except OSError:
        return False


def undo_bob(yes):
    folder = agent_bob.plugin_folder()
    if not (folder.is_dir() and not folder.is_symlink() and agent_bob.is_river_board_plugin(folder)):
        print(agent_bob.DISPLAY_NAME + ": init has nothing to undo (no river-board plugin in " + str(folder) + ").")
        return False
    print(agent_bob.DISPLAY_NAME + ": --undo removes river-board's plugin folder " + str(folder) + ".")
    if not yes:
        print("Nothing changed. Run init --undo --agent bob --yes to make these changes.")
        return False
    try:
        made = json.loads((folder / UNDO_FILE).read_text(encoding="utf-8")).get("folders", [])
    except (OSError, ValueError, AttributeError):
        made = []
    names = list(agent_bob.plugin_files(board_doctor.HOOKS_SCRIPT)) + [UNDO_FILE]
    for name in names:
        board_platform.patiently((folder / name).unlink, missing_ok=True)
    for inner in ("skills/board", "skills", "hooks"):
        remove_empty(folder / inner)
    if not remove_empty(folder):
        print("Left " + str(folder) + " in place: it holds files init did not write.")
    remove_empty(folder.parent / ".data" / folder.name)   # the plugin's data folder, which Bob makes when it reads the hooks
    remove_empty(folder.parent / ".data")
    for path in reversed(made):
        remove_empty(Path(path))
    print("Done.")
    return True


# Init and undo.

def has_undo(name):
    """Whether init has something to undo for the agent."""
    if name == "codex":
        return (undo_folder() / "undo.json").is_file()
    folder = agent_bob.plugin_folder()
    return folder.is_dir() and agent_bob.is_river_board_plugin(folder)


def undo(given, yes, project):
    """Undoes init for the agent --agent names only, else (no --agent, or all) for every agent it has something to undo
    for. Returns the exit code."""
    undoers = {"codex": undo_codex, "bob": undo_bob}
    if given == "antigravity" or (given in (None, "all") and board_init_antigravity.has_undo(project)):
        undoers["antigravity"] = lambda yes: board_init_antigravity.undo(project, yes)
    if given == "claude":
        print("Claude Code: init changes nothing for it, so there is nothing to undo.")
        return 1
    names = [given] if given in undoers else [name for name in undoers if name == "antigravity" or has_undo(name)] or list(undoers)
    done = [undoers[name](yes) for name in names]
    for name, worked in zip(names, done):
        count_init(project, "undo", name, worked)
    stay = board_skills.stay_line()
    if stay and yes:
        print(stay)
    return 0 if all(done) else 1


def count_init(project, action, name, worked):
    board_stats.count(project / ".claude" / "board", "rb.cli.init", action=action, agent=board_stats.agent_name(name), result="ok" if worked else "failed")


def init(project, given, yes, undo_asked, doctor):
    """Returns the exit code: 1 when no agent was found or none was chosen, else 0. `doctor(adapter)` runs doctor for
    an agent that was connected."""
    if undo_asked:
        return undo(given, yes, project)
    found = installed()
    if not found:
        count_init(project, "init", given, False)
        print("No coding agent found on PATH: neither claude (Claude Code), codex (Codex), bob (IBM Bob) nor agy (Antigravity).")
        print(agent_claude.INSTALL_HINT)
        print(agent_codex.INSTALL_HINT)
        print(agent_bob.INSTALL_HINT)
        print(AGENTS["antigravity"].INSTALL_HINT)
        return 1
    print("Found: " + ", ".join(AGENTS[name].DISPLAY_NAME + " (" + AGENTS[name].cli_executable() + ")" for name in found) + ".")
    names = chosen(found, given)
    if not names:
        count_init(project, "init", given, False)
        if given and given != "all":
            print(AGENTS[given].DISPLAY_NAME + " is not installed here: its command is not on PATH.")
        return 1
    for name in names:
        print("")
        connected = {"claude": lambda: connect_claude(project), "codex": lambda: connect_codex(yes), "bob": lambda: connect_bob(yes),
                     "antigravity": lambda: board_init_antigravity.connect(project, yes)}[name]()
        count_init(project, "init", name, name == "claude" or connected)
        if name == "claude" or connected:
            print("")
            print("doctor for " + AGENTS[name].DISPLAY_NAME + ":")
            doctor(AGENTS[name])
    return 0
