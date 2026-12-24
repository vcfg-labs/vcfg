#!/usr/bin/env python3
"""TENTH (classic/source/canvas_live.h): the picture goes before a frame or two per second.

Below tier FULL the pictures of a fast turn are doubled and torn: on the game's vectors without the net, on the own flow with its light passes.
A lighter tier is kept only when it buys the game a tenth more own frames, at every multiplier and from every source (decision 2026-12-24).
The real cv_gov_sample runs closed loop with frame times per tier; the console's numbers are in the table.
 - KNOWN: no trial when the time the lighter tier can take off is no tenth: the game is less late than that, our canvas takes less, a trial has
   shown it. The answer dies with what it was measured under, and after five minutes; a trial spoiled by the scene leaves none
 - a clear no ends a trial after 24 frames; at x2 a window without FG has a say the first time only
 - FULL is asked for again after 15 s on the lighter tier, on time or late, the pause doubling while the answer is no
 - on the line FULL stays: a change in 30 s at the most, a minute behind a kept probe unless the scene gets heavier
 - ALONE (review 16): what the game makes without FG is known as long as its scene lasts, not for the rest of the session
 - OFFLINE (review 16): the rule chooses between FULL and LITE. FG goes off only for a LITE that is later than felt beyond the noise
 - OWN30 (the owner, 2026-12-24): where the rate to hold is over 30 FG goes off only when the game's own frames with it are at 30, whatever the
   way into OFF. It was: later than 1/24, 57.5 fps of 60. For a game that makes more than 60 alone: when the pairs show no more than it does. And
   when all pairs are copies of the real frame
 - OFFUP (review 17): from OFF the governor asks again after its pause, in every class, and seldom when the answer stays no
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
static uint32_t ft[4], gp = 9400u, less = 2400u; static uint64_t at[4]; static uint32_t rnd = 1u, follow, slow_n, fast_n;   /* the canvas on FULL, what LITE takes less */
static void scene(uint32_t f, uint32_t l, uint32_t c, uint32_t o) { ft[0] = f; ft[1] = l; ft[2] = c; ft[3] = o; }
static void play(uint32_t s)                 /* s seconds; at[]: the time on each tier */
{
    uint64_t end = sim_now + s * 1000000ull;
    memset(at, 0, sizeof(at));
    while (sim_now < end) {
        uint32_t t = cv_gov_tier, d = ft[t] + ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 3000u - 1500u;
        sim_now += d; at[t] += d;
        if (follow) {   /* main.c: 16 frames over 26.5 ms end the pairs of 2 refreshes, 8 under 21.5 bring them back */
            slow_n = d > 26500u ? slow_n + 1u : 0u; fast_n = d < 21500u ? fast_n + 1u : 0u;
            if (slow_n >= 16u) cv_gov_pair_slots = 4u; else if (fast_n >= 8u) cv_gov_pair_slots = 2u;
        }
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
    #define LIGHT() (at[1] + at[2])
    /* tier 0 / tier 1 / without FG in us; keep: tier 1 buys a tenth. own flow: source 0 */
    static const struct { const char *name; uint32_t nm, src, net, more, vb, slots, f, l, o; int keep; } c[] = {
        { "the net, x4: 26.4 and 28.1 fps (23.12)",             3u, 1u, 90u, 0u,  8342u, 4u, 37900u, 35600u, 33367u, 0 },
        { "vectors without the net, the same",                  3u, 1u,  0u, 0u,  8342u, 4u, 37900u, 35600u, 33367u, 0 },
        { "own flow, x3: 33.5 and 36.7 (24.12)",                2u, 0u,  0u, 0u,  8342u, 3u, 29850u, 27250u, 20200u, 0 },
        { "own flow, x4: 27.6 and 29.0 (24.12)",                3u, 0u,  0u, 0u,  8342u, 4u, 36230u, 34480u, 32000u, 0 },
        { "the net, x2 of a game of 30: 28.7 and 29.8 (24.12)", 1u, 1u, 90u, 0u,  8342u, 4u, 34840u, 33560u, 32700u, 0 },
        { "own flow, x2 at 60 Hz: 27.0 and 28.6",               1u, 0u,  0u, 0u, 16683u, 2u, 37000u, 35000u, 33367u, 0 },
        { "the net, x2 at 60 Hz, 27.8 without FG",              1u, 1u, 90u, 0u, 16683u, 2u, 38900u, 36500u, 36000u, 0 },
        { "Auto at x2, 45 and 54 fps",                          1u, 0u,  0u, 2u,  8342u, 2u, 22000u, 18600u, 16683u, 1 },
        { "the net, x4, slowed down: 25 and 29.5",              3u, 1u, 90u, 0u,  8342u, 4u, 40000u, 33900u, 33367u, 1 },
        { "own flow, x3, slowed down, late on both: 28 and 33", 2u, 0u,  0u, 0u,  8342u, 3u, 35700u, 30300u, 25000u, 1 },
        { "the net, x2 of a game of 30, slowed down: 26 and 30",1u, 1u, 90u, 0u,  8342u, 4u, 38500u, 33400u, 33000u, 1 },
        { "the 60 fps class: 53 and 57",                        1u, 0u,  0u, 0u,  8342u, 2u, 18900u, 17600u, 17400u, 0 },
        { "the 60 fps class, slowed down: 49 and 57",           1u, 0u,  0u, 0u,  8342u, 2u, 20500u, 17500u, 17200u, 1 },
    };
    for (uint32_t i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        fresh(c[i].nm, c[i].src, c[i].net); cv_gov_more = c[i].more; cv_gov_vb_us = c[i].vb; cv_gov_pair_slots = c[i].slots;
        scene(c[i].f, c[i].l, c[i].l, c[i].o); play(25);
        double first = LIGHT() / 1e6, off = at[3] / 1e6; ASSERT(at[2] == 0 && at[3] < 1800000ull && (!at[3] || c[i].nm == 1u));   /* one window without FG, x2 */
        play(900);
        printf("%-56s tier %u, the lighter one %.1f s of the first 25, then %.1f %%; no FG %.1f s, then %.1f\n", c[i].name, cv_gov_tier, first, LIGHT() / 9e6, off, at[3] / 1e6);
        if (c[i].keep) ASSERT(LIGHT() > 850000000ull && at[3] < 5000000ull);
        else ASSERT(cv_gov_tier == CV_GOV_FULL && first < 3.5 && LIGHT() < 11000000ull && at[3] < 6000000ull);   /* ALONE: a window every five minutes (was: 5 s, and one for ever) */
        cv_gov_more = 0u;
    }
    /* OWN30: the game's own frames with FG on either tier, 10 min each, both sources, and pairs whose length follows the rate. It was OFF for 24.0 / 22.5
       ms, 42 and 44 fps: that is FULL now, by the owner's word */
    static const struct { const char *name; uint32_t lock, goal, alone; } g30[10] = { { "60 -> 120", 0u, 16700u, 16700u }, { "60 -> 120, 79 alone", 0u, 16700u, 12600u },
        { "lock 55", 55u, 18182u, 18182u }, { "lock 45", 45u, 22222u, 22222u }, { "lock 35", 35u, 28571u, 28571u }, { "no limit, 42 alone", 0u, 23800u, 23800u },
        { "no limit, 50 alone", 0u, 20000u, 20000u }, { "60 -> 120, Auto at x2", 0u, 16700u, 16700u }, { "no limit, 33 alone", 0u, 30303u, 30303u },
        { "60 -> 120, 33 alone", 0u, 16700u, 30303u } };   /* CUSA18723 with its limit off, console 2026-12-24 */
    static const uint32_t fps30[11] = { 58u, 56u, 52u, 45u, 40u, 35u, 31u, 30u, 28u, 26u, 24u };
    for (uint32_t k = 0; k < 10u; k++) for (uint32_t i = 0; i < 11u; i++) for (uint32_t v = 0; v < 4u; v++) {
        uint32_t own = 1000000u / fps30[i], lite = v & 2u ? own - own / 33u : own;   /* LITE 3 % faster, or no faster */
        if (own <= g30[k].goal) continue;
        fresh(1u, v & 1u, 90u); cv_gov_pair_slots = 2u; cv_gov_lock_fps = g30[k].lock; rnd = 1u + v; follow = v >> 1; cv_gov_more = k == 7u ? 2u : 0u;
        if (own >= 40000u || (own >= 2u * g30[k].alone && lite < 2u * g30[k].alone / 100u * 103u)) lite = own;   /* 3 % faster is the line itself: either answer is right there */
        scene(g30[k].goal, g30[k].goal, 0u, g30[k].alone); play(10); log_clear(); scene(own, lite, 0u, g30[k].alone); play(120);
        uint32_t t1 = cv_gov_probing ? cv_gov_trial_from : cv_gov_tier; uint64_t o1 = at[3]; play(600);
        uint32_t t2 = cv_gov_probing ? cv_gov_trial_from : cv_gov_tier;
        int on = own < 40000u && (k == 7u || own < 2u * g30[k].alone);                            /* over 25, and more shown than the game alone (Auto never looks) */
        if (!v || (t2 == CV_GOV_OFF) == on) printf("OWN30 %-20s %u fps with FG: tier %u after 2 minutes, then %u, no FG %.1f %% of 10 min\n", g30[k].name, fps30[i], t1, t2, at[3] / 6e6);
        if (on) ASSERT(t2 != CV_GOV_OFF && o1 < 4000000ull && at[3] < 8000000ull && !seen("(off)"));
        else ASSERT(t1 == CV_GOV_OFF && t2 == CV_GOV_OFF && at[3] > 540000000ull);
        follow = 0u; cv_gov_lock_fps = 0u; cv_gov_more = 0u;
    }
    /* the pairs against a game over 60: 79 alone, 38 is off, 45 stays; 105 alone, 50 is off, 53 stays. From OFF it takes a twelfth more */
    static const uint32_t over[4][3] = { { 12658u, 26316u, 0u }, { 12658u, 22222u, 1u }, { 9524u, 20000u, 0u }, { 9524u, 18868u, 1u } };
    for (uint32_t i = 0; i < 16u; i++) {
        const uint32_t *o = over[i % 4u];
        fresh(1u, i >> 2 & 1u, 90u); cv_gov_pair_slots = 2u; rnd = 1u + i; scene(16700u, 16700u, 0u, o[0]); play(10); log_clear(); scene(o[1], o[1], 0u, o[0]); play(120); play(600);
        if (i < 4u) printf("%.0f alone, %.0f with FG: tier %u, no FG %.1f %% of 10 min\n", 1e6 / o[0], 1e6 / o[1], cv_gov_tier, at[3] / 6e6);
        ASSERT(o[2] ? cv_gov_tier != CV_GOV_OFF && at[3] < 8000000ull : at[3] > 540000000ull && cv_gov_off_why == CV_GOV_WHY_ALONE && seen("the game alone shows more"));
    }
    /* an old number of a window without FG does not count: nothing is measured for this alone, the 30 decides */
    cv_gov_nofg_us = 12658u; cv_gov_nofg_t = sim_now - 61000000ull; ASSERT(cv_gov_own_line() == CV_GOV_FLOOR_US);
    cv_gov_nofg_t = sim_now; ASSERT(cv_gov_own_line() == 25316u);
    /* CUSA18723 without its limit, 33 alone: 29.6 + 29.6 stays, 24 + 24 is off, from OFF it takes 27. A game of 60: 29 + 29 shows less than it does alone */
    cv_gov_nofg_us = 30303u; ASSERT(!cv_gov_at_line(33784u, 0u) && !cv_gov_at_line(39900u, 0u) && cv_gov_at_line(41000u, 0u) == CV_GOV_WHY_25 && cv_gov_back_line() == 40000u / 13u * 12u);
    cv_gov_nofg_us = 16700u; ASSERT(!cv_gov_at_line(32258u, 0u) && cv_gov_at_line(34483u, 0u) == CV_GOV_WHY_ALONE && cv_gov_at_line(41000u, 0u) == CV_GOV_WHY_25);
    /* OWN30: not for two bad blocks. The trial of LITE begins with 48 frames at 29 fps and goes on at 36: 32 over the long window, FG stays */
    fresh(1u, 1u, 90u); cv_gov_pair_slots = 2u; scene(16700u, 16700u, 0u, 16700u); play(10); scene(34500u, 34500u, 0u, 16700u);
    while (cv_gov_trial != 2u) { sim_now += ft[cv_gov_tier]; cv_gov_sample(sim_now, ft[cv_gov_tier], gp, 10u); }
    for (int i = 0; i < 96; i++) { uint32_t d = i < 48 ? 34500u : 27700u; sim_now += d; cv_gov_sample(sim_now, d, gp - less, 10u); ASSERT(cv_gov_tier != CV_GOV_OFF); }
    /* the gap at 25, a lock of 45: off at 23.8, not back for 26.3, back for 27.8 and it stays */
    fresh(1u, 1u, 90u); cv_gov_pair_slots = 2u; cv_gov_lock_fps = 45u; scene(22222u, 22222u, 0u, 22222u); play(10); scene(42000u, 42000u, 0u, 22222u); play(100);
    ASSERT(cv_gov_tier == CV_GOV_OFF || cv_gov_trial_from == CV_GOV_OFF);
    scene(38000u, 38000u, 0u, 22222u); play(600); ASSERT(at[3] > 540000000ull);
    scene(36000u, 36000u, 0u, 22222u); play(300); play(600); ASSERT(at[3] < 8000000ull && cv_gov_tier != CV_GOV_OFF);
    cv_gov_lock_fps = 0u;
    /* a game of 60: off at 29.4, not back for 32 fps, back for 34 and it stays */
    fresh(1u, 1u, 90u); cv_gov_pair_slots = 2u; scene(16700u, 16700u, 0u, 16700u); play(10); scene(34000u, 34000u, 0u, 16700u); play(100);
    ASSERT(cv_gov_tier == CV_GOV_OFF || cv_gov_trial_from == CV_GOV_OFF);
    scene(31250u, 31250u, 0u, 16700u); play(600); ASSERT(at[3] > 540000000ull);
    scene(29412u, 29412u, 0u, 16700u); play(300); play(600); ASSERT(at[3] < 8000000ull && cv_gov_tier != CV_GOV_OFF);
    /* OWN30 behind busy skips, the real canvas_build: at 60 fps every second frame finds ours still on the GPU. The cheapest tier, never OFF, one line in the
       log. The same at 23.8 fps is off */
    canvas_forget_pool(); arm_std_mv(); cv_gov_vb_us = 8342u; cv_gov_n_mids = 1u; cv_gov_pair_slots = 2u; cv_gov_lock_fps = 0u; cv_gov_hold_now = 0u; log_clear();
    for (int i = 0; i < 300; i++) gb_frame(0, 16683u);
    ASSERT(cv_gov_is60 && cv_gov_tier == CV_GOV_FULL);
    uint32_t b30 = cv_gov_busy_off_n;
    for (int i = 0; i < 6000; i++) { gb_frame(i & 1, 16683u); ASSERT(cv_gov_tier != CV_GOV_OFF || cv_gov_meas); }
    printf("OWN30 busy at 60 fps: tier %u, busy OFFs %u\n", cv_gov_tier, cv_gov_busy_off_n - b30);
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_busy_off_n == b30 && seen("FG stays on"));
    for (int i = 0; i < 1500 && cv_gov_tier != CV_GOV_OFF; i++) gb_frame(i & 1, 42000u);
    ASSERT(cv_gov_tier == CV_GOV_OFF && cv_gov_off_why == CV_GOV_WHY_25 && cv_gov_is60);
    gb_done();
    /* and when every pair that is built is a cold copy, nothing of ours is seen: off after two windows, with its own reason. The probes fail within a second and get
       rare. A scene with time for pictures brings FG back */
    canvas_forget_pool(); arm_std_mv(); cv_gov_vb_us = 8342u; cv_gov_n_mids = 1u; cv_gov_pair_slots = 2u; log_clear();
    for (int i = 0; i < 300; i++) gb_frame(0, 16683u);
    gb_reset = 3.f; uint64_t c0 = sim_now;
    for (int i = 0; cv_gov_tier != CV_GOV_OFF || cv_gov_meas; i++) { gb_frame(i & 1, 16683u); ASSERT(sim_now - c0 < 20000000ull); }
    printf("all copies at 60 fps: off after %.1f s\n", (sim_now - c0) / 1e6);
    ASSERT(cv_gov_off_why == CV_GOV_WHY_NOTHING && seen("no time for a picture"));
    uint32_t on_n = 0, all_n = 0, ups = 0; for (uint32_t was = 3u; all_n < 60u * 1200u; all_n++) { gb_frame(cv_gov_tier != CV_GOV_OFF && (all_n & 1u), 16683u); on_n += cv_gov_tier != CV_GOV_OFF; ups += was == 3u && cv_gov_tier != 3u; was = cv_gov_tier; }
    printf("   20 minutes of it: %u tries, %.1f %% of the time\n", ups, 100.0 * on_n / all_n); ASSERT(ups >= 3u && ups <= 9u && on_n * 100u < all_n);
    gb_reset = 0.f; for (int i = 0; i < 60 * 300; i++) gb_frame(0, 16683u);
    ASSERT(cv_gov_tier != CV_GOV_OFF); gb_done();
    /* OFFLINE: LITE on the line of what is felt, 4 % late, and FULL 8 to 20 %. One of the answers there was "off", and the rule asks more often than the
       governor before it: a fifth to a third of the time without FG. 60 -> 120, a lock of 45 and one of 55 */
    for (uint32_t i = 0; i < 36u; i++) {
        static const uint32_t goal[3] = { 16700u, 22222u, 18182u }, lk[3] = { 0u, 45u, 55u }, late[4] = { 108u, 110u, 115u, 120u };
        uint32_t g = goal[i % 3u], f = late[i / 3u % 4u];
        fresh(1u, i & 1u, 90u); cv_gov_pair_slots = 2u; cv_gov_lock_fps = lk[i % 3u]; rnd = 1u + i * 7919u;
        scene(g, g, g, g); play(10); scene(g * f / 100u, g * 104u / 100u, 0u, g); play(600);
        ASSERT(cv_gov_is60 && cv_gov_tier != CV_GOV_OFF && at[3] < 6000000ull);
    }
    /* decided 2026-12-24 with the numbers of review 16: 55.5 against 60 at 60 -> 120, 41.5 against 45 under a lock of 45: less than a tenth, FULL.
       27 against 29 with an open frame rate was FULL as well, OFF by OWN30, and is on again by OWN25; 23.3 against 24 is off (32 against 34: FULL) */
    fresh(1u, 0u, 0u); cv_gov_pair_slots = 2u; scene(16700u, 16700u, 0u, 16700u); play(10); scene(18020u, 16700u, 0u, 16700u); play(300); ASSERT(cv_gov_tier == CV_GOV_FULL && at[3] < 4000000ull);
    fresh(1u, 0u, 0u); cv_gov_pair_slots = 2u; scene(23800u, 23800u, 0u, 23800u); play(20); scene(37000u, 34480u, 0u, 23800u); play(300);
    printf("open frame rate, 27 and 29 of 42: free %u, tier %u, no FG %.1f s\n", cv_gov_free, cv_gov_tier, at[3] / 1e6); ASSERT(cv_gov_free && cv_gov_tier != CV_GOV_OFF && at[3] < 4000000ull);
    fresh(1u, 0u, 0u); cv_gov_pair_slots = 2u; scene(23800u, 23800u, 0u, 23800u); play(20); scene(43000u, 41700u, 0u, 23800u); play(300); ASSERT(cv_gov_free && at[3] > 250000000ull);
    fresh(1u, 0u, 0u); cv_gov_pair_slots = 2u; scene(23800u, 23800u, 0u, 23800u); play(20); scene(31250u, 29412u, 0u, 23800u); play(300); ASSERT(cv_gov_free && cv_gov_tier == CV_GOV_FULL && at[3] < 4000000ull);
    fresh(1u, 0u, 0u); cv_gov_pair_slots = 2u; cv_gov_lock_fps = 45u; scene(22222u, 22222u, 0u, 22222u); play(10); scene(24096u, 22222u, 0u, 22222u); play(300);
    ASSERT(cv_gov_tier == CV_GOV_FULL && at[3] < 4000000ull);
    /* 80 trials of a tier that buys 14 %, the frames 1.5 ms to and fro: none ends early, none is given back */
    for (uint32_t i = 0; i < 80u; i++) {
        fresh(3u, i & 1u, 90u); scene(39000u, 34200u, 34200u, 33367u); play(14); ASSERT(cv_gov_tier == CV_GOV_LITE && seen("(0 of 96 shown twice)"));
    }
    /* x2: later in the session the question comes without FG off for it */
    fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u;
    less = 4700u; scene(37600u, 35400u, 35400u, 33300u); play(20); ASSERT(cv_gov_tier == CV_GOV_FULL && LIGHT() > 0 && at[3] > 0);
    scene(33400u, 33400u, 33400u, 33300u); play(200);
    scene(38200u, 33400u, 33400u, 33300u); play(70); ASSERT(cv_gov_tier == CV_GOV_LITE && at[3] == 0); less = 2400u;

    /* KNOWN: 1.7 ms late at x3 is less than a tenth: nothing to ask for, one line in the log */
    fresh(2u, 1u, 90u); scene(26700u, 25100u, 25100u, 25000u); play(120);
    ASSERT(LIGHT() == 0 && at[3] == 0 && seen("tier 1 would buy less than a tenth more frames, not tried"));
    log_clear(); play(600); ASSERT(LIGHT() == 0 && !logbuf[0]);
    /* 11 ms late, but all of our canvas takes 2.5: the same */
    fresh(2u, 0u, 0u); gp = 2500u; less = 1000u; scene(36000u, 35000u, 35000u, 33000u); play(60); ASSERT(LIGHT() == 0 && seen("not tried"));
    gp = 7840u; less = 2040u;
    /* 6.5 ms late: a trial tells, it takes off 2.3. Not asked again for five minutes; four times in 20 at the most */
    fresh(2u, 1u, 90u); scene(31500u, 29200u, 29200u, 25000u); play(60); ASSERT(LIGHT() > 0 && LIGHT() < 2600000ull && cv_gov_tier == CV_GOV_FULL && cv_gov_save[1][2]);
    log_clear(); play(200); ASSERT(LIGHT() == 0); play(1000); ASSERT(LIGHT() < 10000000ull);
    /* the answer dies with every reset (any setting, FG off and on) and with the output rate (review 15: it outlived them) */
    ASSERT(cv_gov_save[1][2]); cv_gov_reset(); ASSERT(!cv_gov_save[1][2] && !cv_gov_meas_backoff && cv_gov_tier == CV_GOV_FULL);
    play(20); ASSERT(LIGHT() > 0 && cv_gov_save[1][2]); cv_gov_vb_us = 10000u; play(2); ASSERT(!cv_gov_save[1][2]);
    /* a wrong one is gone after five minutes */
    fresh(2u, 1u, 90u); scene(25025u, 25025u, 25025u, 25000u); play(2); cv_gov_save[1][2] = 500u; cv_gov_save_t = sim_now; scene(29500u, 25100u, 25100u, 25000u);
    play(250); ASSERT(LIGHT() == 0 && seen("not tried")); play(90); ASSERT(cv_gov_tier == CV_GOV_LITE);
    /* a trial in which the scene got heavier leaves none, and the next one tells */
    fresh(2u, 1u, 90u); scene(29500u, 36000u, 36000u, 25000u); play(20); ASSERT(LIGHT() > 0 && cv_gov_tier == CV_GOV_FULL && !cv_gov_save[1][2]);
    scene(29500u, 25100u, 25100u, 25000u); play(90); ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_save[1][2]);
    /* each source and multiplier has its own */
    ASSERT(!cv_gov_save[0][2] && !cv_gov_save[1][3]);
    /* an estimated canvas time says nothing and leaves nothing */
    fresh(2u, 0u, 0u); uint32_t rate = cv_rate; cv_rate = 0u; gp = 2500u; less = 1000u; scene(36000u, 35000u, 35000u, 33000u); play(20);
    ASSERT(LIGHT() > 0 && !cv_gov_save[0][2]); cv_rate = rate; gp = 9400u; less = 2400u;

    /* ALONE: 24 fps by itself in one scene, then 30, then FULL makes 25 and LITE 29.4. The first number was taken for the third scene: nothing was asked
       for the rest of the session. The same without a scene on time between them, and with a FULL as late as in the first one */
    for (uint32_t i = 0; i < 3u; i++) {
        fresh(1u, i & 1u, 90u); cv_gov_pair_slots = 4u; less = 5990u;
        scene(33367u, 33367u, 33367u, 33367u); play(10); scene(42000u, 41900u, 41900u, 41674u); play(60);
        ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_bound == 1u && cv_gov_off_ex > 7000);
        if (!i) { scene(33367u, 33367u, 33367u, 33367u); play(30); ASSERT(!cv_gov_bound); }
        log_clear(); scene(i == 2u ? 41200u : 40000u, 34010u, 34010u, 33367u); play(i == 2u ? 330 : 130);
        printf("ALONE %u: tier %u, %.0f s on LITE\n", i, cv_gov_tier, at[1] / 1e6); ASSERT(cv_gov_tier == CV_GOV_LITE);
    }
    less = 2400u;
    /* and while its scene lasts it is known: late by itself, FULL costs 1 ms more. No window without FG for five minutes */
    fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u; scene(42000u, 41000u, 41000u, 41000u); play(20); ASSERT(cv_gov_bound == 1u); play(270); ASSERT(at[3] == 0 && LIGHT() == 0);

    /* OFFUP: four ways into OFF without a way back: 60 -> 120 at 58.2 fps, a lock of 45 at 43.7, x3 of a game of 30 and 60 Hz at 29.2 fps behind
       busy skips. The scene behind it is light: FG is on again within a minute and stays. A heavy one: the pause doubles, 4 minutes at the most */
    static const struct { const char *name; uint32_t nm, vb, slots, lock, goal, own; int busy; } u[4] = {
        { "60 -> 120, 58.2 fps", 1u, 8342u, 2u, 0u, 16700u, 17182u, 0 }, { "lock 45, 43.7 fps", 1u, 8342u, 2u, 45u, 22222u, 22883u, 0 },
        { "x3 of 30 fps, busy",  2u, 8342u, 3u, 0u, 25026u, 33333u, 1 }, { "60 Hz, 29.2 fps, busy", 1u, 16683u, 2u, 0u, 33367u, 34247u, 1 } };
    for (uint32_t i = 0; i < 8u; i++) {
        uint32_t k = i / 2u, bad = i & 1u, g = u[k].goal, o = u[k].own, tries = 0;
        fresh(u[k].nm, i & 1u, 90u); cv_gov_vb_us = u[k].vb; cv_gov_pair_slots = u[k].slots; cv_gov_lock_fps = u[k].lock;
        scene(g, g, g, g); play(10); uint32_t lo = k == 1u ? 42000u : 34000u; scene(u[k].busy ? g * 5u / 4u : lo, u[k].busy ? g * 6u / 5u : lo, 0u, g);   /* 29.4 fps of a game of 60, 23.8 under the lock of 45 */
        if (u[k].busy) { (void)cv_gov_down(CV_GOV_OFF, sim_now); cv_gov_bound = 2u; } else for (uint32_t s = 0; cv_gov_tier != CV_GOV_OFF || cv_gov_meas; s++) { play(1); if (s >= 200u) printf("%.2500s", logbuf); ASSERT(s < 200u); }
        ASSERT(cv_gov_tier == CV_GOV_OFF && cv_gov_bound == 2u);
        if (!bad) {
            scene(o + 50u, o + 50u, 0u, o); play(60);
            printf("OFFUP %-22s tier %u after a minute\n", u[k].name, cv_gov_tier); ASSERT(cv_gov_tier != CV_GOV_OFF);
            play(600); ASSERT(cv_gov_tier != CV_GOV_OFF && at[3] < 6000000ull);
        } else {
            scene(u[k].busy ? o * 5u / 4u : lo + 500u, u[k].busy ? o * 6u / 5u : lo + 500u, 0u, o); play(600);
            for (uint32_t s = 0; s < 1200u; s++) { log_clear(); play(1); tries += seen("probe tier 3 -> ") != 0; }
            printf("OFFUP %-22s tier %u, %u tries in 20 minutes of a heavy scene\n", u[k].name, cv_gov_tier, tries);
            ASSERT(tries && tries <= 16u);                /* GOVFREE asks every 80 s */
        }
    }
    /* every tier too dear at x2 of a game of 30: off, for that scene and not for the session */
    for (uint32_t i = 0; i < 2u; i++) {
        fresh(1u, i, 90u); cv_gov_pair_slots = 4u; scene(33400u, 33400u, 33400u, 33367u); play(10); log_clear();
        scene(47600u, 47000u, 47000u, 33367u); for (uint32_t s = 0; !cv_gov_off_all; s++) { play(1); ASSERT(s < 300u && !seen("not confirmed")); }
        play(100); ASSERT(cv_gov_tier == CV_GOV_OFF && at[3] >= 99000000ull);
        uint32_t tries = 0; for (uint32_t s = 0; s < 1200u; s++) { log_clear(); play(1); tries += seen("probe tier 3 -> ") != 0; }
        printf("every tier too dear: %u tries in 20 minutes\n", tries); ASSERT(tries >= 3u && tries <= 6u);
        scene(33400u, 33400u, 33400u, 33367u); play(300); ASSERT(cv_gov_tier != CV_GOV_OFF && !cv_gov_off_all);
    }

    /* the full tier could not even finish before the game's next flip: the usual pause for a probe, not back at once; with 3 % between them it stays */
    canvas_forget_pool(); arm_std_mv(); log_clear();
    for (int i = 0; i < 6 && cv_gov_tier == CV_GOV_FULL; i++) gb_frame(1, 33367u);
    ASSERT(cv_gov_tier == CV_GOV_LITE && seen("4 gpu_busy_skips") && cv_gov_net_lost());
    gb_done(); scene(37900u, 36800u, 36700u, 36600u); play(12); ASSERT(at[0] == 0);
    play(60); ASSERT(cv_gov_tier == CV_GOV_FULL);
    /* the same while Auto keeps the governor from trying anything */
    canvas_forget_pool(); arm_std_mv();
    for (int i = 0; i < 6 && cv_gov_tier == CV_GOV_FULL; i++) gb_frame(1, 33367u);
    gb_done(); cv_gov_more = 1u; play(12); ASSERT(at[0] == 0 && cv_gov_tier == CV_GOV_LITE);
    play(8); ASSERT(cv_gov_tier == CV_GOV_FULL && at[1] < 7000000ull); cv_gov_more = 0u;
    /* a game late by itself on every tier, and one that is 0.8 ms over its time on LITE: never "on time" there, FULL is back after 15 s all the same */
    for (uint32_t i = 0; i < 2u; i++) {
        fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u; (void)cv_gov_down(CV_GOV_LITE, sim_now);
        scene(i ? 34400u : 42000u, i ? 34250u : 41900u, 34250u, i ? 34200u : 41800u);
        play(13); ASSERT(cv_gov_tier == CV_GOV_LITE); play(12); ASSERT(cv_gov_tier == CV_GOV_FULL && !cv_gov_probing);
        play(600); ASSERT(LIGHT() == 0 && at[3] < 4400000ull);     /* one window without FG in five minutes */
    }
    /* the probe of FULL begins in a heavy second and FULL costs 5 % behind it: kept, not given up for those 24 frames */
    uint32_t kept = 0; rnd = 7919u;   /* the same frames whatever ran before: 16 to 21 of 24 with twelve seeds, 80 % */
    for (uint32_t i = 0; i < 96u; i++) {
        fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u; (void)cv_gov_down(CV_GOV_LITE, sim_now);
        scene(37000u, 33400u, 33400u, 33000u); while (!cv_gov_probing) play(1);
        while (cv_gov_probing && cv_gov_nblk < 1u) { uint32_t d = 36050u + ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 1500u; sim_now += d; cv_gov_sample(sim_now, d, gp, 10u); }
        ft[0] = 35000u; play(4); kept += cv_gov_tier == CV_GOV_FULL && !cv_gov_probing;
    }
    printf("a probe that begins in a heavy second: kept %u of 96\n", kept); ASSERT(kept >= 64u);
    /* 20 minutes on a scene that is never the same for 2 s; what LITE buys: 8, 10.5 (the line) and 15 % */
    for (uint32_t k = 0; k < 3u; k++) {
        static const uint32_t cost[3] = { 2700u, 3550u, 5000u };
        uint64_t full = 0, all = 0, off = 0, back; uint32_t mv = 0, quick = 0;
        for (uint32_t seed = 1u; seed <= 8u; seed++) {
            fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u; rnd = seed * 7919u; uint32_t was = 0u; back = 0;
            for (uint32_t i = 0; i < 1200u; i++) {
                if (!(i & 1u)) { uint32_t s = ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % 700u; scene(33118u + cost[k] + s, 33118u + s, 33118u + s, 32418u + s); }
                play(1); full += at[0]; off += at[3]; all += at[0] + at[1] + at[2] + at[3];
                uint32_t is = cv_gov_probing || cv_gov_trial || cv_gov_tier == CV_GOV_OFF ? was : cv_gov_tier;
                if (is != was) { mv++; if (is == CV_GOV_FULL) back = sim_now; else if (back && sim_now - back < 55000000ull) quick++; was = is; }
            }
        }
        printf("LITE buys %.1f %%: FULL %.0f %% of the time, %.1f changes and %.1f s without FG in 10 minutes, %u in the minute behind a kept probe\n",
               cost[k] / 334.7, 100.0 * full / all, mv / 16.0, 600.0 * off / all, quick);
        ASSERT(k == 0u ? full * 100u > all * 98u : k == 1u ? full * 10u > all * 8u : full * 20u < all);
        ASSERT(mv <= 20u * 16u && !quick && off * 300u < all);
    }
    /* a scene that does get heavier: LITE within the gap of the questions, not after the minute */
    fresh(1u, 1u, 90u); cv_gov_pair_slots = 4u; (void)cv_gov_down(CV_GOV_LITE, sim_now);
    scene(34600u, 33400u, 33400u, 33000u); while (cv_gov_tier != CV_GOV_FULL || cv_gov_probing) play(1);
    scene(40000u, 34000u, 34000u, 33000u); play(45); ASSERT(cv_gov_tier == CV_GOV_LITE);
    /* the build says which titles have the net, on every tier (multiplier Auto) */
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
