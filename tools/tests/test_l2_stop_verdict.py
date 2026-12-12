#!/usr/bin/env python3
"""L2 emulator-exit verdict and per-job container limits (beta21 review M1, L7).

run_game.sh: the run time comes from inside the container (user/l2-run-ms, written around `timeout`), not the host
wall time with docker start and teardown; a container with State.OOMKilled=true is BAD whatever the exit code, and so
is one whose OOMKilled cannot be read (anything but "false"); a 137 after the stop signal plus the 15 s kill grace without the stop assert is ok only with --stop-hang-ok. The container
is kept (no --rm) until OOMKilled is read, then removed. Checked with a fake `docker` on PATH.
run_jobs.py: "l2"."memory" sets the limits when DOCKER_LIMITS is unset, a lower DOCKER_LIMITS memory is SKIP;
"l2"."stop_hang_ok" becomes --stop-hang-ok, set only on the cusa03173-classic-* jobs.
"""
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
L2 = ROOT / "tools" / "pipeline" / "l2"
RUN_GAME = (L2 / "run_game.sh").read_text(encoding="utf-8")

FAKE_DOCKER = r"""#!/bin/bash
# fake docker for test_l2_stop_verdict.py: run writes the cid file and user/l2-run-ms, inspect prints FAKE_OOM
echo "$*" >> "$FAKE_CALLS"
case "$1" in
  run)
    shift; cid=""; user=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --cidfile) cid=$2; shift 2;;
        -v) case "$2" in *:/work/user) user=${2%:/work/user};; esac; shift 2;;
        *) shift;;
      esac
    done
    echo fakecid > "$cid"
    mkdir -p "$user/log"
    if [ -n "$FAKE_LOG" ]; then echo "$FAKE_LOG" > "$user/log/shad_log.txt"; fi
    if [ "$FAKE_MS" != none ]; then echo "$FAKE_RC $FAKE_MS" > "$user/l2-run-ms"; fi
    exit "$FAKE_RC";;
  inspect) if [ "$FAKE_OOM" = fail ]; then echo "Error: No such object" >&2; exit 1; fi; echo "$FAKE_OOM";;
  rm) exit 0;;
esac
"""


class RunGameVerdict(unittest.TestCase):
    def setUp(self) -> None:
        if not (shutil.which("bash") and shutil.which("git")):
            self.skipTest("needs bash and git")
        if not (ROOT / ".git").exists():
            self.skipTest("run_game.sh needs the git work tree")
        with open("/proc/meminfo", encoding="utf-8") as f:
            avail = next((int(x.split()[1]) for x in f if x.startswith("MemAvailable")), 0)
        if avail < 4 * 1048576:
            self.skipTest("run_game.sh stops below 4 GB available RAM")
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "bin").mkdir()
        fake = self.tmp / "bin" / "docker"
        fake.write_text(FAKE_DOCKER, encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        (self.tmp / "game").mkdir()
        (self.tmp / "game" / "eboot.bin").write_bytes(b"")
        self.n = 0

    def run_game(self, rc: int, ms: str, oom: str = "false", log: str = "", hang_ok: bool = False) -> tuple[int, str]:
        self.n += 1
        out = self.tmp / f"out{self.n}"
        calls = self.tmp / f"calls{self.n}"
        env = {**os.environ, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "FAKE_RC": str(rc), "FAKE_MS": ms,
               "FAKE_OOM": oom, "FAKE_LOG": log, "FAKE_CALLS": str(calls)}
        env.pop("DOCKER_LIMITS", None)
        args = ["bash", str(L2 / "run_game.sh"), "--title", "CUSA00000", "--game", str(self.tmp / "game"),
                "--seconds", "60", "--out", str(out)] + (["--stop-hang-ok"] if hang_ok else [])
        r = subprocess.run(args, env=env, capture_output=True, text=True, timeout=60)
        verdict = (out / "emulator-exit").read_text(encoding="utf-8").strip()
        c = calls.read_text(encoding="utf-8").splitlines()
        self.assertTrue(c[0].startswith("run --init --cidfile "), c[0])
        self.assertNotIn("--rm", c[0])
        self.assertEqual(c[-1], "rm -f fakecid", c)                 # removed after inspect
        self.assertTrue(any(x.startswith("inspect -f {{.State.OOMKilled}} fakecid") for x in c), c)
        self.assertFalse((out / "container.id").exists())
        return r.returncode, verdict

    def test_verdicts(self) -> None:
        assert_line = "vk_swapchain.cpp:227 assert"
        rc, v = self.run_game(124, "60010")
        self.assertEqual((rc, v), (0, "124 ok: stopped at --seconds"))
        rc, v = self.run_game(137, "61200", log=assert_line)
        self.assertEqual(rc, 0, v)
        self.assertIn("ok: killed after the known vk_swapchain.cpp:227", v)
        # stop hang (60 s + 15 s grace, no assert): BAD by default, ok only with --stop-hang-ok
        rc, v = self.run_game(137, "75020")
        self.assertEqual(rc, 4, v)
        self.assertIn("BAD: killed after 75.020s without the known stop assert", v)
        rc, v = self.run_game(137, "75020", hang_ok=True)
        self.assertEqual(rc, 0, v)
        self.assertIn("ok: hung at the stop signal", v)
        # a kill before the grace ran out (crash, OOM of a child): BAD even with --stop-hang-ok
        rc, v = self.run_game(137, "70000", hang_ok=True)
        self.assertEqual(rc, 4, v)
        # OOM-killed late in the grace: BAD whatever the time, the assert or the opt-in
        rc, v = self.run_game(137, "75020", oom="true", log=assert_line, hang_ok=True)
        self.assertEqual(rc, 4, v)
        self.assertIn("BAD: the kernel OOM-killed a process in the container", v)
        rc, v = self.run_game(124, "60010", oom="true")
        self.assertEqual(rc, 4, v)
        # OOMKilled not readable (docker inspect failed or printed something else): BAD, even for a clean 124 or 0
        for oom in ("fail", "", "<no value>"):
            for code in (124, 0):
                rc, v = self.run_game(code, "60010", oom=oom)
                self.assertEqual(rc, 4, (oom, code, v))
                self.assertIn("BAD: the container's OOMKilled state is unknown", v)
        # no in-container time (the wrapper did not finish): a 137 is BAD
        rc, v = self.run_game(137, "none", log=assert_line, hang_ok=True)
        self.assertEqual(rc, 4, v)
        self.assertIn("after unknowns", v)


class Sources(unittest.TestCase):
    def test_run_game_wiring(self) -> None:
        self.assertNotIn("docker run --rm", RUN_GAME)
        self.assertIn("docker run --init --cidfile \"$CIDFILE\"", RUN_GAME)
        self.assertIn("docker inspect -f '{{.State.OOMKilled}}'", RUN_GAME)
        self.assertIn('elif [ "$STOP_HANG_OK" = 1 ] && [ "$RAN_MS" -ge $(((SECONDS_RUN + KILL_AFTER) * 1000)) ]', RUN_GAME)
        self.assertNotIn("RAN=$((SECONDS - T0))", RUN_GAME)


class RunJobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        sys.path.insert(0, str(L2))
        try:
            import run_jobs  # pyright: ignore[reportMissingImports]
        finally:
            sys.path.remove(str(L2))
        cls.rj = run_jobs

    def test_limits(self) -> None:
        jl = self.rj.job_limits
        self.assertEqual(jl({}, None), ("--cpus=3 --memory=6g --memory-swap=6g", None))
        self.assertEqual(jl({"memory": "10g"}, ""), ("--cpus=3 --memory=10g --memory-swap=10g", None))
        lim, skip = jl({"memory": "10g"}, "--cpus=2 --memory=4g --memory-swap=4g")
        self.assertEqual(lim, "--cpus=2 --memory=4g --memory-swap=4g")
        self.assertIn("needs --memory=10g", skip)
        self.assertEqual(jl({"memory": "8g"}, "--cpus=4 --memory=10g --memory-swap=10g")[1], None)
        self.assertEqual(jl({"memory": "10240m"}, "--cpus=4 --memory=10g --memory-swap=10g")[1], None)
        for bad in (10, "ten"):
            with self.assertRaises(SystemExit):
                jl({"memory": bad}, None)

    def test_stop_hang(self) -> None:
        self.assertEqual(self.rj.stop_hang_args({}), [])
        self.assertEqual(self.rj.stop_hang_args({"stop_hang_ok": True}), ["--stop-hang-ok"])
        with self.assertRaises(SystemExit):
            self.rj.stop_hang_args({"stop_hang_ok": "yes"})

    def test_jobs(self) -> None:
        jobs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (L2 / "jobs").glob("*.json")}
        hang = sorted(n for n, j in jobs.items() if j["l2"].get("stop_hang_ok"))
        self.assertEqual(hang, ["cusa03173-classic-base", "cusa03173-classic-flags", "cusa03173-classic-neo"])
        self.assertEqual(jobs["gnmdummy-vcfg-fg1"]["l2"]["memory"], "10g")
        self.assertEqual(jobs["sample-noprx"]["l2"]["memory"], "8g")
        # the oom_adapt ON line holds "SIGSEGV within 30 s": the lookahead only where oom_adapt is on
        for n, j in jobs.items():
            crash = next(r["absent"] for r in j["assert"] if r["name"] == "no crash")
            self.assertEqual("(?! within 30 s)" in crash, "oom_adapt=1" in j["l2"].get("flags", []), n)


if __name__ == "__main__":
    unittest.main()
