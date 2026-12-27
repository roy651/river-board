"""Tests of the one text box of a card (0.56.0): it stands at the card's foot, and beside it who gets the words. The whole page in headless
Chrome: the choices, what goes to whom, what goes along to the agent, what stays typed, and that nothing on a card lies over anything.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_one_box_0560.py
"""

import json
import unittest

import test_notes_page_0550
import test_page_0430
import test_team3_page
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame
from test_notes_page_0550 import ALICE, AT, CARA, answer, wait
from test_page_0430 import item, team_note

BOB, LONG = {"id": "bob", "name": "Bob"}, {"id": "long", "name": "Bartholomew Featherstonehaugh-Cholmondeley"}
LINE = {"id": "hub-l-w1", "stream": "w1", "item": "", "who": "team", "kind": "reply", "by": ALICE, "text": "Yes, on both.", "at": AT, "passedOn": None}


def made(id="note-n1", by=ALICE, to=(BOB,), **team):
    """A card the person made from a teammate's note, with its item."""
    note, first = team_note(id, "idle", **dict({"to": list(to), "from": by}, **team))
    first.update(reply="Taken", by=by)
    return note, first


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class BoxCase(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team
    board = test_page_0430.PageTest.board

    HELPERS = test_notes_page_0550.NotesPageTest.HELPERS + """
const bar = (id) => byId("notebar-" + id), box = (id) => byId("ask-" + id), pick = (id) => byId("to-" + id), go = (id) => byId("send-" + id);
const names = (id) => pick(id) ? [...pick(id).options].map(o => o.textContent) : null;
const choose = (id, name) => { const p = pick(id); p.value = [...p.options].find(o => o.textContent === name).value; p.dispatchEvent(new Event("change", { bubbles: true })); };
const look = (id) => [pick(id) ? pick(id).selectedOptions[0].textContent : null, go(id).textContent, box(id).placeholder, box(id).value, bar(id).classList.contains("toperson")];
const tick = (id) => bar(id).querySelector(".check input"), open = async (id) => { byId("head-" + id).click(); await wait(50); };
const sent = () => calls2.map(([name, body]) => { const { clientId, ...rest } = body; return [name, rest]; });
"""

    def look(self, fixture, script, **how):
        return self.probe(fixture, self.HELPERS + script, **how)


class ChoiceTest(BoxCase):
    def test_a_card_that_has_to_do_with_no_colleague_looks_as_before(self):
        result = self.look(self.board([card("w1", 1, "idle")]), 'await open("w1"); finish({ look: look("w1"), row: [...bar("w1").querySelector(".noterow").children].map(n => n.tagName), shown: [...bar("w1").children].filter(n => n.getClientRects().length && n.textContent).length });')
        self.assertEqual((result["look"], result["row"], result["shown"]), ([None, "Send to Claude", "Write to Claude about this stream: a question, a decision, a correction", "", False], ["TEXTAREA", "BUTTON", "SPAN"], 1))

    def test_a_card_made_from_a_note_has_one_box_for_the_agent_the_sender_and_all(self):
        note, first = made(to=(BOB, CARA))
        result = self.look(self.board([note], [first]), """
await open("note-n1"); const id = "note-n1", result = { names: names(id), first: look(id), boxes: document.querySelectorAll('.stream[data-stream="note-n1"] textarea').length };
type(box(id), "On it"); choose(id, "Alice"); result.alice = look(id); choose(id, "Alice and Cara"); result.all = look(id); choose(id, "Claude"); result.back = look(id);
choose(id, "Alice"); go(id).click(); await wait(30); result.after = look(id); type(box(id), "For both"); choose(id, "Alice and Cara"); go(id).click(); await wait(30);
choose(id, "Alice"); go(id).click(); await wait(30); result.empty = [bar(id).textContent.includes("Write the answer first"), document.activeElement.id];
byId("actions-" + id).click(); result.menu = buttons(byId("actionsmenu-" + id)); result.bar = buttons(bar(id)).filter(t => !result.menu.includes(t)); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["names"], result["boxes"]), (["Claude", "Alice", "Alice and Cara"], 1))
        self.assertEqual(result["first"], ["Claude", "Send to Claude", "Write to Claude about this stream: a question, a decision, a correction", "", False])
        self.assertEqual(result["alice"], ["Alice", "Answer Alice", "Your answer to Alice", "On it", True])
        self.assertEqual(result["all"], ["Alice and Cara", "Send to Alice and Cara", "Your note to Alice and Cara", "On it", True])
        self.assertEqual((result["back"][3:], result["after"]), (["On it", False], result["first"]))  # the choice goes back to the agent
        self.assertEqual(result["sent"], [["reply", {"card": "note-n1", "text": "On it"}], ["reply", {"card": "note-n1", "text": "For both", "all": True}]])
        self.assertEqual(result["empty"], [True, "ask-note-n1"])
        self.assertIn("Done, tell Alice...", result["menu"])
        self.assertEqual([entry for entry in result["menu"] + result["bar"] if entry in ("Reply to all", "Done...", "Send the note to Claude", "Answer")], [])

    def test_the_note_goes_along_with_a_tick_and_never_without_one(self):
        note, first = made()
        result = self.look(self.board([note], [first]), """
await open("note-n1"); const id = "note-n1", result = { line: bar(id).querySelector(".check").textContent, off: tick(id).checked };
type(box(id), "Look at the lab"); go(id).click(); await wait(30); result.plain = calls.filter(c => c[0] === "batch").length; key(box(id), "Enter"); await wait(20); result.nothing = calls2.length;
tick(id).click(); await wait(20); result.asks = box(id).placeholder; choose(id, "Alice"); result.person = !!tick(id); choose(id, "Claude"); result.kept = tick(id).checked;
key(box(id), "Enter"); await wait(30); result.after = tick(id).checked; tick(id).click(); type(box(id), "Do this"); drafts["ask:" + id].files = [{ id: "f", name: "a.txt" }]; render(); go(id).click(); await wait(30);
state.streams[0].team.passedOn = "2026-12-27T10:00:00Z"; render(); result.passed = !!tick(id); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["line"], result["off"], result["plain"], result["nothing"]), ("With Alice's noteClaude does not see it otherwise.", False, 1, 0))
        self.assertEqual((result["asks"], result["person"], result["kept"], result["after"], result["passed"]), ("What Claude should do with it (optional)", False, True, False, False))
        self.assertEqual(result["sent"], [["passOn", {"card": "note-n1", "item": "note-n1", "text": ""}], ["passOn", {"card": "note-n1", "item": "note-n1", "text": "Do this", "files": [{"id": "f", "name": "a.txt"}]}]])

    def test_an_answer_keeps_three_buttons_and_sets_the_box(self):
        result = self.look(self.board([card("w1", 1, "running")], [answer("w1", ALICE, ALICE, CARA)], talk=[LINE]), """
await open("w1"); const ask = () => byId("src-w1-ireply-n-w1"), result = { buttons: buttons(ask()).slice(-3), boxes: ask().querySelectorAll("textarea").length, names: names("w1") };
type(box("w1"), "Which version?"); button(ask(), "Write back").click(); await wait(20); result.back = look("w1"); result.focus = document.activeElement.id; result.choice = [...bar("w1").querySelectorAll('.waitchoice [type="radio"]')].map(r => r.checked);
bar("w1").querySelectorAll('.waitchoice [type="radio"]')[1].click(); await wait(20); go("w1").click(); await wait(30); result.then = [look("w1")[0], !!bar("w1").querySelector(".waitchoice")];
button(ask(), "Send to Claude").click(); await wait(20); result.aimed = [tick("w1").checked, document.activeElement.id, calls2.length]; button(ask(), "Send to Claude").click(); await wait(30);
choose("w1", "Cara"); type(box("w1"), "And you?"); go("w1").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["buttons"], result["boxes"], result["names"]), (["That is all", "Write back", "Send to Claude"], 0, ["Claude", "Alice", "Cara"]))
        self.assertEqual((result["back"], result["focus"], result["choice"]), (["Alice", "Send to Alice", "Your note to Alice", "Which version?", True], "ask-w1", [True, False]))
        self.assertEqual((result["then"], result["aimed"]), (["Claude", False], [True, "ask-w1", 1]))
        seen, base = ["hub-l-w1"], {"card": "w1", "item": "reply-n-w1"}
        self.assertEqual(result["sent"], [["writeBack", dict(base, text="Which version?", waits=False, to=["alice"], seen=seen)], ["passOn", dict(base, text="", seen=seen)],
                                          ["writeBack", dict(base, text="And you?", waits=True, to=["cara"], seen=seen)]])

    def test_whom_a_note_goes_to_stays_while_answers_come(self):
        """The person writes to both again, and one of them answers meanwhile. The words still go to both, and nobody's answer counts as read."""
        both = json.dumps(answer("w1", ALICE, ALICE, CARA))
        result = self.look(self.board([card("w1", 1, "idle")], [wait("w1", ALICE, CARA)]), """
await open("w1"); button(byId("head-w1"), "Write again").click(); await wait(20); type(box("w1"), "Did you see this?"); state.items = [""" + both + """]; render(); const result = { look: look("w1"), names: names("w1") };
go("w1").click(); await wait(30); // The exchange ends while words for them stand in the box: they go to nobody unseen.
choose("w1", "Alice"); type(box("w1"), "One more thing"); state.items[0].status = "closed"; render(); result.lost = [look("w1"), bar("w1").querySelector('[role="alert"]').textContent]; finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["look"][:2], result["names"]), (["Alice and Cara", "Send to Alice and Cara"], ["Claude", "Alice", "Cara", "Alice and Cara"]))
        self.assertEqual([body["to"] for _, body in result["sent"]], [["alice", "cara"]])
        self.assertEqual(result["lost"], [[None, "Send to Claude", "Write to Claude about this stream: a question, a decision, a correction", "One more thing", False], "What you write goes to Claude now: the exchange with Alice is over."])

    def test_what_did_not_go_out_comes_back_for_the_one_it_was_for(self):
        note, first = made()
        result = self.look(self.board([note, card("w2", 2, "idle")], [first]), """
const id = "note-n1"; await open(id); choose(id, "Alice"); type(box(id), "The token is x"); refuse = held(); go(id).click(); await wait(30); const result = { held: [look(id), bar(id).querySelector(".heldline").textContent] };
button(bar(id), "Send anyway").click(); await wait(30); result.out = look(id)[0];
choose(id, "Alice"); type(box(id), "Lost"); refuse = Object.assign(new Error("no answer"), { noAnswer: true }); go(id).click(); type(box(id), "for the agent"); await wait(30); result.apart = [look(id)[0], look(id)[3], bar(id).querySelector('[id^="notsent-"]').textContent];
keepDrafts(); const kept = JSON.parse(sessionStorage.getItem("board-drafts")).typed["ask:" + id]; result.kept = kept.notSent[0].shown.target; button(bar(id), "Send again").click(); await wait(30);
type(box(id), ""); choose(id, "Alice"); drafts["ask:" + id].files = [{ id: "f", name: "a.txt" }]; type(box(id), "See this"); go(id).click(); await wait(20); result.files = bar(id).textContent.includes("Files do not go to a teammate");
finish(Object.assign(result, { sent: calls2.map(([name, body]) => [name, body.text, body.sendAnyway || null]), presses: calls2.map(c => c[1].clientId) }));
""")
        self.assertEqual(result["held"], [["Alice", "Answer Alice", "Your answer to Alice", "The token is x", True], "Not sent: the text looks like it holds a GitHub token. Take it out, or send it as it is.Send anyway"])
        self.assertEqual((result["out"], result["apart"][:2]), ("Claude", ["Claude", "for the agent"]))
        self.assertTrue(result["apart"][2].startswith("You, not sent to AliceLost"), result["apart"])
        self.assertEqual((result["kept"], result["files"]), ({"reply": True, "name": "Alice"}, True))
        self.assertEqual(result["sent"], [["reply", "The token is x", None], ["reply", "The token is x", ["f1"]], ["reply", "Lost", None], ["reply", "Lost", None]])
        self.assertEqual((result["presses"][0] == result["presses"][1], result["presses"][2] == result["presses"][3]), (True, True))

    def test_words_typed_in_the_boxes_of_before_and_words_for_the_agent_find_the_one_box(self):
        note, first = made()
        result = self.look(self.board([note, card("w1", 1, "idle")], [first, answer("w1", ALICE, ALICE)]), """
drafts["team:note-n1"] = { reply: "Begun on the note", under: "" }; drafts["write:reply-n-w1"] = { reply: "Begun under the answer", asks: true }; await open("note-n1"); await open("w1");
const result = { note: look("note-n1").slice(0, 4), answer: look("w1").slice(0, 4) }; forAgent("note-n1", "And the door?"); render(); result.apart = [look("note-n1")[3], bar("note-n1").querySelector('[id^="notsent-"] .txt').textContent];
button(bar("note-n1"), "Send again").click(); await wait(30); result.went = calls.filter(c => c[0] === "batch").map(c => c[1][0].data.reply); finish(result);
""")
        self.assertEqual((result["note"], result["answer"]), (["Alice", "Answer Alice", "Your answer to Alice", "Begun on the note"], ["Alice", "Send to Alice", "Your note to Alice", "Begun under the answer"]))
        self.assertEqual((result["apart"], result["went"]), (["Begun on the note", "And the door?"], ["And the door?"]))  # a colleague never gets what was meant for the agent

    def test_done_tells_the_sender_from_a_form_of_the_menu(self):
        note, first = made()
        fyi, second = made("note-n2", fyi=True)
        result = self.look(self.board([note, fyi], [first, second]), """
const id = "note-n1"; await open(id); choose(id, "Alice"); type(box(id), "It is out"); byId("actions-" + id).click(); button(byId("actionsmenu-" + id), "Done, tell Alice...").click(); await wait(30);
const result = { form: [byId("panel-" + id).contains(byId("tell-" + id)), byId("telltext-" + id).value, document.activeElement.id] }; button(byId("tell-" + id), "Send and done").click(); await wait(30); result.after = [!!byId("tell-" + id), look(id)[3]];
await open("note-n2"); result.fyi = names("note-n2"); byId("actions-note-n2").click(); button(byId("actionsmenu-note-n2"), "Got it").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["form"], result["after"]), ([True, "It is out", "telltext-note-n1"], [False, ""]))
        self.assertEqual((result["fyi"], result["sent"]), (["Claude", "Alice"], [["done", {"card": "note-n1", "text": "It is out", "tell": True}], ["done", {"card": "note-n2"}]]))


class OverlapTest(BoxCase):
    """No button and no box of a card lies over another, at each width, in both views, with long names, at 150 %, and in a low window."""

    MEASURE = """
const controls = (root) => [...root.querySelectorAll("button, textarea, select, input")].filter(e => e.getClientRects().length && !e.closest("[hidden]") && getComputedStyle(e).visibility !== "hidden");
const bars = ".notebar, .stream-head.stick, .tabs.stick";  // what stands still while the card is scrolled under it is one thing for itself
const over = (id) => {
  const all = controls(document.querySelector('.stream[data-stream="' + id + '"]')), found = [];
  all.forEach((a, n) => all.slice(n + 1).forEach(b => {
    if (a.contains(b) || b.contains(a) || a.closest(bars) !== b.closest(bars)) return;
    const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
    if (Math.min(p.right, q.right) - Math.max(p.left, q.left) > 2 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 2) found.push([a, b].map(e => e.id || e.textContent.slice(0, 20)).join(" | "));
  }));
  const edge = document.querySelector('.stream[data-stream="' + id + '"]').getBoundingClientRect().right;
  for (const e of controls(bar(id))) if (e.getBoundingClientRect().right > edge + 1) found.push("beyond the edge: " + (e.id || e.textContent));
  return found;
};
"""

    def cards(self):
        note, first = made(by=LONG, to=(BOB, CARA))
        incoming, second = team_note("note-n5", to=[BOB, CARA], **{"from": LONG})
        quiet = wait("w2", ALICE, CARA, status="open", title="No reply so far from Alice and Cara", note={"quiet": True})
        streams = [note, card("w1", 1, "running", summary="Words. " * 30), card("w2", 2, "idle"), incoming, card("w3", 3, "you")]
        own = item("q", "w3", kind="decision", title="Which one?", options=["The first one", "The second one", "Neither"], recommend="The first one")
        return streams, [first, answer("w1", LONG, LONG, CARA), quiet, second, own]

    def measure(self, width, height, view, size, theme):
        streams, items = self.cards()
        script = self.HELPERS + self.MEASURE + """
document.documentElement.dataset.theme = "%s"; applySize(%d); setView("%s"); const result = {};
for (const s of state.streams.slice()) {
  if (splitShown()) selectCard(s.id); else { for (const other of state.streams) expanded[other.id] = other.id === s.id; render(); }
  await wait(60); result[s.id] = over(s.id);
  if (!pick(s.id)) continue;
  for (const option of [...pick(s.id).options].map(o => o.textContent)) { choose(s.id, option); type(box(s.id), "Words that are not sent yet"); render(); await wait(40); result[s.id + " to " + option] = over(s.id); }
}
result.wide = document.documentElement.scrollWidth - innerWidth > 1 ? ["the page is wider than the window"] : []; finish(result);
""" % (theme, size, view)
        # The frame of the probe is 800 px high. A low window is one for the media queries too.
        found = probe_in_frame(self, width, self.board(streams, items), script.replace('setView("', 'parent.document.getElementById("frame").height = %d; await wait(50); setView("' % height, 1), ["--virtual-time-budget=60000"])
        found.pop("calls")
        lies = {name: over for name, over in found.items() if over}
        self.assertTrue(lies or len(found) > 12, found)  # with each choice, not only each card
        return lies

    def test_nothing_lies_over_anything(self):
        for width, height, view, size, theme in ((1280, 900, "stacked", 100, "light"), (1280, 600, "split", 100, "dark"), (1280, 900, "split", 150, "light"), (900, 900, "split", 100, "light"), (900, 600, "split", 100, "dark"),
                                                 (900, 900, "stacked", 150, "dark"), (400, 900, "stacked", 100, "light"), (400, 600, "stacked", 150, "dark")):
            with self.subTest(width=width, height=height, view=view, size=size):
                self.assertEqual(self.measure(width, height, view, size, theme), {})


if __name__ == "__main__":
    unittest.main()
