#!/usr/bin/env python3
"""POOLSCAN (classic/source/pool_scanout.h, flag LOG_DIR/mempool_scanout): the probe on a model of the pool and of VideoOut.
Whatever fails, nothing of ours stays registered or committed, unless VideoOut itself does not give it back: then the memory stays too. The flag file goes first."""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "pool_scanout"
HDR = (SRC / "pool_scanout.h").read_text(encoding="utf-8")
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
T = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#define LOG_DIR "/d"
typedef struct { uint32_t format, tilingMode, aspectRatio, width, height, pitchInPixel, option, reserved0; uint64_t reserved1; } VoAttr;
typedef struct { uint64_t start, end; int prot, type, flex, direct, pooled, committed; } MppVq;
typedef struct { int32_t a, b, c, d; } MppStats;
typedef int32_t (*MppStatsFn)(MppStats *out, size_t size);
static char logt[8192]; static int bad;
#define STAGE(...) do { size_t n = strlen(logt); snprintf(logt + n, sizeof(logt) - n, __VA_ARGS__); strcat(logt, "\n"); } while (0)
static int flag, nodel, absent, rsv_no, com_no, take, keep, reserved, committed, registered, runs; static uint8_t *mem; static size_t clen;
static int sceKernelOpen(const char *p, int f, int m) { return flag ? 5 : -1; }
static int flag_fd_text(int fd, char *t, size_t cap) { if (fd < 0) return 0; strcpy(t, flag == 2 ? "0" : "1"); return 1; }
static int sceKernelUnlink(const char *p) { if (nodel) return -1; flag = 0; return 0; }
static int32_t f_res(void *a, size_t n, size_t al, int fl, void **o) { runs++; if (rsv_no) return 0x80020016; if (n % 0x200000 || al != 0x200000) bad++; mem = malloc(n); *o = mem; reserved = 1; return 0; }
static int32_t f_com(void *a, size_t n, int ty, int pr, int fl) { if (com_no) return 0x8002000c; if (a != mem || n % 0x10000 || ty != 3 || pr != 0x33) bad++; committed = 1; clen = n; return 0; }
static int32_t f_dec(void *a, size_t n, int fl) { if (!committed || n != clen || registered) bad++; committed = 0; return 0; }
static int32_t f_st(MppStats *s, size_t n) { s->a = 7; return 0; }
static int sceKernelLoadStartModule(const char *n, size_t a, const void *b, int c, void *d, int *e) { return 1; }
static int sceKernelDlsym(int h, const char *n, void **o) { if (absent) return -1; *o = strstr(n, "Reserve") ? (void *)f_res : strstr(n, "PoolCommit") ? (void *)f_com : strstr(n, "Decommit") ? (void *)f_dec : (void *)f_st; return 0; }
static int mpp_ps4_vq(uint64_t v, MppVq *q) { q->pooled = q->committed = 1; return 0; }
static int32_t vo_register_try(int32_t h, int32_t i, void *const *a, int32_t n, const VoAttr *t)
{ if (a[0] != mem || !committed || n != 1 || i < 2) bad++; if (i == 15) return 0x80290010; if (!take || (take == 2 && t->tilingMode == 0)) return 0x80290013; registered = 1; return 3; }
static int32_t sceVideoOutUnregisterBuffers(int32_t h, int32_t s) { if (keep) return 0x80290009; registered = 0; return 0; }
static int sceKernelMunmap(void *p, size_t n) { if (committed || registered) bad++; reserved = 0; free(p); return 0; }
#include "pool_scanout.h"
static int go(int f, int a, int r, int c, int t, int k, int nd, uint32_t w, uint32_t h)
{
    flag = f; absent = a; rsv_no = r; com_no = c; take = t; keep = k; nodel = nd; reserved = committed = registered = runs = 0; logt[0] = 0;
    VoAttr at = { 0x80000000u, 0, 0, w, h, w, 0, 0, 0 };
    psp_note(9, 2, &at);
    return reserved | committed << 1 | registered << 2;
}
#define CHECK(c) do { if (!(c)) { bad++; printf("FAIL line %d: %s\n%s", __LINE__, #c, logt); } } while (0)
int main(int argc, char **argv)
{
    switch (atoi(argv[1])) {   /* psp_note runs once in a process */
    case 0: CHECK(!go(0, 0, 0, 0, 1, 0, 0, 1920, 1080) && !runs); break;
    case 1: CHECK(!go(2, 0, 0, 0, 1, 0, 0, 1920, 1080) && !runs && flag); break;
    case 2: CHECK(!go(1, 0, 0, 0, 1, 0, 0, 1920, 1080) && runs == 1 && !flag && clen == 0x7F0000 && strstr(logt, "at index 14: 0x00000003 TAKEN")); break;
    case 3: CHECK(!go(1, 0, 0, 0, 2, 0, 0, 3840, 2160) && clen == 0x1FB0000 && strstr(logt, "0x80290013 refused") && strstr(logt, "linear 3840x2160 pitch 3840 fmt 0x80000000 tiling 1 at index 14: 0x00000003 TAKEN")); break;
    case 4: CHECK(!go(1, 0, 0, 0, 0, 0, 0, 1920, 1080) && strstr(logt, "munmap: 0x00000000")); break;
    case 5: CHECK(go(1, 0, 0, 0, 1, 1, 0, 1920, 1080) == 7 && strstr(logt, "NOT TAKEN BACK") && !strstr(logt, "decommit")); break;
    case 6: CHECK(!go(1, 1, 0, 0, 1, 0, 0, 1920, 1080) && !runs); break;
    case 7: CHECK(!go(1, 0, 1, 0, 1, 0, 0, 1920, 1080)); break;
    case 8: CHECK(!go(1, 0, 0, 1, 1, 0, 0, 1920, 1080) && strstr(logt, "commit 0x7f0000 type 3 prot 0x33: 0x8002000c")); break;
    case 9: CHECK(!go(1, 0, 0, 0, 1, 0, 1, 1920, 1080) && !runs && strstr(logt, "cannot be deleted")); break;
    }
    const VoAttr at = { 0 }; flag = 1; const int was = runs; psp_note(9, 2, &at); if (runs != was) { bad++; printf("twice\n"); }
    return bad != 0;
}
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    c, bc = OUT / "t.c", OUT / "t.bc"
    c.write_text(T, encoding="utf-8", newline="\n")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-I", str(SRC), "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
    fail = 0
    for i in range(10):
        r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc), str(i)], capture_output=True, text=True)
        if r.returncode:
            print(f"FAIL: case {i}: {r.returncode}\n{r.stdout[-1500:]}{r.stderr[-500:]}")
            fail = 1
    assert MAIN.count("if (rn >= 0 && startIndex == 0) psp_note(handle, bufferNum, attr);") == 1
    assert HDR.index('sceKernelUnlink(LOG_DIR "/mempool_scanout")') < HDR.index("    psp_run(handle, num, attr);"), "the file goes before the run"
    assert not re.search(r"SubmitFlip|SetFlipRate", HDR), "nothing is flipped"
    print("test_pool_scanout:", "FAIL" if fail else "OK")
    return fail


if __name__ == "__main__":
    sys.exit(main())
