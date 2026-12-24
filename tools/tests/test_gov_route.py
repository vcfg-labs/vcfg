#!/usr/bin/env python3
"""The budget governor (classic/source/canvas_live.h) and the motion source: the own flow and the game's vectors run other passes.

The real cv_gov_route and cv_gov_sample run closed loop, with frame times per source and tier.
 - each source has its own tier: one that was never judged starts on FULL, whatever the other one was found to cost
 - back on a source, its tier is there again, without another window without FG
 - a few frames of the other source between change nothing: no tier, no window, no trial starts again
 - never CHEAP, on neither source (ONETIER: it runs the passes of LITE on the vectors)
 - a reset forgets both
"""
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("VCFG_TEST_OUT", str(HERE.parents[1] / "build" / "tests" / "gov_route"))
sys.path.insert(0, str(HERE))
import test_gpu_governor as T  # noqa: E402

HELP = r"""
static uint32_t ft[2][4], src, tiers, moves, frames; static uint64_t off_us; static uint32_t rnd = 1u;
static void own(uint32_t s, uint32_t f, uint32_t l, uint32_t c, uint32_t o) { ft[s][0] = f; ft[s][1] = l; ft[s][2] = c; ft[s][3] = o; }
static void one(uint32_t s)      /* a finished frame of source s; off: a frame of the game alone has none */
{
    uint32_t t = cv_gov_tier, d = ft[s][t] + ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 400u - 200u;
    sim_now += d; frames++; tiers |= 1u << t;
    if (t == CV_GOV_OFF) off_us += d; else cv_gov_route(s);
    cv_gov_sample(sim_now, d, 5000u, 10u);
    moves += cv_gov_tier != t;
}
/* s seconds; every nth frame is one of the other source (0: none) */
static void play(uint32_t s, uint32_t nth)
{
    uint64_t end = sim_now + s * 1000000ull;
    off_us = 0; tiers = moves = 0u;
    while (sim_now < end) one(nth && frames % nth == 0u ? src ^ 1u : src);
}
static void fresh(uint32_t vb, uint32_t nm, uint32_t s)
{
    canvas_forget_pool(); arm_ownflow(); cv_gov_reset(); cv_gov_route_id = src = s; cv_gov_vb_us = vb;
    cv_gov_n_mids = nm; cv_gov_pair_slots = nm + 1u; cv_gov_lock_fps = 0u; cv_gov_hold_now = 0u; log_clear();
}
"""
MAIN = r"""
    for (uint32_t nm = 1u; nm <= 3u; nm++) {
        uint32_t g = (nm + 1u) * 8342u;
        /* the own flow is too dear on FULL; then the game's vectors come, on time on every tier */
        fresh(8342u, nm, 0u);
        own(0u, g + 3500u, g, g, g); own(1u, g, g, g, g);
        play(10, 0);
        ASSERT(cv_gov_tier == CV_GOV_LITE);
        src = 1u; play(1, 0);
        printf("x%u: vectors after a verdict on the own flow: tier %u\n", nm + 1u, cv_gov_tier);
        ASSERT(cv_gov_tier == CV_GOV_FULL);
        play(60, 0); ASSERT(tiers == 1u << CV_GOV_FULL);
        /* the vectors go: the own flow is where it was, nothing is measured again. They come back: the same */
        log_clear(); src = 0u; play(1, 0); ASSERT(cv_gov_tier == CV_GOV_LITE);
        play(8, 0); ASSERT(tiers == 1u << CV_GOV_LITE && off_us == 0 && !seen("trial of") && !seen("one window without FG"));
        src = 1u; play(1, 0); ASSERT(cv_gov_tier == CV_GOV_FULL);
        /* and the other way round */
        own(1u, g + 3500u, g, g, g); play(10, 0); ASSERT(cv_gov_tier == CV_GOV_LITE);
        own(0u, g, g, g, g); play(5, 0); src = 0u; play(1, 0); ASSERT(cv_gov_tier == CV_GOV_LITE);   /* its own verdict, too dear a scene ago */
        play(40, 0); ASSERT(cv_gov_tier == CV_GOV_FULL);                                              /* the probe finds out */
        /* a reset forgets both */
        cv_gov_reset(); ASSERT(cv_gov_tier == CV_GOV_FULL);
        src = 1u; play(1, 0); ASSERT(cv_gov_tier == CV_GOV_FULL);

        /* every 7th frame has no vectors: no change of the tier, and the governor still finds what a heavier scene needs */
        fresh(8342u, nm, 1u);
        own(1u, g, g, g, g); own(0u, g, g, g, g);
        play(30, 7); ASSERT(!moves && cv_gov_tier == CV_GOV_FULL);
        own(1u, g + g / 8u, g, g, g); own(0u, g + g / 8u, g, g, g);     /* TENTH: 3.5 ms are 10.5 % at x4, less in the first window */
        play(12, 7);
        printf("x%u: every 7th frame without vectors: tier %u, %u moves\n", nm + 1u, cv_gov_tier, moves);
        ASSERT(cv_gov_tier == CV_GOV_LITE && !seen("given up"));
        play(3, 7); ASSERT(!moves);
        play(3, 2); ASSERT(!moves);                                  /* every second one */
    }
    /* a trial goes on behind a few foreign frames, and none of them is in its window; it ends when the source stays */
    for (uint32_t stay = 0u; stay < 2u; stay++) {
        fresh(8342u, 2u, 1u);
        own(1u, 28500u, 25026u, 25026u, 25026u); own(0u, 60000u, 60000u, 60000u, 60000u);
        while (cv_gov_trial != 2u) { ASSERT(frames < 100000u); one(1u); }
        for (uint32_t i = 0u; i < 30u; i++) one(1u);
        log_clear();
        for (uint32_t i = 0u; i < (stay ? 40u : 10u); i++) one(0u);
        ASSERT(!seen("trial of") && cv_gov_trial == (stay ? 0u : 2u) && cv_gov_tier == (stay ? CV_GOV_FULL : CV_GOV_LITE));
        play(4, 0);
        if (stay) { ASSERT(cv_gov_tier == CV_GOV_LITE); continue; }   /* the cheaper tier is kept for the vectors */
        printf("%s", logbuf);
        ASSERT(seen("trial of tier 1: 39.") || seen("trial of tier 1: 40."));
    }
    /* LITE of the vectors for the first frames without them too, FULL for an own flow never judged. ONETIER: it was CHEAP on the vectors here */
    fresh(16683u, 1u, 1u);
    own(1u, 42000u, 33367u, 33367u, 33367u); own(0u, 33367u, 33367u, 33367u, 33367u);
    play(14, 0); ASSERT(cv_gov_tier == CV_GOV_LITE && !(tiers >> CV_GOV_CHEAP & 1u));
    one(0u); ASSERT(cv_gov_tier == CV_GOV_LITE); one(0u); ASSERT(cv_gov_tier == CV_GOV_LITE);
    one(1u); ASSERT(cv_gov_tier == CV_GOV_LITE);
    src = 0u; play(2, 0); ASSERT(cv_gov_tier == CV_GOV_FULL && !(tiers >> CV_GOV_OFF & 1u));
    src = 1u; play(2, 0); ASSERT(cv_gov_tier == CV_GOV_LITE);
    /* a CHEAP from elsewhere (the pin, the 60 -> 120 regime) does not outlive a frame of the other source */
    (void)cv_gov_down(CV_GOV_CHEAP, sim_now); one(0u); ASSERT(cv_gov_tier == CV_GOV_LITE); one(1u); ASSERT(cv_gov_tier == CV_GOV_LITE);

    /* the real build: vectors on FULL, a few frames of the own flow come too late for the game's next flip and step the own flow down.
       The vectors stay on FULL */
    canvas_forget_pool(); arm_std_mv();
    for (int i = 0; i < 4; i++) run_one(33367u, 5300u, 8000u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_route_id == 1u);
    V.ok = 0;
    for (int i = 0; i < 4; i++) run_one(33367u, 5300u, 8000u, 0.f);
    ASSERT(cv_gov_route_id == 0u && cv_gov_tier == CV_GOV_FULL);
    for (int i = 0; i < 6 && cv_gov_tier == CV_GOV_FULL; i++) gb_frame(1, 33367u);
    ASSERT(cv_gov_tier == CV_GOV_LITE && seen("4 gpu_busy_skips: tier 0 -> 1"));
    gb_done();
    for (int i = 0; i < 40; i++) run_one(33367u, 5300u, 8000u, 0.f);
    ASSERT(cv_gov_route_id == 0u && cv_gov_tier == CV_GOV_LITE);     /* the step is the own flow's, also when it stays */
    V.ok = 1;
    for (int i = 0; i < 40; i++) run_one(33367u, 5300u, 8000u, 0.f);
    printf("busy on the own flow, vectors back: tier %u, route %u\n", cv_gov_tier, cv_gov_route_id);
    ASSERT(cv_gov_route_id == 1u && cv_gov_tier == CV_GOV_FULL);

    /* the vectors on LITE, the own flow never judged: its first frames are too dear on LITE too. One step from its own tier, not off at once */
    canvas_forget_pool(); arm_std_mv();
    for (int i = 0; i < 4; i++) run_one(33367u, 5300u, 8000u, 0.f);
    (void)cv_gov_down(CV_GOV_LITE, sim_now); log_clear();
    V.ok = 0;
    for (int i = 0; i < 4; i++) run_one(33367u, 5300u, 8000u, 0.f);
    ASSERT(cv_gov_route_id == 0u && cv_gov_tier == CV_GOV_LITE);
    for (int i = 0; i < 6 && !seen("gpu_busy_skips"); i++) gb_frame(1, 33367u);
    printf("busy on LITE of the vectors: tier %u\n", cv_gov_tier);
    ASSERT(seen("4 gpu_busy_skips: tier 1 -> 1") && cv_gov_tier == CV_GOV_LITE);
    gb_done(); V.ok = 1;

    /* FG off for the session: found on the own flow. Then the game has motion vectors, not confirmed yet: the probe comes up, they are
       confirmed in its frames, and their own passes run */
    canvas_forget_pool(); arm_std_mv(); V.ok = 0; gs_mv_m = 0.f; cv_gov_reset();
    gov_cost(50000u, 50000u, 50000u, 33670u);
    for (int i = 0; !cv_gov_off_all; i++) { ASSERT(i < 2000); run_cost(); }
    for (int i = 0; i < 2000; i++) run_cost();
    ASSERT(cv_gov_off_all && cv_gov_tier == CV_GOV_OFF);
    log_clear();
    V.ok = 1; V.seeded = 1; __atomic_add_fetch(&V.gen, 2u, __ATOMIC_ACQ_REL); gs_mv_m = 0.5f;
    gov_cost(33670u, 33670u, 33670u, 33670u);
    for (int i = 0; i < 1500; i++) run_cost();
    printf("vectors while off for the session: tier %u, route %u, trusted %d\n", cv_gov_tier, cv_gov_route_id, gv_mvfg_trusted(V.gen));
    ASSERT(seen("the game has motion vectors now") && !cv_gov_off_all && gv_mvfg_trusted(V.gen) && cv_gov_route_id == 1u && cv_gov_tier == CV_GOV_FULL);
    printf("test_gov_route: PASS\n");
    return 0;
}
"""


def main() -> None:
    a = T.C_BODY.index("int main(int argc, char **argv)")
    b = T.C_BODY.index("    /* Optional CLI replay mode")
    assert a < b
    T.C_BODY = T.C_BODY[:a] + HELP + T.C_BODY[a:b] + MAIN
    bc = T.build_bin()
    r = subprocess.run([str(T.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=300)
    print(r.stdout[-6000:])
    if r.returncode:
        print(r.stderr[-1500:])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
