"""Tests of the phone push of what an agent the board runs asks (board_agent_asks.py, W20.40): whom it wakes and when, the one line it
pushes, and an answer from the phone that reaches the agent. With the stand-in `bob` and `agy`, never the real ones.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_agent_asks_push_0510.py
"""

import json
import os
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

from test_board import CHROME, CLI, wait_until
from test_antigravity_0490 import TWO, AntigravityTest
from test_bob_alone_0440 import BobAlonePageTest
from test_driver_0420 import DriverTest, after

import board_agent_asks
import board_phone
import mirror

MIRROR = {"wanted": True, "handledWanted": True, "state": "published", "format": "db", "slug": "s", "url": "https://claude.ai/x", "shellVersion": mirror.SHELL_VERSION}


class HomeWaiter:
    """The home session's side: its waiter, and the command it runs on a wake."""

    WAKE_SECONDS = "0"

    def setUp(self):
        super().setUp()
        os.environ["RIVER_BOARD_ASK_WAKE_SECONDS"] = self.WAKE_SECONDS

    def waiter(self, session="home"):
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", session], stdout=subprocess.PIPE, text=True)
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: waiter.poll() is not None or session in self.store.waiting_sessions(), 10))
        return waiter

    def woken(self, waiter, seconds=15):
        """What a waiter that wakes says: (its first line, the lines on asks of agents)."""
        said = waiter.communicate(timeout=seconds)[0].splitlines()[1:]
        return said[0], [json.loads(line) for line in said[1:]]

    def sleeps(self, waiter, seconds=2):
        """The waiter does not wake for so long. It is ended."""
        try:
            said = waiter.communicate(timeout=seconds)[0]
        except subprocess.TimeoutExpired:
            waiter.kill()
            waiter.communicate()
            self.assertTrue(wait_until(lambda: not self.store.waiting_sessions(), 10))
            return
        self.fail("it woke: " + said)

    def do(self, todo):
        """Runs the command a line's `todo` ends with, as the session does. Gives the line to push."""
        done = self.cli(*shlex.split(todo.split("board.py ", 1)[1]))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def at_the_page(self, active):
        self.assertEqual(self.call("POST", "/api/presence", {"page": "page-one-id", "active": active})[0], 200)


class PushTest(HomeWaiter, DriverTest):
    def test_an_ask_of_bobs_is_pushed_once_and_answered_from_the_phone(self):
        """The whole way: the ask, the wake, the line, the phone's copy, the import by board.py, and Bob gets the answer."""
        self.put("meta", "mirror", **MIRROR)
        self.plan([{"permit": "rm -r build"}, {"say": "Cleaned."}])
        waiter = self.waiter()
        note = self.note("Clean up")
        ask, _ = self.the_ask("Bob asks: rm -r build")
        head, (line,) = self.woken(waiter)
        self.assertIn("1 ask of an agent the board runs waits for its phone push.", head)
        self.assertEqual((line["agentAsk"], line["ask"], line["item"], line["stream"]), (True, "W1-D2", ask, "card"))
        self.assertIn("PushNotification", line["todo"])
        self.assertEqual(self.do(line["todo"]), "W1 needs you: W1-D2 Bob asks: rm -r build https://claude.ai/x")
        self.assertEqual(self.do(line["todo"]), "")  # once
        self.assertGreater(self.store.get("meta", "mirror")["data"]["pushAt"], "2026")  # the phone is read from now on
        self.sleeps(self.waiter())

        made = json.loads(self.cli("mirror").stdout.splitlines()[0])  # the copy the session sends to the phone page
        copied = next(copy for op in made["ops"] for copy in (op.get("data") or {}).get("asks") or [] if "rm -r build" in json.dumps(copy))
        self.assertEqual((copied["ref"], copied["options"]), (board_phone.ref(ask), ["Allow once", "Always allow", "Reject"]))
        listing = self.project / "listing.json"
        listing.write_text(json.dumps({"id": "rK7M2Q9XW4T1B", "version": 1, "updatedAt": after(0), "data": {
            "status": "waiting", "item": copied["ref"], "rev": copied["rev"], "ans": copied["ans"], "choice": "A", "text": "", "at": after(0)}}))
        read = self.cli("mirror", "--session", "home", "--replies", str(listing), "--read-mode", "owner")
        self.assertIn("Replies: 1 recorded", read.stdout, read.stderr)
        self.closed(note, ask)
        self.assertEqual((self.log("answer")[0]["result"]["outcome"]["optionId"], self.log("ran")[0]["command"]), ("allow", "rm -r build"))
        self.assertEqual(self.lines()[-1]["text"], "Cleaned.")

    def test_not_while_the_person_is_at_the_page(self):
        self.plan([{"permit": "date -u"}])
        self.at_the_page(True)
        waiter = self.waiter()
        self.note("Go")
        ask, _ = self.the_ask("Bob asks: date -u")
        with self.assertRaises(subprocess.TimeoutExpired):
            waiter.communicate(timeout=2)
        self.at_the_page(False)
        self.assertEqual([line["item"] for line in self.woken(waiter, 5)[1]], [ask])
        # What they read there after it came needs no push.
        self.put("reads", "card", at=after(1))
        self.sleeps(self.waiter())
        self.assertEqual(self.do("board.py push-text --session home " + ask), "")

    def test_no_push_wakes_where_the_person_switched_them_off(self):
        """An ask, a team note, a run's result and a limit running out only want a push. A reply wakes as before."""
        settings = Path(os.environ["HOME"]) / ".claude" / "settings.json"
        settings.parent.mkdir(exist_ok=True)
        settings.write_text(json.dumps({"agentPushNotifEnabled": False}))
        self.plan([{"permit": "date -u"}])
        self.note("Go")
        ask, _ = self.the_ask("Bob asks: date -u")
        self.put("meta", "settings", "update", pushKinds={"asks": True, "quota": True})
        self.put("meta", "quota", warned=[{"agent": "claude", "name": "Claude", "id": "5h", "label": "5 hours", "resets": after(7200), "usedUp": after(3600), "at": after(0), "told": False}])
        self.sleeps(self.waiter(), 3)
        self.put("items", "mine", stream="other", kind="question", askedBy="you", title="Look", reply="Look", status="answered", repliedAt=after(0), order=2)
        head, lines = self.woken(self.waiter())
        self.assertTrue(head.startswith("1 reply waits. echoReplies"), head)
        self.assertEqual([line["item"] for line in lines], ["mine"])
        self.put("items", "mine", "update", status="closed", seenAt=after(0))
        settings.write_text(json.dumps({"agentPushNotifEnabled": True}))
        head, lines = self.woken(self.waiter())
        self.assertIn("1 ask of an agent the board runs waits for its phone push.", head)
        self.assertIn("A limit is about to be used up.", head)

    def test_an_answered_ask_and_other_sessions_wake_nobody(self):
        self.plan([{"permit": "date -u"}])
        note = self.note("Go")
        ask, _ = self.the_ask("Bob asks: date -u")
        self.sleeps(self.waiter("other"))
        self.answer(ask, "Reject")
        self.closed(note, ask)
        self.sleeps(self.waiter())
        self.put("items", "own", stream="other", kind="question", askedBy="claude", title="Which?", status="open", order=1)
        self.assertNotIn("agentAskAt", self.item("own"))  # the home session's own ask: it pushes that itself
        self.sleeps(self.waiter())

    def test_an_ask_that_opens_again_is_pushed_again(self):
        self.plan([{"permit": "date -u"}])
        self.note("Go")
        ask, _ = self.the_ask("Bob asks: date -u")
        self.assertNotEqual(self.do("board.py push-text --session home " + ask), "")
        self.assertIsNotNone(self.item(ask)["pushedAt"])
        self.phone(ask, "A", "but later")  # words run nothing, so the board asks again
        self.assertTrue(wait_until(lambda: self.item(ask)["status"] == "open" and self.item(ask)["pushedAt"] is None, 5), self.item(ask))
        self.assertEqual([line["item"] for line in self.woken(self.waiter())[1]], [ask])

    def test_what_stopped_the_board_and_what_bob_asks_by_his_own_command(self):
        self.flag("signed_out")
        self.note("Go")
        hold, _ = self.the_ask("Sign in to Bob")
        self.put("streams", "second", title="Second", no=4, state="you", owner="bob")
        mine = {"stream": "second", "kind": "question", "askedBy": "claude", "title": "Which one?", "status": "open", "order": 1}
        self.put("items", "his", **mine)
        self.put("items", "his", **dict(mine, title="Which one of the two?"))  # written whole once more: still not pushed
        lines = self.woken(self.waiter())[1]
        self.assertEqual({line["item"] for line in lines}, {hold, "his"})
        self.assertEqual([("todo" in line) for line in lines], [True, False])
        self.assertIn("need you: ", self.do(lines[0]["todo"]))
        self.sleeps(self.waiter())

    def test_a_card_bob_finished_only_with_the_tick(self):
        self.put("streams", "done", title="Tidy up", no=5, state="running", owner="bob")
        self.assertEqual(self.call("POST", "/api/finish", {"card": "done", "text": "All tidy"})[0], 200)
        finish = next(doc["id"] for doc in self.store.listing("items") if doc["data"].get("finish"))
        self.sleeps(self.waiter())
        self.switch(True, pushKinds={"asks": True, "done": True})
        line, = self.woken(self.waiter())[1]
        self.assertEqual((line["item"], self.do(line["todo"])), (finish, "W5 done: Tidy up"))
        self.sleeps(self.waiter())

    def test_a_question_and_a_finished_card_are_one_push(self):
        self.switch(True, pushKinds={"asks": True, "done": True})
        self.put("streams", "done", title="Tidy up", no=5, state="running", owner="bob")
        self.assertEqual(self.call("POST", "/api/finish", {"card": "done", "text": "All tidy"})[0], 200)
        self.plan([{"permit": "date -u"}])
        self.note("Go")
        self.the_ask("Bob asks: date -u")
        lines = self.woken(self.waiter())[1]
        self.assertEqual(len(lines), 2)
        self.assertEqual(self.do(lines[0]["todo"]), "W1 needs you, W5 done: W1-D2 Bob asks: date -u")
        self.sleeps(self.waiter())


class LaterTest(HomeWaiter, AntigravityTest):
    WAKE_SECONDS = "3"

    def test_the_questions_of_one_form_are_one_push(self):
        self.assertEqual(subprocess.run([sys.executable, "-c", "import board_agent_asks; print(board_agent_asks.WAKE_AFTER)"], cwd=CLI.parent, capture_output=True, text=True,
                                        env={key: value for key, value in os.environ.items() if key != "RIVER_BOARD_ASK_WAKE_SECONDS"}).stdout.strip(), "0:00:20")
        self.script([{"form": TWO}, {"say": "Noted."}])
        waiter = self.waiter()
        self.write("Lunch")
        asks = self.open_asks(2)
        lines = self.woken(waiter, 25)[1]
        self.assertEqual({line["item"] for line in lines}, {item_id for item_id, _ in asks})
        self.assertRegex(self.do(lines[0]["todo"]), r"^W3 needs you: W3-Q\d Antigravity asks: Tea or coffee\?$")
        self.sleeps(self.waiter(), 5)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class SettingsMenuTest(unittest.TestCase):
    fixture, probe = BobAlonePageTest.fixture, BobAlonePageTest.probe
    LOOK = """byId("cog").click(); await wait(50);
finish({ agents: visible(byId("phoneAgents")) ? byId("phoneAgents").textContent : "", needs: visible(byId("phoneNeedsClaude")) ? byId("phoneNeedsClaude").textContent : "" });"""

    def test_the_menu_says_whether_bobs_asks_reach_the_phone(self):
        result = self.probe(self.fixture(home="home", agent={"name": "Claude", "repliesThroughHooks": False}), self.LOOK)
        self.assertEqual((result["agents"], result["needs"]), ("Questions from Bob are pushed too. Claude Code's home session wakes for it, one turn for all that waits, once you are away from this page.", ""))
        result = self.probe(self.fixture(), self.LOOK)
        self.assertEqual(result["agents"], "")
        self.assertTrue(result["needs"].endswith("need Claude Code as the home session. Without it, questions from Bob wait here on the page."), result)
        result = self.probe(self.fixture(on=False, home="home", agent={"name": "Claude", "repliesThroughHooks": False}), self.LOOK)
        self.assertEqual((result["agents"], result["needs"]), ("", ""))


if __name__ == "__main__":
    unittest.main()
