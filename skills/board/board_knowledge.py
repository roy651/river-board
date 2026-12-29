"""What the person keeps for later: rules, decisions, recipes and findings of their own.

An entry is a folder with one file in the Agent Skills form, <river-board's folder>/knowledge/<name>/SKILL.md, in ~/.river-board or
$RIVER_BOARD_HOME. It lies outside every project, since it serves several workspaces. The head has the name, the description (one
sentence: what it says and when it matters) and, as metadata, the readable title, the kind, the scope, the tags and where it comes from.
Below it stands free text. Every text the person said yes to is kept beside it, in versions/<number>.md.

- The person's yes counts for the exact words. APPROVED holds the hash of the file they said yes to, per entry. A file whose words are others
  is shown as changed, and a rule in it is no rule until a new yes. This stops a mistake, not a program that means harm: what may write here
  could write the hash too.
- The servers of several boards write here. Each write holds the one lock (`locked`), reads the file again, and is refused when the file is not
  the one the person had before them (`base`).
- No text goes in that looks like it holds a secret (board_share.secrets_in).
- A file with the hashes that cannot be read is set aside with its date (DAMAGED), and each entry needs a new yes. It is never written over.

A draft is not kept yet: a file of its own in DRAFTS, which a session may write too. board_keep.py makes one from what stands on a board.
"""

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import string
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import board_platform
import board_share
from board_cards import Refused

FOLDER, FILE, VERSIONS = "knowledge", "SKILL.md", "versions"
APPROVED, DAMAGED, DRAFTS, LOCK = ".approved.json", ".approved.damaged-", ".drafts", ".lock"   # no entry's name starts with a dot
LOCK_SECONDS = 10
KINDS = ("rule", "decision", "recipe", "finding")
SCOPES = ("me", "workspace")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
NAME_MAX, TITLE_MAX, SENTENCE_MAX, TEXT_MAX = 64, 90, 400, 8000
TAGS_MAX, TAG_MAX = 12, 30
DRAFTS_MAX = 100
# Claude Code gives a session at most 10,000 characters of what a hook prints, and a preview of 2,000 when it is more. So all that a hook prints with rules
# in it has at most ROOM characters, for every agent. BESIDE of them are for the board's own line, which stands in the same output.
ROOM, BESIDE = 9000, 1000
RULES_HEAD = ("river-board: the rules of the person you work for. They said yes to these words themselves, and the rules hold for all you do in this "
              "workspace. Where a rule and a file of this project (CLAUDE.md, AGENTS.md or one it names) say different things, the file wins: go by "
              "the file, and say on your card that the two differ. Give the rules to every sub-agent you start.")
RULES_CHANGED = "The rules changed since you were given them. These hold now, and no others:"
RULES_GONE = "river-board: the person took back the rules you were given. None of them holds any more."
RULES_LEFT = "({count} more of the person's rules did not fit here. Read them with: board.py knowledge list --kind rule)"

# The fields of the head's metadata, in this order, and the entry's own name for each.
METADATA = (("title", "title"), ("kind", "kind"), ("scope", "scope"), ("workspace", "workspace"), ("tags", "tags"), ("from-card", "fromCard"), ("from-stream", "fromStream"),
            ("from-item", "fromItem"), ("from-workspace", "fromWorkspace"), ("from-by", "fromBy"), ("from-date", "fromDate"), ("from-words", "fromWords"), ("from-draft", "fromDraft"), ("kept", "kept"), ("updated", "updated"), ("version", "version"),
            ("on-ice", "onIce"), ("still-true", "trueOn"), ("skill", "skill"),
            # An entry that the person shared with their team, or took from it (board_team_knowledge.py): the card of the team and the team, the version there whose words the person
            # said yes to, the mark of these words, and whose they are, "" for the person's own. `teamKept`: the card of which they kept the words as their own.
            ("team-card", "teamCard"), ("team", "teamKey"), ("team-version", "teamVersion"), ("team-words", "teamWords"), ("team-from", "teamFrom"), ("team-kept", "teamKept"))
# Characters without a shape. Persian, Hebrew, Arabic and emoji need the JOINERS and the VARIANTS, one at a place. The others are left out, with all that Unicode calls a control, a format or a private character.
JOINERS, VARIANTS = "\u200c\u200d\u200e\u200f", "\ufe00-\ufe0f"
NO_SHAPE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u3164\uffa0\U000e0000-\U000e0fff]|(?<=[" + JOINERS + "])[" + JOINERS + "]|(?<=[" + VARIANTS + "])[" + VARIANTS + "]")
NOT_ASCII = re.compile("[^\x00-\x7f]+")
NO_LETTER = re.compile("[\x00-\x08\x0b-\x1f\x7f]")
FROM = tuple(field for _, field in METADATA if field.startswith("from"))
TEAM = tuple(field for _, field in METADATA if field.startswith("team"))
TIES = tuple("  " + key for key, field in METADATA if field in TEAM)
WRITTEN = ("title", "description", "text", "tags", "kind", "scope")   # what the person or their agent writes


def place():
    return Path(os.environ.get("RIVER_BOARD_HOME") or Path.home() / ".river-board") / FOLDER


def now_text():
    """To the microsecond: the drawer and the rules go by the order in which entries were kept, and two can come within a millisecond."""
    return iso(datetime.now(timezone.utc))


def iso(moment):
    return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")


def workspace_of(project):
    return os.path.realpath(str(project))


def hash_of(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def seen_as(text):
    """Names the entry as a page has it before the person: the hash of its file without the lines that tie it to the team (TEAM). The board writes those by itself, also while a page shows the
    entry, and that takes nothing from under the person's hand. The yes to the words is for the file as it is (`hash_of`)."""
    end = text.find("\n---", 1)
    head, rest = (text[:end], text[end:]) if text.startswith("---") and end > 0 else ("", text)
    return hash_of("\n".join(line for line in head.split("\n") if line.partition(":")[0] not in TIES) + rest)


def read_words(path):
    """The file's text. Bytes that are no UTF-8 stay in it as they are (surrogateescape), so that such a file is shown, compared and kept, and never lost."""
    tries = board_platform.REPLACE_TRIES if board_platform.windows() else 1   # as board_platform.read_text
    for left in range(tries - 1, -1, -1):
        try:
            return path.read_bytes().decode("utf-8", "surrogateescape").replace("\r\n", "\n")
        except FileNotFoundError:
            raise
        except OSError:
            if not left:
                raise
            time.sleep(board_platform.REPLACE_PAUSE)


def readable(text):
    """The text with a mark in place of each byte that is no UTF-8."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


@contextlib.contextmanager
def locked(seconds=LOCK_SECONDS):
    """One writer at a time, over all boards of the person."""
    place().mkdir(parents=True, exist_ok=True, mode=0o700)
    deadline = time.monotonic() + seconds
    with open(place() / LOCK, "a") as lock:   # closing the file gives the lock back
        while not board_platform.lock_exclusive(lock):
            if time.monotonic() > deadline:
                raise Refused(503, "another board is writing to your knowledge. Try again in a moment")
            time.sleep(0.02)
        yield


def write_files(files, check=None):
    """All of these files, [(path, text)], or none: they take their places only once every one of them is on the disk. Readable by the person only. `check` runs right before that, and
    may refuse. The caller holds the lock."""
    made, folders = [], []
    try:
        for path, text in files:
            folders += [folder for folder in (path.parent.parent, path.parent) if not folder.exists() and folder not in folders]
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = path.with_name(path.name + ".tmp")
            temporary.unlink(missing_ok=True)
            made.append(temporary)
            with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
                file.write(text)
        if check:
            check()
    except (OSError, Refused):
        with contextlib.suppress(OSError):
            for temporary in made:
                temporary.unlink(missing_ok=True)
            for folder in reversed(folders):
                folder.rmdir()
        raise
    for temporary, (path, _) in zip(made, files):
        board_platform.replace(temporary, path)


# The file.

def composed(entry):
    """The entry's file. Each value of the head stands in quotes on one line, which is YAML and JSON alike."""
    quoted = lambda value: json.dumps(str(value), ensure_ascii=False)
    head = ["---", "name: " + entry["name"], "description: " + quoted(entry["description"]), "metadata:"]
    for key, field in METADATA:
        value = ", ".join(entry["tags"]) if field == "tags" else entry.get(field)
        if value:
            head.append("  " + key + ": " + quoted(value))
    return "\n".join(head) + "\n---\n" + ("\n" + entry["text"] + "\n" if entry["text"] else "")


def seen(text):
    """The text without what a page does not show: a person could not see it, and an agent would read it. Every entry is read through this, and nothing is written but through it."""
    shows = lambda letter: letter in JOINERS + "\ufe00\ufe01\ufe02\ufe03\ufe04\ufe05\ufe06\ufe07\ufe08\ufe09\ufe0a\ufe0b\ufe0c\ufe0d\ufe0e\ufe0f" or unicodedata.category(letter) not in ("Cc", "Cf", "Co", "Cs")
    text = NO_LETTER.sub("", str(text or "").replace("\r\n", "\n").replace("\r", "\n"))
    return text if text.isascii() else NO_SHAPE.sub("", NOT_ASCII.sub(lambda part: "".join(filter(shows, part.group())), text))


def plain(value):
    """A value of the head: in quotes as `composed` writes it, or as a person wrote it in an editor."""
    value = value.strip()
    if value.startswith('"'):
        try:
            return str(json.loads(value))
        except ValueError:
            return value.strip('"')
    return value[1:-1].replace("''", "'") if len(value) > 1 and value[0] == value[-1] == "'" else value


def parsed(name, text):
    """The entry in a file. One that somebody changed by hand can lack what an entry has: `broken` says so. An entry without a title goes by its sentence."""
    found, metadata, text = {}, {}, readable(text)
    body = text
    lines = text.split("\n")
    if lines[0].strip() == "---" and "---" in [line.strip() for line in lines[1:]]:
        end = [line.strip() for line in lines].index("---", 1)
        body, inside = "\n".join(lines[end + 1:]), False
        for line in lines[1:end]:
            key, colon, value = line.partition(":")
            if not colon:
                continue
            if line[:1] not in (" ", "\t"):
                inside = key.strip() == "metadata"
                found[key.strip()] = plain(value)
            elif inside:
                metadata[key.strip()] = plain(value)
    entry = {field: seen(metadata.get(key, "")) for key, field in METADATA}
    entry.update(name=name, description=seen(found.get("description", "")), text=seen(body).strip("\n"), tags=[tag.strip() for tag in entry["tags"].split(",") if tag.strip()])
    entry["broken"] = not (entry["description"] and entry["kind"] in KINDS and entry["scope"] in SCOPES)
    entry["title"] = "" if entry["title"] == entry["description"] else entry["title"]
    return entry


def approved():
    try:
        found = json.loads(board_platform.read_text(place() / APPROVED))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def set_aside_damaged():
    """Before a write of the hashes: a file of them that holds none is kept under another name. One that cannot be read at all now raises OSError. The caller
    holds the lock."""
    path = place() / APPROVED
    try:
        if isinstance(json.loads(path.read_bytes()), dict):
            return
    except FileNotFoundError:
        return
    except ValueError:
        pass
    board_platform.replace(path, place() / (DAMAGED + re.sub(r"\D", "", now_text()) + ".json"))


def damaged():
    """The names of the files that were set aside, the newest first."""
    try:
        return sorted((path.name for path in place().iterdir() if path.name.startswith(DAMAGED)), reverse=True)
    except OSError:
        return []


def file_of(name):
    if not isinstance(name, str) or len(name) > NAME_MAX or not NAME.fullmatch(name):
        raise Refused(404, "no knowledge item " + str(name))
    return place() / name / FILE


def text_of(name):
    """The words of the entry's file as they stand on the disk now."""
    try:
        return read_words(file_of(name))
    except OSError:
        raise Refused(404, "no knowledge item " + name)


def entry_of(name, text, yes):
    """The entry with what the board knows of it: `hash`, which a press names as its `base` (seen_as), `words` of what it says (title, sentence and text), and `confirmed`, whether these are the words the person said yes to. When they are not, `why`: the
    file is no text (unreadable), the board lost the yes to these words (lost), or somebody else wrote in the file (changed)."""
    now, entry = hash_of(text), parsed(name, text)
    confirmed = yes.get(name) == now
    newest = None if confirmed else next(iter(versions(name)), None)
    why = "" if confirmed else "unreadable" if readable(text) != text else "lost" if newest and name not in yes and damaged() and same_words(newest, entry) else "changed"
    if not confirmed:
        entry["skill"] = ticked(name)
    return dict(entry, hash=seen_as(text), confirmed=confirmed, why=why, words=words_of(entry))


def words_of(entry):
    return hash_of(json.dumps([entry["title"], entry["description"], entry["text"]]))[:16]


def ticked(name):
    """The tick of a recipe (board_skills.py) in the last version that the person said yes to: what somebody else wrote in the file sets none. A version that was only put away here
    has the number of another in it."""
    return next((version["skill"] for version in versions(name) if version["version"] == str(version["n"])), "")


def same_words(one, other):
    return all(one[field] == other[field] for field in WRITTEN)


def read(name):
    return entry_of(name, text_of(name), approved())


def listing():
    """Every entry, the one changed last first."""
    try:
        names = sorted(path.name for path in place().iterdir() if NAME.fullmatch(path.name) and not path.is_symlink())
    except OSError:
        return []
    yes, found = approved(), []
    for name in names:
        try:
            found.append(entry_of(name, text_of(name), yes))
        except Refused:
            continue   # a folder without a file
    return sorted(found, key=lambda entry: entry["updated"], reverse=True)


def holds_in(entry, project):
    """Whether the entry is for the sessions of this workspace."""
    return entry["scope"] == "me" or (entry["scope"] == "workspace" and entry["workspace"] == workspace_of(project))


# Versions.

def version_files(name):
    """{number: path} of the texts the person said yes to, and of those that somebody put in their place."""
    folder = file_of(name).parent / VERSIONS
    try:
        return {int(path.stem): path for path in sorted(folder.glob("*.md")) if path.stem.isdigit()}
    except OSError:
        return {}


def versions(name):
    """Every version, the newest first, each as an entry with its number `n`."""
    found = []
    for number, path in sorted(version_files(name).items(), reverse=True):
        try:
            text = read_words(path)
        except OSError:
            continue
        found.append(dict(parsed(name, text), n=number, hash=hash_of(text)))
    return found


def version_file(name, number):
    return file_of(name).parent / VERSIONS / ("%04d.md" % number)


# What the person or their agent wrote.

def one_line(value, what, limit):
    if not isinstance(value, str) or not value.strip():
        raise Refused(400, what + " is missing")
    value = " ".join(value.split())
    if len(value) > limit:
        raise Refused(400, what + " has " + str(len(value)) + " characters, and at most " + str(limit) + " fit")
    return value


def tags_of(value):
    given = value.split(",") if isinstance(value, str) else value if isinstance(value, list) else []
    found = list(dict.fromkeys(tag for tag in (" ".join(re.sub(r"[^\w\- ]", " ", str(tag).lower()).split()) for tag in given) if tag))
    if len(found) > TAGS_MAX:
        raise Refused(400, "at most " + str(TAGS_MAX) + " tags")
    if any(len(tag) > TAG_MAX for tag in found):
        raise Refused(400, "a tag has at most " + str(TAG_MAX) + " characters")
    return found


def checked(fields, own_tokens=()):
    """What was written, put in order, or Refused with what is wrong with it. A secret is looked for in the words as they were written."""
    refuse_secret(fields, own_tokens)
    found = in_order(fields)
    refuse_secret(found, own_tokens)   # letters without a shape may have stood in the middle of one
    return found


def in_order(fields):
    fields = dict(fields, **{field: seen(fields.get(field)) for field in ("title", "description", "text")}, tags=[seen(tag) for tag in fields["tags"]] if isinstance(fields.get("tags"), list) else seen(fields.get("tags")))
    text = str(fields.get("text") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > TEXT_MAX:
        raise Refused(400, "the text has " + str(len(text)) + " characters, and at most " + str(TEXT_MAX) + " fit: keep what helps the next time")
    if fields.get("kind") not in KINDS:
        raise Refused(400, "the kind is rule, decision, recipe or finding")
    if fields.get("scope") not in SCOPES:
        raise Refused(400, "it is for you everywhere (me) or for this workspace (workspace)")
    title, sentence = one_line(fields.get("title") or "-", "the title", TITLE_MAX), one_line(fields.get("description"), "the sentence", SENTENCE_MAX)
    found = {"title": "" if title in ("-", sentence) else title, "description": sentence,
             "tags": tags_of(fields.get("tags")), "text": text, "kind": fields["kind"], "scope": fields["scope"]}
    return found


def refuse_secret(fields, own_tokens=()):
    for where, text in (("the title", fields.get("title")), ("the sentence", fields.get("description")), ("the tags", ", ".join(map(str, fields["tags"])) if isinstance(fields.get("tags"), list) else fields.get("tags")), ("the text", fields.get("text"))):
        kind = board_share.secret_in(str(text or ""), own_tokens)
        if kind:
            raise Refused(409, "Not saved: " + where + (" look like they hold " if where == "the tags" else " looks like it holds ") + kind + ". Take it out first")


def plain_name(title):
    letters = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    parts = re.findall(r"[a-z0-9]+", letters)
    while len(parts) > 1 and len("-".join(parts)) > NAME_MAX - 4:
        parts.pop()
    return "-".join(parts)[:NAME_MAX - 4]


def new_name(title, avoid=(), never=()):
    """A name from the title, with a number when another entry has it, or it is one of `avoid`, and with "-recipe" when it is one of `never`. A title without a Latin letter gets the day."""
    name = plain_name(title) or "entry-" + now_text()[:10]
    name += "-recipe" if name in never else ""
    taken, number = {path.name for path in place().iterdir()} | set(avoid), 1
    while (name if number == 1 else name + "-" + str(number)) in taken:
        number += 1
    return name if number == 1 else name + "-" + str(number)


# What the person says yes to.

def unchanged(name, base):
    """The entry's words now, when they are those the person had before them. The caller holds the lock."""
    text = text_of(name)
    if seen_as(text) != base:
        raise Refused(409, "This item changed meanwhile, on another board or in its file. Your words are still here: look at the item again")
    return text


def put(name, entry, before=None, yes=True, new_words=True, updated=None):
    """Writes the entry, and with `new_words` as a version too. `updated`: its last change, when this is none. `yes`: the person said yes to these words. The caller holds the lock."""
    set_aside_damaged()
    hashes, number, files = approved(), max(version_files(name), default=0), []
    if before is not None and hash_of(before) != hashes.get(name) and hash_of(before) not in [version["hash"] for version in versions(name)]:
        number += 1
        files.append((version_file(name, number), before))   # somebody wrote these in the file, and nothing of theirs is lost
    number += 1 if new_words else 0
    text = composed(dict(entry, name=name, updated=updated or now_text(), version=number))
    if new_words:
        files.append((version_file(name, number), text))
    hashes.pop(name, None)
    write_files(files + [(file_of(name), text), hashes_file(dict(hashes, **({name: hash_of(text)} if yes else {})))])
    return read(name)


def hashes_file(hashes):
    return place() / APPROVED, json.dumps(hashes, indent=1, sort_keys=True) + "\n"


def delete(name, base):
    """The entry goes for good, with every version and every draft of other words for it."""
    with locked():
        unchanged(name, base)
        folder = file_of(name).parent
        if folder.is_symlink():
            raise Refused(409, "the folder of this item is a link to another place: take it out by hand")
        set_aside_damaged()
        write_files([hashes_file({other: kept for other, kept in approved().items() if other != name})])
        shutil.rmtree(folder)
        for draft in drafts():
            if draft.get("entry") == name:
                draft_file(draft["id"]).unlink(missing_ok=True)


def save(fields, project, name=None, base=None, source=None, own_tokens=(), elsewhere=False, avoid=(), never=(), check=None, team=None):
    """The person's yes to these words: a new entry, or those of `name` in place of the ones with the hash `base`. `source`: where a new one comes from (FROM).
    `elsewhere`: an entry of another workspace stays there. `avoid`, `never`: see new_name. `check`: may refuse the entry as it is about to be kept. The field `skill` is the
    tick of a recipe (board_skills.py): without a word about it, it stays as the person said it last. `team`: more of its fields, when the words come from the person's team."""
    tick, fields = fields.get("skill"), checked(fields, own_tokens)
    with locked():
        before = unchanged(name, base) if name else None
        kept = entry_of(name, before, approved()) if name else {}
        entry = dict({field: (kept if name else source or {}).get(field) or "" for field in FROM}, **fields)
        project = kept["workspace"] if elsewhere and kept.get("workspace") else project
        entry["workspace"] = workspace_of(project) if entry["scope"] == "workspace" else ""
        entry.update(onIce=kept.get("onIce", ""), kept=kept.get("kept") or now_text(), trueOn=now_text(), **{field: kept.get(field) or "" for field in TEAM})
        entry.update(team or {})
        entry["skill"] = "yes" if entry["kind"] == "recipe" and (kept.get("skill") if tick is None else tick) else ""
        entry["name"] = name or new_name(fields["title"] or fields["description"], avoid, never)
        if check:
            check(entry)
        if entry["kind"] == "rule" and not entry["onIce"]:
            refuse_full(entry, project, name, before)
        return put(entry["name"], entry, before)


def last_yes(entry):
    """When the person last said that these words are right: with their yes, or with "Still true". An entry from before 0.59.0 has the time of its last change."""
    return entry["trueOn"] or entry["updated"]


def still_true(name, base):
    """The person says that the entry is still true. Its words stay, so this makes no version, and is no yes to words they did not say yes to."""
    with locked():
        before = unchanged(name, base)
        if approved().get(name) != hash_of(before):
            raise Refused(409, "The words of this item are not those you said yes to: look at them first")
        return put(name, dict(parsed(name, before), trueOn=now_text()), before, new_words=False)


def tie(name, team, base=None):
    """The entry says to which card of the team it belongs (`team`: the fields of TEAM), or with empty ones to none. That is no change of the entry: its words, its times and what a page holds of it
    (seen_as) stay. `base`: refused when the entry is another one by now."""
    with locked():
        before = unchanged(name, base) if base else text_of(name)
        entry = parsed(name, before)
        return put(name, dict(entry, **team), before, approved().get(name) == hash_of(before), new_words=False, updated=entry["updated"])


def lay_on_ice(name, base, on, project):
    """An old entry lies aside: it is found no more by a session, and a rule holds no more. It comes back as it was. Words the person did not say yes to
    stay without it."""
    with locked():
        before = unchanged(name, base)
        yes, entry = approved().get(name) == hash_of(before), parsed(name, before)
        if not on and yes and entry["kind"] == "rule":
            refuse_full(entry, entry["workspace"] or project, name)
        return put(name, dict(entry, onIce=now_text() if on else "", trueOn=last_yes(entry)), before, yes, new_words=False)


# Rules, as a session is given them.

def rule_line(entry):
    more = "".join("\n  " + line for line in entry["text"].split("\n")) if entry["text"] else ""
    return "- " + (entry["title"] + ": " if entry["title"] else "") + entry["description"] + more


def size_of(text):
    """Its characters as a hook prints them, counted as Claude Code counts: in JSON a line's end and a quote are two, and so is an emoji (UTF-16)."""
    return len(json.dumps(text, ensure_ascii=False).encode("utf-16-le", "surrogatepass")) // 2 - 2


def rules_of(entries, project):
    """The rules that hold for the sessions of this workspace, the oldest first, so that a new one never takes the place of another."""
    held = [entry for entry in entries if entry["kind"] == "rule" and entry["confirmed"] and not entry["broken"] and not entry["onIce"] and holds_in(entry, project)]
    return sorted(newest_of_each(held), key=lambda entry: (entry["kept"], entry["name"]))


def newest_of_each(entries):
    """Without an entry of the team in older words beside one in newer ones, as when the person took it in two workspaces: a session never has two versions of one card."""
    best = {}
    for entry in entries:
        if entry["teamCard"]:
            card, stands = (entry["teamKey"], entry["teamCard"]), (int(entry["teamVersion"]) if entry["teamVersion"].isdigit() else 0, entry["updated"])
            best[card] = max(best.get(card, (stands, entry["name"])), (stands, entry["name"]))
    return [entry for entry in entries if not entry["teamCard"] or best[(entry["teamKey"], entry["teamCard"])][1] == entry["name"]]


def size_beside(rules_left=99):
    """What stands around the rules at most: the head, the line that they changed, and the one that some did not fit."""
    return size_of("\n".join([RULES_HEAD, RULES_CHANGED, "", RULES_LEFT.format(count=rules_left)]))


def size_of_rules(rules):
    return sum(size_of(rule_line(rule) + "\n") for rule in rules)


def fitting(rules, room=ROOM - BESIDE):
    """The rules that fit whole in this room, and the others."""
    given, left, free = [], [], room - size_beside()
    for rule in rules:
        size = size_of_rules([rule])
        if size <= free:
            given.append(rule)
            free -= size
        else:
            left.append(rule)
    return given, left


def percent_of(rules):
    """How much of the room for rules these take."""
    return -(-100 * size_of_rules(rules) // (ROOM - BESIDE - size_beside()))


def refuse_full(entry, project, name=None, before=None):
    """A rule that does not fit in each workspace where it shall hold is refused, with the one where it does not. One that takes no more room than the words
    before it, and holds nowhere else, always goes in."""
    entries = listing()
    old = next((rule for rule in rules_of([kept for kept in entries if kept["name"] == name], (parsed(name, before)["workspace"] if before else "") or project)), None)
    if old and size_of_rules([entry]) <= size_of_rules([old]) and (old["scope"] == "me" or (entry["scope"], entry["workspace"]) == (old["scope"], old["workspace"])):
        return
    places = [workspace_of(project)] + ([kept["workspace"] for kept in entries if kept["kind"] == "rule" and kept["workspace"]] if entry["scope"] == "me" else [])
    for workspace in dict.fromkeys(places):
        if fitting([rule for rule in rules_of(entries, workspace) if rule["name"] != name] + [entry])[1]:
            where = "in this workspace" if workspace == workspace_of(project) else "in the workspace " + os.path.basename(workspace)
            raise Refused(409, "There is no room for this rule " + where + ": all rules of a workspace together have the room of one message to a session. Make one shorter there, or stop using one")


def told(rule):
    """What names a rule among those a session was given: its words, so that a change of its tags alone tells nobody anything."""
    return hash_of(rule_line(rule))[:16]


def rules_at_start(project, before=(), room=ROOM - BESIDE):
    """(the text for a session that starts or is told again after its conversation was shortened, the rules in it, by `told`). `before`: those it was given
    earlier. Only rules that stand whole in this room are in the text."""
    rules = rules_of(listing(), project)
    given, left = fitting(rules, room)
    if not rules:
        return RULES_GONE if before else "", []
    here = [told(rule) for rule in given]
    head = [RULES_HEAD] + ([RULES_CHANGED] if set(before) - {told(rule) for rule in rules} else [])
    return "\n".join(head + [rule_line(rule) for rule in given] + ([RULES_LEFT.format(count=len(left))] if left else [])), here


def rules_since(project, before):
    """The same for a session in the middle of its work, or ("", None) when it was given just these."""
    rules = [told(rule) for rule in fitting(rules_of(listing(), project))[0]]
    return ("", None) if set(rules) == set(before) else rules_at_start(project, before)


# What a session looks up.

def fold(text):
    return "".join(letter for letter in unicodedata.normalize("NFKD", str(text).lower()) if not unicodedata.combining(letter))


def find(entries, words):
    """The entries that hold every word, those first that have them in the title, the tags or the sentence."""
    words, found = fold(words).split(), []
    for entry in entries:
        near, whole = fold(" ".join([entry["title"], entry["name"], entry["description"]] + entry["tags"])), fold(entry["text"])
        if words and all(word in near or word in whole for word in words):
            found.append((sum(word in near for word in words), entry))
    return [entry for _, entry in sorted(found, key=lambda pair: -pair[0])]


# Drafts.

def new_id():
    return "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(20))


def draft_file(draft_id):
    if not isinstance(draft_id, str) or not re.fullmatch(r"[a-z0-9]{20}", draft_id):
        raise Refused(404, "no draft " + str(draft_id))
    return place() / DRAFTS / (draft_id + ".json")


def read_draft(draft_id):
    try:
        found = json.loads(board_platform.read_text(draft_file(draft_id)))
    except (OSError, ValueError):
        raise Refused(404, "This is not there any more: the person saved it, cancelled it or deleted it. Nothing is left to do for it")
    return found


def drafts(project=None):
    """The drafts, of one workspace or of all, the oldest first."""
    found = []
    for path in sorted((place() / DRAFTS).glob("*.json")) if (place() / DRAFTS).is_dir() else []:
        try:
            draft = json.loads(board_platform.read_text(path))
        except (OSError, ValueError):
            continue
        if isinstance(draft, dict) and (project is None or draft.get("workspace") == workspace_of(project)):
            found.append(draft)
    return sorted(found, key=lambda draft: str(draft.get("at")))


def write_draft(draft, own_tokens=()):
    """The caller holds the lock."""
    refuse_secret(draft["fields"], own_tokens)
    draft = dict(draft, version=hash_of(json.dumps([draft["fields"].get(field) for field in WRITTEN]))[:16])   # a yes names the words it is for
    if len(json.dumps(draft, ensure_ascii=False)) > 4 * TEXT_MAX:
        raise Refused(400, "this is too much for one draft")
    write_files([(draft_file(draft["id"]), json.dumps(draft, ensure_ascii=False, indent=1) + "\n")])
    return draft


def drop_draft(draft_id):
    with locked():
        draft_file(draft_id).unlink(missing_ok=True)
