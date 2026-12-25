#!/usr/bin/env python3
"""Canvas stops are visible in the log (review item 7 of CODE_REVIEW, 6b3fe7b).

Runs the real canvas_live.h (canvas_build, canvas_harvest, canvas_submit_error) with the mock GPU of
test_canvas_runtime.py (same stubs, the log is recorded) and checks:
 1. scanout format / size / pitch change after activation (HDR on, other mode): the canvas keeps returning 0 as before,
    one log line per episode, again at most every 30 s while it lasts, and one line when the canvas runs again;
 2. frames skipped because the previous canvas frame is still on the GPU are counted in the PASSES line
    (gpu_busy_skips); a canvas frame that does not finish for 90 frames is logged once, and given up when the GPU has
    been seen past it since: a GPU flip sent later is on the screen (cv_passed_look, called by main.c's mon_thread);
 3. a submit failure no longer stops the canvas for good when it is safe to retry: the failed frame finished on the
    GPU (its label arrived), after a pause (2, 4, 8 s), at most 3 times per session; a failed frame that never finishes,
    or a 4th failure, stops it for the session with one log line.
"""
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
RT = (ROOT / "tools" / "tests" / "test_canvas_runtime.py").read_text(encoding="utf-8")
MAIN = (SRC / "main.c").read_text(encoding="utf-8")
DESC = (SRC / "fg8_table.h").read_text(encoding="utf-8")
T_SRC = DESC[DESC.index("static uint64_t g_scan_lin_lo"):DESC.index("static inline void fill_pcopy8_table")]   # as test_canvas_runtime


def macro(name: str) -> str:
    lines = MAIN.splitlines()
    i = next(i for i, line in enumerate(lines) if line.startswith("#define " + name + "("))
    out = [lines[i]]
    while out[-1].endswith("\\"):
        i += 1
        out.append(lines[i])
    return "\n".join(out) + "\n"


PRE = RT[RT.index("pre=r'''") + len("pre=r'''"):RT.index("\n'''\n    checks=r'''")]
LG_STUB = "static void lg(const char *msg,...) {(void)msg;}"
assert LG_STUB in PRE
PRE = PRE.replace(LG_STUB, r"""
extern char *strstr(const char *, const char *);
static const char *lg_fmt[8192]; static unsigned lg_n;
static void lg(const char *msg,...) { if (lg_n < 8192u) lg_fmt[lg_n++] = msg; }
static unsigned lg_count(const char *needle) {
    unsigned n = 0;
    for (unsigned i = 0; i < lg_n; i++) n += strstr(lg_fmt[i], needle) != 0;
    return n;
}""")

# another thread stops the canvas for good while the submit thread is on its way: in the log call, or in the clock
TIME_STUB = "static uint64_t sceKernelGetProcessTime(void) { return simulated_us+=500u; }"
assert PRE.count(TIME_STUB) == 1
PRE = PRE.replace(TIME_STUB, "static int *stop_in_time, *stop_in_lg;\nstatic uint64_t sceKernelGetProcessTime(void) { if (stop_in_time) { *stop_in_time = 1; stop_in_time = 0; } return simulated_us+=500u; }")
PRE = PRE.replace("static void lg(const char *msg,...) { if", "static int *stop_in_lg;\nstatic void lg(const char *msg,...) { if (stop_in_lg) { *stop_in_lg = 1; stop_in_lg = 0; } if")

CHECKS = r"""
#include "canvas_live.h"
/* main.c's cv_pool_need (canvas lite), as in the checks of test_canvas_runtime.py */
static size_t cv_pool_need(void) { return g_cv_lite == 1 ? CV_LITE_POOL_HIST : g_cv_lite == 2 ? CV_LITE_POOL_RING : CV_POOL_BYTES; }
#define CHECK(x) do { if (!(x)) { printf("cvfix canvas check line %d failed: %s\n", __LINE__, #x); return __LINE__; } } while (0)
static uint32_t tail[64], *dcb;
static const uint64_t B = 0x123400000ull, MID = 0x125000000ull;
static uint32_t seq = 1;
static uint32_t build(uint32_t pitch) {
    simulated_us += 33333u;
    return canvas_build(&dcb, B, MID, pitch, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
}
/* the GPU finished canvas frame s: increasing timestamps (GPU ticks) and the label */
static void fin(uint32_t s) {
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    uint64_t base = 1000000ull * s;
    for (unsigned i = 0; i <= CV_COUNT; i++) t[i] = base + 100u * i;
    t[CV_COUNT + 1u] = t[CV_WAIT_PASS] + 10u;
    *(float *)(g_work + CV_RESET_OFFSET) = 0.f;
    *cv_label = s;
}
static int frame_ok(void) { uint32_t n = build(1920); if (n) { fin(seq); } seq++; return n != 0; }
int main(void) {
    tail[0] = PKT3(0x10, 63, 0);
    CHECK(frame_ok());
    CHECK(frame_ok());

    /* 0. the flush over the game's frame before it is read: all rows of a tiled one on a Neo (review 17), else as it always was */
    for (int k = 0; k < 4; k++) {
        const uint32_t tile = k & 1 ? 10u : 8u, want = k == 3 ? 2048u * 1152u * 4u >> 8 : 1920u * 1088u * 4u >> 8;
        uint32_t n, seen = 0;
        g_t_is_neo = k >> 1; simulated_us += 33333u;
        n = canvas_build(&dcb, B, MID, 1920, tile, seq % 4u, seq, 33333, 1, 1, 15, tail);
        CHECK(n); fin(seq); seq++;
        for (uint32_t i = 0; i + 6u < n && !seen; i++)
            if (dcb[i] == PKT3(0x58, 6, 0) && dcb[i + 1u] == 0x82003fc0u && dcb[i + 4u] == (uint32_t)(B >> 8)) seen = dcb[i + 2u];
        printf("Neo %d tile %u: 0x%x\n", k >> 1, tile, seen);
        CHECK(seen == want);
    }
    g_t_is_neo = 0;
    CHECK(frame_ok());
    CHECK(frame_ok());

    /* 1. HDR switch after activation: dfmt 9 */
    g_t_dfmt = 9u;
    for (int i = 0; i < 10; i++) { CHECK(!build(1920)); seq++; }
    printf("dfmt 9 for 10 frames: %u log lines\n", lg_count("CANVAS: native frames since"));
    CHECK(lg_count("CANVAS: native frames since") == 1u);
    simulated_us += 31000000u;
    CHECK(!build(1920)); seq++;
    CHECK(lg_count("CANVAS: native frames since") == 2u);
    g_t_dfmt = 10u;
    CHECK(frame_ok());
    CHECK(lg_count("CANVAS: running again") == 1u);
    CHECK(!build(1792)); seq++;                               /* pitch change: a new episode */
    CHECK(!build(1792)); seq++;
    CHECK(lg_count("CANVAS: native frames since") == 3u);
    CHECK(frame_ok());
    CHECK(lg_count("CANVAS: running again") == 2u);

    /* 2. GPU busy skips in the PASSES line */
    unsigned passes0 = lg_count("PASSES ms: mode ");
    for (int i = 0; i < 200 && lg_count("PASSES ms: mode ") == passes0; i++) {
        CHECK(build(1920));
        uint32_t s = seq++;
        if (i % 3 == 0) { CHECK(!build(1920)); seq++; }       /* previous canvas frame still on the GPU */
        fin(s);
    }
    printf("PASSES lines %u, with gpu_busy_skips %u\n", lg_count("PASSES ms: mode ") - passes0, lg_count("gpu_busy_skips"));
    CHECK(lg_count("PASSES ms: mode ") > passes0);
    CHECK(lg_count("gpu_busy_skips") >= 1u);
    CHECK(build(1920));                                       /* a canvas frame that does not finish */
    uint32_t stuck = seq++;
    for (int i = 0; i < 120; i++) { CHECK(!build(1920)); seq++; }
    CHECK(lg_count("still on the GPU") == 1u);
    fin(stuck);
    CHECK(frame_ok());

    /* 2b. a canvas frame that never finishes: given up only once the GPU was seen past it twice after frame 90 */
    CHECK(build(1920)); seq++;
    cv_gpu_passed += 5u;                                      /* before frame 90 it proves nothing */
    for (int i = 0; i < 300; i++) { CHECK(!build(1920)); seq++; }
    CHECK(cv_pending_seq && lg_count("given up") == 0u);      /* not seen: native, as before */
    cv_gpu_passed++; CHECK(!build(1920)); seq++; CHECK(cv_pending_seq);
    cv_gpu_passed++; CHECK(!build(1920)); seq++;
    CHECK(!cv_pending_seq && cv_need_cold && lg_count("given up") == 1u);
    CHECK(frame_ok());
    CHECK(frame_ok());
    /* the label came, the timestamps did not (another writer): the same way out */
    CHECK(build(1920)); *cv_label = cv_pending_seq; seq++;
    for (int i = 0; i < 90; i++) { CHECK(!build(1920)); seq++; }
    cv_gpu_passed += 2u; CHECK(!build(1920)); seq++;
    CHECK(!cv_pending_seq && lg_count("given up") == 2u);
    CHECK(frame_ok());

    /* 2c. what the monitor sees. sent / shown: flips; one look a frame, as with monev */
    {
        uint32_t p0 = cv_gpu_passed;
        uint64_t shown = 1000;
        cv_passed_look(shown, 3, 7u);
        for (int i = 0; i < 50; i++) cv_passed_look(shown, 3, 7u);        /* the GPU hangs: nothing comes on the screen */
        CHECK(cv_gpu_passed == p0);
        for (int i = 0; i < 3; i++) cv_passed_look(++shown, 3, 7u);       /* the 3 flips that were on their way prove nothing */
        CHECK(cv_gpu_passed == p0);
        cv_passed_look(++shown, 3, 7u);                                   /* one sent later is shown; the queue was never empty */
        CHECK(cv_gpu_passed == p0 + 1u);
        for (int i = 0; i < 40; i++) cv_passed_look(++shown, 3, 7u);      /* 4 flips each */
        CHECK(cv_gpu_passed == p0 + 11u);
        for (uint32_t i = 0; i < 40u; i++) cv_passed_look(++shown, 1, 8u + i);   /* flips of the CPU: no proof */
        CHECK(cv_gpu_passed == p0 + 11u);
        cv_passed_look(++shown, 0, 47u);                                  /* still one that was on its way */
        CHECK(cv_gpu_passed == p0 + 11u);
        cv_passed_look(++shown, 0, 47u);
        CHECK(cv_gpu_passed == p0 + 12u);
        shown = 0; cv_passed_look(shown, 2, 47u);                         /* the output was opened again: the count starts over */
        CHECK(cv_gpu_passed == p0 + 12u);
        shown = 3; cv_passed_look(shown, 0, 47u);
        CHECK(cv_gpu_passed == p0 + 13u);
        /* the whole way: a stuck frame, one look a game frame, the queue never empty */
        CHECK(build(1920)); seq++;
        int f = 0;
        while (cv_pending_seq && f < 300) { cv_passed_look(++shown, 2, 47u); CHECK(!build(1920)); seq++; f++; }
        printf("a stuck frame is given up after %d frames\n", f);
        CHECK(f > 90 && f <= 97 && lg_count("given up") == 3u);
        CHECK(frame_ok());
    }

    /* 2d. the GPU is seen past it every frame while one is stuck: no load, so the governor keeps its tier */
    for (int i = 0; i < 100; i++) CHECK(frame_ok());
    uint32_t tier = cv_gov_tier, steps = lg_count("4 gpu_busy_skips");
    CHECK(tier != CV_GOV_OFF);
    CHECK(build(1920)); seq++;
    for (int i = 0; i < 100 && cv_pending_seq; i++) { cv_gpu_passed++; CHECK(!build(1920)); seq++; }
    CHECK(!cv_pending_seq && cv_gov_tier == tier && !cv_gov_busy && lg_count("4 gpu_busy_skips") == steps);
    /* lost frames again and again: after the 8th of the session the canvas stays native */
    while (lg_count("given up") < 8u) {
        CHECK(!cv_fault && build(1920)); seq++;
        for (int i = 0; i < 100 && cv_pending_seq; i++) { cv_gpu_passed++; CHECK(!build(1920)); seq++; }
        CHECK(!cv_pending_seq);
    }
    CHECK(cv_fault == 1 && lg_count("never reported back") == 1u);
    CHECK(!build(1920)); seq++;
    cv_fault = 0;                                             /* test only: start over */
    CHECK(frame_ok());

    /* 3a. submit failure, the failed frame never finishes: native for the session */
    CHECK(build(1920));
    seq++;
    canvas_submit_error((int32_t)0x80020001);
    CHECK(cv_fault);
    simulated_us += 5000000u;
    CHECK(!build(1920)); seq++;
    simulated_us += 100000000u;
    CHECK(!build(1920)); seq++;
    printf("submit failure, frame never finished: %u give-up lines\n", lg_count("no retry after the submit failure"));
    CHECK(lg_count("no retry after the submit failure") == 1u && lg_count("CANVAS: retry") == 0u);
    fin(cv_pending_seq);                                      /* test only: start over */
    cv_fault = 0;
    CHECK(frame_ok());

    /* 3a'. stopped for good meanwhile (an own pool goes back, review 16): neither the retry nor a new failure takes that away */
    cv_fault = 2; cv_fault_t = 0; cv_pending_seq = 0;
    canvas_retry_check(); CHECK(cv_fault == 0 && cv_retries == 1u);
    cv_fault = 2; cv_fault_t = 0; stop_in_time = &cv_fault;
    canvas_retry_check(); CHECK(!stop_in_time && cv_fault == 1 && cv_retries == 1u);
    cv_fault = 0; stop_in_lg = &cv_fault;
    canvas_submit_error((int32_t)0x80020001); CHECK(!stop_in_lg && cv_fault == 1);
    simulated_us += 100000000u; CHECK(!build(1920)); seq++; CHECK(cv_fault == 1);
    cv_fault = 0; cv_retries = 0; lg_n = 0;                   /* test only: start over */
    lg("CANVAS: no retry after the submit failure");          /* the one of 3a, counted below */
    CHECK(frame_ok());

    /* 3b. submit failure, the frame finished: retry after 2, 4, 8 s, at most 3 times */
    for (unsigned k = 0; k < 4u; k++) {
        CHECK(build(1920));
        uint32_t s = seq++;
        canvas_submit_error((int32_t)0x80020001);
        fin(s);
        CHECK(!build(1920)); seq++;                           /* no retry before the pause */
        simulated_us += (2000000u << k) + 100000u;
        uint32_t n = build(1920);
        printf("submit failure %u, frame finished: %s\n", k + 1u, n ? "retried" : "native");
        if (k < 3u) { CHECK(n); fin(seq); }
        else CHECK(!n);
        seq++;
    }
    CHECK(lg_count("CANVAS: retry") == 3u && lg_count("no retry after the submit failure") == 2u);
    simulated_us += 600000000u;
    CHECK(!build(1920));
    printf("cvfix canvas (item 7): all checks passed\n");
    return 0;
}
"""


def main() -> None:
    mon = MAIN[MAIN.index("static void *mon_thread(void *arg)"):]
    mon = mon[:mon.index("\n}\n")]
    call = "        cv_passed_look(fs.count, fs.flipPendingNum, __atomic_load_n(&g_vo_raw_n, __ATOMIC_ACQUIRE));"
    raw = MAIN[MAIN.index("static int32_t vo_submit_flip_raw("):]
    raw = raw[:raw.index("\n}\n")]
    assert re.search(r"add_fetch\(&g_vo_raw_n.*\n.*HOOK_CONTINUE\(sceVideoOutSubmitFlip.*\n.*add_fetch\(&g_vo_raw_n", raw), "a CPU flip is counted before and behind the call"
    assert MAIN.count("cv_passed_look(") == 1 and "\n" + call in mon, "every look of the monitor is told, in no branch"
    code = macro("PKT3") + PRE + T_SRC
    code += macro("PASS_BARRIER") + macro("SET_PASS") + CHECKS
    out = ROOT / "build" / "tests" / "cvfix"
    out.mkdir(parents=True, exist_ok=True)
    src = out / "cvfix_canvas.c"
    src.write_text(code, encoding="utf-8")
    llvm = pathlib.Path(json.loads((ROOT / "config.json").read_text())["llvm_bin"])
    bc = out / "cvfix_canvas.bc"
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-I", str(SRC),
                    "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], check=True)


if __name__ == "__main__":
    main()
