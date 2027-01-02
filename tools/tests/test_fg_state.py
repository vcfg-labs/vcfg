#!/usr/bin/env python3
"""FGSTATE (#13, CUSA04841): the LATENCY "FG" token tells whether generated frames really reach the screen.

Compiles the real classic/source/fg_state.h on the PC and checks:
  1. the LATENCY token: "on" only with generated frames on screen in the window; not set up -> "off" (as before);
     set up but none shown -> "paused (<reason>)".
  2. the reason: first false term of the flip hooks' want_fg / can_fg8, canvas_build's 0, and the window fallbacks
     (no flips, native pass-through, generated but not shown).
  3. FGSTATE lines: one per change between generating and not generating, none before the first generating window.
  4. main.c wiring (source text): both flip hooks note the hibernation gate, the gate decision and an empty canvas
     build; the monitor thread prints FGSTATE and feeds the LATENCY line from fgs_status.
  5. pass-through exits: each has its own reason in both hooks, and main.c's fgs_pass (compiled here) says each reason
     once per flip path.
"""
from __future__ import annotations
import json, os, pathlib, re, subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = pathlib.Path(os.environ.get("VCFG_TEST_OUT", str(ROOT / "build" / "tests" / "fg_state"))).resolve()

C = r"""
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "fg_state.h"
static int fails;
#define CHECK(c) do { if (!(c)) { printf("CHECK FAILED line %d: %s\n", __LINE__, #c); fails++; } } while (0)
static int inject_state;
#define g_gpu_state inject_state
#define INJECT_AFTER_FLIPS 120
#define gate_flips(n) (n)   /* the set-up was not late: test_flip_files.py */
#define post_stop(vout, count) 0   /* post_only is off: test_post_only.py has its own cases */
static int g_lines;
static char g_line[256];
static void lg(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt); vsnprintf(g_line, sizeof(g_line), fmt, ap); va_end(ap);
    g_lines++;
}
static FgsGate g_now;
static FgsGate fgs_gate_now(void) { return g_now; }
@PASS@
static FgsGate all_ok(void)
{
    FgsGate g = { 0, 0, 1, 0, 0, 1, 1, 1, 1, 1, 1, 1 };
    return g;
}
int main(void)
{
    char b[32];
    /* 1. the LATENCY token */
    CHECK(strcmp(fgs_status(b, sizeof(b), 1, 5, FGW_NONE), "on") == 0);
    CHECK(strcmp(fgs_status(b, sizeof(b), 0, 5, FGW_CONFIG_OFF), "on") == 0);     /* frames on screen win */
    CHECK(strcmp(fgs_status(b, sizeof(b), 0, 0, FGW_CONFIG_OFF), "off") == 0);
    CHECK(strcmp(fgs_status(b, sizeof(b), 1, 0, FGW_GOV_BUSY), "paused (gov_busy)") == 0);
    CHECK(strcmp(fgs_status(b, sizeof(b), 1, 0, FGW_HIBERNATION), "paused (hibernation)") == 0);
    CHECK(strcmp(fgs_status(b, sizeof(b), 1, 0, 999), "paused (?)") == 0);
    for (unsigned w = 0; w < FGW_N; w++) {
        const char *s = fgs_status(b, sizeof(b), 1, 0, w);
        CHECK(strlen(s) < sizeof(b) - 1);                                          /* no truncated name */
        for (const char *p = fgs_why_name(w); *p; p++) CHECK((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_');
    }
    printf("LATENCY token: on / off / paused (<reason>)\n");

    /* 2. reasons, in the order of the hooks' terms */
    FgsGate g = all_ok();
    CHECK(fgs_gate_why(&g) == FGW_NONE);
    g = all_ok(); g.inert = 2; g.mode8 = 0; CHECK(fgs_gate_why(&g) == FGW_SAFE_MODE);
    g = all_ok(); g.inert = 1; CHECK(fgs_gate_why(&g) == FGW_INERT);
    g = all_ok(); g.fg_off_kept = 1; CHECK(fgs_gate_why(&g) == FGW_FG_OFF);
    g = all_ok(); g.fg_off_kept = 1; g.framegen = 0; CHECK(fgs_gate_why(&g) == FGW_CONFIG_OFF);
    g = all_ok(); g.det60_kept = 1; CHECK(fgs_gate_why(&g) == FGW_GAME_60FPS);
    g = all_ok(); g.fg60_hold = 1; CHECK(fgs_gate_why(&g) == FGW_FG60_HOLD);
    g = all_ok(); g.fg60_hold = 64; g.vout_late = 1; CHECK(fgs_gate_why(&g) == FGW_VOUT_LATE);   /* a hold too, with a name of its own */
    g = all_ok(); g.mode8 = 0; CHECK(fgs_gate_why(&g) == FGW_NOT_MODE8);
    g = all_ok(); g.work = 0; CHECK(fgs_gate_why(&g) == FGW_NO_WORK);
    g = all_ok(); g.sh8 = 0; CHECK(fgs_gate_why(&g) == FGW_SHADER);
    g = all_ok(); g.fmt = 0; CHECK(fgs_gate_why(&g) == FGW_FORMAT);
    g = all_ok(); g.res = 0; CHECK(fgs_gate_why(&g) == FGW_RESOLUTION);
    g = all_ok(); g.idx = 0; CHECK(fgs_gate_why(&g) == FGW_BUFFER_INDEX);
    g = all_ok(); g.mbufs = 0; CHECK(fgs_gate_why(&g) == FGW_MID_BUFFERS);
    CHECK(fgs_canvas_why(1, 1, 1, 3) == FGW_HIBERNATION);
    CHECK(fgs_canvas_why(0, 1, 1, 3) == FGW_CANVAS_FAULT);
    CHECK(fgs_canvas_why(0, 0, 1, 3) == FGW_GOV_BUSY);
    CHECK(fgs_canvas_why(0, 0, 0, 3) == FGW_CANVAS_STOP);
    CHECK(fgs_canvas_why(0, 0, 0, 0) == FGW_CANVAS_SKIP);
    CHECK(fgs_window_why(FGW_GOV_BUSY, 0, 1, 120, 0) == FGW_NO_FLIPS);
    CHECK(fgs_window_why(FGW_GOV_BUSY, 1, 0, 120, 0) == FGW_NATIVE_PATH);
    CHECK(fgs_window_why(FGW_GOV_BUSY, 1, 1, 120, 0) == FGW_GOV_BUSY);
    CHECK(fgs_window_why(FGW_NONE, 1, 1, 120, 0) == FGW_NOT_SHOWN);
    /* the GPU block is down: what it would have set up is no reason of its own, a setting is */
    g = all_ok(); g.work = g.sh8 = g.mbufs = g.idx = 0; CHECK(fgs_gpu_why(g) == FGW_GPU_NOT_READY);
    g.fmt = 0; CHECK(fgs_gpu_why(g) == FGW_FORMAT);
    g.det60_kept = 1; CHECK(fgs_gpu_why(g) == FGW_GAME_60FPS);
    CHECK(strcmp(fgs_why_name(FGW_TOO_MANY_DCB), "too_many_dcb") == 0);
    CHECK(strcmp(fgs_why_name(FGW_NO_SCRATCH), "no_scratch") == 0);
    CHECK(strcmp(fgs_why_name(FGW_BAD_DCB), "bad_dcb") == 0);
    CHECK(strcmp(fgs_why_name(FGW_NO_FLIP_PACKET), "no_flip_packet") == 0);
    CHECK(strcmp(fgs_why_name(FGW_GPU_NOT_READY), "gpu_not_ready") == 0);
    CHECK(strcmp(fgs_why_name(FGW_UPSCALE_PASS), "upscale_pass") == 0);
    CHECK(strcmp(fgs_why_name(FGW_NO_ROOM), "no_room") == 0);
    CHECK(strcmp(fgs_why_name(FGW_NATIVE_PATH), "native_path") == 0);
    CHECK(strcmp(fgs_why_name(FGW_NO_FLIPS), "no_flips") == 0);
    CHECK(strcmp(fgs_why_name(FGW_NOT_SHOWN), "not_shown") == 0);
    CHECK(strcmp(fgs_why_name(FGW_VOUT_LATE), "vout_late") == 0);
    printf("reasons: gate terms, canvas build, window fallbacks\n");

    /* 3. a 2 s window of 120 refreshes, real (even) and generated (odd) in turn, one flip each. step 2: the monitor wakes on
       alternate vblanks only and sees real frames only. step 1, no generated frame ever on screen: all seen, none of them */
    for (int step = 2; step >= 1; step--) {
        uint64_t last = 0, flips = 0;
        uint32_t unseen = 0, missed = 0, mids = 0, reals = 0, holds = 0;
        for (uint64_t vb = 1000; vb <= 1120; vb += (uint64_t)step) {
            const uint32_t u = fgs_vb_unseen(&last, vb);
            const int mid = step == 2 && (vb & 1u);
            unseen += u;
            if (flips) { missed += fgs_missed(vb - flips - 1u, u); holds += (uint32_t)fgs_hold_seen(vb - flips, u); }
            flips = vb;
            mids += (uint32_t)mid;
            reals += (uint32_t)!mid;
        }
        const uint32_t why = fgs_window_why(FGW_NONE, 1, 1, 120, unseen);
        const char *tok = fgs_status(b, sizeof(b), 1, mids, why);
        CHECK(mids == 0 && reals > 0 && missed == 0);
        if (step == 2) CHECK(unseen == 60 && holds == 0 && why == FGW_UNSEEN && strcmp(tok, "unseen") == 0);
        else CHECK(unseen == 0 && holds == 120 && why == FGW_NOT_SHOWN && strcmp(tok, "paused (not_shown)") == 0);
    }
    CHECK(fgs_window_why(FGW_NONE, 1, 1, 120, 30) == FGW_NOT_SHOWN);   /* 75% seen is enough */
    CHECK(fgs_window_why(FGW_NONE, 1, 1, 120, 31) == FGW_UNSEEN);
    CHECK(fgs_window_why(FGW_GOV_BUSY, 1, 1, 120, 60) == FGW_GOV_BUSY);   /* a reason the hooks noted stays */
    CHECK(strcmp(fgs_status(b, sizeof(b), 0, 0, FGW_UNSEEN), "off") == 0);
    CHECK(fgs_hold_seen(1, 3) && fgs_hold_seen(2, 0) && !fgs_hold_seen(2, 1));
    CHECK(fgs_missed(3, 1) == 2 && fgs_missed(1, 5) == 0);
    { uint64_t last = 50; CHECK(fgs_vb_unseen(&last, 10) == 0 && fgs_vb_unseen(&last, 11) == 0); }   /* count restarted */
    printf("unseen: a monitor on every second refresh gives the unseen token, not not_shown\n");

    /* 4. one line per reason and path; the reason is noted on every frame */
    for (int i = 0; i < 50; i++) fgs_pass(FGW_BAD_DCB, 0, "x");
    CHECK(g_lines == 1 && g_fgs_noted == 50 && g_fgs_why == FGW_BAD_DCB && strstr(g_line, "(SubmitAndFlip): bad_dcb: x"));
    fgs_pass(FGW_BAD_DCB, 1, "x"); fgs_pass(FGW_BAD_DCB, 1, "x");
    CHECK(g_lines == 2 && strstr(g_line, "(SubmitFlip): bad_dcb: x"));
    fgs_pass(FGW_N - 1, 0, "last"); CHECK(g_lines == 3);
    g_lines = 0; g_now = all_ok(); g_now.work = 0;
    for (uint32_t f = 120; f < 300; f++) fgs_pass_gpu(0, f);                       /* still starting: noted, not said */
    CHECK(g_lines == 0 && g_fgs_why == FGW_GPU_NOT_READY);
    fgs_pass_gpu(0, 300); fgs_pass_gpu(0, 301); CHECK(g_lines == 1 && strstr(g_line, "gpu_not_ready"));
    g_gpu_state = -1; fgs_pass_gpu(1, 120); CHECK(g_lines == 2 && strstr(g_line, "failed"));
    printf("pass-through: one line per reason and flip path\n");

    /* 5. transitions: the #13 shape (setup, generating, stop at ~209 s, back) */
    FgsTrack t = { 0 };
    static const int win[] = { 0, 0, 1, 1, 1, 0, 0, 0, 1, 0 };
    static const int due[] = { 0, 0, 1, 0, 0, 1, 0, 0, 1, 1 };
    for (unsigned i = 0; i < sizeof(win) / sizeof(win[0]); i++) CHECK(fgs_step(&t, win[i]) == due[i]);
    CHECK(t.n == 4 && t.on == 0);
    FgsTrack never = { 0 };
    for (int i = 0; i < 50; i++) CHECK(fgs_step(&never, 0) == 0);
    printf("FGSTATE: one line per change, none before the first generating window\n");
    return fails ? 1 : 0;
}
"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    m = (SRC / "main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    c = OUT / "fg_state_test.c"
    a = m.index("static volatile uint32_t g_fgs_why = 0")
    g = m.index("static void fgs_pass_gpu(")
    c.write_text(C.replace("@PASS@", m[a:m.index("// FTRACE (pace_policy.h)", a)] + m[g:m.index("\n}\n", g) + 3]), encoding="utf-8")
    exe = OUT / "fg_state_test.exe"
    subprocess.run([str(LLVM / "clang.exe"), "-O1", "-Wall", "-Werror", "-I", str(SRC), str(c), "-o", str(exe)], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    print(r.stdout, end="")
    assert r.returncode == 0, "fg_state host checks failed"

    assert '#include "fg_state.h"' in m
    hib = [i.end() for i in re.finditer(r"if \(on_sub_hibernation_gate\([^\n]*\) \{\n", m)]
    assert len(hib) == 2, "both flip hooks have the hibernation gate"
    for i in hib:
        assert m[i:i + 200].lstrip().startswith("fgs_note(FGW_HIBERNATION);"), "the gate notes hibernation first"
    assert m.count("fgs_note(can_fg8 && want_fg ? FGW_NONE : hib_skip ? FGW_HIBERNATION : fgs_gate_why_now());") == 2, "both hooks note the gate"
    # feat120 PRES: the else branch also clears the slot planner's expectation, so it has braces now
    assert len(re.findall(r"\} else (?:\{\s*)?fgs_note\(fgs_canvas_why_now\(\)\);", m)) == 2, "both hooks note an empty canvas build"
    gnm = m[m.index("static int32_t flip_inner_ex(int has_wl"):m.index("int32_t sceGnmSubmitAndFlipCommandBuffers_hook(")]
    vout = m[m.index("int32_t sceVideoOutSubmitFlip_hook("):]
    vout = vout[:vout.index("\n}\n")]
    for why in ("FGW_TOO_MANY_DCB", "FGW_BAD_DCB", "FGW_NO_FLIP_PACKET"):   # a SubmitFlip call carries no command buffers
        assert f"fgs_note({why});" in gnm and why not in vout, why
    for hook, path in ((gnm, 0), (vout, 1)):
        for why in ("FGW_UPSCALE_PASS", "FGW_BUFFER_INDEX", "FGW_NO_ROOM"):
            assert hook.count(f"fgs_pass({why}, {path}, ") == 1, (why, path)
        assert hook.count(f"fgs_pass_gpu({path}, ") == 1
        ups = hook.index("if (ups < 0) {")
        assert hook.index("fgs_pass(FGW_UPSCALE_PASS", ups) < hook.index("return ", ups)
        room = hook.index("!fg_submit_try_enter(can_fg8, hib_skip)) {")
        assert room < hook.index("fgs_pass(FGW_NO_ROOM", room) < hook.index("return ", room)
    assert gnm.count("command buffers in one flip, limit") == 1, "the line about too many command buffers stays the only one"
    mon = m[m.index("static FgsTrack fgs_trk;"):m.index('lgd("CADENCE')]
    assert 'lg("FGSTATE on f=%u n=%u\\n"' in mon and 'lg("FGSTATE off reason=%s f=%u n=%u\\n"' in mon
    assert "fgs_status(lat_fg_b, sizeof(lat_fg_b), lat_fg_set, fgs_mids, fgs_why)" in mon
    assert re.search(r"\(unsigned long long\)g_lat_n, lat_fg, g_cfg\.preset, pend_max\);", mon), "LATENCY prints lat_fg"
    for part in ("fgs_vb_unseen(&seen_vb, vs.count)", "fgs_missed(fs.count - last_count - 1, flip_unseen)",
                 "vs.count - win_vb, g_mon_unseen)", "if (!fgs_blind && fgs_step(", "unseen %u) |",
                 "fgs_hold_seen(fs.count - last_count, flip_unseen)", "if (fgs_hold_seen(nf, flip_unseen)) g_mon_gaps++;"):
        assert part in m, part
    print("main.c wiring: hibernation / gate / canvas notes in both hooks; FGSTATE and LATENCY in the monitor")
    print("test_fg_state: all checks passed")


if __name__ == "__main__":
    main()
