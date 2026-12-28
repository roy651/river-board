"""Runs every test file, or those named, on its own, four at a time, and lists what fails by its last line."""
import collections
import concurrent.futures
import re
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent


def run(path):
    try:
        done = subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", "-v", path.stem], cwd=TESTS, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=240)
        return path.stem, done.returncode, done.stderr
    except subprocess.TimeoutExpired as late:
        return path.stem, "late", (late.stderr or b"").decode("utf-8", "replace") if isinstance(late.stderr, bytes) else (late.stderr or "")


causes = collections.defaultdict(list)
totals = collections.Counter()
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    for name, code, said in pool.map(run, [TESTS / (name + ".py") for name in sys.argv[1:]] or sorted(TESTS.glob("test_*.py"))):
        ran = re.search(r"^Ran (\d+) tests?", said, re.M)
        counts = {word: int(number) for word, number in re.findall(r"(failures|errors|skipped)=(\d+)", said.rsplit("\n\n", 1)[-1])}
        totals.update(ran=int(ran.group(1)) if ran else 0, **counts)
        print(name, code, ran.group(1) if ran else "-", counts, flush=True)
        for part in said.split("=" * 70)[1:]:
            title = part.strip().splitlines()[0]
            body = part.split("-" * 70)[1].strip().splitlines() if "-" * 70 in part else []
            last = next((line for line in reversed(body) if re.match(r"\w[\w.]*(Error|Exception|Expired|Exit|Refused|Hold)\b", line)), body[-1] if body else "?")
            where = [line.strip() for line in body if line.strip().startswith("File ")]
            causes[re.sub(r"0x[0-9a-f]+|\d+", "N", last)[:110]].append(title[:110] + "  |  " + (where[-1][-90:] if where else ""))
        if code == "late":
            causes["later than 240 seconds"].append(name + " after " + (said.strip().splitlines() or ["?"])[-1][:120])
print("\nTOTAL", dict(totals))
for cause, names in sorted(causes.items(), key=lambda one: -len(one[1])):
    print("\n##", len(names), cause)
    for name in names[:40]:
        print("   ", name)
