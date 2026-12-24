"""Tests of First steps (board_steps.py and the page's panel): each agent's steps, the ticks, when the panel shows and goes.
The page runs whole in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_first_steps.py
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_board import CHROME, SKILL
from test_layout_0380 import card, probe_in_frame

sys.path.insert(0, str(SKILL))
import agent  # noqa: E402
import board_driver  # noqa: E402
import board_server  # noqa: E402
import board_steps  # noqa: E402

PROJECT = Path("/work/Dana's shop")
AT = "2026-12-24T18:00:00Z"
SID = "0a1b2c3d-0000-4000-8000-000000000001"
DRIVABLE = {name: {"agent": name, "name": agent.AGENTS[name].SHORT_NAME, "problem": "", "about": "Each turn costs."} for name in ("bob", "antigravity")}
SEE = """
const panels = () => [...document.querySelectorAll("#firstSteps .firststeps")].filter(() => !byId("firstSteps").hidden).map(p => ({ agent: p.dataset.agent, title: p.querySelector("h3").textContent,
  marks: [...p.querySelectorAll(".stepmark")].map(m => m.textContent), commands: [...p.querySelectorAll("pre")].map(c => c.textContent), copies: p.querySelectorAll(".copy").length }));
const empty = () => { const line = document.querySelector("#streams > .empty"); return !!line && !line.hidden; };
const hear = async (record, sessions) => { window.listen(Object.assign({}, listening, { records: record ? { "%s": record } : {}, sessions: sessions || [] })); await wait(30); };
window.listen = listeningChanged;
""" % SID


def steps_for(home):
    """What the server sends on a board made for that agent."""
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "board.json").write_text(json.dumps({"session": home}))
        store = board_server.Store(Path(folder) / "data", Path(folder) / "board.json")
        return board_steps.for_page(store, PROJECT)


class StepsTest(unittest.TestCase):
    def test_the_board_is_for_the_agent_behind_its_home_session(self):
        with mock.patch.dict(os.environ, {agent.VARIABLE: "claude"}):
            for home, wanted in (("claude", "claude"), ("codex", "codex"), ("bob", "bob"), ("antigravity", "antigravity"), ("island", "claude")):
                self.assertEqual(steps_for(home)["home"], wanted)
        with mock.patch.dict(os.environ, {agent.VARIABLE: "codex"}):
            self.assertEqual(steps_for("island")["home"], "codex")

    def test_the_conversation_behind_the_home_session_tells_before_its_name(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "board.json").write_text(json.dumps({"session": "bob"}))
            store = board_server.Store(Path(folder) / "data", Path(folder) / "board.json")
            store.driver = board_driver.Driver(store, Path(folder), Path(folder))
            store.records[SID] = {"agent": "claude", "names": {"bob": {"heard": AT}}}
            self.assertEqual(board_steps.for_page(store, PROJECT)["home"], "claude")

    def test_the_steps_of_each_agent(self):
        sent = steps_for("bob")["agents"]
        commands = {name: [step["command"] for step in sent[name]["steps"] if step["command"]] for name in sent}
        there = "cd '/work/Dana'\"'\"'s shop' && "
        self.assertEqual(commands, {"claude": [there + "claude", "/board open"], "codex": [there + "codex -c sandbox_workspace_write.network_access=true", "$river-board open"], "bob": ["bob"], "antigravity": ["agy login"]})
        self.assertEqual([step["tick"] for step in sent["codex"]["steps"]], ["hook", "hook", "hook", "card"])
        # On another agent's board Bob has no tab before he was started there once.
        self.assertEqual([step["command"] for step in steps_for("claude")["agents"]["bob"]["steps"]], [there + "bob", "/river-board:board open"])
        self.assertIn("the tab antigravity", steps_for("claude")["agents"]["antigravity"]["steps"][0]["text"])

    def test_the_page_hears_them_with_the_sessions(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "board.json").write_text(json.dumps({"session": "codex"}))
            store = board_server.Store(Path(folder) / "data", Path(folder) / "board.json")
            told = []
            store.broadcast = lambda text: told.append(json.loads(text.split("data: ", 1)[1]))
            store.note_hook(SID, "start", "codex", folder)
            self.assertEqual((told[-1]["steps"]["home"], told[-1]["records"][SID]["agent"]), ("codex", "codex"))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PanelTest(unittest.TestCase):
    def probe(self, script, home="claude", streams=(), meta=(), width=1280):
        fixture = {"docs": {"streams": list(streams), "items": [], "talk": [], "meta": list(meta)},
                   "listening": {"sessions": [], "home": home, "records": {}, "drive": {}, "drivable": DRIVABLE, "agent": {"name": "Claude", "repliesThroughHooks": False}, "steps": steps_for(home)}}
        return probe_in_frame(self, width, fixture, SEE + script, ["--virtual-time-budget=20000"])

    def test_claude_gets_its_two_steps_and_a_tick_for_each(self):
        result = self.probe("""
const seen = [panels()], lines = [empty()], look = () => { seen.push(panels()); lines.push(empty()); };
await hear({ agent: "claude", start: "%s" }); look();
await hear({ agent: "claude", start: "%s", names: { claude: { heard: "%s", listening: true } } }, ["claude"]); look();
await hear({ agent: "claude", start: "%s", names: { claude: { heard: "%s" } } }); look();
finish({ seen, lines });
""" % ((AT,) * 5))
        self.assertEqual([[p["marks"] for p in panels] for panels in result["seen"]], [[["1", "2"]], [["✓", "2"]], [], []])  # a waiter that left keeps its tick
        self.assertEqual((result["seen"][0][0]["title"], result["seen"][0][0]["copies"]), ("First steps with Claude Code", 2))
        self.assertEqual(result["lines"], [False, False, True, True])  # the panel stands in place of the empty line

    def test_a_hook_of_another_agent_ticks_nothing(self):
        result = self.probe('await hear({ agent: "codex", start: "%s" }); finish({ seen: panels() });' % AT)
        self.assertEqual(result["seen"][0]["marks"], ["1", "2"])

    def test_codex_gets_three_ticks_at_its_first_hook_and_the_last_with_what_it_writes(self):
        result = self.probe("""
const seen = [panels()];
await hear({ agent: "codex", start: "%s", repliesThroughHooks: true, folderSession: "codex" }); seen.push(panels());
state.talk = [{ id: "t1", stream: "w1", who: "claude", text: "Here", sid: "%s", at: "%s" }]; render(); seen.push(panels());
finish({ seen });
""" % (AT, SID, AT), home="codex")
        self.assertEqual([[p["marks"] for p in panels] for panels in result["seen"]], [[["1", "2", "3", "4"]], [["✓"] * 3 + ["4"]], []])

    def test_an_agent_the_board_runs_has_its_form_and_the_line_to_sign_in(self):
        for home, name, sign_in in (("bob", "IBM Bob", "bob"), ("antigravity", "Google Antigravity", "agy login")):
            result = self.probe("finish({ seen: panels(), empty: empty(), form: !byId('newForm').hidden, wide: document.documentElement.scrollWidth });", home=home, width=390)
            self.assertEqual((result["seen"][0]["marks"], result["seen"][0]["commands"]), (["1"], [sign_in]), name)
            self.assertEqual((result["form"], result["empty"]), (True, True))
            self.assertLessEqual(result["wide"], 390)

    def test_a_board_with_a_card_shows_none_until_the_menu_opens_them(self):
        result = self.probe("""
const before = panels(); byId("cog").click(); await wait(30); const button = !byId("stepsOpen").hidden; byId("stepsOpen").click(); await wait(30);
const open = panels(), menu = byId("menu").hidden; document.querySelector("#firstSteps button").click(); await wait(30);
finish({ before, button, open, menu, after: panels(), wrote: calls.filter(c => JSON.stringify(c).includes("meta/steps")).length });
""", streams=[card("w1", 1, "idle")])
        self.assertEqual((result["before"], result["button"], [p["agent"] for p in result["open"]], result["menu"], result["after"]), ([], True, ["claude"], True, []))
        self.assertEqual(result["wrote"], 0)

    def test_close_is_kept_on_the_board(self):
        result = self.probe("""
document.querySelector("#firstSteps button").click(); await wait(100); finish({ seen: panels() });
""")
        written = [data for what, data in result["calls"] if what == "set meta/steps"]
        self.assertEqual(([list(data["closed"]) for data in written]), [["claude"]])
        closed = [{"id": "steps", "closed": {"claude": AT}}]
        result = self.probe("finish({ seen: panels(), empty: empty() });", meta=closed)
        self.assertEqual((result["seen"], result["empty"]), ([], True))

    def test_an_agent_that_came_later_has_its_steps_beside_the_cards(self):
        added = lambda **closed: [{"id": "steps", "added": {"codex": AT}, "closed": closed}]
        see = "finish({ seen: panels().map(p => p.agent) });"
        cards = [card("w1", 1, "idle")]
        self.assertEqual(self.probe(see, streams=cards, meta=added())["seen"], ["codex"])
        self.assertEqual(self.probe(see, meta=added())["seen"], ["claude", "codex"])
        self.assertEqual(self.probe(see, streams=cards, meta=added(codex="2026-12-24T18:00:01Z"))["seen"], [])
        self.assertEqual(self.probe(see, streams=cards, meta=added(codex="2026-12-24T17:00:00Z"))["seen"], ["codex"])  # added again after it was closed


if __name__ == "__main__":
    unittest.main()
