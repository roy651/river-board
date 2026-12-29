"""Tests of a new board's page (0.46.0): the form for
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

from test_board import CHROME, bobs_package
from test_layout_0380 import card, probe_in_frame

import board_driver
import board_server

BOB = {"agent": "bob", "name": "Bob", "problem": "", "about": "Each turn costs coins."}
OLD = "The board runs Bob from Bob Shell 2.2.0 on. Update Bob the way your company or IBM's page (https://bob.ibm.com/download) says"
SEE = """
const see = () => ({ form: !byId("newForm").hidden, heading: byId("nsHeading").textContent,
  empty: (document.querySelector("#streams .empty") || {}).textContent, wide: document.documentElement.scrollWidth, cog: !byId("bobAloneRow").hidden });
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class FirstCardTest(unittest.TestCase):
    def probe(self, script, width=1280, streams=(), settings=None, drivable=BOB, home="bob", sessions=(), records=None):
        meta = [dict(settings, id="settings")] if settings is not None else []
        fixture = {"docs": {"streams": list(streams), "items": [], "talk": [], "meta": meta},
                   "listening": {"sessions": list(sessions), "home": home, "records": records or {}, "drive": {}, "drivable": {"bob": drivable}}}
        return probe_in_frame(self, width, fixture, SEE + script, ["--virtual-time-budget=20000"])

    def test_a_new_board_has_the_form_open_and_asks_nothing(self):
        for width in (1280, 390):
            result = self.probe('byId("cog").click(); await wait(30); const now = see(), info = !byId("homeInfo").hidden; byId("homeInfo").click(); finish(Object.assign(now, { info, about: byId("sessionBody").textContent }));', width)
            self.assertEqual((result["form"], result["heading"], result["empty"], result["cog"]),
                             (True, "Write your first card: what should Bob do in this project?", "No cards yet. Bob starts on a card as soon as you send it.", True))
            self.assertEqual((result["info"], result["about"]), (True, "The board runs it. Each turn costs coins.No conversation is recorded for this session yet."))
            self.assertLessEqual(result["wide"], width)
            self.assertEqual([c for c in result["calls"] if "settings" in c[0]], [])

    def test_a_bob_the_board_cannot_run_or_did_not_look_at(self):
        cases = {"not looked at yet": ({"drivable": dict(BOB, problem=None)}, "."), "too old": ({"drivable": dict(BOB, problem=OLD)}, ". " + OLD + "."),
                 "another home": ({"home": "island"}, None), "a home that listens": ({"sessions": ["bob"]}, None)}
        for name, (case, more) in cases.items():
            result = self.probe("finish(see());", **case)
            self.assertEqual(result["form"], more is not None, name)  # elsewhere the session adds the first cards
            if more:
                self.assertEqual(result["empty"].strip(), "No cards yet. Bob reads a card at its next prompt in this folder" + more, name)

    def test_a_board_with_cards_keeps_its_form_shut(self):
        result = self.probe("finish(see());", streams=[card("w1", 1, "idle")])
        self.assertEqual((result["form"], result["heading"]), (False, "New work stream"))

    def test_a_cancelled_form_stays_shut_and_the_page_says_where_it_is(self):
        result = self.probe('byId("nsCancel").click(); render(); await wait(30); const shut = see(); openNewForm(); finish({ shut, open: see() });')
        self.assertEqual((result["shut"]["form"], result["shut"]["empty"]),
                         (False, "No cards yet. The plus button in the header opens the form for the first one. Bob starts on a card as soon as you send it."))
        self.assertTrue(result["open"]["form"])

    def test_the_first_card_does_not_say_it_waits_once_the_board_runs_bob(self):
        for on, summary in ((True, "Opened by you."), (False, "Opened by you. Waiting for Bob to pick it up.")):
            result = self.probe('byId("nsTitle").value = "A page"; byId("nsText").value = "Make a page"; byId("nsSend").click(); await wait(200); finish(see());', drivable=dict(BOB, problem="" if on else OLD))
            self.assertEqual([c[1][0]["data"]["summary"] for c in result["calls"] if c[0] == "batch"], [summary])

    def test_a_send_with_a_box_left_empty_says_which(self):
        result = self.probe("""
const said = async () => { byId("nsSend").click(); await wait(50); return [byId("nsFiles").textContent, document.activeElement.id]; };
const both = await said(); type(byId("nsText"), "Make a page"); const title = await said();
type(byId("nsText"), ""); type(byId("nsTitle"), "A page"); const text = await said(); const before = calls.filter(c => c[0] === "batch").length;
type(byId("nsText"), "Make a page"); byId("nsSend").click(); await wait(200);
finish({ both, title, text, before, after: byId("nsFiles").textContent, sent: !see().form });
""")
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

    def test_on_windows_the_dot_gives_three_lines(self):
        lines = ["curl x -o f", "less f", "cd /work && sh f --agent bob"]
        result = self.probe("""
const ping = (version, published) => ({ version: "0.46.0", published, clone: { folder: "/app", version, commands: %s, shell: "Git Bash" } });
finish({ published: updateState(ping("0.46.0", "0.47.0"), "0.46.0"), installed: updateState(ping("0.47.0", "0.47.0"), "0.46.0") });
""" % json.dumps(lines))
        self.assertEqual((result["published"]["commands"], result["installed"]["commands"]), (lines, lines))
        self.assertIn("To update, run these three, one after the other, in Git Bash.", result["published"]["more"])
        self.assertIn("river-board 0.47.0 is installed and this board's server runs 0.46.0. Run these three, one after the other, in Git Bash.", result["installed"]["more"])


class AgentLookTest(unittest.TestCase):
    """The server looks at the version of the home session's Bob, and tells the page."""

    def test_the_page_is_told_and_an_update_is_seen(self):
        folder = Path(tempfile.mkdtemp(prefix="board-look-"))
        bob = folder / "bin" / "bob"
        bob.parent.mkdir()
        bob.write_text("#!/bin/sh\nexit 1\n")
        bob.chmod(0o755)
        bobs_package(bob, "2.1.0")
        (folder / "board.json").write_text(json.dumps({"mode": "local", "title": "T", "session": "bob"}))
        told = []
        with mock.patch.dict(os.environ, {"PATH": str(bob.parent) + ":/usr/bin:/bin", "RIVER_BOARD_DIGEST_CARD": "off", "RIVER_BOARD_RUN_AGENTS": ""}), mock.patch.object(board_driver, "AGENT_LOOK_SECONDS", 0.05):
            store = board_server.Store(folder / "data", folder / "board.json")
            store.driver = board_driver.Driver(store, folder, folder)
            store.broadcast = lambda text: told.append(json.loads(text.split("data: ", 1)[1]))
            store.announce_listening()
            store.driver.look_at_agents()
            board_driver.threading.Thread(target=store.driver.look_again, daemon=True).start()
            deadline = time.time() + 20
            bobs_package(bob, "2.2.0")
            while len(told) < 3 and time.time() < deadline:
                time.sleep(0.02)
        self.assertEqual([note["drivable"]["bob"]["problem"] for note in told], [None, OLD, ""])


if __name__ == "__main__":
    unittest.main()
