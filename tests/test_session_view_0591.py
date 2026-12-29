"""Tests of the Chat tab's position Session (0.59.1): the end of a conversation's file and its older turns, which turns belong to a card, what is
left out, who may ask, and the switch Short, Full, Session on the page, in headless Chrome. All conversations are invented.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_session_view_0591.py
"""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from disc_people import Person
from test_board import CHROME, BoardTest, wait_until
from test_codex_run_0510 import CodexTest
from test_driver_0420 import DriverTest
from test_watch import finished, running

import agent_claude
import agent_codex
import board_session
import board_session_secrets
from board_session_secrets import COMMAND_LEFT_OUT, LEFT_OUT

SID, OTHER = "5e551011-0000-4000-8000-000000000001", "5e551011-0000-4000-8000-000000000002"
DAY = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
TOKEN = "ghp_" + "a1B2" * 9   # the shape of a GitHub token, and none


def at(minutes):
    return (DAY + timedelta(minutes=minutes)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def seconds(minutes):
    return (DAY + timedelta(minutes=minutes)).timestamp()


def record(minutes, kind, content, **more):
    return dict({"type": kind, "timestamp": at(minutes), "uuid": kind + "-" + str(minutes), "isSidechain": False, "message": {"role": kind, "content": content}}, **more)


def typed(minutes, text, **more):
    return record(minutes, "user", text, **dict({"origin": {"kind": "human"}}, **more))


def woken(minutes):
    return record(minutes, "user", "<task-notification>The waiter ended</task-notification>", origin={"kind": "task-notification"})


def says(minutes, text):
    return record(minutes, "assistant", [{"type": "text", "text": text}])


def runs(minutes, name, **given):
    return record(minutes, "assistant", [{"type": "tool_use", "id": "t" + str(minutes), "name": name, "input": given}])


def gives(minutes, output):
    return record(minutes, "user", [{"type": "tool_result", "tool_use_id": "t", "content": output}])


def lines_of(records):
    return "".join(json.dumps(one) + "\n" for one in records)


def entries(turn):
    return [(entry["kind"], entry["text"]) for entry in turn.entries]


class FileTest(unittest.TestCase):
    """The file on its own, without a board."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="board-session-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.path = self.folder / (SID + ".jsonl")

    def write(self, records, mode="w"):
        with open(self.path, mode, encoding="utf-8") as file:
            file.write(lines_of(records))

    def reads(self, adapter=agent_claude, tokens=()):
        held = board_session.FileConversation(adapter, self.path, "/work/web-shop", list(tokens))
        held.follow()
        return held

    def test_a_turn_has_the_words_the_text_and_one_line_for_each_command(self):
        self.write([typed(0, "Is the shop up?"), record(1, "assistant", [{"type": "thinking", "thinking": "THOUGHT"}]), says(2, "I look."),
                    runs(3, "Bash", command="curl -s shop.example\necho two", description="d"), gives(4, "OUTPUT"), runs(5, "Edit", file_path="/work/web-shop/src/a.py", old_string="OLD", new_string="NEW"),
                    runs(6, "mcp__calendar__add", title="ARGUMENT"), runs(7, "Unknown", anything="ARGUMENT"), runs(7.5, "Read", file_path="/elsewhere/b.md"),
                    record(8, "user", "HOOK", isMeta=True), record(8.5, "user", "SUMMARY", isCompactSummary=True), dict(says(9, "HELPER"), isSidechain=True),
                    {"type": "attachment", "timestamp": at(9), "attachment": {"type": "hook_success", "content": "HOOK"}},
                    {"type": "attachment", "timestamp": at(9), "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "And the stock?", "origin": {"kind": "human"}}},
                    {"type": "attachment", "timestamp": at(9), "attachment": {"type": "queued_command", "commandMode": "task-notification", "prompt": "NOTICE", "origin": {"kind": "task-notification"}}},
                    says(10, "It is up.")])
        [turn] = self.reads().turns
        self.assertEqual(entries(turn), [("you", "Is the shop up?"), ("text", "I look."), ("step", "Bash(curl -s shop.example …)"), ("step", "Update(src/a.py)"),
                                         ("step", "calendar - add (MCP)"), ("step", "Unknown"), ("step", "Read(/elsewhere/b.md)"), ("you", "And the stock?"), ("text", "It is up.")])

    def test_of_a_prompt_only_what_the_person_typed_shows(self):
        for content, words in (("<command-message>board</command-message>\n<command-name>/board</command-name>\n<command-args>open it</command-args>", "/board open it"),
                               ("<bash-input>ls</bash-input>", "! ls"), ("<bash-stdout>OUTPUT</bash-stdout><bash-stderr></bash-stderr>", None),
                               ("<local-command-stdout>OUTPUT</local-command-stdout>", None), ("Go\n<system-reminder>SYSTEM\nx</system-reminder>", "Go"),
                               ("Go <system-reminder>cut SYSTEM", "Go"), ("Use a <div> here", "Use a <div> here"),
                               ([{"type": "text", "text": "Look"}, {"type": "image", "source": {}}], "Look")):
            self.write([typed(0, content)])
            self.assertEqual(entries(self.reads().turns[0]), [("you", words)] if words else [], content)
        self.write([woken(0), says(1, "On it.")])
        self.assertEqual(entries(self.reads().turns[0]), [("text", "On it.")])

    def test_a_secret_is_left_out_wherever_it_stands(self):
        left_out = LEFT_OUT
        key = "-----BEGIN PRIVATE KEY-----\nMIIabcdefSECRETBODY\n-----END PRIVATE KEY-----"
        self.write([typed(0, "Use " + TOKEN + "\nplease"), says(1, "Done.\nIt was " + TOKEN), runs(2, "Bash", command="curl -H 'X: " + TOKEN + "'"), says(3, "Here:\n" + key),
                    runs(4, "Bash", command="x" * 290 + " " + TOKEN), runs(5, "WebFetch", url="https://alice:secret99@shop.example/"), says(6, "It says own-server-token")])
        [turn] = self.reads(tokens=["own-server-token"]).turns
        self.assertEqual(entries(turn), [("you", left_out + "\nplease"), ("text", "Done.\n" + left_out), ("step", "Bash(" + COMMAND_LEFT_OUT + ")"), ("text", left_out),
                                         ("step", "Bash(" + COMMAND_LEFT_OUT + ")"), ("step", "Fetch(" + COMMAND_LEFT_OUT + ")"), ("text", left_out)])

    def test_a_command_that_may_hold_a_secret_shows_its_tool_alone(self):
        for command in ("curl -u alice:sommer shop.example", "curl --user alice:sommer shop.example", "mysql -psommer shop", "sshpass -p sommer ssh shop", "docker login -p sommer", "tool --password sommer",
                        "tool --token abc", "DB_PASS=sommer make", "PASSWORD=sommer make", "PGPASSWORD=sommer psql", "APP_SECRET=1234 make", "curl -H 'Authorization: token abc' x", "curl -H 'Cookie: a=b' x",
                        "curl -b session=abc x", "redis-cli -u redis://:sommer@shop", "curl 'https://shop.example/a?sig=abc'", "echo sommer | sudo -S ls", "echo sommer | docker login --password-stdin",
                        "openssl enc -pass pass:sommer", "cat <<E\nsommer\nE"):
            self.write([typed(0, "Go"), runs(1, "Bash", command=command)])
            self.assertEqual(entries(self.reads().turns[0])[1:], [("step", "Bash(" + COMMAND_LEFT_OUT + ")")], command)
        self.write([typed(0, "Go"), runs(1, "WebFetch", url="https://shop.example/a?key=sommer"), runs(2, "Bash", command="git log --oneline -5"), runs(3, "Bash", command="python3 -m unittest -v")])
        self.assertEqual(entries(self.reads().turns[0])[1:], [("step", "Fetch(" + COMMAND_LEFT_OUT + ")"), ("step", "Bash(git log --oneline -5)"), ("step", "Bash(python3 -m unittest -v)")])

    def test_the_words_of_a_text_that_give_a_password(self):
        body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj"
        for line in ("the pass is Sommer26", "pass: Sommer26", "pw: sommer", "PW = Sommer", "passphrase: correct horse", "**Password:** `sommer`", '"pwd": "sommer"', "password is Som26", "login: admin / sommer", "Login: admin/Sommer26",
                     "| password | Sommer26 |", "| Passphrase | sOmmer |", "machine shop.example login alice password sommer", body):
            self.assertEqual(board_session_secrets.without_secrets("Before.\n" + line + "\nAfter.", ()), "Before.\n" + LEFT_OUT + "\nAfter.", line)
        shown = lambda text: board_session_secrets.without_secrets(text, ())
        self.assertEqual(shown("| who | password |\n|---|---|\n| alice | Sommer26 |\n| blake | none |"), "| who | password |\n|---|---|\n" + LEFT_OUT + "\n| blake | none |")
        self.assertEqual(shown("machine shop.example\n  login alice\n  password sommer\nAfter."), "machine shop.example\n" + LEFT_OUT + "\n" + LEFT_OUT + "\nAfter.")
        self.assertEqual(shown("Key:\n" + body + "\n" + body[::-1] + "\nQIDAQAB==\n\nAfter."), "Key:\n" + "\n".join([LEFT_OUT] * 3) + "\n\nAfter.")
        self.assertEqual(shown("Password:\nSommer26\nAfter."), "Password:\n" + LEFT_OUT + "\nAfter.")

    def test_ordinary_lines_stay(self):
        for line in ("pass: 141, fail: 36", "Pass: 12/14", "pass = 98%", "pass: 141ms", "pass: 120s", "The pass is done.", "| pass | 141 |", "| pass | fail |\n|---|---|\n| 141 | 36 |", "The password is stored in the keychain.", "password: required",
                     "Password: missing", "The login is done.", "login: /api/users", "It passes: 12 tests", "commit 9c762f6b5f2f1f0d3f0a1b2c3d4e5f60718293a4", "bypass: On", "| key | what it does |\n|---|---|\n| Enter | sends |"):
            self.assertEqual(board_session_secrets.without_secrets(line, ()), line)

    def test_the_rules_for_shared_cards_are_as_they_were(self):
        """A shared card with a finding is held back whole, so the rules of Session are not for it."""
        for line in ("pass: 141, fail: 36", "pw: sommer", "the pass is Sommer26", "login: admin / sommer", "| password | Sommer26 |"):
            self.assertEqual(board_session_secrets.board_alone.board_share.secrets_in(line), [], line)

    def test_an_odd_record_says_nothing_and_the_rest_shows(self):
        odd = [{"type": "user", "message": "words", "timestamp": at(1)}, {"type": "assistant", "message": ["a"], "timestamp": at(1)}, {"type": "user", "timestamp": 5, "message": {"content": [{"type": "tool_result"}]}},
               {"type": "assistant", "message": {"content": [{"type": "text", "text": ["a"]}, {"type": "tool_use", "input": "x"}, 7]}, "timestamp": at(1)}, {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": 5}}, 5, []]
        self.write([typed(0, "One")] + odd + [says(2, "Still here."), dict(typed(3, "No time"), timestamp=None), dict(typed(4, "A number"), timestamp=1234), says(5, "And here.")])
        held = self.reads()
        self.assertEqual([entries(turn)[0] for turn in held.turns], [("you", "One"), ("you", "No time"), ("you", "A number")])
        self.assertIn(("text", "Still here."), entries(held.turns[0]))
        self.assertEqual(entries(held.turns[-1])[-1], ("text", "And here."))

    def test_a_next_prompt_with_an_earlier_time_takes_nothing_from_the_turn_before(self):
        self.write([typed(10, "First"), says(12, "Its answer."), typed(5, "Second"), says(20, "Another.")])
        held = self.reads()
        self.assertEqual([entries(held.turn_at(seconds(minutes)))[0][1] for minutes in (10, 11.9, 12.1, 21)], ["First", "First", "Second", "Second"])

    def test_an_interruption_stands_in_the_turn_it_ends(self):
        self.write([typed(0, "One"), says(1, "I begin."), typed(2, [{"type": "text", "text": "[Request interrupted by user]"}], origin=None), typed(3, "Two")])
        self.assertEqual([entries(turn) for turn in self.reads().turns], [[("you", "One"), ("text", "I begin."), ("step", "You interrupted it")], [("you", "Two")]])

    def test_a_long_turn_that_runs_has_its_beginning_for_a_line_from_before(self):
        with mock.patch.multiple(board_session, END_BYTES=2000, CHUNK=700, TURN_BYTES=3000, FAR_BYTES=30000):
            self.write([typed(0, "Before"), says(0.5, "Its answer."), typed(1, "Long"), says(2, "I begin.")] + [gives(3, "o" * 300) for _ in range(30)] + [says(4, "Later.")])
            held = self.reads()
            self.assertTrue(held.turns[0].cut)
            turn = held.turn_at(seconds(2.5))
            whole = [("you", "Long"), ("text", "I begin."), ("text", "Later.")]
            self.assertEqual((turn is held.turns[0], turn.cut, entries(turn), turn.at), (True, False, whole, at(1)))
            self.assertEqual(entries(held.turn_at(seconds(0.7))), [("you", "Before"), ("text", "Its answer.")])
            # Without a line from before it stays cut while it runs, and is read again once it is over.
            held = self.reads()
            self.assertTrue(held.turn_at(seconds(4.5)).cut)
            self.write([typed(6, "Next")], "a")
            held.follow()
            self.assertEqual((entries(held.turn_at(seconds(4.5))), [entries(turn) for turn in held.turns]), (whole, [[("you", "Next")]]))

    def test_it_follows_the_file_and_waits_for_the_end_of_a_line(self):
        self.write([typed(0, "One"), says(1, "First.")])
        held = self.reads()
        half = lines_of([says(2, "Second.")])
        with open(self.path, "a") as file:
            file.write(half[:30])
        held.follow()
        self.assertEqual(entries(held.turns[0]), [("you", "One"), ("text", "First.")])
        with open(self.path, "a") as file:
            file.write(half[30:] + lines_of([typed(3, "Two")]))
        held.follow()
        held.follow()
        self.assertEqual([entries(turn) for turn in held.turns], [[("you", "One"), ("text", "First."), ("text", "Second.")], [("you", "Two")]])
        self.assertEqual((held.turns[0].until, held.turns[1].until), (seconds(3), board_session.FOREVER))

    def test_a_file_that_is_rotated_is_read_anew(self):
        self.write([typed(0, "Old"), says(1, "Old words that are long enough to be past the mark at the end of the file.")])
        held = self.reads()
        # Another file under the same name, one cut short, and one written over with more than there was.
        self.path.rename(self.folder / "old.jsonl")
        self.write([typed(5, "New file")] + [says(6, "x" * 400)])
        held.follow()
        self.assertEqual(entries(held.turns[0])[0], ("you", "New file"))
        self.write([typed(7, "Short")])
        held.follow()
        self.assertEqual([entries(turn) for turn in held.turns], [[("you", "Short")]])
        self.write([typed(8, "Longer"), says(9, "y" * 600)])
        held.follow()
        self.assertEqual(entries(held.turns[0])[0], ("you", "Longer"))
        self.path.unlink()
        with self.assertRaises(OSError):
            held.follow()

    def test_a_conversation_that_is_resumed_goes_on_in_its_file(self):
        self.write([typed(0, "One"), says(1, "First.")])
        held = self.reads()
        self.write([{"type": "mode", "mode": "x"}, record(900, "user", "RESUMED", isMeta=True), typed(901, "Go on"), says(902, "Again.")], "a")
        held.follow()
        self.assertEqual([entries(turn) for turn in held.turns], [[("you", "One"), ("text", "First.")], [("you", "Go on"), ("text", "Again.")]])

    def test_a_turn_longer_than_the_first_look_shows_from_its_start(self):
        with mock.patch.multiple(board_session, END_BYTES=2000, CHUNK=700):
            self.write([typed(0, "Before"), typed(1, "Long")] + [gives(2, "o" * 300) for _ in range(30)] + [says(3, "Done.")])
            self.assertEqual([entries(turn) for turn in self.reads().turns], [[("you", "Long"), ("text", "Done.")]])
            with mock.patch.object(board_session, "TURN_BYTES", 3000):
                held = self.reads()
                self.assertEqual([(turn.cut, entries(turn)) for turn in held.turns], [(True, [("text", "Done.")])])
                self.assertEqual(entries(held.turn_at(seconds(3))), [("text", "Done.")])

    def test_an_older_turn_is_found_by_its_time(self):
        turns = [[typed(n * 10, "Prompt " + str(n)), gives(n * 10 + 1, "o" * (n % 7) * 90), says(n * 10 + 2, "Answer " + str(n))] for n in range(120)]
        turns[40][1]["timestamp"] = at(330)   # a line that came late, with an earlier time
        self.write([one for turn in turns for one in turn])
        with mock.patch.multiple(board_session, END_BYTES=1500, CHUNK=900):
            held = self.reads()
            self.assertLess(len(held.turns), 10)
            for n in range(120):
                self.assertEqual(entries(held.turn_at(seconds(n * 10 + 3))), [("you", "Prompt " + str(n)), ("text", "Answer " + str(n))])
            self.assertIsNone(held.turn_at(seconds(-5)))

    def test_a_file_of_300_mb_is_never_read_whole(self):
        blob = "o" * 100_000
        turn = lambda n: lines_of([typed(n * 10, "Prompt " + str(n)), gives(n * 10 + 1, blob), gives(n * 10 + 2, blob), gives(n * 10 + 3, blob), says(n * 10 + 4, "Answer " + str(n))])
        with open(self.path, "w") as file:
            for n in range(1050):
                file.write(turn(n))
        self.assertGreater(self.path.stat().st_size, 300_000_000)
        read = []
        whole = board_session.record_of
        with mock.patch.object(board_session, "record_of", lambda line: read.append(len(line)) or whole(line)):
            began = time.monotonic()
            held = self.reads()
            first, end_bytes = time.monotonic() - began, sum(read)
            for n in range(5, 1050, 50):
                self.assertEqual(entries(held.turn_at(seconds(n * 10 + 5)))[-1], ("text", "Answer " + str(n)))
            old, old_bytes = time.monotonic() - began - first, sum(read) - end_bytes
            before = sum(read)
            with open(self.path, "a") as file:
                file.write(turn(1050))
            began = time.monotonic()
            held.follow()
            follow = time.monotonic() - began
        print("\n300 MB: the end %.2f s, %.1f MB read; 21 older turns %.2f s, %.1f MB; one more turn %.3f s, %.1f MB" % (first, end_bytes / 1e6, old, old_bytes / 1e6, follow, (sum(read) - before) / 1e6))
        self.assertLess(end_bytes, 6_000_000)
        self.assertLess(old_bytes / 21, 4_000_000)
        self.assertLess(sum(read) - before, 400_000)

    def test_codex_keeps_the_same_in_its_own_form(self):
        event = lambda minutes, kind, **more: {"timestamp": at(minutes), "type": "event_msg", "payload": dict({"type": kind}, **more)}
        item = lambda minutes, kind, **more: event(minutes, "item_completed", item=dict({"type": kind}, **more))
        self.write([event(0, "task_started", turn_id="turn-1"), item(1, "UserMessage", content=[{"type": "text", "text": "Run it"}]), item(2, "Reasoning", summary_text=["THOUGHT"]),
                    item(3, "CommandExecution", command=["/bin/zsh", "-lc", "make test"], aggregated_output="OUTPUT"), item(4, "FileChange", changes={"/work/web-shop/a.py": {"diff": "DIFF"}}),
                    item(5, "HookPrompt", fragments=[{"text": "HOOK"}]), {"timestamp": at(5), "type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"text": "SYSTEM"}]}},
                    item(6, "AgentMessage", content=[{"type": "Text", "text": "Green."}]),
                    event(7, "task_started", turn_id="turn-2"), item(8, "UserMessage", content=[{"type": "text", "text": board_session.OWN_PROMPTS[0] + " (cards: W1)"}]), event(9, "agent_message", message="On it.")])
        held = self.reads(agent_codex)
        self.assertEqual([(turn.id, entries(turn)) for turn in held.turns], [("turn-1", [("you", "Run it"), ("step", "Ran(make test)"), ("step", "Edited(a.py)"), ("text", "Green.")]), ("turn-2", [("text", "On it.")])])


class OnABoard(BoardTest):
    """A board with its server, two cards, and an invented conversation of its home session."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.file = Path(os.environ["HOME"]) / ".claude" / "projects" / "-work-web-shop" / (SID + ".jsonl")
        self.file.parent.mkdir(parents=True)
        self.write(*[{"op": "set", "collection": "streams", "doc_id": name, "data": {"no": n, "title": "Card " + name, "state": "idle"}} for n, name in ((1, "a"), (2, "b"))])

    def put(self, *records, path=None):
        with open(path or self.file, "a", encoding="utf-8") as file:
            file.write(lines_of(records))

    def line(self, doc_id, card, minutes, sid=SID, **more):
        self.write({"op": "set", "collection": "talk", "doc_id": doc_id, "data": dict({"stream": card, "who": "claude", "kind": "update", "text": "line " + doc_id, "at": at(minutes), "sid": sid, "sidAt": at(minutes)}, **more)})


class CardTest(OnABoard):
    """Which turns belong to a card."""

    def ask(self, card="a", headers=None, **more):
        origin = {"Origin": "http://127.0.0.1:" + str(self.info["port"])}
        return self.call("POST", "/api/session", dict({"page": True, "card": card}, **more), headers=origin if headers is None else headers)

    def turns(self, card="a", **more):
        status, answer = self.ask(card, **more)
        self.assertEqual((status, answer.get("why")), (200, ""), answer)
        return answer["turns"]

    def words(self, card="a"):
        return [[entry["text"] for entry in turn["entries"]] for turn in self.turns(card)]

    def test_only_the_turns_that_wrote_on_the_card(self):
        self.put(typed(0, "For a"), says(1, "About a."), typed(10, "For b"), says(11, "About b."), typed(20, "For none"), says(21, "Nothing."), typed(30, "For a again"), says(31, "More."))
        self.line("l1", "a", 1), self.line("l2", "b", 11), self.line("l3", "a", 31)
        self.assertEqual(self.words("a"), [["For a", "About a."], ["For a again", "More."]])
        self.assertEqual(self.words("b"), [["For b", "About b."]])
        self.assertEqual([(turn["lines"], turn["several"], turn["at"]) for turn in self.turns("a")], [(["l1"], False, at(0)), (["l3"], False, at(30))])

    def test_a_turn_that_was_given_a_reply_on_the_card_belongs_before_it_writes_a_line(self):
        self.write({"op": "set", "collection": "items", "doc_id": "note-on-a", "data": {"stream": "a", "askedBy": "you", "title": "Is it up?", "reply": "Is it up?", "status": "answered", "repliedAt": at(0)}},
                   {"op": "set", "collection": "items", "doc_id": "ask-on-a", "data": {"stream": "a", "askedBy": "claude", "title": "Which colour?", "choice": "Red", "status": "answered", "repliedAt": at(0.5)}})
        self.put(woken(1), says(2, "I look."))
        self.line("l0", "b", -10)  # so that the conversation is known on this board
        self.assertEqual(self.ask("a")[1]["why"], "No conversation is known for this card yet.")
        self.line("l1", "a", -20)
        self.assertEqual(self.words("a"), [])
        self.put(runs(3, "Bash", command="board.py batch <<'E'\n" + json.dumps([{"op": "update", "collection": "items", "doc_id": name, "data": {"seenAt": at(0)}} for name in ("note-on-a", "ask-on-a")]) + "\nE"))
        [turn] = self.turns("a")
        self.assertEqual(turn["you"], [{"question": "", "words": "Is it up?"}, {"question": "Which colour?", "words": "Red"}])
        self.assertFalse(turn["several"])
        # A name in a command that stamps nothing makes no turn of the card.
        self.put(typed(20, "Else"), runs(21, "Bash", command="board.py get items/note-on-a"))
        self.assertEqual(len(self.turns("a")), 1)

    def test_of_a_turn_on_several_cards_the_commands_are_counted_only(self):
        self.put(typed(0, "Do both"), runs(1, "Bash", command="make a"), runs(2, "Bash", command="make b"), says(3, "**W1** done.\n\n**W2** done."))
        self.line("l1", "a", 2), self.line("l2", "b", 2.5)
        [turn] = self.turns("a")
        self.assertEqual((turn["several"], turn["steps"], [entry["kind"] for entry in turn["entries"]]), (True, 2, ["you", "text"]))
        self.assertNotIn("make b", json.dumps(turn))

    def test_a_turn_that_worked_on_another_card_without_a_line_there_is_on_several(self):
        self.write({"op": "set", "collection": "items", "doc_id": "q1", "data": {"stream": "b", "askedBy": "claude", "title": "Which?", "status": "open"}})
        several = {"python3 board.py finish W2 --text done": True, "python3 board.py --project /work/web-shop block b --by W1": True, "python3 board.py finish W1 --text done": False,
                   "python3 board.py batch <<'E'\n[{\"op\": \"add\", \"collection\": \"items\", \"data\": {\"stream\": \"b\", \"title\": \"Which?\"}}]\nE": True,
                   "python3 board.py batch <<'E'\n[{\"op\": \"update\", \"collection\": \"streams\", \"doc_id\": \"b\", \"data\": {\"state\": \"idle\"}}]\nE": True,
                   "python3 board.py batch <<'E'\n[{\"doc_id\": \"q1\", \"op\": \"update\", \"collection\": \"items\", \"data\": {}}]\nE": True,
                   "python3 board.py batch <<'E'\n[{\"op\": \"update\", \"collection\": \"streams\", \"doc_id\": \"a\", \"data\": {\"news\": \"W2 waits for this\"}}]\nE": False,
                   "python3 board.py batch <<'E'\n[{\"op\": \"update\", \"collection\": \"streams\", \"doc_id\": \"card-that-is-gone\", \"data\": {}}]\nE": True,
                   "python3 board.py get streams/b": False, "python3 board.py status": False, "make b": False}
        for n, command in enumerate(several):
            self.put(typed(n * 10, "Go"), runs(n * 10 + 1, "Bash", command=command), says(n * 10 + 2, "Done."))
            self.line("l" + str(n), "a", n * 10 + 2)
        self.assertEqual({command: turn["several"] for command, turn in zip(several, self.turns("a"))}, several)
        self.assertFalse(self.ask("b")[1].get("turns"))   # to work on a card without a line there is no turn of that card

    def test_a_file_written_for_the_board_names_its_cards_too(self):
        self.put(typed(0, "Go"), runs(1, "Write", file_path="/tmp/w.json", content=json.dumps([{"op": "add", "collection": "items", "data": {"stream": "b"}}])), runs(2, "Bash", command="python3 board.py batch /tmp/w.json"))
        self.line("l1", "a", 3)
        self.assertTrue(self.turns("a")[0]["several"])

    def test_a_card_that_is_deleted_meanwhile_still_counts(self):
        self.put(typed(0, "Do both"), runs(1, "Bash", command="make secret-of-b"), runs(2, "Bash", command="python3 board.py batch <<'E'\n" + json.dumps([{"op": "set", "collection": "talk", "doc_id": name, "data": {"stream": card}} for name, card in (("l1", "a"), ("l2", "b"))]) + "\nE"))
        self.line("l1", "a", 2), self.line("l2", "b", 2)
        self.assertTrue(self.turns("a")[0]["several"])
        self.write({"op": "delete", "collection": "talk", "doc_id": "l2"}, {"op": "delete", "collection": "streams", "doc_id": "b"})
        [turn] = self.turns("a")
        self.assertEqual((turn["several"], turn["steps"]), (True, 2))

    def test_a_reply_from_after_the_turn_is_not_given_in_it(self):
        self.write({"op": "set", "collection": "items", "doc_id": "ask-on-a", "data": {"stream": "a", "askedBy": "claude", "title": "Red or blue?", "choice": "Red", "status": "answered", "repliedAt": at(30)}})
        self.put(typed(0, "Go"), runs(1, "Bash", command="python3 board.py batch <<'E'\n" + json.dumps([{"collection": "items", "doc_id": "ask-on-a", "seenAt": "x"}]) + "\nE"), says(2, "I asked."), typed(40, "Next"), says(41, "Else."))
        self.line("l1", "a", 2, item="ask-on-a")
        [turn] = self.turns("a")
        self.assertEqual((turn["you"], turn["items"]), ([], []))
        self.line("l2", "a", 41, item="ask-on-a")
        self.assertEqual([turn["you"] for turn in self.turns("a")], [[], [{"question": "Red or blue?", "words": "Red"}]])

    def test_a_request_or_a_line_in_a_wrong_form_ends_no_connection(self):
        self.put(typed(0, "One"))
        self.line("l1", "a", 1)
        for card in (["a"], {"a": 1}, None, 5):
            self.assertEqual(self.ask(card)[0], 400, card)
        self.line("odd", "a", 1, sid=7)
        self.assertEqual(self.words("a"), [["One"]])

    def test_a_long_turn_belongs_by_a_line_from_its_start(self):
        output = "o" * 100_000
        self.put(typed(0, "Long"), says(1, "I begin."), *[gives(2, output) for _ in range(260)], says(5, "Still at it."))
        self.line("l1", "a", 1.5)
        [turn] = self.turns("a")
        self.assertEqual((turn["cut"], [entry["text"] for entry in turn["entries"]]), (False, ["Long", "I begin.", "Still at it."]))

    def test_only_what_changed_is_sent_again(self):
        self.put(typed(0, "One"), says(1, "First."), typed(10, "Two"), says(11, "Second."))
        self.line("l1", "a", 1), self.line("l2", "a", 11)
        have = {turn["id"]: turn["mark"] for turn in self.turns()}
        self.put(says(12, "Third."))
        again = self.turns(have=have)
        self.assertEqual([sorted(turn) == ["id", "mark"] for turn in again], [True, False])
        self.assertEqual([entry["text"] for entry in again[1]["entries"]], ["Two", "Second.", "Third."])

    def test_the_newest_turns_come_first_and_more_on_a_wish(self):
        self.put(*[one for n in range(12) for one in (typed(n * 10, "P" + str(n)), says(n * 10 + 1, "A"))])
        for n in range(12):
            self.line("l" + str(n), "a", n * 10 + 1)
        answer = self.ask(turns=5)[1]
        self.assertEqual(([turn["entries"][0]["text"] for turn in answer["turns"]], answer["more"], answer["whole"]), (["P7", "P8", "P9", "P10", "P11"], True, True))
        answer = self.ask(turns=50)[1]
        self.assertEqual((len(answer["turns"]), answer["more"]), (12, False))

    def test_a_conversation_that_went_on_in_another_file_shows_each_turn_once(self):
        self.put(typed(0, "One"), says(1, "First."))
        self.put(typed(0, "One"), says(1, "First."), typed(10, "Two"), says(11, "Second."), path=self.file.with_name(OTHER + ".jsonl"))
        self.line("l1", "a", 1), self.line("l2", "a", 11, sid=OTHER)
        self.assertEqual(self.words(), [["One", "First."], ["Two", "Second."]])
        self.assertEqual([turn["lines"] for turn in self.turns()], [["l1"], ["l2"]])

    def test_who_may_ask(self):
        self.put(typed(0, "One"))
        self.line("l1", "a", 1)
        self.assertEqual(self.ask(headers={})[0], 403)                      # board.py and an agent, which hold the token, name no page
        self.assertEqual(self.ask(page=False)[0], 403)
        self.assertEqual(self.ask(headers={"Origin": "http://shop.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/session", {"page": True, "card": "a"}, token="wrong")[0], 403)
        self.assertEqual(self.call("GET", "/api/session?card=a")[0], 404)
        self.assertEqual(self.ask("none")[0], 404)

    def test_why_there_is_nothing_to_show(self):
        self.assertEqual(self.ask(only="why")[1]["why"], "No conversation is known for this card yet.")
        self.line("l1", "a", 1)
        self.assertEqual(self.ask(only="why")[1]["why"], "The file of this conversation is not on this computer.")
        self.put(typed(0, "One"))
        self.assertEqual(self.ask(only="why")[1], {"why": ""})
        self.call("POST", "/api/seen", {"sid": OTHER, "event": "prompt", "agent": "bob", "folder": str(self.project), "session": "bob"})
        self.write({"op": "update", "collection": "streams", "doc_id": "b", "data": {"owner": "bob"}})
        self.assertEqual(self.ask("b", only="why")[1]["why"], "Bob does not show its conversation to the board, but for the turns that the board runs.")

    def test_what_was_read_is_forgotten_after_ten_minutes_and_when_a_token_changes(self):
        store = mock.Mock(lock=threading.RLock(), docs={"streams": {"a": {"data": {"no": 1}}}, "items": {}, "talk": {"l1": {"id": "l1", "data": {"stream": "a", "sid": SID, "sidAt": at(1)}}}}, records={}, hooks_seen={}, claude_ids={})
        store.home_session.return_value, store.driver.newest_record.return_value = "home", (SID, {})
        self.put(typed(0, "It is new-token"), says(1, "First."))
        tokens, clock = [], [1000.0]
        sessions = board_session.Sessions(store, self.project, lambda: list(tokens))
        words = lambda: sessions.answer({"card": "a"})["turns"][0]["entries"][0]["text"]
        with mock.patch.object(board_session.time, "monotonic", lambda: clock[0]):
            self.assertEqual(words(), "It is new-token")
            held = sessions.open[SID, "file"]
            clock[0] += board_session.KEPT_SECONDS - 1
            words()
            self.assertIs(sessions.open[SID, "file"], held)
            clock[0] += board_session.KEPT_SECONDS + 1
            store.docs["talk"].clear()
            store.driver.newest_record.return_value = (None, {})
            store.driver.adapter_of.return_value = None
            sessions.answer({"card": "a"})
            self.assertEqual(sessions.open, {})
            store.driver.newest_record.return_value = (SID, {})
            store.docs["talk"]["l1"] = {"id": "l1", "data": {"stream": "a", "sid": SID, "sidAt": at(1)}}
            words()
            tokens.append("new-token")
            self.assertEqual(words(), LEFT_OUT)

    def test_nothing_of_it_is_written_down(self):
        self.put(typed(0, "Words of a kind"), says(1, "An answer of a kind"))
        self.line("l1", "a", 1)
        self.assertEqual(self.words(), [["Words of a kind", "An answer of a kind"]])
        kept = [path for path in self.project.rglob("*") if path.is_file() and b"of a kind" in path.read_bytes()]
        self.assertEqual(kept, [])
        snapshot = self.call("GET", "/api/docs/talk")[1]
        self.assertNotIn("of a kind", json.dumps(snapshot))


class Reader(Person):
    """Alice, whose board is on no team."""

    def go(self):
        self.browser.send("Page.navigate", self.page, url="http://127.0.0.1:" + str(self.member.info["port"]) + "/")
        self.until("state.loaded >= 7", 40)


@unittest.skipUnless(CHROME, "needs Chrome to open the page")
class PageTest(OnABoard):
    """The switch on the real page, with a real mouse and real keys, in the stacked view and in the split view."""

    TURNS = 14

    def setUp(self):
        super().setUp()
        for n in range(self.TURNS):
            self.turn(n)
        self.turn(self.TURNS, card="b")

    def turn(self, n, card="a"):
        self.put(typed(n * 10, "Question " + str(n)), runs(n * 10 + 1, "Bash", command="make step-" + str(n)), says(n * 10 + 2, "Answer " + str(n) + ".\n\n" + "It takes a few words more to fill a line or two of the window. " * 6))
        self.line("l" + str(n), card, n * 10 + 2)

    def open(self, view="stacked", width=1280, height=800, card="a"):
        """The page with the Chat of the card open."""
        who = Reader(self, self, "Alice", width, height)
        who.run("setView(" + json.dumps(view) + ");")
        who.click(("#row-" if view == "split" else "#head-") + card)
        who.click("#tab-talk-" + card)
        who.until("document.getElementById('talk-%s')" % card)
        return who

    def session(self, who, card="a", turns=TURNS):
        who.click("#view-session-" + card)
        who.until("document.querySelectorAll('#session-%s .sessturn[id]').length === %d" % (card, turns))

    def rect(self, who, selector):
        return who.run("const r = document.querySelector(" + json.dumps(selector) + ").getBoundingClientRect(); return { top: r.top, bottom: r.bottom };")

    def beside(self, who, card="a"):
        """How far the newest is from the text box: under it in Short and Full, over it in Session."""
        return who.run("""const bar = document.getElementById("notebar-%s").getBoundingClientRect(), end = document.getElementById("sessend-%s"), talk = document.getElementById("talk-%s");
return end ? { gap: bar.top - end.getBoundingClientRect().bottom, seen: bar.bottom <= innerHeight + 1 && bar.top > 0 } : { gap: talk.firstElementChild.getBoundingClientRect().top - bar.bottom, seen: bar.top >= Math.max(0, document.getElementById("tab-talk-%s").getBoundingClientRect().bottom - 1) && bar.bottom < innerHeight };""" % (card, card, card, card))

    def test_the_newest_stands_beside_the_text_box_in_each_position(self):
        for view, width, height in (("stacked", 1280, 800), ("split", 1280, 800), ("stacked", 1280, 560), ("split", 1280, 560), ("stacked", 400, 800)):
            with self.subTest(view=view, width=width, height=height):
                who = self.open(view, width=width, height=height)
                who.run("keepChoice('board-chat-view', 'short'); chatView = 'short'; render();")
                for position in ("full", "session", "short", "session", "full"):
                    self.session(who) if position == "session" else who.click("#view-%s-a" % position)
                    who.until("document.querySelector('#view-%s-a').getAttribute('aria-checked') === 'true'" % position)
                    self.assertTrue(wait_until(lambda: self.beside(who)["seen"] and -1 <= self.beside(who)["gap"] <= 110, 5), (position, self.beside(who)))
                    if position == "session":
                        switch = self.rect(who, "#view-short-a")
                        self.assertTrue(0 <= switch["top"] and switch["bottom"] < height, switch)   # one leaves from the newest without a scroll
                        words = who.run("return [...document.querySelectorAll('#session-a .sessyou .txt')].map(n => [n.textContent, n.getBoundingClientRect().top]);")
                        self.assertEqual([word for word, _ in words], ["Question " + str(n) for n in range(self.TURNS)])
                        self.assertEqual(sorted(words, key=lambda pair: pair[1]), words)
                    ends = who.run("return [...document.querySelectorAll('.face .chatend')].map(n => n.textContent.split(' \u00b7 ')[0]);")
                    self.assertEqual(ends, {"session": ["Oldest", "Newest"]}.get(position, ["Oldest shown here"]))

    def test_the_turn_one_reads_stays_in_view_from_one_position_to_the_next(self):
        for view in ("stacked", "split"):
            with self.subTest(view=view):
                who = self.open(view)
                who.run("chatView = 'session'; keepChoice('board-chat-view', 'session'); render();")
                who.until("document.querySelectorAll('#session-a .sessturn').length === " + str(self.TURNS))
                who.run("const r = document.querySelector('[data-lines=\"l6\"]').getBoundingClientRect(); scrollCards(cardPane(), r.top - 300); await new Promise(done => setTimeout(done, 200));")
                first = "const top = chatTop(document.getElementById('notebar-a').closest('.stream'), cardPane()); return [...document.querySelectorAll('.face [data-lines]')].map(e => [e.dataset.lines, e.getBoundingClientRect()]).find(([, r]) => r.bottom > top + 8)"
                read, top = who.run(first + ".map(x => typeof x === 'string' ? x : x.top);")
                self.assertIn(read, ("l5", "l6"))
                for position in ("short", "full", "session"):
                    who.click("#view-%s-a" % position)
                    who.until("document.querySelector('#view-%s-a').getAttribute('aria-checked') === 'true'" % position)
                    place = lambda: who.run("const e = document.querySelector('.face [data-lines=\"" + read + "\"]'); if (!e) return null; const r = e.getBoundingClientRect(); return [r.top, r.bottom, innerHeight];")
                    self.assertTrue(wait_until(lambda: place() and place()[1] > 60 and place()[0] < place()[2] - 60, 5), (position, place()))

    def test_it_follows_the_end_and_does_not_pull_down_who_scrolled_up(self):
        for view in ("stacked", "split"):
            with self.subTest(view=view):
                who = self.open(view)
                self.session(who, turns=who.run("return state.talk.filter(t => t.stream === 'a').length;"))
                n = who.run("return state.talk.length;") + 20
                self.turn(n)
                who.until("document.querySelector('#session-a').textContent.includes('Answer %d.')" % n)
                self.assertTrue(self.beside(who)["seen"] and self.beside(who)["gap"] <= 60, self.beside(who))
                who.browser.send("Input.dispatchMouseEvent", who.page, type="mouseWheel", x=900, y=400, deltaX=0, deltaY=-900)
                who.until("!document.querySelector('.sessnew').hidden")
                who.run("await new Promise(done => setTimeout(done, 300));")
                self.assertEqual(who.run("return document.querySelector('.sessnew').textContent;"), "Newest")
                was = self.rect(who, '#session-a [data-lines="l8"]')
                self.put(says(n * 10 + 3, "Said later. " * 200))
                who.until("document.querySelector('#session-a').textContent.includes('Said later.')")
                self.assertAlmostEqual(self.rect(who, '#session-a [data-lines="l8"]')["top"], was["top"], delta=1)
                who.run("render();")
                self.assertAlmostEqual(self.rect(who, '#session-a [data-lines="l8"]')["top"], was["top"], delta=1)
                who.press("New below")
                self.assertTrue(wait_until(lambda: self.beside(who)["seen"] and self.beside(who)["gap"] <= 60, 5), self.beside(who))
                self.assertTrue(who.run("return document.querySelector('.sessnew').hidden;"))

    def test_a_selection_and_a_code_box_stay_while_the_page_asks_again(self):
        self.put(typed(500, "Show it"), says(501, "The one line:\n\n```\n" + "wide " * 80 + "\n```\n\nSelect me."))
        self.line("l500", "a", 501)
        who = self.open()
        self.session(who, turns=self.TURNS + 1)
        who.run("""const pre = [...document.querySelectorAll('#session-a pre')].pop(); pre.scrollLeft = 120;
const words = [...document.querySelectorAll('#session-a .sessyou .txt')].pop(); getSelection().selectAllChildren(words);
window.taken = 0; new MutationObserver(found => { for (const one of found) for (const node of one.removedNodes) if (node.classList && node.classList.contains("sessturn")) taken++; }).observe(document.getElementById("session-a"), { childList: true });
window.asked = 0; const ask = window.board.session; window.board.session = (body) => { asked++; return ask(body); };""")
        who.until("asked >= 3")
        self.put(says(502, "And one more."))
        who.until("document.querySelector('#session-a').textContent.includes('And one more.')")
        self.assertEqual(who.run("return [taken, getSelection().toString().trim(), [...document.querySelectorAll('#session-a pre')].pop().scrollLeft];"), [0, "Show it", 120])

    def test_nothing_on_the_page_takes_the_text_out_of_it(self):
        self.put(typed(500, "Quiet words"), says(501, "More quiet words with [a link](https://shop.example/a) and `src/quiet.py`."))
        self.line("l500", "a", 501)
        who = self.open()
        who.run("""pinsOn = true; window.sent = []; const get = window.fetch; window.fetch = (address, how) => { sent.push(String(address) + ((how || {}).body || "")); return get(address, how); };""")
        self.session(who, turns=self.TURNS + 1)
        offers = "await new Promise(done => setTimeout(done, 100)); return [document.getElementById('pinSel').hidden, document.getElementById('askSel').hidden, selectionPin(), selectedInBlock()];"
        nothing = [True, True, None, None]
        self.assertEqual(who.run("getSelection().selectAllChildren([...document.querySelectorAll('#session-a .txt')].pop()); " + offers), nothing)
        # From the card's head to its text box, right across the conversation, and out of it on either side.
        for start, end in (("#head-a", "#notebar-a"), ("#head-a", "#session-a .txt"), ("#session-a .txt", "#notebar-a"), (".chatfind .wait", "#sessend-a")):
            self.assertEqual(who.run("const range = document.createRange(); range.setStartBefore(document.querySelector('%s')); range.setEndAfter(document.querySelector('%s')); getSelection().removeAllRanges(); getSelection().addRange(range); " % (start, end) + offers), nothing, (start, end))
        who.click("(document.querySelector('.steps > div'))")
        # No button in it but Copy, nothing in it that one can drag onto the board, no hit in the board's search, and none of it in what the page keeps or sends.
        self.assertEqual(who.run("return [...document.querySelectorAll('#session-a button')].map(b => b.textContent).filter(words => !/^(Copy|Copy path|Newest|New below)$/.test(words));"), [])
        self.assertEqual(who.run("return document.querySelectorAll('#session-a [draggable=true], #session-a [data-source], #session-a .pinbtn, #session-a .askbtn, #session-a .keepbtn').length;"), 0)
        self.assertEqual(who.run("return searchCards(state.streams, []).live.length === undefined ? -1 : (state.query = 'quiet', searchCards(state.streams, []).live.length);"), 0)
        who.run("state.query = ''; render(); keepPlace();")
        self.assertEqual(who.run("return [...sent, JSON.stringify(localStorage), JSON.stringify(sessionStorage), location.href, document.title].filter(text => /quiet/i.test(text));"), [])
        # A selection on the same card outside of the conversation is still offered.
        who.click("#view-short-a")
        who.until("document.getElementById('talk-a')")
        self.assertEqual(who.run("getSelection().selectAllChildren(document.querySelector('#talk-a .txt')); return selectionPin().text;"), "line l500")

    def test_what_one_sends_from_further_up_leads_to_the_end(self):
        for view in ("stacked", "split"):
            with self.subTest(view=view):
                who = self.open(view)
                self.session(who)
                who.browser.send("Input.dispatchMouseEvent", who.page, type="mouseWheel", x=900, y=400, deltaX=0, deltaY=-1200)
                who.until("!document.querySelector('.sessnew').hidden")
                who.click("#ask-a")
                who.type("Sent from " + view)
                who.click("#send-a")
                who.until("[...document.querySelectorAll('#session-a .sessyou .txt')].pop().textContent === 'Sent from %s'" % view)
                place = lambda: who.run("const r = [...document.querySelectorAll('#session-a .sessyou .txt')].pop().getBoundingClientRect(), bar = document.getElementById('notebar-a').getBoundingClientRect(); return r.top > 0 && r.bottom <= bar.top;")
                self.assertTrue(wait_until(place, 3), self.beside(who))

    def test_from_the_end_of_a_session_to_a_long_chat_the_box_comes_into_view_too(self):
        self.write(*[{"op": "set", "collection": "talk", "doc_id": "n" + str(n), "data": {"stream": "a", "who": "claude", "kind": "update", "text": "Note " + str(n), "at": at(-n - 1)}} for n in range(40)])
        for view in ("stacked", "split"):
            with self.subTest(view=view):
                who = self.open(view)
                who.click("#view-full-a")
                who.press("Show all 54")
                self.session(who)
                who.click("#view-short-a")
                self.assertTrue(wait_until(lambda: self.beside(who)["seen"] and -1 <= self.beside(who)["gap"] <= 110, 5), self.beside(who))

    def test_a_scroll_right_after_a_change_of_position_is_not_undone(self):
        """Also one that no wheel, key or press made, such as that of a screen reader or of the browser's own search."""
        for view, height in (("stacked", 800), ("split", 560)):
            for position in ("session", "short", "full"):
                with self.subTest(view=view, position=position):
                    who = self.open(view, height=height)
                    who.run("for (const id of Object.keys(sessions)) sessions[id].aside = false; chatView = '%s'; render();" % ("short" if position != "short" else "full"))
                    self.session(who) if position == "session" else who.click("#view-%s-a" % position)
                    who.run("await new Promise(done => setTimeout(done, 700));")
                    moved = who.run("const at = () => cardPane() ? cardPane().scrollTop : scrollY; const was = at(); scrollCards(cardPane(), %d); await new Promise(done => setTimeout(done, 100)); const now = at(); render(); if (sessionShown('a')) await askSession('a'); await new Promise(done => setTimeout(done, 1500)); return [was, now, at()];" % (-600 if position == "session" else 250))
                    self.assertGreater(abs(moved[1] - moved[0]), 100, moved)
                    self.assertAlmostEqual(moved[2], moved[1], delta=2)

    def test_a_scroll_stays_also_when_the_session_is_drawn_before_the_browser_tells_of_it(self):
        """As on a slow machine: the answer of the server comes between the scroll and its event, or older turns are still being read."""
        for view in ("stacked", "split"):
            for how in ("drawn at once", "still reading"):
                with self.subTest(view=view, how=how):
                    who = self.open(view, height=560)
                    who.run("for (const id of Object.keys(sessions)) sessions[id].aside = false; chatView = 'short'; render();")
                    if how == "still reading":
                        who.run("const real = window.board.session; window.board.session = async (body) => Object.assign(await real(body), { whole: false });")
                    self.session(who)
                    who.run("await new Promise(done => setTimeout(done, 700));")
                    was, now = who.run("const was = scrolledTo(); scrollCards(cardPane(), -600); %s await new Promise(done => setTimeout(done, 600)); return [was, scrolledTo()];" % ("drawSession('a'); render();" if how == "drawn at once" else ""))
                    self.assertAlmostEqual(was - now, 600, delta=2)

    def test_the_end_stays_over_a_text_box_that_grows(self):
        who = self.open()
        self.session(who)
        # At once, and not at the next answer of the server, which puts the end back too: from here on none comes.
        who.run("window.board.session = () => new Promise(() => {}); await new Promise(done => setTimeout(done, 1500)); document.getElementById('ask-a').style.height = '240px'; await new Promise(done => setTimeout(done, 300));")
        self.assertTrue(-1 <= self.beside(who)["gap"] <= 60, self.beside(who))

    def test_the_place_is_kept_when_something_changes_above(self):
        who = self.open()
        self.session(who)
        who.browser.send("Input.dispatchMouseEvent", who.page, type="mouseWheel", x=900, y=400, deltaX=0, deltaY=-700)
        who.until("!document.querySelector('.sessnew').hidden")
        who.run("await new Promise(done => setTimeout(done, 300));")
        was = self.rect(who, '#session-a [data-lines="l11"]')["top"]
        # An older turn grows by a line of the card that comes late, and one more turn turns out to be on this card.
        self.put(typed(-20, "Before all"), says(-19, "Words. " * 200))
        os.replace(self.reordered(), self.file)
        self.line("early", "a", -19)
        who.until("document.querySelector('#session-a').textContent.includes('Before all')")
        self.assertAlmostEqual(self.rect(who, '#session-a [data-lines="l11"]')["top"], was, delta=1)

    def reordered(self):
        """The conversation's file with its records in the order of their times."""
        records = sorted(map(json.loads, self.file.read_text().splitlines()), key=lambda one: one["timestamp"])
        path = self.file.with_suffix(".new")
        path.write_text(lines_of(records))
        return path

    def test_the_choice_holds_for_the_next_time_and_the_keys_reach_it(self):
        who = self.open()
        self.assertEqual(who.run("return document.querySelector('.viewswitch [aria-checked=true]').textContent;"), "Short")
        who.run("document.getElementById('view-short-a').focus({ preventScroll: true });")
        who.key("ArrowRight")
        who.until("document.activeElement.id === 'view-full-a' && chatView === 'full'")
        who.key("ArrowRight")
        who.until("document.activeElement.id === 'view-session-a' && document.querySelectorAll('#session-a .sessturn').length === " + str(self.TURNS))
        who.go()  # the card is open on its Chat, as it was
        who.until("document.querySelectorAll('#session-a .sessturn').length === " + str(self.TURNS))
        self.assertTrue(wait_until(lambda: self.beside(who)["seen"] and self.beside(who)["gap"] <= 60, 5), self.beside(who))

    def test_a_card_without_a_conversation_has_it_in_grey_with_the_reason(self):
        self.write({"op": "set", "collection": "streams", "doc_id": "c", "data": {"no": 3, "title": "Card c", "state": "idle"}},
                   {"op": "set", "collection": "talk", "doc_id": "c1", "data": {"stream": "c", "who": "claude", "kind": "update", "text": "Hello", "at": at(1), "sid": OTHER, "sidAt": at(1)}})
        who = self.open(card="c")
        who.until("document.getElementById('view-session-c').getAttribute('aria-disabled') === 'true'")
        why = "The file of this conversation is not on this computer."
        self.assertEqual(who.run("return document.getElementById('view-session-c').title;"), why)
        who.click("#view-session-c")
        who.until("document.getElementById('err').textContent === " + json.dumps(why))
        self.assertEqual(who.run("return chatView;"), "short")

    def test_what_the_person_sends_stands_there_until_a_turn_has_it(self):
        who = self.open()
        self.session(who)
        who.click("#ask-a")
        who.type("Is all well?")
        who.click("#send-a")
        last = "[...document.querySelectorAll('#session-a .sessyou .txt')].pop().textContent"
        who.until(last + " === 'Is all well?'")
        self.assertLessEqual(self.beside(who)["gap"], 90)
        [item] = [doc for doc in self.call("GET", "/api/docs/items?whole=1")[1]["docs"] if doc["data"].get("reply") == "Is all well?"]
        now = datetime.now(timezone.utc) + timedelta(seconds=1)
        minutes = (now - DAY).total_seconds() / 60
        self.put(woken(minutes), runs(minutes + 0.01, "Bash", command="board.py update items/" + item["id"] + " seenAt=now"))
        self.write({"op": "update", "collection": "items", "doc_id": item["id"], "data": {"seenAt": item["data"]["repliedAt"]}})
        who.until("document.querySelector('#session-a .steps:last-of-type') && document.querySelector('#session-a').textContent.includes('board.py update items/')")
        self.assertEqual(who.run("return [...document.querySelectorAll('#session-a .sessyou .txt')].filter(n => n.textContent === 'Is all well?').length;"), 1)

    def test_a_text_is_never_markup_and_a_link_to_a_line_leaves_the_session(self):
        self.put(typed(500, "<img src=x onerror=\"window.ran = 1\">"), says(501, "<script>window.ran = 1</script>\n\n| a | b |\n|---|---|\n| <b>c</b> | d |"), runs(502, "Bash", command="echo '<img src=x onerror=window.ran=1>'"))
        self.line("l500", "a", 501)
        who = self.open()
        self.session(who, turns=self.TURNS + 1)
        self.assertEqual(who.run("return [window.ran || 0, document.querySelectorAll('#session-a img, #session-a script, #session-a b').length, document.querySelectorAll('#session-a table').length];"), [0, 0, 1])
        who.run("goToSource(state.streams.find(s => s.id === 'a'), { talk: 'l3' }, 'jumpmark');")
        who.until("document.querySelector('.jumpmark')")
        self.assertEqual(who.run("return [viewOf('a'), chatView];"), ["full", "session"])

    def test_of_a_turn_on_several_cards_the_part_that_names_this_one_shows(self):
        self.put(typed(600, "Do both"), runs(601, "Bash", command="make both"), says(602, "**W1** is green.\n\n**W2** is red."))
        self.line("m1", "a", 602), self.line("m2", "b", 602)
        who = self.open()
        self.session(who, turns=self.TURNS + 1)
        text = who.run("return [...document.querySelectorAll('#session-a .sessturn')].pop().innerText;")
        self.assertIn("1 step on several cards", text)
        self.assertIn("W1 is green.", text)
        self.assertIn("What may be about another one is left out.", text)
        for other in ("W2 is red", "make both", "Do both"):
            self.assertNotIn(other, text)

    def test_each_message_of_a_turn_on_two_cards_is_taken_by_itself_in_session_and_in_full(self):
        self.write({"op": "update", "collection": "streams", "doc_id": "b", "data": {"no": 11}})
        self.put(typed(600, "Go on"), says(601, "**W1** is done, with 14 tests.\n\nThey took a minute."), runs(602, "Bash", command="make b"), says(603, "Now the other card: its customer is Example Corp."),
                 says(604, "**W11** is done too."), says(605, "Both are pushed. W1 waits for your look."))
        self.line("m1", "a", 605), self.line("m2", "b", 605)
        start, text = agent_claude.turn_from_hook({"transcript_path": str(self.file)})
        self.assertEqual(self.call("POST", "/api/turn", {"sid": SID, "start": start, "text": text})[1]["kept"], True)
        who = self.open()
        self.session(who, turns=self.TURNS + 1)
        shown = {"session": who.run("return [...document.querySelectorAll('#session-a .sessturn')].pop().innerText;")}
        who.click("#view-full-a")
        who.until("document.querySelector('.said.turn')")
        shown["full"] = who.run("return document.querySelector('.said.turn > .txt').innerText;")
        for position, words in shown.items():
            for own in ("W1 is done, with 14 tests.", "They took a minute.", "W1 waits for your look."):
                self.assertIn(own, words, position)
            for other in ("Example Corp", "W11"):
                self.assertNotIn(other, words, position)
        self.assertIn("Example Corp", who.run("return [...document.querySelectorAll('.said.turn details')].pop().textContent;"))   # the rest of the message, folded
        self.assertNotIn("\u2063", who.run("return document.querySelector('.said.turn').innerText;"))


class Asks:
    """The page's question, to a board whose server runs in this process."""

    def open_board(self):
        super().open_board()
        self.server.sessions = board_session.Sessions(self.store, self.project, lambda: ["token"])

    def ask(self, card="card", **more):
        return self.call("POST", "/api/session", dict({"page": True, "card": card}, **more), headers={"Origin": "http://127.0.0.1:" + str(self.info["port"])})[1]


class CodexRunTest(Asks, CodexTest):
    def test_a_turn_the_board_runs_belongs_to_its_card_before_codex_wrote_a_line(self):
        self.script([{"say": "I look."}, {"command": "make test", "until": "go"}, {"say": "Done."}])
        note = self.write("Is it up?")
        running = lambda: getattr(self.store.driver.sessions.get("codex"), "now", None)
        self.assertTrue(wait_until(lambda: running() and running().begun, 10), self.heard())
        now = running()
        event = lambda moment, kind, **more: {"timestamp": moment, "type": "event_msg", "payload": dict({"type": kind}, **more)}
        path = Path(os.environ["CODEX_HOME"]) / "sessions/2026/12/28" / ("rollout-2026-12-28T10-00-00-" + now.sid + ".jsonl")
        path.parent.mkdir(parents=True)
        path.write_text(lines_of([event(at(0), "task_started", turn_id="before"), event(at(1), "agent_message", message="Of another card."),
                                  event(now.start, "task_started", turn_id="now"), event(now.start, "user_message", message=board_session.OWN_PROMPTS[0]), event(now.start, "agent_message", message="I look.")]))
        [turn] = self.ask("cx")["turns"]
        self.assertEqual((turn["id"], turn["you"], [entry["text"] for entry in turn["entries"]]), ("now", [{"question": "", "words": "Is it up?"}], ["I look."]))
        self.assertEqual(self.ask("cx2")["turns"], [])
        self.flag("go")
        self.closed(note)
        self.assertEqual([turn["id"] for turn in self.ask("cx")["turns"]], ["now"])


class BobTest(Asks, DriverTest):
    """An agent whose conversation the board has only in the memory of its window."""

    def test_a_turn_the_board_runs_shows_while_it_runs_without_its_outputs(self):
        self.put("streams", "second", title="Another card", no=3, state="idle", owner="bob")
        self.assertEqual(self.ask(only="why"), {"why": ""})
        self.plan([{"send": {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "THOUGHT"}}}, {"say": "First the files."}, *running("a", "ls " + TOKEN), finished("a", "OUTPUT"),
                   *running("b", "make test"), {"until": "go"}, {"say": "Two files."}], [{"say": "The other one."}])
        note = self.note("How many files?")
        shown = lambda: [entry["text"] for turn in self.ask()["turns"] for entry in turn["entries"]]
        self.assertTrue(wait_until(lambda: "Ran(make test)" in shown(), 10), self.ask())
        [turn] = self.ask()["turns"]
        self.assertEqual(turn["you"], [{"question": "", "words": "How many files?"}])
        self.assertEqual(shown(), ["First the files.", "Ran(" + COMMAND_LEFT_OUT + ")", "Ran(make test)"])
        self.flag("go")
        self.closed(note)
        self.assertEqual(shown()[-1], "Two files.")
        self.closed(self.note("And here?", card="second"))
        self.assertEqual(len(self.ask()["turns"]), 1)
        [turn] = self.ask("second")["turns"]
        self.assertEqual((turn["you"][0]["words"], [entry["text"] for entry in turn["entries"]]), ("And here?", ["The other one."]))

    def test_a_bob_the_board_does_not_run_says_why(self):
        self.switch(False)
        self.assertIn("does not show its conversation", self.ask(only="why")["why"])


if __name__ == "__main__":
    unittest.main()
