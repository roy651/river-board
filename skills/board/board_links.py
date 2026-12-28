"""Work cards of a team card: `WorkCards`, one part of board_shared.SharedCards. An ordinary card of the person's board carries `teamCard`
{id: the team card, link: this link's own id on the hub, inTeam: the team's key}, and the team card lists it with whose it is, its label, title and state.

Only this board tells the hub how its cards stand. `follow` compares each with what the hub holds (the board's copy of the team card) and sends what differs through
the outbox, so it also goes out after the hub was away. Of each card one change waits there at most, the last. A card that the team does not see
(private, held back, or while nothing is shared) tells its state and nothing else. So does every work card of a backlog card: no page shows more of it there.

A backlog card (board_backlog.py) hears more: that its work card is done, and that it was opened again. A work card of one that is deleted, or archived unfinished, says nothing:
the page asks the person first whether they give it back.

Linking and taking off need the hub's answer at once, and are the page's own acts. `check_writes` keeps `teamCard` as it is in every other write."""

import hashlib
import re
import secrets

import board_items
import board_team
from board_cards import Refused, is_on_ice, label_of, recurring

LINK, UNLINK = "/api/shared/link", "/api/shared/unlink"  # their paths in the outbox
TAKE, FINISH = "/api/shared/take", "/api/shared/done"  # of a backlog card, when its work card is opened again, or done
PATHS = (LINK, UNLINK, TAKE, FINISH)
BACKLOG = "backlog"
DONE, ON_ICE = "done", "on ice"
LABEL_MOST, TITLE_MOST = 20, 500  # as the hub has them


def link_of(card):
    """`teamCard` of these fields, or None."""
    found = card.get("teamCard")
    return found if isinstance(found, dict) and found.get("id") and found.get("link") else None


def check_writes(store, writes, merge):
    """A batch from the board's general address changes no `teamCard`: a session that writes a card whole and left it out gets it back, and any other value is refused. The
    caller holds the store's lock."""
    for write in writes:
        data = write.get("data")
        if write.get("collection") != "streams" or write.get("op") not in ("set", "update", "add") or not isinstance(data, dict):
            continue
        doc = store.get("streams", str(write.get("doc_id", ""))) if write["op"] != "add" else None
        held = doc["data"].get("teamCard") if doc else None
        after = (merge(doc["data"], data) if doc and write["op"] == "update" else data).get("teamCard", held)
        if after != held:
            raise Refused(403, "teamCard ties a card to a card of the team: only the person does that, on the board's page")
        if held and write["op"] == "set":
            write["data"] = dict(data, teamCard=held)


def state_of(card_id, card, items):
    """How the card stands, as the page groups it, and until when it is parked. Of a private card the team hears no date (WorkCards.told)."""
    mine = dict(card, id=card_id)
    if is_on_ice(card):
        return ON_ICE
    if card.get("archived") or card.get("state") == DONE:
        return DONE
    if board_items.moves_up(mine, items):
        return "you"
    due = str(card.get("due") or "") if card.get("state") == "parked" else ""
    return "parked until " + due[5:10] if re.match(r"\d{4}-\d\d-\d\dT", due) else "parked" if board_items.parks_itself(mine, items) else str(card.get("state") or "idle")[:20]


def left_unfinished(card):
    """Archived, and neither done nor on ice."""
    return bool(card.get("archived")) and card.get("state") != DONE and not is_on_ice(card)


class WorkCards:
    def __init__(self, shared):
        self.shared, self.link_to_hub = shared, shared.link
        self.refused = {}  # link id -> what the hub did not take of it: not sent again. Of a backlog card, its id -> (the state, the card's stamp)
        self.leaving = False  # the board leaves the team: of every card it tells the state alone from then on
        self.giving = set()  # the backlog cards the person gives back just now

    @property
    def store(self):
        return self.link_to_hub.store

    def mine(self, team_card=None):
        """The cards of this board on a team card of this team, or on any."""
        with self.store.lock:
            ours = self.link_to_hub.whose()
            return [doc for doc in self.store.docs["streams"].values() if link_of(doc["data"]) and team_card in (None, link_of(doc["data"])["id"]) and ours(link_of(doc["data"]))]

    def told(self, card_id, view, backlog=False):
        """What the hub is told of this card. It has a label and a title only when the team sees the card on the team's page as well; an archived one is
        judged as before it was archived."""
        card, items = view["cards"][card_id], view["items"].get(card_id, [])
        open_view = dict(view, cards=dict(view["cards"], **{card_id: dict(card, archived=False)}))
        status, _, form = self.link_to_hub.judge(card_id, open_view) if self.link_to_hub.sharing_on() else ("excluded", "", None)
        told = {"state": state_of(card_id, card, items), "private": True}
        label = label_of(card)
        if status != "shared" or not label or self.leaving:
            told["state"] = "parked" if told["state"].startswith("parked") else told["state"]
        elif not backlog:
            told.update(private=False, workCard=card_id, label=label[:LABEL_MOST], title=str(form.get("title") or label)[:TITLE_MOST])
        return told

    @staticmethod
    def as_held(entry):
        """What the hub holds of a link, in the form of `told`."""
        held = {"state": entry.get("state"), "private": entry.get("private") is True}
        return held if held["private"] else dict(held, workCard=entry.get("card"), label=entry.get("label"), title=entry.get("title"))

    # What the person does.

    def link(self, body):
        """{card, work, press}: one of the person's cards becomes a work card of this team card."""
        team_card, press = self.shared.held(body)["card"]["id"], self.shared.press_of(body)
        with self.store.lock:
            doc = self.store.get("streams", body.get("work")) if isinstance(body.get("work"), str) else None
            why = ("no such card on this board" if doc is None else "a team card is no work card" if doc["data"].get("team") is not None else "a recurring card is never done" if recurring(doc)
                   else "it is archived" if doc["data"].get("archived") else "")
            before = link_of(doc["data"]) if doc else None
        if before and before["id"] == team_card and self.link_to_hub.is_ours(before):
            return {"work": doc["id"], "again": True}
        if why or before:
            raise Refused(409, why or "it is a work card of another team card already")
        ref = {"id": team_card, "link": "work-" + hashlib.sha256((press + "\n" + doc["id"]).encode("utf-8")).hexdigest()[:24],  # the same for the same press
               "inTeam": self.link_to_hub.key_now()}
        self.unqueue(ref)
        try:  # an id of its own for each try, since one that was undone in between is no repeated press for the hub
            self.shared.to_hub("link", press + "-" + secrets.token_hex(4), card=team_card, link=ref["link"], **self.told(doc["id"], self.link_to_hub.view(), self.is_backlog(team_card)))
        except Refused as refusal:
            if refusal.status == 502:  # it may have arrived, and nobody here would follow it: its title would stay
                self.queue(UNLINK, ref)
            raise
        try:
            self.store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": {"teamCard": ref}}])
        except Refused:  # deleted meanwhile
            self.queue(UNLINK, ref)
            raise
        return {"work": doc["id"]}

    def take_off(self, body):
        """{card, link, press}: a work card comes off. The hub lets its member do that, the owner and an admin. The card itself stays as it is."""
        self.shared.to_hub("unlink", self.shared.press_of(body), card=self.shared.held(body)["card"]["id"], link=body.get("link"))
        return {}

    # Following the cards.

    def follow(self):
        """Tells the hub of each linked card that stands otherwise than the hub has it."""
        if self.store is None or not self.shared.on_team():
            return
        mine = self.mine()
        if not mine:
            return
        view, waiting = self.link_to_hub.view(), {entry["body"]["link"]: entry["body"] for entry in self.link_to_hub.read_outbox() if entry["path"] == LINK}
        for doc in mine:
            ref, held = link_of(doc["data"]), self.shared.cards.get(link_of(doc["data"])["id"])
            there = next((entry for entry in held["card"].get("links") or [] if entry["id"] == ref["link"]), None) if held else None
            if there is None or doc["id"] not in view["cards"]:
                continue  # not read from the hub yet, or taken off: `gone` hears of that
            if held["card"].get("kind") == BACKLOG:
                self.follow_state(doc, held["card"])
            told, last = self.told(doc["id"], view, self.is_backlog(ref["id"])), waiting.get(ref["link"])
            if self.is_backlog(ref["id"]) and left_unfinished(doc["data"]):
                told["state"] = there["state"]  # the person is asked first
            as_sent = {key: value for key, value in last.items() if key not in ("card", "link", "clientId")} if last else self.as_held(there)
            if told != as_sent and told != self.refused.get(ref["link"]):
                self.queue(LINK, ref, **told)

    def as_now(self, entry):
        """An entry of the outbox as it goes out: the card is looked at anew, by the rules of this moment, so that no title goes out that waited there while the card became
        private. Of a card that is gone, or whose person is asked first (left_unfinished), the state stays the one that waited."""
        if entry["path"] != LINK or self.store is None:
            return entry
        body = entry["body"]
        doc = next((doc for doc in self.mine(body["card"]) if link_of(doc["data"])["link"] == body["link"]), None)
        told = self.told(doc["id"], self.link_to_hub.view(), self.is_backlog(body["card"])) if doc else {"private": True}
        if doc is None or self.is_backlog(body["card"]) and left_unfinished(doc["data"]):
            told["state"] = body["state"]
        return dict(entry, body=dict(told, card=body["card"], link=body["link"], clientId=body["clientId"]))

    def before_leaving(self):
        """The team keeps the work cards of one who leaves, and no title of a card it does not see any more. The hub does the same for one whom an admin removes."""
        self.leaving = True
        self.follow()

    def follow_state(self, doc, card):
        """A backlog card is done once its work card is, and taken again when that one was opened again."""
        if (card.get("taker") or {}).get("id") != self.shared.me() or card["state"] not in ("taken", DONE):
            return
        wanted = card["state"] if left_unfinished(doc["data"]) else DONE if doc["data"].get("state") == DONE else "taken"  # of one left unfinished nothing goes out, nor what waits
        waiting = [DONE if entry["path"] == FINISH else "taken" for entry in self.link_to_hub.read_outbox() if entry["path"] in (TAKE, FINISH) and entry["body"]["card"] == card["id"]]
        if (waiting[-1] if waiting else card["state"]) == wanted or self.refused.get(card["id"]) == (wanted, card["stamp"]):
            return
        others = lambda outbox: [entry for entry in outbox if entry["path"] not in (TAKE, FINISH) or entry["body"]["card"] != card["id"]]
        self.link_to_hub.change_outbox(others)
        if card["state"] != wanted:
            self.to_outbox(FINISH if wanted == DONE else TAKE, {"card": card["id"]})

    def queue(self, path, ref, **told):
        """One change of a link waits at most: this one takes the place of an earlier one."""
        self.unqueue(ref)
        self.to_outbox(path, dict(told, card=ref["id"], link=ref["link"]))

    def unqueue(self, ref):
        self.link_to_hub.change_outbox(lambda outbox: [entry for entry in outbox if entry["path"] not in (LINK, UNLINK) or entry["body"]["link"] != ref["link"]])

    def is_backlog(self, team_card):
        return self.shared.kind_of(team_card) == BACKLOG

    def to_outbox(self, path, body):
        try:
            self.link_to_hub.queue(path, body)
        except Refused:
            pass  # not on a team any more

    def answered(self, entry, status):
        """The hub answered a change from the outbox. One it does not take for good is not tried again: the card or the link is gone there, or this member may not."""
        if status != 200 and entry["path"] == LINK:
            self.refused[entry["body"]["link"]] = {key: value for key, value in entry["body"].items() if key not in ("card", "link", "clientId")}
        elif status != 200 and entry["path"] in (TAKE, FINISH):
            held = self.shared.cards.get(entry["body"]["card"])
            self.refused[entry["body"]["card"]] = (DONE if entry["path"] == FINISH else "taken", held["card"]["stamp"] if held else None)
        self.shared.look_again(entry["body"]["card"])

    def deleted(self, doc):
        """The store's hook: a card is deleted. Called with the store's lock held."""
        ref = link_of(doc["data"])
        if ref and self.link_to_hub.is_ours(ref) and not self.is_backlog(ref["id"]):  # of a backlog card the person is asked first, and how it stood stays
            try:
                self.queue(UNLINK, ref)
            except board_team.LocalFile:
                print("A deleted card stays on a team card of the team: the outbox is in use", flush=True)

    def lost(self, team_card, said=""):
        """The person has this backlog card no more: their work card is like any other again, its chat says why, and the team keeps nothing of it."""
        said = said or ("Given back to the backlog of the team." if team_card in self.giving else "Its card in the backlog of the team is not yours any more.")
        with self.store.lock:
            for doc in self.mine(team_card):
                self.queue(UNLINK, link_of(doc["data"]))
                self.store.write([{"op": "update", "collection": "streams", "doc_id": doc["id"], "data": {"teamCard": None}}, board_team.talk(doc["id"], "board", "update", said, board_team.now_text())])

    def gone(self, team_card, links=None):
        """These links of a team card, or all when it is gone or the board left the team, are no more: the cards are like any other again."""
        if self.store is None:
            return
        with self.store.lock:
            off = [doc["id"] for doc in self.mine(team_card) if links is None or link_of(doc["data"])["link"] in links]
            if off:
                self.store.write([{"op": "update", "collection": "streams", "doc_id": card_id, "data": {"teamCard": None}} for card_id in off])
