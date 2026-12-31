"""The words of a tracking card: what the person's note to teammates waits for, and how it ended. Pure functions over the
card's `team`: `to` [{id, name}], `status` {member id: {name, taken, answered, done, left, answer, endedAt}}, `fyi`, `all`,
and `expects`, what ends the wait: "answer" (a reply is enough), "done" (they mark it done, also when absent) or "read"
(they saw it: the note is an FYI). And what an ask's draft of a note says of its receivers, with what `check` finds on it.

Since 0.55.0 a note that waits makes no tracking card. The card it was sent from has an item `reply-<note id>`, askedBy "team",
with `note`: {ids: the notes this wait is about, to, all, status {member id: {name, taken, answered, done, left, takenAt}}, expects
"answer" or "done", title: the note's first line, sentAt, lastSign, onItsWay, stopped, quiet, refused, teamLeft, before}. Its status is
"waiting" while nobody answered, and "open" once there is something for the person: an answer, three days without one, or a note that
was not sent. The page has the words of the line (board.html waitLine)."""

import re
from datetime import timedelta

EXPECTS = ("answer", "done", "read")
ON_ITS_WAY = "On its way: the hub has not taken it yet"
SENT = "Sent, not opened yet"
NOT_SENT = "Not sent: "


RE = "Re: "
PARAGRAPHS_MAX = 199  # with the heading, the 200 blocks a hub takes on a shared card


def first_line(text, limit=80):
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def item_title(text):
    """The title of a received note's item."""
    return first_line(text, 90)


def taken_card(card, note_item):
    """The fields a taken note's card gets from its note, so the card says what it is about once the note item is closed:
    blocks (the Summary tab) with the sender, the time and the note's paragraphs, a summary, news and next. A field the card
    already has is kept. The store stamps `blocksAt` when blocks are written. A hub takes at most 200 blocks on a shared
    card, so paragraphs past PARAGRAPHS_MAX join the last one."""
    note = note_item or {}
    text = "\n\n".join(block["v"] for block in note.get("blocks") or [] if isinstance(block, dict) and isinstance(block.get("v"), str))
    if not text.strip():
        return {}
    sender = str((note.get("by") or {}).get("name") or "a teammate")
    sent = str(note.get("at") or "")
    heading = "Note from " + sender + (", " + sent[5:10] + " " + sent[11:16] + " UTC" if len(sent) >= 16 else "")
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if len(paragraphs) > PARAGRAPHS_MAX:
        paragraphs = paragraphs[:PARAGRAPHS_MAX - 1] + ["\n\n".join(paragraphs[PARAGRAPHS_MAX - 1:])]
    fields = {  # `theirs`: a block of the sender's words, which no agent sees before the person passed them on (board_passed.py)
        "blocks": [{"t": "h", "v": heading}] + [{"t": "p", "v": part, "theirs": True} for part in paragraphs],
        "summary": sender + "'s note: " + first_line(text, 200),
        "news": "Made from " + sender + "'s note.",
        "next": "Read " + sender + "'s note in Summary and decide what to do with it.",
    }
    return {key: value for key, value in fields.items() if not card.get(key)}


def answer_text(title, text):
    """An answer to an FYI note, which goes out as an FYI note of its own: it names the note by its title."""
    return RE + first_line(title) + "\n\n" + text


def answered_words(title, text):
    """The words of a note that answers the FYI note of this title, as answer_text of any version since 0.43.0 wrote it, else
    None."""
    head = answer_text(title, "")
    return text[len(head):] if text.startswith(head) and text[len(head):].strip() else None


FURTHER = re.compile(re.escape(RE) + r"[^\n]*\n\s*\n(?=.*\S)", re.DOTALL)


def further_words(text):
    """The words of a further note of a conversation, without the "Re: <title>" that every board puts before them for the older ones (answer_text)."""
    head = FURTHER.match(text)
    return text[head.end():] if head else text


def replies_of(item):
    """The teammates' replies an open item holds, oldest first, each {id, by: {id, name}, at, text, title}, its id
    the line's in the chat. One from before 0.45.0 holds
    one reply, as its own fields. A wait whose ask is the board's own holds none."""
    if not item or item.get("status") != "open" or not item.get("by"):
        return []
    text = next((str(block.get("v") or "") for block in item.get("blocks") or [] if isinstance(block, dict)), "")
    return item.get("replies") or [{"by": item.get("by"), "at": item.get("at"), "text": text, "title": item.get("title")}]


def reply_key(reply):
    """What the page calls a reply it shows (board.html replyKeys). The hub's times are whole seconds, so two can share one."""
    return reply.get("id") or str(reply.get("at")) + " " + str((reply.get("by") or {}).get("id"))


def not_shown(item, seen):
    """The replies of an item that the page did not show when the person pressed Read. `seen` is the page's list of keys; None
    from a page before 0.45.0, which cannot say."""
    return [] if not isinstance(seen, list) else [reply for reply in replies_of(item) if reply_key(reply) not in seen]


def showing(replies):
    """The fields of an item that shows these replies: one alone, or each under its writer's name and time."""
    last = replies[-1]
    fields = {"replies": replies, "by": last["by"], "at": last["at"]}
    if len(replies) == 1:
        return dict(fields, title=last["title"], blocks=[{"t": "p", "v": last["text"]}])
    who = list(dict.fromkeys(str((one.get("by") or {}).get("name") or "a teammate") for one in replies))
    blocks = []
    for one in replies:
        name, at = str((one.get("by") or {}).get("name") or "A teammate"), str(one.get("at") or "")
        blocks += [{"t": "h", "v": name + (", " + at[5:10] + " " + at[11:16] + " UTC" if len(at) >= 16 else "")}, {"t": "p", "v": one["text"]}]
    return dict(fields, blocks=blocks, title="New from " + and_words(who))


def receivers(to, members, me):
    """(the member ids a draft's `to` names, or "all"; the names in it that are not on the roster). `to` is an id, a list of
    them, or "all"; a name counts too when one member has it. The person's own is no receiver. The page has the same rule
    (board.html receiversOf)."""
    named = [name.strip() for name in (to if isinstance(to, list) else [to]) if isinstance(name, str) and name.strip()]
    if "all" in named:
        return "all", []
    found, strangers = [], []
    for name in named:
        called = [member["id"] for member in members if str(member.get("name") or "").lower() == name.lower()]
        one = name if any(member["id"] == name for member in members) else called[0] if len(called) == 1 else None
        if one is None:
            strangers += [name] if members and name not in strangers else []
        elif one != me and one not in found:
            found.append(one)
    return found, strangers


def drafts_of(item):
    """The notes an ask holds, its `note` blocks in order: {n: its place among them, v, to, sent}. `to` is the block's own, else the
    ask's, and `sent` the record of its going out (the ask's `sentNotes`, each with the `draft` it was made from), or None. A draft
    that was changed since is another one. A record belongs to one note only, since two can have the same words and receivers: to the
    one in its place, else, after a session wrote the blocks again, to the first like it. The page has the same rule (board.html notesOf)."""
    found = []
    for block in item.get("blocks") or []:
        if isinstance(block, dict) and block.get("t") == "note":
            found.append({"n": len(found), "v": str(block.get("v") or ""), "to": block["to"] if block.get("to") is not None else item.get("to"), "sent": None})
    records = [record for record in item.get("sentNotes") or [] if isinstance(record.get("draft"), dict)] if isinstance(item.get("sentNotes"), list) else []
    like = lambda draft, record: draft["sent"] is None and (draft["v"], draft["to"]) == (record["draft"].get("v"), record["draft"].get("to"))
    for in_its_place in (True, False):
        for record in list(records):
            draft = next((draft for draft in found if like(draft, record) and (draft["n"] == record["draft"].get("n") or not in_its_place)), None)
            if draft:
                draft["sent"] = record
                records.remove(record)
    return found


def draft_shown(drafts, shown):
    """The one of an ask's notes that the page showed, {n, v, to}, or None when it is not there any more."""
    same = [draft for draft in drafts if (draft["v"], draft["to"]) == (shown.get("v"), shown.get("to"))]
    return next((draft for draft in same if draft["n"] == shown.get("n")), same[0] if same else None)


def names_someone(to):
    return any(isinstance(name, str) and name.strip() for name in (to if isinstance(to, list) else [to]))


def names_receivers(item):
    """Whether the ask says for whom a note of it is, in its own `to` or in that of a `note` block."""
    return names_someone(item.get("to")) or any(isinstance(block, dict) and block.get("t") == "note" and names_someone(block.get("to")) for block in item.get("blocks") or [])


def has_unsent_receivers(item):
    """Whether a note of the ask that did not go out yet names its receivers. An ask without a note counts by its own `to`."""
    drafts = drafts_of(item)
    return any(names_someone(draft["to"]) for draft in drafts if not draft["sent"]) if drafts else names_someone(item.get("to"))


def without_receivers(item, words):
    """The fields that take the receivers from the ask's notes. The text of each stays, to copy or to address again, under the
    line `words(to)`. A note that went out keeps its `to`, on its block, since its record is found by it (drafts_of)."""
    drafts, blocks = iter(drafts_of(item)), []
    for block in item.get("blocks") or []:
        if isinstance(block, dict) and block.get("t") == "note":
            draft = next(drafts)
            if draft["sent"]:
                block = dict(block, to=draft["to"])
            else:
                if names_someone(draft["to"]):
                    blocks.append({"t": "p", "v": words(draft["to"])})
                block = {key: value for key, value in block.items() if key != "to"}
        blocks.append(block)
    if not drafts_of(item):
        blocks.insert(0, {"t": "p", "v": words(item.get("to"))})
    return {"to": None, "toTeam": None, "blocks": blocks}


SEND_WORDS = re.compile(r"\bsend\b|\b(?:note|reply) (?:to|for)\b", re.IGNORECASE)
WORDS_OF_A_LETTER = 10


def reads_as_a_letter(text):
    """Whether a code block holds words for a person and no commands: one of its first lines is a sentence, with a capital and at
    least ten words, of which four in five are plain words."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    for line in lines[:3]:
        words = [word.strip(".,:;?!()\"'").replace("'", "").replace("\u2019", "").replace("-", "") for word in line.split()]
        if line[0].isupper() and len(words) >= WORDS_OF_A_LETTER and sum(word.isalpha() for word in words) >= 0.8 * len(words):
            return True
    return False


def draft_problem(item, on_team):
    """What is wrong with the note an open ask holds, or "": no receiver, on a team, or a text to send that stands in a code
    block. The second is judged by the title and the text, narrow on purpose: of the 269 asks with code and no note on a real
    board it named 26, and each held a note."""
    blocks = [block for block in item.get("blocks") or [] if isinstance(block, dict)]
    drafts = drafts_of(item)
    if drafts:
        named = all(draft["sent"] or names_someone(draft["to"]) for draft in drafts)
        return "" if named or not on_team else ("holds a note and names no receiver: write `to`, a member's id, a list of them, or \"all\". For someone who is not on the team, "
                                               "write their name: the page then says so, with Copy")
    if SEND_WORDS.search(str(item.get("title") or "")) and any(block.get("t") == "code" and reads_as_a_letter(block.get("v")) for block in blocks):
        return "asks to send a text that stands in a code block: write it as a `note` block, with its receivers in `to`, so that it can go out from the page"
    return ""


# A wait on the card the note was sent from.

WAITING = "waiting"
QUIET_AFTER = timedelta(days=3)  # without a sign of those asked, the person is asked whether to go on waiting


def is_wait(item):
    return item.get("askedBy") == "team" and isinstance(item.get("note"), dict)


def new_wait(card_id, note_id, to, everyone, text, expects, at):
    """The item on the card a note was sent from, while nobody answered it."""
    note = {"ids": [note_id], "to": to, "all": everyone, "expects": "done" if expects == "done" else "answer", "title": item_title(text),
            "sentAt": at, "lastSign": at, "onItsWay": True, "status": {member["id"]: no_sign(member["name"]) for member in to}}
    return waiting_item(card_id, note, at)


def no_sign(name):
    return {"name": name, "taken": False, "answered": False, "done": False}


def waiting_item(card_id, note, at):
    return {"stream": card_id, "kind": "team", "askedBy": "team", "status": WAITING, "title": "Waits on " + wait_names(note), "order": 1, "at": at, "note": note}


def wait_names(note):
    """Whom the wait is on, in words: "Avery", "Avery and Blake", "the team"."""
    names = [member["name"] for member in note.get("to") or []]
    return "the team" if not names else and_words(names)


def and_words(names):
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


def still_owe(note):
    """Those who have not answered the wait. Before the server said who "everyone" is, nobody is known."""
    return [member for member in note.get("to") or [] if not is_over(note, note["status"].get(member["id"]) or {})]


def is_over(note, entry):
    """Whether this person owes no answer any more. After a Write back their entry says itself what it waits for: "answer", or "nothing" when the person only told them."""
    expects = entry.get("expects") or note.get("expects")
    return expects == "nothing" or has_ended(entry, expects)


def goes_on(note):
    """Whether the wait goes on after what is there was read."""
    return not note.get("stopped") and not note.get("teamLeft") and (bool(still_owe(note)) or not note.get("to"))


def has_ended(entry, expects):
    """Whether this recipient owes nothing more. One who left the team, or was removed, owes nothing."""
    if entry.get("done") or entry.get("left"):
        return True
    return bool(entry.get("answered")) if expects == "answer" else bool(entry.get("taken") or entry.get("answered")) if expects == "read" else False


def line_of(entry, expects):
    """Where one recipient stands, as a line of its own on a card with one recipient."""
    name = entry["name"]
    if entry.get("done") and not entry.get("answered"):
        return ("Read by " if expects == "read" else "Marked done by ") + name + ("" if expects == "read" else ", without an answer")
    if entry.get("left") and not entry.get("answered"):
        return name + " left the team"
    if entry.get("answered"):
        return "Answered" + ("" if has_ended(entry, expects) else ", not done yet")
    if entry.get("taken"):
        return "Read by " + name if expects == "read" else "Made a card by " + name + (", not done yet" if expects == "done" else ", no answer yet")
    return SENT


def lines_of(to, status, expects):
    """The card's line, and with several recipients one line for each, the name first."""
    entries = [dict(status.get(member["id"]) or {}, name=member["name"]) for member in to]
    if len(entries) == 1:
        return line_of(entries[0], expects)
    def short(entry):
        words = line_of(entry, expects).replace(" by " + entry["name"], "").replace(entry["name"] + " ", "")
        return entry["name"] + ": " + words[:1].lower() + words[1:]
    return "\n".join(short(entry) for entry in entries)


def ending(entry, expects):
    """How it ended with one recipient, one sentence."""
    name, at = entry["name"], entry.get("endedAt")
    when = " at " + at[11:16] + " UTC" if isinstance(at, str) else ""
    if entry.get("left") and not entry.get("done"):
        return name + " left the team" + ("" if entry.get("answered") else " without an answer") + "."
    if expects == "read":
        return name + " read it" + when + "."
    if not entry.get("done"):
        return name + " answered" + when + "."
    if entry.get("answer"):
        return name + " marked it done" + when + ": " + entry["answer"]
    return name + " marked it done" + when + ", " + ("after an answer." if entry.get("answered") else "without an answer.")


def owing(to, status, data):
    """The recipients the note still waits for."""
    to = to or [{"id": key, "name": value.get("name", key)} for key, value in status.items()]
    return [member for member in to if not has_ended(status.get(member["id"]) or {}, (data.get("team") or {}).get("expects"))]


def still_waits(data):
    """Whether the card of a note the person sent waits for a recipient. Once nobody owes anything it is a card like any other, also when its
    session goes on with it. The page has the same rule (noteWaits)."""
    team = data.get("team") or {}
    return data.get("state") == "blocked" or bool(owing(team.get("to") or [], team.get("status") or {}, data))


def progress(to, status, data):
    """A tracking card's fields that follow its recipients: blocked with where each stands, then done with how it ended. After
    Stop waiting (team.stopped) it is done, whoever still owes."""
    waiting = owing(to, status, data)
    if waiting and (data.get("team") or {}).get("stopped"):
        return {"state": "done", "blocked": None}
    to = to or [{"id": key, "name": value.get("name", key)} for key, value in status.items()]
    expects = (data.get("team") or {}).get("expects")
    fields = {"state": "blocked" if waiting else "done", "blocked": lines_of(to, status, expects) if waiting else None}
    if data.get("blocks"):
        fields["blocks"] = None  # the table of recipients on a card made before 0.43.0
    if not waiting and data.get("state") != "done":
        fields["summary"] = " ".join(ending(dict(status.get(member["id"]) or {}, name=member["name"]), expects) for member in to)
    return fields
