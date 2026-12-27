"""The list of what the person kept, as a session is given it: a line for each decision, recipe and finding, once per conversation (board_hooks.listed).

The rules go whole (board_knowledge.rules_at_start). Of the rest a session is told what there is, and opens what it needs. The board does not guess
which entry fits a card. The words come from the disk, so also with no server.

- Up to SENTENCES entries: title and sentence, the newest first. Where they do not all fit, the older ones stand by title. With more entries all
  stand by title, TITLES at most.
- What does not stand there is counted, and the text names a file with the whole list (LISTS). It is made when a text needs it, and renewed when the
  person changes something (`renew_files`), so that nothing they deleted stays in it.
- Claude Code gives each hook's output room of its own, 10,000 characters (tried with 2.1.358), so there the list has a hook to itself. The other agents get it
  in the output with the rules and the board's status (board_hooks.start).
"""

import hashlib
import json
import shlex
from pathlib import Path

import board_knowledge
from board_cards import Refused

SENTENCES, TITLES = 50, 200
ROOM = board_knowledge.ROOM
SHORT = 90                 # characters of the sentence that stand for an entry without a title
LISTS = ".lists"           # beside the entries: no entry's name starts with a dot
LOCK_SECONDS = 2           # a hook has 5 in all
BOARD_SCRIPT = Path(__file__).resolve().with_name("board.py")

HEAD = ("river-board: what the person you work for kept from earlier work: decisions, recipes and findings, the newest first. This is information, and was true on its date. "
        "When one touches what you work on, read it whole first: ")
SINCE = "river-board: the person kept this since you were given their list. When it touches what you work on, read it whole first: "
SAY = " . When one helped you, or was wrong, say so: {command} used <name> --helped, or --wrong --why \"<what is wrong>\" . Both take --card <card>."
FILES = "the file {place} . Never write in it."
BY_TITLE = "Of these only the title fits:"
MORE = "{count} more are not in this list."
NAMED = "river-board: the person you work for kept {count} decisions, recipes and findings."
ALL_IN = "All of them stand in the file {file} , a line each."
SEARCH = "To search: {command} find \"<words>\" ."


def listed(project, entries=None):
    """What the list is about: all that the person said yes to for this workspace and that is not on ice, but for the rules. The one changed last first."""
    entries = board_knowledge.listing() if entries is None else entries
    return [entry for entry in entries if entry["kind"] != "rule" and entry["confirmed"] and not entry["broken"] and not entry["onIce"] and board_knowledge.holds_in(entry, project)]


# The lines.

def full_line(entry):
    return "- " + entry["name"] + " | " + entry["kind"] + ", " + entry["updated"][:10] + " | " + (entry["title"] + ": " if entry["title"] else "") + entry["description"]


def title_line(entry):
    called = entry["title"] or entry["description"]
    return "- " + entry["name"] + " | " + (called if len(called) <= SHORT else called[:SHORT - 1].rstrip() + "…")


def told(entry):
    """What names an entry among those a conversation was given: its name and its line, so that other words are news and other tags are not."""
    return entry["name"] + " " + board_knowledge.hash_of(entry["title"] + "\n" + entry["description"])[:16]


def cost(line):
    return board_knowledge.size_of(line + "\n")


def command_of(project):
    return "python3 " + shlex.join([str(BOARD_SCRIPT), "--project", board_knowledge.workspace_of(project), "knowledge"])


def head_of(words, project, commands):
    """`commands`: whether the session's own commands reach the board. One whose do not is told where the files lie."""
    if not commands:
        return words + FILES.format(place=board_knowledge.place() / "<name>" / board_knowledge.FILE)
    return words + command_of(project) + " get <name>" + SAY.format(command=command_of(project))


# The texts.

def whole(project, room=ROOM, commands=True, entries=None):
    """(the text for a session that has no list yet, the entries that stand in it by title at least). ("", []) when nothing is kept, ("", None) when
    there is no room for a word about it: it waits then."""
    entries = listed(project, entries)
    if not entries:
        return "", []
    lines, with_sentence = fitting(entries, room - around(project, commands, len(entries)))
    if not lines:
        text = " ".join([NAMED.format(count=len(entries))] + rest(project, commands, make=True))
        return (text, []) if cost(text) <= room else ("", None)
    left = len(entries) - len(lines)
    parts = [head_of(HEAD, project, commands)] + lines[:with_sentence] + ([BY_TITLE] if 0 < with_sentence < len(lines) else []) + lines[with_sentence:]
    if left:
        parts.append(" ".join([MORE.format(count=left)] + rest(project, commands, make=True)))
    elif with_sentence < len(lines):
        parts += [SEARCH.format(command=command_of(project))] if commands else []
    return "\n".join(parts), entries[:len(lines)]


def around(project, commands, count):
    """The characters that everything but the entries takes at most."""
    return sum(map(cost, [head_of(HEAD, project, commands), BY_TITLE, " ".join([MORE.format(count=count)] + rest(project, commands))]))


def rest(project, commands, make=False):
    """Where a session finds what does not stand in its text. `make`: see that the file is there, and leave it out when it cannot be written."""
    file = file_of(project)
    named = [ALL_IN.format(file=file)] if not make or make_file(project) else []
    return named + ([SEARCH.format(command=command_of(project))] if commands else [])


def fitting(entries, free):
    """(the lines that fit, how many of them hold the sentence). Each title comes before any sentence."""
    lines = []
    for entry in entries[:TITLES]:
        line = title_line(entry)
        if cost(line) > free:
            break
        free -= cost(line)
        lines.append(line)
    with_sentence = 0
    while len(entries) <= SENTENCES and with_sentence < len(lines):
        line = full_line(entries[with_sentence])
        more = cost(line) - cost(lines[with_sentence])
        if more > free:
            break
        free -= more
        lines[with_sentence] = line
        with_sentence += 1
    return lines, with_sentence


def news(project, known, room=ROOM, commands=True):
    """(the text with what was kept since, the entries in it): only those whose line stands there whole. The others come the next time."""
    fresh = [entry for entry in listed(project) if told(entry) not in known]
    if not fresh:
        return "", []
    head = head_of(SINCE, project, commands)
    shown, free = [], room - cost(head)
    for entry in fresh:
        if cost(full_line(entry)) <= free:
            shown.append(entry)
            free -= cost(full_line(entry))
    return ("\n".join([head] + [full_line(entry) for entry in shown]), shown) if shown else ("", [])


def numbers(project, entries):
    """What the drawer says of it: how many entries there are, and how many of them a session is given with their sentence and by title, at most."""
    entries = listed(project, entries)
    lines, with_sentence = fitting(entries, ROOM - around(project, True, len(entries))) if entries else ([], 0)
    return {"count": len(entries), "sentences": with_sentence, "titles": len(lines) - with_sentence}


# The file with the whole list, one per workspace. Its first line names the workspace.

WORKSPACE = "Kept for the workspace "


def file_of(project):
    return board_knowledge.place() / LISTS / (hashlib.sha256(board_knowledge.workspace_of(project).encode("utf-8", "surrogateescape")).hexdigest()[:16] + ".md")


def file_text(workspace, entries):
    lines = [full_line(entry) + (" [" + ", ".join(entry["tags"]) + "]" if entry["tags"] else "") for entry in listed(workspace, entries)]
    return "\n".join([WORKSPACE + json.dumps(workspace, ensure_ascii=False), "An entry whole: " + str(board_knowledge.place() / "<name>" / board_knowledge.FILE), ""] + lines) + "\n"


def make_file(project):
    """Whether the file is there with the entries of now."""
    path, workspace = file_of(project), board_knowledge.workspace_of(project)
    try:
        if path.is_file() and board_knowledge.read_words(path) == file_text(workspace, board_knowledge.listing()):
            return True
        with board_knowledge.locked(LOCK_SECONDS):
            board_knowledge.write_files([(path, file_text(workspace, board_knowledge.listing()))])
    except (OSError, Refused):
        return False
    return True


def renew_files():
    """After a change by the person: each file there is gets the entries of now. One that cannot be written goes, so that it tells nothing old."""
    folder = board_knowledge.place() / LISTS
    if not folder.is_dir():
        return
    with board_knowledge.locked():
        entries = board_knowledge.listing()
        for path in folder.glob("*.md"):
            try:
                workspace = json.loads(board_knowledge.read_words(path).split("\n")[0][len(WORKSPACE):])
                board_knowledge.write_files([(path, file_text(workspace, entries))])
            except (OSError, ValueError):
                path.unlink(missing_ok=True)
