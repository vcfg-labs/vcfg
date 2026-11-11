#!/usr/bin/env python3
"""work-notify D: the one-run game profile (classic/source/profile.c on the host with PROF_HOST) and its reader /
replay (tools/profile_read.py).

P1 a synthetic game: 3 submit calls a frame (the third calls an IB; draws read descriptor tables with T#s), at a fixed
   GPU-like address. The game thread only appends entry pointers (nothing while no capture is armed); after a game
   frame is reported the IO thread copies, one entry per frame, every DCB entry, the IB and the tables (deduplicated)
   and 32 raw blocks of the candidate target, for 3 rounds, then stops ('CAPTURE done'); the cap ends the file.
P2 profile_read.py parses it: header / stats text, 3 SUBMITS lists, chunks by kind, nothing marked changed.
P3 profile_read.py --replay walks the captured round with the host pm4scan build at the original addresses: the same
   draws / passes / targets as a walk of the live synthetic frame, the velocity row written and sampled late; --pieces
   runs the gv_scan jump resume over it (DONE).
P4 a buffer rewritten while it is copied is marked CHANGED; the try-lock of the game-thread list drops (counts) a
   contended submit instead of waiting.
"""
import importlib.util
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(cfg["llvm_bin"])
OUT = ROOT / "build" / "tests" / "profile"
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location("profile_read", ROOT / "tools" / "profile_read.py")
PR = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PR)

DRIVER = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#define PROF_HOST 1
#include "profile.c"
#include "pm4scan.h"
extern void exit(int);
__declspec(dllimport) void *__stdcall VirtualAlloc(void *, size_t, unsigned long, unsigned long);
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#define PKT3(op, n) ((3u << 30) | ((((uint32_t)(n)) & 0x3FFFu) << 16) | ((uint32_t)(op) << 8))
static uint64_t tnow = 1000000;
uint64_t prof_now(void) { return tnow; }
int prof_flag_read(char *b, int cap) { (void)b; (void)cap; return -1; }
static FILE *fo;
int prof_open_file(const char *path, const char *old) { (void)path; (void)old; fo = fopen("@OUT@", "wb"); return fo ? 3 : -1; }
int prof_write(int fd, const void *p, size_t n) { (void)fd; return (int)fwrite(p, 1, n, fo); }
void prof_close(int fd) { (void)fd; fclose(fo); fo = 0; }
#define BASE 0x0880000000ull
static uint8_t *mem;
static int mid_flip = 0;
void prof_host_mid(void) { if (mid_flip) ((uint32_t *)mem)[0] ^= 0x5A5A5A5Au; }
static int rd(const void *p, size_t n) { uint64_t a = (uint64_t)(uintptr_t)p; return a >= BASE && a + n <= BASE + (64u << 20); }
static uint32_t *W; static uint32_t nw;
static void ctx(uint32_t off, uint32_t v) { W[nw++] = PKT3(0x69, 1); W[nw++] = off; W[nw++] = v; }
static void sh1(uint32_t off, uint32_t v) { W[nw++] = PKT3(0x76, 1); W[nw++] = off; W[nw++] = v; }   /* split pointers */
static void draw(void) { W[nw++] = PKT3(0x2D, 1); W[nw++] = 3; W[nw++] = 2; }
static void bind_cb(uint64_t base, uint32_t fmt, uint32_t num, uint32_t ah)
{
    ctx(0x202, 1u << 4); ctx(0x08E, 0xFu);
    ctx(0x318, (uint32_t)(base >> 8)); ctx(0x319, 1920u / 8u - 1u); ctx(0x31A, 1920u * ah / 64u - 1u);
    ctx(0x31C, (fmt << 2) | (num << 8)); ctx(0x31D, 14u);
}
static void tsh(uint32_t *t, uint64_t base, uint32_t dfmt, uint32_t nfmt, uint32_t w, uint32_t h, uint32_t tile)
{
    memset(t, 0, 32);
    t[0] = (uint32_t)(base >> 8); t[1] = (uint32_t)((base >> 40) & 0x3Fu) | (dfmt << 20) | (nfmt << 26);
    t[2] = (w - 1u) | ((h - 1u) << 14); t[3] = (tile << 20) | (9u << 28); t[4] = (w - 1u) << 13;
}
#define VEL (BASE + (32u << 20))          /* the 16_16 target lives in the readable range too (raw blocks) */
#define OTHER 0x0890000000ull
static uint64_t ent_a[3]; static uint32_t ent_n[3]; static uint64_t ib_a; static uint32_t ib_n;
static void build(void)
{
    uint32_t *tb = (uint32_t *)(mem + (16u << 20));   /* tables at BASE + 16 MB, 512 B apart */
    for (int i = 0; i < 40; i++) tsh(tb + i * 128, i < 20 ? OTHER : VEL, i < 20 ? 12 : 5, 7, 1920, 1080, 14);
    /* call 0: 30 draws into OTHER, no tables */
    W = (uint32_t *)mem; nw = 0;
    bind_cb(OTHER, 12, 7, 1080);
    for (int d = 0; d < 30; d++) draw();
    ent_a[0] = BASE; ent_n[0] = nw;
    /* call 1: 20 draws into VEL, each reads an OTHER table (pointer in two SET_SH_REG writes) */
    W = (uint32_t *)(mem + 0x100000); nw = 0;
    bind_cb(VEL, 5, 7, 1088);
    for (int d = 0; d < 20; d++) { uint64_t a = BASE + (16u << 20) + (uint64_t)d * 512u; sh1(0x00C, (uint32_t)a); sh1(0x00D, (uint32_t)(a >> 32)); draw(); }
    ent_a[1] = BASE + 0x100000; ent_n[1] = nw;
    /* the IB: 20 draws into OTHER reading VEL late */
    W = (uint32_t *)(mem + 0x300000); nw = 0;
    bind_cb(OTHER + 0x1000000, 12, 7, 1080);
    for (int d = 0; d < 20; d++) { uint64_t a = BASE + (16u << 20) + (uint64_t)(20 + d) * 512u; sh1(0x00C, (uint32_t)a); sh1(0x00D, (uint32_t)(a >> 32)); draw(); }
    ib_a = BASE + 0x300000; ib_n = nw;
    /* call 2: calls the IB */
    W = (uint32_t *)(mem + 0x200000); nw = 0;
    W[nw++] = PKT3(0x3F, 2); W[nw++] = (uint32_t)ib_a; W[nw++] = (uint32_t)(ib_a >> 32) & 0xFFFFu; W[nw++] = ib_n;
    ent_a[2] = BASE + 0x200000; ent_n[2] = nw;
}
static void frame(void)
{
    for (int c = 0; c < 3; c++) { void *p = (void *)(uintptr_t)ent_a[c]; uint32_t sz = ent_n[c] * 4u; prof_submit(1, &p, &sz); }
    prof_flip();
}
int main(void)
{
    mem = (uint8_t *)VirtualAlloc((void *)(uintptr_t)BASE, 64u << 20, 0x3000, 0x04);
    ASSERT(mem == (uint8_t *)(uintptr_t)BASE);
    for (uint32_t i = 0; i < (8u << 20); i += 4) *(uint32_t *)(mem + (32u << 20) + i) = 0x3C003C00u + (i >> 12);
    build();
    prof_set_readable(rd);
    /* no game frame yet: nothing armed, the game thread records nothing */
    for (int f = 0; f < 5; f++) { frame(); prof_io_tick("CUSA99999", "01.00", tnow); tnow += 33333; }
    ASSERT(g_parm == 0 && g_pub.n == 0 && g_pst8 == 1);
    prof_text("HEADER v1: title CUSA99999 ver 01.00 (synthetic)");
    prof_game_frame(70);
    prof_target(VEL, 1920u * 1088u * 4u, "16_16 FLOAT 1920x1080 pitch 1920 allocH 1088 tile 14 bpp 4");
    int f = 0;
    for (; f < 400 && g_round < PROF_ROUNDS; f++) { frame(); prof_io_tick("CUSA99999", "01.00", tnow); tnow += 33333; }
    ASSERT(g_round == PROF_ROUNDS && g_parm == 0);
    printf("P1 3 rounds captured in %d frames, %u bytes, %u IBs / tables queued in the last round, contended %u\n", f, g_pbytes, g_pqn, g_pcont);
    /* P4: a contended submit is dropped, not waited for */
    g_plk = 1; uint32_t c0 = g_pcont; void *p = (void *)(uintptr_t)ent_a[0]; uint32_t sz = 4; prof_submit(1, &p, &sz);
    ASSERT(g_pcont == c0 + 1); g_plk = 0;
    /* P4: CHANGED - a copy whose source differs from what was copied */
    g_pst8 = 1; g_round = 0;
    {
        mid_flip = 1;   /* the game rewrites the buffer between the copy and the check */
        int ok = prof_copy(BASE, 64, PROF_K_DCB, 9, 9);
        ASSERT(ok);
        mid_flip = 0; ((uint32_t *)mem)[0] ^= 0x5A5A5A5Au;
    }
    char s[256]; prof_stats(s, sizeof(s)); prof_text(s);
    prof_end("test end");
    printf("P4 contended submit dropped (counted); file closed\n");
    return 0;
}
"""


def run_driver(path: pathlib.Path) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / "drv.c", OUT / "drv.bc"
    src.write_text(DRIVER.replace("@OUT@", str(path).replace("\\", "/")), encoding="utf-8")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w",
                    "-I", str(SRC), "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", "--dlopen=kernel32.dll", str(bc)],
                       capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-5000:], r.stderr[-3000:])
        raise SystemExit(f"profile driver: exit {r.returncode}")
    return r.stdout


def main() -> None:
    prof = OUT / "profile-CUSA99999-01.00.bin"
    OUT.mkdir(parents=True, exist_ok=True)
    print(run_driver(prof), end="")
    pr = PR.parse(prof)
    PR.summary(pr, False)
    assert len(pr["submits"]) == 3 and all(len(s["entries"]) == 3 for s in pr["submits"])
    kinds = {}
    for c in pr["chunks"]:
        if c["call"] != 9:   # P4's own copy
            kinds.setdefault((c["round"], c["kind"]), []).append(c)
    for rnd in range(3):
        assert len(kinds[(rnd, 0)]) == 3, rnd
        assert len(kinds.get((rnd, 3), [])) == 32, rnd
        assert all(not (c["flags"] & 1) for c in kinds[(rnd, 0)])
    assert len(kinds[(0, 1)]) == 1 and len(kinds[(0, 2)]) == 40      # the IB and every table once (dedupe after)
    assert (1, 1) not in kinds and (1, 2) not in kinds                # already copied: not again
    assert any(s.startswith("HEADER v1") for _, s in pr["text"]) and any(s.startswith("STATS frames") for _, s in pr["text"])
    assert pr["end"] and pr["end"][1] == "test end"
    ch = [c for c in pr["chunks"] if c["call"] == 9]
    assert ch and ch[0]["flags"] & 1, "a rewritten buffer is marked CHANGED"
    print("P2 parsed: 3 SUBMITS lists of 3 entries, DCB / IB / table / target chunks, the IB and 40 tables once, "
          "a rewritten copy marked CHANGED")
    out = PR.replay(pr, 0, 0)
    print(out, end="")
    assert "frame: 3 calls, 3 entries, 1 IBs (0 unreadable), 70 draws" in out, out
    vel = [l for l in out.splitlines() if "0882000000" in l]
    assert vel and "16_16" in vel[0], out
    assert " ps 20 " in vel[0] or "ps 20 cs" in vel[0], vel
    out2 = PR.replay(pr, 0, 40)
    assert "pieces: DONE" in out2 and "jumped 1" in out2, out2[-2000:]
    tail = out2[out2.index("pieces: DONE"):]
    assert "0882000000 16_16  FLOAT 1920x1080 pitch 1920 allocH 1088" in tail and "w   20" in tail, tail
    print("P3 replay at the original addresses: 3 calls, the IB followed, 70 draws, the 16_16 row written and sampled; "
          "the jump resume over the captured frame: DONE")
    print("test_profile: OK")


if __name__ == "__main__":
    main()
