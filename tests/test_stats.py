"""Tests of the usage counters (board_stats.py): the file, and each counter where the board makes it. The routes run on the real request
handler of a server in this process, the command line on board.main against it. What a route calls beyond the board's own documents (the
team link, the sessions, what the person keeps) is stood in for: only the counting is looked at there.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_stats.py
"""

import contextlib
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
sys.path.insert(0, str(SKILL))
import agent  # noqa: E402
import board  # noqa: E402
import board_connect  # noqa: E402
import board_items  # noqa: E402
import board_platform  # noqa: E402
import board_server  # noqa: E402
import board_shared  # noqa: E402
import board_start  # noqa: E402
import board_stats  # noqa: E402
import board_team  # noqa: E402
import board_uses  # noqa: E402

COUNTING_ON = {"RIVER_BOARD_TELEMETRY": "", "DO_NOT_TRACK": ""}


class Folder(unittest.TestCase):
    """A board's data folder, <project>/.claude/board, with counting on."""

    def setUp(self):
        environment = mock.patch.dict(os.environ, COUNTING_ON)
        environment.start()
        self.addCleanup(environment.stop)
        self.project = Path(tempfile.mkdtemp(prefix="stats-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.project, ignore_errors=True)
        self.board_dir = self.project / ".claude" / "board"
        self.board_dir.mkdir(parents=True)
        (self.project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": "Test", "session": "home"}))

    def totals(self, stat):
        """{(attribute values, by attribute name): value} of today's counts of this stat."""
        return {tuple(value for _, value in sorted(total["attrs"].items())): total["value"]
                for total in board_stats.day_totals(self.board_dir, board_stats.today()) if total["stat"] == stat}


class FileTest(Folder):
    def test_counts_add_up(self):
        board_stats.count(self.board_dir, "rb.card.ice", action="on")
        board_stats.count(self.board_dir, "rb.card.ice", action="on")
        board_stats.count(self.board_dir, "rb.card.ice", action="off")
        board_stats.count(self.board_dir, "rb.health.quarantine", 3)
        self.assertEqual(self.totals("rb.card.ice"), {("on",): 2, ("off",): 1})
        self.assertEqual(self.totals("rb.health.quarantine"), {(): 3})

    def test_an_unknown_stat_or_attribute_is_dropped(self):
        board_stats.count(self.board_dir, "rb.card.title", action="on")
        board_stats.count(self.board_dir, "rb.card.ice", action="Release 2")
        board_stats.count(self.board_dir, "rb.card.ice", action=["on"])
        board_stats.count(self.board_dir, "rb.card.ice", action="on", card="w12")
        board_stats.count(self.board_dir, "rb.card.ice")
        self.assertFalse((self.board_dir / board_stats.FOLDER).exists())

    def test_switched_off_writes_nothing(self):
        for variable, value in (("RIVER_BOARD_TELEMETRY", "off"), ("DO_NOT_TRACK", "1")):
            with mock.patch.dict(os.environ, {variable: value}):
                board_stats.count(self.board_dir, "rb.use.minutes")
        self.assertFalse((self.board_dir / board_stats.FOLDER).exists())

    def test_two_processes_lose_no_line(self):
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport board_stats\n"
                "board_stats.LOCK_SECONDS = 30  # no count is given up here: what is looked at is that the lock keeps the lines\n"
                "for _ in range(1500): board_stats.count(sys.argv[2], 'rb.use.minutes')")
        writers = [subprocess.Popen([sys.executable, "-c", code, str(SKILL), str(self.board_dir)]) for _ in range(2)]
        self.assertEqual([writer.wait(timeout=120) for writer in writers], [0, 0])
        self.assertEqual(self.totals("rb.use.minutes"), {(): 3000})

    def test_a_held_lock_drops_the_count_soon(self):
        folder = self.board_dir / board_stats.FOLDER
        folder.mkdir()
        with open(folder / "lock", "ab") as lock:
            self.assertTrue(board_platform.lock_exclusive(lock))
            began = time.monotonic()
            board_stats.count(self.board_dir, "rb.use.minutes")
            self.assertLess(time.monotonic() - began, 0.2)
            board_platform.unlock(lock)
        self.assertEqual(self.totals("rb.use.minutes"), {})

    def test_a_lock_helper_that_cannot_load_does_not_raise(self):
        # As on CI, where a test pretends to be Windows and the lock helper then asks for msvcrt.
        def no_lock(lock):
            raise ModuleNotFoundError("No module named 'msvcrt'")
        with mock.patch.object(board_platform, "lock_exclusive", no_lock):
            board_stats.count(self.board_dir, "rb.use.minutes")
        self.assertEqual(self.totals("rb.use.minutes"), {})

    def test_a_bad_line_is_skipped(self):
        board_stats.count(self.board_dir, "rb.use.minutes")
        with open(board_stats.day_file(self.board_dir, board_stats.today()), "ab") as file:
            file.write(b'not json\n[1]\n{"stat": "rb.use.minutes"}\n{"stat": "rb.use.mi\n')
        board_stats.count(self.board_dir, "rb.use.minutes")
        self.assertEqual(self.totals("rb.use.minutes"), {(): 2})

    def test_prune_keeps_thirty_days(self):
        folder = self.board_dir / board_stats.FOLDER
        folder.mkdir()
        days = {age: (datetime.now(timezone.utc) - timedelta(days=age)).strftime("%Y-%m-%d") for age in (0, 30, 31, 90)}
        for day in days.values():
            (folder / (day + ".jsonl")).write_text("")
        board_stats.prune(self.board_dir)
        self.assertEqual(sorted(path.stem for path in folder.glob("*.jsonl")), sorted([days[0], days[30]]))

    def test_a_folder_that_cannot_be_written_does_not_raise(self):
        (self.board_dir / board_stats.FOLDER).write_text("a file where the folder would be")
        board_stats.count(self.board_dir, "rb.use.minutes")
        board_stats.count(self.project / "no" / "board", "rb.use.minutes")
        self.assertEqual(board_stats.day_totals(self.board_dir, board_stats.today()), [])
        self.assertFalse((self.project / "no").exists())


class Served(Folder):
    """A store in the folder, behind the real request handler on a server in this process."""

    def setUp(self):
        super().setUp()
        self.server = board_server.BoardHTTPServer(("127.0.0.1", 0), board_server.Handler)
        self.store = self.server.store = board_server.Store(self.board_dir / "data", self.project / ".claude" / "board.json")
        self.server.token = "test-token"
        self.server.project = self.project
        self.server.team = mock.Mock()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, path, body, headers={}, raw=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        sent = dict({"Content-Type": "application/json", "X-Board-Token": "test-token"}, **headers)
        connection.request("POST", path, body=json.dumps(body) if raw is None else raw, headers=sent)
        response = connection.getresponse()
        answer = json.loads(response.read() or b"null")
        connection.close()
        return response.status, answer

    def write(self, *writes, **body):
        status, answer = self.post("/api/write", dict({"writes": list(writes), "page": True, "personSaidSo": True}, **body))
        self.assertEqual(status, 200, answer)

    def card(self, card_id, no, **data):
        self.write({"op": "set", "collection": "streams", "doc_id": card_id, "data": dict({"no": no, "title": card_id, "state": "idle"}, **data)})

    def ask(self, item_id, **data):
        self.write({"op": "set", "collection": "items", "doc_id": item_id,
                    "data": dict({"stream": "w1", "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open"}, **data)})

    def answered(self, item_id, **body):
        self.write({"op": "update", "collection": "items", "doc_id": item_id, "data": {"status": "answered", "reply": "Yes"}}, **body)


class CardCounters(Served):
    def test_to_the_backlog_an_idea_and_back(self):
        self.card("w1", 1)
        self.assertEqual(self.post("/api/ice", {"action": "put", "card": "w1"})[0], 200)
        self.assertEqual(self.post("/api/ice", {"action": "add", "text": "A mug with a river"})[0], 200)
        self.assertEqual(self.post("/api/reopen", {"card": "w1", "text": ""})[0], 200)
        self.assertEqual(self.totals("rb.card.ice"), {("on",): 1, ("idea",): 1, ("off",): 1})

    def test_moved_under_and_out(self):
        self.card("w1", 1)
        self.card("w2", 2)
        self.assertEqual(self.post("/api/move-under", {"card": "w2", "parent": "w1"})[0], 200)
        self.assertEqual(self.post("/api/move-out", {"card": "w2"})[0], 200)
        self.assertEqual(self.totals("rb.card.moved_under_out"), {("under",): 1, ("out",): 1})

    def test_an_attachment_by_its_size(self):
        for size in (10, 200_000):
            self.assertEqual(self.post("/api/attach", None, {"Content-Type": "text/plain"}, raw=b"x" * size)[0], 200)
        self.assertEqual(self.totals("rb.card.attachments"), {("lt100k", "other"): 1, ("lt1m", "other"): 1})


class AskCounters(Served):
    def setUp(self):
        super().setUp()
        self.card("w1", 1)

    def test_an_ask_is_counted_when_made_and_a_note_of_the_person_is_not(self):
        self.ask("a", kind="decision")
        self.ask("b", kind="something")
        self.ask("c", askedBy="you", status="answered")
        self.assertEqual(self.totals("rb.ask.created"), {("decision",): 1, ("other",): 1})

    def test_answers_by_channel(self):
        for item_id in ("a", "b", "c"):
            self.ask(item_id)
        self.answered("a")
        self.answered("a")  # once more: it was answered already
        self.answered("b", phone=True)
        self.answered("c", page=False)
        self.assertEqual(self.totals("rb.ask.answered"), {("page", "question"): 1, ("phone", "question"): 1, ("session", "question"): 1})
        self.assertEqual(self.totals("rb.phone.replies_pushes"), {("reply",): 1})

    def test_a_press_of_read_is_an_answer(self):
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"state": "you"}})
        for item_id in ("page", "phone"):
            self.write({"op": "set", "collection": "items", "doc_id": item_id, "data": board_items.finish_ask("w1", "Done", 1)})
        self.assertEqual([self.store.get("items", item_id)["data"]["status"] for item_id in ("page", "phone")], ["open", "open"])
        read = {"status": "answered", "choice": board_items.READ}
        self.write({"op": "update", "collection": "items", "doc_id": "page", "data": read})
        self.write({"op": "update", "collection": "items", "doc_id": "phone", "data": read}, phone=True)
        self.write({"op": "update", "collection": "items", "doc_id": "page", "data": read})  # it was closed already
        self.assertEqual(self.store.get("items", "page")["data"]["status"], "closed")
        self.assertEqual(self.totals("rb.ask.answered"), {("page", "action"): 1, ("phone", "action"): 1})

    def test_the_answer_to_an_agent_the_board_runs(self):
        self.ask("a")
        with mock.patch.object(self.store, "driver") as driver:
            driver.answer.side_effect = lambda body: (self.store.write([{"op": "update", "collection": "items", "doc_id": "a", "data": {"status": "answered"}}]), {"passedOn": True})[1]
            self.assertEqual(self.post("/api/answer", {"item": "a", "choice": "Yes"})[0], 200)
        self.assertEqual(self.totals("rb.ask.answered"), {("page", "question"): 1})

    def test_a_compact_asked_and_handled(self):
        self.write({"op": "set", "collection": "meta", "doc_id": "compact", "data": {"request": 1}})
        self.write({"op": "update", "collection": "meta", "doc_id": "compact", "data": {"handled": 1, "state": "ready"}})
        self.write({"op": "update", "collection": "meta", "doc_id": "compact", "data": {"state": "idle"}})
        self.assertEqual(self.totals("rb.model.compacts"), {("asked",): 1, ("handled",): 1})

    def test_a_card_shared_anyway(self):
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"shareAnyway": {"at": "2026-12-30T10:00:00Z", "findings": ["a"]}}})
        self.assertEqual(self.totals("rb.team.sharing_actions"), {("share_anyway",): 1})


class RouteCounters(Served):
    def test_a_minute_of_use_once_for_each_page(self):
        for page, active in (("page-one", True), ("page-one", True), ("page-two", True), ("page-three", False)):
            self.assertEqual(self.post("/api/presence", {"page": page, "active": active})[0], 200)
        self.assertEqual(self.totals("rb.use.minutes"), {(): 2})
        self.store.minute_counted["page-one"] -= 60
        self.post("/api/presence", {"page": "page-one", "active": True})
        self.assertEqual(self.totals("rb.use.minutes"), {(): 3})

    def test_knowledge_actions(self):
        with mock.patch.object(board_uses, "act", return_value={}):
            for action in ("save", "used", "made-up"):
                self.post("/api/knowledge", {"action": action})
        self.assertEqual(self.totals("rb.knowledge.actions"), {("save",): 1, ("used",): 1})

    def test_a_session_accepted_and_refused(self):
        self.store.connect = mock.Mock()
        self.store.connect.press.return_value = {}
        for answer in ("connect", "no", "no", "cancel"):
            self.post("/api/connect", {"page": True, "sid": "s", "answer": answer})
        self.assertEqual(self.totals("rb.board.sessions_joined"), {("accepted",): 1, ("refused",): 2})

    def test_team_notes_sharing_and_discussions(self):
        for name in ("send", "send_item", "reply", "take", "take_and_send", "done", "pass_on", "share", "set_visibility"):
            getattr(self.server.team, name).return_value = {}
        self.server.team.shared.act.return_value = {}
        own = {"Origin": "http://127.0.0.1:" + str(self.server.server_port)}
        for action in ("send", "send-item", "reply", "take", "takeandsend", "done", "passon"):
            self.assertEqual(self.post("/api/team/" + action, {"page": True, "inTeam": "t"}, own)[0], 200, action)
        self.post("/api/team/share", {"answer": "new-only"}, own)
        self.post("/api/team/share", {"answer": "all"}, own)
        self.post("/api/team/visibility", {"visibility": "private"}, own)
        for act in ("create", "line", "read", "withdraw", "delete", "mark"):
            self.post("/api/shared/" + act, {"page": True}, own)
        self.assertEqual(self.totals("rb.team.notes"), {("sent",): 2, ("replied",): 1, ("taken",): 2, ("done",): 1, ("passed",): 1})
        self.assertEqual(self.totals("rb.team.sharing_actions"), {("private_new",): 1, ("share",): 1, ("private",): 1})
        self.assertEqual(self.totals("rb.team.discussions"), {(name,): 1 for name in ("opened", "replied", "read", "taken_back", "deleted")})

    def test_a_note_an_ask_holds(self):
        self.server.team.send_item.return_value = {}
        for body in ({"how": "self"}, {"how": "board", "answer": True}, {"how": "board"}):
            self.assertEqual(self.post("/api/team/send-item", body)[0], 200)
        self.assertEqual(self.totals("rb.team.notes"), {("replied",): 1, ("sent",): 1})

    def test_a_refused_action_is_not_counted(self):
        self.card("w1", 1, state="running")
        self.assertEqual(self.post("/api/ice", {"action": "put", "card": "w1"})[0], 409)
        self.assertEqual(self.totals("rb.card.ice"), {})
        self.assertEqual(self.totals("rb.health.errors"), {(409, "ice"): 1})

    def test_errors_by_route_and_status(self):
        self.assertEqual(self.post("/api/ice", {"action": "x"})[0], 400)
        self.assertEqual(self.post("/api/nothing/here", {})[0], 404)
        self.assertEqual(self.post("/api/ice", {}, {"X-Board-Token": "wrong"})[0], 403)
        self.assertEqual(self.totals("rb.health.errors"), {(400, "ice"): 1, (404, "other"): 1, (403, "ice"): 1})


class AfterReviewCounters(Served):
    def team_answers(self, answer):
        for name in ("send", "send_item", "reply", "take", "take_and_send", "done", "pass_on", "writeback"):
            getattr(self.server.team, name).return_value = answer
        self.server.team.talks.add.return_value = answer
        self.server.team.talks.take_back.return_value = answer
        self.server.team.shared.act.return_value = answer
        return {"Origin": "http://127.0.0.1:" + str(self.server.server_port)}

    def test_a_note_of_a_colleague_and_a_wait_are_not_asks(self):
        self.card("w1", 1)
        self.ask("note", askedBy="team", kind="team")
        self.assertEqual(self.totals("rb.ask.created"), {})

    def test_the_same_press_again_is_not_counted(self):
        own = self.team_answers({"again": True})
        for action in ("send", "send-item", "reply", "take", "takeandsend", "done", "writeback", "addto", "takeback"):
            self.assertEqual(self.post("/api/team/" + action, {"page": True, "inTeam": "t"}, own)[0], 200, action)
        for act in ("create", "line"):
            self.assertEqual(self.post("/api/shared/" + act, {"page": True}, own)[0], 200, act)
        for _ in range(2):
            status, answer = self.post("/api/ice", {"action": "add", "text": "An idea", "press": "0123456789abcdef01234567"}, own)
            self.assertEqual(status, 200, answer)
        self.assertEqual(self.totals("rb.team.notes"), {})
        self.assertEqual(self.totals("rb.team.discussions"), {})
        self.assertEqual(self.totals("rb.card.ice"), {("idea",): 1})

    def test_further_words_add_to_a_card_and_its_undo(self):
        own = self.team_answers({})
        for action in ("writeback", "addto", "takeback"):
            self.assertEqual(self.post("/api/team/" + action, {"page": True}, own)[0], 200, action)
        self.assertEqual(self.totals("rb.team.notes"), {("replied",): 1, ("added",): 1, ("taken_back",): 1})


    def done_answered(self, answer):
        own = self.team_answers(answer)
        self.assertEqual(self.post("/api/team/done", {"page": True}, own)[0], 200)
        return self.totals("rb.team.notes")

    def test_done_that_sends_further_words_and_leaves_the_note_open_is_a_reply(self):
        answer = {"note": "n", "tracking": None, "waits": None, "conversation": "c", "left": 0, "done": None}
        self.assertEqual(self.done_answered(answer), {("replied",): 1})

    def test_done_that_goes_out_as_a_reply_is_a_reply(self):
        self.assertEqual(self.done_answered({"replied": "w1", "left": 0}), {("replied",): 1})

    def test_done_that_finishes_the_note_is_done(self):
        self.assertEqual(self.done_answered({"done": "w1"}), {("done",): 1})


class DiscussionLineTest(unittest.TestCase):
    def test_a_line_queued_before_answers_again(self):
        shared = board_shared.SharedCards.__new__(board_shared.SharedCards)
        shared.lock, shared.landed, shared.cards, shared.said_changed = threading.Lock(), {}, {}, lambda: None
        shared.link, shared.names_of = mock.Mock(), lambda names: []
        shared.link.read_outbox.return_value = []
        self.assertTrue(shared.post("c1", "press-1", "words", [], None))
        shared.link.read_outbox.return_value = [{"clientId": "press-1"}]
        self.assertFalse(shared.post("c1", "press-1", "words", [], None))


class DailyPruneTest(Folder):
    def test_a_server_that_runs_on_deletes_the_old_days_each_new_day(self):
        old = self.board_dir / board_stats.FOLDER / "2000-01-01.jsonl"
        old.parent.mkdir()
        store = board_server.Store(self.board_dir / "data", self.project / ".claude" / "board.json")
        rounds = []

        def sleep(seconds):
            rounds.append(seconds)
            if len(rounds) > 1:
                raise KeyboardInterrupt  # ends the loop
            old.write_text("{}\n")  # after the first round: the next day deletes it

        with mock.patch.object(board_stats, "today", lambda: "2026-01-0" + str(1 + len(rounds))), mock.patch.object(board_server.time, "sleep", sleep), \
                mock.patch("board_digest.make_digest_card"), mock.patch("board_digest.run_due"), self.assertRaises(KeyboardInterrupt):
            board_server.run_server_cards(store, mock.Mock(), self.project)
        self.assertFalse(old.exists())


class StartPageTest(Folder):
    def test_a_refusal_of_the_start_page_is_answered(self):
        server = board_start.StartServer(0, "test-token")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        connection.request("GET", "/api/boards", headers={"X-Board-Token": "wrong"})
        self.assertEqual(connection.getresponse().status, 403)
        connection.close()


class HealthCounters(Folder):
    def test_a_start_and_a_stop_of_a_real_server(self):
        environment = dict(os.environ, RIVER_BOARD_HOME=str(self.project / "registry"), HOME=str(self.project), CLAUDE_CONFIG_DIR="", CLAUDE_CODE_SESSION_ID="",
                           CLAUDE_PLUGIN_OPTION_CHECK_UPDATES="false", RIVER_BOARD_DIGEST_CARD="off", RIVER_BOARD_SIGN_IN_CHECK="off", RIVER_BOARD_RUN_AGENTS="off")
        process = subprocess.Popen([sys.executable, str(SKILL / "board_server.py"), "--project", str(self.project)], env=environment)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        server_file = self.board_dir / "server.json"
        deadline = time.monotonic() + 30
        while not server_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        info = json.loads(server_file.read_text())
        connection = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=30)
        connection.request("POST", "/api/stop", body=json.dumps({"pid": info["pid"]}), headers={"X-Board-Token": info["token"]})
        self.assertEqual(connection.getresponse().status, 200)
        connection.close()
        process.wait(timeout=30)
        self.assertEqual(self.totals("rb.health.restarts"), {("start",): 1, ("stop",): 1})

    def test_an_idle_stop(self):
        store = board_server.Store(self.board_dir / "data", self.project / ".claude" / "board.json")
        store.quiet_since -= 100
        with mock.patch.object(board_server, "stop_between_writes", side_effect=SystemExit), self.assertRaises(SystemExit):
            board_server.stop_when_idle(store, 0.04)
        self.assertEqual(self.totals("rb.health.restarts"), {("idle_stop",): 1})

    def test_an_event_in_the_quarantine(self):
        store = board_server.Store(self.board_dir / "data", self.project / ".claude" / "board.json")
        link = board_team.TeamLink(store, self.board_dir, lambda: 0)
        link.quarantine("{}", 4, ValueError("no"))
        self.assertEqual(self.totals("rb.health.quarantine"), {(): 1})


class CommandCounters(Served):
    """board.py's commands, run in this process against the server above."""

    def run_board(self, *arguments):
        info = {"port": self.server.server_port, "token": self.server.token}
        with mock.patch.object(board, "connect", return_value=info), mock.patch.object(board_platform, "utf8_console"), mock.patch.object(sys, "argv", ["board.py", "--project", str(self.project), *arguments]), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            board.main()
        return said.getvalue()

    def test_a_push_line_printed(self):
        self.card("w1", 1)
        self.ask("a", pushedAt=None)
        self.assertTrue(self.run_board("push-text", "a").strip())
        self.assertEqual(self.run_board("push-text", "nothing"), "")
        self.assertEqual(self.totals("rb.phone.replies_pushes"), {("push",): 1})

    def test_the_digest_and_a_saved_overview(self):
        self.run_board("digest")
        with mock.patch.object(board, "save_overview"):
            self.run_board("overview-save", str(self.project / "overview.md"))
        self.assertEqual(self.totals("rb.cli.digest_overview"), {("digest",): 1, ("overview",): 1})

    def test_the_knowledge_commands(self):
        with mock.patch.object(board, "knowledge_command"):
            for arguments in (("find", "mug"), ("compare",), ("list",)):
                self.run_board("knowledge", *arguments)
        self.assertEqual(self.totals("rb.cli.knowledge"), {("find",): 1, ("compare",): 1})

    def test_the_meters_set_up_and_undone(self):
        home = self.project / "claude-home"
        home.mkdir()
        adapter = mock.Mock(METERS_UNAVAILABLE="", STATUS_LINE_COMMAND="python river-board/statusline.py")
        adapter.river_board_folder.return_value = home / "river-board"
        adapter.settings_path.return_value = home / "settings.json"
        with mock.patch.object(agent, "current", return_value=adapter), mock.patch.object(board_platform, "windows", return_value=False), \
                mock.patch.object(board_platform, "lock_exclusive", return_value=True), mock.patch.object(board_platform, "unlock"), \
                mock.patch.object(board, "settings_lock", lambda folder: contextlib.nullcontext()), \
                mock.patch.object(board, "install_scripts", lambda folder: folder.mkdir(parents=True, exist_ok=True)), \
                mock.patch.object(board, "print_project_note"), contextlib.redirect_stdout(io.StringIO()):
            board.meters_setup(self.project, False, True)
            board.meters_setup(self.project, True, True)
        self.assertEqual(self.totals("rb.cli.meters_setup"), {("setup",): 1, ("undo",): 1})


if __name__ == "__main__":
    unittest.main()
