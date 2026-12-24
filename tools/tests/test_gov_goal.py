#!/usr/bin/env python3
"""GOVGOAL / WINEND: the budget governor (classic/source/canvas_live.h) of a game that is faster than its pairs.

The real cv_gov_sample runs closed loop: every tier has a frame time, the tier the governor picks decides the next one.
 - without FG a game counts only up to the goal: output rate / multiplier, or a slower lock (cv_gov_goal_us)
 - a tier that holds the goal is kept, FG is off for the one window only; what misses the goal still steps down a tier
 - a game that holds the output rate by itself, or is slower than the goal, is judged as before
 - a window without FG comes to its result when the game is slow without FG, or says why not
 - the player changes the lock: judged anew at once, whatever was known
"""
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("VCFG_TEST_OUT", str(HERE.parents[1] / "build" / "tests" / "gov_goal"))
sys.path.insert(0, str(HERE))
import test_gpu_governor as T  # noqa: E402

HELP = r"""
static int line_has(const char *a, const char *b)       /* a log line with a, and b behind it */
{
    const char *p = strstr(logbuf, a);
    if (!p) return 0;
    const char *q = strstr(p, b), *e = strchr(p, '\n');
    return q && (!e || q < e);
}
"""
MAIN = r"""
    static uint32_t rnd = 1u;
    #define RND(n) ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % (n)
    /* one scene: hz as the refresh, x(nm + 1), the frame times on tiers 0..2 and without FG */
    #define SCENE(f, l, c, o) do { ft[0] = (f); ft[1] = (l); ft[2] = (c); ft[3] = (o); } while (0)
    static uint32_t ft[4], jit = 250u; static uint64_t off_us, all_us; static uint32_t seen_t;
    static uint32_t gp = 5000u;                              /* the canvas on tier 0, us; tier 1 takes 3 ms less. The governor reads it (KNOWN) */
    #define PLAY(s) do { uint64_t e_ = sim_now + (uint64_t)(s) * 1000000ull; off_us = all_us = 0; seen_t = 0; \
        while (sim_now < e_) { uint32_t k_ = cv_gov_tier, d_ = ft[k_] + RND(2u * jit) - jit; seen_t |= 1u << k_; \
            sim_now += d_; all_us += d_; if (k_ == CV_GOV_OFF) off_us += d_; cv_gov_sample(sim_now, d_, k_ ? gp - 3000u : gp, 10u); } } while (0)
    #define FRESH(vb, nm) do { canvas_forget_pool(); arm_ownflow(); cv_gov_reset(); cv_gov_route_id = 0u; cv_gov_vb_us = (vb); \
        cv_gov_n_mids = (nm); cv_gov_pair_slots = (nm) + 1u; cv_gov_lock_fps = 0u; cv_gov_hold_now = 0u; log_clear(); } while (0)

    /* the goal */
    ASSERT(cv_gov_goal_us(8342u, 2u, 0u) == 16684u && cv_gov_goal_us(8342u, 3u, 0u) == 25026u && cv_gov_goal_us(8342u, 4u, 0u) == 33368u);
    ASSERT(cv_gov_goal_us(10000u, 2u, 0u) == 20000u && cv_gov_goal_us(16683u, 2u, 0u) == 33366u);
    ASSERT(cv_gov_goal_us(8342u, 2u, 40u) == 25000u && cv_gov_goal_us(8342u, 3u, 45u) == 25026u && cv_gov_goal_us(16683u, 2u, 45u) == 33366u);
    ASSERT(cv_gov_over_goal(12600u, 16684u, 2u) && !cv_gov_over_goal(16684u, 16684u, 2u) && !cv_gov_over_goal(16500u, 16684u, 2u));
    ASSERT(!cv_gov_over_goal(10000u, 16684u, 2u));       /* 100 fps alone: 120 shown is no quarter more */
    ASSERT(!cv_gov_over_goal(16683u, 33366u, 2u) && cv_gov_over_goal(22000u, 33366u, 2u));   /* 60 and 45 fps at 60 Hz */

    /* 120 Hz x2, 79 fps without FG: tier 0 makes 53, tier 1 holds 60. Off for one window only, tier 1 is kept at once */
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 12600u); PLAY(20);
    ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0 && !seen("window without FG"));
    SCENE(18900u, 16750u, 16700u, 12600u); PLAY(14);
    printf("over the goal: off %.2f s, tier %u\n%s", off_us / 1e6, cv_gov_tier, logbuf);
    ASSERT(cv_gov_tier == CV_GOV_LITE && off_us < 800000ull && seen("fps without FG count as 59.9") && !seen("(off)"));
    ASSERT(line_has("trial of tier 1: 59.", "(0 of 48 shown twice)") && line_has("trial of tier 1", ": fits, tier 1"));
    ASSERT(line_has("measured tier 0", "FG costs 2"));   /* 53 against 60, not the 56 of the window that still held the light scene */
    log_clear(); PLAY(300);
    ASSERT(off_us == 0 && !seen("one window without FG"));       /* on time on tier 1: no more windows, tier 0 only as a probe */
    ASSERT(seen("probe of tier 0") && seen("our cost, back, tier 1"));
    /* no tier quite holds 60 (57 on tier 1): still twice 57 shown against 79 */
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 12600u); PLAY(10);
    SCENE(18900u, 17600u, 17500u, 12600u); PLAY(300);
    printf("tier 1 at 57: off %.2f of %.0f s, tier %u\n", off_us / 1e6, all_us / 1e6, cv_gov_tier);
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us * 50u < all_us && !seen("(off)"));
    /* TENTH: 57 instead of 53 are 7 %: tier 0 stays (tier 1 did, "the pairs show a quarter more frames than the game alone") */
    ASSERT(cv_gov_tier == CV_GOV_FULL && line_has("trial of tier 1", "less than a tenth more frames than tier 0, back, tier 0"));
    /* 57 on tier 0 and 59 on tier 1: tier 1 held the goal within the noise and stayed; 3 %, so tier 0 stays now */
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 12600u); PLAY(10);
    SCENE(17500u, 17000u, 16900u, 12600u); PLAY(12);
    ASSERT(cv_gov_tier == CV_GOV_FULL && line_has("trial of tier 1", "no faster than tier 0, back, tier 0"));
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 12600u); PLAY(10);
    SCENE(17600u, 17550u, 17500u, 12600u); PLAY(300);
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us * 50u < all_us);

    /* x3 (goal 40) and x4 (goal 30) */
    for (uint32_t nm = 2u; nm <= 3u; nm++) {
        uint32_t g = (nm + 1u) * 8342u;
        FRESH(8342u, nm);
        SCENE(g, g, g, 12600u); PLAY(60);
        ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0);
        SCENE(g + g / 7u, g + 50u, g, 12600u); PLAY(60);                                /* TENTH: 3.5 ms are 10 % at x4, on the line */
        printf("x%u: off %.2f s, tier %u, %u windows\n", nm + 1u, off_us / 1e6, cv_gov_tier, cv_gov_meas_n);
        ASSERT(cv_gov_tier == CV_GOV_LITE && off_us < 1700000ull && !cv_gov_off_all);
    }
    /* a class left over from a start without FG: one window, then the pairs are what is held */
    FRESH(8342u, 2u);
    cv_gov_is60 = 1u;
    SCENE(25026u, 25026u, 25026u, 12600u); PLAY(120);
    printf("x3 after a fast start: off %.2f s, tier %u\n", off_us / 1e6, cv_gov_tier);
    ASSERT(cv_gov_tier == CV_GOV_FULL && off_us < 1700000ull && !cv_gov_is60);

    /* 60 Hz x2: 45 fps without FG count as 30, so 30 + 30 stays; a game that makes 60 there does not: off, as before */
    FRESH(16683u, 1u);
    SCENE(33366u, 33366u, 33366u, 22200u); PLAY(120);
    ASSERT(cv_gov_tier == CV_GOV_FULL && off_us < 1700000ull);
    FRESH(16683u, 1u);
    SCENE(20500u, 19500u, 19200u, 16683u); jit = 100u; PLAY(120); jit = 250u;
    ASSERT(cv_gov_tier == CV_GOV_OFF && !cv_gov_off_us);
    /* FREE60: the pairs are one or two refreshes long. A game of 45 fps alone fills the rest of the 60 with FG: 40 + 20, one look without FG and none
       after it. One that makes 60 alone does better without */
    cv_fill60 = 1u;
    FRESH(16683u, 1u);
    SCENE(25000u, 24000u, 23800u, 22200u); jit = 8000u; PLAY(120); PLAY(240);
    printf("FREE60, 45 alone, 40 + 20: tier %u, off %.2f s in the second 240\n", cv_gov_tier, off_us / 1e6);
    ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0 && !cv_gov_off_all);
    SCENE(17900u, 17700u, 17600u, 17500u); PLAY(60);                                  /* 56 + 4 against 57 */
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us < 1700000ull);
    SCENE(39000u, 33000u, 32500u, 24500u); log_clear(); PLAY(60);                                  /* 26 real frames because of FG: the cheaper tier. TENTH: at 27, 10 % in this jitter, tier 0 */
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us < 1700000ull && line_has("trial of tier 1", ": fits, tier 1"));
    FRESH(16683u, 1u);
    SCENE(19300u, 18900u, 18700u, 16683u); jit = 100u; PLAY(120);
    ASSERT(cv_gov_tier == CV_GOV_OFF);
    cv_gov_lock_fps = 45u;                                                            /* the lock is the rate to hold then: 45 + 15 is on time */
    FRESH(16683u, 1u); cv_gov_lock_fps = 45u;
    SCENE(22222u, 22222u, 22222u, 22222u); PLAY(120);
    ASSERT(cv_gov_tier == CV_GOV_FULL && off_us < 1700000ull);
    cv_fill60 = 0u; jit = 250u;
    /* 105 fps without FG at 120 Hz: the pairs show hardly more. It was off; OWN30 (the owner, 2026-12-24): off only with the game's own frames at 30 */
    FRESH(8342u, 1u);
    SCENE(18900u, 17900u, 17500u, 9500u); PLAY(60);
    ASSERT(cv_gov_tier != CV_GOV_OFF);
    /* 38 fps with FG against 79: 76 shown, it was off (OWN30). 29.4 fps are */
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 12600u); PLAY(10);
    SCENE(27000u, 26500u, 26300u, 12600u); PLAY(120); ASSERT(cv_gov_tier != CV_GOV_OFF && off_us * 20u < all_us);
    SCENE(34500u, 34000u, 34000u, 12600u); PLAY(120);
    printf("a real loss: off %.1f of %.0f s\n", off_us / 1e6, all_us / 1e6);
    ASSERT((seen_t >> CV_GOV_OFF & 1u) && off_us * 3u > all_us);

    /* a lighter scene, 57 on tier 1: the probe stays though it is not quite on time */
    SCENE(18900u, 17600u, 17500u, 12600u); PLAY(150); PLAY(60);
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us * 20u < all_us);
    /* off since a scene of 60 fps without FG and 29.4 with it (OWN30: it was 45), then a light one: the probe reads the rate of now */
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 16700u); PLAY(10);
    SCENE(34200u, 34000u, 34000u, 16700u); PLAY(24);
    ASSERT(cv_gov_tier == CV_GOV_OFF && !cv_gov_off_us);
    SCENE(18900u, 17600u, 17500u, 12600u); PLAY(40); PLAY(60);
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us * 20u < all_us);
    /* x3 at 29 fps on every tier against 79 alone. It was "off" until the scene got lighter; x3 was picked (by the player, or by Auto when x2 did
       not do), so it runs, and the cheaper tier has one short trial: it is no faster */
    FRESH(8342u, 2u);
    cv_gov_hfr60_on = 0;
    SCENE(34500u, 34400u, 34300u, 12600u); PLAY(30);
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us == 0 && !cv_gov_off_all && seen("tier 1 is tried") && seen("no faster than tier 0, back"));
    SCENE(25026u, 25026u, 25026u, 12600u); PLAY(90); PLAY(20);
    ASSERT(cv_gov_tier != CV_GOV_OFF && off_us == 0);
    cv_gov_hfr60_on = 1;

    /* a lock of 40 fps is the goal of x2 at 120 Hz: 40 + 40 is on time, 37 is late */
    FRESH(8342u, 1u);
    cv_gov_lock_fps = 40u;
    SCENE(25000u, 25000u, 25000u, 25000u); PLAY(60);
    ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0 && !seen("window without FG"));
    SCENE(28000u, 25050u, 25000u, 25000u); PLAY(30);                                   /* TENTH: it was 27.0 against 25.05 */
    ASSERT(cv_gov_tier == CV_GOV_LITE && seen("fits, tier 1"));

    /* the lock in the running game, 60 -> 40 -> 60: tier 0 makes 54, tier 1 makes 60. The right tier again within seconds */
    FRESH(8342u, 1u);
    #define AT60 do { cv_gov_lock_fps = 0u; cv_gov_pair_slots = 2u; SCENE(18500u, 16700u, 16700u, 16500u); } while (0)
    #define AT40 do { cv_gov_lock_fps = 40u; cv_gov_pair_slots = 3u; SCENE(25000u, 25000u, 25000u, 25000u); } while (0)
    AT60; PLAY(20); ASSERT(cv_gov_tier == CV_GOV_LITE);
    for (uint32_t i = 0; i < 4u; i++) {
        AT40; log_clear(); PLAY(25 + i * 20); ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0 && seen("the player's lock is 40 fps now"));
        AT60; log_clear(); PLAY(8); printf("the lock from 40 to 60: tier %u after 8 s, off %.2f s\n", cv_gov_tier, off_us / 1e6);
        ASSERT(cv_gov_tier == CV_GOV_LITE && off_us < 1000000ull && seen("the player's lock is 60 fps now"));
        log_clear(); PLAY(5 + i * 30); ASSERT(!seen("the player's lock"));
    }
    /* off for the session at one lock is not off at another one */
    FRESH(8342u, 1u); cv_gov_off_all = 1u; cv_gov_tier = CV_GOV_OFF; cv_gov_lock_fps = 30u; SCENE(33366u, 33366u, 33366u, 33366u); PLAY(20);
    ASSERT(cv_gov_tier == CV_GOV_FULL && !cv_gov_off_all);

    /* PICKED: x4 at 24 + 72 against 30 without FG (console 2026-12-22 / 23), no tier makes 30: tried, then kept for good, from the start and
       after a stretch of 60 + 60 with x2 */
    for (uint32_t c = 0; c < 6u; c++) {
        uint32_t nm = c & 1u ? 2u : 3u;
        cv_gov_hfr60_on = 0;                              /* as in the builds that go out */
        FRESH(8342u, nm); gp = 12000u;                    /* what x4 takes on the own flow there: a lower tier could help */
        if (c == 2u || c == 3u) { cv_gov_n_mids = 1u; cv_gov_pair_slots = 2u; SCENE(16700u, 16700u, 16700u, 16700u); PLAY(10); ASSERT(cv_gov_is60); cv_gov_n_mids = nm; cv_gov_pair_slots = nm + 1u; }
        if (nm == 3u) SCENE(42900u, 41700u, 41000u, 33000u); else SCENE(33400u, 32500u, 32000u, 25200u);
        if (c > 3u) ft[3] = 20200u;                       /* a game that is faster without FG */
        PLAY(300);
        printf("x%u too dear on every tier: off %.2f of %.0f s, tier %u, %u windows\n", nm + 1u, off_us / 1e6, all_us / 1e6, cv_gov_tier, cv_gov_meas_n);
        ASSERT(cv_gov_tier != CV_GOV_OFF && !cv_gov_off_all && !cv_gov_is60 && !seen("(off)") && !seen("made for 59."));
        ASSERT(off_us == 0 && !seen("window without FG") && line_has("its pairs are made for", "tier 1 is tried"));
        /* a scene in which tier 1 is enough, then a light one: tier 1 within 5 s, on time from there, and back to tier 0 */
        uint32_t g = (nm + 1u) * 8342u;
        cv_gov_reset(); log_clear(); SCENE(g, g, g, 33366u); PLAY(3);
        SCENE(g + g / 8u, g, g, 33366u); PLAY(7);                                       /* TENTH: 3 ms are 9 % at x4 */
        ASSERT(cv_gov_tier == CV_GOV_LITE && off_us == 0 && line_has("trial of tier 1", ": fits, tier 1"));
        SCENE(g, g, g, 33366u); PLAY(40); ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0);
        /* multiplier Auto can still take a larger one: that is its answer, the tier stays */
        cv_gov_more = 1u; log_clear(); SCENE(g + 6000u, g + 6000u, g + 6000u, 33366u); PLAY(60);
        ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0 && !seen("tier 1"));
        cv_gov_more = 0u; PLAY(10); ASSERT(seen("tier 1 is tried"));
    }
    gp = 5000u;
    /* Auto's x2 at 55 fps: it says whether the cheaper tier comes first. Then that one is tried at once, without a window without FG */
    FRESH(8342u, 1u); cv_gov_more = 1u;
    SCENE(16700u, 16700u, 16700u, 16683u); PLAY(10); SCENE(18900u, 16700u, 16700u, 16683u); PLAY(10);
    ASSERT(cv_gov_tier == CV_GOV_FULL && off_us == 0 && !seen("tier 1"));
    cv_gov_more = 2u; PLAY(5); cv_gov_more = 1u;
    ASSERT(cv_gov_tier == CV_GOV_LITE && off_us == 0 && line_has("trial of tier 1", ": fits, tier 1"));
    PLAY(60); ASSERT(off_us == 0 && all_us && seen("probe of tier 0"));                    /* on time: only the probes */
    FRESH(8342u, 1u); cv_gov_more = 1u;
    SCENE(16700u, 16700u, 16700u, 16683u); PLAY(10); SCENE(18900u, 18800u, 18800u, 18800u); cv_gov_more = 2u; PLAY(6);
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_bound == 1u && off_us == 0);               /* the game's own load: Auto's turn */
    cv_gov_more = 0u;
    /* a lock slower than the pairs is their rate: x3 under a lock of 30 is on time at 33.4 ms, late at 37 */
    FRESH(8342u, 2u); cv_gov_lock_fps = 31u; SCENE(32260u, 32260u, 32260u, 32260u); PLAY(40); ASSERT(cv_gov_tier == CV_GOV_FULL && !seen("tier 1"));
    SCENE(36000u, 32300u, 32300u, 32260u); PLAY(8); ASSERT(cv_gov_tier == CV_GOV_LITE);
    cv_gov_hfr60_on = 1;

    /* WINEND: 39 fps with FG, 31 without (the game's own limiter): the window ends with its numbers, FG stays, no more windows */
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 16700u); PLAY(10);
    SCENE(25400u, 25400u, 25400u, 32400u); PLAY(300);
    printf("slow without FG: off %.2f s, tier %u, %u windows\n", off_us / 1e6, cv_gov_tier, cv_gov_meas_n);
    ASSERT(seen("without FG 48 frames: 30.") && seen("measured tier 0") && cv_gov_tier == CV_GOV_FULL);
    ASSERT(cv_gov_free && off_us < 1700000ull && !seen("given up"));
    /* 30 fps with FG in the 30 fps class, 60 without: read as a game of 60, in the same window */
    FRESH(8342u, 1u);
    SCENE(35500u, 35500u, 35500u, 16700u); PLAY(9);
    ASSERT(seen("without FG 48 frames: ") && line_has("measured tier 0", "FG costs 18") && seen("(one tier down") && !seen("given up") && cv_gov_is60);
    /* what does end a window says so */
    FRESH(8342u, 1u);
    SCENE(16700u, 16700u, 16700u, 16700u); PLAY(10);
    SCENE(19000u, 19000u, 19000u, 16700u); while (!cv_gov_meas) PLAY(1);
    cv_gov_n_mids = 2u; PLAY(1);
    ASSERT(!cv_gov_meas && seen("given up: other output rate, multiplier or pair length (the last 24 frames, without FG: "));
    log_clear(); cv_gov_reset();
    ASSERT(!seen("given up"));                           /* nothing was running */
    FRESH(16683u, 1u);
    SCENE(36500u, 36500u, 36500u, 16683u); while (!cv_gov_meas) PLAY(1);
    PLAY(1);
    ASSERT(!cv_gov_meas && seen("given up: the game's own rate changed (the last 24 frames, without FG: "));
    printf("test_gov_goal: PASS\n");
    return 0;
}
"""


def main() -> None:
    a = T.C_BODY.index("int main(int argc, char **argv)")
    b = T.C_BODY.index("    /* Optional CLI replay mode")
    T.C_BODY = T.C_BODY[:a] + HELP + T.C_BODY[a:b] + MAIN
    assert a < b
    bc = T.build_bin()
    r = subprocess.run([str(T.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=300)
    print(r.stdout[-6000:])
    if r.returncode:
        print(r.stderr[-1500:])
        raise SystemExit(1)
    src = (T.ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
    assert src.count("cv_gov_lock_fps = player_lock() < FPS_LOCK_MAX ? (uint32_t)player_lock() : 0u;") == 1


if __name__ == "__main__":
    main()
