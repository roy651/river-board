"""Tests of who sees a card, 0.60.0 (board_seen_by.py): the rules alone, without a board. Every doubt gives nobody.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_seen_by_0600.py
"""

import re
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
sys.path.insert(0, str(SKILL))
import board_seen_by  # noqa: E402

PLATFORM, SHOP, LEFT = "a" * 12, "b" * 12, "c" * 12
ENTRIES = [{"id": "p", "name": "Pipelines", "session": "home"}, {"id": "s", "name": "Shop front", "session": "home"}, {"id": "n", "name": "Notes", "session": "home"}, {"id": "old", "name": "Before", "session": "home"}]
SETTINGS = {"default": "", "home": "home", "boards": {"a:p": PLATFORM, "a:s": SHOP, "a:n": "", "a:old": LEFT, "s:home": PLATFORM, "s:bob": SHOP}}
TIE = {"id": "t1", "link": "work-1", "inTeam": PLATFORM}
# Each card, and who sees it.
CARDS = {
    "own": ({}, PLATFORM), "bobs": ({"owner": "bob"}, SHOP), "unknown-session": ({"owner": "zoe"}, ""), "p": ({"area": "Pipelines"}, PLATFORM), "s": ({"area": "Shop front"}, SHOP), "n": ({"area": "Notes"}, ""),
    "left": ({"area": "Before"}, ""), "tag": ({"area": "No board"}, PLATFORM), "odd-area": ({"area": 7}, ""), "odd-owner": ({"owner": ["home"]}, ""),
    "p-under-p": ({"area": "Pipelines", "parent": "p"}, PLATFORM), "p-three-deep": ({"parent": "p-under-p"}, PLATFORM), "s-under-p": ({"area": "Shop front", "parent": "p"}, ""), "s-three-deep": ({"area": "Shop front", "parent": "s-under-p"}, ""),
    "circle": ({"area": "Shop front", "parent": "circle-2"}, ""), "circle-2": ({"area": "Shop front", "parent": "circle"}, ""), "no-parent": ({"area": "Shop front", "parent": "gone"}, SHOP),
    "archived": ({"area": "Shop front", "archived": True}, SHOP), "under-archived": ({"area": "Shop front", "parent": "archived"}, SHOP),
    "work": ({"area": "Pipelines", "teamCard": TIE}, PLATFORM), "work-elsewhere": ({"area": "Shop front", "teamCard": TIE}, ""), "work-untold": ({"area": "Pipelines", "teamCard": {"id": "t1", "link": "work-1"}}, ""),
}


def sight(**fields):
    return board_seen_by.Sight(**dict({"cards": {card_id: card for card_id, (card, _) in CARDS.items()}, "entries": ENTRIES, "home": "home", "settings": SETTINGS, "teams": frozenset((PLATFORM, SHOP))}, **fields))


def all_of(found):
    return {card_id: board_seen_by.seer(card_id, found) for card_id in found.cards}


class SeerTest(unittest.TestCase):
    maxDiff = None

    def test_the_table(self):
        self.assertEqual(all_of(sight()), {card_id: key for card_id, (_, key) in CARDS.items()})

    def test_settings_that_are_missing_or_broken_give_nobody(self):
        self.assertEqual(set(all_of(sight(settings=None)).values()), {""})
        for broken in (None, [], {}, dict(SETTINGS, boards=[]), dict(SETTINGS, default=None), dict(SETTINGS, home=None), dict(SETTINGS, boards={"a:p": None})):
            self.assertIsNone(board_seen_by.settings_of(broken), broken)

    def test_the_default(self):
        found = all_of(sight(settings={"default": PLATFORM, "home": "home", "boards": {"a:n": ""}}))
        self.assertEqual((found["unknown-session"], found["s"], found["n"], found["odd-area"]), (PLATFORM, PLATFORM, "", ""))
        self.assertEqual([board_seen_by.default_for(keys) for keys in ([PLATFORM], [PLATFORM, SHOP], [])], [PLATFORM, "", ""])

    def test_a_new_name_of_the_home_session(self):
        found = all_of(sight(home="bob"))
        self.assertEqual([found[card_id] for card_id in ("own", "tag", "bobs", "p", "s")], ["", "", "", PLATFORM, SHOP])


class ToldTest(unittest.TestCase):
    def test_no_name_of_another_teams_people(self):
        told_of = {"news": {"inTeam": PLATFORM, "text": "Blake's W12 is done"}}
        card = {"state": "blocked", "blocked": "Waiting on Blake's W12", "blockedBy": {"member": "blake", "card": "w12", "inTeam": PLATFORM}, "news": "Blake's W12 is done", "toldOf": told_of, "parent": "gone"}
        told, items = board_seen_by.for_team(card, [{"askedBy": "team", "inTeam": PLATFORM}, {"askedBy": "claude"}], SHOP, {})
        self.assertEqual((told["blocked"], told["news"], "blockedBy" in told, "parent" in told, items), (board_seen_by.OUTSIDE, None, False, False, [{"askedBy": "claude"}]))
        self.assertEqual(board_seen_by.for_team(dict(card, parent="there"), [], PLATFORM, {"there": {}})[0], dict(card, parent="there"))


class OnePlaceTest(unittest.TestCase):
    def test_no_server_team_and_a_link_takes_its_files_from_its_folder(self):
        for path in SKILL.glob("*.py"):
            self.assertIsNone(re.search(r"\bserver\.team\b", path.read_text(encoding="utf-8")), path.name)
        for name in ("board_team.py", "board_shared.py"):
            self.assertIsNone(re.search(r"self\.(?:link\.)?board_dir / ", (SKILL / name).read_text(encoding="utf-8")), name)


if __name__ == "__main__":
    unittest.main()
