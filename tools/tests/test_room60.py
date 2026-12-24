#!/usr/bin/env python3
"""ROOM60 (classic/source/room60.h + cv_gov_room_step): in the 60 -> 120 regime the tier follows the measured room between
the game's own GPU work and the refresh its frame needs.

The real canvas_build + canvas_harvest + cv_gov_* on the harness of test_gpu_governor.py in a closed loop: the game's GPU work
starts when the previous generated frame comes on screen (CUSA01113, console 2026-12-22: 13.7 ms after it) and takes D, then the
canvas takes the cost of the tier the governor chose, the pair is shown on the next 8.34 ms refresh, and the monitor's sample
of the pair reaches the ring two frames later.
  1  rm_sample: due refresh, late, ours, the room of a frame late by itself.
  2  D 13.7 (CUSA01113): starts on CHEAP and holds 60, LITE (3.4 ms, 40 fps on the console) is never tried.
  3  D 8 -> FULL, D 10.5 -> LITE and no probe of FULL; no frame lost on the way up.
  4  the load rises 8 -> 12 -> 13.7 ms: FULL -> LITE -> CHEAP, each within half a second.
  5  D 16: nothing fits: off within 2 s, short probes with a growing pause; D 13: generation comes back and stays.
  6  D 18 (the game alone makes 40 fps): FG stays on, the frames are not charged to it.
  8  MULTCAP: every tier too dear at x4 -> x2, not off; back to x4 only when the room holds its cost; flag off: as it was.
  9  the slot planner on: the planned refresh of the pair's first generated frame counts, not two refreshes.
  7  FREE30: the 30 fps lock is released only when a verdict switched FG off; main.c: one sample per pair (the first
     generated frame of an x3 / x4 pair), both lock calls ask, the regime starts for a game of 40 fps or more.
"""
from __future__ import annotations
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
os.environ.setdefault("VCFG_TEST_OUT", str(ROOT / "build" / "tests" / "room60"))
sys.path.insert(0, str(HERE))
import cadence_rig as rig  # noqa: E402
import test_gpu_governor as G  # noqa: E402

MAIN = r"""
#define VB 8342u
#define S 1000000ull
static const uint32_t cost[4] = { 5700u, 3400u, 1700u, 0u };
static uint64_t in_tier[4], slow_us, last_slow;
static uint32_t steps, tiers;
static uint64_t pm_t;
static uint32_t lagq[2];
static void start(void)
{
    cv_gov_hfr60_on = 0; cv_gov_reset();
    reset_session("01.00", 0); strcpy(g_title, "CUSA05571"); strcpy(g_title_id, "CUSA05571"); arm_z_direct(); V.ok = 0;
    cv_gov_reset(); cv_gov_own60_tier = 4u; cv_gov_own60_backoff = 0u; memset((void *)&cv_room, 0, sizeof(cv_room));
    cv_gov_cost[0] = cv_gov_cost[1] = cv_gov_cost[2] = 0u; cv_gov_nm_cap = 0u; cv_gov_pin_was = 0u;
    cv_gov_hfr60_on = 1; cv_gov_own60 = 1u; cv_gov_vb_us = VB; cv_gov_n_mids = 1u; cv_gov_pair_slots = 2u;
    pm_t = sim_now; lagq[0] = lagq[1] = 0u;
}
static void frame(uint32_t d)
{
    static uint32_t r = 1u;
    r = r * 1103515245u + 12345u;
    uint32_t t = cv_gov_tier, dd = d + (r >> 16) % 400u - 200u;   /* +- 0.2 ms */
    uint64_t g = pm_t + dd, e = g + cost[t], m = pm_t + 2u * VB;
    while (m < e + 100u) m += VB;
    uint32_t dt = (uint32_t)(m - pm_t), smp = t < CV_GOV_OFF ? rm_sample(pm_t, m, g + (r >> 8) % 500u, VB, 2u * VB) : 0u;
    rm_push(&cv_room, lagq[0]); lagq[0] = lagq[1]; lagq[1] = smp;
    uint64_t a = sim_now;
    run_one(dt, cost[t], 10u, 0.f);
    in_tier[t] += sim_now - a; tiers |= 1u << t;
    if (dt > 18000u) { slow_us += dt; last_slow = sim_now; }
    if (cv_gov_tier != t) steps++;
    pm_t = m;
}
static void play(uint32_t d, uint64_t us)
{
    uint64_t t0 = sim_now;
    in_tier[0] = in_tier[1] = in_tier[2] = in_tier[3] = slow_us = last_slow = 0; steps = tiers = 0;
    while (sim_now - t0 < us) frame(d);
    if (last_slow) last_slow -= t0;
    printf("   D %.1f ms: FULL %.1f LITE %.1f CHEAP %.1f OFF %.1f s, below 60 fps %.2f s, steps %u, tier %u\n", d / 1e3,
           in_tier[0] / 1e6, in_tier[1] / 1e6, in_tier[2] / 1e6, in_tier[3] / 1e6, slow_us / 1e6, steps, cv_gov_tier);
}
/* the 30 fps class at 120 Hz, x4 chosen: the game's GPU work takes d, then the canvas; main.c applies the cap */
static uint32_t capped, no_room; static uint64_t cap_t;
static void frame30(uint32_t d)
{
    static const uint32_t c4[4] = { 10900u, 9800u, 9000u, 0u }, c2[4] = { 5900u, 4000u, 3000u, 0u };
    uint32_t nm = cv_gov_nm_cap ? cv_gov_nm_cap : 3u, c = nm > 1u ? c4[cv_gov_tier] : c2[cv_gov_tier];
    cv_gov_n_mids = nm; cv_gov_pair_slots = nm > 1u ? 4u : 2u;
    uint64_t g = pm_t + d, m = pm_t + 4u * VB;
    while (m < g + c + 100u) m += VB;
    uint32_t dt = (uint32_t)(m - pm_t);
    if (cv_gov_tier < CV_GOV_OFF && !no_room) rm_push(&cv_room, rm_sample(pm_t, m, g, VB, 4u * VB));
    uint64_t a = sim_now;
    run_one(dt, c, 10u, 0.f);
    in_tier[cv_gov_tier] += sim_now - a;
    if (nm > 1u && cv_gov_nm_cap) { capped++; cap_t = sim_now; }
    if (dt > 35000u) { slow_us += dt; last_slow = sim_now; }
    pm_t = m;
}
static void play30(uint32_t d, uint64_t us)
{
    uint64_t t0 = sim_now;
    in_tier[0] = in_tier[1] = in_tier[2] = in_tier[3] = slow_us = last_slow = 0; capped = 0u;
    while (sim_now - t0 < us) frame30(d);
    printf("   D %.1f ms: FULL %.1f LITE %.1f CHEAP %.1f OFF %.1f s, below 30 fps %.2f s, cap %u (taken %u)\n", d / 1e3,
           in_tier[0] / 1e6, in_tier[1] / 1e6, in_tier[2] / 1e6, in_tier[3] / 1e6, slow_us / 1e6, cv_gov_nm_cap, capped);
}
int main(void)
{
    work = fixed_alloc(0x3000000000ull, CV_POOL_BYTES); gpu = fixed_alloc(0x3100000000ull, GPU_SZ);
    ctl = fixed_alloc(0x3200000000ull, 0x20000u); egoflex = fixed_alloc(0x3300000000ull, 0x180000u);
    g_gpu = gpu; g_work = work; g_pre_work = work; tail[0] = PKT3(0x10, 63, 0);

    uint32_t s = rm_sample(100000u, 116684u, 113700u, VB, 2u * VB);
    ASSERT(s && !(s & (RM_LATE | RM_OURS)) && (s & RM_ROOM_MASK) == 2984u);
    s = rm_sample(100000u, 125026u, 113700u, VB, 2u * VB);
    ASSERT((s & RM_LATE) && (s & RM_OURS) && (s & RM_ROOM_MASK) == 2984u);
    s = rm_sample(100000u, 125026u, 118000u, VB, 2u * VB);           /* late by itself, room up to its own refresh */
    ASSERT((s & RM_LATE) && !(s & RM_OURS) && (s & RM_ROOM_MASK) == 7026u);
    s = rm_sample(100000u, 133368u, 118000u, VB, 2u * VB);           /* and one refresh more by our work */
    ASSERT((s & RM_LATE) && (s & RM_OURS));
    ASSERT(rm_sample(300000u, 316684u, 298000u, VB, 2u * VB) == (RM_VALID | 18684u));   /* done before the pair before was shown */
    ASSERT(!rm_sample(100000u, 99000u, 98000u, VB, 2u * VB) && !rm_sample(300000u, 316684u, 190000u, VB, 2u * VB) && !rm_sample(100000u, 400000u, 113700u, VB, 2u * VB));

    printf("2 CUSA01113:\n"); start(); play(13700u, 20 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && in_tier[2] > 19 * S && slow_us < S / 10 && !(tiers & 2u));
    printf("3 room for more:\n"); start(); play(8000u, 12 * S);
    ASSERT(cv_gov_tier == CV_GOV_FULL && slow_us < S / 10);
    printf("4 the load rises:\n"); play(12000u, 5 * S);
    ASSERT(cv_gov_tier == CV_GOV_LITE && steps == 1u && last_slow < S / 2);
    play(13700u, 5 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && steps == 1u && last_slow < S / 2);
    start(); play(10500u, 12 * S);
    ASSERT(cv_gov_tier == CV_GOV_LITE && slow_us < S / 10 && !(tiers & (1u << CV_GOV_OFF)));
    printf("5 nothing fits:\n"); start(); play(16000u, 60 * S);   /* 40 + 40 on the cheapest tier. It was off; OWN30 (the owner, 2026-12-24): only at 30 */
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && in_tier[3] < S);                 /* one window without FG */
    play(13000u, 125 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && slow_us < S);
    printf("6 the game alone is late:\n"); start(); play(18000u, 40 * S);
    ASSERT(cv_gov_tier != CV_GOV_OFF && in_tier[3] < 4 * S);

    printf("8 x4 too dear at 30 fps, x2 fits:\n"); start(); cv_gov_own60 = 0u; play30(24000u, 90 * S);
    ASSERT(cv_gov_nm_cap == 1u && capped == 1u && cv_gov_tier == CV_GOV_FULL && !cv_gov_off_all && slow_us < 3 * S);
    play30(24000u, 200 * S);
    ASSERT(cv_gov_nm_cap == 1u && !capped && slow_us < S);       /* no way back while the room of x2 is too small for x4 */
    play30(15000u, 60 * S);
    ASSERT(cv_gov_nm_cap == 0u && slow_us < S);                  /* a lighter scene: the chosen multiplier again */
    no_room = 1; start(); cv_gov_own60 = 0u; play30(24000u, 90 * S);   /* no samples: the verdict of the windows, x2 all the same */
    ASSERT(cv_gov_nm_cap == 1u && cv_gov_tier == CV_GOV_FULL && !cv_gov_off_all && slow_us > 5 * S && slow_us < 40 * S);
    no_room = 0; start(); cv_gov_own60 = 0u; play30(35000u, 90 * S);   /* 24 fps by itself: x4 costs it one refresh more, x2 fits and is not charged */
    ASSERT(cv_gov_nm_cap == 1u && cv_gov_tier == CV_GOV_FULL && !cv_gov_off_all && in_tier[3] < 8 * S);
    start(); cv_gov_own60 = 0u; cv_gov_hfr60_on = 0; play30(24000u, 90 * S);
    /* without the flag no x2 for it. It was "FG off for the session" here: 24 + 72 shown against 30, and the player asked for x4 */
    ASSERT(cv_gov_nm_cap == 0u && !cv_gov_off_all && cv_gov_tier != CV_GOV_OFF && in_tier[3] < 6 * S);
    /* FREE30: the 30 fps lock goes only with a verdict "off" of the 30 fps class, with the flag */
    for (int i = 0; i < 16; i++) {
        cv_gov_hfr60_on = i & 1; cv_gov_own60_was = (uint32_t)(i >> 1) & 1u; cv_gov_meas = (uint32_t)(i >> 2) & 1u;
        cv_gov_tier = i & 8 ? CV_GOV_OFF : CV_GOV_LITE;
        ASSERT(cv_gov_lock_free() == (i == 9));
    }
    return 0;
}
"""


SAMPLES = r"""
#include <stdio.h>
#include "room60.h"
int main(void)
{
    unsigned long long pm, m, g, due; unsigned vb;
    while (scanf("%llu %llu %llu %u %llu", &pm, &m, &g, &vb, &due) == 5) {
        unsigned t = due > pm + vb && due - pm < 200000u ? (unsigned)(due - pm) : 0u;     /* as main.c */
        unsigned s = rm_sample(pm, m, g, vb, t);
        printf("%d %u\n", !s ? -1 : (s & RM_OURS) ? 2 : (s & RM_LATE) ? 1 : 0, s & RM_ROOM_MASK);
    }
    return 0;
}
"""


def planner() -> None:
    """9: the slot planner on, both flip paths: the real planner and pacers of main.c on the virtual console. Pairs as the monitor
    sees them, once with the planned refresh and once with the fixed one of the plain regime."""
    exe = rig.build()
    c, sexe = exe.with_name("room.c"), exe.with_name("room.exe")
    c.write_text(SAMPLES, encoding="utf-8")
    subprocess.run([shutil.which("clang") or shutil.which("cc"), "-O1", "-w", "-I", str(ROOT / "classic" / "source"), str(c), "-o", str(sexe)], check=True)
    n, first, fixed_steps = 700, 150, 0

    def play(fps, noise, cost, vout, late_gpu=0.0):
        rnd, t = random.Random(7), 1e6 / fps
        own = t - (6000.0 + cost if vout else 0.0) - 300.0           # on the vout path the hook waits for our work: the game has room for it
        tr = [(max(500.0, own + rnd.uniform(-noise, noise) * 1e3), 6000.0) for _ in range(n)]
        r = rig.run(exe, 120, tr, mult=5, nmid=4, slotplan=4, vout=vout, no_vec=1, c1=cost + late_gpu, c2=cost + late_gpu, c3=cost + late_gpu,
                    limit_us=t if not noise else 0)
        shown = {f: int(3000 + v * r.vb_us) for f, kind, v, _ in r.shown if kind == 1}
        base = rig.metrics(rig.run(exe, 120, tr, mult=5, nmid=4, slotplan=4, vout=vout, no_vec=1, c1=100, c2=100, c3=100,
                                   limit_us=t if not noise else 0), first, n - 10)["fps"]
        rows = [(k, shown[k - 1], shown[k], int(r.game[k][2] - cost - late_gpu), r.due[k]) for k in range(first, n - 5) if k in shown and k - 1 in shown]
        res = []
        for plan in (1, 0):
            use = [x for x in rows if x[4]] if plan else rows
            inp = "\n".join(f"{pm} {m} {g} {int(r.vb_us)} {due if plan else pm + 2 * int(r.vb_us)}" for _, pm, m, g, due in use)
            out = subprocess.run([str(sexe)], input=inp, text=True, capture_output=True, check=True).stdout.split("\n")
            s = [int(x.split()[0]) for x in out if x]
            s = [x for x in s if x >= 0]
            steps = sum(s[i:i + 8].count(2) >= 5 for i in range(len(s) - 8)) + sum(s[i:i + 24].count(2) >= (10 if plan else 4) for i in range(len(s) - 24))
            res.append((len(s), s.count(2), steps))
        return rig.metrics(r, first, n - 10)["fps"], base, res

    for vout in (0, 1):
        for fps in (30, 40, 45, 50, 55, 60):
            for noise in (0, 1.5, 3):
                f, base, ((ns, ours, steps), (nf, fo, fs)) = play(fps, noise, 3400.0, vout)
                kept = f > 0.985 * base
                fixed_steps += kept and fs > 0
                assert ns > 0.8 * (n - first - 5), ("samples", vout, fps, noise, ns)
                assert not kept or steps == 0, ("a game at its own rate is told to step down", vout, fps, noise, f, base, ours, ns)
    assert fixed_steps >= 8, "the fixed refresh would have been good enough"
    print(f"9 slot planner: on-time games never step down with the planned refresh ({fixed_steps} of 36 cases did with the fixed one)")


def wiring() -> None:
    m = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    i = m.index("rm_push(&cv_room")
    blk = m[m.rindex("if (cv_gov_hfr60_on && rm_pm", 0, i):i]
    assert m.count("rm_push(") == 1 and "g_lp.pg < g_lp.pe" in blk and "&cv_gov_own60" in blk
    locks = [ln for ln in re.sub(r"\n +!cv_gov", " !cv_gov", m).split("\n") if "g_lk.want = fg_eff_mult_now();" in ln]   # LOCK60: held by lock_hold
    assert len(locks) == 2 and all(re.search(r"want_fg (?:&& !sp_on )?&& !cv_gov_lock_free\(\)\) g_lk\.want", ln) for ln in locks), locks
    assert not [ln for ln in m.split("\n") if "pace_hz(30);" in ln and "pace_30(void)" not in ln]
    free = m[m.index("static uint32_t s_free_fast;"):m.index("s_hfr60.regime = 1;")]
    assert "cv_gov_lock_free() && m3 < 25800u" in free and "g_game_flip_rate < 1" in free and "s_free_fast >= 48u" in free
    call = m.rindex("lp_on_mid(&g_lp, fs.processTime);", 0, i)
    assert re.search(r"!IS_MID\(last_buf\) \|\|\s*\(fs\.currentBuffer != last_buf && [^\n]*cv_gov_n_mids[^\n]*<= 1u\)\)\)[^\n]*\n\s*\{\s*uint64_t rm_pm", m[call - 500:call])
    assert "__atomic_load_n(cv_gov_hfr60_on ? &cv_lp_frame_us : &cv_lp_canvas_us, __ATOMIC_RELAXED)" in m
    assert "if (em > 2u && cv_gov_nm_cap) em = 2u;" in m[m.index("\nstatic uint32_t fg_eff_mult_now(void)\n"):m.index("\nstatic int32_t hfr_desired_flip_rate(void)\n")]
    print("7 main.c: OK")


def main() -> None:
    G.C_BODY = G.C_BODY[:G.C_BODY.index("int main(int argc, char **argv)")] + MAIN
    print(G.run_lli(G.build_bin()), end="")
    planner()
    wiring()
    print("test_room60: OK")


if __name__ == "__main__":
    main()
