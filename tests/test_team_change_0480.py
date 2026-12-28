"""Tests of what a change of team does to the notes a session drafted for several people, to a card on ice and to the copy for the
phone (0.48.0). Real boards on one hub that holds two teams, whose people have the same ids, and the whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_change_0480.py
"""

import http.client
import json
import shutil
import socket
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import test_notes_send
import test_page_0430
import test_phone_helper
import test_team
import test_team3_page
import test_teams_board
from test_board import CHROME, SKILL
from test_hub import wait_until
from test_layout_0380 import card
from test_page_0430 import NOTE, item

sys.path.insert(0, str(SKILL))
import board_close  # noqa: E402
import board_notes  # noqa: E402
import board_team  # noqa: E402
import mirror  # noqa: E402

NEXT_DAN = "Dan of the next team"
OLDER = (409, {"error": "This page is older than the board. Reload it, then send again."})


class TeamChangeTest(test_teams_board.BoardsTest):
    """Alice, Dan and Cara on the first team. The next team is Mia's, with another Dan."""

    next_team, between, got = test_teams_board.LeaveTest.next_team, test_teams_board.LeaveTest.between, test_teams_board.LeaveTest.got

    def setUp(self):
        super().setUp()
        self.dan, self.cara = self.join(self.board("Dan")), self.join(self.board("Cara"))
        self.team(self.alice, lambda answer: len(answer["members"] or []) == 3)
        self.write(self.alice, "w1", no=1, title="Release", state="you")
        self.key = self.link_key()

    def link_key(self):
        return self.ok(self.alice, "GET", "/api/team")["link"]["key"]

    def draft(self, item_id, *blocks, **more):
        data = dict({"stream": "w1", "kind": "action", "askedBy": "claude", "title": "Send this", "status": "open", "order": 1, "options": [], "blocks": list(blocks)}, **more)
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "set", "collection": "items", "doc_id": item_id, "data": data}]})

    def change_item(self, item_id, **fields):
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "items", "doc_id": item_id, "data": fields}]})

    def item(self, item_id):
        return self.alice.docs("items")[item_id]["data"]

    def press(self, item_id, **body):
        return self.alice.call("POST", "/api/team/send-item", dict({"item": item_id, "how": "board", "waits": False}, **body))

    def test_a_draft_for_several_loses_every_receiver(self):
        note = lambda text, **more: dict({"t": "note", "v": text}, **more)
        self.draft("list", note("One"), to=["dan", "cara"])
        self.draft("all", note("One"), to="all")
        self.draft("each", {"t": "h", "v": "Two notes"}, note("One", to="dan"), note("Two", to=["cara", "Mia"]))
        self.draft("stranger", note("One"), to="Mia")
        self.assertEqual({name: self.item(name)["toTeam"] for name in ("list", "all", "each", "stranger")}, dict.fromkeys(("list", "all", "each", "stranger"), self.key))
        other_dan, change = self.next_team()
        change()
        said = lambda words: {"t": "p", "v": words}
        self.assertEqual(self.item("list")["blocks"], [said("This note was for Dan, Cara of Team, a team you have left."), note("One")])
        self.assertEqual(self.item("all")["blocks"], [said("This note was for everyone of Team, a team you have left."), note("One")])
        self.assertEqual(self.item("each")["blocks"], [{"t": "h", "v": "Two notes"}, said("This note was for Dan of Team, a team you have left."), note("One"),
                                                       said("This note was for Cara of Team, a team you have left, and for Mia."), note("Two")])
        self.assertEqual(self.item("stranger")["blocks"], [said("This note was for Mia. You have left Team since."), note("One")])
        self.assertEqual([(self.item(name)["to"], self.item(name)["toTeam"]) for name in ("list", "all", "each", "stranger")], [(None, None)] * 4)
        # A page that still shows the old draft sends nothing. Once the person ticks somebody of this team, it goes.
        self.assertEqual(self.press("list", to=["dan"], draft={"v": "One", "to": ["dan", "cara"]}), (409, {"error": "Claude changed this note, look at it again"}))
        self.assertEqual(self.press("list", to=["dan"], text=NEXT_DAN, draft={"v": "One", "to": None}, inTeam=self.link_key())[0], 200)
        self.assertTrue(wait_until(lambda: self.got(other_dan), 10))
        self.assertEqual((self.got(other_dan), self.got(self.dan)), (["From Alice: " + NEXT_DAN], []))

    def test_a_note_that_went_out_does_not_come_back_as_a_draft(self):
        self.draft("two", {"t": "note", "v": "First"}, {"t": "note", "v": "Second"}, to="dan", options=["Ship", "Wait"])
        status, first = self.press("two", to=["dan"], draft={"v": "First", "to": "dan"}, inTeam=self.key)
        self.assertEqual((status, first["open"]), (200, True))
        self.assertTrue(wait_until(lambda: self.got(self.dan), 10))
        other_dan, change = self.next_team()
        change()
        self.assertEqual([(draft["v"], draft["to"], bool(draft["sent"])) for draft in board_notes.drafts_of(self.item("two"))], [("First", "dan", True), ("Second", None, False)])
        again = self.press("two", to=["dan"], draft={"v": "First", "to": "dan"}, inTeam=self.link_key())[1]
        self.assertEqual((again.get("again"), again["sent"]["noteId"]), (True, first["sent"]["noteId"]))
        time.sleep(1)
        self.assertEqual(self.got(other_dan), [])

    def test_two_notes_with_the_same_words_go_out_apart(self):
        note = lambda **more: dict({"t": "note", "v": "The release is at 5"}, **more)
        self.draft("ask", note(to="dan"), note(to="cara"))
        other_dan, change = self.next_team()
        change()
        drafts = lambda: [bool(draft["sent"]) for draft in board_notes.drafts_of(self.item("ask"))]
        press = lambda n, to, text: self.press("ask", to=[to], text=text, draft={"n": n, "v": "The release is at 5", "to": None}, inTeam=self.link_key())[1]
        second = press(1, "mia", "Mia, at 5")
        self.assertEqual((second["open"], drafts()), (True, [False, True]))
        self.assertEqual(press(1, "mia", "Mia, at 5")["sent"], second["sent"])  # pressed twice
        self.assertEqual((press(0, "dan", "Dan, at 5")["open"], drafts()), (False, [True, True]))
        self.assertTrue(wait_until(lambda: self.got(other_dan) and self.got(self.mia), 10))
        self.assertEqual((self.got(other_dan), self.got(self.mia)), (["From Alice: Dan, at 5"], ["From Alice: Mia, at 5"]))

    def test_a_draft_from_before_the_join_goes_only_to_who_is_ticked(self):
        other_dan, _ = self.next_team()
        self.ok(self.alice, "POST", "/api/team/leave", {})
        self.draft("before", {"t": "note", "v": "One"}, to=["dan"])
        self.assertEqual(self.item("before")["toTeam"], "")
        self.join(self.alice, link=self.ok(self.mia, "POST", "/api/team/invite", {"name": "Alice"})["link"])
        self.team(self.alice, lambda answer: any(member["id"] == "dan" for member in answer["members"] or []))
        self.assertEqual(self.press("before", to=["dan"], draft={"v": "One", "to": ["dan"]}), OLDER)  # a page that ticks by the ids of the draft
        self.assertEqual(self.press("before", to=["dan"], draft={"v": "One", "to": ["dan"]}, inTeam=self.key)[0], 409)  # ticked in the team before
        self.assertEqual((self.item("before")["status"], self.got(other_dan)), ("open", []))
        self.assertEqual(self.press("before", to=["dan"], draft={"v": "One", "to": ["dan"]}, inTeam=self.link_key())[0], 200)
        self.assertTrue(wait_until(lambda: self.got(other_dan), 10))

    def test_ticks_made_in_the_team_before_reach_nobody(self):
        """A draft that names nobody is not changed by the leave: only the page knows in which team the person ticked."""
        self.draft("open", {"t": "note", "v": "One"})
        other_dan, change = self.next_team()
        change()
        status, answer = self.press("open", to=["dan"], draft={"v": "One", "to": None}, inTeam=self.key)
        self.assertEqual((status, "begun in another team" in answer["error"]), (409, True))
        # A page of 0.47.0 that is still open says no team, nor with a note from Send to.... board.py names no page, and goes on.
        self.assertEqual(self.press("open", to=["dan"], draft={"v": "One", "to": None}), OLDER)
        body = {"to": ["dan"], "text": "By hand", "card": "w1"}
        origin = "http://127.0.0.1:" + str(self.alice.info["port"])
        asked = urllib.request.Request(origin + "/api/team/send", json.dumps(body).encode(), {"Content-Type": "application/json", "X-Board-Token": self.alice.info["token"], "Origin": origin})
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(asked, timeout=10)
        self.assertEqual((refused.exception.code, json.loads(refused.exception.read())), OLDER)
        self.assertEqual((self.item("open")["status"], self.got(other_dan)), ("open", []))
        self.ok(self.alice, "POST", "/api/team/send", body)

    def test_a_write_that_leaves_an_old_receiver_leaves_the_team(self):
        self.draft("mixed", {"t": "note", "v": "One", "to": "dan"}, {"t": "note", "v": "Two"}, status="closed")
        _, change = self.next_team()
        change()
        self.change_item("mixed", status="open", to="mia")  # opened again for Mia, and the first note still names the Dan of before
        self.assertEqual(self.item("mixed")["toTeam"], self.key)
        self.assertEqual(self.press("mixed", to=["dan"], draft={"v": "One", "to": "dan"})[0], 409)
        self.change_item("mixed", blocks=[{"t": "note", "v": "One", "to": "mia"}])
        self.assertEqual(self.item("mixed")["toTeam"], self.key)  # the ask's own `to` is of before for all the server knows
        self.change_item("mixed", to=None, blocks=[{"t": "note", "v": "One", "to": "mia"}])
        self.assertEqual(self.item("mixed")["toTeam"], self.link_key())
        self.draft("plain", {"t": "p", "v": "No note"})
        self.assertNotIn("toTeam", self.item("plain"))

    def test_an_ask_whose_note_never_left_is_open_again(self):
        self.draft("ask", {"t": "note", "v": "One"}, to=["dan", "cara"])
        self.hub.stop()
        self.assertTrue(wait_until(lambda: self.alice.team_state() == "retrying", 15))
        sent = self.press("ask", to=["dan", "cara"], waits=True, draft={"v": "One", "to": ["dan", "cara"]}, inTeam=self.key)[1]["sent"]
        self.assertEqual(self.item("ask")["status"], "closed")
        self.assertIn("pending", self.ok(self.alice, "POST", "/api/team/leave", {}))
        ask = self.item("ask")
        self.assertEqual((ask["status"], ask["sent"], ask["sentNotes"]), ("open", None, []))
        self.assertNotIn("reply-" + sent["noteId"], self.alice.docs("items"))  # nobody waits for an answer to it
        self.assertIn("Not delivered: the hub did not take it before you left Team", self.lines(self.alice, "w1"))
        self.hub.restart()
        self.assertTrue(wait_until(lambda: self.alice.team_state() == "not joined", 40))
        self.assertEqual(self.item("ask")["blocks"][0]["v"], "This note was for Dan, Cara of Team, a team you have left.")
        self.assertEqual((self.got(self.dan), self.got(self.cara)), ([], []))

    def test_a_card_on_ice_with_an_earlier_tick_is_asked_about(self):
        self.between = lambda: (self.write(self.alice, "p1", no=21, title="Only for the first team", state="idle", private=False), self.ok(self.alice, "POST", "/api/ice", {"action": "put", "card": "p1"}))
        _, change = self.next_team()
        self.ok(self.mia, "POST", "/api/team/visibility", {"visibility": "private"})
        change()
        link = self.ok(self.alice, "GET", "/api/team")["link"]
        self.assertEqual((link["ask"], link["ticked"]), ("ticked", 1))
        self.ok(self.alice, "POST", "/api/reopen", {"card": "p1"})
        time.sleep(2)  # the quiet time of the tests is half a second
        self.assertEqual(self.mia.call("GET", "/api/team/card?member=alice&id=p1")[0], 404)
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "new-only"})
        self.assertEqual((self.alice.card("p1")["private"], self.alice.card("p1")["archived"]), (True, False))

    # "Mark this card done" (board_close.py) on cards that have to do with a team.

    def close(self, card_id, **body):
        return self.alice.call("POST", "/api/close", dict({"card": card_id, "page": True}, **body))

    def test_a_card_closed_over_a_note_that_never_left_comes_back(self):
        self.draft("ask", {"t": "note", "v": "One"}, to="dan")
        self.draft("later", {"t": "note", "v": "Two"}, to="dan")
        self.write(self.alice, "w2", no=2, title="Deploy", state="you")
        self.draft("followed", {"t": "note", "v": "Three"}, to="dan", stream="w2")
        self.hub.stop()
        self.assertTrue(wait_until(lambda: self.alice.team_state() == "retrying", 15))
        self.assertEqual(self.press("ask", to=["dan"], draft={"v": "One", "to": "dan"}, inTeam=self.key)[0], 200)
        self.assertEqual(self.press("followed", to=["dan"], draft={"v": "Three", "to": "dan"}, inTeam=self.key, waits=True)[0], 200)
        waits = self.close("w2")[1]
        self.assertEqual(waits["asks"], ["It waits on Dan for an answer. That answer then comes as a card of its own."])
        self.assertEqual(self.close("w2", sure=waits["sure"])[0], 200)
        answer = self.close("w1")[1]
        self.assertEqual(answer["asks"], ["1 question is open on it, and it closes with it."])
        self.assertEqual(self.close("w1", sure=answer["sure"]), (200, {"card": "w1", "stay": []}))
        self.assertEqual(self.press("later", to=["dan"], draft={"v": "Two", "to": "dan"}, inTeam=self.key), (409, {"error": "this ask holds no note to send any more"}))
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"archived": True}}]})
        self.assertIn("pending", self.ok(self.alice, "POST", "/api/team/leave", {}))
        card = self.alice.card("w1")
        self.assertEqual((self.item("ask")["status"], self.item("later")["status"]), ("open", "closed"))
        self.assertEqual((card["state"], card["archived"], card.get("doneBy"), card.get("doneAt")), ("you", False, None, None))
        self.assertEqual((self.item("followed")["status"], self.alice.card("w2")["state"]), ("open", "you"))

    def test_a_closed_card_waits_on_nobody_of_the_team_before(self):
        self.write(self.dan, "w3", no=3, title="Dan's gate", state="running")
        self.ok(self.dan, "POST", "/api/team/share", {"answer": "all"})
        self.assertTrue(wait_until(lambda: self.alice.call("GET", "/api/team/card?member=dan&id=w3")[0] == 200, 25))
        for card_id, no in (("w5", 5), ("w6", 6)):
            self.write(self.alice, card_id, no=no, title="Waits on Dan", state="idle")
            self.ok(self.alice, "POST", "/api/team/blockedby", {"card": card_id, "member": "dan", "on": "w3"})
        self.assertEqual(self.close("w5"), (200, {"card": "w5", "stay": []}))
        _, change = self.next_team()
        change()
        self.assertEqual((self.alice.card("w5")["state"], self.alice.card("w5").get("blockedBy"), "reply-left-w5" in self.alice.docs("items")), ("done", None, False))
        # The other says whom it waited on, and closes with that.
        self.assertEqual((self.alice.card("w6")["state"], self.item("reply-left-w6")["status"]), ("you", "open"))
        self.assertEqual(self.close("w6", sure=self.close("w6")[1]["sure"])[0], 200)
        self.assertEqual((self.alice.card("w6")["state"], self.item("reply-left-w6")["status"]), ("done", "closed"))

    def test_cards_of_a_team_left_end_in_their_own_way(self):
        self.write(self.dan, "w3", no=3, title="Dan's gate", state="running")
        self.ok(self.dan, "POST", "/api/team/share", {"answer": "all"})
        self.assertTrue(wait_until(lambda: self.alice.call("GET", "/api/team/card?member=dan&id=w3")[0] == 200, 25))
        track = self.ok(self.alice, "POST", "/api/team/track", {"member": "dan", "card": "w3", "filter": {"kind": "any"}})["card"]
        note = "note-" + self.ok(self.dan, "POST", "/api/team/send", {"to": ["alice"], "text": "Please look"})["note"]
        self.assertTrue(wait_until(lambda: note in self.alice.docs("streams"), 15))
        self.ok(self.alice, "POST", "/api/team/take", {"card": note})
        self.write(self.dan, "w3", no=3, title="Dan's gate", state="blocked", blocked="A change nobody read")
        self.assertTrue(wait_until(lambda: self.item(track)["status"] == "open" if track in self.alice.docs("items") else False, 25))
        _, change = self.next_team()
        change()
        self.assertEqual(self.close(note)[0], 409)
        self.assertIn("is a teammate's note: its own Done asks what to tell them", self.close(note)[1]["error"])
        self.assertIn("it ends with Stop tracking or Got it", self.close(track)[1]["error"])
        for card_id in (note, track):
            self.ok(self.alice, "POST", "/api/team/done", {"card": card_id})
        self.assertEqual([self.alice.card(card_id)["state"] for card_id in (note, track)], ["done", "done"])


class RecordTest(unittest.TestCase):
    """Which note of an ask a record of `sentNotes` belongs to. The page has the same rule (PageTest)."""

    # (the notes' words, the records' (place, words), which notes went out)
    CASES = [(["a", "a"], [(0, "a")], [True, False]), (["a", "a"], [(1, "a")], [False, True]), (["a", "a"], [(None, "a")], [True, False]), (["a", "a"], [(1, "a"), (0, "a")], [True, True]),
             (["new", "a"], [(0, "a")], [False, True]), (["new", "a", "a"], [(0, "a")], [False, True, False]), (["b"], [(0, "a")], [False]), (["a", "a"], [(1, "a"), (None, "a")], [True, True])]

    @staticmethod
    def ask(words, records):
        return {"blocks": [{"t": "p", "v": "Draft"}] + [{"t": "note", "v": text} for text in words],
                "sentNotes": [{"noteId": str(at), "draft": dict({"v": text, "to": None}, **({} if place is None else {"n": place}))} for at, (place, text) in enumerate(records)]}

    def test_a_record_belongs_to_one_note(self):
        for words, records, found in self.CASES:
            self.assertEqual([bool(draft["sent"]) for draft in board_notes.drafts_of(self.ask(words, records))], found, (words, records))


class LinkTest(unittest.TestCase):
    """Alice's link with a real store and no hub: what the hub answers is made up here."""

    setUp, card, event, tracking, note_about = (getattr(test_team.NoteLinkTest, name) for name in ("setUp", "card", "event", "tracking", "note_about"))

    def outbox(self):
        path = self.board_dir / "outbox.json"
        return json.loads(path.read_text()) if path.exists() else []

    def hub(self, **answers):
        """The hub's answer by the last part of the address: (status, body), or an error. Else 200."""
        def ask(hub, token, method, path, body=None, timeout=10):
            answer = answers.get(path.rsplit("/", 1)[1], (200, {}))
            if isinstance(answer, Exception):
                raise answer
            return answer
        patched = mock.patch.object(board_team, "hub_request", ask)
        patched.start()
        self.addCleanup(patched.stop)

    def sent_from_an_ask(self, send=True, **more):
        """The note of an ask, sent to Bob and Cara. Gives its id."""
        self.link.cache["members"] = [{"id": member, "name": member.title()} for member in ("alice", "bob", "cara")]
        self.link.names = {"bob": "Bob", "cara": "Cara"}
        self.store.write([{"op": "set", "collection": "items", "doc_id": "ask", "data": {"stream": "w12", "kind": "action", "askedBy": "claude", "title": "Tell them", "status": "open", "to": ["bob", "cara"], "blocks": [{"t": "note", "v": "Out"}], **more}}])
        return send and self.link.send_item({"item": "ask", "how": "board", "to": ["bob", "cara"], "waits": True, "inTeam": self.link.team_key()})["sent"]["noteId"]

    def lines(self, card_id):
        return [(doc["data"]["who"], doc["data"]["text"]) for doc in self.store.docs["talk"].values() if doc["data"]["stream"] == card_id]

    def test_a_note_whose_answer_was_lost_is_not_offered_again(self):
        for name, lost in (("no answer", TimeoutError("timed out")), ("a server error", (502, {"error": "bad gateway"}))):
            with self.subTest(name):
                self.setUp()
                note = self.sent_from_an_ask()
                self.hub(send=lost)
                self.link.leave()
                words = "It may not have arrived: Bob, Cara did not confirm it."
                ask, wait = self.store.get("items", "ask")["data"], self.store.get("items", "reply-" + note)["data"]
                self.assertEqual((ask["status"], ask["sent"]["unsure"], ask["sentNotes"][0]["unsure"]), ("closed", True, True))
                self.assertEqual(wait["status"], "closed")
                self.assertIn(("board", "Your note: it" + words[2:]), self.lines("w12"))

    def test_a_note_the_hub_never_heard_of_is_offered_again(self):
        self.sent_from_an_ask()
        self.hub(send=board_team.NotReached(61, "Connection refused"))
        self.link.leave()
        self.assertEqual((self.store.get("items", "ask")["data"]["status"], self.store.get("items", "ask")["data"]["sentNotes"]), ("open", []))
        self.assertIn(("board", "Not delivered: the hub did not take it before you left the team"), self.lines("w12"))

    def request(self, reused=False, **fails):
        """What a call to the hub raises when these steps of its connection fail, `reused`: over the kept connection first."""
        steps = {"connect": None, "request": None, "getresponse": None, "close": None}
        patches = [mock.patch.object(http.client.HTTPConnection, name, side_effect=fails.get(name)) for name in steps]
        for patched in patches:
            patched.start()
            self.addCleanup(patched.stop)
        kept = board_team.KeptConnection()
        if reused:
            here, there = socket.socketpair()
            self.addCleanup(here.close)
            self.addCleanup(there.close)
            kept.idle = ("http://127.0.0.1:9", http.client.HTTPConnection("127.0.0.1", 9))
            kept.idle[1].sock = here
            if reused == "closed":
                there.close()
        with mock.patch.object(board_team, "KEPT", kept), self.assertRaises(OSError) as raised:
            board_team.hub_request("http://127.0.0.1:9", "t", "POST", "/api/send", {})
        for patched in patches:
            patched.stop()
        return raised.exception

    def test_only_a_request_that_may_have_gone_counts_as_tried(self):
        away = (TimeoutError("timed out"), OSError(65, "No route to host"), ConnectionRefusedError(61, "Connection refused"), socket.gaierror(8, "not known"))
        for error in away:  # the VPN is off: nothing went out
            raised = self.request(connect=error)
            self.assertIsInstance(raised, board_team.NotReached, error)
            self.assertEqual(str(raised), str(error))
        self.assertNotIsInstance(self.request(getresponse=TimeoutError("timed out")), board_team.NotReached)
        # It went over the kept connection, which broke then, and there is no new one. One the hub closed before is not used.
        broke = {"getresponse": ConnectionResetError(54, "reset"), "connect": ConnectionRefusedError(61, "refused")}
        self.assertNotIsInstance(self.request(reused="open", **broke), board_team.NotReached)
        self.assertIsInstance(self.request(reused="closed", **broke), board_team.NotReached)

    def test_a_card_closed_with_its_choice_open_comes_back_too(self):
        """An ask with options stays open after the send, so it was the card that closed it."""
        for name, options, archived in (("with options", ["Ship", "Wait"], False), ("archived since", ["Ship", "Wait"], True), ("without", [], False)):
            with self.subTest(name):
                self.setUp()
                self.sent_from_an_ask(options=options)
                board_close.close(self.store, {"card": "w12", "sure": board_close.close(self.store, {"card": "w12"}).get("sure")})
                self.assertEqual((self.card("w12")["state"], self.store.get("items", "ask")["data"]["status"]), ("done", "closed"))
                self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"archived": archived}}])
                self.hub(send=board_team.NotReached(61, "Connection refused"))
                self.link.leave()
                ask, card = self.store.get("items", "ask")["data"], self.card("w12")
                self.assertEqual((ask["status"], ask.get("answer"), ask.get("choice"), ask["sentNotes"]), ("open", None, None, []))
                self.assertEqual((card["state"], card["archived"], card.get("doneBy")), ("you", False, None))

    def test_an_answer_not_read_yet_is_kept_when_the_card_comes_back(self):
        at = "2026-12-20T14:10:00Z"
        for name, answer in (("a choice", {"choice": "Ship", "repliedAt": at}), ("words", {"reply": "On Monday", "repliedAt": at})):
            with self.subTest(name):
                self.setUp()
                self.sent_from_an_ask(kind="decision", options=["Ship", "Wait"])
                self.store.write([{"op": "update", "collection": "items", "doc_id": "ask", "data": dict(answer, status="answered")}])
                board_close.close(self.store, {"card": "w12", "sure": board_close.close(self.store, {"card": "w12"}).get("sure")})
                self.assertEqual(self.store.get("items", "ask")["data"]["status"], "closed")
                self.hub(send=board_team.NotReached(61, "Connection refused"))
                self.link.leave()
                ask = self.store.get("items", "ask")["data"]
                self.assertEqual((ask["status"], {key: ask.get(key) for key in answer}, ask["answer"], ask["seenAt"], ask["sentNotes"]), ("answered", answer, None, None, []))

    def test_a_card_comes_back_although_its_ask_was_answered(self):
        self.sent_from_an_ask(kind="decision", options=["Ship", "Wait"])
        self.store.write([{"op": "update", "collection": "items", "doc_id": "ask", "data": {"status": "closed", "choice": "Ship"}},
                          {"op": "update", "collection": "streams", "doc_id": "w12", "data": {"state": "done"}}])
        self.hub(send=board_team.NotReached(61, "Connection refused"))
        self.link.leave()
        ask = self.store.get("items", "ask")["data"]
        self.assertEqual((ask["status"], ask["choice"], ask["sentNotes"], self.card("w12")["state"]), ("closed", "Ship", [], "you"))

    def test_a_card_that_was_only_archived_comes_back(self):
        self.sent_from_an_ask()
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w12", "data": {"state": "idle", "archived": True}}])
        self.hub(send=board_team.NotReached(61, "Connection refused"))
        self.link.leave()
        self.assertEqual((self.card("w12")["state"], self.card("w12")["archived"], self.store.get("items", "ask")["data"]["status"]), ("you", False, "open"))

    def test_a_note_can_go_another_way_while_the_board_leaves_or_was_removed(self):
        for name, state in (("leaving", {"leaving": True}), ("removed", {"removed": True})):
            with self.subTest(name):
                self.setUp()
                self.sent_from_an_ask(send=False)
                self.link.update_state(**state)
                press = lambda how: self.link.send_item({"item": "ask", "how": how, "to": ["bob"], "inTeam": self.link.team_key()})
                with self.assertRaises(board_team.Refused):
                    press("board")
                self.assertEqual((press("self")["sent"]["by"], self.store.get("items", "ask")["data"]["status"]), ("self", "closed"))

    def test_an_answer_and_a_note_to_all_that_may_have_arrived(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "note-n5", "data": {"no": 5, "title": "From Bob", "state": "idle", "team": {"noteId": "n5", "role": "recipient", "from": {"id": "bob", "name": "Bob"}}}}])
        self.link.queue("/api/reply", {"noteId": "n5", "text": "Yes"})
        self.link.queue("/api/send", {"to": "all", "text": "Out", "fyi": True}, card="w12")
        (self.board_dir / "outbox.json").write_text(json.dumps([dict(entry, tried=True) for entry in self.outbox()]))
        self.hub(reply=TimeoutError("timed out"))
        self.link.leave()
        self.assertIn(("board", "Your answer: it may not have arrived: Bob did not confirm it."), self.lines("note-n5"))
        self.assertIn(("board", "Your note: it may not have arrived: nobody confirmed it."), self.lines("w12"))

    def test_a_note_of_the_next_team_does_not_land_on_an_old_card(self):
        self.tracking("n1", "w12", {"bob": {}})
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "track-n1", "data": {"team": {"teamLeft": True}}}])
        self.note_about("n9")
        self.assertEqual((self.card("note-n9")["state"], self.card("track-n1")["state"]), ("incoming", "blocked"))

    def test_nothing_is_taken_while_the_team_is_left(self):
        self.hub()
        said = []

        def followers(team_name):
            with self.assertRaises(board_team.Refused) as refused:
                self.link.send({"to": ["bob"], "text": "Too late"})
            said.append(str(refused.exception))
        with mock.patch.object(self.link, "end_followers", followers):
            self.link.leave()
        self.assertEqual(said, ["this board is leaving the team: it waits for the hub to confirm"])
        self.assertEqual([card_id for card_id in self.store.docs["streams"] if card_id.startswith("track-")], [])

    def test_a_note_that_was_begun_before_the_leave_is_refused_too(self):
        """The leave happens after the first look at the link, and before the note is in the outbox."""
        self.hub()
        with mock.patch.object(self.link, "area_to_tell", lambda card_id: self.link.leave() and ""), self.assertRaises(board_team.Refused):
            self.link.send({"to": ["bob"], "text": "Too late"})
        self.assertEqual((self.outbox(), [card_id for card_id in self.store.docs["streams"] if card_id.startswith("track-")]), ([], []))

    def test_an_answer_that_is_refused_leaves_no_word_on_the_card(self):
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "note-n5", "data": {"no": 5, "title": "From Bob", "state": "idle", "team": {"noteId": "n5", "role": "recipient", "from": {"id": "bob", "name": "Bob"}}}}])
        with mock.patch.object(self.link, "queue", side_effect=board_team.Refused(409, "leaving")):
            for press in (self.link.reply, self.link.done):
                with self.assertRaises(board_team.Refused):
                    press({"card": "note-n5", "text": "Yes"})
        self.assertEqual((self.lines("note-n5"), self.card("note-n5")["state"]), ([], "idle"))


class PhoneCopyTest(unittest.TestCase):
    def test_the_boards_token_for_the_team_is_not_copied(self):
        """A token of one team of several is `<secret>.<team id>`. No pattern finds the bare one, so the copy has to know it."""
        secret = "abcdefgh" * 4
        folder = Path(tempfile.mkdtemp(prefix="board-phone-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for path, content in (("server.json", {"port": 1, "token": "x" * 20}), ("team.json", {"hub": "http://hub:8790", "token": secret + ".platform"}),
                              ("data/streams/w1.json", {"id": "w1", "version": 1, "data": {"no": 1, "title": "Card", "state": "you", "news": "It is " + secret + ".platform\nLast line.", "next": "Or " + secret}})):
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(json.dumps(content))
        ops, _, _ = mirror.plan(folder / "data", {}, test_phone_helper.PUSH)
        [copied] = [op["data"] for op in ops if op["path"].startswith("cards/")]
        self.assertEqual((copied["news"], copied["next"]), (mirror.LEFT_OUT + "\nLast line.", mirror.LEFT_OUT))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    probe, team, board, held = test_team3_page.PageChromeTest.probe, test_team3_page.PageChromeTest.team, test_page_0430.PageTest.board, test_notes_send.PageTest.held
    LOOK = test_notes_send.PageTest.LOOK + """
const joins = (key, change) => { change(); window.board.team.info = async () => Object.assign({}, team, { link: Object.assign({}, team.link, { key, joinedAt: "2026-12-2" + key.length + "T10:00:00Z" }) }); return loadTeam(); };
const says = (id, words) => ask(id).textContent.includes(words), CHANGED = "Claude changed this note, look at it again";
"""

    def fixture(self, *items):
        fixture = self.board([card("w1", 1, "you")], items)
        fixture["team"]["link"]["key"] = "team-a"
        return fixture

    def test_ticks_go_and_words_stay_when_the_team_changes(self):
        named, open_to = self.held("named", to="alice", toTeam="team-a"), self.held("nobody", n=2)
        result = self.probe(self.fixture(named, open_to), self.LOOK + """
const result = {};
sendTo("draft-named", "Alice", "Cara"); type(byId("note-named"), "My own words"); sendTo("draft-nobody", "Alice"); result.before = [box("named")[0], box("nobody")[0]];
keepDrafts(); for (const id of ["named", "nobody"]) delete drafts[id]; readDrafts(); render(); result.reload = [box("named")[0], box("nobody")[0]];
await joins("team-bb", () => Object.assign(state.items.find(i => i.id === "named"), { to: null, toTeam: null, blocks: [{ t: "p", v: "This note was for Alice of Core, a team you have left." }, { t: "note", v: state.items[0].blocks[1].v }] }));
result.after = [box("named"), box("nobody")]; result.words = byId("note-named").value; result.changed = [says("named", CHANGED), says("nobody", CHANGED)];
sendTo("draft-named", "Cara"); byId("noteboard-named").click(); await wait(50);
finish(Object.assign(result, { sends }));""")
        self.assertEqual((result["before"], result["reload"]), ([["Alice", "Cara"], ["Alice"]], [["Alice", "Cara"], ["Alice"]]))
        self.assertEqual((result["after"], result["words"], result["changed"]), ([[[], True, False], [[], True, False]], "My own words", [False, False]))
        [sent] = result["sends"]
        self.assertEqual((sent["to"], sent["text"], sent["inTeam"]), (["cara"], "My own words", "team-bb"))

    def test_ticks_kept_by_a_page_that_was_closed_during_the_change_go(self):
        result = self.probe(self.fixture(self.held("nobody")), self.LOOK + """
sendTo("draft-nobody", "Alice"); const before = box("nobody")[0]; keepDrafts(); delete drafts.nobody;
await joins("team-bb", () => {}); readDrafts(); render(); finish({ before, after: box("nobody") });""")
        self.assertEqual((result["before"], result["after"]), (["Alice"], [[], True, False]))

    def test_ticks_of_a_page_from_before_go_and_words_stay(self):
        """Kept by a page of 0.47.0, which kept no team with them, in the reload after the update. The board never changed its team."""
        result = self.probe(self.fixture(self.held("q"), self.held("mine", n=2, to="alice", toTeam="team-a")), self.LOOK + """
sendTo("draft-q", "Cara"); type(byId("note-q"), "My own words"); type(byId("note-mine"), "Mine too"); sendingTo.w1 = { to: ["cara"], text: "For Cara", waits: true };
keepDrafts(); const kept = JSON.parse(sessionStorage.getItem(KEPT_DRAFTS)); for (const id of ["q", "mine"]) { delete kept.typed[id].inTeam; delete drafts[id]; } delete sendingTo.w1;
sessionStorage.setItem(KEPT_DRAFTS, JSON.stringify(kept)); readDrafts(); await loadTeam();
const look = (id) => [box(id), byId("note-" + id).value, says(id, CHANGED)], result = { q: look("q"), mine: look("mine"), form: [byId("ask-w1").value, byId("send-w1").disabled, calls.length && drafts["ask:w1"].inTeam === undefined] };
sendTo("draft-q", "Cara"); keepDrafts(); delete drafts.q; readDrafts(); render(); result.again = box("q")[0]; finish(result);""")
        self.assertEqual((result["q"], result["mine"]), ([[[], True, False], "My own words", False], [[["Alice"], False, False], "Mine too", False]))
        self.assertEqual((result["form"], result["again"]), (["For Cara", True, True], ["Cara"]))

    def test_the_page_tells_two_notes_with_the_same_words_apart(self):
        asks = [dict(RecordTest.ask(words, records), id="c" + str(n)) for n, (words, records, _) in enumerate(RecordTest.CASES)]
        same = self.held("same", options=["A", "B"], blocks=[{"t": "note", "v": "At 5"}, {"t": "note", "v": "At 5"}])
        result = self.probe(self.fixture(same), self.LOOK + "const cases = " + json.dumps(asks) + """;
const result = { cases: cases.map(i => notesOf(i).map(note => !!note.sent)) }; sendTo("draft-same/1", "Cara"); byId("noteboard-same/1").click(); await wait(50); finish(Object.assign(result, { sends }));""")
        self.assertEqual(result["cases"], [found for _, _, found in RecordTest.CASES])
        self.assertEqual((result["sends"][0]["draft"], result["sends"][0]["to"]), ({"n": 1, "v": "At 5", "to": None}, ["cara"]))

    def test_a_note_that_may_not_have_arrived_says_so(self):
        sent = {"at": "2026-12-24T14:05:00Z", "to": "Alice", "by": "board", "waits": True, "unsure": True, "draft": {"n": 0, "v": NOTE, "to": "alice"}}
        result = self.probe(self.fixture(self.held("q", to="alice", options=["A", "B"], sent=sent, sentNotes=[sent])), self.LOOK + """
finish({ box: box("q"), line: ask("q").querySelector(".wait").textContent, all: sentWords(Object.assign({}, state.items[0].sent, { to: "everyone" })) });""")
        self.assertEqual((result["box"], result["line"]), (None, "Sent to Alice at 14:05, and you wait for an answer. It may not have arrived: Alice did not confirm it."))
        self.assertTrue(result["all"].endswith("It may not have arrived: nobody confirmed it"))

    def test_the_words_of_a_note_about_a_teammates_card_stay(self):
        result = self.probe(self.fixture(self.held("q")), self.LOOK + """
const about = (id, text) => { sendingTo["about:alice:" + id] = { to: ["alice"], text, waits: true, inTeam: teamKey, name: "Alice", about: { member: "alice", card: id } }; };
await loadTeam(); about("a12", "Your release looks late"); about("a13", " "); await joins("team-bb", () => {});
openTeamPage(); await wait(50); const left = () => [...document.querySelectorAll(".leftnote")].map(b => b.textContent), result = { keys: Object.keys(sendingTo).filter(k => k.startsWith("about:")), left: left() };
keepDrafts(); for (const id of Object.keys(sendingTo)) delete sendingTo[id]; readDrafts(); await loadTeam(); result.reload = left().length;
button(document.querySelector(".leftnote"), "Discard").click(); result.after = left().length; keepDrafts(); readDrafts(); render(); result.gone = left().length; finish(result);""")
        self.assertEqual((result["keys"], result["reload"], result["after"], result["gone"]), ([], 1, 0, 0))
        [box] = result["left"]
        self.assertIn("A note to Alice you began in a team you have left", box)
        self.assertIn("Your release looks late", box)

    def test_what_of_a_team_holds_the_pages_own_reload(self):
        """The page reloads by itself after an update (test_reload_0480), but not over what the person would lose."""
        result = self.probe(self.fixture(self.held("nobody"), {"id": "ask", "stream": "w1", "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "order": 3, "n": 3}), self.LOOK + """
await loadTeam(); await wait(1500); const out = {}, waits = () => { document.activeElement.blur(); typedBoxes.clear(); return reloadWaitsFor(); };
out.free = waits();
sendTo("draft-nobody", "Alice"); out.ticks = waits();
sendingTo["about:alice:a12"] = { to: ["alice"], text: "Your release looks late", waits: true, inTeam: teamKey, name: "Alice", about: { member: "alice", card: "a12" } }; const ticks = drafts.nobody; delete drafts.nobody; out.about = waits(); drafts.nobody = ticks;
// On the next team the ticks are gone, and the words of the note about Alice's card wait on the Team page, also over a reload.
await joins("team-bb", () => {}); await wait(1500); out.after = [waits(), Object.values(sendingTo).filter(f => f.left).length];
// The forms of the Team page, also when the person looks at the board meanwhile.
for (const [key, text] of [["openLink", "http://hub/join/x.open"], ["openTeam", "Platform"], ["openName", "Bob"], ["closeName", "Plat"], ["rename", "New name"]]) { const before = serverForm[key]; serverForm[key] = text; out[key] = waits(); serverForm[key] = before; }
serverForm.rename = teamName(team.link); out.sameName = waits(); serverForm.rename = null;
teamOn = true; window.scrollTo(0, 0); out.team = waits(); serverForm.made = { link: "x" }; out.made = waits(); serverForm.made = null; serverForm.closing = "platform"; out.closing = waits(); serverForm.closing = ""; teamOn = false;
// The question before a card is marked done.
window.board.closeCard = async (body) => body.sure ? { card: "w1", stay: [] } : { card: "w1", asks: ["1 question is open on it, and it closes with it."], sure: ["x"], pause: false };
await closeCard(state.streams[0]); await wait(1500); out.asks = [waits(), !!byId("closeleave-w1")]; byId("closeleave-w1").click(); out.left = waits();
finish(out);""")
        words = "words not sent"
        self.assertEqual((result["free"], result["ticks"], result["about"], result["after"]), ("", words, words, ["", 1]))
        self.assertEqual([result[key] for key in ("openLink", "openTeam", "openName", "closeName", "rename", "sameName")], [words] * 5 + [""])
        self.assertEqual([result[key] for key in ("team", "made", "closing")], ["", "the Team page", "the Team page"])
        self.assertEqual((bool(result["asks"][0]), result["asks"][1], result["left"]), (True, True, ""))

    def test_a_session_that_changed_the_text_too_is_named(self):
        result = self.probe(self.fixture(self.held("q", to="alice", toTeam="team-a")), self.LOOK + """
sendTo("draft-q", "Cara"); await joins("team-bb", () => Object.assign(state.items[0], { to: "cara", toTeam: "team-bb", blocks: [{ t: "note", v: "Other words" }] }));
finish({ box: box("q"), changed: says("q", CHANGED) });""")
        self.assertEqual((result["box"], result["changed"]), ([["Cara"], False, False], True))

    def test_a_draft_of_another_team_ticks_nobody_and_says_so(self):
        items = [self.held("list", to=["alice", "Mia"], toTeam="team-z"), self.held("all", n=2, to="all", toTeam=""), self.held("here", n=3, to="alice", toTeam="team-a"), self.held("old", n=4, to="alice")]
        result = self.probe(self.fixture(*items), self.LOOK + """
const result = { boxes: Object.fromEntries(state.items.map(i => [i.id, box(i.id)])) }, line = (id) => (ask(id).textContent.match(/This note was written for .*? here\\./) || [""])[0];
result.lines = state.items.map(i => line(i.id)); result.strange = says("list", "is not on the team");
sendTo("draft-list", "Alice"); result.ticked = box("list")[0]; byId("noteboard-list").click(); await wait(50); finish(Object.assign(result, { sends }));""")
        self.assertEqual(result["boxes"], {"list": [[], True, False], "all": [[], True, False], "here": [["Alice"], False, False], "old": [["Alice"], False, False]})
        self.assertEqual(result["lines"], ["This note was written for alice, Mia, but not in this team. Choose who gets it here.", "This note was written for everyone, but not in this team. Choose who gets it here.", "", ""])
        self.assertEqual((result["strange"], result["ticked"], result["sends"][0]["to"], result["sends"][0]["inTeam"]), (False, ["Alice"], ["alice"], "team-a"))


if __name__ == "__main__":
    unittest.main()
