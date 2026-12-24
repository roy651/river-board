"""What decides whether the person is asked, kept outside the project: the "works without asking" switches, what they said no to, the turns
in which they did, the folders an agent may work in, and the requests set aside with the person's answers to them.

An agent may write in the project, also from its own sandbox, and the board's files are there (.claude/board). While the server runs, its
memory counts. At a start it reads the files, and would believe a switch or a yes that an agent wrote. So the server writes these things to a
file of the person's own too: <river-board's folder>/trust/<of the project's path>.json, mode 0600, in ~/.river-board or $RIVER_BOARD_HOME, which
is outside every sandbox the board starts an agent in (agent_codex.sandbox_in). At a start that file decides:

- A switch is on only when it is on in both. A folder counts, and a request set aside, only when it is there.
- A no counts from either file: one too many only asks.
- An answer to a request set aside counts only as it stands there. Else the question is open again.

A board that was moved or copied has no such file at its new place: drive.json says that there was one (MARK). Its switches are off then, and the page
says so once (meta/settings.switchedOff). The first start of a version that keeps the file takes over what stands in the project, once.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

import board_platform

FOLDER = "trust"
MARK = "trustKept"           # in drive.json
SWITCHED_OFF = "switchedOff"   # in meta/settings, until the person closed the line on the page
ANSWERS_KEPT = 200
FIELDS = ("choice", "reply", "repliedAt")   # of an answer


def place():
    return Path(os.environ.get("RIVER_BOARD_HOME") or Path.home() / ".river-board") / FOLDER


def is_within(folder):
    """Whether an agent that may write in this folder could write there."""
    folder, kept = os.path.realpath(str(folder)), os.path.realpath(str(place()))
    return kept == folder or kept.startswith(folder.rstrip(os.sep) + os.sep)


class Trust:
    """The file of one board. The driver holds the store's lock around each write."""

    def __init__(self, project):
        project = os.path.realpath(str(project))
        self.path = place() / (hashlib.sha256(project.encode("utf-8")).hexdigest()[:32] + ".json")
        self.project = project
        try:
            found = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = None
        self.there = isinstance(found, dict)
        found = found if self.there else {}
        self.kept = {name: found[name] if isinstance(found.get(name), dict) else {} for name in ("switches", "refused", "careful", "folders", "aside", "answers")}
        self.written = None

    def write(self):
        text = json.dumps(dict(self.kept, project=self.project), indent=1)
        if text == self.written:
            return
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary.unlink(missing_ok=True)
            with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
                file.write(text)
            board_platform.replace(temporary, self.path)
            self.written = text
        except OSError as error:  # the board goes on, and asks more after its next start
            print("What the person allowed could not be kept: " + str(error), file=sys.stderr, flush=True)

    def note_answer(self, item_id, item):
        answers = self.kept["answers"]
        answers.pop(item_id, None)
        answers[item_id] = [item.get(field) or "" for field in FIELDS]
        for old in list(answers)[:-ANSWERS_KEPT]:
            del answers[old]

    def is_answer(self, item_id, item):
        return self.kept["answers"].get(item_id) == [item.get(field) or "" for field in FIELDS]


def joined(one, other):
    """Two {session: [thing]}, each thing once."""
    return {name: list(dict.fromkeys([*(one.get(name) or []), *(other.get(name) or [])])) for name in {**one, **other}}


def take_over(kept, trust, marked):
    """Changes `kept`, what drive.json holds, to what counts. True for the first start of a version that keeps the file."""
    if not trust.there and not marked:
        return True
    for name in ("refused", "careful"):
        kept[name] = joined(kept[name], trust.kept[name])
    kept["folders"], kept["aside"] = trust.kept["folders"], trust.kept["aside"]
    return False


def switches_of(settings, adapters):
    return {adapter.DRIVE_ALONE_SETTING: True for adapter in adapters if settings.get(adapter.DRIVE_ALONE_SETTING) is True}


def settle(driver, adapters):
    """At the server's start, before any turn: turns off the switches that are not the person's, asks again what has no answer of theirs, and
    shows each request set aside as it was made."""
    trust, store = driver.trust, driver.store
    with store.lock:
        on = switches_of(driver.settings(), adapters)
        if driver.takes_over:
            trust.kept["switches"] = on
            for item_id in driver.kept["aside"]:
                doc = store.get("items", item_id)
                if doc and doc["data"].get("status") == "answered":
                    trust.note_answer(item_id, doc["data"])
        not_theirs = [adapter for adapter in adapters if adapter.DRIVE_ALONE_SETTING in on and trust.kept["switches"].get(adapter.DRIVE_ALONE_SETTING) is not True]
        if not_theirs:
            off = dict({adapter.DRIVE_ALONE_SETTING: False for adapter in not_theirs}, **{SWITCHED_OFF: [adapter.SHORT_NAME for adapter in not_theirs]})
            store.write([{"op": "update", "collection": "meta", "doc_id": "settings", "data": off}])
        for item_id, kept in driver.kept["aside"].items():
            check_ask(driver, item_id, kept)
        close_folder_questions(driver)
        if on or not driver.takes_over or any(driver.kept[name] for name in ("refused", "careful", "folders", "aside")):
            driver.save()


def check_ask(driver, item_id, kept):
    import board_aside  # they import the driver, which imports this file
    import board_driver
    doc, adapter = driver.store.get("items", item_id), driver.adapter_of(kept.get("session"))
    if doc is None or adapter is None:
        return
    item, made = doc["data"], board_aside.made_again(board_driver.Session(driver, kept["session"], adapter), kept).item
    changes = {} if all(item.get(name) == made[name] for name in ("title", "options")) and (item.get("blocks") or [])[:1] == made["blocks"][:1] else {name: made[name] for name in ("title", "blocks", "options")}
    if item.get("status") == "answered" and not driver.trust.is_answer(item_id, item):
        changes.update(status="open", choice="", reply="", answer="The board started again and does not know this answer as yours. Answer once more.")
    if changes:
        driver.store.write([{"op": "update", "collection": "items", "doc_id": item_id, "data": changes}])


def close_folder_questions(driver):
    """What was written waits still, so the question comes again, with the folder it is about now."""
    import board_driver
    for doc in driver.store.listing("items"):
        if board_driver.is_drive_item(doc) and doc["data"]["drive"].get("hold") == "folder" and doc["data"].get("status") in ("open", "answered"):
            board_driver.Session(driver, doc["data"]["drive"].get("session"), None).close_ask(doc["id"])


def note_writes(driver, writes, adapters):
    """After a write that the server let through: the person's switches, and their answers from the phone page. The caller holds the store's lock."""
    import board_driver
    changed = False
    for write in writes:
        doc_id = str(write.get("doc_id", ""))
        if write.get("collection") == "meta" and doc_id.lower() == "settings":
            driver.trust.kept["switches"], changed = switches_of(driver.settings(), adapters), True
        doc = driver.store.get("items", doc_id) if write.get("collection") == "items" else None
        if doc and board_driver.is_drive_item(doc) and doc["data"].get("status") == "answered":
            driver.trust.note_answer(doc_id, doc["data"])
            changed = True
    if changed:
        driver.save()
