"""Tests of the tabs the board keeps (0.48.0, board_tabs.py): a session's tab goes only when the person closes it. What gives a
session its tab, the archive, a restart, a first start with old records, a close by hand, two windows, Bob, and the empty tab
with its button.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_tabs_kept_0480.py
"""

import json
import unittest
from unittest import mock

import test_driver_0420
from test_board import CHROME, wait_until  # puts the skill's folder on the path
from test_driver_page_0420 import BOB, RECORDS
from test_layout_0380 import card, probe_in_frame
import agent_bob
import board_server


class KeptTabsTest(test_driver_0420.DriverTest):
    """The server's side: meta/tabs. The board has a card of session bob, and one of the home session."""

    def archive(self, card="card"):
        self.put("streams", card, op="update", archived=True)

    def restart(self):
        self.stop_board(self.server)
        self.open_board()

    def close_tab(self, name="bob"):
        self.assertEqual(self.call("POST", "/api/end-waiter", {"session": name})[0], 200)

    def looked(self):
        """Once the driver has looked at the agents of this board: {agent: its problem}."""
        wait_until(lambda: "bob" in self.store.driver.problems, 5)
        return dict(self.store.driver.problems)

    def test_a_tab_stays_without_a_card_and_over_a_restart(self):
        self.assertEqual(self.store.tabs(), ["bob"])
        self.archive()
        self.assertEqual(self.store.tabs(), ["bob"])
        self.restart()
        self.assertEqual(self.store.tabs(), ["bob"])
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "card"}])
        self.assertEqual(self.store.tabs(), ["bob"])

    def test_a_waiter_a_card_given_away_and_an_area_give_a_tab_that_stays(self):
        self.store.close_stream(self.store.open_stream("waiter", "zed"))
        self.put("streams", "card", op="update", owner="mia")
        self.put("meta", "areas", areas=[{"id": "docs", "name": "Docs", "session": "yan"}])
        self.put("meta", "areas", areas=[])
        self.assertEqual(self.store.tabs(), ["bob", "mia", "yan", "zed"])

    def test_the_home_session_and_a_waiter_without_a_name_are_not_listed(self):
        self.store.close_stream(self.store.open_stream("waiter", "home"))
        self.store.close_stream(self.store.open_stream("waiter", ""))
        self.put("streams", "other", op="update", owner="home")
        self.assertEqual(self.store.tabs(), ["bob"])

    def test_a_session_that_becomes_the_home_session_and_no_longer_is_leaves_no_tab_behind(self):
        pointer = self.project / ".claude" / "board.json"
        self.archive()
        for home, tabs in (("bob", []), ("mia", [])):
            pointer.write_text(json.dumps({"mode": "local", "title": "Test", "session": home}))
            self.put("meta", "board", title="Test")
            self.assertEqual(self.store.tabs(), tabs)

    def test_closed_by_hand_it_stays_closed_over_a_restart_until_a_card_or_a_waiter(self):
        self.archive()
        self.close_tab()
        self.assertEqual(self.store.tabs(), [])
        self.restart()
        self.assertEqual(self.store.tabs(), [])
        self.put("streams", "card", op="update", archived=False)
        self.assertEqual(self.store.tabs(), ["bob"])
        self.archive()
        self.close_tab()
        # The first waiter after the close is told to end, as before. The next one is there on purpose.
        self.store.close_stream(self.store.open_stream("waiter", "bob"))
        self.assertEqual(self.store.tabs(), [])
        self.store.close_stream(self.store.open_stream("waiter", "bob"))
        self.assertEqual(self.store.tabs(), ["bob"])

    def test_a_close_while_its_waiter_listens(self):
        waiter = self.store.open_stream("waiter", "zed")
        self.close_tab("zed")
        self.put("streams", "other", op="update", title="Another write")
        self.store.close_stream(waiter)
        self.assertEqual(self.store.tabs(), ["bob"])

    def test_a_first_start_keeps_todays_tabs_and_no_old_names(self):
        self.put("streams", "old", title="Old", no=3, state="done", owner="yan", archived=True)
        self.store.note_hook("conversation-0", "start", "bob", str(self.project), "xia")
        self.stop_board(self.server)
        (self.project / ".claude" / "board" / "data" / "meta" / "tabs.json").unlink()
        self.open_board()
        self.assertEqual(self.store.tabs(), ["bob"])

    def test_only_the_server_writes_the_list_and_a_restore_brings_it_back(self):
        for write in ({"op": "set", "data": {"sessions": []}}, {"op": "delete"}):
            with self.assertRaises(board_server.Refused):
                self.store.write([dict(write, collection="meta", doc_id="tabs")])
        self.store.write([{"op": "set", "collection": "meta", "doc_id": "tabs", "data": {"sessions": ["yan"]}},
                          {"op": "set", "collection": "streams", "doc_id": "new", "data": {"title": "New", "no": 3, "state": "idle", "owner": "mia"}}], restore=True)
        self.assertEqual(self.store.tabs(), ["mia", "yan"])

    def test_a_card_made_on_bobs_empty_tab_starts_a_turn_also_after_a_restart(self):
        self.archive()
        self.restart()
        self.assertEqual(self.looked(), {"bob": ""})
        self.put("streams", "new", title="New", no=3, state="idle", owner="bob")
        self.closed(self.note("Look at it", card="new"))
        self.assertTrue(self.lines("new"))

    def test_a_bob_with_a_problem_keeps_its_tab_and_one_never_there_is_not_looked_at(self):
        self.archive()
        with mock.patch.object(agent_bob, "drive_problem", lambda: "Bob is too old"):
            self.restart()
            self.assertEqual((self.looked(), self.store.tabs()), ({"bob": "Bob is too old"}, ["bob"]))
        self.close_tab()
        self.restart()
        self.assertFalse(wait_until(lambda: self.store.driver.problems, 1))

    def test_two_open_windows_hear_of_it(self):
        windows = [self.store.open_stream("page", "") for _ in range(2)]

        def tabs(stream):
            found = None
            while not stream.empty():
                text = stream.get_nowait()
                if text.startswith("event: docs"):
                    docs = json.loads(text.split("data: ", 1)[1])
                    found = next((doc["data"]["sessions"] for doc in docs["docs"] if doc["id"] == "tabs"), None) if docs["collection"] == "meta" else found
            return found
        self.assertEqual([tabs(window) for window in windows], [["bob"]] * 2)
        self.close_tab()
        self.assertEqual([tabs(window) for window in windows], [[]] * 2)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class EmptyTabTest(unittest.TestCase):
    """The page's side. The cards of bob, whom the board can run, and of zed, a session that is gone, are archived."""

    def probe(self, script, kept=("bob", "zed"), split=False, problem=""):
        streams = [card("w1", 1, "idle", owner="bob", archived=True), card("w2", 2, "idle"), card("w3", 3, "idle", owner="zed", archived=True)]
        gone = {"c1a0de00-1": {"agent": "claude", "agentName": "Claude Code", "shortName": "Claude", "drive": None, "repliesThroughHooks": False, "folder": "/work/app", "stopped": {"at": "2026-12-01T09:00:00Z", "why": "Its login ended", "cure": "Sign in"},
                               "names": {"zed": {"since": "2026-12-01T08:00:00Z", "heard": "2026-12-01T09:00:00Z", "listening": False}}}}
        fixture = {"docs": {"streams": streams, "items": [], "talk": [], "meta": [{"id": "tabs", "sessions": list(kept)}]},
                   "listening": {"sessions": ["home"], "home": "home", "records": dict(RECORDS, **gone), "drivable": {"bob": dict(BOB, problem=problem, about="")}}}
        return probe_in_frame(self, 1280, fixture, """
const names = () => [...document.querySelectorAll("#boardTabs .tab")].map(t => t.textContent);
const empty = async (name) => { byId("tab-s:" + name).click(); await wait(50); return byId("streams").textContent; };
""" + ('setView("split"); await wait(50);\n' if split else "") + script, ["--virtual-time-budget=90000"])

    def test_each_empty_tab_opens_the_form_for_a_card_of_its_session(self):
        for split in (False, True):
            for name, line in (("bob", "No card yet. Write one, and Bob starts. New card"), ("zed", "No cards. New card")):
                result = self.probe("const name = %s;" % json.dumps(name) + """
const tabs = names(), line = await empty(name);
byId("emptyNewCard").click(); await wait(50); const form = !newForm.hidden;
type(byId("nsTitle"), "A page"); type(byId("nsText"), "Make a page"); byId("nsSend").click(); await wait(200);
finish({ tabs, line, form });
""", split=split)
                self.assertEqual((result["tabs"], result["line"], result["form"]), (["All", "home", "bob", "zed"], line, True))
                sent = [write["data"] for call in result["calls"] if call[0] == "batch" for write in call[1] if write["collection"] == "streams"]
                self.assertEqual([data["owner"] for data in sent], [name])

    def test_a_bob_with_a_problem_is_not_said_to_start(self):
        self.assertEqual(self.probe('finish({ line: await empty("bob") });', problem="Bob is too old")["line"], "No cards. New card")

    def test_a_session_that_is_gone_has_no_mark_and_no_line_in_warning_colours(self):
        result = self.probe("""
await wait(61000); render(); const look = () => [names(), document.querySelectorAll("#boardTabs .deafmark").length, byId("sessionLines").textContent.includes("stopped")];
const kept = look(); state.streams.find(s => s.id === "w3").archived = false; render(); finish({ kept, withCard: look() });
""")
        self.assertEqual(result["kept"], [["All", "home", "bob", "zed"], 0, False])
        self.assertEqual((result["withCard"][1], result["withCard"][2]), (1, True))  # with a card there, the mark and the line are back

    def test_the_switch_for_bob_shows_for_a_kept_tab_alone(self):
        script = """state.streams = state.streams.filter(s => s.owner !== "bob"); render(); byId("cog").click(); await wait(30); finish({ row: !byId("bobAloneRow").hidden, on: byId("bobAlone").checked });"""
        self.assertEqual([self.probe("state.meta.push({ id: 'settings', bobWithoutAsking: true }); " + script, kept=kept)["row"] for kept in (("bob",), ())], [True, False])

    def test_a_question_to_close_a_tab_goes_when_another_window_closed_it(self):
        result = self.probe("""
byId("tab-s:zed").parentElement.querySelector(".tabclose").click(); await wait(30); const asked = [closingTab, !!document.querySelector(".tabask")];
state.meta.find(m => m.id === "tabs").sessions = ["bob"]; render(); const gone = closingTab;
state.meta.find(m => m.id === "tabs").sessions = ["bob", "zed"]; render(); finish({ asked, gone, back: !!document.querySelector(".tabask") });
""")
        self.assertEqual((result["asked"], result["gone"], result["back"]), (["zed", True], None, False))

    def test_without_the_list_a_session_without_a_card_has_no_tab(self):
        self.assertEqual(self.probe("finish({ tabs: names() });", kept=())["tabs"], [])

    def test_the_x_closes_it(self):
        result = self.probe("""
window.board.endWaiter = record("endWaiter", {}); byId("tab-s:zed").parentElement.querySelector(".tabclose").click(); await wait(30);
const ask = document.querySelector(".tabask").textContent; button(document.querySelector(".tabask"), "Close").click(); await wait(50); finish({ ask });
""")
        self.assertIn("It has no open cards.", result["ask"])
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "endWaiter"], ["zed"])


if __name__ == "__main__":
    unittest.main()
