"""Tests of the drawer with what became of each entry (0.58.0): the counts, the person's word, the question after "wrong" and its three answers, and what
a session is given of the list. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_knowledge_drawer_0580.py
"""

import json
import unittest

import test_knowledge_page_0570
from test_board import CHROME
from test_knowledge_0570 import RULE
from test_layout_0380 import card, probe_in_frame
from test_notes_page_0550 import AT

import board_knowledge

NONE = {"opened": 0, "helped": 0, "wrong": 0, "last": "", "yours": None, "asks": [], "said": []}
WRONG = {"said": "wrong", "why": "It is built by day now", "by": "Codex", "at": "2026-12-20T10:00:00Z", "card": "W12"}


def uses(**more):
    return dict(NONE, **more)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class DrawerCase(test_knowledge_page_0570.KnowledgeCase):
    def look(self, script, **given):
        """`given`: the uses of each entry by name, and `list` and `silent` of the drawer."""
        extra = {field: given.pop(field) for field in ("list", "silent") if field in given}
        with_uses = "const became = " + json.dumps({name.replace("_", "-"): value for name, value in given.items()}) + """;
Object.assign(drawer, """ + json.dumps(extra) + """); const setUses = () => { for (const e of drawer.entries) if (became[e.name]) { e.uses = became[e.name]; whole[e.name].entry.uses = became[e.name]; } }; setUses(); await readKnowledge();
byId("knowFold").open = true; await wait(40); const row = (name) => byId("know-" + name).innerText.split("\\n"), pressed = (id) => byId(id) && byId(id).getAttribute("aria-pressed");
"""
        return self.probe(self.board([card("w1", 1, "idle")]), self.helpers() + with_uses + script)


class RowsTest(DrawerCase):
    def test_each_entry_shows_what_became_of_it(self):
        for title, kind in (("Used", "finding"), ("New", "decision"), ("Mine", "recipe"), ("Always", "rule"), ("Doubted", "finding")):
            self.save(title=title, kind=kind)
        result = self.look("""
finish({ rows: ["used", "new", "mine", "always", "doubted"].map(n => row(n).slice(-1)[0]), mark: byId("know-doubted").querySelector(".knowmark").textContent, sum: byId("knowSum").textContent });
""", used=uses(opened=3, helped=2, wrong=1, last="2026-12-20T10:00:00Z"), new=uses(), mine=uses(opened=1, last="2026-12-19T10:00:00Z", yours={"said": "helped", "at": AT}), always=uses(helped=1, last="2026-12-18T10:00:00Z"),
            doubted=uses(opened=1, wrong=1, last="2026-12-20T10:00:00Z", asks=[WRONG], said=[WRONG]))
        self.assertEqual(result["rows"], ["opened 3, helped 2, wrong 1, last used 2026-12-20", "not opened yet", "opened 1, last used 2026-12-19. You: it helped", "helped 1, last used 2026-12-18", "opened 1, wrong 1, last used 2026-12-20"])
        self.assertEqual((result["mark"], result["sum"]), ("said to be wrong", "Knowledge 5, 1 said to be wrong"))

    def test_the_drawer_says_what_a_session_is_given_of_the_list_and_whose_uses_are_missing(self):
        self.save(title="Used", kind="finding")
        says = lambda **given: self.look('finish({ list: byId("knowList") && byId("knowList").textContent, silent: byId("knowSilent") && byId("knowSilent").textContent });', **given)
        all_of_it = says(list={"count": 12, "sentences": 12, "titles": 0}, silent=[])
        self.assertEqual((all_of_it["list"], all_of_it["silent"]), ("List for a session: 12, each with its sentence.", None))
        part = says(list={"count": 60, "sentences": 20, "titles": 30}, silent=["Codex"])
        self.assertEqual(part["list"], "List for a session: 60. There is room for 20 with their sentence and 30 by title only. The other 10 it has to search for.")
        self.assertEqual(part["silent"], "Codex cannot say what it opened, or what helped, in turns the board runs. That is missing here.")
        self.assertEqual(says(list={"count": 60, "sentences": 0, "titles": 60})["list"], "List for a session: 60, by title only.")
        last = {"count": 25, "sentences": 25, "titles": 0, "last": {"of": 25, "in": 25, "sentences": 5}}
        self.assertEqual(says(list=last)["list"], "List for a session: 25, each with its sentence. Given last: 25 in the list, 5 with their sentence.")
        self.assertIn("Given last: 20 of 25 in the list, 5 with their sentence.", says(list=dict(last, last={"of": 25, "in": 20, "sentences": 5}))["list"])
        self.assertIsNone(says(list={"count": 0, "sentences": 0, "titles": 0})["list"])

    def test_a_board_without_the_counts_shows_the_drawer_as_before(self):
        self.save(title="Used", kind="finding")
        result = self.look('const result = { row: row("used").slice(-1)[0], sum: byId("knowSum").textContent }; await click("know-used"); finish(Object.assign(result, { word: !!byId("knowHelped"), title: byId("knowTitle").textContent }));')
        self.assertEqual((result["row"], result["sum"], result["word"], result["title"]), (RULE["description"], "Knowledge 1", False, "Used"))


class WordTest(DrawerCase):
    def test_the_persons_press_is_sent_and_a_second_one_takes_it_back(self):
        entry = self.save(title="Used", kind="finding")
        result = self.look("""
answerKnow = (body) => { became.used = Object.assign({}, became.used, { yours: body.said ? { said: body.said, at: "2026-12-28T10:00:00Z" } : null }); setUses(); return {}; };
await click("know-used"); const result = { counts: byId("knowUses").textContent, before: [pressed("knowHelped"), pressed("knowWrongWord")], asks: !!byId("knowAsk") }; await click("knowHelped"); result.after = [pressed("knowHelped"), document.activeElement.id, !!byId("knowAsk")];
await click("knowHelped"); result.back = pressed("knowHelped"); await click("knowWrongWord"); result.asked = byId("knowAsk").textContent; await click("knowClose"); finish(Object.assign(result, { sent: sentKnow, row: row("used").slice(-1)[0] }));
""", used=uses(opened=3, helped=2, last="2026-12-20T10:00:00Z", said=[dict(WRONG, said="helped", why="It named the job", card="")]))
        self.assertEqual(result["counts"], "On this board: opened 3, helped 2, last used 2026-12-20.")
        self.assertEqual((result["before"], result["asks"], result["after"], result["back"]), (["false", "false"], False, ["true", "knowHelped", False], "false"))
        self.assertEqual(result["sent"], [{"action": "word", "name": "used", "said": said, "base": entry["hash"]} for said in ("helped", "", "wrong")])
        self.assertIn("You said that this is wrong.", result["asked"])
        self.assertEqual(result["row"], "opened 3, helped 2, last used 2026-12-20. You: it is wrong")

    def test_wrong_asks_with_three_answers(self):
        entry = self.save(title="Doubted", kind="finding")
        result = self.look("""
answerKnow = (body) => { became.doubted = Object.assign({}, became.doubted, { asks: [] }); setUses(); return {}; }; await click("know-doubted");
const result = { asks: byId("knowAsk").innerText, first: byId("knowBody").firstChild === byId("knowAsk"), buttons: buttons(byId("knowAsk")), said: byId("knowBody").textContent.includes("What was said of it 1") };
await click("knowChangeIt"); result.change = [byId("knowTitle").textContent, sentKnow.length]; await click("knowLater"); await click("know-doubted"); await click("knowRight"); result.after = [!!byId("knowAsk"), dialog.open];
became.doubted.asks = """ + json.dumps([WRONG]) + """; setUses(); await click("knowClose"); await click("know-doubted"); await click("knowOld"); finish(Object.assign(result, { sent: sentKnow }));
""", doubted=uses(wrong=1, asks=[WRONG], said=[WRONG], last="2026-12-20T10:00:00Z"))
        self.assertIn("Codex says that this is wrong (W12, 2026-12-20): It is built by day now", result["asks"])
        self.assertEqual((result["first"], result["buttons"], result["said"]), (True, ["Change it", "Old", "It is right"], True))
        self.assertEqual((result["change"], result["after"]), (["Change: Doubted", 0], [False, True]))
        self.assertEqual(result["sent"], [{"action": "right", "name": "doubted", "base": entry["hash"]}, {"action": "ice", "name": "doubted", "base": entry["hash"]}])

    ASK = """
const ask = async (more = {}) => { became.doubted = Object.assign(""" + json.dumps(uses(wrong=1, asks=[WRONG], said=[WRONG], last=AT)) + """, more); setUses(); await readKnowledge(); await wait(60); };
const places = () => JSON.stringify([dialog, ...dialog.querySelectorAll("button, input, textarea, .warnbox, h3")].filter(e => !byId("knowNews").contains(e)).map(e => { const r = e.getBoundingClientRect(); return [e.id, e === dialog ? 0 : e.textContent.length, r.left, r.top, r.width, r.height]; }));
const news = () => byId("knowNews").querySelector("span") && byId("knowNews").querySelector("span").textContent;
"""

    def test_an_agents_word_moves_nothing_in_any_open_dialog_and_stands_in_one_line(self):
        self.save(title="Doubted", kind="finding")
        draft = self.draft(asked="Claude")
        written = dict(draft, written=True, version="another", fields=dict(draft["fields"], description="Other words. " * 20))
        result = self.look(self.ASK + """
const result = {}, still = async (name, act) => { const before = places(); await act(); result[name] = [places() === before, news()]; }, none = """ + json.dumps(uses()) + """;
const reset = async () => { became.doubted = none; setUses(); await readKnowledge(); };
await click("know-doubted"); await still("entry", ask); await click("knowShow"); result.shown = [!!byId("knowAsk"), news()]; await click("knowClose"); await reset();
await click("know-doubted"); await click("knowEdit"); type(byId("knowSentence"), "Mine"); await still("form", ask); await click("knowShow"); result.fromForm = [byId("knowTitle").textContent, !!byId("knowAsk")]; await click("knowEdit"); result.typed = val("knowSentence"); await click("knowDrop"); await reset();
await click("know-doubted"); await click("knowDelete"); await still("delete", ask); result.asks = !!byId("knowAskDelete"); await click("knowDeleteNo"); await click("knowClose"); await reset();
await click("knowdraft-""" + draft["id"] + """"); await still("draft", async () => { drawer.drafts = [""" + json.dumps(written) + """]; await readKnowledge(); await wait(60); }); await click("knowShow"); result.other = byId("knowOther").textContent.includes("Other words."); await click("knowLater");
await still("closed", ask); result.closed = dialog.open; finish(result);
""", doubted=uses())
        says = "Codex says that this is wrong: It is built by day now"
        self.assertEqual([result[name] for name in ("entry", "form", "delete", "draft")], [[True, says], [True, says], [True, says], [True, "Claude wrote other words for this draft."]])
        self.assertEqual((result["shown"], result["fromForm"], result["typed"], result["asks"], result["other"], result["closed"]), ([True, None], ["Doubted", True], "Mine", True, True, False))

    def test_a_call_that_only_opened_the_entry_says_nothing(self):
        self.save(title="Doubted", kind="finding")
        result = self.look(self.ASK + 'await click("know-doubted"); await ask({ wrong: 0, asks: [], said: [], opened: 5 }); finish({ news: news() });', doubted=uses())
        self.assertIsNone(result["news"])

    def test_an_entry_that_comes_late_does_not_open_a_closed_dialog_or_take_a_form_away(self):
        self.save(title="Doubted", kind="finding")
        result = self.look(self.ASK + """
const quick = window.board.knowledge, slow = async (name) => { if (name) await wait(150); return quick(name); }, result = {};
await click("know-doubted"); await ask(); window.board.knowledge = slow; await click("knowShow"); await click("knowClose"); await wait(250); result.closed = dialog.open;
window.board.knowledge = quick; await click("know-doubted"); await ask({ said: [""" + json.dumps(WRONG) + """, Object.assign(""" + json.dumps(WRONG) + """, { why: "Again" })] }); window.board.knowledge = slow; await click("knowShow"); await click("knowEdit"); type(byId("knowSentence"), "Mine"); await wait(250); result.form = byId("knowSentence") && val("knowSentence");
await click("knowLater"); window.board.knowledge = quick; await click("know-doubted"); await ask({ said: [Object.assign(""" + json.dumps(WRONG) + """, { why: "Third" })] }); window.board.knowledge = slow; await click("knowShow"); await click("knowDelete"); await wait(250); result.asks = !!byId("knowAskDelete"); finish(result);
""", doubted=uses())
        self.assertEqual((result["closed"], result["form"], result["asks"]), (False, "Mine", True))

    def test_a_refused_press_leads_to_the_words_of_now(self):
        self.save(title="Doubted", kind="finding")
        result = self.look(self.ASK + """
await click("know-doubted"); refuseKnow = new Error("This entry changed meanwhile. Look at it again"); drawer.entries[0].hash = "new"; whole.doubted.entry.hash = "new"; await click("knowHelped"); await wait(60);
const result = { wrong: wrong(), news: news() }; await click("knowShow"); await click("knowHelped"); result.base = sentKnow.pop().base; drawer.entries = []; await readKnowledge(); result.gone = news(); finish(result);
""", doubted=uses())
        self.assertEqual((result["wrong"], result["news"], result["base"], result["gone"]), ("This entry changed meanwhile. Look at it again.", "This entry changed on another board or in its file.", "new", "This entry was deleted on another board."))

    def test_words_without_a_yes_and_an_entry_on_ice_take_no_word(self):
        entry, iced = self.save(title="Changed", kind="finding"), self.save(title="Iced", kind="finding")
        self.file(entry["name"]).write_text(self.file(entry["name"]).read_text().replace("Never", "Always"))
        board_knowledge.lay_on_ice(iced["name"], iced["hash"], True, self.shop)
        result = self.look('await click("know-changed"); const result = { changed: !!byId("knowHelped") }; await click("knowClose"); openFolds.add("know-ice"); render(); await click("know-iced"); finish(Object.assign(result, { iced: !!byId("knowHelped") }));', changed=uses(), iced=uses())
        self.assertEqual((result["changed"], result["iced"]), (False, False))


class SizeTest(DrawerCase):
    def test_nothing_is_cut_and_every_button_can_be_pressed(self):
        entry = self.save(title="A long title of an entry that goes on for a while, up to the most", kind="finding", description="A sentence. " * 30, text="Words " * 300, tags="one tag, another tag, a third tag")
        said = [dict(WRONG, why="A reason that goes on " * 13, card="W12.10")] * 3
        fill = "const u = " + json.dumps(uses(opened=1234, helped=567, wrong=89, last=AT, asks=said, said=said, yours={"said": "wrong", "at": AT})) + "; drawer.entries[0].uses = u; Object.values(whole)[0].entry.uses = u; drawer.list = { count: 60, sentences: 20, titles: 30 }; drawer.silent = ['Codex']; await readKnowledge();"
        script = self.helpers() + fill + """
document.documentElement.dataset.theme = "%s"; applySize(%d); parent.document.getElementById("frame").height = %d; await wait(50); setView("%s"); await wait(50); byId("knowFold").open = true; await wait(50); const result = {};
const hit = (id) => { const b = byId(id); b.scrollIntoView({ block: "nearest" }); const r = b.getBoundingClientRect(); return b.contains(document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2)); };
result.drawer = byId("know").scrollWidth > byId("know").clientWidth + 1 ? ["the drawer is too wide"] : []; result.page = document.documentElement.scrollWidth > innerWidth + 1 ? ["the page is too wide"] : [];
await click("know-%s"); const r = dialog.getBoundingClientRect(); result.dialog = r.left < 0 || r.top < 0 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5 ? ["the dialog leaves the window"] : [];
result.inside = byId("knowBody").scrollWidth > byId("knowBody").clientWidth + 1 ? ["too wide inside"] : []; result.covered = ["knowChangeIt", "knowOld", "knowRight", "knowHelped", "knowWrongWord", "knowEdit", "knowIce", "knowDelete", "knowClose"].filter(id => !hit(id));
for (let n = calls.length; n--;) if (/ResizeObserver loop completed/.test(calls[n][1])) calls.splice(n, 1);
finish(result);
"""
        for width, height, view, size, theme in ((1280, 900, "stacked", 100, "light"), (1280, 420, "split", 100, "dark"), (900, 600, "split", 150, "light"), (400, 800, "stacked", 100, "dark"), (400, 420, "stacked", 100, "light"), (400, 700, "stacked", 150, "light")):
            with self.subTest(width=width, height=height, view=view, size=size):
                found = probe_in_frame(self, width, self.board([card("w1", 1, "idle")]), script % (theme, size, height, view, entry["name"]), ["--virtual-time-budget=20000"])
                self.assertEqual({key: wrong for key, wrong in found.items() if wrong and key != "calls"}, {})


if __name__ == "__main__":
    unittest.main()
