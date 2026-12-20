"""The read-only copy of the board for claude.ai: one private page, published once from mirror_page.html, that reads
the board's open cards from the page's database. This module decides what goes into that database and plans the
writes: `board.py mirror` prints the plan, the home session sends it with db_write, and `board.py mirror --record`
stores the versions db_write returned in .claude/board/mirror/state.json. Nothing here publishes, starts the server
or writes a document.

What leaves the Mac is card text only: open cards (not done, not archived, no team note), their state, news, next,
what a parked card waits on and its due time, their findings blocks, and their open asks with the recommendation, the
blocks and the options. No token, no server address, no card id, no transcript, no closed item, and no attached file
(only their number). A paragraph that is only an absolute path goes as its last two parts.

The database holds one document per open card, `cards/<doc id>`, and `copy/board` with the board's title, the time of
the copy and the cards' order. Switched off, every card document is deleted and `copy/board` is `{"off": true}`.

A copy published by version 0.31 or older is one HTML page of card text, with no database. `old_off_page` is the page
that switches such a copy off, as those versions did.
"""

import hashlib
import html
import json
import re
from datetime import datetime, timezone

from snapshot import COLLECTIONS

# The board's order of states (board.html's STATE_ORDER), done left out. A card without a state, or with another
# one, goes with idle, as on the board.
STATE_ORDER = ["you", "running", "blocked", "idle", "parked"]
# A block whose whole text is one absolute path: a phone cannot open it, so the copy shows its last two parts.
PATH_ONLY = re.compile(r"^(/|~/)\S+$")
# An option that starts with its own letter, such as "A: approve" or "B. later": the list already shows the letter.
OWN_LETTER = re.compile(r"^([A-Z])\s*[:.)]\s+")

BOARD_PATH = "copy/board"
OFF = {"off": True}
# db_write takes at most 50 ops in one call.
MAX_OPS = 50


def read_data(data_dir):
    """Every collection of the board's data folder as a list of documents, each its fields with the id added. A
    missing folder gives an empty list."""
    board = {}
    for name in COLLECTIONS:
        folder = data_dir / name
        files = sorted(folder.glob("*.json")) if folder.is_dir() else []
        board[name] = [dict(doc["data"], id=doc["id"]) for doc in (json.loads(f.read_text(encoding="utf-8")) for f in files)]
    return board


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


def open_asks(card, items):
    """The card's open items that ask the person, in the session's order. Notes the person wrote are not asks."""
    mine = [i for i in items if i.get("stream") == card["id"] and i.get("status") == "open" and i.get("askedBy") != "you"]
    return sorted(mine, key=lambda i: i.get("order") or 0)


def open_cards(board):
    """(card, open asks) for every card that is not done and not archived, in the board's order of states. Within a
    state, parked cards by due time (soonest first, those without a readable due last), other cards with an open ask
    first; then the card updated last; then the session's order. A team note's card (one with `team`: an incoming or
    taken note, a tracking card, a card of answers) is left out, since it holds teammates' words."""
    cards = [c for c in board["streams"] if not c.get("archived") and c.get("state") != "done" and "team" not in c]

    def place(card):
        due = parse_time(card.get("due"))
        in_group = (due is None, due.timestamp() if due else 0) if group_of(card) == "parked" else (not open_asks(card, board["items"]), 0)
        updated = parse_time(card.get("updatedAt"))
        latest_first = -updated.timestamp() if updated else 0
        return (STATE_ORDER.index(group_of(card)), in_group, latest_first, card.get("order") or 0)
    return [(card, open_asks(card, board["items"])) for card in sorted(cards, key=place)]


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


def option_text(option, index):
    """The option's text without a leading letter of its own, when that letter is the one the list shows for it."""
    value = str(option)
    own = OWN_LETTER.match(value)
    return value[own.end():] if own and own.group(1) == chr(ord("A") + index) else value


def ask_doc(item):
    """One open item as the copy shows it. The page numbers the asks and letters the options."""
    ask = {"title": text(item.get("title", ""))}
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
    return ask


def card_label(card):
    """W<no>, or W<no>.<sub> for a result card numbered under its recurring card. "" for a card without a number."""
    number, sub = card.get("no"), card.get("sub")
    if not isinstance(number, int) or isinstance(number, bool):
        return ""
    return "W" + str(number) + ("." + str(sub) if isinstance(sub, int) and not isinstance(sub, bool) else "")


def card_doc(card, asks):
    """One open card as its database document."""
    state = group_of(card)
    doc = {"label": card_label(card), "title": text(card.get("title") or "Untitled card"), "state": state}
    if card.get("news"):
        doc["news"] = text(card["news"])
    if card.get("next"):
        doc["next"] = text(card["next"])
    if state == "parked" and (card.get("waitingOn") or card.get("due")):
        due = parse_time(card.get("due"))
        due_text = utc_text(due) if due else text(card.get("due") or "not set")
        doc["waiting"] = "Waiting on " + text(card.get("waitingOn") or "nothing named") + ". Due " + due_text + "."
    doc["blocks"] = copy_blocks(card.get("blocks"))
    doc["asks"] = [ask_doc(item) for item in asks]
    return doc


def doc_id(card):
    """The card's document id: a hash of its id, so the card's own id never leaves the Mac."""
    return "c" + hashlib.sha256(str(card["id"]).encode("utf-8")).hexdigest()[:20]


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def wanted_docs(data_dir):
    """(path to data of every card document the copy should hold, copy/board without its time, cards, asks)."""
    board = read_data(data_dir)
    shown = open_cards(board)
    docs = {"cards/" + doc_id(card): card_doc(card, asks) for card, asks in shown}
    asks = sum(len(asks) for _, asks in shown)
    head = {"title": board_title(board), "order": [path.split("/", 1)[1] for path in docs], "cards": len(shown), "asks": asks}
    return docs, head, len(shown), asks


def plan(data_dir, known, now, off=False):
    """The writes that bring the copy from what `known` says it holds (path to {hash, version}) to the board as it is,
    or with off to the switched-off copy. Returns (ops, cards, asks). Each op is db_write's {op, path, data, ifVersion}
    with the hash of its data added. Deletes first, then the card documents, then copy/board last, rewritten whenever
    anything else changes so its time says when the copy was written. A changed card is written with set pinned to
    its version, which replaces the whole document, so a field the card dropped does not stay on the copy."""
    if off:
        docs, head, cards, asks = {}, dict(OFF), 0, 0
    else:
        docs, head, cards, asks = wanted_docs(data_dir)
    ops = []
    for path in sorted(known):
        if path != BOARD_PATH and path not in docs:
            ops.append({"op": "delete", "path": path, "ifVersion": known[path]["version"]})
    for path, data in docs.items():
        ops += write_op(path, data, digest(data), known.get(path))
    head_hash = digest(head)
    if ops or (known.get(BOARD_PATH) or {}).get("hash") != head_hash:
        data = head if off else dict(head, copiedAt=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        ops += write_op(BOARD_PATH, data, head_hash, known.get(BOARD_PATH), always=True)
    return ops, cards, asks


def write_op(path, data, data_hash, entry, always=False):
    """A set for a document the copy does not hold yet, a set pinned to its version for one that changed (or with
    always, for one that did not), else no op."""
    if entry is None:
        return [{"op": "set", "path": path, "data": data, "hash": data_hash}]
    if always or entry.get("hash") != data_hash:
        return [{"op": "set", "path": path, "data": data, "ifVersion": entry["version"], "hash": data_hash}]
    return []


def split(ops):
    """The ops in plans of at most MAX_OPS each, in order, so copy/board is in the last one."""
    return [ops[start:start + MAX_OPS] for start in range(0, len(ops), MAX_OPS)]


def without_hash(op):
    return {key: value for key, value in op.items() if key != "hash"}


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
        else:
            docs[op["path"]] = {"hash": op["hash"], "version": answer["version"]}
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
