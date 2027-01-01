"""Tests of the counts of the clicks on the page: the route POST /api/count on a real board server, and the page in headless Chrome, which
clicks and then sends what it counted.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_clicks.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_board
from test_board import CHROME, BoardTest, wait_until

import board_door  # noqa: E402  (test_board puts the skill folder on the path)
import board_stats  # noqa: E402

COUNTING_ON = {"RIVER_BOARD_TELEMETRY": "", "DO_NOT_TRACK": ""}


def one(stat, n=1, **attrs):
    return {"stat": stat, "attrs": attrs, "n": n}


class Clicks(BoardTest):
    """A board whose server counts: BoardTest switches counting off for every other test."""

    def setUp(self):
        super().setUp()
        environment = mock.patch.dict(os.environ, COUNTING_ON)
        environment.start()
        self.addCleanup(environment.stop)

    def counted(self):
        """{(stat, attribute values in the order of their names): value} of today, without the server's own counts of errors and starts."""
        totals = board_stats.day_totals(self.project / ".claude" / "board", board_stats.today())
        return {(total["stat"], *(value for _, value in sorted(total["attrs"].items()))): total["value"]
                for total in totals if not total["stat"].startswith("rb.health.restarts") and total["stat"] not in ("rb.health.errors", "rb.cli.refusals")}


class CountRouteTest(Clicks):
    def post(self, counts, page=True, origin=True):
        headers = {"Origin": "http://127.0.0.1:%d" % self.info["port"]} if origin else {}
        body = {"counts": counts}
        if page:
            body["page"] = True
        return self.call("POST", "/api/count", body, headers=headers)

    def test_the_counts_of_the_page_go_to_todays_file(self):
        self.start_server()
        status, answer = self.post([one("rb.ui.view_split", view="split"), one("rb.card.tab_opened", 3, tab="chat", via="keys"), one("rb.health.page_js_errors", 2)])
        self.assertEqual((status, answer), (200, {}))
        self.assertEqual(self.counted(), {("rb.ui.view_split", "split"): 1, ("rb.card.tab_opened", "chat", "keys"): 3, ("rb.health.page_js_errors",): 2})

    def test_only_the_page_may_count(self):
        self.start_server()
        entry = [one("rb.ui.view_split", view="split")]
        self.assertEqual(self.post(entry, origin=False)[0], 403)
        self.assertEqual(self.post(entry, page=False)[0], 403)
        self.assertEqual(self.counted(), {})

    def test_too_much_in_one_request_is_refused(self):
        self.start_server()
        entry = one("rb.ui.view_split", view="split")
        self.assertEqual(self.post([entry] * 201)[0], 400)
        self.assertEqual(self.post([one("x" * 17000)])[0], 400)
        self.assertEqual(self.post("rb.ui.view_split")[0], 400)
        self.assertEqual(self.counted(), {})
        self.assertEqual(self.post([entry] * 200)[0], 200)
        self.assertEqual(self.counted(), {("rb.ui.view_split", "split"): 200})

    def test_what_the_stats_do_not_allow_is_dropped(self):
        self.start_server()
        status, _ = self.post([one("rb.ui.nothing"), one("rb.ui.view_split", view="a title"), one("rb.ui.view_split", view="split", title="x"), one("rb.ui.view_split", n="2"),
                               {"stat": "rb.health.page_js_errors", "attrs": {"stat": "x"}, "n": 1}, {"stat": "rb.health.page_js_errors", "attrs": {"n": 1}, "n": 1},
                               {"stat": ["rb.health.page_js_errors"], "attrs": {}, "n": 1}, "no entry", one("rb.card.expanded", state="opened")])
        self.assertEqual(status, 200)
        self.assertEqual(self.counted(), {("rb.card.expanded", "opened"): 1})

    def test_a_number_out_of_bounds_is_dropped(self):
        self.start_server()
        self.post([one("rb.use.focus_exact", 3600), one("rb.use.focus_exact", 3601), one("rb.health.page_js_errors", 1000), one("rb.health.page_js_errors", 1001),
                   one("rb.health.page_js_errors", 0), one("rb.health.page_js_errors", -1), one("rb.health.page_js_errors", True), one("rb.health.page_js_errors", 1.5)])
        self.assertEqual(self.counted(), {("rb.use.focus_exact",): 3600, ("rb.health.page_js_errors",): 1000})

    def test_switched_off_nothing_is_written(self):
        os.environ["RIVER_BOARD_TELEMETRY"] = "off"
        self.start_server()
        self.assertEqual(self.post([one("rb.ui.view_split", view="split")])[0], 200)
        self.assertFalse((self.project / ".claude" / "board" / "stats").exists())

    def test_the_page_has_the_call(self):
        self.start_server()
        self.assertIn('fetch("/api/count"', self.board_page())


# Appended to a copy of the page: once the card is drawn it runs a test's steps, and then says it is hidden, which sends the counts.
PROBE = """
<script>
const probe = setInterval(async () => {
  if (!document.getElementById("head-w1")) return;
  clearInterval(probe);
  const press = (selector) => document.querySelector(selector).click();
  const wait = (ms) => new Promise(done => setTimeout(done, ms));
  const throwError = () => setTimeout(() => { throw new Error("probe"); }, 0);
  __STEPS__
  await wait(200);
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
  document.dispatchEvent(new Event("visibilitychange"));
}, 100);
</script>
"""

CLICKS = """
  document.hasFocus = () => true;
  press("#expandAll"); press("#collapseAll"); press("#head-w1");
  await wait(1500);
  press("#tab-talk-w1"); press("#cog"); press('[data-theme-choice="dark"]'); press("#logSum");
"""

# "Mark as done" on a card of the person's and on the card of a colleague's note who waits for an answer, each pressed in an Actions menu.
MENU = """
  const note = { id: "n1", state: "you", team: { role: "recipient", from: { name: "Blake" } } };
  const menu = actionsMenu({ id: "w1", title: "Release prep" }, [closeButton({ id: "w1" }), noteDoneButton(note)]);
  document.body.append(menu);
  if ([...menu.querySelectorAll(".popmenu > button")].map(b => b.textContent).join("|") !== "Mark as done|Mark as done, tell Blake...") throwError();
  menu.querySelectorAll(".popmenu > button").forEach(b => b.click());
"""

# One ask arrives while the browser does not allow notifications, and a second one once it does: the second shows that the first one
# reached the alert.
ALERTS = """
  let allowed = "denied";
  window.Notification = function () {};
  Object.defineProperty(window.Notification, "permission", { get: () => allowed });
  document.hasFocus = () => false;
  alerts.on = true;
  const ask = async (id, n) => {
    await state.db.doc("items/" + id).set({ stream: "w1", status: "open", title: "Which one?", kind: "question", n });
    while (!(alerts.known && alerts.known.has(id))) await wait(50);
  };
  await ask("first", 1);
  allowed = "granted";
  await ask("second", 2);
"""


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class ClicksPageTest(Clicks):
    def run_page(self, steps, awaited):
        """Opens the page with these steps in headless Chrome, and returns the counts once a count of `awaited` is in the file."""
        server = self.skill_copy(test_board.PLUGIN_VERSION)
        with open(server.with_name("board.html"), "a", encoding="utf-8") as page:
            page.write(PROBE.replace("__STEPS__", steps))
        self.start_server(server=server)
        self.assertEqual(self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "Release prep", "state": "idle", "order": 1}})[0], 200)
        profile = tempfile.mkdtemp(prefix="board-clicks-")
        address = "http://127.0.0.1:%d/#key=%s" % (self.info["port"], board_door.page_key(self.info["token"]))
        chrome = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic",
                                   "--remote-debugging-port=0", "--user-data-dir=" + profile, address],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, HOME=test_board.REAL_HOME))

        def stop():
            chrome.kill()
            chrome.wait()
            shutil.rmtree(Path(profile), ignore_errors=True)
        self.addCleanup(stop)
        self.assertTrue(wait_until(lambda: any(key[0] == awaited for key in self.counted()), 30), self.counted())
        return self.counted()

    def test_what_is_clicked_on_the_page_arrives_in_the_stats_file(self):
        counted = self.run_page(CLICKS, "rb.ui.expand_collapse_all")
        expected = {("rb.ui.expand_collapse_all", "expand"): 1, ("rb.ui.expand_collapse_all", "collapse"): 1, ("rb.card.expanded", "opened"): 1,
                    ("rb.card.tab_opened", "chat", "keys"): 1, ("rb.ui.settings_opened", "menu"): 1, ("rb.ui.look_settings", "theme", "dark"): 1,
                    ("rb.card.drawers_opened", "log"): 1}
        # The page sends its counts in one post, but the server writes them a line at a time: wait for the last of them.
        wait_until(lambda: all(key in self.counted() for key in [*expected, ("rb.use.focus_exact",)]), 30)
        counted = self.counted()
        self.assertEqual({key: counted.get(key) for key in expected}, expected)
        self.assertGreaterEqual(counted.get(("rb.use.focus_exact",), 0), 1)

    def test_a_menu_entry_counts_under_its_fixed_key_whatever_its_words(self):
        counted = self.run_page(MENU, "rb.card.actions_menu")
        wait_until(lambda: ("rb.card.actions_menu", "done_tell") in self.counted(), 30)
        entries = {key[1]: value for key, value in self.counted().items() if key[0] == "rb.card.actions_menu"}
        self.assertEqual(entries, {"done": 1, "done_tell": 1})

    def test_at_most_twenty_script_errors_are_counted_in_a_minute(self):
        counted = self.run_page("for (let i = 0; i < 25; i++) throwError();", "rb.health.page_js_errors")
        self.assertEqual(counted.get(("rb.health.page_js_errors",)), 20)

    def test_a_resize_observer_notice_is_no_script_error(self):
        counted = self.run_page("""window.dispatchEvent(new ErrorEvent("error", { message: "ResizeObserver loop completed with undelivered notifications." }));
  throwError();""", "rb.health.page_js_errors")
        self.assertEqual(counted.get(("rb.health.page_js_errors",)), 1)

    def test_a_desktop_alert_counts_only_when_one_shows(self):
        counted = self.run_page(ALERTS, "rb.ui.desktop_alerts_shown")
        self.assertEqual(counted.get(("rb.ui.desktop_alerts_shown",)), 1)


if __name__ == "__main__":
    unittest.main()
