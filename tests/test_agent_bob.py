"""The contract with IBM Bob: what the board's core receives from Bob's hook payloads (recorded from Bob 2.1.0 in
tests/fixtures/bob/), what the hooks hand back, the session id the hooks note for Bob's shell, and `board.py init` and
doctor for Bob in a temporary HOME. Mirrors test_agent_codex.py. Standard library only.

Run from the plugin folder:
  python3 -m unittest tests.test_agent_bob
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_agent_codex import CONTRACT, without_agent_variables
from test_board import BoardTest
from test_doctor import AGENT_VARIABLES, fake_commands, temporary

PLUGIN = Path(__file__).resolve().parent.parent
SKILL = PLUGIN / "skills" / "board"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bob"
CLI = SKILL / "board.py"
HOOKS = SKILL / "board_hooks.py"
sys.path.insert(0, str(SKILL))
import agent  # noqa: E402
import agent_bob  # noqa: E402
import agent_claude  # noqa: E402
import agent_codex  # noqa: E402
import board  # noqa: E402
import board_doctor  # noqa: E402
import board_init  # noqa: E402
import board_platform  # noqa: E402

SID = "3998610df6362d1943da4daed3376d68"
LAST_MESSAGE = json.loads((FIXTURES / "stop_hook.json").read_text())["last_assistant_message"]
BOB_VARIABLES = AGENT_VARIABLES + ("BOB_SESSION", "RIVER_BOARD_SESSION_ID")


def fixture(name, project):
    """A recorded payload with PROJECT replaced by the project folder."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8").replace("PROJECT", str(project)))


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def note_path(data, folder):
    """Where the hooks note a Bob session for a folder: one file per folder, by the sha1 of its path."""
    name = hashlib.sha1(str(Path(folder).resolve()).encode("utf-8")).hexdigest()[:12]
    return Path(data) / "agent_sessions" / "bob" / (name + ".json")


def board_project(test):
    """A folder with a local board's pointer and its data folder."""
    project = temporary(test, "board-bob-")
    (project / ".claude" / "board").mkdir(parents=True)
    (project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "session": "home"}))
    return project


def install_plugin(home, files=None):
    """river-board's Bob plugin folder in `home`, as init writes it, with any file replaced by `files`."""
    folder = home / ".bob" / "plugins" / "river-board"
    for name, data in dict(agent_bob.plugin_files(board_doctor.HOOKS_SCRIPT), **(files or {})).items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    return folder


class ContractTest(unittest.TestCase):
    def test_bob_has_the_whole_contract(self):
        self.assertEqual([name for name in CONTRACT if not hasattr(agent_bob, name)], [])
        self.assertEqual(agent.AGENTS["bob"], agent_bob)

    def test_only_codex_continues_at_the_stop(self):
        self.assertEqual([adapter.STOP_CONTINUES for adapter in (agent_claude, agent_codex, agent_bob)], [False, True, False])
        self.assertTrue(agent_bob.REPLIES_THROUGH_HOOKS)
        self.assertIn("/hooks", agent_codex.HOOKS_TRUST_HINT)
        self.assertIn("trusted", agent_bob.HOOKS_TRUST_HINT)

    def test_what_bob_does_not_have_is_said_not_crashed_on(self):
        self.assertEqual(agent_bob.installs(Path("/")), [])
        self.assertIsNone(agent_bob.published_source("cc-plugins"))
        self.assertEqual(agent_bob.plugin_option("check_updates"), "")
        self.assertIsNone(agent_bob.project_dir())
        self.assertIsNone(agent_bob.PUSH_TOOL)
        self.assertIsNone(agent_bob.phone_push(Path("/")))
        self.assertIn("not available on IBM Bob", agent_bob.METERS_UNAVAILABLE)

    def test_a_bob_shell_is_bobs(self):
        with mock.patch.dict(os.environ, {"BOB_SESSION": "1"}):
            self.assertTrue(agent_bob.in_session())
        with mock.patch.dict(os.environ, {"BOB_SESSION": "0"}):
            self.assertFalse(agent_bob.in_session())


class HookPayloadTest(unittest.TestCase):
    """The recorded payloads, in a folder with no board: no noted session, so no turn start."""

    def test_each_payload_gives_the_session_and_its_folder(self):
        project = temporary(self, "board-bob-")
        for name in ("session_start.json", "user_prompt_submit.json", "stop_hook.json"):
            self.assertEqual(agent_bob.hook_session(fixture(name, project)), (SID, project), name)

    def test_the_turn_is_the_last_message(self):
        hook = fixture("stop_hook.json", temporary(self, "board-bob-"))
        self.assertEqual(agent_bob.turn_from_hook(hook), (None, LAST_MESSAGE))
        self.assertEqual(agent_bob.turn_from_hook(dict(hook, last_assistant_message=None)), (None, ""))

    def test_start_and_prompt_print_plain_text_and_stop_nothing(self):
        self.assertEqual([agent_bob.hook_output(event, "replies") for event in ("start", "prompt", "stop")], ["replies", "replies", ""])
        self.assertEqual([agent_bob.hook_output(event, "") for event in ("start", "prompt", "stop")], ["", "", ""])


class SessionIdTest(unittest.TestCase):
    """Bob's shell has no session id: the hooks note it beside the board's data and board.py reads it back."""

    def setUp(self):
        self.project = board_project(self)
        self.data = self.project / ".claude" / "board"
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.project)
        environment = mock.patch.dict(os.environ, without_agent_variables())
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("RIVER_BOARD_SESSION_ID", None)

    def note(self, folder=None, **changes):
        path = note_path(self.data, folder or self.project)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict({"session": SID, "cwd": str(Path(folder or self.project).resolve()), "at": iso(datetime.now(timezone.utc))}, **changes)))

    def test_two_folders_on_one_board_keep_their_own_notes(self):
        """Board A and folder B joined to it, one Bob session in each: B's prompt does not take A's id away."""
        joined = temporary(self, "board-joined-")
        (joined / ".claude").mkdir()
        (joined / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(self.project), "session": "b"}))
        agent_bob.note_session(self.data, fixture("user_prompt_submit.json", self.project))
        agent_bob.note_session(self.data, dict(fixture("user_prompt_submit.json", joined), session_id="b" * 32))
        self.assertTrue(note_path(self.data, self.project).is_file())
        self.assertEqual(agent_bob.session_id(), SID)
        self.assertEqual(agent_bob.turn_from_hook(fixture("stop_hook.json", self.project))[0], self.read_note(self.project)["at"])
        os.chdir(joined)
        self.assertEqual(agent_bob.session_id(), "b" * 32)

    def read_note(self, folder):
        return json.loads(note_path(self.data, folder).read_text())

    def test_a_noted_session_is_the_shells_from_the_folder_and_below(self):
        agent_bob.note_session(self.data, fixture("user_prompt_submit.json", self.project))
        self.assertEqual(agent_bob.session_id(), SID)
        (self.project / "sub").mkdir()
        os.chdir(self.project / "sub")
        self.assertEqual(agent_bob.session_id(), SID)
        self.assertIn("agent_sessions/", (self.data / ".gitignore").read_text().splitlines())

    def test_the_variable_wins(self):
        self.note()
        with mock.patch.dict(os.environ, {"RIVER_BOARD_SESSION_ID": "given-id"}):
            self.assertEqual(agent_bob.session_id(), "given-id")

    def test_a_note_for_another_folder_is_not_used(self):
        self.note(cwd=str(temporary(self, "board-other-")))
        self.assertEqual(agent_bob.session_id(), "")

    def test_a_note_of_12_hours_or_more_is_not_used(self):
        self.note(at=iso(datetime.now(timezone.utc) - timedelta(hours=12, minutes=1)))
        self.assertEqual(agent_bob.session_id(), "")
        self.note(at=iso(datetime.now(timezone.utc) - timedelta(hours=11, minutes=59)))
        self.assertEqual(agent_bob.session_id(), SID)

    def test_no_note_and_no_board_give_no_id(self):
        self.assertEqual(agent_bob.session_id(), "")
        note_path(self.data, self.project).parent.mkdir(parents=True)
        note_path(self.data, self.project).write_text("not json")
        self.assertEqual(agent_bob.session_id(), "")
        os.chdir(temporary(self, "board-none-"))
        self.assertEqual(agent_bob.session_id(), "")

    def test_a_line_bob_writes_carries_the_noted_id(self):
        self.note()
        line = {"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "a", "who": "claude", "text": "hi"}}
        with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "bob"}):
            [stamped] = board.stamp_session([line])
        self.assertEqual(stamped["data"]["sid"], SID)

    def test_the_turn_starts_at_this_sessions_noted_prompt(self):
        self.note(at="2026-12-21T10:00:00Z")
        hook = fixture("stop_hook.json", self.project)
        self.assertEqual(agent_bob.turn_from_hook(hook), ("2026-12-21T10:00:00Z", LAST_MESSAGE))
        self.note(at="2026-12-21T10:00:00Z", session="another")
        self.assertEqual(agent_bob.turn_from_hook(hook), (None, LAST_MESSAGE))


class AgentChoiceTest(unittest.TestCase):
    def current(self, **variables):
        clean = {key: value for key, value in without_agent_variables().items() if key != "BOB_SESSION"}
        with mock.patch.dict(os.environ, dict(clean, **variables), clear=True), mock.patch.object(agent, "warned", False), \
                mock.patch.object(agent, "nearest", []), contextlib.redirect_stderr(io.StringIO()):
            return agent.current()

    def test_bob_by_name_and_by_its_shell(self):
        self.assertEqual(self.current(RIVER_BOARD_AGENT="bob"), agent_bob)
        with mock.patch.object(board_platform, "nearest_ancestor") as walk:
            self.assertEqual(self.current(BOB_SESSION="1"), agent_bob)
            walk.assert_not_called()

    def test_bobs_variable_wins_over_the_process_walk(self):
        """Bob started from a Claude Code or Codex shell: Bob shows as node in ps, so the walk finds only the outer
        agent; BOB_SESSION decides first."""
        for outer, nearest in (({"CODEX_THREAD_ID": "x"}, "codex"), ({"CLAUDE_CODE_SESSION_ID": "y"}, "claude")):
            with mock.patch.object(board_platform, "nearest_ancestor", return_value=(nearest, "")):
                self.assertEqual(self.current(BOB_SESSION="1", **outer), agent_bob, nearest)


def load_bob_maker():
    """bob/make_skill.py under a name of its own (codex/make_skill.py has the same file name)."""
    spec = importlib.util.spec_from_file_location("bob_make_skill", str(PLUGIN / "bob" / "make_skill.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PackagingTest(unittest.TestCase):
    def test_the_bob_skill_is_the_generated_one(self):
        """bob/skills/board/SKILL.md is what bob/make_skill.py makes of the Claude Code skill: run it after a change to
        skills/board/SKILL.md or bob/skill_preface.md."""
        maker = load_bob_maker()
        expected = maker.skill_text(maker.SOURCE.read_text(encoding="utf-8"), maker.PREFACE.read_text(encoding="utf-8"))
        self.assertEqual(maker.TARGET.read_text(encoding="utf-8"), expected)

    def test_the_skill_changes_only_names(self):
        maker = load_bob_maker()
        source = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for title in maker.LEFT_OUT:
            self.assertIn("\n## " + title + "\n", source)
        source = maker.without_waiter(maker.without_sections(source, maker.LEFT_OUT))
        made = maker.TARGET.read_text(encoding="utf-8")
        preface = maker.PREFACE.read_text(encoding="utf-8")
        self.assertEqual(made.count("\n"), source.count("\n") + preface.count("\n"))
        self.assertIn("name: board\n", made)
        self.assertNotIn("Claude", made.replace(preface, "").replace("claude.ai", ""))
        for said in ("Never run a waiter", "next prompt", "note this session's id", '"who": "claude"'):
            self.assertIn(said, preface)

    def test_the_skill_names_no_waiter_step(self):
        made = (PLUGIN / "bob" / "skills" / "board" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual([line for line in made.splitlines() if "board.py wait" in line or "start the waiter" in line.lower()], [])
        self.assertIn("arrive on your next prompt", made)

    def test_the_hooks_example_is_what_init_writes(self):
        example = json.loads((PLUGIN / "bob" / "hooks" / "hooks.json").read_text())
        made = agent_bob.hooks_config("RIVER_BOARD_PLUGIN/skills/board/board_hooks.py")
        self.assertEqual(example, dict(made, description=example["description"]))
        self.assertEqual(agent_bob.hooks_problem(example), "")
        self.assertEqual(json.loads((PLUGIN / "bob" / "plugin.json").read_text())["name"], "river-board")


class BobHooksTest(BoardTest):
    """The recorded payloads through board_hooks.py with --agent bob, as the plugin's hooks file runs it, against a
    temporary board with its server running."""

    def run_hook(self, event, hook):
        environment = dict(without_agent_variables(), PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, str(HOOKS), event, "--agent", "bob"], input=json.dumps(hook), capture_output=True,
                              text=True, timeout=20, cwd=str(self.project), env=environment)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def seed(self):
        """A card owned by the session bob, which a Bob session works as on a board another agent opened, with a reply
        waiting."""
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"title": "Check", "state": "you", "no": 1, "owner": "bob"}},
                   {"op": "set", "collection": "items", "doc_id": "i1", "data": {"stream": "w1", "kind": "ask", "title": "Ship it?", "status": "answered",
                                                                              "askedBy": "claude", "reply": "Yes, ship it.", "repliedAt": "2026-12-21T10:06:00Z"}})

    def noted(self):
        return json.loads(note_path(self.project / ".claude" / "board", self.project).read_text())

    def test_start_and_prompt_hand_the_board_over_as_plain_text(self):
        self.start_server()
        self.seed()
        said = self.run_hook("prompt", fixture("user_prompt_submit.json", self.project))
        self.assertTrue(said.startswith("You work on this board as the session bob.\nriver-board: something waits on the board for session bob."), said)
        self.assertIn('"reply": "Yes, ship it."', said)
        self.assertEqual((self.noted()["session"], self.noted()["cwd"]), (SID, str(self.project.resolve())))
        started = self.run_hook("start", fixture("session_start.json", self.project))
        self.assertIn("The board's scripts folder is " + str(SKILL), started)
        self.assertIn("session bob: 1 open cards", started)
        self.assertNotIn("hookSpecificOutput", started)

    def test_a_stop_prints_nothing_and_keeps_the_turn(self):
        self.start_server()
        self.seed()
        self.run_hook("prompt", fixture("user_prompt_submit.json", self.project))
        written = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        self.write({"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "w1", "who": "claude", "kind": "update", "text": "Checking.",
                                                                              "at": written, "sid": SID, "sidAt": written}})
        time.sleep(1.1)  # so a turn taken to start when the Stop hook runs would not hold the line
        self.assertEqual(self.run_hook("stop", fixture("stop_hook.json", self.project)), "")
        [turn] = self.call("GET", "/api/turns?stream=w1")[1]["turns"]
        self.assertEqual((turn["sid"], turn["start"], turn["text"], turn["lines"]), (SID, self.noted()["at"], LAST_MESSAGE, ["t1"]))

    def test_a_stop_hands_no_reply_over(self):
        """Bob's Stop hook cannot continue the session: the reply stays for the next prompt, not marked as handed."""
        self.start_server()
        self.seed()
        self.assertEqual(self.run_hook("stop", fixture("stop_hook.json", self.project)), "")
        self.assertFalse((self.project / ".claude" / "board" / "hooks_handed.json").exists())
        self.assertIn('"reply": "Yes, ship it."', self.run_hook("prompt", fixture("user_prompt_submit.json", self.project)))

    def test_with_no_server_the_session_start_says_how_to_start_it_and_notes_the_session(self):
        process = self.start_server()
        process.terminate()
        process.wait()
        said = self.run_hook("start", fixture("session_start.json", self.project))
        self.assertEqual(said, "river-board: this folder has a board, but its server is not running. Run: python3 " + str(CLI) + " start\n")
        self.assertEqual(self.noted()["session"], SID)


class BobDoctorTest(unittest.TestCase):
    """Doctor's lines for Bob, with a temporary HOME and a fake bob on PATH."""

    def setUp(self):
        self.home, self.project = temporary(self, "board-home-"), temporary(self, "board-project-")
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(fake_commands(self, "bob"))})
        environment.start()
        self.addCleanup(environment.stop)
        for name in BOB_VARIABLES:
            os.environ.pop(name, None)

    def report(self):
        lines = board_doctor.report(agent_bob, self.project, True, None, {}, "home", "", "0.37.0")
        return {entry["check"]: entry for entry in lines}

    def trust(self, folders):
        (self.home / ".bob").mkdir(exist_ok=True)
        (self.home / ".bob" / "trustedFolders.json").write_text(json.dumps({"version": 1, "folders": folders}))

    def test_an_installed_plugin_is_ok(self):
        install_plugin(self.home)
        lines = self.report()
        self.assertEqual((lines["hooks"]["state"], lines["version"]["state"]), ("ok", "ok"), lines["hooks"])
        self.assertEqual(lines["waiter"]["state"], "n/a")
        self.assertEqual(list(lines)[:4], ["agent", "hooks", "version", "trust"])

    def test_each_fault_of_the_plugin_folder(self):
        hooks = self.report()["hooks"]
        self.assertEqual(hooks["state"], "problem")
        self.assertIn("init --agent bob --yes", hooks["fix"])
        folder = install_plugin(self.home)
        (folder / "hooks" / "hooks.json").unlink()
        self.assertIn("hooks.json is missing", self.report()["hooks"]["detail"])
        config = agent_bob.hooks_config(board_doctor.HOOKS_SCRIPT)
        bad_event = dict(config["hooks"], OnSave=config["hooks"]["Stop"])
        install_plugin(self.home, {"hooks/hooks.json": agent_bob.json_bytes({"hooks": bad_event})})
        self.assertIn("the unknown event OnSave, so IBM Bob skips every hook", self.report()["hooks"]["detail"])
        bad_key = json.loads(json.dumps(config))
        bad_key["hooks"]["Stop"][0]["hooks"][0]["async"] = True
        install_plugin(self.home, {"hooks/hooks.json": agent_bob.json_bytes(bad_key)})
        self.assertIn("Stop has a command hook with the unknown key async", self.report()["hooks"]["detail"])
        install_plugin(self.home, {"hooks/hooks.json": agent_bob.json_bytes(agent_bob.hooks_config("/elsewhere/board_hooks.py"))})
        self.assertIn("run another copy of river-board", self.report()["hooks"]["detail"])
        install_plugin(self.home, {"skills/board/SKILL.md": b"---\nname: board\n---\nold\n"})
        self.assertIn("is not this copy's", self.report()["hooks"]["detail"])
        (folder / "skills" / "board" / "SKILL.md").unlink()
        self.assertIn("the board skill", self.report()["hooks"]["detail"])

    def test_the_folders_trust(self):
        install_plugin(self.home)
        trust = self.report()["trust"]
        self.assertEqual(trust["state"], "info")
        self.assertIn(str(self.project) + " is not in " + str(self.home / ".bob" / "trustedFolders.json"), trust["detail"])
        self.trust({str(self.project): "DONT_TRUST"})
        self.assertEqual(self.report()["trust"]["state"], "problem")
        self.trust({str(self.project / "child"): "TRUST_PARENT"})
        self.assertEqual(self.report()["trust"]["state"], "ok")
        self.trust({str(self.project.parent): "TRUST_FOLDER"})
        self.assertEqual(self.report()["trust"]["state"], "ok")
        self.trust({str(self.project / "child"): "TRUST_FOLDER"})
        self.assertEqual(self.report()["trust"]["state"], "info")

    def test_an_old_bob_is_a_problem(self):
        old = temporary(self, "board-oldbob-")
        (old / "bob").write_text("#!/bin/sh\necho '1.4.2'\n")
        (old / "bob").chmod(0o755)
        os.environ["PATH"] = str(old)
        line = self.report()["version"]
        self.assertEqual((line["state"], line["detail"]), ("problem", "IBM Bob 1.4.2 is older than 2.0"))

    def test_the_codex_skill_shows_bob_a_second_board_skill(self):
        self.assertNotIn("skills", self.report())
        (self.home / ".agents" / "skills" / "river-board").mkdir(parents=True)
        (self.home / ".agents" / "skills" / "river-board" / "SKILL.md").write_text("---\nname: river-board\n---\n")
        line = self.report()["skills"]
        self.assertEqual(line["state"], "info")
        self.assertIn("lists two board skills", line["detail"])

    def test_a_hook_not_seen_names_the_trust(self):
        self.trust({str(self.project): "TRUST_FOLDER"})
        line = board_doctor.report(agent_bob, self.project, True, {"version": "0.37.0"}, {}, "home", SID, "0.37.0")
        stop = [entry for entry in line if entry["check"] == "stop"][0]
        self.assertTrue(stop["fix"].endswith(agent_bob.HOOKS_TRUST_HINT))


class BobInitTest(unittest.TestCase):
    """board.py init --agent bob in a temporary HOME, with a fake bob on PATH."""

    def setUp(self):
        self.home, self.project = temporary(self, "board-home-"), temporary(self, "board-project-")
        self.folder = self.home / ".bob" / "plugins" / "river-board"

    def init(self, *args, commands=("bob",)):
        environment = {key: value for key, value in os.environ.items() if key not in BOB_VARIABLES}
        environment.update(HOME=str(self.home), PATH=str(fake_commands(self, *commands)), PYTHONDONTWRITEBYTECODE="1",
                           RIVER_BOARD_HOME=str(temporary(self, "board-registry-")))
        return subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "init", *args], capture_output=True,
                              text=True, timeout=60, env=environment)

    def files(self):
        found = {}
        for path in sorted(self.home.rglob("*")):
            found[str(path.relative_to(self.home))] = path.read_bytes() if path.is_file() else None
        return found

    def test_init_shows_writes_keeps_and_undoes(self):
        shown = self.init()
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("+++ " + str(self.folder / "hooks" / "hooks.json"), shown.stdout)
        self.assertIn("+ file " + str(self.folder / "skills" / "board" / "SKILL.md"), shown.stdout)
        self.assertIn("Nothing changed. Run init --agent bob --yes", shown.stdout)
        self.assertEqual(self.files(), {})

        done = self.init("--yes")
        self.assertEqual(done.returncode, 0, done.stderr)
        for name, data in agent_bob.plugin_files(board_doctor.HOOKS_SCRIPT).items():
            self.assertEqual((self.folder / name).read_bytes(), data, name)
        self.assertIn("doctor for IBM Bob:", done.stdout)
        self.assertRegex(done.stdout, r"ok +hooks installed +the plugin in ")
        written = self.files()
        again = self.init("--yes")
        self.assertIn("river-board's plugin is in place already", again.stdout)
        self.assertEqual(self.files(), written)

        (self.home / ".bob" / "plugins" / ".data" / "river-board").mkdir(parents=True)  # what Bob makes when it reads the hooks
        self.assertIn("Nothing changed. Run init --undo --agent bob --yes", self.init("--undo").stdout)
        undone = self.init("--undo", "--yes")
        self.assertEqual(undone.returncode, 0, undone.stderr)
        self.assertEqual(self.files(), {})
        self.assertIn("IBM Bob: init has nothing to undo", self.init("--undo", "--agent", "bob", "--yes").stdout)

    def test_a_folder_of_that_name_that_is_not_ours_is_left_alone(self):
        self.folder.mkdir(parents=True)
        (self.folder / "plugin.json").write_text(json.dumps({"name": "someone-else"}))
        files = self.files()
        done = self.init("--yes")
        self.assertIn("is not river-board's plugin folder", done.stdout)
        self.assertEqual(self.files(), files)
        self.assertIn("nothing to undo", self.init("--undo", "--agent", "bob", "--yes").stdout)
        self.assertEqual(self.files(), files)

    def test_undo_with_codex_and_bob_installed_undoes_both(self):
        self.assertEqual(self.init("--agent", "all", "--yes", commands=("bob", "codex")).returncode, 0)
        self.assertTrue(self.folder.is_dir())
        self.assertTrue((self.home / ".codex" / "hooks.json").is_file())
        undone = self.init("--undo", "--yes")
        self.assertEqual(undone.returncode, 0, undone.stdout)
        self.assertEqual(self.files(), {})

    def test_undo_with_an_agent_undoes_only_that_agent(self):
        self.assertEqual(self.init("--agent", "all", "--yes", commands=("bob", "codex")).returncode, 0)
        files = self.files()
        claude = self.init("--undo", "--agent", "claude", "--yes")
        self.assertEqual(claude.returncode, 1)
        self.assertIn("Claude Code: init changes nothing for it, so there is nothing to undo.", claude.stdout)
        self.assertEqual(self.files(), files)
        self.assertEqual(self.init("--undo", "--agent", "codex", "--yes").returncode, 0)
        self.assertFalse((self.home / ".codex" / "hooks.json").exists())
        self.assertTrue((self.folder / "plugin.json").is_file())

    def test_init_puts_the_whole_folder_in_place_at_once(self):
        """Bob sees a new plugin folder by its creation only: the folder must appear with every file in it. The text
        says an open Bob session needs a restart."""
        renames = []
        real_rename = Path.rename

        def watched(source, target):
            if Path(target) == self.folder:
                renames.append((Path(source).parent, sorted(str(p.relative_to(source)) for p in Path(source).rglob("*") if p.is_file()), Path(target).exists()))
            return real_rename(source, target)
        printed = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}), mock.patch.object(Path, "rename", autospec=True, side_effect=watched), \
                contextlib.redirect_stdout(printed):
            self.assertTrue(board_init.connect_bob(True))
            (self.folder / "hooks" / "hooks.json").write_bytes(agent_bob.json_bytes(agent_bob.hooks_config("/elsewhere/board_hooks.py")))
            self.assertTrue(board_init.connect_bob(True))
        every = sorted(["hooks/hooks.json", "plugin.json", "skills/board/SKILL.md", board_init.UNDO_FILE])
        self.assertEqual(renames, [(self.home / ".bob", every, False), (self.home / ".bob", every, False)])
        self.assertEqual((self.folder / "hooks" / "hooks.json").read_bytes(), agent_bob.plugin_files(board_doctor.HOOKS_SCRIPT)["hooks/hooks.json"])
        self.assertEqual(sorted(path.name for path in (self.home / ".bob").iterdir()), ["plugins"])
        self.assertIn("A Bob session that is already open picks it up after a restart.", printed.getvalue())

    def test_a_version_that_cannot_be_read_is_not_taken_as_good(self):
        folder = temporary(self, "board-fakebin-")
        for script, said in (("exit 1", "could not read Bob's version"), ("echo 2.1.0", "from Bob Shell 2.2.0 on"), ("echo 2.2.0", "")):
            (folder / "bob").write_text("#!/bin/sh\n" + script + "\n")
            (folder / "bob").chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": str(folder)}):
                problem = agent_bob.drive_problem()
            self.assertTrue(said in problem and bool(said) == bool(problem), problem)

    def test_nothing_installed_names_bob(self):
        done = self.init(commands=())
        self.assertEqual(done.returncode, 1)
        self.assertIn(agent_bob.INSTALL_HINT, done.stdout)


if __name__ == "__main__":
    unittest.main()
