"""Tests of the page's parts of team phase 3 (river-board 0.36.0): the board search, the blocked look and Unblock,
the Team view from one call, Track, and Blocked by. Standard library, with node and headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p 'test_team3_page.py'

The Chrome tests load the whole page from a file, with the board's store and the board server's shim stood in for:
the shim's team routes (track, untrack, blockedby, unblock, and presence with its tab) are stubs that record each
call, as the contract names them, so these tests need no board server and no hub.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import test_board
from test_board import CHROME, NODE, page_function

PAGE = test_board.PAGE


def utc_in(seconds):
    """An ISO UTC time this many seconds from now, to the second."""
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


@unittest.skipUnless(NODE, "needs node to run the page's code")
class MatchCardTest(unittest.TestCase):
    """matchCard, the plain function behind the board search, under node."""

    run_page_code = test_board.PageCodeTest.run_page_code

    def match(self, cases):
        """matchCard on each case [query, card, items, talk], with the page's own helpers."""
        page = PAGE.read_text()
        names = ["searchFold", "searchWords", "wordRanges", "searchSnippet", "matchCard", "hasNumber", "cardLabel", "askId", "blockText", "tableParts"]
        consts = [line for line in page.splitlines() if line.startswith(("const SEARCH_SNIPPET", "const ASK_LETTERS"))]
        script = "\n".join(consts) + "\n" + "\n".join(page_function(name, page) for name in names) + """
const cases = """ + json.dumps(cases) + """;
console.log(JSON.stringify(cases.map(([query, card, items, talk]) => matchCard(query, card, items, talk))));
"""
        return self.run_page_code(script)

    def test_each_place_a_word_can_match(self):
        card = {"id": "w12-3", "no": 12, "sub": 3, "title": "Release prep", "summary": "The suite runs.", "blocks": [{"t": "list", "v": ["check the gate", "write the note"]}]}
        items = [{"id": "i7", "stream": "w12-3", "title": "Which branch?", "reply": "main", "answer": "Merged the hotfix."}]
        talk = [{"id": "t3", "stream": "w12-3", "at": "2026-12-19T10:00:00Z", "text": "The canary flaked twice."}]
        label, title, block, answer, line, reply, none = self.match([
            ["w12.3", card, items, talk], ["release", card, items, talk], ["gate", card, items, talk],
            ["hotfix", card, items, talk], ["canary", card, items, talk], ["main", card, items, talk], ["nowhere", card, items, talk]])
        # Each match says where it is: its kind, and the block's index, the item's id or the talk line's id (0.39.0).
        self.assertEqual(label, [{"where": "in the label", "text": "W12.3", "kind": "label"}])
        self.assertEqual(title, [{"where": "in the title", "text": "Release prep", "kind": "title"}])
        self.assertEqual(block, [{"where": "in the card's text", "text": "- check the gate - write the note", "kind": "block", "block": 0}])
        self.assertEqual(answer, [{"where": "in an answer", "text": "Merged the hotfix.", "kind": "answer", "item": "i7"}])
        self.assertEqual(line, [{"where": "in a talk line, 12-19", "text": "The canary flaked twice.", "kind": "talk", "talk": "t3"}])
        self.assertEqual(reply, [{"where": "in your reply", "text": "main", "kind": "reply", "item": "i7"}])
        self.assertEqual(none, [])

    def test_case_and_accents_are_ignored(self):
        card = {"id": "a", "title": "Café résumé", "next": "DEPLOY to staging"}
        accented, plain, upper = self.match([["cafe RESUME", card, [], []], ["déploy", card, [], []], ["CAFÉ", {"id": "b", "title": "cafe"}, [], []]])
        self.assertEqual(accented, [{"where": "in the title", "text": "Café résumé", "kind": "title"}])
        self.assertEqual(plain, [{"where": "in Next", "text": "DEPLOY to staging", "kind": "next"}])
        self.assertEqual(upper, [{"where": "in the title", "text": "cafe", "kind": "title"}])

    def test_every_word_must_be_on_the_card(self):
        card = {"id": "a", "title": "Canary veto", "blocked": "Waiting on Iris", "waitingOn": "a run"}
        both, missing, teammate = self.match([["veto iris", card, [], []], ["veto dora", card, [], []],
                                              ["w7 ship", {"id": "x", "label": "W7", "title": "Ship it"}, [], []]])
        self.assertEqual(both, [{"where": "in the title", "text": "Canary veto", "kind": "title"}, {"where": "in Blocked on", "text": "Waiting on Iris", "kind": "blocked"}])
        self.assertEqual(missing, [])
        # A teammate's card brings its own label.
        self.assertEqual(teammate, [{"where": "in the label", "text": "W7", "kind": "label"}, {"where": "in the title", "text": "Ship it", "kind": "title"}])

    def test_a_long_text_is_cut_around_its_first_match(self):
        text = "word " * 60 + "the needle is here " + "tail " * 60
        [[hit]] = self.match([["needle", {"id": "a", "summary": text}, [], []]])
        self.assertTrue(hit["text"].startswith("…") and hit["text"].endswith("…"), hit["text"])
        self.assertIn("the needle is here", hit["text"])
        self.assertLessEqual(len(hit["text"]), 162)


    def test_a_null_block_and_a_talk_line_without_text_are_skipped(self):
        card = {"id": "a", "title": "Release", "blocks": [None, {"t": "p", "v": "the gate"}]}
        talk = [{"id": "t1", "stream": "a", "at": "2026-12-19T10:00:00Z"}, {"id": "t2", "stream": "a", "at": "2026-12-19T11:00:00Z", "text": "gate passed"}]
        [hits] = self.match([["gate", card, [], talk]])
        # The block keeps its index in the card's blocks, the null one counted.
        self.assertEqual(hits, [{"where": "in the card's text", "text": "the gate", "kind": "block", "block": 1}, {"where": "in a talk line, 12-19", "text": "gate passed", "kind": "talk", "talk": "t2"}])

# The board's store and the board server's shim, stood in for before the page's own script runs. Every call to the
# shim lands in `calls` as [name, body]; page errors land there as ["error", text].
STUBS = """
const fixture = __FIXTURE__;
const calls = [];
// Every group open (0.39.0 folds Idle and Parked by default, and those that came in 0.56.0 are folded unless named here), unless the fixture gives the folds, or "default"
// to keep the page's own.
if (fixture.folds !== "default") localStorage.setItem("board-folded-states", JSON.stringify(fixture.folds || ["sent", "following", "over"]));
window.addEventListener("error", (e) => calls.push(["error", String(e.message)]));
window.addEventListener("unhandledrejection", (e) => calls.push(["error", String(e.reason && e.reason.message || e.reason)]));
const record = (name, value) => async (body) => { calls.push([name, body === undefined ? null : body]); return value; };
const snapshot = (docs) => ({ docs: docs.map(d => ({ id: d.id, data: () => Object.assign({}, d) })) });
const db = {
  batch: record("batch", { results: [] }),
  collection: (name) => ({ add: record("add", { id: "added" }), onSnapshot: (callback) => { callback(snapshot((fixture.docs || {})[name] || [])); return () => {}; } }),
  doc: (path) => ({ get: async () => ({ exists: false, data: () => undefined }), set: record("set " + path, {}), update: record("update " + path, {}),
                    delete: record("delete " + path, {}), acquire: async () => ({ acquired: true }) }),
};
window.claude = { use: async (name) => name === "db" ? db : null };
window.board = {
  onListening: (callback) => callback(fixture.listening || { sessions: ["home"], home: "home" }), onTurn: () => {},
  presence: (active, tab) => { calls.push(["presence", [active, tab === undefined ? null : tab]]); return Promise.resolve(); },
  meters: async () => ({}), ping: async () => ({}), version: "test", changelog: async () => [], doctor: async () => ({ lines: [], sessions: [] }),
  endWaiter: async () => ({}), moveToArea: record("moveToArea", { moved: [], item: null }), changeAreas: record("changeAreas", { areas: [{ id: "new", name: "New", session: "home" }] }), explain: async () => ({}), turns: async () => [], moveUnder: async () => ({}), moveOut: async () => ({}),
  attach: async () => ({}), attachmentUrl: () => "",
  team: {
    info: record("info", fixture.team || { link: { state: "not joined" } }), invites: async () => ({ invites: [] }),
    overview: record("overview", { moved: [], stalled: [], decisions: [] }),
    cards: async (member) => { calls.push(["cards", member]); return { cards: (fixture.cards || {})[member] || [] }; },
    card: async (member, id) => { calls.push(["card", [member, id]]); return (fixture.card || {})[member + "/" + id]; },
    track: record("track", { card: "track-card-new" }), untrack: record("untrack", {}), blockedby: record("blockedby", {}), unblock: record("unblock", {}),
    send: record("send", {}), take: record("take", {}), reply: record("reply", {}), done: record("done", {}),
    allCards: async () => { calls.push(["allCards", null]); return { cards: fixture.cards || {}, fetchedAt: null }; },
    insights: async () => { calls.push(["insights", null]); return { insights: fixture.insights || null, insightsAt: fixture.insightsAt || null }; },
    setAreas: async (body) => { calls.push(["setAreas", body]); if (fixture.setAreasError) throw new Error(fixture.setAreasError); return {}; },
  },
};
"""

# What a probe uses: waits in Chrome's virtual time, typing, keys, clicks, and reading the cards on the board.
PROBE_HELPERS = """
const wait = (ms) => new Promise(done => setTimeout(done, ms));
const byId = (id) => document.getElementById(id);
const shown = () => [...document.querySelectorAll("#streams .stream")].map(c => c.dataset.stream);
const type = (box, text) => { box.value = text; box.dispatchEvent(new Event("input", { bubbles: true })); };
const key = (target, name) => target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }));
// A button that sends to a choice of people says "Send to" and has the name in the button beside it: here it goes by both.
const nameOf = (b) => b.matches(".sendpart") ? b.getAttribute("aria-label") : b.textContent;
const buttons = (root) => [...root.querySelectorAll("button")].map(nameOf);
const button = (root, label) => [...root.querySelectorAll("button")].find(b => nameOf(b) === label);
// Chooses who gets it in the list of the button `key`: one entry by its name, or several people, each with a tick.
const sendTo = (key, ...names) => {
  if (!byId("tolist-" + key)) byId("to-" + key).click();
  const entry = (name) => [...byId("tolist-" + key).querySelectorAll('[role="option"]')].find(b => b.textContent === name);
  if (names.length === 1) { entry(names[0]).click(); return; }
  entry("Several people...").click();
  for (const label of byId("tolist-" + key).querySelectorAll("label")) { const tick = label.querySelector("input"); if (tick.checked !== names.includes(label.textContent)) tick.click(); }
  byId("totake-" + key).click();
};
// Whose names stand in that button.
const chosenFor = (key) => { const names = byId("to-" + key).title; return names ? names.split(/, | and /) : []; };
const headLines = (id) => [...byId("head-" + id).querySelectorAll(".stream-line")].map(l => l.textContent);
const frame = (id) => document.querySelector('#streams .stream[data-stream="' + id + '"]').className;
const finish = (result) => { byId("out").textContent = JSON.stringify(Object.assign(result, { calls })); };
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageChromeTest(unittest.TestCase):
    """The whole page in headless Chrome, with fixture data and the shim's routes stubbed."""

    def probe(self, fixture, script, hash="", width=1280):
        """Runs `script` (an async body) after the page has drawn, and gives back what it passed to finish(). `hash` is
        put after the page's address, as a link would."""
        page = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\n', "", PAGE.read_text())
        html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><script>' + STUBS.replace("__FIXTURE__", json.dumps(fixture)) + "</script>\n"
                + page + '\n<pre id="out"></pre><script>' + PROBE_HELPERS + "(async () => { await wait(300);\n" + script
                + "\n})().catch(e => { byId('out').textContent = JSON.stringify({ probeError: String(e && e.stack || e), calls }); });</script></html>")
        folder = Path(tempfile.mkdtemp(prefix="board-team3-"))
        try:
            (folder / "page.html").write_text(html)
            dumped = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic",
                                     "--window-size=" + str(width) + ",900", "--virtual-time-budget=20000", "--user-data-dir=" + str(folder / "profile"),
                                     "--dump-dom", (folder / "page.html").as_uri() + hash], capture_output=True, text=True, timeout=90, env=dict(os.environ, HOME=test_board.REAL_HOME)).stdout
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        found = re.search(r'<pre id="out">(.*?)</pre>', dumped, re.S)
        self.assertTrue(found and found.group(1), dumped[-800:])
        result = json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))
        self.assertNotIn("probeError", result, result.get("probeError"))
        self.assertEqual([c for c in result["calls"] if c[0] == "error"], [])
        return result

    def team(self, **extra):
        """A joined team, Bob's board, with Alice and Cara."""
        link = {"state": "connected", "team": "Core", "hub": "http://hub:8790", "name": "Bob", "memberId": "bob", "role": "member",
                "sharing": "on", "visibility": "public", "marks": {}}
        members = [{"id": "alice", "name": "Alice", "presence": "online", "timeZone": "UTC", "cards": 2, "asks": 0},
                   {"id": "bob", "name": "Bob", "presence": "online", "timeZone": "UTC", "cards": 1, "asks": 0},
                   {"id": "cara", "name": "Cara", "presence": "away", "timeZone": "UTC", "cards": 1, "asks": 0}]
        overview = {"moved": [{"member": "alice", "memberName": "Alice", "id": "a12", "label": "W12", "title": "Ship it", "state": "running", "news": "Moved to running"}],
                    "stalled": [], "decisions": []}
        return dict({"link": link, "members": members, "overview": overview, "fetchedAt": utc_in(-60), "hubOk": True}, **extra)

    def test_the_search_box_filters_the_list_and_escape_restores_it(self):
        streams = [
            {"id": "w1", "no": 1, "title": "Release prep", "state": "running"},
            {"id": "w1-1", "no": 1, "sub": 1, "parent": "w1", "title": "Gate run", "state": "idle", "summary": "Canary déployé"},
            {"id": "w2", "no": 2, "title": "Canary veto", "state": "idle"},
            {"id": "w3", "no": 3, "title": "Unrelated", "state": "idle"},
            {"id": "w4", "no": 4, "title": "Nothing here", "state": "idle"},
            {"id": "w5", "no": 5, "title": "Old canary", "state": "done"},
            {"id": "w6", "no": 6, "title": "Archived canary", "state": "done", "archived": True},
        ]
        talk = [{"id": "t1", "stream": "w3", "who": "claude", "at": "2026-12-19T10:00:00Z", "text": "The canary flaked at noon."}]
        result = self.probe({"docs": {"streams": streams, "talk": talk}}, """
const box = byId("boardSearch"), result = { before: shown() };
key(document.body, "/");
result.focused = document.activeElement === box;
type(box, "canary"); await wait(50);
result.after = shown(); result.count = byId("searchCount").textContent; result.archivedToggle = !byId("searchRow").hidden;
result.lines = Object.fromEntries(result.after.map(id => [id, [...byId("head-" + id).querySelectorAll(".searchline")].map(l => l.textContent)]));
result.marks = [...byId("head-w3").querySelectorAll("mark.hit")].map(m => m.textContent);
result.archiveHidden = byId("archiveSec").hidden;
byId("searchArchived").click(); await wait(50);
result.withArchived = shown(); result.countWithArchived = byId("searchCount").textContent;
byId("searchArchived").click();
type(box, "deploye gate"); await wait(50);
result.twoWords = shown(); result.twoWordsLine = byId("head-w1-1").querySelector(".searchline").textContent;
result.twoWordsMarks = [...byId("head-w1-1").querySelectorAll("mark.hit")].map(m => m.textContent);
type(box, "zzz"); await wait(50);
result.none = [shown(), byId("streams").textContent];
key(box, "Escape"); await wait(50);
result.restored = shown(); result.cleared = [box.value, byId("searchCount").textContent, byId("searchRow").hidden];
key(box, "Escape");
result.leftBox = document.activeElement !== box;
finish(result);
""")
        self.assertEqual(sorted(result["before"]), ["w1", "w1-1", "w2", "w3", "w4", "w5"])
        self.assertTrue(result["focused"])
        # The matching cards, done ones too, in their groups. Since 0.39.0 the parent of a match (w1) is not added.
        # Idle first (w3, with news from its talk line, leads it), then done.
        self.assertEqual(result["after"], ["w3", "w1-1", "w2", "w5"])
        self.assertEqual(result["count"], "4 cards")
        self.assertTrue(result["archivedToggle"])
        self.assertEqual(result["lines"]["w3"], ["in a talk line, 12-19: The canary flaked at noon."])
        self.assertEqual(result["lines"]["w1-1"], ["in the summary: Canary déployé"])
        self.assertEqual(result["lines"]["w2"], ["in the title: Canary veto"])
        self.assertEqual(result["marks"], ["canary"])
        self.assertTrue(result["archiveHidden"])
        self.assertEqual(result["withArchived"][-1], "w6")
        self.assertEqual(result["countWithArchived"], "5 cards")
        # Two words, one of them typed without its accents, found in two places of the card: the line shows the first.
        self.assertEqual(result["twoWords"], ["w1-1"])
        # Two matches: the first as the link, then their count and the buttons to the previous and the next one.
        self.assertEqual(result["twoWordsLine"], "in the title: Gate run2 matches\u2039\u203a")
        self.assertEqual(result["twoWordsMarks"], ["Gate"])
        self.assertEqual(result["none"], [[], "No card matches the search."])
        self.assertEqual(result["restored"], result["before"])
        self.assertEqual(result["cleared"], ["", "", True])
        self.assertTrue(result["leftBox"])

    def test_a_blocked_card_shows_its_line_and_unblock(self):
        read = {"updatedAt": "2026-12-01T10:00:00Z", "readAt": "2026-12-01T10:00:00Z"}
        streams = [
            dict({"id": "b1", "no": 7, "title": "Waits on Iris", "state": "blocked", "blocked": "Waiting on Iris", "due": utc_in(3 * 86400)}, **read),
            {"id": "b2", "no": 8, "title": "Has news", "state": "blocked", "blocked": "Waiting on Dora.", "updatedAt": "2026-12-02T10:00:00Z", "readAt": "2026-12-01T10:00:00Z"},
            dict({"id": "b3", "no": 9, "title": "Nudge passed", "state": "blocked", "blocked": "Waiting on the review", "due": utc_in(-3600)}, **read),
            dict({"id": "i1", "no": 10, "title": "Idle", "state": "idle"}, **read),
        ]
        result = self.probe({"docs": {"streams": streams}}, """
const result = { frames: Object.fromEntries(["b1", "b2", "b3", "i1"].map(id => [id, frame(id).includes(" dim")])),
                 lines: Object.fromEntries(["b1", "b2", "b3"].map(id => [id, headLines(id)])), overdue: byId("head-b3").querySelector(".stream-line.overdue") !== null };
byId("head-b1").click(); await wait(50);
result.buttons = buttons(byId("notebar-b1"));
button(byId("notebar-b1"), "Unblock").click(); await wait(50);
byId("head-i1").click(); await wait(50);
result.idleButtons = buttons(byId("notebar-i1"));
finish(result);
""")
        # Dimmed like a parked card, unless it has news or its nudge date is past.
        self.assertEqual(result["frames"], {"b1": True, "b2": False, "b3": False, "i1": False})
        [b1] = result["lines"]["b1"]
        self.assertRegex(b1, r"^Blocked\. Waiting on Iris\. Nudge \d{4}-\d\d-\d\d \d\d:\d\d \S+\.$")
        self.assertEqual(result["lines"]["b2"], ["Blocked. Waiting on Dora."])
        self.assertTrue(result["lines"]["b3"][0].endswith(". Nudge due."), result["lines"]["b3"])
        self.assertTrue(result["overdue"])
        self.assertIn("Unblock", result["buttons"])
        self.assertNotIn("Unblock", result["idleButtons"])
        # Not on a team: no Blocked by....
        self.assertNotIn("Blocked by...", result["buttons"])
        self.assertIn(["unblock", {"card": "b1"}], result["calls"])

    def test_the_team_view_draws_roster_and_overview_from_one_call(self):
        result = self.probe({"team": self.team()}, """
byId("info-t:team").click(); await wait(100);
const result = { searchHidden: byId("headSearch").hidden, asOf: [...byId("teamBody").querySelectorAll(".wait")].map(w => w.textContent).filter(t => t.startsWith("The hub")) };
byId("teamTab-insights").click(); await wait(100);
result.today = byId("teamToday").textContent;
byId("teamTab-people").click(); await wait(50);
result.members = byId("peopleTable").textContent;
byId("teamBack").click(); await wait(50);
result.searchShown = !byId("headSearch").hidden;
finish(result);
""")
        self.assertIn("Ship it", result["today"])
        self.assertIn("Moved to running", result["today"])
        self.assertIn("Alice", result["members"])
        self.assertEqual(result["asOf"], [])
        self.assertTrue(result["searchHidden"])
        self.assertTrue(result["searchShown"])
        names = [c[0] for c in result["calls"]]
        self.assertNotIn("overview", names)
        self.assertGreaterEqual(names.count("info"), 1)
        # The presence calls say which view shows: the Team page at once, and back.
        presence = [c[1] for c in result["calls"] if c[0] == "presence"]
        self.assertEqual(presence[-2:], [[True, "team"], [True, "board"]])

    def test_the_team_view_says_as_of_when_the_hub_does_not_answer(self):
        fetched = utc_in(-600)
        result = self.probe({"team": self.team(hubOk=False, fetchedAt=fetched, rosterError="The hub did not answer")}, """
byId("info-t:team").click(); await wait(100);
const result = { waits: [...byId("teamBody").querySelectorAll(".wait")].map(w => w.textContent), errors: [...byId("teamBody").querySelectorAll(".err")].map(e => e.textContent) };
byId("teamTab-insights").click(); await wait(100);
result.today = byId("teamToday").textContent;
finish(result);
""")
        as_of = [line for line in result["waits"] if line.startswith("The hub does not answer.")]
        self.assertEqual(len(as_of), 1, result["waits"])
        # With its date when the ten minutes go back over midnight.
        self.assertRegex(as_of[0], r"^The hub does not answer\. As of (\d\d-\d\d )?\d\d:\d\d \S+\.$")
        self.assertEqual(result["errors"], [])
        # The copy still shows.
        self.assertIn("Ship it", result["today"])

    def open_teammate_card(self):
        """Steps that open Alice's W12 read-only in the Cards tab's side panel."""
        return """
byId("info-t:team").click(); await wait(100);
document.querySelector('#cardsTable tr[data-card="alice/a12"]').click(); await wait(100);
"""

    def teammate_cards(self):
        a12 = {"id": "a12", "label": "W12", "title": "Ship it", "state": "running", "news": "Moved to running"}
        a13 = {"id": "a13", "label": "W13", "title": "Finished", "state": "done"}
        return {"cards": {"alice": [a12, a13], "cara": [{"id": "c1", "label": "W1", "title": "Cara's work", "state": "idle"}]},
                "card": {"alice/a12": {"card": a12}}}

    def test_track_opens_a_form_with_the_five_filters(self):
        result = self.probe(dict({"team": self.team()}, **self.teammate_cards()), self.open_teammate_card() + """
const card = byId("teamCard"), result = { offered: buttons(card) };
byId("teamTrack").click(); await wait(50);
const form = byId("trackForm");
result.filters = [...form.querySelectorAll(".opt")].map(b => [b.textContent, b.getAttribute("aria-pressed")]);
result.phraseBefore = byId("trackPhrase") !== null;
button(form, "A phrase in news or next").click(); await wait(50);
result.disabled = button(byId("trackForm"), "Track").disabled;
type(byId("trackPhrase"), "  deploy  "); await wait(20);
result.enabled = !button(byId("trackForm"), "Track").disabled;
button(byId("trackForm"), "Track").click(); await wait(50);
result.closed = byId("trackForm") === null;
finish(result);
""")
        self.assertEqual(result["offered"], ["Send to Alice about this...", "Track", "Close"])
        self.assertEqual(result["filters"], [["Any change", "true"], ["State changes", "false"], ["New decisions", "false"],
                                             ["A phrase in news or next", "false"], ["Done only", "false"]])
        self.assertFalse(result["phraseBefore"])
        self.assertTrue(result["disabled"])
        self.assertTrue(result["enabled"])
        self.assertIn(["track", {"member": "alice", "card": "a12", "filter": {"kind": "phrase", "phrase": "deploy"}}], result["calls"])
        self.assertTrue(result["closed"])

    def test_tracked_by_and_tracking_lines_and_stop_tracking(self):
        track = {"member": "alice", "card": "a12", "filter": {"kind": "state"}, "label": "W12", "title": "Ship it"}
        streams = [
            {"id": "w8", "no": 8, "title": "Mine", "state": "idle", "trackedBy": ["Alice", "Cara"]},
            {"id": "w9", "no": 9, "title": "Also mine", "state": "idle", "trackedBy": []},
            {"id": "track-card-alice-a12", "no": 11, "title": "Tracking Alice's W12", "state": "blocked", "blocked": "Tracking Alice's W12 (state changes)", "team": {"track": track}},
            {"id": "track-card-alice-a14", "no": 12, "title": "Tracking Alice's W14", "state": "you",
             "team": {"track": dict(track, card="a14", label="W14", filter={"kind": "phrase", "phrase": "deploy"})}},
        ]
        result = self.probe(dict({"team": self.team(), "docs": {"streams": streams}}, **self.teammate_cards()), """
const result = { mine: headLines("w8"), none: headLines("w9"), tracking: headLines("track-card-alice-a12"), phrase: headLines("track-card-alice-a14") };
byId("head-track-card-alice-a12").click(); await wait(50);
result.trackingButtons = buttons(byId("notebar-track-card-alice-a12"));
button(byId("notebar-track-card-alice-a12"), "Stop tracking").click(); await wait(50);
""" + self.open_teammate_card() + """
const card = byId("teamCard");
result.view = [...card.querySelectorAll(".row .wait")].map(w => w.textContent); result.viewButtons = buttons(card);
button(card, "Stop tracking").click(); await wait(50);
finish(result);
""")
        self.assertEqual(result["mine"], ["Tracked by Alice, Cara."])
        self.assertEqual(result["none"], [])
        # The filter in words, in place of the blocked line, also while the card asks the person.
        self.assertEqual(result["tracking"], ["Tracking Alice's W12 (state changes)."])
        self.assertEqual(result["phrase"], ["Tracking Alice's W14 (\"deploy\" in news or next)."])
        self.assertIn("Stop tracking", result["trackingButtons"])
        self.assertNotIn("Unblock", result["trackingButtons"])
        self.assertNotIn("Blocked by...", result["trackingButtons"])
        self.assertEqual(result["view"], ["Tracking: state changes"])
        self.assertEqual(result["viewButtons"], ["Send to Alice about this...", "Change", "Stop tracking", "My card waits on this...", "Close"])
        self.assertEqual([c for c in result["calls"] if c[0] == "untrack"], [["untrack", {"card": "track-card-alice-a12"}]] * 2)

    def test_blocked_by_lists_my_cards_and_teammates_cards(self):
        streams = [
            {"id": "w9", "no": 9, "title": "Waits", "state": "idle"},
            {"id": "w10", "no": 10, "title": "Mine to wait on", "state": "running"},
            {"id": "w11", "no": 11, "title": "Mine and done", "state": "done"},
            {"id": "note-n1", "no": 12, "title": "From Alice", "state": "incoming", "team": {"noteId": "n1", "role": "recipient"}},
        ]
        result = self.probe(dict({"team": self.team(), "docs": {"streams": streams}}, **self.teammate_cards()), """
byId("head-w9").click(); await wait(50);
button(byId("notebar-w9"), "Blocked by...").click(); await wait(100);
const pick = () => byId("blockedby-w9");
const result = { groups: [...pick().querySelectorAll("optgroup")].map(g => [g.label, [...g.querySelectorAll("option")].map(o => o.textContent)]),
                 disabled: button(byId("notebar-w9"), "Mark blocked").disabled };
const choose = async (text) => { const o = [...pick().querySelectorAll("option")].find(x => x.textContent === text); pick().value = o.value; pick().dispatchEvent(new Event("change")); await wait(20); };
await choose("W12 Ship it");
button(byId("notebar-w9"), "Mark blocked").click(); await wait(50);
result.closed = byId("blockedby-w9") === null;
button(byId("notebar-w9"), "Blocked by...").click(); await wait(100);
await choose("W10 Mine to wait on");
button(byId("notebar-w9"), "Mark blocked").click(); await wait(50);
finish(result);
""")
        self.assertEqual(result["groups"], [["Your cards", ["W10 Mine to wait on"]], ["Alice's cards", ["W12 Ship it"]], ["Cara's cards", ["W1 Cara's work"]]])
        self.assertTrue(result["disabled"])
        self.assertTrue(result["closed"])
        self.assertEqual([c for c in result["calls"] if c[0] == "blockedby"],
                         [["blockedby", {"card": "w9", "member": "alice", "on": "a12"}], ["blockedby", {"card": "w9", "on": "w10"}]])
        # Each opening reads every teammate's list, never the person's own.
        self.assertEqual(sorted(c[1] for c in result["calls"] if c[0] == "cards"), ["alice", "alice", "cara", "cara"])
        self.assertNotIn(["cards", "bob"], result["calls"])


    def test_a_woken_blocked_by_card_offers_unblock_and_keep_waiting(self):
        streams = [{"id": "w9", "no": 9, "title": "Waits", "state": "you", "blocked": "Waiting on W10", "blockedBy": {"card": "w10", "label": "W10", "title": "Mine"}},
                   {"id": "w7", "no": 7, "title": "Also waits", "state": "you", "blocked": "Waiting on Alice's W12", "blockedBy": {"member": "alice", "card": "a12", "label": "W12", "title": "Ship it"}}]
        wake = {"kind": "team", "askedBy": "team", "options": ["Unblock", "Keep waiting"], "status": "open", "order": 1, "at": "2026-12-20T10:00:00Z"}
        # w9's item has the contract's shape (no fyi); w7's still has the fyi an older link wrote.
        items = [dict(wake, id="unblock-w9", stream="w9", title="W10 is done", blocks=[{"t": "p", "v": "W10 is done."}]),
                 dict(wake, id="unblock-w7", stream="w7", title="Alice's W12 is done", fyi=True)]
        result = self.probe({"team": self.team(), "docs": {"streams": streams, "items": items}}, """
const item = (id) => byId("src-" + id + "-iunblock-" + id);
byId("head-w9").click(); byId("head-w7").click(); await wait(50);
const result = { w9: buttons(item("w9").querySelector(".teamform")), w7: buttons(item("w7").querySelector(".teamform")) };
button(item("w9"), "Unblock").click(); await wait(50);
button(item("w7"), "Keep waiting").click(); await wait(50);
finish(result);
""")
        self.assertEqual(result["w9"], ["Unblock", "Keep waiting"])
        self.assertEqual(result["w7"], ["Unblock", "Keep waiting"])
        sent = [c for c in result["calls"] if c[0] in ("unblock", "done", "untrack", "track", "blockedby", "take", "reply", "send")]
        self.assertEqual(sent, [["unblock", {"card": "w9"}], ["done", {"card": "w7"}]])

    def test_a_removed_or_refused_board_shows_its_error_in_place_of_the_copy(self):
        result = self.probe({"team": self.team()}, """
const again = async () => { byId("teamBack").click(); await wait(50); byId("info-t:team").click(); await wait(100); };
const look = () => ({ errors: [...byId("teamBody").querySelectorAll(".err")].map(e => e.textContent),
                      waits: [...byId("teamBody").querySelectorAll(".wait")].map(w => w.textContent).filter(t => t.startsWith("The hub") || t.startsWith("Reading")),
                      today: byId("teamToday") ? byId("teamToday").textContent : null });
byId("info-t:team").click(); await wait(100);
byId("teamTab-insights").click(); await wait(100);
const result = { first: look() };
Object.assign(fixture.team, { hubOk: false, rosterError: "The hub refused (403): forbidden" }); await again();
result.refused = look();
Object.assign(fixture.team, { link: Object.assign({}, fixture.team.link, { state: "removed from the team" }), members: null, overview: null, fetchedAt: null,
                              hubOk: false, rosterError: "This board was removed from the team." }); await again();
result.removed = look();
finish(result);
""")
        self.assertIn("Ship it", result["first"]["today"])
        self.assertEqual(result["refused"]["errors"], ["The hub refused (403): forbidden"])
        self.assertEqual(result["refused"]["waits"], [])
        self.assertEqual(result["removed"]["errors"], ["This board was removed from the team."])
        self.assertEqual(result["removed"]["waits"], [])
        # The last overview went with the removal.
        self.assertIsNone(result["removed"]["today"])

    def test_my_own_card_on_the_team_view_offers_no_track(self):
        team = self.team()
        team["overview"]["moved"] = [{"member": "bob", "memberName": "Bob", "id": "b5", "label": "W5", "title": "My own", "state": "running", "news": "Moved"}]
        mine = {"id": "b5", "label": "W5", "title": "My own", "state": "running"}
        result = self.probe({"team": team, "cards": {"bob": [mine]}, "card": {"bob/b5": {"card": mine}}}, """
byId("info-t:team").click(); await wait(100);
byId("teamTab-insights").click(); await wait(100);
document.querySelector("#teamToday .teamrow.clickable").click(); await wait(100);
finish({ offered: buttons(byId("teamCard")) });
""")
        self.assertNotIn("Track", result["offered"])
        self.assertIn("Close", result["offered"])

    def test_blocked_by_and_remind_me_are_offered_only_where_they_apply(self):
        track = {"member": "alice", "card": "a12", "filter": {"kind": "any"}, "label": "W12", "title": "Ship it"}
        streams = [
            {"id": "w1", "no": 1, "title": "Idle", "state": "idle"},
            {"id": "w2", "no": 2, "title": "Parked", "state": "parked", "due": utc_in(86400), "waitingOn": "a run", "atDue": "ask"},
            {"id": "w3", "no": 3, "title": "Blocked", "state": "blocked", "blocked": "Waiting on Iris"},
            {"id": "w4", "no": 4, "title": "Tracking", "state": "blocked", "blocked": "Tracking Alice's W12 (any change)", "team": {"track": track}},
            {"id": "w5", "no": 5, "title": "Asks", "state": "you"},
            {"id": "w6", "no": 6, "title": "Running", "state": "running"},
        ]
        items = [{"id": "q1", "stream": "w5", "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "order": 1}]
        result = self.probe({"team": self.team(), "docs": {"streams": streams, "items": items}}, """
const ids = ["w1", "w2", "w3", "w4", "w5", "w6"];
for (const id of ids) byId("head-" + id).click();
await wait(50);
finish({ offered: Object.fromEntries(ids.map(id => [id, buttons(byId("notebar-" + id)).filter(b => b === "Blocked by..." || b === "Remind me")])) });
""")
        self.assertEqual(result["offered"], {"w1": ["Remind me", "Blocked by..."], "w2": [], "w3": ["Remind me"], "w4": [], "w5": [], "w6": ["Blocked by..."]})

    def test_an_archived_match_is_drawn_in_its_states_group(self):
        """0.39.0: an archived match is no longer drawn under its parent: it goes in its state's group, after the open
        ones, and names its parent on its line above the title."""
        streams = [
            {"id": "w1", "no": 1, "title": "Release prep", "state": "running"},
            {"id": "w1-2", "no": 1, "sub": 2, "parent": "w1", "title": "Old canary run", "state": "done", "archived": True},
            {"id": "w2", "no": 2, "title": "Canary veto", "state": "idle"},
        ]
        result = self.probe({"docs": {"streams": streams}}, """
type(byId("boardSearch"), "canary"); await wait(50);
byId("searchArchived").click(); await wait(50);
finish({ shown: shown(), groups: [...document.querySelectorAll("#streams > .stategroup")].map(g => g.id), under: byId("head-w1-2").querySelector(".underline").textContent });
""")
        self.assertEqual(result["shown"], ["w2", "w1-2"])
        self.assertEqual(result["groups"], ["group-idle", "group-done"])
        self.assertEqual(result["under"], "Parent: W1 Release prep")

    def test_the_team_forms_give_the_focus_back(self):
        streams = [{"id": "w9", "no": 9, "title": "Waits", "state": "idle"}, {"id": "w10", "no": 10, "title": "Other", "state": "idle"}]
        result = self.probe(dict({"team": self.team(), "docs": {"streams": streams}}, **self.teammate_cards()), self.open_teammate_card() + """
const focused = () => { const a = document.activeElement; return a === document.body ? "body" : (a.id || "") + " " + a.textContent; };
const press = async (b) => { b.focus(); b.click(); await wait(100); };
const result = {};
await press(byId("teamTrack")); result.trackOpened = focused();
await press(button(byId("trackForm"), "State changes")); result.filter = focused();
await press(button(byId("trackForm"), "Cancel")); result.trackCancelled = focused();
await press(byId("teamTrack")); await press(button(byId("trackForm"), "Track")); result.tracked = focused();
byId("teamBack").click(); await wait(50);
byId("head-w9").click(); await wait(50);
await press(button(byId("notebar-w9"), "Blocked by...")); result.blockedByOpened = focused();
await press(button(byId("notebar-w9"), "Cancel")); result.blockedByCancelled = focused();
finish(result);
""")
        self.assertEqual(result["trackOpened"], "trackKind-any Any change")
        self.assertEqual(result["filter"], "trackKind-state State changes")
        self.assertEqual(result["trackCancelled"], "teamTrack Track")
        self.assertEqual(result["tracked"], "teamTrack Track")
        self.assertEqual(result["blockedByOpened"].split(" ")[0], "blockedby-w9")
        # Blocked by... is in the Actions menu, closed again: the menu's button takes the focus.
        self.assertEqual(result["blockedByCancelled"], "actions-w9 Actions")

if __name__ == "__main__":
    unittest.main()
