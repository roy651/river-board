"""Saving a knowledge item, and the drawer with the person's knowledge (board_knowledge.py), as the board's page and board.py use them.

"Save as knowledge..." stands beside an answered decision, on a finished card and on a line of the chat, and "New knowledge item..." in the drawer. The person goes through two screens:

1. A title and one sentence. `keep` gives what stands on the card for them, and writes nothing.
2. The rest: kind, scope, text and tags. `begin` checks the two fields and fills in what the board can guess without a model (`guesses`). When a session is there, it is asked for the
   rest in the same moment, in an item it reads like any other of the person's (`keep`). Its answer goes to the page, into the fields the person has not touched.

What was begun lies in a draft of its own (`begun`) until the person saves it or cancels, and nobody is shown it but the page that began it. Then the draft and the question to the session go, and an answer
that comes later finds nothing.

- Only the page keeps, changes or takes away. A session reads, and writes proposals (`draft`), which lie in the drawer until the person saves or deletes them.
- A teammate's words go in only when the person passed them on (board_passed.py), and the entry says whose they are.
"""

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_doctor
import board_git
import board_knowledge
import board_notes
import board_passed
import board_skills
import board_waits
from board_cards import Refused, is_on_ice, label_of

ONLY_THE_PERSON = "only the person keeps, changes or puts away their knowledge, on the board's page. A session writes a draft: board.py knowledge draft"
KIND_OF = {"decision": "decision", "card": "finding", "line": "finding"}   # what a draft is proposed to be
ASKED = "keep-"                      # before a draft's id: the item that asks a session for its words
HEARD_WITHIN = timedelta(days=1)
MONTHS = "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
# A version (1.4, v3, version 12) or a date (2026-12-28, 12/28, 28 December, December 28, Dec 2026) in the words of an entry.
SOON_WRONG = re.compile(r"\d+\.\d+|(?<![a-z])v\d|(?<![a-z])versions? \d|\d{4}-\d\d|\d{1,2}/\d{1,2}(?!\d)|\d{1,2}(?:st|nd|rd|th)?\.? (?:" + MONTHS + r")(?![a-z])|(?<![a-z])(?:" + MONTHS + r")\.? \d", re.I)
A_SESSION = "a session"              # `fromItem` of a draft that a session wrote on its own, so that it is not taken for the card's
SHORT = ("name", "title", "description", "tags", "kind", "scope", "workspace", "confirmed", "why", "broken", "onIce", "updated", "kept", "hash", "words", "skill", "trueOn", "fromStream", "fromItem", "fromWorkspace", "teamCard", "teamKey", "teamVersion", "teamFrom")
TODO = ("The person keeps this for later sessions. The title and the sentence are theirs, so leave them. Fill in the rest: the kind, which is rule (what you must always or never do), decision, recipe (steps) or finding (what is true), "
        "the scope, which is workspace (this project) or me (everywhere), tags, those in use first, and the text: what helps the next time, such as why, an example or the steps, short, and nothing that `sentence` says already. "
        "Run at once, since they may be looking at it: {command} . The command closes this item. What they filled in themselves stays theirs. Do not tell them about it, and write no line on a card.")
RULE_WORDS = re.compile(r"(?:always|never|do not|don.t|only ever)(?![a-z])", re.I)      # how the sentence of a rule begins
RECIPE_WORDS = re.compile(r"(?:how to|how we|steps to)(?![a-z])", re.I)
BY_A_SESSION = ("kind", "scope", "text", "tags")     # what a session fills in of an entry that the person began
GUESSED_TAGS = 5
BEGUN_FOR = timedelta(days=1)        # what was begun in a window that was closed without a word goes after that


# What the drawer shows.

def short(entry, project, held=None):
    return dict({field: entry[field] for field in SHORT}, here=board_knowledge.holds_in(entry, project), hasText=bool(entry["text"]), soonOld=bool(SOON_WRONG.search(" ".join([entry["title"], entry["description"], entry["text"]]))), **as_skill(entry, project, held))


def as_skill(entry, project, held=None):
    """What the page shows of a recipe's copies (board_skills.py): `copies`, and the folders in which something else has its name, for each scope, whether the tick is on or not."""
    copies = board_skills.copies_of(entry, held)
    if entry["kind"] != "recipe":
        return {"copies": copies} if copies else {}   # it was a recipe, and somebody had changed its skill
    taken = lambda scope, workspace: [one["folder"] for one in board_skills.copies_of(dict(entry, scope=scope, workspace=workspace, skill="yes", onIce="", broken=False), held) if one["state"] == "taken" and not one.get("stray")]
    return {"copies": copies, "command": entry["name"] in board_skills.COMMANDS, "taken": {"me": taken("me", ""), "workspace": taken("workspace", board_knowledge.workspace_of(project))}}


def listing(project):
    """The drawer: every entry without its text, the drafts of this workspace, the tags in use, and how full the rules are."""
    set_aside_damaged()
    entries = board_knowledge.listing()
    board_skills.tidy(project, entries)
    given, left = board_knowledge.fitting(board_knowledge.rules_of(entries, project))
    held, here = board_skills.record(entries), board_knowledge.workspace_of(project)
    skills = {"me": board_skills.places("me", ""), "workspace": board_skills.places("workspace", here), "git": board_git.in_repository(project), "orphans": board_skills.orphans(entries, held)}
    drafts = drafts_here(project)
    return {"entries": [short(entry, project, held) for entry in entries], "skills": skills, "drafts": [draft for draft in drafts if not draft.get("begun")], "begun": [draft for draft in drafts if draft.get("begun")], "damaged": board_knowledge.damaged()[:1] if any(entry["why"] == "lost" for entry in entries) else [], "tags": tags_in_use(entries), "workspace": board_knowledge.workspace_of(project),
            "rules": {"count": len(given), "percent": board_knowledge.percent_of(given), "left": [rule["name"] for rule in left]}}


def set_aside_damaged():
    try:
        with board_knowledge.locked():
            board_knowledge.set_aside_damaged()
    except (OSError, Refused):
        pass   # what is kept is shown all the same, and the next write says what is wrong


def drafts_here(project):
    """The drafts of this workspace, and those of a folder that is not there any more, since it was moved or renamed: with `gone`, its path."""
    here = board_knowledge.workspace_of(project)
    return [draft if draft.get("workspace") == here else dict(draft, gone=draft.get("workspace")) for draft in board_knowledge.drafts()
            if draft.get("workspace") == here or not os.path.isdir(str(draft.get("workspace")))]


def tags_in_use(entries):
    """The tags of the entries, the ones used most first."""
    count = {}
    for entry in entries:
        for tag in entry["tags"]:
            count[tag] = count.get(tag, 0) + 1
    return sorted(count, key=lambda tag: (-count[tag], tag))


def one(name, project):
    """An entry whole, with its older versions: those whose words are others."""
    set_aside_damaged()
    entry = board_knowledge.read(name)
    older = [version for version in board_knowledge.versions(name) if any(version[field] != entry[field] for field in board_knowledge.WRITTEN)]
    return {"entry": dict(entry, here=board_knowledge.holds_in(entry, project), **as_skill(entry, project)), "versions": [{field: version[field] for field in ("n", "hash", "title", "description", "tags", "kind", "scope", "text", "updated", "onIce")} for version in older]}


def asked_for(project, query):
    if query.get("name"):
        return one(query["name"], project)
    if query.get("find") is not None:
        return {"entries": [short(entry, project) for entry in board_knowledge.find([entry for entry in board_knowledge.listing() if for_sessions(entry, project)], query["find"])]}
    return listing(project)


def for_sessions(entry, project):
    """Whether a session is shown this entry: one that is for this workspace, not on ice, and whose words the person said yes to."""
    return entry["confirmed"] and not entry["onIce"] and board_knowledge.holds_in(entry, project)


# What the page and a session do.

def act(server, body, person):
    """`person`: the request comes from the page."""
    try:
        return done(server, body, person)
    except OSError as error:
        raise Refused(500, "your knowledge could not be written: " + (error.strerror or type(error).__name__) + ". It is as it was before")


def done(server, body, person):
    action, store, project, tokens = body.get("action"), server.store, server.project, server.team.own_tokens
    if action == "draft":
        answer = draft(store, project, body, person, tokens)
    elif not person:
        raise Refused(403, ONLY_THE_PERSON)
    elif action == "keep":
        answer = keep(store, project, body, tokens)
    elif action == "begin":
        answer = begin(store, project, body, tokens)
    elif action == "save":
        answer = save(store, project, body, tokens)
    elif action in ("ice", "unice"):
        entry = board_knowledge.lay_on_ice(body.get("name"), body.get("base"), action == "ice", project)
        answer = {"entry": entry, "problems": settled(entry["name"])}
    elif action == "drop":
        drop(store, body.get("draft"))
        answer = {}
    elif action == "delete":
        board_skills.mend()
        board_knowledge.delete(body.get("name"), body.get("base"))
        answer = {"problems": settled(body["name"])}
    elif action == "true":
        answer = {"entry": board_knowledge.still_true(body.get("name"), body.get("base"))}
    elif action == "putback":
        answer = board_skills.put_back(body)
    elif action == "takeover":
        answer = take_over(project, body, tokens)
    else:
        raise Refused(400, "action is keep, begin, draft, save, drop, ice, unice, delete, true, putback or takeover")
    store.tell_pages("knowledge", {})
    return answer


def save(store, project, body, tokens):
    """The yes. The draft it was made from goes, once the entry is there. `begun`: the page began it (`begin`), and the words are those that stood there, whatever a session wrote
    meanwhile, also when the draft is gone. Pressed again for the same draft, it answers with the entry that is there. `version` names the proposal that the page showed: a yes to
    another one counts for nothing."""
    held, begun, fields = held_draft(body["draft"]) if body.get("draft") else {}, body.get("begun") is True, body.get("fields") or {}
    if begun:
        kept = saved_from(body.get("draft"))
        if kept:
            if not board_knowledge.same_words(kept, board_knowledge.checked(fields, tokens)):
                raise Refused(409, already(kept) + ", with other words. Change them there")
            return {"entry": kept, "problems": []}
        source = dict(held["source"] if held else start_of(store, project, body)[1], fromDraft=body.get("draft") or "")
        refuse_twice(source)
        held = dict(held or {"id": body.get("draft")}, source=source, entry="")
    elif held is None:
        raise Refused(409, "This proposal was saved or deleted in another window")
    elif held and body.get("version") != held.get("version"):
        raise Refused(409, "This proposal changed a moment ago. Look at it again")
    name = None if begun else body.get("name") or held.get("entry")
    avoid = board_skills.names_taken(fields.get("scope"), board_knowledge.workspace_of(project)) if fields.get("skill") and not name else ()
    entry = board_knowledge.save(fields, project, name=name, base=body.get("base"), source=held.get("source") or {"fromBy": "you", "fromDate": board_knowledge.now_text()[:10], "fromWorkspace": board_knowledge.workspace_of(project)}, own_tokens=tokens,
                                 elsewhere=body.get("elsewhere") is True, avoid=avoid, never=board_skills.COMMANDS if fields.get("kind") == "recipe" else (), check=board_skills.refuse_commands)
    problems = settled(entry["name"], also=(held.get("copy"),) if held.get("copy") else ())
    if held.get("id"):
        drop(store, held["id"])
    return {"entry": entry, "problems": problems}


def settled(name, also=()):
    """The copies of the recipe after a press on it. The entry is kept already, so whatever goes wrong here is said beside that."""
    try:
        return board_skills.settle(name, also)
    except (OSError, Refused) as error:
        return ["The skills of your agents were not brought up to date: " + board_skills.reason(error) + "."]


def take_over(project, body, tokens):
    """What somebody wrote in a copy of a recipe, as other words for it. It is a draft: the person says yes to it like to any other. With the yes the board's file may take the place
    of the one it was made from (`copy`, its hash)."""
    with board_knowledge.locked():
        entry = board_knowledge.read(body.get("name"))
        copy = board_skills.one_copy(entry, body)
        if copy["state"] != "changed":
            raise Refused(409, "Nobody changed this copy")
        begun = next((draft for draft in board_knowledge.drafts(project) if (draft.get("entry"), draft.get("copy")) == (entry["name"], copy["hash"])), None)
        if begun:
            return {"draft": begun}
        words = board_skills.words_in(entry["name"], board_knowledge.read_words(Path(copy["path"])))
        fields = board_knowledge.checked(dict({field: entry[field] for field in board_knowledge.WRITTEN}, **words), tokens)
        source = {"fromBy": "the changed file in " + copy["folder"], "fromDate": board_knowledge.now_text()[:10], "fromWorkspace": board_knowledge.workspace_of(project), "fromCard": "", "fromStream": "", "fromItem": A_SESSION, "fromWords": entry["fromWords"]}
        draft = {"id": board_knowledge.new_id(), "workspace": source["fromWorkspace"], "at": board_knowledge.now_text(), "entry": entry["name"], "base": entry["hash"], "asked": "", "written": True, "fields": fields, "source": source, "copy": copy["hash"]}
        return {"draft": board_knowledge.write_draft(draft, tokens)}


def keep(store, project, body, tokens):
    """A new item: the title and the sentence for the first screen, from what stands on the card, {card, item or line}. Nothing is written."""
    fields, source = start_of(store, project, body)
    board_knowledge.refuse_secret(fields, tokens)
    return {"start": {"title": fields["title"], "description": fields["description"], "source": source}}


def start_of(store, project, body):
    """The fields and where they come from. Without a card: a new entry, from nothing."""
    if not body.get("card"):
        return ({"title": "", "description": "", "text": "", "tags": [], "kind": "finding", "scope": "workspace"},
                {"fromCard": "", "fromStream": "", "fromItem": "", "fromBy": "you", "fromDate": board_knowledge.now_text()[:10], "fromWorkspace": board_knowledge.workspace_of(project), "fromWords": ""})
    with store.lock:
        fields, source = source_of(store, body)
    return fields, dict(source, fromWorkspace=board_knowledge.workspace_of(project))


def begin(store, project, body, tokens):
    """Next: the person wrote title and sentence. What they wrote is checked, the board guesses the rest, and a session is asked for it. `draft`: they went back and pressed Next again.
    With the same words nobody is asked twice. With others it begins anew, since what a session wrote was for the words before, and its late answer finds nothing. {gone} when that draft
    is not there any more. `rest`: what stands on the second screen already, from a proposal that is gone. Then there is nothing to ask."""
    given = body.get("fields") or {}
    title, sentence = str(given.get("title") or "").strip(), given.get("description")
    words = {"title": board_knowledge.one_line(title, "the title", board_knowledge.TITLE_MAX) if title else "", "description": board_knowledge.one_line(sentence, "the sentence", board_knowledge.SENTENCE_MAX)}
    board_knowledge.refuse_secret(words, tokens)
    before = held_draft(body["draft"]) if body.get("draft") else None
    if body.get("draft") and before is None:
        refuse_saved(body["draft"])
        return {"gone": True}
    if before and (not before.get("begun") or all(before["fields"][field] == value for field, value in words.items())):
        return {"draft": before}      # a session's proposal stays as it wrote it until the person saves
    fields, source = start_of(store, project, body)
    refuse_twice(source)
    drop_forgotten(store, project)
    rest = {field: value for field, value in (body.get("rest") or {}).items() if field in BY_A_SESSION}
    asked, listens = ("", False) if rest else agent_there(store, source["fromStream"])
    fields = dict(fields, **words)
    fields.update(rest or guesses(fields, fields["kind"] if source["fromStream"] else "", body.get("kind")))
    fields["text"] = "" if fields["text"] == fields["description"] else fields["text"]
    draft = {"id": board_knowledge.new_id(), "workspace": source["fromWorkspace"], "at": board_knowledge.now_text(), "fields": board_knowledge.checked(fields, tokens), "source": source, "entry": "", "asked": asked, "listens": listens, "own": bool(rest), "written": False, "begun": True}
    with board_knowledge.locked():
        draft = board_knowledge.write_draft(draft, tokens)
    if before:
        drop(store, before["id"])
    if asked:
        ask_the_agent(store, draft)
    return {"draft": draft}


def held_draft(draft_id):
    """The draft, or None when it is gone."""
    try:
        return board_knowledge.read_draft(draft_id)
    except Refused:
        return None


def saved_from(draft_id):
    """The entry that a Save made of this draft: its answer may not have reached the page, or another window with the same draft was first."""
    return next((entry for entry in board_knowledge.listing() if entry["fromDraft"] == draft_id), None)


def refuse_saved(draft_id):
    kept = saved_from(draft_id)
    if kept:
        raise Refused(409, already(kept))


def already(entry):
    return "This is saved already, as \u201c" + (entry["title"] or entry["description"]) + "\u201d. You find it in the drawer"


def guesses(fields, kind, chosen=None):
    """What the board can say without a model: the kind, by its first words, else by where it comes from (`kind`), and the tags in use whose words stand in it. `chosen`: the kind
    that the drawer showed when the person pressed New entry."""
    first = fields["description"] or fields["title"]
    by_words = "rule" if RULE_WORDS.match(first) else "recipe" if RECIPE_WORDS.match(first) or RECIPE_WORDS.match(fields["title"]) else ""
    words = set(re.findall(r"\w+", board_knowledge.fold(" ".join([fields["title"], fields["description"], fields["text"]]))))
    tags = [tag for tag in tags_in_use(board_knowledge.listing()) if set(re.findall(r"\w+", board_knowledge.fold(tag))) <= words]
    return {"kind": chosen if chosen in board_knowledge.KINDS else by_words or kind or "finding", "tags": tags[:GUESSED_TAGS]}


def refuse_twice(source):
    """The same decision, card or line is kept once: another window may have saved it meanwhile."""
    same = lambda entry: (entry["fromWorkspace"], entry["fromStream"], entry["fromItem"]) == (source["fromWorkspace"], source["fromStream"], source["fromItem"])
    kept = next((entry for entry in board_knowledge.listing() if same(entry)), None) if source.get("fromStream") and source.get("fromItem") != A_SESSION else None
    if kept:
        raise Refused(409, already(kept))


def drop_forgotten(store, project):
    """What was begun in a window that is gone, or whose Cancel did not get here."""
    oldest = board_knowledge.iso(datetime.now(timezone.utc) - BEGUN_FOR)
    for draft in board_knowledge.drafts(project):
        if draft.get("begun") and str(draft.get("at")) < oldest:
            drop(store, draft["id"])


def drop(store, draft_id):
    """Cancel, or Delete on a proposal: nothing of it stays, and no session is asked any more."""
    board_knowledge.drop_draft(draft_id)
    no_longer_asked(store, draft_id)


def agent_there(store, card_id):
    """(the name of the agent whose session has this card, else of the home session, when it can be asked, else "", whether it hears of it now). It is asked as with any other reply of the person: a session that works now, or
    one without a waiter, reads it with its next wake or prompt. Nobody is there when the session was not heard of for a day, or when its commands cannot reach
    the board."""
    session = store.get("streams", card_id)["data"].get("owner") or store.home_session() if card_id else store.home_session()
    if not card_id and session in store.driver.driven_names():
        return "", False   # the board starts a turn for a card only
    sid, record = store.driver.newest_record(session)
    if session in store.waiting_sessions() or is_heard(store, session, sid, record):
        adapter = agent.AGENTS.get(record.get("agent")) or agent.current()
    else:
        adapter = None
    driven = session in store.driver.driven_names()
    if driven:
        adapter = store.driver.adapter_of(session) or adapter
    if not adapter or not getattr(adapter, "SHELL_REACHES_BOARD", True):
        return "", False
    return adapter.SHORT_NAME, driven or session in store.waiting_sessions()


def is_heard(store, session, sid, record):
    times = [store.heard().get(session)] + (store.heard_times(sid, record) if sid else [])
    newest = max((moment for moment in map(board_doctor.parse_time, filter(None, times)) if moment), default=None)
    return newest is not None and newest > datetime.now(timezone.utc) - HEARD_WITHIN


def no_longer_asked(store, draft_id):
    """The question to the session goes, also one it has read: its answer finds no draft any more."""
    with store.lock:
        if store.get("items", ASKED + str(draft_id)):
            store.write([{"op": "delete", "collection": "items", "doc_id": ASKED + draft_id}])


def ask_the_agent(store, draft):
    """An item on the card, or without a card one for the home session (board.waiting_replies). No line in a chat, since the person may still cancel."""
    at, fields = board_waits.now_text(), draft["fields"]
    title = "Save as knowledge: " + (fields["title"] or fields["description"])
    item = {"kind": "question", "askedBy": "you", "title": board_notes.first_line(title, 90), "reply": title, "status": "answered", "order": board_waits.order_now(), "repliedAt": at,
            "keep": {"draft": draft["id"], "title": fields["title"], "sentence": fields["description"], "text": fields["text"]}, **({"stream": draft["source"]["fromStream"]} if draft["source"]["fromStream"] else {})}
    store.write([{"op": "set", "collection": "items", "doc_id": ASKED + draft["id"], "data": item}])


def answered(store, draft_id):
    with store.lock:
        if store.get("items", ASKED + draft_id):
            store.write([{"op": "update", "collection": "items", "doc_id": ASKED + draft_id, "data": {"status": "closed", "seenAt": board_waits.now_text()}}])


def wake_fields(keep, command):
    """What a session is told beside such an item (board.print_wake). `keep`: the item's own field."""
    tags = tags_in_use(board_knowledge.listing())[:40]
    command = command + " knowledge draft --draft " + str(keep.get("draft")) + ' --kind <kind> --scope <me or workspace> --tags "a, b" --text "..."'
    return {"keep": {field: keep.get(field) or "" for field in ("title", "sentence", "text")}, "tagsInUse": tags, "todo": TODO.replace("{command}", command)}


def draft(store, project, body, person, tokens):
    """What a session proposes: the rest for what the person began (`draft`), a new entry, or other words for one (`entry`). What it leaves out stays as it is."""
    given = {field: value for field, value in (body.get("fields") or {}).items() if field in board_knowledge.WRITTEN and value is not None}
    with board_knowledge.locked():
        if body.get("draft"):
            held = board_knowledge.read_draft(body["draft"])
            if held.get("begun"):
                given = {field: value for field, value in given.items() if field in BY_A_SESSION}
                if body.get("entry") or not given:
                    raise Refused(400, "Title and sentence are the person's, and it is a new entry of theirs. Give only --kind, --scope, --tags and --text")
                held.update(filled=sorted(set(held.get("filled") or []) | set(given)), by=body.get("agent") if isinstance(body.get("agent"), str) else "")
        else:
            held = {"id": board_knowledge.new_id(), "workspace": board_knowledge.workspace_of(project), "at": board_knowledge.now_text(), "entry": "", "asked": "",
                    "fields": {"title": "", "description": "", "text": "", "tags": [], "kind": "finding", "scope": "workspace"}, "source": session_source(store, project, body)}
            if len(board_knowledge.drafts(project)) >= board_knowledge.DRAFTS_MAX:
                raise Refused(409, "There are " + str(board_knowledge.DRAFTS_MAX) + " proposals that the person has not looked at. Write no more of them now")
        if body.get("entry"):
            entry = board_knowledge.read(body["entry"])
            held.update(entry=entry["name"], base=entry["hash"], fields={field: entry[field] for field in board_knowledge.WRITTEN})
        fields = board_knowledge.checked(dict(held["fields"], **given), tokens)
        held.update(fields=fields, written=True)
        held = board_knowledge.write_draft(held, tokens)
    if held.get("begun"):
        answered(store, held["id"])
    return {"draft": held}


# Where the words come from.

def session_source(store, project, body):
    source = {"fromBy": body.get("agent") if isinstance(body.get("agent"), str) else "a session", "fromDate": board_knowledge.now_text()[:10], "fromWorkspace": board_knowledge.workspace_of(project), "fromCard": "", "fromStream": "", "fromItem": A_SESSION, "fromWords": ""}
    if body.get("card"):
        with store.lock:
            card = board_waits.card_named(store.docs["streams"], body["card"])
            source.update(fromCard=label_of(card["data"]) or "", fromStream=card["id"], fromWords=teammates_on(store, card["id"]))
    return source


def source_of(store, body):
    """The fields of a draft and where they come from, for what the person pressed on. A teammate's words are read as an agent sees them, so that none goes
    in that was not passed on. The caller holds the store's lock."""
    card = board_waits.card_named(store.docs["streams"], body.get("card"))
    view, seen = board_passed.View(store.docs), None
    source = {"fromCard": label_of(card["data"]) or "", "fromStream": card["id"], "fromItem": "", "fromBy": "you", "fromDate": board_knowledge.now_text()[:10], "fromWords": teammates_on(store, card["id"])}
    if body.get("item"):
        what, doc = "decision", store.get("items", body["item"])
        if doc is None or doc["data"].get("stream") != card["id"] or not is_decided(doc["data"]):
            raise Refused(404, "this is no answered decision of this card any more")
        seen, day = view.see("items", doc["id"], doc["data"]), doc["data"].get("repliedAt")
        title, text = seen.get("title"), decision_text(seen)
    elif body.get("line"):
        what, doc = "line", store.get("talk", body["line"])
        if doc is None or doc["data"].get("stream") != card["id"]:
            raise Refused(404, "this line is not on the card any more")
        seen, day = view.see("talk", doc["id"], doc["data"]), doc["data"].get("at")
        if seen is not doc["data"]:
            raise Refused(409, "These words of " + board_passed.name_of(doc["data"].get("by")) + "'s are with you alone. Send them to your agent first, then keep them")
        if not is_keepable(doc["data"]):
            raise Refused(409, "this line holds nothing to keep")
        title, text = board_notes.first_line(str(seen["text"]), board_knowledge.TITLE_MAX), str(seen["text"])
        source["fromBy"] = {"claude": "a session", "team": board_passed.name_of(doc["data"].get("by"))}.get(doc["data"].get("who"), "you")   # as the page names the writer of a line
        source["fromWords"] = source["fromBy"] if doc["data"].get("who") == "team" else ""
    else:
        if not is_finished(card["data"]):
            raise Refused(409, "this card is not finished yet")
        what, doc, seen, day = "card", card, view.see("streams", card["id"], card["data"]), card["data"].get("updatedAt")
        title, text = seen.get("title"), card_text(seen)
    if what != "card":
        source["fromItem"] = doc["id"]
    # One short line says it all: it is the sentence, and no text stands under it.
    short = what == "line" and "\n" not in text.strip() and len(text.strip()) <= board_knowledge.SENTENCE_MAX
    source["fromDate"] = str(day or board_knowledge.now_text())[:10]
    kind = "rule" if what == "line" and source["fromBy"] == "you" else KIND_OF[what]
    title = board_notes.first_line(str(title or ""), board_knowledge.TITLE_MAX)
    return {"title": "" if short and title == text.strip() else title, "description": text.strip() if short else "", "text": "" if short else text[:board_knowledge.TEXT_MAX].strip(), "tags": [], "kind": kind, "scope": "workspace"}, source


# Where "Save as knowledge" stands. The page has the same three rules (isDecided, isFinished, isKeepable in board.html), and test_knowledge_0570.PLACES holds both to the same
# cases. They ask for what is not so, since a session may write other values than the skill names: many asks on real boards have the status "done".

def is_decided(item):
    """A decision that was asked of the person, with their choice or words, and is not open."""
    return (item.get("kind") or "decision") == "decision" and item.get("askedBy") not in ("you", "team") and item.get("status") != "open" and bool(item.get("choice") or item.get("reply"))


def is_finished(card):
    """A card that is done or in the archive. One on ice only waits."""
    return card.get("state") == "done" or (bool(card.get("archived")) and not is_on_ice(card))


def is_keepable(line):
    """A line of the chat with words of the person, a session, or a teammate whose words were passed on."""
    return line.get("who") != "board" and (line.get("who") != "team" or bool(line.get("passedOn"))) and line.get("kind") != "click" and bool(line.get("text"))


def decision_text(item):
    """The question, what there was to choose, the choice and the person's words."""
    options = [option for option in item.get("options") or [] if isinstance(option, str)]
    parts = ["Question: " + str(item.get("title") or ""), "Options: " + "; ".join(options) if options else "", "Decided: " + str(item["choice"]) if item.get("choice") else "",
             ("Why, in the person's words: " if item.get("choice") else "Decided, in the person's words: ") + str(item["reply"]) if item.get("reply") else ""]
    return "\n".join(part for part in parts if part)


def card_text(card):
    """How it ended: the line under the title, the news and the texts of its Summary in their order, without what stands there of a teammate's words."""
    parts = [str(card.get(field)) for field in ("summary", "news") if card.get(field)]
    for block in card.get("blocks") if isinstance(card.get("blocks"), list) else []:
        parts += block_lines(block) if isinstance(block, dict) else []
    return "\n".join(part for part in dict.fromkeys(parts) if board_passed.NOT_PASSED not in part)


def block_lines(block):
    words = block.get("v")
    if block.get("t") == "table":
        rows = [block.get("head")] + list(block.get("rows") or []) if block.get("rows") else words
        return [" | ".join(map(str, row)) for row in rows or [] if isinstance(row, list)] if isinstance(rows, list) else []
    if isinstance(words, list):
        return ["- " + str(entry) for entry in words]
    return [words] if isinstance(words, str) and words else []


def teammates_on(store, card_id):
    """The names of the teammates with words on this card, as one text: an entry made from it says so."""
    card = store.get("streams", card_id)["data"]
    team = board_passed.fields_of(card.get("team"))
    names = [board_passed.name_of(team["from"])] if isinstance(team.get("from"), dict) else []
    came = board_passed.fields_of(card.get("fromTeam"))   # moved from the team's backlog
    if came.get("titleBy") or came.get("theirs") and came.get("passedOn"):
        names.append(board_passed.name_of(came.get("by")))
    disc = board_passed.fields_of(card.get("fromDisc"))   # made from a discussion
    names += [str(one.get("by")) for one in ([{"by": disc["titleBy"]}] if disc.get("titleBy") else []) + (disc.get("said") or []) + (disc.get("links") or []) if not one.get("mine")]
    if isinstance(team.get("track"), dict):   # it follows a card of theirs, and says so in its title: "Avery's W12: ..."
        owner = re.match(r"(.{1,60}?)'s ", str(card.get("title") or ""))
        names.append(owner.group(1) if owner else str(team["track"].get("member") or "A teammate"))
    names += [board_passed.name_of(doc["data"].get("by")) for doc in store.docs["talk"].values() if doc["data"].get("stream") == card_id and doc["data"].get("who") == "team"]
    return ", ".join(dict.fromkeys(names))
