"""Tests of the page on a board with IBM Bob alone (0.44.0): what it calls the agent, Explain through Bob, the overview's
button, the update dot of a git clone, and what the settings menu offers. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_bob_alone_0440.py
"""

import json
import unittest

from test_board import CHROME
from test_layout_0380 import card, probe_in_frame

BOB = {"setting": "runBob", "name": "Bob"}
RECORDS = {"b0b0b0b0-1": {"agent": "bob", "agentName": "IBM Bob", "folder": "/work/app", "folderSession": "bob", "prompt": "2026-12-01T09:00:00Z", "names": {},
                          "repliesThroughHooks": True, "resume": "", "shortName": "Bob", "drive": BOB}}
INSTALLED = {"bob": {"key": "bob", "name": "Bob", "setting": "runBob"}, "claude": {"key": "claude", "name": "Claude", "setting": None}}
SHOWN = """
const words = () => { const seen = []; const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) { const n = walk.currentNode, e = n.parentElement; if (e.closest("script, style, template")) continue; seen.push(n.textContent); }
  for (const e of document.querySelectorAll("[title], [placeholder], [aria-label]")) seen.push(e.title, e.placeholder || "", e.getAttribute("aria-label") || ""); return seen; };
const visible = (e) => !!e && e.getClientRects().length > 0;
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class BobAlonePageTest(unittest.TestCase):
    def fixture(self, on=True, streams=None, home="bob", records=RECORDS, meta=(), items=(), ping=None, drive=None, agent=None):
        ping = dict({"version": "0.44.0", "installed": None, "published": None, "clone": None, "explain": {"by": "bob", "gone": None, "installed": [INSTALLED["bob"]]}}, **(ping or {}))
        return {"docs": {"streams": [card("w1", 1, "idle", owner="bob", blocks=[{"t": "p", "v": "The gate waits."}])] if streams is None else streams,
                         "items": list(items), "talk": [], "meta": [{"id": "settings", "runBob": on}, *meta]}, "ping": ping,
                "listening": {"sessions": [], "home": home, "records": records, "drive": drive or {}, "drivable": {"bob": BOB}, "agent": agent or {"name": "Bob", "repliesThroughHooks": True}}}

    def probe(self, fixture, script, width=1280):
        ready = "window.board.version = '0.44.0'; window.board.ping = async () => (" + json.dumps(fixture["ping"]) + "); checkInstalled(); await wait(50); listeningChanged(" + json.dumps(fixture["listening"]) + ");\n"
        return probe_in_frame(self, width, fixture, SHOWN + ready + script, ["--virtual-time-budget=90000"])

    def test_nothing_on_the_page_names_claude_or_its_commands(self):
        # The one line that says what is missing without Claude Code may name it.
        script = """
window.board.meters = async () => ({}); meters = {}; drawMeters();
byId("newStream").click(); byId("addCard").click(); byId("nsRepeat").click();
byId("cog").click(); await wait(50);
expanded.w1 = true; render();
finish({ named: words().filter(w => /claude|\\/board\\b|\\/plugin|reload-plugins|\\/compact/i.test(w)), needs: byId("phoneNeedsClaude").textContent, phone: visible(byId("mirrorWanted")),
  send: byId("nsSend").textContent, repeat: byId("nsRepeatWords").textContent, empty: (document.querySelector("#streams .empty") || {}).textContent, away: byId("listening").title });
"""
        for streams in (None, []):
            result = self.probe(self.fixture(on=False, streams=streams), script)
            hidden_phone = [w for w in result["named"] if w != result["needs"] and "claude.ai" not in w]
            self.assertEqual((hidden_phone, result["phone"]), ([], False), result)
            self.assertEqual((result["send"], result["repeat"]), ("Send to Bob", "New recurring card: Bob runs it at its first prompt after each due time"))
        self.assertEqual(result["empty"], "No cards yet. Bob reads a card at its next prompt in this folder. With “Let the board run Bob” in the settings menu it starts at once.")
        self.assertEqual(result["away"], "No session is listening. Replies are read at Bob's next turn.")

    def test_a_board_of_codex_with_no_conversation_yet_names_codex(self):
        fixture = self.fixture(streams=[card("w1", 1, "idle")], home="app", records={}, agent={"name": "Codex", "repliesThroughHooks": True}, ping={"explain": {"by": None, "installed": []}})
        result = self.probe(fixture, """openNewForm(); expanded.w1 = true; render(); openExplain("w1", "The gate waits.", "x");
finish({ send: byId("nsSend").textContent, note: byId("explainNote").textContent, off: byId("explainThis").disabled });""")
        self.assertEqual(result["send"], "Send to Codex")
        self.assertIn("the board found neither on this computer", result["note"])
        self.assertTrue(result["off"])

    def test_with_claude_code_the_page_says_what_it_said(self):
        fixture = self.fixture(on=False, streams=[card("w1", 1, "idle")], home="home", records={}, agent={"name": "Claude", "repliesThroughHooks": False}, ping={"explain": {"by": "claude", "installed": [INSTALLED["claude"]]}})
        result = self.probe(fixture, """openNewForm(); byId("cog").click(); await wait(50); openExplain("w1", "The gate waits.", "x");
finish({ send: byId("nsSend").textContent, repeat: byId("nsRepeatWords").textContent, phone: byId("phoneSettings").hidden, needs: byId("phoneNeedsClaude").hidden,
  note: byId("explainNote").hidden, off: byId("explainThis").disabled, choice: byId("explainWith").hidden, run: byId("runBobRow").hidden });""")
        self.assertEqual(result, dict(result, send="Send to Claude", repeat="New recurring card: Claude runs it on a schedule", phone=False, needs=True, note=True, off=False, choice=True, run=True))

    def test_explain_says_what_it_costs_and_shows_the_cost(self):
        result = self.probe(self.fixture(), """
window.board.explain = async () => ({ terms: [], summary: "It waits for the gate.", by: "Bob", cost: 0.0177, at: "2026-12-01T10:00:00Z", cached: false });
expanded.w1 = true; render();
const ask = document.querySelector("#streams .askbtn"), hint = ask.title; ask.click();
const note = byId("explainNote").textContent; byId("explainThis").click(); await wait(100);
finish({ hint, note, body: byId("explainBody").textContent, off: byId("explainAsk").disabled });""")
        self.assertEqual(result["hint"], "Explain this. Bob runs a turn for it, which costs coins.")
        self.assertEqual(result["note"], "Bob explains in a turn of its own, which costs coins. It has no tools in it.")
        self.assertEqual((result["body"], result["off"]), ("What this saysIt waits for the gate.Explained by Bob, cost 0.02.", False))

    def test_switched_off_explain_and_the_overview_offer_the_switch(self):
        result = self.probe(self.fixture(on=False), """
openExplain("w1", "The gate waits.", "x");
const box = byId("explainNote"), explain = [box.textContent, byId("explainThis").disabled, byId("explainAsk").disabled];
button(box, "Let the board run Bob").click(); await wait(30);
const part = writtenOverview(), write = part.querySelector("#overviewWrite");
finish({ explain, overview: part.querySelector("#overviewOff").textContent, off: write.disabled, title: write.title });""")
        self.assertEqual(result["explain"], ["Explain runs a turn of Bob, which costs coins. First let the board run Bob.Let the board run Bob", True, True])
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "set meta/settings"], [{"runBob": True}])
        self.assertEqual((result["overview"], result["off"]), ("Bob writes it in a turn the board starts, which costs coins. First let the board run Bob.Let the board run Bob", True))
        self.assertIn("Ask Bob to write", result["title"])

    def test_the_choice_of_who_explains(self):
        both = {"by": "claude", "installed": [INSTALLED["claude"], INSTALLED["bob"]]}
        result = self.probe(self.fixture(streams=[card("w1", 1, "idle")], home="home", records={}, agent={"name": "Claude", "repliesThroughHooks": False}, ping={"explain": both}, on=False), """
byId("cog").click(); await wait(50);
const box = byId("explainWith"), before = [[...box.children].map(b => b.textContent + " " + b.getAttribute("aria-pressed")), byId("runBobRow").hidden, visible(box)];
button(box, "Bob").click(); await wait(50);
finish({ before, after: [[...box.children].map(b => b.textContent + " " + b.getAttribute("aria-pressed")), byId("runBobRow").hidden] });""")
        self.assertEqual((result["before"], result["after"]), ([["Claude true", "Bob false"], True, True], [["Claude false", "Bob true"], False]))
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "set meta/settings"], [{"explainWith": "bob"}])

    def test_a_chosen_explainer_that_is_gone_is_said_and_the_other_offered(self):
        gone = {"by": None, "gone": "Claude", "installed": [INSTALLED["bob"]]}
        result = self.probe(self.fixture(ping={"explain": gone}), """
window.board.explain = record("explain", { terms: [], summary: "Yes.", by: "Bob", cost: 0.02, at: "2026-12-01T10:00:00Z" });
byId("cog").click(); const menu = [visible(byId("explainWith")), byId("explainWith").textContent]; byId("cog").click();
openExplain("w1", "The gate waits.", "x");
const box = byId("explainNote"), before = [box.textContent, byId("explainThis").disabled];
button(box, "Explain with Bob").click(); await wait(50);
const after = [box.textContent, byId("explainThis").disabled]; byId("explainThis").click(); await wait(50);
finish({ menu, before, after });""")
        self.assertEqual(result["menu"], [True, "Bob"])
        self.assertEqual(result["before"], ["Claude, which you chose to explain, was not found on this computer.Explain with Bob", True])
        self.assertEqual(result["after"], ["Bob explains in a turn of its own, which costs coins. It has no tools in it.", False])
        self.assertEqual([c[1] for c in result["calls"] if c[0] in ("set meta/settings", "explain")], [{"explainWith": "bob"}, {"stream": "w1", "text": "The gate waits.", "by": "bob"}])

    def test_the_overview_of_a_session_the_board_runs(self):
        asked = {"id": "overview", "request": 1, "requestedAt": "2026-12-01T09:59:00Z", "requestWindow": "today", "requestedBy": "page"}
        look = "const o = state.meta.find(m => m.id === 'overview'); if (o && !o.saved) o.requestedAt = new Date().toISOString(); const part = writtenOverview(); finish({ text: part.textContent, off: part.querySelector('#overviewWrite').disabled });"
        taken = dict(asked, turn={"request": 1, "at": "2026-12-01T09:59:01Z", "error": None})
        for doc, said in ((asked, "The board starts Bob."), (taken, "Bob is writing it.")):
            result = self.probe(self.fixture(meta=[doc]), look)
            self.assertIn(said, result["text"])
            self.assertTrue(result["off"])
        saved = {"id": "overview", "request": 1, "handled": 1, "saved": {"today": {"text": "W1 moved.", "at": "2026-12-01T10:00:00Z", "by": "bob", "cards": 1, "cost": 0.13}}}
        self.assertIn("by bob, from 1 card, cost 0.13,", self.probe(self.fixture(meta=[saved]), look)["text"])
        # A turn that gave none: why, at the button, which can be pressed again; the text saved before stays. No card is needed.
        failed = dict(saved, request=2, handled=2, turn={"request": 2, "error": "Bob stopped early: max_tokens."})
        result = self.probe(self.fixture(meta=[failed], streams=[]), look)
        self.assertIn("No new overview. Bob stopped early: max_tokens.", result["text"])
        self.assertIn("W1 moved.", result["text"])
        self.assertFalse(result["off"])
        self.assertNotIn("No new overview", self.probe(self.fixture(meta=[dict(failed, request=3, handled=3)]), look)["text"])  # a later one worked

    def test_the_update_dot_of_a_clone(self):
        commands = ["git -C /home/me/cc-plugins pull", "python3 /home/me/cc-plugins/plugins/river-board/skills/board/board.py init --agent bob --yes"]
        look = """
const wrap = byId("updateWrap"), dot = [wrap.hidden, byId("updateTip").textContent, byId("updateDot").className]; window.board.changelog = async () => [];
if (!wrap.hidden) { byId("updateDot").click(); await wait(50); }
finish({ dot, notice: byId("newsNotice").textContent, boxes: [...byId("newsNotice").querySelectorAll("pre")].map(p => p.textContent), news: byId("newsDialog").open, page: document.querySelector(".newtag") !== null });"""
        clone = lambda version: {"folder": "/home/me/cc-plugins", "version": version, "commands": commands}
        same = self.probe(self.fixture(ping={"clone": clone("0.44.0"), "published": "0.44.0"}), look)
        self.assertTrue(same["dot"][0])
        newer = self.probe(self.fixture(ping={"clone": clone("0.44.0"), "published": "0.99.0"}), look)
        self.assertEqual(newer["dot"][:2], [False, "river-board 0.99.0 is published. To update, run in a terminal: " + commands[0] + ", then " + commands[1]])
        self.assertIn("published", newer["dot"][2])
        self.assertEqual((newer["boxes"], newer["news"]), (commands, True))
        self.assertIn("is published, and this board runs 0.44.0. To update, run these two in a terminal.", newer["notice"])
        pulled = self.probe(self.fixture(ping={"clone": clone("0.99.0"), "published": "0.99.0"}), look)
        self.assertEqual(pulled["boxes"], commands[1:])
        self.assertIn("is in your clone", pulled["notice"])


if __name__ == "__main__":
    unittest.main()
