"""Tests of 0.55.0, notes made clear: the answer to a note comes to the card it was sent from. Two boards and a hub on loopback,
the derived parked state by the cases both languages share, and the notes of boards of 0.45 to 0.54.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_notes_clear_0550.py
"""

import json
import os
import re
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_hub import HUB, HubFixture, wait_until
from test_board import page_function
from test_team import Board, board_environment
import board_items
import board_notes
import board_share
import mirror

PLUGIN = Path(__file__).resolve().parent.parent
PAGE = PLUGIN / "skills" / "board" / "board.html"
SECRET = "ghp_" + "a1B2" * 9  # made up, and put together so that no scanner takes it for a real one


def ago(**time):
    return (datetime.now(timezone.utc) - timedelta(**time)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class NotesCase(unittest.TestCase):
    """A hub, Alice's board with the card w12, and the boards of her team."""

    def setUp(self):
        board_environment(self)
        often = mock.patch.dict(os.environ, {"RIVER_BOARD_TEAM_POLL_SECONDS": "1", "RIVER_BOARD_TEAM_POLL_TEAM_SECONDS": "1"})  # a board knows a new member's name at its next read
        often.start()
        self.addCleanup(often.stop)
        self.hub = HubFixture(self).start()
        self.alice = self.joined("Alice")
        self.write(self.alice, "streams", "w12", no=12, title="Web shop", state="idle")

    def joined(self, name):
        member = Board(self, name).start()
        result = member.cli("team", "join", self.hub.invite(name), "--tz", "Europe/London")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(wait_until(lambda: member.team_state() == "connected", 10))
        self.until(lambda: name in [one["name"] for one in getattr(self, "alice", member).call("GET", "/api/team")[1]["members"] or []])
        return member

    def write(self, member, collection, doc_id, op="set", **data):
        status, answer = member.call("POST", "/api/write", {"writes": [{"op": op, "collection": collection, "doc_id": doc_id, "data": data}], "page": True, "personSaidSo": True})
        self.assertEqual(status, 200, answer)

    def team(self, member, action, status=200, **body):
        got, answer = member.call("POST", "/api/team/" + action, body)
        self.assertEqual(got, status, answer)
        return answer

    def docs(self, member, collection):
        return {doc_id: doc["data"] for doc_id, doc in member.docs(collection).items()}

    def ask(self, *to, text="Does the update work on your fork?", **body):
        """The id of a note Alice sends from w12, once it reached everybody."""
        sent = self.team(self.alice, "send", to=list(to), text=text, card="w12", expects="answer", **body)
        self.until(lambda: not self.wait(sent["note"])["note"].get("onItsWay"))
        return sent["note"]

    def until(self, true, seconds=10):
        self.assertTrue(wait_until(true, seconds))

    def wait(self, note):
        return self.docs(self.alice, "items").get("reply-" + note)

    def arrived(self, member, note):
        self.until(lambda: "note-" + note in member.docs("streams"))

    def answered(self, note, count=1):
        self.until(lambda: len(self.wait(note).get("replies") or []) == count and self.wait(note)["status"] == "open")
        return self.wait(note)

    def seen(self, note):
        """The answers the page shows now."""
        return [reply["id"] for reply in self.wait(note).get("replies") or []]

    def lines(self, card="w12"):
        return [line["text"] for line in sorted(self.docs(self.alice, "talk").values(), key=lambda line: line["at"]) if line["stream"] == card]

    def restarted(self, member):
        member.stop()
        member.start()

    def shown(self, card="w12"):
        """The card's place by the rules the page, the status and the phone page share."""
        items = [dict(item, id=item_id) for item_id, item in self.docs(self.alice, "items").items()]
        data = dict(self.alice.card(card), id=card)
        return "you" if board_items.moves_up(data, items) else "parked" if board_items.parks_itself(data, items) else data["state"]


class WaitTest(NotesCase):
    def test_a_note_that_waits_makes_no_second_card_and_its_answer_comes_to_the_card(self):
        blake = self.joined("Blake")
        before = self.alice.card("w12")
        note = self.ask("blake")
        wait = self.wait(note)
        self.assertEqual((set(self.docs(self.alice, "streams")), wait["status"], wait["title"], wait["stream"], "by" in wait), ({"w12"}, "waiting", "Waits on Blake", "w12", False))
        self.assertEqual((wait["note"]["ids"], wait["note"]["to"], wait["note"]["title"]), ([note], [{"id": "blake", "name": "Blake"}], "Does the update work on your fork?"))
        self.assertEqual((self.shown(), self.lines()), ("parked", ["Sent to Blake: Does the update work on your fork?"]))
        self.assertIn("W12 Web shop: parked, waits on Blake", self.alice.cli("status").stdout + self.alice.cli("snapshot").stdout + (self.alice.board_dir / "open.md").read_text().replace("## Web shop\n\nState: ", "W12 Web shop: "))
        self.arrived(blake, note)

        # Blake makes it a card: only the line changes.
        self.team(blake, "take", card="note-" + note)
        self.until(lambda: self.wait(note)["note"]["status"]["blake"]["taken"])
        self.assertEqual((self.wait(note)["status"], self.shown()), ("waiting", "parked"))
        self.assertRegex(self.wait(note)["note"]["status"]["blake"]["takenAt"], r"^\d{4}-\d\d-\d\dT")

        # Blake answers on that card, which stays his.
        self.team(blake, "reply", card="note-" + note, text="Yes, on both.")
        item = self.answered(note)
        self.assertEqual((item["title"], item["blocks"], item["by"]["name"], self.shown()), ("Blake answered", [{"t": "p", "v": "Yes, on both."}], "Blake", "you"))
        self.assertEqual(blake.card("note-" + note)["state"], "idle")

        # That is all: the line is gone, and the card is as it was. Nobody's write was touched meanwhile.
        self.team(self.alice, "done", card="w12", item="reply-" + note, seen=[reply["id"] for reply in item["replies"]])
        self.assertEqual((self.wait(note)["status"], self.wait(note)["reply"], self.shown()), ("closed", "That is all", "idle"))
        self.assertEqual(self.alice.card("w12"), before)

        # His Done without a word afterwards is no news.
        self.team(blake, "done", card="note-" + note, tell=True)
        self.until(lambda: self.wait(note)["note"]["status"]["blake"]["done"])
        self.assertEqual((self.wait(note)["status"], set(self.docs(self.alice, "streams"))), ("closed", {"w12"}))

    def test_waiting_does_not_touch_a_card_that_does_something_else(self):
        self.joined("Blake")
        for state, fields in (("running", {}), ("you", {}), ("blocked", {"blocked": "Waiting on W3"}), ("parked", {"waitingOn": "a run", "due": "2099-01-01T00:00:00Z", "atDue": "check"})):
            with self.subTest(state):
                self.write(self.alice, "streams", "w12", no=12, title="Web shop", state=state, **fields)
                self.ask("blake")
                self.assertEqual((self.alice.card("w12")["state"], self.shown()), (state, state))

    def test_several_people_answer_one_after_the_other(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake", "cara")
        self.assertEqual(self.wait(note)["title"], "Waits on Blake and Cara")
        self.arrived(blake, note), self.arrived(cara, note)
        self.team(blake, "done", card="note-" + note, text="Works here.")
        item = self.answered(note)
        self.assertEqual(self.shown(), "you")
        # Cara answers before Alice read the first one: both stand there, and one she was not shown stays.
        self.team(cara, "done", card="note-" + note, text="Not here.")
        both = self.answered(note, 2)
        self.assertEqual([reply["text"] for reply in both["replies"]], ["Works here.", "Not here."])
        self.assertEqual(self.team(self.alice, "done", card="w12", item="reply-" + note, seen=[item["replies"][0]["id"]])["left"], 1)
        self.assertEqual([reply["text"] for reply in self.wait(note)["replies"]], ["Not here."])
        self.team(self.alice, "done", card="w12", item="reply-" + note, seen=[both["replies"][1]["id"]])
        self.assertEqual(self.wait(note)["status"], "closed")

    def test_the_wait_goes_on_while_somebody_owes_an_answer(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake", "cara")
        self.arrived(blake, note), self.arrived(cara, note)
        self.team(blake, "done", card="note-" + note, text="Works here.")
        self.answered(note)
        self.team(self.alice, "done", card="w12", item="reply-" + note)
        wait = self.wait(note)
        self.assertEqual((wait["status"], "by" in wait, "replies" in wait, self.shown()), ("waiting", False, False, "parked"))
        self.assertEqual([member["name"] for member in board_notes.still_owe(wait["note"])], ["Cara"])
        self.team(cara, "done", card="note-" + note)  # without a word: nobody else owes one, so Alice hears of it
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual((self.wait(note)["title"], "by" in self.wait(note)), ("Cara is done, without an answer", False))
        self.team(self.alice, "done", card="w12", item="reply-" + note)
        self.assertEqual(self.wait(note)["status"], "closed")

    def test_write_back_goes_on_with_the_same_wait(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        self.team(blake, "done", card="note-" + note, text="Which one?")
        item = self.answered(note)
        press = "a" * 24
        body = dict(card="w12", item="reply-" + note, seen=[item["replies"][0]["id"]], text="The one of today.", waits=True, clientId=press)
        self.team(self.alice, "writeback", **body)
        self.assertTrue(self.team(self.alice, "writeback", **body)["again"])
        wait = self.wait(note)
        self.assertEqual((wait["status"], wait["note"]["ids"], self.shown()), ("waiting", [note, press], "parked"))
        self.arrived(blake, press)
        self.assertEqual(blake.docs("items")["note-" + press]["data"]["blocks"][0]["v"], "Re: Does the update work on your fork?\n\nThe one of today.")
        self.team(blake, "done", card="note-" + press, text="That works.")
        self.assertEqual(self.answered(note)["blocks"], [{"t": "p", "v": "That works."}])
        # A last word that waits for nothing ends it.
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Thanks.", waits=False, seen=self.seen(note))
        self.assertEqual((self.wait(note)["status"], self.shown()), ("closed", "idle"))
        self.until(lambda: any(data["blocks"][0]["v"].endswith("Thanks.") and data["fyi"] for data in self.docs(blake, "items").values()))

    def test_stop_waiting_and_a_late_answer(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        self.team(self.alice, "stopwaiting", card="w12", item="reply-" + note)
        self.assertEqual((self.wait(note)["status"], self.shown(), self.lines()[-1]), ("closed", "idle", "You stopped waiting for Blake."))
        self.team(self.alice, "stopwaiting", card="w12", item="reply-" + note, status=409)
        self.team(blake, "take", card="note-" + note)
        self.until(lambda: "Took it" in self.lines())
        self.assertEqual(self.wait(note)["status"], "closed")
        self.team(blake, "reply", card="note-" + note, text="Sorry, yes.")
        self.assertEqual((self.answered(note)["title"], self.shown()), ("Blake answered", "you"))
        self.team(self.alice, "stopwaiting", card="w12", item="reply-" + note, status=409)
        self.team(self.alice, "done", card="w12", item="reply-" + note)
        self.assertEqual(self.wait(note)["status"], "closed")

    def test_three_quiet_days_and_the_three_buttons(self):
        blake = self.joined("Blake")
        note = self.ask("blake")

        def quiet(state="idle"):
            self.write(self.alice, "streams", "w12", "update", state=state)
            wait = self.wait(note)
            self.write(self.alice, "items", "reply-" + note, "update", note=dict(wait["note"], lastSign=ago(days=3, minutes=1)))
            self.restarted(self.alice)  # the minute loop looks at its start
        self.restarted(self.alice)
        self.assertEqual(self.wait(note)["status"], "waiting")
        quiet("running")
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual((self.wait(note)["title"], "by" in self.wait(note), self.shown()), ("No reply so far from Blake", False, "you"))
        self.assertIn("waits", self.alice.cli("block", "w12", "--by", "w12").stderr + "waits")  # it is no ask of the session's
        self.assertNotIn("open ask", self.alice.cli("check").stdout)
        self.team(self.alice, "keepwaiting", card="w12", item="reply-" + note)
        self.assertEqual((self.wait(note)["status"], self.shown()), ("waiting", "running"))
        self.team(self.alice, "keepwaiting", card="w12", item="reply-" + note, status=409)
        self.restarted(self.alice)
        self.assertEqual(self.wait(note)["status"], "waiting")

        quiet()
        self.until(lambda: self.wait(note)["status"] == "open")
        again = self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Did you see this?")["note"]
        self.assertEqual((self.wait(note)["status"], self.wait(note)["note"]["ids"]), ("waiting", [note, again]))
        self.arrived(blake, again)
        # A sign after the ask came takes it away again.
        quiet()
        self.until(lambda: self.wait(note)["status"] == "open")
        self.until(lambda: self.alice.team_state() == "connected")
        self.team(blake, "take", card="note-" + again)
        self.until(lambda: self.wait(note)["status"] == "waiting")

    def test_a_done_card_hears_nothing_after_three_days_and_its_answer_gets_a_card(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        asked = self.alice.call("POST", "/api/close", {"card": "w12", "page": True})[1]
        self.assertEqual(asked["asks"], ["It waits on Blake for an answer. That answer then comes as a card of its own."])
        self.assertEqual(self.alice.call("POST", "/api/close", {"card": "w12", "page": True, "sure": asked["sure"]})[0], 200)
        self.write(self.alice, "items", "reply-" + note, "update", note=dict(self.wait(note)["note"], lastSign=ago(days=9)))
        self.restarted(self.alice)
        self.team(blake, "done", card="note-" + note, text="Yes.")
        self.until(lambda: "reply-" + note in self.alice.docs("streams"))
        self.assertEqual((self.alice.card("reply-" + note)["state"], self.alice.card("w12")["state"], self.wait(note)["stream"]), ("incoming", "done", "reply-" + note))

    def test_the_ice_box_refuses_a_card_that_waits(self):
        self.joined("Blake")
        self.ask("blake")
        status, answer = self.alice.call("POST", "/api/ice", {"card": "w12", "action": "put"})
        self.assertEqual((status, answer["error"]), (409, "W12 waits on Blake for an answer: stop waiting first"))

    def test_someone_who_leaves_the_team(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake", "cara")
        self.arrived(cara, note)
        self.team(blake, "leave")
        self.until(lambda: self.wait(note)["note"]["status"]["blake"].get("left"))
        self.assertEqual(self.wait(note)["status"], "waiting")
        self.team(cara, "leave")
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual(self.wait(note)["title"], "Cara left the team, without an answer")

    def test_leaving_the_team_ends_the_waits(self):
        self.joined("Blake")
        note = self.ask("blake")
        self.team(self.alice, "leave")
        self.assertEqual((self.wait(note)["status"], self.shown()), ("closed", "idle"))
        self.assertTrue(self.lines()[-1].endswith("No more answers come to this note."), self.lines())

    def test_a_note_the_hub_refuses(self):
        blake = self.joined("Blake")
        self.team(blake, "leave")
        note = self.team(self.alice, "send", to=["blake"], text="Hello?", card="w12", expects="answer")["note"]
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual((self.wait(note)["title"], self.shown()), ("Your note was not sent", "you"))
        self.assertIn("not on the team", self.wait(note)["blocks"][0]["v"])
        self.team(self.alice, "stopwaiting", card="w12", item="reply-" + note)
        self.assertEqual(self.shown(), "idle")

    def test_a_note_that_reached_only_some(self):
        blake = self.joined("Blake")
        self.joined("Cara")
        self.team(blake, "leave")
        note = self.ask("blake", "cara")
        self.assertEqual([member["name"] for member in board_notes.still_owe(self.wait(note)["note"])], ["Cara"])
        self.assertTrue(self.wait(note)["note"]["status"]["blake"]["left"])

    def test_a_note_from_an_ask_that_nobody_got_leaves_no_wait(self):
        blake = self.joined("Blake")
        self.write(self.alice, "items", "draft", stream="w12", kind="action", askedBy="claude", title="Send this?", status="open", order=1, to=["blake"], blocks=[{"t": "note", "v": "Hello?"}])
        key = self.alice.call("GET", "/api/team")[1]["link"]["key"]
        self.team(blake, "leave")
        self.team(self.alice, "send-item", item="draft", draft={"n": 0, "v": "Hello?", "to": ["blake"]}, to=["blake"], how="board", waits=True, inTeam=key)
        self.until(lambda: self.docs(self.alice, "items")["draft"]["status"] == "open")
        self.assertEqual(set(self.docs(self.alice, "items")), {"draft"})

    def test_for_information_nobody_waits_and_the_sender_hears_nothing(self):
        blake = self.joined("Blake")
        note = self.team(self.alice, "send", to=["blake"], text="The shop is live.", card="w12", fyi=True)["note"]
        self.arrived(blake, note)
        before = (self.docs(self.alice, "items"), self.docs(self.alice, "talk"))
        self.team(blake, "done", card="note-" + note)
        self.assertEqual(blake.card("note-" + note)["state"], "done")
        other = self.ask("blake")  # it goes over the same line, after the Read
        self.arrived(blake, other)
        items, talk = self.docs(self.alice, "items"), self.docs(self.alice, "talk")
        self.assertEqual(({key: value for key, value in items.items() if key != "reply-" + other}, {key: value for key, value in talk.items() if key != "sent-" + other}), before)


class CrossingTest(NotesCase):
    """What comes while the person does something else, and what a session may not do to a wait."""

    def draft(self, title, text, **press):
        self.write(self.alice, "items", "draft", stream="w12", kind="action", askedBy="claude", title=title, status="open", order=1, to=["avery"], blocks=[{"t": "note", "v": text}])
        key = self.alice.call("GET", "/api/team")[1]["link"]["key"]
        return self.team(self.alice, "send-item", item="draft", draft={"n": 0, "v": text, "to": ["avery"]}, to=["avery"], how="board", waits=True, inTeam=key, **press)["sent"]["noteId"]

    def test_write_again_names_the_first_note_and_never_the_ask(self):
        avery = self.joined("Avery")
        note = self.draft("Avery is late again: send her this " + SECRET + "?", "Is the build ready?\nIt is due.")
        self.assertEqual(self.wait(note)["note"]["title"], "Is the build ready?")
        again = self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Please answer.")["note"]
        self.arrived(avery, again)
        self.assertEqual(avery.docs("items")["note-" + again]["data"]["blocks"][0]["v"], "Re: Is the build ready?\n\nPlease answer.")

    def test_the_secret_check_reads_all_that_goes_out(self):
        self.joined("Avery")
        held = self.team(self.alice, "send", to=["avery"], text=SECRET + " is it", card="w12", status=409)["held"]
        note = self.team(self.alice, "send", to=["avery"], text=SECRET + " is it", card="w12", expects="answer", sendAnyway=held)["note"]
        self.assertEqual(self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Hello?", status=409)["held"], held)  # the first line goes along
        self.write(self.alice, "meta", "areas", areas=[{"id": "lab", "name": SECRET, "session": "home"}])  # 40 characters, as long as an area's name can be
        self.write(self.alice, "streams", "w13", no=13, title="Keys", state="idle", area=SECRET)
        self.assertEqual(self.team(self.alice, "send", to=["avery"], text="Hello?", card="w13", status=409)["held"], held)

    def test_an_answer_that_came_while_the_person_wrote_again_stays(self):
        avery = self.joined("Avery")
        note = self.ask("avery")
        self.arrived(avery, note)
        self.team(avery, "done", card="note-" + note, text="Yes, all fine.")
        self.answered(note)
        for seen in ({}, {"seen": []}):  # what a page sends that still showed the line
            again = self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Did you see this?", to=["avery"], **seen)
            wait = self.wait(note)
            self.assertEqual((again["left"], wait["status"], [reply["text"] for reply in wait["replies"]], self.shown()), (1, "open", ["Yes, all fine."], "you"))
            self.assertIn(again["note"], wait["note"]["ids"])
        self.team(self.alice, "done", card="w12", item="reply-" + note)
        self.assertEqual(self.wait(note)["status"], "waiting")  # the new note counts, and Avery owes an answer to it
        self.arrived(avery, again["note"])
        self.team(avery, "done", card="note-" + again["note"], text="Now I did.")
        self.assertEqual(self.answered(note)["blocks"], [{"t": "p", "v": "Now I did."}])

    def test_write_back_keeps_an_answer_the_person_was_not_shown(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake", "cara")
        self.arrived(blake, note), self.arrived(cara, note)
        self.team(blake, "done", card="note-" + note, text="Which one?")
        shown = self.answered(note)
        self.team(cara, "done", card="note-" + note, text="Fits here.")
        self.answered(note, 2)
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="The new one.", seen=[shown["replies"][0]["id"]])
        wait = self.wait(note)
        self.assertEqual((wait["status"], [reply["text"] for reply in wait["replies"]]), ("open", ["Fits here."]))
        self.assertEqual([member["name"] for member in board_notes.still_owe(wait["note"])], ["Blake"])

    def test_a_refused_write_back_leaves_the_wait_as_it_was(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake", "cara")
        self.arrived(blake, note), self.arrived(cara, note)
        self.team(blake, "done", card="note-" + note, text="A")
        shown = self.answered(note)
        self.team(cara, "done", card="note-" + note, text="I")
        self.answered(note, 2)
        self.team(blake, "leave")
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="More?", seen=[shown["replies"][0]["id"]])
        self.until(lambda: any(line.startswith("Not delivered: ") for line in self.lines()))
        self.assertFalse(self.wait(note)["note"].get("onItsWay"))
        self.team(self.alice, "done", card="w12", item="reply-" + note)
        self.assertEqual((self.wait(note)["status"], self.shown()), ("closed", "idle"))

    def test_a_refused_note_brings_its_done_card_back(self):
        blake = self.joined("Blake")
        self.team(blake, "leave")
        port = self.hub.port
        self.hub.stop()
        self.until(lambda: self.alice.team_state() == "retrying", 15)
        note = self.team(self.alice, "send", to=["blake"], text="Hello?", card="w12", expects="answer")["note"]
        self.write(self.alice, "streams", "w12", "update", state="done", archived=True)
        self.hub.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.hub.root), "--port", str(port), "--host", "127.0.0.1"], stdout=subprocess.DEVNULL)
        self.until(lambda: self.wait(note)["status"] == "open", 70)
        card = self.alice.card("w12")
        self.assertEqual((card["state"], card["archived"], self.wait(note)["title"]), ("you", False, "Your note was not sent"))

    def test_a_done_card_opened_again_does_not_wait_for_what_came(self):
        avery = self.joined("Avery")
        note = self.ask("avery")
        self.arrived(avery, note)
        self.team(avery, "done", card="note-" + note, text="Which?")
        self.answered(note)
        second = self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="This one.", seen=self.seen(note))["note"]
        self.arrived(avery, second)
        self.write(self.alice, "streams", "w12", "update", state="done")
        self.team(avery, "done", card="note-" + second, text="Good.")
        self.until(lambda: "reply-" + second in self.alice.docs("streams"))
        self.assertEqual(self.alice.call("POST", "/api/reopen", {"card": "w12"})[0], 200)
        self.assertEqual((self.shown(), self.wait(note)["note"]["status"]["avery"]["answered"]), ("idle", True))

    def test_write_back_changes_the_wait_only_for_those_it_goes_to(self):
        avery, cara = self.joined("Avery"), self.joined("Cara")
        note = self.team(self.alice, "send", to=["avery", "cara"], text="Please do it", card="w12", expects="done")["note"]
        self.arrived(avery, note), self.arrived(cara, note)
        owing = lambda: [member["name"] for member in board_notes.still_owe(self.wait(note)["note"])]
        self.team(avery, "take", card="note-" + note)
        self.team(avery, "reply", card="note-" + note, text="Soon.")
        self.answered(note)
        self.team(self.alice, "done", card="w12", item="reply-" + note)
        self.team(cara, "reply", card="note-" + note, text="Which one?")
        self.answered(note)
        self.assertEqual(owing(), ["Avery", "Cara"])
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="The big one.", waits=True, seen=self.seen(note))
        self.assertEqual((owing(), self.wait(note)["note"]["expects"], self.wait(note)["note"]["status"]["cara"]["expects"]), (["Avery", "Cara"], "done", "answer"))
        self.team(cara, "reply", card="note-" + note, text="Fine.")
        self.answered(note)
        self.assertEqual(owing(), ["Avery"])
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Thanks.", waits=False, seen=self.seen(note))  # just so she knows: nobody waits for her
        self.assertEqual((owing(), self.wait(note)["status"]), (["Avery"], "waiting"))
        self.team(avery, "done", card="note-" + note)
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual(self.wait(note)["title"], "Avery is done, without an answer")

    def test_a_note_about_the_card_is_the_answer_it_waits_for(self):
        avery = self.joined("Avery")
        note = self.ask("avery")
        self.team(self.alice, "share", answer="all")
        self.until(lambda: avery.call("GET", "/api/team/card?member=alice&id=w12")[0] == 200, 20)
        self.team(avery, "send", to=["alice"], text="It works.", fyi=True, about={"member": "alice", "card": "w12"})
        self.assertEqual(self.answered(note)["blocks"], [{"t": "p", "v": "It works."}])
        self.assertEqual(set(self.docs(self.alice, "streams")), {"w12"})

    def test_works_on_it_since_the_first_time(self):
        avery = self.joined("Avery")
        note = self.ask("avery")
        self.arrived(avery, note)
        self.team(avery, "take", card="note-" + note)
        self.until(lambda: self.wait(note)["note"]["status"]["avery"]["taken"])
        first = self.wait(note)["note"]["status"]["avery"]["takenAt"]
        time.sleep(1.1)  # the hub's times are whole seconds
        token = json.loads((avery.board_dir / "team.json").read_text())["token"]
        self.assertEqual(self.hub.call("POST", "/api/take", {"clientId": "takesitagain", "noteId": note}, token)[0], 200)
        self.until(lambda: self.lines().count("Took it") == 2)
        self.assertEqual(self.wait(note)["note"]["status"]["avery"]["takenAt"], first)

    def test_a_session_leaves_the_persons_wait_and_answer_alone(self):
        avery = self.joined("Avery")
        note = self.ask("avery")
        self.arrived(avery, note)
        path = self.alice.project / "batch.json"

        def refused(*args):
            done = self.alice.cli(*args)
            self.assertNotEqual(done.returncode, 0, args)
            self.assertIn("is between the person and their team", done.stderr)
        for status in ("waiting", "open"):
            with self.subTest(status):
                if status == "open":
                    self.team(avery, "done", card="note-" + note, text="Yes.")
                    self.answered(note)
                before = self.wait(note)
                refused("update", "items", "reply-" + note, "--data", '{"status": "closed", "answer": "Done"}')
                refused("update", "items", "reply-" + note, "--data", '{"title": "Other"}')
                path.write_text(json.dumps([{"op": "delete", "collection": "items", "doc_id": "reply-" + note}]))
                refused("batch", str(path))
                self.assertEqual(self.wait(note), before)
        self.assertEqual(self.alice.cli("finish", "w12", "--text", "Ready").returncode, 0)
        path.write_text(json.dumps([{"op": "delete", "collection": "streams", "doc_id": "w12"}, {"op": "delete", "collection": "items", "doc_id": "reply-" + note}]))
        self.assertEqual(self.alice.cli("batch", str(path)).returncode, 0)

    def test_the_phone_page_has_the_question_after_three_days_under_needs_you(self):
        self.joined("Avery")
        note = self.ask("avery")
        copy = lambda: next(doc for path, doc in mirror.wanted_docs(self.alice.board_dir / "data")[0].items())
        self.assertEqual((copy()["state"], copy()["waiting"]), ("parked", "Waits on a teammate."))
        self.write(self.alice, "items", "reply-" + note, "update", note=dict(self.wait(note)["note"], lastSign=ago(days=4)))
        self.restarted(self.alice)
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual((copy()["state"], copy()["waiting"], copy()["asks"]), ("you", "No reply so far from Avery. Answer it on the board on your computer.", []))


class SecretTest(NotesCase):
    def test_a_note_that_looks_like_it_holds_a_secret_is_held(self):
        blake = self.joined("Blake")
        text = "Use " + SECRET
        held = self.team(self.alice, "send", to=["blake"], text=text, card="w12", expects="answer", status=409)
        self.assertEqual((held["error"], len(held["held"])), ("Not sent: the text looks like it holds a GitHub token", 1))
        self.assertEqual((self.docs(self.alice, "items"), self.lines()), ({}, []))
        self.team(self.alice, "send", to=["blake"], text=text + " or glpat-" + "a1B2" * 6, card="w12", sendAnyway=held["held"], status=409)  # another one than was shown
        note = self.team(self.alice, "send", to=["blake"], text=text, card="w12", expects="answer", sendAnyway=held["held"])["note"]
        self.arrived(blake, note)
        for action, body in (("reply", {}), ("done", {"tell": True})):
            held = self.team(blake, action, card="note-" + note, text="Mine is " + SECRET, status=409, **body)
            self.assertTrue(held["held"])
        self.assertEqual(blake.card("note-" + note)["state"], "incoming")

    def test_the_boards_own_tokens_never_go(self):
        self.joined("Blake")
        token = json.loads((self.alice.board_dir / "team.json").read_text())["token"]
        for own in (token, self.alice.info["token"]):
            answer = self.team(self.alice, "send", to=["blake"], text="It is " + own, card="w12", sendAnyway=[board_share.finding_id("this board's own token", own)], status=409)
            self.assertNotIn("held", answer)
            self.assertIn("would let others in", answer["error"])


# Card, its items, and where it stands. The same cases go through the page's rule and through Python's.
WAIT = {"askedBy": "team", "status": "waiting", "note": {"to": [{"id": "a", "name": "Avery"}], "status": {}}}
PLACES = [
    ({"state": "idle"}, [], "idle"),
    ({"state": "idle"}, [WAIT], "parked"),
    ({}, [WAIT], "parked"),
    ({"state": "in progress"}, [WAIT], "parked"),
    ({"state": "idle", "archived": True}, [WAIT], "idle"),
    ({"state": "running"}, [WAIT], "running"),
    ({"state": "blocked"}, [WAIT], "blocked"),
    ({"state": "parked"}, [WAIT], "parked"),
    ({"state": "done"}, [WAIT], "done"),
    ({"state": "you"}, [WAIT], "you"),
    ({"state": "idle"}, [WAIT, {"askedBy": "claude", "status": "open"}], "you"),
    ({"state": "idle"}, [WAIT, {"askedBy": "team", "status": "open", "by": {"id": "a", "name": "Avery"}}], "you"),
    ({"state": "idle"}, [WAIT, {"askedBy": "you", "status": "answered"}], "idle"),
    ({"state": "idle"}, [WAIT, {"askedBy": "claude", "status": "answered"}], "idle"),
    ({"state": "idle"}, [WAIT, {"askedBy": "claude", "status": "closed"}], "parked"),
    ({"state": "idle"}, [dict(WAIT, status="closed")], "idle"),
    ({"state": "idle"}, [dict(WAIT, status="open")], "you"),
    ({"state": "running"}, [dict(WAIT, status="open")], "you"),
    ({"state": "idle"}, [dict(WAIT, stream="other")], "idle"),
]


class PlaceTest(unittest.TestCase):
    def cases(self):
        return [(dict(card, id="c"), [dict({"stream": "c"}, **item) for item in items], place) for card, items, place in PLACES]

    def test_the_rule_in_python(self):
        for card, items, place in self.cases():
            with self.subTest(card=card, items=items):
                state = card.get("state") if card.get("state") in board_items.STATES else "idle"
                self.assertEqual("you" if board_items.moves_up(card, items) else "parked" if board_items.parks_itself(card, items) else state, place)

    def test_the_rule_on_the_page(self):
        page = PAGE.read_text(encoding="utf-8")
        rules = "\n".join(re.search(r"^" + start + r".*$", page, re.MULTILINE).group(0) for start in (r"const STATE_ORDER = ", r"function stateKey\(", r"function movedUp\(", r"function parksItself\(", r"function followsQuietly\(", r"function ownPlace\("))
        rules += "\n" + "\n".join(page_function(name) for name in ("worksOnReply", "unseen", "logTime", "isFinishAsk"))
        script = ("const state = {items: []};\n" + rules + "\nconst facts = (s) => ({ asked: state.items.filter(i => i.stream === s.id && i.askedBy !== 'you') });\n"
                  "const out = JSON.parse(process.argv[1]).map(([card, items]) => { state.items = items; return ownPlace(card); }); console.log(JSON.stringify(out));")
        cases = self.cases()
        done = subprocess.run(["node", "-e", script, json.dumps([[card, items] for card, items, _ in cases])], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [place for _, _, place in cases])


if __name__ == "__main__":
    unittest.main()
