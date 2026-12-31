#!/usr/bin/env python3
"""Beta21 P3 + P4: canvas pool placement (classic/source/sysflex.h) and its wiring in main.c.

Compiles the real header core (MP_HOST_ONLY) on the PC with host cc and checks:
  1. DM fits -> DM; DM short -> the creator's physhm pool; without it an own physhm pool when the title's FlexibleMemory
     holds need + 48 MiB; sysflex only when asked for by name ("slow") and PASS (budget >= need + 16 MiB); no pool ->
     res_plan 720p tier; nothing -> refuse. (Until 2026-12-24 sysflex went first: the net takes three times as long on it.)
  2. a scanout is never pooled (DM, the tier or refuse only) and poolbig is off with the planner or a sysflex pool.
  3. flags off (release builds) -> the old order exactly: physhm when present, else refuse; no tier.
  4. sysflex.ok parsing: PASS with gpu=0 and best=<N>M only.
  5. main.c: the CANVAS LOWMEM site calls mem_pool_step2 then mem_tier_720 before the old refusals; mem_pool_step2
     returns np_auto_step2_defer() when the planner is off; poolbig and the np720 rung are gated; mem_avail_now
     reports the sysflex budget; netpool.h starts the thread through g_np_thread_fn.
"""
from __future__ import annotations
import itertools, os, pathlib, subprocess, sys

import host_cc  # noqa: E402  (tools/tests)

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
SRC = ROOT / "classic" / "source"
OUT = pathlib.Path(os.environ.get("VCFG_TEST_OUT", str(ROOT / "build" / "tests" / "sysflex_pool"))).resolve()
MIB = 1 << 20
NEED = 32 * MIB

C = r"""
#include <stdio.h>
#include <stdlib.h>
#define MP_HOST_ONLY 1
#include "sysflex.h"
int main(int argc, char **argv)
{
    if (argc > 1 && argv[1][0] == 'o') {   /* o <text>: sysflex.ok parse */
        size_t b = 0;
        int p = sf_ok_pass(argv[2], &b);
        printf("%d %zu\n", p, b);
        return 0;
    }
    if (argc > 1 && argv[1][0] == 's') {   /* s: poolbig gate table */
        for (int a = 0; a < 2; a++) printf("%d%d\n", a, mp_scan_pool_ok(a));
        return 0;
    }
    /* one line per case on stdin: scanout dm_fits sf_on sf_pass physhm rp_on tier_fits need sysflex own_on slow_ok flex */
    int v[7], own, slow;
    unsigned long long need, sys, flex;
    while (scanf("%d %d %d %d %d %d %d %llu %llu %d %d %llu", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &v[6], &need, &sys, &own, &slow, &flex) == 12) {
        MpIn in = { v[0], v[1], v[2], v[3], v[4], v[5], v[6], (size_t)need, { 0, 0, (size_t)flex, (size_t)sys }, own, slow, 0 };
        MpOut o = mp_place(&in);
        printf("%s|%s\n", mp_name(o.where), o.why);
    }
    return 0;
}
"""

fails = 0
def check(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails += 1


def model(scanout, dm, sf_on, sf_pass, physhm, rp_on, tier, need, sysflex, own_on=0, slow=0, flex=0):
    if dm:
        return "dm"
    if not scanout:
        if physhm:
            return "physhm"
        if own_on and flex >= need + 48 * MIB:
            return "own"
        if slow and sf_on and sf_pass and sysflex >= need + 16 * MIB:
            return "sysflex"
    if rp_on and tier:
        return "720p"
    return "none"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    c = OUT / "mp.c"
    exe = OUT / "mp"
    c.write_text(C)
    r = subprocess.run(host_cc.cmd("-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(SRC), str(c), "-o", str(exe)),
                       capture_output=True, text=True)
    check(r.returncode == 0, "host cc builds the sysflex.h core" + ("" if r.returncode == 0 else ": " + r.stderr[:400]))
    if r.returncode:
        return 1

    def run(cases):
        inp = "".join(" ".join(str(x) for x in cs) + "\n" for cs in cases)
        o = subprocess.run([str(exe)], input=inp, capture_output=True, text=True, check=True).stdout.splitlines()
        return [ln.split("|") for ln in o]

    big, small = 200 * MIB, 5 * MIB
    named = [
        ("DM fits -> DM", (0, 1, 1, 1, 1, 1, 1, NEED, 96 * MIB, 1, 1, big), "dm"),
        ("DM short -> the creator's pool, before every other", (0, 0, 1, 1, 1, 1, 1, NEED, 96 * MIB, 1, 1, big), "physhm"),
        ("no creator, room -> own pool", (0, 0, 1, 1, 0, 1, 1, NEED, 96 * MIB, 1, 1, big), "own"),
        ("no creator, exactly 32 + 48 MB -> own pool", (0, 0, 0, 0, 0, 0, 0, NEED, 0, 1, 0, 80 * MIB), "own"),
        ("one byte less -> not the own pool", (0, 0, 0, 0, 0, 0, 0, NEED, 0, 1, 0, 80 * MIB - 1), "none"),
        ("no creator, no room, sysflex PASS but not asked for -> the 720p tier, not the slow pool", (0, 0, 1, 1, 0, 1, 1, NEED, 96 * MIB, 1, 0, small), "720p"),
        ("the same without the tier -> refuse", (0, 0, 1, 1, 0, 0, 0, NEED, 96 * MIB, 1, 0, small), "none"),
        ("asked for by name -> sysflex", (0, 0, 1, 1, 0, 1, 1, NEED, 96 * MIB, 1, 1, small), "sysflex"),
        ("asked for, budget exactly need + 16M -> sysflex", (0, 0, 1, 1, 0, 0, 0, NEED, 48 * MIB, 0, 1, small), "sysflex"),
        ("asked for, budget short -> refuse", (0, 0, 1, 1, 0, 0, 0, NEED, 47 * MIB, 0, 1, small), "none"),
        ("scanout, DM short -> never pooled (tier)", (1, 0, 1, 1, 1, 1, 1, NEED, 96 * MIB, 1, 1, big), "720p"),
        ("scanout, DM short, no tier -> refuse, never pooled", (1, 0, 1, 1, 1, 0, 0, NEED, 96 * MIB, 1, 1, big), "none"),
        ("scanout, DM fits -> DM", (1, 1, 1, 1, 1, 1, 1, NEED, 96 * MIB, 1, 1, big), "dm"),
    ]
    res = run([cs for _, cs, _ in named])
    for (name, cs, want), (got, why) in zip(named, res):
        check(got == want, f"{name}: {got} ({why})")
    check(res[11][1] == "scanout: DirectMemory only", "scanout refusal names the rule")

    # exhaustive against the model; scanout never in a pool; flags off = the old order
    grid = [cs + (NEED, sysm, own, slow, flex) for cs in itertools.product((0, 1), repeat=7) for sysm in (0, 47 * MIB, 48 * MIB, 96 * MIB)
            for own in (0, 1) for slow in (0, 1) for flex in (0, 80 * MIB - 1, 80 * MIB, 300 * MIB)]
    res = run(grid)
    bad = [(cs, g) for cs, (g, _) in zip(grid, res) if g != model(*cs)]
    check(not bad, f"model agrees on {len(grid)} cases" + (f": first mismatch {bad[0]}" if bad else ""))
    pooled_scan = [cs for cs, (g, _) in zip(grid, res) if cs[0] and g in ("sysflex", "physhm", "own")]
    check(not pooled_scan, "a scanout is never placed in a pool (all cases)")
    legacy = [(cs, g) for cs, (g, _) in zip(grid, res) if not cs[2] and not cs[5] and not cs[0] and not cs[9]
              and g != ("dm" if cs[1] else "physhm" if cs[4] else "none")]
    check(not legacy, "flags off and pool_fallback off: DM, else physhm when present, else refuse - the old order")
    slow = [cs for cs, (g, _) in zip(grid, res) if g == "sysflex" and not cs[10]]
    check(not slow, "the slow pool only when it is asked for (all cases)")

    s = subprocess.run([str(exe), "s"], capture_output=True, text=True, check=True).stdout.split()
    check(s == ["01", "10"], f"poolbig: the physhm pool as before, never a sysflex pool: {s}")

    for text, want in [("PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=96M", (1, 96 * MIB)),
                       ("PASS api=1 prot=2 place=1 budget=1 cpu=1 gpu=0 best=32M\n", (1, 32 * MIB)),
                       ("PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=3 best=96M", (0, 96 * MIB)),
                       ("PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=-1 best=96M", (0, 0)),
                       ("FAIL(gpu) api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=96M", (0, 0)),
                       ("FAIL(crash) previous probe did not finish", (0, 0)),
                       ("PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=0M", (0, 0)),
                       ("PASSED gpu=0 best=96M", (0, 0)),
                       ("", (0, 0))]:
        o = subprocess.run([str(exe), "o", text], capture_output=True, text=True, check=True).stdout.split()
        got = (int(o[0]), int(o[1]))
        check(got[0] == want[0] and (not want[0] or got[1] == want[1]), f"sysflex.ok {text.strip()!r}: {got}")

    # main.c / netpool.h wiring (text checks on the real sources)
    main_c = (SRC / "main.c").read_bytes().decode()
    check("\r\n" in main_c and main_c.count("\n") == main_c.count("\r\n"), "main.c keeps CRLF on every line")
    m = main_c.replace("\r\n", "\n")
    i_pool = m.find("} else if (!g_cv_lite && mem_pool_step2()) {")
    i_tier = m.find("} else if (!g_cv_lite && mem_tier_720()) {")
    i_ref = m.find('ladder_memo_classic_step4("CANVAS LOWMEM");', i_tier)
    check(0 < i_pool < i_tier < i_ref, "CANVAS LOWMEM: pool step, then the 720p tier, then the old refusals")
    check("np_auto_step2_defer()) {" not in m[i_pool - 400:i_pool + 60], "the old step-2 call site is replaced")
    f = m[m.find("static int mem_pool_step2(void)"):]
    f = f[:f.find("\n}\n")]
    check("if (!mem_planner_on() && !g_np_fb) return np_auto_step2_defer();" in f, "planner and pool_fallback off: step 2 exactly as before")
    i_ns = f.find("if (o.where != MP_SYSFLEX && o.where != MP_OWN) {")
    i_fn = f.find("g_np_thread_fn = sfp_thread;")
    check(0 < i_ns < f.find("if (!np_auto_step2_defer()) return 0;", i_ns) < i_fn,
          "not sysflex: HEAD's np_auto_step2_defer (physhm or its skip STAGE line) before any sysflex set-up")
    check(m.count("g_np_thread_fn = sfp_thread;") == 1 and "g_auto_np_tried = 1;" not in f,
          "sfp_thread set in one place; np_auto_defer_go marks the attempt")
    check('mem_plan_note("sysflex"' not in m, "the sysflex plan string is written only by sfp_open on success")
    t = m[m.find("static int mem_tier_720(void)"):]
    t = t[:t.find("\n}\n")]
    check("if (!mem_on(MEM_RES_PLAN)" in t and "canvas_lite_choose(CV_720_SURFACE, 0)" in t, "tier: res_plan gate, 720p lite fit")
    check("form == NP_FIT_NONE && mp_scan_pool_ok(g_sfp.src) &&" in m and "mem_on" not in
          m[m.find("mp_scan_pool_ok(g_sfp.src)"):m.find("mp_scan_pool_ok(g_sfp.src)") + 120],
          "poolbig off only for a sysflex pool (physhm titles as HEAD)")
    check("int rp720 = !np_720_flag() && mem_on(MEM_RES_PLAN) && cv_720_can();" in m, "np720 rung under res_plan")
    check("a->sysflex = sfp_avail();" in m, "mem_avail_now reports the sysflex budget")
    scan = m[m.find("for (int n = want; !m && n >= 1;"):]
    scan = scan[:scan.find('safe_refuse("NO DISPLAY MEM");')]
    # tail_scan.h: behind the loop, with its flag file only, the end of the block of the title's own display buffer. Its own test: test_tail_scan.py
    tail = scan[scan.find("#ifdef VCFG_NETPOOL\n    if (!m && !g_canvas_mode && dm_avail"):]
    tail = tail[:tail.find("#endif\n") + 7]
    check(tail.count("tail_on()") == 1 and "Allocate" not in tail and "sfp" not in tail, "the picture behind the title's buffer: asked last, nothing allocated")
    scan = scan.replace(tail, "")
    check("sfp" not in scan and "g_np" not in scan, "scanout allocation loop untouched (DirectMemory only)")
    np_h = (SRC / "netpool.h").read_text()
    check("scePthreadCreate(&th, NULL, g_np_thread_fn, NULL, \"bb_np\")" in np_h and
          "g_np_thread_fn)(void *) = np_thread;" in np_h, "netpool.h: thread through g_np_thread_fn, np_thread by default")
    sf_h = (SRC / "sysflex.h").read_text()
    check("o->unmap(va, SFP_BYTES)" in sf_h and sf_h.find("o->unmap") < sf_h.find("NP_READY, __ATOMIC_RELEASE"),
          "sysflex pool unmapped only before NP_READY (the GPU never saw it); held for the session after")
    # sf_fast.h (2026-12-24): a pool the title's own FlexibleMemory paid for (way "own") is not system memory
    check("g_sf_kb = paid ? 0 : (int)(SFP_BYTES >> 10);" in sf_h, "g_sf_kb set while the pool is held")
    th = sf_h[sf_h.find("static void *sfp_thread(void *arg)"):]
    check(0 < th.find("g_sfp.src = 0;") < th.find("return np_thread(arg);"),
          "sysflex refused: src cleared, then the physhm service on the same thread")
    op = sf_h[sf_h.find("static int sfp_open("):]
    op = op[:op.find("\n}\n")]   # the function alone: own_watch and own_give_back stand behind it now
    check(op.find('"sysflex");') > op.rfind("return 0;"), "sfp_open: plan string sysflex only after every failure exit")
    check("in-process pool (no creator)" in np_h and "if (g_np_thread_fn != np_thread)" in np_h,
          "np_start log names no creator for the sysflex pool")

    print(f"test_sysflex_pool: {'OK' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
