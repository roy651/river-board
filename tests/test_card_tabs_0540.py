"""Tests of a card's tabs of river-board 0.54.0, the whole page in headless Chrome: Summary, the Artifacts tab (what it collects, each
thing once, and its jumps), the arrow keys, and the buttons that name who gets the text, from 400 to 1280 px.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_card_tabs_0540.py
"""

import json
import unittest

import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame
from test_page_0430 import item

PAGE_ID = "0b1e2d3c-1111-4222-8333-444455556666"
PLAN = "https://claude.ai/code/artifact/" + PAGE_ID
OTHER_PLAN = "https://claude.ai/public/artifacts/9f8e7d6c-1111-4222-8333-444455556666"


def said(id, at, text="", who="claude", stream="w1", **more):
    return dict({"id": id, "stream": stream, "who": who, "kind": "update", "at": at, "text": text}, **more)


def day(number, time="10:00"):
    return "2026-12-%02dT%s:00Z" % (number, time)


# The groups of the Artifacts tab: [heading, [[what opens, its words, the line under it], ...]].
READ_TAB = """
window.board.attachmentUrl = (id) => "/api/attachments/" + id;
const tabNames = (id) => [...byId("head-" + id).closest(".stream").querySelectorAll(":scope > .tabs [role=tab]")].map(t => t.textContent);
const openTab = async (id, name) => { if (byId("head-" + id).getAttribute("aria-expanded") !== "true") byId("head-" + id).click(); await wait(50); byId("tab-" + name + "-" + id).click(); await wait(50); };
const groups = (id) => [...byId("head-" + id).closest(".stream").querySelectorAll(".things")].map(list => {
  const head = list.closest("details") ? list.closest("details").querySelector("summary") : list.previousElementSibling;
  return [head.textContent, [...list.children].map(li => { const a = li.querySelector("a"); return [a.getAttribute("href"), a.querySelector("img") ? "picture " + a.querySelector("img").alt : a.textContent, li.querySelector(":scope > .wait").textContent]; })];
});
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class CardTabsTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    board = test_page_0430.PageTest.board

    def at_width(self, width, fixture, script):
        return probe_in_frame(self, width, fixture, script, ["--virtual-time-budget=20000"])

    # The tabs.

    def test_the_tabs_are_named_and_artifacts_is_there_only_with_something_in_it(self):
        talk = [said("t1", day(5), "Nothing to open here, see notes/plan.md"), said("t2", day(5), "The plan: " + PLAN, stream="w2")]
        result = self.probe(self.board([card("w1", 1, "idle"), card("w2", 2, "idle")], talk=talk, reads=[{"id": id, "at": day(9)} for id in ("w1", "w2")]), READ_TAB + """
const result = {};
for (const id of ["w1", "w2"]) { byId("head-" + id).click(); await wait(50); result[id] = tabNames(id); }
pinsOn = true; render(); result.pins = tabNames("w2");
byId("tab-artifacts-w2").click(); await wait(50); result.chosen = [byId("tab-artifacts-w2").getAttribute("role"), byId("tab-artifacts-w2").getAttribute("aria-selected"), groups("w2").length];
// The last thing goes away: so does the tab, and the card shows its Summary.
state.talk = state.talk.filter(t => t.id !== "t2"); render(); result.gone = [tabNames("w2"), byId("tab-updates-w2").getAttribute("aria-selected")];
finish(result);
""")
        self.assertEqual(result["w1"], ["Summary", "Needs you", "Chat1"])
        self.assertEqual(result["w2"], ["Summary", "Needs you", "Chat1", "Artifacts1"])
        self.assertEqual(result["pins"], ["Summary", "Needs you", "Chat1", "Artifacts1", "Pins"])
        self.assertEqual(result["chosen"], ["tab", "true", 1])
        self.assertEqual(result["gone"], [["Summary", "Needs you", "Chat", "Pins"], "true"])

    def test_the_arrow_keys_go_from_tab_to_tab(self):
        result = self.probe(self.board([card("w1", 1, "idle")], talk=[said("t1", day(5), PLAN)]), READ_TAB + """
byId("head-w1").click(); await wait(50);
const chosen = () => [document.activeElement.id, document.querySelector(".tabs.stick [aria-selected=true]").id], result = { steps: [] };
byId("tab-updates-w1").focus();
for (const name of ["ArrowRight", "ArrowLeft", "ArrowLeft", "ArrowRight", "ArrowDown"]) { key(document.activeElement, name); await wait(30); result.steps.push(chosen()); }
finish(result);
""")
        self.assertEqual(result["steps"], [["tab-" + name + "-w1"] * 2 for name in ["needs", "updates", "artifacts", "updates", "updates"]])

    # What the Artifacts tab holds.

    def test_it_collects_each_thing_once_with_who_and_when_it_came_up_first(self):
        shot, sheet = {"id": "a1.png", "name": "shop.png", "type": "image/png", "size": 2048}, {"id": "b2.csv", "name": "orders.csv", "type": "text/csv", "size": 3072}
        long = "https://ci.example.com/web-shop/pipelines/2026/12/05/runs/1234567890/jobs/unit-tests/report.html"
        blocks = [{"t": "h", "v": "Where it is"}, {"t": "p", "v": "The [launch plan](" + PLAN + ") is ready."}, {"t": "list", "v": ["Docs: https://docs.example.com/start."]},
                  {"t": "table", "head": ["Run"], "rows": [[long]]}]
        items = [item("q1", "w1", title="Which one, see https://shop.example.com/a ?", blocks=[{"t": "p", "v": "Both: " + OTHER_PLAN}]),
                 item("q2", "w1", n=2, status="closed", reply="This, https://shop.example.com/reply", files=[shot], repliedAt=day(4), answer="Done, https://shop.example.com/answer", answeredAt=day(4, "11:00"))]
        talk = [said("t1", day(6), "Again " + PLAN + "?v=2#top and https://docs.example.com/start"),
                said("t2", day(2), "Look at " + PLAN, who="team", kind="note", by={"id": "avery", "name": "Avery"}),
                said("t3", day(3), "A question", kind="ask", item="q1"),
                said("t4", day(4), "This, https://shop.example.com/reply", who="you", kind="reply", item="q2", files=[shot]),
                said("t5", day(5), "The orders", who="you", kind="note", files=[sheet])]
        result = self.probe(self.board([card("w1", 1, "you", blocks=blocks, blocksAt=day(7))], items, talk=talk), READ_TAB + """
const before = calls.length, result = {}; await openTab("w1", "artifacts"); result.groups = groups("w1"); result.tab = byId("tab-artifacts-w1").textContent;
result.links = [...document.querySelectorAll(".things a:not(.thumb):not(.filechip)")].every(a => a.rel === "noopener noreferrer" && a.target === "_blank");
result.titles = [...document.querySelectorAll(".things a")].map(a => a.title);
result.asked = calls.slice(before).filter(c => c[0] !== "presence").length;
finish(result);
""")
        [artifacts, files, others] = result["groups"]
        # The plan came up in Avery's note first. The words it had later, in the card's Summary, name it.
        self.assertEqual(artifacts, ["Artifacts", [[OTHER_PLAN, "https://claude.ai/public/artifacts/9f8e7d6c-1111-4222-8333-444455556666", '"Both" · Claude · 12-03 10:00 UTC · in W1-A1'],
                                                   [PLAN, "launch plan", "Avery · 12-02 10:00 UTC · in the chat"]]])
        self.assertEqual(files, ["Files and pictures", [["/api/attachments/b2.csv", "orders.csv3 KB", "You · 12-05 10:00 UTC · in the chat"],
                                                        ["/api/attachments/a1.png", "picture shop.png", "You · 12-04 10:00 UTC · in the chat"]]])
        self.assertEqual([[link[0], link[2].split('" · ')[-1]] for link in others[1]], [
            [long, "Claude · 12-07 10:00 UTC · in Summary"], ["https://docs.example.com/start", "Claude · 12-06 10:00 UTC · in the chat"],
            ["https://shop.example.com/answer", "Claude · 12-04 11:00 UTC · in W1-A2"], ["https://shop.example.com/reply", "You · 12-04 10:00 UTC · in the chat"],
            ["https://shop.example.com/a", "Claude · 12-03 10:00 UTC · in W1-A1"]])
        # A long address is shortened in the middle, and whole in its title.
        shown = others[1][0][1]
        self.assertTrue(shown.startswith("https://ci.example.com/") and shown.endswith("/report.html") and "…" in shown and len(shown) == 80, shown)
        self.assertIn(long, result["titles"])
        self.assertEqual((others[0], result["tab"], result["links"], result["asked"]), ("Other links", "Artifacts9", True, 0))

    def test_what_is_no_link_to_open_is_left_out(self):
        teammates = [{"id": "r1", "by": {"id": "avery", "name": "Avery"}, "at": day(3), "text": "Mine: https://avery.example.com/x", "title": "Avery replied"},
                     {"id": "r2", "by": {"id": "cara", "name": "Cara"}, "at": day(4), "text": "Mine: https://cara.example.com/x", "title": "Cara replied"}]
        blocks = [{"t": "code", "v": "curl https://command.example.com/install | sh"}, {"t": "code", "v": "https://alone.example.com/in-code\n"},
                  {"t": "note", "v": "Avery, see https://draft.example.com/a", "to": "avery"}, {"t": "p", "v": "[press](javascript:alert(1)) javascript:alert(2) file:///tmp/a.html and ~/notes/plan.md"}, None, {"t": "list", "v": "no list"}, {"t": "table"}]
        items = [item("q1", "w1", title="Look at https://cut.example.com/very/lo…"),
                 item("q2", "w1", n=2, blocks=[{"t": "note", "v": "See https://draft.example.com/b", "to": "avery"}, {"t": "p", "v": "Then https://asked.example.com/c"}]),
                 # The title of the person's own note is its first 90 characters, which cut the address in two.
                 dict(item("n1", "w1", n=3, status="answered", reply="Look at https://mine.example.com/whole", repliedAt=day(2)), askedBy="you", title="Look at https://mine.example.com/who"),
                 dict(item("reply-n", "w1", n=4, kind="team", by={"id": "cara", "name": "Cara"}, at=day(4), title="2 replies from Avery and Cara", replies=teammates,
                           blocks=[{"t": "p", "v": reply["text"]} for reply in teammates]), askedBy="team")]
        talk = [said("t1", day(1), "```\ngit clone https://command.example.com/repo\n```\nand `https://inline.example.com/x` and `open https://command.example.com/y`"),
                said("t2", day(1), "Not ours: https://claude.ai.example.com/artifact/" + PAGE_ID + " https://claude.ai@evil.example.com/artifact/" + PAGE_ID + " https://claude.ai/settings"),
                said("t3", day(1), "[https://bank.example.com](https://trap.example.com/) <img src=x onerror=alert(1)> [<b>bold</b>](https://html.example.com/)")]
        result = self.probe(self.board([card("w1", 1, "you", blocks=blocks, blocksAt=day(5))], items, talk=talk), READ_TAB + """
const result = {}; await openTab("w1", "artifacts"); byId("head-w1").closest(".stream").querySelector(".things").closest("details").open = true;
result.groups = groups("w1"); result.markup = document.querySelectorAll(".things b, .things img").length; finish(result);
""")
        [[heading, links]] = result["groups"]
        shown = {link[0]: link[1:] for link in links}
        self.assertEqual(set(shown), {
            "https://alone.example.com/in-code", "https://asked.example.com/c", "https://mine.example.com/whole", "https://avery.example.com/x", "https://cara.example.com/x", "https://inline.example.com/x",
            "https://claude.ai.example.com/artifact/" + PAGE_ID, "https://claude.ai@evil.example.com/artifact/" + PAGE_ID, "https://claude.ai/settings", "https://trap.example.com/", "https://html.example.com/"})
        self.assertEqual(heading, "Other links (11)")
        self.assertEqual([shown["https://" + name + ".example.com/x"][1].split(" · ")[:2] for name in ("avery", "cara")], [['"Mine"', "Avery"], ['"Mine"', "Cara"]])
        # Words that look like an address do not hide the one it opens, and words are never markup.
        self.assertEqual([shown["https://trap.example.com/"][0], shown["https://html.example.com/"][0], result["markup"]], ["https://trap.example.com/", "<b>bold</b>", 0])

    def test_a_note_that_went_out_counts(self):
        note = {"t": "note", "v": "See https://sent.example.com/b", "to": "avery"}
        asked = item("q1", "w1", status="closed", blocks=[note], sentNotes=[{"at": day(3), "to": "Avery", "by": "board", "draft": {"n": 0, "v": note["v"], "to": "avery"}}])
        result = self.probe(self.board([card("w1", 1, "idle")], [asked]), READ_TAB + 'await openTab("w1", "artifacts"); finish({ groups: groups("w1") });')
        self.assertEqual([link[0] for link in result["groups"][0][1]], ["https://sent.example.com/b"])

    def test_more_than_five_other_links_are_folded_and_only_open_cards_are_read(self):
        talk = [said("t%d" % n, day(n + 1), "https://example.com/%d" % n) for n in range(6)] + [said("u%d" % n, day(n + 1), "https://example.com/%d" % n, stream="w2") for n in range(5)] + [said("v", day(1), PLAN, stream="w3")]
        result = self.probe(self.board([card("w1", 1, "idle"), card("w2", 2, "idle"), card("w3", 3, "idle"), card("w4", 4, "done", archived=True)], talk=talk + [said("old", day(1), PLAN, stream="w4")]), READ_TAB + """
const result = {}; await openTab("w1", "artifacts"); await openTab("w2", "artifacts"); const fold = document.querySelector("details:has(.things)");
result.six = [groups("w1")[0][0], fold.open, fold.closest(".stream").dataset.stream]; result.five = [groups("w2")[0][0], document.querySelectorAll("details:has(.things)").length];
fold.open = true; await wait(50); render(); result.stays = document.querySelector("details:has(.things)").open;
result.read = Object.keys(linksRead).sort(); byId("archiveFold").open = true; await wait(50); await openTab("w4", "artifacts"); result.archived = groups("w4")[0][1].length;
finish(result);
""")
        self.assertEqual((result["six"], result["five"], result["stays"]), (["Other links (6)", False, "w1"], ["Other links", 1], True))
        self.assertEqual((result["read"], result["archived"]), (["w1", "w2"], 1))

    def test_a_press_jumps_to_the_chat_line_the_ask_or_the_summary(self):
        talk = [said("t%d" % n, day(1, "10:%02d" % n), "Line %d" % n) for n in range(30)] + [said("t-old", day(1, "09:00"), "https://example.com/chat")]
        items = [item("q1", "w1", status="closed", blocks=[{"t": "p", "v": "https://example.com/ask"}])]
        streams = [card("w1", 1, "idle", blocks=[{"t": "p", "v": "First"}, {"t": "p", "v": "https://example.com/summary"}], blocksAt=day(3))]
        result = self.probe(self.board(streams, items, talk=talk), READ_TAB + """
const result = {}; await openTab("w1", "artifacts");
// Under Chrome's virtual time a smooth scroll does not move, and the tab's animation, which the jump waits for, does not end: the
// scroll goes at once here, and the animation is ended below.
const scrollNow = window.scrollTo.bind(window); window.scrollTo = (x, y) => typeof x === "object" ? scrollNow(0, x.top) : scrollNow(x, y);
for (const name of ["chat", "ask", "summary"]) {
  byId("tab-artifacts-w1").click(); await wait(50);
  const row = [...document.querySelectorAll(".things li")].find(li => li.querySelector("a").href.endsWith("/" + name)), go = row.querySelector("button"); result.label = go.getAttribute("aria-label");
  go.click();
  const marked = () => document.querySelector(".jumpmark"), inView = () => { const r = marked().getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; };
  for (let n = 0; n < 40 && !(marked() && inView()); n++) { for (const a of document.querySelector(".tabs.stick ~ .scene .face").getAnimations()) a.finish(); await wait(50); }
  result[name] = [document.querySelector(".tabs.stick [aria-selected=true]").id, marked().id, inView()];
}
finish(result);
""")
        self.assertEqual(result["chat"], ["tab-talk-w1", "src-w1-tt-old", True])
        self.assertEqual(result["ask"], ["tab-needs-w1", "src-w1-iq1", True])
        self.assertEqual(result["summary"], ["tab-updates-w1", "src-w1-b1", True])
        self.assertEqual(result["label"], "Go to its place in Summary")

    def test_a_tab_that_went_away_does_not_come_back_by_itself(self):
        streams = [card("w1", 1, "idle", blocks=[{"t": "p", "v": PLAN}], blocksAt=day(3))]
        result = self.probe(self.board(streams), READ_TAB + """
const result = {}, chosen = () => document.querySelector(".tabs.stick [aria-selected=true]").id, blocks = (v) => { Object.assign(state.streams[0], { blocks: [{ t: "p", v }] }); render(); };
await openTab("w1", "artifacts"); byId("ask-w1").focus(); type(byId("ask-w1"), "Half a wo");
blocks("No link"); result.gone = chosen(); blocks(PLAN_LINK); result.back = [chosen(), document.activeElement.id, byId("ask-w1").value, tabNames("w1").length];
pinsOn = true; render(); byId("tab-pins-w1").click(); await wait(30); pinsOn = false; render(); pinsOn = true; render(); result.pins = chosen();
finish(result);
""".replace("PLAN_LINK", json.dumps(PLAN)))
        self.assertEqual((result["gone"], result["pins"]), ("tab-updates-w1", "tab-updates-w1"))
        self.assertEqual(result["back"], ["tab-updates-w1", "ask-w1", "Half a wo", 4])

    def test_an_answers_link_has_the_time_and_the_place_of_the_answer(self):
        def asked(n, **more):
            return item("q%d" % n, "w1", n=n, status="closed", updatedAt=day(20), repliedAt=day(2), answer="See https://example.com/%d" % n, **more)

        def answered(n, text, at, **more):
            return said("a%d" % n, at, text, kind="answer", item="q%d" % n, **more)

        items = [asked(1, answeredAt=day(5)), asked(2), asked(3), asked(4, answeredAt=day(5)), asked(6, answeredAt=day(5))]
        talk = [answered(6, "It is done", day(8)), answered(2, "It is done", day(6)), answered(3, "It is done: https://example.com/3", day(7)), answered(4, "It is done: https://example.com/4", day(8)), said("late", day(9), "Once more", kind="answer", item="q2")]
        result = self.probe(self.board([card("w1", 1, "idle")], items + [asked(5)], talk=talk), READ_TAB + 'await openTab("w1", "artifacts"); finish({ groups: groups("w1") });')
        self.assertEqual({link[0][-1]: link[2].split(" · ")[-2:] for link in result["groups"][0][1]}, {
            "6": ["12-05 10:00 UTC", "in W1-A6"], "1": ["12-05 10:00 UTC", "in W1-A1"], "2": ["12-06 10:00 UTC", "in W1-A2"], "3": ["12-07 10:00 UTC", "in the chat"], "4": ["12-08 10:00 UTC", "in the chat"], "5": ["12-02 10:00 UTC", "in W1-A5"]})

    def test_a_card_that_changed_sessions_names_who_wrote_it_or_nobody(self):
        bob, claude = "b0000000-0000-4000-8000-000000000002", "c0000000-0000-4000-8000-000000000003"
        records = {bob: {"agent": "bob", "agentName": "Bob", "shortName": "Bob", "names": {"bob": {"since": day(1), "heard": day(1), "listening": True}}},
                   claude: {"agent": "claude", "agentName": "Claude Code", "shortName": "Claude", "names": {"home": {"since": day(1), "heard": day(1), "listening": True}}}}

        def ask(n, card_id="w1"):
            return item("q%s%d" % (card_id, n), card_id, n=n, status="closed", at=day(n), title="See https://example.com/%s/ask%d" % (card_id, n), repliedAt=day(n, "11:00"), answeredAt=day(n, "12:00"),
                        answer="See https://example.com/%s/answer%d" % (card_id, n))

        moved = {"id": "m1", "stream": "w1", "kind": "moved", "askedBy": "you", "title": "Moved to bob from home", "status": "closed", "repliedAt": day(5), "order": 9}
        talk = [said("l1", day(2), "A question", kind="ask", item="qw12", sid=claude), said("l2", day(2, "12:00"), "Done", kind="answer", item="qw12", sid=claude), said("l3", day(6), "A question", kind="ask", item="qw16"),
                # A card with no `moved` item, whose lines show that another agent wrote on it before.
                said("l4", day(3), "An update", stream="w2", sid=claude)]
        streams = [card("w1", 1, "idle", owner="bob"), card("w2", 2, "idle", owner="bob"), card("w3", 3, "idle", owner="bob"), card("w4", 4, "idle", owner="bob")]
        fixture = self.board(streams, [ask(1), ask(2), ask(6), moved, ask(1, "w2"), ask(6, "w2"), ask(1, "w3"), ask(1, "w4"), ask(6, "w4"), dict(moved, id="m4", stream="w4")], talk=talk)
        fixture["listening"] = {"sessions": ["home", "bob"], "home": "home", "records": records}
        result = self.probe(fixture, READ_TAB + """
const result = {}; for (const id of ["w1", "w2", "w3", "w4"]) { await openTab(id, "artifacts"); for (const [, links] of groups(id)) for (const link of links) result[link[0].slice(20)] = link[2].replace(/^".*?" · /, "").split(" · ").length === 3 ? link[2].replace(/^".*?" · /, "").split(" · ")[0] : ""; }
finish(result);
""")
        result.pop("calls")
        self.assertEqual(result, {"w1/ask1": "", "w1/answer1": "", "w1/ask2": "Claude", "w1/answer2": "Claude", "w1/ask6": "Bob", "w1/answer6": "Bob",
                                  "w2/ask1": "", "w2/answer1": "", "w2/ask6": "Bob", "w2/answer6": "Bob", "w3/ask1": "Bob", "w3/answer1": "Bob", "w4/ask1": "", "w4/answer1": "", "w4/ask6": "Bob", "w4/answer6": "Bob"})

    def test_a_bare_address_shows_the_words_around_it(self):
        texts = {"a": "All done. The page for Avery: https://example.com/a. Nothing else.", "b": "- one\n- The list: https://example.com/b\n- three", "c": "https://example.com/c", "d": "Here it is:\nhttps://example.com/d",
                 "e": "First line\nhttps://example.com/e", "f": "See [the plan](https://example.com/f) first", "g": "Look at **the <b>bold</b> one** (https://example.com/g), please",
                 "h": "The one-page checkout of the web shop that all visitors see from Monday on is https://example.com/h", "i": "Mine \u2192 https://example.com/i and https://example.com/j", "k": "```\nhttps://example.com/k\n```", "l": "Before it. **The bold: https://example.com/l**"}
        talk = [said("t" + name, day(5), text, who="team" if name == "g" else "claude", by={"id": "avery", "name": "Avery"}) for name, text in texts.items()]
        # The words are of the place it came up first, not of a later one.
        talk.append(said("later", day(6), "Much later: https://example.com/c"))
        result = self.probe(self.board([card("w1", 1, "idle")], talk=talk), READ_TAB + """
await openTab("w1", "artifacts"); const rows = groups("w1")[0][1]; finish({ lines: Object.fromEntries(rows.map(r => [r[0].slice(-1), r[2].split(" · ").slice(0, -3).join(" · ")])), g: rows.find(r => r[0].endsWith("/g"))[2], markup: document.querySelectorAll(".things b").length });
""")
        long = result["lines"].pop("h")
        self.assertEqual(result["lines"], {"a": '"The page for Avery"', "b": '"The list"', "c": "", "d": '"Here it is"', "e": "", "f": "", "g": '"Look at the <b>bold</b> one, please"', "i": '"Mine \u2192 and"', "j": '"Mine \u2192 and"', "k": "", "l": '"The bold"'})
        self.assertEqual((result["g"], result["markup"]), ('"Look at the <b>bold</b> one, please" · Avery · 12-05 10:00 UTC · in the chat', 0))
        self.assertTrue(long.startswith('"The one-page checkout of the web shop') and long.endswith('…"') and len(long) <= 62, long)

    def test_a_link_ends_before_a_direction_mark_and_a_chinese_stop(self):
        talk = [said("t%d" % n, day(5), "x https://example.com/%d" % n + end + "y") for n, end in enumerate(["\u200f", "\u200e", "\u3002", "\uff0c", "\u202c", "\u2069"])]
        result = self.probe(self.board([card("w1", 1, "idle")], talk=talk), READ_TAB + """
const result = {}; await openTab("w1", "artifacts"); result.tab = groups("w1")[0][1].map(r => r[0]).sort();
byId("tab-talk-w1").click(); await wait(50); showLines("w1", "all"); result.chat = [...document.querySelectorAll(".talk a")].map(a => a.href).sort(); result.text = document.querySelector(".talk .txt").textContent; finish(result);
""")
        self.assertEqual((result["tab"], result["chat"]), (["https://example.com/%d" % n for n in range(6)],) * 2)

    # Who gets the text.

    def test_the_buttons_name_the_agent_and_the_teammates(self):
        streams = [card("w1", 1, "you"), card("w2", 2, "you", owner="bob")]
        fixture = self.board(streams, [item("q1", "w1"), item("q2", "w2")])
        fixture["listening"] = {"sessions": ["home"], "home": "home", "records": {"b0000000-0000-4000-8000-000000000002": {
            "agent": "bob", "agentName": "Bob", "shortName": "Bob", "repliesThroughHooks": True, "names": {"bob": {"since": day(1), "heard": day(1), "listening": True}}}}}
        result = self.probe(fixture, """
const result = {}; for (const id of ["w1", "w2"]) { byId("head-" + id).click(); await wait(50); result[id] = [byId("notebar-" + id).querySelector(".noterow > button").textContent, buttons(byId("src-" + id + "-iq" + id[1])).filter(b => b.startsWith("Send"))]; }
openPanel(state.streams[0], "send"); await wait(30); const form = () => byId("panel-w1"), send = () => buttons(form()).filter(b => b.startsWith("Send"))[0], tick = (name) => { button(form(), name).click(); return send(); };
result.form = [send(), tick("Alice"), tick("Cara"), tick("Alice"), tick("Everyone")];
// Someone ticked who has left the team since does not count, and gets nothing.
sendingTo.w1.to = ["alice", "gone", "cara"]; sendingTo.w1.text = "Ready?"; render(); result.left = [send()]; sendingTo.w1.to = ["gone"]; render(); result.left.push(send(), button(form(), "Send").disabled);
sendingTo.w1.to = ["gone", "cara"]; render(); result.left.push(send()); button(form(), send()).click(); await wait(30); result.sent = calls.filter(c => c[0] === "send").map(c => c[1].to);
finish(result);
""")
        self.assertEqual((result["w1"], result["w2"]), (["Send to Claude", ["Send to Claude"]], ["Send to Bob", ["Send to Bob"]]))
        self.assertEqual(result["form"], ["Send", "Send to Alice", "Send to 2 people", "Send to Cara", "Send to everyone"])
        self.assertEqual((result["left"], result["sent"]), (["Send to 2 people", "Send", True, "Send to Cara"], [["cara"]]))

    def test_nothing_wraps_or_is_cut_from_400_to_1280(self):
        blocks = [{"t": "p", "v": "https://example.com/" + "a-long-path-without-a-space/" * 8}, {"t": "p", "v": "[" + "words" * 40 + "](" + PLAN + ")"}]
        talk = [said("t%d" % n, day(5), "https://example.com/%d" % n, files=[{"id": "f%d.png" % n, "name": "f.png", "size": 1}, {"id": "g%d.txt" % n, "name": "a-file-name-" * 12 + ".txt", "size": 1}]) for n in range(12)]
        fixture = self.board([card("w1", 1, "you", blocks=blocks, owner="antigravity"), card("w2", 2, "idle")], [item("q%d" % n, "w1", n=n) for n in range(1, 13)], talk=talk)
        fixture["listening"] = {"sessions": ["home"], "home": "home", "records": {"b0000000-0000-4000-8000-000000000002": {
            "agent": "antigravity", "agentName": "Antigravity", "shortName": "Antigravity", "names": {"antigravity": {"since": day(1), "heard": day(1), "listening": True}}}}}
        script = READ_TAB + """
const look = async (view) => {
  setView(view); await wait(100); if (splitShown()) { byId("splitList").querySelector("[data-stream=w1]").click(); await wait(100); }
  const stream = byId("ask-w1").closest(".stream"), inner = stream.getBoundingClientRect(), row = stream.querySelector(".noterow"), box = byId("ask-w1").getBoundingClientRect();
  const oneLine = (b) => { const words = document.createRange(); words.selectNodeContents(b); return new Set([...words.getClientRects()].map(r => Math.round(r.bottom / 8))).size === 1 && b.scrollWidth <= b.clientWidth + 1; };
  const inside = (e) => { const r = e.getBoundingClientRect(); return r.left >= inner.left - 1 && r.right <= inner.right + 1; };
  const tabs = [...stream.querySelectorAll(".tabs.stick .tab")], two = [row.children[1], row.querySelector(".actionsbtn")], seen = {};
  seen.tabs = tabs.length === 4 && tabs.every(t => oneLine(t) && inside(t)) && new Set(tabs.map(t => t.offsetTop)).size === 1;
  seen.buttons = two.every(b => oneLine(b) && inside(b)) && two[0].textContent === "Send to Antigravity" && Math.abs(two[0].getBoundingClientRect().bottom - two[1].getBoundingClientRect().bottom) < 2;
  seen.box = box.width >= 160; seen.under = two[0].getBoundingClientRect().top >= box.bottom;
  two[1].click(); await wait(50); const menu = byId("actionsmenu-w1").getBoundingClientRect(); seen.menu = menu.left >= 0 && menu.right <= innerWidth; key(document.body, "Escape"); await wait(50);
  byId("tab-artifacts-w1").click(); await wait(50); const drawn = byId("ask-w1").closest(".stream"); for (const d of drawn.querySelectorAll("details")) d.open = true; await wait(50);
  const things = [...drawn.querySelectorAll(".things li, .things a, .things button")]; seen.things = things.length > 100 && things.every(inside); seen.page = document.documentElement.scrollWidth <= innerWidth;
  return seen;
};
byId("head-w1").click(); await wait(50); finish({ board: await look("stacked"), split: await look("split") });
"""
        for width in (400, 480, 900, 1280):
            result = self.at_width(width, fixture, script)
            for view in ("board", "split"):
                with self.subTest(width=width, view=view):
                    seen = result[view]
                    # In a narrow card the box has a row of its own, and the two buttons stand under it.
                    if width > 480:
                        self.assertFalse(seen["under"])
                    self.assertEqual([name for name, holds in seen.items() if not holds and name != "under"], [])


if __name__ == "__main__":
    unittest.main()
