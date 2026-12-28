"""Tests for the session record (sessions.json), the waiter's first line, the check that stops a command on a board
that is not its conversation's (exit 5), the board found through the record when no folder holds a pointer,
`board.py sessions` and Move to session. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests

Every conversation id here is made up. No test reads the real registry of boards: BoardTest sets RIVER_BOARD_HOME.
"""

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import test_board
from test_board import BoardTest, CLI, NODE, PAGE, PLUGIN_VERSION, SKILL, page_function, wait_until

sys.path.insert(0, str(SKILL))
import agent  # noqa: E402
import agent_claude  # noqa: E402
import board  # noqa: E402
import board_doctor  # noqa: E402
import board_hooks  # noqa: E402
import board_platform  # noqa: E402

PLUGIN = SKILL.parent.parent
ALPHA_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ID = "22222222-2222-4222-8222-222222222222"
THIRD_ID = "44444444-4444-4444-8444-444444444444"
CODEX_ID = "019b2a6e-7c1d-7b52-9a40-3f2e8d1c5a77"
OLD_COMMIT = "3ab142b"  # river-board 0.35.4, the version before the session record


def iso(moment):
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def pointer(folder, title, session="home"):
    (folder / ".claude").mkdir(parents=True, exist_ok=True)
    (folder / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": title, "session": session}))


class RecordTestBase(BoardTest):
    def env(self, conversation=ALPHA_ID):
        return dict(os.environ, CLAUDE_CODE_SESSION_ID=conversation)

    def records(self, project=None):
        path = (project or self.project) / ".claude" / "board" / "sessions.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def waiter_stream(self, session, conversation, folder=None):
        """A waiter's event stream, as board.py opens it, read on a thread. Returns the events and the socket (shut it
        down to close the stream)."""
        query = "role=waiter&session=" + quote(session, safe="") + "&claude_session=" + quote(conversation, safe="")
        query += "&folder=" + quote(folder, safe="") if folder is not None else ""
        connection = socket.create_connection(("127.0.0.1", self.info["port"]), timeout=30)
        connection.sendall(("GET /events?" + query + "&token=" + quote(self.info["token"], safe="") + " HTTP/1.1\r\nHost: 127.0.0.1:"
                            + str(self.info["port"]) + "\r\n\r\n").encode())
        lines = connection.makefile("rb")
        self.assertIn(b" 200 ", lines.readline())
        events = []

        def read():
            name = None
            try:
                for line in lines:
                    line = line.decode().rstrip("\r\n")
                    if line.startswith("event: "):
                        name = line[7:]
                    elif line.startswith("data: "):
                        events.append((name, json.loads(line[6:])))
            except (OSError, ValueError):
                pass
        threading.Thread(target=read, daemon=True).start()
        self.assertTrue(wait_until(lambda: session in self.call("GET", "/api/ping")[1]["sessions"], 10))
        return events, connection

    def close(self, connection, session):
        connection.shutdown(socket.SHUT_RDWR)
        connection.close()
        self.assertTrue(wait_until(lambda: session not in self.call("GET", "/api/ping")[1]["sessions"], 10))

    def popen(self, args, cwd, conversation=ALPHA_ID, project=None):
        command = [sys.executable, str(CLI)] + (["--project", str(project)] if project else []) + list(args)
        process = subprocess.Popen(command, cwd=cwd, env=self.env(conversation), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        return process

    def run_cli(self, args, cwd, conversation=ALPHA_ID, project=None, timeout=30):
        command = [sys.executable, str(CLI)] + (["--project", str(project)] if project else []) + list(args)
        return subprocess.run(command, cwd=cwd, env=self.env(conversation), capture_output=True, text=True, timeout=timeout)

    def end(self, process):
        """Kills a process this test started and reads what is left of its output, so its pipes are closed."""
        process.kill()
        return process.communicate()

    def stop_server_in(self, folder):
        try:
            pid = json.loads((folder / ".claude" / "board" / "server.json").read_text())["pid"]
        except (OSError, ValueError, KeyError):
            return
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    def first_line(self, process, seconds=15):
        """The first line the process prints on stdout, read while it runs; None when none comes in time."""
        got = []
        threading.Thread(target=lambda: got.append(process.stdout.readline()), daemon=True).start()
        wait_until(lambda: got, seconds)
        return got[0].rstrip("\n") if got else None

    def folder(self, prefix):
        made = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
        self.addCleanup(shutil.rmtree, made, ignore_errors=True)
        return made


class SessionRecordTest(RecordTestBase):
    """Step 1: one record per conversation id, beside claude_ids.json."""

    def test_two_names_on_one_conversation_are_both_recorded(self):
        self.start_server()
        _, alpha = self.waiter_stream("alpha", ALPHA_ID, folder=str(self.project))
        _, beta = self.waiter_stream("beta", ALPHA_ID, folder="/elsewhere/sub")
        record = self.records()[ALPHA_ID]
        self.assertEqual(sorted(record["names"]), ["alpha", "beta"])
        self.assertEqual((record["names"]["alpha"]["folder"], record["names"]["beta"]["folder"]), (str(self.project), "/elsewhere/sub"))
        for name in ("alpha", "beta"):
            self.assertRegex(record["names"][name]["since"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            self.assertRegex(record["names"][name]["heard"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        # A hook sighting with the hook's folder and the folder's session lands in the same entry.
        body = {"sid": ALPHA_ID, "event": "prompt", "agent": "claude", "folder": "/work/proj", "session": "home"}
        self.assertEqual(self.call("POST", "/api/seen", body)[0], 200)
        record = self.records()[ALPHA_ID]
        self.assertEqual((record["agent"], record["folder"], record["folderSession"]), ("claude", "/work/proj", "home"))
        self.assertRegex(record["prompt"], r"^\d{4}-")
        self.assertEqual(sorted(record["names"]), ["alpha", "beta"])
        # claude_ids.json and hooks_seen.json are written as before, for an older server and an older doctor.
        board_folder = self.project / ".claude" / "board"
        self.assertEqual(json.loads((board_folder / "claude_ids.json").read_text()), {"alpha": ALPHA_ID, "beta": ALPHA_ID})
        self.assertIn(ALPHA_ID, json.loads((board_folder / "hooks_seen.json").read_text()))
        self.assertIn("sessions.json", (board_folder / ".gitignore").read_text().splitlines())
        for connection, name in ((alpha, "alpha"), (beta, "beta")):
            self.close(connection, name)

    def test_the_conversation_behind_a_name_changes(self):
        self.start_server()
        _, first = self.waiter_stream("alpha", OTHER_ID)
        self.close(first, "alpha")
        left = self.records()[OTHER_ID]["names"]["alpha"]
        _, second = self.waiter_stream("alpha", ALPHA_ID)
        entry = self.records()[ALPHA_ID]["names"]["alpha"]
        self.assertEqual(entry["previous"], OTHER_ID)
        self.assertRegex(entry["changedAt"], r"^\d{4}-")
        self.assertEqual(self.records()[OTHER_ID]["names"]["alpha"]["heard"], left["heard"])
        # A reconnect of the same conversation under the same name keeps `since`.
        self.close(second, "alpha")
        _, third = self.waiter_stream("alpha", ALPHA_ID)
        self.assertEqual(self.records()[ALPHA_ID]["names"]["alpha"]["since"], entry["since"])
        self.close(third, "alpha")

    def test_the_hooks_send_their_folder_and_its_session(self):
        self.start_server()
        environment = {key: value for key, value in os.environ.items() if key not in ("CLAUDE_PROJECT_DIR", "RIVER_BOARD_AGENT", "CODEX_SESSION_ID", "CODEX_THREAD_ID")}
        done = subprocess.run([sys.executable, str(SKILL / "board_hooks.py"), "prompt"], input=json.dumps({"session_id": ALPHA_ID, "cwd": str(self.project)}),
                              capture_output=True, text=True, timeout=30, env=environment)
        self.assertEqual(done.returncode, 0)
        record = self.records()[ALPHA_ID]
        self.assertEqual((record["agent"], record["folder"], record["folderSession"]), ("claude", str(self.project), "home"))

    def test_an_id_that_is_not_plain_is_not_recorded(self):
        self.start_server()
        _, connection = self.waiter_stream("alpha", "x; rm -rf /")
        self.assertEqual(self.records(), {})
        self.close(connection, "alpha")
        body = {"sid": ALPHA_ID, "event": "start", "agent": "claude", "folder": 7, "session": ["no"]}
        self.assertEqual(self.call("POST", "/api/seen", body)[0], 200)
        self.assertEqual(sorted(self.records()[ALPHA_ID]), ["agent", "start"])

    def test_an_id_with_a_trailing_line_break_is_not_recorded(self):
        self.assertIsNone(board_hooks.SESSION_ID.match(ALPHA_ID + "\n"))
        self.start_server()
        body = {"sid": ALPHA_ID + "\n", "event": "start", "agent": "claude", "folder": str(self.project), "session": "home"}
        self.call("POST", "/api/seen", body)
        self.assertEqual(self.records(), {})

    def test_the_hooks_of_explain_record_nothing(self):
        """Explain's `claude` runs with RIVER_BOARD_NO_TURNS set, so its hooks, SessionStart included, do nothing."""
        self.start_server()
        environment = {key: value for key, value in os.environ.items() if key not in ("CLAUDE_PROJECT_DIR", "RIVER_BOARD_AGENT", "CODEX_SESSION_ID", "CODEX_THREAD_ID")}
        environment[board_hooks.NO_TURNS_VARIABLE] = "1"
        for event in ("start", "prompt", "stop"):
            done = subprocess.run([sys.executable, str(SKILL / "board_hooks.py"), event], input=json.dumps({"session_id": ALPHA_ID, "cwd": str(self.project)}),
                                  capture_output=True, text=True, timeout=30, env=environment)
            self.assertEqual(done.returncode, 0)
        self.assertEqual(self.records(), {})
        self.assertNotIn(ALPHA_ID, self.call("GET", "/api/sessions")[1]["records"])

    def test_the_cut_to_50_keeps_a_connected_waiter(self):
        folder = self.folder("board-records-")
        records, start = {}, datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)
        for n in range(55):
            board_doctor.note_sighting(records, "%08d-0000-4000-8000-000000000000" % n, "start", "claude", "/p", "home", start + timedelta(minutes=n))
        board_doctor.write_records(folder, records, ["00000001-0000-4000-8000-000000000000"])
        kept = json.loads((folder / "sessions.json").read_text())
        self.assertIn("00000001-0000-4000-8000-000000000000", kept)
        self.assertNotIn("00000000-0000-4000-8000-000000000000", kept)

    def test_the_newest_50_conversations_are_kept(self):
        folder = self.folder("board-records-")
        records, start = {}, datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)
        for n in range(55):
            board_doctor.note_sighting(records, "%08d-0000-4000-8000-000000000000" % n, "start", "claude", "/p", "home", start + timedelta(minutes=n))
            board_doctor.write_records(folder, records)
        kept = json.loads((folder / "sessions.json").read_text())
        self.assertEqual(len(kept), 50)
        self.assertNotIn("%08d-0000-4000-8000-000000000000" % 4, kept)
        self.assertIn("%08d-0000-4000-8000-000000000000" % 5, kept)

    def test_the_listening_event_carries_the_record_with_the_resume_command(self):
        self.start_server()
        events, page = self.open_stream("page")
        _, connection = self.waiter_stream("alpha", ALPHA_ID, folder=str(self.project))
        self.assertTrue(wait_until(lambda: any(name == "listening" and ALPHA_ID in (data.get("records") or {}) for name, data in events), 10))
        record = [data for name, data in events if name == "listening"][-1]["records"][ALPHA_ID]
        self.assertEqual((record["agentName"], record["names"]["alpha"]["listening"]), ("Claude Code", True))
        self.assertEqual(record["resume"], agent_claude.resume_command(ALPHA_ID, str(self.project)))
        self.close(connection, "alpha")
        page.shutdown(socket.SHUT_RDWR)
        page.close()

    def test_a_conversation_of_any_agent_on_the_record_leaves_the_waiters_and_the_page_working(self):
        """A Bob conversation once broke every listening event: its adapter had no resume_command."""
        agents = {"claude": ALPHA_ID, "codex": "c0de0000-0000-4000-8000-000000000001", "bob": "b0b00000-0000-4000-8000-000000000001",
                  "antigravity": "a6700000-0000-4000-8000-000000000001"}
        self.assertEqual(sorted(agents), sorted(agent.AGENTS))
        records = {}
        for name, sid in agents.items():
            board_doctor.note_sighting(records, sid, "start", name, str(self.project), None, datetime.now(timezone.utc))
        folder = self.project / ".claude" / "board"
        folder.mkdir(parents=True, exist_ok=True)
        board_doctor.write_records(folder, records)
        self.assertEqual(set(self.records()), set(agents.values()))
        self.start_server()
        self.assertEqual(self.call("GET", "/api/sessions")[0], 200)
        for turn in range(2):  # a failed start of the first waiter kept the name taken
            _, connection = self.waiter_stream("home", ALPHA_ID, folder=str(self.project))
            self.close(connection, "home")

    def test_the_ping_says_which_sessions_are_busy(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "c1", "data": {"title": "A", "state": "running", "owner": "alpha"}},
                   {"op": "set", "collection": "streams", "doc_id": "c2", "data": {"title": "B", "state": "idle"}},
                   {"op": "set", "collection": "streams", "doc_id": "c3", "data": {"title": "C", "state": "idle", "owner": "gamma"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "c2", "status": "answered", "title": "q"}})
        self.assertEqual(self.call("GET", "/api/ping")[1]["busy"], ["alpha", "home"])


class DoctorRuleTest(unittest.TestCase):
    """Step 2: doctor reads "not listening" with the page's rule, and names every conversation of the record."""
    NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    def waiter(self, seconds_ago, busy=()):
        answer = {"version": "0.36.0", "sessions": [], "heard": {"home": iso(self.NOW - timedelta(seconds=seconds_ago))}, "busy": list(busy)}
        line = board_doctor.waiter_line(agent_claude, answer, "home", self.NOW)
        return line["state"]

    def test_one_minute_idle_ten_minutes_busy(self):
        self.assertEqual([self.waiter(50), self.waiter(70)], ["info", "problem"])
        self.assertEqual([self.waiter(500, busy=["home"]), self.waiter(700, busy=["home"])], ["info", "problem"])
        self.assertFalse(hasattr(board_doctor, "BETWEEN_REPLIES"))

    def test_the_sessions_report_names_every_conversation_home_first(self):
        records = {
            ALPHA_ID: {"agent": "claude", "folder": "/p", "folderSession": "home",
                       "names": {"alpha": {"since": "2026-12-17T11:00:00Z", "heard": "2026-12-17T11:58:00Z", "folder": "/p"},
                                 "home": {"since": "2026-12-17T10:00:00Z", "heard": "2026-12-17T11:59:00Z", "folder": "/p"}}},
            CODEX_ID: {"agent": "codex", "folder": "/q", "folderSession": "codexer", "prompt": "2026-12-17T11:50:00Z"},
        }
        seen = {OTHER_ID: {"agent": "claude", "start": "2026-12-17T09:00:00Z"}}
        rows = board_doctor.session_report(agent_claude, seen, ["home"], {OTHER_ID: "old"}, records, "home")
        self.assertEqual([(row["name"], row["sid"], row["home"]) for row in rows],
                         [("home", ALPHA_ID, True), ("alpha", ALPHA_ID, False), ("codexer", CODEX_ID, False), ("old", OTHER_ID, False)])
        self.assertEqual([row.get("listening") for row in rows], [True, False, None, False])
        self.assertEqual(rows[2]["prompt"], "2026-12-17T11:50:00Z")

    def test_the_connected_waiter_comes_first_under_its_name(self):
        """A conversation seen only by its hooks in the home folder, newer than the home waiter, does not displace it."""
        records = {
            ALPHA_ID: {"agent": "claude", "names": {"home": {"since": "2026-12-17T10:00:00Z", "heard": "2026-12-17T10:00:00Z"}}},
            OTHER_ID: {"agent": "claude", "folderSession": "home", "prompt": "2026-12-17T11:59:00Z"},
        }
        rows = board_doctor.session_report(agent_claude, {}, ["home"], {THIRD_ID: "gamma"}, records, "home", {"home": ALPHA_ID})
        self.assertEqual([(row["name"], row["sid"], row["latest"], row.get("listening")) for row in rows],
                         [("home", ALPHA_ID, True, True), ("home", OTHER_ID, False, None), ("gamma", THIRD_ID, True, False)])

    def test_hook_times_under_an_id_that_is_not_plain_are_not_read(self):
        folder = Path(tempfile.mkdtemp(prefix="board-seen-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "hooks_seen.json").write_text(json.dumps({ALPHA_ID: {"start": "2026-12-17T10:00:00Z"}, "x; rm -rf /": {"start": "2026-12-17T10:00:00Z"}}))
        self.assertEqual(list(board_doctor.read_seen(folder)), [ALPHA_ID])

    def test_the_resume_command_on_windows_is_quoted_for_cmd(self):
        real = board_platform.windows
        board_platform.windows = lambda: True
        try:
            self.assertEqual(agent_claude.resume_command(ALPHA_ID, "C:\\Users\\a b"), 'cd /d "C:\\Users\\a b" && claude --resume ' + ALPHA_ID)
        finally:
            board_platform.windows = real
        self.assertEqual(agent_claude.resume_command(ALPHA_ID, "/a b"), "cd '/a b' && claude --resume " + ALPHA_ID)


class WaiterFirstLineTest(RecordTestBase):
    """Step 3: the waiter says where it listens, once, before any wake."""

    def test_the_waiter_says_where_it_listens(self):
        self.start_server()
        first = self.popen(["wait", "--session", "alpha"], self.project, project=self.project)
        line = self.first_line(first)
        self.assertIsNone(first.poll())
        self.assertEqual(line, "Listening on Test (" + str(self.project.resolve()) + ") as alpha, first time on this board")
        self.end(first)
        self.assertTrue(wait_until(lambda: "alpha" not in self.call("GET", "/api/ping")[1]["sessions"], 15))
        second = self.popen(["wait", "--session", "alpha"], self.project, project=self.project)
        line = self.first_line(second)
        self.assertIsNone(second.poll())
        self.assertRegex(line, r"^Listening on Test \(.*\) as alpha, since \d\d-\d\d \d\d:\d\d UTC$")
        self.end(second)


def page_session_script(records, now, sessions=(), home="home"):
    """The page's session helpers under node with the record and the clock given."""
    page = PAGE.read_text()
    consts = [line for line in page.splitlines() if line.startswith(("const NOT_LISTENING_AFTER_MS", "const BUSY_AWAY_MS", "const pageOpenedAt", "const leftAt"))]
    names = ["cardSession", "areaEntries", "sessionsAtWork", "sessionNames", "sessionLabels", "sessionLabel", "sessionChip", "waits", "isBusy", "notListening", "notListeningTip",
             "sessionRecords", "nameHeard", "hooksSeen", "sessionRecord", "recordHover", "stopOf", "stopTime", "stopWords", "sessionMarks", "markSpans"]
    helpers = ["zoneName", "applyZone", "logTime", "showTime"]
    el_line = next(line for line in page.splitlines() if line.startswith("const el = "))
    return (test_board.PageCodeTest.FAKE_DOM + el_line + "\n" + "\n".join(page_function(name, page) for name in helpers) + "\n" + "\n".join(consts) + "\n"
            + "let listening = " + json.dumps({"sessions": list(sessions), "home": home, "records": records}) + ";\n"
            + "const state = { streams: [], items: [], meta: [] };\n"
            + "Date.now = () => " + str(int(now.timestamp() * 1000)) + ";\napplyZone(\"UTC\");\n"
            + "\n".join(page_function(name, page) for name in names) + "\n")


@unittest.skipUnless(NODE, "node is not installed")
class SessionPageTest(RecordTestBase):
    """Step 2 on the page: the hover line and the two marks."""

    def test_hover_and_marks(self):
        now = datetime(2026, 12, 16, 14, 5, tzinfo=timezone.utc)
        incident, earlier = "d159aa24-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"
        records = {
            incident: {"agent": "claude", "agentName": "Claude Code", "folder": "/Users/x/island-platform", "resume": "", "stop": "2026-12-16T14:01:00Z",
                       "names": {"genai-ingest": {"since": "2026-12-16T13:32:00Z", "heard": "2026-12-16T13:32:00Z", "listening": True},
                                 "river-board-mgmt": {"since": "2026-12-16T13:58:00Z", "heard": "2026-12-16T14:00:00Z",
                                                      "previous": earlier, "changedAt": "2026-12-16T13:58:00Z"}}},
            earlier: {"agent": "claude", "agentName": "Claude Code", "names": {"river-board-mgmt": {"since": "2026-12-16T12:00:00Z", "heard": "2026-12-16T13:55:00Z"},
                                                                                "old-change": {"since": "2026-12-16T10:00:00Z", "heard": "2026-12-16T13:30:00Z"}}},
            "bbbbbbbb-0000-4000-8000-000000000003": {"agent": "claude", "agentName": "Claude Code",
                                                     "names": {"old-change": {"since": "2026-12-16T13:00:00Z", "heard": "2026-12-16T13:40:00Z",
                                                                              "previous": earlier, "changedAt": "2026-12-16T13:00:00Z"},
                                                               "apart": {"since": "2026-12-16T13:00:00Z", "heard": "2026-12-16T13:20:00Z"}}},
            CODEX_ID: {"agent": "codex", "agentName": "Codex", "folder": "/Users/x/proj", "folderSession": "codexer", "repliesThroughHooks": True,
                       "start": "2026-12-16T13:50:00Z", "prompt": "2026-12-16T14:02:00Z"},
            THIRD_ID: {"agent": "claude", "agentName": "Claude Code", "folderSession": "nobody", "repliesThroughHooks": False,
                       "start": "2026-12-16T13:50:00Z"},
        }
        script = page_session_script(records, now, sessions=["genai-ingest"]) + """
const names = ["genai-ingest", "river-board-mgmt", "old-change", "apart", "codexer", "nobody"];
const chip = sessionChip("river-board-mgmt")[0];
console.log(JSON.stringify({
  hover: names.map(recordHover),
  marks: names.map(n => sessionMarks(n).map(m => m.text)),
  chip: [chip.className, textOf(chip), chip.title],
}));
"""
        result = self.run_page_code(script)
        self.assertEqual(result["hover"], ["d159aa24 · Claude Code · listening since 13:32 · started in island-platform",
                                           "d159aa24 · Claude Code · last heard 14:00 · started in island-platform",
                                           "bbbbbbbb · Claude Code · last heard 13:40",
                                           "bbbbbbbb · Claude Code · last heard 13:20",
                                           "019b2a6e · Codex · hooks seen 14:02 · started in proj", ""])
        self.assertEqual(result["marks"], [["two names"], ["two names"], [], [], [], []])
        self.assertEqual(result["chip"], ["chip owner", "river-board-mgmt two names",
                                          "d159aa24 · Claude Code · last heard 14:00 · started in island-platform"])

    def run_page_code(self, script):
        result = subprocess.run([NODE, "-e", test_board.NO_DRIVE + script], capture_output=True, text=True, timeout=30, env=dict(os.environ, LC_ALL="en_US.UTF-8"))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_the_12_16_incident_two_names_on_one_conversation(self):
        """D20: two waiters of one conversation under two names. The record names both, and the page marks both."""
        self.start_server()
        waiters = [self.popen(["wait", "--session", name], self.project, project=self.project) for name in ("genai-ingest", "river-board-mgmt")]
        self.assertTrue(wait_until(lambda: {"genai-ingest", "river-board-mgmt"} <= set(self.call("GET", "/api/ping")[1]["sessions"]), 15))
        self.assertEqual(sorted(self.records()[ALPHA_ID]["names"]), ["genai-ingest", "river-board-mgmt"])
        answer = self.call("GET", "/api/sessions")[1]
        script = page_session_script(answer["records"], datetime.now(timezone.utc), sessions=answer["listening"]) + """
console.log(JSON.stringify(["genai-ingest", "river-board-mgmt"].map(n => sessionMarks(n).map(m => m.text))));
"""
        self.assertEqual(self.run_page_code(script), [["two names"], ["two names"]])
        for waiter in waiters:
            self.assertIsNone(waiter.poll())
            self.end(waiter)


class MixedVersionTest(RecordTestBase):
    """Step 4: the 0.35.4 board.py against this server, and this board.py against a 0.35.4 server."""

    def old_skill(self, version):
        """A copy of the skill folder at OLD_COMMIT under a plugin.json of the version given."""
        root = self.folder("board-old-plugin-")
        folder = root / "skills" / "board"
        folder.mkdir(parents=True)
        listed = subprocess.run(["git", "-C", str(PLUGIN), "ls-tree", "--name-only", OLD_COMMIT, "skills/board/"], capture_output=True, text=True)
        if listed.returncode != 0 or not listed.stdout.strip():
            self.skipTest("git has no " + OLD_COMMIT + " here")
        for path in listed.stdout.split():
            (folder / Path(path).name).write_bytes(subprocess.run(["git", "-C", str(PLUGIN), "show", OLD_COMMIT + ":./" + path], capture_output=True, check=True).stdout)
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": version}))
        return folder

    def test_an_old_waiter_against_this_server(self):
        self.start_server()
        old = self.old_skill("0.35.4")
        waiter = subprocess.Popen([sys.executable, str(old / "board.py"), "--project", str(self.project), "wait", "--session", "alpha"],
                                  env=self.env(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: "alpha" in self.call("GET", "/api/ping")[1]["sessions"], 15))
        entry = self.records()[ALPHA_ID]["names"]["alpha"]
        self.assertNotIn("folder", entry)
        self.assertIsNone(waiter.poll())
        self.assertEqual(self.call("GET", "/api/sessions")[0], 200)
        self.end(waiter)

    def test_this_waiter_against_an_old_server(self):
        old = self.old_skill(PLUGIN_VERSION)
        self.start_server(server=old / "board_server.py")
        waiter = self.popen(["wait", "--session", "alpha"], self.project, project=self.project)
        self.assertEqual(self.first_line(waiter), "Listening on Test (" + str(self.project.resolve()) + ") as alpha, first time on this board")
        self.assertTrue(wait_until(lambda: "alpha" in self.call("GET", "/api/ping")[1]["sessions"], 15))
        self.assertEqual(self.records(), {})
        self.end(waiter)
        self.assertTrue(wait_until(lambda: "alpha" not in self.call("GET", "/api/ping")[1]["sessions"], 15))
        # The check and the board found through the record work from claude_ids.json alone.
        inner = self.project / "sub"
        pointer(inner, "Inner")
        self.addCleanup(self.stop_server_in, inner)
        refused = self.run_cli(["get", "meta", "board"], inner)
        self.assertEqual(refused.returncode, 5, refused.stderr)
        sibling = self.folder("board-sibling-")
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}})
        found = self.run_cli(["get", "meta", "board"], sibling)
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertEqual(json.loads(found.stdout)["data"], {"title": "Test"})


class BoardCheckTest(RecordTestBase):
    """Steps 5 and 6: a command on a board that is not its conversation's, and a folder with no pointer."""

    def test_recorded_boards_reads_the_record_and_claude_ids(self):
        boards = {}
        for title in ("One", "Two", "Three", "Gone"):
            folder = self.folder("board-" + title.lower() + "-")
            pointer(folder, title)
            (folder / ".claude" / "board").mkdir()
            boards[title] = folder
            registry = self.board_home / "boards"
            registry.mkdir(exist_ok=True)
            (registry / (title + ".json")).write_text(json.dumps({"project": str(folder), "title": title, "session": "home"}))
        # One: a hook sighting only (the conversation's first prompt there), which does not count. Two: an old
        # server's claude_ids.json, registered a second time under another spelling of its folder.
        (boards["One"] / ".claude" / "board" / "sessions.json").write_text(json.dumps({ALPHA_ID: {"agent": "claude", "folderSession": "home", "start": "2026-12-16T10:00:00Z"}}))
        (boards["Two"] / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        (boards["Three"] / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"gamma": OTHER_ID}))
        (boards["Gone"] / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"delta": ALPHA_ID}))
        (boards["Gone"] / ".claude" / "board.json").unlink()
        spelling = self.folder("board-spelling-") / "two"
        spelling.symlink_to(boards["Two"])
        (registry / "Two-again.json").write_text(json.dumps({"project": str(spelling), "title": "Two", "session": "home"}))
        found = board.recorded_boards(ALPHA_ID)
        self.assertEqual([(entry["project"], entry["title"], entry["names"]) for entry in found], [(boards["Two"], "Two", ["beta"])])
        self.assertEqual(board.recorded_boards(""), [])

    def test_the_w_case_ends_with_exit_5_and_writes_nothing(self):
        self.start_server()
        _, connection = self.waiter_stream("alpha", ALPHA_ID, folder=str(self.project))
        self.close(connection, "alpha")
        inner, writes = self.project / "sub", self.folder("board-writes-") / "writes.json"
        deeper = inner / "deeper"
        deeper.mkdir(parents=True)
        pointer(inner, "Inner")
        self.addCleanup(self.stop_server_in, inner)
        writes.write_text(json.dumps([{"op": "set", "collection": "streams", "doc_id": "c1", "data": {"title": "T"}}]))
        board_py = str(CLI)
        for args in (["wait", "--session", "alpha"], ["batch", str(writes)]):
            done = self.run_cli(args, deeper)
            self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
            self.assertEqual(done.stdout, "")
            self.assertIn("This conversation is alpha on Test (" + str(self.project.resolve()) + "), and Inner (" + str(inner.resolve())
                          + "), the board found from this folder, has no record of it.", done.stderr)
            verb = "listen" if args[0] == "wait" else "run it"
            self.assertIn("To " + verb + " on its own board: python3 " + board_py + " --project " + str(self.project.resolve()) + " " + " ".join(args), done.stderr)
            self.assertIn("To " + verb + " on this one: python3 " + board_py + " --project " + str(inner.resolve()) + " " + " ".join(args), done.stderr)
            self.assertFalse((inner / ".claude" / "board").exists())
        self.assertEqual(sorted(path.name for path in (self.board_home / "boards").glob("*.json")), [board_server_registry_name(self.project)])
        # With --project the command runs there. Without a conversation id there is nothing to check.
        done = self.run_cli(["batch", str(writes)], deeper, project=inner)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((inner / ".claude" / "board" / "data" / "streams" / "c1.json").exists())
        self.assertEqual(self.run_cli(["get", "streams", "c1"], deeper, conversation="").returncode, 0)

    def test_a_hook_sighting_alone_does_not_refuse(self):
        """Every conversation's hooks reach the board of the folder it started in: only a waiter's names count."""
        self.start_server()
        body = {"sid": ALPHA_ID, "event": "start", "agent": "claude", "folder": str(self.project), "session": "home"}
        self.assertEqual(self.call("POST", "/api/seen", body)[0], 200)
        other = self.folder("board-other-")
        pointer(other, "Other")
        self.addCleanup(self.stop_server_in, other)
        done = self.run_cli(["status"], other)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("This conversation", done.stderr)

    def test_a_board_out_of_the_registry_that_records_the_conversation_passes(self):
        self.start_server()
        _, connection = self.waiter_stream("alpha", ALPHA_ID)
        self.close(connection, "alpha")
        other = self.folder("board-unregistered-")
        pointer(other, "Unregistered")
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        self.addCleanup(self.stop_server_in, other)
        self.assertEqual([entry["project"] for entry in board.recorded_boards(ALPHA_ID)], [self.project.resolve()])
        done = self.run_cli(["status"], other)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("This conversation", done.stderr)

    def test_a_joined_pointer_passes_the_check_and_the_record_names_its_session(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "c1", "data": {"title": "Jays", "state": "idle", "owner": "jay"}},
                   {"op": "set", "collection": "streams", "doc_id": "c2", "data": {"title": "Homes", "state": "idle"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "c1", "status": "open", "title": "q1"}},
                   {"op": "set", "collection": "items", "doc_id": "i2", "data": {"stream": "c2", "status": "open", "title": "q2"}})
        joined = self.folder("board-joined-")
        (joined / ".claude").mkdir()
        (joined / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(self.project), "session": "jay"}))
        waiter = self.popen(["wait", "--session", "jay"], joined)
        self.assertTrue(wait_until(lambda: "jay" in self.call("GET", "/api/ping")[1]["sessions"], 15))
        self.end(waiter)
        self.assertEqual(sorted(self.records()[ALPHA_ID]["names"]), ["jay"])
        # D11: a folder with no pointer works on the board, as the one name the conversation holds there.
        sibling = self.folder("board-sibling-")
        done = self.run_cli(["status"], sibling)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr.strip(), "No board here or above: using Test (" + str(self.project.resolve()) + "), where this conversation is jay")
        self.assertIn("Jays", done.stdout)
        self.assertNotIn("Homes", done.stdout)
        # D15: the joined folder's board records the conversation, while another board does too.
        other = self.folder("board-other-")
        pointer(other, "Other")
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        (self.board_home / "boards" / "other.json").write_text(json.dumps({"project": str(other), "title": "Other", "session": "home"}))
        self.addCleanup(self.stop_server_in, other)
        self.assertEqual(len(board.recorded_boards(ALPHA_ID)), 2)
        done = self.run_cli(["status"], joined)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Jays", done.stdout)

    def test_the_command_for_a_joined_folder_keeps_its_pointer(self):
        """Exit 5 from a joined folder: "this one" names the joined folder, so the pointer's session still applies."""
        joined = self.folder("board-joined-")
        (joined / ".claude").mkdir()
        (joined / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(self.project), "session": "jay"}))
        other = self.folder("board-other-")
        pointer(other, "Other")
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        (self.board_home / "boards").mkdir(exist_ok=True)
        (self.board_home / "boards" / "other.json").write_text(json.dumps({"project": str(other), "title": "Other", "session": "home"}))
        done = self.run_cli(["status"], joined)
        self.assertEqual(done.returncode, 5, done.stderr)
        self.assertIn("To run it on this one: python3 " + str(CLI) + " --project " + str(joined) + " status", done.stderr)

    def test_a_waiter_whose_pointer_goes_ends_with_no_board(self):
        """The session record is read at the waiter's first pass only: a pointer gone later is no_board, as in 0.35.4."""
        self.start_server()
        self.addCleanup(self.stop_server_in, self.project)
        _, connection = self.waiter_stream("alpha", ALPHA_ID, folder=str(self.project))
        self.close(connection, "alpha")
        other = self.folder("board-other-")
        pointer(other, "Other")
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        (self.board_home / "boards" / "other.json").write_text(json.dumps({"project": str(other), "title": "Other", "session": "home"}))
        self.addCleanup(self.stop_server_in, other)
        waiter = self.popen(["wait", "--session", "alpha"], self.project)
        self.assertRegex(self.first_line(waiter) or "", r"^Listening on Test ")
        (self.project / ".claude" / "board.json").unlink()
        self.stop_server_in(self.project)
        self.assertTrue(wait_until(lambda: waiter.poll() is not None, 30))
        output = self.end(waiter)
        self.assertEqual((waiter.returncode, output[1].strip()), (1, board.no_board()), output)
        self.assertFalse((other / ".claude" / "board" / "server.json").exists())

    def test_a_plain_wait_below_a_board_its_waiter_listened_on_passes(self):
        self.start_server()
        _, connection = self.waiter_stream("alpha", ALPHA_ID, folder=str(self.project))
        self.close(connection, "alpha")
        inner = self.project / "sub"
        deeper = inner / "deeper"
        deeper.mkdir(parents=True)
        pointer(inner, "Inner")
        self.addCleanup(self.stop_server_in, inner)
        named = self.popen(["wait", "--session", "alpha"], deeper, project=inner)
        self.assertEqual(self.first_line(named), "Listening on Inner (" + str(inner.resolve()) + ") as alpha, first time on this board")
        self.end(named)
        plain = self.popen(["wait", "--session", "alpha"], deeper)
        self.assertRegex(self.first_line(plain) or "", r"^Listening on Inner \(" + re.escape(str(inner.resolve())) + r"\) as alpha, since ")
        self.assertIsNone(plain.poll())
        self.end(plain)

    def test_a_waiter_found_through_the_record_keeps_its_board(self):
        """D11 runs at the waiter's first pass only: a reconnect does not pick a board again."""
        self.start_server()
        self.addCleanup(self.stop_server_in, self.project)
        _, connection = self.waiter_stream("alpha", ALPHA_ID, folder=str(self.project))
        self.close(connection, "alpha")
        sibling = self.folder("board-sibling-")
        waiter = self.popen(["wait", "--session", "alpha"], sibling)
        self.assertRegex(self.first_line(waiter) or "", r"^Listening on Test ")
        # A second board now records the conversation, so D11 at a later pass would stop with exit 1.
        other = self.folder("board-other-")
        pointer(other, "Other")
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        (self.board_home / "boards" / "other.json").write_text(json.dumps({"project": str(other), "title": "Other", "session": "home"}))
        old_pid = self.info["pid"]
        self.stop_server_in(self.project)

        def listening_again():
            if waiter.poll() is not None:
                return True
            try:
                info = json.loads((self.project / ".claude" / "board" / "server.json").read_text())
                if info["pid"] == old_pid:
                    return False
                self.info = info
                return "alpha" in self.call("GET", "/api/ping")[1]["sessions"]
            except (OSError, ValueError, KeyError):
                return False
        self.assertTrue(wait_until(listening_again, 40))
        exited = waiter.poll()
        output = self.end(waiter)
        self.assertIsNone(exited, output)

    def test_no_pointer_uses_the_one_recorded_board(self):
        """The 12-17 case: the conversation listened from the board's folder, then its shell moved to a sibling."""
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}})
        _, connection = self.waiter_stream("alpha", ALPHA_ID, folder=str(self.project))
        self.close(connection, "alpha")
        sibling = self.folder("board-sibling-")
        line = "No board here or above: using Test (" + str(self.project.resolve()) + "), where this conversation is alpha"
        done = self.run_cli(["get", "meta", "board"], sibling)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["data"], {"title": "Test"})
        self.assertEqual(done.stderr.strip(), line)
        waiter = self.popen(["wait", "--session", "alpha"], sibling)
        self.assertTrue(wait_until(lambda: "alpha" in self.call("GET", "/api/ping")[1]["sessions"], 15))
        self.assertFalse((sibling / ".claude").exists())
        self.assertEqual(self.end(waiter)[1].strip(), line)

    def test_several_recorded_boards_or_none(self):
        self.start_server()
        _, connection = self.waiter_stream("alpha", ALPHA_ID)
        self.close(connection, "alpha")
        other = self.folder("board-other-")
        pointer(other, "Other")
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        (self.board_home / "boards" / "other.json").write_text(json.dumps({"project": str(other), "title": "Other", "session": "home"}))
        self.addCleanup(self.stop_server_in, other)
        sibling = self.folder("board-sibling-")
        done = self.run_cli(["get", "meta", "board"], sibling)
        self.assertEqual(done.returncode, 1)
        self.assertIn("No board here or in a parent folder, and this conversation is on several boards. Run the command with --project:", done.stderr)
        self.assertIn("alpha on Test: python3 " + str(CLI) + " --project " + str(self.project.resolve()) + " get meta board", done.stderr)
        self.assertIn("beta on Other: python3 " + str(CLI) + " --project " + str(other) + " get meta board", done.stderr)
        nobody = self.run_cli(["get", "meta", "board"], sibling, conversation=OTHER_ID)
        self.assertEqual((nobody.returncode, nobody.stderr.strip()), (1, board.no_board()))

    def test_doctor_names_the_conversations_board(self):
        self.start_server()
        _, connection = self.waiter_stream("alpha", ALPHA_ID)
        self.close(connection, "alpha")
        other = self.folder("board-other-")
        pointer(other, "Other")
        done = self.run_cli(["doctor"], other, timeout=60)
        self.assertIn("This conversation is alpha on Test (" + str(self.project.resolve()) + "), not on the board found from this folder.", done.stdout)
        # A board out of the registry that records the conversation in its own files gets no such line.
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        done = self.run_cli(["doctor"], other, timeout=60)
        self.assertNotIn("This conversation is", done.stdout)


def board_server_registry_name(project):
    import board_server
    return board_server.registry_file(project.resolve()).name


class SessionsAndMoveTest(RecordTestBase):
    """Step 8: board.py sessions, and Move to session."""

    def test_sessions_lists_each_name_home_first(self):
        self.start_server()
        _, alpha = self.waiter_stream("alpha", OTHER_ID, folder="/work/alpha")
        _, home = self.waiter_stream("home", ALPHA_ID, folder=str(self.project))
        self.close(alpha, "alpha")
        done = self.cli("sessions")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "home (the home session: it reads the phone page) · " + ALPHA_ID + " · Claude Code · listening · folder "
                         + str(self.project) + " · resume: " + agent_claude.resume_command(ALPHA_ID, str(self.project)))
        self.assertRegex(lines[1], r"^alpha · " + OTHER_ID + r" · Claude Code · last heard \d\d-\d\d \d\d:\d\d UTC · folder /work/alpha · resume: ")
        self.close(home, "home")

    def test_sessions_names_the_connected_waiter_before_a_newer_hook_sighting(self):
        self.start_server()
        _, home = self.waiter_stream("home", ALPHA_ID, folder=str(self.project))
        body = {"sid": OTHER_ID, "event": "prompt", "agent": "claude", "folder": str(self.project), "session": "home"}
        self.assertEqual(self.call("POST", "/api/seen", body)[0], 200)
        done = self.cli("sessions")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("home (the home session: it reads the phone page) · " + ALPHA_ID + " · Claude Code · listening · "),
                        done.stdout)
        self.assertNotIn(OTHER_ID, done.stdout)
        self.close(home, "home")

    def test_a_conversation_named_only_by_claude_ids_keeps_its_name(self):
        """Right after the upgrade: claude_ids.json names two conversations, whose hooks both came from the home folder."""
        (self.project / ".claude" / "board").mkdir(parents=True, exist_ok=True)
        (self.project / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"home": ALPHA_ID, "alpha": OTHER_ID}))
        self.start_server()
        for sid in (ALPHA_ID, OTHER_ID):
            body = {"sid": sid, "event": "prompt", "agent": "claude", "folder": str(self.project), "session": "home"}
            self.assertEqual(self.call("POST", "/api/seen", body)[0], 200)
        done = self.cli("sessions")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual([line.split(" · ")[:2] for line in lines],
                         [["home (the home session: it reads the phone page)", ALPHA_ID], ["alpha", OTHER_ID]])
        self.assertIs(self.call("GET", "/api/sessions")[1]["records"][ALPHA_ID]["repliesThroughHooks"], False)

    def test_move_to_session_refuses_an_incoming_or_archived_card(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "c1", "data": {"title": "T", "state": "incoming"}},
                   {"op": "set", "collection": "streams", "doc_id": "c2", "data": {"title": "T", "state": "idle", "archived": True}})
        for card in ("c1", "c2"):
            self.assertEqual(self.call("POST", "/api/move-session", {"card": card, "session": "beta"})[0], 400)
        self.assertEqual(self.call("GET", "/api/docs/items")[1]["docs"], [])
        self.assertNotIn("owner", self.call("GET", "/api/docs/streams/c2")[1]["data"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_move_to_area_offers_the_recorded_sessions_too_home_first(self):
        page = PAGE.read_text()
        records = {ALPHA_ID: {"agent": "claude", "names": {"zed": {"since": "2026-12-16T13:00:00Z"}}},
                   OTHER_ID: {"agent": "claude", "folderSession": "home"}}
        script = page_session_script(records, datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc), sessions=["beta"]) + """
FakeNode.prototype.setAttribute = function (key, value) { this[key] = value; };
const movingArea = { c1: { to: "s:zed", subs: false } };
const HOME_TAB = "s:";
function render() {}
function fail() {}
function clearSendFailure() {}
function becomesPrivate() { return false; }  // no team here
""" + "\n".join(page_function(name, page) for name in ("sessionChoiceLabel", "areaEntries", "cardArea", "areaOf", "ownKey", "tabOf", "places", "openSubs", "moveChoices", "moveAreaForm")) + """
state.streams = [{ id: "c1", owner: "beta" }, { id: "c2", owner: "gamma" }];
const form = moveAreaForm(state.streams[0]);
const pick = form.children[0].children[1];
console.log(JSON.stringify({
  choices: moveChoices(state.streams[0]).map(p => p.key),
  options: pick.children.map(o => o.tag === "optgroup" ? [o.label, o.children.map(c => [c.value, textOf(c), !!c.selected])] : [o.value, textOf(o)]),
  move: form.children[0].children[2].disabled,
}));
"""
        result = SessionPageTest.run_page_code(self, script)
        self.assertEqual(result["choices"], ["s:", "s:gamma", "s:zed"])
        self.assertEqual(result["options"], [["", "Choose a board"], ["Session home (home session)", [["s:", "home (its own board)", False]]],
                                             ["Session gamma", [["s:gamma", "gamma (its own board)", False]]], ["Session zed", [["s:zed", "zed (its own board)", True]]]])
        self.assertFalse(result["move"])

    def test_move_to_session_writes_the_owner_and_a_moved_item(self):
        """The route of 0.38.0 to 0.40.0's pages, which an open page still uses until it is loaded again."""
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "c1", "data": {"title": "T", "state": "idle"}})
        self.assertEqual(self.call("POST", "/api/move-session", {"card": "c1", "session": "beta"}), (200, {"moved": "c1"}))
        self.assertEqual(self.call("GET", "/api/docs/streams/c1")[1]["data"]["owner"], "beta")
        [item] = self.call("GET", "/api/docs/items")[1]["docs"]
        data = item["data"]
        self.assertEqual({key: data[key] for key in ("stream", "kind", "askedBy", "status", "title")},
                         {"stream": "c1", "kind": "moved", "askedBy": "you", "status": "answered", "title": "Moved to beta from home"})
        self.assertRegex(data["repliedAt"], r"^\d{4}-")
        self.assertEqual(self.call("POST", "/api/move-session", {"card": "nope", "session": "beta"})[0], 404)

    def test_the_new_owner_wakes_for_a_moved_card(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "c1", "data": {"title": "T", "state": "idle"}})
        waiter = self.popen(["wait", "--session", "beta"], self.project, project=self.project)
        self.assertTrue(wait_until(lambda: "beta" in self.call("GET", "/api/ping")[1]["sessions"], 15))
        self.assertEqual(self.call("POST", "/api/move-session", {"card": "c1", "session": "beta"})[0], 200)
        out, err = waiter.communicate(timeout=20)
        self.assertEqual(waiter.returncode, 0, err)
        self.assertIn("Moved to beta from home", out)


if __name__ == "__main__":
    unittest.main()
