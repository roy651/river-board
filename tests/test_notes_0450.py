"""Tests of notes between teammates in river-board 0.45.0, two real boards on one hub: the one choice (an answer is awaited, or an
FYI), where the tracking card and an answer land, every reply not read yet in one item, and teammates on an older board.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_notes_0450.py
"""

import json
import unittest

import test_notes_0430
import test_team
from test_hub import wait_until

import board_items
import board_notes
import board_waits
import mirror

LAB = {"id": "lab", "name": "Lab", "session": "beta"}
WAITS = {"fyi": False, "track": True, "expects": "answer"}   # what the page sends for "I wait for an answer"
FYI = {"fyi": True, "track": False}                          # and for "Just so you know (FYI)"


class Base(test_notes_0430.NotesTest):
    def token(self, member):
        return json.loads((member.board_dir / "team.json").read_text())["token"]  # of a made-up member on this test's hub

    def call(self, member, action, **body):
        status, answer = member.call("POST", "/api/team/" + action, body)
        self.assertEqual(status, 200, answer)
        return answer

    def send(self, member, to="bob", text="The release is out.\nIt has the fix.", **body):
        return self.call(member, "send", to=[to], text=text, first=True, **body)["note"]

    def sent_before(self, member, **body):
        """A note from no card with the card that a board before 0.55.0 made for it."""
        return test_team.older(member, self.call(member, "send", **dict({"to": ["bob"], "text": "The release is out.\nIt has the fix."}, **body)), body["expects"])["note"]

    def item(self, member, item_id):
        doc = member.docs("items").get(item_id)
        return doc["data"] if doc else None

    def opened(self, member, item_id):
        self.assertTrue(wait_until(lambda: (self.item(member, item_id) or {}).get("status") == "open", 20), item_id)
        return self.item(member, item_id)


class ChoiceTest(Base):
    def test_a_note_that_waits_leaves_its_card_where_it_is(self):
        alice, _ = self.pair()
        self.write(alice, {"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [LAB]}})
        self.put(alice, "w1", no=1, title="Release", state="idle", area="Lab", owner="beta")
        self.put(alice, "w2", no=2, title="Session's own", state="idle", owner="gamma")
        self.put(alice, "w3", no=3, title="Home", state="idle")
        self.assertEqual([self.item(alice, "reply-" + self.send(alice, card=card, **WAITS))["stream"] for card in ("w1", "w2", "w3")], ["w1", "w2", "w3"])
        self.assertEqual(set(alice.docs("streams")), {"w1", "w2", "w3"})
        # From a card that takes no answer, the note gets a card of its own, which is its session's and on the team's tab.
        self.put(alice, "w1", no=1, title="Release", state="done", area="Lab", owner="beta")
        asked = alice.card("ask-" + self.send(alice, card="w1", **WAITS))
        self.assertEqual((asked["team"]["sentFrom"], asked["owner"], asked.get("area")), ("w1", "beta", None))
        self.assertEqual(alice.card("ask-" + self.send(alice, **WAITS)).get("owner"), None)  # from no card
        # It waits, so its session has nothing to do about it.
        self.assertNotIn("Ask Bob", alice.cli("check", "--session", "beta").stdout)

    def test_an_awaited_note_ends_at_the_answer(self):
        alice, bob = self.pair()
        self.put(alice, "w1", no=1, title="Release", state="idle")
        note = self.send(alice, card="w1", **WAITS)
        self.call(bob, "reply", card=self.arrives(bob, note), text="Have it.")
        self.opened(alice, "reply-" + note)
        self.call(alice, "done", card="w1", item="reply-" + note)
        self.assertEqual((self.item(alice, "reply-" + note)["status"], alice.card("w1")["state"]), ("closed", "idle"))
        note = self.sent_before(alice, **WAITS)  # from no card, on a board before 0.55.0
        self.call(bob, "reply", card=self.arrives(bob, note), text="Have it.")
        self.opened(alice, "track-" + note)
        self.got_it(alice, "track-" + note)
        self.assertEqual(alice.card("track-" + note)["state"], "done")

    def test_an_fyi_waits_for_nothing_and_its_answer_comes_to_the_card(self):
        alice, bob = self.pair()
        for n, state in enumerate(("idle", "running", "parked"), 1):
            extra = {"waitingOn": "a run", "due": "2099-01-01T00:00:00Z", "atDue": "check"} if state == "parked" else {}
            self.put(alice, "w" + str(n), no=n, title="Card " + state, state=state, **extra)
        for n, after in enumerate(("idle", "running", "parked"), 1):
            card = "w" + str(n)
            note = self.send(alice, card=card, text="Out: " + str(n) + "\nMore.", **FYI)
            self.assertIsNone(alice.card("track-" + note))
            received = self.arrives(bob, note)
            self.assertIs(bob.card(received)["team"]["fyi"], True)
            self.call(bob, "reply", card=received, text="Thanks!\nWhich branch?")
            item = self.opened(alice, "reply-" + note)
            self.assertEqual((item["stream"], item["title"], item["by"]["name"], item["blocks"]), (card, "New from Bob", "Bob", [{"t": "p", "v": "Thanks!\nWhich branch?"}]))
            self.assertEqual(alice.card(card)["state"], after)  # each goes on with what it does: its open item alone brings it under You
            self.assertEqual([line["text"] for line in self.talk(alice, card, who="team")], ["Thanks!\nWhich branch?"])
            self.call(alice, "done", card=card, item="reply-" + note)
            self.assertEqual((alice.card(card)["state"], self.item(alice, "reply-" + note)["status"]), (after, "closed"))
        self.assertEqual(self.incoming(alice), {})

    def test_an_answer_to_a_note_with_no_card_any_more_gets_its_own(self):
        alice, bob = self.pair()
        self.put(alice, "w1", no=1, title="Release", state="idle")
        note, loose = self.send(alice, card="w1", **FYI), self.send(alice, text="From the Team page", **FYI)
        self.put(alice, "w1", no=1, title="Release", state="done")
        for sent, words in ((note, "Late answer"), (loose, "To nobody's card")):
            self.call(bob, "reply", card=self.arrives(bob, sent), text=words)
        self.assertTrue(wait_until(lambda: len(self.incoming(alice)) == 1, 20))
        self.assertEqual((self.opened(alice, "reply-" + note)["stream"], alice.card("w1")["state"]), ("w1", "you"))  # since 0.62.0 the finished card comes back
        said = json.dumps(alice.docs("items"))
        self.assertIn("Late answer", said)
        self.assertIn("To nobody's card", said)

    def older_answer(self, member, to, title, words, press):
        """An answer to an FYI note as a board of 0.43.0 or 0.44.0 sends it, which names the note by its first line alone."""
        status, answer = self.hub.call("POST", "/api/send", {"clientId": press, "to": [to], "fyi": True, "text": "Re: " + title + "\n\n" + words}, self.token(member))
        self.assertEqual(status, 200, answer)
        return answer["note"]

    def test_an_answer_goes_to_the_card_of_the_note_it_names_and_is_never_guessed(self):
        alice, bob = self.pair()
        carol = self.joined("Carol")
        self.assertTrue(wait_until(lambda: len(alice.call("GET", "/api/team")[1]["members"] or []) == 3, 10))
        for n in (1, 2, 3):
            self.put(alice, "w" + str(n), no=n, title="Card", state="idle")
        first, second = self.send(alice, card="w1", text="Hi,\nprivate", **FYI), self.send(alice, card="w2", text="Hi,\nmore", **FYI)
        # A hub of 0.45.0 names the note: two of one first line are told apart.
        self.call(bob, "reply", card=self.arrives(bob, second), text="To the second")
        self.assertEqual(self.opened(alice, "reply-" + second)["stream"], "w2")
        self.assertEqual([alice.card(card)["state"] for card in ("w1", "w2")], ["idle", "idle"])
        # An older board names it by the first line. Two cards sent one: no guess.
        note = self.older_answer(bob, "alice", "Hi,", "Which one?", "olderanswer1")
        self.assertIn("Which one?", self.item(alice, self.arrives(alice, note))["blocks"][0]["v"])
        # Carol got a note of that first line from the Team page, on no card, and none from a card.
        self.send(alice, to="carol", text="Hi,\nabout your card", **FYI)
        note = self.older_answer(carol, "alice", "Hi,", "About mine", "olderanswer2")
        self.assertIn("About mine", self.item(alice, self.arrives(alice, note))["blocks"][0]["v"])
        # One card alone sent her this one, twice: the newest note of it.
        self.send(alice, to="carol", card="w3", text="Shed", **FYI)
        last = self.send(alice, to="carol", card="w3", text="Shed", **FYI)
        self.older_answer(carol, "alice", "Shed", "Nice", "olderanswer3")
        self.assertEqual((self.opened(alice, "reply-" + last)["stream"], self.item(alice, "reply-" + last)["blocks"][0]["v"]), ("w3", "Nice"))
        # The same words from someone the note never went to.
        note = self.older_answer(bob, "alice", "Shed", "What shed?", "olderanswer4")
        self.arrives(alice, note)
        self.assertEqual(len(self.item(alice, "reply-" + last)["replies"]), 1)

    def test_the_hub_names_only_a_note_the_writer_received_from_the_recipient(self):
        alice, bob = self.pair()
        carol = self.joined("Carol")
        self.put(alice, "w1", no=1, title="Card", state="idle")
        note = self.send(alice, card="w1", text="For Bob", **FYI)
        self.arrives(bob, note)
        for n, (member, to) in enumerate(((carol, ["alice"]), (bob, ["alice", "carol"]), (bob, ["alice"]))):
            status, _ = self.hub.call("POST", "/api/send", {"clientId": "namesanote" + str(n), "to": to, "fyi": True, "text": "Any words", "answers": note}, self.token(member))
            self.assertEqual(status, 200)
        named = lambda: [e["note"].get("answers") for e in self.sent_events("alice") if e["type"] == "note" and e["note"]["id"].startswith("namesanote")]
        self.assertTrue(wait_until(lambda: len(named()) == 3, 10))
        self.assertEqual(named(), [None, None, note])
        self.assertEqual(self.opened(alice, "reply-" + note)["blocks"], [{"t": "p", "v": "Any words"}])

    def test_got_it_reads_only_the_replies_the_page_showed(self):
        alice, bob = self.pair()
        self.put(alice, "w1", no=1, title="Card", state="idle")
        awaited, waits, told, loose = self.send(alice, card="w1", text="Awaited", **WAITS), self.sent_before(alice, text="Waits", **WAITS), self.send(alice, card="w1", text="Told", **FYI), self.send(alice, text="Loose", fyi=False, track=False)
        for item_id, note, body in (("reply-" + awaited, awaited, {"card": "w1", "item": "reply-" + awaited}), ("track-" + waits, waits, {"card": "track-" + waits}), ("reply-" + told, told, {"card": "w1", "item": "reply-" + told}), ("reply-" + loose, loose, {"card": "reply-" + loose})):
            with self.subTest(item_id):
                received = self.arrives(bob, note)
                self.call(bob, "reply", card=received, text="first")
                shown = [reply["id"] for reply in self.opened(alice, item_id)["replies"]]
                self.call(bob, "reply", card=received, text="STOP the deploy")
                self.assertTrue(wait_until(lambda: len(self.item(alice, item_id)["replies"]) == 2, 20))
                self.assertEqual(self.call(alice, "done", seen=shown, **body)["left"], 1)
                item = self.item(alice, item_id)
                self.assertEqual((item["status"], item["blocks"], item["replies"][0]["text"]), ("open", [{"t": "p", "v": "STOP the deploy"}], "STOP the deploy"))
                self.assertNotIn("2 replies", item["title"])
                self.assertTrue(alice.card(body["card"])["state"] not in ("done", "blocked", "idle") or item_id in ("reply-" + awaited, "reply-" + told))  # a card of the person's own stands under You for its open ask alone
                self.call(alice, "done", seen=[item["replies"][0]["id"]], **body)
                self.assertEqual(self.item(alice, item_id)["status"], "closed")
        self.assertEqual(alice.card("w1")["state"], "idle")

    def test_an_answer_leaves_the_news_and_the_time_of_a_shared_card_alone(self):
        alice, bob = self.pair()
        kept = {"news": "Build 7 failed", "updatedAt": "2026-12-20T10:00:00Z", "updated": "12-20 10:00"}
        for n, state in enumerate(("running", "idle"), 1):
            self.put(alice, "w" + str(n), no=n, title="Release", state=state, **kept)
            note = self.send(alice, card="w" + str(n), text="Out " + str(n), **FYI)
            self.call(bob, "reply", card=self.arrives(bob, note), text="secret")
            self.opened(alice, "reply-" + note)
            self.assertEqual({key: alice.card("w" + str(n))[key] for key in kept}, kept)

    def test_a_finished_card_is_done_in_either_order_of_read_and_got_it(self):
        alice, bob = self.pair()
        for n, order in enumerate(("read", "got", "later"), 1):
            card = "w" + str(n)
            self.put(alice, card, no=n, title="Card", state="running")
            note = self.send(alice, card=card, text="Out " + str(n), **FYI)
            self.assertEqual(alice.cli("finish", card, "--text", "All done").returncode, 0)
            self.call(bob, "reply", card=self.arrives(bob, note), text="thanks")
            self.opened(alice, "reply-" + note)
            ask = next(key for key, doc in alice.docs("items").items() if doc["data"]["stream"] == card and doc["data"].get("finish"))
            read = lambda: self.write(alice, {"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "answered", "choice": "Read", "reply": ""}})
            got = lambda: self.call(alice, "done", card=card, item="reply-" + note)
            if order == "later":  # its session asked something after the Read, and closed that
                read()
                self.note_ask(alice, "more", stream=card, title="One more thing")
                self.write(alice, {"op": "update", "collection": "items", "doc_id": "more", "data": {"status": "closed"}})
                got()
            else:
                [step() for step in ((read, got) if order == "read" else (got, read))]
            self.assertEqual(alice.card(card)["state"], "idle" if order == "later" else "done", order)

    def test_got_it_on_a_taken_notes_card_tells_its_sender_nothing(self):
        """The FYI went out from a card that is Alice's note, taken by Bob. Its answer is read there, also by a page from before the
        update, which does not say which item it means."""
        alice, bob = self.pair()
        taken = self.arrives(bob, self.send(alice, text="Please check", **WAITS))
        self.call(bob, "take", card=taken)
        for words, press in (("one", {"item": True}), ("two", {})):
            note = self.send(bob, to="alice", card=taken, text="Told " + words, **FYI)
            self.call(alice, "reply", card=self.arrives(alice, note), text=words)
            self.opened(bob, "reply-" + note)
            self.call(bob, "done", card=taken, **({"item": "reply-" + note} if press else {}))
            self.assertEqual((self.item(bob, "reply-" + note)["status"], bob.card(taken)["state"]), ("closed", "idle"))
            self.refused(bob, "/api/team/done", {"card": taken, "item": "reply-" + note}, 409)  # a second press finishes nothing
        # She hears that her answers were read, and nothing about her note.
        finished = lambda: [e for e in self.sent_events("alice") if e["type"] == "status" and e["status"] == "done" and "note-" + e["noteId"] == taken]
        self.assertEqual(finished(), [])
        # Finishing the note with an answer still open there: the page's own question, or words, always finish it.
        note = self.send(bob, to="alice", card=taken, text="Told again", **FYI)
        self.call(alice, "reply", card=self.arrives(alice, note), text="three")
        self.opened(bob, "reply-" + note)
        self.call(bob, "done", card=taken, tell=True)
        self.assertEqual(bob.card(taken)["state"], "you")  # her answer is not read yet: the card is finished after that
        self.call(bob, "done", card=taken, item="reply-" + note)
        self.assertEqual(bob.card(taken)["state"], "done")
        self.assertTrue(wait_until(finished, 10))

    def test_a_teammates_answer_is_the_persons_alone(self):
        alice, bob = self.pair()
        self.put(alice, "w1", no=1, title="Release", state="idle")
        note = self.send(alice, card="w1", **FYI)
        self.call(bob, "reply", card=self.arrives(bob, note), text="A word in private")
        item_id = "reply-" + note
        self.opened(alice, item_id)
        self.assertEqual(alice.cli("push-text", item_id).stdout.strip(), "Bob answered (W1)")
        # The phone page never holds it, and the card's session can still finish or block the card.
        docs = mirror.wanted_docs(alice.board_dir / "data")[0]
        self.assertEqual([doc["asks"] for doc in docs.values()], [[]])
        self.assertNotIn("A word in private", json.dumps(docs))
        self.put(alice, "w2", no=2, title="Other", state="running")
        self.assertEqual(alice.cli("block", "w1", "--by", "W2").returncode, 0)
        self.assertNotIn("open ask", alice.cli("check").stdout)
        self.assertTrue(board_items.is_teammates(self.item(alice, item_id)))
        self.assertEqual((alice.card("w1")["state"], board_waits.role_of({"data": alice.card("w1")})), ("blocked", ""))


class DraftTest(Base):
    """A session's note, sent from its ask: {the item's own fields, what the page sends} -> what goes out."""

    def sent(self, alice, name, item, **press):
        self.put(alice, name, no=int(name[1:]), title="Card", state="you")
        self.note_ask(alice, "ask-" + name, stream=name, title="Tell Bob " + name, **item)
        sent = self.call(alice, "send-item", inTeam=self.in_team(alice), item="ask-" + name, to="bob", how="board", **press)["sent"]
        wait = self.item(alice, "reply-" + sent["noteId"])
        self.assertIsNone(alice.card("track-" + sent["noteId"]))
        event = lambda: next((e["note"] for e in self.sent_events("bob") if e["type"] == "note" and e["note"]["id"] == sent["noteId"]), None)
        self.assertTrue(wait_until(event, 20))
        return sent.get("waits"), event()["fyi"], wait and wait["note"]["expects"]

    def test_the_choice_at_the_press_decides(self):
        alice, _ = self.pair()
        self.assertEqual(self.sent(alice, "w1", {}, waits=True), (True, False, "answer"))
        self.assertEqual(self.sent(alice, "w2", {}, waits=False), (False, True, None))
        self.assertEqual(self.sent(alice, "w3", {"expects": "done"}, waits=True), (True, False, "done"))
        self.assertEqual(self.sent(alice, "w4", {"expects": "done"}, waits=False), (False, True, None))
        self.assertEqual(self.sent(alice, "w5", {"fyi": True}, waits=True), (True, False, "answer"))

    def test_without_a_choice_the_draft_says_it(self):
        alice, _ = self.pair()
        self.assertEqual(self.sent(alice, "w1", {}), (True, False, "answer"))
        self.assertEqual(self.sent(alice, "w2", {"expects": "answer"}), (True, False, "answer"))
        self.assertEqual(self.sent(alice, "w3", {"expects": "read"}), (False, True, None))  # for information: nobody waits
        self.assertEqual(self.sent(alice, "w4", {"fyi": True}), (False, True, None))
        # Its Send to form, with the two boxes.
        note = self.send(alice, card="w1", fyi=False, track=False)
        self.assertEqual((alice.card("track-" + note), self.item(alice, "reply-" + note)), (None, None))

    def test_nothing_goes_out_without_the_press(self):
        alice, _ = self.pair()
        self.put(alice, "w1", no=1, title="Card", state="you")
        self.note_ask(alice, stream="w1", fyi=True)
        self.write(alice, {"op": "update", "collection": "items", "doc_id": "ask", "data": {"waits": False, "expects": "read", "sent": None}})
        self.assertEqual((alice.call("GET", "/api/ping")[1]["team"]["outbox"], self.sent_events("bob")), (0, []))
        self.assertEqual(self.call(alice, "send-item", inTeam=self.in_team(alice), item="ask", to="bob", how="self", waits=True)["sent"].get("waits"), None)
        self.assertEqual(self.sent_events("bob"), [])


class RepliesTest(Base):
    def test_every_reply_not_read_yet_oldest_first(self):
        alice, bob = self.pair()
        note = self.sent_before(alice, **WAITS)
        received = self.arrives(bob, note)
        self.call(bob, "reply", card=received, text="test")
        self.opened(alice, "track-" + note)
        self.call(bob, "reply", card=received, text="dfdffd")
        self.assertTrue(wait_until(lambda: len(self.item(alice, "track-" + note).get("replies", [])) == 2, 20))
        item = self.item(alice, "track-" + note)
        self.assertEqual((item["title"], item["n"]), ("New from Bob", 1))
        self.assertEqual([block["v"] for block in item["blocks"] if block["t"] == "p"], ["test", "dfdffd"])
        self.assertRegex(item["blocks"][0]["v"], r"^Bob, \d\d-\d\d \d\d:\d\d UTC$")
        self.assertIsNone(item["passedOn"])
        # Read ones do not come back.
        self.got_it(alice, "track-" + note)
        self.call(bob, "done", card=received, text="And done")
        item = self.opened(alice, "track-" + note)
        self.assertEqual((item["title"], item["blocks"]), ("Bob is done", [{"t": "p", "v": "And done"}]))

    def test_replies_on_a_card_of_answers_and_on_the_card_of_an_fyi(self):
        alice, bob = self.pair()
        self.put(alice, "w1", no=1, title="Release", state="idle")
        plain, told = self.send(alice, text="Plain", fyi=False, track=False), self.send(alice, card="w1", text="Told", **FYI)
        for note in (plain, told):
            for words in ("one", "two"):
                self.call(bob, "reply", card=self.arrives(bob, note), text=words)
            self.assertTrue(wait_until(lambda: len((self.item(alice, "reply-" + note) or {}).get("replies", [])) == 2, 20))
            self.assertEqual([b["v"] for b in self.item(alice, "reply-" + note)["blocks"] if b["t"] == "p"], ["one", "two"])

    def test_an_open_item_from_before_the_update_keeps_its_reply(self):
        old = {"status": "open", "by": {"id": "bob", "name": "Bob"}, "title": "Bob replied", "at": "2026-12-22T10:00:00.000Z", "blocks": [{"t": "p", "v": "from 0.44.0"}]}
        new = {"by": {"id": "cara", "name": "Cara"}, "at": "2026-12-23T11:30:00.000Z", "text": "from today", "title": "Cara replied"}
        shown = board_notes.showing(board_notes.replies_of(old) + [new])
        self.assertEqual((shown["title"], [block["v"] for block in shown["blocks"]]), ("New from Bob and Cara", ["Bob, 12-22 10:00 UTC", "from 0.44.0", "Cara, 12-23 11:30 UTC", "from today"]))
        self.assertEqual((board_notes.replies_of(dict(old, status="closed")), board_notes.replies_of(None)), ([], []))
        self.assertEqual(board_notes.showing(board_notes.replies_of(old))["title"], "Bob replied")
        self.assertEqual([len(board_notes.not_shown(old, seen)) for seen in (["2026-12-22T10:00:00.000Z bob"], ["another"])], [0, 1])
        self.assertEqual(board_notes.not_shown(old, None), [])  # Got it on a page that cannot say what it showed


class OlderTeammateTest(Base):
    """What a teammate's older board sends, posted to the hub's own addresses with their token."""

    def test_a_reply_to_an_fyi_note_by_its_id_as_boards_before_0_43(self):
        alice, bob = self.pair()
        self.put(alice, "w1", no=1, title="Release", state="idle")
        note, loose = self.send(alice, card="w1", **FYI), self.send(alice, text="No card", **FYI)
        for sent in (note, loose):
            self.arrives(bob, sent)
        hub = lambda path, **body: self.assertEqual(self.hub.call("POST", path, body, self.token(bob))[0], 200)
        hub("/api/reply", clientId="oldreply1", noteId=note, text="By its id")
        hub("/api/reply", clientId="oldreply2", noteId=loose, text="With no card")
        hub("/api/take", clientId="oldtake01", noteId=note)
        self.assertEqual(self.opened(alice, "reply-" + note)["stream"], "w1")
        self.assertEqual(self.opened(alice, "reply-" + loose)["stream"], "reply-" + loose)  # words are never dropped
        hub("/api/done", clientId="olddone01", noteId=note)
        self.assertTrue(wait_until(lambda: len(self.sent_events("alice")) >= 4, 10))
        self.assertEqual(len(self.item(alice, "reply-" + note)["replies"]), 1)  # their Got it without words is no news

    def test_the_name_an_answer_gives_the_note(self):
        long = "x" * 85 + " end\nsecond line"
        for text in ("Short", "\n  Padded  \nMore", long):
            answer = board_notes.answer_text(board_notes.item_title(text), "words\nand more")
            self.assertEqual(board_notes.answered_words(board_notes.item_title(text), answer), "words\nand more")
            # 0.43.0 and 0.44.0 wrote it so, from the received item's title.
            title = board_notes.first_line(text, 90)
            self.assertEqual(answer, "Re: " + board_notes.first_line(title) + "\n\n" + "words\nand more")
        self.assertIsNone(board_notes.answered_words("Short", "Re: Shorter\n\nx"))
        self.assertIsNone(board_notes.answered_words("Short", "Re: Short\n\n  "))


if __name__ == "__main__":
    unittest.main()
