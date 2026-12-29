#!/usr/bin/env python3
"""STEP (classic/source/canvas_live.h, cv_gov_step_*): a game with two display buffers falls from 30 to 20 as soon as our canvas makes it miss its refresh.

The real cv_gov_sample runs closed loop with such a game: a frame takes the GPU its own time and our canvas, and is shown at the next refresh behind that. The
canvas as measured in CUSA08609 (console 2026-12-29): the net 6.0 ms, the lighter net 3.6, the passes of FG mode Performance 2.8.
 - it goes down in one step within 8 s the first time, and within 3 s when it was found before, and the game has its 30 again
 - it goes back to the net when the game has room for it, and not to and fro: the pause of the probe doubles to 4 minutes
 - with game vectors, or with no memory for these passes, the step goes to tier 1
 - a game that has the room, one that is late by itself, one that loses a few frames a second: as without the rule
 - from the passes of FG mode Performance, chosen by the player or by this rule, no step goes to tier 1, which takes longer: under 25 frames of its own the
   game is left alone, and asked again; where tier 1 was measured as the shorter one it is the step
 - not switched on: the same tiers and the same log line for line as without the rule in the code
Broken copies fail.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("VCFG_TEST_OUT", str(HERE.parents[1] / "build" / "tests" / "gov_step"))
sys.path.insert(0, str(HERE))
import test_gpu_governor as T  # noqa: E402
import test_gov_picture as P  # noqa: E402

MAIN = r"""
    #define VB 16683u
    static uint32_t downs, probes, ups; static uint64_t slow, all, net_t, none_t; static uint32_t own, lite_c = 3600u; static uint64_t hash, lite_t;
    #define NOISE(n) (int32_t)((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % (2 * (n) + 1) - (n)
    /* one frame of the game: own GPU time, our canvas, the next refresh */
    #define FRAME(gpu_us) do { \
        uint32_t q = cv_gov_tier, c = q == 3u ? 0u : cv_c236_frame_ok() && q == 0u && cv_gov_route_id == 0u ? 2800u : q ? lite_c : 6000u; \
        uint32_t w = (uint32_t)((int32_t)(gpu_us) + (int32_t)c + NOISE(250)), n = (w + VB - 1u) / VB, d = (n < 2u ? 2u : n) * VB + NOISE(120); \
        log_clear(); sim_now += d; all += d; if (d > 45000u) slow += d; if (c == 6000u) net_t += d; if (!c) none_t += d; if (q == 1u) lite_t += d; \
        cv_gov_sample(sim_now, d, c, 10u); \
        downs += seen("in one step"); probes += seen("the net is probed"); ups += seen("probe of the net") && seen("kept"); \
        hash = (hash ^ (d + 7u * cv_gov_tier)) * 1099511628211ull; } while (0)
    #define RUN(s, gpu_us) do { uint64_t e_ = sim_now + (uint64_t)(s) * 1000000ull; downs = probes = ups = 0u; slow = all = net_t = none_t = lite_t = 0ull; while (sim_now < e_) FRAME(gpu_us); } while (0)
    #define NEW(route) do { fresh(1u, route, 0u); cv_gov_vb_us = VB; cv_gov_pair_slots = 2u; cv_gov_step_file = 1; cv_c236_user_off = 1; g_cv_c236_oom = 0; rnd = 7919u; lite_c = 3600u; cv_gov_way_us[0] = 2900u; cv_gov_way_us[1] = 3600u; cv_gov_way_seen[0] = cv_gov_way_seen[1] = 0u; } while (0)
    (void)own; (void)hash;

    NEW(0u); RUN(8, 28500); ASSERT(downs == 1u && cv_c236_low == 1 && cv_gov_tier == CV_GOV_FULL && g_cv_c236 != 0);
    printf("heavy: down after %.1f s\n", slow / 1e6);
    RUN(600, 28500); printf("heavy for 10 minutes: %.1f s of it at 20, %u probes, %u downs\n", slow / 1e6, probes, downs);
    ASSERT(!downs && !ups && probes >= 2u && probes <= 5u && slow < 8000000ull && cv_c236_low == 1);
    RUN(280, 22000); printf("light: the net again after the pause, %.0f s of 280 with it\n", net_t / 1e6); ASSERT(ups == 1u && !downs && !cv_c236_low && !slow);
    RUN(3, 28500); ASSERT(downs == 1u && cv_c236_low == 1);
    RUN(60, 28500); ASSERT(slow < 2500000ull && probes <= 1u);                                /* the net had held for minutes: the first pause again */

    NEW(0u); RUN(8, 28500); RUN(60, 22000); ASSERT(ups == 1u && !cv_c236_low);
    RUN(3, 28500); ASSERT(downs == 1u && cv_c236_low == 1 && !none_t);                          /* known since a minute: 48 frames, no window without FG */

    /* the scene goes to and fro every 20 s: not the picture with it */
    NEW(0u); { uint32_t n = 0; uint64_t bad_t = 0, t0 = sim_now; for (int i = 0; i < 60; i++) { RUN(20, i & 1 ? 28500 : 22000); n += downs + ups + probes; bad_t += slow; }
      printf("heavy and light by turns of 20 s for 20 minutes: %u changes, %.0f s of 600 heavy ones at 20\n", n, bad_t / 1e6); ASSERT(n <= 24u && bad_t < 60000000ull); (void)t0; }

    /* nothing to do: room for the net; late by itself; a frame lost now and then; the game alone does not hold 30 either */
    NEW(0u); RUN(300, 24000); ASSERT(!downs && !slow && cv_gov_tier == CV_GOV_FULL);
    NEW(0u); RUN(300, 36000); ASSERT(!downs && !cv_c236_low);
    NEW(0u); RUN(300, 33366); ASSERT(!downs && !cv_c236_low);                                 /* alone every second frame is late */
    NEW(0u); { uint64_t e = sim_now + 300000000ull; uint32_t k = 0; downs = 0; while (sim_now < e) FRAME(++k % 12u ? 24000 : 34000); ASSERT(!downs); }
    /* 9 ms more in the scene right in the window without FG is no cost of ours for long: a probe tells */
    NEW(0u); RUN(6, 28500); RUN(200, 24000); ASSERT(!cv_c236_low);

    /* vectors: there tier 1 is the way down; and where the other passes get no memory */
    NEW(1u); RUN(8, 28500); ASSERT(!downs && !cv_c236_low && cv_gov_tier == CV_GOV_LITE); RUN(600, 28500); printf("vectors, 10 minutes: %.1f s at 20\n", slow / 1e6); ASSERT(slow < 12000000ull);
    NEW(0u); g_cv_c236_oom = 1; RUN(8, 28500); ASSERT(!downs && !cv_c236_low && cv_gov_tier == CV_GOV_LITE); g_cv_c236_oom = 0;
    /* there tier 1 does not help: FULL stays, not a minute of the one and seconds of the other for ever */
    NEW(1u); { RUN(20, 31500); uint32_t was = cv_gov_tier, n = 0; uint64_t lt = 0, e = sim_now + 900000000ull; while (sim_now < e) { FRAME(31500); if (cv_gov_tier != was) { n++; was = cv_gov_tier; } if (cv_gov_tier == CV_GOV_LITE) lt += 50000u; }
      printf("vectors, tier 1 does not help: %u changes and %.0f s of it in 15 minutes\n", n, lt / 1e6); ASSERT(n <= 30u && lt < 60000000ull); }
    NEW(0u); RUN(8, 28500); ASSERT(cv_c236_low == 1); g_cv_c236_oom = 1; RUN(2, 28500); ASSERT(!cv_c236_low && cv_gov_tier == CV_GOV_LITE); g_cv_c236_oom = 0;
    /* the Performance passes do not fit either: 31 ms of the game's own */
    for (int mine = 0; mine < 2; mine++) {
        NEW(0u); cv_c236_user_off = !mine; RUN(26, 31200);
        printf("%s, 31.2 ms: tier %u after 26 s, %.1f s at 20, tier 1 for %.1f s\n", mine ? "FG mode Performance" : "from the net", cv_gov_tier, slow / 1e6, lite_t / 1e6);
        ASSERT(!lite_t && none_t > 4000000ull);
        RUN(600, 31200); printf("... 10 minutes: %.1f s at 20\n", slow / 1e6); ASSERT(!lite_t && slow < 30000000ull);
        RUN(300, 29000); ASSERT(cv_gov_tier == CV_GOV_FULL && (mine || cv_c236_low == 1) && !lite_t);     /* room again: the passes are back */
    }
    /* Performance, on time alone a minute ago; now a scene of 4 s that is as slow without us: generation does not go off for it */
    NEW(0u); cv_c236_user_off = 0; RUN(20, 30500); RUN(40, 24000); { uint64_t o = 0; for (int i = 0; i < 6; i++) { RUN(5, 45000); o += none_t; RUN(40, 24000); o += none_t; }
      printf("six scenes of 5 s, slow by themselves: %.1f s without generation\n", o / 1e6); ASSERT(o < 15000000ull); }
    /* 29 fps down there is on time enough to ask */
    NEW(0u); RUN(8, 28500); { uint32_t k = 0; uint64_t e = sim_now + 90000000ull; probes = 0; while (sim_now < e) FRAME(++k % 16u ? 26000 : 34000); ASSERT(probes); }
    /* the player picks another mode while it is down */
    NEW(0u); RUN(8, 28500); ASSERT(cv_c236_low == 1); cv_gov_step_forget(); ASSERT(!cv_c236_low && !cv_gov_step_n);
    /* tier 1 measured as the shorter one: then it is the way down */
    NEW(0u); lite_c = 2000u; cv_gov_way_us[1] = 2000u; cv_gov_way_seen[1] = 1u; RUN(8, 30500); ASSERT(!downs && !cv_c236_low && cv_gov_tier == CV_GOV_LITE);
    /* another setting, FG off and on: forgotten */
    NEW(0u); RUN(8, 28500); ASSERT(cv_c236_low == 1); cv_gov_reset(); ASSERT(!cv_c236_low && !cv_gov_step_n);
    /* only in x2 at 60 Hz */
    NEW(0u); cv_gov_vb_us = 8342u; cv_gov_pair_slots = 4u; RUN(60, 28500); ASSERT(!downs);
    /* passes stop going ahead: the player's own mode again */
    NEW(0u); cv_gov_step_file = 0; cv_gov_step_ahead = 1; RUN(8, 28500); ASSERT(cv_c236_low == 1); cv_gov_step_ahead = 0; RUN(2, 22000); ASSERT(!cv_c236_low);

    /* switched off: scenes by chance on both routes, the tiers and the log */
    hash = 14695981039346656037ull; static uint32_t seed2 = 5u;
    for (uint32_t r = 0; r < 2u; r++) for (uint32_t i = 0; i < 120u; i++) { if (i % 30u == 0u) { NEW(r); cv_gov_step_file = i % 60u ? -1 : 0; } seed2 = seed2 * 1103515245u + 12345u; RUN(20, 18000 + (seed2 >> 16 & 0x7fffu) % 18000u); }
    printf("off: %016llx\n", (unsigned long long)hash);
    printf("test_gov_step: PASS\n");
    return 0;
}
"""
STUB = """static volatile int cv_c236_user_off, cv_c236_low, g_cv_c236_oom; static int g_cv_c236, g_sh8_ok = 1;
static int cv_c236_frame_ok(void) { return !cv_c236_user_off || cv_c236_low == 1; }
"""
CALL = "    if (cv_gov_step_block(now, t_nat, felt, vb_cls, nm_gov, sum)) return;\n"


def source(live: str) -> str:
    """The 2.36 tier's switches of the rule, without the tier (the other suites build the canvas without it as well)."""
    i, j = live.index("/* STEP, see cv_gov_step_late */"), live.index("static uint32_t cv_gov_cheapest(void)\n{")
    return live[:i] + STUB + live[i:j].replace("#if CV_C236", "#if 1") + live[j:]


def run() -> subprocess.CompletedProcess:
    return subprocess.run([str(T.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(T.build_bin())], capture_output=True, text=True, timeout=300)


BROKEN = [
    ("a step to what takes longer", "    if (cv_gov_236_least()) return CV_GOV_FULL;\n", ""),
    ("by number, not by time", "cv_gov_c236_route() && cv_gov_way_us[0] <= cv_gov_way_us[1];", "cv_gov_c236_route() && cv_gov_way_us[0] > cv_gov_way_us[1];"),
    ("the first probe at once", "cv_gov_step_ok < CV_GOV_STEP_US << cv_gov_step_bo", "cv_gov_step_ok < 1u"),
    ("the pause never grows", "if (back) { cv_gov_tier = CV_GOV_FULL; if (cv_gov_step_bo < 3u) cv_gov_step_bo++; }", "if (back) cv_gov_tier = CV_GOV_FULL;"),
    ("a game late by itself counts", "return alone < felt && cv_gov_harm(", "return cv_gov_harm("),
    ("one tier only", "            if (cv_gov_step_236()) cv_gov_step_down(", "            if (0) cv_gov_step_down("),
    ("the old answer for a new scene", "cv_gov_tier == CV_GOV_FULL && !cv_gov_step_low() && !cv_gov_236_least();", "cv_gov_tier == CV_GOV_FULL && !cv_gov_step_low();"),
    ("stuck at 29", "        if (ex >= felt) return 0;\n        cv_gov_step_ok", "        if (ex >= felt / 2) return 0;\n        cv_gov_step_ok"),
    ("never up again", "        cv_gov_step_set(2);\n", "        return 0;\n"),
    ("in every game", "static int cv_gov_step_on(void) { return cv_gov_step_file > 0 || (!cv_gov_step_file && cv_gov_step_ahead); }", "static int cv_gov_step_on(void) { return 1; }"),
    ("found anew each time", "    if (cv_gov_step_n && cv_gov_nofg_t", "    if (0 && cv_gov_nofg_t"),
]


def main() -> None:
    a = T.C_BODY.index("int main(int argc, char **argv)")
    b = T.C_BODY.index("    /* Optional CLI replay mode")
    body = T.C_BODY
    T.C_BODY = body[:a] + P.HELP + body[a:b] + MAIN
    real, live = T.SRC, source((T.SRC / "canvas_live.h").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as d:
        T.SRC = pathlib.Path(d)
        for h in [*real.glob("*.h"), *real.glob("*.c")]:
            shutil.copy(h, d)

        def build(text):
            (T.SRC / "canvas_live.h").write_text(text, encoding="utf-8")
            return run()
        r = build(live)
        print(r.stdout[-6000:])
        assert not r.returncode, r.stderr[-1500:]
        off = [x for x in r.stdout.splitlines() if x.startswith("off:")]
        for name, x, y in BROKEN:
            assert live.count(x) == 1, name
            assert build(live.replace(x, y)).returncode or name == "never", f"a broken copy passes: {name}"
        # nothing of the rule in the code: the scenes by chance alone
        i, j = live.index(CALL), live.index("        if (cv_gov_step_here(vb_cls, nm_gov) && mt == t_nat")
        k = live.index("            cv_gov_step_off(now, cv_gov_before, t_nat)) return;\n", j) + len("            cv_gov_step_off(now, cv_gov_before, t_nat)) return;\n")
        bare = live[:j] + live[k:]
        bare = bare[:i] + bare[i + len(CALL):]
        T.C_BODY = body[:a] + P.HELP + body[a:b] + MAIN[:MAIN.index("    NEW(0u); RUN(8, 28500); ASSERT(downs == 1u && cv_c236_low == 1 && cv_gov_tier")] + MAIN[MAIN.index("    /* switched off: scenes"):]
        one, two = build(bare), build(live)
        assert not one.returncode and not two.returncode, one.stderr[-800:] + two.stderr[-800:]
        x, y = ([q for q in z.stdout.splitlines() if q.startswith("off:")] for z in (one, two))
        assert x and x == y, (x, y, off)
        T.SRC = real
    print("broken copies fail; switched off it is the governor without the rule:", x[0])
    main_c = (real / "main.c").read_text(encoding="utf-8")
    assert "cv_gov_step_file = t[0] == '1' ? 1 : -1;" in main_c and main_c.count("cv_gov_step_file") == 1
    ahead = (real / "vout_ahead_ps4.h").read_text(encoding="utf-8")
    assert ahead.count("cv_gov_step_ahead = 1;") == 1 and ahead.count("cv_gov_step_ahead = 0;") == 1 and "cv_gov_step_ahead = " not in main_c
    ask = (real / "canvas_live.h").read_text(encoding="utf-8")
    assert "vec != 1u && !c2 && cv_gov_tier == CV_GOV_FULL)\n            __atomic_store_n(&cv_c236_ask, 1u" in ask, "a frame that only checks vectors asks for the tier's memory too"
    print("test_gov_step: PASS")


if __name__ == "__main__":
    main()
