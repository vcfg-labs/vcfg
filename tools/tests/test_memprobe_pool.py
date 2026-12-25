#!/usr/bin/env python3
"""memprobe pool view (classic/source/memprobe.h): host tests of the pure core between "/* mp core */" and
"/* end mp core */", compiled with the host C compiler (as test_regress_profile_walk.py).

1. Not-seen-mapped run computation: empty pool, full pool, hole at the top, hole not 2 MB aligned, unallocated hole not
   counted, type change splits runs, 8 largest runs kept in order, history bitmaps count as mapped.
2. VA walk with a fake VirtualQuery: forward progress, marks only non-pooled DirectMemory (uncommitted too), counts pooled
   regions, ends only by EACCES 0x8002000D (complete); another rc, no progress; no progress, a step backwards, the iteration cap and a failed first query are INCOMPLETE.
3. Log lines: INCOMPLETE is in the same line (and on the run lines), complete lines say complete, no line is longer than
   the 340-byte mp_log buffer.
4. Source guards: memprobe stays off without the flag file, the walk uses only VirtualQuery (flags 1), the pool view is
   called at plugin_load and in mp_summary, no big stack arrays, no allocation.
"""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
MP_H = (ROOT / "classic" / "source" / "memprobe.h").read_text(encoding="utf-8")
CORE = MP_H[MP_H.index("/* mp core */"):MP_H.index("/* end mp core */")]

DRIVER = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
""" + CORE + r"""
#define MIB 0x100000ull
static int fails = 0;
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); fails++; } } while (0)

static void reset(void) {
    memset(g_mp_ever_direct, 0, sizeof g_mp_ever_direct); memset(g_mp_ever_batch, 0, sizeof g_mp_ever_batch);
    memset(g_mp_ever_walk, 0, sizeof g_mp_ever_walk); memset(g_mp_now, 0, sizeof g_mp_now);
    memset(g_mp_alloc, 0, sizeof g_mp_alloc); memset(g_mp_alloc_ty, 0, sizeof g_mp_alloc_ty);
}

typedef struct { MpVq r[64]; int n; int fail_first; int stuck; int wrap; int endless; int bad_end; uint32_t calls; } Fake;
static int32_t fake_vq(uint64_t va, int flags, MpVq *o, void *ctx) {
    Fake *f = ctx; f->calls++;
    if (flags != 1) return -2;
    if (f->fail_first) return 0x80020002;
    if (f->stuck) { o->start = va; o->end = va; return 0; }
    if (f->wrap) { o->start = 0x1000; o->end = 0x2000; return 0; }
    if (f->endless) { o->start = va; o->end = va + 0x10000; return 0; }
    for (int i = 0; i < f->n; i++) if (f->r[i].end > va) { *o = f->r[i]; return 0; }
    return f->bad_end ? 0x80020002 : 0x8002000D;   /* nothing at or above va: EACCES */
}

int main(void) {
    MpPoolRes r;
    /* 1a empty pool: nothing allocated */
    reset(); mp_pool_calc(256 * MIB, &r);
    CHECK(r.never_bytes[0] == 0 && r.nruns[0] == 0 && r.alloc_pages == 0);
    /* 1b full: all allocated and all mapped -> nothing never mapped */
    reset(); mp_mark_alloc(0, 256 * MIB, 1); mp_mark(g_mp_now, 0, 256 * MIB); mp_pool_calc(256 * MIB, &r);
    CHECK(r.alloc_pages == 256 * 16 && r.now_pages == 256 * 16 && r.never_bytes[0] == 0 && r.nruns[0] == 0 && r.nruns[1] == 0);
    /* 1c hole at the top: 256 MiB allocated, the top 24 MiB never mapped */
    reset(); mp_mark_alloc(0, 256 * MIB, 3); mp_mark(g_mp_now, 0, 232 * MIB); mp_pool_calc(256 * MIB, &r);
    CHECK(r.never_bytes[0] == 24 * MIB && r.never_bytes[1] == 24 * MIB && r.nruns[0] == 1);
    CHECK(r.runs[0][0].start == 232 * MIB && r.runs[0][0].len == 24 * MIB && r.runs[0][0].type == 3);
    CHECK(r.runs[1][0].start == 232 * MIB && r.runs[1][0].len == 24 * MIB);
    /* 1d hole not 2M aligned: 0x1230000..0x1d30000 (11 MiB); its 2M-aligned part is 0x1400000..0x1c00000 (8 MiB) */
    reset(); mp_mark_alloc(0, 64 * MIB, 1);
    mp_mark(g_mp_now, 0, 0x1230000); mp_mark(g_mp_now, 0x1d30000, 64 * MIB - 0x1d30000);
    mp_pool_calc(64 * MIB, &r);
    CHECK(r.never_bytes[0] == 11 * MIB && r.runs[0][0].start == 0x1230000 && r.runs[0][0].len == 11 * MIB);
    CHECK(r.never_bytes[1] == 8 * MIB && r.runs[1][0].start == 0x1400000 && r.runs[1][0].len == 8 * MIB);
    /* 1e a 3 MiB hole holds no whole 2M block */
    reset(); mp_mark_alloc(0, 64 * MIB, 1); mp_mark(g_mp_now, 0, 0x1230000); mp_mark(g_mp_now, 0x1530000, 64 * MIB - 0x1530000);
    mp_pool_calc(64 * MIB, &r);
    CHECK(r.never_bytes[0] == 3 * MIB && r.nruns[0] == 1 && r.nruns[1] == 0 && r.never_bytes[1] == 0);
    /* 1f unallocated hole is not counted */
    reset(); mp_mark_alloc(0, 100 * MIB, 1); mp_mark_alloc(140 * MIB, 116 * MIB, 1); mp_pool_calc(256 * MIB, &r);
    CHECK(r.never_bytes[0] == 216 * MIB && r.alloc_pages == 216 * 16);
    CHECK(r.nruns[0] == 2 && r.runs[0][0].len == 116 * MIB && r.runs[0][1].len == 100 * MIB);
    /* 1g a type change splits a run; history bitmaps count as mapped */
    reset(); mp_mark_alloc(0, 16 * MIB, 1); mp_mark_alloc(16 * MIB, 16 * MIB, 5); mp_pool_calc(32 * MIB, &r);
    CHECK(r.nruns[0] == 2 && r.runs[0][0].type == 1 && r.runs[0][1].type == 5 && r.never_bytes[0] == 32 * MIB);
    mp_mark(g_mp_ever_direct, 0, 8 * MIB); mp_mark(g_mp_ever_batch, 8 * MIB, 8 * MIB); mp_mark(g_mp_ever_walk, 16 * MIB, 8 * MIB);
    mp_pool_calc(32 * MIB, &r);
    CHECK(r.never_bytes[0] == 8 * MIB && r.runs[0][0].start == 24 * MIB && r.ever_pages == 24 * 16 && r.now_pages == 0);
    /* 1h only the 8 largest runs are kept, largest first */
    reset();
    for (int k = 0; k < 12; k++) mp_mark_alloc((uint64_t)k * 4 * MIB, (uint64_t)(k + 1) * 0x10000, 1);   /* disjoint, growing */
    mp_pool_calc(64 * MIB, &r);
    CHECK(r.nruns[0] == 8 && r.runs[0][0].len == 12 * 0x10000 && r.runs[0][7].len == 5 * 0x10000);
    for (int k = 1; k < 8; k++) CHECK(r.runs[0][k - 1].len >= r.runs[0][k].len);
    /* 1i partial pages of an allocation are not allocated (inward), partial mapped pages are mapped (outward) */
    reset(); mp_mark_alloc(0x8000, 0x30000, 1); mp_pool_calc(4 * MIB, &r);
    CHECK(r.alloc_pages == 2 && r.runs[0][0].start == 0x10000 && r.runs[0][0].len == 0x20000);
    mp_mark(g_mp_now, 0x1ff00, 0x200); mp_pool_calc(4 * MIB, &r);
    CHECK(r.never_bytes[0] == 0);

    /* 2 walk */
    Fake f; MpWalk w;
    reset(); memset(&f, 0, sizeof f);
    f.r[0] = (MpVq){ 0x400000, 0x800000, 0, 0, 0, 0 };                           /* image, not direct */
    f.r[1] = (MpVq){ 0x200000000, 0x200800000, 0x1000000, 1, 1, 0 };            /* direct, phys 16 MiB, 8 MiB */
    f.r[2] = (MpVq){ 0x200800000, 0x200c00000, 0x3000000, 1, 1, 1 };            /* pooled: counted, not marked */
    f.r[3] = (MpVq){ 0x300000000, 0x300400000, 0x4000000, 1, 0, 0 };            /* direct, not committed: marked (safe direction) */
    f.r[4] = (MpVq){ 0x400000000, 0x400200000, 0x5000000, 1, 1, 0 };            /* direct, phys 80 MiB, 2 MiB */
    f.n = 5;
    mp_mark(g_mp_now, 0, 64 * MIB);   /* stale bits must be cleared by the walk */
    mp_walk(fake_vq, &f, &w);
    CHECK(w.complete == 1 && w.regions == 5 && w.direct_regions == 3 && w.direct_bytes == 14 * MIB && w.pooled_regions == 1 && w.pooled_bytes == 4 * MIB && f.calls == 6);
    CHECK(mp_bit(g_mp_now, 0x1000000 >> 16) && mp_bit(g_mp_now, (0x1800000 - 1) >> 16) && !mp_bit(g_mp_now, 0x1800000 >> 16));
    CHECK(!mp_bit(g_mp_now, 0) && !mp_bit(g_mp_now, 0x3000000 >> 16) && mp_bit(g_mp_now, 0x4000000 >> 16));
    CHECK(mp_bit(g_mp_now, 0x5000000 >> 16));
    /* the walk result feeds the pool view: 16 MiB allocated at 16 MiB, 8 MiB of it mapped */
    mp_mark_alloc(0x1000000, 16 * MIB, 2); mp_pool_calc(128 * MIB, &r);
    CHECK(r.now_pages == (14 * 16) && r.never_bytes[0] == 8 * MIB && r.runs[0][0].start == 0x1800000);
    /* incomplete walks */
    reset(); memset(&f, 0, sizeof f); f.stuck = 1; mp_walk(fake_vq, &f, &w);
    CHECK(!w.complete && w.regions == 0 && f.calls == 1 && w.why && !strcmp(w.why, "no forward progress"));
    memset(&f, 0, sizeof f); f.wrap = 1; mp_walk(fake_vq, &f, &w);   /* 2nd query at va 0x2000 answers a region below it */
    CHECK(!w.complete && f.calls == 2 && w.regions == 1 && !strcmp(w.why, "no forward progress"));
    memset(&f, 0, sizeof f); f.fail_first = 1; mp_walk(fake_vq, &f, &w);
    CHECK(!w.complete && w.regions == 0 && w.last_rc == (int32_t)0x80020002 && !strcmp(w.why, "first query failed"));
    memset(&f, 0, sizeof f); f.endless = 1; mp_walk(fake_vq, &f, &w);   /* never ends: stops at the cap */
    CHECK(!w.complete && f.calls == MP_WALK_MAX && w.regions == MP_WALK_MAX && !strcmp(w.why, "iteration cap"));
    /* any other rc than EACCES ends the walk, but it is not a complete one */
    reset(); memset(&f, 0, sizeof f); f.r[0] = (MpVq){ 0x200000000, 0x200400000, 0, 1, 1, 0 }; f.n = 1; f.bad_end = 1;
    mp_walk(fake_vq, &f, &w);
    CHECK(!w.complete && w.regions == 1 && w.last_rc == (int32_t)0x80020002 && !strcmp(w.why, "unexpected rc"));
    /* a fully walked VA space with no direct region is complete (it is not a free-memory claim: allocation decides) */
    memset(&f, 0, sizeof f); f.r[0] = (MpVq){ 0x400000, 0x800000, 0, 0, 0, 0 }; f.n = 1; mp_walk(fake_vq, &f, &w);
    CHECK(w.complete && w.direct_regions == 0);

    /* 3 formatting */
    reset(); memset(&f, 0, sizeof f); f.fail_first = 1; mp_walk(fake_vq, &f, &w);
    mp_mark_alloc(0, 64 * MIB, 4); mp_pool_calc(64 * MIB, &r);
    char buf[1024];
    int n = mp_fmt_pool(buf, sizeof buf, "plugin_load", &w, 1, &r);
    CHECK(n > 0 && n < 330 && strstr(buf, "INCOMPLETE, NOT PROOF OF FREE MEMORY") && strstr(buf, "allocated but not seen mapped since plugin load 64 MiB") && !strstr(buf, "NEVER"));
    n = mp_fmt_run(buf, sizeof buf, "plugin_load", 1, 0, &r.runs[1][0], 0);
    CHECK(n < 330 && strstr(buf, "[walk INCOMPLETE]") && strstr(buf, "DMQ type 4") && strstr(buf, "run 2M #1"));
    n = mp_fmt_run(buf, sizeof buf, "plugin_load", 0, 0, &r.runs[0][0], 1);
    CHECK(n < 330 && !strstr(buf, "INCOMPLETE") && strstr(buf, "run any #1") && strstr(buf, "len 0x4000000 (64 MiB)"));
    memset(&f, 0, sizeof f);
    f.r[0] = (MpVq){ 0x200000000, 0x200400000, 0, 1, 1, 0 }; f.n = 1; mp_walk(fake_vq, &f, &w);
    mp_pool_calc(64 * MIB, &r);
    n = mp_fmt_pool(buf, sizeof buf, "f120", &w, 1, &r);
    CHECK(strstr(buf, "f120: complete |") && !strstr(buf, "INCOMPLETE") && strstr(buf, "mapped now 4 MiB"));
    n = mp_fmt_pool(buf, sizeof buf, "f120", &w, 0, &r);
    CHECK(strstr(buf, "INCOMPLETE, NOT PROOF") && strstr(buf, "DMQ INCOMPLETE") && n < 330);
    /* pooled regions seen: the line and the run lines say INCOMPLETE although the walk ended normally */
    memset(&f, 0, sizeof f);
    f.r[0] = (MpVq){ 0x200000000, 0x200400000, 0, 1, 1, 1 }; f.n = 1; mp_walk(fake_vq, &f, &w);
    CHECK(w.complete && w.pooled_regions == 1 && !mp_walk_ok(&w, 1));
    n = mp_fmt_pool(buf, sizeof buf, "f120", &w, 1, &r);
    CHECK(strstr(buf, "INCOMPLETE, NOT PROOF OF FREE MEMORY") && strstr(buf, "pooled 1,") && n < 330);
    n = mp_fmt_walk(buf, sizeof buf, "f120", &w, 1, 0);
    CHECK(strstr(buf, "INCOMPLETE, NOT PROOF") && strstr(buf, "pooled 1/4096 KB") && strstr(buf, "VA walk complete"));
    /* worst-case numbers and a long tag stay inside the 330-byte buffer of mp_pool (mp_log takes 340) */
    memset(&w, 0xff, sizeof w); w.why = "no forward progress"; w.complete = 0;
    w.regions = w.direct_regions = w.pooled_regions = 4294967295u; w.pooled_bytes = ~0ull; w.last_va = ~0ull; w.last_rc = -1;
    memset(&r, 0, sizeof r); r.pool_pages = r.alloc_pages = r.now_pages = r.ever_pages = MP_BITS; r.never_bytes[0] = r.never_bytes[1] = MP_POOL_MAX;
    n = mp_fmt_pool(buf, sizeof buf, "frame_18000_summary", &w, 0, &r);
    printf("worst pool line %d\n", n);
    CHECK(n > 0 && n < 330);
    n = mp_fmt_walk(buf, sizeof buf, "frame_18000_summary", &w, 0, -1);
    printf("worst walk line %d\n", n);
    CHECK(n > 0 && n < 330 && strstr(buf, "INCOMPLETE, NOT PROOF"));
    MpRun big = { ~0ull, ~0ull, -1, 0 };
    n = mp_fmt_run(buf, sizeof buf, "frame_18000_summary", 1, 7, &big, 0);
    CHECK(n > 0 && n < 330);
    printf(fails ? "DRIVER FAILED %d\n" : "DRIVER OK\n", fails);
    return fails ? 1 : 0;
}
"""


class TestMemprobePool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("gcc") or shutil.which("clang") or shutil.which("cc")
        if not cc:
            raise unittest.SkipTest("no host C compiler")
        cls.tmp = tempfile.mkdtemp(prefix="mp_pool_")
        src = pathlib.Path(cls.tmp) / "d.c"
        src.write_text(DRIVER, encoding="utf-8")
        cls.exe = pathlib.Path(cls.tmp) / "d"
        subprocess.run([cc, "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-o", str(cls.exe), str(src)], check=True, timeout=120)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_core_driver(self):
        r = subprocess.run([str(self.exe)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DRIVER OK", r.stdout)

    def test_source_guards(self):
        # off without the flag file: mp_init returns before g_mp_on = 1, hooks go through MP_CALL
        init = MP_H[MP_H.index("static void mp_init(void)"):]
        self.assertLess(init.index("if (fd < 0) return;"), init.index("g_mp_on = 1;"))
        self.assertIn("MP_CALL(x) do { if (g_mp_on", MP_H)
        # the walk asks the kernel only through the injected query with flags 1
        walk = MP_H[MP_H.index("static void mp_walk("):MP_H.index("typedef struct { uint64_t start, len; int32_t type")]
        self.assertIn("MP_WALK_MAX", walk)
        self.assertIn("fn(va, 1, &q, ctx)", walk)
        self.assertIn("flags, &vq)", MP_H[MP_H.index("static int32_t mp_walk_vq"):])
        # nothing is allocated, mapped or released by the new code
        new = CORE + MP_H[MP_H.index("static int32_t mp_vquery_flags"):MP_H.index("static size_t mp_zero_tail")]
        for bad in ("malloc", "mmap(", "sceKernelAllocate", "sceKernelMap", "sceKernelRelease", "sceKernelMunmap"):
            self.assertNotIn(bad, new)
        # the pool view runs at plugin_load and in every summary
        self.assertIn('mp_pool("plugin_load");', MP_H)
        summ = MP_H[MP_H.index("static void mp_summary"):]
        self.assertIn("mp_pool(why);", summ[:200])
        # large buffers are file-scope statics; no stack array of 400+ bytes in the new code
        for m in re.finditer(r"^\s+(?:uint8_t|uint16_t|uint32_t|uint64_t|char|MpRun|MpPoolRes|MpVq)\s+\w+\[(\d+)\]", new, re.M):
            self.assertLess(int(m.group(1)), 400)
        self.assertNotIn("MpPoolRes r[", new)
        pool = MP_H[MP_H.index("static void mp_pool(const char *tag)\n{"):]
        pool = pool[:pool.index("\n}\n")]
        self.assertNotRegex(pool, r"MpPoolRes \w+;")

    def test_atomic_mark_and_dmq_end_rule(self):
        mark = MP_H[MP_H.index("mp_mark("):]
        mark = mark[:mark.index("\n}\n")]
        self.assertIn("__atomic_fetch_or(", mark)
        self.assertIn("__ATOMIC_RELAXED", mark)
        dmq = MP_H[MP_H.index("static void mp_dmq("):] if "static void mp_dmq(" in MP_H else MP_H[MP_H.index("mp_dmq("):]
        dmq = dmq[:dmq.index("\n}\n")]
        self.assertIn("MP_END_RC", dmq)


if __name__ == "__main__":
    unittest.main()
