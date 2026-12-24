"""The window that shows what an agent the board runs (board_driver.py) says and does while it works: "Watch Bob".

- Watched is the client the driver talks to the agent through. It passes everything on as it is, and its Notes write a copy into
  the session's Conversation. A failure of the notes never reaches the driver.
- Conversation holds what was noted, as entries in order, in this server's memory only: an output can hold a password, so
  no file, log, snapshot, phone page or team server gets any of it. The oldest entries go when it holds more than
  ENTRIES_KEPT or BYTES_KEPT, and one text is cut at TEXT_KEPT.
- An agent sends the earlier conversation when the board opens it (session/load). It comes first, marked as from before the board
  started. When the conversation is opened again later, only what was said outside the board meanwhile is added.
- A window (watch.html) asks for what changed since its last request, once a second at most, and gets its answer at once: it holds
  no connection, since a browser opens only six to one address. It reads only.

The turns that cannot act, for Explain and the written overview, have no window: board_closed.py runs them.
"""

import json
import sys
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import board_forms
import board_hooks
from acp_client import AcpClient, AgentError
from board_cards import label_of

PAGE_PATH = "/watch"
NEWS_PATH = "/api/watch"
ENTRIES_KEPT = 2000
BYTES_KEPT = 5 * 1024 * 1024
TEXT_KEPT = 100 * 1024
WATCHED_SECONDS = 90   # a window that asked in this time is open: a browser lets a hidden one ask once a minute
PIECES = 256           # pieces of one text kept apart before they are joined
PALETTES = ("/* Colour palettes", "/* Size, a viewer's choice")   # where board.html's colours start and end
SPOKEN = {"agent_message_chunk": "text", "agent_thought_chunk": "thought"}


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def bytes_of(text):
    return len(text.encode("utf-8", "replace"))


class Entry:
    """One line of the window: its kind, its fields, and a text that can grow, kept as UTF-8. Of the text the first TEXT_KEPT
    bytes stay; `whole` is how long it was."""

    def __init__(self, number, kind, fields, text):
        self.number, self.kind, self.fields, self.change = number, kind, fields, 0
        self.at = now_iso()
        self.pieces, self.kept, self.whole = [], 0, 0
        self.add(text)

    def add(self, piece):
        piece = piece.encode("utf-8", "replace")
        self.whole += len(piece)
        piece = piece[:TEXT_KEPT - self.kept]
        self.kept += len(piece)
        if piece:
            self.pieces.append(piece)
        if len(self.pieces) > PIECES:
            self.pieces = [b"".join(self.pieces)]

    def replace(self, text):
        self.pieces, self.kept, self.whole = [], 0, 0
        self.add(text)

    def size(self):
        return self.kept + bytes_of(json.dumps(self.fields))

    def view(self):
        self.pieces = [b"".join(self.pieces)]
        text = self.pieces[0].decode("utf-8", "ignore")  # the cut can go through a character
        return dict(self.fields, id=self.number, kind=self.kind, at=self.at, text=text, whole=self.whole if self.whole > TEXT_KEPT else 0)


class Conversation:
    """What was said in one session since the server started. Its methods may be called from any thread."""

    def __init__(self):
        self.lock = threading.RLock()
        self.entries = OrderedDict()  # number -> Entry, oldest first
        self.sizes = {}               # number -> its size as counted in `held`
        self.held = 0
        self.count = self.change = 0
        self.dropped = False
        self.sid = None
        self.stored = (0, 0)          # of what the agent sent of the conversation last: how many prompts, and how much after the last one
        self.prompts = []             # the texts of the prompts sent since. The agent may not have kept each
        self.back = None              # the mark after what was done outside the board
        self.refused = None           # (its prompt, its end) of the last turn when the agent took no part in it

    def add(self, kind, text="", **fields):
        with self.lock:
            self.count += 1
            entry = self.entries[self.count] = Entry(self.count, kind, cut_fields(fields), text)
            self.sizes[entry.number] = 0
            self.touch(entry)
            return entry

    def touch(self, entry, text=None, **fields):
        """Changes the entry, and drops the oldest ones when that is too much. Of one that was dropped only the state goes on: a
        turn that runs still asks for it."""
        with self.lock:
            if self.entries.get(entry.number) is not entry:
                entry.fields = {"state": fields.get("state", entry.fields.get("state"))}
                return
            entry.fields.update(cut_fields(fields))
            if text is not None:
                entry.replace(text)
            size = entry.size()
            self.held += size - self.sizes[entry.number]
            self.sizes[entry.number] = size
            self.change += 1
            entry.change = self.change
            while len(self.entries) > ENTRIES_KEPT or (self.held > BYTES_KEPT and len(self.entries) > 1):
                number, oldest = self.entries.popitem(last=False)
                self.held -= self.sizes.pop(number)
                self.dropped = True
                oldest.replace("")
                oldest.fields = {"state": oldest.fields.get("state")}

    def say(self, kind, piece):
        """A piece of the agent's message or thinking: it goes on with the last entry when that is of the same kind."""
        with self.lock:
            last = next(reversed(self.entries.values()), None)
            if last is None or last.kind != kind or last.fields.get("before"):
                self.add(kind, piece)
                return
            last.add(piece)
            self.touch(last)

    def since(self, change):
        """What changed after `change`, as a window gets it."""
        with self.lock:
            return {"change": self.change, "oldest": next(iter(self.entries), self.count + 1), "dropped": self.dropped,
                    "entries": [entry.view() for entry in self.entries.values() if entry.change > change]}


def cut(text):
    """A text that goes out as UTF-8: half a character, which JSON can hold, becomes a question mark."""
    text = text.encode("utf-8", "replace")
    return text.decode("utf-8") if len(text) <= TEXT_KEPT else text[:TEXT_KEPT].decode("utf-8", "ignore") + "\n(cut here)"


def cut_fields(fields):
    """A field is a title or a command, and as long as the agent makes it."""
    return {name: cut(value) if isinstance(value, str) else [cut(one) if isinstance(one, str) else one for one in value] if isinstance(value, list) else value
            for name, value in fields.items()}


class Conversations:
    """Those of a server, by session name, and when a window last asked for one."""

    def __init__(self):
        self.lock = threading.Lock()
        self.started = now_iso()
        self.by_session = {}
        self.asked = None

    def of(self, session):
        with self.lock:
            return self.by_session.setdefault(session, Conversation())

    def watched(self):
        return self.asked is not None and time.monotonic() - self.asked < WATCHED_SECONDS


# What the agent sends, in the window's words.

def text_of(content):
    """The words of one content block of the protocol."""
    if not isinstance(content, dict):
        return ""
    return str(content.get("text") or "") if content.get("type", "text") == "text" else "[" + str(content.get("type")) + "]"


def output_of(update):
    """The output in a tool call or its update, or None when it brings none. `content` is what the agent shows of it,
    `rawOutput` what the tool gave."""
    parts = []
    for part in update.get("content") or []:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "content":
            parts.append(text_of(part.get("content")))
        elif part.get("type") == "diff":
            parts.append(str(part.get("path") or "") + "\n\nBefore:\n" + str(part.get("oldText") or "") + "\n\nAfter:\n" + str(part.get("newText") or ""))
    if parts:
        return "\n".join(parts)
    raw = update.get("rawOutput")
    if raw is None:
        return None
    return raw if isinstance(raw, str) else json.dumps(raw, indent=1, ensure_ascii=False)


def tool_fields(update):
    """What a tool call says of itself: only the fields this update brings."""
    import board_driver  # it imports this file
    fields = {}
    if update.get("title"):
        fields["title"] = str(update["title"])
    wanted = update.get("rawInput")
    if isinstance(wanted, dict) and wanted:
        others = {key: value for key, value in wanted.items() if key != board_driver.command_key(wanted)}
        fields["command"] = board_driver.command_of(update)
        fields["arguments"] = json.dumps(others, indent=1, ensure_ascii=False) if others else ""
    places = [str(place["path"]) for place in update.get("locations") or [] if isinstance(place, dict) and place.get("path")]
    if places:
        fields["places"] = places[:20]
    return fields


def plan_text(update):
    marks = {"completed": "done", "in_progress": "now"}
    steps = [step for step in update.get("entries") or [] if isinstance(step, dict)]
    return "\n".join("- " + str(step.get("content") or "") + (" (" + marks[step["status"]] + ")" if step.get("status") in marks else "") for step in steps)


STATES = {"completed": "done", "failed": "failed"}   # of a tool; any other one runs


class Watched(AcpClient):
    """The agent's program for `session`, the driver's Session, with notes of what goes to it and comes from it."""

    def __init__(self, session, command, folder, environment):
        self.notes = Notes(session)
        super().__init__(command, folder, environment)

    def begin(self, method, params):
        self.notes.take(self.notes.begins, method, params)
        call = super().begin(method, params)
        if method == "session/prompt":
            self.notes.prompting = call
        return call

    def take(self):
        prompting = self.notes.prompting
        over = prompting is not None and prompting.over.is_set()  # asked first: all it sent before is in the messages then
        messages = super().take()
        self.notes.take(self.notes.came, messages)
        if over:
            self.notes.take(self.notes.turn_ended)
        return messages

    def began(self, turn):
        """The driver's word that the agent works, and on which replies."""
        self.notes.take(self.notes.show_given, turn)

    def answer(self, request, result, by_board=False):
        super().answer(request, result)
        self.notes.take(self.notes.answered, request, result, by_board)

    def refuse(self, request):
        super().refuse(request)
        self.notes.take(self.notes.answered, request, {})

    def stop(self, seconds=None):
        self.notes.take(self.notes.turn_ended)
        super().stop(seconds)


def watched(session, command, folder, environment):
    """The agent's program with notes, through the adapter's own client where its protocol is another one."""
    if not hasattr(session.adapter, "drive_client"):
        return Watched(session, command, folder, environment)
    return type("Watched", (Watched, session.adapter.drive_client()), {})(session, command, folder, environment)


class Notes:
    """Writes what one agent program says and does into its session's conversation. One prompt at a time runs in it,
    `prompting`."""

    def __init__(self, session):
        self.session = session
        self.conversation = session.driver.conversations.of(session.name)
        self.loading = None      # the conversation's id while the agent opens it: what it sends then is from before
        self.prompting = None    # the Call of the prompt that runs
        self.sent = None         # the entry of that prompt
        self.opened = None       # and of the one that began the turn: after a no, some agents get a second one (Session.told_no)
        self.ended = None        # the entry of the last turn's end
        self.heard = False       # the agent did something in this turn
        self.cost = None         # what the conversation cost so far
        self.tokens = 0          # what the turn took, of an agent that counts tokens and no cost
        self.plan = None
        self.tools = {}          # tool call id -> its entry, of this turn
        self.asks = {}           # request id -> (its entry, {option id: (name, kind)}, tool call id, the form's fields)

    def take(self, function, *given):
        """Makes one note. A failure stays here: the window is a copy, and the turn goes on without it. No lock is held: some notes
        read the store, and the server's end holds the store's lock while it stops the program."""
        try:
            function(*given)
        except Exception as error:  # its words can hold what the agent sent
            print("The window of " + self.session.name + " missed something: " + type(error).__name__, file=sys.stderr, flush=True)

    def begins(self, method, params):
        self.loading = params.get("sessionId") if method == "session/load" else None
        if method == "session/prompt":
            self.prompted(params)
        elif method == "session/new":
            self.opened_new()

    def came(self, messages):
        if self.loading:
            sid, self.loading = self.loading, None
            self.loaded(messages, sid)
            return
        for message in messages:
            self.take(self.hear, message)

    # A turn.

    def prompted(self, params):
        """What the board sends: what the person wrote, by card, and the line itself."""
        conversation, blocks = self.conversation, params.get("prompt") or []
        line = "\n".join(str(block.get("text") or "") for block in blocks if block.get("type") == "text")
        images = sum(1 for block in blocks if block.get("type") == "image")
        goes_on = line.startswith(board_hooks.SAID_NO)
        self.heard = False
        conversation.sid = params.get("sessionId")
        conversation.prompts.append(line)
        fields = {"parts": [] if goes_on else [part_of(card, item) for card, item in self.session.now.waiting], "images": images}
        if conversation.refused:  # the same prompt again, such as while the agent is busy elsewhere: one entry for all of them
            self.sent, refusal = conversation.refused
            conversation.touch(refusal, gone=True)
            conversation.touch(self.sent, line, **fields)
        else:
            self.sent = conversation.add("sent", line, **fields)
        if goes_on:
            conversation.touch(self.ended, gone=True)  # the turn did not end there
        else:
            self.opened, self.tokens = self.sent, 0

    def show_given(self, turn):
        """The replies the agent's hook handed it, which can be more than those the turn was started for. A turn that goes on with a
        question set aside (board_aside.py) has its answer first. The replies from before the question are not new."""
        store, parts, before = self.session.store, [], []
        if turn.resumed:
            parts, before = [part_of(*turn.waiting[0])], turn.resumed[1]["replies"]
        for card_id, item_id in turn.replies:
            card, item = store.get("streams", card_id), store.get("items", item_id)
            if card and item and item_id not in before:
                parts.append(part_of(dict(card["data"], id=card_id), item["data"]))
        if parts:
            self.conversation.touch(self.opened, parts=parts)

    def hear(self, message):
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if "id" in message:
            self.heard = True
            self.asked(message, params)
            return
        update = params.get("update") if message.get("method") == "session/update" and isinstance(params.get("update"), dict) else {}
        kind = update.get("sessionUpdate")
        if kind in SPOKEN:
            self.heard = True
            self.conversation.say(SPOKEN[kind], text_of(update.get("content")))
        elif kind == "tool_call" or (kind == "tool_call_update" and str(update.get("toolCallId")) in self.tools):  # else it is late, of a turn that ended
            self.heard = True
            self.hear_tool(update)
        elif kind == "plan":
            if self.plan is None:
                self.plan = self.conversation.add("plan")
            self.conversation.touch(self.plan, plan_text(update))
        elif kind == "usage_update":
            self.hear_cost(update)
        elif kind == "questions":  # it does not wait for the answers
            self.heard = True
            self.conversation.add("text", "\n\n".join("\n- ".join([question["title"]] + question["options"]) for question in update["questions"]))

    def hear_cost(self, update):
        amount = update["cost"].get("amount") if isinstance(update.get("cost"), dict) else None
        if isinstance(amount, (int, float)) and not isinstance(amount, bool):
            self.cost = amount

    def hear_tool(self, update):
        call_id = str(update.get("toolCallId"))
        entry = self.tools.get(call_id)
        if entry is None:
            entry = self.tools[call_id] = self.conversation.add("tool", title="A tool", state="runs")
        fields = tool_fields(update)
        if entry.fields["state"] not in ("refused", "asks"):
            fields["state"] = STATES.get(update.get("status"), entry.fields["state"])
        self.conversation.touch(entry, output_of(update), **fields)

    def asked(self, request, params):
        options, fields, call_id = {}, {}, None
        if request["method"] == "session/request_permission":
            call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
            call_id = str(call.get("toolCallId"))
            if call_id not in self.tools:
                self.hear_tool(call)
            tool = self.tools[call_id]
            words = str(call.get("title") or tool.fields["title"])
            options = {option.get("optionId"): (str(option.get("name")), str(option.get("kind"))) for option in params.get("options") or [] if isinstance(option, dict)}
            shown = [name for name, _ in options.values()]
            self.conversation.touch(tool, state="asks")
        elif request["method"] == "elicitation/create":
            import board_driver  # it imports this file
            # The question as the card has it: for an agent whose form has a question in each field, those.
            questions = self.session.adapter.DRIVE_FORM_FIELDS and board_forms.questions_of(params) or [params]
            words = "\n".join(str(question.get("message") or "a question") for question in questions)
            schema = params.get("requestedSchema") if isinstance(params.get("requestedSchema"), dict) else {}
            named = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
            fields = {key: board_driver.choices_of(field) if isinstance(field, dict) else {} for key, field in named.items()}
            shown = [name for offered in fields.values() for name in offered]
        else:
            words, shown = "It sent a request the board does not know: " + str(request["method"]), []
        self.asks[request["id"]] = (self.conversation.add("ask", words, options=shown, answer="", state="open"), options, call_id, fields)

    def answered(self, request, result, by_board=False):
        """What went back to the agent. A choice is the person's, now or before (board_aside.give), or the board's in a turn that
        runs without asking (`by_board`, board_allow.py); a form or a request the board cannot show it declines itself."""
        if request["id"] not in self.asks:
            return  # its turn ended
        entry, options, call_id, fields = self.asks.pop(request["id"])
        outcome = result.get("outcome") if isinstance(result.get("outcome"), dict) else {}
        state, said, refused = "withdrawn", "", False
        if outcome.get("outcome") == "selected":
            said, kind = options.get(outcome.get("optionId"), ("", ""))
            state, refused = "answered", kind.startswith("reject")
        elif result.get("action") == "accept":
            state, said = "answered", ", ".join(form_words(fields.get(key) or {}, value) for key, value in (result.get("content") or {}).items())
        elif not outcome and result.get("action") != "cancel":
            state = "declined"
        self.conversation.touch(entry, state=state, answer=said, **({"byBoard": True} if by_board else {}))
        tool = self.tools.get(call_id)
        if tool:
            self.conversation.touch(tool, state="refused" if refused else "runs" if state == "answered" else "stopped")

    def turn_ended(self):
        """The prompt was answered, or the program ended before, or the board ends it."""
        import board_driver  # it imports this file
        call, self.prompting = self.prompting, None
        if call is None:
            return  # none runs
        conversation, name = self.conversation, self.session.adapter.SHORT_NAME
        for entry, _, _, _ in self.asks.values():
            conversation.touch(entry, state="withdrawn")
        for tool in self.tools.values():
            if tool.fields["state"] in ("runs", "asks"):
                conversation.touch(tool, state="stopped")
        self.tools, self.asks, self.plan = {}, {}, None
        if not call.over.is_set():
            reason, why = "failed", "The board ended this turn before " + name + " finished."
        elif call.error and not isinstance(call.error, AgentError):
            reason, why = "failed", name + " stopped before it finished."
        elif call.error:
            reason, why = "failed", call.error.text
        else:
            stop = str(call.value().get("stopReason"))
            reason = {"end_turn": "done", "cancelled": "cancelled"}.get(stop, "early")
            why = stop if reason == "early" else ""
            self.tokens += board_driver.tokens_in(call.value())
        spent = self.session.spent
        cost = round(self.cost - spent, 4) if self.cost is not None and spent is not None and self.heard else None
        nothing_came = reason == "failed" and not self.heard
        if nothing_came and conversation.refused:
            conversation.touch(conversation.refused[1], why, gone=False)
            return
        end = self.ended = conversation.add("end", why, reason=reason, cost=cost, tokens=self.tokens or None)
        conversation.refused = (self.sent, end) if nothing_came else None

    # The conversation from before.

    def opened_new(self):
        """The board opens a new conversation, since there was none to go on with."""
        conversation = self.conversation
        conversation.refused = conversation.sid = None
        conversation.stored, conversation.prompts = (0, 0), []
        if conversation.entries:
            conversation.add("mark", "A new conversation")

    def loaded(self, messages, sid):
        """What the agent sent while it opened the conversation again: all that was said in it."""
        conversation = self.conversation
        updates = [message["params"]["update"] for message in messages if message.get("method") == "session/update"
                   and isinstance(message.get("params"), dict) and isinstance(message["params"].get("update"), dict)]
        for update in updates:
            if update.get("sessionUpdate") == "usage_update":
                self.hear_cost(update)
        updates = [update for update in updates if update.get("sessionUpdate") in ("user_message_chunk", "tool_call", *SPOKEN)]
        same, stored, sent = conversation.sid == sid, conversation.stored, conversation.prompts
        places = prompts_in(updates)
        conversation.stored, conversation.prompts = (len(places), len(updates) - (places[-1] + 1 if places else 0)), []
        if same:
            self.add_outside(said_since(updates, stored, sent))
            return
        conversation.sid, conversation.refused = sid, None
        if updates and conversation.entries:
            conversation.add("mark", "Another conversation, from before")
            self.add_earlier(updates)
            conversation.add("mark", "Now in that conversation")
        elif updates:
            conversation.add("mark", "Before the board started")
            self.add_earlier(updates)
            conversation.add("mark", "Since the board started")
        else:
            conversation.add("mark", self.session.adapter.SHORT_NAME + " did not send what was said before.")

    def add_outside(self, updates):
        """What the person did with the conversation elsewhere. While the agent is busy there the board tries again and again, so this
        can come in parts: they stand as one, and the prompt that was refused comes after them, when it is sent again."""
        if not updates:
            return
        conversation = self.conversation
        for entry in conversation.refused or ():
            conversation.touch(entry, gone=True)
        conversation.refused = None
        last = next((entry for entry in reversed(conversation.entries.values()) if not entry.fields.get("gone")), None)
        if last is not None and last is conversation.back:
            conversation.touch(last, gone=True)
        else:
            conversation.add("mark", "Meanwhile, outside the board")
        self.add_earlier(updates)
        conversation.back = conversation.add("mark", "On the board again")

    def add_earlier(self, updates):
        import board_driver  # it imports this file
        conversation = self.conversation
        for update in updates:
            kind = update["sessionUpdate"]
            if kind == "user_message_chunk":
                prompt = text_of(update.get("content"))
                conversation.add("sent", prompt, before=True, byBoard=prompt.startswith((board_driver.PROMPT, board_driver.PROMPT_AGAIN, board_hooks.SAID_NO)))
            elif kind == "tool_call":
                conversation.add("tool", output_of(update) or "", before=True, **dict({"title": "A tool"}, **tool_fields(update), state=STATES.get(update.get("status"), "stopped")))
            else:
                conversation.add(SPOKEN[kind], text_of(update.get("content")), before=True)


def prompts_in(updates):
    """Where each prompt of a conversation starts. An image is part of the prompt before it."""
    return [place for place, update in enumerate(updates) if update["sessionUpdate"] == "user_message_chunk"
            and isinstance(update.get("content"), dict) and update["content"].get("type", "text") == "text"]


def said_since(updates, stored, sent):
    """What of the conversation is not shown yet. `stored`, (prompts, what followed the last one), was there the last time. After it come
    the turns of the board's own prompts `sent`, shown as they ran, each only if the agent kept it: one that found it busy is not
    there. The rest was done elsewhere."""
    count, after = stored
    places = prompts_in(updates)
    if len(places) < count:
        return []  # the agent shortened it
    start = (places[count - 1] + 1 if count else 0) + after
    turn = count
    for text in sent:
        if turn < len(places) and text_of(updates[places[turn]].get("content")) == text:
            turn += 1
    more = updates[start:places[count]] if count < len(places) else updates[start:]  # the last turn there went on
    return more + (updates[places[turn]:] if turn < len(places) else [])


def form_words(offered, value):
    names = {json.dumps(kept): name for name, kept in offered.items()}
    values = value if isinstance(value, list) else [value]
    return ", ".join(names.get(json.dumps(one), str(one)) for one in values)


def part_of(card, item):
    """What the person wrote on one card: {card, label, title, question, words}."""
    own = item.get("askedBy") == "you"
    words = "\n".join(part for part in (str(item.get("choice") or ""), str(item.get("reply") or "")) if part)
    return {"card": card["id"], "label": label_of(card), "title": cut(str(card.get("title") or "")),
            "question": "" if own else cut(str(item.get("title") or "")), "words": cut(words or str(item.get("title") or ""))}


# The window: its page, and what it asks for.

def page(token):
    """watch.html with the board's own colours, which stay in board.html, and the token its requests need."""
    folder = Path(__file__).resolve().parent
    board = (folder / "board.html").read_text(encoding="utf-8")
    colours = board[board.index(PALETTES[0]):board.index(PALETTES[1])]
    return (folder / "watch.html").read_text(encoding="utf-8").replace("/*COLOURS*/", colours).replace('"__TOKEN__"', json.dumps(token))


def news(driver, session, started, change):
    """What a window gets that has all up to `change` of the server started at `started`: the state of the session, and the entries that
    changed since. From another server's window all."""
    conversations = driver.conversations
    conversations.asked = time.monotonic()
    adapter = driver.adapter_of(session)
    view = driver.view().get(session) or {}
    known = int(change) if started == conversations.started and change.isdigit() else 0
    return dict(conversations.of(session).since(known), started=conversations.started, agent=adapter.SHORT_NAME if adapter else "", state=view.get("state") or "waiting")
