"""Tests of old entries that come back to the person as a question (0.59.0): when one asks, how many at a time, the three answers, the date in a session's
list, and the line in the morning digest.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_old_entries_0590.py
"""

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from test_knowledge_list_0580 import finding
from test_knowledge_uses_0580 import UsesCase

import board_digest
import board_keep
import board_knowledge
import board_list
import board_server
import board_uses

NOW = datetime.now(timezone.utc)


def before(days):
    return board_knowledge.iso(NOW - timedelta(days=days))


class OldCase(UsesCase):
    def aged(self, days, title, field="trueOn", **more):
        """An entry that the person said yes to so many days ago."""
        entry = self.keep(title=title, **more)
        return self.rewrite(entry["name"], **{field: before(days)})

    def rewrite(self, name, **fields):
        text = board_knowledge.composed(dict(board_knowledge.read(name), **fields))
        file = board_knowledge.file_of(name)
        file.write_text(text, encoding="utf-8")
        yes = board_knowledge.approved()
        board_knowledge.hashes_file(yes)[0].write_text(json.dumps(dict(yes, **{name: board_knowledge.hash_of(text)})))
        return board_knowledge.read(name)

    def asks(self):
        found = self.call("GET", "/api/knowledge")[1]
        old = sorted(entry["name"] for entry in found["entries"] if entry.get("old"))
        self.assertEqual(found["toConfirm"], len(old))
        return old


class WhenTest(OldCase):
    def test_a_finding_with_a_version_or_a_date_asks_after_30_days_and_others_after_90(self):
        self.aged(31, "Pinned", description="The tests need version 3 of the tool.")
        self.aged(31, "Plain", description="The search reads an index.")
        self.aged(31, "Decided", description="We stay on 1.4.", kind="decision")
        self.aged(29, "Fresh", description="We stay on 1.4.")
        self.assertEqual(self.asks(), ["pinned"])
        self.rewrite("plain", trueOn=before(91))
        self.rewrite("decided", trueOn=before(91))
        self.assertEqual(self.asks(), ["decided", "pinned", "plain"])

    def test_what_names_a_version_or_a_date(self):
        named = ("It needs 3.14", "since v2", "Version 12 has it", "from 2026-12", "on 12/28", "since 28 December", "on the 3rd of May: Dec 2026", "in Sept 14")
        plain = ("It may take two days", "The 3 pages", "24 cards in 7 rows", "The conversion takes long", "march on", "Avery and 5 others")
        self.assertEqual([bool(board_keep.SOON_WRONG.search(text)) for text in named + plain], [True] * len(named) + [False] * len(plain))

    def test_a_rule_never_asks_and_one_on_ice_or_without_a_yes_does_not(self):
        self.aged(400, "Rule", kind="rule")
        iced, changed = self.aged(400, "Iced"), self.aged(400, "Changed")
        self.ok("ice", name=iced["name"], base=iced["hash"])
        file = board_knowledge.file_of(changed["name"])
        file.write_text(file.read_text().replace("at night", "by day"))
        self.assertEqual(self.asks(), [])
        back = board_knowledge.read(iced["name"])
        self.ok("unice", name=iced["name"], base=back["hash"])
        self.assertEqual(self.asks(), ["iced"])                    # ice and back is no yes

    def test_a_recipe_counts_from_its_last_use_and_an_entry_that_helped_lately_waits(self):
        self.aged(91, "Steps", kind="recipe")
        self.aged(91, "Other steps", kind="recipe")
        self.aged(91, "Opened", description="The search reads an index.")
        self.aged(91, "Helped", description="The search reads an index.")
        for name in ("steps", "opened"):
            self.run_ok("get", name)
        self.assertEqual(self.asks(), ["helped", "opened", "other-steps"])
        self.run_ok("used", "helped", "--helped")
        self.assertEqual(self.asks(), ["opened", "other-steps"])
        entry = board_knowledge.read("opened")
        self.ok("word", name="opened", said="helped", base=entry["hash"])
        self.assertEqual(self.asks(), ["other-steps"])
        held = board_uses.NOTHING
        entry = dict(board_keep.short(board_knowledge.read("helped"), self.project))
        self.assertEqual([board_uses.is_old(entry, dict(held, said=[{"said": "helped", "at": before(days)}]), NOW) for days in (29, 31)], [False, True])

    def test_what_is_said_to_be_wrong_asks_that_and_not_this_too(self):
        self.aged(91, "Doubted")
        self.run_ok("used", "doubted", "--wrong", "--why", "It is built by day")
        self.assertEqual(self.asks(), [])

    def test_an_answer_to_a_wrong_is_no_older_than_today(self):
        entry = self.aged(91, "Doubted")
        self.run_ok("used", "doubted", "--wrong", "--why", "It is built by day")
        self.ok("right", name="doubted", base=entry["hash"])
        self.assertEqual(self.asks(), [])
        held = dict(board_uses.NOTHING, right=entry["words"], rightAt=before(91))
        self.assertTrue(board_uses.is_old(dict(board_keep.short(board_knowledge.read("doubted"), self.project)), held, NOW))

    def test_the_persons_own_wrong_asks_that_and_not_this_too(self):
        entry = self.aged(91, "Doubted")
        self.assertEqual(self.asks(), ["doubted"])
        self.ok("word", name="doubted", said="wrong", base=entry["hash"])
        self.assertEqual(self.asks(), [])

    def test_three_at_a_time_the_oldest_first(self):
        for n in range(5):
            self.aged(100 + n, "Entry " + str(n))
        self.assertEqual(self.asks(), ["entry-2", "entry-3", "entry-4"])
        entry = board_knowledge.read("entry-4")
        self.ok("true", name="entry-4", base=entry["hash"])
        self.assertEqual(self.asks(), ["entry-1", "entry-2", "entry-3"])

    def test_an_entry_from_before_goes_by_its_last_change(self):
        self.aged(0, "Early")
        self.rewrite("early", trueOn="", updated=before(95))
        self.assertEqual(self.asks(), ["early"])
        entry = board_knowledge.read("early")
        self.ok("ice", name="early", base=entry["hash"])
        self.assertEqual(board_knowledge.read("early")["trueOn"], before(95))


class AnswerTest(OldCase):
    def test_still_true_writes_the_day_and_keeps_words_yes_and_counts(self):
        entry = self.aged(95, "Early")
        self.run_ok("get", "early")
        self.assertIn(", " + before(95)[:10] + " | Early", board_list.whole(self.project)[0])
        self.assertEqual(self.act("true", page=False, name="early", base=entry["hash"])[0], 403)
        self.assertEqual(self.act("true", name="early", base="other")[0], 409)
        after = self.ok("true", name="early", base=entry["hash"])["entry"]
        self.assertEqual((after["words"], after["version"], after["confirmed"], after["trueOn"][:10], self.asks(), self.drawer("early")["opened"]), (entry["words"], entry["version"], True, board_knowledge.now_text()[:10], [], 1))
        self.assertIn(", " + board_knowledge.now_text()[:10] + " | Early", board_list.whole(self.project)[0])
        self.assertEqual(len(board_knowledge.versions("early")), 1)

    def test_still_true_writes_the_files_with_the_whole_list_again(self):
        entry = self.aged(95, "Early")
        self.assertTrue(board_list.make_file(self.project))
        file = board_list.file_of(self.project)
        self.assertIn(before(95)[:10], file.read_text())
        self.ok("true", name="early", base=entry["hash"])
        self.assertIn(", " + board_knowledge.now_text()[:10] + " | Early", file.read_text())

    def test_still_true_is_no_yes_to_words_that_changed(self):
        self.aged(95, "Early")
        file = board_knowledge.file_of("early")
        file.write_text(file.read_text().replace("at night", "by day"))
        self.assertEqual(self.act("true", name="early", base=board_knowledge.read("early")["hash"])[0], 409)
        self.assertFalse(board_knowledge.read("early")["confirmed"])

    def test_other_words_are_a_new_yes(self):
        entry = self.aged(95, "Early")
        self.ok("save", name="early", base=entry["hash"], fields=finding(title="Early", description="It is built by day."))
        self.assertEqual(self.asks(), [])

    def test_no_card_and_no_session_hears_of_it(self):
        before_ = [self.call("GET", "/api/docs/" + name)[1]["docs"] for name in ("items", "streams", "talk")]
        self.aged(95, "Early")
        self.assertEqual(self.asks(), ["early"])
        self.assertEqual([self.call("GET", "/api/docs/" + name)[1]["docs"] for name in ("items", "streams", "talk")], before_)


class DigestTest(OldCase):
    def test_the_digest_has_one_line_when_there_are_any(self):
        docs = {"meta": [], "streams": [], "items": [], "talk": []}
        texts = [board_digest.render_md(board_digest.build(docs, NOW, NOW, to_confirm=count)) for count in (0, 1, 3)]
        self.assertEqual(["still true?" in text for text in texts], [False, True, True])
        self.assertIn("1 old entry of what you keep asks: still true?", texts[1])
        self.assertIn("3 old entries of what you keep ask: still true?", texts[2])
        built = board_digest.build(docs, NOW, NOW, to_confirm=2)
        self.assertEqual(len([block for block in board_digest.render_blocks(built) if "still true?" in str(block["v"])]), 1)
        self.assertNotIn("still true?", str(board_digest.render_blocks(board_digest.own_part(built))))      # the phone page has no drawer

    def test_the_command_and_the_run_count_the_same(self):
        self.aged(95, "Early")
        self.assertIn("1 old entry of what you keep asks", self.cli("digest").stdout)
        store = board_server.Store(self.project / ".claude" / "board" / "data", self.project / ".claude" / "board.json")
        self.assertEqual(board_server.old_entries(store, self.project), 1)
        with mock.patch("board_digest.run_due") as run, mock.patch("board_digest.make_digest_card"), mock.patch("time.sleep", side_effect=SystemExit), self.assertRaises(SystemExit):
            board_server.run_server_cards(store, mock.Mock(), self.project)
        self.assertEqual(run.call_args.kwargs["to_confirm"](), 1)      # and the digest that the server writes is given it


if __name__ == "__main__":
    unittest.main()
