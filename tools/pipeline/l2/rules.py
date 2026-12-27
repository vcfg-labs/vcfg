#!/usr/bin/env python3
"""The rules of the L2 jobs, applied to the logs of a run.

  rules.py <job.json> --check-logs <dir> [--only <CUSA>]   checks <dir>/<CUSA>/ and prints one line per rule; exit 1 on a failure

A rule has a "name", "files" (glob or list of globs, default *.log) and one of:
  present / absent         a regular expression that must / must not be in the logs
  min / max                {"regex": one group with a number, "value": N}; "missing": "pass" allows no match
  file_present / file_absent   a glob in the log directory
  iff                      {"line": regex, "file": glob}: both or neither
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parents[3]
TITLE_RE = re.compile(r"^CUSA\d{5}$")


def load_job(path: pathlib.Path) -> dict:
    job = json.loads(path.read_text(encoding="utf-8"))
    for t in job["titles"]:
        if not TITLE_RE.match(t["title"]):
            raise SystemExit(f"bad title id {t['title']!r}: CUSA and five digits only")
    return job


def scenario(job: dict, t: dict) -> dict:
    s = dict(job.get("defaults", {}))
    s.update({k: v for k, v in t.items() if k != "assert"})
    s["assert"] = list(job.get("assert", [])) + list(t.get("assert", []))
    return s


def _files(d: pathlib.Path, glob) -> list[pathlib.Path]:
    globs = [glob] if isinstance(glob, str) else list(glob)
    return sorted({p for g in globs for p in d.glob(g) if p.is_file()})


def check_rule(rule: dict, d: pathlib.Path) -> tuple[bool, str]:
    for kind in ("file_absent", "file_present"):
        if kind in rule:
            hit = [p.name for p in d.glob(rule[kind]) if p.is_file()]
            return (not hit if kind == "file_absent" else bool(hit)), (", ".join(hit) if hit else "no such file")
    files = _files(d, rule.get("files", "*.log"))
    if not files:
        return False, f"no log files ({rule.get('files', '*.log')}) in {d}"
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files)
    if "absent" in rule:
        m = re.search(rule["absent"], text, re.M)
        return (m is None), ("not found" if m is None else f"found: {(text[m.start():m.start() + 120].splitlines() or [''])[0]}")
    if "iff" in rule:
        line = re.search(rule["iff"]["line"], text, re.M) is not None
        mark = any(p.is_file() for p in d.glob(rule["iff"]["file"]))
        state = {(True, True): "line and marker", (False, False): "no line, no marker"}.get((line, mark))
        return state is not None, state or f"MISMATCH: line {'found' if line else 'absent'}, marker {'found' if mark else 'absent'}"
    if "present" in rule:
        m = re.search(rule["present"], text, re.M)
        return (m is not None), (f"found: {(text[m.start():m.start() + 120].splitlines() or [''])[0]}" if m else "not found")
    for kind in ("min", "max"):
        if kind in rule:
            vals = [int(x) for x in re.findall(rule[kind]["regex"], text, re.M)]
            if not vals:
                ok = rule.get("missing", "fail") == "pass"
                return ok, "no match (" + ("allowed" if ok else "required") + ")"
            want = rule[kind]["value"]
            got = max(vals)
            ok = got >= want if kind == "min" else got <= want
            return ok, f"{'max seen' if kind == 'min' else 'worst'}={got} want {'>=' if kind == 'min' else '<='}{want}"
    return False, "unknown rule kind"


def check_title(s: dict, d: pathlib.Path) -> list[dict]:
    res = []
    for rule in s["assert"]:
        ok, note = check_rule(rule, d)
        res.append({"title": s["title"], "rule": rule["name"], "ok": ok, "note": note})
    return res


def print_checks(rows: list[dict]) -> bool:
    print(f"{'title':10s}  {'rule':28s}  {'result':7s}  note")
    for r in rows:
        print(f"{r['title']:10s}  {r['rule'][:28]:28s}  {'ok' if r['ok'] else 'FAIL':7s}  {r['note'][:90]}")
    bad = sum(not r["ok"] for r in rows)
    print(f"assertions: {len(rows) - bad} ok, {bad} failed")
    return bad == 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Apply the rules of a job to the logs of a run.")
    ap.add_argument("job", type=pathlib.Path)
    ap.add_argument("--check-logs", required=True, type=pathlib.Path, metavar="DIR")
    ap.add_argument("--only", metavar="CUSA")
    a = ap.parse_args()
    job = load_job(a.job)
    rows: list[dict] = []
    for t in job["titles"]:
        if a.only and t["title"] != a.only:
            continue
        rows += check_title(scenario(job, t), a.check_logs / t["title"])
    if not rows:
        raise SystemExit(f"no rule for {a.only or 'any title'} in {a.job}")
    return 0 if print_checks(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
