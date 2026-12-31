"""Members of a team whose boards share a folder, for the tests of files on notes: each has the folder in a home of their own, as Box or OneDrive shows it, and `sync` does
what such a program does. The computer's own `open` and its window for choosing a folder are stand-ins, which come first on the PATH."""

import http.client
import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import board_teamfiles

LINK = "https://box.example/s/team-files"
STAND_IN = """#!/bin/sh
case "$0" in
*osascript|*zenity) [ -f "$HOME/chosen" ] && cat "$HOME/chosen" && exit 0; echo "User canceled. (-128)" >&2; exit 1;;
*) for word in "$@"; do printf '%s\\n' "$word" >> "$HOME/opened"; done;;
esac
"""


PROGRAMS = ("open", "xdg-open", "osascript", "zenity")


def only_stand_ins():
    """Fails when a board that a test starts now would find one of the computer's own programs: a real window for choosing a folder would open on somebody's screen."""
    for name in PROGRAMS:
        found = shutil.which(name)
        assert found and Path(found).parent.name.startswith("board-programs-"), name + " is not a stand-in: " + str(found) + ". Call stand_ins first."


def stand_ins(test):
    folder = Path(tempfile.mkdtemp(prefix="board-programs-"))
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    for name in PROGRAMS:
        (folder / name).write_text(STAND_IN)
        (folder / name).chmod(0o755)
    changed = mock.patch.dict(os.environ, {"PATH": str(folder) + os.pathsep + os.environ["PATH"], "RIVER_BOARD_FOLDER_PLACES": "~/Box"})
    changed.start()
    test.addCleanup(changed.stop)


def place(member, name="team files"):
    return Path(os.path.realpath(member.home)) / "Box" / name


def make_place(member, name="team files"):
    place(member, name).mkdir(parents=True, exist_ok=True)
    return place(member, name)


def sync(*members, name="team files"):
    """Every file that one has comes to the others."""
    for source in members:
        for target in members:
            for path in list(place(source, name).rglob("*")):
                other = place(target, name) / path.relative_to(place(source, name))
                if path.is_file() and not other.exists():
                    other.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(path, other)


def opened(member):
    path = Path(member.home) / "opened"
    return path.read_text().splitlines() if path.exists() else []


def press(member, act, status=200, origin=True, **body):
    """What the page of this board gets for an act on the team's files."""
    only_stand_ins()
    connection = http.client.HTTPConnection("127.0.0.1", member.info["port"], timeout=60)
    headers = {"Content-Type": "application/json", "X-Board-Token": member.info["token"]}
    if origin:
        headers["Origin"] = "http://127.0.0.1:" + str(member.info["port"])
    connection.request("POST", act if act.startswith("/") else "/api/teamfiles/" + act, body=json.dumps(dict({"page": True}, **body)), headers=headers)
    response = connection.getresponse()
    answer = json.loads(response.read())
    connection.close()
    assert response.status == status, (act, response.status, answer)
    return answer


def attach(member, name, data, status=200):
    """Puts a file into the board as the page does it with one that the person chose for a colleague."""
    connection = http.client.HTTPConnection("127.0.0.1", member.info["port"], timeout=60)
    connection.request("POST", "/api/attach", body=data, headers={"X-Board-Token": member.info["token"], "X-File-Name": name, "X-For-Team": "1"})
    response = connection.getresponse()
    answer = json.loads(response.read())
    connection.close()
    assert response.status == status, answer
    return {key: answer[key] for key in ("id", "name")} if status == 200 else answer


def files_for(member):
    """For which team and folder the page puts files on words."""
    seen = member.call("GET", "/api/team")[1]
    return {"team": seen["link"]["key"], "folder": (seen["files"]["folder"] or {}).get("id")}


def in_folder(member, name="team files"):
    """What lies in the member's shared folder, but for the board's own small file."""
    return sorted(path.name for path in place(member, name).rglob("*") if path.is_file() and path.name != board_teamfiles.MARKER)


def set_folder(admin, name="team files", link=LINK):
    """The admin gives the team this folder. Gives its id."""
    chosen = press(admin, "choose", new=True, typed=str(make_place(admin, name)))
    return press(admin, "set", path=chosen["path"], link=link)["folder"]["id"]


def show_folder(member, folder_id):
    """The member's yes to the folder that the board found."""
    found = press(member, "find", id=folder_id)["path"]
    assert found, "not found"
    press(member, "yes", id=folder_id, path=found)


def lines_of(text):
    return [line for line in text.split("\n") if board_teamfiles.POINTER.fullmatch(line)]
