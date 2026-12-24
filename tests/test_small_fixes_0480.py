"""Tests of two small fixes on the page (0.48.0): a session the board runs looks like one that listens, with "the board
runs it" only in tooltips and behind the i, and a card's title keeps its width beside the pills. The whole page in
headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_small_fixes_0480.py
"""

import unittest

import test_layout_0380
from test_board import CHROME
from test_driver_page_0420 import BOB, RECORDS
from test_layout_0380 import card, probe_in_frame

RUNS_IT = "the board runs it"
TITLE = "Garden shed: compare the two old plans, throw one out"


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class BoardRunsSessionTest(unittest.TestCase):
    """Bob's session, which the board runs, 61 s after the page opened: a session without a waiter is marked by then."""

    def look(self, home, records=RECORDS, script="", **more):
        streams = [card("w1", 1, "idle", owner="bob"), card("w2", 2, "idle", area="Docs")]
        fixture = {"docs": {"streams": streams, "items": [], "talk": [], "meta": [{"id": "areas", "areas": [{"id": "docs", "name": "Docs", "session": "bob"}]}]},
                   "listening": {"sessions": [], "home": home, "records": records, "drivable": {"bob": dict(BOB, problem="", about="Each turn costs coins.")}}, **more}
        return probe_in_frame(self, 1280, fixture, """
await wait(61000); expanded.w1 = true; tabs.w1 = "updates"; render(); await wait(50);
const tab = (name) => [...document.querySelectorAll("#boardTabs .tab")].find(t => t.textContent.startsWith(name));
const seen = (e) => e && { text: e.textContent, title: e.title, cls: e.className };
const look = { chip: seen(byId("listening")), tab: seen(tab("bob")), area: seen(tab("Docs")), owner: seen(byId("head-w1").querySelector(".chip.owner")),
               updates: byId("streams").querySelector(".face").textContent, marks: byId("homeMarks").textContent };
""" + script + """
look.page = document.querySelector(".wrap").innerText;
openSessionInfo("bob"); look.info = byId("sessionBody").textContent;
finish(look);
""", ["--virtual-time-budget=90000"])

    def test_the_session_tab_is_the_name_alone(self):
        for records in (RECORDS, {}):
            tab = self.look("home", records)["tab"]
            self.assertEqual(tab["text"], "bob")
            self.assertTrue(tab["title"].startswith(RUNS_IT), tab["title"])

    def test_the_cards_session_chip_is_the_name_alone(self):
        for records in (RECORDS, {}):
            owner = self.look("home", records)["owner"]
            self.assertEqual((owner["text"], owner["cls"]), ("bob", "chip owner"))
            self.assertTrue(owner["title"].startswith(RUNS_IT), owner["title"])

    def test_the_headers_chip_says_listening(self):
        chip = self.look("bob")["chip"]
        self.assertEqual((chip["text"], chip["cls"]), ("listening", "sessionchip listening"))
        self.assertTrue(chip["title"].startswith(RUNS_IT), chip["title"])

    def test_the_cards_updates_and_the_area_tab(self):
        look = self.look("home")
        self.assertIn("The board runs Bob here: what you write starts a turn.", look["updates"])
        self.assertEqual(look["area"]["title"], "Run by session bob, " + RUNS_IT)

    def test_the_info_says_who_runs_it(self):
        self.assertTrue(self.look("home")["info"].startswith("The board runs it. Each turn costs coins."))

    def test_nothing_on_the_page_calls_it_not_listening_or_away(self):
        """Also beside a fresh context number, whose Compact button asks a waiter."""
        look = self.look("bob", script='''
const at = new Date().toISOString(), limit = { id: "5h", label: "5 hours", used: 50, even: null, resets: null, forecast: { state: "unknown", at: null }, at, amount: null };
usage = { agents: [{ agent: "claude", name: "Claude", note: "", limits: [limit] }], burn: null, sessions: [{ name: "bob", agent: "bob", home: true, context: 50, contextAt: at, now: null, today: null, coins: 1, helpers: null, compact: true }] };
showUsage(true); look.meters = byId("usagePanel").textContent; const compact = document.querySelector(".compactbtn"); if (compact) compact.click();''')
        self.assertIn("50%", look["meters"])
        self.assertIn("bob", look["page"])
        for words in ("not listening", "away", "no session is listening", RUNS_IT):
            self.assertNotIn(words, look["page"].lower())


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class TitleWidthTest(unittest.TestCase):
    """The card at the right of the split view, with every pill that stands near a title: state, session, asks, new, time. Since
    0.49.0 they are a line above the title; in the stacked view they are still beside it, or under it where it is long."""

    MEASURE = """
const measure = () => {
  const head = byId("head-w1"), title = head.querySelector(".stream-title"), badges = head.querySelector(".badges") || head.querySelector(".headline"), t = title.getBoundingClientRect(), b = badges.getBoundingClientRect(), h = head.getBoundingClientRect();
  return { lines: Math.round(title.offsetHeight / parseFloat(getComputedStyle(title).lineHeight)), under: b.top >= t.bottom, above: b.bottom <= t.top + 1, share: t.width / h.width,
           pills: [...badges.children].map(p => p.textContent), inside: [...badges.children].every(p => p.getBoundingClientRect().right <= h.right + 1), tabs: head.parentElement.querySelector(".tabs").getBoundingClientRect().top >= h.bottom - 2 };
};
const divide = async (px) => { setListWidth(px); await wait(200); return measure(); };
"""

    def measure(self, width, script, title=TITLE, view='chosenId = "w1"; setView("split"); await wait(200);'):
        streams = [dict(card("w1", 89, "you", owner="design-docs", news="Two found"), title=title, readAt="2026-11-01T10:00:00Z"), card("w2", 2, "running")]
        items = [{"id": "a%d" % n, "stream": "w1", "kind": "action", "askedBy": "claude", "title": "Switch it off", "status": "open", "order": n, "n": n} for n in (1, 2)]
        # On the real clock: under virtual time Chrome draws no frames, and the page measures a changed width in the next one.
        return test_layout_0380.LayoutChromeTest.probe_in_real_time(self, width, {"docs": {"streams": streams, "items": items, "talk": [], "meta": []}}, self.MEASURE + view + script)

    def test_a_long_title_has_the_row_at_every_window_and_divider(self):
        for width in (1372, 1100):
            result = self.measure(width, "finish({ third: measure(), wide: await divide(9999), narrow: await divide(56) });")
            for divider in ("third", "wide", "narrow"):
                look = result[divider]
                with self.subTest(window=width, divider=divider):
                    self.assertEqual(look["pills"][2:5], ["design-docs", "2 need you", "new"])
                    self.assertLessEqual(look["lines"], 2)
                    self.assertTrue(look["inside"] and look["tabs"] and look["above"], look)
            # The title has the whole width of the head, whatever the divider.
            self.assertGreater(result["wide"]["share"], 0.8)
            self.assertGreater(result["narrow"]["share"], 0.8)

    def test_the_pills_stay_above_the_title_at_every_divider(self):
        result = self.measure(1372, "const first = await divide(9999); finish({ first, back: await divide(56), again: await divide(9999) });")
        self.assertEqual([result[k]["above"] for k in ("first", "back", "again")], [True, True, True])

    def test_a_short_title_is_one_line_under_the_pills(self):
        result = self.measure(1100, "finish({ wide: await divide(9999), narrow: await divide(56) });", title="Short one")
        self.assertEqual([(result[k]["above"], result[k]["lines"]) for k in ("wide", "narrow")], [(True, 1), (True, 1)])

    def test_the_size_setting_and_a_title_being_edited(self):
        result = self.measure(1372, """
applySize(150); await wait(200); const zoomed = await divide(9999); applySize(100); await wait(200);
renaming.w1 = byId("head-w1").textContent && state.streams.find(s => s.id === "w1").title; render(); await wait(50);
const box = byId("head-w1").querySelector(".titlebox"); finish({ zoomed, box: [box.value, box.scrollWidth <= box.clientWidth] });
""")
        self.assertEqual((result["zoomed"]["above"], result["zoomed"]["lines"] <= 2), (True, True))
        self.assertEqual(result["box"], [TITLE, True])

    def test_the_stacked_view_too_and_a_card_in_the_archive(self):
        result = self.measure(760, """
const open = measure(); Object.assign(state.streams.find(s => s.id === "w1"), { archived: true }); expanded.w1 = false; render(); await wait(200); const before = byId("archiveFold").open;
byId("archiveFold").open = true; await wait(300); finish({ open, before, archived: byId("archive").contains(byId("head-w1")) && [byId("head-w1").querySelector(".badges").getBoundingClientRect().top >= byId("head-w1").querySelector(".stream-title").getBoundingClientRect().bottom, byId("head-w1").querySelector(".stream-title").offsetWidth] });
""", title=TITLE + " and to tell everybody who used them since, in all teams", view="expanded.w1 = true; render(); await wait(200);")
        self.assertEqual((result["open"]["under"], result["open"]["lines"] <= 2), (True, True))
        self.assertEqual((result["before"], result["archived"][0]), (False, True), result["archived"])


if __name__ == "__main__":
    unittest.main()
