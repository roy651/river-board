"""Tests of the two screens in which the person keeps something (0.59.0): title and one sentence first, then the rest, which the board guesses and a session
fills in, Save, Back and Cancel, and the proposals of sessions in the drawer. Through the board's server, and the whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_keep_form_0590.py
"""

import json
import os
import subprocess
import sys
import unittest

import test_board
import test_knowledge_0570
import test_knowledge_page_0570
from test_board import CHROME, wait_until
from test_knowledge_0570 import RULE, TOKEN
from test_knowledge_page_0570 import said
from test_layout_0380 import card, probe_in_frame
from test_page_0430 import item

import board_keep
import board_knowledge

NOBODY = {"rule": "Never on a Friday.", "recipe": "How to pack the notes.", "finding": "The index is built at night."}


class ServerCase(test_board.BoardTest):
    act, ok, card, item, drawer, next = (vars(test_knowledge_0570.ServerTest)[name] for name in ("act", "ok", "card", "item", "drawer", "next"))

    def setUp(self):
        super().setUp()
        self.start_server()
        self.card("w1", no=1, title="Web shop", state="idle")
        self.item("d1", options=["Card", "Bank"], choice="Card", status="closed")

    def begin(self, sentence, title="", **more):
        return self.ok("begin", fields={"title": title, "description": sentence}, **more)["draft"]

    def listen(self):
        waiter = subprocess.Popen([sys.executable, str(test_board.CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True, env=dict(os.environ, CLAUDECODE="1"))
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == ["home"], 10))
        return waiter

    def told(self, waiter):
        return next(json.loads(line) for line in waiter.communicate(timeout=30)[0].splitlines() if line.startswith("{"))

    def fill(self, draft, *more):
        return self.cli("knowledge", "draft", "--draft", draft["id"], *more)

    def items(self):
        return [doc["id"] for doc in self.call("GET", "/api/docs/items")[1]["docs"]]


class GuessTest(ServerCase):
    def test_the_first_words_and_the_place_give_the_kind(self):
        for kind, sentence in NOBODY.items():
            self.assertEqual(self.begin(sentence)["fields"]["kind"], kind)
        for sentence, kind in (("Always ask Alice first.", "rule"), ("Don't deploy on a Friday.", "rule"), ("Do not deploy.", "rule"), ("Nevertheless it works.", "finding"), ("The shop never sleeps.", "finding")):
            self.assertEqual(self.begin(sentence)["fields"]["kind"], kind, sentence)
        self.assertEqual(self.next(card="w1", item="d1")["fields"]["kind"], "decision")
        self.assertEqual(self.next(card="w1", item="d1", sentence="Never the bank page first.")["fields"]["kind"], "rule")
        self.assertEqual(self.begin("Plain words.", kind="recipe")["fields"]["kind"], "recipe")       # the drawer showed the recipes

    def test_this_workspace_and_the_tags_in_use_whose_words_occur(self):
        self.ok("save", fields=dict(RULE, tags="web shop, search, night"))
        draft = self.begin("The Web shop is searched at night.")
        self.assertEqual((sorted(draft["fields"]["tags"]), draft["fields"]["scope"], draft["asked"], draft["fields"]["text"]), (["night", "web shop"], "workspace", "", ""))

    def test_next_looks_for_a_secret_and_a_sentence(self):
        for fields, words in (({"title": "Key", "description": "It is " + TOKEN}, "looks like it holds"), ({"title": TOKEN, "description": "The key."}, "looks like it holds"), ({"title": "Key", "description": " "}, "the sentence is missing"), ({"title": "x" * 91, "description": "x"}, "at most 90")):
            status, answer = self.act("begin", fields=fields)
            self.assertEqual((status >= 400, words in answer["error"]), (True, True), answer)
        self.assertEqual((self.drawer()["begun"], self.items()), ([], ["d1"]))

    def test_the_first_screen_writes_nothing_and_cancel_leaves_nothing(self):
        before = sorted(str(path) for path in self.board_home.rglob("*") if path.name not in (".lock", "knowledge"))
        self.ok("keep", card="w1", item="d1")
        self.assertEqual(sorted(str(path) for path in self.board_home.rglob("*") if path.name not in (".lock", "knowledge")), before)
        draft = self.next(card="w1", item="d1")
        found = self.drawer()
        self.assertEqual((found["drafts"], [one["id"] for one in found["begun"]]), ([], [draft["id"]]))        # the drawer does not show what is only begun
        self.ok("drop", draft=draft["id"])
        self.assertEqual((self.drawer()["begun"], self.items(), self.call("GET", "/api/docs/talk")[1]["docs"]), ([], ["d1"], []))

    def test_what_was_begun_in_a_window_that_is_gone_goes_after_a_day(self):
        old, new = self.begin("Old."), self.begin("New.")
        file = board_knowledge.draft_file(old["id"])
        file.write_text(json.dumps(dict(old, at="2026-01-01T00:00:00.000000Z")))
        third = self.begin("Third.")
        self.assertEqual({one["id"] for one in self.drawer()["begun"]}, {new["id"], third["id"]})


class SessionTest(ServerCase):
    def test_from_the_drawer_the_home_session_is_asked_and_cancel_ends_it(self):
        waiter = self.listen()
        draft = self.begin("The index is built at night.", title="The index")
        self.assertEqual(draft["asked"], "Claude")
        told = self.told(waiter)
        self.assertEqual((told["stream"], told["keep"]), ("", {"title": "The index", "sentence": "The index is built at night.", "text": ""}))
        self.assertIn("--draft " + draft["id"] + " --kind <kind> --scope <me or workspace> --tags", told["todo"])
        for word in ("--title", "--sentence"):
            self.assertNotIn(word, told["todo"])
        self.ok("drop", draft=draft["id"])
        late = self.fill(draft, "--kind", "rule")
        self.assertEqual((late.returncode != 0, "Nothing is left to do for it" in late.stderr), (True, True))
        self.assertEqual((self.items(), self.drawer()["begun"], self.drawer()["drafts"]), (["d1"], [], []))

    def test_an_item_without_a_card_disturbs_no_command(self):
        waiter = self.listen()
        self.begin("The index is built at night.")
        waiter.communicate(timeout=30)
        for command in (("status",), ("check",), ("digest",), ("snapshot",), ("replies",) if False else ("status", "--session", "home")):
            done = self.cli(*command)
            self.assertEqual((done.returncode, "Traceback" in done.stderr), (0, False), (command, done.stderr[-300:]))
        self.assertEqual(self.call("GET", "/api/turns?stream=w1")[0], 200)

    def test_cancel_before_the_session_read_it_wakes_nobody(self):
        first = self.listen()
        self.begin("One.")
        first.communicate(timeout=30)                                                   # it works now, so the next one waits
        self.ok("drop", draft=self.drawer()["begun"][0]["id"])
        second = self.begin("Two.")
        self.assertEqual(second["asked"], "Claude")
        self.ok("drop", draft=second["id"])
        waiter = self.listen()
        with self.assertRaises(subprocess.TimeoutExpired):
            waiter.communicate(timeout=3)

    def test_back_and_next_asks_nobody_twice_and_gives_the_words_of_now(self):
        first = self.listen()
        self.begin("One.")
        first.communicate(timeout=30)
        draft = self.begin("Two.")
        again = self.begin("Never two.", draft=draft["id"])
        self.assertEqual((again["id"], again["fields"]["kind"], len([one for one in self.items() if one.startswith("keep-")])), (draft["id"], "rule", 2))
        self.assertEqual(self.call("GET", "/api/docs/items/keep-" + draft["id"])[1]["data"]["keep"]["sentence"], "Never two.")
        self.fill(draft, "--kind", "finding", "--tags", "index")
        after = self.begin("Never three.", draft=draft["id"])
        self.assertEqual((after["fields"]["kind"], after["fields"]["tags"], after["fields"]["description"]), ("finding", ["index"], "Never three."))      # the session's answer stays

    def test_a_session_changes_neither_title_nor_sentence_and_save_takes_what_the_page_shows(self):
        draft = self.begin("Pay by card first.", title="Card")
        self.fill(draft, "--title", "Bank", "--sentence", "Pay by bank first.", "--text", "Most pay so.", "--kind", "rule", "--scope", "me")
        held = self.drawer()["begun"][0]
        self.assertEqual((held["fields"]["title"], held["fields"]["description"], held["filled"]), ("Card", "Pay by card first.", ["kind", "scope", "text"]))
        entry = self.ok("save", draft=draft["id"], fields={"title": "Card", "description": "Pay by card first.", "text": "", "tags": "", "kind": "finding", "scope": "workspace"})["entry"]
        self.assertEqual((entry["kind"], entry["scope"], entry["text"], entry["fromBy"]), ("finding", "workspace", "", "you"))
        self.assertEqual((self.drawer()["begun"], self.items()), ([], ["d1"]))

    def test_two_windows_on_one_decision_keep_it_once(self):
        one, two = self.next(card="w1", item="d1"), self.next(card="w1", item="d1")
        self.assertNotEqual(one["id"], two["id"])
        self.fill(one, "--tags", "shop")
        self.assertEqual([held["fields"]["tags"] for held in sorted(self.drawer()["begun"], key=lambda held: held["id"] != one["id"])], [["shop"], []])
        self.ok("save", draft=one["id"], fields=one["fields"])
        status, answer = self.act("save", draft=two["id"], fields=two["fields"])
        self.assertEqual((status, "This is kept already, as “Which page first?”" in answer["error"], len(self.drawer()["entries"])), (409, True, 1))
        self.assertEqual(self.act("begin", card="w1", item="d1", fields={"title": "", "description": "x"})[0], 409)

    def test_a_proposal_of_a_session_lies_in_the_drawer_and_next_changes_nothing_of_it(self):
        self.cli("knowledge", "draft", "--title", "Ask first", "--sentence", "Ask before a release.", "--kind", "rule", "--card", "w1")
        [draft] = self.drawer()["drafts"]
        self.assertEqual(self.begin("Other words.", draft=draft["id"])["fields"]["description"], "Ask before a release.")
        self.assertIn("looks like it holds", self.act("begin", draft=draft["id"], fields={"title": "", "description": TOKEN})[1]["error"])
        self.assertEqual(self.drawer()["drafts"], [draft])
        self.assertIn("changed a moment ago", self.act("save", draft=draft["id"], version="other", fields=draft["fields"])[1]["error"])
        self.ok("drop", draft=draft["id"])
        self.assertEqual(self.drawer()["drafts"], [])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageCase(test_knowledge_page_0570.KnowledgeCase):
    START = """
const news = () => byId("knowNews").querySelector("span") ? byId("knowNews").querySelector("span").textContent : "", words = (id) => byId(id) && byId(id).textContent, names = () => [...byId("knowDo").querySelectorAll("button")].map(b => b.textContent), pressed = (field) => (dialog.querySelector(`[id^="know${field}-"][aria-pressed="true"]`) || {}).textContent;
const by = () => Object.fromEntries(["kind", "scope", "text", "tags"].map(field => [field, words("knowby-" + field)]).filter(([, w]) => w)), rest = () => [pressed("kind"), pressed("scope"), val("knowText"), val("knowTags")];
const fills = async (more) => { drawer.begun = [begun({ fields: { title: "", description: val2 } }, Object.assign({ asked: "Claude", written: true }, more))]; await readKnowledge(); await wait(40); }; let val2 = "";
const start = { title: "Which page first?", description: "", source: { fromBy: "you", fromDate: "2026-12-20", fromCard: "W1", fromStream: "w1", fromItem: "d1", fromWords: "" } };
answerKnow = (body) => body.action === "keep" ? { start } : {}; await openAll(); byId("knowFold").open = true; await wait(40);
"""

    def one(self, script, **how):
        fixture = self.board([card("w1", 1, "you")], [item("d1", "w1", kind="decision", status="closed", title="Which page first?", choice="Card")])
        return self.probe(fixture, self.helpers() + self.START + script, **how)


class ScreensTest(PageCase):
    def test_the_first_screen_has_two_fields_and_the_second_the_rest(self):
        entry = self.save({"fromItem": "d9"}, title="Kept one", kind="decision")
        result = self.one("""
byId("tab-needs-w1").click(); await wait(40); await click("keep-w1-d1"); const result = { title: words("knowTitle"), first: [names(), val("knowName"), val("knowSentence"), byId("knowBody").querySelectorAll("input, textarea, button").length, news(), document.activeElement.id, byId("knowNext").disabled] };
await toRest("The card page, since most pay so.", { fields: { text: "Decided: Card", tags: ["shop"], kind: "decision" } }); result.second = [names(), words("knowWords"), rest(), news(), by(), dialog.contains(document.activeElement)]; result.rule = byId("knowDo").querySelector(".knowalways").style.visibility;
await click("knowkind-rule"); result.always = [byId("knowDo").querySelector(".knowalways").style.visibility, document.activeElement.id]; await click("knowBackTo"); result.back = [names(), val("knowSentence")]; await click("knowNext"); result.kept = rest(); await click("knowChange"); result.change = document.activeElement.id; await click("knowNext");
answerKnow = () => ({ entry: whole["%s"].entry }); await saves(); result.after = [words("knowTitle"), inside().startsWith("Kept."), sessionStorage.getItem(KNOW_TYPED)]; finish(Object.assign(result, { sent: sentKnow }));
""" % entry["name"])
        self.assertEqual((result["title"], result["first"]), ("Keep this", [["Next", "Cancel"], "Which page first?", "", 2, "What you keep, your agents know in later sessions.", "knowSentence", True]))
        self.assertEqual(result["second"], [["Save", "Back", "Cancel"], "Which page first?The card page, since most pay so.", ["Decision", "This workspace", "Decided: Card", "shop"], "No session listens: these are the board’s guesses", {}, True])
        self.assertEqual((result["rule"], result["always"], result["back"], result["kept"], result["change"]), ("hidden", ["visible", "knowkind-rule"], [["Next", "Cancel"], "The card page, since most pay so."], ["Rule", "This workspace", "Decided: Card", "shop"], "knowName"))
        self.assertEqual([sent["action"] for sent in result["sent"]], ["keep", "begin", "begin", "begin", "save"])
        self.assertEqual(result["sent"][1], {"action": "begin", "card": "w1", "item": "d1", "fields": {"title": "Which page first?", "description": "The card page, since most pay so."}})
        self.assertEqual((result["sent"][2]["draft"], result["sent"][4]), ("b1", {"action": "save", "draft": "b1", "fields": {"title": "Which page first?", "description": "The card page, since most pay so.", "text": "Decided: Card", "tags": "shop", "kind": "rule", "scope": "workspace"}}))
        self.assertEqual(result["after"], ["Kept one", True, "{}"])

    def test_a_refusal_at_next_stays_on_the_first_screen(self):
        result = self.one("""
await click("knowNew"); type(byId("knowSentence"), "Key"); refuseKnow = new Error("Not kept: the sentence looks like it holds a GitHub token. Take it out first"); await click("knowNext"); finish({ wrong: wrong(), names: names(), words: val("knowSentence") });""")
        self.assertEqual((result["wrong"], result["names"], result["words"]), ("Not kept: the sentence looks like it holds a GitHub token. Take it out first.", ["Next", "Cancel"], "Key"))

    def test_the_drawers_filter_goes_along_and_a_draft_that_is_gone_is_begun_again(self):
        self.save(title="Another")
        result = self.one("""
await click("knowfilter-recipe"); await click("knowNew"); let n = 0; answerKnow = (body) => { if (body.draft === "old") throw new Error("This is not there any more: the person saved it, cancelled it or deleted it. Nothing is left to do for it"); return { draft: begun(body) }; };
knowOpen.f.draft = "old"; type(byId("knowSentence"), "Steps."); await click("knowNext"); finish({ kind: pressed("kind"), sent: sentKnow.map(b => [b.draft || "", b.kind]) });""")
        self.assertEqual((result["kind"], result["sent"]), ("Recipe", [["old", "recipe"], ["", "recipe"]]))


class FillTest(PageCase):
    def test_a_sessions_answer_fills_what_the_person_left_and_moves_nothing(self):
        self.save(title="Tagged", tags="shop, night, index", kind="finding")
        result = self.one("""
const places = () => JSON.stringify([dialog, ...dialog.querySelectorAll("button, input, textarea, h3, label, .sub, .knowfield")].filter(e => !e.closest("#knowNews") && !e.classList.contains("knowby")).map(e => { const r = e.getBoundingClientRect(); return [e.id, r.left, r.top, r.height]; }));
await click("knowNew"); await toRest("The index is built at night.", { asked: "Claude" }); const result = { waits: [news(), rest()] }; val2 = "The index is built at night."; type(byId("knowTags"), "mine"); byId("knowText").focus(); await wait(750); const before = places();
await fills({ filled: ["kind", "scope", "tags", "text"], fields: { kind: "recipe", scope: "me", text: "Look at the log.", tags: ["night"] } });
result.filled = [news(), rest(), by()]; const after = JSON.parse(places()); result.moved = JSON.parse(before).filter(one => one[0] && JSON.stringify(one) !== JSON.stringify(after.find(other => other[0] === one[0]))).map(one => one[0]); result.focus = document.activeElement.id; result.tick = !!byId("knowSkillTick");
await click("knowSave"); result.early = sentKnow.length; await saves(); result.sent = sentKnow.pop().fields; finish(result);
""")
        self.assertEqual(result["waits"], ["Claude is filling in the rest", ["Finding", "This workspace", "", ""]])
        self.assertEqual(result["filled"], ["Filled in by Claude.", ["Recipe", "Everywhere, for me", "Look at the log.", "mine"], {"kind": "by Claude", "scope": "by Claude", "text": "by Claude"}])
        self.assertEqual((result["moved"], result["focus"], result["tick"], result["early"]), ([], "knowText", True, 1))        # a press just after the answer keeps nothing
        self.assertEqual(result["sent"], {"title": "", "description": "The index is built at night.", "text": "Look at the log.", "tags": "mine", "kind": "recipe", "scope": "me", "skill": True})

    def test_a_field_the_person_wrote_in_loses_the_name_and_a_later_answer_leaves_it(self):
        result = self.one("""
await click("knowNew"); await toRest("Plain.", { asked: "Claude" }); val2 = "Plain."; await fills({ filled: ["text"], fields: { text: "One." } }); type(byId("knowText"), "One, and mine."); const result = { by: by() };
await fills({ filled: ["text", "kind"], fields: { text: "Two.", kind: "rule" } }); finish(Object.assign(result, { rest: rest(), after: by() }));""")
        self.assertEqual((result["by"], result["rest"][:3], result["after"]), ({}, ["Rule", "This workspace", "One, and mine."], {"kind": "by Claude"}))

    def test_an_answer_while_the_first_screen_shows_stands_on_the_second(self):
        result = self.one("""
await click("knowNew"); await toRest("Plain.", { asked: "Claude" }); await click("knowBackTo"); val2 = "Plain."; await fills({ filled: ["kind"], fields: { kind: "rule" } }); const result = { first: [names(), news()] };
answerKnow = (body) => ({ draft: drawer.begun[0] }); await click("knowNext"); finish(Object.assign(result, { second: [rest()[0], by(), news()] }));""")
        self.assertEqual((result["first"], result["second"]), ([["Next", "Cancel"], "What you keep, your agents know in later sessions."], ["Rule", {"kind": "by Claude"}, "Filled in by Claude."]))

    def test_another_windows_draft_and_one_after_cancel_open_nothing(self):
        result = self.one("""
await click("knowNew"); await toRest("Plain.", { asked: "Claude" }); drawer.begun = [begun({ fields: { title: "", description: "Other" } }, { id: "b2", asked: "Claude", written: true, filled: ["kind"], fields: { kind: "rule" } })]; await readKnowledge(); await wait(40); const result = { other: [rest()[0], news()] };
await cancel(); val2 = "Plain."; await fills({ filled: ["kind"], fields: { kind: "rule" } }); finish(Object.assign(result, { open: dialog.open, rows: byId("knowRows").textContent.includes("proposal"), sent: sentKnow.map(b => [b.action, b.draft]) }));""")
        self.assertEqual((result["other"], result["open"], result["rows"]), (["Finding", "Claude is filling in the rest"], False, False))
        self.assertEqual(result["sent"], [["begin", None], ["drop", "b1"]])


class CancelTest(PageCase):
    def test_cancel_asks_once_when_something_was_typed_and_keeps_nothing(self):
        result = self.one("""
await click("knowNew"); await click("knowCancel"); const result = { empty: [dialog.open, sentKnow.length] };
await click("knowNew"); type(byId("knowSentence"), "Half a sen"); await click("knowCancel"); result.asks = [names(), words("knowDo").includes("Drop what you typed?"), dialog.open]; await click("knowDropYes"); result.double = dialog.open; await click("knowDropNo"); result.on = [names(), val("knowSentence")];
await escape_(); result.escape = names(); await escape_(); result.twice = [names(), dialog.open]; await cancel(); result.gone = [dialog.open, sessionStorage.getItem(KNOW_TYPED), document.activeElement.id]; await click("knowNew"); result.fresh = val("knowSentence");
await toRest("Again."); await click("knowkind-rule"); await cancel(); result.sent = sentKnow.map(b => [b.action, b.draft]); finish(result);""")
        self.assertEqual((result["empty"], result["asks"], result["double"], result["on"]), ([False, 0], [["Go on writing", "Drop it"], True, True], True, [["Next", "Cancel"], "Half a sen"]))
        self.assertEqual((result["escape"], result["twice"], result["gone"], result["fresh"]), (["Go on writing", "Drop it"], [["Next", "Cancel"], True], [False, "{}", "knowNew"], ""))
        self.assertEqual(result["sent"], [["begin", None], ["drop", "b1"]])

    def test_what_was_typed_outlives_a_reload_of_the_page(self):
        result = self.one("""
if (!sessionStorage.getItem("phase")) { await click("knowNew"); type(byId("knowSentence"), "Half a sen"); sessionStorage.setItem("phase", "1"); location.reload(); await wait(9000); return; }
await click("knowNew"); finish({ typed: val("knowSentence"), next: byId("knowNext").disabled });""")
        self.assertEqual((result["typed"], result["next"]), ("Half a sen", False))

    def test_next_that_answers_after_cancel_leaves_nothing(self):
        result = self.one("""
await click("knowNew"); type(byId("knowSentence"), "Slow."); let free; answerKnow = (body) => body.action === "begin" ? new Promise(done => { free = () => done({ draft: begun(body) }); }) : {}; byId("knowNext").click(); await wait(30); await escape_(); const result = { stays: dialog.open };
closeKnow(); free(); await wait(60); finish(Object.assign(result, { open: dialog.open, sent: sentKnow.map(b => [b.action, b.draft]) }));""")
        self.assertEqual((result["stays"], result["open"], result["sent"]), (True, False, [["begin", None], ["drop", "b1"]]))

    def test_no_place_says_the_old_words(self):
        import re
        page = (test_board.SKILL / "board.html").read_text(encoding="utf-8")
        part = page[page.index("// What the person keeps (board_keep.py, board_knowledge.py)"):page.index("// Put on ice is offered on an idle")]
        self.assertEqual(re.findall(r'"(?:Not now|Throw away|Keep this rule|Keep these words)"|"Keep it", "primary"', part), [])


class ProposalTest(PageCase):
    def test_a_proposal_has_look_at_it_and_delete(self):
        draft = self.draft(written=True, title="Ask first", description="Ask before a release.", kind="rule", text="Why: Alice asked.", tags=["release"])
        id_ = draft["id"]
        result = self.one("""
const row = byId("knowproposal-%s"), result = { sum: words("knowSum"), buttons: [...row.querySelectorAll("button")].map(b => b.textContent) }; await click("knowdraft-%s"); result.shows = [names(), words("knowWords"), rest(), news(), by()];
await cancel(); result.cancel = [dialog.open, sentKnow.length, !!byId("knowproposal-%s"), document.activeElement.id]; await click("knowdraft-%s"); await click("knowBackTo"); type(byId("knowName"), "Ask Alice first"); answerKnow = (body) => body.action === "begin" ? { draft: drawer.drafts[0] } : { entry: { name: "x" } }; await click("knowNext"); result.changed = words("knowWords"); await saves(); result.sent = sentKnow.slice();
closeKnow(); answerKnow = () => { drawer.drafts = []; return {}; }; await click("knowdelete-%s"); await wait(40); result.gone = [!!byId("knowproposal-%s"), sentKnow.pop()]; finish(result);
""" % ((id_,) * 6))
        self.assertEqual((result["sum"], result["buttons"]), ("Knowledge, 1 proposal to look at", ["Look at it", "Delete"]))
        self.assertEqual(result["shows"], [["Save", "Back", "Cancel"], "Ask firstAsk before a release.", ["Rule", "This workspace", "Why: Alice asked.", "release"], "A session proposes this. Change what you like.", {}])
        self.assertEqual((result["cancel"], result["changed"]), ([False, 0, True, "knowdraft-" + id_], "Ask Alice firstAsk before a release."))
        self.assertEqual([(sent["action"], sent.get("draft"), sent.get("version")) for sent in result["sent"]], [("begin", id_, None), ("save", id_, draft["version"])])
        self.assertEqual(result["gone"], [False, {"action": "drop", "draft": id_}])

    def test_other_words_for_a_proposal_wait_for_the_persons_press(self):
        """The person has read a rule for this workspace, and a moment before the press the session writes another one, for everywhere."""
        draft = self.draft(title="", description="Never deploy on a Friday.", text="", kind="rule", written=True)
        with board_knowledge.locked():
            written = board_knowledge.write_draft(dict(draft, fields=dict(draft["fields"], description="Deploy on a Friday when the tests are green.", scope="me", tags=["deploy"])))
        with board_knowledge.locked():
            board_knowledge.write_draft(draft)
        result = self.one("""
await click("knowdraft-%s"); const form = () => [words("knowWords"), pressed("scope"), val("knowTags")], result = {}; byId("knowText").focus();
drawer.drafts = [%s]; await readKnowledge(); await wait(30); result.form = form(); result.focus = document.activeElement.id; result.news = [news(), !!byId("knowOther")]; await click("knowShow"); result.said = words("knowOther"); answerKnow = () => { throw new Error("stop"); }; await saves();
await click("knowTake"); result.taken = form(); await click("knowTake"); result.back = form(); await click("knowLeave"); result.left = !!byId("knowOther");
drawer.drafts = []; await readKnowledge(); await wait(30); result.gone = news(); finish(Object.assign(result, { sent: sentKnow.map(b => [b.version, b.fields.description, b.fields.scope]) }));
""" % (draft["id"], json.dumps(written)))
        seen = ["Never deploy on a Friday.", "This workspace", ""]
        self.assertEqual((result["form"], result["focus"], result["news"]), (seen, "knowText", ["A session wrote other words for this.", False]))
        for part in ("Where it holdsEverywhere, for me", "SentenceDeploy on a Friday when the tests are green.", "Tagsdeploy"):
            self.assertIn(part, result["said"])
        self.assertEqual((result["taken"], result["back"], result["left"]), (["Deploy on a Friday when the tests are green.", "Everywhere, for me", "deploy"], seen, False))
        self.assertEqual((result["sent"], result["gone"]), ([[written["version"], "Never deploy on a Friday.", "workspace"]], "This proposal was saved or deleted on another page."))


class RoomTest(PageCase):
    def test_both_screens_fit_and_every_button_is_in_reach(self):
        self.save(title="Tagged", tags="one tag, another tag, a third tag, a fourth tag")
        script = self.helpers() + self.START + """
document.documentElement.dataset.theme = "%s"; applySize(%d); parent.document.getElementById("frame").height = %d; await wait(50); setView("%s"); byId("knowFold").open = true; await wait(50); const found = [];
const check = (what, ids) => { const r = dialog.getBoundingClientRect(), b = byId("knowBody"); if (r.left < 0 || r.top < 0 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5) found.push(what + " leaves the window"); if (b.scrollWidth > b.clientWidth + 1) found.push(what + " is too wide"); if (b.clientHeight < 60) found.push(what + " has no room " + b.clientHeight);
  for (const id of ids) { const e = byId(id), q = e.getBoundingClientRect(), hit = document.elementFromPoint((q.left + q.right) / 2, (q.top + q.bottom) / 2); if (!e.contains(hit)) found.push(what + " covers " + id); } const line = byId("knowNews").firstElementChild; if (line && line.scrollWidth > line.clientWidth + 1) found.push(what + " cuts its line"); };
await click("knowNew"); check("the first", ["knowNext", "knowCancel"]); await toRest("A sentence that goes on for a while. ".repeat(10), { asked: "Antigravity", fields: { kind: "rule" } }); check("the second", ["knowSave", "knowBackTo", "knowCancel", "knowChange"]); type(byId("knowTags"), "x"); await click("knowCancel"); check("the question", ["knowDropYes", "knowDropNo"]);
for (let n = calls.length; n--;) if (/ResizeObserver loop completed/.test(calls[n][1])) calls.splice(n, 1);
finish({ found });
"""
        for width, height, view, size, theme in ((1280, 900, "stacked", 100, "light"), (1280, 420, "split", 100, "dark"), (900, 600, "split", 150, "light"), (400, 800, "stacked", 100, "dark"), (400, 420, "stacked", 100, "light")):
            with self.subTest(width=width, height=height, view=view, size=size):
                self.assertEqual(probe_in_frame(self, width, self.board([card("w1", 1, "idle")]), script % (theme, size, height, view), ["--virtual-time-budget=20000"])["found"], [])


if __name__ == "__main__":
    unittest.main()
