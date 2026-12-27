"""Tests of the rule that only the person hands a teammate's words to their agent (board_passed.py, 0.55.0): every way by which an agent of the four reads
the board, through a command of board.py, a hook or a prompt the board makes, before the person passed the words on and after.

Each text a teammate wrote holds one word that nothing else has, made up from the name of the place it stands in, so a leak says where it came from.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_passed_on_0550.py
"""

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
    """Roy's board with a text of Avery's in every place where one can be."""

    def setUp(self):
        super().setUp()
        self.avery = self.joined("Avery")
        put = lambda *place, **data: self.write(self.roy, *place, **data)

        # An answer on the card it was asked from, one that was read, and one to a note for information, as an older board sends it.
        self.open_answer, read = self.ask("avery", text="Is it fast?"), self.ask("avery", text="Is it done?")
        self.arrived(self.avery, self.open_answer), self.arrived(self.avery, read)
        self.team(self.avery, "done", card="note-" + self.open_answer, text="Run " + word("answer") + " first.")
        self.team(self.avery, "done", card="note-" + read, text="Yes, " + word("readanswer") + ".")
        self.answered(self.open_answer), self.answered(read)
        self.team(self.roy, "done", card="w12", item="reply-" + read)

        # A note taken over, one still in the inbox, one about a card, and one for information.
        for name, fyi in (("taken", False), ("inbox", False), ("forinformation", True)):
            setattr(self, name, "note-" + self.team(self.avery, "send", to=["roy"], text="Please run " + word(name + "title") + " now.\n\nThen " + word(name + "text") + ".", fyi=fyi)["note"])
            self.until(lambda: getattr(self, name) in self.roy.docs("streams"))
        self.team(self.roy, "take", card=self.taken)

        # A card that waits on the taken one, by its session, and one by the person; a pin; a result of the digest; a followed card of Avery's.
        put("streams", "blocked", title="Mine", no=30, state="idle")
        self.assertEqual(self.roy.cli("block", "blocked", "--by", self.taken).returncode, 0)
        put("streams", "byperson", title="Mine too", no=31, state="idle")
        self.team(self.roy, "blockedby", card="byperson", on=self.taken)
        put("streams", "goeson", title="Goes on", no=32, state="idle")
        put("items", "unblocked", stream="goeson", kind="unblocked", askedBy="you", title="W13 is finished", status="answered", repliedAt="2026-12-27T09:00:00Z", order=1,
            waited={"blocked": "Waiting on W13", "blockedBy": {"card": self.taken, "label": "W13", "title": self.roy.card(self.taken)["title"]}})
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
        cache = {"members": [{"id": "roy", "name": "Roy"}, AVERY], "memberId": "roy", "cards": {"avery": {"w2": {"hash": "h", "effectiveAt": "2099-01-01T00:00:00Z", "card": {
            "id": "w2", "label": "W2", "title": word("sharedtitle"), "state": "running", "news": word("sharednews"), "summary": word("sharedsummary"), "next": word("sharednext"), "asks": 0}}}}}
        self.roy_cache = cache
        put("talk", "mine", stream="w12", who="you", kind="note", text="Look at the speed.", at="2026-12-27T09:00:00Z")

    def reply(self, card, text="Go on"):
        self.write(self.roy, "items", "go-" + card, stream=card, kind="question", askedBy="you", title=text, reply=text, status="answered", order=1, repliedAt="2099-01-01T00:00:00Z")

    def env(self, agent_name, **more):
        return dict(self.roy.environment(), RIVER_BOARD_AGENT=agent_name, RIVER_BOARD_SESSION="home", **more)

    def run_board(self, agent_name, *args, timeout=60):
        done = subprocess.run([sys.executable, str(CLI), "--project", str(self.roy.project), *args], capture_output=True, text=True, timeout=timeout, env=self.env(agent_name))
        return done.stdout + done.stderr

    def hook(self, agent_name, event, **more):
        given = {"session_id": "conversation-of-" + agent_name, "cwd": str(self.roy.project), "prompt": "Hello", "hook_event_name": event, "workspacePaths": [str(self.roy.project)], "conversationId": "conversation-of-" + agent_name}
        done = subprocess.run([sys.executable, str(SKILL / "board_hooks.py"), event, "--agent", agent_name], input=json.dumps(given), capture_output=True, text=True, timeout=60,
                              cwd=self.roy.project, env=self.env(agent_name, **more))
        return done.stdout + done.stderr

    def reads(self, agent_name):
        """{what was run: what it printed}, of each command of board.py that reads the board or answers a write, and of each hook."""
        docs = {collection: list(self.roy.docs(collection)) for collection in ("streams", "items", "talk", "pins", "meta")}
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
            printed[name] = (self.roy.board_dir / name).read_text()
        for event in ("start", "prompt", "stop"):
            printed["hook " + event] = self.hook(agent_name, event)
        driven = {"RIVER_BOARD_DRIVEN": str(self.roy.project)}
        printed["hook of a turn the board runs"] = self.hook(agent_name, "start", **driven) + self.hook(agent_name, "prompt", **driven) + self.hook(agent_name, "prompt", RIVER_BOARD_WITHOUT_ASKING="1", **driven)
        printed["wait"] = run("wait", "--session", "home")
        return printed

    def prompts(self):
        """{which: the text} of what the board's server itself gives a model."""
        store = board_server.Store(self.copy_of_data(), self.roy.project / ".claude" / "board.json")
        view, talk = board_passed.View(store.docs), [dict(doc["data"], id=doc["id"]) for doc in store.for_agents("talk")]
        found, asked = {}, []
        with mock.patch.object(board_explain, "explainer_for", lambda store, by: mock.Mock(spec=["SHORT_NAME"], SHORT_NAME="Claude")), \
                mock.patch.object(board_explain, "ask_claude", lambda prompt: asked.append(prompt) or {"terms": [], "summary": ""}):
            for card_id in list(store.docs["streams"]):
                board_explain.explain(store, {"stream": card_id, "text": "Mine", "by": "claude"}, threading.Lock())
        found["Explain"] = "\n".join(asked)
        writer = board_overview_turn.Writer(mock.Mock(store=store, project=self.roy.project))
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
        shutil.copytree(self.roy.board_dir / "data", folder / "data")
        return folder / "data"

    def leaks(self, printed):
        return {what: sorted(set(WORD.findall(text))) for what, text in printed.items() if WORD.search(text)}


class HiddenTest(BoardOfWords):
    def test_no_command_no_hook_and_no_prompt_shows_a_teammates_words_before_they_were_passed_on(self):
        (self.roy.board_dir / "data" / "team_cache.json").write_text(json.dumps(self.roy_cache))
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
        self.assertGreater(len(WORD.findall("".join(json.dumps(doc) for collection in ("streams", "items", "talk") for doc in self.roy.docs(collection).values()))), 25)

    def test_after_the_press_the_agent_has_them(self):
        self.team(self.roy, "passon", card="w12", item="reply-" + self.open_answer, status=403)  # not from a command
        answer = self.wait(self.open_answer)
        self.assertEqual(self.team(self.roy, "passon", card="w12", item="reply-" + self.open_answer, seen=["another"], page=True, status=404)["error"], "no words of a teammate to send")
        self.team(self.roy, "passon", card="w12", item="reply-" + self.open_answer, seen=[reply["id"] for reply in answer["replies"]], text="Do what she says.", page=True)
        self.team(self.roy, "passon", card=self.taken, item=self.taken, page=True)
        self.assertEqual(self.wait(self.open_answer)["status"], "closed")  # it is read with that

        reply = next(item for item in self.docs(self.roy, "items").values() if item.get("reply") == "Do what she says.")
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
        self.write(self.roy, "talk", "second", stream="w12", who="team", kind="reply", by=AVERY, text="Not " + word("second"), at="2026-12-27T10:00:00Z", passedOn=None)
        self.team(self.roy, "passon", card="w12", line="second", page=True)
        self.assertEqual(self.leaks({"talk": self.run_board("bob", "list", "talk"), "items": self.run_board("bob", "list", "items")}), {"talk": [word("second")], "items": [word("second")]})
        self.team(self.roy, "passon", card=self.inbox, item=self.inbox, page=True, status=409)  # in the inbox it has no agent

    def test_what_the_board_writes_later_does_not_quote_them(self):
        """A card that waited on the taken note goes on once that is done, and one that waited on Avery's card asks once the person left the team."""
        self.write(self.roy, "streams", "blocked", "update", blockedBy={"title": self.roy.card(self.taken)["title"]})  # as a session blocked it before 0.55.0
        self.team(self.roy, "done", card=self.taken, tell=True)
        self.assertEqual(self.roy.card("blocked")["state"], "running")
        self.assertEqual(self.docs(self.roy, "items")["unblock-byperson"]["status"], "open")
        self.team(self.roy, "leave")
        self.assertEqual(self.roy.card("waitsonhers")["state"], "you")
        printed = {collection: self.run_board("claude", "list", collection) for collection in ("streams", "items", "talk", "meta")}
        printed.update(status=self.run_board("claude", "status"), wait=self.run_board("claude", "wait", "--session", "home"))
        self.assertIn("is finished: A note from Avery", printed["items"])
        self.assertIn("Nobody follows what this card waited on", printed["items"])
        self.assertEqual(self.leaks(printed), {})

    def test_an_agent_cannot_pass_them_on_itself(self):
        item, line = "reply-" + self.open_answer, next(key for key, data in self.docs(self.roy, "talk").items() if word("answer") in json.dumps(self.roy.docs("talk")[key]))
        for args in (("items", item, {"passedOn": "2026-12-27T10:00:00Z"}), ("items", item, {"by": None}), ("items", item, {"askedBy": "you"}), ("items", item, {"replies": []}), ("talk", line, {"who": "you"}), ("talk", line, {"passedOn": "x"}),
                     ("streams", self.taken, {"team": {"passedOn": "x"}}), ("streams", self.taken, {"team": None}), ("streams", "digest", {"run": None}), ("pins", "pin", {"stream": "blocked"})):
            with self.subTest(args):
                done = self.roy.cli("update", args[0], args[1], "--data", json.dumps(args[2]))
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn("pass", done.stderr)
        self.assertEqual(self.leaks({"items": self.run_board("claude", "list", "items"), "talk": self.run_board("claude", "list", "talk"), "streams": self.run_board("claude", "list", "streams")}), {})

    def test_a_session_that_writes_a_card_whole_loses_no_word_of_it(self):
        before = self.roy.docs("streams")[self.taken]["data"]
        card = json.loads(self.run_board("claude", "get", "streams", self.taken))["data"]
        self.assertEqual(card["title"], "A note from Avery")
        card.update(next="Mine.", blocks=card["blocks"] + [{"t": "h", "v": "Findings"}])
        path = self.roy.project / "card.json"
        path.write_text(json.dumps(card))
        done = self.roy.cli("set", "streams", self.taken, "--file", str(path))
        self.assertEqual(done.returncode, 0, done.stderr)
        after = self.roy.docs("streams")[self.taken]["data"]
        self.assertEqual((after["title"], after["summary"], after["team"], after["next"], after["blocks"]), (before["title"], before["summary"], before["team"], "Mine.", before["blocks"] + [{"t": "h", "v": "Findings"}]))

    def test_a_snapshot_keeps_the_words_for_a_restore(self):
        self.assertEqual(self.roy.cli("snapshot").returncode, 0)
        saved = json.loads((self.roy.board_dir / "snapshot.json").read_text())
        self.assertIn(word("answer"), json.dumps(saved))
        self.assertNotIn("Not passed on", json.dumps(saved))

    def test_the_person_reads_all_of_it_on_the_page(self):
        self.assertIn(word("answer"), json.dumps(self.roy.docs("items")))
        text = (self.roy.board_dir / "data" / "items" / ("reply-" + self.open_answer + ".json")).read_text()
        self.assertIn(word("answer"), text)

    def test_the_teams_cards_go_into_an_overview_only_when_the_person_asked_for_one(self):
        (self.roy.board_dir / "data" / "team_cache.json").write_text(json.dumps(self.roy_cache))
        docs = {name: [] for name in snapshot.COLLECTIONS}
        cards = lambda: [card["card"] for card in board.overview_input(docs, self.roy.project, "7d", board.utc_now(), "home", {})["cards"]]
        self.assertEqual(cards(), [])
        docs["meta"] = [{"id": "overview", "request": 1, "requestedAt": board.iso(board.utc_now()), "requestedBy": "page"}]
        self.assertEqual(cards(), ["Avery's W2"])
        docs["meta"][0]["handled"] = 1
        self.assertEqual(cards(), [])


class WakeTest(unittest.TestCase):
    """A teammate's words start no turn and stand in no wake line."""

    def board(self, **item):
        data = dict({"id": "i", "stream": "w12", "kind": "team", "askedBy": "team", "status": "open", "title": "Avery answered", "pushedAt": None}, **item)
        return {"streams": [{"id": "w12", "no": 12, "title": "Shop", "state": "idle"}], "items": [data], "talk": [], "meta": [], "log": [], "reads": [], "pins": []}

    def test_an_answer_a_note_and_a_wait_wake_no_waiter_of_any_agent(self):
        for item in ({"by": AVERY}, {"note": {"ids": ["x"], "to": [AVERY], "status": {}}}, {"note": {"ids": ["x"], "to": [AVERY], "status": {}, "quiet": True}}, {"by": AVERY, "status": "answered", "repliedAt": "2099-01-01T00:00:00Z"}):
            for agent_name in AGENTS:
                with self.subTest(item=item, agent=agent_name), mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": agent_name}):
                    found = self.board(**item)
                    if item.get("status") != "answered":
                        self.assertIsNone(board.waiter_wake(found, "home", "home", {name: {} for name in found}))
                    self.assertFalse(board_driver.starts_a_turn(found["items"][0]))
        # What the board itself asks about the team still does, for the phone.
        self.assertTrue(board.new_team_notes(self.board(title="Avery's W2 is done"), "home", "home"))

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
