"""The command `river-board` and River Board's icon, which the installer makes and takes away (board_install.py).

The command is a small shell script in ~/.river-board/bin, with a link to it in ~/.local/bin where that folder is there already or
on PATH. No shell file is edited: where the command is not found yet, the installer says the line to add. Without anything behind
it, it opens the start page (board_start.py). With a command of board.py behind it, it hands that on.

The icon runs the same script. On a Mac it is an app made on this machine, ~/Applications/River Board.app: a script app, signed
locally, so it opens without the question that a downloaded app gets. On Linux it is an entry of the applications menu.

A program started from the Dock or a menu gets a short PATH, without the folders the agents are in. So the script brings those: the
usual ones, and the ones the agents were in when it was made.
"""

import contextlib
import os
import plistlib
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import agent
import board_platform

NAME = "river-board"
FROM_ICON = "RIVER_BOARD_FROM_ICON"
BUNDLE_ID = "io.github.roy651.river-board"
APPLE_TOOLS = {"osacompile": "/usr/bin/osacompile", "codesign": "/usr/bin/codesign"}
SECONDS = 60
SKILL = "skills/board"
SCRIPT = """#!/bin/sh
# river-board: opens River Board's start page. With a command behind it, runs that command of River Board's board.py.
# River Board's installer made this file and writes it again at each update. Its --uninstall takes it away.
# Python's -I leaves out the folder you are in and PYTHONPATH: a json.py in a project's folder is not River Board's to run.
copy={copy}
folders={folders}
start={start}

# From an icon the PATH is a short one: there these folders come first, in a terminal the person's own.
if [ -n "${{{from_icon}:-}}" ]; then PATH="$folders:$PATH"; else PATH="$PATH:$folders"; fi
export PATH

if [ ! -f "$copy/{skill}/board_start.py" ]; then  # with Claude Code alone, River Board is where Claude Code keeps it
  copy=$(python3 -I -c {newest_copy} 2>/dev/null) || copy=
fi
if [ ! -f "$copy/{skill}/board_start.py" ]; then
  echo "River Board's files are not on this machine any more. Install it again: {install}" >&2
  exit 1
fi
if [ $# -eq 0 ]; then exec python3 -I -c "$start" "$copy/{skill}/board_start.py"; fi
exec python3 -I -c "$start" "$copy/{skill}/board.py" "$@"
"""
# What `python3 -I -c` gets to run a script of River Board, whose own folder -I leaves out too.
# cmd reads the first line alone: the goto to nowhere ends the file for it, and what Python gives back is what the command gives back.
WINDOWS_SCRIPT = """@goto #_nowhere_# 2>NUL || "{python}" -I -x "%~f0" %*
# river-board: opens River Board's start page. With a command behind it, runs that command of River Board's board.py.
# River Board's installer made this file and writes it again at each update. Its --uninstall takes it away.
# cmd runs the first line, which starts Python on this file. Python leaves that line out (-x).
import os, runpy, subprocess, sys

copy = {copy}
if not os.path.isfile(copy + "/{skill}/board_start.py"):  # with Claude Code alone, River Board is where Claude Code keeps it
    copy = subprocess.run([sys.executable, "-I", "-c", {newest_copy}], capture_output=True, text=True).stdout.strip()
if not os.path.isfile(copy + "/{skill}/board_start.py"):
    sys.exit("River Board's files are not on this machine any more. Install it again, in Git Bash: {install}")
script = copy + "/{skill}/" + ("board.py" if sys.argv[1:] else "board_start.py")
sys.argv[0] = script
sys.path.insert(0, os.path.dirname(script))
runpy.run_path(script, run_name="__main__")
"""
START = "import os, runpy, sys; del sys.argv[0]; sys.path.insert(0, os.path.dirname(sys.argv[0])); runpy.run_path(sys.argv[0], run_name='__main__')"


def script_path():
    return Path.home() / ".river-board" / "bin" / (NAME + ".cmd" if board_platform.windows() else NAME)


def link_path():
    return Path.home() / ".local" / "bin" / NAME


def on_path(folder):
    return any(part and Path(part).expanduser().resolve() == Path(folder).resolve() for part in os.environ.get("PATH", "").split(os.pathsep))


def is_ours(link):
    try:
        return os.readlink(link) == str(script_path())
    except OSError:  # none, no link, or in a folder that may not be read
        return False


def links():
    """Whether the command gets a link in ~/.local/bin: that folder is there or on PATH, and has nothing else of that name. Never on
    Windows, where a link needs rights that a person does not have."""
    if board_platform.windows():
        return False
    link = link_path()
    return is_ours(link) or ((os.path.isdir(link.parent) or on_path(link.parent)) and not os.path.lexists(link))


def windows_script(plugin):
    """cmd reads its line in the machine's old code page, so the home folder, whose name can have any letters, is not written out there."""
    import board_updates
    python = re.sub("^" + re.escape(str(Path.home())), lambda _: "%USERPROFILE%", sys.executable)
    return WINDOWS_SCRIPT.format(python=python, copy=repr(str(plugin)), skill=SKILL, newest_copy=repr(agent.AGENTS["claude"].NEWEST_COPY), install=board_updates.INSTALL_LINE)


def script_text(plugin):
    import board_updates
    if board_platform.windows():
        return windows_script(plugin)
    try:
        before = shlex.split(re.search(r"^folders=(.*)$", script_path().read_text(encoding="utf-8"), re.M).group(1))[0].split(os.pathsep)
    except (OSError, ValueError, AttributeError, IndexError):
        before = []
    usual = [Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    found = [Path(path).parent for path in [adapter.cli_executable() for adapter in agent.AGENTS.values()] + [shutil.which("python3")] if path]
    # An update from a board's page can have a shorter PATH than the install had, so what was found before stays while it is there.
    folders = os.pathsep.join(dict.fromkeys(str(folder) for folder in usual + found + [folder for folder in before if os.path.isdir(folder)]))
    return SCRIPT.format(copy=shlex.quote(str(plugin)), folders=shlex.quote(folders), from_icon=FROM_ICON, skill=SKILL, start=shlex.quote(START),
                         newest_copy=shlex.quote(agent.AGENTS["claude"].NEWEST_COPY), install=board_updates.INSTALL_LINE)


def tilde(path):
    return "~/" + path.relative_to(Path.home()).as_posix()


def plan_line():
    """What the installer says of the command before its question."""
    link = " with a link in ~/.local/bin" if links() else ""
    return "It makes the command " + NAME + ", which opens a page with all your boards, in " + tilde(script_path().parent) + link + "."


def make_command(plugin):
    """Writes the script, and its link where one belongs. The command works without the link, so one that cannot be made stops
    nothing, nor does a script that cannot: how_to_start says what to type then."""
    path, link = script_path(), link_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        beside = path.with_name(NAME + "." + str(os.getpid()))
        beside.write_text(script_text(plugin), encoding="utf-8")
        beside.chmod(0o755)
        board_platform.replace(beside, path)
    except OSError:
        return
    if links() and not is_ours(link):
        with contextlib.suppress(OSError):
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(path)


def how_to_start():
    """What the person types for the start page, and the line for the shell's file where the command is not found yet."""
    if not script_path().is_file():
        return "The command " + NAME + " could not be made in " + tilde(script_path().parent) + "."
    if board_platform.windows():
        return "For the page with all your boards, run " + tilde(script_path()) + " in Git Bash or PowerShell."
    found = shutil.which(NAME)
    if found and Path(found).resolve() == script_path().resolve():
        return "For the page with all your boards, type " + NAME + "."
    folder = "$HOME/" + (link_path() if is_ours(link_path()) else script_path()).parent.relative_to(Path.home()).as_posix()
    return ("For the page with all your boards, run " + tilde(script_path()) + ". To type only " + NAME + ", add this line to your shell's file, such as ~/.zshrc or ~/.bashrc: export PATH=\""
            + folder + ":$PATH\"")


# The icon.

def icon_place():
    """The app on a Mac, the menu's entry on Linux, or None where there is no desktop."""
    if sys.platform == "darwin":
        return Path.home() / "Applications" / "River Board.app"
    if sys.platform.startswith("linux") and any(os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP")):
        return Path.home() / ".local" / "share" / "applications" / (NAME + ".desktop")
    return None


def icon_is_ours(place):
    """An app of the same name can be another's, such as a board that a browser made an app of."""
    try:
        if place.suffix == ".app":
            return plistlib.loads((place / "Contents" / "Info.plist").read_bytes()).get("CFBundleIdentifier") == BUNDLE_ID
        return str(script_path()) in place.read_text(encoding="utf-8")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def make_icon(place, picture):
    """Makes the icon at `place`, with the 512 pixel PNG `picture`. Gives "" or why there is none."""
    if (place.exists() or place.is_symlink()) and not icon_is_ours(place):
        return tilde(place) + " is there already and is not River Board's. It was left as it is."
    try:
        place.parent.mkdir(parents=True, exist_ok=True)
        if place.suffix != ".app":
            make_menu_entry(place, picture)
            return ""
        with tempfile.TemporaryDirectory(dir=place.parent, prefix=".river-board-") as folder:
            built = Path(folder) / place.name
            problem = build_app(built, picture)
            if problem:
                return problem
            take_away(place)
            built.rename(place)
        return ""
    except OSError as error:
        return "The icon was not made: " + str(error)


def build_app(app, picture):
    """A script app that runs the command, with River Board's picture. Where it cannot be signed again after the picture was put in,
    it stays as macOS made it, with the picture of a script."""
    command = FROM_ICON + "=1 " + shlex.quote(str(script_path()))
    source = 'do shell script "' + command.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def compiled():
        shutil.rmtree(app, ignore_errors=True)
        done = run([APPLE_TOOLS["osacompile"], "-o", str(app), "-e", source])
        return "" if done and done.returncode == 0 and app.is_dir() else "The icon was not made: macOS could not build the app."

    def named(with_picture):
        contents = app / "Contents"
        manifest = plistlib.loads((contents / "Info.plist").read_bytes())
        manifest.update(CFBundleIdentifier=BUNDLE_ID, CFBundleName="River Board")
        if with_picture:
            png = Path(picture).read_bytes()
            entry = b"ic09" + struct.pack(">I", len(png) + 8) + png   # an .icns file with one picture, of 512 pixels
            (contents / "Resources" / "applet.icns").write_bytes(b"icns" + struct.pack(">I", len(entry) + 8) + entry)
            (contents / "Resources" / "Assets.car").unlink(missing_ok=True)  # the script's own picture, which would win
            manifest.pop("CFBundleIconName", None)
        (contents / "Info.plist").write_bytes(plistlib.dumps(manifest))
        signed = run([APPLE_TOOLS["codesign"], "--force", "--sign", "-", str(app)])
        return bool(signed) and signed.returncode == 0

    problem = compiled()
    if problem or named(True):
        return problem
    problem = compiled()
    return problem or ("" if named(False) else "The icon was not made: macOS could not sign the app.")


def make_menu_entry(place, picture):
    kept = script_path().with_name(NAME + ".png")
    shutil.copyfile(picture, kept)
    # The entry's own quoting: a backslash before these four, and then each backslash twice; a percent sign twice.
    quoted = "".join("\\" + letter if letter in '"`$\\' else letter for letter in str(script_path())).replace("\\", "\\\\").replace("%", "%%")
    place.write_text("\n".join(["[Desktop Entry]", "Type=Application", "Name=River Board", "Comment=Your boards and coding agents", "Exec=env " + FROM_ICON + '=1 "' + quoted + '"',
                                "Icon=" + str(kept).replace("\\", "\\\\"), "Terminal=false", "Categories=Development;", ""]), encoding="utf-8")


def run(command):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None


# Taking them away.

def made(plugin):
    """What of the two is on this machine and starts this copy, in words for the uninstaller. The copy is empty with Claude Code alone."""
    try:
        text = script_path().read_text(encoding="utf-8")
    except OSError:
        return []
    if ("copy = " + repr(str(plugin)) if board_platform.windows() else "copy=" + shlex.quote(str(plugin))) + "\n" not in text:
        return []
    place = icon_place()
    return ["the command " + NAME] + (["the icon in " + tilde(place.parent)] if place and icon_is_ours(place) else [])


def take_away(path):
    """Removes a file, a folder, or a link. What a link leads to stays."""
    if path.is_dir() and not path.is_symlink():
        board_platform.remove_tree(path)
    else:
        board_platform.patiently(path.unlink, missing_ok=True)   # on Windows the start page's server, which just ended, can hold its files a moment longer


def remove():
    """Takes the icon and the command away, and the start page's server and its files. Gives what could not be taken away."""
    import board_start
    board_start.stop()
    place, link = icon_place(), link_path()
    paths = ([place] if place and icon_is_ours(place) else []) + ([link] if is_ours(link) else [])
    paths += [script_path(), script_path().with_name(NAME + ".png"), *board_start.files()]
    left = []
    for path in paths:
        try:
            take_away(path)
        except OSError:
            left.append(tilde(path) if Path.home() in path.parents else str(path))
    with contextlib.suppress(OSError):
        script_path().parent.rmdir()  # only when it is empty
    return left
