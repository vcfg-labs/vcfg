#!/usr/bin/env python3
"""The mappings around the address of a crash (debug_hooks.h crash_map_around): the ones below, the one it hits, four above; never more than eight lines."""
import json
import pathlib
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOKS = (ROOT / "classic/source/debug_hooks.h").read_text(encoding="utf-8")
SRC = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { void *unk01, *unk02; int64_t offset; int32_t unk04, memoryType; unsigned isFlexibleMemory : 1, isDirectMemory : 1; char name[32]; } OrbisKernelVirtualQueryInfo;
static int calls, stop_at = -1;
static const uint64_t *M; static int MN;
static int sceKernelVirtualQuery(const void *a, int next, OrbisKernelVirtualQueryInfo *q, size_t n)
{
    (void)n;
    if (++calls == stop_at) return -1;
    for (int i = 0; i < MN; i++) if (M[2 * i + 1] > (uint64_t)(uintptr_t)a && (next || M[2 * i] <= (uint64_t)(uintptr_t)a)) {
        q->unk01 = (void *)(uintptr_t)M[2 * i]; q->unk02 = (void *)(uintptr_t)M[2 * i + 1]; q->unk04 = 0x33; q->isFlexibleMemory = i & 1; q->isDirectMemory = !(i & 1); snprintf(q->name, 32, "m%d", i); return 0;
    }
    return -1;
}
#define crash_write_both(a, b, ...) printf(__VA_ARGS__)
@FN@
int main(void)
{
    static const uint64_t hole[] = { 0x20a0000000, 0x20a0100000, 0x20a4000000, 0x20a4100000, 0x20a4100000, 0x20a4200000, 0x20a5000000, 0x20a5800000, 0x20a5a00000, 0x20a5b00000,
                                     0x20a5b00000, 0x20a5c00000, 0x20a6000000, 0x20a6100000, 0x20a7000000, 0x20a7100000, 0x20a8000000, 0x20a8100000 };
    M = hole; MN = 9; crash_map_around(0, 0, 0x20a5829840); puts("--"); crash_map_around(0, 0, 0x20a5b00010); puts("--");
    calls = 0; crash_map_around(0, 0, 0x10); crash_map_around(0, 0, (uintptr_t)0xffffffffffff0010ull); printf("calls %d\n--\n", calls);
    stop_at = 1; calls = 0; crash_map_around(0, 0, 0x20a5829840); stop_at = -1; puts("--");
    static uint64_t many[2 * 6000]; for (int i = 0; i < 6000; i++) { many[2 * i] = 0x3000000000 + i * 0x4000ull; many[2 * i + 1] = many[2 * i] + 0x4000; }
    M = many; MN = 6000; calls = 0; crash_map_around(0, 0, 0x3000000000 + 5000 * 0x4000ull); printf("calls %d\n", calls);
    return 0;
}
"""


def main() -> None:
    i = HOOKS.index("#define CMAP_BELOW")
    fn = HOOKS[i:HOOKS.index("\n}\n", i) + 3]
    body = HOOKS[HOOKS.index("static void crash_sig_handler(int sig", i):]
    assert body.index("CF_REPORT(fd_c, fd_b, us);") < body.index("crash_map_around(fd_c, fd_b, si_addr);"), "behind the HOLD line: a start reads only 4 KB of the report"
    llvm = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
    with tempfile.TemporaryDirectory() as td:
        c, bc = pathlib.Path(td) / "t.c", pathlib.Path(td) / "t.bc"
        c.write_text(SRC.replace("@FN@", fn), encoding="utf-8")
        subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
        r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=60)
    print(r.stdout)
    a, b, low, none, many = r.stdout.split("--\n")
    marks = lambda t: "".join(l.strip()[0] for l in t.splitlines()[1:])
    assert marks(a) == "-++++" and "0x20a5000000..0x20a5800000 8192K" in a, a   # the hole: the piece that ends below it and the ones above
    assert marks(b) == "--*+++", b
    assert low == "calls 0\n", low
    assert none.strip() == "MAP around the fault address:", none
    assert int(many.split()[-1]) <= 4096 and len(many.splitlines()) <= 10, many
    print("test_crash_map: PASS")


if __name__ == "__main__":
    main()
