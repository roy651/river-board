"""Tests of the page of 0.62.0, one conversation with colleagues on one card, the whole page in headless Chrome: who wrote last and who has read it, the
buttons on what came, the box, a note in the inbox with Add to a card and Undo, and that typed words stay.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_conversations_page_0620.py
"""

import unittest

import test_page_0430
import test_one_box_0560
from test_layout_0380 import card
from test_notes_page_0550 import ALICE, CARA
from test_one_box_0560 import ALL, BOB
from test_page_0430 import team_note

TEAM_KEY, KEY, DAN = "teamkey", "teamkey:bob", {"id": "dan", "name": "Dan"}
TODAY = "2026-12-01T%02d:%02d:00Z"


def said(card_id, conv, turn, by, text, people, minute=0, **more):
    """A chat line with words of a conversation, as board_conversations writes it. `by`: None for the person."""
    line = {"id": conv + "-l" + str(turn), "stream": card_id, "item": "", "who": "team" if by else "you", "kind": "note" if turn == 1 else "reply", "text": text, "at": TODAY % (14, minute or turn),
            "conv": conv, "noteId": conv + "-" + str(turn), "turn": turn, "inTeam": KEY, "with": [one for one in people if one != by]}
    return dict(line, **({"by": by, "passedOn": None} if by else {}), **more)


def came(card_id, conv, *lines, **more):
    """The item with these lines, which the person has not read."""
    replies = [{"id": line["id"], "by": line["by"], "at": line["at"], "text": line["text"], "title": "New from " + line["by"]["name"], "passedOn": None} for line in lines]
    names = list(dict.fromkeys(line["by"]["name"] for line in lines))
    return dict({"id": "reply-" + conv, "stream": card_id, "kind": "team", "askedBy": "team", "status": "open", "order": 1, "n": 1, "inTeam": KEY, "title": "New from " + " and ".join(names), "by": lines[-1]["by"],
                 "at": lines[-1]["at"], "blocks": [{"t": "p", "v": lines[0]["text"]}], "replies": replies}, **more)


class TalkPage(test_one_box_0560.BoxCase):
    HELPERS = test_one_box_0560.BoxCase.HELPERS + """
for (const name of ["addTo", "takeBack"]) window.board.team[name] = async (body) => { calls2.push([name, body]); if (refuse) { const e = refuse; refuse = null; throw e; } return name === "addTo" ? { card: body.to, label: "W9", item: "reply-c1" } : { card: "note-n1" }; };
const facts_ = (id) => [...byId("head-" + id).querySelectorAll(".talkline")].map(l => l.textContent), ask = (id, conv) => byId("src-" + id + "-ireply-" + conv);
applyZone("UTC"); render();
"""

    def board(self, streams, items=(), **docs):
        fixture = test_page_0430.PageTest.board(self, streams, items, **docs)
        fixture["team"]["link"]["key"] = TEAM_KEY
        fixture["team"]["members"].append(dict(fixture["team"]["members"][0], id="dan", name="Dan"))
        return fixture


class CardTest(TalkPage):
    def test_who_wrote_last_and_who_has_read_it(self):
        two, first = [ALICE], said("w1", "c1", 1, None, "Sent to Alice: Friday or Monday?", [ALICE])
        cards = [card(name, n, "idle") for n, name in enumerate(("w1", "w2", "w3", "w4", "w5", "w6"), 1)]
        talk = [first, said("w1", "c1", 2, ALICE, "Friday works.", []),
                said("w2", "c2", 1, None, "Sent to Alice: Hi", two), said("w2", "c2", 2, None, "And more", two, readBy={"alice": TODAY % (15, 0)}),
                said("w3", "c3", 1, None, "Sent to Alice: Hi", two),  # a first note alone says nothing
                said("w4", "c4", 1, None, "Sent to Alice, Cara and Dan: Hi", [ALICE, CARA, DAN]), said("w4", "c4", 2, None, "And more", [ALICE, CARA, DAN], readBy={"alice": "x", "cara": "x"}),
                said("w5", "c5", 1, None, "Sent to Alice: Hi", two), said("w5", "c5", 2, ALICE, "Yes", []), said("w5", "c5", 3, None, "Never arrived", two, notSent=True),
                said("w6", "c6", 1, None, "Sent to Alice: Venue", two), said("w6", "c6", 2, ALICE, "Hall 2", [], 30), said("w6", "c7", 1, None, "Sent to Cara: Food", [CARA]), said("w6", "c7", 2, CARA, "Soup", [], 20)]
        result = self.look(self.board(cards, [], talk=talk), """
const out = {}; for (const c of state.streams) { await open(c.id); out[c.id] = facts_(c.id); byId("head-" + c.id).click(); await wait(20); out.closed = (out.closed || []).concat(facts_(c.id)); }
team.members = team.members.filter(m => m.id !== "alice"); render(); await open("w1"); out.left = [facts_("w1"), names("w1")]; finish(out);
""")
        stamp = "12-01 "
        self.assertEqual(result["w1"], ["Alice wrote last, " + stamp + "14:02."])
        self.assertEqual(result["w2"], ["You wrote last, " + stamp + "14:02. Alice has read it."])
        self.assertEqual((result["w3"], result["closed"]), ([], []))
        self.assertEqual(result["w4"], ["You wrote last, " + stamp + "14:02. Alice and Cara have read it."])
        self.assertEqual(result["w5"], ["Alice wrote last, " + stamp + "14:02."])
        self.assertEqual(result["w6"], ["\u201cVenue\u201d: Alice wrote last, " + stamp + "14:30.", "\u201cFood\u201d: Cara wrote last, " + stamp + "14:20."])
        self.assertEqual(result["left"], [["Alice wrote last, " + stamp + "14:02. Alice left the team."], ["Claude", "Cara", "Dan"] + ALL])

    def test_what_came_from_two_people_has_three_buttons_and_the_reply_goes_to_all(self):
        people = [ALICE, CARA, DAN]
        lines = [said("w1", "c1", 1, None, "Sent to Alice, Cara and Dan: Hall 2?", people), said("w1", "c1", 2, ALICE, "Hall 2 is free.", [CARA, DAN]), said("w1", "c1", 3, CARA, "Too small for us.", [ALICE, DAN])]
        result = self.look(self.board([card("w1", 1, "idle")], [came("w1", "c1", *lines[1:])], talk=lines), """
await open("w1"); const out = { text: ask("w1", "c1").textContent, buttons: buttons(ask("w1", "c1")).slice(-3), start: look("w1")[0], names: names("w1") };
button(ask("w1", "c1"), "Reply").click(); await wait(20); out.reply = look("w1"); out.choice = !!bar("w1").querySelector(".waitchoice"); type(box("w1"), "Hall 3 then."); go("w1").click(); await wait(30);
out.after = [look("w1")[0], byId("movedText").textContent.replace(/\\d\\d:\\d\\d/, "14:00")];
choose("w1", "Cara"); type(box("w1"), "Can you book it?"); go("w1").click(); await wait(30); button(ask("w1", "c1"), "Read").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));
""")
        self.assertIn("New from Alice and Cara", result["text"])
        for words in ("Alice, 12-01 14:02", "Hall 2 is free.", "Cara, 12-01 14:03", "Too small for us."):
            self.assertIn(words, result["text"])
        self.assertEqual((result["buttons"], result["start"], result["names"]), (["Read", "Reply", "Send to Claude"], "Claude", ["Claude", "Alice", "Cara", "Dan", "Alice, Cara and Dan"] + ALL))
        self.assertEqual((result["reply"][:3], result["choice"]), (["Alice, Cara and Dan", "Reply to Alice, Cara and Dan", "Reply to 3 people..."], False))
        self.assertEqual(result["after"], ["Claude", "Sent to Alice, Cara and Dan at 14:00."])
        base, seen = {"card": "w1", "item": "reply-c1"}, ["c1-l2", "c1-l3"]
        self.assertEqual(result["sent"], [["writeBack", dict(base, text="Hall 3 then.", to=["alice", "cara", "dan"], seen=seen)], ["writeBack", dict(base, text="Can you book it?", to=["cara"], seen=["c1-l3"])],
                                          ["done", dict(base, seen=seen)]])

    def test_a_reply_goes_into_the_conversation_it_was_pressed_on(self):
        """Two conversations with the same person: the older one has the unread words, and the newer one is what a word without a press on Reply goes into."""
        old, new = [said("w1", "c1", 1, None, "Sent to Alice: Venue", [ALICE], 1), said("w1", "c1", 2, ALICE, "Hall 2", [], 2)], [said("w1", "c2", 1, None, "Sent to Alice: Food", [ALICE], 30), said("w1", "c2", 2, ALICE, "Soup", [], 40)]
        result = self.look(self.board([card("w1", 1, "idle")], [came("w1", "c1", old[1])], talk=old + new), """
await open("w1"); button(ask("w1", "c1"), "Reply").click(); await wait(20); type(box("w1"), "To the first"); go("w1").click(); await wait(30);
const first = names("w1").find(n => n.startsWith("Alice")); choose("w1", first); type(box("w1"), "To the newest"); go("w1").click(); await wait(30); finish({ sent: sent().map(([name, body]) => [body.item, body.text]), names: names("w1") });
""")
        self.assertEqual(result["sent"], [["reply-c1", "To the first"], ["reply-c2", "To the newest"]])
        self.assertEqual(result["names"][:3], ["Claude", "Alice: Food", "Alice: Venue"])

    def test_words_that_come_while_the_person_types_change_nothing_in_the_box(self):
        lines = [said("w1", "c1", 1, None, "Sent to Alice: Venue", [ALICE]), said("w1", "c1", 2, ALICE, "Hall 2", [])]
        later = said("w1", "c1", 3, ALICE, "No, hall 3", [])
        for whom in ("Alice", "Claude"):
            with self.subTest(whom):
                result = self.look(self.board([card("w1", 1, "done")], [came("w1", "c1", lines[1])], talk=lines + [later], reads=[]), """
const all = state.talk; state.talk = all.slice(0, 2); render(); openedStates.add("done"); render(); await open("w1"); if (""" + ("true" if whom == "Alice" else "false") + """) choose("w1", "Alice"); type(box("w1"), "Half a thought"); box("w1").focus(); box("w1").setSelectionRange(4, 4);
state.talk = all; const item = state.items.find(i => i.id === "reply-c1"); item.replies = item.replies.concat({ id: "c1-l3", by: item.by, at: "2026-12-01T14:03:00Z", text: "No, hall 3", title: "New from Alice", passedOn: null }); state.streams[0].state = "you"; render(); await wait(30);
const out = { box: look("w1"), caret: box("w1").selectionStart, focus: document.activeElement.id }; go("w1").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));
""")
                self.assertEqual((result["box"][0], result["box"][3], result["caret"], result["focus"]), (whom, "Half a thought", 4, "ask-w1"))
                if whom == "Alice":
                    self.assertEqual(result["sent"][0][1]["seen"], ["c1-l2"])  # what came meanwhile stays unread

    def test_a_card_in_the_backlog_says_that_somebody_wrote(self):
        lines = [said("w1", "c1", 1, None, "Sent to Alice: Venue", [ALICE]), said("w1", "c1", 2, ALICE, "Hall 2", [])]
        result = self.look(self.board([card("w1", 1, "idle", archived=True, onIce="2026-11-20T10:00:00Z")], [came("w1", "c1", lines[1])], talk=lines), """
byId("iceFold").open = true; render(); const out = { closed: facts_("w1") }; await open("w1"); out.open = facts_("w1"); choose("w1", "Alice"); type(box("w1"), "Later."); go("w1").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));
""")
        self.assertEqual((result["closed"], result["open"]), (["New from Alice."], ["Alice wrote last, 12-01 14:02."]))
        self.assertEqual(result["sent"], [["writeBack", {"card": "w1", "item": "reply-c1", "text": "Later.", "to": ["alice"], "seen": ["c1-l2"]}]])

    def test_a_card_made_private_says_who_saw_the_earlier_messages(self):
        people = [ALICE, CARA]
        lines = [said("w1", "c1", 1, None, "Sent to Alice and Cara: Venue", people), said("w1", "c1", 2, ALICE, "Hall 2", [CARA])]
        result = self.look(self.board([card("w1", 1, "idle"), card("w2", 2, "idle", private=True)], [], talk=lines), """
await open("w1"); const out = { shared: facts_("w1") }; state.streams[0].private = true; render(); out.private = facts_("w1"); await open("w2"); out.none = facts_("w2"); finish(out);
""")
        self.assertEqual((result["shared"], result["private"], result["none"]), (["Alice wrote last, 12-01 14:02."], ["Alice wrote last, 12-01 14:02.", "Alice and Cara saw the earlier messages."], []))


class QuietTest(TalkPage):
    def test_the_small_lines_stand_under_full_alone_and_all_replied_goes_where_the_last_word_is_named(self):
        lines = [said("w1", "c1", 1, None, "Sent to Alice and Cara: Hall 2?", [ALICE, CARA]), said("w1", "c1", 2, ALICE, "Yes", [CARA]), said("w1", "c1", 3, CARA, "Yes", [ALICE])]
        small = [{"id": "s" + str(n), "stream": "w1", "item": "", "at": TODAY % (15, n), **line} for n, line in enumerate(({"who": "team", "by": ALICE, "kind": "taken", "text": "Took it"}, {"who": "team", "by": ALICE, "kind": "done", "text": "Done"}, {"who": "team", "by": ALICE, "kind": "done", "text": "Done, with words"}, {"who": "you", "kind": "click", "text": "Made it a card under W2"},
                 {"who": "you", "kind": "done", "text": "Read."}, {"who": "you", "kind": "click", "text": "Keep waiting."}))]
        status = {one["id"]: {"name": one["name"], "answered": True, "taken": True, "done": False} for one in (ALICE, CARA)}
        item = came("w1", "c1", *lines[1:], note={"ids": ["c1"], "to": [ALICE, CARA], "title": "Hall 2?", "expects": "answer", "status": status})
        result = self.look(self.board([card("w1", 1, "idle")], [item], talk=lines + small), """
const out = {}, texts = () => [...document.querySelectorAll("#talk-w1 .said .txt")].map(e => e.textContent), count = () => byId("tab-talk-w1").textContent; window.board.turns = async () => [];
out.closed = lines("w1"); await open("w1"); out.open = [lines("w1"), facts_("w1")]; byId("tab-talk-w1").click(); for (const view of ["short", "full"]) { chatView = view; chatOf("w1").first = "all"; render(); await wait(30); out[view] = [texts(), count()]; } finish(out);
""")
        self.assertEqual((result["closed"], result["open"]), (["All replied."], [[], ["Cara wrote last, 12-01 14:03."]]))
        self.assertEqual(result["short"], [["Keep waiting.", "Done, with words", "Yes", "Yes", "Sent to Alice and Cara: Hall 2?"], "Chat5"])
        self.assertEqual(result["full"], [["Keep waiting.", "Read.", "Made it a card under W2", "Done, with words", "Done", "Took it", "Yes", "Yes", "Sent to Alice and Cara: Hall 2?"], "Chat9"])


class InboxTest(TalkPage):
    def inbox(self, to=(BOB,), further=(), first_open=True, **team):
        """A note from Alice in the inbox, and what else came in its conversation."""
        note, first = team_note("note-n1", **dict({"to": list(to), "from": ALICE, "noteId": "c1"}, **team))
        others = [one for one in to if one != BOB]
        lines = [dict(said("note-n1", "c1", 1, ALICE, "Hello there", others), noteId="c1")] + [said("note-n1", "c1", n, by, text, others) for n, (by, text) in enumerate(further, 2)]
        first.update(by=ALICE, **({} if first_open else {"status": "closed", "reply": "Fine"}))
        return note, [first] + ([came("note-n1", "c1", *lines[1:])] if further else []), lines

    def test_the_buttons_stand_once_under_the_newest_words(self):
        for first_open in (True, False):
            with self.subTest(first_open=first_open):
                note, items, lines = self.inbox(further=[(ALICE, "And one more")], first_open=first_open)
                result = self.look(self.board([note], items, talk=lines), """
await open("note-n1"); const roots = [...document.querySelectorAll('[id^="src-note-n1-i"]')]; const out = { buttons: roots.map(r => [r.id, buttons(r)]), box: look("note-n1") };
type(box("note-n1"), "Fine by me"); go("note-n1").click(); await wait(30); onTheWay["ask:note-n1"] = undefined; button(ask("note-n1", "c1"), \"""" + ("Mark as done (without reply)" if first_open else "Read") + """\").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));
""")
                shown = {key: found for key, found in result["buttons"] if any(label in ("Read", "Mark as done (without reply)", "Make it a card") for label in found)}
                self.assertEqual(list(shown), ["src-note-n1-ireply-c1"])
                self.assertEqual(result["box"][:2], ["Alice", "Reply to Alice"])
                self.assertEqual(result["sent"], [["done", {"card": "note-n1", "text": "Fine by me", "inbox": True, "to": ["alice"], "seen": ["c1-l2"]}], ["done", {"card": "note-n1", "seen": ["c1-l2"]}]])

    def test_the_box_of_a_note_to_several_starts_with_all_of_them(self):
        for fyi in (False, True):
            note, items, lines = self.inbox(to=(BOB, CARA), fyi=fyi)
            result = self.look(self.board([note], items, talk=lines), """
await open("note-n1"); const out = { first: look("note-n1") }; type(box("note-n1"), "For both"); go("note-n1").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));
""")
            self.assertEqual(result["first"][:3], ["Alice and Cara", "Reply to Alice and Cara", "Reply to Alice and Cara..."])
            self.assertEqual(result["sent"], [["done", {"card": "note-n1", "text": "For both", "inbox": True, "to": ["alice", "cara"], "seen": []}]])

    CARDS = [card("w9", 9, "running", title="Release notes"), card("w8", 8, "idle", title="Web shop"), card("w7", 7, "idle", title="Old matter"), card("w6", 6, "done", title="Release of last year")]
    TALK = [said("w7", "c7", 1, None, "Sent to Alice: Old", [ALICE], 1), said("w9", "c9", 1, None, "Sent to Alice: Release", [ALICE], 50), said("w6", "c6", 1, None, "Sent to Alice: Older", [ALICE], 59)]

    def test_add_to_the_card_of_the_newest_word_and_to_another(self):
        note, items, lines = self.inbox()
        result = self.look(self.board([note] + self.CARDS, items, talk=lines + self.TALK), """
const id = "note-n1"; await open(id); const root = byId("src-note-n1-inote-n1"), out = { buttons: buttons(root).filter(b => b.startsWith("Add")) };
button(root, "Add to another card...").click(); await wait(20); out.focus = document.activeElement.id; const listed = () => [...document.querySelectorAll('[id^="addpick-"]')].map(b => b.textContent); out.list = listed();
type(byId("addfind-" + id), "shop"); out.found = listed(); type(byId("addfind-" + id), "nothing like it"); out.none = document.querySelector(".addlist").textContent; key(byId("addfind-" + id), "Escape"); await wait(20); out.shut = !!byId("addfind-" + id);
type(box(id), "Half a thought"); byId("addto-" + id).click(); await wait(20); out.kept = [calls2.length, box(id).value]; type(box(id), "");
byId("addto-" + id).click(); await wait(30); out.said = byId("movedText").textContent; out.undo = !byId("movedUndo").hidden; byId("movedUndo").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));
""")
        self.assertEqual((result["buttons"], result["focus"]), (["Add to W9", "Add to another card..."], "addfind-note-n1"))
        self.assertEqual((result["list"], result["found"], result["none"], result["shut"]), (["W9 Release notes", "W7 Old matter", "W8 Web shop"], ["W8 Web shop"], "No open card has these words.", False))
        self.assertEqual((result["kept"], result["said"], result["undo"]), ([0, "Half a thought"], "The note is on W9 now.", True))
        self.assertEqual(result["sent"], [["addTo", {"card": "note-n1", "to": "w9"}], ["takeBack", {"card": "w9", "item": "reply-c1"}]])

    def test_the_card_a_note_is_about_comes_first_and_without_one_there_is_a_list_alone(self):
        note, items, lines = self.inbox(about={"member": "bob", "card": "w8", "label": "W8", "title": "Web shop", "mine": True})
        look = 'await open("note-n1"); finish({ buttons: buttons(byId("src-note-n1-inote-n1")).filter(b => b.startsWith("Add")) });'
        self.assertEqual(self.look(self.board([note] + self.CARDS, items, talk=lines + self.TALK), look)["buttons"], ["Add to W8", "Add to another card..."])
        note, items, lines = self.inbox()
        self.assertEqual(self.look(self.board([note] + self.CARDS, items, talk=lines), look)["buttons"], ["Add to a card..."])
        self.assertEqual(self.look(self.board([note], items, talk=lines), look)["buttons"], [])

    def test_a_plain_card_with_one_press_and_the_lists_with_their_ticks(self):
        note, items, lines = self.inbox()
        fixture = lambda: self.board([note] + self.CARDS, items, talk=lines, meta=[{"id": "areas", "areas": [{"id": "lab", "name": "Lab", "session": "home"}]}])
        take = 'window.board.team.take = async (body) => { calls2.push(["take", body]); return { area: "", session: "home", label: "W80" }; }; const id = "note-n1", has = () => ["underon", "under", "boardon", "takearea"].map(k => !!byId(k + "-" + id)), set = async (e, v) => { e.value = v; e.dispatchEvent(new Event("change")); await wait(20); }; await open(id); '
        plain = self.look(fixture(), take + 'const out = { has: has(), ticks: [byId("underon-" + id).checked, byId("boardon-" + id).checked] }; byId("inboxtake-" + id).click(); await wait(30); finish(Object.assign(out, { sent: sent() }));')
        self.assertEqual((plain["has"], plain["ticks"], plain["sent"]), ([True, False, True, False], [False, False], [["take", {"card": "note-n1", "session": "home"}]]))
        under = self.look(fixture(), take + """
byId("underon-" + id).click(); await wait(20); const out = { has: has(), first: byId("under-" + id).options[0].textContent, off: byId("inboxtake-" + id).disabled }; await set(byId("under-" + id), "w9"); out.on = byId("inboxtake-" + id).disabled;
byId("inboxtake-" + id).click(); await wait(30); finish(Object.assign(out, { sent: sent() }));""")
        self.assertEqual((under["has"], under["first"], under["off"], under["on"], under["sent"]), ([True, True, False, False], "Choose a card", True, False, [["take", {"card": "note-n1", "under": "w9"}]]))
        # A tick taken off again leaves nothing behind.
        back = self.look(fixture(), take + 'byId("underon-" + id).click(); await wait(20); await set(byId("under-" + id), "w9"); byId("underon-" + id).click(); await wait(20); byId("boardon-" + id).click(); await wait(20); await set(byId("takearea-" + id), "a:lab"); const moved = has(); byId("boardon-" + id).click(); await wait(20); byId("inboxtake-" + id).click(); await wait(30); finish({ moved, sent: sent() });')
        self.assertEqual((back["moved"], back["sent"]), ([True, False, True, True], [["take", {"card": "note-n1", "session": "home"}]]))

    def test_a_card_made_from_a_note_is_marked_as_done_in_the_same_words_and_place(self):
        cases = {"waits": ({}, []), "answered": ({}, ["reply"]), "told": ({"doneSent": True}, []), "fyi": ({"fyi": True}, [])}
        for name, (team, said_kinds) in cases.items():
            with self.subTest(name):
                note, first = team_note("note-n1", "idle", **dict({"noteId": "c1", "from": ALICE}, **team))
                lines = [dict(said("note-n1", "c1", 1, ALICE, "Hello", []), noteId="c1")] + [said("note-n1", "c1", 2, None, "Yes", [ALICE], kind=kind) for kind in said_kinds]
                result = self.look(self.board([note, card("w1", 1, "idle")], [first], talk=lines), """
window.board.closeCard = async () => ({}); render(); await open("note-n1"); await open("w1"); const menu = (id) => buttons(byId("actionsmenu-" + id)), out = { note: menu("note-n1"), own: menu("w1") };
byId("actions-note-n1").click(); [...byId("actionsmenu-note-n1").querySelectorAll("button")].find(b => b.textContent.startsWith("Mark as done")).click(); await wait(40); out.asks = !!byId("tell-note-n1"); finish(Object.assign(out, { sent: sent() }));
""")
                label = "Mark as done, tell Alice..." if name == "waits" else "Mark as done"
                before = lambda menu, word: [entry for entry in menu[:menu.index(word)] if entry != "Blocked by..."]  # which a note's card has not
                self.assertIn(label, result["note"])
                self.assertEqual(before(result["note"], label), before(result["own"], "Mark as done"))
                self.assertEqual((result["asks"], result["sent"]), (True, []) if name == "waits" else (False, [["done", {"card": "note-n1", "tell": True, "seen": []}]]))

    def test_an_added_note_has_undo_on_the_card(self):
        line = dict(said("w9", "c1", 1, ALICE, "About the release", []), noteId="c1")
        added = came("w9", "c1", line, received={"noteId": "c1", "from": ALICE, "to": [BOB], "fyi": False}, undo={"card": "note-n1", "first": True, "lines": [line["id"]], "items": {}, "data": {}})
        result = self.look(self.board(self.CARDS, [added], talk=[line]), """
await open("w9"); const out = { text: ask("w9", "c1").textContent }; button(ask("w9", "c1"), "Undo").click(); await wait(30); button(ask("w9", "c1"), "Reply").click(); await wait(20); out.reply = look("w9")[0]; finish(Object.assign(out, { sent: sent() }));
""")
        self.assertIn("You added this note from the inbox. Undo", result["text"])
        self.assertEqual((result["reply"], result["sent"]), ("Alice", [["takeBack", {"card": "w9", "item": "reply-c1"}]]))

    def test_the_buttons_fit_each_width_in_both_views(self):
        note, items, lines = self.inbox(further=[(ALICE, "And one more")])
        fixture = self.board([note] + self.CARDS, items, talk=lines + self.TALK)
        for run in (self.look, lambda fixture, script: self.small(fixture, self.HELPERS + script)):
            result = run(fixture, """
await open("note-n1"); byId("addother-note-n1").click(); await wait(30);
const found = [...ask("note-n1", "c1").querySelectorAll("button, input, select")].filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect()); finish({ inside: found.every(r => r.right <= innerWidth + 1), wide: document.documentElement.scrollWidth - innerWidth });
""")
            self.assertEqual((result["inside"], result["wide"] <= 0), (True, True))

    small = test_page_0430.PageTest.small


class ExactlyThoseTest(TalkPage):
    """Words go to the people whose names stand on the button at the press: no one more, and no one else."""

    def two(self, own_people, other_people):
        """A card made from Alice's note c1, with a second conversation c2 of hers, which has the unread words."""
        note, first = team_note("note-n1", "idle", **{"to": [BOB] + own_people, "from": ALICE, "noteId": "c1"})
        lines = [dict(said("note-n1", "c1", 1, ALICE, "The first matter", own_people), noteId="c1"), dict(said("note-n1", "c2", 1, ALICE, "The second matter", other_people, 30), noteId="c2")]
        return self.board([note], [first, came("note-n1", "c2", lines[1])], talk=lines)

    def test_reply_stays_in_the_conversation_it_was_pressed_on(self):
        press = 'await open("note-n1"); button(ask("note-n1", "c2"), "Reply").click(); await wait(20); const out = { button: go("note-n1").getAttribute("aria-label") }; type(box("note-n1"), "To the second"); go("note-n1").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));'
        for own_people, other_people, name, to in (([], [], "Alice", ["alice"]), ([CARA], [DAN], "Alice and Dan", ["alice", "dan"])):
            with self.subTest(name):
                result = self.look(self.two(own_people, other_people), press)
                self.assertEqual((result["button"], result["sent"]), ("Reply to " + name, [["writeBack", {"card": "note-n1", "item": "reply-c2", "text": "To the second", "to": to, "seen": ["c2-l1"]}]]))

    def group(self, card_id="w1", only=(), **more):
        """A conversation with Alice, Cara and Dan, whose newest word is Alice's and went to `only` beside the person."""
        people = [ALICE, CARA, DAN]
        lines = [said(card_id, "c1", 1, None, "Sent to Alice, Cara and Dan: Hall 2?", people), said(card_id, "c1", 2, CARA, "It is free.", [ALICE, DAN]), said(card_id, "c1", 3, ALICE, "Is Cara too slow?", list(only))]
        return self.board([card(card_id, 1, "idle")], [came(card_id, "c1", *lines[1:])], talk=lines, **more)

    def test_a_word_to_fewer_says_so_and_is_answered_to_those_alone(self):
        for only, words, name in (((), "Only to you", "Alice"), ((DAN,), "To you and Dan", "Alice and Dan")):
            with self.subTest(words):
                result = self.look(self.group(only=only), """
await open("w1"); const out = { text: ask("w1", "c1").textContent }; button(ask("w1", "c1"), "Reply").click(); await wait(20); out.start = look("w1")[0]; out.names = names("w1");
byId("tab-talk-w1").click(); await wait(30); out.chat = [...document.querySelectorAll("#talk-w1 .onlyto")].map(e => e.textContent); type(box("w1"), "Later"); go("w1").click(); await wait(30);
choose("w1", out.names.find(n => n.startsWith("Reply to everybody"))); out.all = look("w1")[0]; type(box("w1"), "For all"); go("w1").click(); await wait(30); finish(Object.assign(out, { sent: sent().map(([, body]) => body.to) }));
""")
                self.assertIn(words, result["text"])
                self.assertEqual((result["start"], result["chat"], result["all"]), (name, [" · " + words[0].lower() + words[1:]], "Alice, Cara and Dan"))
                self.assertIn("Reply to everybody (Alice, Cara and Dan)", result["names"])
                self.assertEqual(result["sent"], [["alice"] + [one["id"] for one in only], ["alice", "cara", "dan"]])

    def test_the_box_in_the_inbox_starts_with_those_who_had_the_word(self):
        note, first = team_note("note-n1", **{"to": [BOB, CARA], "from": ALICE, "noteId": "c1"})
        lines = [dict(said("note-n1", "c1", 1, ALICE, "Hello there", [CARA]), noteId="c1"), said("note-n1", "c1", 2, ALICE, "Between us", [])]
        result = self.look(self.board([note], [first, came("note-n1", "c1", lines[1])], talk=lines), """
await open("note-n1"); const out = { start: look("note-n1")[0], names: names("note-n1") }; type(box("note-n1"), "Yes"); go("note-n1").click(); await wait(30); finish(Object.assign(out, { sent: sent() }));
""")
        self.assertEqual((result["start"], "Reply to everybody (Alice and Cara)" in result["names"]), ("Alice", True))
        self.assertEqual(result["sent"], [["done", {"card": "note-n1", "text": "Yes", "inbox": True, "to": ["alice"], "seen": ["c1-l2"]}]])

    def test_everyone_goes_out_as_the_people_the_page_showed(self):
        result = self.look(self.board([card("w1", 1, "idle")]), 'await open("w1"); choose("w1", "Everyone"); type(box("w1"), "Hello"); go("w1").click(); await wait(30); finish({ sent: sent() });')
        self.assertEqual(result["sent"][0][1]["to"], ["alice", "cara", "dan"])

    def test_when_somebody_is_gone_the_words_stay_and_a_line_says_who(self):
        result = self.look(self.group(only=(CARA, DAN)), """
await open("w1"); button(ask("w1", "c1"), "Reply").click(); await wait(20); type(box("w1"), "For the three"); const says = () => [...bar("w1").querySelectorAll('[role="alert"]')].map(e => e.textContent), out = {};
refuse = Object.assign(new Error("Not sent: Dan is not on the team any more. Your words are kept. Choose who gets them."), { changed: ["Dan"] }); go("w1").click(); await wait(40); out.refused = [look("w1")[3], says(), state.error || ""];
team.members = team.members.filter(m => m.id !== "dan"); render(); out.known = [look("w1")[0], look("w1")[3], says(), go("w1").disabled]; go("w1").click(); await wait(20); out.nothing = calls2.length;
choose("w1", "Alice and Cara"); go("w1").click(); await wait(30); finish(Object.assign(out, { sent: sent().map(([, body]) => body.to) }));
""")
        self.assertEqual(result["refused"], ["For the three", ["Not sent: Dan is not on the team any more. Your words are kept. Choose who gets them."], ""])
        self.assertEqual(result["known"], ["Alice, Cara and Dan", "For the three", ["Not on the team any more: Dan. Your words are kept. Choose who gets them."], True])
        self.assertEqual((result["nothing"], result["sent"]), (1, [["alice", "cara", "dan"], ["alice", "cara"]]))

    def test_the_inbox_says_that_nothing_further_was_shown(self):
        note, first = team_note("note-n1", **{"to": [BOB], "from": ALICE, "noteId": "c1"})
        result = self.look(self.board([note], [first]), 'await open("note-n1"); byId("inboxdone-note-n1").click(); await wait(30); finish({ sent: sent() });')
        self.assertEqual(result["sent"], [["done", {"card": "note-n1", "seen": []}]])


if __name__ == "__main__":
    unittest.main()
