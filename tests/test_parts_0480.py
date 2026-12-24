"""Tests of a card's part of an agent's last message (0.48.0, board_parts.py): what the prompt says, how the message is taken
apart, and what lands on the cards with a fake Bob.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_parts_0480.py
"""

import unittest

import test_driver_0420  # puts the skill's folder on the path
import board_driver
import board_parts


class SplitTest(unittest.TestCase):
    def split(self, text, *labels):
        return board_parts.parts(text, list(labels or ("W90", "W91")))

    def test_the_parts_the_prompt_asks_for(self):
        text = "[W90]\nTwo files.\n\n- a\n- b\n\n[W91]\nThe long one.\n\nIt waits until W90 is done."
        self.assertEqual(self.split(text), {"W90": "Two files.\n\n- a\n- b", "W91": "The long one.\n\nIt waits until W90 is done."})

    def test_other_headings_are_understood(self):
        for text in ("W90: One.\nW91: Two.", "**W90**\nOne.\n\n**W91**\nTwo.", "## W90\nOne.\n## W91:\nTwo.", "- W90: One.\n- W91: Two.", "1. **W90:** One.\n2. **W91** - Two.",
                     "**W90: One.**\n**W91: Two.**", "w90. One.\nw91 – Two."):
            with self.subTest(text):
                self.assertEqual(self.split(text), {"W90": "One.", "W91": "Two."})

    def test_a_sentence_an_ask_a_sub_card_and_a_code_block_start_no_part(self):
        for line in ("W91 is done, so this went on.", "W91-D3 waits for you.", "W91.2: a result.", "```\nW91: a line of a file\n```"):
            with self.subTest(line):
                self.assertEqual(self.split("[W90]\n" + line)["W90"], line)

    def test_with_bracket_lines_nothing_else_starts_a_part(self):
        inside = "I looked at both.\n\n- W3: not touched\n2. W3: waits\nW3 - the later one\n**W3**\n- [W3] is next\n[W3](https://example.com) has more"
        self.assertEqual(self.split("[W1]\n" + inside + "\n\n[W3]\nDone.", "W1", "W3"), {"W1": inside, "W3": "Done."})
        self.assertEqual(self.split("```\n[W1]\n```\nW1: One.\nW3: Two.", "W1", "W3")["W3"], "Two.")

    def test_a_sentence_that_begins_with_a_bracket_starts_no_part_beside_bracket_lines(self):
        inside = "It waits.\n[W3] must be closed first.\nThen it goes on."
        self.assertEqual(self.split("[W1]\n" + inside + "\n\n**[W3]**:\nDone.", "W1", "W3"), {"W1": inside, "W3": "Done."})

    def test_words_after_the_bracket_belong_to_the_part(self):
        text = "[W1] The report is ready.\n\nW3: see there.\n\n**[W3]**: Two files."
        self.assertEqual(self.split(text, "W1", "W3"), {"W1": "The report is ready.\n\nW3: see there.", "W3": "Two files."})

    def test_a_message_without_parts_goes_by_the_cards_its_paragraphs_name(self):
        text = "I finished the count on W90.\n\nI also finished W91.\n\nNo file was changed.\n\nW90 waits until W91 is done."
        self.assertEqual(self.split(text), {"W90": "I finished the count on W90.\n\nNo file was changed.\n\nW90 waits until W91 is done.",
                                            "W91": "I also finished W91.\n\nNo file was changed.\n\nW90 waits until W91 is done."})

    def test_a_card_without_a_part(self):
        self.assertEqual(self.split("[W90]\nOne."), {"W90": "One.", "W91": ""})
        self.assertEqual(self.split(""), {"W90": "", "W91": ""})

    def test_one_card_keeps_all_but_a_heading_of_its_own_number(self):
        self.assertEqual(self.split("W90: Two files.\n\nW91 is another card.", "W90"), {"W90": "Two files.\n\nW91 is another card."})
        self.assertEqual(self.split("Two files.\n\n- a\n\n```\nls\n\npwd\n```", "W90"), {"W90": "Two files.\n\n- a\n\n```\nls\n\npwd\n```"})

    def test_what_the_prompt_says(self):
        one, two = board_parts.rule(["W90"]), board_parts.rule(["W90", "W91"])
        for said in (one, two):
            self.assertIn("Write only about this card", said)
            self.assertIn("This waits until W3 is done", said)
            self.assertIn("no heading with the card's own number", said)
        self.assertTrue(one.startswith("Your last message goes on this card only."))
        self.assertTrue(two.startswith("The replies are on 2 cards: W90, W91."))
        self.assertIn("such as [W90]", two)


class PartsOnCardsTest(test_driver_0420.DriverTest):
    SETTLE = 1.5

    def two_cards(self, message, **more):
        self.plan([{"say": message}], **more)
        self.put("streams", "second", title="Another", no=3, state="idle", owner="bob")
        first, second = self.note("One"), self.note("Two", card="second")
        self.closed(first, second)
        prompt, = self.log("prompt")
        return prompt, [line["text"] for line in self.lines()], [line["text"] for line in self.lines("second")]

    def test_each_card_gets_its_part_and_the_prompt_names_the_cards(self):
        prompt, first, second = self.two_cards("[W1]\nThe first.\n\n[W3]\nThe second.")
        self.assertEqual((first, second), (["The first."], ["The second."]))
        self.assertEqual(prompt["prompt"][0]["text"], board_driver.PROMPT + " " + board_parts.rule(["W1", "W3"]))
        self.assertIn("With replies on several cards, write one part for each card", prompt["context"])

    def test_a_mixed_message_does_not_land_whole(self):
        _, first, second = self.two_cards("W1 is counted.\n\nI also finished W3.")
        self.assertEqual((first, second), (["W1 is counted."], ["I also finished W3."]))

    def test_a_card_left_out_is_told(self):
        _, first, second = self.two_cards("[W1]\nThe first.")
        self.assertEqual((first, second), (["The first."], ["Bob wrote nothing for this card in its answer."]))

    def test_a_single_card_loses_a_heading_of_its_own_number(self):
        self.plan([{"say": "**W1: Counted.**\n\nThree files."}])
        self.closed(self.note("Count"))
        self.assertEqual(self.lines()[-1]["text"], "Counted.\n\nThree files.")


if __name__ == "__main__":
    unittest.main()
