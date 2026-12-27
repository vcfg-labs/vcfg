#!/usr/bin/env python3
"""TAILSCAN (classic/source/tail_scan.h, flag LOG_DIR/tail_scan, off without it): our picture behind the title's own display buffer.
The layouts seen: two 4K buffers 64 MB apart, two at 1080p 16 MB and 8 MB apart, a pooled or empty place behind them, 8 MB behind buffer 0 and
104 MB behind buffer 1. It is taken at the end of the block, only when it
and its twin are empty; the title writes to the twin later: generation ends and the place is not used again in this version."""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "tail_scan"


def read(n):
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


HDR, MAIN = read("tail_scan.h"), read("main.c")
T = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#define LOG_DIR "/d"
#define VCFG_TRACE_VERSION "9"
static int is_beta;
#define VCFG_IS_BETA is_beta
typedef struct { uint64_t start, end; int prot, type, flex, direct, pooled, committed; } MppVq;
static int bad, g_is_neo, g_np_mem = 1, g_ngame = 2, cv_fault, flag = 1, g_canvas_mode, g_mbuf_state = 1, g_mid1080 = 1; static uint64_t g_cv_np_scan = 7; static uint64_t g_buf[16]; static char g_title_id[16] = "CUSA00001", lost[128], logt[4096];
#define STAGE(...) do { size_t n = strlen(logt); snprintf(logt + n, sizeof(logt) - n, __VA_ARGS__); strcat(logt, "\n"); } while (0)
static uint64_t bs, step, tail_end, dirty[4]; static int tail_direct, tail_pooled, tail_prot, gone, one_block, heap_pooled; static uint64_t longer;
static int mpp_ps4_vq(uint64_t v, MppVq *q)
{
    const uint64_t i = (v - 0x4000000000ull) / step, b = 0x4000000000ull + i * step;
    if (i >= 2) return -1;
    q->type = 3; q->committed = 1;
    if (v < b + bs) { q->start = b; q->end = b + bs; q->direct = 1; q->prot = 0x33; return 0; }
    if (v >= b + tail_end || tail_end == bs) { q->start = b + step; q->end = b + step + bs; q->direct = 1; q->prot = 0x33; return 0; }   /* the next one, with a hole before it */
    if (one_block) { q->start = b + bs; q->end = i ? 0x4040000000ull : b + step; q->direct = 1; q->pooled = i && heap_pooled; q->prot = 0x33; return 0; }
    q->start = b + bs; q->end = b + tail_end + (i ? longer : 0); q->direct = tail_direct; q->pooled = tail_pooled; q->prot = tail_prot; return 0;
}
static int vcfg_probe_copy(void *d, const void *s, size_t n)
{
    const uint64_t a = (uint64_t)(uintptr_t)s; memset(d, 0, n);
    for (int i = 0; i < 4; i++) if (dirty[i] && a <= dirty[i] && dirty[i] < a + 0x1000) memset(d, 7, n);
    return !gone;
}
static int sceKernelOpen(const char *p, int f, int m) { return strstr(p, ".lost") ? (f || lost[0] ? 5 : -1) : flag ? 6 : -1; }
static int flag_fd_text(int fd, char *t, size_t c) { if (fd < 0) return 0; strcpy(t, fd == 5 ? lost : flag == 2 ? "0" : "1"); return 1; }
static long sceKernelWrite(int fd, const void *b, size_t n) { memcpy(lost, b, n); lost[n] = 0; return (long)n; }
static int sceKernelClose(int fd) { return 0; }
static int mark_holds(const char *t, const char *v) { const char *p = strstr(t, " v="); return p && !strncmp(p + 3, v, strlen(v)); }
#include "tail_scan.h"
static void lay(uint64_t size, uint64_t st, uint64_t end) { bs = size; step = st; tail_end = end; tail_direct = 1; tail_pooled = gone = 0; tail_prot = 0x33; memset(dirty, 0, sizeof(dirty)); logt[0] = 0; g_buf[0] = 0x4000000000ull; g_buf[1] = g_buf[0] + st; }
#define CHECK(c) do { if (!(c)) { bad++; printf("FAIL line %d: %s\n%s", __LINE__, #c, logt); } } while (0)
#define FHD 0x7E9000ull
int main(void)
{
    const uint64_t b1 = 0x4001000000ull;
    lay(FHD, 0x1000000, 0x1000000); CHECK(tail_find(FHD) == b1 + 0x1000000 - 0x7F0000 && g_tail_twin == 0x4000000000ull + 0x1000000 - 0x7F0000 && g_tail_len == 0x7F0000);
    CHECK(tail_find(0x7F8000) == b1 + 0x800000);
    dirty[0] = b1 + FHD + 0x1000; dirty[1] = 0x4000000000ull + FHD + 0x20000; CHECK(tail_find(FHD) != 0);                /* the padding of the tiled picture */
    dirty[2] = 0x4000000000ull + 0xC00000; CHECK(!tail_find(FHD)); dirty[2] = b1 + 0xFFF000; CHECK(!tail_find(FHD));     /* either of them in use */
    lay(FHD, 0x800000, 0x800000); CHECK(!tail_find(FHD));                                                                /* 8 MB apart */
    lay(FHD, 0x1000000, FHD); CHECK(!tail_find(FHD)); CHECK(!tail_find(0x7E0000));                                                                    /* nothing behind it but addresses */
    lay(FHD, 0x1000000, 0x1000000); tail_pooled = 1; CHECK(!tail_find(FHD)); tail_pooled = 0; tail_direct = 0; CHECK(!tail_find(FHD)); tail_direct = 1; tail_prot = 3; CHECK(!tail_find(FHD));
    lay(FHD, 0x1000000, 0x1000000); gone = 1; CHECK(!tail_find(FHD)); gone = 0; g_ngame = 1; CHECK(!tail_find(FHD)); g_ngame = 2;   /* no twin */
    lay(0x1FA4000, 0x4000000, 0x4000000); CHECK(tail_find(0x1FA4000) == 0x4004000000ull + 0x4000000 - 0x1FB0000);
    CHECK(tail_on()); flag = 0; CHECK(!tail_on()); is_beta = 1; CHECK(tail_on()); flag = 2; CHECK(!tail_on()); is_beta = 0; CHECK(!tail_on()); flag = 1;
    /* 8.09 MB behind buffer 0, a large block behind buffer 1: taken one buffer distance behind buffer 1, never further back in the block */
    lay(FHD, 0x1000000, 0x1000000); one_block = 1; CHECK(tail_find(FHD) == b1 + 0x1000000 - 0x7F0000 && g_tail_twin == b1 - 0x7F0000 && strstr(logt, "..0x4040000000"));
    dirty[0] = b1 + 0x1000000; CHECK(tail_find(FHD) == b1 + 0x1000000 - 0x7F0000); dirty[0] = 0x403FFFF000ull; CHECK(tail_find(FHD) != 0);      /* the heap beyond is not ours to look at */
    dirty[0] = b1 + 0xC00000; CHECK(!tail_find(FHD)); dirty[0] = b1 + 0xFFF000; CHECK(!tail_find(FHD)); dirty[0] = b1 - 0x400000; CHECK(!tail_find(FHD));   /* either place in use */
    lay(FHD, 0x1000000, 0x1000000); heap_pooled = 1; CHECK(!tail_find(FHD)); heap_pooled = 0; CHECK(!tail_find(0x3F0000));                       /* the distance itself holds two pictures */
    { const uint64_t t = g_buf[0]; g_buf[0] = g_buf[1]; g_buf[1] = t; CHECK(tail_find(FHD) != 0 && g_tail_twin + tail_find(FHD) == 2 * b1 + 0x1000000 - 2 * 0x7F0000); }   /* the higher buffer is number 0 */
    lay(FHD, 0x1000000, 0x1000000); g_ngame = 1; CHECK(!tail_find(FHD)); g_ngame = 2; g_tail_scan = tail_find(FHD) != 0; CHECK(g_tail_scan);      /* no twin; and the watch */
    for (uint64_t t = 1; t < 40; t++) tail_io(10000000 + t * 1000000); CHECK(!cv_fault && g_tail_scan);
    dirty[1] = b1 - 0x400000; for (int i = 0; i < 16; i++) tail_io(60000000 + i * 1000000ull); CHECK(cv_fault == 1 && lost[0] && !g_tail_scan); cv_fault = 0; lost[0] = 0;
    lay(FHD, 0x800000, 0x800000); CHECK(!tail_find(FHD)); lay(FHD, 0x2000000, 0x2000000); CHECK(!tail_find(FHD)); one_block = 0;                /* no room, or room for two, behind buffer 0 */
    lay(FHD, 0x40000000, 0x40000000); CHECK(!tail_find(FHD));                                                                                 /* a large block behind each: the heap is behind them */
    {   /* three buffers: the large block behind the middle one, then behind the last one, and a gap of another size before it */
        MppVq b[3] = { { 0x1000000, 0x17E9000 }, { 0x2000000, 0x27E9000 }, { 0x9000000, 0x97E9000 } }, t[3] = { { 0x17E9000, 0x2000000 }, { 0x27E9000, 0x9000000 }, { 0x97E9000, 0xA000000 } };
        tail_cap(b, t, 3, 0x7F0000); CHECK(t[1].end == 0x9000000 && t[2].end == 0xA000000);
        b[2].start = 0x3000000; b[2].end = 0x37E9000; t[1].end = 0x3000000; t[2].start = 0x37E9000; tail_cap(b, t, 3, 0x7F0000); CHECK(t[2].end == 0x4000000);
        t[2].end = 0xA000000; t[1].end = 0x2FF0000; tail_cap(b, t, 3, 0x7F0000); CHECK(t[2].end == 0xA000000);
    }
    lay(FHD, 0x1000000, 0x1000000); longer = 0x20000; CHECK(!tail_find(FHD)); longer = 0;                                /* not alike */
    lay(FHD, 0x1000000, 0x1000000); g_tail_scan = tail_find(FHD) != 0; for (uint64_t t = 1; t < 100; t++) tail_io(t * 1000000); CHECK(!cv_fault && !lost[0] && tail_on());
    dirty[0] = b1 + 0xC00000; for (int i = 0; i < 20; i++) tail_io(200000000 + i * 1000000ull); CHECK(!cv_fault);                                                      /* our own picture */
    dirty[1] = 0x4000000000ull + 0xC00000; for (int i = 0; i < 16; i++) tail_io(300000000 + i * 1000000ull); CHECK(cv_fault == 1 && lost[0] && !tail_on() && !g_tail_scan);
    strcpy(lost, "old v=8\n"); CHECK(tail_on()); lost[0] = 0;
    cv_fault = 0; lay(FHD, 0x1000000, 0x1000000); g_tail_scan = tail_find(FHD) != 0; g_buf[0] += 0x40000000; tail_io(400000000); CHECK(cv_fault == 1 && !lost[0] && !g_tail_scan);   /* other buffers */
    g_mbuf_state = 1; g_canvas_mode = 1; tail_flip(); CHECK(g_mbuf_state == 1);                      /* a canvas start: cv_fault stops it */
    g_canvas_mode = 0; tail_flip(); CHECK(g_mbuf_state == -1 && !g_mid1080); g_mbuf_state = 1; tail_flip(); CHECK(g_mbuf_state == -1);   /* classic, also after a new set-up */
    g_cv_np_scan = 8; g_mbuf_state = 1; tail_flip(); CHECK(g_mbuf_state == 1);                       /* a picture elsewhere is not touched */
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name, hdr):
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "tail_scan.h").write_text(hdr, encoding="utf-8")
    c, bc = d / "t.c", d / "t.bc"
    c.write_text(T, encoding="utf-8", newline="\n")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-I", str(d), "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    return r.returncode, r.stdout[-1500:] + r.stderr[-300:]


def main() -> int:
    rc, out = run("t", HDR)
    print(out)
    fail = rc != 0
    for name, a, b in (("start", "(t->end - need) & ~(TAIL_GRID - 1u)", "(t->start + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u)"), ("pooled", "t->pooled || ", ""), ("direct", "!t->direct || ", ""),
                       ("prot", "(t->prot & 0x30) != 0x30 || ", ""), ("hole", "t->start != b->end || ", ""), ("used", "if (u || (span", "if ((span"), ("twin", "if (twin < 0) return 0;", ""),
                       ("watch", "tail_used(g_tail_twin, g_tail_len, turn++ & 15u, 16u)", "0"), ("block", " || t->end - t->start >= 2u * need", ""), ("cap", "    tail_cap(vb, vt, 8, len);", ""), ("touch", "t[lo].end != b[hi].start || ", ""), ("beyond", "t[hi].end = end;", ";"),
                       ("alike", " || (span && t.end - b.start != span)", ""), ("moved", "if (g_buf[0] != g_tail_buf0) {", "if (0) {"), ("lost", "return !(flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION));", "return 1;")):
        assert HDR.count(a) == 1, name
        rc, out = run("m_" + name, HDR.replace(a, b))
        if rc != 1:
            print(f"FAIL: the copy without \"{name}\" gives {rc}\n{out}")
            fail = True
    for ok, what in ((re.search(r"g_np_mem = 1;", MAIN) and "g_cv_np_scan = t; g_tail_scan = 1;" in MAIN, "taken as a picture that is not ours to release"),
                     ("if (g_tail_scan) { g_tail_scan = 0; tail_lost(" in MAIN, "a refusal costs this title only"),
                     (MAIN.index("if (!m && !g_canvas_mode && !g_scan_lin && dm_avail(0x200000) < one && tail_on()) {") < MAIN.index('safe_refuse("NO DISPLAY MEM");'), "the classic path asks before it refuses"),
                     ("!in.have_reserve && !g_is_neo && one != CV_720_SURFACE && tail_on()" in MAIN, "the canvas on a base console only"),
                     ("tail_io(sceKernelGetProcessTime());" in MAIN, "the twin is watched"),
                     (MAIN.count("tail_flip();") == 2, "both flip hooks stop a classic start"),
                     (MAIN.index("tail_find(one) : 0;") < MAIN.index("form = np_fit_scan(pl, &in, va, size, one);"), "before the pool scan-out"),
                     (not re.search(r"Munmap|ReleaseDirect|memset\(\(void|MapDirect", HDR), "the title's memory is never changed or given back")):
        if not ok:
            print("FAIL: wiring:", what)
            fail = True
    print("test_tail_scan:", "FAIL" if fail else "OK")
    return fail


if __name__ == "__main__":
    sys.exit(main())
