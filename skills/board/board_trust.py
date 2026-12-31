"""What decides whether the person is asked, kept outside the project: the "works without asking" switches, what they said no to, the turns
in which they did, the folders an agent may work in, the requests set aside with the person's answers to them, the folders whose files
the page may open (board_files.py), and where the team's folder lies on this computer (board_teamfiles.py).

An agent may write in the project, also from its own sandbox, and the board's files are there (.claude/board). While the server runs, its
memory counts. At a start it reads the files, and would believe a switch or a yes that an agent wrote. So the server writes these things to a
file of the person's own too: <river-board's folder>/trust/<of the project's path>.json, mode 0600, in ~/.river-board or $RIVER_BOARD_HOME, which
is outside every sandbox the board starts an agent in (agent_codex.sandbox_in). At a start that file decides:

- A switch is on only when it is on in both. A folder counts, and a request set aside, only when it is there.
- A no counts from either file: one too many only asks.
- An answer to a request set aside counts only as it stands there. Else the question is open again.

A board that was moved or copied has no such file at its new place: drive.json says that there was one (MARK). Its switches are off then, and the page
says so once (meta/settings.switchedOff). The first start of a version that keeps the file takes over what stands in the project, once. Only where
drive.json is there: it stays out of git, so a board that came with a clone brings no switch along.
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
        self.kept = {name: found[name] if isinstance(found.get(name), dict) else {} for name in ("switches", "refused", "careful", "folders", "aside", "answers", "openFrom", "teamFolders", "teamFiles")}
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


def texts_of(things):
    """The texts in a list of a file that an agent may have written, whatever else stands there."""
    return [thing for thing in things if isinstance(thing, str)] if isinstance(things, list) else []


def joined(one, other):
    """Two {session: [text]}, each text once."""
    return {name: list(dict.fromkeys(texts_of(one.get(name)) + texts_of(other.get(name)))) for name in {**one, **other}}


def take_over(kept, trust, there, marked):
    """Changes `kept`, what drive.json holds, to what counts. True for the first start of a version that keeps the file. `there`: drive.json is."""
    if there and not trust.there and not marked:
        for name in ("refused", "careful"):
            kept[name] = joined(kept[name], {})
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
        theirs = {switch: True for switch in on if trust.kept["switches"].get(switch) is True}
        turn_off(driver, [adapter for adapter in adapters if adapter.DRIVE_ALONE_SETTING in on and adapter.DRIVE_ALONE_SETTING not in theirs])
        trust.kept["switches"] = theirs  # one that is off in the project is off here too, so that nothing brings it back
        for item_id, kept in list(driver.kept["aside"].items()):
            try:
                check_ask(driver, item_id, kept)
            except Exception as error:  # this request is not set aside any more, so the agent asks for it again
                print("A request set aside could not be read: " + repr(error), file=sys.stderr, flush=True)
                del driver.kept["aside"][item_id]
        close_folder_questions(driver)
        if driver.had_file or trust.there or on:
            driver.save()


def turn_off(driver, adapters):
    """Turns off the switches of these agents in the project, and has the page say so."""
    if adapters:
        off = dict({adapter.DRIVE_ALONE_SETTING: False for adapter in adapters}, **{SWITCHED_OFF: [adapter.SHORT_NAME for adapter in adapters]})
        driver.store.write([{"op": "update", "collection": "meta", "doc_id": "settings", "data": off}])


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
            pressed = switches_of(write.get("data") or {}, adapters)
            if driver.asks_always and pressed:  # the start could not check the others, so only what the person pressed now is on
                driver.asks_always = False
                on = switches_of(driver.settings(), adapters)
                turn_off(driver, [adapter for adapter in adapters if adapter.DRIVE_ALONE_SETTING in on and adapter.DRIVE_ALONE_SETTING not in pressed])
            if not driver.asks_always:
                driver.trust.kept["switches"], changed = switches_of(driver.settings(), adapters), True
        doc = driver.store.get("items", doc_id) if write.get("collection") == "items" else None
        if doc and board_driver.is_drive_item(doc) and doc["data"].get("status") == "answered":
            driver.trust.note_answer(doc_id, doc["data"])
            changed = True
    if changed:
        driver.save()
