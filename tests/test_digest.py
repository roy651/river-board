"""Tests for the morning digest: board_digest.build on a fixture board, `board.py digest` through a real server, the
waiter leaving the server's cards alone, and the server's digest card on a fake clock.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_board  # the module, not its classes: a class imported here would run its tests twice
from test_board import CLI, NODE, PAGE, SKILL, BoardTest, parked, utc_in, wait_until, wake_lines

sys.path.insert(0, str(SKILL))
import board  # noqa: E402
import board_digest  # noqa: E402
import board_server  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "digest" / "board.json"
FIXTURE_NOW = datetime(2026, 12, 18, 7, 0, tzinfo=timezone.utc)
METERS = {"ctx": 45, "h5": 44, "h5reset": "2026-12-18T10:00:00Z", "d7": 74, "at": "2026-12-18T06:58:00Z"}


def fixture():
    docs = json.loads(FIXTURE.read_text())
    docs.pop("_about")
    return docs


def lines_of(digest):
    """Each section's title and its entries as the digest prints them."""
    return {section["title"]: [board_digest.entry_line(item) for item in section["entries"]] for section in digest["sections"]}


class DigestBuildTest(unittest.TestCase):
    def test_every_section_of_the_fixture(self):
        docs = fixture()
        digest = board_digest.build(docs, FIXTURE_NOW, board_digest.default_since(docs, FIXTURE_NOW), METERS)
        self.assertEqual(digest["since"], "2026-12-17T07:00:00Z")  # the digest card's last run
        self.assertEqual(digest["zone"], "Europe/London")         # the digest card's zone
        self.assertEqual(lines_of(digest), {
            # W2 was read through its reads document; the digest's own result card is left out.
            "Since you last read": ["W1 Unread card: Build passed."],
            # Oldest first; the answered ask, the person's own note and asks on archived or digest cards are left out.
            "Waiting on you": ["W3 Asks: Pick a host? 3 d", "W3 Asks: Merge the fix? 12 h"],
            # W6 is due after tomorrow; the paused W8 and the digest card are left out.
            "Today": ["W4 Due soon: due 12-18 15:00, waiting on the deploy",
                      "W5 Overdue: overdue since 12-18 06:00, waiting on CI",
                      "W7 Daily PRs: next run 12-18 09:00, last run 12-17 09:00: W7.1 Daily PRs (W7): run 12-17 09:00"],
            # W10 was updated yesterday evening; the archived W13 is left out.
            "Stalled": ["W9 Running stuck: running, no update for 2 d",
                        "W11 Blocked old: blocked for 5 d: IT has the ticket.",
                        "W12 Parked old: parked for 8 d, waiting on Ezra"],
        })
        self.assertEqual([section["key"] for section in digest["sections"]], ["unread", "waiting", "today", "stalled"])
        self.assertEqual(digest["meters"], "context 45%, 5 h 44% (resets 12-18 10:00), 7 d 74%, as of 12-18 06:58")

        markdown = board_digest.render_md(digest).splitlines()
        self.assertEqual(markdown[:3], ["# Morning digest of Fixture, 2026-12-18 07:00 Europe/London", "", "Since 12-17 07:00."])
        self.assertIn("## Waiting on you (2)", markdown)
        self.assertEqual(markdown[-2:], ["## Meters", digest["meters"]])

    def test_empty_sections_are_left_out(self):
        docs = {"meta": [{"id": "board", "title": "Quiet"}], "reads": [], "items": [],
                "streams": [{"id": "a", "no": 1, "title": "Read", "state": "idle", "updatedAt": "2026-12-17T20:00:00Z", "readAt": "2026-12-17T21:00:00Z"}]}
        digest = board_digest.build(docs, FIXTURE_NOW, FIXTURE_NOW - timedelta(days=1), {})
        self.assertEqual((digest["sections"], digest["meters"]), ([], None))
        self.assertEqual(board_digest.render_md(digest).splitlines()[-1], "Nothing waits on you.")
        self.assertEqual(board_digest.render_blocks(digest)[-1], {"t": "p", "v": "Nothing waits on you."})
        # With no digest card, the digest covers the last 24 hours.
        self.assertEqual(board_digest.default_since(docs, FIXTURE_NOW), FIXTURE_NOW - timedelta(days=1))

    def test_unread_counts_claudes_newest_line(self):
        """A card read after its updatedAt is listed when Claude wrote a line after the read mark; the person's own
        line does not count."""
        docs = {"meta": [{"id": "board", "title": "Lines"}], "items": [], "reads": [{"id": "a", "at": "2026-12-17T21:00:00Z"}],
                "streams": [{"id": "a", "no": 1, "title": "Answered", "state": "idle", "updatedAt": "2026-12-17T20:00:00Z"},
                            {"id": "b", "no": 2, "title": "Noted", "state": "idle", "updatedAt": "2026-12-17T20:00:00Z", "readAt": "2026-12-17T21:00:00Z"}],
                "talk": [{"id": "t1", "stream": "a", "who": "claude", "kind": "answer", "at": "2026-12-17T21:30:00Z", "text": "Answer."},
                         {"id": "t2", "stream": "b", "who": "you", "kind": "note", "at": "2026-12-17T21:30:00Z", "text": "My note."}]}
        digest = board_digest.build(docs, FIXTURE_NOW, FIXTURE_NOW - timedelta(days=1), {})
        entries = lines_and_items(digest, "unread")
        self.assertEqual([(item["card"], item["reason"]) for item in entries], [("W1", "Answer.")])

    def test_board_order_follows_the_manual_order(self):
        docs = fixture()
        docs["meta"].append({"id": "order", "ids": ["overdue", "daily", "duesoon"]})
        digest = board_digest.build(docs, FIXTURE_NOW, FIXTURE_NOW - timedelta(days=1))
        self.assertEqual([item["card"] for item in lines_and_items(digest, "today")], ["W5", "W7", "W4"])

    def test_the_result_cards_blocks_stay_short(self):
        docs = fixture()
        docs["items"] += [{"id": "more" + str(n), "stream": "asks", "askedBy": "claude", "status": "open", "title": "Ask " + str(n),
                           "updatedAt": "2026-12-17T0" + str(n) + ":00:00Z"} for n in range(7)]
        blocks = board_digest.render_blocks(board_digest.build(docs, FIXTURE_NOW, FIXTURE_NOW - timedelta(days=1), METERS))
        table = next(block for block in blocks if block["t"] == "table")
        self.assertEqual(len(table["rows"]), board_digest.BLOCK_ENTRIES_MAX)
        self.assertIn({"t": "p", "v": "... and 5 more."}, blocks)
        self.assertLessEqual(board.block_lines(blocks), board.BLOCK_LINES_MAX)

    def test_every_section_full_stays_under_checks_limit(self):
        many = lambda key: [{"id": key + str(n), "card": "W" + str(n), "title": "Card " + str(n), "reason": "a reason"} for n in range(12)]
        digest = {"board": "Full", "at": "2026-12-18T07:00:00Z", "since": "2026-12-17T07:00:00Z", "zone": "UTC", "meters": "context 50%",
                  "ice": {"text": "In your backlog longest: W1 Card 1 (since 2026-09-01). Keep or drop?", "cards": ["one"]},
                  "sections": [{"key": key, "title": key, "entries": many(key)} for key in ("unread", "waiting", "today", "stalled")]}
        blocks = board_digest.render_blocks(digest)
        self.assertLessEqual(board.block_lines(blocks), board.BLOCK_LINES_MAX)
        self.assertEqual(blocks.count({"t": "p", "v": "... and 8 more."}), 4)
        card = {"id": "r", "no": 1, "sub": 1, "parent": "d", "title": "Morning digest", "state": "done", "blocks": blocks}
        self.assertEqual(board.card_findings(card, {"items": [], "talk": []}, FIXTURE_NOW), [])

    def test_ask_times(self):
        now = FIXTURE_NOW
        time_of = lambda asked_at=None, **item: board_digest.item_time(item, asked_at, now)
        # The ask line's time comes first, then updatedAt, then the short text in its common forms.
        self.assertEqual(time_of("2026-12-14T07:00:00.123Z", updatedAt="2026-12-17T07:00:00Z"), datetime(2026, 12, 14, 7, 0, 0, 123000, tzinfo=timezone.utc))
        self.assertEqual(time_of(updatedAt="2026-12-17T07:00:00Z", updated="12-01 00:00"), datetime(2026, 12, 17, 7, 0, tzinfo=timezone.utc))
        for text, expected in [("12-17 19:00", datetime(2026, 12, 17, 19, 0)), ("12-17 19:00 UTC", datetime(2026, 12, 17, 19, 0)),
                               ("06:30", datetime(2026, 12, 18, 6, 30)), ("06:30 UTC", datetime(2026, 12, 18, 6, 30)),
                               ("23:30 UTC", datetime(2026, 12, 17, 23, 30)),     # later than now: yesterday
                               ("07:40", datetime(2026, 12, 18, 7, 40)),          # within the clock slack: today
                               ("12-25 10:00", datetime(2025, 12, 25, 10, 0)),    # later than now: last year
                               ("2026-11-30 08:00", datetime(2026, 11, 30, 8, 0)), ("2026-11-30 08:00 UTC", datetime(2026, 11, 30, 8, 0))]:
            self.assertEqual(time_of(updated=text), expected.replace(tzinfo=timezone.utc), text)
        for text in ["yesterday", "", None]:
            self.assertIsNone(time_of(updated=text), text)
        # In the digest: the ask line moves "Pick a host?" a day older; an ask with no time goes last.
        docs = fixture()
        docs["talk"] = [{"id": "t1", "stream": "asks", "kind": "ask", "item": "old", "at": "2026-12-14T07:00:00Z"}]
        docs["items"].append({"id": "notime", "stream": "asks", "askedBy": "claude", "status": "open", "title": "When?"})
        waiting = lines_of(board_digest.build(docs, now, now - timedelta(days=1)))["Waiting on you"]
        self.assertEqual(waiting, ["W3 Asks: Pick a host? 4 d", "W3 Asks: Merge the fix? 12 h", "W3 Asks: When? age unknown"])

    def test_a_deleted_digest_cards_results_stay_out(self):
        docs = fixture()
        docs["streams"] = [card for card in docs["streams"] if card["id"] != "digest"]  # meta/board still names it
        digest = board_digest.build(docs, FIXTURE_NOW, FIXTURE_NOW - timedelta(days=1))
        listed = [item["id"] for section in digest["sections"] for item in section["entries"]]
        self.assertNotIn("digest1", listed)
        self.assertEqual(lines_of(digest)["Since you last read"], ["W1 Unread card: Build passed."])

    def test_the_machines_zone(self):
        cases = [("Europe/London", "/x", "Europe/London"), ("posix/europe/london", "/x", "Europe/London"), (":right/Asia/Tokyo", "/x", "Asia/Tokyo"),
                 ("", "/var/db/timezone/zoneinfo/Asia/Jerusalem", "Asia/Jerusalem"), ("Mars/Olympus", "/usr/share/zoneinfo/posix/America/New_York", "America/New_York")]
        for tz, link, expected in cases:
            with mock.patch.dict(os.environ, {"TZ": tz}), mock.patch.object(board_digest.os.path, "realpath", return_value=link):
                self.assertEqual(board_digest.machine_zone(), expected, (tz, link))
        printed = io.StringIO()
        with mock.patch.dict(os.environ, {"TZ": "Mars/Olympus"}), mock.patch.object(board_digest.os.path, "realpath", return_value="/etc/localtime"), contextlib.redirect_stderr(printed):
            self.assertEqual(board_digest.machine_zone(), "UTC")
        self.assertEqual(printed.getvalue(), "This machine's time zone is not one zoneinfo lists: the morning digest uses UTC.\n")


def lines_and_items(digest, key):
    return next(section["entries"] for section in digest["sections"] if section["key"] == key)


class DigestCliTest(BoardTest):
    def test_digest_through_a_real_server(self):
        self.start_server()
        now = datetime.now(timezone.utc)
        hours_ago = lambda hours: board.iso(now - timedelta(hours=hours))
        self.restore_write(
            {"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Live", "lastNo": 3}},
            {"op": "set", "collection": "streams", "doc_id": "news", "data": {"no": 1, "title": "News", "state": "idle", "updatedAt": hours_ago(1), "news": "Deployed."}},
            {"op": "set", "collection": "streams", "doc_id": "asks", "data": {"no": 2, "title": "Asks", "state": "you", "updatedAt": hours_ago(5), "readAt": hours_ago(1)}},
            {"op": "set", "collection": "streams", "doc_id": "late", "data": parked("Late", hours_ago(2), no=3, updatedAt=hours_ago(4), readAt=hours_ago(1))},
            {"op": "set", "collection": "items", "doc_id": "q", "data": {"stream": "asks", "askedBy": "claude", "status": "open", "title": "Ship it?", "updatedAt": hours_ago(5)}})
        result = self.cli("digest")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertTrue(lines[0].startswith("# Morning digest of Live, "), lines[0])
        for line in ["- W1 News: Deployed.", "- W2 Asks: W2-D1 Ship it? 5 h", "- W3 Late: overdue since"]:
            self.assertTrue(any(printed.startswith(line) for printed in lines), line + " in " + result.stdout)
        self.assertNotIn("## Meters", lines)  # no meters file on this board

        digest = json.loads(self.cli("digest", "--format", "json", "--since", "2026-12-01T00:00:00Z").stdout)
        self.assertEqual(digest["since"], "2026-12-01T00:00:00Z")
        self.assertEqual([section["key"] for section in digest["sections"]], ["unread", "waiting", "today"])

        refused = self.cli("digest", "--since", "yesterday")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("--since is an ISO time", refused.stderr)

    def test_a_due_server_card_does_not_wake_the_waiter(self):
        """The server's card is long overdue; a plain card falls due 3 seconds in. The waiter wakes for the plain one
        only, so it was not woken by the server's card first."""
        self.start_server()
        server_card = dict(parked("Morning digest", utc_in(-3600), no=1, waitingOn="the next run"),
                           repeat={"every": "daily", "at": "09:00", "tz": "UTC", "by": "server", "paused": False})
        self.restore_write({"op": "set", "collection": "meta", "doc_id": "board", "data": {"title": "Test", "lastNo": 2}},
                           {"op": "set", "collection": "streams", "doc_id": "digest", "data": server_card},
                           {"op": "set", "collection": "streams", "doc_id": "plain", "data": parked("Plain", utc_in(3), no=2)})
        started = time.monotonic()
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True)
        self.processes.append(waiter)
        lines = wake_lines(waiter.communicate(timeout=20)[0])
        self.assertGreater(time.monotonic() - started, 2)
        self.assertEqual(lines[0], "1 parked card is due. echoReplies: off.")
        self.assertEqual([json.loads(line)["stream"] for line in lines[1:]], ["plain"])

    def test_the_server_makes_the_digest_card_at_its_start(self):
        """A board with a card gets its digest card when its server starts; an empty board does not."""
        environment = mock.patch.dict(os.environ, {"RIVER_BOARD_DIGEST_CARD": ""})  # BoardTest turns the card off
        environment.start()
        self.addCleanup(environment.stop)
        self.start_server()
        self.assertEqual(self.call("GET", "/api/docs/streams")[1]["docs"], [])
        self.restore_write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "First"}})
        self.processes[-1].kill()
        self.processes[-1].wait()
        self.start_server()
        server_cards = lambda: [doc for doc in self.call("GET", "/api/docs/streams")[1]["docs"] if board_digest.is_server_card(doc["data"])]
        self.assertTrue(wait_until(lambda: server_cards(), 5), "no digest card")
        card = server_cards()[0]
        self.assertEqual((card["data"]["no"], card["data"]["title"], card["data"]["state"]), (2, "Morning digest", "parked"))
        self.assertEqual(self.call("GET", "/api/docs/meta/board")[1]["data"], {"lastNo": 2, "digestCard": card["id"]})


class SessionChecksTest(unittest.TestCase):
    def test_check_and_status_leave_the_servers_cards_to_it(self):
        """A plain overdue card is a task. A server card two hours late is not mentioned; one two days late is one line
        for information. In-process: a real server would run the late cards itself."""
        now = datetime.now(timezone.utc)
        ago = lambda hours: board.iso(now - timedelta(hours=hours))
        server_card = lambda card_id, title, no, hours_late, **repeat: dict(
            parked(title, ago(hours_late), no=no, waitingOn="the next run"), id=card_id,
            repeat=dict({"every": "daily", "at": "09:00", "tz": "UTC", "by": "server", "paused": False}, **repeat))
        docs = {"meta": [{"id": "board", "title": "Test", "lastNo": 3}], "items": [], "talk": [],
                "streams": [server_card("late", "Late digest", 1, 2), server_card("down", "Down digest", 2, 48, lastRunAt="2026-12-15T07:00:00Z"),
                            dict(parked("Plain", ago(0.1), no=3), id="plain")]}
        findings = [line for card in docs["streams"] for line in board.card_findings(card, docs, now)]
        self.assertEqual(len(findings), 2, findings)
        self.assertEqual(findings[0], "For information, nothing to do: W2 Down digest has not run since 2026-12-15; the board's server runs it at its next start.")
        self.assertTrue(findings[1].startswith("W3 Plain is overdue since "), findings)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            board.status(docs, "home", "home")
        self.assertEqual([line[:9] for line in printed.getvalue().splitlines() if "OVERDUE" in line], ["W3 Plain:"])
        self.assertEqual(board.due_cards(docs, "home", "home", now), [docs["streams"][2]])


@unittest.skipUnless(NODE, "needs node")
class DigestPageTest(BoardTest):
    def test_the_page_leaves_the_session_out_of_a_server_card(self):
        """The schedule line names the board's server, and Resume and Edit schedule write a transcript line but no
        note item. Both cards are paused, so this server's own minute run leaves them alone."""
        self.start_server()
        page = PAGE.read_text()
        helper = test_board.PageCodeTest("run_page_code")
        helper.info = self.info
        paused = lambda title, no: {"no": no, "title": title, "state": "idle", "repeat": {"every": "daily", "at": "09:00", "tz": "UTC", "by": "server", "paused": True}}
        self.write({"op": "set", "collection": "streams", "doc_id": "a", "data": paused("A", 1)},
                   {"op": "set", "collection": "streams", "doc_id": "b", "data": paused("B", 2)})
        script = helper.recurring_server_script(page) + """
globalThis.listening = { home: "home" };
(async () => {
  state.db = await window.claude.use("db");
  await loadAll();
  const result = {};
  const server = { id: "x", state: "parked", due: "2020-01-01T09:00:00Z", repeat: { every: "daily", at: "09:00", tz: "UTC", by: "server", paused: false } };
  const session = Object.assign({}, server, { repeat: Object.assign({}, server.repeat, { by: null }) });
  result.lines = [recurringNote(server), recurringNote(Object.assign({}, server, { state: "idle", due: null })), recurringNote(session)];
  click("a", "Resume"); await tick(); await loadAll();
  click("b", "Edit schedule"); field("b", "at").value = "07:30"; field("b", "at").on.input();
  await saveSchedule("b"); await tick(); await loadAll();
  result.items = state.items.length;
  result.talk = (await read("/api/docs/talk")).docs.map(d => [d.data.stream, d.data.who, d.data.kind, d.data.text]).sort();
  console.log(JSON.stringify(result));
})();
"""
        result = helper.run_node(script, self.info["token"])
        self.assertIn("The board's server runs it within a minute of its start.", result["lines"][0])
        self.assertNotIn("session", result["lines"][0])
        self.assertTrue(result["lines"][1].startswith("Next run not set yet: the board's server sets it within a minute."), result["lines"][1])
        self.assertIn("Waiting for Claude to run it.", result["lines"][2])
        self.assertEqual(result["items"], 0)
        self.assertEqual(result["talk"], [["a", "you", "note", "Resumed from the page."],
                                          ["b", "you", "note", "Schedule changed from the page to daily at 07:30 UTC."]])


class DigestServerTest(unittest.TestCase):
    """The server's side on a fake clock, years ahead so every due it writes is in the future for the store's check.
    The machine's zone is UTC here."""

    START = datetime(2031, 3, 3, 6, 0, tzinfo=timezone.utc)

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="board-digest-"))
        self.store = board_server.Store(folder / "data", folder / "board.json")
        environment = mock.patch.dict(os.environ, {"TZ": "UTC", "RIVER_BOARD_DIGEST_CARD": ""})
        environment.start()
        self.addCleanup(environment.stop)

    def write(self, *writes):
        return self.store.write(list(writes))

    def card(self, doc_id):
        return self.store.get("streams", doc_id)["data"]

    def results(self, parent):
        return sorted((doc["data"] for doc in self.store.listing("streams") if doc["data"].get("parent") == parent), key=lambda card: card["sub"])

    def with_digest_card(self):
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "First", "state": "you"}},
                   {"op": "set", "collection": "items", "doc_id": "q", "data": {"stream": "w1", "askedBy": "claude", "status": "open", "title": "Ship it?", "updatedAt": "2031-03-02T06:00:00Z"}})
        return board_digest.make_digest_card(self.store, self.START)

    def at(self, day, hour, minute=0):
        return datetime(2031, 3, day, hour, minute, tzinfo=timezone.utc)

    def test_the_card_is_made_once(self):
        self.assertIsNone(board_digest.make_digest_card(self.store, self.START))  # an empty board
        self.assertEqual(self.store.listing("streams"), [])
        card_id = self.with_digest_card()
        card = self.card(card_id)
        self.assertEqual((card["no"], card["state"], card["due"], card["waitingOn"]), (2, "parked", "2031-03-03T09:00:00Z", "the next run"))
        self.assertEqual({key: card["repeat"][key] for key in ("every", "at", "tz", "by")}, {"every": "daily", "at": "09:00", "tz": "UTC", "by": "server"})
        self.assertEqual(self.store.get("meta", "board")["data"], {"lastNo": 2, "digestCard": card_id})
        self.assertIsNone(board_digest.make_digest_card(self.store, self.START))

        # Archived, then deleted: never made again.
        self.write({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"archived": True}})
        self.assertIsNone(board_digest.make_digest_card(self.store, self.START))
        self.assertEqual(board_digest.run_due(self.store, self.at(3, 9, 1)), [])  # an archived card does not run
        self.write({"op": "delete", "collection": "streams", "doc_id": card_id})
        self.assertIsNone(board_digest.make_digest_card(self.store, self.START))
        self.assertFalse(any(board_digest.is_server_card(doc["data"]) for doc in self.store.listing("streams")))

    def test_a_run_on_each_day(self):
        card_id = self.with_digest_card()
        self.assertEqual(board_digest.run_due(self.store, self.at(3, 8, 59)), [])

        first = board_digest.run_due(self.store, self.at(3, 9, 0), lambda: {"ctx": 10, "at": "2031-03-03T08:50:00Z"})
        self.assertEqual(len(first), 1)
        result = self.card(first[0])
        self.assertEqual((result["no"], result["sub"], result["parent"], result["state"]), (2, 1, card_id, "you"))
        self.assertEqual(result["title"], "Morning digest, 2031-03-03")
        self.assertEqual(result["run"], {"at": "2031-03-03T09:00:00Z", "missed": 0, "team": False})
        self.assertIn({"t": "h", "v": "Waiting on you (1)"}, result["blocks"])
        self.assertIn({"t": "p", "v": "Meters: context 10%, as of 03-03 08:50"}, result["blocks"])
        card = self.card(card_id)
        self.assertEqual((card["state"], card["due"], card["repeat"]["lastRunAt"], card["repeat"]["lastSub"]),
                         ("parked", "2031-03-04T09:00:00Z", "2031-03-03T09:00:00Z", 1))
        self.assertEqual(card["blocks"][3]["v"], ["03-03 09:00 UTC opened W2.1"])

        self.assertEqual(board_digest.run_due(self.store, self.at(3, 9, 1)), [])  # once a day
        second = board_digest.run_due(self.store, self.at(4, 9, 0))
        self.assertEqual(board.card_label(self.card(second[0])), "W2.2")
        self.assertEqual(self.card(card_id)["blocks"][3]["v"], ["03-04 09:00 UTC opened W2.2", "03-03 09:00 UTC opened W2.1"])
        # The second digest covers what came since the first one.
        self.assertIn({"t": "p", "v": "Since 03-03 09:00 UTC."}, self.card(second[0])["blocks"])

    def test_the_card_says_what_it_does(self):
        """The summary and the "What it does" section say the task and schedule, and runs leave them as they are; news
        and the Runs list say the runs. The result card's summary names the task, then how the run went."""
        card_id = self.with_digest_card()
        card = self.card(card_id)
        task = ("Daily at 09:00 UTC: the board's server writes a digest of this board (since your last read, waiting on you,"
                " today, stalled) on a card under this one.")
        self.assertEqual(card["summary"], task)
        self.assertEqual(card["news"], "New: a morning digest of the board, written by the board's server.")
        self.assertEqual([block["t"] for block in card["blocks"]], ["h", "list"])
        self.assertEqual(card["blocks"][0], {"t": "h", "v": "What it does"})
        self.assertEqual(len(card["blocks"][1]["v"]), 3)
        what_it_does = card["blocks"][:2]

        first = board_digest.run_due(self.store, self.at(3, 9, 0))
        second = board_digest.run_due(self.store, self.at(4, 9, 0))
        card = self.card(card_id)
        self.assertEqual(card["summary"], task)
        self.assertEqual(card["blocks"][:2], what_it_does)
        self.assertEqual(card["blocks"][2:], [{"t": "h", "v": "Runs"}, {"t": "list", "v": ["03-04 09:00 UTC opened W2.2", "03-03 09:00 UTC opened W2.1"]}])
        self.assertEqual(card["news"], "Last digest: W2.2 (03-04): 1 waiting on you.")

        result = self.card(second[0])
        self.assertTrue(result["summary"].startswith("Morning digest since your last read: "), result["summary"])
        self.assertEqual(result["summary"], "Morning digest since your last read: 1 waiting on you.")
        self.assertEqual(result["news"], result["summary"])
        self.assertNotEqual(self.card(first[0])["blocks"][0]["v"][:6], "Covers")  # no missed runs, no line for them

    def test_a_card_with_only_runs_gains_what_it_does(self):
        """A card made before the "What it does" section keeps its run lines and gains the section at its next run."""
        card_id = self.with_digest_card()
        old_runs = ["03-02 09:00 UTC opened W2.2", "03-01 09:00 UTC opened W2.1"]
        self.write({"op": "update", "collection": "streams", "doc_id": card_id,
                    "data": {"blocks": [{"t": "h", "v": "Runs"}, {"t": "list", "v": old_runs}],
                             "summary": "Repeats daily at 09:00 UTC, run by the board's server. Last: W2.2.", "repeat": {"lastSub": 2}}})
        board_digest.run_due(self.store, self.at(3, 9, 0))
        card = self.card(card_id)
        self.assertEqual(card["blocks"][0], {"t": "h", "v": "What it does"})
        self.assertEqual(card["blocks"][2:], [{"t": "h", "v": "Runs"}, {"t": "list", "v": ["03-03 09:00 UTC opened W2.3"] + old_runs}])
        self.assertTrue(card["summary"].startswith("Daily at 09:00 UTC: the board's server writes a digest"), card["summary"])

    def test_edit_schedule_updates_the_summary_at_once(self):
        card_id = self.with_digest_card()
        self.write({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"repeat": {"at": "07:00"}}})
        self.assertEqual(board_digest.run_due(self.store, self.at(3, 6, 1)), [])  # parked again, no digest
        self.assertTrue(self.card(card_id)["summary"].startswith("Daily at 07:00 UTC: "), self.card(card_id)["summary"])

    def test_a_renamed_runs_heading_keeps_its_lines(self):
        card_id = self.with_digest_card()
        old_runs = ["03-02 09:00 UTC opened W2.1"]
        self.write({"op": "update", "collection": "streams", "doc_id": card_id,
                    "data": {"blocks": [{"t": "h", "v": "Runs (newest first)"}, {"t": "p", "v": "One line a run."}, {"t": "list", "v": old_runs}],
                             "repeat": {"lastSub": 1}}})
        board_digest.run_due(self.store, self.at(3, 9, 0))
        self.assertEqual(self.card(card_id)["blocks"][3]["v"], ["03-03 09:00 UTC opened W2.2"] + old_runs)

    def test_one_change_is_singular(self):
        digest = {"sections": [{"key": "unread", "title": "Since you last read", "entries": [{}]}]}
        self.assertEqual(board_digest.summary(digest), "Morning digest since your last read: 1 change.")

    def test_missed_days_give_one_digest(self):
        card_id = self.with_digest_card()
        written = board_digest.run_due(self.store, self.at(6, 10))
        self.assertEqual(len(written), 1)
        self.assertEqual(self.card(written[0])["run"]["missed"], 3)  # the 4th, 5th and 6th at 09:00
        self.assertEqual(self.card(written[0])["blocks"][0], {"t": "p", "v": "Covers 3 missed runs."})
        self.assertEqual(self.card(card_id)["due"], "2031-03-07T09:00:00Z")
        self.assertEqual(board_digest.run_due(self.store, self.at(6, 10, 1)), [])
        self.assertEqual(len(self.results(card_id)), 1)

    def test_page_controls_pause_resume_edit_and_run_now(self):
        card_id = self.with_digest_card()
        # Pause, as the page writes it: out of parking, no run however late.
        self.write({"op": "update", "collection": "streams", "doc_id": card_id,
                    "data": {"repeat": {"paused": True}, "state": "idle", "waitingOn": None, "due": None, "atDue": None, "dueHandled": None}})
        self.assertEqual(board_digest.run_due(self.store, self.at(5, 10)), [])
        self.assertEqual(self.card(card_id)["state"], "idle")
        # Resume: parked for the next run, nothing run.
        self.write({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"repeat": {"paused": False}}})
        self.assertEqual(board_digest.run_due(self.store, self.at(5, 10)), [])
        self.assertEqual((self.card(card_id)["state"], self.card(card_id)["due"]), ("parked", "2031-03-06T09:00:00Z"))
        # Edit schedule to 07:00: parked again for the new time.
        self.write({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"repeat": {"at": "07:00"}}})
        self.assertEqual(board_digest.run_due(self.store, self.at(5, 10, 1)), [])
        self.assertEqual(self.card(card_id)["due"], "2031-03-06T07:00:00Z")
        # Run now: a due five seconds ahead runs at the next minute, then the card parks for its schedule.
        self.write({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"due": "2031-03-05T10:02:05Z", "dueHandled": None}})
        self.assertEqual(len(board_digest.run_due(self.store, self.at(5, 10, 3))), 1)
        self.assertEqual(self.card(card_id)["due"], "2031-03-06T07:00:00Z")
        self.assertEqual([card["sub"] for card in self.results(card_id)], [1])

    def test_other_states_are_left_alone(self):
        """Only a parked card and a resumed one (idle with no due) are the server's to park: done or running stays."""
        card_id = self.with_digest_card()
        for state in ("done", "running", "you"):
            self.write({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"state": state, "due": None, "waitingOn": None, "atDue": None}})
            version = self.store.get("streams", card_id)["version"]
            self.assertEqual(board_digest.run_due(self.store, self.at(5, 10)), [], state)
            self.assertEqual((self.card(card_id)["state"], self.store.get("streams", card_id)["version"]), (state, version), state)

    def test_a_late_start_before_the_hour_gives_one_digest(self):
        """Down over the 3rd's 09:00, back on the 4th at 08:30: one digest then, none at 09:00, the next on the 5th."""
        card_id = self.with_digest_card()
        self.assertEqual(len(board_digest.run_due(self.store, self.at(4, 8, 30))), 1)
        self.assertEqual(self.card(card_id)["due"], "2031-03-05T09:00:00Z")
        self.assertEqual(board_digest.run_due(self.store, self.at(4, 9, 1)), [])
        self.assertEqual(len(self.results(card_id)), 1)

    def test_a_late_start_in_the_evening_keeps_the_next_morning(self):
        """Down over the 3rd's 09:00, back on the 4th at 22:00: one digest then, and the next on the 5th at 09:00."""
        card_id = self.with_digest_card()
        self.assertEqual(len(board_digest.run_due(self.store, self.at(4, 22))), 1)
        self.assertEqual(self.card(card_id)["due"], "2031-03-05T09:00:00Z")

    def test_an_hours_schedule_keeps_its_beat(self):
        card_id = self.with_digest_card()
        self.write({"op": "update", "collection": "streams", "doc_id": card_id, "data": {"repeat": {"every": "hours", "hours": 6, "at": None}}})
        board_digest.run_due(self.store, self.at(3, 6))  # Edit schedule: parked again, 6 hours from now
        self.assertEqual(self.card(card_id)["due"], "2031-03-03T12:00:00Z")
        board_digest.run_due(self.store, self.at(3, 13, 10))  # 70 minutes late, less than half a period
        self.assertEqual(self.card(card_id)["due"], "2031-03-03T18:00:00Z")  # not 19:10

    def test_a_due_that_passes_before_the_write_is_parked_again(self):
        """The first clock reading is stale, so the due it gives has passed when the store checks it: the store refuses,
        and the second reading parks the card. Real times here, since the store checks against the real clock."""
        card_id = self.with_digest_card()
        self.write({"op": "update", "collection": "streams", "doc_id": card_id,
                    "data": {"repeat": {"every": "hours", "hours": 1, "at": None}, "state": "idle", "due": None, "waitingOn": None, "atDue": None}})
        real = datetime.now(timezone.utc).replace(microsecond=0)
        readings = [real - timedelta(hours=1, seconds=1), real]

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return readings.pop(0)
        with mock.patch.object(board_digest, "datetime", Clock):
            board_digest.run_due(self.store)
        self.assertEqual((self.card(card_id)["state"], self.card(card_id)["due"]), ("parked", board.iso(real + timedelta(hours=1))))
        self.assertEqual(readings, [])


if __name__ == "__main__":
    unittest.main()
