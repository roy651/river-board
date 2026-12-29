"""The board on the phone: one private claude.ai page, published from mirror_page.html, that shows the board's open
cards from the page's database and takes replies to their asks. This module decides what goes into that database and
plans the writes: `board.py mirror` prints the plan, the home session sends it with db_write, and `board.py mirror
--record` stores the versions db_write returned in .claude/board/mirror/state.json. Nothing here publishes, starts the
server or writes a document. board_phone.py holds the read schedule and the import of replies.

What leaves the Mac is card text only: open cards (not done, not archived, no team note), their state, news, next,
what a parked card waits on and its due time, their findings blocks, and their open and answered asks with the
recommendation, the blocks, the options and the readable id (W12-D3). No token, no server address, no document id of a
card or an item, no transcript, no closed item, and no attached file (only their number). A paragraph that is only an
absolute path goes as its last two parts. A line or block that seems to hold a secret stays here: the copy says so in its place.

A morning digest goes without what it says of teammates and without the written overview (copied_blocks).

The database holds one document per open card, `cards/<doc id>`; `copy/board` with the board's title, the time of the
copy, the cards' order, the name of the session to paste a reply into and the number of team notes waiting (`teamNotes`,
a count only, so the page can sound when one comes in); `copy/poll` with the time of the session's
last read of the page and of its next; and `replies/<id>`, which the page writes, one per reply. The plan has four
parts, each writing only its own documents: cards, the head (`copy/board`), the poll (`copy/poll`) and the replies
(the session's marks, and deletes a day after a reply's ask left the copy). Switched off, every card, the poll and
every reply known are deleted and `copy/board` is `{"off": true}`, written first.

A copy published by version 0.31 or older is one HTML page of card text, with no database. `old_off_page` is the page
that switches such a copy off, as those versions did.
"""

import hashlib
import html
import json
import re
from datetime import datetime, timedelta, timezone

import agent
import board_door
import board_doctor
import board_items
import board_notes
import board_passed
import board_phone
import board_share
from snapshot import COLLECTIONS

# The board's order of states (board.html's STATE_ORDER), done left out. A card without a state, or with another
# one, goes with idle, as on the board.
STATE_ORDER = ["you", "running", "blocked", "idle", "parked"]
# A block whose whole text is one absolute path: a phone cannot open it, so the copy shows its last two parts.
PATH_ONLY = re.compile(r"^(/|~/)\S+$")
# An option that starts with its own letter, such as "A: approve" or "B. later": the list already shows the letter.
OWN_LETTER = re.compile(r"^([A-Z])\s*[:.)]\s+")

BOARD_PATH = "copy/board"
POLL_PATH = "copy/poll"
OFF = {"off": True}
# db_write takes at most 50 ops in one call.
MAX_OPS = 50
# The version of mirror_page.html. Raise it with every change of the page: `board.py mirror` then says to republish
# the page over its slug. A page published before 0.35.0 has none in meta/mirror.
SHELL_VERSION = 14
# A reply stays on the page this long after its ask left the copy.
REPLY_KEPT = timedelta(days=1)


def read_data(data_dir):
    """Every collection of the board's data folder as a list of documents, each its fields with the id added, without the teammates'
    words that the person has not passed on: a session prints what is made of this. A missing folder gives an empty list."""
    docs = {}
    for name in COLLECTIONS:
        folder = data_dir / name
        docs[name] = {doc["id"]: doc for doc in (json.loads(f.read_text(encoding="utf-8")) for f in (sorted(folder.glob("*.json")) if folder.is_dir() else []))}
    view = board_passed.View(docs)
    return {name: [dict(view.see(name, doc["id"], doc["data"]), id=doc["id"]) for doc in held.values()] for name, held in docs.items()}


def text(value):
    return "" if value is None else str(value)


def parse_time(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def utc_text(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") + " UTC"


def board_title(board):
    meta = next((m for m in board["meta"] if m["id"] == "board"), {})
    return str(meta.get("title") or "Board")


def group_of(card):
    state = str(card.get("state") or "idle")
    return state if state in STATE_ORDER else "idle"


def place_of(card, items):
    """The state whose tab the card is in: `you` for any card with an open ask, as on the board. A teammate's answer does not
    count here: the copy leaves it out, so there would be nothing to press. What the board asks about a wait counts (boards_question)."""
    asks = open_asks(card, items) + [item for item in items if boards_question(card, [item])]
    return "you" if board_items.moves_up(card, asks) else "parked" if board_items.parks_itself(card, items) else group_of(card)


def boards_question(card, items):
    """What the board itself asks about a wait on this card, such as "No reply so far from Avery", or ""."""
    return next((str(item.get("title")) for item in items if item.get("stream") == card["id"] and item.get("status") == "open" and board_notes.is_wait(item) and not item.get("by")), "")


def open_asks(card, items):
    """The card's open items that ask the person, in the session's order. Notes the person wrote are not asks, and a teammate's
    words stay on this machine."""
    mine = [i for i in items if i.get("stream") == card["id"] and i.get("status") == "open" and i.get("askedBy") != "you" and not board_items.is_teammates(i)]
    return sorted(mine, key=lambda i: i.get("order") or 0)


def copied_asks(card, items):
    """The card's items the copy shows: those that ask the person, open or answered (not closed yet), in the session's
    order. A received reply keeps its ask on the page until the session closes it."""
    mine = [i for i in items if i.get("stream") == card["id"] and i.get("status") in ("open", "answered") and i.get("askedBy") != "you" and not board_items.is_teammates(i)]
    return sorted(mine, key=lambda i: i.get("order") or 0)


def open_cards(board):
    """(card, open asks) for every card that is not done and not archived, in the board's order of states, a card with an
    open ask under `you`. Within a state, parked cards by due time (soonest first, those without a readable due last), other cards with an open ask
    first; then the card updated last; then the session's order. A team note's card (one with `team`: an incoming or
    taken note, a tracking card, a card of answers) is left out, since it holds teammates' words."""
    cards = [c for c in board["streams"] if not c.get("archived") and c.get("state") != "done" and c.get("team") is None]

    def place(card):
        due, group = parse_time(card.get("due")), place_of(card, board["items"])
        in_group = (due is None, due.timestamp() if due else 0) if group == "parked" else (not open_asks(card, board["items"]), 0)
        updated = parse_time(card.get("updatedAt"))
        latest_first = -updated.timestamp() if updated else 0
        return (STATE_ORDER.index(group), in_group, latest_first, card.get("order") or 0)
    return [(card, open_asks(card, board["items"])) for card in sorted(cards, key=place)]


def has_copied_ask(board):
    """Whether the copy shows an open or answered ask (the read schedule stops when it shows none). A morning digest
    that waits to be read is none: it asks nothing of Claude, so no session wakes to look for its answer."""
    return any(not board_items.is_read_ask(ask) for card, _ in open_cards(board) for ask in copied_asks(card, board["items"]))


def table_parts(block):
    """A table comes as head and rows, or as v with the header row first."""
    if "head" in block or "rows" in block:
        return block.get("head") or [], block.get("rows") or []
    table = block.get("v") or [[]]
    return table[0], table[1:]


def paragraph_text(value):
    """A paragraph that is only an absolute path shows as its last two parts."""
    value = str(value)
    if PATH_ONLY.match(value.strip()):
        return "/".join([part for part in value.strip().split("/") if part][-2:])
    return value


def copy_blocks(blocks):
    """The blocks the copy shows, as plain text: paragraphs, headings, lists, code and notes (with their label), and
    tables as head and rows. Any other block is left out."""
    copied = []
    for block in blocks if isinstance(blocks, list) else []:
        kind = block.get("t") if isinstance(block, dict) else None
        if kind == "p":
            copied.append({"t": "p", "v": paragraph_text(block.get("v", ""))})
        elif kind == "h":
            copied.append({"t": "h", "v": text(block.get("v", ""))})
        elif kind == "list":
            copied.append({"t": "list", "v": [text(x) for x in block.get("v") or []]})
        elif kind in ("code", "note"):
            copied.append({"t": kind, "v": text(block.get("v", ""))})
            if block.get("label"):
                copied[-1]["label"] = text(block["label"])
        elif kind == "table":
            head, rows = table_parts(block)
            copied.append({"t": "table", "head": [text(h) for h in head], "rows": [[text(x) for x in row] for row in rows]})
    return copied


TEAM_PART = "The team part is on the board."


def copied_blocks(card, server_cards):
    """The card's blocks for the copy. A morning digest names teammates' cards and may hold the written overview, which are
    not the person's to copy: its `copyBlocks`, written with it, leave them out (board_digest.own_part), and a line says
    where they are. A digest without `copyBlocks`, from before 0.41.0, goes without its text."""
    if "copyBlocks" not in card and card.get("parent") not in server_cards:
        return copy_blocks(card.get("blocks"))
    own = card.get("copyBlocks") or []
    return copy_blocks(own + ([] if own == card.get("blocks") else [{"t": "p", "v": TEAM_PART}]))


def option_text(option, index):
    """The option's text without a leading letter of its own, when that letter is the one the list shows for it."""
    value = str(option)
    own = OWN_LETTER.match(value)
    return value[own.end():] if own and own.group(1) == chr(ord("A") + index) else value


def ask_doc(item, card):
    """One open or answered item as the copy shows it. The page numbers the asks and letters the options. `ref`
    names the ask without its id, `rev` and `ans` are what a reply was written against (see board_phone.py)."""
    ask = {"ref": board_phone.ref(item["id"]), "rev": board_phone.rev(item), "ans": board_phone.ans(item),
           "status": "answered" if item.get("status") == "answered" else "open", "title": text(item.get("title", ""))}
    if board_items.ask_id(item, card):
        ask["id"] = board_items.ask_id(item, card)  # W12-D3, as the board shows it
    if item.get("recommend"):
        ask["recommend"] = text(item["recommend"])
    ask["blocks"] = copy_blocks(item.get("blocks"))
    # Files stay on the local board: the copy holds how many, never a file, its name or its path.
    files = item.get("files")
    if isinstance(files, list) and files:
        ask["files"] = len(files)
    options = item.get("options")
    if isinstance(options, list) and options:
        ask["options"] = [option_text(o, n) for n, o in enumerate(options)]
    if board_items.takes_a_button_only(item):
        ask["buttonsOnly"] = True
    return ask


def card_label(card):
    """W<no>, or W<no>.<sub> for a result card numbered under its recurring card. "" for a card without a number."""
    number, sub = card.get("no"), card.get("sub")
    if not isinstance(number, int) or isinstance(number, bool):
        return ""
    return "W" + str(number) + ("." + str(sub) if isinstance(sub, int) and not isinstance(sub, bool) else "")


def wait_line(card, items):
    """What the copy says of a card's wait for a teammate. The board's question is answered there, since the phone has no way to the team."""
    question = boards_question(card, items)
    return question + ". Answer it on the board on your computer." if question else "Waits on a teammate." if board_items.waits_on(card, items) else ""


def card_doc(card, asks, server_cards=(), place=None, waits="", agent_name=""):
    """One open card as its database document. `server_cards`: the ids of the cards the board's server runs. `place`: the tab it
    is in, when that is not its state's; what it does meanwhile then goes as `doing`, but for an idle card. `waits`: the line on its wait for a teammate's
    answer. `agent_name`: who gets what the person sends from the card."""
    state = group_of(card)
    doc = {"label": card_label(card), "title": text(card.get("title") or "Untitled card"), "state": place or state}
    if doc["state"] != state != "idle":
        doc["doing"] = state
    if agent_name:
        doc["agent"] = agent_name
    if card.get("news"):
        doc["news"] = text(card["news"])
    if card.get("next"):
        doc["next"] = text(card["next"])
    if state == "parked" and (card.get("waitingOn") or card.get("due")):
        due = parse_time(card.get("due"))
        due_text = utc_text(due) if due else text(card.get("due") or "not set")
        doc["waiting"] = "Waiting on " + text(card.get("waitingOn") or "nothing named") + ". Due " + due_text + "."
    elif waits:
        doc["waiting"] = waits
    doc["blocks"] = copied_blocks(card, server_cards)
    doc["asks"] = [ask_doc(item, card) for item in asks]
    return doc


def doc_id(card):
    """The card's document id: a hash of its id, so the card's own id never leaves the Mac."""
    return "c" + hashlib.sha256(str(card["id"]).encode("utf-8")).hexdigest()[:20]


LEFT_OUT = "(left out, it looks like a secret)"
# Fields of a card's document that are not its text, and the options, which stay whole: the person answers with them.
NOT_TEXT = {"label", "agent", "state", "doing", "status", "ref", "rev", "ans", "id", "t", "options"}


def text_places(value, top=True):
    """(container, key) of every text in a card's document, in reading order, but for NOT_TEXT. A block's label is a text."""
    if isinstance(value, dict):
        keys = [key for key in value if key not in NOT_TEXT or (key == "label" and not top)]
    else:
        keys = range(len(value))
    places = []
    for key in keys:
        if isinstance(value[key], str):
            places.append((value, key))
        elif isinstance(value[key], (dict, list)):
            places += text_places(value[key], top=False)
    return places


def without_secret_lines(text, own_tokens):
    """The text with each line that seems to hold a secret left out, or all of it when the secret runs over several lines, as
    a private key does."""
    kinds = [kind for kind, _ in board_share.secrets_in(text, own_tokens)]
    if not kinds:
        return text, []
    kept = "\n".join(LEFT_OUT if board_share.secret_in(line, own_tokens) else line for line in text.split("\n"))
    return LEFT_OUT if "a private key" in kinds or board_share.secret_in(kept, own_tokens) else kept, kinds


def without_secret(doc, own_tokens):
    """The card's document without what seems to be a secret in it (board_share.SECRET_RULES). `withheld` then names the kind.
    An option is never changed, since the person answers with it: `inOption` says that one holds a secret, so that the session
    sends nothing before it changed the ask."""
    found = []
    for block in doc["blocks"] + [block for ask in doc["asks"] for block in ask["blocks"]]:
        places = text_places(block, top=False)
        if "a private key" in [kind for container, key in places for kind, _ in board_share.secrets_in(container[key], own_tokens)]:
            found.append("a private key")  # its lines can be the items of a list
            for container, key in places:
                container[key] = LEFT_OUT
    places = text_places(doc)
    for container, key in places:
        container[key], kinds = without_secret_lines(container[key], own_tokens)
        found += kinds
    for (container, key), (after, after_key) in zip(places, places[1:]):  # "The token:" and the value in the next block
        kind = board_share.secret_in(container[key] + "\n" + after[after_key], own_tokens)
        if kind:
            container[key] = after[after_key] = LEFT_OUT
            found.append(kind)
    in_options = board_share.secret_in("\n".join(option for ask in doc["asks"] for option in ask.get("options") or []), own_tokens)
    if found or in_options:
        doc["withheld"] = (found + [in_options])[0]
    if in_options:
        doc["inOption"] = True
    return doc


def own_tokens(data_dir):
    """This board's own tokens, which no page may show: its server's, the page's key (board_door.py), and the one it is on its
    team with, also without the team's id at the end (`<secret>.<team id>`). And those in the links it keeps for the team's people to come."""
    found = []
    for name in ("server.json", "team.json"):
        try:
            token = json.loads((data_dir.parent / name).read_text(encoding="utf-8"))["token"]
            found += [token] + ([token.rpartition(".")[0]] if "." in token else []) + ([board_door.page_key(token)] if name == "server.json" else [])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    try:
        found += board_share.link_tokens(json.loads((data_dir.parent / "team_links.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return found


def withheld(ops):
    """[{card, holds}] for the cards of these writes that seem to hold a secret, with `inOption` where an ask's option does."""
    return [dict({"card": op["data"]["label"] or "a card without a number", "holds": op["data"]["withheld"]}, **({"inOption": True} if op["data"].get("inOption") else {}))
            for op in ops if op["op"] == "set" and "withheld" in op["data"]]


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def agent_names(data_dir):
    """What gives a card the short name of the agent that works on it, as the board's page has it (board.html cardAgent): that of the
    conversation heard last under its session, from the files beside the data, else of the agent this runs in."""
    def read(path):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}
    folder = data_dir.parent
    home, heard = read(folder.parent / "board.json").get("session"), read(folder / "claude_ids.json")
    rows = board_doctor.session_report(agent.current(), {}, [], {sid: name for name, sid in heard.items() if isinstance(sid, str)}, board_doctor.read_records(folder), home, heard)
    names = {row["name"]: agent.AGENTS[row["agent"]].SHORT_NAME for row in rows if row["latest"] and row["agent"] in agent.AGENTS}
    return lambda card: names.get(card.get("owner") or home) or agent.current().SHORT_NAME


def paste_to(board, data_dir):
    """The session to paste a Send now block into, as the page names it: meta/mirror.pasteTo when the person set
    one, else the project folder's name, never its path."""
    copy = next((m for m in board["meta"] if m["id"] == "mirror"), {})
    if isinstance(copy.get("pasteTo"), str) and copy["pasteTo"].strip():
        return copy["pasteTo"].strip()
    return "your Claude Code session in " + data_dir.resolve().parents[2].name


def wanted_docs(data_dir):
    """(path to data of every card document the copy should hold, copy/board without its time, cards, asks)."""
    board = read_data(data_dir)
    shown = [(card, copied_asks(card, board["items"])) for card, _ in open_cards(board)]
    server_cards = {card["id"] for card in board["streams"] if isinstance(card.get("repeat"), dict) and card["repeat"].get("by") == "server"}
    tokens, name_of = own_tokens(data_dir), agent_names(data_dir)
    docs = {"cards/" + doc_id(card): without_secret(card_doc(card, asks, server_cards, place_of(card, board["items"]), wait_line(card, board["items"]), name_of(card)), tokens) for card, asks in shown}
    asks = sum(len(asks) for _, asks in shown)
    team_notes = sum(1 for card in board["streams"] if card.get("state") == "incoming" and not card.get("archived"))
    head = {"title": board_title(board), "order": [path.split("/", 1)[1] for path in docs], "cards": len(shown), "asks": asks,
            "pasteTo": paste_to(board, data_dir), "teamNotes": team_notes}
    return docs, head, len(shown), asks


def copied_refs(data_dir):
    """The refs of every ask the copy shows, and the document ids of its cards (a note from the phone names its card)."""
    docs = wanted_docs(data_dir)[0]
    return {ask["ref"] for doc in docs.values() for ask in doc["asks"]} | {path.split("/", 1)[1] for path in docs}


def age_replies(known, refs, now):
    """Notes, on each reply the session has marked (its state entry holds the ask's `ref`, or a note's card id), since
    when its ask or card is no longer on the copy (`goneSince`), or clears that when it is back. Changes `known` in
    place."""
    for path, entry in known.items():
        if not path.startswith("replies/") or not entry.get("ref"):
            continue
        if entry["ref"] in refs:
            entry.pop("goneSince", None)
        else:
            entry.setdefault("goneSince", now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


def gone_long(entry, now):
    gone = parse_time(entry.get("goneSince") or "")
    return bool(entry.get("ref")) and gone is not None and now - gone > REPLY_KEPT


def plan(data_dir, known, now, off=False, poll=None, marks=()):
    """The writes that bring the copy from what `known` says it holds (path to {hash, version}, and a marked reply's
    `ref` and `goneSince`) to the board as it is, or with off to the switched-off copy. Returns (ops, cards, asks).
    Each op is db_write's {op, path, data, ifVersion} with the hash of its data added.

    Four parts, each deleting or writing only its own documents:
    - cards: deletes of cards the copy no longer shows, then the new and changed card documents. A changed card is
      written with set pinned to its version, which replaces the whole document, so a dropped field does not stay.
    - poll: `poll` is {"data": copy/poll, "always": bool}; copy/poll is written when `always`, or when its
      nextPollAt, every, until or note differ from what the page holds.
    - replies: `marks`, the session's update ops on the replies it read (pinned), and a delete of each marked reply
      whose ask left the copy more than a day ago.
    - head: copy/board, rewritten only when the cards part has ops or the head changed, so a read alone never moves
      the time of the copy. Last, so its time says when the copy was written.
    Off: copy/board {"off": true} first, so the page hides its reply buttons, then deletes of every card, the poll and
    every reply known."""
    if off:
        docs, head, cards, asks = {}, dict(OFF), 0, 0
    else:
        docs, head, cards, asks = wanted_docs(data_dir)
    card_ops = []
    for path in sorted(known):
        if path.startswith("cards/") and path not in docs:
            card_ops.append({"op": "delete", "path": path, "ifVersion": known[path]["version"]})
    for path, data in docs.items():
        card_ops += write_op(path, data, digest(data), known.get(path))

    poll_ops = []
    if off and POLL_PATH in known:
        poll_ops.append({"op": "delete", "path": POLL_PATH, "ifVersion": known[POLL_PATH]["version"]})
    elif not off and poll is not None:
        shown = {key: poll["data"].get(key) for key in ("nextPollAt", "every", "until", "note")}
        poll_ops += write_op(POLL_PATH, poll["data"], digest(shown), known.get(POLL_PATH), always=poll["always"])

    reply_ops = [] if off else list(marks)
    marked = {op["path"] for op in reply_ops}
    for path in sorted(known):
        if path.startswith("replies/") and path not in marked and (off or gone_long(known[path], now)):
            reply_ops.append({"op": "delete", "path": path, "ifVersion": known[path]["version"]})

    head_ops = []
    head_hash = digest(head)
    if card_ops or (known.get(BOARD_PATH) or {}).get("hash") != head_hash:
        data = head if off else dict(head, copiedAt=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        head_ops = write_op(BOARD_PATH, data, head_hash, known.get(BOARD_PATH), always=True)
    if off:
        return head_ops + card_ops + poll_ops + reply_ops, cards, asks
    return card_ops + poll_ops + reply_ops + head_ops, cards, asks


def write_op(path, data, data_hash, entry, always=False):
    """A set for a document the copy does not hold yet, a set pinned to its version for one that changed (or with
    always, for one that did not), else no op."""
    if entry is None:
        return [{"op": "set", "path": path, "data": data, "hash": data_hash}]
    if always or entry.get("hash") != data_hash:
        return [{"op": "set", "path": path, "data": data, "ifVersion": entry["version"], "hash": data_hash}]
    return []


def split(ops):
    """The ops in plans of at most MAX_OPS each, in order, so copy/board is in the last one (in the first one when
    switching off)."""
    return [ops[start:start + MAX_OPS] for start in range(0, len(ops), MAX_OPS)]


def without_hash(op):
    """The op as db_write takes it: without the hash and the ask's ref, which only the state keeps."""
    return {key: value for key, value in op.items() if key not in ("hash", "ref")}


def record_result(state, result):
    """Stores the versions one db_write returned ({"results": [{"version"} or {} per op]}) for the first plan that
    waits for its result, and drops that plan. Refuses (ValueError, nothing stored) a result that does not match it:
    another number of results, a version on a delete, no version on a set, or a set pinned to version n that did not
    come back as n + 1."""
    pending = state.get("pending") or []
    if not pending:
        raise ValueError("No plan waits for a result: run board.py mirror first.")
    ops = pending[0]
    results = result.get("results") if isinstance(result, dict) else None
    if not isinstance(results, list) or len(results) != len(ops):
        given = str(len(results)) + " results" if isinstance(results, list) else "no results list"
        raise ValueError("The result does not match the plan: the plan has " + str(len(ops)) + " ops, the result " + given + ".")
    for number, (op, answer) in enumerate(zip(ops, results), 1):
        version = answer.get("version") if isinstance(answer, dict) else None
        if op["op"] == "delete":
            fits = isinstance(answer, dict) and version is None
        elif "ifVersion" in op:
            fits = version == op["ifVersion"] + 1
        else:
            fits = isinstance(version, int) and not isinstance(version, bool) and version >= 1
        if not fits:
            raise ValueError("The result does not match the plan at op " + str(number) + " (" + op["op"] + " " + op["path"] + "): it returned " + json.dumps(answer) + ".")
    docs = state.setdefault("docs", {})
    for op, answer in zip(ops, results):
        if op["op"] == "delete":
            docs.pop(op["path"], None)
            continue
        entry = dict(docs.get(op["path"]) or {}, hash=op.get("hash"), version=answer["version"])
        if op.get("ref"):
            entry["ref"] = op["ref"]
        docs[op["path"]] = entry
    state["pending"] = pending[1:]


def record_listings(state, listings):
    """Stores what db_list found, given as one or more {"collection", "docs": [{id, version}, ...]} (the pages of a
    paged listing, or several collections), in place of what the state knew of each collection named, and drops the
    plans waiting for a result. The listings of one collection are taken together as all of it. The documents found
    are written again at the next plan, since their content is not known; those the state knew and the listings did
    not find are forgotten. Refuses (ValueError, nothing stored) a listing that does not read."""
    found = {}
    for listing in listings:
        collection, docs = listing.get("collection") if isinstance(listing, dict) else None, listing.get("docs") if isinstance(listing, dict) else None
        if not isinstance(collection, str) or not collection or "/" in collection or not isinstance(docs, list):
            raise ValueError('A listing is {"collection": "<name>", "docs": [{"id": ..., "version": ...}, ...]}.')
        for doc in docs:
            version = doc.get("version") if isinstance(doc, dict) else None
            if not (isinstance(doc, dict) and isinstance(doc.get("id"), str) and isinstance(version, int) and not isinstance(version, bool)):
                raise ValueError("Each listed document needs an id and a version: " + json.dumps(doc) + ".")
            found.setdefault(collection, {})[doc["id"]] = version
        found.setdefault(collection, {})
    docs = {path: entry for path, entry in (state.get("docs") or {}).items() if path.split("/", 1)[0] not in found}
    for collection, versions in found.items():
        docs.update({collection + "/" + doc_id: {"hash": None, "version": version} for doc_id, version in versions.items()})
    state["docs"], state["pending"] = docs, []


# The switched-off page of an old HTML copy: the board's title and one sentence, no card text.
OFF_SEARCH_TEXT = ("A notice that a read-only copy of a work board was switched off. It shows the board's title and the "
                   "time the copy stopped, and nothing else. Plain text on a white background.")
OFF_STYLE = ("body { margin: 0; padding: 16px; background: #ffffff; color: #171a22; font: 16px/1.5 system-ui, -apple-system, "
             '"Segoe UI", sans-serif; } main { max-width: 760px; margin: 0 auto; } h1 { font-size: 22px; font-weight: 600; '
             "margin: 0 0 4px; } p { margin: 6px 0; }")


def old_off_page(data_dir, now):
    """The page that switches an old HTML copy off, published over it as versions 0.31 and older did."""
    title = board_title(read_data(data_dir))
    escaped = html.escape(title, quote=True)
    return "\n".join(["<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
                      "<title>" + html.escape(title + " (copy)", quote=True) + "</title>",
                      '<meta name="claude:search" content="' + html.escape(OFF_SEARCH_TEXT, quote=True) + '">',
                      '<meta name="viewport" content="width=device-width, initial-scale=1">', "<style>" + OFF_STYLE + "</style>",
                      "</head>", "<body>", "<main>", "<h1>" + escaped + "</h1>",
                      "<p>This copy was switched off at " + utc_text(now) + ". The board is on the Mac.</p>",
                      "</main>", "</body>", "</html>", ""])
