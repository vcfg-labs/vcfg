#!/usr/bin/env python3
"""FLIP ARGS: a game that numbers its flips from 1 << 32 gets no generated flips, whatever switches generation on, and no other game
decides one thing differently (classic/source/flip_args.h).

Seen in the players' logs (28.12.2026): 65 starts of such games with generation on, none lived for 15 s after the first generated pair;
without generation the same games run for hours.

The first part feeds the numbers the logs show into the counter. The second runs the real frame 120 (vout_fg_ctx_init with its ways out)
and the lines of the flip hook, on the simulated console of test_menu_always.py, for every kind of start. The third builds the same
program without the counter: for every other game both must end in the same state. Where the source has no counter yet the second part
runs without it and says how many generated flips went out.
"""
import re
import subprocess
import sys

import test_menu_always as A

C = A.C
M = A.M
HAVE = '#include "flip_args.h"' in M

SEQ = r"""
/* the numbers a game gives its flips, f = 1, 2, 3 ... */
enum { COUNT, COUNT_AFTER_2, COUNT_REFUSED, COUNT_AGAIN, COUNT_AT_118, OTHER_AT_2, OTHER_OLDER, OTHER_ALWAYS, OTHER_TWO, COUNT_LAST,     /* from 1 << 32: held back */
       NONE = COUNT_LAST, ZERO, FROM_0, FROM_1, BUFFER, CLOCK, UPPER, FLAG, POINTER, FROM_1_32_BY_2, NEAR, GAPS, SEQ_N };
static const char *const k_seq[] = { "count", "count after two other flips", "count, flips refused and sent again", "count that begins again", "count from flip 118",
    "count, flip 2 is another plugin's with 0", "count, flip 2 and 120 with an older number", "count, every second flip another plugin's", "count, two in a row another plugin's",
    "-1", "0", "from 0", "from 1", "the buffer", "a clock below the frame", "the frame in the upper half", "always 1 << 32", "a pointer", "from 1 << 32 in twos", "1 << 32 once", "1 << 32, then three others before each next one" };
static int64_t seq_arg(int s, uint32_t f)
{
    const int64_t K = 1ll << 32;
    switch (s) {
    case COUNT: return K + f - 1;
    case COUNT_AFTER_2: return f <= 2 ? 0 : K + f - 3;
    case COUNT_REFUSED: return K + (f <= 3 ? 0 : f <= 60 ? f - 3 : f <= 66 ? 57 : f - 9);
    case COUNT_AGAIN: return K + (f <= 90 ? f - 1 : f <= 300 ? f - 91 : f - 301);
    case COUNT_AT_118: return f < 118 ? (int64_t)f : K + f - 118;
    /* The flips of another FG plugin come through the same hooks. Seen: index 14 is flip 2 and flip 120, the number at 120 is the one before the last (CUSA56425: 117, 116, 118) */
    case OTHER_AT_2: return f == 1 ? K : f == 2 ? 0 : K + f - 2;
    case OTHER_OLDER: return f == 1 ? K : f == 2 ? K - 1 : f < 120 ? K + f - 2 : f == 120 ? K + 116 : K + f - 3;
    case OTHER_ALWAYS: return f & 1 ? K + (f - 1) / 2 : K + f / 2 - 2;
    case OTHER_TWO: return f == 1 ? K : f < 4 ? -1 : f < 9 ? K + f - 3 : f < 11 ? K + 1 : K + f - 5;
    case GAPS: return f % 4 == 1 ? K + f / 4 : f;
    case NONE: return -1;
    case ZERO: return 0;
    case FROM_0: return f - 1;
    case FROM_1: return f;
    case BUFFER: return (f - 1) % 3;
    case CLOCK: return (int64_t)(f - 1) << 32 | (uint32_t)(0x28af093au + f * 0x01041a5du);     /* 0x7828af093a, 0x792d70510b at flips 121, 122 */
    case UPPER: return (int64_t)(f - 1) << 32;
    case FLAG: return K;
    case POINTER: return 0x2004c0000ll + (f & 3) * 0x40;
    case FROM_1_32_BY_2: return K + 2 * (f - 1);
    default: return f == 7 ? K : f == 8 ? K + 1 : f;
    }
}
"""

UNIT = r"""
#include <stdio.h>
#include <string.h>
#include "flip_args.h"
""" + SEQ + r"""
int main(void)
{
    int bad = 0;
    for (int s = 0; s < SEQ_N; s++) {
        FlipArgs a;
        memset(&a, 0, sizeof(a));
        uint32_t said = 0, first = 0, on_after = 0;
        for (uint32_t f = 1; f <= 2000; f++) {
            if (fa_note(&a, seq_arg(s, f))) said++;
            if (fa_on(&a) && !first) first = f;
            if (f >= 120 && fa_on(&a)) on_after++;
        }
        const int held = s < COUNT_LAST;
        const uint32_t begin = s == COUNT_AFTER_2 ? 3u : s == COUNT_AT_118 ? 118u : 1u;
        /* held from its first flip on, for good, said once */
        if (held ? !(on_after == 1881u && said == 1u && first == begin) : !(on_after == 0u && said == 0u)) { bad++; printf("FAIL %s: held %u flips, said %u, first %u\n", k_seq[s], on_after, said, first); }
    }
    printf("%d wrong of %d\n", bad, SEQ_N);
    return bad != 0;
}
"""

STUBS = r"""
enum { VN_LADDER_SCAN_ONLY = 1000 };
static volatile int g_late60_done, g_hz_apply_req;
static int g_ladder_notified, g_ladder_inert_ik = -1, g_rate_set = -9, g_ss_refused = -1;
static const char *g_ladder_tag_last = "none";
static struct { int ladder; } g_vs;
static int vn_inert_kind(const char *r) { (void)r; return 4; }
static void hz_sync_flip_rate_hw(void) { g_rate_set = hfr_desired_flip_rate(); }
"""

RUN = r"""
typedef struct { const char *name; int safe, canvas, early, boot, only, det60, hz, forced; } Start;
static const Start k_start[] = {
    /*                                          safe canvas early boot only det60  hz forced */
    { "canvas at frame 120",                       1, 1, 0, 0, 0, 0,  60, 0 },
    { "canvas, the early pipeline",                0, 1, 0, 0, 0, 0,  60, 0 },
    { "classic at frame 120",                      1, 0, 0, 0, 0, 0,  60, 0 },
    { "classic, buffers in the game's group",      0, 0, 1, 0, 0, 0,  60, 0 },
    { "canvas, 120 Hz (x3, x4)",                   1, 1, 0, 0, 0, 0, 120, 0 },
    { "a 60 fps game at 120 Hz",                   1, 1, 0, 0, 0, 1, 120, 0 },
    { "a 60 fps game at 60 Hz, late start",        1, 1, 0, 0, 0, 1,  60, 0 },
    { "force_fg on a 60 fps game",                 1, 1, 0, 0, 0, 1,  60, 1 },
    { "warm start, switched on in the menu",       1, 1, 0, 2, 0, 0,  60, 0 },
    { "warm start, classic in the game's group",   0, 0, 1, 2, 0, 0,  60, 0 },
    { "generation off in the file",                1, 0, 0, 1, 0, 0,  60, 0 },
    { "the counter alone",                         1, 0, 0, 1, 1, 0,  60, 0 },
};
#define STARTS (int)(sizeof(k_start) / sizeof(k_start[0]))
#define CK(c) do { if (!(c)) { printf("FAIL %s | %s, line %d: %s\n", s->name, k_seq[g_seq], __LINE__, #c); bad = 1; } } while (0)

/* what a player can do afterwards, and what the monitor does by itself: generation on, the set-up once more (late start), buffers that are there */
static void again(const Start *s)
{
    g_cfg.framegen = g_file.framegen = 1; g_fg_off = 0;
    if (s->boot == 1) return;
    if (!g_late60_done) { g_late60_active = 1; g_safe_done = 0; g_detected_60fps = 0; g_inert_reason[0] = 0; vout_fg_ctx_init(1u, 0); g_late60_active = 0; }
}
static int run(const Start *s)
{
    int bad = 0;
    cfg_defaults(&g_file); cfg_defaults(&g_cfg);
    g_file.framegen = s->boot != 1; g_file.target_hz = s->hz; g_file.overlay = s->only; g_file.overlay_only = s->only; g_file.fps_lock = 60;
    g_out_hz = s->hz; g_detected_60fps = s->det60 && !s->forced;
    g_refuse = s->det60 && !s->forced && s->hz < 100 ? "60FPS NATIVE" : NULL;
    g_boot_fg_off = s->boot; g_fg_off = s->boot == 1; g_ov_only = s->only;
    g_canvas_mode = s->canvas; g_safe = s->safe; g_safe_never = 0;
    g_inject_on = 0; g_mbuf_state = 0; g_gpu_state = 0; g_fg_decided = 0; g_work = NULL; g_gpu = NULL; g_sh8_ok = 0; g_vov_state = 0;
    g_bw = 1920u; g_bh = 1080u; g_pitch = 1920u; g_fmt_supported = 1;
    g_flex_av = g_dm_av = 0x4000000u;
    g_buf[0] = 0x100000000ull; g_buf[1] = 0x101000000ull;
    if (s->early) { g_mbuf_state = 1; g_pre_work = g_dm_arena; g_safe_active = 0; }
    frames(400, 0);
    const int gen0 = g_generated;
    g_refuse = NULL;                                 /* the game has gone to 30: a late start would get its memory */
    again(s);
    frames(200, 0);
    /* the worst case: something has set everything up all the same. The last gate holds */
    const int inject = g_inject_on, mbuf = g_mbuf_state, rate = hfr_desired_flip_rate();
    char reason[64];
    snprintf(reason, sizeof(reason), "%s", g_inert_reason);
    if (g_seq < COUNT_LAST) {
        g_cfg.framegen = 1; g_fg_off = 0; g_inject_on = 8; g_mbuf_state = 1; g_pre_work = g_dm_arena;
        if (g_gpu_state != 1) g_menu_ask = g_now_us + 1000000000ull;
        frames(200, 0);
        CK(g_generated == 0);
        if (s->boot != 1) {
            CK(!strcmp(reason, "INERT: SAFE FLIP COUNT"));
            CK(inject == (s->early ? 8 : 0) && mbuf == (s->early ? 1 : 0));      /* nothing of ours is held, or the start is one with generation off */
            CK(g_ladder_notified && g_late60_done && !strcmp(g_ladder_tag_last, "flip_count") && g_vs.ladder == 5);
            CK(rate == g_game_flip_rate && g_rate_set == g_game_flip_rate);      /* a 30 fps game keeps its own limit */
            CK(g_hz_apply_req == (s->hz > 60));                                  /* 120 Hz without generation */
            CK(g_pro_try_strike_armed == 0);
        }
        g_inject_on = inject; g_mbuf_state = mbuf;
        CK(g_threads[T_IO] == 1 && g_threads[T_PAD] == 1);                       /* settings, output rate, the menu */
        /* the menu comes, and its row says why, also in a start with generation off */
        frames(170, PAD_L3 | PAD_R3);
        CK(g_menu_open);
        OptState o; char d[64];
        memset(&o, 0, sizeof(o));
        o.framegen = 1; o.started = 1; o.fg_next = s->boot == 1; o.fps_lock = 60; o.detected_60fps = s->det60; o.out_hz = s->hz;
        opt_norm_reason(o.fg_why, sizeof(o.fg_why), "INERT: SAFE FLIP COUNT");
        CK(opt_fg(&o).st == OPT_INERT && opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&o)) && !strcmp(d, "FG: not yet: this game would crash") && strlen(d) <= 38u);
        CK(!opt_wants_restart(opt_fg(&o)));
    }
    if (g_generated && g_seq < COUNT_LAST) printf("     %d generated flips\n", g_generated);
    /* the state every other game must end in with and without the counter */
    printf("STATE %-42s %-36s inject %d mbuf %d generated %d + %d rate %d hz %d reason '%s' threads %d %d %d\n", s->name, k_seq[g_seq], inject, mbuf, gen0, g_generated - gen0, rate,
           g_rate_set, reason, g_threads[T_IO], g_threads[T_PAD], g_threads[T_MON]);
    return bad;
}
int main(int argc, char **argv)
{
    const int i = argc > 1 ? atoi(argv[1]) : 0;
    if (i / SEQ_N >= STARTS) return 3;
    g_seq = i % SEQ_N;
    return run(&k_start[i / SEQ_N]);
}
"""


def program(with_counter: bool) -> str:
    p = A.program(0, 0)
    p = p[:p.rindex(A.MAIN)]
    hook = A.fn(M, "static int32_t flip_inner_ex(")
    note = gate = funcs = ""
    if with_counter:
        note = re.search(r"^#ifdef VCFG_FLIP_ARGS\n *fa_flip\(flipArg, index, g_flips\);\n#endif\n", hook, re.M)[0]
        gate = re.search(r"^#ifdef VCFG_FLIP_ARGS\n *if \(fa_held\(\)\) want_fg = 0;.*\n#endif\n", hook, re.M)[0]
        funcs = "#define VCFG_FLIP_ARGS 1\n#include \"flip_args.h\"\nstatic FlipArgs g_fa;\n#include \"flip_once.h\"\nstatic FlipOnce g_fo;\nstatic volatile int g_fo_on;\n" + A.fn(M, "static int fa_held(void)") + "\n" + "\n".join(
            A.fn(M, s) for s in ("static void fa_own_rate(void)", "static void fa_refuse(void)", "static void fa_refused(void)", "static void fa_flip(int64_t arg, uint32_t index, uint32_t flips)"))
    head = "static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{"
    assert p.count(head) == 1
    p = p.replace(head, STUBS + funcs + "\n" + head)
    line = "    if (g_flips == INJECT_AFTER_FLIPS) vout_fg_ctx_init(handle, 0);\n"
    want = "                if (osd_only || g_mid_last) want_fg = 0;"
    never = "            if (!want_fg && can_fg8) g_generated++;     /* never: the two exclude each other */\n"      # here they do not
    assert p.count(line) == 1 and p.count(want) == 1 and p.count(never) == 1
    p = p.replace(never, "")
    p = p.replace(line, "    const int64_t flipArg = seq_arg(g_seq, g_flips);\n    (void)flipArg;\n" + note + line).replace(want, want + "\n" + gate)
    return p.replace("static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{", "static int g_seq;\n" + SEQ + "static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{", 1) + A.MAIN[:A.MAIN.index("typedef struct {\n    const char *name;")] + RUN


def build(name: str, code: str) -> list:
    """The program as a command, built once and run once for every start (the console has one start per process)."""
    A.C.OUT.mkdir(parents=True, exist_ok=True)
    src = C.OUT / f"{name}.c"
    src.write_text(code, encoding="utf-8", newline="\n")
    mode, cc, lli = C.find_toolchain()
    win = mode == "win_lli"
    out = C.OUT / (name + (".bc" if win else ".bin"))
    cmd = [cc, *(["--target=x86_64-pc-windows-msvc"] if win else []), "-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-parameter",
           "-Wno-incompatible-pointer-types", f"-I{C.SRC}", f"-I{C.OVERLAY}", *(["-emit-llvm", "-c"] if win else []), str(src), "-o", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, f"compile {name}:\n" + "\n".join(l for l in r.stderr.splitlines() if "error:" in l)
    return [lli, "--dlopen=msvcrt.dll", str(out)] if win else [str(out)]


def run(exe: list, i: int) -> tuple:
    """(return code, what is wrong, the state line) of one start. The interpreter needs a moment of memory for each: three tries."""
    for _ in range(3):
        r = subprocess.run([*exe, str(i)], capture_output=True, text=True)
        out = r.stdout.strip().splitlines()
        state = [l for l in out if l.startswith("STATE")]
        if state:
            return r.returncode, "\n".join(l for l in out if not l.startswith("STATE")), state[0]
    raise AssertionError(f"case {i}: rc {r.returncode} {r.stderr[:300]}")


def main() -> int:
    bad = 0
    if HAVE:
        r = subprocess.run(build("flip_args_unit", UNIT), capture_output=True, text=True)
        print("the numbers:", r.stdout.strip())
        bad += r.returncode != 0
    seqs = SEQ[SEQ.index("static const char *const k_seq[]"):].split("};")[0].count('"') // 2
    held = SEQ[SEQ.index("enum { COUNT"):SEQ.index("COUNT_LAST,")].count(",")      # the kinds in front of COUNT_LAST
    starts = RUN[:RUN.index("#define STARTS")].count('    { "')
    exe = build("flip_args_new", program(HAVE))
    counting = [s * seqs + q for s in range(starts) for q in {0, 1 + s % (held - 1)}]
    for i in counting:
        rc, wrong, _ = run(exe, i)
        if rc:
            bad += 1
            print(wrong)
    print(f"{len(counting)} starts of games that count: " + (f"{bad} wrong" if bad else "no generated flip in any of them"))
    if HAVE:
        old, gens = build("flip_args_old", program(False)), 0
        other = [s * seqs + q for s in range(starts) for q in {held + s % (seqs - held), held + (s + 5) % (seqs - held)}]
        for i in other:
            before, now = run(old, i)[2], run(exe, i)[2]
            gens += int(re.search(r"generated (\d+)", now)[1]) > 0
            if before != now:
                bad += 1
                print("a game that does not count decides differently:\n  before", before, "\n  now   ", now)
        assert gens >= len(other) // 2, "the harness generates in ordinary games"
        print(f"{len(other)} starts of games that do not count, {gens} with generated flips: " + ("wrong" if bad else "the same state with and without the counter"))
        bad += texts() + hooks()
    print("test_flip_args:", "PASS" if not bad else f"FAIL ({bad})")
    return bad != 0


def hooks() -> int:
    """The harness has one hook; the real two have the same lines, in this order, and nothing between the gate and the pair asks again."""
    for f, note, arg in (("static int32_t flip_inner_ex(", "fa_flip(flipArg, index, g_flips);", "flipArg"), ("int32_t sceVideoOutSubmitFlip_hook(", "fa_flip(arg, u_idx, vf);", "arg")):
        h = A.fn(M, f)
        assert h.count(note) == 1 and h.count("if (fa_held()) want_fg = 0;") == 1, f
        at, gate = h.index(note), h.index("if (fa_held()) want_fg = 0;")
        assert at < h.index("vout_fg_ctx_init("), "the flip that decides frame 120 is counted"
        assert at < re.search(r"\n    tick\(", h).start(), "and the monitor's part of this flip knows it"
        assert gate > h.index("int want_fg =") and not re.search(r"\bwant_fg = (?!0;)", h[gate:]), "nothing puts it back"
        assert gate < h.index("queue_drain("), "the queue is not drained for a pair that never comes"
        # every way to a second flip of ours is a branch of can_fg8 && want_fg, or a test mode (fa clears those at frame 120)
        for m in re.finditer(r"second_flip = (?:1|fr != 0);", h):
            branch = max(h.rfind("if (can_fg8 && want_fg) {", 0, m.start()), h.rfind("g_inject_on == 7) && g_prev_idx", 0, m.start()))
            assert branch > gate, h[m.start() - 80:m.end()]
    ctx = A.fn(M, "static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{")
    assert ctx.index("fgetc(tf)") < ctx.index("const int fa = ") < ctx.index("safe_try_activate(handle);") < ctx.index("g_inject_on != 8) g_inject_on = 0;") < ctx.index("mon_start();")
    # a refusal that is not about memory teaches the next start nothing about memory
    ref = A.fn(M, "static void safe_refuse(const char *why)\n{")
    assert ref.count('strcmp(why, "FLIP COUNT") != 0') == 1 and "g_ss_refused = 0;" in A.fn(M, "static void fa_refuse(void)") and "if (g_ss_refused >= 0) return g_ss_refused;" in M and '#define FA_TAG   "FLIP COUNT"' in (C.SRC / "flip_args.h").read_text(encoding="utf-8")
    assert 'if (fa_sure(&g_fa) && fa_held()) snprintf(why, sizeof(why), "INERT: SAFE " FA_TAG);' in A.fn(M, "static void opt_state_now(const fg_config_t *c, OptState *s)\n{")
    return 0


def texts() -> int:
    """On the screen, and in the app: whole, and no name of a game or an engine."""
    v = (C.SRC / "vnotify.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert v.count('"VCFG: FG off - this game would crash with it"') == 2
    app = (C.ROOT / "launcher/src/checkup.h").read_text(encoding="utf-8").replace("\r\n", "\n")   # 05 CHECK-UP: last_run.h writes why=counts
    say = re.search(r'!strcmp\(r->why, "counts"\)\) SAY\(\w+, "([^"]*)"\)', app).group(1)
    assert len(say) < 128 and "crash" in say and not re.search(r"unity|engine", say, re.I), say
    assert '{ "flip count", "counts" }' in (C.SRC / "last_run.h").read_text(encoding="utf-8")
    assert 'STAGE("LADDER step 5 (flip_count)' in M and 'lg("LADDER step 5 (flip_count)' in M
    return 0


if __name__ == "__main__":
    sys.exit(main())
