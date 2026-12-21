"""Runs the unit suite, then says which scenario tests a change touches, and runs scenarios only when named.

  python3 tests/check.py                          unit suite, then the scenarios the branch's diff touches
  python3 tests/check.py --objectives O2,O4       also the scenarios that cover these objectives
  python3 tests/check.py --run skill-loads,...    the same, then runs the named scenarios (model turns: ask first)
  python3 tests/check.py --base origin/main       the branch to compare with (default upstream/main, else origin/main)
  python3 tests/check.py --no-units               skip the unit suite

A scenario is listed when a file of its COVERS changed since the base, or when it covers one of --objectives. The
list is a proposal for the effort's conversation, which adds or drops scenarios with a reason and asks the person
which to run. Exit code 1 when the unit suite or a scenario run failed.
"""

import argparse
import fnmatch
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "tests" / "scenarios"))

import run as scenarios  # noqa: E402


def unit_suite():
    print("Unit suite: python3 -m unittest discover -s tests", flush=True)
    return subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=PLUGIN).returncode == 0


def default_base():
    for base in ("upstream/main", "origin/main"):
        if subprocess.run(["git", "rev-parse", "--verify", "--quiet", base], cwd=PLUGIN, capture_output=True).returncode == 0:
            return base
    sys.exit("No upstream/main or origin/main here: give --base.")


def changed_files(base):
    """The plugin's files changed since the merge base with `base`, committed or not, as paths inside the plugin."""
    prefix = subprocess.run(["git", "rev-parse", "--show-prefix"], cwd=PLUGIN, capture_output=True, text=True, check=True).stdout.strip()
    committed = subprocess.run(["git", "diff", "--name-only", base + "...HEAD", "--", "."], cwd=PLUGIN, capture_output=True, text=True, check=True).stdout
    working = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", "."], cwd=PLUGIN, capture_output=True, text=True, check=True).stdout
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "--full-name", "--", "."], cwd=PLUGIN, capture_output=True, text=True, check=True).stdout
    paths = {line[len(prefix):] for line in (committed + working + untracked).splitlines() if line.startswith(prefix)}
    return sorted(paths)


def reasons_for(scenario, changed, objectives):
    files = sorted({path for path in changed for pattern in scenario.COVERS if fnmatch.fnmatch(path, pattern)})
    asked = [objective for objective in scenario.OBJECTIVES if objective in objectives]
    return (["covers " + ", ".join(asked)] if asked else []) + (["changed: " + ", ".join(files)] if files else [])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base")
    parser.add_argument("--objectives", default="")
    parser.add_argument("--run", default="", help="comma-separated scenario names to run after the list")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--no-units", action="store_true")
    args = parser.parse_args()

    if not args.no_units and not unit_suite():
        print("\nThe unit suite failed: no scenario is proposed or run.")
        sys.exit(1)

    base = args.base or default_base()
    changed = changed_files(base)
    objectives = [o.strip() for o in args.objectives.split(",") if o.strip()]
    print("\nScenarios for the changes since " + base + " (" + str(len(changed)) + " plugin files)" + (" and " + ", ".join(objectives) if objectives else ""))
    proposed = []
    for scenario in scenarios.load_all():
        reasons = reasons_for(scenario, changed, objectives)
        mark = "proposed" if reasons else "not touched"
        print("  " + scenario.NAME + " · " + ", ".join(scenario.OBJECTIVES) + " · about " + str(scenario.TURNS) + (" turn, " if scenario.TURNS == 1 else " turns, ")
              + str(scenario.MINUTES) + " min · " + mark + (": " + "; ".join(reasons) if reasons else ""))
        if reasons:
            proposed.append(scenario.NAME)
    if not args.run:
        print("\nNothing run. To run: python3 tests/check.py --no-units --run " + (",".join(proposed) or "<names>"))
        return
    names = [name.strip() for name in args.run.split(",") if name.strip()]
    print()
    sys.exit(0 if scenarios.run_all(names, args.model) else 1)


if __name__ == "__main__":
    main()
