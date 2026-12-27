#!/usr/bin/env python3
"""sf_fast.h: the ways to get the system flexible pool as fast memory, on a system that takes, refuses, half does or lies.

The real core is compiled against a fake system. Whatever a way does: nothing of it stays mapped unless it is the pool that is
returned, the pool returned is CPU + GPU read and write over its whole length, a way whose type is shown goes before one that
was only not refused, and without a way that works the caller maps the pool as before. Broken copies of the core are caught.
How an own pool goes back (sff_lay): the fake system looks at every call whether the whole range is mapped, refuses calls in the
middle, takes the old view away with a refused one, and counts who pays for what."""
import pathlib
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "sf_fast"
HDR = (SRC / "sf_fast.h").read_text(encoding="utf-8")
CORE = HDR[HDR.index("/* sff core"):HDR.index("/* end sff core */")]
POOL = (SRC / "sysflex.h").read_text(encoding="utf-8")
C = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
@CORE@
#define P 0x4000ull
#define POOL 0x2000000ull
typedef struct { uint8_t *va; uint64_t len; int prot, type, flex; uint64_t cut; int prot2, type2; } Map;   /* cut: from there on prot2 / type2 */
static Map m[8]; static int nm, unmap_bad, flushes; static int64_t flex = 5ll << 20;
/* what the system does: refuse, or how much of the length the call changes, whether the type is shown, whether access is lost */
static int tp_rc, tp_10_rc, bm_rc, own_rc, half, hide, lose, forget, pool_refused, cpu_map_rc;
static char lg[8192];
static Map *find(const void *va) { for (int i = 0; i < nm; i++) if ((const uint8_t *)va >= m[i].va && (const uint8_t *)va < m[i].va + m[i].len) return &m[i]; return 0; }
static int add(void **va, uint64_t len, int prot, int type, int fl) { uint8_t *b = calloc(1, len + 0x10000); m[nm] = (Map){ (uint8_t *)(((uintptr_t)b + 0xffff) & ~(uintptr_t)0xffff), len, prot, type, fl, 0, 0, 0 }; *va = m[nm++].va; return 0; }
static int f_map(void **va, uint64_t len, int prot, uint64_t hint) { (void)hint; if (prot == 3 && cpu_map_rc) return cpu_map_rc; return add(va, len, prot, 0, 1); }
static int f_unmap(void *va, uint64_t len) { Map *x = find(va); if (!x || x->va != va || x->len != len) { unmap_bad++; return -1; } if (!x->flex) flex += (int64_t)len; *x = m[--nm]; return 0; }
static int change(void *va, uint64_t len, int type, int prot)
{
    Map *x = find(va); if (!x || x->va != va || x->len != len) return 22;
    if (pool_refused && len == POOL) return 12;
    if (half) { x->cut = len / 2; x->prot2 = lose ? 0 : x->prot; x->type2 = x->type; }
    x->prot = prot; if (!hide) x->type = type; if (lose && !half) x->prot = 3; return 0;
}
static int f_tp(void *va, uint64_t len, int type, int prot) { int rc = type == 10 ? tp_10_rc : tp_rc; return rc ? rc : change(va, len, type, prot); }
static int f_bm(void *va, uint64_t len, int type, int prot) { return bm_rc ? bm_rc : change(va, len, type, prot); }
static int f_own(void **va, uint64_t len, char *why, int n) { snprintf(why, (size_t)n, "fake"); if (own_rc) return own_rc; flex -= (int64_t)len; return add(va, len, 0x33, 3, 0); }
static int f_vq(uint64_t a, SffVq *q)
{
    Map *x = find((void *)(uintptr_t)a); if (!x) return -1;
    uint64_t s = (uint64_t)(uintptr_t)x->va; int tail = x->cut && a >= s + x->cut;
    *q = (SffVq){ tail ? s + x->cut : s, x->cut && !tail ? s + x->cut : s + x->len, tail ? x->prot2 : x->prot, tail ? x->type2 : x->type, x->flex }; return 0;
}
static int64_t f_flex(void) { return flex; }
static void f_flush(const volatile void *va, uint64_t len) { flushes++; if (forget) memset((void *)(uintptr_t)va, 0, len); }
static void f_log(const char *l) { if (strlen(lg) + strlen(l) < sizeof(lg) - 2) { strcat(lg, l); strcat(lg, "\n"); } }
/* the range under exchange: one own object of n pieces, its memory comes back with its last view; the spare is SFF_PIECE of memory, fd 7 */
static uint8_t *rg, *spare; static int rn, own_left, views, calls, fills, refuse_at, refuse_n, takes, fill_rc, holes, charge, naps, slow, broken_view; static uint8_t kind[64];   /* 0 a hole, 1 own, 2 the spare, 3 filled */
static void whole(void) { for (int i = 0; i < rn; i++) if (!kind[i]) holes++; }
static int64_t late;
static void leave(int i) { if (kind[i] == 1 && !--own_left) { if (slow) late = (int64_t)rn << 20; else flex += (int64_t)rn << 20; } kind[i] = 0; }
static int f_view(void *va, uint64_t len, int fd)
{
    int i = (int)(((uint8_t *)va - rg) / (int64_t)SFF_PIECE); calls++; if (kind[i]) whole();
    if (len != SFF_PIECE || fd != 7 || i < 0 || i >= rn) return 99;
    if (i == refuse_at && refuse_n > 0) { refuse_n--; if (takes) leave(i); return 12; }
    leave(i); kind[i] = 2; views++; if (charge) flex -= (int64_t)len; if (!broken_view) memcpy(va, spare, len); return 0;
}
static int f_fill(void *va, uint64_t len) { int i = (int)(((uint8_t *)va - rg) / (int64_t)SFF_PIECE); fills++; if (kind[i] || len != SFF_PIECE) return 98; if (fill_rc) return fill_rc; kind[i] = 3; return 0; }
static int f_vq2(uint64_t a, SffVq *q) { int64_t d = (int64_t)(a - (uint64_t)(uintptr_t)rg); if (d < 0 || d >= rn * (int64_t)SFF_PIECE || !kind[d >> 20]) return -1; uint64_t s = (uint64_t)(uintptr_t)rg + ((uint64_t)(d >> 20) << 20); *q = (SffVq){ s, s + SFF_PIECE, 0x33, kind[d >> 20] == 3 ? 0 : 3, 0 }; return 0; }
static void f_nap(void) { naps++; flex += late; late = 0; }
static const SffOps o = { f_map, f_unmap, f_tp, f_bm, f_own, f_vq, f_flex, f_flush, f_log, f_view, f_fill, f_nap };
static const SffOps o2 = { f_map, f_unmap, f_tp, f_bm, f_own, f_vq2, f_flex, f_flush, f_log, f_view, f_fill, f_nap };
static void range(int n) { rn = own_left = n; views = calls = fills = refuse_n = takes = fill_rc = holes = charge = naps = slow = broken_view = 0; refuse_at = -1; late = 0; lg[0] = 0; flex = 10ll << 20; for (int i = 0; i < 64; i++) kind[i] = i < n; }
static int kinds(int k) { int c = 0; for (int i = 0; i < rn; i++) c += kind[i] == k; return c; }
static int works(int n) { memset(rg, 9, (size_t)n << 20); memset(spare, 9, SFF_PIECE); return sff_lay_works(&o2, 7, spare, rg); }
static void *va;
static void clear(void) { while (nm) f_unmap(m[0].va, m[0].len); }
static void has(int64_t f) { clear(); flex = f; }
static int go(const char *t) { clear(); unmap_bad = flushes = 0; lg[0] = 0; va = (void *)1; return sff_open(&o, sff_parse(t), &va, POOL, 0); }
static void sys(int tp, int tp10, int bm, int own) { tp_rc = tp; tp_10_rc = tp10; bm_rc = bm; own_rc = own; half = hide = lose = forget = pool_refused = cpu_map_rc = 0; has(5ll << 20); }
/* the invariants of every outcome */
static int sane(int w)
{
    if (unmap_bad) return 0;
    if (w < 0) return nm == 0 && va == 0;
    if (nm != 1 || m[0].va != va || m[0].len != POOL || m[0].prot != 0x33) return 0;
    return !m[0].cut || m[0].prot2 == 0x33;
}
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n%s", __LINE__, #c, lg); return 1; } } while (0)
int main(void)
{
    CHECK(sff_parse("") == 0 && sff_parse("0") == 0 && sff_parse("off tp3") == 0 && sff_parse("1\n") == 31 && sff_parse("tp3") == 1 && sff_parse("bm3, own") == 20);
    CHECK(sff_parse("log") == 63 && sff_parse("tp10 log") == 40 && sff_parse("nonsense") == 0 && sff_parse("tp3x") == 0 && sff_parse("averylongword tp3") == 1);
    int w;
    sys(0, 0, 0, 0); w = go("1"); CHECK(w == SFF_TP3 && sane(w) && m[0].type == 3 && flushes);
    sys(13, 0, 0, 0); w = go("1"); CHECK(w == SFF_BM3 && sane(w));
    sys(13, 0, 13, 0); w = go("1"); CHECK(w == SFF_TP10 && sane(w) && m[0].type == 10);
    sys(-1, -1, -1, 0); w = go("1"); CHECK(w == -1 && sane(w));                       /* 5 MB flexible: the piece of "own" works, the pool is not tried */
    CHECK(strstr(lg, "way own: yes") && strstr(lg, "not tried") && flex == 5ll << 20);
    has(200ll << 20); w = go("1"); CHECK(w == SFF_OWN && sane(w) && flex == 168ll << 20);
    has((32ll + 47) << 20); w = go("own"); CHECK(w == -1 && sane(w));
    has(1ll << 20); w = go("own"); CHECK(w == -1 && sane(w) && !strstr(lg, "fake"));   /* not even the piece */
    sys(13, 13, 13, 13); has(200ll << 20); w = go("1"); CHECK(w == -1 && sane(w) && flex == 200ll << 20);
    /* works on the piece, refused on the pool: the next way, at last none */
    sys(0, 0, 0, 13); pool_refused = 1; w = go("1"); CHECK(w == -1 && sane(w));
    pool_refused = 1; own_rc = 0; has(200ll << 20); w = go("1"); CHECK(w == SFF_OWN && sane(w));
    /* not refused but the type is not shown: only when no way shows it */
    sys(0, 13, 0, 0); hide = 1; w = go("1"); CHECK(w == SFF_TP3 && sane(w) && strstr(lg, "NOT shown"));
    has(200ll << 20); w = go("1"); CHECK(w == SFF_OWN && sane(w));
    /* half of the range changed: usable, but not as wanted. Half without access, or GPU access gone: not usable */
    sys(0, 13, 13, 13); half = 1; w = go("tp3"); CHECK(w == SFF_TP3 && sane(w) && strstr(lg, "NOT shown"));
    lose = 1; w = go("tp3"); CHECK(w == -1 && sane(w)); half = 0; w = go("tp3"); CHECK(w == -1 && sane(w));
    /* memory that does not hold what is written */
    sys(0, 0, 0, 0); forget = 1; w = go("1"); CHECK(w == -1 && sane(w));
    /* the CPU-only mapping alone is refused */
    sys(0, 0, 0, 0); cpu_map_rc = 12; w = go("cpu3"); CHECK(w == -1 && sane(w)); cpu_map_rc = 0; w = go("cpu3"); CHECK(w == SFF_CPU3 && sane(w));
    /* only the piece */
    sys(0, 0, 0, 0); w = go("1 log"); CHECK(w == -1 && sane(w) && strstr(lg, "way tp3: yes") && strstr(lg, "way tp10: yes") && strstr(lg, "way own: yes"));
    /* an own pool goes back: 32 calls, no address without memory at any of them, the title gets the 32 MB with the last one */
    clear(); rg = calloc(33, SFF_PIECE); spare = calloc(1, SFF_PIECE); uint64_t at = 0;
    range(32); CHECK(sff_lay(&o2, 7, rg, POOL, &at) == 0 && at == POOL && views == 32 && calls == 32 && kinds(2) == 32 && !holes && !fills && flex == 42ll << 20);
    /* refused in the middle, the old view stays: nothing is lost, nothing is back; asked again it goes on where it was */
    range(32); at = 0; refuse_at = 5; refuse_n = 1; CHECK(sff_lay(&o2, 7, rg, POOL, &at) == 12 && at == 5 * SFF_PIECE && kinds(2) == 5 && kinds(1) == 27 && !fills && flex == 10ll << 20);
    CHECK(sff_lay(&o2, 7, rg, POOL, &at) == 0 && kinds(2) == 32 && !holes && flex == 42ll << 20);
    /* refused and the old view gone: said once more; refused again: the hole is filled, and later the pool still goes back */
    range(32); at = 0; refuse_at = 9; refuse_n = 1; takes = 1; CHECK(sff_lay(&o2, 7, rg, POOL, &at) == 0 && kinds(2) == 32 && !fills && !holes);
    range(32); at = 0; refuse_at = 9; refuse_n = 2; takes = 1; CHECK(sff_lay(&o2, 7, rg, POOL, &at) == 12 && fills == 1 && kinds(3) == 1 && !kinds(0) && at == 9 * SFF_PIECE);
    CHECK(sff_lay(&o2, 7, rg, POOL, &at) == 0 && kinds(2) == 32 && !holes);
    /* whether it works here: both pieces, the memory back (also a moment later), no price for a view */
    range(2); CHECK(works(2) && !holes && flex == 12ll << 20 && !naps);
    range(2); slow = 1; CHECK(works(2) && naps == 1);
    range(2); charge = 1; CHECK(!works(2)); range(2); broken_view = 1; CHECK(!works(2) && views == 1);
    range(2); refuse_at = 1; refuse_n = 9; CHECK(!works(2)); range(2); refuse_at = 0; refuse_n = 9; CHECK(!works(2) && views == 0);
    range(2); own_left = 3; CHECK(!works(2) && naps == 20);   /* the memory does not come back */
    puts("ok");
    return 0;
}
"""


def build(core: str, name: str) -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(C.replace("@CORE@", core), encoding="utf-8")
    warn = ("-Wall", "-Werror") if name == "ok" else ("-w",)   # a broken copy may leave a function unused
    subprocess.run(host_cc.cmd("-std=c11", "-O1", *warn, str(c), "-o", str(exe)), check=True)
    return exe


def main() -> int:
    r = subprocess.run([str(build(CORE, "ok"))], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    print("the real core:", r.stdout.strip())
    for name, a, b in (
        ("a piece stays mapped", "        if (p) o->unmap(p, SFF_PIECE);\n", ""),
        ("a pool without access is used", "if ((q.prot & 0x33) != 0x33) ok = -1;", "if (0) ok = -1;"),
        ("the first way wins although its type is not shown", "            if (shown[i] != s) continue;\n", ""),
        ("what the piece holds is not asked", "rc == 0 && sff_holds(o, p)", "rc == 0"),
        ("own takes the title's last flexible memory", "#define SFF_KEEP_POOL 0x3000000ull", "#define SFF_KEEP_POOL 0x0ull"),
        ("the cache is not flushed", "        o->flush(*va, len);   //", "        //"),
        ("a hole is left", "        int f = o->fill(p, SFF_PIECE);\n", "        int f = 0;\n"),
        ("a refused piece is passed over", "if (sff_look(o, p, SFF_PIECE, 3, \"refused\") >= 0) return rc;", "if (sff_look(o, p, SFF_PIECE, 3, \"refused\") >= 0) continue;"),
        ("what the views cost is not asked", "    ok = ok && f1 - f0 > (int64_t)SFF_PIECE;\n", ""),
        ("what the view shows is not asked", "rc == 0 && *b == SFF_PAT && *c == 1u;", "rc == 0;"),
    ):
        assert CORE.count(a) == 1, name
        r = subprocess.run([str(build(CORE.replace(a, b), "broken"))], capture_output=True, text=True)
        if name == "the cache is not flushed":   # sff_holds flushes too: seen on the text only
            assert "flush(*va, len);" not in CORE.replace(a, b)
        else:
            assert r.returncode, f"not caught: {name}"
        print("caught:", name)
    f = POOL[POOL.index("static int sfp_open("):POOL.index("static void *sfp_thread(")]
    assert f.index("resolve(&rc)") < f.index("sff_pool(&va, SFP_BYTES, hint)") < f.index("sf_map_gpu(o, &va") < f.index("g_np_x.stage(w, c)")
    assert "fast >= 0 ? 0 : sf_map_gpu(" in f, "without the flag, or without a way, the pool is mapped as before"
    # the console's side: one call that replaces, on the spare's fd, whose memory is there before the pool is
    v = HDR[HDR.index("static int sff_ps4_view("):]
    v = v[:v.index("\n}\n")]
    assert v.count("sceKernelMmap(va, (size_t)len, PH_PROT_GPU, PH_MAP_SHARED | 0x10 /*MAP_FIXED*/, fd, 0, &at)") == 1 and v.count("ph_ps4_unmap(") == 1
    assert "sff_swap" not in HDR + POOL and "sf_ps4_map(&held" not in POOL
    print("test_sf_fast: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
