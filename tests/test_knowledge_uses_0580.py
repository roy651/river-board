"""Tests of what became of the kept entries (0.58.0): opened, helped and wrong, the person's word kept apart, the question after "wrong", the search that
runs unseen, and `knowledge compare`. Through the board's server and the commands a session runs.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_knowledge_uses_0580.py
"""

import json
import os
import re
import shutil
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_board
import test_knowledge_0570
from test_board import wait_until
from test_knowledge_list_0580 import finding

import agent
import board_knowledge
import board_uses
import snapshot


class UsesCase(test_board.BoardTest):
    act, ok, card = (vars(test_knowledge_0570.ServerTest)[name] for name in ("act", "ok", "card"))

    def setUp(self):
        super().setUp()
        self.start_server()
        self.card("w1", no=1, title="Web shop", state="running")

    def keep(self, **more):
        return self.ok("save", fields=finding(**more))["entry"]

    def drawer(self, name="the-index"):
        return next(entry for entry in self.call("GET", "/api/knowledge")[1]["entries"] if entry["name"] == name)["uses"]

    def docs(self):
        folder = self.project / ".claude" / "board" / "data" / board_uses.COLLECTION
        return {path.stem: json.loads(path.read_text())["data"] for path in folder.glob("*.json")}

    def run_ok(self, *args):
        done = self.cli("knowledge", *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout


class CountsTest(UsesCase):
    def test_get_counts_as_opened_on_the_card_the_session_works_on(self):
        entry = self.keep()
        self.assertEqual(self.drawer(), {"opened": 0, "helped": 0, "wrong": 0, "last": "", "yours": None, "asks": [], "said": []})
        self.assertIn("Steps of the night job.", self.run_ok("get", "the-index"))
        uses = self.drawer()
        self.assertEqual((uses["opened"], uses["last"][:10]), (1, board_knowledge.now_text()[:10]))
        self.call("GET", "/api/knowledge?name=the-index")   # the page looks at an entry too, which is no use of it
        self.card("w2", no=2, title="Search is slow", state="running")
        self.run_ok("get", "the-index")                     # two cards run: nobody knows for which
        self.run_ok("get", "the-index", "--card", "W2")
        [day] = [doc for name, doc in self.docs().items() if name.startswith("day-")]
        self.assertEqual(([opened["card"] for opened in day["opened"]], self.drawer()["opened"]), (["w1", "", "w2"], 3))
        self.assertEqual(board_knowledge.read("the-index")["hash"], entry["hash"])   # the counts are not in the entry

    def test_the_agents_word_and_the_persons_are_kept_apart(self):
        entry = self.keep()
        self.assertIn("Noted", self.run_ok("used", "the-index", "--helped", "--why", "It named the night job"))
        self.ok("word", name="the-index", said="wrong", base=entry["hash"])
        uses = self.drawer()
        self.assertEqual((uses["helped"], uses["wrong"], uses["yours"]["said"]), (1, 0, "wrong"))
        self.assertEqual([(said["said"], said["why"], said["card"]) for said in uses["said"]], [("helped", "It named the night job", "W1")])
        self.assertIn("The person says that this is wrong", self.run_ok("get", "the-index"))
        self.ok("word", name="the-index", said="", base=entry["hash"])   # a second press takes it back
        self.assertIsNone(self.drawer()["yours"])

    def test_only_the_page_says_the_persons_word(self):
        entry = self.keep()
        for action in ("word", "right"):
            self.assertEqual(self.act(action, page=False, name="the-index", said="helped", base=entry["hash"])[0], 403)

    def test_wrong_asks_the_person_on_the_entry_and_on_no_card(self):
        entry = self.keep()
        before = self.call("GET", "/api/docs/items")[1]["docs"]
        self.assertIn("The person is asked", self.run_ok("used", "the-index", "--wrong", "--why", "It is built by day now"))
        [ask] = self.drawer()["asks"]
        self.assertEqual((ask["why"], ask["card"], self.drawer()["wrong"], self.call("GET", "/api/docs/items")[1]["docs"]), ("It is built by day now", "W1", 1, before))
        # It is right: the question goes, and an agent's word on the same words asks no more, but is counted.
        self.ok("right", name="the-index", base=entry["hash"])
        self.assertEqual(self.drawer()["asks"], [])
        self.assertIn("The person said that it is right", self.run_ok("used", "the-index", "--wrong", "--why", "Still"))
        self.assertEqual((self.drawer()["asks"], self.drawer()["wrong"]), ([], 2))
        # Other words: a new question can come.
        self.ok("save", name="the-index", base=entry["hash"], fields=finding(description="Built by day."))
        self.run_ok("used", "the-index", "--wrong")
        self.assertEqual(len(self.drawer()["asks"]), 1)

    def test_the_question_goes_with_other_words_and_with_the_ice(self):
        entry = self.keep()
        self.run_ok("used", "the-index", "--wrong")
        changed = self.ok("save", name="the-index", base=entry["hash"], fields=finding(description="Built by day."))["entry"]
        self.assertEqual(self.drawer()["asks"], [])
        self.run_ok("used", "the-index", "--wrong")
        self.ok("ice", name="the-index", base=changed["hash"])
        self.assertEqual((self.drawer()["asks"], self.drawer()["wrong"]), ([], 2))

    def test_an_answered_question_does_not_come_back_with_a_later_press(self):
        entry = self.keep()
        for answer in (lambda: self.ok("right", name="the-index", base=entry["hash"]), lambda: self.ok("word", name="the-index", said="helped", base=entry["hash"])):
            self.ok("word", name="the-index", said="wrong", base=entry["hash"])   # from here an agent may ask again
            self.run_ok("used", "the-index", "--wrong")
            self.assertEqual(len(self.drawer()["asks"]), 1)
            answer()
            for said in ("helped", "", "wrong", "", "helped"):
                self.ok("word", name="the-index", said=said, base=entry["hash"])
                self.assertEqual(self.drawer()["asks"], [], said)
            self.ok("right", name="the-index", base=entry["hash"])

    def test_helped_taken_back_leaves_all_as_it_was(self):
        entry = self.keep()
        self.run_ok("used", "the-index", "--wrong", "--why", "By day now")
        press = lambda said: self.ok("word", name="the-index", said=said, base=entry["hash"])["uses"]
        self.assertEqual([len(press("helped")["asks"]), [ask["why"] for ask in press("")["asks"]]], [0, ["By day now"]])
        press("helped")
        press("wrong")   # another word in its place, and then none
        self.assertEqual([ask["why"] for ask in press("")["asks"]], ["By day now"])
        self.assertIn("The person is asked", self.run_ok("used", "the-index", "--wrong", "--why", "Again"))

    def test_a_question_stays_until_the_person_answers_it(self):
        entry = self.keep()
        self.run_ok("used", "the-index", "--wrong", "--why", "By day now")
        for n in range(3):
            for session in "abcdefgh":
                self.call("POST", "/api/knowledge", {"action": "used", "name": "the-index", "said": "helped", "why": str(n), "session": session})
        uses = self.drawer()
        self.assertEqual(([ask["why"] for ask in uses["asks"]], uses["helped"], len(uses["said"]), any(said["said"] == "wrong" for said in uses["said"])), (["By day now"], 24, 20, False))
        for n in range(70):
            self.call("POST", "/api/knowledge", {"action": "used", "name": "the-index", "said": "wrong", "why": "Reason " + str(n), "session": "s" + str(n)})
        self.assertEqual((len(self.drawer()["asks"]), self.drawer()["asks"][0]["why"]), (50, "By day now"))
        self.ok("right", name="the-index", base=entry["hash"])
        self.assertEqual(self.drawer()["asks"], [])

    def test_other_tags_and_the_ice_leave_the_question_and_the_persons_word(self):
        entry = self.keep()
        self.run_ok("used", "the-index", "--wrong", "--why", "By day now")
        self.ok("word", name="the-index", said="wrong", base=entry["hash"])
        entry = self.ok("save", name="the-index", base=entry["hash"], fields=finding(tags="search, night"))["entry"]
        self.assertEqual((len(self.drawer()["asks"]), self.drawer()["yours"]["said"]), (1, "wrong"))
        entry = self.ok("ice", name="the-index", base=entry["hash"])["entry"]
        self.assertEqual(self.drawer()["asks"], [])
        entry = self.ok("unice", name="the-index", base=entry["hash"])["entry"]
        self.assertEqual(len(self.drawer()["asks"]), 1)
        self.ok("right", name="the-index", base=entry["hash"])
        self.ok("save", name="the-index", base=entry["hash"], fields=finding(tags="other"))
        self.assertIn("The person said that it is right", self.run_ok("used", "the-index", "--wrong"))

    def test_other_words_answer_the_question_also_when_the_first_ones_come_back(self):
        entry = self.keep()
        self.run_ok("used", "the-index", "--wrong", "--why", "By day now")
        entry = self.ok("save", name="the-index", base=entry["hash"], fields=finding(text="Other steps."))["entry"]
        self.ok("save", name="the-index", base=entry["hash"], fields=finding())
        self.assertEqual(self.drawer()["asks"], [])

    def test_a_wrong_on_an_entry_on_ice_asks_nothing(self):
        entry = self.keep()
        entry = self.ok("ice", name="the-index", base=entry["hash"])["entry"]
        self.assertNotIn("The person is asked", self.run_ok("used", "the-index", "--wrong"))
        self.ok("unice", name="the-index", base=entry["hash"])
        self.assertEqual((self.drawer()["asks"], self.drawer()["wrong"]), ([], 1))

    def test_a_loop_counts_twenty_an_hour_for_each_session(self):
        self.keep()
        get = lambda session: self.call("POST", "/api/knowledge", {"action": "get", "name": "the-index", "session": session})[1]
        answers = [get("a") for _ in range(25)]
        self.assertEqual(([answer["counted"] for answer in answers].count(""), answers[-1]["entry"]["text"], self.drawer()["opened"]), (20, "Steps of the night job.", 20))
        self.assertIn("more than 20 times in an hour", answers[-1]["counted"])
        get("b")
        for _ in range(25):
            self.call("POST", "/api/knowledge", {"action": "used", "name": "the-index", "said": "helped", "session": "a"})
        self.assertEqual((self.drawer()["opened"], self.drawer()["helped"]), (21, 20))
        self.assertIn("The person is asked", self.run_ok("used", "the-index", "--wrong"))   # the first of its kind
        with mock.patch.dict(board_uses.CALLS, {("opened", "x", "a"): [time.monotonic() - 3700] * 20}):
            self.assertTrue(board_uses.still_counts("opened", {"name": "x"}, {"session": "a"}))

    def test_an_entry_is_shown_also_when_it_cannot_be_counted(self):
        self.keep()
        folder = self.project / ".claude" / "board" / "data" / board_uses.COLLECTION
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)
        if os.name == "nt" or os.access(folder, os.W_OK):
            self.skipTest("this account writes everywhere")
        done = self.cli("knowledge", "get", "the-index")
        self.assertEqual((done.returncode, "Steps of the night job." in done.stdout, "Not counted as opened" in done.stderr), (0, True, True))

    def test_get_says_when_it_counts_for_no_card(self):
        self.keep()
        self.assertNotIn("Counted for no card", self.cli("knowledge", "get", "the-index").stderr)
        self.card("w2", no=2, title="Search is slow", state="running")
        self.assertIn("--card", self.cli("knowledge", "get", "the-index").stderr)
        self.card("w2", no=2, title="Search is slow", state="running", owner="other")   # another session's card is no card of this one
        self.assertEqual(self.cli("knowledge", "get", "the-index").stderr, "")

    def test_an_entry_deleted_on_another_board_leaves_this_one_at_the_next_look(self):
        entry = self.keep()
        self.keep(title="Stays")
        self.run_ok("get", "the-index")
        self.run_ok("used", "the-index", "--helped", "--why", "Private words")
        board_knowledge.delete("the-index", entry["hash"])   # as another board does it
        self.call("GET", "/api/knowledge")
        held = [str(path) for path in self.project.rglob("*") if path.is_file() and (b"the-index" in path.read_bytes() or b"Private words" in path.read_bytes())]
        self.assertEqual(held, [])
        self.run_ok("get", "stays")
        os.rename(self.board_home / "knowledge", self.board_home / "away")   # a folder that is not there says nothing of its entries
        self.call("GET", "/api/knowledge")
        self.call("GET", "/api/knowledge")
        shutil.rmtree(self.board_home / "knowledge", ignore_errors=True)   # the board made an empty one
        os.rename(self.board_home / "away", self.board_home / "knowledge")
        self.assertEqual(self.drawer("stays")["opened"], 1)

    def test_an_entry_made_anew_under_an_old_name_starts_from_nothing(self):
        entry = self.keep()
        self.run_ok("get", "the-index")
        board_knowledge.delete("the-index", entry["hash"])   # on another board, and made anew there before this one looked
        board_knowledge.save(finding(), self.project)
        self.assertEqual(self.drawer()["opened"], 0)

    def test_a_press_on_words_that_changed_meanwhile_counts_for_nothing(self):
        entry = self.keep()
        self.ok("save", name="the-index", base=entry["hash"], fields=finding(description="Built by day."))
        for action in ("word", "right"):
            self.assertEqual(self.act(action, name="the-index", said="helped", base=entry["hash"])[0], 409)

    def test_a_secret_in_the_reason_and_an_entry_without_a_yes_are_refused(self):
        self.keep()
        self.assertIn("looks like it holds a GitHub token", self.cli("knowledge", "used", "the-index", "--wrong", "--why", "Use ghp_" + "a1B2c3D4e5F6" * 3).stderr)
        file = board_knowledge.file_of("the-index")
        file.write_text(file.read_text().replace("night", "day"))
        self.assertNotEqual(self.cli("knowledge", "get", "the-index").returncode, 0)
        self.assertNotEqual(self.cli("knowledge", "used", "the-index", "--helped").returncode, 0)
        self.assertEqual((self.drawer()["opened"], self.drawer()["helped"]), (0, 0))

    def test_a_deleted_entry_takes_its_counts_and_the_file_with_the_whole_list_along(self):
        entry = self.keep()
        self.run_ok("get", "the-index")
        self.run_ok("used", "the-index", "--helped", "--why", "Private words")
        import board_list
        self.assertTrue(board_list.make_file(self.project))
        self.ok("delete", name="the-index", base=entry["hash"])
        held = [str(path) for folder in (self.project, self.board_home) for path in folder.rglob("*") if path.is_file() and (b"the-index" in path.read_bytes() or b"Private words" in path.read_bytes())]
        self.assertEqual(held, [])
        self.keep()
        self.assertEqual(self.drawer()["opened"], 0)

    def test_the_counts_stay_on_this_machine_and_off_the_generic_routes(self):
        self.keep()
        self.run_ok("used", "the-index", "--helped", "--why", "Nothing of this elsewhere")
        self.assertNotIn(board_uses.COLLECTION, snapshot.COLLECTIONS)
        self.assertEqual(self.call("GET", "/api/docs/" + board_uses.COLLECTION)[0], 404)
        self.assertNotEqual(self.write({"op": "set", "collection": board_uses.COLLECTION, "doc_id": "use-the-index", "data": {"opened": 99}})[0], 200)
        self.cli("snapshot")
        held = [path for path in self.project.rglob("*") if path.is_file() and b"Nothing of this elsewhere" in path.read_bytes()]
        self.assertEqual([path.parent.name for path in held], [board_uses.COLLECTION])
        if os.name != "nt":
            self.assertEqual(oct(held[0].stat().st_mode & 0o777), "0o600")

    def test_the_drawer_says_how_much_of_the_list_a_session_is_given(self):
        for n in range(3):
            self.keep(title="Entry " + str(n))
        self.ok("save", fields=test_knowledge_0570.RULE)
        self.assertEqual(self.call("GET", "/api/knowledge")[1]["list"], {"count": 3, "sentences": 3, "titles": 0, "last": None})
        import board_hooks
        board_hooks.listed(self.project, "0123abcd-0000-4000-8000-000000000001", 9000, True)
        self.assertEqual(self.call("GET", "/api/knowledge")[1]["list"]["last"], {"of": 3, "in": 3, "sentences": 3})


class UnseenTest(UsesCase):
    """What the board would have offered. It notes it, and shows nothing."""

    def offers(self):
        return [offer for name, doc in sorted(self.docs().items()) if name.startswith("day-") for offer in doc.get("offers", [])]

    def noted(self, count):
        self.assertTrue(wait_until(lambda: len(self.offers()) >= count, 10), self.offers())
        return self.offers()

    def test_a_started_card_and_a_reply_note_three_entries_at_most(self):
        for title, sentence in (("The search index", "The shop's search reads an index."), ("Search words", "How the shop's search folds words."), ("Shop search speed", "The search of the shop is slow at noon."), ("Search of the shop", "It is in the search service."), ("Holidays", "Nobody deploys then.")):
            self.keep(title=title, description=sentence, tags="")
        self.card("w5", no=5, title="Search in the shop is slow", state="running")
        [offer] = self.noted(1)
        self.assertEqual((offer["card"], len(offer["entries"])), ("w5", 3))
        self.assertNotIn("holidays", [name for name, _ in offer["entries"]])
        self.assertEqual(self.call("GET", "/api/docs/items")[1]["docs"], [])
        self.assertEqual([doc for doc in self.call("GET", "/api/docs/talk")[1]["docs"]], [])
        self.card("w6", no=6, title="The words of the search", state="idle")
        self.noted(2)
        self.write({"op": "set", "collection": "items", "doc_id": "d1", "data": {"stream": "w5", "kind": "decision", "askedBy": "claude", "title": "Which?", "status": "open"}})
        self.keep(title="Slow search in the shop", description="Shop search is slow.", tags="")   # so that this offer is another one
        self.write({"op": "update", "collection": "items", "doc_id": "d1", "data": {"status": "answered", "choice": "Yes", "repliedAt": test_board.utc_in(0)}})
        self.assertEqual([offer["card"] for offer in self.noted(3)], ["w5", "w6", "w5"])
        self.write({"op": "update", "collection": "items", "doc_id": "d1", "data": {"status": "done", "seenAt": test_board.utc_in(0)}})   # how a session leaves an answered ask
        self.write({"op": "update", "collection": "streams", "doc_id": "w5", "data": {"news": "Read it"}})
        self.card("w7", no=7, title="Words of the search again", state="idle")
        self.assertEqual([offer["card"] for offer in self.noted(4)], ["w5", "w6", "w5", "w7"])

    def test_two_words_in_common_are_needed(self):
        self.keep(title="The index", description="The search reads it.", tags="")
        self.card("w5", no=5, title="Search for a new office", state="running")
        self.card("w6", no=6, title="Search the index", state="running")
        self.assertEqual([offer["card"] for offer in self.noted(1)], ["w6"])

    def test_a_teammates_words_that_were_not_passed_on_are_not_searched_with(self):
        self.keep(title="The door code", description="Where the door code of the office is.", tags="")
        team = {"noteId": "n1", "role": "recipient", "from": {"id": "avery", "name": "Avery"}}
        self.card("note-n1", no=3, title="From Avery: The door code", state="idle", summary="Avery's note: The door code of the office", team=team)
        self.write({"op": "set", "collection": "talk", "doc_id": "hub-1", "data": {"stream": "note-n1", "who": "team", "kind": "note", "by": {"id": "avery", "name": "Avery"}, "text": "The door code of the office", "at": "2026-12-20T10:00:00Z"}})
        self.write({"op": "update", "collection": "streams", "doc_id": "note-n1", "data": {"state": "running"}})
        self.card("w6", no=6, title="The code of the door", state="running")
        self.assertEqual([offer["card"] for offer in self.noted(1)], ["w6"])

    def test_compare_prints_the_three_lists_for_two_weeks_and_no_words_of_a_card(self):
        for title, sentence in (("The search index", "The shop's search reads an index."), ("Search words", "How the shop's search folds words."), ("Holidays", "Nobody deploys then.")):
            self.keep(title=title, description=sentence, tags="")
        self.card("w5", no=5, title="Search in the shop, a private matter", state="running")
        self.noted(1)
        for name in ("the-search-index", "holidays"):
            self.run_ok("get", name, "--card", "W5")
        self.card("w6", no=6, title="Another", state="running")
        self.run_ok("get", "holidays")
        said = self.run_ok("compare")
        parts = dict(re.findall(r"^(Offered and opened|Offered and not opened|Opened and not offered): (\d+)", said, re.M))
        self.assertEqual(parts, {"Offered and opened": "1", "Offered and not opened": "1", "Opened and not offered": "1"})
        self.assertIn("  W5 the-search-index\n", said)
        self.assertIn("  W5 search-words\n", said)
        self.assertIn("  W5 holidays\n", said)
        self.assertIn("Opened for no card that is known: 1", said)
        self.assertNotIn("private matter", said)


    def test_what_the_search_never_offers_is_not_compared(self):
        entry = self.keep(kind="rule")
        self.keep(title="Stays")
        self.run_ok("get", entry["name"], "--card", "W1")
        self.run_ok("get", "stays", "--card", "W1")
        self.assertIn("Opened and not offered: 1\n  W1 stays\n", self.run_ok("compare"))
        self.assertEqual(self.drawer(entry["name"])["opened"], 1)

    def test_an_error_does_not_end_the_search(self):
        unseen, looked = board_uses.Unseen(mock.Mock(), self.project), []

        def note(card_id):
            looked.append(card_id)
            if card_id == "bad":
                raise ValueError("a test")
        with mock.patch.object(unseen, "note", note), mock.patch("sys.stderr"):
            unseen.start()
            unseen.cards.put("bad")
            unseen.cards.put("good")
            self.assertTrue(wait_until(lambda: looked == ["bad", "good"], 5))


class LooksTest(unittest.TestCase):
    """Which writes make the unseen search look, and whose cards are left out of the comparison."""

    def test_a_start_and_a_reply_and_nothing_else(self):
        doc = lambda **data: {"id": "x", "data": dict({"stream": "w1", "state": "idle"}, **data)}
        look = board_uses.looks_for
        answered = dict(status="answered", choice="Yes", repliedAt="2026-12-20T10:00:00Z")
        self.assertEqual((look("streams", None, doc()), look("streams", doc(), doc(state="running")), look("items", doc(status="open"), doc(**answered)), look("items", None, doc(status="answered", askedBy="you", reply="Go on"))), ("x", "x", "w1", "w1"))
        self.assertEqual(look("items", doc(status="open"), doc(**dict(answered, status="done"))), "w1")   # a session notes an answer it got in its window
        for name, collection, before, now in (("done by the session", "items", doc(**answered), doc(**dict(answered, status="done", seenAt="x"))), ("an open ask", "items", None, doc(status="open")), ("a running card changes", "streams", doc(state="running"), doc(state="running", news="x")),
                                              ("it ends", "streams", doc(state="running"), doc(state="done")), ("deleted", "streams", doc(), None), ("Keep this", "items", None, doc(status="answered", reply="Keep this", keep={"draft": "d"})), ("goes on by itself", "items", None, doc(status="answered", reply="x", waited={"blockedBy": {"label": "W2"}})),
                                              ("archived", "streams", None, doc(archived=True)), ("a chat line", "talk", None, doc(text="x"))):
            with self.subTest(name):
                self.assertIsNone(look(collection, before, now))

    def test_cards_of_an_agent_that_cannot_say_what_it_opened_are_left_out(self):
        store = mock.MagicMock()
        store.home_session.return_value = "home"
        store.driver.driven_names.return_value = ["bob", "codex"]
        store.driver.adapter_of.side_effect = lambda name: agent.AGENTS.get(name)
        self.assertEqual((board_uses.silent(store), [board_uses.is_silent(store, {"owner": name}) for name in ("codex", "bob", "home")]), (["Codex"], [True, False, False]))
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        store.get.return_value = None
        store.listing.return_value = [{"id": "day-2026-12-27", "data": {"opened": [], "offers": [{"card": "w1", "entries": [["a", 3.0]], "at": "2026-12-27T10:00:00Z", "silent": True}, {"card": "w2", "entries": [["b", 3.0]], "at": "2026-12-27T10:00:00Z"}]}},
                                      {"id": "day-2026-12-01", "data": {"opened": [{"card": "w3", "entry": "d", "at": "2026-12-01T10:00:00Z"}], "offers": [{"card": "w3", "entries": [["c", 3.0]], "at": "2026-12-01T10:00:00Z"}]}}]
        found = board_uses.compare(store, now)
        self.assertEqual((found["offeredOnly"], found["openedOnly"], found["silentCards"], found["silent"]), ([["w2", "b"]], [], 1, ["Codex"]))


class DaysTest(unittest.TestCase):
    def test_the_words_of_the_search(self):
        entries = [dict(finding(tags=[]), name=name, title=title, description=sentence) for name, title, sentence in (("a", "Deploying the shop", "Deploys go out at noon."), ("b", "Café search", "חיפוש בחנות"), ("c", "Other", "Nothing."))]
        found = lambda words: [name for name, _ in board_uses.search(entries, words)]
        self.assertEqual((found("deploy the shops"), found("CAFE searches"), found("חיפוש בחנות"), found("the and of"), found("shop")), (["a"], ["b"], ["b"], [], []))

    def test_days_older_than_four_weeks_go(self):
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        names = ["day-" + (now - timedelta(days=n)).date().isoformat() for n in (0, 13, 27, 28, 40)]
        self.assertEqual(board_uses.old_days(names + ["use-day-2020"], now), names[3:])

    def test_a_new_day_deletes_the_old_ones(self):
        store = mock.MagicMock()
        store.get.return_value = None
        store.docs = {board_uses.COLLECTION: {"day-2020-01-01": {}, "use-x": {}}}
        board_uses.note_day(store, "opened", {"entry": "x"})
        self.assertEqual([(write["op"], write["doc_id"]) for write in store.write.call_args[0][0]][1:], [("delete", "day-2020-01-01")])


if __name__ == "__main__":
    unittest.main()
