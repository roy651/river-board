"""What a card on a team board shows teammates: its shared form, the checks before it leaves the Mac, and the one
serialization its hash and size limits count. Pure functions, no I/O. board_team.py runs them and syncs the result.

A card is shared when the board shares (see board_team.py) and the card is not excluded (`exclusion`), and its shared
form passes the secret check and the size cap (`verdict`). The shared form keeps the work at a glance and leaves out
what is personal: questions and actions, replies, files, talk lines, pins, reads and note blocks (drafts of messages).
Open asks go as a count; decisions taken as their readable id, title, chosen option and time. A deadline, an area and the
teammate's card a blocked card waits on go only when set (`optional_fields`), and so do the counts of the work on the
card (board_work.counts: commits, lines, reviews and the last test line, never a subject or a path), which the hub
shows to managers only. Its History goes too, the newest lines that have room (`shared_history`).
"""

import base64
import hashlib
import json
import re
from datetime import datetime

import board_history
import board_items

CARD_MAX = 64 * 1024          # bytes of a card's canonical form; the hub refuses more
DECISIONS_MAX = 20
DECISION_TEXT_MAX = 300
BLOCKS_MAX = 200
TITLE_MAX = 500
TEXT_MAX = 4000
NOTE_PLACEHOLDER = "(a draft message, kept on the owner's board)"
TEXT_FIELDS = ("summary", "news", "next", "running", "blocked")
AREA_MAX = 40
HISTORY_BYTES = 16 * 1024     # of the lines of its History that go along
HISTORY_LINES_MAX = 300       # the hub refuses more
WORK_TESTS_MAX = 100  # characters of the last test line in the work counts; the hub refuses more
# Keys the form carries only when the card has a value (0.37.0; work since 0.40.0, history since 0.61.0), so a card without them keeps its
# hash. A hub lists the ones it takes and refuses a card with any other key: board_team.py drops the ones it does not
# list.
OPTIONAL_KEYS = ("deadline", "area", "blockedBy", "work", "history")
DECISION_IDS = "decisionIds"  # the name in the hub's list for a decision's `id`, its readable id (0.41.0)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def canonical(form):
    """The bytes a shared form is hashed and measured by. river_hub.py holds the same lines."""
    return json.dumps(form, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def form_hash(form):
    return hashlib.sha256(canonical(form)).hexdigest()


# Which cards are left out.

def digest_card_id(cards, meta):
    """The digest card, as board_digest.digest_card finds it: the card meta/board.digestCard names, else the first
    card (by id) the server runs. `cards` maps ids to card data."""
    named = (meta or {}).get("digestCard")
    if named in cards:
        return named
    return next((card_id for card_id in sorted(cards) if is_server_card(cards[card_id])), None)


def is_server_card(card):
    return isinstance(card.get("repeat"), dict) and card["repeat"].get("by") == "server"


def is_run_result(card):
    """A card a server run wrote (board_digest.run_card): its `run` stays when the card is moved under or out."""
    return isinstance(card.get("run"), dict)


def is_private(card, visibility):
    """The card's own tick, else the team's default: on a private team a card shares only with private: false."""
    tick = card.get("private")
    if isinstance(tick, bool):
        return tick
    return visibility == "private"


def without_given(card, ticks=True):
    """The card's fields without what the person gave to one team, and to no other: "Share anyway" for what looks like a secret, and a public tick."""
    return {field: value for field, value in card.items() if field != "shareAnyway" and not (ticks and field == "private" and value is False)}


def with_tick(before, card):
    """The card's fields after a write that is not the person's on the page: a private tick stays as it was, with the field that says who put it there, and a public
    one is not taken, since that shares the card on a team whose default is private. Nor is "Share anyway". A card that was no card for the team, a note's or a digest's result, does
    not become one by such a write without a private tick. `before`: the fields it had, {} for a new card."""
    if card.get("shareAnyway") is not None and card["shareAnyway"] != before.get("shareAnyway"):
        card = {field: value for field, value in card.items() if field != "shareAnyway"}
    if any(before.get(field) is not None and card.get(field) is None for field in ("team", "run")):
        card = dict(card, private=True)  # what kept the card at home goes, so its tick does from now on
    if before.get("private") is not True:
        return card if card.get("private") is not False or before.get("private") is False else {field: value for field, value in card.items() if field != "private"}
    kept = {field: before[field] for field in ("private", "privateBy") if field in before}
    return dict({field: value for field, value in card.items() if field != "privateBy"}, **kept)


def private_above(card_id, cards, visibility):
    """The ids of the cards above this one, nearest first, and the nearest of them that is private, or None."""
    above, parent_id = [], cards[card_id].get("parent")
    while isinstance(parent_id, str) and parent_id in cards and parent_id not in above and parent_id != card_id:
        above.append(parent_id)
        parent_id = cards[parent_id].get("parent")
    return above, next((other for other in above if is_private(cards[other], visibility)), None)


def left_open(before, after, visibility):
    """{card id: the private card it was under} for each card that was private through that one alone and would now be shared, since
    the private card was deleted, or is no longer above it. The highest such cards only: those under them stay private through them. Not
    a card the same write ticks, nor one whose private parent was made public: that shares them on purpose."""
    found = {}
    for card_id, card in after.items():
        if card_id not in before or card.get("team") is not None or is_run_result(card) or is_private(card, visibility) or card.get("private") != before[card_id].get("private"):
            continue
        hidden_by = private_above(card_id, before, visibility)[1]
        above, still = private_above(card_id, after, visibility)
        if hidden_by is not None and still is None and hidden_by not in above:
            found[card_id] = hidden_by
    return {card_id: hidden_by for card_id, hidden_by in found.items() if not set(private_above(card_id, after, visibility)[0]) & set(found)}


def exclusion(card_id, cards, meta, visibility):
    """Why the card is not shared, or None. The card itself is left out when archived, a team note card, the digest
    card or private; any ancestor that is private, a team note card or the digest card leaves it out too. An archived
    parent does not. The card meta/board.digestCard names counts as the digest card even when it is gone, as
    board_digest's left_out does, so a deleted digest card's results stay home. A result card the server's run wrote
    (it carries `run`) stays home wherever it is moved, out of the digest card included."""
    digests = {digest_card_id(cards, meta), (meta or {}).get("digestCard")} - {None}
    card = cards.get(card_id)
    if card is None:
        return "deleted"
    if card.get("archived") is True:
        return "archived"
    if card.get("team") is not None:
        return "a team note"
    if card_id in digests:
        return "the digest card"
    if is_run_result(card):
        return "a digest result"
    if is_private(card, visibility):
        return "private"
    seen, parent_id = {card_id}, card.get("parent")
    while isinstance(parent_id, str) and parent_id not in seen:
        if parent_id in digests:
            return "under the digest card"
        parent = cards.get(parent_id)
        if parent is None:
            break
        seen.add(parent_id)
        if parent.get("team") is not None:
            return "under a team note"
        if is_run_result(parent):
            return "under a digest result"
        if is_private(parent, visibility):
            return "private through " + (label_of(parent) or parent_id)
        parent_id = parent.get("parent")
    return None


# The shared form.

def whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def label_of(card):
    no, sub = card.get("no"), card.get("sub")
    if not whole(no):
        return ""
    return "W" + str(no) + ("." + str(sub) if whole(sub) else "")


def cut_text(text, limit):
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def shared_blocks(blocks):
    """The card's blocks as teammates see them: note blocks replaced by a line saying a draft stays on the owner's
    board, a table written as rows of cells turned into head and rows, unknown kinds left out."""
    shared = []
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict):
            continue
        kind = block.get("t")
        if kind in ("p", "h", "code"):
            out = {"t": kind, "v": "" if block.get("v") is None else str(block["v"])}
            if kind == "code" and isinstance(block.get("label"), str):
                out["label"] = block["label"]
        elif kind == "note":
            out = {"t": "p", "v": NOTE_PLACEHOLDER}
        elif kind == "list":
            entries = block.get("v") if isinstance(block.get("v"), list) else []
            out = {"t": "list", "v": [str(entry) for entry in entries if entry is not None]}
        elif kind == "table":
            head, rows = block.get("head"), block.get("rows")
            if head is None and isinstance(block.get("v"), list) and block["v"]:
                head, rows = block["v"][0], block["v"][1:]
            out = {"t": "table", "head": [str(cell) for cell in head if cell is not None] if isinstance(head, list) else [],
                   "rows": [[str(cell) for cell in row] for row in rows if isinstance(row, list)] if isinstance(rows, list) else []}
        else:
            continue
        shared.append(out)
    return shared[:BLOCKS_MAX]


def decision_id(item, card):
    ask = board_items.ask_id(item, card)
    return {"id": ask} if ask else {}


def shared_state(card_id, card, items):
    """The state the team sees: where the card stands for the person (board_items.place). One stored `done` is done for the team, also while its agent answers a
    question on it, or everybody who follows it would hear twice that it is done."""
    place = board_items.place(dict(card, id=card_id), items)
    return place if card.get("state") != "done" and (place in ("you", "running", "parked") or card.get("state") == "you") else card.get("state") or "idle"


def shared_form(card_id, card, items, visibility, whole=False, work=None):
    """The card as the hub keeps it. `items` are the card's own items (each its data), `work` the counts of the work on
    it (board_work.counts) or None. With whole=True no text is cut: the form the secret check reads, so a secret at a
    cut is seen whole."""
    state = shared_state(card_id, card, items)
    items = [item for item in items if not item.get("drive")]  # what an agent the board runs asks, its commands included
    cut = (lambda text, limit: str(text)) if whole else cut_text

    def optional_text(value, limit=TEXT_MAX):
        return cut(value, limit) if isinstance(value, str) and value != "" else None

    parked = card.get("state") == "parked"
    decisions = sorted((item for item in items if item.get("kind") == "decision" and isinstance(item.get("choice"), str) and item["choice"].strip()),
                       key=lambda item: str(item.get("repliedAt") or ""), reverse=True)[:DECISIONS_MAX]
    form = {
        "id": card_id,
        "label": label_of(card),
        "title": cut(card.get("title") or card_id, TITLE_MAX),
        "state": cut(state, 20),
        "due": optional_text(card.get("due"), 40) if parked else None,
        "waitingOn": optional_text(card.get("waitingOn")) if parked else None,
        "recurring": isinstance(card.get("repeat"), dict),
        "updatedAt": optional_text(card.get("updatedAt"), 40),
        "parent": card.get("parent") if isinstance(card.get("parent"), str) else None,
        "blocks": shared_blocks(card.get("blocks")),
        "asks": sum(1 for item in items if item.get("status") == "open"),
        "decisions": [dict({"title": cut(item.get("title") or "", DECISION_TEXT_MAX), "choice": cut(item["choice"], DECISION_TEXT_MAX),
                            "at": optional_text(item.get("repliedAt"), 40)}, **decision_id(item, card)) for item in decisions],
        "private": False,
        "sharedUnder": visibility,
    }
    for field in TEXT_FIELDS:
        form[field] = optional_text(card.get(field))
    form.update(optional_fields(card))
    if work:
        form["work"] = dict(work, tests=cut(work["tests"], WORK_TESTS_MAX) if work.get("tests") else None)
    history = shared_history(card, None if whole else min(HISTORY_BYTES, CARD_MAX - len(canonical(form)) - 200))
    if history:
        form["history"] = history
    return form


def shared_history(card, room):
    """{lines: [{at, text}], earlier} of the card's History: its newest lines that `room` bytes hold, so that a long History never keeps a card from the team, and how
    many older ones stay on the owner's board. With no room given, all of them. None for a card without one, or with no room at all. A line written while the card was
    private is not among them, nor counted (board_private.mark_history)."""
    short = cut_text if room is not None else lambda text, limit: text
    lines, kept = [{"at": short(line["at"], 40), "text": short(line["text"], board_history.LINE_MAX)} for line in board_history.lines_of(card) if not line.get("private")], []
    for line in reversed(lines):
        if room is not None:
            room -= len(canonical(line)) + 1
            if room < 0 or len(kept) == HISTORY_LINES_MAX:
                break
        kept.append(line)
    return {"lines": kept[::-1], "earlier": len(lines) - len(kept)} if kept else None


def for_hub(form, fields):
    """The form with only what the hub takes: `fields` is its list of the optional keys."""
    kept = {key: value for key, value in form.items() if key not in OPTIONAL_KEYS or key in fields}
    if DECISION_IDS not in fields:
        kept["decisions"] = [{key: value for key, value in decision.items() if key != "id"} for decision in form["decisions"]]
    return kept


def is_date(value):
    """A "YYYY-MM-DD" that is a real date."""
    if not (isinstance(value, str) and DATE.fullmatch(value)):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def optional_fields(card):
    """The optional keys that have a value: a deadline that is a date, an area of at most 40 characters, and while
    the card is blocked by a teammate's card, that card as {member, card}. A value the hub would refuse is left out
    (board.py check flags it on the card), so it never stops the whole card from being shared. A Blocked by one of
    the person's own cards has no member and is left out: it is no wait on a teammate."""
    fields = {}
    if is_date(card.get("deadline")):
        fields["deadline"] = card["deadline"]
    area = card.get("area")
    if isinstance(area, str) and area.strip() and len(area.strip()) <= AREA_MAX:
        fields["area"] = area.strip()
    link = card.get("blockedBy")
    if card.get("state") == "blocked" and isinstance(link, dict) and isinstance(link.get("member"), str) and isinstance(link.get("card"), str):
        fields["blockedBy"] = {"member": link["member"], "card": link["card"]}
    return fields


# The secret check. Token characters are [A-Za-z0-9_-]; each pattern needs the start of the text or a non-token
# character before it, and a minimum length, so short ids and prose pass. No entropy rule: boards are full of git
# SHAs and ids. A value after a key, token, secret or password name counts only when it has the shape of a secret
# (`looks_random`): at least 12 characters, two of lower case, upper case and digits, and not words or numbers
# joined by - . _ or /. After "password:" or "password is" 8 characters are enough (`looks_like_password`). A bare IBM
# Cloud key (44 token characters, no prefix) is caught only as an assignment.

BEFORE = r"(?<![A-Za-z0-9_-])"
# The key of a cache or of a repeated request is no secret: cache_key=9f8e..., "idempotency key: run-20...".
NO_CACHE_KEY = r"(?<!cache[ _-])(?<!idempotency[ _-])(?![A-Za-z0-9_-]*(?:cache|idempotency)[_-]?key[\"']?\s*[=:])"
# (name, pattern, the group whose value must look random or None). Findings of the kinds in NEVER_APPROVED cannot be
# shared anyway: they would give teammates a way into this board or the hub.
SECRET_RULES = [
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----"), None),
    ("a GitHub token", re.compile(BEFORE + r"(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_-]{60,})"), None),
    ("a GitLab token", re.compile(BEFORE + r"glpat-[A-Za-z0-9_-]{20,}"), None),
    ("a Slack token", re.compile(BEFORE + r"xox[abprs]-[A-Za-z0-9-]{10,}"), None),
    ("an npm token", re.compile(BEFORE + r"npm_[A-Za-z0-9]{36}(?![A-Za-z0-9])"), None),
    ("a Google OAuth token", re.compile(BEFORE + r"ya29\.[A-Za-z0-9_-]{20,}"), None),
    ("an Anthropic key", re.compile(BEFORE + r"sk-ant-[A-Za-z0-9_-]{32,}"), None),
    ("an API key", re.compile(BEFORE + r"sk-(?:proj-)?([A-Za-z0-9_-]{32,})(?![A-Za-z0-9_-])"), 1),
    ("a Stripe key", re.compile(BEFORE + r"[sr]k_live_[A-Za-z0-9]{24,}"), None),
    ("a Hugging Face token", re.compile(BEFORE + r"hf_[A-Za-z0-9]{34,}"), None),
    ("a Google API key", re.compile(BEFORE + r"AIza[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])"), None),
    ("an AWS key", re.compile(BEFORE + r"(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"), None),
    ("a JWT", re.compile(BEFORE + r"eyJ[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), None),
    ("a river token", re.compile(r"(?i)X-River-Token[\"']?\s*:\s*[\"']?([A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]+)*)"), None),
    ("a Bearer token", re.compile(r"(?<![A-Za-z0-9])[Bb]earer\s+([A-Za-z0-9._~+/=-]{20,})"), 1),
    ("a Basic auth header", re.compile(r"(?<![A-Za-z0-9])Basic\s+([A-Za-z0-9+/]{16,}={0,2})(?![A-Za-z0-9+/=])"), "basic"),
    ("credentials in an address", re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:]+:(?!\d{1,5}@)[^\s/@]+@|https?://[A-Za-z0-9_-]{20,}@"), None),
    ("an invite link", re.compile(r"/join/[A-Za-z0-9_-]{24,}(?:\.[a-z0-9]+)?"), None),  # .open at its end: it opens a team
    ("a key or password", re.compile(r"(?i)(?<![A-Za-z0-9])" + NO_CACHE_KEY + r"[A-Za-z0-9_-]*(?:key|token|secret|password|passwd|pwd)[\"']?\s*[=:]\s*[\"']?([^\s\"',;]+)"), 1),
    ("a key or password", re.compile(r"(?i)(?<![A-Za-z0-9])(?:password|passwd)[\"']?(?:\s*[=:]\s*|\s+is:?\s+)[\"']?([^\s\"',;]{8,})"), "password"),
]
NEVER_APPROVED = {"this board's own token", "a river token", "an invite link"}
PLACEHOLDER = re.compile(r"(?i)^(?:<.*>|\$\{.*\}|x+|\*+|changeme[A-Za-z0-9_.-]*|example[A-Za-z0-9_.-]*)$|^(?-i:\$[A-Z_][A-Z0-9_]*)$|\.\.\.")
WORD = re.compile(r"(?:[a-z]+|[A-Z][a-z]*|[A-Z]+)\d{0,2}|\d+|\d[A-Za-z][a-z]+")
OWN_TOKEN_MIN = 8


def is_placeholder(value):
    return bool(PLACEHOLDER.search(value.strip("\"'`,;)")))


def looks_random(value):
    """True when a value has the shape of a secret rather than of words, numbers or a placeholder."""
    value = value.strip("\"'`,;)")
    if len(value) < 12 or is_placeholder(value):
        return False
    parts = [part for part in re.split(r"[-._/:]", value) if part]
    if len(parts) >= 2 and all(WORD.fullmatch(part) for part in parts):
        return False  # words and numbers joined, such as rotated-2026-11-18 or my-gateway.ai-models
    classes = sum(1 for pattern in ("[a-z]", "[A-Z]", "[0-9]") if re.search(pattern, value))
    return classes >= 2


def looks_like_password(value):
    """True for a word of 8 characters or more that has a letter and a digit or a sign, and is not words and numbers joined."""
    value = value.strip("\"'`,;).!?")
    if len(value) < 8 or is_placeholder(value):
        return False
    parts = [part for part in re.split(r"[-._/:]", value) if part]
    if len(parts) >= 2 and all(WORD.fullmatch(part) for part in parts):
        return False
    return bool(re.search(r"[A-Za-z]", value) and re.search(r"[^A-Za-z._/:-]", value))


def basic_credentials(value):
    """True when a Basic header's value decodes to user:password."""
    try:
        return ":" in base64.b64decode(value + "=" * (-len(value) % 4), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False


def finding_id(kind, matched):
    """A stable name for one finding, so Share anyway approves that finding and no other. Not the text itself."""
    return hashlib.sha256((kind + "\0" + matched).encode("utf-8")).hexdigest()[:16]


def secrets_in(text, own_tokens=()):
    """Every secret the text seems to hold: [(kind, the matched text)]."""
    found = []
    for name, pattern, check in SECRET_RULES:
        for match in pattern.finditer(text):
            if check == "basic" and not basic_credentials(match.group(1)):
                continue
            if isinstance(check, int) and not looks_random(match.group(check)):
                continue
            if check == "password" and not looks_like_password(match.group(1)):
                continue
            if (name, match.group(0)) not in found:  # two rules can find the same words
                found.append((name, match.group(0)))
    for token in own_tokens:
        if isinstance(token, str) and len(token) >= OWN_TOKEN_MIN and token in text:
            found.append(("this board's own token", token))
    return found


def links_in(found):
    """The entries of team_links.json (board_team.TeamLink.kept_links) as the board writes them. Whatever else somebody put there is left out."""
    return {link_id: one for link_id, one in found.items() if isinstance(one, dict) and isinstance(one.get("link"), str) and one.get("kind") in ("invites", "passes")} if isinstance(found, dict) else {}


def link_tokens(found):
    """The secrets in the links of team_links.json: each token, and without the team's id at its end."""
    tokens = [one["link"].rpartition("/join/")[2] for one in links_in(found).values()]
    return [text for token in tokens for text in (token, token.rpartition(".")[0]) if text]


def secret_in(text, own_tokens=()):
    """The kind of the first secret the text seems to hold, or None."""
    found = secrets_in(text, own_tokens)
    return found[0][0] if found else None


def texts(form):
    """(where, text) for every text of a shared form."""
    places = {"p": "a paragraph", "h": "a heading", "code": "a code block", "list": "a list", "table": "a table"}
    yield "the title", form["title"]
    for field in ("state", "due") + TEXT_FIELDS + ("waitingOn",):
        if form.get(field):
            yield "the " + field, form[field]
    for block in form["blocks"]:
        where = places[block["t"]]
        if block["t"] == "list":
            for entry in block["v"]:
                yield where, entry
        elif block["t"] == "table":
            for cell in block["head"] + [cell for row in block["rows"] for cell in row]:
                yield where, cell
        else:
            yield where, block["v"] + ("\n" + block["label"] if block.get("label") else "")
    for decision in form["decisions"]:
        yield "a decision", decision["title"] + "\n" + decision["choice"]
    for line in (form.get("history") or {}).get("lines", []):
        yield "the History", line["text"]
    if (form.get("work") or {}).get("tests"):
        yield "the last test line", form["work"]["tests"]


def findings(form, own_tokens=()):
    """Every finding of the secret check, in the order of the card: [{"id", "reason", "approvable"}], one per
    distinct finding. Run it on the form before its texts are cut (shared_form with whole=True), so a secret that
    a cut would split is still seen whole."""
    found = {}
    for where, text in texts(form):
        for kind, matched in secrets_in(text, own_tokens):
            key = finding_id(kind, matched)
            found.setdefault(key, {"id": key, "reason": "looks like " + kind + " in " + where, "approvable": kind not in NEVER_APPROVED})
    return list(found.values())


def secret_reason(form, own_tokens=()):
    """"looks like a GitHub token in a code block", or None: the first finding."""
    found = findings(form, own_tokens)
    return found[0]["reason"] if found else None


def approved_ids(doc):
    """The findings the person shared anyway (Share anyway writes shareAnyway {at, findings: [ids]})."""
    anyway = doc["data"].get("shareAnyway")
    ids = anyway.get("findings") if isinstance(anyway, dict) else None
    return set(ids) if isinstance(ids, list) else set()


def verdict(doc, form, own_tokens=(), whole_form=None):
    """(status, reason, open findings) for a card's shared form: ("shared", None, []), ("held", "looks like ...",
    findings) or ("too large", "too large (N KB)", []). Share anyway approves the findings it was shown, each by
    its id; any other finding holds the card again, and a finding of a kind in NEVER_APPROVED always holds it."""
    approved = approved_ids(doc)
    still = [found for found in findings(whole_form or form, own_tokens) if not (found["approvable"] and found["id"] in approved)]
    if still:
        return "held", "; ".join(found["reason"] for found in still), still
    size = len(canonical(form))
    if size > CARD_MAX:
        return "too large", "too large (" + str(-(-size // 1024)) + " KB)", []
    return "shared", None, []
