"""Tests of the board running Antigravity as it runs Bob, without a switch of its own (0.50.1): what starts a turn, the value the switch
left behind, the tab before the first card, and where Google's warning stands. With the stand-in fake_agy.py, never the real agy, and the
whole page in headless Chrome. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_agy_noswitch_0501.py
"""

import json
import time
import unittest
from pathlib import Path
from unittest import mock

from test_board import CHROME, wait_until
from test_driver_0420 import after
from test_layout_0380 import card, probe_in_frame
import agent_antigravity
import board_driver
import test_antigravity_0490
import test_antigravity_page_0490

PLUGIN = Path(__file__).resolve().parent.parent
WARNING = agent_antigravity.DRIVE_WARNING_FOR_THE_PAGE


class NoSwitchTest(test_antigravity_0490.AntigravityTest):
    def test_a_note_starts_a_turn_whatever_the_switch_left_behind(self):
        for n, left in enumerate((None, False, True), 1):
            with self.subTest(left):
                if left is not None:
                    self.put("meta", "settings", "update", runAntigravity=left)
                self.closed(self.write("Hello"))
                self.assertEqual(len(self.heard("prompt")), n)
        self.assertNotIn("Google", json.dumps([doc["data"] for name in ("items", "talk") for doc in self.store.listing(name)]))  # no question before it

    def test_the_value_is_nobodys_any_more_and_harms_nothing(self):
        self.put("meta", "settings", "update", antigravityWithoutAsking=True)
        for more in ({}, {"restore": True}):
            status, answer = self.call("POST", "/api/write", dict({"writes": [{"op": "update", "collection": "meta", "doc_id": "settings", "data": {"runAntigravity": False}}]}, **more))
            self.assertEqual(status, 200, answer)
            self.assertIs(self.store.driver.settings()["antigravityWithoutAsking"], True)  # it no longer goes off with it
        self.assertEqual(self.store.driver.share(agent_antigravity, [({"id": "agy"}, {})])[1], True)

    def test_a_value_that_changes_in_a_turn_does_not_end_it(self):
        self.script([{"permit": "ls"}, {"say": "Done."}])
        note = self.write("Look")
        (ask, _), = self.open_asks()
        self.put("meta", "settings", "update", runAntigravity=False)
        self.stays(lambda: self.item(ask)["status"] == "open", 1)
        self.answer(ask, "Allow")
        self.closed(note, ask)
        self.assertEqual(self.lines("agy")[-1]["text"], "Done.")

    def test_the_page_is_told_what_it_needs_and_of_no_switch(self):
        events, page = self.open_stream("page")
        self.addCleanup(page.close)
        told = lambda: ([data for name, data in events if name == "listening"] or [{"drivable": {"antigravity": {}}}])[-1]["drivable"]["antigravity"]
        self.assertTrue(wait_until(lambda: told().get("problem") == "", 10), told())
        self.assertEqual({key: value for key, value in told().items() if key not in ("since", "about")},
                         {"agent": "antigravity", "name": "Antigravity", "warning": WARNING, "optOutUrl": agent_antigravity.DRIVE_OPT_OUT_URL, "problem": "", "alone": "antigravityWithoutAsking", "overview": False})


class UpdateTest(test_antigravity_0490.AntigravityTest):
    """A board of 0.50.0 at its first start without the switch."""

    BEFORE, SINCE = "2026-12-01T10:00:00.000Z", "2026-11-01T10:00:00.000Z"

    def driver(self, **kept):
        """A driver that finds this drive.json. It is not started: only what it takes from the file is looked at."""
        folder = self.project / "before"
        folder.mkdir(exist_ok=True)
        (folder / board_driver.STATE_FILE).write_text(json.dumps(dict({"since": self.SINCE}, **kept)))
        return board_driver.Driver(self.store, folder, self.project)

    def starts(self, driver, at, adapter=agent_antigravity):
        return driver.starts_a_turn({"askedBy": "you", "status": "answered", "reply": "Hello", "repliedAt": at}, adapter)

    def test_where_it_was_off_what_was_written_before_starts_nothing(self):
        driver = self.driver()
        self.assertEqual([self.starts(driver, at) for at in (self.BEFORE, after(1))], [False, True])
        self.assertTrue(self.starts(driver, self.BEFORE, board_driver.agent.AGENTS["bob"]))  # a note for Bob is not held back
        time.sleep(0.01)
        again = board_driver.Driver(self.store, driver.board_dir, self.project)
        self.assertEqual(again.since_of(agent_antigravity), driver.since_of(agent_antigravity))  # the first start counts, not each

    def test_where_it_was_on_nothing_changes(self):
        self.assertTrue(self.starts(self.driver(switched={"antigravity": "2026-11-15T10:00:00.000Z"}), self.BEFORE))


class TabTest(test_antigravity_0490.AntigravityTest):
    """Its hooks are in the project: the session has its tab before its first card."""

    def setUp(self):
        super().setUp()
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": name} for name in ("agy", "agy2")])
        self.assertTrue(wait_until(lambda: self.store.driver.kept["tabbed"] == ["antigravity"], 10))
        self.assertEqual(self.store.tabs(), ["antigravity", "bob"])

    def never_seen(self):
        """The board as one that never saw Antigravity. The caller holds the store's lock, so that the driver's thread does not come first."""
        self.store.end_waiter("antigravity")
        self.store.driver.kept["tabbed"] = []

    def test_hooks_in_the_project_give_the_tab_and_the_first_card_starts_it(self):
        with self.store.lock:
            self.never_seen()
            self.store.driver.give_tabs()
            self.assertEqual(self.store.tabs(), ["antigravity", "bob"])
        self.assertTrue(wait_until(lambda: "antigravity" in self.store.driver.driven_names(), 10))
        self.put("streams", "first", title="First", no=9, state="idle", owner="antigravity")
        self.closed(self.write("Hello", card="first"))

    def test_a_closed_tab_stays_closed(self):
        self.store.end_waiter("antigravity")
        self.store.driver.give_tabs()
        board_driver.Driver(self.store, self.store.driver.board_dir, self.project).give_tabs()  # as after a restart
        self.assertEqual(self.store.tabs(), ["bob"])

    def test_no_hooks_or_no_command_gives_none(self):
        for missing in ({"hooks_missing": lambda project: True}, {"cli_executable": lambda: None}):
            with self.subTest(list(missing)), self.store.lock, mock.patch.multiple(agent_antigravity, **missing):
                self.never_seen()
                self.store.driver.give_tabs()
                self.assertEqual(self.store.tabs(), ["bob"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    def probe(self, script, width=1280, tabs=(), **more):
        fixture = test_antigravity_page_0490.AntigravityPageTest().fixture(**more)
        if tabs:
            fixture["docs"]["meta"].append({"id": "tabs", "sessions": list(tabs)})
        return probe_in_frame(self, width, fixture, """
const open = (e) => e.getClientRects().length > 0, ask = byId("antigravityAloneAsk");
""" + script, ["--virtual-time-budget=20000"])

    def test_the_menu_has_the_two_risky_lines_and_no_other_switch(self):
        script = """
byId("cog").click(); await wait(50);
const rows = ["bobAloneRow", "antigravityAloneRow"].map(byId), group = rows[0].closest("section");
finish({ open: rows.map(open), left: rows.map(r => r.getBoundingClientRect().left), ticks: [...group.querySelectorAll("label.check")].filter(open).map(l => l.textContent.trim()), said: group.innerText.includes("Google") });
"""
        result = self.probe(script, streams=[card("w1", 1, "idle", owner="antigravity"), card("w2", 2, "idle", owner="bob")])
        self.assertEqual((result["open"], result["left"][0] == result["left"][1], result["said"]), ([True, True], True, False))
        self.assertEqual(result["ticks"], ["Bob works without asking (risky)", "Antigravity works without asking (risky)", "Overview in the morning digest", "Echo my replies in the chat"])

    def test_the_question_has_the_warning_last_with_the_link(self):
        for width in (1280, 390):
            result = self.probe("""
byId("cog").click(); await wait(50); byId("antigravityAlone").click(); await wait(30);
byId("antigravityAloneCancel").click(); byId("antigravityAlone").click(); await wait(30);
const words = [...byId("antigravityAloneAskText").children].map(p => p.textContent), link = ask.querySelector("a");
finish({ words, link: link && link.href, parts: words.length, tip: byId("antigravityAloneTip").textContent, wide: document.documentElement.scrollWidth });
""", width)
            self.assertEqual((result["parts"], result["words"][-1], result["link"]), (3, WARNING + " Google's page on this setting", agent_antigravity.DRIVE_OPT_OUT_URL))
            self.assertIn("runs commands and changes files without a question", result["words"][0])
            self.assertNotIn("Google", result["tip"])
            self.assertLessEqual(result["wide"], width)

    def test_the_first_card_is_offered_as_with_bob_and_without_a_warning(self):
        result = self.probe('await wait(50); finish({ heading: byId("nsHeading").textContent, form: open(byId("nsHeading")), said: document.body.innerText.includes("Google") });',
                            home="antigravity", streams=[])
        self.assertEqual((result["heading"], result["form"], result["said"]), ("Write your first card: what should Antigravity do in this project?", True, False))

    def test_a_tab_before_the_first_card_is_one_like_any_other(self):
        look = 'finish({ tabs: [...document.querySelectorAll("#boardTabs .tab")].map(t => t.firstChild.textContent), closes: [...document.querySelectorAll("#boardTabs .infobtn")].filter(b => { openPlacePanel(b.id.slice(5)); return !!document.querySelector("#placeDo [id^=tabclose]"); }).map(b => b.id) });'
        result = self.probe(look, tabs=["antigravity"], streams=[card("w2", 2, "idle")])
        self.assertEqual((result["tabs"], result["closes"]), (["All", "home", "antigravity"], ["info-s:antigravity"]))
        self.assertEqual(self.probe(look, streams=[card("w2", 2, "idle")])["tabs"], [])


class WordsTest(unittest.TestCase):
    def test_nothing_reads_the_switch_any_more(self):
        files = [path for folder in ("skills", "bob", "codex", "antigravity") for path in (PLUGIN / folder).rglob("*") if path.suffix in (".py", ".html", ".js", ".md")]
        self.assertGreater(len(files), 40)
        self.assertEqual([path.name for path in files for word in ("runAntigravity", "Let the board run") if word in path.read_text(encoding="utf-8")], [])

    def test_the_skill_does_not_ask_about_company_work(self):
        text = (PLUGIN / "antigravity/skills/board/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## On Antigravity", text)
        self.assertNotIn("company work", text)
        self.assertNotIn("private Google account", text)

    def test_the_connection_check_and_the_i_keep_the_warning(self):
        self.assertIn(WARNING, agent_antigravity.DRIVE_INFO)
        with mock.patch.object(agent_antigravity, "cli_executable", lambda: None):  # doctor would ask the agy of this machine for its version
            self.assertIn(("account", "info", agent_antigravity.DRIVE_WARNING, ""), agent_antigravity.more_checks(PLUGIN))


if __name__ == "__main__":
    unittest.main()
