#!/usr/bin/env python3
"""post_only: the game's own frame is sharpened in place in a start without frame generation.

The real flip-hook lines, gpu_init, build_dcb_post8 and frame-120 code, in the harness of test_menu_always.py:
1. off: with post_only = 0 (every start of that test, FG on and FG off), and with post_only = 1 in the starts whose frame
   generation runs, each command list is the same byte for byte as with the hook lines from before post_only.
2. on: one in-place RCAS pass per real frame on the game's own buffer; no generated frame, no FG buffer, no DirectMemory,
   the flip rate left as without it.
3. each failure (format, size, memory, shader, more than 22 command buffers) and each switch (gate, healed title, two early
   crashes, both strengths 0) sends the game's own list out; a failure says why in one line.
4. cfg_slim lets the two strengths through for post_only without FG only; the two menu rows; the buffers that hold every
   k_beta_on name; the wiring of the second flip hook.
5. the launcher: "With FG off" = SHARPEN, its two rows, what it writes and maps.
"""
import os
import re
import sys

import test_menu_always as A
from test_menu_always import C, M, between, fn

SETUP = A.MAIN[A.MAIN.index("static int run(const Start *s)\n{"):A.MAIN.index("    /* 1. until frame 120")]
OLD_FILE = "g_file.sharpness = 40; g_file.upscale = 1;"
assert SETUP.count(OLD_FILE) == 1
MAIN = A.MAIN[:A.MAIN.index("static int run(const Start *s)\n{")] + r"""
#include <sys/wait.h>
#include <unistd.h>
static int g_key, g_sharp = 40, g_aa = 1, g_gate = 1, g_no_shader, g_oom;
""" + SETUP.replace("static int run(", "static int start(").replace(
    OLD_FILE, "g_file.sharpness = g_sharp; g_file.upscale = g_aa; g_file.post_only = g_key; g_post_ok = g_gate; g_adapt_oom_fg_off = g_oom;") + r"""
    frames(120, 0);
    return bad;
}
static uint64_t g_trace_sum = 1469598103934665603ull;
static void trace_mix(const void *p, size_t n) { const uint8_t *b = p; while (n--) g_trace_sum = (g_trace_sum ^ *b++) * 1099511628211ull; }
static void mix_state(void)
{
    int v[] = { (int)g_out_n, g_generated, g_work_taken, g_mbuf_state, g_gpu_state, g_flex_calls, g_dm_calls, (int)g_taken, g_game_flip_rate,
                g_fg_inert_rate, g_inject_on, (int)g_fgs_noted, (int)g_fgs_why, g_log_n };
    trace_mix(v, sizeof(v)); trace_mix(g_out, g_out_n * 4u);
}
static int play(const Start *s)              /* the trace of one start, the menu and the counter used in it */
{
    int bad = start(s);
    for (int i = 0; i < 700; i++) {
        if (i == 300) g_count = 23u;
        if (i == 340) g_count = 1u;
        frames(1, i >= 400 && i < 440 ? PAD_L3 | PAD_R3 : 0);
        mix_state();
    }
    return bad;
}
static uint64_t traced(const Start *s, int key, int old)     /* a process each: the addresses in the lists stay the same */
{
    int fd[2]; uint64_t h = 0;
    fflush(stdout);
    if (pipe(fd)) return 0;
    if (!fork()) {
        g_key = key; g_old = old;
        if (play(s)) g_trace_sum = 0;
        if (write(fd[1], &g_trace_sum, 8) != 8) _exit(1);
        _exit(0);
    }
    close(fd[1]);
    if (read(fd[0], &h, 8) != 8) h = 0;      /* 0: the child failed or crashed */
    close(fd[0]); wait(NULL);
    return h;
}
static int said(const char *w) { int n = 0; for (const char *p = g_log_buf; (p = strstr(p, w)); p++) n++; return n; }

static int off(void)
{
    int bad = 0, seen = 0;
    for (size_t i = 0; i < sizeof(k_start) / sizeof(k_start[0]); i++) {
        const Start *s = &k_start[i];
        const uint64_t a = traced(s, 0, 1), b = traced(s, 0, 0);
        CK(a && a == b);
        if (s->fg && s->ec < 2) { CK(traced(s, 1, 0) == a); seen++; }                        /* the key does nothing while FG is on */
        if (!strcmp(s->name, "FG off")) { const uint64_t c = traced(s, 1, 0); CK(c && c != a); seen += 100; }   /* the comparison can tell */
    }
    if (seen < 105) { printf("FAIL the table has %d starts\n", seen); bad = 1; }
    return bad;
}
static int on(int sharp, int aa, int count, int overlay)
{
    Start st = k_start[1], *s = &st;
    s->overlay = overlay; g_sharp = sharp; g_aa = aa; g_key = 1; g_count = (uint32_t)count;
    int bad = start(s);
    CK(g_boot_fg_off == 1 && g_cfg.sharpness == sharp && g_cfg.upscale == aa && g_cfg.preset == 0);
    const int rate = g_game_flip_rate;
    for (uint32_t i = 0; i < 300; i++) {
        flip(i & 1u);
        CK(g_out_n > 0 && find_pass(g_sh8_off[14]) == 1);
        CK(find_pass(g_sh8_off[15]) == (overlay > 0));
        CK(drawn().va == g_buf[i & 1u] && drawn().w == 1920u && drawn().h == 1080u);
        if (bad) return bad;
    }
    CK(g_generated == 0 && g_work_taken == 0 && g_mbuf_state != 1 && g_inject_on == 0 && g_fg_inert_rate == 0 && g_game_flip_rate == rate);
    CK(g_dm_calls == 0);
    if (!overlay) CK(g_flex_calls == 1 && g_taken == GPU_SZ_BASE);         /* the GPU block, and not even the menu's bitmaps */
    CK(!said("fallback"));
    /* the strengths go to 0 in the menu: the next frame is the game's own */
    fg_config_t c = g_file;
    c.sharpness = c.upscale = 0;
    cfg_apply_live(&c, NULL);
    flip(0);
    CK(find_pass(g_sh8_off[14]) == 0 && (overlay || g_out_n == 0));
    return bad;
}
static int through(const char *want, Start st, int count, int lines)
{
    const Start *s = &st;
    g_key = 1; g_count = (uint32_t)count;
    int bad = start(s);
    for (uint32_t i = 0; i < 9000; i++) {
        if (g_no_shader) g_sh8_off[14] = 0, g_sh8_ok = 0;
        flip(i & 1u);
        CK(g_out_n == 0 && g_generated == 0 && g_work_taken == 0);
        if (bad) return bad;
    }
    CK(said("fallback") == lines && said("the game's frame goes out unchanged") == lines);
    if (lines) CK(said(want) >= 1);
    CK(g_flex_calls <= 10 && g_dm_calls <= 10);
    if (bad) printf("%s: %.900s\n", want, g_log_buf);
    return bad;
}
static int slim(void)
{
    const Start *s = &k_start[1];
    int bad = 0;
    for (int post = 0; post < 2; post++) for (int fg = 0; fg < 2; fg++) {
        fg_config_t c;
        cfg_defaults(&c);
        CK(c.post_only == 0);
        c.post_only = post; c.framegen = fg; c.preset = 2; c.sharpness = 40; c.upscale = 1; c.below30 = c.shallow_queue = 1;
        cfg_slim(&c);
        CK(c.sharpness == (post && !fg ? 40 : 0) && c.upscale == (post && !fg) && !c.preset && !c.below30 && !c.shallow_queue);
        int v[OPT_ROW_N + 3], w[OPT_ROW_N + 3], n = opt_menu_rows(fg, 0, 30, v), k = opt_menu_add_post(memcpy(w, v, sizeof(v)), n, post && !fg);
        CK(k == (post && !fg ? n + 2 : n) && w[k - 1] == v[n - 1] && !memcmp(v, w, (size_t)(n - 1) * sizeof(int)));
        CK((opt_menu_index_of(w, k, OPT_ROW_SHARP) >= 0) == (post && !fg) && (opt_menu_index_of(w, k, OPT_ROW_AA) >= 0) == (post && !fg));
    }
    return bad;
}
int main(void)
{
    Start s = k_start[1];
    const int count = GV_MAXE - 2;
    switch (CASE) {
    case 0: return off();
    case 1: return on(40, 0, 1, 0);
    case 2: return on(0, 1, count, 0);
    case 3: return on(100, 2, 1, 1);
    case 4: s.fmt = 0; return through("fallback (SubmitAndFlip)", s, 1, 1);
    case 5: s.w = 320u; s.h = 180u; return through("post_only: not sharpened", s, 1, 1);
    case 6: s.flex = 0x1000u; s.dm = 0x1000u; return through("post_only: no memory for the GPU block", s, 1, 1);
    case 7: g_no_shader = 1; return through("post_only: not sharpened", s, 1, 1);
    case 8: return through("post_only: not sharpened", s, count + 1, 1);
    case 9: g_gate = 0; return through("", s, 1, 0);                        /* LOG_DIR/post_only = 0, or a healed title */
    case 10: s.fg = 1; s.ec = 2; return through("", s, 1, 0);
    case 11: g_sharp = g_aa = 0; return through("", s, 1, 0);
    case 12: s.never = 1; return through("", s, 1, 0);
    case 13: g_oom = 1; return through("", s, 1, 0);
    case 14: return slim();
    }
    return 1;
}
"""
NAMES = ("off = the lists of before, FG on and FG off", "sharpness only", "anti-aliasing only, 22 command buffers", "both, under the counter",
         "picture format", "picture size", "no memory", "no shader", "23 command buffers", "gate or healed title", "two early crashes",
         "both strengths 0", "starts that did not arrive", "an out-of-memory start", "cfg_slim and the menu rows")


def program(case: int) -> str:
    src = A.program(1, 0)
    src = src[:src.index(A.MAIN)] + MAIN
    src = src.replace("#define CASE 1\n", f"#define CASE {case}\nstatic int g_old;   /* 1: the hook lines as they were before post_only */\n", 1)
    for new, old in (("(cv_osd_want() || post_on())", "(cv_osd_want() || (!g_old && post_on()))"),
                     ("(cv_osd_want() || post_try())", "(cv_osd_want() || (!g_old && post_try()))"),
                     ("!post_stop(0, count) &&", "(g_old || !post_stop(0, count)) &&")):
        assert src.count(new) == 1, new
        src = src.replace(new, old)
    # the hook's branch for a GPU block that is not up, which the harness of the menu does without
    end = "            if (n) { memcpy(g_out, mine, n * 4u); g_out_n = n; }\n        }\n"
    at = "static int g_mid_last;"
    assert src.count(end) == src.count(at) == 1 and "} else if (dcb_valid) {\n            fgs_pass_gpu(0, g_flips);" in M
    src = src.replace(end, end[:-1] + " else if (dcb_valid) fgs_pass_gpu(0, g_flips);\n")
    src = src.replace(at, "static FgsGate fgs_gate_now(void) { FgsGate g; memset(&g, 0, sizeof(g)); return g; }\n" +
                      fn(M, "static void fgs_pass_gpu(int vout, uint32_t flips)") + at)
    return src


def names_fit() -> None:
    names = re.findall(r'"([a-z0-9_]+)"', between("static const char *const k_beta_on[]", "};"))
    joined = "+".join(names)
    keys = int(re.search(r"#define BETA_EXP_KEYS_CAP (\d+)", M)[1])
    text = int(re.search(r"#define BETA_EXP_TEXT_CAP \(BETA_EXP_KEYS_CAP \+ (\d+)\)", M)[1]) + keys
    assert "post_only" in names and len(joined) < keys, (len(joined), keys)
    assert "char keys[BETA_EXP_KEYS_CAP];" in M and M.count("t[BETA_EXP_TEXT_CAP]") == 2
    fmt = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', fn(M, "static int beta_exp_format(")))
    assert len(fmt) + 9 + 6 * 11 + 20 + keys < text, "the state file"
    boot = (A.C.ROOT / "classic" / "source" / "boot_stage.h").read_text(encoding="utf-8")
    line = int(re.search(r"#define BOOT_STAGE_TEXT (\d+)", boot)[1])
    assert len("BETA EXPERIMENTS OFF: that start ran with ") + len(joined) + 8 < line, "the BETAHEAL line of the boot log"
    note = int(re.search(r"char line\[(\d+)\];", fn(M, "static void beta_defaults_note(void)"))[1])
    # the memory items and the config keys have lines of their own
    skip = set(re.findall(r'"([a-z0-9_]+)"', between("static const char *const k_beta_ini[]", "};"))) | {
        n for n in names if f'{{"{n}",' in M or f'{{ "{n}",' in M}
    longest = 60 + sum(len(f" {n}=off(default)") for n in [*names, "oom_adapt"] if n not in skip)
    assert longest < note <= line, (longest, note)
    print(f"ok   {len(names)} names, {len(joined)} of {keys} bytes; beta defaults line at most {longest} of {note}")


def wiring() -> None:
    v = fn(M, "int32_t sceVideoOutSubmitFlip_hook(")
    assert v.count("!post_stop(1, 0) &&") == 1 and v.count("(cv_osd_want() || post_on())") == 1
    assert 'g_post_ok = beta_flag_eff(has ? pt : NULL, !g_beta_exp_off, 1);' in M
    assert '|| c->post_only' in fn(M, "static int warm_may(const fg_config_t *c)\n{"), "a start for the sharpening sets nothing up for frame generation"
    assert M.count("opt_menu_add_post(vis, nvis, os.post);") == M.count("nvis = opt_menu_rows_cv(") == 4
    print("ok   wiring")


def launcher() -> None:
    """The real launcher on the host: the third value of "With FG off", its two rows, the files and the mapping."""
    import test_launcher_game_rows as R
    h = R.LauncherHarness()
    try:
        old = "framegen=0\nsharpness=40\nenhance=1\noverlay=0\n"
        with R.Sandbox(h) as sb:                                        # never chosen: written off, no plugin, no key, no row
            R.opened(h, sb, old)
            assert sb.app.post_only == 0 and not {2, 3} & set(R.walk(h, sb))
            text = R.saved(h, sb)
            assert "sharpness=0" in text and "enhance=0" in text and not any("post_only" in x for x in text), text
            assert not R.mapped(h, sb)
        with R.Sandbox(h) as sb:
            g = R.opened(h, sb, old.replace("40", "0").replace("enhance=1", "enhance=0"))
            sb.app.detail, sb.app.tab = 0, 2                            # 03 OVERLAY
            for want in ((1, 0), (1, 1), (0, 0), (1, 0), (1, 1)):
                R.go(h, sb, 4)
                R.key(h, sb, R.RIGHT)
                assert (sb.app.overlay_only, sb.app.post_only) == want, want
            assert "SHARPEN" in h.draw_screen(sb.app, 2, detail=0)
            assert not R.mapped(h, sb), "both strengths are 0: nothing to do"
            sb.app.tab = 0
            R.key(h, sb, R.TRIANGLE)
            rows = R.walk(h, sb)
            assert {2, 3} <= set(rows), rows
            for row in (2, 3):
                R.go(h, sb, row)
                R.key(h, sb, R.RIGHT)
            text = R.saved(h, sb)
            for x in ("framegen=0", "sharpness=10", "enhance=1", "post_only=1"):
                assert text.count(x) == 1, (x, text)
            assert R.mapped(h, sb)
            h.lib.harness_load_settings(R.ctypes.byref(sb.app))         # and back from the files
            assert (sb.app.post_only, g.s.sharp, g.s.enhance) == (1, 10, 1) and R.saved(h, sb).count("post_only=1") == 1
            R.go(h, sb, 0)
            R.key(h, sb, R.RIGHT)                                       # frame generation on: nothing of it is left
            text = R.saved(h, sb)
            assert g.s.fg == 1 and not {2, 3} & set(R.walk(h, sb))
            assert "sharpness=0" in text and "enhance=0" in text and not any("post_only" in x for x in text), text
    finally:
        h.close()
    print("ok   launcher")


def main() -> int:
    bad = 0
    if os.name == "nt":   # each start is a fork(), so that it begins with the statics of a new process
        print(f"SKIP {len(NAMES)} starts: they need fork(), run them on Linux")
    for case, name in enumerate(NAMES if os.name != "nt" else ()):
        try:
            C.run_c("post_only", program(case))
            print("ok  ", name)
        except AssertionError as e:
            bad += 1
            print("FAIL", name, str(e)[:1500])
    names_fit()
    wiring()
    launcher()
    print(f"test_post_only: {'FAIL ' + str(bad) if bad else 'PASS'}")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
