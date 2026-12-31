"""Tests of the small defects river-board 0.44.0 fixes on the page and in board.py: an answered card keeps its place, when
a reply counts as read, a new card in sight, the lock at a title's end, a blocked card's row, the New work stream form over a reload, and Insights
without a finished card. (The phone page's is in test_mirror.py.) The page parts run in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_defects_0440.py
"""

import json
import unittest

import test_team3_page
from test_areas_0410 import LAB, OPS
from test_board import CHROME, PAGE
from test_layout_0380 import card, probe_in_frame
import board


def ask(id, stream, **extra):
    return dict({"id": id, "stream": stream, "kind": "decision", "askedBy": "claude", "title": "Ask " + id, "status": "open", "order": 1, "n": 1}, **extra)


REPLIED = "2026-12-22T10:00:05.900Z"
# What a session, or an older one, can have stamped, and whether the reply is still unread then.
STAMPS = {"2026-12-22T10:00:05Z": True, "2026-12-22T10:00:05.899Z": True, REPLIED: False, "2026-12-22T10:00:06Z": False}


class SeenTest(unittest.TestCase):
    def test_a_reply_changed_within_its_second_is_new_again(self):
        self.assertEqual({seen: board.unseen({"status": "answered", "repliedAt": REPLIED, "seenAt": seen}) for seen in STAMPS}, STAMPS)

    def test_every_skill_stamps_the_time_of_the_reply(self):
        for path in ("skills/board/SKILL.md", "codex/skills/river-board/SKILL.md", "bob/skills/board/SKILL.md"):
            text = " ".join((PAGE.parents[2] / path).read_text().split())
            self.assertIn("first stamp `seenAt` with the reply's own `repliedAt`", text, path)
            self.assertNotIn("`seenAt` with the current UTC time", text, path)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class DefectPageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team

    def board(self, streams, items=(), **more):
        return dict({"docs": {"streams": list(streams), "items": list(items), "meta": more.pop("meta", [])}, "listening": {"sessions": ["home"], "home": "home"}}, **more)

    def test_the_page_reads_a_seen_time_as_board_py_does(self):
        result = self.probe(self.board([card("w1", 1, "idle")]), "finish({ unread: " + json.dumps(list(STAMPS)) + ".map(seenAt => unseen({ status: 'answered', repliedAt: '" + REPLIED + "', seenAt })) });")
        self.assertEqual(result["unread"], list(STAMPS.values()))

    def test_an_answered_card_keeps_its_place_and_the_band_counts_the_others(self):
        cards = [dict(card("w" + str(n), n, "you"), updatedAt="2026-12-0" + str(5 - n) + "T10:00:00Z", readAt="2026-12-05T10:00:00Z") for n in (1, 2, 3)]
        result = self.probe(self.board(cards, [ask("a" + str(n), "w" + str(n)) for n in (1, 2, 3)]), """
const look = () => ({ order: shown(), band: byId("band-you").querySelector(".bandcount").textContent, full: byId("band-you").getAttribute("aria-label"), chip: byId("needChip").textContent });
const before = look();
Object.assign(state.items.find(i => i.id === "a1"), { status: "answered", choice: "Yes", repliedAt: "2026-12-06T10:00:00.500Z" }); render();
const sent = look();
Object.assign(state.items.find(i => i.id === "a1"), { status: "closed" }); render();
finish({ before, sent, after: look() });""")
        self.assertEqual(result["before"], {"order": ["w1", "w2", "w3"], "band": "3", "full": "Needs you, 3 cards", "chip": "3 need you"})
        self.assertEqual(result["sent"], {"order": ["w1", "w2", "w3"], "band": "3", "full": "Needs you, 3 cards, 1 of them answered", "chip": "2 need you"})
        self.assertEqual(result["after"]["order"], ["w2", "w3", "w1"])

    def test_no_button_of_a_title_wraps_alone(self):
        look = """
const lines = {}; expanded.w1 = expanded.w2 = true; render();  // a closed card's title is one line and wraps nowhere
for (let width = 380; width <= 460; width += 4) {
  byId("frameWidth") || document.body.append(Object.assign(document.createElement("style"), { id: "frameWidth" }));
  byId("frameWidth").textContent = "#streams { max-width: " + width + "px; }"; await wait(10);
  for (const id of ["w1", "w2"]) {
    const lock = byId("lock-" + id).getBoundingClientRect(), text = document.createRange(), tail = byId("lock-" + id).parentElement;
    text.selectNodeContents(tail.firstChild); const word = [...text.getClientRects()].pop();
    if (Math.abs((lock.top + lock.bottom) / 2 - (word.top + word.bottom) / 2) > 8) lines[id + " " + width] = [lock.top, word.top];
  }
}
finish({ lines, titles: ["w1", "w2"].map(id => byId("head-" + id).querySelector(".stream-title").textContent) });"""
        titles = ["Make the release notes shorter for the team page", "W 12 the canary gate and its veto over all of the cards of the nightly"]
        fixture = self.board([dict(card("w1", 1, "you"), title=titles[0]), dict(card("w2", 2, "idle"), title=titles[1])], team=self.team())
        result = probe_in_frame(self, 480, fixture, look, ["--virtual-time-budget=20000"])
        self.assertEqual(result["lines"], {})
        self.assertEqual([title.endswith(wanted) for title, wanted in zip(result["titles"], titles)], [True, True], result["titles"])

    def test_the_row_of_a_blocked_card_says_whom_it_waits_on(self):
        note = dict(card("w1", 1, "blocked", blocked="Avery's answer to the note", next="Write the summary"), team={"noteId": "n1", "role": "sender", "to": [{"id": "alice", "name": "Alice"}]})
        rows = self.probe(self.board([note, card("w2", 2, "blocked", blocked="Iris", next="Ship it"), card("w3", 3, "idle", next="Go on")], team=self.team()), """
byId("viewToggle").click(); await wait(100);
finish({ rows: ["w1", "w2", "w3"].map(id => byId("row-" + id).title.split("\\n").pop()) });""")["rows"]
        self.assertEqual(rows, ["Avery's answer to the note", "Blocked. Iris.", "Go on"])

    def test_the_new_card_form_keeps_what_was_typed_over_a_reload(self):
        fixture = self.board([card("w1", 1, "idle")], meta=[{"id": "areas", "areas": [LAB, OPS]}], team=self.team())
        result = self.probe(fixture, """
const look = () => ({ open: !newForm.hidden, title: byId("nsTitle").value, text: byId("nsText").value, area: byId("nsArea").value, repeat: byId("nsRepeat").checked,
  attention: (byId("nsAttention") || {}).value, every: (byId("sched-every-new") || {}).value, locked: byId("nsPrivate").checked, files: newStreamDraft.files.map(f => f.name) });
if (sessionStorage.getItem("phase") === "sent") finish(Object.assign(JSON.parse(sessionStorage.getItem("result")), { afterSend: look() }));
else if (sessionStorage.getItem("phase")) {
  const typed = JSON.parse(sessionStorage.getItem("phase")), reloaded = look();
  type(byId("nsText"), "All of it"); byId("nsSend").click(); await wait(100);
  sessionStorage.setItem("result", JSON.stringify({ typed, reloaded })); sessionStorage.setItem("phase", "sent"); location.reload(); await wait(100000);
} else {
  byId("newStream").click(); byId("addCard").click();
  type(byId("nsTitle"), "Nightly check"); type(byId("nsText"), "Half ty");
  byId("nsArea").value = "a:""" + OPS["id"] + """"; byId("nsArea").dispatchEvent(new Event("change", { bubbles: true }));
  byId("nsRepeat").click(); type(byId("nsAttention"), "a new failure");
  byId("sched-every-new").value = "weekly"; byId("sched-every-new").dispatchEvent(new Event("change", { bubbles: true }));
  byId("nsPrivate").click(); newStreamDraft.files = [{ id: "f1", name: "a.txt", type: "text/plain", size: 3 }];
  sessionStorage.setItem("phase", JSON.stringify(look())); location.reload(); await wait(100000);
}""")
        self.assertEqual(result["typed"], {"open": True, "title": "Nightly check", "text": "Half ty", "area": "a:" + OPS["id"], "repeat": True, "attention": "a new failure", "every": "weekly", "locked": True, "files": ["a.txt"]})
        self.assertEqual(result["reloaded"], result["typed"])
        self.assertEqual({key: result["afterSend"][key] for key in ("open", "title", "text", "repeat", "files")}, {"open": False, "title": "", "text": "", "repeat": False, "files": []})

    KEPT = """
sessionStorage.setItem("board-drafts", JSON.stringify({ typed: {}, notes: {}, editing: [], form: { boxes: { nsTitle: "Mine", nsText: "Only mine", nsArea: "%s" }, open: true, files: [], repeat: null, private: %s } }));
"""

    def test_a_card_ticked_private_before_a_reload_never_goes_out_as_shared(self):
        """At each moment after the reload: before the team is known, once it is, and over a second reload."""
        fixture = self.board([card("w1", 1, "idle")], meta=[{"id": "areas", "areas": [LAB, OPS]}], team=self.team())
        result = self.probe(fixture, self.KEPT % ("a:" + OPS["id"], "true") + """
const read = () => ({ private: newStreamPrivacy().private, area: newStreamPlace().area, kept: newFormKept().private, box: newFormKept().boxes.nsArea });
const known = team; team = null; for (const id of ["nsPrivate", "nsArea"]) { delete byId(id).dataset.start; delete byId(id).dataset.names; } byId("nsPrivateRow").hidden = true; byId("nsArea").replaceChildren();
readDrafts(); const before = read();
drawPrivateChoice(); const unknown = read();              // drawn while the page knows no team yet
team = known; render(); const after = Object.assign(read(), { ticked: byId("nsPrivate").checked, shown: byId("nsArea").value });
byId("nsPrivate").checked = false; readDrafts(); render(); const again = byId("nsPrivate").checked;  // nothing but the kept tick changed: the box is drawn all the same
byId("nsPrivate").click(); const off = read().private;     // the person's own click counts from then on
byId("nsPrivate").click(); byId("nsSend").click(); await wait(100);
byId("nsTitle").value = "Next"; byId("nsText").value = "Another"; byId("newForm").hidden = false; render(); byId("nsSend").click(); await wait(100);
finish({ before, unknown, after, again, off: off === undefined ? "as the team" : off });""")
        want = {"private": True, "area": OPS["name"], "kept": True, "box": "a:" + OPS["id"]}
        self.assertEqual((result["before"], result["unknown"]), (want, want))
        self.assertEqual(result["after"], dict(want, ticked=True, shown="a:" + OPS["id"]))
        self.assertEqual((result["again"], result["off"]), (True, "as the team"))
        made = [write["data"] for name, writes in result["calls"] if name == "batch" for write in writes if write["collection"] == "streams"]
        self.assertEqual([(one["title"], one.get("private")) for one in made], [("Mine", True), ("Next", None)])  # and not on the next card

    def test_a_kept_area_that_is_gone_is_not_sent_elsewhere_without_a_word(self):
        fixture = self.board([card("w1", 1, "idle")], meta=[{"id": "areas", "areas": [LAB]}])
        result = self.probe(fixture, self.KEPT % ("a:gone", "null") + """
readDrafts(); render(); byId("nsSend").click(); await wait(50);
const said = byId("nsFiles").textContent, first = calls.filter(c => c[0] === "batch").length;
byId("nsSend").click(); await wait(100); finish({ said, first, then: calls.filter(c => c[0] === "batch").length > 0 });""")
        self.assertEqual((result["said"], result["first"], result["then"]), ("The board you chose is gone. Look at the board, then send again.", 0, True))

    def test_a_new_card_is_in_sight_in_the_idle_group(self):
        fixture = dict(self.board([card("w1", 1, "running"), card("w2", 2, "idle")]), folds="default")
        look = "const folded = () => byId('group-idle').className.includes('folded');"
        result = self.probe(fixture, look + """
const before = folded(); byId("newStream").click(); byId("addCard").click(); type(byId("nsTitle"), "First"); type(byId("nsText"), "Do it"); byId("nsSend").click(); await wait(100); render();
const made = folded(); byId("band-idle").click(); finish({ before, made, after: folded() });""")
        self.assertEqual((result["before"], result["made"], result["after"]), (True, False, True))
        alone = dict(self.board([card("w2", 2, "idle")]), folds="default")
        result = self.probe(alone, look + """
const before = folded(); byId("band-idle").click(); const byHand = folded(); byId("band-idle").click(); const again = folded();
state.streams.push(Object.assign({}, state.streams[0], { id: "w9", no: 9, state: "running" })); foldedStates.add("idle"); render(); finish({ before, byHand, again, beside: folded() });""")
        self.assertEqual((result["before"], result["byHand"], result["again"], result["beside"]), (False, True, False, True))

    def test_insights_without_a_finished_card(self):
        look = "finish({ first: insightsTables({ team: %s, weeks: [] })[2].textContent.split('. ')[0] });"
        self.assertEqual(self.probe(self.board([]), look % "{}")["first"], "No card finished yet")
        self.assertEqual(self.probe(self.board([]), look % "{ medianDaysToDone: 0 }")["first"], "Median days to done 0")


if __name__ == "__main__":
    unittest.main()
