"""Tests for wave 2 of the session-aware board (0.41.0): a restarted server runs the newer of this code and the installed
copy (2d), the hooks find the board through the session record outside the board's folder (2a), the Stop hook tells a
conversation whose waiter ended to start it again (2b), the start hook gives a resumed or compacted conversation its
board line (2c), and the "no hooks" mark (2g). Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests

Every conversation id here is made up. No test reads the real registry of boards: BoardTest sets RIVER_BOARD_HOME.
"""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_board
from test_board import REAL_HOME, SERVER, BoardTest, CLI, NODE, PLUGIN_VERSION, SKILL, wait_until
from test_sessions import ALPHA_ID, CODEX_ID, OTHER_ID, RecordTestBase, page_session_script, pointer
from test_turns import iso as turn_iso, lines_of, transcript

sys.path.insert(0, str(SKILL))
import agent_bob  # noqa: E402
import agent_claude  # noqa: E402
import agent_codex  # noqa: E402
import board  # noqa: E402
import board_doctor  # noqa: E402
import board_hooks  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "claude"
HOOKS = SKILL / "board_hooks.py"


def fixture(name, sid, folder):
    """A saved hook input with this conversation id and folder in place of the placeholders."""
    hook = json.loads((FIXTURES / name).read_text())
    return dict(hook, session_id=sid, cwd=str(folder))


class InstalledServerTest(BoardTest):
    """2d: whoever starts the server starts the newer of its own board_server.py and the installed one."""

    fake_home = test_board.ServerTest.fake_home

    def install(self, version):
        """A copy of the skill labelled `version`, installed for every folder in a fake home."""
        root = self.skill_copy(version).parents[2]
        self.fake_home({"river-board@cc-plugins": [{"scope": "user", "version": version, "installPath": str(root)}]})

    def ended_server_comes_back(self):
        """Starts this code's server and ends it; then a command starts one again. The version it answers with."""
        process = self.start_server()
        process.terminate()
        process.wait(timeout=10)
        result = self.cli("list", "meta")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.adopt_server()
        return self.call("GET", "/api/ping")[1]["version"]

    def test_an_ended_server_comes_back_on_the_newer_installed_copy(self):
        self.install("99.0.0")
        self.assertEqual(self.ended_server_comes_back(), "99.0.0")
        # The next command of this code leaves the newer server running.
        pid = self.info["pid"]
        self.assertEqual(self.cli("list", "meta").returncode, 0)
        self.assertEqual(json.loads((self.project / ".claude/board/server.json").read_text())["pid"], pid)

    def test_an_install_older_than_this_code_leaves_this_codes_server(self):
        self.install("0.1.0")
        self.assertEqual(self.ended_server_comes_back(), PLUGIN_VERSION)

    def test_no_install_starts_this_codes_server(self):
        self.fake_home()
        self.assertEqual(self.ended_server_comes_back(), PLUGIN_VERSION)

    def test_the_tests_home_holds_no_installs(self):
        # Finding 3: every process a test starts reads an empty home, not the person's installed river-board.
        home = Path(os.environ["HOME"])
        self.assertNotEqual(home.resolve(), Path(REAL_HOME).resolve())
        self.assertEqual(list(home.iterdir()), [])

    def test_the_installed_copys_own_plugin_json_decides(self):
        # Finding 6: an install entry that says 99.0.0 over a copy whose plugin.json says 0.1.0, or has none, is not
        # started.
        self.install("99.0.0")
        copy = Path(json.loads((Path(os.environ["HOME"]) / ".claude/plugins/installed_plugins.json").read_text())
                    ["plugins"]["river-board@cc-plugins"][0]["installPath"])
        (copy / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.1.0"}))
        self.assertEqual(board.server_script(self.project), board.HERE / "board_server.py")
        (copy / ".claude-plugin" / "plugin.json").unlink()
        self.assertEqual(board.server_script(self.project), board.HERE / "board_server.py")
        (copy / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "99.0.0"}))
        self.assertEqual(board.server_script(self.project), copy / "skills" / "board" / "board_server.py")

    def test_an_older_running_server_is_replaced_by_the_newer_installed_copy(self):
        self.install("99.0.0")
        self.start_server(server=self.skill_copy("0.1.0"))
        result = self.cli("list", "meta")
        self.adopt_server()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Restarted the board server: version 0.1.0 to 99.0.0.", result.stderr)


class HookTestBase(RecordTestBase):
    def stop_input(self, sid, folder, start=None):
        """A Stop hook input of conversation `sid` in `folder`, whose transcript's last turn started at `start`."""
        start = start or datetime.now(timezone.utc) - timedelta(minutes=2)
        path = folder / ("transcript-" + sid[:8] + ".jsonl")
        path.write_text("\n".join(lines_of(transcript(turn_iso(start)))) + "\n")
        return {"session_id": sid, "transcript_path": str(path), "cwd": str(folder), "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": "Part two."}

    def run_hook(self, event, hook, folder):
        environment = dict(os.environ, CLAUDE_PROJECT_DIR=str(folder), RIVER_BOARD_AGENT="claude")
        return subprocess.run([sys.executable, str(HOOKS), event], input=json.dumps(hook), capture_output=True, text=True,
                              timeout=30, cwd=folder, env=environment)

    def in_process(self, event, hook, folder, agent_name="claude"):
        """What the hook's event returns, run in this process (a failure shows, where the hook's own run hides it)."""
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(folder), "RIVER_BOARD_AGENT": agent_name}):
            return {"stop": board_hooks.stop, "start": board_hooks.start}[event](hook)

    def talk_line(self, doc_id, sid, at):
        return {"op": "set", "collection": "talk", "doc_id": doc_id,
                "data": {"stream": "a", "who": "claude", "kind": "update", "text": "line", "at": iso_z(at), "sid": sid, "sidAt": turn_iso(at)}}

    def turn_ids(self, folder):
        turns = folder / ".claude" / "board" / "data" / "turns"
        return sorted(path.stem for path in turns.glob("*.json")) if turns.is_dir() else []

    def listened(self, name, sid, folder=None):
        """A waiter of conversation `sid` connects under `name` and leaves: the record notes it."""
        _, connection = self.waiter_stream(name, sid, folder=folder)
        self.close(connection, name)

    def registered_board(self, title, prefix):
        """Another board's folder, registered, whose claude_ids.json records ALPHA_ID as beta."""
        other = self.folder(prefix)
        pointer(other, title)
        (other / ".claude" / "board").mkdir()
        (other / ".claude" / "board" / "claude_ids.json").write_text(json.dumps({"beta": ALPHA_ID}))
        (self.board_home / "boards" / (title + ".json")).write_text(json.dumps({"project": str(other), "title": title, "session": "home"}))
        return other


def iso_z(moment):
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


class RecordedBoardHookTest(HookTestBase):
    """2a: with no board in its folder, a hook reports to the one board on which the conversation's waiter listened."""

    def test_a_turn_from_a_sibling_folder_is_kept_on_the_recorded_board(self):
        self.start_server()
        self.listened("alpha", ALPHA_ID)
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.talk_line("in1", ALPHA_ID, start + timedelta(seconds=10)))
        sibling = self.folder("board-sibling-")
        done = self.run_hook("stop", self.stop_input(ALPHA_ID, sibling, start), sibling)
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.turn_ids(self.project), ["turn-" + start.strftime("%Y%m%d%H%M%S") + "-11111111"])
        record = self.records()[ALPHA_ID]
        # The record learns the hook's folder, and no folder session: the sibling folder has none.
        self.assertEqual((record["folder"], record.get("folderSession")), (str(sibling), None))
        self.assertFalse((sibling / ".claude").exists())

    def test_a_conversation_recorded_nowhere_posts_nothing(self):
        self.start_server()
        self.listened("alpha", ALPHA_ID)
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.talk_line("in1", OTHER_ID, start + timedelta(seconds=10)))
        sibling = self.folder("board-sibling-")
        self.run_hook("stop", self.stop_input(OTHER_ID, sibling, start), sibling)
        self.assertEqual(self.turn_ids(self.project), [])
        self.assertNotIn(OTHER_ID, self.records())

    def server_in(self, folder):
        """Starts a board server for another folder, stopped at the end of the test. Its server.json."""
        process = subprocess.Popen([sys.executable, str(SERVER), "--project", str(folder)])
        self.processes.append(process)
        server_file = folder / ".claude" / "board" / "server.json"
        self.assertTrue(wait_until(lambda: server_file.exists() and json.loads(server_file.read_text()).get("pid") == process.pid, 5))
        return json.loads(server_file.read_text())

    def not_marked(self, project, name):
        """Whether doctor's row for `name` on that board, an hour on with its waiter connected, is free of "no hooks"."""
        rows = board_doctor.session_report(agent_claude, {}, [name], {}, self.records(project), "home", {name: ALPHA_ID},
                                           now=datetime.now(timezone.utc) + timedelta(hours=1))
        return [row["noHooks"] for row in rows if row["name"] == name] == [False]

    def test_a_conversation_recorded_on_two_boards_sends_each_a_sighting_only(self):
        # Round 2, finding 1: from a folder with no board, each board that records the conversation gets a sighting
        # (no session, no turn).
        self.start_server()
        self.listened("alpha", ALPHA_ID)
        other = self.registered_board("Other", "board-other-")
        self.server_in(other)
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        self.write(self.talk_line("in1", ALPHA_ID, start + timedelta(seconds=10)))
        sibling = self.folder("board-sibling-")
        done = self.run_hook("stop", self.stop_input(ALPHA_ID, sibling, start), sibling)
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        for project in (self.project, other):
            record = self.records(project)[ALPHA_ID]
            self.assertEqual((bool(record.get("stop")), record.get("folderSession"), self.turn_ids(project)), (True, None, []), str(project))
        self.assertTrue(self.not_marked(self.project, "alpha"))

    def test_a_folder_with_its_own_board_keeps_its_turns_and_the_recorded_board_gets_a_sighting(self):
        # Q4 A keeps the turn on the folder's board; round 2, finding 1: the board that records the conversation's
        # waiter gets a sighting only, so it does not mark the conversation "no hooks".
        self.start_server()
        self.listened("alpha", ALPHA_ID)
        own = self.folder("board-own-")
        pointer(own, "Own")
        own_server = self.server_in(own)
        start = datetime.now(timezone.utc) - timedelta(minutes=2)
        board.request(own_server, "POST", "/api/write", {"writes": [self.talk_line("in1", ALPHA_ID, start + timedelta(seconds=10))]})
        done = self.run_hook("stop", self.stop_input(ALPHA_ID, own, start), own)
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(len(self.turn_ids(own)), 1)
        self.assertEqual(self.records(own)[ALPHA_ID]["folderSession"], "home")
        record = self.records()[ALPHA_ID]
        self.assertEqual((bool(record.get("stop")), record.get("folderSession"), self.turn_ids(self.project)), (True, None, []))
        self.assertTrue(self.not_marked(self.project, "alpha"))

    def test_a_dead_recorded_board_does_not_hold_the_hook(self):
        # The board that records the conversation has a server.json but no server: the hook ends at once.
        process = self.start_server()
        self.listened("alpha", ALPHA_ID)
        process.terminate()
        process.wait(timeout=10)
        own = self.folder("board-own-")
        pointer(own, "Own")
        started = datetime.now(timezone.utc)
        done = self.run_hook("stop", self.stop_input(ALPHA_ID, own), own)
        self.assertEqual(done.returncode, 0)
        self.assertLess((datetime.now(timezone.utc) - started).total_seconds(), 3)

    def test_a_hung_recorded_board_holds_the_hook_at_most_its_sighting_time(self):
        # The recorded board's server accepts the connection and never answers: the hook waits SIGHTING_SECONDS, not
        # HOOK_SECONDS, before it ends.
        process = self.start_server()
        self.listened("alpha", ALPHA_ID)
        process.terminate()
        process.wait(timeout=10)
        hung = socket.socket()
        hung.bind(("127.0.0.1", 0))
        hung.listen(5)
        self.addCleanup(hung.close)
        server_file = self.project / ".claude" / "board" / "server.json"
        server = json.loads(server_file.read_text())
        server["port"] = hung.getsockname()[1]
        server_file.write_text(json.dumps(server))
        own = self.folder("board-own-")
        pointer(own, "Own")
        started = datetime.now(timezone.utc)
        done = self.run_hook("stop", self.stop_input(ALPHA_ID, own), own)
        self.assertEqual(done.returncode, 0)
        self.assertLess((datetime.now(timezone.utc) - started).total_seconds(), board_hooks.SIGHTING_SECONDS + 2)


class WaiterCheckTest(HookTestBase):
    """2b: at a turn end, a conversation recorded as a waiter with no `board.py wait` among its background tasks is told
    once to start it."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}})

    def hook(self, commands=("sleep 120",), active=False, sid=ALPHA_ID, folder=None):
        """The saved Stop input with the background shell tasks given (None: no task list)."""
        hook = fixture("stop_hook_background.json", sid, folder or self.project)
        hook["stop_hook_active"] = active
        hook["transcript_path"] = str(self.project / "missing-transcript.jsonl")
        if commands is None:
            del hook["background_tasks"]
        else:
            hook["background_tasks"] = [dict(hook["background_tasks"][0], id="t" + str(n), command=command) for n, command in enumerate(commands)]
        return hook

    def block_reason(self, output):
        self.assertNotEqual(output, "", "the Stop hook did not block")
        answer = json.loads(output)
        self.assertEqual(answer["decision"], "block")
        return answer["reason"]

    def test_the_saved_fixture_has_the_shape_t2b_showed(self):
        hook = json.loads((FIXTURES / "stop_hook_background.json").read_text())
        self.assertIs(hook["stop_hook_active"], True)
        self.assertEqual(agent_claude.background_commands(hook), ["sleep 120"])
        self.assertIsNone(agent_claude.background_commands(json.loads((FIXTURES / "stop_hook.json").read_text())))

    def test_the_home_session_without_its_waiter_is_told_to_start_it(self):
        self.listened("home", ALPHA_ID)
        reason = self.block_reason(self.in_process("stop", self.hook(), self.project))
        self.assertEqual(reason, "river-board: your waiter for session home on Test is not running, so replies on its cards "
                                 "wait unread. Start it in the background: python3 " + str(CLI) + " --project " + str(self.project)
                                 + " wait --session home")

    def test_a_running_waiter_task_is_enough(self):
        self.listened("home", ALPHA_ID)
        plain = "python3 " + str(CLI) + " wait --session home"
        wrapped = "cd " + str(self.project) + " && python3 '" + str(CLI) + "' --project . wait --session home"
        quoted = "python3 \"" + str(CLI) + "\" --project \"/a folder/x\" wait --session home"
        for command in (plain, wrapped, quoted):
            self.assertEqual(self.in_process("stop", self.hook(("sleep 120", command)), self.project), "", command)
        self.assertNotEqual(self.in_process("stop", self.hook(("python3 board.py waiting",)), self.project), "")

    def test_only_a_running_waiter_task_counts(self):
        # Finding 5: a waiter task that completed does not count; one with no status does.
        self.listened("home", ALPHA_ID)
        command = "python3 " + str(CLI) + " wait --session home"
        hook = self.hook((command,))
        hook["background_tasks"][0]["status"] = "completed"
        self.assertNotEqual(self.in_process("stop", hook, self.project), "")
        del hook["background_tasks"][0]["status"]
        self.assertEqual(self.in_process("stop", hook, self.project), "")

    def test_a_waiter_command_over_two_lines_counts(self):
        # Finding 9: `board.py \` and `wait` on the next line.
        self.listened("home", ALPHA_ID)
        self.assertEqual(self.in_process("stop", self.hook(("python3 " + str(CLI) + " \\\n  wait --session home",)), self.project), "")

    def test_a_session_that_runs_an_area_is_told(self):
        # Finding 2: no open card, but the session runs an area.
        self.listened("alpha", ALPHA_ID)
        self.assertEqual(self.in_process("stop", self.hook(), self.project), "")
        self.assertEqual(self.write({"op": "set", "collection": "meta", "doc_id": "areas",
                                     "data": {"areas": [{"id": "ops", "name": "Ops", "session": "alpha"}]}})[0], 200)
        self.assertIn("wait --session alpha", self.block_reason(self.in_process("stop", self.hook(), self.project)))

    def test_nothing_when_the_turn_was_already_continued(self):
        self.listened("home", ALPHA_ID)
        self.assertEqual(self.in_process("stop", self.hook(active=True), self.project), "")

    def test_nothing_without_the_task_list(self):
        self.listened("home", ALPHA_ID)
        self.assertEqual(self.in_process("stop", self.hook(commands=None), self.project), "")

    def test_nothing_for_a_conversation_not_recorded_as_a_waiter(self):
        self.assertEqual(self.in_process("stop", self.hook(), self.project), "")

    def test_nothing_when_another_conversation_took_the_name(self):
        self.listened("home", ALPHA_ID)
        self.listened("home", OTHER_ID)
        self.assertEqual(self.in_process("stop", self.hook(), self.project), "")
        # The name taken back: the first conversation holds it again.
        self.listened("home", ALPHA_ID)
        self.assertNotEqual(self.in_process("stop", self.hook(), self.project), "")

    def test_nothing_while_the_name_listens(self):
        # A waiter of this conversation listens that its task list does not show (started some other way).
        _, connection = self.waiter_stream("home", ALPHA_ID)
        self.assertEqual(self.in_process("stop", self.hook(), self.project), "")
        self.close(connection, "home")

    def test_a_named_session_needs_an_open_card(self):
        # Q3 A: a session that is not the home session is told only while it owns a card neither done nor archived.
        self.listened("alpha", ALPHA_ID)
        self.write({"op": "set", "collection": "streams", "doc_id": "done", "data": {"no": 1, "title": "Done", "owner": "alpha", "state": "done"}},
                   {"op": "set", "collection": "streams", "doc_id": "gone", "data": {"no": 2, "title": "Gone", "owner": "alpha", "state": "running", "archived": True}},
                   {"op": "set", "collection": "streams", "doc_id": "theirs", "data": {"no": 3, "title": "Theirs", "owner": "beta", "state": "running"}})
        self.assertEqual(self.in_process("stop", self.hook(), self.project), "")
        self.assertEqual(self.write({"op": "set", "collection": "streams", "doc_id": "mine", "data": {"no": 4, "title": "Mine", "owner": "alpha", "state": "running"}})[0], 200)
        self.assertIn("wait --session alpha", self.block_reason(self.in_process("stop", self.hook(), self.project)))

    def test_through_the_record_the_command_names_the_board(self):
        self.listened("home", ALPHA_ID)
        sibling = self.folder("board-sibling-")
        reason = self.block_reason(self.in_process("stop", self.hook(folder=sibling), sibling))
        self.assertTrue(reason.endswith("python3 " + str(CLI) + " --project " + str(self.project.resolve()) + " wait --session home"), reason)

    def test_codex_and_bob_are_never_told(self):
        for adapter in (agent_codex, agent_bob):
            self.assertIsNone(adapter.background_commands(self.hook()))
            self.assertEqual(adapter.stop_block("reason"), "")
        self.assertEqual(json.loads(agent_claude.stop_block("reason")), {"decision": "block", "reason": "reason"})

    def test_the_hook_prints_the_block_line(self):
        self.listened("home", ALPHA_ID)
        done = self.run_hook("stop", self.hook(), self.project)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(json.loads(done.stdout)["decision"], "block")
        done = self.run_hook("stop", self.hook(active=True), self.project)
        self.assertEqual((done.returncode, done.stdout), (0, ""))


class BoardLineTest(HookTestBase):
    """2c: at a resume or a compaction, the start hook gives a conversation recorded as a waiter its board line."""

    def start_input(self, source, sid=ALPHA_ID, folder=None):
        return dict(fixture("session_start.json", sid, folder or self.project), source=source)

    def expected(self, name, project=None):
        project = project or self.project
        command = "python3 " + str(CLI) + " --project " + str(project) + " wait --session " + name
        return ("river-board: this conversation works on the board Test (" + str(project) + ") as session " + name
                + ". If no board.py wait runs among your background tasks, start its waiter in the background: " + command
                + ". Its exit 1 \"No board here\" and exit 5 are not retried: see the board skill's Wake-up.")

    def alpha_on_the_board(self):
        """A waiter of ALPHA_ID listened as alpha, which owns an open card."""
        self.listened("alpha", ALPHA_ID)
        self.write({"op": "set", "collection": "streams", "doc_id": "mine", "data": {"no": 1, "title": "Mine", "owner": "alpha", "state": "running"}})

    def test_a_session_with_nothing_open_gets_no_line(self):
        # Finding 8: a session with no open card and no area (a closed tab archived its cards) gets no line; the home
        # session and a session that runs an area get it, read from disk with the server down.
        process = self.start_server()
        self.listened("alpha", ALPHA_ID)
        self.listened("home", OTHER_ID)
        self.write({"op": "set", "collection": "streams", "doc_id": "gone", "data": {"no": 1, "title": "Gone", "owner": "alpha", "state": "running", "archived": True}})
        self.assertEqual(self.in_process("start", self.start_input("resume"), self.project), "")
        self.assertEqual(self.in_process("start", self.start_input("resume", sid=OTHER_ID), self.project), self.expected("home"))
        self.write({"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [{"id": "ops", "name": "Ops", "session": "alpha"}]}})
        process.terminate()
        process.wait(timeout=10)
        self.assertEqual(self.in_process("start", self.start_input("resume"), self.project), self.expected("alpha"))

    def test_resume_and_compact_give_the_line_and_a_fresh_start_nothing(self):
        self.start_server()
        self.alpha_on_the_board()
        for source in ("resume", "compact"):
            self.assertEqual(self.in_process("start", self.start_input(source), self.project), self.expected("alpha"), source)
        for source in ("startup", "clear", "fork"):
            self.assertEqual(self.in_process("start", self.start_input(source), self.project), "", source)

    def test_a_conversation_not_recorded_gets_nothing(self):
        self.start_server()
        self.listened("alpha", ALPHA_ID)
        self.assertEqual(self.in_process("start", self.start_input("resume", sid=OTHER_ID), self.project), "")

    def test_through_the_record_and_with_the_server_down(self):
        process = self.start_server()
        self.alpha_on_the_board()
        process.terminate()
        process.wait(timeout=10)
        sibling = self.folder("board-sibling-")
        self.assertEqual(self.in_process("start", self.start_input("resume", folder=sibling), sibling),
                         self.expected("alpha", project=self.project.resolve()))

    def test_codex_gets_no_board_line(self):
        self.start_server()
        self.listened("alpha", ALPHA_ID)
        self.assertEqual(agent_codex.resume_context(self.start_input("resume"), "text"), "")
        self.assertEqual(agent_bob.resume_context(self.start_input("resume"), "text"), "")

    def test_the_hook_prints_the_line(self):
        self.start_server()
        self.alpha_on_the_board()
        done = self.run_hook("start", self.start_input("resume"), self.project)
        self.assertEqual((done.returncode, done.stdout), (0, self.expected("alpha") + "\n"))
        done = self.run_hook("start", self.start_input("startup"), self.project)
        self.assertEqual((done.returncode, done.stdout), (0, ""))


class NoHooksMarkTest(RecordTestBase):
    """2g: a conversation whose waiter listens for more than ten minutes with no hook seen is marked "no hooks"."""

    NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    def records(self):
        def waiter(minutes_ago):
            return {"since": iso_z(self.NOW - timedelta(minutes=minutes_ago)), "heard": iso_z(self.NOW - timedelta(minutes=minutes_ago)), "listening": True}
        return {
            "a0000000-0000-4000-8000-000000000001": {"agent": "claude", "repliesThroughHooks": False, "names": {"deaf": waiter(11)}},
            "a0000000-0000-4000-8000-000000000002": {"agent": "claude", "repliesThroughHooks": False, "names": {"heard": waiter(30)},
                                                     "stop": iso_z(self.NOW - timedelta(minutes=29))},
            "a0000000-0000-4000-8000-000000000003": {"agent": "claude", "repliesThroughHooks": False, "names": {"young": waiter(9)}},
            CODEX_ID: {"agent": "codex", "repliesThroughHooks": True, "folderSession": "codexer"},
        }

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_page_marks_only_a_listening_waiter_with_no_hook_after_ten_minutes(self):
        names = ["deaf", "heard", "young", "codexer"]
        script = test_board.NO_DRIVE + page_session_script(self.records(), self.NOW, sessions=names) + """
console.log(JSON.stringify(%s.map(n => sessionMarks(n).map(m => [m.text, m.tip]))));
""" % json.dumps(names)
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        marks = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual([[text for text, _ in found] for found in marks], [["no hooks"], [], [], []])
        self.assertIn("type /reload-plugins in that conversation", marks[0][0][1])

    def test_doctor_rows_carry_the_same_flag(self):
        records = {sid: {key: value for key, value in entry.items() if key != "repliesThroughHooks"} for sid, entry in self.records().items()}
        for entry in records.values():
            for held in entry.get("names", {}).values():
                del held["listening"]
        waiter_ids = {"deaf": "a0000000-0000-4000-8000-000000000001", "heard": "a0000000-0000-4000-8000-000000000002",
                      "young": "a0000000-0000-4000-8000-000000000003"}
        rows = board_doctor.session_report(agent_claude, {}, list(waiter_ids), {}, records, "", waiter_ids, now=self.NOW)
        self.assertEqual({row["name"]: row.get("noHooks", False) for row in rows}, {"deaf": True, "heard": False, "young": False, "codexer": False})
        # Finding 4b: decided by the row's agent, not the server's.
        codex_waiter = dict(records["a0000000-0000-4000-8000-000000000001"], agent="codex")
        rows = board_doctor.session_report(agent_codex, {}, ["deaf", "other"], {}, {"a0000000-0000-4000-8000-000000000001": records["a0000000-0000-4000-8000-000000000001"],
                                                                                   "a0000000-0000-4000-8000-000000000004": dict(codex_waiter, names={"other": codex_waiter["names"]["deaf"]})},
                                           "", {"deaf": "a0000000-0000-4000-8000-000000000001", "other": "a0000000-0000-4000-8000-000000000004"}, now=self.NOW)
        self.assertEqual({row["name"]: row.get("noHooks") for row in rows}, {"deaf": True, "other": False})
        line = board.session_line(dict(next(row for row in rows if row["name"] == "deaf"), agentName="Claude Code", resume=""))
        self.assertIn("no hooks: type /reload-plugins in that conversation", line)


class PageRecordHooksTest(RecordTestBase):
    def test_a_first_hook_time_reaches_an_open_page(self):
        # Round 2, finding 2: a waiter connected before its conversation's first hook. The sighting's hook time goes
        # out to the page in a listening event, so the page does not mark it "no hooks".
        self.start_server()
        _, connection = self.waiter_stream("alpha", ALPHA_ID)
        events, page = self.open_stream("page")
        self.assertTrue(wait_until(lambda: any(name == "listening" for name, _ in events), 5))
        self.assertEqual(self.call("POST", "/api/seen", {"sid": ALPHA_ID, "event": "stop", "agent": "claude"})[0], 200)
        self.assertTrue(wait_until(lambda: any(name == "listening" and (payload.get("records", {}).get(ALPHA_ID) or {}).get("stop")
                                               for name, payload in events), 5), "no listening event carried the hook time")
        count = sum(1 for name, _ in events if name == "listening")
        # A second stop sighting changes no hook the record lacked: no new event.
        self.call("POST", "/api/seen", {"sid": ALPHA_ID, "event": "stop", "agent": "claude"})
        time.sleep(0.5)
        self.assertEqual(sum(1 for name, _ in events if name == "listening"), count)
        page.shutdown(socket.SHUT_RDWR)
        self.close(connection, "alpha")

    def test_the_page_record_carries_hook_times_seen_before_the_record(self):
        # Finding 4a: a sighting in hooks_seen.json that the record does not hold reaches the page, as it reaches the
        # doctor row.
        (self.project / ".claude" / "board").mkdir(parents=True, exist_ok=True)
        (self.project / ".claude" / "board" / "hooks_seen.json").write_text(json.dumps({ALPHA_ID: {"agent": "claude", "stop": "2026-12-22T09:00:00Z"}}))
        self.start_server()
        events, connection = self.waiter_stream("alpha", ALPHA_ID)
        self.assertTrue(wait_until(lambda: any(name == "listening" and ALPHA_ID in payload.get("records", {}) for name, payload in events), 10))
        record = [payload for name, payload in events if name == "listening"][-1]["records"][ALPHA_ID]
        self.assertEqual(record.get("stop"), "2026-12-22T09:00:00Z")
        self.close(connection, "alpha")


if __name__ == "__main__":
    unittest.main()
