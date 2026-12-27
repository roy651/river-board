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
        self.home, self.shop, self.other = (Path(tempfile.mkdtemp(prefix="know-" + name + "-")) for name in ("home", "shop", "other"))
        patch = mock.patch.dict(os.environ, {"RIVER_BOARD_HOME": str(self.home)})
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
            self.assertIn("no entry", self.refused(board_knowledge.read, name))

    def test_what_is_wrong_is_said_and_nothing_is_written(self):
        cases = {"the title is missing": {"title": " "}, "the sentence is missing": {"description": ""}, "the sentence has 500 characters": {"description": "x" * 500}, "the text has 9000 characters": {"text": "x" * 9000},
                 "the kind is": {"kind": "idea"}, "this workspace (workspace)": {"scope": "team"}, "at most 12 tags": {"tags": ",".join("t" + str(n) for n in range(13))}}
        for said, wrong in cases.items():
            with self.subTest(said):
                self.assertIn(said, self.refused(self.kept, **wrong))
        self.assertEqual(board_knowledge.listing(), [])

    def test_a_secret_is_refused_with_its_place_in_an_entry_and_in_a_draft(self):
        for field, place in (("title", "the title"), ("description", "the sentence"), ("text", "the text")):
            with self.subTest(place):
                self.assertEqual(self.refused(self.kept, **{field: "Use " + TOKEN}), "Not kept: " + place + " looks like it holds a GitHub token. Take it out first")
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
        self.assertEqual((changed["confirmed"], board_knowledge.rules_at_start(self.shop)), (False, ("", "none")))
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

    def test_at_most_60_rules_and_12_kb(self):
        for size, most in ((10, 60), (600, None)):
            with self.subTest(size=size):
                for old in board_knowledge.listing():
                    board_knowledge.lay_on_ice(old["name"], old["hash"], True, self.shop)
                kept = 0
                with self.assertRaises(Refused) as full:
                    for n in range(70):
                        self.kept(title="Rule " + str(size) + " " + str(n), description="Short.", text="x" * size)
                        kept += 1
                self.assertIn("There is no room for one more rule: a session is given at most 60 rules and 12 KB", str(full.exception))
                self.assertEqual(kept, most or kept)
                self.assertLessEqual(len(board_knowledge.rules_text(self.shop)[0].encode()), board_knowledge.RULES_BYTES)
        self.kept(title="A finding has room", kind="finding")

    def test_what_does_not_fit_in_another_workspace_is_said_there(self):
        for n in range(19):
            self.kept(title="Shop " + str(n), scope="workspace", text="x" * 500)
        self.kept(title="Other", scope="workspace", project=self.other, text="x" * 6000)
        self.kept(title="For all", project=self.other, text="x" * 3000)
        text = board_knowledge.rules_at_start(self.shop)[0]
        self.assertIn("1 more rule does not fit here", text)
        listed = board_keep.listing(self.shop)["rules"]
        self.assertEqual((listed["count"], listed["left"]), (19, ["for-all"]))


class FindTest(FilesCase):
    def test_every_word_must_be_there_and_the_title_counts_more(self):
        self.kept(title="Search of the shop", description="It reads the index.", kind="finding", tags="search")
        self.kept(title="The index", description="Built at night.", kind="finding", tags="", text="The search café reads it.")
        find = lambda text: [e["title"] for e in board_keep.asked_for(self.shop, {"find": text})["entries"]]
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
        return self.call("GET", "/api/knowledge")[1]

    def test_an_answered_decision_becomes_a_draft_and_with_the_yes_an_entry(self):
        self.item("d1", options=["Card", "Bank"], choice="Card", reply="Most people pay so", repliedAt="2026-12-20T10:00:00Z")
        draft = self.ok("keep", card="w1", item="d1")["draft"]
        self.assertEqual((draft["fields"]["title"], draft["fields"]["kind"], draft["fields"]["description"]), ("Which page first?", "decision", ""))
        self.assertEqual(draft["fields"]["text"], "Question: Which page first?\nOptions: Card; Bank\nDecided: Card\nWhy, in the person's words: Most people pay so")
        self.assertEqual({key: draft["source"][key] for key in ("fromCard", "fromItem", "fromBy", "fromDate", "fromWords")}, {"fromCard": "W1", "fromItem": "d1", "fromBy": "you", "fromDate": "2026-12-20", "fromWords": ""})
        self.assertEqual(self.ok("keep", card="w1", item="d1")["draft"]["id"], draft["id"])  # a second press makes no second one
        self.assertEqual((self.drawer()["entries"], draft["asked"]), ([], ""))  # nothing is kept yet, and nobody was there to ask
        entry = self.ok("save", draft=draft["id"], fields=dict(draft["fields"], description="Card first, since most pay so."))["entry"]
        shown = self.drawer()
        self.assertEqual((shown["drafts"], [e["name"] for e in shown["entries"]], entry["fromCard"], entry["workspace"]), ([], ["which-page-first"], "W1", os.path.realpath(self.project)))

    def test_only_the_page_keeps_and_a_session_writes_a_draft(self):
        for action in ("keep", "save", "drop", "ice", "unice"):
            for page in (False, None):
                with self.subTest(action, page=page):
                    status, answer = self.call("POST", "/api/knowledge", {"action": action, "page": page is None, "card": "w1", "fields": RULE})
                    self.assertEqual((status, "only the person keeps" in answer["error"]), (403, True))
        done = self.cli("knowledge", "draft", "--title", "Ask first", "--sentence", "Ask before a release.", "--kind", "rule", "--scope", "me", "--tags", "release", "--card", "w1")
        self.assertIn("once the person says yes", done.stdout)
        [draft] = self.drawer()["drafts"]
        self.assertEqual((draft["written"], draft["source"]["fromCard"], draft["fields"]["title"], board_knowledge.listing()), (True, "W1", "Ask first", []))
        self.assertEqual(board_knowledge.rules_at_start(self.project)[0], "")

    def test_the_agent_that_listens_is_asked_for_title_sentence_and_tags(self):
        self.item("d1", choice="Card", status="closed")
        waiter = subprocess.Popen([sys.executable, str(test_board.CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True, env=dict(os.environ, CLAUDECODE="1"))
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
        draft = self.ok("keep", card="w1", item="d1")["draft"]
        self.assertEqual(draft["asked"], "Claude")
        told = next(json.loads(line) for line in waiter.communicate(timeout=30)[0].splitlines() if line.startswith("{"))
        self.assertEqual((told["title"], told["keep"], told["tagsInUse"]), ("Keep this: Which page first?", draft["fields"]["text"], []))
        self.assertIn("knowledge draft --draft " + draft["id"], told["todo"])
        self.assertIn("--project " + os.path.realpath(self.project), told["todo"])
        done = self.cli("knowledge", "draft", "--draft", draft["id"], "--title", "The card page first", "--sentence", "Build the card page first.", "--tags", "Payment, shop")
        self.assertEqual(done.returncode, 0, done.stderr)
        [held] = self.drawer()["drafts"]
        self.assertEqual((held["written"], held["fields"]["title"], held["fields"]["tags"], held["fields"]["text"]), (True, "The card page first", ["payment", "shop"], draft["fields"]["text"]))
        self.ok("drop", draft=draft["id"])
        late = self.cli("knowledge", "draft", "--draft", draft["id"], "--title", "Too late", "--sentence", "Too late.")
        self.assertIn("Nothing is left to do for it", late.stderr)

    def test_a_finished_card_and_a_line_of_the_chat(self):
        self.assertIn("not finished yet", self.act("keep", card="w1")[1]["error"])
        self.card("w2", no=2, title="Search is slow", state="done", summary="It was the index.", blocks=[{"t": "p", "v": "The night job builds it."}, {"t": "list", "v": ["one", "two"]}])
        self.assertEqual(self.ok("keep", card="W2")["draft"]["fields"], {"title": "Search is slow", "description": "", "text": "It was the index.\nThe night job builds it.\n- one\n- two", "tags": [], "kind": "finding", "scope": "workspace"})
        self.write({"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "w1", "who": "you", "kind": "note", "text": "Never on a Friday.\nPeople are away.", "at": "2026-12-20T10:00:00Z"}})
        line = self.ok("keep", card="w1", line="t1")["draft"]
        self.assertEqual((line["fields"]["kind"], line["fields"]["title"], line["fields"]["text"], line["source"]["fromItem"]), ("rule", "Never on a Friday.", "Never on a Friday.\nPeople are away.", "t1"))

    def test_a_teammates_words_go_in_only_when_they_were_passed_on(self):
        team = {"noteId": "n1", "role": "recipient", "from": {"id": "avery", "name": "Avery"}}
        self.card("note-n1", no=3, title="From Avery: The door code", state="done", summary="Avery's note: The door code", team=team)
        self.write({"op": "set", "collection": "talk", "doc_id": "hub-1", "data": {"stream": "note-n1", "who": "team", "kind": "note", "by": {"id": "avery", "name": "Avery"}, "text": "The door code is on the wall", "at": "2026-12-20T10:00:00Z"}})
        self.assertIn("These words of Avery's are with you alone", self.act("keep", card="note-n1", line="hub-1")[1]["error"])
        card = self.ok("keep", card="note-n1")["draft"]
        self.assertNotIn("door", json.dumps([card["fields"]]))
        self.assertEqual(card["source"]["fromWords"], "Avery")
        self.write({"op": "update", "collection": "talk", "doc_id": "hub-1", "data": {"passedOn": "2026-12-20T11:00:00Z"}})
        line = self.ok("keep", card="note-n1", line="hub-1")["draft"]
        self.assertEqual((line["fields"]["description"], line["fields"]["text"], line["source"]["fromBy"], line["source"]["fromWords"]), ("The door code is on the wall", "", "Avery", "Avery"))
        entry = self.ok("save", draft=line["id"], fields=dict(line["fields"], description="Where the code is."))["entry"]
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
        changed = self.ok("save", draft=draft["id"], base=draft["base"], fields=draft["fields"])["entry"]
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
