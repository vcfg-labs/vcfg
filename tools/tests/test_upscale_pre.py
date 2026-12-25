#!/usr/bin/env python3
"""UPSCALE SHARED, the word "pre" (classic/shaders/ups4.ll, sixth path, and the guard in pm4scan.c).

The real shader runs on the host (harness of test_upscale_filter.py):
 - it equals its formula: 13 texels, the clamp, red and blue follow green
 - behind the display controller's filter a soft picture comes closer to the frame at full size than without it
The real scanner walks command buffers: only a texture on one of the game's buffers that the frame has not drawn yet is an older
picture, also when the frame comes in two parts.
"""
import pathlib
import re
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
text = (HERE / "test_upscale_filter.py").read_text(encoding="utf-8")
src = text[:text.index("\nhost_build()\n")]
for a, b in (("t.f[22] = c;", "t.f[22] = 2; t.i[28] = 3; t.f[29] = -0.0768f; t.f[30] = -0.0053f; t.f[31] = 0.0174f;"),):
    assert src.count(a) == 1, a
    src = src.replace(a, b)
exec(compile(src, "test_upscale_filter.py", "exec"))
vout = (HERE / "test_upscale_vout.py").read_text(encoding="utf-8")
exec(vout[vout.index("def controller("):vout.index("\n\n\n", vout.index("def controller("))])
OUT = OUT.parent / "upscale_pre"
A, B, C = -0.0768, -0.0053, 0.0174


def formula(img):
    g = img[..., 1:2].astype(np.float64)
    y, x = np.arange(img.shape[0]), np.arange(img.shape[1])
    at = lambda j, i: take(g, y + j, x + i)[..., 0]
    side = [at(j, i) for j, i in ((0, 1), (0, -1), (1, 0), (-1, 0))]
    diag = [at(j, i) for j in (-1, 1) for i in (-1, 1)]
    far = [at(j, i) for j, i in ((0, 2), (0, -2), (2, 0), (-2, 0))]
    new = at(0, 0) * (1 - 4 * (A + B + C)) + A * sum(side) + B * sum(diag) + C * sum(far)
    lo, hi = np.min(side + [at(0, 0)], 0), np.max(side + [at(0, 0)], 0)
    new = np.clip(new, lo - (hi - lo) / 4, hi + (hi - lo) / 4)
    return np.clip(img + (new - at(0, 0))[..., None], 0, 1)


def soft(img, s):
    k = np.exp(-0.5 * (np.arange(-2, 3) / s) ** 2)
    k /= k.sum()
    for ax in (0, 1):
        img = sum(np.take(img, np.clip(np.arange(img.shape[ax]) + d, 0, img.shape[ax] - 1), ax) * k[d + 2] for d in range(-2, 3))
    return np.round(img * 255) / 255


host_build()
full = scene()
low = soft(down(full, 1280, 720), 0.38)
OW, OH = 1280, 720
got = shader(low, 0.8)
e = np.abs(got - formula(low)).max()
check(e < 1e-4, f"shader equals the formula (largest difference {e:.2e})")
flat = np.full((720, 1280, 3), [0.25, 0.5, 0.75])
check(np.abs(shader(flat, 0.8) - flat).max() < 1e-6, "a flat picture stays flat")
OW, OH = 1920, 1080
shown, before = (controller(np.round(p * 255) / 255, -0.01) for p in (got, low))
gain = psnr(shown, full) - psnr(before, full)
check(gain > 0.3, f"behind the display controller: {psnr(shown, full):.2f} dB to the frame at full size, without it {psnr(before, full):.2f}, gain {gain:.2f}")

(OUT / "s.c").write_text(r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "pm4scan.c"
#define P3(op, cnt) (0xC0000000u | (((uint32_t)(cnt) - 1u) << 16) | ((uint32_t)(op) << 8))
static uint32_t d[256], n;
static int ok(const void *p, size_t k, void *u) { uintptr_t a = (uintptr_t)p, b = (uintptr_t)d; return a >= b && a + k <= b + sizeof(d); }
static void draw(uint64_t rt) {
    d[n++] = P3(0x69, 3); d[n++] = 0x08E; d[n++] = 15; d[n++] = 15; d[n++] = P3(0x69, 2); d[n++] = 0x202; d[n++] = 1u << 4;
    d[n++] = P3(0x69, 7); d[n++] = 0x318; d[n++] = (uint32_t)(rt >> 8); d[n++] = 1280 / 8 - 1; d[n++] = 1280 * 768 / 64 - 1; d[n++] = 0; d[n++] = 10u << 2; d[n++] = 14;
    d[n++] = P3(0x2D, 2); d[n++] = 3; d[n++] = 0; }
static void tex(uint64_t a) {   /* the next draw reads it */
    uint32_t t[8] = { (uint32_t)(a >> 8), 10u << 20, 1279u | 719u << 14, 4u | 5u << 3 | 6u << 6 | 7u << 9 | 14u << 20 | 9u << 28, 1279u << 13, 0, 0, 0 };
    d[n++] = P3(0x76, 9); d[n++] = 0x0C; for (int i = 0; i < 8; i++) d[n++] = t[i]; }
#define G0 0x200000000ull
#define G1 0x201000000ull
#define X  0x210000000ull
static void start(pm4_frame_t *f) { memset(f, 0, sizeof(*f)); f->mode = PM4_FULL; f->readable = ok; f->max_dwords = 65536; f->nown = 2; f->own[0] = G0; f->own[1] = G1; pm4_frame_begin(f); pm4_call_begin(f); memset(d, 0, sizeof(d)); n = 0; }
static uint32_t end(pm4_frame_t *f) { return pm4_walk_entry(f, d, n, 0) == PM4_OK ? pm4_own_old(f) : 99; }
static void comp(uint64_t a, uint64_t b) {   /* a compute shader binds a, and b if there is one */
    for (int k = 0; k < (b ? 2 : 1); k++) { uint64_t x = k ? b : a; uint32_t t[8] = { (uint32_t)(x >> 8), 10u << 20, 1279u | 719u << 14, 4u | 5u << 3 | 6u << 6 | 7u << 9 | 14u << 20 | 9u << 28, 1279u << 13, 0, 0, 0 };
        d[n++] = P3(0x76, 9) | 2u; d[n++] = 0x240 + 8 * k; for (int i = 0; i < 8; i++) d[n++] = t[i]; }
    d[n++] = P3(0x15, 4) | 2u; d[n++] = 8; d[n++] = 8; d[n++] = 1; d[n++] = 1; }
int main(void) {
    static pm4_frame_t f, a, b;
    start(&f); draw(X); tex(X); draw(G0); { uint32_t r = end(&f); printf("%u,%u ", r, f.own_drawn); }   /* the usual frame */
    start(&f); draw(G0); tex(G0); draw(X); draw(G0); printf("%u ", end(&f));                           /* reads its own fresh picture */
    start(&f); tex(G1); draw(X); tex(X); draw(G0); printf("%u ", end(&f));                             /* the other buffer: the last frame */
    start(&f); tex(G0); draw(X); draw(G0); printf("%u ", end(&f));                                     /* the same buffer, before it is drawn */
    start(&f); f.nown = 0; tex(G1); draw(X); draw(G0); printf("%u ", end(&f));                         /* nobody asks */
    pm4_frame_begin(&f); printf("%u,%u ", f.own_read, f.nown);
    start(&a); draw(G0); (void)end(&a); start(&b); tex(G0); draw(X); printf("%u:", end(&b)); f = b; pm4_merge(&f, &a); printf("%u,%u ", f.own_read, f.own_drawn); f = b; pm4_merge_add(&f, &a); printf("%u ", f.own_read);
    start(&a); tex(G1); draw(X); (void)end(&a); start(&b); draw(G0); (void)end(&b); f = b; pm4_merge(&f, &a); printf("%u ", f.own_read);
    start(&f); f.mode = PM4_SIZES; draw(X); tex(X); draw(G0); { uint32_t r = end(&f); printf("%u,%u ", r, f.own_drawn); }   /* the short walk of gvlook.h: the same answers */
    start(&f); f.mode = PM4_SIZES; draw(G0); tex(G0); draw(X); draw(G0); printf("%u ", end(&f));
    start(&f); f.mode = PM4_SIZES; tex(G1); draw(X); tex(X); draw(G0); printf("%u ", end(&f));
    start(&f); f.mode = PM4_SIZES; tex(G0); draw(X); draw(G0); printf("%u ", end(&f));
    start(&f); f.mode = PM4_SIZES; f.nown = 6; f.own[1] = 0; f.own[5] = G1; tex(G1); draw(X); draw(G0); printf("%u ", end(&f));   /* six buffers */
    for (int k = 0; k < 2; k++) { start(&f); if (k) f.mode = PM4_SIZES;   /* compute shaders: which buffer is written is not said */
        draw(X); comp(G0, 0); { uint32_t r = end(&f); printf("%u:%u ", r, f.own_seen); }          /* the frame is written that way */
        start(&f); if (k) f.mode = PM4_SIZES; draw(X); comp(G0, G1); { uint32_t r = end(&f); printf("%u:%u ", r, f.own_seen); }   /* and the last one is read */
        start(&f); if (k) f.mode = PM4_SIZES; draw(X); comp(G1, 0); draw(G0); printf("%u ", end(&f));   /* the last one is read, the frame is drawn */
        start(&f); if (k) f.mode = PM4_SIZES; draw(X); comp(G0, 0); tex(G0); draw(G0); printf("%u ", end(&f)); }   /* written, then read back by a pass */
    start(&a); draw(X); comp(G0, 0); (void)end(&a); start(&b); tex(G0); draw(X); (void)end(&b); f = b; pm4_merge(&f, &a); printf("%u\n", pm4_own_old(&f));   /* the same in two parts */
    return 0; }
""", encoding="utf-8")
run([LLVM / "clang.exe", "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-I", HERE.parents[1] / "classic" / "source", "-emit-llvm", "-c", OUT / "s.c", "-o", OUT / "s.bc"])
said = run([LLVM / "lli.exe", OUT / "s.bc"]).split()
for i, (want, what) in enumerate((("0,1", "the usual frame: drawn, no older picture read"), ("0", "a frame that reads its own fresh picture"), ("2", "the other buffer read: the last picture"),
                                  ("1", "the same buffer read before it is drawn: an older picture"), ("0", "no buffers of the game given: nothing"), ("0,0", "a new frame starts at 0"),
                                  ("1:0,1", "two parts, drawn in the first and read in the second: fresh"), ("0", "the same, parts added"), ("2", "two parts, an older picture read in the first"),
                                  ("0,1", "the short walk: the usual frame"), ("0", "  its own fresh picture"), ("2", "  the other buffer"), ("1", "  the same buffer before it is drawn"), ("32", "  the sixth of six buffers"),
                                  *((w, f"compute shaders, {m}: {t}") for m in ("full walk", "short walk") for w, t in (("0:1", "the frame is written by one"), ("3:3", "and it reads the last one"), ("2", "the last one is read, the frame is drawn"), ("0", "written, then read back"))),
                                  ("0", "written in the first part, read back in the second"))):
    check(i < len(said) and said[i] == want, f"scanner: {what} ({said[i] if i < len(said) else 'nothing'})")
sys.exit("FAILED: %d" % len(fails) if fails else print("PASS"))
