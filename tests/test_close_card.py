"""Tests of "Mark this card done" (board_close.py): what closes with a card, what the page asks first, the cards without the button, a
turn of the fake Bob that is ended, and the button in the whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_close_card.py
"""

import json
import unittest
from unittest import mock

import test_board
import test_page_0430
import test_team3_page
from test_board import CHROME, utc_in, wait_until
from test_driver_0420 import DriverTest
from test_layout_0380 import card, probe_in_frame
from test_page_0430 import READ_ASK, item

DAILY = {"every": "daily", "at": "09:00", "tz": "UTC"}


class CloseTest(test_board.BoardTest):
    """A real board server."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test", "lastNo": 40}})

    def put(self, card_id, no, state="idle", **data):
        status, answer = self.write({"op": "set", "collection": "streams", "doc_id": card_id, "data": dict({"no": no, "title": card_id, "state": state, "updatedAt": utc_in(-60)}, **data)})
        self.assertEqual(status, 200, answer)

    def ask(self, item_id, stream, **data):
        self.assertEqual(self.write({"op": "set", "collection": "items", "doc_id": item_id, "data": dict({"stream": stream, "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open"}, **data)})[0], 200)

    def docs(self, collection):
        return {doc["id"]: doc["data"] for doc in self.call("GET", "/api/docs/" + collection)[1]["docs"]}

    def press(self, card_id, **body):
        return self.call("POST", "/api/close", dict({"card": card_id, "page": True}, **body))

    def sure(self, card_id):
        """Yes, close it, on what the panel shows now."""
        return self.press(card_id, sure=self.press(card_id)[1]["sure"])[1]

    def lines(self, card_id):
        return [(line["who"], line["kind"], line["text"]) for line in sorted(self.docs("talk").values(), key=lambda line: line["at"]) if line["stream"] == card_id]

    def test_a_card_with_nothing_open_closes_at_once(self):
        due = utc_in(86400)
        self.put("w1", 1, "parked", waitingOn="a run", due=due, atDue="ask", summary="Kept", next="More")
        self.put("w2", 2, "blocked", blocked="Waiting on Mia", due=due, running="At it")
        for card_id in ("w1", "w2"):
            self.assertEqual(self.press(card_id), (200, {"card": card_id, "stay": []}))
        cards = self.docs("streams")
        for card_id in ("w1", "w2"):
            done = cards[card_id]
            self.assertEqual((done["state"], done["doneBy"], done["readAt"], done["updatedAt"]), ("done", "you", done["doneAt"], done["doneAt"]))
            self.assertEqual([key for key in ("running", "blocked", "waitingOn", "due", "atDue") if done.get(key)], [])
        self.assertEqual((cards["w1"]["summary"], cards["w1"]["next"]), ("Kept", "More"))
        self.assertEqual(self.lines("w1"), [("you", "resume", "Marked done. It was parked until " + due[:16].replace("T", " ") + " UTC, waiting on a run.")])
        self.assertEqual(self.lines("w2"), [("you", "done", "Marked done.")])
        self.assertIn("No findings.", self.cli("check").stdout)
        # Its session reads of it, until the card is open again.
        self.assertRegex(self.cli("status").stdout, r"The person marked done: W1 w1 \(\d\d-\d\d \d\d:\d\d UTC\), W2 w2 \(.*\)\. Leave them\.")
        self.assertEqual(self.call("POST", "/api/reopen", {"card": "w1"})[0], 200)
        self.assertEqual((self.docs("streams")["w1"]["state"], self.docs("streams")["w1"].get("doneBy")), ("idle", None))
        self.assertIn("marked done: W2 w2 (", self.cli("status").stdout)
        self.write({"op": "update", "collection": "streams", "doc_id": "w2", "data": {"doneAt": utc_in(-8 * 86400)}})
        self.assertNotIn("marked done", self.cli("status").stdout)
        self.assertEqual(self.press("w1")[0], 200)
        self.assertIn("marked done: W1 w1 (", self.cli("status").stdout)
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"state": "running"}})  # taken up again
        self.assertNotIn("marked done", self.cli("status").stdout)

    def test_what_is_open_is_said_first_and_closes_with_the_card(self):
        self.put("w1", 1, "you")
        self.ask("a", "w1")
        self.ask("b", "w1", kind="action")
        self.ask("mine", "w1", askedBy="you", status="answered", reply="Look here", repliedAt=utc_in(-5))
        self.ask("answered", "w1", status="answered", choice="Yes", repliedAt=utc_in(-5))
        self.ask("moved", "w1", kind="moved", askedBy="you", status="answered", repliedAt=utc_in(-5))
        self.ask("old", "w1", status="closed", answer="Said")
        asks = ["2 questions are open on it, and they close with it.", "2 replies of yours were not read yet, and they close with it."]
        self.assertEqual(self.press("w1"), (200, {"card": "w1", "asks": asks, "sure": self.press("w1")[1]["sure"], "pause": False}))
        self.assertEqual((self.docs("streams")["w1"]["state"], self.docs("items")["a"]["status"]), ("you", "open"))  # nothing written
        # A question that came since is asked about again.
        sure = self.press("w1")[1]["sure"]
        self.ask("c", "w1")
        asks[0] = "3 questions are open on it, and they close with it."
        self.assertEqual(self.press("w1", sure=sure)[1]["asks"], asks)
        self.assertEqual(self.sure("w1")["stay"], [])
        items = self.docs("items")
        self.assertEqual({item["status"] for item in items.values()}, {"closed"})
        self.assertEqual((items["a"]["answer"], items["old"]["answer"], bool(items["mine"]["seenAt"])), ("Closed with the card.", "Said", True))

    def test_the_yes_is_for_what_was_shown_and_not_for_its_words(self):
        self.put("w1", 1, "you")
        self.ask("a", "w1")
        shown = self.press("w1")[1]
        # One question went and another came: the words are the same.
        self.write({"op": "update", "collection": "items", "doc_id": "a", "data": {"status": "closed"}})
        self.ask("b", "w1")
        again = self.press("w1", sure=shown["sure"])[1]
        self.assertEqual((again.get("asks"), self.docs("items")["b"]["status"]), (shown["asks"], "open"))
        # The same for a reply that was written anew.
        self.ask("mine", "w1", askedBy="you", status="answered", reply="Look here", repliedAt=utc_in(-5))
        shown = self.press("w1")[1]
        self.write({"op": "update", "collection": "items", "doc_id": "mine", "data": {"reply": "No, there", "repliedAt": utc_in(-1)}})
        again = self.press("w1", sure=shown["sure"])[1]
        self.assertEqual(again.get("asks"), shown["asks"])
        self.assertEqual(self.press("w1", sure=again["sure"])[1], {"card": "w1", "stay": []})

    def session(self, *writes):
        return self.call("POST", "/api/write", {"writes": list(writes)})

    def test_a_session_does_not_open_the_card_again(self):
        self.put("w1", 1, "running", summary="Kept")
        self.sure("w1")
        done_at = self.docs("streams")["w1"]["doneAt"]
        update = lambda **data: {"op": "update", "collection": "streams", "doc_id": "w1", "data": data}
        for write in (update(state="idle", news="At the end of my turn"), update(state="you"), {"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "w1"}}):
            status, answer = self.session(write)
            self.assertEqual((status, answer["error"].startswith("the person marked W1 w1 done")), (403, True), answer)
        # Anything else it writes stays, and does not take the mark off.
        for write in (update(summary="All in", doneBy=None, doneAt=None), {"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "w1", "state": "done", "summary": "All in"}}):
            self.assertEqual(self.session(write)[0], 200)
            done = self.docs("streams")["w1"]
            self.assertEqual((done["state"], done["summary"], done.get("doneBy"), done.get("doneAt")), ("done", "All in", "you", done_at))
        self.assertIn("marked done: W1 w1 (", self.cli("status").stdout)
        # The person writes on it: its session may take it up.
        self.write({"op": "add", "collection": "items", "data": {"stream": "w1", "kind": "question", "askedBy": "you", "title": "One more", "reply": "One more", "status": "answered", "repliedAt": utc_in(1)}})
        self.assertEqual(self.session(update(state="running"))[0], 200)
        self.assertNotIn("doneBy", self.docs("streams")["w1"])
        self.assertEqual(self.session(update(state="idle"))[0], 200)

    def test_the_end_of_a_run_does_not_open_a_recurring_card_and_keeps_its_result(self):
        self.put("w1", 1, "running", repeat=dict(DAILY, paused=False, running=True, runStartedAt=utc_in(-60)))
        self.sure("w1")
        result = self.cli("batch", self.batch({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"state": "parked", "waitingOn": "the next run", "due": utc_in(86400), "atDue": "check", "news": "Ran", "repeat": {"running": False, "lastSub": 1, "lastRunAt": utc_in(-1)}}},
                                              {"op": "set", "collection": "streams", "doc_id": "r1", "data": {"no": 1, "sub": 1, "parent": "w1", "title": "Result", "state": "you", "run": {"at": utc_in(-1)}}}))
        self.assertEqual(result.returncode, 0, result.stderr)
        cards = self.docs("streams")
        self.assertEqual((cards["w1"]["state"], cards["w1"].get("due"), cards["w1"]["news"], cards["w1"]["repeat"]["lastSub"], cards["w1"]["repeat"]["paused"], cards["r1"]["state"]), ("done", None, "Ran", 1, True, "you"))
        self.assertIn("W1 w1 stays done: the person marked it done", result.stderr)
        # Resumed on the page, its session parks it for the next run.
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"state": "idle", "repeat": {"paused": False}}})
        self.assertEqual(self.session({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"state": "parked", "waitingOn": "the next run", "due": utc_in(86400), "atDue": "check"}})[0], 200)
        self.assertEqual(self.docs("streams")["w1"]["state"], "parked")

    def batch(self, *writes):
        path = self.project / "batch.json"
        path.write_text(json.dumps(writes))
        return str(path)

    def test_no_session_wakes(self):
        self.put("w1", 1, "you")
        self.ask("mine", "w1", askedBy="you", status="answered", reply="Look here", repliedAt=utc_in(-5), seenAt=utc_in(0))
        events, _ = self.open_stream("waiter", "home")
        self.assertTrue(wait_until(lambda: events, 5))
        self.assertEqual(self.press("w1")[1]["stay"], [])
        docs = {name: [dict(data, id=key) for key, data in self.docs(name).items()] for name in ("meta", "streams", "items")}
        import board
        self.assertIsNone(board.wake_reasons(docs, "home", "home", {}))

    def test_cards_that_wait_and_cards_under_it(self):
        self.put("w1", 1)
        self.put("alone", 82, "running")
        self.put("other", 83, "running")
        self.put("person", 84, "blocked", blocked="Waiting on W1", blockedBy={"card": "w1", "label": "W1", "title": "w1"})
        self.assertEqual(self.cli("block", "W82", "--by", "W1").returncode, 0)
        self.assertEqual(self.cli("block", "W83", "--by", "W1").returncode, 0)
        for n in range(1, 5):
            self.put("sub%d" % n, 1, sub=n, parent="w1")
        self.put("sub5", 1, "done", sub=5, parent="w1")
        asks = ["W82 and W83 wait on this and go on.", "W84 waits on this and asks you whether to go on.", "W1.1, W1.2 and 2 more stay on the board."]
        self.assertEqual(self.press("w1")[1]["asks"], asks)
        self.assertEqual(self.sure("w1")["stay"], ["W1.1", "W1.2", "W1.3", "W1.4"])
        self.assertTrue(wait_until(lambda: self.docs("streams")["person"]["state"] == "you", 5))
        cards = self.docs("streams")
        self.assertEqual([cards[card_id]["state"] for card_id in ("alone", "other", "sub1", "sub4")], ["running", "running", "idle", "idle"])
        # Cards under it alone are no reason to ask.
        self.put("w2", 2)
        self.put("under", 2, sub=1, parent="w2")
        self.assertEqual(self.press("w2")[1], {"card": "w2", "stay": ["W2.1"]})

    def test_a_card_that_waits_on_a_question_of_it_goes_on_too(self):
        self.put("w1", 1, "you")
        self.ask("a", "w1")
        self.put("w2", 2, "running")
        self.assertEqual(self.cli("block", "W2", "--by", "W1-Q1").returncode, 0)
        asks = self.press("w1")[1]["asks"]
        self.assertEqual(asks[1:], ["W2 waits on this and goes on."])
        self.sure("w1")
        self.assertEqual(self.docs("streams")["w2"]["state"], "running")

    def test_a_recurring_card_stops_and_can_be_resumed(self):
        self.put("w1", 1, "parked", waitingOn="the next run", due=utc_in(86400), atDue="check", repeat=dict(DAILY, paused=False, running=True, runStartedAt=utc_in(-60)))
        self.assertEqual(self.press("w1")[1], {"card": "w1", "asks": ["It stops running."], "sure": ["It stops running."], "pause": True})
        self.sure("w1")
        done = self.docs("streams")["w1"]
        self.assertEqual((done["state"], done["due"], done["repeat"]["paused"], done["repeat"]["running"], done["repeat"]["every"]), ("done", None, True, False, "daily"))
        self.assertEqual(self.lines("w1")[-1][1], "done")
        self.put("w2", 2, repeat=dict(DAILY, paused=True))
        self.assertIs(self.press("w2")[1]["pause"], False)

    def test_a_card_a_session_works_on_says_so(self):
        self.put("w1", 1, "running")
        self.assertEqual(self.press("w1")[1]["asks"], ["Its session may be at work on it. That turn is not ended: it reads of this later."])

    def test_the_cards_without_the_button(self):
        self.put("done", 1, "done")
        self.put("arch", 2, archived=True)
        self.put("ice", 3, archived=True, onIce=utc_in(-5))
        self.put("note-n1", 4, "incoming", team={"noteId": "n1", "role": "recipient", "from": {"id": "alice", "name": "Alice"}})
        self.put("note-n2", 5, team={"noteId": "n2", "role": "recipient", "from": {"id": "alice", "name": "Alice"}})
        self.put("track-n3", 6, team={"noteId": "n3", "role": "sender", "to": [{"id": "alice", "name": "Alice"}], "status": {"alice": {"taken": True}}})
        self.put("track-card-a-b", 7, team={"track": {"member": "alice", "card": "b"}})
        self.put("fin", 8)
        self.assertEqual(self.cli("finish", "W8", "--text", "All of it").returncode, 0)
        said = {"done": "W1 is done already", "arch": "W2 is archived", "ice": "W3 is in your backlog", "note-n1": "W4 is a teammate's note", "note-n2": "W5 is a teammate's note", "track-n3": "W6 follows a note you sent",
                "track-card-a-b": "W7 follows a teammate's", "fin": "W8 waits for your Read"}
        for card_id, words in said.items():
            status, answer = self.press(card_id)
            self.assertEqual((status, answer.get("error", "").startswith(words)), (409, True), answer)
        # Once nobody owes an answer, the card of a note is a card like any other.
        self.put("track-n4", 10, "running", team={"noteId": "n4", "role": "sender", "to": [{"id": "alice", "name": "Alice"}], "status": {"alice": {"answered": True, "done": True}}})
        self.assertEqual(self.press("track-n4")[0], 200)
        # A session does not press it.
        self.put("w9", 9)
        self.assertEqual(self.call("POST", "/api/close", {"card": "w9"})[0], 403)
        self.assertEqual((self.docs("streams")["w9"]["state"], self.press("none")[0]), ("idle", 404))


class BobTest(DriverTest):
    """A Bob the board runs, the stand-in of test_driver_0420.py. W1 is `card`, W3 `second`."""

    WAITS = [{"tool": "ls"}, {"send": {"sessionUpdate": "tool_call_update", "toolCallId": "t0", "status": "completed"}}, {"permit": "rm -rf build"}]
    WORKS = {"send": {"sessionUpdate": "tool_call", "toolCallId": "long", "title": "make", "status": "in_progress", "rawInput": {"command": "make"}}}

    def setUp(self):
        super().setUp()
        self.put("streams", "second", title="Second", no=3, state="idle", owner="bob")

    def close(self, card_id="card"):
        import board_close
        first = board_close.close(self.store, {"card": card_id})
        return first.get("asks"), board_close.close(self.store, {"card": card_id, "sure": first["sure"]}) if "asks" in first else first

    def over(self):
        self.assertTrue(wait_until(lambda: not self.store.driver.working() and not self.store.driver.kept["turns"], 15), self.store.driver.kept)

    def test_a_question_it_waits_with_is_withdrawn_and_the_next_prompt_says_so(self):
        self.plan(self.WAITS, [{"say": "Seen."}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        asks, _ = self.close()
        self.assertEqual(asks, ["1 question is open on it, and it closes with it.", "Bob works on it now: this ends its turn."])
        self.closed(first, ask)
        self.over()
        self.assertEqual((self.state(), [entry["result"] for entry in self.log("answer")], self.log("ran")), ("done", [{"outcome": {"outcome": "cancelled"}}], []))
        line = self.lines()[-1]
        self.assertEqual((line["text"], line["ran"]["commands"], line["kind"]), ("Bob's turn was ended, since you marked this card done.", ["ls"], "update"))
        done = self.store.get("streams", "card")["data"]
        self.assertGreaterEqual(done["readAt"], line["at"])  # no news
        self.closed(self.note("Look here", card="second"))
        self.assertIn(" The person marked W1 done, so leave that card. Your last message", self.log("prompt")[1]["prompt"][0]["text"])
        self.assertEqual(self.state(), "done")
        self.closed(self.note("And here", card="second"))
        self.assertNotIn("leave that card", self.log("prompt")[2]["prompt"][0]["text"])  # said once

    def test_a_turn_that_works_is_ended_and_another_cards_reply_comes_again(self):
        self.plan([self.WORKS, {"until": "never"}], [{"say": "The second is done."}])
        with self.store.lock:
            first, second = self.note("Go"), self.note("And this", card="second")
        self.assertTrue(wait_until(lambda: self.state() == "running" and self.state("second") == "running", 15))
        asks, _ = self.close()
        self.assertEqual(asks, ["Bob works on it now: this ends its turn."])
        self.closed(first, second, seconds=25)
        self.over()
        self.assertEqual((self.state(), self.state("second"), self.lines("second")[-1]["text"], len(self.log("prompt"))), ("done", "idle", "The second is done.", 2))
        self.assertIn("comes again", self.log("prompt")[1]["prompt"][0]["text"])
        self.assertNotIn("Go", self.log("prompt")[1]["context"])

    def test_a_note_closed_before_the_turn_starts_nothing(self):
        import board_driver
        self.plan([{"say": "Never."}])
        with mock.patch.object(board_driver, "SETTLE_SECONDS", 1.5):
            first = self.note("Go")
            asks, _ = self.close()
        self.assertEqual(asks, ["1 reply of yours was not read yet, and it closes with it."])
        self.closed(first)
        self.stays(lambda: not self.log("prompt"))
        self.assertEqual(self.state(), "done")

    def test_a_card_closed_while_bob_starts_gets_no_prompt(self):
        import board_driver
        self.plan([{"say": "The second is done."}])
        connect, closed = board_driver.Session.connect, []

        def close_meanwhile(session, *args):
            connect(session, *args)
            if not closed:
                closed.append(self.close())
        with mock.patch.object(board_driver.Session, "connect", close_meanwhile):
            with self.store.lock:
                first, second = self.note("Go"), self.note("And this", card="second")
            self.closed(first, second)
            self.over()
        self.assertEqual((self.state(), len(self.log("prompt")), self.lines("second")[-1]["text"]), ("done", 1, "The second is done."))
        self.assertEqual(self.lines(), [])  # nothing of Bob's on the closed card

    def test_a_hold_goes_on_for_the_other_cards(self):
        busy = {"send": {"sessionUpdate": "tool_call", "toolCallId": "long", "title": "make", "status": "in_progress", "rawInput": {"command": "make"}}}
        self.plan([busy, {"die": 1}], [{"say": "Both."}])
        with self.store.lock:
            first, second = self.note("Go"), self.note("And this", card="second")
        hold, _ = self.the_ask("Bob could not finish")
        asks, _ = self.close()
        self.assertEqual(asks, ["\u201cBob could not finish\u201d also holds back what you wrote on W3, so that question moves there.", "1 reply of yours was not read yet, and it closes with it."])
        self.stays(lambda: len(self.log("prompt")) == 1)
        moved = self.item(hold)
        self.assertEqual((moved["status"], moved["stream"], self.item(first)["status"], self.item(second)["status"], self.state("second")), ("open", "second", "closed", "answered", "you"))
        import board_hooks
        self.assertEqual((moved["drive"]["about"], moved["drive"]["state"]), ([board_hooks.reply_key(dict(self.item(second), id=second))], "idle"))
        self.reply(hold, "Try again")
        self.closed(second, hold)
        self.over()
        self.assertEqual((self.state(), self.state("second"), len(self.log("prompt")), self.lines("second")[-1]["text"]), ("done", "idle", 2, "Both."))

    def test_a_hold_that_comes_after_the_close_is_for_the_other_cards(self):
        import board_driver
        self.plan([])
        with self.store.lock:  # as when Bob dies while the person presses
            waiting = [(dict(self.store.get("streams", card_id)["data"], id=card_id), dict(self.item(item_id), id=item_id)) for card_id, item_id in (("card", self.note("Go")), ("second", self.note("And this", card="second")))]
            self.close()
            session = board_driver.Session(self.store.driver, "bob", board_driver.driven_adapters()[0])
            session.hold(waiting[:1], "failed", "it is gone")
            self.assertEqual(self.asks("open"), [])
            session.hold(waiting, "failed", "it is gone")
            [(hold, item)] = self.asks("open")
            self.assertEqual((item["stream"], len(item["drive"]["about"]), self.state()), ("second", 1, "done"))
        self.reply(hold, "Leave it")
        self.closed(hold)

    def test_a_hold_for_this_card_alone_closes(self):
        self.plan([self.WORKS, {"die": 1}])
        first = self.note("Go")
        hold, _ = self.the_ask("Bob could not finish")
        self.assertEqual(self.close()[0], ["1 question is open on it, and it closes with it.", "1 reply of yours was not read yet, and it closes with it."])
        self.closed(first, hold)

    def test_an_empty_tab_after_its_last_card_was_closed_starts_a_new_card(self):
        """The board keeps Bob's tab. The first card made on it starts Bob, who hears which cards are done and writes on the new one."""
        for card_id in ("card", "second"):
            self.close(card_id)
            self.put("streams", card_id, op="update", archived=True)
        self.assertEqual((self.store.tabs(), self.store.driver.driven_names()), (["bob"], ["bob"]))
        self.plan([{"say": "On it."}])
        self.put("streams", "new", title="New", no=4, state="idle", owner="bob")
        self.closed(self.note("Start here", card="new"))
        said = self.log("prompt")[0]["prompt"][0]["text"]
        self.assertIn("The person marked W1 done, so leave that card. The person marked W3 done, so leave that card. Your last message goes on this card only.", said)
        self.assertEqual([(line["stream"], line["text"]) for line in (doc["data"] for doc in self.store.docs["talk"].values()) if line["kind"] == "answer"], [("new", "On it.")])

    def test_open_again_takes_the_sentence_back(self):
        import board_waits
        self.plan([{"say": "Here."}], [{"say": "There."}])
        self.close()
        board_waits.reopen(self.store, {"card": "card", "text": "One more thing"})
        self.assertTrue(wait_until(lambda: self.lines(), 10))
        self.over()
        self.assertNotIn("leave that card", self.log("prompt")[0]["prompt"][0]["text"])
        # A note on the closed card, without opening it, is no reason to leave it either.
        self.close()
        self.closed(self.note("And this"))
        self.over()
        self.assertNotIn("leave that card", self.log("prompt")[1]["prompt"][0]["text"])

    def test_a_note_of_the_moment_of_the_close_counts_as_written_after_it(self):
        import board_close
        self.close()
        card = self.store.get("streams", "card")
        self.store.write([{"op": "add", "collection": "items", "data": {"stream": "card", "kind": "question", "askedBy": "you", "title": "And this", "reply": "And this", "status": "answered",
                                                                        "repliedAt": card["data"]["doneAt"]}}])
        self.assertTrue(board_close.wrote_since(self.store, card))

    def test_an_answer_that_bob_did_not_get_yet_is_named(self):
        self.plan(self.WAITS, [{"say": "Seen."}, {"until": "go"}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        second = self.note("Look", card="second")
        self.assertTrue(wait_until(lambda: self.state("second") == "running", 15))
        self.answer(ask, "Allow once")
        self.assertEqual(self.close()[0], ["Your answer to a question on it has not reached Bob yet, and never does when the card closes."])
        self.flag("go")
        self.closed(first, ask, second)
        self.over()
        self.assertEqual((self.log("ran"), self.state()), ([], "done"))

    def test_a_card_bob_took_up_himself_says_that_he_is_not_stopped(self):
        self.plan([{"say": "Working."}, {"until": "go"}, {"say": "Done."}])
        second = self.note("Go", card="second")
        self.assertTrue(wait_until(lambda: self.state("second") == "running", 15))
        self.put("streams", "card", op="update", state="running")
        self.assertEqual(self.close()[0], ["Bob may be at work on it, in a turn for another card. That turn is not ended."])
        self.stays(lambda: self.store.driver.working())
        self.flag("go")
        self.closed(second)
        self.over()
        self.assertEqual((self.state(), len(self.log("prompt"))), ("done", 1))

    def test_a_question_that_comes_between_the_close_and_the_look_does_not_undo_it(self):
        self.plan([self.WORKS, {"until": "never"}])
        first = self.note("Go")
        self.assertTrue(wait_until(lambda: "bob" in self.store.driver.sessions and self.store.driver.sessions["bob"].now and self.state() == "running", 15))
        session = self.store.driver.sessions["bob"]
        request = {"id": 99, "method": "session/request_permission", "params": {}}
        with self.store.lock:  # the board does not get to look
            self.close()
            session.ask(session.now, request, {"options": [], "toolCall": {"toolCallId": "t1", "title": "rm -rf build", "rawInput": {"command": "rm -rf build"}}})
            self.assertEqual((self.state(), self.asks("open")), ("done", []))
        self.closed(first)
        self.over()
        self.assertEqual((self.state(), self.store.get("streams", "card")["data"]["doneBy"]), ("done", "you"))

    def test_a_turn_is_ended_whatever_state_the_card_was_given_since(self):
        import board_close
        self.plan([self.WORKS, {"until": "never"}])
        self.note("Go")
        self.assertTrue(wait_until(lambda: "bob" in self.store.driver.sessions and self.store.driver.sessions["bob"].now and self.state() == "running", 15))
        session = self.store.driver.sessions["bob"]
        turn = session.now
        self.close()
        card = self.store.docs["streams"]["card"]
        with self.store.lock, mock.patch.dict(card["data"], {"state": "running"}):  # no thread of the board writes the card in this state, which would drop its doneAt
            self.assertTrue(board_close.is_closed(session, turn))
        self.over()

    def test_a_question_set_aside_goes_too(self):
        self.plan(self.WAITS, [{"say": "Seen."}], [{"say": "Third."}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        self.over()
        self.assertEqual(self.close()[0], ["1 question is open on it, and it closes with it."])
        self.closed(first, ask, self.note("Again", card="second"))
        self.over()
        self.assertEqual((self.state(), self.store.driver.kept["aside"], self.log("ran")), ("done", {}, []))


for name in [name for name in dir(DriverTest) if name.startswith("test_") and name not in BobTest.__dict__]:
    setattr(BobTest, name, None)  # DriverTest's own run in its file


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    page_probe = test_team3_page.PageChromeTest.probe
    team, board = test_team3_page.PageChromeTest.team, test_page_0430.PageTest.board

    ASKS = ["2 questions are open on it, and they close with it.", "W82 waits on this and goes on."]
    STUB = """
let answers = []; window.board.closeCard = async (body) => { calls.push(["close", body]); const a = answers.shift() || { stay: [] }; if (a.error) throw new Error(a.error); return Object.assign({ card: body.card }, a); }; window.board.ice = record("ice", {}); window.board.team.stopWaiting = record("stopWaiting", {}); window.board.reopen = record("reopen", {}); render();
const LABEL = "Mark this card done", menu = (id) => byId("actionsmenu-" + id), form = (id) => byId("panel-" + id);
const press = async (id) => { if (!expanded[id] && !splitShown()) { byId("head-" + id).click(); await wait(30); } byId("actions-" + id).click(); await wait(20); button(menu(id), LABEL).click(); await wait(50); };
"""

    def probe(self, fixture, script):
        return self.page_probe(fixture, self.STUB + script)

    def test_which_cards_have_the_button(self):
        parked = {"waitingOn": "x", "due": "2099-01-01T09:00:00Z", "atDue": "ask"}
        cards = [card("idle", 1, "idle"), card("run", 2, "running"), card("blk", 3, "blocked", blocked="Mia"), card("park", 4, "parked", **parked), card("you", 5, "you"), card("rep", 6, "parked", repeat=dict(DAILY, paused=False), **parked),
                 card("done", 7, "done"), card("arch", 8, "idle", archived=True), card("ice", 9, "idle", archived=True, onIce="2026-12-01T10:00:00Z"), card("w2", 10, "you"),
                 card("note-n1", 11, "incoming", team={"noteId": "n1", "role": "recipient", "from": {"id": "alice", "name": "Alice"}}), card("note-n2", 12, "idle", team={"noteId": "n2", "role": "recipient", "from": {"id": "alice", "name": "Alice"}}),
                 card("track-n3", 13, "blocked", blocked="Sent", team={"noteId": "n3", "role": "sender", "to": []}), card("track-card-a", 14, "blocked", blocked="Tracking", team={"track": {"member": "alice", "card": "a12", "filter": {"kind": "state"}, "label": "W12", "title": "x"}})]
        result = self.probe(self.board(cards, [item("q", "you"), READ_ASK]), """
byId("archiveFold").open = byId("iceFold").open = true; for (const s of state.streams) expanded[s.id] = true; render();
const has = {}, others = {}; for (const s of state.streams) { const found = menu(s.id) ? buttons(menu(s.id)) : []; has[s.id] = found.includes(LABEL); others[s.id] = found; }
window.board.closeCard = undefined; render(); finish({ has, others, older: buttons(menu("idle")).includes(LABEL), note: buttons(byId("notebar-note-n2")).some(t => t.startsWith("Done, tell ")) });""")
        self.assertEqual(sorted(card_id for card_id, found in result["has"].items() if found), ["blk", "idle", "park", "rep", "run", "you"])
        offered = {"done": "Open again...", "arch": "Open again...", "ice": "Take it out of the backlog", "track-card-a": "Stop tracking", "track-n3": "Stop waiting"}
        self.assertEqual({card_id: label in result["others"][card_id] for card_id, label in offered.items()}, dict.fromkeys(offered, True))
        self.assertEqual((result["note"], result["older"]), (True, False))

    def test_it_asks_once_and_closes(self):
        script = """
const result = {}; answers = [{ stay: ["W1.1", "W1.2"] }]; await press("w1"); result.said = byId("movedText").textContent; result.asked = !!form("w1");
answers = [{ asks: """ + json.dumps(self.ASKS) + """, pause: false }]; await press("w2"); result.form = [form("w2").textContent, buttons(form("w2")), document.activeElement.id];
result.inside = (() => { const r = form("w2").getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; })(); result.wide = document.documentElement.scrollWidth - innerWidth;
button(form("w2"), "Leave it").click(); await wait(30); result.left = [!!form("w2"), document.activeElement.id];
answers = [{ asks: """ + json.dumps(self.ASKS[:1]) + """, sure: ["a"] }, { asks: """ + json.dumps(self.ASKS) + """, sure: ["a", "b"] }, {}]; await press("w2"); button(form("w2"), "Yes, close it").click(); await wait(50); result.again = form("w2").textContent.includes("W82");
button(form("w2"), "Yes, close it").click(); await wait(50); result.closed = [!!form("w2"), byId("movedText").textContent];
answers = [{ error: "W2 waits for your Read, which closes it" }]; await press("w2"); result.refused = byId("err").textContent;
finish(result);"""
        fixture = self.board([card("w1", 1, "idle"), card("w2", 2, "you")])
        result = self.probe(fixture, script)
        self.assertEqual((result["said"], result["asked"]), ("W1 is done. Under it, W1.1, W1.2 stay.", False))
        self.assertEqual(result["form"], ["Mark this card done" + "".join(self.ASKS) + "Yes, close itLeave it", ["Yes, close it", "Leave it"], "closeleave-w2"])
        self.assertEqual((result["left"], result["again"], result["closed"]), ([False, "actions-w2"], True, [False, "W2 is done."]))
        self.assertEqual(result["refused"], "Not saved: W2 waits for your Read, which closes it.")
        self.assertEqual([c[1].get("sure") for c in result["calls"] if c[0] == "close"], [None, None, None, ["a"], ["a", "b"], None])
        small = probe_in_frame(self, 760, fixture, self.STUB + script, ["--virtual-time-budget=20000"])
        self.assertEqual((small["form"], small["inside"], small["wide"] <= 0, result["inside"]), (result["form"], True, True, True))

    def test_with_the_keyboard_and_in_the_split_view(self):
        result = self.probe(self.board([card("w1", 1, "you"), card("w2", 2, "idle")]), """
const result = {}; setView("split"); await wait(50); byId("row-w1").click(); await wait(50);
const enter = (e) => e.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, detail: 0 }));
answers = [{ asks: ["It stops running."], pause: true }]; byId("actions-w1").focus(); enter(byId("actions-w1")); await wait(30); result.menu = document.activeElement.closest(".popmenu").id;
while (document.activeElement.textContent !== LABEL) key(document.activeElement, "ArrowDown");
enter(document.activeElement); await wait(50); result.focus = document.activeElement.id; result.form = buttons(form("w1"));
key(document.activeElement, "Escape"); await wait(30); result.escaped = [!!form("w1"), document.activeElement.id];
answers = [{}]; await press("w1"); result.said = byId("movedText").textContent; Object.assign(state.streams.find(s => s.id === "w1"), { state: "done" }); render(); result.done = [chosenId, buttons(menu("w1")).slice(-2)];
finish(result);""")
        self.assertEqual((result["menu"], result["focus"], result["form"]), ("actionsmenu-w1", "closeleave-w1", ["Yes, close it", "Pause", "Leave it"]))
        self.assertEqual((result["escaped"], result["said"], result["done"]), ([False, "actions-w1"], "W1 is done.", ["w1", ["Move to archive", "Open again..."]]))

    def test_pause_in_its_place_and_resume_after_it(self):
        repeat = dict(DAILY, paused=False)
        cards = [card("w1", 1, "parked", waitingOn="the next run", due="2099-01-01T09:00:00Z", atDue="check", repeat=repeat), card("w2", 2, "done", doneBy="you", doneAt="2026-12-24T08:00:00Z", repeat=dict(repeat, paused=True))]
        result = self.probe(self.board(cards), """
answers = [{ asks: ["It stops running."], pause: true }]; await press("w1"); button(form("w1"), "Pause").click(); await wait(50); const closed = !form("w1");
byId("head-w2").click(); await wait(30); byId("actions-w2").click(); await wait(20); button(menu("w2"), "Resume").click(); await wait(50); finish({ closed });""")
        batches = [body for name, body in result["calls"] if name == "batch"]
        self.assertEqual((result["closed"], batches[0][0]["data"]["repeat"], batches[0][0]["data"]["state"]), (True, {"paused": True}, "idle"))
        self.assertEqual({key: batches[1][0]["data"][key] for key in ("repeat", "state")}, {"repeat": {"paused": False}, "state": "idle"})


if __name__ == "__main__":
    unittest.main()
