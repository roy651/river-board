"""Tests of a wait that ends while its card is with the person (river-board 0.60.0): the last ask on the card closes without a
turn of its session, and the card goes on as if it had been blocked, or parked, all the time.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_wait_over_0600.py
"""

import json
import unittest
from datetime import datetime, timedelta, timezone

import test_driver_0420
from test_board import wait_until, wake_lines
from test_waits_0430 import WaitsTest


def moment(**ago):
    return (datetime.now(timezone.utc) - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def note_ask(stream):
    """An ask that holds one note to send: the press on it closes the ask, and no session has to read anything."""
    return {"stream": stream, "kind": "action", "askedBy": "claude", "title": "Tell the photographer", "status": "open", "order": 1, "options": [], "blocks": [{"t": "note", "v": "It is ready"}]}


class WaitOverTest(WaitsTest):
    def setUp(self):
        super().setUp()
        self.server = self.processes[0]

    def with_the_person(self, by, **more):
        """W2 waits on `by`, and then asks the person something."""
        self.ok("block", "w2", "--by", by)
        self.write({"op": "set", "collection": "items", "doc_id": "send", "data": note_ask("w2")})
        self.put("w2", "update", state="you", **more)

    def sends_it(self, item="send"):
        """The person's press "I send it myself"."""
        key = self.call("GET", "/api/team")[1].get("link", {}).get("key", "")
        status, answer = self.call("POST", "/api/team/send-item", {"item": item, "how": "self", "to": [], "inTeam": key})
        self.assertEqual(status, 200, answer)

    def restart(self):
        self.server.terminate()
        self.server.wait(10)
        self.server = self.start_server()

    def woken(self):
        """The event that ends a new waiter of the home session at once."""
        return json.loads(wake_lines(self.cli("wait", "--session", "home").stdout)[1])

    def test_a_card_that_waited_on_a_card_goes_on_and_wakes_its_session_once(self):
        self.with_the_person("w1")
        self.ok("finish", "w1", "--text", "Built")
        self.assertEqual(self.card("w2")["state"], "you")  # the ask is the person's move first
        self.restart()
        home = self.waiter("home")
        self.sends_it()
        lines = wake_lines(home.communicate(timeout=15)[0])
        event = json.loads(lines[1])
        self.assertEqual((lines[0], event["unblocked"], event["card"], event["title"]), ("1 blocked card goes on. echoReplies: off.", True, "W2 Release", "W1 is finished: Build"))
        card = self.card("w2")
        self.assertEqual((card["state"], card.get("blocked"), card.get("blockedBy"), card["news"]), ("running", None, None, "W1 is finished, so this card goes on."))
        self.assertEqual([line for line in self.said("w2") if line[1] == "resume"], [("claude", "resume", "W1 is finished, so this card goes on.")])

        # A server that starts again tells it the same event, until the session has read it, and never makes another.
        self.restart()
        self.assertEqual(self.woken()["item"], event["item"])
        self.write({"op": "update", "collection": "items", "doc_id": event["item"], "data": {"seenAt": moment(days=-1), "status": "closed"}})
        self.write({"op": "update", "collection": "items", "doc_id": self.finish_ask("w1"), "data": {"status": "answered", "choice": "Read"}})
        self.assertEqual(self.card("w1")["state"], "done")
        self.restart()
        again = self.waiter("home")
        self.assertFalse(wait_until(lambda: again.poll() is not None, 2))
        self.assertEqual([item["kind"] for item in self.on("items", "w2")].count("unblocked"), 1)

    def finish_ask(self, card):
        return json.loads(self.cli("query", "items", "stream=" + card).stdout.splitlines()[0])["id"]

    def test_a_card_that_waited_on_an_ask_hears_what_the_person_answered_there(self):
        self.ask("commit", "w1", options=["Done", "Later"])
        self.with_the_person("W1-A1")
        self.write({"op": "update", "collection": "items", "doc_id": "commit", "data": {"status": "closed", "choice": "Done", "reply": "as 63f0ffc"}})
        self.sends_it()
        event = self.woken()
        self.assertEqual((event["unblocked"], event["title"], event["choice"], event["reply"]), (True, "W1-A1 is closed: Commit it", "Done", "as 63f0ffc"))
        self.assertEqual(self.card("w2")["state"], "running")

    def test_one_whose_ask_got_no_answer_before_its_card_was_done(self):
        self.ask("commit", "w1")
        self.with_the_person("W1-A1")
        self.put("w1", "update", state="running")
        self.assertEqual(self.cli("update", "streams", "w1", "--data", '{"state": "done"}', "--person-said-so").returncode, 0)
        self.sends_it()
        self.assertEqual(self.card("w2")["state"], "running")
        self.assertIn(("claude", "resume", "W1-A1 got no answer, and its card is done, so this card goes on."), self.said("w2"))

    def test_a_finished_card_in_the_archive_counts_and_one_put_away_unfinished_does_not(self):
        self.with_the_person("w1")
        self.put("w1", "update", state="done", archived=True)
        self.sends_it()
        self.assertEqual(self.card("w2")["state"], "running")
        self.put("w1", "update", state="idle", archived=False)
        self.put("w2", "update", state="running")
        self.with_the_person("w1")
        self.put("w1", "update", archived=True)
        self.sends_it()
        self.assertEqual((self.card("w2")["state"], [item["kind"] for item in self.on("items", "w2")].count("unblocked")), ("idle", 1))

    def test_a_second_ask_keeps_it_with_the_person_and_one_that_still_waits_stays_blocked(self):
        self.with_the_person("w1")
        self.ask("second", "w2", title="Which?")
        self.ok("finish", "w1", "--text", "Built")
        self.sends_it()
        self.assertEqual((self.card("w2")["state"], self.card("w2")["blockedBy"]["card"]), ("you", "w1"))
        self.assertEqual(self.call("POST", "/api/reopen", {"card": "w1"})[0], 409)  # finished, not done: taken up again by its session
        self.put("w1", "update", state="running")
        self.write({"op": "update", "collection": "items", "doc_id": "second", "data": {"status": "closed"}})
        self.write({"op": "set", "collection": "items", "doc_id": "third", "data": note_ask("w2")})
        self.sends_it("third")
        self.assertEqual((self.card("w2")["state"], self.on("items", "w1")[0]["status"]), ("blocked", "closed"))
        self.ok("finish", "w1", "--text", "Built for good")
        self.assertEqual(self.card("w2")["state"], "running")

    def test_a_session_that_puts_its_card_back_to_a_wait_that_is_over_goes_on_too(self):
        self.with_the_person("w1")
        self.ok("finish", "w1", "--text", "Built")
        self.write({"op": "update", "collection": "items", "doc_id": "send", "data": {"status": "closed"}})
        self.put("w2", "update", state="blocked")
        self.assertEqual(self.card("w2")["state"], "running")

    def test_opened_again_before_the_session_read_it_the_card_waits_again(self):
        self.with_the_person("w1")
        self.ok("finish", "w1", "--text", "Built")
        self.sends_it()
        self.put("w1", "update", state="running")
        self.assertEqual((self.card("w2")["state"], self.card("w2")["blockedBy"]["card"]), ("blocked", "w1"))

    def test_a_date_that_passed_falls_due_as_on_a_parked_card(self):
        due = moment(hours=1)
        self.write({"op": "set", "collection": "items", "doc_id": "send", "data": note_ask("w2")})
        self.put("w2", "update", state="you", waitingOn="the photographer", due=due, atDue="check")
        self.sends_it()
        card = self.card("w2")
        self.assertEqual((card["state"], card["due"], card["waitingOn"]), ("parked", due, "the photographer"))
        self.restart()
        event = self.woken()
        self.assertEqual((event["due"], event["card"]), (due, "W2 Release"))
        # The session handled it, and asks something: the same date wakes nobody a second time.
        self.write({"op": "set", "collection": "items", "doc_id": "again", "data": note_ask("w2")})
        self.put("w2", "update", state="you", dueHandled=due)
        self.sends_it("again")
        self.assertEqual(self.card("w2")["state"], "idle")
        self.put("w2", "update", state="you")
        self.assertEqual(self.write({"op": "update", "collection": "streams", "doc_id": "w2", "data": {"state": "parked"}})[0], 400)

    def go_on_asks(self):
        return [(item["title"], item["options"], item["status"]) for item in self.on("items", "w2") if item.get("goOn")]

    def test_a_park_left_early_is_over_and_its_date_never_comes_back(self):
        park = {"state": "parked", "waitingOn": "the photographer", "atDue": "ask", "parkedBy": "you"}
        for on_the_way in (["running"], ["idle"], ["you", "running"], ["you", "idle"]):
            due = (datetime.now(timezone.utc) + timedelta(seconds=1.2)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            self.put("w2", "update", due=due, dueHandled=None, **park)
            for state in on_the_way:
                self.put("w2", "update", state=state)
            card = self.card("w2")
            self.assertEqual([name for name in ("waitingOn", "due", "atDue", "dueHandled", "parkedBy") if name in card], [], on_the_way)
            self.assertTrue(wait_until(lambda: due < moment(), 5))
            self.write({"op": "set", "collection": "items", "doc_id": "send", "data": note_ask("w2")})
            self.put("w2", "update", state="you")
            self.sends_it()
            self.assertEqual(self.card("w2")["state"], "idle", on_the_way)

    def test_a_card_from_before_with_a_date_it_left_behind_forgets_it_at_its_next_ask(self):
        old = {"no": 2, "title": "Release", "state": "running", "waitingOn": "the photographer", "due": moment(days=2), "atDue": "ask"}
        self.assertEqual(self.call("POST", "/api/write", {"restore": True, "writes": [{"op": "set", "collection": "streams", "doc_id": "w2", "data": old}]})[0], 200)
        self.write({"op": "set", "collection": "items", "doc_id": "send", "data": note_ask("w2")})
        self.put("w2", "update", state="you")
        self.sends_it()
        self.assertEqual(self.card("w2")["state"], "idle")

    def test_a_recurring_card_keeps_the_date_its_next_run_is_counted_from(self):
        due = (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.put("rec", no=5, title="Daily", state="parked", waitingOn="the next run", due=due, atDue="check", repeat={"every": "daily", "at": "09:00", "tz": "UTC"})
        self.put("rec", "update", state="running")
        self.assertEqual(self.card("rec")["due"], due)

    def blocked_by_the_person(self):
        self.assertEqual(self.call("POST", "/api/team/blockedby", {"card": "w2", "on": "w1"})[0], 200)
        self.write({"op": "set", "collection": "items", "doc_id": "send", "data": note_ask("w2")})
        self.put("w2", "update", state="you")

    def test_a_card_the_person_blocked_asks_them(self):
        self.blocked_by_the_person()
        self.ok("finish", "w1", "--text", "Built")
        self.put("w1", "update", state="done")
        self.sends_it()
        self.assertEqual((self.card("w2")["state"], self.go_on_asks()), ("you", [("W1 is finished. Go on with this card?", ["Go on", "Not now"], "open")]))
        ask = next(doc["id"] for doc in self.call("GET", "/api/docs/items")[1]["docs"] if doc["data"].get("goOn"))
        self.assertEqual(self.call("POST", "/api/write", {"writes": [{"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "answered", "choice": "Go on"}}]})[0], 403)
        self.assertEqual(self.call("POST", "/api/write", {"page": True, "writes": [{"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "answered", "choice": "Go on", "repliedAt": moment()}}]})[0], 200)
        event = self.woken()
        self.assertEqual((event["choice"], event["unblocked"], event["by"]), ("Go on", True, "W1 Build"))

    def test_the_persons_not_now_leaves_it_idle_and_a_finish_they_have_not_read_leaves_it_blocked(self):
        self.blocked_by_the_person()
        self.ok("finish", "w1", "--text", "Built")
        self.sends_it()
        self.assertEqual((self.card("w2")["state"], self.go_on_asks()), ("blocked", []))
        self.write({"op": "set", "collection": "items", "doc_id": "send", "data": note_ask("w2")})
        self.put("w2", "update", state="you")
        self.put("w1", "update", state="done")
        self.sends_it()
        ask = next(doc["id"] for doc in self.call("GET", "/api/docs/items")[1]["docs"] if doc["data"].get("goOn"))
        self.assertEqual(self.call("POST", "/api/write", {"page": True, "writes": [{"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "answered", "choice": "Not now", "repliedAt": moment()}}]})[0], 200)
        self.assertEqual((self.card("w2")["state"], self.item(ask)["status"]), ("idle", "closed"))

    def test_keep_waiting_on_the_ask_that_told_of_the_end_asks_nothing_more(self):
        self.assertEqual(self.call("POST", "/api/team/blockedby", {"card": "w2", "on": "w1"})[0], 200)
        self.put("w1", "update", state="done")
        self.assertEqual(self.item("unblock-w2")["options"], ["Unblock", "Keep waiting"])
        self.assertEqual(self.call("POST", "/api/team/done", {"card": "w2"})[0], 200)
        self.assertEqual((self.card("w2")["state"], self.go_on_asks()), ("blocked", []))

    def test_a_blocker_that_was_deleted_leaves_a_question_not_silence(self):
        for block in (lambda: self.with_the_person("w1"), self.blocked_by_the_person):
            self.put("w1", no=1, title="Build", state="running", owner="beta")
            self.put("w2", no=2, title="Release", state="running")
            block()
            self.ok("finish", "w1", "--text", "Built")
            for doc in self.call("GET", "/api/docs/items")[1]["docs"]:
                if doc["data"]["stream"] == "w1" or doc["data"].get("goOn"):
                    self.write({"op": "delete", "collection": "items", "doc_id": doc["id"]})
            self.assertEqual(self.write({"op": "delete", "collection": "streams", "doc_id": "w1"})[0], 200)
            self.sends_it()
            self.assertEqual((self.card("w2")["state"], self.go_on_asks()), ("you", [("The card it waited for is gone. Go on with this card?", ["Go on", "Not now"], "open")]))
            self.assertIn(("claude", "ask", "The card it waited for is gone. Go on with this card?"), self.said("w2"))

    def test_nobody_parks_a_card_on_a_past_date_of_their_own(self):
        for before in ({"state": "running"}, {"state": "you"}, {"state": "you", "due": moment(hours=2)}):
            self.put("w2", no=2, title="Release", **before)
            status, answer = self.write({"op": "update", "collection": "streams", "doc_id": "w2", "data": {"state": "parked", "waitingOn": "a run", "due": moment(hours=1), "atDue": "check"}})
            self.assertEqual((status, "in the future" in answer["error"]), (400, True), before)


class DrivenWaitOverTest(test_driver_0420.DriverTest):
    """The same on a card of a session the board runs (a stand-in for Bob): each turn costs, so it asks the person."""

    def test_it_asks_and_go_on_starts_one_turn(self):
        self.put("streams", "card", "update", state="running")
        self.assertEqual(self.call("POST", "/api/block", {"card": "card", "by": "other"})[0], 200)
        self.put("items", "send", **note_ask("card"))
        self.put("streams", "card", "update", state="you")
        self.assertEqual(self.call("POST", "/api/finish", {"card": "other", "text": "Ready"})[0], 200)
        key = self.call("GET", "/api/team")[1].get("link", {}).get("key", "")
        status, answer = self.call("POST", "/api/team/send-item", {"item": "send", "how": "self", "to": [], "inTeam": key})
        self.assertEqual(status, 200, answer)
        (ask, item), = [(doc["id"], doc["data"]) for doc in self.store.listing("items") if doc["data"].get("goOn")]
        self.assertEqual((self.state(), item["title"], item["options"], item["status"]), ("you", "W2 is finished. Go on with this card?", ["Go on", "Not now"], "open"))
        self.stays(lambda: not self.log("prompt"))
        self.plan([{"say": "Going on."}])
        status, answer = self.call("POST", "/api/write", {"page": True, "writes": [{"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "answered", "choice": "Go on", "repliedAt": test_driver_0420.after(0)}}]})
        self.assertEqual(status, 200, answer)
        self.closed(ask)
        self.assertEqual((len(self.log("prompt")), self.state()), (1, "idle"))


if __name__ == "__main__":
    unittest.main()
