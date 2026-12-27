"""Tests of the list of what the person kept (0.58.0): what stands in it, its room, the file with all of it, and when each of the four agents is
given it: once per conversation, again after a compaction, and what was kept meanwhile with the next wake.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_knowledge_list_0580.py
"""

import json
import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import test_board
import test_knowledge_0570
from test_board import wait_until
from test_knowledge_0570 import FilesCase

import board_hooks
import board_knowledge
import board_list
from board_cards import Refused

PLUGIN = Path(__file__).resolve().parent.parent
AGENTS = ("claude", "codex", "bob", "antigravity")
SID = "0123abcd-0000-4000-8000-000000000001"


def finding(**more):
    return dict({"title": "The index", "description": "The search reads an index that is built at night.", "text": "Steps of the night job.", "tags": "search", "kind": "finding", "scope": "me"}, **more)


class ListCase(FilesCase):
    def kept(self, project=None, name=None, base=None, **more):
        return board_knowledge.save(finding(**more), project or self.shop, name=name, base=base)

    def many(self, count, **more):
        """That many entries, straight into the files, since each `save` reads all that are there."""
        for n in range(count):
            fields = dict(finding(title="Entry %03d" % n, tags=["search"], text=""), **more)
            text = board_knowledge.composed(dict(fields, name="entry-%03d" % n, description=fields["description"].replace("%n", str(n)), kept="2026-12-01T00:00:%09.6fZ" % (n / 100), updated="2026-12-01T00:00:%09.6fZ" % (n / 100), workspace=""))
            file = self.home / "knowledge" / ("entry-%03d" % n) / "SKILL.md"
            file.parent.mkdir(parents=True)
            file.write_text(text, encoding="utf-8")
        hashes = {path.parent.name: board_knowledge.hash_of(board_knowledge.read_words(path)) for path in (self.home / "knowledge").glob("*/SKILL.md")}
        (self.home / "knowledge" / ".approved.json").write_text(json.dumps(hashes))

    def text(self, room=board_list.ROOM, **more):
        return board_list.whole(self.shop, room, **more)[0]


class TextTest(ListCase):
    def test_one_line_for_each_entry_with_title_and_sentence_and_the_way_to_the_rest(self):
        self.kept()
        self.kept(title="Card first", kind="decision", description="Most pay by card.")
        lines = self.text().splitlines()
        day = board_knowledge.now_text()[:10]
        self.assertEqual(lines[1:], ["- card-first | decision, " + day + " | Card first: Most pay by card.", "- the-index | finding, " + day + " | The index: The search reads an index that is built at night."])
        for part in ("what the person you work for kept", "board.py --project " + os.path.realpath(self.shop), "knowledge get <name>", "knowledge used <name> --helped", "--wrong --why", "true on its date"):
            self.assertIn(part, lines[0])
        self.assertEqual(self.text().count("Steps of the night job"), 0)

    def test_only_what_holds_here_and_what_the_person_said_yes_to(self):
        self.kept(title="Here", scope="workspace")
        self.kept(title="Everywhere")
        self.kept(title="Elsewhere", scope="workspace", project=self.other)
        self.kept(title="A rule", kind="rule")
        iced, changed = self.kept(title="Iced"), self.kept(title="Changed")
        board_knowledge.lay_on_ice(iced["name"], iced["hash"], True, self.shop)
        self.file(changed["name"]).write_text(self.file(changed["name"]).read_text().replace("at night", "by day"))
        self.assertEqual([title in self.text() for title in ("Here", "Everywhere", "Elsewhere", "A rule", "Iced", "Changed")], [True, True, False, False, False, False])

    def test_nothing_kept_says_nothing(self):
        self.kept(kind="rule")
        self.assertEqual(self.text(), "")

    def test_fifty_have_their_sentence_and_more_have_titles_only(self):
        self.many(50, description="Short.")
        self.assertEqual((self.text().count(": Short."), "knowledge find" in self.text()), (50, False))
        self.kept(title="One more")
        text = self.text()
        self.assertEqual((text.count("Short."), len([line for line in text.splitlines() if line.startswith("- ")])), (0, 51))
        self.assertIn('knowledge find "<words>"', text)

    def test_the_room_is_measured_as_claude_code_measures_it(self):
        self.assertEqual([board_knowledge.size_of(text) for text in ("ab", "\u05e9", "\U0001f600", 'a"\n')], [2, 1, 2, 5])
        self.many(30, description="\U0001f600" * 150)
        self.assertLessEqual(len(self.text().encode("utf-16-le")) // 2, 9000)
        for n in range(20):
            try:
                board_knowledge.save(finding(title="Rule " + str(n), kind="rule", text="\U0001f600" * 400), self.shop)
            except Refused:
                break
        self.assertLessEqual(len(board_knowledge.rules_at_start(self.shop)[0].encode("utf-16-le")) // 2, 9000)
        self.assertLess(n, 15)

    def test_what_does_not_fit_stands_by_title_then_in_the_file_and_the_room_is_kept(self):
        self.many(40, description="A sentence %n of the most that fits. " * 9 + "ש\"")
        text, shown = board_list.whole(self.shop, board_list.ROOM)
        lines = [line for line in text.splitlines() if line.startswith("- ")]
        whole = [line for line in lines if "A sentence" in line]
        self.assertTrue(5 < len(whole) < 40, len(whole))
        self.assertEqual((len(lines), lines[:len(whole)], len(shown)), (40, whole, 40))
        self.assertIn("Of these only the title fits:", text)
        self.assertLessEqual(board_knowledge.size_of(text), board_list.ROOM)
        self.assertGreater(board_knowledge.size_of(text), board_list.ROOM - 500)

    def test_two_hundred_titles_at_most_and_one_line_for_the_others(self):
        self.many(230, title="T", description="S")
        text, shown = board_list.whole(self.shop, 100000)
        self.assertEqual((text.count("\n- "), len(shown)), (200, 200))
        self.assertIn("30 more are not in this list.", text)
        short, few = board_list.whole(self.shop, board_list.ROOM)
        self.assertLessEqual(board_knowledge.size_of(short), 9000)
        self.assertIn(str(230 - len(few)) + " more are not in this list.", short)
        file = next((self.home / "knowledge" / ".lists").glob("*.md"))
        self.assertIn(str(file), short)
        self.assertEqual(file.read_text().count("\n- "), 230)
        if os.name != "nt":
            self.assertEqual(oct(file.stat().st_mode & 0o777), "0o600")

    def test_with_hardly_any_room_one_line_names_the_file_and_with_none_it_waits(self):
        self.many(30)
        text, shown = board_list.whole(self.shop, 900)
        self.assertEqual((len(text.splitlines()), shown), (1, {}))
        self.assertIn("kept 30 decisions, recipes and findings", text)
        self.assertIn(".lists", text)
        self.assertEqual(board_list.whole(self.shop, 100), ("", None))

    def test_an_agent_without_the_boards_commands_is_told_where_the_files_lie(self):
        self.many(230, title="T", description="S")
        text = self.text(commands=False)
        self.assertNotIn("board.py", text)
        self.assertIn(str(self.home / "knowledge") + os.sep + "<name>" + os.sep + "SKILL.md", text)
        self.assertIn(".lists", text)

    def test_what_is_deleted_or_on_ice_leaves_the_file_with_the_whole_list(self):
        self.many(210)
        private = self.kept(title="Something private")
        self.text()
        [file] = (self.home / "knowledge" / ".lists").glob("*.md")
        self.assertIn("Something private", file.read_text())
        board_knowledge.delete(private["name"], private["hash"])
        board_list.renew_files()
        self.assertNotIn("Something private", file.read_text())
        self.assertIn("Entry 003", file.read_text())

    def test_an_entry_without_a_title_goes_by_its_sentence_in_the_short_form(self):
        self.many(60)
        self.kept(title="", description="Hebrew " + "ש" * 200)
        line = next(line for line in self.text().splitlines() if "Hebrew" in line)
        self.assertTrue(line.endswith("…") and len(line) < 200, line)


class OnceTest(ListCase):
    """When a conversation is given it: board_hooks.listed keeps, per conversation, what it was told."""

    def setUp(self):
        super().setUp()
        (self.shop / ".claude" / "board").mkdir(parents=True)

    def given(self, room=board_list.ROOM, again=False):
        return board_hooks.listed(self.shop, SID, room, again)

    def test_once_then_only_what_was_kept_since_and_that_once_too(self):
        self.kept()
        self.assertEqual(("The index" in self.given(), self.given()), (True, ""))
        entry = self.kept(title="Card first", kind="decision")
        news = self.given()
        self.assertEqual(("Card first" in news, "The index" in news, "news of what the person" in news, self.given()), (True, False, True, ""))
        self.kept(name=entry["name"], base=entry["hash"], title="Card first", description="Not any more.")
        self.assertIn("Not any more.", self.given())
        self.assertIn("The index", self.given(again=True))
        self.assertEqual(self.given(), "")

    def test_other_tags_are_no_news(self):
        entry = self.kept()
        self.given()
        self.kept(name=entry["name"], base=entry["hash"], tags="other")
        self.assertEqual(self.given(), "")

    def test_news_that_does_not_fit_whole_is_not_given_and_comes_next_time(self):
        self.kept()
        self.given()
        for n in range(4):
            self.kept(title="New " + str(n), description="x" * 390)
        first, second = self.given(room=1300), self.given()
        titles = [[str(n) for n in range(4) if "New " + str(n) in text] for text in (first, second)]
        self.assertTrue(titles[0] and titles[1], titles)
        self.assertEqual((sorted(titles[0] + titles[1]), first.count("x" * 390), self.given()), (["0", "1", "2", "3"], len(titles[0]), ""))

    def change(self, entry, **more):
        return self.kept(name=entry["name"], base=entry["hash"], **more)

    def test_words_that_come_back_are_told_since_the_last_ones_said_something_else(self):
        entry = self.kept()
        self.given()
        entry = self.change(entry, description="Built by day.")
        self.assertIn("Built by day.", self.given())
        self.change(entry)
        self.assertIn("built at night", self.given())
        self.assertEqual(self.given(), "")

    def test_what_is_not_kept_any_more_is_taken_back_once(self):
        gone = {"on ice": lambda entry: board_knowledge.lay_on_ice(entry["name"], entry["hash"], True, self.shop), "deleted": lambda entry: board_knowledge.delete(entry["name"], entry["hash"]),
                "moved": lambda entry: board_knowledge.save(finding(title=entry["title"], scope="workspace"), self.other, name=entry["name"], base=entry["hash"])}
        entries = {how: self.kept(title="Entry " + how) for how in gone}
        self.kept(title="Stays")
        self.given()
        for how, act in gone.items():
            with self.subTest(how):
                act(entries[how])
                said = self.given()
                self.assertIn("No longer kept: Entry " + how, said)
                self.assertEqual((said.count("No longer kept"), "Stays" in said, self.given()), (1, False, ""))

    def test_an_entry_that_became_a_rule_is_not_called_gone(self):
        entry = self.kept()
        self.given()
        self.change(entry, kind="rule")
        self.assertEqual(self.given(), "")

    def test_other_text_below_the_same_sentence_is_said_and_read_again(self):
        entry = self.kept()
        self.given()
        self.change(entry, text="Other steps.")
        self.assertIn("Changed: The index, read it again (the-index)", self.given())
        self.assertEqual(self.given(), "")

    def test_a_sentence_that_had_no_room_beside_other_things_comes_later(self):
        for n in range(12):
            self.kept(title="Entry " + str(n), description="Sentence number %d. " % n + "x" * 100)
        first = self.given(room=2600)
        with_sentence = first.count("Sentence number")
        self.assertTrue(0 < with_sentence < 12, with_sentence)
        self.assertEqual(board_hooks.last_list(self.shop / ".claude" / "board"), {"of": 12, "in": 12, "sentences": with_sentence})
        second = self.given()
        self.assertEqual((second.count("Sentence number"), "by title only, or not at all" in second, self.given()), (12 - with_sentence, True, ""))
        self.assertEqual(board_hooks.last_list(self.shop / ".claude" / "board"), {"of": 12, "in": 12, "sentences": 12})

    def test_titles_alone_owe_nothing_when_more_do_not_fit_anyway(self):
        self.many(60)
        self.given()
        self.assertEqual(self.given(), "")

    def test_what_a_first_list_only_counts_is_told_when_it_changes_and_dropped_without_a_word(self):
        self.many(210)
        self.given()   # the oldest are not in it
        entry = board_knowledge.read("entry-000")
        entry = self.change(entry, title="Entry 000", text="Only the text", description=entry["description"])
        self.assertEqual(self.given(), "")
        board_knowledge.delete("entry-000", entry["hash"])
        self.assertEqual(self.given(), "")

    def test_a_list_without_room_waits_for_the_next_time(self):
        self.kept()
        self.assertEqual(self.given(room=100), "")
        self.assertIn("The index", self.given())

    def test_two_hooks_at_once_both_note_what_they_gave(self):
        """Claude Code runs the hook of the rules and the one of the list at the same moment, in a folder that neither has made yet."""
        code = "import sys; sys.path.insert(0, sys.argv[1]); import board_hooks\nfrom pathlib import Path\nfor n in range(40): board_hooks.note_given(Path(sys.argv[2]), sys.argv[3] + '-%d.json' % n, ['x'])\n"
        folder = self.shop / ".claude" / "board" / board_hooks.GIVEN_FOLDER
        folder.mkdir()
        for n in range(60):
            (folder / ("old-%d.json" % n)).write_text("[]")
            os.utime(folder / ("old-%d.json" % n), (1, 1))
        running = [subprocess.Popen([sys.executable, "-c", code, str(test_board.SKILL), str(folder), who], stderr=subprocess.PIPE, text=True) for who in ("a", "b")]
        self.assertEqual([process.communicate(timeout=60)[1] for process in running], ["", ""])
        self.assertEqual(sorted(path.name for path in folder.iterdir()), sorted(who + "-%d.json" % n for who in "ab" for n in range(40)))


class AgentsTest(test_board.BoardTest):
    """Through the hooks that each agent runs, as programs."""

    hook, text_of = test_knowledge_0570.HooksTest.hook, staticmethod(test_knowledge_0570.HooksTest.text_of)

    def keep(self, **more):
        return board_knowledge.save(finding(**more), self.project)

    def begin(self, name, **more):
        """What a session gets at its start: Claude Code has a second hook for the list, with a message of its own."""
        more = dict({"source": "startup"}, **more)
        return self.hook("start", name, **more) + (self.hook("list", name, **more) if name == "claude" else "")

    def test_claude_codes_plugin_runs_a_hook_of_its_own_for_the_list(self):
        groups = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"]
        commands = [handler["command"] for group in groups for handler in group["hooks"] if "board_hooks.py" in handler["command"]]
        self.assertEqual([("start --agent claude" in command, "list --agent claude" in command) for command in commands], [(True, False), (False, True)])

    def test_each_agent_is_given_it_once_with_and_without_a_server(self):
        self.keep()
        for with_server in (False, True):
            if with_server:
                self.start_server()
            for name in AGENTS:
                with self.subTest(name, server=with_server):
                    sid = "0123abcd-0000-4000-8000-0000000%d000%d" % (with_server, AGENTS.index(name))
                    self.assertIn("The search reads an index", self.begin(name, sid=sid))
                    self.assertEqual(self.hook("prompt", name, sid=sid), "")
                    self.assertNotIn("The search reads", self.begin(name, sid=sid, source="resume"))

    def test_after_a_compaction_it_is_given_again(self):
        self.start_server()
        self.keep()
        for name, again in (("claude", lambda: self.begin("claude", source="compact")), ("codex", lambda: self.begin("codex", source="compact")), ("bob", lambda: self.hook("compacted", "bob") + self.hook("prompt", "bob"))):
            with self.subTest(name):
                self.begin(name)
                self.assertIn("The search reads an index", again())
                self.assertEqual(self.hook("prompt", name), "")

    def test_an_entry_of_the_middle_of_a_session_goes_with_the_next_prompt_once(self):
        self.start_server()
        self.keep()
        for name in AGENTS:
            with self.subTest(name):
                self.begin(name)
                self.keep(title="New for " + name)
                first, second = self.hook("prompt", name), self.hook("prompt", name)
                self.assertEqual(("New for " + name in first, "The index" in first, second), (True, False, ""))

    def test_the_longest_rules_status_and_list_stay_in_the_room_of_one_output(self):
        self.start_server()
        for n in range(60):
            self.write({"op": "set", "collection": "streams", "doc_id": "w" + str(n), "data": {"no": n + 1, "title": "A card with a title that says a lot about its work " * 2, "state": "running"}})
        rules = [board_knowledge.save(finding(title="Rule " + str(n), kind="rule", text='Say "no".\n' * 20), self.project) for n in range(8)]
        for n in range(45):
            self.keep(title="Entry " + str(n), description="What it says is long enough to matter. " * 4)
        for name in AGENTS:
            with self.subTest(name):
                parts = [self.hook("start", name, source="startup")] + ([self.hook("list", name, source="startup")] if name == "claude" else []) + [self.hook("prompt", name)]
                self.assertTrue(all(len(part) <= 9000 for part in parts), [len(part) for part in parts])
                texts = [self.text_of(name, part) for part in parts if part.strip()]
                self.assertEqual([rule["title"] for rule in rules if board_knowledge.rule_line(rule) not in texts[0]], [])
                self.assertEqual([n for n in range(45) if sum("- entry-" + str(n) + " |" in text for text in texts) != 1], [])   # each stands once, if only by its title
                self.assertTrue(sum(text.count("What it says") for text in texts) > 10)
                self.assertEqual(self.hook("prompt", name), "")

    def test_a_shortened_list_waits_for_the_prompt_and_nothing_comes_twice(self):
        self.start_server()
        for n in range(8):
            board_knowledge.save(finding(title="Rule " + str(n), kind="rule", text="x" * 500), self.project)
        for n in range(40):
            self.keep(title="Entry " + str(n), description="Sentence number %d. " % n + "y" * 60)
        for name in ("codex", "bob", "antigravity"):
            with self.subTest(name):
                first, second, third = self.hook("start", name, source="startup"), self.hook("prompt", name), self.hook("prompt", name)
                self.assertEqual((first.count("- entry-"), second.count("Sentence number"), third), (0, 40, ""))

    def test_after_a_compaction_with_many_rules_the_sentences_come_with_the_prompt_after(self):
        self.start_server()
        for n in range(9):
            board_knowledge.save(finding(title="Rule " + str(n), kind="rule", text="x" * 600), self.project)
        for n in range(25):
            self.keep(title="Entry " + str(n), description="Sentence number %d. " % n + "y" * 90)
        self.begin("bob")
        self.hook("prompt", "bob")
        self.hook("compacted", "bob")
        parts = [self.hook("prompt", "bob") for _ in range(4)]
        self.assertTrue(all(len(part) <= 9000 for part in parts))
        self.assertLess(parts[0].count("Sentence number"), 25)
        self.assertEqual((sum(part.count("Sentence number") for part in parts), parts[-1]), (25, ""))

    def test_a_short_reply_keeps_its_place_in_the_start_whatever_the_list_takes(self):
        self.start_server()
        for n in range(40):
            self.write({"op": "set", "collection": "streams", "doc_id": "w" + str(n), "data": {"no": n + 1, "title": "A card with a title that says a lot about its work " * 2, "state": "idle", "owner": "bob"}})
        self.write({"op": "set", "collection": "items", "doc_id": "r1", "data": {"stream": "w1", "kind": "question", "askedBy": "you", "title": "do it now", "reply": "do it now", "status": "answered", "repliedAt": test_board.utc_in(0)}})
        for count in (0, 16, 40):
            for n in range(len(board_knowledge.listing()), count):
                self.keep(title="Entry " + str(n), description="Sentence number %d. " % n + "y" * 60)
            with self.subTest(count):
                said = self.hook("start", "bob", source="startup")
                self.assertEqual(('"reply": "do it now"' in said, "They come with the person's next prompt" in said), (True, False))

    def test_a_turn_the_board_runs_for_nothing_is_given_nothing(self):
        self.keep()
        self.start_server()
        with mock.patch.dict(os.environ, {"RIVER_BOARD_DRIVEN": str(self.project), "RIVER_BOARD_SESSION": "bob"}):
            self.assertEqual(self.hook("prompt", "bob"), "")
        self.assertIn("The index", self.hook("prompt", "bob"))

    def test_nothing_counts_as_given_when_the_hook_is_cut_off(self):
        """A server that takes a connection and never answers: once for the sighting alone, once for the replies too."""
        self.start_server()
        self.keep()
        board_knowledge.save(finding(title="A rule", kind="rule"), self.project)
        real = (self.project / ".claude" / "board" / "server.json").read_text()
        silent = socket.socket()
        silent.bind(("127.0.0.1", 0))
        silent.listen(20)
        self.addCleanup(silent.close)
        for name in ("claude", "bob"):
            with self.subTest(name):
                sid = "0123abcd-0000-4000-8000-0000000007" + str(len(name)).zfill(2)
                (self.project / ".claude" / "board" / "server.json").write_text(json.dumps(dict(json.loads(real), port=silent.getsockname()[1])))
                first = self.hook("prompt", name, sid=sid)
                (self.project / ".claude" / "board" / "server.json").write_text(real)
                second = self.hook("prompt", name, sid=sid)
                self.assertEqual([("The index" in first) + ("The index" in second), ("A rule" in first) + ("A rule" in second)], [1, 1])

    def test_what_a_failing_hook_would_have_said_is_not_noted(self):
        self.keep()
        self.start_server()
        code = ("import sys, io, json; sys.path.insert(0, sys.argv[1]); import board_hooks as h\n"
                "def broken(hook): h.listed(h.Path(hook['cwd']), hook['session_id'], 9000, True); raise ValueError\n"
                "h.prompt = broken; sys.argv = ['x', 'prompt', '--agent', 'bob']; h.main()")
        subprocess.run([sys.executable, "-c", code, str(test_board.SKILL)], input=json.dumps({"session_id": SID, "cwd": str(self.project), "prompt": "x"}), text=True, timeout=30, check=True)
        self.assertIn("The index", self.hook("prompt", "bob", sid=SID))

    def test_codex_run_by_the_board_is_told_where_the_files_lie(self):
        self.keep()
        self.start_server()
        os.environ["RIVER_BOARD_DRIVEN"] = str(self.project)
        self.addCleanup(os.environ.pop, "RIVER_BOARD_DRIVEN", None)
        said = self.text_of("codex", self.hook("start", "codex", source="startup"))
        self.assertIn("The search reads an index", said)
        self.assertIn("SKILL.md", said)
        self.assertNotIn("board.py --project", said)
        self.assertIn("knowledge get", self.hook("start", "bob", source="startup"))

    def test_a_folder_without_a_board_hears_nothing(self):
        self.keep()
        (self.project / ".claude" / "board.json").unlink()
        self.assertEqual([self.begin(name) for name in ("claude", "bob")], ["", ""])

    def test_a_waiter_gives_what_was_kept_with_the_next_wake(self):
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "Shop", "state": "idle"}})
        self.keep()
        sid = "0123abcd-0000-4000-8000-000000000009"
        self.begin("claude", sid=sid)
        self.keep(title="Kept meanwhile")

        def wake(text):
            waiter = subprocess.Popen([sys.executable, str(test_board.CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True,
                                      env=dict(os.environ, CLAUDECODE="1", CLAUDE_CODE_SESSION_ID=sid))
            self.processes.append(waiter)
            self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
            item = self.write({"op": "add", "collection": "items", "data": {"stream": "w1", "kind": "question", "askedBy": "you", "title": text, "reply": text, "status": "answered", "repliedAt": test_board.utc_in(0)}})[1]["results"][0]["id"]
            said = waiter.communicate(timeout=30)[0]
            self.write({"op": "update", "collection": "items", "doc_id": item, "data": {"status": "closed"}})
            return said
        first, second = wake("One"), wake("Two")
        self.assertEqual(("Kept meanwhile" in first, "The index" in first, "Kept meanwhile" in second), (True, False, False))


if __name__ == "__main__":
    unittest.main()
