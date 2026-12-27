"""Tests of the settings menu in two columns (0.48.0): every setting is there, one column on a small window, what a setting means
behind its i, and the question at Bob's risky switch. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_settings_menu_0480.py
"""

import unittest

from test_board import CHROME
from test_driver_page_0420 import BOB, RECORDS
from test_layout_0380 import card, probe_in_frame

GROUPS = {
    "Agents": ["bobAlone", "antigravityAlone", "overviewInDigest", "echoReplies", "explainWith"],
    "Phone": ["mirrorWanted", "mirrorHint", "pushNumbersOnly", "done", "results", "due", "quota", "quietOn", "quietFrom", "quietTo", "pollHours", "phoneNeedsClaude"],
    "Look": ["themeOpts", "paletteOpts", "sizeOpts", "widthOpts"],
    "Workspace": ["titleOpen", "titleInput", "clocksOpen", "clocksInput", "tzSelect", "tzInput", "manualShow", "alertsShow", "pinsShow", "logShow", "stickyShow"],
    None: ["metersHint", "menuHint", "newsOpen", "doctorOpen", "installApp", "menuVersion"]}


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class SettingsMenuTest(unittest.TestCase):
    def probe(self, script, width=1280, settings=None):
        fixture = {"docs": {"streams": [card("w1", 1, "idle", owner="bob"), card("w2", 2, "idle")], "items": [], "talk": [], "meta": [dict(settings or {}, id="settings")]},
                   "listening": {"sessions": ["home"], "home": "home", "records": RECORDS, "drivable": {"bob": dict(BOB, problem="", about="")}}}
        return probe_in_frame(self, width, fixture, """
const saved = () => calls.filter(c => /meta\\/settings/.test(c[0])).map(c => c[1]);
const menuBox = () => { const r = byId("menu").getBoundingClientRect(); return { left: r.left, right: r.right, bottom: r.bottom, width: r.width }; };
const open = (e) => getComputedStyle(e).display !== "none";
byId("cog").click(); await wait(50);
""" + script, ["--virtual-time-budget=20000"])

    def test_every_setting_is_in_its_group(self):
        result = self.probe("""
const place = (id) => { const e = byId(id) || document.querySelector('[data-push-kind="' + id + '"]'), group = e.closest("section"); if (e.type === "checkbox" && !e.labels.length) return "without its words"; return byId("menu").contains(e) ? group && byId("menu").contains(group) ? group.querySelector("h3").textContent : null : "not in the menu"; };
finish({ found: Object.fromEntries(%s.map(id => [id, place(id)])), last: byId("menu").lastElementChild.className });
""" % str([name for names in GROUPS.values() for name in names]))
        self.assertEqual(result["found"], {name: group for group, names in GROUPS.items() for name in names})
        self.assertEqual(result["last"], "menufoot")

    def test_two_columns_where_there_is_room_and_always_inside_the_window(self):
        for width, size, columns in ((1372, 100, 2), (760, 100, 2), (750, 100, 1), (390, 100, 1), (1280, 150, 2), (1100, 150, 1), (500, 150, 1)):
            with self.subTest(width=width, size=size):
                result = self.probe("""
document.querySelector('[data-size-choice="%d"]').click(); await wait(100);
const tops = [...document.querySelectorAll(".menucol")].map(c => Math.round(c.getBoundingClientRect().top)), menu = byId("menu");
finish({ columns: tops[0] === tops[1] ? 2 : 1, box: menuBox(), scrolls: menu.scrollHeight > menu.clientHeight, sideways: menu.scrollWidth > menu.clientWidth, page: document.documentElement.scrollWidth > innerWidth });
""" % size, width)
                self.assertEqual((result["columns"], result["sideways"], result["page"]), (columns, False, False))
                self.assertTrue(result["box"]["left"] >= 0 and result["box"]["right"] <= width and result["box"]["bottom"] <= 800, result["box"])
        # A window that gets narrower while the menu is open.
        self.assertEqual(self.probe("""
const before = byId("menu").classList.contains("onecol"); parent.document.getElementById("frame").width = 600; await wait(100); dispatchEvent(new Event("resize"));  // under virtual time Chrome sends none by itself
 finish({ before, after: byId("menu").classList.contains("onecol") });
""")["after"], True)

    def test_what_a_setting_means_is_behind_its_i(self):
        result = self.probe("""
const infos = [...byId("menu").querySelectorAll(".infobtn")].filter(b => !b.closest("#antigravityAloneRow, #codexAloneRow")), tips = infos.map(b => b.nextElementSibling), shown = () => tips.map(open);
const out = { closed: shown(), said: infos.map((b, n) => b.getAttribute("aria-describedby") === tips[n].id && !!b.getAttribute("aria-label")) };
infos[0].click(); out.clicked = shown(); infos[1].click(); out.other = shown(); infos[1].click(); out.again = shown();
infos[2].click(); byId("menuLook").click(); out.elsewhere = shown();
document.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab" })); infos[3].focus({ focusVisible: true }); out.focused = shown(); infos[3].blur();
infos[0].click(); byId("cog").click(); byId("cog").click(); out.reopened = shown();
const box = tips[2].parentElement.getBoundingClientRect(); infos[2].click(); const tip = tips[2].getBoundingClientRect(); out.within = tip.left >= box.left - 1 && tip.right <= box.right + 1;
out.words = tips.map(t => t.textContent); out.visible = byId("menu").innerText; finish(out);
""")
        none = [False] * 5
        only = lambda n: [k == n for k in range(5)]
        self.assertEqual(result["said"], [True] * 5)
        self.assertEqual([result[k] for k in ("closed", "clicked", "other", "again", "elsewhere", "focused", "reopened")], [none, only(0), only(1), none, none, only(3), none])
        self.assertTrue(result["within"])
        for n, words in enumerate(("Bob can delete or damage things.", "a model turn a day", "Clearing the box deletes the page's card text", "when the home session reads it", "a new card goes to the top")):
            self.assertIn(words, result["words"][n])

    def test_bobs_risky_switch_asks_in_place_each_time_it_is_ticked(self):
        for width, settings in ((1280, {}), (390, {"bobWithoutAsking": False})):
            result = self.probe("""
const box = byId("bobAlone"), ask = byId("bobAloneAsk"), seen = () => ({ asks: open(ask), on: box.checked, saved: saved().length, focus: document.activeElement.id });
window.confirm = () => { throw new Error("a dialog of the browser"); };
const out = { before: seen() }; box.click(); await wait(30); out.asked = seen(); out.text = ask.textContent; out.under = ask.getBoundingClientRect().top >= box.getBoundingClientRect().bottom;
byId("bobAloneCancel").click(); await wait(30); out.cancelled = seen();
box.click(); await wait(30); byId("cog").click(); byId("cog").click(); await wait(30); out.closed = seen();
box.click(); await wait(30); byId("bobAloneOn").click(); await wait(50); out.on = seen(); out.first = saved()[0];
finish(out);
""", width, settings)
            self.assertEqual({k: result["before"][k] for k in ("asks", "on", "saved")}, {"asks": False, "on": False, "saved": 0})
            self.assertEqual(result["asked"], {"asks": True, "on": False, "saved": 0, "focus": "bobAloneCancel"})
            self.assertIn("A command can reach everything you can reach on this machine, and the network.", result["text"])
            self.assertIn("The switch guards against mistakes. It is not a lock", result["text"])
            self.assertTrue(result["under"])
            self.assertEqual(result["cancelled"], {"asks": False, "on": False, "saved": 0, "focus": "bobAlone"})
            self.assertEqual({k: result["closed"][k] for k in ("asks", "on", "saved")}, {"asks": False, "on": False, "saved": 0})
            self.assertEqual((result["on"], result["first"]), ({"asks": False, "on": True, "saved": 1, "focus": "bobAlone"}, {"bobWithoutAsking": True}))

    def test_unticking_it_asks_nothing(self):
        result = self.probe('byId("bobAlone").click(); await wait(50); finish({ asks: open(byId("bobAloneAsk")), on: byId("bobAlone").checked, saved: saved() });', settings={"bobWithoutAsking": True})
        self.assertEqual((result["asks"], result["on"], result["saved"]), (False, False, [{"bobWithoutAsking": False}]))


if __name__ == "__main__":
    unittest.main()
