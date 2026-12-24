#!/usr/bin/env python3
"""sysflex.h own_watch / own_give_back / own_marked: a title that runs low on FlexibleMemory beside an own pool gets it back, and no own
pool from its next start on.

The real functions run on a made-up title: the memory falls, one mark is written, with the version in it; another version does not
follow it; without an own pool, before the pool is ready, or when the count fails, nothing is written. Then the canvas stops, and the
memory is exchanged only when nothing of ours is on the GPU any more, a second after the stop at the earliest, once."""
import pathlib
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "own_watch"
H = (SRC / "sysflex.h").read_text(encoding="utf-8")
B = (SRC / "busy_memo.h").read_text(encoding="utf-8")
M = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
C = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#define LOG_DIR "/d"
static const char *ver = "2.37"; 
#define VCFG_TRACE_VERSION ver
enum { NP_PENDING, NP_READY };
static struct { int src, own, can_back; } g_sfp; static uint32_t g_flips = 500; static const char *g_title_id = "T";
typedef struct { void *vg; int st, decided; } Np;
#define SFP_BYTES 0x2000000ull
static int cv_fault, g_sf_kb, busy, submitting, swaps, swap_rc; static uint64_t g_ups_pool_va;
#define g_fg_submitting submitting
static int canvas_release_blocked(void) { return busy; }
static int64_t flex; static char file[128]; static int have, writes, stages, logs, ro;
static int64_t ph_ps4_flex(void) { return flex; }
static int ph_ps4_read_text(const char *p, char *b, int n) { if (!have || strcmp(p, "/d/ownpool-T.low")) return -1; snprintf(b, (size_t)n, "%s", file); return (int)strlen(b); }
static int ph_ps4_write_text(const char *p, const char *t) { if (ro || strcmp(p, "/d/ownpool-T.low")) return -1; snprintf(file, sizeof(file), "%s", t); have = 1; writes++; return 0; }
static Np g_np = { (void *)0x1000, NP_PENDING, 0 };
static int no_room, holds, frees;   /* the system's 32 MB: taken before the canvas stops, given up right before the exchange */
static int sf_ps4_map(void **va, uint64_t len, int prot, uint64_t hint) { (void)hint; if (no_room || len != SFP_BYTES || prot != 0x33 || cv_fault) { *va = 0; return 12; } holds++; *va = (void *)0x2000; return 0; }
static int ph_ps4_unmap(void *va, uint64_t len) { if (va != (void *)0x2000 || len != SFP_BYTES) return 22; frees++; return 0; }
static int sff_swap(void *va, uint64_t len, uint64_t hint) { (void)hint; if (va != g_np.vg || len != SFP_BYTES || !cv_fault || busy || submitting || g_ups_pool_va || holds != 1 || frees != 1) return 99; swaps++; if (!swap_rc) flex += (int64_t)len; return swap_rc; }
#define STAGE(...) do { char s_[300]; snprintf(s_, sizeof(s_), __VA_ARGS__); stages++; } while (0)
#define np_logf(...) do { char s_[300]; snprintf(s_, sizeof(s_), __VA_ARGS__); logs++; } while (0)
#define MB (1ll << 20)
@CODE@
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(int argc, char **argv)
{
    uint64_t t = 0; const uint64_t s = 500000;
    if (argc > 1) {   /* what cannot go back stays, and the title is left alone: no exchange here, the upscaler uses it, the exchange fails, the system has no 32 MB: then the canvas is not stopped either */
        int k = argv[1][0] - '0';
        g_sfp.src = g_sfp.own = 1; g_np.st = NP_READY; g_np.decided = 1; g_sfp.can_back = k != 0; g_ups_pool_va = k == 1; swap_rc = k == 2 ? 12 : 0; no_room = k == 3;
        if (k == 4) { flex = 10 * MB; own_watch(t += s); CHECK(writes == 1 && cv_fault == 1 && holds == 1); puts("ok"); return 0; }   /* mark and stop in one look */
        for (int i = 0; i < 12; i++) { flex = 10 * MB - i; own_watch(t += s); }
        CHECK(writes == 1 && cv_fault == (k == 2) && swaps == (k == 2) && g_sfp.own && !g_sf_kb);
        puts("ok"); return 0;
    }
    CHECK(own_room(80 * MB, 32 * MB) && !own_room(80 * MB - 1, 32 * MB) && !own_room(-1, 32 * MB) && own_low(0) && own_low(16 * MB - 1) && !own_low(16 * MB) && !own_low(-1));
    flex = 1 * MB; own_watch(t += s); CHECK(!logs && !writes);                       /* no own pool: not looked at */
    g_sfp.src = g_sfp.own = 1; own_watch(t += s); CHECK(!logs && !writes);           /* not ready yet */
    g_np.st = NP_READY; flex = -1; own_watch(t += s); CHECK(!logs && !writes);       /* the count fails */
    flex = 60 * MB; own_watch(t += s); CHECK(logs == 1 && !writes);
    flex = 3 * MB; own_watch(t + 1); CHECK(logs == 1 && !writes);                    /* not more than twice a second */
    flex = 59 * MB; own_watch(t += s); flex = 70 * MB; own_watch(t += s); CHECK(logs == 1);
    flex = 20 * MB; own_watch(t += s); CHECK(logs == 2 && !writes && !own_marked());
    g_sfp.can_back = 1; submitting = 1; busy = 1;
    flex = 15 * MB; own_watch(t += s); CHECK(writes == 1 && stages == 1 && own_marked() && !cv_fault && !holds);   /* not settled who uses the pool */
    g_np.decided = 1;
    flex = 14 * MB; own_watch(t += s); CHECK(writes == 1 && stages == 2 && holds == 1 && cv_fault == 1 && !swaps); /* the memory first, then the stop */
    own_watch(t += s); CHECK(!swaps);                                                                       /* half a second */
    own_watch(t += s); CHECK(!swaps); submitting = 0; own_watch(t += s); CHECK(!swaps);                     /* still on the GPU */
    busy = 0; own_watch(t += s); CHECK(swaps == 1 && flex == 46 * MB && !g_sfp.own && g_sf_kb == 32768 && stages == 3);
    for (int i = 0; i < 5; i++) { flex = 1 * MB; own_watch(t += s); } CHECK(swaps == 1 && writes == 1);     /* once */
    ver = "2.38"; CHECK(!own_marked()); ver = "2.37"; CHECK(own_marked());
    puts("ok");
    return 0;
}
/* what cannot go back stays: argv: which reason */
"""


def cut(a: str, b: str) -> str:
    i = H.index(a)
    return H[i:H.index(b, i)]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    code = (B[B.index("/* mark core"):B.index("/* end mark core */")] + cut("#define MP_OWN_SPARE", "/* own pool held")
            + cut("#define MP_OWN_LOW", "\n\n") + "\n" + cut("static void own_mark_path(", "static void *sfp_thread(void *arg)"))
    c, exe = OUT / "t.c", OUT / "t.exe"
    c.write_text(C.replace("@CODE@", code), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-Wall", "-Wno-unused-but-set-variable", "-Wno-unused-but-set-global", "-Werror", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    for k in "01234":
        r = subprocess.run([str(exe), k], capture_output=True, text=True)
        assert r.returncode == 0, (k, r.stdout)
    assert "&& !own_marked();" in M and "own_watch(sceKernelGetProcessTime());" in M[M.index("static void *io_thread("):]
    # the exchange: the same length is there elsewhere first; proven on a piece of its own before the pool counts as able to go back
    f = (SRC / "sf_fast.h").read_text(encoding="utf-8")
    sw = f[f.index("static int sff_swap(void *va"):f.index("\n}\n", f.index("static int sff_swap(void *va"))]
    assert sw.index("sf_ps4_map(&a, len") < sw.index("return rc ? rc : -1;") < sw.index("ph_ps4_unmap(a, len);") < sw.index("0x10 /*MAP_FIXED*/")
    assert H.index("if (paid) g_sfp.can_back = sff_swap_works(hint);") < H.index("&n->st, NP_READY, __ATOMIC_RELEASE"), "known before the pool is there"
    # who writes to the pool from the title's own submits never gets the tail of an own one (review 14, 1)
    assert M.count("gv_pairs_set_pool((void *)") == 1 and "if (ok && !(g_sfp.src && g_sfp.own)) gv_pairs_set_pool(" in M
    print("test_own_watch: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
