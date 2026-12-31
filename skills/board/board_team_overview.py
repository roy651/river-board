"""The team's morning overview on this board (0.64.0): the person's yes to write it, the task when the team server asks this board,
the copy everybody has, and the line "Only for you". The team server decides who writes and when, and keeps the texts
(river_hub.TeamOverviews).

.claude/board/team_overview.json, readable by the owner only, for the team in `team` alone:
  team      which team this is for (TeamLink.team_key). In another team the person has said yes to nothing
  write     the person lets their agent write the team's overview. Only a press on the board's page sets it
  untold    the team server may hold a yes that does not count here: the person took it back, or its answer to the press never came. It is told
  turns     {day, team, only}: how often the agent was asked on this day (UTC)
  only      the person wants "Only for you" in their digest. The team server never hears of it
  hidden    the day whose overview the person folded away on the team's page
  task      the key of the task under way: after a stop of this server the task is given back
  stopped   the day on which the person stopped their agent: it is not asked again that day
  error     {day, text}: why this board's last try brought no overview
  view      what the team server said last: when the next one comes, who may write, who writes, and the overviews of the last 7 days
  own       {day, lines, error}: "Only for you" of that day

The team server says in each answer to the roster's read whether it asks this board (`asked` in the view). Then a thread takes the
task with a key it made itself, has the agent write from what the server gave (board_team_overview_turn.py), and brings the lines.
Nothing of this board goes into it. The yes is looked at before the agent starts, while it writes and once more, under `sending`,
before the lines go out: the press that takes it back waits for that lock, so after it nothing is sent.

An overview is colleagues' words: it is shown on the page and on the digest's card, whose agents' view leaves it out
(board_passed.holds_team_part), and no session is handed it. The recurring digest card makes the day's card as before. Its first part is
kept as the team server has the overview: put in when it comes, changed when lines go, taken off when it is removed (sync_digest).
"""

import json
import secrets
import sys
import threading
import time
from datetime import datetime, timezone

import board_overview
import board_share
import board_team_overview_turn
import snapshot
from board_cards import Refused
from board_closed import Failed, Stopped

FILE = "team_overview.json"
HUB = "/api/teamoverview/"
SEND_AGAIN_SECONDS, SEND_AGAIN_MOST_SECONDS = 5, 60
SEND_FOR_SECONDS = 15 * 60       # the server gives the task to another board after 20 minutes
PAUSE_SECONDS, PAUSE_MOST_SECONDS = 15, 15 * 60  # after a refusal of the team's server the board asks again after a pause, twice as long each time
TAKE_TRIES = 3
TURNS_A_DAY = 3                  # of the agent, for the team and for "Only for you" each, whatever the team's server asks
OLDER_SERVER = "The team's server needs an update for this: river-board 0.64.0."
NOT_ASKED = "The board's server stopped while the overview was written."


class Turn:
    """What the agent writes now, for the team this board was on then: "team" with the task's key, or "only"."""

    def __init__(self, kind, team):
        self.kind, self.team, self.key, self.ended = kind, team, secrets.token_hex(16), threading.Event()
        self.cards, self.went_wrong = None, False


class TeamOverview:
    def __init__(self, link, files):
        """`files`: board_team, for how a file of the team is read and written."""
        self.link, self.files, self.path = link, files, link.board_dir / FILE
        self.lock, self.sending = threading.RLock(), threading.Lock()  # nothing is asked of the store or the server under `lock`
        self.telling = threading.Lock()     # one yes, or its end, goes to the server at a time
        self.turn = None
        self.data = None
        self.pause, self.ask_again_at = PAUSE_SECONDS, 0

    # What the board keeps.

    def kept(self):
        """The file's content for the present team. What another team left is not used."""
        with self.lock:
            if self.data is None:
                data = self.files.read_file(self.path, {})
                self.data = data if isinstance(data, dict) else {}
            key = self.link.team_key()
            if self.data.get("team") != key:
                self.data = {"team": key}
            return self.data

    def change(self, turn=None, **fields):
        """Writes these fields. What a `turn` found out counts only while the board is on the team it wrote for."""
        with self.lock:
            kept = self.kept()
            if not kept["team"] or turn and turn.team != kept["team"]:
                return
            self.data = dict(kept, **fields)
            self.files.private_write(self.path, self.data)
        self.link.store.tell_pages("teamoverview", {})

    def forget(self):
        """The board leaves the team."""
        with self.lock:
            self.end_turn()
            self.data = {}
            self.path.unlink(missing_ok=True)

    def view(self):
        return None if self.link.removed() else self.kept().get("view")

    def today(self):
        """Today's overview, or None: there is none, or it was removed."""
        view = self.view() or {}
        newest = next(iter(view.get("overviews") or []), None)
        return newest if newest and newest["day"] == view["today"] and newest["lines"] else None

    # What the team server says.

    def heard(self, view):
        """With each roster. None from a server before 0.64.0: then the page shows nothing of this."""
        try:
            if view != self.kept().get("view"):
                self.change(view=view)
            self.sync_digest()
            self.look()
        except Exception as error:  # the roster and the cards go on
            print("The team's overview was not looked at: " + repr(error), file=sys.stderr, flush=True)

    def tell(self, act, **body):
        """A change on the team server, whose answer has the new view."""
        try:
            answer = self.link.ask_hub("POST", HUB + act, body)
        except Refused as refusal:
            raise Refused(409, OLDER_SERVER) if refusal.status == 404 and str(refusal) == "no such address" else refusal
        if answer["overview"] != self.kept().get("view"):
            self.change(view=answer["overview"])
        return answer

    def look(self):
        """Does what is due: a yes taken back that the server has not heard, a task a stopped server left, the overview, the person's own line."""
        kept = self.kept()
        if self.turn or self.view() is None:
            return
        ask_server = time.monotonic() >= self.ask_again_at
        if ask_server and kept.get("untold"):
            with self.telling:
                if self.kept().get("untold"):
                    self.tell_off()
        if ask_server and kept.get("task"):
            self.give_back(kept["task"], "error")
        asked = self.may_write() and self.view()["asked"] and kept.get("stopped") != self.view()["today"] and self.turns("team") < TURNS_A_DAY
        kind = "team" if ask_server and asked else "only" if self.only_due() and self.turns("only") < TURNS_A_DAY else None
        if kind is None or board_team_overview_turn.writer(self.link.store)[1]:
            return
        with self.lock:
            if self.turn:
                return  # another thread was quicker
            turn = self.turn = Turn(kind, kept["team"])
        threading.Thread(target=self.run, args=(turn,), daemon=True).start()

    def refused(self):
        """The server refused, or did not answer, a request nobody pressed for."""
        self.ask_again_at = time.monotonic() + self.pause
        self.pause = min(2 * self.pause, PAUSE_MOST_SECONDS)

    def accepted(self):
        self.pause, self.ask_again_at = PAUSE_SECONDS, 0

    def turns(self, kind):
        turns = self.kept().get("turns") or {}
        return turns.get(kind, 0) if turns.get("day") == utc_day() else 0

    def count(self, turn):
        """Before the agent is asked."""
        self.change(turn, turns=dict({kind: self.turns(kind) for kind in ("team", "only")}, day=utc_day(), **{turn.kind: self.turns(turn.kind) + 1}))

    def may_write(self):
        view = self.view()
        return self.kept().get("write") is True and bool(view) and view["mine"] and not self.link.leaving()

    def only_due(self):
        """Once a day, when the overview of the day is there."""
        kept, today = self.kept(), self.today()
        return kept.get("only") is True and today is not None and (kept.get("own") or {}).get("day") != today["day"]

    # The turns.

    def end_turn(self, kind=None):
        """Ends the turn under way, of this kind or of any. Its thread sees it at once and ends the agent."""
        with self.lock:
            turn = self.turn
            if turn and kind in (None, turn.kind):
                turn.ended.set()
                return turn

    def run(self, turn):
        try:
            self.write_for_team(turn) if turn.kind == "team" else self.write_for_person(turn)
        except Stopped:
            pass
        except Exception as error:
            print("The turn for the overview failed: " + repr(error), file=sys.stderr, flush=True)
        finally:
            with self.lock:
                self.turn = None
            self.link.store.tell_pages("teamoverview", {})
        if not turn.went_wrong:  # after a failed try the next look comes with the next roster
            self.heard(self.kept().get("view"))

    def write_for_team(self, turn):
        stopped = lambda: turn.ended.is_set() or not self.may_write()
        self.change(turn, task=turn.key, error=None)
        given = self.take(turn)
        if given is None:
            self.change(turn, task=None)
            return
        turn.cards = len(given["cards"])
        self.link.store.tell_pages("teamoverview", {})
        try:
            self.count(turn)
            lines = board_team_overview_turn.team_lines(self.link.store, given, stopped)
            self.send(turn, lines, stopped)
            self.change(turn, task=None)
        except Stopped:
            raise  # the press told the server
        except Failed as failure:
            self.failed(turn, str(failure))
        except Exception:
            self.failed(turn, "The board's server failed.")
            raise

    def take(self, turn):
        """What the overview is written from, or None: another board was quicker, no card changed, or the server does not answer."""
        for tries_left in range(TAKE_TRIES - 1, -1, -1):
            try:
                given = self.tell("take", key=turn.key).get("input")
                self.accepted()
                return given
            except self.files.HubDown:
                if not tries_left:
                    turn.went_wrong = True
                    self.refused()
                    raise  # the key stays in the file, and the next look gives the task back
                turn.ended.wait(2)
            except Refused:
                turn.went_wrong = True
                self.refused()
                return None

    def send(self, turn, lines, stopped):
        """Brings the lines. A server that does not answer is asked again with the same key, which brings one overview at most."""
        deadline, pause = time.monotonic() + SEND_FOR_SECONDS, SEND_AGAIN_SECONDS
        while True:
            with self.sending:
                if stopped():
                    raise Stopped()
                try:
                    self.tell("save", key=turn.key, lines=lines)
                    return
                except self.files.HubDown:
                    if time.monotonic() > deadline:
                        raise Failed(502, "The team's server did not answer.")
                except Refused as refusal:
                    if refusal.status == 409:
                        return  # the time was over, and another board writes it
                    raise Failed(502, "The team's server did not take it: " + str(refusal) + ".")
            turn.ended.wait(pause)
            pause = min(2 * pause, SEND_AGAIN_MOST_SECONDS)

    def failed(self, turn, why):
        turn.went_wrong = True
        self.change(turn, error={"day": (self.view() or {}).get("today"), "text": why})
        self.give_back(turn.key, "error")

    def give_back(self, key, why):
        """The task is free for another board. While the server does not answer, the key stays in the file and the next look tries again."""
        try:
            self.tell("stop", key=key, why=why)
        except self.files.HubDown:
            self.refused()
            return
        except Refused:
            self.refused()
        self.change(task=None)

    def write_for_person(self, turn):
        """"Only for you", from the overview and the person's own cards, private ones too. One turn a day, whatever comes of it."""
        import board  # board.py imports the server, which imports the team link
        store, today = self.link.store, self.today()
        stopped = lambda: turn.ended.is_set() or self.kept().get("only") is not True
        if today is None:
            return
        self.count(turn)
        self.change(turn, own={"day": today["day"], "lines": [], "error": NOT_ASKED})
        with store.lock:
            docs = {name: [dict(doc["data"], id=doc["id"]) for doc in store.for_agents(name)] for name in snapshot.COLLECTIONS}
        cards = board_overview.build_input(docs, "7d", datetime.now(timezone.utc), store.home_session())
        try:
            own = {"day": today["day"], "error": None, "lines": board_team_overview_turn.only_lines(store, [line["text"] for line in today["lines"]], cards, stopped)}
        except Failed as failure:
            own = {"day": today["day"], "lines": [], "error": str(failure)}
        except Stopped:
            own = None  # turned on again today, it may be written
        self.change(turn, own=own)

    # The page. Every act is a press of the person's, but `read`.

    def act(self, act, body):
        acts = {"read": lambda body: None, "write": self.set_write, "only": self.set_only, "stop": self.stop, "hide": self.hide, "remove": self.remove, "settings": self.settings}
        if act not in acts:
            raise Refused(404, "no such address")
        self.link.require_team()
        acts[act](body)
        return self.for_page()

    def for_page(self):
        kept, view = self.kept(), self.view()
        adapter, why = board_team_overview_turn.writer(self.link.store)
        with self.lock:
            turn = self.turn
        error, own = kept.get("error") or {}, kept.get("own") or {}
        today = (view or {}).get("today")
        return {"view": view, "write": self.may_write(), "only": kept.get("only") is True, "hidden": kept.get("hidden"), "untold": kept.get("untold") is True, "agent": adapter.SHORT_NAME, "why": why,
                "writing": {"cards": turn.cards} if turn and turn.kind == "team" and turn.cards is not None else None, "error": error.get("text") if error.get("day") == today else None,
                "ownError": own.get("error") if own.get("day") == today and not (turn and turn.kind == "only") else None}

    @staticmethod
    def wanted(body):
        if not isinstance(body.get("on"), bool):
            raise Refused(400, "on is true or false")
        return body["on"]

    def can_run(self):
        why = board_team_overview_turn.writer(self.link.store)[1]
        if why:
            raise Refused(409, why)

    def set_write(self, body):
        """The yes counts once the team server has it. Its end counts here at once, whether the server answers or not."""
        if self.wanted(body):
            self.can_run()
            with self.telling:
                self.change(untold=True)  # until its answer is here: without one the server is told that the yes does not count
                try:
                    self.tell("allow", on=True)
                except self.files.HubDown:
                    raise
                except Refused:
                    self.change(untold=False)
                    raise
                self.change(write=True, untold=False, error=None)
            self.accepted()
            self.look()
            return
        self.change(write=False, untold=True)
        self.end_turn("team")
        with self.sending:  # lines that were on their way when the press came are there now, or never go out
            pass
        self.accepted()  # an older pause does not hold up a press
        with self.telling:
            self.tell_off()

    def tell_off(self):
        """A later look tells it when the server does not take it now: with the next roster when it did not answer, after a pause when it refused."""
        try:
            self.tell("allow", on=False)
            self.change(untold=False)
        except self.files.HubDown:
            pass
        except Refused:
            self.refused()

    def set_only(self, body):
        if self.wanted(body):
            self.can_run()
        self.change(only=body["on"])
        if body["on"]:
            self.look()
        else:
            self.end_turn("only")

    def stop(self, body):
        """The person stops their agent for today. The next open board writes."""
        turn = self.end_turn("team")
        if turn:
            with self.sending:
                pass
            self.change(stopped=(self.view() or {}).get("today"))
            self.give_back(turn.key, "stopped")

    def hide(self, body):
        self.change(hidden=body.get("day") if isinstance(body.get("day"), str) else None)

    def remove(self, body):
        self.tell("remove", day=body.get("day"))
        self.sync_digest()

    def settings(self, body):
        self.tell("settings", **{key: body[key] for key in ("on", "at", "days", "zone") if key in body})
        self.sync_digest()

    # The morning digest's card.

    def comes_today(self, now=None):
        """Whether the team has an overview today, so that the digest asks for none of its own."""
        view = self.view()
        if not view or not view["on"] or not view["writers"]:
            return False
        zone = zone_of(view["zone"])
        day = (now or datetime.now(timezone.utc)).astimezone(zone)
        if day.date().isoformat() == view["today"]:
            return view["state"] != "none"
        return view["days"] == "daily" or day.weekday() < 5  # the view is of an earlier day: the server was not read yet

    def sync_digest(self):
        """Makes the first part of the digests' cards what the team server has: the newest digest of the overview's day gets it, and one
        that has an overview changes or loses it with the server's."""
        view, own, store = self.view(), self.kept().get("own") or {}, self.link.store
        if view is None:
            return
        with store.lock:
            server_cards = {doc["id"]: doc["data"] for doc in store.docs["streams"].values() if board_share.is_server_card(doc["data"])}
            digests = [doc for doc in store.docs["streams"].values() if board_share.is_run_result(doc["data"]) and doc["data"].get("parent") in server_cards]
            newest = max(digests, key=lambda doc: str(doc["data"]["run"].get("at")), default=None)
            writes = []
            for doc in digests:
                blocks = [block for block in doc["data"].get("blocks") or [] if isinstance(block, dict)]
                held = next((block["day"] for block in blocks if block.get("day") and board_overview.is_overview_block(block)), None)
                at = board_overview.moment_of(doc["data"]["run"].get("at"))
                day = held or (at.astimezone(zone_of(view["zone"])).date().isoformat() if at and doc is newest else None)
                one = next((one for one in view["overviews"] if one["day"] == day and one["lines"]), None)
                if one:
                    zone = zone_of((server_cards[doc["data"]["parent"]].get("repeat") or {}).get("tz"))
                    wanted = self.blocks(one, own, zone) + [block for block in blocks if not board_overview.is_overview_block(block)]
                elif held:  # removed, turned off, or older than what the server keeps, so that no line stays which the server cannot take back
                    wanted = [block for block in blocks if not (board_overview.is_overview_block(block) and block.get("day"))]
                else:
                    continue
                if wanted != doc["data"]["blocks"]:
                    writes.append({"op": "update", "collection": "streams", "doc_id": doc["id"], "data": {"blocks": wanted}})
            if writes:
                store.write(writes)

    @staticmethod
    def blocks(one, own, zone):
        """The overview as a digest card's blocks. `overview` keeps them from every agent, `day` says that they are the team's, `cards` are those of each line
        and `own` marks what is for the person alone. A page before 0.64.0 shows them as a plain list."""
        mark = {"overview": True, "day": one["day"]}
        blocks = [dict(mark, t="h", v="The team's overview", at=one["at"]), dict(mark, t="list", v=[line["text"] for line in one["lines"]], cards=[line["cards"] for line in one["lines"]]),
                  dict(mark, t="p", v=source_words(one, zone))]
        if own.get("day") == one["day"] and own.get("lines"):
            blocks.append(dict(mark, t="list", v=own["lines"], own=True))
        return json.loads(json.dumps(blocks))


def utc_day():
    return datetime.now(timezone.utc).date().isoformat()


def zone_of(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return timezone.utc


def source_words(one, zone):
    if not one["by"]:
        return "No agent was used for this."
    at = board_overview.moment_of(one["at"]).astimezone(zone).strftime("%m-%d %H:%M")
    left_out = ", " + str(one["leftOut"]) + " more left out" if one["leftOut"] else ""
    return "Written by " + one["by"]["name"] + "'s agent, " + at + ", from " + str(one["from"]) + (" card" if one["from"] == 1 else " cards") + " the team shares" + left_out + ". It can be wrong: the cards are what counts."
