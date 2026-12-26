"""Tests of what meets in 0.49.0: Stop waiting on the card of a note the person sent, half a character in a command of an agent
the board runs, the read answers the person opened, over a reload of the page, and the window with the conversation of
Antigravity, whose turns count tokens, end their program and go on after a Deny. And how such a turn ends: beside a tool that still
runs, for another card, and when its card is marked done.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_join_0490.py
"""

import threading
import time
import unittest
from unittest import mock

import test_acp_client
import test_answers_stay
import test_antigravity_0490
import test_antigravity_page_0490
import test_team
import test_team3_page
import test_watch
from test_answers_stay import answer, read_card
from test_board import CHROME, wait_until
from test_layout_0380 import card
import board_driver
import board_hooks
import board_notes
import board_platform
import board_team

BOB = {"id": "bob", "name": "Bob"}
HALF = "echo \ud83d"  # which JSON can hold and UTF-8 cannot


class StopWaitingTest(unittest.TestCase):
    """The board of Alice, who sent a note to Bob and Cara, with the hub's events applied by hand."""

    setUp, card, event, tracking = (getattr(test_team.NoteLinkTest, name) for name in ("setUp", "card", "event", "tracking"))

    def stop(self, card_id="track-n1"):
        return self.link.stopwaiting({"card": card_id})

    def refusal(self, card_id):
        with self.assertRaises(board_team.Refused) as refused:
            self.stop(card_id)
        return refused.exception.status

    def test_the_card_is_done_and_a_late_answer_comes_back_until_it_is_read(self):
        self.tracking("n1", "w12", {"bob": {}, "cara": {"done": True}})
        self.assertEqual(self.stop(), {"card": "track-n1"})
        stopped = self.card("track-n1")
        self.assertEqual((stopped["state"], stopped.get("blocked"), stopped["summary"]), ("done", None, "You stopped waiting for Bob."))
        self.assertFalse((self.board_dir / board_team.OUTBOX_FILE).exists())  # the hub is told nothing

        # Who takes it, or hears of it, makes nobody wait again.
        self.event({"type": "status", "noteId": "n1", "member": BOB, "status": "taken"})
        self.link.on_sent("n1", [BOB, {"id": "cara", "name": "Cara"}])
        self.assertEqual((self.card("track-n1")["state"], self.card("track-n1").get("blocked")), ("done", None))

        self.event({"type": "reply", "noteId": "n1", "from": BOB, "text": "Here it is"})
        self.assertEqual((self.card("track-n1")["state"], self.store.get("items", "track-n1")["data"]["status"]), ("you", "open"))
        self.assertEqual(self.refusal("track-n1"), 409)  # the answer is read first
        self.link.done({"card": "track-n1"})
        self.assertEqual(self.card("track-n1")["state"], "done")

    def test_an_answer_that_ends_nothing_leaves_it_done_too(self):
        """Dan still owes: without Stop waiting, Got it would make the card wait for him."""
        self.tracking("n1", "w12", {"bob": {}, "dan": {}})
        self.stop()
        self.assertEqual(self.card("track-n1")["summary"], "You stopped waiting for Bob and Dan.")
        self.event({"type": "reply", "noteId": "n1", "from": BOB, "text": "Mine"})
        self.link.done({"card": "track-n1"})
        self.assertEqual((self.card("track-n1")["state"], self.card("track-n1").get("blocked")), ("done", None))

    def test_a_parked_one_stops_too_and_nothing_comes_due(self):
        self.tracking("n1", "w12", {"bob": {}})
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "track-n1", "data": {"state": "parked", "waitingOn": "Bob", "due": "2099-01-01T09:00:00Z", "atDue": "ask"}}])
        self.stop()
        card = self.card("track-n1")
        self.assertEqual((card["state"], [key for key in ("waitingOn", "due", "atDue") if card.get(key)]), ("done", []))
        self.assertIn("resume", [line["data"]["kind"] for line in self.store.docs["talk"].values() if line["data"]["stream"] == "track-n1"])

    def test_only_a_card_that_waits_for_a_note(self):
        self.tracking("n1", "w12", {"bob": {}})
        self.assertEqual((self.refusal("w12"), self.refusal("none"), self.refusal(None)), (404, 404, 404))
        self.stop()
        self.assertEqual(self.refusal("track-n1"), 409)

    def test_a_note_the_hub_refuses_after_it_says_so(self):
        self.tracking("n1", "w12", {"bob": {}})
        self.stop()
        self.link.refused({"clientId": "n1", "path": "/api/send", "body": {}}, "too long")
        self.assertEqual((self.card("track-n1")["state"], self.card("track-n1")["blocked"]), ("blocked", board_notes.NOT_SENT + "too long"))
        self.stop()
        self.assertEqual((self.card("track-n1")["state"], self.card("track-n1")["summary"]), ("done", board_notes.NOT_SENT + "too long"))


class HalfCharacterTest(test_acp_client.ClientTest):
    def test_it_becomes_a_question_mark_and_whole_ones_stay(self):
        self.assertEqual(self.client.call("echo", {HALF: [HALF, "\U0001f600 café"]}, 10), {"echo ?": ["echo ?", "\U0001f600 café"]})


class HalfCharacterOnTheCardTest(test_watch.WatchTest):
    def test_the_card_says_what_ran_and_the_window_shows_it(self):
        self.plan([*test_watch.running("a", HALF), test_watch.finished("a", HALF), {"say": "Done."}])
        window = self.window()
        self.note("Go")
        self.ends(window)
        self.assertEqual([(tool["command"], tool["text"]) for tool in window.shown("tool")], [("echo ?", "echo ?")])
        ran = lambda: [line["data"]["ran"]["commands"] for line in self.store.docs["talk"].values() if line["data"].get("ran")]
        self.assertTrue(wait_until(ran, 10), self.log())
        self.assertEqual(ran(), [["echo ?"]])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(test_answers_stay.KeptAnswersTest):
    def test_the_button_is_on_a_card_that_waits_and_sends_its_id(self):
        sent = {"noteId": "n1", "role": "sender", "to": [BOB]}
        cards = [card("track-n1", 1, "blocked", blocked="Sent, not opened yet", team=sent), card("track-n2", 2, "you", team=sent), card("track-n3", 3, "done", team=sent), card("w4", 4, "blocked", blocked="Mia"),
                 card("track-n5", 5, "parked", waitingOn="Bob", due="2099-01-01T09:00:00Z", atDue="ask", team=sent),
                 card("track-n6", 6, "idle", team=dict(sent, status={"bob": {"taken": True, "answered": True, "done": True}})), card("track-n7", 7, "idle", team=dict(sent, status={"bob": {"taken": True}})),
                 card("track-n8", 8, "idle", team=dict(sent, expects="answer", status={"bob": {"answered": True}}))]
        came = test_answers_stay.item("track-n2", "track-n2", askedBy="team", kind="team", by=BOB)
        result = self.chrome(self.board(cards, [came]), """
window.board.team.stopWaiting = record("stopWaiting", {}); window.board.closeCard = record("close", {}); for (const s of state.streams) expanded[s.id] = true; render();
const has = state.streams.filter(s => byId("actionsmenu-" + s.id) && buttons(byId("actionsmenu-" + s.id)).includes("Stop waiting")).map(s => s.id);
const done = state.streams.filter(s => byId("actionsmenu-" + s.id) && buttons(byId("actionsmenu-" + s.id)).includes("Mark this card done")).map(s => s.id);
byId("actions-track-n1").click(); await wait(20); button(byId("actionsmenu-track-n1"), "Stop waiting").click(); await wait(50);
finish({ has, done, calls });
""")
        self.assertEqual(sorted(result["has"]), ["track-n1", "track-n5", "track-n7"])
        self.assertEqual([one for one in result["done"] if one.startswith("track")], ["track-n6", "track-n8"])     # nobody owes anything: a card like any other
        self.assertIn(["stopWaiting", {"card": "track-n1"}], result["calls"])

    def test_what_was_opened_and_folded_comes_back_after_a_reload(self):
        long = "A long answer. " * 40
        result = self.look([read_card("w1", 1)], [answer("a2", "w1", "10:02", long), answer("a1", "w1", "10:01"), answer("a0", "w1", "10:00")], """
const open = () => kept("w1").map(l => l[2]);
if (sessionStorage.getItem("phase")) { finish({ before: JSON.parse(sessionStorage.getItem("phase")), after: open(), known: Object.keys(answersOpen).sort() }); return; }
const before = [open()]; keepHere("board-answers-open", JSON.stringify({ gone: true })); answersOpen.gone = true;
press("w1", 0); press("w1", 1); await wait(50); before.push(open());
sessionStorage.setItem("phase", JSON.stringify(before)); location.reload(); await wait(100000);
""")
        self.assertEqual(result["before"], [[True, False, False], [False, True, False]])
        self.assertEqual((result["after"], result["known"]), ([False, True, False], ["a1", "a2"]))


class AntigravityWindowTest(test_antigravity_0490.AntigravityTest, test_watch.WatchTest):
    def test_a_command_a_form_and_the_next_turn_each_come_once(self):
        """Its program ends with each turn, so each one loads the conversation again, which sends all that was said."""
        self.script([{"permit": "make a"}, {"form": test_antigravity_0490.TWO}, {"say": "Noted."}], [{"say": "Again."}])
        window = self.window(session="antigravity")
        note = self.write("Go")
        self.answer(self.open_asks()[0][0], "Allow")
        (first, _), (second, _) = self.open_asks(2)
        self.answer(first, "Tea")
        self.answer(second, "pear", "and figs")
        self.closed(note)
        self.ends(window)
        tool, asking = window.shown("tool")  # the form comes with a tool call of its own
        self.assertEqual((tool["command"], tool["state"], "make a" in tool["arguments"]), ("make a", "done", False))
        self.assertEqual((asking["title"], asking["state"]), ("Run ask_question", "done"))
        self.assertEqual([(ask["text"], ask["answer"]) for ask in window.shown("ask")], [("make a", "Allow"), ("Tea or coffee?\nWhich fruits?", "Tea, pear, and figs")])
        self.assertEqual([(end["reason"], end["cost"], end["tokens"]) for end in window.shown("end")], [("done", None, 20500)])

        self.closed(self.write("Once more"))
        self.ends(window, 2)
        self.assertEqual((len(self.heard("start")), window.texts("text"), len(window.shown("tool")), window.texts("mark")), (2, ["Noted.", "Again."], 2, []))
        self.assertEqual([[part["words"] for part in sent["parts"]] for sent in window.shown("sent")], [["Go"], ["Once more"]])

    def test_a_no_is_one_turn_with_one_end(self):
        self.script([{"permit": "make a"}], [{"say": "Then without it."}])
        window = self.window(session="antigravity")
        note = self.write("Go")
        self.answer(self.open_asks()[0][0], "Deny")
        self.closed(note)
        self.ends(window)
        self.assertEqual([entry["kind"] for entry in window.shown()], ["sent", "tool", "ask", "sent", "text", "end"])
        first, second = window.shown("sent")
        self.assertEqual(([part["words"] for part in first["parts"]], second["parts"], second["text"].startswith(board_hooks.SAID_NO)), (["Go"], [], True))
        self.assertEqual((window.shown("tool")[0]["state"], window.shown("end")[0]["tokens"]), ("refused", 41000))

    def marked_done_at_the_no(self):
        """The person marks the card of the turn done in the moment its prompt ends after their Deny."""
        told_no = board_driver.Session.told_no

        def closes_first(session, turn, call):
            asks = self.call("POST", "/api/close", {"card": "agy", "page": True})[1]
            self.call("POST", "/api/close", {"card": "agy", "page": True, "sure": asks.get("sure")})
            return told_no(session, turn, call)

        return mock.patch.object(board_driver.Session, "told_no", closes_first)

    def test_a_card_marked_done_at_the_no_gets_no_second_prompt(self):
        self.script([{"permit": "make a"}], [{"say": "Never."}])
        with self.marked_done_at_the_no():
            self.write("Go")
            self.answer(self.open_asks()[0][0], "Deny")
            self.assertTrue(wait_until(lambda: self.heard("end"), 10), self.heard())
        self.assertEqual((len(self.heard("prompt")), self.store.get("streams", "agy")["data"]["state"]), (1, "done"))

    def test_what_the_turn_took_from_another_card_comes_again(self):
        self.script([{"permit": "make a"}], [{"say": "The other card."}])
        with self.marked_done_at_the_no():
            with self.store.lock:  # so that one turn takes both
                self.write("Go")
                other = self.write("And this", card="agy2")
            self.answer(self.open_asks()[0][0], "Deny")
            self.closed(other)
        prompts = self.heard("prompt")
        self.assertEqual(len(prompts), 2)
        self.assertEqual(("And this" in prompts[0]["context"], "And this" in prompts[1]["context"], "Go" in prompts[1]["context"]), (True, True, False))
        self.assertEqual((self.lines("agy2")[-1]["text"], self.store.get("streams", "agy")["data"]["state"]), ("The other card.", "done"))


class AnswerBesideAToolTest(test_antigravity_0490.AntigravityTest):
    """The person answers while another tool is still at work. The answer reaches the agent, or it would wait as long as the tool runs."""

    def answered(self, before):
        self.script([{"permit": "make a", "left": "sleep 100"}, {"say": "Made."}])
        note = self.write("Go")
        ask = self.open_asks()[0][0]
        before()
        self.stays(lambda: self.item(ask)["status"] == "open", 1)  # and the turn is not ended under the tool
        self.answer(ask, "Allow")
        self.closed(note, ask)
        self.assertEqual(([entry["command"] for entry in self.heard("ran")], self.lines("agy")[-1]["text"], len(self.heard("prompt"))), (["make a"], "Made.", 1))

    def test_with_the_conversation_open_in_a_terminal(self):
        elsewhere = []
        with mock.patch.object(board_platform, "others_with_open", lambda path, group=None: bool(elsewhere)):
            self.answered(lambda: elsewhere.append(True))


class SlowEndTest(test_antigravity_0490.AntigravityTest):
    def test_the_board_is_not_held_while_the_agent_takes_its_time_to_end(self):
        self.script([{"permit": "make a", "slow": 3}], [{"say": "The other card."}])
        self.write("Go")
        self.open_asks()
        waits, over = [], threading.Event()

        def another_reader():
            while not over.is_set():
                began = time.monotonic()
                with self.store.lock:
                    waits.append(time.monotonic() - began)
                time.sleep(0.01)

        reader = threading.Thread(target=another_reader)
        reader.start()
        self.addCleanup(reader.join)
        self.addCleanup(over.set)
        self.closed(self.write("Something else", card="agy2"))  # for it the turn on the first card is ended
        self.assertLess(max(waits), 1.5)
        self.assertEqual(self.lines("agy2")[-1]["text"], "The other card.")


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class AntigravityPageTest(test_antigravity_page_0490.AntigravityPageTest):
    def test_its_i_opens_the_window_when_the_board_runs_it(self):
        look = """
window.board.watch = (name) => { calls.push(["watch", name]); return true; }; render();
const i = [...document.querySelectorAll("#boardTabs button")].find(b => /antigravity/.test(b.getAttribute("aria-label") || "") && /infobtn/.test(b.className));
i.click(); await wait(50);
const watch = [...document.querySelectorAll("button")].find(b => b.textContent === "Watch Antigravity"); if (watch) watch.click();
finish({ watch: !!watch, calls });
"""
        self.assertEqual(self.probe(self.fixture(), look)["calls"][-1], ["watch", "antigravity"])
        self.assertFalse(self.probe(self.fixture(runs=False), look)["watch"])


def load_tests(loader, tests, pattern):
    """Only the tests written here, not those of the classes they build on."""
    own = (StopWaitingTest, HalfCharacterTest, HalfCharacterOnTheCardTest, PageTest, AntigravityWindowTest, AntigravityPageTest, AnswerBesideAToolTest, SlowEndTest)
    return unittest.TestSuite(kind(name) for kind in own for name in vars(kind) if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
