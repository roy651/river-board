"""The pace of a limit: whether it lasts until its reset, and the samples of Claude's two limits that say how fast it goes.

quota.jsonl in .claude/board/usage/ keeps a line for each change of them, for 8 days. Only the board's server writes it.
"""

import json
import sys
from datetime import timedelta
from pathlib import Path

import board_platform
from board_meters import iso_utc, moment_of, number

SAMPLES = Path("usage") / "quota.jsonl"  # in .claude/board
SAMPLES_KEPT = timedelta(days=8)
LEAST_SAMPLES, LEAST_SPAN = 3, timedelta(minutes=20)
SAME_RESET = timedelta(minutes=5)        # resets this close together are one
STALE = timedelta(minutes=30)            # figures older than this say nothing of the pace
WARN_BEFORE = timedelta(minutes=30)      # a limit used up less than this before its reset is no warning


# A point is (when, percent used, when the limit resets or None).

def in_window(points):
    """The points of the window the last one is in, by its reset, with no figure under the one before: inside a window the use only
    grows, and a lower figure is an old one that a waiting session drew again. [] where the last one's reset is not known."""
    resets, highest, found = points[-1][2] if points else None, 0, []
    for moment, used, ends in points:
        if resets and ends and abs(ends - resets) <= SAME_RESET:
            highest = max(highest, used)
            found.append((moment, highest, ends))
    return found


def pace(points, look_back, least=LEAST_SPAN):
    """Percent an hour over the time `look_back` before the last point, inside the window it is in. None when too little is
    known: fewer than LEAST_SAMPLES points, or less time than `least`."""
    points = in_window(points)
    if not points:
        return None
    start = points[-1][0] - look_back
    recent, older = [point for point in points if point[0] >= start], [point for point in points if point[0] < start]
    if older:  # the figure at the start of that time, on the line between the points around it
        (before, low, resets), (after, high, _) = older[-1], recent[0]
        recent.insert(0, (start, low + (high - low) * ((start - before) / (after - before)), resets))
    span = recent[-1][0] - recent[0][0]
    if len(recent) < LEAST_SAMPLES or span < least:
        return None
    return (recent[-1][1] - recent[0][1]) / (span.total_seconds() / 3600)


def forecast(used, at, resets, an_hour, now):
    """Whether the limit lasts until its reset at this pace: {"state": "enough", "used_up" or "unknown", "at": when it is used up}."""
    unknown = {"state": "unknown", "at": None}
    if resets is None or resets <= now or now - at > STALE:
        return unknown
    if used >= 100:
        return {"state": "used_up", "at": iso_utc(now)}
    if an_hour is None:
        return unknown
    hours_left = (100 - used) / an_hour if an_hour > 0 else float("inf")
    if hours_left >= (resets - at).total_seconds() / 3600:
        return {"state": "enough", "at": None}
    return {"state": "used_up", "at": iso_utc(max(now, at + timedelta(hours=hours_left)))}


def even_share(resets, length, now):
    """The percent an even pace would have used by now, or None when the reset is not known or over."""
    if resets is None or not now < resets:
        return None
    return round(max(0, min(100, 100 * (1 - (resets - now) / length))), 1)


def is_warning(limit):
    """Whether the limit will be used up well before its reset."""
    ends, resets = moment_of(limit["forecast"]["at"]), moment_of(limit["resets"])
    return limit["forecast"]["state"] == "used_up" and resets - ends >= WARN_BEFORE


class Samples:
    """quota.jsonl: a line {at, h5, h5reset, d7, d7reset} for each change of Claude's two limits."""

    def __init__(self, board_dir):
        self.path = Path(board_dir) / SAMPLES
        self.lines = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                self.keep(line)
        except OSError:
            pass

    def keep(self, line):
        try:
            sample = json.loads(line)
        except ValueError:
            return
        if isinstance(sample, dict) and moment_of(sample.get("at")):
            self.lines.append(sample)

    def add(self, at, limits):
        """`limits`: {"h5": (percent, reset), "d7": (percent, reset)}, of those that are known."""
        sample = {"at": iso_utc(at)}
        for name in ("h5", "d7"):
            used, resets = limits.get(name, (None, None))
            sample.update({name: used, name + "reset": iso_utc(resets) if resets else None})
        last = self.lines[-1] if self.lines else None
        if last and (moment_of(last["at"]) >= at or not any(self.changed(last, sample, name) for name in ("h5", "d7"))):
            return
        self.lines.append(sample)
        self.save(at)

    @staticmethod
    def changed(before, after, name):
        resets = moment_of(before.get(name + "reset")), moment_of(after[name + "reset"])
        return before.get(name) != after[name] or bool(all(resets) and abs(resets[0] - resets[1]) > SAME_RESET)

    def save(self, now):
        kept = [sample for sample in self.lines if now - moment_of(sample["at"]) <= SAMPLES_KEPT]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if len(kept) == len(self.lines):
                with open(self.path, "a", encoding="utf-8") as file:
                    file.write(json.dumps(kept[-1]) + "\n")
                return
            self.lines = kept
            temporary = self.path.with_name(self.path.name + ".tmp")
            temporary.write_text("".join(json.dumps(sample) + "\n" for sample in kept), encoding="utf-8")
            board_platform.replace(temporary, self.path)
        except OSError as error:
            print("The quota's sample was not saved: " + repr(error), file=sys.stderr, flush=True)

    def points(self, name):
        found = [(moment_of(sample["at"]), number(sample.get(name)), moment_of(sample.get(name + "reset"))) for sample in self.lines]
        return [point for point in found if point[1] is not None]
