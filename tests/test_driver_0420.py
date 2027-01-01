"""Tests of the board running IBM Bob (board_driver.py, 0.42.0), with a fake `bob` (fake_bob.py) that calls the plugin's
real hooks: which replies start a turn, one turn for all that wait, the asks Bob's requests become, what stops the
board, the limit, a crash and a restart. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_driver_0420.py
"""

import base64
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from test_board import BoardTest, stand_in, wait_until  # puts the skill's folder on the path
import board
import agent_claude
import board_doctor
import board_driver
import board_hooks
import board_parts
import board_phone
import board_server
import board_share
import board_team
import board_teamfiles
from acp_client import AcpClient

TESTS = Path(__file__).resolve().parent
OUTSIDE = ("RIVER_BOARD_RUN_AGENTS", "RIVER_BOARD_AGENT", "RIVER_BOARD_SESSION", "RIVER_BOARD_SESSION_ID", "BOB_SESSION", "CODEX_SESSION_ID", "CODEX_THREAD_ID")
COLOUR = {"mode": "form", "message": "Which colour do you like?", "_meta": {"bob/form": "followup"}, "requestedSchema": {"type": "object", "properties": {
    "answer": {"type": "string", "title": "Answer", "oneOf": [{"const": "r", "title": "red"}, {"const": "b", "title": "blue"}]},
    "other": {"type": "string", "title": "Or type your own answer"}}}}


def after(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class DriverTest(BoardTest):
    """A board with one card of session bob, W1 (`card`), one of the home session, W2, and a Bob the board can run."""

    SETTLE = 0.3

    def setUp(self):
        super().setUp()
        self.bob = Path(tempfile.mkdtemp(prefix="board-fakebob-"))
        command = self.bob / "bin" / "bob"
        command.parent.mkdir()
        stand_in(command, TESTS / "fake_bob.py")
        for name in OUTSIDE:
            os.environ.pop(name, None)  # setUp of BoardTest patched os.environ, which puts them back
        os.environ.update(FAKE_BOB=str(self.bob), PATH=str(command.parent) + os.pathsep + os.environ["PATH"], PYTHONDONTWRITEBYTECODE="1")
        for name, value in (("SETTLE_SECONDS", self.SETTLE), ("BUSY_RETRY_SECONDS", 0.5), ("TICK_SECONDS", 0.05)):
            patched = mock.patch.object(board_driver, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.plan()
        self.open_board()
        self.store.driver.problems["bob"] = ""   # before Bob's first card: else the board looks at its version now, and what it finds takes the place of what `switch` said meanwhile
        self.put("streams", "card", title="A card", no=1, state="idle", owner="bob")
        self.put("streams", "other", title="Not Bob's", no=2, state="idle")
        self.switch(True)

    def open_board(self):
        """The server in this process, as board_server.main makes it, so the tests can shorten the driver's times."""
        folder = self.project / ".claude" / "board"
        folder.mkdir(exist_ok=True)
        self.server = board_server.BoardHTTPServer(("127.0.0.1", 0), board_server.Handler)
        self.server.store = self.store = board_server.Store(folder / "data", self.project / ".claude" / "board.json")
        self.server.token, self.server.version, self.server.project = "token", board_server.plugin_version(), self.project
        self.server.team = board_team.TeamLink(self.store, folder, lambda: 0)
        self.store.driver = board_driver.Driver(self.store, folder, self.project)
        self.server.team_files = board_teamfiles.Folders(self.server.team, self.store.driver.trust, folder / "attachments")
        board_server.write_server_file(folder / "server.json", self.server.server_port, "token")
        self.info = {"port": self.server.server_port, "token": "token"}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.store.driver.start()
        self.addCleanup(self.stop_board, self.server)

    def stop_board(self, server):
        """What the server's own end does (stop_between_writes), but for the end of the process: nothing is written after."""
        if getattr(server, "stopped", False):
            return
        server.stopped = True
        server.store.lock.acquire()
        server.store.driver.stop()
        server.shutdown()
        server.server_close()

    # The board.

    def put(self, collection, doc_id, op="set", **data):
        return self.store.write([{"op": op, "collection": collection, "doc_id": doc_id, "data": data}])

    def switch(self, on, **more):
        """Whether the board can run Bob, as it finds when it looks at its version."""
        self.store.driver.problems["bob"] = "" if on else "It is too old"
        self.put("meta", "settings", **dict({"echo": on}, **more))

    def note(self, text, card="card", **more):
        """The person's note on a card, as the page writes it. Gives its item's id."""
        now = after(0)
        item = dict({"stream": card, "kind": "question", "askedBy": "you", "title": text[:90], "reply": text, "status": "answered", "repliedAt": now}, **more)
        return self.store.write([{"op": "add", "collection": "items", "data": item}])[0]["id"]

    def item(self, item_id):
        return self.store.get("items", item_id)["data"]

    def state(self, card="card"):
        return self.store.get("streams", card)["data"]["state"]

    def lines(self, card="card"):
        return [doc["data"] for doc in sorted(self.store.listing("talk"), key=lambda doc: doc["data"]["at"]) if doc["data"]["stream"] == card and doc["data"]["who"] == "claude"]

    def asks(self, status="open"):
        """The asks of Bob and the board on the cards, as (id, fields)."""
        return [(doc["id"], doc["data"]) for doc in self.store.listing("items") if doc["data"].get("drive") and doc["data"]["status"] == status]

    def the_ask(self, title):
        self.assertTrue(wait_until(lambda: self.asks(), 10), self.log())
        (item_id, item), = self.asks()
        self.assertEqual(item["title"], title)
        return item_id, item

    def reply(self, item_id, choice="", text=""):
        self.put("items", item_id, "update", status="answered", choice=choice, reply=text, repliedAt=after(0))

    def answer(self, item_id, choice="", text=""):
        """The person's answer to an ask of Bob's, as the page sends it."""
        status, answer = self.call("POST", "/api/answer", {"item": item_id, "choice": choice, "reply": text})
        self.assertEqual(status, 200, answer)
        return answer["passedOn"]

    def phone(self, item_id, letter="", text="", item=None):
        """The same from the phone page, against the copy made of `item` (as it is now when left out). Gives the outcome."""
        item, rid = item or self.item(item_id), "r" + str(self.store.get("items", item_id)["version"])
        reply = {"id": rid, "data": {"card": "card", "item": board_phone.ref(item_id), "rev": board_phone.rev(item), "ans": board_phone.ans(item), "choice": letter, "text": text, "at": after(0)}}
        return board.import_reply(board.read_server_file(self.project), reply, datetime.now(timezone.utc))

    def closed(self, *item_ids, seconds=10):
        self.assertTrue(wait_until(lambda: all(self.item(i)["status"] == "closed" for i in item_ids), seconds), json.dumps([self.item(i) for i in item_ids]) + json.dumps(self.log()))
        self.assertTrue(wait_until(lambda: not self.store.driver.kept["turns"], 5))

    # The fake Bob.

    def plan(self, *turns, **more):
        (self.bob / "plan.json").write_text(json.dumps(dict(more, turns=list(turns))))

    def flag(self, name, on=True):
        if on:
            (self.bob / name).touch()
        else:
            (self.bob / name).unlink()

    def log(self, what=None):
        path = self.bob / "log.jsonl"
        entries = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [entry for entry in entries if what in (None, entry["what"])]

    def stays(self, condition, seconds=1.5):
        self.assertFalse(wait_until(lambda: not condition(), seconds))


class TurnTest(DriverTest):
    def test_a_note_starts_a_turn_and_bobs_last_message_answers_on_the_card(self):
        self.plan([{"say": "I will look."}, {"tool": "ls"}, {"say": "Three files."}])
        note = self.note("How many files are there?")
        self.closed(note)
        self.assertEqual(self.log("arguments")[0]["given"], ["acp", "--log-level", "error"])
        start, = self.log("start")
        self.assertEqual((start["agent"], start["session"], Path(start["folder"]).resolve()), ("bob", "bob", self.project.resolve()))
        self.assertEqual(start["mine"]["clientCapabilities"], {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False, "elicitation": {"form": {}}})
        opened, = self.log("new")
        self.assertIn("1 answered (W1-Q1)", opened["context"])
        self.assertNotIn("How many files", opened["context"])  # the prompt hook hands the replies over
        prompt, = self.log("prompt")
        self.assertEqual(prompt["prompt"], [{"type": "text", "text": board_driver.PROMPT + " " + board_parts.rule(["W1"])}])
        self.assertIn("the board runs this turn", prompt["context"])
        self.assertEqual(prompt["context"].count("How many files are there?"), 2)  # the title and the reply, once
        line, = self.lines()
        self.assertEqual((line["text"], line["kind"], line["item"], line["cost"]), ("Three files.", "answer", note, 0.05))
        self.assertTrue(self.item(note)["seenAt"] >= self.item(note)["repliedAt"])
        self.assertEqual(self.state(), "idle")
        self.assertEqual(self.store.listing("turns"), [])
        # The conversation is in the record as the hooks note it, and the next note goes on with it, in the same process.
        self.assertEqual((self.store.records["conversation-1"]["agent"], self.store.records["conversation-1"]["folderSession"]), ("bob", "bob"))
        self.closed(self.note("And now?"))
        self.assertEqual((len(self.log("start")), [entry["sid"] for entry in self.log("prompt")]), (1, ["conversation-1"] * 2))
        self.assertEqual(self.lines()[-1]["cost"], 0.05)

    def test_a_bob_with_lines_of_its_own_gets_the_cost_on_the_last_one(self):
        batch = self.bob / "line.json"
        batch.write_text(json.dumps([{"op": "add", "collection": "talk", "data": {"stream": "card", "who": "claude", "kind": "answer", "text": "Mine.", "at": after(0)}}]))
        self.plan([{"tool": "board.py"}, {"board": ["batch", str(batch)]}, {"say": "Written on the card."}])
        self.closed(self.note("Write it yourself"))
        self.assertEqual([(line["text"], line["cost"]) for line in self.lines()], [("Mine.", 0.05)], self.log("board"))
        # The Stop hook kept the turn's text for Full text, as for a prompt of the person's.
        self.assertEqual([doc["data"]["text"] for doc in self.store.listing("turns")], ["Written on the card."])

    def test_a_reply_with_files_goes_with_its_images(self):
        folder = self.project / ".claude" / "board" / "attachments"
        folder.mkdir()
        picture, text = "a" * 20 + ".png", "b" * 20 + ".txt"
        (folder / picture).write_bytes(b"not much of a picture")
        (folder / text).write_bytes(b"words")
        self.closed(self.note("See these", files=[{"id": picture, "name": "shot.png", "type": "image/png", "size": 21}, {"id": text, "name": "a.txt", "type": "text/plain", "size": 5}]))
        prompt, = self.log("prompt")
        self.assertEqual(prompt["prompt"][1:], [{"type": "image", "mimeType": "image/png", "data": len(base64.b64encode(b"not much of a picture"))}])
        self.assertIn(str(folder / text), prompt["context"])

    def test_only_the_persons_replies_start_a_turn(self):
        self.put("streams", "late", title="Due", no=3, state="blocked", blocked="Iris", owner="bob", due=after(-60))
        self.note("From a teammate", askedBy="team", by={"id": "alice", "name": "Alice"})
        self.note("For the home session", card="other")
        self.stays(lambda: not self.log())
        self.closed(self.note("Mine"))
        self.assertEqual(len(self.log("prompt")), 1)

    def test_a_card_moved_to_the_session_and_an_answer_to_the_boards_own_question_start_one(self):
        status, answer = self.call("POST", "/api/move-area", {"card": "other", "session": "bob", "subs": False})
        self.assertEqual(status, 200, answer)
        self.closed(answer["item"])
        self.assertIn("Moved to bob", self.log("prompt")[0]["context"])
        self.assertEqual((self.lines("other")[-1]["text"], len(self.store.driver.recent_turns())), ("Done.", 1))
        unblock = self.note("Then go on, please", kind="team", askedBy="team")  # as the team link asks it: written by no teammate
        self.closed(unblock)
        self.assertEqual(len(self.log("prompt")), 2)

    def test_a_write_wakes_only_the_sessions_with_work(self):
        self.closed(self.note("One"))
        session, steps = self.store.driver.sessions["bob"], []
        self.assertTrue(wait_until(lambda: not session.changed.is_set() and session.view["state"] == "waiting", 5))
        self.stays(lambda: True, 1.3)
        with mock.patch.object(session, "step", lambda: steps.append(1)):
            self.put("streams", "other", "update", title="Another title")
            self.stays(lambda: not steps, 1)

    def test_nothing_starts_while_the_board_cannot_run_bob(self):
        self.switch(False)
        note = self.note("Anyone?")
        self.stays(lambda: not self.log())
        self.assertNotIn("seenAt", self.item(note))
        self.switch(True)
        self.closed(note)

    def test_a_conversation_used_elsewhere_is_opened_again_and_a_deleted_one_replaced(self):
        self.closed(self.note("One"))
        self.store.note_hook("conversation-1", "prompt", "bob", str(self.project), "bob")
        self.store.records["conversation-1"]["prompt"] = after(5)
        self.closed(self.note("Two"))
        self.assertEqual((len(self.log("start")), [entry["sid"] for entry in self.log("load")]), (2, ["conversation-1"]))
        self.assertEqual(self.lines()[-1]["cost"], 0.05)  # not the 0.1 of the whole conversation
        kept = self.bob / "kept.json"
        kept.write_text(json.dumps(dict(json.loads(kept.read_text()), sessions=[])))
        self.store.records["conversation-1"]["prompt"] = after(5)
        self.closed(self.note("Three"))
        self.assertEqual([entry["sid"] for entry in self.log("prompt")], ["conversation-1", "conversation-1", "conversation-2"])

    def test_the_process_ends_after_its_idle_time(self):
        with mock.patch.object(board_driver, "IDLE_SECONDS", 1):
            self.closed(self.note("One"))
            self.assertEqual(self.log("end"), [])
            self.assertTrue(wait_until(lambda: self.log("end") and not self.store.driver.sessions, 5))
        self.closed(self.note("Two"))
        self.assertEqual([entry["sid"] for entry in self.log("load")], ["conversation-1"])


class SettleTest(DriverTest):
    SETTLE = 3

    def test_two_replies_within_three_seconds_share_one_turn(self):
        self.put("streams", "second", title="Another", no=3, state="done", owner="bob")
        first = self.note("One")
        self.stays(lambda: not self.log("prompt"), 2)
        second = self.note("Two", card="second")
        self.closed(first, second)
        prompt, = self.log("prompt")
        self.assertIn("2 replies wait.", prompt["context"])
        self.assertEqual([(line["text"], line["item"], line.get("cost")) for line in self.lines() + self.lines("second")], [("Done.", first, 0.05), ("Done.", second, None)])
        self.assertEqual((self.state(), self.state("second")), ("idle", "done"))


class AskTest(DriverTest):
    def test_a_permission_request_is_an_ask_whose_answer_goes_back(self):
        self.plan([{"say": "First the date."}, {"permit": "date -u"}, {"say": "It is noon."}])
        note = self.note("What time is it?")
        ask, item = self.the_ask("Bob asks: date -u")
        self.assertEqual((item["kind"], item["options"], item["blocks"][0], item["n"]), ("decision", ["Allow once", "Always allow", "Reject"], {"t": "code", "v": "date -u"}, 2))
        self.assertEqual((self.state(), self.lines()[-1]["text"], self.lines()[-1]["item"]), ("you", "Bob asks: date -u", ask))
        self.assertTrue(self.store.driver.busy())
        self.answer(ask, "Allow once")
        self.closed(note, ask)
        self.assertEqual([entry["result"] for entry in self.log("answer")], [{"outcome": {"outcome": "selected", "optionId": "allow"}}])
        self.assertEqual((self.lines()[-1]["text"], self.state()), ("It is noon.", "idle"))
        # The answer to the ask started no turn, and no session is handed it.
        self.stays(lambda: len(self.log("prompt")) == 1)
        self.assertFalse(self.store.driver.busy())

    def test_a_long_command_shows_whole(self):
        command = "echo " + "x" * 5000 + " && rm -r build"
        self.plan([{"permit": command}])
        self.note("Go")
        self.assertTrue(wait_until(lambda: self.asks(), 10))
        item = self.asks()[0][1]
        self.assertEqual(item["blocks"][0]["v"], command)
        self.assertLess(len(item["title"]), 140)

    def test_a_reply_changed_during_the_turn_waits_for_the_next(self):
        self.plan([{"permit": "a"}], [{"say": "As you changed it."}])
        note = self.note("Do this")
        ask, _ = self.the_ask("Bob asks: a")
        self.reply(note, text="No, do that")  # which withdraws the question (test_aside_0480.py)
        self.closed(note, ask)
        self.assertEqual(len(self.log("prompt")), 2)
        self.assertIn("No, do that", self.log("prompt")[1]["context"])

    def test_an_edit_shows_its_path(self):
        self.plan([{"permit": "Edit a file", "call": {"rawInput": {}, "locations": [{"path": "/tmp/a.txt"}]}}])
        self.note("Edit it")
        _, item = self.the_ask("Bob asks: Edit a file")
        self.assertEqual(item["blocks"][0], {"t": "code", "v": "/tmp/a.txt"})

    def test_the_hooks_and_a_waiter_leave_the_ask_to_the_board(self):
        ask = {"id": "a", "stream": "card", "status": "answered", "repliedAt": after(0), "drive": {"session": "bob"}}
        docs = {"streams": [{"id": "card", "owner": "bob"}], "items": [ask, dict(ask, id="b", drive=None)]}
        self.assertEqual([item["id"] for _, item in board.waiting_replies(docs, "bob", "home")], ["b"])

    def test_an_answer_from_the_phone_goes_back(self):
        self.plan([{"permit": "date -u"}, {"say": "Done."}])
        note = self.note("Go")
        ask, _ = self.the_ask("Bob asks: date -u")
        self.assertEqual(self.phone(ask, "C"), "recorded")
        self.closed(note, ask)
        self.assertEqual(self.log("answer")[0]["result"]["outcome"]["optionId"], "reject")

    def test_a_question_takes_a_choice_or_words(self):
        self.plan([{"form": COLOUR}, {"form": COLOUR}, {"form": dict(COLOUR, requestedSchema={"properties": {"many": {"type": "array", "items": {"enum": ["x", "y"]}}}, "required": ["many"]})}])
        note = self.note("Ask me")
        for choice, words, given in (("blue", "", {"answer": "b"}), ("red", "but a dark one", {"answer": "r", "other": "red: but a dark one"}), ("y", "", {"many": ["y"]})):
            ask, item = self.the_ask("Bob asks: Which colour do you like?")
            self.assertEqual(item["kind"], "question")
            self.answer(ask, choice, words)
            self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed", 5))
            # The item closes when the answer goes out, and the stand-in Bob writes it down a moment later.
            wait_until(lambda: self.log("answer") and self.log("answer")[-1]["result"].get("content") == given, 5)
            self.assertEqual(self.log("answer")[-1]["result"], {"action": "accept", "content": given})
        self.closed(note)

    def test_a_form_the_board_cannot_show_is_declined_with_a_line(self):
        self.plan([{"form": {"mode": "form", "message": "How many?", "requestedSchema": {"properties": {"n": {"type": "integer"}}}}}, {"say": "Then not."}])
        self.closed(self.note("Ask me"))
        self.assertEqual(self.log("answer")[0]["result"], {"action": "decline"})
        self.assertIn("a form the board cannot show, and the board declined it: How many?", self.lines()[0]["text"])
        self.assertEqual(self.lines()[1]["text"], "Then not.")


class ConsentTest(DriverTest):
    """Bob is allowed something only when the person pressed that button for that very request, and said nothing else."""

    def results(self):
        return [entry["result"] for entry in self.log("answer")]

    def test_no_general_write_answers_an_ask(self):
        self.plan([{"permit": "rm -r build"}])
        self.note("Clean up")
        ask, item = self.the_ask("Bob asks: rm -r build")
        yes = {"status": "answered", "choice": "Allow once", "reply": "", "repliedAt": after(0)}
        change = lambda **more: self.call("POST", "/api/write", dict({"writes": [dict({"op": "update", "collection": "items", "doc_id": ask, "data": yes}, **more.pop("write", {}))]}, **more))[0]
        self.assertEqual([change(), change(write={"op": "set"}), change(write={"op": "delete"}), change(restore=True), change(phone=True, write={"data": dict(yes, drive=None)}),
                          change(write={"op": "add", "doc_id": None, "data": dict(yes, stream="card", drive={"session": "bob"})})], [403] * 6)
        # board.py says so before it writes, for the readable id too, and Bob's own board.py reads no phone page.
        batch = self.bob / "batch.json"
        batch.write_text(json.dumps([{"op": "update", "collection": "streams", "doc_id": "card", "data": {"title": "Changed"}}, {"op": "delete", "collection": "items", "doc_id": "W1-D2"}]))
        for command in (["update", "items", ask, "--data", json.dumps(yes)], ["update", "items", "W1-D2", "--data", json.dumps(yes)], ["set", "items", ask, "--data", json.dumps(yes)], ["batch", str(batch)]):
            done = self.cli(*command)
            self.assertEqual((done.returncode, "Only the person answers it" in done.stderr), (1, True), done.stdout + done.stderr)
        with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "bob"}):
            self.assertIn("must come from the person", self.cli("mirror", "--session", "bob", "--replies", "none").stderr)
        self.assertEqual((self.item(ask), self.store.get("streams", "card")["data"]["title"], self.results(), self.log("ran")), (item, "A card", [], []))
        self.assertTrue(self.answer(ask, "Reject"))
        self.assertTrue(wait_until(lambda: self.results(), 5))

    def test_a_choice_with_words_runs_nothing_and_asks_again(self):
        self.plan([{"permit": "rm -r build"}, {"say": "Then not."}])
        note = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -r build")
        for way in (self.phone, self.answer):
            said = "but keep the logs, " + way.__name__
            way(ask, "A" if way == self.phone else "Allow once", said)
            self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "open" and said in (self.item(ask).get("answer") or ""), 5), self.item(ask))
            self.assertIn("Nothing was run on that.", self.item(ask)["answer"])
            self.assertEqual((self.item(ask)["choice"], self.item(ask)["reply"], self.results()), ("", "", []))
        self.answer(ask, "", "yes, do it")
        self.assertTrue(wait_until(lambda: "yes, do it" in self.item(ask)["answer"], 5))
        self.assertEqual((self.results(), self.log("ran")), ([], []))
        self.assertEqual(self.phone(ask, "C"), "recorded")
        self.closed(note, ask)
        self.assertEqual(self.results(), [{"outcome": {"outcome": "selected", "optionId": "reject"}}])

    def test_options_of_one_name_are_told_apart(self):
        self.plan([{"permit": "a", "options": [["allow", "Allow", "allow_once"], ["allow_all", "Allow", "allow_always"], ["no", "No", "reject_once"]]}])
        note = self.note("Go")
        ask, item = self.the_ask("Bob asks: a")
        self.assertEqual(item["options"], ["Allow", "Allow (another)", "No"])
        self.answer(ask, "Allow")
        self.closed(note)
        self.assertEqual(self.results()[0]["outcome"]["optionId"], "allow")

    def test_an_ask_shows_everything_that_runs(self):
        self.plan([{"permit": "make", "short": True, "call": {"rawInput": {"command": "make all", "cwd": "/etc", "env": {"FORCE": "1"}}}}], [{"permit": "Odd", "call": {"rawInput": None}}])
        note = self.note("Build")
        ask, item = self.the_ask("Bob asks: make")
        self.assertEqual([item["blocks"][0]["v"], json.loads(item["blocks"][1]["v"])], ["make all", {"cwd": "/etc", "env": {"FORCE": "1"}}])
        self.answer(ask, "Reject")
        self.closed(note)
        self.note("Again")
        self.assertEqual(self.the_ask("Bob asks: Odd")[1]["blocks"][0]["v"], "It does not say what it would run.")

    def test_a_late_answer_is_kept_and_starts_no_turn(self):
        self.plan([{"permit": "date -u"}])
        note = self.note("Go")
        ask, copied = self.the_ask("Bob asks: date -u")
        self.answer(ask, "Reject")
        self.closed(note, ask)
        self.assertEqual(self.phone(ask, "A", "go ahead", copied), "unpassed")
        self.assertFalse(self.answer(ask, "Allow once"))
        self.stays(lambda: len(self.log("prompt")) == 1)
        self.assertEqual((self.log("ran"), len(self.results())), ([], 1))
        self.assertIn("after this ask closed: Bob asks: date -u: Allow once go ahead. It was not passed on.", [doc["data"]["text"] for doc in self.store.listing("log")][0])
        self.assertIn("Allow once\n(Sent after the ask closed: it was not passed on.)", [doc["data"]["text"] for doc in self.store.listing("talk")])

    def test_teammates_see_nothing_of_an_ask(self):
        secret = "curl -H 'X-River-Token: " + "abcdef0123456789abcdef'"
        self.plan([{"permit": secret}])
        note = self.note("Go")
        self.assertTrue(wait_until(lambda: self.asks(), 10))
        ask = self.asks()[0][0]
        form = lambda: board_share.shared_form("card", self.store.get("streams", "card")["data"], [doc["data"] for doc in self.store.listing("items")], "public")
        self.assertEqual(form()["asks"], 0)
        self.answer(ask, "Allow once")
        self.closed(note)
        self.assertEqual((form()["decisions"], board_share.findings(form())), ([], []))
        self.assertNotIn("curl", json.dumps(form()))
        self.put("items", "own", stream="card", kind="decision", askedBy="claude", title="Ours", choice="Yes", status="closed", repliedAt=after(0))
        self.assertEqual([decision["title"] for decision in form()["decisions"]], ["Ours"])


class StopTest(DriverTest):
    """What stops the board, and what it does then."""

    def test_bob_ending_during_an_ask_closes_it_and_hands_the_reply_over_once_more(self):
        self.plan([{"permit": "rm x"}, {"die": True}], [{"say": "Better now."}])
        note = self.note("Try")
        ask, _ = self.the_ask("Bob asks: rm x")
        os.kill(self.log("start")[0]["pid"], signal.SIGKILL)
        self.closed(note, ask)
        self.assertEqual(self.item(ask)["answer"], "Bob stopped waiting.")
        self.assertEqual([entry["prompt"][0]["text"] for entry in self.log("prompt")], [words + " " + board_parts.rule(["W1"]) for words in (board_driver.PROMPT, board_driver.PROMPT_AGAIN)])
        self.assertIn("Try", self.log("prompt")[1]["context"])
        self.assertEqual((self.lines()[-1]["text"], self.state()), ("Better now.", "idle"))

    def test_an_answer_bob_did_not_get_any_more_says_so(self):
        self.put("items", "left", stream="card", kind="question", askedBy="claude", title="Bob asks: Which?", status="answered", reply="the red one", drive={"session": "bob", "state": "idle"})
        self.assertTrue(wait_until(lambda: self.item("left")["status"] == "closed", 5))
        self.assertEqual((self.item("left")["answer"], self.item("left")["reply"]), ("Bob stopped waiting. Your answer did not reach it.", "the red one"))
        self.stays(lambda: not self.log())

    def test_a_second_end_asks_the_person(self):
        self.plan([{"say": "Hm"}, {"die": True}], [{"say": "Hm"}, {"die": True}], [{"say": "Third time."}])
        note = self.note("Try")
        ask, item = self.the_ask("Bob could not finish")
        self.assertIn("stopped twice", item["blocks"][0]["v"])
        self.stays(lambda: len(self.log("prompt")) == 2)
        self.assertEqual(self.state(), "you")
        self.answer(ask, "Try again")
        self.closed(note, ask)
        self.assertEqual(self.lines()[-1]["text"], "Third time.")

    def test_a_failure_of_bobs_can_be_left(self):
        self.plan([{"say": "Hm"}, {"error": {"code": -32603, "message": "Internal error", "data": {"details": "The model is gone"}}}])
        note = self.note("Try")
        ask, item = self.the_ask("Bob could not finish")
        self.assertEqual(item["blocks"], [{"t": "p", "v": "The model is gone"}])
        self.answer(ask, "Leave it")
        self.closed(note, ask)
        self.stays(lambda: len(self.log("prompt")) == 1)
        self.assertEqual(self.state(), "idle")

    def test_a_card_deleted_during_the_turn_ends_it(self):
        self.put("streams", "second", title="Another", no=3, state="idle", owner="bob")
        # The line about the form Bob sends next has no card to go on.
        self.plan([{"permit": "a"}, {"form": {"mode": "form", "message": "How many?", "requestedSchema": {"properties": {"n": {"type": "integer"}}}}}])
        self.note("Try", card="second")
        ask, _ = self.the_ask("Bob asks: a")
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "second"}])
        self.answer(ask, "Reject")
        self.assertTrue(wait_until(lambda: not self.store.driver.kept["turns"], 10))
        self.closed(self.note("The next one"))
        self.assertEqual(self.lines()[-1]["text"], "Done.")

    def test_a_turn_that_had_started_a_tool_is_not_run_again_by_itself(self):
        self.plan([{"permit": "make deploy"}, {"die": True}], [{"tool": "make"}, {"until": "never"}], [{"say": "Checked."}])
        note = self.note("Deploy")
        self.answer(self.the_ask("Bob asks: make deploy")[0], "Allow once")
        self.assertTrue(wait_until(lambda: self.asks(), 10))
        ask, item = self.the_ask("Bob could not finish")
        self.assertIn("after it had started: make deploy. That may have run", item["blocks"][0]["v"])
        self.stays(lambda: len(self.log("prompt")) == 1)
        # The same when the server stops, and a tool that takes long is no silence.
        with mock.patch.object(board_driver, "SILENT_SECONDS", 1):
            self.answer(ask, "Try again")
            self.assertTrue(wait_until(lambda: (self.store.driver.kept["turns"].get("bob") or {}).get("tool") == "make", 10))
            self.stays(lambda: not self.asks(), 6)  # ending a silent one takes 3 s more
        self.stop_board(self.server)
        self.open_board()
        ask, item = self.the_ask("Bob could not finish")
        self.assertIn("after it had started: make.", item["blocks"][0]["v"])
        self.stays(lambda: len(self.log("prompt")) == 2)
        self.answer(ask, "Try again")
        self.closed(note, ask)

    def test_a_hold_goes_on_only_for_its_own_option(self):
        self.flag("signed_out")
        note = self.note("Hello?")
        ask, _ = self.the_ask("Sign in to Bob")
        self.flag("signed_out", False)
        self.assertEqual(self.phone(ask, "", "not today"), "recorded")
        self.assertTrue(wait_until(lambda: "not today" in (self.item(ask).get("answer") or ""), 5), self.item(ask))
        self.stays(lambda: self.item(ask)["status"] == "open" and not self.log("prompt"))
        # With its option, words are for Bob: they go along as a note.
        self.assertEqual(self.phone(ask, "A", "and be brief"), "recorded")
        self.closed(note, ask)
        self.assertIn("and be brief", self.log("prompt")[0]["context"])
        self.assertEqual({doc["data"]["status"] for doc in self.store.listing("items")}, {"closed"})

    def test_leave_it_leaves_only_what_the_hold_was_about(self):
        self.plan([{"say": "Hm"}, {"error": {"code": -32603, "message": "The model is gone"}}], [{"say": "The second."}])
        first = self.note("One")
        ask, _ = self.the_ask("Bob could not finish")
        second = self.note("Two")
        self.answer(ask, "Leave it")
        self.closed(first, second, ask)
        self.assertEqual(len(self.log("prompt")), 2)
        self.assertNotIn("One", self.log("prompt")[1]["context"])
        self.assertEqual([line["item"] for line in self.lines() if line["kind"] == "answer"], [second])

    def test_a_silent_bob_is_ended(self):
        self.plan([{"say": "Hm"}, {"until": "never"}])
        with mock.patch.object(board_driver, "SILENT_SECONDS", 1):
            note = self.note("Try")
            self.closed(note)
        self.assertEqual(len(self.log("prompt")), 2)

    def test_the_server_restarting_during_a_turn_takes_it_up_again(self):
        self.plan([{"permit": "date -u"}], [{"say": "After the restart."}])
        note = self.note("Try")
        ask, _ = self.the_ask("Bob asks: date -u")
        self.stop_board(self.server)
        self.assertEqual(len(self.log("end")), 1)
        self.open_board()
        self.closed(note, ask)
        self.assertEqual((self.item(ask)["answer"], self.lines()[-1]["text"]), ("Bob stopped waiting.", "After the restart."))
        self.assertEqual([entry["sid"] for entry in self.log("prompt")], ["conversation-1"] * 2)

    def test_a_signed_out_bob_is_one_ask_and_no_retry(self):
        self.flag("signed_out")
        note = self.note("Hello?")
        ask, item = self.the_ask("Sign in to Bob")
        self.assertEqual((item["kind"], item["options"], item["blocks"][1]), ("action", ["Try again", "Leave it"], {"t": "code", "v": "bob"}))
        self.note("Hello again?")
        self.stays(lambda: len(self.log("start")) == 1 and len(self.asks()) == 1)
        self.flag("signed_out", False)
        self.answer(ask, "Try again")
        self.closed(note, ask)

    def test_a_busy_conversation_is_tried_again_and_then_asked_about(self):
        self.flag("busy")
        note = self.note("Hello?")
        view = lambda: self.store.driver.view().get("bob", {})
        self.assertTrue(wait_until(lambda: len(self.log("busy")) >= 2, 10))
        since = view().get("since")
        self.assertEqual(view(), {"state": "busy", "line": "Bob is busy in another window", "cards": ["card"], "since": since, "do": "Let it finish there, or stop it"})
        self.assertLessEqual(self.item(note)["repliedAt"], since)
        self.stays(lambda: view()["since"] == since)  # since the first try, not the last
        self.assertNotIn("seenAt", self.item(note))
        self.flag("busy", False)
        self.closed(note)
        self.flag("busy")
        # Nothing else that happens on the board brings the next try forward.
        with mock.patch.object(board_driver, "BUSY_RETRY_SECONDS", 3):
            tries, note = len(self.log("busy")), self.note("Hello?")
            self.assertTrue(wait_until(lambda: len(self.log("busy")) == tries + 1, 10))
            for n in range(5):
                self.put("streams", "other", "update", title="Change " + str(n))
            self.stays(lambda: len(self.log("busy")) == tries + 1)
        self.flag("busy", False)
        self.closed(note)
        self.flag("busy")
        with mock.patch.object(board_driver, "BUSY_GIVE_UP_SECONDS", 1):
            note = self.note("Hello?")
            ask, _ = self.the_ask("Bob is busy in another window")
        tries = len(self.log("busy"))
        self.stays(lambda: len(self.log("busy")) == tries)
        # Bob's other window reads the reply at its own prompt: nothing waits any more.
        self.put("items", note, "update", seenAt=after(1))
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed", 5))

    def test_an_older_bob_a_missing_one_and_one_without_the_hooks_say_so(self):
        self.plan(version="2.1.0")
        note = self.note("Hello?")
        ask, item = self.the_ask("Update Bob")
        self.assertIn("Bob 2.2 or later, and this one is 2.1.0", item["blocks"][0]["v"])
        command = self.bob / "bin" / "bob"
        command.rename(command.with_name("away"))
        with mock.patch.dict(os.environ, {"PATH": str(command.parent)}):
            self.answer(ask, "Try again")
            self.assertTrue(wait_until(lambda: self.asks() and self.asks()[0][0] != ask, 5))
            ask, _ = self.the_ask("Install Bob")
        command.with_name("away").rename(command)
        self.plan(hooks=False)
        self.answer(ask, "Try again")
        self.assertTrue(wait_until(lambda: self.asks() and self.asks()[0][0] != ask, 10))
        ask, item = self.the_ask("Install river-board's hooks for Bob")
        self.assertIn("init --agent bob --yes", item["blocks"][1]["v"])
        self.assertNotIn("seenAt", self.item(note))
        self.plan()
        self.answer(ask, "Try again")
        self.closed(note)

    def test_a_bob_that_only_ends_and_whose_version_nobody_knows(self):
        """As a Bob 1 does, which does not know `acp`, behind a command from which no package is found."""
        (self.bob / "bin" / "bob").write_text("#!/bin/sh\nexit 1\n")
        self.note("Hello?")
        _, item = self.the_ask("Bob could not finish")
        self.assertTrue(item["blocks"][0]["v"].endswith("Bob did not start: the program ended. The board needs Bob 2.2 or later, and no file says which version this one is."), item["blocks"])

    def test_the_limit_of_turns_an_hour(self):
        self.switch(True, turnsPerHour=2)
        self.closed(self.note("One"))
        self.closed(self.note("Two"))
        third = self.note("Three")
        ask, item = self.the_ask("Bob ran 2 turns in the last hour")
        self.stays(lambda: len(self.log("prompt")) == 2)
        self.answer(ask, "Run 2 more")
        self.closed(third, ask)
        self.closed(self.note("Four"))
        fifth = self.note("Five")
        ask, _ = self.the_ask("Bob ran 2 turns in the last hour")
        # An hour later it goes on by itself.
        self.store.driver.kept["started"] = [after(-3700), after(-3600)]
        self.put("streams", "other", "update", title="Any change")
        self.closed(fifth, ask)
        self.assertEqual(self.item(ask)["answer"], "It went on by itself.")

    def test_two_sessions_do_not_pass_the_limit_together(self):
        side = Path(tempfile.mkdtemp(prefix="board-side-"))
        (side / ".claude").mkdir()
        (side / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(self.project), "session": "side"}))
        self.store.note_hook("gone", "prompt", "bob", str(side), "side")
        self.put("streams", "theirs", title="Theirs", no=3, state="idle", owner="side")
        self.switch(True, turnsPerHour=1)
        self.plan([{"until": "go"}], [{"say": "Later."}])
        notes = [self.note("One"), self.note("Two", card="theirs")]
        ask, _ = self.the_ask("Bob ran 1 turns in the last hour")
        self.assertTrue(wait_until(lambda: self.log("prompt"), 10))
        self.stays(lambda: len(self.log("prompt")) == 1)
        self.flag("go")
        self.answer(ask, "Run 1 more")
        self.closed(*notes, ask)
        self.assertEqual((len(self.log("prompt")), len({entry["sid"] for entry in self.log("prompt")})), (2, 2))

    def test_a_turn_that_never_began_gives_its_place_back(self):
        self.flag("signed_out")
        self.note("Hello?")
        self.the_ask("Sign in to Bob")
        self.assertTrue(wait_until(lambda: self.store.driver.kept["started"] == [], 5))

    def test_switching_off_takes_the_hold_away(self):
        self.flag("signed_out")
        self.note("Hello?")
        ask, _ = self.the_ask("Sign in to Bob")
        self.switch(False)
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "closed", 5))
        self.assertEqual((self.state(), self.asks()), ("idle", []))


class Wave2Test(DriverTest):
    """Where the board running Bob meets 0.41.1: the Stop hook that restarts a waiter, and the hooks that find a board."""

    CLAUDE = "aaaaaaaa-0000-4000-8000-000000000001"

    def stop_hook(self, agent_name, **environment):
        """What the Stop hook of the Claude conversation prints, with no waiter among its background tasks."""
        hook = {"session_id": self.CLAUDE, "cwd": str(self.project), "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": "", "background_tasks": []}
        with mock.patch.dict(os.environ, dict(environment, RIVER_BOARD_AGENT=agent_name)):
            return board_hooks.stop(hook)

    def test_nobody_is_told_to_restart_a_waiter_of_a_session_the_board_runs(self):
        # A Claude Code conversation once listened as bob. Bob works under the name now.
        self.store.close_stream(self.store.open_stream("waiter", "bob", self.CLAUDE, str(self.project)))
        self.store.records[self.CLAUDE]["names"]["bob"].update(since=after(-900), heard=after(-900))
        self.store.note_hook("conversation-0", "start", "bob", str(self.project), "bob")
        self.closed(self.note("One"))
        self.assertEqual(board.ping(board.read_server_file(self.project))["driven"], ["bob"])
        self.assertEqual(self.stop_hook("claude"), "")
        folder = self.project.resolve()
        resumed = lambda: board_hooks.board_line(agent_claude, {"source": "resume"}, self.CLAUDE, folder, board.read_server_file(folder))
        self.assertEqual(resumed(), "")
        self.assertEqual(self.stop_hook("bob", RIVER_BOARD_DRIVEN=str(self.project), RIVER_BOARD_SESSION="bob"), "")
        # Neither the rows nor the check call it unheard or without hooks.
        self.assertEqual({row["noHooks"] for row in self.store.session_rows() if row["name"] == "bob"}, {False})
        self.assertEqual(board_doctor.waiter_line(agent_claude, {"driven": ["bob"]}, "bob")["state"], "n/a")
        # With the switch off the waiter is wanted again, as in 0.41.1.
        self.switch(False)
        self.assertIn("your waiter for session bob", self.stop_hook("claude"))
        self.assertIn("as session bob", resumed())

    def test_the_hooks_of_a_bob_the_board_started_reach_this_board_only(self):
        asked = []

        class Other(BaseHTTPRequestHandler):
            def do_POST(self):
                asked.append(self.path)
                self.send_error(500)
            do_GET = do_POST

            def log_message(self, *args):
                pass
        other = HTTPServer(("127.0.0.1", 0), Other)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        # Bob's folder has a board of its own by now, a registered one that records the conversation too.
        side = Path(tempfile.mkdtemp(prefix="board-other-")).resolve()
        (side / ".claude" / "board").mkdir(parents=True)
        (side / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": "Other", "session": "home"}))
        (side / ".claude" / "board" / "server.json").write_text(json.dumps({"port": other.server_port, "token": "t", "pid": 1}))
        (side / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"bob": "conversation-9"}))
        (self.board_home / "boards").mkdir(exist_ok=True)
        (self.board_home / "boards" / "other.json").write_text(json.dumps({"project": str(side), "title": "Other", "session": "home"}))
        (self.bob / "kept.json").write_text(json.dumps({"sessions": ["conversation-9"]}))
        self.store.note_hook("conversation-9", "prompt", "bob", str(side), "bob")
        line = self.bob / "line.json"
        line.write_text(json.dumps([{"op": "add", "collection": "talk", "data": {"stream": "card", "who": "claude", "kind": "update", "text": "From its shell.", "at": after(0)}}]))
        self.plan([{"board": ["batch", str(line)]}, {"say": "Here."}])
        note = self.note("Where are you?")
        self.closed(note)
        self.assertEqual((Path(self.log("start")[0]["folder"]).resolve(), self.log("prompt")[0]["sid"], self.log("board")[0]["code"]), (side, "conversation-9", 0), self.log("board"))
        self.assertIn("Where are you?", self.log("prompt")[0]["context"])
        self.assertEqual([(text["text"], text.get("cost"), text.get("sid")) for text in self.lines()], [("From its shell.", 0.05, "conversation-9")])
        self.assertEqual([doc["data"]["text"] for doc in self.store.listing("turns")], ["Here."])
        self.assertEqual(asked, [])


class SessionTest(DriverTest):
    def test_the_agent_behind_a_name_and_its_conversation(self):
        adapter = lambda name: getattr(self.store.driver.adapter_of(name), "NAME", None)
        self.assertEqual((adapter("bob"), adapter("home"), adapter("side")), ("bob", None, None))
        side = Path(tempfile.mkdtemp(prefix="board-side-"))
        self.store.note_hook("s-1", "prompt", "bob", str(side), "side")
        self.store.note_hook("s-2", "stop", "claude", str(self.project), "side")
        self.assertEqual((adapter("side"), self.store.driver.conversation("side")[:2]), ("bob", ("s-1", str(side))))
        # A waiter that listens now has the name, whatever the record says.
        stream = self.store.open_stream("waiter", "side")
        self.assertIsNone(adapter("side"))
        self.store.close_stream(stream)
        # A Claude Code session that listens under the name later has it.
        self.store.records["s-2"]["names"] = {"side": {"heard": after(60)}}
        self.assertIsNone(adapter("side"))
        del self.store.records["s-2"]["names"]
        side.rmdir()
        self.assertEqual(self.store.driver.conversation("side"), (None, str(self.project), ""))

    def test_a_recurring_card_keeps_its_state_and_a_parked_one_gets_it_back(self):
        self.put("streams", "often", title="Often", no=3, owner="bob", state="parked", waitingOn="its run", due=after(3600), atDue="check", repeat={"every": "daily", "at": "09:00", "tz": "UTC"})
        self.put("streams", "parked", title="Parked", no=4, owner="bob", state="parked", waitingOn="a run", due=after(3600), atDue="check")
        self.plan([{"permit": "a"}], [{"permit": "b"}])
        for card, during in (("often", "parked"), ("parked", "you")):
            note = self.note("Go", card=card)
            self.assertTrue(wait_until(lambda: self.asks(), 5))
            self.assertEqual(self.state(card), during)
            self.answer(self.asks()[0][0], "Reject")
            self.closed(note)
            self.assertEqual(self.state(card), "parked")


class ThreadTest(DriverTest):
    def test_a_session_found_cannot_retire_before_it_is_woken(self):
        driver, done = self.store.driver, []
        session = board_driver.Session(driver, "bob", board_driver.driven_adapters()[0])

        class Watched(dict):
            def get(self, name, default=None):
                found = super().get(name, default)
                threading.Thread(target=lambda: done.append(driver.retire(session)), daemon=True).start()
                time.sleep(0.2)  # the thread would retire now, if it could
                return found
        driver.sessions = Watched(bob=session)
        with mock.patch.object(driver, "names_with_work", lambda: {"bob": True}):
            driver.look()
        self.assertTrue(wait_until(lambda: done, 5))
        self.assertEqual((done[0], "bob" in driver.sessions), (False, True))

    def test_every_bob_is_told_to_end_at_once(self):
        folder = tempfile.mkdtemp(prefix="board-slow-")
        slow = lambda: AcpClient([sys.executable, "-c", "import time; time.sleep(60)"], folder, dict(os.environ))
        clients = [slow() for _ in range(3)]
        self.store.driver.sessions = {str(n): mock.Mock(client=client) for n, client in enumerate(clients)}
        with mock.patch.object(board_driver, "STOP_SECONDS", 1):
            started = time.monotonic()
            self.store.driver.stop()
        self.assertLess(time.monotonic() - started, 2)
        self.assertNotIn(None, [client.process.poll() for client in clients])

    def test_hooks_that_run_at_once_all_keep_what_they_handed_over(self):
        folder = self.project / ".claude" / "board"
        script = "import sys; sys.path.insert(0, sys.argv[1]); import board_hooks, pathlib\nfor n in range(15): board_hooks.note_handed(pathlib.Path(sys.argv[2]), sys.argv[3], ['k' + str(n)])"
        hooks = [subprocess.Popen([sys.executable, "-c", script, str(TESTS.parent / "skills" / "board"), str(folder), "s-" + str(n)]) for n in range(6)]
        self.assertEqual([hook.wait(30) for hook in hooks], [0] * 6)
        handed = board_hooks.read_handed(folder)
        self.assertEqual({sid: len(keys) for sid, keys in handed.items()}, {"s-" + str(n): 15 for n in range(6)})


class KilledServerTest(BoardTest):
    """The real server process, killed in the middle of a turn: Bob ends with it, and the next server takes the turn up."""

    def test_a_killed_server(self):
        bob = Path(tempfile.mkdtemp(prefix="board-fakebob-"))
        (bob / "bin").mkdir()
        stand_in(bob / "bin" / "bob", TESTS / "fake_bob.py")
        (bob / "plan.json").write_text(json.dumps({"turns": [[{"permit": "date -u"}], [{"say": "After the kill."}]]}))
        for name in OUTSIDE:
            os.environ.pop(name, None)
        os.environ.update(FAKE_BOB=str(bob), PATH=str(bob / "bin") + os.pathsep + os.environ["PATH"])
        items = lambda: {doc["data"]["title"]: doc["data"] for doc in self.call("GET", "/api/docs/items")[1]["docs"]}
        log = lambda: [json.loads(line)["what"] for line in (bob / "log.jsonl").read_text().splitlines()]
        server = self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "card", "data": {"title": "A card", "no": 1, "state": "idle", "owner": "bob"}},
                   {"op": "add", "collection": "items", "data": {"stream": "card", "kind": "question", "askedBy": "you", "title": "Go", "reply": "Go", "status": "answered", "repliedAt": after(0)}})
        self.assertTrue(wait_until(lambda: "Bob asks: date -u" in items(), 15))
        server.kill()
        server.wait()
        self.assertTrue(wait_until(lambda: "end" in log(), 5), "Bob outlived the server")
        self.start_server()
        self.assertTrue(wait_until(lambda: items()["Go"]["status"] == "closed", 15), items())
        self.assertEqual(items()["Bob asks: date -u"]["answer"], "Bob stopped waiting.")
        self.assertIn("After the kill.", [doc["data"]["text"] for doc in self.call("GET", "/api/docs/talk")[1]["docs"]])


if __name__ == "__main__":
    unittest.main()
