"""The work on a card: the commits a session handed over, its reviews and its test runs.

The records are kept in their own collection, work/<card id>.json, never in the card's document, so a card and its
shared form do not change with them. Only the board's server writes them (POST /api/work/<action>, for `board.py
work`), and they stay on this machine: a snapshot leaves them out, and teammates get counts at most (`counts`).

  {"commits": [{"repo", "subject", "handedAt", "handedAgainAt", "sha", "committedAt", "added", "removed", "files",
                "branch", "on", "notFound"}],
   "notes": [{"kind": "review" or "tests", "text", "at"}]}

A commit starts as the subject of a commit command the person was handed. `sync` looks for it in the repository: a
commit made since handedAt whose subject is exactly that one. An entry with no such commit after 14 days is marked
notFound and not looked for again. `on` names the card whose entry has the commit this one asked for, when the same
command was handed on two cards: a commit counts once.
"""

import os
import re
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from board_cards import Refused

COLLECTION = "work"
SYNC_SECONDS = 600
OPEN_FOR = timedelta(days=14)
SUBJECT_MAX = 500
ADD_SLACK = timedelta(minutes=15)  # `work add` may come this long after the commit
NOTE_MAX = 300
GIT_TIMEOUT = 60
BACKFILL_SLACK = timedelta(days=1)  # an item without an `ask` line is dated by its reply, minutes after the commit
SYNC_LOCK = threading.Lock()    # one sync at a time: the server's own and `board.py work sync`


def iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_time(text):
    """An ISO time as a UTC datetime, or None when it is not one. A time without a zone counts as UTC."""
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


# What a card's record says.

def counts(record):
    """{commits, added, removed, reviews, tests} of one card's record, or None when it has nothing to count. `tests` is
    the last test line whole, or None (board_share.shared_form cuts it). These are the only things about the work that
    leave this machine."""
    made = [entry for entry in record.get("commits") or [] if entry.get("sha")]
    notes = record.get("notes") or []
    reviews = sum(1 for note in notes if note.get("kind") == "review")
    runs = [note["text"] for note in notes if note.get("kind") == "tests"]
    if not (made or reviews or runs):
        return None
    return {"commits": len(made), "added": sum(entry["added"] for entry in made), "removed": sum(entry["removed"] for entry in made),
            "reviews": reviews, "tests": runs[-1] if runs else None}


def for_page(store):
    """{card id: its record with its counts}, for the page and board.py."""
    return {doc["id"]: dict(doc["data"], counts=counts(doc["data"])) for doc in records(store)}


# Recording. Each function runs on the board's server, with its Store.

def record_of(store, card_id):
    """A copy of the card's record to change and save. The card must exist."""
    if not isinstance(card_id, str) or store.get("streams", card_id) is None:
        raise Refused(404, "no card " + str(card_id))
    doc = store.get(COLLECTION, card_id)
    data = doc["data"] if doc else {}
    return {"commits": [dict(entry) for entry in data.get("commits") or []], "notes": list(data.get("notes") or [])}


def save(store, card_id, record):
    store.write([{"op": "set", "collection": COLLECTION, "doc_id": card_id, "data": record}])


def new_commit(repo, subject, handed_at):
    return {"repo": repo, "subject": subject, "handedAt": handed_at, "handedAgainAt": None, "sha": None, "committedAt": None, "added": 0, "removed": 0,
            "files": 0, "branch": None, "on": None, "notFound": False}


def is_open(entry):
    return not entry.get("sha") and not entry.get("notFound")


def add(store, body):
    """`board.py work add`: a commit command handed over now. The same command handed again while its commit is still
    awaited adds no entry, only the time (`handedAgainAt`), since a commit answers the latest hand-over."""
    subject = body.get("subject")
    if not isinstance(subject, str) or not subject.strip() or "\n" in subject.strip() or len(subject) > SUBJECT_MAX:
        raise Refused(400, "a subject is one line of at most " + str(SUBJECT_MAX) + " characters")
    repo = repo_root(body.get("repo"))
    if repo is None:
        raise Refused(400, "not a git repository: " + str(body.get("repo")))
    subject = subject.strip()
    with store.lock:
        record = record_of(store, body.get("card"))
        now = iso(datetime.now(timezone.utc))
        same = next((entry for entry in record["commits"] if is_open(entry) and (entry["repo"], entry["subject"]) == (repo, subject)), None)
        if same is not None:
            same["handedAgainAt"] = now
        else:
            record["commits"].append(new_commit(repo, subject, now))
        save(store, body["card"], record)
    store.tally("rb.cli.work", action="add")
    return {"card": body["card"], "added": same is None}


def note(store, body):
    """`board.py work note`: a review's result, a test run's, or both."""
    given = [(kind, body[kind]) for kind in ("review", "tests") if body.get(kind) is not None]
    if not given or not all(isinstance(text, str) and text.strip() and len(text) <= NOTE_MAX for _, text in given):
        raise Refused(400, "a note is review, tests or both, each a text of at most " + str(NOTE_MAX) + " characters")
    with store.lock:
        record = record_of(store, body.get("card"))
        at = iso(datetime.now(timezone.utc))
        record["notes"] += [{"kind": kind, "text": " ".join(text.split()), "at": at} for kind, text in given]
        save(store, body["card"], record)
    store.tally("rb.cli.work", action="note")
    return {"card": body["card"], "noted": [kind for kind, _ in given]}


# Reading git.

class GitFailed(Exception):
    """git is missing, took too long, or refused the folder."""


def git(repo, *args):
    """What a git command prints. No external diff or text conversion program of the repository is run."""
    command = ["git", "-C", str(repo), "-c", "log.showSignature=false", "-c", "core.fsmonitor=false", *args]
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=GIT_TIMEOUT,
                              env=dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise GitFailed(str(error))
    if done.returncode != 0:
        raise GitFailed(done.stderr.decode("utf-8", "replace").strip())
    return done.stdout.decode("utf-8", "replace")


def repo_root(path):
    """The folder of the repository this path is in, or None. For a worktree it is the main repository's folder, which
    holds the same branches and stays when the worktree is removed. A relative path is refused: the server does not
    share the caller's folder."""
    if not isinstance(path, str) or not Path(path).expanduser().is_absolute():
        return None
    folder = Path(os.path.realpath(Path(path).expanduser()))
    try:
        top = Path(git(folder, "rev-parse", "--show-toplevel").strip())
        common = Path(os.path.normpath(folder / git(folder, "rev-parse", "--git-common-dir").strip()))
    except GitFailed:
        return None
    return str(common.parent if common.name == ".git" else top)


# What counts as held by a branch: the local branches and the remote ones git last fetched. Not a stash, a tag or a
# commit an amend or a rebase left behind.
BRANCHES = ("--branches", "--remotes")


def commits_since(repo, since):
    """The commits on any branch made since then, oldest first, as {sha, authoredAt, committedAt, subject, added,
    removed, files}. The fields are parted by NUL, which no subject and no path can hold; a commit whose dates do not
    read is left out."""
    text = git(repo, "log", *BRANCHES, "--since=" + iso(since), "--numstat", "--no-ext-diff", "--no-textconv", "--format=%x00%H%x00%aI%x00%cI%x00%s%x00")
    parts, found = text.split("\0")[1:], []
    for sha, authored, committed, subject, changes in zip(*[iter(parts)] * 5):
        authored_at, committed_at = parse_time(authored), parse_time(committed)
        if authored_at is None or committed_at is None:
            continue
        files = [line.split("\t", 2) for line in changes.split("\n") if line.count("\t") >= 2]
        lines = [(int(added), int(removed)) for added, removed, _ in files if added.isdigit() and removed.isdigit()]  # a binary file has "-"
        found.append({"sha": sha, "authoredAt": iso(authored_at), "committedAt": iso(committed_at), "subject": subject.strip(),
                      "added": sum(added for added, _ in lines), "removed": sum(removed for _, removed in lines), "files": len(files)})
    return sorted(found, key=lambda commit: commit["committedAt"])


def live_shas(repo, since):
    """The shas a branch holds, of the commits made since then. No diff is read, so it costs little."""
    return set(git(repo, "rev-list", *BRANCHES, "--since=" + iso(since)).split())


def branch_of(repo, sha):
    """The checked out branch when it holds the commit, else the first local branch that does, else None."""
    lines = git(repo, "branch", "--contains", sha, "--format=%(HEAD)%(refname:short)").splitlines()
    names = [line[1:].strip() for line in sorted(lines, key=lambda line: not line.startswith("*")) if not line[1:].strip().startswith("(")]
    return names[0] if names else None


# Finding the commits.

def key_of(entry):
    return entry["repo"], entry["subject"], entry["handedAt"]


def earlier(text, slack):
    return iso(parse_time(text) - slack)


def handed_before(entry, moment):
    """The last time the command was handed at or before this time, or None."""
    return max((at for at in (entry["handedAt"], entry.get("handedAgainAt")) if at and at <= moment), default=None)


def entry_for(commit, waiting):
    """Which waiting entry a commit answers: the one handed last before it was written (its author's time, which an
    amend and a rebase keep), else before it was committed, else the first one recorded within ADD_SLACK after it."""
    same = [(card_id, entry) for card_id, entry in waiting if entry["subject"] == commit["subject"]]
    for moment in (commit["authoredAt"], commit["committedAt"]):
        handed = [pair for pair in same if handed_before(pair[1], moment)]
        if handed:
            return max(handed, key=lambda pair: handed_before(pair[1], moment))
    late = [pair for pair in same if earlier(pair[1]["handedAt"], ADD_SLACK) <= commit["committedAt"]]
    return min(late, key=lambda pair: pair[1]["handedAt"]) if late else None


def match_repo(repo, entries, now):
    """What a sync changes in one repository's entries: {(card id, entry key): the fields to set}. Waiting are the open
    entries, and those of the last 14 days whose commit no branch holds any more (an amend, a rebase): such a one keeps
    its numbers until something takes their place. An entry left without a commit, while a commit it could have meant
    answers another entry, names that entry's card in `on` and counts nothing."""
    recent = [entry["committedAt"] for _, entry in entries if entry.get("sha") and now - parse_time(entry["committedAt"]) <= OPEN_FOR]
    live = live_shas(repo, parse_time(min(recent))) if recent else set()
    gone = [(card_id, entry) for card_id, entry in entries if entry.get("sha") and entry["committedAt"] in recent and entry["sha"] not in live]
    waiting = [(card_id, entry) for card_id, entry in entries if is_open(entry)] + gone
    if not waiting:
        return {}
    made = commits_since(repo, min(parse_time(entry["handedAt"]) for _, entry in waiting) - ADD_SLACK)
    lost = {entry["sha"] for _, entry in gone}
    holders = {entry["sha"]: card_id for card_id, entry in entries if entry.get("sha") and entry["sha"] not in lost}
    changes = {}
    for commit in made:
        answered = entry_for(commit, waiting) if commit["sha"] not in holders else None
        if answered is not None:
            card_id, entry = answered
            waiting.remove(answered)
            holders[commit["sha"]] = card_id
            fields = {key: commit[key] for key in ("sha", "committedAt", "added", "removed", "files")}
            changes[(card_id, key_of(entry))] = dict(fields, branch=branch_of(repo, commit["sha"]), on=None)
    for card_id, entry in waiting:
        expired = now - parse_time(entry["handedAt"]) > OPEN_FOR
        since = earlier(entry["handedAt"], ADD_SLACK) if expired and not entry.get("sha") else entry["handedAt"]
        taken = [commit for commit in made if commit["subject"] == entry["subject"] and commit["committedAt"] >= since and commit["sha"] in holders]
        if taken:
            nothing = {key: value for key, value in new_commit(repo, entry["subject"], entry["handedAt"]).items() if key not in ("repo", "subject", "handedAt", "notFound")}
            changes[(card_id, key_of(entry))] = dict(nothing, on=holders[taken[-1]["sha"]])
    return changes


def records(store):
    """The work documents whose card is still there: a deleted card's record is ignored."""
    return [doc for doc in store.listing(COLLECTION) if store.get("streams", doc["id"]) is not None]


def sync(store, now=None):
    """Looks for every awaited commit in its repository and fills its entry (match_repo). git runs without the store's
    lock. Returns {matched, notFound, open, failed: {repo: why}}."""
    now = now or datetime.now(timezone.utc)
    with SYNC_LOCK:
        entries = [(doc["id"], entry) for doc in records(store) for entry in doc["data"].get("commits") or []]
        waiting = [(card_id, entry) for card_id, entry in entries if is_open(entry)]
        changes, failed = {}, {}  # (card id, entry key) -> the fields to set
        for repo in dict.fromkeys(entry["repo"] for _, entry in entries):
            try:
                changes.update(match_repo(repo, [pair for pair in entries if pair[1]["repo"] == repo], now))
            except GitFailed as error:
                failed[repo] = str(error)
        matched = sum(1 for fields in changes.values() if fields["sha"])
        still, not_found = 0, 0
        for card_id, entry in waiting:
            key = (card_id, key_of(entry))
            if (changes.get(key) or {}).get("sha"):
                continue
            if now - parse_time(entry["handedAt"]) > OPEN_FOR:
                changes[key] = dict(changes.get(key) or {}, notFound=True)
                not_found += 1
            else:
                still += 1
        fill(store, changes)
        if matched:
            store.tally("rb.cli.work", matched, action="matched")
        return {"matched": matched, "notFound": not_found, "open": still, "failed": failed}


def fill(store, changes):
    """Writes what a sync found into the records as they are now, and only what differs: an entry added meanwhile
    stays, and a sync that finds nothing new writes nothing."""
    with store.lock:
        for card_id in dict.fromkeys(card_id for card_id, _ in changes):
            doc = store.get(COLLECTION, card_id)
            commits = [dict(entry, **changes.get((card_id, key_of(entry)), {})) for entry in doc["data"]["commits"]]
            if commits != doc["data"]["commits"]:
                save(store, card_id, dict(doc["data"], commits=commits))


# The backfill: commit commands handed over before this record existed, read from the texts of items and talk lines.

QUOTED = r""""(?:[^"\\]|\\.)*"|'[^']*'"""
CD_OR_COMMIT = re.compile(r"(?:^|[\n;&|(`])[ \t]*cd[ \t]+(?P<cd>" + QUOTED + r"|[^\s;&|)`]+)"
                          r"|\bgit(?:[ \t]+-C[ \t]+(?P<folder>" + QUOTED + r"|\S+))?[ \t]+commit\b(?:[ \t]+(?!-a?m\b|--message\b)[^\s;&|]+)*"
                          r"[ \t]+(?:-a?m|--message)[ \t=]*(?P<subject>" + QUOTED + r")")


def unquoted(text):
    if text.startswith("'"):
        return text[1:-1]
    if text.startswith('"'):
        return re.sub(r'\\(["\\$`])', r"\1", text[1:-1])
    return text


def commit_commands(text, base):
    """(folder, subject) of each `git commit -m "<subject>"` in the text, in the folder the last `cd` before it (or its
    own -C) names. A relative folder counts from the one before it, the first from `base`. A command with no folder,
    or a subject the shell builds, is left out."""
    folder, found = None, []
    for match in CD_OR_COMMIT.finditer(text):
        named = match.group("cd") or match.group("folder")
        here = os.path.normpath(os.path.join(folder or base, os.path.expanduser(unquoted(named)))) if named else folder
        if match.group("cd"):
            folder = here
            continue
        subject = unquoted(match.group("subject")).split("\n", 1)[0].strip()
        if here and subject and "$(" not in subject:
            found.append((here, subject))
    return found


def block_texts(blocks):
    for block in blocks if isinstance(blocks, list) else []:
        value = block.get("v") if isinstance(block, dict) else None
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            yield from (entry for entry in value if isinstance(entry, str))


def handed_texts(store):
    """(card id, when, text) of every item and talk line. An item was handed over at the earliest time it has: its
    first `ask` line, else the times on it; one with none counts from its card's first line."""
    talk = [doc["data"] for doc in store.listing("talk")]
    first_line, asked = {}, {}
    for line in talk:
        at = parse_time(line.get("at"))
        if at is None:
            continue
        first_line[line.get("stream")] = min(at, first_line.get(line.get("stream"), at))
        if line.get("item"):
            asked[line["item"]] = min(at, asked.get(line["item"], at))
        yield line.get("stream"), at, str(line.get("text") or "")
    for doc in store.listing("items"):
        item = doc["data"]
        times = [asked.get(doc["id"])] + [parse_time(item.get(field)) for field in ("at", "repliedAt", "updatedAt")]
        at = min((moment for moment in times if moment), default=first_line.get(item.get("stream")))
        if at is not None:
            yield item.get("stream"), at, "\n".join(list(block_texts(item.get("blocks"))) + [str(item.get("answer") or "")])


def backfill(store, base):
    """Records the commit commands found in items and talk lines, each subject of a repository once, on the card that
    had it first, then syncs. Run again it adds nothing. Returns {found, added, noRepo, matched, notFound, open}:
    the subjects found, the ones added now, the ones whose folder is no repository here, and the sync's counts."""
    earliest = {}  # (folder, subject) -> (when, card id)
    for card_id, at, text in handed_texts(store):
        if store.get("streams", card_id) is None:
            continue
        for command in commit_commands(text, base):
            if command not in earliest or at < earliest[command][0]:
                earliest[command] = (at, card_id)
    roots = {folder: repo_root(folder) for folder in {folder for folder, _ in earliest}}
    added, seen = 0, set()
    with store.lock:
        known = {(entry["repo"], entry["subject"]) for doc in records(store) for entry in doc["data"].get("commits") or []}
        for (folder, subject), (at, card_id) in sorted(earliest.items(), key=lambda pair: pair[1][0]):
            command = (roots[folder] or folder, subject)
            seen.add(command)
            if roots[folder] is None or command in known:
                continue
            known.add(command)
            record = record_of(store, card_id)
            record["commits"].append(new_commit(roots[folder], subject, iso(at - BACKFILL_SLACK)))
            save(store, card_id, record)
            added += 1
    no_repo = sum(1 for folder, _ in seen if folder not in roots.values())
    return dict(sync(store), found=len(seen), added=added, noRepo=no_repo)
