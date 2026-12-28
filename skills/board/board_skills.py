"""The person's recipes as skills of their agents: a copy of the recipe in the folders where Claude Code, Codex, Bob and Antigravity look for skills.

Tried on 2026-12-28 (docs/reference.md, docs/agents): Claude Code reads its own folder, `skills` in ~/.claude or $CLAUDE_CONFIG_DIR, and .claude/skills in the project. Codex and Antigravity read
~/.agents/skills, and .agents/skills in the project. Bob reads all of these, and takes a name once. So PLACES are two. A running session sees a folder that appears.

Those folders belong to other programs, and other people's skills lie in them. So:

- A copy is written only for words the person said yes to, for a recipe with their tick (`is_wanted`), right after the yes (`settle`). Nothing else ever writes one: not the start of the server, and
  no draft. A file that somebody changed is therefore no recipe by itself.
- A copy names its entry (MARK), and RECORD holds the hash of each file the board wrote. The board overwrites and removes a file only when both fit (`look`). Every other file stays as it is, and
  the entry says so: `changed` by hand, or the name is `taken`. Only a press of the person that names the changed words puts the board's in their place.
- Only the file SKILL.md is the board's. When others lie beside it, they stay.
- Several boards write the home folder: board_knowledge.locked, and the entry is read again under it.
- A recipe for one workspace goes into that project's folders, and never through a link out of it. A line in the repository's .git/info/exclude keeps it out of git (board_git.py). When that does
  not work, it is not written.
"""

import contextlib
import json
import os
import re
from pathlib import Path

import board_git
import board_knowledge
import board_platform
from board_cards import Refused

MARK = "river-board"          # in the head of a copy, under `metadata`: the name of the entry it is a copy of
RECORD = ".copies.json"       # beside the entries: {entry: {path: [hash of the file, `words` of the entry it was made from]}}
PLACES = (("claude", "Claude Code", ".claude"), ("agents", "Codex, Bob and Antigravity", ".agents"))
SAY = ("river-board: this is a recipe of the person you work for, in the words they said yes to. When it helped you, or was wrong, say so once: board.py knowledge used {name} --helped, or --wrong --why "
       "\"<what is wrong>\" . board.py is the script that your board skill names. A change belongs on the board, not in this file.")
# Claude Code runs what stands like this in a skill as a command when it opens the skill, before anybody reads it.
RUNS_BY_ITSELF = re.compile(r"!`|^\s*(?:```|~~~)+\s*!", re.M)


# Where the copies go.

def folder_of(key, scope, workspace):
    if scope == "workspace":
        return Path(workspace) / dict((key, folder) for key, _, folder in PLACES)[key] / "skills"
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills" if key == "claude" else Path.home() / ".agents" / "skills"


def why_not(scope, workspace, folder):
    """Why no copy goes to this folder, or ""."""
    if scope != "workspace":
        return ""
    real = lambda path: Path(os.path.realpath(path))
    if not Path(workspace).is_dir():
        return "the folder of the workspace is not there any more"
    if real(workspace) == real(Path.home()):
        return "this workspace is your home folder, and what lies there is for every project"
    return "" if real(workspace) in real(folder).parents else "it leads out of the project"


def shown(path, scope="", workspace=""):
    """The folder as the person knows it: inside the project, or with ~ for the home folder."""
    for base, start in ((workspace if scope == "workspace" else "", ""), (Path.home(), "~/")):
        if base and Path(base) in Path(path).parents:
            return start + Path(path).relative_to(base).as_posix()
    return str(path)


def places(scope, workspace):
    """[{key, agents, folder, why}] for the form: whose agents read which folder, and why nothing goes there, else ""."""
    folders = [(key, agents, folder_of(key, scope, workspace)) for key, agents, _ in PLACES]
    return [{"key": key, "agents": agents, "folder": shown(folder, scope, workspace), "why": why_not(scope, workspace, folder)} for key, agents, folder in folders]


def place_of(agent_name):
    return "claude" if agent_name == "claude" else "agents"


def names_taken(scope, workspace):
    """The names in these folders, whoever's they are: a new recipe takes none of them."""
    found = set(record())   # a copy that stayed there without its entry
    for key, _, _ in PLACES:
        try:
            found |= {path.name for path in folder_of(key, scope, workspace).iterdir()}
        except OSError:
            pass   # there is no such folder yet
    return found


# The copy.

def refuse_commands(fields):
    if fields.get("kind") == "recipe" and fields.get("skill") and any(RUNS_BY_ITSELF.search(str(fields.get(field) or "")) for field in ("description", "text")):
        raise Refused(400, "Claude Code runs what stands as !`...` in a skill by itself, as soon as it opens the skill. Take the exclamation mark out, or the tick at \"All my agents get it as a skill\"")


def copy_text(entry):
    quoted = lambda value: json.dumps(value, ensure_ascii=False)
    head = ["---", "name: " + entry["name"], "description: " + quoted(entry["description"]), "metadata:"] + (["  title: " + quoted(entry["title"])] if entry["title"] else [])
    return "\n".join(head + ["  " + MARK + ": " + quoted(entry["name"]), "---", ""] + ([entry["text"], ""] if entry["text"] else []) + [SAY.format(name=entry["name"])]) + "\n"


def is_marked(name, text):
    head = text.split("\n---", 1)[0]
    return "\n  " + MARK + ": " + json.dumps(name) + "\n" in head + "\n"


def words_in(name, text):
    """The sentence and the text of a copy that somebody changed."""
    found = board_knowledge.parsed(name, text)
    lines = [line for line in found["text"].split("\n") if not line.startswith(SAY.split(":")[0] + ": this is a recipe")]
    return {"description": found["description"], "text": "\n".join(lines).strip()}


def record():
    try:
        found = json.loads(board_platform.read_text(board_knowledge.place() / RECORD))
    except (OSError, ValueError):
        return {}   # without it the board knows none of its copies: it overwrites nothing, and each entry says that its copies were changed
    return found if isinstance(found, dict) else {}


def write_record(copies):
    left = {name: held for name, held in copies.items() if held}
    if left:
        board_knowledge.write_files([(board_knowledge.place() / RECORD, json.dumps(left, indent=1, sort_keys=True) + "\n")])
    else:
        (board_knowledge.place() / RECORD).unlink(missing_ok=True)


def look(entry_name, path, written, mine=None, also=()):
    """(what is at the path, the hash of the file there). `written`: what RECORD holds of this entry. `mine`: the entry, when a copy of it belongs there.
    here: the board's, with the words of now. old: the board's, with other words. missing: nothing. changed: it names this entry, and somebody else wrote in it.
    taken: something else has the name. A copy moved along with its project is still the board's, so its hash counts and not its path. `also`: hashes that the person gave
    to be overwritten."""
    if not os.path.lexists(path.parent):
        return "missing", ""
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return "taken", ""
    try:
        text = board_knowledge.read_words(path)
    except OSError:
        return "taken", ""
    now, words = board_knowledge.hash_of(text), {held[0]: held[1] for held in written.values()}
    if not is_marked(entry_name, text):
        return "taken", now
    if mine and (text == copy_text(mine) or words.get(now) == mine["words"]):
        return "here", now
    return ("old" if now in words or now in also else "changed"), now


# Which copies there are to be, and what became of them.

def is_wanted(entry):
    """Whether the person wants it as a skill. Whether they said yes to the words is another question (`confirmed`)."""
    return entry["kind"] == "recipe" and bool(entry["skill"]) and not entry["onIce"] and not entry["broken"]


def targets(entry):
    """[(path of the copy, who reads it, why not)] of a recipe that is to be a skill."""
    found = [(folder_of(key, entry["scope"], entry["workspace"]), agents) for key, agents, _ in PLACES]
    return [(folder / entry["name"] / board_knowledge.FILE, agents, why_not(entry["scope"], entry["workspace"], folder)) for folder, agents in found]


def copies_of(entry, held=None):
    """What the entry shows of its copies: [{path, folder, agents, state, hash, why}]. A state as `look` has it, or
    waits: it has the words of the last yes, and those of the file wait for one, no: nothing is written there, for the reason `why`,
    left: it should be gone, and could not be removed. A changed copy where none belongs any more has `stray`."""
    written, found, wanted = (record() if held is None else held).get(entry["name"]) or {}, [], is_wanted(entry)
    for path, agents, why in targets(entry) if wanted else []:
        state, now = ("no", "") if why else look(entry["name"], path, written, entry if entry["confirmed"] else None)
        if not entry["confirmed"]:
            state = {"old": "waits", "missing": ""}.get(state, state)
        if state:
            found.append({"path": str(path), "folder": shown(path.parent.parent, entry["scope"], entry["workspace"]), "agents": agents, "state": state, "hash": now, "why": why})
    here = {one["path"] for one in found}
    for path in sorted(set(written) - here - ({str(path) for path, _, _ in targets(entry)} if wanted else set())):
        state, now = look(entry["name"], Path(path), written)
        if state in ("old", "changed"):
            found.append({"path": path, "folder": shown(Path(path).parent.parent), "agents": readers(path), "state": "left" if state == "old" else state, "hash": now, "why": "", "stray": True})
    return found


def readers(path):
    return PLACES[0][1] if Path(path).parents[2].name != PLACES[1][2] else PLACES[1][1]


def is_everywhere(copies):
    """Whether each of the four agents has the recipe with these copies (`copies_of`) as a skill."""
    states = [one["state"] for one in copies if not one.get("stray")]
    return bool(states) and set(states) == {"here"}


def skills_of(entries, project, agent_name, folder):
    """The names of the recipes that a session of this agent in this folder has as skills, with the words of now. One for the workspace counts only in the workspace's own
    folder: which folders above theirs the agents look into differs."""
    held, found = record(), set()
    for entry in entries:
        if is_wanted(entry) and entry["confirmed"] and board_knowledge.holds_in(entry, project) and (entry["scope"] == "me" or board_knowledge.workspace_of(folder) == entry["workspace"]):
            path = folder_of(place_of(agent_name), entry["scope"], entry["workspace"]) / entry["name"] / board_knowledge.FILE
            if look(entry["name"], path, held.get(entry["name"]) or {}, entry)[0] == "here":
                found.add(entry["name"])
    return found


def orphans(entries, held=None):
    """The copies of entries that are gone, which stayed since somebody had changed them, or since they could not be removed."""
    held, names = record() if held is None else held, {entry["name"] for entry in entries}
    return sorted(shown(Path(path).parent) for name in set(held) - names for path in held[name] if look(name, Path(path), held[name])[0] in ("old", "changed"))


# Writing and removing. Each reads the entry and the copies again under the lock.

def settle(name, also=()):
    """After a press of the person on this entry: its copies are there with the words they said yes to, or gone. What somebody else wrote stays. Words without a yes change
    nothing: the copy keeps the ones before. Returns what did not work, as sentences."""
    with board_knowledge.locked():
        entry, held = entry_or_none(name), record()
        written, before = held.get(name) or {}, json.dumps(held, sort_keys=True)
        wanted = entry is not None and is_wanted(entry)
        if not written and not wanted:
            return []
        problems, belong = [], targets(entry) if wanted else []
        kept = dict(written)
        for path, _, why in belong:
            if not why and entry["confirmed"] and look(name, path, written, entry, also)[0] in ("missing", "old"):
                problems += attempt(lambda: write(entry, path, kept), "It could not be written to ", path)
            elif not why and entry["confirmed"] and look(name, path, written, entry)[0] == "here":
                kept[str(path)] = [look(name, path, written, entry)[1], entry["words"]]
        for path in map(Path, set(written) - {str(path) for path, _, why in belong if not why}):
            state = look(name, path, written, also=also)[0]
            if state == "old":
                problems += attempt(lambda: remove(path), "It could not be taken out of ", path)
            if look(name, path, written)[0] in ("missing", "taken"):
                kept.pop(str(path))
        if json.dumps(dict(held, **{name: kept}), sort_keys=True) != before:
            write_record(dict(held, **{name: kept}))
        return problems


def entry_or_none(name):
    try:
        return board_knowledge.read(name)
    except Refused:
        return None


def attempt(step, words, path):
    try:
        step()
    except (OSError, Refused) as error:
        return [words + shown(path.parent.parent) + ": " + ((error.strerror or type(error).__name__) if isinstance(error, OSError) else str(error)) + "."]
    return []


def write(entry, path, kept):
    if entry["scope"] == "workspace":
        inside = path.relative_to(entry["workspace"]).as_posix()
        if not board_git.stays_out(entry["workspace"], inside):
            raise Refused(409, "git does not take the line that keeps it out of the repository")
    text = copy_text(entry)
    board_knowledge.write_files([(path, text)])
    kept[str(path)] = [board_knowledge.hash_of(text), entry["words"]]


def remove(path):
    """The board's file goes, and its folder when nothing else lies in it."""
    path.unlink()
    with contextlib.suppress(OSError):
        path.parent.rmdir()   # not when somebody put a file beside it, which stays
    if path.parents[1] not in [folder_of(key, "me", "") for key, _, _ in PLACES]:
        with contextlib.suppress(OSError):
            board_git.let_in(path.parents[3], path.relative_to(path.parents[3]).as_posix())


def one_copy(entry, body):
    """The copy that the person pressed on, as they saw it."""
    copy = next((one for one in copies_of(entry) if one["path"] == body.get("path")), None)
    if copy is None or copy["hash"] != (body.get("seen") or ""):
        raise Refused(409, "This copy changed meanwhile. Look at it again")
    return copy


def put_back(body):
    """The person's press: the board's words stand in the place of what somebody wrote there, or the copy goes where none belongs any more."""
    entry = board_knowledge.read(body.get("name"))
    copy = one_copy(entry, body)
    if copy["state"] not in ("missing", "old", "changed", "left"):
        raise Refused(409, "Nothing of the board's belongs there")
    if not entry["confirmed"] and not copy.get("stray"):
        raise Refused(409, "Somebody changed the words of this entry. Say yes to them first, or take earlier ones")
    problems = settle(entry["name"], also=(body.get("seen"),))
    return {"entry": entry, "problems": problems}


def remove_all():
    """Every copy that the board wrote and nobody changed. Returns (the folders it took out, those it left)."""
    out, left = [], []
    if not record():
        return out, left   # and nothing is made that was not there
    with board_knowledge.locked():
        held = record()
        for name, written in held.items():
            for path in sorted(written):
                state = look(name, Path(path), written)[0]
                if state == "old" and not attempt(lambda: remove(Path(path)), "", Path(path)):
                    out.append(shown(Path(path).parent))
                elif state in ("old", "changed"):
                    left.append(shown(Path(path).parent))
        write_record({name: {path: words for path, words in written.items() if os.path.lexists(path)} for name, written in held.items()})
    return out, left


def written_now():
    """The folders of the copies that are the board's now."""
    return sorted(shown(Path(path).parent) for name, written in record().items() for path in written if look(name, Path(path), written)[0] == "old")


def command(remove):
    """`board.py knowledge skills`: the copies on this machine, and with --remove their end. It runs with no server, for somebody who takes River Board off."""
    if not remove:
        found = written_now()
        print("\n".join(["Your recipes stand as skills in:"] + ["  " + folder for folder in found] + ["Take them out with: knowledge skills --remove"]) if found else "No recipe of yours is a skill now.")
        return
    out, left = remove_all()
    print("Taken out: " + (", ".join(out) or "nothing") + "." + (" Left, since somebody changed them or they could not be removed: " + ", ".join(left) + "." if left else "")
          + (" The recipes themselves stay on the board. \"Put mine back\" on a recipe writes its skills again." if out else ""))


def stay_line():
    """What an uninstall that leaves the copies says of them, or ""."""
    count = len(written_now())
    return ("Your recipes stay as skills of your agents (" + str(count) + (" copy" if count == 1 else " copies") + "). To see them: board.py knowledge skills . To take them out: board.py knowledge skills --remove") if count else ""
