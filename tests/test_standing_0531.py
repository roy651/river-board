"""Tests of the one place in which each open session stands: connected with a tab, connecting with a line, or not connected and listed by
"Find running sessions" (board_connect.Connect.standing), of the tab of a session that lost its waiter, and of the page's part.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_standing_0531.py

No agent runs here. A sleeping process stands for Claude Code, as in test_connect_0510.py.
"""

import itertools
import json
import os
import signal
import sys
import time
import unittest
import uuid
from unittest import mock

import test_page_0430
import test_team3_page
from test_board import CHROME, SKILL, wait_until
from test_connect_0510 import CONNECT_STUB, ago, offer
from test_layout_0380 import card, probe_in_frame
from test_name_free_0531 import NameBase
from test_sessions import ALPHA_ID, OTHER_ID, THIRD_ID

sys.path.insert(0, str(SKILL))
import board_connect  # noqa: E402
import board_found  # noqa: E402
import board_offers  # noqa: E402
import board_platform  # noqa: E402
import board_server  # noqa: E402

NAME = "web-shop"
PROCESSES = ("runs, with an offer", "runs, known by its waiter", "not known", "ended")
ANSWERS = ("none", "not this one", "connect, not heard since", "connect, listened since", "tab removed")
WAITERS = ("never", "listens", "heard just now", "heard an hour ago")


def possible(process, answer, waiter, removed, taken):
    """Whether the states can come together. `removed`: the tab of the name it listened under was removed."""
    if waiter == "never" and (removed or taken or answer == "connect, listened since"):
        return False
    if waiter == "listens" and (removed or taken or process == "ended" or answer not in ("none", "connect, listened since")):
        return False   # a waiter that is let in ends the other answers
    if removed and answer not in ("tab removed", "not this one"):
        return False   # removing it is the answer, until the next Connect, which begins anew
    return True


def expected(process, answer, waiter, removed, taken):
    if process == "ended":
        return "nowhere"
    if waiter == "listens":
        return "connected"
    if answer == "connect, not heard since":
        return "connecting"
    return "connected" if waiter == "heard just now" and not removed and not taken else "not connected"


class TableTest(NameBase):
    def setUp(self):
        super().setUp()
        self.running, gone = self.session(), self.session()
        gone.kill()
        gone.wait()
        self.pids = {"runs, with an offer": self.running.pid, "runs, known by its waiter": self.running.pid, "not known": self.running.pid, "ended": gone.pid}

    def board_with(self, process, answer, waiter, removed, taken):
        """The server's part in this process, over files that say this."""
        folder = self.project / ".claude" / "board"
        (folder / "connect").mkdir(parents=True, exist_ok=True)
        heard = {"never": None, "listens": ago(seconds=5), "heard just now": ago(seconds=5), "heard an hour ago": ago(hours=1)}[waiter]
        record = {"agent": "claude", "names": {}}
        if heard:
            record["names"][NAME] = dict({"since": ago(hours=2), "heard": heard}, **({"closed": ago(seconds=1)} if removed else {}))
        records, last = {ALPHA_ID: record}, {NAME: ALPHA_ID} if heard else {}
        if taken:
            records[OTHER_ID], last = {"agent": "claude", "names": {NAME: {"since": ago(seconds=2), "heard": ago(seconds=2)}}}, {NAME: OTHER_ID}
        self.set_file("sessions.json", records)
        self.set_file("claude_ids.json", last)
        said = {"none": {}, "not this one": {"answer": "no", "at": ago(seconds=1)}, "tab removed": {"answer": "removed", "name": NAME, "at": ago(seconds=1)},
                "connect, not heard since": {"answer": "connect", "name": NAME, "at": ago(seconds=1)}, "connect, listened since": {"answer": "connect", "name": NAME, "at": ago(hours=2)}}[answer]
        self.set_file("connect/answers.json", {ALPHA_ID: said})
        board_offers.withdraw(self.project, ALPHA_ID)
        store = board_server.Store(folder / "data", self.project / ".claude" / "board.json")
        store.connect = board_connect.Connect(store, self.project)
        if waiter == "listens":
            store.waiter_ids[NAME] = ALPHA_ID
        if process == "runs, known by its waiter":
            store.records[ALPHA_ID]["process"] = [self.running.pid, board_platform.started(self.running.pid)]
        if process in ("runs, with an offer", "ended"):
            board_offers.write_json(board_offers.path_of(self.project, ALPHA_ID), {"sid": ALPHA_ID, "agent": "claude", "title": "", "folder": str(self.project.resolve()), "at": ago(minutes=30),
                                                                                  "pid": self.pids[process], "waker": self.pids[process]})
        return store.connect

    def finds(self, connect, process):
        connect.found = {ALPHA_ID: board_found.place({"sid": ALPHA_ID, "agent": "claude", "folder": str(self.project), "name": "", "at": ago(minutes=30), "doing": "idle", "pid": self.pids[process]}, self.project)}
        return {row["sid"]: row for row in connect.view()}.get(ALPHA_ID)

    def test_each_session_stands_in_exactly_one_place(self):
        seen = {}
        for state in itertools.product(PROCESSES, ANSWERS, WAITERS, (False, True), (False, True)):
            if not possible(*state):
                continue
            process, answer, waiter, removed, taken = state
            with self.subTest(process=process, answer=answer, waiter=waiter, removed=removed, taken=taken):
                connect = self.board_with(*state)
                itself = {row["sid"]: row for row in connect.view()}.get(ALPHA_ID)   # without a press on Find
                found = self.finds(connect, process)
                places = (["connected"] if NAME in connect.connected_names() and connect.store.claude_ids.get(NAME) == ALPHA_ID else []) \
                    + (["connecting"] if found and found["state"] in ("connecting", "late") else []) + (["not connected"] if found and found["state"] == "new" else [])
                wanted = expected(*state)
                self.assertEqual(places, [] if wanted == "nowhere" else [wanted])
                seen[wanted] = seen.get(wanted, 0) + 1
                if wanted != "not connected":
                    continue
                keeps_tab = waiter != "never" and not removed and not taken
                self.assertEqual(found["tab"], NAME if keeps_tab else "")
                self.assertEqual(found["reached"], process == "runs, with an offer")
                self.assertTrue(found["reached"] or found["type"], "neither Connect nor what to type")
                if process == "runs, with an offer":
                    shown = "its tab" if itself and itself["tab"] else "a line" if itself else "Find alone"
                    self.assertEqual(shown, "its tab" if keeps_tab else "a line" if answer in ("none", "connect, listened since") else "Find alone")
                if (keeps_tab or answer == "tab removed") and not taken:
                    self.assertEqual(found["name"], NAME)   # its last name, while that is free
        self.assertEqual(set(seen), {"connected", "connecting", "not connected", "nowhere"})
        self.assertGreater(sum(seen.values()), 40)


    def test_a_connect_in_the_second_in_which_the_removed_waiter_left_is_a_new_one(self):
        connect = self.board_with("runs, with an offer", "tab removed", "heard just now", True, False)
        now = ago(seconds=0)
        connect.store.records[ALPHA_ID]["names"][NAME]["heard"] = now
        with mock.patch.object(board_offers, "now_iso", lambda: now):
            connect.press({"page": True, "sid": ALPHA_ID, "answer": "connect", "name": NAME})
        self.assertEqual([row["state"] for row in connect.view()], ["connecting"])
        self.assertEqual(connect.connected_names(), [])

    def test_a_connected_session_has_its_tab_without_a_card_also_after_a_restore_of_older_tabs(self):
        for waiter, tabs in (("heard just now", [NAME]), ("heard an hour ago", [])):
            store = self.board_with("runs, with an offer", "connect, listened since", waiter, False, False).store
            store.write([{"op": "set", "collection": "meta", "doc_id": "tabs", "data": {"sessions": []}}], restore=True)
            self.assertEqual(store.tabs(), tabs)


class FlowTest(NameBase):
    def lost(self, name=NAME, sid=ALPHA_ID):
        """The conversation was heard under the name five minutes ago. The server is started again over that."""
        self.processes[0].terminate()
        self.processes[0].wait()
        records = self.records()
        records[sid]["names"][name].update(heard=ago(minutes=5), since=ago(minutes=9))
        self.set_file("sessions.json", records)
        answers = board_offers.answers(self.project)
        answers[sid] = dict(answers.get(sid) or {}, at=ago(minutes=9))
        self.set_file("connect/answers.json", answers)
        self.start_server()

    def tabs(self):
        return json.loads((self.project / ".claude" / "board" / "data" / "meta" / "tabs.json").read_text())["data"]["sessions"]

    def test_the_flow_as_it_happened(self):
        """The order and the gaps of the report: the second session's first waiter 10 seconds after its Connect, and a third session at once."""
        self.start_server()
        first, hook = self.works_as("private")
        self.close_tab("private")                # its waiter was between two connections
        self.ends(first, hook, True)
        row = self.new_session()
        self.assertEqual(self.press(OTHER_ID, name="private")[0], 200)
        second = self.claude
        self.assertEqual(self.rows()[OTHER_ID]["state"], "connecting")
        time.sleep(10)
        events, waiter = self.waiter_stream("private", OTHER_ID)
        self.assertFalse(wait_until(lambda: any(name == "tabclosed" for name, _ in events), 1))
        self.assertEqual((self.tabs(), self.rows()), (["private"], {}))
        second.kill()
        second.wait()
        self.close(waiter, "private")            # its waiter ends with it
        self.lists((THIRD_ID, self.project, {}))
        self.waits(THIRD_ID, self.waker(THIRD_ID))
        self.assertEqual(set(self.find()), {THIRD_ID})
        self.assertEqual(self.press(THIRD_ID, name="private")[0], 200)
        self.assertEqual(self.waiter_gets("private", THIRD_ID), "event: presence")
        self.assertTrue(row["reached"])

    def test_the_same_with_a_server_that_starts_again_at_each_point(self):
        """The person's order: connected, its tab removed, closed, a new one, Connect, its waiter, closed with its tab, a third one."""
        self.start_server()
        for point in range(8):
            with self.subTest(restart_after=point):
                name, steps = "private " + str(point), itertools.count()
                first, second, third = (str(uuid.uuid4()) for _ in range(3))

                def step():
                    if next(steps) == point:
                        server = next(process for process in self.processes if process.pid == self.info["pid"])
                        server.terminate()
                        server.wait()
                        self.start_server()
                claude, hook = self.works_as(name, first)
                step()
                self.close_tab(name)
                step()
                self.ends(claude, hook, point % 2 == 0)
                step()
                self.new_session(second)
                step()
                self.assertEqual(self.press(second, name=name)[0], 200)
                step()
                self.assertEqual(self.waiter_gets(name, first), 409)
                self.assertEqual(self.waiter_gets(name, second), "event: presence")
                self.assertIn(name, self.tabs())
                step()
                self.claude.kill()
                self.claude.wait()
                step()
                self.new_session(third)
                step()
                self.assertEqual(self.press(third, name=name)[0], 200)
                self.assertEqual(self.waiter_gets(name, third), "event: presence")
                self.claude.kill()
                self.claude.wait()

    def test_not_this_one_takes_a_press_back(self):
        self.start_server()
        claude, hook = self.works_as(NAME)
        hook.kill()   # so that it does not hear of the press before it is taken back
        hook.wait()
        self.lost()
        self.assertEqual(self.press(name=NAME)[0], 200)
        self.assertEqual([(row["tab"], row["state"]) for row in self.rows().values()], [("", "connecting")])
        self.assertEqual(self.press(answer="no")[0], 200)
        self.assertEqual([(row["tab"], row["state"]) for row in self.rows().values()], [(NAME, "new")])
        # A new one that was never connected: its line goes, Find lists it, and its hook waits on.
        row = self.new_session()
        hook = self.processes[-1]
        os.kill(hook.pid, signal.SIGSTOP)
        self.press(OTHER_ID, name="docs")
        self.press(OTHER_ID, answer="no")
        os.kill(hook.pid, signal.SIGCONT)
        self.assertEqual((row["state"], OTHER_ID in self.rows()), ("new", False))
        self.lists((OTHER_ID, self.project, {"pid": self.claude.pid}))
        self.assertEqual((self.find()[OTHER_ID]["name"], self.rows()[OTHER_ID]["reached"]), ("docs", True))
        self.assertEqual(self.press(OTHER_ID, name="docs")[0], 200)
        self.assertEqual(self.said(hook)[0], 2)

    def test_a_session_whose_tab_was_removed_is_found_and_connected_without_a_restart(self):
        self.start_server()
        claude, hook = self.works_as(NAME)
        self.lists((ALPHA_ID, self.project, {"pid": claude.pid}))
        time.sleep(1.1)   # the hook knows a press by its second
        self.close_tab(NAME)
        self.assertEqual((self.tabs(), self.rows()), ([], {}))
        row = self.find()[ALPHA_ID]
        self.assertEqual((row["state"], row["name"], row["reached"], row["found"], row["tab"]), ("new", NAME, True, True, ""))
        self.assertIsNone(hook.poll(), "its hook ended with the tab")
        self.assertEqual(self.press(name=NAME)[0], 200)
        row = self.rows()[ALPHA_ID]
        self.assertEqual((row["state"], self.tabs()), ("connecting", []))
        self.assertEqual(self.said(hook)[0], 2)
        self.assertEqual(self.waiter_gets(NAME, ALPHA_ID), "event: presence")   # no mark ends it
        self.assertEqual((self.rows(), self.tabs()), ({}, [NAME]))

    def test_a_session_whose_hook_does_not_wait_says_so_and_joins_after_its_next_turn(self):
        self.start_server()
        claude, hook = self.works_as(NAME)
        self.lists((ALPHA_ID, self.project, {"pid": claude.pid}))
        time.sleep(1.1)   # the hook knows a press by its second
        self.close_tab(NAME)
        hook.kill()
        hook.wait()
        self.find()
        self.assertEqual(self.press(name=NAME)[0], 200)
        self.assertEqual([(row["state"], row["hears"]) for row in self.rows().values()], [("connecting", False)])
        after = self.waker(session=claude, source=None)   # the person wrote a message, and that turn ended
        self.assertEqual(self.said(after)[0], 2)
        self.assertTrue(self.rows()[ALPHA_ID]["hears"])

    def test_a_removed_tab_stays_removed_for_the_hooks_and_over_a_restart(self):
        self.start_server()
        self.card_of(NAME)
        claude, hook = self.works_as(NAME)
        self.close_tab(NAME)
        self.processes[0].terminate()
        self.processes[0].wait()
        self.start_server()
        self.assertEqual(self.rows(), {})
        import board_hooks
        self.assertEqual(board_hooks.held_names(self.project, ALPHA_ID), [])

    def test_a_session_that_lost_its_waiter_keeps_its_tab_which_offers_connect(self):
        self.start_server()
        claude, hook = self.works_as(NAME)
        self.lost()
        with_tab = self.rows()[ALPHA_ID]
        self.assertEqual((with_tab["tab"], with_tab["state"], with_tab["name"], with_tab["reached"], with_tab["found"], self.tabs()), (NAME, "new", NAME, True, False, [NAME]))
        self.lists((ALPHA_ID, self.project, {"pid": claude.pid}))
        time.sleep(1.1)   # the hook knows a press by its second
        self.assertEqual((self.find()[ALPHA_ID]["found"], self.answer["found"]), (True, 1))
        self.assertEqual(self.press(answer="no")[0], 200)   # its line goes, and its tab offers it still
        self.assertEqual(board_offers.answer_of(self.project, ALPHA_ID)["answer"], "connect")   # so its hook waits on
        self.assertEqual([(row["tab"], row["found"], row["reached"]) for row in self.rows().values()], [(NAME, False, True)])
        self.assertEqual(self.press(name=NAME)[0], 200)
        self.assertEqual(self.said(hook)[0], 2)
        self.assertEqual([(row["tab"], row["state"]) for row in self.rows().values()], [("", "connecting")])
        self.assertEqual(self.waiter_gets(NAME, ALPHA_ID), "event: presence")
        self.assertEqual(self.rows(), {})

    def test_a_session_that_was_sent_away_and_joined_by_itself_is_not_sent_away_any_more(self):
        self.start_server()
        self.new_session()
        self.press(OTHER_ID, answer="no")
        self.close(self.waiter_stream(NAME, OTHER_ID)[1], NAME)
        self.assertEqual(board_offers.answer_of(self.project, OTHER_ID), {})


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    team = test_team3_page.PageChromeTest.team
    board = test_page_0430.PageTest.board

    def look(self, offers, script):
        fixture = self.board([card("w1", 1, "running")], meta=[{"id": "tabs", "sessions": ["docs", NAME]}])
        fixture["listening"]["offers"] = offers
        with mock.patch.object(test_team3_page, "STUBS", test_team3_page.STUBS + CONNECT_STUB):
            return probe_in_frame(self, 1280, fixture, script, ["--virtual-time-budget=20000"])

    def test_the_tab_of_a_session_that_lost_its_waiter_offers_connect(self):
        rows = [offer("s1", title="Shop front", name=NAME, tab=NAME, found=False, hears=True), offer("s2", name="docs", tab="docs", found=True, reached=False, hears=True, type="/reload-plugins")]
        result = self.look(rows, """
const tab = (name) => byId("info-s:" + name).closest(".sessiontab").textContent, lines = () => [...byId("offers").querySelectorAll(".offerwords")].map(l => l.textContent);
const result = { tab: tab("%s"), lines: lines() };
byId("info-s:%s").click(); await wait(50); result.panel = byId("sessionBody").querySelector(".offer").textContent;
byId("tabconnect-%s").click(); await wait(50);
offers = offers.map(o => o.sid === "s1" ? Object.assign({}, o, { tab: "", state: "connecting", hears: false }) : o); drawOffers(); drawPlacePanel();
result.after = byId("sessionBody").querySelector(".offer").textContent; result.connecting = lines()[0];
closePlacePanel(); byId("info-s:docs").click(); await wait(50); result.types = byId("sessionBody").querySelector(".offer").textContent;
finish(result);
""" % (NAME, NAME, NAME))
        self.assertIn("not listening", result["tab"])
        self.assertEqual(len(result["lines"]), 1)     # the one that Find found
        self.assertIn("is open and does not listen as docs any more", result["lines"][0])
        self.assertEqual(result["panel"], "Its session is open and does not listen.Connect again")
        self.assertEqual([body for name, body in result["calls"] if name == "answer"], [{"sid": "s1", "answer": "connect", "name": NAME}])
        self.assertIn("Write any message in that session once, then it joins.", result["after"])
        self.assertIn("Write any message in that session once, then it joins.", result["connecting"])
        self.assertIn("Type in it/reload-plugins", result["types"])
        self.assertIn("This takes up to 20 seconds.", result["after"])

    def test_a_removed_session_that_find_lists_is_not_called_new(self):
        result = self.look([offer("s1", title="Shop front", name=NAME, tab="", found=True, hears=True)], 'finish({ line: byId("offers").firstChild.textContent, buttons: buttons(byId("offers")) });')
        self.assertIn("Running, not on this board: Shop front", result["line"])
        self.assertEqual(result["buttons"], ["Connect", "Not this one"])


if __name__ == "__main__":
    unittest.main()
