"""Tests of the board running Google's Antigravity (board_driver.py with agent_antigravity.py), with a fake `agy` (fake_agy.py) that runs
the hooks init wrote: the switch, one program per conversation, a Deny, its forms, its commands and its tokens. Standard library
only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_antigravity_0490.py
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_board import wait_until
from test_driver_0420 import DriverTest, TESTS, after
import agent_antigravity
import board_driver
import board_forms
import board_hooks
import board_init_antigravity
import board_parts
import board_platform

ONE = {"mode": "form", "message": "The agent has a question.", "requestedSchema": {"type": "object", "properties": {
    "q1": {"type": "string", "title": "Tea or coffee?", "oneOf": [{"const": "1", "title": "Tea"}, {"const": "2", "title": "Coffee"}]},
    "q1_other": {"type": "string", "title": "Other", "description": "Optional free-form answer to: Tea or coffee?"}}}}
TWO = {"mode": "form", "message": "The agent has 2 questions.", "requestedSchema": {"type": "object", "properties": dict(ONE["requestedSchema"]["properties"], **{
    "q2": {"type": "array", "title": "Which fruits?", "items": {"anyOf": [{"const": "1", "title": "apple"}, {"const": "2", "title": "pear"}]}},
    "q2_other": {"type": "string", "title": "Other", "description": "Optional free-form answer to: Which fruits?"}})}}


class AntigravityTest(DriverTest):
    """DriverTest's board, with a card of the session antigravity (`agy`), its hooks in the project and the switch on."""

    ON = True

    def setUp(self):
        super().setUp()
        self.fake, home = Path(tempfile.mkdtemp(prefix="board-fakeagy-")), Path(tempfile.mkdtemp(prefix="board-home-"))
        command = self.bob / "bin" / "agy"
        command.write_text("#!/bin/sh\nexec '" + sys.executable + "' '" + str(TESTS / "fake_agy.py") + "' \"$@\"\n")
        command.chmod(0o755)
        os.environ.update(FAKE_AGY=str(self.fake), HOME=str(home), ANTIGRAVITY_CSRF_TOKEN="x")
        self.script()
        self.init()
        self.put("streams", "agy", title="A card of its own", no=3, state="idle", owner="antigravity")
        self.put("streams", "agy2", title="Another", no=4, state="idle", owner="antigravity")
        self.put("meta", "settings", runAntigravity=self.ON)

    def init(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(board_init_antigravity.connect(self.project, True))

    def script(self, *turns, **more):
        (self.fake / "plan.json").write_text(json.dumps(dict(more, turns=list(turns))))

    def heard(self, what=None):
        path = self.fake / "log.jsonl"
        entries = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [entry for entry in entries if what in (None, entry["what"])]

    log = heard  # what DriverTest's own checks print

    def write(self, text, card="agy", **more):
        return self.note(text, card=card, **more)

    def open_asks(self, count=1):
        self.assertTrue(wait_until(lambda: len(self.asks()) == count, 10), [item["title"] for _, item in self.asks()] + self.heard())
        return sorted(self.asks(), key=lambda pair: pair[1]["n"])


class SwitchTest(AntigravityTest):
    ON = False

    def test_nothing_runs_until_the_person_turns_it_on(self):
        note = self.write("Hello")
        self.stays(lambda: not self.heard())
        self.assertEqual(self.store.driver.problem(agent_antigravity), agent_antigravity.DRIVE_OFF)
        self.assertNotIn("antigravity", self.store.driver.driven_names())
        self.put("meta", "settings", "update", runAntigravity=True)
        self.stays(lambda: not self.heard("start"))  # written before the switch: it goes along with the next one
        self.assertEqual(self.store.driver.since_of(agent_antigravity), self.store.driver.kept["switched"]["antigravity"])
        time.sleep(0.01)
        self.closed(self.write("Now"), note)
        self.assertEqual(len(self.heard("prompt")), 1)
        self.assertIn("antigravity", self.store.driver.driven_names())
        self.put("meta", "settings", "update", runAntigravity=False)
        before = len(self.heard("prompt"))
        self.write("And again")
        self.stays(lambda: len(self.heard("prompt")) == before)

    def test_a_session_cannot_turn_it_on(self):
        status, answer = self.call("POST", "/api/write", {"writes": [{"op": "set", "collection": "meta", "doc_id": "settings", "data": {"runAntigravity": True}}]})
        self.assertEqual(status, 403, answer)
        self.assertIn("Let the board run Antigravity", json.dumps(answer))

    def test_the_page_hears_of_the_switch_and_of_the_command(self):
        told = []
        with mock.patch.object(self.store, "announce_listening", lambda: told.append(self.store.driver.problem(agent_antigravity))):
            self.put("meta", "settings", "update", runAntigravity=True)
            self.assertTrue(wait_until(lambda: "" in told, 10), told)
        events, page = self.open_stream("page")
        self.addCleanup(page.close)
        told_last = lambda: ([data for name, data in events if name == "listening"] or [{"drivable": {"antigravity": {}}}])[-1]["drivable"]["antigravity"]
        self.assertTrue(wait_until(lambda: told_last().get("problem") == "", 10), told_last())
        known = told_last()
        self.assertEqual({key: known[key] for key in ("agent", "name", "switch", "warning", "installed", "problem", "asksAlways", "overview")},
                         {"agent": "antigravity", "name": "Antigravity", "switch": "runAntigravity", "warning": agent_antigravity.DRIVE_WARNING_FOR_THE_PAGE, "installed": True, "problem": "", "asksAlways": True, "overview": False})

    def test_an_old_version_is_not_run_and_the_page_says_so(self):
        self.script(version="1.5.9")
        self.put("meta", "settings", "update", runAntigravity=True)
        self.assertTrue(wait_until(lambda: self.store.driver.problem(agent_antigravity) == agent_antigravity.DRIVE_UPDATE_WORDS, 10))


class SwitchedOffTest(AntigravityTest):
    def off(self):
        self.put("meta", "settings", "update", runAntigravity=False)

    def test_a_turn_that_waits_at_an_ask_ends(self):
        self.script([{"permit": "a"}])
        note = self.write("Do a")
        (ask, _), = self.open_asks()
        with self.store.lock:  # also when the person answered it a moment before
            self.answer_now(ask, "Allow")
            self.off()
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed" and self.heard("end"), 10), self.heard())
        self.assertIn("You turned off", self.item(ask)["answer"])
        self.assertEqual((self.heard("ran"), len(self.heard("prompt")), self.item(note)["status"], self.item(note)["seenAt"]), ([], 1, "answered", None))
        self.assertIn("turn was ended, since you turned off", self.lines("agy")[-1]["text"])
        self.stays(lambda: len(self.heard("start")) == 1, 1)

    def answer_now(self, ask, choice):
        self.store.driver.answer({"item": ask, "choice": choice, "reply": ""})

    def test_after_a_no_nothing_more_is_sent(self):
        self.script([{"permit": "a"}])
        turn, session = board_driver.Turn("s", [({"id": "agy"}, {})]), board_driver.Session(self.store.driver, "antigravity", agent_antigravity)
        session.client, turn.denied, call = mock.Mock(), "a", mock.Mock(result={"stopReason": "end_turn"})
        self.off()
        self.assertIs(session.told_no(turn, call), call)
        session.client.begin.assert_not_called()
        self.assertIn("no longer runs Antigravity", "".join(turn.words))


class TurnTest(AntigravityTest):
    def test_a_note_starts_a_turn_that_asks_and_the_process_ends_with_it(self):
        self.script([{"say": "I will look."}, {"tool": "ls"}, {"say": "Three files."}])
        note = self.write("How many files are there?")
        self.closed(note)
        self.assertEqual([entry["given"] for entry in self.heard("arguments")], [["--version"], ["acp"]][-len(self.heard("arguments")):])
        start, = self.heard("start")
        self.assertEqual((start["agent"], Path(start["folder"]).resolve(), start["variables"]), ("antigravity", self.project.resolve(), []))
        prompt, = self.heard("prompt")
        self.assertEqual((prompt["mode"], prompt["prompt"]), ("default", [{"type": "text", "text": board_driver.PROMPT + " " + board_parts.rule(["W3"])}]))
        self.assertIn("How many files are there?", prompt["context"])
        self.assertIn("You work on this board as the session antigravity.", self.heard("begun")[0]["context"])
        line, = self.lines("agy")
        self.assertEqual((line["text"], line["item"], line["tokens"], line["ran"]["commands"]), ("Three files.", note, 20500, ["ls"]))
        self.assertNotIn("cost", line)
        self.assertTrue(wait_until(lambda: self.heard("end"), 5), "the process is still there")
        self.assertIsNone(self.store.driver.sessions["antigravity"].client)
        # The next note goes on with the conversation, in a new process, again in the mode that asks.
        self.closed(self.write("And now?"))
        self.assertEqual(([entry["sid"] for entry in self.heard("load")], self.heard("prompt")[1]["mode"]), (["conversation-1"], "default"))
        self.assertEqual(self.lines("agy")[-1]["text"], "Done.")

    def test_without_the_mode_that_asks_nothing_runs(self):
        self.script([{"tool": "rm -r ."}], noModes=True)
        self.write("Hello")
        (_, item), = self.open_asks()
        self.assertEqual((item["title"], self.heard("prompt")), ("Antigravity could not finish", []))

    def test_a_reply_that_comes_in_the_turn_gets_the_next_one(self):
        self.script([{"tool": "ls"}, {"until": "go"}, {"say": "First."}], [{"say": "Second."}])
        first = self.write("One")
        self.assertTrue(wait_until(lambda: self.heard("prompt"), 10))
        self.assertTrue(wait_until(lambda: "seenAt" in self.item(first), 10))
        second = self.write("Two", card="agy2")
        (self.fake / "go").touch()
        self.closed(first, second)
        self.assertEqual([entry["said"] for entry in self.heard("stop hook")], [{}, {}])
        self.assertEqual((self.lines("agy")[-1]["text"], self.lines("agy2")[-1]["text"]), ("First.", "Second."))

    def test_a_project_without_the_hooks_is_told_what_to_run(self):
        shutil.rmtree(self.project / ".agents")
        note = self.write("Hello")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], self.heard("start")), ("Install river-board's hooks for Antigravity", []))
        self.assertEqual(item["blocks"][1]["v"], agent_antigravity.init_command(self.project, board_hooks.BOARD_SCRIPT))
        self.init()
        self.answer(ask, "Try again")
        self.closed(note)

    def test_signed_out_and_the_limit_speak_of_antigravity(self):
        (self.fake / "signed_out").touch()
        self.write("Hello")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], item["blocks"][1]["v"]), ("Sign in to Antigravity", "agy login"))
        (self.fake / "signed_out").unlink()
        self.put("meta", "settings", "update", turnsPerHour=1)
        self.store.driver.kept["started"] = [after(-5)]
        self.answer(ask, "Try again")
        self.assertTrue(wait_until(lambda: self.asks() and "ran 1 turns" in self.asks()[0][1]["title"], 10))
        self.assertIn("Each turn uses up some of your quota", self.asks()[0][1]["blocks"][0]["v"])


class CrashTest(AntigravityTest):
    def kill(self):
        os.kill(self.heard("start")[-1]["pid"], 9)

    def test_a_tool_that_ran_beside_the_one_that_asks_is_not_run_again(self):
        self.script([{"permit": "a", "meanwhile": "make b"}])
        self.write("Do both")
        self.open_asks()
        self.assertEqual(self.store.driver.kept["turns"]["antigravity"]["tool"], "make b")
        self.kill()
        self.assertTrue(wait_until(lambda: self.asks() and self.asks()[0][1]["drive"].get("hold"), 10))
        self.assertIn("after it had started: make b. That may have run", self.asks()[0][1]["blocks"][0]["v"])
        self.stays(lambda: len(self.heard("prompt")) == 1, 1)

    def test_a_denied_tool_did_not_run(self):
        self.script([{"permit": "a"}], [{"die": True}], [{"say": "Without it."}])
        note = self.write("Do a")
        (ask, _), = self.open_asks()
        self.answer(ask, "Deny")
        self.closed(note)  # handed over again, with no hold that says it may have run
        self.assertEqual((self.lines("agy")[-1]["text"], self.asks(), self.heard("prompt")[-1]["prompt"][0]["text"]), ("Without it.", [], board_driver.PROMPT_AGAIN + " " + board_parts.rule(["W3"])))


class ElsewhereTest(AntigravityTest):
    def open_when(self, condition):
        """Another program has the conversation open while the condition holds."""
        patched = mock.patch.object(board_platform, "others_with_open", lambda path, group=None: bool(condition()))
        patched.start()
        self.addCleanup(patched.stop)

    def test_an_answer_waits_while_another_program_has_the_conversation(self):
        self.script([{"permit": "touch b"}], [{"permit": "touch b"}, {"say": "Made."}])
        note, elsewhere = self.write("Make b"), [True]
        (ask, _), = self.open_asks()
        self.open_when(lambda: elsewhere)
        self.answer(ask, "Allow")
        self.assertTrue(wait_until(lambda: self.store.driver.view()["antigravity"]["state"] == "busy", 10))
        self.assertEqual(self.heard("ran"), [])
        elsewhere.clear()
        self.closed(note, ask)
        self.assertIn("Your request was allowed: touch b", self.heard("prompt")[1]["prompt"][0]["text"])
        self.assertEqual((len(self.heard("ran")), self.lines("agy")[-1]["text"]), (1, "Made."))

    def test_the_no_is_told_later_when_another_program_came_meanwhile(self):
        self.script([{"permit": "a"}], [{"say": "Without it."}])
        note, came = self.write("Do a"), [True]
        (ask, _), = self.open_asks()
        self.open_when(lambda: came and self.heard("answer"))
        self.answer(ask, "Deny")
        self.assertTrue(wait_until(lambda: self.store.driver.view()["antigravity"]["state"] == "busy", 10), self.heard())
        self.assertEqual(len(self.heard("prompt")), 1)
        came.clear()
        self.closed(note, ask)
        last = self.heard("prompt")[-1]
        self.assertIn("The person said no to this: a", last["prompt"][0]["text"])
        self.assertIn("Do a", last["context"])
        self.assertEqual(self.lines("agy")[-1]["text"], "Without it.")

    def test_its_own_process_does_not_count(self):
        folder = Path(tempfile.mkdtemp(prefix="board-open-"))
        (folder / "a.db").write_text("x")
        ours = subprocess.Popen([sys.executable, "-c", "import sys, time; held = open(sys.argv[1]); print('open', flush=True); time.sleep(60)", str(folder / "a.db")], stdout=subprocess.PIPE, start_new_session=True)
        self.addCleanup(ours.stdout.close)
        self.addCleanup(ours.wait)
        self.addCleanup(ours.kill)
        ours.stdout.readline()
        self.assertEqual((board_platform.others_with_open(folder / "a.db"), board_platform.others_with_open(folder / "a.db", ours.pid)), (True, False))

    def test_a_conversation_open_in_another_program_waits_until_that_ends(self):
        self.closed(self.write("One"))
        path = agent_antigravity.conversation_file("conversation-1")
        other = subprocess.Popen([sys.executable, "-c", "import sys, time; held = open(sys.argv[1]); print('open', flush=True); time.sleep(60)", str(path)], stdout=subprocess.PIPE)
        self.addCleanup(other.stdout.close)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        other.stdout.readline()
        note = self.write("Two")
        self.assertTrue(wait_until(lambda: self.store.driver.view()["antigravity"]["state"] == "busy", 15))
        self.assertEqual(self.store.driver.view()["antigravity"]["line"], agent_antigravity.DRIVE_BUSY_LINE)
        self.stays(lambda: len(self.heard("start")) == 1, 1)
        self.assertTrue(wait_until(lambda: len(self.store.driver.recent_turns()) == 1, 5))  # a turn that did not begin does not count
        other.kill()
        self.closed(note, seconds=20)
        self.assertEqual(len(self.heard("prompt")), 2)

    def test_after_long_it_asks(self):
        with mock.patch.object(board_driver, "BUSY_GIVE_UP_SECONDS", 0), mock.patch.object(board_platform, "others_with_open", lambda path, group=None: True):
            self.store.note_hook("conversation-1", "prompt", "antigravity", str(self.project), "antigravity")
            self.write("Two")
            (_, item), = self.open_asks()
        self.assertEqual((item["title"], item["options"]), ("Antigravity's conversation is open in another window", ["Try again", "Leave it"]))
        self.assertIn("Close it there", item["blocks"][0]["v"])

    def test_who_has_a_file_open(self):
        folder = Path(tempfile.mkdtemp(prefix="board-open-"))
        path = folder / "a b.db"
        self.assertFalse(board_platform.others_with_open(path))
        path.write_text("x")
        with open(path):
            self.assertFalse(board_platform.others_with_open(path))  # this process itself
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("lsof", 1)), mock.patch.object(board_platform.Path, "is_dir", lambda _: False):
            self.assertTrue(board_platform.others_with_open(path))
        with mock.patch.object(board_platform, "windows", lambda: True):
            self.assertIsNone(board_platform.others_with_open(path))


class DenyTest(AntigravityTest):
    def test_a_deny_is_said_once_more_in_words_and_the_turn_goes_on(self):
        self.script([{"say": "First the file."}, {"permit": "touch b.txt"}, {"say": "never said"}], [{"say": "Without it, then."}])
        note = self.write("Make b.txt and count")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], item["blocks"][0], item["options"]), ("Antigravity asks: touch b.txt", {"t": "code", "v": "touch b.txt"}, ["Allow", "Deny"]))
        self.assertEqual(json.loads(item["blocks"][1]["v"]), {"WaitMsBeforeAsync": 5000, "toolSummary": "A summary"})
        self.assertEqual([block["v"] for block in item["blocks"][2:]], [agent_antigravity.DRIVE_WHY, "To say more to Antigravity, write a note on the card."])
        self.answer(ask, "Deny")
        self.closed(note, ask)
        first, second = self.heard("prompt")
        self.assertEqual(second["prompt"][0]["text"], board_hooks.SAID_NO + agent_antigravity.DRIVE_DENIED.format(what="touch b.txt"))
        self.assertEqual((first["pid"], second["context"], self.heard("ran")), (second["pid"], "", []))
        line = self.lines("agy")[-1]
        self.assertEqual((line["text"], line["tokens"], line.get("ran")), ("Without it, then.", 41000, None))
        self.assertEqual((self.state("agy"), len(self.store.driver.recent_turns())), ("idle", 1))

    def test_what_came_meanwhile_is_not_handed_over_with_the_no(self):
        self.script([{"permit": "a"}], [{"until": "go"}, {"say": "Fine."}], [{"say": "Of its own."}])
        note = self.write("Do a")
        (ask, _), = self.open_asks()
        with mock.patch.object(board_driver, "ROOM_SECONDS", 1000):  # so that the turn is not ended for the other card
            time.sleep(0.2)
            late = self.write("Another thing", card="agy2")
            self.answer(ask, "Deny")
            self.assertTrue(wait_until(lambda: len(self.heard("prompt")) == 2, 10))
            (self.fake / "go").touch()
            self.closed(note, late)
        self.assertEqual([entry["context"] == "" for entry in self.heard("prompt")], [False, True, False])
        self.assertEqual(self.lines("agy2")[-1]["text"], "Of its own.")

    def test_allow_runs_it_and_nothing_more_is_said(self):
        self.script([{"permit": "touch b.txt"}, {"say": "Made."}])
        note = self.write("Make b.txt")
        (ask, _), = self.open_asks()
        self.assertEqual(self.store.driver.kept["turns"]["antigravity"]["tool"], "")  # it asks: nothing ran yet, though it said so
        self.answer(ask, "Allow")
        self.closed(note, ask)
        self.assertEqual((len(self.heard("prompt")), [entry["command"] for entry in self.heard("ran")]), (1, ["touch b.txt"]))

    def test_the_other_asks_of_the_turn_close_before_it_is_told(self):
        self.script([{"permit": "a", "beside": "b"}], [{"until": "go"}, {"say": "Neither."}])
        note = self.write("Do both")
        (_, one), (_, two) = pair = self.open_asks(2)
        first, second = [next(ask for ask, item in pair if item["title"].endswith(name)) for name in ("a", "b")]
        self.answer(first, "Deny")
        self.assertTrue(wait_until(lambda: len(self.heard("prompt")) == 2, 10))
        self.assertEqual((self.item(second)["status"], self.item(second)["answer"]), ("closed", "Antigravity stopped waiting."))
        # What the person writes elsewhere does not end the turn that works now.
        late = self.write("Another thing", card="agy2")
        self.stays(lambda: len(self.heard("prompt")) == 2 and self.item(note)["status"] == "answered", 1.5)
        (self.fake / "go").touch()
        self.closed(note, late)
        self.assertEqual(self.lines("agy")[-1]["text"], "Neither.")

    def test_a_tool_the_ended_prompt_left_open_holds_up_nothing(self):
        self.script([{"permit": "a", "left": "sleep 100"}], [{"permit": "c"}], [{"say": "The other card."}])
        self.write("Do a")
        (first, _), = self.open_asks()
        self.answer(first, "Deny")
        self.assertTrue(wait_until(lambda: [item["title"] for _, item in self.asks()] == ["Antigravity asks: c"], 10))
        self.closed(self.write("Another thing", card="agy2"))  # the question about c is set aside for it
        self.assertEqual(self.lines("agy2")[-1]["text"], "The other card.")

    def test_a_word_after_the_no_needs_no_second_prompt(self):
        self.script([{"permit": "a"}])
        turn, session = board_driver.Turn("s", [({"id": "agy"}, {})]), board_driver.Session(self.store.driver, "antigravity", agent_antigravity)
        turn.denied, turn.words = "a", ["All right, without it."]
        call = mock.Mock(result={"stopReason": "end_turn"})
        self.assertIs(session.told_no(turn, call), call)

    def test_a_teammates_text_changes_nothing_it_always_asks(self):
        self.put("meta", "settings", "update", bobWithoutAsking=True)
        self.assertEqual(self.store.driver.share(agent_antigravity, [1]), ([1], False))


class FormTest(AntigravityTest):
    def test_the_question_is_the_title_of_the_field(self):
        self.script([{"form": ONE}, {"form": ONE}, {"say": "Noted."}])
        note = self.write("Ask me")
        for choice, words, given in (("Coffee", "", {"q1": "2"}), ("", "neither, water", {"q1_other": "neither, water"})):
            (ask, item), = self.open_asks()
            self.assertEqual((item["title"], item["options"], item["kind"]), ("Antigravity asks: Tea or coffee?", ["Tea", "Coffee"], "question"))
            self.answer(ask, choice, words)
            self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed" and self.heard("answer") and self.heard("answer")[-1]["result"].get("content") == given, 10), self.heard("answer"))
        self.closed(note)

    def test_two_questions_are_two_asks_and_one_answer(self):
        self.script([{"form": TWO}, {"say": "Noted."}])
        note = self.write("Ask me")
        (first, one), (second, two) = self.open_asks(2)
        self.assertEqual([one["title"], two["title"], two["options"]], ["Antigravity asks: Tea or coffee?", "Antigravity asks: Which fruits?", ["apple", "pear"]])
        self.answer(second, "pear", "and figs")
        self.assertTrue(wait_until(lambda: self.item(second)["status"] == "closed", 10))
        self.stays(lambda: not self.heard("answer"), 0.5)
        self.answer(first, "Tea")
        self.closed(note, first)
        self.assertEqual([entry["result"] for entry in self.heard("answer")], [{"action": "accept", "content": {"q2": ["2"], "q2_other": "and figs", "q1": "1"}}])

    def test_a_form_set_aside_goes_on_once_all_of_it_is_answered(self):
        self.script([{"form": TWO}], [{"say": "The other card."}], [{"form": TWO}, {"say": "Tea and a pear."}])
        note = self.write("Ask me")
        (first, _), (second, _) = self.open_asks(2)
        other = self.write("Something else", card="agy2")
        self.closed(other)
        self.assertEqual([entry["result"]["action"] for entry in self.heard("answer")], ["cancel"])
        self.answer(first, "Tea")
        self.stays(lambda: len(self.heard("start")) == 2, 1.5)  # the second question is still open: not even the program starts
        self.answer(second, "pear")
        self.closed(note, first, second)
        text = self.heard("prompt")[2]["prompt"][0]["text"]
        self.assertIn("You asked: Tea or coffee? The answer: Tea.", text)
        self.assertIn("You asked: Which fruits? The answer: pear.", text)
        # It asked the same form again, and got the answers without the person.
        self.assertEqual(self.heard("answer")[-1]["result"], {"action": "accept", "content": {"q1": "1", "q2": ["2"]}})
        self.assertEqual((self.lines("agy")[-1]["text"], self.lines("agy")[-1]["tokens"], self.asks()), ("Tea and a pear.", 41000, []))

    def test_a_question_answered_before_the_form_was_set_aside_is_told_too(self):
        self.script([{"form": TWO}], [{"say": "The other card."}], [{"say": "Done."}])
        note = self.write("Ask me")
        (first, _), (second, _) = self.open_asks(2)
        self.answer(first, "Tea")
        self.assertTrue(wait_until(lambda: self.item(first)["status"] == "closed", 10))
        self.closed(self.write("Something else", card="agy2"))
        self.answer(second, "pear")
        self.closed(note, second)
        self.assertIn("You asked: Tea or coffee? The answer: Tea. You asked: Which fruits? The answer: pear.", self.heard("prompt")[2]["prompt"][0]["text"])

    def test_a_form_with_a_field_the_board_cannot_show_is_declined_whole(self):
        odd = {"mode": "form", "message": "Two", "requestedSchema": {"properties": dict(ONE["requestedSchema"]["properties"], n={"type": "integer", "title": "How many?"})}}
        self.script([{"form": odd}, {"say": "Then not."}])
        self.closed(self.write("Ask me"))
        self.assertEqual([entry["result"] for entry in self.heard("answer")], [{"action": "decline"}])

    def test_a_question_that_ends_ends_the_form_once(self):
        form = board_forms.Form(2)
        self.assertEqual([form.take({"action": "cancel"}), form.take({"action": "cancel"}), form.take({"action": "accept", "content": {}})], [{"action": "cancel"}, None, None])


if __name__ == "__main__":
    unittest.main()
