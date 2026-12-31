"""Tests of the team's board of 0.56.0: the tab "Team: <its name>" with the inbox, what stands on it and what does not, the way of a note to
a card, the ways to the Team page and back, the + menu, the addresses, and what the tab says of the link. The whole page in headless
Chrome. The boards and the hub behind it are in test_team_tab_link_0560.py.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_tab_0560.py
"""

import json
import unittest

import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card
from test_notes_page_0550 import ALICE, answer, wait
from test_page_0430 import item, team_note

LAB = {"id": "lab", "name": "Lab", "session": "beta"}
TRACK = {"member": "alice", "card": "a12", "filter": {"kind": "any"}, "label": "W12", "title": "Web shop"}
NOTHING = "Nothing in the inbox. Notes from colleagues land here, and the answers to yours that have no card to go to."


def following(id, no, state="blocked"):
    return card("track-card-" + id, no, state, blocked="Tracking Alice's W12 (any change)", team={"track": TRACK, "passedOn": None})


def said(id, stream, by=ALICE, **more):
    return dict({"id": id, "stream": stream, "kind": "team", "askedBy": "team", "by": by, "title": "Yes, on both", "blocks": [{"t": "p", "v": "Yes, on both"}], "status": "open", "order": 1, "fyi": True,
                 "at": "2026-12-01T10:00:00Z", "n": 1}, **more)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class TabCase(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    small = test_page_0430.PageTest.small

    HELPERS = """
const tabsNow = () => byId("boardTabs").hidden ? null : [...byId("boardTabs").querySelectorAll('[role="tab"]')].map(t => t.textContent);
const chosen = () => byId("boardTabs").querySelector('[aria-selected="true"]').id;
const groups = () => [...document.querySelectorAll("#streams > .stategroup")].map(g => [g.id.slice(6), g.querySelector(".groupband").textContent, [...g.querySelectorAll(".stream")].map(c => c.dataset.stream)]);
const top_ = () => byId("teamTop").hidden ? null : byId("teamTopBody").textContent;
const menu = () => [...byId("addMenu").querySelectorAll('[role="menuitem"]')].filter(b => !b.hidden).map(b => b.textContent);
"""

    def fixture(self, streams, items=(), sessions=("home",), team=None, **docs):
        return {"docs": dict({"streams": list(streams), "items": list(items)}, **docs), "team": team or self.team(), "listening": {"sessions": list(sessions), "home": "home"}, "folds": "default"}

    def look(self, fixture, script, **how):
        return self.probe(fixture, self.HELPERS + script, **how)


class InboxTest(TabCase):
    def everything(self):
        """One of each: a note, an FYI, a note made a card, one answered and one read, an answer to a finished card, two cards followed of which one changed, a note from no card and one of before 0.55.0."""
        (note, first), (fyi, second), (made, third), (over, fourth) = team_note("note-n1"), team_note("note-n2", fyi=True), team_note("note-n3", "idle"), team_note("note-n4", "done")
        third["reply"], fourth["reply"] = "Taken", "Done"
        made.update(area="Lab", owner="beta")
        asked = card("ask-n6", 86, "idle", title="Ask Alice: which version?", private=True, team={"role": "asked", "noteId": "n6"})
        old = card("track-n7", 87, "blocked", blocked="Sent, not opened yet", team={"noteId": "n7", "role": "sender", "to": [ALICE], "status": {}})
        changed = following("changed", 85, "you")
        streams = [card("w1", 1, "you"), card("w2", 2, "running", area="Lab", owner="beta"), card("w3", 3, "blocked", blocked="Waiting on W1"), note, fyi, made, over,
                   card("reply-n5", 84, "incoming", title="Answer from Alice", team={"noteId": "n5", "role": "answers", "sentFrom": "w9"}), card("w9", 9, "done"), changed, following("still", 88), asked, old]
        items = [item("q1", "w1"), first, second, third, fourth, said("reply-n5", "reply-n5"), said("track-card-changed", "track-card-changed"), wait("ask-n6", ALICE)]
        return self.fixture(streams, items, ("home", "beta"), meta=[{"id": "areas", "areas": [LAB]}])

    def test_what_comes_from_the_team_stands_on_its_tab_and_on_no_sessions(self):
        result = self.look(self.everything(), """
const result = { tabs: tabsNow(), all: groups().map(g => [g[0], g[1]]) };
goToTab("s:"); result.home = groups().flatMap(g => g[2]); goToTab("a:lab"); result.lab = groups().flatMap(g => g[2]);
byId("tab-t:team").click(); await wait(50); result.team = groups(); result.top = top_(); result.chosen = chosen();
for (const id of ["sent", "following", "over"]) byId("band-" + id).click(); await wait(50); result.opened = groups(); result.pill = byId("head-track-card-still").querySelector(".pill").textContent;
finish(result);
""")
        # The number says what waits for the person: two notes, an answer and a card that changed.
        self.assertEqual(result["tabs"], ["All5", "Team: Core4", "home1", "beta", "Lab"])
        self.assertEqual(result["home"], ["w1", "w3", "w9"])
        self.assertEqual(result["lab"], ["w2"])  # the note made a card is under Idle, folded
        self.assertEqual(result["team"], [["inbox", "Inbox4", ["note-n1", "note-n2", "reply-n5", "track-card-changed"]], ["sent", "Sent2", []], ["following", "Following1 card", []], ["over", "Done1", []]])
        self.assertEqual([[name, cards] for name, _, cards in result["opened"][1:]], [["sent", ["track-n7", "ask-n6"]], ["following", ["track-card-still"]], ["over", ["note-n4"]]])
        self.assertEqual((result["top"], result["chosen"], result["pill"]), (None, "tab-t:team", "following"))
        # All shows them too, by their state. A card that is followed is not among the blocked ones.
        self.assertEqual(result["all"], [["incoming", "In3"], ["you", "You2"], ["running", "Run1"], ["blocked", "Blk2"], ["idle", "Idle1"], ["parked", "Park1"], ["following", "Following1 card"], ["done", "Done2"]])

    def test_a_note_becomes_a_card_on_the_board_the_person_chose(self):
        note, first = team_note("note-n1")
        result = self.look(self.fixture([note, card("w1", 1, "idle")], [first], ("home", "beta"), meta=[{"id": "areas", "areas": [LAB]}]), """
window.board.team.take = record("take", { taken: "note-n1", label: "W80", area: "Lab", session: "beta" });
byId("tab-t:team").click(); byId("head-note-n1").click(); await wait(50); byId("inboxtake-note-n1").click(); await wait(20); const pick = byId("takearea-note-n1"), result = { choices: [...pick.options].map(o => o.textContent), first: pick.value };
pick.value = "a:lab"; pick.dispatchEvent(new Event("change")); button(byId("src-note-n1-inote-n1"), "Make it a card").click(); await wait(80);
finish(Object.assign(result, { said: byId("movedText").textContent, chosen: chosen(), open: expanded["note-n1"], left: tabsNow()[1] }));
""")
        self.assertEqual((result["choices"], result["first"]), (["On home", "On beta", "On Lab (beta)"], "s:"))
        self.assertEqual([body for name, body in result["calls"] if name == "take"], [{"card": "note-n1", "area": "lab"}])
        self.assertEqual((result["said"], result["chosen"], result["open"]), ("It is W80 now, on Lab.", "tab-a:lab", True))

    def test_one_session_and_no_board_of_its_own_has_tabs_once_there_is_a_team(self):
        result = self.look(self.fixture([card("w1", 1, "you")]), """
const result = { tabs: tabsNow(), grips: document.querySelectorAll(".grip").length }; openNewForm(); result.choice = byId("nsAreaRow").hidden; byId("nsCancel").click();
byId("tab-t:team").click(); await wait(50); result.top = top_(); result.empty = byId("streams").textContent; openNewForm(); result.place = byId("nsArea").value;
team = { link: { state: "not joined" } }; render(); result.without = [tabsNow(), byId("teamTop").hidden, shown()]; finish(result);
""")
        self.assertEqual((result["tabs"], result["choice"], result["grips"], result["place"]), (["All", "Team: Core", "home"], True, 0, "s:"))
        self.assertEqual((result["top"], result["empty"]), (NOTHING, ""))
        self.assertEqual(result["without"], [None, True, ["w1"]])  # without a team there is no such tab, and All shows

    def test_what_is_left_of_another_team_stands_with_the_home_session(self):
        note, first = team_note("note-n1", teamLeft=True)
        result = self.look(self.fixture([note], [first]), 'const result = { home: null }; byId("tab-t:team").click(); result.team = groups(); byId("tab-s:").click(); await wait(30); result.home = groups()[0]; finish(result);')
        self.assertEqual((result["team"], result["home"]), ([], ["incoming", "In1", ["note-n1"]]))

    def test_a_link_to_a_folded_card_opens_its_group_on_the_tab(self):
        result = self.look(self.everything(), 'byId("tab-t:team").click(); openCard(state.streams.find(s => s.id === "ask-n6")); await wait(50); finish({ chosen: chosen(), sent: groups()[1][2] });')
        self.assertEqual((result["chosen"], result["sent"]), ("tab-t:team", ["track-n7", "ask-n6"]))

    def test_the_folds_of_a_browser_from_before_stay_and_the_new_groups_start_folded(self):
        result = self.look(dict(self.everything(), folds=["running"]), """
const folded = () => [...document.querySelectorAll("#streams > .stategroup.folded")].map(g => g.id.slice(6)), result = { all: folded() }; byId("tab-t:team").click(); result.team = folded();
byId("band-following").click(); await wait(30); result.opened = folded(); result.kept = JSON.parse(localStorage.getItem("board-folded-states")).sort(); byId("tab-*").click(); result.allThen = folded(); finish(result);
""")
        self.assertEqual(result["all"], ["running", "following"])
        self.assertEqual((result["team"], result["opened"], result["allThen"]), (["sent", "following", "over"], ["sent", "over"], ["running"]))
        self.assertEqual(result["kept"], ["following", "running"])

    def test_no_card_is_dropped_on_the_team_and_only_what_the_person_asked_moves(self):
        result = self.look(self.everything(), """
manualOn = true; const can = Object.fromEntries(state.streams.map(s => [s.id, canMoveArea(s)])); const choices = moveChoices(state.streams.find(s => s.id === "ask-n6")).map(p => p.key);
dropOnTab("w1", "t:team"); await wait(30); finish({ can, choices, moved: calls.filter(c => c[0] === "moveToArea").length });
""")
        self.assertEqual({key for key, can in result["can"].items() if can}, {"w1", "w2", "w3", "w9", "note-n3", "ask-n6"})
        self.assertEqual((result["choices"], result["moved"]), (["s:", "s:beta", "a:lab"], 0))

    def test_split_view_has_the_same_groups_and_the_line_above_both_parts(self):
        result = self.look(self.everything(), """
setView("split"); byId("tab-t:team").click(); await wait(50);
const rows = () => [...document.querySelectorAll("#splitList > .stategroup")].map(g => [g.id, [...g.querySelectorAll(".splitrow")].map(r => r.dataset.stream)]);
const result = { rows: rows(), pane: shown() }; state.streams = []; render(); result.top = top_(); result.above = byId("teamTop").getBoundingClientRect().bottom <= byId("split").getBoundingClientRect().top; finish(result);
""")
        self.assertEqual(result["rows"], [["group-inbox", ["note-n1", "note-n2", "reply-n5", "track-card-changed"]], ["group-sent", []], ["group-following", []], ["group-over", []]])
        self.assertEqual((result["pane"], result["top"], result["above"]), (["note-n1"], NOTHING, True))

    def test_the_answer_to_a_finished_card_links_to_it(self):
        result = self.look(self.everything(), """
byId("tab-t:team").click(); await wait(30); const line = byId("head-reply-n5").querySelector(".relations"), result = { line: line && line.textContent, none: byId("head-note-n1").querySelector(".relations") };
line.querySelector("button").click(); await wait(50); finish(Object.assign(result, { chosen: chosen(), open: expanded.w9 }));
""")
        self.assertEqual((result["line"], result["none"], result["chosen"], result["open"]), ("To your note from W9 Card w9", None, "tab-s:", True))

    def test_the_card_of_what_the_person_asked_works_as_any_card(self):
        asked = card("ask-n6", 86, "idle", title="Ask Alice: which version?", private=True, team={"role": "asked", "noteId": "n6", "sentFrom": "w9"})
        result = self.look(self.fixture([asked, card("w9", 9, "done")], [answer("ask-n6", ALICE, ALICE)]), """
for (const name of ["done", "stopWaiting", "writeBack", "passOn"]) window.board.team[name] = record(name, {}); window.board.closeCard = async () => ({}); window.board.ice = async () => ({});
byId("tab-t:team").click(); const group = groups()[0]; byId("head-ask-n6").click(); await wait(50); const ask = byId("src-ask-n6-ireply-n-ask-n6"), result = { group, buttons: buttons(ask).slice(-3), from: byId("head-ask-n6").querySelector(".relations").textContent };
button(ask, "Read").click(); await wait(30); state.items[0].status = "waiting"; state.items[0].by = undefined; state.items[0].note.status.alice.answered = false; render(); result.then = groups()[0].slice(0, 2);
byId("band-sent").click(); result.line = byId("head-ask-n6").querySelector(".waitline").textContent; result.menu = buttons(byId("actionsmenu-ask-n6")).filter(t => ["Move to board...", "Mark this card done", "Got it"].includes(t));
searchBox.value = "nothing like it"; searchChanged(); await wait(50); result.search = byId("streams").textContent; finish(result);
""")
        self.assertEqual((result["group"], result["from"]), (["inbox", "Inbox1", ["ask-n6"]], "Sent from W9 Card w9"))
        self.assertEqual(result["buttons"], ["Read", "Reply", "Send to Claude"])
        self.assertEqual([body for name, body in result["calls"] if name == "done"], [{"card": "ask-n6", "item": "reply-n-ask-n6", "seen": ["hub-l-ask-n6"]}])
        self.assertEqual((result["then"], result["line"]), (["sent", "Sent1"], "Waits on Alice: no answer yet.Stop waiting"))
        self.assertEqual((sorted(result["menu"]), result["search"]), (["Mark this card done", "Move to board..."], "No card matches the search."))


    def test_a_card_on_which_nobody_is_waited_for_leaves_sent(self):
        asked = lambda id, no, state: card("ask-" + id, no, state, private=True, team={"role": "asked", "noteId": id})
        fixture = self.fixture([asked("a", 1, "idle"), asked("b", 2, "idle"), asked("c", 3, "running")], [wait("ask-a", ALICE), dict(answer("ask-b", ALICE, ALICE), status="closed")])
        result = self.look(dict(fixture, folds=["sent"]), 'byId("tab-t:team").click(); await wait(30); finish({ groups: groups().map(g => [g[0], g[2]]), wide: byId("group-idle").classList.contains("kind") });')
        self.assertEqual(result["groups"], [["sent", ["ask-a"]], ["running", ["ask-c"]], ["idle", ["ask-b"]]])

    def test_the_chip_of_a_note_says_whose_board_it_names_and_the_i_always_shows(self):
        note, first = team_note("note-n1", area="Design")
        result = self.look(self.fixture([note], [first], ("home", "beta")), """
const seen = (key) => getComputedStyle(byId("info-" + key)).opacity, result = { all: byId("head-note-n1").querySelector(".areatag").textContent, team: seen("t:team"), other: seen("s:beta") };
byId("tab-s:").click(); result.elsewhere = seen("t:team"); result.touch = matchMedia("(hover: none)").matches; result.says = [byId("info-t:team").title, byId("info-t:team").getAttribute("aria-label")]; finish(result);
""")
        self.assertEqual((result["all"], result["says"]), ("from Alice's Design", ["Members, insights and settings"] * 2))
        self.assertEqual((result["team"], result["elsewhere"], result["other"]), ("1", "1", "1" if result["touch"] else "0"))  # where there is no hover, each i shows


class WaysTest(TabCase):
    def test_the_i_opens_the_team_page_and_back_leads_to_where_the_person_was(self):
        fixture = self.fixture([card("w1", 1, "you"), card("w2", 2, "you", area="Lab", owner="beta")], [], ("home", "beta"), meta=[{"id": "areas", "areas": [LAB]}])
        result = self.look(fixture, """
byId("tab-a:lab").click(); await wait(30); const info = () => byId("info-t:team"), result = { tip: info().title, gone: ["viewSwitch", "teamToggle", "boardTab"].map(id => !!byId(id)) };
info().click(); await wait(100); const look = () => [teamOn, location.hash, chosen(), info().getAttribute("aria-expanded"), byId("split").hidden, document.activeElement.id];
result.page = look(); result.pageTabs = [...document.querySelectorAll(".teamtabs button")].map(b => b.textContent); byId("teamBack").click(); await wait(50); result.back = look().slice(0, 5); result.shown = shown();
info().click(); await wait(50); info().click(); await wait(50); result.again = look().slice(0, 3); info().click(); await wait(50); byId("tab-t:team").click(); await wait(50); result.inbox = look().slice(0, 3); finish(result);
""")
        self.assertEqual((result["tip"], result["gone"]), ("Members, insights and settings", [False] * 3))
        self.assertEqual(result["page"], [True, "#team/cards", "tab-t:team", "true", True, "teamHead"])
        self.assertEqual(result["pageTabs"], ["Cards", "People", "Insights", "Settings"])
        self.assertEqual((result["back"], result["shown"]), ([False, "", "tab-a:lab", "false", False], ["w2"]))
        self.assertEqual((result["again"], result["inbox"]), ([False, "", "tab-a:lab"], [False, "", "tab-t:team"]))

    def test_the_addresses_lead_to_the_tab_or_to_the_page(self):
        look = 'finish({ at: [teamOn, chosen(), location.hash], tab: teamView.tab });'
        for hash, wanted in (("#team/messages", [False, "tab-t:team", ""]), ("#team", [False, "tab-t:team", ""]), ("#team/insights", [True, "tab-t:team", "#team/insights"]), ("#team/settings", [True, "tab-t:team", "#team/settings"])):
            with self.subTest(hash):
                self.assertEqual(self.look(self.fixture([card("w1", 1, "idle")]), look, hash=hash)["at"], wanted)
        without = self.look(self.fixture([card("w1", 1, "idle")], team={"link": {"state": "not joined"}}), 'finish({ on: teamOn, box: !!byId("teamJoinBox") });', hash="#team/messages")
        self.assertEqual((without["on"], without["box"]), (True, True))

    def test_the_plus_menu_joins_a_team_and_opens_one(self):
        script = """
window.board.team.join = async (body) => { calls.push(["join", body]); window.board.team.info = async () => (__JOINED__); return {}; };
byId("newStream").click(); await wait(30); const result = { menu: menu() }; byId("addTeam").click(); await wait(50); result.opens = [teamOn, document.activeElement.id]; byId("teamBack").click(); await wait(30); result.back = [teamOn, shown()];
byId("newStream").click(); byId("addJoin").click(); await wait(50); result.joins = [teamOn, document.activeElement.id]; type(byId("teamJoinLink"), "http://hub:8790/join/abc"); button(byId("teamJoinBox"), "Join").click(); await wait(200);
result.then = [teamOn, chosen(), top_().startsWith("Your team's cards are public by default.")]; byId("newStream").click(); result.after = menu(); finish(result);
"""
        joined = self.team()
        joined["link"].update(sharing="asking", ask="join", cards=1)
        result = self.look(self.fixture([card("w1", 1, "you")], team={"link": {"state": "not joined"}}), script.replace("__JOINED__", json.dumps(joined)))
        self.assertEqual(result["menu"], ["New card", "New board", "Join a team", "Open a new team"])
        self.assertEqual((result["opens"], result["back"], result["joins"]), ([True, "teamOpenLink"], [False, ["w1"]], [True, "teamJoinLink"]))
        self.assertEqual(result["then"], [False, "tab-t:team", True])  # the question what to share is the first thing there
        self.assertEqual(result["after"], ["New card", "New board"])

    def test_the_question_what_to_share_shows_on_the_tab_and_is_answered_there(self):
        team = self.team()
        team["link"].update(sharing="asking", ask="join", cards=2)
        result = self.look(self.fixture([card("w1", 1, "idle"), card("w2", 2, "idle")], team=team), """
window.board.team.share = record("share", {}); const mark = byId("tab-t:team").querySelector(".askmark"), result = { mark: mark && mark.textContent, elsewhere: !!byId("teamConsent") };
byId("tab-t:team").click(); await wait(30); result.there = !!byId("teamConsent"); button(byId("teamConsent"), "Choose...").click(); await wait(30);
byId("teamConsent").querySelectorAll("input")[1].click(); render(); result.kept = [...byId("teamConsent").querySelectorAll("input")].map(i => i.checked); result.reload = reloadWaitsFor(); button(byId("teamConsent"), "Share the ticked cards").click(); await wait(50); finish(result);
""")
        self.assertEqual((result["mark"], result["elsewhere"], result["there"], result["kept"]), ("question", False, True, [False, True]))
        self.assertEqual([body for name, body in result["calls"] if name == "share"], [{"answer": "choose", "cards": ["w2"], "seen": [{"session": "", "cards": ["w1", "w2"]}]}])
        self.assertNotEqual(result["reload"], "")  # a reload would lose the ticks

    def test_the_tab_comes_back_after_a_reload_once_the_team_is_read(self):
        note, first = team_note("note-n1")
        result = self.look(self.fixture([note, card("w1", 1, "you")], [first]), """
if (sessionStorage.getItem("again")) { finish({ chosen: chosen(), shown: shown() }); return; }
byId("tab-t:team").click(); await wait(50); sessionStorage.setItem("again", "1"); location.reload(); await wait(5000);
""")
        self.assertEqual((result["chosen"], result["shown"]), ("tab-t:team", ["note-n1"]))

    def test_nothing_is_wider_than_a_narrow_page_with_a_long_team_name(self):
        team = self.team()
        team["link"].update(team="A team with a name that is much longer than any other name here", sharing="asking", ask="join", cards=2, connected=False, since="2027-01-15T14:05:00Z")
        note, first = team_note("note-n1")
        result = self.small(self.fixture([note], [first], ("home", "beta"), team=team), self.HELPERS + 'byId("tab-t:team").click(); await wait(50); const name = byId("tab-t:team").querySelector(".teamname"); finish({ wide: document.documentElement.scrollWidth - innerWidth, cut: name.scrollWidth > name.clientWidth, label: byId("tab-t:team").getAttribute("aria-label") });')
        self.assertLessEqual(result["wide"], 0)
        self.assertTrue(result["cut"])
        self.assertIn("much longer than any other name here. The team server does not answer", result["label"])


if __name__ == "__main__":
    unittest.main()
