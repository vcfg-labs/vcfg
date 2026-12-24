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
Console 2026-12-24, the same title at x3: 4.8 s without the net for an answer that was known (11 ms late, all of our canvas takes 8).
 - one tier below FULL, one trial of it, over after 24 frames when it is clearly late
 - no trial when the time the tier can save is known not to do: all of our canvas, what an earlier trial at this multiplier showed, what
   FG costs at all
 - the way back up counts the time on time: a window a little over the line takes nothing off it
 - FULL is left, and a probe of it fails, when it is late beyond felt and the noise. One window over the line by the noise of the scene
   threw a net out that fits (29.0 fps of 30 on average), for minutes
 - the tier below is on time or it is not: a window without FG has a say the first time only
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
static uint32_t ft[4], gp = 9400u, less = 2400u; static uint64_t at[4]; static uint32_t rnd = 1u;   /* the canvas on FULL, what LITE takes less */
static void scene(uint32_t f, uint32_t l, uint32_t c, uint32_t o) { ft[0] = f; ft[1] = l; ft[2] = c; ft[3] = o; }
static void play(uint32_t s)                 /* s seconds; at[]: the time on each tier */
{
    uint64_t end = sim_now + s * 1000000ull;
    memset(at, 0, sizeof(at));
    while (sim_now < end) {
        uint32_t t = cv_gov_tier, d = ft[t] + ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 3000u - 1500u;
        sim_now += d; at[t] += d;
        cv_gov_sample(sim_now, d, t ? gp - less : gp, 10u);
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
    ASSERT(OFF_NET() < 1000000ull && at[2] == 0);                   /* ONETIER: one trial, over in its first block (it took 5.1 s) */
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
    /* faster, not on time: the net (ONETIER: here were two cases with a CHEAP that is faster than LITE. There is none) */
    fresh(3u, 1u, 90u);
    scene(37900u, 35900u, 34950u, 33367u); play(12); ASSERT(cv_gov_tier == CV_GOV_FULL && at[1] > 0 && at[2] == 0);
    /* x2 picked by hand, 60 fps without FG: the same rule in the way over a window without FG */
    fresh(1u, 1u, 90u);
    scene(20500u, 16700u, 16700u, 16683u); play(15); ASSERT(cv_gov_tier == CV_GOV_LITE);
    /* 60 Hz, a game that makes 27.8 fps without FG: LITE costs it nothing, but the pairs are not on time with it. Late all the same, so with the net */
    fresh(1u, 1u, 90u); cv_gov_vb_us = 16683u;
    scene(40500u, 36500u, 36400u, 36000u); play(20);
    printf("late without FG too: tier %u, %.1f s without the net\n", cv_gov_tier, OFF_NET() / 1e6);
    ASSERT(cv_gov_tier == CV_GOV_FULL && OFF_NET() < 4500000ull);
    ASSERT(OFF_NET() == 0 && seen("one tier down the pairs are late as well"));   /* KNOWN: a tier is not faster than no FG */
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
    ASSERT(tries <= 3u && lost < 3000000ull);                       /* 11 s before the short trial */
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
    /* KNOWN. 11 ms late at x3 with a canvas of 7.8 ms: no tier below can do it, none is tried; one line in the log */
    fresh(2u, 1u, 90u); gp = 7840u; less = 2040u;
    scene(36000u, 33700u, 33700u, 33000u); play(120);
    ASSERT(OFF_NET() == 0 && at[3] == 0 && seen("tier 1 would be late too, not tried"));
    log_clear(); play(300); ASSERT(OFF_NET() == 0 && !logbuf[0]);
    /* lighter, 6.5 ms late: possible, tried once: it takes off 2.3 */
    scene(31500u, 29200u, 29200u, 25000u); play(120); ASSERT(OFF_NET() > 0 && OFF_NET() < 1000000ull && cv_gov_tier == CV_GOV_FULL);
    /* lighter still, 5.3 ms late: known, at most after one more short look (the window before a trial can hold frames of the heavier scene, the
       gain reads too large then: the error on the safe side). Another multiplier and back, every time a new governor: known as well */
    scene(30300u, 28000u, 28000u, 25000u); play(300); ASSERT(OFF_NET() < 1000000ull); play(300); ASSERT(OFF_NET() == 0);
    for (uint32_t i = 0; i < 3u; i++) {
        cv_gov_reset(); cv_gov_n_mids = 3u; cv_gov_pair_slots = 4u; scene(38300u, 36000u, 36000u, 25000u); play(20);
        ASSERT(i ? OFF_NET() == 0 : OFF_NET() > 0);
        cv_gov_reset(); cv_gov_n_mids = 2u; cv_gov_pair_slots = 3u; scene(30300u, 28000u, 28000u, 25000u); play(20); ASSERT(OFF_NET() == 0);
    }
    /* 2.5 ms late: it does, and stays */
    cv_gov_reset(); scene(27500u, 25200u, 25200u, 25000u); play(20); ASSERT(cv_gov_tier == CV_GOV_LITE);
    /* the own flow of the same title has its own numbers, a new pool none, and an estimated canvas time says nothing */
    cv_gov_reset(); cv_gov_route_id = 0u; scene(30300u, 28000u, 28000u, 25000u); play(20); ASSERT(OFF_NET() > 0);
    fresh(2u, 1u, 90u); scene(30300u, 28000u, 28000u, 25000u); play(20); ASSERT(OFF_NET() > 0);
    fresh(2u, 1u, 90u); uint32_t rate = cv_rate; cv_rate = 0u; scene(36000u, 33700u, 33700u, 33000u); play(20); ASSERT(OFF_NET() > 0); cv_rate = rate;
    gp = 9400u; less = 2400u;
    /* a tier that is on time, just: 80 trials, none ends early or as late (the frames are 1.5 ms to and fro) */
    for (uint32_t i = 0; i < 80u; i++) {
        fresh(3u, i & 1u, 90u);
        scene(37000u, 34300u, 34300u, 33367u); play(14); ASSERT(cv_gov_tier == CV_GOV_LITE && seen("(0 of 96 shown twice)"));
    }

    /* on time on LITE, one window in three a little over the line of the probe: the net is asked for again (console 2026-12-24: 25 s and 24 s
       without a question). On time all the way: after 15 s, as before */
    for (uint32_t c = 0; c < 3u; c++) {
        fresh(1u, 1u, c == 2u ? 0u : 90u); cv_gov_pair_slots = 4u;            /* c 2: with the net late means FULL at once */
        scene(36500u, 33400u, 33400u, 33000u); while (cv_gov_tier != CV_GOV_LITE || cv_gov_trial) play(1);
        uint64_t t0 = sim_now; log_clear();
        for (uint32_t s = 0; s < 120u && !seen("probe tier 1 -> 0"); s++) {      /* c 1: 4 of 10 s over it; c 2: late, that does start anew */
            ft[1] = c && s % (c + 9u) >= 6u + 2u * (c - 1u) ? (c == 2u ? 35300u : 34170u) : 33400u; play(1);
        }
        printf("%s: probe after %.0f s\n", c == 0 ? "on time" : c == 1u ? "a little over the line now and then" : "late now and then", (sim_now - t0) / 1e6);
        if (c == 0u) ASSERT(sim_now - t0 >= 12000000ull && sim_now - t0 <= 20000000ull && seen("probe tier 1 -> 0"));
        if (c == 1u) ASSERT(sim_now - t0 <= 40000000ull && seen("probe tier 1 -> 0"));
        if (c == 2u) ASSERT(!seen("probe tier 1 -> 0"));
    }
    /* on time on LITE, 29.4 fps, and 31 in the window without FG: "our cost, 2 ms", and back to 27.5 fps it was (console 2026-12-24: 29.3 and 30.7) */
    fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u;
    scene(36400u, 34050u, 34050u, 32000u); play(20); ASSERT(cv_gov_tier == CV_GOV_LITE && at[3] > 0 && seen("trial of tier 1") && seen("fits, tier 1"));
    /* later in the session: the same question, without FG off for it */
    scene(33400u, 33400u, 33400u, 32500u); play(60); ASSERT(cv_gov_tier == CV_GOV_FULL);
    scene(36400u, 34050u, 34050u, 32500u); play(60); ASSERT(cv_gov_tier == CV_GOV_LITE && at[3] == 0 && at[0] < 20000000ull);
    /* the probe of FULL begins in a heavy second, 28.7 fps, and FULL makes 29.3 behind it: kept, not given up for those 24 frames */
    uint32_t kept = 0;
    for (uint32_t i = 0; i < 24u; i++) {
        fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u; (void)cv_gov_down(CV_GOV_LITE, sim_now);
        scene(34900u, 33400u, 33400u, 33000u); while (!cv_gov_probing) play(1);
        while (cv_gov_probing && cv_gov_nblk < 1u) { uint32_t d = 34150u + ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 1500u; sim_now += d; cv_gov_sample(sim_now, d, gp, 10u); }
        ft[0] = 34150u; play(4); kept += cv_gov_tier == CV_GOV_FULL && !cv_gov_probing;
    }
    printf("a probe that begins in a heavy second: kept %u of 24\n", kept); ASSERT(kept >= 16u);
    /* 20 minutes on a scene that is never the same for 2 s, LITE on time. FULL 1.2 ms late on average, under felt (1.4): it is the net's (a third of the
       time it was, and 7 s in 10 minutes without FG). 2.7 ms: it is not */
    for (uint32_t c = 0; c < 2u; c++) {
        uint64_t net = 0, all = 0, off = 0;
        for (uint32_t seed = 1u; seed <= 6u; seed++) {
            fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u; rnd = seed * 7919u;
            for (uint32_t i = 0; i < 600u; i++) {
                uint32_t s = ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 700u;
                scene((c ? 35718u : 34218u) + s, 33118u + s, 33118u + s, 32418u + s); play(2);
                net += at[0]; off += at[3]; all += at[0] + at[1] + at[2] + at[3];
            }
        }
        printf("FULL %s: the net %.0f %% of the time, no FG %.1f s in 10 minutes\n", c ? "2.7 ms late" : "1.2 ms late on average", 100.0 * net / all, 600.0 * off / all);
        ASSERT(c ? net * 10u < all : net * 10u > all * 8u);
        ASSERT(off * 300u < all);
    }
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
