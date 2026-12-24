"""`board.py init --agent antigravity`: river-board's part for Antigravity, in one project (see board_init.py for the others).

It writes the plugin folder .agents/plugins/river-board/ in the project: plugin.json, hooks.json with the three hooks, and the
Antigravity variant of the skill (antigravity/ in this plugin), copied. Antigravity loads it by itself in that folder, so nothing
is written in the person's home folder. The files name this machine's folders, so in a git repository init keeps them out of
git, with a line in .git/info/exclude. It prints each change first and makes it only with --yes; a folder of that name that is
not river-board's is left alone. --undo (also only with --yes) removes the files and the folders init made. The line for git stays, which does no harm."""

import json
from pathlib import Path

import agent_antigravity as adapter
import board_doctor
import board_git
import board_platform

NAME = adapter.DISPLAY_NAME
UNDO_FILE = "river-board-init.json"   # in the plugin folder: the folders above it that init made
IGNORED = ".agents/plugins/" + adapter.PLUGIN_NAME + "/"


def plan(project):
    """(the plugin folder, {path in it: bytes now or None}, {path: bytes init writes}, a problem or "")."""
    import board_init
    folder, wanted = adapter.plugin_folder(project), adapter.plugin_files(board_doctor.HOOKS_SCRIPT)
    before = {name: board_init.read_bytes(folder / name) for name in wanted}
    if folder.is_symlink() or (folder.exists() and not is_ours(folder) and (not folder.is_dir() or any(folder.iterdir()))):
        return folder, before, wanted, str(folder) + " exists and is not river-board's plugin folder. Move it away, then run init again. Nothing was changed."
    return folder, before, wanted, ""


def is_ours(folder):
    """river-board's plugin folder, or what an init that was broken off left of it: UNDO_FILE and no plugin.json yet."""
    return adapter.is_river_board_plugin(folder) or ((folder / UNDO_FILE).is_file() and not (folder / "plugin.json").exists())


def connect(project, yes):
    import board_init
    folder, before, wanted, problem = plan(project)
    if problem:
        print(NAME + ": " + problem)
        return False
    print(NAME + ": " + adapter.DRIVE_WARNING)
    changed = [name for name in wanted if before[name] != wanted[name]]
    if not changed:
        print("river-board's plugin is in place already (" + str(folder) + ").")
        return True
    print("init makes these changes, for this project only.")
    for name in changed:
        board_init.show_file_change(folder / name, before[name], wanted[name])
    if not yes:
        print("Nothing changed. To make these changes, run: " + adapter.init_command(project, board_doctor.HOOKS_SCRIPT))
        return False

    if not is_ours(folder):
        made = [str(path.relative_to(project)) for path in board_init.missing_parents(folder)]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / UNDO_FILE).write_text(json.dumps({"folders": made}, indent=2) + "\n", encoding="utf-8")
    for name in sorted(changed, key="plugin.json".__eq__):  # last the one by which Antigravity knows a plugin
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(wanted[name])
        board_platform.replace(temporary, path)
    try:
        board_git.exclude(project, IGNORED)
    except OSError as error:
        print("It could not be kept out of git: " + str(error) + ". Do not commit " + IGNORED)
    print("Done. A session of Antigravity that is already open has it after a restart.")
    print("Undo with: " + adapter.init_command(project, board_doctor.HOOKS_SCRIPT).replace(" init ", " init --undo "))
    return True


def has_undo(project):
    folder = adapter.plugin_folder(project)
    return folder.is_dir() and not folder.is_symlink() and is_ours(folder)


def undo(project, yes):
    import board_init
    folder = adapter.plugin_folder(project)
    if not has_undo(project):
        print(NAME + ": init has nothing to undo (no river-board plugin in " + str(folder) + ").")
        return False
    print(NAME + ": --undo removes river-board's plugin folder " + str(folder) + ".")
    if not yes:
        print("Nothing changed. Run init --undo --agent " + adapter.NAME + " --yes in this project to make these changes.")
        return False
    try:
        made = json.loads((folder / UNDO_FILE).read_text(encoding="utf-8")).get("folders", [])
    except (OSError, ValueError, AttributeError):
        made = []
    for name in list(adapter.plugin_files(board_doctor.HOOKS_SCRIPT)) + [UNDO_FILE]:
        (folder / name).unlink(missing_ok=True)
        (folder / (name + ".tmp")).unlink(missing_ok=True)
    for inner in ("skills/board", "skills"):
        board_init.remove_empty(folder / inner)
    if not board_init.remove_empty(folder):
        print("Left " + str(folder) + " in place: it holds files init did not write.")
    for path in reversed(made):
        board_init.remove_empty(Path(project) / path)
    print("Done.")
    return True
