#!/usr/bin/env python3
"""A depth target that holds no depth is refused, and another one of the game is taken.

A game may draw its depth compressed, copy it for its later passes and never expand the first surface. Read as numbers its words are
0xdb6db6db, 0xaaaaaaaa, 0x77777777 ... After a clamp to 0..1 they pass for depth, and a figure before a turning world is drawn twice.
 1. depth_near (the real shader, tools/canvas_equiv): exactly 1 for a cell with such a word, a NaN or an infinity; real depth as before, below 1
 2. canvas_depth_plausible / cv_znoise_step (canvas_live.h, compiled here): noise -1 wherever it lies, real depth 1, cleared depth 0; 30 frames
 3. the real gv.c on the target tables of two real frames whose first choice is such a surface: it stays, handed out flat, until the game's
    readable copy is found; an old record is cured, the next session starts with the copy
 4. nothing lasts: a good target whose memory held something else comes back with a look, a stored copy that is gone does not take the
    vectors with it, a moving resolution does not drop the copy
"""
import ctypes
import json
import pathlib
import re
import subprocess
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "canvas_equiv"), str(HERE.parents[1] / "classic" / "canvas")]
import test_scene_size as T   # noqa: E402

ROOT = T.ROOT
T.OUT = OUT = ROOT / "build" / "tests" / "depth_noise"
WORDS = np.array([0xdb6db6db, 0xaaaaaaaa, 0xb6db6db6, 0xdddddddd, 0xcccccccc, 0x99999999, 0xbbbbbbbb, 0x88888888, 0x92492492, 0x77777777,
                  0x6db6db6d, 0x55555555, 0x6efffe2e, 0x66666666], np.uint32).view(np.float32)
fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what, flush=True)


# ---- 1: depth_near
import cpuir                                    # noqa: E402
import depth as D                               # noqa: E402
import graph as G                               # noqa: E402
from build import place_gmv, place_pc           # noqa: E402
from emit import BUFFER_BASE, IR                # noqa: E402
from equiv import linker                        # noqa: E402

plan = (ROOT / "classic" / "source" / "canvas_plan.h").read_text()
P = {k: int(v) for k, v in re.findall(r"#define (CV_\w+) (\d+)u", plan)}
buffers, steps = G.make_graph((64, 72, 56, 40, 24), (4, 8, 8, 8, 8), True, True, dict(K=.45, M=.004, NW=(1., 0.), win=1, step=4), True, True)
work = G.allocate(buffers)
gmv = place_gmv(buffers, steps, work)
place_pc(buffers, steps, work, gmv)
buffers["weights"] = G.Buffer("weights", (1, 1, 1024), 2, 0, len(steps), work)
for n in ("depth_a", "depth_b"):
    buffers[n] = G.Buffer(n, (1, 270, 480), 2, 0, len(steps), 0)
names = list(buffers)
ir = IR(buffers, {n: i for i, n in enumerate(names)})
ZIDX = 3248                                     # its V#: the F1q index, one byte per cell, as in the build
D.EMITTERS["depth_near"](ir, dict(next(s for s in steps if s["kind"] == "depth_near"), zflags=P["CV_ZFLAGS"], ztex=P["CV_ZTEX"], gtable=P["CV_GTABLE"], zidx=ZIDX))
(OUT / "ir").mkdir(parents=True, exist_ok=True)
(OUT / "ir" / "depth_near.ll").write_text(ir.finish())
lib = ctypes.CDLL(str(cpuir.build_dll(OUT / "ir", ["depth_near"], OUT / "dll", linker(OUT))))
k32 = ctypes.windll.kernel32
lib.rt_fiber_api(*[ctypes.cast(getattr(k32, n), ctypes.c_void_p) for n in ("ConvertThreadToFiber", "ConvertFiberToThread", "CreateFiber", "SwitchToFiber", "DeleteFiber")])
lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
pool = np.zeros(1 << 20, np.uint8)
ctypes.c_void_p.in_dll(lib, "g_pool").value = pool.ctypes.data
ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = pool.size
tab = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))


def near(z, rev, flat=False):
    tab[:] = 0
    at = (BUFFER_BASE + 16 * names.index("depth_b")) // 4
    tab[at:at + 4] = [0, 0, 480 * 270 * 2, 0x27FAC]
    tab[P["CV_ZFLAGS"] // 4:P["CV_ZFLAGS"] // 4 + 4] = [1, 0, rev, 0]
    cpuir.depth_tsharp(tab, P["CV_ZTEX"], 1)
    if flat:
        tab[P["CV_ZTEX"] // 4 + 3] = 9 << 28 | 0xFA8 | (0 if rev else 1)       # as gv_zfg_target hands it out
    z4 = np.zeros((1080, 1920, 4), np.float32)
    z4[..., 0] = z
    lib.rt_set_texture(1, z4.ctypes.data, 1920, 1080, 1920, 1)
    assert lib.rt_run(ctypes.cast(lib.k_depth_near, ctypes.c_void_p), 2025, 1, 1) == 0 and ctypes.c_uint64.in_dll(lib, "g_oob").value == 0
    return pool[:480 * 270 * 2].view("<f2").reshape(270, 480).copy()


rng = np.random.default_rng(5)
y, x = np.mgrid[0:1080, 0:1920]
real = np.where(np.hypot(x - 960, y - 700) < 260, .044 + x * 1e-6, .0013 + y * 1e-6).astype(np.float32)
real[:200] = 0
four = lambda z: np.stack([z[1::4, 1::4], z[1::4, 3::4], z[3::4, 1::4], z[3::4, 3::4]])
for rev in (1, 0):
    z = real if rev else 1 - real
    want = four(z).max(0) if rev else 1 - four(z).min(0)
    got = near(z, rev)
    check(np.abs(got - want).max() < 3e-5 and got.max() < 1, f"depth_near, {'reversed' if rev else 'normal'} Z: real depth as it is, never 1")
bad = real.copy()
hit = rng.random((270, 480)) < .1
for v in (*WORDS, np.nan, np.inf, -np.inf):
    c = np.argwhere(hit)[rng.integers(hit.sum())]
    bad[c[0] * 4 + 3, c[1] * 4 + 1] = v
marks = (four(bad) != four(real)).any(0)
got = near(bad, 1)
check(((got == 1) == marks).all() and marks.sum() >= 14, f"one word of noise, a NaN or an infinity among the 4 texels: marked, and nothing else ({marks.sum()} cells)")
one = np.ones((1080, 1920), np.float32)
check(near(one, 1).max() < 1 and near(one * 0, 0).max() < 1, "a real depth of exactly 1 is not the mark")

check((near(bad, 1, True) == 0).all() and (near(bad, 0, True) == 0).all(), "a flat T# (DST_SEL_X a constant): the far plane, whatever the words are")

# ---- 2: the check of the canvas
src = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8")


def cut(sig):
    i = src.index(sig)
    return src[i:src.index("\n}\n", i) + 3]


(OUT / "c.c").write_text("""#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define cv_np_fresh(p, n) ((void)(p))
""" + "\n".join(re.findall(r"#define CV_Z_(?:BAD_NEW|NOISE_MIN|PROVEN|STALE|FRESH) [^\n]*", src)) + "\n" + cut("static float cv_half(") + cut("static int canvas_depth_plausible(")
                        + cut("static int cv_znoise_step(") + """
static uint32_t cv_zgood_gen, cv_zbad_gen = 0xffffffffu, cv_zbad, cv_zstale, cv_zfresh, cv_zstale_gen = 0xffffffffu;
static uint32_t cv_zpend_read, cv_zpend_slot, cv_zpend_gen = 2u, cv_zok_seq, cv_zok_gen, cv_zn_bad, cv_pending_seq;
static int cv_zpend_flat, n_noise, n_good, n_stale, n_drop, n_look, look_says;
#define CV_DEPTH_A_OFFSET 1u
#define CV_DEPTH_B_OFFSET 2u
#define CV_DEPTH_OTHER(slot) ((slot) == CV_DEPTH_B_OFFSET ? CV_DEPTH_A_OFFSET : CV_DEPTH_B_OFFSET)
static uint8_t *g_zb[3];      // by slot
#define GV_HAS_ZNOISE 1
#define GV_HAS_ZSTALE 1
#define cv_ptr(x) (g_zb[x])
#define lg(...) ((void)0)
static void gv_zfg_noise(uint32_t g) { n_noise++; }
static void gv_zfg_looked(uint32_t g, int d) { n_look++; look_says = d; }
static void gv_zfg_good(void) { n_good++; }
static void gv_zfg_stale(uint32_t g, int on) { n_stale++; }
static void gv_zfg_invalid(uint32_t g) { n_drop++; }
""" + cut("static uint32_t cv_zcheck(") + cut("static int cv_zstale_step(") + "static void harvest(void)\n{\n"
                        + src[src.index("    if (cv_zpend_read) {\n        int zpl"):src.index("\n    }\n", src.index("    if (cv_zpend_read) {\n        int zpl")) + 7] + "}\n" + r"""
// one canvas frame with this depth in its buffer, and in the other one what a look wrote: 1 = the next frame may use the first
static int shown(const uint16_t *z, int flat, const uint16_t *look)
{
    cv_zpend_slot = 1u + (cv_pending_seq & 1u);
    g_zb[cv_zpend_slot] = (uint8_t *)z; g_zb[3u - cv_zpend_slot] = (uint8_t *)look; cv_zpend_read = 1u; cv_zpend_flat = flat; cv_pending_seq++;
    harvest();
    return cv_zok_seq == cv_pending_seq;
}
int main(int argc, char **argv)
{
    static uint16_t z[270 * 480];
    for (int k = 1; k < argc; k++) {
        FILE *f = fopen(argv[k], "rb"); fread(z, 2, 270 * 480, f); fclose(f);
        int n[3] = { 0 }, at = 0;
        for (int i = 1; i <= 120; i++) { int p = canvas_depth_plausible((const uint8_t *)z); n[p + 1]++; if (cv_znoise_step(p, 2u * k) && !at) at = i; }
        printf("%d %d %d %d\n", n[0], n[1], n[2], at);
    }
    // a run is over with one plausible frame and with one of cleared depth, another target starts at 0
    int r = 0; for (int i = 0; i < 29; i++) r |= cv_znoise_step(-1, 900u);
    r |= cv_znoise_step(1, 900u); for (int i = 0; i < 29; i++) r |= cv_znoise_step(-1, 900u);
    r |= cv_znoise_step(0, 900u); int s = cv_znoise_step(-1, 900u); for (int i = 0; i < 29; i++) r |= cv_znoise_step(-1, 902u);
    printf("%d %d\n", r, s);
    // the harvest of the canvas: real depth of file 3, noise of file 0
    static uint16_t good[270 * 480], bad[270 * 480], flat[270 * 480];
    FILE *f = fopen(argv[1], "rb"); fread(bad, 2, 270 * 480, f); fclose(f); f = fopen(argv[4], "rb"); fread(good, 2, 270 * 480, f); fclose(f);
    int bad_used = 0, flat_used = 0, ok = 0;
    for (int i = 0; i < 40; i++) ok += shown(good, 0, bad);
    for (int i = 0; i < 300; i++) bad_used += shown(bad, 0, good);   // gv answers late: nothing is dropped, no frame uses it
    int asked = n_noise, g0 = n_good;
    for (int i = 0; i < 200; i++) flat_used += shown(flat, 1, bad);  // one value everywhere is a depth here, and proves nothing
    int l0 = shown(flat, 2, bad), s0 = look_says, l1 = shown(flat, 2, good), s1 = look_says;
    int proof = n_good - g0;
    cv_zpend_gen = 4u; for (int i = 0; i < 100; i++) bad_used += shown(bad, 0, good);      // a target of this moment: not dropped either
    for (int i = 0; i < 200; i++) shown(flat, 1, bad);
    printf("%d %d %d %d %d %d %d %d | %d %d %d %d %d\n", ok, bad_used, asked, flat_used, proof, (int)cv_zgood_gen, n_drop, n_stale, l0, s0, l1, s1, n_look);
    return 0;
}
""", encoding="utf-8")


def cells(share, area=None):
    z = near(real, 1).copy()
    m = rng.random((270, 480)) < share
    if area:
        k = np.zeros_like(m)
        k[area] = True
        m &= k
    z[m] = 1
    return z


CASES = [("noise on 84 % of the cells", cells(.84), -1), ("a compressed right two thirds", cells(1., np.s_[:, 160:]), -1), ("noise on 21 %", cells(.21), 1),
         ("real depth", cells(0), 1), ("4 % of stale cells", cells(.04), 1), ("cleared depth", np.zeros((270, 480), np.float16), 0)]
for i, c in enumerate(CASES):
    c[1].astype("<f2").tofile(OUT / f"z{i}.bin")
_, cc, lli = T.SM.find_toolchain()
subprocess.run([cc, "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", str(OUT / "c.c"), "-o", str(OUT / "c.bc")], check=True)
said = subprocess.run([lli, "--dlopen=msvcrt.dll", str(OUT / "c.bc"), *[str(OUT / f"z{i}.bin") for i in range(len(CASES))]], capture_output=True,
                      text=True, check=True).stdout.splitlines()
check(said.pop() == "40 0 10 200 0 0 0 0 | 1 0 1 1 2",
      "the canvas: noise is never used and drops nothing; flat depth is used, in the frame of a look too, and proves nothing; the answer of a look goes to gv")
build = src[src.index("zflat = gv_zfg_flat();"):]
check(re.search(r"z1080 &&\s*!zflat\)", build) and "(!z1080 || zflat) ego_why" in build and "zflat == 2) zuse" not in build,
      "no camera vectors (cam_mv, egomo) from a flat depth, the net does not pause for a look")
for (what, _, want), l in zip(CASES, said):
    n = [int(v) for v in l.split()]
    if want == -1:
        check(n[0] >= 110 and 0 < n[3] <= 40, f"{what}: no depth in {n[0]} of 120 frames, refused at frame {n[3]}")
    else:
        check(n[want + 1] == 120 and not n[3], f"{what}: {n[want + 1]} of 120 frames as before, never refused")
check(said[-1] == "0 0", "the run of 30: ended by one plausible frame or one of cleared depth, counted per target")

# ---- the look: the table canvas_look writes, given to the real depth_near; the words are noise
main_c = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
(OUT / "l.c").write_text("""#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define PKT3(op, n, c) (0xC0000000u | (uint32_t)(n) << 16 | (op) << 8)
#define CV_DCB_END 0x6E00u
""" + "".join(f"#define {k} {v}u\n" for k, v in P.items() if k in ("CV_BUFFER_BASE", "CV_DEPTH_A_INDEX", "CV_DEPTH_B_INDEX", "CV_ZFLAGS", "CV_ZTEX", "CV_GTABLE",
                                                                  "CV_DEPTH_BYTES")) + """
#define CV_DEPTH_A_OFFSET 0u
#define CV_DEPTH_B_OFFSET CV_DEPTH_BYTES
#define CV_DEPTH_OTHER(slot) ((slot) == CV_DEPTH_B_OFFSET ? CV_DEPTH_A_OFFSET : CV_DEPTH_B_OFFSET)
#define CV_COUNT 2u
static const struct { const char *name; uint32_t gx, gy, offset, r1, r2; } cv_pass[2] = { { "x", 1, 1, 0, 0, 0 }, { "depth_near", 2025, 1, 0x100, 7, 8 } };
static uint64_t cv_addr(uint32_t o) { return o; }
static void make_v(uint32_t *v, uint64_t a, uint32_t n) { v[0] = (uint32_t)a; v[1] = 0; v[2] = n; v[3] = 0x27FAC; }
""" + main_c[main_c.index("#define PASS_BARRIER()"):main_c.index("*p++ = (r1); *p++ = (r2); } while (0)")] + "*p++ = (r1); *p++ = (r2); } while (0)\n"
                        + src[src.index("#define CV_LOOK_TAB"):src.index("static uint32_t *canvas_look(")] + cut("static uint32_t *canvas_look(") + r"""
int main(int argc, char **argv)
{
    static _Alignas(256) uint32_t page[0x2000], dcb[256];
    uint32_t slot = argv[1][0] == 'b' ? CV_DEPTH_B_OFFSET : CV_DEPTH_A_OFFSET;
    FILE *f = fopen(argv[2], "rb"); fread(page, 4, 1024, f); fclose(f);
    uint32_t n = (uint32_t)(canvas_look(dcb, (uint8_t *)page, page, slot, 0) - dcb);
    uint64_t base = dcb[2] | (uint64_t)dcb[3] << 32, back = dcb[n - 2] | (uint64_t)dcb[n - 1] << 32;
    printf("%d %d %d %d", dcb[1] == 0x240 && base + CV_LOOK_AT == (uint64_t)(uintptr_t)page + CV_LOOK_TAB, back == (uint64_t)(uintptr_t)page, (int)CV_LOOK_AT, (int)CV_LOOK_BYTES);
    for (uint32_t i = 0; i < CV_LOOK_BYTES / 4u; i++) printf(" %u", page[(CV_LOOK_TAB) / 4u + i]);
    return 0;
}
""", encoding="utf-8")
subprocess.run([cc, "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", str(OUT / "l.c"), "-o", str(OUT / "l.bc")], check=True)
for name, mine, other in (("a", 0, 480 * 270 * 2), ("b", 480 * 270 * 2, 0)):         # the slot of this frame's depth, the other one
    ref = near(bad, 1)                                    # what depth_near makes of the words
    z4 = np.zeros((1080, 1920, 4), np.float32)
    z4[..., 0] = bad
    lib.rt_set_texture(1, z4.ctypes.data, 1920, 1080, 1920, 1)
    tab[:] = 0
    for n, o in (("depth_b", mine), ("depth_a", other)):
        at = (BUFFER_BASE + 16 * names.index(n)) // 4
        tab[at:at + 4] = [o, 0, 480 * 270 * 2, 0x27FAC]
    tab[P["CV_ZFLAGS"] // 4:P["CV_ZFLAGS"] // 4 + 4] = [1, 1, 1, 0]
    cpuir.depth_tsharp(tab, P["CV_ZTEX"], 1)
    tab[P["CV_ZTEX"] // 4 + 3] = 9 << 28 | 0xFA8
    tab[P["CV_GTABLE"] // 4] = 1
    zidx = [480 * 270 * 4, 0, 480 * 270, 0x27FAC]
    tab[ZIDX // 4:ZIDX // 4 + 4] = zidx
    pool[:] = 0x55
    assert lib.rt_run(ctypes.cast(lib.k_depth_near, ctypes.c_void_p), 2025, 1, 1) == 0
    flat = pool[mine:mine + 480 * 270 * 2].view("<f2").copy()
    tab.tofile(OUT / "tab.bin")
    v = [int(x) for x in subprocess.run([lli, "--dlopen=msvcrt.dll", str(OUT / "l.bc"), name, str(OUT / "tab.bin")], capture_output=True, text=True, check=True).stdout.split()]
    tab[:] = 0xFFFFFFFF                                   # outside of the window there is nothing for the shader
    tab[v[2] // 4:(v[2] + v[3]) // 4] = v[4:]
    tab[ZIDX // 4:ZIDX // 4 + 4] = zidx                   # it would find this one
    ran = (pool[480 * 270 * 4:480 * 270 * 5] != 0x55).any()    # the picture did write its index
    pool[480 * 270 * 4:] = 0x55
    keep = pool.copy()
    assert lib.rt_run(ctypes.cast(lib.k_depth_near, ctypes.c_void_p), 2025, 1, 1) == 0
    look = pool[other:other + 480 * 270 * 2].view("<f2").reshape(270, 480)
    rest = np.ones(pool.size, bool)
    rest[other:other + 480 * 270 * 2] = False
    check(v[0] and v[1] and ran and (flat == 0).all() and np.array_equal(look, ref) and (look == 1).any() and np.array_equal(pool[rest], keep[rest]),
          f"a look, this frame's depth in slot {name}: the picture has the flat depth, the pass of the look the real words, in the other slot and nowhere else")

# ---- 3, 4: gv.c
body = T.MAIN[T.MAIN.index("#define GMAIN GV_DIR"):T.MAIN.index("static void bads(void)")] + r"""
#define K "k-same-1920x1080"
#define A 0x08f4310000ull   // drawn, its words are noise
#define B 0x0933e90000ull   // the copy the game reads
static int has(const char *t) { const char *f = fs_get(GMAIN); return f && strstr(f, t) != NULL; }
static const char *hex(uint64_t a) { static char b[4][16]; static int n; char *o = b[n = (n + 1) & 3]; snprintf(o, 16, "%010llx", (unsigned long long)a); return o; }
static void record(uint64_t z, uint64_t not_a, int tile)
{
    char r[256], q[32] = "";
    if (not_a) snprintf(q, sizeof(q), " not %s", hex(not_a));
    snprintf(r, sizeof(r), "gvcache 2\ntitle CUSA00001\nver 01.00\nfails 0\nz %s fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1152 tile %d zrev 1%s\n", hex(z), tile, q);
    start("CUSA00001\n"); fs_set(GMAIN, r); restart("CUSA00001\n"); idle();
}
// one canvas frame: -1 no depth target (no vectors), 0 the words, 1 flat, 2 flat and a look
static int frame(void)
{
    uint32_t t[8], bytes, gen; uint64_t a; int rev;
    if (!gv_zfg_target(t, &a, &bytes, &rev, &gen)) return -1;
    ASSERT((t[3] & 7u) == (gv_zfg_flat() ? (rev ? 0u : 1u) : 4u) && (t[3] >> 3) == ((5u | 6u << 3 | 7u << 6) | (Z.d.tile << 17) | (9u << 25)));
    return gv_zfg_flat();
}
// frames until the look comes; depth: what the look sees
static int until_look(int depth) { for (int i = 1; i < 2000; i++) if (frame() == 2) { gv_zfg_looked(Z.gen, depth); return i; } return 0; }
// the frame of table t; keep: this depth and no other; size of A and B
static int g_normal;   // the game draws with normal Z
static void scan(const char *t, uint64_t keep, uint32_t w, uint32_t h)
{
    const tab_t *q = tab(t);
    frame_new(q->draws, q->disp);
    for (uint32_t k = 0; k < q->n; k++) {
        row_t r = q->r[k];
        if (keep && r.depth && r.base != keep) continue;
        if (w && (r.base == A || r.base == B)) { r.w = (uint16_t)w; r.h = (uint16_t)h; }
        one_row(&r, q->draws + q->disp);
        pm4_rt_t *z = &g_scan.rt[g_scan.nrt - 1u];
        if (g_normal && r.base == A) { z->zfunc[3] = z->zfunc[6]; z->zfunc[6] = 0u; }
    }
    scan_done();
}

static void title(const char *t, uint64_t bad, uint64_t good, int tile)
{
    record(bad, 0, tile);
    ASSERT(Z.ok && Z.seeded && Z.addr == bad && frame() == 0);
    goods(); goods();
    uint32_t g = Z.gen;
    gv_zfg_noise(Z.gen);
    ASSERT(Z.ok && Z.addr == bad && Z.gen == g && frame() == 1 && log_seen("its words are no depth") && has(hex(bad)));   // nothing dropped
    feed(t); ASSERT(Z.addr == bad && frame() == 2); gv_zfg_looked(Z.gen, 0);      // a copy is there: look, then a second scan
    ASSERT(frame() == 1);
    feed(t); ASSERT(Z.ok && Z.addr == good && frame() == 0);
    for (int i = 0; i < 6; i++) { feed(t); ASSERT(Z.addr == good && frame() == 0); }
    goods();
    char line[24]; snprintf(line, sizeof(line), "not %s", hex(bad));
    ASSERT(has(hex(good)) && has(line) && Z.zrev == 1);
    for (int i = 0; i < 12; i++) { scan(t, bad, 0, 0); ASSERT(Z.ok && (Z.addr == good ? frame() == 0 : frame() > 0)); }   // the copy is not in the frame: flat, no gap
    feed(t); if (frame() == 2) gv_zfg_looked(Z.gen, 0);
    feed(t); ASSERT(Z.addr == good && frame() == 0);
    restart("CUSA00001\n"); idle();
    ASSERT(Z.ok && Z.seeded && Z.addr == good && frame() == 0);
    for (int i = 0; i < 6; i++) { feed(t); ASSERT(Z.addr == good && frame() == 0); }
    printf("ok   %s: %s flat at once, %s taken after a look and a second scan, stored, first in the next session\n", t, hex(bad), hex(good));
}
int main(int argc, char **argv)
{
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    title(K, A, B, 0);
    title("i-same-1920x1080", 0x0843970000ull, 0x08430f0000ull, 2);

    // a good target whose memory held something else (loading, a film, a menu): back with the first look, the copy is not taken
    record(A, 0, 0); goods(); goods(); ASSERT(ZP.ok);
    gv_zfg_noise(Z.gen); ASSERT(frame() == 1);
    int n = until_look(0) + 1, m = until_look(0);                  // still the menu
    ASSERT(n == 60 && m == 120);
    feed(K); ASSERT(Z.addr == A && frame() == 2);
    uint32_t g = Z.gen;
    gv_zfg_looked(Z.gen, 1); ASSERT(Z.ok && Z.addr == A && Z.gen == g + 2u && frame() == 0);
    for (int i = 0; i < 4; i++) { feed(K); ASSERT(Z.addr == A && frame() == 0); }
    goods(); ASSERT(has(hex(A)) && !has("not "));
    gv_zfg_noise(Z.gen); for (int i = 0; i < 20; i++) ASSERT(until_look(0) <= 120);    // a long menu: the way back never gets longer
    ASSERT(until_look(1) == 120 && frame() == 0);
    record(A, 0, 0); ASSERT(!ZP.ok); gv_zfg_noise(Z.gen);        // never seen with depth: rarer looks, but they do not end
    for (int i = 0; i < 20; i++) n = until_look(0);
    ASSERT(n == 960 && until_look(1) == 960 && frame() == 0);
    printf("ok   a good target after a film or a menu: a look every 120 frames, its words again with the first that finds depth (never proven: every 960)\n");

    // the record names a copy that is gone (its memory too, or only out of the frames), and A as the one without depth
    record(0x2043970000ull, A, 0); ASSERT(Z.seeded && frame() == -1);
    g_now += 100000u; gv_io_tick(); ASSERT(!Z.ok);
    scan(K, A, 0, 0); ASSERT(Z.ok && Z.addr == A && frame() == 1);
    ASSERT(until_look(1) && frame() == 0 && Z.addr == A);
    record(0x0944440000ull, A, 0); ASSERT(Z.seeded && frame() == 0);
    scan(K, A, 0, 0); scan(K, A, 0, 0); ASSERT(Z.ok && Z.addr == A && frame() == 1);
    printf("ok   the stored copy is gone: the drawn target at the first scan, flat, and its words when a look finds depth\n");

    // no copy of the size of the scene: flat, the vectors never lose their target; a half-size one is not taken
    start("CUSA00001\n"); feed(K); ASSERT(Z.addr == A); gv_zfg_noise(Z.gen);
    for (int i = 0; i < 12; i++) {
        const tab_t *q = tab(K);
        frame_new(q->draws, q->disp);
        for (uint32_t k = 0; k < q->n; k++) { row_t r = q->r[k]; if (r.base == B) { r.w = 1600; r.h = 900; } one_row(&r, q->draws + q->disp); }
        scan_done(); ASSERT(Z.ok && Z.addr == A && frame() == 1);
    }
    idle(); for (int i = 0; i < 45; i++) gv_mvfg_good();             // as the canvas does it: the vectors are checked, a flat depth proves nothing
    for (int i = 0; i < 4; i++) idle();
    ASSERT(!has(hex(A)) && !ZP.ok && log_seen("VERDICT") && gv_search_locked());
    printf("ok   no copy of the same size: flat, the target stays; never proven, and the search ends all the same\n");

    // a moving resolution on the copy: resized in place like a drawn target, never dropped
    for (g_normal = 0; g_normal < 2; g_normal++) {
    memset(ZR, 0, sizeof(ZR)); start("CUSA00001\n"); scan(K, 0, 0, 0); gv_zfg_noise(Z.gen); scan(K, 0, 0, 0); gv_zfg_looked(Z.gen, 0); scan(K, 0, 0, 0);
    ASSERT(Z.addr == B && Z.zrev == !g_normal);
    g = Z.gen;
    for (int i = 0; i < 6; i++) {
        uint32_t w = i & 1 ? 1920u : 1600u, h = i & 1 ? 1080u : 900u;
        for (int k = 0; k < 3; k++) { scan(K, 0, w, h); ASSERT(Z.ok && Z.addr == B && Z.gen == g && frame() == 0); }
        ASSERT(Z.w == w && Z.h == h);
    }
    }
    printf("ok   a moving resolution, reversed and normal Z: 6 steps in place, nothing dropped\n");
    printf("gv.c done\n");
    return 0;
}
"""
frames = json.loads(T.FRAMES.read_text(encoding="utf-8"))
for f in frames:                                # into the memory the host knows
    for row in f["rt"]:
        row[0] -= 0x1800000000 if row[0] >= 0x2000000000 else 0
out = T.driver(ROOT, "main", T.c_frames(frames) + T.FEED + body)
print(out.strip())
check("gv.c done" in out, "gv.c on real target tables")
print("FAILED" if fails else "all ok", fails)
sys.exit(bool(fails))
