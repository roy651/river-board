"""Tests of the page with recipes as skills and with old entries (0.59.0): the tick in the form and the folders under it, what an entry says of its
copies and the presses on them, the question "still true?", and the drawer's lines. The whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_skills_page_0590.py
"""

import json
import unittest

import test_knowledge_page_0570
from test_board import CHROME
from test_layout_0380 import card, probe_in_frame
from test_skills_0590 import NAME, RECIPE

import board_knowledge
import board_skills

USES = {"opened": 0, "helped": 0, "wrong": 0, "last": "", "yours": None, "asks": [], "said": []}
BOTH = "The board writes a copy to ~/.claude/skills for Claude and ~/.agents/skills for Codex, Bob and Antigravity."


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class SkillsPageCase(test_knowledge_page_0570.KnowledgeCase):
    def recipe(self, **more):
        entry = self.save(**dict(RECIPE, **more))
        board_skills.settle(entry["name"])
        return entry

    def look(self, script):
        begin = """byId("knowFold").open = true; await wait(40); const where = () => byId("knowSkillWhere").textContent, ticked = () => byId("knowSkillTick").checked, inForm = async (id) => { dialog.querySelector(id).click(); await wait(40); };
const words = (id) => byId(id) && byId(id).textContent;
"""
        return self.probe(self.board([card("w1", 1, "idle")]), self.helpers() + begin + script)


class FormTest(SkillsPageCase):
    def test_a_new_recipe_has_the_tick_on_and_names_the_folders(self):
        result = self.look("""
await click("knowNew"); await toRest("How it is packed."); const result = { rule: !!byId("knowSkillTick") }; await inForm("#knowkind-recipe"); result.here = [ticked(), where()]; await inForm("#knowscope-me"); result.me = where();
byId("knowSkillTick").click(); await wait(40); result.off = [ticked(), where(), document.activeElement.id]; byId("knowSkillTick").click(); await wait(40);
answerKnow = () => ({ entry: { name: "x", kind: "recipe" }, problems: ["It could not be written to ~/.claude/skills: Permission denied."] }); whole.x = whole["%s"]; await saves();
result.sent = sentKnow.pop().fields.skill; result.said = inside().slice(0, 90); finish(result);
""" % self.recipe()["name"])
        self.assertEqual((result["rule"], result["here"][0], result["me"].startswith(BOTH)), (False, True, True))
        self.assertIn(".claude/skills for Claude and .agents/skills for Codex, Bob and Antigravity, in this project.", result["here"][1])
        self.assertNotIn("~", result["here"][1])
        self.assertIn("stand in every session of these agents, in all projects", result["me"])
        self.assertEqual(result["off"], [False, "Without the tick a session finds it in its list.", "knowSkillTick"])
        self.assertEqual((result["sent"], result["said"].startswith("Saved. It could not be written to ~/.claude/skills: Permission denied.")), (True, True))

    def test_an_older_recipe_keeps_its_tick_off_and_another_kind_sends_none(self):
        self.recipe(skill=False)
        self.save(title="Fact", kind="finding")
        result = self.look("""
answerKnow = (body) => whole[body.name]; await click("know-%s"); await click("knowEdit"); const result = { tick: ticked() }; await click("knowSave"); await click("knowClose"); await click("know-fact"); await click("knowEdit"); await click("knowSave");
await click("knowClose"); await click("know-fact"); await click("knowEdit"); await inForm("#knowkind-recipe"); result.becomes = ticked(); finish(Object.assign(result, { sent: sentKnow.map(b => b.fields.skill === undefined ? null : b.fields.skill) }));
""" % NAME)
        self.assertEqual((result["tick"], result["sent"], result["becomes"]), (False, [False, None], True))

    def test_what_was_typed_before_the_update_has_a_tick(self):
        result = self.look("""
knowTyped.new = { title: "T", description: "S", text: "", tags: "", kind: "recipe", scope: "me", touched: { title: true, kind: true, scope: true } }; await click("knowNew"); await toRest("S"); finish({ tick: ticked() });""")
        self.assertTrue(result["tick"])

    def test_the_form_says_which_name_is_taken_and_where_nothing_goes(self):
        taken = self.person / ".claude" / "skills" / NAME
        taken.mkdir(parents=True)
        (taken / "SKILL.md").write_text("---\nname: x\n---\nCara's")
        self.save(**RECIPE)
        board_skills.settle(NAME)
        (self.shop / ".agents").symlink_to(self.other, target_is_directory=True)
        result = self.look("""await click("know-%s"); await click("knowEdit"); const result = { me: where() }; await inForm("#knowscope-workspace"); finish(Object.assign(result, { here: where() }));""" % NAME)
        self.assertIn("The board writes a copy to ~/.agents/skills for Codex, Bob and Antigravity.", result["me"])
        self.assertIn("The name " + NAME + " is taken in ~/.claude/skills by something that is not the board’s. That stays as it is, and Claude finds the recipe in the list", result["me"])
        self.assertIn("Nothing goes to .agents/skills for Codex, Bob and Antigravity: it leads out of the project.", result["here"])


    def test_the_form_says_what_claude_code_replaces_a_command_and_a_repository(self):
        dotfiles = self.other / "dotfiles"
        (dotfiles / ".git").mkdir(parents=True)
        (self.person / ".claude").mkdir()
        (self.person / ".claude" / "skills").symlink_to(dotfiles, target_is_directory=True)
        self.save(**dict(RECIPE, title="Help", skill=False))
        result = self.look("""
const result = {}, replaced = () => !byId("knowReplaces").hidden; await click("knowNew"); await toRest("What it costs."); await inForm("#knowkind-recipe"); await inForm("#knowscope-me"); result.where = where(); result.replaced = [replaced()];
for (const text of ["It costs $1.", "Give $ARGUMENTS on.", "It costs 1 $."]) { type(byId("knowText"), text); result.replaced.push(replaced()); } type(byId("knowText"), "$1"); byId("knowSkillTick").click(); await wait(40); result.replaced.push(replaced());
await cancel(); await click("know-help"); await click("knowEdit"); byId("knowSkillTick").click(); await wait(40); result.command = where(); finish(result);""")
        self.assertIn("~/.claude/skills lies in the git repository " + str(dotfiles) + ", where git sees the copy.", result["where"])
        self.assertEqual(result["replaced"], [False, True, True, False, False])
        self.assertIn("help is a command of your agents, and the skill would take its place. So nothing is written", result["command"])
        self.assertNotIn("The board writes a copy", result["command"])


class EntryTest(SkillsPageCase):
    def test_a_recipe_that_is_a_skill_says_where(self):
        self.recipe()
        result = self.look("""const result = { row: words("know-%s").includes("skill"), drawer: words("knowSkills") }; await click("know-%s"); await wait(20); result.line = words("knowSkill"); await click("knowDelete"); result.asks = words("knowAskDelete"); finish(result);""" % (NAME, NAME))
        self.assertEqual((result["row"], result["drawer"]), (True, "1 recipe is a skill of your agents. Its name and its sentence stand in every session."))
        self.assertEqual(result["line"], "A skill of Claude in ~/.claude/skills and Codex, Bob and Antigravity in ~/.agents/skills.")
        self.assertIn("Its skills go too.", result["asks"])

    def test_a_changed_copy_offers_both_ways_and_names_what_was_seen(self):
        self.recipe()
        path = self.person / ".claude" / "skills" / NAME / "SKILL.md"
        path.write_text(path.read_text() + "And mine.\n")
        draft = self.draft(written=True, entry=NAME, base=board_knowledge.read(NAME)["hash"], title="Pack", description="Theirs", kind="recipe", scope="me")
        result = self.look("""
const result = { mark: words("know-%s").includes("look at its skill") }; await click("know-%s"); result.first = byId("knowBody").firstElementChild.id; result.asks = words("knowCopy-0"); await click("knowPut-0");
answerKnow = () => ({ draft: %s }); await click("knowOver-0"); result.form = [val("knowSentence"), ticked()]; await cancel(); await click("know-%s"); await click("knowDelete"); result.deletes = words("knowAskDelete"); finish(Object.assign(result, { sent: sentKnow }));
""" % (NAME, NAME, json.dumps(draft), NAME))
        seen = {"name": NAME, "path": str(path), "seen": board_knowledge.hash_of(path.read_text())}
        self.assertEqual((result["mark"], result["first"], result["sent"], result["form"]), (True, "knowCopy-0", [dict(seen, action="putback"), dict(seen, action="takeover")], ["Theirs", True]))
        self.assertEqual(result["asks"], "Somebody changed the skill in ~/.claude/skills (Claude). The board does not write over that.Put mine backTake the change over")
        self.assertIn("The skill in ~/.claude/skills stays, since somebody changed it.", result["deletes"])

    def test_words_without_a_yes_offer_no_press_on_the_copies(self):
        self.recipe()
        file = self.file(NAME)
        file.write_text(file.read_text().replace("One line each.", "Two lines each."))
        result = self.look("""await click("know-%s"); finish({ text: inside(), presses: [...dialog.querySelectorAll('[id^="knowPut-"], [id^="knowOver-"]')].length });""" % NAME)
        self.assertIn("The skill in ~/.claude/skills (Claude) keeps the words of your last yes until you say yes to these.", result["text"])
        self.assertEqual(result["presses"], 0)
        self.assertIn("With your yes all your agents get it as a skill, in these words.", result["text"])   # somebody could have put the tick into the file

    def test_one_that_is_gone_or_should_be_gone_has_its_press(self):
        self.recipe()
        missing = self.person / ".claude" / "skills" / NAME
        (missing / "SKILL.md").unlink()
        missing.rmdir()
        result = self.look("""await click("know-%s"); finish({ asks: words("knowCopy-0") });""" % NAME)
        self.assertTrue(result["asks"].endswith("Write it again"), result["asks"])
        board_skills.settle(NAME)
        board_knowledge.lay_on_ice(NAME, board_knowledge.read(NAME)["hash"], True, self.shop)   # and the copies stay, as when a folder cannot be written
        result = self.look("""await click("know-%s"); finish({ asks: words("knowCopy-0") });""" % NAME)
        self.assertEqual(result["asks"], "The skill in ~/.agents/skills (Codex, Bob and Antigravity) should be gone, and could not be removed.Take it away")

    def test_the_yes_to_changed_words_sends_no_tick(self):
        self.recipe(skill=False)
        file = self.file(NAME)
        file.write_text(file.read_text().replace('\n---\n', '\n  skill: "yes"\n---\n', 1))
        result = self.look("""await click("know-%s"); const result = { text: inside() }; await click("knowYes"); finish(Object.assign(result, { fields: Object.keys(JSON.parse(JSON.stringify(sentKnow[0].fields))) }));""" % NAME)
        self.assertNotIn("skill", result["text"])
        self.assertNotIn("skill", result["fields"])

    def test_a_project_that_is_away_is_said_without_a_press(self):
        self.recipe(scope="workspace")
        self.shop.rename(self.shop.with_name(self.shop.name + "-away"))
        self.addCleanup(lambda: self.shop.with_name(self.shop.name + "-away").rename(self.shop))
        result = self.look("""await click("know-%s"); finish({ text: inside(), mark: words("know-%s").includes("look at its skill"), presses: dialog.querySelectorAll('[id^="knowPut-"]').length });""" % (NAME, NAME))
        self.assertIn("could not be looked at: the folder of its project is not there now.", result["text"])
        self.assertEqual((result["mark"], result["presses"]), (False, 0))

    def test_a_skill_without_its_recipe_is_named_in_the_drawer(self):
        self.recipe()
        path = self.person / ".claude" / "skills" / NAME / "SKILL.md"
        path.write_text(path.read_text() + "And mine.\n")
        board_knowledge.delete(NAME, board_knowledge.read(NAME)["hash"])
        board_skills.settle(NAME)
        self.assertIn("a skill stayed, since somebody changed it or it could not be removed: ~/.claude/skills/" + NAME, self.look("""finish({ line: words("knowOrphans") });""")["line"])


class OldTest(SkillsPageCase):
    def test_the_question_stands_on_the_entry_with_three_answers(self):
        entry = self.save(title="Node", kind="finding")
        result = self.look("""
for (const e of [...drawer.entries, whole.node.entry]) e.uses = %s; drawer.entries[0].old = true; drawer.entries[0].trueOn = whole.node.entry.trueOn = "2026-09-22T10:00:00Z"; await readKnowledge();
const result = { sum: words("knowSum"), mark: words("know-node").includes("still true?") }; await click("know-node"); result.first = byId("knowBody").firstElementChild.id; result.asks = words("knowOldAsk"); await click("knowChangeIt"); result.form = val("knowName"); await cancel();
await click("know-node"); await click("knowOld"); answerKnow = () => { drawer.entries[0].old = false; return {}; }; await click("knowStill"); result.said = [inside().slice(0, 24), !!byId("knowOldAsk"), words("knowSum")]; finish(Object.assign(result, { sent: sentKnow }));
""" % json.dumps(USES))
        self.assertEqual((result["sum"], result["mark"], result["first"], result["form"]), ("Your knowledge 1, 1 to confirm", True, "knowOldAsk", "Node"))
        self.assertEqual(result["asks"], "You last said yes to this on 2026-09-22. Is it still true?Still trueChange itStop using it")
        self.assertEqual(result["sent"], [{"name": "node", "base": entry["hash"], "action": "ice"}, {"action": "true", "name": "node", "base": entry["hash"]}])
        self.assertEqual(result["said"], ["Noted: still true today.", False, "Your knowledge 1"])


class RoomTest(SkillsPageCase):
    def test_nothing_is_cut_and_every_press_is_in_reach(self):
        self.recipe(title="Pack the release notes of every web shop that Alice, Avery and Blake look after together")
        [entry] = board_knowledge.listing()
        path = self.person / ".claude" / "skills" / entry["name"] / "SKILL.md"
        path.write_text(path.read_text() + "And mine.\n")
        script = self.helpers() + """
document.documentElement.dataset.theme = "%s"; parent.document.getElementById("frame").height = %d; setView("%s"); await wait(50); byId("knowFold").open = true; await wait(50); const found = [];
const reach = (id) => { const b = byId(id); b.scrollIntoView({ block: "nearest" }); const r = b.getBoundingClientRect(), hit = document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2); if (!b.contains(hit)) found.push("covered: " + id); if (r.right > innerWidth) found.push("cut: " + id); };
const fits = (what) => { const r = dialog.getBoundingClientRect(), b = byId("knowBody"); if (r.left < 0 || r.top < 0 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5) found.push(what + " leaves the window"); if (b.scrollWidth > b.clientWidth + 1) found.push(what + " is too wide"); };
if (document.documentElement.scrollWidth > innerWidth + 1 || byId("know").scrollWidth > byId("know").clientWidth + 1) found.push("the drawer is too wide");
await click("know-%s"); fits("the entry"); reach("knowPut-0"); reach("knowOver-0"); await click("knowEdit"); fits("the form"); reach("knowSkillTick"); reach("knowSave");
for (let n = calls.length; n--;) if (/ResizeObserver loop completed/.test(calls[n][1])) calls.splice(n, 1);
finish({ found });
"""
        for width, height, view, theme in ((1280, 900, "stacked", "light"), (1280, 420, "split", "dark"), (900, 600, "split", "light"), (400, 800, "stacked", "dark"), (400, 420, "stacked", "light")):
            with self.subTest(width=width, height=height, view=view):
                self.assertEqual(probe_in_frame(self, width, self.board([card("w1", 1, "idle")]), script % (theme, height, view, entry["name"]), ["--virtual-time-budget=20000"])["found"], [])


if __name__ == "__main__":
    unittest.main()
