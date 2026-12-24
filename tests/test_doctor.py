"""Tests for `board.py doctor` (board_doctor.py), the hook sightings the board's server keeps for it, the page's
/api/doctor route, and `board.py init` (board_init.py). Every config is written under a temporary HOME; fake `claude`
and `codex` commands on PATH stand in for the agents. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import BoardTest, wait_until

PLUGIN = Path(__file__).resolve().parent.parent
SKILL = PLUGIN / "skills" / "board"
CLI = SKILL / "board.py"
sys.path.insert(0, str(SKILL))
import agent_claude  # noqa: E402
import agent_codex  # noqa: E402
import board_doctor  # noqa: E402
import board_platform  # noqa: E402
import board_init  # noqa: E402

SID = "d7141425-45a8-43a5-a8ac-ca21cb4db7d7"
CODEX_SID = "019b2a6e-7c1d-7b52-9a40-3f2e8d1c5a77"
AGENT_VARIABLES = ("RIVER_BOARD_AGENT", "CODEX_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_HOME", "CLAUDE_PROJECT_DIR",
                   "CLAUDE_CODE_PLUGIN_DIRS")


def temporary(test, prefix):
    folder = Path(tempfile.mkdtemp(prefix=prefix))
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    return folder


def fake_commands(test, *names):
    """A folder with a fake command per name that prints a version, for PATH."""
    folder = temporary(test, "board-fakebin-")
    for name in names:
        (folder / name).write_text("#!/bin/sh\necho '9.9.9 (fake " + name + ")'\n")
        (folder / name).chmod(0o755)
    return folder


def claude_install(home, project):
    """A user install of river-board in Claude Code's list of installed plugins."""
    folder = home / ".claude" / "plugins"
    folder.mkdir(parents=True)
    (folder / "installed_plugins.json").write_text(json.dumps({"plugins": {"river-board@cc-plugins": [{"scope": "user", "version": "0.31.0"}]}}))


def codex_install(home):
    """river-board's hooks in Codex's hooks file and its skill linked, as init writes them."""
    (home / ".codex").mkdir()
    (home / ".codex" / "hooks.json").write_text(json.dumps(agent_codex.hooks_with_ours({}, board_doctor.HOOKS_SCRIPT)))
    (home / ".agents" / "skills").mkdir(parents=True)
    (home / ".agents" / "skills" / "river-board").symlink_to(board_init.CODEX_SKILL)


def by_check(lines):
    return {line["check"]: line for line in lines}


class DoctorLinesTest(unittest.TestCase):
    """Each line, ok and problem, from board_doctor.report with a temporary HOME and PATH."""

    def setUp(self):
        self.home, self.project = temporary(self, "board-home-"), temporary(self, "board-project-")
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(fake_commands(self))})
        environment.start()
        self.addCleanup(environment.stop)
        for name in AGENT_VARIABLES:
            os.environ.pop(name, None)
        self.now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    def report(self, adapter, answer=None, seen=None, session="home", sid="", has_board=True):
        return by_check(board_doctor.report(adapter, self.project, has_board, answer, seen or {}, session, sid, "0.31.0", self.now))

    def test_agent_found_and_not(self):
        os.environ["PATH"] = str(fake_commands(self, "claude"))
        line = self.report(agent_claude)["agent"]
        self.assertEqual((line["state"], line["detail"]), ("ok", "Claude Code 9.9.9 (fake claude) at " + os.environ["PATH"] + "/claude"))
        line = self.report(agent_codex)["agent"]
        self.assertEqual((line["state"], line["fix"]), ("problem", agent_codex.INSTALL_HINT))

    def test_hooks_installed_and_not(self):
        self.assertEqual(self.report(agent_claude)["hooks"]["state"], "problem")
        self.assertIn(agent_claude.INSTALL_COMMAND, self.report(agent_claude)["hooks"]["fix"])
        self.assertEqual(self.report(agent_codex)["hooks"]["state"], "problem")
        self.assertIn("init --agent codex --yes", self.report(agent_codex)["hooks"]["fix"])
        claude_install(self.home, self.project)
        codex_install(self.home)
        self.assertEqual(self.report(agent_claude)["hooks"]["detail"], "river-board 0.31.0 from cc-plugins (user scope)")
        self.assertEqual(self.report(agent_codex)["hooks"]["state"], "ok")

    def test_codex_hooks_of_another_copy_are_a_problem(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "hooks.json").write_text(json.dumps(agent_codex.hooks_with_ours({}, "/elsewhere/board_hooks.py")))
        (self.home / ".agents" / "skills").mkdir(parents=True)
        (self.home / ".agents" / "skills" / "river-board").symlink_to(board_init.CODEX_SKILL)
        line = self.report(agent_codex)["hooks"]
        self.assertEqual((line["state"], line["detail"]), ("problem", "the hooks in " + str(self.home / ".codex" / "hooks.json") + " run another copy of river-board"))

    def test_hooks_seen_for_this_session_and_not(self):
        seen = {SID: {"agent": "claude", "start": "2026-12-17T11:00:00Z"}}
        lines = self.report(agent_claude, seen=seen, sid=SID)
        self.assertEqual((lines["start"]["state"], lines["start"]["detail"]), ("ok", "seen for this session at 2026-12-17T11:00:00Z"))
        self.assertEqual((lines["stop"]["state"], lines["stop"]["detail"]), ("info", "not yet (first turn)"))
        lines = self.report(agent_claude, sid=SID)
        self.assertEqual((lines["stop"]["state"], lines["stop"]["detail"]), ("problem", "not seen for this session (" + SID + ")"))
        self.assertIn("/reload-plugins", lines["start"]["fix"])
        self.assertIn("/hooks", self.report(agent_codex, sid=SID)["stop"]["fix"])

    def test_a_session_that_started_before_the_server_has_its_start_line_ok(self):
        seen = {SID: {"agent": "claude", "stop": "2026-12-17T11:00:00Z"}}
        line = self.report(agent_claude, seen=seen, sid=SID)["start"]
        self.assertEqual((line["state"], line["detail"]),
                         ("ok", "this session started before the server saw it; its other hooks were seen (stop at 2026-12-17T11:00:00Z)"))
        self.assertEqual(self.report(agent_claude, seen=seen, sid="other")["start"]["state"], "problem")

    def test_a_first_turn_is_information_not_a_problem(self):
        seen = {CODEX_SID: {"agent": "codex", "start": "2026-12-17T11:00:00Z", "prompt": "2026-12-17T11:00:01Z"}}
        lines = self.report(agent_codex, seen=seen, sid=CODEX_SID)
        self.assertEqual([(lines[check]["state"], lines[check]["detail"]) for check in ("start", "stop")],
                         [("ok", "seen for this session at 2026-12-17T11:00:00Z"), ("info", "not yet (first turn)")])
        with mock.patch("sys.stdout"):
            self.assertEqual(board_doctor.print_report([lines["start"], lines["stop"]]), 0)

    def test_a_plugin_folder_loaded_for_the_session_counts_as_installed(self):
        os.environ["CLAUDE_CODE_PLUGIN_DIRS"] = "/nowhere" + os.pathsep + str(PLUGIN)
        line = self.report(agent_claude)["hooks"]
        self.assertEqual((line["state"], line["detail"]), ("ok", "river-board loaded from " + str(PLUGIN.resolve()) + " by CLAUDE_CODE_PLUGIN_DIRS"))
        del os.environ["CLAUDE_CODE_PLUGIN_DIRS"]
        with mock.patch.object(board_platform, "nearest_ancestor", return_value=("claude", "claude --plugin-dir " + str(PLUGIN.resolve()))):
            line = self.report(agent_claude)["hooks"]
        self.assertEqual((line["state"], line["detail"]), ("ok", "river-board loaded from " + str(PLUGIN.resolve()) + " by --plugin-dir"))
        with mock.patch.object(board_platform, "nearest_ancestor", return_value=("claude", "claude --plugin-dir /elsewhere")):
            self.assertEqual(self.report(agent_claude)["hooks"]["state"], "problem")

    def test_a_codex_skill_link_to_another_copy_is_a_problem_init_fixes(self):
        codex_install(self.home)
        other = temporary(self, "board-oldcopy-") / "codex" / "skills" / "river-board"
        other.mkdir(parents=True)
        shutil.copy(board_init.CODEX_SKILL / "SKILL.md", other / "SKILL.md")
        link = self.home / ".agents" / "skills" / "river-board"
        link.unlink()
        link.symlink_to(other)
        line = self.report(agent_codex)["hooks"]
        self.assertEqual((line["state"], line["detail"]), ("problem", "the skill " + str(link) + " links to another copy of river-board (" + str(other) + ")"))
        self.assertIn("init --agent codex --yes", line["fix"])

    def test_an_event_that_is_not_a_list_does_not_break_the_check(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": {"hooks": []}, "SessionStart": 5}}))
        line = self.report(agent_codex)["hooks"]
        self.assertEqual(line["state"], "problem")
        self.assertIn("SessionStart, UserPromptSubmit, Stop", line["detail"])

    def test_hooks_seen_lately_with_no_session_id(self):
        seen = {SID: {"start": "2026-12-17T11:00:00Z", "stop": "2026-12-15T11:00:00Z"}}
        lines = self.report(agent_claude, seen=seen)
        self.assertEqual((lines["start"]["state"], lines["start"]["detail"]), ("ok", "seen at 2026-12-17T11:00:00Z (session " + SID + ")"))
        self.assertEqual((lines["stop"]["state"], lines["stop"]["detail"]), ("problem", "last seen at 2026-12-15T11:00:00Z, more than a day ago"))
        self.assertEqual(self.report(agent_claude)["start"]["detail"], "never seen on this board")

    def test_the_page_check_counts_a_session_seen_at_end_of_turn_as_started(self):
        """The page asks with no session id. A session that started before the server only has an end of turn (or a
        prompt) seen: its start counts."""
        seen = {SID: {"agent": "claude", "stop": "2026-12-17T11:00:00Z"}}
        line = self.report(agent_claude, answer={"version": "0.31.0", "sessions": ["home"]}, seen=seen)["start"]
        self.assertEqual((line["state"], line["detail"]),
                         ("ok", "seen at 2026-12-17T11:00:00Z (session " + SID + ", a session that started before the server saw it (its end of turn was seen))"))
        # An end of turn more than a day old does not count.
        old = {SID: {"agent": "claude", "stop": "2026-12-15T11:00:00Z"}}
        self.assertEqual(self.report(agent_claude, seen=old)["start"]["state"], "problem")

    def test_starting_the_server_is_advised_only_when_it_does_not_answer(self):
        answering = self.report(agent_claude, answer={"version": "0.31.0", "sessions": []})["start"]
        self.assertEqual(answering["state"], "problem")
        self.assertNotIn(" start)", answering["fix"])
        self.assertTrue(answering["fix"].startswith("Start a new session in this project."))
        down = self.report(agent_claude)["start"]
        self.assertTrue(down["fix"].startswith("Start the board's server (python3 "), down["fix"])
        self.assertNotIn(" start)", self.report(agent_claude, answer={"version": "0.31.0"}, sid=SID)["stop"]["fix"])

    def test_a_waiter_heard_lately_is_between_replies(self):
        """The page's rule: heard less than a minute ago, ten while the session is busy (the ping's `busy`)."""
        answer = {"version": "0.31.0", "sessions": [], "heard": {"home": "2026-12-17T11:59:10Z"}}
        line = self.report(agent_claude, answer=answer)["waiter"]
        self.assertEqual((line["state"], line["detail"]),
                         ("info", "between replies: the waiter of session home was heard at 2026-12-17T11:59:10Z and restarts after each wake"))
        stale = self.report(agent_claude, answer=dict(answer, heard={"home": "2026-12-17T11:58:59Z"}))["waiter"]
        self.assertEqual(stale["state"], "problem")
        busy = self.report(agent_claude, answer=dict(answer, heard={"home": "2026-12-17T11:51:00Z"}, busy=["home"]))["waiter"]
        self.assertEqual(busy["state"], "info")
        other = self.report(agent_claude, answer=dict(answer, heard={"review": "2026-12-17T11:59:00Z"}))["waiter"]
        self.assertEqual(other["state"], "problem")

    def test_server_waiter_and_explain(self):
        answer = {"version": "0.31.0", "pages": 1, "sessions": ["home"]}
        lines = self.report(agent_claude, answer=answer)
        self.assertEqual([lines[check]["state"] for check in ("server", "waiter", "explain")], ["ok", "ok", "info"])
        with mock.patch("sys.stdout"):
            self.assertEqual(board_doctor.print_report([lines["explain"]]), 0)
        lines = self.report(agent_claude, answer=dict(answer, sessions=[]))
        self.assertEqual((lines["waiter"]["state"], lines["waiter"]["detail"]), ("problem", "no waiter listens for session home"))
        lines = self.report(agent_claude)
        self.assertEqual((lines["server"]["state"], lines["waiter"]["state"]), ("problem", "problem"))
        self.assertEqual(self.report(agent_codex)["waiter"]["state"], "n/a")
        os.environ["PATH"] = str(fake_commands(self, "claude"))
        self.assertEqual(self.report(agent_codex)["explain"]["state"], "ok")

    def test_no_board(self):
        lines = self.report(agent_claude, has_board=False)
        self.assertEqual(list(lines), ["agent", "hooks", "start", "stop", "server", "explain", "push"])
        self.assertEqual(lines["server"]["detail"], "no board in this folder or a parent")

    def test_phone_push_is_information_only(self):
        """Claude Code's "Push when Claude decides" (agentPushNotifEnabled): the project's local settings over its
        shared ones over the person's, then the value older versions left in ~/.claude.json. Never a problem."""
        line = self.report(agent_claude)["push"]
        self.assertEqual((line["state"], line["detail"]), ("info", "unknown (agentPushNotifEnabled is in no settings file here, so Claude Code uses the value saved to your account (/config shows it))"))
        (self.home / ".claude.json").write_text(json.dumps({"agentPushNotifEnabled": True}))
        self.assertEqual(self.report(agent_claude)["push"]["detail"], "on (agentPushNotifEnabled is true in " + str(self.home / ".claude.json") + ")")
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "settings.json").write_text(json.dumps({"agentPushNotifEnabled": False}))
        self.assertEqual(self.report(agent_claude)["push"]["detail"], "off (agentPushNotifEnabled is false in " + str(self.home / ".claude" / "settings.json") + ")")
        (self.project / ".claude").mkdir()
        (self.project / ".claude" / "settings.local.json").write_text(json.dumps({"agentPushNotifEnabled": True}))
        self.assertTrue(self.report(agent_claude)["push"]["detail"].startswith("on (agentPushNotifEnabled is true in " + str(self.project)))
        self.assertEqual((self.report(agent_codex)["push"]["state"], self.report(agent_codex)["push"]["detail"]), ("n/a", "not available on Codex"))
        with mock.patch("sys.stdout"):
            self.assertEqual(board_doctor.print_report([self.report(agent_claude)["push"]]), 0)

    def test_print_and_exit_code(self):
        ok = [board_doctor.line("agent", "ok", "fine"), board_doctor.line("waiter", "n/a", "not used")]
        with mock.patch("sys.stdout"):
            self.assertEqual(board_doctor.print_report(ok), 0)
            self.assertEqual(board_doctor.print_report(ok + [board_doctor.line("server", "problem", "down", "start it")]), 1)


class DoctorCommandTest(BoardTest):
    """board.py doctor and the server's side: sightings from the hooks, /api/doctor."""

    def setUp(self):
        super().setUp()
        self.home = temporary(self, "board-home-")
        self.bin = fake_commands(self, "claude")

    def environment(self, **extra):
        environment = {key: value for key, value in os.environ.items() if key not in AGENT_VARIABLES}
        environment.update(HOME=str(self.home), PATH=str(self.bin) + os.pathsep + "/bin:/usr/bin", PYTHONDONTWRITEBYTECODE="1", **extra)
        return environment

    def doctor(self, **extra):
        return self.doctor_with(**extra)

    def doctor_with(self, *args, **extra):
        return subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "doctor", *args], capture_output=True, text=True,
                              timeout=60, env=self.environment(**extra))

    def test_all_ok_exits_0_and_a_problem_exits_1(self):
        claude_install(self.home, self.project)
        self.start_server()
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        # The plugin's SessionStart command for board_hooks.py start, run through sh as Claude Code runs it.
        start_command = hooks["SessionStart"][1]["hooks"][0]["command"]
        done = subprocess.run(["sh", "-c", start_command], input=json.dumps({"session_id": SID, "cwd": str(self.project), "hook_event_name": "SessionStart"}),
                              capture_output=True, text=True, timeout=30, env=self.environment(CLAUDE_PLUGIN_ROOT=str(PLUGIN), CLAUDE_PROJECT_DIR=str(self.project)))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertEqual(self.call("POST", "/api/seen", {"sid": SID, "event": "stop", "agent": "claude"})[0], 200)
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.environment())
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: "home" in self.call("GET", "/api/ping")[1]["sessions"], 15))
        done = self.doctor(CLAUDE_CODE_SESSION_ID=SID)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        printed = done.stdout.splitlines()
        self.assertEqual(printed[0], "river-board doctor: Claude Code, " + str(self.project.resolve()))
        self.assertEqual([line.split()[0] for line in printed[1:]], ["ok"] * 7 + ["info"])
        self.assertIn("phone push", printed[8])
        self.assertIn("seen for this session at", printed[3])
        waiter.kill()
        waiter.wait()
        self.assertTrue(wait_until(lambda: "home" not in self.call("GET", "/api/ping")[1]["sessions"], 15))
        # A waiter gone a moment ago is restarting after a wake: information, not a problem.
        done = self.doctor(CLAUDE_CODE_SESSION_ID=SID)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("info waiter between replies: the waiter of session home was heard at", " ".join(done.stdout.split()))
        # The page's check (no session id) says the same.
        waiter_line = by_check(self.call("GET", "/api/doctor")[1]["lines"])["waiter"]
        self.assertEqual(waiter_line["state"], "info")

    def test_doctor_starts_no_server(self):
        done = self.doctor()
        self.assertEqual(done.returncode, 1)
        self.assertIn("not answering", done.stdout)
        self.assertFalse((self.project / ".claude" / "board" / "server.json").exists())

    def test_doctor_checks_the_agent_given(self):
        done = self.doctor_with("--agent", "codex", CLAUDE_CODE_SESSION_ID=SID)
        self.assertEqual(done.stdout.splitlines()[0], "river-board doctor: Codex, " + str(self.project.resolve()))
        self.assertIn("n/a     waiter", done.stdout)

    def test_the_sightings_file_is_kept_out_of_git(self):
        self.start_server()
        ignore = self.project / ".claude" / "board" / ".gitignore"
        ignore.write_text("team.json\n")
        for event in ("start", "prompt"):
            self.assertEqual(self.call("POST", "/api/seen", {"sid": SID, "event": event, "agent": "claude"})[0], 200)
        self.assertEqual(ignore.read_text(), "team.json\nhooks_seen.json\nsessions.json\n")

    def test_sightings_survive_a_restart_and_the_page_reads_them(self):
        process = self.start_server()
        self.assertEqual(self.call("POST", "/api/seen", {"sid": CODEX_SID, "event": "prompt", "agent": "codex"})[0], 200)
        self.assertEqual(self.call("POST", "/api/seen", {"sid": "x; rm", "event": "start"})[0], 400)
        self.assertEqual(self.call("POST", "/api/seen", {"sid": SID, "event": "other"})[0], 400)
        process.terminate()
        process.wait()
        self.start_server()
        status, report = self.call("GET", "/api/doctor")
        self.assertEqual(status, 200)
        self.assertEqual([line["check"] for line in report["lines"]], ["agent", "hooks", "start", "stop", "server", "waiter", "explain", "push"])
        [session] = report["sessions"]
        self.assertEqual((session["sid"], session["agent"], session["start"], session["stop"]), (CODEX_SID, "codex", None, None))
        self.assertRegex(session["prompt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(self.call("GET", "/api/doctor", token="wrong")[0], 403)

    def test_a_turn_counts_as_the_end_of_turn_hook(self):
        self.start_server()
        self.call("POST", "/api/turn", {"sid": SID, "start": "2026-12-17T10:00:00Z", "text": "hi"})
        seen = json.loads((self.project / ".claude" / "board" / "hooks_seen.json").read_text())
        self.assertEqual(sorted(seen[SID]), ["agent", "stop"])


class InitTest(unittest.TestCase):
    """board.py init in a temporary HOME, with fake agents on PATH."""

    def setUp(self):
        self.home, self.project = temporary(self, "board-home-"), temporary(self, "board-project-")

    def init(self, *args, commands=(), stdin="", cli=CLI):
        environment = {key: value for key, value in os.environ.items() if key not in AGENT_VARIABLES}
        environment.update(HOME=str(self.home), PATH=str(fake_commands(self, *commands)), PYTHONDONTWRITEBYTECODE="1",
                           RIVER_BOARD_HOME=str(temporary(self, "board-registry-")))
        return subprocess.run([sys.executable, str(cli), "--project", str(self.project), "init", *args], capture_output=True,
                              text=True, timeout=60, env=environment, input=stdin)

    def files(self):
        """Every file and link under HOME, with its bytes or its target."""
        found = {}
        for path in sorted(self.home.rglob("*")):
            if path.is_symlink():
                found[str(path.relative_to(self.home))] = "-> " + os.readlink(path)
            elif path.is_file():
                found[str(path.relative_to(self.home))] = path.read_bytes()
            else:
                found[str(path.relative_to(self.home)) + "/"] = None
        return found

    def test_nothing_installed(self):
        done = self.init()
        self.assertEqual(done.returncode, 1)
        self.assertTrue(done.stdout.startswith("No coding agent found on PATH: neither claude (Claude Code), codex (Codex), bob (IBM Bob) nor agy (Antigravity)."))
        self.assertEqual(self.files(), {})

    def test_claude_only_says_the_install_command_and_writes_nothing(self):
        done = self.init(commands=["claude"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Install it with: " + agent_claude.INSTALL_COMMAND, done.stdout)
        self.assertIn("doctor for Claude Code:", done.stdout)
        self.assertEqual(self.files(), {})

    def test_codexs_hooks_file_is_replaced_whole_and_a_link_stays_one(self):
        kept = self.home / "dotfiles.json"
        kept.write_text('{"hooks": {}}')
        kept.chmod(0o600)
        path = self.home / ".codex" / "hooks.json"
        path.parent.mkdir()
        path.symlink_to(kept)
        reader = open(kept)  # opened before: a file overwritten in place would change under it
        self.addCleanup(reader.close)
        self.assertEqual(self.init("--yes", commands=("codex",)).returncode, 0)
        self.assertIn("board_hooks.py", kept.read_text())
        self.assertEqual((reader.read(), path.is_symlink(), kept.stat().st_mode & 0o777), ('{"hooks": {}}', True, 0o600))
        with open(kept) as before:
            self.assertEqual(self.init("--undo", "--yes", commands=("codex",)).returncode, 0)
            self.assertIn("board_hooks.py", before.read())
        self.assertEqual((kept.read_text(), path.is_symlink()), ('{"hooks": {}}', True))

    def test_codex_only_shows_the_diff_writes_with_yes_and_undoes_to_nothing(self):
        shown = self.init(commands=["codex"])
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("+++ " + str(self.home / ".codex" / "hooks.json"), shown.stdout)
        self.assertIn("+ link " + str(self.home / ".agents" / "skills" / "river-board") + " -> " + str(board_init.CODEX_SKILL), shown.stdout)
        self.assertIn("Nothing changed. Run init --agent codex --yes", shown.stdout)
        self.assertEqual(self.files(), {})

        done = self.init("--yes", commands=["codex"])
        self.assertEqual(done.returncode, 0, done.stderr)
        hooks = json.loads((self.home / ".codex" / "hooks.json").read_text())
        self.assertEqual(sorted(hooks["hooks"]), ["SessionStart", "Stop", "UserPromptSubmit"])
        self.assertEqual(os.readlink(self.home / ".agents" / "skills" / "river-board"), str(board_init.CODEX_SKILL))
        self.assertIn("doctor for Codex:", done.stdout)
        self.assertRegex(done.stdout, r"ok +hooks installed +hooks in ")
        self.assertIn("in place already", self.init("--yes", commands=["codex"]).stdout)

        self.assertIn("Nothing changed. Run init --undo --yes", self.init("--undo", commands=["codex"]).stdout)
        undone = self.init("--undo", "--yes", commands=["codex"])
        self.assertEqual(undone.returncode, 0, undone.stderr)
        self.assertEqual(self.files(), {})

    def test_undo_puts_an_existing_hooks_file_back_byte_for_byte(self):
        (self.home / ".codex").mkdir()
        before = b'{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]},\n   "description": "mine"}\n'
        (self.home / ".codex" / "hooks.json").write_bytes(before)
        files = self.files()
        self.assertEqual(self.init("--agent", "codex", "--yes", commands=["codex", "claude"]).returncode, 0)
        self.assertNotEqual((self.home / ".codex" / "hooks.json").read_bytes(), before)
        self.assertEqual(json.loads((self.home / ".codex" / "hooks.json").read_text())["hooks"]["Stop"][0]["hooks"][0]["command"], "echo mine")
        self.assertEqual(self.init("--undo", "--yes").returncode, 0)
        self.assertEqual(self.files(), files)

    def test_undo_after_a_change_takes_out_only_our_hooks(self):
        self.assertEqual(self.init("--yes", commands=["codex"]).returncode, 0)
        path = self.home / ".codex" / "hooks.json"
        config = json.loads(path.read_text())
        config["hooks"]["PreToolUse"] = [{"hooks": [{"type": "command", "command": "echo added later"}]}]
        path.write_text(json.dumps(config))
        done = self.init("--undo", "--yes")
        self.assertIn("was changed since init", done.stdout)
        self.assertEqual(json.loads(path.read_text()), {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "echo added later"}]}]}})
        self.assertFalse((self.home / ".agents" / "skills" / "river-board").exists())

    def test_both_installed(self):
        asked = self.init(commands=["claude", "codex"])
        self.assertEqual(asked.returncode, 1)
        self.assertIn("Say which to connect with --agent claude, --agent codex, --agent bob, --agent antigravity or --agent all.", asked.stdout)
        done = self.init("--agent", "all", "--yes", commands=["claude", "codex"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Claude Code: the plugin system installs river-board", done.stdout)
        self.assertIn("doctor for Claude Code:", done.stdout)
        self.assertIn("doctor for Codex:", done.stdout)
        self.assertTrue((self.home / ".codex" / "hooks.json").is_file())

    def test_a_skill_folder_of_its_own_is_left_alone(self):
        (self.home / ".agents" / "skills" / "river-board").mkdir(parents=True)
        files = self.files()
        done = self.init("--yes", commands=["codex"])
        self.assertIn("exists and is not a link to river-board's skill", done.stdout)
        self.assertEqual(self.files(), files)

    def test_a_link_to_another_skill_is_left_alone(self):
        other = temporary(self, "board-otherskill-")
        (other / "SKILL.md").write_text("---\nname: something-else\n---\n")
        (self.home / ".agents" / "skills").mkdir(parents=True)
        (self.home / ".agents" / "skills" / "river-board").symlink_to(other)
        files = self.files()
        self.assertIn("exists and is not a link to river-board's skill", self.init("--yes", commands=["codex"]).stdout)
        self.assertEqual(self.files(), files)

    def test_a_link_to_another_copy_is_replaced_and_undo_puts_it_back(self):
        other = temporary(self, "board-oldcopy-") / "codex" / "skills" / "river-board"
        other.mkdir(parents=True)
        shutil.copy(board_init.CODEX_SKILL / "SKILL.md", other / "SKILL.md")
        link = self.home / ".agents" / "skills" / "river-board"
        link.parent.mkdir(parents=True)
        link.symlink_to(other)
        files = self.files()
        done = self.init("--yes", commands=["codex"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("- link " + str(link) + " -> " + str(other), done.stdout)
        self.assertEqual(os.readlink(link), str(board_init.CODEX_SKILL))
        self.assertEqual(self.init("--undo", "--yes").returncode, 0)
        self.assertEqual(self.files(), files)

    def test_init_from_a_moved_plugin_then_undo_puts_back_what_was_there_before_the_first(self):
        """The plugin moved (or Claude Code put a new version in its cache) between two init --yes: the second replaces
        the first's hooks and link, and undo still puts back the bytes from before the first."""
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "hooks.json").write_bytes(b'{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}\n')
        files = self.files()
        moved = temporary(self, "board-moved-") / "river-board"
        shutil.copytree(PLUGIN, moved, ignore=shutil.ignore_patterns(".git", "tests", "__pycache__"))
        self.assertEqual(self.init("--yes", commands=["codex"], cli=moved / "skills" / "board" / "board.py").returncode, 0)
        self.assertIn(str(moved), (self.home / ".codex" / "hooks.json").read_text())
        done = self.init("--yes", commands=["codex"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn(str(moved), (self.home / ".codex" / "hooks.json").read_text())
        self.assertEqual(os.readlink(self.home / ".agents" / "skills" / "river-board"), str(board_init.CODEX_SKILL))
        undone = self.init("--undo", "--yes")
        self.assertIn("back as it was before init", undone.stdout)
        self.assertEqual(self.files(), files)

    def test_a_hooks_file_with_an_event_that_is_not_a_list_is_refused(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "hooks.json").write_text('{"hooks": {"Stop": {"hooks": [{"type": "command", "command": "echo mine"}]}}}')
        files = self.files()
        done = self.init("--yes", commands=["codex"])
        self.assertIn("Codex: " + str(self.home / ".codex" / "hooks.json") + ": the value of Stop under \"hooks\" is not a list of matcher groups", done.stdout)
        self.assertIn("Nothing was changed.", done.stdout)
        self.assertEqual(self.files(), files)


if __name__ == "__main__":
    unittest.main()
