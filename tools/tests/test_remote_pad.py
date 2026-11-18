#!/usr/bin/env python3
"""
Remote control for automated runs (classic/source/main.c, dev builds only): the real remote_rec / remote_play of the
plugin on the host.
  0. source guards: every use of the route buffer and of remote.txt lies inside '#if VCFG_DEV_REMOTE'; a public
     build gets empty macros; the build script keeps the dev build in its own folder.
  1. idle: packets are not touched, nobody stays 'inside'.
  2. recording: every button change, stick jitter below 4 units is not an event, moves at most every 16 ms; the
     packets the game reads are not changed.
  3. a press and a release inside ONE read (two packets) are two events, and a replay read one packet at a time
     shows the press in at least one read.
  4. one controller per session: a second handle is neither recorded nor replaced.
  5. the plugin's poll as the source: only when the game's reads are not hooked; then hooked reads are not mixed in.
  6. replay follows the route, holds the last state until the recorded length has passed, then mode 3 and the real
     pad; a second reader at the same time does not move the route backwards.
  7. a full buffer: no write past the end, the flag says so. A session longer than two hours: flagged, not recorded.
  8. a route file is refused: wrong magic, another title, short read, times going back, length before the last event.
  9. a recorder already inside: a second read waits, and if it cannot get in its loss is flagged (4).
 10. replay with a slow reader: every button change is delivered in order, the rest after the recorded length;
     a reader that stops: the route ends after the tail and counts what was not delivered; nothing is replaced
     before the first sample's time; two readers never move the position back.
 11. the first sample has its own 'given' mark: a late first read still gets it, a route that ends before it was
     given counts it; the longest delay of a change and the reads that kept the real pad are counted.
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
# 0. source guards
g0 = src.index("#if VCFG_DEV_REMOTE\ntypedef struct { uint32_t t_ms, buttons;")
g1 = src.index("#else\n#define REM_REC(handle, pkts, count) ((void)(handle))")
for word in ("g_rem_ev", 'LOG_DIR "/remote.txt"', "route-%s.bin", "remote_rec(", "remote_play(", "sceSystemServiceLoadExec"):
    at = [i for i in range(len(src)) if src.startswith(word, i)]
    assert at and all(g0 < i < g1 for i in at), word
assert "#define REM_PLAY(handle, pkts, count) ((void)(handle))" in src and "#define REM_IO_TICK(now) ((void)0)" in src
assert src.count("remote_io_tick(") == 3      # the guarded declaration, the definition, the macro
bps = (ROOT / "classic" / "build.ps1").read_text(encoding="utf-8")
assert "'classic-dev'" in bps and "-DVCFG_DEV_REMOTE=$([int][bool]$DevRemote)" in bps
pk = (ROOT / "launcher" / "build_pkg.ps1").read_text(encoding="utf-8")
assert "classic-dev" not in pk                 # a package never takes the dev build

a = src.index("typedef struct { uint32_t t_ms, buttons;")
b = src.index("/* end remote pad core */")
block = src[a:b]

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
static void neutral(PadDataRaw *p) { memset(p, 0, sizeof(*p)); p->lx = p->ly = p->rx = p->ry = 0x80; }
static void start(uint32_t mode, int32_t handle, uint64_t t0)
{
    sim_now = t0; g_rem_t0 = t0; g_rem_handle = handle; g_rem_pos = 0; g_rem_full = 0; g_rem_wr = 0;
    g_rem_first = 0; g_rem_late = 0; g_rem_missed = 0; g_rem_skipped = 0;
    if (mode == 1u) g_rem_n = 0;
    g_rem_mode = mode;
}
int main(void)
{
    PadDataRaw p[2], keep;
    /* 1. idle */
    real_pad(&p[0], 1050u);
    keep = p[0];
    remote_rec(7, p, 1); remote_play(7, p, 1);
    ASSERT(!memcmp(&keep, &p[0], sizeof(keep)) && g_rem_in == 0 && g_rem_n == 0);

    /* 2. record 3 s at 250 reads per second; 4. another controller reads in between and is not recorded */
    start(1u, REM_ANY, 5000000ull);
    for (uint32_t t = 0; t <= 3000u; t += 4u) {
        sim_now = 5000000ull + (uint64_t)t * 1000ull;
        real_pad(&p[0], t);
        keep = p[0];
        remote_rec(7, p, 1);
        ASSERT(!memcmp(&keep, &p[0], sizeof(keep)));              /* recording does not change what the game reads */
        neutral(&p[1]); p[1].buttons = 0x8000u ^ (t & 4u);        /* controller 2: buttons changing all the time */
        remote_rec(9, &p[1], 1);
    }
    g_rem_mode = 0u;
    ASSERT(g_rem_handle == 7 && g_rem_in == 0 && g_rem_wr == 0);
    uint32_t n = g_rem_n, presses = 0, last_t = 0;
    ASSERT(n >= 20u && n <= 120u);                                /* 751 reads: jitter and repeats are not events */
    for (uint32_t i = 0; i < n; i++) {
        ASSERT(!(g_rem_ev[i].buttons & 0x8000u));                 /* nothing of controller 2 */
        if (i && g_rem_ev[i].buttons != g_rem_ev[i - 1u].buttons) presses++;
        else if (i) ASSERT(g_rem_ev[i].t_ms - last_t >= 16u);     /* a stick event: at most every 16 ms */
        ASSERT(g_rem_ev[i].t_ms >= last_t);
        last_t = g_rem_ev[i].t_ms;
    }
    ASSERT(presses == 2u);                                        /* down and up */
    g_rem_dur = 3000u;

    /* 6. replay over a neutral pad, 60 reads per second, two packets per read; controller 2 keeps its own pad */
    start(2u, REM_ANY, 90000000ull);
    uint32_t pressed_ms = 0, turned = 0;
    for (uint32_t t = 0; t <= 2990u; t += 16u) {
        sim_now = 90000000ull + (uint64_t)t * 1000ull;
        neutral(&p[0]); neutral(&p[1]);
        remote_play(7, p, 2);
        ASSERT(g_rem_mode == 2u);
        PadDataRaw r; real_pad(&r, t);
        if (p[1].buttons & 0x4000u) pressed_ms += 16u;
        int dly = (int)p[1].ly - (int)r.ly, drx = (int)p[1].rx - (int)r.rx;
        ASSERT(dly > -4 && dly < 4);                              /* the stick follows within the dead band */
        ASSERT(drx > -6 && drx < 6);                              /* a moving stick: the band plus 16 ms of motion */
        if (p[1].rx >= 0x80 + 90) turned = 1u;
        uint32_t pos = g_rem_pos;
        PadDataRaw o; neutral(&o); o.buttons = 0x1111u; keep = o;
        remote_play(9, &o, 1);
        ASSERT(!memcmp(&keep, &o, sizeof(o)) && g_rem_pos == pos);
        g_rem_pos = pos;
    }
    ASSERT(pressed_ms >= 80u && pressed_ms <= 128u && turned && g_rem_handle == 7);
    /* the last state is held until the recorded length has passed, then the real pad */
    sim_now = 90000000ull + 2999000ull;
    neutral(&p[0]); p[0].buttons = 0x2000u;
    remote_play(7, p, 1);
    ASSERT(g_rem_mode == 2u && p[0].buttons == g_rem_ev[n - 1u].buttons);
    sim_now = 90000000ull + 3000000ull;
    real_pad(&p[0], 1050u);
    keep = p[0];
    remote_play(7, p, 1);
    ASSERT(g_rem_mode == 3u && !memcmp(&keep, &p[0], sizeof(keep)) && g_rem_in == 0);
    remote_play(7, p, 1);
    ASSERT(!memcmp(&keep, &p[0], sizeof(keep)));

    /* 3. a press and a release inside one read */
    start(1u, REM_ANY, 1000000ull);
    neutral(&p[0]); neutral(&p[1]);
    remote_rec(7, p, 1);
    sim_now += 8000ull;
    p[0].buttons = 0x4000u;                                       /* packet 0: down, packet 1: up again */
    remote_rec(7, p, 2);
    g_rem_mode = 0u;
    ASSERT(g_rem_n == 3u && g_rem_ev[1].buttons == 0x4000u && g_rem_ev[2].buttons == 0u && g_rem_ev[1].t_ms == g_rem_ev[2].t_ms);
    g_rem_dur = 100u;
    start(2u, REM_ANY, 2000000ull);
    uint32_t seen = 0;
    for (uint32_t t = 0; t < 100u; t += 16u) {
        sim_now = 2000000ull + (uint64_t)t * 1000ull;
        neutral(&p[0]);
        remote_play(7, p, 1);
        if (p[0].buttons & 0x4000u) seen++;
    }
    ASSERT(seen == 1u);                                           /* the press reached the game, once */
    g_rem_mode = 0u;

    /* 5. the poll as the source */
    start(1u, REM_POLL, 1000000ull);
    neutral(&p[0]); p[0].buttons = 0x10u;
    remote_rec(7, p, 1);                                          /* a hooked read: not the chosen source */
    ASSERT(g_rem_n == 0u && g_rem_handle == REM_POLL);
    remote_rec(REM_POLL, p, 1);
    ASSERT(g_rem_n == 1u && g_rem_ev[0].buttons == 0x10u);
    start(1u, REM_ANY, 1000000ull);
    remote_rec(REM_POLL, p, 1);                                   /* the game's reads are hooked: the poll stays out */
    ASSERT(g_rem_n == 0u && g_rem_handle == REM_ANY);
    start(2u, REM_ANY, 1000000ull);
    g_rem_n = 1u; g_rem_dur = 50u; keep = p[0];
    remote_play(REM_POLL, p, 1);                                  /* a replay never takes the poll thread's copy */
    ASSERT(g_rem_handle == REM_ANY && !memcmp(&keep, &p[0], sizeof(keep)));
    g_rem_mode = 0u;

    /* 9. a recorder already inside */
    start(1u, REM_ANY, 1000000ull);
    g_rem_wr = 1u;
    remote_rec(7, p, 1);
    ASSERT(g_rem_n == 0u && g_rem_wr == 1u && g_rem_in == 0u && (g_rem_full & 4u));   /* the lost read is flagged */
    g_rem_wr = 0u;

    /* 7. a full buffer, then a session that is too long */
    start(1u, REM_ANY, 1000000ull);
    for (uint32_t i = 0; i < REM_MAX + 50u; i++) {
        sim_now += 1000ull;
        neutral(&p[0]); p[0].buttons = (i & 1u) ? 0x4000u : 0u;
        remote_rec(7, p, 1);
    }
    ASSERT(g_rem_n == REM_MAX && (g_rem_full & 1u) && g_rem_ev[REM_MAX - 1u].t_ms <= REM_MAX);
    start(1u, REM_ANY, 1000000ull);
    sim_now = 1000000ull + ((uint64_t)REM_MAX_MS + 5u) * 1000ull;
    remote_rec(7, p, 1);
    ASSERT(g_rem_n == 0u && (g_rem_full & 2u));
    g_rem_mode = 0u;

    /* 8. route files */
    {
        RemHdr h; RemEv ev[3];
        memset(&h, 0, sizeof(h)); memset(ev, 0, sizeof(ev));
        h.magic = REM_MAGIC; h.n = 3; h.dur_ms = 500; strcpy(h.title, "CUSA08519");
        ev[0].t_ms = 0; ev[1].t_ms = 100; ev[2].t_ms = 400;
        ASSERT(rem_route_bad(&h, ev, 3, "CUSA08519") == 0);
        ASSERT(rem_route_bad(&h, ev, 3, "CUSA13323") == 2);
        ASSERT(rem_route_bad(&h, ev, 2, "CUSA08519") == 3);
        h.magic = 0x31444150u; ASSERT(rem_route_bad(&h, ev, 3, "CUSA08519") == 1); h.magic = REM_MAGIC;
        h.n = REM_MAX + 1u; ASSERT(rem_route_bad(&h, ev, 3, "CUSA08519") == 1); h.n = 3;
        ev[1].t_ms = 401; ASSERT(rem_route_bad(&h, ev, 3, "CUSA08519") == 4); ev[1].t_ms = 100;
        h.dur_ms = 399; ASSERT(rem_route_bad(&h, ev, 3, "CUSA08519") == 5);
        h.dur_ms = REM_MAX_MS + 1u; ASSERT(rem_route_bad(&h, ev, 3, "CUSA08519") == 5);
        ev[2].t_ms = 0xfffffff0u; h.dur_ms = 0xffffffffu; ASSERT(rem_route_bad(&h, ev, 3, "CUSA08519") == 5);
    }
    /* 10. second review: a slow reader, the tail after the recorded length, the first sample, the position */
    {
        /* five button changes inside 40 ms, the game reads once every 30 ms: each change still reaches it, the last
           ones after the recorded length (one per read), then the real pad */
        memset(g_rem_ev, 0, sizeof(RemEv) * 6u);
        for (uint32_t i = 0; i < 6u; i++) { g_rem_ev[i].t_ms = i * 8u; g_rem_ev[i].buttons = (i & 1u) ? 0x4000u : 0u; g_rem_ev[i].lx = (uint8_t)(0x10 + i); }
        g_rem_ev[0].t_ms = 0;
        start(2u, REM_ANY, 3000000ull);
        g_rem_n = 6u; g_rem_dur = 60u; g_rem_skipped = 0;
        uint32_t got = 0, last_lx = 0;
        for (uint32_t t = 0; t <= 300u && g_rem_mode == 2u; t += 30u) {
            sim_now = 3000000ull + (uint64_t)t * 1000ull;
            neutral(&p[0]); p[0].lx = 0xEE;
            remote_play(7, p, 1);
            if (p[0].lx != 0xEE) { ASSERT(p[0].lx >= last_lx); if (p[0].lx != last_lx) got++; last_lx = p[0].lx; }
        }
        ASSERT(g_rem_mode == 3u && got == 6u && g_rem_skipped == 0u && g_rem_pos == 5u);   /* all six, in order */
        ASSERT(g_rem_late >= 100u);                                   /* ...but late, and the replay says so */
        /* a game that almost stops reading: after REM_TAIL_MS the route ends and says how much was left */
        start(2u, REM_ANY, 3000000ull);
        g_rem_n = 6u; g_rem_dur = 60u; g_rem_skipped = 0;
        neutral(&p[0]);
        remote_play(7, p, 1);
        sim_now = 3000000ull + (60ull + REM_TAIL_MS) * 1000ull;
        neutral(&p[0]); keep = p[0];
        remote_play(7, p, 1);
        ASSERT(g_rem_mode == 3u && g_rem_skipped == 5u && !memcmp(&keep, &p[0], sizeof(keep)));
        /* nothing is replaced before the time of the first recorded sample */
        g_rem_ev[0].t_ms = 50u; g_rem_ev[1].t_ms = 60u;
        start(2u, REM_ANY, 3000000ull);
        g_rem_n = 2u; g_rem_dur = 200u;
        sim_now = 3000000ull + 10000ull;
        neutral(&p[0]); keep = p[0];
        remote_play(7, p, 1);
        ASSERT(g_rem_mode == 2u && !memcmp(&keep, &p[0], sizeof(keep)));
        sim_now = 3000000ull + 50000ull;
        remote_play(7, p, 1);
        ASSERT(p[0].lx == g_rem_ev[0].lx);
        /* a second reader while one is inside: its packet stays real, the position does not move */
        g_rem_wr = 1u; uint32_t pos0 = g_rem_pos;
        sim_now = 3000000ull + 100000ull;
        neutral(&p[0]); keep = p[0];
        remote_play(7, p, 1);
        ASSERT(!memcmp(&keep, &p[0], sizeof(keep)) && g_rem_pos == pos0 && g_rem_in == 0u);
        ASSERT(g_rem_missed == 1u);                                   /* a read that kept the real pad is counted */
        g_rem_wr = 0u; g_rem_mode = 0u;
        /* 11. third review: one event at 50 ms, length 60 ms, the first read at 70 ms - the event is still given, and
           a route that ends without having given its first sample counts it as not delivered */
        g_rem_ev[0].t_ms = 50u; g_rem_ev[0].buttons = 0x4000u; g_rem_ev[0].lx = 0x33;
        start(2u, REM_ANY, 3000000ull);
        g_rem_n = 1u; g_rem_dur = 60u;
        sim_now = 3000000ull + 70000ull;
        neutral(&p[0]);
        remote_play(7, p, 1);
        ASSERT(g_rem_mode == 2u && p[0].buttons == 0x4000u && p[0].lx == 0x33 && g_rem_first == 1u && g_rem_late == 20u);
        sim_now += 16000ull;
        neutral(&p[0]); keep = p[0];
        remote_play(7, p, 1);
        ASSERT(g_rem_mode == 3u && g_rem_skipped == 0u && !memcmp(&keep, &p[0], sizeof(keep)));
        start(2u, REM_ANY, 3000000ull);
        g_rem_n = 1u; g_rem_dur = 60u;
        sim_now = 3000000ull + (60ull + REM_TAIL_MS) * 1000ull;       /* the first read comes after everything */
        neutral(&p[0]); keep = p[0];
        remote_play(7, p, 1);
        ASSERT(g_rem_mode == 3u && g_rem_skipped == 1u && !memcmp(&keep, &p[0], sizeof(keep)));
        /* a late first read gives the first sample itself, not the one after it */
        g_rem_ev[0].t_ms = 0u; g_rem_ev[0].buttons = 0x10u; g_rem_ev[1].t_ms = 10u; g_rem_ev[1].buttons = 0x20u;
        start(2u, REM_ANY, 3000000ull);
        g_rem_n = 2u; g_rem_dur = 500u;
        sim_now = 3000000ull + 100000ull;
        neutral(&p[0]);
        remote_play(7, p, 1);
        ASSERT(p[0].buttons == 0x10u && g_rem_pos == 0u);
        remote_play(7, p, 1);
        ASSERT(p[0].buttons == 0x20u && g_rem_pos == 1u);
        g_rem_mode = 0u;
    }
    printf("test_remote_pad: %u events for 3 s of pad, replay within the dead band and to the recorded length, a press "
           "inside one read, one controller, poll source, full buffer, route file checks: OK\n", n);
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
