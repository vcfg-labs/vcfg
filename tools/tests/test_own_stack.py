#!/usr/bin/env python3
"""The flip and submit hooks when the game calls them from a job fiber with 16 KB of stack (CUSA08034, CUSA08809; own_stack.h).

own_stack.h, os_again and the head of each of the five hooks are the real ones out of main.c. The rest of a hook is a stand-in that takes
as much stack as tools/stack_depth.py measured in the plugin (22024 bytes for a flip) and checks its arguments. The game's fibers lie one behind the other
like in the crash reports, each with the word at its end that libSceFiber looks at when a fiber is left. Without the first line of
the hooks that word is gone after the first flip, and so is the stack below.
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
sys.path.insert(0, str(ROOT / "tools"))
import stack_depth  # noqa: E402

ARGS = {
    "sceGnmSubmitCommandBuffers_hook": "OS_SUBMIT, 0u, count, dcb, dcbSz, ccb, ccbSz, 0u, 0u, 0u, 0",
    "sceGnmSubmitCommandBuffersForWorkload_hook": "OS_SUBMIT_WL, workload, count, dcb, dcbSz, ccb, ccbSz, 0u, 0u, 0u, 0",
    "sceGnmSubmitAndFlipCommandBuffers_hook": "OS_FLIP, 0u, count, dcb, dcbSz, ccb, ccbSz, handle, index, flipMode, flipArg",
    "sceGnmSubmitAndFlipCommandBuffersForWorkload_hook": "OS_FLIP_WL, workload, count, dcb, dcbSz, ccb, ccbSz, handle, index, flipMode, flipArg",
    "sceVideoOutSubmitFlip_hook": "OS_VO_FLIP, 0u, 0u, 0, 0, 0, 0, (uint32_t)handle, (uint32_t)index, mode, arg",
}


def hook(name: str) -> tuple:
    """the signature of a hook and its first statement when that is OS_HERE"""
    m = re.search(r"^(int32_t " + name + r"\([^;{]*\))\n\{\n( *OS_HERE\(.*?\);\n)?", MAIN, re.M | re.S)
    return m.group(1), m.group(2) or ""


def program() -> str:
    protos = "".join(hook(n)[0] + ";\n" for n in ARGS)
    bodies = "".join(f"{hook(n)[0]}\n{{\n{hook(n)[1]}    return body({a});\n}}\n" for n, a in ARGS.items())
    again = re.search(r"^static void OS_ABI os_again\(void \*call\)\n\{\n.*?^\}\n", MAIN, re.M | re.S)
    return C.replace("@PROTOS@", protos).replace("@BODIES@", bodies).replace("@AGAIN@", again.group(0) if again else "")


C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#define LOG_DIR "/data/bb_probe"

/* ---- the console: what is a stack, what the thread was started with, memory */
typedef struct { void *unk01, *unk02; unsigned isStack : 1; } OrbisKernelVirtualQueryInfo;
typedef void *OrbisPthreadAttr;
static uintptr_t k_lo, k_hi;                    /* a mapping the kernel made as a stack */
static uintptr_t t_lo, t_hi;                    /* the attributes of the running thread; 0: the system does not say */
static int n_vq, n_attr, n_map, n_guard, n_open, no_memory, said, slept;
#define MEMORY (8u * 65536u)
#define FIBERS 10
#define FIBER 0x4000u
static uint8_t room[MEMORY + (FIBERS + 2) * FIBER], *memory, *fibers;     /* both on a page of the console, 16 KB */
static int mp_vquery_raw(const void *va, OrbisKernelVirtualQueryInfo *vq)
{
    n_vq++;
    vq->isStack = (uintptr_t)va >= k_lo && (uintptr_t)va < k_hi;
    vq->unk01 = (void *)k_lo; vq->unk02 = (void *)k_hi;
    return 0;
}
static int scePthreadAttrInit(OrbisPthreadAttr *a) { *a = 0; n_open++; return 0; }
static int scePthreadAttrDestroy(OrbisPthreadAttr *a) { (void)a; n_open--; return 0; }
static void *scePthreadSelf(void) { return 0; }
static int scePthreadAttrGet(void *t, OrbisPthreadAttr *a) { (void)t; (void)a; n_attr++; return t_lo ? 0 : (int)0x80020003; }
static int scePthreadAttrGetstack(OrbisPthreadAttr *a, void **p, size_t *n) { (void)a; *p = (void *)t_lo; *n = t_hi - t_lo; return 0; }
static int sceKernelMapFlexibleMemory(void **p, size_t n, int prot, int fl)
{
    (void)prot; (void)fl; n_map++;
    CHECK(n <= MEMORY);
    if (no_memory) return (int)0x8002000C;
    *p = memory;
    return 0;
}
static int sceKernelMprotect(void *p, size_t n, int prot) { CHECK(!prot && n == 0x4000 && !((uintptr_t)p & 0x3fff)); n_guard++; return 0; }
static int sceKernelUsleep(uint32_t us) { (void)us; slept++; return 0; }
static void own_alloc_inc(void) {}
static void own_alloc_dec(void) {}
#define STAGE(...) ((void)said++)
@HEADER@
@PROTOS@
@AGAIN@

/* ---- the rest of a hook */
static struct { int kind; uint32_t workload, count, handle, index, mode; void **dcb, **ccb; uint32_t *ds, *cs; int64_t arg; } want;
static uintptr_t body_sp[8]; static int n_body;
static void (*inside)(void);                    /* the driver, or another thread, while this call is under way */
static volatile uint32_t sink;
static __attribute__((noinline)) void eat(uint32_t bytes, uintptr_t top)
{
    volatile uint8_t a[1000];
    for (uint32_t i = 0; i < sizeof(a); i++) a[i] = 0xAB;
    if (top - (uintptr_t)a < bytes) eat(bytes, top);
    sink += a[bytes % sizeof(a)];
}
static __attribute__((noinline)) int32_t body(int kind, uint32_t workload, uint32_t count, void **dcb, uint32_t *ds, void **ccb, uint32_t *cs, uint32_t handle, uint32_t index, uint32_t mode, int64_t arg)
{
    CHECK(kind == want.kind && workload == want.workload && count == want.count && dcb == want.dcb && ds == want.ds && ccb == want.ccb && cs == want.cs &&
          handle == want.handle && index == want.index && mode == want.mode && arg == want.arg);
    const uintptr_t sp = (uintptr_t)__builtin_frame_address(0);
    body_sp[n_body++ & 7] = sp;
    void (*in)(void) = inside;
    inside = 0;
    if (in) in();
    eat(kind == OS_SUBMIT || kind == OS_SUBMIT_WL ? 6712 - 1528 : 22024 - 848, sp);      /* tools/stack_depth.py */
    return (int32_t)(0x1000 + kind);
}
@BODIES@
static int32_t call(int kind)
{
    static void *d[2], *c[2]; static uint32_t s[2], t[2];
    memset(&want, 0, sizeof(want)); want.kind = kind;
    if (kind != OS_VO_FLIP) { want.count = 2; want.dcb = d; want.ccb = c; want.ds = s; want.cs = t; }
    if (kind == OS_SUBMIT_WL || kind == OS_FLIP_WL) want.workload = 77;
    if (kind >= OS_FLIP) { want.handle = 0x4e110100; want.index = 1; want.mode = 5; want.arg = 0x123456789abcll; }
    switch (kind) {
    case OS_SUBMIT:    return sceGnmSubmitCommandBuffers_hook(2, d, s, c, t);
    case OS_SUBMIT_WL: return sceGnmSubmitCommandBuffersForWorkload_hook(77, 2, d, s, c, t);
    case OS_FLIP:      return sceGnmSubmitAndFlipCommandBuffers_hook(2, d, s, c, t, 0x4e110100, 1, 5, 0x123456789abcll);
    case OS_FLIP_WL:   return sceGnmSubmitAndFlipCommandBuffersForWorkload_hook(77, 2, d, s, c, t, 0x4e110100, 1, 5, 0x123456789abcll);
    }
    return sceVideoOutSubmitFlip_hook(0x4e110100, 1, 5, 0x123456789abcll);
}

/* ---- the game's fibers: 16 KB each, one behind the other */
static const uint64_t word = 0x7149f2ca7149f2caull;
static __attribute__((noinline)) void on(void *top, void (__attribute__((sysv_abi)) *f)(void *), void *arg)
{
    __asm__ volatile("movq %%rsp, %%rbx\n\tmovq %1, %%rsp\n\tcallq *%2\n\tmovq %%rbx, %%rsp" : "+D"(arg) : "r"(top), "r"(f)
        : "rax", "rbx", "rcx", "rdx", "rsi", "r8", "r9", "r10", "r11", "cc", "memory", "xmm0", "xmm1", "xmm2", "xmm3", "xmm4", "xmm5", "xmm6", "xmm7",
          "xmm8", "xmm9", "xmm10", "xmm11", "xmm12", "xmm13", "xmm14", "xmm15");
}
static void begin(void)
{
    memset(fibers, 0x5A, FIBERS * FIBER);
    for (int i = 0; i < FIBERS; i++) memcpy(fibers + i * FIBER, &word, 8);
    t_lo = 0x7eedc0000; t_hi = 0x7eedd0000;      /* the worker's own stack is somewhere else */
}
static int whole(int used)                       /* every end word is there, and the stack below the used ones was not touched */
{
    for (int i = 0; i < FIBERS; i++) if (memcmp(fibers + i * FIBER, &word, 8)) return 0;
    for (uint32_t k = 8; k < FIBER; k++) if (fibers[(FIBERS - 1 - used) * FIBER + k] != 0x5A) return 0;
    return 1;
}
static int32_t job_rc; static int job_kind; static volatile uint32_t job_sum;
static void __attribute__((sysv_abi)) job(void *p)   /* the game is about 1.5 KB deep when it flips */
{
    volatile uint32_t mine[350];
    for (uint32_t i = 0; i < 350; i++) mine[i] = i * 3u;
    const int32_t r = call(job_kind);
    for (uint32_t i = 0; i < 350; i++) CHECK(mine[i] == i * 3u);
    *(int32_t *)p = r;
}
static int32_t from_fiber(int i, int kind) { int32_t r = 0; job_kind = kind; on(fibers + (FIBERS - i) * FIBER, job, &r); return r; }
static int ours(uintptr_t sp) { return sp >= (uintptr_t)memory && sp < (uintptr_t)memory + MEMORY; }

static int next, deep_seen;
static void again_from_fiber(void) { if (next < 6) { const int i = next++; if (next < 6) inside = again_from_fiber; CHECK(from_fiber(i, OS_SUBMIT) == 0x1000 + OS_SUBMIT); want.kind = -1; } deep_seen++; }
static void driver(void) { const int n = n_body; CHECK(call(OS_SUBMIT) == 0x1000 + OS_SUBMIT); CHECK(body_sp[(n - 1) & 7] - body_sp[n & 7] < 4096); }
#ifdef OS_NEED
static uintptr_t crash_from, crash_out;
static void crash(void) { crash_from = os_from((uintptr_t)__builtin_frame_address(0)); crash_out = os_from((uintptr_t)fibers); }
#endif

int main(int argc, char **argv)
{
    const int t = argc > 1 ? atoi(argv[1]) : 0;
    const uintptr_t here = (uintptr_t)&t;
    k_lo = here - 0x40000; k_hi = here + 0x4000;                                   /* the thread this runs on */
    fibers = (uint8_t *)(((uintptr_t)room + 0x3fff) & ~(uintptr_t)0x3fff); memory = fibers + FIBERS * FIBER;
    begin();
    if (t == 1)                                                                     /* every hook, twice */
        for (int k = 0; k < 10; k++) {
            const int kind = (k + OS_FLIP) % 5;
            CHECK(from_fiber(0, kind) == 0x1000 + kind);
            CHECK(whole(1));
            CHECK(ours(body_sp[k & 7]) && n_map == 1 && n_guard == 4 && !n_open);
        }
    if (t == 2) { inside = driver; const int32_t r = from_fiber(0, OS_FLIP); CHECK(whole(1)); CHECK(r == 0x1000 + OS_FLIP && n_body == 2 && ours(body_sp[1])); }
#ifdef OS_NEED
    if (t == 3) {                                                                   /* a thread with a usual stack: asked once, never moved */
        for (int k = 0; k < 1000; k++) CHECK(call(k % 5) == 0x1000 + k % 5 && !ours(body_sp[k & 7]));
        CHECK(n_vq == 1 && !n_attr && !n_map && !g_os_runs && !g_os_without && !g_os_pool && said == 1);
    }
    if (t == 4) {                                                                   /* the stack is the game's memory, but the thread's own (CUSA03745) */
        t_lo = (uintptr_t)fibers; t_hi = t_lo + FIBERS * FIBER;
        CHECK(from_fiber(0, OS_FLIP) == 0x1000 + OS_FLIP && !ours(body_sp[0]) && n_attr == 1 && !n_map);
        CHECK(from_fiber(1, OS_FLIP) == 0x1000 + OS_FLIP && n_attr == 1 && n_vq == 1);
        begin(); t_lo = (uintptr_t)fibers + 8 * FIBER; t_hi = (uintptr_t)fibers + FIBERS * FIBER;   /* 32 KB, and 4 of the last 28 are gone */
        memset(g_os_ok, 0, sizeof(g_os_ok));
        CHECK(from_fiber(1, OS_FLIP) == 0x1000 + OS_FLIP && ours(body_sp[2]) && whole(2));
    }
    if (t == 5) {                                                                   /* six at once: four stacks, the others stay where they are (a submit fits there) */
        inside = again_from_fiber;
        CHECK(from_fiber(9, OS_SUBMIT) == 0x1000 + OS_SUBMIT);
        int n = 0;
        for (int i = 0; i < n_body; i++) n += ours(body_sp[i]);
        CHECK(n_body == 7 && n == 4 && g_os_runs == 4 && g_os_without == 3 && n_map == 1);
        for (int i = 0; i < OS_SLOTS; i++) CHECK(!g_os_busy[i] && !g_os_from[i]);
    }
    if (t == 6) {                                                                   /* no memory: as before, and not tried again */
        no_memory = 1;
        for (int k = 0; k < 3; k++) CHECK(from_fiber(0, OS_SUBMIT) == 0x1000 + OS_SUBMIT && !ours(body_sp[k]));
        CHECK(n_map == 1 && g_os_without == 3 && whole(1));
    }
    if (t == 7) {                                                                   /* the crash handler finds the way back */
        inside = crash;
        CHECK(from_fiber(0, OS_FLIP) == 0x1000 + OS_FLIP);
        CHECK(crash_from > (uintptr_t)fibers + 9 * FIBER && crash_from < (uintptr_t)fibers + 10 * FIBER && !crash_out && !os_from((uintptr_t)memory + 60000));
    }
    if (t == 8) { os_boot("0"); for (int k = 0; k < 3; k++) from_fiber(0, OS_SUBMIT); CHECK(!n_vq && !n_attr && !n_map && !g_os_runs); }
    if (t == 9) { os_boot("all"); inside = driver; CHECK(call(OS_FLIP) == 0x1000 + OS_FLIP && ours(body_sp[0]) && g_os_runs == 1 && !os_fits(here)); }
    if (t == 10) {                                                                  /* the system does not say what the stack is: as before, asked once there */
        t_lo = 0;
        for (int k = 0; k < 5; k++) CHECK(from_fiber(0, OS_SUBMIT) == 0x1000 + OS_SUBMIT && !ours(body_sp[k]));
        CHECK(n_attr == 1 && !n_map && !g_os_runs && !n_open);
    }
    if (t == 11) {                                                                  /* more threads than the table holds */
        for (int i = 1; i <= 40; i++) os_short(k_lo + OS_NEED + 0x100u * (unsigned)i);
        CHECK(from_fiber(0, OS_FLIP) == 0x1000 + OS_FLIP && ours(body_sp[0]) && whole(1));
    }
#endif
    printf("ok\n");
    return 0;
}
"""

LISTING = """
0000000000001000 <a_hook>:
    1000:      \tpushq\t%rbp
    1001:      \tmovq\t%rsp, %rbp
    1004:      \tpushq\t%rbx
    1005:      \tandq\t$-32, %rsp
    1009:      \tsubq\t$256, %rsp                # imm = 0x100
    1010:      \tcallq\t0x2000 <middle>
    1015:      \tcallq\t*%rax
    1017:      \tje\t0x1030 <a_hook+0x30>
    1020:      \tretq

0000000000002000 <middle>:
    2000:      \tsubq\t$0x18, %rsp
    2004:      \tcallq\t0x3000 <deep>
    2009:      \tcallq\t0x1000 <a_hook>
    200e:      \tjmp\t0x4000 <flat>

0000000000003000 <deep>:
    3000:      \tsubq\t$1000, %rsp
    3007:      \tretq

0000000000004000 <flat>:
    4000:      \tretq
"""


class OwnStack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if not cc:
            raise unittest.SkipTest("no C compiler")
        cls.dir = tempfile.TemporaryDirectory()
        c, cls.exe = pathlib.Path(cls.dir.name, "t.c"), {}
        header = SRC / "own_stack.h"
        kinds = "" if header.exists() else "enum { OS_SUBMIT, OS_SUBMIT_WL, OS_FLIP, OS_FLIP_WL, OS_VO_FLIP };\n"
        c.write_text(program().replace("@HEADER@", header.read_text(encoding="utf-8").replace("#pragma once\n", "") if header.exists() else kinds), encoding="utf-8")
        for o in ("-O0", "-O2"):
            cls.exe[o] = pathlib.Path(cls.dir.name, f"t{o}.exe")
            r = subprocess.run([cc, o, "-w", "-Werror=implicit-function-declaration", "-o", str(cls.exe[o]), str(c)], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr[:4000]

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def run_case(self, n: int):
        for o, exe in self.exe.items():
            r = subprocess.run([str(exe), str(n)], capture_output=True, text=True, timeout=20)
            self.assertEqual((o, r.returncode, r.stdout.strip()), (o, 0, "ok"))

    def test_the_end_of_the_fiber_survives_every_hook(self): self.run_case(1)
    def test_the_driver_calls_our_hook_from_inside(self): self.run_case(2)
    def test_a_usual_thread_is_never_moved(self): self.run_case(3)
    def test_a_thread_with_a_stack_from_the_game(self): self.run_case(4)
    def test_more_calls_at_once_than_stacks(self): self.run_case(5)
    def test_no_memory(self): self.run_case(6)
    def test_the_crash_handler_finds_the_caller(self): self.run_case(7)
    def test_switched_off(self): self.run_case(8)
    def test_switched_on_for_all(self): self.run_case(9)
    def test_the_system_does_not_say(self): self.run_case(10)
    def test_more_threads_than_the_table(self): self.run_case(11)

    def test_first_thing_in_each_hook(self):
        for name in stack_depth.MOVED:
            self.assertRegex(hook(name)[1], r"^    OS_HERE\(OS_", name)

    def test_depth_of_a_listing(self):
        table = stack_depth.frames(LISTING.splitlines())
        deep = stack_depth.deepest(table)
        # return address 8, two pushes 16, 256, up to 24 for the alignment; middle 8 + 24, deep 8 + 1000. The way back into a_hook counts once.
        self.assertEqual(deep["a_hook"], (8 + 16 + 256 + 24 + 32 + 1008, ("a_hook", "middle", "deep")))
        self.assertEqual(deep["middle"][1][:2], ("middle", "deep"))
        self.assertTrue(table["a_hook"][2])
        self.assertEqual(deep["flat"], (8, ("flat",)))

    def test_the_build_checks_the_depth(self):
        self.assertIn("tools/stack_depth.py\", \"$out/vcfg_classic.elf\", '--objdump', \"$ll/llvm-objdump.exe\", '--check')", (ROOT / "classic" / "build.ps1").read_text(encoding="utf-8"))
        self.assertEqual((ROOT / "tools" / "docker-build" / "build_inner.sh").read_text(encoding="utf-8").count('tools/stack_depth.py" "$B'), 2)
        self.assertGreater(stack_depth.limit(), 22024)


if __name__ == "__main__":
    unittest.main()
