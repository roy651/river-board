"""Tests of the send button with who gets the words inside it (0.57.0): "Send to [Claude]". The outer part sends, the inner one opens the list, and
a note to anybody on the team starts at a card's box. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_send_button_0570.py
"""

import json
import unittest

from test_board import CHROME
from test_layout_0380 import card, probe_in_frame
from test_notes_page_0550 import ALICE, CARA, answer, wait
from test_one_box_0560 import BOB, BoxCase, OverlapTest, made
from test_page_0430 import NOTE, item

DORA, ELI, FINN, GINA = {"id": "dora", "name": "Dora"}, {"id": "eli", "name": "Eli"}, {"id": "finn", "name": "Finn"}, {"id": "gina", "name": "Gina"}


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class ButtonCase(BoxCase):
    HELPERS = BoxCase.HELPERS + """
const rows = (key) => { if (!byId("tolist-" + key)) byId("to-" + key).click(); return [...byId("tolist-" + key).children].map(e => e.className === "pickline" ? "--" : e.textContent); };
const isOpen = () => !!document.querySelector("#pickRoot .picklist"), said = () => [...bar("w1").querySelectorAll(".wait, .notechanged")].map(e => e.textContent);
"""

    def bigger(self, fixture, *people):
        fixture["team"]["members"] += [dict(one, presence="online", timeZone="UTC", cards=0, asks=0) for one in people]
        return fixture


class TwoPartsTest(ButtonCase):
    def test_the_outer_part_sends_and_the_inner_one_opens_the_list(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); const outer = () => go("w1"), inner = () => pick("w1"), sends = () => calls.filter(c => c[0] === "batch").length, result = { said: [outer().textContent, outer().getAttribute("aria-label"), inner().textContent, inner().getAttribute("aria-label")] };
result.apart = [outer().contains(inner()), inner().contains(outer()), outer().nextElementSibling === inner(), outer().tagName + inner().tagName];
type(box("w1"), "Look at the lab"); inner().click(); await wait(20); result.inner = [sends(), isOpen(), inner().getAttribute("aria-expanded"), box("w1").value]; inner().click(); result.again = [isOpen(), inner().getAttribute("aria-expanded"), document.activeElement === inner()];
outer().click(); await wait(20); result.outer = [sends(), isOpen(), box("w1").value];
// The frame around the inner button belongs to the outer one.
type(box("w1"), "And the shop"); const r = outer().parentElement.getBoundingClientRect(), i = inner().getBoundingClientRect(), hit = document.elementFromPoint(i.left + i.width / 2, r.top + 1.5); hit.click(); await wait(20); result.frame = [sends(), isOpen()];
key(box("w1"), "Enter"); type(box("w1"), "With Enter"); key(box("w1"), "Enter"); await wait(20); result.enter = [sends(), isOpen()]; finish(result);
""")
        self.assertEqual((result["said"], result["apart"]), (["Send to", "Send to Claude", "Claude", "Who gets it: Claude"], [False, False, True, "BUTTONBUTTON"]))
        self.assertEqual((result["inner"], result["again"]), ([0, True, "true", "Look at the lab"], [False, "false", True]))
        self.assertEqual((result["outer"], result["frame"], result["enter"]), ([1, False, ""], [2, False], [3, False]))

    def test_both_parts_are_large_enough_for_a_finger(self):
        script = self.HELPERS + 'await open("w1"); const high = [go("w1"), pick("w1")].map(e => e.getBoundingClientRect().height); list("w1"); finish({ high: high.concat(list("w1").map(e => e.getBoundingClientRect().height)), wide: pick("w1").getBoundingClientRect().width });'
        for width, least in ((1280, 32), (390, 40)):
            with self.subTest(width=width):
                result = probe_in_frame(self, width, self.board([card("w1", 1, "idle")]), script, ["--virtual-time-budget=20000"])
                self.assertGreaterEqual(min(result["high"]), least)
                self.assertGreaterEqual(result["wide"], 44)

    def test_the_line_after_a_send_does_not_lie_over_the_button(self):
        script = self.HELPERS + """
parent.document.getElementById("frame").height = 700; await wait(50); setView("split"); selectCard("w1"); await wait(50); choose("w1", "Alice"); type(box("w1"), "Is it ready?"); go("w1").click(); await wait(60);
const note = byId("movedNote").getBoundingClientRect(), own = bar("w1").getBoundingClientRect(); finish({ shown: !byId("movedNote").hidden, inside: note.top > 0, apart: note.bottom <= own.top || note.top >= own.bottom });
"""
        result = probe_in_frame(self, 1280, self.board([card("w1", 1, "idle", blocks=[{"t": "p", "v": "Words. " * 900}])]), script, ["--virtual-time-budget=20000"])
        self.assertEqual([result[key] for key in ("shown", "inside", "apart")], [True, True, True])

    def test_the_plain_button_stays_where_there_is_nobody_to_choose(self):
        alone = self.board([card("w1", 1, "idle")])
        alone["team"]["members"] = [m for m in alone["team"]["members"] if m["id"] == "bob"]
        none = dict(self.board([card("w1", 1, "idle")]), team={"link": {"state": "not joined"}, "members": []})
        for name, fixture in (("alone on the team", alone), ("no team", none)):
            with self.subTest(name):
                result = self.look(fixture, 'await open("w1"); finish({ look: look("w1").slice(0, 2), framed: bar("w1").querySelectorAll(".sendinto").length });')
                self.assertEqual((result["look"], result["framed"]), ([None, "Send to Claude"], 0))


class ListTest(ButtonCase):
    def test_it_holds_the_agent_the_cards_people_the_others_and_everyone(self):
        """Nobody on the card, a wait for one, a wait for two, and a card made from a note: its people come first, then a line."""
        note, first = made(to=(BOB, CARA))
        cards = [card("w1", 1, "idle"), card("w2", 2, "idle"), card("w3", 3, "idle"), note]
        fixture = self.bigger(self.board(cards, [wait("w2", CARA), wait("w3", ALICE, CARA), first]), DORA)
        result = self.look(fixture, """
const result = {}; for (const s of state.streams) { expanded[s.id] = true; render(); result[s.id] = rows(s.id); } finish(result);
""")
        self.assertEqual(result["w1"], ["Claude", "--", "Alice", "Cara", "Dora", "Everyone", "Several people..."])
        self.assertEqual(result["w2"], ["Claude", "Cara", "--", "Alice", "Dora", "Everyone", "Several people..."])
        self.assertEqual(result["w3"], ["Claude", "Alice", "Cara", "Alice and Cara", "--", "Dora", "Everyone", "Several people..."])
        self.assertEqual(result["note-n1"], ["Claude", "Alice", "Cara", "Alice and Cara", "--", "Dora", "Everyone", "Several people..."])

    def test_people_of_two_exchanges_can_be_written_to_together(self):
        second = dict(wait("w1", CARA), id="reply-n-w1b", title="The other")
        result = self.look(self.bigger(self.board([card("w1", 1, "idle")], [wait("w1", ALICE), second]), DORA), """
await open("w1"); const result = { rows: rows("w1") }; choose("w1", "Alice and Cara"); type(box("w1"), "For you two"); go("w1").click(); await wait(30); choose("w1", "Alice"); type(box("w1"), "Only you"); go("w1").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual(result["rows"][:5], ["Claude", "Alice", "Cara", "Alice and Cara", "--"])
        self.assertEqual([(name, body["to"]) for name, body in result["sent"]], [("send", ["alice", "cara"]), ("writeBack", ["alice"])])

    def test_it_closes_with_escape_a_press_elsewhere_and_a_choice(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); const result = {}, at = () => document.activeElement.id; list("w1"); result.focus = at(); key(document.activeElement, "ArrowDown"); result.down = at(); key(document.activeElement, "Escape"); result.escape = [isOpen(), at()];
list("w1"); byId("head-w1").parentElement.click(); result.elsewhere = isOpen(); list("w1"); choose("w1", "Cara"); result.choice = [isOpen(), at(), look("w1")[0]];
list("w1"); result.chosen = at(); const tab = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true }); document.activeElement.dispatchEvent(tab); result.tab = [isOpen(), at(), tab.defaultPrevented];
list("w1"); byId("actions-w1").click(); result.menu = isOpen(); list("w1"); render(); result.drawn = [isOpen(), at()]; state.streams = []; render(); result.gone = isOpen(); finish(result);
""")
        self.assertEqual((result["focus"], result["down"], result["escape"]), ("tochoice-0-w1", "tochoice-1-w1", [False, "to-w1"]))
        self.assertEqual((result["elsewhere"], result["choice"], result["chosen"], result["tab"]), (False, [False, "to-w1", "Cara"], "tochoice-2-w1", [False, "to-w1", False]))
        self.assertEqual((result["menu"], result["drawn"], result["gone"]), (False, [True, "tochoice-2-w1"], False))

    def test_it_opens_above_the_button_and_below_it_where_there_is_more_room(self):
        script = self.HELPERS + OverlapTest.MEASURE + """
await open("w1"); if (%s) { byId("tab-talk-w1").click(); await wait(50); } const at = (e) => e.getBoundingClientRect(); window.scrollBy(0, at(document.querySelector('.stream[data-stream="w1"]')).bottom - %s); await drawn(); list("w1"); const all = at(byId("tolist-w1")), button = at(go("w1").parentElement);
const result = { above: all.bottom <= button.top, below: all.top >= button.bottom, gap: Math.min(Math.abs(button.top - all.bottom), Math.abs(all.top - button.bottom)) }; window.scrollBy(0, 5); await drawn(); const now = at(byId("tolist-w1")); result.follows = Math.abs((now.top - at(go("w1").parentElement).top) - (all.top - button.top)) < 1; finish(result);
"""
        streams = [card("w1", 1, "idle", blocks=[{"t": "p", "v": "Words. " * 900}])] + [card("w" + str(n), n, "idle") for n in range(2, 30)]
        for name, chat, foot, side in (("at the foot", "false", "innerHeight", "above"), ("near the top", "false", "200", "below"), ("on the Chat tab", "true", "300", "below")):
            with self.subTest(name):
                result = probe_in_frame(self, 1280, self.board(streams), script % (chat, foot), ["--virtual-time-budget=20000"])
                self.assertEqual((result["above"], result["below"], result["follows"]), (side == "above", side == "below", True))
                self.assertLess(result["gap"], 8)

    def test_a_long_list_stays_in_a_low_window_and_scrolls(self):
        many = [{"id": "p" + str(n), "name": "Person number " + str(n)} for n in range(40)]
        script = self.HELPERS + OverlapTest.MEASURE + """
parent.document.getElementById("frame").height = 420; await wait(50); setView("%s"); if (splitShown()) selectCard("w1"); else await open("w1"); await wait(50); bring(pick("w1")); await drawn();
const before = whereAll(); list("w1"); await drawn(); const l = byId("tolist-w1"), result = { wrong: cut("w1").concat(moved(before)), scrolls: l.scrollHeight > l.clientHeight }; l.scrollTop = 200; await wait(30); result.kept = [isOpen(), l.scrollTop]; finish(result);
"""
        for view, width in (("stacked", 390), ("split", 1280)):
            with self.subTest(view):
                result = probe_in_frame(self, width, self.bigger(self.board([card("w1", 1, "idle")]), *many), script % view, ["--virtual-time-budget=20000"])
                self.assertEqual((result["wrong"], result["scrolls"], result["kept"]), ([], True, [True, 200]))


class NewNoteTest(ButtonCase):
    def test_a_person_of_no_exchange_gets_a_new_note_from_the_card(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); type(box("w1"), "Is it ready?"); choose("w1", "Alice"); const picks = () => [...bar("w1").querySelectorAll('.waitchoice [type="radio"]')], result = { look: look("w1"), choice: [picks().map(p => p.checked), bar("w1").querySelector(".waitchoice").compareDocumentPosition(box("w1")) & 4] };
go("w1").click(); await wait(30); result.after = [look("w1")[0], byId("movedText").textContent.replace(/ at .*?,/, ",")]; choose("w1", "Everyone"); type(box("w1"), "It is out"); result.everyone = picks().map(p => p.checked); go("w1").click(); await wait(30); result.told = byId("movedText").textContent.replace(/ at .*/, "");
finish(Object.assign(result, { sent: sent(), agent: calls.filter(c => c[0] === "batch").length }));
""")
        self.assertEqual(result["look"], ["Alice", "Send to Alice", "Your note to Alice", "Is it ready?", True])
        self.assertEqual((result["choice"], result["after"][0], result["agent"]), ([[True, False], 4], "Claude", 0))
        self.assertIn("Sent to Alice", result["after"][1])
        self.assertEqual((result["told"], result["everyone"]), ("Sent to everyone", [False, True]))  # a wait for all of a team is seldom meant
        self.assertEqual(result["sent"], [["send", {"card": "w1", "to": ["alice"], "text": "Is it ready?", "first": True, "fyi": False, "track": True, "expects": "answer"}], ["send", {"card": "w1", "to": ["alice", "cara"], "text": "It is out", "first": True, "fyi": True, "track": False}]])

    def test_several_people_are_ticked_in_the_list(self):
        fixture = self.bigger(self.board([card("w1", 1, "idle")], [wait("w1", ALICE)]), DORA, ELI, FINN, GINA)
        result = self.look(fixture, """
await open("w1"); type(box("w1"), "Who is in?"); const several = () => list("w1").find(b => b.textContent === "Several people...").click(), ticks = () => [...byId("tolist-w1").querySelectorAll("input")], take = () => byId("totake-w1");
several(); const result = { rows: [...byId("tolist-w1").querySelectorAll(".check")].map(e => e.textContent), none: take().disabled, focus: document.activeElement.id, role: byId("tolist-w1").getAttribute("role") };
ticks()[1].click(); ticks()[3].click(); result.open = [isOpen(), take().disabled, look("w1")[0]]; key(ticks()[3], "Escape"); result.escaped = [isOpen(), look("w1")[0]];
several(); ticks()[1].click(); ticks()[3].click(); take().click(); result.two = [isOpen(), ...look("w1")]; result.shown = rows("w1").filter(t => t.includes(" and ")); pick("w1").click(); several(); result.again = ticks().map(t => t.checked);
for (const n of [0, 2, 4]) ticks()[n].click(); take().click(); result.five = look("w1")[0]; several(); for (const t of ticks().slice(1)) if (t.checked) t.click(); take().click(); result.one = [look("w1")[0], drafts["ask:w1"].whom]; several(); for (const n of [0, 1, 3]) ticks()[n].click(); take().click(); go("w1").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        self.assertEqual((result["rows"], result["none"], result["focus"], result["role"]), (["Alice", "Cara", "Dora", "Eli", "Finn", "Gina"], True, "totick-0-w1", "group"))
        self.assertEqual((result["open"], result["escaped"]), ([True, False, "Claude"], [False, "Claude"]))
        self.assertEqual((result["two"], result["shown"]), ([False, "Cara and Eli", "Send to Cara and Eli", "Your note to Cara and Eli", "Who is in?", True], ["Cara and Eli"]))
        self.assertEqual((result["again"], result["five"]), ([False, True, False, True, False, False], "5 people"))
        self.assertEqual(result["one"], ["Alice", "write:reply-n-w1:alice"])  # whoever is in an exchange here is written to in it
        self.assertEqual([(name, body["to"]) for name, body in result["sent"]], [("send", ["cara", "eli"])])

    def test_a_refused_new_note_comes_back_for_its_people(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); choose("w1", "Everyone"); type(box("w1"), "The token is x"); refuse = held(); go("w1").click(); await wait(30); const result = { held: look("w1").slice(0, 4) }; button(bar("w1"), "Send anyway").click(); await wait(30);
choose("w1", "Cara"); type(box("w1"), "Lost"); refuse = Object.assign(new Error("no answer"), { noAnswer: true }); go("w1").click(); type(box("w1"), "for the agent"); await wait(30); result.apart = [look("w1")[0], look("w1")[3], bar("w1").querySelector('[id^="notsent-"]').textContent];
keepDrafts(); for (const key of Object.keys(drafts)) delete drafts[key]; readDrafts(); render(); button(bar("w1"), "Send again").click(); await wait(30); result.after = look("w1")[3]; finish(Object.assign(result, { sent: calls2.map(([name, body]) => [name, body.to, body.text, body.sendAnyway || null]), presses: calls2.map(c => c[1].clientId) }));
""")
        self.assertEqual(result["held"], ["Everyone", "Send to everyone", "Your note to everyone", "The token is x"])
        self.assertEqual((result["apart"][:2], result["after"]), (["Claude", "for the agent"], "for the agent"))
        self.assertTrue(result["apart"][2].startswith("You, not sent to CaraLost"), result["apart"])
        self.assertEqual(result["sent"], [["send", ["alice", "cara"], "The token is x", None], ["send", ["alice", "cara"], "The token is x", ["f1"]], ["send", ["cara"], "Lost", None], ["send", ["cara"], "Lost", None]])
        self.assertEqual((result["presses"][0] == result["presses"][1], result["presses"][2] == result["presses"][3]), (True, True))

    def test_words_wait_when_the_person_leaves_the_team_and_in_another_team(self):
        """An id of the next team can be somebody else's, so a choice holds in the team it was made in only."""
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); choose("w1", "Alice"); type(box("w1"), "for Alice only"); const result = { chosen: look("w1").slice(0, 2) }, members = team.members, link = team.link;
team = Object.assign({}, team, { members: members.filter(m => m.id !== "alice") }); render(); key(box("w1"), "Enter"); go("w1").click(); await wait(20); result.left = [look("w1")[0], look("w1")[3], go("w1").disabled, said()];
team = { ...team, members, link: { ...link, key: "team-b", memberId: "bob" } }; teamChanged(team.link); render(); key(box("w1"), "Enter"); await wait(20); result.moved = [look("w1")[0], go("w1").disabled, said(), calls2.length + calls.filter(c => c[0] === "batch").length];
choose("w1", "Alice"); go("w1").click(); await wait(30); result.sent = sent(); choose("w1", "Cara"); team = { ...team, link: { ...link, key: "team-c" } }; teamChanged(team.link); render(); result.empty = look("w1")[0]; finish(result);
""")
        self.assertEqual((result["chosen"], result["left"]), (["Alice", "Send to Alice"], ["Alice", "for Alice only", True, ["Not on the team any more: Alice. Your words are kept. Choose who gets them."]]))
        self.assertEqual(result["moved"], ["Alice", True, ["These words were for Alice in another team. Your words are kept. Choose who gets them."], 0])
        self.assertEqual((result["sent"][0][1]["inTeam"], result["empty"]), ("team-b", "Claude"))

    def test_words_wait_while_the_board_has_not_read_who_is_on_the_team(self):
        """A board that just started knows its team, and the people on it a moment later. Nobody has left then, and the button keeps its place."""
        result = self.look(self.board([card("w1", 1, "idle"), card("w2", 2, "idle")]), """
await open("w1"); await open("w2"); choose("w1", "Alice"); type(box("w1"), "for Alice only"); choose("w2", "Cara"); const members = team.members; team = { ...team, members: [] }; render();
const result = { wait: [look("w1").slice(0, 1), go("w1").disabled, said()], empty: look("w2")[0], framed: document.querySelectorAll(".sendinto").length }; team = { ...team, members }; render(); result.back = [look("w1").slice(0, 2), go("w1").disabled, look("w2")[0]]; finish(result);
""")
        self.assertEqual(result["wait"], [["Alice"], True, ["Reading the team. Your words wait for Alice."]])
        self.assertEqual((result["empty"], result["framed"], result["back"]), ("Cara", 2, [["Alice", "Send to Alice"], False, "Cara"]))

    def test_of_several_people_only_those_who_left_are_named(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); sendTo("w1", "Alice", "Cara"); type(box("w1"), "for both"); keepDrafts(); for (const key of Object.keys(drafts)) delete drafts[key]; readDrafts(); team = { ...team, members: team.members.filter(m => m.id !== "cara") }; render(); finish({ said: said(), off: go("w1").disabled });
""")
        self.assertEqual((result["said"], result["off"]), (["Not on the team any more: Cara. Your words are kept. Choose who gets them."], True))

    def test_a_note_from_a_finished_card_says_where_the_answer_comes(self):
        result = self.look(self.board([card("w1", 1, "done"), card("w2", 2, "idle")]), """
openedStates.add("done"); const hint = (id) => bar(id).querySelector(".waitchoice").nextSibling.textContent; const result = {}; for (const id of ["w1", "w2"]) { expanded[id] = true; render(); choose(id, "Alice"); result[id] = hint(id); } finish(result);
""")
        self.assertEqual((result["w1"], result["w2"][:36]), ("A small private card on the team's tab waits for the answer.", "This card shows whom it waits on, an"))

    def test_a_new_note_stays_with_its_person_over_a_reload_and_when_an_exchange_begins(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
await open("w1"); choose("w1", "Alice"); type(box("w1"), "for Alice only"); bar("w1").querySelectorAll('.waitchoice [type="radio"]')[1].click(); keepDrafts(); for (const key of Object.keys(drafts)) delete drafts[key]; readDrafts(); render(); const result = { reload: look("w1").slice(0, 4) };
state.items = [""" + json.dumps(answer("w1", ALICE, ALICE)) + """]; render(); result.begins = [look("w1").slice(0, 4), go("w1").disabled]; go("w1").click(); await wait(30); finish(Object.assign(result, { sent: sent() }));
""")
        aimed = ["Alice", "Send to Alice", "Your note to Alice", "for Alice only"]
        self.assertEqual((result["reload"], result["begins"]), (aimed, [aimed, False]))
        self.assertEqual(result["sent"], [["send", {"card": "w1", "to": ["alice"], "text": "for Alice only", "first": True, "fyi": True, "track": False}]])

    def test_what_was_begun_in_the_menu_of_0560_goes_on_in_the_box(self):
        notes = {"w1": {"to": ["alice"], "text": "Begun to Alice", "waits": False}, "w2": {"to": [], "text": "To nobody yet", "waits": True}, "w3": {"to": "all", "text": "Lost", "waits": True, "pressId": "b" * 24,
                 "sentAs": json.dumps({"to": "all", "text": "Lost", "fyi": False, "track": True}, separators=(",", ":"))}, "about:alice:a12": {"to": ["alice"], "text": "About hers", "waits": True, "about": {"member": "alice", "card": "a12"}}}
        result = self.look(self.board([card("w1", 1, "idle"), card("w2", 2, "idle"), card("w3", 3, "idle")]), """
const kept = """ + json.dumps(notes) + """; for (const f of Object.values(kept)) f.inTeam = teamKey; sessionStorage.setItem(KEPT_DRAFTS, JSON.stringify({ typed: {}, notes: kept, editing: [] })); readDrafts(); for (const s of state.streams) expanded[s.id] = true; render();
const result = { one: [look("w1").slice(0, 4), bar("w1").querySelectorAll('[type="radio"]')[1].checked], nobody: [look("w2")[0], look("w2")[3], go("w2").disabled, bar("w2").querySelector('[role="alert"]').textContent], lost: bar("w3").querySelector('[id^="notsent-"]').textContent, left: Object.keys(sendingTo) };
button(bar("w3"), "Send again").click(); await wait(30); finish(Object.assign(result, { sent: calls2 }));
""")
        self.assertEqual(result["one"], [["Alice", "Send to Alice", "Your note to Alice", "Begun to Alice"], True])
        self.assertEqual(result["nobody"], ["nobody", "To nobody yet", True, "Nobody is chosen yet. Your words are kept. Choose who gets them."])
        self.assertEqual((result["lost"], result["left"]), ("You, not sent to everyoneLostSend againChange", ["about:alice:a12"]))
        self.assertEqual(result["sent"], [["send", {"card": "w3", "to": "all", "text": "Lost", "first": True, "fyi": False, "track": True, "clientId": "b" * 24, "expects": "answer"}]])

    def test_the_menu_has_no_second_way_to_the_same_note(self):
        result = self.look(self.board([card("w1", 1, "idle")]), 'await open("w1"); byId("actions-w1").click(); finish({ menu: buttons(byId("actionsmenu-w1")) });')
        self.assertEqual([entry for entry in result["menu"] if entry.startswith("Send")], [])
        self.assertIn("Move under...", result["menu"])


class OtherFormsTest(ButtonCase):
    def test_a_sessions_draft_has_the_same_button(self):
        draft = item("held", "w1", title="Tell them", to="alice", blocks=[{"t": "note", "v": NOTE}])
        empty = item("open", "w1", title="Tell whom?", blocks=[{"t": "note", "v": "Another"}])
        result = self.look(self.board([card("w1", 1, "you")], [draft, empty]), """
await open("w1"); byId("tab-needs-w1").click(); await wait(50); const outer = (id) => byId("noteboard-" + id), inner = (id) => byId("to-draft-" + id), label = (id) => [outer(id).textContent, outer(id).getAttribute("aria-label"), inner(id).textContent, outer(id).disabled];
const result = { preset: label("held"), none: label("open"), rows: rows("draft-open") }; list("draft-open").find(b => b.textContent === "Cara").click(); result.cara = [label("open"), document.activeElement.id];
list("draft-open").find(b => b.textContent === "Everyone").click(); result.all = label("open"); outer("held").click(); await wait(40); finish(Object.assign(result, { sent: calls2.map(([name, body]) => [name, body.to, body.how]) }));
""")
        self.assertEqual((result["preset"], result["none"]), (["Send to", "Send to Alice", "Alice", False], ["Send to", "Send", "Choose who", True]))
        self.assertEqual(result["rows"], ["Alice", "Cara", "--", "Everyone", "Several people..."])
        self.assertEqual((result["cara"], result["all"]), ([["Send to", "Send to Cara", "Cara", False], "to-draft-open"], ["Send to", "Send to everyone", "Everyone", False]))
        self.assertEqual(result["sent"], [["sendItem", ["alice"], "board"]])

    def test_on_a_note_about_a_teammates_card_the_name_can_always_be_pressed(self):
        result = self.look(self.board([card("w1", 1, "idle")]), """
showTeamPage(true, "cards"); await wait(50); const key = "about:alice:a12", f = sendingTo[key] = { to: ["alice"], text: "", waits: true, inTeam: teamKey, name: "Alice", about: { member: "alice", card: "a12" } }, host = document.createElement("div"); byId("teamBody").append(host);
const drawForm_ = () => host.replaceChildren(...(sendingTo[key] ? [sendForm(key)] : [])), real = render; render = () => { real(); byId("teamBody").append(host); drawForm_(); drawPickList(); }; drawForm_(); const inner = () => byId("to-" + key), result = { empty: [inner().disabled, byId("send-" + key).disabled] };
type(byId("sendtext-" + key), "Late?"); result.typed = [inner().disabled, byId("send-" + key).disabled]; f.to = ["gone"]; drawForm_(); result.left = [inner().textContent, inner().disabled]; sendTo(key, "Everyone"); result.all = [inner().textContent, [...host.querySelectorAll('.waitchoice [type="radio"]')].map(r => r.checked)];
byId("send-" + key).click(); await wait(30); finish(Object.assign(result, { sent: sent().map(([name, body]) => [name, body.to, body.fyi, body.track]) }));
""")
        self.assertEqual((result["empty"], result["typed"], result["left"]), ([False, True], [False, False], ["Choose who", False]))
        self.assertEqual((result["all"], result["sent"]), (["Everyone", [False, True]], [["send", ["alice", "cara"], True, False]]))


if __name__ == "__main__":
    unittest.main()
