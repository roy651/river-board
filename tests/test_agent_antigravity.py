"""The contract with Google's Antigravity: its hooks' inputs and outputs (the Agent Plugins 1.1.0 schema), the shell that is its own, the
plugin folder `board.py init` writes in a project, doctor, the skill made for it, and the installer's question. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_agent_antigravity.py
"""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_agent_codex import CONTRACT, without_agent_variables
from test_board import BoardTest
from test_doctor import fake_commands, temporary
from test_install_0460 import Machine
import agent
import agent_antigravity
import agent_claude
import agent_codex
import board_doctor
import board_init
import board_init_antigravity
import board_platform

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN / "skills" / "board" / "board_hooks.py"
SHELL = {"ANTIGRAVITY_CONVERSATION_ID": "c-1", "ANTIGRAVITY_ROOT_CONVERSATION_ID": "root-1"}
WARNING = "Google may read what you write here and use it for training, so put no company work there."


def quietly(function, *arguments):
    """What the function gives and what it printed."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        given = function(*arguments)
    return given, said.getvalue()


class ContractTest(unittest.TestCase):
    def test_it_has_the_whole_contract(self):
        self.assertEqual([name for name in CONTRACT if not hasattr(agent_antigravity, name)], [])
        names = lambda adapter: {name for name in dir(adapter) if name.startswith("DRIVE_")}
        self.assertEqual(names(agent.AGENTS["bob"]) - names(agent_antigravity), set())
        self.assertFalse(hasattr(agent_antigravity, "closed_mode"))  # Explain and the overview are not its work

    def current(self, nearest=None, **variables):
        with mock.patch.dict(os.environ, dict(without_agent_variables(), **variables), clear=True), mock.patch.object(agent, "nearest", []), \
                mock.patch.object(board_platform, "nearest_ancestor", return_value=(nearest, "")):
            return agent.current()

    def test_whose_shell_it_is(self):
        self.assertIs(self.current(RIVER_BOARD_AGENT="antigravity"), agent_antigravity)
        self.assertIs(self.current(**SHELL), agent_antigravity)
        outer = {"CLAUDE_CODE_SESSION_ID": "x"}
        self.assertIs(self.current("agy", **SHELL, **outer), agent_antigravity)
        self.assertIs(self.current("claude", **SHELL, **outer), agent_claude)
        self.assertIs(self.current("codex", **SHELL, CODEX_THREAD_ID="y"), agent_codex)
        self.assertIs(self.current(**outer), agent_claude)
        with mock.patch.dict(os.environ, SHELL):
            self.assertEqual(agent_antigravity.session_id(), "root-1")

    def test_what_the_hooks_print(self):
        self.assertEqual(json.loads(agent_antigravity.hook_output("prompt", "a \"b\"")), {"additional_context": "a \"b\""})
        self.assertEqual(json.loads(agent_antigravity.hook_output("start", "x")), {"additional_context": "x"})
        self.assertEqual(json.loads(agent_antigravity.hook_output("stop", "x")), {"decision": "continue", "reason": "x"})
        self.assertEqual(agent_antigravity.hook_output("prompt", ""), "")

    def test_the_conversations_file_is_only_named(self):
        """Nothing under ~/.gemini is read: the one path there goes to the look at who has it open."""
        source = (PLUGIN / "skills" / "board" / "agent_antigravity.py").read_text()
        self.assertEqual(source.count('".gemini"'), 1)
        driver = (PLUGIN / "skills" / "board" / "board_driver.py").read_text()
        self.assertEqual(driver.count("conversation_file("), driver.count("board_platform.others_with_open(self.adapter.conversation_file("))


class HooksTest(BoardTest):
    def test_a_terminal_session_gets_the_replies_at_its_prompt_and_at_the_end_of_its_turn(self):
        self.start_server()
        put = lambda collection, name, **data: self.assertEqual(self.call("POST", "/api/write", {"writes": [{"op": "set", "collection": collection, "doc_id": name, "data": data}]})[0], 200)
        put("streams", "s", title="A card", no=1, state="idle", owner="antigravity")

        def hook(event, name, **more):
            given = json.dumps(dict(more, hook_event_name=name, session_id="c-1", cwd=str(self.project)))
            environment = dict(without_agent_variables(), RIVER_BOARD_HOME=os.environ["RIVER_BOARD_HOME"])
            done = subprocess.run([sys.executable, str(SCRIPT), event, "--agent", "antigravity"], input=given, capture_output=True, text=True, cwd=self.project, env=environment)
            return json.loads(done.stdout) if done.stdout.strip() else {}

        self.assertIn("You work on this board as the session antigravity.", hook("start", "SessionStart")["additional_context"])
        reply = lambda name, words: put("items", name, stream="s", kind="question", askedBy="you", title=words, reply=words, status="answered", repliedAt="2026-12-24T10:00:00Z")
        reply("one", "Count the files")
        self.assertIn("Count the files", hook("prompt", "UserPromptSubmit", prompt="hello")["additional_context"])
        reply("two", "And the folders")
        end = hook("stop", "Stop", continuation_active=False)
        self.assertEqual(end["decision"], "continue")
        self.assertIn("And the folders", end["reason"])
        reply("three", "And the links")
        self.assertEqual(hook("stop", "Stop", continuation_active=True), {})


class InitTest(unittest.TestCase):
    def setUp(self):
        self.project = temporary(self, "board agy ").resolve()
        self.git("init", "-q")
        self.folder = self.project / ".agents" / "plugins" / "river-board"

    def git(self, *arguments):
        return subprocess.run(["git", "-C", str(self.project), *arguments], capture_output=True, text=True, check=True).stdout

    def files(self):
        return sorted(str(path.relative_to(self.project)) for path in self.project.rglob("*") if path.is_file() and ".git" not in path.relative_to(self.project).parts[:1])

    def test_it_shows_first_and_writes_in_the_project_only(self):
        done, said = quietly(board_init_antigravity.connect, self.project, False)
        self.assertEqual((done, self.files()), (False, []))
        self.assertIn(WARNING, said)
        self.assertIn("+ file " + str(self.folder / "skills/board/SKILL.md"), said)
        self.assertTrue(quietly(board_init_antigravity.connect, self.project, True)[0])
        self.assertEqual(self.files(), [".agents/plugins/river-board/" + name for name in ("hooks.json", "plugin.json", "river-board-init.json", "skills/board/SKILL.md")])
        self.assertEqual(self.git("status", "--porcelain"), "")  # kept out of git
        config = json.loads((self.folder / "hooks.json").read_text())
        self.assertEqual(config["hooks"]["Stop"], [{"command": "python3", "args": [str(SCRIPT), "stop", "--agent", "antigravity"]}])
        self.assertEqual((set(config), set(config["hooks"])), ({"$schema", "hooks"}, {"SessionStart", "UserPromptSubmit", "Stop"}))
        self.assertEqual(agent_antigravity.hooks_check(self.project, SCRIPT)[0], True)
        self.assertIn("in place already", quietly(board_init_antigravity.connect, self.project, True)[1])

    def test_an_old_copy_is_seen_and_brought_up_to_date(self):
        quietly(board_init_antigravity.connect, self.project, True)
        (self.folder / "skills/board/SKILL.md").write_text("old")
        ok, detail, fix = agent_antigravity.hooks_check(self.project, SCRIPT)
        self.assertEqual((ok, detail.split(": ")[1]), (False, "skills/board/SKILL.md"))
        self.assertIn('--project "' + str(self.project) + '" init --agent antigravity --yes', fix)
        self.assertIn("another copy", agent_antigravity.hooks_check(self.project, "/elsewhere/board_hooks.py")[1])
        quietly(board_init_antigravity.connect, self.project, True)
        self.assertTrue(agent_antigravity.hooks_check(self.project, SCRIPT)[0])

    def test_a_folder_of_that_name_of_someone_elses_stays(self):
        self.folder.mkdir(parents=True)
        (self.folder / "plugin.json").write_text('{"name": "another"}')
        done, said = quietly(board_init_antigravity.connect, self.project, True)
        self.assertEqual((done, self.files()), (False, [".agents/plugins/river-board/plugin.json"]))
        self.assertIn("is not river-board's", said)
        self.assertFalse(quietly(board_init_antigravity.undo, self.project, True)[0])

    def test_an_init_that_broke_off_is_repeated_or_undone(self):
        replace, written = board_platform.replace, []

        def breaks(temporary, path):
            if Path(path).name == "plugin.json":
                raise KeyboardInterrupt
            written.append(Path(path).name)
            replace(temporary, path)
        for go_on in (lambda: quietly(board_init_antigravity.connect, self.project, True), lambda: quietly(board_init_antigravity.undo, self.project, True)):
            with mock.patch.object(board_platform, "replace", breaks), self.assertRaises(KeyboardInterrupt):
                quietly(board_init_antigravity.connect, self.project, True)
            self.assertEqual(sorted(written[-2:]), ["SKILL.md", "hooks.json"])  # Antigravity finds no plugin before it is whole
            self.assertTrue(agent_antigravity.hooks_missing(self.project))
            self.assertTrue(go_on()[0])
            if self.folder.exists():
                self.assertTrue(agent_antigravity.hooks_check(self.project, SCRIPT)[0])
                quietly(board_init_antigravity.undo, self.project, True)
            self.assertFalse((self.project / ".agents").exists())

    def test_undo_takes_out_what_init_wrote(self):
        (self.project / ".agents").mkdir()
        quietly(board_init_antigravity.connect, self.project, True)
        self.assertEqual(quietly(board_init.undo, "antigravity", False, self.project)[0], 1)
        self.assertTrue(self.folder.is_dir())
        self.assertEqual(quietly(board_init.undo, "antigravity", True, self.project)[0], 0)
        self.assertEqual([path.name for path in self.project.iterdir()], [".git", ".agents"] if (self.project / ".git").exists() and list(self.project.iterdir())[0].name == ".git" else [".agents", ".git"])
        self.assertEqual(list((self.project / ".agents").iterdir()), [])

    def test_doctor(self):
        with mock.patch.dict(os.environ, {"PATH": str(fake_commands(self))}):
            lines = {line["check"]: line for line in board_doctor.report(agent_antigravity, self.project, True, None, {}, "antigravity", "", "0.49.0")}
            self.assertIn("the agy command is not on PATH", lines["agent"]["detail"])
        with mock.patch.dict(os.environ, {"PATH": str(fake_commands(self, "agy"))}):
            lines = {line["check"]: line for line in board_doctor.report(agent_antigravity, self.project, True, None, {}, "antigravity", "", "0.49.0")}
        self.assertEqual((lines["version"]["state"], lines["hooks"]["state"], lines["waiter"]["state"], lines["account"]["detail"]), ("ok", "problem", "n/a", agent_antigravity.DRIVE_WARNING))


class SkillTest(unittest.TestCase):
    def test_the_skill_is_the_generated_one_and_names_no_waiter_step(self):
        """Run antigravity/make_skill.py after a change to skills/board/SKILL.md, bob/make_skill.py or antigravity/skill_preface.md."""
        loaded = importlib.util.spec_from_file_location("antigravity_make_skill", str(PLUGIN / "antigravity" / "make_skill.py"))
        maker = importlib.util.module_from_spec(loaded)
        loaded.loader.exec_module(maker)
        made = maker.TARGET.read_text(encoding="utf-8")
        self.assertEqual(made, maker.skill_text(maker.SOURCE.read_text(encoding="utf-8"), maker.PREFACE.read_text(encoding="utf-8")))
        rest = made.replace(maker.PREFACE.read_text(encoding="utf-8"), "")
        self.assertNotIn("Claude", rest.replace("claude.ai", ""))
        self.assertEqual([line for line in rest.splitlines() if "board.py wait" in line or "start the waiter" in line.lower() or "--agent bob" in line], [])


class InstallerTest(unittest.TestCase):
    """The one line on a machine with Bob and Antigravity, or with Antigravity alone."""

    def machine(self, *agents):
        machine = Machine(self, agents)
        machine.plugin = machine.project / ".agents" / "plugins" / "river-board"
        return machine

    def test_beside_another_agent_it_has_a_question_of_its_own(self):
        machine = self.machine("bob", "agy")
        machine.script("agy", "echo 1.6.2")
        code, said = machine.run("--dry-run")
        self.assertEqual(code, 0, said)
        self.assertIn("Antigravity 1.6.2 is here too. On a private Google account, " + WARNING + " " + agent_antigravity.DRIVE_OPT_OUT + " Google's page on this setting: " + agent_antigravity.DRIVE_OPT_OUT_URL + " It is left out. To connect it, run the line again with --agent antigravity.", said)
        code, said = machine.run("--yes")
        self.assertEqual((code, machine.plugin.exists(), machine.hooks.exists()), (0, False, True), said)

    def test_a_no_leaves_it_out_and_a_yes_connects_the_folder(self):
        machine = self.machine("bob", "agy")
        machine.script("agy", "echo 1.6.2")
        code, screen = machine.on_terminal(["\n", "n\n"], "--no-open")
        self.assertIn("Connect it to this folder's board? [y/N]", screen)
        self.assertFalse(machine.plugin.exists(), screen)
        code, screen = machine.on_terminal(["y\n", "1\n", "y\n"], "--no-open")
        self.assertEqual(code, 0, screen)
        self.assertTrue(agent_antigravity.hooks_check(machine.project, machine.app / "plugins/river-board/skills/board/board_hooks.py")[0], screen)
        self.assertIn('tick "Let the board run Antigravity"', screen)
        # Connected once, it is kept up to date without the question.
        code, said = machine.run("--yes")
        self.assertEqual((code, "is here too" in said), (0, False), said)

    def test_alone_it_is_the_boards_agent_and_the_plan_says_the_sentence(self):
        machine = self.machine()
        machine.script("agy", "echo 1.6.2")
        code, said = machine.run("--yes")
        self.assertEqual(code, 0, said)
        self.assertIn(WARNING, said)
        self.assertEqual(json.loads((machine.project / ".claude/board.json").read_text())["session"], "antigravity")
        self.assertIn('tick "Let the board run Antigravity"', said)
        self.assertTrue(machine.plugin.is_dir())
        # Taking River Board out takes the project's part out too, since its hooks would run files that are gone.
        code, said = machine.run("--uninstall", "--yes")
        self.assertEqual((code, machine.plugin.exists(), (machine.project / ".claude/board").is_dir()), (0, False, True), said)
        self.assertIn("a plugin for Antigravity in ", said)


if __name__ == "__main__":
    unittest.main()
