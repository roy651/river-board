"""Tests of what the person keeps (0.57.0): the files outside the project, two servers writing at once, the yes that counts for the exact words, the
secret check, the commands of a session, Keep this on the board's server, and the rules each of the four agents gets at its start.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_knowledge_0570.py
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import test_board
from test_board import SKILL, wait_until

import agent
import board_keep
import board_knowledge
from board_cards import Refused

HOOKS = SKILL / "board_hooks.py"
RULE = {"title": "Ask before you delete", "description": "Never delete a file of the shop without asking.", "text": "Why: the pictures have no copy.", "tags": "files, Web Shop", "kind": "rule", "scope": "me"}
TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3


def words(**more):
    return dict(RULE, **more)


class FilesCase(unittest.TestCase):
    def setUp(self):
        self.home, self.shop, self.other, self.person = (Path(os.path.realpath(tempfile.mkdtemp(prefix="know-" + name + "-"))) for name in ("home", "shop", "other", "person"))
        # A recipe can become a skill in the home folder: no test may reach the person's own.
        patch = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.home), "HOME": str(self.person), "CLAUDE_CONFIG_DIR": ""})
        patch.start()
        self.addCleanup(patch.stop)

    def kept(self, name=None, base=None, project=None, **more):
        return board_knowledge.save(words(**more), project or self.shop, name=name, base=base)

    def file(self, name):
        return self.home / "knowledge" / name / "SKILL.md"

    def refused(self, call, *args, **more):
        with self.assertRaises(Refused) as found:
            call(*args, **more)
        return str(found.exception)


class FilesTest(FilesCase):
    def test_an_entry_is_a_file_in_the_agent_skills_form(self):
        entry = board_knowledge.save(words(title='The name "Bob": free, or not?'), self.shop, source={"fromCard": "W12", "fromStream": "w12", "fromBy": "you", "fromDate": "2026-12-27"})
        self.assertEqual(entry["name"], "the-name-bob-free-or-not")
        head = self.file(entry["name"]).read_text().split("---")[1].strip().split("\n")
        self.assertEqual(head[:3], ["name: the-name-bob-free-or-not", 'description: "Never delete a file of the shop without asking."', "metadata:"])
        self.assertIn('  title: "The name \\"Bob\\": free, or not?"', head)
        self.assertIn('  tags: "files, web shop"', head)
        self.assertIn('  from-card: "W12"', head)
        self.assertTrue(all(line.startswith("  ") and line.endswith('"') for line in head[3:]), head)  # text values only, as the format asks
        self.assertEqual([entry[field] for field in ("title", "tags", "text", "confirmed", "version", "fromDate")], ['The name "Bob": free, or not?', ["files", "web shop"], RULE["text"], True, "1", "2026-12-27"])
        if os.name != "nt":
            self.assertEqual(oct(self.file(entry["name"]).stat().st_mode & 0o777), "0o600")

    def test_what_a_text_holds_comes_back_as_it_was(self):
        for text in ("---\nname: other\n---\ntwo", "metadata:\n  kind: rule", "שלום\nand emoji ☕ end", "- a\n  - b\n\n\nlast", ""):
            with self.subTest(text):
                entry = self.kept(text=text, title="Text")
                self.assertEqual((entry["text"], entry["title"], entry["kind"]), (text, "Text", "rule"))

    def test_names_are_new_ones_and_never_leave_the_folder(self):
        self.assertEqual([self.kept(title=title)["name"] for title in ("Ask first", "Ask first!", "../../etc", "x" * 90, "word " * 18)], ["ask-first", "ask-first-2", "etc", "x" * 60, "-".join(["word"] * 12)])
        self.assertRegex(self.kept(title="שלום")["name"], r"^entry-\d{4}-\d\d-\d\d$")
        for name in ("../etc", ".drafts", "a/b", "", "A", "x" * 65):
            self.assertIn("no knowledge item", self.refused(board_knowledge.read, name))

    def test_what_is_wrong_is_said_and_nothing_is_written(self):
        cases = {"the title has 91 characters": {"title": "x" * 91}, "the sentence is missing": {"description": ""}, "the sentence has 500 characters": {"description": "x" * 500}, "the text has 9000 characters": {"text": "x" * 9000},
                 "the kind is": {"kind": "idea"}, "this workspace (workspace)": {"scope": "team"}, "at most 12 tags": {"tags": ",".join("t" + str(n) for n in range(13))}}
        for said, wrong in cases.items():
            with self.subTest(said):
                self.assertIn(said, self.refused(self.kept, **wrong))
        self.assertEqual(board_knowledge.listing(), [])

    def test_a_secret_is_refused_with_its_place_in_an_entry_and_in_a_draft(self):
        for field, place in (("title", "the title"), ("description", "the sentence"), ("text", "the text")):
            with self.subTest(place):
                self.assertEqual(self.refused(self.kept, **{field: "Use " + TOKEN}), "Not saved: " + place + " looks like it holds a GitHub token. Take it out first")
        for tags in ("shop, " + TOKEN, ["shop", TOKEN]):
            self.assertEqual(self.refused(self.kept, tags=tags), "Not saved: the tags look like they hold a GitHub token. Take it out first")
        draft = {"id": board_knowledge.new_id(), "fields": {"title": "x", "text": TOKEN}}
        with board_knowledge.locked():
            self.assertIn("the text looks like it holds", self.refused(board_knowledge.write_draft, draft))
        self.assertEqual((board_knowledge.listing(), board_knowledge.drafts()), ([], []))


class YesTest(FilesCase):
    def test_older_versions_stay_and_a_change_needs_the_words_that_were_seen(self):
        first = self.kept()
        second = self.kept(first["name"], first["hash"], description="Ask before you delete anything.")
        self.assertIn("changed meanwhile", self.refused(self.kept, first["name"], first["hash"], description="From another board"))
        self.assertEqual([(v["n"], v["description"]) for v in board_knowledge.versions(first["name"])], [(2, "Ask before you delete anything."), (1, RULE["description"])])
        self.assertEqual((second["version"], second["confirmed"]), ("2", True))

    def test_a_rule_counts_only_in_the_words_the_person_said_yes_to(self):
        entry = self.kept()
        file = self.file(entry["name"])
        self.assertIn("Never delete a file", board_knowledge.rules_at_start(self.shop)[0])
        file.write_text(file.read_text().replace("Never delete", "Always delete"))
        changed = board_knowledge.read(entry["name"])
        self.assertEqual((changed["confirmed"], board_knowledge.rules_at_start(self.shop)), (False, ("", [])))
        self.assertNotIn(entry["name"], [e["name"] for e in board_keep.asked_for(self.shop, {"find": "delete"})["entries"]])
        # Put on ice and back, the words nobody said yes to are still no rule.
        iced = board_knowledge.lay_on_ice(entry["name"], changed["hash"], True, self.shop)
        back = board_knowledge.lay_on_ice(entry["name"], iced["hash"], False, self.shop)
        self.assertEqual((back["confirmed"], board_knowledge.rules_at_start(self.shop)[0]), (False, ""))
        # Taken back to the words before: a new yes. The others are kept as a version, too.
        self.kept(entry["name"], back["hash"])
        self.assertIn("Never delete a file", board_knowledge.rules_at_start(self.shop)[0])
        self.assertIn("Always delete a file of the shop without asking.", [v["description"] for v in board_knowledge.versions(entry["name"])])

    def test_an_entry_of_another_workspace_stays_there_when_it_is_changed_here(self):
        entry = self.kept(scope="workspace", project=self.other)
        stays = board_knowledge.save(words(scope="workspace", text="Changed"), self.shop, name=entry["name"], base=entry["hash"], elsewhere=True)
        moved = board_knowledge.save(words(scope="workspace"), self.shop, name=entry["name"], base=stays["hash"])
        self.assertEqual([e["workspace"] for e in (stays, moved)], [os.path.realpath(self.other), os.path.realpath(self.shop)])

    def test_the_folder_of_another_entry_brings_no_yes_along(self):
        entry = self.kept()
        (self.home / "knowledge" / "copied").mkdir()
        (self.home / "knowledge" / "copied" / "SKILL.md").write_text(self.file(entry["name"]).read_text())
        self.assertEqual({e["name"]: e["confirmed"] for e in board_knowledge.listing()}, {entry["name"]: True, "copied": False})

    def test_an_entry_on_ice_is_no_rule_and_is_not_found(self):
        entry = self.kept()
        iced = board_knowledge.lay_on_ice(entry["name"], entry["hash"], True, self.shop)
        self.assertEqual((board_knowledge.rules_at_start(self.shop)[0], board_keep.asked_for(self.shop, {"find": "delete"})["entries"]), ("", []))
        edited = self.kept(entry["name"], iced["hash"], text="Another reason")
        self.assertTrue(edited["onIce"])
        back = board_knowledge.lay_on_ice(entry["name"], edited["hash"], False, self.shop)
        self.assertIn("Another reason", board_knowledge.rules_at_start(self.shop)[0])
        self.assertEqual((back["version"], [v["text"] for v in board_keep.one(entry["name"], self.shop)["versions"]]), ("2", [RULE["text"]]))  # laying it aside makes no version


class HarmTest(FilesCase):
    """A disk that is full, files that somebody damaged, and what shall be gone for good."""

    def test_a_write_that_fails_changes_nothing(self):
        entry, real = self.kept(), os.open

        def full(path, *args, **more):
            if ".approved.json.tmp" in str(path):
                raise OSError(28, "No space left on device")
            return real(path, *args, **more)
        with mock.patch.object(board_knowledge.os, "open", full):
            for call in (lambda: self.kept(entry["name"], entry["hash"], text="New words"), lambda: self.kept(title="Another one")):
                with self.assertRaises(OSError):
                    call()
        self.assertEqual([(e["name"], e["text"], e["confirmed"]) for e in board_knowledge.listing()], [(entry["name"], RULE["text"], True)])
        self.assertEqual((sorted(p.name for p in (self.home / "knowledge").iterdir() if not p.name.startswith(".")), len(board_knowledge.versions(entry["name"]))), ([entry["name"]], 1))
        self.assertEqual([p.name for p in (self.home / "knowledge").rglob("*.tmp")], [])

    def test_a_damaged_file_of_yeses_is_set_aside_and_each_entry_asks_again(self):
        first, second = self.kept(title="One"), self.kept(title="Two")
        file = self.home / "knowledge" / ".approved.json"
        torn = file.read_text()[:30]
        file.write_text(torn)
        shown = board_keep.listing(self.shop)
        self.assertEqual([(e["confirmed"], e["why"]) for e in shown["entries"]], [(False, "lost")] * 2)
        [name] = shown["damaged"]
        self.assertEqual(((self.home / "knowledge" / name).read_text(), board_knowledge.rules_at_start(self.shop)[0]), (torn, ""))
        self.assertRegex(name, r"^\.approved\.damaged-\d{20}\.json$")
        self.kept(first["name"], board_knowledge.read(first["name"])["hash"], title="One")
        self.assertEqual({e["name"]: e["confirmed"] for e in board_knowledge.listing()}, {"one": True, "two": False})
        self.kept(second["name"], board_knowledge.read(second["name"])["hash"], title="Two")
        self.assertEqual(board_keep.listing(self.shop)["damaged"], [])   # said until the last yes is there again

    def test_a_file_that_is_no_text_stays_in_the_drawer_and_is_kept(self):
        entry = self.kept()
        file = self.file(entry["name"])
        file.write_bytes(file.read_bytes() + b"\xff\xfe")
        shown = board_keep.listing(self.shop)["entries"][0]
        self.assertEqual((shown["name"], shown["confirmed"], shown["why"], board_knowledge.rules_at_start(self.shop)[0]), (entry["name"], False, "unreadable", ""))
        json.dumps(board_keep.one(entry["name"], self.shop), ensure_ascii=False).encode("utf-8")
        self.kept(entry["name"], shown["hash"])
        self.assertTrue(any(path.read_bytes().endswith(b"\xff\xfe") for path in board_knowledge.version_files(entry["name"]).values()))

    def test_an_entry_goes_for_good_with_its_versions_and_the_drafts_for_it(self):
        entry, stays = self.kept(text="Something private"), self.kept(title="Stays")
        entry = self.kept(entry["name"], entry["hash"], text="Clean")
        with board_knowledge.locked():
            board_knowledge.write_draft({"id": board_knowledge.new_id(), "workspace": "x", "entry": entry["name"], "fields": words()})
            other = board_knowledge.write_draft({"id": board_knowledge.new_id(), "workspace": "x", "entry": "", "fields": words()})
        self.assertIn("changed meanwhile", self.refused(board_knowledge.delete, entry["name"], "old"))
        board_knowledge.delete(entry["name"], entry["hash"])
        self.assertEqual(([e["name"] for e in board_knowledge.listing()], [d["id"] for d in board_knowledge.drafts()], list(board_knowledge.approved())), ([stays["name"]], [other["id"]], [stays["name"]]))
        self.assertEqual([p for p in self.home.rglob("*") if p.is_file() and b"Something private" in p.read_bytes()], [])

    def test_a_long_hebrew_draft_has_room(self):
        with board_knowledge.locked():
            board_knowledge.write_draft({"id": board_knowledge.new_id(), "workspace": "x", "fields": words(text="\u05e9" * 8000)})

    def test_the_drafts_of_a_folder_that_moved_are_shown(self):
        gone, there = str(self.other / "old"), board_knowledge.workspace_of(self.other)
        with board_knowledge.locked():
            for workspace in (gone, there):
                board_knowledge.write_draft({"id": board_knowledge.new_id(), "workspace": workspace, "fields": words()})
        self.assertEqual([d.get("gone") for d in board_keep.listing(self.shop)["drafts"]], [gone])


class TwoServersTest(FilesCase):
    CODE = "import sys; sys.path.insert(0, sys.argv[1]); import board_knowledge as k\nfor n in range(12): k.save({'title': 'Entry', 'description': sys.argv[2] + str(n), 'text': '', 'tags': '', 'kind': 'finding', 'scope': 'me'}, '/tmp')\n"

    def test_two_processes_that_write_at_once_lose_nothing(self):
        running = [subprocess.Popen([sys.executable, "-c", self.CODE, str(SKILL), who], stderr=subprocess.PIPE, text=True) for who in ("a", "b")]
        self.assertEqual([process.communicate(timeout=60)[1] for process in running], ["", ""])
        found = board_knowledge.listing()
        self.assertEqual((len(found), all(e["confirmed"] for e in found)), (24, True))
        self.assertEqual({e["description"] for e in found}, {who + str(n) for who in "ab" for n in range(12)})

    def test_of_two_changes_to_one_entry_one_is_refused(self):
        entry, said, start = self.kept(), [], threading.Barrier(2)

        def change(text):
            start.wait()
            try:
                self.kept(entry["name"], entry["hash"], text=text)
                said.append("kept " + text)
            except Refused as refusal:
                said.append(str(refusal)[:26])
        threads = [threading.Thread(target=change, args=(text,)) for text in ("one", "two")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        self.assertEqual(sorted(line[:4] for line in said), ["This", "kept"], said)
        self.assertEqual("kept " + board_knowledge.read(entry["name"])["text"], next(line for line in said if line.startswith("kept")))


class RulesTest(FilesCase):
    def test_which_rules_hold_where(self):
        self.kept(title="Everywhere")
        self.kept(title="Only the shop", scope="workspace")
        self.kept(title="A decision", kind="decision")
        found = {name: board_knowledge.rules_at_start(folder)[0] for name, folder in (("shop", self.shop), ("other", self.other))}
        self.assertEqual({name: [title in text for title in ("Everywhere", "Only the shop", "A decision")] for name, text in found.items()}, {"shop": [True, True, False], "other": [True, False, False]})
        for part in ("rules of the person you work for", "CLAUDE.md, AGENTS.md", "the file wins", "say on your card", "sub-agent", "  Why: the pictures have no copy."):
            self.assertIn(part, found["shop"])

    def fill(self, project=None, title="Rule", scope="workspace", size=300, leave=0):
        """Rules until one does not fit any more, and their number."""
        for n in range(99):
            try:
                self.kept(title=title + " " + str(n), description="Short " + str(n) + ".", text='"' * 20 + "\n" + "x" * size, scope=scope, project=project)
            except Refused:
                return n
        self.fail("there was room for 99 rules")

    def test_all_rules_together_have_the_room_of_one_output(self):
        kept = self.fill()
        text, given = board_knowledge.rules_at_start(self.shop, ["gone"])
        self.assertEqual((len(given), kept > 10), (kept, True))
        self.assertLessEqual(board_knowledge.size_of(text), board_knowledge.ROOM - board_knowledge.BESIDE)
        self.assertGreater(board_keep.listing(self.shop)["rules"]["percent"], 90)
        self.kept(title="A finding has room", kind="finding")

    def test_a_rule_can_always_be_made_shorter_and_not_longer_when_it_is_full(self):
        self.fill()
        entry = next(e for e in board_knowledge.listing() if e["title"] == "Rule 3")
        shorter = self.kept(entry["name"], entry["hash"], title="Rule 3", description="Short.", text="", scope="workspace")
        self.assertIn("no room for this rule", self.refused(self.kept, entry["name"], shorter["hash"], title="Rule 3", description="Short.", text="x" * 7000, scope="workspace"))

    def test_a_rule_for_everywhere_names_the_workspace_where_it_does_not_fit(self):
        self.fill()
        said = self.refused(self.kept, title="Everywhere", text="x" * 900, project=self.other)
        self.assertIn("in the workspace " + self.shop.name, said)
        self.assertNotIn("everywhere", [e["name"] for e in board_knowledge.listing()])

    def test_a_rule_does_not_come_back_from_the_ice_when_it_is_full(self):
        old = self.kept(title="Old", scope="workspace", text="x" * 900)
        iced = board_knowledge.lay_on_ice(old["name"], old["hash"], True, self.shop)
        self.fill()
        self.assertIn("no room for this rule in this workspace", self.refused(board_knowledge.lay_on_ice, old["name"], iced["hash"], False, self.shop))

    def test_the_same_words_as_title_and_sentence_are_said_once(self):
        entry = self.kept(title="Ask first.", description="Ask first.", text="")
        self.assertEqual((entry["title"], entry["name"], entry["broken"], board_knowledge.rule_line(entry)), ("", "ask-first", False, "- Ask first."))


class FindTest(FilesCase):
    def test_every_word_must_be_there_and_the_title_counts_more(self):
        self.kept(title="Search of the shop", description="It reads the index.", kind="finding", tags="search")
        self.kept(title="The index", description="Built at night.", kind="finding", tags="", text="The search café reads it.")
        find = lambda text: [e["title"] for e in board_keep.asked_for(self.shop, {"find": text})["entries"]]
        self.kept(title="Search, the index of the other", kind="finding", scope="workspace", project=self.other)
        self.assertEqual((find("SEARCH index"), find("cafe"), find("night"), find("nothing index"), find("")), (["Search of the shop", "The index"], ["The index"], ["The index"], [], []))


class HooksTest(test_board.BoardTest):
    """The start of a session and its next prompt, for each of the four agents, through the hook that each of them runs."""

    def rule(self, **more):
        return board_knowledge.save(words(**more), self.project)

    def hook(self, event, name, sid="0123abcd-0000-4000-8000-000000000001", **more):
        fields = {"session_id": sid, "conversationId": sid, "cwd": str(self.project), "workspacePaths": [str(self.project)], "prompt": "Go on", **more}
        environment = {key: value for key, value in os.environ.items() if key not in ("CLAUDECODE", "CLAUDE_PROJECT_DIR", "CLAUDE_CODE_SESSION_ID")}
        done = subprocess.run([sys.executable, str(HOOKS), event, "--agent", name], input=json.dumps(fields), capture_output=True, text=True, timeout=30, cwd=str(self.project), env=environment)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def test_each_agent_gets_the_rules_at_its_start_with_and_without_a_server(self):
        self.rule()
        for with_server in (False, True):
            if with_server:
                self.start_server()
            for name in ("claude", "codex", "bob", "antigravity"):
                with self.subTest(name, server=with_server):
                    said = self.hook("start", name, source="startup")
                    self.assertIn("Never delete a file of the shop without asking.", said)
                    self.assertEqual(self.hook("prompt", name), "")   # given already
                    if name in ("codex", "antigravity"):
                        json.loads(said)

    def test_the_longest_text_goes_out_whole_to_each_agent(self):
        """Claude Code hands a session at most 10,000 characters of what a hook prints. All that the board prints with rules has at most 9,000, for every agent."""
        self.start_server()
        for n in range(60):   # a status that is long, too
            self.write({"op": "set", "collection": "streams", "doc_id": "w" + str(n), "data": {"no": n + 1, "title": "A card with a title that says a lot about its work " * 2, "state": "running"}})
        rules = []
        with self.assertRaises(Refused):
            for n in range(99):
                rules.append(self.rule(title="\u05db\u05dc\u05dc " + str(n), text='Say "no".\n' * 12))
        for name in ("claude", "codex", "bob", "antigravity"):
            for event, more in (("start", {"source": "compact"}), ("prompt", {})):
                with self.subTest(name, event=event):
                    if event == "prompt":
                        self.hook("start", name, source="startup")
                        entry = board_knowledge.read(rules[0]["name"])
                        rules[0] = board_knowledge.save(dict(entry, description="Other words " + name), self.project, name=entry["name"], base=entry["hash"])
                    said = self.hook(event, name, **more)
                    text = self.text_of(name, said)
                    self.assertLessEqual(len(said), 9000)
                    self.assertEqual([rule["title"] for rule in rules if board_knowledge.rule_line(rule) not in text], [])

    @staticmethod
    def text_of(name, said):
        if name in ("claude", "bob"):
            return said
        found = json.loads(said)
        return found["additional_context"] if name == "antigravity" else found["hookSpecificOutput"]["additionalContext"]

    def test_a_rule_that_did_not_go_out_whole_does_not_count_as_given(self):
        import board_hooks
        (self.project / ".claude" / "board").mkdir()
        rules, sid = [self.rule(title="Rule " + str(n), text="x" * 900) for n in range(6)], "0123abcd-0000-4000-8000-000000000003"
        first = board_hooks.rules_for_the_start(self.project, sid, "y" * 5000)
        whole = [rule["title"] for rule in rules if board_knowledge.rule_line(rule) in first]
        self.assertTrue(0 < len(whole) < 6, whole)
        self.assertEqual(len(board_hooks.rules_given(self.project, sid)), len(whole))
        self.assertIn("did not fit here", first)
        then = board_hooks.changed_rules(self.project, sid)
        self.assertEqual([rule["title"] for rule in rules if board_knowledge.rule_line(rule) not in then], [])
        self.assertEqual(board_hooks.changed_rules(self.project, sid), "")

    def test_rules_beside_long_replies_wait_for_the_next_prompt(self):
        import board_hooks
        (self.project / ".claude" / "board").mkdir()
        sid = "0123abcd-0000-4000-8000-000000000004"
        self.rule()
        self.assertIn("They come with your next prompt", board_hooks.changed_rules(self.project, sid, "y" * 8900, board_knowledge.ROOM))
        self.assertIn("Never delete a file", board_hooks.changed_rules(self.project, sid, "short", board_knowledge.ROOM))

    def test_a_session_is_told_that_a_rule_was_taken_back_however_many_started_since(self):
        entry = self.rule()
        self.start_server()
        for name in ("claude", "bob"):
            self.hook("start", name, sid="0123abcd-0000-4000-8000-00000000000" + str(len(name)), source="startup")
        import board_hooks
        for n in range(60):
            board_hooks.rules_for_the_start(self.project, "0123abcd-0000-4000-9000-%012d" % n)
        self.processes[-1].kill()   # and with the board's server gone, too
        self.processes[-1].wait()
        board_knowledge.lay_on_ice(entry["name"], entry["hash"], True, self.project)
        for name in ("claude", "bob"):
            self.assertIn("took back the rules", self.hook("prompt", name, sid="0123abcd-0000-4000-8000-00000000000" + str(len(name))), name)
        self.assertIn("took back the rules", self.hook("start", "claude", sid="0123abcd-0000-4000-9000-%012d" % 7, source="resume"))
        # One not heard of for 30 days is forgotten.
        given = self.project / ".claude" / "board" / "rules_given"
        old = given / ("0123abcd-0000-4000-9000-%012d.json" % 9)
        os.utime(old, (1, 1))
        self.rule(title="New")
        self.hook("start", "claude", source="startup")
        self.assertEqual((old.exists(), len(list(given.iterdir())) > 50), (False, True))
        self.assertIn("rules_given/", (self.project / ".claude" / "board" / ".gitignore").read_text().splitlines())

    def test_after_a_compaction_they_are_given_again(self):
        self.start_server()
        self.rule()
        for name, again in (("claude", lambda: self.hook("start", "claude", source="compact")), ("codex", lambda: self.hook("start", "codex", source="compact")),
                            ("bob", lambda: self.hook("compacted", "bob") + self.hook("prompt", "bob"))):
            with self.subTest(name):
                self.hook("start", name, source="startup")
                self.assertIn("Never delete a file", again())

    def test_a_rule_of_the_middle_of_a_session_goes_with_the_next_prompt_once(self):
        self.start_server()
        for name in ("claude", "codex", "bob", "antigravity"):
            with self.subTest(name):
                self.hook("start", name, source="startup")
                entry = self.rule(title="New for " + name)
                first, second = self.hook("prompt", name), self.hook("prompt", name)
                self.assertEqual(("New for " + name in first, second), (True, ""))
                board_knowledge.lay_on_ice(entry["name"], entry["hash"], True, self.project)
                self.assertIn("took back the rules", self.hook("prompt", name))
                self.assertEqual(self.hook("prompt", name), "")

    def test_a_folder_without_a_board_and_a_person_without_rules_hear_nothing(self):
        self.assertEqual([self.hook("start", name, source="startup") for name in ("claude", "bob")], ["", ""])
        self.rule()
        (self.project / ".claude" / "board.json").unlink()
        self.assertEqual([self.hook("start", name, source="startup") for name in ("claude", "bob")], ["", ""])

    def test_a_waiter_gives_a_changed_rule_with_the_next_wake(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "Shop", "state": "idle"}})
        self.rule()

        def wake(text):
            waiter = subprocess.Popen([sys.executable, str(test_board.CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True,
                                      env=dict(os.environ, CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="0123abcd-0000-4000-8000-000000000009"))
            self.processes.append(waiter)
            self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
            item = self.write({"op": "add", "collection": "items", "data": {"stream": "w1", "kind": "question", "askedBy": "you", "title": text, "reply": text, "status": "answered", "repliedAt": test_board.utc_in(0)}})[1]["results"][0]["id"]
            said = waiter.communicate(timeout=30)[0]
            self.write({"op": "update", "collection": "items", "doc_id": item, "data": {"status": "closed"}})
            return said
        first, second = wake("One"), wake("Two")
        self.assertIn("Never delete a file", first)
        self.assertIn('"title": "One"', first)
        self.assertNotIn("Never delete a file", second)


DECIDED = {"kind": "decision", "askedBy": "claude", "status": "answered", "title": "Which page first?", "choice": "Card"}
LINE = {"who": "you", "kind": "note", "text": "Never on a Friday."}
# Where Keep this stands, [what stands there, whether it does], for the server (board_keep) and the page (board.html) alike, as sessions really write it. The skill knows the status
# "closed", but real boards hold "done" and others on asks that were answered.
PLACES = {
    "decision": [[DECIDED, True], [dict(DECIDED, status="closed"), True], [dict(DECIDED, status="done"), True], [dict(DECIDED, status="resolved"), True], [dict(DECIDED, status=None), True], [dict(DECIDED, status="open"), False],
                 [dict(DECIDED, status="done", choice="", reply="In my words"), True], [dict(DECIDED, choice="", reply=""), False], [dict(DECIDED, choice=None), False], [dict(DECIDED, askedBy="home"), True], [dict(DECIDED, askedBy=None), True],
                 [dict(DECIDED, askedBy="you"), False], [dict(DECIDED, askedBy="team"), False], [dict(DECIDED, kind="question"), False], [dict(DECIDED, kind="action", choice="done"), False], [dict(DECIDED, kind=None), True]],
    "card": [[{"state": "done"}, True], [{"state": "idle"}, False], [{"state": "you"}, False], [{}, False], [{"state": "idle", "archived": True}, True], [{"archived": True}, True], [{"state": "active", "archived": True}, True],
             [{"state": "idle", "archived": True, "onIce": "2026-12-01T10:00:00Z"}, False], [{"state": "done", "archived": True, "onIce": None}, True], [{"state": "done", "archived": False}, True]],
    "line": [[LINE, True], [dict(LINE, kind="reply"), True], [dict(LINE, kind=None), True], [dict(LINE, who="claude", kind="answer"), True], [dict(LINE, who="claude", kind="done"), True], [dict(LINE, who="someone"), True], [dict(LINE, kind="click"), False], [dict(LINE, who="board"), False],
             [dict(LINE, text=""), False], [dict(LINE, text=None), False], [dict(LINE, who="team", passedOn=None), False], [dict(LINE, who="team", passedOn="2026-12-01T10:00:00Z"), True]],
}


class PlacesTest(unittest.TestCase):
    def test_the_server_takes_what_the_page_offers(self):
        """test_knowledge_page_0570 holds the page to the same cases."""
        for name, rule in (("decision", board_keep.is_decided), ("card", board_keep.is_finished), ("line", board_keep.is_keepable)):
            for what, stands in PLACES[name]:
                with self.subTest(name, what=what):
                    self.assertIs(rule(what), stands)


class ServerTest(test_board.BoardTest):
    """Keep this and the drawer, through the board's server."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.card("w1", no=1, title="Web shop", state="idle")

    def card(self, card_id, **fields):
        self.write({"op": "set", "collection": "streams", "doc_id": card_id, "data": fields})

    def item(self, item_id, **fields):
        self.write({"op": "set", "collection": "items", "doc_id": item_id, "data": dict({"stream": "w1", "askedBy": "claude", "kind": "decision", "status": "answered", "title": "Which page first?"}, **fields)})

    def act(self, action, page=True, **body):
        headers = {"Origin": "http://127.0.0.1:" + str(self.info["port"])} if page else {}
        return self.call("POST", "/api/knowledge", dict({"action": action, "page": page}, **body), headers=headers)

    def ok(self, action, page=True, **body):
        status, answer = self.act(action, page, **body)
        self.assertEqual(status, 200, answer)
        return answer

    def drawer(self):
        return self.call("GET", "/api/knowledge?page=1")[1]

    def next(self, sentence="What it says.", **what):
        """The first screen of Keep this, and Next. `sentence`: what the person writes where nothing stands."""
        start = self.ok("keep", **what)["start"]
        return self.ok("begin", fields={"title": start["title"], "description": start["description"] or sentence}, **what)["draft"]

    def test_an_answered_decision_becomes_a_draft_and_with_the_yes_an_entry(self):
        self.item("d1", options=["Card", "Bank"], choice="Card", reply="Most people pay so", repliedAt="2026-12-20T10:00:00Z")
        start = self.ok("keep", card="w1", item="d1")["start"]
        self.assertEqual((start["title"], start["description"], self.drawer()["begun"]), ("Which page first?", "", []))      # the first screen writes nothing
        draft = self.next(card="w1", item="d1")
        self.assertEqual((draft["fields"]["title"], draft["fields"]["kind"], draft["fields"]["description"]), ("Which page first?", "decision", "What it says."))
        self.assertEqual(draft["fields"]["text"], "Question: Which page first?\nOptions: Card; Bank\nDecided: Card\nWhy, in the person's words: Most people pay so")
        self.assertEqual({key: draft["source"][key] for key in ("fromCard", "fromItem", "fromBy", "fromDate", "fromWords")}, {"fromCard": "W1", "fromItem": "d1", "fromBy": "you", "fromDate": "2026-12-20", "fromWords": ""})
        self.assertEqual(self.ok("begin", draft=draft["id"], fields={"title": "Which page first?", "description": "What it says."})["draft"]["id"], draft["id"])  # Back and Next begins nothing new
        self.assertEqual((self.drawer()["entries"], self.drawer()["drafts"], draft["asked"]), ([], [], ""))  # nothing is kept yet, and nobody was there to ask
        entry = self.ok("save", begun=True, card="w1", item="d1", draft=draft["id"], fields=dict(draft["fields"], description="Card first, since most pay so."))["entry"]
        shown = self.drawer()
        self.assertEqual((shown["drafts"] + shown["begun"], [e["name"] for e in shown["entries"]], entry["fromCard"], entry["workspace"]), ([], ["which-page-first"], "W1", os.path.realpath(self.project)))

    def test_every_place_the_rules_allow_gives_a_draft(self):
        """Through the server, with the documents as they stand there. A document without a field is one from before it was written."""
        made = 0
        for n, (what, stands) in enumerate(PLACES["decision"]):
            self.write({"op": "set", "collection": "items", "doc_id": "d%d" % n, "data": dict({key: value for key, value in what.items() if value is not None}, stream="w1", order=n)})
            status, answer = self.act("keep", card="w1", item="d%d" % n)
            self.assertEqual(status == 200, stands, (what, answer))
            made += status == 200
        for n, (what, stands) in enumerate(PLACES["line"]):
            self.write({"op": "set", "collection": "talk", "doc_id": "t%d" % n, "data": dict({key: value for key, value in what.items() if value is not None}, stream="w1", at="2026-12-20T10:00:00Z", by={"id": "avery", "name": "Avery"})})
            status, answer = self.act("keep", card="w1", line="t%d" % n)
            self.assertEqual(status == 200, stands, (what, answer))
        self.assertEqual(made, sum(stands for _, stands in PLACES["decision"]))

    def test_a_card_is_kept_as_it_reads(self):
        blocks = [{"t": "h", "v": "Result"}, {"t": "list", "v": ["one", "two"]}, {"t": "p", "v": "After the list."}, {"t": "table", "head": ["Page", "ms"], "rows": [["search", 900]]}, {"t": "table", "v": [["Old", "form"], ["a", "b"]]}, {"t": "code", "v": "make index", "label": "Run"},
                  {"t": "note", "v": "Hello"}, {"t": "list", "v": "no list"}, "odd", None]
        self.card("w2", no=2, title="Search " + "is slow " * 20, state="done", summary="It was the index.", news="It was the index.", blocks=blocks)
        fields = self.next(card="w2")["fields"]
        self.assertEqual(fields["text"], "It was the index.\nResult\n- one\n- two\nAfter the list.\nPage | ms\nsearch | 900\nOld | form\na | b\nmake index\nHello\nno list")
        self.assertLessEqual(len(fields["title"]), 90)

    def test_only_the_page_keeps_and_a_session_writes_a_draft(self):
        for action in ("keep", "begin", "save", "drop", "ice", "unice"):
            for page in (False, None):
                with self.subTest(action, page=page):
                    status, answer = self.call("POST", "/api/knowledge", {"action": action, "page": page is None, "card": "w1", "fields": RULE})
                    self.assertEqual((status, "only the person keeps" in answer["error"]), (403, True))
        done = self.cli("knowledge", "draft", "--title", "Ask first", "--sentence", "Ask before a release.", "--kind", "rule", "--scope", "me", "--tags", "release", "--card", "w1")
        self.assertIn("once the person says yes", done.stdout)
        [draft] = self.drawer()["drafts"]
        self.assertEqual((draft["written"], draft["source"]["fromCard"], draft["fields"]["title"], board_knowledge.listing()), (True, "W1", "Ask first", []))
        self.assertEqual(board_knowledge.rules_at_start(self.project)[0], "")

    def test_the_agent_that_listens_is_asked_for_the_rest(self):
        self.item("d1", choice="Card", status="closed")
        waiter = subprocess.Popen([sys.executable, str(test_board.CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True, env=dict(os.environ, CLAUDECODE="1"))
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
        draft = self.next(card="w1", item="d1")
        self.assertEqual(draft["asked"], "Claude")
        told = next(json.loads(line) for line in waiter.communicate(timeout=30)[0].splitlines() if line.startswith("{"))
        self.assertEqual((told["title"], told["keep"], told["tagsInUse"]), ("Save as knowledge: Which page first?", {"title": "Which page first?", "sentence": "What it says.", "text": draft["fields"]["text"]}, []))
        self.assertIn("knowledge draft --draft " + draft["id"], told["todo"])
        self.assertIn("--project " + os.path.realpath(self.project), told["todo"])
        done = self.cli("knowledge", "draft", "--draft", draft["id"], "--title", "The card page first", "--sentence", "Build the card page first.", "--tags", "Payment, shop", "--kind", "rule")
        self.assertEqual(done.returncode, 0, done.stderr)
        [held] = self.drawer()["begun"]
        self.assertEqual((held["written"], held["fields"]["title"], held["fields"]["description"], held["fields"]["tags"], held["fields"]["text"], held["filled"]), (True, "Which page first?", "What it says.", ["payment", "shop"], draft["fields"]["text"], ["kind", "tags"]))
        self.assertEqual(self.call("GET", "/api/docs/items/keep-" + draft["id"])[1]["data"]["status"], "closed")      # by the command itself
        self.ok("drop", draft=draft["id"])
        late = self.cli("knowledge", "draft", "--draft", draft["id"], "--title", "Too late", "--sentence", "Too late.")
        self.assertIn("Nothing is left to do for it", late.stderr)

    def test_a_session_that_works_now_is_asked_too_and_not_any_more_once_the_person_wrote_it(self):
        """No waiter is connected from a wake to the end of the turn. The request waits like any reply, and the person's own words end it."""
        self.item("d1", choice="Card", status="closed")
        self.item("d2", choice="Bank", status="closed", n=2)
        waiter = subprocess.Popen([sys.executable, str(test_board.CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True,
                                  env=dict(os.environ, CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="0123abcd-0000-4000-8000-000000000009"))
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
        self.next(card="w1", item="d1")
        waiter.communicate(timeout=30)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == [], 10))
        draft = self.next(card="w1", item="d2")
        asked = lambda: self.call("GET", "/api/docs/items/keep-" + draft["id"])
        self.assertEqual((draft["asked"], asked()[1]["data"]["status"], asked()[1]["data"]["keep"]["draft"]), ("Claude", "answered", draft["id"]))
        self.ok("save", begun=True, card="w1", item="d2", draft=draft["id"], fields=dict(draft["fields"], description="Bank."))
        self.assertEqual(asked()[0], 404)

    def test_an_agent_whose_commands_do_not_reach_the_board_is_not_asked(self):
        store = mock.Mock()
        store.get.return_value = {"data": {"owner": "codex"}}
        store.waiting_sessions.return_value, store.heard.return_value, store.heard_times.return_value = [], {}, [test_board.utc_in(-5)]
        store.driver.newest_record.return_value, store.driver.driven_names.return_value = ("sid", {"agent": "codex"}), ["codex"]
        store.driver.adapter_of.return_value = agent.AGENTS["codex"]
        self.assertEqual(board_keep.agent_there(store, "w1"), ("", False))
        store.driver.newest_record.return_value, store.driver.adapter_of.return_value = ("sid", {"agent": "bob"}), agent.AGENTS["bob"]
        self.assertEqual(board_keep.agent_there(store, "w1"), ("Bob", True))       # the board runs it, so it hears
        store.driver.driven_names.return_value, store.heard_times.return_value = [], [test_board.utc_in(-90000)]
        self.assertEqual(board_keep.agent_there(store, "w1"), ("", False))   # not heard of for a day: nobody is there

    def test_a_sessions_own_draft_leaves_the_card_its_keep_this(self):
        self.card("w2", no=2, title="Search is slow", state="done", summary="It was the index.")
        self.cli("knowledge", "draft", "--title", "Ask first", "--sentence", "Ask before a release.", "--card", "w2")
        own = self.next(card="w2")
        self.assertEqual((own["fields"]["title"], [draft["fields"]["title"] for draft in self.drawer()["drafts"]]), ("Search is slow", ["Ask first"]))

    def test_a_disk_that_takes_nothing_is_said(self):
        self.ok("save", fields=RULE)
        folder = self.board_home / "knowledge"
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)
        if os.name == "nt" or os.access(folder, os.W_OK):
            self.skipTest("this account writes everywhere")
        status, answer = self.act("save", fields=words(title="Another"))
        self.assertEqual((status, "your knowledge could not be written: Permission denied" in answer["error"]), (500, True))

    def test_the_page_deletes_and_no_session_does(self):
        entry = self.ok("save", fields=RULE)["entry"]
        self.assertEqual(self.act("delete", page=False, name=entry["name"], base=entry["hash"])[0], 403)
        self.ok("delete", name=entry["name"], base=entry["hash"])
        self.assertEqual(self.drawer()["entries"], [])

    def test_a_card_that_follows_a_teammates_names_them(self):
        self.card("track-card-avery-a1", no=4, title="Avery's W12: Ship it", state="done", team={"track": {"member": "avery", "card": "a1", "label": "W12", "title": "Ship it"}})
        self.assertEqual(self.next(card="track-card-avery-a1")["source"]["fromWords"], "Avery")

    def test_a_finished_card_and_a_line_of_the_chat(self):
        self.assertIn("not finished yet", self.act("keep", card="w1")[1]["error"])
        self.card("w2", no=2, title="Search is slow", state="done", summary="It was the index.", blocks=[{"t": "p", "v": "The night job builds it."}, {"t": "list", "v": ["one", "two"]}])
        self.assertEqual(self.next(card="W2")["fields"], {"title": "Search is slow", "description": "What it says.", "text": "It was the index.\nThe night job builds it.\n- one\n- two", "tags": [], "kind": "finding", "scope": "workspace"})
        self.write({"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "w1", "who": "you", "kind": "note", "text": "Never on a Friday.\nPeople are away.", "at": "2026-12-20T10:00:00Z"}})
        line = self.next(card="w1", line="t1")
        self.assertEqual((line["fields"]["kind"], line["fields"]["title"], line["fields"]["text"], line["source"]["fromItem"]), ("rule", "Never on a Friday.", "Never on a Friday.\nPeople are away.", "t1"))
        self.write({"op": "set", "collection": "talk", "doc_id": "t2", "data": {"stream": "w1", "who": "you", "kind": "note", "text": "Ask first.", "at": "2026-12-20T10:00:00Z"}})
        self.assertEqual([self.next(card="w1", line="t2")["fields"][field] for field in ("title", "description", "text")], ["", "Ask first.", ""])

    def test_a_teammates_words_go_in_only_when_they_were_passed_on(self):
        team = {"noteId": "n1", "role": "recipient", "from": {"id": "avery", "name": "Avery"}}
        self.card("note-n1", no=3, title="From Avery: The door code", state="done", summary="Avery's note: The door code", team=team)
        self.write({"op": "set", "collection": "talk", "doc_id": "hub-1", "data": {"stream": "note-n1", "who": "team", "kind": "note", "by": {"id": "avery", "name": "Avery"}, "text": "The door code is on the wall", "at": "2026-12-20T10:00:00Z"}})
        self.assertIn("These words of Avery's are with you alone", self.act("keep", card="note-n1", line="hub-1")[1]["error"])
        card = self.next(card="note-n1")
        self.assertNotIn("door", json.dumps([card["fields"]]))
        self.assertEqual(card["source"]["fromWords"], "Avery")
        self.write({"op": "update", "collection": "talk", "doc_id": "hub-1", "data": {"passedOn": "2026-12-20T11:00:00Z"}})
        line = self.next(card="note-n1", line="hub-1")
        self.assertEqual((line["fields"]["description"], line["fields"]["text"], line["source"]["fromBy"], line["source"]["fromWords"]), ("The door code is on the wall", "", "Avery", "Avery"))
        entry = self.ok("save", begun=True, card="note-n1", line="hub-1", draft=line["id"], fields=dict(line["fields"], description="Where the code is."))["entry"]
        self.assertEqual(entry["fromWords"], "Avery")

    def test_the_commands_of_a_session(self):
        for title, more in (("Ask first", {}), ("The index", {"kind": "finding", "text": "", "description": "Built at night."})):
            self.ok("save", fields=words(title=title, **more))
        listed = self.cli("knowledge", "list").stdout.splitlines()
        self.assertEqual(len(listed), 2)
        self.assertRegex(listed[0], r"^the-index \| finding, \d{4}-\d\d-\d\d \| The index: Built at night\. \[files, web shop\]$")
        self.assertEqual(self.cli("knowledge", "list", "--kind", "rule").stdout.split(" | ")[0], "ask-first")
        self.assertIn("the-index", self.cli("knowledge", "find", "night").stdout)
        self.assertEqual(self.cli("knowledge", "find", "zebra").stdout.strip(), "Nothing is kept with these words.")
        self.assertIn("Why: the pictures have no copy.", self.cli("knowledge", "get", "ask-first").stdout)
        file = board_knowledge.file_of("ask-first")
        file.write_text(file.read_text().replace("pictures", "words"))
        self.assertIn("not those the person said yes to", self.cli("knowledge", "get", "ask-first").stderr)
        self.assertNotIn("ask-first", self.cli("knowledge", "list").stdout)

    def test_other_words_for_an_entry_are_a_draft_until_the_yes(self):
        entry = self.ok("save", fields=RULE)["entry"]
        self.assertEqual(self.cli("knowledge", "draft", "--entry", entry["name"], "--sentence", "Ask twice.").returncode, 0)
        [draft] = self.drawer()["drafts"]
        self.assertEqual((draft["entry"], draft["base"], draft["fields"]["title"], board_knowledge.read(entry["name"])["description"]), (entry["name"], entry["hash"], RULE["title"], RULE["description"]))
        changed = self.ok("save", draft=draft["id"], version=draft["version"], base=draft["base"], fields=draft["fields"])["entry"]
        self.assertEqual((changed["name"], changed["description"], changed["version"], self.drawer()["drafts"]), (entry["name"], "Ask twice.", "2", []))
        status, answer = self.act("save", name=entry["name"], base=entry["hash"], fields=RULE)
        self.assertEqual((status, "changed meanwhile" in answer["error"]), (409, True))

    def test_it_stays_off_the_snapshot_and_the_project(self):
        self.ok("save", fields=words(title="Nothing of this in the project"))
        self.cli("snapshot")
        held = [path for path in self.project.rglob("*") if path.is_file() and b"Nothing of this in the project" in path.read_bytes()]
        self.assertEqual(held, [])


if __name__ == "__main__":
    unittest.main()
