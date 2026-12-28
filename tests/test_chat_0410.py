"""Tests of the page's one order and of a card's part of a message (river-board 0.41.0): every list of dated entries on a
card newest first, the reply box above the chat and still while a line comes in, the split of a message that covers
several cards, the search's row under its box, and the written overview's box.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_chat_0410.py
"""

import json
import subprocess
import sys
import unittest

import test_board
import test_layout_0380
import test_mirror
import test_team3_page
import test_team_w2_page
from test_board import CHROME, CLI, NODE, BoardTest, page_function, utc_in, wait_until
from test_layout_0380 import card

import board_overview  # noqa: E402  (test_board put the skill's folder on the path)

PAGE = test_board.PAGE
SPLIT = ["leadingLabels", "sectionMark", "lineSections", "messageBlocks", "namesCard", "cardPart"]


@unittest.skipUnless(NODE, "needs node to run the page's code")
class SplitTest(unittest.TestCase):
    """cardPart, a plain function, under node."""

    run_page_code = test_board.PageCodeTest.run_page_code

    def part(self, text, label, several=True, known=("W20", "W20.1", "W20.10", "W72")):
        page = PAGE.read_text()
        script = "\n".join(page_function(name, page) for name in SPLIT) + "\nconsole.log(JSON.stringify(cardPart(%s, %s, %s, new Set(%s))));" % (
            json.dumps(text), json.dumps(label), json.dumps(several), json.dumps(list(known)))
        found = self.run_page_code(script)
        return found["how"], found["shown"], found["rest"]

    def test_a_heading_a_bold_line_and_an_echo_open_a_cards_section_with_exact_labels(self):
        text = "Two replies.\n\n## W20.10 The board\nBuilt.\n\n### Tests\nAll pass.\n\n**W20.1, meters:** parked.\n\n**Stream:** W72 Phone\n**Reply:** \"ok\"\n\nSent.\n\n## Other\nThe VPN is down."
        self.assertEqual(self.part(text, "W20.10"), ("section", "## W20.10 The board\nBuilt.\n\n### Tests\nAll pass.",
                                                     "Two replies.\n\n**W20.1, meters:** parked.\n\n**Stream:** W72 Phone\n**Reply:** \"ok\"\n\nSent.\n\n## Other\nThe VPN is down."))
        self.assertEqual(self.part(text, "W20.1")[:2], ("section", "**W20.1, meters:** parked."))
        self.assertEqual(self.part(text, "W72")[:2], ("section", "**Stream:** W72 Phone\n**Reply:** \"ok\"\n\nSent."))
        self.assertEqual(self.part(text, "W20")[0], "lines")  # W20.1 and W20.10 are other cards
        self.assertEqual(self.part("## W99 Not a card here\nText on W20.", "W20")[:2], ("picked", "Text on W20."))

    def test_one_line_can_open_a_section_for_several_cards_and_a_heading_ends_one(self):
        text = "# W20.1, W20.10 and W72: moved\nAll three.\n\n# Next\nRest."
        for label in ("W20.1", "W20.10", "W72"):
            self.assertEqual(self.part(text, label), ("section", "# W20.1, W20.10 and W72: moved\nAll three.", "# Next\nRest."))

    def test_a_list_item_is_its_own_cards_and_leaves_another_cards_section(self):
        text = "**W20.10** is built.\n- done\n- **W72:** your check\n  in two steps\n- more"
        self.assertEqual(self.part(text, "W20.10"), ("section", "**W20.10** is built.\n- done\n- more", "- **W72:** your check\n  in two steps"))
        # An item alone is no section: a turn on this card only shows whole, one on several picks what names the card.
        self.assertEqual(self.part("Long answer.\n\n- **W72:** your check", "W72", several=False)[0], "whole")
        self.assertEqual(self.part("Long answer.\n\nW72 waits.\n\n- a\n- **W72:** your check", "W72"), ("picked", "W72 waits.\n\n- **W72:** your check", "Long answer.\n\n- a"))

    def test_with_no_line_that_opens_a_section(self):
        text = "The suite ran.\n\n| W20.10 | ok |\n|---|---|\n| x | y |\n\n```\n**W72:** in a fence\n\nstill\n```"
        self.assertEqual(self.part(text, "W20.10"), ("picked", "| W20.10 | ok |\n|---|---|\n| x | y |", "The suite ran.\n\n```\n**W72:** in a fence\n\nstill\n```"))
        self.assertEqual(self.part(text, "W72")[:2], ("picked", "```\n**W72:** in a fence\n\nstill\n```"))  # a fence opens nothing and stays whole
        self.assertEqual(self.part(text, "W20"), ("lines", "", text))
        self.assertEqual(self.part(text, "W20", several=False), ("whole", text, ""))
        self.assertEqual(self.part(text, ""), ("whole", text, ""))  # a card without a number


class OrderTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    probe_at = test_layout_0380.LayoutChromeTest.probe_at
    probe_in_real_time = test_layout_0380.LayoutChromeTest.probe_in_real_time

    def fixture(self, lines=12):
        streams = [card("a", 20, "running", sub=10), card("b", 72, "idle")]
        talk = [{"id": "t" + str(n), "stream": "a", "who": "you" if n == 3 else "claude", "kind": "update", "text": "Line " + str(n), "at": "2026-12-02T09:%02d:00Z" % n} for n in range(lines)]
        items = [{"id": "s" + str(n), "stream": "a", "status": status, "askedBy": "claude", "kind": "decision", "title": "Ask " + str(n), "order": n, "n": n}
                 for n, status in enumerate(["closed", "answered", "done", "answered", "closed"], 1)]
        items += [{"id": "o" + str(n), "stream": "a", "status": "open", "askedBy": "claude", "title": "Open " + str(n), "order": 10 - n, "n": n} for n in (6, 7)]
        return {"docs": {"streams": streams, "talk": talk, "items": items}}


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class OrderChromeTest(OrderTest):
    def test_new_since_you_last_read_goes_newest_first(self):
        result = self.probe(self.fixture(4), """
tabs.a = "updates"; byId("head-a").click(); await wait(50);
finish({ lines: [...document.querySelectorAll(".newbox li")].map(n => n.textContent.replace(/^.*?UTC /, "")) });
""")
        self.assertEqual(result["lines"], ["Line 2", "Line 1", "Line 0"])  # line 3 is the person's

    def test_the_chat_goes_newest_first_with_its_box_above_and_earlier_lines_at_the_bottom(self):
        result = self.probe(self.fixture(), """
tabs.a = "talk"; byId("head-a").click(); await wait(100);
const lines = () => [...byId("talk-a").querySelectorAll(".said .txt")].map(n => n.textContent), top = (e) => e.getBoundingClientRect().top;
const cardBox = () => byId("head-a").closest(".stream"), links = () => [...cardBox().querySelectorAll(".face > .row .linkbtn")].map(b => b.textContent);
const result = { lines: lines(), links: links(), order: [byId("tab-talk-a"), byId("ask-a"), byId("find-a"), byId("talk-a"), cardBox().querySelector(".face > .row")].map(top) };
byId("ask-a").focus(); result.focus = document.activeElement.id;
button(cardBox(), "Show 7 earlier").click(); await wait(50); result.more = [lines().length, lines()[0], lines()[11], links()];
button(cardBox(), "Show the last five").click(); await wait(50); result.less = lines().length;
tabs.a = "updates"; render(); await wait(30);
result.elsewhere = [...cardBox().children].map(n => n.className.split(" ")[0]).pop();
finish(result);
""")
        self.assertEqual(result["lines"], ["Line 11", "Line 10", "Line 9", "Line 8", "Line 7"])
        self.assertEqual(result["links"], ["Show 7 earlier", "Show all 12"])
        self.assertEqual(result["order"], sorted(result["order"]))  # tabs, the reply box, the search row with Newest, the lines, then the links
        self.assertEqual(result["more"], [12, "Line 11", "Line 0", ["Show the last five"]])
        self.assertEqual((result["less"], result["elsewhere"]), (5, "notebar"))

    def test_the_chats_search_steps_from_the_newest_down(self):
        result = self.probe(self.fixture(), """
tabs.a = "talk"; byId("head-a").click(); await wait(100);
type(byId("find-a"), "line 1"); await wait(50);
const now = () => [document.querySelector(".said.current .txt").textContent, byId("find-a").nextElementSibling.textContent];
const step = async (shift) => { byId("find-a").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", shiftKey: shift, bubbles: true, cancelable: true })); await wait(50); return now(); };
finish({ steps: [await step(false), await step(false), await step(false), await step(true)], shown: byId("talk-a").querySelectorAll(".said").length });
""")
        self.assertEqual(result["steps"], [["Line 11", "1 of 3 matches"], ["Line 10", "2 of 3 matches"], ["Line 1", "3 of 3 matches"], ["Line 10", "2 of 3 matches"]])
        self.assertEqual(result["shown"], 11)

    def test_the_items_history_goes_newest_first_and_the_open_asks_keep_their_order(self):
        result = self.probe(self.fixture(), """
byId("head-a").click(); tabs.a = "needs"; openFolds.add("closed-a"); render(); await wait(50);
finish({ titles: [...document.querySelectorAll(".item-title")].map(n => n.textContent), settled: document.querySelector(".face .fold summary").textContent });
""")
        self.assertEqual(result["titles"], ["Open 7", "Open 6", "Ask 4", "Ask 2", "Ask 5", "Ask 3", "Ask 1"])
        self.assertEqual(result["settled"], "Settled (3)")

    def test_a_line_that_comes_in_while_the_person_types_moves_neither_the_box_nor_the_caret(self):
        """On the real clock, with the card scrolled and its order about to change: the new line is news, so the card gets
        its news line and its pill above the box, and would go first in its group: it does once the person leaves the box."""
        fixture = self.fixture()
        fixture["docs"]["items"] = []
        fixture["docs"]["streams"] = [card("z" + str(n), 30 + n, "running") for n in range(6)] + [dict(s, news="Fresh news above the box", readAt="2026-12-03T00:00:00Z") for s in fixture["docs"]["streams"]]
        result = self.probe_in_real_time(1280, fixture, """
tabs.a = "talk"; expanded.a = true; render(); await wait(400);
const box = () => byId("ask-a"); box().scrollIntoView({ block: "center" }); await wait(50);
box().focus(); box().value = "half a thought"; box().dispatchEvent(new Event("input", { bubbles: true })); box().setSelectionRange(4, 6);
const at = () => { const r = box().getBoundingClientRect(); return [Math.round(r.top), Math.round(r.left), box().value, box().selectionStart, box().selectionEnd, document.activeElement === box()]; };
const before = at(), cards = shown().indexOf("a"), tops = [];
state.talk.push({ id: "fresh", stream: "a", who: "claude", kind: "update", text: "A new line", at: "2026-12-04T09:00:00Z" }); render();
for (let n = 0; n < 12; n++) { await new Promise(requestAnimationFrame); tops.push(Math.round(box().getBoundingClientRect().top)); }
await wait(600);
const after = at(), held = shown().indexOf("a");
box().blur(); render(); await wait(50);
finish({ before, after, tops: [...new Set(tops)], cards: [cards, held, shown().indexOf("a")], first: byId("talk-a").querySelector(".txt").textContent, news: !!document.querySelector(".stream-news") });
""")
        self.assertEqual((result["cards"], result["first"], result["news"]), ([6, 6, 0], "A new line", True))  # the change above the box did happen
        self.assertEqual(result["after"], result["before"])
        self.assertEqual(result["tops"], [result["before"][0]])

    def test_a_line_that_comes_in_leaves_the_text_being_read_where_it_is(self):
        """On the real clock, scrolled down into the chat, in both views; with the newest line in view a new one shows."""
        for view in ("stacked", "split"):
            fixture = self.fixture(40)
            fixture["docs"]["items"] = []
            result = self.probe_in_real_time(1280, fixture, """
setView("%s"); tabs.a = "talk"; expanded.a = true; chatOf("a").first = "all"; if (viewChoice === "split") selectCard("a"); render(); await wait(500);
const pane = cardPane(), at = (id) => byId("src-a-t" + id).getBoundingClientRect().top, scrolled = () => Math.round(pane ? pane.scrollTop : scrollY);
const line = (id, at) => state.talk.push({ id, stream: "a", who: "claude", kind: "update", text: "New one\\n\\nof three\\n\\nparagraphs", at });
document.dispatchEvent(new WheelEvent("wheel")); scrollCards(pane, at("t20") - 420); await wait(100);  // the person scrolls
const before = [at("t20"), scrolled()], tops = [];
line("fresh", "2026-12-04T09:00:00Z"); render();
for (let n = 0; n < 12; n++) { await new Promise(requestAnimationFrame); tops.push(at("t20")); }
await wait(400);
const result = { before, after: at("t20"), tops: [...new Set(tops)], moved: scrolled() - before[1], first: byId("talk-a").querySelector(".txt").textContent };
showNewest("a"); await wait(100); const shownAt = at("fresh"); line("fresh2", "2026-12-04T10:00:00Z"); render(); await wait(200);
Object.assign(result, { shownAt, newest: at("fresh2") });
finish(result);
""" % view)
            self.assertGreater(result["before"][1], 200, view)  # it is scrolled
            self.assertGreater(result["moved"], 40, view)       # and the new line did take room above
            for top in result["tops"] + [result["after"]]:  # a scroll position is whole pixels, so the fraction can change
                self.assertLess(abs(top - result["before"][0]), 1, view)
            self.assertTrue(result["first"].startswith("New one"), view)
            self.assertLess(abs(result["newest"] - result["shownAt"]), 1, view)

    def test_typing_in_the_split_view_leaves_the_list_in_its_order(self):
        fixture = self.fixture()
        fixture["docs"]["items"] = []
        fixture["docs"]["streams"] = [dict(card("z" + str(n), 30 + n, "running"), updatedAt="2026-12-01T0%d:00:00Z" % n) for n in range(5)]
        result = self.probe(fixture, """
setView("split"); selectCard("z2"); await wait(30);
const rows = () => [...document.querySelectorAll(".splitrow")].map(r => r.dataset.stream), before = rows();
byId("ask-z2").focus(); type(byId("ask-z2"), "half"); render(); await wait(30);
finish({ before, after: rows(), value: document.activeElement.value });
""")
        self.assertEqual((result["after"], result["value"]), (result["before"], "half"))

    def message_fixture(self, text, several=True):
        fixture = self.fixture(2)
        fixture["docs"]["talk"] = [{"id": "m1", "stream": "a", "who": "claude", "kind": "update", "text": "Built.", "at": "2026-12-02T09:00:00Z"}]
        if several:
            fixture["docs"]["talk"].append({"id": "m2", "stream": "b", "who": "claude", "kind": "update", "text": "Parked.", "at": "2026-12-02T09:00:01Z"})
        fixture["turns"] = [{"id": "u1", "sid": "s", "lines": ["m1", "m2"] if several else ["m1"], "end": "2026-12-02T09:01:00Z", "text": text}]
        return fixture

    TURN = """
window.board.turns = async () => fixture.turns; chatView = "full";
tabs.a = "talk"; byId("head-a").click(); await wait(200);
const turn = () => document.querySelector(".said.turn"), folds = () => [...turn().querySelectorAll(":scope > details")].map(d => [d.querySelector("summary").textContent, d.open]);
"""

    def test_the_chat_shows_the_cards_part_of_a_message_with_the_rest_folded(self):
        result = self.probe(self.message_fixture("Two cards moved.\n\n**W20.10:** the build passes.\n\n**W72:** parked for the zebra."), self.TURN + """
const result = { how: turn().dataset.part, shown: turn().querySelector(":scope > .txt").textContent, folds: folds() };
[...turn().querySelectorAll("details")].pop().open = true; await wait(30); render(); await wait(30);
result.rest = [...turn().querySelectorAll("details")].pop().querySelector(".txt").textContent; result.keptOpen = folds()[1][1];
finish(result);
""")
        self.assertEqual((result["how"], result["shown"]), ("section", "W20.10: the build passes."))
        self.assertEqual(result["folds"], [["Lines on the card (1)", False], ["Rest of this message", False]])
        self.assertEqual((result["rest"], result["keptOpen"]), ("Two cards moved.W72: parked for the zebra.", True))

    def test_a_message_that_says_nothing_of_the_card_shows_its_lines(self):
        result = self.probe(self.message_fixture("**W72:** parked."), self.TURN + "finish({ how: turn().dataset.part, folds: folds(), line: turn().querySelector('.said .txt').textContent });")
        self.assertEqual((result["how"], result["folds"], result["line"]), ("lines", [["Rest of this message", False]], "Built."))
        whole = self.probe(self.message_fixture("Nothing named here.", several=False), self.TURN + "finish({ how: turn().dataset.part, folds: folds() });")
        self.assertEqual((whole["how"], whole["folds"]), ("whole", [["Lines on the card (1)", False]]))

    def test_the_chats_search_reads_the_shown_part_and_counts_the_rest(self):
        fixture = self.message_fixture("**W20.10:** the build passes.\n\n**W72:** parked for the zebra.")
        fixture["docs"]["talk"] += [{"id": "x" + str(n), "stream": "a", "who": "you", "kind": "note", "text": "note " + str(n), "at": "2026-12-01T09:0%d:00Z" % n} for n in range(6)]
        result = self.probe(fixture, self.TURN + """
const count = async (text) => { type(byId("find-a"), text); await wait(50); return byId("find-a").nextElementSibling.textContent; };
finish({ counts: [await count("build"), await count("zebra"), await count("nothing")] });
""")
        self.assertEqual(result["counts"], ["1 match", "No match, 1 in the rest of a message", "No match"])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class SearchRowTest(OrderTest):
    def test_a_search_keeps_the_title_in_view_at_1280_and_1440_and_nothing_moves_on_its_own(self):
        """On the real clock: the title's width settles at once after each step and stays."""
        fixture = self.fixture()
        fixture["docs"]["meta"] = [{"id": "board", "title": "Island Board for the whole team", "clocks": [{"label": "daily", "utcHour": 20}]}]
        for width in (1280, 1440):
            result = self.probe_in_real_time(width, fixture, """
const title = byId("boardTitle"), box = byId("boardSearch"), rect = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right), Math.round(r.top), Math.round(r.bottom)]; };
const steady = async () => { const seen = new Set(); await wait(60); for (let n = 0; n < 20; n++) { await new Promise(requestAnimationFrame); seen.add(rect(title).join() + "/" + rect(box).join()); } return seen.size; };
const result = { hiddenRow: byId("searchRow").hidden };
openSearch(); result.focused = await steady();
type(box, "line"); result.typed = await steady();
box.blur(); result.blurred = await steady();
const t = rect(title), b = rect(box), r = rect(byId("searchRow"));
Object.assign(result, { titleWide: t[1] - t[0], covered: b[0] < t[1], under: r[2] >= b[3], left: r[0] === b[0], row: byId("searchRow").textContent.trim().replace(/\\s+/g, " "), classes: document.querySelector("header.top").className,
  wide: document.documentElement.scrollWidth <= innerWidth });
finish(result);
""")
            self.assertEqual((result["hiddenRow"], result["focused"], result["typed"], result["blurred"]), (True, 1, 1, 1), width)
            self.assertGreater(result["titleWide"], 170, width)  # a long title gives way down to 8 em
            self.assertEqual((result["covered"], result["under"], result["left"], result["wide"]), (False, True, True, True), width)
            self.assertNotIn("nosearch", result["classes"])
            self.assertTrue(result["row"].startswith("1 card Include archived"), result["row"])


    def test_a_short_title_stays_whole_beside_a_search(self):
        """To the fraction of a pixel, at which a browser already cuts it: hence many titles, of many widths."""
        names = ["Board", "Lab", "Tasks", "Island", "Island Board", "Trace Lab", "My work", "Ops", "River", "Plans", "Notes", "Team A", "Gate", "Work log"]
        result = self.probe(self.fixture(), """
const title = byId("boardTitle"), box = byId("boardSearch"), width = () => title.getBoundingClientRect().width, cut = {};
state.meta = [{ id: "board", title: "" }];
for (const name of %s) {
  state.meta[0].title = name; box.value = ""; searchChanged(); await wait(30); const whole = width();
  box.value = "line"; searchChanged(); await wait(30); fitHeader(); await wait(30);
  if (width() < whole) cut[name] = whole - width();
}
finish({ cut, wide: box.getBoundingClientRect().width > 200 });
""" % json.dumps(names))
        self.assertEqual((result["cut"], result["wide"]), ({}, True))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PhoneOrderTest(unittest.TestCase):
    run_framed = test_mirror.CopyPageTest.run_framed

    def test_the_phone_page_shows_the_ids_and_lists_replies_newest_first(self):
        ask = {"ref": "a1", "rev": "r", "ans": "x", "status": "open", "title": "Which?", "id": "W20.10-D2", "blocks": []}
        replies = [{"id": "r" + str(n), "data": {"item": "a1", "choice": "", "text": "Word " + str(n), "at": "2026-12-09T10:0%d:00Z" % n, "status": "waiting"}} for n in (1, 3, 2)]
        fixture = {"copy": [{"id": "board", "data": {"title": "B", "order": ["c1"], "copiedAt": "2026-12-09T10:00:00Z"}}], "replies": replies,
                   "cards": [{"id": "c1", "data": {"label": "W20.10", "title": "Card", "state": "you", "blocks": [], "asks": [ask, dict(ask, ref="a2", id=None, title="Older copy")]}}]}
        seen = self.run_framed(test_mirror.CopyPageTest.STAND_IN.replace("window.fixture = { copy: [], cards: [], replies: [] }", "window.fixture = " + json.dumps(fixture)), """<script>
setTimeout(() => document.querySelector(".cardhead").click(), 400);  // a card is folded at first
setTimeout(() => { const text = (selector) => [...document.querySelectorAll(selector)].map(n => n.textContent);
  const replies = text(".replies li > span:first-child"); document.getElementById("sendNow").click();
  parent.postMessage(JSON.stringify({ asks: text(".ask h4"), replies, block: document.getElementById("sendBlock").textContent.split("\\n").slice(1).map(l => /"(.*)"$/.exec(l)[1]) }), "*"); }, 600);
</script>""", 390)
        self.assertEqual(seen["asks"], ["W20.10-D2Which?", "Ask 2: Older copy"])
        self.assertEqual(seen["replies"], ["Word 3", "Word 2", "Word 1"])
        self.assertEqual(seen["block"], ["Word 1", "Word 2", "Word 3"])  # Send now keeps the order of writing, in which the session takes them


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class OverviewBoxTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    board = test_team_w2_page.TeamTabsPageTest.board

    def fixture(self, overview):
        fixture = self.board()
        fixture["docs"]["meta"] = [dict(overview, id="overview")]
        fixture["docs"]["streams"] = [dict(s, updatedAt=utc_in(-7200)) for s in fixture["docs"]["streams"]]
        fixture["cards"] = {member: [dict(c, effectiveAt=utc_in(-7200), updatedAt=utc_in(-7200)) for c in cards] for member, cards in fixture.get("cards", {}).items()}
        return fixture

    READ = """
const seen = () => ({ head: byId("overviewHead").textContent, text: byId("overviewText") ? byId("overviewText").textContent : null, source: byId("overviewSource") ? byId("overviewSource").textContent : null,
  hint: [...byId("writtenOverview").querySelectorAll(".hint")].map(n => n.textContent), button: byId("overviewWrite").textContent });
"""

    def test_both_windows_are_kept_and_switched_without_a_request(self):
        fixture = self.fixture({"request": 3, "handled": 3, "saved": {"today": {"text": "The day.", "at": utc_in(-3600), "by": "home", "cards": 3}, "7d": {"text": "The week.", "at": utc_in(-90000), "by": "home", "cards": 9, "leftOut": 2}}})
        fixture["docs"]["streams"][0]["updatedAt"] = utc_in(-60)
        member = next(m for m, cards in fixture["cards"].items() if cards and m != fixture["team"]["link"]["memberId"])
        fixture["cards"][member][0]["effectiveAt"] = utc_in(-60)
        result = self.probe(fixture, self.READ + """
const result = { day: seen() };
byId("overviewWindow-7d").click(); await wait(30); result.week = seen();
byId("overviewWindow-today").click(); await wait(30); result.back = seen().text;
finish(result);
""", hash="#team/insights")
        self.assertEqual((result["day"]["head"], result["day"]["text"], result["day"]["button"]), ("Last 24 hours", "The day.", "Write again"))
        # One card of the person's and one of a teammate's changed since the first; more since yesterday's.
        self.assertRegex(result["day"]["source"], r"^Written .* by home, from 3 cards, 2 cards changed since\.$")
        self.assertEqual((result["week"]["head"], result["week"]["text"], result["back"]), ("Last 7 days", "The week.", "The day."))
        self.assertRegex(result["week"]["source"], r"from 9 cards \(2 left out\), \d+ cards changed since\.$")
        self.assertEqual([c for c in result["calls"] if "meta/overview" in c[0]], [])

    def test_the_shape_of_0_40_reads_as_its_own_window_and_the_other_says_none_yet(self):
        result = self.probe(self.fixture({"request": 1, "handled": 1, "text": "An older week.", "window": "7d", "at": utc_in(-3600), "by": "home", "cards": 5}), self.READ + """
const result = { day: seen() }; byId("overviewWindow-7d").click(); await wait(30); result.week = seen(); finish(result);
""", hash="#team/insights")
        self.assertEqual((result["day"]["text"], result["day"]["hint"], result["day"]["button"]), (None, ["No overview of the last 24 hours yet."], "Write overview"))
        self.assertEqual((result["week"]["text"], result["week"]["button"]), ("An older week.", "Write again"))
        self.assertRegex(result["week"]["source"], r"no card changed since\.$")
        # A board.py of 0.40.0 still writes that shape: it shows when it is the later of the two.
        for hours, expected in ((1, "From 0.40.0."), (3, "Kept.")):
            overview = {"text": "From 0.40.0.", "window": "today", "at": utc_in(-3600 * hours), "saved": {"today": {"text": "Kept.", "at": utc_in(-7200)}}}
            self.assertEqual(self.probe(self.fixture(overview), self.READ + "finish(seen());", hash="#team/insights")["text"], expected)
            self.assertEqual(board_overview.texts_of(overview)["today"]["text"], expected)

    def test_the_team_page_keeps_the_boards_width(self):
        script = """
const wide = () => Math.round(document.querySelector(".wrap").getBoundingClientRect().width), result = {};
const look = async (name) => { showTeamPage(false); await wait(30); const boardWide = wide(); showTeamPage(true, "insights"); await wait(30); result[name] = [boardWide, wide()]; };
setView("stacked"); await look("stacked"); setView("split"); await look("split");
document.querySelector('[data-width-choice="narrow"]').click(); await look("split narrow"); setView("stacked"); await look("narrow");
result.view = document.documentElement.dataset.view || null;
finish(result);
"""
        result = self.probe(self.fixture({}), script, width=1800)
        self.assertEqual(result["stacked"][0], result["stacked"][1])
        self.assertGreaterEqual(result["split"][0], 1700)
        self.assertEqual(result["split"][0], result["split"][1])
        self.assertEqual(result["split narrow"], result["split"])  # the split view has no width of its own choice
        self.assertEqual(result["narrow"][0], result["narrow"][1])
        self.assertLess(result["narrow"][1], result["stacked"][1])
        self.assertIsNone(result["view"])  # the Team page itself is not in split view


class OverviewSaveTest(BoardTest):
    def test_a_press_with_no_waiter_is_served_by_the_next_one_and_each_window_keeps_its_text(self):
        self.start_server()
        old = {"text": "The old week.", "window": "7d", "at": utc_in(-3600), "by": "home", "cards": 4, "leftOut": 0, "request": 1, "handled": 1}
        self.write({"op": "set", "collection": "meta", "doc_id": "overview", "data": old}, {"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "A", "updatedAt": utc_in(-60)}})
        # Pressed while nobody listens; the next waiter ends for it.
        self.write({"op": "update", "collection": "meta", "doc_id": "overview", "data": {"request": 2, "requestedAt": utc_in(-120), "requestWindow": "today", "requestedBy": "page"}})
        waiter = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"], capture_output=True, text=True, timeout=20)
        self.assertIn('"overview": true', waiter.stdout)
        text = self.project / "o.txt"

        def save(window, words):
            self.assertEqual(self.cli("overview-input", "--since", window).returncode, 0)
            text.write_text(words)
            self.assertEqual(self.cli("overview-save", str(text)).returncode, 0)
            return self.call("GET", "/api/docs/meta/overview?whole=1")[1]["data"]
        first = save("today", "The day.")
        self.assertEqual({window: held["text"] for window, held in first["saved"].items()}, {"today": "The day.", "7d": "The old week."})
        self.assertEqual((first["saved"]["7d"]["cards"], first["text"], first["handled"]), (4, None, 2))
        second = save("7d", "The new week.")
        self.assertEqual({window: held["text"] for window, held in second["saved"].items()}, {"today": "The day.", "7d": "The new week."})
        self.assertEqual(second["saved"]["today"], first["saved"]["today"])


if __name__ == "__main__":
    unittest.main()
