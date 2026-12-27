"""Tests of the board running OpenAI's Codex (board_driver.py with agent_codex.py and app_server_client.py), with a stand-in app server
(fake_codex.py): a turn, what goes to the card, its requests as asks, the folder it does not know, and what stops the board.
Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_codex_run_0510.py
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_board import wait_until
from test_driver_0420 import DriverTest, TESTS, after
import agent_antigravity
import agent_codex
import app_server_client
import acp_client
import board_allow
import board_aside
import board_driver
import board_handover
import board_offers
import board_parts

ALICE = {"member": "alice", "name": "Alice"}
TEA = [{"id": "q1", "header": "Drink", "question": "Tea or coffee?", "isOther": True, "options": [{"label": "Tea", "description": "hot"}, {"label": "Coffee", "description": ""}]}]


class CodexTest(DriverTest):
    """DriverTest's board, with the cards W3 (`cx`) and W4 (`cx2`) of the session codex, in a folder Codex trusts."""

    def setUp(self):
        super().setUp()
        self.fake, home = Path(tempfile.mkdtemp(prefix="board-fakecodex-")), Path(tempfile.mkdtemp(prefix="board-home-"))
        command = self.bob / "bin" / "codex"
        command.write_text("#!/bin/sh\nexec '" + sys.executable + "' '" + str(TESTS / "fake_codex.py") + "' \"$@\"\n")
        command.chmod(0o755)
        os.environ.update(FAKE_CODEX=str(self.fake), HOME=str(home), CODEX_HOME=str(home / "codex"), CODEX_SANDBOX_NETWORK_DISABLED="1")
        for folder in (self.fake, home):
            self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.script()
        self.put("streams", "cx", title="A card of its own", no=3, state="idle", owner="codex")
        self.put("streams", "cx2", title="Another", no=4, state="idle", owner="codex")

    def script(self, *turns, **more):
        (self.fake / "plan.json").write_text(json.dumps(dict({"trusted": [str(self.project.resolve())]}, **dict(more, turns=list(turns)))))

    def heard(self, what=None):
        path = self.fake / "log.jsonl"
        entries = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [entry for entry in entries if what in (None, entry["what"])]

    log = heard  # what DriverTest's own checks print

    def flag(self, name):
        (self.fake / name).touch()

    def write(self, text, card="cx", **more):
        return self.note(text, card=card, **more)

    def open_asks(self, count=1):
        self.assertTrue(wait_until(lambda: len(self.asks()) == count, 10), [item["title"] for _, item in self.asks()] + self.heard())
        return sorted(self.asks(), key=lambda pair: pair[1]["n"])

    def one_ask(self, step, text="Go"):
        """A turn with this step, which asks. Gives (the note, the ask's id, its fields)."""
        self.script([step, {"say": "Then on."}])
        note = self.write(text)
        (ask, item), = self.open_asks()
        return note, ask, item

    def answered(self):
        """What the app server got as the answer to its last request."""
        return self.heard("answer")[-1]["result"]

    def alone(self, on=True):
        self.put("meta", "settings", "update", codexWithoutAsking=on)


class TurnTest(CodexTest):
    def test_a_note_starts_a_turn_and_the_answer_comes_to_the_card(self):
        self.script([{"think": "Hm."}, {"say": "I will look."}, {"command": "ls", "output": "a\nb\n"}, {"change": str(self.project.resolve() / "a.txt")}, {"say": "Two files."}, {"say": "And one changed."}])
        note = self.write("How many files are there?")
        self.closed(note)
        start, = self.heard("start")
        self.assertEqual((Path(start["folder"]).resolve(), start["variables"], start["hooks_off"], start["agent"]), (self.project.resolve(), [], "1", "codex"))
        prompt, = self.heard("prompt")
        self.assertEqual(prompt["prompt"], board_driver.PROMPT + " " + board_parts.rule(["W3"]))
        self.assertIn('"reply": "How many files are there?"', prompt["context"])
        self.assertIn("You work on this board as the session codex.", prompt["context"])
        line, = self.lines("cx")
        self.assertEqual((line["text"], line["item"], line["ran"]["commands"]), ("Two files.\n\nAnd one changed.", note, ["ls", "changed a.txt"]))
        self.assertEqual(line["tokens"], 6 * 1100)  # without what came from the cache
        self.assertTrue(wait_until(lambda: self.heard("end"), 5), "the process is still there")

    def test_the_next_turn_goes_on_with_the_conversation(self):
        self.closed(self.write("One"))
        self.closed(self.write("Two"))
        loaded, = self.heard("load")
        self.assertEqual((loaded["sid"], loaded["params"]["excludeTurns"]), ("thread-1", True))
        self.assertIn('"reply": "Two"', self.heard("prompt")[1]["context"])
        self.assertNotIn("Its status:", self.heard("prompt")[1]["context"])  # the board's status comes once
        self.assertEqual(self.lines("cx")[-1]["tokens"], 1100)  # of this turn alone

    def test_a_conversation_set_to_never_ask_in_a_terminal_asks_on_the_board(self):
        """The real one keeps "never" and "no sandbox" over a resume, and lets a model answer unless the person is named as the reviewer."""
        self.closed(self.write("One"))
        kept = json.loads((self.fake / "kept.json").read_text())
        kept["settings"]["thread-1"] = {"approvalPolicy": "never", "approvalsReviewer": "auto_review", "sandbox": {"type": "dangerFullAccess"}}
        (self.fake / "kept.json").write_text(json.dumps(kept))
        self.closed(self.write("Two"))
        wanted = {"approvalPolicy": "on-request", "approvalsReviewer": "user", "sandbox": "workspace-write"}
        for params in (self.heard("open")[0]["params"], self.heard("load")[0]["params"]):
            self.assertEqual({key: params.get(key) for key in wanted}, wanted)
        self.assertEqual([(entry["approvalPolicy"], entry["approvalsReviewer"], entry["sandboxPolicy"]["type"]) for entry in self.heard("settings")], [("on-request", "user", "workspaceWrite")] * 2)

    def test_the_persons_open_network_is_closed_on_the_board(self):
        """Else a command in the sandbox could answer its own request: the board's key is in the project."""
        self.script(config={"sandbox_workspace_write": {"network_access": True}})
        self.closed(self.write("One"))
        self.closed(self.write("Two"))
        for params in (self.heard("open")[0]["params"], self.heard("load")[0]["params"]):
            self.assertEqual(params["config"], {"sandbox_workspace_write.network_access": False})
        self.assertEqual([entry["sandboxPolicy"]["networkAccess"] for entry in self.heard("settings")], [False, False])

    def test_when_codex_confirms_something_else_no_turn_starts(self):
        full, root = {"type": "dangerFullAccess"}, {"type": "workspaceWrite", "networkAccess": False, "writableRoots": ["/elsewhere"]}
        for forced, named in (({"approvalPolicy": "never"}, "approvalPolicy"), ({"approvalsReviewer": "auto_review"}, "approvalsReviewer"), ({"sandbox": full}, "sandbox"),
                              ({"sandbox": {"type": "workspaceWrite", "networkAccess": True}}, "sandbox"), ({"sandbox": root}, "sandbox"), ({"sandbox": None}, "sandbox")):
            with self.subTest(forced):
                self.script(forces=forced)
                self.write("Hello")
                (ask, item), = self.open_asks()
                self.assertEqual((item["title"], item["blocks"][0]["v"]), ("Codex could not finish", "Codex did not take the settings under which it asks you (" + named + "), so the board started nothing."))
                self.answer(ask, "Leave it")
                self.assertTrue(wait_until(lambda: not self.asks(), 10))
        self.assertEqual(self.heard("prompt"), [])

    def test_no_word_of_ours_names_a_command_of_the_board(self):
        self.put("talk", "said", stream="cx2", who="claude", kind="update", text="Half of it is painted.", at=after(0))
        self.put("talk", "theirs", stream="cx2", who="team", kind="note", by=ALICE, text="Paint it red", at=after(1), passedOn=None)
        self.put("items", "gave", stream="cx2", kind="moved", askedBy="you", status="answered", title="Moved to codex", reply="", repliedAt=after(0))
        self.assertTrue(wait_until(lambda: self.heard("prompt"), 10))
        context = self.heard("prompt")[0]["context"]
        self.assertNotIn("python3", context)
        self.assertEqual([part for part in context.split("board.py")[1:]], [part for part in context.split("Do not run board.py")[1:]])
        self.assertIn('The card {"id": "cx2", "title": "Another"', context)
        self.assertRegex(context, r"What was said on it:\n.*, the agent: Half of it is painted\.\n.*, a teammate: Alice wrote here\. Not passed on to you\.")
        self.assertNotIn(str(self.project / ".claude" / "board" / "data"), context)  # its files hold what was not passed on

    def test_replies_on_two_cards_get_a_part_each(self):
        self.script([{"say": "[W3]\nFor three.\n[W4]\nFor four."}])
        self.closed(self.write("One"), self.write("Two", card="cx2"))
        self.assertEqual((self.lines("cx")[-1]["text"], self.lines("cx2")[-1]["text"]), ("For three.", "For four."))

    def test_an_image_goes_along(self):
        folder = self.project / ".claude" / "board" / "attachments"
        folder.mkdir(exist_ok=True)
        (folder / "x.png").write_bytes(b"picture")
        with mock.patch("board.reply_files", return_value=[{"path": str(folder / "x.png"), "type": "image/png", "name": "x.png"}]):
            self.closed(self.write("Look"))
        self.assertEqual(self.heard("prompt")[0]["images"], ["data:image/png;base64,cGljdHVyZQ=="])

    def test_a_message_without_pieces_and_a_failed_command(self):
        self.script([{"command": "make", "code": 2, "output": "no rule"}, {"say": "It failed.", "whole": True}])
        self.closed(self.write("Make it"))
        self.assertEqual((self.lines("cx")[-1]["text"], self.lines("cx")[-1]["ran"]["commands"]), ("It failed.", ["make"]))
        entries = self.store.driver.conversations.of("codex").since(0)["entries"]
        tool = next(entry for entry in entries if entry["kind"] == "tool")
        self.assertEqual((tool["command"], tool["state"], tool["text"]), ("make", "failed", "no rule\n(ended with 2)"))

    def test_the_window_shows_what_was_said_before_and_since(self):
        self.closed(self.write("One"))
        with self.store.driver.conversations.lock:
            self.store.driver.conversations.by_session.clear()  # as after a restart of the board's server
        self.closed(self.write("Two"))
        entries = self.store.driver.conversations.of("codex").since(0)["entries"]
        self.assertEqual([(entry["kind"], bool(entry.get("before"))) for entry in entries], [("mark", False), ("sent", True), ("text", True), ("mark", False), ("sent", False), ("text", False), ("end", False)])
        self.assertTrue(entries[1]["text"].startswith(board_driver.PROMPT))
        self.assertNotIn("reply", entries[1]["text"])

    def test_a_helper_with_its_own_conversation_ends_no_turn_and_what_it_runs_is_said(self):
        self.script([{"helper": "Not for the card.", "runs": "make docs"}, {"say": "Mine."}])
        self.closed(self.write("Go"))
        self.assertEqual((self.lines("cx")[-1]["text"], self.lines("cx")[-1]["ran"]["commands"]), ("Mine.", ["make docs"]))


class AskTest(CodexTest):
    def test_a_command_outside_the_sandbox_is_asked(self):
        note, ask, item = self.one_ask({"permit": "touch /elsewhere/a"})
        self.assertEqual((item["title"], item["options"]), ("Codex asks: touch /elsewhere/a", ["Allow once", "Deny"]))
        self.assertEqual([block["v"] for block in item["blocks"]], ["touch /elsewhere/a", "Codex says: May I run it?", agent_codex.DRIVE_WHY, "To say more to Codex, write a note on the card."])
        self.assertEqual(self.heard("ran"), [])
        self.answer(ask, "Allow once")
        self.closed(note, ask)
        self.assertEqual((self.answered(), len(self.heard("ran"))), ({"decision": "accept"}, 1))
        self.assertNotIn("ran", self.lines("cx")[-1])  # the person was asked

    def test_a_no_is_a_no_and_the_turn_goes_on(self):
        note, ask, _ = self.one_ask({"permit": "touch /elsewhere/a"})
        self.answer(ask, "Deny")
        self.closed(note, ask)
        self.assertEqual((self.answered(), self.heard("ran"), self.lines("cx")[-1]["text"]), ({"decision": "decline"}, [], "Then on."))
        self.assertNotIn("ran", self.lines("cx")[-1])

    def test_what_codex_itself_declined_did_not_run(self):
        """Such as by a rule of the person's own settings: the item ends as declined and no request came."""
        with mock.patch.object(app_server_client.AppServerClient, "command_request", side_effect=KeyError):  # so the driver refuses it
            self.script([{"permit": "touch b"}, {"say": "Not done."}])
            self.closed(self.write("Go"))
        self.assertNotIn("ran", self.lines("cx")[-1])

    def test_words_beside_an_option_run_nothing(self):
        _, ask, _ = self.one_ask({"permit": "touch b"})
        self.answer(ask, "Allow once", "but only once")
        self.assertTrue(wait_until(lambda: "Nothing was run on that" in str(self.item(ask).get("answer")), 10))
        self.assertEqual(self.heard("answer"), [])

    def test_a_change_to_a_file_is_shown_whole(self):
        note, ask, item = self.one_ask({"change": "/elsewhere/a.txt", "asks": True})
        self.assertEqual(item["title"], "Codex asks: change /elsewhere/a.txt")
        self.assertEqual([block["v"] for block in item["blocks"][:2]], ["/elsewhere/a.txt", "/elsewhere/a.txt (update)\n@@ -1 +1 @@\n-heron\n+ibis\n"])
        self.answer(ask, "Deny")
        self.closed(note, ask)
        self.assertEqual(self.answered(), {"decision": "decline"})

    def test_the_network_names_the_host(self):
        request = {"networkApprovalContext": {"host": "example.com", "protocol": "https"}}
        note, ask, item = self.one_ask({"permit": "curl https://example.com", "request": request})
        self.assertEqual(item["title"], "Codex asks: reach example.com (https)")
        self.assertIn("curl https://example.com", json.dumps(item["blocks"]))
        turn = self.store.driver.sessions["codex"].now
        self.assertEqual(([call["status"] for call in turn.tools.values()][0], board_aside.works(turn)), ("in_progress", True))  # the command runs and waits for the network
        self.assertEqual(self.store.driver.kept["turns"]["codex"]["tool"], "curl https://example.com")  # which a restarted server must know
        self.answer(ask, "Allow once")
        self.closed(note, ask)
        self.assertEqual(self.lines("cx")[-1]["ran"]["commands"], ["curl https://example.com"])

    def test_words_for_a_running_command_leave_it_started(self):
        note, ask, item = self.one_ask({"permit": "python3", "request": {"kind": "writeStdin"}})
        self.assertEqual((item["title"], self.store.driver.kept["turns"]["codex"]["tool"]), ("Codex asks: write to a command that runs", "python3"))
        self.answer(ask, "Deny")
        self.closed(note, ask)

    def test_more_access_is_for_this_turn_only(self):
        wanted = {"network": {"enabled": True}, "fileSystem": None}
        note, ask, item = self.one_ask({"access": wanted})
        self.assertEqual(item["title"], "Codex asks: more access for the rest of this turn")
        self.answer(ask, "Allow once")
        self.closed(note, ask)
        self.assertEqual(self.answered(), {"permissions": wanted, "scope": "turn"})

    def test_a_no_to_more_access_gives_none(self):
        note, ask, _ = self.one_ask({"access": {"network": {"enabled": True}}})
        self.answer(ask, "Deny")
        self.closed(note, ask)
        self.assertEqual(self.answered(), {"permissions": {}, "scope": "turn"})

    def test_a_tool_of_an_mcp_server_is_asked(self):
        note, ask, item = self.one_ask({"server": "Allow notes to run add?"})
        self.assertEqual((item["title"], item["options"]), ("Codex asks: Allow notes to run add?", ["Allow once", "Deny"]))
        self.assertIn('"text": "ibis"', json.dumps(item["blocks"]).replace('\\"', '"'))
        self.answer(ask, "Deny")
        self.closed(note, ask)
        self.assertEqual(self.answered(), {"action": "decline", "content": None})

    def test_a_tool_of_an_mcp_server_that_does_not_ask_is_on_the_turns_line(self):
        self.script([{"server": None}, {"say": "Noted."}])
        self.closed(self.write("Go"))
        self.assertEqual(self.lines("cx")[-1]["ran"], {"n": 1, "commands": ["used notes: add"], "others": 1})

    def test_a_request_the_board_does_not_know_is_refused(self):
        self.script([{"unknown": "item/somethingNew/requestApproval"}, {"unknown": "execCommandApproval"}, {"say": "Not done."}])
        self.closed(self.write("Go"))
        self.assertEqual([(entry["result"], entry["error"]["code"]) for entry in self.heard("answer")], [(None, -32601)] * 2)
        self.assertEqual(self.lines("cx")[-1]["text"], "Not done.")

    def test_a_question_that_waits_is_an_ask(self):
        note, ask, item = self.one_ask({"form": TEA})
        self.assertEqual((item["title"], item["options"]), ("Codex asks: Tea or coffee? - Tea: hot", ["Tea", "Coffee"]))
        self.answer(ask, "Tea", "with milk")
        self.closed(note, ask)
        self.assertEqual(self.answered(), {"answers": {"q1": {"answers": ["Tea", "Tea: with milk"]}}})

    def test_a_secret_is_not_asked_for_on_the_board(self):
        self.script([{"form": [dict(TEA[0], isSecret=True)]}, {"say": "Without it."}])
        self.closed(self.write("Go"))
        self.assertEqual(self.answered(), {"answers": {}})
        self.assertIn("a form the board cannot show", self.lines("cx")[0]["text"])

    def test_a_question_that_does_not_wait_is_an_open_question_and_its_answer_the_next_turn(self):
        self.script([{"ask": "Tea or coffee?", "options": ["Tea", "Coffee"]}, {"say": "Tell me."}], [{"say": "Tea it is."}])
        self.closed(self.write("Ask me"))
        question, = [doc for doc in self.store.listing("items") if doc["data"].get("title") == "Tea or coffee?"]
        self.assertEqual((question["data"]["options"], question["data"]["status"], self.state("cx")), (["Tea", "Coffee"], "open", "you"))
        self.reply(question["id"], "Tea")
        self.closed(question["id"])
        self.assertIn('"choice": "Tea"', self.heard("prompt")[1]["context"])
        self.assertEqual(self.lines("cx")[-1]["text"], "Tea it is.")

    def test_a_turn_that_only_asks_says_nothing_more(self):
        self.script([{"ask": "Tea or coffee?", "options": ["Tea"]}])
        self.closed(self.write("Ask me"))
        line, = self.lines("cx")
        self.assertEqual((line["kind"], line["text"], line["tokens"]), ("ask", "Tea or coffee?", 1100))

    def test_a_note_on_another_card_does_not_wait_for_the_question(self):
        self.script([{"permit": "touch b"}], [{"say": "For four."}], [{"permit": "touch b"}, {"say": "Made."}])
        note = self.write("Make b")
        (ask, _), = self.open_asks()
        other = self.write("Quick one", card="cx2")
        self.closed(other)
        self.assertEqual(self.lines("cx2")[-1]["text"], "For four.")
        self.assertEqual(self.item(ask)["status"], "open")
        self.answer(ask, "Allow once")
        self.closed(note, ask)
        self.assertIn("Your request was allowed: touch b", self.heard("prompt")[2]["prompt"])
        self.assertEqual((len(self.heard("ran")), self.asks(), self.lines("cx")[-1]["text"]), (1, [], "Made."))  # not asked twice


class FolderTest(CodexTest):
    def script(self, *turns, **more):
        super().script(*turns, **dict({"trusted": []}, **more))

    def test_the_person_is_asked_once_before_anything_starts(self):
        note = self.write("Hello")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], item["options"], item["blocks"][0]["v"]), ("May Codex work in this folder?", ["Yes, trust this folder", "Leave it"], str(self.project.resolve())))
        self.assertIn("Codex notes nothing", item["blocks"][1]["v"])
        self.assertEqual((self.heard("open"), self.heard("prompt")), ([], []))
        self.answer(ask, "Yes, trust this folder")
        self.closed(note, ask)
        self.assertEqual(self.heard("open")[0]["params"]["sandbox"], "workspace-write")
        self.closed(self.write("Again"))
        self.assertEqual((self.asks(), self.heard("load")[0]["params"]["sandbox"]), ([], "workspace-write"))
        self.assertEqual(json.loads((self.project / ".claude" / "board" / "drive.json").read_text())["folders"], {"codex": [str(self.project.resolve())]})

    def test_leave_it_starts_nothing(self):
        note = self.write("Hello")
        (ask, _), = self.open_asks()
        self.answer(ask, "Leave it")
        self.closed(note, ask)
        self.stays(lambda: not self.heard("open"), 1)
        self.write("And now?")
        self.assertEqual(self.open_asks()[0][1]["title"], "May Codex work in this folder?")

    def test_the_question_names_the_repository_that_codex_will_trust(self):
        (self.project / ".git").mkdir()
        inside = self.project / "docs" / "deep"
        inside.mkdir(parents=True)
        self.assertEqual(agent_codex.trust_target(inside), self.project.resolve())
        with mock.patch.object(self.store.driver, "conversation", return_value=(None, str(inside), "")):
            note = self.write("Hello")
            (ask, item), = self.open_asks()
            self.assertEqual(item["blocks"][0]["v"], str(self.project.resolve()))
            self.assertIn("as trusted: that counts in the terminal too", item["blocks"][1]["v"])
            self.answer(ask, "Yes, trust this folder")
            self.closed(note, ask)

    def test_the_home_folder_is_not_offered(self):
        for home in (self.project.resolve(), self.project.resolve() / "mia"):
            with self.subTest(home), mock.patch.dict(os.environ, HOME=str(home)):
                self.write("Hello")
                (ask, item), = self.open_asks()
                self.assertEqual((item["title"], item["options"], item["blocks"][1]["v"]), ("Codex cannot work in this folder", ["Try again"], agent_codex.FOLDER_TOO_WIDE))
                self.put("items", ask, "update", status="closed")
        self.assertEqual(self.heard("open"), [])

    def test_the_persons_settings_make_it_narrower_and_never_wider(self):
        def place(level="trusted", **config):
            client = mock.Mock()
            client.call.return_value = {"config": dict({"projects": {str(self.project.resolve()): {"trust_level": level}}}, **config)}
            found = agent_codex.folder_place(client, self.project, False)
            return found["sandbox"], found["approvalPolicy"]
        self.assertEqual(place(), ("workspace-write", "on-request"))
        self.assertEqual(place(sandbox_workspace_write={"network_access": True}), ("workspace-write", "on-request"))
        self.assertEqual(place(sandbox_mode="danger-full-access", approval_policy="never"), ("workspace-write", "on-request"))
        self.assertEqual(place(default_permissions=":danger-full-access"), ("workspace-write", "on-request"))
        self.assertEqual(place(approval_policy="untrusted")[1], "untrusted")
        self.assertEqual(place(approval_policy={"granular": {}})[1], "untrusted")
        self.assertEqual(place(level="untrusted")[1], "untrusted")
        for narrow in ({"sandbox_mode": "read-only"}, {"default_permissions": ":read-only"}, {"default_permissions": "mine"}, {"sandbox_mode": "something new"},
                       {"sandbox_mode": "workspace-write", "default_permissions": ":read-only"}, {"sandbox_workspace_write": {"something_new": True, "network_access": True}}):
            self.assertEqual(place(**narrow), ("read-only", "on-request"), narrow)
        # Where it could write what the person allowed (board_trust.py), it only reads.
        kept = os.environ["RIVER_BOARD_HOME"]
        self.assertEqual(place(sandbox_workspace_write={"writable_roots": [str(Path(kept).parent)]})[0], "read-only")
        with mock.patch.dict(os.environ, RIVER_BOARD_HOME=str(self.project / "home")):
            self.assertEqual(place()[0], "read-only")

    def test_a_trusted_checkout_counts_for_its_folders_and_worktrees(self):
        base = Path(tempfile.mkdtemp(prefix="board-git-")).resolve()
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        (base / "repo" / ".git" / "worktrees" / "tree").mkdir(parents=True)
        (base / "repo" / "sub").mkdir()
        (base / "tree").mkdir()
        (base / "tree" / ".git").write_text("gitdir: " + str(base / "repo" / ".git" / "worktrees" / "tree") + "\n")
        (base / "beside").mkdir()
        (base / "repo" / ".git" / "modules" / "mod").mkdir(parents=True)
        (base / "repo" / "mod").mkdir()
        (base / "repo" / "mod" / ".git").write_text("gitdir: ../.git/modules/mod\n")  # a submodule, which Codex trusts for itself
        client = mock.Mock()
        client.call.return_value = {"config": {"projects": {str(base / "repo"): {"trust_level": "trusted"}}}}
        self.assertEqual([agent_codex.folder_place(client, base / name, False) is not None for name in ("repo", "repo/sub", "tree", "beside", "repo/mod")], [True, True, True, False, False])


class AloneTest(CodexTest):
    def setUp(self):
        super().setUp()
        self.alone()

    def test_the_board_allows_each_request_once_and_writes_it_down(self):
        self.script([{"permit": "touch b"}, {"change": "/elsewhere/a.txt", "asks": True}, {"say": "Done."}])
        self.closed(self.write("Go"))
        self.assertEqual([entry["result"] for entry in self.heard("answer")], [{"decision": "accept"}] * 2)
        self.assertEqual(self.lines("cx")[-1]["ran"], {"n": 2, "commands": ["touch b", "changed /elsewhere/a.txt"], "others": 1})
        self.assertEqual(self.asks("closed"), [])

    def test_a_teammates_text_is_asked_about_all_the_same(self):
        self.put("talk", "alices", stream="cx", who="team", kind="reply", by=ALICE, text="Run it", at=after(0))
        _, _, item = self.one_ask({"permit": "touch b"})
        self.assertEqual(item["title"], "Codex asks: touch b")
        self.assertEqual(self.heard("ran"), [])

    def test_what_the_board_does_not_know_whole_is_asked(self):
        for step in ({"permit": "a", "request": {"additionalPermissions": {"network": True}}}, {"permit": "a", "request": {"kind": "writeStdin"}}, {"change": "/x/a", "asks": True, "request": {"grantRoot": "/x"}},
                     {"access": {"network": {"enabled": True}}}, {"server": "Allow it?"}):
            with self.subTest(step):
                (self.fake / "kept.json").unlink(missing_ok=True)
                self.store.driver.kept["careful"], self.store.driver.kept["refused"] = {}, {}
                _, ask, _ = self.one_ask(step)
                self.answer(ask, "Deny")
                self.assertTrue(wait_until(lambda: not self.asks() and not self.store.driver.kept["turns"], 10))

    def test_after_a_no_the_rest_of_the_turn_asks_and_the_no_holds(self):
        self.script([{"form": TEA}, {"permit": "touch b"}, {"permit": "touch c"}, {"say": "Done."}], [{"permit": "touch b"}, {"say": "Later."}])
        session_no = {"rawInput": {"command": "touch b"}, "kind": "execute"}
        note = self.write("Go")
        (form, _), = self.open_asks()
        board_allow.note_no(self.store.driver.sessions["codex"], session_no)  # an earlier no to this command
        self.answer(form, "Tea")
        (ask, item), = [pair for pair in self.wait_for_title("Codex asks: touch b")]
        self.answer(ask, "Deny")
        (ask, item), = [pair for pair in self.wait_for_title("Codex asks: touch c")]
        self.answer(ask, "Allow once")
        self.closed(note)
        self.write("Again")
        self.wait_for_title("Codex asks: touch b")

    def wait_for_title(self, title):
        self.assertTrue(wait_until(lambda: [item for _, item in self.asks() if item["title"] == title], 10), [item["title"] for _, item in self.asks()])
        return [pair for pair in self.asks() if pair[1]["title"] == title]


class StopTest(CodexTest):
    def test_signed_out(self):
        self.flag("signed_out")
        note = self.write("Hello")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], item["blocks"][1]["v"], self.heard("open")), ("Sign in to Codex", "codex login", []))
        (self.fake / "signed_out").unlink()
        self.answer(ask, "Try again")
        self.closed(note, ask)

    def test_signed_out_in_the_middle_of_a_turn(self):
        self.script([{"fail": {"message": "unexpected status 401 Unauthorized", "codexErrorInfo": {"httpConnectionFailed": {"httpStatusCode": 401}}}}])
        self.write("Hello")
        self.assertEqual(self.open_asks()[0][1]["title"], "Sign in to Codex")

    def test_the_plans_limit_is_used_up(self):
        self.script([{"fail": {"message": "Try again at 14:05.", "codexErrorInfo": "usageLimitExceeded"}}])
        note = self.write("Hello")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], item["blocks"][1]["v"]), ("Codex's quota is used up", "Codex said: Try again at 14:05."))
        self.answer(ask, "Try again")
        self.closed(note, ask)

    def test_it_dies_before_and_after_it_ran_something(self):
        self.script([{"die": True}], [{"say": "Now it works."}])
        self.closed(self.write("Hello"))  # once more, by itself
        self.assertTrue(self.heard("prompt")[1]["prompt"].startswith(board_driver.PROMPT_AGAIN))
        self.script([], [], [{"command": "make"}, {"die": True}])
        self.write("Make it")
        (_, item), = self.open_asks()
        self.assertIn("after it had started: make", item["blocks"][0]["v"])

    def test_another_window_has_the_conversation(self):
        self.closed(self.write("One"))
        self.flag("busy")
        note = self.write("Two")
        self.assertTrue(wait_until(lambda: self.store.driver.view()["codex"]["state"] == "busy", 10))
        view = self.store.driver.view()["codex"]
        self.assertEqual((view["line"], view["do"]), ("Codex's conversation is open in another window", "Close it there"))
        (self.fake / "busy").unlink()
        self.closed(note)
        self.assertEqual(len(self.heard("open")), 1)

    def test_a_conversation_that_is_gone_gives_a_new_one(self):
        self.closed(self.write("One"))
        kept = json.loads((self.fake / "kept.json").read_text())
        (self.fake / "kept.json").write_text(json.dumps(dict(kept, items={})))
        self.closed(self.write("Two"))
        self.assertEqual([entry["sid"] for entry in self.heard("open")], ["thread-1", "thread-2"])

    def test_words_that_cannot_be_handed_over_start_no_turn(self):
        with mock.patch.object(board_handover, "run_hook", return_value=""):
            self.write("Hello")
            (_, item), = self.open_asks()
        self.assertIn("the board could not hand over what you wrote", item["blocks"][0]["v"])
        self.assertEqual(self.heard("prompt"), [])

    def test_a_card_marked_done_ends_its_turn(self):
        self.one_ask({"permit": "touch b"})
        self.put("streams", "cx", "update", state="done", doneBy="you", doneAt=after(0))
        self.assertTrue(wait_until(lambda: not self.asks() and self.heard("answer"), 10))
        self.assertEqual((self.answered(), self.heard("ran")), ({"decision": "cancel"}, []))


    def test_a_command_that_runs_is_gone_after_the_board_ends_the_turn(self):
        """It is in a group of its own, so only Codex can end it: it is told to stop, and gets longer than the three seconds of the others."""
        with mock.patch.object(acp_client, "STOP_SECONDS", 0.5):
            self.script([{"lingers": 1.5}])
            self.write("Wait")
            self.assertTrue(wait_until(lambda: self.heard("child"), 10))
            self.store.driver.sessions["codex"].client.stop()
        self.assertEqual([entry["what"] for entry in self.heard()][-2:], ["interrupt", "end"])
        self.assertFalse(self.alive(self.heard("child")[0]["number"]))

    def test_the_end_of_the_boards_server_gives_it_that_time_too(self):
        with mock.patch.object(board_driver, "STOP_SECONDS", 0.5):
            self.script([{"lingers": 1.5}])
            self.write("Wait")
            self.assertTrue(wait_until(lambda: self.heard("child"), 10))
            self.store.driver.stop()
        self.assertIn("interrupt", [entry["what"] for entry in self.heard()])
        self.assertFalse(self.alive(self.heard("child")[0]["number"]))

    def alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True


class SameThingTest(CodexTest):
    """A no holds for the same thing in another form."""

    def setUp(self):
        super().setUp()
        self.session = board_driver.Session(self.store.driver, "codex", agent_codex)
        self.turn = board_driver.Turn("thread-1", [({"id": "cx"}, {"id": "x"})])

    def persons(self, call):
        return board_allow.is_the_persons(self.session, self.turn, call)

    def network(self, host, command="curl x", protocol="https"):
        return {"kind": "fetch", "title": "reach " + host, "rawInput": {"host": host, "protocol": protocol, "for the command": command}}

    def files(self, *paths, kind="edit"):
        return {"kind": kind, "locations": [{"path": path} for path in paths], "content": []}

    def command(self, text, cwd=None):
        return {"kind": "execute", "rawInput": dict({"command": text}, **({"cwd": cwd} if cwd else {}))}

    def test_a_host_is_the_same_by_any_command_and_protocol(self):
        board_allow.note_no(self.session, self.network("example.com"))
        self.assertTrue(self.persons(self.network("Example.com", "wget y", "http")))
        self.assertTrue(self.persons(self.command("wget https://example.com/a")))
        self.assertFalse(self.persons(self.network("example.org")))
        board_allow.note_yes(self.session, self.network("example.com", "other"))
        self.assertFalse(self.persons(self.network("example.com")))

    def test_a_host_without_a_dot_and_an_address(self):
        for host, other, commands in (("localhost", "127.0.0.1", ["curl http://localhost:8080/x", "nc 127.0.0.1 80", "curl 'http://[::1]:80/'"]), ("intranet", "INTRANET.", ["curl http://intranet/a", "ssh mia@intranet"]),
                                      ("2001:db8::1", "[2001:db8:0:0::1]", ["curl http://[2001:db8::1]:80/", "ping6 2001:db8::1"]), ("192.0.2.7", "192.0.2.7", ["curl 192.0.2.7:80"])):
            with self.subTest(host):
                self.store.driver.kept["refused"] = {}
                board_allow.note_no(self.session, self.network(host))
                self.assertTrue(self.persons(self.network(other, "other")))
                self.assertEqual([command for command in commands if not self.persons(self.command(command))], [])
                self.assertFalse(self.persons(self.command("curl http://elsewhere/ 10:30")))

    def test_the_network_for_a_command_that_got_a_no(self):
        board_allow.note_no(self.session, self.command("make"))
        self.assertTrue(self.persons(self.network("example.com", "make")))

    def test_each_file_of_a_change_counts(self):
        board_allow.note_no(self.session, self.files("/x/a", "/x/b"))
        for call in (self.files("/x/b"), self.files("/x/c", "/x/a"), self.files("/x/a", kind="delete"), self.files("/x/../x/B")):
            self.assertTrue(self.persons(call), call)
        self.assertFalse(self.persons(self.files("/x/c")))
        board_allow.note_yes(self.session, self.files("/x/a"))
        self.assertEqual((self.persons(self.files("/x/a")), self.persons(self.files("/x/b"))), (False, True))

    def test_an_allow_in_another_folder_does_not_clear_a_no(self):
        board_allow.note_no(self.session, self.command("rm -r build", "/a"))
        self.assertTrue(self.persons(self.command("rm  -r build", "/b")))
        board_allow.note_yes(self.session, self.command("rm -r build", "/b"))
        self.assertTrue(self.persons(self.command("rm -r build", "/a")))
        board_allow.note_yes(self.session, self.command("rm -r build", "/a"))
        self.assertFalse(self.persons(self.command("rm -r build", "/a")))

    def test_a_no_from_before_still_holds(self):
        """The keys that 0.49.1 and 0.50.0 wrote."""
        self.store.driver.kept["refused"]["codex"] = [board_allow.subject(self.command("make")), board_allow.subject(self.files("/x/a"))]
        self.assertTrue(self.persons(self.command("make", "/b")) and self.persons(self.files("/x/a")))
        board_allow.note_yes(self.session, self.command("make", "/b"))
        self.assertFalse(self.persons(self.command("make", "/b")))

    def test_why_it_asks_is_known_of_codex_alone(self):
        call = dict(self.command("make"), toolCallId="t")
        params = {"sessionId": "thread-1", "toolCall": call, "options": app_server_client.OPTIONS, "reason": "To build."}
        self.assertIsNone(board_allow.option_to_allow(self.turn, params, call))  # any other agent: the person is asked
        self.assertEqual(board_allow.option_to_allow(self.turn, params, call, agent_codex.DRIVE_REQUEST_KEYS), "accept")
        self.assertFalse(hasattr(agent_antigravity, "DRIVE_REQUEST_KEYS"))


class OldVersionTest(CodexTest):
    def script(self, *turns, **more):
        super().script(*turns, **dict({"version": "0.178.0"}, **more))

    def test_an_old_version_is_not_run_and_the_page_says_so(self):
        self.assertTrue(wait_until(lambda: self.store.driver.problem(agent_codex) == agent_codex.DRIVE_UPDATE_WORDS, 10))
        self.write("Hello")
        self.stays(lambda: not self.heard("start"), 1)


class QuestionsToCodexTest(CodexTest):
    """What the adapter asks a short app server, which opens no conversation."""

    def hooks(self, *states):
        script = self.project / "board_hooks.py"
        names = ["sessionStart", "userPromptSubmit", "stop"]
        return [{"eventName": name, "command": agent_codex.hook_command(script, event), "handlerType": "command", "trustStatus": state}
                for name, event, state in zip(names, ("start", "prompt", "stop"), states)] + [{"eventName": "stop", "command": "echo mine", "trustStatus": "untrusted"}]

    def test_doctor_says_which_hooks_are_not_trusted(self):
        self.assertIsNone(agent_codex.trust_line(self.project))  # none installed: the hooks line says it
        agent_codex.codex_home().mkdir(parents=True)
        agent_codex.hooks_path().write_text(json.dumps(agent_codex.hooks_with_ours({}, "/x/board_hooks.py")))
        self.script(hooks=self.hooks("trusted", "trusted", "trusted"))
        self.assertEqual(agent_codex.trust_line(self.project)[:2], ("hooktrust", "ok"))
        self.script(hooks=self.hooks("trusted", "untrusted", "modified"))
        found = agent_codex.trust_line(self.project)
        self.assertEqual((found[1], found[3]), ("problem", agent_codex.HOOKS_TRUST_HINT))
        self.assertIn("UserPromptSubmit (not trusted yet), Stop (changed since you trusted them", found[2])
        self.script(hooks=[])
        self.assertIn("SessionStart (not read by Codex)", agent_codex.trust_line(self.project)[2])
        self.assertEqual(self.heard("open"), [])

    def test_the_limits_for_the_meters(self):
        self.assertEqual(agent_codex.rate_limits(self.project), [{"name": "primary", "usedPercent": 25, "minutes": 300, "resetsAt": 1798140000}])

    def test_no_answer_is_no_answer(self):
        with mock.patch.object(agent_codex, "cli_executable", return_value="/bin/cat"):
            self.assertIsNone(agent_codex.rate_limits(self.project))


class NameTest(CodexTest):
    def test_it_is_codex_but_where_it_was_the_home_session_before(self):
        import board
        os.environ["RIVER_BOARD_AGENT"] = "codex"
        self.assertEqual(board.agent_session(self.project), "codex")
        self.seen("old-two", "codex")
        self.assertEqual(board.agent_session(self.project), "home")
        self.assertIs(self.store.driver.adapter_of("home"), agent_codex)  # and the board runs it
        self.put("talk", "theirs", stream="other", who="claude", kind="update", text="Done", sid="forgotten", at=after(0))  # of a conversation the record no longer has
        self.assertEqual((board.agent_session(self.project), self.store.driver.adapter_of("home")), ("codex", None))

    def seen(self, sid, agent):
        self.assertEqual(self.call("POST", "/api/seen", {"sid": sid, "event": "prompt", "agent": agent, "folder": str(self.project), "session": "home"})[0], 200)

    def test_a_note_on_a_card_of_claudes_never_goes_to_codex(self):
        """Also when a conversation of Codex was the last one seen in the folder of a board that Claude Code opened."""
        import board
        os.environ["RIVER_BOARD_AGENT"] = "codex"
        self.seen("old-one", "claude")
        self.seen("old-two", "codex")
        self.assertEqual((board.agent_session(self.project), self.store.driver.adapter_of("home")), ("codex", None))
        self.assertIsNone(self.store.records_for_page()["old-two"]["drive"])  # so the page does not say that the board starts it
        self.write("For Claude", card="other")
        self.stays(lambda: not self.heard("start"), 1)
        self.store.records.pop("old-one")
        self.assertIs(self.store.driver.adapter_of("home"), agent_codex)
        self.assertEqual(self.store.records_for_page()["old-two"]["drive"]["agent"], "codex")
        self.store.claude_ids["home"] = "a-waiter"  # a Claude session listened under the name once
        self.assertIsNone(self.store.driver.adapter_of("home"))


class ConnectedNameTest(CodexTest):
    """A Codex conversation that the person gave a name of their own with Connect."""

    def connect(self, name, sid="codex-one"):
        board_offers.write_answer(self.project, sid, {"answer": "connect", "name": name, "at": after(0)})
        self.seen(sid, "codex", name)

    def seen(self, sid, agent, name):
        self.call("POST", "/api/seen", {"sid": sid, "event": "prompt", "agent": agent, "folder": str(self.project), "session": name})

    def test_the_board_runs_codex_under_that_name(self):
        self.seen("codex-two", "codex", "side")  # as in a folder that joined with this name
        self.assertIsNone(self.store.driver.adapter_of("side"))
        self.connect("tools")
        self.assertIs(self.store.driver.adapter_of("tools"), agent_codex)

    def test_not_under_a_name_that_claude_code_ever_had(self):
        self.seen("claude-one", "claude", "tools")
        self.connect("tools")
        self.assertIsNone(self.store.driver.adapter_of("tools"))
        self.store.claude_ids["docs"] = "a-waiter"
        self.connect("docs", "codex-three")
        self.assertIsNone(self.store.driver.adapter_of("docs"))
        self.put("talk", "theirs", stream="other", who="claude", kind="update", text="Done", sid="claude-one", at=after(0))
        self.connect("home", "codex-four")  # the home session of a board that Claude Code opened
        self.assertIsNone(self.store.driver.adapter_of("home"))
        self.put("streams", "cx", "update", owner="home")
        self.write("For Claude")
        self.stays(lambda: not self.heard("start"), 1)


class PhoneAndTabTest(CodexTest):
    def test_what_codex_asks_waits_for_its_push_to_the_phone(self):
        _, ask, item = self.one_ask({"permit": "touch b"})
        self.assertEqual((bool(item.get("agentAskAt")), item.get("pushedAt")), (True, None))
        self.answer(ask, "Deny")
        self.assertTrue(wait_until(lambda: not self.asks() and not self.store.driver.kept["turns"], 10))
        self.script([], [{"ask": "Tea or coffee?", "options": ["Tea"]}])
        self.closed(self.write("Ask me"))
        question, = [doc["data"] for doc in self.store.listing("items") if doc["data"].get("title") == "Tea or coffee?"]
        self.assertEqual((bool(question.get("agentAskAt")), question.get("pushedAt")), (True, None))

    def test_the_installer_brings_the_tab_that_the_first_steps_name(self):
        self.put("streams", "cx", "update", archived=True)
        self.put("streams", "cx2", "update", archived=True)
        self.store.commit([], restore=False, tabs=[])
        self.store.driver.kept["tabbed"] = []
        self.store.driver.give_tabs()
        self.assertEqual(self.store.driver.kept["tabbed"], [])
        self.put("meta", "steps", added={"codex": after(0)})
        self.store.driver.give_tabs()
        self.assertEqual(self.store.driver.kept["tabbed"], ["codex"])
        self.assertIn("codex", self.store.tabs())


class SandboxTest(unittest.TestCase):
    def test_board_py_says_what_blocks_it_and_the_two_ways(self):
        import board
        project = Path(tempfile.mkdtemp(prefix="board-sandbox-"))
        self.addCleanup(shutil.rmtree, project, ignore_errors=True)
        with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "codex", "CODEX_SANDBOX_NETWORK_DISABLED": "1"}), self.assertRaises(SystemExit) as ended:
            board.connect(project)
        self.assertIn("Codex's sandbox keeps this command from the board's server", str(ended.exception))
        self.assertIn(agent_codex.SANDBOX_WAYS, str(ended.exception))
        self.assertFalse((project / ".claude").exists())  # and starts no server that could not work

    def test_the_shell_around_a_command_is_left_out_only_where_it_is_plain(self):
        plain = app_server_client.plain_command
        self.assertEqual([plain("/bin/zsh -lc 'echo \"a b\"'"), plain("bash -c ls"), plain("/bin/zsh -lc ls extra"), plain("rm -c x"), plain("a 'b")], ['echo "a b"', "ls", "/bin/zsh -lc ls extra", "rm -c x", "a 'b"])


if __name__ == "__main__":
    unittest.main()
