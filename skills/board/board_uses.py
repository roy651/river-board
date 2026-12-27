"""What became of the entries the person kept: how often an agent opened one, whether it helped or was wrong, and what the person says of it. And a
search by words that runs along unseen, so that its offers can be compared with what agents opened from the list (board_list.py).

All of it lies in a private collection of this board (COLLECTION), never in the entry: `use-<entry>` holds the counts of one entry, `day-<date>` what
was opened and what would have been offered on that day, for DAYS_KEPT days. An entry that holds everywhere has counts on each board.

- `board.py knowledge get` counts as opened, on the card its session works on. `knowledge used --helped` and `--wrong` are the agent's word.
- The person's word, a press on the entry, stands apart and counts more: what they called right is not asked about again for an agent's "wrong".
- "Wrong" asks the person on the entry in the drawer, about exactly these words: with other words, or on ice, the question is over. No card gets an ask.
- An agent whose commands do not reach the board (Codex, when the board runs it) can say nothing of this: `silent` names it, and the page says so.
- `Unseen` looks after each write for a card that starts and for a reply, and notes up to OFFERED entries. Nobody is shown them. It searches with what
  an agent may see of the card (board_passed.py). `compare` gives card numbers and entries' names, no words of a card.
"""

import math
import queue
import re
import sys
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone

import board_areas
import board_keep
import board_knowledge
import board_list
import board_passed
import board_waits
from board_cards import Refused, label_of

COLLECTION = "knowledge_uses"
DAYS_KEPT, COMPARED_DAYS = 28, 14
OFFERED = 3
WORDS_IN_COMMON = 2        # one is chance: "start", "build" and a name stand in every second entry
SAID_KEPT, WHY_MAX = 20, 300
CHANGES = ("save", "ice", "unice", "delete")   # after which the files with the whole list are written again


# What the page and a session ask for and do. What concerns the entries themselves is board_keep's.

def asked_for(server, query):
    store, project = server.store, server.project
    if query.get("compare"):
        return compare(store, datetime.now(timezone.utc))
    found = board_keep.asked_for(project, query)
    if query.get("name"):
        found["entry"]["uses"] = uses_of(store, found["entry"])
    elif query.get("find") is None:
        for entry in found["entries"]:
            entry["uses"] = uses_of(store, entry)
        found.update(list=board_list.numbers(project, found["entries"]), silent=silent(store))
    return found


def act(server, body, person):
    """`person`: the request comes from the page."""
    action, store = body.get("action"), server.store
    if action in ("get", "used"):
        answer = {"get": opened, "used": used}[action](store, body, server.team.own_tokens)
    elif action in ("word", "right"):
        if not person:
            raise Refused(403, board_keep.ONLY_THE_PERSON)
        answer = {"word": word, "right": right}[action](store, body)
    else:
        answer = board_keep.act(server, body, person)
        if action in CHANGES:
            board_list.renew_files()
        if action == "delete":
            forget(store, body["name"])
        return answer
    store.tell_pages("knowledge", {})
    return answer


# The counts of an entry.

NOTHING = {"opened": 0, "helped": 0, "wrong": 0, "last": "", "yours": None, "asks": [], "said": [], "right": ""}


def held(store, entry):
    """The counts kept for this entry. One that was deleted and made anew under the same name, maybe on another board, starts from nothing."""
    doc = store.get(COLLECTION, "use-" + entry["name"])
    return dict(NOTHING, **doc["data"]) if doc and doc["data"].get("of") == entry["kept"] else dict(NOTHING, of=entry["kept"])


def keep(store, entry, **fields):
    store.write([{"op": "set", "collection": COLLECTION, "doc_id": "use-" + entry["name"], "data": dict(held(store, entry), **fields)}])


def uses_of(store, entry):
    """What the page shows. The person's word and the questions are about the words of now."""
    with store.lock:
        found = held(store, entry)
        named = lambda one: dict({field: one[field] for field in ("said", "why", "by", "at")}, card=card_label(store, one["card"]))
        yours = found["yours"] if found["yours"] and found["yours"]["hash"] == entry["hash"] else None
        asks = [named(one) for one in found["said"] if one["asks"] == entry["hash"]] if not entry["onIce"] else []
        return dict({field: found[field] for field in ("opened", "helped", "wrong", "last")}, yours=yours and {"said": yours["said"], "at": yours["at"]}, asks=asks, said=[named(one) for one in found["said"]])


def card_label(store, card_id):
    card = store.get("streams", card_id) if card_id else None
    return label_of(card["data"]) or card_id if card else ""


def entry_for(body):
    """The entry a session names, in the words the person said yes to."""
    entry = board_knowledge.read(body.get("name"))
    if not entry["confirmed"]:
        raise Refused(409, "The words of " + entry["name"] + " are not those the person said yes to: they were changed outside the board. Leave them until the person looked at them.")
    return entry


def card_of(store, body):
    """The id of the card this is about: the one named, else the one that this session works on, when it is one, else ""."""
    if body.get("card"):
        return board_waits.card_named(store.docs["streams"], body["card"])["id"]
    home = store.home_session()
    running = [doc["id"] for doc in store.docs["streams"].values() if doc["data"].get("state") == "running" and not doc["data"].get("archived") and (doc["data"].get("owner") or home) == (body.get("session") or home)]
    return running[0] if len(running) == 1 else ""


def opened(store, body, own_tokens):
    entry = entry_for(body)
    with store.lock:
        card, now = card_of(store, body), board_knowledge.now_text()
        keep(store, entry, opened=held(store, entry)["opened"] + 1, last=now)
        note_day(store, "opened", {"card": card, "entry": entry["name"], "at": now})
        return {"entry": dict(entry, uses=uses_of(store, entry))}


def used(store, body, own_tokens):
    """The agent's word: it helped, or it was wrong, and then the person is asked, unless they said of these words that they are right."""
    said, why = body.get("said"), " ".join(str(body.get("why") or "").split())
    if said not in ("helped", "wrong"):
        raise Refused(400, "say --helped or --wrong")
    if len(why) > WHY_MAX:
        raise Refused(400, "the reason has at most " + str(WHY_MAX) + " characters")
    board_knowledge.refuse_secret({"text": why}, own_tokens)
    entry = entry_for(body)
    with store.lock:
        found, now = held(store, entry), board_knowledge.now_text()
        asks = said == "wrong" and found["right"] != entry["hash"] and not entry["onIce"]
        one = {"said": said, "why": why, "by": str(body.get("agent") or "a session")[:40], "card": card_of(store, body), "at": now, "asks": entry["hash"] if asks else ""}
        keep(store, entry, last=now, said=(found["said"] + [one])[-SAID_KEPT:], **{said: found[said] + 1})
        return {"entry": entry["name"], "asks": asks, "right": said == "wrong" and found["right"] == entry["hash"]}


def seen_by_the_person(body):
    """The entry in the words that the person had before them."""
    entry = board_knowledge.read(body.get("name"))
    if entry["hash"] != body.get("base"):
        raise Refused(409, "This entry changed meanwhile. Look at it again")
    return entry


def word(store, body):
    """The person's press on Helped or Wrong. The same press again takes it back (`said` ""). Helped answers the open questions too, and after Wrong an agent's
    "wrong" asks again."""
    entry, said = seen_by_the_person(body), body.get("said")
    if said not in ("helped", "wrong", ""):
        raise Refused(400, "said is helped, wrong or empty")
    with store.lock:
        keep(store, entry, yours={"said": said, "at": board_knowledge.now_text(), "hash": entry["hash"]} if said else None, **{"helped": answered(store, entry), "wrong": {"right": ""}, "": {}}[said])
        return {"uses": uses_of(store, entry)}


def right(store, body):
    """It is right: the questions about these words are over, and so is the person's own "wrong"."""
    entry = seen_by_the_person(body)
    with store.lock:
        yours = held(store, entry)["yours"]
        keep(store, entry, yours=None if yours and yours["said"] == "wrong" else yours, **answered(store, entry))
        return {"uses": uses_of(store, entry)}


def answered(store, entry):
    """The fields after the person said that these words are right: no question is open, and what the agents said stays."""
    return {"right": entry["hash"], "said": [dict(one, asks="") for one in held(store, entry)["said"]]}


def forget(store, name):
    """A deleted entry leaves nothing here, not even its name."""
    with store.lock:
        writes = [{"op": "delete", "collection": COLLECTION, "doc_id": "use-" + name}] if store.get(COLLECTION, "use-" + name) else []
        for doc in store.listing(COLLECTION):
            if doc["id"].startswith("day-"):
                left = dict(doc["data"], opened=[one for one in doc["data"].get("opened") or [] if one["entry"] != name],
                            offers=[dict(one, entries=[pair for pair in one["entries"] if pair[0] != name]) for one in doc["data"].get("offers") or []])
                writes += [{"op": "set", "collection": COLLECTION, "doc_id": doc["id"], "data": left}] if left != doc["data"] else []
        store.write(writes)


def silent(store):
    """The agents this board runs whose commands do not reach it, so that their uses are missing."""
    if not store.driver:
        return []
    return sorted({adapter.SHORT_NAME for adapter in map(store.driver.adapter_of, store.driver.driven_names()) if adapter and not getattr(adapter, "SHELL_REACHES_BOARD", True)})


def is_silent(store, card):
    session = card.get("owner") or store.home_session()
    adapter = store.driver.adapter_of(session) if store.driver and session in store.driver.driven_names() else None
    return bool(adapter) and not getattr(adapter, "SHELL_REACHES_BOARD", True)


# What happened on a day.

def note_day(store, what, record):
    """The caller holds the store's lock."""
    now = datetime.now(timezone.utc)
    doc_id = "day-" + now.date().isoformat()
    doc = store.get(COLLECTION, doc_id)
    data = dict(doc["data"]) if doc else {"opened": [], "offers": []}
    data[what] = data[what] + [record]
    store.write([{"op": "set", "collection": COLLECTION, "doc_id": doc_id, "data": data}]
                + [{"op": "delete", "collection": COLLECTION, "doc_id": old} for old in old_days(store.docs[COLLECTION], now)])


def old_days(names, now):
    oldest = "day-" + (now - timedelta(days=DAYS_KEPT)).date().isoformat()
    return sorted((name for name in names if name.startswith("day-") and name <= oldest), reverse=True)


# The search by words, that nobody sees.

STOP = frozenset("a an the and or of to in on for with is are was were be been it its this that these those as at by from into not no do does did can could should would will shall may might must i you we he she "
                 "they them me my your our their his her if then than so but what which who when where how why all any each one two three new now please also just more most only up out over about after before again "
                 "there here have has had get got go make made use used per via vs still yet too very same other another every both few own such while".split())


def terms(text):
    """The words of a text as the search compares them: without accents and case, common words and numbers, and without the usual English endings."""
    return [stem(word) for word in re.findall(r"\w+", board_knowledge.fold(text)) if len(word) > 1 and word not in STOP and not word.isdigit()]


def stem(word):
    for ending in ("ings", "ing", "ies", "ied", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[:-len(ending)] + ("y" if ending in ("ies", "ied") else "")
    return word


def search(entries, words):
    """The entries nearest to these words by BM25, each [name, score], the nearest first. The title and the tags count twice."""
    counts = [Counter(terms(entry["title"]) * 2 + terms(" ".join(entry["tags"])) * 2 + terms(entry["description"])) for entry in entries]
    wanted, usual = set(terms(words)), sum(sum(count.values()) for count in counts) / max(1, len(counts))
    holding = Counter(term for count in counts for term in count)
    found = []
    for entry, count in zip(entries, counts):
        common = wanted & set(count)
        if len(common) < WORDS_IN_COMMON:
            continue
        length = 0.25 + 0.75 * sum(count.values()) / usual
        score = sum(math.log(1 + (len(entries) - holding[term] + 0.5) / (holding[term] + 0.5)) * count[term] * 2.2 / (count[term] + 1.2 * length) for term in common)
        found.append([entry["name"], round(score, 1)])
    return sorted(found, key=lambda pair: -pair[1])[:OFFERED]


def words_of(store, card_id):
    """What the search looks for: the card's title, its board on the page and its first line, as an agent may see them. The caller holds the store's lock."""
    view, card = board_passed.View(store.docs), store.get("streams", card_id)
    seen = view.see("streams", card_id, card["data"])
    lines = sorted((doc for doc in store.docs["talk"].values() if doc["data"].get("stream") == card_id and doc["data"].get("text")), key=lambda doc: str(doc["data"].get("at") or ""))
    first = view.see("talk", lines[0]["id"], lines[0]["data"])["text"] if lines else seen.get("summary")
    return " ".join(str(part) for part in (seen.get("title"), board_areas.area_name(seen), first) if part and board_passed.NOT_PASSED not in str(part))


def looks_for(collection, before, doc):
    """The card that starts, or that the person replied on, with this write, else None."""
    if doc is None:
        return None
    data, was = doc["data"], before["data"] if before else {}
    if collection == "streams":
        starts = not before or (data.get("state") == "running" and was.get("state") != "running")
        return doc["id"] if starts and not data.get("archived") and board_waits.is_ordinary(doc) else None
    if collection == "items" and not data.get("keep") and not data.get("waited"):
        answer = lambda item: (item.get("choice"), item.get("reply"), item.get("repliedAt"))
        return data.get("stream") if (data.get("choice") or data.get("reply")) and answer(data) != answer(was) else None
    return None


class Unseen:
    """Looks in a thread of its own, since it reads every entry from the disk, and no write shall wait for that."""

    def __init__(self, store, project):
        self.store, self.project, self.cards = store, project, queue.Queue()

    def look(self, changes):
        """`changes`: (collection, the document before, the document now) of one batch."""
        for card_id in dict.fromkeys(looks_for(*change) for change in changes):
            if card_id:
                self.cards.put(card_id)

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            card_id = self.cards.get()
            try:
                self.note(card_id)
            except Exception as error:   # nobody waits for this, and nothing depends on it
                print("The search that runs unseen failed: " + repr(error), file=sys.stderr, flush=True)

    def note(self, card_id):
        entries = board_list.listed(self.project)
        with self.store.lock:
            card = self.store.get("streams", card_id)
            if not card or not entries:
                return
            found = search(entries, words_of(self.store, card_id))
            today = self.store.get(COLLECTION, "day-" + datetime.now(timezone.utc).date().isoformat())
            last = next((offer["entries"] for offer in reversed(today["data"]["offers"] if today else []) if offer["card"] == card_id), None)
            if found and [name for name, _ in found] != [name for name, _ in last or []]:
                note_day(self.store, "offers", dict({"card": card_id, "entries": found, "at": board_knowledge.now_text()}, **({"silent": True} if is_silent(self.store, card["data"]) else {})))


def compare(store, now):
    """What the search would have offered in the last two weeks beside what agents opened, as pairs of a card and an entry."""
    since = board_knowledge.iso(now - timedelta(days=COMPARED_DAYS))
    with store.lock:
        days = [doc["data"] for doc in store.listing(COLLECTION) if doc["id"].startswith("day-")]
        offers = [offer for day in days for offer in day.get("offers") or [] if offer["at"] >= since]
        opens = [one for day in days for one in day.get("opened") or [] if one["at"] >= since]
        offered = {(offer["card"], name) for offer in offers if not offer.get("silent") for name, _ in offer["entries"]}
        taken = {(one["card"], one["entry"]) for one in opens if one["card"]}
        named = lambda pairs: sorted([card_label(store, card) or card, name] for card, name in pairs)
        return {"since": since[:10], "offeredAndOpened": named(offered & taken), "offeredOnly": named(offered - taken), "openedOnly": named(taken - offered),
                "noCard": sum(1 for one in opens if not one["card"]), "silentCards": len({offer["card"] for offer in offers if offer.get("silent")}), "silent": silent(store)}
