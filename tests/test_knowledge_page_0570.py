"""Tests of the page with what the person keeps (0.57.0): Keep this at its three places, the drawer, an entry with its older versions, and the form of
a draft. The whole page in headless Chrome, with entries made by the code that makes the real ones.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_knowledge_page_0570.py
"""

import json
import unittest
from unittest import mock

from test_board import CHROME
from test_knowledge_0570 import PLACES, RULE, FilesCase, words
from test_layout_0380 import card, probe_in_frame
from test_notes_page_0550 import ALICE, AT
from test_one_box_0560 import BoxCase
from test_page_0430 import item

import board_keep
import board_knowledge

FROM = {"fromCard": "W1", "fromStream": "w1", "fromItem": "d1", "fromBy": "you", "fromDate": "2026-12-20", "fromWords": ""}


def said(line_id, who="you", stream="w1", **more):
    return dict({"id": line_id, "stream": stream, "item": "", "who": who, "kind": "note", "text": "Never on a Friday.", "at": AT}, **more)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class KnowledgeCase(FilesCase):
    probe, team, board = BoxCase.probe, BoxCase.team, BoxCase.board

    HELPERS = """
const sentKnow = []; let refuseKnow = null, answerKnow = () => ({});
let drawer = __DRAWER__; const whole = __WHOLE__;
window.board.knowledge = async (name) => JSON.parse(JSON.stringify(name ? whole[name] : drawer)); window.board.onKnowledge = () => {};
window.board.keepKnowledge = async (body) => { sentKnow.push(body); if (refuseKnow) { const e = refuseKnow; refuseKnow = null; throw e; } return answerKnow(body); };
await readKnowledge();
const dialog = byId("knowDialog"), inside = () => byId("knowBody").textContent, val = (id) => byId(id).value, click = async (id) => { byId(id).click(); await wait(40); };
const escape_ = async () => { dialog.dispatchEvent(new Event("cancel", { cancelable: true })); await wait(30); }, wrong = () => byId("knowWrong").hidden ? "" : byId("knowWrong").textContent;
const keeps = () => Object.fromEntries([...document.querySelectorAll('[id^="keep-"]')].map(b => [b.id, b.getAttribute("aria-label") || b.textContent])), openAll = async () => { for (const s of state.streams) expanded[s.id] = true; openedStates.add("done"); openFolds.add("closed-w1"); render(); await wait(30); };
"""

    def save(self, source=None, project=None, name=None, base=None, **more):
        return board_knowledge.save(words(**more), project or self.shop, name=name, base=base, source=dict(FROM, fromWorkspace=board_knowledge.workspace_of(self.shop), **(source or {})))

    def draft(self, asked="", written=False, entry="", base=None, **fields):
        draft = {"id": board_knowledge.new_id(), "workspace": board_knowledge.workspace_of(self.shop), "at": AT, "source": dict(FROM, fromWorkspace=board_knowledge.workspace_of(self.shop)), "entry": entry, "asked": asked, "written": written,
                 "fields": dict({"title": "Which page first?", "description": "", "text": "Decided: Card", "tags": [], "kind": "decision", "scope": "workspace"}, **fields)}
        with board_knowledge.locked():
            return board_knowledge.write_draft(dict(draft, **({"base": base} if base else {})))

    def helpers(self):
        whole = {entry["name"]: board_keep.one(entry["name"], self.shop) for entry in board_knowledge.listing()}
        return self.HELPERS.replace("__DRAWER__", json.dumps(board_keep.listing(self.shop))).replace("__WHOLE__", json.dumps(whole))

    def look(self, fixture, script, **how):
        return self.probe(fixture, self.helpers() + script, **how)


class PlacesTest(KnowledgeCase):
    def test_the_page_offers_what_the_server_takes(self):
        """The same cases as in test_knowledge_0570."""
        result = self.look(self.cards(), "const places = " + json.dumps(PLACES) + ", rules = { decision: isDecided, card: isFinished, line: isKeepable }; finish(Object.fromEntries(Object.entries(places).map(([name, cases]) => [name, cases.map(([what]) => rules[name](what))])));")
        for name, cases in PLACES.items():
            for (what, stands), found in zip(cases, result[name]):
                self.assertIs(found, stands, (name, what))

    def test_an_answered_ask_that_a_session_set_to_done_can_be_kept(self):
        result = self.look(self.board([card("w1", 1, "idle")], [item("d1", "w1", kind="decision", status="done", title="Which page first?", choice="Card")]), """
await openAll(); byId("tab-needs-w1").click(); await wait(40); finish({ keeps: keeps() });
""")
        self.assertEqual(result["keeps"], {"keep-w1-d1": "Keep this"})

    def test_a_refusal_stands_at_the_button_until_the_next_press(self):
        """A line at the top of the page for four seconds is not seen on a card further down."""
        talk = [said("t1")]
        result = self.look(self.board([card("w1", 1, "idle"), card("w2", 2, "done")], [item("d1", "w1", kind="decision", status="closed", choice="Card")], talk=talk), """
await openAll(); byId("tab-needs-w1").click(); await wait(40); const result = {}, at = (id) => { const line = byId(id).nextElementSibling; return line && line.getAttribute("role") === "alert" ? line.textContent : ""; };
for (const id of ["keep-w1-d1", "keep-w2-", "keep-w1-t1"]) {
  if (id.endsWith("t1")) { byId("tab-talk-w1").click(); await wait(40); }
  refuseKnow = new Error("Not kept: the text looks like it holds a GitHub token. Take it out first"); await click(id); result[id] = [at(id), document.querySelectorAll('.keepwrong').length, byId("err").hidden];
}
await wait(5000); render(); result.stays = at("keep-w1-t1"); const away = new Error("no answer"); away.noAnswer = true; refuseKnow = away; await click("keep-w1-t1"); result.away = at("keep-w1-t1"); refuseKnow = new TypeError("Failed to fetch"); await click("keep-w1-t1"); result.down = at("keep-w1-t1") === SERVER_DOWN;
answerKnow = () => ({ draft: { id: "x", version: "v", fields: { title: "", description: "a", text: "", tags: [], kind: "rule", scope: "me" }, source: {} } }); await click("keep-w1-t1"); result.gone = [dialog.open, document.querySelectorAll('.keepwrong').length]; finish(result);
""")
        words_ = "Not kept: the text looks like it holds a GitHub token. Take it out first."
        self.assertEqual([result[key] for key in ("keep-w1-d1", "keep-w2-", "keep-w1-t1")], [[words_, 1, True]] * 3)
        self.assertEqual((result["stays"], bool(result["away"]), result["down"], result["gone"]), (words_, True, True, [True, 0]))

    def cards(self):
        items = [item("d1", "w1", kind="decision", status="closed", title="Which page first?", choice="Card"), item("d2", "w1", kind="decision", status="answered", choice="Yes", n=2), item("d3", "w1", kind="decision", n=3, options=["A"]),
                 item("q1", "w1", kind="question", status="closed", reply="Yes", n=4)]
        talk = [said("t1"), said("t2", "claude", kind="chat"), said("t3", "team", by=ALICE, passedOn=None), said("t4", "team", by=ALICE, passedOn=AT), said("t5", "board"), said("t6", kind="click")]
        return self.board([card("w1", 1, "you"), card("w2", 2, "done"), card("w3", 3, "idle")], items, talk=talk)

    def test_it_stands_at_an_answered_decision_a_finished_card_and_a_line(self):
        result = self.look(self.cards(), """
await openAll(); byId("tab-needs-w1").click(); await wait(40); const result = { needs: keeps() }; byId("tab-talk-w1").click(); await wait(40); showLines("w1", "all"); result.talk = keeps(); finish(result);
""")
        self.assertEqual(result["needs"], {"keep-w1-d1": "Keep this", "keep-w1-d2": "Keep this", "keep-w2-": "Keep this"})
        self.assertEqual(result["talk"], {"keep-w1-t1": "Keep this", "keep-w1-t2": "Keep this", "keep-w1-t4": "Keep this", "keep-w2-": "Keep this"})  # no words a teammate has not passed on

    def test_what_is_kept_already_or_begun_leads_there(self):
        self.save(title="Card first")
        self.draft()
        drafted = board_knowledge.drafts()[0]
        with board_knowledge.locked():
            board_knowledge.write_draft(dict(drafted, source=dict(drafted["source"], fromItem="d2")))
        result = self.look(self.cards(), """
await openAll(); byId("tab-needs-w1").click(); await wait(40); const result = { keeps: keeps() }; await click("keep-w1-d1"); result.entry = [dialog.open, byId("knowTitle").textContent]; await click("knowClose"); result.focus = [dialog.open, document.activeElement.id];
await click("keep-w1-d2"); result.draft = [byId("knowTitle").textContent, val("knowName"), sentKnow.length]; finish(result);
""")
        self.assertEqual((result["keeps"]["keep-w1-d1"], result["keeps"]["keep-w1-d2"]), ("Kept: Card first", "Keep this (draft)"))
        self.assertEqual((result["entry"], result["focus"], result["draft"]), ([True, "Card first"], [False, "keep-w1-d1"], ["Keep this", "Which page first?", 0]))

    def test_an_older_server_and_a_viewer_see_nothing_of_it(self):
        result = self.look(self.cards(), """
await openAll(); const route = window.board.knowledge, result = { there: [Object.keys(keeps()).length > 0, byId("knowSec").hidden] }; window.board.knowledge = undefined; render(); result.older = [Object.keys(keeps()).length, byId("knowSec").hidden];
window.board.knowledge = route; state.canWrite = false; render(); result.viewer = [Object.keys(keeps()).length, byId("knowSec").hidden]; finish(result);
""")
        self.assertEqual((result["there"], result["older"], result["viewer"]), ([True, False], [0, True], [0, True]))


class FormTest(KnowledgeCase):
    ONE = property(lambda self: self.board([card("w1", 1, "you")], [item("d1", "w1", kind="decision", status="closed", title="Which page first?", choice="Card")]))

    def test_a_press_makes_the_draft_and_the_yes_keeps_it(self):
        draft = self.draft()
        board_knowledge.drop_draft(draft["id"])
        entry = self.save(title="Card first", kind="decision")
        board = board_keep.listing(self.shop)
        empty = dict(board, entries=[])
        result = self.look(self.ONE, "drawer = " + json.dumps(empty) + "; await readKnowledge(); const draft = " + json.dumps(draft) + "; answerKnow = (body) => body.action === 'keep' ? { draft } : { entry: whole['" + entry["name"] + """'].entry };
await openAll(); byId("tab-needs-w1").click(); await wait(40); await click("keep-w1-d1"); const result = { title: byId("knowTitle").textContent, fields: ["knowName", "knowSentence", "knowText", "knowTags"].map(val), focus: document.activeElement.id, off: byId("knowSave").disabled, words: byId("knowSave").textContent, asked: !!byId("knowAsked") };
type(byId("knowSentence"), "The card page first, since most pay so."); result.on = byId("knowSave").disabled; type(byId("knowTags"), "Payment, shop"); await click("knowkind-rule") ; result.rule = [byId("knowSave").textContent, inside().includes("is given a rule at its start")]; await click("knowscope-me");
drawer = """ + json.dumps(board) + """; await click("knowSave"); result.after = [byId("knowTitle").textContent, inside().startsWith("Kept."), sessionStorage.getItem(KNOW_TYPED)]; finish(Object.assign(result, { sent: sentKnow }));
""")
        self.assertEqual((result["title"], result["fields"], result["focus"]), ("Keep this", ["Which page first?", "", "Decided: Card", ""], "knowSentence"))
        self.assertEqual((result["off"], result["on"], result["words"], result["asked"], result["rule"]), (True, False, "Keep it", False, ["Keep this rule", True]))
        self.assertEqual(result["sent"], [{"action": "keep", "card": "w1", "item": "d1"}, {"action": "save", "draft": draft["id"], "version": draft["version"], "fields": {"title": "Which page first?", "description": "The card page first, since most pay so.", "text": "Decided: Card", "tags": "Payment, shop", "kind": "rule", "scope": "me"}}])
        self.assertEqual(result["after"], ["Card first", True, "{}"])

    def test_other_words_of_the_agent_stand_beside_the_form_until_the_person_takes_them(self):
        """The person has read a rule for this workspace, and a moment before the press the session writes another one, for everywhere."""
        draft = self.draft(asked="Claude", title="", description="Never deploy on a Friday.", text="", kind="rule")
        with board_knowledge.locked():
            written = board_knowledge.write_draft(dict(draft, written=True, fields=dict(draft["fields"], description="Deploy on a Friday when the tests are green.", scope="me", tags=["deploy"])))
        with board_knowledge.locked():
            board_knowledge.write_draft(draft)
        result = self.look(self.ONE, """
await openAll(); byId("knowFold").open = true; await wait(40); await click("knowdraft-""" + draft["id"] + """"); const pressed = (id) => byId(id).getAttribute("aria-pressed"), form = () => [val("knowName"), val("knowSentence"), pressed("knowscope-me"), val("knowTags")], result = { asked: byId("knowAsked").textContent, first: form() }; byId("knowText").focus();
drawer.drafts = [""" + json.dumps(written) + """]; await readKnowledge(); await wait(30); result.form = form(); result.focus = document.activeElement.id; result.news = [byId("knowNews").querySelector("span").textContent, !!byId("knowOther")]; await click("knowShow"); result.said = byId("knowOther").textContent; answerKnow = () => { throw new Error("stop"); }; await click("knowSave");
await click("knowTake"); result.taken = form(); result.before = byId("knowOther").textContent; await click("knowTake"); result.back = form(); await click("knowLeave"); result.left = !!byId("knowOther"); await click("knowSave");
drawer.drafts = []; await readKnowledge(); await wait(30); result.gone = byId("knowNews").textContent; finish(Object.assign(result, { sent: sentKnow.map(b => [b.version, b.fields.description, b.fields.scope]) }));
""")
        seen = ["", "Never deploy on a Friday.", "false", ""]
        self.assertEqual(result["news"], ["Claude wrote other words for this draft.", False])
        self.assertIn("Claude was asked for a title, a sentence and tags, and writes them when it is through with what it does.", result["asked"])
        self.assertEqual((result["first"], result["form"], result["focus"]), (seen, seen, "knowText"))
        for part in ("Claude wrote other words for this draft.", "Where it holdsEverywhere, for me", "SentenceDeploy on a Friday when the tests are green.", "Tagsdeploy"):
            self.assertIn(part, result["said"])
        self.assertEqual((result["taken"], result["back"], result["left"]), (["", "Deploy on a Friday when the tests are green.", "true", "deploy"], seen, False))
        self.assertIn("SentenceNever deploy on a Friday.", result["before"])
        self.assertEqual(result["sent"], [[written["version"], "Never deploy on a Friday.", "workspace"]] * 2)
        self.assertEqual(result["gone"], "This draft was kept or thrown away on another page.")

    def test_a_proposal_keeps_its_words_when_the_entry_changed_meanwhile(self):
        entry = self.save(title="Ask first")
        draft = self.draft(entry=entry["name"], base=entry["hash"], title="Ask first", description="Ask twice.", text="Proposed", kind="rule", scope="me")
        result = self.look(self.ONE, """
await openAll(); byId("knowFold").open = true; await wait(40); await click("knowdraft-""" + draft["id"] + """"); const held = whole["ask-first"]; Object.assign(held.entry, { tags: ["new"], hash: "new" });
refuseKnow = new Error("This entry changed meanwhile, on another board or in its file. Your words are still here: look at the entry again"); await click("knowSave"); const result = { form: [val("knowSentence"), val("knowText")], now: inside().includes("The entry as it is now") };
answerKnow = () => held; await click("knowSave"); finish(Object.assign(result, { sent: sentKnow.map(b => [b.base, b.fields.description, b.fields.text]) }));
""")
        self.assertEqual((result["form"], result["now"]), (["Ask twice.", "Proposed"], True))
        self.assertEqual(result["sent"], [[entry["hash"], "Ask twice.", "Proposed"], ["new", "Ask twice.", "Proposed"]])

    def test_escape_while_the_server_answers_leaves_the_dialog_and_no_words(self):
        entry = self.save(title="Titled")
        result = self.look(self.ONE, """
byId("knowFold").open = true; await wait(40); await click("knowNew"); type(byId("knowSentence"), "Titled one"); let free; answerKnow = () => new Promise(done => { free = () => done(whole["titled"]); }); byId("knowSave").click(); await wait(20); await escape_(); const result = { open: dialog.open };
free(); await wait(60); result.after = byId("knowTitle").textContent; await click("knowClose"); await click("knowNew"); result.fresh = val("knowSentence"); finish(result);
""")
        self.assertEqual((result["open"], result["after"], result["fresh"]), (True, "Titled", ""))

    def test_what_was_typed_stays_after_escape_and_over_a_reload_until_it_is_thrown_away(self):
        draft = self.draft()
        result = self.look(self.ONE, """
const id = "knowdraft-""" + draft["id"] + """", phase = sessionStorage.getItem("phase"); await openAll(); byId("knowFold").open = true; await wait(40);
if (!phase) { await click(id); type(byId("knowSentence"), "Half a sen"); await escape_(); sessionStorage.setItem("closed", String(dialog.open)); sessionStorage.setItem("phase", "1"); location.reload(); await wait(9000); return; }
await click(id); const result = { closed: sessionStorage.getItem("closed"), typed: val("knowSentence"), title: val("knowName") }; await click("knowDrop"); result.dropped = [dialog.open, sessionStorage.getItem(KNOW_TYPED)]; finish(Object.assign(result, { sent: sentKnow }));
""")
        self.assertEqual((result["closed"], result["typed"], result["title"], result["dropped"]), ("false", "Half a sen", "Which page first?", [False, "{}"]))
        self.assertEqual(result["sent"], [{"action": "drop", "draft": draft["id"]}])

    def test_a_refusal_is_said_and_a_change_of_somebody_else_is_shown_before_the_next_press(self):
        entry = self.save()
        result = self.look(self.ONE, """
byId("knowFold").open = true; await wait(40); await click("know-""" + entry["name"] + """"); await click("knowEdit"); type(byId("knowSentence"), "Mine"); refuseKnow = new Error("Not kept: the sentence looks like it holds a GitHub token. Take it out first"); await click("knowSave");
const result = { secret: [wrong(), val("knowSentence")], name = 0 } = {}; finish(result);
""".replace("const result = { secret: [wrong(), val(\"knowSentence\")], name = 0 } = {};", """const result = { secret: [wrong(), val("knowSentence")] }, held = whole[""" + json.dumps(entry["name"]) + """];
Object.assign(held.entry, { description: "Theirs", text: "Their reason", hash: "new" }); refuseKnow = new Error("This entry changed meanwhile, on another board or in its file. Your words are still here: look at the entry again"); await click("knowSave");
result.changed = [wrong().slice(0, 28), inside().startsWith("The entry as it is nowTheirs"), val("knowSentence"), val("knowText")]; answerKnow = () => held; await click("knowSave"); result.sent = sentKnow.map(b => [b.action, b.name, b.base, b.fields.description, b.fields.text]);"""))
        self.assertEqual(result["secret"], ["Not kept: the sentence looks like it holds a GitHub token. Take it out first.", "Mine"])
        self.assertEqual(result["changed"], ["This entry changed meanwhile", True, "Mine", "Their reason"])  # what the person did not write in takes the words of now
        self.assertEqual(result["sent"], [["save", entry["name"], entry["hash"], "Mine", RULE["text"]]] * 2 + [["save", entry["name"], "new", "Mine", "Their reason"]])


class DrawerTest(KnowledgeCase):
    def fixture(self):
        return self.board([card("w1", 1, "idle"), card("w2", 2, "done")], [])

    def test_an_entry_shows_its_words_where_they_come_from_and_older_ones(self):
        first = self.save({"fromWords": "Avery"}, title="Ask first", description="Ask before a release.")
        self.save(name=first["name"], base=first["hash"], title="Ask first", description="Ask twice before a release.")
        result = self.look(self.fixture(), """
byId("knowFold").open = true; await wait(40); await click("know-ask-first"); const result = { text: inside(), buttons: buttons(byId("knowDo")) }; dialog.querySelector("details").open = true; await click("knowtake-1");
result.again = [byId("knowTitle").textContent, val("knowSentence"), byId("knowSave").textContent]; answerKnow = () => whole["ask-first"]; await click("knowSave"); await click("knowIce"); result.sent = sentKnow.map(b => [b.action, b.base]);
[...byId("knowBody").querySelectorAll("button")].find(b => b.textContent.startsWith("W1")).click(); await wait(40); result.card = [dialog.open, expanded.w1]; finish(result);
""")
        now = board_knowledge.read(first["name"])["hash"]
        for part in ("Ask twice before a release.", "Why: the pictures have no copy.", "For you, everywhere, tags: files, web shop", "From W1", "There are words of Avery on that card", "Older versions 1", "Version 1, "):
            self.assertIn(part, result["text"])
        self.assertEqual((result["buttons"], result["again"]), (["Change...", "Put on ice", "Delete...", "Close"], ["Change: Ask first", "Ask before a release.", "Keep these words"]))
        self.assertEqual((result["sent"], result["card"]), ([["save", now], ["ice", now]], [False, True]))

    def test_words_changed_outside_the_board_need_a_new_yes(self):
        entry = self.save(title="Ask first")
        file = self.file(entry["name"])
        file.write_text(file.read_text().replace("Never delete", "Always delete"))
        result = self.look(self.fixture(), """
byId("knowFold").open = true; await wait(40); const result = { row: byId("know-ask-first").textContent }; await click("know-ask-first"); result.text = inside(); answerKnow = () => ({}); await click("knowYes"); finish(Object.assign(result, { sent: sentKnow }));
""")
        self.assertIn("changed outside the board", result["row"])
        self.assertIn("No session is given it: a rule holds only in the words you said yes to.", result["text"])
        self.assertIn("Never delete a file", result["text"])  # the words of before stand among the older versions
        [sent] = result["sent"]
        self.assertEqual((sent["action"], sent["base"], sent["fields"]["description"]), ("save", board_knowledge.read(entry["name"])["hash"], "Always delete a file of the shop without asking."))

    def test_deleting_asks_by_name_and_then_goes_through(self):
        entry = self.save(title="Private")
        self.save(name=entry["name"], base=entry["hash"], title="Private", text="Other")
        now = board_knowledge.read(entry["name"])["hash"]
        result = self.look(self.fixture(), """
byId("knowFold").open = true; await wait(40); await click("know-private"); await click("knowDelete"); const result = { asks: inside(), focus: document.activeElement.id, sent: sentKnow.length }; await click("knowDeleteNo"); result.back = byId("knowTitle").textContent; await click("knowDelete"); await click("knowDeleteYes"); result.open = dialog.open; finish(Object.assign(result, { sent2: sentKnow }));
""")
        self.assertIn("Delete \u201cPrivate\u201d for good, with its 1 older version? Nothing can bring it back.", result["asks"])
        self.assertEqual((result["focus"], result["sent"], result["back"], result["open"]), ("knowDeleteNo", 0, "Private", False))
        self.assertEqual(result["sent2"], [{"action": "delete", "name": "private", "base": now}])

    def test_an_entry_that_is_gone_says_so_in_the_drawer(self):
        self.save(title="Gone")
        result = self.look(self.fixture(), """
byId("knowFold").open = true; await wait(40); const real = window.board.knowledge; window.board.knowledge = async (name) => { if (name) throw new Error("no entry gone"); drawer.entries = []; return real(); }; await click("know-gone"); finish({ said: byId("knowRows").querySelector('[role="alert"]').textContent, open: dialog.open, row: !!byId("know-gone"), top: byId("err").hidden });
""")
        self.assertEqual(result["said"], "No entry gone.")
        self.assertEqual((result["open"], result["row"], result["top"]), (False, False, True))

    def test_words_that_are_title_and_sentence_stand_once(self):
        self.save(title="Ask first.", description="Ask first.", text="")
        result = self.look(self.fixture(), """
byId("knowFold").open = true; await wait(40); const row = document.querySelector(".knowrow"), result = { row: row.textContent }; row.click(); await wait(40); result.entry = [byId("knowTitle").textContent, inside().includes("Ask first.")]; await click("knowEdit"); result.form = [val("knowName"), byId("knowName").placeholder, val("knowSentence"), byId("knowSave").disabled]; finish(result);
""")
        self.assertEqual((result["row"], result["entry"]), ("Ask first.ruleeverywhere", ["Ask first.", False]))
        self.assertEqual(result["form"], ["", "Short name, or empty", "Ask first.", False])

    def test_a_lost_yes_an_unreadable_file_and_a_draft_of_a_moved_folder_say_so(self):
        lost, bad = self.save(title="Lost"), self.save(title="Bad")
        draft = self.draft()
        with board_knowledge.locked():
            board_knowledge.write_draft(dict(draft, id=board_knowledge.new_id(), workspace="/old/shop"))
        self.file(bad["name"]).write_bytes(self.file(bad["name"]).read_bytes() + b"\xff")
        (self.home / "knowledge" / ".approved.json").write_text("{ torn")
        result = self.look(self.fixture(), """
byId("knowFold").open = true; await wait(40); const result = { lost: byId("know-lost").textContent, bad: byId("know-bad").textContent, all: byId("knowRows").textContent }; await click("know-bad"); result.yes = !!byId("knowYes"); await click("knowClose"); await click("know-lost"); result.says = inside(); finish(result);
""")
        self.assertIn("asks for your yes again", result["lost"])
        self.assertIn("its file cannot be read", result["bad"])
        for part in ("The file with your yes to each entry was damaged. It is kept as .approved.damaged-", "of the folder /old/shop, which is not there any more"):
            self.assertIn(part, result["all"])
        self.assertEqual((result["yes"], "The board lost your yes to these words" in result["says"]), (False, True))

    def test_the_drawer_sorts_finds_and_sets_aside(self):
        self.save(title="A rule")
        self.save(title="Index at night", kind="finding", description="The search café.", tags="speed")
        old = self.save(title="Old one", kind="recipe")
        board_knowledge.lay_on_ice(old["name"], old["hash"], True, self.shop)
        self.save(title="Of the other", kind="finding", scope="workspace", project=self.other)
        self.draft()
        result = self.look(self.fixture(), """
const rows = () => [...byId("knowRows").children].filter(e => e.className === "knowrow").map(e => e.querySelector("b").textContent), result = { closed: byId("knowSum").textContent }; byId("knowFold").open = true; await wait(40);
result.all = [rows(), [...byId("knowRows").querySelectorAll("summary")].map(s => s.textContent), [...byId("knowRows").querySelectorAll(".opt")].map(b => b.textContent)]; await click("knowkind-finding"); result.findings = rows(); await click("knowkind-");
type(byId("knowFind"), "CAFE speed"); result.found = rows(); type(byId("knowFind"), "zebra"); result.none = byId("knowRows").querySelector(".empty").textContent; type(byId("knowFind"), "");
await click("knowNew"); result.fresh = [byId("knowTitle").textContent, val("knowName"), document.activeElement.id]; await click("knowLater"); teamOn = true; render(); result.team = byId("knowSec").hidden; teamOn = false; setView("split"); await wait(50); result.split = [byId("splitList").contains(byId("knowSec")), byId("knowSec").nextElementSibling.id];
setView("stacked"); await wait(50); result.back = byId("knowSec").nextElementSibling.id; finish(result);
""")
        self.assertEqual(result["closed"], "Knowledge 2, 1 draft to look at")
        self.assertEqual(result["all"], [["Which page first?", "Index at night", "A rule"], ["On ice 1", "Of other workspaces 1"], ["All 2", "Rules 1", "Decisions 0", "Recipes 0", "Findings 1"]])
        self.assertEqual((result["findings"], result["found"], result["none"]), (["Which page first?", "Index at night"], ["Index at night"], "Nothing here fits."))
        self.assertEqual((result["fresh"], result["team"], result["split"], result["back"]), (["New entry", "", "knowName"], True, [True, "iceSec"], "iceSec"))

    def test_the_page_says_when_rules_do_not_fit(self):
        self.save(title="For all", project=self.other, text="x" * 3000)
        for n in range(6):
            self.save(title="Rule " + str(n), scope="workspace", text="x" * 500)
        big = self.save(title="Big one", kind="finding", scope="workspace", text="x" * 5000)
        with mock.patch.object(board_knowledge, "refuse_full"):   # as a board of another version could leave it
            self.save(name=big["name"], base=big["hash"], title="Big one", kind="rule", scope="workspace", text="x" * 5000)
        result = self.look(self.fixture(), 'byId("knowFold").open = true; await wait(40); finish({ text: byId("knowRows").textContent });')
        self.assertIn("Not every rule fits in what a session is given. 1 rule left out here: Big one.", result["text"])
        self.assertRegex(result["text"], r"Rules: 7, \d\d % of the room in what a session is given\.")

    def test_an_entry_of_another_workspace_is_changed_there(self):
        entry = self.save(title="Of the other", kind="finding", scope="workspace", project=self.other)
        result = self.look(self.fixture(), "openFolds.add('know-others'); byId('knowFold').open = true; await wait(40); await click('know-" + entry["name"] + """'); await click("knowEdit"); const result = { choices: [...byId("knowBody").querySelectorAll('[aria-label="Where it holds"] button')].map(b => [b.textContent, b.getAttribute("aria-pressed")]) };
answerKnow = () => whole['""" + entry["name"] + """']; await click("knowSave"); finish(Object.assign(result, { sent: sentKnow.map(b => [b.elsewhere, b.fields.scope]) }));
""")
        self.assertEqual(result["choices"], [["This workspace", "false"], ["Everywhere, for me", "false"], ["The workspace " + self.other.name, "true"]])
        self.assertEqual(result["sent"], [[True, "workspace"]])


class SizeTest(KnowledgeCase):
    """The dialog and the drawer in each width, in both views and in a low window: nothing is cut, and the buttons can be reached."""

    def test_nothing_is_cut(self):
        entry = self.save(title="A long title of an entry that goes on for a while, up to the most", description="A sentence. " * 30, text="Words " * 600 + "x" * 200, tags="one tag, another tag, a third tag")
        self.draft(description="")
        script = self.helpers() + """
document.documentElement.dataset.theme = "%s"; applySize(%d); parent.document.getElementById("frame").height = %d; await wait(50); setView("%s"); await wait(50); byId("knowFold").open = true; await wait(50); const result = {};
const hit = (id) => { const b = byId(id), r = b.getBoundingClientRect(); return b.contains(document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2)); };
const wrongs = (ids) => { const r = dialog.getBoundingClientRect(), found = []; if (r.left < 0 || r.top < 0 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5) found.push("the dialog leaves the window"); if (byId("knowBody").scrollWidth > byId("knowBody").clientWidth + 1) found.push("too wide inside");
  for (const id of ids) if (!hit(id)) found.push("covered: " + id); if (byId("knowBody").clientHeight < 60) found.push("no room for the words"); return found; };
result.drawer = byId("know").scrollWidth > byId("know").clientWidth + 1 ? ["the drawer is too wide"] : []; result.page = document.documentElement.scrollWidth > innerWidth + 1 ? ["the page is too wide"] : [];
await click("know-%s"); result.entry = wrongs(["knowEdit", "knowIce", "knowClose"]); await click("knowEdit"); wrongKnow("Not kept: the text looks like it holds a GitHub token. Take it out first"); result.form = wrongs(["knowSave", "knowLater"]);
// At another size the header can need one more row. The browser says so and tells the page a frame later (test_slim_0511 has the same).
for (let n = calls.length; n--;) if (/ResizeObserver loop completed/.test(calls[n][1])) calls.splice(n, 1);
finish(result);
"""
        for width, height, view, size, theme in ((1280, 900, "stacked", 100, "light"), (1280, 420, "split", 100, "dark"), (900, 600, "split", 150, "light"), (400, 800, "stacked", 100, "dark"), (400, 420, "stacked", 100, "light"), (400, 700, "stacked", 150, "light")):
            with self.subTest(width=width, height=height, view=view, size=size):
                found = probe_in_frame(self, width, self.board([card("w1", 1, "idle")]), script % (theme, size, height, view, entry["name"]), ["--virtual-time-budget=20000"])
                self.assertEqual({key: wrong for key, wrong in found.items() if wrong and key != "calls"}, {})


if __name__ == "__main__":
    unittest.main()
