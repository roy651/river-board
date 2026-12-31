"""Tests of the notes a session drafts for other people: each can go out from its ask, whatever the ask's kind, to one teammate,
several or all, and what `check` says of a draft. Two or three real boards on one hub, and the whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_notes_send.py
"""

import json
import subprocess
import sys
import unittest

import test_board
import test_notes_0430
import test_page_0430
import test_team3_page
from test_board import CHROME, NODE, PAGE, SKILL, page_function
from test_hub import HUB, wait_until
from test_layout_0380 import card, probe_in_frame
from test_page_0430 import NOTE, READ_ASK, item

sys.path.insert(0, str(SKILL))
import board_notes  # noqa: E402

LETTER = "Dan, the release is out and it has the fix for the slow start you saw on Monday.\n\nTell me when you have it."
COMMAND = "cd ~/work && git add README.md && git commit -m \"docs: say how a release goes out to all of the users\""
SETTINGS = "PORT=8790 HOST=127.0.0.1 LEVEL=2 TEAM=core SIZE=40 DAYS=7 MODE=dark ZONE=UTC KEEP=1 ./start.sh --now"
MEMBERS = [{"id": "alice", "name": "Alice"}, {"id": "bob", "name": "Bob"}, {"id": "cara", "name": "Cara"}, {"id": "dan-1", "name": "Dan"}, {"id": "dan-2", "name": "Dan"}]
# `to` -> (who is ticked, the names not on the roster), for Bob's board.
RECEIVERS = [("alice", (["alice"], [])), (["alice", "cara", "alice"], (["alice", "cara"], [])), ("all", ("all", [])), (["alice", "all"], ("all", [])), (None, ([], [])), ("", ([], [])), ([], ([], [])),
             ("Alice", (["alice"], [])), ("bob", ([], [])), (["Mia", " cara ", "Mia"], (["cara"], ["Mia"])), ("Dan", ([], ["Dan"])), ("dan-2", (["dan-2"], [])), (7, ([], []))]


class ReceiversTest(unittest.TestCase):
    run_page_code = test_board.PageCodeTest.run_page_code

    def test_who_a_draft_names(self):
        for to, found in RECEIVERS:
            self.assertEqual(board_notes.receivers(to, MEMBERS, "bob"), found, to)
        self.assertEqual(board_notes.receivers("alice", [], "bob"), ([], []))  # the roster is not read yet: nobody is a stranger

    @unittest.skipUnless(NODE, "needs node to run the page's code")
    def test_the_page_reads_it_the_same_way(self):
        script = "const team = " + json.dumps({"link": {"memberId": "bob"}, "members": MEMBERS}) + ";\n" + page_function("receiversOf", PAGE.read_text()) + """
const asked = """ + json.dumps([to for to, _ in RECEIVERS]) + """.map(to => receiversOf(to)); team.members = null; asked.push(receiversOf("alice")); console.log(JSON.stringify(asked));"""
        answers = [(answer["to"], answer["strangers"]) for answer in self.run_page_code(script)]
        self.assertEqual(answers, [found for _, found in RECEIVERS] + [([], [])])


class DraftProblemTest(unittest.TestCase):
    def problem(self, blocks, title="Send Dan the note", on_team=True, **more):
        return board_notes.draft_problem(dict({"title": title, "blocks": blocks}, **more), on_team)

    def test_a_note_without_a_receiver(self):
        note = [{"t": "p", "v": "Draft:"}, {"t": "note", "v": LETTER}]
        for to in (None, "", [], [" "]):
            self.assertIn("names no receiver", self.problem(note, to=to), to)
        for to in ("dan", ["dan"], "all", "Mia of another team"):
            self.assertEqual(self.problem(note, to=to), "", to)
        self.assertEqual(self.problem(note, on_team=False), "")  # nobody to tick there: it is copied

    def test_a_letter_in_a_code_block(self):
        code = lambda text: [{"t": "code", "v": text}]
        for title in ("Send Dan the note", "T4: commit, and the note to Dan", "Reply to Mia"):
            self.assertIn("stands in a code block", self.problem(code(LETTER), title), title)
            self.assertIn("stands in a code block", self.problem(code(LETTER), title, on_team=False), title)
        self.assertIn("stands in a code block", self.problem(code(COMMAND) + code("Hi,\n" + LETTER)))
        # A command, a letter nobody asks to send, a letter beside its note, and a short line are left alone.
        for blocks, title in ((code(COMMAND), "Send Dan the note"), (code(SETTINGS), "Send Dan the note"), (code(LETTER), "The text of the page"), (code(LETTER) + [{"t": "note", "v": LETTER}], "Send it"), (code("Send it now"), "Send it")):
            self.assertEqual(self.problem(blocks, title, to="dan"), "", (blocks, title))


class SendTest(test_notes_0430.NotesTest):
    def three(self):
        alice, bob = self.pair()
        cara = self.joined("Cara")
        self.assertTrue(wait_until(lambda: len(alice.call("GET", "/api/team")[1]["members"]) == 3, 10))
        self.put(alice, "w12", no=12, title="Release", state="you")
        return alice, bob, cara

    def press(self, alice, item_id="ask", how="board", **body):
        status, answer = alice.call("POST", "/api/team/send-item", dict({"inTeam": self.in_team(alice), "item": item_id, "how": how, "text": "Out now", "waits": True}, **body))
        self.assertEqual(status, 200, answer)
        return answer["sent"]

    def test_several_receivers_and_one_wait_for_them_all(self):
        alice, bob, cara = self.three()
        self.note_ask(alice, kind="question", to=["bob"])
        sent = self.press(alice, to=["bob", "cara", "bob"])
        self.assertEqual((sent["to"], sent["by"], sent["waits"]), ("Bob, Cara", "board", True))
        note, wait = sent["noteId"], lambda: alice.docs("items")["reply-" + sent["noteId"]]["data"]
        self.assertEqual((set(alice.docs("streams")), wait()["title"]), ({"w12"}, "Waits on Bob and Cara"))
        self.assertTrue(all(wait_until(lambda member=member: "note-" + note in self.incoming(member), 20) for member in (bob, cara)))
        self.assertTrue(wait_until(lambda: not wait()["note"]["onItsWay"], 10))
        self.assertEqual((alice.docs("items")["ask"]["data"]["status"], alice.card("w12")["state"]), ("closed", "idle"))
        self.assertIs(alice.call("POST", "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "how": "board", "to": ["cara"], "text": "Again"})[1]["again"], True)

    def test_everyone_and_a_decision_without_a_receiver(self):
        alice, bob, cara = self.three()
        self.note_ask(alice, "all", kind="decision", to=None)
        self.note_ask(alice, "one", kind="decision", to="bob")
        sent = self.press(alice, "all", to="all", waits=False)
        self.assertEqual((sent["to"], sent["waits"]), ("everyone", False))
        self.assertTrue(all(wait_until(lambda member=member: "note-" + sent["noteId"] in self.incoming(member), 20) for member in (bob, cara)))
        self.assertEqual(self.press(alice, "one", to="bob")["to"], "Bob")
        self.assertTrue(wait_until(lambda: len(self.sent_events("bob")) == 2, 20))

    def test_a_note_the_person_sends_outside_the_team(self):
        alice, _, _ = self.three()
        self.note_ask(alice, "mixed", to=["bob", "Mia"])
        self.note_ask(alice, "open", to=None)
        self.assertEqual(self.press(alice, "mixed", how="self", to=["bob"])["to"], "Bob, Mia")
        self.assertEqual(self.press(alice, "open", how="self", to=[])["to"], "")
        self.assertEqual(sorted((line["text"] for line in self.talk(alice, "w12", kind="note")), key=len, reverse=True), ["I send this to Bob, Mia myself:\nOut now", "I send this myself:\nOut now"])
        self.assertEqual(self.sent_events("bob"), [])

    def test_who_cannot_get_it(self):
        alice, _, _ = self.three()
        self.note_ask(alice)
        press = lambda to: ("/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "how": "board", "text": "Out", "to": to})
        self.assertIn("mia, alice are not on the team", self.refused(alice, *press(["bob", "mia", "alice"]), 409))
        for nobody in ([], None, 7):
            self.assertIn("tick who gets the note", self.refused(alice, *press(nobody), 400))
        self.assertEqual((alice.docs("items")["ask"]["data"]["status"], alice.call("GET", "/api/ping")[1]["team"]["outbox"]), ("open", 0))

    def test_an_ask_with_options_or_a_half_typed_answer_stays_open(self):
        alice, bob, _ = self.three()
        self.note_ask(alice, "dec", kind="decision", options=["Ship", "Wait"])
        self.note_ask(alice, "half")
        self.note_ask(alice, "plain")
        ask = lambda item_id: alice.docs("items")[item_id]["data"]
        first = self.press(alice, "dec", to=["bob"])
        self.assertEqual((ask("dec")["status"], ask("dec").get("choice"), ask("dec")["sent"], alice.card("w12")["state"]), ("open", None, first, "you"))
        self.assertEqual(self.press(alice, "dec", to=["bob"]), first)  # a second press: the same note
        self.press(alice, "half", to=["bob"], keepOpen=True)
        self.assertEqual((ask("half")["status"], ask("half")["sent"]["to"]), ("open", "Bob"))
        self.press(alice, "plain", to=["bob"])
        self.assertEqual((ask("plain")["status"], ask("plain")["choice"]), ("closed", "Send through the board"))
        # The second and the third go on in the conversation that the first began: one card for Bob.
        self.assertTrue(wait_until(lambda: len(self.sent_events("bob")) == 3, 20))
        self.assertTrue(wait_until(lambda: len(self.talk(bob, "note-" + first["noteId"])) == 3, 20))
        self.assertEqual(len(self.incoming(bob)), 1)

    def test_an_action_that_is_only_a_note_closes_with_it_whatever_its_options(self):
        alice, _, _ = self.three()
        self.note_ask(alice, "sent", kind="action", options=["Sent", "Change it"])
        self.note_ask(alice, "steps", kind="action", options=["Done"], blocks=[{"t": "note", "v": "The release is out."}, {"t": "code", "v": "git push"}])
        status = lambda item_id: alice.docs("items")[item_id]["data"]["status"]
        self.press(alice, "sent", to=["bob"])
        self.press(alice, "steps", to=["bob"])
        self.assertEqual((status("sent"), status("steps")), ("closed", "open"))

    def test_a_draft_that_was_changed_is_refused(self):
        alice, _, _ = self.three()
        self.note_ask(alice)
        press = lambda draft: ("/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "how": "board", "text": "Mine", "to": ["bob"], "draft": draft})
        for old in ({"v": "The release is late.", "to": "bob"}, {"v": "The release is out.", "to": "cara"}, {"v": "The release is out.", "to": None}):
            self.assertEqual(self.refused(alice, *press(old), 409), "Claude changed this note, look at it again")
        # A page from before 0.48.0 does not say its team, and is refused.
        for how in ("board", "self"):
            self.assertEqual(self.refused(alice, "/api/team/send-item", {"item": "ask", "how": how, "text": "Mine", "to": ["bob"], "draft": {"v": "The release is out.", "to": "bob"}}, 409),
                             "This page is older than the board. Reload it, then send again.")
        self.assertEqual(self.sent_events("bob"), [])
        self.assertEqual(self.press(alice, to=["cara"], draft={"v": "The release is out.", "to": "bob"})["to"], "Cara")

    def test_two_notes_in_one_ask_go_out_one_by_one(self):
        alice, bob, cara = self.three()
        self.note_ask(alice, to="bob", blocks=[{"t": "h", "v": "For Bob"}, {"t": "note", "v": "First"}, {"t": "note", "v": "Second", "to": ["cara", "Mia"]}])
        ask = lambda: alice.docs("items")["ask"]["data"]
        one = self.press(alice, to=["bob"], text="First", draft={"v": "First", "to": "bob"})
        self.assertEqual((ask()["status"], alice.card("w12")["state"]), ("open", "you"))
        self.assertEqual(self.press(alice, to=["bob"], text="First", draft={"v": "First", "to": "bob"}), one)
        two = self.press(alice, how="self", to=["cara"], text="Second", draft={"v": "Second", "to": ["cara", "Mia"]})
        self.assertEqual((two["to"], ask()["status"], [(note["to"], note["by"]) for note in ask()["sentNotes"]]), ("Cara, Mia", "closed", [("Bob", "board"), ("Cara, Mia", "self")]))
        self.assertTrue(wait_until(lambda: len(self.incoming(bob)) == 1, 20))
        self.assertEqual(list(self.incoming(cara)), [])
        self.note_ask(alice, "none", to=None, blocks=[{"t": "note", "v": "First", "to": "bob"}, {"t": "note", "v": "Second"}])
        self.assertIn("holds a note and names no receiver", alice.cli("check").stdout)
        self.press(alice, "none", to=["bob"], text="Second", draft={"v": "Second", "to": None})
        self.assertNotIn("names no receiver", alice.cli("check").stdout)  # that one is out

    def leave(self, port, member_id):
        """The member leaves before the sender's outbox goes, and the hub starts with it gone."""
        removed = self.hub.command("remove", member_id)
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.hub.process = subprocess.Popen([sys.executable, str(HUB), "serve", "--data", str(self.hub.root), "--port", str(port), "--host", "127.0.0.1"], stdout=subprocess.DEVNULL)

    def test_one_who_left_does_not_stop_the_note_for_the_rest(self):
        alice, bob, cara = self.three()
        self.note_ask(alice, "wait")
        self.note_ask(alice, "fyi")
        self.note_ask(alice, "gone")
        ask = lambda item_id: alice.docs("items")[item_id]["data"]
        port = self.hub.port
        self.hub.stop()
        waits = self.press(alice, "wait", to=["bob", "cara"], first=True)
        fyi = self.press(alice, "fyi", to=["bob", "cara"], waits=False, first=True)
        gone = self.press(alice, "gone", to=["cara"], text="For Cara", first=True)
        self.assertEqual(ask("gone")["status"], "closed")
        self.leave(port, "cara")
        self.assertTrue(wait_until(lambda: alice.call("GET", "/api/ping")[1]["team"]["outbox"] == 0, 70))
        self.assertTrue(wait_until(lambda: {"note-" + waits["noteId"], "note-" + fyi["noteId"]} <= set(self.incoming(bob)), 20))
        self.assertEqual([(ask(key)["status"], ask(key)["sent"]["to"], ask(key)["sent"]["missed"]) for key in ("wait", "fyi")], [("closed", "Bob", ["Cara"])] * 2)
        wait = alice.docs("items")["reply-" + waits["noteId"]]["data"]
        self.assertEqual((wait["status"], [member["name"] for member in board_notes.still_owe(wait["note"])], wait["note"]["status"]["cara"]["left"]), ("waiting", ["Bob"], True))
        self.assertIn("Cara did not get the note: no longer on the team.", [line["text"] for line in self.talk(alice, "w12", kind="note")])
        # Nobody is left for the third: its ask is open again, with nothing said to be sent.
        self.assertEqual((ask("gone")["status"], ask("gone")["sent"], ask("gone")["sentNotes"], ask("gone")["choice"]), ("open", None, [], None))
        self.assertNotIn("reply-" + gone["noteId"], alice.docs("items"))
        self.assertTrue(any(line["text"].startswith("Not delivered: ") and "not on the team: cara" in line["text"] for line in self.talk(alice, "w12", who="board")))
        self.assertNotEqual(self.press(alice, "gone", to=["bob"], text="For Cara")["noteId"], gone["noteId"])

    def test_everyone_needs_somebody(self):
        alice = self.joined("Alice")
        self.assertTrue(wait_until(lambda: len(alice.call("GET", "/api/team")[1]["members"] or []) == 1, 10))
        self.put(alice, "w12", no=12, title="Release", state="you")
        self.note_ask(alice, to="all")
        self.assertIn("nobody else is on the team", self.refused(alice, "/api/team/send-item", {"inTeam": self.in_team(alice), "item": "ask", "how": "board", "text": "Out", "to": "all"}, 409))
        self.assertEqual(alice.docs("items")["ask"]["data"]["status"], "open")

    def test_check_names_the_drafts_that_cannot_go_out(self):
        alice, _, _ = self.three()
        self.note_ask(alice, "a", to=None)
        self.note_ask(alice, "b", title="Send Bob the note", to=None, blocks=[{"t": "code", "v": LETTER}])
        self.note_ask(alice, "c")
        self.note_ask(alice, "d", to=None, status="closed")
        found = alice.cli("check").stdout
        self.assertEqual([line.split(":")[0] for line in found.splitlines() if "note" in line],
                         ["W12-A1 holds a note and names no receiver", "W12-A2 asks to send a text that stands in a code block"])
        fields = {"stream": "w12", "kind": "action", "askedBy": "claude", "title": "Tell them", "status": "open", "blocks": [{"t": "note", "v": "Out"}]}
        self.assertIn("W12-A5 holds a note and names no receiver", alice.cli("set", "items", "e", "--data", json.dumps(fields)).stderr)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    team, board = test_team3_page.PageChromeTest.team, test_page_0430.PageTest.board

    LOOK = """
const ask = (id) => byId("src-w1-i" + id), sends = []; window.board.team.sendItem = async (body) => { sends.push(body); return { sent: { at: "2026-12-22T14:42:00Z", to: "X", by: body.how, waits: body.waits } }; };
const ticked = (id) => chosenFor("draft-" + id), box = (id) => { const send = byId("noteboard-" + id); return send ? [ticked(id), send.disabled, byId("noteself-" + id).disabled] : null; };
byId("head-w1").click(); await wait(50);
"""

    def held(self, id, **more):
        return item(id, "w1", **dict({"blocks": [{"t": "p", "v": "Draft:"}, {"t": "note", "v": NOTE}]}, **more))

    def test_every_kind_of_ask_shows_the_box_with_its_receivers_chosen(self):
        drafts = [self.held("one", kind="action", to="alice"), self.held("some", kind="decision", options=["A", "B"], to=["alice", "cara"]), self.held("every", kind="question", to="all"),
                  self.held("none", kind="question"), self.held("strange", kind="decision", to=["Mia", "alice"]), self.held("mine", to="bob"),
                  self.held("read", options=["Read"], finish=True), self.held("answered", status="answered", choice="A", to="alice"), self.held("closed", status="closed", to="alice"),
                  item("plain", "w1", to="alice", blocks=[{"t": "p", "v": "No note"}])]
        script = self.LOOK + """
const result = { boxes: {} }; openFolds.add("closed-w1"); render();
for (const i of state.items) result.boxes[i.id] = box(i.id);
result.strange = ask("strange").textContent.includes("Mia is not on the team: copy the note and send it another way.Copy"); result.others = [...document.querySelectorAll(".teamform")].filter(f => f.textContent.includes("is not on the team")).length;
result.wide = document.documentElement.scrollWidth - innerWidth; finish(result);"""
        fixture = self.board([card("w1", 1, "you")], drafts)
        result = self.probe(fixture, script)
        self.assertEqual(result["boxes"], {"one": [["Alice"], False, False], "some": [["Alice", "Cara"], False, False], "every": [["Everyone"], False, False], "none": [[], True, False],
                                           "strange": [["Alice"], False, False], "mine": [[], True, False], "read": None, "answered": None, "closed": None, "plain": None})
        self.assertEqual((result["strange"], result["others"]), (True, 1))
        small = probe_in_frame(self, 390, fixture, script, ["--virtual-time-budget=20000"])
        self.assertEqual((small["boxes"], small["wide"] <= 0), (result["boxes"], True))

    def test_the_person_chooses_who_gets_it(self):
        result = self.probe(self.board([card("w1", 1, "you")], [self.held("q", kind="question", to="alice"), self.held("none", n=2), self.held("strange", n=3, to="Mia")]), self.LOOK + """
const result = {};
sendTo("draft-q", "Alice", "Cara"); result.two = box("q")[0]; result.focus = document.activeElement.id; sendTo("draft-q", "Everyone"); result.all = box("q")[0]; sendTo("draft-q", "Cara"); result.one = box("q")[0]; sendTo("draft-q", "Alice", "Cara"); type(byId("note-q"), "  "); result.empty = box("q"); type(byId("note-q"), "My words");
// Who was chosen stays over a reload, and someone who left the team is no receiver.
keepDrafts(); delete drafts.q; readDrafts(); render(); result.reload = box("q");
const cara = team.members.pop(); render(); result.left = box("q")[0]; team.members.push(cara); render();
byId("noteboard-q").click(); await wait(50); byId("noteboard-none").click(); await wait(30);
navigator.clipboard.writeText = async (text) => { calls.push(["copied", text]); };
byId("notecopy-strange-Mia").click(); await wait(30); result.copy = byId("notecopy-strange-Mia").textContent; result.still = !!byId("noteself-strange"); byId("noteself-strange").click(); await wait(50);
result.words = [sentWords({ to: "", by: "self", at: 0 }), sentWords({ to: "Alice, Cara", by: "board", at: 0, waits: true })];
finish(Object.assign(result, { sends: sends.map(({ draft, keepOpen, ...body }) => body) }));""")
        self.assertEqual((result["two"], result["focus"], result["one"], result["all"]), (["Alice", "Cara"], "to-draft-q", ["Cara"], ["Everyone"]))
        self.assertEqual((result["empty"], result["reload"], result["left"]), ([["Cara", "Alice"], True, True], [["Cara", "Alice"], False, False], ["Alice"]))
        self.assertEqual(result["sends"], [{"item": "q", "to": ["cara", "alice"], "text": "My words", "how": "board", "waits": True, "first": True}, {"item": "strange", "to": [], "text": NOTE, "how": "self", "waits": True}])
        self.assertEqual((result["copy"], result["still"], [c[1] for c in result["calls"] if c[0] == "copied"]), ("Copied", True, [NOTE, NOTE]))
        self.assertEqual((result["words"][0].startswith("You send it yourself, since "), result["words"][1][:20]), (True, "Sent to Alice, Cara "))

    def test_the_option_and_a_half_typed_answer_stay_when_the_note_goes_out(self):
        decision = self.held("dec", kind="decision", options=["Ship", "Wait"], to="alice")
        result = self.probe(self.board([card("w1", 1, "you")], [decision, self.held("half", n=2, to="alice")]), self.LOOK + """
const goes = (id) => { window.board.team.sendItem = async (body) => { sends.push(body); const sent = { at: "2026-12-22T14:05:00Z", to: "Alice", by: body.how, waits: true, draft: body.draft }; Object.assign(state.items.find(i => i.id === id), { sentNotes: [sent], sent }); return { sent, open: true }; }; };
const result = {}, option = () => [...ask("dec").querySelectorAll(".opt")].filter(b => b.textContent === "Ship")[0];
option().click(); type(byId("reply-dec"), "After lunch"); goes("dec"); byId("noteboard-dec").click(); await wait(50);
result.dec = [option().getAttribute("aria-pressed"), byId("reply-dec").value, box("dec"), ask("dec").querySelector(".wait").textContent]; keepDrafts(); delete drafts.dec; readDrafts(); render(); result.reload = [option().getAttribute("aria-pressed"), byId("reply-dec").value];
button(ask("dec"), "Answer Claude").click(); await wait(50);
type(byId("reply-half"), "One thing first"); goes("half"); byId("noteboard-half").click(); await wait(50); result.half = byId("reply-half").value;
finish(Object.assign(result, { keep: sends.map(s => s.keepOpen) }));""")
        self.assertEqual(result["dec"][:3], ["true", "After lunch", None])
        self.assertRegex(result["dec"][3], r"^Sent to Alice at 14:05, and you wait for an answer\.$")
        self.assertEqual((result["reload"], result["half"], result["keep"]), (["true", "After lunch"], "One thing first", [True, True]))
        self.assertEqual([(write["data"]["choice"], write["data"]["reply"]) for name, writes in result["calls"] if name == "batch" for write in writes if write.get("doc_id") == "dec"], [("Ship", "After lunch")])

    def test_what_was_done_with_an_older_draft_does_not_hold_for_the_new_one(self):
        result = self.probe(self.board([card("w1", 1, "you")], [self.held("q", to="alice"), self.held("ticks", n=2, to="alice"), self.held("untouched", n=3, to="alice")]), self.LOOK + """
const result = {}, change = (id, v, to) => { Object.assign(state.items.find(i => i.id === id), { blocks: [{ t: "note", v }], to }); render(); }, line = (id) => ask(id).textContent.includes("Claude changed this note, look at it again");
sendTo("draft-q", "Alice", "Cara"); type(byId("note-q"), "My own words"); byId("fyi-q").click(); sendTo("draft-ticks", "Alice", "Cara"); result.before = [box("q")[0], line("q")];
change("q", "For Cara only", "cara"); change("ticks", "New words", "alice"); change("untouched", "Other words", "cara");
const look = (id) => [box(id)[0], byId("note-" + id).value, byId("waits-" + id).checked, line(id)];
result.after = { q: look("q"), ticks: look("ticks"), untouched: look("untouched") }; result.shows = ask("q").textContent.includes("For Cara only");
keepDrafts(); for (const id of ["q", "ticks"]) delete drafts[id]; readDrafts(); render(); result.reload = look("q");
// Changed while the page was closed.
keepDrafts(); delete drafts.q; state.items.find(i => i.id === "q").to = "alice"; readDrafts(); render(); result.later = look("q");
type(byId("note-q"), "Looked at"); render(); result.looked = line("q"); byId("noteboard-q").click(); await wait(50);
finish(Object.assign(result, { sends }));""")
        self.assertEqual(result["before"], [["Alice", "Cara"], False])
        self.assertEqual(result["after"], {"q": [["Cara"], "My own words", True, True], "ticks": [["Alice"], "New words", True, True], "untouched": [["Cara"], "Other words", True, False]})
        self.assertEqual((result["shows"], result["reload"], result["later"], result["looked"]), (True, [["Cara"], "My own words", True, True], [["Alice"], "My own words", True, True], False))
        self.assertEqual((result["sends"][0]["draft"], result["sends"][0]["text"]), ({"n": 0, "v": "For Cara only", "to": "alice"}, "Looked at"))

    def test_each_note_has_its_own_box(self):
        blocks = [{"t": "h", "v": "For Alice"}, {"t": "note", "v": "First"}, {"t": "h", "v": "For Cara and Mia"}, {"t": "note", "v": "Second", "to": ["cara", "Mia"]}]
        gone = {"at": "2026-12-22T14:05:00Z", "to": "Alice", "by": "board", "waits": False, "missed": ["Cara"], "draft": {"v": "First", "to": "alice"}}
        items = [self.held("two", to="alice", blocks=blocks), self.held("half", n=2, to="alice", blocks=blocks, sent=gone, sentNotes=[gone]),
                 self.held("done", n=3, to="alice", blocks=blocks, status="closed", sent=gone, sentNotes=[gone, dict(gone, to="Dan", missed=None)])]
        fixture, script = self.board([card("w1", 1, "you")], items), self.LOOK + """
const result = {}, second = () => [ticked("two/1"), byId("note-two/1").value];
result.order = [...ask("two").querySelectorAll("h4, .teamform")].map(e => e.tagName === "H4" ? e.textContent : e.querySelector("textarea").value); result.second = second(); result.mia = ask("two").textContent.split("Mia is not on the team").length;
sendTo("draft-two/1", "Alice", "Cara"); type(byId("note-two/1"), "Second, mine"); render(); result.own = [second(), ticked("two"), byId("note-two").value];
keepDrafts(); delete drafts.two; readDrafts(); render(); result.reload = second();
byId("noteboard-two/1").click(); await wait(50);
result.half = [!!byId("note-half"), byId("note-half/1").value, ask("half").querySelector(".wait").textContent]; openFolds.add("closed-w1"); render(); result.done = [...ask("done").querySelectorAll(".wait")].map(l => l.textContent);
result.wide = document.documentElement.scrollWidth - innerWidth; finish(Object.assign(result, { sends }));"""
        result = self.probe(fixture, script)
        self.assertEqual((result["order"], result["second"], result["mia"]), (["For Alice", "First", "For Cara and Mia", "Second"], [["Cara"], "Second"], 2))
        self.assertEqual((result["own"], result["reload"]), ([[["Cara", "Alice"], "Second, mine"], ["Alice"], "First"], [["Cara", "Alice"], "Second, mine"]))
        self.assertEqual([(s["to"], s["text"], s["draft"]) for s in result["sends"]], [(["cara", "alice"], "Second, mine", {"n": 1, "v": "Second", "to": ["cara", "Mia"]})])
        missed = "Sent to Alice at 14:05 as an FYI: nothing waits. Cara did not get it: no longer on the team."
        self.assertEqual((result["half"], result["done"]), ([False, "Second", missed], [missed, "Sent to Dan at 14:05 as an FYI: nothing waits."]))
        self.assertLessEqual(probe_in_frame(self, 390, fixture, script, ["--virtual-time-budget=20000"])["wide"], 0)

    def test_everyone_with_nobody_else_sends_nothing(self):
        fixture = self.board([card("w1", 1, "you")], [self.held("q", to="all")])
        fixture["team"]["members"] = [m for m in fixture["team"]["members"] if m["id"] == "bob"]
        result = self.probe(fixture, self.LOOK + """
sendingTo["about:x"] = { to: "all", text: "Hello", waits: true, about: {} }; finish({ box: box("q"), form: button(sendForm("about:x"), "Send to everyone").disabled, choice: byId("to-draft-q").disabled });""")
        self.assertEqual((result["box"], result["form"], result["choice"]), ([["Everyone"], True, False], True, True))

    def test_a_board_without_a_team_copies_it(self):
        fixture = self.board([card("w1", 1, "you")], [self.held("q", to="alice")])
        fixture.pop("team")
        result = self.probe(fixture, self.LOOK + "finish({ box: box('q'), copy: buttons(ask('q')).includes('Copy'), text: ask('q').textContent.includes('Tell me when you have it.') });")
        self.assertEqual((result["box"], result["copy"], result["text"]), (None, True, True))


if __name__ == "__main__":
    unittest.main()
