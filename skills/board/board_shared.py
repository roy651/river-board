"""Discussions, the cards of the backlog (board_backlog.py) and the team's knowledge (board_team_knowledge.py): cards that belong to the team and not to one member (river_hub.py, "Team cards"). What is said here of a discussion holds for all. `SharedCards` keeps this board's copy
of them, answers the page, and says which lines are new to the person. `link` is the board's board_team.TeamLink.

A discussion is never a card of the board: it is in no collection of the store, so no command, wake line, hook or prompt has it. What the person
asks their agent about one goes another way (board_ask.py), and so do their work cards on it (board_links.py). The page
alone reads and posts here (board_server.py asks for the page's own address in Origin). As with teammates' notes this is a rule of the
board's commands, not a wall: the files on the disk hold the words.

Files, all readable by the owner only:
  data/team_cards/<card id>.json   the copy of one discussion, {card, lines}, beside the team's cache. Of a rule whose next version waits for its yes also
                                   `inUse`, the version before
  data/team_cards.json             {can, declines, fetchedAt, gone, moved}: whether the hub keeps discussions, whether it knows "No, thanks" to a suggestion,
                                   when it last answered, who deleted which discussion ({<card id>: name}), and which cards have left the
                                   backlog, with who moved each to their board ({<card id>: {id, name}})
  team_marks.json                  the person's own: {cards: {<card id>: {read, line, names, follow, mute, seen, used, words, entry, aside}}, refused: [...], left: [...], moving: {<card id>: press}, leaving: {<own card id>: press}, back: {<card id>: title}}. `read` is
                                   the number of the last chat line they saw and `line` its id, `names` the ids of the lines naming them
                                   that they saw, `refused` holds their lines that the hub did not take, with why, and what they had asked their agent on a
                                   discussion that is gone, with whose answer it is (`agent`), and `left` those from a team the board has left since. `moving`: backlog cards the hub was asked for, until they are on the board (board_backlog.unfinished), `leaving`: own cards on their way to the backlog, `back`: cards that came back to it by themselves, until the person closed the line. `seen`, `used` and `aside`
                                   are versions of an entry of knowledge, `words` the mark of the used ones and `entry` the person's own that was made of it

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

import board_ask
import board_backlog
import board_links
import board_notes
import board_team
import board_team_knowledge
from board_cards import Refused

DECLINE = "decline"            # in the hub's `can` since 0.59.0
FOLLOWS = "follow"             # the same since 0.63.0: the hub keeps who follows a card, for the others to see
FIRST_WORDS = 160              # characters of a line that names the person, as the Inbox shows it
FEATURE = "shared"             # in the hub's `can`, in the header X-River-Features, and the kind of the event
KINDS = {"discussion": "discussion", "backlog": "backlog card", "knowledge": "item"}  # the kinds of team card this board shows, and their words
LINE = "/api/shared/line"      # the only path of these in the outbox
FOLDER, STATE_FILE, MARKS_FILE = "team_cards", "team_cards.json", "team_marks.json"
NAMED = "named"                # the document in meta with the lines that name the person
PUSH_WITHIN = timedelta(hours=12)  # an older one is no news for the phone: this board was off, or new to the team
NAMED_MOST = 20
NAMED_ON = {"backlog": "backlog", "knowledge": "tab"}  # what that document says of the card, beside a discussion. An agent reads it, so it does not say that there is an entry of knowledge
TITLE_MAX, OUTCOME_MAX = 500, 500      # as the hub has them
SUMMARY_BYTES = 64 * 1024 - 200        # of a title and its summary, with room for how the hub writes them
OWNER_SILENT = timedelta(days=7)
CARD_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")  # what the hub takes as an id. It is the name of a file here
AWAY = "the team's server does not answer"
OLDER_HUB = "the team's server is older than 0.55.0 and keeps no discussions"
GONE = "this card of the team is not there any more"
RETRY_FIRST, RETRY_MOST = 2, 60  # seconds until a pass that failed is tried again
PRESS_WAITS = 2                  # seconds a press waits for the loop that reads the hub just now


class Changed(Refused):
    """The hub refused an edit that began from an older summary. `present` is the one that is there now."""

    def __init__(self, message, present):
        super().__init__(409, message)
        self.present = present


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def hub_can(hello, what=FEATURE):
    can = hello.get("can") if isinstance(hello, dict) else None
    return isinstance(can, list) and what in can


def person_id(person):
    return person.get("id") if isinstance(person, dict) else None


def one_line(text):
    return " ".join(text.split()) if isinstance(text, str) else ""


def follows_by_press(mark):
    """True once the person pressed Follow on a card, False once they muted it, None for neither."""
    return False if mark.get("mute") is True else True if mark.get("follow") is True else None


class Taken(Refused):
    """Somebody else moved the backlog card to their board. `taker`: {id, name}."""

    def __init__(self, taker):
        super().__init__(409, str(taker.get("name") or "Somebody") + " has moved it to their board")
        self.taker = taker


class SharedCards:
    def __init__(self, link):
        self.link = link
        self.lock = threading.RLock()       # the copy and the marks. Never held across a call to the hub, nor when the link's lock or the store's is asked for
        self.reading = threading.Lock()     # one reader of the hub at a time: the loop, or a press that wants to see what it did
        self.wake = threading.Event()
        self.all_due = True                 # the list is compared at the next pass
        self.changed = {}                   # card id -> its stamp, as an event or an answer named it since
        self.landed = {}                    # press -> the line the hub took, until the copy has it
        self.cards = {}                     # card id -> {card, lines}
        self.can, self.declines, self.fetched_at, self.gone, self.moved = False, False, None, {}, {}
        self.asks, self.work, self.backlog = board_ask.Asks(self), board_links.WorkCards(self), board_backlog.Backlog(self)
        self.knowledge = board_team_knowledge.TeamKnowledge(self)
        self.keeps_follows, self.not_followed = False, set()  # whether the hub keeps who follows, and the cards for which it did not take that
        self.own_due = True                 # a card of the board that has to do with a discussion changed, or may have before this start
        self.load()

    # The copy.

    def data(self):
        return self.link.board_dir / "data"

    def file_of(self, card_id):
        return self.data() / FOLDER / (card_id + ".json")

    def load(self):
        kept = self.read(self.data() / STATE_FILE)
        self.can, self.declines, self.fetched_at, self.gone = kept.get("can") is True, kept.get("declines") is True, kept.get("fetchedAt"), kept.get("gone") if isinstance(kept.get("gone"), dict) else {}
        self.moved = kept.get("moved") if isinstance(kept.get("moved"), dict) else {}
        old = []
        for path in sorted((self.data() / FOLDER).glob("*.json")):
            held = self.read(path)
            if isinstance(held.get("card"), dict) and isinstance(held.get("lines"), list) and held["card"].get("id") == path.stem:
                if board_backlog.has_moved(held["card"]):  # of a board before 0.59.2, which showed these too
                    self.moved[path.stem] = held["card"].get("taker") or {}
                    if held["card"]["state"] == "taken" and person_id(held["card"].get("taker")) == self.me():
                        self.keep_moving(path.stem, board_backlog.OLD + path.stem)  # has it a card here? (board_backlog.unfinished)
                    old.append(path)
                else:
                    self.cards[path.stem] = held
        if old:
            self.keep_state()
            for path in old:
                path.unlink(missing_ok=True)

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

    def look_again(self, card_id):
        """This board changed the card on the hub: it is read again, whatever its stamp."""
        with self.lock:
            self.changed[card_id] = None
        self.wake.set()

    def cards_written(self, card_ids):
        """The store's hook, through the link's: a card with the person's question on a discussion, or a work card of one, changed. Called with the store's lock held, so the
        loop looks."""
        docs = self.link.store.docs["streams"]
        if any(card_id in docs and (board_links.link_of(docs[card_id]["data"]) or docs[card_id]["data"].get("fromTeam") or board_ask.is_ask_card(docs[card_id]["data"])) for card_id in card_ids):
            self.own_due = True
            self.wake.set()

    def look_at_own(self):
        """What the agent answered shows on the pages and is told to the phone, and the hub hears how the work cards stand."""
        if self.own_due and self.link.store is not None:
            self.own_due = False
            self.note_named()
            self.work.follow()
            self.backlog.tell_done()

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
                if self.link.removed() is True and self.link.unsettled() is not True:
                    self.clear_copy()
                self.look_at_own()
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
            self.read_changed(membership)
        try:
            self.knowledge.find_shared()
        except (OSError, Refused) as error:  # another board writes there: the next pass looks again
            print("The person's entries were not looked at: " + str(error), file=sys.stderr, flush=True)
        self.said_changed()
        self.work.follow()
        self.tell_follows()

    def tell_follows(self):
        """Tells the hub, through the outbox, of each card that the person follows or muted by a press and that the hub has otherwise. An older hub does not hear of it: the others see then
        who follows by what they wrote."""
        if not self.keeps_follows or not self.on_team():
            return
        waiting = {entry["body"]["card"]: entry["body"]["on"] for entry in self.link.read_outbox() if entry["path"] == board_links.FOLLOW}
        with self.lock:
            marks, me = self.marks()["cards"], self.me()
            stands = [(card_id, follows_by_press(marks.get(card_id) or {}), (held["card"].get("follows") or {}).get(me)) for card_id, held in self.cards.items()]
        for card_id, wanted, on_hub in stands:
            if wanted == waiting.get(card_id, on_hub) or (card_id, wanted) in self.not_followed:
                continue
            self.link.change_outbox(lambda outbox: [entry for entry in outbox if entry["path"] != board_links.FOLLOW or entry["body"]["card"] != card_id])  # the last press counts
            if wanted != on_hub:
                self.work.to_outbox(board_links.FOLLOW, {"card": card_id, "on": wanted})

    def followers(self, held):
        """The other members of the team who follow this card, by name, as far as this board knows: who started it, keeps it, wrote in it or was named in it, but not who muted it, and who
        pressed Follow. Somebody whose board shows no such cards notices nothing, and is not among them."""
        card, me = held["card"], self.me()
        found = {person_id(card["createdBy"]), person_id(card["owner"])} | {person_id(line["by"]) for line in held["lines"]} | {name for line in held["lines"] for name in line["names"]}
        pressed = card.get("follows") or {}
        found = {member for member in found if pressed.get(member) is not False} | {member for member, on in pressed.items() if on is True}
        shows = {"backlog": "backlog", "knowledge": "knowledge"}.get(card.get("kind"), "shared")
        with self.link.cache_lock:
            members = list(self.link.cache["members"] or [])
        return sorted((str(member["name"]) for member in members if member["id"] in found and member["id"] != me and member.get(shows) is not False), key=str.casefold)

    def read_changed(self, membership):
        while True:
            with self.lock:
                if not self.changed:
                    return
                card_id, stamp = self.changed.popitem()
                held = self.cards.get(card_id)
            if not held or held["card"].get("stamp") != stamp:  # else a press has read it meanwhile
                self.fetch(card_id, membership)

    def read_for_press(self, card_id, membership):
        """Reads the card that a press changed. While the loop reads, the loop takes it before its next card, and the page does not wait for the rest: a first compare can read hundreds."""
        if not self.reading.acquire(blocking=False):
            self.look_again(card_id)
            if not self.reading.acquire(timeout=PRESS_WAITS):
                return
        try:
            self.fetch(card_id, membership)
        finally:
            self.reading.release()

    def read_all(self, membership):
        hello = self.link.ask_hub("GET", "/api/hello")
        can = hub_can(hello)
        listed = self.link.ask_hub("GET", "/api/shared")["cards"] if can else []
        there = {card["id"]: card for card in listed if card.get("kind") in KINDS and "deleted" not in card and not board_backlog.has_moved(card)}
        moved = {card["id"]: card for card in listed if board_backlog.has_moved(card)}
        for card_id in [card_id for card_id in self.marks()["moving"] if card_id in moved and self.comes_back(moved[card_id])]:
            there[card_id] = moved.pop(card_id)
        with self.lock:
            self.on_the_same_team(membership)
            self.can, self.declines, self.keeps_follows = can, hub_can(hello, DECLINE), hub_can(hello, FOLLOWS)
            self.gone = {card["id"]: card["deleted"]["by"]["name"] for card in listed if card.get("kind") in KINDS and "deleted" in card}
            self.moved = {card_id: card.get("taker") or {} for card_id, card in moved.items()} if can else self.moved
            gone = [card_id for card_id in self.cards if card_id not in there] if can else []  # a hub that went back a version keeps them, and so does the copy
            due = [card_id for card_id, card in there.items() if (self.cards.get(card_id) or {"card": {}})["card"].get("stamp") != card.get("stamp")]
        for card_id in gone:
            if card_id in self.moved:
                self.has_left(card_id, self.moved[card_id])
            else:
                self.drop(card_id)
        for card_id in due + [card_id for card_id, card in moved.items() if self.backlog.moved_on(card_id, card.get("stamp"))]:
            self.read_changed(membership)  # what a press waits for comes first
            self.fetch(card_id, membership)
        self.answered(membership)

    def answered(self, membership):
        with self.lock:
            self.on_the_same_team(membership)
            self.fetched_at = now_text()
            self.keep_state()

    def keep_state(self):
        """Called with the lock."""
        self.write(self.data() / STATE_FILE, {"can": self.can, "declines": self.declines, "fetchedAt": self.fetched_at, "gone": self.gone, "moved": self.moved})

    def on_the_same_team(self, membership):
        """Called with the lock before the copy changes: what was read of a team the board left meanwhile is not kept."""
        if self.link.cache_generation != membership or self.link.removed() is True:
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
        if board_backlog.has_moved(found["card"]):
            if not self.comes_back(found["card"]):
                self.has_left(card_id, found["card"].get("taker") or {})
                self.backlog.late_lines(found["card"], found["lines"])
            return
        in_use = self.knowledge.in_use(found["card"])
        with self.lock:
            self.on_the_same_team(membership)
            self.mark_the_same(card_id, found["lines"])
            self.moved.pop(card_id, None)
            self.cards[card_id] = dict({"card": found["card"], "lines": found["lines"]}, **({"inUse": in_use} if in_use else {}))
            self.write(self.file_of(card_id), self.cards[card_id])
            for line in found["lines"]:
                self.landed.pop(line["id"], None)
        taken_back = {line["id"]: line["withdrawn"]["by"]["name"] for line in found["lines"] if "withdrawn" in line}
        self.asks.taken_back(card_id, taken_back)
        self.work.taken_back(card_id, taken_back)
        ids = lambda card: {entry["id"] for entry in card.get("links") or []}
        off = ids(held["card"]) - ids(found["card"]) if held else set()
        if off:
            self.work.gone(card_id, off)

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
            if "deleted" in answer["card"] or answer["card"].get("kind") not in KINDS:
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

    def has_left(self, card_id, taker):
        """This backlog card is on somebody's own board now, so it is in the backlog of nobody."""
        with self.lock:
            self.moved[card_id] = {"id": taker.get("id"), "name": taker.get("name")}
            self.keep_state()
        if card_id in self.cards:
            mine = person_id(taker) == self.me()
            self.drop(card_id, ("You" if mine else str(taker.get("name") or "Somebody")) + " moved the backlog card to " + ("your" if mine else "their") + " board.")

    def was_backlog(self, card_id):
        return card_id in self.moved or self.kind_of(card_id) == board_backlog.KIND

    def moving(self, card_id):
        """The press with which the person is moving this backlog card to their board, or None."""
        with self.lock:
            return self.marks()["moving"].get(card_id)

    def keep_moving(self, card_id, press):
        with self.lock:
            marks = self.marks()
            marks["moving"].pop(card_id, None)
            if press:
                marks["moving"][card_id] = press
            self.keep_marks(marks)

    def leaving_as(self, work, press):
        """The press under which the hub gets this card of the person's: the first one, until None ends it."""
        with self.lock:
            marks = self.marks()
            kept = marks["leaving"].pop(work, None)
            if press:
                marks["leaving"][work] = kept = kept or press
            self.keep_marks(marks)
            return kept

    def say_back(self, card_id, title):
        """A line at the head of the team backlog, until the person closes it: this card is there again."""
        with self.lock:
            marks = self.marks()
            marks["back"][card_id] = str(title or "")
            self.keep_marks(marks)

    def close_back(self, body):
        with self.lock:
            marks = self.marks()
            marks["back"].pop(str(body.get("card")), None)
            self.keep_marks(marks)
        self.said_changed()
        return {}

    def comes_back(self, card):
        """Whether a card that has left the backlog for the hub stays there for this board: the person is moving it just now, or that broke off (board_backlog.unfinished)."""
        if not self.moving(card["id"]):
            return False
        if person_id(card.get("taker")) == self.me():
            return self.backlog.unfinished(card["id"], card.get("title"))
        self.keep_moving(card["id"], None)
        return False

    def drop(self, card_id, why=""):
        by, what = self.gone.get(card_id), KINDS[self.kind_of(card_id)]
        self.asks.end(card_id, self.title_of(card_id), why or (by + " deleted the " + what + "." if by else "The " + what + " is not there any more."), self.lose)
        self.work.gone(card_id)
        with self.lock:
            self.cards.pop(card_id, None)
            self.file_of(card_id).unlink(missing_ok=True)
            marks = self.marks()
            if marks["cards"].pop(card_id, None) is not None:
                self.keep_marks(marks)

    def title_of(self, card_id):
        return str((self.cards.get(card_id) or {"card": {}})["card"].get("title") or "")

    def kind_of(self, card_id):
        return (self.cards.get(card_id) or {"card": {}})["card"].get("kind") or "discussion"

    def lose(self, lines):
        """What the person had with their agent on a discussion that is gone stands with the lines that were not posted, to be copied."""
        with self.lock:
            marks = self.marks()
            known = {one["press"] for one in marks["refused"]}
            new = [line for line in lines if line["press"] not in known]
            if new:
                marks["refused"] += new
                self.keep_marks(marks)

    def clear_copy(self):
        """An admin took the member out, or the team was closed: this board hears of nothing any more that is erased or taken back there, so what it has of the team's words goes. The person's marks
        stay until they leave, for a hub that knows them again."""
        with self.lock:
            if not self.cards and not (self.data() / FOLDER).exists():
                return
            self.cards, self.changed, self.landed, self.fetched_at, self.all_due, self.gone, self.moved = {}, {}, {}, None, True, {}, {}
            self.keep_state()
            shutil.rmtree(self.data() / FOLDER, ignore_errors=True)
        self.said_changed()

    def settle_removal(self, said):
        """The person's agent answers no more about a discussion, and their work cards are like any other: the first part of forget."""
        self.asks.end(None, "", said, self.lose)
        self.work.gone(None)

    def forget(self):
        """The board left the team: its copy goes, and the marks, whose cards are gone with it. The person's lines that were never posted stay,
        to be copied."""
        self.asks.end(None, "", "You left the team.", self.lose)
        self.work.gone(None)
        self.work.leaving = False
        with self.lock:
            self.cards, self.changed, self.landed, self.can, self.declines, self.fetched_at, self.all_due, self.gone, self.moved = {}, {}, {}, False, False, None, True, {}, {}
            (self.data() / STATE_FILE).unlink(missing_ok=True)
            marks = self.marks()
            if marks["refused"] or marks["left"]:
                self.keep_marks({"cards": {}, "refused": [], "left": marks["left"] + marks["refused"], "moving": {}, "leaving": {}, "back": {}})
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
        return {**{name: kept[name] if isinstance(kept.get(name), dict) else {} for name in ("cards", "moving", "leaving", "back")}, **{name: kept[name] if isinstance(kept.get(name), list) else [] for name in ("refused", "left")}}

    def note(self, card_id, **fields):
        """These fields of the person's mark on a card. None takes one out."""
        with self.lock:
            marks = self.marks()
            mark = dict(marks["cards"].get(card_id) or {}, **fields)
            marks["cards"][card_id] = {name: value for name, value in mark.items() if value is not None}
            self.keep_marks(marks)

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
        """Writes the lines that name the person, and what their agent answered on a discussion (`agent`), which they have not seen, into meta/named, for the phone: who and when.
        What the home session's waiter was woken for keeps its mark (`told`), and what the phone line said (`pushed`)."""
        store, me = self.link.store, self.me()
        with self.lock:
            marks = self.marks()["cards"]
            found = [dict({"id": line["id"], "by": str(line["by"]["name"]), "at": line["at"], "told": False, "pushed": False}, **({"kind": NAMED_ON[self.kind_of(card_id)]} if self.kind_of(card_id) in NAMED_ON else {}))
                     for card_id, held in self.cards.items() for line in self.news(held, marks.get(card_id) or {}, me)[2]] if me else []
        found = sorted(found + self.asks.news(), key=lambda line: line["at"])[-NAMED_MOST:]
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
        of a team the board has left (`left`), who deleted which (`gone`), who moved which backlog card to their board (`moved`), which came back to the backlog by themselves (`back`), and how the person's own entries stand with the team (`kept`, by name)."""
        on, entries = self.on_team(), self.knowledge.looked_at()
        pending = self.pending() if on else {}
        with self.lock:
            marks, me, admin = self.marks(), self.me(), on and self.link.permissions()["admin"]
            cards = [self.readable_row(held, marks["cards"].get(card_id) or {}, pending.get(card_id, []), me, admin, entries) for card_id, held in self.cards.items()] if on and self.can else []
            answer = {"can": on and self.can, "declines": self.declines, "cards": sorted(cards, key=lambda card: card["updatedAt"], reverse=True), "hubOk": self.link.state == "connected",
                    "removed": self.link.removed(), "fetchedAt": self.fetched_at, "refused": marks["refused"] if on else [], "left": marks["left"] + ([] if on else marks["refused"]), "gone": self.gone if on else {}, "moved": self.moved if on else {}, "back": marks["back"] if on else {}}
        return dict(answer, kept=self.knowledge.kept(entries, marks["cards"]))  # it takes the store's lock, which comes before this one

    def on_team(self):
        return self.link.team() is not None and not self.link.removed() and not self.link.leaving()

    def readable_row(self, held, mark, pending, me, admin, entries):
        """The row of one card. One that cannot be read, since another program put something odd there, costs its own row and not the list: `broken`, with no word of it."""
        try:
            row = self.row(held, mark, pending, me, admin, entries)
            json.dumps(row, ensure_ascii=False).encode("utf-8")
            return row
        except Exception:
            traceback.print_exc()
            card = held["card"]
            return {"id": card["id"], "kind": card.get("kind") or "discussion", "broken": True, "title": "", "state": "", "owner": None, "createdAt": "", "updatedAt": str(card.get("updatedAt") or "").encode("ascii", "replace").decode(), "taker": None, "outcome": None,
                    "key": "broken " + str(card.get("stamp")).encode("ascii", "replace").decode(), "summary": False, "lines": 0, "writers": [], "pending": 0, "follows": False, "muted": False, "new": 0, "named": [], "read": 0, "leads": False, "suggested": 0,
                    "mayDelete": bool(admin) or person_id(card.get("owner")) == me}

    def row(self, held, mark, pending, me, admin, entries=()):
        """A discussion in the list. `key` is another one whenever `one` would give something else. `entries`: the person's own that have to do with the team's knowledge."""
        card, lines, leads = held["card"], held["lines"], self.leads(held["card"], me)
        know = self.knowledge.row(held, mark, me, entries) if card.get("kind") == board_team_knowledge.KIND else None
        follows, new, named = self.news(held, mark, me)
        return dict({key: card.get(key) for key in ("id", "title", "state", "owner", "createdBy", "createdAt", "updatedAt", "outcome")},
                    kind=card.get("kind") or "discussion", taker=card.get("taker"),
                    key=" ".join([str(card.get("stamp"))] + [line["id"] for line in pending] + [entry["hash"] + entry["teamVersion"] for entry in entries if know and card["id"] in (entry["teamCard"], entry["teamKept"])]), summary=bool(know or card["summary"]["blocks"]),
                    lines=len(lines), writers=sorted({line["by"]["name"] for line in lines}, key=str.casefold), pending=len(pending), follows=follows, muted=mark.get("mute") is True,
                    new=len(new), namedLines=[{"n": line["n"], "by": str(line["by"]["name"]), "at": line["at"], "text": board_ask.cut(one_line(line.get("text")), FIRST_WORDS)} for line in named],
                    unread=sum(1 for line in lines if person_id(line["by"]) != me and "withdrawn" not in line and line["n"] > (mark.get("read") or 0)), named=[line["n"] for line in named], read=mark.get("read") or 0, leads=leads,
                    suggested=sum("declined" not in one and person_id(one["by"]) != me for one in card.get("suggestions") or []) if leads else 0, mayDelete=bool(admin) or person_id(card["owner"]) == me, **({"know": know, "title": know["title"]} if know else {}))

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
        if held["card"].get("kind") == board_team_knowledge.KIND:
            return {"card": held["card"], "lines": held["lines"], "pending": [line for line in pending if line["id"] not in there], "followers": self.followers(held), "know": self.knowledge.whole(held)}
        return {"card": held["card"], "lines": held["lines"], "pending": [line for line in pending if line["id"] not in there], "followers": self.followers(held),
                "along": board_ask.goes_along(held)[1], "toCard": board_links.takes_along(held, self.me())[1]}  # what would go with a question to an agent now, and to a card made of it

    def held(self, body):
        if not self.on_team():
            raise Refused(409, "this board is not on a team")
        card_id = body.get("card") if isinstance(body.get("card"), str) else ""
        with self.lock:
            held, taker = self.cards.get(card_id), self.moved.get(card_id)
        if held is None and taker:
            raise Taken(taker)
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
        know = self.knowledge
        acts = {"share": know.share, "sharechange": know.share_change, "secondyes": know.second_yes, "use": know.use, "aside": know.put_aside, "own": know.keep_as_own, "old": know.set_old, "erase": know.erase, "version": know.older,
                "list": self.list, "read": self.one, "mark": self.mark, "create": self.create, "line": self.line, "withdraw": self.withdraw, "summary": self.summary,
                "close": self.close, "open": self.open_again, "delete": self.delete, "drop": self.drop_refused, "people": self.people,
                "ask": self.asks.ask, "putaway": self.asks.put_away, "suggest": self.suggest, "accept": self.accept, "decline": self.decline, "takeback": self.take_back,
                "put": self.backlog.put, "ready": self.backlog.set_state, "take": self.backlog.take, "toteam": self.backlog.to_team, "closeback": self.close_back, "link": self.work.link, "unlink": self.work.take_off, "work": self.work.make, "reads": self.work.let_read}
        if act not in acts:
            raise Refused(404, "no such address")
        if act in board_team_knowledge.NOT_HERE and self.held(body)["card"].get("kind") == board_team_knowledge.KIND:
            raise Refused(409, "that is not for an item of the team's knowledge")
        return acts[act](body)

    def mark(self, body):
        """{card, read: the number of the last line seen, names: the numbers of lines naming the person that were on the screen, answers: true once what
        their agent wrote was, or follow, or mute, or seen: the version of an entry that was on the screen whole}."""
        held = self.held(body)
        if body.get("answers") is True:
            self.asks.seen(held["card"]["id"])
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
            if type(body.get("seen")) is int:
                mark["seen"] = max(mark.get("seen") or 0, min(body["seen"], held["card"]["summary"]["version"]))
            if mark.get("read"):
                mark["line"] = ids.get(mark["read"])
            if isinstance(body.get("names"), list):
                mark["names"] = list(dict.fromkeys((mark.get("names") or []) + [ids[n] for n in body["names"] if type(n) is int and n in ids]))
            if mark != marks["cards"].get(card_id):
                marks["cards"][card_id] = mark
                self.keep_marks(marks)
        if body.get("follow") is True or isinstance(body.get("mute"), bool):
            self.not_followed = {(card, on) for card, on in self.not_followed if card != card_id}
            self.tell_follows()
        self.said_changed()
        return {}

    def line(self, body):
        """A chat line. It goes through the outbox, so it is sent once and also waits for a hub that is away. `asked`: it was the draft of an answer to this
        question of the person's to their agent, which goes from the chat with that. The words are the page's, never the ones that lie on the board."""
        card, press, text = self.held(body)["card"], self.press_of(body), self.text_of(body)
        self.refuse_secret([text], body)
        self.post(card["id"], press, text, body.get("names"), card.get("title"))
        if body.get("asked"):
            self.asks.away(body["asked"], card["id"])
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
        card_id = self.to_hub("create", press, kind="discussion", title=title, blocks=[])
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
        return self.change("summary", body, version=body.get("version"), **self.summary_of(body))

    def summary_of(self, body):
        """{blocks, title} of the form for the summary, once nothing in it looks like a secret. Of an entry of knowledge {text, title}."""
        held = self.held(body)
        if held["card"].get("kind") == board_team_knowledge.KIND:
            return self.knowledge.written(held, body)
        text, title = body["text"].strip() if isinstance(body.get("text"), str) else "", one_line(body.get("title"))
        if "title" in body and not 1 <= len(title) <= TITLE_MAX:
            raise Refused(400, "a discussion needs a title of 1 to " + str(TITLE_MAX) + " characters")
        self.refuse_secret([text] + ([title] if title else []), body)
        return dict({"blocks": [{"t": "p", "v": text}] if text else []}, **({"title": title} if title else {}))

    def suggest(self, body):
        """The same form, sent as a suggestion to the owner. One per person: a new one takes the place of the last."""
        return self.change("suggest", body, version=body.get("version"), **self.summary_of(body))

    def accept(self, body):
        """The owner takes a suggestion over, {suggestion, version: the summary they see}. With `text` they put the two together: the suggestion becomes a version, so that its
        writer sees what became of it, and theirs the next."""
        mixed = self.summary_of(body) if "text" in body or "fields" in body else None
        if mixed and len(json.dumps(mixed, ensure_ascii=False).encode("utf-8")) > SUMMARY_BYTES:  # before the first of the two writes
            raise Refused(413, "the title and the summary are too long together, at most 64 KB")
        who = next((one["by"]["name"] for one in self.held(body)["card"].get("suggestions") or [] if one["id"] == body.get("suggestion")), "")
        self.change("accept", body, suggestion=body.get("suggestion"), version=body.get("version"))
        if mixed:
            try:
                self.change("summary", dict(body, press=body["press"] + "-t"), version=body["version"] + 1, **mixed)
            except Refused as error:
                raise Refused(error.status, (who or "The") + ("'s" if who else "") + " suggestion alone is the summary now, and your own words are not saved yet: " + str(error))
        return {}

    def decline(self, body):
        return self.change("decline", body, suggestion=body.get("suggestion"))

    def take_back(self, body):
        """The person's own suggestion."""
        mine = next((one for one in self.held(body)["card"].get("suggestions") or [] if person_id(one["by"]) == self.me()), None)
        if mine is None:
            raise Refused(404, "you have no suggestion here")
        return self.change("withdraw", body, suggestion=mine["id"])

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
        card, tie = self.held(body)["card"], board_backlog.Backlog.tie(body["card"])
        self.change("delete", body)
        for other in list(self.cards.values()) if card.get("kind") == board_backlog.KIND else []:  # its title goes from the discussion it came out of
            if any(link["id"] == tie for link in other["card"].get("links") or []):
                self.work.queue(board_links.UNLINK, {"id": other["card"]["id"], "link": tie})
        return {}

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
            self.link.mark_removed(401, answer, team)
        if status == 409 and isinstance(answer.get("present"), dict):
            raise Changed(str(answer.get("error")), answer["present"])
        if status == 409 and isinstance(answer.get("taker"), dict):
            self.look_again(fields["card"])  # the page shows who has it
            raise Taken(answer["taker"])
        if status == 404 and act == "create":
            raise Refused(409, OLDER_HUB)
        if status != 200:
            raise Refused(status, str(answer.get("error")))
        try:
            self.read_for_press(answer["card"], membership)
        except (Refused, OSError, http.client.HTTPException):
            self.compare_all()  # it is done, and the next pass brings it
        self.said_changed()
        return answer["card"]

    # What became of a line in the outbox (board_team.flush).

    def took(self, entry):
        """The hub has the line. It shows as on its way until the copy has it. The stamp in the hub's answer is not used: the answer can come
        after the event of a later line, which would then never be read."""
        with self.lock:
            if not any(line["id"] == entry["clientId"] for line in (self.cards.get(entry["body"]["card"]) or {"lines": []})["lines"]):
                self.landed[entry["clientId"]] = entry["body"]
                self.changed[entry["body"]["card"]] = None  # read whatever its stamp, as in look_again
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
    """"Avery named you in a discussion" or "Claude answered you on a discussion", or "" when the person has seen it meanwhile. It says nothing the phone was told before."""
    docs = {doc["id"]: doc for doc in meta}
    lines = to_push(meta)
    names, agents = [list(dict.fromkeys(str(line.get("by")) for line in lines if (line.get("agent") is True) is by_agent)) for by_agent in (False, True)]
    if not names:
        return board_notes.and_words(agents) + " answered you on a discussion" if agents else ""
    kinds = {line.get("kind") for line in lines if not line.get("agent")}
    on = "on the team's tab" if "tab" in kinds else "on a card of the backlog" if kinds == {board_backlog.KIND} else "in a discussion"
    if (docs.get("settings") or {}).get("pushNumbersOnly") is True or len(names) > 3:
        return "You were named " + on
    return board_notes.and_words(names) + " named you " + on
