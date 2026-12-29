"""Keeps a board out of the git repository its project is in.

.claude/board holds the cards, the server's token (server.json) and, on a team, the member's token. So the board's server puts
the line `*` in .claude/board/.gitignore when it starts, which hides the folder and that file from git. A board that git tracks
already is left as it is: someone chose to commit it, or did so by accident, and `board.py doctor` says what is in there and how
to take it out (tracked_line). The pointer .claude/board.json of a new board goes in the repository's own .git/info/exclude,
which is not committed. The person's .gitignore files are never touched.
"""

import re
import shlex
import subprocess
from pathlib import Path

GIT_SECONDS = 5
FOLDER, POINTER = ".claude/board", ".claude/board.json"
TOKENS = ("server.json", "team.json", "team_links.json")


def in_repository(project):
    """Whether git has the folder or one above it. Looked up without git, which on a Mac without the command line tools only
    opens a window."""
    return any((folder / ".git").exists() for folder in [Path(project), *Path(project).parents])


def git(project, *arguments):
    """What a git command prints, or None when it did not run or said no."""
    try:
        done = subprocess.run(["git", "-C", str(project), *arguments], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=GIT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def tracked(project, path):
    """The files under `path` that git tracks, [] without a repository, or None when git does not say."""
    if not in_repository(project):
        return []
    listed = git(project, "ls-files", "-z", "--", path)
    return None if listed is None else [name for name in listed.split("\0") if name]


def keep_out(project, new):
    """At the server's start. `new`: the board has no data yet."""
    try:
        if new or tracked(project, FOLDER) == []:
            ignore_all(Path(project) / FOLDER / ".gitignore")
        if new and tracked(project, POINTER) == [] and in_repository(project):
            exclude(project, POINTER)
    except OSError:
        pass  # a board works without it


def ignore_all(path):
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    if "*" not in lines:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(["*"] + lines) + "\n", encoding="utf-8")


def exclude(project, inside):
    """Adds a path in the project to .git/info/exclude, unless git ignores it already. Whether it added it."""
    path, line = exclude_line(project, inside)
    if path is None or git(project, "check-ignore", inside) is not None:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    before = path.read_bytes() if path.exists() else b""
    with open(path, "ab") as file:
        file.write((b"" if before.endswith(b"\n") or not before else b"\n") + line + b"\n")
    return True


def exclude_line(project, inside):
    """(the repository's .git/info/exclude, the line in it for this path in the project), or (None, b"") when git does not say."""
    place, prefix = git(project, "rev-parse", "--git-path", "info/exclude"), git(project, "rev-parse", "--show-prefix")
    if place is None or prefix is None:
        return None, b""
    return Path(project) / place.rstrip("\n"), ("/" + re.sub(r"([\\*?\[\]])", r"\\\1", prefix.rstrip("\n")) + inside).encode("utf-8")


def stays_out(project, inside):
    """Whether git leaves this path alone, with a line of its own when nothing else keeps it out. Without a repository nothing has to. A line that did not help goes again."""
    if not in_repository(project):
        return True
    added = exclude(project, inside)
    if git(project, "check-ignore", inside) is not None:
        return True
    if added:
        let_in(project, inside)
    return False


def let_in(project, inside):
    """Takes the line of `exclude` for this path out again."""
    path, line = exclude_line(project, inside) if in_repository(project) else (None, b"")
    lines = path.read_bytes().splitlines(keepends=True) if path and path.exists() else []
    if line in [one.rstrip(b"\r\n") for one in lines]:
        path.write_bytes(b"".join(one for one in lines if one.rstrip(b"\r\n") != line))


def tracked_line(project):
    """(state, what is wrong, the fix) for doctor when git tracks files of the board, else None."""
    files = tracked(project, FOLDER)
    if not files:
        return None
    tokens = [name for name in TOKENS if any(path.endswith("/" + name) for path in files)]
    detail = "git tracks " + str(len(files)) + " file" + ("" if len(files) == 1 else "s") + " of this board"
    if tokens:
        detail += ", among them " + " and ".join(tokens) + ", which " + ("holds a token" if len(tokens) == 1 else "hold tokens") + ": who has " + ("it" if len(tokens) == 1 else "them") + " can " \
            + " and ".join((["write to this board"] if tokens != ["team_links.json"] else []) + (["join your team"] if "team_links.json" in tokens else []))
    folder = shlex.quote(str(project))
    fix = ("Take them out of git, which leaves the files here: git -C " + folder + " rm -r -q --cached " + FOLDER + " && echo '*' >> " + shlex.quote(str(Path(project) / FOLDER / ".gitignore"))
           + " and commit.")
    if "server.json" in tokens:
        fix += " The old commits keep the token: delete server.json there once the board's server has stopped, and the next one makes a new token."
    return ("problem" if tokens else "info"), detail, fix
