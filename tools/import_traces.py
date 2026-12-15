#!/usr/bin/env python3
"""Import field boot traces from tester log dirs into tools/tests/real_traces.json.

  import_traces.py <log dirs/files/zips> [--apply] [--report PATH]

Default is a dry run: nothing is written except the optional --report. With --apply, traces that pass the
filters are appended to real_traces.json; existing entries are never changed or reordered.

Each candidate (extracted by triage_logs.extract_all_boot_traces, richest per trace_key) gets one verdict:
  duplicate      trace_key (or a variant "<key>_...") is already in real_traces.json or real_traces_open_bugs.json
  thin           fewer than 3 successful game allocs, or no reg_buffers event (passes trivially, is not coverage)
  replay_failed  the C sim replay of the single trace fails
  ok             imported
A second run on the same logs adds nothing. The replay needs config.json and a clang/lli shim, so run it in the
test container, with the repo mounted at the path config.json names (tools/pipeline/README.md, "Importing field traces"). Reports use CUSA ids only.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
from typing import Any, Callable

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

TRACES_PATH = ROOT / "tools" / "tests" / "real_traces.json"
OPEN_BUGS_PATH = ROOT / "tools" / "tests" / "real_traces_open_bugs.json"
MIN_GAME_ALLOCS = 3
REASONS = ("ok", "duplicate", "thin", "replay_failed")


def game_allocs(tr: dict) -> int:
    return sum(1 for e in tr["events"] if e.get("op") == "alloc" and e.get("orig_ret") == "0x0")


def has_reg_buffers(tr: dict) -> bool:
    return any(e.get("op") == "reg_buffers" for e in tr["events"])


def _is_duplicate(key: str, existing: list[dict]) -> bool:
    return any(e["trace_key"] == key or e["trace_key"].startswith(key + "_") for e in existing)


def classify(candidate: dict, existing: list[dict], replay: Callable[[dict], bool]) -> tuple[str, str]:
    """Return (import|drop, reason). `replay` is only called for a non-duplicate, non-thin candidate."""
    if _is_duplicate(candidate["trace_key"], existing):
        return "drop", "duplicate"
    if game_allocs(candidate) < MIN_GAME_ALLOCS or not has_reg_buffers(candidate):
        return "drop", "thin"
    try:
        passed = bool(replay(candidate))
    except Exception:
        passed = False
    return ("import", "ok") if passed else ("drop", "replay_failed")


def pick_richest(cands: list[dict]) -> list[dict]:
    """One candidate per trace_key: most events, ties broken by content, so the result does not depend on log order."""
    best: dict[str, dict] = {}
    for c in cands:
        k = c["trace_key"]
        p = best.get(k)
        if p is None or (len(c["events"]), json.dumps(c, sort_keys=True)) > (len(p["events"]), json.dumps(p, sort_keys=True)):
            best[k] = c
    return [best[k] for k in sorted(best)]


def plan(cands: list[dict], existing: list[dict], replay: Callable[[dict], bool]) -> list[dict]:
    rows = []
    for c in pick_richest(cands):
        verdict, reason = classify(c, existing, replay)
        row: dict[str, Any] = {"trace": c, "verdict": verdict, "reason": reason}
        if reason == "duplicate":
            same = [e for e in existing if e["trace_key"] == c["trace_key"]]
            # reported only: the existing entry is never replaced
            row["richer_than_existing"] = bool(same) and len(c["events"]) > max(len(e["events"]) for e in same)
        rows.append(row)
    return rows


def merge(existing: list[dict], rows: list[dict]) -> list[dict]:
    return list(existing) + [r["trace"] for r in rows if r["verdict"] == "import"]


def collect_candidates(paths: list[pathlib.Path]) -> list[dict]:
    """Extract boot traces from logs. Does not read or write real_traces.json (unlike triage_logs --export-traces,
    which merges into the target file and replaces an existing key with a longer trace)."""
    import triage_logs

    out: list[dict] = []
    for _name, text in triage_logs.iter_log_texts(paths):
        if not triage_logs._has_telemetry_content(text):
            continue
        out.extend(triage_logs.extract_all_boot_traces(text))
    return out


def _dump(traces: list[dict]) -> str:
    return json.dumps(traces, indent=2) + "\n"


def make_report(rows: list[dict], before: int, after: int, ids_before: int, ids_after: int, applied: bool,
                failures: dict[str, str]) -> str:
    counts = {r: sum(1 for x in rows if x["reason"] == r) for r in REASONS}
    L = ["# Field trace import", "",
         f"Mode: {'apply' if applied else 'dry run (nothing written)'}",
         f"Traces: {before} -> {after}; ids: {ids_before} -> {ids_after}", "",
         "| reason | count |", "|---|---|"]
    L += [f"| {r} | {counts[r]} |" for r in REASONS]
    L.append("")

    def section(title: str, reason: str, fmt: Callable[[dict], str]) -> None:
        sel = [x for x in rows if x["reason"] == reason]
        L.append(f"## {title} ({len(sel)})")
        L.extend([f"- `{x['trace']['trace_key']}` {fmt(x)}".rstrip() for x in sel] or ["- none"])
        L.append("")

    section("Imported", "ok", lambda x: f"allocs={game_allocs(x['trace'])}")
    section("Thin: needs a better log", "thin",
            lambda x: f"allocs={game_allocs(x['trace'])} reg_buffers={'yes' if has_reg_buffers(x['trace']) else 'no'}")
    section("Replay failed", "replay_failed", lambda x: failures.get(x["trace"]["trace_key"], ""))
    richer = [x for x in rows if x.get("richer_than_existing")]
    L.append(f"## Duplicates where the new trace is richer than the existing one, not replaced ({len(richer)})")
    L += [f"- `{x['trace']['trace_key']}` new events={len(x['trace']['events'])}" for x in richer] or ["- none"]
    L.append("")
    return "\n".join(L)


def run_import(cands: list[dict], traces_path: pathlib.Path, open_bugs_path: pathlib.Path,
               replay: Callable[[dict], bool], apply: bool, report: pathlib.Path | None,
               failures: dict[str, str] | None = None) -> dict:
    existing = json.loads(traces_path.read_text(encoding="utf-8"))
    open_bugs = json.loads(open_bugs_path.read_text(encoding="utf-8")) if open_bugs_path.exists() else []
    rows = plan(cands, existing + open_bugs, replay)
    merged = merge(existing, rows)
    counts = {r: sum(1 for x in rows if x["reason"] == r) for r in REASONS}

    def ids(ts: list[dict]) -> int:
        return len({t["title_id"] for t in ts})

    if report is not None:
        md = make_report(rows, len(existing), len(merged), ids(existing), ids(merged), apply, failures or {})
        import triage_logs

        triage_logs.verify_no_game_names(md)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(md, encoding="utf-8")
    if apply and len(merged) != len(existing):
        import triage_logs

        payload = _dump(merged)
        triage_logs.verify_no_game_names(payload)
        traces_path.write_text(payload, encoding="utf-8")
    return {"rows": rows, "counts": counts, "before": len(existing), "after": len(merged)}


def make_sim_replay(failures: dict[str, str]) -> Callable[[dict], bool]:
    sys.path.insert(0, str(ROOT / "tools" / "tests"))
    import test_real_traces as trt  # needs config.json (written by pipeline/pytests.py in the container)

    def replay(tr: dict) -> bool:
        stem = "import_" + re.sub(r"[^A-Za-z0-9_]", "_", tr["trace_key"])
        try:
            res = trt.build_and_run([tr], stem, check=False)
        except subprocess.CalledProcessError:
            failures[tr["trace_key"]] = "sim compile error"
            return False
        except OSError as e:  # missing clang/lli or config.json is a setup error, not a replay verdict
            raise SystemExit(f"replay setup error: {e}") from e
        if res.returncode == 0:
            return True
        fail = [ln for ln in res.stdout.splitlines() if "TRACE ASSERT FAILED" in ln]
        failures[tr["trace_key"]] = fail[0] if fail else f"rc={res.returncode}"
        return False

    return replay


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=pathlib.Path)
    ap.add_argument("--apply", action="store_true", help="write new traces to real_traces.json (default: dry run)")
    ap.add_argument("--report", type=pathlib.Path, default=None)
    args = ap.parse_args(argv)
    failures: dict[str, str] = {}
    cands = collect_candidates(args.paths)
    res = run_import(cands, TRACES_PATH, OPEN_BUGS_PATH, make_sim_replay(failures), args.apply, args.report, failures)
    c = res["counts"]
    print(
        f"candidates={len(res['rows'])} "
        + " ".join(f"{r}={c[r]}" for r in REASONS)
        + f" traces {res['before']} -> {res['after']} ({'applied' if args.apply else 'dry run'})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
