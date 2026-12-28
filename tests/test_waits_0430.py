"""Tests of cards that wait and cards that finish (river-board 0.43.0), on a real server with board.py and a real waiter:
board.py block, unblock, finish and reopen, who may set a card to done, and the checks of idle and running cards.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_waits_0430.py
"""

import json
import subprocess
import sys

import test_driver_0420
from test_board import CLI, BoardTest, wait_until, wake_lines

import board


class WaitsTest(BoardTest):
    def setUp(self):
        super().setUp()
        self.start_server()
        self.put("w1", no=1, title="Build", state="running", owner="beta")
        self.put("w2", no=2, title="Release", state="running")

    def put(self, card_id, op="set", **data):
        status, answer = self.write({"op": op, "collection": "streams", "doc_id": card_id, "data": data})
        self.assertEqual(status, 200, answer)

    def ask(self, item_id, stream, **data):
        status, answer = self.write({"op": "set", "collection": "items", "doc_id": item_id, "data": dict({"stream": stream, "kind": "action", "askedBy": "claude", "title": "Commit it", "status": "open"}, **data)})
        self.assertEqual(status, 200, answer)

    def card(self, card_id):
        return self.call("GET", "/api/docs/streams/" + card_id)[1]["data"]

    def item(self, item_id):
        return self.call("GET", "/api/docs/items/" + item_id)[1]["data"]

    def on(self, collection, card_id):
        return [doc["data"] for doc in self.call("GET", "/api/docs/" + collection)[1]["docs"] if doc["data"].get("stream") == card_id]

    def said(self, card_id):
        return [(line["who"], line["kind"], line["text"]) for line in sorted(self.on("talk", card_id), key=lambda line: line["at"])]

    def ok(self, *args):
        result = self.cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.splitlines()[0])

    def refused(self, *args):
        result = self.cli(*args)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result.stderr

    def waiter(self, session):
        process = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", session], stdout=subprocess.PIPE, text=True)
        self.processes.append(process)
        self.assertTrue(wait_until(lambda: session in self.call("GET", "/api/ping")[1]["sessions"], 10))
        return process


class BlockTest(WaitsTest):
    def test_a_card_blocked_by_a_card_goes_on_when_that_card_is_finished(self):
        self.assertEqual(self.ok("block", "W2", "--by", "w1", "--note", "Needs the build"), {"card": "w2", "blocked": "Waiting on W1. Needs the build"})
        card = self.card("w2")
        self.assertEqual((card["state"], card["blockedBy"]), ("blocked", {"by": "session", "card": "w1", "label": "W1", "title": "Build"}))
        home, beta = self.waiter("home"), self.waiter("beta")
        self.ok("finish", "w1", "--text", "Built, 12 tests OK")  # the work is done: Read is only the person's receipt
        lines = wake_lines(home.communicate(timeout=15)[0])
        woke = json.loads(lines[1])
        self.assertEqual((lines[0], woke["unblocked"], woke["card"], woke["by"], woke["title"]), ("1 blocked card goes on. echoReplies: off.", True, "W2 Release", "W1 Build", "W1 is finished: Build"))
        self.assertIsNone(beta.poll())
        card = self.card("w2")
        self.assertEqual((card["state"], card.get("blocked"), card.get("blockedBy")), ("running", None, None))
        self.assertEqual(self.said("w2")[-1], ("claude", "resume", "W1 is finished, so this card goes on."))
        # The person's Read later moves nothing here.
        finished = next(item for item in self.on("items", "w1"))
        self.assertEqual(self.write({"op": "update", "collection": "items", "doc_id": json.loads(self.cli("query", "items", "stream=w1").stdout)["id"], "data": {"status": "answered", "choice": "Read"}})[0], 200)
        self.assertEqual((finished["title"], self.card("w1")["state"], len(self.on("items", "w2"))), ("Finished: Built, 12 tests OK", "done", 1))
        self.assertIsNone(beta.poll())  # Read wakes no session

    def test_a_card_blocked_by_an_ask_goes_on_when_the_ask_closes_with_what_the_person_answered(self):
        self.ask("commit", "w1", options=["Done", "Later"])
        self.assertEqual(self.ok("block", "w2", "--by", "w1-a1")["blocked"], "Waiting on W1-A1")
        self.write({"op": "update", "collection": "items", "doc_id": "commit", "data": {"status": "answered", "choice": "Done", "reply": "as 63f0ffc", "repliedAt": "2026-12-22T10:00:00Z"}})
        self.assertEqual(self.card("w2")["state"], "blocked")  # an answer not handled yet is not the end of the ask
        home = self.waiter("home")
        self.write({"op": "update", "collection": "items", "doc_id": "commit", "data": {"status": "closed"}})
        woke = json.loads(wake_lines(home.communicate(timeout=15)[0])[1])
        self.assertEqual((woke["unblocked"], woke["by"], woke["choice"], woke["reply"]), (True, "W1-A1 Commit it", "Done", "as 63f0ffc"))
        self.assertEqual(self.card("w2")["state"], "running")

    def test_what_a_block_refuses(self):
        self.put("w3", no=3, title="Third", state="idle")
        self.put("w4", no=4, title="Shut", state="done")
        self.put("rec", no=5, title="Daily", state="idle", repeat={"every": "daily", "at": "09:00", "tz": "UTC"})
        self.ask("closed", "w1", status="closed")
        self.ok("block", "w2", "--by", "W1")
        self.ok("block", "w1", "--by", "w3")
        for args, why in [(("w3", "--by", "W2"), "W2 waits on W3 already"), (("w3", "--by", "w3"), "cannot be blocked by itself"), (("w3", "--by", "w4"), "W4 is finished already"),
                          (("w3", "--by", "W1-A1"), "W1-A1 is closed already"), (("w3", "--by", "W99"), "no card W99"), (("w3", "--by", "W1-A9"), "no ask W1-A9"),
                          (("rec", "--by", "w1"), "a recurring card"), (("w4", "--by", "w1"), "archived or done")]:
            self.assertIn(why, self.refused("block", *args), args)
        self.ask("open", "w3")
        self.assertIn("W3 has an open ask (W3-A1)", self.refused("block", "w3", "--by", "w1"))
        self.assertEqual(self.card("w3")["state"], "idle")

    def test_a_block_of_the_person_stays_theirs_and_asks_at_done(self):
        self.put("w3", no=3, title="Theirs", state="idle")
        self.assertEqual(self.call("POST", "/api/team/blockedby", {"card": "w3", "on": "w1"})[0], 200)
        self.assertIn("the person blocked W3", self.refused("unblock", "w3"))
        self.assertIn("only they change that", self.refused("block", "w3", "--by", "w2"))
        self.ok("finish", "w1", "--text", "Built")
        self.assertEqual(self.card("w3")["state"], "blocked")
        self.put("w1", "update", state="done")
        self.assertEqual((self.card("w3")["state"], self.item("unblock-w3")["title"], self.item("unblock-w3")["options"]), ("you", "W1 is done", ["Unblock", "Keep waiting"]))

    def test_unblock_leaves_the_card_idle_and_a_card_that_moves_on_drops_the_block(self):
        self.ok("block", "w2", "--by", "w1")
        self.assertEqual(self.ok("unblock", "w2"), {"card": "w2", "state": "idle"})
        self.assertIn("W2 is not blocked", self.refused("unblock", "w2"))
        self.ok("block", "w2", "--by", "w1")
        self.put("w2", "update", state="you")
        self.assertEqual(self.card("w2")["blockedBy"]["card"], "w1")  # it asks something, and goes back to the wait after (test_members_0591)
        self.ok("finish", "w1", "--text", "Built")
        self.assertEqual((self.card("w2")["state"], self.on("items", "w2")), ("you", []))
        self.put("w3", no=3, title="Later", state="idle")
        self.put("w5", no=5, title="Next", state="running")
        for moved in ("running", "idle", "done"):
            self.put("w5", "update", state="idle")
            self.ok("block", "w5", "--by", "w3")
            self.put("w5", "update", state=moved)
            self.assertIsNone(self.card("w5").get("blockedBy"), moved)

    def test_opened_again_before_the_waiting_card_started_it_is_blocked_again(self):
        self.ok("block", "w2", "--by", "w1", "--note", "Needs the build")
        self.ok("finish", "w1", "--text", "Built")
        self.put("w1", "update", state="done")
        self.assertEqual(self.card("w2")["state"], "running")
        self.assertEqual(self.call("POST", "/api/reopen", {"card": "w1"})[0], 200)
        card = self.card("w2")
        self.assertEqual((card["state"], card["blocked"], card["blockedBy"]["card"]), ("blocked", "Waiting on W1. Needs the build", "w1"))
        self.assertEqual([(item["kind"], item["status"]) for item in self.on("items", "w2")], [("unblocked", "closed")])
        # And it goes on again with the next finish.
        self.ok("finish", "w1", "--text", "Built for good")
        self.assertEqual(self.card("w2")["state"], "running")

    def test_opened_again_after_the_waiting_card_started_it_keeps_running_and_says_so(self):
        self.ok("block", "w2", "--by", "w1")
        self.ok("finish", "w1", "--text", "Built")
        event = json.loads(self.cli("query", "items", "stream=w2").stdout)
        self.write({"op": "update", "collection": "items", "doc_id": event["id"], "data": {"seenAt": board.iso(board.utc_now().replace(year=2099))}})
        self.put("w1", "update", state="running")  # taken up again before the person read it
        self.assertEqual([(item["status"], item["answer"]) for item in self.on("items", "w1")], [("closed", "The card was taken up again.")])
        self.assertEqual(self.card("w2")["state"], "running")
        self.assertEqual(self.said("w2")[-1][2], "W1, which this card waited on, was opened again. This card goes on.")


    def test_an_ask_that_nobody_will_answer_any_more_ends_the_wait(self):
        self.ask("q", "w1")
        self.ok("block", "w2", "--by", "W1-A1")
        home = self.waiter("home")
        self.assertEqual(self.cli("update", "streams", "w1", "--data", '{"state": "done"}', "--person-said-so").returncode, 0)
        woke = json.loads(wake_lines(home.communicate(timeout=15)[0])[1])
        self.assertEqual((woke["unblocked"], woke["title"]), (True, "W1-A1 got no answer, and its card is done: Commit it"))
        self.assertEqual((self.card("w2")["state"], [item["kind"] for item in self.on("items", "w2")]), ("running", ["unblocked"]))  # no Unblock of the person's

    def test_no_two_cards_wait_on_each_other(self):
        self.ok("block", "w2", "--by", "w1")
        self.assertIn("neither would ever go on", self.call("POST", "/api/team/blockedby", {"card": "w1", "on": "w2"})[1]["error"])
        self.ok("finish", "w1", "--text", "Built")
        # W2 went on, and its session has not read so: opening W1 again would block it again.
        self.assertIn("W2 waits on W1 already", self.refused("block", "w1", "--by", "w2"))
        self.assertIn("neither would ever go on", self.call("POST", "/api/team/blockedby", {"card": "w1", "on": "w2"})[1]["error"])
        self.assertEqual((self.card("w1")["state"], self.card("w2")["state"]), ("you", "running"))
        # Written by hand past both: W2 is not blocked again.
        self.put("w1", "update", state="blocked", blocked="Waiting on W2", blockedBy={"by": "session", "card": "w2", "label": "W2", "title": "Release"})
        self.assertEqual((self.card("w1")["state"], self.card("w2")["state"]), ("blocked", "running"))

    def test_a_recurring_card_is_never_finished_so_none_waits_on_it(self):
        self.put("rec", no=5, title="Daily", state="idle", repeat={"every": "daily", "at": "09:00", "tz": "UTC"})
        self.assertIn("runs on a schedule and is never finished", self.refused("block", "w2", "--by", "W5"))
        self.assertEqual(self.call("POST", "/api/team/blockedby", {"card": "w2", "on": "rec"})[0], 409)
        self.ask("ok", "rec")
        self.assertEqual(self.ok("block", "w2", "--by", "W5-A1")["blocked"], "Waiting on W5-A1")

    def test_check_names_a_wait_that_ended_while_the_card_was_archived(self):
        self.ok("block", "w2", "--by", "w1")
        self.put("w2", "update", archived=True)
        self.put("w1", "update", state="done")
        self.assertEqual((self.card("w2")["archived"], self.on("items", "w2")), (True, []))  # no Unblock: that is for a block of the person's
        self.put("w2", "update", archived=False)
        self.assertIn("W2 Release waits on W1, which is finished already: unblock it", self.cli("check").stdout)


class FinishTest(WaitsTest):
    def test_only_the_person_sets_a_card_to_done(self):
        before = self.card("w2")
        for args in (["update", "streams", "w2", "--data", '{"state": "done", "news": "x"}'], ["set", "streams", "new", "--data", '{"title": "Born done", "state": "done"}']):
            said = self.refused(*args)
            self.assertIn("python3 \"" + str(CLI.resolve()) + "\" finish " + args[2] + " --text", said)  # whole: an older board.py lacks the command
            self.assertIn("--person-said-so", said)
        batch = self.project / "batch.json"
        batch.write_text(json.dumps([{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"title": "Renamed"}}, {"op": "update", "collection": "streams", "doc_id": "w2", "data": {"state": "done"}}]))
        self.assertIn("(403)", self.refused("batch", str(batch)))
        self.assertEqual((self.card("w2"), self.card("w1")["title"]), (before, "Build"))
        self.assertEqual(self.call("POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w2", "data": {"state": "done"}}]})[0], 403)  # an older board.py
        self.ok("finish", "w2", "--text", "Released")
        self.ok("batch", str(batch), "--person-said-so")
        self.assertEqual((self.card("w2")["state"], [item["status"] for item in self.on("items", "w2")]), ("done", ["closed"]))  # with nothing left to read
        self.assertEqual(self.cli("update", "streams", "w2", "--data", '{"state": "done", "archived": true}').returncode, 0)  # done already

    def test_a_result_card_answered_with_seen_is_finished_by_its_session(self):
        self.put("r1", no=2, sub=1, parent="w2", title="Run", state="you")
        self.ask("seen", "r1", runFindings=True, options=["Seen"], status="answered", choice="Seen", reply="but look at B")
        self.assertIn("(403)", self.refused("update", "streams", "r1", "--data", '{"state": "done"}'))  # words make it a reply
        self.write({"op": "update", "collection": "items", "doc_id": "seen", "data": {"status": "closed", "reply": ""}})
        self.assertEqual(self.cli("update", "streams", "r1", "--data", '{"state": "done", "archived": true}').returncode, 0)

    def test_finish_waits_for_read_and_a_second_one_replaces_it(self):
        self.put("w2", "update", state="parked", waitingOn="a run", due="2099-01-01T09:00:00Z", atDue="check")
        answer = self.ok("finish", "W2", "--text", "  Released,\n  all green ")
        self.assertEqual((answer["ask"], answer["state"]), ("W2-A1", "you"))
        card, ask = self.card("w2"), self.item(answer["item"])
        self.assertEqual((card["state"], card.get("due"), card.get("waitingOn"), card["news"]), ("you", None, None, "Finished: Released, all green"))
        self.assertEqual((ask["title"], ask["options"], ask["finish"]), ("Finished: Released, all green", ["Read"], True))
        self.assertEqual(self.ok("finish", "w2", "--text", "Released twice")["item"], answer["item"])
        self.assertEqual([item["title"] for item in self.on("items", "w2")], ["Finished: Released twice"])
        self.assertNotIn("without a resume line", self.cli("check").stdout)
        self.assertEqual(self.cli("push-text", answer["item"]).stdout, "")  # no ask to push
        self.write({"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushKinds": {"done": True}}})
        self.assertEqual(self.cli("push-text", "--card", "w2").stdout.strip(), "W2 done: Release")

        home = self.waiter("home")
        self.write({"op": "update", "collection": "items", "doc_id": answer["item"], "data": {"status": "answered", "choice": "Read", "repliedAt": "2026-12-22T10:00:00Z"}})
        card = self.card("w2")
        self.assertEqual((card["state"], bool(card["readAt"]), self.item(answer["item"])["status"]), ("done", True, "closed"))
        self.assertFalse(wait_until(lambda: home.poll() is not None, 1.5))
        self.assertIn("W2 is done already", self.refused("finish", "w2", "--text", "Again"))

    def test_finish_refuses_a_card_with_something_open(self):
        self.ask("q", "w2", title="Which one?")
        self.assertIn("(W2-A1): close them first", self.refused("finish", "w2", "--text", "Done"))
        self.write({"op": "update", "collection": "items", "doc_id": "q", "data": {"status": "closed"}})
        self.write({"op": "set", "collection": "items", "doc_id": "note", "data": {"stream": "w2", "kind": "question", "askedBy": "you", "title": "Wait", "status": "answered"}})
        self.assertIn("(W2-Q2): close them first", self.refused("finish", "w2", "--text", "Done"))
        self.put("rec", no=5, title="Daily", state="idle", repeat={"every": "daily", "at": "09:00", "tz": "UTC"})
        self.assertIn("a recurring card", self.refused("finish", "rec", "--text", "Done"))
        self.assertIn("1 to 300 characters", self.refused("finish", "w1", "--text", "x" * 301))

    def test_open_again_wakes_only_with_a_text(self):
        self.put("w2", "update", state="done", archived=True)
        home = self.waiter("home")
        self.assertEqual(self.call("POST", "/api/reopen", {"card": "w2"}), (200, {"card": "w2", "state": "idle", "woke": False}))
        card = self.card("w2")
        self.assertEqual((card["state"], card["archived"], self.said("w2")[-1]), ("idle", False, ("you", "click", "Opened again.")))
        self.assertFalse(wait_until(lambda: home.poll() is not None, 1.5))
        self.assertEqual(self.call("POST", "/api/reopen", {"card": "w2"})[0], 409)
        self.put("w2", "update", state="done")
        self.assertEqual(self.call("POST", "/api/reopen", {"card": "w2", "text": " One case is missing "})[1]["woke"], True)
        woke = json.loads(wake_lines(home.communicate(timeout=15)[0])[1])
        self.assertEqual((woke["askedBy"], woke["reply"]), ("you", "One case is missing"))
        self.assertIn(("you", "note", "One case is missing"), self.said("w2"))
        self.put("w1", "update", state="done")
        self.assertEqual(self.ok("reopen", "w1")["state"], "idle")
        self.assertEqual(self.said("w1")[-1], ("claude", "update", "Opened again, as you asked."))


    def test_words_on_a_finished_ask_are_kept_until_the_session_closes_them(self):
        ask = self.ok("finish", "w2", "--text", "Released")["item"]
        words = {"status": "answered", "choice": "", "reply": "And the docs?", "repliedAt": "2026-12-22T10:00:00Z"}  # the phone page has a box there
        self.write({"op": "update", "collection": "items", "doc_id": ask, "data": words})
        self.assertIn("(W2-A1): close them first", self.refused("finish", "w2", "--text", "Released again"))
        self.put("w2", "update", state="running")
        self.assertEqual((self.item(ask)["status"], self.item(ask)["reply"]), ("answered", "And the docs?"))
        self.assertIn("1 answered (W2-A1)", self.cli("status").stdout)
        self.write({"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "closed"}})
        self.assertNotEqual(self.ok("finish", "w2", "--text", "Released, with the docs")["item"], ask)

    def test_read_with_another_ask_open_leaves_the_card_with_the_person(self):
        self.put("w3", no=3, title="Third", state="running")
        self.ok("block", "w3", "--by", "w2")
        ask = self.ok("finish", "w2", "--text", "Released")["item"]
        self.ask("late", "w2", title="Which mirror?")
        self.write({"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "answered", "choice": "Read"}})
        self.assertEqual((self.card("w2")["state"], self.item(ask)["status"], self.item("late")["status"]), ("you", "closed", "open"))
        self.assertEqual((self.card("w3")["state"], len(self.on("items", "w3"))), ("running", 1))  # Read is no reopening

    def test_a_session_cannot_press_read(self):
        ask = self.ok("finish", "w2", "--text", "Released")["item"]
        self.assertIn("only the person answers this ask", self.refused("update", "items", ask, "--data", '{"status": "answered", "choice": "Read"}'))
        self.assertEqual((self.card("w2")["state"], self.item(ask)["status"]), ("you", "open"))
        self.assertEqual(self.cli("update", "items", ask, "--data", '{"status": "closed"}').returncode, 0)


class DrivenTest(test_driver_0420.DriverTest):
    """Cards of a session the board runs (a stand-in for Bob): only the person's own words or press start a turn."""

    def by_session(self, *writes):
        status, answer = self.call("POST", "/api/write", {"writes": list(writes)})
        self.assertEqual(status, 200, answer)

    def by_person(self, item_id, **data):
        status, answer = self.call("POST", "/api/write", {"page": True, "writes": [{"op": "update", "collection": "items", "doc_id": item_id, "data": dict(data, status="answered", repliedAt=test_driver_0420.after(0))}]})
        self.assertEqual(status, 200, answer)

    def go_on_ask(self):
        self.put("streams", "card", "update", state="running")
        self.assertEqual(self.call("POST", "/api/block", {"card": "card", "by": "other", "note": "Needs it"})[0], 200)
        self.assertEqual(self.call("POST", "/api/finish", {"card": "other", "text": "Ready"})[0], 200)
        return next((doc["id"], doc["data"]) for doc in self.store.listing("items") if doc["data"].get("goOn") and doc["data"]["status"] == "open")

    def test_a_card_that_can_go_on_asks_the_person_and_go_on_starts_the_turn(self):
        ask, item = self.go_on_ask()
        self.assertEqual((item["title"], item["options"], self.state()), ("W2 is finished. Go on with this card?", ["Go on", "Not now"], "you"))
        self.stays(lambda: not self.log("prompt"))
        self.assertEqual(self.call("POST", "/api/write", {"writes": [{"op": "update", "collection": "items", "doc_id": ask, "data": {"status": "answered", "choice": "Go on"}}]})[0], 403)
        self.plan([{"say": "Going on."}])
        self.by_person(ask, choice="Go on")
        self.closed(ask)
        self.assertEqual((len(self.log("prompt")), self.state()), (1, "idle"))  # not left running after its turn
        self.assertIn("Go on with this card?", self.log("prompt")[0]["context"])

    def test_not_now_costs_nothing_and_words_are_a_reply(self):
        ask, _ = self.go_on_ask()
        self.by_person(ask, choice="Not now")
        self.assertEqual((self.item(ask)["status"], self.state()), ("closed", "idle"))
        self.stays(lambda: not self.log("prompt"))
        self.call("POST", "/api/reopen", {"card": "other"})
        self.assertEqual(self.state(), "idle")
        self.put("streams", "other", "update", state="running")
        ask, _ = self.go_on_ask()
        self.plan([{"say": "The docs first."}])
        self.by_person(ask, choice="Not now", reply="Do the docs first")
        self.closed(ask)
        self.assertEqual(len(self.log("prompt")), 1)

    def test_a_page_opened_before_the_update_still_speaks_for_the_person(self):
        note = {"stream": "card", "kind": "question", "askedBy": "you", "title": "Do it", "reply": "Do it", "status": "answered", "repliedAt": test_driver_0420.after(0)}
        self.plan([{"say": "Doing it."}])
        status, answer = self.call("POST", "/api/write", {"writes": [{"op": "add", "collection": "items", "data": note}]}, headers={"Origin": "http://127.0.0.1:" + str(self.info["port"])})
        self.assertEqual(status, 200, answer)
        self.closed(answer["results"][0]["id"])
        self.assertEqual(len(self.log("prompt")), 1)

    def test_a_card_bob_blocks_and_frees_in_one_turn_starts_no_second_one(self):
        self.put("streams", "third", title="Third", no=3, state="idle", owner="bob")
        self.plan([{"board": ["block", "card", "--by", "third"]}, {"board": ["finish", "third", "--text", "Ready"]}, {"say": "Both done."}])
        self.closed(self.note("Do the third first"))
        self.stays(lambda: len(self.log("prompt")) == 1)
        self.assertEqual((self.state(), [doc["data"]["status"] for doc in self.store.listing("items") if doc["data"].get("goOn")]), ("you", ["open"]))

    def test_the_question_goes_when_the_other_card_is_opened_again(self):
        ask, _ = self.go_on_ask()
        self.put("streams", "other", "update", state="running")
        card = self.store.get("streams", "card")["data"]
        self.assertEqual((card["state"], card["blocked"], self.item(ask)["status"]), ("blocked", "Waiting on W2. Needs it", "closed"))

    def test_what_a_session_writes_or_moves_starts_no_turn(self):
        self.by_session({"op": "add", "collection": "items", "data": {"stream": "card", "kind": "question", "askedBy": "you", "title": "Do it", "reply": "Do it", "status": "answered", "repliedAt": test_driver_0420.after(0)}})
        self.put("meta", "areas", areas=[{"id": "b", "name": "Bob's", "session": "bob"}])
        self.by_session({"op": "update", "collection": "streams", "doc_id": "other", "data": {"area": "Bob's"}})
        self.assertEqual(self.store.get("streams", "other")["data"]["owner"], "bob")
        self.stays(lambda: not self.log("prompt"))
        # The person's own answer to such an item does.
        self.plan([{"say": "Doing it."}])
        item = next(doc["id"] for doc in self.store.listing("items") if doc["data"].get("title") == "Do it")
        self.by_person(item, reply="Yes, do it")
        self.closed(item)
        self.assertEqual(len(self.log("prompt")), 1)

    def test_the_text_of_a_turn_is_kept_when_bobs_folder_is_not_the_boards(self):
        """The start of the turn comes from the board that runs it: without it the text was dropped once a second had passed
        since Bob's own line, the unsteady test of test_driver_0420."""
        import tempfile
        side = tempfile.mkdtemp(prefix="bob-side-")
        (self.bob / "kept.json").write_text(json.dumps({"sessions": ["conversation-9"]}))
        self.store.note_hook("conversation-9", "prompt", "bob", side, "bob")
        line = self.bob / "line.json"
        line.write_text(json.dumps([{"op": "add", "collection": "talk", "data": {"stream": "card", "who": "claude", "kind": "update", "text": "From its shell.", "at": test_driver_0420.after(0)}}]))
        self.plan([{"board": ["batch", str(line)]}, {"until": "later"}, {"say": "Here."}])
        note = self.note("Where are you?")
        self.assertTrue(wait_until(lambda: self.log("board"), 10))
        self.assertFalse(wait_until(lambda: False, 1.2))
        self.flag("later")
        self.closed(note)
        self.assertEqual([doc["data"]["text"] for doc in self.store.listing("turns")], ["Here."])


class WaitingWordsTest(WaitsTest):
    """What `check` says of an idle or a running card that only waits, by its own words."""

    def named(self, state, **fields):
        cards = [{"id": "w10", "no": 10, "title": "Open", "state": "running"}, {"id": "w11", "no": 11, "title": "Shut", "state": "done"}, {"id": "kid", "no": 7, "sub": 1, "parent": "w7", "state": "running"}]
        card = dict({"id": "w7", "no": 7, "title": "Card", "state": state}, **fields)
        return [line.replace("W7 Card says ", "") for line in board.waiting_words(card, {"streams": cards + [card]})]

    def test_an_idle_card(self):
        waits = lambda on: ["idle but waits on " + on + ": block it (board.py block) or park it."]
        for text, on in [("The merge, then W10-A11.", "W10-A11"), ("The sound with a real note (W10).", "W10"), ("The build, once W11 is on your board.", "\"once W11 is on your board\""),
                         ("Phase 3 after your talk with Avery.", "\"after your talk with Avery\""), ("Look again on 12-28.", "\"12-28\""), ("The smoke at 22:00 UTC.", "\"22:00\"")]:
            self.assertEqual(self.named("idle", next=text), waits(on), text)
        for text in ["Nothing open here.", "Nothing. Reopen when the doc is taken up.", "None", "", None, "Verify live hooks and the tab.", "The steps of W11.", "0.40.0 (W7.1), then 0.41.0.", "Moves W7 along.", "Build 0.12-05 of the lab."]:
            self.assertEqual(self.named("idle", next=text), [], text)

    def test_a_running_card(self):
        waits = ["running but only waits: park it or block it (board.py block)."]
        for fields in [{"running": "The run, until about 16:00"}, {"running": "The acceptance run", "next": "The acceptance result about 16:00 UTC; then tonight's update."}, {"next": "The result at 09:30 UTC."},
                       {"running": "Waiting for Iris"}, {"next": "Your check."}, {"next": "Dora's answer, then the merge."}]:
            self.assertEqual(self.named("running", **fields), waits, fields)
        for fields in [{"running": "Building 0.43.0", "next": "The build and its review; then it goes on your board."}, {"running": "The last full test", "next": "Your check."}, {"running": None, "next": None},
                       {"next": "0.41.0 with the overview changes, then your check."}, {"running": "Fixing the tests until they pass"}]:
            self.assertEqual(self.named("running", **fields), [], fields)

    def test_check_and_a_write_say_so_and_a_block_by_an_archived_card_too(self):
        self.put("w3", no=3, title="Quiet", state="idle", next="Goes on after W1.")
        self.assertIn("W3 Quiet says idle but waits on W1: block it", self.cli("check").stdout)
        self.assertIn("W3 Quiet says idle but waits on W1", self.cli("update", "streams", "w3", "--data", '{"summary": "x"}').stderr)
        self.ok("block", "w3", "--by", "w1")
        self.assertNotIn("W3 Quiet", self.cli("check").stdout)
        self.put("w1", "update", archived=True)
        self.assertIn("W3 Quiet waits on W1, which is archived: unblock it, or block it by something else.", self.cli("check").stdout)
