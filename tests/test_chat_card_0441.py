"""Tests for the chat reminder (0.44.1): at the end of a turn that answered a message the person typed and wrote no
transcript line on the board, the Stop hook keeps a Claude Code conversation working once, so it puts the exchange on
its card. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p "test_chat_card_0441.py"

Every conversation id here is made up. No test reads the real registry of boards: BoardTest sets RIVER_BOARD_HOME.
"""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from test_board import SKILL
from test_sessions import ALPHA_ID, OTHER_ID
from test_turns import iso as turn_iso, lines_of, prompt, said, text, transcript
from test_wave2_0410 import HookTestBase

sys.path.insert(0, str(SKILL))
import agent_bob  # noqa: E402
import agent_claude  # noqa: E402
import agent_codex  # noqa: E402
import board_hooks  # noqa: E402


class TypedTurnTest(unittest.TestCase):
    """typed_turn reads the origin of the prompt that started the last turn."""

    def hook_with(self, records, folder):
        path = folder / "transcript.jsonl"
        path.write_text("\n".join(lines_of(records)) + "\n")
        return {"transcript_path": str(path)}

    def setUp(self):
        self.folder_object = tempfile.TemporaryDirectory()
        self.folder = Path(self.folder_object.name)

    def tearDown(self):
        self.folder_object.cleanup()

    def test_a_typed_prompt_is_true(self):
        self.assertIs(agent_claude.typed_turn(self.hook_with(transcript(), self.folder)), True)

    def test_a_task_notification_is_false(self):
        records = transcript() + [prompt("2026-12-15T10:06:00.000Z", "<task-notification>done</task-notification>",
                                         origin={"kind": "task-notification"}),
                                  said("2026-12-15T10:06:01.000Z", text("The task finished."))]
        self.assertIs(agent_claude.typed_turn(self.hook_with(records, self.folder)), False)

    def test_a_prompt_without_origin_is_unknown(self):
        records = transcript() + [prompt("2026-12-15T10:06:00.000Z", "older Claude Code", origin=None)]
        self.assertIsNone(agent_claude.typed_turn(self.hook_with(records, self.folder)))

    def test_no_transcript_is_unknown(self):
        self.assertIsNone(agent_claude.typed_turn({"transcript_path": str(self.folder / "missing.jsonl")}))
        self.assertIsNone(agent_claude.typed_turn({}))

    def test_codex_and_bob_never_know(self):
        hook = self.hook_with(transcript(), self.folder)
        self.assertIsNone(agent_codex.typed_turn(hook))
        self.assertIsNone(agent_bob.typed_turn(hook))


class ChatCheckTest(HookTestBase):
    """The Stop hook reminds a conversation on the board once when a typed turn wrote no line."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test"}})
        self.turn_start = datetime.now(timezone.utc) - timedelta(minutes=2)

    def typed_stop(self, sid=ALPHA_ID, active=False):
        hook = self.stop_input(sid, self.project, start=self.turn_start)
        hook["stop_hook_active"] = active
        return hook

    def notified_stop(self, sid=ALPHA_ID):
        """A Stop input whose last turn a task notification started (a waiter's end)."""
        at = turn_iso(self.turn_start)
        records = transcript() + [prompt(at, "<task-notification>done</task-notification>", origin={"kind": "task-notification"}),
                                  said(at, text("Read the reply."))]
        path = self.project / ("transcript-n-" + sid[:8] + ".jsonl")
        path.write_text("\n".join(lines_of(records)) + "\n")
        return {"session_id": sid, "transcript_path": str(path), "cwd": str(self.project), "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": "Read the reply."}

    def block_reason(self, output):
        self.assertNotEqual(output, "", "the Stop hook did not block")
        answer = json.loads(output)
        self.assertEqual(answer["decision"], "block")
        return answer["reason"]

    def test_a_typed_turn_with_no_line_is_reminded(self):
        self.listened("home", ALPHA_ID)
        self.assertEqual(self.block_reason(self.in_process("stop", self.typed_stop(), self.project)), board_hooks.CHAT_REMINDER)

    def test_a_typed_turn_that_wrote_a_line_is_not(self):
        self.listened("home", ALPHA_ID)
        self.write(self.talk_line("t1", ALPHA_ID, datetime.now(timezone.utc) - timedelta(minutes=1)))
        self.assertEqual(self.in_process("stop", self.typed_stop(), self.project), "")

    def test_a_line_from_before_the_turn_does_not_count(self):
        self.listened("home", ALPHA_ID)
        self.write(self.talk_line("t0", ALPHA_ID, self.turn_start - timedelta(minutes=5)))
        self.assertEqual(self.block_reason(self.in_process("stop", self.typed_stop(), self.project)), board_hooks.CHAT_REMINDER)

    def test_a_turn_a_task_notification_started_is_not(self):
        self.listened("home", ALPHA_ID)
        self.assertEqual(self.in_process("stop", self.notified_stop(), self.project), "")

    def test_once_per_turn(self):
        self.listened("home", ALPHA_ID)
        self.assertEqual(self.in_process("stop", self.typed_stop(active=True), self.project), "")

    def test_a_conversation_not_on_the_board_is_not(self):
        self.listened("home", OTHER_ID)
        self.assertEqual(self.in_process("stop", self.typed_stop(), self.project), "")

    def test_a_typed_turn_with_no_text_is_not(self):
        """No text means no /api/turn and no answer from the server: nothing says the turn wrote no line."""
        self.listened("home", ALPHA_ID)
        at = turn_iso(self.turn_start)
        path = self.project / "transcript-silent.jsonl"
        path.write_text("\n".join(lines_of(transcript() + [prompt(at, "run it")])) + "\n")
        hook = {"session_id": ALPHA_ID, "transcript_path": str(path), "cwd": str(self.project), "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": ""}
        self.assertEqual(self.in_process("stop", hook, self.project), "")

    def test_a_lost_waiter_is_told_first_and_its_continuation_is_not_reminded(self):
        self.listened("home", ALPHA_ID)
        hook = dict(self.typed_stop(), background_tasks=[])
        reason = self.block_reason(self.in_process("stop", hook, self.project))
        self.assertTrue(reason.startswith("river-board: your waiter for session home"), reason)
        self.assertEqual(self.in_process("stop", dict(hook, stop_hook_active=True), self.project), "")

    def test_codex_is_never_reminded(self):
        self.listened("home", ALPHA_ID)
        self.assertEqual(board_hooks.chat_check(agent_codex, self.typed_stop(), ALPHA_ID, self.project, False), "")

    def test_the_hook_prints_the_block_line(self):
        self.listened("home", ALPHA_ID)
        done = self.run_hook("stop", self.typed_stop(), self.project)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(json.loads(done.stdout)["reason"], board_hooks.CHAT_REMINDER)


if __name__ == "__main__":
    unittest.main()
