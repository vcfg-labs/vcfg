#!/usr/bin/env python3
"""gvfit: the units of an unconfirmed gv_wide velocity target from a regression on the canvas check cells
(classic/source/gvfit.c, REPORT_GVCAL.txt). Runs on the host (clang -> lli, like test_gv_walk).

A. gvfit.c against its Python reference (tools/gvcal_offline/gvfit_ref.py) on the same synthetic gmv_stats frames
   (pan + zoom camera, 15 % wrong own-flow cells, per-frame TAA jitter, every 5th frame still): each convention of the
   walk (FLOAT px / uv / -px / -uv / -ndc / +ndc, SNORM -uv, UNORM u-uv), render-scale px (px*2) and one convention
   outside the list (NDC with y down -> 'fit', the fitted numbers); the same decision on the same frame, the numbers
   within 1e-3. No decision on still / fade frames, on a raw value that is noise, constant, or the image itself.
   Exclusion: an excluded decode is not proposed again (px excluded -> nothing; +ndc excluded on NDC y-down -> 'fit').
B. gvfit_order / gvfit_same: the fitted decode at the current index, the rest in their order without its twin.
C. gv.c glue (GV_FIT 1, the test_gv_walk / test_gvcache harness): a writer-unknown FLOAT target starts the walk at
   decode 1/6 'px'; the shadow frames (raw = -uv) go through gv_mvfg_fit -> gvf_tick; the fit switches to '-uv' at
   index 0 (a new target generation, not counted as a failure, '-uv' moved: still 6 decodes), log + gvw note; a later failure of '-uv'
   moves to 'px' (the old current, index 1) and the fit never names '-uv' again; frames of another generation are
   dropped; a fit that names the current decode changes nothing; a seeded target is not fitted; without gv_wide the
   box stays empty.
D. static: the canvas hook, gmv_stats layout (gmv.py / canvas_plan.h / gvfit.h), drop limit, GV_FIT on in the plugin.
"""
import importlib.util
import json
import pathlib
import re
import subprocess
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(cfg["llvm_bin"])
OUT = ROOT / "build" / "tests" / "gvfit"
sys.path.insert(0, str(ROOT / "tools" / "gvcal_offline"))
import gvfit_ref as G  # noqa: E402

W, H = 1920.0, 1080.0


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run_c(name: str, code: str, args=()) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    src.write_text(code, encoding="utf-8")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w",
                    "-I", str(SRC), "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc), *args], capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout[-4000:], r.stderr[-2000:])
    return r.stdout


# ---------------------------------------------------------------- A: synthetic frames
CX = (7 + 59 * np.arange(8)) * 4 + 2 - W / 2
CY = (5 + 33 * np.arange(8)) * 4 + 2 - H / 2
PX, PY = np.meshgrid(CX, CY)
PX, PY = PX.ravel(), PY.ravel()


def frames(conv: str, n: int, seed: int, kind: str = "real", ymove: float = 9.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.zeros((n, 64, 12), np.float32)
    for t in range(n):
        pan = np.array([25 * np.sin(.21 * t + .5) + 3, ymove * np.sin(.13 * t + 1.1)])
        z = .01 * np.sin(.17 * t)
        true = np.stack([pan[0] + z * PX, pan[1] + z * PY], 1)
        own = true + rng.normal(0, .3, true.shape)
        bad = rng.random(64) < .15
        own[bad] = rng.uniform(-30, 30, (int(bad.sum()), 2))
        m = true + rng.uniform(-.5, .5, 2)                     # TAA jitter: one offset per frame
        raw = {
            "px": m, "uv": m / [W, H], "-px": -m, "-uv": -m / [W, H], "-ndc": -2 * m / [W, H],
            "+ndc": m * [2 / W, -2 / H], "px*2": m / 2, "fit": m * [2 / W, 2 / H],
            "u-uv": np.round(np.clip((m / [W, H] + 1) / 2, 0, 1) * 65535) / 65535,
            "snorm-uv": np.round(np.clip(-m / [W, H], -1, 1) * 32767) / 32767,
            "noise": rng.normal(0, .01, (64, 2)), "const": np.full((64, 2), .25),
            "image": np.stack([np.sin(PX * .01 + t), np.cos(PY * .013 - t)], 1),
        }[conv]
        e0 = np.full(64, .1)
        eown = np.full(64, .02)
        if kind == "fade":
            eown = e0.copy()
        if kind == "still" or t % 5 == 4:
            e0 = np.full(64, .005)
        out[t, :, 1] = e0
        out[t, :, 4:6] = own
        out[t, :, 6:8] = raw
        out[t, :, 8] = eown
    return out


A_MAIN = r"""
#include <stdint.h>
#include <stddef.h>
extern int printf(const char *, ...);
extern void *fopen(const char *, const char *);
extern size_t fread(void *, size_t, size_t, void *);
extern int fclose(void *);
extern int atoi(const char *);
extern void exit(int);
#include "gvwide.c"
#include "gvfit.c"
static float st[GVF_STATS_FLOATS], rd[64 * 12];
int main(int argc, char **argv)
{
    /* argv: file, frames, num, exclude-name (or -), reinit-after-exclusion flag */
    void *fp = fopen(argv[1], "rb");
    int n = atoi(argv[2]);
    static gvfit_t f;
    gvfit_init(&f, (uint32_t)atoi(argv[3]), 1920u, 1080u);
    printf("nh %d\n", f.nh);
    for (int t = 0; t < n; t++) {
        if (fread(rd, sizeof(float), 64 * 12, fp) != 64 * 12) { printf("short\n"); exit(2); }
        for (int k = 0; k < GVF_STATS_FLOATS; k++) st[k] = 0.f;
        for (int j = 0; j < 64; j++) {
            for (int c = 0; c < 4; c++) { st[4 * j + c] = rd[12 * j + c]; st[GVF_B1 + 4 * j + c] = rd[12 * j + 4 + c]; st[GVF_B2 + 4 * j + c] = rd[12 * j + 8 + c]; }
        }
        gvw_dec_t d;
        if (gvfit_add(&f, st, &d)) {
            printf("DEC %d %s %.6g %.6g %.6g %.6g inf %u\n", t, d.name, d.ax, d.ay, d.bx, d.by, f.inf);
            if (argv[4][0] != '-' && !strcmp(d.name, argv[4])) { gvfit_exclude(&f, &d); printf("EXCL %s\n", d.name); }
        }
    }
    fclose(fp);
    printf("END inf %u a %.6g %.6g r2 %.4f %.4f\n", f.inf, f.a[0], f.a[1], f.r2[0], f.r2[1]);
    return 0;
}
"""


def ref_run(fr: np.ndarray, num: int, excl: str = "-"):
    g = G.GvFit(num)
    dec = []
    for t in range(len(fr)):
        d = g.add(fr[t].astype(np.float64))
        if d is not None:
            dec.append((t, d))
            if excl != "-" and d[0] == excl:
                g.excluded.add(d[0]); g.decided = None; g.last = None; g.stable = 0
    return dec


def c_run(fr: np.ndarray, num: int, excl: str = "-"):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "frames.bin"
    fr.astype(np.float32).tofile(p)
    out = run_c("gvfit_unit", A_MAIN, [str(p), str(len(fr)), str(num), excl])
    dec = []
    for m in re.finditer(r"^DEC (\d+) (\S+) (\S+) (\S+) (\S+) (\S+)", out, re.M):
        dec.append((int(m.group(1)), (m.group(2), *map(float, m.group(3, 4, 5, 6)))))
    return dec, out


def same_dec(c, p):
    assert len(c) == len(p), (c, p)
    for (tc, dc), (tp, dp) in zip(c, p):
        assert tc == tp and dc[0] == dp[0], (c, p)
        for x, y in zip(dc[1:], dp[1:]):
            assert abs(x - y) <= 1e-3 * max(abs(x), abs(y), 1.0), (dc, dp)


def part_a() -> None:
    cases = [("px", 7, "px"), ("uv", 7, "uv"), ("-px", 7, "-px"), ("-uv", 7, "-uv"), ("-ndc", 7, "-ndc"),
             ("+ndc", 7, "+ndc"), ("px*2", 7, "px*2"), ("fit", 7, "fit"), ("u-uv", 0, "u-uv"), ("snorm-uv", 1, "-uv")]
    lines = []
    for k, (conv, num, want) in enumerate(cases):
        fr = frames(conv, 160, 10 + k)
        # NDC with y down: x alone names '+ndc' while y is not determined; the canvas would fail it (excluded here)
        excl = "+ndc" if conv == "fit" else "-"
        c, out = c_run(fr, num, excl)
        p = ref_run(fr, num, excl)
        same_dec(c, p)
        assert c and c[-1][1][0] == want and len(c) <= 2, (conv, c, out[-400:])
        if conv == "fit":
            d = c[-1][1]
            assert abs(d[1] - 960) < 50 and abs(d[2] - 540) < 30 and abs(d[3]) < 1 and abs(d[4]) < 1, d
        lines.append(" -> ".join(f"{d[1][0]}@{d[0]}" for d in c) + f" ({conv})")
    # no decision: still / fade frames, raw = noise / constant / the image
    for conv, kind in (("-uv", "still"), ("-uv", "fade"), ("noise", "real"), ("const", "real"), ("image", "real")):
        fr = frames(conv, 200, 3, kind)
        c, _ = c_run(fr, 7)
        assert not c and not ref_run(fr, 7), (conv, kind, c)
    # exclusion: px excluded -> no other decode fits; NDC y-down with weak y: '+ndc' first (unique x), excluded -> 'fit'
    fr = frames("px", 200, 21)
    c, _ = c_run(fr, 7, "px")
    assert [d[1][0] for d in c] == ["px"], c
    same_dec(c, ref_run(fr, 7, "px"))
    fr = frames("fit", 220, 22, ymove=.6)
    c, out = c_run(fr, 7, "+ndc")
    p = ref_run(fr, 7, "+ndc")
    same_dec(c, p)
    print("A gvfit.c = Python reference; decisions " + ", ".join(lines) +
          "; none on still / fade / noise / constant / image raw; exclusion: px only once, NDC y-down weak y -> " +
          " -> ".join(d[1][0] for d in c))


# ---------------------------------------------------------------- B: order
B_MAIN = r"""
#include <stdint.h>
#include <stddef.h>
extern int printf(const char *, ...);
extern void exit(int);
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#include "gvwide.c"
#include "gvfit.c"
static void names(const gvw_dec_t *h, int n, char *o) { o[0] = 0; for (int i = 0; i < n; i++) { strcat(o, h[i].name); strcat(o, " "); } }
int main(void)
{
    gvw_dec_t h[GVW_MAXH], o[GVW_MAXH + 2], d; char s[200];
    int n = gvw_hyps(0, 5u, 7u, 0u, 1920u, 1080u, h, GVW_MAXH);
    ASSERT(n == 6);
    d = h[3];   /* -uv */
    int k = gvfit_order(h, n, 0, &d, o, GVW_MAXH + 2); names(o, k, s); printf("%s\n", s);
    ASSERT(k == 6 && !strcmp(s, "-uv px uv -px -ndc +ndc "));
    memset(&d, 0, sizeof(d)); d.ax = 960.f; d.ay = 540.f; strcpy(d.name, "fit");
    k = gvfit_order(h, n, 2, &d, o, GVW_MAXH + 2); names(o, k, s); printf("%s\n", s);
    ASSERT(k == 7 && !strcmp(s, "px uv fit -px -uv -ndc +ndc "));
    gvw_dec_t o2[GVW_MAXH + 2];   /* a second insertion on the first list (the per-address jumps of gv.c) */
    int k2 = gvfit_order(o, k, 3, &h[5], o2, GVW_MAXH + 2); names(o2, k2, s); printf("%s\n", s);
    ASSERT(k2 == 7 && !strcmp(s, "px uv fit +ndc -px -uv -ndc "));
    ASSERT(gvfit_same(&h[3], &o[4]) && !gvfit_same(&h[3], &h[1]));
    printf("B ok\n");
    return 0;
}
"""


def part_b() -> None:
    out = run_c("gvfit_order", B_MAIN)

    assert "B ok" in out, out
    print("B gvfit_order: '-uv' at index 0 -> -uv px uv -px -ndc +ndc; 'fit' at index 2 -> px uv fit -px -uv -ndc +ndc; "
          "a second insertion keeps the first")


# ---------------------------------------------------------------- C: gv.c glue
C_MAIN = r"""
static float sst[GVF_STATS_FLOATS];
static uint32_t rs = 12345u;
static float urand(void) { rs ^= rs << 13; rs ^= rs >> 17; rs ^= rs << 5; return (float)(rs >> 8) / 16777216.f; }
/* one shadow frame: camera pan + zoom, raw in the convention conv (0 -uv, 1 px) */
static void mkframe(int t, int conv)
{
    for (int k = 0; k < GVF_STATS_FLOATS; k++) sst[k] = 0.f;
    float sx = 0, cx = 0;
    /* no libm: a small table of pans */
    static const float pan[16][2] = { {20,3},{-14,6},{8,-9},{25,1},{-22,-4},{3,7},{-6,-8},{17,5},{-11,2},{12,-6},{-25,8},{5,-2},{14,9},{-9,-7},{22,-3},{-3,4} };
    float px = pan[t % 16][0], py = pan[t % 16][1], z = .004f * (float)((t % 7) - 3);
    (void)sx; (void)cx;
    float jx = urand() - .5f, jy = urand() - .5f;
    for (int j = 0; j < 64; j++) {
        float X = (float)((7 + 59 * (j % 8)) * 4 + 2) - 960.f, Y = (float)((5 + 33 * (j / 8)) * 4 + 2) - 540.f;
        float fx = px + z * X, fy = py + z * Y;
        float mx = fx + jx, my = fy + jy;
        sst[4 * j + 1] = .1f;
        sst[GVF_B1 + 4 * j + 0] = fx + .6f * (urand() - .5f);
        sst[GVF_B1 + 4 * j + 1] = fy + .6f * (urand() - .5f);
        sst[GVF_B1 + 4 * j + 2] = conv == 0 ? -mx / 1920.f : mx;
        sst[GVF_B1 + 4 * j + 3] = conv == 0 ? -my / 1080.f : my;
        sst[GVF_B2 + 4 * j] = .02f;
    }
}
static void fsession(int wide)
{
    session13323(wide);
    memset(&g_gvf, 0, sizeof(g_gvf)); memset(g_gvf_ord, 0, sizeof(g_gvf_ord)); g_gvf_box.full = 0;
    g_gvf_addr = 0; g_gvf_num = 99u; g_gvf_seen = 0; g_gvf_inf_log = 0;
}
/* the canvas hands frames of the current generation, the IO thread ticks after each */
static int feed(int n, int conv, int t0)
{
    for (int t = 0; t < n; t++) {
        uint32_t tt[8], b, gen; uint64_t a; float sc;
        if (gv_mvfg_target(tt, &a, &b, &gen, &sc) != 1) return t;
        mkframe(t0 + t, conv);
        gv_mvfg_fit(sst, gen);
        gvf_tick();
    }
    return n;
}
int main(void)
{
    fs_reset();
    /* C1: writer unknown FLOAT target, the walk starts at 'px'; raw is -uv: the fit jumps to '-uv' */
    fsession(1);
    pm4_rt_t r1[1] = { tso(AX, 7, 1920, 1080, 960) };
    scan_rows(r1, 1);
    ASSERT(V.ok && V.wide && V.hyp == 0 && !strcmp(V.dec.name, "px") && V.nhyp == 6);
    uint32_t gen0 = V.gen, lost0 = V.lost;
    feed(40, 0, 0);
    ASSERT(seen("GVF fit of 1524c80000 (16_16 FLOAT 1920x1080) started"));
    ASSERT(seen("GVF 1524c80000 decided: frames"));
    ASSERT(seen("GVF 1524c80000: the fit names decode '-uv' (flow x = -1920 * raw + 0, y = -1080 * raw + 0): it goes to "
                "the canvas check now, before decode 1/6 'px'"));
    ASSERT(V.ok && V.wide && V.addr == AX && V.hyp == 0 && !strcmp(V.dec.name, "-uv") && V.nhyp == 6 && V.gen != gen0);
    ASSERT(V.lost == lost0 && !g_mvw_next_req);                         /* not a failure of 'px' */
    ASSERT(seen("GVW velocity target cached: 1524c80000") && seen("decode 1/6 '-uv'"));
    { int fitn = 0; for (uint32_t i = g_gvwn.tail; i != g_gvwn.head; i++) fitn += strstr(g_gvwn.line[i % GVW_NOTE_N], "FIT 1524c80000 '-uv'") != 0; ASSERT(fitn == 1); }
    printf("C1 ok\n");
    /* trust is per generation: the new decode needs GV_TRUST_GOOD good checks of its own */
    ASSERT(!gv_mvfg_trusted(V.gen));
    /* C2: the canvas fails '-uv' -> the next decode is 'px' (index 1), the fit never names '-uv' again */
    log_clear();
    gv_mvfg_invalid();
    ASSERT(!V.ok && g_mvw_next_req == AX);
    mvfg_pick();
    ASSERT(V.ok && V.hyp == 1 && !strcmp(V.dec.name, "px") && V.nhyp == 6);
    ASSERT(g_gvf.excl != 0u);
    feed(60, 0, 40);
    ASSERT(!seen("the fit names decode '-uv'") && V.hyp == 1 && !strcmp(V.dec.name, "px"));
    printf("C2 ok\n");
    /* C3: frames of another generation are dropped; a fit naming the current decode changes nothing */
    fsession(1);
    scan_rows(r1, 1);
    mkframe(0, 1);
    gv_mvfg_fit(sst, V.gen + 2u); gvf_tick();
    ASSERT(g_gvf_seen == 0 && !g_gvf_box.full);
    uint32_t g1 = V.gen;
    feed(40, 1, 0);
    ASSERT(seen("GVF 1524c80000: the fit names the current decode 1/6 'px': the canvas check goes on (30 good checks to trust)"));
    ASSERT(V.gen == g1 && V.hyp == 0 && !strcmp(V.dec.name, "px") && V.nhyp == 6);
    printf("C3 ok\n");
    /* C4: without gv_wide the box stays empty; a seeded target is not fitted */
    fsession(0);
    mkframe(0, 0);
    gv_mvfg_fit(sst, 0u);
    ASSERT(!g_gvf_box.full);
    fsession(1);
    scan_rows(r1, 1);
    V.seeded = 1;
    feed(40, 0, 0);
    ASSERT(g_gvf_seen == 0 && !strcmp(V.dec.name, "px"));
    printf("C4 ok\n");
    return 0;
}
"""


def part_c() -> None:
    tgw = load("test_gv_walk")
    body = tgw.glue_body()
    assert '#include "gvwide.c"' in body and tgw.GLUE in body
    body = body.replace('#include "gvwide.c"', '#include "gvwide.c"\n#define GV_FIT 1\n#include "gvfit.c"', 1)
    glue = tgw.GLUE[:tgw.GLUE.index("int main(void)")]
    body = body.replace(tgw.GLUE, glue + C_MAIN)
    out = run_c("gvfit_glue", body)
    for k in ("C1 ok", "C2 ok", "C3 ok", "C4 ok"):
        assert k in out, out[-3000:]
    n = re.search(r"GVF 1524c80000 decided: frames (\d+)", out).group(1)
    print(f"C gv.c glue: fit -> '-uv' at index 0 after {n} shadow frames (new generation, not a failure, the list keeps 6 decodes), "
          "'-uv' failing -> 'px' at index 1, never named again; other generation dropped; agreeing fit keeps the decode; "
          "no gv_wide / seeded: nothing")


# ---------------------------------------------------------------- D: static
def part_d() -> None:
    gv = (SRC / "gv.c").read_text(encoding="utf-8")
    cl = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    gh = (SRC / "gvfit.h").read_text(encoding="utf-8")
    plan = (SRC / "canvas_plan.h").read_text(encoding="utf-8")
    gmv = (ROOT / "classic" / "canvas" / "gmv.py").read_text(encoding="utf-8")
    bld = (ROOT / "classic" / "canvas" / "build.py").read_text(encoding="utf-8")
    assert "#if CV_TRUST && CV_WIDE && defined(GV_HAS_FIT)" in cl
    assert "if (cv_mv_spend && cv_mv_wpend) gv_mvfg_fit((const float *)(g_work + CV_O(GMV_STATS)), cv_mv_wpgen);" in cl
    assert "#define GV_HAS_FIT 1" in (SRC / "gv.h").read_text(encoding="utf-8")
    assert "#if !defined(GV_FIT) && defined(__PS4__)\n#define GV_FIT 1" in gv
    assert "if (g_gvwide_fg && g_scan_state != 2) gvf_tick();" in gv
    assert "return g_gvwide_fg ? 3u + GVW_HMAX : 3u;" in gv
    floats = int(re.search(r"#define GVF_STATS_FLOATS (\d+)u", gh).group(1))
    b1 = int(re.search(r"#define GVF_B1 +(\d+)u", gh).group(1))
    b2 = int(re.search(r"#define GVF_B2 +(\d+)u", gh).group(1))
    assert int(re.search(r"#define CV_GMV_STATS_BYTES (\d+)u", plan).group(1)) == 4 * floats == 3072
    assert "('gmv_stats',64*48)" in bld
    assert f"b1 = k.op('add', base, {b1})" in gmv and f"b2 = k.op('add', base, {b2})" in gmv
    assert "own = [_ldf(k, cf, k.op('add', k.op('shl', i, 2), c)) for c in range(4)]" in gmv
    assert gmv.index("own = [_ldf(") < gmv.index("k.store_vector('corrected_flow', i, [ax, ay, bx, by])")
    print("D static: canvas hook in the shadow of a wide target, gmv_stats 3 x 64 x 4 floats (block 1 at 256, block 2 "
          "at 512), own flow read before gmv_resolve overwrites it, GV_FIT on in the plugin, drop limit + fit decodes")


def main() -> None:
    part_a()
    part_b()
    part_c()
    part_d()
    print("test_gvfit: all parts passed")


if __name__ == "__main__":
    main()
