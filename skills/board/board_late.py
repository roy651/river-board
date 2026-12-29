"""The hub's events that the board did not apply when they came, and applies late (see board_team.py): those of a kind its version did not
know (skipped), and those that failed (team_quarantine.jsonl).

team_state.json keeps `skipped`, how many were skipped, `skippedSeqs`, the numbers of the newest SEQS_MOST of them, and `skippedBy`, the version
that skipped them last. The first start of a newer version asks the hub for them again: the stream begins before the first of them, and the board
passes over what it has handled. A count without numbers is from a version before 0.60.1, and goes at the first start of a newer one.

An entry of the quarantine file says `at`, when it failed. Those from before the board joined its team are of another team, whose people have the same ids
as others here: they are neither shown nor tried again. `quarantineHidden` in team_state.json is the `at` of the newest one the person dismissed, and
`quarantineTriedBy` the version that tried them once at its start.

What is newer on the board stays (Late.apply)."""

import json
import os
import re
import threading
from datetime import timedelta

import board_platform
import board_team
from board_cards import Refused

SEQS_MOST = 200
# Every kind that TeamLink.apply knows is in one of these two. A kind in neither is one of a newer version.
CHANGES = ("note", "reply", "status", "tracked")  # nothing but the event says it
STATES = ("team", "card", "cards", "resync", "shared", "trackers")  # how something was then
APPLIED, OLD = "applied", "old"


def version_key(text):
    return tuple(int(part) for part in re.findall(r"\d+", str(text or ""))[:3])


def entry_of(line):
    """A line of the quarantine file as an object, {} for one that is none, as after a torn write."""
    try:
        entry = json.loads(line)
    except ValueError:
        return {}
    return entry if isinstance(entry, dict) else {}


class Late:
    def __init__(self, link):
        self.link, self.version, self.started = link, None, False
        self.again = None  # while skipped events are asked for again: see start
        self.file_lock = threading.Lock()  # the quarantine file, from its read to its write

    def is_newer_than(self, version):
        return self.version is not None and version_key(self.version) > version_key(version)

    def start(self):
        """Once, before the first stream of a board on a team: what a newer version does with what an older one left."""
        team, state = self.link.team(), self.link.read_state()
        if state.get("skipped") and self.is_newer_than(state.get("skippedBy")):
            waiting = sorted(state.get("skippedSeqs") or [])
            if waiting:
                # `until`: the last event handled before. `at`: how far the stream came. `unknown`: those that this version does not know either.
                self.again = {"team": team, "waiting": waiting, "until": state.get("lastSeq", 0), "at": waiting[0] - 1, "unknown": [], "newest": {}, "settled": False}
            else:
                self.link.update_state(skipped=0)
        if self.is_newer_than(state.get("quarantineTriedBy")):
            self.link.update_state(quarantineTriedBy=self.version)  # first: a server that ends in between does not try at every start
            self.try_again()
        self.started = True

    # Events of a kind that this version does not know.

    def skip(self, seq):
        with self.link.state_lock:
            state = self.link.read_state()
            seqs = state.get("skippedSeqs") or []
            if seq not in seqs:  # else its count could not be saved, and the hub sent it again
                self.link.update_state(skipped=(state.get("skipped") or 0) + 1, skippedSeqs=(seqs + [seq])[-SEQS_MOST:], skippedBy=self.version)

    def ask_from(self, team, last):
        """The number of the event after which the stream begins: the last one handled, or one before a skipped one."""
        if self.again and (self.again["team"] != team or self.again["settled"]):
            self.again = None
        return min(last, self.again["at"]) if self.again else last

    def comes_again(self, text, seq):
        """Whether this event was handled before, while skipped ones are asked for again. Of those, only a skipped one is applied."""
        again = self.again
        if again is None or seq is None:
            return False
        if seq > again["until"]:
            self.replayed()
            return False
        if seq in again["waiting"]:
            self.apply_skipped(text, seq)
        again["at"] = seq
        if seq >= again["waiting"][-1]:
            self.settle()
        return True

    def apply_skipped(self, text, seq):
        again = self.again
        try:
            how = board_team.files_tried(lambda: self.apply(json.loads(text), again["newest"]))
        except Exception as error:
            how = None
            self.link.quarantine(text, seq, error)
        else:
            if how is None:
                again["unknown"].append(seq)
                return
        with self.link.state_lock:
            state = self.link.read_state()
            self.link.update_state(skipped=max(0, (state.get("skipped") or 0) - 1), skippedSeqs=[one for one in state.get("skippedSeqs") or [] if one != seq])

    def settle(self):
        """The hub has sent all it still had of them. What this version does not know stays counted, and the others are not to be had any more."""
        if not self.again["settled"]:
            unknown = self.again["unknown"]
            self.link.update_state(skipped=len(unknown), skippedSeqs=unknown, skippedBy=self.version)
            self.again["settled"] = True

    def replayed(self):
        """The stream is past what was handled before, or silent since: it goes on as always."""
        if self.again:
            self.settle()
            self.again = None

    # Applying late.

    def apply(self, event, newest):
        """Applies an event that came some time ago: APPLIED, OLD when the board has something newer, or None for a kind that this version does not know.
        A note, a colleague's words and that somebody left are said by nothing else, and are added to what is there. A take, or a done without words, is a mere sign: it
        is left out once something newer came on that note. A change of a followed card is left out once a newer one of it came. The other kinds say how something was
        then: the board reads from the hub how it is now, and who follows a card comes with the next change of that. `newest`: see overtaken."""
        link, kind = self.link, event.get("type") or event.get("kind")
        if kind in STATES:
            link.reconcile_due = True
            link.wake.set()
            link.resync_cache()
            link.shared.compare_all()
            return OLD
        if kind not in CHANGES:
            return None
        with link.store.lock:
            if self.overtaken(event, kind, newest):
                return OLD
            link.apply(event)
        return APPLIED

    def overtaken(self, event, kind, newest):
        """`newest` keeps, for the events applied together, when something last came on each note before the first of them."""
        store = self.link.store
        if kind == "tracked":
            lines = self.link.tracked_lines()
            numbers = [doc["id"][len(lines):] for doc in store.docs["talk"].values() if doc["id"].startswith(lines) and doc["data"].get("stream") == event["target"]]
            return any(number.isdigit() and int(number) > event["seq"] for number in numbers)
        note_id = event.get("noteId")
        if note_id is not None and note_id not in newest:
            wait, track = self.link.wait_of(note_id), store.get("streams", "track-" + note_id)
            newest[note_id] = board_team.parse_utc(wait["data"]["note"].get("lastSign") if wait else track["data"].get("updatedAt") if track else None)
        if kind != "status" or event["status"] not in ("taken", "done") or event.get("text"):
            return False
        at = board_team.parse_utc(event.get("at"))
        return at is None or (newest[note_id] is not None and at + timedelta(seconds=1) < newest[note_id])  # the hub's times are whole seconds

    # Events that failed.

    def read_lines(self):
        try:
            return [line for line in board_platform.read_text(self.path()).split("\n") if line.strip()]  # not splitlines: a text may hold U+2028
        except FileNotFoundError:
            return []

    def path(self):
        return self.link.board_dir / board_team.QUARANTINE_FILE

    def is_of_team(self, entry, team):
        return str(entry.get("at") or "") >= str(team.get("joinedAt") or "")

    def shown(self):
        """The entries that the page tells of, oldest first."""
        team = self.link.team()
        if team is None:
            return []
        hidden = str(self.link.read_state().get("quarantineHidden") or "")
        return [entry for entry in map(entry_of, self.read_lines()) if (self.is_of_team(entry, team) and str(entry.get("at")) > hidden if entry else not hidden)]

    def told(self):
        """{quarantine: the line that the page shows, quarantineUpTo: the `at` of the newest event in it}."""
        try:
            entries = self.shown()
        except OSError:  # in use for a moment
            entries = []
        if not entries:
            return {"quarantine": "", "quarantineUpTo": ""}
        return {"quarantine": str(len(entries)) + " hub event" + ("s" if len(entries) > 1 else "") + " could not be applied; kept in .claude/board/" + board_team.QUARANTINE_FILE
                + ". Last: " + str(entries[-1].get("error") or "unreadable"), "quarantineUpTo": max(str(entry.get("at") or "") for entry in entries) or board_team.now_text()}

    def keep(self, text, seq, why):
        with self.file_lock:
            with open(self.path(), "a", encoding="utf-8") as file:
                file.write(json.dumps({"at": board_team.now_text(), "seq": seq, "error": why, "event": text}, ensure_ascii=False) + "\n")
            os.chmod(self.path(), 0o600)

    def dismiss(self, body):
        """Dismiss on the page hides the events it showed, those up to `upTo`. The file stays."""
        if not isinstance(body.get("upTo"), str) or len(body["upTo"]) > 40:
            raise Refused(400, "upTo is the time of the newest event shown")
        with self.link.state_lock:
            if self.link.team() is not None:
                self.link.update_state(quarantineHidden=max(body["upTo"], str(self.link.read_state().get("quarantineHidden") or "")))
        return {}

    def try_again(self, body=None):
        """Applies the kept events of this team once more, in the hub's order. Those that worked, and those that something newer overtook, leave the file."""
        done, newest = {APPLIED: 0, OLD: 0, "left": 0}, {}
        with self.file_lock:
            team, lines = self.link.team(), self.read_lines()
            entries = [entry_of(line) for line in lines]
            mine = [n for n, entry in enumerate(entries) if team is not None and entry and self.is_of_team(entry, team)]
            for n in sorted(mine, key=lambda n: entries[n].get("seq") or 0):
                if self.link.team() != team:
                    break  # the person left the team meanwhile
                how = self.apply_kept(entries[n], newest)
                done[how if how in done else "left"] += 1
                lines[n] = None if how in done else json.dumps(dict(entries[n], error=how), ensure_ascii=False)
            if mine:
                self.write_lines([line for line in lines if line is not None])
        return done

    def apply_kept(self, entry, newest):
        """APPLIED or OLD, or why the event fails still."""
        try:
            event = json.loads(entry["event"])
            how = board_team.files_tried(lambda: self.apply(event, newest))
            if str(entry.get("error")).startswith(board_team.NotWoken.__name__):  # it was applied, and the cards that wait on its card were not told
                self.link.wake_waiting("track-" + str(event.get("noteId")))
            return how or "this version does not know its kind"
        except Exception as error:
            return board_team.why_failed(error)

    def write_lines(self, lines):
        if not lines:
            self.path().unlink()
            return
        temporary = self.path().with_name(self.path().name + ".tmp")
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            file.write("".join(line + "\n" for line in lines))
        board_platform.replace(temporary, self.path())


# The two buttons beside the notice, for the page alone.
ACTIONS = {"eventsagain": Late.try_again, "eventsdismiss": Late.dismiss}
