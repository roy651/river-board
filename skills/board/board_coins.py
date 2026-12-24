"""The board's ledger of the coins its agents' turns cost, by the day, in .claude/board/usage/coins.json:
{"days": {"2026-12-24": {"<conversation>": 1.2}}, "open": {"<conversation>": {"counted", "until"}}}, with "" for the turns without a
conversation of a session (Explain, the overview). `open` has the conversations with a turn whose cost is not known yet: `counted`, their sum
at its beginning, and `until`, when the turn was cut off, by an error, a dead agent or a server that stopped.

Only turns the board itself runs are counted: what the person uses in the agent's own terminal, the board does not hear of. The
ledger is filled once from the lines the board has, then each turn adds what it cost when it ends, so that a line deleted later
changes nothing. What a cut turn cost is added when its conversation is opened again and says its sum, unless somebody gave it a prompt
in between: then the sum holds more than the board's turn.
"""

import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

import board_platform
from board_doctor import stamp

FILE = Path("usage") / "coins.json"      # in .claude/board
DAYS_KEPT = 400


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Ledger:
    def __init__(self, board_dir, day_of):
        """`day_of` gives the day of a moment (ISO text or datetime) in the person's zone, as YYYY-MM-DD, or None."""
        self.path, self.day_of, self.lock = Path(board_dir) / FILE, day_of, threading.Lock()
        self.days, self.open = self.read()

    def read(self):
        """(the days on disk, or None when there is no ledger yet or one that does not read, the open turns). One still under way when
        the last server stopped was cut off by that."""
        try:
            kept = json.loads(self.path.read_text(encoding="utf-8"))
            days = {day: {sid: coins for sid, coins in spent.items() if number(coins)} for day, spent in kept["days"].items()}
            return days, {sid: {"counted": turn["counted"], "until": turn["until"] or stamp(datetime.now(timezone.utc))} for sid, turn in kept.get("open", {}).items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None, {}

    def fill(self, costs):
        """The first filling, from what the board has: [(when, conversation, coins)]. A board with a ledger keeps it."""
        with self.lock:
            if self.days is not None:
                return
            self.days = {}
            for at, sid, coins in costs:
                self.put(self.day_of(at), sid, coins)
            self.save()

    def add(self, at, sid, coins):
        with self.lock:
            if self.days is None:
                return
            self.open.pop(sid, None)
            if number(coins) and coins > 0:
                self.put(self.day_of(at), sid, coins)
            self.save()

    def begin(self, sid, total):
        with self.lock:
            if self.days is not None and number(total):
                self.open[sid] = {"counted": total, "until": None}
                self.save()

    def cut(self, sid, total):
        """The open turn of this conversation is over before its time, with the sum it last said, or None."""
        with self.lock:
            turn = self.open.get(sid)
            if turn:
                turn["until"] = stamp(datetime.now(timezone.utc))
                self.count(sid, turn, total)
                self.save()

    def settle(self, sid, total, prompted):
        with self.lock:
            turn = self.open.pop(sid, None)
            if turn:
                if turn["until"] and prompted <= turn["until"]:
                    self.count(sid, turn, total)
                self.save()

    def count(self, sid, turn, total):
        """Adds what the conversation cost since the sum counted last, on the day the turn was cut off."""
        if number(total) and total > turn["counted"]:
            self.put(self.day_of(turn["until"]), sid, total - turn["counted"])
            turn["counted"] = total

    def put(self, day, sid, coins):
        if day is not None:
            spent = self.days.setdefault(day, {})
            spent[sid or ""] = round(spent.get(sid or "", 0) + coins, 4)

    def save(self):
        self.days = dict(sorted(self.days.items())[-DAYS_KEPT:])
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps({"days": self.days, "open": self.open}), encoding="utf-8")
            board_platform.replace(temporary, self.path)
        except OSError as error:
            print("The coins were not saved: " + repr(error), file=sys.stderr, flush=True)

    def spent(self, first_day, last_day, sids=None):
        """The coins from one day to another, both counted, of all conversations or of these."""
        with self.lock:
            return sum(coins for day, spent in (self.days or {}).items() if first_day <= day <= last_day
                       for sid, coins in spent.items() if sids is None or sid in sids)


def on_the_board(docs):
    """The costs the board has from before the ledger, as Ledger.fill takes them. `docs` gives the documents of a collection."""
    lines = [(line.get("at"), line.get("sid"), line.get("cost")) for line in docs("talk")]
    explained = [(answer.get("at"), "", answer.get("cost")) for answer in docs("explains")]
    overviews = [(text.get("at"), "", text.get("cost")) for doc in docs("meta") if isinstance(doc.get("saved"), dict)
                 for text in doc["saved"].values() if isinstance(text, dict)]
    return [cost for cost in lines + explained + overviews if number(cost[2])]
