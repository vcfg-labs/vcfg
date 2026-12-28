#!/usr/bin/env python3
"""pad_keep.h, pad share core: the menu's thread does not take packets away from a game that reads the pad's queue.

The library as it was seen on the console on 2026-12-25: scePadRead gives the packets since the last read and empties the queue,
scePadReadState gives the newest state and empties the same queue. The real core and the real choice made in pad_poll_thread run on it
millisecond by millisecond: a pad that sends every 4 ms or only when something changes (Remote Play), a game at 30 or 60 fps, presses
down to 20 ms, a game that uses both calls, a game that stands still for seconds or for 200 ms to 1 s. The game gets every packet while it
reads, the menu sees every press once and none twice, a pad that is switched off is noticed, and a game that does not read leaves the menu
its own reads. Two writers, step by step: the newest state stays, a state that found no way in and a state written all the time send the
menu to its own read. Then two writers and a reader on threads: no torn state. Broken copies fail.
"""
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
KEEP = (ROOT / "classic/source/pad_keep.h").read_text(encoding="utf-8")
MAIN = (ROOT / "classic/source/main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
CORE = KEEP[KEEP.index("/* pad share core */"):KEEP.index("/* end pad share core */")]
POLL = MAIN[MAIN.index("static void *pad_poll_thread(void *arg)"):]
POLL = POLL[:POLL.index("\n}\n")]
LOOK = POLL[POLL.index("        PadDataRaw st;"):POLL.index("        if (r == 0) {")]
STRUCT = MAIN[MAIN.rindex("typedef struct {", 0, MAIN.index("} __attribute__((packed)) PadDataRaw;")):]
STRUCT = STRUCT[:STRUCT.index("PadDataRaw;") + len("PadDataRaw;")]
READ = KEEP[KEEP.index("static int32_t padhook_read(int32_t handle"):]
READ = READ[:READ.index("\n}\n")]
STATE = KEEP[KEEP.index("static int32_t padhook_read_state(int32_t handle"):]
STATE = STATE[:STATE.index("\n}\n")]

PROGRAM = r"""
#ifdef _WIN32   /* the two calls of the test, on the host's own threads */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef HANDLE pthread_t;
static void *(*g_th_fn)(void *);
static DWORD WINAPI th_run(LPVOID a) { g_th_fn(a); return 0; }
static int pthread_create(pthread_t *t, void *at, void *(*fn)(void *), void *a) { (void)at; g_th_fn = fn; *t = CreateThread(0, 0, th_run, a, 0, 0); return *t == 0; }
static int pthread_join(pthread_t t, void **r) { (void)r; WaitForSingleObject(t, INFINITE); CloseHandle(t); return 0; }
#else
#include <pthread.h>
#endif
#include <stdint.h>
#include <stdio.h>
#include <string.h>
@STRUCT@
@CORE@
static uint64_t g_now = 5000000;
static uint64_t sceKernelGetProcessTime(void) { return g_now; }
static volatile int g_pad_in;
static int pad_turn_take(void) { return 1; }   /* a title that gives core 6; the others: test_pad_turn.py */
static void pad_turn_give(void) {}
#define lg(...) ((void)0)
static PadDataRaw g_q[64], g_new; static int g_nq, g_stolen, g_own;
static int32_t scePadReadState(int32_t h, void *d) { (void)h; memcpy(d, &g_new, sizeof(g_new)); g_stolen += g_nq; g_nq = 0; g_own++; return 0; }
static int look_once(PadDataRaw *out)
{
    const int handle = 1; static int share_was = -1; int got = 0;
    for (int once = 0; once < 1; once++) {
@LOOK@
        got = r == 0; *out = st;
    }
    return got;
}
static void fresh(void) { g_ps_read_t = g_ps_pkt_t = g_ps_own_t = 0; g_ps_down = g_ps_lost = g_ps_seq = 0; g_ps_busy = 0; memset(&g_ps_last, 0, sizeof(g_ps_last)); }
static uint32_t g_rnd = 1;
static uint32_t rnd(uint32_t n) { g_rnd ^= g_rnd << 13; g_rnd ^= g_rnd >> 17; g_rnd ^= g_rnd << 5; return g_rnd % n; }
static void send(uint32_t b, int there)
{
    memset(&g_new, 0, sizeof(g_new)); g_new.buttons = b; g_new.connected = (uint8_t)there; g_new.timestamp = g_now;
    if (g_nq == 64) { memmove(g_q, g_q + 1, sizeof(g_q) - sizeof(g_q[0])); g_nq--; }
    g_q[g_nq++] = g_new;
}
static int run(int every, int frame, int reads, uint32_t seed)
{
    uint32_t b = 0, gw = 0, mw = 0; int made = 0, game = 0, menu = 0, edge = 500, stolen0 = 0, seen = 0, twice = 0, stops = 0, stop = 500, still = 0;
    g_rnd = seed; g_nq = g_stolen = g_own = 0; fresh(); g_now += 10000000;
    for (int t = 0; t < 60000; t++, g_now += 1000) {
        if (t == edge && t < 59000) { b ^= 0x4000u; made += b != 0; edge += (b ? (reads == 2 ? 40 : 20) : 60) + (int)rnd(200); send(b, 1); }
        else if (t % every == 0) send(b, 1);
        if (reads == 3 && t % 7000 == 4001) stops++;
        if (reads == 4 && t == stop) { still = t + 200 + (int)rnd(801); stop = still + 300 + (int)rnd(700); stops++; }   /* it stands still for 200 ms to 1 s */
        if (reads && t % frame == 0 && !(reads == 3 && t % 7000 > 4000) && t >= still) {
            pad_share_read(g_q, g_nq, g_now);
            for (int i = 0; i < g_nq; i++) { game += (g_q[i].buttons & ~gw) != 0; gw = g_q[i].buttons; }
            g_nq = 0;
        }
        if (reads == 2 && t % frame == frame - 1) {   /* the game's own read of the state just before its read of the queue */
            PadDataRaw s; memcpy(&s, &g_new, sizeof(s)); g_nq = 0;
            if (pad_share_on(g_now)) pad_share_put(&s, 1, g_now);
            game += (s.buttons & ~gw) != 0; gw = s.buttons;
        }
        if (t == 400) stolen0 = g_stolen;
        if (t % 16 == 7) { PadDataRaw s; if (look_once(&s)) { if (s.buttons & ~mw) { menu++; twice += seen == made; seen = made; } mw = s.buttons; } }   /* a press is seen before the next one is made */
    }
    if (reads == 1 && (game != made || g_stolen != stolen0)) { printf("every %d frame %d: %d presses, the game got %d, %d packets taken away\n", every, frame, made, game, g_stolen - stolen0); return 1; }
    /* the menu is blind for 200 ms in each stop of the game: two presses at most may be missed there. None is seen twice, ever */
    if (twice || menu > made || menu < made - (reads >= 3 ? 2 * stops : 0)) { printf("every %d frame %d reads %d: %d presses, the menu saw %d, %d of them twice, %d stops\n", every, frame, reads, made, menu, twice, stops); return 1; }
    if (!reads && g_own < 3700) { printf("the game does not read, and the menu read only %d times\n", g_own); return 1; }
    /* switched off: the library says so to a read of the state, the queue stays empty */
    if (reads) {
        g_nq = 0; g_new.connected = 0; int gone = -1;
        for (int t = 0; t < 3000 && gone < 0; t++, g_now += 1000) {
            if (t % frame == 0) pad_share_read(g_q, 0, g_now);
            if (t % 16 == 7) { PadDataRaw s; if (look_once(&s) && !s.connected) gone = t; }
        }
        if (gone < 0 || gone > 1200) { printf("a pad that is gone: noticed after %d ms\n", gone); return 1; }
        /* the game stops reading: the menu has its own reads within 200 ms */
        g_own = 0;
        for (int t = 0; t < 1000; t++, g_now += 1000) if (t % 16 == 7) { PadDataRaw s; look_once(&s); }
        if (g_own < 45 || g_own > 55) { printf("the game stopped reading: %d own reads in the next second\n", g_own); return 1; }
    }
    return 0;
}
/* two writers, step by step: what one thread of the game does while another one is in the middle of it */
static PadDataRaw pkt(uint64_t ts, uint32_t b) { PadDataRaw p; memset(&p, 0, sizeof(p)); p.timestamp = ts; p.buttons = b; p.connected = 1; return p; }
static int order(void)
{
    PadDataRaw p, s; uint64_t t = g_now += 10000000;
    /* the reads come here in the other order: the newest state stays, the older one's buttons are still seen once */
    fresh(); p = pkt(0, 1); pad_share_read(&p, 1, t); p = pkt(2000, 2); pad_share_read(&p, 1, t); p = pkt(1000, 4); pad_share_read(&p, 1, t + 1000);
    if (pad_share_take(&s, t + 2000) != 1 || s.timestamp != 2000 || s.buttons != 7) { printf("an older state after a newer one: the menu got %d, buttons %x\n", (int)s.timestamp, (unsigned)s.buttons); return 1; }
    /* the pad's clock has started again: 200 ms later the state with the smaller time is the pad's */
    p = pkt(500, 8); pad_share_read(&p, 1, t + 150000); p = pkt(600, 8); pad_share_read(&p, 1, t + 199000); p = pkt(700, 16); pad_share_read(&p, 1, t + 300000);
    if (pad_share_take(&s, t + 301000) != 1 || s.timestamp != 700 || s.buttons != 24) { printf("the pad's clock started again: the menu got %d, buttons %x\n", (int)s.timestamp, (unsigned)s.buttons); return 1; }
    /* another thread is in the middle of its write: this state finds no way in, and the menu reads for itself once */
    fresh(); p = pkt(1000, 0); pad_share_read(&p, 1, t); g_ps_seq |= 1u; p = pkt(2000, 0); pad_share_read(&p, 1, t + 1000); g_ps_seq++;
    const int own0 = g_own; g_now = t + 2000;
    if (look_once(&s), g_own != own0 + 1) { printf("a state that found no way in: %d own reads\n", g_own - own0); return 1; }
    g_now += 16000;
    if (look_once(&s), g_own != own0 + 1) { printf("after it the menu went on reading for itself\n"); return 1; }
    /* a thread that stands still in the middle of its write: the fourth look reads for itself */
    fresh(); p = pkt(1000, 0); pad_share_read(&p, 1, g_now); g_ps_seq |= 1u;
    for (int i = 0; i < 4; i++) { const int r = pad_share_take(&s, g_now); if (r != (i < 3 ? -1 : 0)) { printf("written all the time: look %d gives %d\n", i, r); return 1; } }
    fresh();
    return 0;
}
static volatile int g_stop;
static void *writer(void *a)
{
    PadDataRaw p; (void)a;
    for (uint32_t i = 1; !g_stop; i++) { memset(&p, (int)(i & 0xFF), sizeof(p)); p.buttons = 0; pad_share_read(&p, 1, g_now); if (i % 8 == 0) for (volatile int k = 0; k < 400; k++) ; }
    return 0;
}
static int torn(void)
{
    pthread_t th[2]; int ok = 0, bad = 0;
    for (int i = 0; i < 2; i++) pthread_create(&th[i], 0, writer, 0);
    for (int i = 0; i < 3000000; i++) {
        PadDataRaw s; if (pad_share_take(&s, g_now) != 1) continue;
        const uint8_t *b = (const uint8_t *)&s + 4; ok++;
        for (size_t k = 1; k < sizeof(s) - 4; k++) if (b[k] != b[0]) { bad++; break; }
    }
    g_stop = 1;
    for (int i = 0; i < 2; i++) pthread_join(th[i], 0);
    if (bad || ok < 1000) { printf("two threads: %d good reads, %d torn\n", ok, bad); return 1; }
    return 0;
}
int main(void)
{
    static const int every[] = { 4, 200 }, frame[] = { 16, 33 };
    for (int e = 0; e < 2; e++) for (int f = 0; f < 2; f++) for (int r = 0; r < 5; r++) for (uint32_t s = 1; s < 6; s++)
        if (run(every[e], frame[f], r, s * 7919u)) return 1;
    if (order()) return 1;
    return torn();
}
"""


def run(core: str, look: str) -> "tuple[int, str]":
    text = PROGRAM.replace("@STRUCT@", STRUCT).replace("@CORE@", core).replace("@LOOK@", look)
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t.exe"
        c.write_text(text, encoding="utf-8")
        r = subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Wno-unused", *([] if sys.platform == "win32" else ["-pthread"]), str(c), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            return 99, r.stderr[-3000:]
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr


def swap(text: str, a: str, b: str) -> str:
    assert text.count(a) == 1, (a, text.count(a))
    return text.replace(a, b)


fail = False
rc, out = run(CORE, LOOK)
if rc:
    print(out)
    fail = True
M = (
    ("the menu always reads for itself", CORE, swap(LOOK, "pad_share_take(&st, look)", "0")),
    ("short presses are not kept", swap(CORE, "out->buttons |= ", "(void)"), LOOK),
    ("an empty queue is never checked", swap(CORE, "!t || (int64_t)(now - t) >= (int64_t)PAD_SILENT_US || ", ""), LOOK),
    ("the state of before a stop is taken", swap(CORE, " || (int64_t)(t - g_ps_own_t) < 0;", ";"), LOOK),
    ("an older state replaces a newer one", swap(CORE, "const int older = ts && ", "const int older = 0 && "), LOOK),
    ("a pad whose clock started again is never believed", swap(CORE, " && t && (int64_t)(now - t) < (int64_t)PAD_SHARE_US;", ";"), LOOK),
    ("a state that found no way in is forgotten", swap(CORE, "__atomic_store_n(&g_ps_lost, 1u, __ATOMIC_RELEASE);", ""), LOOK),
    ("written all the time: the menu never reads for itself", swap(CORE, "if (!self && ++g_ps_busy < 4) return -1;", "if (!self) return -1;"), LOOK),
    ("a game that stopped reading still counts", swap(CORE, "return t && (int64_t)(now - t) < (int64_t)PAD_SHARE_US;", "return t != 0;"), LOOK),
    ("a state that is being written is taken", swap(CORE, "if (__atomic_load_n(&g_ps_seq, __ATOMIC_ACQUIRE) != q) continue;", ""), LOOK),
)
for name, core, look in M:
    rc, out = run(core, look)
    if rc != 1:
        print(f'FAIL: the broken copy "{name}" gives {rc}\n{out[-600:]}')
        fail = True
print(f"{len(M)} broken copies")
for ok, what in (
    (READ.index("pad_share_read(") < READ.index("pad_game_read("), "taken before anything is hidden from the game"),
    ("handle == g_pad_menu_h && pad_share_on(t)) pad_share_put(" in STATE and STATE.index("pad_share_put(") < STATE.index("pad_game_read("), "a state the game read itself is taken too"),
    ("r >= 0 && data && handle == g_pad_menu_h" in READ, "only the menu's pad, and an empty read counts as a read"),
    (len(re.findall(r"scePadReadState\(", POLL)) == 1, "one own read in the menu's thread"),
):
    if not ok:
        print("FAIL:", what)
        fail = True
print("test_pad_share:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
