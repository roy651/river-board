"""Tests for the morning digest's Team section (river-board 0.37.0): the person's deadlines and teammates' cards that
changed since the last digest, from the board's team cache; no section without a team or without entries; the cap on
the result card; the five-part task text; the server passing its cache; `board.py digest` reading
data/team_cache.json. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_digest_w2.py
"""

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import SKILL, BoardTest  # noqa: F401  (BoardTest is the base of the CLI test below)
from test_digest import FIXTURE_NOW, fixture, lines_of

import sys
sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_digest  # noqa: E402
import board_server  # noqa: E402
import board_team  # noqa: E402

SINCE = FIXTURE_NOW - timedelta(days=1)  # 2026-12-17T07:00:00Z


def cached(card_id, label, title, state, at):
    return {"hash": "h-" + card_id, "effectiveAt": at, "card": {"id": card_id, "label": label, "title": title, "state": state}}


def team_cache(**cards):
    """A team cache as board_team.py keeps it: Alice is this board's member."""
    return {"members": [{"id": "alice", "name": "Alice"}, {"id": "bob", "name": "Bob"}, {"id": "carol", "name": "Carol"}],
            "memberId": "alice", "overview": None, "fetchedAt": "2026-12-18T06:59:00Z", "areas": [], "insights": None, "insightsAt": None,
            "cards": cards or {
                "alice": {"w1": cached("w1", "W1", "My own", "done", "2026-12-18T06:00:00Z")},
                "bob": {"w12": cached("w12", "W12", "Release", "done", "2026-12-17T20:00:00Z"),
                        "w13": cached("w13", "W13", "Docs", "running", "2026-12-16T20:00:00Z")},
                "carol": {"w3": cached("w3", "W3", "Lab", "blocked", "2026-12-18T06:30:00Z")}}}


def with_deadlines(docs):
    """The fixture with deadlines: W1 overdue, W9 due within 3 days, W10 later, and a done card overdue."""
    deadlines = {"unread": "2026-12-17", "stuck": "2026-12-21", "fresh": "2026-12-22"}
    for card in docs["streams"]:
        if card["id"] in deadlines:
            card["deadline"] = deadlines[card["id"]]
    docs["streams"].append({"id": "finished", "no": 20, "title": "Finished", "state": "done", "deadline": "2026-12-10"})
    return docs


class TeamSectionTest(unittest.TestCase):
    def title(self, docs, card_id):
        card = next(card for card in docs["streams"] if card["id"] == card_id)
        return board.card_label(card) + " " + card["title"]

    def test_deadlines_then_teammates_cards_that_changed(self):
        docs = with_deadlines(fixture())
        digest = board_digest.build(docs, FIXTURE_NOW, SINCE, None, team_cache())
        self.assertEqual(digest["sections"][-1]["key"], "team")
        self.assertEqual(lines_of(digest)["Team"], [
            self.title(docs, "unread") + ": overdue since 2026-12-17",
            self.title(docs, "stuck") + ": due 2026-12-21",
            # Newest first; Bob's W13 changed before the last digest; Alice's own card is left out.
            "Carol: W3 Lab is now blocked",
            "Bob: W12 Release is now done"])
        self.assertIn(", 4 team.", board_digest.summary(digest))  # counted in the result card's summary like the others

    def test_a_teammates_card_that_waits_on_them_names_them(self):
        cards = team_cache(bob={"w5": cached("w5", "W5", "Hooks", "you", "2026-12-18T06:00:00Z")})
        digest = board_digest.build(fixture(), FIXTURE_NOW, SINCE, None, cards)
        self.assertEqual(lines_of(digest)["Team"], ["Bob: W5 Hooks now needs Bob"])

    def test_no_section_without_a_team_or_without_entries(self):
        docs = with_deadlines(fixture())
        self.assertNotIn("team", [section["key"] for section in board_digest.build(docs, FIXTURE_NOW, SINCE).get("sections")])
        quiet = team_cache(bob={"w13": cached("w13", "W13", "Docs", "running", "2026-12-16T20:00:00Z")})
        self.assertNotIn("team", [section["key"] for section in board_digest.build(fixture(), FIXTURE_NOW, SINCE, None, quiet)["sections"]])
        # Deadlines alone count only on a team.
        self.assertIn("team", [section["key"] for section in board_digest.build(docs, FIXTURE_NOW, SINCE, None, quiet)["sections"]])

    def test_the_result_card_shows_three_then_and_n_more(self):
        moved = {"w" + str(n): cached("w" + str(n), "W" + str(n), "Card " + str(n), "running", "2026-12-18T0" + str(n) + ":00:00Z") for n in range(6)}
        digest = board_digest.build(fixture(), FIXTURE_NOW, SINCE, None, team_cache(bob=moved))
        self.assertEqual(len(lines_of(digest)["Team"]), 6)  # the markdown lists every line, as it does for every section
        blocks = board_digest.render_blocks(digest)
        start = blocks.index({"t": "h", "v": "Team (6)"})
        self.assertEqual(blocks[start + 1], {"t": "list", "v": ["Bob: W5 Card 5 is now running", "Bob: W4 Card 4 is now running", "Bob: W3 Card 3 is now running"]})
        self.assertEqual(blocks[start + 2], {"t": "p", "v": "... and 3 more."})

    def test_link_2_three_entries_per_section_with_a_team_section_four_without(self):
        docs = fixture()
        docs["items"] += [{"id": "more" + str(n), "stream": "asks", "askedBy": "claude", "status": "open", "title": "Ask " + str(n),
                           "updatedAt": "2026-12-17T0" + str(n) + ":00:00Z"} for n in range(7)]
        rows = lambda team: len(next(block for block in board_digest.render_blocks(board_digest.build(docs, FIXTURE_NOW, SINCE, None, team))
                                     if block["t"] == "table")["rows"])
        self.assertEqual((rows(None), rows(team_cache())), (4, 3))
        many = lambda key: [{"id": key + str(n), "card": "W" + str(n), "title": "Card " + str(n), "reason": "a reason"} for n in range(12)]
        digest = {"board": "Full", "at": "2026-12-18T07:00:00Z", "since": "2026-12-17T07:00:00Z", "zone": "UTC", "meters": "context 50%",
                  "sections": [{"key": key, "title": key, "entries": many(key)} for key in ("unread", "waiting", "today", "stalled", "team")]}
        for item in digest["sections"][-1]["entries"][6:]:
            item["member"] = "bob"  # 6 deadlines and 6 teammates' moves
        blocks = board_digest.render_blocks(digest)
        self.assertLessEqual(board.block_lines(blocks), board.BLOCK_LINES_MAX)
        self.assertEqual(blocks.count({"t": "p", "v": "... and 9 more."}), 5)

    def test_link_3_two_deadlines_at_most_then_teammates_moves(self):
        docs = fixture()
        for card in docs["streams"]:
            if card["id"] in ("unread", "stuck", "fresh"):
                card["deadline"] = "2026-12-10"
        digest = board_digest.build(docs, FIXTURE_NOW, SINCE, None, team_cache())
        blocks = board_digest.render_blocks(digest)
        start = blocks.index({"t": "h", "v": "Team (5)"})
        shown = blocks[start + 1]["v"]
        self.assertEqual([line.endswith("overdue since 2026-12-10") for line in shown], [True, True, False])
        self.assertEqual(shown[2], "Carol: W3 Lab is now blocked")
        self.assertEqual(blocks[start + 2], {"t": "p", "v": "... and 2 more."})

    def test_the_task_names_the_team_part_on_a_team(self):
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC"}
        self.assertEqual(board_digest.task_summary(repeat, True),
                         "Daily at 09:00 UTC: the board's server writes a digest of this board (since your last read, waiting on you,"
                         " today, stalled, team) on a card under this one.")
        self.assertEqual(board_digest.what_it_does(63, True)[1]["v"][1],
                         "The digest has five parts: what changed since you last read the board, what waits on you, what is due or runs today,"
                         " what has stalled, and on the team your deadlines and teammates' cards that changed, then the meters.")
        self.assertIn("four parts", board_digest.what_it_does(63)[1]["v"][1])


class TeamDigestServerTest(unittest.TestCase):
    """The server's run on a fake clock with a team cache given as the server gives it."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="board-digest-w2-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.folder = folder
        self.store = board_server.Store(folder / "data", folder / "board.json")
        environment = mock.patch.dict(os.environ, {"TZ": "UTC", "RIVER_BOARD_DIGEST_CARD": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "First", "state": "idle", "deadline": "2031-03-04"}}])
        self.card_id = board_digest.make_digest_card(self.store, datetime(2031, 3, 3, 6, 0, tzinfo=timezone.utc))

    def test_a_run_on_a_team_writes_the_team_section_and_five_parts(self):
        cache = team_cache(bob={"w12": cached("w12", "W12", "Release", "done", "2031-03-03T08:00:00Z")})
        written = board_digest.run_due(self.store, datetime(2031, 3, 3, 9, 1, tzinfo=timezone.utc), team=lambda: cache)
        result = self.store.get("streams", written[0])["data"]
        start = result["blocks"].index({"t": "h", "v": "Team (2)"})
        self.assertEqual(result["blocks"][start + 1], {"t": "list", "v": ["W1 First: due 2031-03-04", "Bob: W12 Release is now done"]})
        parent = self.store.get("streams", self.card_id)["data"]
        self.assertIn("stalled, team)", parent["summary"])
        self.assertIn("five parts", parent["blocks"][1]["v"][1])

    def test_a_run_on_no_team_keeps_four_parts(self):
        written = board_digest.run_due(self.store, datetime(2031, 3, 3, 9, 1, tzinfo=timezone.utc), team=lambda: None)
        result = self.store.get("streams", written[0])["data"]
        self.assertFalse(any(block.get("v", "").startswith("Team") for block in result["blocks"] if block["t"] == "h"))
        self.assertIn("four parts", self.store.get("streams", self.card_id)["data"]["blocks"][1]["v"][1])

    def test_the_server_gives_a_copy_of_its_cache_and_none_off_a_team(self):
        board_dir = self.folder / "board"
        board_dir.mkdir()
        link = board_team.TeamLink(None, board_dir, lambda: 0)
        self.assertIsNone(board_server.team_cache(link))
        (board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "t", "memberId": "alice", "name": "Alice", "role": "member"}))
        link.cache = team_cache()
        copy = board_server.team_cache(link)
        self.assertEqual(copy, dict(link.cache, backlogReady=0, overviewComes=False))  # beside the copy, how many cards of the backlog are ready, and whether the team has an overview today
        copy["cards"]["bob"].clear()
        self.assertEqual(len(link.cache["cards"]["bob"]), 2, "the digest got the cache itself, not a copy")

    def test_link_6_the_member_id_comes_from_team_json_when_the_cache_has_none(self):
        board_dir = self.folder / "board"
        board_dir.mkdir()
        (board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "t", "memberId": "alice", "name": "Alice", "role": "member"}))
        link = board_team.TeamLink(None, board_dir, lambda: 0)
        link.cache = dict(team_cache(), memberId=None)
        self.assertEqual(board_server.team_cache(link)["memberId"], "alice")


class TeamDigestCliTest(BoardTest):
    def test_board_py_digest_reads_the_team_cache_file(self):
        self.start_server()
        now = datetime.now(timezone.utc)
        deadline = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")  # within 3 days in any zone the digest picks
        self.restore_write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Live", "lastNo": 1}},
                           {"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "Ship", "state": "idle", "deadline": deadline}})
        data_dir = self.project / ".claude" / "board" / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "team_cache.json").write_text(json.dumps(team_cache(bob={"w12": cached("w12", "W12", "Release", "done", board.iso(now - timedelta(hours=1)))})))
        digest = json.loads(self.cli("digest", "--format", "json").stdout)
        team = next(section for section in digest["sections"] if section["key"] == "team")
        self.assertEqual([board_digest.entry_line(item) for item in team["entries"]], ["W1 Ship: due " + deadline, "Bob: W12 is now done"])  # no title: an agent reads this (board_passed.py)
        (data_dir / "team_cache.json").unlink()
        digest = json.loads(self.cli("digest", "--format", "json").stdout)
        self.assertNotIn("team", [section["key"] for section in digest["sections"]])

    def test_link_6_board_py_digest_takes_the_member_id_from_team_json(self):
        self.start_server()
        board_dir = self.project / ".claude" / "board"
        (board_dir / "data").mkdir(parents=True, exist_ok=True)
        moved = board.iso(datetime.now(timezone.utc) - timedelta(hours=1))
        cache = dict(team_cache(alice={"w5": cached("w5", "W5", "Mine", "running", moved)}, bob={"w12": cached("w12", "W12", "Release", "done", moved)}), memberId=None)
        (board_dir / "data" / "team_cache.json").write_text(json.dumps(cache))
        (board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": "t", "memberId": "alice", "name": "Alice", "role": "member"}))
        digest = json.loads(self.cli("digest", "--format", "json").stdout)
        team = next(section for section in digest["sections"] if section["key"] == "team")
        self.assertEqual([board_digest.entry_line(item) for item in team["entries"]], ["Bob: W12 is now done"])


if __name__ == "__main__":
    unittest.main()
