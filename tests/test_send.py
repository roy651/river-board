"""Tests of the usage statistics' sending part (board_send.py): the line, the request, when to send and when to ask, against a
server of this process; the routes and the sending thread on a real board server; the page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_send.py
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import test_board
import test_team3_page
from test_board import CHROME, wait_until
from test_layout_0380 import card, probe_in_frame

sys.path.insert(0, str(test_board.SKILL))
import board_platform  # noqa: E402
import board_send  # noqa: E402
import board_stats  # noqa: E402
from board_cards import Refused  # noqa: E402

NOW = datetime(2026, 5, 10, 12, 0, tzinfo=timezone.utc)
TOKEN = "s3cret-token"


def day(back, now=NOW):
    return (now - timedelta(days=back)).strftime("%Y-%m-%d")


def add_counts(board_dir, of_day, stat="rb.ask.created", attrs=None, n=2):
    path = board_stats.day_file(board_dir, of_day)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as file:
        file.write(json.dumps({"stat": stat, "attrs": {"kind": "question"} if attrs is None else attrs, "n": n}) + "\n")


def day_of(body):
    """The `day` attribute that every data point of one request has."""
    days = {attribute["value"]["stringValue"] for metric in body["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]
            for point in metric["sum"]["dataPoints"] for attribute in point["attributes"] if attribute["key"] == "day"}
    assert len(days) == 1, days
    return days.pop()


class Collector:
    """A statistics server of this process: answers `code`, `content_type` and `body` to every request and keeps them. `heard`, when
    set, is called after each one. stop() leaves the port closed."""

    def __init__(self, code=200):
        self.code, self.requests, self.headers, self.port = code, [], {}, 0
        self.content_type, self.body, self.heard = "application/json", b"{}", None
        self.start()

    def start(self):
        collector = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                collector.requests.append({"path": self.path, "authorization": self.headers["Authorization"], "body": json.loads(body)})
                if collector.heard:
                    collector.heard()
                self.send_response(collector.code)
                for name, value in collector.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Type", collector.content_type)
                self.send_header("Content-Length", str(len(collector.body)))
                self.end_headers()
                self.wfile.write(collector.body)

            def log_message(self, *arguments):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def line(self, token=TOKEN):
        return "http://127.0.0.1:%d#%s" % (self.port, token)

    def days(self):
        return [day_of(request["body"]) for request in self.requests]


class Machine(unittest.TestCase):
    """A home folder of its own, with nothing switched off, and a board's folder."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="send-home-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home), "RIVER_BOARD_TELEMETRY": "", "DO_NOT_TRACK": "",
                                                   "no_proxy": "127.0.0.1"})
        environment.start()
        self.addCleanup(environment.stop)
        self.board_dir = self.home / "project" / ".claude" / "board"
        self.board_dir.mkdir(parents=True)

    def collector(self, code=200):
        collector = Collector(code)
        self.addCleanup(collector.stop)
        return collector

    def send(self, now=NOW):
        board_send.send_due(self.board_dir, lambda: "abc123", "9.9.9", now)

    def sent(self):
        return json.loads(board_send.sent_path(self.board_dir).read_text(encoding="utf-8"))


class LineTest(unittest.TestCase):
    def test_address_and_token(self):
        self.assertEqual(board_send.parse_line("  http://stats.example:4340#abc \n"), ("http://stats.example:4340", "abc", "stats.example:4340"))
        self.assertEqual(board_send.parse_line("https://example.org/in/#a-b_c=="), ("https://example.org/in", "a-b_c==", "example.org"))

    def test_what_is_no_line_is_refused_without_repeating_it(self):
        for line in ("", "http://stats.example", "http://stats.example#", "stats.example:4340#" + TOKEN, "ftp://stats.example#" + TOKEN,
                     "http://#" + TOKEN, "http://stats.example:port#" + TOKEN, "http://stats.example#" + TOKEN + " more",
                     "http://stats example#" + TOKEN, "http://user@stats.example#" + TOKEN, "http://stats.example/?a=1#" + TOKEN):
            with self.subTest(line=line):
                with self.assertRaises(ValueError) as refusal:
                    board_send.parse_line(line)
                self.assertNotIn(TOKEN, str(refusal.exception))


class PayloadTest(unittest.TestCase):
    def test_one_day_as_the_server_reads_it(self):
        totals = [{"stat": "rb.ask.answered", "attrs": {"kind": "question", "channel": "page"}, "value": 3},
                  {"stat": "rb.ask.answered", "attrs": {"kind": "action", "channel": "phone"}, "value": 1},
                  {"stat": "rb.health.errors", "attrs": {"route": "write", "code": 409}, "value": 2}]
        body = board_send.payload("2026-05-09", totals, "inst", "team", "9.9.9", NOW)
        (resource,) = body["resourceMetrics"]
        self.assertEqual(resource["resource"]["attributes"], [{"key": key, "value": {"stringValue": value}} for key, value in
                                                              (("service.name", "river-board"), ("rb.install", "inst"), ("rb.team", "team"), ("rb.version", "9.9.9"))])
        (scope,) = resource["scopeMetrics"]
        self.assertEqual(scope["scope"], {"name": "river-board"})
        answered, errors = scope["metrics"]
        self.assertEqual((answered["name"], errors["name"]), ("rb.ask.answered", "rb.health.errors"))
        self.assertEqual((answered["sum"]["aggregationTemporality"], answered["sum"]["isMonotonic"], len(answered["sum"]["dataPoints"])), (1, True, 2))
        start = str(int(datetime(2026, 5, 9, tzinfo=timezone.utc).timestamp()) * 10 ** 9)
        self.assertEqual(errors["sum"]["dataPoints"], [{
            "attributes": [{"key": "day", "value": {"stringValue": "2026-05-09"}}, {"key": "code", "value": {"intValue": "409"}},
                           {"key": "route", "value": {"stringValue": "write"}}],
            "startTimeUnixNano": start, "timeUnixNano": str(int(NOW.timestamp()) * 10 ** 9), "asInt": "2"}])


class ScheduleTest(unittest.TestCase):
    def test_a_failure_in_a_row_waits_longer_up_to_a_day(self):
        sent = {"failures": 0, "nextTryAt": None, "refused": None}
        waits = []
        for _ in range(7):
            board_send.note_failure(sent, None, NOW)
            waits.append((board_send.moment(sent["nextTryAt"]) - NOW) / timedelta(hours=1))
        self.assertEqual((waits, sent["refused"]), ([1, 2, 4, 8, 24, 24, 24], None))

    def test_only_a_4xx_is_a_refusal(self):
        for code, refused in ((401, True), (403, True), (404, True), (429, True), (None, False), (500, False), (503, False), (302, False), (204, False)):
            with self.subTest(code=code):
                sent = {"failures": 0, "nextTryAt": None, "refused": None}
                board_send.note_failure(sent, code, NOW)
                self.assertEqual(sent["refused"], {"code": code, "at": NOW.isoformat()} if refused else None)

    def test_what_the_page_says_of_a_refusal(self):
        self.assertEqual([board_send.reason_of(code) for code in (401, 403, 404, 400)],
                         ["the server refused the token", "the server refused the token", "wrong address", "the server answered 400"])

    def test_when_the_question_is_asked(self):
        def asks(days_later, choice=None, line="", answered=False, dismissed=False):
            choices = {"choice": choice, "line": line, "answeredAt": NOW.isoformat() if answered else None, "dismissedAt": NOW.isoformat() if dismissed else None}
            return board_send.ask_now(choices, NOW + timedelta(days=days_later))
        self.assertTrue(asks(0))                                                                  # never chosen: at once
        self.assertEqual([asks(d, dismissed=True) for d in (0, 6, 7)], [False, False, True])      # then weekly after a dismissal
        self.assertEqual([asks(d, "yes", answered=True) for d in (0, 6, 7)], [False, False, True])  # yes without a line: weekly
        self.assertEqual([asks(d, "no", answered=True) for d in (0, 29, 30)], [False, False, True])  # no: every 30 days
        self.assertEqual([asks(d, "yes", "http://h#t", answered=True) for d in (0, 400)], [False, False])


class SendTest(Machine):
    def choose(self, line, choice="yes", now=NOW):
        board_send.change(self.board_dir, {"choice": choice, "line": line}, now)

    def test_nothing_is_sent_before_a_yes_with_a_line_or_when_switched_off(self):
        server = self.collector()
        add_counts(self.board_dir, day(1))
        self.send()
        self.choose(server.line(), "no")
        self.send()
        self.choose("", "yes")
        self.send()
        self.choose(server.line(), "yes")
        for variable, value in (("RIVER_BOARD_TELEMETRY", "off"), ("DO_NOT_TRACK", "1")):
            with mock.patch.dict(os.environ, {variable: value}):
                self.send()
        self.assertEqual(server.requests, [])
        self.assertFalse(board_send.sent_path(self.board_dir).exists())
        self.send()
        self.assertEqual(server.days(), [day(1)])

    def test_a_day_is_marked_only_on_200_and_all_that_is_missing_follows_oldest_first(self):
        server = self.collector()
        self.choose(server.line())
        add_counts(self.board_dir, day(6))
        add_counts(self.board_dir, day(0))  # today is not over
        self.send()
        self.assertEqual((server.days(), list(self.sent()["days"])), ([day(6)], [day(6)]))
        self.assertEqual((server.requests[0]["path"], server.requests[0]["authorization"]), ("/v1/metrics", "Bearer " + TOKEN))

        for back in (1, 4, 2, 3):
            add_counts(self.board_dir, day(back))
        server.code, server.requests = 401, []
        self.send()
        self.assertEqual((server.days(), list(self.sent()["days"])), ([day(4)], [day(6)]))
        self.assertEqual((self.sent()["refused"]["code"], self.sent()["nextTryAt"]), (401, (NOW + timedelta(hours=1)).isoformat()))
        self.send(NOW + timedelta(minutes=59))
        self.assertEqual(len(server.requests), 1)

        server.stop()
        self.send(NOW + timedelta(hours=1))
        self.assertEqual((list(self.sent()["days"]), self.sent()["nextTryAt"]), ([day(6)], (NOW + timedelta(hours=3)).isoformat()))
        self.assertEqual(self.sent()["refused"]["code"], 401)  # no server takes no refusal back

        server.code, server.requests = 200, []
        server.start()
        self.send(NOW + timedelta(hours=3))
        self.assertEqual(server.days(), [day(4), day(3), day(2), day(1)])
        self.assertEqual(sorted(self.sent()["days"]), [day(6), day(4), day(3), day(2), day(1)])
        self.assertEqual((self.sent()["refused"], self.sent()["nextTryAt"], self.sent()["failures"]), (None, None, 0))

    def send_five_days(self, heard):
        """Sends five days with counts, after a yes; `heard` runs as the collector takes each request. Gives the collector."""
        collector = self.collector()
        for back in range(1, 6):
            add_counts(self.board_dir, day(back))
        board_send.change(self.board_dir, {"choice": "yes", "line": collector.line()}, NOW)
        collector.heard = lambda: heard(collector)
        board_send.send_due(self.board_dir, lambda: "", "1", NOW)
        return collector

    def test_a_no_said_while_sending_stops_the_rest(self):
        def heard(collector):
            if len(collector.requests) == 3:
                board_send.change(self.board_dir, {"choice": "no"}, NOW)

        self.assertEqual(self.send_five_days(heard).days(), [day(5), day(4), day(3)])

    def test_a_new_or_removed_line_stops_the_rest(self):
        for line in ("http://127.0.0.1:1#other", ""):
            with self.subTest(line=line):
                shutil.rmtree(self.board_dir, ignore_errors=True)
                self.board_dir.mkdir(parents=True)
                collector = self.send_five_days(lambda collector: board_send.change(self.board_dir, {"line": line}, NOW))
                self.assertEqual(collector.days(), [day(5)])

    def test_only_the_collectors_json_answer_counts_as_stored(self):
        collector = self.collector()
        add_counts(self.board_dir, day(1))
        board_send.change(self.board_dir, {"choice": "yes", "line": collector.line()}, NOW)
        refused = (("text/html", b"<html>Sign in</html>"), ("text/html", b"{}"), ("application/json", b"<html>Sign in</html>"),
                   ("application/json", b"[]"), ("application/json", b""))
        for tries, (content_type, body) in enumerate(refused, 1):
            collector.content_type, collector.body = content_type, body
            board_send.send_due(self.board_dir, lambda: "", "1", NOW + timedelta(days=tries - 1, hours=1))
            sent = board_send.read_sent(self.board_dir, board_send.read_choices()["lineAt"])
            self.assertEqual((day(1) in sent["days"], sent["failures"], sent["refused"]), (False, tries, None), (content_type, body))
        collector.content_type, collector.body = "application/json; charset=utf-8", b'{"partialSuccess":{}}'
        board_send.send_due(self.board_dir, lambda: "", "1", NOW + timedelta(days=10))
        self.assertIn(day(1), board_send.read_sent(self.board_dir, board_send.read_choices()["lineAt"])["days"])

    def test_without_a_server_it_waits_and_says_nothing(self):
        server = self.collector()
        self.choose(server.line())
        server.stop()
        add_counts(self.board_dir, day(1))
        self.send()
        self.assertEqual((self.sent()["days"], self.sent()["refused"], self.sent()["nextTryAt"]), ({}, None, (NOW + timedelta(hours=1)).isoformat()))
        self.assertEqual(board_send.status(self.board_dir, NOW)["refused"], None)

    def test_a_redirect_is_not_followed(self):
        server, elsewhere = self.collector(302), self.collector()
        server.headers = {"Location": elsewhere.line().partition("#")[0]}
        self.choose(server.line())
        add_counts(self.board_dir, day(1))
        self.send()
        self.assertEqual((len(server.requests), elsewhere.requests, self.sent()["days"], self.sent()["refused"]), (1, [], {}, None))

    def test_a_new_line_takes_the_refusal_back_and_tries_at_once(self):
        server = self.collector(401)
        self.choose(server.line("old"))
        add_counts(self.board_dir, day(1))
        self.send()
        self.assertEqual(board_send.status(self.board_dir, NOW)["refused"]["reason"], "the server refused the token")
        self.assertIsNone(board_send.change(self.board_dir, {"line": server.line("new")}, NOW + timedelta(minutes=1))["refused"])
        server.code = 200
        self.send(NOW + timedelta(minutes=2))
        self.assertEqual((server.requests[-1]["authorization"], list(self.sent()["days"])), ("Bearer new", [day(1)]))

    def test_an_empty_day_is_marked_without_a_request_and_old_days_are_left(self):
        server = self.collector()
        self.choose(server.line())
        add_counts(self.board_dir, day(31))
        add_counts(self.board_dir, day(30))
        board_stats.day_file(self.board_dir, day(2)).write_text("torn", encoding="utf-8")
        self.send()
        self.assertEqual((server.days(), sorted(self.sent()["days"])), ([day(30)], [day(30), day(2)]))
        self.send(NOW + timedelta(days=2))  # the entry of 30 days back is now 32 days back
        self.assertEqual((len(server.requests), list(self.sent()["days"])), (1, [day(30), day(2)]))

    def test_each_board_has_its_own_id(self):
        first = board_send.install_id(self.make_stats_folder(self.board_dir))
        other = board_send.install_id(self.make_stats_folder(self.home / "other"))
        self.assertEqual(board_send.install_id(self.board_dir), first)
        self.assertNotEqual(first, other)
        self.assertRegex(first, "^[0-9a-f]{32}$")

    def make_stats_folder(self, board_dir):
        (board_dir / board_stats.FOLDER).mkdir(parents=True)
        return board_dir

    def test_the_token_stays_out_of_every_answer_and_of_the_board(self):
        server = self.collector(401)
        answers = [board_send.change(self.board_dir, {"choice": "yes", "line": server.line()}, NOW)]
        add_counts(self.board_dir, day(1))
        self.send()
        answers.append(board_send.status(self.board_dir, NOW))
        for answer in answers:
            self.assertEqual((answer["lineSet"], answer["host"]), (True, "127.0.0.1:%d" % server.port))
            self.assertNotIn(TOKEN, json.dumps(answer))
        self.assertEqual([path.name for path in self.board_dir.rglob("*") if path.is_file() and TOKEN in path.read_text(encoding="utf-8")], [])
        self.assertIn(TOKEN, (self.home / ".claude" / "river-board" / "stats.json").read_text(encoding="utf-8"))

    def test_two_boards_keep_what_the_other_wrote(self):
        other = self.home / "other"
        board_send.change(self.board_dir, {"choice": "yes"}, NOW)
        board_send.change(other, {"line": "http://stats.example#" + TOKEN}, NOW)
        choices = board_send.read_choices()
        self.assertEqual((choices["choice"], choices["line"]), ("yes", "http://stats.example#" + TOKEN))

    def test_a_change_waits_for_the_one_of_another_board(self):
        board_send.change(self.board_dir, {"choice": "no"}, NOW)
        with open(board_send.choices_path().with_name("stats.json.lock"), "ab") as lock:
            self.assertTrue(board_platform.lock_exclusive(lock))  # as another board holds it
            writer = threading.Thread(target=board_send.change, args=(self.board_dir, {"choice": "yes"}, NOW))
            writer.start()
            writer.join(0.5)
            self.assertEqual((writer.is_alive(), board_send.read_choices()["choice"]), (True, "no"))
            board_platform.unlock(lock)
        writer.join(10)
        self.assertEqual((writer.is_alive(), board_send.read_choices()["choice"]), (False, "yes"))

    def test_asking_writes_nothing(self):
        self.assertTrue(board_send.status(self.board_dir, NOW)["askNow"])
        self.assertFalse(board_send.choices_path().parent.exists())
        board_send.change(self.board_dir, {"dismiss": True}, NOW)
        before = board_send.choices_path().read_bytes()
        self.assertTrue(board_send.status(self.board_dir, NOW + timedelta(days=8))["askNow"])
        self.assertEqual(board_send.choices_path().read_bytes(), before)

    def test_what_change_takes(self):
        for body in ({}, {"choice": "maybe"}, {"line": 5}, {"dismiss": False}, {"dismiss": 1}, {"choice": "yes", "line": "nonsense"}):
            with self.subTest(body=body):
                with self.assertRaises(Refused) as refusal:
                    board_send.change(self.board_dir, body, NOW)
                self.assertEqual(refusal.exception.status, 400)
        self.assertFalse(board_send.choices_path().exists())


class OnABoardServerTest(test_board.BoardTest):
    def setUp(self):
        super().setUp()
        environment = mock.patch.dict(os.environ, {"USERPROFILE": os.environ["HOME"], "RIVER_BOARD_TELEMETRY": "", "DO_NOT_TRACK": "", "no_proxy": "127.0.0.1"})
        environment.start()
        self.addCleanup(environment.stop)

    def own_origin(self):
        return {"Origin": "http://127.0.0.1:" + str(self.info["port"])}

    def press(self, body):
        """A POST as the page sends it."""
        return self.call("POST", "/api/statistics", dict(body, page=True), headers=self.own_origin())

    def test_only_a_press_on_the_page_says_yes_or_gives_the_line(self):
        self.start_server()
        self.assertEqual(self.press({"choice": "no"})[0], 200)
        before = board_send.choices_path().read_bytes()
        line = "http://stats.example:4340#" + TOKEN
        for body in ({"choice": "yes"}, {"line": line}, {"line": ""}, {"choice": "yes", "line": line}, {"dismiss": True, "choice": "yes"}):
            with self.subTest(body=body):
                self.assertEqual(self.call("POST", "/api/statistics", body)[0], 403)  # as a script with the token sends it
                self.assertEqual(self.call("POST", "/api/statistics", body, headers=self.own_origin())[0], 403)
                self.assertEqual(self.call("POST", "/api/statistics", dict(body, page=True))[0], 403)
                self.assertEqual(board_send.choices_path().read_bytes(), before)
        self.assertEqual(self.call("POST", "/api/statistics", {"dismiss": True})[0], 200)  # closing the question is open
        status, answer = self.press({"choice": "yes", "line": line})
        self.assertEqual((status, answer["choice"], answer["host"]), (200, "yes", "stats.example:4340"))

    def test_the_routes(self):
        self.start_server()
        status, answer = self.call("GET", "/api/statistics")
        self.assertEqual((status, answer), (200, {"choice": None, "lineSet": False, "host": "", "switchedOff": False, "askNow": True, "refused": None}))
        self.assertEqual(self.call("GET", "/api/statistics", token="wrong")[0], 403)
        self.assertEqual(self.call("POST", "/api/statistics", {"choice": "yes"}, token="")[0], 403)
        status, answer = self.press({"line": "nonsense#" + TOKEN})
        self.assertEqual(status, 400)
        self.assertNotIn(TOKEN, answer["error"])
        status, answer = self.call("POST", "/api/statistics", {"dismiss": True})
        self.assertEqual((status, answer["askNow"], answer["choice"]), (200, False, None))
        status, answer = self.press({"choice": "yes", "line": "http://stats.example:4340#" + TOKEN})
        self.assertEqual((status, answer["choice"], answer["lineSet"], answer["host"], answer["askNow"]), (200, "yes", True, "stats.example:4340", False))
        self.assertNotIn(TOKEN, json.dumps([answer, self.call("GET", "/api/statistics")[1]]))
        page = self.board_page()
        self.assertIn('change: (body) => call("POST", "/api/statistics", Object.assign({ page: true }, body))', page)
        self.assertNotIn(TOKEN, page)

    def test_switched_off_by_the_environment(self):
        os.environ["DO_NOT_TRACK"] = "1"
        self.start_server()
        answer = self.call("GET", "/api/statistics")[1]
        self.assertEqual((answer["switchedOff"], answer["askNow"]), (True, False))

    def test_the_server_sends_the_counted_day_by_itself(self):
        collector = Collector()
        self.addCleanup(collector.stop)
        board_dir = self.project / ".claude" / "board"
        board_dir.mkdir(parents=True)
        yesterday = day(1, datetime.now(timezone.utc))
        board_stats.count(board_dir, "rb.card.ice", action="on")
        board_stats.day_file(board_dir, board_stats.today()).rename(board_stats.day_file(board_dir, yesterday))
        board_send.change(board_dir, {"choice": "yes", "line": collector.line()})
        self.start_server()
        self.assertTrue(wait_until(lambda: collector.requests, 10), "the server sent nothing")
        body = collector.requests[0]["body"]
        self.assertEqual(day_of(body), yesterday)
        attributes = {attribute["key"]: attribute["value"]["stringValue"] for attribute in body["resourceMetrics"][0]["resource"]["attributes"]}
        self.assertEqual((attributes["rb.version"], attributes["rb.team"]), (test_board.PLUGIN_VERSION, ""))
        self.assertEqual(attributes["rb.install"], (board_dir / "stats" / "install").read_text(encoding="ascii").strip())
        self.assertEqual([metric["name"] for metric in body["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]], ["rb.card.ice"])
        self.assertTrue(wait_until(lambda: board_send.sent_path(board_dir).exists(), 5))


# The page's way to the two routes, standing in for the server: it keeps the state a POST leaves.
PAGE_STUB = """
let statisticsNow = fixture.statistics;
window.board.statistics = {
  info: async () => statisticsNow,
  change: async (body) => {
    calls.push(["statistics", body]);
    if (body.line === "nonsense") throw new Error("the line is <address>#<token>");
    statisticsNow = Object.assign({}, statisticsNow, body.choice ? { choice: body.choice } : {}, body.line ? { lineSet: true, host: "stats.example" } : {}, { askNow: false });
    return statisticsNow;
  },
};
"""
NEW_MACHINE = {"choice": None, "lineSet": False, "host": "", "switchedOff": False, "askNow": True, "refused": None}


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class StatisticsPageTest(unittest.TestCase):
    def probe(self, statistics, script, width=1280):
        fixture = {"docs": {"streams": [card("w1", 1, "idle")], "items": [], "talk": [], "meta": []}, "statistics": statistics}
        with mock.patch.object(test_team3_page, "STUBS", test_team3_page.STUBS + PAGE_STUB):
            return probe_in_frame(self, width, fixture, """
const open = (id) => getComputedStyle(byId(id)).display !== "none";
const posted = () => calls.filter(c => c[0] === "statistics").map(c => c[1]);
""" + script, ["--virtual-time-budget=20000"])

    def test_a_new_machine_is_asked_and_no_ends_it(self):
        result = self.probe(NEW_MACHINE, """
const box = (id) => byId(id).getBoundingClientRect();
const out = { asked: open("statsAsk"), chip: open("statsChip"), above: box("statsAsk").bottom <= box("streams").top };
byId("statsNo").click(); await wait(50);
finish(Object.assign(out, { after: open("statsAsk"), posted: posted(), box: byId("statsSend").checked }));
""")
        self.assertEqual({key: result[key] for key in ("asked", "above", "chip", "after", "posted", "box")},
                         {"asked": True, "above": True, "chip": False, "after": False, "posted": [{"choice": "no"}], "box": False})

    def test_yes_with_the_line_and_a_line_that_is_none(self):
        result = self.probe(NEW_MACHINE, """
byId("statsAskLine").value = "nonsense"; byId("statsYes").click(); await wait(50);
const refused = { open: open("statsAsk"), error: byId("statsAskError").textContent, kept: byId("statsAskLine").value };
byId("statsAskLine").value = "http://stats.example#t"; byId("statsYes").click(); await wait(50);
finish({ refused, after: open("statsAsk"), posted: posted(), left: byId("statsAskLine").value, box: byId("statsSend").checked, placeholder: byId("statsLine").placeholder });
""")
        self.assertEqual(result["refused"], {"open": True, "error": "Could not save: the line is <address>#<token>.", "kept": "nonsense"})
        self.assertEqual(result["posted"][-1], {"choice": "yes", "line": "http://stats.example#t"})
        self.assertEqual((result["after"], result["left"], result["box"]), (False, "", True))
        self.assertIn("Set for stats.example", result["placeholder"])

    def test_closing_it_is_a_dismissal(self):
        for how in ('byId("statsShut").click();', 'key(byId("statsAskLine"), "Escape");'):
            result = self.probe(NEW_MACHINE, how + ' await wait(50); finish({ open: open("statsAsk"), posted: posted() });')
            self.assertEqual((result["open"], result["posted"]), (False, [{"dismiss": True}]))

    def test_the_settings_menu_and_the_chip(self):
        refused = dict(NEW_MACHINE, choice="yes", lineSet=True, host="stats.example", askNow=False,
                       refused={"code": 401, "at": NOW.isoformat(), "reason": "the server refused the token"})
        result = self.probe(refused, """
const out = { asked: open("statsAsk"), chip: open("statsChip"), title: byId("statsChip").title };
byId("cog").click(); await wait(50);
out.group = byId("statsSend").closest("section").querySelector("h3").textContent; out.checked = byId("statsSend").checked;
byId("statsSend").click(); await wait(50); out.hint = byId("menuHint").textContent;
type(byId("statsLine"), "http://other#t"); byId("statsLine").dispatchEvent(new Event("change")); await wait(50);
finish(Object.assign(out, { posted: posted() }));
""")
        self.assertEqual({key: result[key] for key in ("asked", "chip", "title", "group", "checked", "hint", "posted")},
                         {"asked": False, "chip": True, "title": "The usage statistics were not sent: the server refused the token.", "group": "Workspace",
                          "checked": True, "hint": "Saved.", "posted": [{"choice": "no"}, {"line": "http://other#t"}]})

    def test_switched_off_by_the_environment(self):
        result = self.probe(dict(NEW_MACHINE, switchedOff=True, askNow=False), """
byId("cog").click(); await wait(50);
finish({ asked: open("statsAsk"), disabled: [byId("statsSend").disabled, byId("statsLine").disabled], hint: byId("statsHint").textContent });
""")
        self.assertEqual((result["asked"], result["disabled"]), (False, [True, True]))
        self.assertIn("Switched off by the environment", result["hint"])


if __name__ == "__main__":
    unittest.main()
