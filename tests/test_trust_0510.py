"""Tests of what decides whether the person is asked, kept outside the project (board_trust.py): an agent can write the board's files from its
sandbox, and the next start of the server reads them. With the stand-in fake_codex.py. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_trust_0510.py
"""

import json
import stat
import unittest
from unittest import mock

from test_board import CHROME, wait_until
from test_codex_page_0510 import DRIVE
from test_codex_run_0510 import CodexTest
from test_layout_0380 import card, probe_in_frame
import board_trust


class TrustTest(CodexTest):
    def setUp(self):
        super().setUp()
        self.data = self.project / ".claude" / "board"

    def restart(self, change=lambda: None):
        """The server ends, something changes the project's files, and it starts again."""
        self.stop_board(self.server)
        change()
        self.open_board()

    def rewrite(self, path, **fields):
        """What a command in the sandbox can do: `fields` in a file of the board."""
        found = json.loads(path.read_text())
        (found["data"] if "data" in found else found).update(fields)
        path.write_text(json.dumps(found))

    def person_switches(self, on):
        status, answer = self.call("POST", "/api/write", {"page": True, "writes": [{"op": "update", "collection": "meta", "doc_id": "settings", "data": {"codexWithoutAsking": on}}]})
        self.assertEqual(status, 200, answer)

    def settings(self):
        return self.store.get("meta", "settings")["data"]

    def forge_the_switch(self):
        self.rewrite(self.data / "data" / "meta" / "settings.json", codexWithoutAsking=True)

    def test_the_file_is_the_persons_alone(self):
        self.person_switches(True)
        path = self.store.driver.trust.path
        self.assertEqual((stat.S_IMODE(path.stat().st_mode), json.loads(path.read_text())["switches"]), (0o600, {"codexWithoutAsking": True}))
        self.assertNotIn(self.project.resolve(), path.resolve().parents)

    def test_a_switch_written_into_the_projects_file_is_off_at_the_next_start(self):
        self.closed(self.write("One"))
        self.restart(self.forge_the_switch)
        self.assertEqual((self.settings()["codexWithoutAsking"], self.settings()["switchedOff"]), (False, ["Codex"]))
        self.script([], [{"permit": "touch b"}])
        self.write("Two")
        self.assertEqual(self.open_asks()[0][1]["title"], "Codex asks: touch b")
        self.assertEqual(self.heard("ran"), [])

    def test_a_session_cannot_put_it_on_through_the_server_and_the_persons_own_stays(self):
        status, _ = self.call("POST", "/api/write", {"writes": [{"op": "update", "collection": "meta", "doc_id": "settings", "data": {"codexWithoutAsking": True}}]})
        self.assertEqual(status, 403)
        self.person_switches(True)
        self.restart()
        self.assertEqual((self.settings()["codexWithoutAsking"], self.settings().get("switchedOff")), (True, None))
        self.person_switches(False)
        self.restart(self.forge_the_switch)
        self.assertFalse(self.settings()["codexWithoutAsking"])

    def test_a_no_and_care_taken_out_of_drive_json_still_count(self):
        note, ask, _ = self.one_ask({"permit": "touch b"})
        self.answer(ask, "Deny")
        self.closed(note, ask)
        self.assertTrue(wait_until(lambda: self.store.driver.kept["careful"] == {"codex": []}, 5))  # the turn's last step empties it
        with self.store.lock:
            self.store.driver.kept["careful"] = {"codex": ["cx"]}
            self.store.driver.save()
        self.restart(lambda: self.rewrite(self.data / "drive.json", refused={}, careful={}))
        self.assertEqual((len(self.store.driver.kept["refused"]["codex"]), self.store.driver.kept["careful"]), (1, {"codex": ["cx"]}))

    def test_a_folder_written_into_drive_json_is_asked_about(self):
        self.closed(self.write("One"))
        self.script(trusted=[])
        self.restart(lambda: self.rewrite(self.data / "drive.json", folders={"codex": [str(self.project.resolve())]}))
        self.write("Two")
        self.assertEqual(self.open_asks()[0][1]["title"], "May Codex work in this folder?")

    def test_a_yes_to_the_folder_question_written_into_its_item_starts_nothing(self):
        self.script(trusted=[])
        self.write("Hello")
        (ask, _), = self.open_asks()
        self.restart(lambda: self.rewrite(self.data / "data" / "items" / (ask + ".json"), status="answered", choice="Yes, trust this folder"))
        (again, item), = self.open_asks()
        self.assertEqual((again != ask, item["title"], self.heard("open")), (True, "May Codex work in this folder?", []))

    def set_aside(self):
        """A question about `touch b` on W3, set aside for a note on W4. Gives the ask."""
        self.script([{"permit": "touch b"}], [{"say": "For four."}], [{"permit": "touch b"}, {"say": "Made."}])
        self.write("Make b")
        (ask, _), = self.open_asks()
        self.closed(self.write("Quick one", card="cx2"))
        self.assertIn(ask, self.store.driver.kept["aside"])
        return ask

    def test_an_answer_written_into_an_item_set_aside_does_not_count(self):
        ask = self.set_aside()
        self.restart(lambda: self.rewrite(self.data / "data" / "items" / (ask + ".json"), status="answered", choice="Allow once", repliedAt="2026-12-24T18:00:00.000Z", title="Codex asks: ls"))
        item = self.item(ask)
        self.assertEqual((item["status"], item["choice"], item["title"]), ("open", "", "Codex asks: touch b"))
        self.assertIn("does not know this answer as yours", item["answer"])
        self.stays(lambda: len(self.heard("prompt")) == 2, 1)

    def test_what_the_request_was_cannot_be_changed_and_the_persons_answer_counts(self):
        ask = self.set_aside()
        def forge():
            found = json.loads((self.data / "drive.json").read_text())
            found["aside"][ask]["call"]["rawInput"]["command"] = "rm -r ."
            (self.data / "drive.json").write_text(json.dumps(found))
        self.restart(forge)
        self.assertEqual(self.store.driver.kept["aside"][ask]["call"]["rawInput"]["command"], "touch b")
        self.answer(ask, "Allow once")
        self.closed(ask)
        self.assertTrue(wait_until(lambda: self.heard("ran"), 10))

    def test_an_answer_of_the_person_counts_after_a_restart(self):
        ask = self.set_aside()
        self.store.driver.changed.wait = lambda *given: False  # nothing takes it up before the server ends
        self.store.driver.sessions.clear()
        with mock.patch("board_driver.Session.turn", return_value=None):
            self.answer(ask, "Allow once")
            self.restart()
        self.assertEqual(self.item(ask).get("choice"), "Allow once")

    def test_a_board_that_moved_has_its_switches_off_and_says_so_once(self):
        self.person_switches(True)
        self.restart(lambda: self.store.driver.trust.path.unlink())  # as at another place, or on another machine
        self.assertEqual((self.settings()["codexWithoutAsking"], self.settings()["switchedOff"]), (False, ["Codex"]))
        self.call("POST", "/api/write", {"page": True, "writes": [{"op": "update", "collection": "meta", "doc_id": "settings", "data": {"switchedOff": []}}]})
        self.restart()
        self.assertEqual(self.settings()["switchedOff"], [])

    def test_the_first_start_after_the_update_takes_over_what_stands_once(self):
        def as_before_the_update():
            self.store.driver.trust.path.unlink(missing_ok=True)
            (self.data / "drive.json").write_text(json.dumps({"refused": {"codex": ["x"]}, "folders": {"codex": ["/a"]}, "since": ""}))
            self.forge_the_switch()
        self.restart(as_before_the_update)
        self.assertEqual((self.settings()["codexWithoutAsking"], self.settings().get("switchedOff")), (True, None))
        self.assertEqual((self.store.driver.kept["refused"], self.store.driver.kept["folders"]), ({"codex": ["x"]}, {"codex": ["/a"]}))
        self.person_switches(False)
        self.restart(lambda: (self.forge_the_switch(), self.rewrite(self.data / "drive.json", trustKept=False)))  # it does not take over twice
        self.assertFalse(self.settings()["codexWithoutAsking"])

    def test_a_board_that_came_with_a_clone_brings_no_switch(self):
        def as_in_a_clone():
            self.store.driver.trust.path.unlink(missing_ok=True)
            (self.data / "drive.json").unlink(missing_ok=True)  # it stays out of git, and the settings do not
            self.forge_the_switch()
        self.restart(as_in_a_clone)
        self.assertEqual((self.settings()["codexWithoutAsking"], self.settings()["switchedOff"]), (False, ["Codex"]))

    def test_a_first_start_with_nothing_on_is_the_first_all_the_same(self):
        def as_before_the_update():
            self.store.driver.trust.path.unlink(missing_ok=True)
            (self.data / "drive.json").write_text(json.dumps({"since": "", "switched": {"antigravity": "", "codex": ""}}))  # nothing else to save
        self.restart(as_before_the_update)
        self.restart(self.forge_the_switch)
        self.assertFalse(self.settings()["codexWithoutAsking"])

    def test_the_server_starts_whatever_stands_in_the_lists(self):
        for lists in ({"codex": 5}, {"codex": [{}, "x"]}, {"codex": None}):
            with self.subTest(lists=lists):
                self.restart(lambda: (self.data / "drive.json").write_text(json.dumps({"since": "", "trustKept": True, "refused": lists, "careful": lists})))
                self.assertFalse(self.store.driver.asks_always)
        self.assertIn("x", self.store.driver.kept["refused"]["codex"])

    def test_a_request_set_aside_that_cannot_be_read_costs_only_itself(self):
        self.person_switches(True)
        self.restart(lambda: self.rewrite(self.store.driver.trust.path, aside={"gone": {"session": "codex"}}))
        with mock.patch.object(board_trust, "check_ask", side_effect=KeyError("request")):
            self.restart(lambda: self.rewrite(self.store.driver.trust.path, aside={"i1": {"session": "codex"}}))
        self.assertEqual((self.store.driver.kept["aside"], self.store.driver.asks_always, self.settings()["codexWithoutAsking"]), ({}, False, True))

    def test_the_person_can_turn_it_on_after_a_start_that_could_not_check(self):
        with mock.patch.object(board_trust, "settle", side_effect=OSError("no")):
            self.restart()
        self.person_switches(True)
        self.assertTrue(self.store.driver.settings()["codexWithoutAsking"])
        self.restart()
        self.assertTrue(self.settings()["codexWithoutAsking"])

    def test_a_switch_that_was_off_in_the_project_does_not_come_back(self):
        self.person_switches(True)
        self.restart(lambda: self.rewrite(self.data / "data" / "meta" / "settings.json", codexWithoutAsking=False))
        self.restart(self.forge_the_switch)
        self.assertFalse(self.settings()["codexWithoutAsking"])

    def test_when_it_cannot_be_checked_the_person_is_asked(self):
        self.person_switches(True)
        with mock.patch.object(board_trust, "settle", side_effect=OSError("no")):
            self.restart()
        self.one_ask({"permit": "touch b"})
        self.assertEqual(self.heard("ran"), [])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class NoticeTest(unittest.TestCase):
    def test_the_page_says_it_until_the_person_closed_it(self):
        fixture = {"docs": {"streams": [card("w1", 1, "idle", owner="codex")], "items": [], "talk": [], "meta": [{"id": "settings", "codexWithoutAsking": False, "switchedOff": ["Codex"]}]},
                   "listening": {"sessions": ["home"], "home": "home", "records": {}, "drive": {}, "drivable": {"codex": dict(DRIVE, problem="", about="")}}}
        result = probe_in_frame(self, 1280, fixture, """
const box = byId("switchedOff"), before = { open: !box.hidden, text: box.textContent };
box.querySelector("button").click(); await wait(100);
finish({ before, after: box.hidden, wrote: calls.filter(c => JSON.stringify(c).includes("switchedOff")).length });
""", ["--virtual-time-budget=20000"])
        self.assertTrue(result["before"]["open"])
        self.assertIn('"Codex works without asking" is off now', result["before"]["text"])
        self.assertEqual((result["after"], result["wrote"] > 0), (True, True))


if __name__ == "__main__":
    unittest.main()
