#!/usr/bin/env python3
"""L2 job runner: boot each job's input in the shadPS4 fork image (l2/run_game.sh) and apply its log rules.

  run_jobs.py [--image TAG] [--out DIR] [--only NAME]... [job.json ...]     (default: every l2/jobs/*.json)

A job file (the rules: rules.py) holds "name", "prx", "assert", "titles" (one title), plus
an "l2" block:
  "game": "<dir with eboot.bin>, relative to the inputs dir"   e.g. "sample/game", "dumps/CUSA03173"
  "sys_modules": "<dir, relative to the inputs dir>"           optional
  "seconds": N, "gpu": bool, "netpool": MB, "neo": bool        -> run_game.sh --seconds/--gpu/--netpool/--neo
  "flags": ["np720", "gov_depth=1", ...]                         -> run_game.sh --flag each (plugin flag files)
  "stop_hang_ok": bool                                           -> run_game.sh --stop-hang-ok: a 137 after the stop
                                                                    signal plus the kill grace is a normal stop (only
                                                                    for a game known to hang in its stop)
  "memory": "10g"                                                the container memory the job needs (default 6g)
Container limits: DOCKER_LIMITS from the environment when set (run.sh passes only the user's own value); a job whose
"memory" is above its --memory (--memory=X or --memory X) is SKIP with the reason. Without DOCKER_LIMITS: --cpus=3 and --memory=/--memory-swap=
the job's "memory" (default 6g, as run_game.sh).
The title key "config" (an ini next to the job file) becomes run_game.sh --config. "prx" maps a plugin name to a
path relative to the plugin tree; the files are deployed in the job's order.
Inputs live outside the repo:
  VCFG_L2_INPUTS        inputs dir (default ~/.cache/vcfg-l2-fork): homebrew builds and game dumps
  VCFG_L2_TREE          plugin tree whose build/... holds the .prx files (default: this repo)
  VCFG_L2_PRX_<NAME>    one file instead, e.g. VCFG_L2_PRX_VCFG=/path/vcfg.prx, VCFG_L2_PRX_CLASSIC=...
A job whose input (game, .prx, /dev/dri for "gpu") is missing is SKIP with the reason, not FAIL.
The rules are evaluated by rules.py. An abnormal emulator exit (run_game.sh exit 4,
see its header) is a FAIL too. Exit: 0 = no FAIL (with no PASS either, run.sh reports L2 as SKIP), 1 = a FAIL,
3 = less RAM available than a job's --memory, at least 4 GB (the remaining jobs are not run). A non-empty per-job out dir stops the run.
Results: <out>/results.json.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules as q  # noqa: E402

REPO = q.REPO
DEFAULT_CPUS = "3"
DEFAULT_MEMORY = "6g"


def mem_bytes(v: str) -> int:
    """Docker memory size ("6g", "512m", "10240k", "1073741824") in bytes."""
    v = v.strip().lower()
    mult = {"k": 1 << 10, "m": 1 << 20, "g": 1 << 30}
    if v and v[-1] == "b":
        v = v[:-1]
    if v and v[-1] in mult and v[:-1].isdigit():
        return int(v[:-1]) * mult[v[-1]]
    if v.isdigit():
        return int(v)
    raise SystemExit(f"bad memory size {v!r} (like 6g, 512m)")


def limits_memory(limits: str) -> str | None:
    """The --memory value of a DOCKER_LIMITS string, given as --memory=X or --memory X (as run_game.sh reads it)."""
    w = limits.split()
    for i, x in enumerate(w):
        if x.startswith("--memory="):
            return x.split("=", 1)[1]
        if x == "--memory":
            return w[i + 1] if i + 1 < len(w) else None
    return None


def job_limits(l2: dict, env_limits: str | None) -> tuple[str, str | None]:
    """(DOCKER_LIMITS for run_game.sh, SKIP reason or None) for the job's "l2"."memory" need."""
    need = l2.get("memory", DEFAULT_MEMORY)
    if not isinstance(need, str):
        raise SystemExit(f'"l2"."memory" must be a string like "10g", got {need!r}')
    need_b = mem_bytes(need)
    if not env_limits or not env_limits.strip():
        return f"--cpus={DEFAULT_CPUS} --memory={need} --memory-swap={need}", None
    have = limits_memory(env_limits)
    if not have:
        raise SystemExit(f"DOCKER_LIMITS lacks --memory (got: {env_limits})")
    if mem_bytes(have) < need_b:
        return env_limits, f"needs --memory={need}, DOCKER_LIMITS gives {have} (raise it or unset DOCKER_LIMITS)"
    return env_limits, None


def stop_hang_args(l2: dict) -> list[str]:
    """run_game.sh --stop-hang-ok when the job opts in ("l2"."stop_hang_ok": true)."""
    v = l2.get("stop_hang_ok", False)
    if not isinstance(v, bool):
        raise SystemExit(f'"l2"."stop_hang_ok" must be true or false, got {v!r}')
    return ["--stop-hang-ok"] if v else []


def flag_args(l2: dict) -> list[str]:
    """run_game.sh --flag arguments for the job's "l2"."flags" list (NAME or NAME=TEXT, one plugin flag file each)."""
    flags = l2.get("flags", [])
    if not isinstance(flags, list) or not all(isinstance(f, str) and f for f in flags):
        raise SystemExit(f'"l2"."flags" must be a list of "NAME" or "NAME=TEXT" strings, got {flags!r}')
    return [a for f in flags for a in ("--flag", f)]


def resolve(job: dict, job_path: pathlib.Path) -> tuple[list[str], str | None]:
    """run_game.sh arguments for the job, or (args, reason) when an input is missing (reason = SKIP)."""
    l2 = job.get("l2", {})
    t = q.scenario(job, job["titles"][0])
    inputs = pathlib.Path(os.environ.get("VCFG_L2_INPUTS", str(pathlib.Path.home() / ".cache" / "vcfg-l2-fork")))
    tree = pathlib.Path(os.environ.get("VCFG_L2_TREE", str(REPO)))
    game = inputs / l2["game"]
    args = ["--title", t["title"], "--game", str(game), "--seconds", str(l2.get("seconds", 60))]
    if not (game / "eboot.bin").is_file():
        return args, f"input missing: {game}/eboot.bin (set VCFG_L2_INPUTS)"
    if l2.get("sys_modules"):
        sm = inputs / l2["sys_modules"]
        if not sm.is_dir():
            return args, f"input missing: sys_modules dir {sm}"
        args += ["--sys-modules", str(sm)]
    for name, rel in job.get("prx", {}).items():
        env = f"VCFG_L2_PRX_{name.upper()}"
        p = pathlib.Path(os.environ[env]) if os.environ.get(env) else tree / rel
        if not p.is_file():
            return args, f"input missing: {name} prx {p} (set {env} or VCFG_L2_TREE)"
        args += ["--prx", str(p)]
    if t.get("config"):
        args += ["--config", str(job_path.parent / t["config"])]
    if l2.get("gpu"):
        if not pathlib.Path("/dev/dri").is_dir():
            return args, "needs a GPU: this host has no /dev/dri"
        args.append("--gpu")
    if l2.get("netpool"):
        args += ["--netpool", str(l2["netpool"])]
    if l2.get("neo"):
        args.append("--neo")
    args += flag_args(l2) + stop_hang_args(l2)
    return args, None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jobs", nargs="*", help="job files (default: l2/jobs/*.json)")
    ap.add_argument("--image", default=os.environ.get("L2_IMAGE", "vcfg-l2-shadps4:fork"))
    ap.add_argument("--out", help="run dir (default ~/.cache/vcfg-pipeline/l2/jobs-<time>, outside the repo)")
    ap.add_argument("--only", action="append", metavar="NAME", help="run only these job names (repeatable)")
    a = ap.parse_args()
    paths = [pathlib.Path(j) for j in a.jobs] or sorted((HERE / "jobs").glob("*.json"))
    out = pathlib.Path(a.out or pathlib.Path(os.environ.get("VCFG_L2_CACHE", str(pathlib.Path.home() / ".cache" / "vcfg-pipeline" / "l2")))
                       / f"jobs-{time.strftime('%Y%m%d-%H%M%S')}").resolve()
    if out.is_relative_to(REPO):
        raise SystemExit(f"--out {out} is inside the repo")
    out.mkdir(parents=True, exist_ok=True)
    results, rc = [], 0
    for path in paths:
        job = q.load_job(path)
        if a.only and job["name"] not in a.only:
            continue
        if len(job["titles"]) != 1:
            raise SystemExit(f"{path}: an L2 job has exactly one title")
        title = job["titles"][0]["title"]
        args, skip = resolve(job, path)
        limits, mem_skip = job_limits(job.get("l2", {}), os.environ.get("DOCKER_LIMITS"))
        skip = skip or mem_skip
        res = {"job": job["name"], "title": title, "status": "SKIP", "note": skip or "", "out": str(out / job["name"])}
        if skip is None:
            print(f"\n== L2 job {job['name']} ({title})", flush=True)
            job_out = pathlib.Path(res["out"])
            if job_out.exists() and any(job_out.iterdir()):
                raise SystemExit(f"{job_out} is not empty: pick a new --out (old logs would mix into the check)")
            run = subprocess.run(["bash", str(HERE / "run_game.sh"), "--image", a.image, "--out", res["out"]] + args,
                                 env={**os.environ, "DOCKER_LIMITS": limits})
            if run.returncode == 3:
                res.update(status="BLOCKED", note="RAM below the job's --memory (at least 4 GB)")
                results.append(res)
                if rc == 0:
                    rc = 3
                continue
            exit_file = job_out / "emulator-exit"
            res["emulator"] = exit_file.read_text().strip() if exit_file.is_file() else "none"
            if run.returncode not in (0, 4):
                res.update(status="FAIL", note=f"run_game.sh exit {run.returncode}")
            else:
                d = job_out / title
                rows = q.check_title(q.scenario(job, job["titles"][0]), d) if d.is_dir() else \
                    [{"title": title, "rule": "logs present", "ok": False, "note": f"no {d}"}]
                if run.returncode == 4:
                    rows.insert(0, {"title": title, "rule": "emulator exit", "ok": False, "note": res["emulator"]})
                ok = q.print_checks(rows)
                res.update(status="PASS" if ok else "FAIL", checks=rows,
                           note="; ".join(f"{r['rule']}: {r['note']}" for r in rows if not r["ok"]) or
                           f"all rules ok (emulator exit {res['emulator']})")
        results.append(res)
        if res["status"] == "FAIL":
            rc = 1
    (out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"\n== L2 jobs (image {a.image}, out {out})")
    for r in results:
        print(f"{r['status']:7s} {r['job']:24s} {r['title']}  {r['note'][:110]}")
    n = {s: sum(r["status"] == s for r in results) for s in ("PASS", "SKIP", "FAIL", "BLOCKED")}
    print(f"L2 jobs: {n['PASS']} pass, {n['SKIP']} skip, {n['FAIL']} fail, {n['BLOCKED']} blocked")
    if n["PASS"] == 0 and rc == 0:
        print("L2 jobs: SKIP: no job ran, so this is not a pass (inputs missing?)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
