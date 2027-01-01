"""The board runs an agent that cannot wake by itself (IBM Bob, Antigravity, Codex): when the person answers on a card of such a session,
the board's server starts one turn of it, and its permission requests and questions come to the card as asks.

It runs every such agent it can (look_at_agents: the command is there, and new enough). One
Session per session name, each with its own thread, talks to the agent over acp_client.py:

- It starts when a reply or a note of the person waits on a card of the session, or a card they moved to it, waits
  SETTLE_SECONDS for more, then runs one turn for all of them. A teammate's note, a due time or a digest starts none.
- The prompt is one line. The replies reach the agent through the plugin's prompt hook, as at a prompt of the person
  (board_hooks.py, told by RIVER_BOARD_DRIVEN which board runs the turn). What the hook handed over is read from its
  own file, and marked seen once the agent works.
- The conversation is the newest one the session record has for the name. With none, the agent opens a new one, and its
  start hook notes it in the record.
- A permission request or a form is an open item with a `drive` field, and its answer goes back to the agent. The agent
  may run something only when the person chose that option on that very item, and said nothing else: with words the item
  opens again. Only the page's answer (`answer`) and the import from the phone page may write such an item
  (check_writes), and the waiter, the hooks and the wake rules leave it out (board.waiting_replies).
- A question that waits for the person holds up nothing else: board_aside.py ends its turn when they wrote on another card, or a
  note in place of an answer.
- At the turn's end the replies close, and the agent's last message goes on each card it wrote no line on itself.
- With "Bob works without asking" on (DRIVE_ALONE_SETTING), a turn starts the agent with DRIVE_ALONE, which approves what the
  agent's own check does not hold back; the board answers no request itself. Replies on a card with a teammate's text
  (board_alone.py) wait for a turn of their own, in which the agent asks, in the same conversation. An agent with no such start
  (DRIVE_ALONE_BOARD_ALLOWS) goes on asking, and in such a turn the board itself allows each request once (board_allow.py).
- An agent that loses a turn when two programs have its conversation open (the adapter's conversation_file) gets no turn while
  another one has it, and its process ends with each turn. One whose turn ends without a word at a Deny gets one more prompt.
- An agent with a protocol of its own has a client that speaks the usual one to this module (the adapter's drive_client). One whose
  hooks the person has to trust first gets the replies in the prompt (board_handover.py). One that would take a folder for trusted by itself starts there only
  once the person said so (folder_place).
- What stops the board (a used-up quota, signed out, too old, busy for long, too many turns, a failure) is an open item too, a hold:
  nothing runs for the session until the person chooses its first option. A turn that ends early is run again once by
  itself, but not after the agent had started a tool: that is a hold.

drive.json beside the data keeps what a restart needs: when the last hour's turns started, the turns under way, the
replies of a turn cut off, so that a second one asks, and the folders the person let an agent work in. What
of it decides whether the person is asked is kept outside the project too, and counts from there at a start (board_trust.py). This module takes the store and the adapters; Bob's own words are in
agent_bob.py.

A turn that must not be able to act, for Explain and the written overview, is not run here but in board_closed.py. The driver
keeps what those need over a restart, starts the overview's (board_overview_turn.py) when it looks for turns, and ends
their processes with its own.
"""

import base64
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_alone
import board_doctor
import board_forms
import board_handover
import board_home
import board_hooks
import board_items
import board_login
import board_parts
import board_platform
import board_stats
import board_trust
import board_unable
import board_watch
from acp_client import AgentError, AgentGone, STOP_SECONDS
from board_cards import Refused, label_of, whole

STATE_FILE = "drive.json"
SETTLE_SECONDS = 3
IDLE_SECONDS = 600            # the agent's process closes after this long without work
BUSY_RETRY_SECONDS = 15
BUSY_GIVE_UP_SECONDS = 1800
TURNS_AN_HOUR = 20            # meta/settings turnsPerHour gives another number
START_SECONDS = 60            # for the agent to start, and to open a conversation
SILENT_SECONDS = 1800         # a turn with no word from the agent and no ask open for this long has hung
AGENT_LOOK_SECONDS = 120
ROOM_SECONDS = 0.5            # how often a turn that waits for the person looks whether they want something else first
TICK_SECONDS = 0.25           # how often a turn looks at what the agent sent and what the person answered
IMAGES_MAX = 10 * 1024 * 1024  # bytes of images sent with a prompt; the rest go as paths, which the hook always gives
PROTOCOL = 1
SIGNED_OUT = board_unable.SIGNED_OUT   # the protocol's error codes
NO_SESSION = -32002
IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
WORK = ("agent_message_chunk", "agent_thought_chunk", "tool_call", "plan")   # the updates that mean the turn runs
PROMPT = "The person wrote to you on the board. What they wrote is in your context, from river-board."
PROMPT_AGAIN = "Your last turn was cut off. What the person wrote on the board is in your context again, from river-board: go on where you stopped."
STOPPED_WAITING = " stopped waiting"
RETRY, LEAVE = board_unable.RETRY, board_unable.LEAVE
OFF_VARIABLE = "RIVER_BOARD_RUN_AGENTS"   # "off": no agent is started. For the tests, whose boards must not run the person's own Bob


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def switched_off():
    return os.environ.get(OFF_VARIABLE) == "off"


def one_line(text, longest):
    text = " ".join(str(text or "").split())
    return text if len(text) <= longest else text[:longest - 1] + "…"


def version_tuple(text):
    found = re.match(r"(\d+)\.(\d+)", str(text or ""))
    return (int(found.group(1)), int(found.group(2))) if found else None


# What the agent asks, as an item's fields and the way back.

class Ask:
    """A request of the agent as the item on the card, and the way back. `answer(choice, words)` gives the agent's answer, or
    None when it is none the agent takes. `runs` are the options that let it run something."""

    def __init__(self, item, answer, cancelled, runs=()):
        self.item, self.answer, self.cancelled, self.runs = item, answer, cancelled, runs
        self.request, self.call = None, {}


def command_key(wanted):
    """The argument of a tool call that holds the command, as this agent names it, or None."""
    return next((key for key in ("command", "CommandLine") if isinstance(wanted, dict) and wanted.get(key)), None)


def command_of(call):
    """The command a tool call runs, or ""."""
    wanted = call.get("rawInput")
    key = command_key(wanted)
    return str(wanted[key]) if key else ""


def request_blocks(call):
    """All that a permission request would run or change, whole: the command or the paths, and below it every other
    argument."""
    wanted = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {}
    paths = [str(place["path"]) for place in call.get("locations") or [] if isinstance(place, dict) and place.get("path")]
    others = {key: value for key, value in wanted.items() if key != command_key(wanted)}
    if not wanted:
        others = [part for part in call.get("content") or [] if isinstance(part, dict) and part.get("type") == "diff"]
    first = command_of(call) or "\n".join(paths)
    blocks = [{"t": "code", "v": first}] if first else []
    if not wanted:
        blocks += [{"t": "code", "v": part["content"]["text"], "label": "What it would do"} for part in call.get("content") or []
                   if isinstance(part, dict) and isinstance(part.get("content"), dict) and part["content"].get("text")]
    if others:
        blocks.append({"t": "code", "v": json.dumps(others, indent=2, ensure_ascii=False), "label": "Its other arguments"})
    return blocks or [{"t": "p", "v": "It does not say what it would run."}]


def permission_ask(params, call, adapter, alone=False, teammates=False):
    """The ask for a permission request about the tool call `call`, in a turn that runs without asking when `alone`.
    On a card with a teammate's text (`teammates`) it gives no advice to allow the command for good."""
    options, runs, name, always = {}, set(), adapter.SHORT_NAME, ""
    for option in params.get("options") or []:
        shown = str(option.get("name"))
        while shown in options:
            shown += " (another)"  # a button names one option
        options[shown] = option.get("optionId")
        if not str(option.get("kind")).startswith("reject"):
            runs.add(shown)
        if option.get("kind") == "allow_always":
            always = shown + " here, or "
    said = [{"t": "p", "v": name + " says: " + one_line(params["reason"], 600)}] if isinstance(params.get("reason"), str) else []
    blocks = request_blocks(call) + said + [{"t": "p", "v": adapter.DRIVE_WHY_ALONE if alone else adapter.DRIVE_WHY}]
    if adapter.DRIVE_ALLOW and not alone and not teammates and command_of(call):
        blocks.append({"t": "p", "v": adapter.DRIVE_ALLOW.format(here=always)})
    blocks.append({"t": "p", "v": "To say more to " + name + ", write a note on the card."})
    item = {"kind": "decision", "title": name + " asks: " + one_line(call.get("title") or "may it go on?", 120), "blocks": blocks, "options": list(options)}

    def answer(choice, words):
        return {"outcome": {"outcome": "selected", "optionId": options[choice]}} if choice in options and not words else None
    return Ask(item, answer, {"outcome": {"outcome": "cancelled"}}, runs)


def choices_of(field):
    """{shown: value} of a form field that offers a choice, or {} for one that does not."""
    listed = field.get("items") if field.get("type") == "array" and isinstance(field.get("items"), dict) else field
    entries = listed.get("oneOf") or listed.get("anyOf")
    if isinstance(entries, list):
        return {str(entry.get("title") or entry.get("const")): entry.get("const") for entry in entries if isinstance(entry, dict)}
    return {str(value): value for value in listed.get("enum") or []}


def form_ask(params, name):
    """The ask for a form: at most one field with a choice, shown as options, and one of text, the reply box. None for any
    other form."""
    schema = params.get("requestedSchema") if isinstance(params.get("requestedSchema"), dict) else {}
    fields = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    pick, text, many, options = None, None, False, {}
    for key, field in fields.items():
        offered = choices_of(field) if isinstance(field, dict) else {}
        if offered and pick is None:
            pick, options, many = key, offered, field.get("type") == "array"
        elif isinstance(field, dict) and field.get("type") == "string" and not offered and text is None:
            text = key
        else:
            return None
    if params.get("mode", "form") != "form" or not (pick or text):
        return None
    message = str(params.get("message") or "a question")
    blocks = [{"t": "p", "v": message}] if len(message) > 120 else []
    if many and text:
        blocks.append({"t": "p", "v": "More than one can fit: choose one and write the others in the box."})
    item = {"kind": "question", "title": name + " asks: " + one_line(message, 120), "blocks": blocks, "options": list(options)}

    def answer(choice, words):
        content = {}
        if choice in options:
            content[pick] = [options[choice]] if many else options[choice]
        if text and words:
            content[text] = choice + ": " + words if pick in content and not many else words  # an agent may read the text alone
        elif words:
            return None  # the form has no place for them
        needed = [key for key in schema.get("required") or [] if key not in content]
        return {"action": "accept", "content": content} if content and not needed else None
    return Ask(item, answer, {"action": "cancel"})


class Turn:
    """One turn: the cards and items of the replies it was given, and what the agent said so far."""

    def __init__(self, sid, waiting):
        self.sid = sid
        self.waiting = waiting       # the (card, item) pairs that started it, oldest first
        self.card = waiting[0][0]["id"]   # the asks of the turn go on the card whose reply started it
        self.start = now_iso()
        self.begun = False           # the agent works: the replies are marked seen
        self.replies = []            # (card id, item id) the prompt hook handed over
        self.asks = {}               # item id -> Ask
        self.tools = {}              # tool call id -> what the agent said of it so far
        self.started = {}            # tool call id -> title, of the tools that ran or may have run
        self.refused = set()         # tool call ids the person said no to
        self.asked = set()           # tool call ids the person was asked about
        self.allowed = set()         # and those the board allowed by itself (board_allow.py)
        self.whole = False           # it came to its end by itself
        self.counted = set()         # the tool calls counted for the usage statistics
        self.folder = ""             # where the agent works
        self.over = False            # its line is on the card
        # Of a turn that goes on with a question set aside (board_aside.py):
        self.resumed = None          # (the ask's item id, what was kept of it, the item as answered)
        self.resumed_with = []       # the same of the other questions of its form
        self.given = []              # the person's answers, each for the same request once more
        self.told = []               # what else its prompt says
        self.told_done = []          # and the cards the person marked done (board_close.py)
        self.cost_before, self.ran_before = 0, []
        self.words = []              # the agent's message since its last tool call
        self.cost = None             # what the conversation cost so far
        self.tokens = 0              # what its prompts took, of an agent that counts tokens and no cost
        self.denied = ""             # what the person said no to last, until the agent was told in words
        self.question_line = ""      # the chat line of its last question that waits for nothing (put_questions)

    def ran(self):
        """What ran without a question to the person: each command, {"did": words} for what else the board allowed by itself, and each file
        the agent changed because its own settings allow it, once."""
        import board_allow
        found = []
        for call_id, call in self.tools.items():
            if not call.get("ran") or call_id in self.asked:
                continue
            if command_of(call):
                found.append(command_of(call))
            elif call_id in self.allowed:
                found.append({"did": board_allow.done(call, self.folder)})
            elif call.get("did"):  # an agent's client says it of a tool that is no command
                found.append({"did": call["did"]})
            elif board_allow.changed_a_file(call) and {"did": board_allow.done(call, self.folder)} not in found:
                found.append({"did": board_allow.done(call, self.folder)})
        return found

    def tool_open(self):
        return any(call.get("status") not in ("completed", "failed") for call in self.tools.values())


class Session:
    """The turns of one session name, on a thread of its own that ends after IDLE_SECONDS without work."""

    def __init__(self, driver, name, adapter):
        self.driver, self.store = driver, driver.store
        self.name, self.adapter = name, adapter
        self.changed = threading.Event()
        self.client = None
        self.sid = None
        self.tries_anyway = False    # the person just chose Try again on the ask to sign in: this start goes without the question
        self.alone = False           # whether that process runs without asking
        self.spent = None            # what the conversation had cost at the end of its last turn here
        self.ended = ""              # when this process's last turn ended
        self.busy_since, self.busy_at = None, ""   # as the clock of this process counts, and for the page
        self.is_new = False          # the conversation has no turn yet
        self.version = None          # the one the agent said when it started
        self.environment = None      # of the agent's process, for the hooks the board runs itself (board_handover.py)
        self.turning = False         # from a turn's start to its end
        self.now = None              # the Turn whose prompt runs
        self.retry_at = 0            # not before this moment, while the agent is busy elsewhere
        self.view = {"state": "waiting", "line": "", "cards": []}

    # The thread.

    def run(self):
        while True:
            self.changed.clear()
            try:
                pause = self.step()
            except Exception as error:
                print("The board's turn of " + self.name + " failed: " + repr(error), file=sys.stderr, flush=True)
                self.disconnect()
                pause = BUSY_RETRY_SECONDS
            if not self.changed.wait(pause or IDLE_SECONDS) and pause is None:
                self.disconnect()
                if self.driver.retire(self):
                    return

    def step(self):
        """Runs a turn when one is wanted. Gives the seconds until it wants to look again by itself, or None when only a
        change on the board gives it work."""
        import board_aside
        self.tries_anyway = False  # it counts for the turn that follows the answer at once
        self.close_leftovers()
        board_aside.settle(self)
        held = self.held()
        if held:
            if not self.hold_ends(held, board_aside.answered(self) + self.waiting()):
                return self.seconds_to_room() if held["data"]["drive"]["hold"] == "limit" else None
            board_aside.settle(self)  # "Leave it" on a hold about an answer
        if not self.wanted() or not self.may_run():
            self.busy_since, self.retry_at = None, 0
            self.show("waiting")
            if not self.may_run():
                self.disconnect()
            return None
        if time.monotonic() < self.retry_at:
            return self.retry_at - time.monotonic()
        if not board_aside.answered(self):
            time.sleep(SETTLE_SECONDS)
            board_aside.settle(self)
        waiting = self.wanted()
        if not waiting or not self.may_run():
            return TICK_SECONDS
        waiting, alone = self.driver.share(self.adapter, waiting)
        slot = self.driver.take_slot()
        if slot is None:
            self.hold(waiting, "limit")
            return self.seconds_to_room()
        return self.turn(waiting, slot, alone)

    def wanted(self):
        """What the next turn is for: the answer to a question set aside, else all that waits. An answer from before
        the board ran the agent (Driver.since_of) goes along with a later note."""
        import board_aside
        waiting = self.waiting()
        return board_aside.answered(self) or (waiting and board_aside.answered(self, old=True)) or waiting

    def waiting(self):
        """The person's replies and notes on this session's cards that no one has read, as (card, item), oldest first."""
        import board  # board.py imports the server, which imports this file
        with self.store.lock:
            docs = {name: [dict(doc["data"], id=doc["id"]) for doc in self.store.docs[name].values()] for name in ("streams", "items")}
            home = self.store.home_session()
        return [(card, item) for card, item in board.waiting_replies(docs, self.name, home) if self.driver.starts_a_turn(item, self.adapter)]

    def may_run(self):
        """The board can run the agent, and the session is still this agent's."""
        return self.driver.can_run(self.adapter) and self.driver.adapter_of(self.name) is self.adapter

    def show(self, state, line="", cards=(), **more):
        """What the page shows of this session: its state and a line for these cards. Of a busy one also `since` when, and what to `do`."""
        view = dict(more, state=state, line=line, cards=sorted(set(cards)))
        if view != self.view:
            self.view = view
            self.store.announce_listening()

    def close_leftovers(self):
        """Asks of a turn that is no longer there: a restored snapshot can hold one."""
        for doc in self.store.listing("items"):
            if is_drive_item(doc, self.name) and not doc["data"]["drive"].get("hold") and doc["id"] not in self.driver.kept["aside"] and doc["data"].get("status") in ("open", "answered"):
                self.close_unanswered(doc["id"])

    def close_unanswered(self, item_id):
        """The agent no longer waits for this ask. An answer it did not get any more says so."""
        doc = self.store.get("items", item_id)
        answered = doc is not None and doc["data"].get("status") == "answered"
        self.close_ask(item_id, self.adapter.SHORT_NAME + STOPPED_WAITING + "." + (" Your answer did not reach it." if answered else ""))

    # Holds: the asks that stop the session until the person answers.

    def held(self):
        with self.store.lock:
            return next((doc for doc in self.store.listing("items") if is_drive_item(doc, self.name) and doc["data"]["drive"].get("hold")
                         and doc["data"].get("status") in ("open", "answered")), None)

    def hold(self, waiting, why, reason=""):
        import board_close
        waiting = board_close.not_closed(self.store, waiting)
        if not waiting:
            return
        name, adapter = self.adapter.SHORT_NAME, self.adapter
        command = lambda text: {"t": "code", "v": text}
        said = lambda text: {"t": "p", "v": text}
        if why == "signin":
            self.driver.sign_ins.forget(adapter.NAME)
            board_login.needed(adapter)
        if why in board_unable.WHYS:
            item = board_unable.item(adapter, why, reason)
        elif why == "hooks":
            item = {"kind": "action", "title": "Install river-board's hooks for " + name, "blocks": [
                said(name + (" has no river-board hooks in this project" if reason else " ran without river-board's hooks") + ", so it did not get what you wrote. Run this, then choose " + RETRY + "."),
                command(init_command(adapter, reason or self.driver.conversation(self.name)[1])), said(adapter.HOOKS_TRUST_HINT)]}
        elif why == "folder":
            item = {"kind": "decision", "title": "May " + name + " work in this folder?", "options": ["Yes, trust this folder", LEAVE], "blocks": [
                command(reason), said(adapter.folder_question(Path(reason)))]}
        elif why == "wide":
            item = {"kind": "action", "title": name + " cannot work in this folder", "blocks": [command(reason), said(adapter.FOLDER_TOO_WIDE)]}
        elif why == "limit":
            limit = self.driver.turns_an_hour()
            room = datetime.now(timezone.utc) + timedelta(seconds=self.seconds_to_room())
            item = {"kind": "decision", "title": name + " ran " + str(limit) + " turns in the last hour", "options": ["Run " + str(limit) + " more"], "blocks": [
                said("Each turn " + adapter.DRIVE_SPENDS + ", so the board stops here. Left alone, it goes on at " + room.strftime("%H:%M") + " UTC.")]}
        elif why == "busy":
            title, words = adapter.DRIVE_BUSY_HOLD
            item = {"kind": "decision", "title": title, "options": [RETRY, LEAVE], "blocks": [said(words.format(minutes=BUSY_GIVE_UP_SECONDS // 60))]}
        else:
            item = {"kind": "decision", "title": name + " could not finish", "options": [RETRY, LEAVE], "blocks": [said(one_line(board_unable.words_of(adapter, reason), 600))]}
        item.setdefault("options", [RETRY])
        self.busy_since = None
        self.show("held")
        self.put_ask(waiting[0][0]["id"], item, dict({"hold": why, "about": [board_hooks.reply_key(reply) for _, reply in waiting]}, **({"folder": reason} if why == "folder" else {})))

    def hold_ends(self, held, waiting):
        """Closes the hold when the person chose one of its options, or when nothing needs it any more. False while it stands.
        It goes on for its first option only, and words beside that go to the agent as a note. "Leave it" closes the
        replies the hold was about, not those written since. Anything else opens it again."""
        data, why = held["data"], held["data"]["drive"]["hold"]
        if data.get("status") == "answered":
            choice, words = data.get("choice"), (data.get("reply") or "").strip()
            if choice == data["options"][0]:
                if why == "limit":
                    self.driver.forget_turns()
                if why == "signin":
                    self.tries_anyway = "phoneAns" not in data  # at the phone nobody would see a login page
                if why == "folder" and data["drive"].get("folder") == str(self.adapter.trust_target(self.driver.conversation(self.name)[1])):
                    self.driver.let_work_in(self.adapter, data["drive"]["folder"])
                if words:
                    self.store.write([{"op": "add", "collection": "items", "data": {
                        "stream": data["stream"], "kind": "question", "askedBy": "you", "title": words[:90], "reply": words, "status": "answered",
                        "order": int(time.time() * 1000), "repliedAt": now_iso()}}])
            elif choice == LEAVE and not words:
                about = data["drive"].get("about") or []
                self.store.write([{"op": "update", "collection": "items", "doc_id": item["id"], "data": {"status": "closed", "seenAt": now_iso()}}
                                  for _, item in waiting if board_hooks.reply_key(item) in about])
            else:
                self.open_again(held["id"], data)
                return False
            self.close_ask(held["id"])
        elif not self.may_run():
            self.close_ask(held["id"], "The board no longer runs " + self.adapter.SHORT_NAME + ".")
        elif not waiting:
            self.close_ask(held["id"], "Nothing waits for " + self.adapter.SHORT_NAME + " any more.")
        elif why == "limit" and len(self.driver.recent_turns()) < self.driver.turns_an_hour():
            self.close_ask(held["id"], "It went on by itself.")
        else:
            return False
        return True

    def seconds_to_room(self):
        """Until the oldest turn that counts is an hour old."""
        turns = self.driver.recent_turns()
        first = turns[-self.driver.turns_an_hour()] if len(turns) >= self.driver.turns_an_hour() else None
        return max(1, 3600 - (datetime.now(timezone.utc) - board_doctor.parse_time(first)).total_seconds()) if first else 1

    # Items the board writes for the agent.

    def put_ask(self, card_id, item, drive):
        """Opens the item on the card, with its line in the chat, and sets the card to the person's move. The item keeps
        the state the card had, for close_ask."""
        now = now_iso()
        with self.store.lock:
            card = self.store.get("streams", card_id)
            if card is None:
                return None
            others = self.open_asks(card_id)
            state = others[0]["data"]["drive"].get("state") if others else card["data"].get("state")
            item_id = self.store.new_id("items")
            data = dict(item, stream=card_id, askedBy="claude", status="open", at=now, order=int(time.time() * 1000),
                        drive=dict(drive, session=self.name, state=state))
            writes = [{"op": "set", "collection": "items", "doc_id": item_id, "data": data},
                      {"op": "add", "collection": "talk", "data": {"stream": card_id, "item": item_id, "who": "claude", "kind": "ask", "text": item["title"], "at": now}},
                      {"op": "update", "collection": "streams", "doc_id": card_id, "data": dict(touched(now), **({} if recurs(card) else {"state": "you"}))}]
            self.store.write(writes)
        return item_id

    def close_ask(self, item_id, answer=""):
        """Closes the item, and gives its card back the state it had once no other ask of the agent is open on it."""
        with self.store.lock:
            doc = self.store.get("items", item_id)
            if doc is None:
                return
            fields = {"status": "closed", "seenAt": now_iso()}
            self.store.write([{"op": "update", "collection": "items", "doc_id": item_id, "data": dict(fields, answer=answer) if answer else fields}])
            card_id = doc["data"]["stream"]
            card = self.store.get("streams", card_id)
            if card and card["data"].get("state") == "you" and not self.open_asks(card_id):
                self.set_state(card_id, doc["data"]["drive"].get("state") or "idle")

    def open_again(self, item_id, data):
        """The person's answer is none of the options alone, so nothing happens on it. Their words stay to be read."""
        words, name = (data.get("reply") or "").strip(), self.adapter.SHORT_NAME
        why = ("You wrote:\n\n" + words + "\n\n" if words else "") + "Nothing was run on that. "
        why += "Answer in the box, or choose one." if data.get("kind") == "question" else "Choose one of the buttons and nothing else. Words for " + name + " go in a note on the card."
        self.store.write([{"op": "update", "collection": "items", "doc_id": item_id, "data": {"status": "open", "choice": "", "reply": "", "answer": why}}])

    def open_asks(self, card_id):
        return [doc for doc in self.store.listing("items") if is_drive_item(doc, self.name) and doc["data"].get("stream") == card_id and doc["data"].get("status") == "open"]

    def set_state(self, card_id, state):
        """A recurring card keeps its own state. A card whose parking time came meanwhile goes back to it and falls due, unless that time was handled."""
        card = self.store.get("streams", card_id)
        if card is None or recurs(card) or card["data"].get("state") == state:
            return
        change = {"op": "update", "collection": "streams", "doc_id": card_id}
        try:
            self.store.write([dict(change, data={"state": state})])
        except Refused:
            self.store.write([dict(change, data={"state": "idle"})])

    # The agent's process and conversation.

    def connect(self, alone=False):
        """Has the agent running with the session's conversation open: the one that is open already, unless the person
        used it elsewhere since, or the newest of the record, or a new one. Whether it asks is set at the start of the process, so
        a change of `alone` starts another one on the same conversation."""
        sid, folder, prompted = self.driver.conversation(self.name)
        if self.client and not self.client.gone and sid == self.sid and alone == self.alone and prompted <= self.ended:
            return
        self.disconnect()
        self.alone, self.is_new, self.version = alone, False, None
        executable = self.adapter.cli_executable()
        if not executable:
            raise Hold("missing")
        self.check_place(sid, folder)
        if not self.tries_anyway and board_login.signed_out(self.adapter):
            raise Hold("signin")
        if self.store.usage and self.adapter.NAME in self.store.usage.signed_out:
            self.store.usage.ask_soon(self.adapter)  # signed in meanwhile, in a terminal of their own
        environment = {name: value for name, value in os.environ.items() if name not in (self.adapter.SESSION_VARIABLE, board_hooks.NO_TURNS_VARIABLE)
                       and not name.startswith(self.adapter.DRIVE_HIDES)}
        environment.update({agent.VARIABLE: self.adapter.NAME, "RIVER_BOARD_SESSION": self.name, board_hooks.DRIVEN_VARIABLE: str(self.driver.project)})
        environment.pop(board_hooks.ALONE_VARIABLE, None)
        if alone:
            environment[board_hooks.ALONE_VARIABLE] = "1"
        self.environment = dict(environment)
        if getattr(self.adapter, "DRIVE_HANDS_OVER", False):
            environment[board_hooks.NO_TURNS_VARIABLE] = "1"  # the board hands the replies over: the agent's own hooks do nothing
        self.client = board_watch.watched(self, [executable] + self.adapter.DRIVE_COMMAND + (self.adapter.DRIVE_ALONE if alone else []), folder, environment)
        started = self.client.call("initialize", {"protocolVersion": PROTOCOL, "clientInfo": {"name": "river-board", "version": "1"},
                                                  "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False, "elicitation": {"form": {}}}}, START_SECONDS)
        version = self.version = (started.get("agentInfo") or {}).get("version")
        if (version_tuple(version) or (0, 0)) < self.adapter.DRIVE_MIN_VERSION:
            raise Hold("update", str(version or "older"))
        self.spent, place = None, dict({"cwd": folder, "mcpServers": []}, **self.place_in(folder))
        if sid:
            try:
                # Not session/resume, which says nothing of what the conversation cost so far.
                self.client.call("session/load", dict(place, sessionId=sid), START_SECONDS)
                self.spent = next((cost for cost in map(cost_in, reversed(self.client.take())) if cost is not None), None)
                if self.store.usage:
                    self.store.usage.conversation_loaded(self.adapter, sid, self.spent, prompted)
            except AgentError as error:
                if error.code != NO_SESSION:
                    raise
                sid = None
        if not sid:
            sid = self.client.call("session/new", place, START_SECONDS).get("sessionId")
            self.spent, self.is_new = 0, True
        if self.adapter.DRIVE_MODE:
            self.client.call("session/set_mode", {"sessionId": sid, "modeId": self.adapter.DRIVE_MODE}, START_SECONDS)
        self.sid = sid

    def place_in(self, folder):
        """What a conversation in this folder is opened with, of an agent that would take a folder for trusted by itself. In one it does not
        know, the person is asked first, once."""
        if not hasattr(self.adapter, "folder_place"):
            return {}
        target = self.adapter.trust_target(folder)
        place = self.adapter.folder_place(self.client, folder, self.driver.may_work_in(self.adapter, target))
        if place is None:
            raise Hold("wide" if self.adapter.holds_the_home_folder(target) else "folder", str(target))
        return place

    def open_elsewhere(self, sid):
        """Whether a program other than ours has the conversation open, with an agent that does not refuse that."""
        if not sid or not hasattr(self.adapter, "conversation_file"):
            return False
        return bool(board_platform.others_with_open(self.adapter.conversation_file(sid), self.client.process.pid if self.client else None))

    def check_place(self, sid, folder):
        """Before an agent starts that needs it: no other program may have the conversation open, and its hooks have to be in the
        folder, where they are in the project."""
        if self.open_elsewhere(sid):
            raise OpenElsewhere()
        if hasattr(self.adapter, "hooks_missing") and self.adapter.hooks_missing(folder):
            raise Hold("hooks", folder)

    def disconnect(self):
        client, self.client, self.sid = self.client, None, None
        if client:
            client.stop()

    # A turn.

    def turn(self, waiting, slot, alone=False):
        """Runs one turn for the waiting replies. Gives the seconds to wait after it, as step does. The slot of the hourly
        limit goes back when the agent did not begin."""
        turn, self.turning = None, True
        try:
            self.connect(alone)
            turn = Turn(self.sid, waiting)
            turn.folder = self.driver.conversation(self.name)[1]
            self.follow(turn)
            if self.tries_anyway and turn.whole:
                board_login.learn(self.adapter)
            return 1
        except OpenElsewhere:
            return self.busy(waiting)
        except Hold as hold:
            self.disconnect()
            self.hold(waiting, hold.why, hold.reason)
        except AgentError as error:
            self.disconnect()
            if self.adapter.DRIVE_BUSY.search(error.text):
                return self.busy(waiting)
            if turn and turn.begun:
                self.driver.cut_off(self)
            self.hold(waiting, board_unable.why(self.adapter, error) or "failed", error.text)
        except Exception as error:  # the agent is gone, or the board itself failed in the turn, such as on a card deleted meanwhile
            if not isinstance(error, AgentGone):
                print("The board's turn of " + self.name + " failed: " + repr(error), file=sys.stderr, flush=True)
            self.disconnect()
            if turn is None:
                doubt = self.adapter.version_doubt() if not self.version and hasattr(self.adapter, "version_doubt") else ""   # one that started has said its version
                self.hold(waiting, "failed", (self.adapter.SHORT_NAME + " did not start: " + str(error) + ". " + doubt).rstrip())
            elif self.driver.cut_off(self, waiting) and not turn.started:
                return 1
            elif turn.started:
                self.hold(waiting, "failed", stopped_after(self.adapter.SHORT_NAME, first_of(turn.started)))
            else:
                self.hold(waiting, "failed", self.adapter.SHORT_NAME + " stopped twice before it finished: " + str(error) + ".")
        finally:
            if self.adapter.DRIVE_ENDS_WITH_TURN:
                self.disconnect()
            self.turning, self.now = False, None
            if turn and turn.begun and not turn.over and self.store.usage:
                self.store.usage.turn_cut(self.adapter, turn.sid, turn.cost)
            if not (turn and turn.begun):
                self.driver.release_slot(slot)
            if turn:
                import board_allow
                board_allow.turn_is_over(self, turn, turn.whole)
            if turn and turn.begun:
                self.store.tally("rb.model.driven_turns", event=board_stats.turn_event(turn.over, turn.whole), agent=board_stats.agent_name(self.adapter.NAME))
            if turn and turn.ran() and not turn.over and self.store.get("streams", turn.card):
                self.say(turn.card, self.adapter.SHORT_NAME + " stopped before it answered.", **board_alone.ran(turn.ran()))
        return None

    def busy(self, waiting):
        if self.busy_since is None:
            self.busy_since, self.busy_at = time.monotonic(), now_iso()
        if time.monotonic() - self.busy_since >= BUSY_GIVE_UP_SECONDS:
            self.hold(waiting, "busy")
            return None
        self.show("busy", self.adapter.DRIVE_BUSY_LINE, [card["id"] for card, _ in waiting], since=self.busy_at, do=self.adapter.DRIVE_BUSY_DO)
        self.retry_at = time.monotonic() + BUSY_RETRY_SECONDS
        return BUSY_RETRY_SECONDS

    def follow(self, turn):
        """Sends the prompt and serves the agent until its turn ends."""
        import board_aside
        import board_close
        if not board_aside.pick(self, turn) or not board_close.still_wanted(self, turn):
            return
        words = "" if turn.resumed else PROMPT_AGAIN if self.driver.is_again(turn.waiting) else PROMPT
        about = board_parts.rule(list(self.labels([turn.card] + [card["id"] for card, _ in turn.waiting]).values()))
        prompt = [{"type": "text", "text": " ".join(part for part in (words, board_aside.prompt(self, turn), about) if part)}] + self.images(turn.waiting)
        prompt += board_handover.blocks(self, turn, prompt[0]["text"])
        self.now, heard = turn, time.monotonic()
        call = self.client.begin("session/prompt", {"sessionId": turn.sid, "prompt": prompt})
        looked = heard
        while True:
            over = call.wait(TICK_SECONDS)
            if not over and board_close.is_closed(self, turn):
                board_close.end_turn(self, turn, call)
                return
            for message in self.client.take():
                heard = time.monotonic()
                self.hear(turn, message)
            if not over and self.stops_at_ask(turn, call):
                return
            self.pass_answers(turn)
            if over:
                call = self.told_no(turn, call)
                if call is None:
                    return
                if call.over.is_set():
                    break
                continue
            if turn.asks and time.monotonic() - looked >= ROOM_SECONDS:
                looked = time.monotonic()
                if board_aside.make_room(self, turn, call):
                    return
            if turn.asks or turn.tool_open():
                heard = time.monotonic()  # it waits for the person, or for something it runs, for as long as that takes
            if time.monotonic() - heard > SILENT_SECONDS:
                raise AgentGone("no word for " + str(SILENT_SECONDS // 60) + " minutes")
        reason = call.value().get("stopReason")
        self.begin(turn)
        self.end(turn, reason)

    def labels(self, card_ids):
        """{card id: its number, such as W3, or its title when it has none}, of the cards that are there, each once."""
        cards = {card_id: self.store.get("streams", card_id) for card_id in dict.fromkeys(card_ids)}
        return {card_id: label_of(doc["data"]) or one_line(doc["data"].get("title") or card_id, 60) for card_id, doc in cards.items() if doc}

    def stops_at_ask(self, turn, call):
        """Before an answer goes to the agent: ends the turn that waits for one when another program has the conversation open now and
        would lose a turn, or lose us ours. True when it did. Not while a tool runs beside the ask: an answer the person gave then
        reaches the agent, or it would wait for as long as the tool runs."""
        import board_aside
        if not turn.asks or board_aside.works(turn):
            return False
        answers = [item_id for item_id in turn.asks if (self.store.get("items", item_id) or {"data": {}})["data"].get("status") == "answered"]
        if not (answers and self.open_elsewhere(turn.sid)):
            return False
        board_aside.set_aside(self, turn, call)
        return True

    def told_no(self, turn, call):
        """A prompt is over. With an agent whose turn ends without a word when the person says no, gives the call of one more prompt
        that says so, else the call that is over. The prompt hook hands over nothing at it: what the person wrote meanwhile gets a
        turn of its own (board_hooks.SAID_NO). None when the turn was ended: its card was marked done, or it goes on once no other
        program has the conversation."""
        import board_aside
        import board_close
        result = call.result if isinstance(call.result, dict) else {}
        silent = self.adapter.DRIVE_DENIED and turn.denied and result.get("stopReason") == "end_turn" and not "".join(turn.words).strip()
        if silent and board_close.is_closed(self, turn):
            board_close.end_turn(self, turn, call)  # it answered nothing yet: what it took from other cards waits again
            return None
        turn.tokens += tokens_in(result)
        if not silent:
            return call
        # Nothing of the prompt that is over waits any more: neither its other asks nor a tool it left open.
        for item_id in list(turn.asks):
            self.close_unanswered(item_id)
        turn.asks.clear()
        for tool in turn.tools.values():
            tool["status"] = tool["status"] if tool.get("status") in ("completed", "failed") else "failed"
        text = board_hooks.SAID_NO + self.adapter.DRIVE_DENIED.format(what=turn.denied)
        turn.denied = ""
        if self.open_elsewhere(turn.sid):
            board_aside.go_on_later(self, turn, text)
            return None
        return self.client.begin("session/prompt", {"sessionId": turn.sid, "prompt": [{"type": "text", "text": text}]})

    def images(self, waiting):
        import board
        blocks, room = [], IMAGES_MAX
        for _, item in waiting:
            for file in board.reply_files(item, self.driver.board_dir / "attachments"):
                path = Path(file["path"])
                if file["type"] in IMAGE_TYPES and path.is_file() and path.stat().st_size <= room:
                    room -= path.stat().st_size
                    blocks.append({"type": "image", "mimeType": file["type"], "data": base64.b64encode(path.read_bytes()).decode("ascii")})
        return blocks

    def hear(self, turn, message):
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if "id" in message:
            self.begin(turn)
            self.ask(turn, message, params)
            return
        update = params.get("update") if message["method"] == "session/update" and isinstance(params.get("update"), dict) else {}
        kind = update.get("sessionUpdate")
        if kind in WORK:
            self.begin(turn)
        if kind in ("tool_call", "tool_call_update"):
            self.hear_tool(turn, update)
        if kind == "tool_call":
            turn.words = []
        elif kind == "agent_message_chunk" and isinstance(update.get("content"), dict):
            turn.words.append(str(update["content"].get("text") or ""))
        elif kind == "questions":
            self.put_questions(turn, update["questions"])
        cost = cost_in(message)
        turn.cost = turn.cost if cost is None else cost

    def hear_tool(self, turn, update):
        call = turn.tools.setdefault(str(update.get("toolCallId")), {})
        call.update({key: value for key, value in update.items() if value is not None})
        call["ran"] = call.get("ran") or call.get("status") in ("in_progress", "completed")  # one that only failed was refused
        if call.get("status") in ("in_progress", "completed", "failed"):
            self.tool_started(turn, call)

    def tool_started(self, turn, call):
        """Something ran or may have run, which a restarted server must know too."""
        call_id = str(call.get("toolCallId"))
        if call_id not in turn.started and call_id not in turn.refused:
            turn.started[call_id] = one_line(call.get("title") or "a tool", 120)
            if call_id not in turn.counted:  # one that asked for permission first is dropped from `started` and comes again
                turn.counted.add(call_id)
                self.store.tally("rb.model.driven_tool_calls", agent=board_stats.agent_name(self.adapter.NAME))
            self.driver.note_tool(self.name, first_of(turn.started))

    def put_questions(self, turn, questions):
        """Questions for which the agent does not wait: open questions on the card, as it would write them there itself. The answer is a
        reply like any other and starts the next turn."""
        self.begin(turn)
        for question in questions:
            now, item_id, turn.question_line = now_iso(), self.store.new_id("items"), self.store.new_id("talk")
            title = one_line(question["title"], 120)
            item = {"stream": turn.card, "kind": "question", "askedBy": "claude", "status": "open", "at": now, "order": int(time.time() * 1000), "title": title,
                    "options": question["options"], "blocks": [{"t": "p", "v": question["title"]}] if title != question["title"] else []}
            self.store.write([{"op": "set", "collection": "items", "doc_id": item_id, "data": item},
                              {"op": "set", "collection": "talk", "doc_id": turn.question_line, "data": {"stream": turn.card, "item": item_id, "who": "claude", "kind": "ask", "text": title, "at": now}},
                              {"op": "update", "collection": "streams", "doc_id": turn.card, "data": touched(now)}])

    def not_started(self, turn, call_id):
        """An agent can tell of a tool as running just before it asks for it. While it asks, that tool did not run, so a stop now
        may start the turn again, unless another tool ran."""
        if turn.started.pop(str(call_id), None) is not None:
            self.driver.note_tool(self.name, first_of(turn.started))

    def begin(self, turn):
        """The agent works: what its prompt hook handed over is marked seen, and its cards run."""
        if turn.begun:
            return
        import board
        import board_aside
        turn.begun = True
        self.store.tally("rb.model.driven_turns", event="started", agent=board_stats.agent_name(self.adapter.NAME))
        self.store.tally_agent(self.adapter.NAME)
        self.busy_since = None
        if self.store.usage:
            self.store.usage.turn_began(self.adapter, turn.sid, self.spent)
        handed = set(board_hooks.read_handed(self.driver.board_dir).get(turn.sid) or [])
        wanted = {item["id"]: board_hooks.reply_key(item) for _, item in turn.waiting}
        with self.store.lock:
            given = [doc for doc in self.store.listing("items") if board_hooks.reply_key(dict(doc["data"], id=doc["id"])) in handed
                     and doc["data"].get("status") == "answered" and (doc["id"] in wanted or board.unseen(doc["data"]))]
            turn.replies = [(doc["data"]["stream"], doc["id"]) for doc in given]
            if not given and not handed & set(wanted.values()) and not turn.resumed:
                self.client.notify("session/cancel", {"sessionId": turn.sid})
                if self.alone and any(card["id"] in self.driver.teammates_texts() for card, _ in turn.waiting):
                    raise AgentGone("a teammate's text came on the card")  # just now, so its hook kept the replies back: run again, asking
                raise Hold("hooks")
            board_aside.take_up(self, turn, given)
            before = {card_id: (self.store.get("streams", card_id) or {"data": {}})["data"].get("state") or "idle" for card_id, _ in turn.replies}
            if turn.resumed:
                before[turn.card] = turn.resumed[1]["state"]
            self.driver.note_turn(self.name, {"sid": turn.sid, "start": turn.start, "replies": turn.replies, "before": before, "resumed": turn.card if turn.resumed else None})
            for asked_before in [turn.resumed] + turn.resumed_with if turn.resumed else []:
                self.close_ask(asked_before[0])
            self.store.write([{"op": "update", "collection": "items", "doc_id": doc["id"], "data": {"seenAt": now_iso()}} for doc in given])
            # A card the agent blocked and that could go on, before its first word: its question to the person stays.
            asked = {doc["data"]["stream"] for doc in self.store.listing("items") if doc["data"].get("goOn") and doc["data"].get("status") == "open" and str(doc["data"].get("at") or "") >= turn.start}
            if turn.resumed and before[turn.card] == "you":
                asked.add(turn.card)  # it waits for the person's Read, beside the question
            for card_id, state in before.items():
                if state in ("you", "idle") and card_id not in asked:
                    self.set_state(card_id, "running")
        self.show("running", self.adapter.SHORT_NAME + " is working on this", before)
        self.client.began(turn)

    def ask(self, turn, request, params):
        """Puts a request of the agent on the card, or answers it at once: when the board cannot show it, when the person answered it
        before, or when the turn runs without asking."""
        import board_allow
        import board_aside
        import board_close
        name = self.adapter.SHORT_NAME
        turn.words = []
        call, drive = {}, {}
        if request["method"] == "session/request_permission":
            given = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
            call = dict(turn.tools.get(str(given.get("toolCallId")), {}), **given)  # a request may name a call told of before
            turn.asked.add(str(given.get("toolCallId")))
            self.not_started(turn, given.get("toolCallId"))
            since, alone = board_allow.why_it_asks(self, turn)
            made = permission_ask(params, call, self.adapter, alone, bool(since))
            drive = {"permission": True, "since": since}  # for the page: why it asks here
        elif request["method"] == "elicitation/create" and "form" not in request and self.adapter.DRIVE_FORM_FIELDS and self.ask_each(turn, request):
            return
        elif request["method"] == "elicitation/create":
            made = form_ask(params, name)
            if made is None:
                self.client.answer(request, {"action": "decline"})
                self.say(turn.card, name + " asked with a form the board cannot show, and the board declined it: "
                         + one_line(params.get("message"), 300) + "\n\nTo answer such a form, run this conversation in a terminal.")
                return
        else:
            self.client.refuse(request)
            return
        made.request, made.call = request, call
        if board_aside.give(self, turn, request, made):
            return
        if request["method"] == "session/request_permission" and board_allow.allow(self, turn, request, params, call):
            return
        with self.store.lock:  # a card the person marked done a moment ago gets no question any more: the turn ends
            item_id = None if board_close.is_closed(self, turn) else self.put_ask(turn.card, made.item, drive)
        if item_id is None:
            self.pass_on(request, made.cancelled)  # the card is gone, or done
        else:
            turn.asks[item_id] = made

    def ask_each(self, turn, request):
        """Puts each question of a form on the card. False when the board cannot show one of them."""
        parts = board_forms.split(request)
        if not parts or any(form_ask(part["params"], "") is None for part in parts):
            return False
        for part in parts:
            self.ask(turn, dict(part, form=part.get("form")), part["params"])
        return True

    def pass_on(self, request, result):
        """Gives the agent the answer to its request. The answer to one question of a form waits for the others."""
        form = request.get("form")
        result = form.take(result) if form else result
        if result is not None:
            self.client.answer(request, result)

    def pass_answers(self, turn):
        """Gives the agent what the person answered on its asks."""
        import board_allow
        for item_id, ask in list(turn.asks.items()):
            doc = self.store.get("items", item_id)
            status = doc["data"].get("status") if doc else "closed"
            if status == "open":
                continue
            result = ask.answer(doc["data"].get("choice"), (doc["data"].get("reply") or "").strip()) if status == "answered" else ask.cancelled
            if result is None:
                self.open_again(item_id, doc["data"])
                continue
            del turn.asks[item_id]
            if status == "answered" and ask.request["method"] == "session/request_permission":
                self.store.tally("rb.ask.permission", answer="allowed" if doc["data"].get("choice") in ask.runs else "refused")
            if status == "answered" and doc["data"].get("choice") in ask.runs:
                self.tool_started(turn, ask.call)
                board_allow.note_yes(self, ask.call)
            elif status == "answered":
                self.note_answer(turn, ask.request, ask.call, doc["data"])
            self.pass_on(ask.request, result)
            if status == "answered":
                self.close_ask(item_id)

    def note_answer(self, turn, request, call, data):
        """Keeps what the agent may have to be told in words: a no, and the answers to a form that is not whole yet."""
        if request["method"] == "session/request_permission":
            import board_allow
            board_allow.note_no(self, call, turn)
            turn.denied = subject_of(call)
            turn.refused.add(str(call.get("toolCallId")))
            self.not_started(turn, call.get("toolCallId"))
        elif request.get("form"):
            answer = ": ".join(part for part in (data.get("choice"), (data.get("reply") or "").strip()) if part)
            request["form"].said.append([request["params"]["message"], answer])

    def end(self, turn, reason):
        """The turn is over: its asks and replies close, and each card gets its part of the agent's last message (board_parts), or
        the agent's own last line there the cost. A reply the person changed meanwhile stays, for the next turn."""
        import board
        name, now = self.adapter.SHORT_NAME, now_iso()
        for item_id in turn.asks:
            self.close_unanswered(item_id)
        text = "".join(turn.words).strip()
        labels = self.labels([turn.card] + [card_id for card_id, _ in turn.replies])
        texts = board_parts.parts(text, list(labels.values()))
        nothing = name + (" wrote nothing for this card in its answer." if text and len(labels) > 1 else " ended its turn without a message.")
        early = "" if reason == "end_turn" else name + " stopped early: " + str(reason) + "."
        cost = turn.cost - self.spent if turn.cost is not None and self.spent is not None else None
        self.driver.note_cost(self.adapter, turn.sid, cost)
        spent = {"cost": round(cost + turn.cost_before, 4)} if cost is not None else {"tokens": turn.tokens} if turn.tokens else {}
        extra = dict(spent, **board_alone.ran(turn.ran_before + turn.ran()))
        with self.store.lock:
            written = {}
            for doc in sorted(self.store.listing("talk"), key=lambda doc: str(doc["data"].get("sidAt") or "")):
                if doc["data"].get("sid") == turn.sid and str(doc["data"].get("sidAt") or "") >= turn.start:
                    written[doc["data"].get("stream")] = doc["id"]  # the last one of each card
            if turn.question_line and not text and not early:
                written.setdefault(turn.card, turn.question_line)  # its question is all it had to say
            given = [(item_id, (self.store.get("items", item_id) or {"data": {}})["data"]) for _, item_id in turn.replies]
            writes = [{"op": "update", "collection": "items", "doc_id": item_id, "data": {"status": "closed"}} for item_id, item in given
                      if item.get("status") == "answered" and not board.unseen(item)]
            for card_id in dict.fromkeys([turn.card] + [card_id for card_id, _ in turn.replies]):
                if self.store.get("streams", card_id) is None:
                    continue
                price = extra if card_id == turn.card else {}
                if card_id in written:
                    writes += [{"op": "update", "collection": "talk", "doc_id": written[card_id], "data": price}] if price else []
                    continue
                item_id = next((item for card, item in reversed(turn.replies) if card == card_id), "")
                line = {"stream": card_id, "item": item_id, "who": "claude", "kind": "answer", "text": board_hooks.cut("\n\n".join(part for part in (texts.get(labels.get(card_id)) or ("" if early else nothing), early) if part)), "at": now, "sid": turn.sid}
                writes += [{"op": "add", "collection": "talk", "data": dict(line, **price)}, {"op": "update", "collection": "streams", "doc_id": card_id, "data": touched(now)}]
            self.store.write(writes)
            turn.over = True
        turn.whole = reason == "end_turn"
        self.driver.end_turn(self.name)
        self.driver.allow_again(turn.waiting)
        self.spent, self.ended = turn.cost if turn.cost is not None else self.spent, board_doctor.stamp(datetime.now(timezone.utc))
        self.show("waiting")

    def say(self, card_id, text, **fields):
        now = now_iso()
        self.store.write([{"op": "add", "collection": "talk", "data": dict({"item": ""}, stream=card_id, who="claude", kind="update", text=text, at=now, **fields)},
                          {"op": "update", "collection": "streams", "doc_id": card_id, "data": touched(now)}])


class Hold(Exception):
    """The session cannot go on until the person does something."""

    def __init__(self, why, reason=""):
        super().__init__(why)
        self.why, self.reason = why, reason


class OpenElsewhere(Exception):
    """Another program has the agent's conversation open."""


def touched(at):
    return {"updatedAt": at, "updated": at[5:16].replace("T", " ")}


def recurs(card):
    return isinstance(card["data"].get("repeat"), dict)


def unseen(item):
    import board  # board.py imports the server, which imports this file
    return board.unseen(item)


def is_drive_item(doc, session=None):
    drive = doc["data"].get("drive")
    return isinstance(drive, dict) and (session is None or drive.get("session") == session)


def starts_a_turn(item):
    """The person's own replies, notes and moves of a card to the session: not what a teammate wrote (`by`). The team link
    also asks the person things itself, such as whether a blocked card goes on, and their answer to that is their own. An
    item a session answered, moved or made (`bySession`) starts none: each turn costs, so only the person starts one."""
    return not board_items.is_teammates(item) and item.get("bySession") is not True


def stopped_after(name, tool):
    return name + " stopped before it answered, after it had started: " + tool + ". That may have run, so the board does not start the turn again by itself."


# What the person says on an ask of an agent. Everything else that writes an item is kept away from these.

PHONE_FIELDS = {"choice", "reply", "repliedAt", "status", "phoneAns", "phoneAnsAfter", "phoneReplies"}


def check_writes(store, writes, phone=False, restore=False):
    """Refuses a write of the board's general address (/api/write) on an ask of an agent the board runs: a session, or the
    agent itself, could answer it. `phone` is the import from the phone page, which may answer one. The caller holds the
    store's lock until the writes are done."""
    for write in writes:
        if write.get("collection") != "items":
            continue
        held = store.get("items", str(write.get("doc_id", "")))
        data = write.get("data") if isinstance(write.get("data"), dict) else {}
        driven = held is not None and is_drive_item(held)
        if not driven and ("drive" not in data or restore):
            continue
        answers = driven and phone and write.get("op") == "update" and set(data) <= PHONE_FIELDS and data.get("status") == "answered"
        # That its push went to the phone says nothing for the person (board_agent_asks.py).
        pushed = driven and write.get("op") == "update" and set(data) == {"pushedAt"} and isinstance(data["pushedAt"], str)
        if not answers and not pushed:
            raise Refused(403, "items/" + str(write.get("doc_id")) + " is an ask of an agent the board runs: only the person answers it, on the page or the phone page")


def check_settings(store, writes, restore=False):
    """Refuses a write that is not the person's on the settings that cost money, choose who is paid or let an agent work without
    asking: that switch of each agent the board can run, who explains, and the overview in the morning digest. Only the page writes those, from its settings
    menu. A restored snapshot keeps this board's present values. The ids are compared without case, since a deleted
    "Settings" shares its file on a Mac. The caller holds the store's lock."""
    persons = [adapter.DRIVE_ALONE_SETTING for adapter in driven_adapters()] + ["explainWith", "overviewInDigest"]
    for write in writes:
        if write.get("collection") != "meta" or str(write.get("doc_id")).lower() != "settings":
            continue
        held = (store.get("meta", "settings") or {"data": {}})["data"]
        data = write.get("data") if isinstance(write.get("data"), dict) else {}
        if restore and write.get("op") != "delete":
            others = {key: value for key, value in data.items() if key not in persons}
            write["data"] = dict(others, **{key: held[key] for key in persons if key in held})
            continue
        after = {} if write.get("op") == "delete" else data if write.get("op") == "set" else dict(held, **data)
        changed = [key for key in persons if after.get(key) != held.get(key)]
        if changed:
            raise Refused(403, "meta/settings: " + ", ".join(changed) + " can cost the person money or let an agent work without asking, so only the person changes it, on the page in "
                          "the settings menu (the cog): \"Bob works without asking (risky)\", \"Antigravity works without asking (risky)\", \"Codex works without asking (risky)\", \"Explain with\", \"Overview in the morning digest\"")


def first_of(started):
    """The title of the first tool that ran, or ""."""
    return next(iter(started.values()), "")


def subject_of(call):
    """What a tool call is about: its command, or its title."""
    return one_line(command_of(call) or call.get("title") or "what it asked for", 600)


def init_command(adapter, folder):
    """The command that installs the agent's hooks, those of one project where they are in the project."""
    script = Path(__file__).with_name("board.py")
    if hasattr(adapter, "init_command"):
        return adapter.init_command(folder, script)
    return board_platform.python_name() + " " + board_platform.quoted_for_hooks(script) + " init --agent " + adapter.NAME + " --yes"


def tokens_in(result):
    """The tokens a prompt took, from its result, or 0 for an agent that does not say."""
    usage = result.get("usage")
    total = usage.get("totalTokens") if isinstance(usage, dict) else None
    return total if whole(total) else 0


def cost_in(message):
    """What the conversation cost so far, from the agent's usage update, or None."""
    update = (message.get("params") or {}).get("update")
    cost = update.get("cost") if isinstance(update, dict) and update.get("sessionUpdate") == "usage_update" else None
    amount = cost.get("amount") if isinstance(cost, dict) else None
    return amount if isinstance(amount, (int, float)) and not isinstance(amount, bool) else None


class Driver:
    """Watches the board for sessions that want a turn, and keeps drive.json."""

    def __init__(self, store, board_dir, project):
        self.store, self.board_dir, self.project = store, Path(board_dir), project
        self.sessions = {}            # session name -> Session with a live thread
        self.changed = threading.Event()
        self.conversations = board_watch.Conversations()  # what was said since the server's start, for "Watch Bob"
        self.path = self.board_dir / STATE_FILE
        try:
            kept = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        self.kept = {"started": [], "turns": {}, "again": [], "closed": [], "aside": {}, "tell": {}, "done": {}, "switched": {}, "tabbed": [], "refused": {}, "careful": {}, "folders": {}}
        self.kept.update({key: kept[key] for key, empty in self.kept.items() if isinstance(kept, dict) and isinstance(kept.get(key), type(empty))})

        self.asks_always = False      # the switches count for nothing, when they could not be checked at the start
        self.trust = board_trust.Trust(project)   # what counts of it for whether the person is asked, also at the next start
        self.had_file = self.path.exists()
        self.takes_over = board_trust.take_over(self.kept, self.trust, self.had_file, isinstance(kept, dict) and kept.get(board_trust.MARK) is True)

        import board_closed  # they import this file
        import board_overview_turn
        self.closed_turns, self.overview = board_closed, board_overview_turn.Writer(self)
        # See starts_a_turn. Kept from the first time a session of such an agent is seen here (look_at_agents).
        self.since_kept = isinstance(kept, dict) and isinstance(kept.get("since"), str)
        self.since = kept["since"] if self.since_kept else "" if self.settings().get("runBob") is True else now_iso()
        self.sign_ins = board_login.SignIns(store.announce_listening, self.signed_in)   # the button Sign in
        self.problems = {}            # agent name -> why the board cannot run it, "" when it can (look_at)
        self.note_since()

    def start(self):
        try:
            board_trust.settle(self, driven_adapters())
        except Exception as error:  # nothing runs without asking then, and no answer counts that the board cannot check
            print("What the person allowed could not be read: " + repr(error), file=sys.stderr, flush=True)
            self.asks_always, self.kept["aside"], self.kept["folders"] = True, {}, {}
        threading.Thread(target=self.run, daemon=True).start()
        threading.Thread(target=self.look_again, daemon=True).start()
        threading.Thread(target=self.closed_turns.clean_up, args=(self, list(self.kept["closed"])), daemon=True).start()

    def run(self):
        try:
            self.recover()
            self.overview.recover()
            self.watch_sign_ins()
        except Exception as error:
            print("The turns cut off by the last stop were not taken up: " + repr(error), file=sys.stderr, flush=True)
        while True:
            try:
                self.look()
            except Exception as error:
                print("The board did not look for turns to run: " + repr(error), file=sys.stderr, flush=True)
            self.changed.wait()
            self.changed.clear()

    def problem(self, adapter):
        """Why the board does not run the agent, in words for the page: "" when it does, None when it did not look yet."""
        return self.problems.get(adapter.NAME)

    def note_since(self):
        """Keeps since when the board runs an agent that had a switch of its own until 0.50.0 (`switched`): since that was on, or
        since the first start without it."""
        new = [adapter.NAME for adapter in driven_adapters() if adapter.DRIVE_HAD_SWITCH and adapter.NAME not in self.kept["switched"]]
        self.kept["switched"].update(dict.fromkeys(new, now_iso()))
        if new and self.since_kept:
            self.save()

    def note_cost(self, adapter, sid, cost):
        """What a turn, or its part until now, cost, for the ledger (board_coins.py). Before a line on the board says it."""
        if self.store.usage:
            self.store.usage.spent(adapter, sid, cost)

    def since_of(self, adapter):
        """What the person wrote before this moment starts no turn of the agent: see starts_a_turn."""
        return max(self.since, self.kept["switched"].get(adapter.NAME, ""))

    def give_tabs(self):
        """An agent whose hooks are in the project was set up for this board, so its session gets its tab before its first card, and so was one
        that needs no hooks and that the installer brought to the board (board_steps.py). Once (`tabbed`): a tab the person closed stays closed."""
        added = ((self.store.get("meta", "steps") or {"data": {}})["data"].get("added") or {})
        for adapter in driven_adapters():
            with self.store.lock:
                here = not adapter.hooks_missing(self.project) if hasattr(adapter, "hooks_missing") else getattr(adapter, "DRIVE_HANDS_OVER", False) and adapter.NAME in added
                if adapter.NAME in self.kept["tabbed"] or not here or not adapter.cli_executable():
                    continue
                self.store.commit([], restore=False, tabs=[adapter.SESSION_NAME])
                self.kept["tabbed"].append(adapter.NAME)
                self.save()

    def look_at_agents(self):
        """Looks at each agent of this board's sessions that was not looked at yet: can the board run it?"""
        self.give_tabs()
        here = {adapter.NAME: adapter for adapter in self.agents_here().values()}
        if here and not self.since_kept:
            with self.store.lock:
                self.since_kept = True
                self.save()
        for adapter in here.values():
            if adapter.NAME not in self.problems:
                self.look_at(adapter)

    def starts_a_turn(self, item, adapter):
        """Whether the item starts a turn by itself (see the function of this name). One written before the first start of a version
        that runs every agent it can does not: nobody asked for that turn, which costs. It goes along with the next one, as the
        hook hands over all that waits. `since` is that start, "" on a board where the switch of before was on."""
        written, since = board_doctor.parse_time(item.get("repliedAt")), self.since_of(adapter)
        return starts_a_turn(item) and (not since or (written is not None and written >= board_doctor.parse_time(since)))

    def look_at(self, adapter):
        problem = None if switched_off() else adapter.drive_problem()
        if adapter.NAME not in self.problems or self.problems[adapter.NAME] != problem:
            self.problems[adapter.NAME] = problem
            self.store.announce_listening()
            self.changed.set()

    def look_again(self):
        """The person may install or update an agent the board cannot run, or put its hooks in the project."""
        while True:
            time.sleep(AGENT_LOOK_SECONDS)
            self.changed.set()
            for adapter in driven_adapters():
                if self.problems.get(adapter.NAME):
                    self.look_at(adapter)

    def look(self):
        """Wakes the thread of each session with something to do: a reply that waits, or an ask of the agent. And starts the
        overview the person asked for."""
        self.look_at_agents()
        self.overview.look()
        for name, asked in self.names_with_work().items():
            adapter = self.adapter_of(name)
            if adapter is None or not (asked or self.can_run(adapter)):
                continue
            with self.store.lock:  # found or made, and woken, in one hold: a thread that retires looks at `changed` under it
                session = self.sessions.get(name)
                if session is None:
                    session = self.sessions[name] = Session(self, name, adapter)
                    threading.Thread(target=session.run, daemon=True).start()
                session.changed.set()
        with self.store.lock:
            for session in self.sessions.values():
                if session.client and not session.may_run():
                    session.changed.set()  # another agent has the session now: its process ends

    def names_with_work(self):
        """{session name: whether an ask of its agent is there}, of the sessions with one or with a reply no one has read."""
        import board
        names = {}
        with self.store.lock:
            home = self.store.home_session()
            for doc in self.store.docs["items"].values():
                if is_drive_item(doc) and doc["data"].get("status") in ("open", "answered"):
                    names[doc["data"]["drive"].get("session")] = True
                elif board.unseen(doc["data"]) and starts_a_turn(doc["data"]):
                    card = self.store.docs["streams"].get(doc["data"].get("stream"))
                    name = card and (card["data"].get("owner") or home)
                    adapter = self.adapter_of(name) if name and name not in names else None
                    if adapter and self.starts_a_turn(doc["data"], adapter):
                        names[name] = False
        return names

    def retire(self, session):
        """The session's thread ends, unless something changed since it looked."""
        with self.store.lock:
            if session.changed.is_set():
                return False
            self.sessions.pop(session.name, None)
            return True

    def settings(self):
        doc = self.store.get("meta", "settings")
        switches = {adapter.DRIVE_ALONE_SETTING for adapter in driven_adapters()} if self.asks_always else set()
        return {key: value for key, value in doc["data"].items() if key not in switches} if doc else {}

    def watch_sign_ins(self):
        """At the server's start: the person can be in the middle of a sign-in that an ask of the last server waits for."""
        with self.store.lock:
            sessions = [doc["data"]["drive"].get("session") for doc in self.store.listing("items")
                        if is_drive_item(doc) and doc["data"]["drive"].get("hold") == "signin" and doc["data"].get("status") == "open"]
        for adapter in [] if switched_off() else {adapter.NAME: adapter for adapter in map(self.adapter_of, sessions) if adapter}.values():
            self.sign_ins.watch(adapter)

    def signed_in(self, adapter):
        """The person signed in after a press on Sign in: the asks for that close, and what waited there goes on."""
        with self.store.lock:
            for doc in self.store.listing("items"):
                drive = doc["data"].get("drive")
                if is_drive_item(doc) and drive.get("hold") == "signin" and doc["data"].get("status") == "open" and self.adapter_of(drive.get("session")) is adapter:
                    Session(self, drive["session"], adapter).close_ask(doc["id"], "You are signed in, so " + adapter.SHORT_NAME + " went on by itself.")
        if self.store.usage:
            self.store.usage.ask_soon(adapter)
        self.changed.set()

    def can_run(self, adapter):
        return self.problem(adapter) == ""

    def teammates_texts(self):
        with self.store.lock:
            return board_alone.teammates_texts(*([dict(doc["data"], id=doc["id"]) for doc in self.store.docs[name].values()] for name in ("streams", "items", "talk")))

    def share(self, adapter, waiting):
        """(the replies of the next turn, whether it runs without asking). While that switch is on, those on cards with a
        teammate's text wait for a turn of their own, in which the agent asks."""
        if self.settings().get(adapter.DRIVE_ALONE_SETTING) is not True:
            return waiting, False
        texts = self.teammates_texts()
        free = [(card, item) for card, item in waiting if card["id"] not in texts]
        return (free, True) if free else (waiting, False)

    def may_work_in(self, adapter, folder):
        """Whether the person let the agent work in this folder, on the board."""
        return str(folder) in (self.kept["folders"].get(adapter.NAME) or [])

    def let_work_in(self, adapter, folder):
        with self.store.lock:
            folders = self.kept["folders"].setdefault(adapter.NAME, [])
            if folder and folder not in folders:
                folders.append(folder)
                self.save()

    def view(self):
        return {name: session.view for name, session in list(self.sessions.items())}

    def working(self):
        """Whether an agent works for the board now, from the prompt on, so that ending the server would cut it off."""
        with self.store.lock:
            return bool(self.overview.writing) or any(session.turning for session in self.sessions.values())

    def turns_now(self, sid):
        return any(session.turning and session.sid == sid for session in list(self.sessions.values()))

    def names_at_work(self):
        """The agents behind working(), by the names the page has for them."""
        with self.store.lock:
            names = {session.adapter.SHORT_NAME for session in self.sessions.values() if session.turning}
            return sorted(names) or (["The written overview"] if self.overview.writing else [])

    def busy(self):
        """Whether the server must stay up although no page is open: a turn runs, one waits for a busy agent or for a sign-in, or a window watches one."""
        with self.store.lock:
            return self.conversations.watched() or self.sign_ins.waits() or self.overview.writing or any(session.view["state"] in ("running", "busy") for session in self.sessions.values())

    # The session record.

    def newest_record(self, name):
        """The conversation behind a session name, as the page finds it: (id, record) of the one whose waiter listened
        under the name, or whose hooks named it for an agent with no waiter, seen last. (None, {}) without one."""
        found = []
        for sid, entry in self.store.records.items():
            held = (entry.get("names") or {}).get(name)
            hooked = getattr(agent.AGENTS.get(entry.get("agent")), "REPLIES_THROUGH_HOOKS", False) and entry.get("folderSession") == name
            times = [entry.get(event) for event in board_doctor.EVENTS] if hooked else []
            times += [held.get("heard")] if isinstance(held, dict) else []
            times = [moment for moment in map(board_doctor.parse_time, filter(None, times)) if moment]
            if times:
                found.append((max(times), sid, entry))
        newest = max(found, key=lambda entry: entry[:2], default=None)
        return newest[1:] if newest else (None, {})

    def adapter_of(self, name):
        """The adapter of the agent behind the session when the board can run it, else None. A session no conversation
        is known of is the agent's whose own name it has, and one whose waiter listens needs no turn of ours."""
        with self.store.lock:
            if name in self.store.waiting_sessions():
                return None
            sid, entry = self.newest_record(name)
            its_own = not sid or board_home.may_run(self.store, name, agent.AGENTS.get(entry.get("agent")))
        if not its_own:
            return None
        if sid:
            return next((adapter for adapter in driven_adapters() if adapter.NAME == entry.get("agent")), None)
        return next((adapter for adapter in driven_adapters() if adapter.SESSION_NAME == name), None)

    def driven_names(self):
        """The sessions of this board whose turns it runs now: those with a card not archived, an area, or a tab the board keeps."""
        return sorted(name for name, adapter in self.agents_here().items() if self.can_run(adapter))

    def agents_here(self):
        """{session name: adapter} of those sessions with an agent the board could run."""
        with self.store.lock:
            home = self.store.home_session()
            names = {doc["data"].get("owner") or home for doc in self.store.docs["streams"].values() if not doc["data"].get("archived")}
            names |= {home} | {entry["session"] for entry in self.store.areas()} | set(self.store.tabs())
            found = {name: self.adapter_of(name) for name in names if name}
        return {name: adapter for name, adapter in found.items() if adapter}

    def conversation(self, name):
        """(id or None, folder, when it was last prompted) of the conversation to continue. A folder that is gone gives a
        new conversation in the board's folder."""
        with self.store.lock:
            sid, entry = self.newest_record(name)
            folder, prompted = entry.get("folder"), entry.get("prompt") or ""
        if sid and folder and Path(folder).is_dir():
            return sid, folder, prompted
        return None, str(self.project), ""

    def answering(self, card_id):
        """The replies on this card that a turn answers now, as item ids: the turn's end closes them. The agent's first command can
        come before the board heard of its work (begin): then they are those its hook handed over."""
        with self.store.lock:
            taken = {item_id for turn in self.kept["turns"].values() for _, item_id in turn.get("replies") or []}
            new = [turn.sid for turn in [session.now for session in self.sessions.values()] if turn and not turn.begun]
            handed = {key for sid in new for key in board_hooks.read_handed(self.board_dir).get(sid) or []}
            there = [doc for doc in self.store.docs["items"].values() if doc["data"].get("stream") == card_id and doc["data"].get("status") == "answered"]
            return [doc["id"] for doc in there if doc["id"] in taken and not unseen(doc["data"]) or unseen(doc["data"]) and board_hooks.reply_key(dict(doc["data"], id=doc["id"])) in handed]

    # drive.json, always under the store's lock.

    def save(self):
        first = not self.path.exists()
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(dict(self.kept, since=self.since, **{board_trust.MARK: True}), indent=1), encoding="utf-8")
        board_platform.replace(temporary, self.path)
        if first:
            board_doctor.ignore_in_git(self.board_dir, STATE_FILE)
        self.trust.kept.update({name: self.kept[name] for name in ("refused", "careful", "folders", "aside")})
        self.trust.write()

    def turns_an_hour(self):
        limit = self.settings().get("turnsPerHour")
        return limit if whole(limit) and limit > 0 else TURNS_AN_HOUR

    def recent_turns(self):
        """The start times of the last hour's turns, oldest first."""
        hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
        return [at for at in self.kept["started"] if (board_doctor.parse_time(at) or hour_ago) > hour_ago]

    def take_slot(self):
        """Counts a turn about to start, or gives None when the hour is full. Counted before it starts, so two sessions
        cannot take the same place."""
        with self.store.lock:
            turns = self.recent_turns()
            if len(turns) >= self.turns_an_hour():
                return None
            slot = now_iso()
            self.kept["started"] = turns + [slot]
            self.save()
            return slot

    def release_slot(self, slot):
        with self.store.lock:
            if slot in self.kept["started"]:
                self.kept["started"].remove(slot)
                self.save()
        self.changed.set()  # another session may wait for the place

    def forget_turns(self):
        with self.store.lock:
            self.kept["started"] = []
            self.save()

    def note_turn(self, name, turn):
        with self.store.lock:
            self.kept["turns"][name] = turn
            self.save()

    def note_tool(self, name, title):
        with self.store.lock:
            if name in self.kept["turns"]:
                self.kept["turns"][name]["tool"] = title
                self.save()

    def note_closed(self, adapter, sid):
        """A conversation of a closed turn, to delete: kept until forget_closed, so that a stopped server's is not left."""
        with self.store.lock:
            self.kept["closed"].append({"agent": adapter.NAME, "sid": sid})
            self.save()

    def forget_closed(self, sid):
        with self.store.lock:
            self.kept["closed"] = [left for left in self.kept["closed"] if left.get("sid") != sid]
            self.save()

    def end_turn(self, name):
        """Drops the turn and gives its cards a state, unless the agent set one itself: the person's move with an ask
        open on it, else idle, or the state from before when that was another than the two a turn changes."""
        with self.store.lock:
            turn = self.kept["turns"].pop(name, None)
            self.save()
            for card_id, before in (turn or {}).get("before", {}).items():
                card = self.store.get("streams", card_id)
                if card is None or card["data"].get("state") != "running" or before not in ("you", "idle") or recurs(card):
                    continue
                asked = any(doc["data"].get("stream") == card_id and doc["data"].get("status") == "open" and doc["data"].get("askedBy") != "you" for doc in self.store.docs["items"].values())
                self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"state": "you" if asked else "idle"}}])

    def is_again(self, waiting):
        return any(board_hooks.reply_key(item) in self.kept["again"] for _, item in waiting)

    def allow_again(self, waiting):
        """These replies count as never cut off."""
        keys = {board_hooks.reply_key(item) for _, item in waiting}
        with self.store.lock:
            if keys & set(self.kept["again"]):
                self.kept["again"] = [key for key in self.kept["again"] if key not in keys]
                self.save()

    def cut_off(self, session, waiting=()):
        """A turn ended before its time: the agent or the server stopped. Its asks close, and its replies that are not
        closed wait again. True when they may be handed over once more, false when this was the second time."""
        with self.store.lock:
            turn = self.kept["turns"].get(session.name) or {}
            session.close_leftovers()
            given = [self.store.get("items", item_id) for _, item_id in turn.get("replies", [])]
            given = [doc for doc in given if doc and doc["data"].get("status") == "answered"]
            if given:
                self.store.write([{"op": "update", "collection": "items", "doc_id": doc["id"], "data": {"seenAt": None}} for doc in given])
            self.end_turn(session.name)
            if turn.get("resumed") and not given:
                session.say(turn["resumed"], session.adapter.SHORT_NAME + " stopped before it went on with your answer. To have it go on, write a note.")
            keys = {board_hooks.reply_key(dict(doc["data"], id=doc["id"])) for doc in given} | {board_hooks.reply_key(item) for _, item in waiting}
            second = bool(keys & set(self.kept["again"]))
            self.kept["again"] = (self.kept["again"] + sorted(keys - set(self.kept["again"])))[-100:]
            self.save()
        session.show("waiting")
        return not second

    def recover(self):
        """At the server's start: the turns under way when the last server stopped."""
        for name in list(self.kept["turns"]):
            adapter = self.adapter_of(name) or driven_adapters()[0]
            session = Session(self, name, adapter)
            tool = self.kept["turns"][name].get("tool")
            again = self.cut_off(session)
            waiting = session.waiting()
            if waiting and tool:
                session.hold(waiting, "failed", stopped_after(adapter.SHORT_NAME, str(tool)))
            elif waiting and not again:
                session.hold(waiting, "failed", "The board's server stopped twice before " + adapter.SHORT_NAME + " finished.")

    def stop(self):
        """Ends the agents' processes, for the server's own end: all are told first, then waited for together."""
        clients = [client for client in [session.client for session in list(self.sessions.values())] if client] + list(self.closed_turns.clients)
        for client in clients:
            client.close()
        began = time.monotonic()
        for client in clients:
            client.stop(max(0, began + (client.END_SECONDS or STOP_SECONDS) - time.monotonic()))

    # The person's answer on the page (POST /api/answer).

    def answer(self, body):
        """Puts the person's choice and words on an ask of an agent, with their line in the chat. When the agent no longer
        waits for it, only the line is written."""
        item_id, choice, words = body.get("item"), body.get("choice") or "", body.get("reply") or ""
        with self.store.lock:
            doc = self.store.get("items", item_id) if isinstance(item_id, str) else None
            if doc is None or not is_drive_item(doc):
                raise Refused(400, "no ask of an agent the board runs has the id " + json.dumps(item_id))
            item = doc["data"]
            if not isinstance(choice, str) or not isinstance(words, str) or (choice and choice not in (item.get("options") or [])):
                raise Refused(400, "the answer is one of the ask's options, words, or both")
            if not choice and not words.strip():
                raise Refused(400, "the answer is empty")
            now, waits = now_iso(), item.get("status") in ("open", "answered")
            said = "\n".join(part for part in [choice, words] if part)
            line = {"stream": item["stream"], "item": item_id, "who": "you", "kind": "reply", "at": now, "text": said if waits else said + "\n(Sent after the ask closed: it was not passed on.)"}
            writes = [{"op": "update", "collection": "items", "doc_id": item_id, "data": {"status": "answered", "choice": choice, "reply": words, "repliedAt": now}}] if waits else []
            self.store.write(writes + [{"op": "add", "collection": "talk", "data": line}])
            if waits:
                self.trust.note_answer(item_id, self.store.get("items", item_id)["data"])
                self.trust.write()
        return {"passedOn": waits}


def driven_adapters():
    return [adapter for adapter in agent.AGENTS.values() if adapter.DRIVE_COMMAND]
