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

A draft is not kept yet: a file of its own in DRAFTS, which a session may write too. board_keep.py makes one from what stands on a board.
"""

import contextlib
import hashlib
import json
import os
import re
import secrets
import string
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import board_platform
import board_share
from board_cards import Refused

FOLDER, FILE, VERSIONS = "knowledge", "SKILL.md", "versions"
APPROVED, DRAFTS, LOCK = ".approved.json", ".drafts", ".lock"   # no entry's name starts with a dot
LOCK_SECONDS = 10
KINDS = ("rule", "decision", "recipe", "finding")
SCOPES = ("me", "workspace")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
NAME_MAX, TITLE_MAX, SENTENCE_MAX, TEXT_MAX = 64, 90, 400, 8000
TAGS_MAX, TAG_MAX = 12, 30
DRAFTS_MAX = 100
# What a session is given at its start. The page says when it is full, and what does not fit any more.
RULES_MAX, RULES_BYTES = 60, 12 * 1024
RULES_KEY = "rules "     # in hooks_handed.json, before the key of the rules a session was given last
NO_RULES = "none"
RULES_HEAD = ("river-board: the rules of the person you work for. They said yes to these words themselves, and the rules hold for all you do in this "
              "workspace. Where a rule and a file of this project (CLAUDE.md, AGENTS.md or one it names) say different things, the file wins: go by "
              "the file, and say on your card that the two differ. Give the rules to every sub-agent you start.")
RULES_CHANGED = "The rules changed since you were given them. These hold now, and no others:"
RULES_GONE = "river-board: the person took back the rules you were given. None of them holds any more."

# The fields of the head's metadata, in this order, and the entry's own name for each.
METADATA = (("title", "title"), ("kind", "kind"), ("scope", "scope"), ("workspace", "workspace"), ("tags", "tags"), ("from-card", "fromCard"), ("from-stream", "fromStream"),
            ("from-item", "fromItem"), ("from-workspace", "fromWorkspace"), ("from-by", "fromBy"), ("from-date", "fromDate"), ("from-words", "fromWords"), ("kept", "kept"), ("updated", "updated"), ("version", "version"),
            ("on-ice", "onIce"))
FROM = tuple(field for _, field in METADATA if field.startswith("from"))
WRITTEN = ("title", "description", "text", "tags", "kind", "scope")   # what the person or their agent writes


def place():
    return Path(os.environ.get("RIVER_BOARD_HOME") or Path.home() / ".river-board") / FOLDER


def now_text():
    """To the microsecond: the drawer and the rules go by the order in which entries were kept, and two can come within a millisecond."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def workspace_of(project):
    return os.path.realpath(str(project))


def hash_of(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@contextlib.contextmanager
def locked():
    """One writer at a time, over all boards of the person."""
    place().mkdir(parents=True, exist_ok=True, mode=0o700)
    deadline = time.monotonic() + LOCK_SECONDS
    with open(place() / LOCK, "a") as lock:   # closing the file gives the lock back
        while not board_platform.lock_exclusive(lock):
            if time.monotonic() > deadline:
                raise Refused(503, "another board is writing to your knowledge. Try again in a moment")
            time.sleep(0.02)
        yield


def write_file(path, text):
    """The whole file or nothing, readable by the person only. The caller holds the lock."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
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
    """The entry in a file. One that somebody changed by hand can lack what an entry has: `broken` says so."""
    found, metadata, body = {}, {}, text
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
    entry = {field: metadata.get(key, "") for key, field in METADATA}
    entry.update(name=name, description=found.get("description", ""), text=body.strip("\n"), tags=[tag.strip() for tag in entry["tags"].split(",") if tag.strip()])
    entry["broken"] = not (entry["title"] and entry["description"] and entry["kind"] in KINDS and entry["scope"] in SCOPES)
    entry["title"] = entry["title"] or name
    return entry


def approved():
    try:
        found = json.loads(board_platform.read_text(place() / APPROVED))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def file_of(name):
    if not isinstance(name, str) or len(name) > NAME_MAX or not NAME.fullmatch(name):
        raise Refused(404, "no entry " + str(name))
    return place() / name / FILE


def text_of(name):
    """The words of the entry's file as they stand on the disk now."""
    try:
        return board_platform.read_text(file_of(name))
    except (OSError, UnicodeDecodeError):
        raise Refused(404, "no entry " + name)


def entry_of(name, text, yes):
    """The entry with what the board knows of it: `hash` of the file, and `confirmed`, whether these are the words the person said yes to."""
    now = hash_of(text)
    return dict(parsed(name, text), hash=now, confirmed=yes.get(name) == now)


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
            text = board_platform.read_text(path)
        except (OSError, UnicodeDecodeError):
            continue
        found.append(dict(parsed(name, text), n=number, hash=hash_of(text)))
    return found


def keep_version(name, text):
    """The number under which these words are kept. The caller holds the lock."""
    number = max(version_files(name), default=0) + 1
    write_file(file_of(name).parent / VERSIONS / ("%04d.md" % number), text)
    return number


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
    """What was written, put in order, or Refused with what is wrong with it."""
    text = str(fields.get("text") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > TEXT_MAX:
        raise Refused(400, "the text has " + str(len(text)) + " characters, and at most " + str(TEXT_MAX) + " fit: keep what helps the next time")
    if fields.get("kind") not in KINDS:
        raise Refused(400, "the kind is rule, decision, recipe or finding")
    if fields.get("scope") not in SCOPES:
        raise Refused(400, "it is for you everywhere (me) or for this workspace (workspace)")
    found = {"title": one_line(fields.get("title"), "the title", TITLE_MAX), "description": one_line(fields.get("description"), "the sentence", SENTENCE_MAX),
             "tags": tags_of(fields.get("tags")), "text": text, "kind": fields["kind"], "scope": fields["scope"]}
    refuse_secret(found, own_tokens)
    return found


def refuse_secret(fields, own_tokens=()):
    for where, text in (("the title", fields.get("title")), ("the sentence", fields.get("description")), ("the tags", ", ".join(fields.get("tags") or [])), ("the text", fields.get("text"))):
        kind = board_share.secret_in(str(text or ""), own_tokens)
        if kind:
            raise Refused(409, "Not kept: " + where + " looks like it holds " + kind + ". Take it out first")


def new_name(title):
    """A name from the title, with a number when another entry has it. A title without a Latin letter gets the day."""
    letters = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    parts = re.findall(r"[a-z0-9]+", letters)
    while len(parts) > 1 and len("-".join(parts)) > NAME_MAX - 4:
        parts.pop()
    name = "-".join(parts)[:NAME_MAX - 4] or "entry-" + now_text()[:10]
    taken, number = {path.name for path in place().iterdir()}, 1
    while (name if number == 1 else name + "-" + str(number)) in taken:
        number += 1
    return name if number == 1 else name + "-" + str(number)


# What the person says yes to.

def unchanged(name, base):
    """The entry's words now, when they are those the person had before them. The caller holds the lock."""
    text = text_of(name)
    if hash_of(text) != base:
        raise Refused(409, "This entry changed meanwhile, on another board or in its file. Your words are still here: look at the entry again")
    return text


def put(name, entry, before=None, yes=True, new_words=True):
    """Writes the entry, and with `new_words` as a version too. `yes`: the person said yes to these words. The caller holds the lock."""
    hashes = approved()
    if before is not None and hash_of(before) != hashes.get(name) and hash_of(before) not in [version["hash"] for version in versions(name)]:
        keep_version(name, before)   # somebody wrote these in the file, and nothing of theirs is lost
    entry = dict(entry, name=name, updated=now_text(), version=max(version_files(name), default=0) + (1 if new_words else 0))
    text = composed(entry)
    if new_words:
        keep_version(name, text)
    write_file(file_of(name), text)
    hashes.pop(name, None)
    write_file(place() / APPROVED, json.dumps(dict(hashes, **({name: hash_of(text)} if yes else {})), indent=1, sort_keys=True) + "\n")
    return read(name)


def save(fields, project, name=None, base=None, source=None, own_tokens=(), elsewhere=False):
    """The person's yes to these words: a new entry, or those of `name` in place of the ones with the hash `base`. `source`: where a new one comes from (FROM).
    `elsewhere`: an entry of another workspace stays there."""
    fields = checked(fields, own_tokens)
    with locked():
        before = unchanged(name, base) if name else None
        kept = parsed(name, before) if name else {}
        entry = dict({field: (kept if name else source or {}).get(field) or "" for field in FROM}, **fields)
        project = kept["workspace"] if elsewhere and kept.get("workspace") else project
        entry["workspace"] = workspace_of(project) if entry["scope"] == "workspace" else ""
        entry.update(onIce=kept.get("onIce", ""), kept=kept.get("kept") or now_text())
        if entry["kind"] == "rule" and not entry["onIce"]:
            refuse_full(entry, project, name)
        return put(name or new_name(fields["title"]), entry, before)


def lay_on_ice(name, base, on, project):
    """An old entry lies aside: it is found no more by a session, and a rule holds no more. It comes back as it was. Words the person did not say yes to
    stay without it."""
    with locked():
        before = unchanged(name, base)
        yes, entry = approved().get(name) == hash_of(before), parsed(name, before)
        if not on and yes and entry["kind"] == "rule":
            refuse_full(entry, entry["workspace"] or project, name)
        return put(name, dict(entry, onIce=now_text() if on else ""), before, yes, new_words=False)


# Rules, as a session is given them.

def rule_line(entry):
    more = "".join("\n  " + line for line in entry["text"].split("\n")) if entry["text"] else ""
    return "- " + entry["title"] + ": " + entry["description"] + more


def rules_of(entries, project):
    """The rules that hold for the sessions of this workspace, the oldest first, so that a new one never takes the place of another."""
    held = [entry for entry in entries if entry["kind"] == "rule" and entry["confirmed"] and not entry["broken"] and not entry["onIce"] and holds_in(entry, project)]
    return sorted(held, key=lambda entry: (entry["kept"], entry["name"]))


def fitting(rules):
    """The rules that fit in what a session is given, and the others."""
    given, left, size = [], [], 0
    for rule in rules:
        more = len(rule_line(rule).encode("utf-8")) + 1
        if len(given) < RULES_MAX and size + more <= RULES_BYTES:
            given.append(rule)
            size += more
        else:
            left.append(rule)
    return given, left, size


def refuse_full(entry, project, name=None):
    others = [rule for rule in rules_of(listing(), project) if rule["name"] != name]
    given, left, size = fitting(others)
    if left or len(given) >= RULES_MAX or size + len(rule_line(entry).encode("utf-8")) + 1 > RULES_BYTES:
        raise Refused(409, "There is no room for one more rule: a session is given at most " + str(RULES_MAX) + " rules and " + str(RULES_BYTES // 1024) + " KB. Make one shorter, or put one on ice")


def rules_text(project):
    """What a session of this workspace is given, "" without a rule, and the key of these rules, which changes with them."""
    given, left, _ = fitting(rules_of(listing(), project))
    if not given:
        return "", NO_RULES
    more = ["(" + str(len(left)) + " more " + ("rule does" if len(left) == 1 else "rules do") + " not fit here. Read them with: board.py knowledge list --kind rule)"] if left else []
    return "\n".join([rule_line(rule) for rule in given] + more), hash_of("\n".join(rule["hash"] for rule in given + left))[:16]


def rules_at_start(project):
    """(the text for a session that starts, or is told again after its conversation was shortened, their key)."""
    text, key = rules_text(project)
    return (RULES_HEAD + "\n" + text if text else ""), key


def rules_since(project, given):
    """(the text, their key) for a session in the middle of its work that was `given` this key, None when it was given none. "" when nothing changed."""
    text, key = rules_text(project)
    if key == (given or NO_RULES):
        return "", key
    return (RULES_HEAD + ("\n" + RULES_CHANGED if given not in (None, NO_RULES) else "") + "\n" + text if text else RULES_GONE), key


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
        raise Refused(404, "This draft is not there any more: the person kept it or threw it away. Nothing is left to do for it")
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
    if len(json.dumps(draft)) > 4 * TEXT_MAX:
        raise Refused(400, "this is too much for one draft")
    write_file(draft_file(draft["id"]), json.dumps(draft, ensure_ascii=False, indent=1) + "\n")
    return draft


def drop_draft(draft_id):
    with locked():
        draft_file(draft_id).unlink(missing_ok=True)
