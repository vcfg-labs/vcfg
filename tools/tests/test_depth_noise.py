#!/usr/bin/env python3
"""A depth target that holds no depth is refused, and another one of the game is taken.

A game may draw its depth compressed, copy it for its later passes and never expand the first surface. Read as numbers its words are
0xdb6db6db, 0xaaaaaaaa, 0x77777777 ... After a clamp to 0..1 they pass for depth, and a figure before a turning world is drawn twice.
 1. depth_near (the real shader, tools/canvas_equiv): exactly 1 for a cell with such a word, a NaN or an infinity; real depth as before, below 1
 2. canvas_depth_plausible / cv_znoise_step (canvas_live.h, compiled here): noise -1 wherever it lies, real depth 1, cleared depth 0; 30 frames
 3. the real gv.c on the target tables of two real frames whose first choice is such a surface: refused, proven or seeded, the clean one is
    found, the gvcache record is rewritten, an old record is cured, the next session starts with the clean one
 4. a title with no other depth (a copy of another size is none) keeps its vectors: the refused one comes back after 3 complete scans, read as one flat depth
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
D.EMITTERS["depth_near"](ir, dict(next(s for s in steps if s["kind"] == "depth_near"), zflags=P["CV_ZFLAGS"], ztex=P["CV_ZTEX"], gtable=P["CV_GTABLE"], zidx=0))
(OUT / "ir").mkdir(parents=True, exist_ok=True)
(OUT / "ir" / "depth_near.ll").write_text(ir.finish())
lib = ctypes.CDLL(str(cpuir.build_dll(OUT / "ir", ["depth_near"], OUT / "dll", linker(OUT))))
k32 = ctypes.windll.kernel32
lib.rt_fiber_api(*[ctypes.cast(getattr(k32, n), ctypes.c_void_p) for n in ("ConvertThreadToFiber", "ConvertFiberToThread", "CreateFiber", "SwitchToFiber", "DeleteFiber")])
lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
pool = np.zeros(1 << 19, np.uint8)
ctypes.c_void_p.in_dll(lib, "g_pool").value = pool.ctypes.data
ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = pool.size
tab = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))


def near(z, rev, flat=0):
    tab[:] = 0
    at = (BUFFER_BASE + 16 * names.index("depth_b")) // 4
    tab[at:at + 4] = [0, 0, 480 * 270 * 2, 0x27FAC]
    tab[P["CV_ZFLAGS"] // 4:P["CV_ZFLAGS"] // 4 + 4] = [1, 0, rev, flat]
    cpuir.depth_tsharp(tab, P["CV_ZTEX"], 1)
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

check((near(bad, 1, 1) == .5).all() and (near(bad, 0, 1) == .5).all(), "a target known to hold no depth (zflags.w): one flat depth")

# ---- 2: the check of the canvas
src = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8")


def cut(sig):
    i = src.index(sig)
    return src[i:src.index("\n}\n", i) + 3]


(OUT / "c.c").write_text("""#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define cv_np_fresh(p, n) ((void)(p))
""" + "\n".join(re.findall(r"#define CV_Z_(?:BAD_NEW|NOISE_MIN)[^\n]*", src)) + "\n" + cut("static float cv_half(") + cut("static int canvas_depth_plausible(")
                        + cut("static int cv_znoise_step(") + r"""
int main(int argc, char **argv)
{
    static uint16_t z[270 * 480];
    for (int k = 1; k < argc; k++) {
        FILE *f = fopen(argv[k], "rb"); fread(z, 2, 270 * 480, f); fclose(f);
        int n[3] = { 0 }, at = 0;
        for (int i = 1; i <= 120; i++) { int p = canvas_depth_plausible((const uint8_t *)z); n[p + 1]++; if (cv_znoise_step(p, 2u * k) && !at) at = i; }
        printf("%d %d %d %d\n", n[0], n[1], n[2], at);
    }
    // a run is over with one plausible frame, a frame of cleared depth does not end it, another target starts at 0
    int r = 0; for (int i = 0; i < 29; i++) r |= cv_znoise_step(-1, 900u);
    r |= cv_znoise_step(1, 900u); for (int i = 0; i < 29; i++) r |= cv_znoise_step(-1, 900u);
    r |= cv_znoise_step(0, 900u); int s = cv_znoise_step(-1, 900u); for (int i = 0; i < 29; i++) r |= cv_znoise_step(-1, 902u);
    printf("%d %d\n", r, s); return 0;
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


CASES = [("noise on 84 % of the cells", cells(.84), -1), ("noise on 25 %", cells(.25), -1), ("a compressed right half", cells(1., np.s_[:, 240:]), -1),
         ("real depth", cells(0), 1), ("4 % of stale cells", cells(.04), 1), ("cleared depth", np.zeros((270, 480), np.float16), 0)]
for i, c in enumerate(CASES):
    c[1].astype("<f2").tofile(OUT / f"z{i}.bin")
_, cc, lli = T.SM.find_toolchain()
subprocess.run([cc, "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", str(OUT / "c.c"), "-o", str(OUT / "c.bc")], check=True)
said = subprocess.run([lli, "--dlopen=msvcrt.dll", str(OUT / "c.bc"), *[str(OUT / f"z{i}.bin") for i in range(len(CASES))]], capture_output=True,
                      text=True, check=True).stdout.splitlines()
for (what, _, want), l in zip(CASES, said):
    n = [int(v) for v in l.split()]
    if want == -1:
        check(n[0] >= 110 and 0 < n[3] <= 40, f"{what}: no depth in {n[0]} of 120 frames, refused at frame {n[3]}")
    else:
        check(n[want + 1] == 120 and not n[3], f"{what}: {n[want + 1]} of 120 frames as before, never refused")
check(said[-1] == "0 1", "the run of 30: ended by one plausible frame, not by cleared ones, counted per target")

# ---- 3, 4: gv.c
body = T.MAIN[T.MAIN.index("#define GMAIN GV_DIR"):T.MAIN.index("static void bads(void)")] + r"""
#define REC "gvcache 2\ntitle CUSA00001\nver 01.00\nfails 0\nz %010llx fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1152 tile %d zrev 1\n"
static int has(const char *t) { const char *f = fs_get(GMAIN); return f && strstr(f, t) != NULL; }
static void noise(void) { gv_zfg_noise(Z.gen); g_now += 100000u; gv_io_tick(); }
static void title(const char *t, uint64_t bad, uint64_t good, int tile)
{
    char rec[256], g[16], b[16]; uint32_t w, h;
    snprintf(g, sizeof(g), "%010llx", (unsigned long long)good); snprintf(b, sizeof(b), "%010llx", (unsigned long long)bad);
    // an old record holds the bad one, the canvas found it plausible for a long time
    start("CUSA00001\n");
    snprintf(rec, sizeof(rec), REC, (unsigned long long)bad, tile); fs_set(GMAIN, rec);
    restart("CUSA00001\n"); idle();
    ASSERT(Z.ok && Z.seeded && Z.addr == bad);
    goods(); goods();
    ASSERT(ZP.ok && ZP.addr == bad && has(b));
    noise();
    ASSERT(!Z.ok && !canvas_z(&w, &h) && !ZP.ok && !has(b) && log_seen("refused: its words are no depth"));
    // the search takes the clean one, and the bad one never again, whatever the frames say
    feed(t);
    ASSERT(Z.ok && Z.addr == good && !gv_zfg_noisy() && canvas_z(&w, &h) && w == 1920u && h == 1080u);
    for (int i = 0; i < 6; i++) { feed(t); ASSERT(Z.addr == good); }
    goods();
    char line[24]; snprintf(line, sizeof(line), "not %s", b);
    ASSERT(has(g) && has(line) && !gv_zfg_noisy() && Z.zrev == 1);
    for (int i = 0; i < 12; i++) {                              // nor in frames that do not show the clean one, in a row or not
        const tab_t *q = tab(t);
        frame_new(q->draws, q->disp);
        for (uint32_t k = 0; k < q->n; k++) if (!q->r[k].depth || q->r[k].base == bad) one_row(&q->r[k], q->draws + q->disp);
        scan_done(); ASSERT(!Z.ok || Z.addr != bad);
        if (i == 5) feed(t);
    }
    feed(t); feed(t); ASSERT(Z.ok && Z.addr == good);
    gv_zfg_invalid(Z.gen); g_now += 100000u; gv_io_tick();      // even when the clean one is lost for a while (menu)
    for (int i = 0; i < 6; i++) { feed(t); ASSERT(!Z.ok || Z.addr != bad); }
    // the next session starts with it
    restart("CUSA00001\n"); idle();
    ASSERT(Z.ok && Z.seeded && Z.addr == good && !gv_zfg_noisy());
    for (int i = 0; i < 6; i++) { feed(t); ASSERT(Z.ok && Z.addr == good); }
    // no record at all: the scan prefers the bad one or the clean one; refused at once in the first case
    start("CUSA00001\n");
    feed(t);
    int first = Z.addr == bad;
    if (first) { noise(); feed(t); }
    ASSERT(Z.ok && Z.addr == good);
    printf("ok   %s: %s refused, %s taken and stored; without a record the scan %s\n", t, b, g, first ? "chose the bad one first" : "finds the clean one itself");
}
static void only_one(void)
{
    uint32_t w, h;
    const tab_t *t = tab("k-same-1920x1080");
    start("CUSA00001\n");
    for (int n = 0; n < 5; n++) {
        frame_new(t->draws, t->disp);
        for (uint32_t i = 0; i < t->n; i++) {
            row_t r = t->r[i];
            if (r.base == 0x0933e90000ull) { r.w = 1600; r.h = 900; }   // a copy, but not of this scene's size
            one_row(&r, t->draws + t->disp);
        }
        scan_done();
        if (n == 0) { ASSERT(Z.ok && Z.addr == 0x08f4310000ull && !gv_zfg_noisy()); goods(); noise(); ASSERT(!canvas_z(&w, &h)); }
        else if (n < 3) ASSERT(!canvas_z(&w, &h));
        else { ASSERT(Z.ok && Z.addr == 0x08f4310000ull && gv_zfg_noisy() && canvas_z(&w, &h)); noise(); ASSERT(Z.ok); }
    }
    goods();
    ASSERT(Z.ok && ZP.ok && !has("08f4310000"));                 // proven by its flat frames, but not in the record
    restart("CUSA00001\n"); idle();
    ASSERT(!Z.ok && !gv_zfg_noisy());
    printf("ok   no other depth: the refused one is back after 3 complete scans, for this session only\n");
}
int main(int argc, char **argv)
{
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    title("k-same-1920x1080", 0x08f4310000ull, 0x0933e90000ull, 0);
    title("i-same-1920x1080", 0x0843970000ull, 0x08430f0000ull, 2);
    only_one();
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
