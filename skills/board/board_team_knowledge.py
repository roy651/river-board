"""Knowledge of the team on this board: `TeamKnowledge`, one part of board_shared.SharedCards. An entry of the team is a card of the team like a discussion (board_shared.py), with a sort (rule,
decision, recipe, finding) and the states waiting, in use and old, which the hub keeps. Its summary is a text in the form of the person's own entries (board_knowledge.py).

**Only the person hands a colleague's words to their agent.** An entry of the team reaches no agent before its person pressed "Use it" on that entry, with its whole text on the page. Until then
nothing an agent is given or pointed to has a word of it, nor says that there is one. So:

- What the team has lies with the discussions, in data/team_cards/, and goes to the page alone (/api/shared/<act>). It is in no collection of the store and not in what /api/knowledge answers.
- `use` writes the words into the person's own knowledge, as an entry like any other, tied to the card (the fields board_knowledge.TEAM). From there the rules, the list, the skills and the counts
  take it. The page names the version and the mark of the words it showed, and nothing else is written.
- A new version is new words. The entry keeps the ones the person said yes to until they press "Use it" again. The page alone says that there are others.
- "Not for me", what the person has read and which version they took stand in team_marks.json: `aside`, `seen` and `used` of the card.

Sharing sends the words of an entry of one's own, once and for that entry alone: no path, no card, no workspace. A later change of it goes out with a press of its own."""

import functools
import hashlib
import json
import os
import sys

import board_keep
import board_knowledge
import board_list
import board_memberships
import board_shared
import board_skills
import board_team
import board_uses
from board_cards import Refused

KIND, WAITING, IN_USE, OLD = "knowledge", "waiting", "in use", "old"
NOT_HERE = ("ask", "link", "close", "open")    # what a discussion has and an entry has not. Asking an agent about one would hand its words over without "Use it"
NO_TIE = {field: "" for field in board_knowledge.TEAM}
NAME_MOST = 60
TRIES = 20                                      # ids of one entry: each time its card was deleted, it is shared under the next


# The words.

def mark_of(fields):
    """Names the words of an entry, with its tags."""
    return board_knowledge.hash_of(json.dumps([fields["title"], fields["description"], fields["text"], fields["tags"]]))[:16]


def shared_text(fields):
    """The entry as the hub keeps it: its words and its kind, and nothing of where it lies or comes from."""
    title = fields["title"] or fields["description"]
    return board_knowledge.composed({"name": board_knowledge.plain_name(title) or "entry", "description": fields["description"], "title": fields["title"], "kind": fields["kind"], "tags": fields["tags"], "text": fields["text"]})


@functools.lru_cache(maxsize=4096)
def read_text(text, title, sort):
    """(title, sentence, text, tags, why an agent cannot be given it) of what the hub holds, just as the page shows it and as `use` writes it."""
    fields = {"title": title, "description": "", "text": board_knowledge.seen(text), "tags": [], "kind": sort, "scope": "workspace"}
    try:
        found = board_knowledge.parsed("entry", text)
    except Exception:   # another program may put anything there
        return board_knowledge.seen(title), "", fields["text"], (), "it cannot be read"
    fields = {"title": found["title"], "description": found["description"], "text": found["text"], "tags": found["tags"], "kind": sort, "scope": "workspace"}
    try:
        fields = board_knowledge.in_order(fields)
        board_knowledge.refuse_secret(fields)
        problem = ""
    except Refused as error:
        problem = str(error)
        fields.update(title=fields["title"] or board_knowledge.seen(title))
    return fields["title"], fields["description"], fields["text"], tuple(fields["tags"]), problem


def words_of(card, summary):
    """One version of the card, for the page: its words, who wrote it, and `words`, which names just these words."""
    if not summary or not summary.get("text"):
        return None
    title, description, text, tags, problem = read_text(summary["text"], str(summary.get("title") or card.get("title") or ""), card["sort"])
    fields = {"title": title, "description": description, "text": text, "tags": list(tags), "kind": card["sort"]}
    return dict(fields, words=mark_of(fields), problem=problem, version=summary.get("version"), by=dict(summary["by"], name=name_of(summary["by"])), at=summary["at"], yes=summary.get("yes"))


def name_of(person):
    """A teammate's name in one line, as the page shows it and as an entry has it."""
    return " ".join(board_knowledge.seen(person.get("name")).split())[:NAME_MOST].strip() or "a teammate"


def made(entry):
    """Names an entry of the person's for good: another one of its name was kept at another time."""
    return entry["name"] + " " + entry["kept"]


def called(fields):
    return fields["title"] or fields["description"]


class TeamKnowledge:
    def __init__(self, shared):
        self.shared, self.link = shared, shared.link
        self.writing = board_memberships.Held(self.link)   # two presses at once make one entry
        self.sharing = board_memberships.Held(self.link)   # of a share under way `find_shared` writes no older tie over the one it ends with

    @property
    def project(self):
        return self.link.board_dir.parents[1]

    # What the team has.

    def in_use(self, card):
        """The version in use of a rule whose next one waits for its yes, as the hub has it: it is read beside the card, since the card's own text is the one that waits."""
        number = card.get("inUse")
        if card.get("kind") != KIND or not number or number == card["summary"]["version"]:
            return None
        try:
            version = self.link.ask_hub("GET", "/api/shared/card?id=" + card["id"] + "&from=" + str(max(1, card.get("lines") or 1)) + "&version=" + str(number)).get("version")
        except Refused as refusal:
            if refusal.status == 404:   # it was erased just now: the card's event brings that
                return None
            raise
        return version if version and version.get("text") else None

    @staticmethod
    def offered(held):
        """The words a person can say yes to: those of the version in use, or None."""
        card = held["card"]
        if card["state"] == OLD or not card.get("inUse"):
            return None
        return words_of(card, card["summary"] if card["inUse"] == card["summary"]["version"] else held.get("inUse"))

    # What the person has of it.

    def entries(self):
        """All the person's entries that have to do with a card of some team, those of other workspaces too."""
        return [entry for entry in board_knowledge.listing() if entry["teamCard"] or entry["teamKept"]]

    def of_another(self, entry):
        """The link of the other team that has this entry, or None: it is of this team, or of one the board is on no more."""
        return self.link.teams.of(entry["teamKey"]) if entry["teamCard"] and entry["teamKey"] != self.link.team_key() else None

    def looked_at(self):
        """The same for the page's list, with those tied again whose tie an older board dropped."""
        everything = board_knowledge.listing()
        if self.tie_again(everything):
            return self.entries()
        return [entry for entry in everything if entry["teamCard"] or entry["teamKept"]]

    def of_card(self, entries, card_id, here=True):
        """The ones tied to this card, or of every workspace. What the person uses in another one alone, the agents here have not."""
        key = self.link.team_key()
        return [entry for entry in entries if entry["teamCard"] == card_id and entry["teamKey"] == key and (not here or board_knowledge.holds_in(entry, self.project))]

    def stands(self, held, entries, mark):
        """{status, aside, entry} of the card for this person. used: their agents have these words. changed: they have earlier ones. open: the person has not decided. aside: not for them. kept: they
        kept its words as their own entry. none: there is nothing to use now. ended: their agents have words that the team took back, and there are no others (`ended`). `entry`: theirs."""
        card, offer, present = held["card"], self.offered(held), words_of(held["card"], held["card"]["summary"])
        mine = self.of_card(entries, card["id"])
        mine = [entry for entry in mine if not entry["onIce"]] or mine[:1]
        # Another text stands under the number after the hub went back to a backup.
        has = lambda entry, words: entry["teamVersion"] == str(words["version"]) and (not entry["teamFrom"] or entry["teamWords"] == words["words"])
        older = [entry for entry in mine if offer and present and not has(entry, offer) and not has(entry, present)]
        if older:
            return {"status": "changed", "aside": bool(older[0]["onIce"]) or (mark.get("aside") or 0) >= offer["version"], "entry": older[0]}
        if mine:
            return {"status": "ended" if offer is None and self.ended(mine[0]) else "used", "aside": False, "entry": mine[0]}
        kept = next((entry for entry in entries if entry["teamKept"] == card["id"] and board_knowledge.holds_in(entry, self.project)), None)
        if kept:
            return {"status": "kept", "aside": False, "entry": kept}
        if offer is None:
            return {"status": "none", "aside": False, "entry": None}
        return {"status": "aside" if mark.get("aside") or mark.get("used") else "open", "aside": False, "entry": None}   # one that they had and took out of their knowledge is not for them either

    def is_own(self, card, entries):
        """Whether the version that waits is what this person shared, also from another board of theirs, or before they left the team and came back. By the entries on this machine: it stops a mistake,
        and nobody who means it."""
        return any(not entry["teamFrom"] and entry["teamVersion"] == str(card["summary"]["version"]) for entry in self.of_card(entries, card["id"], here=False))

    def ended(self, entry):
        """Why a colleague's words that the person uses are the team's no more: {why, by}, or None while they are, or while nobody can tell. The person is asked then whether to keep them."""
        if not entry["teamFrom"]:
            return None
        if self.of_another(entry):
            return None   # that team's link looks after it
        if entry["teamKey"] != self.link.team_key() or not self.shared.on_team():
            return {"why": "left", "by": ""} if entry["fromWorkspace"] == board_knowledge.workspace_of(self.project) else None   # another board of the person's may be on that team still
        card_id = entry["teamCard"]
        held = self.shared.cards.get(card_id)
        if held is None:
            if card_id in self.shared.gone:
                return {"why": "deleted", "by": self.shared.gone[card_id]}
            missing = self.shared.can and self.shared.fetched_at and entry["fromWorkspace"] == board_knowledge.workspace_of(self.project)
            return {"why": "gone", "by": ""} if missing else None
        card = held["card"]
        erased = next((version["erased"] for version in card.get("versions") or [] if "erased" in version and str(version["version"]) == entry["teamVersion"]), None)
        if erased:
            return {"why": "erased", "by": erased["by"]["name"]}
        return {"why": "old", "by": ""} if card["state"] == OLD else None

    def row(self, held, mark, me, entries):
        """What the list has of an entry beside the fields of every card. `fresh`: the person has not looked at it. `inbox`: a rule that waits for their word."""
        card, offer, present = held["card"], self.offered(held), words_of(held["card"], held["card"]["summary"])
        shown, stands = offer or present, self.stands(held, entries, mark)
        entry = stands["entry"]
        by_me = lambda words: board_shared.person_id(words["by"]) == me
        asks = stands["status"] in ("open", "changed") and not stands["aside"] and not by_me(offer)
        own = by_me(present) or self.is_own(card, entries)
        may_yes, looked = card["state"] == WAITING and not own, mark.get("seen") or 0
        fresh = asks and looked < offer["version"] or may_yes and looked < present["version"]
        return dict(stands, sort=card["sort"], title=called(shown) or str(card.get("title") or ""), sentence=shown["description"] if shown["title"] else "", tags=shown["tags"], by=shown["by"],
                    version=present["version"], entry=entry["name"] if entry else "", own=bool(entry) and not entry["teamFrom"] and stands["status"] != "kept", onIce=bool(entry and entry["onIce"]), mayYes=may_yes, fresh=bool(fresh),
                    inbox=bool(asks and card["sort"] == "rule"), byMe=own, has=entry["teamVersion"] if entry else "")

    def whole(self, held):
        """What the page shows of an entry when it is open, beside the card and its chat."""
        card, entries, offer = held["card"], self.entries(), self.offered(held)
        stands = self.stands(held, entries, self.shared.marks()["cards"].get(card["id"]) or {})
        entry = stands["entry"] if stands["status"] != "kept" else None
        elsewhere = [os.path.basename(one["workspace"]) for one in self.of_card(entries, card["id"], here=False)] if not entry else []
        mine = dict({field: entry[field] for field in ("name", "hash", "title", "description", "text", "tags", "scope", "onIce", "teamVersion")}, here=board_knowledge.holds_in(entry, self.project),
                    changed=mark_of(entry) != entry["teamWords"]) if entry else None
        suggested = {one["id"]: words_of(card, dict(one, title=one["title"] or card["summary"]["title"])) for one in card.get("suggestions") or []}
        return {"present": words_of(card, card["summary"]), "inUse": offer if offer and offer["version"] != card["summary"]["version"] else None, "mine": mine, "elsewhere": elsewhere, "suggestions": suggested,
                "skills": board_skills.places("workspace", board_knowledge.workspace_of(self.project)) if card["sort"] == "recipe" else [], "everywhere": board_skills.places("me", "") if card["sort"] == "recipe" else []}

    def kept(self, entries, marks):
        """{name of the person's entry: how it stands with the team}, for the drawer: {card, status, aside, by, changed, ended, cards}. `changed`: the person gave it other words since. `cards`: the
        open ones on which an agent read words of a colleague's that are others now. None of this goes to an agent."""
        found, key, on = {}, self.link.team_key(), self.shared.on_team()
        for entry in entries:
            if not entry["teamCard"] or not board_knowledge.holds_in(entry, self.project) or self.of_another(entry):
                continue
            held = self.shared.cards.get(entry["teamCard"]) if on and entry["teamKey"] == key else None
            try:
                stands = self.stands(held, [entry], marks.get(entry["teamCard"]) or {}) if held else {"status": "", "aside": False}
                offer = self.offered(held) if held else None
            except Exception:   # a card that cannot be read says so in its own row
                held, stands, offer = None, {"status": "", "aside": False}, None
            found[entry["name"]] = {"status": stands["status"], "aside": stands["aside"], "card": entry["teamCard"] if held else "", "by": offer["by"]["name"] if offer else "", "changed": mark_of(entry) != entry["teamWords"],
                                    "ended": None if entry["onIce"] else self.ended(entry), "cards": self.cards_with_other_words(entry, stands)}
        return found

    def cards_with_other_words(self, entry, stands):
        store = self.link.store
        if store is None or not entry["teamFrom"]:
            return []
        newer = stands["status"] == "changed" and not stands["aside"]
        read = {card_id: words for card_id, words in board_uses.cards_that_read(store, entry["name"]).items() if newer or words not in ("", entry["words"])}
        with store.lock:
            cards = {card_id: store.get("streams", card_id) for card_id in read}
        return sorted(card_id for card_id, card in cards.items() if card and not card["data"].get("archived") and card["data"].get("state") != "done")

    # Sharing one's own.

    def own(self, body):
        """The person's entry {name, base}, in the words the page showed."""
        entry = board_knowledge.read(body.get("name"))
        if entry["hash"] != body.get("base"):
            raise Refused(409, "This entry changed meanwhile. Look at it again")
        if not entry["confirmed"] or entry["broken"]:
            raise Refused(409, "The words of this entry are not those you said yes to: look at them first")
        if entry["onIce"]:
            raise Refused(409, "This entry lies on ice. Take it off first")
        return entry

    def share_id(self, entry, number):
        """The card's id is made of the entry, so that a press whose answer was lost and the next one make one card."""
        parts = [self.link.team_key(), str(self.shared.me()), entry["name"], entry["kept"], entry["kind"], str(number)]
        return "know-" + hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:24]

    def share(self, body):
        """{name, base, press}: the entry goes to the team, whole, under the person's name."""
        with self.sharing:
            return self.share_now(body)

    def share_now(self, body):
        if not self.shared.on_team():
            raise Refused(409, "this board is not on a team")
        press, entry = self.shared.press_of(body), self.own(body)
        held = self.shared.cards.get(entry["teamCard"]) if entry["teamKey"] == self.link.team_key() else None
        if held and not entry["teamFrom"] and held["card"]["summary"].get("text") == shared_text(entry):
            return {"card": entry["teamCard"], "again": True}   # the press before did it, and its answer was lost
        if held:
            raise Refused(409, "Your team has this entry already")
        if entry["teamFrom"]:
            raise Refused(409, "These are words of " + entry["teamFrom"] + "'s. Keep the entry as your own first")
        if self.of_another(entry):
            raise Refused(409, "You share this entry with " + str(self.of_another(entry).team_name()) + ", and an entry is with one team")
        self.refuse_secret(entry, body)
        text, title = shared_text(entry), called(entry)
        card_id = self.create(entry, title, text)
        there = (self.shared.cards.get(card_id) or {}).get("card")
        if there and there["summary"]["version"] == 1 and there["summary"]["text"] != text:   # the hub knew the press before, whose answer was lost, and the entry has other words since
            self.shared.to_hub("summary", press + "-t", card=card_id, version=1, title=title, text=text)
            there = self.shared.cards[card_id]["card"]
        self.tie(entry, card_id, there["summary"]["version"] if there else 1, mark_of(entry))
        return {"card": card_id}

    def create(self, entry, title, text):
        for number in range(TRIES):
            card_id = self.share_id(entry, number)
            if card_id in self.shared.gone:
                continue
            try:
                self.shared.to_hub("create", card_id, kind=KIND, sort=entry["kind"], title=title, text=text)
            except Refused as refusal:
                if refusal.status == 502:
                    raise Refused(502, str(refusal) + ". It may have arrived: this entry says so once the server answers")
                if refusal.status != 409 or "with this id" not in str(refusal):   # else that one was deleted, and this board had not heard of it
                    raise
                continue
            if card_id not in self.shared.gone:
                return card_id
        raise Refused(409, "this entry was shared and deleted too often: keep it anew, and share that one")

    def refuse_secret(self, fields, body):
        self.shared.refuse_secret([fields["title"], fields["description"], fields["text"], ", ".join(fields["tags"])], body)

    def tie(self, entry, card_id, version, words):
        try:
            board_knowledge.tie(entry["name"], dict(NO_TIE, teamCard=card_id, teamKey=self.link.team_key(), teamVersion=version, teamWords=words))
        except (OSError, Refused) as error:   # the team has it, and `find_shared` ties it later
            print("A shared entry is not tied to its card yet: " + str(error), file=sys.stderr, flush=True)
        self.told()

    def told(self):
        self.link.store.tell_pages("knowledge", {})
        self.shared.said_changed()

    def find_shared(self):
        """Ties an entry to the card it made when the answer to the press was lost, so that the person sees that the team has it. After each reading of the hub."""
        with self.sharing:
            self.find_shared_now()

    def tie_again(self, entries):
        """Whether an entry was tied again. An older board on this machine drops the tie when it changes an entry. The mark of the card names the entry that the person made of it (`entry`), so it is tied as it was."""
        marks = {card_id: mark for card_id, mark in self.shared.marks()["cards"].items() if mark.get("entry") and card_id in self.shared.cards}
        lost = [(entry, card_id, mark) for entry in entries if not entry["teamCard"] and not entry["teamKept"] for card_id, mark in marks.items() if mark["entry"] == made(entry)]
        try:
            for entry, card_id, mark in lost:
                board_knowledge.tie(entry["name"], dict(NO_TIE, teamCard=card_id, teamKey=self.link.team_key(), teamVersion=mark["used"], teamWords=mark["words"], teamFrom=entry["fromWords"]), base=entry["hash"])
        except (OSError, Refused) as error:
            print("An entry of the team's knowledge is not tied again yet: " + str(error), file=sys.stderr, flush=True)
        return bool(lost)

    def forget_erased(self):
        """The older versions of the person's entries that have words which were erased for the team go with them. What their agents have now stays until they answered (`ended`)."""
        erased = {card_id: {str(version["version"]) for version in held["card"].get("versions") or [] if "erased" in version} for card_id, held in list(self.shared.cards.items())}
        key, erased = self.link.team_key(), {card_id: numbers for card_id, numbers in erased.items() if numbers}
        for entry in self.entries() if erased else []:
            gone = erased.get(entry["teamCard"], set()) if entry["teamKey"] == key else set()
            left = [path for number, path in board_knowledge.version_files(entry["name"]).items() for version in [board_knowledge.parsed(entry["name"], board_knowledge.read_words(path)) if gone else {}]
                    if gone and version["teamFrom"] and version["teamCard"] == entry["teamCard"] and version["teamVersion"] in gone - {entry["teamVersion"]}]
            if left:
                with board_knowledge.locked():
                    for path in left:
                        path.unlink(missing_ok=True)

    def find_shared_now(self):
        me, entries = self.shared.me(), None
        self.forget_erased()
        for card_id, held in list(self.shared.cards.items()):
            card = held["card"]
            if card.get("kind") != KIND or not card_id.startswith("know-") or board_shared.person_id(card["createdBy"]) != me:
                continue
            entries = board_knowledge.listing() if entries is None else entries
            if any(entry["teamCard"] == card_id for entry in entries):
                continue
            entry = next((entry for entry in entries if not entry["teamCard"] and entry["confirmed"] and any(self.share_id(entry, number) == card_id for number in range(TRIES))), None)
            first = words_of(card, card["summary"])
            if entry and first and first["version"] == 1:
                self.tie(entry, card_id, 1, first["words"])

    def share_change(self, body):
        """{card, name, base, version, press}: the entry's words of now become the next version there. `version`: the one the page showed beside them."""
        with self.sharing:
            return self.share_change_now(body)

    def share_change_now(self, body):
        held, press, entry = self.held(body), self.shared.press_of(body), self.own(body)
        card = held["card"]
        if entry["teamCard"] != card["id"] or entry["teamFrom"]:
            raise Refused(409, "this is not the entry you shared there")
        if entry["kind"] != card["sort"]:
            raise Refused(409, "With the team this is a " + card["sort"] + ", and here a " + entry["kind"] + ". Take the tie off, and share it as a new entry")
        self.refuse_secret(entry, body)
        text, version = shared_text(entry), body.get("version")
        try:
            if card["summary"].get("text") == text:
                version = card["summary"]["version"]
            else:
                self.shared.to_hub("summary", press, card=card["id"], version=version, title=called(entry), text=text)
                version += 1
        except board_shared.Changed as changed:
            if changed.present.get("text") != text or board_shared.person_id(changed.present["by"]) != self.shared.me():
                raise
            version = changed.present["version"]   # it was taken at the press before, whose answer was lost
        self.tie(entry, card["id"], version, mark_of(entry))
        return {"card": card["id"]}

    def written(self, held, body):
        """{text, title} of the form in which the owner changes the entry on its card, or somebody else suggests that."""
        given = body.get("fields") if isinstance(body.get("fields"), dict) else {}
        fields = {field: given.get(field) or "" for field in ("title", "description", "text", "tags")}
        self.shared.refuse_secret([str(fields[field]) for field in ("title", "description", "text", "tags")], body)
        fields = board_knowledge.in_order(dict(fields, kind=held["card"]["sort"], scope="workspace"))
        return {"text": shared_text(fields), "title": called(fields)}

    # The second yes, and what the person decides for their own agents.

    def held(self, body):
        held = self.shared.held(body)
        if held["card"].get("kind") != KIND:
            raise Refused(409, "that is no entry of the team's knowledge")
        return held

    @staticmethod
    def same(words, body):
        """Refuses a press on other words than those the page showed."""
        if words is None or (words["version"], words["words"]) != (body.get("version"), body.get("words")):
            raise Refused(409, "it has other words by now. Look at them, and press again")
        return words

    def second_yes(self, body):
        """{card, version, words, press}: a rule may steer agents once somebody other than its author said yes to it. It gives it to no agent."""
        held = self.held(body)
        if held["card"]["state"] != WAITING:
            raise Refused(409, "it does not wait for a yes any more")
        words = self.same(words_of(held["card"], held["card"]["summary"]), body)
        if self.is_own(held["card"], self.entries()):
            raise Refused(403, "it is a rule of your own: the second yes comes from somebody else")
        if words["problem"]:
            raise Refused(409, words["problem"])
        self.shared.change("state", body, state=IN_USE, version=words["version"])
        self.shared.note(held["card"]["id"], seen=words["version"])
        return {}

    def use(self, body):
        """{card, version, words, scope, skill, base}: the words that the page showed become an entry of the person's own, or take the place of the ones they had (`base`). Every entry of this card that
        holds in this workspace gets them, so that no session has two versions. One for everywhere takes the place of the one that the person has in another workspace."""
        with self.writing:
            held = self.held(body)
            card_id, offer = held["card"]["id"], self.same(self.offered(held), body)
            if offer["problem"]:
                raise Refused(409, offer["problem"])
            entries = self.entries()
            here, everywhere = self.of_card(entries, card_id), self.of_card(entries, card_id, here=False)
            entry = self.stands(held, here, {})["entry"] if here else None
            live = [one for one in here if not one["onIce"]]
            as_shown = entry and (body.get("base") == entry["hash"] or (entry["scope"], bool(entry["skill"])) == (body.get("scope"), body.get("skill") is True))
            if as_shown and live and all(one["confirmed"] and (one["teamVersion"], one["teamWords"], mark_of(one)) == (str(offer["version"]), offer["words"], offer["words"]) for one in live):
                return {"entry": entry["name"], "again": True, "problems": []}
            if entry and entry["hash"] != body.get("base"):
                raise Refused(409, "Your own entry changed meanwhile. Look at it again")
            if entry:
                saved = [self.write(one, offer, body, card_id) for one in [entry] + [one for one in live if one is not entry]]
            else:
                before = [one for one in everywhere if not one["onIce"]] if body.get("scope") == "me" else []
                saved = [self.write(before[0] if before else None, offer, body, card_id)]
                for one in before[1:]:   # it has these words now from the one for everywhere
                    board_knowledge.lay_on_ice(one["name"], one["hash"], True, self.project)
                    board_keep.settled(one["name"])
            self.shared.note(card_id, seen=offer["version"], used=offer["version"], words=offer["words"], entry=made(saved[0]), aside=None)
        problems = [problem for one in saved for problem in board_keep.settled(one["name"])]
        self.forget_erased()
        board_list.renew_files()
        for one in saved:
            board_uses.settle(self.link.store, one)
        self.told()
        return {"entry": saved[0]["name"], "problems": problems}

    def write(self, entry, offer, body, card_id):
        author, workspace = offer["by"]["name"], board_knowledge.workspace_of(self.project)
        by_me = board_shared.person_id(offer["by"]) == self.shared.me()
        fields = dict({field: offer[field] for field in ("title", "description", "text", "tags", "kind")}, scope=entry["scope"] if entry and board_knowledge.holds_in(entry, self.project) else body.get("scope"))
        if offer["kind"] == "recipe" and isinstance(body.get("skill"), bool):
            fields["skill"] = body["skill"]
        source = {"fromBy": "you" if by_me else author, "fromWords": "" if by_me else author, "fromDate": str(offer["at"])[:10]}
        team = dict(source, teamCard=card_id, teamKey=self.link.team_key(), teamVersion=offer["version"], teamWords=offer["words"], teamFrom="" if by_me else author, onIce="")
        new = not entry and offer["kind"] == "recipe"
        try:
            return board_knowledge.save(fields, self.project, name=entry["name"] if entry else None, base=entry["hash"] if entry else None, source=dict(source, fromWorkspace=workspace), own_tokens=self.link.own_tokens, elsewhere=True,
                                        avoid=board_skills.names_taken(fields["scope"], workspace) if new and fields.get("skill") else (), never=board_skills.COMMANDS if new else (), check=board_skills.refuse_commands, team=team)
        except OSError as error:
            raise Refused(500, "your knowledge could not be written: " + (error.strerror or type(error).__name__) + ". It is as it was before")

    def put_aside(self, body):
        """{card, version}: not for this person, or for one who uses it: they keep the words they have. It can be taken later."""
        held = self.held(body)
        self.shared.note(held["card"]["id"], aside=held["card"]["summary"]["version"] if type(body.get("version")) is not int else body["version"])
        self.shared.said_changed()
        return {}

    def keep_as_own(self, body):
        """{name, base}: the entry belongs to no card of a team any more. Its words stay, and who wrote them, and the card says that the person kept them."""
        name = body.get("name")
        if self.of_another(board_knowledge.read(name)):
            raise Refused(409, board_team.OF_ANOTHER_TEAM)
        card_id = board_knowledge.read(name)["teamCard"]
        try:
            entry = board_knowledge.tie(name, dict(NO_TIE, teamKept=card_id), base=body.get("base") or "-")
        except OSError as error:
            raise Refused(500, "your knowledge could not be written: " + (error.strerror or type(error).__name__))
        if card_id in self.shared.cards:
            self.shared.note(card_id, used=None, words=None, entry=None, aside=self.shared.cards[card_id]["card"]["summary"]["version"])
        board_list.renew_files()
        self.told()
        return {"entry": entry["name"]}

    # What its owner does.

    def set_old(self, body):
        """{card, on}: it is in use no more, and back. A rule needs a second yes again then."""
        rule = self.held(body)["card"]["sort"] == "rule"
        return self.shared.change("state", body, state=OLD if body.get("on") is True else WAITING if rule else IN_USE)

    def erase(self, body):
        """{card, version}: the words of an older version go, everywhere."""
        self.held(body)
        return self.shared.change("erase", body, version=body.get("version"))

    def older(self, body):
        """{card, version}: an older version, read from the hub at each look, since this board keeps none."""
        card, number = self.held(body)["card"], body.get("version")
        if type(number) is not int or number < 1:
            raise Refused(400, "version is a number")
        return {"words": words_of(card, self.link.ask_hub("GET", "/api/shared/card?id=" + card["id"] + "&version=" + str(number)).get("version"))}
