#!/usr/bin/env python3
"""sysflex.h own_watch / own_give_back / own_marked: a title that runs low on FlexibleMemory beside an own pool gets it back, and no own
pool from its next start on.

The real functions run on a made-up title: the memory falls, one mark is written, with the version in it; another version does not
follow it; without an own pool, before the pool is ready, or when the count fails, nothing is written. Then the canvas stops, and the
memory goes only when nothing of ours is on the GPU any more, a second after the stop at the earliest, once. Nothing is unmapped and nothing
is asked of the system on the way (review 15, 1): the views of the spare piece are all there is, a refusal is asked again for five seconds."""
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
#define VCFG_NETPOOL
enum { NP_PENDING, NP_READY };
static struct { int src, own, can_back, back, unused; } g_sfp; static int g_canvas_mode = 1; static uint32_t g_flips = 500; static const char *g_title_id = "T";
typedef struct { void *vg; int st, decided; } Np;
#define SFP_BYTES 0x2000000ull
static int cv_fault, busy, submitting, swaps, swap_rc; static uint64_t g_ups_pool_va;
#define g_fg_submitting submitting
static int canvas_release_blocked(void) { return busy; }
static int64_t flex; static char file[128]; static int have, writes, stages, logs, ro;
static int64_t ph_ps4_flex(void) { return flex; }
static int ph_ps4_read_text(const char *p, char *b, int n) { if (!have || strcmp(p, "/d/ownpool-T.low")) return -1; snprintf(b, (size_t)n, "%s", file); return (int)strlen(b); }
static int ph_ps4_write_text(const char *p, const char *t) { if (ro || strcmp(p, "/d/ownpool-T.low")) return -1; snprintf(file, sizeof(file), "%s", t); have = 1; writes++; return 0; }
static Np g_np = { (void *)0x1000, NP_PENDING, 0 };
typedef int SffOps; static const SffOps g_sff_ops; static int g_sff_spare = 7, refusals;   /* no way to unmap or to ask the system for memory is there: it would not compile */
static int sff_lay(const SffOps *o, int fd, void *va, uint64_t len, uint64_t *at)
{
    if (o != &g_sff_ops || fd != 7 || va != g_np.vg || len != SFP_BYTES || !cv_fault || busy || submitting || g_ups_pool_va) return 99;
    if (swap_rc && (swap_rc != 11 || refusals < 3)) { refusals++; if (!*at) *at = 0x300000; return swap_rc; }
    if (swap_rc == 11 && *at != 0x300000) return 98;   /* goes on where it was */
    swaps++; *at = len; flex += (int64_t)len; return 0;
}
static int closes; static void sff_spare_close(void) { closes += g_sff_spare >= 0; g_sff_spare = -1; }
#define STAGE(...) do { char s_[300]; snprintf(s_, sizeof(s_), __VA_ARGS__); stages++; } while (0)
#define np_logf(...) do { char s_[300]; snprintf(s_, sizeof(s_), __VA_ARGS__); logs++; } while (0)
#define MB (1ll << 20)
@CODE@
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(int argc, char **argv)
{
    uint64_t t = 0; const uint64_t s = 500000;
    if (argc > 1 && argv[1][0] == '5') {   /* the next start was asked for and refused: no fd is left, so the pool stays and the title is left alone */
        g_sfp.src = g_sfp.own = 1; g_np.st = NP_READY; g_np.decided = 1; g_sfp.can_back = 1; own_restarts(); own_restarts();
        for (int i = 0; i < 30; i++) { flex = 10 * MB - i; own_watch(t += s); }
        CHECK(closes == 1 && writes == 1 && !cv_fault && !swaps && !g_sfp.back); puts("ok"); return 0;
    }
    if (argc > 1 && argv[1][0] == '6') {   /* taken, and then frame generation was refused: the title has plenty and gets it back all the same, without a mark */
        flex = 60 * MB; own_unused(); CHECK(!g_sfp.unused && !g_np.decided);   /* no own pool */
        g_sfp.src = g_sfp.own = 1; g_sfp.can_back = 1; own_unused();
        for (int i = 0; i < 5; i++) own_watch(t += s);
        CHECK(!swaps);                                                          /* its thread is still at it */
        g_np.st = NP_READY;
        for (int i = 0; i < 9; i++) own_watch(t += s);
        CHECK(swaps == 1 && g_sfp.back && closes == 1 && !writes && !own_marked() && flex == 92 * MB); puts("ok"); return 0;
    }
    if (argc > 1) {   /* what cannot go back stays, and the title is left alone: not on this system or the upscaler uses it: then the canvas is not stopped either; 2: always refused, 3: refused three times */
        int k = argv[1][0] - '0';
        g_sfp.src = g_sfp.own = 1; g_np.st = NP_READY; g_np.decided = 1; g_sfp.can_back = k != 0; g_ups_pool_va = k == 1; swap_rc = k == 2 ? 12 : k == 3 ? 11 : 0;
        if (k == 4) { flex = 10 * MB; own_watch(t += s); CHECK(writes == 1 && cv_fault == 1); puts("ok"); return 0; }   /* mark and stop in one look */
        for (int i = 0; i < 30; i++) { flex = 10 * MB - i; own_watch(t += s); }
        CHECK(writes == 1 && cv_fault == (k >= 2) && swaps == (k == 3) && g_sfp.own && g_sfp.back == (k == 3) && refusals == (k == 2 ? 10 : k == 3 ? 3 : 0) && closes == (k >= 2));   /* the spare's fd: closed when that is over */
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
    flex = 15 * MB; own_watch(t += s); CHECK(writes == 1 && stages == 1 && own_marked() && !cv_fault && !g_own_stops);   /* not settled who uses the pool */
    g_np.decided = 1;
    flex = 14 * MB; own_watch(t += s); CHECK(writes == 1 && stages == 2 && cv_fault == 1 && g_own_stops && !swaps);
    CHECK(fg_stopped() == 2);                                                                               /* the menu and the session say so from here on */
    g_own_stops = 0; CHECK(fg_stopped() == 1); g_canvas_mode = 0; CHECK(!fg_stopped()); g_canvas_mode = 1; g_own_stops = 1;   /* a frame that the GPU never finished; classic has no such end */
    own_watch(t += s); CHECK(!swaps);                                                                       /* half a second */
    own_watch(t += s); CHECK(!swaps); submitting = 0; own_watch(t += s); CHECK(!swaps);                     /* still on the GPU */
    busy = 0; own_watch(t += s); CHECK(swaps == 1 && flex == 46 * MB && g_sfp.own && g_sfp.back && stages == 3 && closes == 1);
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
            + cut("#define MP_OWN_LOW", "\n\n") + "\n" + cut("static void own_mark_path(", "static void *sfp_thread(void *arg)")
            + M[M.index("static int fg_stopped(void)"):M.index("// The canvas shows native frames because the game has turned to HDR")])
    c, exe = OUT / "t.c", OUT / "t.exe"
    c.write_text(C.replace("@CODE@", code), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-Wall", "-Wno-unused-but-set-variable", "-Wno-unused-but-set-global", "-Werror", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    for k in "0123456":
        r = subprocess.run([str(exe), k], capture_output=True, text=True)
        assert r.returncode == 0, (k, r.stdout)
    assert "&& !own_marked();" in M and "own_watch(sceKernelGetProcessTime());" in M[M.index("static void *io_thread("):]
    # the spare piece is made, and the way proven on two others, before the pool is there for anybody (test_sf_fast has the way itself)
    assert H.index("if (paid) g_sfp.can_back = sff_spare_make();") < H.index("&n->st, NP_READY, __ATOMIC_RELEASE"), "known before the pool is there"
    assert "g_sfp.own && !g_sfp.back && g_np.vg) *flex += (size_t)SFP_BYTES" in M, "what went back is not counted as ours"
    # no fd of the pool goes into the next start: closed after everything that can still say no, before the call
    mr = (SRC / "menu_restart.h").read_text(encoding="utf-8")
    assert mr.index("if (rest && !saving) {") < mr.index("own_restarts();") < mr.index('r = sceSystemServiceLoadExec("/app0/eboot.bin", NULL);')
    # the 2.36 tier's set-up writes into the pool from the io thread: not once the canvas has stopped for good
    c = M.index('canvas_c236_setup("a frame asks for it (io thread)")')
    assert "__atomic_load_n(&cv_fault, __ATOMIC_ACQUIRE) != 1 &&" in M[M.rindex("if (g_canvas_mode", 0, c):c]
    # who writes to the pool from the title's own submits never gets the tail of an own one (review 14, 1)
    assert M.count("gv_pairs_set_pool((void *)") == 1 and "if (ok && !(g_sfp.src && g_sfp.own)) gv_pairs_set_pool(" in M
    # the menu, the session and the pool line all ask why the canvas has ended (24.12.2026: 'waiting for buffers' and fg=on for the rest of the session)
    assert "s->stopped = fg_stopped();" in M and "inert[0] ? inert : opt_fg_plain(opt_stopped(fg_stopped())));" in M and "!native60_blocks_fg() && !fg_stopped());" in M
    # nor the upscaler, whose picture is in every real frame: with it the pool could never go back (own_give_back); its own buffers are in FlexibleMemory too
    assert M.count("np_ups_place(pl,") == 1 and "form == NP_FIT_ALL && !(g_sfp.src && g_sfp.own))" in M[:M.index("np_ups_place(pl,")][-260:]
    print("test_own_watch: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
