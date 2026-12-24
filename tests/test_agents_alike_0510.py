"""Tests of what the page and the phone say for each agent alike (W20.40): who runs, reads and waits by its own name, and what
only Claude Code has only with it. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_agents_alike_0510.py
"""

import json
import unittest
from unittest import mock

from test_board import CHROME, wait_until
from test_antigravity_0490 import AntigravityTest
from test_layout_0380 import card
from test_driver_0420 import DriverTest
from test_driver_page_0420 import LINE, NOTE
import test_antigravity_page_0490 as antigravity_page
import test_bob_alone_0440 as bob_page

import agent
import agent_antigravity
import board_driver
import board_platform
import board_server
import board_unable
from acp_client import AgentError

LONG_AGO = "2026-12-01T09:00:00Z"
NIGHTLY = {"every": "daily", "at": "09:00", "tz": "UTC"}


class AbilitiesTest(unittest.TestCase):
    def test_only_an_agent_that_has_them_shows_the_phone_and_the_meters(self):
        found = {name: agent.abilities(adapter) for name, adapter in agent.AGENTS.items()}
        self.assertEqual(found.pop("claude"), {"phone": True, "meters": True})
        self.assertEqual(set(found), {"bob", "antigravity", "codex"})
        for name, abilities in found.items():
            self.assertEqual(abilities, {"phone": False, "meters": False}, name)
        self.assertEqual({key: board_server.resume_fields("x", "bob", None)[key] for key in ("phone", "meters")}, {"phone": False, "meters": False})

    def test_every_agent_the_board_runs_gives_the_line_that_opens_its_conversation(self):
        for name, command in (("bob", "bob --resume abc"), ("antigravity", "agy --conversation abc"), ("codex", "codex resume abc")):
            adapter = agent.AGENTS[name]
            self.assertEqual((adapter.resume_command("abc"), adapter.resume_command("abc", "/a b")), (command, "cd '/a b' && " + command))
            with mock.patch.object(board_platform, "windows", lambda: True):
                self.assertEqual(adapter.resume_command("abc", "C:\\a b"), 'cd /d "C:\\a b" && ' + command)


BOBS_ERROR = 'BudgetExceededError: {"title":"Budget Exceeded","description":"You have used up your 100 Bobcoins."}'
GOOGLES_ERROR = "You have exhausted your quota on this model. Resets 17:00."


class UnableTest(unittest.TestCase):
    def test_the_four_are_said_alike_for_each_agent(self):
        for why in board_unable.WHYS:
            asks = {}
            for adapter in board_driver.driven_adapters():  # so that one that joins says them too
                item = board_unable.item(adapter, why, "1.0")
                self.assertEqual((item["kind"], item["options"]), ("action", ["Try again", "Leave it"]))
                words = json.dumps([item["title"], item["blocks"]])
                for own, common in ((adapter.INSTALL_HINT, "<how>"), (adapter.DRIVE_UPDATE, "<update>"), ('"v": "' + adapter.DRIVE_SIGN_IN + '"', "<sign in>"), (adapter.SHORT_NAME, "<name>"),
                                    (".".join(map(str, adapter.DRIVE_MIN_VERSION)), "<version>")):
                    words = words.replace(own, common)
                asks[adapter.NAME] = words
                self.assertTrue(adapter.DRIVE_QUOTA.pattern and adapter.DRIVE_BUSY_DO, adapter.NAME)
            self.assertGreaterEqual(set(asks), {"bob", "antigravity", "codex"})
            self.assertEqual(len(set(asks.values())), 1, asks)

    def test_which_errors_are_a_used_up_quota(self):
        said = lambda name, text, code=-32603: board_unable.why(agent.AGENTS[name], AgentError({"code": code, "message": "Internal error", "data": {"details": text}}))
        self.assertEqual([said("bob", BOBS_ERROR), said("bob", BOBS_ERROR.replace("BudgetExceeded", "TrialExpired")), said("bob", "Task x is currently running"), said("bob", "x", -32000)], ["quota", "quota", "", "signin"])
        for text in (GOOGLES_ERROR, "You've reached your quota limit. Resets 5pm.", "Model quota reached", "rpc error: code = RESOURCE_EXHAUSTED"):
            self.assertEqual(said("antigravity", text), "quota", text)
        self.assertEqual([said("antigravity", "disk quota exceeded"), said("antigravity", "the model is gone")], ["", ""])
        self.assertEqual([agent.AGENTS["bob"].error_words(text) for text in (BOBS_ERROR, "Boom: {no json}", "plain")], ["You have used up your 100 Bobcoins.", "Boom: {no json}", "plain"])


class BobsQuotaTest(DriverTest):
    def test_a_used_up_quota_waits_for_the_person(self):
        used_up = {"error": {"code": -32603, "message": "Internal error", "data": {"details": BOBS_ERROR}}}
        self.plan([{"say": "Hm"}, used_up], [used_up], [{"say": "Now it went."}])
        note = self.note("Go")
        ask, item = self.the_ask("Bob's quota is used up")
        self.assertEqual(item["blocks"][1]["v"], "Bob said: You have used up your 100 Bobcoins.")
        self.assertNotIn("{", json.dumps([block["v"] for block in item["blocks"]]))
        self.stays(lambda: len(self.log("prompt")) == 1)  # nothing runs until the person says so
        self.answer(ask, "Try again")
        self.assertTrue(wait_until(lambda: self.asks() and self.asks()[0][0] != ask, 10), self.log())
        self.answer(self.asks()[0][0], "Try again")
        self.closed(note)
        self.assertEqual(self.lines()[-1]["text"], "Now it went.")

    def test_leave_it_drops_what_waited_for_the_sign_in(self):
        self.flag("signed_out")
        note = self.note("Go")
        ask, _ = self.the_ask("Sign in to Bob")
        self.answer(ask, "Leave it")
        self.closed(note, ask)
        self.assertEqual((self.log("prompt"), self.state()), ([], "idle"))


class AntigravitysQuotaTest(AntigravityTest):
    def test_a_used_up_quota_waits_for_the_person(self):
        self.script([{"error": {"code": -32603, "message": GOOGLES_ERROR}}], [{"say": "Now it went."}])
        note = self.write("Go")
        (ask, item), = self.open_asks()
        self.assertEqual((item["title"], item["blocks"][1]["v"]), ("Antigravity's quota is used up", "Antigravity said: " + GOOGLES_ERROR))
        self.answer(ask, "Try again")
        self.closed(note)
        self.assertEqual(self.lines("agy")[-1]["text"], "Now it went.")


class ChangedFilesTest(DriverTest):
    def edit(self, number, path, kind="edit", ends="completed"):
        """A tool of Bob's own that needs no question, with the messages his shell sends for it."""
        call = {"toolCallId": "e" + str(number), "title": "Editing", "kind": kind, "rawInput": {"path": path}, "locations": [{"path": path}]}
        return [{"send": dict(call, sessionUpdate="tool_call", status="pending")}, {"send": {"sessionUpdate": "tool_call_update", "toolCallId": call["toolCallId"], "status": "in_progress"}},
                {"send": {"sessionUpdate": "tool_call_update", "toolCallId": call["toolCallId"], "status": ends}}]

    def test_the_files_bob_changed_are_named_once_each(self):
        inside = lambda name: str(self.project / name)
        self.plan([*self.edit(1, inside("auth/a.txt")), {"tool": "make"}, *self.edit(2, inside("auth/a.txt")), *self.edit(3, "/etc/hosts", ends="failed"), *self.edit(4, inside("b.txt"), "read"),
                   *self.edit(5, inside("old.txt"), "delete"), {"say": "Done."}])
        self.put("streams", "card", "update", title="Go")
        self.closed(self.note("Go"))
        self.assertEqual(self.lines()[-1]["ran"], {"n": 3, "commands": ["changed auth/a.txt", "make", "deleted old.txt"], "others": 2})


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class NamesTest(unittest.TestCase):
    fixture, probe = bob_page.BobAlonePageTest.fixture, bob_page.BobAlonePageTest.probe

    def test_a_card_the_board_runs_has_no_session_that_listens(self):
        look = 'expanded.w1 = true; tabs.w1 = "updates"; render(); await wait(50); finish({ text: byId("streams").textContent });'
        runs = self.probe(self.fixture(home="home", agent={"name": "Claude", "repliesThroughHooks": False}), look)["text"]
        self.assertIn("The board runs Bob here: what you write starts a turn.", runs)
        self.assertNotIn("Session bob is listening", runs)
        reads = self.probe(self.fixture(on=False, home="home", agent={"name": "Claude", "repliesThroughHooks": False}), look)["text"]
        self.assertIn("Session bob reads replies at its next prompt.", reads)

    def test_a_due_run_waits_for_the_agent_by_its_name(self):
        due = lambda owner: card("w1", 1, "parked", owner=owner, waitingOn="the next run", due=LONG_AGO, atDue="check", repeat=NIGHTLY)
        look = 'finish({ note: recurringNote(state.streams[0]) });'
        self.assertIn("Bob runs it at its next prompt.", self.probe(self.fixture(streams=[due("bob")]), look)["note"])
        fixture = self.fixture(streams=[due("home")], home="home", records={}, agent={"name": "Claude", "repliesThroughHooks": False})
        self.assertIn("Waiting for Claude to run it.", self.probe(fixture, look)["note"])

    def test_the_meters_and_compact_are_claude_codes(self):
        """Beside another home agent Claude's quota is named as Claude's, no line says how to turn the meters on, and nothing offers Compact."""
        look = """
const at = new Date().toISOString(), limit = { id: "5h", label: "5 hours", used: 20, even: null, resets: null, forecast: { state: "unknown", at: null }, at, amount: null };
const show = (limits) => { usage = { agents: [{ agent: "claude", name: "Claude", note: "", limits }], burn: null, sessions: [{ name: listening.home, agent: "claude", home: true, context: 50, contextAt: at, now: 0, today: 0, coins: null, helpers: null, compact: true }] }; showUsage(true); };
show([]); const off = !byId("metersHint").hidden || byId("meters").innerText.includes("Meters off");
show([limit]); finish({ off, compact: !!document.querySelector("#usagePanel .compact"), strip: byId("usageOpen").title.split("\\n")[0] });"""
        for on in (True, False):
            result = self.probe(self.fixture(on=on), look)
            self.assertEqual((result["off"], result["compact"], result["strip"]), (False, False, "Claude: 20% of 5 hours"))
        result = self.probe(self.fixture(home="home", records={}, agent={"name": "Claude", "repliesThroughHooks": False, "phone": True, "meters": True}), look)
        self.assertEqual((result["off"], result["compact"], result["strip"]), (True, True, "Claude: 20% of 5 hours"))

    def test_the_i_of_antigravity_says_why_it_does_not_explain(self):
        for name, adapter in agent.AGENTS.items():
            self.assertEqual(hasattr(adapter, "closed_mode"), name == "bob", name)
        self.assertIn("Explain and the written overview do not run through Antigravity: ", agent_antigravity.DRIVE_INFO)
        self.assertNotIn("Explain", agent_antigravity.DRIVE_ABOUT)  # not on the way to a first note

    def test_a_busy_conversation_says_which_since_when_and_what_to_do(self):
        look = 'expanded.w1 = true; tabs.w1 = "talk"; render(); await wait(50); finish({ row: byId("talk-w1").querySelector(".row").textContent });'
        for name, fixture in (("bob", self.fixture()), ("antigravity", antigravity_page.AntigravityPageTest.fixture(self))):
            adapter = agent.AGENTS[name]
            fixture["docs"].update(items=[NOTE], talk=[LINE])
            fixture.setdefault("ping", {})
            fixture["listening"]["drive"] = {name: {"state": "busy", "line": adapter.DRIVE_BUSY_LINE, "cards": ["w1"], "since": "2026-12-01T14:05:00Z", "do": adapter.DRIVE_BUSY_DO}}
            row = self.probe(fixture, look)["row"]
            self.assertRegex(row, "^" + adapter.DRIVE_BUSY_LINE + r" since .*14:05.*\. " + adapter.DRIVE_BUSY_DO + ", and the board goes on by itself.$")

    def test_a_phone_page_from_before_says_who_would_have_to_read_it(self):
        result = self.probe(self.fixture(meta=[{"id": "mirror", "wanted": True, "state": "off"}]), 'mirrorRefused = true; drawMirror(); finish({ hint: byId("mirrorHint").textContent });')
        self.assertEqual(result["hint"], "Bob has no phone page. Your choice is kept until Claude Code has the home session.")


if __name__ == "__main__":
    unittest.main()
