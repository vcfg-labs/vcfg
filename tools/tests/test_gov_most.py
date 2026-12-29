#!/usr/bin/env python3
"""MOST (classic/source/canvas_live.h, LOG_DIR/gov_most, off without the file): at x2 on a 60 Hz output the lighter tier stays when it gives the game back
half of what generation costs it, or its rate.

The real cv_gov_sample runs closed loop with frame times per tier, as in test_gov_picture.py. The numbers of the table are trials out of players' logs of 2.37
and 2.38: the game's own frames on the full tier, on the lighter one and without generation, and the noise the log gives.
 - with the file: LITE where it gives back half and more, FULL where it does not, or where the gain is under what is felt (1.4 ms, 1.2 fps at 28)
 - without it, at 120 Hz, at x3 and for the net on the game's vectors the tenth decides as before
 - on the line the tiers do not go to and fro: the pause of the probe doubles as for every tier
 - the probe of FULL goes by the same number for "without generation" as the trial that kept LITE
 - heavy and light scenes in turn: LITE is not in a light one, which FULL holds, for more than a good minute, and for 20 s where its own lateness tells; a trial does not
   begin while the scene changes; a game under 25 on FULL (LOWOWN) is as without the file
Broken copies of the two rules fail.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("VCFG_TEST_OUT", str(HERE.parents[1] / "build" / "tests" / "gov_most"))
sys.path.insert(0, str(HERE))
import test_gpu_governor as T  # noqa: E402
import test_gov_picture as P  # noqa: E402

MAIN = r"""
    /* fps x 10 on FULL, on LITE, alone; noise of the log (us); 1: LITE has to stay */
    static const struct { const char *name; uint32_t f, l, o, n; int keep; } c[] = {
        { "CUSA04529, 2.4 of 3.0 ms",        267u, 290u, 296u, 2243u, 1 },
        { "CUSA16596, 3.6 of 3.7",           270u, 299u, 300u, 1415u, 1 },
        { "CUSA03041, 2.8 of 3.1",           274u, 297u, 300u,  542u, 1 },
        { "CUSA32600, 3.0 of 3.9",           268u, 292u, 300u, 1021u, 1 },
        { "CUSA33388, 2.5 of 3.8",           269u, 288u, 300u,  279u, 1 },
        { "CUSA28863, 2.3 of 3.8",           269u, 287u, 300u,  521u, 1 },
        { "CUSA02821, 2.1 of 2.2",           281u, 299u, 300u,  286u, 1 },
        { "CUSA09303, late by itself: 3.6 of 4.7", 240u, 263u, 271u, 366u, 1 },
        { "CUSA13115, 1.3 of 3.6",           270u, 280u, 299u,  495u, 0 },
        { "CUSA13115, 1.1 of 3.0",           273u, 281u, 297u,  400u, 0 },
        { "CUSA33151, LITE is no faster",    289u, 286u, 300u,  168u, 0 },
        { "CUSA00900, the same rate",        287u, 287u, 300u, 1521u, 0 },
        { "one frame a second, 28 and 29",   280u, 290u, 300u,  400u, 0 },
        { "late by itself, nothing of ours", 280u, 290u, 281u,  400u, 0 },
    };
    #define US(x) (10000000u / (x) > 33367u ? 10000000u / (x) : 33367u)
    for (uint32_t two = 0; two < 2u; two++) for (uint32_t i = 0; i < sizeof(c) / sizeof(c[0]); i++) for (uint32_t k = 0; k < 6u; k++) {
        /* k: 0 with the file; 1 without; 2 at 120 Hz; 3 at x3; 4 the net on vectors; 5 vectors in a title without the net */
        const uint32_t vec = k >= 4u;
        uint64_t lite = 0, all = 0; uint32_t mv = 0;
        for (uint32_t seed = 1; seed <= 3u; seed++) {
            fresh(k == 3u ? 2u : 1u, vec, k == 4u ? 90u : 0u); cv_gov_vb_us = k == 2u || k == 3u ? 8342u : 16683u; cv_gov_pair_slots = k == 2u ? 4u : k == 3u ? 3u : 2u;
            cv_two_on = cv_two_was = two; cv_gov_most_on = k != 1u; rnd = seed * 7919u; gp = 5300u; less = 2900u;
            uint32_t was = 0u, half = c[i].n * 6u > 9000u ? 9000u : c[i].n * 6u; uint64_t end = sim_now + 600000000ull;
            while (sim_now < end) {
                uint32_t q = cv_gov_tier, p = q == 0u ? US(c[i].f) : q == 3u ? US(c[i].o) : US(c[i].l);
                rnd = rnd * 1103515245u + 12345u;
                uint32_t d = p + (rnd >> 16 & 0x7fffu) % (2u * half + 1u) - half;
                sim_now += d; all += d; if (q == 1u || q == 2u) lite += d;
                cv_gov_sample(sim_now, d, q ? gp - less : gp, 10u);
                uint32_t is = cv_gov_probing || cv_gov_trial || cv_gov_tier == CV_GOV_OFF ? was : cv_gov_tier; if (is != was) { mv++; was = is; }
            }
        }
        double pc = 100.0 * lite / all;
        if (k < 2u) printf("%-40s two %u %-8s LITE %5.1f %% of the time, %.1f changes in 10 minutes\n", c[i].name, two, k ? "" : "gov_most", pc, mv / 3.0);
        ASSERT(mv <= 15u);
        if (k == 0u || k == 5u) ASSERT(c[i].keep ? pc > 80.0 : pc < 25.0);
        /* as before: with two_canvas a FULL under 27 gives way to a LITE that is faster (LOWOWN), else the tenth */
        else if (!two || k == 2u || k == 3u) ASSERT(pc < (k == 3u ? 40.0 : 25.0));
    }
    cv_two_on = cv_two_was = 0;
    /* half of the cost is what decides, on both sides of it, and a felt gain: 5 ms of cost, LITE gives back 2.9 and 2.1; 2.4 ms of cost, 1.6 and 0.9 */
    static const uint32_t e[4][3] = { { 38400u, 35500u, 1u }, { 38400u, 36300u, 0u }, { 35800u, 34200u, 1u }, { 35800u, 34900u, 0u } };
    for (uint32_t i = 0; i < 4u; i++) {
        fresh(1u, 0u, 0u); cv_gov_vb_us = 16683u; cv_gov_pair_slots = 2u; cv_gov_most_on = 1; gp = 5300u; less = 2900u;
        scene(e[i][0], e[i][1], 0u, 33400u); play(600);
        printf("FULL %u, LITE %u: LITE %.0f %% of the time\n", e[i][0], e[i][1], at[1] / 6e6); ASSERT(e[i][2] ? at[1] > 540000000ull : at[1] < 20000000ull);
    }
    /* the scene gets light: FULL is back within the pause of a probe and stays */
    fresh(1u, 0u, 0u); cv_gov_vb_us = 16683u; cv_gov_pair_slots = 2u; cv_gov_most_on = 1;
    scene(37000u, 34000u, 0u, 33400u); play(60); ASSERT(cv_gov_tier == CV_GOV_LITE && seen("gives the game back most of what the full tier costs it"));
    scene(33400u, 33400u, 0u, 33400u); play(130); ASSERT(cv_gov_tier == CV_GOV_FULL); play(300); ASSERT(at[1] == 0);
    /* late by itself: the probe of FULL is weighed against the same number as the trial, 36.9 ms alone, not against the 33.4 of the pairs */
    fresh(1u, 0u, 0u); cv_gov_vb_us = 16683u; cv_gov_pair_slots = 2u; cv_gov_most_on = 1;
    scene(41600u, 38000u, 0u, 36900u); play(60); ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_most_off > 3000 && cv_gov_most_off < 4000);
    play(600); ASSERT(at[1] > 560000000ull);
    /* nothing of ours is asked in a game that is late by itself */
    fresh(1u, 0u, 0u); cv_gov_vb_us = 16683u; cv_gov_pair_slots = 2u; cv_gov_most_on = 1;
    scene(42000u, 41000u, 0u, 41700u); play(20); play(270); ASSERT(at[1] == 0);
    /* scenes of 2 to 10 minutes in turn; heavy: FULL / LITE / alone, light: FULL holds the 30 */
    static const struct { uint32_t f, l, o, longest; } s[] = { { 37000u, 33420u, 33367u, 75u }, { 38000u, 34500u, 33400u, 25u }, { 41500u, 38600u, 37500u, 999u } };
    double low[2] = { 0., 0. };
    for (uint32_t k = 0; k < 4u; k++) {
        const uint32_t i = k < 2u ? k : 2u, on = k < 3u; uint64_t heavy = 0, hl = 0, run = 0, worst = 0; uint32_t back = 0;
        for (uint32_t seed = 1; seed <= 8u; seed++) {
            fresh(1u, 0u, 0u); cv_gov_vb_us = 16683u; cv_gov_pair_slots = 2u; cv_two_on = cv_two_was = 1; cv_gov_most_on = on; rnd = seed * 7919u;
            uint64_t end = sim_now + 3600000000ull, next = sim_now; int is_h = 0;
            while (sim_now < end) {
                if (sim_now >= next) { is_h ^= 1; rnd = rnd * 1103515245u + 12345u; next = sim_now + (120u + (rnd >> 16 & 0x7fffu) % 480u) * 1000000ull; run = 0; }
                uint32_t q = cv_gov_tier, p = !is_h ? 33367u : q == 0u ? s[i].f : q == 3u ? s[i].o : s[i].l;
                rnd = rnd * 1103515245u + 12345u; int32_t nz = (int32_t)((rnd >> 16 & 0x7fffu) % 3001u) - 1500; uint32_t d = (uint32_t)((int32_t)p + (is_h ? nz : nz / 4));
                sim_now += d; if (is_h) { heavy += d; hl += q == 1u ? d : 0u; } else if (q == 1u) { run += d; if (run > worst) worst = run; }
                log_clear(); cv_gov_sample(sim_now, d, q ? 2400u : 5300u, 10u);
                back += seen("trial of tier 1") && cv_gov_tier == 0u;
            }
        }
        double pc = 100.0 * hl / heavy; if (k >= 2u) low[k - 2u] = pc;
        printf("scenes in turn, %.1f / %.1f, %s: LITE %.0f %% of the heavy ones, at most %.0f s of a light one, %u trials sent back\n", 1e6 / s[i].f, 1e6 / s[i].l, on ? "gov_most" : "off", pc, worst / 1e6, back);
        ASSERT(worst / 1000000ull < s[i].longest && (k == 3u || pc > 90.) && back < 5u);
    }
    ASSERT(low[0] > low[1] - 3.);
    cv_two_on = cv_two_was = 0;
    printf("test_gov_most: PASS\n");
    return 0;
}
"""


def run() -> subprocess.CompletedProcess:
    return subprocess.run([str(T.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(T.build_bin())], capture_output=True, text=True, timeout=300)


def main() -> None:
    a = T.C_BODY.index("int main(int argc, char **argv)")
    b = T.C_BODY.index("    /* Optional CLI replay mode")
    assert a < b
    T.C_BODY = T.C_BODY[:a] + P.HELP + T.C_BODY[a:b] + MAIN
    r = run()
    print(r.stdout[-9000:])
    if r.returncode:
        print(r.stderr[-1500:])
        raise SystemExit(1)
    real, live = T.SRC, (T.SRC / "canvas_live.h").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as d:
        T.SRC = pathlib.Path(d)
        for h in [*real.glob("*.h"), *real.glob("*.c")]:
            shutil.copy(h, d)
        for name, a, b in (("a trial while the scene changes", "cv_gov_most() && cv_gov_even(t_nat, ex, felt) && ", "cv_gov_most() && "),
                           ("LITE for four minutes", "(full_up && cv_gov_most() ? cv_gov_most_pause(ex, felt) : cv_gov_backoff)", "cv_gov_backoff")):
            assert live.count(a) == 1, name
            (T.SRC / "canvas_live.h").write_text(live.replace(a, b), encoding="utf-8")
            assert run().returncode, f"a broken copy passes: {name}"
        T.SRC = real
    print("broken copies fail")
    src = (HERE.parents[1] / "classic" / "source" / "main.c").read_text(encoding="utf-8", errors="replace")
    assert 'cv_gov_most_on = beta_flag_fd(sceKernelOpen(LOG_DIR "/gov_most", 0, 0), "gov_most", 1);' in src
    on = src[src.index("k_beta_on[]"):]
    assert '"gov_most"' not in on[:on.index("};")], "off until it has been seen on a console"


if __name__ == "__main__":
    main()
