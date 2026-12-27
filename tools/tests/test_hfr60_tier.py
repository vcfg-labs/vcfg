#!/usr/bin/env python3
"""hfr60_tier (/data/bb_probe/hfr60_tier): a native-60 title at 120 Hz starts on the cheapest tier and keeps its frame rate.

The real canvas_build + canvas_harvest + cv_gov_* of canvas_live.h on the harness of test_gpu_governor.py, 120 Hz output, one
generated frame. Each case gives the game's frame period on FULL / LITE / CHEAP / without FG; 120 s are played. No room samples
(test_room60.py plays them): the rules on the period alone, as on a console where the monitor sees no pair.
  1  flag off, FULL slower than 40 fps: the governor takes the title for a 30 fps game and never reacts (the measured case,
     CUSA01113 at 39.5 fps) - the defect, kept here so that the difference is visible.
  2  flag on: every tier too dear -> generation off within 8 s, short probes of CHEAP only; only CHEAP fits: it stays.
  3  flag on: LITE fits -> stays there, a failed probe of FULL is under a second; everything fits -> FULL.
  4  the game falls to 30 fps and comes back: FULL for the 30 fps phase, the tier found before at 60; no new search.
  7  a reset of the governor inside the regime keeps the tier of this phase, not of an older one, and OFF climbs again.
  5  flag off: the same tiers frame by frame, with or without the regime reported by main.c.
  6  the 10-bit scanout gate of safe_try_activate opens at ~60 fps with the flag and stays shut without it.
"""
from __future__ import annotations
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
os.environ.setdefault("VCFG_TEST_OUT", str(ROOT / "build" / "tests" / "hfr60_tier"))
sys.path.insert(0, str(HERE))
import test_gpu_governor as G  # noqa: E402

MAIN = r"""
static uint64_t in_tier[4], slow_us;
static void hz120(int flag, uint32_t full, uint32_t lite, uint32_t cheap, uint32_t off)
{
    cv_gov_hfr60_on = 0; cv_gov_reset();
    reset_session("01.00", 0); strcpy(g_title, "CUSA05571"); strcpy(g_title_id, "CUSA05571"); arm_z_direct(); V.ok = 0;
    cv_gov_reset(); cv_gov_own60_tier = 4u; cv_gov_own60_backoff = 0u;
    cv_gov_hfr60_on = flag; cv_gov_own60 = 1u; cv_gov_vb_us = 8342u; cv_gov_n_mids = 1u; cv_gov_pair_slots = 2u;
    gov_cost(full, lite, cheap, off); gs_clear();
}
static void play(uint64_t us)
{
    uint64_t t0 = sim_now;
    in_tier[0] = in_tier[1] = in_tier[2] = in_tier[3] = slow_us = 0;
    while (sim_now - t0 < us) {
        uint64_t a = sim_now; uint32_t t = cv_gov_tier;
        run_cost();
        in_tier[t] += sim_now - a; if (sim_now - a > 18000u) slow_us += sim_now - a;
    }
    printf("   FULL %.1f LITE %.1f CHEAP %.1f OFF %.1f s, below 60 fps %.1f s\n", in_tier[0] / 1e6, in_tier[1] / 1e6, in_tier[2] / 1e6,
           in_tier[3] / 1e6, slow_us / 1e6);
}
#define S 1000000ull
int main(void)
{
    work = fixed_alloc(0x3000000000ull, CV_POOL_BYTES); gpu = fixed_alloc(0x3100000000ull, GPU_SZ);
    ctl = fixed_alloc(0x3200000000ull, 0x20000u); egoflex = fixed_alloc(0x3300000000ull, 0x180000u);
    g_gpu = gpu; g_work = work; g_pre_work = work; tail[0] = PKT3(0x10, 63, 0);

    printf("1 flag off, 39.5 fps on FULL:\n");
    hz120(0, 25300u, 25020u, 25010u, 16683u); play(120 * S);
    ASSERT(in_tier[0] >= 119 * S && cv_gov_is60 == 0u);

    printf("2 flag on, no tier fits:\n");
    hz120(1, 34000u, 33600u, 33400u, 16683u); play(20 * S);   /* OWN30 (the owner, 2026-12-24): off with the game's own frames at 30, not at 40 as it was */
    ASSERT(cv_gov_tier == CV_GOV_OFF && in_tier[0] < 40000u);   /* the first frame of the session is built before its regime is known */
    play(112 * S);
    ASSERT(slow_us < 14 * S && in_tier[0] == 0u && in_tier[1] == 0u && cv_gov_is60 == 1u);   /* the probes ask the cheapest tier */

    printf("2 flag on, only CHEAP fits:\n");
    hz120(1, 25300u, 25020u, 16683u, 16683u); play(120 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && slow_us < 4 * S && in_tier[3] == 0u);

    printf("3 flag on, LITE fits:\n");
    hz120(1, 25300u, 16683u, 16683u, 16683u); play(120 * S);
    ASSERT(cv_gov_tier == CV_GOV_LITE && slow_us < 3 * S && in_tier[3] == 0u);
    printf("3 flag on, everything fits:\n");
    hz120(1, 16683u, 16683u, 16683u, 16683u); play(60 * S);
    ASSERT(cv_gov_tier == CV_GOV_FULL && slow_us == 0u);

    printf("4 off at 60, a 30 fps phase, 60 again:\n");
    hz120(1, 34000u, 33600u, 33400u, 16683u); play(20 * S);
    ASSERT(cv_gov_tier == CV_GOV_OFF);
    cv_gov_own60 = 0u; cv_gov_n_mids = 3u; cv_gov_pair_slots = 4u; gov_cost(33367u, 33367u, 33367u, 33367u);   /* 30 -> 120 */
    play(20 * S);
    ASSERT(in_tier[0] > 19 * S && cv_gov_is60 == 0u);
    cv_gov_own60 = 1u; cv_gov_n_mids = 1u; cv_gov_pair_slots = 2u; gov_cost(25300u, 25020u, 25010u, 16683u);
    play(10 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && in_tier[3] < S);    /* OWN30: OFF is not remembered (it was), and 40 + 40 stays */

    printf("7 a reset inside the regime (canvas set up again):\n");
    hz120(1, 34000u, 33600u, 33400u, 16683u); play(20 * S);
    ASSERT(cv_gov_tier == CV_GOV_OFF);                        /* the older phase ends on OFF */
    cv_gov_own60 = 0u; gov_cost(33367u, 33367u, 33367u, 33367u); play(5 * S);
    cv_gov_own60 = 1u; gov_cost(25300u, 25020u, 16683u, 16683u); play(130 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP);                      /* lighter now: the probe brought it back */
    cv_gov_reset(); play(S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && in_tier[3] == 0u);  /* this phase's tier, not the older OFF */
    gov_cost(34000u, 33600u, 33400u, 16683u); play(40 * S);
    ASSERT(cv_gov_tier == CV_GOV_OFF);
    cv_gov_reset(); play(S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && cv_gov_own60_was == 1u);   /* OWN30: asked again, OFF is not kept over the reset (it was) */
    gov_cost(25300u, 25020u, 16683u, 16683u); play(250 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && in_tier[2] > 5 * S);
    gov_cost(34000u, 33600u, 33400u, 16683u); play(40 * S);
    ASSERT(cv_gov_tier == CV_GOV_OFF);
    cv_gov_own60 = 0u; gov_cost(33367u, 33367u, 33367u, 33367u); play(61 * S);
    cv_gov_own60 = 1u; gov_cost(25300u, 25020u, 16683u, 16683u); play(2 * S);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && in_tier[3] == 0u);  /* a minute later it is another scene: asked at once */

    /* 5: without the flag main.c's regime word changes nothing */
    static uint8_t trace[2][6000];
    for (int own = 0; own < 2; own++) {
        hz120(0, 24000u, 20000u, 19000u, 16683u); cv_gov_own60 = (uint32_t)own; gc_i = 0u;
        for (int i = 0; i < 6000; i++) { run_cost(); trace[own][i] = (uint8_t)(cv_gov_tier | (cv_gov_is60 << 2) | (cv_gov_meas << 3)); }
        ASSERT(cv_gov_own60_was == 0u);
    }
    for (int i = 0; i < 6000; i++) ASSERT(trace[0][i] == trace[1][i]);
    printf("5 flag off: 6000 frames identical\n");
    return 0;
}
"""


def gate() -> None:
    m = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    fn = m[m.index("static void safe_try_activate(uint32_t handle)\n{"):]
    i60 = fn.index("if (g_auto_canvas && g_canvas_mode && g_detected_60fps && !hfr_allows_60fps_fg()) {")
    cond = re.search(r"if \((g_auto_canvas && g_canvas_mode && !g_cv_10bit &&\s.*?)\) \{\n", fn, re.S)[1]
    assert i60 < fn.index(cond), "60FPS NATIVE is decided first: below 100 Hz a native-60 start never reaches the format step"
    expr = re.sub(r"\s+", " ", cond).replace("&&", " and ").replace("||", " or ").replace("!=", " NE ").replace("!", " not ").replace(" NE ", "!=")
    expr = re.sub(r"(\d+)u", r"\1", expr)
    base = dict(g_auto_canvas=1, g_canvas_mode=1, g_cv_10bit=0, g_is_neo=0, pro_cv_ok=0, g_bw=1920, g_bh=1080, g_t_dfmt=9,
                g_cv_scanout_fmt=0x88000000, CV_10BIT_FORMAT=0x88000000)
    for flag in (0, 1):
        for d60 in (0, 1):
            got = bool(eval(expr, {}, dict(base, g_detected_60fps=d60, cv_gov_hfr60_on=flag)))
            assert got, (flag, d60, got)   # 8-bit games never needed the flag here; since 2026-12-22 neither do 10-bit ones
    assert not eval(expr, {}, dict(base, g_detected_60fps=1, cv_gov_hfr60_on=1, g_cv_scanout_fmt=0x88740000)), "HDR PQ stays refused"
    assert m.count("cv_gov_own60 = (uint32_t)__atomic_load_n(&g_hfr_60_regime, __ATOMIC_RELAXED);") == 2, "both flip paths report the regime"
    print("6 the 10-bit gate: OK")


def main() -> None:
    G.C_BODY = G.C_BODY[:G.C_BODY.index("int main(int argc, char **argv)")] + MAIN
    print(G.run_lli(G.build_bin()), end="")
    gate()
    print("test_hfr60_tier: OK")


if __name__ == "__main__":
    main()
