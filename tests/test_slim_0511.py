"""Tests of 0.51.1: the agent a short usage strip keeps, the names of Antigravity's groups, the renewal of the copied status line
scripts, and the slimmer title row. Standard library, with headless Chrome for the page.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p 'test_slim_0511.py'
"""

import json
import os
import re
import unittest
import unittest.mock
from pathlib import Path

import test_board
import test_layout_0380
import test_usage
from test_board import CHROME, wait_until
from test_layout_0380 import card, probe_in_frame

import agent
import agent_claude
import board
import board_meters


@unittest.skipIf(os.name == "nt", "the copied scripts are not renewed on Windows")
class RenewedScriptsTest(test_board.BoardTest):
    """The copies in the temporary home that BoardTest gives each test, never in the person's."""

    def setUp(self):
        super().setUp()
        home = Path(os.environ["HOME"])
        self.assertNotEqual(home.resolve(), Path(test_board.REAL_HOME).resolve())
        self.folder, self.settings = home / ".claude" / "river-board", home / ".claude" / "settings.json"
        self.folder.mkdir(parents=True)
        self.settings.write_text(json.dumps({"statusLine": {"type": "command", "command": agent_claude.STATUS_LINE_COMMAND}}))
        self.settings_before = self.settings.read_bytes()
        self.make_old()

    def make_old(self):
        for name in ("board_meters.py", "statusline.py"):
            (self.folder / name).write_text("an older version")

    def copies(self):
        return [(self.folder / name).read_text() for name in ("board_meters.py", "statusline.py")]

    def renewed(self):
        return self.copies() == [Path(board_meters.__file__).read_text(), agent_claude.STATUS_LINE_SCRIPT]

    def old(self):
        return self.copies() == ["an older version"] * 2

    def test_a_server_that_starts_renews_them(self):
        self.start_server()
        self.assertTrue(wait_until(self.renewed, 10))
        self.assertEqual(self.settings.read_bytes(), self.settings_before)

    def test_board_py_start_renews_them_beside_a_running_server(self):
        self.start_server()
        self.assertTrue(wait_until(self.renewed, 10))
        self.make_old()
        with unittest.mock.patch.dict(os.environ, {"RIVER_BOARD_NO_BROWSER": "1"}):
            result = self.cli("start")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.renewed())
        self.assertEqual(self.settings.read_bytes(), self.settings_before)

    def test_they_stay_where_the_meters_are_not_set_up_or_declined_or_switched_off(self):
        board.renew_scripts()
        self.assertTrue(self.renewed())     # so each case below differs from this one in one thing
        self.make_old()
        with unittest.mock.patch.dict(os.environ, {"RIVER_BOARD_NO_METERS": "1"}):
            board.renew_scripts()
        self.assertTrue(self.old())
        with unittest.mock.patch("board_platform.windows", return_value=True):
            board.renew_scripts()
        self.assertTrue(self.old())
        (self.folder / board.DECLINED).write_text("")
        board.renew_scripts()
        self.assertTrue(self.old())
        (self.folder / board.DECLINED).unlink()
        (self.folder / board.SCRIPTS_VERSION).write_text("99.0.0")     # an older plugin leaves the scripts of a newer one
        board.renew_scripts()
        self.assertTrue(self.old())
        (self.folder / board.SCRIPTS_VERSION).write_text("0.1.0")
        board.renew_scripts()
        self.assertEqual((self.renewed(), (self.folder / board.SCRIPTS_VERSION).read_text()), (True, board.plugin_version()))
        self.make_old()
        self.settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-own-line"}}))
        board.renew_scripts()
        self.assertTrue(self.old())


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class FullestAgentTest(unittest.TestCase):
    """The agent that a short strip keeps."""

    limit, usage, probe = test_usage.UsagePageTest.limit, test_usage.UsagePageTest.usage, test_usage.UsagePageTest.probe

    def kept(self, *cases):
        """For each case, given as the limits of Claude, Codex and Antigravity, the agents whose part is not `more`, with their percent."""
        usages = [self.usage(claude, [{"agent": name.lower(), "name": name, "note": "", "limits": limits} for name, limits in (("Codex", codex), ("Antigravity", antigravity))]) for claude, codex, antigravity in cases]
        return self.probe(usages[0], """
finish({ kept: %s.map(one => { usage = one; return usageStrip(false).filter(p => p.words && p.node.querySelector(".agentbox") && !p.node.classList.contains("more")).map(p => p.words.replace(/ of .*/, "")); }) });
""" % json.dumps(usages))["kept"]

    def test_the_fullest_agent_stays(self):
        five, week = self.limit("5h", 36, 81.7), dict(self.limit("7d", 95), resets=None)
        begun, busy = self.limit("5h", 0, 3.1), self.limit("5h", 41, 50)
        kept = self.kept(
            ([five, week], [busy], [begun]),                                                     # 0 percent, just begun, beside 95
            ([self.limit("5h", 60, 90)], [self.limit("5h", 20, 50, "used_up", at=5)], [begun]),  # the worse level before the fuller one
            ([self.limit("5h", 80, 90, read=40)], [busy], [begun]),                              # an old figure after a fresh one
            ([self.limit("5h", 80, 90, read=40)], [], [begun]),                                  # but one in use before 0 percent
            ([self.limit("5h", 0, 3), self.limit("7d", 12, 90)], [], []),                        # within one agent too
            ([self.limit("5h", 3, 1), self.limit("7d", 95, 97)], [busy], [begun]),               # a little over the pace of a new window is not the fullest
            ([self.limit("5h", 3, 1)], [busy], [begun]),
            ([self.limit("5h", 97, 20, "used_up", at=5), self.limit("7d", 14, 50)], [self.limit("7d", 41, 60)], [begun]))   # the week, whatever the 5 hours say
        self.assertEqual(kept, [["Claude: 95%"], ["Codex: 20%"], ["Codex: 41%"], ["Claude: 80%"], ["Claude: 12%"], ["Claude: 95%"], ["Codex: 41%"], ["Codex: 41%"]])


AGENTS = (("claude", "Claude", "Cl"), ("codex", "Codex", "Cx"), ("antigravity", "Antigravity", "An"), ("bob", "Bob", "Bo"))
CLOCKS = [{"label": "daily update", "utcHour": 20}, {"label": "smoke", "utcHour": 22}]
MIRROR = {"id": "mirror", "wanted": True, "handledWanted": True, "state": "published", "url": "https://claude.ai/x", "publishedAt": "2026-12-01T09:05:00Z"}
WIDTHS = (1440, 1083, 700, 430)

# What the probes below use. draw() lays out one case and draws it as the page does; look() is what the header then shows.
HEADER = """
const top_ = document.querySelector("header.top"), bar = byId("bar"), seen = (e) => e.getClientRects().length > 0 && getComputedStyle(e).clipPath === "none";
const everyAgent = usage.agents, burn = usage.burn;
const draw = (one) => {
  if (one.size) applySize(one.size);
  state.meta = [{ id: "board", title: one.title || "River Board", clocks: one.clocks ? CLOCKS : [] }, { id: "settings" }, one.mirror || MIRROR];
  listening = Object.assign({}, listening, { sessions: one.sessions || ["home"], names: undefined });
  state.streams = one.tabs ? STREAMS : STREAMS.filter(s => !s.owner);
  usage = Object.assign({}, usage, { agents: everyAgent.slice(0, one.agents || 4), burn });
  render(); tick();
};
const rects = () => [top_, ...top_.querySelectorAll("*"), bar, ...bar.querySelectorAll("*")].filter(seen).map(e => { const r = e.getBoundingClientRect(); return [e.id || e.className.baseVal || e.className, r.left, r.right, r.top - top_.getBoundingClientRect().top].join(" "); }).join("|");   // from the header's top: the page may be scrolled
const spilled = () => [...document.querySelectorAll("#pageHead *")].filter(e => seen(e) && !e.closest(".counts")).filter(e => { const r = e.getBoundingClientRect(); return r.right > innerWidth + 0.5 || r.left < -0.5; }).map(e => e.id || e.className);
const lost = () => ["newStream", "collapseAll", "expandAll", "cog", "usageOpen", "mirrorChip", "needChip", "listening"].filter(id => !seen(byId(id))).concat(seen(byId("boardSearch")) !== seen(byId("searchOpen")) ? [] : ["search"]);
const titleShows = () => { const t = byId("boardTitle"); return t.clientWidth >= t.scrollWidth || t.clientWidth >= 8 * parseFloat(getComputedStyle(t).fontSize) - 1; };
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class HeaderTest(unittest.TestCase):
    limit, usage = test_usage.UsagePageTest.limit, test_usage.UsagePageTest.usage

    def four_agents(self):
        limits = {"claude": [self.limit("5h", 36, 81.7), dict(self.limit("7d", 95), resets=None)], "codex": [self.limit("7d", 41, 60)], "antigravity": [self.limit("5h", 2, 10)],
                  "bob": [self.limit("today", None, amount={"used": 0.4, "of": None, "unit": "coins"}), self.limit("month", None, amount={"used": 2.02, "of": None, "unit": "coins"})]}
        return dict(self.usage(), agents=[{"agent": key, "name": name, "letters": letters, "note": "", "limits": limits[key]} for key, name, letters in AGENTS])

    def probe(self, width, script, records=None, real_time=False):
        streams = [dict(card("w1", 1, "running"), updatedAt="2026-12-01T18:01:00Z"), card("w2", 2, "idle"), card("w3", 3, "idle", owner="docs")]
        fixture = {"docs": {"streams": streams, "items": [{"id": "i1", "stream": "w2", "status": "open", "title": "Which way?", "updatedAt": "2026-12-01T09:00:00Z"}], "talk": [], "meta": [{"id": "settings"}]},
                   "listening": {"sessions": ["home"], "home": "home", "records": records or {}}}
        script = ("window.board.usage = async () => (%s); loadMeters(); await wait(50);\nconst STREAMS = state.streams, CLOCKS = %s, MIRROR = %s;\n"
                  % (json.dumps(self.four_agents()), json.dumps(CLOCKS), json.dumps(MIRROR)) + HEADER + script)
        # A ResizeObserver runs on the real clock only.
        return test_layout_0380.LayoutChromeTest.probe_in_real_time(self, width, fixture, script) if real_time else probe_in_frame(self, width, fixture, script, ["--virtual-time-budget=60000"])

    def test_nothing_spills_or_is_lost_and_two_draws_are_alike(self):
        for width in WIDTHS:
            result = self.probe(width, """
const wrong = []; let cases = 0;
for (const size of [100, 125, 150]) for (const agents of [1, 4]) for (const clocks of [false, true]) for (const tabs of [false, true]) {
  const one = { size, agents, clocks, tabs }; draw(one); await wait(20); cases++;
  const first = rects(), classes = top_.className; draw(one); await wait(20);
  const found = { spilled: spilled(), lost: lost(), title: titleShows(), alike: rects() === first && top_.className === classes, wide: document.documentElement.scrollWidth > innerWidth, fitting: !!document.querySelector(".fitting"), tabs: byId("boardTabs").hidden === !tabs };
  if (found.spilled.length || found.lost.length || !found.title || !found.alike || found.wide || found.fitting || !found.tabs) wrong.push([one, found, top_.className]);
}
finish({ wrong, cases });
""")
            self.assertEqual((result["wrong"], result["cases"]), ([], 24), width)

    def test_the_row_gives_way_in_the_order_the_operator_chose(self):
        result = self.probe(1800, """
const steps = []; draw({ clocks: false }); document.querySelector(".wrap").style.maxWidth = "none";
for (let width = 1700; width > 220; width -= 6) { document.querySelector(".wrap").style.width = width + "px"; fitHeader(); const now = top_.className.split(" ").slice(1).join(" "); if (steps[steps.length - 1] !== now) steps.push(now); }
finish({ steps });
""")
        steps = ["noclock", "nonames", "signs", "nosearch", "noml", "nousage", "wrapall"]
        self.assertEqual(result["steps"], [" ".join(steps[:n]) for n in range(len(steps) + 1)])

    def test_the_words_the_signs_stand_for(self):
        look = """
const words = (id) => { const e = byId(id), dot = e.querySelector(".statedot"), text = e.querySelector(".chipwords"); return { text: e.textContent, seen: seen(text), hover: e.title, dot: dot ? [seen(dot), dot.title] : null }; };
"""
        wide = self.probe(1440, look + """
draw({ clocks: true, tabs: true }); await wait(30);
const boxes = [...document.querySelectorAll(".agentname, .agentbox")].filter(seen).map(e => e.textContent), clock = byId("clock"), phone = byId("mirrorChip"), out = { short: top_.classList.contains("nonames"), need: words("needChip"), session: words("listening"), boxes, label: byId("usageOpen").getAttribute("aria-label") };
Object.assign(out, { clock: [clock.innerText.trim(), clock.title], phone: [phone.innerText.trim(), seen(phone.querySelector("svg")), phone.title === phone.ariaLabel, phone.title, phone.getAttribute("href")] });
const others = {};
for (const [name, mirror] of Object.entries({ shared: Object.assign({}, MIRROR, { readRefused: true }), off: { id: "mirror", wanted: true, state: "off", handledWanted: true, error: "no tool" }, soon: { id: "mirror", wanted: true } })) {
  state.meta = [mirror]; listening.agent = { phone: true }; drawMirror(); others[name] = [phone.innerText.trim(), phone.className, phone.ariaLabel];
}
finish(Object.assign(out, { others }));
""")
        self.assertEqual((wide["need"]["text"], wide["need"]["seen"], wide["session"]["text"], wide["session"]["seen"]), ("1 needs you", True, "running", True))
        self.assertEqual(wide["boxes"], ["Cl", "Cx", "An", "Bo"] if wide["short"] else ["Claude", "Codex", "Antigravity", "Bob"])
        for words in ("Claude: 95% of 7 days", "Codex: 41%", "Antigravity: 2%", "Bob: 2.02 coins this month"):
            self.assertIn(words, wide["label"])
        self.assertRegex(wide["clock"][0], r"^(Last change\s*)?12-01 18:01$")
        self.assertEqual(wide["clock"][1], "Last change 2026-12-01 18:01 UTC")
        self.assertEqual((wide["phone"][:3], wide["phone"][4]), (["", True, True], "https://claude.ai/x"))
        self.assertTrue(wide["phone"][3].startswith("Board on the phone, as of 09:05 UTC."), wide["phone"][3])
        self.assertEqual(wide["others"], {"shared": ["shared, not read", "mirrorchip unread", None], "off": ["not published", "mirrorchip", None], "soon": ["publishing", "mirrorchip", None]})
        narrow = self.probe(430, look + """
const shapes = {}, chip = byId("listening");
draw({ clocks: true }); await wait(30); const need = words("needChip"), session = words("listening");
top_.classList.add("nousage");
for (const look of ["running", "listening", "notlistening", "away"]) { chip.className = "sessionchip " + look; const s = getComputedStyle(chip.querySelector(".statedot")); shapes[look] = [s.height, s.borderTopWidth, s.backgroundImage !== "none"].join(); }
top_.classList.remove("nousage"); chip.className = "sessionchip notlistening";
finish({ need, session, shapes, bar: document.querySelector(".usagestrip .usebar").getBoundingClientRect().width, badWords: top_.classList.contains("signs") && seen(chip.querySelector(".chipwords")) });
""")
        self.assertEqual((narrow["need"]["text"], narrow["need"]["seen"], narrow["need"]["hover"]), ("1 needs you", False, "1 needs you"))
        self.assertEqual((narrow["session"]["text"], narrow["session"]["seen"], narrow["session"]["dot"][0]), ("running", False, True))
        self.assertTrue(narrow["session"]["dot"][1].startswith("running"))
        self.assertEqual(len(set(narrow["shapes"].values())), 4, narrow["shapes"])
        self.assertEqual(narrow["bar"], 22)     # 40 on a row with room
        self.assertTrue(narrow["badWords"])

    def test_a_search_being_typed_survives_a_redraw_a_resize_and_a_change_of_its_place(self):
        result = self.probe(1440, """
const box = byId("boardSearch"), wrap = document.querySelector(".wrap"), out = {};
const look = () => { const r = byId("searchRow").getBoundingClientRect(), b = box.getBoundingClientRect(); return { row: toolsRow() === bar ? "second" : "title", focus: document.activeElement === box, text: box.value, at: [box.selectionStart, box.selectionEnd], seen: seen(box), under: r.height > 0 && r.top >= b.bottom, beside: byId("headSearch").nextElementSibling.id }; };
draw({ clocks: true }); key(document.body, "/"); type(box, "card"); box.setSelectionRange(1, 3); await wait(30);
out.second = look(); draw({ clocks: true }); await wait(30); out.redrawn = look();
wrap.style.width = "420px"; await wait(250); out.narrow = look(); out.over = bar.classList.contains("searching");
draw({ clocks: false }); await wait(30); out.titleNarrow = look(); out.overTitle = [bar.classList.contains("searching"), top_.classList.contains("searching")];
wrap.style.width = ""; await wait(250); out.title = look(); draw({ clocks: true }); await wait(30); out.back = look();
// A row that wraps at this width changes the header's height: the browser says so and tells the page's observer a frame later.
for (let n = calls.length; n--;) if (/ResizeObserver loop completed/.test(calls[n][1])) calls.splice(n, 1);
finish(out);
""", real_time=True)
        same = {"focus": True, "text": "card", "at": [1, 3], "seen": True, "under": True, "beside": "addWrap"}
        for name, row in (("second", "second"), ("redrawn", "second"), ("narrow", "second"), ("titleNarrow", "title"), ("title", "title"), ("back", "second")):
            self.assertEqual(result[name], dict(same, row=row), name)
        self.assertEqual((result["over"], result["overTitle"]), (True, [False, True]))

    def test_the_magnifier_is_back_after_a_search_with_a_redraw(self):
        result = self.probe(700, """
const box = byId("boardSearch"), look = () => [bar.classList.contains("nosearch"), bar.classList.contains("searching"), document.activeElement === box, seen(byId("searchOpen"))];
draw({ clocks: true }); await wait(30); const before = look();
key(document.body, "/"); await wait(30); draw({ clocks: true }); await wait(30); const open = look();
box.blur(); await wait(30);
finish({ before, open, after: look() });
""")
        self.assertEqual((result["before"], result["open"][:3], result["after"]), ([True, False, False, True], [True, True, True], [True, False, False, True]))

    def test_the_home_session_s_i_is_on_its_tab_when_there_are_tabs(self):
        records = {"s-1": {"agent": "claude", "agentName": "Claude Code", "shortName": "Claude", "folder": "/work/app", "names": {"home": {"since": "2026-12-01T09:00:00Z", "heard": "2026-12-01T09:00:00Z"}}}}
        result = self.probe(1440, """
const look = () => [seen(byId("homeInfo")), [...document.querySelectorAll("#boardTabs .sessiontab")].filter(t => t.querySelector(".infobtn")).map(t => t.querySelector(".tab").textContent)];
draw({ tabs: false }); const alone = look(); draw({ tabs: true }); finish({ alone, tabs: look() });
""", records)
        self.assertEqual((result["alone"], result["tabs"]), ([True, []], [False, ["home1", "docs"]]))


class AgentLettersTest(unittest.TestCase):
    def test_each_agent_has_two_letters_of_its_own(self):
        letters = [adapter.LETTERS for adapter in agent.AGENTS.values()]
        self.assertEqual([len(two) for two in letters], [2] * len(letters))
        self.assertEqual(len(set(letters)), len(letters))


class PhoneColourTest(unittest.TestCase):
    def test_the_phone_s_sign_stands_out_in_every_theme(self):
        def light(colour):
            parts = [int(colour[n:n + 2], 16) / 255 for n in (1, 3, 5)]
            return sum(weight * (part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4) for weight, part in zip((0.2126, 0.7152, 0.0722), parts))
        pairs = re.findall(r"--phone: (#\w{6}); --phone-soft: (#\w{6});", test_board.PAGE.read_text())
        self.assertEqual(len(pairs), 12)    # four palettes, light, dark by the system, and dark
        for pair in pairs:
            dark, bright = sorted(map(light, pair))
            self.assertGreaterEqual((bright + 0.05) / (dark + 0.05), 3, pair)


if __name__ == "__main__":
    unittest.main()
