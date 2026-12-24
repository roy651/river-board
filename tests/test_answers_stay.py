"""Tests of the answers that stay on Updates and findings after "Mark read": which ones, their titles and times, what stands
open, pins, Explain and the search, and the heading "Where it stands". The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_answers_stay.py
"""

import json
import unittest
from pathlib import Path

import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame
from test_page_0430 import item

PLUGIN = Path(__file__).resolve().parent.parent
READ_AT = "2026-12-24T11:00:00Z"
TABLE = "Two repos:\n\n| Repo | Behind |\n|---|---|\n| one | 2 |"

# The page's clock stands at noon, and `kept` reads the part of a card: a line each as [time, title, open].
LOOK = """
Date.now = () => Date.parse("2026-12-24T12:00:00Z"); render();
const part = (id) => document.querySelector('.stream[data-stream="' + id + '"] .kept');
const lines = (id) => part(id) ? [...part(id).querySelectorAll(".keptone")] : [];
const kept = (id) => lines(id).map(d => [d.querySelector("time").textContent, d.querySelector(".keptq").textContent, d.open]);
const press = (id, n) => lines(id)[n].querySelector("summary").click();
"""


def answer(id, stream, at, text="Done.", **more):
    return dict({"id": id, "stream": stream, "who": "claude", "kind": "answer", "at": "2026-12-24T" + at + ":00Z", "text": text}, **more)


def read_card(id, no, state="idle", **more):
    return dict(card(id, no, state, **more), readAt=READ_AT)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class KeptAnswersTest(unittest.TestCase):
    chrome = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    board = test_page_0430.PageTest.board

    def look(self, cards, talk, script, items=()):
        """What `script` finishes with, on a board of these cards, all open."""
        opened = "for (const s of state.streams) expanded[s.id] = true;"
        return self.chrome(self.board(cards, items, talk=talk), opened + LOOK + script)

    def test_an_answer_moves_there_once_read_and_the_newest_five_show(self):
        talk = [answer("a%d" % n, "w1", "10:0%d" % n, "Answer %d" % n) for n in range(7)]
        talk += [answer("fresh", "w1", "11:30", "Not read yet"), dict(answer("news", "w1", "10:30", "An update"), kind="update"), answer("other", "w2", "10:40", "Of another card")]
        result = self.look([read_card("w1", 1)], talk, """
const result = { before: kept("w1"), fresh: document.querySelector(".newbox").textContent.includes("Not read yet"), all: part("w1").lastChild.textContent };
state.reads = [{ id: "w1", at: "2026-12-24T11:31:00Z" }]; render();
result.after = kept("w1").map(l => l[1]); result.newbox = document.querySelectorAll(".newbox").length; result.allAfter = part("w1").lastChild.textContent;
button(part("w1"), "All 8 are on the Chat tab").click(); await wait(50);
result.tab = [byId("tab-talk-w1").getAttribute("aria-selected"), !!byId("talk-w1"), !!part("w1")];
finish(result);
""")
        self.assertEqual([line[1] for line in result["before"]], ["Answer 6", "Answer 5", "Answer 4", "Answer 3", "Answer 2"])
        self.assertEqual((result["fresh"], result["all"]), (True, "All 7 are on the Chat tab"))
        self.assertEqual((result["after"], result["newbox"], result["allAfter"]), (["Not read yet", "Answer 6", "Answer 5", "Answer 4", "Answer 3"], 0, "All 8 are on the Chat tab"))
        self.assertEqual(result["tab"], ["true", True, False])

    def test_five_answers_need_no_link_and_none_no_heading(self):
        result = self.look([read_card("w1", 1), read_card("w2", 2)], [answer("a%d" % n, "w1", "10:0%d" % n) for n in range(5)],
                           'finish({ count: lines("w1").length, links: part("w1").querySelectorAll(".linkbtn").length, none: part("w2") === null });')
        self.assertEqual((result["count"], result["links"], result["none"]), (5, 0, True))

    def test_the_title_is_what_the_person_asked_else_the_answers_first_line(self):
        asked = "Scan all repos under the parent folder, check their git status, and say which of them are behind their upstream branch"
        items = [item("note", "w1", askedBy="you", status="closed", title=asked[:90], reply=asked), item("ask", "w1", status="closed", title="Which **branch** do we take?", reply="main"),
                 item("path", "w1", askedBy="you", status="closed", title="x", reply="Read /tmp/notes/plan.md\nand say what is missing")]
        talk = [answer("a5", "w1", "10:05", item="note"), answer("a4", "w1", "10:04", item="ask"), answer("a3", "w1", "10:03", item="path"),
                answer("a2", "w1", "10:02", "\n```bash\nls\n```\n## The `plan` is **ready**\nMore below."), answer("a1", "w1", "10:01", "Its ask is gone.\nMore.", item="gone")]
        result = self.look([read_card("w1", 1)], talk, 'finish({ titles: kept("w1").map(l => l[1]) });', items)
        self.assertEqual(result["titles"][0], "Scan all repos under the parent folder, check their git status, and say which of them are…")
        self.assertEqual(result["titles"][1:3], ["Which branch do we take?", "Read /tmp/notes/plan.md and say what is missing"])
        # The first line with words in it. A code block's own fence is none.
        self.assertEqual(result["titles"][3:], ["ls", "Its ask is gone."])

    def test_a_long_first_line_is_cut_at_the_end_of_a_word_and_a_heading_loses_its_marks(self):
        exact = "word " * 17 + "about"  # 90 characters
        talk = [answer("a3", "w1", "10:03", "## The `plan` is **ready**\nMore."), answer("a2", "w1", "10:02", exact), answer("a1", "w1", "10:01", exact + "s it"), answer("a0", "w1", "10:00", exact + " it")]
        result = self.look([read_card("w1", 1)], talk, 'finish({ titles: kept("w1").map(l => l[1]) });')
        self.assertEqual(result["titles"], ["The plan is ready", exact, ("word " * 17).strip() + "…", exact + "…"])

    def test_the_time_has_its_date_when_it_is_not_today_in_the_chosen_zone(self):
        talk = [answer("a2", "w1", "09:15"), dict(answer("a1", "w1", "09:15"), at="2026-12-23T22:30:00Z")]
        result = self.look([read_card("w1", 1)], talk, """
const result = { utc: kept("w1").map(l => l[0]) }; applyZone("Asia/Jerusalem"); render(); result.east = kept("w1").map(l => l[0]); finish(result);
""")
        self.assertEqual((result["utc"], result["east"]), (["09:15", "12-23 22:30"], ["11:15", "00:30"]))

    def test_the_newest_stands_open_when_it_is_long_and_not_in_the_findings_yet(self):
        long, stamp = "x" * 401, "2026-12-24T10:30:00.123Z"
        cases = {"long": (long, "2026-12-24T09:00:00Z"), "never": (long, None), "short": ("x" * 400, None), "table": (TABLE, None), "bullets": ("Two:\n- one\n- two", None),
                 "numbers": ("1. one\n2. two", None), "code": ("Run\n```\nls\n```", None), "lines": ("One.\nTwo.", None), "written": (long, stamp)}
        cards = [read_card(name, n + 1, **({"blocksAt": at} if at else {})) for n, (name, (_, at)) in enumerate(cases.items())]
        talk = [line for name, (text, _) in cases.items() for line in (answer("old-" + name, name, "09:30", long), answer("new-" + name, name, "10:30", text))]
        result = self.look(cards, talk, "finish({ open: Object.fromEntries(state.streams.map(s => [s.id, kept(s.id).map(l => l[2])])) });")
        opened = {name for name, (newest, _) in result["open"].items() if newest}
        self.assertEqual(opened, {"long", "never", "table", "bullets", "numbers", "code"})
        self.assertFalse(any(older for _, older in result["open"].values()))

    def test_it_folds_once_the_findings_are_written_again_but_not_what_the_person_opened(self):
        talk = [answer("a%d" % n, id, "10:0%d" % n, TABLE) for id in ("w1", "w2", "w3") for n in range(3)]
        talk = [dict(line, id=line["stream"] + line["id"]) for line in talk]
        result = self.look([read_card("w1", 1), read_card("w2", 2), read_card("w3", 3)], talk, """
const open = () => ["w1", "w2", "w3"].map(id => kept(id).map(l => l[2])), written = (at) => { for (const s of state.streams) s.blocksAt = at; render(); };
await wait(50);
const result = { start: open(), drawn: lines("w1").map(d => d.children.length - 1) };
press("w2", 0); press("w2", 2); press("w3", 0); press("w3", 0); await wait(50); result.pressed = [lines("w2")[2], lines("w3")[0]].map(d => d.querySelectorAll("table").length); render(); await wait(50); result.byHand = open();
result.text = lines("w2")[2].querySelector("table") !== null;
written("2026-12-24T10:30:00Z"); await wait(50); result.written = open();
finish(result);
""")
        self.assertEqual(result["start"], [[True, False, False]] * 3)
        self.assertEqual(result["drawn"], [1, 0, 0])  # a folded answer costs no drawing of its text
        self.assertEqual(result["byHand"], [[True, False, False], [False, False, True], [True, False, False]])
        self.assertEqual((result["pressed"], result["text"]), ([1, 1], True))
        # w1 was opened by the page alone. On w3 the person folded the line and opened it again.
        self.assertEqual(result["written"], [[False, False, False], [False, False, True], [True, False, False]])

    def test_where_it_stands_has_its_heading_only_with_something_under_it(self):
        cards = [read_card("both", 1, next="Ship it", blocks=[{"t": "p", "v": "Found it."}]), read_card("next", 2, next="Ship it"), read_card("found", 3, blocks=[{"t": "p", "v": "Found it."}]), read_card("empty", 4),
                 read_card("blank", 5, blocks=[])]
        talk = [answer("a1", "both", "10:00", "Read."), answer("a2", "both", "11:30", "New."), answer("a3", "empty", "10:00", "Read.")]
        result = self.look(cards, talk, """
finish({ parts: Object.fromEntries(state.streams.map(s => [s.id, [...document.querySelectorAll('.stream[data-stream="' + s.id + '"] .face .sub')].map(e => e.textContent)])),
  order: [...document.querySelector('.stream[data-stream="both"] .face').children].map(e => e.className || e.textContent) });
""")
        stands, answers = "Where it stands", "Answers you have read"
        self.assertEqual(result["parts"], {"both": ["New since you last read", stands, answers], "next": [stands], "found": [stands], "empty": [answers], "blank": []})
        self.assertEqual(result["order"], ["newbox", "sub", "kv", "blocks", "kept"])

    def test_on_a_card_with_a_teammate_only_the_agents_own_answers_stay(self):
        """As in "New since you last read" on the same tab: not the teammate's lines, nor the person's own answer to them."""
        alice = {"id": "alice", "name": "Alice"}
        roles = {"note-n1": {"noteId": "n1", "role": "recipient", "from": alice}, "track-n2": {"noteId": "n2", "role": "sender", "to": [alice]}}
        talk = [line for id in roles for line in (answer("mine-" + id, id, "10:00", "I looked it up."), answer("theirs-" + id, id, "10:10", "From Alice", who="team", by=alice), answer("yours-" + id, id, "10:20", "From you", who="you"))]
        result = self.look([read_card(id, n + 1, team=team) for n, (id, team) in enumerate(roles.items())], talk, 'finish({ kept: state.streams.map(s => kept(s.id).map(l => l[1])) });')
        self.assertEqual(result["kept"], [["I looked it up."], ["I looked it up."]])

    def test_an_archived_card_shows_them_too(self):
        result = self.look([read_card("w1", 1), read_card("old", 2, "done", archived=True)], [answer("a1", "old", "10:00", TABLE)], """
finish({ there: byId("archive").contains(part("old")), kept: kept("old") });
""")
        self.assertEqual((result["there"], result["kept"]), (True, [["10:00", "Two repos:", True]]))

    def test_pin_explain_and_a_selection_work_as_in_the_chat(self):
        result = self.look([read_card("w1", 1)], [answer("a1", "w1", "10:00", TABLE), answer("a0", "w1", "09:00", "Short.")], """
pinsOn = true; render();
const row = lines("w1")[0].querySelector(".pinrow"), result = { source: JSON.parse(row.dataset.source) };
row.querySelector(".pinbtn").click(); await wait(50);
result.pin = calls.filter(c => c[0] === "add").map(c => [c[1].from, c[1].talk, c[1].stream, c[1].text]);
row.querySelector(".askbtn").click(); await wait(50); result.asks = explaining.text; document.querySelector("dialog[open]").close();
const range = document.createRange(); range.selectNodeContents(row.querySelector("td")); getSelection().removeAllRanges(); getSelection().addRange(range);
result.selected = selectedInBlock().text; getSelection().removeAllRanges();
// A pin made here leads to the line in the Chat, as every pin of a chat line.
goToSource(state.streams[0], { from: "talk", talk: "a1" });
result.goes = [byId("tab-talk-w1").getAttribute("aria-selected"), document.querySelector(".flash").id];
finish(result);
""")
        self.assertEqual(result["source"], {"stream": "w1", "from": "talk", "talk": "a1"})
        self.assertEqual(result["pin"], [["talk", "a1", "w1", TABLE]])
        self.assertEqual((result["asks"], result["selected"]), (TABLE, "one"))
        self.assertEqual(result["goes"], ["true", "src-w1-ta1"])

    def test_a_search_hit_in_an_answer_counts_once_and_opens_the_chat(self):
        result = self.look([read_card("w1", 1)], [answer("a1", "w1", "10:00", "The canary flaked."), answer("a0", "w1", "09:00")], """
type(byId("boardSearch"), "canary"); await wait(50);
const result = { hits: state.hits.w1.length, kept: kept("w1").length };
byId("searchjump-w1").click(); await wait(50);
result.tab = [byId("tab-talk-w1").getAttribute("aria-selected"), document.querySelector(".jumpmark").id];
finish(result);
""")
        self.assertEqual((result["hits"], result["kept"], result["tab"]), (1, 2, ["true", "src-w1-ta1"]))

    def test_a_title_stays_on_one_line_on_a_narrow_page(self):
        fixture = self.board([read_card("w1", 1)], talk=[answer("a1", "w1", "10:00", "Some words that go on " * 10), dict(answer("a0", "w1", "10:00"), at="2026-12-20T10:00:00Z", text="Some words that go on " * 10)])
        for width in (390, 760):
            result = probe_in_frame(self, width, fixture, 'expanded.w1 = true;' + LOOK + """
finish({ heights: lines("w1").map(d => d.querySelector("summary").getBoundingClientRect().height), one: parseFloat(getComputedStyle(part("w1")).lineHeight), wide: document.documentElement.scrollWidth - innerWidth });
""", ["--virtual-time-budget=20000"])
            self.assertEqual(len(result["heights"]), 2)
            self.assertLess(max(result["heights"]), 1.6 * result["one"], width)
            self.assertLessEqual(result["wide"], 0)


class SkillTest(unittest.TestCase):
    def test_every_agent_is_told_to_put_a_report_into_the_findings_too(self):
        for skill in ("skills/board", "bob/skills/board", "codex/skills/river-board", "antigravity/skills/board"):
            text = " ".join((PLUGIN / skill / "SKILL.md").read_text().split())
            self.assertIn("A report the person asked for (a scan, a comparison, a review) goes in the blocks too, in short", text, skill)


if __name__ == "__main__":
    unittest.main()
