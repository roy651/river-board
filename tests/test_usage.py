"""Tests of the usage panel: the limits and their pace (board_pace.py), the tokens (board_tokens.py), the coins (board_coins.py), the
answer of GET /api/usage and the warning (board_usage.py), and the strip and the panel on the page, whole in headless Chrome.
Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_usage.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_board import CHROME, CLI, BoardTest, status_line_json, wait_until, without_session_id  # puts the skill's folder on the path
from test_driver_0420 import DriverTest
from test_driver_page_0420 import BOB, RECORDS
from test_layout_0380 import card, probe_in_frame
import agent_antigravity
import agent_claude
import agent_codex
import board_coins
import board_digest
import board_meters
import board_pace
import board_tokens
import board_usage
from board_cards import Refused

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "antigravity" / "usage.json"
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
SECRET = "words of a conversation"


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def minutes(count):
    return timedelta(minutes=count)


class PaceTest(unittest.TestCase):
    """The pace of a limit and what it says about its reset."""

    def points(self, *pairs, resets=NOW + minutes(120)):
        return [(NOW - minutes(before), used, resets) for before, used in pairs]

    def test_the_rate_is_that_of_the_time_looked_back(self):
        self.assertAlmostEqual(board_pace.pace(self.points((60, 40), (30, 50), (0, 60)), minutes(60)), 20)
        # Two hours ago 0, an hour ago on the line between 0 and 40, not 0.
        self.assertAlmostEqual(board_pace.pace(self.points((120, 0), (30, 45), (0, 60)), minutes(60)), 30)

    def test_too_little_is_no_pace(self):
        self.assertIsNone(board_pace.pace([], minutes(60)))
        self.assertIsNone(board_pace.pace(self.points((40, 10), (0, 20)), minutes(60)))
        self.assertIsNone(board_pace.pace(self.points((19, 10), (10, 15), (0, 20)), minutes(60)))
        self.assertIsNotNone(board_pace.pace(self.points((20, 10), (10, 15), (0, 20)), minutes(60)))

    def test_a_reset_starts_the_rate_anew(self):
        new_window = self.points((50, 1), (40, 2)) + self.points((24, 4), (12, 8), (0, 12), resets=NOW + minutes(420))
        self.assertAlmostEqual(board_pace.pace(new_window, minutes(60)), 20)

    def test_an_old_figure_drawn_again_is_no_fall(self):
        """72, then an idle session's 40, then 73: one percent in 40 minutes, not 33 in 10."""
        points = self.points((40, 72), (30, 40), (10, 40), (0, 73))
        self.assertAlmostEqual(board_pace.pace(points, minutes(60)), 1.5)
        self.assertEqual([used for _, used, _ in board_pace.in_window(points)], [72, 72, 72, 73])
        self.assertIsNone(board_pace.pace(self.points((40, 1), (20, 2), (0, 3), resets=None), minutes(60)))   # nobody can tell without the reset

    def test_the_forecast(self):
        ask = lambda used, an_hour, resets=NOW + minutes(120), at=NOW: board_pace.forecast(used, at, resets, an_hour, NOW)
        self.assertEqual(ask(50, 25), {"state": "enough", "at": None})
        self.assertEqual(ask(50, 0), {"state": "enough", "at": None})
        self.assertEqual(ask(50, 50), {"state": "used_up", "at": iso(NOW + minutes(60))})
        self.assertEqual(ask(100, None), {"state": "used_up", "at": iso(NOW)})
        for unknown in (ask(50, None), ask(50, 50, None), ask(50, 50, NOW - minutes(1)), ask(50, 50, at=NOW - minutes(31))):
            self.assertEqual(unknown, {"state": "unknown", "at": None})

    def test_an_even_pace(self):
        self.assertEqual(board_pace.even_share(NOW + minutes(60), minutes(300), NOW), 80)
        self.assertIsNone(board_pace.even_share(NOW - minutes(1), minutes(300), NOW))
        self.assertIsNone(board_pace.even_share(None, minutes(300), NOW))

    def test_a_sample_is_kept_at_a_change_and_for_eight_days(self):
        folder = Path(tempfile.mkdtemp(prefix="board-usage-"))
        samples, resets = board_pace.Samples(folder), NOW + minutes(60)
        old = NOW - timedelta(days=9)
        samples.add(old, {"h5": (1, None), "d7": (2, None)})
        for before, used in ((30, 10), (20, 10), (10, 12)):
            samples.add(NOW - minutes(before), {"h5": (used, resets), "d7": (40, None)})
        samples.add(NOW, {"h5": (12, resets + timedelta(seconds=2)), "d7": (40, None)})   # the same reset, told a little otherwise
        kept = [json.loads(line) for line in (folder / "usage" / "quota.jsonl").read_text().splitlines()]
        self.assertEqual([(line["at"], line["h5"], line["d7"]) for line in kept], [(iso(NOW - minutes(30)), 10, 40), (iso(NOW - minutes(10)), 12, 40)])
        self.assertEqual(set(kept[0]), {"at", "h5", "h5reset", "d7", "d7reset"})
        self.assertEqual(len(board_pace.Samples(folder).points("h5")), 2)


class ClaudeLimitsTest(unittest.TestCase):
    """Claude's two limits, from the files the status line feeds."""

    def setUp(self):
        self.project = Path(tempfile.mkdtemp(prefix="board-usage-"))
        (self.project / ".claude" / "board" / "meters").mkdir(parents=True)

    def draw(self, name, before, **figures):
        (self.project / ".claude" / "board" / "meters" / (name + ".json")).write_text(json.dumps(dict(figures, at=iso(NOW - minutes(before)))))

    def test_a_waiting_sessions_older_figure_does_not_count(self):
        resets = iso(NOW + minutes(60))
        self.draw("busy", 5, h5=72, h5reset=resets, d7=83)
        self.draw("waits", 1, h5=40, h5reset=resets, d7=80)
        five, week = agent_claude.usage_limits(self.project)
        self.assertEqual((five["usedPercent"], five["minutes"], five["resetsAt"], five["at"]), (72, 300, NOW + minutes(60), NOW - minutes(5)))
        self.assertEqual((week["usedPercent"], week["resetsAt"]), (80, None))  # no reset known, as from an older feed: the newest

    def test_the_highest_figure_of_a_window_stays_however_old(self):
        resets = iso(NOW + minutes(60))
        self.draw("stopped", 100, h5=72, h5reset=resets)
        self.draw("waits", 1, h5=40, h5reset=resets)
        five, = agent_claude.usage_limits(self.project)
        self.assertEqual((five["usedPercent"], five["at"]), (72, NOW - minutes(100)))

    def test_after_a_reset_the_new_window_counts(self):
        self.draw("waits", 5, h5=99, h5reset=iso(NOW - minutes(3)))
        self.draw("busy", 1, h5=2, h5reset=iso(NOW + minutes(297)))
        self.assertEqual(agent_claude.usage_limits(self.project)[0]["usedPercent"], 2)

    def test_nothing_fed_is_no_limit(self):
        self.assertIsNone(agent_claude.usage_limits(self.project))
        self.draw("broken", 1, h5="72")
        self.assertIsNone(agent_claude.usage_limits(self.project))

    def test_the_feed_keeps_the_week_s_reset_and_the_model(self):
        (self.project / ".claude" / "board.json").write_text("{}")
        status = status_line_json(self.project)
        status["rate_limits"]["seven_day"]["resets_at"] = 1797004800
        meters = json.loads(board_meters.feed(status).read_text())
        self.assertEqual((meters["d7reset"], meters["model"]), ("2026-12-11T16:00:00Z", "Opus 4.5"))


class TokensTest(unittest.TestCase):
    """The tokens of the conversations' files."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="board-usage-home-"))
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_CONFIG_DIR": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.folder = self.home / ".claude" / "projects" / "-work-my-app"
        (self.folder / "s1" / "subagents").mkdir(parents=True)
        self.own, self.helper = self.folder / "s1.jsonl", self.folder / "s1" / "subagents" / "agent-1.jsonl"
        self.own.touch()
        self.tokens = board_tokens.Tokens(clock=NOW.timestamp)

    def line(self, answer, before=5, model="claude-opus-5-5", end="\n", **usage):
        numbers = dict({"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}, **usage)
        return json.dumps({"type": "assistant", "timestamp": (NOW - minutes(before)).isoformat(timespec="milliseconds").replace("+00:00", "Z"), "sessionId": "another",
                           "message": {"id": answer, "model": model, "content": [{"type": "text", "text": SECRET}], "usage": numbers}}) + end

    def write(self, path, *lines):
        with open(path, "a") as file:
            file.write("".join(lines))

    def look(self):
        self.tokens.look([(agent_claude, "s1", "/work/my.app")])
        return sorted((sid, bool(helper), tokens) for sid, helper, _, _, tokens, _ in self.tokens.minutes())

    def test_an_answer_counts_once_and_a_helper_is_told_by_its_file(self):
        self.write(self.own, self.line("a", input_tokens=10), self.line("a", input_tokens=10), json.dumps({"type": "user", "message": {"usage": SECRET}}) + "\n")
        self.write(self.helper, self.line("h", output_tokens=7))
        self.assertEqual(self.look(), [("s1", False, 10), ("s1", True, 7)])

    def test_it_reads_on_and_leaves_a_line_without_its_end(self):
        whole = self.line("b", input_tokens=5)
        self.write(self.own, self.line("a", input_tokens=10), whole[:40])
        self.assertEqual(self.look(), [("s1", False, 10)])
        self.write(self.own, whole[40:])
        with mock.patch.object(agent_claude, "usage_of", side_effect=agent_claude.usage_of) as read:
            self.assertEqual(self.look(), [("s1", False, 15)])
            self.assertEqual(read.call_count, 1)  # the first line is not read again
            self.look()
            self.assertEqual(read.call_count, 1)

    def test_a_file_that_got_shorter_is_read_anew_and_counts_nothing_twice(self):
        self.write(self.own, self.line("a", input_tokens=10), self.line("b", input_tokens=5))
        self.look()
        self.own.write_text(self.line("a", input_tokens=10))
        self.look()
        self.write(self.own, self.line("c", input_tokens=1))
        self.assertEqual(self.look(), [("s1", False, 16)])

    def test_the_first_look_goes_back_a_day_from_the_end_of_a_long_file(self):
        self.write(self.own, *[self.line("old" + str(n), before=60 * 48, input_tokens=1) for n in range(200)], self.line("new", input_tokens=3))
        with mock.patch.object(board_tokens, "STEP_BACK", 2000), mock.patch.object(agent_claude, "usage_of", side_effect=agent_claude.usage_of) as read:
            self.assertEqual(self.look(), [("s1", False, 3)])
            self.assertLess(read.call_count, 50)

    def test_a_line_longer_than_a_step_ends_the_search_all_the_same(self):
        self.write(self.own, self.line("a", input_tokens=3), json.dumps({"type": "user", "text": "x" * 9000}) + "\n")
        with mock.patch.object(board_tokens, "STEP_BACK", 1000):
            self.assertEqual(self.look(), [("s1", False, 3)])

    def test_the_weights(self):
        weigh = lambda **more: agent_claude.usage_of(self.line("a", **more).encode())[2]
        self.assertEqual([weigh(input_tokens=1), weigh(output_tokens=1), weigh(cache_read_input_tokens=1)], [4, 20, 0.2])
        self.assertEqual(weigh(cache_creation_input_tokens=3, cache_creation={"ephemeral_5m_input_tokens": 1, "ephemeral_1h_input_tokens": 2}), 1.25 * 4 + 2 * 2 * 4)
        self.assertEqual(weigh(input_tokens=1, model="claude-haiku-4-5-20251001"), 1)
        self.assertEqual(weigh(input_tokens=1, model="claude-opus-5-5[1m]"), 4)
        self.assertEqual(weigh(input_tokens=1, model="claude-of-tomorrow"), 10)

    def test_no_text_is_kept(self):
        self.write(self.own, self.line("a", input_tokens=10))
        self.look()
        self.assertNotIn("words", repr(vars(self.tokens)))
        self.assertNotIn("words", repr(agent_claude.usage_of(self.line("a").encode())))

    def test_a_conversation_started_in_another_folder_is_found(self):
        self.write(self.own, self.line("a", input_tokens=10))
        self.assertEqual(agent_claude.usage_files("s1", "/elsewhere")[0], (str(self.own), False))
        self.assertEqual(agent_claude.usage_files("s2", "/work/my.app"), [])


class CoinsTest(unittest.TestCase):
    def ledger(self, folder):
        return board_coins.Ledger(folder, lambda at: str(at)[:10])

    def test_it_is_filled_once_and_a_deleted_line_changes_nothing(self):
        folder = Path(tempfile.mkdtemp(prefix="board-usage-"))
        docs = {"talk": [{"at": "2026-12-22T10:00:00Z", "sid": "b1", "cost": 0.5}, {"at": "2026-12-23T10:00:00Z", "sid": "b1", "cost": 0.25}, {"at": "2026-12-23T11:00:00Z", "text": "no cost"}],
                "explains": [{"at": "2026-12-23T12:00:00Z", "by": "Bob", "cost": 0.02}], "meta": [{"id": "overview", "saved": {"today": {"at": "2026-12-23T13:00:00Z", "cost": 0.1}}}]}
        ledger = self.ledger(folder)
        ledger.fill(board_coins.on_the_board(docs.get))
        self.assertAlmostEqual(ledger.spent("2026-12-01", "2026-12-31"), 0.87)
        self.assertAlmostEqual(ledger.spent("2026-12-23", "2026-12-23", {"b1"}), 0.25)
        ledger.add("2026-12-24T09:00:00Z", "b1", 1)
        again = self.ledger(folder)
        again.fill(board_coins.on_the_board(lambda name: []))
        self.assertAlmostEqual(again.spent("2026-12-01", "2026-12-31"), 1.87)

    def test_the_month_starts_on_the_day_the_person_named(self):
        month = lambda day, now: [moment.strftime("%m-%d") for moment in board_usage.month_around(now, day)]
        self.assertEqual(month(1, NOW), ["12-01", "01-01"])
        self.assertEqual(month(28, NOW), ["11-28", "12-28"])
        self.assertEqual(month(24, NOW), ["12-24", "01-24"])

    def test_a_quota_that_does_not_read_is_refused(self):
        write = lambda quota: board_usage.check_writes([{"op": "update", "collection": "meta", "doc_id": "settings", "data": {"bobQuota": quota}}])
        for good in ({"coins": 50, "day": 1}, {"coins": 0.5, "day": 28}, None):
            write(good)
        for bad in ({"coins": 0, "day": 1}, {"coins": True, "day": 1}, {"coins": 50, "day": 29}, {"coins": 50, "day": 1.5}, {"coins": 50}, {"coins": float("nan"), "day": 1}, 50):
            with self.assertRaises(Refused, msg=str(bad)):
                write(bad)


class AntigravityLimitsTest(unittest.TestCase):
    def test_what_is_left_becomes_what_is_used(self):
        limits = agent_antigravity.limits_in(json.loads(FIXTURE.read_text()))
        self.assertEqual([(limit["group"], limit["minutes"], round(limit["usedPercent"], 1), limit["resetsAt"]) for limit in limits],
                         [("Gemini", 300, 10, "2026-12-23T02:00:00Z"), ("Gemini", 10080, 25, "2026-12-29T21:00:00Z"), ("Claude and GPT", 300, 0, None), ("Claude and GPT", 10080, 0, None)])

    @unittest.skipIf(os.name == "nt", "a shell script stands in for agy")
    def test_the_command_and_its_failures(self):
        folder = Path(tempfile.mkdtemp(prefix="board-usage-"))
        agy = folder / "agy"
        for script, found in (('[ "$1 $2 $#" = "usage --json 2" ] && cat "' + str(FIXTURE) + '"', 4), ("exit 1", None), ("echo no json", None), ("echo '{}'", None), ("sleep 5", None)):
            agy.write_text("#!/bin/sh\n" + script + "\n")
            agy.chmod(0o755)
            with mock.patch.object(agent_antigravity, "cli_executable", lambda: str(agy)), mock.patch.object(agent_antigravity, "LIMITS_TIMEOUT", 1):
                limits = agent_antigravity.usage_limits(folder)
            self.assertEqual(limits and len(limits), found, script)


class StandInStore:
    """What board_usage asks of the board's server."""

    def __init__(self, agents=("claude",), pages=1):
        self.lock, self.driver, self.pages, self.docs, self.log = mock.MagicMock(), None, pages, {}, []
        self.here, self.claude_ids = agents, {"home": "claude-1"}

    def session_rows(self):
        return [{"sid": name + "-1", "agent": name, "name": "home" if name == "claude" else name, "home": name == "claude", "folder": None, "listening": True} for name in self.here]

    def count(self, role):
        return self.pages

    def get(self, collection, doc_id):
        return self.docs.get(doc_id)

    def listing(self, collection):
        return []

    def write(self, writes):
        for write in writes:
            if write["collection"] == "log":
                self.log.append(write["data"]["text"])
            else:
                self.docs[write["doc_id"]] = {"data": write["data"]}

    def meta(self):
        return [dict(doc["data"], id=doc_id) for doc_id, doc in self.docs.items()]


class UsageTest(unittest.TestCase):
    def usage(self, **more):
        self.store = StandInStore(**more)
        folder = Path(tempfile.mkdtemp(prefix="board-usage-"))
        usage = board_usage.Usage(self.store, folder, folder)
        usage.zone = timezone.utc
        usage.fill_coins()
        return usage

    def running_out(self, usage, used_up_in=minutes(60), resets_in=minutes(120)):
        """Claude's 5 hours at 80 percent, on the way to be used up after that time."""
        now = datetime.now(timezone.utc)
        an_hour = 20 / (used_up_in.total_seconds() / 3600)
        usage.limits["claude"] = [{"name": "5 hours", "usedPercent": 80, "minutes": 300, "resetsAt": now + resets_in, "at": now}]
        usage.samples.lines = [{"at": iso(now - minutes(before)), "h5": 80 - an_hour * before / 60, "h5reset": iso(now + resets_in)} for before in (40, 20)]

    def test_an_agent_that_has_to_be_started_is_asked_seldom_and_only_with_a_page_open(self):
        for pages, off, asked in ((0, False, 0), (1, True, 0), (1, False, 1)):
            usage = self.usage(agents=("antigravity",), pages=pages)
            with mock.patch.object(agent_antigravity, "LIMITS", mock.Mock(return_value=None)) as limits, mock.patch("board_driver.switched_off", lambda: off), \
                    mock.patch.object(agent_antigravity, "signed_in", lambda: True):
                usage.read_limits()
                usage.read_limits()
                self.assertEqual(wait_until(lambda: limits.call_count == asked, 2) and limits.call_count, asked)
                usage.asked = {name: at - board_usage.ASK_SECONDS for name, at in usage.asked.items()}
                usage.read_limits()
                self.assertTrue(wait_until(lambda: limits.call_count == 2 * asked, 2))
        usage = self.usage(agents=("claude",))
        with mock.patch.object(agent_antigravity, "LIMITS", mock.Mock(return_value=None)) as limits:
            usage.read_limits()
            self.assertFalse(wait_until(lambda: limits.called, 0.3))

    def test_a_failed_question_leaves_the_last_figures(self):
        usage = self.usage(agents=("antigravity",))
        for answer in (agent_antigravity.limits_in(json.loads(FIXTURE.read_text())), None):
            with mock.patch.object(agent_antigravity, "LIMITS", lambda folder: answer):
                usage.ask(agent_antigravity)
        (shown,) = usage.answer()["agents"]
        self.assertEqual([(limit["id"], limit["label"]) for limit in shown["limits"]],
                         [("gemini-5h", "Gemini, 5 hours"), ("gemini-7d", "Gemini, 7 days"), ("claude-5h", "Claude and GPT, 5 hours"), ("claude-7d", "Claude and GPT, 7 days")])

    def test_a_limit_running_out_is_warned_of_once_for_its_window(self):
        usage = self.usage()
        self.running_out(usage)
        self.assertTrue(usage.answer()["agents"][0]["limits"][0]["warning"])
        usage.warn()
        usage.warn()
        self.assertEqual(len(self.store.log), 1)
        self.assertRegex(self.store.log[0], r"^Claude, 5 hours: used up about \d\d-\d\d \d\d:\d\d UTC at this pace, before the reset at \d\d-\d\d \d\d:\d\d UTC\.$")
        self.running_out(usage, resets_in=minutes(200))   # another window
        usage.warn()
        self.assertEqual(len(self.store.log), 2)

    def test_an_idle_session_makes_no_false_warning(self):
        """The busy session's file is gone for a while, and the idle one's older figure is all there is. Then the busy one draws again."""
        usage = self.usage()
        now = datetime.now(timezone.utc)
        resets = now + minutes(200)
        for before, used in ((100, 72), (55, 40), (30, 41), (10, 42)):
            usage.samples.add(now - minutes(before), {"h5": (used, resets)})
        for used in (42, 73):
            usage.limits["claude"] = [{"name": "5 hours", "usedPercent": used, "minutes": 300, "resetsAt": resets, "at": now}]
            limit, = usage.answer()["agents"][0]["limits"]
            self.assertEqual((limit["used"], limit["forecast"]["state"], limit["warning"]), (max(72, used), "enough", False))
            usage.warn()
        self.assertEqual(self.store.log, [])

    def test_a_limit_used_up_shortly_before_its_reset_is_no_warning(self):
        for before_reset, warned in ((29, 0), (31, 1)):
            usage = self.usage()
            self.running_out(usage, used_up_in=minutes(60), resets_in=minutes(60 + before_reset))
            usage.warn()
            self.assertEqual(len(self.store.log), warned)

    def test_the_home_session_hears_of_it_once_where_the_person_ticked_it(self):
        usage = self.usage()
        self.running_out(usage)
        usage.warn()
        self.assertEqual(board_usage.to_tell(self.store.meta()), [])
        self.assertEqual(board_usage.push_line(self.store.meta(), "claude:5h", timezone.utc), "")
        self.store.docs["settings"] = {"data": {"pushKinds": {"quota": True}}}
        (warned,) = board_usage.to_tell(self.store.meta())
        self.assertRegex(board_usage.push_line(self.store.meta(), "claude:5h", timezone.utc), r"^Claude, 5 hours: used up about \d\d-\d\d \d\d:\d\d, resets \d\d-\d\d \d\d:\d\d$")
        self.store.write([board_usage.told_write(self.store.meta(), [warned])])
        self.assertEqual(board_usage.to_tell(self.store.meta()), [])

    def test_bobs_month(self):
        usage = self.usage(agents=("bob",))
        today = datetime.now(timezone.utc)
        usage.coins.add(today, "bob-1", 1.2)
        (bob,) = usage.answer()["agents"]
        self.assertEqual([(limit["id"], limit["used"], limit["amount"]) for limit in bob["limits"]],
                         [("today", None, {"used": 1.2, "of": None, "unit": "coins"}), ("month", None, {"used": 1.2, "of": None, "unit": "coins"})])
        self.store.docs["settings"] = {"data": {"bobQuota": {"coins": 4, "day": 1}}}
        month = usage.answer()["agents"][0]["limits"][1]
        self.assertEqual((month["used"], month["amount"]), (30, {"used": 1.2, "of": 4, "unit": "coins"}))
        self.assertEqual(month["resets"][8:], "01T00:00:00Z")
        self.assertEqual(usage.answer()["sessions"][0]["coins"], 1.2)

    def test_the_bars_and_shares_of_this_session_its_helpers_and_others(self):
        usage = self.usage(agents=("claude",))
        self.store.claude_ids = {"home": "h", "other": "o"}
        self.store.session_rows = lambda: [dict(sid=sid, agent="claude", name=name, home=name == "home", folder=None, listening=True) for sid, name in (("h", "home"), ("o", "other"))]
        now = datetime.now(timezone.utc)
        with mock.patch.object(usage.tokens, "minutes", lambda: [("h", "", now.timestamp() // 60, 1, 100, 50), ("h", "x.jsonl", now.timestamp() // 60, 2, 200, 200), ("o", "", now.timestamp() // 60, 1, 100, 50)]):
            answer = usage.answer("Asia/Kolkata")   # half an hour off the full one
        self.assertEqual((answer["burn"]["tokensPerMinute"], answer["burn"]["cacheShare"]), (40, 0.75))
        self.assertEqual({k: v for k, v in answer["burn"]["hours"][-1].items() if k != "hour"}, {"session": 1, "helpers": 2, "others": 1})
        self.assertEqual([(s["name"], s["now"], s["today"], s["helpers"]) for s in answer["sessions"]], [("home", 10, 0.25, {"count": 1, "now": 20, "today": 0.5}), ("other", 10, 0.25, None)])
        self.assertEqual(len(answer["burn"]["hours"]), 24)

    def test_a_session_counts_from_its_connection_on(self):
        """One that only started in the folder stands under the folder's name in the record, but is not the home session."""
        usage = self.usage()
        context = usage.board_dir / "meters" / "new.json"
        context.parent.mkdir()
        context.write_text(json.dumps({"ctx": 31, "at": iso(datetime.now(timezone.utc))}))
        row = dict(sid="new", agent="claude", name="home", home=True, folder=None, start=iso(datetime.now(timezone.utc)))
        self.store.session_rows = lambda: [row]
        self.assertEqual((usage.rows(), usage.answer()["sessions"]), ([], []))
        row.update(name="docs", home=False, since=iso(datetime.now(timezone.utc)))    # after Connect its waiter listens under a name
        (docs,) = usage.answer()["sessions"]
        self.assertEqual((docs["name"], docs["context"], docs["compact"]), ("docs", 31, False))

    def test_codex_has_its_row(self):
        usage = self.usage(agents=("codex",))
        with mock.patch.object(agent_codex, "ask_codex", return_value={"rateLimits": {"primary": {"usedPercent": 4, "windowDurationMins": 300, "resetsAt": 1798200000}, "secondary": {"usedPercent": 1, "windowDurationMins": 10080}}}):
            usage.ask(agent_codex)
        (codex,) = usage.answer()["agents"]
        self.assertEqual((codex["name"], codex["note"], [(limit["id"], limit["used"], limit["resets"]) for limit in codex["limits"]]),
                         ("Codex", "ChatGPT plan", [("5h", 4, "2026-12-25T12:00:00Z"), ("7d", 1, None)]))

    def test_the_digest_names_a_limit_running_out(self):
        warned = [{"name": "Claude", "label": "7 days", "usedUp": "2026-12-24T20:00:00Z"}]
        meters = {"d7": 83, "at": "2026-12-24T10:00:00Z"}
        self.assertEqual(board_digest.meters_line(meters, timezone.utc, warned), "7 d 83%, Claude's 7 days used up about 12-24 20:00, as of 12-24 10:00")
        self.assertEqual(board_digest.meters_line(None, timezone.utc, ()), None)


class ServerTest(BoardTest):
    """The answer of the real server, and the waiter."""

    def setUp(self):
        super().setUp()
        folder = self.project / ".claude" / "board"
        (folder / "meters").mkdir(parents=True)
        now = datetime.now(timezone.utc)
        self.resets = now + minutes(120)
        (folder / "meters" / "c-1.json").write_text(json.dumps({"ctx": 55, "h5": 80, "h5reset": iso(self.resets), "d7": 40, "d7reset": iso(now + timedelta(days=5)), "at": iso(now)}))
        (folder / "usage").mkdir()
        (folder / "usage" / "quota.jsonl").write_text("".join(json.dumps({"at": iso(now - minutes(before)), "h5": used, "h5reset": iso(self.resets), "d7": 39, "d7reset": iso(now + timedelta(days=5))}) + "\n" for before, used in ((40, 60), (20, 70))))
        conversation = Path(os.environ["HOME"]) / ".claude" / "projects" / "-elsewhere" / "c-1.jsonl"
        conversation.parent.mkdir(parents=True)
        conversation.write_text(json.dumps({"type": "assistant", "timestamp": iso(now), "message": {"id": "a", "model": "claude-opus-5-5", "content": SECRET, "usage": {"input_tokens": 1000}}}) + "\n")
        (folder / "sessions.json").write_text(json.dumps({"c-1": {"agent": "claude", "folder": str(self.project), "names": {"home": {"since": iso(now), "heard": iso(now), "folder": str(self.project)}}}}))

    def usage(self):
        status, answer = self.call("GET", "/api/usage?zone=UTC")
        self.assertEqual(status, 200, answer)
        return answer

    def test_the_answer(self):
        self.start_server()
        self.assertTrue(wait_until(lambda: not self.usage()["reading"], 10))
        answer = self.usage()
        (claude,) = answer["agents"]
        self.assertEqual([(limit["id"], limit["used"], limit["forecast"]["state"], limit["warning"]) for limit in claude["limits"]], [("5h", 80, "used_up", True), ("7d", 40, "used_up", False)])
        # The week's pace is known for 40 minutes only: shown, but no reason to wake anybody.
        (home,) = answer["sessions"]
        self.assertEqual({key: home[key] for key in ("name", "agent", "home", "context", "now", "today", "compact")}, {"name": "home", "agent": "claude", "home": True, "context": 55, "now": 100, "today": 1, "compact": True})
        self.assertNotIn("words", json.dumps(answer))
        self.assertEqual(self.call("GET", "/api/usage", token="wrong")[0], 403)
        self.assertEqual(self.call("GET", "/api/usage", headers={"Origin": "http://localhost:3000"})[0], 403)

    def test_a_quota_is_checked_and_kept(self):
        self.start_server()
        write = lambda quota: self.call("POST", "/api/write", {"page": True, "writes": [{"op": "set", "collection": "meta", "doc_id": "settings", "data": {"bobQuota": quota}}]})[0]
        self.assertEqual((write({"coins": -1, "day": 1}), write({"coins": 50, "day": 1})), (400, 200))

    def test_the_waiter_wakes_the_home_session_once(self):
        self.start_server()
        self.assertTrue(wait_until(lambda: self.call("GET", "/api/docs/meta/quota")[0] == 200, 10))
        self.call("POST", "/api/write", {"page": True, "writes": [{"op": "set", "collection": "meta", "doc_id": "settings", "data": {"pushKinds": {"asks": True, "quota": True}}}]})
        wait = [sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"]
        done = subprocess.run(wait, capture_output=True, text=True, timeout=20, env=without_session_id())
        lines = done.stdout.splitlines()
        self.assertIn("A limit is about to be used up.", lines[1])
        woken = json.loads(lines[2])
        self.assertEqual({key: woken[key] for key in ("quota", "agent", "window", "resets")}, {"quota": True, "agent": "Claude", "window": "5 hours", "resets": iso(self.resets)})
        self.assertTrue(woken["todo"].endswith("board.py push-text --quota claude:5h"))
        pushed = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "push-text", "--quota", "claude:5h"], capture_output=True, text=True, timeout=20)
        self.assertTrue(pushed.stdout.startswith("Claude, 5 hours: used up about "), pushed.stdout + pushed.stderr)
        again = subprocess.Popen(wait, stdout=subprocess.PIPE, text=True, env=without_session_id())
        self.processes.append(again)
        self.assertFalse(wait_until(lambda: again.poll() is not None, 2))


@unittest.skipIf(os.name == "nt", "a shell script stands in for bob")
class BobsCoinsTest(DriverTest):
    def test_a_turn_the_board_ran_goes_into_the_ledger_when_it_ends(self):
        self.store.usage = board_usage.Usage(self.store, self.project / ".claude" / "board", self.project)
        self.plan([{"say": "Three files."}], [{"say": "Four."}])
        for text in ("How many files?", "And now?"):
            self.closed(self.note(text))
        spent = self.store.usage.coins.days
        self.assertEqual([round(sum(day.values()), 4) for day in spent.values()], [0.1])
        self.assertEqual(sum(line["cost"] for line in self.lines()), 0.1)


    def spent(self):
        return round(sum(sum(day.values()) for day in self.store.usage.coins.days.values()), 4)

    def cut_off(self, end):
        """A turn that ends so, after Bob said 0.02 coins, though the conversation cost 0.07 by then. The next turn costs 0.05."""
        self.store.usage = board_usage.Usage(self.store, self.project / ".claude" / "board", self.project)
        said = {"send": {"sessionUpdate": "usage_update", "used": 1, "size": 2, "cost": {"amount": 0.02, "currency": "XXX"}}}
        self.plan([{"tool": "make"}, said, end], [{"say": "Done."}])
        self.note("Go")
        self.assertTrue(wait_until(lambda: self.asks(), 10), self.log())
        self.assertTrue(wait_until(lambda: self.spent() == 0.02, 5), self.store.usage.coins.days)
        kept = json.loads((self.bob / "kept.json").read_text())
        (self.bob / "kept.json").write_text(json.dumps(dict(kept, costs={"conversation-1": 0.07})))
        self.answer(self.asks()[0][0], "Try again")
        self.assertTrue(wait_until(lambda: self.spent() == 0.12 and not self.store.usage.coins.open, 10), (self.store.usage.coins.days, self.store.usage.coins.open))

    def test_a_turn_whose_agent_died_is_counted_at_the_next_connect(self):
        self.cut_off({"die": True})

    def test_a_turn_that_ended_in_an_error_is_counted_at_the_next_connect(self):
        self.cut_off({"error": {"code": -32603, "message": "Internal error"}})

    def test_a_turn_cut_off_by_the_servers_end_is_counted_too(self):
        folder = Path(tempfile.mkdtemp(prefix="board-usage-"))
        ledger = lambda: board_coins.Ledger(folder, lambda at: str(at)[:10])
        first = ledger()
        first.fill([])
        first.begin("b1", 1.0)
        second = ledger()
        second.settle("b1", 1.4, "2026-12-24T10:00:00Z")
        self.assertAlmostEqual(second.spent("2026-01-01", "2099-01-01"), 0.4)
        second.settle("b1", 1.4, "2026-12-24T10:00:00Z")
        self.assertAlmostEqual(ledger().spent("2026-01-01", "2099-01-01"), 0.4)
        # A prompt after the cut was the person's own, in a terminal: the sum holds more than the board's turn.
        second.begin("b1", 1.4)
        ledger().settle("b1", 9, "2099-01-01T00:00:00Z")
        self.assertAlmostEqual(ledger().spent("2026-01-01", "2099-01-01"), 0.4)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class UsagePageTest(unittest.TestCase):
    """The strip and the panel."""

    def limit(self, id, used, even=None, state="unknown", at=None, read=1, amount=None, label=None, resets=60):
        now = datetime.now(timezone.utc)
        return {"id": id, "label": label or {"5h": "5 hours", "7d": "7 days", "today": "today", "month": "this month"}[id], "used": used, "even": even, "resets": iso(now + minutes(resets)) if used is not None else None,
                "forecast": {"state": state, "at": iso(now + minutes(at)) if at is not None else None}, "at": iso(now - minutes(read)), "amount": amount, "warning": state == "used_up", "perHour": None}

    def usage(self, claude=(), others=(), context=78, **more):
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        coins = lambda n: {"used": n, "of": None, "unit": "coins"}
        bob = {"agent": "bob", "name": "Bob", "note": "coins, no limit known", "limits": [self.limit("today", None, amount=coins(1.2)), self.limit("month", None, amount=coins(4.8))]}
        return dict({"at": iso(now), "agents": [{"agent": "claude", "name": "Claude", "note": "all sessions, helpers too", "limits": list(claude)}, bob, *others],
                     "burn": {"agent": "claude", "weekPerHour": 1.9, "tokensPerMinute": 2100000, "cacheShare": 0.95, "hours": [{"hour": iso(now - timedelta(hours=n)), "session": 28, "helpers": 72, "others": 0} for n in range(23, -1, -1)]},
                     "sessions": [{"name": "home", "agent": "claude", "sid": "c-1", "home": True, "context": context, "contextAt": iso(datetime.now(timezone.utc)), "now": 190000, "today": 0.28, "coins": None, "helpers": {"count": 6, "now": 1900000, "today": 0.72}, "compact": True},
                                  {"name": "docs", "agent": "claude", "sid": "c-2", "home": False, "context": 6, "contextAt": iso(datetime.now(timezone.utc)), "now": 0, "today": 0, "coins": None, "helpers": None, "compact": False},
                                  {"name": "bob", "agent": "bob", "sid": "b-1", "home": False, "context": None, "contextAt": None, "now": None, "today": None, "coins": 1.2, "helpers": None, "compact": False}]}, **more)

    def probe(self, usage, script, width=1400, meta=(), listening=("home",)):
        fixture = {"docs": {"streams": [card("w1", 1, "idle")], "items": [], "talk": [], "meta": [{"id": "settings"}, *meta]},
                   "listening": {"sessions": list(listening), "home": "home", "records": RECORDS, "drivable": {"bob": dict(BOB, problem="", about="")}}}
        return probe_in_frame(self, width, fixture, """
window.board.usage = async (zone) => { calls.push(["usage", zone]); return %s; };
loadMeters(); await wait(50);
const strip = () => byId("usageOpen"), panel = byId("usagePanel"), seen = (e) => getComputedStyle(e).display !== "none";
const saved = () => calls.filter(c => /meta\\//.test(c[0])).map(c => [c[0], c[1]]);
""" % json.dumps(usage) + script, ["--virtual-time-budget=20000"])

    TIGHT = property(lambda self: [self.limit("5h", 72, 81, "enough"), self.limit("7d", 83, 62, "used_up", at=0)])

    def test_the_strip_and_the_panel(self):
        result = self.probe(self.usage(self.TIGHT), """
const out = { strip: [...strip().children].filter(seen).map(e => [e.className, e.innerText.replace(/\\s+/g, " ").trim()]), label: strip().getAttribute("aria-label"), shut: panel.hidden, zone: calls.find(c => c[0] === "usage")[1] };
strip().click(); await wait(50);
out.open = !panel.hidden; out.expanded = strip().getAttribute("aria-expanded");
out.limits = [...panel.querySelectorAll(".uselimit")].map(e => [e.className, e.innerText.replace(/\\s+/g, " ").trim(), (e.querySelector(".usebar i") || { style: {} }).style.width, (e.querySelector(".usebar u") || { style: {} }).style.left]);
out.rows = [...panel.querySelectorAll("tr")].map(r => [...r.children].map(c => c.innerText.trim()));
out.burn = panel.querySelector(".useburn").innerText; out.columns = panel.querySelectorAll(".usehours > div").length;
document.body.click(); out.outside = panel.hidden; strip().click(); document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); out.escaped = [panel.hidden, document.activeElement.id];
finish(out);
""")
        self.assertEqual(result["strip"], [["usage-bad", "Claude 83%"], ["more", "Bob 4.8"]])     # the pace of the last hours is in the panel
        self.assertIn("Claude: 83% of 7 days, used up", result["label"])
        self.assertEqual((result["shut"], result["zone"], result["open"], result["expanded"]), (True, "UTC", True, "true"))
        five, week, today, month = result["limits"]
        self.assertEqual((five[0], five[2], five[3]), ("uselimit usage-ok", "72%", "81%"))
        self.assertRegex(five[1], r"^5 hours 72% resets .*\d\d:\d\d enough at this pace$")
        self.assertEqual(week[0], "uselimit usage-bad")
        self.assertRegex(week[1], r"used up today about \d\d:\d\d$")
        self.assertEqual((today[1], month[1]), ("today 1.2 coins", "this month 4.8 coins"))
        self.assertEqual(result["rows"][1:], [["home", "Claude", "78%", "190k/min", "28%", "Compact \u25be"], ["6 helpers today", "Claude", "", "1.9M/min", "72%", ""], ["docs", "Claude", "6%", "idle", "0%", ""], ["bob", "Bob", "", "", "1.2 coins", ""]])
        for words in ("1.9% of the week per hour", "2.1 million tokens a minute, nearly all read from cache", "this session 28%", "its helpers 72%"):
            self.assertIn(words, result["burn"])
        self.assertNotIn("other sessions", result["burn"])
        self.assertEqual(result["columns"], datetime.now(timezone.utc).hour + 1)
        self.assertEqual((result["outside"], result["escaped"]), (True, [True, "usageOpen"]))

    def test_the_colour_goes_by_the_pace(self):
        limits = {"under": self.limit("5h", 40, 50), "over": self.limit("5h", 60, 50), "lasts": self.limit("5h", 60, 50, "enough"), "runs out": self.limit("5h", 20, 50, "used_up", at=5),
                  "full": self.limit("5h", 96, 99), "old": self.limit("5h", 96, 50, "used_up", at=5, read=31), "amount": self.limit("today", None)}
        result = self.probe(self.usage(self.TIGHT), "const limits = %s; finish({ levels: Object.fromEntries(Object.entries(limits).map(([k, l]) => [k, limitLevel(l, Date.now())])), old: limitView(limits.old).textContent });" % json.dumps(limits))
        self.assertEqual(result["levels"], {"under": "ok", "over": "warn", "lasts": "ok", "runs out": "bad", "full": "bad", "old": "stale", "amount": ""})
        self.assertIn("read 31 min ago", result["old"])
        self.assertNotIn("used up", result["old"])

    def test_a_short_row_keeps_the_fullest_agent_then_an_icon(self):
        for width, more, agent, icon in ((1400, True, True, False), (500, False, True, False), (330, False, False, True)):
            result = self.probe(self.usage(self.TIGHT), """
finish({ more: [...strip().querySelectorAll(".more")].some(seen), agent: seen(strip().querySelector(".usage-bad")), icon: seen(strip().querySelector(".useicon")), wide: document.documentElement.scrollWidth > innerWidth, label: strip().getAttribute("aria-label") });
""", width)
            self.assertEqual((result["more"], result["agent"], result["icon"], result["wide"]), (more, agent, icon, False), width)
            self.assertIn("Claude: 83% of 7 days", result["label"])
        for width in (1400, 700, 390):
            result = self.probe(self.usage(self.TIGHT), 'strip().click(); await wait(50); const r = panel.getBoundingClientRect(); finish({ inside: r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight, sideways: panel.scrollWidth > panel.clientWidth });', width)
            self.assertEqual((result["inside"], result["sideways"]), (True, False), width)

    def test_compact_is_a_menu_of_the_home_session_alone(self):
        script = """
strip().click(); await wait(50);
const button = () => byId("compactOpen"), menu = () => panel.querySelector(".compact .popmenu"), out = { buttons: panel.querySelectorAll(".compactbtn").length, cls: button().className, shut: menu() === null };
button().focus(); button().click(); out.words = menu().textContent; out.focus = document.activeElement.id; out.open = !panel.hidden;
if (byId("compactAsk")) { byId("compactAsk").click(); await wait(50); }
out.saved = saved(); out.after = (menu() || { textContent: "" }).textContent;
document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); out.escaped = [menu() === null, panel.hidden];
finish(out);
"""
        asked = self.probe(self.usage(self.TIGHT), script)
        self.assertEqual((asked["buttons"], asked["cls"], asked["shut"], asked["focus"], asked["open"]), (1, "small compactbtn bad", True, "compactOpen", True))
        self.assertEqual([(where, data["request"]) for where, data in asked["saved"]], [("set meta/compact", 1)])
        self.assertEqual(asked["escaped"], [True, False])
        now = datetime.now(timezone.utc)
        ready = {"id": "compact", "request": 1, "handled": 1, "requestedAt": iso(now), "handledAt": iso(now), "state": "ready", "note": "All is saved.", "ctxAtReady": 78}
        self.assertIn("type /compact and press Enter. All is saved.", self.probe(self.usage(self.TIGHT), script, meta=[ready])["words"])
        self.assertIn("A gap.", self.probe(self.usage(self.TIGHT), script, meta=[dict(ready, state="hold", note="A gap.")])["words"])
        preparing = self.probe(self.usage(self.TIGHT), script, meta=[dict(ready, request=2)])
        self.assertEqual((preparing["words"], preparing["saved"]), ("Claude is saving the project's state.", []))
        nobody = self.probe(self.usage(self.TIGHT), script, listening=())
        self.assertEqual((nobody["saved"], nobody["after"].startswith("No session is listening.")), ([], True))

    def test_bobs_month_is_typed_in_the_panel(self):
        result = self.probe(self.usage(self.TIGHT), """
strip().click(); await wait(50); byId("quotaCog").click();
const out = { focus: document.activeElement.id, day: byId("quotaDay").value, words: panel.querySelector(".usequota").textContent };
type(byId("quotaCoins"), "0"); byId("quotaSave").click(); await wait(50); out.refused = [saved().length, panel.querySelector(".err").textContent, byId("quotaCoins").value];
type(byId("quotaCoins"), "50"); type(byId("quotaDay"), "15"); byId("quotaCoins").focus(); loadMeters(); await wait(50); out.kept = [byId("quotaCoins").value, document.activeElement.id];
byId("compactOpen").click(); out.beside = [!!panel.querySelector(".compact .popmenu"), byId("quotaCoins").value];
byId("quotaSave").click(); await wait(100); out.saved = saved(); out.closed = !panel.querySelector(".usequota") && !panel.hidden;
finish(out);
""")
        self.assertEqual((result["focus"], result["day"]), ("quotaCoins", "1"))
        self.assertIn("Only what the board runs is counted. What you use in a terminal or in the Bob app is missing.", result["words"])
        self.assertEqual(result["refused"], [0, "Write a number of coins above 0 and a day from 1 to 28.", "0"])
        self.assertEqual(result["kept"], ["50", "quotaCoins"])
        self.assertEqual(result["beside"], [True, "50"])  # the compact menu opens while the form is typed in
        self.assertEqual((result["saved"], result["closed"]), ([["set meta/settings", {"bobQuota": {"coins": 50, "day": 15}}]], True))

    def test_meters_off_says_how_to_turn_them_on(self):
        result = self.probe(self.usage(), """
setupCommand = "python3 '/a/board.py' meters-setup"; drawMeters(); const out = { strip: strip().innerText.replace(/\\s+/g, " "), hint: byId("metersHint").textContent }; strip().click(); await wait(50); out.panel = panel.querySelector(".usagerow").innerText; finish(out);""")
        self.assertIn("Meters off", result["strip"])
        for words in ("Type /river-board:board meters in the session", "Or run once in a terminal: python3 '/a/board.py' meters-setup"):
            self.assertIn(words, result["panel"])
            self.assertIn(words, result["hint"])

    def test_a_name_is_shown_as_text(self):
        usage = self.usage(self.TIGHT)
        usage["sessions"][1]["name"] = usage["agents"][0]["note"] = "<img src=x onerror=alert(1)>"
        result = self.probe(usage, 'strip().click(); await wait(50); finish({ images: panel.querySelectorAll("img").length, text: panel.textContent });')
        self.assertEqual(result["images"], 0)
        self.assertIn("<img src=x", result["text"])


if __name__ == "__main__":
    unittest.main()
