"""The hub's events that the board did not apply when they came, and applies late (see board_team.py): those of a kind its version did not
know (skipped), and those that failed (team_quarantine.jsonl).

team_state.json keeps `skipped`, how many were skipped, `skippedSeqs`, the numbers of the newest SEQS_MOST of them, and `skippedBy`, the version
that skipped them last. The first start of a newer version asks the hub for them again: the stream begins before the first of them, and the board
passes over what it has handled. A count without numbers is from a version before 0.60.1, and goes at the first start of a newer one.

An entry of the quarantine file says `at`, when it failed. Those from before the board joined its team are of another team, whose people have the same ids
as others here: they are neither shown nor tried again. `quarantineHidden` in team_state.json is the `at` of the newest one the person dismissed, and
`quarantineTriedBy` the version that tried them once at its start.

What is newer on the board stays (Late.apply)."""

import contextlib
import json
import os
import re
import sys
import threading

import board_platform
import board_team
from board_cards import Refused

SEQS_MOST = 200
# Every kind that TeamLink.apply knows is in one of these two. A kind in neither is one of a newer version.
CHANGES = ("note", "reply", "status", "tracked", "ended")  # nothing but the event says it
STATES = ("team", "card", "cards", "resync", "shared", "trackers")  # how something was then
APPLIED, OLD = "applied", "old"


def version_key(text):
    return tuple(int(part) for part in re.findall(r"\d+", str(text or ""))[:3])


def entry_of(line):
    """A line of the quarantine file (bytes) as an object, {} for one that is none, as after a torn write, which can end in half a letter."""
    try:
        entry = json.loads(line.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return entry if isinstance(entry, dict) else {}


class Late:
    def __init__(self, link):
        self.link, self.version = link, None
        self.to_do = [self.look_for_skipped, self.try_kept_once]  # at the start: see start
        self.again = None  # while skipped events are asked for again: see start
        self.file_lock = threading.Lock()  # the quarantine file, from its read to its write

    def is_newer_than(self, version):
        return self.version is not None and version_key(self.version) > version_key(version)

    def start(self):
        """Before the first stream of a board on a team: what a newer version does with what an older one left. No fault in it may keep the board from its team:
        what fails is tried again before the next stream."""
        for part in list(self.to_do):
            try:
                part()
                self.to_do.remove(part)
            except Exception as error:
                print("What an older version left of the hub's events waits: " + board_team.why_failed(error), file=sys.stderr, flush=True)

    @staticmethod
    def seqs_in(state):
        seqs = state.get("skippedSeqs")
        return [seq for seq in seqs if isinstance(seq, int)] if isinstance(seqs, list) else []

    def look_for_skipped(self):
        team, state = self.link.team(), self.link.read_state()
        if state.get("skipped") and self.is_newer_than(state.get("skippedBy")):
            waiting = sorted(self.seqs_in(state))
            if waiting:
                # `until`: the last event handled before. `at`: how far the stream came. `unknown`: those that this version does not know either.
                self.again = {"team": team, "waiting": waiting, "until": state.get("lastSeq", 0), "at": waiting[0] - 1, "unknown": [], "settled": False}
            else:
                self.link.update_state(skipped=0)

    def try_kept_once(self):
        if self.is_newer_than(self.link.read_state().get("quarantineTriedBy")):
            self.try_again()
            self.link.update_state(quarantineTriedBy=self.version)

    # Events of a kind that this version does not know.

    def skip(self, seq):
        with self.link.state_lock:
            state = self.link.read_state()
            seqs = self.seqs_in(state)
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
        self.link.event_kept = True  # the stream worked, so that the next one opens at once: the hub closes one after 1000 events
        if seq >= again["waiting"][-1]:
            self.settle()
        return True

    def apply_skipped(self, text, seq):
        again = self.again
        try:
            how = board_team.files_tried(lambda: self.apply(json.loads(text)))
        except Exception as error:
            how = None
            self.link.quarantine(text, seq, error)
        else:
            if how is None:
                again["unknown"].append(seq)
                return
        self.count(lambda state: {"skipped": max(0, (state.get("skipped") or 0) - 1), "skippedSeqs": [one for one in self.seqs_in(state) if one != seq]})

    def count(self, changes):
        """Writes changes(state). A count that cannot be saved does not end the stream, as in handle: the next start asks again, and what was applied changes nothing then."""
        try:
            with self.link.state_lock:
                self.link.update_state(**changes(self.link.read_state()))
        except OSError as error:
            self.link.file_failed(error)

    def settle(self):
        """The hub has sent all it still had of them. What this version does not know stays counted, and the others are not to be had any more."""
        if not self.again["settled"]:
            unknown = self.again["unknown"]
            self.count(lambda state: {"skipped": len(unknown), "skippedSeqs": unknown, "skippedBy": self.version})
            self.again["settled"] = True

    def replayed(self):
        """The stream is past what was handled before, or silent since: it goes on as always."""
        if self.again:
            self.settle()
            self.again = None

    # Applying late.

    def apply(self, event):
        """Applies an event that came some time ago: APPLIED, OLD when the board has something newer, or None for a kind that this version does not know.
        A note, a colleague's words and that somebody left are said by nothing else, and are added to what is there. A take, or a done without words, is a mere sign: it
        is left out once the same person gave a newer one, or was asked again. A change of a followed card is left out once a newer one of it came. The other kinds say how something was
        then: the board reads from the hub how it is now, and who follows a card comes with the next change of that."""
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
            if self.overtaken(event, kind):
                return OLD
            link.apply(event)
        return APPLIED

    def overtaken(self, event, kind):
        store = self.link.store
        if kind == "tracked":
            lines = self.link.tracked_lines()
            numbers = [doc["id"][len(lines):] for doc in store.docs["talk"].values() if doc["id"].startswith(lines) and doc["data"].get("stream") == event["target"]]
            return any(number.isdigit() and int(number) > event["seq"] for number in numbers)
        if kind != "status" or event["status"] not in ("taken", "done") or event.get("text"):
            return False
        note_id, member = event["noteId"], event["member"]["id"]
        wait, track = self.link.wait_of(note_id), store.get("streams", "track-" + note_id)
        if track:  # from before 0.55.0: it keeps when each person's last sign came
            last, at = [board_team.parse_utc(when) for when in ((track["data"]["team"]["status"].get(member) or {}).get("endedAt"), event.get("at"))]
            return last is not None and (at is None or at < last)
        # A Write back that waits for them again starts their signs anew (writeback), and an older sign must not end that wait.
        entry = (wait["data"]["note"]["status"].get(member) or {}) if wait else {}
        return entry.get("expects") == "answer" and entry.get("asked", wait["data"]["note"]["ids"][-1]) != note_id

    # Events that failed.

    def read_lines(self):
        """The file's lines as they are, in bytes: one of them may be torn."""
        try:
            return [line for line in board_platform.read_bytes(self.path()).split(b"\n") if line.strip()]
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
            with open(self.path(), "a+b") as file:
                if file.tell() > 0:
                    file.seek(-1, os.SEEK_END)
                    if file.read(1) != b"\n":
                        file.write(b"\n")  # an earlier line was torn: this one starts on its own
                file.write(self.line_of({"at": board_team.now_text(), "seq": seq, "error": why, "event": text}) + b"\n")
            os.chmod(self.path(), 0o600)

    @staticmethod
    def line_of(entry):
        return json.dumps(entry, ensure_ascii=False).encode("utf-8", "replace")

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
        done = {APPLIED: 0, OLD: 0, "left": 0}
        with self.file_lock:
            team, lines = self.link.team(), self.read_lines()
            entries = [entry_of(line) for line in lines]
            mine = [n for n, entry in enumerate(entries) if team is not None and entry and self.is_of_team(entry, team)]
            for n in sorted(mine, key=lambda n: entries[n]["seq"] if isinstance(entries[n].get("seq"), int) else 0):
                if self.link.team() != team:
                    break  # the person left the team meanwhile
                how = self.apply_kept(entries[n])
                done[how if how in done else "left"] += 1
                lines[n] = None if how in done else self.line_of(dict(entries[n], error=how))
            if mine:
                self.write_lines([line for line in lines if line is not None])
        return done

    def apply_kept(self, entry):
        """APPLIED or OLD, or why the event fails still."""
        try:
            event = json.loads(entry["event"])
            how = board_team.files_tried(lambda: self.apply(event))
            if str(entry.get("error")).startswith(board_team.NotWoken.__name__):  # it was applied, and the cards that wait on its card were not told
                self.link.wake_waiting("track-" + str(event.get("noteId")))
            return how or "this version does not know its kind"
        except Exception as error:
            return board_team.why_failed(error)

    def write_lines(self, lines):
        temporary = self.path().with_name(self.path().name + ".tmp")
        try:
            if not lines:
                self.path().unlink()
                return
            with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
                file.write(b"".join(line + b"\n" for line in lines))
            board_platform.replace(temporary, self.path())
        except OSError as error:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise board_team.LocalFile(self.path(), error) from error


# The two buttons beside the notice, for the page alone.
ACTIONS = {"eventsagain": Late.try_again, "eventsdismiss": Late.dismiss}
