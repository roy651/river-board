"""Tests of an open page that reloads by itself once its server runs a newer version (0.48.0): when it does, what it waits
for, and that it comes back where it was. The whole page in headless Chrome, and once on a real board's server that is
replaced under it.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_reload_0480.py
"""

import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import test_board
import board_door
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class ReloadForUpdateTest(unittest.TestCase):
    """A page served by 0.47.0 whose server says it runs 0.48.0. reloadPage is stood in for, but in the test on a real server."""

    OLD = """
let now = "0.48.0", pings = 0; window.board.version = "0.47.0"; window.board.ping = async () => { pings++; return { version: now }; };
let reloads = 0; reloadPage = () => { reloads++; }; document.hasFocus = () => focusedWindow; let focusedWindow = true;
"""

    def probe(self, script):
        streams = [card("w1", 1, "you"), card("w2", 2, "idle"), card("w3", 3, "idle"), card("w4", 4, "idle", repeat={"every": "day", "at": "09:00", "tz": "UTC"})]
        items = [{"id": "a1", "stream": "w1", "kind": "decision", "askedBy": "claude", "title": "Which?", "status": "open", "order": 1, "n": 1, "options": ["Red", "Blue"]}]
        return probe_in_frame(self, 1280, {"docs": {"streams": streams, "items": items, "talk": [], "meta": []}}, self.OLD + "expanded.w1 = true; expanded.w2 = true; render(); await wait(1500);\n" + script, ["--virtual-time-budget=200000"])

    def test_it_reloads_once_per_version_of_the_server(self):
        result = self.probe("""
now = "0.47.0"; checkInstalled(); await wait(3000); const same = reloads;
now = "0.46.0"; checkInstalled(); await wait(3000); const older = reloads;
now = "0.48.0"; checkInstalled(); await wait(3000); const first = reloads;
checkInstalled(); await wait(3000); const again = reloads, dot = !byId("updateWrap").hidden;
now = "0.49.0"; checkInstalled(); await wait(3000);
finish({ same, older, first, again, dot, next: reloads, kept: sessionStorage.getItem("board-reloaded-for") });
""")
        self.assertEqual({k: result[k] for k in ("same", "older", "first", "again", "dot", "next", "kept")}, {"same": 0, "older": 0, "first": 1, "again": 1, "dot": True, "next": 2, "kept": "0.49.0"})

    def test_a_window_that_cannot_note_the_version_keeps_the_dot(self):
        result = self.probe("""
Storage.prototype.setItem = () => { throw new Error("full"); }; checkInstalled(); await wait(3000); finish({ reloads, dot: !byId("updateWrap").hidden });
""")
        self.assertEqual((result["reloads"], result["dot"]), (0, True))

    def test_what_it_waits_for(self):
        """Each case: what it says it waits for, whether it reloaded meanwhile, and that it does once that is over."""
        result = self.probe("""
const cases = {
  typing: [() => byId("ask-w2").focus(), () => document.activeElement.blur()],
  words: [() => type(byId("ask-w2"), "Half typed"), () => type(byId("ask-w2"), "")],
  "words of a card now closed": [() => { type(byId("ask-w2"), "Half typed"); expanded.w2 = false; render(); }, () => { expanded.w2 = true; render(); type(byId("ask-w2"), ""); }],
  "a choice": [() => button(byId("src-w1-ia1"), "Red").click(), () => { delete drafts.a1; render(); }],
  "a file on its way": [() => { drafts["ask:w2"].uploading = 1; }, () => { drafts["ask:w2"].uploading = 0; }],
  "a note to a teammate": [() => { sendingTo.w2 = { to: [], text: "Hello", waits: true }; }, () => { delete sendingTo.w2; }],
  "a search": [() => { type(byId("boardSearch"), "card"); }, () => { type(byId("boardSearch"), ""); }],
  "a box that is not kept": [() => { const box = document.createElement("input"); box.id = "loose"; document.body.append(box); type(box, "x"); }, () => byId("loose").remove()],
  "the new card's words": [() => { byId("nsTitle").value = "New"; }, () => { byId("nsTitle").value = ""; }],
  "the new card's form": [() => { newForm.hidden = false; }, () => { newForm.hidden = true; }],
  menu: [() => byId("cog").click(), () => byId("cog").click()],
  "a card's menu": [() => { actionsOpen = "w2"; render(); }, () => { actionsOpen = ""; render(); }],
  dialog: [() => openSessionInfo("home"), () => sessionDialog.close()],
  "a title being edited": [() => { renaming.w2 = "New"; render(); }, () => { delete renaming.w2; render(); }],
  "a card dragged": [() => { dragging = true; }, () => { dragging = false; }],
  "a press being sent": [() => sendingNow.add("x"), () => sendingNow.delete("x")],
  "the Team page's words": [() => { teamForm.link = "http"; }, () => { teamForm.link = ""; }],
  "an invite's link": [() => { teamOn = true; teamForm.made = { link: "x", invite: { name: "Mia" } }; }, () => { teamForm.made = null; teamOn = false; }],
  "an invite's link behind the Board tab": [() => { teamForm.made = { link: "x", invite: { name: "Mia" } }; }, () => linkBox(teamForm.made).querySelector(".copy").click()],
  "a link to open a team, behind the Board tab": [() => { serverForm.made = { link: "x" }; }, () => linkBox(serverForm.made).dispatchEvent(new Event("copy"))],
  "ticked cards behind the Board tab": [() => { team = { link: { sharing: "asking" } }; teamForm.choosing = { w1: true }; }, () => { team.link.sharing = "on"; }],
  "a phrase to track behind the Board tab": [() => { teamView.track = { member: "b", card: "w1", kind: "phrase", phrase: "release", was: "" }; }, () => { teamView.track.was = "release"; }],
};
const seen = {};
document.activeElement.blur();
for (const [name, [begin, end]] of Object.entries(cases)) {
  sessionStorage.removeItem("board-reloaded-for"); reloads = 0; const free = reloadWaitsFor();
  begin(); const waits = reloadWaitsFor(); checkInstalled(); await wait(2500); const meanwhile = reloads;
  end(); await wait(2500); seen[name] = [free, waits, meanwhile, reloads];
}
finish({ seen });
""")
        self.assertEqual(len(result["seen"]), 22)
        for name, (free, waits, meanwhile, after) in result["seen"].items():
            with self.subTest(name):
                self.assertEqual((free, bool(waits), meanwhile, after), ("", True, 0, 1), waits)

    def test_a_reminder_and_a_schedule_hold_it_while_they_hold_a_change(self):
        """Also where the form is not drawn: its card is folded, or another card is chosen in the split view."""
        result = self.probe("""
document.activeElement.blur(); const out = {}, card = (id) => state.streams.find(s => s.id === id);
const forms = { reminder: ["w3", () => openReminder(card("w3")), () => type(byId("remind-wait-w3"), "the second quote"), () => closeReminder("w3")],
                schedule: ["w4", () => openSchedule(card("w4")), () => type(byId("sched-at-w4"), "10:30"), () => { delete scheduling.w4; render(); }] };
for (const [name, [id, open, change, close]] of Object.entries(forms)) {
  const seen = out[name] = {}, waits = () => { document.activeElement.blur(); return !!reloadWaitsFor(); }, fold = (on) => { expanded[id] = !on; render(); };
  seen.before = waits(); open(); seen.open = waits(); fold(true); seen.foldedUnchanged = waits();
  fold(false); change(); fold(true); typedBoxes.clear(); seen.foldedChanged = waits(); seen.drawn = !!document.querySelector(".remindform");
  chosenId = "w1"; setView("split"); await wait(50); seen.otherChosen = waits(); setView("stacked"); await wait(50);
  sessionStorage.removeItem("board-reloaded-for"); reloads = 0; checkInstalled(); await wait(2500); seen.meanwhile = reloads;
  card(id).archived = true; seen.cardGone = waits(); delete card(id).archived;
  close(); seen.closed = waits();
}
finish(out);
""")
        for name in ("reminder", "schedule"):
            self.assertEqual(result[name], {"before": False, "open": True, "foldedUnchanged": False, "foldedChanged": True, "drawn": False, "otherChosen": True, "meanwhile": 0, "cardGone": False, "closed": False}, name)

    def test_what_nobody_can_come_back_to_holds_it_no_longer(self):
        """A choice on an ask that was settled elsewhere goes. Words there stay, and are kept, but the page does not wait."""
        result = self.probe("""
document.activeElement.blur(); const ask = state.items.find(i => i.id === "a1"), waits = () => !!reloadWaitsFor();
if (sessionStorage.getItem("phase")) { finish({ first: JSON.parse(sessionStorage.getItem("phase")), kept: Object.keys(drafts).filter(key => !key.startsWith("ask:")).sort(), words: drafts.gone1.reply, waits: waits() }); return; }
drafts.a1 = { reply: "", choice: "Red", files: [] }; const out = { open: waits() };
ask.status = "closed"; out.settled = waits(); dropSettledChoices(); out.dropped = !drafts.a1; ask.status = "open";
drafts.gone1 = { reply: "Half an answer", choice: "Red", files: [] }; drafts.gone2 = { reply: "", choice: "Blue", files: [] }; drafts.a1 = { reply: "", choice: "Blue", files: [] };
out.words = (() => { const d = drafts.a1; delete drafts.a1; const w = waits(); drafts.a1 = d; return w; })();
renaming.nobody = "x"; relabeling.nobody = "x"; areaChange = { id: "nobody" }; drafts["reopen:nobody"] = { reply: "x" }; const held = drafts.a1; delete drafts.a1; out.strays = waits(); drafts.a1 = held;
delete renaming.nobody; delete relabeling.nobody; areaChange = null; delete drafts["reopen:nobody"];
sessionStorage.setItem("phase", JSON.stringify(out)); location.reload(); await wait(100000);
""")
        self.assertEqual(result["first"], {"open": True, "settled": False, "dropped": True, "words": False, "strays": False})
        self.assertEqual((result["kept"], result["words"], result["waits"]), (["a1", "gone1"], "Half an answer", True))

    def test_the_sound_is_taken_up_again_after_its_own_reload(self):
        result = self.probe("""
if (!sessionStorage.getItem("phase")) {
  sessionStorage.setItem("phase", "1"); localStorage.setItem("board-alerts", "1"); sessionStorage.setItem("board-reloaded-for", "test"); location.reload(); await wait(100000);
}
const own = !!alerts.ctx; let played = 0; alerts.ctx = { state: "suspended", currentTime: 0, createOscillator: () => { played++; throw new Error("stop"); } };
Object.defineProperty(navigator, "userActivation", { configurable: true, value: { hasBeenActive: false } }); chime(); const silent = played;
Object.defineProperty(navigator, "userActivation", { configurable: true, value: { hasBeenActive: true } }); chime(); finish({ own, silent, played });
""")
        self.assertEqual((result["own"], result["silent"], result["played"]), (True, 0, 1))

    def test_a_write_on_its_way(self):
        result = self.probe("""
const call = fetch(URL.createObjectURL(new Blob(["x"]))), during = reloadWaitsFor();
await call; const after = reloadWaitsFor(); await wait(1500); const later = reloadWaitsFor();
fetch("/api/ping").catch(() => {}); const ping = reloadWaitsFor();
finish({ during, after, later, ping });
""")
        self.assertEqual([result[k] for k in ("during", "after", "later", "ping")], ["a write", "a write", "", ""])

    def test_a_cursor_in_an_empty_box_holds_it_only_while_the_person_is_there(self):
        result = self.probe("""
byId("ask-w2").focus(); const here = reloadWaitsFor(); focusedWindow = false; const background = reloadWaitsFor();
focusedWindow = true; await wait(61000); finish({ here, background, away: reloadWaitsFor() });
""")
        self.assertEqual((result["here"], result["background"], result["away"]), ("the person who types", "", ""))

    def test_the_server_is_asked_again_before_a_reload_that_waited(self):
        result = self.probe("""
document.activeElement.blur(); newForm.hidden = false; checkInstalled(); await wait(2500);
window.board.ping = async () => { pings++; throw new Error("stopped"); }; newForm.hidden = true; const before = pings; await wait(5000);
finish({ reloads, asked: pings - before });
""")
        self.assertEqual((result["reloads"], result["asked"]), (0, 1))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class ReloadOnAServerTest(test_board.BoardTest):
    """A real board's server that is replaced by a newer one, under an open page in headless Chrome."""

    # The page says what it shows by asking for a picture, which is no call to the board's server. "Words" on the board has it
    # empty its box. The server is asked twice a second here, and every 30 seconds on a real page.
    REPORT = """<script>
const look = () => ({ version: window.board.version, card: chosenId, tab: drawnTab[chosenId], pane: byId2("splitPane").scrollTop, list: byId2("splitList").scrollTop, words: (byId2("ask-w8") || {}).value,
                      areaTab: chosenTab(), waits: reloadWaitsFor(), dot: !byId2("updateWrap").hidden, loads: Number(sessionStorage.getItem("loads")), error: state.error });
const byId2 = (id) => document.getElementById(id);
sessionStorage.setItem("loads", Number(sessionStorage.getItem("loads")) + 1);
setInterval(() => { new Image().src = "http://127.0.0.1:__PORT__/" + encodeURIComponent(JSON.stringify(look())); }, 200);
setInterval(checkInstalled, 500);
if (sessionStorage.getItem("loads") === "1") (async () => {
  const wait = (ms) => new Promise(done => setTimeout(done, ms));
  while (state.loaded < COLLECTIONS.length) await wait(50);
  document.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
  setView("split"); byId2("tab-a:docs").click(); await wait(300); byId2("row-w8").click(); await wait(300); byId2("tab-updates-w8").click(); await wait(300);
  byId2("splitPane").scrollTop = 500; byId2("splitList").scrollTop = 120;
  const box = byId2("ask-w8"); box.value = "Half typed"; box.dispatchEvent(new Event("input", { bubbles: true }));
  while (state.streams.find(s => s.id === "w1").title !== "Send it") await wait(50);
  const again = byId2("ask-w8"); again.value = ""; again.dispatchEvent(new Event("input", { bubbles: true }));
})();
</script>"""

    def test_the_page_comes_back_on_the_new_version_where_it_was(self):
        reports = []

        class Listener(BaseHTTPRequestHandler):
            def do_GET(self):
                reports.append(json.loads(unquote(self.path[1:])))
                self.send_error(404)

            def log_message(self, *args):
                pass

        listener = ThreadingHTTPServer(("127.0.0.1", 0), Listener)
        threading.Thread(target=listener.serve_forever, daemon=True).start()
        self.addCleanup(listener.server_close)
        self.addCleanup(listener.shutdown)
        servers = {}
        for version in ("0.47.0", "0.48.0"):
            servers[version] = self.skill_copy(version)
            page = servers[version].with_name("board.html")
            page.write_text(page.read_text() + self.REPORT.replace("__PORT__", str(listener.server_port)))
        old = self.start_server(server=servers["0.47.0"])
        cards = [{"op": "set", "collection": "streams", "doc_id": "w%d" % n, "data": dict(card("w%d" % n, n, "running", area="Docs"), summary="A line of text. " * 12)} for n in range(1, 31)]
        cards[7]["data"]["blocks"] = [{"t": "p", "v": "Paragraph %d. " % n * 20} for n in range(40)]
        # With an open ask the card opens on Needs you, so that Updates is a choice of the person's.
        ask = {"op": "set", "collection": "items", "doc_id": "a8", "data": {"stream": "w8", "kind": "question", "askedBy": "claude", "title": "Which?", "status": "open", "order": 1}}
        areas = {"op": "set", "collection": "meta", "doc_id": "areas", "data": {"areas": [{"id": "docs", "name": "Docs", "session": "home"}]}}
        status, answer = self.write(*cards, ask, areas)
        self.assertEqual(status, 200, answer)
        profile = tempfile.mkdtemp(prefix="board-reload-")
        chrome = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--use-mock-keychain", "--password-store=basic", "--hide-scrollbars", "--window-size=1280,900",
                                   "--remote-debugging-port=0", "--user-data-dir=" + profile, "http://127.0.0.1:%d/#key=%s" % (self.info["port"], board_door.page_key(self.info["token"]))],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, HOME=test_board.REAL_HOME))
        self.processes.append(chrome)
        last = lambda: reports[-1] if reports else {}
        self.assertTrue(test_board.wait_until(lambda: last().get("words") == "Half typed" and last().get("pane") == 500, 20), last())
        before = last()

        old.terminate()
        old.wait(10)
        self.start_server(server=servers["0.48.0"])
        # The newer server is there, and the page waits for the words: the dot says so meanwhile.
        self.assertTrue(test_board.wait_until(lambda: last().get("dot") is True and not last().get("error"), 20), last())
        time.sleep(3)
        self.assertEqual((last()["version"], last()["loads"], last()["waits"], last()["words"]), ("0.47.0", 1, "words not sent", "Half typed"))
        self.write({"op": "update", "collection": "streams", "doc_id": "w1", "data": {"title": "Send it"}})
        self.assertTrue(test_board.wait_until(lambda: last().get("version") == "0.48.0" and last().get("tab"), 20), last())
        time.sleep(3)
        after = last()
        self.assertEqual({k: after[k] for k in ("card", "tab", "pane", "list", "areaTab")}, {k: before[k] for k in ("card", "tab", "pane", "list", "areaTab")})
        self.assertEqual((before["card"], before["tab"], before["areaTab"], before["list"]), ("w8", "updates", "a:docs", 120))
        self.assertEqual((after["loads"], after["dot"], after["words"]), (2, False, ""))


if __name__ == "__main__":
    unittest.main()
