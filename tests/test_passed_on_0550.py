"""Tests of the rule that only the person hands a teammate's words to their agent (board_passed.py, 0.55.0): every way by which an agent of the four reads
the board, through a command of board.py, a hook or a prompt the board makes, before the person passed the words on and after.

Each text a teammate wrote holds one word that nothing else has, made up from the name of the place it stands in, so a leak says where it came from.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_passed_on_0550.py
"""

import contextlib
import http.client
import io
import json
import os
import re
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_notes_clear_0550 import NotesCase, wait_until
from test_team import CLI, SKILL
import board
import board_alone
import board_digest
import board_driver
import board_explain
import board_handover
import board_notes
import board_overview_turn
import board_passed
import board_server
import mirror
import snapshot

AGENTS = ("claude", "codex", "bob", "antigravity")
WORD = re.compile(r"zq[a-z]+zq")
AVERY = {"id": "avery", "name": "Avery"}
PASSED = "Passed on what Avery wrote."


def word(place):
    return "zq" + place + "zq"


class BoardOfWords(NotesCase):
    """Alice's board with a text of Avery's in every place where one can be."""

    def setUp(self):
        super().setUp()
        self.avery = self.joined("Avery")
        put = lambda *place, **data: self.write(self.alice, *place, **data)

        # An answer on the card it was asked from, one that was read, and one to a note for information, as an older board sends it.
        self.open_answer, read = self.ask("avery", text="Is it fast?"), self.ask("avery", text="Is it done?")
        self.arrived(self.avery, self.open_answer), self.arrived(self.avery, read)
        self.team(self.avery, "done", card="note-" + self.open_answer, text="Run " + word("answer") + " first.")
        self.team(self.avery, "done", card="note-" + read, text="Yes, " + word("readanswer") + ".")
        self.answered(self.open_answer), self.answered(read)
        self.team(self.alice, "done", card="w12", item="reply-" + read)
        self.read_answer = read

        # A note taken over, one still in the inbox, one about a card, and one for information.
        for name, fyi in (("taken", False), ("inbox", False), ("forinformation", True)):
            setattr(self, name, "note-" + self.team(self.avery, "send", to=["alice"], text="Please run " + word(name + "title") + " now.\n\nThen " + word(name + "text") + ".", fyi=fyi)["note"])
            self.until(lambda: getattr(self, name) in self.alice.docs("streams"))
        self.team(self.alice, "take", card=self.taken)

        # A card that waits on the taken one, by its session, and one by the person; a pin; a result of the digest; a followed card of Avery's.
        put("streams", "blocked", title="Mine", no=30, state="idle")
        self.assertEqual(self.alice.cli("block", "blocked", "--by", self.taken).returncode, 0)
        put("streams", "byperson", title="Mine too", no=31, state="idle")
        self.team(self.alice, "blockedby", card="byperson", on=self.taken)
        put("streams", "goeson", title="Goes on", no=32, state="idle")
        put("items", "unblocked", stream="goeson", kind="unblocked", askedBy="you", title="W13 is finished", status="answered", repliedAt="2026-12-27T09:00:00Z", order=1,
            waited={"blocked": "Waiting on W13", "blockedBy": {"card": self.taken, "label": "W13", "title": self.alice.card(self.taken)["title"]}})
        put("meta", "overview", saved={"7d": {"text": "Avery works on " + word("overview"), "at": "2026-12-27T09:00:00Z"}})
        put("pins", "pin", stream="w12", text="Run " + word("answer"), **{"from": "selection"})
        put("streams", "digest", title="Digest", no=33, state="you", run={"at": "2026-12-27T09:00:00Z", "missed": 0, "team": True}, copyBlocks=[{"t": "p", "v": "Own part."}],
            blocks=[{"t": "list", "v": ["Avery works on " + word("digestoverview")], "overview": True}, {"t": "p", "v": "Own part."}, {"t": "h", "v": "Team (1)"}, {"t": "list", "v": ["Avery: W2 " + word("digest") + " is now done"]}])
        put("streams", "olddigest", title="Digest", no=34, state="you", run={"at": "2026-12-26T09:00:00Z"}, blocks=[{"t": "h", "v": "Team (1)"}, {"t": "p", "v": word("olddigest")}])
        put("streams", "track-card-avery-w2", title="Avery's W2: " + word("tracktitle"), no=35, state="you", news="Avery's W2: changed", team={"track": {"member": "avery", "card": "w2", "filter": {"kind": "any"}, "label": "W2", "title": word("tracktitle")}, "passedOn": None})
        put("items", "track-card-avery-w2", stream="track-card-avery-w2", kind="team", askedBy="team", by=AVERY, title="Avery's W2: changed", status="open", order=1, blocks=[{"t": "p", "v": word("tracknews")}], passedOn=None)
        put("talk", "tracked", stream="track-card-avery-w2", who="team", kind="note", by=AVERY, text=word("trackline"), at="2026-12-27T09:00:00Z", passedOn=None)
        put("streams", "waitsonhers", title="Waits", no=36, state="blocked", blocked="Waiting on Avery's W2", blockedBy={"member": "avery", "card": "w2", "label": "W2", "title": word("blockedby")})

        # From a board before 0.55.0: a taken note, a tracking card with an answer, and lines without a mark.
        put("streams", "oldnote", title="From Avery: " + word("oldtitle"), no=37, state="idle", summary="Avery's note: " + word("oldsummary"), team={"noteId": "x", "role": "recipient", "from": AVERY, "about": {"title": word("oldabout")}, "area": word("oldarea")},
            blocks=[{"t": "p", "v": "My own."}, {"t": "h", "v": "Note from Avery, 12-20 10:00 UTC"}, {"t": "p", "v": word("oldtext")}, {"t": "h", "v": "Findings"}, {"t": "p", "v": "Mine."}])
        put("items", "oldnote", stream="oldnote", kind="team", askedBy="team", by=AVERY, title=word("olditem"), status="closed", order=1, blocks=[{"t": "p", "v": word("olditemtext")}])
        put("streams", "track-old", title="To Avery: my note", no=38, state="done", archived=True, summary="Avery marked it done: " + word("oldending"), team={"noteId": "old", "role": "sender", "to": [AVERY], "status": {"avery": {"name": "Avery", "done": True, "answer": word("oldanswer")}}})
        put("items", "track-old", stream="track-old", kind="team", askedBy="team", by=AVERY, title="Avery is done", status="closed", order=1, replies=[{"id": "l", "by": AVERY, "text": word("oldreply"), "title": "Avery is done"}], blocks=[{"t": "p", "v": word("oldreply")}])
        put("talk", "oldline", stream="w12", who="team", kind="reply", by=AVERY, text=word("oldline"), at="2026-12-20T09:00:00Z")

        # Avery's shared cards, in the board's copy of the team.
        cache = {"members": [{"id": "alice", "name": "Alice"}, AVERY], "memberId": "alice", "cards": {"avery": {"w2": {"hash": "h", "effectiveAt": "2099-01-01T00:00:00Z", "card": {
            "id": "w2", "label": "W2", "title": word("sharedtitle"), "state": "running", "news": word("sharednews"), "summary": word("sharedsummary"), "next": word("sharednext"), "asks": 0}}}}}
        self.alice_cache = cache
        put("talk", "mine", stream="w12", who="you", kind="note", text="Look at the speed.", at="2026-12-27T09:00:00Z")

    def reply(self, card, text="Go on"):
        self.write(self.alice, "items", "go-" + card, stream=card, kind="question", askedBy="you", title=text, reply=text, status="answered", order=1, repliedAt="2099-01-01T00:00:00Z")

    def env(self, agent_name, **more):
        return dict(self.alice.environment(), RIVER_BOARD_AGENT=agent_name, RIVER_BOARD_SESSION="home", **more)

    def run_board(self, agent_name, *args, timeout=60):
        done = subprocess.run([sys.executable, str(CLI), "--project", str(self.alice.project), *args], capture_output=True, text=True, timeout=timeout, env=self.env(agent_name))
        return done.stdout + done.stderr

    def hook(self, agent_name, event, **more):
        given = {"session_id": "conversation-of-" + agent_name, "cwd": str(self.alice.project), "prompt": "Hello", "hook_event_name": event, "workspacePaths": [str(self.alice.project)], "conversationId": "conversation-of-" + agent_name}
        done = subprocess.run([sys.executable, str(SKILL / "board_hooks.py"), event, "--agent", agent_name], input=json.dumps(given), capture_output=True, text=True, timeout=60,
                              cwd=self.alice.project, env=self.env(agent_name, **more))
        return done.stdout + done.stderr

    def reads(self, agent_name):
        """{what was run: what it printed}, of each command of board.py that reads the board or answers a write, and of each hook."""
        docs = {collection: list(self.alice.docs(collection)) for collection in ("streams", "items", "talk", "pins", "meta")}
        run, printed = lambda *args: self.run_board(agent_name, *args), {}
        for collection, ids in docs.items():
            printed["list " + collection] = run("list", collection)
            for doc_id in ids if agent_name == "claude" else ids[:2]:
                printed["get " + collection + " " + doc_id] = run("get", collection, doc_id)
        printed["query"] = run("query", "talk", "who=team")
        for command in (["status"], ["check"], ["digest"], ["digest", "--format", "json", "--since", "2026-01-01T00:00:00Z"], ["overview-input", "--since", "7d"], ["mirror", "--slug", "page"], ["snapshot"],
                        ["push-text", "--session", "home"] + docs["items"], ["push-text", "--session", "home", "--card"] + docs["streams"], ["next-due", self.taken], ["boards"], ["sessions"], ["doctor"],
                        ["update", "streams", self.taken, "--data", '{"next": "Mine."}'], ["update", "streams", "w12", "--data", '{"next": "Mine."}'], ["block", "goeson", "--by", self.taken], ["unblock", "goeson"],
                        ["new-card", "under-" + agent_name, "Under it", "--parent", self.taken], ["move-out", "under-" + agent_name], ["move-under", "under-" + agent_name, self.taken]):
            printed[" ".join(command[:3])] = run(*command)
        for name in ("open.md", "archived.md"):
            printed[name] = (self.alice.board_dir / name).read_text()
        for event in ("start", "prompt", "stop"):
            printed["hook " + event] = self.hook(agent_name, event)
        driven = {"RIVER_BOARD_DRIVEN": str(self.alice.project)}
        printed["hook of a turn the board runs"] = self.hook(agent_name, "start", **driven) + self.hook(agent_name, "prompt", **driven) + self.hook(agent_name, "prompt", RIVER_BOARD_WITHOUT_ASKING="1", **driven)
        printed["wait"] = run("wait", "--session", "home")
        return printed

    def prompts(self):
        """{which: the text} of what the board's server itself gives a model."""
        store = board_server.Store(self.copy_of_data(), self.alice.project / ".claude" / "board.json")
        view, talk = board_passed.View(store.docs), [dict(doc["data"], id=doc["id"]) for doc in store.for_agents("talk")]
        found, asked = {}, []
        with mock.patch.object(board_explain, "explainer_for", lambda store, by: mock.Mock(spec=["SHORT_NAME"], SHORT_NAME="Claude")), \
                mock.patch.object(board_explain, "ask_claude", lambda prompt: asked.append(prompt) or {"terms": [], "summary": ""}):
            for card_id in list(store.docs["streams"]):
                board_explain.explain(store, {"stream": card_id, "text": "Mine", "by": "claude"}, threading.Lock())
        found["Explain"] = "\n".join(asked)
        writer = board_overview_turn.Writer(mock.Mock(store=store, project=self.alice.project))
        with mock.patch.object(board, "team_cache_file", lambda project: None), mock.patch.object(board_overview_turn.board_closed, "ask", lambda *args: asked.append(args[4]) or ('{"lines": ["W12 moved."]}', None)):
            store.write([{"op": "set", "collection": "meta", "doc_id": "overview", "data": {"request": 1, "requestedAt": board.iso(board.utc_now()), "requestWindow": "7d", "requestedBy": "page"}}])
            writer.write(mock.Mock(SHORT_NAME="Bob"), 1)
        found["overview turn"] = asked[-1]
        cards = [dict(view.see("streams", card_id, doc["data"]), id=card_id) for card_id, doc in store.docs["streams"].items()]
        found["moved cards"] = board_handover.words("home", cards, "", talk)
        return found

    def copy_of_data(self):
        import shutil
        import tempfile
        folder = Path(tempfile.mkdtemp(prefix="passed-on-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        shutil.copytree(self.alice.board_dir / "data", folder / "data")
        return folder / "data"

    def leaks(self, printed):
        return {what: sorted(set(WORD.findall(text))) for what, text in printed.items() if WORD.search(text)}


class HiddenTest(BoardOfWords):
    def test_no_command_no_hook_and_no_prompt_shows_a_teammates_words_before_they_were_passed_on(self):
        (self.alice.board_dir / "data" / "team_cache.json").write_text(json.dumps(self.alice_cache))
        for card in ("w12", "goeson", self.taken):
            self.reply(card)
        for agent_name in AGENTS:
            with self.subTest(agent=agent_name):
                printed = self.reads(agent_name)
                self.assertEqual(self.leaks(printed), {})
                # The commands did run, and say what is there.
                self.assertIn("Avery answered. Not passed on to you.", printed["list items"])
                self.assertIn("Avery answered (the person has not passed it on to you)", printed["status"])
                self.assertIn("Avery wrote here. Not passed on to you.", printed["query"])
                self.assertIn("A note from Avery", printed["wait"])
                self.assertIn("Go on", printed["wait"] + printed["hook of a turn the board runs"])
        self.assertEqual(self.leaks(self.prompts()), {})
        self.assertGreater(len(WORD.findall("".join(json.dumps(doc) for collection in ("streams", "items", "talk") for doc in self.alice.docs(collection).values()))), 25)

    def test_after_the_press_the_agent_has_them(self):
        self.team(self.alice, "passon", card="w12", item="reply-" + self.open_answer, status=403)  # not from a command
        answer = self.wait(self.open_answer)
        self.assertEqual(self.team(self.alice, "passon", card="w12", item="reply-" + self.open_answer, seen=["another"], page=True, status=404)["error"], "no words of a teammate to send")
        self.team(self.alice, "passon", card="w12", item="reply-" + self.open_answer, seen=[reply["id"] for reply in answer["replies"]], text="Do what she says.", page=True)
        self.team(self.alice, "passon", card=self.taken, item=self.taken, page=True)
        self.assertEqual(self.wait(self.open_answer)["status"], "closed")  # it is read with that

        reply = next(item for item in self.docs(self.alice, "items").values() if item.get("reply") == "Do what she says.")
        self.assertEqual((reply["askedBy"], reply["status"], reply["stream"], [one["by"] for one in reply["passed"]]), ("you", "answered", "w12", ["Avery"]))
        self.assertTrue(board_driver.starts_a_turn(reply))
        expected = {"answer", "takentitle", "takentext"}
        for agent_name in AGENTS:
            with self.subTest(agent=agent_name):
                waited = self.run_board(agent_name, "wait", "--session", "home")
                self.assertIn("Do what she says.", waited)
                self.assertEqual(set(WORD.findall(waited)), {word(place) for place in expected})
                self.assertEqual(set(WORD.findall(self.run_board(agent_name, "list", "talk"))), {word(place) for place in expected})
                handed = self.hook(agent_name, "prompt")
                self.assertEqual(set(WORD.findall(handed)), {word(place) for place in expected} if agent_name != "claude" else set())
        card = json.loads(self.run_board("claude", "get", "streams", self.taken))["data"]
        self.assertIn(word("takentext"), json.dumps(card["blocks"]))
        self.assertIn(word("takentitle"), card["title"])
        prompts = self.prompts()
        for which in ("Explain", "moved cards"):
            self.assertEqual(set(WORD.findall(prompts[which])), {word(place) for place in expected})

    def test_a_line_of_the_chat_is_passed_on_alone(self):
        self.write(self.alice, "talk", "second", stream="w12", who="team", kind="reply", by=AVERY, text="Not " + word("second"), at="2026-12-27T10:00:00Z", passedOn=None)
        self.team(self.alice, "passon", card="w12", line="second", page=True)
        self.assertEqual(self.leaks({"talk": self.run_board("bob", "list", "talk"), "items": self.run_board("bob", "list", "items")}), {"talk": [word("second")], "items": [word("second")]})
        self.team(self.alice, "passon", card=self.inbox, item=self.inbox, page=True, status=409)  # in the inbox it has no agent

    def test_what_the_board_writes_later_does_not_quote_them(self):
        """A card that waited on the taken note goes on once that is done, and one that waited on Avery's card asks once the person left the team."""
        self.write(self.alice, "streams", "blocked", "update", blockedBy={"title": self.alice.card(self.taken)["title"]})  # as a session blocked it before 0.55.0
        self.team(self.alice, "done", card=self.taken, tell=True)
        self.assertEqual(self.alice.card("blocked")["state"], "running")
        self.assertEqual(self.docs(self.alice, "items")["unblock-byperson"]["status"], "open")
        self.team(self.alice, "leave")
        self.assertEqual(self.alice.card("waitsonhers")["state"], "you")
        printed = {collection: self.run_board("claude", "list", collection) for collection in ("streams", "items", "talk", "meta")}
        printed.update(status=self.run_board("claude", "status"), wait=self.run_board("claude", "wait", "--session", "home"))
        self.assertIn("is finished: A note from Avery", printed["items"])
        self.assertIn("Nobody follows what this card waited on", printed["items"])
        self.assertEqual(self.leaks(printed), {})

    def test_an_agent_cannot_pass_them_on_itself(self):
        item, line = "reply-" + self.read_answer, next(key for key, data in self.docs(self.alice, "talk").items() if word("answer") in json.dumps(self.alice.docs("talk")[key]))
        for args in (("items", item, {"passedOn": "2026-12-27T10:00:00Z"}), ("items", item, {"by": None}), ("items", item, {"askedBy": "you"}), ("items", item, {"replies": []}), ("items", "reply-" + self.open_answer, {"by": None}), ("talk", line, {"who": "you"}), ("talk", line, {"passedOn": "x"}),
                     ("streams", self.taken, {"team": {"passedOn": "x"}}), ("streams", self.taken, {"team": None}), ("streams", "digest", {"run": None}), ("pins", "pin", {"stream": "blocked"})):
            with self.subTest(args):
                done = self.alice.cli("update", args[0], args[1], "--data", json.dumps(args[2]))
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertRegex(done.stderr, "passed on to you|passes a teammate's words on|is between the person and their team")
        self.assertEqual(self.leaks({"items": self.run_board("claude", "list", "items"), "talk": self.run_board("claude", "list", "talk"), "streams": self.run_board("claude", "list", "streams")}), {})

    def test_a_session_that_writes_a_card_whole_loses_no_word_of_it(self):
        before = self.alice.docs("streams")[self.taken]["data"]
        card = json.loads(self.run_board("claude", "get", "streams", self.taken))["data"]
        self.assertEqual(card["title"], "A note from Avery")
        card.update(next="Mine.", blocks=card["blocks"] + [{"t": "h", "v": "Findings"}])
        path = self.alice.project / "card.json"
        path.write_text(json.dumps(card))
        done = self.alice.cli("set", "streams", self.taken, "--file", str(path))
        self.assertEqual(done.returncode, 0, done.stderr)
        after = self.alice.docs("streams")[self.taken]["data"]
        self.assertEqual((after["title"], after["summary"], after["team"], after["next"], after["blocks"]), (before["title"], before["summary"], before["team"], "Mine.", before["blocks"] + [{"t": "h", "v": "Findings"}]))

    def test_a_snapshot_keeps_the_words_for_a_restore(self):
        self.assertEqual(self.alice.cli("snapshot").returncode, 0)
        saved = json.loads((self.alice.board_dir / "snapshot.json").read_text())
        self.assertIn(word("answer"), json.dumps(saved))
        self.assertNotIn("Not passed on", json.dumps(saved))

    def test_the_person_reads_all_of_it_on_the_page(self):
        self.assertIn(word("answer"), json.dumps(self.alice.docs("items")))
        text = (self.alice.board_dir / "data" / "items" / ("reply-" + self.open_answer + ".json")).read_text()
        self.assertIn(word("answer"), text)

    def test_the_teams_cards_go_into_an_overview_only_when_the_person_asked_for_one(self):
        (self.alice.board_dir / "data" / "team_cache.json").write_text(json.dumps(self.alice_cache))
        docs = {name: [] for name in snapshot.COLLECTIONS}
        cards = lambda: [card["card"] for card in board.overview_input(docs, self.alice.project, "7d", board.utc_now(), "home", {})["cards"]]
        self.assertEqual(cards(), [])
        docs["meta"] = [{"id": "overview", "request": 1, "requestedAt": board.iso(board.utc_now()), "requestedBy": "page"}]
        self.assertEqual(cards(), ["Avery's W2"])
        docs["meta"][0]["handled"] = 1
        self.assertEqual(cards(), [])


class WhoseWordsTest(NotesCase):
    """A title is the teammate's until somebody here changes it, whichever version of the board wrote it down, and wherever a copy of it stands."""

    def setUp(self):
        super().setUp()
        self.avery = self.joined("Avery")

    def note(self, text="Please run zqtitlezq now.\n\nThen zqtextzq, and after that zqthirdzq."):
        card = "note-" + self.team(self.avery, "send", to=["alice"], text=text)["note"]
        self.until(lambda: card in self.alice.docs("streams"))
        return card

    def seen(self):
        for name in ("snapshot",):
            self.assertEqual(self.alice.cli(name).returncode, 0)
        printed = {" ".join(args): self.alice.cli(*args).stdout for args in (["list", "streams"], ["list", "items"], ["list", "talk"], ["list", "pins"], ["status"], ["check"], ["digest"])}
        printed["open.md"] = (self.alice.board_dir / "open.md").read_text() + (self.alice.board_dir / "archived.md").read_text()
        return {what: WORD.findall(text) for what, text in printed.items() if WORD.search(text)}

    def as_older(self, card):
        """The card and its note as a board before 0.55.0 left them, which noted nothing."""
        data, item = self.alice.card(card), self.docs(self.alice, "items")[card]
        self.write(self.alice, "streams", card, **dict(data, team={key: value for key, value in data["team"].items() if key not in ("theirs", "passedOn")}))
        self.write(self.alice, "items", card, **{key: value for key, value in item.items() if key != "passedOn"})

    def test_a_note_from_before_the_update_that_is_made_a_card_after_it(self):
        card = self.note()
        self.as_older(card)
        self.assertEqual(self.seen(), {})
        self.team(self.alice, "take", card=card)
        self.assertEqual(self.seen(), {})
        self.assertIn("A note from Avery", self.alice.cli("list", "streams").stdout)
        # And one that came here and was made a card by an older board in between: only the title was noted.
        other = self.note()
        self.team(self.alice, "take", card=other)
        data = self.alice.card(other)
        self.write(self.alice, "streams", other, **dict(data, blocks=[{key: value for key, value in block.items() if key != "theirs"} for block in data["blocks"]], team=dict(data["team"], theirs={"title": data["title"]})))
        self.assertEqual(self.seen(), {})

    def test_a_copy_of_the_title_stays_hidden_after_a_rename_and_when_the_card_is_gone(self):
        card = self.note()
        self.team(self.alice, "take", card=card)
        for name, no in (("mine", 31), ("other", 32)):
            self.write(self.alice, "streams", name, no=no, title="Mine", state="idle")
            self.team(self.alice, "blockedby", card=name, on=card)
        self.assertEqual(self.seen(), {})
        self.assertEqual(self.alice.cli("update", "streams", card, "--data", '{"title": "Rerun the suite"}').returncode, 0)
        self.assertEqual(self.seen(), {})
        self.assertIn('"title": "Rerun the suite"}', self.alice.cli("get", "streams", "mine").stdout)  # what blocks it, by the name of now
        self.write(self.alice, "streams", card, "delete")
        self.assertEqual(self.seen(), {})

    def test_every_line_of_the_digest(self):
        """The line of the cards longest on ice, in a digest with no other line about the team."""
        card = self.note()
        self.team(self.alice, "take", card=card)
        self.assertEqual(self.alice.call("POST", "/api/ice", {"card": card, "action": "put"})[0], 200)
        self.write(self.alice, "streams", "digest", no=50, title="Morning digest", state="parked", waitingOn="its run", due="2099-01-01T07:00:00Z", atDue="check", repeat={"every": "daily", "at": "07:00", "tz": "UTC", "by": "server", "lastRunAt": "2026-11-30T07:00:00Z"})
        self.write(self.alice, "meta", "board", "update", digestCard="digest")
        self.write(self.alice, "streams", "digest", "update", due="2026-12-20T07:00:00Z", repeat={"lastRunAt": "2026-11-30T07:00:00Z"})
        self.restarted(self.alice)  # the minute loop runs what is due at its start
        made = lambda: next((data for data in self.docs(self.alice, "streams").values() if data.get("parent") == "digest"), None)
        self.until(made)
        self.assertIn("In your backlog longest: W13 From Avery: Please run zqtitlezq now.", json.dumps(made()["blocks"]))
        self.assertIs(made()["run"]["team"], True)
        self.assertEqual(self.seen(), {})

    def test_a_pin_of_any_part_of_their_words(self):
        note = self.ask("avery")
        self.arrived(self.avery, note)
        self.team(self.avery, "done", card="note-" + note, text="Run `zqcodezq --all` first, **then** tell me about it.\n\nAnd zqsecondzq is the next one to run.")
        self.answered(note)
        card = self.note()
        self.team(self.alice, "take", card=card)
        for n, (stream, text) in enumerate((("w12", "then tell me about it. And zqsecondzq is the next"), ("w12", "Run zqcodezq --all first"), ("w12", "zqsecondzq"), (card, "From Avery: Please run zqtitlezq n…"),
                                            (card, "Avery's note: Please run zqtitlezq now."), (card, "My own finding, and Then zqtextzq, and after that"))):
            self.write(self.alice, "pins", "p" + str(n), stream=stream, text=text, **{"from": "selection"})
        self.write(self.alice, "pins", "own", stream="w12", text="The size table is ready.", **{"from": "selection"})
        self.assertEqual(self.seen(), {})
        self.assertIn("The size table is ready.", self.alice.cli("list", "pins").stdout)
        self.team(self.alice, "passon", card="w12", item="reply-" + note, page=True)
        self.assertEqual(set(self.seen()["list pins"]), {"zqcodezq", "zqsecondzq"})

    def test_the_same_words_go_on_once(self):
        note = self.ask("avery")
        self.arrived(self.avery, note)
        self.team(self.avery, "done", card="note-" + note, text="zqanswerzq")
        line = self.answered(note)["replies"][0]["id"]
        press = dict(card="w12", line=line, page=True, clientId="c" * 24)
        self.assertEqual(self.team(self.alice, "passon", **press)["passed"], 1)
        self.assertTrue(self.team(self.alice, "passon", **press)["again"])
        self.assertTrue(self.team(self.alice, "passon", card="w12", item="reply-" + note, page=True)["there"])
        self.assertEqual(len([item for item in self.docs(self.alice, "items").values() if item.get("passed")]), 1)
        self.assertEqual(self.wait(note)["status"], "open")  # read it is only with That is all

    def test_a_waiter_that_listens_gets_every_change_without_the_words(self):
        note = self.ask("avery")
        self.arrived(self.avery, note)
        connection = http.client.HTTPConnection("127.0.0.1", self.alice.info["port"], timeout=20)
        connection.request("GET", "/events?role=waiter&session=home&token=" + self.alice.info["token"])
        heard, response = [], connection.getresponse()
        reader = threading.Thread(target=lambda: [heard.append(line.decode()) for line in iter(response.readline, b"")], daemon=True)
        reader.start()
        self.until(lambda: any('"collection": "pins"' in line for line in heard))
        first = len(heard)
        self.team(self.avery, "done", card="note-" + note, text="zqanswerzq")
        self.answered(note)
        self.team(self.alice, "take", card=self.note())
        self.until(lambda: any("Made it a card" in line for line in heard[first:]))
        self.assertTrue(any("Avery answered. Not passed on to you." in line for line in heard[first:]))
        self.assertEqual(WORD.findall("".join(heard)), [])
        self.alice.stop()
        reader.join(10)
        connection.close()


class WakeTest(unittest.TestCase):
    """A teammate's words start no turn and stand in no wake line. For the phone alone the home session hears who wrote."""

    def board(self, **item):
        data = dict({"id": "i", "stream": "w12", "kind": "team", "askedBy": "team", "status": "open", "title": "Avery answered", "pushedAt": None}, **item)
        return {"streams": [{"id": "w12", "no": 12, "title": "Shop", "state": "idle"}], "items": [data], "talk": [], "meta": [], "log": [], "reads": [], "pins": []}

    def test_the_push_names_who_wrote_and_the_card_alone(self):
        words = {"title": "zqtitlezq", "blocks": [{"t": "p", "v": "zqtextzq"}]}
        reply = lambda name: {"id": name, "by": {"id": name, "name": name}, "text": "zqreplyzq", "title": "zqtitlezq"}
        for more, said in (({"id": "note-x", "by": AVERY}, "Avery wrote to you (W12)"), ({"id": "reply-x", "by": AVERY, "replies": [reply("Avery"), reply("Blake"), reply("Avery")]}, "Avery and Blake answered (W12)"),
                           ({"id": "track-card-avery-w2", "by": AVERY}, "Avery's card changed (W12)")):
            with self.subTest(said):
                found = self.board(**dict(words, **more))
                found["streams"][0]["title"] = "zqcardzq"
                woken = board.waiter_wake(found, "home", "home", {name: {} for name in found})
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    board.print_wake({}, [], [], None, None, {}, Path("."), woken[6])
                first, line = output.getvalue().splitlines()
                self.assertEqual((first, json.loads(line)["says"]), ("1 team note waits for its phone push. echoReplies: off.", said))
                self.assertTrue(json.loads(line)["todo"].endswith("board.py push-text " + more["id"]))
                self.assertEqual(WORD.findall(output.getvalue()), [])
                self.assertEqual(board.team_push_text(found, [more["id"]]), said)
                found["meta"] = [{"id": "settings", "pushNumbersOnly": True}]
                self.assertEqual(board.team_push_text(found, [more["id"]]), "W12 needs you")
                # No other session, no hook, and none that was pushed already.
                self.assertIsNone(board.waiter_wake(found, "other", "home", {name: {} for name in found}))
                self.assertIsNone(board.wake_reasons(found, "home", "home", {}))
                found["items"][0]["pushedAt"] = "2026-12-27T10:00:00Z"
                self.assertIsNone(board.waiter_wake(found, "home", "home", {name: {} for name in found}))

    def test_an_answer_a_note_and_a_wait_start_no_turn(self):
        for item in ({"by": AVERY}, {"note": {"ids": ["x"], "to": [AVERY], "status": {}}}, {"note": {"ids": ["x"], "to": [AVERY], "status": {}, "quiet": True}}, {"by": AVERY, "status": "answered", "repliedAt": "2099-01-01T00:00:00Z"}):
            for agent_name in AGENTS:
                with self.subTest(item=item, agent=agent_name), mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": agent_name}):
                    found = self.board(**item)
                    self.assertEqual(board.waiting_replies(found, "home", "home") if item.get("status") != "answered" else [], [])
                    self.assertFalse(board_driver.starts_a_turn(found["items"][0]))

    def test_an_agent_that_works_without_asking_asks_once_a_text_was_passed_on(self):
        cards = [{"id": "w12"}, {"id": "under", "parent": "w12"}, {"id": "waits", "blockedBy": {"member": "avery", "card": "x"}}, {"id": "digest", "run": {"team": True}, "blocks": [{"t": "h", "v": "Team (1)"}]},
                 {"id": "note", "team": {"role": "recipient", "from": AVERY, "passedOn": None}}]
        item = {"stream": "w12", "askedBy": "team", "by": AVERY, "passedOn": None, "replies": [{"id": "l", "by": AVERY, "passedOn": None}]}
        line = {"stream": "w12", "who": "team", "by": AVERY, "passedOn": None}
        wait = {"stream": "w12", "askedBy": "team", "status": "waiting", "note": {"ids": ["x"], "to": [AVERY], "status": {}}}
        self.assertEqual(board_alone.teammates_texts(cards, [item, wait], [line]), {})
        since = {"w12": "this card has a text from Avery", "under": "the card above it has a text from Avery"}
        self.assertEqual(board_alone.teammates_texts(cards, [item, wait], [dict(line, passedOn="2026-12-27T09:00:00Z")]), since)
        self.assertEqual(board_alone.teammates_texts(cards, [dict(item, replies=[dict(item["replies"][0], passedOn="x")])], [line]), since)
        self.assertEqual(set(board_alone.teammates_texts([dict(cards[4], team=dict(cards[4]["team"], passedOn="x"))], [], [])), {"note"})


if __name__ == "__main__":
    unittest.main()
