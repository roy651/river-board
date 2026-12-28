"""Tests for the full text of a turn: the plugin's Stop hook (board_hooks.py), the server's turn routes, the `sid` and
`sidAt` board.py stamps, the page's link from a chat line to its turn, and the read-only copy leaving turns out.
Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_board
from test_board import NODE, PAGE, BoardTest, page_function, wait_until

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
HOOKS = SKILL / "board_hooks.py"
sys.path.insert(0, str(SKILL))
import agent_claude  # noqa: E402
import board_hooks  # noqa: E402
import mirror  # noqa: E402

SID = "d7141425-45a8-43a5-a8ac-ca21cb4db7d7"
OTHER_SID = "aaaaaaaa-45a8-43a5-a8ac-ca21cb4db7d7"


def iso(moment):
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


# Records in the shape Claude Code writes them to a session's transcript (one JSON object per line), cut down to the
# fields the hook reads plus a few it must ignore.

def prompt(at, text, **extra):
    return dict({"type": "user", "timestamp": at, "isSidechain": False, "promptId": "p-" + at, "origin": {"kind": "human"},
                 "message": {"role": "user", "content": text}}, **extra)


def said(at, *blocks):
    return {"type": "assistant", "timestamp": at, "isSidechain": False, "message": {"role": "assistant", "content": list(blocks)}}


def text(value):
    return {"type": "text", "text": value}


def tool_call(name):
    return {"type": "tool_use", "id": "toolu_1", "name": name, "input": {"command": "echo hi"}}


def tool_result(at, output):
    return {"type": "user", "timestamp": at, "isSidechain": False, "promptId": "p",
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": output}]}}


def transcript(start="2026-12-15T10:05:00.500Z"):
    """Two turns. The second, which starts at `start`, has thinking, a tool call and its result, a skill's text
    (isMeta), a compaction summary, a subagent's record and an api-request-blob record whose message has the user role:
    only Claude's two text blocks are the turn's text."""
    return [
        {"type": "queue-operation", "timestamp": "2026-12-15T10:00:00.000Z", "operation": "enqueue"},
        prompt("2026-12-15T10:00:01.000Z", "first question"),
        said("2026-12-15T10:00:03.000Z", text("first answer")),
        prompt(start, "second question"),
        said(start, {"type": "thinking", "thinking": "private reasoning"}),
        said(start, text("Part one.")),
        {"type": "user", "timestamp": start, "isCompactSummary": True, "isVisibleInTranscriptOnly": True,
         "message": {"role": "user", "content": "This session is being continued from a previous conversation..."}},
        said(start, tool_call("Bash")),
        tool_result(start, "TOOL OUTPUT"),
        {"type": "user", "timestamp": start, "isMeta": True, "message": {"role": "user", "content": [text("SKILL TEXT")]}},
        {"type": "api-request-blob", "message": {"role": "user", "content": [text("BLOB TEXT")]}},
        dict(said(start, text("SUBAGENT TEXT")), isSidechain=True),
        said(start, text("Part two.")),
    ]


def lines_of(records):
    return [json.dumps(r) for r in records]


def last_first(records):
    return reversed(lines_of(records))


class TranscriptTest(unittest.TestCase):
    def test_the_last_turn_is_its_text_blocks_only_across_a_compaction(self):
        start, said_text = agent_claude.turn_of(last_first(transcript()), "Part two.")
        self.assertEqual(start, "2026-12-15T10:05:00.500Z")
        self.assertEqual(said_text, "Part one." + agent_claude.BETWEEN_MESSAGES + "Part two.")

    def test_a_task_notification_starts_a_turn(self):
        records = transcript() + [prompt("2026-12-15T10:06:00.000Z", "<task-notification>done</task-notification>", origin={"kind": "task-notification"}),
                                  said("2026-12-15T10:06:01.000Z", text("The task finished."))]
        self.assertEqual(agent_claude.turn_of(last_first(records), None), ("2026-12-15T10:06:00.000Z", "The task finished."))

    def test_a_turn_with_no_text(self):
        records = transcript() + [prompt("2026-12-15T10:07:00.000Z", "run it"), said("2026-12-15T10:07:01.000Z", tool_call("Bash")),
                                  tool_result("2026-12-15T10:07:02.000Z", "ok")]
        self.assertEqual(agent_claude.turn_of(last_first(records), None), ("2026-12-15T10:07:00.000Z", ""))

    def test_the_last_message_is_added_when_the_transcript_lags(self):
        start, said_text = agent_claude.turn_of(last_first(transcript()), "Part three, not written yet.")
        self.assertEqual(said_text, agent_claude.BETWEEN_MESSAGES.join(["Part one.", "Part two.", "Part three, not written yet."]))

    def test_a_line_that_is_not_json_is_skipped(self):
        lines = lines_of(transcript()[:6]) + ["{broken", ""] + lines_of(transcript()[6:])
        self.assertEqual(agent_claude.turn_of(reversed(lines), None), ("2026-12-15T10:05:00.500Z", "Part one." + agent_claude.BETWEEN_MESSAGES + "Part two."))

    def test_a_long_text_is_cut_with_a_note(self):
        cut = board_hooks.cut("x" * 25000)
        self.assertTrue(cut.startswith("x" * 20000 + "\n\n[Cut at 20 000 characters of 25 000.]"))
        self.assertEqual(board_hooks.cut("short"), "short")

    def test_reading_from_the_end_gives_the_simple_parse(self):
        """A large transcript, read backwards in small chunks so lines cross chunk borders, gives the same turn as
        parsing the whole file. With a read limit that stops short of the turn's prompt, the text found is kept."""
        records = [prompt("2026-12-15T09:%02d:00.000Z" % (n % 60), "old question %d" % n) for n in range(2000)]
        records += [said("2026-12-15T09:59:00.000Z", text("old answer " + "y" * 500))] * 2000
        records += transcript()[3:6] + [tool_result("2026-12-15T10:05:01.000Z", "z" * 300000)] + transcript()[6:]
        path = Path(tempfile.mkdtemp(prefix="board-test-transcript-")) / "large.jsonl"
        path.write_text("\n".join(lines_of(records)) + "\n")
        self.assertGreater(path.stat().st_size, 1_000_000)
        whole = agent_claude.turn_of(reversed(path.read_text().splitlines()), None)
        self.assertEqual(whole, ("2026-12-15T10:05:00.500Z", "Part one." + agent_claude.BETWEEN_MESSAGES + "Part two."))
        with mock.patch.object(agent_claude, "READ_CHUNK", 4093):
            self.assertEqual(agent_claude.turn_of(agent_claude.lines_from_end(path), None), whole)
            with mock.patch.object(agent_claude, "READ_MAX", 200000):
                self.assertEqual(agent_claude.turn_of(agent_claude.lines_from_end(path), None), (None, "Part two."))
        self.assertEqual(list(agent_claude.lines_from_end(path.with_name("missing.jsonl"))), [])


class HookTest(BoardTest):
    def run_hook(self, hook, folder=None, **environment):
        folder = folder or self.project
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(folder), **environment)
        stdin = hook if isinstance(hook, str) else json.dumps(hook)
        return subprocess.run([sys.executable, str(HOOKS), "stop"], input=stdin, capture_output=True, text=True, timeout=20, cwd=folder, env=env)

    def stop_input(self, start):
        path = self.project / "transcript.jsonl"
        path.write_text("\n".join(lines_of(transcript(iso(start)))) + "\n")
        return {"session_id": SID, "transcript_path": str(path), "cwd": str(self.project), "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": "Part two."}

    def line(self, doc_id, sid, sid_at, stream="a", at="2026-12-15T09:00:00Z"):
        data = {"stream": stream, "who": "claude", "kind": "update", "text": "line " + doc_id, "at": at}
        if sid:
            data.update(sid=sid, sidAt=iso(sid_at))
        return {"op": "set", "collection": "talk", "doc_id": doc_id, "data": data}

    def turn_files(self):
        folder = self.project / ".claude" / "board" / "data" / "turns"
        return {f.stem: json.loads(f.read_text())["data"] for f in folder.glob("*.json")} if folder.is_dir() else {}

    def assert_silent(self, done):
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_a_turn_is_kept_with_the_lines_its_session_wrote_in_it(self):
        self.start_server()
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        # Linked: this session's lines stamped after the start, even one whose own `at` is back-dated. Not linked: a
        # line of this session stamped before the start, another session's line, a line with no stamp.
        self.write(self.line("before", SID, start - timedelta(seconds=30)), self.line("in1", SID, start + timedelta(seconds=10)),
                   self.line("backdated", SID, start + timedelta(seconds=20), stream="b", at="2020-01-01T00:00:00Z"),
                   self.line("other", OTHER_SID, start + timedelta(seconds=10)), self.line("plain", None, None))
        self.assert_silent(self.run_hook(self.stop_input(start)))
        [(doc_id, turn)] = self.turn_files().items()
        self.assertEqual(doc_id, "turn-" + start.strftime("%Y%m%d%H%M%S") + "-d7141425")
        self.assertEqual((turn["sid"], turn["start"], turn["text"], sorted(turn["lines"])),
                         (SID, start.strftime("%Y-%m-%dT%H:%M:%SZ"), "Part one." + agent_claude.BETWEEN_MESSAGES + "Part two.", ["backdated", "in1"]))
        self.assertRegex(turn["end"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
        # The page asks for a card's turns: a turn shows on each card it wrote to.
        self.assertEqual([t["id"] for t in self.call("GET", "/api/turns?stream=a")[1]["turns"]], [doc_id])
        self.assertEqual([t["id"] for t in self.call("GET", "/api/turns?stream=b")[1]["turns"]], [doc_id])
        self.assertEqual(self.call("GET", "/api/turns?stream=c")[1]["turns"], [])

    def test_a_kept_turn_also_records_the_hook_folder_and_its_session(self):
        # The conversation that opens a board runs its start hook before the board exists, so only its turn ends can
        # put its folder in the session record; a turn that wrote to the board must do that too, not only an empty one.
        self.start_server()
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.line("in1", SID, start + timedelta(seconds=10)))
        self.assert_silent(self.run_hook(self.stop_input(start)))
        self.assertEqual(len(self.turn_files()), 1)
        record = json.loads((self.project / ".claude" / "board" / "sessions.json").read_text())[SID]
        self.assertEqual((record["folder"], record["folderSession"]), (str(self.project), "home"))

    def test_no_turn_when_the_session_wrote_no_line(self):
        self.start_server()
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.line("other", OTHER_SID, start + timedelta(seconds=10)), self.line("before", SID, start - timedelta(seconds=5)))
        self.assert_silent(self.run_hook(self.stop_input(start)))
        self.assertEqual(self.turn_files(), {})

    def test_the_hook_never_starts_a_server(self):
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.assert_silent(self.run_hook(self.stop_input(start)))  # no server.json
        self.assertFalse((self.project / ".claude" / "board" / "server.json").exists())
        process = self.start_server()  # a server that has stopped leaves its server.json behind
        process.terminate()
        process.wait()
        self.assert_silent(self.run_hook(self.stop_input(start)))
        server = json.loads((self.project / ".claude" / "board" / "server.json").read_text())
        self.assertEqual(server["pid"], process.pid)
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", server["port"]), timeout=1).close()

    def test_silent_without_a_board(self):
        folder = Path(tempfile.mkdtemp(prefix="board-test-noboard-"))
        hook = dict(self.stop_input(datetime.now(timezone.utc)), cwd=str(folder))
        self.assert_silent(self.run_hook(hook, folder=folder))
        self.assertFalse((folder / ".claude").exists())

    def test_silent_on_a_broken_transcript_and_a_broken_input(self):
        self.start_server()
        self.write(self.line("in1", SID, datetime.now(timezone.utc)))
        (self.project / "transcript.jsonl").write_bytes(b"\xff\xfe not json at all\n{\n")
        hook = {"session_id": SID, "transcript_path": str(self.project / "transcript.jsonl"), "cwd": str(self.project)}
        for given in [hook, dict(hook, transcript_path=str(self.project / "missing.jsonl")), "not json", "[]", dict(hook, session_id="x; rm")]:
            self.assert_silent(self.run_hook(given))
        self.assertEqual(self.turn_files(), {})

    def test_the_off_switch_and_the_explain_child(self):
        self.start_server()
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.line("in1", SID, start + timedelta(seconds=10)))
        self.assert_silent(self.run_hook(self.stop_input(start), RIVER_BOARD_NO_TURNS="1"))
        self.assertEqual(self.turn_files(), {})

    def test_the_server_keeps_the_newest_300(self):
        folder = self.project / ".claude" / "board" / "data" / "turns"
        folder.mkdir(parents=True)
        for n in range(300):
            doc_id = "turn-2026121409%04d-aaaaaaaa" % n
            (folder / (doc_id + ".json")).write_text(json.dumps({"id": doc_id, "data": {"sid": "a", "text": "t", "lines": []}, "version": 1}))
        self.start_server()
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.line("in1", SID, start + timedelta(seconds=10)))
        self.run_hook(self.stop_input(start))
        ids = self.turn_files()
        self.assertEqual(len(ids), 300)
        self.assertNotIn("turn-20261214090000-aaaaaaaa", ids)
        self.assertIn("turn-20261214090001-aaaaaaaa", ids)
        self.assertIn("turn-" + start.strftime("%Y%m%d%H%M%S") + "-d7141425", ids)

    @unittest.skipIf(os.name == "nt", "POSIX permission bits")
    def test_turn_files_are_the_owners_only(self):
        self.start_server()
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.line("in1", SID, start + timedelta(seconds=10)))
        self.run_hook(self.stop_input(start))
        [path] = (self.project / ".claude" / "board" / "data" / "turns").glob("*.json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    @unittest.skipIf(os.name == "nt", "runs the hook command in sh")
    def test_the_hook_command_is_quiet_without_python(self):
        hooks = json.loads((SKILL.parent.parent / "hooks" / "hooks.json").read_text())
        command = hooks["hooks"]["Stop"][0]["hooks"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(SKILL.parent.parent))
        empty, failing = Path(tempfile.mkdtemp(prefix="board-test-nopython-")), Path(tempfile.mkdtemp(prefix="board-test-badpython-"))
        (failing / "python3").write_text("#!/bin/sh\necho broken >&2\nexit 9009\n")
        (failing / "python3").chmod(0o755)
        for folder in [empty, failing]:
            done = subprocess.run(["/bin/sh", "-c", command], input="{}", capture_output=True, text=True, env={"PATH": str(folder)}, timeout=20)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""), folder)

    def test_board_py_stamps_the_session_and_the_write_time(self):
        self.start_server()
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
        line = {"stream": "s", "who": "claude", "kind": "update", "text": "hi", "at": "2020-01-01T00:00:00Z"}
        before = datetime.now(timezone.utc)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SID}):
            self.assertEqual(self.cli("set", "talk", "a", "--data", json.dumps(line)).returncode, 0)
            self.assertEqual(self.cli("set", "talk", "b", "--data", json.dumps(dict(line, who="you"))).returncode, 0)
            batch = self.project / "batch.json"
            batch.write_text(json.dumps([{"op": "set", "collection": "talk", "doc_id": "c", "data": line}]))
            self.assertEqual(self.cli("batch", str(batch)).returncode, 0)
        self.assertEqual(self.cli("set", "talk", "d", "--data", json.dumps(line)).returncode, 0)
        talk = {doc["id"]: doc["data"] for doc in self.call("GET", "/api/docs/talk")[1]["docs"]}
        self.assertEqual({k: talk[k].get("sid") for k in "abcd"}, {"a": SID, "b": None, "c": SID, "d": None})
        stamped = datetime.fromisoformat(talk["a"]["sidAt"].replace("Z", "+00:00"))
        self.assertTrue(before <= stamped <= datetime.now(timezone.utc))
        self.assertEqual(talk["a"]["at"], "2020-01-01T00:00:00Z")


class PrivateCollectionsTest(BoardTest):
    def test_turns_and_explains_leave_the_generic_channels(self):
        self.start_server()
        events, connection = self.open_stream("page")
        self.assertTrue(wait_until(lambda: len(events) >= 7, 5))
        for collection in ["turns", "explains"]:
            status, answer = self.write({"op": "set", "collection": collection, "doc_id": "x", "data": {"summary": "planted"}})
            self.assertEqual((status, answer["error"]), (400, "turns, explains and work are written by the board's server only"))
            self.assertEqual(self.call("GET", "/api/docs/" + collection)[0], 404)
            self.assertEqual(self.call("GET", "/api/docs/" + collection + "/x")[0], 404)
            refused = self.cli("set", collection, "x", "--data", "{}")
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("written by the board's server only", refused.stderr)
        start = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.write({"op": "set", "collection": "talk", "doc_id": "l", "data": {"stream": "a", "who": "claude", "sid": SID, "sidAt": iso(start + timedelta(seconds=5))}})
        self.assertEqual(self.call("POST", "/api/turn", {"sid": SID, "start": iso(start), "text": "t"})[1]["kept"], True)
        connection.shutdown(socket.SHUT_RDWR)
        connection.close()
        self.assertEqual({e[1]["collection"] for e in events if e[0] == "docs"}, set(test_board.COLLECTIONS))

    def test_pages_hear_which_cards_have_a_new_turn(self):
        self.start_server()
        page, page_connection = self.open_stream("page")
        waiter, waiter_connection = self.open_stream("waiter", "home")
        self.assertTrue(wait_until(lambda: len(page) >= 7 and waiter, 5))
        start = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.write(*[{"op": "set", "collection": "talk", "doc_id": doc_id, "data": {"stream": stream, "who": "claude", "sid": SID, "sidAt": iso(start + timedelta(seconds=5))}}
                     for doc_id, stream in [("l1", "b"), ("l2", "a"), ("l3", "a")]])
        self.call("POST", "/api/turn", {"sid": SID, "start": iso(start), "text": "SECRET TURN TEXT"})
        self.assertTrue(wait_until(lambda: any(name == "turn" for name, _ in page), 5))
        self.assertEqual([data for name, data in page if name == "turn"], [{"streams": ["a", "b"]}])
        for connection in [page_connection, waiter_connection]:
            connection.shutdown(socket.SHUT_RDWR)
            connection.close()
        self.assertNotIn("turn", [name for name, _ in waiter])
        self.assertNotIn("SECRET", json.dumps(page + waiter))

    def test_the_turn_route_takes_only_a_turn(self):
        self.start_server()
        start = iso(datetime.now(timezone.utc) - timedelta(minutes=1))
        good = {"sid": SID, "start": start, "text": "t"}
        for bad in [dict(good, lines=["x"]), dict(good, sid="x y"), dict(good, start="yesterday"), dict(good, text=""),
                    dict(good, text="x" * 20101), {"sid": SID, "start": start}]:
            self.assertEqual(self.call("POST", "/api/turn", bad)[0], 400, list(bad))
        self.assertEqual(self.call("POST", "/api/turn", good), (200, {"kept": False}))

    def test_the_turn_routes_check_token_host_and_origin(self):
        self.start_server()
        good = {"sid": SID, "start": iso(datetime.now(timezone.utc)), "text": "t"}
        for method, path, body in [("POST", "/api/turn", good), ("GET", "/api/turns?stream=a", None)]:
            self.assertEqual(self.call(method, path, body, token="wrong")[0], 403)
            self.assertEqual(self.call(method, path, body, headers={"Host": "evil.example:80"})[0], 403)
            self.assertEqual(self.call(method, path, body, headers={"Origin": "http://evil.example"})[0], 403)
            self.assertEqual(self.call(method, path, body)[0], 200)


class LeftOutTest(BoardTest):
    def test_the_read_only_copy_and_the_snapshot_leave_turns_out(self):
        data = self.project / ".claude" / "board" / "data"
        (data / "turns").mkdir(parents=True)
        (data / "turns" / "turn-1.json").write_text(json.dumps({"id": "turn-1", "data": {"sid": SID, "text": "SECRET TURN TEXT", "lines": ["l"]}, "version": 1}))
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "Card", "state": "running"}},
                   {"op": "set", "collection": "talk", "doc_id": "l", "data": {"stream": "a", "who": "claude", "text": "hi"}})
        ops, _, _ = mirror.plan(data, {}, datetime.now(timezone.utc))
        page = json.dumps(ops)
        self.assertIn("Card", page)
        self.assertNotIn("SECRET TURN TEXT", page)
        self.assertNotIn("turns", mirror.read_data(data))
        self.assertEqual(self.cli("snapshot").returncode, 0)
        self.assertNotIn("SECRET TURN TEXT", (self.project / ".claude" / "board" / "snapshot.json").read_text())


@unittest.skipUnless(NODE, "needs node to run the page's code")
class TurnPageTest(BoardTest):
    FAKE_DOM = test_board.PageCodeTest.FAKE_DOM
    TREE = test_board.PageCodeTest.TREE
    TEAM_STUBS = test_board.PageCodeTest.TEAM_STUBS
    page_helpers = test_board.PageCodeTest.page_helpers
    structure_script = test_board.PageCodeTest.structure_script
    run_page_code = test_board.PageCodeTest.run_page_code

    def test_a_line_links_to_the_turn_that_lists_it(self):
        script = self.page_helpers() + page_function("turnOf") + """
const turns = [{ id: "t1", lines: ["a", "b"] }, { id: "t2", lines: ["c"] }, { id: "t3" }];
console.log(JSON.stringify(["a", "b", "c", "d"].map(id => (turnOf({ id }, turns) || {}).id || null)));
"""
        self.assertEqual(self.run_page_code(script), ["t1", "t1", "t2", None])

    def test_a_cards_turns_are_asked_for_again_only_when_claude_writes_a_line(self):
        script = self.page_helpers() + "let jumpMark = null;\n" + page_function("cardTurns") + """
const turnsOf = {}; let asked = [], renders = 0;
const render = () => { renders++; };
globalThis.window = { board: { turns: async (stream) => { asked.push(stream); return [{ id: "T" + asked.length }]; } } };
const lines = [{ id: "1", who: "claude" }, { id: "2", who: "you" }];
const settle = () => new Promise(r => setTimeout(r, 10));
(async () => {
  const first = cardTurns({ id: "a" }, lines); await settle();
  const second = cardTurns({ id: "a" }, lines); await settle();
  cardTurns({ id: "a" }, lines.concat([{ id: "3", who: "you" }])); await settle();
  cardTurns({ id: "a" }, lines.concat([{ id: "4", who: "claude" }])); await settle();
  const third = cardTurns({ id: "a" }, lines.concat([{ id: "4", who: "claude" }]));
  console.log(JSON.stringify({ first, second, third, asked, renders }));
})();
"""
        result = self.run_page_code(script)
        self.assertEqual(result, {"first": [], "second": [{"id": "T1"}], "third": [{"id": "T2"}], "asked": ["a", "a"], "renders": 2})

    def test_a_cards_turns_are_asked_for_again_when_a_turn_is_kept_or_an_ask_failed(self):
        script = self.page_helpers() + "let jumpMark = null;\n" + page_function("cardTurns") + page_function("turnsChanged") + """
const turnsOf = {}; let asked = 0, failing = true, renders = 0, chatView = "full", answer = null;
const render = () => { renders++; };
globalThis.window = { board: { turns: (stream) => { asked++; if (failing) return Promise.reject(new Error("down")); return new Promise(r => { answer = r; }); } } };
const lines = [{ id: "1", who: "claude" }];
const settle = () => new Promise(r => setTimeout(r, 10));
(async () => {
  const card = { id: "a" };
  cardTurns(card, lines); await settle();
  const failedThenAgain = [asked, renders];
  failing = false;
  cardTurns(card, lines); await settle();
  answer([{ id: "T1" }]); await settle();
  cardTurns(card, lines); await settle();
  const afterAnswer = asked;
  // The turn is kept after the line: the server's event makes the page ask again, with no new line.
  turnsChanged(["a", "other"]); cardTurns(card, lines); await settle();
  // An event that comes while that ask is under way makes the page ask once more after its answer.
  turnsChanged(["a"]); answer([{ id: "T1" }]); await settle();
  cardTurns(card, lines); await settle();
  answer([{ id: "T1" }, { id: "T2" }]); await settle();
  const final = cardTurns(card, lines); await settle();
  console.log(JSON.stringify({ failedThenAgain, afterAnswer, asked, final }));
})();
"""
        result = self.run_page_code(script)
        self.assertEqual(result["failedThenAgain"], [1, 0])
        self.assertEqual(result["afterAnswer"], 2)
        self.assertEqual(result["asked"], 4)
        self.assertEqual(result["final"], [{"id": "T1"}, {"id": "T2"}])

    def test_full_text_shows_the_turn_in_place_of_its_lines(self):
        page = PAGE.read_text()
        script = self.structure_script(page) + "\n".join(page_function(name, page) for name in ["timed", "talkFace", "lineItem", "chatStatus", "unseen", "turnOf", "fold", "cardSession"]) + """
document.createTextNode = (text) => String(text);
FakeNode.prototype.setAttribute = function (k, v) { this[k] = v; };
applyZone("UTC");
const pinned = [];
const pinnable = (node, stream, source) => { pinned.push(source.talk); return node; };
const askedFold = () => null, storedOn = () => false, saveOn = () => {}, render = () => {};
const openFolds = new Set();
let listening = { sessions: [], home: "home" };
let shown = "short";
const viewOf = () => shown, viewSwitch = () => el("div", "viewswitch"), oldestLine = () => el("div", "chatend");
globalThis.window = { board: { turns: () => null } };
const cardTurns = () => [{ id: "T", sid: "s1", start: "2026-12-15T10:00:30Z", end: "2026-12-15T10:06:00Z", text: "WHAT CLAUDE WROTE", lines: ["1", "2", "elsewhere"] }];
const line = (id, who) => ({ id, stream: "a", who, kind: "update", item: "", text: "line " + id, at: "2026-12-15T10:0" + id + ":00Z" });
const state = { streams: [], items: [], talk: [line("1", "claude"), line("2", "claude"), line("3", "you"), line("4", "claude")] };
// Each entry of the chat: its head, what shows open (the folds left out), and each fold as [label, open, its lines' heads].
const entry = (n) => ({
  who: textOf(n.children[0]),
  open: n.children.slice(1).filter(c => c.tag !== "details").map(textOf),
  folds: n.children.filter(c => c.tag === "details").map(d => [textOf(d.children[0]), !!d.open, d.children[1].children.map(c => textOf(c.children[0]))]) });
const view = () => { pinned.length = 0; const face = talkFace({ id: "a" }); return { entries: face.querySelectorAll(".talk")[0].children.map(entry), pinned: pinned.slice() }; };
const off = view();
shown = "full";
const on = view();
const search = (find) => { chats.a.find = find; talkFace({ id: "a" }); return chats.a.matches; };
const matches = { full: search("what claude wrote"), folded: search("line 1"), own: search("line 3"), alone: search("line 4") };
// The current match: inside the folded lines it opens their fold; in the full text it leaves the fold closed.
const foldOpen = (find) => { chats.a.find = find; chats.a.at = 0; openFolds.clear(); const box = talkFace({ id: "a" }).querySelectorAll(".talk")[0]; chats.a.at = -1;
  return box.children[2].children.find(c => c.tag === "details").open === true; };
const opened = { folded: foldOpen("line 2"), full: foldOpen("what claude wrote") };
chats.a.find = "";
globalThis.window = {};
const elsewhere = talkFace({ id: "a" }).querySelectorAll(".viewswitch").length;
console.log(JSON.stringify({ off, on, matches, opened, elsewhere }));
"""
        result = self.run_page_code(script)
        head = lambda who, n, kind: who + " · 12-15 10:0" + str(n) + " UTC · " + kind
        # Off: four short lines, newest first, each with its pin control.
        self.assertEqual([e["who"] for e in result["off"]["entries"]], [head("Claude", 4, "update"), head("You", 3, "update"), head("Claude", 2, "update"), head("Claude", 1, "update")])
        self.assertEqual([e["folds"] for e in result["off"]["entries"]], [[], [], [], []])
        self.assertEqual(result["off"]["pinned"], ["4", "3", "2", "1"])
        # On: the turn's two lines give way to one entry at the place of the last, its text open, both lines, in reading
        # order, in a closed fold under it. The person's line and Claude's line with no turn stay as they are.
        on = result["on"]["entries"]
        self.assertEqual([e["who"] for e in on], [head("Claude", 4, "update"), head("You", 3, "update"), "Claude · 12-15 10:06 UTC · in the terminal"])
        self.assertEqual(on[2]["open"], ["WHAT CLAUDE WROTE"])
        self.assertEqual(on[2]["folds"], [["Lines on the card (2)", False, [head("Claude", 1, "update"), head("Claude", 2, "update")]]])
        self.assertEqual(on[0]["open"], ["line 4"])
        # The folded lines keep their pin controls; the entry has none of its own.
        self.assertEqual(sorted(result["on"]["pinned"]), ["1", "2", "3", "4"])
        # The search reads the full text and the folded lines, both found at the entry (the turn's last line).
        self.assertEqual(result["matches"], {"full": [2], "folded": [2], "own": [1], "alone": [0]})
        self.assertEqual(result["opened"], {"folded": True, "full": False})
        self.assertEqual(result["elsewhere"], 0)

    def test_full_text_counts_a_turn_as_one_entry(self):
        """Six lines of one turn and five others: the last five entries show, and "Show 1 earlier" reveals the turn."""
        page = PAGE.read_text()
        script = self.structure_script(page) + "\n".join(page_function(name, page) for name in ["timed", "talkFace", "lineItem", "chatStatus", "unseen", "turnOf", "fold", "cardSession"]) + """
const viewOf = () => "full", viewSwitch = () => { const choice = el("div", "viewswitch"); choice.classList = { add() {} }; return choice; }, oldestLine = () => el("div", "chatend");
FakeNode.prototype.querySelector = function (selector) { return this.querySelectorAll(selector)[0] || null; };
document.createTextNode = (text) => String(text);
FakeNode.prototype.setAttribute = function (k, v) { this[k] = v; };
FakeNode.prototype.addEventListener = function (name, handler) { (this.on || (this.on = {}))[name] = handler; };
applyZone("UTC");
const pinnable = (node) => node, askedFold = () => null, saveOn = () => {}, render = () => {};
const openFolds = new Set();
let listening = { sessions: [], home: "home" };
globalThis.window = { board: { turns: () => null } };
const ids = ["1", "2", "3", "4", "5", "6"];
const turnsOf = { a: { turns: [{ id: "T", end: "2026-12-15T10:07:00Z", text: "THE TURN", lines: ids }] } };
const cardTurns = () => turnsOf.a.turns;
const line = (id, who, minute) => ({ id, stream: "a", who, kind: "update", item: "", text: "line " + id, at: "2026-12-15T10:" + String(minute).padStart(2, "0") + ":00Z" });
const state = { streams: [], items: [], talk: ids.map((id, n) => line(id, "claude", n)).concat(["a1", "a2", "a3", "a4", "a5"].map((id, n) => line(id, "you", 10 + n))) };
function showLines(id, first) { chatOf(id).first = first; }
const draw = () => { const face = talkFace({ id: "a" });
  const links = face.children.filter(c => c.className === "row").flatMap(r => r.children.map(b => [textOf(b), b]));
  return { entries: face.querySelectorAll(".talk")[0].children.map(c => textOf(c.children[0])), links }; };
const first = draw();
first.links.find(([label]) => label === "Show 1 earlier")[1].on.click();
const after = draw();
console.log(JSON.stringify({ first: [first.entries, first.links.map(l => l[0])], after: [after.entries, after.links.map(l => l[0])] }));
"""
        result = self.run_page_code(script)
        yours = ["You · 12-15 10:%d UTC · update" % m for m in range(14, 9, -1)]
        self.assertEqual(result["first"], [yours, ["Show 1 earlier", "Show all 6"]])
        self.assertEqual(result["after"], [yours + ["Claude · 12-15 10:07 UTC · in the terminal"], ["Show the last five"]])

    def test_a_new_browser_starts_with_short_and_the_choice_is_kept(self):
        page = PAGE.read_text()
        line = next(line for line in page.splitlines() if line.startswith("let chatView = "))
        script = """
const results = [];
const read = () => eval(`(() => { """ + line.replace("`", "\\`") + """ return chatView; })()`);
for (const [view, tick, other] of [[null, null, false], [null, "off", true], [null, "on", true], [null, null, true], ["session", "on", true], ["short", "on", true], ["else", "off", true]]) {
  globalThis.localStorage = {};
  const store = Object.create({ getItem(key) { return key in this ? this[key] : null; }, setItem(key, value) { this[key] = value; } });
  if (other) store["board-places"] = "{}";
  if (view) store["board-chat-view"] = view;
  if (tick) store["board-full-text"] = tick;
  globalThis.localStorage = store;
  const first = read();
  store["board-places"] = "{}";   // the first press on the page
  results.push([first, read()]);
}
console.log(JSON.stringify(results));
"""
        # The tick "Full text" of before 0.59.1 was on until somebody took it off, also in a browser where nobody touched it. What the first load
        # finds holds for the next one, when the browser is no longer new.
        self.assertEqual(self.run_page_code(script), [[view, view] for view in ("short", "short", "full", "full", "session", "short", "short")])

if __name__ == "__main__":
    unittest.main()
