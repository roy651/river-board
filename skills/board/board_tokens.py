"""The tokens the board's Claude conversations took, by the minute, read from the files Claude Code keeps of them.

The agent's adapter knows where the files are (usage_files) and what a line says (usage_of); an agent without these is left
out. Only numbers, the times and the ids of the answers are kept, in memory, for a day and a bit. No text of a conversation is
kept, written or logged.

The files only grow, by whole lines. So each is read on from where the last look ended, and a last line without its end waits for
the next look. A file that got shorter is read anew, and the ids keep its answers from counting twice.
"""

import os
import threading
import time
from datetime import datetime

KEPT_SECONDS = 25 * 3600        # the page shows today, and the first look goes back a day
STEP_BACK = 4 * 1024 * 1024     # how far the first look at a long file goes back at a time


def seconds_of(at):
    """An ISO time in UTC, as the files have it, in seconds."""
    return datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()


class Tokens:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()     # over what `look` fills in and `minutes` reads
        self.places = {}                 # path -> where the next look goes on
        self.seen = {}                   # id of an answer -> when it came
        self.took = {}                   # (conversation, path of a helper's file or "") -> {minute: [weight, tokens, from the cache]}

    def look(self, conversations):
        """Reads what is new in the files of these conversations: [(adapter, id, folder)]."""
        since = self.clock() - KEPT_SECONDS
        for adapter, sid, folder in conversations:
            for path, is_helper in adapter.usage_files(sid, folder):
                try:
                    self.read(adapter, path, (sid, path if is_helper else ""), since)
                except OSError:
                    continue  # gone, or not readable now
        self.forget(since)

    def read(self, adapter, path, taker, since):
        state = os.stat(path)
        place = self.places.get(path)
        if place is None and state.st_mtime < since:
            return
        if place == state.st_size:
            return
        with open(path, "rb") as file:
            if place is None or place > state.st_size:
                place = first_place(file, state.st_size, adapter, since)
            file.seek(place)
            for line in file:
                if not line.endswith(b"\n"):
                    break
                place += len(line)
                self.count(adapter.usage_of(line), taker, since)
        self.places[path] = place

    def count(self, usage, taker, since):
        if usage is None:
            return
        answer, at, weight, tokens, cached = usage
        try:
            when = seconds_of(at)
        except ValueError:
            return
        with self.lock:
            if when < since or answer in self.seen:
                return
            self.seen[answer] = when
            minute = self.took.setdefault(taker, {}).setdefault(int(when // 60), [0, 0, 0])
            for index, number in enumerate((weight, tokens, cached)):
                minute[index] += number

    def forget(self, since):
        with self.lock:
            self.seen = {answer: when for answer, when in self.seen.items() if when >= since}
            kept = {taker: {minute: numbers for minute, numbers in minutes.items() if minute * 60 >= since} for taker, minutes in self.took.items()}
            self.took = {taker: minutes for taker, minutes in kept.items() if minutes}

    def minutes(self):
        """[(conversation, path of the helper's file or "", minute since 1970, weight, tokens, from the cache)]"""
        with self.lock:
            return [(sid, helper, minute, *numbers) for (sid, helper), minutes in self.took.items() for minute, numbers in minutes.items()]


def first_place(file, size, adapter, since):
    """Where the first look at a file starts: a place whose next answer is older than `since`, or the file's start."""
    back = size
    while back > STEP_BACK:
        back -= STEP_BACK
        file.seek(back)
        place = back + len(file.readline())     # after the rest of a line cut in two
        usage = next((found for found in map(adapter.usage_of, file) if found), None)
        try:
            if usage and seconds_of(usage[1]) < since:
                return place
        except ValueError:
            pass
    return 0
