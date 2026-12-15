#!/usr/bin/env python3
"""Import field boot traces from tester log dirs into tools/tests/real_traces.json.

  import_traces.py <log dirs/files/zips> [--apply] [--report PATH]

Default is a dry run: nothing is written except the optional --report. With --apply, traces that pass the
filters are appended to real_traces.json; existing entries are never changed or reordered.

Each candidate (extracted by triage_logs.extract_all_boot_traces, richest per trace_key) gets one verdict:
  duplicate      exact trace_key is already in real_traces.json or real_traces_open_bugs.json
                 (a "<key>_shave2" style entry is another configuration and does not count)
  passive        the boot section says "passive state" / "hooks only observe": the plugin held no memory, the sim
                 models an active plugin, so a replay pass means nothing
  held_out       listed in HELD_OUT below with a cause (a later run must not import it again)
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
REASONS = ("ok", "duplicate", "passive", "held_out", "thin", "replay_failed")

# Traces that replay and pass but must stay out of real_traces.json: trace_key -> evidence-based cause.
HELD_OUT: dict[str, str] = {
    "CUSA00129_0x60000000": (
        "dm_size 0x60000000 is far below every other title pool and 49 of its 69 allocs differ in address because the model "
        "holds pre_occupied_low where the field placed the game block: the pool size or pre_occupied value looks "
        "mis-extracted, not verified against the log"
    ),
    "CUSA10211_0x12aa00000": (
        "v2.33 boot: the game retries the same 0x80000 alloc 112 times after the valve released the 0x190000 work block "
        "(log: 'memory valve (step 2 hibernation)' then ENOMEM x29 up to the crash); the cause of the field ENOMEM "
        "is not shown by the log and the current model replays it as success"
    ),
    "CUSA16972_0x13ce00000": (
        "boot with no arena shave (shave_mode=0): the 0x6e00000 alloc got ENOMEM right after the valve released work/gpu, "
        "the model shaves the held display block, the field did not; the game survived to frame 120, why the plugin did "
        "not shave is not shown by the log"
    ),
    "CUSA16972_0x164a00000": (
        "candidate plugin bug: the 0x4000000 alloc got ENOMEM while the plugin held a 0x2000000 display block next to "
        "0x2000000 free (shaves=0), the game crashed 9 ms later (SIGSEGV on the unmapped arena VA); the model would shave"
    ),
    "CUSA32709_0x13ca00000": (
        "candidate plugin bug: same pattern as CUSA16972_0x164a00000, 0x4000000 alloc ENOMEM at the same caller with "
        "shaves=0 and a 0x2000000 display block held, SIGSEGV 10 ms later"
    ),
}


def game_allocs(tr: dict) -> int:
    return sum(1 for e in tr["events"] if e.get("op") == "alloc" and e.get("orig_ret") == "0x0")


def has_reg_buffers(tr: dict) -> bool:
    return any(e.get("op") == "reg_buffers" for e in tr["events"])


def _is_duplicate(key: str, existing: list[dict]) -> bool:
    return any(e["trace_key"] == key for e in existing)


def classify(candidate: dict, existing: list[dict], replay: Callable[[dict], bool],
             held_out: dict[str, str] | None = None) -> tuple[str, str]:
    """Return (import|drop, reason). `replay` is only called for a candidate that passes every other filter."""
    if _is_duplicate(candidate["trace_key"], existing):
        return "drop", "duplicate"
    if candidate["trace_key"] in (HELD_OUT if held_out is None else held_out):
        return "drop", "held_out"
    if candidate.get("passive"):
        return "drop", "passive"
    if game_allocs(candidate) < MIN_GAME_ALLOCS or not has_reg_buffers(candidate):
        return "drop", "thin"
    try:
        passed = bool(replay(candidate))
    except Exception:
        passed = False
    return ("import", "ok") if passed else ("drop", "replay_failed")


def _rank(t: dict) -> tuple:
    return (not t.get("passive"), len(t["events"]), json.dumps(t, sort_keys=True))


def ranked_by_key(cands: list[dict]) -> dict[str, list[dict]]:
    """Candidates grouped by trace_key, best first (non-passive, most events, then content: independent of log order)."""
    groups: dict[str, list[dict]] = {}
    for c in cands:
        groups.setdefault(c["trace_key"], []).append(c)
    return {k: sorted(groups[k], key=_rank, reverse=True) for k in sorted(groups)}


def pick_richest(cands: list[dict]) -> list[dict]:
    """One candidate per trace_key: the best ranked."""
    return [g[0] for g in ranked_by_key(cands).values()]


def plan(cands: list[dict], existing: list[dict], replay: Callable[[dict], bool]) -> list[dict]:
    """One row per trace_key. Boots of one key are tried in rank order and the first that qualifies is imported;
    higher-ranked boots that failed replay are listed in `also_failed` (their event counts). If none qualifies the
    row is the best ranked boot with its own verdict."""
    rows = []
    for group in ranked_by_key(cands).values():
        failed: list[int] = []
        chosen = None
        for c in group:
            verdict, reason = classify(c, existing, replay)
            chosen = {"trace": c, "verdict": verdict, "reason": reason}
            if verdict == "import":
                break
            if reason != "replay_failed":
                break  # duplicate / held_out / passive / thin: the lower-ranked boots cannot do better
            failed.append(len(c["events"]))
        assert chosen is not None
        if chosen["verdict"] == "import":
            chosen["also_failed"] = failed
        elif failed:
            chosen = {"trace": group[0], "verdict": "drop", "reason": "replay_failed"}
        c = chosen["trace"]
        if chosen["reason"] == "duplicate":
            same = [e for e in existing if e["trace_key"] == c["trace_key"]]
            # reported only: the existing entry is never replaced
            chosen["richer_than_existing"] = bool(same) and len(c["events"]) > max(len(e["events"]) for e in same)
        rows.append(chosen)
    return rows


def merge(existing: list[dict], rows: list[dict]) -> list[dict]:
    return list(existing) + [{k: v for k, v in r["trace"].items() if k != "passive"}
                             for r in rows if r["verdict"] == "import"]


def collect_candidates(paths: list[pathlib.Path]) -> list[dict]:
    """Extract boot traces from logs. Does not read or write real_traces.json (unlike triage_logs --export-traces,
    which merges into the target file and replaces an existing key with a longer trace)."""
    import triage_logs

    out: list[dict] = []
    for _name, text in triage_logs.iter_log_texts(paths):
        if not triage_logs._has_telemetry_content(text):
            continue
        out.extend(triage_logs.extract_all_boot_traces(text, mark_passive=True))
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
    section("Passive boot (plugin held no memory)", "passive", lambda x: f"allocs={game_allocs(x['trace'])}")
    section("Held out", "held_out", lambda x: HELD_OUT.get(x["trace"]["trace_key"], ""))
    section("Thin: needs a better log", "thin",
            lambda x: f"allocs={game_allocs(x['trace'])} reg_buffers={'yes' if has_reg_buffers(x['trace']) else 'no'}")
    also = [x for x in rows if x.get("also_failed")]
    L.append(f"## Imported although a richer boot of the same key also failed replay ({len(also)})")
    L += [f"- `{x['trace']['trace_key']}` imported events={len(x['trace']['events'])}, also failed replay: "
          f"events={x['also_failed']}" for x in also] or ["- none"]
    L.append("")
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
    missing = [str(p) for p in args.paths if not p.exists()]
    if missing:
        ap.error("input path does not exist: " + ", ".join(missing))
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
