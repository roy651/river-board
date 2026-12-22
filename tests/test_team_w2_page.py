"""Tests of the page's part of team phase 3 wave 2 (river-board 0.37.0): the Team view's tabs and their URL hash, the
Cards table and its side panel, Messages, People, Insights, Settings with the areas editor, deadlines and areas on
cards, the offline marker, and the search box's placeholder. Standard library, with headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p 'test_team_w2_page.py'

The page runs with the board's store and the board server's shim stood in for (test_team3_page.STUBS): the shim's
team.allCards, team.insights and team.setAreas answer from the fixture, as the contract names them.
"""

import unittest

import test_team3_page
from test_board import CHROME
from test_team3_page import utc_in

PAST, FUTURE = "2026-01-02", "2099-12-30"


def card(id, label, title, state, **extra):
    """A teammate's card as the copy lists it."""
    return dict({"id": id, "label": label, "title": title, "state": state}, **extra)


# Read in the page: the Cards table's rows as "member/card", in order, and the text of each cell of one column.
ROWS = """
const rows = () => [...document.querySelectorAll('#cardsTable tr[data-card]')].map(r => r.dataset.card);
const column = (n) => [...document.querySelectorAll('#cardsTable tr[data-card]')].map(r => r.children[n].firstChild ? r.children[n].firstChild.textContent : "");
const tab = async (name) => { byId("teamTab-" + name).click(); await wait(100); };
const pick = async (select, value) => { select.value = value; select.dispatchEvent(new Event("change")); await wait(50); };
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class TeamTabsPageTest(unittest.TestCase):
    """The whole page in headless Chrome, with fixture data and the shim's routes stubbed."""

    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team

    def board(self, **team_extra):
        """Bob's board on the team: Alice's and Cara's cards in the copy, two cards of Bob's own (W5 shared, W6
        private), and today's overview."""
        alice = [card("a12", "W12", "Ship the gate", "running", next="deploy to staging", area="Infra", deadline=PAST, updatedAt=utc_in(-600)),
                 card("a13", "W13", "Finished", "done", updatedAt=utc_in(-7200)),
                 card("a14", "W14", "Waits on review", "blocked", blocked="Waiting on the review", asks=2, updatedAt=utc_in(-3600))]
        cara = [card("c1", "W1", "Cara's work", "idle", area="UI", updatedAt=utc_in(-300)),
                card("c2", "W2", "Parked thing", "parked", waitingOn="a run", updatedAt=utc_in(-86400))]
        streams = [{"id": "w5", "no": 5, "title": "My shared", "state": "running", "updatedAt": utc_in(-60)},
                   {"id": "w6", "no": 6, "title": "My private", "state": "idle", "private": True, "updatedAt": utc_in(-30)}]
        team = self.team(**team_extra)
        team["overview"] = {"moved": [{"member": "alice", "memberName": "Alice", "id": "a12", "label": "W12", "title": "Ship the gate", "state": "running", "news": "Moved"}],
                            "stalled": [{"member": "cara", "memberName": "Cara", "id": "c2", "label": "W2", "title": "Parked thing", "state": "parked", "quietSeconds": 400000}],
                            "decisions": [{"member": "alice", "memberName": "Alice", "id": "a13", "label": "W13", "title": "Finished", "choice": "main"}], "stalledMore": 2}
        return {"team": team, "cards": {"alice": alice, "cara": cara}, "card": {"alice/a12": {"card": alice[0]}}, "docs": {"streams": streams}}

    # 1. Tabs and the hash.

    def test_each_tab_draws_and_the_hash_follows_the_view(self):
        result = self.probe(self.board(), ROWS + """
byId("teamToggle").click(); await wait(100);
const result = { tabs: [...document.querySelectorAll(".teamtabs button")].map(b => [b.textContent, b.getAttribute("aria-selected")]), hashes: [location.hash],
                 drawn: [!!byId("cardsTable")] };
for (const [name, id] of [["messages", null], ["people", "peopleTable"], ["insights", "teamToday"], ["settings", "teamLinkLine"]]) {
  await tab(name);
  result.hashes.push(location.hash);
  result.drawn.push(id ? !!byId(id) : byId("teamBody").textContent.includes("No notes yet"));
}
byId("boardTab").click(); await wait(50);
result.board = [location.hash, byId("teamSec").hidden];
finish(result);
""")
        self.assertEqual(result["tabs"], [["Cards", "true"], ["Messages", "false"], ["People", "false"], ["Insights", "false"], ["Settings", "false"]])
        self.assertEqual(result["hashes"], ["#team/cards", "#team/messages", "#team/people", "#team/insights", "#team/settings"])
        self.assertEqual(result["drawn"], [True] * 5)
        self.assertEqual(result["board"], ["", True])

    def test_a_load_at_team_insights_opens_insights(self):
        result = self.probe(self.board(), """
finish({ shown: !byId("teamSec").hidden, chosen: [...document.querySelectorAll(".teamtabs button")].filter(b => b.getAttribute("aria-selected") === "true").map(b => b.textContent),
         today: !!byId("teamToday"), hash: location.hash });
""", hash="#team/insights")
        self.assertTrue(result["shown"])
        self.assertEqual(result["chosen"], ["Insights"])
        self.assertTrue(result["today"])
        self.assertEqual(result["hash"], "#team/insights")
        self.assertIn(["presence", [True, "team"]], result["calls"])
        self.assertIn(["insights", None], result["calls"])

    # 2. The Cards table.

    def test_the_cards_table_lists_teammates_and_my_shared_cards_without_done(self):
        result = self.probe(self.board(), ROWS + """
byId("teamToggle").click(); await wait(100);
finish({ heads: [...byId("cardsTable").querySelectorAll("th")].map(h => h.textContent), rows: rows(), people: column(0), next: column(8),
         count: [...byId("teamBody").querySelectorAll(".wait")].map(w => w.textContent).find(t => t.includes(" card")) });
""")
        self.assertEqual(result["heads"], ["Person", "Label", "Title", "State", "Area", "Deadline", "Updated ↓", "Asks", "Next or Waiting on", "Tracked"])
        # Newest first; my private W6 and Alice's done W13 left out.
        self.assertEqual(result["rows"], ["bob/w5", "cara/c1", "alice/a12", "alice/a14", "cara/c2"])
        self.assertEqual(result["people"], ["You", "Cara", "Alice", "Alice", "Cara"])
        self.assertEqual(result["next"], ["", "", "deploy to staging", "Waiting on the review", "a run"])
        self.assertEqual(result["count"], "5 cards, 1 done hidden: pick Done under State to show them.")

    def test_each_filter_narrows_the_table(self):
        streams_extra = {"id": "track-card-alice-a14", "no": 9, "title": "Tracking Alice's W14", "state": "blocked",
                         "team": {"track": {"member": "alice", "card": "a14", "filter": {"kind": "any"}, "label": "W14", "title": "Waits on review"}}}
        fixture = self.board()
        fixture["docs"]["streams"].append(streams_extra)
        result = self.probe(fixture, ROWS + """
byId("teamToggle").click(); await wait(100);
const result = {};
byId("cardsPerson-cara").click(); await wait(50); result.person = rows();
byId("cardsPerson-alice").click(); await wait(50); result.twoPeople = rows();
byId("cardsPerson-cara").click(); byId("cardsPerson-alice").click(); await wait(50);
byId("cardsState-done").click(); await wait(50); result.done = rows();
byId("cardsState-idle").click(); await wait(50); result.doneAndIdle = rows();
byId("cardsState-done").click(); byId("cardsState-idle").click(); await wait(50);
await pick(byId("cardsArea"), "Infra"); result.area = rows();
await pick(byId("cardsArea"), "-"); result.noArea = rows();
await pick(byId("cardsArea"), "");
byId("cardsText").focus(); type(byId("cardsText"), "staging"); await wait(50); result.text = rows(); result.focused = document.activeElement.id;
type(byId("cardsText"), ""); await wait(50);
byId("cardsTracked").click(); await wait(50); result.tracked = rows(); result.trackedMark = column(9);
finish(result);
""")
        self.assertEqual(result["person"], ["cara/c1", "cara/c2"])
        self.assertEqual(result["twoPeople"], ["cara/c1", "alice/a12", "alice/a14", "cara/c2"])
        self.assertEqual(result["done"], ["alice/a13"])
        self.assertEqual(result["doneAndIdle"], ["cara/c1", "alice/a13"])
        self.assertEqual(result["area"], ["alice/a12"])
        self.assertEqual(result["noArea"], ["bob/w5", "alice/a14", "cara/c2"])
        self.assertEqual(result["text"], ["alice/a12"])
        self.assertEqual(result["focused"], "cardsText")
        self.assertEqual(result["tracked"], ["alice/a14"])
        self.assertEqual(result["trackedMark"], ["tracking"])

    def test_a_header_sorts_and_grouping_heads_each_group(self):
        result = self.probe(self.board(), ROWS + """
byId("teamToggle").click(); await wait(100);
byId("cardsSort-title").click(); await wait(50);
const result = { up: column(2), sort: byId("cardsSort-title").parentElement.getAttribute("aria-sort") };
byId("cardsSort-title").click(); await wait(50); result.down = column(2);
await pick(byId("cardsGroup"), "state");
result.groups = [...byId("cardsTable").querySelectorAll("tr.grouprow")].map(r => r.textContent);
await pick(byId("cardsGroup"), "person");
result.people = [...byId("cardsTable").querySelectorAll("tr.grouprow")].map(r => r.textContent);
finish(result);
""")
        self.assertEqual(result["up"], ["Cara's work", "My shared", "Parked thing", "Ship the gate", "Waits on review"])
        self.assertEqual(result["sort"], "ascending")
        self.assertEqual(result["down"], list(reversed(result["up"])))
        self.assertEqual(result["groups"], ["running (2)", "blocked (1)", "idle (1)", "parked (1)"])
        self.assertEqual(result["people"], ["Alice (2)", "Bob (1)", "Cara (2)"])

    def test_the_three_counts_set_the_filter(self):
        result = self.probe(self.board(), ROWS + """
byId("teamToggle").click(); await wait(100);
const result = { counts: [...document.querySelectorAll(".teamcounts button")].map(b => b.textContent),
                 more: [...document.querySelectorAll(".teamcounts .hint")].map(h => h.textContent) };
byId("teamCount-today").click(); await wait(50); result.today = rows();
byId("teamCount-stalled").click(); await wait(50); result.stalled = rows();
byId("teamCount-decisions").click(); await wait(50); result.decisions = rows(); result.pressed = byId("teamCount-decisions").getAttribute("aria-pressed");
byId("teamCount-decisions").click(); await wait(50); result.cleared = rows().length;
finish(result);
""")
        # Each count is the cards it lists; the overview's overflow is named beside it.
        self.assertEqual(result["counts"], ["Today 1", "Stalled 1", "Decisions 1"])
        self.assertEqual(result["more"], ["+2 not listed"])
        self.assertEqual(result["today"], ["alice/a12"])
        self.assertEqual(result["stalled"], ["cara/c2"])
        # A count names its cards, done ones too.
        self.assertEqual(result["decisions"], ["alice/a13"])
        self.assertEqual(result["pressed"], "true")
        self.assertEqual(result["cleared"], 5)

    def test_a_row_opens_the_side_panel_with_send_track_and_my_card_waits(self):
        result = self.probe(self.board(), ROWS + """
byId("teamToggle").click(); await wait(100);
document.querySelector('#cardsTable tr[data-card="alice/a12"]').click(); await wait(100);
const panel = () => byId("teamPanel");
const result = { buttons: buttons(panel()), chosen: document.querySelector("#cardsTable tr.chosen").dataset.card, title: panel().querySelector(".stream-title").textContent };
button(panel(), "Track").click(); await wait(50); result.track = !!byId("trackForm");
button(byId("trackForm"), "Cancel").click(); await wait(50);
button(panel(), "Send to Alice about this...").click(); await wait(50); result.send = !!panel().querySelector('[aria-label="Send to the team"]');
delete sendingTo["about:alice:a12"]; render(); await wait(20);
button(panel(), "My card waits on this...").click(); await wait(50);
result.choices = [...byId("teamWaitOnPick").querySelectorAll("option")].map(o => o.textContent);
result.disabled = button(panel(), "Mark blocked").disabled;
await pick(byId("teamWaitOnPick"), "w5");
button(panel(), "Mark blocked").click(); await wait(50);
result.closed = !byId("teamWaitOnPick");
button(panel(), "Close").click(); await wait(50); result.panelGone = !byId("teamPanel");
finish(result);
""")
        self.assertEqual(result["buttons"], ["Send to Alice about this...", "Track", "My card waits on this...", "Close"])
        self.assertEqual(result["chosen"], "alice/a12")
        self.assertEqual(result["title"], "Ship the gate")
        self.assertTrue(result["track"])
        self.assertTrue(result["send"])
        # W6 is private but still the person's own card: any of the person's open cards may wait.
        self.assertEqual(result["choices"], ["Choose your card", "W5 My shared", "W6 My private"])
        self.assertTrue(result["disabled"])
        self.assertIn(["blockedby", {"card": "w5", "member": "alice", "on": "a12"}], result["calls"])
        self.assertTrue(result["closed"])
        self.assertTrue(result["panelGone"])

    # 3. Messages and People.

    def test_messages_list_notes_replies_and_tracking_cards_with_status(self):
        fixture = self.board()
        fixture["docs"]["streams"] += [
            {"id": "note-n1", "no": 20, "title": "From Alice: look at this", "state": "incoming", "updatedAt": utc_in(-120),
             "team": {"noteId": "n1", "role": "recipient", "from": {"id": "alice", "name": "Alice"}, "to": [], "fyi": False,
                      "about": {"member": "bob", "card": "w5", "label": "W5", "mine": True}}},
            {"id": "reply-n2", "no": 21, "title": "Answer from Cara", "state": "incoming", "updatedAt": utc_in(-240), "team": {"noteId": "n2", "role": "answers"}},
            {"id": "track-n3", "no": 5, "sub": 1, "parent": "w5", "title": "To Alice: check W5", "state": "blocked", "updatedAt": utc_in(-7200),
             "team": {"noteId": "n3", "role": "sender", "to": [{"id": "alice", "name": "Alice"}], "fyi": False, "all": False,
                      "status": {"alice": {"name": "Alice", "taken": True, "answered": False, "done": False}}}},
            {"id": "track-card-alice-a12", "no": 22, "title": "Tracking Alice's W12", "state": "blocked", "updatedAt": utc_in(-90000),
             "team": {"track": {"member": "alice", "card": "a12", "filter": {"kind": "any"}, "label": "W12", "title": "Ship the gate"}}}]
        fixture["docs"]["items"] = [{"id": "reply-n2", "stream": "reply-n2", "kind": "team", "askedBy": "team", "by": {"id": "cara", "name": "Cara"}, "title": "Yes", "status": "open", "order": 1, "fyi": True}]
        result = self.probe(fixture, ROWS + """
byId("teamToggle").click(); await wait(100);
await tab("messages");
const result = { rows: [...byId("messagesTable").querySelectorAll("tr[data-card]")].map(r => [...r.children].map(c => c.textContent)) };
byId("messagesTable").querySelector('tr[data-card="note-n1"]').click(); await wait(100);
result.after = [byId("teamSec").hidden, location.hash, byId("head-note-n1").getAttribute("aria-expanded")];
finish(result);
""")
        rows = [r[:4] + [bool(r[4])] for r in result["rows"]]
        self.assertEqual(rows, [["From Alice", "W20 From Alice: look at this", "Your W5", "new", True],
                                ["From Cara", "W21 Answer from Cara", "", "replied", True],
                                ["To Alice", "W5.1 To Alice: check W5", "W5 My shared", "taken", True],
                                ["Tracking Alice", "W22 Tracking Alice's W12", "W12 Ship the gate", "tracking", True]])
        self.assertEqual(result["rows"][0][4], "2 min")
        self.assertEqual(result["after"], [True, "", "true"])

    def test_people_counts_cards_by_state_per_person(self):
        result = self.probe(self.board(), ROWS + """
byId("teamToggle").click(); await wait(100);
await tab("people");
const row = (id) => [...byId("peopleTable").querySelector('tr[data-member="' + id + '"]').children].slice(6).map(c => c.textContent);
finish({ heads: [...byId("peopleTable").querySelectorAll("th")].slice(6).map(h => h.textContent), alice: row("alice"), bob: row("bob"), cara: row("cara") });
""")
        self.assertEqual(result["heads"], ["Needs them", "running", "blocked", "idle", "parked", "done"])
        self.assertEqual(result["alice"], ["0", "1", "1", "0", "0", "1"])
        self.assertEqual(result["bob"], ["0", "1", "0", "0", "0", "0"])
        self.assertEqual(result["cara"], ["0", "0", "0", "1", "1", "0"])

    # 4. Insights.

    def insights(self, people):
        """An answer in the contract's shape, over two weeks."""
        row = lambda member, name: {"member": member, "name": name, "perWeek": [{"opened": 1, "moved": 2, "done": 0}, {"opened": 0, "moved": 1, "done": 1}],
                                    "medianDaysToDone": 1.5, "hoursIn": {"running": 10, "blocked": 2, "parked": 0, "you": 1}, "stale": 0, "openAsks": 1, "running": 1,
                                    "noteMedianHours": {"take": 0.5, "done": 3}, "deadlines": [{"card": "x", "label": "W1", "title": "Due soon", "deadline": PAST, "overdue": True}]}
        return {"weeks": ["2026-12-07", "2026-12-14"], "asOf": utc_in(-300), "role": "member" if len(people) == 1 else "admin",
                "team": {"perWeek": [{"opened": 4, "moved": 9, "done": 2}, {"opened": 3, "moved": 5, "done": 4}], "medianDaysToDone": 2.25, "stale": 3, "openAsks": 2, "running": 4,
                         "areas": [{"area": "Infra", "open": 3, "doneInWindow": 1}], "deadlines": {"overdue": 1, "next14": 2}},
                "people": [row(m, n) for m, n in people],
                "waits": [{"from": "bob", "card": "w5", "label": "W5", "on": "alice", "since": utc_in(-86400), "via": "blockedBy"}],
                "decisions": [{"member": "alice", "card": "a13", "label": "W13", "title": "Which release gate?", "choice": "Ship the canary", "at": utc_in(-3600)},
                              {"member": "cara", "card": "c1", "label": "W1", "title": "Which branch?", "choice": "Keep main", "at": utc_in(-7200)}]}

    def read_insights(self, insights):
        fixture = dict(self.board(), insights=insights, insightsAt=utc_in(-120))
        return self.probe(fixture, ROWS + """
const table = (id) => byId(id) ? [...byId(id).querySelectorAll("tr")].slice(1).map(r => [...r.children].map(c => c.textContent)) : null;
const result = { asOf: byId("teamBody").querySelector(".wait").textContent, weeks: table("insightsWeeks"), people: table("insightsPeople"), waits: table("insightsWaits"),
                 deadlines: table("insightsDeadlines"), late: !!byId("teamBody").querySelector("#insightsDeadlines .duemark.late"), areas: table("insightsAreas"),
                 decisions: table("insightsDecisions"), decisionHeads: byId("insightsDecisions") ? [...byId("insightsDecisions").querySelectorAll("th")].map(h => h.textContent) : null, none: byId("teamBody").textContent.includes("No insights yet."), today: !!byId("teamToday") };
if (byId("insightsDecisionFilter")) { byId("insightsDecisionFilter").focus(); type(byId("insightsDecisionFilter"), "canary"); await wait(50); result.filtered = table("insightsDecisions"); result.focused = document.activeElement.id; }
finish(result);
""", hash="#team/insights")

    def test_insights_for_a_member_draw_one_people_row(self):
        result = self.read_insights(self.insights([("bob", "Bob")]))
        self.assertRegex(result["asOf"], r"^As of \d\d:\d\d \S+, over 2 weeks\.$")
        self.assertEqual(result["weeks"], [["2026-12-07", "4", "9", "2"], ["2026-12-14", "3", "5", "4"]])
        self.assertEqual(result["people"], [["Bob", "1", "3", "1", "1.5", "10", "2", "0", "1", "0", "1", "0.5", "3"]])
        self.assertEqual([w[:3] + w[4:] for w in result["waits"]], [["Bob", "W5", "Alice", "Blocked by"]])
        self.assertEqual(result["deadlines"], [["Bob", "W1 Due soon", PAST]])
        self.assertTrue(result["late"])
        self.assertEqual(result["areas"], [["Infra", "3", "1"]])
        self.assertEqual(result["decisionHeads"], ["When", "Name", "Decision", "Choice"])
        self.assertEqual([d[1:] for d in result["decisions"]], [["Alice", "W13: Which release gate?", "Ship the canary"], ["Cara", "W1: Which branch?", "Keep main"]])
        self.assertTrue(result["today"])

    def test_insights_for_an_admin_draw_every_row_and_the_filter_narrows_decisions(self):
        result = self.read_insights(self.insights([("alice", "Alice"), ("bob", "Bob"), ("cara", "Cara")]))
        self.assertEqual([p[0] for p in result["people"]], ["Alice", "Bob", "Cara"])
        self.assertEqual([d[1:] for d in result["filtered"]], [["Alice", "W13: Which release gate?", "Ship the canary"]])
        self.assertEqual(result["focused"], "insightsDecisionFilter")

    def test_no_insights_yet(self):
        result = self.read_insights(None)
        self.assertTrue(result["none"])
        self.assertIsNone(result["people"])
        # The overview lists still show.
        self.assertTrue(result["today"])

    # 5. Settings and the areas editor.

    def test_an_admin_edits_the_areas_and_a_member_sees_no_editor(self):
        fixture = self.board()
        fixture["team"]["link"]["role"] = "admin"
        fixture["team"]["areas"] = ["Infra", "UI"]
        script = ROWS + """
const result = { editor: !!byId("teamAreaNew"), link: byId("teamLinkLine") ? byId("teamLinkLine").textContent : "" };
if (result.editor) {
  result.areas = [...byId("teamAreas").querySelectorAll(".areatag")].map(a => a.firstChild.textContent.trim());
  type(byId("teamAreaNew"), "  Docs "); byId("teamAreaAdd").click(); await wait(50);
  button(byId("teamAreas"), "Remove").click(); await wait(50);
}
finish(result);
"""
        admin = self.probe(fixture, script, hash="#team/settings")
        self.assertTrue(admin["editor"])
        self.assertEqual(admin["areas"], ["Infra", "UI"])
        self.assertEqual([c[1] for c in admin["calls"] if c[0] == "setAreas"], [["Infra", "UI", "Docs"], ["UI"]])
        self.assertIn("Core on http://hub:8790, as Bob (admin)", admin["link"])
        member = self.probe(self.board(), script, hash="#team/settings")
        self.assertFalse(member["editor"])
        self.assertIn("Leave", member["link"])

    # 6. Deadline and area on cards.

    def test_deadline_and_area_show_on_board_cards_and_late_is_red(self):
        streams = [{"id": "w1", "no": 1, "title": "Late", "state": "running", "deadline": PAST, "area": "Infra"},
                   {"id": "w2", "no": 2, "title": "Later", "state": "idle", "deadline": FUTURE},
                   {"id": "w3", "no": 3, "title": "Done late", "state": "done", "deadline": PAST},
                   {"id": "w4", "no": 4, "title": "Plain", "state": "idle"}]
        result = self.probe({"docs": {"streams": streams}}, """
const marks = (id) => [...byId("head-" + id).querySelectorAll(".duemark, .areatag")].map(m => [m.className, m.textContent]);
const color = (node) => getComputedStyle(node).color, bad = document.createElement("span"); bad.style.color = "var(--bad)"; document.body.append(bad);
finish({ w1: marks("w1"), w2: marks("w2"), w3: marks("w3"), w4: marks("w4"), red: [color(byId("head-w1").querySelector(".duemark")), color(byId("head-w2").querySelector(".duemark")), color(bad)] });
""")
        self.assertEqual(result["w1"], [["duemark late", "due " + PAST], ["areatag", "Infra"]])
        self.assertEqual(result["w2"], [["duemark", "due " + FUTURE]])
        self.assertEqual(result["w3"], [["duemark", "due " + PAST]])
        self.assertEqual(result["w4"], [])
        late, plain, bad = result["red"]
        self.assertNotEqual(late, plain)
        self.assertEqual(late, bad)

    def test_my_card_writes_and_clears_its_deadline_and_area(self):
        streams = [{"id": "w1", "no": 1, "title": "Mine", "state": "running", "deadline": PAST, "readAt": "2026-12-01T00:00:00Z", "updatedAt": "2026-12-01T00:00:00Z"},
                   {"id": "w2", "no": 2, "title": "Free text", "state": "idle"}]
        team = self.team(areas=["Infra", "UI"])
        # Since 0.39.0 the boxes are in the Actions menu: Deadline... and Area... each open a small form in the note box.
        script = """
const set = async (id, value) => { const box = byId(id); box.value = value; box.dispatchEvent(new Event("change")); await wait(50); };
const open = async (id, label) => { button(byId("notebar-" + id), label).click(); await wait(50); };
byId("head-w1").click(); byId("head-w2").click(); await wait(50);
const result = { inMenu: ["w1", "w2"].map(id => [...byId("actionsmenu-" + id).querySelectorAll("button")].map(b => b.textContent).filter(t => t.endsWith("..."))),
                 closedBoxes: [byId("deadline-w1"), byId("area-w1")].every(b => b === null) };
await open("w1", "Deadline...");
result.date = byId("deadline-w1").value; result.form = byId("deadline-w1").closest(".planform").getAttribute("aria-label");
await set("deadline-w1", "2026-12-31");
await set("deadline-w1", "");
await open("w1", "Area...");
Object.assign(result, { areaKind: byId("area-w1").tagName, options: byId("area-w1").tagName === "SELECT" ? [...byId("area-w1").options].map(o => o.textContent) : null, dateGone: byId("deadline-w1") === null });
await set("area-w1", "UI");
await open("w2", "Area...");
result.freeKind = byId("area-w2").tagName;
if (result.freeKind === "INPUT") await set("area-w2", "  Docs ");
button(byId("notebar-w2"), "Done").click(); await wait(50);
result.closed = byId("area-w2") === null;
finish(result);
"""
        on_team = self.probe({"team": team, "docs": {"streams": streams}}, script)
        self.assertEqual(on_team["inMenu"], [["Send to...", "Move under...", "Blocked by...", "Deadline...", "Area..."]] * 2)
        self.assertTrue(on_team["closedBoxes"])
        self.assertEqual((on_team["form"], on_team["dateGone"], on_team["closed"]), ("Deadline", True, True))
        self.assertEqual(on_team["date"], PAST)
        self.assertEqual([on_team["areaKind"], on_team["options"]], ["SELECT", ["No area", "Infra", "UI"]])
        writes = [c[1][0] for c in on_team["calls"] if c[0] == "batch"]
        self.assertEqual([(w["op"], w["collection"], w["doc_id"]) for w in writes], [("update", "streams", "w1")] * 3)
        self.assertEqual([{k: v for k, v in w["data"].items() if k in ("deadline", "area")} for w in writes],
                         [{"deadline": "2026-12-31"}, {"deadline": None}, {"area": "UI"}])
        # Written as a card update the person made: updatedAt, and readAt with it on a card that was read.
        self.assertEqual(writes[0]["data"]["updatedAt"], writes[0]["data"]["readAt"])
        # Off a team, the area is free text.
        solo = self.probe({"docs": {"streams": streams}}, script)
        self.assertEqual([solo["areaKind"], solo["freeKind"]], ["INPUT", "INPUT"])
        solo_writes = [c[1][0] for c in solo["calls"] if c[0] == "batch"]
        self.assertEqual([(w["doc_id"], w["data"].get("area")) for w in solo_writes if "area" in w["data"]], [("w1", "UI"), ("w2", "Docs")])

    def test_the_side_panel_shows_a_teammates_late_deadline_and_area(self):
        result = self.probe(self.board(), ROWS + """
byId("teamToggle").click(); await wait(100);
const cells = [column(4)[2], column(5)[2], !!document.querySelector('#cardsTable tr[data-card="alice/a12"] .duemark.late')];
document.querySelector('#cardsTable tr[data-card="alice/a12"]').click(); await wait(100);
finish({ cells, panel: [...byId("teamPanel").querySelectorAll(".duemark, .areatag")].map(m => [m.className, m.textContent]) });
""")
        self.assertEqual(result["cells"], ["Infra", PAST, True])
        self.assertEqual(result["panel"], [["duemark late", "due " + PAST], ["areatag", "Infra"]])

    # 9. The offline marker and the search box's placeholder.

    def test_an_offline_or_unreconciled_teammate_is_marked_in_three_places(self):
        fixture = self.board()
        members = fixture["team"]["members"]
        members[2].update(presence="away", lastSeen="2026-12-20T09:30:00Z")
        members.append({"id": "dan", "name": "Dan", "presence": "online", "timeZone": "UTC", "cards": 1, "asks": 0, "reconciled": True})
        for c in fixture["cards"]["alice"]:
            c["reconciled"] = False
        fixture["cards"]["dan"] = [card("d1", "W3", "Dan's work", "idle", reconciled=True, updatedAt=utc_in(-10))]
        fixture["card"]["cara/c1"] = {"card": fixture["cards"]["cara"][0]}
        result = self.probe(fixture, ROWS + """
byId("teamToggle").click(); await wait(100);
const mark = (root) => { const m = root.querySelector(".offline"); return m ? m.textContent : ""; };
const person = (id) => mark(document.querySelector('#cardsTable tr[data-card="' + id + '"]').children[0]);
const result = { cells: Object.fromEntries(["alice/a12", "cara/c1", "dan/d1", "bob/w5"].map(id => [id, person(id)])) };
document.querySelector('#cardsTable tr[data-card="cara/c1"]').click(); await wait(100);
result.panelCara = mark(byId("teamPanel"));
document.querySelector('#cardsTable tr[data-card="dan/d1"]').click(); await wait(100);
result.panelDan = mark(byId("teamPanel"));
await tab("people");
result.people = Object.fromEntries(["alice", "bob", "cara", "dan"].map(id => [id, mark(byId("peopleTable").querySelector('tr[data-member="' + id + '"]'))]));
finish(result);
""")
        cara = "offline, as of 12-20 09:30 UTC"
        self.assertEqual(result["cells"], {"alice/a12": "offline", "cara/c1": cara, "dan/d1": "", "bob/w5": ""})
        self.assertEqual(result["panelCara"], cara)
        self.assertEqual(result["panelDan"], "")
        self.assertEqual(result["people"], {"alice": "offline", "bob": "", "cara": cara, "dan": ""})

    def test_a_roster_row_not_reconciled_marks_the_teammate_offline(self):
        fixture = self.board()
        # Alice is online and her cards carry no reconciled key: only the hub's roster row says her board has not
        # reconnected since the hub started.
        fixture["team"]["members"][0].update(reconciled=False, lastSeen="2026-12-21T08:00:00Z")
        fixture["team"]["members"][2].update(presence="online")
        result = self.probe(fixture, ROWS + """
byId("teamToggle").click(); await wait(100);
const mark = (root) => { const m = root.querySelector(".offline"); return m ? m.textContent : ""; };
const result = { alice: mark(document.querySelector('#cardsTable tr[data-card="alice/a12"]').children[0]),
                 cara: mark(document.querySelector('#cardsTable tr[data-card="cara/c1"]').children[0]) };
document.querySelector('#cardsTable tr[data-card="alice/a12"]').click(); await wait(100);
result.panel = mark(byId("teamPanel"));
await tab("people");
result.people = mark(byId("peopleTable").querySelector('tr[data-member="alice"]'));
finish(result);
""")
        alice = "offline, as of 12-21 08:00 UTC"
        self.assertEqual(result["alice"], alice)
        self.assertEqual(result["cara"], "")
        self.assertEqual(result["panel"], alice)
        self.assertEqual(result["people"], alice)

    def test_typed_area_and_deadline_survive_a_redraw_and_write_on_change(self):
        streams = [{"id": "w2", "no": 2, "title": "Free text", "state": "idle"}]
        result = self.probe({"docs": {"streams": streams}}, """
byId("head-w2").click(); await wait(50);
button(byId("notebar-w2"), "Area...").click(); await wait(50);
byId("area-w2").focus(); type(byId("area-w2"), "Infra");
render(); await wait(20);
const result = { kept: [byId("area-w2").value, document.activeElement.id] };
button(byId("notebar-w2"), "Deadline...").click(); await wait(50);
const date = byId("deadline-w2"); date.value = "2026-12-31"; date.dispatchEvent(new Event("input", { bubbles: true }));
render(); await wait(20);
result.kept.push(byId("deadline-w2").value);
result.writesBefore = calls.filter(c => c[0] === "batch").length;
byId("deadline-w2").dispatchEvent(new Event("change")); await wait(50);
// The area's draft outlives its form: the form opened again shows it, and its change writes it.
button(byId("notebar-w2"), "Area...").click(); await wait(50);
result.areaAgain = byId("area-w2").value;
byId("area-w2").dispatchEvent(new Event("change")); await wait(50);
finish(result);
""")
        self.assertEqual(result["kept"], ["Infra", "area-w2", "2026-12-31"])
        self.assertEqual((result["writesBefore"], result["areaAgain"]), (0, "Infra"))
        writes = [c[1][0]["data"] for c in result["calls"] if c[0] == "batch"]
        self.assertEqual([{k: v for k, v in w.items() if k in ("area", "deadline")} for w in writes], [{"deadline": "2026-12-31"}, {"area": "Infra"}])

    def test_areas_refused_by_an_older_hub_show_the_hubs_text_by_the_editor(self):
        fixture = self.board()
        fixture["team"]["link"]["role"] = "admin"
        fixture["setAreasError"] = "the hub is older than 0.37.0"
        result = self.probe(fixture, """
type(byId("teamAreaNew"), "Docs"); byId("teamAreaAdd").click(); await wait(50);
finish({ shown: byId("teamAreasError") ? byId("teamAreasError").textContent : null, typed: byId("teamAreaNew").value, banner: byId("err").hidden ? "" : byId("err").textContent });
""", hash="#team/settings")
        self.assertEqual(result["shown"], "The areas were not saved: the hub is older than 0.37.0.")
        self.assertEqual(result["typed"], "Docs")
        self.assertEqual(result["banner"], "")

    def test_the_search_box_says_how_to_jump_to_it(self):
        # The whole hint where the box is wide, on focus; the short one in the narrow box (0.39.0).
        result = self.probe({}, 'const box = byId("boardSearch"), narrow = box.placeholder; box.focus(); const wide = box.placeholder; box.blur(); finish({ hints: [narrow, wide, box.placeholder] });')
        self.assertEqual(result["hints"], ["Search (press /)", "Search the board (press / to jump here)", "Search (press /)"])


if __name__ == "__main__":
    unittest.main()
