"""Notes between a board of 0.55.0 and the real boards of 0.45.0 and 0.54.0, taken from this repository's history, in both directions.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_notes_older_0550.py
"""

import io
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_team
from test_notes_clear_0550 import PLUGIN, NotesCase

VERSIONS = {"0.45.0": "bc55de8", "0.54.0": "e1691b3"}


def older_board(commit):
    """The board_server.py of that commit, in a folder of its own."""
    packed = subprocess.run(["git", "-C", str(PLUGIN), "archive", commit, "skills", ".claude-plugin"], capture_output=True, check=True).stdout
    folder = Path(tempfile.mkdtemp(prefix="older-board-")).resolve()
    with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
        for member in archive.getmembers():
            if not (folder / member.name).resolve().is_relative_to(folder):
                raise ValueError(member.name)
        archive.extractall(folder)
    return folder / "skills" / "board" / "board_server.py"


class OlderBoardTest(NotesCase):
    def older(self, name, commit):
        """A member whose board runs that version. Its board joins over the server's own address, since board.py here would start this version."""
        with mock.patch.object(test_team, "SERVER", older_board(commit)):
            member = test_team.Board(self, name).start()
        status, answer = member.call("POST", "/api/team/join", {"link": self.hub.invite(name), "timeZone": "UTC"})
        self.assertEqual(status, 200, answer)
        self.until(lambda: member.team_state() == "connected")
        self.until(lambda: name in [one["name"] for one in self.alice.call("GET", "/api/team")[1]["members"] or []])
        return member

    def test_an_older_board_is_asked_and_answers(self):
        for version, commit in VERSIONS.items():
            with self.subTest(version):
                name = "Blake" + version[2:4]
                blake, who = self.older(name, commit), name.lower()
                self.assertEqual(blake.call("GET", "/api/ping")[1]["version"], version)
                # Take, Reply, then Done without a word: the answer comes to the card, and the Done is no news.
                note = self.ask(who)
                self.arrived(blake, note)
                self.team(blake, "take", card="note-" + note)
                self.until(lambda: self.wait(note)["note"]["status"][who]["taken"])
                self.team(blake, "reply", card="note-" + note, text="It works.")
                self.assertEqual(self.answered(note)["title"], "New from " + name)
                self.team(self.alice, "done", card="w12", item="reply-" + note)
                self.team(blake, "done", card="note-" + note)
                self.until(lambda: self.wait(note)["note"]["status"][who]["done"])
                self.assertEqual(self.wait(note)["status"], "closed")
                # Done with the box's text is an answer too, and a Write back comes there as a note of its own.
                note = self.ask(who, text="And the shoes?")
                self.arrived(blake, note)
                self.team(blake, "done", card="note-" + note, text="They fit.")
                self.answered(note)
                again = self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="All of them?", seen=self.seen(note))["note"]
                self.arrived(blake, again)
                self.assertEqual(blake.docs("items")["note-" + again]["data"]["blocks"][0]["v"], "Re: And the shoes?\n\nAll of them?")
                self.assertIs(blake.docs("items")["note-" + again]["data"]["fyi"], True)
                self.team(blake, "done", card="note-" + again)  # without a word: he has read it
                self.until(lambda: list(self.docs(self.alice, "talk")["reply-" + again].get("readBy") or {}) == [who])
                self.assertEqual(self.wait(note)["status"], "closed")
                # An FYI is answered there with a note, which comes to the card it went out from.
                note = self.team(self.alice, "send", to=[who], text="Out now", card="w12", fyi=True, first=True)["note"]
                self.arrived(blake, note)
                self.team(blake, "reply", card="note-" + note, text="Thanks!")
                self.until(lambda: (self.wait(note) or {}).get("status") == "open")
                self.assertEqual((self.wait(note)["stream"], self.wait(note)["blocks"]), ("w12", [{"t": "p", "v": "Thanks!"}]))
                self.team(self.alice, "done", card="w12", item="reply-" + note)
                self.assertEqual(self.alice.card("w12")["state"], "idle")

    def test_an_older_board_asks_and_gets_its_answers(self):
        for version, commit in VERSIONS.items():
            with self.subTest(version):
                name = "Blake" + version[2:4]
                blake = self.older(name, commit)
                self.write(blake, "streams", "b1", no=1, title="Theirs", state="idle")
                track = lambda note: blake.docs("streams")["track-" + note]["data"]

                def asks(**body):
                    note = self.team(blake, "send", to=["alice"], text="Is it out?", card="b1", **body)["note"]
                    self.arrived(self.alice, note)
                    if not body.get("fyi"):  # an answer that came before the hub's word on the send was lost on 0.45.0
                        self.until(lambda: not str(track(note)["blocked"]).startswith("On its way"))
                    return note
                # Answer in the inbox ends the wait there, whatever it waits for, and leaves the inbox here.
                for expects in ("answer", None):
                    note = asks(**({"expects": expects} if expects else {}))
                    self.team(self.alice, "done", card="note-" + note, text="Since noon.")
                    self.assertEqual(self.alice.card("note-" + note)["state"], "done")
                    self.until(lambda: track(note)["state"] == "you")
                    self.assertEqual(blake.docs("items")["track-" + note]["data"]["blocks"], [{"t": "p", "v": "Since noon."}])
                    self.team(blake, "done", card="track-" + note)
                    self.assertEqual(track(note)["state"], "done")
                # Make it a card, and an answer from that card.
                note = asks(expects="answer")
                self.team(self.alice, "take", card="note-" + note)
                self.until(lambda: track(note)["team"]["status"]["alice"]["taken"])
                self.team(self.alice, "reply", card="note-" + note, text="Tomorrow.")
                self.until(lambda: track(note)["state"] == "you")
                self.assertEqual(self.alice.card("note-" + note)["state"], "idle")
                # Read on one for information: its sender hears nothing.
                note = asks(fyi=True)
                before = len(blake.docs("talk"))
                self.team(self.alice, "done", card="note-" + note)
                self.until(lambda: self.alice.call("GET", "/api/ping")[1]["team"]["outbox"] == 0)
                self.assertEqual((len(blake.docs("talk")), "reply-" + note in blake.docs("streams")), (before, False))


if __name__ == "__main__":
    unittest.main()
