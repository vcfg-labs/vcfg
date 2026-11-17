#!/usr/bin/env python3
"""
Remote control for automated runs (classic/source/main.c, 'remote control for automated runs'): the real
remote_pad of the plugin on the host. A pad session is recorded, then replayed over a neutral pad:
  1. every button change is recorded; stick jitter below 4 units is not; moves are recorded at most every 16 ms;
  2. the replay gives the game the recorded buttons and sticks at the recorded times (within the 16 ms grid);
  3. after the route ends the real pad comes through again and the mode says so (3);
  4. idle (mode 0): the packets are not touched.
"""
import json
import os
import pathlib
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
OUT = ROOT / "build" / "tests" / "remote_pad"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])

src = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
a = src.index("typedef struct { uint32_t t_ms, buttons;")
b = src.index("static void remote_io_tick(uint64_t now)   // IO thread")
block = src[a:b]
assert "static void remote_pad(PadDataRaw *pkts, int count)" in block

C = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define ASSERT(x) do { if (!(x)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
typedef struct {
    uint32_t buttons;
    uint8_t  lx, ly;
    uint8_t  rx, ry;
    uint8_t  l2, r2;
    uint16_t pad0;
    uint8_t  motion_touch_rest[0x44];
    uint64_t timestamp;
    uint8_t  tail[0x20];
} __attribute__((packed)) PadDataRaw;
static uint64_t sim_now;
static uint64_t sceKernelGetProcessTime(void) { return sim_now; }
''' + block + r'''
/* the "real" pad of the recording session at time t (ms): a walk forward with jitter, a jump at 1 s, a camera turn */
static void real_pad(PadDataRaw *p, uint32_t t)
{
    memset(p, 0, sizeof(*p));
    p->lx = 0x80; p->ly = 0x80; p->rx = 0x80; p->ry = 0x80;
    if (t >= 200u) p->ly = (uint8_t)(0x20 + (t % 3u));          /* forward, 0..2 units of jitter */
    if (t >= 1000u && t < 1100u) p->buttons |= 0x4000u;          /* a 100 ms press */
    if (t >= 1500u && t < 2500u) p->rx = (uint8_t)(0x80 + (t - 1500u) / 10u);   /* a slow turn: 100 units in 1 s */
    if (t >= 2600u) { p->ly = 0x80; }
}
int main(void)
{
    PadDataRaw p[2];
    /* 4. idle */
    real_pad(&p[0], 1050u);
    PadDataRaw keep = p[0];
    remote_pad(p, 1);
    ASSERT(!memcmp(&keep, &p[0], sizeof(keep)));

    /* 1. record 3 s at 250 reads per second */
    sim_now = 5000000ull;
    g_rem_n = 0; g_rem_t0 = sim_now; g_rem_mode = 1u;
    for (uint32_t t = 0; t <= 3000u; t += 4u) {
        sim_now = 5000000ull + (uint64_t)t * 1000ull;
        real_pad(&p[0], t);
        keep = p[0];
        remote_pad(p, 1);
        ASSERT(!memcmp(&keep, &p[0], sizeof(keep)));              /* recording does not change what the game reads */
    }
    g_rem_mode = 0u;
    uint32_t n = g_rem_n, presses = 0, last_t = 0;
    ASSERT(n >= 20u && n <= 120u);                                /* 751 reads: jitter and repeats are not events */
    for (uint32_t i = 0; i < n; i++) {
        if (i && g_rem_ev[i].buttons != g_rem_ev[i - 1u].buttons) presses++;
        else if (i) ASSERT(g_rem_ev[i].t_ms - last_t >= 16u);     /* a stick event: at most every 16 ms */
        last_t = g_rem_ev[i].t_ms;
    }
    ASSERT(presses == 2u);                                        /* down and up */

    /* 2. replay over a neutral pad, 60 reads per second, two packets per read */
    sim_now = 90000000ull;
    g_rem_pos = 0; g_rem_t0 = sim_now; g_rem_mode = 2u;
    uint32_t pressed_ms = 0, turned = 0;
    for (uint32_t t = 0; t <= 2990u; t += 16u) {
        sim_now = 90000000ull + (uint64_t)t * 1000ull;
        for (int k = 0; k < 2; k++) { memset(&p[k], 0, sizeof(p[k])); p[k].lx = p[k].ly = p[k].rx = p[k].ry = 0x80; }
        remote_pad(p, 2);
        ASSERT(g_rem_mode == 2u);
        ASSERT(!memcmp(&p[0], &p[1], 12));
        PadDataRaw r; real_pad(&r, t);
        if (p[0].buttons & 0x4000u) pressed_ms += 16u;
        int dly = (int)p[0].ly - (int)r.ly, drx = (int)p[0].rx - (int)r.rx;
        ASSERT(dly > -4 && dly < 4);                              /* the stick follows within the dead band */
        ASSERT(drx > -6 && drx < 6);                              /* a moving stick: the band plus 16 ms of motion */
        if (p[0].rx >= 0x80 + 90) turned = 1u;
    }
    ASSERT(pressed_ms >= 80u && pressed_ms <= 128u && turned);

    /* 3. after the end of the route: mode 3, the real pad untouched */
    sim_now = 90000000ull + 3600000ull;
    real_pad(&p[0], 1050u);
    keep = p[0];
    remote_pad(p, 1);
    ASSERT(g_rem_mode == 3u && !memcmp(&keep, &p[0], sizeof(keep)));
    remote_pad(p, 1);
    ASSERT(!memcmp(&keep, &p[0], sizeof(keep)));
    printf("test_remote_pad: %u events for 3 s of pad, replay within the dead band, real pad after the end: OK\n", n);
    return 0;
}
'''

OUT.mkdir(parents=True, exist_ok=True)
cf = OUT / "remote_pad.c"
cf.write_text(C, encoding="utf-8")
bc = OUT / "remote_pad.bc"
subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", str(cf), "-o", str(bc)],
               check=True)
subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], check=True)
