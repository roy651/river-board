"""Tests of a new board's page (0.46.0): the one question whether the board may run the home session's agent, the form for
the first card, and the update dot of a board install.sh installed. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_first_card_0460.py
"""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

import board_driver
import board_server

BOB = {"setting": "runBob", "name": "Bob", "problem": ""}
OLD = "The board runs Bob from Bob Shell 2.2.0 on. To update Bob, in a terminal: npm install -g @ibm/bob@latest"
SEE = """
const see = () => ({ question: byId("driveQuestion").hidden ? null : byId("driveQuestion").textContent.replace(/\\s+/g, " ").trim(), form: !byId("newForm").hidden, heading: byId("nsHeading").textContent,
  empty: (document.querySelector("#streams .empty") || {}).textContent, wide: document.documentElement.scrollWidth, cog: !byId("runBobRow").hidden });
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class FirstCardTest(unittest.TestCase):
    def probe(self, script, width=1280, streams=(), settings=None, drivable=BOB, home="bob", sessions=(), records=None):
        meta = [dict(settings, id="settings")] if settings is not None else []
        fixture = {"docs": {"streams": list(streams), "items": [], "talk": [], "meta": meta},
                   "listening": {"sessions": list(sessions), "home": home, "records": records or {}, "drive": {}, "drivable": {"bob": drivable}}}
        return probe_in_frame(self, width, fixture, SEE + script, ["--virtual-time-budget=20000"])

    def test_a_new_board_asks_once_and_has_the_form_open(self):
        for width in (1280, 390):
            result = self.probe("""
const first = see(); byId("driveYes").click(); await wait(50);
finish({ first, yes: see(), focus: document.activeElement.id });
""", width)
            first = result["first"]
            self.assertEqual(first["question"], "Let the board run Bob? What you write on a card then starts Bob. Each turn costs coins, about 0.1 for a small one. "
                                                "Bob asks you only for what its own approval settings do not allow already. YesNot now")
            self.assertEqual((first["form"], first["heading"], first["empty"]), (True, "Write your first card: what should Bob do in this project?", "No cards yet. "))
            self.assertLessEqual(first["wide"], width)
            self.assertEqual([c[1] for c in result["calls"] if c[0] == "set meta/settings"], [{"runBob": True}])
            self.assertEqual(result["focus"], "nsTitle")

    def test_the_answer_ends_the_question_for_good(self):
        result = self.probe('byId("driveNotNow").click(); await wait(50); byId("cog").click(); await wait(30); finish(see());')
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "set meta/settings"], [{"runBob": False}])
        for on, says in ((False, "No cards yet. Bob reads a card at its next prompt in this folder. With “Let the board run Bob” in the settings menu it starts at once."),
                         (True, "No cards yet. Bob starts on a card as soon as you send it.")):
            result = self.probe('byId("cog").click(); await wait(30); finish(see());', settings={"runBob": on})
            self.assertEqual((result["question"], result["empty"], result["form"], result["cog"]), (None, says, True, True))

    def test_only_an_agent_the_board_can_run_is_asked_about(self):
        cases = {"not looked at yet": {"drivable": dict(BOB, problem=None)}, "an older server": {"drivable": {"setting": "runBob", "name": "Bob"}}, "too old": {"drivable": dict(BOB, problem=OLD)},
                 "another home": {"home": "island"}, "a home that listens": {"sessions": ["bob"]}}
        for name, case in cases.items():
            result = self.probe("finish(see());", **case)
            self.assertIsNone(result["question"], name)
            self.assertEqual(result["form"], "drivable" in case, name)  # elsewhere the session adds the first cards
        self.assertEqual(self.probe("finish(see());", drivable=dict(BOB, problem=OLD))["empty"], "No cards yet. Bob reads a card at its next prompt in this folder. " + OLD + ".")

    def test_a_board_with_cards_is_asked_and_keeps_its_form_shut(self):
        records = {"b0b0b0b0-1": {"agent": "bob", "agentName": "IBM Bob", "folder": "/x", "folderSession": "bob", "prompt": "2026-12-01T09:00:00Z", "names": {}, "repliesThroughHooks": True, "resume": "",
                                  "shortName": "Bob", "drive": {"setting": "runBob", "name": "Bob"}}}  # a record says nothing of the version
        result = self.probe('const at = see(); showTeamPage(true); await wait(50); finish({ at, team: see().question });', streams=[card("w1", 1, "idle")], records=records)
        self.assertTrue(result["at"]["question"])
        self.assertEqual((result["at"]["form"], result["at"]["heading"]), (False, "New work stream"))
        self.assertIsNone(result["team"])

    def test_a_cancelled_form_stays_shut_and_the_page_says_where_it_is(self):
        result = self.probe('byId("nsCancel").click(); render(); await wait(30); const shut = see(); openNewForm(); finish({ shut, open: see() });', settings={"runBob": True})
        self.assertEqual((result["shut"]["form"], result["shut"]["empty"]),
                         (False, "No cards yet. The plus button in the header opens the form for the first one. Bob starts on a card as soon as you send it."))
        self.assertTrue(result["open"]["form"])

    def test_the_first_card_does_not_say_it_waits_once_the_board_runs_bob(self):
        for on, summary in ((True, "Opened by you."), (False, "Opened by you. Waiting for Bob to pick it up.")):
            result = self.probe('byId("nsTitle").value = "A page"; byId("nsText").value = "Make a page"; byId("nsSend").click(); await wait(200); finish(see());', settings={"runBob": on})
            self.assertEqual([c[1][0]["data"]["summary"] for c in result["calls"] if c[0] == "batch"], [summary])

    def test_a_send_with_a_box_left_empty_says_which(self):
        result = self.probe("""
const said = async () => { byId("nsSend").click(); await wait(50); return [byId("nsFiles").textContent, document.activeElement.id]; };
const both = await said(); type(byId("nsText"), "Make a page"); const title = await said();
type(byId("nsText"), ""); type(byId("nsTitle"), "A page"); const text = await said(); const before = calls.filter(c => c[0] === "batch").length;
type(byId("nsText"), "Make a page"); byId("nsSend").click(); await wait(200);
finish({ both, title, text, before, after: byId("nsFiles").textContent, sent: !see().form });
""", settings={"runBob": True})
        self.assertEqual((result["both"], result["title"]), (["Give the card a short title, then send.", "nsTitle"],) * 2)
        self.assertEqual(result["text"], ["Write what you want done, then send.", "nsText"])
        self.assertEqual((result["before"], result["after"], result["sent"]), (0, "", True))

    def test_the_dot_gives_one_line_where_one_line_installed_it(self):
        line = "cd /work/app && curl -fsSL https://example.com/install.sh | sh"
        result = self.probe("""
const ping = (version, published) => ({ version: "0.46.0", published, clone: { folder: "/app", version, commands: ["%s"] } });
finish({ published: updateState(ping("0.46.0", "0.47.0"), "0.46.0"), installed: updateState(ping("0.47.0", "0.47.0"), "0.46.0") });
""" % line)
        self.assertEqual((result["published"]["commands"], result["installed"]["commands"]), ([line], [line]))
        self.assertIn("To update, run this line in a terminal.", result["published"]["more"])
        self.assertTrue(result["published"]["tip"].endswith("run in a terminal: " + line))
        self.assertIn("river-board 0.47.0 is installed and this board's server runs 0.46.0.", result["installed"]["more"])


class AgentLookTest(unittest.TestCase):
    """The server looks at the version of the home session's Bob, and tells the page."""

    def test_the_page_is_told_and_an_update_is_seen(self):
        folder = Path(tempfile.mkdtemp(prefix="board-look-"))
        bob = folder / "bob"
        bob.write_text('#!/bin/sh\necho "$(cat ' + str(folder / "version") + ')"\n')
        bob.chmod(0o755)
        (folder / "version").write_text("2.1.0")
        (folder / "board.json").write_text(json.dumps({"mode": "local", "title": "T", "session": "bob"}))
        told = []
        with mock.patch.dict(os.environ, {"PATH": str(folder) + ":/usr/bin:/bin", "RIVER_BOARD_DIGEST_CARD": "off"}), mock.patch.object(board_driver, "AGENT_LOOK_SECONDS", 0.05):
            store = board_server.Store(folder / "data", folder / "board.json")
            store.driver = board_driver.Driver(store, folder, folder)
            store.broadcast = lambda text: told.append(json.loads(text.split("data: ", 1)[1]))
            store.announce_listening()
            look = board_driver.threading.Thread(target=store.driver.look_at_the_agent, daemon=True)
            look.start()
            deadline = time.time() + 20
            while len(told) < 2 and time.time() < deadline:
                time.sleep(0.02)
            (folder / "version").write_text("2.2.0")
            look.join(20)
        self.assertFalse(look.is_alive())  # it can run this one: no need to look again
        self.assertEqual([note["drivable"]["bob"]["problem"] for note in told], [None, OLD, ""])


if __name__ == "__main__":
    unittest.main()
