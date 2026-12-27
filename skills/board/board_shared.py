"""Discussions: cards that belong to the team and not to one member (river_hub.py, "Team cards"). `SharedCards` keeps this board's copy
of them, answers the page, and says which lines are new to the person. `link` is the board's board_team.TeamLink.

A discussion is never a card of the board: it is in no collection of the store, so no command, wake line, hook or prompt has it. The page
alone reads and posts here (board_server.py asks for the page's own address in Origin). As with teammates' notes this is a rule of the
board's commands, not a wall: the files on the disk hold the words.

Files, all readable by the owner only:
  data/team_cards/<card id>.json   the copy of one discussion, {card, lines}, beside the team's cache
  data/team_cards.json             {can, fetchedAt, gone}: whether the hub keeps discussions, and when it last answered, and
                                   who deleted which discussion ({<card id>: name})
  team_marks.json                  the person's own: {cards: {<card id>: {read, line, names, follow, mute}}, refused: [...], left: [...]}. `read` is
                                   the number of the last chat line they saw and `line` its id, `names` the ids of the lines naming them
                                   that they saw, `refused` holds their lines that the hub did not take, with why, and `left`
                                   those from a team the board has left since

The copy follows the hub by each card's `stamp`: the list is compared at each connect and on `resync`, and one card is read at an event
`shared`. A chat line goes out through the outbox of the link, with the page's press as its id, so it also waits for a hub that is away.
All else needs the hub's answer at once.

The person follows a card they started, wrote on or were named in, and one they pressed Follow on. Its lines by others are new until the
page showed them. Mute stops that, but never for a line that names the person, which is read once that very line was on the screen. Such a line goes to their phone: meta/named has who and
when, and no word of it, for the home session's waiter."""

import hashlib
import http.client
import json
import re
import shutil
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone

import board_notes
import board_team
from board_cards import Refused

FEATURE = "shared"             # in the hub's `can`, in the header X-River-Features, and the kind of the event
KIND = "discussion"            # the one kind of team card shown so far
LINE = "/api/shared/line"      # the only path of these in the outbox
FOLDER, STATE_FILE, MARKS_FILE = "team_cards", "team_cards.json", "team_marks.json"
NAMED = "named"                # the document in meta with the lines that name the person
PUSH_WITHIN = timedelta(hours=12)  # an older one is no news for the phone: this board was off, or new to the team
NAMED_MOST = 20
TITLE_MAX, OUTCOME_MAX = 500, 500      # as the hub has them
OWNER_SILENT = timedelta(days=7)
CARD_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")  # what the hub takes as an id. It is the name of a file here
AWAY = "the team's server does not answer"
OLDER_HUB = "the team's server is older than 0.55.0 and keeps no discussions"
GONE = "this discussion is not there any more"
RETRY_FIRST, RETRY_MOST = 2, 60  # seconds until a pass that failed is tried again


class Changed(Refused):
    """The hub refused an edit that began from an older summary. `present` is the one that is there now."""

    def __init__(self, message, present):
        super().__init__(409, message)
        self.present = present


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def hub_can(hello):
    can = hello.get("can") if isinstance(hello, dict) else None
    return isinstance(can, list) and FEATURE in can


def person_id(person):
    return person.get("id") if isinstance(person, dict) else None


def one_line(text):
    return " ".join(text.split()) if isinstance(text, str) else ""


class SharedCards:
    def __init__(self, link):
        self.link = link
        self.lock = threading.RLock()       # the copy and the marks. Never held across a call to the hub, nor when the link's lock is asked for
        self.reading = threading.Lock()     # one reader of the hub at a time: the loop, or a press that wants to see what it did
        self.wake = threading.Event()
        self.all_due = True                 # the list is compared at the next pass
        self.changed = {}                   # card id -> its stamp, as an event or an answer named it since
        self.landed = {}                    # press -> the line the hub took, until the copy has it
        self.cards = {}                     # card id -> {card, lines}
        self.can, self.fetched_at, self.gone = False, None, {}
        self.load()

    # The copy.

    def data(self):
        return self.link.board_dir / "data"

    def file_of(self, card_id):
        return self.data() / FOLDER / (card_id + ".json")

    def load(self):
        kept = self.read(self.data() / STATE_FILE)
        self.can, self.fetched_at, self.gone = kept.get("can") is True, kept.get("fetchedAt"), kept.get("gone") if isinstance(kept.get("gone"), dict) else {}
        for path in sorted((self.data() / FOLDER).glob("*.json")):
            held = self.read(path)
            if isinstance(held.get("card"), dict) and isinstance(held.get("lines"), list) and held["card"].get("id") == path.stem:
                self.cards[path.stem] = held

    @staticmethod
    def read(path):
        """A file's fields, {} when it is not there or cannot be read: it is a copy, which the next pass brings again."""
        try:
            kept = board_team.read_file(path, {})
        except board_team.LocalFile:
            return {}
        return kept if isinstance(kept, dict) else {}

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        board_team.files_tried(lambda: board_team.private_write(path, data))

    def heard(self, event):
        """The event `shared`: this card changed."""
        with self.lock:
            held = self.cards.get(event.get("card"))
            if held and held["card"].get("stamp") == event.get("stamp"):
                return
            self.changed[event.get("card")] = event.get("stamp")
        self.wake.set()

    def compare_all(self):
        """At each connect to the hub, and on `resync`."""
        self.all_due = True
        self.wake.set()

    def loop(self):
        """The thread that keeps the copy."""
        pause = RETRY_FIRST
        while True:
            self.wake.wait(timeout=pause if self.all_due else None)
            self.wake.clear()
            try:
                if self.link.state != "connected" or self.link.team() is None:
                    time.sleep(0.2)
                    continue  # the next connect wakes this again
                self.follow_hub()
                pause = RETRY_FIRST
            except (Refused, OSError, http.client.HTTPException) as error:
                self.all_due, pause = True, min(pause * 2, RETRY_MOST)
                print("The discussions were not read: " + str(error), file=sys.stderr, flush=True)
            except Exception:  # an answer of an unexpected shape: the thread stays
                traceback.print_exc()
                self.all_due, pause = True, min(pause * 2, RETRY_MOST)

    def follow_hub(self):
        """One pass: the whole list when it is due, else the cards the events named."""
        with self.reading:
            membership = self.link.cache_generation
            if self.all_due:
                self.all_due = False
                with self.lock:
                    self.changed = {}
                self.read_all(membership)
            while True:
                with self.lock:
                    if not self.changed:
                        break
                    card_id, stamp = self.changed.popitem()
                    held = self.cards.get(card_id)
                if not held or held["card"].get("stamp") != stamp:  # else a press has read it meanwhile
                    self.fetch(card_id, membership)
        self.said_changed()

    def read_all(self, membership):
        can = hub_can(self.link.ask_hub("GET", "/api/hello"))
        listed = self.link.ask_hub("GET", "/api/shared")["cards"] if can else []
        there = {card["id"]: card for card in listed if card.get("kind") == KIND and "deleted" not in card}
        with self.lock:
            self.on_the_same_team(membership)
            self.can = can
            self.gone = {card["id"]: card["deleted"]["by"]["name"] for card in listed if card.get("kind") == KIND and "deleted" in card}
            gone = [card_id for card_id in self.cards if card_id not in there] if can else []  # a hub that went back a version keeps them, and so does the copy
            due = [card_id for card_id, card in there.items() if (self.cards.get(card_id) or {"card": {}})["card"].get("stamp") != card.get("stamp")]
        for card_id in gone:
            self.drop(card_id)
        for card_id in due:
            self.fetch(card_id, membership)
        self.answered(membership)

    def answered(self, membership):
        with self.lock:
            self.on_the_same_team(membership)
            self.fetched_at = now_text()
            self.keep_state()

    def keep_state(self):
        """Called with the lock."""
        self.write(self.data() / STATE_FILE, {"can": self.can, "fetchedAt": self.fetched_at, "gone": self.gone})

    def on_the_same_team(self, membership):
        """Called with the lock before the copy changes: what was read of a team the board left meanwhile is not kept."""
        if self.link.cache_generation != membership:
            raise Refused(409, "the board left the team meanwhile")

    def fetch(self, card_id, membership):
        """Reads one card: its lines from the last one held on, or all of them when that one, or an earlier one, is another now."""
        if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
            return
        with self.lock:
            held = self.cards.get(card_id)
        found = self.from_hub(card_id, held["lines"][-1]["n"] if held and held["lines"] else None)
        if found and held and held["lines"]:
            last, taken_back = held["lines"][-1], {line["n"] for line in held["lines"] if "withdrawn" in line}
            same = found["lines"] and (found["lines"][0]["n"], found["lines"][0].get("stamp")) == (last["n"], last.get("stamp"))
            if same and {n for n in found["withdrawn"] if n <= last["n"]} == taken_back:
                found["lines"] = held["lines"] + found["lines"][1:]
            else:
                found = self.from_hub(card_id, None)
        if found is None:
            self.drop(card_id)
            return
        with self.lock:
            self.on_the_same_team(membership)
            self.mark_the_same(card_id, found["lines"])
            self.cards[card_id] = {"card": found["card"], "lines": found["lines"]}
            self.write(self.file_of(card_id), self.cards[card_id])
            for line in found["lines"]:
                self.landed.pop(line["id"], None)

    def mark_the_same(self, card_id, lines):
        """The read mark goes back to the last line that is the same as before, when other lines stand under its number now, or none: the
        hub's data was restored from a backup. A line is told by its id, which stays when it is taken back. Called with the lock,
        before the copy is replaced."""
        marks = self.marks()
        mark, now = marks["cards"].get(card_id) or {}, {line["n"]: line["id"] for line in lines}
        if not mark.get("read") or now.get(mark["read"]) == mark.get("line"):
            return
        held = (self.cards.get(card_id) or {"lines": []})["lines"]
        same = max((line["n"] for line in held if line["n"] <= mark["read"] and now.get(line["n"]) == line["id"]), default=0)
        marks["cards"][card_id] = dict(mark, read=same, line=now.get(same))
        self.keep_marks(marks)

    def from_hub(self, card_id, start):
        """{card, lines, withdrawn} with the lines from number `start` on, or None for a card that is gone, or of another kind. The card's
        stamp is that of the first part: when it changes between two parts, its event brings it again."""
        first, lines = None, []
        while True:
            try:
                answer = self.link.ask_hub("GET", "/api/shared/card?id=" + card_id + ("&from=" + str(start) if start else ""))
            except Refused as refusal:
                if refusal.status == 404:
                    return None
                raise
            if "deleted" in answer["card"] or answer["card"].get("kind") != KIND:
                if "deleted" in answer["card"]:
                    with self.lock:
                        self.gone[card_id] = answer["card"]["deleted"]["by"]["name"]
                        self.keep_state()
                return None
            first = first or answer
            lines += answer["lines"]
            start = answer.get("next")
            if not start:
                return {"card": first["card"], "lines": lines, "withdrawn": first["withdrawn"]}

    def drop(self, card_id):
        with self.lock:
            self.cards.pop(card_id, None)
            self.file_of(card_id).unlink(missing_ok=True)
            marks = self.marks()
            if marks["cards"].pop(card_id, None) is not None:
                self.keep_marks(marks)

    def forget(self):
        """The board left the team: its copy goes, and the marks, whose cards are gone with it. The person's lines that were never posted stay,
        to be copied."""
        with self.lock:
            self.cards, self.changed, self.landed, self.can, self.fetched_at, self.all_due, self.gone = {}, {}, {}, False, None, True, {}
            (self.data() / STATE_FILE).unlink(missing_ok=True)
            marks = self.marks()
            if marks["refused"] or marks["left"]:
                self.keep_marks({"cards": {}, "refused": [], "left": marks["left"] + marks["refused"]})
            else:
                (self.link.board_dir / MARKS_FILE).unlink(missing_ok=True)
            shutil.rmtree(self.data() / FOLDER, ignore_errors=True)
        self.said_changed()

    def said_changed(self):
        """Tells the board's pages that something here changed, and no word of it, and notes who named the person."""
        if self.link.store is not None:
            self.note_named()
            self.link.store.tell_pages(FEATURE, {})

    # The person's marks.

    def marks(self):
        kept = self.read(self.link.board_dir / MARKS_FILE)
        return {"cards": kept["cards"] if isinstance(kept.get("cards"), dict) else {}, **{name: kept[name] if isinstance(kept.get(name), list) else [] for name in ("refused", "left")}}

    def keep_marks(self, marks):
        self.write(self.link.board_dir / MARKS_FILE, marks)

    def me(self):
        return (self.link.team() or {}).get("memberId")

    def news(self, held, mark, me):
        """(follows, the lines new to the person, those of others that name them and that were not on their screen)."""
        card, lines, read = held["card"], held["lines"], mark.get("read") or 0
        mine = [line["n"] for line in lines if person_id(line["by"]) == me or me in line["names"]]
        since = 0 if me in (person_id(card["createdBy"]), person_id(card["owner"])) or mark.get("follow") else min(mine, default=None)
        others, seen = [line for line in lines if person_id(line["by"]) != me and "withdrawn" not in line], set(mark.get("names") or [])
        new = [] if since is None or mark.get("mute") else [line for line in others if line["n"] > read and line["n"] >= since]
        return since is not None, new, [line for line in others if me in line["names"] and line["id"] not in seen]

    def note_named(self):
        """Writes the lines that name the person, which they have not seen, into meta/named, for the phone: who and when. What the home session's
        waiter was woken for keeps its mark (`told`), and what the phone line said (`pushed`)."""
        store, me = self.link.store, self.me()
        with self.lock:
            marks = self.marks()["cards"]
            found = [{"id": line["id"], "by": str(line["by"]["name"]), "at": line["at"], "told": False, "pushed": False}
                     for card_id, held in self.cards.items() for line in self.news(held, marks.get(card_id) or {}, me)[2]] if me else []
        found = sorted(found, key=lambda line: line["at"])[-NAMED_MOST:]
        with store.lock:
            doc = store.get("meta", NAMED)
            before = doc["data"].get("lines") or [] if doc else []
            known = {line["id"]: line for line in before}
            lines = [known.get(line["id"], line) for line in found]
            if lines != before:
                store.write([{"op": "set", "collection": "meta", "doc_id": NAMED, "data": {"lines": lines}}])

    # What the page reads.

    def list(self, body):
        """Every discussion as the page lists it, whether the hub can and answers, the person's lines it did not take, those
        of a team the board has left (`left`), and who deleted which (`gone`)."""
        on = self.on_team()
        pending = self.pending() if on else {}
        with self.lock:
            marks, me, admin = self.marks(), self.me(), on and self.link.permissions()["admin"]
            cards = [self.row(held, marks["cards"].get(card_id) or {}, pending.get(card_id, []), me, admin) for card_id, held in self.cards.items()] if on and self.can else []
            return {"can": on and self.can, "cards": sorted(cards, key=lambda card: card["updatedAt"], reverse=True), "hubOk": self.link.state == "connected",
                    "fetchedAt": self.fetched_at, "refused": marks["refused"] if on else [], "left": marks["left"] + ([] if on else marks["refused"]), "gone": self.gone if on else {}}

    def on_team(self):
        return self.link.team() is not None and not self.link.removed() and not self.link.leaving()

    def row(self, held, mark, pending, me, admin):
        """A discussion in the list. `key` is another one whenever `one` would give something else."""
        card, lines = held["card"], held["lines"]
        follows, new, named = self.news(held, mark, me)
        return dict({key: card.get(key) for key in ("id", "title", "state", "owner", "createdBy", "createdAt", "updatedAt", "outcome")},
                    key=" ".join([str(card.get("stamp"))] + [line["id"] for line in pending]), summary=bool(card["summary"]["blocks"]),
                    lines=len(lines), writers=sorted({line["by"]["name"] for line in lines}, key=str.casefold), pending=len(pending), follows=follows, muted=mark.get("mute") is True,
                    new=len(new), named=[line["n"] for line in named], read=mark.get("read") or 0, leads=self.leads(card, me), mayDelete=bool(admin) or person_id(card["owner"]) == me)

    @staticmethod
    def leads(card, me):
        """Whether the person may edit the summary and close, as the hub decides it (TeamCards.check_leads)."""
        last = board_team.parse_utc(card.get("ownerAt"))
        return card["owner"] is None or person_id(card["owner"]) == me or last is None or datetime.now(timezone.utc) - last >= OWNER_SILENT

    def one(self, body):
        """A discussion whole: its card, its lines, and those of the person that are on their way."""
        held = self.held(body)
        pending = self.pending().get(held["card"]["id"], [])
        there = {line["id"] for line in held["lines"]}
        return {"card": held["card"], "lines": held["lines"], "pending": [line for line in pending if line["id"] not in there]}

    def held(self, body):
        if not self.on_team():
            raise Refused(409, "this board is not on a team")
        with self.lock:
            held = self.cards.get(body.get("card")) if isinstance(body.get("card"), str) else None
        if held is None:
            raise Refused(404, GONE)
        return held

    def pending(self):
        """{card id: the person's lines that the copy does not have yet}: those in the outbox, and those the hub took a moment ago."""
        waiting = [entry["body"] for entry in self.link.read_outbox() if entry["path"] == LINE]
        with self.lock:
            queued = {line["clientId"] for line in waiting}
            waiting = [line for press, line in self.landed.items() if press not in queued] + waiting
        found = {}
        for line in waiting:
            found.setdefault(line["card"], []).append({"id": line["clientId"], "text": line["text"]})
        return found

    # What the person does.

    def act(self, act, body):
        acts = {"list": self.list, "read": self.one, "mark": self.mark, "create": self.create, "line": self.line, "withdraw": self.withdraw, "summary": self.summary,
                "close": self.close, "open": self.open_again, "delete": self.delete, "drop": self.drop_refused, "people": self.people}
        if act not in acts:
            raise Refused(404, "no such address")
        return acts[act](body)

    def mark(self, body):
        """{card, read: the number of the last line seen, names: the numbers of lines naming the person that were on the screen, or follow, or mute}."""
        held = self.held(body)
        card_id, last, ids = held["card"]["id"], held["lines"][-1]["n"] if held["lines"] else 0, {line["n"]: line["id"] for line in held["lines"]}
        with self.lock:
            marks = self.marks()
            mark = dict(marks["cards"].get(card_id) or {})
            if type(body.get("read")) is int:
                mark["read"] = max(mark.get("read") or 0, min(body["read"], last))
            if body.get("follow") is True:
                mark.update(follow=True, mute=False, read=last)  # what was there before is no news
            if isinstance(body.get("mute"), bool):
                mark["mute"] = body["mute"]
            if mark.get("read"):
                mark["line"] = ids.get(mark["read"])
            if isinstance(body.get("names"), list):
                mark["names"] = list(dict.fromkeys((mark.get("names") or []) + [ids[n] for n in body["names"] if type(n) is int and n in ids]))
            if mark != marks["cards"].get(card_id):
                marks["cards"][card_id] = mark
                self.keep_marks(marks)
        self.said_changed()
        return {}

    def line(self, body):
        """A chat line. It goes through the outbox, so it is sent once and also waits for a hub that is away."""
        card, press, text = self.held(body)["card"], self.press_of(body), self.text_of(body)
        self.refuse_secret([text], body)
        self.post(card["id"], press, text, body.get("names"), card.get("title"))
        return {}

    def post(self, card_id, press, text, names, title):
        with self.lock:
            known = press in self.landed or any(line["id"] == press for held in self.cards.values() for line in held["lines"])
        if not known and not any(entry["clientId"] == press for entry in self.link.read_outbox()):
            self.link.queue(LINE, {"clientId": press, "card": card_id, "text": text, "names": self.names_of(names)}, title=title)
        self.said_changed()

    def people(self, body):
        """The members, read again from the hub: it tells a board of nobody who joins, so the person can name one the board does not know yet."""
        if self.on_team() and self.link.state == "connected":
            self.link.read_roster_now()
        with self.link.cache_lock:
            return {"members": self.link.cache["members"] or []}

    def names_of(self, names):
        """The members among these ids, without the person."""
        with self.link.cache_lock:
            there = {member["id"] for member in self.link.cache["members"] or []}
        return [name for name in dict.fromkeys(name for name in names if isinstance(name, str)) if name in there and name != self.me()] if isinstance(names, list) else []

    @staticmethod
    def text_of(body):
        text = body["text"].strip() if isinstance(body.get("text"), str) else ""
        if not 1 <= len(text) <= board_team.TEXT_MAX:
            raise Refused(400, "a line has 1 to " + str(board_team.TEXT_MAX) + " characters")
        return text

    def press_of(self, body):
        if not self.link.is_press(body.get("press")):
            raise Refused(400, "press is the page's id of a press")
        return body["press"]

    def refuse_secret(self, texts, body):
        self.link.refuse_secret(texts, body, "posted")

    def create(self, body):
        """A new discussion, and its first line."""
        if not self.on_team():
            raise Refused(409, "this board is not on a team")
        press, title = self.press_of(body), one_line(body.get("title"))
        if not 1 <= len(title) <= TITLE_MAX:
            raise Refused(400, "a discussion needs a title of 1 to " + str(TITLE_MAX) + " characters")
        text = self.text_of(body)
        self.refuse_secret([title, text], body)
        card_id = self.to_hub("create", press, kind=KIND, title=title, blocks=[])
        # The hub knows the press from before, when its answer was lost and the person corrected the words since: no second card.
        summary = (self.cards.get(card_id) or {"card": {"summary": None}})["card"]["summary"]
        if summary and summary["title"] != title and summary["version"] == 1:
            self.to_hub("summary", press + "-t", card=card_id, version=1, title=title, blocks=summary["blocks"])
        self.post(card_id, press + "-" + hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:8], text, body.get("names"), title)
        return {"card": card_id}

    def withdraw(self, body):
        held, number = self.held(body), body.get("line")
        line = next((line for line in held["lines"] if line["n"] == number), None)
        if line is None:
            raise Refused(404, "no such line")
        if person_id(line["by"]) != self.me():
            raise Refused(403, "only " + str(line["by"]["name"]) + " takes this line back")
        return self.change("withdraw", body, line=number)

    def summary(self, body):
        """The summary as the person wrote it, in one block, and the title. It names the version the edit began from."""
        self.held(body)
        text, title = body["text"].strip() if isinstance(body.get("text"), str) else "", one_line(body.get("title"))
        if "title" in body and not 1 <= len(title) <= TITLE_MAX:
            raise Refused(400, "a discussion needs a title of 1 to " + str(TITLE_MAX) + " characters")
        self.refuse_secret([text] + ([title] if title else []), body)
        return self.change("summary", body, version=body.get("version"), blocks=[{"t": "p", "v": text}] if text else [], **({"title": title} if title else {}))

    def close(self, body):
        self.held(body)
        outcome = one_line(body.get("outcome"))
        if not 1 <= len(outcome) <= OUTCOME_MAX:
            raise Refused(400, "closing takes one sentence, what came out, of at most " + str(OUTCOME_MAX) + " characters")
        self.refuse_secret([outcome], body)
        return self.change("state", body, state="closed", outcome=outcome)

    def open_again(self, body):
        return self.change("state", body, state="open")

    def delete(self, body):
        return self.change("delete", body)

    def change(self, act, body, **fields):
        self.to_hub(act, self.press_of(body), card=self.held(body)["card"]["id"], **fields)
        return {}

    def to_hub(self, act, press, **fields):
        """Sends a change that needs the hub's answer at once, and reads the card again, so that the page shows what it did. Gives the card's id."""
        team, membership = self.link.team(), self.link.cache_generation
        try:
            status, answer = board_team.hub_request(team["hub"], team["token"], "POST", "/api/shared/" + act, dict(fields, clientId=press))
        except (OSError, http.client.HTTPException):
            raise Refused(502, AWAY)
        if status == 401:
            self.link.mark_removed(401)
        if status == 409 and isinstance(answer.get("present"), dict):
            raise Changed(str(answer.get("error")), answer["present"])
        if status == 404 and act == "create":
            raise Refused(409, OLDER_HUB)
        if status != 200:
            raise Refused(status, str(answer.get("error")))
        try:
            with self.reading:
                self.fetch(answer["card"], membership)
        except (Refused, OSError, http.client.HTTPException):
            self.compare_all()  # it is done, and the next pass brings it
        self.said_changed()
        return answer["card"]

    # What became of a line in the outbox (board_team.flush).

    def took(self, entry, answer):
        """The hub has the line. It shows as on its way until the copy has it."""
        with self.lock:
            if not any(line["id"] == entry["clientId"] for line in (self.cards.get(entry["body"]["card"]) or {"lines": []})["lines"]):
                self.landed[entry["clientId"]] = entry["body"]
            self.changed[entry["body"]["card"]] = answer.get("stamp")
        self.wake.set()

    def goes_without(self, entry, status, answer):
        """The hub refused a line because somebody named in it left meanwhile: it goes out without these names. False for any other answer."""
        if status != 400 or not str(answer.get("error")).startswith("names ") or not entry["body"].get("names"):
            return False
        try:
            there = {member["id"] for member in self.link.ask_hub("GET", "/api/members")["members"]}
        except Refused as refusal:
            raise OSError(str(refusal)) from refusal  # it stays in the outbox, for the next flush
        names = [name for name in entry["body"]["names"] if name in there]
        if names == entry["body"]["names"]:
            names = []
        self.link.change_outbox(lambda outbox: [dict(one, body=dict(one["body"], names=names)) if one["clientId"] == entry["clientId"] else one for one in outbox])
        return True

    def refused(self, entry, why):
        """The hub does not take the line, for good: the page shows its words with why, until the person takes them back or puts them away."""
        with self.lock:
            marks, card_id = self.marks(), entry["body"]["card"]
            if not any(one["press"] == entry["clientId"] for one in marks["refused"]):
                marks["refused"].append({"press": entry["clientId"], "card": card_id, "title": entry.get("title"), "text": entry["body"]["text"], "why": why, "at": now_text()})
                self.keep_marks(marks)
            self.changed[card_id] = None
        self.wake.set()
        self.said_changed()

    def drop_refused(self, body):
        with self.lock:
            marks = self.marks()
            self.keep_marks(dict(marks, **{name: [one for one in marks[name] if one["press"] != body.get("press")] for name in ("refused", "left")}))
        self.said_changed()
        return {}


# The phone: what the home session's waiter and `board.py push-text --named` say. It names who wrote, and no word of theirs.

def to_tell(meta):
    """The lines that name the person and that the home session was not woken for yet."""
    lines = (next((doc for doc in meta if doc["id"] == NAMED), {})).get("lines") or []
    return [line for line in lines if line.get("told") is not True and is_recent(line)]


def is_recent(line):
    at = board_team.parse_utc(line.get("at"))
    return at is not None and datetime.now(timezone.utc) - at <= PUSH_WITHIN


def stamped(lines, these, field):
    """The lines of meta/named with this field set on these: `told` once the waiter woke for them, `pushed` once the phone line said them."""
    ids = {line["id"] for line in these}
    return [dict(line, **{field: True}) if line["id"] in ids else line for line in lines]


def to_push(meta):
    """The lines that the phone has not said yet, as far as they are recent."""
    lines = (next((doc for doc in meta if doc["id"] == NAMED), {})).get("lines") or []
    return [line for line in lines if line.get("pushed") is not True and is_recent(line)]


def push_line(meta):
    """"Avery named you in a discussion", or "" when the person has seen it meanwhile. It names nobody the phone was told of before."""
    docs = {doc["id"]: doc for doc in meta}
    names = list(dict.fromkeys(str(line.get("by")) for line in to_push(meta)))
    if not names:
        return ""
    if (docs.get("settings") or {}).get("pushNumbersOnly") is True or len(names) > 3:
        return "You were named in a discussion"
    return board_notes.and_words(names) + " named you in a discussion"
