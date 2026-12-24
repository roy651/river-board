"""Tests of "Antigravity works without asking" (board_allow.py, 0.49.1): what the board allows by itself and what it still asks, what is
written down of it, whose the switch is, and its place in the settings menu. With the stand-in fake_agy.py. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_agy_alone_0491.py
"""

import json
import unittest
from unittest import mock

import test_antigravity_0490
import test_antigravity_page_0490
import test_watch
from test_board import CHROME, wait_until
from test_driver_0420 import after
from test_layout_0380 import probe_in_frame
import agent_antigravity
import agent_bob
import board_allow
import board_alone
import board_aside
import board_driver
import board_hooks

ALICE = {"member": "alice", "name": "Alice"}
SAY_MORE = "To say more to Antigravity, write a note on the card."
ALLOW, DENY = {"optionId": "allow", "name": "Allow", "kind": "allow_once"}, {"optionId": "deny", "name": "Deny", "kind": "reject_once"}
ALWAYS = {"optionId": "always", "name": "Always allow", "kind": "allow_always"}


class AloneTest(test_antigravity_0490.AntigravityTest):
    """W3 (`agy`) and W4 (`agy2`) of the session antigravity, with both switches on."""

    def setUp(self):
        super().setUp()
        self.alone(True)

    def alone(self, on):
        self.put("meta", "settings", "update", antigravityWithoutAsking=on)

    def alices_line(self, card="agy"):
        self.put("talk", "alices-" + card, stream=card, who="team", kind="reply", by=ALICE, text="Run it", at=after(0))

    def flag(self, name):
        (self.fake / name).touch()

    def commands(self):
        """The commands the stand-in ran after an Allow."""
        return [entry["command"] for entry in self.heard("ran")]

    def answers(self):
        return [entry["result"]["outcome"].get("optionId") for entry in self.heard("answer") if "outcome" in (entry["result"] or {})]

    def before_the_second(self, act):
        """A turn with the commands one and two. `act` runs after one was allowed and before two is asked for. Gives the note."""
        self.script([{"permit": "one"}, {"permit": "two", "after": "go"}, {"say": "Done."}])
        note = self.write("Do both")
        self.assertTrue(wait_until(lambda: self.commands() == ["one"], 10), self.heard())
        act()
        self.flag("go")
        return note

    def asked_for_two(self, note, choice="Allow"):
        """Two came to the card as an ask, and the turn ends after the person's answer. Gives the ask."""
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], self.commands()), ("Antigravity asks: two", ["one"]))
        self.answer(ask, choice)
        self.closed(note, ask)
        return item


class AllowTest(AloneTest):
    def test_the_board_allows_each_request_once_and_writes_it_down(self):
        self.script([{"permit": "ls"}, {"tool": "pwd"}, {"permit": "make TOKEN=hunter2"}, {"say": "Done."}], [{"say": "Nothing ran."}])
        self.closed(self.write("Go"))
        self.assertEqual((self.answers(), self.commands()), (["allow", "allow"], ["ls", "make TOKEN=hunter2"]))
        self.assertEqual([doc for doc in self.store.listing("items") if doc["data"].get("drive")], [])  # no ask, not even for a moment
        line = self.lines("agy")[-1]
        self.assertEqual((line["text"], line["ran"]), ("Done.", {"n": 3, "commands": ["ls", "pwd", "make " + board_alone.NOT_SHOWN]}))
        self.closed(self.write("Again"))
        self.assertNotIn("ran", self.lines("agy")[-1])

    def test_the_conversation_stays_in_the_mode_that_asks(self):
        self.closed(self.write("Go"))
        self.assertEqual([entry["mode"] for entry in self.heard("prompt")], ["default"])
        self.assertEqual([entry["given"] for entry in self.heard("arguments") if entry["given"] != ["--version"]], [["acp"]])

    def test_without_the_switch_it_asks(self):
        self.alone(False)
        self.script([{"permit": "ls"}])
        note = self.write("Go")
        (ask, item), = self.open_asks()
        self.assertEqual([block["v"] for block in item["blocks"][2:]], [agent_antigravity.DRIVE_WHY, SAY_MORE])
        self.answer(ask, "Allow")
        self.closed(note, ask)

    def test_a_change_to_a_file_is_allowed_too(self):
        call = {"kind": "edit", "title": "File a.txt", "name": "write_file", "args": {"Path": "/tmp/a.txt"}, "rawInput": {"Path": "/tmp/a.txt", "Content": "hello"},
                "locations": [{"path": "/tmp/a.txt"}], "content": [{"type": "diff", "path": "/tmp/a.txt", "newText": "hello"}]}
        self.script([{"permit": "File a.txt", "call": call}, {"say": "Written."}])
        self.closed(self.write("Go"))
        self.assertEqual((self.answers(), self.lines("agy")[-1]["text"]), (["allow"], "Written."))
        self.assertEqual(self.lines("agy")[-1]["ran"], {"n": 1, "commands": ["changed /tmp/a.txt"], "others": 1})

    def test_a_question_of_its_own_always_comes_to_the_card(self):
        self.script([{"permit": "ls"}, {"form": test_antigravity_0490.ONE}, {"say": "Tea."}])
        note = self.write("Go")
        (ask, item), = self.open_asks()
        self.assertEqual(item["title"], "Antigravity asks: Tea or coffee?")
        self.stays(lambda: len(self.heard("answer")) == 1, 0.5)
        self.answer(ask, "Tea")
        self.closed(note, ask)

    def test_a_stop_after_an_allow_says_that_it_may_have_run(self):
        self.script([{"permit": "make", "dies": True}])
        self.write("Go")
        (_, item), = self.open_asks()
        self.assertIn("after it had started: make. That may have run", item["blocks"][0]["v"])
        self.assertEqual([line["ran"]["commands"] for line in self.lines("agy") if "ran" in line], [["make"]])

    def test_the_window_says_that_the_board_answered(self):
        self.script([{"permit": "ls"}, {"permit": "odd", "request": {"options": [ALWAYS, DENY]}}, {"say": "Done."}])
        window = test_watch.Window(self.server.server_port, session="antigravity")
        self.addCleanup(window.close)
        note = self.write("Go")
        self.answer(self.open_asks()[0][0], "Deny")
        self.closed(note)
        self.assertTrue(wait_until(lambda: len(window.shown("ask")) == 2 and window.shown("end"), 10), window.entries)
        self.assertEqual([(entry["text"], entry["answer"], entry.get("byBoard", False)) for entry in window.shown("ask")], [("ls", "Allow", True), ("odd", "Deny", False)])


class StillAskedTest(AloneTest):
    def test_the_switch_is_read_again_at_each_request(self):
        note = self.before_the_second(lambda: self.alone(False))
        item = self.asked_for_two(note)
        self.assertEqual(item["blocks"][2]["v"], agent_antigravity.DRIVE_WHY)
        self.assertEqual(self.lines("agy")[-1]["ran"], {"n": 1, "commands": ["one"]})  # two is the person's

    def test_turned_on_it_counts_from_the_next_turn(self):
        self.alone(False)
        self.script([{"permit": "one"}, {"permit": "two", "after": "go"}], [{"permit": "three"}])
        note = self.write("Do both")
        self.answer(self.open_asks()[0][0], "Allow")
        self.assertTrue(wait_until(lambda: self.commands() == ["one"], 10))
        self.alone(True)
        self.flag("go")
        self.asked_for_two(note)
        self.closed(self.write("Next"))
        self.assertEqual(self.commands(), ["one", "two", "three"])

    def test_a_teammates_text_that_comes_during_the_turn_makes_the_next_request_an_ask(self):
        item = self.asked_for_two(self.before_the_second(self.alices_line))
        self.assertEqual(item["drive"]["since"], "this card has a text from Alice")

    def test_so_does_one_on_another_card_of_the_turn(self):
        self.script([{"permit": "one"}, {"permit": "two", "after": "go"}, {"say": "Done."}])
        with self.store.lock:
            notes = self.write("Do both"), self.write("And this", card="agy2")
        self.assertTrue(wait_until(lambda: self.commands() == ["one"], 10), self.heard())
        self.alices_line("agy2")
        self.flag("go")
        (ask, item), = self.open_asks()
        self.assertEqual((item["stream"], item["drive"]["since"]), ("agy", "another card of this turn has a text from a teammate"))
        self.answer(ask, "Allow")
        self.closed(*notes, ask)

    def test_a_card_with_a_teammates_text_gets_a_turn_that_asks(self):
        self.alices_line("agy2")
        self.script([{"permit": "free"}, {"say": "Free."}], [{"permit": "theirs"}, {"say": "Asked."}])
        with self.store.lock:
            notes = self.write("Do what Alice says", card="agy2"), self.write("Mine")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], item["stream"], item["drive"]["since"]), ("Antigravity asks: theirs", "agy2", "this card has a text from Alice"))
        self.assertNotIn("Do what Alice says", self.heard("prompt")[0]["context"])  # its hook kept that note for the turn that asks
        self.answer(ask, "Allow")
        self.closed(*notes, ask)
        self.assertEqual(self.commands(), ["free", "theirs"])

    def test_after_a_no_the_rest_of_the_turn_asks(self):
        self.script([{"permit": "odd", "request": {"options": [ALLOW, dict(ALLOW, optionId="more"), DENY]}}], [{"permit": "another way"}, {"say": "Without it."}], [{"permit": "next"}])
        note = self.write("Go")
        self.answer(self.open_asks()[0][0], "Deny")
        self.assertTrue(wait_until(lambda: [item["title"] for _, item in self.asks()] == ["Antigravity asks: another way"], 10), self.heard())
        (ask, item), = self.asks()
        self.assertEqual(item["blocks"][2]["v"], agent_antigravity.DRIVE_WHY_ALONE)
        self.answer(ask, "Allow")
        self.closed(note)
        self.closed(self.write("Next"))
        self.assertEqual(self.commands(), ["another way", "next"])

    def test_a_card_marked_done_allows_nothing_more(self):
        """The driver looks for that before it hears the agent. This is the moment after that look."""
        session = board_driver.Session(self.store.driver, "antigravity", agent_antigravity)
        session.alone, session.client = True, mock.Mock()
        turn = board_driver.Turn("s", [({"id": "agy"}, {})])
        call = {"toolCallId": "c", "kind": "execute", "rawInput": {"CommandLine": "ls"}}
        params = {"sessionId": "s", "toolCall": call, "options": [ALLOW, DENY]}
        allowed = lambda: board_allow.allow(session, turn, {"id": "1", "method": "session/request_permission", "params": params}, params, call)
        self.assertTrue(allowed())
        self.assertEqual(turn.ran(), ["ls"])  # also of an agent that did not say yet that it runs
        self.put("streams", "agy", "update", state="done", doneAt=after(1))
        self.assertFalse(allowed())
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "agy"}])
        self.assertFalse(allowed())
        self.assertEqual(session.client.answer.call_count, 1)


TWICE = {"options": [ALLOW, dict(ALLOW, optionId="more"), DENY]}   # the board does not know which one, so it asks


class NoHoldsTest(AloneTest):
    """A no of the person, and an Allow they took back, holds until they say otherwise: over a turn that is cut, set aside or put back."""

    def asked(self, title):
        """Waits for the one open ask. Gives its id."""
        self.assertTrue(wait_until(lambda: [item["title"] for _, item in self.asks()] == ["Antigravity asks: " + title], 15), [[item["title"] for _, item in self.asks()], self.heard()])
        return self.asks()[0][0]

    def aside(self, item_id):
        self.assertTrue(wait_until(lambda: self.item(item_id)["drive"].get("aside"), 10), self.heard())

    def answer_changed_in_time(self, change):
        """An answer that was Allow when the prompt was made, and that `change` changes before the agent works."""
        real, changed = board_aside.take_up, []

        def take_up(session, turn, given):
            if turn.resumed and not changed:
                changed.append(change())
            return real(session, turn, given)
        return mock.patch.object(board_aside, "take_up", take_up)

    def test_after_the_agent_died(self):
        self.script([{"permit": "a", "request": TWICE}], [{"die": True}], [{"permit": "another way"}, {"say": "Done."}], [{"permit": "free"}])
        note = self.write("Go")
        self.answer(self.asked("a"), "Deny")
        ask = self.asked("another way")
        self.answer(ask, "Allow")
        self.closed(note, ask)
        self.assertTrue(wait_until(lambda: self.store.driver.kept["careful"] == {"antigravity": []}, 5))  # that turn came to its end
        self.closed(self.write("Next"))
        self.assertEqual(self.commands(), ["another way", "free"])

    def test_after_the_server_stopped(self):
        self.script([{"permit": "a", "request": TWICE}], [{"until": "never"}], [{"permit": "another way"}])
        note = self.write("Go")
        self.answer(self.asked("a"), "Deny")
        self.assertTrue(wait_until(lambda: len(self.heard("prompt")) == 2, 10))
        self.stop_board(self.server)
        self.open_board()
        ask = self.asked("another way")
        self.answer(ask, "Allow")
        self.closed(note, ask)

    def test_after_a_question_was_set_aside(self):
        self.script([{"permit": "a", "request": TWICE}], [{"permit": "b"}], [{"permit": "other"}], [{"permit": "b"}, {"permit": "another way"}, {"say": "Done."}])
        note = self.write("Go")
        self.answer(self.asked("a"), "Deny")
        ask = self.asked("b")
        self.closed(self.write("Something else", card="agy2"))  # in a turn of its own, which had no no
        self.aside(ask)
        self.assertEqual(self.commands(), ["other"])
        self.answer(ask, "Allow")
        last = self.asked("another way")
        self.answer(last, "Allow")
        self.closed(note, ask, last)
        self.assertEqual(self.commands(), ["other", "b", "another way"])

    def test_after_one_of_two_questions_was_gone_on_with(self):
        self.script([{"permit": "a", "request": TWICE}], [{"permit": "b", "beside": "c"}], [{"permit": "other"}], [{"say": "One."}], [{"permit": "another way"}])
        note = self.write("Go")
        self.answer(self.asked("a"), "Deny")
        questions = {item["title"][-1]: item_id for item_id, item in self.open_asks(2)}
        self.closed(self.write("Something else", card="agy2"))
        self.aside(questions["b"])
        self.answer(questions["b"], "Allow")
        self.assertTrue(wait_until(lambda: self.lines("agy")[-1]["text"] == "One.", 10), self.heard())
        self.answer(questions["c"], "Allow")
        last = self.asked("another way")
        self.answer(last, "Allow")
        self.closed(note, last)

    def test_a_turn_that_is_told_of_the_no_asks_also_on_another_card(self):
        with self.store.lock:
            self.store.driver.kept["tell"]["antigravity"] = [board_hooks.SAID_NO + "The person said no."]  # as go_on_later leaves it
        self.script([{"permit": "another way"}])
        note = self.write("Go on", card="agy2")
        ask = self.asked("another way")
        self.answer(ask, "Allow")
        self.closed(note, ask)

    def test_after_the_turn_was_put_back(self):
        """Another program opened the conversation when the no was given: what the turn had waits for the next one."""
        self.script([{"permit": "a", "request": TWICE}], [{"permit": "another way"}])
        note, elsewhere = self.write("Go"), board_driver.Session.open_elsewhere
        ask, once = self.asked("a"), []

        def opened(session, sid):  # true at the look before the prompt that tells of the no
            if session.now and session.now.refused and not once:
                once.append(True)
                return True
            return elsewhere(session, sid)
        with mock.patch.object(board_driver.Session, "open_elsewhere", opened):
            self.answer(ask, "Deny")
            last = self.asked("another way")
        self.assertEqual(once, [True])
        self.answer(last, "Allow")
        self.closed(note, last)

    def test_what_they_said_no_to_is_asked_in_a_later_turn_until_they_allow_it(self):
        words = lambda text: {"arguments": {"CommandLine": "make", "WaitMsBeforeAsync": 5000, "toolSummary": text}}  # differs each time, as with the real one
        self.script([{"permit": "make", "request": TWICE, **words("Build")}], [{"say": "Fine."}], [{"permit": "ls"}, {"permit": "make", **words("Build again")}], [{"permit": "make", **words("Once more")}])
        note = self.write("Go")
        self.answer(self.asked("make"), "Deny")
        self.closed(note)
        note = self.write("Next")
        ask = self.asked("make")
        self.assertEqual(self.commands(), ["ls"])  # only that request
        self.answer(ask, "Allow")
        self.closed(note, ask)
        self.closed(self.write("And again", card="agy2"))
        self.assertEqual(self.commands(), ["ls", "make", "make"])

    def test_a_question_that_is_still_open_is_not_allowed_on_another_card(self):
        self.script([{"permit": "make", "request": TWICE}], [{"permit": "ls"}, {"permit": "make"}, {"say": "Done."}], [{"say": "Made."}])
        first = self.write("Go")
        ask = self.asked("make")
        other = self.write("Something else", card="agy2")
        self.assertTrue(wait_until(lambda: len(self.asks()) == 2, 10), self.heard())
        self.assertEqual(self.commands(), ["ls"])
        second = next(item_id for item_id, item in self.asks() if item["stream"] == "agy2")
        self.answer(second, "Allow")
        self.closed(other, second)
        self.answer(ask, "Allow")
        self.closed(first, ask)

    def test_an_allow_taken_back_by_a_note_is_asked_again(self):
        self.script([{"permit": "make", "request": TWICE}], [{"say": "Other."}], [{"permit": "make", "after": "go"}], [{"permit": "make"}, {"say": "Done."}])
        first = self.write("Go")
        ask = self.asked("make")
        self.closed(self.write("Something else", card="agy2"))
        self.aside(ask)
        self.answer(ask, "Allow")
        self.assertTrue(wait_until(lambda: len(self.heard("prompt")) == 3 and self.item(ask)["status"] == "closed", 10), self.heard())
        note = self.write("No, leave that")
        self.flag("go")
        self.assertTrue(wait_until(lambda: len(self.heard("prompt")) == 4, 10), self.heard())  # the note withdrew it, and has a turn of its own
        again = self.asked("make")
        self.assertEqual(self.commands(), [])
        self.answer(again, "Allow")
        self.closed(first, note, again)
        self.assertEqual(self.commands(), ["make"])

    def test_an_allow_taken_back_that_the_turn_did_not_come_to_is_asked_in_the_next(self):
        self.script([{"permit": "make", "request": TWICE}], [{"say": "Other."}], [{"say": "Working.", "until": "go"}, {"say": "Not yet."}], [{"permit": "make"}, {"say": "Done."}])
        first = self.write("Go")
        ask = self.asked("make")
        self.closed(self.write("Something else", card="agy2"))
        self.aside(ask)
        self.answer(ask, "Allow")
        self.assertTrue(wait_until(lambda: len(self.heard("prompt")) == 3, 10), self.heard())
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed", 10))
        note = self.write("Wait with that")
        self.flag("go")
        again = self.asked("make")
        self.assertEqual(self.commands(), [])
        self.answer(again, "Deny")
        self.closed(first, note, again)

    def test_a_question_withdrawn_by_a_note_is_asked_again(self):
        self.script([{"permit": "make", "request": TWICE}], [{"permit": "make"}, {"say": "Done."}])
        first = self.write("Go")
        ask = self.asked("make")
        note = self.write("Look at the tests first")
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed", 10), self.heard())
        again = self.asked("make")
        self.answer(again, "Deny")
        self.closed(first, note, again)
        self.assertEqual(self.commands(), [])

    def changed_after_the_prompt(self, choice):
        """A question set aside is answered with Allow, and with `choice` once the prompt is on its way. Gives the note and the ask."""
        self.script([{"permit": "make", "request": TWICE}], [{"say": "Other."}], [{"permit": "make"}, {"say": "Done."}])
        first = self.write("Go")
        ask = self.asked("make")
        self.closed(self.write("Something else", card="agy2"))
        self.aside(ask)
        change = self.answer_changed_in_time(lambda: self.store.driver.answer({"item": ask, "choice": choice, "reply": ""}))
        change.start()
        self.addCleanup(change.stop)
        self.answer(ask, "Allow")
        return first, ask

    def test_an_allow_changed_to_deny_after_the_prompt_was_made_is_asked_again(self):
        first, ask = self.changed_after_the_prompt("Deny")
        again = self.asked("make")
        self.assertEqual(self.commands(), [])
        self.answer(again, "Deny")
        self.closed(first, ask, again)

    def test_the_same_answer_given_twice_counts(self):
        self.closed(*self.changed_after_the_prompt("Allow"))
        self.assertEqual(self.commands(), ["make"])


class SubjectTest(unittest.TestCase):
    """What makes two requests the same, so that a no to one holds for the other."""

    def test_an_address_is_the_same_in_other_words_of_the_agent(self):
        fetch = lambda address, words: board_allow.subject({"kind": "fetch", "title": words, "rawInput": {"Url": address, "toolSummary": words, "WaitMsBeforeAsync": len(words)}})
        self.assertEqual(fetch("https://example.com/a", "Reading the page"), fetch("https://example.com/a", "Having another look"))
        self.assertNotEqual(fetch("https://example.com/a", "Reading"), fetch("https://example.com/b", "Reading"))

    def test_without_anything_given_the_title_tells_them_apart(self):
        search = lambda title: board_allow.subject({"kind": "search", "title": title, "rawInput": {}})
        self.assertNotEqual(search("TODO"), search("FIXME"))


class DoneTest(unittest.TestCase):
    def test_what_was_done_to_a_file_is_told_in_words(self):
        call = lambda kind, *paths, **more: dict({"kind": kind, "locations": [{"path": path} for path in paths]}, **more)
        self.assertEqual([board_allow.done(one, "/work/app") for one in (call("edit", "/work/app/auth/a.txt"), call("delete", "/tmp/b"), call("move", "/work/app/a", "/work/app/b"), call("search", title="TODO"))],
                         ["changed auth/a.txt", "deleted /tmp/b", "moved a, b", "searched TODO"])

    def test_the_line_keeps_a_files_name_and_hides_a_token_in_it(self):
        ran = board_alone.ran(["ls", {"did": "changed auth/token.py"}, {"did": "deleted " + "ghp_" + "a1B2" * 9}])["ran"]
        self.assertEqual(ran, {"n": 3, "commands": ["ls", "changed auth/token.py", "deleted " + board_alone.NOT_SHOWN], "others": 2})


class KnownRequestTest(unittest.TestCase):
    """Which requests the board allows: only one it knows whole."""

    CALL = {"sessionUpdate": "tool_call", "toolCallId": "c", "name": "run_command", "args": {"CommandLine": "ls"}, "status": "pending", "kind": "execute", "title": "ls",
            "rawInput": {"CommandLine": "ls", "WaitMsBeforeAsync": 5000}}

    def option(self, call=None, **more):
        call = dict(self.CALL, **(call or {}))
        params = dict({"sessionId": "s", "toolCall": call, "options": [ALLOW, DENY]}, **more)
        return board_allow.option_to_allow(board_driver.Turn("s", [({"id": "agy"}, {})]), params, call)

    def test_the_option_that_allows_once(self):
        self.assertEqual(self.option(), "allow")  # as recorded from agy 1.6.4
        self.assertEqual(self.option(options=[ALWAYS, DENY, ALLOW]), "allow")

    def test_anything_else_is_asked(self):
        for name, request in {
                "never for good": {"options": [ALWAYS, DENY]}, "no options": {"options": []}, "options of another shape": {"options": "allow"},
                "two ways to allow once": {"options": [ALLOW, dict(ALLOW, optionId="more"), DENY]}, "an unknown kind of option": {"options": [ALLOW, dict(DENY, kind="allow_folder")]},
                "another conversation": {"sessionId": "other"}, "more beside the request": {"_meta": {"risk": "high"}},
                "more in the tool call": {"call": {"danger": True}}, "an unknown kind of tool": {"call": {"kind": "other"}}, "another mode": {"call": {"kind": "switch_mode"}},
                "no command": {"call": {"rawInput": {"WaitMsBeforeAsync": 5000}}}, "a file it does not name": {"call": {"kind": "edit", "rawInput": {}}}, "no id": {"call": {"toolCallId": None}}}.items():
            with self.subTest(name):
                self.assertIsNone(self.option(**request))

    def test_bob_is_not_allowed_anything_by_the_board(self):
        session = mock.Mock(adapter=agent_bob, alone=True)
        self.assertFalse(board_allow.allow(session, board_driver.Turn("s", [({"id": "card"}, {})]), {}, {"sessionId": "s", "toolCall": self.CALL, "options": [ALLOW, DENY]}, self.CALL))
        session.client.answer.assert_not_called()


class WhoseSwitchTest(AloneTest):
    def write_as_a_session(self, data, **more):
        return self.call("POST", "/api/write", dict({"writes": [{"op": "update", "collection": "meta", "doc_id": "settings", "data": data}]}, **more))

    def test_only_the_person_sets_it(self):
        for before, change in ((True, False), (False, True)):
            self.alone(before)
            status, answer = self.write_as_a_session({"antigravityWithoutAsking": change})
            self.assertEqual(status, 403, answer)
            self.assertIn("Antigravity works without asking (risky)", json.dumps(answer))
            self.assertIs(self.store.driver.settings()["antigravityWithoutAsking"], before)
        self.assertEqual(self.write_as_a_session({"antigravityWithoutAsking": True}, page=True)[0], 200)
        self.assertIs(self.store.driver.settings()["antigravityWithoutAsking"], True)

    def test_a_restored_snapshot_keeps_the_boards_value(self):
        self.alone(False)
        self.assertEqual(self.write_as_a_session({"antigravityWithoutAsking": True, "pollHours": 3}, restore=True)[0], 200)
        settings = self.store.driver.settings()
        self.assertEqual((settings["antigravityWithoutAsking"], settings["pollHours"]), (False, 3))

    def test_the_first_switch_turned_off_ends_it_too(self):
        self.put("meta", "settings", "update", runAntigravity=False, bobWithoutAsking=True)
        settings = self.store.driver.settings()
        self.assertEqual((settings["antigravityWithoutAsking"], settings["bobWithoutAsking"]), (False, True))
        self.put("meta", "settings", "update", runAntigravity=True)
        self.assertIs(self.store.driver.settings()["antigravityWithoutAsking"], False)

    def test_the_first_switch_turned_off_in_a_turn_ends_it_at_the_next_request(self):
        self.before_the_second(lambda: self.put("meta", "settings", "update", runAntigravity=False))
        self.assertTrue(wait_until(lambda: any("turn was ended" in line["text"] for line in self.lines("agy")), 10), self.heard())
        self.assertEqual(self.commands(), ["one"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    ASK = {"id": "a", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Antigravity asks: ls", "status": "open", "order": 2, "n": 2,
           "drive": {"session": "antigravity", "permission": True, "since": ""}, "blocks": [{"t": "code", "v": "ls"}], "options": ["Allow", "Deny"]}

    def fixture(self, on=True, alone=None, **more):
        fixture = test_antigravity_page_0490.AntigravityPageTest().fixture(on=on, **more)
        if alone is not None:
            fixture["docs"]["meta"][0]["antigravityWithoutAsking"] = alone
        return fixture

    def probe(self, fixture, script, width=1280):
        return probe_in_frame(self, width, fixture, """
const box = byId("antigravityAlone"), ask = byId("antigravityAloneAsk"), first = byId("runAntigravity"), open = (e) => e.getClientRects().length > 0;
const saved = () => calls.filter(c => /meta\\/settings/.test(c[0])).map(c => c[1]);
const seen = () => ({ row: open(byId("antigravityAloneRow")), asks: open(ask), on: box.checked, saved: saved().length, focus: document.activeElement.id });
""" + script, ["--virtual-time-budget=20000"])

    def test_it_shows_only_while_the_first_switch_is_on(self):
        look = 'byId("cog").click(); await wait(50); finish({ ...seen(), under: byId("antigravityAloneRow").getBoundingClientRect().top >= byId("runAntigravityRow").getBoundingClientRect().bottom, label: box.closest("label").textContent.trim(), wide: document.documentElement.scrollWidth });'
        for width in (1280, 390):
            result = self.probe(self.fixture(), look, width)
            self.assertEqual((result["row"], result["on"], result["under"], result["label"]), (True, False, True, "Antigravity works without asking (risky)"))
            self.assertLessEqual(result["wide"], width)
        self.assertTrue(self.probe(self.fixture(alone=True), look)["on"])
        for off in (None, False):
            self.assertFalse(self.probe(self.fixture(on=off), look)["row"])
        self.assertEqual({key: self.probe(self.fixture(on=False, alone=True), look)[key] for key in ("row", "on")}, {"row": False, "on": False})

    def test_ticking_it_says_what_it_means_and_waits_for_turn_on(self):
        for width in (1280, 390):
            result = self.probe(self.fixture(), """
window.confirm = () => { throw new Error("a dialog of the browser"); };
byId("cog").click(); await wait(50); box.click(); await wait(30);
const out = { asked: seen(), text: ask.textContent, first: open(byId("runAntigravityAsk")) };
byId("antigravityAloneCancel").click(); await wait(30); out.cancelled = seen();
box.click(); await wait(30); byId("cog").click(); byId("cog").click(); await wait(30); out.closed = seen();
box.click(); await wait(30); byId("antigravityAloneOn").click(); await wait(80); out.on = seen();
box.click(); await wait(80); out.off = seen(); out.saved = saved(); finish(out);
""", width)
            state = lambda **more: dict({"row": True, "asks": False, "on": False, "saved": 0, "focus": "antigravityAlone"}, **more)
            self.assertEqual((result["asked"], result["first"]), (state(asks=True, focus="antigravityAloneCancel"), False))
            for words in ("Let Antigravity work without asking?", "runs commands and changes files without a question", "A command can reach everything you can reach on this machine, and the network.",
                          "On a card with a text from a teammate, and on the cards under it, Antigravity asks", "It is not a lock"):
                self.assertIn(words, result["text"])
            self.assertNotIn("Bob", result["text"])
            self.assertNotIn("training", result["text"])  # that stays at the first switch
            self.assertEqual(result["cancelled"], state())
            self.assertEqual((result["closed"]["asks"], result["closed"]["saved"]), (False, 0))
            self.assertEqual((result["on"], result["off"]["on"], result["off"]["asks"]), (state(on=True, saved=1), False, False))
            self.assertEqual(result["saved"], [{"antigravityWithoutAsking": True}, {"antigravityWithoutAsking": False}])

    def test_the_first_switch_takes_it_along(self):
        result = self.probe(self.fixture(), 'byId("cog").click(); await wait(50); box.click(); await wait(30); first.click(); await wait(80); finish(seen());')
        self.assertEqual((result["row"], result["asks"], result["on"]), (False, False, False))
        elsewhere = 'state.meta = [{ id: "settings", runAntigravity: false }]; showRunAntigravity(); await wait(30);'  # in another window
        result = self.probe(self.fixture(), 'byId("cog").click(); await wait(50); box.click(); await wait(30); const before = open(ask); ' + elsewhere + ' finish({ before, ...seen() });')
        self.assertEqual((result["before"], result["row"], result["asks"]), (True, False, False))

    def test_the_ask_offers_the_switch_or_says_why_it_asks(self):
        look = """
expanded.w1 = true; tabs.w1 = "needs"; render(); await wait(50);
const card = byId("src-w1-ia"), link = [...card.querySelectorAll("button")].find(b => b.textContent === "Let Antigravity work without asking");
if (link) { link.click(); await wait(50); }
finish({ link: !!link, text: card.textContent, menu: open(byId("menu")), ...seen() });
"""
        result = self.probe(self.fixture(items=[self.ASK]), look)
        self.assertEqual((result["link"], result["menu"], result["focus"], result["saved"]), (True, True, "antigravityAlone", 0))
        self.assertFalse(self.probe(self.fixture(items=[self.ASK], alone=True), look)["link"])
        theirs = dict(self.ASK, drive=dict(self.ASK["drive"], since="this card has a text from Alice"))
        result = self.probe(self.fixture(items=[theirs], alone=True), look)
        self.assertEqual((result["link"], "Antigravity asks here, since this card has a text from Alice." in result["text"]), (False, True))

    def test_the_chat_says_what_it_did(self):
        line = {"id": "t2", "stream": "w1", "item": "", "who": "claude", "kind": "answer", "text": "Done.", "at": "2026-12-01T10:05:00Z"}
        for ran, words in (({"n": 2, "commands": ["ls", "changed a.txt"], "others": 1}, "Antigravity did 2 things without asking"), ({"n": 2, "commands": ["ls", "pwd"]}, "Antigravity ran 2 commands")):
            result = self.probe(self.fixture(talk=[dict(line, ran=ran)]), 'expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); finish({ said: [...byId("talk-w1").querySelectorAll("summary")].map(s => s.textContent) });')
            self.assertIn(words, result["said"])

    def test_the_i_of_the_tab_names_the_switch(self):
        result = self.probe(self.fixture(), 'openSessionInfo("antigravity"); finish({ text: byId("sessionBody").textContent });')
        self.assertIn('"Antigravity works without asking (risky)" in the board\'s settings menu allows it too', result["text"])


if __name__ == "__main__":
    unittest.main()
