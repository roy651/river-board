"""What the usage panel shows (GET /api/usage): how much of each agent's limits is used and whether it lasts until the reset, how
fast the tokens go, and each session's context. Numbers and names only, never the text of a conversation.

Where the numbers come from:
- The limits: each agent's adapter reads them (LIMITS, a function of the board's folder that gives [{name, usedPercent, minutes,
  resetsAt}], with `group` and `at` where it has them; LIMITS_SECONDS says how often to ask, LIMITS_NOTE what the page says beside
  the agent's name). Claude Code's come with its status line (board_meters.py). An agent without LIMITS has none.
- The pace: board_pace.py, from samples of Claude's two limits. The 5 hours are judged by the last hour, the 7 days by the last day. The
  percent of the week an hour takes is that same pace, never made from tokens.
- The tokens: board_tokens.py, by the minute. Weighed by price, they give the bars and the shares.
- The coins: board_coins.py. Bob says nothing of a limit, so the person types the month's coins (meta/settings.bobQuota).

One thread looks once a minute, and at once when a page asks. A request waits for it at most ANSWER_WAIT and else answers what
there is. When a limit will be used up well before its reset, the log says so once per window and reset (`warn`), and
meta/quota keeps it for the home session's waiter, which wakes for the phone push where the person ticked that.
"""

import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_coins
import board_driver
import board_hooks
import board_login
import board_meters
import board_tokens
from board_cards import Refused
from board_meters import iso_utc, moment_of
from board_pace import SAME_RESET, STALE, Samples, even_share, forecast, in_window, is_warning, pace

LOOK_SECONDS = 60
ANSWER_WAIT = 0.2                        # seconds a request waits for a look
FRESH_SECONDS = 10                       # a look this young is not repeated for a request
ASK_SECONDS = 15 * 60                    # between two questions to an agent that has to be started for them
NOW_MINUTES = 10                         # what counts as now for the tokens a minute
WARNING = "quota"                        # the document in meta, and the kind in meta/settings.pushKinds
LIMIT_WORDS = {300: "5h", 1440: "24h", 10080: "7d"}
LOOKS_BACK = {"5h": timedelta(hours=1), "7d": timedelta(hours=24)}   # what the pace of Claude's two limits is judged by
WARNS_AFTER = {"5h": timedelta(minutes=20), "7d": timedelta(hours=3)}   # and how long it must be known for a warning: one percent in 20 minutes says little of a week


def limit_name(minutes):
    if minutes % 1440 == 0 and minutes > 1440:
        return str(minutes // 1440) + " days"
    if minutes % 60 == 0:
        return str(minutes // 60) + (" hour" if minutes == 60 else " hours")
    return str(minutes) + " minutes"


# Bob's month.

def quota_of(settings):
    """(coins, day the month starts) as the person typed them, or None."""
    quota = settings.get("bobQuota")
    return (quota["coins"], quota["day"]) if quota_problem(quota) is None and quota is not None else None


def quota_problem(quota):
    if quota is None:
        return None
    coins, day = (quota.get("coins"), quota.get("day")) if isinstance(quota, dict) else (None, None)
    if board_meters.number(coins) is None or not 0 < coins < 1e9:
        return "bobQuota.coins must be a number above 0"
    if not isinstance(day, int) or isinstance(day, bool) or not 1 <= day <= 28:
        return "bobQuota.day must be a whole number from 1 to 28"
    return None


def check_writes(writes):
    """Refuses a write of the settings with a quota that does not read."""
    for write in writes:
        data = write.get("data")
        if write.get("collection") == "meta" and str(write.get("doc_id")).lower() == "settings" and isinstance(data, dict):
            problem = quota_problem(data.get("bobQuota"))
            if problem:
                raise Refused(400, "meta/settings: " + problem)


def month_around(now, day):
    """The start of the month `now` is in and of the next one, for months that start on this day, in now's own zone."""
    start = now.replace(day=day, hour=0, minute=0, second=0, microsecond=0)
    if start > now:
        start = (start.replace(day=1) - timedelta(days=1)).replace(day=day)
    return start, (start.replace(day=28) + timedelta(days=4)).replace(day=day)


class Usage:
    def __init__(self, store, board_dir, project):
        self.store, self.board_dir, self.project = store, Path(board_dir), project
        self.lock = threading.Lock()            # over `limits` and `asked`
        self.limits = {}                        # agent -> its limits as last read, [(limit, when read)]
        self.asked = {}                         # agent -> time.monotonic() of the last question
        self.signed_out = set()                 # the agents that said so when they were to be asked
        self.samples = Samples(board_dir)
        self.tokens = board_tokens.Tokens()
        self.zone = None                        # the zone of this machine, once known
        self.coins = board_coins.Ledger(board_dir, self.day_of)
        self.wanted, self.looked = threading.Event(), threading.Condition()
        self.looks, self.looked_at, self.page_asks = 0, None, False

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        import board
        board.renew_scripts()   # a server starts anew after an update, with or without a new session of Claude Code
        while True:
            asked, self.page_asks = self.page_asks, False
            for step in (self.fill_coins, self.read_limits, self.warn) + ((self.read_tokens,) if asked else ()):
                try:
                    step()
                except Exception as error:
                    print("The usage was not read (" + step.__name__ + "): " + repr(error), file=sys.stderr, flush=True)
            with self.looked:
                self.looks += 1
                if asked:
                    self.looked_at = time.monotonic()
                self.looked.notify_all()
            self.wanted.wait(LOOK_SECONDS)
            self.wanted.clear()

    # What is read.

    def fill_coins(self):
        if self.coins.days is None:
            self.coins.fill(board_coins.on_the_board(lambda name: [doc["data"] for doc in self.store.listing(name)]))

    # A conversation says only what it cost in all so far, mostly at a turn's end. So the ledger keeps the sum at each turn's
    # beginning, and the cost of a turn that was cut off comes from the next sum the conversation gives.

    def turn_began(self, adapter, sid, total):
        if getattr(adapter, "COUNTS_COINS", False):
            self.fill_coins()
            self.coins.begin(sid, total)

    def spent(self, adapter, sid, coins):
        """A turn the board ran is over and cost this much, or None when the agent did not say."""
        if getattr(adapter, "COUNTS_COINS", False):
            self.fill_coins()
            if coins is None:
                self.coins.cut(sid, None)
            else:
                self.coins.add(datetime.now(timezone.utc), sid, coins)

    def turn_cut(self, adapter, sid, total):
        """A turn ended before its time. `total`: what the conversation last said it cost, or None."""
        if getattr(adapter, "COUNTS_COINS", False):
            self.coins.cut(sid, total)

    def conversation_loaded(self, adapter, sid, total, prompted):
        """The conversation is open again and says what it cost. `prompted`: when it was last given a prompt."""
        if getattr(adapter, "COUNTS_COINS", False):
            self.coins.settle(sid, total, prompted)

    def read_limits(self):
        """Asks each agent of this board for its limits: one that has to be started for it seldom, on a thread of its own, and
        only while a page is open."""
        for name in self.agents(self.rows()):
            adapter = agent.AGENTS[name]
            every = getattr(adapter, "LIMITS_SECONDS", ASK_SECONDS)
            if not getattr(adapter, "LIMITS", None):
                continue
            if not every:
                self.ask(adapter)
                self.note_sample(name)
            elif self.store.count("page") and not board_driver.switched_off() and time.monotonic() - self.asked.get(name, float("-inf")) >= every:
                self.asked[name] = time.monotonic()
                threading.Thread(target=self.start_and_ask, args=(adapter,), daemon=True).start()

    def start_and_ask(self, adapter):
        """Asks an agent that has to be started for it, but not one that is signed out and would open a login page."""
        out = board_login.signed_out(adapter)
        with self.lock:
            (self.signed_out.add if out else self.signed_out.discard)(adapter.NAME)
        if not out:
            self.ask(adapter)

    def ask_soon(self, adapter):
        """The person signed in to the agent: it is asked with the next look."""
        self.asked.pop(adapter.NAME, None)
        with self.lock:
            self.signed_out.discard(adapter.NAME)
        self.wanted.set()

    def ask(self, adapter):
        """An answer that fails leaves the last figures, which then show their age."""
        now, found = datetime.now(timezone.utc), adapter.LIMITS(self.project)
        limits = [limit for limit in found or [] if board_meters.number(limit.get("usedPercent")) is not None and isinstance(limit.get("minutes"), int) and limit["minutes"] > 0]
        with self.lock:
            if limits:
                self.limits[adapter.NAME] = [dict(limit, at=limit.get("at") or now, resetsAt=limit["resetsAt"] if isinstance(limit.get("resetsAt"), datetime) else moment_of(limit.get("resetsAt"))) for limit in limits]

    def note_sample(self, name):
        with self.lock:
            limits = {LIMIT_WORDS.get(limit["minutes"]): limit for limit in self.limits.get(name, [])}
        known = {key: (limits[word]["usedPercent"], limits[word]["resetsAt"]) for key, word in (("h5", "5h"), ("d7", "7d")) if word in limits}
        if known:
            self.samples.add(max(limit["at"] for limit in limits.values()), known)

    def read_tokens(self):
        self.tokens.look([(agent.AGENTS[row["agent"]], row["sid"], row["folder"] or self.project) for row in self.rows()
                          if hasattr(agent.AGENTS.get(row["agent"]), "usage_files")])

    def rows(self):
        """The session rows (board_doctor.session_report) of the sessions on this board, with an id that can name a file, an older
        record without an agent as the board's own. A session of an agent with a waiter that only started in this folder is on no
        board until the person connects it (board_connect.py) or it listens."""
        with self.store.lock:
            named = set(map(str, self.store.claude_ids.values()))
        found = [dict(row, agent=row["agent"] or agent.current().NAME) for row in self.store.session_rows() if board_hooks.SESSION_ID.match(row["sid"])]
        return [row for row in found if row.get("since") or row.get("heard") or row["sid"] in named or getattr(agent.AGENTS.get(row["agent"]), "REPLIES_THROUGH_HOOKS", False)]

    def agents(self, rows):
        """The agents of this board's sessions: those of the last day, and those the board runs."""
        day_ago = datetime.now(timezone.utc) - timedelta(days=1)
        found = {row["agent"] for row in rows if self.at_work(row, day_ago)}
        if self.store.driver:
            found |= {adapter.NAME for adapter in self.store.driver.agents_here().values()}
        return [name for name in agent.AGENTS if name in found]

    @staticmethod
    def at_work(row, since):
        """Whether the session listens or was heard of since then."""
        times = [moment_of(row.get(key)) for key in ("start", "stop", "prompt", "since", "heard")]
        return row.get("listening") is True or any(at and at >= since for at in times)

    # The answer.

    def answer(self, zone_name=""):
        """What the page shows. `zone_name` is the zone it shows times in, which says when today began."""
        with self.looked:
            if self.looked_at is None or time.monotonic() - self.looked_at > FRESH_SECONDS:
                before, self.page_asks = self.looks, True
                self.wanted.set()
                self.looked.wait_for(lambda: self.looks > before, ANSWER_WAIT)
        now = datetime.now(timezone.utc)
        zone = self.zone_named(zone_name) or self.machine_zone()
        rows = self.rows()
        agents = self.agents_now(now, rows)
        return {"at": iso_utc(now), "agents": agents, "burn": self.burn(now.astimezone(zone), agents, rows), "sessions": self.sessions(now.astimezone(zone), rows),
                "reading": self.looked_at is None}

    def agents_now(self, now, rows):
        found = []
        for name in self.agents(rows):
            adapter = agent.AGENTS[name]
            coins = getattr(adapter, "COUNTS_COINS", False)
            limits = self.coin_limits(now) if coins else self.limits_now(name, now)
            if limits or getattr(adapter, "LIMITS", None):
                note = ("coins, what the board runs" if quota_of(self.settings()) else "coins, no limit known") if coins else getattr(adapter, "LIMITS_NOTE", "")
                found.append({"agent": name, "name": adapter.SHORT_NAME, "letters": adapter.LETTERS, "note": note, "limits": limits, "signedOut": name in self.signed_out})
        return found

    def limits_now(self, name, now):
        with self.lock:
            limits = list(self.limits.get(name, []))
        return [self.limit_now(limit, name, now) for limit in limits]

    def limit_now(self, limit, name, now):
        used, minutes, resets = limit["usedPercent"], limit["minutes"], limit["resetsAt"]
        word = LIMIT_WORDS.get(minutes, str(minutes) + "m")
        group = limit.get("group")
        an_hour, known_for_long = None, False
        if word in LOOKS_BACK and not group and not getattr(agent.AGENTS[name], "LIMITS_SECONDS", ASK_SECONDS):
            key = {"5h": "h5", "7d": "d7"}[word]
            points = self.samples.points(key) + [(limit["at"], used, resets)]
            used = max([used] + [figure for _, figure, _ in in_window(points)])
            an_hour, known_for_long = pace(points, LOOKS_BACK[word]), pace(points, LOOKS_BACK[word], WARNS_AFTER[word]) is not None
        shown = {"id": (group.split()[0].lower() + "-" if group else "") + word, "label": (group + ", " if group else "") + limit_name(minutes),
                 "used": round(max(0, min(100, used)), 1), "resets": iso_utc(resets) if resets else None,
                 "even": even_share(resets, timedelta(minutes=minutes), now), "forecast": forecast(used, limit["at"], resets, an_hour, now),
                 "at": iso_utc(limit["at"]), "amount": None}
        return dict(shown, warning=known_for_long and is_warning(shown), perHour=None if an_hour is None else round(an_hour, 2))

    def coin_limits(self, now):
        """The coins of today and of the month, with a percent once the person typed the month's quota."""
        here, quota = now.astimezone(self.machine_zone()), quota_of(self.settings())
        today = here.strftime("%Y-%m-%d")
        plain = {"used": None, "resets": None, "even": None, "forecast": {"state": "unknown", "at": None}, "at": iso_utc(now), "warning": False, "perHour": None}
        first = dict(plain, id="today", label="today", amount={"used": round(self.coins.spent(today, today), 2), "of": None, "unit": "coins"})
        start, end = month_around(here, quota[1] if quota else 1)
        spent = self.coins.spent(start.strftime("%Y-%m-%d"), today)
        month = dict(plain, id="month", label="this month", amount={"used": round(spent, 2), "of": quota[0] if quota else None, "unit": "coins"})
        if quota:
            used, hours = 100 * spent / quota[0], (here - start).total_seconds() / 3600
            an_hour = used / hours if hours >= 72 else None     # the month's own average, once it is three days old
            month.update(used=round(min(100, used), 1), resets=iso_utc(end.astimezone(timezone.utc)), even=even_share(end, end - start, now), forecast=forecast(used, now, end, an_hour, now))
            month["warning"] = is_warning(month)
        return [first, month]

    def settings(self):
        return (self.store.get("meta", "settings") or {"data": {}})["data"]

    def burn(self, here, agents, rows):
        """Claude's tokens of the last day, by the hour of the page's zone and weighed by price."""
        home = {row["sid"] for row in rows if row["home"]}
        first = here.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
        hours = {(first + timedelta(hours=n)).astimezone(timezone.utc): {"session": 0, "helpers": 0, "others": 0} for n in range(24)}
        now_minute, tokens, cached = here.timestamp() // 60, 0, 0
        for sid, helper, minute, weight, took, from_cache in self.tokens.minutes():
            at = datetime.fromtimestamp(minute * 60, here.tzinfo).replace(minute=0).astimezone(timezone.utc)
            if at in hours:
                hours[at]["others" if sid not in home else "helpers" if helper else "session"] += weight
            if minute > now_minute - NOW_MINUTES:
                tokens, cached = tokens + took, cached + from_cache
        week = next((limit for one in agents if one["agent"] == "claude" for limit in one["limits"] if limit["id"] == "7d"), None)
        return {"agent": "claude", "weekPerHour": week and week["perHour"], "tokensPerMinute": round(tokens / NOW_MINUTES), "cacheShare": round(cached / tokens, 3) if tokens else 0,
                "hours": [dict({who: round(weight) for who, weight in took.items()}, hour=iso_utc(at)) for at, took in sorted(hours.items())]}

    def sessions(self, here, rows):
        """One entry per session name that was at work in the last day, the home session first."""
        midnight, now_minute = here.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() // 60, here.timestamp() // 60
        minutes = self.tokens.minutes()
        everything = sum(weight for _, _, minute, weight, _, _ in minutes if minute >= midnight)

        def took(sids, helpers):
            mine = [one for one in minutes if one[0] in sids and bool(one[1]) == helpers]
            today = [one for one in mine if one[2] >= midnight]
            return {"count": len({one[1] for one in today}), "now": round(sum(one[4] for one in mine if one[2] > now_minute - NOW_MINUTES) / NOW_MINUTES),
                    "today": round(sum(one[3] for one in today) / everything, 4) if everything else 0}

        by_name = {}
        for row in rows:
            by_name.setdefault((row["name"], row["agent"]), []).append(row)
        found, today = [], here.astimezone(self.machine_zone()).strftime("%Y-%m-%d")
        for (name, agent_name), its in by_name.items():
            adapter, sids, latest = agent.AGENTS.get(agent_name), {row["sid"] for row in its}, its[0]
            own, helpers = took(sids, False), took(sids, True)
            if not (latest["home"] or own["today"] or helpers["today"] or any(self.at_work(row, here - timedelta(days=1)) for row in its)):
                continue
            context, context_at = self.context_of(latest)
            counts, coins = hasattr(adapter, "usage_files"), getattr(adapter, "COUNTS_COINS", False)
            compact = latest["home"] and agent_name == "claude" and context is not None and here - context_at <= STALE
            found.append({"name": name, "agent": agent_name, "sid": latest["sid"], "home": latest["home"],
                          "context": context, "contextAt": iso_utc(context_at) if context_at else None,
                          "now": own["now"] if counts else None, "today": own["today"] if counts else None,
                          "coins": round(self.coins.spent(today, today, sids), 2) if coins else None,
                          "helpers": helpers if helpers["count"] else None, "compact": compact})
        return found

    def context_of(self, row):
        """The percent of the context window in use, from the conversation's own meters file, and when that was."""
        folders = [Path(row["folder"]) / ".claude" / "board"] if row["folder"] else []
        for folder in folders + [self.board_dir]:
            draw = board_meters.read_draw(folder / "meters" / (row["sid"] + ".json"))
            if draw and draw[1]["ctx"] is not None:
                return draw[1]["ctx"], draw[0]
        return None, None

    # Days and zones.

    def machine_zone(self):
        if self.zone is None:
            import board_digest  # it imports board.py, which imports the server, which imports this file
            self.zone = board_digest.zone_of(board_digest.machine_zone()) or timezone.utc
        return self.zone

    def zone_named(self, name):
        import board_digest
        return board_digest.zone_of(name) if name else None

    def day_of(self, at):
        moment = at if isinstance(at, datetime) else moment_of(at)
        return moment.astimezone(self.machine_zone()).strftime("%Y-%m-%d") if moment else None

    # The warning.

    def warn(self):
        """Notes each limit that will be used up well before its reset, once per window and reset: in the log, and in meta/quota."""
        now = datetime.now(timezone.utc)
        running_out = [(one, limit) for one in self.agents_now(now, self.rows()) for limit in one["limits"] if limit["warning"]]
        if not running_out:
            return
        with self.store.lock:
            before = (self.store.get("meta", WARNING) or {"data": {}})["data"].get("warned") or []
            kept = [warned for warned in before if moment_of(warned["resets"]) and moment_of(warned["resets"]) > now]
            new = [{"agent": one["agent"], "name": one["name"], "id": limit["id"], "label": limit["label"], "resets": limit["resets"], "usedUp": limit["forecast"]["at"], "at": iso_utc(now), "told": False}
                   for one, limit in running_out if not any(self.same_window(warned, one["agent"], limit) for warned in kept)]
            if new:
                self.store.write([{"op": "set", "collection": "meta", "doc_id": WARNING, "data": {"warned": kept + new}}]
                                 + [{"op": "add", "collection": "log", "data": {"at": iso_utc(now), "text": warning_line(warned)}} for warned in new])

    @staticmethod
    def same_window(warned, agent_name, limit):
        return (warned["agent"], warned["id"]) == (agent_name, limit["id"]) and abs(moment_of(warned["resets"]) - moment_of(limit["resets"])) <= SAME_RESET


def warning_line(warned):
    """The log's line. Its times are in UTC, which the page shows in the person's zone."""
    shown = lambda at: moment_of(at).strftime("%m-%d %H:%M") + " UTC"
    return warned["name"] + ", " + warned["label"] + ": used up about " + shown(warned["usedUp"]) + " at this pace, before the reset at " + shown(warned["resets"]) + "."


# The waiter's part (board.py). A warning wakes the home session once, where the person ticked it for the phone.

def running_out(meta, now):
    """The limits warned of whose reset is still ahead, for the morning digest."""
    warned = next((doc for doc in meta if doc["id"] == WARNING), {}).get("warned") or []
    return [one for one in warned if moment_of(one.get("resets")) and moment_of(one["resets"]) > now]


def to_tell(meta):
    """The warnings the home session was not woken for yet, when the person wants them on the phone."""
    docs = {doc["id"]: doc for doc in meta}
    kinds = (docs.get("settings") or {}).get("pushKinds")
    if not isinstance(kinds, dict) or kinds.get(WARNING) is not True:
        return []
    return [warned for warned in running_out(meta, datetime.now(timezone.utc)) if warned.get("told") is not True]


def told_write(meta, warnings):
    """The write that marks these as told."""
    warned = next((doc for doc in meta if doc["id"] == WARNING), {}).get("warned") or []
    return {"op": "update", "collection": "meta", "doc_id": WARNING, "data": {"warned": [dict(one, told=True) if one in warnings else one for one in warned]}}


def push_line(meta, name, zone):
    """The line for the phone of one warning, named "<agent>:<window>", or "" when there is none or the person wants none."""
    docs = {doc["id"]: doc for doc in meta}
    kinds = (docs.get("settings") or {}).get("pushKinds")
    found = [warned for warned in (docs.get(WARNING) or {}).get("warned") or [] if warned["agent"] + ":" + warned["id"] == name]
    if not found or not isinstance(kinds, dict) or kinds.get(WARNING) is not True:
        return ""
    shown = lambda at: moment_of(at).astimezone(zone).strftime("%m-%d %H:%M")
    warned = found[-1]
    return warned["name"] + ", " + warned["label"] + ": used up about " + shown(warned["usedUp"]) + ", resets " + shown(warned["resets"])
