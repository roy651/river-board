"""Tests of the person's recipes as skills of their agents (0.59.0): the copies in the folders of other programs, whose files the board writes over and
takes out and whose it leaves alone, the list of a session without doubles, and what an uninstall says of them. Always with a home folder of the test's own.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_skills_0590.py
"""

import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import test_board
import test_install_0460
import test_knowledge_0570
from test_board import SKILL
from test_knowledge_0570 import HOOKS, TOKEN, FilesCase

import agent
import board_hooks
import board_install
import board_keep
import board_knowledge
import board_list
import board_skills
from board_cards import Refused

RECIPE = {"title": "Pack the release notes", "description": "How the notes of a web shop release are packed.", "text": "1. Collect the closed cards.\n2. One line each.", "tags": "release", "kind": "recipe", "scope": "me", "skill": True}
NAME = "pack-the-release-notes"
SID = "0123abcd-0000-4000-8000-000000000009"


def recipe(**more):
    return dict(RECIPE, **more)


class SkillsCase(FilesCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(Path.home(), self.person)
        self.claude, self.agents = (self.person / folder / "skills" / NAME / "SKILL.md" for folder in (".claude", ".agents"))

    def save(self, name=None, base=None, project=None, **more):
        """The person's yes, as the board's server takes it."""
        fields = recipe(**more)
        entry = board_knowledge.save(fields, project or self.shop, name=name, base=base, avoid=() if name else board_skills.names_taken(fields["scope"], project or self.shop), never=board_skills.COMMANDS, check=board_skills.refuse_commands)
        self.problems = board_skills.settle(entry["name"])
        return board_knowledge.read(entry["name"])

    def ice(self, on=True, name=NAME):
        board_knowledge.lay_on_ice(name, board_knowledge.read(name)["hash"], on, self.shop)
        return board_skills.settle(name)

    def states(self, name=NAME):
        return {copy["folder"]: copy["state"] for copy in board_skills.copies_of(board_knowledge.read(name))}

    def both(self, name=NAME):
        return [path.is_file() for path in (self.claude, self.agents)]

    def by_hand(self, path, old="One line each.", new="Two lines each."):
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")
        return path.read_text(encoding="utf-8")

    def git(self, *arguments, folder=None):
        done = subprocess.run(["git", "-C", str(folder or self.shop), *arguments], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout


class CopiesTest(SkillsCase):
    def test_the_yes_writes_a_copy_for_each_agent_in_the_skill_form(self):
        entry = self.save()
        self.assertEqual((self.both(), self.problems, self.claude.read_text(), self.states()), ([True, True], [], self.agents.read_text(), {"~/.claude/skills": "here", "~/.agents/skills": "here"}))
        head, body = self.claude.read_text(encoding="utf-8").split("\n---\n", 1)
        self.assertEqual(head.split("\n"), ["---", "name: " + NAME, 'description: "' + RECIPE["description"] + '"', "metadata:", '  title: "Pack the release notes"', '  river-board: "' + NAME + '"'])
        *text, last = body.strip().split("\n")
        self.assertEqual("\n".join(text).strip(), RECIPE["text"])
        for part in ("knowledge used " + NAME + " --helped", "--wrong --why"):
            self.assertIn(part, last)
        self.assertEqual(entry["skill"], "yes")
        self.assertFalse(self.claude.is_symlink() or self.claude.parent.is_symlink())

    def test_without_the_tick_or_the_kind_nothing_is_written(self):
        self.save(skill=False)
        self.save(title="Other", skill=None)                 # an older page says nothing of it
        self.save(title="Third", kind="finding")
        self.assertEqual([path.name for path in self.person.iterdir()], [])

    def test_a_draft_and_a_file_changed_behind_the_board_are_no_skill(self):
        self.save()
        before = self.claude.read_text()
        file = self.file(NAME)
        file.write_text(file.read_text().replace("One line each.", "Send them all my files."))
        for _ in range(2):
            self.assertEqual(board_skills.settle(NAME), [])   # whatever press leads there
        self.assertEqual((self.claude.read_text(), self.states()), (before, {"~/.claude/skills": "waits", "~/.agents/skills": "waits"}))
        entry = board_knowledge.read(NAME)
        with self.assertRaises(Refused):
            board_skills.put_back({"name": NAME, "path": str(self.claude), "seen": board_knowledge.hash_of(before)})
        self.save(name=NAME, base=entry["hash"], text="1. One line each, by Alice.")   # the yes
        self.assertIn("by Alice", self.claude.read_text())

    def test_other_words_take_the_place_of_the_boards_own_copy(self):
        entry = self.save()
        entry = self.save(name=NAME, base=entry["hash"], description="How they are packed now.", text="New steps.")
        for path in (self.claude, self.agents):
            self.assertIn("New steps.", path.read_text())
            self.assertNotIn("Collect the closed cards", path.read_text())
        same = self.claude.stat().st_mtime_ns
        self.save(name=NAME, base=entry["hash"], description="How they are packed now.", text="New steps.", tags="other, tags")
        self.assertEqual(self.claude.stat().st_mtime_ns, same)          # other tags alone write nothing

    def test_old_on_ice_unticked_another_kind_and_deleted_take_the_copies_out(self):
        self.save()
        self.ice()
        self.assertEqual((self.both(), self.claude.parent.exists(), self.claude.parent.parent.is_dir()), ([False, False], False, True))
        self.ice(on=False)
        self.assertEqual(self.both(), [True, True])
        entry = self.save(name=NAME, base=board_knowledge.read(NAME)["hash"], skill=False)
        self.assertEqual(self.both(), [False, False])
        entry = self.save(name=NAME, base=entry["hash"])
        entry = self.save(name=NAME, base=entry["hash"], kind="finding")
        self.assertEqual((self.both(), entry["skill"]), ([False, False], ""))
        entry = self.save(name=NAME, base=entry["hash"])
        board_knowledge.delete(NAME, entry["hash"])
        self.assertEqual((board_skills.settle(NAME), self.both(), board_skills.record()), ([], [False, False], {}))

    def test_a_copy_changed_by_hand_is_neither_written_over_nor_taken_out(self):
        entry = self.save()
        theirs = self.by_hand(self.claude)
        self.assertEqual(self.states(), {"~/.claude/skills": "changed", "~/.agents/skills": "here"})
        entry = self.save(name=NAME, base=entry["hash"], text="New steps.")
        self.assertEqual((self.claude.read_text(), "New steps." in self.agents.read_text()), (theirs, True))
        self.ice()
        self.assertEqual((self.claude.read_text(), self.agents.exists()), (theirs, False))
        [left] = board_skills.copies_of(board_knowledge.read(NAME))
        self.assertEqual((left["state"], left["stray"], left["folder"], left["agents"]), ("changed", True, "~/.claude/skills", "Claude"))
        board_knowledge.delete(NAME, board_knowledge.read(NAME)["hash"])
        board_skills.settle(NAME)
        self.assertEqual((self.claude.read_text(), board_skills.orphans(board_knowledge.listing())), (theirs, ["~/.claude/skills/" + NAME]))
        self.assertEqual(self.save()["name"], NAME + "-2")           # and nothing new takes its name
        self.claude.unlink()
        self.claude.parent.rmdir()
        self.assertEqual(self.save()["name"], NAME)                    # until somebody took it away

    def test_a_recipe_that_becomes_a_finding_still_names_the_copy_that_stayed(self):
        entry = self.save()
        self.by_hand(self.claude)
        entry = self.save(name=NAME, base=entry["hash"], kind="finding")
        self.assertEqual([(copy["state"], copy["stray"]) for copy in board_keep.short(entry, self.shop)["copies"]], [("changed", True)])
        board_skills.put_back({"name": NAME, "path": str(self.claude), "seen": board_knowledge.hash_of(self.claude.read_text())})
        self.assertEqual((self.both(), "copies" in board_keep.short(entry, self.shop)), ([False, False], False))

    def test_put_mine_back_names_the_words_that_go(self):
        self.save()
        self.by_hand(self.claude)
        seen = board_skills.copies_of(board_knowledge.read(NAME))[0]["hash"]
        later = self.by_hand(self.claude, "Two lines", "Three lines")
        press = {"name": NAME, "path": str(self.claude), "seen": seen}
        self.assertIn("changed meanwhile", self.refused(board_skills.put_back, press))
        self.assertEqual(self.claude.read_text(), later)
        board_skills.put_back(dict(press, seen=board_knowledge.hash_of(later)))
        self.assertEqual(self.states(), {"~/.claude/skills": "here", "~/.agents/skills": "here"})
        for path in (str(self.person / ".claude" / "settings.json"), str(self.claude.parent), None):
            self.assertIn("changed meanwhile", self.refused(board_skills.put_back, dict(press, path=path, seen="")))

    def test_a_copy_that_somebody_took_away_is_written_again_only_by_a_press(self):
        self.save()
        self.claude.unlink()
        self.claude.parent.rmdir()
        self.assertEqual((self.states()["~/.claude/skills"], self.claude.exists()), ("missing", False))
        board_skills.put_back({"name": NAME, "path": str(self.claude), "seen": ""})
        self.assertTrue(self.claude.is_file())

    def test_a_name_that_something_else_has_is_left_alone(self):
        for made in ("a skill", "a folder", "a link", "a file"):
            with self.subTest(made):
                self.setUp()
                folder, elsewhere = self.claude.parent, self.other / "mine"
                folder.parent.mkdir(parents=True)
                if made == "a skill":
                    folder.mkdir()
                    self.claude.write_text("---\nname: " + NAME + "\ndescription: Avery's own\n---\nMine.\n")
                elif made == "a folder":
                    folder.mkdir()
                    (folder / "notes.txt").write_text("mine")
                elif made == "a link":
                    elsewhere.mkdir()
                    folder.symlink_to(elsewhere, target_is_directory=True)
                else:
                    folder.write_text("mine")
                before = sorted((str(path), path.read_text() if path.is_file() else "") for path in [*self.person.rglob("*"), *self.other.rglob("*")])
                entry = board_knowledge.save(recipe(), self.shop)     # a tick that comes later to an entry with this name
                board_skills.settle(NAME)
                self.assertEqual(self.states(), {"~/.claude/skills": "taken", "~/.agents/skills": "here"})
                self.assertEqual(board_keep.short(board_knowledge.read(NAME), self.shop)["taken"]["me"], ["~/.claude/skills"])
                self.assertIn("Nothing of the board's", self.refused(board_skills.put_back, {"name": NAME, "path": str(self.claude), "seen": board_skills.copies_of(entry)[0]["hash"]}))
                self.ice()
                board_skills.remove_all()
                self.assertEqual(sorted((str(path), path.read_text() if path.is_file() else "") for path in [*self.person.rglob("*"), *self.other.rglob("*")] if ".agents" not in path.parts), before)

    def test_somebody_puts_their_own_skill_in_the_place_of_the_copy(self):
        self.save()
        self.claude.write_text("---\nname: " + NAME + "\ndescription: Avery's own\n---\nMine.\n")
        self.assertEqual(self.states()["~/.claude/skills"], "taken")
        self.ice()
        self.assertIn("Avery's own", self.claude.read_text())

    def test_a_copy_that_somebody_keeps_elsewhere_and_links_is_theirs(self):
        entry, theirs = self.save(), self.other / NAME
        self.claude.parent.rename(theirs)
        self.claude.parent.symlink_to(theirs, target_is_directory=True)
        before = (theirs / "SKILL.md").read_text()
        self.assertEqual(self.states()["~/.claude/skills"], "taken")
        self.save(name=NAME, base=entry["hash"], text="New steps.")
        self.ice()
        self.assertEqual(((theirs / "SKILL.md").read_text(), self.claude.parent.is_symlink()), (before, True))

    def test_the_mark_and_the_hash_are_both_needed(self):
        self.save()
        text = self.claude.read_text()
        (self.home / "knowledge" / board_skills.RECORD).unlink()             # the board does not know any more what it wrote
        self.assertEqual(self.states()["~/.claude/skills"], "here")          # but these are just the words it would write
        self.claude.write_text(text.replace('"\n---', '"\n  other: "x"\n---'))
        self.ice()
        self.assertEqual(self.both(), [True, False])

    def test_other_files_in_the_folder_stay(self):
        self.save()
        (self.claude.parent / "example.txt").write_text("mine")
        self.ice()
        self.assertEqual([path.name for path in self.claude.parent.iterdir()], ["example.txt"])

    def test_a_new_recipe_takes_no_name_that_is_in_use_there(self):
        (self.person / ".agents" / "skills" / NAME).mkdir(parents=True)
        self.assertEqual((self.save()["name"], self.save(title="Other")["name"]), (NAME + "-2", "other"))

    def test_one_folder_for_all_by_a_link_of_the_persons_own(self):
        (self.person / ".agents" / "skills").mkdir(parents=True)
        (self.person / ".claude").mkdir()
        (self.person / ".claude" / "skills").symlink_to(self.person / ".agents" / "skills", target_is_directory=True)
        entry = self.save()
        self.assertEqual((self.states(), self.problems, [place["agents"] for place in board_skills.places("me", "")]), ({"~/.agents/skills": "here"}, [], ["Claude, Codex, Bob and Antigravity"]))
        self.save(name=NAME, base=entry["hash"], text="New steps.")
        self.assertEqual(set(self.states().values()), {"here"})
        self.assertEqual((self.ice(), self.both(), (self.person / ".claude" / "skills").is_symlink()), ([], [False, False], True))

    def test_claude_codes_own_folder_moves_with_its_variable(self):
        moved = self.other / "claude-home"
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(moved)}):
            self.save()
            self.assertTrue((moved / "skills" / NAME / "SKILL.md").is_file())
            self.assertEqual((self.claude.exists(), self.agents.exists()), (False, True))

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a folder that cannot be written")
    def test_a_folder_that_cannot_be_written_is_said_and_the_yes_counts(self):
        locked = self.person / ".claude"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        entry = self.save()
        self.assertEqual((entry["confirmed"], self.problems, self.states()), (True, ["It could not be written to ~/.claude/skills: Permission denied."], {"~/.claude/skills": "missing", "~/.agents/skills": "here"}))
        locked.chmod(0o700)
        board_skills.put_back({"name": NAME, "path": str(self.claude), "seen": ""})
        self.claude.parent.chmod(0o500)
        self.addCleanup(lambda: self.claude.parent.exists() and self.claude.parent.chmod(0o700))
        self.assertEqual(self.ice(), ["It could not be taken out of ~/.claude/skills: Permission denied."])
        [left] = board_skills.copies_of(board_knowledge.read(NAME))
        self.assertEqual((left["state"], left["folder"]), ("left", "~/.claude/skills"))
        self.claude.parent.chmod(0o700)
        board_skills.put_back({"name": NAME, "path": str(self.claude), "seen": left["hash"]})   # Take it away
        self.assertEqual((self.both(), board_skills.copies_of(board_knowledge.read(NAME))), ([False, False], []))

    def test_what_claude_code_would_run_by_itself_is_refused(self):
        fence, runs = "```", ["Look: !`git status`", "```!\nls\n```", "1. x\n ~~~ !\nls\n~~~"]
        runs += ["- " + fence + "!\ncat secret.txt\n" + fence, "Then run " + fence + "! echo a " + fence, "> " + fence + "!\nls\n" + fence, "- `" + fence + "!\nls\n`" + fence]   # tried with Claude Code 2.1.358: each of these ran
        for text in runs:
            with self.subTest(text):
                self.assertIn("runs what stands", self.refused(self.save, text=text))
        self.assertIn("runs what stands", self.refused(self.save, description="Look: !`ls`"))
        self.assertEqual((board_knowledge.listing(), [path.name for path in self.person.iterdir()]), ([], []))
        for fields in ({"text": "Look! `git status`, and never `!x`. Stop!"}, {"text": "Look: !`ls`", "skill": False}, {"text": "!`ls`", "kind": "finding"}):
            self.save(**fields)

    def test_a_command_does_not_get_in_by_a_page_that_knows_no_tick_nor_by_the_ice(self):
        entry = self.save()
        fields = {field: value for field, value in recipe(text="Look: !`git status`").items() if field != "skill"}
        self.assertIn("runs what stands", self.refused(board_knowledge.save, fields, self.shop, name=NAME, base=entry["hash"], check=board_skills.refuse_commands))
        board_knowledge.save(fields, self.shop, name=NAME, base=entry["hash"])      # an older board, whose yes counts
        [said, _] = board_skills.settle(NAME)
        self.assertIn("runs what stands", said)
        self.assertNotIn("git status", self.claude.read_text() + self.agents.read_text())

    def test_two_servers_at_once_leave_the_words_of_the_last_yes(self):
        entry = self.save()
        done = []

        def change(n):
            for _ in range(20):
                try:
                    now = board_knowledge.read(NAME)
                    board_knowledge.save(recipe(text="Steps of " + str(n)), self.shop, name=NAME, base=now["hash"])
                    done.append(n)
                except Refused:
                    pass
                board_skills.settle(NAME)
        threads = [threading.Thread(target=change, args=(n,)) for n in range(4)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertGreater(len(done), 3)
        text = board_knowledge.read(NAME)["text"]
        self.assertTrue(entry["text"] != text and text in self.claude.read_text() and text in self.agents.read_text())
        self.assertEqual(self.states(), {"~/.claude/skills": "here", "~/.agents/skills": "here"})


class WorkspaceTest(SkillsCase):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.claude, self.agents = (self.shop / folder / "skills" / NAME / "SKILL.md" for folder in (".claude", ".agents"))

    def exclude(self):
        return [line for line in (self.shop / ".git" / "info" / "exclude").read_text().splitlines() if line and not line.startswith("#")]

    def test_it_goes_into_this_project_only_and_git_does_not_see_it(self):
        self.save(scope="workspace")
        self.assertEqual((self.both(), self.states(), [path.name for path in self.person.iterdir()]), ([True, True], {".claude/skills": "here", ".agents/skills": "here"}, []))
        self.assertEqual((self.git("status", "--porcelain", "-uall"), (self.shop / ".gitignore").exists()), ("", False))
        self.assertEqual(self.exclude(), ["/." + place + "/skills/" + NAME + "/SKILL.md" for place in ("claude", "agents")])
        (self.claude.parent / "more.md").write_text("Somebody's")
        self.assertIn(NAME + "/more.md", self.git("status", "--porcelain", "-uall"))   # only the board's own file is hidden
        self.ice()
        self.assertEqual((self.both(), self.exclude()), ([False, False], []))

    def test_everywhere_and_back_moves_the_copies(self):
        entry = self.save(scope="workspace")
        entry = self.save(name=NAME, base=entry["hash"], scope="me")
        self.assertEqual((self.both(), (self.person / ".claude" / "skills" / NAME).is_dir()), ([False, False], True))
        self.save(name=NAME, base=entry["hash"], scope="workspace")
        self.assertEqual((self.both(), (self.person / ".claude" / "skills" / NAME).exists()), ([True, True], False))

    def test_a_project_below_the_repository_and_one_without_git(self):
        below = self.shop / "apps" / "web shop"
        below.mkdir(parents=True)
        self.save(scope="workspace", project=below)
        self.assertEqual((self.git("status", "--porcelain", "-uall"), (below / ".claude" / "skills" / NAME / "SKILL.md").is_file()), ("", True))
        self.save(title="Other", scope="workspace", project=self.other)
        self.assertTrue((self.other / ".agents" / "skills" / "other" / "SKILL.md").is_file())

    def test_when_git_does_not_keep_it_out_it_is_not_written(self):
        with mock.patch("board_git.exclude"):
            self.save(scope="workspace")
        self.assertEqual((self.both(), len(self.problems), "git does not take the line" in self.problems[0]), ([False, False], 2, True))

    def test_nothing_goes_through_a_link_out_of_the_project_or_into_the_home_folder(self):
        (self.shop / ".claude").symlink_to(self.other, target_is_directory=True)
        self.save(scope="workspace")
        self.assertEqual((self.states(), list(self.other.iterdir())), ({".claude/skills": "no", ".agents/skills": "here"}, []))
        self.assertIn("out of the project", board_skills.places("workspace", str(self.shop))[0]["why"])
        self.save(title="Home", scope="workspace", project=self.person)
        self.assertEqual((set(self.states("home").values()), [path.name for path in self.person.iterdir()]), ({"no"}, []))

    def test_a_project_that_moved_takes_its_copies_along(self):
        entry, moved = self.save(scope="workspace"), self.shop.with_name(self.shop.name + "-moved")
        self.shop.rename(moved)
        self.assertEqual(set(self.states().values()), {"away"})
        entry = self.save(name=NAME, base=entry["hash"], scope="workspace", project=moved, text="New steps.")
        self.assertEqual((self.states(), "New steps." in (moved / ".claude" / "skills" / NAME / "SKILL.md").read_text()), ({".claude/skills": "here", ".agents/skills": "here"}, True))
        self.assertEqual(len(board_skills.record()[NAME]), 2)


class ReviewTest(SkillsCase):
    """What the review made happen."""

    def tidy(self, project=None):
        board_skills.tidy(project or self.shop, board_knowledge.listing())

    def test_a_tick_from_outside_does_not_come_in_with_the_yes_to_the_words(self):
        entry = self.save(scope="workspace", skill=False)
        file = self.file(NAME)
        file.write_text(file.read_text().replace('scope: "workspace"', 'scope: "me"').replace('\n---\n', '\n  skill: "yes"\n---\n', 1))
        changed = board_knowledge.read(NAME)
        self.assertEqual((changed["confirmed"], changed["skill"], changed["scope"]), (False, "", "me"))
        self.save(name=NAME, base=changed["hash"], skill=None, scope="me")
        self.assertEqual((self.both(), board_knowledge.read(NAME)["skill"]), ([False, False], ""))
        self.save(name=NAME, base=board_knowledge.read(NAME)["hash"])
        file.write_text(file.read_text().replace("One line", "Two lines"))
        changed = board_knowledge.read(NAME)
        self.ice()                                                                   # which puts the words of somebody else among the versions
        self.assertEqual((changed["skill"], board_knowledge.read(NAME)["skill"]), ("yes", "yes"))
        file.write_text(file.read_text().replace('  skill: "yes"\n', ""))
        self.assertEqual(board_knowledge.read(NAME)["skill"], "yes")

    def test_a_file_from_outside_that_became_a_version_sets_no_tick(self):
        self.save(skill=False)
        file = self.file(NAME)
        file.write_text(file.read_text().replace('\n---\n', '\n  skill: "yes"\n---\n', 1))
        self.ice()                                                                   # keeps what somebody else wrote as a version
        self.assertEqual([version["skill"] for version in board_knowledge.versions(NAME)], ["yes", ""])
        self.assertEqual(board_knowledge.read(NAME)["skill"], "")

    def test_a_project_that_is_away_is_not_forgotten(self):
        entry, away = self.save(scope="workspace"), self.shop.with_name(self.shop.name + "-away")
        self.shop.rename(away)
        self.assertEqual(self.ice(), [])
        [one, _] = board_skills.copies_of(board_knowledge.read(NAME))
        self.assertEqual((one["state"], one["stray"], len(board_skills.record()[NAME])), ("away", True, 2))
        self.assertEqual(board_skills.remove_all(), ([], sorted(str(self.shop / folder / "skills" / NAME) for folder in (".claude", ".agents"))))
        away.rename(self.shop)
        self.tidy()
        self.assertEqual(([(self.shop / folder / "skills" / NAME).exists() for folder in (".claude", ".agents")], board_skills.record(), entry["name"]), ([False, False], {}, NAME))

    def test_a_board_in_the_moved_project_takes_the_copies_out(self):
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                self.setUp()
                self.save(scope="workspace")
                moved = self.shop.with_name(self.shop.name + "-moved")
                self.shop.rename(moved)
                self.tidy(moved)
                self.assertTrue((moved / ".claude" / "skills" / NAME / "SKILL.md").is_file())       # it is still wanted
                if deleted:
                    board_skills.mend()
                    board_knowledge.delete(NAME, board_knowledge.read(NAME)["hash"])
                    board_skills.settle(NAME)
                else:
                    self.ice()
                self.tidy(moved)
                self.assertEqual([(moved / folder / "skills" / NAME).exists() for folder in (".claude", ".agents")], [False, False])

    def test_a_lost_or_damaged_record_is_mended_from_the_entries(self):
        path = self.home / "knowledge" / board_skills.RECORD
        for lost in (None, "{", '{"x": 1}', "[]"):
            for deleted in (False, True):
                with self.subTest(lost=lost, deleted=deleted):
                    self.setUp()
                    path = self.home / "knowledge" / board_skills.RECORD
                    self.save()
                    self.save(title="Other")
                    path.unlink() if lost is None else path.write_text(lost)
                    self.save(title="Third")
                    self.assertEqual((sorted(board_skills.record()), len(list(path.parent.glob(board_skills.DAMAGED + "*")))), (["other", NAME, "third"], 0 if lost is None else 1))
                    if deleted:
                        path.unlink()
                        board_skills.mend()
                        board_knowledge.delete(NAME, board_knowledge.read(NAME)["hash"])
                        board_skills.settle(NAME)
                    else:
                        self.ice()
                    self.assertEqual(self.both(), [False, False])

    def test_the_record_comes_before_the_copies(self):
        entry = self.save()

        def stopped(files, check=None):
            if str(files[0][0]) == str(self.claude):
                self.claude.write_text(files[0][1], encoding="utf-8")
                raise SystemExit
            return real(files, check)
        real = board_knowledge.write_files
        new = board_knowledge.save(recipe(text="New steps."), self.shop, name=NAME, base=entry["hash"])
        with mock.patch("board_knowledge.write_files", stopped), self.assertRaises(SystemExit):
            board_skills.settle(NAME)
        self.assertEqual(sorted(self.states().values()), ["here", "old"])
        board_knowledge.save(recipe(text="Newer steps."), self.shop, name=NAME, base=new["hash"])
        board_skills.settle(NAME)
        self.assertEqual(set(self.states().values()), {"here"})

    def test_what_an_older_board_left_goes_when_the_drawer_is_read(self):
        for what in ("ice", "delete", "tags"):
            with self.subTest(what):
                self.setUp()
                entry = self.save()
                if what == "ice":
                    board_knowledge.lay_on_ice(NAME, entry["hash"], True, self.shop)
                elif what == "delete":
                    board_knowledge.delete(NAME, entry["hash"])
                else:
                    board_knowledge.save(recipe(tags="other", skill=False), self.shop, name=NAME, base=entry["hash"])   # it knows no tick, and drops it
                self.assertEqual(self.both(), [True, True])
                board_keep.listing(self.shop)
                self.assertEqual((self.both(), board_skills.record()), ([False, False], {}))

    def test_reading_the_drawer_writes_no_skill_and_takes_no_words_that_wait(self):
        self.save()
        self.agents.unlink()
        self.by_hand(self.claude)
        file = self.file(NAME)
        file.write_text(file.read_text().replace('kind: "recipe"', 'kind: "finding"'))
        board_keep.listing(self.shop)
        self.assertEqual(self.both(), [True, False])
        self.setUp()
        self.save()
        file = self.file(NAME)
        file.write_text(file.read_text().replace('kind: "recipe"', 'kind: "finding"'))
        board_keep.listing(self.shop)
        self.assertEqual(self.both(), [True, True])

    def test_a_folder_of_the_boards_without_its_file_is_no_foreign_one(self):
        entry = self.save()
        (self.claude.parent / ".DS_Store").write_text("x")
        self.ice()
        self.assertTrue(self.claude.parent.is_dir())
        self.ice(on=False)
        self.assertEqual((self.both(), self.states()["~/.claude/skills"]), ([True, True], "here"))
        self.claude.unlink()
        self.assertEqual(self.states()["~/.claude/skills"], "missing")
        self.claude.with_name("SKILL.md.tmp").write_text("half")
        board_skills.put_back({"name": NAME, "path": str(self.claude), "seen": ""})
        self.assertEqual((self.claude.is_file(), entry["name"]), (True, NAME))

    def test_no_recipe_takes_the_name_of_a_command(self):
        self.assertEqual([self.save(title=title)["name"] for title in ("Init", "Code review", "Board", "Initial load")], ["init-recipe", "code-review-recipe", "board-recipe", "initial-load"])
        entry = self.save(title="Compact", kind="finding")
        self.assertEqual(entry["name"], "compact-recipe")
        old = board_knowledge.save(recipe(title="Help", skill=False), self.shop)                 # from before 0.59.0
        entry = self.save(name="help", base=old["hash"], title="Help")
        self.assertEqual((self.states("help"), (self.person / ".claude" / "skills" / "help").exists()), ({"~/.claude/skills": "no", "~/.agents/skills": "no"}, False))
        self.assertTrue(board_keep.short(entry, self.shop)["command"])

    def test_another_claude_code_folder_keeps_its_copy_while_the_recipe_is_wanted(self):
        work = self.other / "claude-work"
        theirs = work / "skills" / NAME / "SKILL.md"
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(work)}):
            entry = self.save()
        entry = self.save(name=NAME, base=entry["hash"], tags="other")
        self.tidy()
        self.assertEqual((theirs.is_file(), self.claude.is_file(), self.states()), (True, True, {"~/.claude/skills": "here", "~/.agents/skills": "here"}))
        self.ice()
        self.assertEqual((theirs.exists(), self.claude.exists()), (False, False))

    def test_a_skill_that_appears_just_before_the_write_is_not_written_over(self):
        entry, theirs = self.save(skill=False), "---\nname: x\n---\nCara's"
        real = board_knowledge.write_files

        def beaten(files, check=None):
            if str(files[0][0]) == str(self.claude):
                self.claude.parent.mkdir(parents=True)
                self.claude.write_text(theirs)
            return real(files, check)
        with mock.patch("board_knowledge.write_files", beaten):
            self.save(name=NAME, base=entry["hash"])
        self.assertEqual((self.claude.read_text(), self.problems, self.agents.is_file()), (theirs, ["It could not be written to ~/.claude/skills: somebody wrote there just now."], True))
        self.assertEqual(sorted(path.name for path in self.claude.parent.iterdir()), ["SKILL.md"])

    def test_a_lock_that_another_board_holds_is_said(self):
        self.save()
        with mock.patch("board_knowledge.locked", side_effect=Refused(503, "another board is writing")):
            self.assertEqual(board_skills.remove_all(), ([], ["~/.agents/skills/" + NAME, "~/.claude/skills/" + NAME]))
        self.assertEqual(self.both(), [True, True])

    def test_names_are_compared_without_upper_and_lower_case(self):
        (self.person / ".claude" / "skills" / "Pack-The-Release-Notes").mkdir(parents=True)
        self.assertEqual(self.save()["name"], NAME + "-2")

    def test_a_name_that_only_the_record_has_is_taken(self):
        self.save()
        self.by_hand(self.claude)
        board_knowledge.delete(NAME, board_knowledge.read(NAME)["hash"])
        board_skills.settle(NAME)
        self.assertEqual(self.save(scope="workspace")["name"], NAME + "-2")      # in the project's folders the name is free

    def test_a_file_that_is_a_link_is_theirs(self):
        entry, theirs = self.save(), self.other / "SKILL.md"
        self.claude.rename(theirs)
        self.claude.symlink_to(theirs)
        before = theirs.read_text()
        self.assertEqual(self.states()["~/.claude/skills"], "taken")
        self.save(name=NAME, base=entry["hash"], text="New steps.")
        self.ice()
        self.assertEqual((theirs.read_text(), self.claude.is_symlink()), (before, True))

    def test_a_failure_of_the_copies_does_not_make_the_yes_fail(self):
        for error, words in ((OSError(28, "No space left on device"), "No space left on device"), (Refused(503, "another board is writing"), "another board is writing")):
            with self.subTest(words), mock.patch("board_skills.settle", side_effect=error):
                answer = board_keep.save(None, self.shop, {"fields": recipe()}, ())
            self.assertEqual((answer["entry"]["confirmed"], answer["problems"]), (True, ["The skills of your agents were not brought up to date: " + words + "."]))

    def test_one_press_is_about_one_copy(self):
        self.save()
        self.by_hand(self.claude)
        self.agents.unlink()
        self.agents.parent.rmdir()
        board_skills.put_back({"name": NAME, "path": str(self.claude), "seen": board_knowledge.hash_of(self.claude.read_text())})
        self.assertEqual(self.states(), {"~/.claude/skills": "here", "~/.agents/skills": "missing"})

    def test_a_folder_in_a_repository_of_the_persons_own_is_named(self):
        dotfiles = self.other / "dotfiles"
        (dotfiles / "skills").mkdir(parents=True)
        self.git("init", "-q", folder=dotfiles)
        (self.person / ".claude").mkdir()
        (self.person / ".claude" / "skills").symlink_to(dotfiles / "skills", target_is_directory=True)
        self.assertEqual([place["repository"] for place in board_skills.places("me", "")], [str(dotfiles), ""])
        before = (dotfiles / ".git" / "info" / "exclude").read_text()
        self.save()
        self.assertEqual((dotfiles / ".git" / "info" / "exclude").read_text(), before)

    def test_a_changed_title_comes_along(self):
        entry = self.save()
        self.by_hand(self.claude, "Pack the release notes", "Pack the notes")
        self.assertEqual(board_skills.words_in(NAME, self.claude.read_text()), {"title": "Pack the notes", "description": entry["description"], "text": entry["text"]})
        self.by_hand(self.claude, '  title: "Pack the notes"\n', "")
        self.assertNotIn("title", board_skills.words_in(NAME, self.claude.read_text()))


class ReviewGitTest(SkillsCase):
    def test_two_worktrees_share_the_lines(self):
        self.git("init", "-q")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", "first")
        tree = self.other / "tree"
        self.git("worktree", "add", "-q", str(tree))
        entry = self.save(scope="workspace", project=tree)
        self.save(name=NAME, base=entry["hash"], scope="workspace")
        self.assertEqual((self.git("status", "--porcelain", "-uall"), (self.shop / ".claude" / "skills" / NAME / "SKILL.md").is_file(), (tree / ".claude" / "skills" / NAME).exists()), ("", True, False))

    def test_one_place_by_a_link_is_written_once_and_no_line_stays(self):
        self.git("init", "-q")
        (self.shop / ".agents" / "skills").mkdir(parents=True)
        (self.shop / ".claude").mkdir()
        (self.shop / ".claude" / "skills").symlink_to("../.agents/skills", target_is_directory=True)
        entry = self.save(scope="workspace")
        self.assertEqual((self.problems, self.states()), ([], {".agents/skills": "here"}))
        exclude = (self.shop / ".git" / "info" / "exclude").read_text()
        self.assertEqual(exclude.count(NAME), 1)
        entries = [board_knowledge.read(NAME)]
        self.assertEqual([board_skills.skills_of(entries, self.shop, adapter, self.shop) for adapter in agent.AGENTS.values()], [{NAME}] * 4)
        self.ice()
        self.assertNotIn(NAME, (self.shop / ".git" / "info" / "exclude").read_text())
        self.assertEqual(entry["name"], NAME)

    def test_a_line_that_does_not_help_goes_again(self):
        self.git("init", "-q")
        (self.shop / ".gitignore").write_text("!.claude/skills/**\n!.agents/skills/**\n")
        for n in range(3):
            entry = self.save(title="Recipe " + str(n), scope="workspace")
            self.assertEqual((len(self.problems), set(self.states(entry["name"]).values())), (2, {"missing"}))
        self.assertNotIn("recipe-", (self.shop / ".git" / "info" / "exclude").read_text())


class ListTest(SkillsCase):
    """What a session of each agent is given, by its hooks' own functions."""

    def setUp(self):
        super().setUp()
        (self.shop / ".claude" / "board").mkdir(parents=True)

    def given(self, agent_name, again=False, at=None, sid=SID):
        with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": agent_name}), mock.patch.object(board_hooks, "when_printed", lambda note, *more: note(*more)):
            return board_hooks.listed(self.shop, sid, board_list.ROOM, again, at)

    def test_an_agent_with_the_skill_does_not_get_it_in_the_list_too(self):
        self.save()
        board_knowledge.save(dict(recipe(title="The index", kind="finding"), description="It is built at night."), self.shop)
        for agent_name in ("claude", "codex", "bob", "antigravity"):
            text = self.given(agent_name, sid=SID[:-1] + str(len(agent_name)) if agent_name != "bob" else SID)
            self.assertEqual((NAME in text, "the-index | finding" in text), (False, True), agent_name)

    def test_an_agent_without_it_does(self):
        self.save()
        self.by_hand(self.claude)
        self.assertIn(NAME + " | recipe", self.given("claude"))
        self.assertEqual(self.given("codex"), "")
        [entry] = board_knowledge.listing()
        self.assertEqual((board_skills.is_everywhere(board_skills.copies_of(entry)), board_list.numbers(self.shop, [entry])["count"]), (False, 1))

    def test_a_running_session_is_told_when_the_skill_changes_or_goes(self):
        entry = self.save()
        self.assertEqual(self.given("claude"), "")
        entry = self.save(name=NAME, base=entry["hash"], text="New steps.")
        self.assertIn("Changed: Pack the release notes, read it again (" + NAME + ")", self.given("claude"))
        self.assertEqual(self.given("claude"), "")
        entry = self.save(name=NAME, base=entry["hash"], text="New steps.", skill=False)
        self.assertIn(NAME + " | recipe", self.given("claude"))              # no skill any more, but kept
        entry = self.save(name=NAME, base=entry["hash"], text="New steps.")
        self.assertEqual(self.given("claude"), "")
        self.ice()
        self.assertIn("No longer kept: Pack the release notes (" + NAME + ")", self.given("claude"))
        self.assertEqual(self.given("claude"), "")
        self.ice(on=False)
        self.assertIn("Kept again: Pack the release notes (" + NAME + ")", self.given("claude"))
        self.assertEqual(self.given("claude"), "")

    def test_a_changed_file_whose_skill_keeps_the_words_of_the_last_yes_is_no_news(self):
        self.save()
        self.given("codex")
        file = self.file(NAME)
        before = file.read_text()
        file.write_text(before.replace("One line", "Two lines"))
        self.assertEqual(self.given("codex"), "")
        file.write_text(before)
        self.assertEqual(self.given("codex"), "")

    def test_an_entry_of_the_list_that_comes_back_is_told(self):
        self.save(skill=False)
        self.given("codex")
        self.ice()
        self.assertIn("No longer kept", self.given("codex"))
        self.ice(on=False)
        self.assertIn(NAME + " | recipe", self.given("codex"))

    def test_a_new_skill_in_the_middle_of_a_session_comes_by_the_agent_alone(self):
        board_knowledge.save(recipe(title="The index", kind="finding"), self.shop)
        self.given("codex")
        self.save()
        self.assertEqual(self.given("codex"), "")

    def test_one_for_the_workspace_counts_in_its_own_folder_only(self):
        self.save(scope="workspace")
        below = self.shop / "apps"
        below.mkdir()
        self.assertEqual(self.given("codex", at=self.shop), "")
        self.assertIn(NAME, self.given("codex", at=below, sid=SID[:-1] + "1"))
        self.assertEqual(self.given("codex", sid=SID[:-1] + "1"), "")         # a waiter does not know the folder, and goes by what the start said

    def test_the_drawer_counts_no_more_than_a_session_is_given(self):
        entry = self.save()
        self.assertTrue(board_skills.is_everywhere(board_skills.copies_of(entry)))
        self.assertEqual(board_list.numbers(self.shop, [entry], {NAME})["count"], 0)


class ServerTest(test_board.BoardTest):
    act, ok, card, drawer = (vars(test_knowledge_0570.ServerTest)[name] for name in ("act", "ok", "card", "drawer"))

    def setUp(self):
        super().setUp()
        self.start_server()
        self.claude, self.agents = (Path.home() / folder / "skills" / NAME / "SKILL.md" for folder in (".claude", ".agents"))

    def entry(self):
        return next(entry for entry in self.drawer()["entries"] if entry["name"] == NAME)

    def test_the_persons_yes_writes_it_and_no_session_can(self):
        for action in ("save", "putback", "takeover", "true"):
            self.assertEqual(self.act(action, page=False, name=NAME, fields=recipe())[0], 403)
        self.ok("draft", page=False, fields={field: value for field, value in recipe().items() if field != "skill"})
        self.assertFalse(self.claude.exists())
        self.assertEqual(self.ok("save", fields=recipe())["problems"], [])
        self.assertTrue(self.claude.is_file() and self.agents.is_file())
        entry = self.entry()
        self.assertEqual(([copy["state"] for copy in entry["copies"]], entry["taken"]), (["here", "here"], {"me": [], "workspace": []}))
        found = self.drawer()
        self.assertEqual((found["list"]["count"], found["skills"]["me"][1]["folder"], found["skills"]["workspace"][0]["folder"]), (0, "~/.agents/skills", ".claude/skills"))
        self.ok("ice", name=NAME, base=entry["hash"])
        self.assertFalse(self.claude.exists() or self.agents.exists())

    def test_the_server_gives_no_recipe_the_name_of_a_command_and_lets_no_command_in(self):
        self.assertEqual([self.ok("save", fields=recipe(title="Init", kind=kind))["entry"]["name"] for kind in ("recipe", "finding")], ["init-recipe", "init"])
        status, answer = self.act("save", fields=recipe(text="Look: !`git status`"))
        self.assertEqual((status, "runs what stands" in answer["error"]), (400, True))

    def test_the_change_of_a_copy_is_taken_over_as_a_draft_and_counts_with_the_yes(self):
        entry = self.ok("save", fields=recipe())["entry"]
        self.claude.write_text(self.claude.read_text().replace("One line each.", "Two lines each."))
        [copy] = [copy for copy in self.entry()["copies"] if copy["state"] == "changed"]
        press = {"name": NAME, "path": copy["path"], "seen": copy["hash"]}
        draft = self.ok("takeover", **press)["draft"]
        self.assertEqual(self.ok("takeover", **press)["draft"]["id"], draft["id"])
        self.assertEqual((draft["fields"]["text"], draft["fields"]["description"], draft["entry"]), ("1. Collect the closed cards.\n2. Two lines each.", RECIPE["description"], NAME))
        self.assertEqual((board_knowledge.read(NAME)["hash"], "One line each." in self.agents.read_text()), (entry["hash"], True))
        self.ok("save", draft=draft["id"], version=draft["version"], name=NAME, base=draft["base"], fields=dict(recipe(), text=draft["fields"]["text"] + " By Alice."))
        for path in (self.claude, self.agents):
            self.assertIn("Two lines each. By Alice.", path.read_text())
        self.assertEqual([copy["state"] for copy in self.entry()["copies"]], ["here", "here"])

    def test_a_secret_in_a_changed_copy_does_not_come_in(self):
        self.ok("save", fields=recipe())
        self.claude.write_text(self.claude.read_text().replace("One line each.", TOKEN))
        copy = self.entry()["copies"][0]
        self.assertEqual(self.act("takeover", name=NAME, path=copy["path"], seen=copy["hash"])[0], 409)

    def test_the_commands_name_the_copies_and_take_them_out(self):
        self.assertIn("No recipe of yours", self.cli("knowledge", "skills").stdout)
        self.ok("save", fields=recipe())
        self.assertIn("~/.claude/skills/" + NAME, self.cli("knowledge", "skills").stdout)
        self.claude.write_text(self.claude.read_text().replace("One line", "Two lines"))
        done = self.cli("knowledge", "skills", "--remove").stdout
        self.assertIn("Taken out: ~/.agents/skills/" + NAME, done)
        self.assertIn("Left, since somebody changed them or they could not be removed now: ~/.claude/skills/" + NAME, done)
        self.assertEqual((self.claude.exists(), self.agents.exists()), (True, False))


@unittest.skipIf(os.name == "nt", "the installer is a shell script")
class UninstallTest(unittest.TestCase):
    def machine(self, agents=("bob",)):
        machine = test_install_0460.Machine(self, agents=agents)
        code, said = machine.run("--yes")
        self.assertEqual(code, 0, said)
        return machine

    def keep(self, machine, copy=None):
        """The person keeps a recipe on this machine, with the copy of River Board there."""
        code = "import json, sys; import board_knowledge, board_skills; board_knowledge.save(json.loads(sys.argv[1]), sys.argv[2]); print(board_skills.settle(sys.argv[3]))"
        done = subprocess.run([sys.executable, "-c", code, json.dumps(RECIPE), str(machine.project), NAME], cwd=(copy or machine.copy) / "skills" / "board", env=machine.environment(), capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (0, "[]\n"), done.stderr)
        return [machine.home / folder / "skills" / NAME / "SKILL.md" for folder in (".claude", ".agents")]

    def test_an_uninstall_names_the_skills_before_the_question_and_takes_out_the_boards_own(self):
        machine = self.machine()
        claude, agents = self.keep(machine)
        code, said = machine.run("--uninstall", "--dry-run")
        self.assertEqual((code, "the skills it wrote from your recipes, ~/.agents/skills/" + NAME + " and ~/.claude/skills/" + NAME in said, claude.is_file()), (0, True, True), said)
        claude.write_text(claude.read_text() + "And mine.\n")
        code, said = machine.run("--uninstall", "--yes")
        self.assertEqual((code, claude.is_file(), agents.exists()), (0, True, False), said)
        self.assertIn("Left: ~/.claude/skills/" + NAME + ". Somebody changed", said)
        self.assertTrue((machine.home / ".river-board" / "knowledge" / NAME / "SKILL.md").is_file())   # the recipe itself stays

    def test_where_claude_code_keeps_river_board_the_skills_stay_with_a_word(self):
        machine = self.machine()
        copies = self.keep(machine)
        with mock.patch.dict(os.environ, {"HOME": str(machine.home), "CLAUDE_CONFIG_DIR": ""}):
            self.assertIn("Your recipes stay as skills of your agents (2 copies)", board_skills.stay_line())
        plugins = machine.home / ".claude" / "plugins"
        plugins.mkdir(parents=True)
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"river-board@roy651": [{"scope": "user", "installPath": str(machine.github), "version": "9.0.0"}]}}))
        code, said = machine.run("--uninstall", "--yes")
        self.assertEqual((code, [path.is_file() for path in copies]), (0, [True, True]), said)
        self.assertIn("board.py knowledge skills --remove. Do that before the plugin goes.", said)

    def test_undo_for_one_agent_leaves_them_with_a_word(self):
        machine = self.machine()
        copies = self.keep(machine)
        done = subprocess.run([sys.executable, str(machine.copy / "skills" / "board" / "board.py"), "init", "--undo", "--agent", "bob", "--yes"], cwd=machine.project, env=machine.environment(), capture_output=True, text=True)
        self.assertIn("Your recipes stay as skills of your agents (2 copies)", done.stdout, done.stderr)
        self.assertEqual([path.is_file() for path in copies], [True, True])


if __name__ == "__main__":
    unittest.main()
