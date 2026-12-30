#!/usr/bin/env python3
"""A game whose menu runs at 60 and whose picture the canvas cannot take (HDR10, another size than 1920x1080) gets classic 2.36 from the next start too.

Frame 120 asks for the rate before the picture, so such a start was refused as "60FPS NATIVE" and wrote no classic-<title>.auto: no generated frame in any
start. Players' logs of 2.38, CUSA13186 at 1600x900: two starts without FG, a third with a slower menu wrote the memo, the two after it had FG.

The real fast_menu_io, fast_menu_why, classic_memo_write / _read, np_strike_write, late60_scope_ok and the core in busy_memo.h, one step per window of 0.5 s
as the io thread and tick make them. Broken copies fail.
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLANG = str(Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"]) / "clang.exe")
SRC = ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
BUSY = (SRC / "busy_memo.h").read_text(encoding="utf-8").replace("\r\n", "\n")
NET = (SRC / "netpool.h").read_text(encoding="utf-8").replace("\r\n", "\n")


def fn(t: str, sig: str) -> str:
    i = t.index(sig)
    e = t.index("\n", i)
    return t[i:e + 1] if t[i:e].endswith("}") else t[i:t.index("\n}\n", i) + 3]


def harness(main: str) -> str:
    count = re.search(r"\n( +if \(g_ladder_native60 && g_inject_on == 0 && n > INJECT_AFTER_FLIPS && sm_rfps.*?\n            \}\n)", main, re.S)[1]
    parts = "\n".join([fn(NET, "static void np_strike_path("), fn(NET, "static void np_strike_write("), fn(main, "static void classic_memo_path("),
                       fn(main, "static int classic_memo_read("), fn(main, "static void classic_memo_write("),
                       fn(main, "static int __attribute__((unused)) late60_scope_ok("), '#define HDM_WHY "CANVAS HDR PQ"',
                       fn(main, "static const char *fast_menu_why(void)"), fn(main, "static void fast_menu_io(void)")])
    parts = parts.replace("    static FastMenu m;\n    static int nopool;\n", "").replace("static void fast_menu_io(", "static FastMenu m;\nstatic int nopool;\nstatic void fast_menu_io(", 1)
    return r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "busy_memo.h"
#define FG60_KEEP_X10 530u
#include "from60.h"
#define VCFG_NETPOOL 1
#define LOG_DIR "/data"
#define VCFG_TRACE_VERSION "test"
#define INJECT_AFTER_FLIPS 120u
#define STAGE(...) ((void)0)
#define lg(...) ((void)0)
enum { NP_READY = 9, VN_LADDER_CLASSIC = 1, LOG_N = 4 };
static struct { char name[96], body[200]; int used; } F[LOG_N];
static int find(const char *p) { for (int i = 0; i < LOG_N; i++) if (F[i].used && !strcmp(F[i].name, p)) return i; return -1; }
static int sceKernelOpen(const char *p, int fl, int md)
{
    (void)md; int i = find(p);
    if (i < 0 && (fl & 0x200)) { for (i = 0; i < LOG_N && F[i].used; i++) {} F[i].used = 1; strcpy(F[i].name, p); }
    if (i >= 0 && (fl & 0x400)) memset(F[i].body, 0, sizeof(F[i].body));
    return i;
}
static long sceKernelRead(int i, void *b, size_t n) { size_t l = strlen(F[i].body); if (l > n) l = n; memcpy(b, F[i].body, l); return (long)l; }
static long sceKernelWrite(int i, const void *b, size_t n) { memcpy(F[i].body, b, n); F[i].body[n] = 0; return (long)n; }
static int sceKernelClose(int i) { (void)i; return 0; }
static int sceKernelUnlink(const char *p) { int i = find(p); if (i >= 0) F[i].used = 0; return i < 0 ? -1 : 0; }
static char g_title_id[16] = "CUSA13186", g_memo_line[192];
static struct { int framegen; } g_cfg = { 1 };
static struct { int on, st, forced; } g_np;
static int g_is_neo, g_ladder_native60, g_memo_boots, g_late60_active, g_fg_off, g_inject_on, g_adapt_early_crashes, g_fmt_supported, g_ngame, g_notes, res_ok;
static int g_from60; static const char *g_ladder_tag_last;
static int g_memo_retry, g_memo_wait, g_memo_canvas_next, g_np_fb = 1;
static uint32_t g_bw, g_bh, g_cv_scanout_fmt, g_cv_short_10th_mb, g_t_dfmt, note_a, note_b;
static volatile uint32_t g_fmn_low, g_fmn_all;
static size_t g_cv_fail_need, g_cv_fail_free, g_cv_fail_short;
static struct { uint32_t format; } g_attr;
static int np_loader_gone(void) { return 0; }
static int fg_res_supported(uint32_t w, uint32_t h) { (void)w; (void)h; return res_ok; }
static char note[64];
static void vn_event_full(int k, uint32_t a, uint32_t b, const char *s) { (void)k; note_a = a; note_b = b; snprintf(note, sizeof(note), "%s", s); g_notes++; }
""" + parts + r"""
#define AUTO "/data/classic-CUSA13186.auto"
#define NOPOOL "/data/netpool-CUSA13186.nopool"
static int bad;
#define CK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); bad++; } } while (0)
static const char *memo(void) { int i = find(AUTO); return i < 0 ? "" : F[i].body; }
static void fresh(uint32_t w, uint32_t h, uint32_t fmt)
{
    memset(F, 0, sizeof(F)); memset(&m, 0, sizeof(m)); nopool = 0; g_notes = 0; note[0] = 0; g_from60 = 0; g_ladder_tag_last = "native_60fps"; g_fmn_low = g_fmn_all = 0; g_ladder_native60 = g_memo_boots = 1;
    g_is_neo = g_late60_active = g_fg_off = g_inject_on = g_adapt_early_crashes = 0; g_cfg.framegen = 1; g_np.on = g_np.forced = 0; g_fmt_supported = res_ok = 1; g_ngame = 3;
    g_bw = w; g_bh = h; g_attr.format = g_cv_scanout_fmt = fmt; g_t_dfmt = fmt >> 24 == 0x88u ? 9u : 10u;
}
static void play(int secs, uint32_t sm_rfps)
{
    for (uint32_t i = 0, n = 200; i < 2u * (uint32_t)secs; i++, n += 20) {
""" + count + r"""
        fast_menu_io();
    }
}
int main(void)
{
    /* CUSA13186: a menu of 60, then 30 in 1600x900 */
    fresh(1600, 900, 0x80000000u); play(20, 599); CK(!memo()[0]); play(299, 300); CK(!memo()[0] && !strcmp(g_ladder_tag_last, "native_60fps")); play(2, 300);
    CK(!strncmp(memo(), "CANVAS RES need=0x0 ", 20) && strstr(memo(), " fmt=0x80000000 1600x900 neo=0") && g_notes == 1 && note_a == 1600 && note_b == 900 && !strcmp(note, "CANVAS RES"));
    CK(!strcmp(g_ladder_tag_last, "classic_memo"));                /* the menu row and CHECK-UP go by this: start the game again */
    play(3000, 300); CK(g_notes == 1 && memo()[0] && find(NOPOOL) < 0);
    /* only what classic would make frames for: under 40, and under 45 with from60 */
    for (int f = 0; f < 2; f++) for (uint32_t r = 390; r <= 470; r += 40) { fresh(1600, 900, 0x80000000u); g_from60 = f; play(20, 599); play(900, r); CK((memo()[0] != 0) == (r < (f ? 450u : 400u))); }
    /* HDR10, a base console and a Pro above 1080p */
    fresh(1920, 1080, 0x88740000u); play(20, 599); play(310, 390); CK(!strncmp(memo(), "CANVAS HDR PQ need=0x0 ", 23) && note_b == 0x88740000u && note_a == 0);
    fresh(3840, 2160, 0x88740000u); g_is_neo = 1; play(20, 599); play(310, 340); CK(!strncmp(memo(), "CANVAS RES ", 11) && strstr(memo(), " neo=1"));
    fresh(1920, 1080, 0x88060000u); play(310, 300); CK(!strncmp(memo(), "CANVAS FORMAT ", 14));
    /* a game of 60 with cutscenes at 30: under a quarter of the time (CUSA18676: 571 s of 2950) */
    fresh(1920, 1080, 0x88740000u); for (int i = 0; i < 60; i++) { play(40, 599); play(10, 300); } CK(!memo()[0] && !g_notes);
    /* a film behind the menu is no reason: classic holds a true 60 at 30 + 30 and has nothing that lets it go */
    fresh(1920, 1080, 0x88740000u); play(30, 599); play(240, 300); play(900, 599); CK(!memo()[0] && !g_notes);
    /* a very long one: written, and taken away when the game goes on at 60. Once */
    fresh(1920, 1080, 0x88740000u); g_np.on = g_np.forced = 1; play(20, 599); play(330, 300); CK(memo()[0] && find(NOPOOL) >= 0); play(1200, 599); CK(!memo()[0] && find(NOPOOL) < 0 && !strcmp(g_ladder_tag_last, "native_60fps"));
    play(3000, 300); CK(!memo()[0]);
    /* a loading that stands or spins is no time of play */
    fresh(1600, 900, 0x80000000u); play(700, 80); play(700, 1500); CK(!g_fmn_all && !memo()[0]);
    /* the canvas takes the picture: the late start is for that. Classic does not either; nobody reads the memo; FG is off; FG runs; not refused as a 60 */
    fresh(1920, 1080, 0x80002200u); play(700, 300); CK(!memo()[0]);
    fresh(1920, 1080, 0x88000000u); play(700, 300); CK(!memo()[0]);
    fresh(4096, 2160, 0x80000000u); res_ok = 0; play(700, 300); CK(!memo()[0]);
    fresh(1600, 900, 0x80000000u); g_ngame = 9; play(700, 300); CK(!memo()[0]);
    fresh(1600, 900, 0x80000000u); g_fmt_supported = 0; play(700, 300); CK(!memo()[0]);
    fresh(1600, 900, 0x80000000u); g_memo_boots = 0; play(700, 300); CK(!memo()[0] && !g_notes);
    fresh(1600, 900, 0x80000000u); g_fg_off = 1; play(700, 300); CK(!memo()[0]);
    fresh(1600, 900, 0x80000000u); g_cfg.framegen = 0; play(700, 300); CK(!memo()[0]);
    fresh(1600, 900, 0x80000000u); g_adapt_early_crashes = 2; play(700, 300); CK(!memo()[0]);
    fresh(1600, 900, 0x80000000u); g_inject_on = 8; play(700, 300); CK(!memo()[0]);
    fresh(1600, 900, 0x80000000u); g_ladder_native60 = 0; play(700, 300); CK(!memo()[0]);
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""


def run(main: str, busy: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "busy_memo.h").write_text(busy, encoding="utf-8")
        (d / "t.c").write_text(harness(main), encoding="utf-8")
        subprocess.run([CLANG, "-O1", "-w", "-I", str(SRC), str(d / "t.c"), "-o", str(d / "t.exe")], check=True)
        r = subprocess.run([str(d / "t.exe")], capture_output=True, text=True)
    return r.returncode, r.stdout


assert MAIN.count("        fast_menu_io();\n") == 1, "called on the io thread"
rc, out = run(MAIN, BUSY)
print(out, end="")
assert rc == 0
for name, f, a, b in (
    ("two minutes", "b", "#define FMN_LOW 600u", "#define FMN_LOW 240u"),
    ("a share does not matter", "b", " && low * 2u >= all", ""),
    ("not taken away", "b", "m->wrote == 1 && low * 4u < all", "0"),
    ("what classic leaves at 44 counts", "m", "if (sm_rfps < (g_from60 ? FR60_LINE_X10 : 400u)) __atomic_fetch_add(&g_fmn_low", "if (sm_rfps < 450u) __atomic_fetch_add(&g_fmn_low"),
    ("the menu and CHECK-UP do not hear of it", "m", '        g_ladder_tag_last = "classic_memo";   // the menu', "        // the menu"),
    ("also where the canvas fits", "m", " || late60_scope_ok(0, g_bw, g_bh, 1, g_t_dfmt, lf)) return NULL;", ") return NULL;"),
):
    s = {"m": MAIN, "b": BUSY}
    assert s[f].count(a) == 1, name
    s[f] = s[f].replace(a, b)
    assert run(s["m"], s["b"])[0] != 0, ("a broken copy passes", name)
print("PASS test_fast_menu")
