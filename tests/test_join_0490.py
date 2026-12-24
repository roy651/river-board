"""Tests of what meets in 0.49.0: Stop waiting on the card of a note the person sent, half a character in a command of an agent
the board runs, and the read answers the person opened, over a reload of the page.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_join_0490.py
"""

import unittest

import test_acp_client
import test_answers_stay
import test_team
import test_team3_page
import test_watch
from test_answers_stay import answer, read_card
from test_board import CHROME, wait_until
from test_layout_0380 import card
import board_notes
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
        cards = [card("track-n1", 1, "blocked", blocked="Sent, not opened yet", team=sent), card("track-n2", 2, "you", team=sent), card("track-n3", 3, "done", team=sent), card("w4", 4, "blocked", blocked="Mia")]
        result = self.chrome(self.board(cards), """
window.board.team.stopWaiting = record("stopWaiting", {}); for (const s of state.streams) expanded[s.id] = true; render();
const has = state.streams.filter(s => byId("actionsmenu-" + s.id) && buttons(byId("actionsmenu-" + s.id)).includes("Stop waiting")).map(s => s.id);
byId("actions-track-n1").click(); await wait(20); button(byId("actionsmenu-track-n1"), "Stop waiting").click(); await wait(50);
finish({ has, calls });
""")
        self.assertEqual(result["has"], ["track-n1"])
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


def load_tests(loader, tests, pattern):
    """Only the tests written here, not those of the classes they build on."""
    own = (StopWaitingTest, HalfCharacterTest, HalfCharacterOnTheCardTest, PageTest)
    return unittest.TestSuite(kind(name) for kind in own for name in vars(kind) if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
