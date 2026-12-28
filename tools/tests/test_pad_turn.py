#!/usr/bin/env python3
"""pad_keep.h, pad turn core: in a title that refuses core 6 the menu's thread and a reader of the game never stop each other for good.

One core, two threads with priorities (256 the best, 767 the last), and the library as it was seen on the console on 2026-12-24: whoever
finds another reader inside waits without giving the core away. On one core that other reader has been put aside for the one that waits, so
it waits for ever. The real look of pad_poll_thread and the real hooks run on it. At every point of a read, one after the other, the second
thread wakes up; it gets the core when its priority is better, runs through its own read, and gives it back. Every pair out of four
priorities, both orders (ours inside the game's, the game's inside ours), a game that reads the state, the queue, both, or another pad,
and a game that starts reading after a pause. Nobody may wait, both must come to the end, and our priority must be what it was.
Then: a system that refuses the priority, a title without our hooks, a title that gives core 6 (nothing changes there), and ten seconds of a
game that reads states: the menu sees every press once with no read of its own, and reads again when the game stops.
Broken copies fail. VCFG_TEST_ROOT=<another tree>: the same on its files (one from before the core stops in both orders).
What a host cannot show: that the system's scheduler does what is written here (equal priorities do not take the core from each other, a
title gets nothing better than 256).
"""
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(pathlib.Path(__file__).resolve().parents[2])))
SRC = ROOT / "classic/source"
KEEP = (SRC / "pad_keep.h").read_text(encoding="utf-8")
MAIN = (SRC / "main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
DBG = (SRC / "debug_hooks.h").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
SHARE = KEEP[KEEP.index("/* pad share core */"):KEEP.index("/* end pad share core */")]
HOOKS = KEEP[KEEP.index("static int g_padhook_s, g_padhook_r;"):KEEP.index("static void padhook_hex(")]
GUARD = DBG[DBG.index("static int tid_guard_enter("):DBG.index("static int tid_guard_active(")]
POLL = MAIN[MAIN.index("static void *pad_poll_thread(void *arg)"):]
POLL = POLL[:POLL.index("\n}\n")]
LOOK = POLL[POLL.index("        PadDataRaw st;"):POLL.index("        if (r == 0) {")]
STRUCT = MAIN[MAIN.rindex("typedef struct {", 0, MAIN.index("} __attribute__((packed)) PadDataRaw;")):]
STRUCT = STRUCT[:STRUCT.index("PadDataRaw;") + len("PadDataRaw;")]
OLD = "/* pad turn core */" not in KEEP   # a tree from before it

PROGRAM = r"""
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
@STRUCT@
enum { U, G };                     /* the menu's thread, a thread of the game */
static jmp_buf g_out;
static int g_prio[2], g_cur, g_ready[2], g_busy[2], g_inside = -1, g_point, g_wake, g_dead[2], g_lib[2], g_setprio, g_no_prio;
static uint64_t g_now = 50000000;
static void step(int who);
static void point(void)            /* here the core may go to the other thread */
{
    const int me = g_cur, it = 1 - me;
    if (g_point++ == g_wake) g_ready[it] = 1;
    if (!g_ready[it] || g_busy[it] || g_prio[it] >= g_prio[me]) return;
    g_ready[it] = 0; g_cur = it; step(it); g_cur = me;
}
typedef int OrbisPthread;
static OrbisPthread scePthreadSelf(void) { return g_cur; }
static int scePthreadGetthreadid(void) { return g_cur == U ? 100 : 200; }
static int scePthreadGetprio(OrbisPthread t, int32_t *p) { *p = g_prio[t]; return 0; }
static int scePthreadSetprio(OrbisPthread t, int32_t p) { g_setprio++; if (g_no_prio) return -1; g_prio[t] = p; point(); return 0; }
static uint64_t sceKernelGetProcessTime(void) { point(); return g_now; }
#define HOOK_GUARD_SLOTS 16
#define lg(...) ((void)0)
#define REM_REC(a, b, c) ((void)0)
#define REM_PLAY(a, b, c) ((void)0)
#define REM_AUTO(a, b) ((void)0)
#define HOOK_CONTINUE(n, t, ...) (-1)
static volatile int g_in_pad_tid[HOOK_GUARD_SLOTS], g_pad_in, g_pad_menu_tid = 100;
static volatile int32_t g_pad_menu_h = 1;
static volatile uint64_t g_pad_game_t;
static volatile uint32_t g_pad_calls[2];
static void pad_keep(PadDataRaw *p, int n, uint64_t now) { (void)p; (void)n; (void)now; }
@GUARD@
@SHARE@
@HOOKS@
static PadDataRaw g_new, g_q[64]; static int g_nq;
static void lib_enter(void)
{
    point();
    if (g_inside >= 0) { g_dead[g_cur]++; longjmp(g_out, 1); }   /* it waits for a thread that will not run again */
    g_inside = g_cur; g_lib[g_cur]++;
    point();
}
static void lib_leave(void) { point(); g_inside = -1; point(); }
static int32_t lib_state(int32_t h, void *d, int32_t ext) { (void)h; (void)ext; lib_enter(); memcpy(d, &g_new, sizeof(g_new)); g_nq = 0; lib_leave(); return 0; }
static int32_t lib_read(int32_t h, void *d, int32_t n, int32_t ext)
{
    (void)h; (void)n; (void)ext; lib_enter();
    const int k = g_nq; memcpy(d, g_q, sizeof(g_q[0]) * (size_t)k); g_nq = 0;
    lib_leave(); return k;
}
#define scePadReadState(h, d) padhook_read_state(h, d)   /* the function is hooked for the menu's thread too */
static PadDataRaw g_menu; static int g_menu_got;
static void look_once(void)
{
    const int handle = 1; static int share_was = -1;
    g_menu_got = 0;
    for (int once = 0; once < 1; once++) {
@LOOK@
        g_menu_got = r == 0; g_menu = st;
    }
}
enum { STATE, QUEUE, BOTH, OTHER_PAD, KINDS };
static int g_kind, g_bad;
static void game_reads(void)
{
    PadDataRaw p[64];
    memset(p, 0xEE, sizeof(p));
    if (g_kind != QUEUE) {
        const int32_t r = padhook_read_state(g_kind == OTHER_PAD ? 2 : 1, &p[0]);
        if (r != 0 || p[0].timestamp != g_new.timestamp) g_bad++;   /* the game always gets the library's own answer */
    }
    if (g_kind == QUEUE || g_kind == BOTH) { const int32_t r = padhook_read(1, p, 64); if (r < 0 || (r > 0 && p[r - 1].timestamp != g_new.timestamp)) g_bad++; }
}
static int g_done[2];
static void step(int who) { g_busy[who] = 1; if (who == U) look_once(); else game_reads(); g_busy[who] = 0; g_done[who]++; }
static void send(uint32_t b, int there) { memset(&g_new, 0, sizeof(g_new)); g_new.buttons = b; g_new.connected = (uint8_t)there; g_new.timestamp = g_now; if (g_nq < 64) g_q[g_nq++] = g_new; }
static void fresh(int hooks, int32_t core, int pu, int pg)
{
    g_ps_read_t = g_ps_pkt_t = g_ps_own_t = 0; g_ps_down = g_ps_lost = g_ps_seq = 0; g_ps_busy = 0; memset(&g_ps_last, 0, sizeof(g_ps_last));
    for (int i = 0; i < HOOK_GUARD_SLOTS; i++) g_in_pad_tid[i] = 0;
    g_prio[U] = pu; g_prio[G] = pg; g_cur = U; g_inside = -1; g_ready[0] = g_ready[1] = g_busy[0] = g_busy[1] = g_done[0] = g_done[1] = g_nq = g_pad_in = 0; g_wake = -1;
    g_padhook_s = g_padhook_r = hooks; g_padimpl_s = (uintptr_t)lib_state; g_padimpl_r = (uintptr_t)lib_read;
    g_now += 10000000; send(0, 1);
#ifndef OLD
    g_pad_turns = 0; g_pad_prio = -1; pad_turn_init(core);
#endif
    g_setprio = g_lib[0] = g_lib[1] = g_bad = 0;
}
/* every point of the first thread's step, every pair of priorities. How often somebody waited for ever: g_dead[who waits] */
static int orders(int no_prio)
{
    static const int pr[] = { 256, 300, 700, 767 };
    int runs = 0, own = 0;
    g_dead[U] = g_dead[G] = 0;
    for (int first = 0; first < 2; first++) for (g_kind = 0; g_kind < KINDS; g_kind++) for (int reads = 0; reads < 2; reads++)
        for (int a = 0; a < 4; a++) for (int b = 0; b < 4; b++) for (int k = 0, last = 0; !last; k++) {
            volatile int vk = k;
            fresh(1, (int32_t)0x80020001, pr[a], pr[b]);
            if (reads) { g_cur = G; step(G); g_now += 16000; send(0, 1); }   /* the game has read a frame ago. Without: a pause, or its first read */
            g_done[0] = g_done[1] = g_lib[U] = 0; g_no_prio = no_prio; g_point = 0; g_wake = k; g_cur = first; runs++;
            if (!setjmp(g_out)) {
                step(first);
                last = g_point <= vk;                       /* that was behind its last point: every one has been seen */
                if (g_ready[1 - first]) { g_ready[1 - first] = 0; g_cur = 1 - first; step(1 - first); }
                if (!last && (!g_done[U] || !g_done[G])) { printf("a thread did not come to its end: first %d kind %d\n", first, g_kind); return 1; }
                if (g_prio[U] != pr[a] || g_prio[G] != pr[b]) { printf("the priority was %d and is %d\n", pr[a], g_prio[U]); return 1; }
                if (g_bad) { printf("kind %d: the game did not get the library's answer\n", g_kind); return 1; }
                own += g_lib[U];
            }
            g_no_prio = 0;
            if (k > 200) { printf("no end\n"); return 1; }
        }
    printf("%d runs%s: ours waits for ever inside a read of the game %d, the game's inside ours %d; %d reads of our own\n", runs, no_prio ? " without the priority" : "", g_dead[U], g_dead[G], own);
    if (g_dead[U] || g_dead[G]) return 1;
    if (no_prio ? own != 0 : own == 0) { printf("reads of our own: %d\n", own); return 1; }
    return 0;
}
/* what the menu's thread does in ten seconds next to a game that reads the state every frame */
static int ten_seconds(int hooks, int32_t core, int *setprio, int *own, int *own_after)
{
    int made = 0, seen = 0; uint32_t was = 0; int own0 = 0;
    if (setjmp(g_out)) { printf("somebody waits for ever\n"); return 1; }
    fresh(hooks, core, 300, 700); g_kind = STATE;
    for (int t = 0; t < 12000; t++, g_now += 1000) {
        const int down = t % 250 < 40 && t < 10000;
        if (t % 250 == 0 && t < 10000) made++;
        if (t % 4 == 0) send(down ? 0x4000u : 0u, 1);
        if (t % 16 == 3 && t < 10000) { g_cur = G; if (hooks) step(G); else { PadDataRaw p; lib_state(1, &p, 0); } }
        if (t == 1000) own0 = g_lib[U];
        if (t == 10000) { *own = g_lib[U] - own0; own0 = g_lib[U]; }
        if (t % 16 == 7) { g_cur = U; step(U); if (g_menu_got) { seen += (g_menu.buttons & ~was) != 0; was = g_menu.buttons; } }
    }
    *own_after = g_lib[U] - own0; *setprio = g_setprio;
    if (seen != made || g_bad) { printf("%d presses, the menu saw %d; %d wrong answers\n", made, seen, g_bad); return 1; }
    return 0;
}
int main(void)
{
    int sp, own, after, bad = 0;
    bad |= orders(0);
#ifndef OLD
    if (!bad) bad |= orders(1);
    if (bad) return 1;
    if (ten_seconds(1, (int32_t)0x80020001, &sp, &own, &after)) return 1;
    if (own != 0 || after < 100 || sp != 2 * g_lib[U]) { printf("core 6 refused: %d own reads while the game reads, %d after it, %d changes of priority for %d reads\n", own, after, sp, g_lib[U]); return 1; }
    if (ten_seconds(1, 0, &sp, &own, &after)) return 1;
    if (own < 560 || after < 120 || sp) { printf("core 6 given: %d own reads, %d after, %d changes of priority\n", own, after, sp); return 1; }
    if (ten_seconds(0, (int32_t)0x80020001, &sp, &own, &after)) return 1;
    if (own < 560 || after < 120 || sp) { printf("no hooks: %d own reads, %d after, %d changes of priority\n", own, after, sp); return 1; }
#else
    (void)sp; (void)own; (void)after; (void)ten_seconds;
#endif
    return bad;
}
"""


def run(hooks: str, look: str) -> "tuple[int, str]":
    text = PROGRAM
    for name, part in (("STRUCT", STRUCT), ("GUARD", GUARD), ("SHARE", SHARE), ("HOOKS", hooks), ("LOOK", look)):
        text = text.replace(f"@{name}@", part)
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t.exe"
        c.write_text(text, encoding="utf-8")
        r = subprocess.run(["clang", "-std=c11", "-O1", "-Wall", "-Wno-unused", "-Wno-deprecated-declarations", *(["-DOLD"] if OLD else []), str(c), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            return 99, r.stderr[-3000:]
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr


def swap(text: str, a: str, b: str) -> str:
    assert text.count(a) == 1, (a, text.count(a))
    return text.replace(a, b)


rc, out = run(HOOKS, LOOK)
print(out.strip())
fail = rc != 0
if not OLD:
    M = (
        ("no look at who is inside", swap(HOOKS, "if (!__atomic_load_n(&g_in_pad_tid[i], __ATOMIC_ACQUIRE)) continue;", "continue;"), LOOK),
        ("the priority stays as it is", swap(HOOKS, "g_pad_prio < 0 || scePthreadSetprio(scePthreadSelf(), PAD_TURN_PRIO)", "g_pad_prio < 0 || scePthreadSetprio(scePthreadSelf(), g_pad_prio)"), LOOK),
        ("a refused priority does not matter", swap(HOOKS, "if (g_pad_prio < 0 || scePthreadSetprio(scePthreadSelf(), PAD_TURN_PRIO) != 0) return 0;", "scePthreadSetprio(scePthreadSelf(), PAD_TURN_PRIO);"), LOOK),
        ("the priority is not given back", HOOKS, swap(LOOK, "            pad_turn_give();\n", "")),
        ("states do not count as reads", swap(HOOKS, "if (g_pad_turns && handle == g_pad_menu_h) __atomic_store_n(&g_ps_read_t, t, __ATOMIC_RELEASE);", ""), LOOK),
        ("in every title", swap(HOOKS, "    if (core == 0) return;\n", ""), LOOK),
        ("without the hooks too", swap(HOOKS, "g_pad_turns = g_padhook_s && g_padhook_r;", "g_pad_turns = 1;"), LOOK),
    )
    for name, hooks, look in M:
        rc, out = run(hooks, look)
        if rc != 1:
            print(f'FAIL: the broken copy "{name}" gives {rc}\n{out[-600:]}')
            fail = True
    print(f"{len(M)} broken copies")
    if not POLL.index("scePthreadSetaffinity") < POLL.index("pad_turn_init(core);") < POLL.index("for (;;)"):
        print("FAIL: the thread asks for core 6 first, and says what came of it before its first look")
        fail = True
print("test_pad_turn:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
