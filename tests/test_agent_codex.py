"""The contract with Codex: what the board's core receives from Codex's hook payloads and rollout file, as documented
and built into tests/fixtures/codex/ (from the docs, not recorded: see the README there), what the hooks hand back to
Codex, and what is not available on Codex. Mirrors test_agent_claude.py. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import BoardTest

PLUGIN = Path(__file__).resolve().parent.parent
SKILL = PLUGIN / "skills" / "board"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "codex"
CLI = SKILL / "board.py"
HOOKS = SKILL / "board_hooks.py"
sys.path.insert(0, str(SKILL))
import agent  # noqa: E402
import agent_claude  # noqa: E402
import agent_codex  # noqa: E402
import board  # noqa: E402
import board_platform  # noqa: E402

SID = "019b2a6e-7c1d-7b52-9a40-3f2e8d1c5a77"
# The functions and names the core asks of an adapter (agent.current().<name> in the skill's .py files, and the
# hooks, doctor and init). Every adapter has each one (tests/test_agent_bob.py checks Bob's).
CONTRACT = ["NAME", "DISPLAY_NAME", "INSTALL_HINT", "REPLIES_THROUGH_HOOKS", "STOP_CONTINUES", "METERS_UNAVAILABLE", "in_session", "session_id",
            "resume_command",
            "project_dir", "plugin_option", "skills_folder", "river_board_folder", "settings_path", "project_settings_paths", "installs",
            "published_source", "hook_session", "turn_from_hook", "hook_output", "hooks_check", "cli_executable",
            "explain_executable", "explain_command", "explain_environment", "phone_push", "PUSH_TOOL",
            "background_commands", "stop_block", "resume_context", "typed_turn", "SHORT_NAME", "LETTERS", "DRIVE_COMMAND", "RUNS_FROM_CLONE", "BOARD_COMMAND", "FIRST_STEPS",
            "signed_in", "SIGN_IN_COMMAND", "SHELL_NAMES"]
# Asked of an adapter only where it has them (agent.py names them): SESSION_NAME and what goes with DRIVE_COMMAND, of an
# agent whose turns the board runs; the closed turn, of one that can explain in it; HOOKS_TRUST_HINT, of one whose replies come
# through the hooks; the status line and the plugin's install command, of Claude Code; the oldest version, and what an error says, of Bob.
ASKED_WHERE_PRESENT = {"context", "stop_failure", "error_words", "update_commands", "update_environment", "sign_in_ends", "SESSION_NAME", "MIN_VERSION", "drive_problem", "init_command", "hooks_missing", "conversation_file", "drive_client", "folder_place", "trust_target", "holds_the_home_folder", "folder_question", "FOLDER_TOO_WIDE", "handed_text", "is_river_board_plugin", "plugin_folder", "plugin_files", "PLUGIN_NAME", "PROCESS_NAME", "INSTALL_COMMAND", "version_in_files", "version_doubt", "UPDATE_HOW", "SESSION_VARIABLE", "HOOKS_TRUST_HINT", "CLOSED_COMMAND", "CLOSED_WITHOUT", "closed_mode", "closed_place", "closed_text", "STATUS_LINE_SCRIPT", "STATUS_LINE_COMMAND",
                       # of an agent that can have a phone helper (board_phone_helper.with_helpers)
                       "HELPER_LIST", "helper_start", "helper_cannot_run", "helper_was_stopped", "helper_take_away",
                       # of Claude Code, for the list on the start page
                       "sessions_now",
                       # of one whose sessions the board can restart (board_restart.py)
                       "installed_version", "session_now", "restart_session", "work_at_stop",
                       # of the others, which know their sessions by the command line only (board_found.py)
                       "is_session",
                       # of an agent that says how much of its limits is used, and of one whose files count its tokens (board_usage.py)
                       "LIMITS", "OPENS_LOGIN_PAGE", "usage_files", "usage_of",
                       # of one that keeps its conversations in files the board reads for the Chat's position Session (board_session.py)
                       "conversation_path", "conversation_parts"}


def fixture(name, project):
    """A documented payload with PROJECT replaced by the project folder and the transcript path made absolute."""
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8").replace("PROJECT", str(project)))
    data["transcript_path"] = str(FIXTURES / data["transcript_path"])
    return data


def without_agent_variables():
    """os.environ without the variables that pick an agent, for a test that sets its own."""
    return {key: value for key, value in os.environ.items()
            if key not in ("RIVER_BOARD_AGENT", "CODEX_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "BOB_SESSION", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID")}


class ContractTest(unittest.TestCase):
    def test_every_adapter_has_every_name_the_core_asks_for(self):
        """The names are read from the skill's files, so one added for a single agent shows here."""
        asked = set()
        for path in SKILL.glob("*.py"):
            asked |= set(re.findall(r"\b(?:adapter|agent\.current\(\))\.([A-Za-z]\w*)", path.read_text(encoding="utf-8")))
        asked = {name for name in asked if not name.startswith("DRIVE_") or name == "DRIVE_COMMAND"} - ASKED_WHERE_PRESENT
        self.assertEqual(asked - set(CONTRACT), set())
        for adapter in agent.AGENTS.values():
            self.assertEqual([name for name in CONTRACT if not hasattr(adapter, name)], [], adapter.NAME)

    def test_no_adapter_has_a_name_twice(self):
        """Two changes that each add a function of the same name join without a word, and the later one takes the place of the other."""
        for path in SKILL.glob("agent*.py"):
            names = re.findall(r"^(?:def|class) (\w+)", path.read_text(encoding="utf-8"), re.M)
            self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [], path.name)

    def test_both_adapters_have_the_whole_contract(self):
        for adapter in (agent_claude, agent_codex):
            self.assertEqual([name for name in CONTRACT if not hasattr(adapter, name)], [], adapter.NAME)

    def test_what_codex_does_not_have_is_said_not_crashed_on(self):
        self.assertEqual(agent_codex.installs(Path("/")), [])
        self.assertIsNone(agent_codex.published_source("cc-plugins"))
        self.assertEqual(agent_codex.plugin_option("check_updates"), "")
        self.assertIsNone(agent_codex.project_dir())
        # The skill's "Phone push" needs a push tool: Claude Code has one, Codex none.
        self.assertEqual((agent_claude.PUSH_TOOL, agent_codex.PUSH_TOOL), ("PushNotification", None))
        self.assertIn("not available on Codex", agent_codex.METERS_UNAVAILABLE)
        self.assertIsNone(agent_claude.METERS_UNAVAILABLE)


class StopHookContractTest(unittest.TestCase):
    def test_the_core_receives_the_session_its_folder_and_the_last_turn(self):
        project = Path(tempfile.mkdtemp(prefix="board-codex-"))
        hook = fixture("stop_hook.json", project)
        self.assertEqual(agent_codex.hook_session(hook), (SID, project))
        # The turn with the hook's turn_id: its agent messages only, not the earlier turn's, not the response items.
        self.assertEqual(agent_codex.turn_from_hook(hook), ("2026-12-15T10:05:00.600Z", "Running the check now." + agent_claude.BETWEEN_MESSAGES + "The check is green."))

    def test_a_turn_of_codex_0180_that_the_stop_hook_continued_is_whole(self):
        """The board keeps one text for a turn's start, so the second Stop has to give the first answer too."""
        hook = dict(fixture("stop_hook.json", Path("/")), transcript_path=str(FIXTURES / "rollout_0180.jsonl"), last_assistant_message="The tests are green too.", stop_hook_active=True)
        self.assertEqual(agent_codex.turn_from_hook(hook), ("2026-12-24T10:30:07.500Z", agent_claude.BETWEEN_MESSAGES.join(["Running the check now.", "The check is green.", "The tests are green too."])))

    def test_the_last_message_alone_when_the_rollout_cannot_be_read(self):
        hook = fixture("stop_hook.json", Path("/"))
        for path in [str(FIXTURES / "missing.jsonl"), None, str(FIXTURES / "rollout.jsonl.zst")]:
            self.assertEqual(agent_codex.turn_from_hook(dict(hook, transcript_path=path)), (None, "The check is green."))
        self.assertEqual(agent_codex.turn_from_hook(dict(hook, transcript_path=None, last_assistant_message=None)), (None, ""))

    def test_a_rollout_of_another_turn_gives_only_the_hooks_message(self):
        hook = dict(fixture("stop_hook.json", Path("/")), turn_id="turn-9")
        self.assertEqual(agent_codex.turn_from_hook(hook), (None, "The check is green."))


class HookOutputContractTest(unittest.TestCase):
    """The shapes the hooks print, as the generated output schemas give them."""

    def test_the_documented_shapes(self):
        self.assertEqual(json.loads(agent_codex.hook_output("start", "status")),
                         {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "status"}})
        self.assertEqual(json.loads(agent_codex.hook_output("prompt", "replies")),
                         {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "replies"}})
        self.assertEqual(json.loads(agent_codex.hook_output("stop", "replies")), {"decision": "block", "reason": "replies"})
        self.assertEqual([agent_codex.hook_output(event, "") for event in ("start", "prompt", "stop")], ["", "", ""])
        self.assertEqual([agent_claude.hook_output(event, "x") for event in ("start", "prompt", "stop")], ["", "", ""])


class AgentChoiceTest(unittest.TestCase):
    def current(self, **variables):
        said = io.StringIO()
        with mock.patch.dict(os.environ, dict(without_agent_variables(), **variables), clear=True), \
                mock.patch.object(agent, "warned", False), mock.patch.object(agent, "nearest", []), contextlib.redirect_stderr(said):
            return agent.current(), said.getvalue()

    def test_codex_by_name(self):
        self.assertEqual(self.current(RIVER_BOARD_AGENT="codex"), (agent_codex, ""))
        self.assertEqual(self.current(RIVER_BOARD_AGENT="Codex"), (agent_codex, ""))

    def test_a_codex_shell_is_codex_and_any_other_is_claude(self):
        self.assertEqual(self.current(CODEX_SESSION_ID=SID), (agent_codex, ""))
        self.assertEqual(self.current(CODEX_THREAD_ID=SID), (agent_codex, ""))
        self.assertEqual(self.current(), (agent_claude, ""))
        self.assertEqual(self.current(CODEX_SESSION_ID=SID, RIVER_BOARD_AGENT="claude"), (agent_claude, ""))

    def test_both_agents_variables_go_to_the_nearest_agent_process(self):
        """Codex started from a Claude Code shell, or the reverse: the shell has both agents' variables."""
        both = {"CODEX_THREAD_ID": SID, "CLAUDE_CODE_SESSION_ID": "d7141425-45a8-43a5-a8ac-ca21cb4db7d7"}
        for nearest, expected in (("codex", agent_codex), ("claude", agent_claude), (None, agent_claude)):
            with mock.patch.object(board_platform, "nearest_ancestor", return_value=(nearest, "")):
                self.assertEqual(self.current(**both), (expected, ""), nearest)
        with mock.patch.object(board_platform, "nearest_ancestor") as walk:
            self.assertEqual(self.current(CODEX_THREAD_ID=SID), (agent_codex, ""))
            walk.assert_not_called()

    def test_the_process_walk_stops_at_the_nearest_agent(self):
        chain = {500: (400, "zsh", "-zsh"), 400: (300, "codex", "codex resume"), 300: (200, "claude", "claude --plugin-dir /p"), 200: (1, "login", "login")}
        with mock.patch.object(board_platform, "windows", return_value=False), mock.patch("os.getppid", return_value=500), \
                mock.patch.object(board_platform, "process_of", side_effect=chain.get):
            self.assertEqual(board_platform.nearest_ancestor({"claude", "codex"}), ("codex", "codex resume"))
            self.assertEqual(board_platform.nearest_ancestor({"claude"}), ("claude", "claude --plugin-dir /p"))
            self.assertEqual(board_platform.nearest_ancestor({"gemini"}), (None, ""))

    def test_an_unknown_name_warns_once_and_uses_claude(self):
        chosen, said = self.current(RIVER_BOARD_AGENT="gemini")
        self.assertEqual(chosen, agent_claude)
        self.assertEqual(said, "river-board: RIVER_BOARD_AGENT is 'gemini', which river-board does not know (it knows antigravity, bob, claude, codex). Using claude.\n")


class SessionIdContractTest(unittest.TestCase):
    def test_a_line_codex_writes_carries_the_session_id_from_the_shell(self):
        line = {"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "a", "who": "claude", "text": "hi"}}
        with mock.patch.dict(os.environ, dict(without_agent_variables(), CODEX_SESSION_ID=SID), clear=True):
            [stamped] = board.stamp_session([line])
        self.assertEqual(stamped["data"]["sid"], SID)


class PackagingTest(unittest.TestCase):
    def test_the_codex_skill_is_the_generated_one(self):
        """codex/skills/river-board/SKILL.md is what codex/make_skill.py makes of the Claude Code skill: run it after a
        change to skills/board/SKILL.md or codex/skill_preface.md."""
        sys.path.insert(0, str(PLUGIN / "codex"))
        import make_skill
        expected = make_skill.skill_text(make_skill.SOURCE.read_text(encoding="utf-8"), make_skill.PREFACE.read_text(encoding="utf-8"))
        self.assertEqual(make_skill.TARGET.read_text(encoding="utf-8"), expected)

    def test_the_skill_changes_only_names(self):
        """Taking the preface out and the renames back gives the Claude Code text, line for line, without the sections
        Codex skips."""
        sys.path.insert(0, str(PLUGIN / "codex"))
        import make_skill
        source = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for title in make_skill.LEFT_OUT:
            self.assertIn("\n## " + title + "\n", source)
        source = make_skill.without_sections(source, make_skill.LEFT_OUT)
        source = source.replace(next(line for line in source.splitlines(True) if line.startswith("argument-hint: ")), "", 1)  # Claude Code's key only
        made = (PLUGIN / "codex" / "skills" / "river-board" / "SKILL.md").read_text(encoding="utf-8")
        preface = (PLUGIN / "codex" / "skill_preface.md").read_text(encoding="utf-8")
        self.assertEqual(made.count("\n"), source.count("\n") + preface.count("\n"))
        self.assertIn("name: river-board\n", made)
        self.assertNotIn("Claude", made.replace(preface, "").replace("claude.ai", ""))
        self.assertIn('"who": "claude"', preface)

    def test_the_hooks_example_is_what_init_writes(self):
        example = json.loads((PLUGIN / "codex" / "hooks.json").read_text())
        made = agent_codex.hooks_with_ours({"description": example["description"]}, "RIVER_BOARD_PLUGIN/skills/board/board_hooks.py")
        self.assertEqual(example, made)

    def test_init_keeps_other_hooks_and_replaces_its_own(self):
        theirs = {"type": "command", "command": "echo mine"}
        config = {"hooks": {"Stop": [{"hooks": [theirs]}], "PreToolUse": [{"matcher": "Bash", "hooks": [theirs]}]}}
        once = agent_codex.hooks_with_ours(config, "/old/board_hooks.py")
        twice = agent_codex.hooks_with_ours(once, "/new/board_hooks.py")
        self.assertEqual(twice["hooks"]["Stop"][0], {"hooks": [theirs]})
        self.assertEqual(len(twice["hooks"]["Stop"]), 2)
        self.assertIn("/new/board_hooks.py", json.dumps(twice))
        self.assertNotIn("/old/board_hooks.py", json.dumps(twice))
        self.assertEqual(agent_codex.hooks_without_ours(twice), config)


class StatusOnCodexTest(BoardTest):
    def test_board_py_status_runs_as_codex(self):
        environment = dict(without_agent_variables(), RIVER_BOARD_AGENT="codex", PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "status"], capture_output=True, text=True, timeout=60, env=environment)
        self.adopt_server()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("Board '', session codex: 0 open cards"), done.stdout)

    def test_meters_setup_says_it_is_not_available(self):
        home = Path(tempfile.mkdtemp(prefix="board-codex-home-"))
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        environment = dict(without_agent_variables(), RIVER_BOARD_AGENT="codex", HOME=str(home), PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, str(CLI), "meters-setup", "--yes"], capture_output=True, text=True, timeout=30, env=environment, cwd=str(home))
        self.assertEqual((done.returncode, done.stderr.strip()), (1, agent_codex.METERS_UNAVAILABLE))
        self.assertEqual(list(home.iterdir()), [])


class CodexHooksTest(BoardTest):
    """The documented hook payloads through board_hooks.py with --agent codex, as Codex's hooks.json runs it, against a
    temporary board with its server running."""

    def run_hook(self, event, hook):
        environment = dict(without_agent_variables(), PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, str(HOOKS), event, "--agent", "codex"], input=json.dumps(hook), capture_output=True,
                              text=True, timeout=20, cwd=str(self.project), env=environment)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout) if done.stdout.strip() else None

    def seed(self):
        """A card of the session codex with a reply waiting, and a line this Codex session wrote during the
        rollout's second turn."""
        start = datetime(2026, 12, 15, 10, 5, 3, tzinfo=timezone.utc)
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "Check", "state": "you", "no": 1, "owner": "codex"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "w1", "kind": "ask", "title": "Ship it?", "status": "answered",
                                                                              "askedBy": "claude", "reply": "Yes, ship it.", "repliedAt": "2026-12-15T10:06:00Z"}},
                   {"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "w1", "who": "claude", "kind": "update", "text": "Checking.",
                                                                              "at": "2026-12-15T10:05:03Z", "sid": SID, "sidAt": start.isoformat().replace("+00:00", "Z")}})

    def test_the_turn_is_kept_and_the_waiting_reply_comes_back_as_the_next_prompt(self):
        self.start_server()
        self.seed()
        answer = self.run_hook("stop", fixture("stop_hook.json", self.project))
        # Codex continues the session with the reply as the next prompt.
        self.assertEqual(answer["decision"], "block")
        self.assertIn('"reply": "Yes, ship it."', answer["reason"])
        self.assertTrue(answer["reason"].startswith("river-board: something waits on the board for session codex."))
        [turn] = self.call("GET", "/api/turns?stream=w1")[1]["turns"]
        self.assertEqual((turn["sid"], turn["start"], turn["text"], turn["lines"]),
                         (SID, "2026-12-15T10:05:00Z", "Running the check now." + agent_claude.BETWEEN_MESSAGES + "The check is green.", ["t1"]))
        # A turn that was already continued by the Stop hook is not continued again.
        self.assertIsNone(self.run_hook("stop", dict(fixture("stop_hook.json", self.project), stop_hook_active=True)))

    def test_a_prompt_and_a_session_start_hand_the_board_over(self):
        self.start_server()
        self.seed()
        answer = self.run_hook("prompt", fixture("user_prompt_submit.json", self.project))
        context = answer["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "UserPromptSubmit")
        self.assertIn('"item": "i1"', context["additionalContext"])
        started = self.run_hook("start", fixture("session_start.json", self.project))["hookSpecificOutput"]
        self.assertEqual(started["hookEventName"], "SessionStart")
        self.assertIn("The board's scripts folder is " + str(SKILL), started["additionalContext"])
        self.assertIn("Board '', session codex: 1 open cards", started["additionalContext"])
        self.assertIn('"reply": "Yes, ship it."', started["additionalContext"])
        # Once the reply is read (seenAt stamped), nothing waits and the hooks print nothing.
        self.write({"op": "update", "collection": "items", "doc_id": "i1", "data": {"seenAt": "2026-12-15T10:07:00Z"}})
        self.assertIsNone(self.run_hook("prompt", fixture("user_prompt_submit.json", self.project)))
        self.assertIsNone(self.run_hook("stop", fixture("stop_hook.json", self.project)))
        seen = json.loads((self.project / ".claude" / "board" / "hooks_seen.json").read_text())[SID]
        self.assertEqual((seen["agent"], sorted(key for key in seen if key != "agent")), ("codex", ["prompt", "start", "stop"]))

    def test_a_session_start_with_no_server_says_how_to_start_it(self):
        process = self.start_server()
        process.terminate()
        process.wait()
        context = self.run_hook("start", fixture("session_start.json", self.project))["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(context, "river-board: this folder has a board, but its server is not running. Run: python3 " + str(CLI) + " start")
        self.assertIsNone(self.run_hook("prompt", fixture("user_prompt_submit.json", self.project)))

    def test_an_open_reply_continues_the_session_once(self):
        """A reply the session leaves open blocks the Stop hook once, not at every turn; a new reply blocks again, and
        one the prompt hook already handed does not."""
        self.start_server()
        self.seed()
        stop = fixture("stop_hook.json", self.project)
        self.assertEqual(self.run_hook("stop", stop)["decision"], "block")
        self.assertIsNone(self.run_hook("stop", stop))
        self.write({"op": "set", "collection": "items", "doc_id": "i2", "data": {"stream": "w1", "kind": "ask", "title": "And docs?", "status": "answered",
                                                                              "askedBy": "claude", "reply": "Docs too.", "repliedAt": "2026-12-15T10:08:00Z"}})
        answer = self.run_hook("stop", stop)
        self.assertEqual(answer["decision"], "block")
        self.assertIn('"reply": "Docs too."', answer["reason"])
        self.write({"op": "set", "collection": "items", "doc_id": "i3", "data": {"stream": "w1", "kind": "ask", "title": "Tag it?", "status": "answered",
                                                                              "askedBy": "claude", "reply": "Tag it.", "repliedAt": "2026-12-15T10:09:00Z"}})
        self.assertIsNotNone(self.run_hook("prompt", fixture("user_prompt_submit.json", self.project)))
        self.assertIsNone(self.run_hook("stop", stop))
        board_dir = self.project / ".claude" / "board"
        self.assertEqual(len(json.loads((board_dir / "hooks_handed.json").read_text())[SID]), 3)
        self.assertIn("hooks_handed.json", (board_dir / ".gitignore").read_text().splitlines())

    def test_a_mirror_request_closes_once_the_codex_skill_answers_it(self):
        (self.project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": "Test", "session": "codex"}))
        self.start_server()
        self.write({"op": "set", "collection": "meta", "doc_id": "mirror", "data": {"wanted": True, "wantedAt": "2026-12-15T10:06:00Z"}})
        stop = fixture("stop_hook.json", self.project)
        self.assertIn("The mirror is requested.", self.run_hook("stop", stop)["reason"])
        # What the Codex skill says to write: handledWanted equal to wanted closes the request.
        skill = (PLUGIN / "codex" / "skills" / "river-board" / "SKILL.md").read_text()
        self.assertIn("`handledWanted` equal to `wanted`, `handledAt` now and `error`\n  `the read-only copy needs Claude Code`", skill)
        self.write({"op": "set", "collection": "meta", "doc_id": "mirror", "data": {"wanted": True, "wantedAt": "2026-12-15T10:06:00Z", "state": "off",
                                                                                 "handledWanted": True, "handledAt": "2026-12-15T10:07:00Z",
                                                                                 "error": "the read-only copy needs Claude Code"}})
        self.assertIsNone(self.run_hook("prompt", fixture("user_prompt_submit.json", self.project)))

    def test_claude_codes_hooks_stay_claudes_in_a_codex_shell(self):
        """Claude Code started from a Codex shell: its hooks inherit CODEX_THREAD_ID. hooks.json's --agent claude keeps
        them Claude Code's, so the Stop hook continues nothing; without it they would act as Codex's."""
        self.start_server()
        self.seed()
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        environment = dict(without_agent_variables(), PYTHONDONTWRITEBYTECODE="1", CLAUDE_PLUGIN_ROOT=str(PLUGIN), CODEX_THREAD_ID=SID)
        for name, command in (("session_start.json", hooks["SessionStart"][1]["hooks"][0]["command"]), ("stop_hook.json", hooks["Stop"][0]["hooks"][0]["command"])):
            done = subprocess.run(["sh", "-c", command], input=json.dumps(fixture(name, self.project)), capture_output=True,
                                  text=True, timeout=20, cwd=str(self.project), env=environment)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""), name)
        without = subprocess.run([sys.executable, str(HOOKS), "stop"], input=json.dumps(fixture("stop_hook.json", self.project)), capture_output=True,
                                 text=True, timeout=20, cwd=str(self.project), env=environment)
        self.assertEqual(json.loads(without.stdout)["decision"], "block")

    def test_claude_codes_hooks_print_nothing(self):
        self.start_server()
        self.seed()
        environment = dict(without_agent_variables(), PYTHONDONTWRITEBYTECODE="1")
        for event, name in (("start", "session_start.json"), ("prompt", "user_prompt_submit.json"), ("stop", "stop_hook.json")):
            done = subprocess.run([sys.executable, str(HOOKS), event], input=json.dumps(fixture(name, self.project)), capture_output=True,
                                  text=True, timeout=20, cwd=str(self.project), env=environment)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""), event)


if __name__ == "__main__":
    unittest.main()
