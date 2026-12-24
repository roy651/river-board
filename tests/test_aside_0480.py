"""Tests of a question of Bob's that does not hold up the rest (board_aside.py): a note withdraws it, another card goes first, the
answer goes on where Bob stopped, and a card is finished in the turn that answers the person's own note. With the fake Bob of
test_driver_0420.py, and the page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_aside_0480.py
"""

import json
import time
import unittest
from unittest import mock

from test_board import CHROME, wait_until  # puts the skill's folder on the path
from test_driver_0420 import COLOUR, DriverTest
from test_driver_page_0420 import BOB, RECORDS
from test_layout_0380 import card, probe_in_frame
import board_aside
import board_driver
import board_parts

REMOVE = {"permit": "rm -rf build"}


class AsideTest(DriverTest):
    """W1 (`card`), W3 (`second`) and W4 (`third`) of session bob."""

    def setUp(self):
        super().setUp()
        self.put("streams", "second", title="Second", no=3, state="idle", owner="bob")
        self.put("streams", "third", title="Third", no=4, state="idle", owner="bob")

    def prompts(self):
        """What each turn's prompt said, before its rule for the last message (test_parts_0480)."""
        return [entry["prompt"][0]["text"].split(" " + board_parts.rule(["W1"]))[0] for entry in self.log("prompt")]

    def handed(self, words):
        return sum(words in entry["context"] for entry in self.log("prompt"))

    def ask_on(self, card_id, status="open"):
        return next(((item_id, item) for item_id, item in self.asks(status) if item["stream"] == card_id), (None, None))

    def set_aside(self, card_id="card"):
        """Waits until Bob's question on this card is set aside. Gives its id."""
        self.assertTrue(wait_until(lambda: (self.ask_on(card_id)[1] or {}).get("drive", {}).get("aside"), 10), [self.asks(), self.log()])
        return self.ask_on(card_id)[0]

    def turn_over(self):
        """For a turn with `finish`, which closes the reply before the turn ends."""
        self.assertTrue(wait_until(lambda: not self.store.driver.working(), 10))

    def settled(self):
        self.assertTrue(wait_until(lambda: not self.store.driver.kept["turns"] and not self.store.driver.kept["aside"], 10), self.store.driver.kept)


class WithdrawnTest(AsideTest):
    def test_a_note_on_the_card_withdraws_the_question(self):
        self.plan([{"say": "First."}, REMOVE], [{"say": "Left it."}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        note = self.note("Leave that")
        self.closed(first, note, ask)
        self.assertEqual(self.item(ask)["answer"], "Withdrawn, you wrote a note.")
        self.assertEqual([line["text"] for line in self.lines()][-2:], ["Withdrawn, you wrote a note.", "Left it."])
        self.assertEqual(self.prompts()[1], board_driver.PROMPT + " The person withdrew your earlier request, so leave it: rm -rf build")
        self.assertEqual((self.log("answer")[0]["result"], self.log("ran")), ({"outcome": {"outcome": "cancelled"}}, []))
        self.assertEqual((self.state(), len(self.log("arguments")), self.handed("Clean up"), self.handed("Leave that")), ("idle", 1, 1, 1))
        self.closed(self.note("And now?"))
        self.assertEqual(self.prompts()[2], board_driver.PROMPT)  # said once
        self.settled()

    def test_a_question_of_a_form_is_withdrawn_too(self):
        self.plan([{"form": COLOUR}], [{"say": "Fine."}])
        first = self.note("Paint it")
        ask, _ = self.the_ask("Bob asks: Which colour do you like?")
        note = self.note("No paint")
        self.closed(first, note, ask)
        self.assertEqual(self.log("answer")[0]["result"], {"action": "cancel"})
        self.assertTrue(self.prompts()[1].endswith("so leave it: Which colour do you like?"))

    def test_an_answer_at_the_same_moment_as_the_note_is_passed_on(self):
        self.plan([REMOVE, {"say": "Removed."}], [{"say": "Seen."}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        with self.store.lock:
            note = self.note("And look at this")
            self.answer_now(ask, "Allow once")
        self.closed(first, note, ask)
        self.assertEqual(([entry["command"] for entry in self.log("ran")], len(self.log("prompt"))), (["rm -rf build"], 2))
        self.assertEqual([line["text"] for line in self.lines()][-2:], ["Removed.", "Seen."])

    def answer_now(self, item_id, choice):
        self.store.driver.answer({"item": item_id, "choice": choice, "reply": ""})

    def test_an_answer_that_comes_while_the_board_ends_the_turn_keeps_it(self):
        self.plan([REMOVE, {"say": "Removed."}], [])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")

        def answer_now(session, turn):
            if self.item(ask)["status"] == "open":
                self.answer_now(ask, "Allow once")
            return True
        with mock.patch.object(board_aside, "wanted_elsewhere", answer_now):
            self.closed(first, ask)
        self.assertEqual((len(self.prompts()), len(self.log("ran"))), (1, 1))

    def test_an_answer_after_the_note_says_that_it_came_too_late(self):
        self.plan([REMOVE], [{"say": "Left it."}])
        self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Leave that"), ask)
        self.assertFalse(self.answer(ask, "Allow once"))
        self.assertEqual(self.log("ran"), [])

    def test_a_turn_that_works_is_not_ended(self):
        busy = {"send": {"sessionUpdate": "tool_call", "toolCallId": "long", "title": "make", "status": "in_progress", "rawInput": {"command": "make"}}}
        self.plan([busy, REMOVE, {"say": "Done with it."}])
        first = self.note("Go")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        note = self.note("One more thing")
        self.stays(lambda: not self.log("answer"))
        self.answer(ask, "Reject")
        self.closed(first, note)


class OtherCardTest(AsideTest):
    def test_another_card_goes_first_and_the_answer_goes_on_where_bob_stopped(self):
        self.plan([{"tool": "ls"}, {"send": {"sessionUpdate": "tool_call_update", "toolCallId": "t0", "status": "completed"}}, REMOVE], [{"say": "The second is done."}], [{"say": "I go on."}, {"until": "go"}, REMOVE, {"say": "Removed."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        second = self.note("Look at the second", card="second")
        self.closed(second)
        ask = self.set_aside()
        self.assertEqual((self.item(ask)["status"], self.item(first)["status"], self.state(), self.lines("second")[-1]["text"]), ("open", "answered", "you", "The second is done."))
        self.answer(ask, "Allow once")
        self.assertTrue(wait_until(lambda: self.state() == "running", 10))
        self.flag("go")
        self.closed(first, ask)
        self.settled()
        self.assertEqual(self.prompts()[2], "Your request was allowed: rm -rf build. Go on where you stopped. What the person wrote meanwhile, if anything, is in your context, from river-board.")
        self.assertEqual([entry["result"]["outcome"].get("optionId") for entry in self.log("answer")], [None, "allow"])
        self.assertEqual((len(self.asks("closed")), len(self.log("ran")), self.handed("Clean up")), (1, 1, 1))  # not asked twice, and not told twice
        line = self.lines()[-1]
        self.assertEqual((line["text"], line["cost"], line["ran"]["commands"], self.state()), ("Removed.", 0.1, ["ls"], "idle"))  # with what the turn that was ended cost

    def test_the_answer_counts_for_the_same_request_once(self):
        self.plan([REMOVE], [], [REMOVE, REMOVE, {"say": "Twice."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        self.answer(ask, "Allow once")
        self.assertTrue(wait_until(lambda: self.ask_on("card")[0] not in (None, ask), 10), self.log())
        again, item = self.ask_on("card")
        self.assertEqual((item["title"], len(self.log("ran"))), ("Bob asks: rm -rf build", 1))
        self.answer(again, "Reject")
        self.closed(first, again)

    def test_another_request_is_asked_as_before(self):
        for number, step in enumerate(({"permit": "rm -rf /"}, dict(REMOVE, call={"rawInput": {"command": "rm -rf build", "cwd": "/"}}))):
            with self.subTest(step):
                self.plan(*[[]] * len(self.log("prompt")), [REMOVE], [], [step, {"say": "Ok."}])
                first, ran = self.note("Clean up"), len(self.log("ran"))
                self.assertTrue(wait_until(lambda: self.asks(), 10))
                self.closed(self.note("Look", card="second"))
                ask = self.set_aside()
                self.answer(ask, "Always allow")
                self.assertTrue(wait_until(lambda: self.ask_on("card")[0] not in (None, ask), 10), self.log())
                self.assertEqual(len(self.log("ran")), ran)
                self.answer(self.ask_on("card")[0], "Reject")
                self.closed(first)

    def test_always_allow_takes_the_new_requests_own_option(self):
        renamed = [("x1", "Allow once", "allow_once"), ("allow_forever", "Always", "allow_always"), ("x3", "Reject", "reject_once")]
        two = renamed[:2] + [("other", "Always in this folder", "allow_always")] + renamed[2:]
        for options, taken in ((renamed, "allow_forever"), (two, "x1"), ([one for one in renamed if one[2] != "allow_always"], "x1")):
            with self.subTest(taken):
                self.plan(*[[]] * len(self.log("prompt")), [REMOVE], [], [dict(REMOVE, options=options), {"say": "Ok."}])
                first = self.note("Clean up")
                self.assertTrue(wait_until(lambda: self.asks(), 10))
                self.closed(self.note("Look", card="second"))
                ask = self.set_aside()
                self.answer(ask, "Always allow")
                self.closed(first, ask)
                self.assertEqual(self.log("answer")[-1]["result"]["outcome"]["optionId"], taken)

    def test_a_rejection_and_the_answer_to_a_form_are_told(self):
        self.plan([REMOVE], [], [{"say": "Without it."}], [{"form": COLOUR}], [], [{"say": "Blue it is."}])
        for number, (title, press, told) in enumerate((("rm -rf build", ("Reject",), "Your request was rejected: rm -rf build. Do not do that, and go on without it."),
                                                       ("Which colour do you like?", ("blue", "a dark one"), "Your question was answered. You asked: Which colour do you like? The answer: blue: a dark one. Go on where you stopped."))):
            first = self.note("Go")
            self.the_ask("Bob asks: " + title)
            self.closed(self.note("Look", card="second"))
            ask = self.set_aside()
            self.answer(ask, *press)
            self.closed(first, ask)
            self.assertTrue(self.prompts()[-1].startswith(told), self.prompts()[-1])

    def test_words_on_a_permission_open_it_again_and_nothing_runs(self):
        self.plan([REMOVE], [])
        self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        self.reply(ask, choice="Allow once", text="but only the old ones")
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "open" and "only the old ones" in self.item(ask).get("answer", ""), 10))
        self.assertEqual(len(self.log("prompt")), 2)

    def test_a_note_on_the_card_of_a_question_set_aside_withdraws_it(self):
        self.plan([REMOVE], [], [{"say": "Left it."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        note = self.note("Leave that")
        self.closed(first, note, ask)
        self.assertTrue(self.prompts()[2].endswith("The person withdrew your earlier request, so leave it: rm -rf build"))
        self.assertEqual((self.lines()[-1]["text"], self.state()), ("Left it.", "idle"))
        self.settled()

    def test_three_cards_and_an_answer_that_waits_for_its_turn(self):
        self.plan([REMOVE], [{"permit": "make"}], [{"permit": "ls /"}], [REMOVE, {"say": "One."}], [{"permit": "make"}, {"say": "Two."}], [{"permit": "ls /"}, {"say": "Three."}])
        cards, notes, asks = ("card", "second", "third"), [], []
        for number, card_id in enumerate(cards):
            notes.append(self.note("Go " + card_id, card=card_id))
            self.assertTrue(wait_until(lambda: self.ask_on(card_id)[0], 10), self.log())
            asks.append(self.ask_on(card_id)[0])
            for before in cards[:number]:
                self.set_aside(before)
        self.answer(asks[0], "Allow once")  # while Bob waits on the third
        self.closed(notes[0], asks[0])
        self.set_aside("third")
        self.answer(asks[1], "Allow once")
        self.answer(asks[2], "Allow once")
        self.closed(*notes, *asks, seconds=20)
        self.settled()
        self.assertEqual([self.lines(card_id)[-1]["text"] for card_id in cards], ["One.", "Two.", "Three."])
        self.assertEqual(([entry["command"] for entry in self.log("ran")], len(self.log("prompt"))), (["rm -rf build", "make", "ls /"], 6))

    def test_a_turn_for_two_cards_does_not_hold_up_the_second(self):
        tool = [{"tool": "make second"}, {"send": {"sessionUpdate": "tool_call_update", "toolCallId": "t0", "status": "completed"}}]
        self.plan(tool + [REMOVE], [{"say": "a"}, {"sleep": 0.5}, {"board": ["finish", "second", "--text", "All done"]}, {"say": "The second is done."}], [REMOVE, {"say": "Removed."}])
        with mock.patch.object(board_driver, "SETTLE_SECONDS", 1):
            first, second = self.note("Clean up"), self.note("Do the second", card="second")
            self.closed(second)
            self.turn_over()
        self.assertEqual((self.log("board")[0]["code"], self.state("second"), self.lines("second")[-1]["text"]), (0, "you", "Finished: All done"))
        self.assertIn("What you did of it already, do not do again", self.prompts()[1])
        ask = self.set_aside()
        self.answer(ask, "Allow once")
        self.closed(first, ask)
        self.assertEqual((self.handed("Clean up"), self.handed("Do the second"), len(self.prompts())), (1, 2, 3))
        self.assertNotIn("do not do again", self.prompts()[2])

    def test_a_full_hour_ends_no_turn(self):
        self.put("meta", "settings", "update", turnsPerHour=1)
        self.plan([REMOVE, {"say": "Removed."}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        self.note("Look", card="second")
        self.stays(lambda: not self.log("answer"))
        self.answer(ask, "Allow once")
        self.closed(first)

    def test_of_two_options_of_a_kind_the_one_pressed_counts(self):
        options = [("a", "Allow once", "allow_once"), ("w", "Always allow every rm", "allow_always"), ("n", "Always allow this command", "allow_always"), ("r", "Reject", "reject_once")]
        self.plan([dict(REMOVE, options=options)], [], [dict(REMOVE, options=options), {"say": "Ok."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        self.answer(ask, "Always allow this command")
        self.closed(first, ask)
        self.assertEqual(self.log("answer")[-1]["result"]["outcome"]["optionId"], "n")

    def test_the_card_keeps_the_state_it_had(self):
        finish = [{"say": "a"}, {"sleep": 0.5}, {"board": ["finish", "card", "--text", "Fine"]}]
        for state, steps in (("done", []), ("you", finish)):
            with self.subTest(state):
                self.put("streams", "card", "update", state="done" if state == "done" else "idle")
                self.plan(*[[]] * len(self.log("prompt")), steps + [REMOVE], [], [REMOVE, {"say": "Removed."}])
                first = self.note("One more")
                self.closed(self.note("Look", card="second")) if self.ask_waits() else None
                ask = self.set_aside()
                self.answer(ask, "Allow once")
                self.closed(first, ask)
                self.settled()
                self.assertEqual(self.state(), state)
        self.assertEqual([doc["data"]["status"] for doc in self.store.listing("items") if doc["data"].get("finish")], ["open"])

    def ask_waits(self):
        self.assertTrue(wait_until(lambda: self.ask_on("card")[1] and not self.ask_on("card")[1].get("finish"), 10), self.log())
        return True

    def test_one_card_alone_keeps_its_turn(self):
        self.plan([REMOVE, {"say": "Removed."}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        self.note("Not Bob's", card="other")
        self.stays(lambda: not self.log("answer"))
        self.answer(ask, "Allow once")
        self.closed(first)
        self.assertEqual(len(self.log("prompt")), 1)

    def test_an_agent_that_does_not_end_the_turn_is_stopped(self):
        self.plan([REMOVE, {"sleep": 30}], [{"say": "The second."}])
        with mock.patch.multiple(board_aside, CANCEL_SECONDS=0.5), mock.patch("acp_client.STOP_SECONDS", 0.5):
            self.note("Clean up")
            self.the_ask("Bob asks: rm -rf build")
            self.closed(self.note("Look", card="second"), seconds=20)
        self.assertEqual(len(self.log("arguments")), 2)
        self.set_aside()


class TakenBackTest(AsideTest):
    """An answer that counts no more when Bob gets to it."""

    def aside(self, *plans):
        """Bob's question on W1, set aside for W3. Gives (the note on W1, the ask)."""
        self.plan([REMOVE], *plans)
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.second = self.note("Look", card="second")
        return first, self.set_aside()

    def test_a_note_after_the_press_takes_it_back(self):
        first, ask = self.aside([{"say": "I look."}, {"until": "go"}], [{"say": "Left it."}])
        self.assertTrue(wait_until(lambda: len(self.log("prompt")) == 2, 10))
        self.answer(ask, "Allow once")
        time.sleep(0.05)
        note = self.note("No, stop. Do not remove anything")
        self.flag("go")
        self.closed(first, note, ask, self.second)
        self.assertEqual((self.log("ran"), self.item(ask)["answer"]), ([], "Withdrawn, you wrote a note."))
        self.assertTrue(self.prompts()[2].endswith("so leave it: rm -rf build"))
        self.assertNotIn("allowed", self.prompts()[2])

    def test_a_note_while_bob_goes_on_takes_it_back_too(self):
        first, ask = self.aside([], [{"say": "I go on."}, {"until": "go"}, REMOVE], [{"say": "Left it."}])
        self.closed(self.second)
        self.answer(ask, "Allow once")
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed", 10))
        note = self.note("No, stop")
        self.assertTrue(wait_until(lambda: len(self.log("prompt")) == 3, 5))
        self.flag("go")
        self.closed(first, note)
        self.assertEqual((self.log("ran"), self.asks()), ([], []))

    def test_a_note_that_comes_while_the_turn_for_the_answer_starts_stops_it(self):
        first, ask = self.aside([], [{"say": "Left it."}])
        self.closed(self.second)
        share, notes = self.store.driver.share, []

        def share_then_note(adapter, waiting):
            if not notes:
                time.sleep(0.01)
                notes.append(self.note("No, stop"))
            return share(adapter, waiting)
        with mock.patch.object(self.store.driver, "share", share_then_note):
            self.answer(ask, "Allow once")
            self.closed(first, ask)
        self.closed(*notes)
        self.assertEqual(([text for text in self.prompts() if "allowed" in text], len(self.prompts()), len(self.store.driver.recent_turns())), ([], 3, 3))

    def test_words_beside_the_press_that_come_just_before_the_turn_count(self):
        first, ask = self.aside([], [])
        self.closed(self.second)
        with mock.patch.object(board_driver, "SETTLE_SECONDS", 1.5):
            look = self.note("Look again", card="second")
            time.sleep(0.6)
            self.phone(ask, "A", "but only the old ones")
            self.closed(look)
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "open" and "only the old ones" in self.item(ask).get("answer", ""), 10))
        self.assertEqual(([text for text in self.prompts() if "allowed" in text], self.log("ran")), ([], []))

    def test_a_note_on_the_questions_card_that_another_cards_turn_takes_withdraws_it(self):
        for wait in (0.6, 0):  # before the turn is chosen, and when its hook hands the note over
            with self.subTest(wait):
                self.plan(*[[]] * len(self.log("prompt")), [REMOVE], [], [{"say": "Both."}], [{"say": "Next."}])
                first = self.note("Clean up")
                self.assertTrue(wait_until(lambda: self.ask_on("card")[0], 10))
                self.closed(self.note("Look", card="second"))
                ask, leave, share = self.set_aside(), [], self.store.driver.share

                def share_then_note(adapter, waiting):
                    if not wait and not leave:
                        leave.append(self.note("Leave that"))
                    return share(adapter, waiting)
                with mock.patch.object(board_driver, "SETTLE_SECONDS", 1.5), mock.patch.object(self.store.driver, "share", share_then_note):
                    look = self.note("Look again", card="second")
                    time.sleep(0.6)
                    if wait:
                        leave.append(self.note("Leave that"))
                    self.closed(look, first, ask, *leave)
                self.settled()
                self.assertEqual((self.item(ask)["answer"], self.state()), ("Withdrawn, you wrote a note.", "idle"))
                self.closed(self.note("Next"))
                # Bob is told in the turn that takes the note, or in the next one when the prompt was on its way.
                self.assertEqual(["The person withdrew" in text for text in self.prompts()[-2:]], [True, False] if wait else [False, True])

    def test_the_answer_to_another_ask_on_the_card_is_no_note(self):
        self.put("items", "q", stream="card", kind="question", askedBy="claude", title="Which repo?", status="open", order=1)
        self.plan([REMOVE, {"say": "Removed."}], [{"say": "The first."}])
        first = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        self.reply("q", text="the first")
        self.stays(lambda: self.item(ask)["status"] == "open")
        self.answer(ask, "Allow once")
        self.closed(first, "q")
        self.assertEqual(len(self.log("ran")), 1)

    GONE = {"error": {"code": -32603, "message": "gone"}}

    def test_leave_it_on_another_cards_hold_counts_while_an_answer_waits(self):
        first, ask = self.aside([{"say": "Hm"}, self.GONE], [REMOVE, {"say": "Removed."}])
        self.assertTrue(wait_until(lambda: self.ask_on("second")[0], 10))
        hold = self.ask_on("second")[0]
        self.answer(ask, "Allow once")
        self.answer(hold, "Leave it")
        self.closed(first, ask, self.second, hold)
        self.assertEqual((self.handed("Look"), len(self.log("ran"))), (1, 1))

    def test_leave_it_on_the_hold_of_the_answer_frees_the_card(self):
        first, ask = self.aside([], [self.GONE])
        self.closed(self.second)
        self.answer(ask, "Allow once")
        self.assertTrue(wait_until(lambda: self.ask_on("card")[0] not in (None, ask), 10))
        self.answer(self.ask_on("card")[0], "Leave it")
        self.closed(first, ask)
        self.settled()
        self.assertTrue(wait_until(lambda: self.state() == "idle", 5), self.state())

    def test_an_answer_that_bob_dies_on_does_not_vanish(self):
        finish = [{"say": "a"}, {"sleep": 0.5}, {"board": ["finish", "card", "--text", "Fine"]}]
        self.plan(finish + [REMOVE], [], [{"say": "I go on."}, {"die": True}])
        self.note("Clean up")
        self.assertTrue(wait_until(lambda: self.asks(), 10))
        self.closed(self.note("Look", card="second"))
        self.answer(self.set_aside(), "Allow once")
        self.assertTrue(wait_until(lambda: self.lines()[-1]["text"] == "Bob stopped before it went on with your answer. To have it go on, write a note.", 10), self.lines())

    def test_a_tool_of_another_kind_that_runs_is_work_too(self):
        run = {"sessionUpdate": "tool_call", "toolCallId": "m", "title": "fetch", "kind": "other", "status": "in_progress", "rawInput": {"url": "x"}}
        self.plan([{"send": run}, REMOVE, {"say": "Done."}], [])
        first = self.note("Go")
        ask, _ = self.the_ask("Bob asks: rm -rf build")
        self.note("Look", card="second")
        self.stays(lambda: not self.log("answer"))
        self.answer(ask, "Reject")
        self.closed(first)


class RestartTest(AsideTest):
    def restart(self):
        self.stop_board(self.server)
        self.open_board()

    def test_a_question_set_aside_outlives_the_server(self):
        self.plan([REMOVE], [], [REMOVE, {"say": "Removed."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        self.restart()
        self.stays(lambda: len(self.log("prompt")) == 2 and self.item(ask)["status"] == "open")
        self.answer(ask, "Allow once")
        self.closed(first, ask)
        self.settled()
        self.assertEqual((len(self.log("prompt")), len(self.log("ran")), self.handed("Clean up")), (3, 1, 1))

    def test_an_answer_given_just_before_the_server_ends_starts_its_turn_after_it(self):
        self.plan([REMOVE], [], [REMOVE, {"say": "Removed."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        with self.store.lock:
            self.store.driver.answer({"item": ask, "choice": "Allow once", "reply": ""})
            self.restart()
        self.closed(first, ask, seconds=20)
        self.assertEqual((len(self.log("prompt")), len(self.log("ran"))), (3, 1))

    def test_a_note_written_just_before_the_server_ends_withdraws_after_it(self):
        self.plan([REMOVE], [], [{"say": "Left it."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        with self.store.lock:
            note = self.note("Leave that")
            self.restart()
        self.closed(first, note, ask, seconds=20)
        self.assertTrue(self.prompts()[-1].endswith("so leave it: rm -rf build"))
        self.assertEqual(self.handed("Leave that"), 1)

    def test_a_server_that_ends_in_the_turn_that_goes_on_loses_nothing(self):
        self.plan([REMOVE], [], [{"say": "Going on."}, {"until": "go"}], [{"say": "Again."}])
        first = self.note("Clean up")
        self.the_ask("Bob asks: rm -rf build")
        self.closed(self.note("Look", card="second"))
        ask = self.set_aside()
        self.answer(ask, "Allow once")
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed", 10))
        self.restart()
        self.flag("go")
        self.closed(first, seconds=20)
        self.assertEqual((self.prompts()[3], self.lines()[-1]["text"]), (board_driver.PROMPT_AGAIN, "Again."))


class FinishTest(AsideTest):
    FINISH = {"board": ["finish", "card", "--text", "All repos are fine"]}

    def test_finish_counts_the_reply_the_turn_answers(self):
        self.plan([self.FINISH, {"say": "Finished."}])
        note = self.note("Mark this card done")
        self.closed(note)
        self.turn_over()
        self.assertEqual([(entry["code"], entry["error"]) for entry in self.log("board")], [(0, "")])
        finished = [doc["data"] for doc in self.store.listing("items") if doc["data"].get("finish")]
        self.assertEqual([(item["title"], item["status"]) for item in finished], [("Finished: All repos are fine", "open")])
        self.assertEqual((self.state(), len(self.log("prompt"))), ("you", 1))

    def test_finish_after_the_first_sign_of_work_too(self):
        self.plan([{"say": "I look."}, {"sleep": 1}, self.FINISH, {"say": "Finished."}])
        self.closed(self.note("Mark this card done"))
        self.turn_over()
        self.assertEqual((self.log("board")[0]["code"], self.state()), (0, "you"))

    def test_done_on_the_persons_word_in_one_turn(self):
        self.plan([{"board": ["update", "streams", "card", "--data", '{"state": "done"}', "--person-said-so"]}, {"say": "Done."}])
        self.closed(self.note("Mark this card done"))
        self.turn_over()
        self.assertEqual((self.state(), self.log("board")[0]["code"], len(self.log("prompt"))), ("done", 0, 1))
        self.assertIn("--person-said-so", self.log("prompt")[0]["context"])

    def test_what_the_turn_does_not_answer_is_refused_as_before(self):
        self.plan([{"until": "go"}, self.FINISH], [])
        self.note("Look at it")
        self.assertTrue(wait_until(lambda: self.log("prompt"), 10))
        self.note("And one more")
        self.flag("go")
        self.assertTrue(wait_until(lambda: self.log("board"), 10))
        self.assertIn("has asks or replies that are not closed", self.log("board")[0]["error"])


class TodayTest(AsideTest):
    def test_the_day_of_the_report(self):
        """12-23, W73 and W87: a card that would not close, and a question that held up everything."""
        self.put("streams", "w73", title="The first", no=73, state="idle", owner="bob")
        self.put("streams", "w87", title="The repos", no=87, state="idle", owner="bob")
        self.plan([{"board": ["finish", "w73", "--text", "Everything asked is done"]}, {"say": "Closed."}], [{"permit": "git -C /repos fetch --all"}],
                  [{"board": ["update", "streams", "w73", "--data", '{"state": "done"}', "--person-said-so"]}, {"say": "It is closed."}], [{"say": "I stopped."}])
        first = self.note("Mark this card done", card="w73")
        self.closed(first)
        self.turn_over()
        self.assertEqual((self.log("board")[0]["code"], self.state("w73")), (0, "you"))
        repos = self.note("check all repos", card="w87")
        self.assertTrue(wait_until(lambda: self.ask_on("w87")[0], 10))
        close = self.note("close it", card="w73")
        self.closed(close)
        self.assertEqual((self.log("board")[1]["code"], self.state("w73"), self.item(self.set_aside("w87"))["status"]), (0, "done", "open"))
        cancel = self.note("Cancel my request for now", card="w87")
        self.closed(repos, cancel)
        self.settled()
        self.assertEqual((self.asks(), self.lines("w87")[-1]["text"], self.state("w87"), len(self.log("prompt"))), ([], "I stopped.", "idle", 4))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class AsidePageTest(unittest.TestCase):
    def test_the_cards_say_what_bob_does_elsewhere(self):
        at = "2026-12-01T10:00:00Z"
        note = lambda item_id, card_id, **more: dict({"id": item_id, "stream": card_id, "kind": "question", "askedBy": "you", "title": "Go", "reply": "Go", "status": "answered", "order": 1, "n": 1, "repliedAt": at}, **more)
        line = lambda item_id, card_id: {"id": "t" + item_id, "stream": card_id, "item": item_id, "who": "you", "kind": "note", "text": "Go", "at": at}
        ask = {"id": "a", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Bob asks: make", "status": "open", "order": 2, "n": 2, "options": ["Allow once", "Reject"],
               "blocks": [{"t": "code", "v": "make"}], "drive": {"session": "bob", "state": "idle", "permission": True, "since": "", "aside": True}}
        for running, seen, waits, aside in ((["w2"], "Bob waits for your answer: W1-D2 Bob asks: make.", "Waits: Bob works on W2", "Bob waits here for your answer and works on W2 meanwhile."),
                                            ([], "Bob waits for your answer: W1-D2 Bob asks: make.", "The board starts Bob.", "Bob waits here for your answer.")):
            fixture = {"docs": {"streams": [card(name, n, "idle", owner="bob") for name, n in (("w1", 1), ("w2", 2), ("w3", 3))], "meta": [],
                                "items": [note("i1", "w1", seenAt=at), note("i2", "w2", seenAt=at), note("i3", "w3"), ask], "talk": [line("i1", "w1"), line("i2", "w2"), line("i3", "w3")]},
                       "listening": {"sessions": [], "home": "bob", "records": RECORDS, "drivable": {"bob": dict(BOB, problem="", about="")},
                                     "drive": {"bob": {"state": "running" if running else "waiting", "line": "", "cards": running}}}}
            result = probe_in_frame(self, 1280, fixture, """
const row = async (id) => { expanded[id] = true; tabs[id] = "talk"; render(); await wait(30); return byId("talk-" + id).querySelector(".row").textContent; };
const rows = [await row("w1"), await row("w2"), await row("w3")]; const link = byId("talk-w3").querySelector(".famlink"); if (link) link.click(); await wait(50);
tabs.w1 = "needs"; expanded.w1 = true; render(); await wait(30);
finish({ rows, ask: byId("src-w1-ia").textContent, link: !!link });
""", ["--virtual-time-budget=20000"])
            self.assertEqual(result["rows"], [seen, "Bob is working on this." if running else "Bob has read this.", waits])
            self.assertIn(aside, result["ask"])
            self.assertEqual(result["link"], bool(running))


if __name__ == "__main__":
    unittest.main()
