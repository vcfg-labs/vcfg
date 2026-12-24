#!/usr/bin/env python3
"""NETPICTURE (classic/source/canvas_live.h): the net's picture goes before two frames per second.

On the game's vectors only tier FULL has the net. Console 2026-12-23, 1080p, 120 Hz x4: 26.4 fps on FULL, 28.1 on tier 1, 29.9 asked for. Tier 1
was "measurably faster" and stayed for 37 s, with doubles in every turn. The real cv_gov_sample runs closed loop with frame times per tier.
 - a tier without the net stays only when the pairs are on time with it
 - no new try before the scene is lighter than where such a tier was late as well
 - on time without the net, then late: the net comes back at once, not after a probe
 - vectors without the net, as before: faster is kept
 - the own flow: the same rule for its FULL tier (console 2026-12-24, 1080p, 120 Hz x3: 33.5 fps on FULL, 36.7 on LITE, 39.9 asked for: LITE
   was kept, with a doubled face in every fast turn). As before in the 60 fps class; the 2.36 tier is in test_c236tier
"""
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("VCFG_TEST_OUT", str(HERE.parents[1] / "build" / "tests" / "gov_picture"))
sys.path.insert(0, str(HERE))
import test_gpu_governor as T  # noqa: E402

HELP = r"""
static uint32_t ft[4]; static uint64_t at[4]; static uint32_t rnd = 1u;
static void scene(uint32_t f, uint32_t l, uint32_t c, uint32_t o) { ft[0] = f; ft[1] = l; ft[2] = c; ft[3] = o; }
static void play(uint32_t s)                 /* s seconds; at[]: the time on each tier */
{
    uint64_t end = sim_now + s * 1000000ull;
    memset(at, 0, sizeof(at));
    while (sim_now < end) {
        uint32_t t = cv_gov_tier, d = ft[t] + ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 3000u - 1500u;
        sim_now += d; at[t] += d;
        cv_gov_sample(sim_now, d, 9400u, 10u);
    }
}
static void fresh(uint32_t nm, uint32_t route, uint32_t net)
{
    canvas_forget_pool(); arm_ownflow(); cv_gov_reset(); cv_gov_route_id = route; cv_gov_net = net; cv_gov_vb_us = 8342u;
    cv_gov_n_mids = nm; cv_gov_pair_slots = nm + 1u; cv_gov_lock_fps = 0u; cv_gov_hold_now = 0u; log_clear();
}
"""
MAIN = r"""
    #define OFF_NET() (at[1] + at[2])
    /* the owner's scene: 5 s of trials, then the net for good */
    fresh(3u, 1u, 90u);
    scene(37900u, 35600u, 35500u, 33367u); play(20);
    printf("26.4 / 28.1 / 28.2 fps: tier %u, %.1f s without the net\n%s", cv_gov_tier, OFF_NET() / 1e6, logbuf);
    ASSERT(cv_gov_tier == CV_GOV_FULL && OFF_NET() > 0 && OFF_NET() < 7000000ull && at[3] == 0 && seen("the net is a better picture"));
    play(900); ASSERT(OFF_NET() == 0);                              /* as heavy as it was: not tried again */
    /* the scene gets lighter: tried again, LITE is on time and stays, the probe finds FULL still too dear */
    scene(35600u, 33367u, 33367u, 33367u); play(300);
    printf("28.1 fps, on time on LITE: tier %u\n", cv_gov_tier);
    ASSERT(at[1] > 100000000ull && at[3] == 0);
    /* heavier again, late on LITE as well: the net is back within a long window, and stays */
    while (cv_gov_tier != CV_GOV_LITE || cv_gov_probing || cv_gov_trial) play(1);
    log_clear(); scene(39000u, 36800u, 36700u, 33367u); play(5);
    ASSERT(cv_gov_tier == CV_GOV_FULL && seen("late, and without the net"));
    play(600); ASSERT(OFF_NET() == 0);
    /* each tier is faster than the one before, none is on time: the net */
    fresh(3u, 1u, 90u);
    scene(37900u, 35900u, 34950u, 33367u); play(12); ASSERT(cv_gov_tier == CV_GOV_FULL && at[2] > 0);
    /* only CHEAP is on time: kept */
    fresh(3u, 1u, 90u);
    scene(37900u, 35600u, 33367u, 33367u); play(12); ASSERT(cv_gov_tier == CV_GOV_CHEAP);
    /* x2 picked by hand, 60 fps without FG: the same rule in the way over a window without FG */
    fresh(1u, 1u, 90u);
    scene(16700u, 16700u, 16700u, 16683u); play(10);
    scene(20500u, 18900u, 16700u, 16683u); play(15); ASSERT(cv_gov_tier == CV_GOV_CHEAP);
    /* 60 Hz, a game that makes 27.8 fps without FG: LITE costs it nothing, but the pairs are not on time with it. Late all the same, so with the net */
    fresh(1u, 1u, 90u); cv_gov_vb_us = 16683u;
    scene(40500u, 36500u, 36400u, 36000u); play(20);
    printf("late without FG too: tier %u, %.1f s without the net\n", cv_gov_tier, OFF_NET() / 1e6);
    ASSERT(cv_gov_tier == CV_GOV_FULL && OFF_NET() < 4500000ull);
    play(600); ASSERT(OFF_NET() == 0);
    /* half an hour that goes to and fro between a heavy scene and lighter ones, none of them on time without the net: tried a few times, not every
       one, two or four minutes */
    fresh(3u, 1u, 90u);
    uint64_t lost = 0; uint32_t tries = 0;
    for (uint32_t i = 0; i < 40u; i++) {
        static const uint32_t less[4] = { 0u, 1600u, 600u, 2300u };
        uint32_t d = less[i % 4u];
        scene(39500u - d, 37600u - d, 37500u - d, 33367u); log_clear(); play(45); lost += OFF_NET(); tries += OFF_NET() > 0;
    }
    printf("30 minutes of changing scenes: %.0f s without the net, %u tries\n", lost / 1e6, tries);
    ASSERT(tries <= 3u && lost < 20000000ull);
    /* a title without the net: faster is kept, as before. (The own flow was here too until its LITE was seen in fast turns: the next cases) */
    fresh(3u, 1u, 0u);
    scene(37900u, 35600u, 35500u, 33367u); play(10); ASSERT(cv_gov_tier == CV_GOV_LITE);
    /* the own flow, late on both tiers: x3 and x4 picked by hand, x2 and x3 of Auto, x2 by hand at 60 Hz (there over a window without FG) */
    static const struct { const char *name; uint32_t nm, more, vb, f, l, o; } own[5] = {
        { "x3",         2u, 0u,  8342u, 29850u, 27250u, 20200u }, { "x4",         3u, 0u,  8342u, 37900u, 35600u, 30000u },
        { "Auto at x2", 1u, 2u,  8342u, 22000u, 18600u, 16683u }, { "Auto at x3", 2u, 2u,  8342u, 29850u, 27250u, 20200u },
        { "x2, 60 Hz",  1u, 0u, 16683u, 37000u, 35000u, 33367u } };
    for (uint32_t i = 0; i < 5u; i++) {
        fresh(own[i].nm, 0u, i & 1u ? 90u : 0u); cv_gov_more = own[i].more; cv_gov_vb_us = own[i].vb;
        scene(own[i].f, own[i].l, own[i].l, own[i].o); play(20);
        printf("own flow, %s: tier %u, %.1f s on LITE\n", own[i].name, cv_gov_tier, at[1] / 1e6);
        ASSERT(cv_gov_tier == CV_GOV_FULL && at[1] > 0 && at[1] < 4500000ull && at[2] == 0 && seen("the full own flow is a better picture"));
        play(900); ASSERT(at[1] == 0 && at[3] == 0);
        /* lighter: tried again, on time, stays; heavier: FULL again within a long window */
        scene(own[i].f - 1700u, own[i].nm == 1u ? own[i].o : own[i].nm == 2u ? 25025u : 33367u, 0u, own[i].o); play(300);
        ASSERT(at[1] > 100000000ull);
        while (cv_gov_tier != CV_GOV_LITE || cv_gov_probing || cv_gov_trial) play(1);
        log_clear(); scene(own[i].f + 1000u, own[i].l + 1000u, 0u, own[i].o); play(5);
        ASSERT(cv_gov_tier == CV_GOV_FULL && seen("late, and without the full own flow"));
        play(600); ASSERT(at[1] == 0);
        cv_gov_more = 0u;
    }
    /* what was found there is not known on the vectors of the same title, and is again when they are gone */
    int32_t found = cv_gov_net_late; ASSERT(found > 0);
    cv_gov_route(1u); for (int i = 0; i < 30; i++) cv_gov_route(1u);
    ASSERT(cv_gov_net_late == 0);
    cv_gov_route(0u); for (int i = 0; i < 30; i++) cv_gov_route(0u);
    ASSERT(cv_gov_net_late == found);
    /* the 60 fps class on the own flow keeps its ladder: LITE that costs the game nothing stays, a LITE that does goes on to OFF */
    fresh(1u, 0u, 0u); scene(20500u, 17500u, 0u, 17200u); play(12); printf("60 fps class: tier %u\n", cv_gov_tier); ASSERT(cv_gov_is60 && cv_gov_tier == CV_GOV_LITE);
    fresh(1u, 0u, 0u); scene(24000u, 22500u, 0u, 16683u); play(12); ASSERT(cv_gov_tier == CV_GOV_OFF);
    /* a setting has changed (main.c auto_mult_frame): judged anew, tried anew */
    fresh(3u, 1u, 90u);
    scene(37900u, 35600u, 35500u, 33367u); play(20); ASSERT(cv_gov_net_late > 0);
    cv_gov_reset(); ASSERT(cv_gov_tier == CV_GOV_FULL && !cv_gov_net_late && !cv_gov_meas_backoff);
    /* the full tier could not even finish before the game's next flip: the usual pause for a probe, not back at once */
    canvas_forget_pool(); arm_std_mv(); log_clear();
    for (int i = 0; i < 6 && cv_gov_tier == CV_GOV_FULL; i++) gb_frame(1, 33367u);
    ASSERT(cv_gov_tier == CV_GOV_LITE && seen("4 gpu_busy_skips") && cv_gov_net_lost());
    gb_done(); scene(37900u, 36800u, 36700u, 36600u); play(12); ASSERT(at[0] == 0);
    play(60); ASSERT(cv_gov_tier == CV_GOV_FULL);
    /* the same while Auto keeps the governor from trying anything: 15 s, the pause of every probe */
    canvas_forget_pool(); arm_std_mv();
    for (int i = 0; i < 6 && cv_gov_tier == CV_GOV_FULL; i++) gb_frame(1, 33367u);
    gb_done(); cv_gov_more = 1u; play(12); ASSERT(at[0] == 0 && cv_gov_tier == CV_GOV_LITE);
    play(8); ASSERT(cv_gov_tier == CV_GOV_FULL && at[1] < 7000000ull); cv_gov_more = 0u;
    /* the build says which titles have the net, on every tier */
    canvas_forget_pool(); arm_std_mv(); ASSERT(cv_gov_net == 90u && cv_gov_net_lost());
    (void)cv_gov_down(CV_GOV_LITE, sim_now); cv_gov_net = 0u; for (int i = 0; i < 4; i++) run_one(33367u, 5300u, 8000u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_net == 90u);
    V.ok = 0; for (int i = 0; i < 4; i++) run_one(33367u, 5300u, 8000u, 0.f); ASSERT(!cv_gov_net_lost());
    printf("test_gov_picture: PASS\n");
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
