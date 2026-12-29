"""Runs the test files side by side, each in its own process. Standard library only, Python 3.9 or later.

  python3 tests/run_parallel.py                               every test file
  python3 tests/run_parallel.py test_team.py test_hub.py      these files only
  python3 tests/run_parallel.py test_board.ReminderTest       one class of a file
  python3 tests/run_parallel.py --jobs 4                      four processes at a time (default: one per processor)
  python3 tests/run_parallel.py --shard 2/3                   the second of three parts, for three machines

The tests are the ones `python3 -m unittest discover -s tests` finds. The longest files start first. The files in
SPLIT run class by class, those in PIECES in pieces of about the same number of tests. Exit code 1 when a test fails, a process crashes or runs out of time, a file runs no test, or
the number of tests run is not the number found.
"""

import argparse
import concurrent.futures
import faulthandler
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
PLUGIN = TESTS.parent

# Files so long that one of them would set the time of the whole run.
SPLIT = {"test_board", "test_driver_0420", "test_team_share"}

# Files whose time lies in one long class: each runs in this many pieces, "test_watch.1of2" and "test_watch.2of2".
PIECES = {"test_discussions_page_0580": 4, "test_navigation_0600": 5, "test_team_knowledge_page_0590": 5, "test_team_knowledge_0590": 3, "test_install_0460": 4, "test_team_change_0480": 3, "test_aside_0480": 2, "test_update_now": 2, "test_watch": 2}

# About how many seconds the long files and classes take. Only the order and the shards depend on it: a wrong or missing
# number makes a run slower, never wrong.
SECONDS = {
    "test_navigation_0600": 400,
    "test_team_knowledge_page_0590": 320,
    "test_team_knowledge_0590": 170,
    "test_discussions_page_0580": 300,
    "test_discussions_link_0580": 90,
    "test_members_0591": 75,
    "test_members_page_0591": 65,
    "test_invites_page_0601": 65,
    "test_invites_0601": 45,
    "test_private_boards_page_0600": 75,
    "test_install_0460": 210,
    "test_team_change_0480": 205,
    "test_aside_0480": 144,
    "test_watch": 144,
    "test_update_now": 102,
    "test_codex_run_0510": 95,
    "test_phone_helper": 88,
    "test_agy_alone_0491": 85,
    "test_teams_board": 85,
    "test_agent_asks_push_0510": 79,
    "test_close_card": 78,
    "test_driver_0420.StopTest": 75,
    "test_name_free_0531": 74,
    "test_launcher": 72,
    "test_stops_0450": 71,
    "test_install_join": 58,
    "test_connect_0510": 51,
    "test_antigravity_0490": 50,
    "test_calm_look_0520": 50,
    "test_sign_in_0590": 50,
    "test_chat_0410": 50,
    "test_passed_on_0550": 62,
    "test_standing_0531": 50,
    "test_notes_clear_0550": 38,
    "test_team": 50,
    "test_board.CliTest": 49,
    "test_alone_0470": 48,
    "test_results_0450": 47,
    "test_your_move": 47,
    "test_start_page": 46,
    "test_waits_0430": 46,
    "test_phone": 41,
    "test_notes_0430": 38,
    "test_roles_0400": 38,
    "test_small_fixes_0480": 38,
    "test_areas_0410": 37,
    "test_notes_send": 36,
    "test_notes_0450": 35,
    "test_team_share.SharingTest": 35,
    "test_page_0430": 34,
    "test_send_once": 34,
    "test_find_0530": 33,
    "test_trust_0510": 33,
    "test_card_tabs_0540": 32,
    "test_layout_0380": 32,
    "test_page_0450": 32,
    "test_usage": 32,
    "test_hub3": 31,
    "test_hub": 30,
    "test_hub_teams": 30,
    "test_overview_0440": 30,
    "test_agents_alike_0510": 28,
    "test_reload_0480": 28,
    "test_team3_link": 27,
    "test_board.PageCodeTest": 26,
    "test_hub_w2": 26,
    "test_slim_0511": 26,
    "test_team_w2_link": 26,
}
SECONDS_PER_OTHER_TEST = 0.8

running = set()  # the processes of the units that run now


class TimedResult(unittest.TextTestResult):
    """The usual text result, which also keeps the seconds each test took."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.seconds = {}

    def startTest(self, test):
        self.started = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.seconds[test.id()] = time.monotonic() - self.started


def flat(suite):
    for entry in suite:
        if isinstance(entry, unittest.TestSuite):
            yield from flat(entry)
        else:
            yield entry


def tests_of(unit):
    """The tests of a file ("test_team"), of one of its classes ("test_team.LinkTest") or of a piece of it ("test_team.1of2")."""
    module, _, wanted = unit.partition(".")
    tests = list(flat(unittest.TestLoader().discover(str(TESTS), pattern=module + ".py")))
    piece = re.fullmatch(r"(\d+)of(\d+)", wanted)
    if piece:
        number, pieces = int(piece[1]), int(piece[2])
        return tests[number - 1::pieces]
    return [test for test in tests if not wanted or type(test).__name__ == wanted]


def run_unit(unit, report_file, timeout):
    """The child process: runs one unit and writes what happened to report_file."""
    # Just before the parent stops this process, the log gets the line each thread stands at.
    faulthandler.dump_traceback_later(max(timeout - 5, 1))
    result = unittest.TextTestRunner(resultclass=TimedResult).run(unittest.TestSuite(tests_of(unit)))
    faulthandler.cancel_dump_traceback_later()
    report = {"passed": result.wasSuccessful(), "run": len(result.seconds), "seconds": result.seconds,
              "skipped": [[test.id(), reason] for test, reason in result.skipped]}
    Path(report_file).write_text(json.dumps(report), encoding="utf-8")


def start_unit(unit, folder, timeout):
    """Runs one unit in a process of its own and returns its report, with "problem" set when it did not pass."""
    log_file, report_file = folder / (unit + ".log"), folder / (unit + ".json")
    started = time.monotonic()
    with open(log_file, "wb") as log:
        # A session of its own, so that the servers and browsers a stuck test started are stopped with it.
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--unit", unit, "--report", str(report_file), "--timeout", str(timeout)],
                                   cwd=PLUGIN, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        running.add(process)
        try:
            process.wait(timeout)
            problem = ""
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            problem = "stopped after " + str(timeout) + " s"
        running.discard(process)

    if report_file.exists():
        report = json.loads(report_file.read_text(encoding="utf-8"))
    else:
        report = {"passed": False, "run": 0, "seconds": {}, "skipped": []}
        problem = problem or "ended without a result, exit code " + str(process.returncode)
    if not problem and not report["passed"]:
        problem = "failed"
    if not problem and process.returncode != 0:
        problem = "exit code " + str(process.returncode) + " after its tests"
    # A class may consist of skipped tests only. A whole file of them means that something the file needs is missing.
    if not problem and report["run"] <= (0 if "." in unit else len(report["skipped"])):
        problem = "ran no test" + (", all skipped: " + report["skipped"][0][1] if report["skipped"] else "")
    report.update(unit=unit, problem=problem, elapsed=time.monotonic() - started, log=log_file.read_text(encoding="utf-8", errors="replace"))
    return report


def find_units(names):
    """The units to run and their number of tests: the files or classes named, or every file."""
    files = [Path(name).stem if name.endswith(".py") else name for name in names] or sorted(path.stem for path in TESTS.glob("test_*.py"))
    units = {}
    for name in files:
        tests = tests_of(name)
        if name in SPLIT and tests:
            for test in tests:
                unit = name + "." + type(test).__name__
                units[unit] = units.get(unit, 0) + 1
        elif name in PIECES and tests:
            for number in range(1, PIECES[name] + 1):
                units[name + "." + str(number) + "of" + str(PIECES[name])] = len(tests[number - 1::PIECES[name]])
        else:
            units[name] = len(tests)
    return units


def expected_seconds(unit, count):
    name = unit.partition(".")[0]
    if name in PIECES:
        return SECONDS[name] / PIECES[name]
    return SECONDS.get(unit, count * SECONDS_PER_OTHER_TEST)


def shard_of(units, part, parts):
    """The units of one part of several, from the longest on, each to the part with the least work so far."""
    loads, mine = [0.0] * parts, {}
    for unit, count in units.items():
        lightest = loads.index(min(loads))
        loads[lightest] += expected_seconds(unit, count)
        if lightest == part - 1:
            mine[unit] = count
    return mine


def print_summary(reports, found, elapsed):
    failed = [report for report in reports if report["problem"]]
    for report in failed:
        print("\n" + "=" * 100 + "\n" + report["unit"] + ": " + report["problem"] + "\n" + "=" * 100 + "\n" + report["log"])

    slowest = sorted(((seconds, test) for report in reports for test, seconds in report["seconds"].items()), reverse=True)[:10]
    print("\nThe ten slowest tests:")
    for seconds, test in slowest:
        print("  %6.1f s  %s" % (seconds, test))

    skipped = [entry for report in reports for entry in report["skipped"]]
    print("\nSkipped: " + str(len(skipped)))
    for test, reason in skipped:
        print("  " + test + ": " + reason)

    run = sum(report["run"] for report in reports)
    print("\nRan " + str(run) + " of the " + str(found) + " tests found, " + str(len(skipped)) + " of them skipped, in %.0f s with Python %s" % (elapsed, sys.version.split()[0]))
    if failed:
        print("FAILED: " + ", ".join(report["unit"] + " (" + report["problem"] + ")" for report in failed))
    elif run != found:
        print("FAILED: the number of tests run is not the number found")
    else:
        print("OK")
    return not failed and run == found


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help="test files, or classes as test_file.ClassName (default: every file)")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--shard", default="1/1", help="part/parts")
    parser.add_argument("--timeout", type=int, default=600, help="seconds one process may take")
    parser.add_argument("--unit", help=argparse.SUPPRESS)
    parser.add_argument("--report", help=argparse.SUPPRESS)
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    if arguments.unit:
        run_unit(arguments.unit, arguments.report, arguments.timeout)
        return

    started = time.monotonic()
    every_unit = find_units(arguments.names)
    longest_first = dict(sorted(every_unit.items(), key=lambda entry: (-expected_seconds(*entry), entry[0])))
    part, parts = (int(number) for number in arguments.shard.split("/"))
    if not 1 <= part <= parts:
        sys.exit("--shard " + arguments.shard + ": the first number goes from 1 to the second")
    units = shard_of(longest_first, part, parts)
    print("Shard " + arguments.shard + ": " + str(sum(units.values())) + " of " + str(sum(every_unit.values())) + " tests, "
          + str(len(units)) + " processes, " + str(arguments.jobs) + " at a time", flush=True)

    reports = []
    with tempfile.TemporaryDirectory(prefix="board-run-") as folder, concurrent.futures.ThreadPoolExecutor(arguments.jobs) as pool:
        try:
            for future in concurrent.futures.as_completed([pool.submit(start_unit, unit, Path(folder), arguments.timeout) for unit in units]):
                report = future.result()
                reports.append(report)
                print("%-6s %6.1f s %4d tests  %s" % ("FAILED" if report["problem"] else "ok", report["elapsed"], report["run"], report["unit"]), flush=True)
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            for process in list(running):
                os.killpg(process.pid, signal.SIGKILL)
            sys.exit("Interrupted")
    sys.exit(0 if print_summary(reports, sum(units.values()), time.monotonic() - started) else 1)


if __name__ == "__main__":
    main()
