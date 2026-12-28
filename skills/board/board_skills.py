"""The person's recipes as skills of their agents: a copy of the recipe in the folders where Claude Code, Codex, Bob and Antigravity look for skills.

Each agent's module says which folder that is (skills_folder): Claude Code has its own, and the other three read the same one, in the home folder and in a project (docs/reference.md has what was
tried). A running session sees a skill that appears.

Those folders belong to other programs, and other people's skills lie in them. So:

- A copy is written only for words the person said yes to, for a recipe with their tick (`is_wanted`), right after the yes (`settle`). Nothing else ever writes one: not the start of the server, and
  no draft. A file that somebody changed is therefore no recipe by itself.
- A copy names its entry (MARK), and RECORD holds the hash of each file the board wrote. The board overwrites and removes a file only when both fit (`look`). Every other file stays as it is, and
  the entry says so: `changed` by hand, or the name is `taken`. Only a press of the person that names the changed words puts the board's in their place.
- Only the file SKILL.md is the board's. When others lie beside it, they stay.
- The record is written before the copies, and mended from the entries when it is lost, so no copy is forgotten. A project that is away for the moment keeps its place in it.
- What the board wrote and what is not wanted any more goes also when the drawer is read (`tidy`): an older board, or one of a project that moved, may have left it.
- No text goes in that Claude Code would run by itself (`refuse_commands`), looked for in the file as it will lie there.
- Several boards write the home folder: board_knowledge.locked, and the entry is read again under it.
- A recipe for one workspace goes into that project's folders, and never through a link out of it. A line in the repository's .git/info/exclude keeps it out of git (board_git.py). When that does
  not work, it is not written.
"""

import contextlib
import json
import os
import re
from pathlib import Path

import agent
import board_git
import board_knowledge
import board_platform
from board_cards import Refused

MARK = "river-board"          # in the head of a copy, under `metadata`: the name of the entry it is a copy of
RECORD, DAMAGED = ".copies.json", ".copies.damaged-"   # beside the entries: {entry: {path: {scope, hashes: {hash of the file: `words` of the entry it was made from}}}}
SAY = ("river-board: this is a recipe of the person you work for, in the words they said yes to. When it helped you, or was wrong, say so once: board.py knowledge used {name} --helped, or --wrong --why "
       "\"<what is wrong>\" . board.py is the script that your board skill names. A change belongs on the board, not in this file.")
# Claude Code runs what stands like this in a skill as a command when it opens the skill, before anybody reads it. This refuses more than it runs.
RUNS_BY_ITSELF = re.compile(r"!`|(?:```|~~~)[ \t]*!")
# The commands of the four programs, from their help on 2026-12-28, and the board's own skills. In Claude Code a skill of such a name takes the command's place.
COMMANDS = frozenset(("board river-board agents approvals auto-mode-setup autocompact batch bug changelog claude-api clear close code-review color compact compress condense config context copy cost create-plan credits dataviz "
                      "debug deep-research diff docs doctor editor effort exit export fast feedback fewer-permission-prompts focus goal heapdump help history hooks ide info init insights install-github-app json keybindings "
                      "list list-agents login logout logs loop manage-secrets markdown mcp memory mention mode model new output-style permissions plan plugin plugin-authoring plugins pr-comments processes quit quota recap "
                      "release-notes reload-plugins reload-skills rename resume review rewind rm rollback run run-skill-generator sandbox schedule security-review set settings signin simplify skills status statusline summarize "
                      "task team team-onboarding terminal-setup theme tier trust undo update-config upgrade usage verify vim voice workflow-authoring workflow-launch-exec").split())


# Where the copies go.

def folders(project=None):
    """[(folder, who reads it)] of the person's skills, or of a project's. Two that are one place by a link are one, under the name that is no link."""
    readers = {}
    for adapter in agent.AGENTS.values():
        folder = adapter.skills_folder(project)
        readers.setdefault(os.path.realpath(folder), []).append((folder, adapter.SHORT_NAME))
    straight = lambda place: os.path.join(os.path.realpath(place.parents[1]), place.parent.name, place.name)
    found = []
    for real, held in readers.items():
        names = [name for _, name in held]
        found.append((next((folder for folder, _ in held if straight(folder) == real), held[0][0]), " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))))
    return found


def project_of(entry):
    return entry["workspace"] if entry["scope"] == "workspace" else None


def why_not(name, scope, workspace, folder):
    """Why no copy goes to this folder, or ""."""
    if name in COMMANDS:
        return name + " is a command of your agents, and the skill would take its place"
    if scope != "workspace" or not Path(workspace).is_dir():
        return ""
    real = lambda path: Path(os.path.realpath(path))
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
    """[{agents, folder, why, repository}] for the form: which agents read which folder, why nothing goes there, else "", and the git repository in which a folder for everywhere
    lies, else ""."""
    above = lambda folder: [Path(os.path.realpath(folder)), *Path(os.path.realpath(folder)).parents]
    repository = lambda folder: "" if scope == "workspace" else next((shown(place) for place in above(folder) if (place / ".git").exists()), "")
    return [{"agents": agents, "folder": shown(folder, scope, workspace), "why": why_not("", scope, workspace, folder), "repository": repository(folder)}
            for folder, agents in folders(workspace if scope == "workspace" else None)]


def names_taken(scope, workspace):
    """The names in these folders, whoever's they are, in lower case, since a Mac takes both for one: a new recipe takes none of them."""
    found = {name for name, written in record().items() if any(map(os.path.lexists, written))}   # also a copy that stayed without its entry
    for folder, _ in folders(workspace if scope == "workspace" else None):
        try:
            found |= {path.name.lower() for path in folder.iterdir()}
        except OSError:
            pass   # there is no such folder yet
    return found


# The copy.

def refuse_commands(entry):
    """`entry`: as it is about to be kept, or written. The text is looked at as it will lie in the file."""
    if entry["kind"] == "recipe" and entry["skill"] and RUNS_BY_ITSELF.search(copy_text(entry)):
        raise Refused(400, "Claude Code runs what stands as !`...`, or in a block that begins with ```!, by itself, as soon as it opens the skill. Take the exclamation mark out, or the tick at \"All my agents get it as a skill\"")


def copy_text(entry):
    quoted = lambda value: json.dumps(value, ensure_ascii=False)
    head = ["---", "name: " + entry["name"], "description: " + quoted(entry["description"]), "metadata:"] + (["  title: " + quoted(entry["title"])] if entry["title"] else [])
    return "\n".join(head + ["  " + MARK + ": " + quoted(entry["name"]), "---", ""] + ([entry["text"], ""] if entry["text"] else []) + [SAY.format(name=entry["name"])]) + "\n"


def is_marked(name, text):
    head = text.split("\n---", 1)[0]
    return "\n  " + MARK + ": " + json.dumps(name) + "\n" in head + "\n"


def words_in(name, text):
    """The title, the sentence and the text of a copy that somebody changed."""
    found = board_knowledge.parsed(name, text)
    lines = [line for line in found["text"].split("\n") if not line.startswith(SAY.split(":")[0] + ": this is a recipe")]
    return dict({"description": found["description"], "text": "\n".join(lines).strip()}, **({"title": found["title"]} if found["title"] else {}))


# The record of what the board wrote.

def record(entries=None):
    """Without a file that can be read, what the entries tell of it. `entries`: all of them, when the caller has them."""
    found = read_record()
    return rebuilt(board_knowledge.listing() if entries is None else entries) if found is None else found


def read_record():
    try:
        found = json.loads(board_platform.read_text(board_knowledge.place() / RECORD))
    except (OSError, ValueError):
        return None
    good = lambda copy: isinstance(copy, dict) and isinstance(copy.get("hashes"), dict)
    return found if isinstance(found, dict) and all(isinstance(held, dict) and all(map(good, held.values())) for held in found.values()) else None


def rebuilt(entries):
    """The copies that stand in the entries' own places with just the words of the entry or of an older version of it."""
    found = {}
    for entry in entries:
        for path, _, _ in targets(entry) if entry["kind"] == "recipe" else []:
            if path.is_file() and not path.parent.is_symlink() and not path.is_symlink():
                hashes = {board_knowledge.hash_of(copy_text(dict(words, name=entry["name"]))): board_knowledge.words_of(words) for words in [entry] + board_knowledge.versions(entry["name"])}
                with contextlib.suppress(OSError):
                    now = board_knowledge.hash_of(board_knowledge.read_words(path))
                    if now in hashes:
                        found.setdefault(entry["name"], {})[str(path)] = {"scope": entry["scope"], "hashes": {now: hashes[now]}}
    return found


def mended():
    """The record, for a change of it: a damaged file is set aside first. The caller holds the lock."""
    found, path = read_record(), board_knowledge.place() / RECORD
    if found is None:
        found = record()
        if path.exists():
            board_platform.replace(path, path.with_name(DAMAGED + re.sub(r"\D", "", board_knowledge.now_text()) + ".json"))
            write_record(found)
    return found


def mend():
    """Before an entry is deleted, whose words would then help nobody to find its copies."""
    with board_knowledge.locked():
        found = mended()
        if found and read_record() is None:
            write_record(found)


def write_record(copies):
    left = {name: held for name, held in copies.items() if held}
    if left:
        board_knowledge.write_files([(board_knowledge.place() / RECORD, json.dumps(left, indent=1, sort_keys=True) + "\n")])
    else:
        (board_knowledge.place() / RECORD).unlink(missing_ok=True)


def look(entry_name, path, written, mine=None, also=()):
    """(what is at the path, the hash of the file there). `written`: what the record holds of this entry. `mine`: the entry, when a copy of it belongs there.
    here: the board's, with the words of now. old: the board's, with other words. missing: nothing, or a folder of the board's without its file. changed: it names this entry, and somebody else
    wrote in it. taken: something else has the name. away: the project's folder is not there now, maybe on a disk that is not. A copy moved along with its project is still the board's, so its
    hash counts and not its path. `also`: hashes that the person gave to be overwritten."""
    if not path.parents[3].is_dir():
        return "away", ""
    if not os.path.lexists(path.parent):
        return "missing", ""
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        own = str(path) in written and path.parent.is_dir() and not path.parent.is_symlink() and not os.path.lexists(path)
        return ("missing" if own else "taken"), ""
    try:
        text = board_knowledge.read_words(path)
    except OSError:
        return "taken", ""
    now, words = board_knowledge.hash_of(text), {one: words for copy in written.values() for one, words in copy["hashes"].items()}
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
    return [(folder / entry["name"] / board_knowledge.FILE, agents, why_not(entry["name"], entry["scope"], entry["workspace"], folder)) for folder, agents in folders(project_of(entry))]


def strays(entry, written):
    """The paths in the record where no copy of this entry (None: it is deleted) belongs any more. One in the folder of another Claude Code of the person's is
    left to the board that wrote it, while the recipe is wanted everywhere."""
    if entry is None or not is_wanted(entry):
        return sorted(written)
    own = {os.path.realpath(path.parent) for path, _, _ in targets(entry)}
    return sorted(path for path, copy in written.items() if os.path.realpath(Path(path).parent) not in own and not entry["scope"] == copy["scope"] == "me")


def copies_of(entry, held=None):
    """What the entry shows of its copies: [{path, folder, agents, state, hash, why}]. A state as `look` has it, or
    waits: it has the words of the last yes, and those of the file wait for one, no: nothing is written there, for the reason `why`,
    left: it should be gone, and could not be removed. A copy where none belongs any more has `stray`."""
    written, found = (record() if held is None else held).get(entry["name"]) or {}, []
    for path, agents, why in targets(entry) if is_wanted(entry) else []:
        state, now = ("no", "") if why else look(entry["name"], path, written, entry if entry["confirmed"] else None)
        if not entry["confirmed"]:
            state = {"old": "waits", "missing": ""}.get(state, state)
        if state:
            found.append({"path": str(path), "folder": shown(path.parent.parent, entry["scope"], entry["workspace"]), "agents": agents, "state": state, "hash": now, "why": why})
    for path in strays(entry, written):
        state, now = look(entry["name"], Path(path), written)
        if state in ("old", "changed", "away"):
            found.append({"path": path, "folder": shown(Path(path).parent.parent), "agents": readers(path), "state": "left" if state == "old" else state, "hash": now, "why": "", "stray": True})
    return found


def readers(path):
    path = Path(path)
    return next((agents for project in (None, path.parents[3]) for folder, agents in folders(project) if folder == path.parents[1]), "your agents")


def is_everywhere(copies):
    """Whether each of the four agents has the recipe with these copies (`copies_of`) as a skill."""
    states = [one["state"] for one in copies if not one.get("stray")]
    return bool(states) and set(states) == {"here"}


def skills_of(entries, project, adapter, folder):
    """The names of the recipes that a session of this agent in this folder has as skills, with the words of the last yes: also while a changed file waits for one. A recipe for the workspace
    counts only in the workspace's own folder: which folders above theirs the agents look into differs."""
    held, found = record(entries), set()
    for entry in entries:
        if is_wanted(entry) and board_knowledge.holds_in(entry, project) and (entry["scope"] == "me" or board_knowledge.workspace_of(folder) == entry["workspace"]):
            path = adapter.skills_folder(project_of(entry)) / entry["name"] / board_knowledge.FILE
            if look(entry["name"], path, held.get(entry["name"]) or {}, entry if entry["confirmed"] else None)[0] == ("here" if entry["confirmed"] else "old"):
                found.add(entry["name"])
    return found


def orphans(entries, held=None):
    """The copies of entries that are gone, which stayed since somebody had changed them, or since they could not be removed."""
    held, names = record() if held is None else held, {entry["name"] for entry in entries}
    return sorted(shown(Path(path).parent) for name in set(held) - names for path in held[name] if look(name, Path(path), held[name])[0] in ("old", "changed"))


# Writing and removing. Each reads the entry and the copies again under the lock.

def settle(name, also=(), only=None):
    """After a press of the person on this entry: its copies are there with the words they said yes to, or gone. What somebody else wrote stays. Words without a yes change
    nothing: the copy keeps the ones before. `only`: the one path that the press was about. Returns what did not work, as sentences."""
    with board_knowledge.locked():
        entry, held = entry_or_none(name), mended()
        written = held.get(name) or (rebuilt([entry]).get(name) if entry else None) or {}
        written = {path: dict(copy, hashes=dict(copy["hashes"])) for path, copy in written.items()}
        wanted, problems, pressed = entry is not None and is_wanted(entry), [], lambda path: only is None or str(path) == only
        for path, _, why in targets(entry) if wanted and entry["confirmed"] else []:
            state, now = look(name, path, written, entry, also) if pressed(path) and not why else ("", "")
            for other in [other for other in written if now and other != str(path) and Path(other).parts[-4:] == path.parts[-4:] and now in written[other]["hashes"] and look(name, Path(other), written)[0] == "away"]:
                written.setdefault(str(path), written.pop(other))   # it moved here along with its project
            if state == "here":
                written[str(path)] = {"scope": entry["scope"], "hashes": {now: entry["words"]}}
            elif state in ("missing", "old"):
                problems += attempt(lambda: write(entry, path, held, written, also), "It could not be written to ", path)
        for path in filter(pressed, strays(entry, written)):
            problems += take_out(name, path, written, also)
        for path, copy in written.items():   # worktrees share the file with the lines, and one copy may have taken the line of another along
            if entry and copy["scope"] == "workspace" and path not in strays(entry, written) and os.path.isfile(path):
                attempt(lambda: board_git.stays_out(entry["workspace"], Path(path).relative_to(entry["workspace"]).as_posix()), "", Path(path))
        keep(held, name, written)
        return problems


def keep(held, name, written):
    """Notes in the record what is `written` now, when that is new."""
    if (held.get(name) or {}) != written:
        held[name] = {path: dict(copy, hashes=dict(copy["hashes"])) for path, copy in written.items()}
        write_record(held)


def entry_or_none(name):
    try:
        return board_knowledge.read(name)
    except Refused:
        return None


def reason(error):
    return (error.strerror or type(error).__name__) if isinstance(error, OSError) else str(error)


def attempt(step, words, path):
    try:
        step()
    except (OSError, Refused) as error:
        return [words + shown(path.parent.parent) + ": " + reason(error) + "."]
    return []


def write(entry, path, held, written, also):
    """The record first, so that a copy whose writer was stopped halfway is known to be the board's."""
    refuse_commands(entry)
    if entry["scope"] == "workspace" and not board_git.stays_out(entry["workspace"], path.relative_to(entry["workspace"]).as_posix()):
        raise Refused(409, "git does not take the line that keeps it out of the repository")
    text, before = copy_text(entry), written.get(str(path))
    now = {board_knowledge.hash_of(text): entry["words"]}
    written[str(path)] = {"scope": entry["scope"], "hashes": dict(before["hashes"] if before else {}, **now)}
    keep(held, entry["name"], written)

    def still_free():
        if look(entry["name"], path, written, None, also)[0] not in ("missing", "old"):
            raise Refused(409, "somebody wrote there just now")
    try:
        board_knowledge.write_files([(path, text)], still_free)
    except (OSError, Refused):
        if before is None:
            del written[str(path)]
        raise
    written[str(path)]["hashes"] = now


def take_out(name, path, written, also=()):
    """The copy goes from the disk and from the record, unless somebody changed it, or it cannot be looked at now. Returns what did not work."""
    problems, path = [], Path(path)
    if look(name, path, written, also=also)[0] == "old":
        problems = attempt(lambda: remove(path), "It could not be taken out of ", path)
    state = look(name, path, written)[0]
    if state == "taken" or state == "missing" and not os.path.lexists(path.parent):
        written.pop(str(path), None)
    return problems


def remove(path):
    """The board's file goes, and its folder when nothing else lies in it."""
    path.unlink()
    with contextlib.suppress(OSError):
        path.parent.rmdir()   # not when somebody put a file beside it, which stays
    if path.parents[1] not in [folder for folder, _ in folders()]:
        with contextlib.suppress(OSError):
            board_git.let_in(path.parents[3], path.relative_to(path.parents[3]).as_posix())


def tidy(project, entries):
    """When the drawer is read: what the board wrote and what is not wanted any more goes. An older board does not know of the copies when it puts an entry on ice, and a project that moved
    has its copies at another path. Nothing is written here but the record."""
    if not any(superfluous(name, written, project) for name, written in record(entries).items()):
        return
    with contextlib.suppress(OSError, Refused), board_knowledge.locked(TIDY_SECONDS):
        held = mended()
        for name in list(held):
            written = {path: dict(copy) for path, copy in held[name].items()}
            for path in superfluous(name, written, project):
                take_out(name, path, written)
            keep(held, name, written)


TIDY_SECONDS = 1


def superfluous(name, written, project):
    """The paths of the board's own copies of this entry that are not wanted. An entry whose words wait for a yes keeps what it has, and so does one that cannot be read."""
    entry = entry_or_none(name)
    if (board_knowledge.place() / name).exists() if entry is None else not entry["confirmed"]:
        return []
    moved = [str(folder / name / board_knowledge.FILE) for folder, _ in folders(project)] if entry is None or not is_wanted(entry) else []
    return [path for path in dict.fromkeys(strays(entry, written) + moved) if look(name, Path(path), written)[0] == "old"]


def one_copy(entry, body):
    """The copy that the person pressed on, as they saw it."""
    copy = next((one for one in copies_of(entry) if one["path"] == body.get("path")), None)
    if copy is None or copy["hash"] != (body.get("seen") or ""):
        raise Refused(409, "This copy changed meanwhile. Look at it again")
    return copy


def put_back(body):
    """The person's press: the board's words stand in the place of what somebody wrote there, or the copy goes where none belongs any more. The other copies stay as they are."""
    entry = board_knowledge.read(body.get("name"))
    copy = one_copy(entry, body)
    if copy["state"] not in ("missing", "old", "changed", "left"):
        raise Refused(409, "Nothing of the board's belongs there")
    if not entry["confirmed"] and not copy.get("stray"):
        raise Refused(409, "Somebody changed the words of this entry. Say yes to them first, or take earlier ones")
    problems = settle(entry["name"], also=(body.get("seen"),), only=copy["path"])
    return {"entry": entry, "problems": problems}


def remove_all():
    """Every copy that the board wrote and nobody changed. Returns (the folders it took out, those it left)."""
    out, left = [], []
    if not record():
        return out, left   # and nothing is made that was not there
    try:
        with board_knowledge.locked():
            held = mended()
            for name in list(held):
                written = {path: dict(copy) for path, copy in held[name].items()}
                for path in sorted(written):
                    was = look(name, Path(path), written)[0]
                    failed = take_out(name, path, written)
                    if was == "old" and not failed:
                        out.append(shown(Path(path).parent))
                    elif was in ("old", "changed", "away"):
                        left.append(shown(Path(path).parent))
                held[name] = written
            write_record(held)
    except (OSError, Refused):   # another board holds the lock, for one
        left += [folder for folder in written_now() if folder not in left]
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
    print("Taken out: " + (", ".join(out) or "nothing") + "." + (" Left, since somebody changed them or they could not be removed now: " + ", ".join(left) + "." if left else "")
          + (" The recipes themselves stay on the board. \"Write it again\" on a recipe brings its skills back." if out else ""))


def stay_line():
    """What an uninstall that leaves the copies says of them, or ""."""
    count = len(written_now())
    return ("Your recipes stay as skills of your agents (" + str(count) + (" copy" if count == 1 else " copies") + "). To see them: board.py knowledge skills . To take them out: board.py knowledge skills --remove") if count else ""
