"""What the Chat tab of a card shows in its position Session: the agent's conversation nearly as its terminal shows it, only the turns that
belong to the card.

- A turn belongs to a card when its conversation wrote a line on the card in it, or was given a reply of the person's on it. Lines are found by
  the `sid` and `sidAt` that board.py stamps on them, as the server does for Full (board_server.keep_turn).
- Claude Code and Codex keep a conversation in a file that only grows (the adapters' conversation_path and conversation_parts). Such a file can have
  hundreds of MB, so it is never read whole: its end is read and then followed, and an older turn is looked up by the time of the card's line.
- Of an agent that the board runs and that has no such file, the turns come from the memory of its window (board_watch.py).
- What goes out is what the person typed, the agent's text and one line for each command or file: no output, no thinking, no text of the system or
  of a hook. A line that looks like a secret by board_share's rules is left out, and the view says so in its place.
- It goes to the board's page alone (board_server.py asks for the page's Origin). It is kept in memory only, for KEPT_SECONDS after the last look:
  no log, snapshot, phone page, team server or agent gets any of it.
"""

import bisect
import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import agent
import board_hooks
import mirror
from board_cards import Refused

CHUNK = 1024 * 1024
END_BYTES = 4 * CHUNK          # of a file's end the first look reads this much
TURN_BYTES = 20 * CHUNK        # how far back the start of one turn is looked for
TURNS_SHOWN = 200              # and as many more with each press
TURNS_MOST = 5000
TURNS_FOLLOWED = 1000          # of the end of a file kept in memory. An older turn is looked up again
LOOK_SECONDS = 1.5             # one answer takes about this long. The page asks again for the rest
KEPT_SECONDS = 600
STEPS_TO_FIND = 5              # times in a file are a little out of order, so the turn of a time can be some turns away
END_MARK = 64
STEP_MOST, TEXT_MOST = 300, 100 * 1024
CUT = "\n(cut here)"
STAMP = "seenAt"               # what a session writes on a reply it was given
NAMES = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-.~:@+]{3,199}")   # what can be a document's id (snapshot.DOC_ID)
FOREVER = float("inf")


def seconds_of(at):
    """An ISO time in UTC, in seconds, or None."""
    try:
        moment = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


class Turn:
    """From one prompt to the next. `until` is when the next one starts."""

    def __init__(self, turn_id, at, start, place=0):
        self.id, self.at, self.last, self.start, self.until, self.place = turn_id, at, at, start, FOREVER, place
        self.after = None       # where the next turn starts in the file
        self.cut = False        # its beginning is further back than the board reads
        self.entries = []       # {kind: "you", text, images}, {kind: "text", text} or {kind: "step", text}
        self.named = set()      # what its commands name beside a stamp: among it the ids of the replies it was given
        self.given = {}         # card id -> [{question, words}], where the replies it was given are known (Watch)


# A conversation in a file.

def lines_before(file, offset):
    """(place, line) of the whole lines before `offset`, where a line starts, last first, from at most TURN_BYTES."""
    rest, place, least = b"", offset, max(0, offset - TURN_BYTES)
    while place > least:
        size = min(CHUNK, place - least)
        place -= size
        file.seek(place)
        data = file.read(size) + rest
        start = data.find(b"\n") + 1 if place else 0  # before it stands the end of a line that began earlier
        if place and not start:
            rest = data
            continue
        found, at = [], place + start
        for line in data[start:].split(b"\n")[:-1]:
            found.append((at, line))
            at += len(line) + 1
        yield from reversed(found)
        rest = data[:start]


def record_of(line):
    try:
        record = json.loads(line)
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


class FileConversation:
    """One conversation's file. `turns` are those at its end, which grow with it, and `older` those looked up. The caller holds the lock."""

    def __init__(self, adapter, path, folder, tokens):
        self.adapter, self.path, self.folder, self.tokens = adapter, path, str(folder or ""), tokens
        self.lock = threading.Lock()
        self.looked = time.monotonic()
        self.forget()

    def forget(self):
        self.turns, self.older, self.missed = [], {}, set()
        self.place = self.file = None
        self.mark = b""

    # Its end.

    def follow(self):
        """Reads what is new. A file that is another one now, or was written anew, is read again from its end."""
        with open(self.path, "rb") as file:
            state = os.fstat(file.fileno())
            if self.place is not None and not self.goes_on(file, state):
                self.forget()
            if self.place is None:
                self.file = (state.st_dev, state.st_ino)
                self.place = self.first_place(file, state.st_size)
            self.place = self.read(file, self.place, self.turns)
            size = min(END_MARK, self.place)
            file.seek(self.place - size)
            self.mark = file.read(size)
        del self.turns[:-TURNS_FOLLOWED]

    def goes_on(self, file, state):
        if (state.st_dev, state.st_ino) != self.file or state.st_size < self.place or state.st_size - self.place > TURN_BYTES:
            return False
        file.seek(self.place - len(self.mark))
        return file.read(len(self.mark)) == self.mark

    def first_place(self, file, size):
        """Where the first turn starts that the end of the file has whole, else where the last one starts."""
        file.seek(max(0, size - END_BYTES))
        if size > END_BYTES:
            file.readline()
        place = aligned = file.tell()
        for line in file:
            if self.starts_turn(record_of(line)):
                return place
            place += len(line)
        found = self.start_before(file, aligned)
        if found is not None:
            return found
        if aligned:
            file.seek(aligned)
            self.turns.append(Turn("cut-" + str(aligned), "", self.next_time(file, size) or 0, aligned))
            self.turns[0].cut = True
        return aligned

    def starts_turn(self, record):
        return any(part["kind"] == "turn" for part in self.adapter.conversation_parts(record))

    def start_before(self, file, offset):
        """Where the last turn starts that starts before `offset`, or None."""
        return next((place for place, line in lines_before(file, offset) if self.starts_turn(record_of(line))), None)

    def read(self, file, place, turns, one=False):
        """Reads the whole lines from `place` on into `turns`, and says where it stopped. `one`: up to the start of the second turn."""
        file.seek(place)
        for line in file:
            if not line.endswith(b"\n"):
                break  # still being written
            record = record_of(line)
            at = record.get("timestamp")
            for part in self.adapter.conversation_parts(record):
                if part["kind"] == "turn":
                    start = seconds_of(at) or 0
                    if turns:
                        turns[-1].until, turns[-1].after = start, place
                    if turns and one:
                        return place
                    turns.append(Turn(part["id"], at, start, place))
                elif turns:
                    self.take(turns[-1], part, at)
            place += len(line)
        return place

    def take(self, turn, part, at):
        if isinstance(at, str):
            turn.at, turn.last = turn.at or at, max(turn.last, at)
        if part["kind"] == "step":
            given = json.dumps(part.get("input") or "", ensure_ascii=False)
            if STAMP in given:
                turn.named.update(NAMES.findall(given))
            turn.entries.append({"kind": "step", "text": step_line(part, self.folder, self.tokens)})
        elif part["kind"] == "you":
            if not part["text"].startswith(OWN_PROMPTS):
                turn.entries.append({"kind": "you", "text": shown_text(part["text"], self.tokens), "images": part["images"]})
        else:
            turn.entries.append({"kind": "text", "text": shown_text(part["text"], self.tokens)})

    # An older turn.

    def turn_at(self, when):
        """The turn that ran at this time, or None when the file has none."""
        if self.turns and when >= self.turns[0].start:
            return next((turn for turn in reversed(self.turns) if turn.start <= when), None)
        for turn in self.older.values():
            if turn.start <= when < turn.until:
                return turn
        if when in self.missed:
            return None
        with open(self.path, "rb") as file:
            place = self.start_before(file, self.place_of(file, when))
            for _ in range(STEPS_TO_FIND):
                if place is None or (self.turns and place >= self.turns[0].place):
                    break
                found = []
                self.read(file, place, found, one=True)
                turn = found[0]
                if turn.until == FOREVER:
                    break  # the one that runs, whose beginning is too far back
                if turn.start <= when < turn.until:
                    self.older[turn.place] = turn
                    return turn
                place = self.start_before(file, place) if when < turn.start else turn.after
        self.missed.add(when)
        return None

    def place_of(self, file, when):
        """Where the first line starts that is later than this time, by halves."""
        low, high = 0, os.fstat(file.fileno()).st_size
        while high - low > CHUNK:
            middle = (low + high) // 2
            file.seek(middle)
            file.readline()
            at = self.next_time(file, high)
            if at is None or at > when:
                high = middle
            else:
                low = middle
        file.seek(low)
        if low:
            file.readline()
        while True:
            place, line = file.tell(), file.readline()
            at = seconds_of(record_of(line).get("timestamp"))
            if not line or (at is not None and at > when):
                return place

    def next_time(self, file, end):
        while file.tell() < end:
            line = file.readline()
            at = seconds_of(record_of(line).get("timestamp"))
            if at is not None or not line:
                return at
        return None


def without_secrets(text, tokens):
    """The text with a word in place of each line that looks like a secret. Half a character, which JSON can hold, becomes a question mark."""
    return mirror.without_secret_lines(text.encode("utf-8", "replace").decode("utf-8"), tokens)[0]


def shown_text(text, tokens):
    """The text without the lines that look like a secret, and not longer than TEXT_MOST."""
    text = without_secrets(text, tokens)
    return text if len(text) <= TEXT_MOST else text[:TEXT_MOST] + CUT


def one_line(text, tokens):
    """The first line of a command, which is looked through whole before it is cut."""
    lines = without_secrets(text.strip(), tokens).split("\n")
    line = lines[0][:STEP_MOST]
    return line + (" …" if len(lines) > 1 or line != lines[0] else "")


def step_line(part, folder, tokens):
    """One command or file in one line: Bash(git status), Update(src/shop.py)."""
    line = one_line(short_path(part["detail"], folder) if part["path"] else part["detail"], tokens)
    return one_line(part["text"], tokens) + ("(" + line + ")" if line else "")


def short_path(path, folder):
    for start, name in ((folder, ""), (str(Path.home()), "~/")):
        if start and path.startswith(start.rstrip("/") + "/"):
            return name + path[len(start.rstrip("/")) + 1:]
    return path


def own_prompts():
    import board_driver  # it imports half of the board
    return (board_driver.PROMPT, board_driver.PROMPT_AGAIN, board_hooks.SAID_NO)


OWN_PROMPTS = own_prompts()    # how a prompt begins that the board wrote


# A conversation in the memory of the agent's window.

class WatchedConversation:
    """The turns the board ran for a session since its server started, from board_watch.Conversation."""

    def __init__(self, notes, folder, tokens):
        self.notes, self.folder, self.tokens = notes, str(folder or ""), tokens
        self.lock = threading.Lock()
        self.looked = time.monotonic()
        self.lines = {}   # number of an entry -> (its change, its line here)
        self.turns = []

    def follow(self):
        with self.notes.lock:
            views = [(entry.change, entry.view()) for entry in self.notes.entries.values() if not entry.fields.get("gone") and not entry.fields.get("before")]
        turns, kept = [], {}
        for change, view in views:
            at = view["at"]
            if view["kind"] == "sent":
                start = seconds_of(at)
                if turns:
                    turns[-1].until = start
                turns.append(self.begun(Turn("w" + str(view["id"]) + "-" + at, at, start), view))
            elif turns and view["kind"] in ("text", "tool"):
                held = self.lines.get(view["id"])
                kept[view["id"]] = held if held and held[0] == change else (change, self.line(view))
                turns[-1].entries.append(kept[view["id"]][1])
                turns[-1].last = at
        self.turns, self.lines = turns, kept

    def begun(self, turn, view):
        for part in view.get("parts") or []:
            turn.given.setdefault(part["card"], []).append({"question": shown_text(part["question"], self.tokens), "words": shown_text(part["words"], self.tokens)})
        return turn

    def line(self, view):
        if view["kind"] == "text":
            return {"kind": "text", "text": shown_text(view["text"], self.tokens)}
        command = view.get("command")
        return {"kind": "step", "text": "Ran(" + one_line(command, self.tokens) + ")" if command else one_line(view.get("title") or "A tool", self.tokens)}

    def turn_at(self, when):
        return next((turn for turn in reversed(self.turns) if turn.start <= when), None)


# What belongs to a card.

class Board:
    """What the board's store says of a card at one look: its session's conversation, the lines of the conversations that wrote on it, and the
    replies on it."""

    def __init__(self, store, card_id):
        with store.lock:
            card = store.docs["streams"].get(card_id)
            if card is None:
                raise Refused(404, "no card " + str(card_id))
            self.card, self.session = card_id, card["data"].get("owner") or store.home_session()
            talk = [dict(doc["data"], id=doc["id"]) for doc in store.docs["talk"].values() if doc["data"].get("sid") and doc["data"].get("sidAt")]
            self.items = {doc["id"]: doc["data"] for doc in store.docs["items"].values()}
            self.now_sid = store.driver.newest_record(self.session)[0] or store.claude_ids.get(self.session)
            wrote = {line["sid"] for line in talk if line.get("stream") == card_id}
            self.sids = {sid: conversation_of(store, sid) for sid in sorted(wrote | {self.now_sid} - {None}) if board_hooks.SESSION_ID.match(str(sid))}
        self.lines = {sid: [] for sid in self.sids}
        for line in talk:
            when = seconds_of(line["sidAt"]) if line["sid"] in self.lines else None
            if when is not None:
                self.lines[line["sid"]].append((when, line))
        for lines in self.lines.values():
            lines.sort(key=lambda pair: pair[0])
        self.whens = {sid: [when for when, _ in lines] for sid, lines in self.lines.items()}

    def times(self, sid):
        """When the conversation wrote on the card, the last time first."""
        return [when for when, line in reversed(self.lines.get(sid, [])) if line.get("stream") == self.card]

    def about(self, turn, sid):
        """(the cards the turn is on, its lines on this card, the ids of the replies on this card that it was given)."""
        whens = self.whens.get(sid, [])
        lines = [line for _, line in self.lines.get(sid, [])[bisect.bisect_left(whens, turn.start):bisect.bisect_left(whens, turn.until)]]
        stamped = {name for name in turn.named if name in self.items}
        cards = {line.get("stream") for line in lines} | {self.items[name].get("stream") for name in stamped} | set(turn.given)
        own = [line for line in lines if line.get("stream") == self.card]
        given = {name for name in stamped if self.items[name].get("stream") == self.card}
        answered = {line["item"]: line["sidAt"] for line in own if line.get("item") in self.items}
        given = {name for name in given if words_on(self.items[name]) and self.replied(name) <= (seconds_of(turn.last) or 0)}
        given |= {name for name, at in answered.items() if words_on(self.items[name]) and self.replied(name) <= seconds_of(at)}
        return cards, [line["id"] for line in own], given

    def replied(self, name):
        return seconds_of(self.items[name].get("repliedAt")) or FOREVER


def conversation_of(store, sid):
    """(the adapter, the folder) of a conversation, by the session record."""
    entry = store.records.get(sid) or {}
    name = entry.get("agent") or (store.hooks_seen.get(sid) or {}).get("agent") or agent.current().NAME
    folders = [entry.get("folder")] + [held.get("folder") for held in (entry.get("names") or {}).values() if isinstance(held, dict)]
    return agent.AGENTS.get(name, agent.current()), next(filter(None, folders), "")


def words_on(item):
    """What the person wrote on an item, their choice first."""
    return "\n".join(str(item[field]) for field in ("choice", "reply") if item.get(field))


class Sessions:
    """What the page asked for lately, for one board."""

    def __init__(self, store, project, tokens):
        self.store, self.project, self.tokens = store, project, tokens
        self.lock = threading.Lock()
        self.open = {}   # (conversation, the kind of source) -> FileConversation or WatchedConversation
        self.known_tokens = None

    def answer(self, body):
        """{card, have: {turn id: mark}, turns, only} -> the turns of the card, oldest first, each whole or, when the page `have` it as it is,
        with its id and mark alone. `why`: why there is nothing to show. `only` "why": that alone."""
        board = Board(self.store, body.get("card"))
        sources = self.sources(board)
        if not sources:
            return {"why": self.why_not(board)}
        if body.get("only") == "why":
            return {"why": ""}
        have = body.get("have") if isinstance(body.get("have"), dict) else {}
        wanted = min(max(body["turns"], 1), TURNS_MOST) if type(body.get("turns")) is int else TURNS_SHOWN
        found, whole = self.turns_of(board, sources, wanted)
        views, given = [], set()
        for turn, sid in found:
            views.append(self.view(board, turn, sid, given))
        shown = []
        for view in views[-wanted:]:
            view["mark"] = hashlib.sha256(json.dumps(view, sort_keys=True).encode("utf-8", "replace")).hexdigest()[:16]
            shown.append({"id": view["id"], "mark": view["mark"]} if have.get(view["id"]) == view["mark"] else view)
        since = self.store.driver.conversations.started if all(isinstance(source, WatchedConversation) for source in sources.values()) else ""
        return {"why": "", "turns": shown, "more": len(views) > wanted, "whole": whole, "since": since}

    def sources(self, board):
        """{conversation id: where its turns come from}, of those that can be shown."""
        found, tokens = {}, self.tokens()
        with self.lock:
            if tokens != self.known_tokens:
                self.open, self.known_tokens = {}, tokens  # what was read may hold the new one
            now = time.monotonic()
            self.open = {key: source for key, source in self.open.items() if now - source.looked < KEPT_SECONDS}
            for sid, (adapter, folder) in board.sids.items():
                source = self.source(board, sid, adapter, folder or str(self.project), tokens)
                if source:
                    source.looked, found[sid] = now, source
            if board.now_sid is None and self.runs(board.session):
                found[None] = self.watched(board, str(self.project), tokens)
        return found

    def source(self, board, sid, adapter, folder, tokens):
        if not hasattr(adapter, "conversation_path"):
            return self.watched(board, folder, tokens) if sid == board.now_sid and self.runs(board.session) else None
        held = self.open.get((sid, "file"))
        if held is None or not held.path.is_file():
            path = adapter.conversation_path(sid, folder)
            held = FileConversation(adapter, path, folder, tokens) if path else None
            self.open.pop((sid, "file"), None)
            if held:
                self.open[sid, "file"] = held
        return held

    def watched(self, board, folder, tokens):
        key = (board.session, "window")
        return self.open.setdefault(key, WatchedConversation(self.store.driver.conversations.of(board.session), folder, tokens))

    def runs(self, session):
        """Whether the board runs the turns of this session's agent."""
        adapter = self.store.driver.adapter_of(session)
        return adapter is not None and self.store.driver.can_run(adapter)

    def why_not(self, board):
        adapters = [adapter for sid, (adapter, _) in board.sids.items() if sid == board.now_sid] or [adapter for adapter, _ in board.sids.values()]
        adapter = adapters[0] if adapters else self.store.driver.adapter_of(board.session) or agent.current()
        if hasattr(adapter, "conversation_path"):
            return "The file of this conversation is not on this computer." if adapters else "No conversation is known for this card yet."
        return adapter.SHORT_NAME + " does not show its conversation to the board, but for the turns that the board runs."

    def turns_of(self, board, sources, wanted):
        """([(turn, conversation id)], oldest first, one more than wanted when there are more; whether all were looked up)."""
        found, whole, stop = {}, True, time.monotonic() + LOOK_SECONDS
        for sid, source in sources.items():
            with source.lock:
                try:
                    source.follow()
                    self.name_what_runs(board, sid, source)
                    own = {turn.id: (turn, sid) for turn in source.turns if self.belongs(board, turn, sid)}
                    for when in board.times(sid):
                        if len(own) > wanted:
                            break
                        if time.monotonic() > stop:
                            whole = False
                            break
                        turn = source.turn_at(when)
                        if turn:
                            own[turn.id] = (turn, sid)
                except OSError:
                    continue  # the file went away while it was read: the next look says so
            for turn_id, pair in own.items():   # a conversation that went on in another file has its older turns in both
                if turn_id not in found or board.about(*pair)[1]:
                    found[turn_id] = pair
        return sorted(found.values(), key=lambda pair: (pair[0].start, pair[0].place))[-wanted - 1:], whole

    def belongs(self, board, turn, sid):
        return board.card in board.about(turn, sid)[0]

    def name_what_runs(self, board, sid, source):
        """The turn the board runs now, in the agent's own file: the driver knows its replies before the agent wrote a line."""
        session = self.store.driver.sessions.get(board.session)
        now = session.now if session else None
        if not isinstance(source, FileConversation) or sid != board.now_sid or now is None or now.over or not source.turns:
            return
        if source.turns[-1].start >= (seconds_of(now.start) or FOREVER) - 1:
            source.turns[-1].named |= {item["id"] for _, item in now.waiting if item.get("id")} | {item_id for _, item_id in now.replies}

    def view(self, board, turn, sid, given):
        """The turn as the page gets it. Of a turn on several cards the page shows what names this card, and of its commands how many they were. Each
        reply stands in the first turn that was given it (`given`)."""
        cards, lines, replies = board.about(turn, sid)
        tokens = self.known_tokens or []
        asked = [board.items[name] for name in sorted(replies - given, key=lambda name: str(board.items[name].get("repliedAt") or ""))]
        given |= replies
        you = turn.given.get(board.card) or [{"question": "" if item.get("askedBy") == "you" else shown_text(str(item.get("title") or ""), tokens), "words": shown_text(words_on(item), tokens)} for item in asked]
        several = len(cards) > 1
        entries = [entry for entry in turn.entries if entry["kind"] != "step"] if several else turn.entries
        return {"id": turn.id, "at": turn.at, "last": turn.last, "several": several, "lines": lines, "items": sorted(replies), "you": you, "entries": list(entries), "cut": turn.cut,
                "steps": sum(1 for entry in turn.entries if entry["kind"] == "step") if several else 0}
