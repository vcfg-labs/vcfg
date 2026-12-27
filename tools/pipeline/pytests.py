#!/usr/bin/env python3
"""Run tools/tests scripts one by one and classify each against a known-failure baseline.

Runs inside the vcfg-build container (see run.sh), on a disposable copy of the tree.

  pytests.py --root <tree> --shim <dir> --out <results.json> [--baseline <file>] [--windows-only <file>] [--timeout S] <test-spec>...

A test spec is `name` (tools/tests/<name>.py), `name+arg1 arg2` (extra argv), or `name@msvc` / `name@host`
(force the clang/lli shim for that run). Results:
  PASS        exit 0 and not in baseline
  FAIL        exit != 0 (or timeout) and not in baseline           -> the level fails
  KNOWN-FAIL  exit != 0 and listed in the baseline                 -> recorded, does not fail the level
  FIXED       exit 0 but listed in the baseline (remove it there)  -> does not fail the level
  SKIP        listed in the Windows-only list (--windows-only): not run -> does not fail the level
XFAIL/XPASS lines printed by a test (a line that starts with `XFAIL` or `XPASS`) are counted separately.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import time


def write_config(root: pathlib.Path, shim: pathlib.Path) -> None:
    c = json.loads((root / "config.example.json").read_text(encoding="utf-8"))
    c["llvm_bin"] = str(shim)
    c["python"] = "python3"
    c["llc_gfx700"] = "llc"  # the image llc (LLVM 18 with AMDGPU), for the shader-generator tests
    (root / "config.json").write_text(json.dumps(c, indent=2), encoding="utf-8")


def load_baseline(path: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path:
        return out
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)
        key, why = line[0].strip(), (line[1].strip() if len(line) > 1 else "")
        if key:
            out[key] = why
    return out


def assumed_traces(root: pathlib.Path, listfile: str | None) -> dict[str, str]:
    """Gate traces that pass on an assumed figure: {trace_key: why}. Sources: `"assumed": true` in
    tools/tests/real_traces.json, plus the explicit list file (`<trace_key>  # why`)."""
    out = load_baseline(listfile)
    try:
        traces = json.loads((root / "tools" / "tests" / "real_traces.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        traces = []
    for t in traces:
        if isinstance(t, dict) and t.get("assumed"):
            out.setdefault(t.get("trace_key", "?"), str(t.get("assumed_why") or t.get("note", ""))[:120])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--shim", required=True, help="directory holding the host and msvc shims")
    ap.add_argument("--out", required=True)
    ap.add_argument("--logs", required=True)
    ap.add_argument("--baseline")
    ap.add_argument("--windows-only", help="explicit list of tests that cannot run on Linux; they get SKIP and are not run")
    ap.add_argument("--assumed", help="list of gate traces that pass on an assumed figure (<trace_key>  # why): flagged in the output")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("specs", nargs="+")
    a = ap.parse_args()
    root = pathlib.Path(a.root)
    shims = pathlib.Path(a.shim)
    logs = pathlib.Path(a.logs)
    logs.mkdir(parents=True, exist_ok=True)
    base = load_baseline(a.baseline)
    winonly = load_baseline(a.windows_only)
    results = []
    cur_shim = None
    for spec in a.specs:
        name, _, extra = spec.partition("+")
        name, _, shim = name.partition("@")
        shim = shim or "host"
        key = name + ("" if shim == "host" else f"@{shim}") + (f"+{extra}" if extra else "")
        if shim != cur_shim:
            write_config(root, shims / shim)
            cur_shim = shim
        if key in winonly:
            results.append(dict(test=key, status="SKIP", rc=None, secs=0, xfail=0, xpass=0, log="", last="",
                                baseline_note=winonly[key]))
            print(f"{'SKIP':10s} {'':8s} {'':7s}  {key}  ({winonly[key]})", flush=True)
            continue
        script = root / "tools" / "tests" / f"{name}.py"
        logf = logs / (re.sub(r"[^A-Za-z0-9_.@-]", "_", key) + ".log")
        t0 = time.time()
        try:
            p = subprocess.run([sys.executable, "-s", str(script), *extra.split()], cwd=root,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=a.timeout)
            rc, text = p.returncode, p.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired as e:
            rc, text = 124, (e.stdout or b"").decode("utf-8", "replace") + f"\nTIMEOUT after {a.timeout}s\n"
        dt = time.time() - t0
        logf.write_text(text, encoding="utf-8")
        xfail = len(re.findall(r"^\s*XFAIL\b", text, re.M))
        xpass = len(re.findall(r"^\s*XPASS\b", text, re.M))
        if key in base:
            status = "FIXED" if rc == 0 else "KNOWN-FAIL"
        else:
            status = "PASS" if rc == 0 else "FAIL"
        last = next((l for l in reversed(text.strip().splitlines()) if l.strip()), "")[:160]
        results.append(dict(test=key, status=status, rc=rc, secs=round(dt, 1), xfail=xfail, xpass=xpass,
                            log=str(logf), last=last, baseline_note=base.get(key, "")))
        print(f"{status:10s} rc={rc:<4d} {dt:6.1f}s  {key}" + (f"  xfail={xfail} xpass={xpass}" if xfail or xpass else ""),
              flush=True)
    assumed = assumed_traces(root, a.assumed)
    for r in results:    # only a run of the trace replay that passed makes the assumed figures matter
        if r["test"].split("@")[0].split("+")[0] == "test_real_traces" and r["rc"] == 0 and assumed:
            r["assumed"] = sorted(assumed)
            print(f"ASSUMED INPUT in {r['test']}: {len(assumed)} trace(s) pass on an assumed figure: " + ", ".join(sorted(assumed)), flush=True)
    pathlib.Path(a.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 1 if any(r["status"] == "FAIL" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
