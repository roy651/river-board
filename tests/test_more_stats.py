"""Tests of the further usage counters (board_stats.py): one or more for each kind of place that counts.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_more_stats.py
"""

import http.client
import json
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_board  # noqa: E402
import test_clicks  # noqa: E402
import test_stats  # noqa: E402  (it puts the skill folder on the path; its classes are reached through the module, so none runs twice)
from test_board import BoardTest  # noqa: E402

import board  # noqa: E402
import board_aside  # noqa: E402
import board_driver  # noqa: E402
import board_hooks  # noqa: E402
import board_init  # noqa: E402
import board_items  # noqa: E402
import board_server  # noqa: E402
import board_stats  # noqa: E402

COUNTING_ON = test_stats.COUNTING_ON


class Page(test_stats.Served):
    """The in-process server, and writes and routes as the board's page sends them."""

    def own(self):
        return {"Origin": "http://127.0.0.1:" + str(self.server.server_port)}

    def update(self, collection, doc_id, **data):
        self.write({"op": "update", "collection": collection, "doc_id": doc_id, "data": data})

    def put(self, collection, doc_id, **data):
        self.write({"op": "set", "collection": collection, "doc_id": doc_id, "data": data})


class BatchCounters(Page):
    def setUp(self):
        super().setUp()
        self.card("w1", 1)

    def test_settings_title_order_and_labels(self):
        self.put("meta", "settings", bobQuota=None)
        self.update("meta", "settings", offerSessions=False, bobWithoutAsking=True)
        self.put("meta", "board", title="Old")
        self.update("meta", "board", title="New", clocks=[{"label": "a", "utcHour": 1}])
        self.put("meta", "order", ids=["w1"])
        self.put("meta", "sessionLabels", labels={"x": "y"})
        self.assertEqual(self.totals("rb.ui.shared_settings"), {("offer_sessions", "off"): 1})
        self.assertEqual(self.totals("rb.ui.agents_without_asking"), {("bob", "on"): 1})
        self.assertEqual(self.totals("rb.ui.title_countdowns_changed"), {("title",): 2, ("countdowns",): 1})
        self.assertEqual(self.totals("rb.ui.manual_order"), {(): 1})
        self.assertEqual(self.totals("rb.ui.tab_renamed_closed"), {("renamed",): 1})

    def test_archive_and_bring_back(self):
        self.update("streams", "w1", archived=True)
        self.update("streams", "w1", archived=False)
        self.assertEqual(self.totals("rb.card.archive_restore"), {("archive",): 1, ("restore",): 1})

    def test_a_reminder_and_a_note_and_a_pin(self):
        self.update("streams", "w1", state="parked", waitingOn="a run", due="2099-01-01T09:00:00Z", atDue="ask", parkedBy="you")
        self.put("items", "n1", stream="w1", kind="question", askedBy="you", status="answered", reply="hello", title="hello")
        self.put("pins", "p1", stream="w1", text="t")
        self.write({"op": "delete", "collection": "pins", "doc_id": "p1"})
        self.assertEqual(self.totals("rb.card.reminder_set"), {(): 1})
        self.assertEqual(self.totals("rb.card.note_to_session"), {("no",): 1})
        self.assertEqual(self.totals("rb.card.pins"), {("pin",): 1, ("unpin",): 1})

    def test_a_schedule_paused_edited_and_run_now(self):
        self.put("streams", "r1", no=2, title="r", state="idle", repeat={"every": "daily", "at": "09:00", "tz": "UTC"})
        self.update("streams", "r1", repeat={"paused": True})
        self.update("streams", "r1", repeat={"paused": False})
        self.update("streams", "r1", repeat={"at": "10:00"})
        self.update("streams", "r1", state="parked", waitingOn="the next run", atDue="check", due="2099-01-01T09:00:00Z")
        self.assertEqual(self.totals("rb.card.schedule_actions"), {("pause",): 1, ("resume",): 1, ("edit",): 1, ("run_now",): 1})

    def test_a_changed_answer_and_a_press_of_read(self):
        self.ask("a")
        self.answered("a")
        self.update("items", "a", reply="No")
        self.update("streams", "w1", state="you")
        self.write({"op": "set", "collection": "items", "doc_id": "f", "data": board_items.finish_ask("w1", "Done", 1)})
        self.update("items", "f", status="answered", choice=board_items.READ)
        self.assertEqual(self.totals("rb.card.ask_edited"), {(): 1})
        self.assertEqual(self.totals("rb.card.mark_read"), {("finished",): 1})
        self.assertEqual(self.totals("rb.ask.closed_unanswered"), {})

    def test_mark_read_on_a_finished_and_a_digest_card_but_no_other(self):
        self.card("done", 2, state="done")
        self.card("digest", 3)
        self.write({"op": "set", "collection": "items", "doc_id": "r", "data": board_items.read_ask("digest", "2026-12-30T07:00:00Z")})
        self.card("working", 4)
        self.write({"op": "set", "collection": "items", "doc_id": "old",
                    "data": dict(board_items.finish_ask("working", "x", "2026-12-30T07:00:00Z"), status="closed")})
        for card_id in ("w1", "done", "digest", "working"):
            self.put("reads", card_id, at="2026-12-31T07:00:00Z")
        self.assertEqual(self.totals("rb.card.mark_read"), {("finished",): 1, ("digest",): 1})

    def test_an_ask_closed_without_a_reply(self):
        self.ask("a", kind="decision")
        self.write({"op": "update", "collection": "items", "doc_id": "a", "data": {"status": "closed"}}, page=False)
        self.assertEqual(self.totals("rb.ask.closed_unanswered"), {("decision",): 1})

    def test_a_card_that_becomes_done_counts_its_age_and_decisions_once(self):
        two_days_ago = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - 2 * 86400, timezone.utc).isoformat()
        self.put("talk", "t1", stream="w1", who="claude", kind="update", text="first", at=two_days_ago)
        for item_id in ("a", "b"):  # the server writes a History line with the item when the person chooses an option
            self.ask(item_id, kind="decision", options=["A: yes", "B: no"])
            self.update("items", item_id, status="answered", choice="A: yes")
        self.update("streams", "w1", history=[{"at": two_days_ago, "text": "learned"}])
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"state": "done"}}, page=False)
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"summary": "still done"}}, page=False)
        self.card("result", 2, run={"at": two_days_ago, "missed": 0})
        self.write({"op": "update", "collection": "streams", "doc_id": "result", "data": {"state": "done"}}, page=False)
        self.card("bare", 3)
        self.write({"op": "update", "collection": "streams", "doc_id": "bare", "data": {"state": "done"}}, page=False)
        self.assertEqual(self.totals("rb.card.done_after"), {("lt1w", "2_4"): 1, ("unknown", "0"): 1})

    def test_a_session_write_is_no_press_of_the_person(self):
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"archived": True}}, page=False)
        self.assertEqual(self.totals("rb.card.archive_restore"), {})


class RouteCounters(Page):
    def test_block_reopen_close_and_areas(self):
        self.card("w1", 1)
        self.card("w2", 2)
        self.assertEqual(self.post("/api/block", {"card": "w2", "by": "w1"})[0], 200)
        self.assertEqual(self.post("/api/unblock", {"card": "w2"})[0], 200)
        self.assertEqual(self.post("/api/close", {"page": True, "card": "w1"}, self.own())[0], 200)
        self.assertEqual(self.post("/api/reopen", {"card": "w1", "text": "", "by": "session"})[0], 200)
        self.assertEqual(self.post("/api/areas", {"action": "add", "name": "Secret plan", "session": "home"})[0], 200)
        self.assertEqual(self.totals("rb.card.blocked_unblocked"), {("block",): 1, ("unblock",): 1})
        self.assertEqual(self.totals("rb.card.marked_done"), {(): 1})
        self.assertEqual(self.totals("rb.card.reopened"), {("session",): 1})
        self.assertEqual(self.totals("rb.board.boards_changed"), {("add",): 1})

    def test_reads_and_page_loads(self):
        self.server.door = mock.Mock()
        self.server.door.lets_in.return_value = "key"
        self.server.version = "1"
        self.assertEqual(self.request("GET", "/api/turns?stream=w1"), 200)
        phone = {"User-Agent": "Mozilla/5.0 (iPhone) Mobile", "Content-Type": "application/json"}
        self.assertEqual(self.request("POST", "/api/page", json.dumps({"path": "/watch", "keys": []}), phone), 200)
        self.assertEqual(self.totals("rb.card.full_text_read"), {})  # the page counts it, when the person brings the text up
        self.assertEqual(self.totals("rb.use.browser_class"), {("phone",): 1})
        self.assertEqual(self.totals("rb.card.watch_opened"), {(): 1})

    def request(self, method, path, body=None, headers={}):
        """The status of a request whose answer need not be JSON."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        connection.request(method, path, body=body, headers=dict({"X-Board-Token": "test-token"}, **headers))
        response = connection.getresponse()
        response.read()
        connection.close()
        return response.status

    def test_a_refusal_of_a_command_but_not_of_the_page(self):
        self.assertEqual(self.post("/api/ice", {"action": "x"})[0], 400)
        self.assertEqual(self.post("/api/ice", {"action": "x"}, self.own())[0], 400)
        self.assertEqual(self.totals("rb.cli.refusals"), {(400, "ice"): 1})

    def test_the_view_minutes_follow_the_tab(self):
        self.post("/api/presence", {"page": "page-one", "active": True, "tab": "team"})
        self.assertEqual(self.totals("rb.use.view_minutes"), {("team",): 1})


class TeamCounters(Page):
    def test_membership_waits_and_blocks(self):
        for name in ("leave", "set_role", "track", "keepwaiting", "blockedby"):
            getattr(self.server.team, name).return_value = {}
        for action in ("leave", "role", "track", "keepwaiting", "blockedby"):
            self.assertEqual(self.post("/api/team/" + action, {"page": True}, self.own())[0], 200, action)
        self.assertEqual(self.totals("rb.team.membership_actions"), {("leave",): 1, ("role",): 1})
        self.assertEqual(self.totals("rb.team.wait_actions"), {("track",): 1, ("keepwaiting",): 1})
        self.assertEqual(self.totals("rb.card.blocked_unblocked"), {("block",): 1, ("keep_waiting",): 1})


class HookCounters(Page):
    SID = "0a1b2c3d-1111-2222-3333-444455556666"

    def seen(self, event, **more):
        self.assertEqual(self.post("/api/seen", dict({"sid": self.SID, "event": event, "agent": "bob"}, **more))[0], 200)

    def test_an_agent_counts_once_a_day_from_its_hooks(self):
        self.seen("start")
        self.seen("prompt")
        self.seen("stop")
        self.assertEqual(self.post("/api/seen", {"sid": self.SID[::-1].replace("-", "")[:8] + self.SID[8:], "event": "start", "agent": "claude"})[0], 200)
        self.assertEqual(self.totals("rb.snap.agents_used"), {("bob",): 1, ("claude",): 1})

    def test_a_stop_of_a_continued_turn_is_not_a_second_turn(self):
        self.seen("prompt")
        self.seen("stop")
        self.seen("stop", continued=True)
        self.assertEqual(self.totals("rb.model.turns"), {("bob",): 1})

    def test_the_hook_says_when_a_stop_is_continued(self):
        with mock.patch.object(board, "request") as request:
            for hook in ({}, {"stop_hook_active": True}, {"continuation_active": True}):
                board_hooks.seen({}, self.SID, "stop", self.project, None, again=board_hooks.continued(hook))
        self.assertEqual([call.args[3].get("continued") for call in request.call_args_list], [None, True, True])

    def test_no_busy_time_for_a_turn_that_broke_off(self):
        self.seen("start")
        self.seen("prompt")
        self.store.prompted[self.SID] -= board_stats.MOST_BUSY_SECONDS + 1  # as after Esc: a later turn's stop
        self.seen("stop")
        self.seen("prompt")
        now = datetime.now(timezone.utc).isoformat()
        with mock.patch.object(board_server.board_stops, "take_in", return_value=[{"sid": self.SID, "agent": "claude", "error": "server_error", "at": now}]):
            self.store.take_stops()
        self.seen("stop")
        self.assertEqual(self.totals("rb.model.turns"), {("bob",): 2})
        self.assertEqual(self.totals("rb.model.busy_seconds"), {})

    def test_a_prompt_and_its_stop(self):
        self.seen("prompt")
        self.store.prompted[self.SID] -= 7
        self.seen("stop")
        self.assertEqual(self.totals("rb.model.prompts_typed"), {("bob",): 1})
        self.assertEqual(self.totals("rb.model.turns"), {("bob",): 1})
        self.assertEqual(self.totals("rb.model.busy_seconds"), {("bob",): 7})

    def test_the_prompt_of_a_turn_the_board_runs_was_not_typed(self):
        with mock.patch.object(self.store, "driver") as driver:
            driver.turns_now.return_value = True
            self.store.tally_hook(self.SID, "prompt")
        self.assertEqual(self.totals("rb.model.prompts_typed"), {})

    def test_a_turn_with_lines_and_a_stop_by_an_error(self):
        self.seen("start")
        self.card("w1", 1)
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self.put("talk", "t1", stream="w1", who="claude", kind="update", text="x", at=now, sid=self.SID, sidAt=now)
        for _ in range(2):  # the second time as after a Stop hook that made the turn go on
            self.assertTrue(board_server.keep_turn(self.store, {"sid": self.SID, "start": "2020-01-01T00:00:00Z", "text": "words"})["kept"])
        with mock.patch.object(board_server.board_stops, "take_in", return_value=[{"sid": self.SID, "agent": "claude", "error": "rate_limit", "at": now}]):
            self.store.take_stops()
        self.assertEqual(self.totals("rb.model.turns_with_board_lines"), {("bob",): 1})
        self.assertEqual(self.totals("rb.model.turn_errors"), {("rate_limit",): 1})

    def test_pages_idle_pages_and_the_day_maximum(self):
        for _ in range(3):
            self.store.open_stream("page", "")
        self.store.set_presence("page-one", True)
        board_server.count_minute(self.store)
        self.store.streams.clear()
        board_server.count_minute(self.store)
        self.assertEqual(self.totals("rb.use.pages_max"), {(): 3})
        self.assertEqual(self.totals("rb.use.page_open_minutes_idle"), {(): 2})

    def test_a_busy_session_whose_waiter_is_gone_counts_once(self):
        self.card("w1", 1, state="running", owner="other")
        self.store.waiter_heard["other"] = "2020-01-01T00:00:00Z"
        board_server.count_minute(self.store)
        board_stats.day_values.clear()  # as in a server that started again
        board_server.count_minute(self.store)
        self.assertEqual(self.totals("rb.health.not_listening"), {(): 1})


class DriverCounters(Page):
    def session(self):
        session = mock.Mock(store=self.store)
        session.adapter.NAME = "bob"
        return session

    def test_tool_calls_and_permission_answers(self):
        session, turn = self.session(), board_driver.Turn("sid", [({"id": "w1"}, {"id": "x"})])
        call = {"toolCallId": "c1", "title": "rm -rf /secret"}
        board_driver.Session.tool_started(session, turn, call)
        turn.started.clear()
        board_driver.Session.tool_started(session, turn, call)
        for item_id, choice in (("yes", "Allow"), ("no", "Deny")):
            self.ask(item_id, options=["Allow", "Deny"])
            self.update("items", item_id, status="answered", choice=choice)
            turn.asks[item_id] = mock.Mock(runs=("Allow",), request={"method": "session/request_permission"}, call=call)
        with mock.patch("board_allow.note_yes"), mock.patch("board_allow.note_no"):
            board_driver.Session.pass_answers(session, turn)
        self.assertEqual(self.totals("rb.model.driven_tool_calls"), {("bob",): 1})
        self.assertEqual(self.totals("rb.ask.permission"), {("allowed",): 1, ("refused",): 1})

    def test_a_turn_the_board_runs_is_counted_at_its_start_and_its_end(self):
        self.ask("a", status="answered", reply="Yes")
        item = dict(self.store.get("items", "a")["data"], id="a")
        session = self.session()
        session.sid, session.tries_anyway, session.adapter.DRIVE_ENDS_WITH_TURN = "sid", False, False
        session.name, session.adapter.SHORT_NAME = "bob", "Bob"
        session.driver.conversation.return_value = (None, str(self.project))

        def follow(turn):
            board_driver.Session.begin(session, turn)
            turn.over = turn.whole = True
        session.follow.side_effect = follow
        with mock.patch("board_hooks.read_handed", return_value={"sid": [board_hooks.reply_key(item)]}), mock.patch("board_aside.take_up"), \
                mock.patch("board_allow.turn_is_over"):
            board_driver.Session.turn(session, [({"id": "w1"}, item)], None)
        self.assertEqual(self.totals("rb.model.driven_turns"), {("bob", "started"): 1, ("bob", "ended"): 1})
        self.assertEqual(self.totals("rb.snap.agents_used"), {("bob",): 1})

    def test_the_answer_to_a_permission_ask_set_aside(self):
        session = mock.Mock(store=self.store)
        session.name = "bob"
        session.driver.kept = {"tell": {}, "aside": {}}
        kept = {"request": {"method": "session/request_permission"}, "call": {}, "card": "w1", "replies": [], "state": "idle"}
        for item_id, choice in (("yes", "Allow"), ("no", "Deny")):
            self.ask(item_id, options=["Allow", "Deny"], status="answered", choice=choice)
            data = dict(self.store.get("items", item_id)["data"])
            turn = mock.Mock(resumed=(item_id, kept, data), resumed_with=[], told=[], given=[], tokens=0, replies=[])
            with mock.patch("board_close.heard"), mock.patch("board_aside.is_answer", return_value=True), mock.patch("board_aside.signature"), \
                    mock.patch("board_aside.option_of"), mock.patch("board_aside.open_replies", return_value=[]), \
                    mock.patch("board_aside.made_again", return_value=mock.Mock(runs=("Allow",))), mock.patch("board_allow.note_yes"), mock.patch("board_allow.note_no"):
                board_aside.take_up(session, turn, [])
        self.assertEqual(self.totals("rb.ask.permission"), {("allowed",): 1, ("refused",): 1})

    def test_how_a_turn_came_out(self):
        self.assertEqual([board_stats.turn_event(over, whole) for over, whole in ((True, True), (True, False), (False, False))], ["ended", "stopped", "failed"])


class CommandCounters(BoardTest):
    """board.py run as a process, with counting on."""

    def setUp(self):
        super().setUp()
        environment = mock.patch.dict(os.environ, COUNTING_ON)
        environment.start()
        self.addCleanup(environment.stop)
        self.board_dir = self.project / ".claude" / "board"

    def totals(self, stat):
        return {tuple(value for _, value in sorted(total["attrs"].items())): total["value"]
                for total in board_stats.day_totals(self.board_dir, board_stats.today()) if total["stat"] == stat}

    def test_commands_snapshot_and_work(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "t", "state": "idle"}})
        self.assertEqual(self.cli("snapshot").returncode, 0)
        noted = self.cli("work", "note", "w1", "--tests", "all passed")
        self.assertEqual(noted.returncode, 0, noted.stderr)
        self.assertEqual(self.totals("rb.cli.commands"), {("snapshot",): 1, ("work",): 1})
        self.assertEqual(self.totals("rb.cli.snapshot_restore"), {("snapshot",): 1})
        self.assertEqual(self.totals("rb.cli.work"), {("note",): 1})

    def test_the_doctor(self):
        self.board_dir.mkdir()
        self.cli("doctor")
        self.assertIn(("server",), self.totals("rb.cli.doctor"))

    def test_nothing_is_written_when_switched_off(self):
        with mock.patch.dict(os.environ, {"RIVER_BOARD_TELEMETRY": "off"}):
            self.start_server()
            self.write({"op": "set", "collection": "pins", "doc_id": "p", "data": {"stream": "w1"}})
            self.assertEqual(self.cli("snapshot").returncode, 0)
        self.assertFalse((self.board_dir / board_stats.FOLDER).exists())


class ListsAndInit(test_stats.Folder):
    def test_the_command_list_is_the_parsers(self):
        with mock.patch.object(sys, "argv", ["board.py", "--help"]), self.assertRaises(SystemExit), \
                mock.patch("argparse.ArgumentParser.print_help", lambda parser, file=None: self.commands.update(*[action.choices for action in parser._actions if isinstance(action.choices, dict)])):
            self.commands = {}
            board.parse_arguments()
        self.assertEqual(set(self.commands), set(board_stats.CLI_COMMANDS))

    def test_the_team_actions_of_an_undo_and_an_init_without_agents(self):
        with mock.patch.object(board_init, "installed", return_value=[]):
            board_init.init(self.project, None, False, False, None)
        self.assertEqual(self.totals("rb.cli.init"), {("init", "other", "failed"): 1})

    def test_a_new_version_counts_once(self):
        for version in ("1.0", "1.0", "1.1"):
            board_stats.note_version(self.board_dir, version)
        self.assertEqual(self.totals("rb.health.upgrades"), {("version_changed",): 1})

    def test_a_line_the_lock_kept_out_is_written_at_the_next_call(self):
        board_stats.day_values.pop(str(self.board_dir), None)
        with mock.patch.object(board_stats, "append", return_value=False):
            board_stats.count_day_maximum(self.board_dir, "rb.use.pages_max", 2)
            board_stats.count_once_a_day(self.board_dir, "rb.health.not_listening")
        board_stats.count_day_maximum(self.board_dir, "rb.use.pages_max", 2)
        board_stats.count_once_a_day(self.board_dir, "rb.health.not_listening")
        self.assertEqual(self.totals("rb.use.pages_max"), {(): 2})
        self.assertEqual(self.totals("rb.health.not_listening"), {(): 1})


class DoneAgain(Page):
    def test_a_card_a_colleagues_words_brought_back_is_not_counted_as_done_again(self):
        self.card("w1", 1, state="you", goesBackTo={"state": "done"})
        self.card("w2", 2, state="you")
        for card_id in ("w1", "w2"):
            self.update("streams", card_id, state="done")
        self.assertEqual(sum(self.totals("rb.card.done_after").values()), 1)

    def test_a_card_brought_back_before_it_was_ever_done_is_counted(self):
        self.card("w1", 1, state="you", goesBackTo={"state": "idle", "archived": True})
        self.update("streams", "w1", state="done")
        self.assertEqual(sum(self.totals("rb.card.done_after").values()), 1)


# "Full": the card's Chat shows the text of a turn. Its turns are then asked for again, the card is closed and opened once more.
FULL_TEXT = """
  await state.db.doc("talk/l1").set({ stream: "w1", who: "claude", kind: "update", text: "Done.", at: new Date().toISOString() });
  window.board.turns = async () => [{ id: "t1", text: "Done, all of it.", lines: ["l1"], end: new Date().toISOString() }];
  chatView = "full";
  press("#head-w1"); await wait(300); press("#tab-talk-w1"); await wait(500);
  turnsChanged(["w1"]); await wait(500); render();
  __AGAIN__
"""
OPENED_AGAIN = """press("#head-w1"); await wait(300); press("#head-w1"); await wait(500);"""

# A card that stood open on Chat is put back as at a load, and its first turn arrives. The press on the settings button is counted after it.
RESTORED = """
  await state.db.doc("talk/l1").set({ stream: "w1", who: "claude", kind: "update", text: "Done.", at: new Date().toISOString() });
  window.board.turns = async () => [{ id: "t1", text: "Done, all of it.", lines: ["l1"], end: new Date().toISOString() }];
  chatView = "full";
  wasAt[ALL_TABS] = { open: { w1: "talk" } }; putCardsBack(null); render(); await wait(500);
  turnsChanged(["w1"]); await wait(500);
  if (!document.querySelector('.talk[data-full="w1"]')) throwError();
  __AGAIN__
  press("#cog");
"""

# Split view: the row of a second card, which stands open on Chat, is picked in the list. Then, in the stacked view, two jumps to a line of the
# first card, which opens it on Chat: the second jump finds the Chat there.
PICKED_AND_JUMPED = """
  await state.db.doc("streams/w2").set({ no: 2, title: "Other", state: "idle", order: 2 });
  await state.db.doc("talk/l2").set({ stream: "w2", who: "claude", kind: "update", text: "Done.", at: new Date().toISOString() });
  await state.db.doc("talk/l1").set({ stream: "w1", who: "claude", kind: "update", text: "Done.", at: new Date().toISOString() });
  window.board.turns = async (id) => [{ id: "t-" + id, text: "Done, all of it.", lines: [id === "w1" ? "l1" : "l2"], end: new Date().toISOString() }];
  while (state.talk.length < 2 || state.streams.length < 2) await wait(50);  // the server has sent them to the page
  chatView = "full"; tabs.w2 = "talk";
  splitFits = () => true; setView("split"); await wait(300);
  press("#row-w2"); await wait(500);
  setView("stacked"); expanded.w2 = false; expanded.w1 = true; tabs.w1 = "updates"; render(); await wait(300);
  const card = state.streams.find(x => x.id === "w1");
  __JUMPS__
  press("#cog");
"""
JUMPS = """goToSource(card, { talk: "l1" }, "jumpmark"); await wait(500); goToSource(card, { talk: "l1" }, "jumpmark"); await wait(500);"""


@unittest.skipUnless(test_board.CHROME, "needs Chrome to run the whole page")
class FullTextPageTest(test_clicks.Clicks):
    run_page = test_clicks.ClicksPageTest.run_page

    def test_the_full_text_counts_when_the_person_brings_it_up(self):
        for again, times in (("", 1), (OPENED_AGAIN, 2)):
            with self.subTest(times=times):
                counted = self.run_page(FULL_TEXT.replace("__AGAIN__", again), "rb.card.full_text_read")
                self.assertEqual(counted.get(("rb.card.full_text_read",)), times)
                self.doCleanups()
                self.setUp()

    def test_a_row_picked_in_split_view_and_a_jump_to_a_line_count(self):
        for jumps, times in (("", 1), (JUMPS, 2)):
            with self.subTest(times=times):
                counted = self.run_page(PICKED_AND_JUMPED.replace("__JUMPS__", jumps), "rb.ui.settings_opened")
                self.assertNotIn(("rb.health.page_js_errors",), counted)
                self.assertEqual(counted.get(("rb.card.full_text_read",)), times)
                self.doCleanups()
                self.setUp()

    def test_a_restored_card_does_not_count_and_opening_it_counts_once(self):
        for again, times in (("", None), (OPENED_AGAIN, 1)):
            with self.subTest(times=times):
                counted = self.run_page(RESTORED.replace("__AGAIN__", again), "rb.ui.settings_opened")
                self.assertNotIn(("rb.health.page_js_errors",), counted)
                self.assertEqual(counted.get(("rb.card.full_text_read",)), times)
                self.doCleanups()
                self.setUp()


class Snapshot(Page):
    def take(self, members=None):
        link = mock.MagicMock()
        link.team.return_value = None if members is None else {"name": "t"}
        link.removed.return_value = False
        link.cache = {"members": members}
        with mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.project / "registry")}):
            board_server.take_snapshot(self.store, link)

    def test_once_a_day_and_again_the_next_day(self):
        self.card("w1", 1, state="running")
        self.ask("a", at="2020-01-01T00:00:00Z")
        self.take()
        self.take()
        self.assertEqual(self.totals("rb.snap.cards_by_state"), {("running",): 1})
        self.assertEqual(self.totals("rb.snap.open_asks"), {("ge7d",): 1})
        self.assertEqual(self.totals("rb.snap.board_size"), {("lt10", "cards"): 1, ("lt10", "items"): 1, ("lt100", "talk"): 1})
        self.assertEqual(self.totals("rb.snap.features_on")[("team", "off")], 1)
        self.assertEqual(sum(self.totals("rb.snap.version").values()), 1)
        first_day = board_stats.today()
        with mock.patch.object(board_stats, "today", return_value="2099-01-02"):
            self.take()
            self.assertEqual(self.totals("rb.snap.cards_by_state"), {("running",): 1})
        self.assertNotEqual(first_day, "2099-01-02")

    def test_a_small_team_writes_no_team_lines(self):
        member = {"presence": "online", "admin": True, "manager": False, "timeZone": "Europe/London"}
        self.take([member] * 4)
        for stat in ("rb.snap.team_presence", "rb.snap.team_roles", "rb.snap.team_timezones"):
            self.assertEqual(self.totals(stat), {}, stat)
        self.assertEqual(self.totals("rb.snap.features_on")[("team", "on")], 1)

    def test_a_team_of_five(self):
        member = {"presence": "away", "admin": False, "manager": False, "timeZone": "Europe/London"}
        self.take([member] * 4 + [dict(member, presence="online", admin=True, timeZone="Asia/Tokyo")])
        self.assertEqual(self.totals("rb.snap.team_presence"), {("away", "1-5"): 1, ("online", "1-5"): 1, ("idle", "none"): 1})
        self.assertEqual(self.totals("rb.snap.team_roles"), {("admins", "1-5"): 1, ("managers", "none"): 1, ("members", "1-5"): 1})
        self.assertEqual(self.totals("rb.snap.team_timezones"), {("2",): 1})

    def test_the_ranges_of_a_large_team(self):
        member = {"presence": "away", "admin": False, "manager": False}
        for count, size in ((5, "1-5"), (6, "6-20"), (20, "6-20"), (21, "more")):
            found = {attrs["presence"]: (n, attrs["size"]) for stat, n, attrs in board_stats.team_counts([member] * count) if stat == "rb.snap.team_presence"}
            self.assertEqual(found, {"away": (1, size), "online": (1, "none"), "idle": (1, "none")}, count)

    def test_a_colleagues_note_is_no_open_ask(self):
        self.ask("a", at="2020-01-01T00:00:00Z")
        self.ask("n", at="2020-01-01T00:00:00Z", askedBy="team", kind="team")
        self.take()
        self.assertEqual(self.totals("rb.snap.open_asks"), {("ge7d",): 1})

    def test_a_marker_that_cannot_be_written_leaves_nothing_counted(self):
        line = [("rb.snap.tabs", 1, {"size": "0"})]
        with mock.patch.object(board_stats, "snapshot_counts", return_value=line), mock.patch.object(Path, "touch", side_effect=OSError("full")):
            for _ in range(2):
                with self.assertRaises(OSError):
                    board_stats.snapshot(self.board_dir)
        self.assertEqual(self.totals("rb.snap.tabs"), {})

    def test_the_meters_are_on_only_with_a_recent_file(self):
        (self.board_dir / "meters").mkdir()
        meters = self.board_dir / "meters" / "a.json"
        meters.write_text(json.dumps({"at": "2020-01-01T00:00:00Z"}))
        self.take()
        meters.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat()}))
        with mock.patch.object(board_stats, "today", return_value="2099-01-02"):
            self.take()
            self.assertEqual(self.totals("rb.snap.features_on")[("meters", "on")], 1)
        self.assertEqual(self.totals("rb.snap.features_on")[("meters", "off")], 1)

    def test_a_failed_snapshot_leaves_no_marker(self):
        with mock.patch.object(board_stats, "snapshot_counts", side_effect=ValueError("no")):
            self.take()
        self.assertTrue(board_stats.snapshot_due(self.board_dir))


class Privacy(Page):
    def test_no_title_path_or_id_reaches_the_stats_folder(self):
        secret_title, secret_path, sid = "Zebra launch plan", "/home/ada/zebra/notes.txt", "0a1b2c3d-9999-8888-7777-666655554444"
        self.card("w1", 1, title=secret_title)
        self.ask("a", title=secret_title, blocks=[{"t": "code", "v": secret_path}])
        self.update("streams", "w1", archived=True, title=secret_title + " 2")
        self.put("meta", "board", title=secret_title)
        self.put("meta", "settings", explainWith=secret_path, quietHours={"zone": secret_path})
        self.put("pins", "p1", stream="w1", text=secret_path)
        self.post("/api/seen", {"sid": sid, "event": "prompt", "agent": "claude", "folder": secret_path, "session": secret_title})
        self.post("/api/seen", {"sid": sid, "event": "stop", "agent": "claude", "folder": secret_path})
        self.post("/api/areas", {"action": "add", "name": secret_title, "session": secret_title})
        link = mock.MagicMock()
        link.team.return_value = None
        with mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.project / "registry")}):
            board_server.take_snapshot(self.store, link)
        stored = "".join(path.read_text(encoding="utf-8", errors="replace") for path in (self.board_dir / board_stats.FOLDER).rglob("*") if path.is_file())
        self.assertIn("rb.model.turns", stored)
        self.assertIn("rb.snap.cards_by_state", stored)
        for secret in (secret_title, secret_path, sid, sid[:8], "zebra", "Zebra"):
            self.assertNotIn(secret, stored)


if __name__ == "__main__":
    unittest.main()
