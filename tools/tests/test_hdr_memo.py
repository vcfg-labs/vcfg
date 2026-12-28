#!/usr/bin/env python3
"""A game with an HDR10 picture keeps frame generation, whenever in a start it turns to HDR10.

The canvas takes no HDR10 picture; classic-<title>.auto ("CANVAS HDR PQ") starts such a game on classic 2.36. The memo was judged at frame 120
only. CUSA24705 on a base PS4 turns to HDR10 at flip 116, 125 or 127 (boot logs): a classic start with the switch behind frame
120 lost the memo, and the canvas starts after it went native at the switch without writing one. FG in 2 of 8 starts.

Runs the real hdr_memo_io, classic_memo_write / _read / _hdr_stale, canvas_hdr_stop, the reason of the refusal at frame 120 and the core in
busy_memo.h in a loop of starts with a small file system. A model: memo on the disk = classic, the canvas stops while the format is HDR10.
Broken copies fail.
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
    fwhy = re.search(r"const char \*fwhy = (.*?);\n", main, re.S)[1]
    parts = "\n".join([fn(NET, "static void np_strike_path("), fn(NET, "static void np_strike_write("),
                       fn(main, "static void classic_memo_path("), fn(main, "static int classic_memo_read("), fn(main, "static void classic_memo_write("),
                       fn(main, "static int classic_memo_hdr_stale("), fn(main, "static int classic_memo_res_stale("), fn(main, "static void classic_memo_res_check("),
                       fn(main, "static int canvas_hdr_stop(void)"), '#define HDM_WHY "CANVAS HDR PQ"', fn(main, "static void hdr_memo_io(")])
    f120 = re.search(r"\n( +(?:if \([^\n]*\) )?classic_memo_res_check\(\);)\n", main)[1]
    return r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "busy_memo.h"
#define VCFG_NETPOOL 1
#define LOG_DIR "/data"
#define VCFG_TRACE_VERSION "test"
#define STAGE(...) ((void)0)
#define lg(...) ((void)0)
enum { FGP_AUTO, FGP_NEW, FGP_CLASSIC, NP_READY = 9, VN_LADDER_CLASSIC = 1, LOG_N = 4 };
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
static char g_title_id[16] = "CUSA24705", g_memo_line[192];
static struct { int framegen; } g_cfg = { 1 };
static struct { int on, st; } g_np;
static int g_canvas_mode, g_is_neo, g_pro_auto = 1, g_auto_canvas = 1, g_bench_enabled, g_fgp, g_late60_active, g_safe_active, g_fg_off, n60, g_notes;
static int g_memo_retry, g_memo_wait, g_memo_canvas_next, g_np_fb = 1, pro_cv_ok;
static uint32_t g_flips, g_vo_submit_flips, g_bw = 1920, g_bh = 1080, cv_stop_why, g_cv_scanout_fmt, g_cv_short_10th_mb;
static size_t g_cv_fail_need, g_cv_fail_free, g_cv_fail_short;
static struct { uint32_t format; } g_attr;
static int native60_blocks_fg(void) { return n60; }
static int np_loader_gone(void) { return 0; }
static void vn_event_full(int k, uint32_t a, uint32_t b, const char *s) { (void)k; (void)a; (void)b; (void)s; g_notes++; }
""" + parts + r"""
static const char *why120(void) { return """ + fwhy + r"""; }
#define AUTO "/data/classic-CUSA24705.auto"
#define NOPOOL "/data/netpool-CUSA24705.nopool"
static int bad;
#define CK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); bad++; } } while (0)
static const char *memo(void) { int i = find(AUTO); return i < 0 ? "" : F[i].body; }
/* One start of `flips` flips at 60 a second, HDR10 from flip `on` to flip `off` (0 = never). 2 = FG by the canvas to the end, 1 = by classic, 0 = none */
static int start(uint32_t flips, uint32_t on, uint32_t off)
{
    static const HdrMemo zero; int refused = 0; const int classic = memo()[0] && g_fgp != FGP_NEW;
    @STATE@ = zero; g_notes = 0; cv_stop_why = 0; g_canvas_mode = !classic; g_safe_active = 0; g_vo_submit_flips = 0;
    for (g_flips = 1; g_flips <= flips; g_flips++) {
        g_attr.format = g_cv_scanout_fmt = on && g_flips >= on && (!off || g_flips < off) ? 0x88740000u : 0x80000000u;
        const int hdr = g_attr.format == 0x88740000u, fits = g_bw == 1920u && g_bh == 1080u;
        if (g_flips == 120u) {
""" + f120 + r"""
            if (!classic && (hdr || !fits)) { refused = 1; classic_memo_write(why120(), g_attr.format); }
            else g_safe_active = 1;
        }
        if (g_flips > 120u && g_canvas_mode && !refused) cv_stop_why = hdr ? 1u : 0u;
        if (g_flips % 6u == 0u) hdr_memo_io(1000000ull + g_flips * 16683ull);
    }
    return classic ? 1 : refused || cv_stop_why ? 0 : 2;
}
static void fresh(void) { memset(F, 0, sizeof(F)); g_is_neo = 0; g_fgp = FGP_AUTO; g_late60_active = n60 = 0; g_np.on = 0; g_bw = 1920; g_bh = 1080; g_auto_canvas = 1; }
int main(void)
{
    static const uint32_t hdr[] = { 125, 116, 125, 127, 125, 127, 116, 127 };   /* CUSA24705, the starts of the review */
    for (int neo = 0; neo < 2; neo++) for (int first = 0; first < 8; first++) {
        fresh(); g_is_neo = neo; int fg = 0;
        for (int i = 0; i < 8; i++) fg += start(20000, hdr[(i + first) % 8], 0) > 0;
        if (fg != 7) { printf("neo %d, from %d: FG in %d of 8 starts, not in 7\n", neo, first, fg); bad++; }   /* the first one finds out */
    }
    fresh(); CK(start(20000, 125, 0) == 0 && g_notes == 1 && !strncmp(memo(), "CANVAS HDR PQ need=0x0 ", 23) && strstr(memo(), " fmt=0x88740000 1920x1080 neo=0"));
    CK(start(20000, 1607, 0) == 1 && memo()[0] && g_notes == 0);       /* the latest switch in the logs */
    CK(start(1000, 0, 0) == 1 && memo()[0]);                           /* HDR off, too short a start to say so */
    CK(start(HDM_SDR_FLIPS + 60, 0, 0) == 1 && !memo()[0]);            /* HDR off: this one still classic, the next one L3 */
    CK(start(20000, 0, 0) == 2 && !memo()[0] && g_notes == 0);
    fresh(); start(20000, 60, 0); CK(memo()[0]); CK(start(20000, 9000, 0) == 1 && memo()[0]); CK(start(20000, 9000, 0) == 1);   /* taken away, then HDR after all */
    fresh(); CK(start(20000, 60, 300) == 0); CK(start(20000, 60, 300) == 1 && memo()[0]);   /* HDR10 seen and left again: no word about the setting */
    fresh(); CK(start(20000, 200, 320) == 2 && !memo()[0]);            /* 2 s of it while the display is set up */
    /* where nobody reads the memo, or classic would not generate */
    fresh(); g_fgp = FGP_NEW; CK(start(20000, 125, 0) == 0 && !memo()[0] && !g_notes);
    fresh(); g_late60_active = 1; start(20000, 125, 0); CK(!memo()[0]);
    fresh(); n60 = 1; start(20000, 125, 0); CK(!memo()[0]);
    fresh(); g_auto_canvas = 0; start(20000, 125, 0); CK(!memo()[0]);
    /* the pool's mark comes and goes with it; another reason is not ours */
    fresh(); g_np.on = 1; start(20000, 125, 0); CK(find(NOPOOL) >= 0); g_np.on = 0; start(20000, 0, 0); CK(find(NOPOOL) < 0 && !memo()[0]);
    fresh(); start(20000, 60, 0); np_strike_write("CANVAS LOWMEM"); start(20000, 0, 0); CK(!memo()[0] && find(NOPOOL) >= 0);
    fresh(); g_flips = 500; classic_memo_write("CANVAS LOWMEM", 0x80000000u); CK(start(20000, 0, 0) == 1 && memo()[0]);
    /* a Pro above 1080p: SDR is refused there as well, so HDR is not the reason the player hears */
    fresh(); g_is_neo = 1; g_bw = 3200; g_bh = 1800; start(20000, 60, 0); CK(!strncmp(memo(), "CANVAS RES ", 11) && strstr(memo(), " fmt=0x88740000 3200x1800 neo=1"));
    CK(start(20000, 60, 0) == 1 && memo()[0]); g_bw = 1920; g_bh = 1080; CK(start(20000, 0, 0) == 1 && !memo()[0]);
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""


def run(main: str, busy: str) -> tuple[int, str]:
    c = harness(main)
    c = c.replace("    static HdrMemo m;\n", "").replace("static void hdr_memo_io(", "static HdrMemo m;\nstatic void hdr_memo_io(", 1).replace("@STATE@", "m")   # a new process each start
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "busy_memo.h").write_text(busy, encoding="utf-8")
        (d / "t.c").write_text(c, encoding="utf-8")
        subprocess.run([CLANG, "-O1", "-w", str(d / "t.c"), "-o", str(d / "t.exe")], check=True)
        r = subprocess.run([str(d / "t.exe")], capture_output=True, text=True)
    return r.returncode, r.stdout


assert MAIN.count("        hdr_memo_io(sceKernelGetProcessTime());\n") == 1, "called on the io thread"
rc, out = run(MAIN, BUSY)
print(out, end="")
assert rc == 0
for name, f, a, b in (
    ("judged at frame 120", "b", "#define HDM_SDR_FLIPS 3600u", "#define HDM_SDR_FLIPS 120u"),
    ("a late switch writes nothing", "b", "(stop && now - m->stop_t >= HDM_STOP_US)", "0"),
    ("a passing HDR picture counts", "b", "#define HDM_STOP_US   5000000ull", "#define HDM_STOP_US   100000ull"),
    ("not put back", "b", "(m->gone && pq)", "0"),
    ("HDR above 1080p", "m", " && g_bw == 1920u && g_bh == 1080u ? \"CANVAS HDR PQ\"", " ? \"CANVAS HDR PQ\""),
):
    s = {"m": MAIN, "b": BUSY}
    assert s[f].count(a) == 1, name
    s[f] = s[f].replace(a, b)
    assert run(s["m"], s["b"])[0] != 0, ("a broken copy passes", name)
print("PASS test_hdr_memo")
