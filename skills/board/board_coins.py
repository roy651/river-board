"""The board's ledger of the coins its agents' turns cost, by the day, in .claude/board/usage/coins.json:
{"days": {"2026-12-24": {"<conversation>": 1.2}}}, with "" for the turns without a conversation of a session (Explain, the overview).

Only turns the board itself runs are counted: what the person uses in the agent's own terminal, the board does not hear of. The
ledger is filled once from the lines the board has, then each turn adds what it cost when it ends, so that a line deleted later
changes nothing.
"""

import json
import sys
import threading
from pathlib import Path

import board_platform

FILE = Path("usage") / "coins.json"      # in .claude/board
DAYS_KEPT = 400


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Ledger:
    def __init__(self, board_dir, day_of):
        """`day_of` gives the day of a moment (ISO text or datetime) in the person's zone, as YYYY-MM-DD, or None."""
        self.path, self.day_of, self.lock = Path(board_dir) / FILE, day_of, threading.Lock()
        self.days = self.read()

    def read(self):
        """The days on disk, or None when there is no ledger yet, or one that does not read."""
        try:
            days = json.loads(self.path.read_text(encoding="utf-8"))["days"]
            return {day: {sid: coins for sid, coins in spent.items() if number(coins)} for day, spent in days.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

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
            if self.days is None or not number(coins) or coins <= 0:
                return
            self.put(self.day_of(at), sid, coins)
            self.save()

    def put(self, day, sid, coins):
        if day is not None:
            spent = self.days.setdefault(day, {})
            spent[sid or ""] = round(spent.get(sid or "", 0) + coins, 4)

    def save(self):
        self.days = dict(sorted(self.days.items())[-DAYS_KEPT:])
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps({"days": self.days}), encoding="utf-8")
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
