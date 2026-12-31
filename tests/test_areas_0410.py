"""Tests of areas (river-board 0.41.0): a tab is an area with one session behind it. The rule that keeps a card's owner and
area in step, on the server; board.py's new-card, check and waiter; and the page's tabs, +, Move to board..., drop with
Undo, and an area's menu.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_areas_0410.py
"""

import json
import os
import subprocess
import sys
import unittest

import test_layout_0380
import test_team3_page
from test_board import CHROME, CLI, BoardTest, wait_until, wake_lines
from test_layout_0380 import card

LAB = {"id": "lab", "name": "Lab", "session": "beta"}
OPS = {"id": "ops", "name": "Ops", "session": "home"}


class AreaServerTest(BoardTest):
    def setUp(self):
        super().setUp()
        self.start_server()

    def areas(self, *entries):
        return self.write({"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": list(entries)}})

    def stream(self, card_id):
        data = self.call("GET", "/api/docs/streams/" + card_id)[1]["data"]
        return data.get("owner"), data.get("area")

    def put(self, card_id, op="set", **data):
        status, answer = self.write({"op": op, "collection": "streams", "doc_id": card_id, "data": data})
        self.assertEqual(status, 200, answer)

    def moved(self):
        """(card, title) of the items that wake a session for cards it got."""
        return [(doc["data"]["stream"], doc["data"]["title"]) for doc in self.call("GET", "/api/docs/items")[1]["docs"] if doc["data"]["kind"] == "moved"]


class AreaRuleTest(AreaServerTest):
    def test_a_bad_areas_document_is_refused(self):
        for bad in [dict(LAB, name=""), dict(LAB, name="  "), dict(LAB, name=" Lab"), dict(LAB, name="x" * 41), dict(LAB, session=""), dict(LAB, session=None), dict(LAB, session=["beta"]),
                    dict(LAB, id="a b"), {"id": "lab", "name": "Lab"}, dict(LAB, extra=1), "Lab"]:
            self.assertEqual(self.areas(bad)[0], 400, bad)
        self.assertEqual((self.areas(LAB, dict(LAB, id="lab2", name="LAB"))[0], self.areas(LAB, dict(LAB, name="Other"))[0]), (400, 400))
        self.assertEqual(self.write({"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [], "by": "x"}})[0], 400)
        self.assertEqual(self.areas(LAB, OPS, dict(LAB, id="long", name="x" * 40))[0], 200)

    def test_owner_and_area_stay_in_step_on_every_write(self):
        self.areas(LAB, OPS)
        self.put("a", title="A", area="Lab")
        self.assertEqual(self.stream("a"), ("beta", "Lab"))
        self.put("a", "update", area="Ops")
        self.assertEqual(self.stream("a"), ("home", "Ops"))
        self.put("a", "update", owner="beta")  # the owner alone: out of an area another session runs
        self.assertEqual(self.stream("a"), ("beta", None))
        self.put("a", "update", owner="home", area="Lab")  # both: the area decides
        self.assertEqual(self.stream("a"), ("beta", "Lab"))
        self.put("a", "update", title="Renamed")
        self.assertEqual(self.stream("a"), ("beta", "Lab"))
        # The home session's card needs no owner, and a name no entry has is a tag that decides nothing.
        self.put("b", title="B", area="Ops")
        self.put("c", title="C", area="Old tag", owner="gamma")
        self.assertEqual((self.stream("b"), self.stream("c"), self.moved()), ((None, "Ops"), ("gamma", "Old tag"), [("a", "Moved to home, to the board Ops")]))

    def test_a_change_of_the_areas_takes_their_cards_along_and_wakes_each_session_once(self):
        self.areas(LAB, OPS)
        for no, card_id in enumerate(["one", "two", "shut", "put"], 1):
            self.put(card_id, title=card_id, area="Lab", no=no, archived=card_id == "put", state="done" if card_id == "shut" else "idle")
        self.areas(dict(LAB, name="Laboratory"), OPS)
        self.assertEqual([self.stream(c) for c in ("one", "put")], [("beta", "Laboratory")] * 2)
        self.assertEqual(self.moved(), [])
        self.areas(dict(LAB, name="Laboratory", session="gamma"), OPS)
        self.assertEqual([self.stream(c) for c in ("one", "two", "shut", "put")], [("gamma", "Laboratory")] * 4)
        self.assertEqual(self.moved(), [("one", "Now gamma's: the board Laboratory (2 cards)")])
        # Closed: the cards are in their session's own board.
        self.areas(OPS)
        self.assertEqual([self.stream(c) for c in ("one", "two", "put")], [("gamma", None)] * 3)
        # A new area under a name that cards carry already takes them, and their new session wakes.
        self.put("tag", title="Tag", area="Docs", owner="beta", no=9)
        self.areas(OPS, {"id": "docs", "name": "Docs", "session": "home"})
        self.assertEqual(self.stream("tag"), ("home", "Docs"))
        self.assertEqual(sorted(self.moved()), [("one", "Now gamma's: the board Laboratory (2 cards)"), ("tag", "Now home's: the board Docs (1 card)")])

    def test_a_rename_to_a_name_other_sessions_cards_carry_is_refused(self):
        self.areas(LAB, OPS)
        self.put("one", title="One", no=1, area="Plans", owner="gamma")
        self.put("two", title="Two", no=2, area="Plans", owner="gamma", archived=True)
        self.put("own", title="Own", no=3, area="Drafts", owner="beta")
        status, answer = self.call("POST", "/api/areas", {"action": "rename", "id": "lab", "name": "Plans"})
        self.assertEqual((status, answer["error"]), (409, "2 cards of gamma carry the name Plans. Choose another name, or move them with Move to board... first"))
        self.assertEqual((self.stream("one"), self.call("GET", "/api/docs/meta/areas")[1]["data"]["areas"], self.moved()), (("gamma", "Plans"), [LAB, OPS], []))
        # The session's own cards with the name simply join.
        self.assertEqual(self.call("POST", "/api/areas", {"action": "rename", "id": "lab", "name": "Drafts"})[0], 200)
        self.assertEqual(self.stream("own"), ("beta", "Drafts"))

    def test_a_write_of_the_area_alone_that_changes_the_session_wakes_it(self):
        self.areas(LAB, OPS)
        self.put("a", title="A", no=1)
        self.put("shut", title="Shut", no=2, state="done")
        self.put("a", "update", area="Ops")
        self.put("shut", "update", area="Lab")
        self.assertEqual(self.moved(), [])
        self.put("a", "update", area="Lab")
        self.assertEqual(self.moved(), [("a", "Moved to beta, to the board Lab")])
        self.put("a", "update", owner="home")  # a session that hands a card over by its owner does so as before
        self.assertEqual(len(self.moved()), 1)

    def test_the_home_sessions_areas_follow_it_to_a_new_name(self):
        self.areas(LAB, OPS)
        self.put("plain", title="Plain", no=1, area="Ops")
        self.put("named", title="Named", no=2, area="Ops", owner="home")
        self.put("lab", title="Lab card", no=3, area="Lab")
        pointer = self.project / ".claude" / "board.json"
        sessions = lambda: {entry["name"]: entry["session"] for entry in self.call("GET", "/api/docs/meta/areas")[1]["data"]["areas"]}
        pointer.write_text(json.dumps(dict(json.loads(pointer.read_text()), session="main")))
        self.assertTrue(wait_until(lambda: sessions()["Ops"] == "main", 13), "the running server did not follow")
        self.assertEqual((sessions(), self.stream("plain"), self.stream("named"), self.stream("lab")), ({"Lab": "beta", "Ops": "main"}, (None, "Ops"), ("main", "Ops"), ("beta", "Lab")))
        self.assertEqual(self.moved(), [])
        # And a server that starts under another name.
        self.processes[0].terminate()
        self.processes[0].wait()
        pointer.write_text(json.dumps(dict(json.loads(pointer.read_text()), session="third")))
        self.start_server()
        self.assertEqual((sessions(), self.stream("named")), ({"Lab": "beta", "Ops": "third"}, ("third", "Ops")))
        self.assertEqual(self.write({"op": "set", "collection": "meta", "doc_id": "homeSession", "data": {"name": "x"}})[0], 400)

    def test_the_pages_actions_on_areas(self):
        act = lambda **body: self.call("POST", "/api/areas", body)
        status, answer = act(action="add", name=" Lab ", session="beta")
        self.assertEqual((status, answer["areas"][0]["name"], answer["areas"][0]["session"]), (200, "Lab", "beta"))
        lab = answer["areas"][0]["id"]
        self.assertEqual((act(action="add", name="lab", session="beta")[0], act(action="add", name="", session="beta")[0], act(action="add", name="X", session="")[0]), (400, 400, 400))
        self.assertEqual((act(action="rename", id="none", name="X")[0], act(action="paint", id=lab)[0]), (404, 400))
        self.assertEqual(act(action="rename", id=lab, name="Labs")[1]["areas"], [{"id": lab, "name": "Labs", "session": "beta"}])
        self.assertEqual(act(action="give", id=lab, session="home")[1]["areas"][0]["session"], "home")
        self.assertEqual(act(action="close", id=lab)[1]["areas"], [])

    def test_moving_a_card_within_a_session_writes_the_area_only_and_to_another_wakes_it(self):
        self.areas(LAB, OPS)
        self.put("top", title="Top", no=1)
        self.put("kid", title="Kid", no=1, sub=1, parent="top")
        self.put("grandkid", title="Grandkid", no=1, sub=2, parent="kid")
        self.put("shut", title="Shut", no=1, sub=3, parent="top", state="done")
        move = lambda **body: self.call("POST", "/api/move-area", body)
        self.assertEqual(move(card="top", area="ops"), (200, {"moved": ["top"], "item": None}))
        self.assertEqual((self.stream("top"), self.stream("kid"), self.moved()), ((None, "Ops"), (None, None), []))
        self.assertEqual(move(card="top", area="ops")[0], 409)
        status, answer = move(card="top", area="lab", subs=True)
        self.assertEqual((status, answer["moved"]), (200, ["top", "kid", "grandkid"]))
        self.assertEqual([self.stream(c) for c in ("top", "kid", "grandkid", "shut")], [("beta", "Lab")] * 3 + [(None, None)])
        self.assertEqual(self.moved(), [("top", "Moved to beta from home, to the board Lab with 2 sub-cards")])
        self.assertEqual(self.call("GET", "/api/docs/items/" + answer["item"])[1]["data"]["kind"], "moved")
        self.assertEqual(move(card="top", session="beta")[1]["item"], None)  # into its session's own area
        self.assertEqual(self.stream("top"), ("beta", None))
        self.assertEqual((move(card="top", area="none")[0], move(card="none", area="lab")[0], move(card="top", session="")[0]), (404, 404, 400))
        self.put("arch", title="Arch", no=5, archived=True)
        self.put("note", title="Note", no=6, state="incoming")
        self.assertEqual((move(card="arch", area="lab")[0], move(card="arch", area="ops")[0], move(card="note", area="lab")[0]), (400, 400, 400))

    def test_a_session_that_runs_areas_keeps_its_waiter(self):
        self.areas(LAB)
        status, answer = self.call("POST", "/api/end-waiter", {"session": "beta"})
        self.assertEqual((status, answer["error"]), (409, "the session still runs Lab: close them or give them to another session first"))
        self.assertEqual(self.call("POST", "/api/end-waiter", {"session": "gamma"})[0], 200)


class AreaCommandTest(AreaServerTest):
    def test_new_card_lands_in_the_area_named_and_a_card_under_another_takes_its_place(self):
        self.areas(LAB, OPS)
        self.assertEqual(self.cli("new-card", "a", "A", "--area", "lab").returncode, 0)
        self.assertEqual(self.stream("a"), ("beta", "Lab"))
        self.assertEqual(self.moved(), [("a", "Opened on the board Lab by home")])  # so beta wakes for it
        self.assertEqual(self.cli("new-card", "in-ops", "In ops", "--area", "Ops").returncode, 0)
        self.assertEqual((self.stream("in-ops"), len(self.moved())), ((None, "Ops"), 1))
        self.assertEqual(self.cli("new-card", "kid", "Kid", "--parent", "a").returncode, 0)
        self.assertEqual(self.stream("kid"), ("beta", "Lab"))
        self.assertEqual(self.cli("new-card", "kid2", "Kid 2", "--parent", "a", "--owner", "home").returncode, 0)
        self.assertEqual(self.stream("kid2"), ("home", None))
        self.assertEqual(self.cli("new-card", "plain", "Plain").returncode, 0)
        self.assertEqual(self.stream("plain"), (None, None))
        refused = self.cli("new-card", "x", "X", "--area", "Nope")
        self.assertIn("No board named Nope. The boards: Lab, Ops.", refused.stderr)
        self.assertIn("The board Lab is beta's, not home's", self.cli("new-card", "x", "X", "--area", "Lab", "--owner", "home").stderr)
        self.assertEqual(self.call("GET", "/api/docs/streams/x")[0], 404)

    def test_new_card_lands_in_the_own_area_of_the_conversation_that_opens_it(self):
        """The conversation listened on this board as beta, so a card it opens is beta's, with no --owner."""
        board_dir = self.project / ".claude" / "board"
        (board_dir / "claude_ids.json").write_text(json.dumps({"beta": "11111111-aaaa"}))
        environment = dict(os.environ, CLAUDE_CODE_SESSION_ID="11111111-aaaa")
        made = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "new-card", "mine", "Mine"], capture_output=True, text=True, env=environment)
        self.assertEqual((made.returncode, self.stream("mine")), (0, ("beta", None)), made.stderr)

    def test_check_names_a_card_whose_owner_and_area_differ_and_status_the_sessions_areas(self):
        self.areas(LAB)
        self.restore_write({"op": "set", "collection": "streams", "doc_id": "odd", "data": {"no": 3, "title": "Odd", "area": "Lab", "owner": "home", "state": "idle"}})
        for session in ("home", "beta"):
            self.assertIn("W3 Odd is on the board Lab, which beta runs, but belongs to home.", self.cli("check", "--session", session).stdout)
        self.assertNotIn("Odd", self.cli("check", "--session", "gamma").stdout)
        self.assertIn("Boards of this session, besides its own: Lab.", self.cli("status", "--session", "beta").stdout)
        self.assertNotIn("Boards of this session", self.cli("status", "--session", "home").stdout)

    def test_a_real_waiter_wakes_once_for_an_area_of_three_cards_and_for_a_card_moved_to_it(self):
        self.areas(LAB, OPS)
        for no in (1, 2, 3):
            self.put("c" + str(no), title="C" + str(no), no=no, area="Ops", state="idle")

        def waiter(session):
            process = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", session], stdout=subprocess.PIPE, text=True)
            self.processes.append(process)
            self.assertTrue(wait_until(lambda: session in self.call("GET", "/api/ping")[1]["sessions"], 10))
            return process
        beta, home = waiter("beta"), waiter("home")
        self.assertEqual(self.call("POST", "/api/areas", {"action": "give", "id": "ops", "session": "beta"})[0], 200)
        lines = wake_lines(beta.communicate(timeout=15)[0])
        self.assertEqual((lines[0], json.loads(lines[1])["title"], len(lines)), ("1 reply waits. echoReplies: off.", "Now beta's: the board Ops (3 cards)", 2))
        self.assertIsNone(home.poll())
        # The session reads it, listens again, and wakes for one card moved into its area.
        self.write({"op": "update", "collection": "items", "doc_id": json.loads(lines[1])["item"], "data": {"status": "closed"}})
        self.put("h", title="H", no=7, state="idle")
        again = waiter("beta")
        self.assertEqual(self.call("POST", "/api/move-area", {"card": "h", "area": "lab"})[0], 200)
        self.assertEqual(json.loads(wake_lines(again.communicate(timeout=15)[0])[1])["title"], "Moved to beta from home, to the board Lab")
        self.assertIsNone(home.poll())


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class AreaPageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    probe_at = test_layout_0380.LayoutChromeTest.probe_at

    TABS = """
const tabs = () => byId("boardTabs").hidden ? null : [...byId("boardTabs").querySelectorAll('[role="tab"]')].map(t => [t.id, t.textContent, t.getAttribute("aria-selected")]);
const press = async (id) => { const b = byId(id); b.focus(); b.click(); await wait(50); };
"""

    def fixture(self, areas=(LAB, OPS), sessions=("home", "beta"), **docs):
        streams = [card("a", 1, "you"), card("l", 2, "you", area="Lab", owner="beta"), card("o", 3, "running", area="Ops"), card("b", 4, "idle", owner="beta"), card("tag", 5, "idle", area="Old tag")]
        items = [{"id": "i1", "stream": "l", "status": "open", "askedBy": "claude", "title": "Which?", "n": 1}, {"id": "i2", "stream": "l", "status": "open", "askedBy": "claude", "title": "And?", "n": 2}]
        return {"docs": dict({"streams": streams, "items": items, "meta": [{"id": "areas", "areas": list(areas)}] if areas else []}, **docs), "listening": {"sessions": list(sessions), "home": "home"}}

    def test_no_tabs_with_one_session_and_no_area_and_no_setting_for_them(self):
        result = self.probe({"docs": {"streams": [card("a", 1, "you", area="Old tag"), card("b", 2, "idle")]}}, self.TABS + "finish({ tabs: tabs(), setting: !!byId('tabsOpts'), tag: document.querySelector('.areatag').textContent });")
        self.assertEqual((result["tabs"], result["setting"], result["tag"]), (None, False, "Old tag"))

    def test_all_then_each_sessions_own_tab_followed_by_its_areas(self):
        result = self.probe(self.fixture(), self.TABS + """
const result = { tabs: tabs(), run: ["tab-a:ops", "tab-a:lab"].map(id => byId(id).title) };
const shownOn = {};
for (const [id] of result.tabs) { await press(id); shownOn[id] = shown(); }
result.shownOn = shownOn; result.kept = localStorage.getItem("board-tab");
await press("tab-a:lab"); const lab = state.meta.find(m => m.id === "areas"); lab.areas[0].name = "Laboratory"; state.streams.find(s => s.id === "l").area = "Laboratory"; render();
result.renamed = tabs().filter(t => t[2] === "true");
finish(result);
""")
        # The count is of cards, not of asks: the one card in Lab has two.
        self.assertEqual(result["tabs"], [["tab-*", "All1", "true"], ["tab-s:", "home", "false"], ["tab-a:ops", "Ops", "false"], ["tab-s:beta", "beta", "false"], ["tab-a:lab", "Lab1", "false"]])
        self.assertEqual(result["run"], ["Run by session home, listening", "Run by session beta, listening"])
        # A card in an area is on that tab only; a name no area has leaves it on its owner's own tab.
        self.assertEqual(result["shownOn"], {"tab-*": ["l", "a", "o", "b", "tag"], "tab-s:": ["a", "tag"], "tab-a:ops": ["o"], "tab-s:beta": ["b"], "tab-a:lab": ["l"]})
        # The chosen tab is kept by the area, not by its name.
        self.assertEqual((result["kept"], result["renamed"]), ("a:lab", [["tab-a:lab", "Laboratory1", "true"]]))

    def test_an_area_of_one_session_brings_the_tabs_without_naming_the_session(self):
        fixture = self.fixture(areas=[OPS], sessions=["home"], streams=[card("a", 1, "you"), card("o", 3, "running", area="Ops")], items=[])
        result = self.probe(fixture, self.TABS + "finish({ tabs: tabs() });")
        self.assertEqual([tab[1] for tab in result["tabs"]], ["All", "home", "Ops"])

    def test_the_sessions_record_is_behind_the_i_of_its_own_tab(self):
        record = {"agent": "claude", "agentName": "Claude Code", "folder": "/work/proj", "names": {"beta": {"listening": True, "since": "2026-12-21T10:00:00Z"}}}
        fixture = self.fixture()
        fixture["listening"]["records"] = {"abcdef1234567890": record}
        result = self.probe(fixture, self.TABS + """
const about = {}; for (const b of byId('boardTabs').querySelectorAll('.infobtn')) { b.click(); await wait(30); about[b.previousElementSibling.id] = byId('sessionBody').textContent; closePlacePanel(); }
finish({ about, hover: byId('tab-s:beta').title });""")
        self.assertEqual({key: "/work/proj" in text for key, text in result["about"].items()}, {"tab-s:": False, "tab-a:ops": False, "tab-s:beta": True, "tab-a:lab": False})
        self.assertTrue(result["hover"].startswith("abcdef12 · Claude Code · listening since"), result["hover"])

    def test_plus_adds_an_area_with_the_keyboard_and_a_new_card_in_the_tabs_area(self):
        fixture = self.fixture()
        fixture["team"] = {"link": {"state": "connected", "memberId": "me"}, "members": [], "areas": ["Infra", "Lab"]}
        fixture["docs"]["streams"].append(card("oldtag", 6, "done", area="Old tag", archived=True))
        result = self.probe(fixture, self.TABS + """
await press("tab-a:lab");
await press("newStream");
const result = { menu: buttons(byId("addMenu")), first: document.activeElement.id };
key(document.activeElement, "ArrowDown"); result.second = document.activeElement.id;
document.activeElement.click(); await wait(50);
result.form = [document.activeElement.id, byId("areaSession").value, [...byId("areaSession").options].map(o => o.value), [...byId("areaNames").children].map(o => o.value)];
type(byId("areaName"), "Old tag"); await wait(20);
result.hint = byId("areaHint").textContent;
type(byId("areaName"), "New"); byId("areaForm").requestSubmit(); await wait(50);
result.after = [byId("addMenu").hidden, document.activeElement.id, localStorage.getItem("board-tab")];
window.board.changeAreas = async () => { throw new Error("there is a board named New already"); };
await press("newStream"); await press("addArea"); type(byId("areaName"), "New"); byId("areaForm").requestSubmit(); await wait(50);
result.refused = [byId("areaError").textContent, byId("addMenu").hidden];
key(byId("areaName"), "Escape"); await wait(30); result.escaped = [byId("addMenu").hidden, document.activeElement.id];
chooseTab("a:lab"); render(); await press("newStream"); await press("addCard");
result.card = [byId("newForm").hidden, byId("nsArea").value, [...byId("nsArea").options].map(o => o.textContent)];
byId("nsTitle").value = "Lab work"; byId("nsText").value = "Set up the lab"; byId("newForm").requestSubmit(); await wait(300);
chooseTab(null); render(); await press("newStream"); await press("addCard"); result.onAll = byId("nsArea").value;
finish(result);
""")
        self.assertEqual((result["menu"], result["first"], result["second"]), (["New card", "New board", "New discussion", "New backlog card", "Join a team", "Open a new team", "Add"], "addCard", "addArea"))
        # The tab's session first, only sessions the board knows; the names on cards without an area, and the team's.
        self.assertEqual(result["form"], ["areaName", "beta", ["home", "beta"], ["Infra", "Old tag"]])
        self.assertEqual(result["hint"], "2 cards with this name go in it, 1 of them done or archived. 2 of another session become beta's, which wakes once.")
        self.assertEqual(result["after"], [True, "newStream", "a:new"])
        self.assertIn(["changeAreas", {"action": "add", "name": "New", "session": "beta"}], result["calls"])
        self.assertEqual(result["refused"], ["Not added: there is a board named New already.", False])
        self.assertEqual(result["escaped"], [True, "newStream"])
        self.assertEqual(result["card"], [False, "a:lab", ["home", "Ops (home)", "beta", "Lab (beta)"]])
        added = [write["data"] for name, writes in result["calls"] if name == "batch" for write in writes if write["collection"] == "streams"]
        self.assertEqual([(c["title"], c["area"], c["owner"]) for c in added], [("Lab work", "Lab", "beta")])
        self.assertEqual(result["onAll"], "s:")

    def test_move_to_area_says_which_session_wakes_and_offers_the_sub_cards(self):
        streams = [card("a", 1, "you"), card("kid", 1, "idle", sub=1, parent="a"), card("shut", 1, "done", sub=2, parent="a"), card("tag", 5, "idle", area="Old tag"),
                   card("note", 6, "incoming", team={"noteId": "n", "role": "recipient", "from": {"id": "al", "name": "Al"}}), card("taken", 7, "idle", team={"noteId": "m", "role": "recipient", "from": {"id": "al", "name": "Al"}})]
        result = self.probe(self.fixture(streams=streams, items=[]), self.TABS + """
const entries = (id) => byId("actionsmenu-" + id) ? buttons(byId("actionsmenu-" + id)) : [];
for (const id of ["a", "tag", "note", "taken"]) byId("head-" + id).click();
await wait(50);
const result = { entries: ["a", "note", "taken"].map(id => entries(id).filter(t => /Move to|Area/.test(t))) };
const open = async (id) => { byId("actions-" + id).click(); await wait(30); button(byId("actionsmenu-" + id), "Move to board...").click(); await wait(50); };
await open("a");
const pick = () => byId("movearea-a"), hint = () => pick().closest(".teamform").querySelector(".hint").textContent;
result.form = [document.activeElement.id, [...pick().querySelectorAll("optgroup")].map(g => [g.label, [...g.children].map(o => [o.value, o.textContent])])];
const choose = async (value) => { pick().value = value; pick().dispatchEvent(new Event("change")); await wait(30); };
await choose("a:ops"); result.same = [hint(), pick().closest(".teamform").querySelector(".check").textContent.trim()];
await choose("a:lab"); result.other = hint();
byId("movesubs-a").click(); await press("moveareago-a"); result.after = [!!byId("movearea-a"), document.activeElement.id];
await open("a"); await choose("s:beta"); await press("moveareago-a");
// A name no area has: its session's own area is offered, which clears it.
await open("tag"); result.tag = [...byId("movearea-tag").options].map(o => o.value);
key(byId("movearea-tag"), "Escape"); await wait(30); result.escaped = document.activeElement.id;
finish(result);
""")
        self.assertEqual(result["entries"], [["Move to board..."], [], ["Move to board..."]])
        self.assertEqual(result["form"], ["movearea-a", [["Session home (home session)", [["a:ops", "Ops"]]], ["Session beta", [["s:beta", "beta (its own board)"], ["a:lab", "Lab"]]]]])
        self.assertEqual(result["same"], ["The card's session decides who works on it: a board of another session makes it that session's.", "Take its 1 open sub-card along"])
        self.assertEqual(result["other"], "Session beta runs this board: the card becomes beta's, and beta wakes for it.")
        self.assertEqual(result["after"], [False, "actions-a"])
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "moveToArea"], [{"card": "a", "subs": True, "area": "lab"}, {"card": "a", "subs": False, "session": "beta"}])
        self.assertEqual((result["tag"], result["escaped"]), (["", "s:", "a:ops", "s:beta", "a:lab"], "actions-tag"))

    DROP = """
Element.prototype.setPointerCapture = function () {};
const drop = async (id, tabId) => {
  const grip = byId("grip-" + id), g = grip.getBoundingClientRect(), t = byId(tabId).getBoundingClientRect();
  const at = (name, x, y) => grip.dispatchEvent(new PointerEvent(name, { bubbles: true, button: 0, buttons: name === "pointerup" ? 0 : 1, pointerId: 1, clientX: x, clientY: y }));
  at("pointerdown", g.left + 2, g.top + 2); at("pointermove", t.left + 6, t.top + t.height / 2);
  const marked = byId(tabId).classList.contains("droptarget");
  at("pointerup", t.left + 6, t.top + t.height / 2); await wait(50);
  return marked;
};
"""

    def test_a_drop_on_a_tab_moves_the_card_and_undo_takes_it_back(self):
        result = self.probe(self.fixture(), self.TABS + self.DROP + """
window.board.moveToArea = async (body) => { calls.push(["moveToArea", body]); return { moved: [body.card], item: body.area === "lab" ? "woke" : null }; };
const result = { manual: manualOn, marked: [await drop("a", "tab-a:lab")], note: [byId("movedNote").hidden, byId("movedText").textContent] };
await press("movedUndo"); result.undone = byId("movedNote").hidden;
result.marked.push(await drop("tag", "tab-a:ops")); result.same = byId("movedText").textContent;
// Onto the tab it is on, and onto All: nothing.
result.marked.push(await drop("a", "tab-s:"), await drop("a", "tab-*"));
await wait(10100); result.gone = byId("movedNote").hidden;
window.board.moveToArea = async () => { throw new Error("no such board"); };
await drop("a", "tab-a:lab"); result.refused = byId("err").textContent;
finish(result);
""")
        self.assertEqual((result["manual"], result["marked"]), (False, [True, True, False, False]))
        self.assertEqual(result["note"], [False, "W1 moved to Lab. It is beta's now, and beta wakes for it."])
        self.assertEqual((result["same"], result["undone"], result["gone"]), ("W5 moved to Ops.", True, True))
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "moveToArea"], [{"card": "a", "area": "lab"}, {"card": "tag", "area": "ops"}])
        # Undo: the owner and the area as they were, and the item that woke beta closed.
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "batch"], [[
            {"op": "update", "collection": "streams", "doc_id": "a", "data": {"owner": None, "area": None}},
            {"op": "update", "collection": "items", "doc_id": "woke", "data": {"status": "closed", "answer": "Taken back from the page."}}]])
        self.assertEqual(result["refused"], "Not moved: no such board.")

    def test_an_incoming_note_lights_no_tab_and_is_not_moved(self):
        streams = [card("mine", 1, "running"), card("note", 2, "incoming", team={"noteId": "n1", "role": "recipient", "from": {"id": "al", "name": "Al"}})]
        result = self.probe(self.fixture(streams=streams, items=[], meta=[{"id": "areas", "areas": [LAB]}, {"id": "order", "ids": ["mine", "note"]}]), self.TABS + self.DROP + """
manualOn = true; render(); await wait(30);
finish({ lit: await drop("note", "tab-a:lab") });
""")
        self.assertFalse(result["lit"])
        self.assertEqual([c for c in result["calls"] if c[0] in ("moveToArea", "batch", "set meta/order")], [])

    def test_an_areas_panel_renames_gives_and_closes_it_with_the_keyboard(self):
        result = self.probe(self.fixture(), self.TABS + """
const result = {};
await press("info-a:lab");
result.menu = [buttons(byId("placeDo")), document.activeElement.id];
key(document.activeElement, "Escape"); await wait(30); result.escaped = [!sessionDialog.open, document.activeElement.id];
await press("info-a:lab"); await press("arearename-lab");
result.rename = [document.activeElement.id, byId("areachange-lab").value];
type(byId("areachange-lab"), "Labs"); byId("areachange-lab").closest("form").requestSubmit(); await wait(50);
result.renamed = [!!byId("areachange-lab"), document.activeElement.id];
await press("areagive-lab");
result.give = [...byId("areachange-lab").options].map(o => o.value);
byId("areachange-lab").value = "home"; byId("areachange-lab").dispatchEvent(new Event("change")); await wait(30);
result.says = byId("areachange-lab").closest("form").querySelector("span").textContent;
await press("areachange-go");
await press("areaclose-lab");
result.close = byId("areachange-go").closest("form").textContent;
window.board.changeAreas = async () => { throw new Error("no such board"); };
await press("areachange-go"); result.refused = byId("areachange-go").closest("form").querySelector(".err").textContent;
await press("areachange-cancel"); result.cancelled = document.activeElement.id;
finish(result);
""")
        self.assertEqual(result["menu"], [["Rename", "Give to another session", "Remove board"], "sessionDialog"])
        self.assertEqual(result["escaped"], [True, "info-a:lab"])
        self.assertEqual((result["rename"], result["renamed"]), (["areachange-lab", "Lab"], [False, "arearename-lab"]))
        self.assertEqual((result["give"], result["says"]), (["", "home"], "home runs Lab then. Its 1 open card goes along, and home wakes once."))
        self.assertEqual(result["close"], "Remove the board Lab? Its 1 open card goes back to beta's own board.RemoveCancel")
        self.assertEqual((result["refused"], result["cancelled"]), ("Not changed: no such board.", "areaclose-lab"))
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "changeAreas"], [{"action": "rename", "id": "lab", "name": "Labs"}, {"action": "give", "id": "lab", "session": "home"}])

    def test_a_session_that_runs_areas_does_not_close_its_tab(self):
        result = self.probe(self.fixture(), self.TABS + """
await press("info-s:beta"); await press("tabclose-beta");
const result = { ask: document.querySelector(".tabask").textContent, focus: document.activeElement.id };
await press("tabclose-cancel"); result.tab = !!byId("tab-s:beta");
finish(result);
""")
        self.assertEqual(result["ask"], "beta still runs Lab. Remove that board or give it to another session first.OK")
        self.assertEqual((result["focus"], result["tab"], [c for c in result["calls"] if c[0] == "batch"]), ("tabclose-cancel", True, []))

    def test_areas_a_browser_of_0_39_made_go_to_the_board_once(self):
        fixture = self.fixture(areas=())
        script = self.TABS + """
await wait(300);
const keys = ["board-new-areas", "board-area-tab", "board-tabs", "board-session-tabs", "board-session-tab"];
finish({ left: keys.filter(k => localStorage.getItem(k) !== null), tab: localStorage.getItem("board-tab") });
"""
        # The old keys as 0.39.0 left them: two areas made with +, one a card has by now, and the second one chosen.
        seed = """<script>if (!localStorage.getItem("seeded")) { localStorage.setItem("seeded", "1"); localStorage.setItem("board-new-areas", '["Old tag", "Plans"]'); localStorage.setItem("board-area-tab", "Plans"); localStorage.setItem("board-tabs", "area"); }</script>"""
        stubs = test_team3_page.STUBS
        test_team3_page.STUBS = stubs + seed.replace("<script>", "").replace("</script>", "")
        try:
            result = self.probe(fixture, script)
        finally:
            test_team3_page.STUBS = stubs
        self.assertEqual([c[1] for c in result["calls"] if c[0] == "changeAreas"], [{"action": "add", "name": "Plans", "session": "home"}])
        self.assertEqual((result["left"], result["tab"]), ([], "a:new"))

    def test_the_tabs_and_their_panels_fit_390_px(self):
        areas = [LAB, OPS] + [{"id": "x" + str(n), "name": "A rather long area name " + str(n), "session": "beta"} for n in range(4)]
        result = self.probe_at(390, self.fixture(areas=areas), self.TABS + """
const wide = () => document.documentElement.scrollWidth, result = { tabs: tabs().length, wide: [wide()] };
await press("info-a:lab"); const r = sessionDialog.getBoundingClientRect(); result.menu = [r.left >= 0, r.right <= innerWidth]; result.wide.push(wide());
await press("areagive-lab"); result.wide.push(wide());
await press("areachange-cancel"); closePlacePanel(); await press("newStream"); await press("addArea"); const f = byId("addMenu").getBoundingClientRect(); result.add = [f.left >= 0, f.right <= innerWidth]; result.wide.push(wide());
finish(result);
""")
        self.assertEqual((result["tabs"], result["wide"], result["menu"], result["add"]), (9, [390] * 4, [True, True], [True, True]))


if __name__ == "__main__":
    unittest.main()
