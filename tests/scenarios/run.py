"""Lists and runs the scenario tests: real Claude Code conversations on this checkout's river-board, on scratch boards.

  python3 tests/scenarios/run.py list
  python3 tests/scenarios/run.py run <name> [<name> ...] [--model sonnet] [--keep]

A run costs model turns (each scenario's TURNS) and minutes (MINUTES): run one only when the person said so.
tests/check.py says which scenarios a change touches. See README.md beside this file.
"""

import argparse
import concurrent.futures
import importlib
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import harness  # noqa: E402

SCENARIOS = ["record_and_fallback", "second_session_and_move", "not_listening", "skill_loads"]


def load_all():
    return [importlib.import_module(module) for module in SCENARIOS]


def by_name(names):
    known = {scenario.NAME: scenario for scenario in load_all()}
    unknown = [name for name in names if name not in known]
    if unknown:
        sys.exit("No scenario " + ", ".join(unknown) + ". Known: " + ", ".join(known))
    return [known[name] for name in names]


def run_one(scenario, model, keep):
    """Runs one scenario in its own sandbox and cleans it up. Returns its results: (check, verdict, detail) rows, with
    a FAIL row when a required step failed or the scenario raised. Each line it prints starts with the scenario's
    name, since scenarios run at the same time."""
    def log(line):
        for part in str(line).splitlines() or [""]:
            print("[" + scenario.NAME + "] " + part, flush=True)

    log("start (" + ", ".join(scenario.OBJECTIVES) + ")")
    started = time.time()
    box = harness.Box(scenario.NAME, model=model, hint=getattr(scenario, "HINT", True), keep=keep, log=log)
    log("  sandbox " + str(box.root))
    try:
        scenario.run(box)
    except harness.Failed as failure:
        box.results.append(("stopped", "FAIL", str(failure)))
        log("  stopped: " + str(failure))
    except Exception:
        box.results.append(("stopped", "FAIL", traceback.format_exc()))
        log(traceback.format_exc())
    finally:
        box.cleanup()
    log("done in " + str(round((time.time() - started) / 60, 1)) + " min")
    return box.results


def run_all(names, model="sonnet", keep=False):
    """Runs the named scenarios at the same time, each in its own scratch folder (they share nothing). True when no
    check failed (skipped checks are listed)."""
    chosen = by_name(names)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(chosen)) as pool:
        futures = [pool.submit(run_one, scenario, model, keep) for scenario in chosen]
        summary = [(scenario.NAME, future.result()) for scenario, future in zip(chosen, futures)]
    print("\nScenario results")
    failed = False
    for name, results in summary:
        counts = {verdict: sum(1 for row in results if row[1] == verdict) for verdict in ("PASS", "FAIL", "SKIP")}
        failed = failed or counts["FAIL"] > 0
        print("  " + name + ": " + ", ".join(str(n) + " " + verdict.lower() for verdict, n in counts.items() if n))
        for check, verdict, detail in results:
            if verdict != "PASS":
                print("    " + verdict + " " + check + ": " + detail.strip().splitlines()[0][:200] if detail.strip() else "    " + verdict + " " + check)
    return not failed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    run = commands.add_parser("run")
    run.add_argument("names", nargs="+")
    run.add_argument("--model", default="sonnet")
    run.add_argument("--keep", action="store_true", help="keep the scratch folder and transcripts for a look")
    args = parser.parse_args()
    if args.command == "list":
        for scenario in load_all():
            print(scenario.NAME + " · " + ", ".join(scenario.OBJECTIVES) + " · about " + str(scenario.TURNS) + (" turn, " if scenario.TURNS == 1 else " turns, ")
                  + str(scenario.MINUTES) + " min · " + scenario.__doc__.strip().splitlines()[0])
        return
    sys.exit(0 if run_all(args.names, args.model, args.keep) else 1)


if __name__ == "__main__":
    main()
