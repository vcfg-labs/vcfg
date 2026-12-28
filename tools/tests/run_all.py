#!/usr/bin/env python3
"""Run the test files of this folder and say what is red and what was not checked.

  python tools/tests/run_all.py [-j N] [--timeout SECONDS] [test_name ...]        no names: every test_*.py

0 red is the expected result, there is no list of known failures here: a red file is a fault of the change or of the test,
and either is repaired before the merge. A test that cannot run a part of itself on this machine prints one line
"SKIPPED: <what>, needs <what>" and runs the rest; those lines are repeated at the end, and so is the number of checks a
unittest file skipped (run it with -v for the reasons). The output of each file is in build/tests/logs. Exit code: 1 when a
file is red.
"""
import argparse
import concurrent.futures
import os
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOGS = ROOT / "build" / "tests" / "logs"


def run(name: str, timeout: int) -> tuple[str, int, float, list[str], str]:
    t0 = time.monotonic()
    log = LOGS / f"{name}.txt"
    with log.open("wb") as f:
        try:
            rc = subprocess.run([sys.executable, str(HERE / f"{name}.py")], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                env=dict(os.environ, PYTHONUTF8="1"), timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            rc = -1
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    last = f"no end after {timeout} s" if rc == -1 else next((x.strip() for x in reversed(lines) if x.strip()), "")
    skips = [x.strip()[:200] for x in lines if re.search(r"\bSKIP(PED)?\b|\bNOT RUN\b", x)]
    count = re.search(r"\bskipped=(\d+)", last)
    if count and not skips:
        skips = [f"{count.group(1)} checks skipped"]
    return name, rc, time.monotonic() - t0, skips, last[:200]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-j", type=int, default=2, metavar="N", help="files at the same time (2)")
    ap.add_argument("--timeout", type=int, default=1200, help="seconds for one file (1200)")
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    names = [pathlib.Path(n).stem for n in a.names] or sorted(p.stem for p in HERE.glob("test_*.py"))
    unknown = [n for n in names if not (HERE / f"{n}.py").is_file()]
    if unknown:
        ap.error("no such test: " + ", ".join(unknown))
    LOGS.mkdir(parents=True, exist_ok=True)
    red, skipped, t0 = [], [], time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max(a.j, 1)) as ex:
        for name, rc, secs, skips, last in ex.map(lambda n: run(n, a.timeout), names):
            skipped += [f"{name}: {x}" for x in skips]
            if rc:
                red.append(name)
                print(f"RED {name} (exit {rc}, {secs:.0f} s): {last}", flush=True)
    print("\n".join(skipped))
    print(f"{len(names)} files in {time.monotonic() - t0:.0f} s: {len(names) - len(red)} green, {len(red)} red" + (": " + " ".join(red) if red else ""))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
