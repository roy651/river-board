"""Tests of notes between teammates (river-board 0.43.0), two real boards on one hub: the note an ask holds, sent at the
person's press, the tracking card's title and lines, a reply to an FYI note, one reply for one press, the area a note comes
from, where a taken note lands, and what the sender hears when it is done.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_notes_0430.py
"""

import json
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import test_team
from test_hub import HUB, wait_until

import board_notes

LAB = {"id": "lab", "name": "Lab", "session": "beta"}


class NotesTest(unittest.TestCase):
    """A hub and the boards of Alice and Bob, with TeamTest's helpers."""

    joined, incoming, got_it = test_team.TeamTest.joined, test_team.TeamTest.incoming, test_team.TeamTest.got_it

    def setUp(self):
        test_team.TeamTest.setUp(self)
        # Each board reads the roster every second, since an ask's note goes only to someone on it.
        periods = mock.patch.dict("os.environ", {"RIVER_BOARD_TEAM_POLL_TEAM_SECONDS": "1", "RIVER_BOARD_TEAM_POLL_SECONDS": "1"})
        periods.start()
        self.addCleanup(periods.stop)

    def pair(self):
        self.alice, self.bob = self.joined("Alice"), self.joined("Bob")
        self.assertTrue(wait_until(lambda: len(self.alice.call("GET", "/api/team")[1]["members"] or []) == 2, 10))
        return self.alice, self.bob

    def write(self, member, *writes):
        status, answer = member.call("POST", "/api/write", {"writes": list(writes), "personSaidSo": True, "page": True})
        self.assertEqual(status, 200, answer)

    def put(self, member, card_id, **data):
        self.write(member, {"op": "set", "collection": "streams", "doc_id": card_id, "data": data})

    def note_ask(self, member, item_id="ask", **data):
        self.write(member, {"op": "set", "collection": "items", "doc_id": item_id, "data": dict({
            "stream": "w12", "kind": "action", "askedBy": "claude", "title": "Tell Bob of the release", "status": "open", "to": "bob",
            "blocks": [{"t": "p", "v": "Draft:"}, {"t": "note", "v": "The release is out."}]}, **data)})

    def in_team(self, member):
        """What the page says of the team it shows, with each press on a drafted note."""
        return member.call("GET", "/api/team")[1]["link"]["key"]

    def sent_events(self, member_id):
        path = self.hub.data / "events" / (member_id + ".jsonl")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def arrives(self, member, note):
        self.assertTrue(wait_until(lambda: "note-" + note in self.incoming(member), 20))
        return "note-" + note

    def talk(self, member, card_id, **match):
        return [d["data"] for d in member.docs("talk").values() if d["data"]["stream"] == card_id and all(d["data"].get(k) == v for k, v in match.items())]

    def refused(self, member, path, body, status):
        got, answer = member.call("POST", path, body)
        self.assertEqual(got, status, answer)
        return answer["error"]


class SendTest(NotesTest):
    def test_one_press_sends_the_edited_text_once_with_the_hub_down_at_first(self):
        alice, bob = self.pair()
        self.write(alice, {"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [LAB]}})
        self.put(alice, "w12", no=12, title="Release", state="you", area="Lab")
        self.put(alice, "w13", no=13, title="After it", state="running")
        self.note_ask(alice)
        self.assertEqual(alice.cli("block", "w13", "--by", "W12-A1").returncode, 0)
        # The item as a session writes it sends nothing, whatever it says.
        self.write(alice, {"op": "update", "collection": "items", "doc_id": "ask", "data": {"how": "board", "expects": "answer"}})
        port = self.hub.port
        self.hub.stop()
        self.assertTrue(wait_until(lambda: alice.team_state() == "retrying", 10))
        self.assertEqual(alice.call("GET", "/api/ping")[1]["team"]["outbox"], 0)

        answers = []
        press = lambda: answers.append(alice.call("POST", "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "to": "bob", "text": "The release is out, Bob.", "how": "board"}))
        presses = [threading.Thread(target=press) for _ in range(4)]
        [thread.start() for thread in presses], [thread.join() for thread in presses]
        press()  # and a retry later
        self.assertEqual([status for status, _ in answers], [200] * 5)
        self.assertEqual(len({answer["sent"]["noteId"] for _, answer in answers}), 1)
        item = alice.docs("items")["ask"]["data"]
        note, wait = item["sent"]["noteId"], lambda: alice.docs("items")["reply-" + item["sent"]["noteId"]]["data"]
        self.assertEqual((item["status"], item["sent"]["to"], item["sent"]["by"], alice.card("w12")["state"], alice.card("w13")["state"]), ("closed", "Bob", "board", "idle", "running"))
        self.assertEqual((wait()["status"], wait()["title"], wait()["stream"], wait()["note"]["title"], wait()["note"]["onItsWay"]), ("waiting", "Waits on Bob", "w12", "The release is out, Bob.", True))
        self.assertEqual(alice.call("GET", "/api/ping")[1]["team"]["outbox"], 1)

        self.hub.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.hub.root), "--port", str(port), "--host", "127.0.0.1"], stdout=subprocess.DEVNULL)
        self.assertTrue(wait_until(lambda: "note-" + note in self.incoming(bob), 70))
        self.assertTrue(wait_until(lambda: not wait()["note"]["onItsWay"], 10))
        self.assertEqual([(e["note"]["text"], e["note"]["area"]) for e in self.sent_events("bob") if e["type"] == "note"], [("The release is out, Bob.", "Lab")])
        self.assertEqual(bob.card("note-" + note)["team"]["area"], "Lab")
        self.assertEqual(bob.docs("items")["note-" + note]["data"]["blocks"][0]["v"], "The release is out, Bob.")  # no prefix in the text

    def test_what_cannot_be_sent_and_the_note_the_person_sends_another_way(self):
        alice, bob = self.pair()
        self.put(alice, "w12", no=12, title="Release", state="you")
        self.note_ask(alice, "stranger", to="dora")
        self.note_ask(alice, "me", to="alice")
        self.note_ask(alice, "plain", blocks=[{"t": "p", "v": "No note"}])
        self.note_ask(alice)
        send = lambda item, **body: ("/api/team/send-item", dict({"inTeam": self.in_team(alice), "item": item, "to": "bob", "how": "board"}, **body))
        self.assertIn("mia is not on the team", self.refused(alice, *send("stranger", to=["mia"]), 409))
        self.assertIn("not on the team", self.refused(alice, *send("me", to=["alice"]), 409))
        self.assertIn("tick who gets the note", self.refused(alice, *send("stranger", to=[]), 400))
        self.assertIn("holds no note", self.refused(alice, *send("plain"), 409))
        self.refused(alice, *send("none"), 404)
        self.refused(alice, *send("ask", how="mail"), 400)
        self.refused(alice, *send("ask", text="  "), 400)
        self.assertEqual(alice.docs("items")["ask"]["data"]["status"], "open")  # nothing sent, so nothing closed
        status, answer = alice.call("POST", "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "to": "bob", "how": "self", "text": "In my words"})
        self.assertEqual((status, answer["sent"]["by"], answer["sent"]["noteId"]), (200, "self", None))
        self.assertEqual([line["text"] for line in self.talk(alice, "w12", kind="note")], ["I send this to Bob myself:\nIn my words"])
        self.assertEqual((alice.docs("items")["ask"]["data"]["status"], alice.card("w12")["state"]), ("closed", "you"))  # the other asks are still open
        time.sleep(1)
        self.assertEqual(self.sent_events("bob"), [])

    def test_an_ask_opened_again_sends_its_new_note_and_not_one_for_somebody_else(self):
        alice, bob = self.pair()
        self.put(alice, "w12", no=12, title="Release", state="you")
        self.note_ask(alice)
        press = lambda text, to="bob": alice.call("POST", "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "to": to, "text": text, "how": "board"})
        self.assertEqual(press("First")[0], 200)
        self.assertIs(press("First")[1]["again"], True)
        # A session opens the ask again with another note.
        self.write(alice, {"op": "update", "collection": "items", "doc_id": "ask", "data": {"status": "open", "blocks": [{"t": "note", "v": "Second"}]}})
        self.assertIn("cara is not on the team", self.refused(alice, "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "to": "cara", "text": "Second", "how": "board"}, 409))
        self.assertNotIn("again", press("Second")[1])
        self.assertTrue(wait_until(lambda: len([e for e in self.sent_events("bob") if e["type"] == "note"]) == 2, 10))
        self.assertEqual([e["note"]["text"] for e in self.sent_events("bob")], ["First", "Re: First\n\nSecond"])  # it goes on in the conversation that the first began
        self.assertEqual(alice.docs("items")["ask"]["data"]["status"], "closed")

    def test_a_note_that_cannot_be_kept_for_sending_is_not_called_sent(self):
        alice, _ = self.pair()
        self.put(alice, "w12", no=12, title="Release", state="you")
        self.note_ask(alice)
        box = alice.board_dir / "outbox.json"
        box.unlink(missing_ok=True)
        box.mkdir()  # no file can take its place
        said = self.refused(alice, "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "to": "bob", "text": "First", "how": "board"}, 500)
        self.assertIn("a file of the board could not be written or read: ", said)
        box.rmdir()
        self.assertEqual((alice.docs("items")["ask"]["data"]["status"], set(alice.docs("streams")), set(alice.docs("items"))), ("open", {"w12"}, {"ask"}))

    def test_a_note_the_hub_has_already_counts_as_sent(self):
        alice, bob = self.pair()
        self.put(alice, "w12", no=12, title="Release", state="you")
        press = {"to": ["bob"], "text": "Out", "clientId": "press-0123456789"}
        self.assertEqual(alice.call("POST", "/api/team/send", press)[0], 200)
        arrived = lambda: (alice.docs("items").get("reply-press-0123456789") or {"data": {"note": {"onItsWay": True}}})["data"]["note"].get("onItsWay") is None
        self.assertTrue(wait_until(arrived, 10))
        # The hub forgot the press (it keeps them for days), and the board sends it once more.
        self.hub.stop()
        for path in (self.hub.data / "clients").glob("*.json"):
            path.unlink()
        self.write(alice, *({"op": "delete", "collection": collection, "doc_id": doc_id} for collection, doc_id in (("streams", "ask-press-0123456789"), ("items", "reply-press-0123456789"), ("talk", "sent-press-0123456789"))))
        self.assertEqual(alice.call("POST", "/api/team/send", press)[0], 200)
        self.hub.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.hub.root), "--port", str(self.hub.port), "--host", "127.0.0.1"], stdout=subprocess.DEVNULL)
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/ping")[1]["team"]["outbox"] == 0, 70))
        self.assertTrue(arrived())
        self.assertEqual(len([e for e in self.sent_events("bob") if e["type"] == "note"]), 1)

    def test_nothing_of_a_private_card_goes_along(self):
        alice, bob = self.pair()
        self.write(alice, {"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [dict(LAB, name="Layoffs")]}})
        self.put(alice, "w12", no=12, title="Salary talks", state="you", area="Layoffs", private=True)
        self.put(alice, "w13", no=13, title="Roadmap", state="running", private=False)
        self.note_ask(alice, "q", kind="decision", title="Let Dana go?", options=["Yes", "No"], to=None)
        self.assertEqual(alice.cli("team", "share", "--all").returncode, 0)
        self.assertEqual(alice.cli("block", "w13", "--by", "W12-D1").returncode, 0)
        held = lambda: (self.hub.data / "cards" / "alice" / "w13.json")
        self.assertTrue(wait_until(lambda: held().exists() and json.loads(held().read_text())["card"]["state"] == "blocked", 15))
        shared = json.loads(held().read_text())["card"]
        self.assertEqual((shared["blocked"], "blockedBy" in shared, "Dana" in json.dumps(shared)), ("Waiting on W12-D1", False, False))
        self.write(alice, {"op": "update", "collection": "items", "doc_id": "q", "data": {"status": "closed", "choice": "Yes"}})
        self.assertTrue(wait_until(lambda: json.loads(held().read_text())["card"]["state"] == "running", 15))
        self.assertNotIn("Dana", held().read_text())
        self.note_ask(alice)
        alice.call("POST", "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "to": "bob", "text": "A note", "how": "board"})
        self.assertTrue(wait_until(lambda: self.sent_events("bob") and self.sent_events("bob")[-1]["type"] == "note", 10))
        self.assertNotIn("Layoffs", json.dumps(self.sent_events("bob")))

    def test_the_tracking_cards_title_and_what_ends_it(self):
        alice, bob = self.pair()
        send = lambda *more: json.loads(alice.cli("team", "send", "--to", "bob", "--text", "The build is green. Fine to merge?", *more).stdout)
        answer = send("--title", "Merge the build?", "--expects", "answer")
        self.assertEqual(alice.card(answer["tracking"])["title"], "Merge the build?")  # the card of today, and from here on one of before 0.55.0
        answer = test_team.older(alice, answer, "answer")
        card = self.arrives(bob, answer["note"])
        self.assertTrue(wait_until(lambda: alice.card(answer["tracking"])["blocked"] == "Sent, not opened yet", 10))
        bob.call("POST", "/api/team/take", {"card": card})
        self.assertTrue(wait_until(lambda: alice.card(answer["tracking"])["blocked"] == "Made a card by Bob, no answer yet", 10))
        bob.call("POST", "/api/team/reply", {"card": card, "text": "Go"})
        self.assertTrue(wait_until(lambda: alice.card(answer["tracking"])["state"] == "you", 10))
        self.got_it(alice, answer["tracking"])
        track = alice.card(answer["tracking"])
        self.assertEqual(track["state"], "done")  # an answer is all it waited for
        self.assertRegex(track["summary"], r"^Bob answered at \d\d:\d\d UTC\.$")

        read = test_team.older(alice, send("--expects", "read"), "read", True, [{"id": "bob", "name": "Bob"}])
        card = self.arrives(bob, read["note"])
        self.assertTrue(bob.card(card)["team"]["fyi"])
        self.got_it(bob, card)
        self.assertTrue(wait_until(lambda: alice.card(read["tracking"])["state"] == "done", 10))
        self.assertRegex(alice.card(read["tracking"])["summary"], r"^Bob read it at \d\d:\d\d UTC\.$")
        self.assertEqual(alice.cli("team", "send", "--to", "bob", "--text", "x", "--expects", "soon").returncode, 2)


class AnswerTest(NotesTest):
    def test_a_reply_to_an_fyi_note_is_a_note_that_names_it(self):
        alice, bob = self.pair()
        note = json.loads(alice.cli("team", "send", "--to", "bob", "--text", "The lab moves on Friday.\nBring boxes.", "--fyi").stdout)["note"]
        card = self.arrives(bob, note)
        for _ in range(3):
            answer = bob.call("POST", "/api/team/reply", {"card": card, "text": "I have ten boxes", "clientId": "press-0001"})
            self.assertEqual(answer[0], 200)
        self.assertIs(answer[1]["again"], True)  # so that the page can say it
        self.assertTrue(wait_until(lambda: len(self.incoming(alice)) == 1, 10))
        (card_id, back), = self.incoming(alice).items()
        self.assertEqual((back["title"], back["team"]["fyi"]), ("From Bob: I have ten boxes", True))
        self.assertEqual(alice.docs("items")[card_id]["data"]["blocks"][0]["v"], "I have ten boxes")
        self.assertEqual([c for c in bob.docs("streams") if c.startswith("track-")], [])  # no tracking card
        self.assertEqual((bob.card(card)["state"], [line["text"] for line in self.talk(bob, card, who="you")]), ("incoming", ["I have ten boxes"]))
        time.sleep(1)
        self.assertEqual(len([e for e in self.sent_events("alice") if e["type"] == "note"]), 1)

    def test_a_reply_the_hub_refuses_shows_on_the_note(self):
        alice, bob = self.pair()
        note = json.loads(alice.cli("team", "send", "--to", "bob", "--text", "FYI", "--fyi").stdout)["note"]
        card = self.arrives(bob, note)
        self.assertEqual(self.hub.command("remove", "alice").returncode, 0)
        bob.call("POST", "/api/team/reply", {"card": card, "text": "Too late"})
        self.assertTrue(wait_until(lambda: any(line["text"].startswith("Not delivered: ") for line in self.talk(bob, card)), 10))

    def test_one_press_is_one_reply_and_the_same_words_again_write_nothing(self):
        alice, bob = self.pair()
        sent = test_team.older(alice, json.loads(alice.cli("team", "send", "--to", "bob", "--text", "Is the baseline good?").stdout))
        card = self.arrives(bob, sent["note"])
        for _ in range(3):
            bob.call("POST", "/api/team/reply", {"card": card, "text": "It is", "clientId": "press-0002"})
        self.assertTrue(wait_until(lambda: self.talk(alice, sent["tracking"], text="It is"), 10))
        # A board of 0.42.0 sends each press under an id of its own: 12-22, 16:44:59, 16:45:35 and 16:45:36.
        self.write(alice, {"op": "update", "collection": "items", "doc_id": sent["tracking"], "data": {"pushedAt": "2026-12-22T16:45:10Z"}})
        for _ in range(2):
            bob.call("POST", "/api/team/reply", {"card": card, "text": "It is"})
        bob.call("POST", "/api/team/reply", {"card": card, "text": "Really"})
        self.assertTrue(wait_until(lambda: self.talk(alice, sent["tracking"], text="Really"), 10))
        self.assertEqual([len(self.talk(alice, sent["tracking"], text=text)) for text in ("It is", "Really")], [1, 1])
        self.assertEqual(len([e for e in self.sent_events("alice") if e["type"] == "reply"]), 4)
        self.assertEqual(len(self.talk(bob, card, kind="reply")), 4)
        # The line says how often it came, and the same words a minute later are a reply of their own.
        line = next(doc for doc in alice.docs("talk").values() if doc["data"]["stream"] == sent["tracking"] and doc["data"]["text"] == "It is")
        self.assertEqual(line["data"]["times"], 3)
        self.write(alice, {"op": "update", "collection": "talk", "doc_id": line["id"], "data": {"at": "2026-12-22T10:00:00Z"}})
        bob.call("POST", "/api/team/reply", {"card": card, "text": "It is"})
        self.assertTrue(wait_until(lambda: len(self.talk(alice, sent["tracking"], text="It is")) == 2, 10))

    def test_the_same_words_again_do_not_wake_the_session(self):
        alice, bob = self.pair()
        sent = test_team.older(alice, json.loads(alice.cli("team", "send", "--to", "bob", "--text", "Is the baseline good?").stdout))
        card = self.arrives(bob, sent["note"])
        bob.call("POST", "/api/team/reply", {"card": card, "text": "It is"})
        self.assertTrue(wait_until(lambda: sent["tracking"] in alice.docs("items"), 10))
        self.write(alice, {"op": "update", "collection": "items", "doc_id": sent["tracking"], "data": {"pushedAt": "2026-12-22T16:45:10Z"}})
        bob.call("POST", "/api/team/reply", {"card": card, "text": "It is"})
        self.assertTrue(wait_until(lambda: len([e for e in self.sent_events("alice") if e["type"] == "reply"]) == 2, 10))
        time.sleep(0.5)
        self.assertEqual(alice.docs("items")[sent["tracking"]]["data"]["pushedAt"], "2026-12-22T16:45:10Z")


class TakenTest(NotesTest):
    def test_where_a_taken_note_lands(self):
        alice, bob = self.pair()
        self.write(bob, {"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [LAB]}})
        self.put(bob, "b1", no=30, title="Lab work", state="running", area="Lab")
        self.assertEqual(bob.cli("team", "share", "--all").returncode, 0)
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/team/card?member=bob&id=b1")[0] == 200, 20))
        about = alice.call("POST", "/api/team/send", {"to": ["bob"], "text": "On your lab card", "about": {"member": "bob", "card": "b1"}})[1]
        plain = [alice.call("POST", "/api/team/send", {"to": ["bob"], "text": "Plain " + str(n)})[1] for n in range(3)]
        items = len(bob.docs("items"))
        status, taken = bob.call("POST", "/api/team/take", {"card": self.arrives(bob, about["note"])})
        self.assertEqual((status, taken["area"], taken["session"], taken["label"][:1]), (200, "Lab", "beta", "W"))
        places = [bob.call("POST", "/api/team/take", dict({"card": self.arrives(bob, note["note"])}, **body))[1] for note, body in zip(plain, ({"area": "lab"}, {"session": "gamma"}, {}))]
        self.assertEqual([(place["area"], place["session"]) for place in places], [("Lab", "beta"), ("", "gamma"), ("", "home")])
        self.assertEqual(len([doc for doc in bob.docs("items").values() if doc["data"]["kind"] == "moved"]), 0)
        self.assertGreaterEqual(len(bob.docs("items")), items)

    def test_a_finished_note_tells_the_sender_only_at_the_press_that_asks_what(self):
        alice, bob = self.pair()
        sent = test_team.older(alice, json.loads(alice.cli("team", "send", "--to", "bob", "--text", "Fix the typo").stdout))
        card = self.arrives(bob, sent["note"])
        bob.call("POST", "/api/team/take", {"card": card})
        finished = json.loads(bob.cli("finish", card, "--text", "Fixed in 63f0ffc").stdout)
        self.assertEqual((finished["state"], bob.card(card)["state"]), ("you", "you"))
        # Read alone does not finish it: the page asks first what to tell the sender.
        self.assertIn("asks first", self.refused(bob, "/api/write", {"writes": [{"op": "update", "collection": "items", "doc_id": finished["item"], "data": {"status": "answered", "choice": "Read"}}], "page": True}, 409))
        self.assertEqual(bob.call("POST", "/api/team/done", {"card": card, "text": "Fixed, thanks"})[0], 200)
        self.assertEqual((bob.card(card)["state"], bob.docs("items")[finished["item"]]["data"]["status"]), ("done", "closed"))
        self.assertTrue(wait_until(lambda: alice.card(sent["tracking"])["state"] == "you", 10))
        self.assertEqual([e.get("text") for e in self.sent_events("alice") if e.get("status") == "done"], ["Fixed, thanks"])

    def test_a_board_that_left_the_team_can_still_finish_its_notes(self):
        alice, bob = self.pair()
        sent = json.loads(alice.cli("team", "send", "--to", "bob", "--text", "Fix the typo").stdout)
        card = self.arrives(bob, sent["note"])
        bob.call("POST", "/api/team/take", {"card": card})
        self.assertEqual(bob.cli("team", "leave").returncode, 0)
        self.refused(bob, "/api/team/done", {"card": card, "text": "Words nobody would get"}, 409)
        self.assertEqual(bob.call("POST", "/api/team/done", {"card": card})[0], 200)
        self.assertEqual(bob.card(card)["state"], "done")
