"""Tests of the window with the conversation of an agent the board runs ("Watch Bob", board_watch.py and watch.html), with the
fake `bob` (fake_bob.py): what it shows and in what order, what comes from before the server started, the limits in memory,
who gets it, and that nothing of it is written down. The last class opens the real page and windows in headless Chrome.

The updates of an earlier conversation are in the form Bob 2.2.0 sends them.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_watch.py
"""

import http.client
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

import test_board
from test_board import CHROME, wait_until  # puts the skill's folder on the path
from test_driver_0420 import COLOUR, DriverTest
import board_door
import board_driver
import board_parts
import board_server
import board_watch

SENT = board_driver.PROMPT + " " + board_parts.rule(["W1"])  # the line of a turn on the card W1 alone
SECRET = "pass" + "word: made-up"


def words(text):
    return {"type": "text", "text": text}


def tool(call_id, command, output, status="completed"):
    """A command of an earlier conversation: one update that is complete."""
    return {"sessionUpdate": "tool_call", "toolCallId": call_id, "title": command, "kind": "execute", "rawInput": {"command": command}, "status": status,
            "rawOutput": {"result": output}, "content": [{"type": "content", "content": words(output)}]}


def turn_before(prompt, answer, *tools):
    return [{"sessionUpdate": "user_message_chunk", "content": words(prompt)}, *tools, {"sessionUpdate": "agent_message_chunk", "content": words(answer)}]


def running(call_id, command):
    return [{"send": {"sessionUpdate": "tool_call", "toolCallId": call_id, "title": command, "rawInput": {"command": command}, "locations": [], "status": "pending"}},
            {"send": {"sessionUpdate": "tool_call_update", "toolCallId": call_id, "status": "in_progress"}}]


def finished(call_id, output, status="completed"):
    return {"send": {"sessionUpdate": "tool_call_update", "toolCallId": call_id, "status": status, "rawOutput": {"result": output}, "content": [{"type": "content", "content": words(output)}]}}


class Window:
    """A window as watch.html keeps it: the entries by number, each the newest it was sent. It asks ten times a second."""

    def __init__(self, port, session="bob"):
        self.port, self.session = port, session
        self.entries, self.head, self.closed = {}, {}, threading.Event()
        self.reading = threading.Thread(target=self.read, daemon=True)
        self.reading.start()

    def read(self):
        while not self.closed.wait(0.1):
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                connection.request("GET", "/api/watch?" + urlencode({"session": self.session, "started": self.head.get("started", ""), "after": self.head.get("change", 0)}), headers={"X-Board-Token": "token"})
                batch = json.loads(connection.getresponse().read())
            except (OSError, http.client.HTTPException):
                continue  # the server's end
            finally:
                connection.close()
            kept = {} if batch["started"] != self.head.get("started") else {number: entry for number, entry in self.entries.items() if number >= batch["oldest"]}
            self.entries, self.head = {**kept, **{entry["id"]: entry for entry in batch["entries"]}}, batch

    def shown(self, *kinds):
        return [entry for _, entry in sorted(self.entries.items()) if not entry.get("gone") and (not kinds or entry["kind"] in kinds)]

    def texts(self, *kinds):
        return [entry["text"] for entry in self.shown(*kinds)]

    def close(self):
        self.closed.set()
        self.reading.join(10)


class WatchTest(DriverTest):
    def window(self, **more):
        window = Window(self.server.server_port, **more)
        self.addCleanup(window.close)
        return window

    def ends(self, window, count=1, seconds=15):
        """Waits until so many turns ended in the window."""
        self.assertTrue(wait_until(lambda: len(window.shown("end")) >= count, seconds), (window.entries, self.log()))

    def restart(self):
        self.stop_board(self.server)
        self.open_board()
        self.store.driver.problems["bob"] = ""

    def end_bob(self):
        """As after ten minutes without work: the next turn starts another one."""
        client = self.store.driver.sessions["bob"].client
        client.stop()
        self.assertTrue(wait_until(lambda: client.gone, 5))


class ShownTest(WatchTest):
    def test_a_turn_shows_in_order_with_its_commands_question_and_cost(self):
        self.plan([{"send": {"sessionUpdate": "agent_thought_chunk", "content": words("They want ")}}, {"send": {"sessionUpdate": "agent_thought_chunk", "content": words("the date.")}},
                   {"say": "First the files."}, *running("a", "ls"), finished("a", "one\ntwo"), *running("b", "cat none"), finished("b", "cat: none: No such file", "failed"),
                   {"permit": "date -u"}, {"say": "It is noon."}])
        window = self.window()
        self.note("What time is it?")
        self.answer(self.the_ask("Bob asks: date -u")[0], "Allow once")
        self.ends(window)
        shown = window.shown()
        self.assertEqual([entry["kind"] for entry in shown], ["sent", "thought", "text", "tool", "tool", "tool", "ask", "text", "end"])
        sent, thought, first, listed, failed, asked_for, ask, last, end = shown
        self.assertEqual(sent["parts"], [{"card": "card", "label": "W1", "title": "A card", "question": "", "words": "What time is it?"}])
        self.assertEqual(sent["text"], SENT)
        self.assertEqual((thought["text"], first["text"], last["text"]), ("They want the date.", "First the files.", "It is noon."))
        self.assertEqual([(one["command"], one["state"], one["text"]) for one in (listed, failed, asked_for)],
                         [("ls", "done", "one\ntwo"), ("cat none", "failed", "cat: none: No such file"), ("date -u", "done", "")])
        self.assertEqual((ask["text"], ask["options"], ask["state"], ask["answer"]), ("date -u", ["Allow once", "Always allow", "Reject"], "answered", "Allow once"))
        self.assertEqual((end["reason"], end["cost"]), ("done", 0.05))
        self.assertEqual(window.head["agent"], "Bob")
        self.assertTrue(wait_until(lambda: window.head["state"] == "waiting", 5))  # told a moment after the turn's end

    def test_what_runs_and_what_waits_shows_before_the_turn_ends(self):
        self.plan([*running("a", "sleep 9"), {"until": "go"}, finished("a", ""), {"permit": "date -u"}])
        window = self.window()
        self.note("Go")
        self.assertTrue(wait_until(lambda: [one["state"] for one in window.shown("tool")] == ["runs"], 10))
        self.assertTrue(wait_until(lambda: window.head["state"] == "running", 5))
        self.flag("go")
        self.assertTrue(wait_until(lambda: [one["state"] for one in window.shown("tool", "ask")] == ["done", "asks", "open"], 10), window.entries)
        self.answer(self.the_ask("Bob asks: date -u")[0], "Reject")
        self.ends(window)
        self.assertEqual([(one["state"], one.get("answer")) for one in window.shown("tool", "ask")[1:]], [("refused", None), ("answered", "Reject")])

    def test_a_question_shows_its_choices_and_what_the_person_answered(self):
        self.plan([{"form": COLOUR}, {"form": {"mode": "form", "message": "Three things", "requestedSchema": {"type": "object", "properties": {
            name: {"type": "string"} for name in "abc"}}}}])
        window = self.window()
        self.note("Paint it")
        self.answer(self.the_ask("Bob asks: Which colour do you like?")[0], "blue", "but light")
        self.ends(window)
        ask, unknown = window.shown("ask")
        self.assertEqual((ask["text"], ask["options"], ask["state"], ask["answer"]), ("Which colour do you like?", ["red", "blue"], "answered", "blue, blue: but light"))
        self.assertEqual((unknown["text"], unknown["state"]), ("Three things", "declined"))

    def test_an_answer_on_an_ask_shows_its_question_and_every_card_of_the_turn(self):
        self.put("streams", "second", title="Another", no=3, state="idle", owner="bob")
        self.put("streams", "third", title="A third", no=4, state="idle", owner="bob")
        self.note("From another session", card="third", bySession=True)  # which starts no turn, and goes along with this one
        window = self.window()
        now = "2026-12-01T10:00:00Z"
        self.store.write([{"op": "add", "collection": "items", "data": {"stream": card, "kind": "decision", "askedBy": "claude", "title": title, "status": "answered", "choice": choice, "reply": reply,
                                                                       "repliedAt": board_driver.now_iso(), "at": now}} for card, title, choice, reply in (("card", "Which one?", "The first", "and soon"), ("second", "Ship it?", "Yes", ""))])
        self.ends(window)
        sent, = window.shown("sent")
        self.assertEqual(sorted((part["label"], part["question"], part["words"]) for part in sent["parts"]), [("W1", "Which one?", "The first\nand soon"), ("W3", "Ship it?", "Yes"), ("W4", "", "From another session")])

    def test_a_turn_that_goes_on_with_a_question_shows_the_answer_and_the_notes_that_came_along(self):
        self.put("streams", "second", title="Another", no=3, state="idle", owner="bob")
        self.plan([{"form": COLOUR}], [{"say": "Else."}, {"until": "go"}], [{"say": "Blue."}])
        window = self.window()
        self.note("Paint it")
        ask, _ = self.the_ask("Bob asks: Which colour do you like?")
        self.note("Something else", card="second")
        self.assertTrue(wait_until(lambda: len(self.log("prompt")) == 2, 15))
        self.answer(ask, "blue")
        self.note("Later on the second", card="second")
        self.flag("go")
        self.ends(window, 3)
        self.assertEqual([[(part["label"], part["question"], part["words"]) for part in sent["parts"]] for sent in window.shown("sent")],
                         [[("W1", "", "Paint it")], [("W3", "", "Something else")], [("W1", "Bob asks: Which colour do you like?", "blue"), ("W3", "", "Later on the second")]])

    def test_a_turn_over_at_the_first_look_shows_every_note_it_took(self):
        self.put("streams", "third", title="A third", no=4, state="idle", owner="bob")
        self.note("From another session", card="third", bySession=True)
        window = self.window()
        with mock.patch.object(board_driver, "TICK_SECONDS", 4):  # the whole turn is there when the driver looks
            self.note("Go")
            self.ends(window)
        self.assertTrue(wait_until(lambda: sorted(part["label"] for part in window.shown("sent")[0]["parts"]) == ["W1", "W4"], 5), window.entries)

    def test_a_turn_cut_off_says_so_and_a_command_without_an_end_has_no_result(self):
        self.plan([*running("a", "make"), {"die": True}])
        window = self.window()
        self.note("Build")
        self.ends(window)
        self.assertEqual([one["state"] for one in window.shown("tool")], ["stopped"])
        self.assertEqual([(one["reason"], one["text"]) for one in window.shown("end")], [("failed", "Bob stopped before it finished.")])

    def test_a_busy_bob_is_one_line_however_often_the_board_tries(self):
        self.plan(replay=[])
        self.flag("busy")
        window = self.window()
        self.note("Go")
        self.assertTrue(wait_until(lambda: len(self.log("busy")) >= 4, 15))
        self.assertTrue(wait_until(lambda: [one["kind"] for one in window.shown()] == ["sent", "end"], 5), window.entries)
        self.assertIn("is currently running", window.texts("end")[0])
        self.flag("busy", False)
        self.assertTrue(wait_until(lambda: [one["kind"] for one in window.shown()] == ["sent", "text", "end"], 15), window.entries)
        self.assertEqual(window.shown("end")[0]["reason"], "done")

    def test_the_driver_goes_on_when_the_window_cannot_note_it(self):
        self.plan([*running("a", "ls"), {"permit": "date -u"}, {"say": "Done all the same."}])
        with mock.patch.object(board_watch.Conversation, "add", side_effect=ValueError("broken")), mock.patch("sys.stderr"):
            note = self.note("Go")
            self.answer(self.the_ask("Bob asks: date -u")[0], "Allow once")
            self.closed(note)
        self.assertEqual(self.lines()[-1]["text"], "Done all the same.")


class BeforeTest(WatchTest):
    def test_the_earlier_conversation_comes_first_and_only_once(self):
        self.closed(self.note("The first"))
        self.restart()
        old = turn_before("Look around", "Two files.", tool("x", "ls", "one\ntwo"), tool("y", "rm one", "Rejected by user", "failed"))
        self.plan(*[[{"say": "Now."}]] * 3, replay=old)
        window = self.window()
        self.assertTrue(wait_until(lambda: window.head, 5))
        self.assertEqual(window.shown(), [])  # the board starts no Bob for a window
        self.note("The second")
        self.ends(window)
        self.assertEqual([(one["kind"], one.get("before", False), one["text"]) for one in window.shown()], [
            ("mark", False, "Before the board started"), ("sent", True, "Look around"), ("tool", True, "one\ntwo"), ("tool", True, "Rejected by user"), ("text", True, "Two files."),
            ("mark", False, "Since the board started"), ("sent", False, SENT), ("text", False, "Now."), ("end", False, "")])
        self.assertEqual([(one["command"], one["state"]) for one in window.shown("tool")], [("ls", "done"), ("rm one", "failed")])
        self.assertEqual([one.get("byBoard") for one in window.shown("sent")], [False, None])
        self.assertEqual(window.shown("end")[0]["cost"], 0.05)  # of this turn, not of the conversation
        # Bob's process ends without work. The next note opens the conversation again: what is there does not come twice.
        shown = len(window.shown())
        self.plan(*[[{"say": "Now."}]] * 3, replay=old + turn_before(SENT, "Now."))
        self.end_bob()
        self.closed(self.note("The third"))
        self.ends(window, 2)
        self.assertEqual(len(self.log("load")), 2)
        self.assertEqual([one["kind"] for one in window.shown()[shown:]], ["sent", "text", "end"])

    def test_what_the_person_did_in_a_terminal_meanwhile_is_added(self):
        self.closed(self.note("The first"))
        self.plan(*[[{"say": "Now."}]] * 3, replay=turn_before(SENT, "Done.") + turn_before("From my terminal", "I see you there."))
        self.end_bob()
        window = self.window()
        self.closed(self.note("The second"))
        self.ends(window, 2)
        self.assertEqual(window.texts("mark"), ["Meanwhile, outside the board", "On the board again"])
        self.assertEqual([one["text"] for one in window.shown("sent", "text") if one.get("before")], ["From my terminal", "I see you there."])

    def test_while_bob_is_busy_in_a_terminal_what_is_done_there_comes_once(self):
        self.closed(self.note("The first"))
        old, there = turn_before(SENT, "Done."), turn_before("From my terminal", "I start.")
        self.plan([], [{"say": "Now."}], replay=old + there)
        self.end_bob()
        self.flag("busy")
        window = self.window()
        self.note("The second")
        self.assertTrue(wait_until(lambda: len(self.log("busy")) >= 3, 15))
        self.assertEqual([(one["kind"], one["text"]) for one in window.shown() if one["kind"] == "mark" or one.get("before")],
                         [("mark", "Meanwhile, outside the board"), ("sent", "From my terminal"), ("text", "I start."), ("mark", "On the board again")])
        # It goes on there, and another prompt comes.
        self.plan([], [{"say": "Now."}], replay=old + there + [{"sessionUpdate": "agent_message_chunk", "content": words("I am done.")}] + turn_before("One more", "Yes."))
        tried = len(self.log("busy"))
        self.assertTrue(wait_until(lambda: len(self.log("busy")) >= tried + 3, 15))
        self.flag("busy", False)
        self.assertTrue(wait_until(lambda: "Now." in window.texts("text"), 15), window.entries)
        self.ends(window, 2)
        self.assertEqual([(one["kind"], one["text"]) for one in window.shown()[3:]], [  # after the first turn
            ("mark", "Meanwhile, outside the board"), ("sent", "From my terminal"), ("text", "I start."), ("text", "I am done."), ("sent", "One more"), ("text", "Yes."),
            ("mark", "On the board again"), ("sent", SENT), ("text", "Now."), ("end", "")])

    def test_what_is_new_is_found_also_when_bob_did_not_keep_a_prompt(self):
        shown = lambda updates: [update["content"]["text"] for update in updates]
        old, there, more = turn_before("P", "1"), turn_before("T", "2"), turn_before("P", "3")
        for updates, stored, sent, new in (
                (old + there, (1, 1), ["P"], ["T", "2"]),                # the board's prompt was refused, or Bob died before he kept it
                (old + more + there, (1, 1), ["P"], ["T", "2"]),         # he kept it
                (old + more + there, (1, 1), ["P", "P"], ["T", "2"]),    # one of two
                (old + there + more, (2, 1), ["P"], []),
                (old + there, (2, 0), [], ["2"]),                        # a turn there that went on
                (old, (3, 1), ["P"], []), ([], (0, 0), ["P"], []), (there, (0, 0), [], ["T", "2"])):
            self.assertEqual(shown(board_watch.said_since(updates, stored, sent)), new, (stored, sent))

    def test_an_agent_that_sends_nothing_of_before_is_said(self):
        self.closed(self.note("The first"))
        self.restart()
        self.plan(*[[{"say": "Now."}]] * 3, replay=[])
        window = self.window()
        self.closed(self.note("The second"))
        self.ends(window)
        self.assertEqual(window.texts("mark"), ["Bob did not send what was said before."])


class LimitsTest(WatchTest):
    def test_an_output_of_1_mb_is_cut_and_says_how_long_it_was(self):
        big = "x" * 1024 * 1024
        self.plan([*running("a", "cat big"), finished("a", big)])
        window = self.window()
        self.note("Go")
        self.ends(window)
        entry, = window.shown("tool")
        self.assertEqual((len(entry["text"]), entry["whole"]), (100 * 1024, len(big)))

    def test_a_flood_of_small_pieces_is_joined(self):
        piece = {"send": {"sessionUpdate": "agent_message_chunk", "content": words("abcd")}}
        self.plan([piece] * 20000)
        window = self.window()
        note = self.note("Go")
        self.ends(window, seconds=60)
        entry, = window.shown("text")
        self.assertEqual(entry["text"], "abcd" * 20000)
        self.closed(note)

    def test_a_window_gets_what_changed_and_from_a_new_server_all(self):
        conversations = self.store.driver.conversations
        first = conversations.of("bob").add("text", "one")
        conversations.of("bob").add("text", "two")
        conversations.of("bob").say("text", " and more")
        got = lambda started, after: [entry["text"] for entry in self.call("GET", "/api/watch?" + urlencode({"session": "bob", "started": started, "after": after}))[1]["entries"]]
        self.assertEqual((got(conversations.started, 0), got(conversations.started, first.change), got(conversations.started, 3)), (["one", "two and more"], ["two and more"], []))
        self.assertEqual((got("of another server", 3), got("", "")), (["one", "two and more"],) * 2)

    def test_the_oldest_entries_go_at_2000_and_at_5_mb(self):
        conversation = board_watch.Conversation()
        for number in range(2500):
            conversation.add("text", str(number))
        got = conversation.since(0)
        self.assertEqual((len(got["entries"]), got["oldest"], got["entries"][0]["text"], got["dropped"]), (2000, 501, "500", True))
        conversation = board_watch.Conversation()
        for _ in range(100):
            conversation.add("tool", "y" * 200 * 1024, title="t")
        kept = conversation.since(0)["entries"]
        self.assertTrue(4.9 * 1024 * 1024 < sum(len(entry["text"]) for entry in kept) <= 5 * 1024 * 1024, len(kept))
        self.assertEqual(conversation.held, sum(conversation.sizes.values()))
        # Entries that grow count too.
        conversation = board_watch.Conversation()
        grown = [conversation.add("tool", title="t") for _ in range(100)]
        for entry in grown:
            conversation.touch(entry, "z" * 200 * 1024)
        self.assertLessEqual(conversation.held, 5 * 1024 * 1024)
        conversation.touch(grown[0], "late", title="t", state="done")  # dropped, while its command still ran
        self.assertEqual((grown[0].view()["text"], grown[0].fields, grown[0].number in conversation.sizes), ("", {"state": "done"}, False))

    def test_a_turn_holds_no_more_than_the_limit_and_nothing_once_it_is_over(self):
        self.plan([step for number in range(80) for step in (*running(str(number), "cat"), finished(str(number), "x" * 100 * 1024))] + [{"until": "go"}, {"say": "Done."}])
        window = self.window()
        self.note("Go")
        self.assertTrue(wait_until(lambda: window.shown("tool"), 30))
        notes = self.store.driver.sessions["bob"].client.notes
        self.assertTrue(wait_until(lambda: len(notes.tools) == 80 and all(tool.fields["state"] == "done" for tool in list(notes.tools.values())), 60))
        everywhere = {id(entry): entry for entry in [*notes.tools.values(), *notes.conversation.entries.values()]}
        self.assertEqual(len(notes.tools), 80)
        self.assertLessEqual(sum(entry.size() for entry in everywhere.values()), 5 * 1024 * 1024 + 80 * 100)
        self.flag("go")
        self.ends(window)
        self.assertEqual((notes.tools, notes.asks), ({}, {}))

    def test_half_a_character_does_not_stop_the_window(self):
        half = "half \ud83d"  # which JSON can hold and UTF-8 cannot
        conversation = self.store.driver.conversations.of("bob")
        conversation.add("ask", half, options=[half], answer=half, state="answered")
        window = self.window()
        self.assertTrue(wait_until(lambda: window.shown("ask"), 5))
        self.assertEqual([window.shown("ask")[0][name] for name in ("text", "options", "answer")], ["half ?", ["half ?"], "half ?"])

    def test_a_text_is_cut_between_two_characters(self):
        entry = board_watch.Entry(1, "text", {}, "ab" + "€" * 50000)
        entry.add("more")
        shown = entry.view()
        self.assertEqual(shown["whole"], 150002 + 4)
        self.assertEqual(shown["text"], "ab" + "€" * ((100 * 1024 - 2) // 3))


class PrivateTest(WatchTest):
    def test_only_who_has_the_token_on_this_machine_gets_it(self):
        self.assertEqual(self.call("GET", "/api/watch?session=bob", token="wrong")[0], 403)
        self.assertEqual(self.call("GET", "/api/watch?session=bob", token="")[0], 403)
        for headers in ({"Host": "board.example"}, {"Origin": "http://other.example"}):
            self.assertEqual(self.call("GET", "/api/watch?session=bob", headers=headers)[0], 403, headers)
            self.assertEqual(self.call("GET", "/watch?session=bob", headers=headers)[0], 403, headers)
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        key = board_door.page_key("token")
        connection.request("POST", "/api/page", json.dumps({"path": "/watch", "keys": [key]}))
        response = connection.getresponse()
        page = response.read().decode()
        self.assertEqual((response.status, response.getheader("X-Frame-Options"), response.getheader("Cache-Control")), (200, "DENY", "no-store"))
        self.assertIn('const TOKEN = "' + key + '";', page)
        self.assertIn(':root[data-palette="ocean"][data-theme="dark"]', page)  # the board's colours
        self.assertNotIn("COLOURS", page)

    def test_an_output_is_written_nowhere(self):
        self.plan([*running("a", "cat settings"), finished("a", SECRET), {"say": "I read it."}])
        window = self.window()
        other = Window(self.server.server_port, session="home")
        self.addCleanup(other.close)
        note = self.note("Go")
        self.ends(window)
        self.closed(note)
        self.assertEqual(window.texts("tool"), [SECRET])
        self.assertEqual(other.shown(), [])
        written = [path for path in self.project.rglob("*") if path.is_file() and SECRET.encode() in path.read_bytes()]
        self.assertEqual(written, [])
        for address in ("/api/ping", "/api/sessions", "/api/doctor", "/api/docs/talk", "/api/docs/items", "/api/docs/streams", "/api/turns?stream=card"):
            self.assertNotIn(SECRET, json.dumps(self.call("GET", address)[1]), address)

    def test_an_open_window_keeps_the_server_up_and_counts_as_no_page(self):
        window = self.window()
        self.assertTrue(wait_until(lambda: window.head, 5))
        self.assertTrue(self.store.driver.busy())
        self.assertEqual((self.store.count("page"), self.store.driver.working()), (0, False))
        window.close()
        self.assertTrue(self.store.driver.busy())  # a hidden window asks once a minute
        with mock.patch.object(board_watch, "WATCHED_SECONDS", 0.2):
            self.assertTrue(wait_until(lambda: not self.store.driver.busy(), 5))


class Browser:
    """Headless Chrome over its debugging pipe: messages as JSON, each ended by a zero byte."""

    def __init__(self, folder):
        to_chrome, self.writing = os.pipe()
        self.reading, from_chrome = os.pipe()
        command = 'exec "$@" 3<&' + str(to_chrome) + " 4>&" + str(from_chrome)
        self.process = subprocess.Popen(["/bin/bash", "-c", command, "sh", CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic", "--hide-scrollbars",
                                         "--remote-debugging-pipe", "--user-data-dir=" + str(folder), "about:blank"],
                                        pass_fds=(to_chrome, from_chrome), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, HOME=test_board.REAL_HOME))
        os.close(to_chrome)
        os.close(from_chrome)
        self.answers, self.count, self.sessions, self.events = {}, 0, {}, []
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        rest = b""
        while True:
            try:
                got = os.read(self.reading, 1 << 20)
            except OSError:
                return
            if not got:
                return
            *messages, rest = (rest + got).split(b"\0")
            for message in map(json.loads, messages):
                if "id" in message:
                    self.answers[message["id"]] = message
                else:
                    self.events.append(message)

    def send(self, method, session=None, **params):
        self.count += 1
        number = self.count
        message = dict({"id": number, "method": method, "params": params}, **({"sessionId": session} if session else {}))
        os.write(self.writing, json.dumps(message).encode() + b"\0")
        if not wait_until(lambda: number in self.answers, 30):
            raise AssertionError("no answer from Chrome to " + method)
        answer = self.answers.pop(number)
        if "error" in answer:
            raise AssertionError(method + ": " + json.dumps(answer["error"]))
        return answer["result"]

    def open(self, address):
        return self.attach(self.send("Target.createTarget", url=address)["targetId"])

    def let_in(self, port, token):
        """Gives this browser the key of a board's page, as a browser has it that the board was opened in before (board_door.py)."""
        page = self.open("http://127.0.0.1:" + str(port) + "/icon.svg")
        keep = "if (location.port !== '" + str(port) + "') return false; localStorage.setItem('river-board-key', '" + board_door.page_key(token) + "'); return true;"
        if not wait_until(lambda: self.run(page, keep), 10):
            raise AssertionError("the browser did not reach the board")
        self.send("Target.closeTarget", targetId=next(target for target, session in self.sessions.items() if session == page))

    def attach(self, target):
        if target not in self.sessions:
            self.sessions[target] = self.send("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        return self.sessions[target]

    def pages(self, part):
        """The open pages with `part` in their address, as sessions."""
        return [self.attach(found["targetId"]) for found in self.send("Target.getTargets")["targetInfos"] if found["type"] == "page" and part in found["url"]]

    def run(self, session, script):
        """What the script gives, run as if the person had just pressed something."""
        result = self.send("Runtime.evaluate", session, expression="(async () => { " + script + " })()", awaitPromise=True, returnByValue=True, userGesture=True)
        if "exceptionDetails" in result:
            raise AssertionError(json.dumps(result["exceptionDetails"])[:1500])
        return result["result"].get("value")

    def close(self):
        self.process.terminate()
        self.process.wait(20)
        os.close(self.writing)
        os.close(self.reading)


@unittest.skipUnless(CHROME, "needs Chrome to open the page")
class PageTest(WatchTest):
    def setUp(self):
        super().setUp()
        profile = Path(tempfile.mkdtemp(prefix="board-watch-chrome-"))
        self.browser = Browser(profile)
        self.addCleanup(shutil.rmtree, profile, ignore_errors=True)
        self.addCleanup(self.browser.close)
        self.home = "http://127.0.0.1:" + str(self.server.server_port)
        self.browser.let_in(self.info["port"], self.info["token"])

    def until(self, page, script, seconds=15):
        """Waits until the script gives something true in the page. While the page loads it can fail."""
        self.assertTrue(wait_until(lambda: self.browser.run(page, "try { return !!(" + script + "); } catch (e) { return false; }"), seconds), (script, self.browser.run(page, "return document.body.innerText")))

    def open_window(self, session="bob"):
        page = self.browser.open(self.home + "/watch?session=" + session)
        self.until(page, "started")
        return page

    def test_the_two_places_open_one_window_and_its_heading_leads_to_the_card(self):
        self.plan([{"say": "I look."}, {"until": "go"}])
        board = self.browser.open(self.home + "/")
        self.until(board, "state.streams.length")
        item = self.note("Go")
        self.put("talk", "line", stream="card", item=item, who="you", kind="note", text="Go", at=board_driver.now_iso())
        self.until(board, "driveView('bob').state === 'running'")
        # Beside the line of the running turn, in the card's Chat.
        self.browser.run(board, "expanded.card = true; tabs.card = 'talk'; render();")
        press = "const found = [...document.querySelectorAll('%s')].filter(b => b.textContent === 'Watch Bob'); found[0].click(); return found.length;"
        self.until(board, "[...document.querySelectorAll('#talk-card .linkbtn')].some(b => b.textContent === 'Watch Bob')")
        self.assertEqual(self.browser.run(board, press % "#talk-card .linkbtn"), 1)
        self.assertTrue(wait_until(lambda: len(self.browser.pages("/watch?session=bob")) == 1, 10))
        window, = self.browser.pages("/watch")
        self.until(window, "started && document.querySelector('.text')")
        self.browser.run(window, "window.same = true;")
        # In the info of Bob's tab: the same window, not loaded again, also after the board's page was.
        self.browser.run(board, "location.reload();")
        time.sleep(1)
        self.until(board, "typeof state !== 'undefined' && state.streams.length && boardRuns('bob')")
        self.browser.run(board, "openSessionInfo('bob');")
        self.assertEqual(self.browser.run(board, press % "#sessionBody .linkbtn"), 1)
        time.sleep(1)
        self.assertEqual(len(self.browser.pages("/watch")), 1)
        self.assertTrue(self.browser.run(window, "return window.same === true;"))
        self.assertEqual(self.browser.run(window, "return [document.title, byId('state').textContent, document.querySelector('.sent h2 a').textContent];"), ["Bob at work", "works", "W1 A card"])
        # The heading goes to the card on the page that opened the window.
        self.browser.run(board, "sessionDialog.close(); expanded.card = false; render(); window.kept = true;")
        self.browser.run(window, "document.querySelector('.sent h2 a').click();")
        self.until(board, "expanded.card === true && window.kept && location.hash === ''")
        self.assertEqual(len(self.browser.pages(self.home)), 2)
        self.flag("go")

    def test_html_in_what_bob_says_and_does_shows_as_text(self):
        evil = "<img src=x onerror=\"window.hit = true\"><script>window.hit = true</" + "script><b>bold</b>"
        self.put("streams", "card", "update", title=evil)
        self.plan([{"send": {"sessionUpdate": "agent_thought_chunk", "content": words(evil)}}, *running("a", evil), finished("a", evil), {"permit": evil}, {"say": evil},
                   {"send": {"sessionUpdate": "plan", "entries": [{"content": evil, "status": "completed"}]}}])
        window = self.open_window()
        self.note(evil)
        self.answer(self.the_ask(self.asks_title(evil))[0], "Allow once")
        self.until(window, "document.querySelector('.end')")
        got = self.browser.run(window, "return { hit: window.hit === true, made: list.querySelectorAll('img, script, b').length, times: list.textContent.split(%s).length - 1 };" % json.dumps(evil).replace("</", "<\\/"))
        self.assertEqual((got["hit"], got["made"]), (False, 0))
        self.assertEqual(got["times"], 9)  # heading, note, thought, command, output, the asked command and its question, message, plan

    def asks_title(self, command):
        return "Bob asks: " + board_driver.one_line(command, 120)

    def test_two_windows_and_a_server_that_starts_again(self):
        self.plan([{"say": "One."}], [{"say": "Two."}], replay=turn_before(SENT, "One."))
        first, second = self.open_window(), self.open_window()
        self.note("The first")
        for window in (first, second):
            self.until(window, "document.querySelector('.end') && document.querySelector('.text').textContent === 'One.'", 40)  # the first one is behind the second, and a hidden window asks every 15 seconds
            self.browser.run(window, "window.old = started;")
        port = self.server.server_port
        self.stop_board(self.server)
        for window in (first, second):
            self.until(window, "byId('state').textContent === 'not connected'", 40)
        self.open_board_at(port)
        for window in (first, second):
            self.until(window, "started !== window.old && byId('state').textContent === 'waits for a note'", 40)
            self.assertEqual(self.browser.run(window, "return [list.children.length, byId('empty').hidden];"), [0, False])
        self.note("The second")
        for window in (first, second):
            self.until(window, "document.querySelector('.end')", 40)
            self.assertEqual(self.browser.run(window, "return [...document.querySelectorAll('.text')].map(t => t.textContent);"), ["One.", "Two."])
            earlier = "const sent = document.querySelector('.sent'), fold = sent.querySelector('details'); return [sent.querySelector('h2').textContent, fold.hidden, fold.open, fold.querySelector('pre').textContent];"
            self.assertEqual(self.browser.run(window, earlier), ["From the board", False, False, SENT])

    def open_board_at(self, port):
        """The board again on the same port, as the next server takes it."""
        with mock.patch.object(board_server, "BoardHTTPServer", lambda address, handler, kind=board_server.BoardHTTPServer: kind(("127.0.0.1", port), handler)):
            self.open_board()
        self.store.driver.problems["bob"] = ""

    def test_it_follows_the_newest_line_until_the_person_scrolls_up(self):
        lines = "\n".join("line " + str(n) for n in range(200))
        self.plan([{"say": lines}, {"until": "one"}, *running("a", "ls"), finished("a", lines), {"until": "two"}, {"say": lines}, {"until": "three"}, {"say": "The end."}])
        window = self.open_window()
        self.note("Go")
        see = "return [atEnd(), byId('newest').hidden, main.scrollTop];"
        self.until(window, "list.textContent.includes('line 199')")
        self.assertEqual(self.browser.run(window, see)[:2], [True, True])
        self.browser.run(window, "main.scrollTop = 100; await new Promise(r => setTimeout(r, 100));")
        self.flag("one")
        self.until(window, "document.querySelector('.tool .mark.done')")
        self.assertEqual(self.browser.run(window, see), [False, False, 100])
        # A fold the person opened stays open while more comes, and a fold is closed by itself.
        self.assertEqual(self.browser.run(window, "const box = document.querySelector('.tool details:last-of-type'), was = box.open; box.open = true; await new Promise(r => setTimeout(r, 100)); return was;"), False)
        self.browser.run(window, "byId('newest').click();")
        self.flag("two")
        self.until(window, "document.querySelectorAll('.text').length === 2")
        self.assertEqual(self.browser.run(window, see)[:2], [True, True])
        self.assertEqual(self.browser.run(window, "return [document.querySelector('.tool details:last-of-type').open, document.querySelector('.sent details').open];"), [True, False])
        self.flag("three")
        self.until(window, "document.querySelector('.end') && atEnd()")

    def test_a_long_output_says_that_it_is_cut_and_a_question_set_aside_that_it_got_no_answer_here(self):
        self.put("streams", "second", title="Another", no=3, state="idle", owner="bob")
        self.plan([*running("a", "cat log"), finished("a", "a line\n" * 200000), {"form": COLOUR}])
        window = self.open_window()
        self.note("Go")
        self.the_ask("Bob asks: Which colour do you like?")
        self.until(window, "document.querySelector('.ask.open')")
        self.note("Something else", card="second")
        self.until(window, "document.querySelector('.ask') && !document.querySelector('.ask.open')")
        self.assertEqual(self.browser.run(window, "return [document.querySelector('.tool details:last-of-type summary').textContent, document.querySelector('.tool .cut').textContent, document.querySelector('.ask').lastChild.textContent];"),
                         ["Output, the first 14629 lines", "Cut here: only the first 100 KB of 1.3 MB are kept.", "No answer in this turn."])

    def test_many_windows_leave_the_board_its_connections(self):
        for number in range(7):
            self.open_window()
        board = self.browser.open(self.home + "/")
        self.until(board, "state.streams.length")
        answered = "const late = new Promise(done => setTimeout(() => done('no answer'), 5000)); return Promise.race([window.board.ping().then(() => 'answered'), late]);"
        self.assertEqual(self.browser.run(board, answered), "answered")

    def test_a_window_asks_once_a_second_while_bob_works_and_less_often_else(self):
        self.plan([{"say": "I look."}, {"until": "go"}])
        window = self.open_window()
        asked = "const count = () => performance.getEntriesByType('resource').filter(one => one.name.includes('/api/watch')).length, was = count(); await new Promise(r => setTimeout(r, 6500)); return count() - was;"
        self.assertIn(self.browser.run(window, asked), (2, 3))
        self.note("Go")
        self.until(window, "byId('state').textContent === 'works'")
        self.assertIn(self.browser.run(window, asked), (5, 6, 7))
        self.flag("go")

    def test_colours_and_size_are_the_boards_and_it_has_no_box_to_write_in(self):
        window = self.open_window()
        self.browser.send("Emulation.setEmulatedMedia", window, features=[{"name": "prefers-color-scheme", "value": "light"}])
        look = "return [getComputedStyle(document.body).backgroundColor, getComputedStyle(document.documentElement).zoom, document.documentElement.scrollWidth <= innerWidth];"
        self.assertEqual(self.browser.run(window, look), ["rgb(243, 244, 247)", "1", True])
        board = self.browser.open(self.home + "/")
        self.until(board, "state.streams.length")
        self.browser.run(board, "localStorage.setItem('board-theme', 'dark'); localStorage.setItem('board-palette', 'ocean'); localStorage.setItem('board-size', '125');")
        self.until(window, "getComputedStyle(document.body).backgroundColor === 'rgb(14, 23, 27)'")
        self.assertEqual(self.browser.run(window, look)[1:], ["1.25", True])
        self.assertEqual(self.browser.run(window, "return [document.querySelectorAll('input, textarea, [contenteditable]').length, byId('foot').textContent];"),
                         [0, "This window only shows. To write to Bob, put a note on a card."])


if __name__ == "__main__":
    unittest.main()
