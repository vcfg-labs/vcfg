#!/usr/bin/env python3
"""boot-<TITLE>.txt: the title's own memory calls that worked may not fill the whole file (classic/source/boot_stage.h).

CUSA05571 takes its memory in 2 MB pieces: 600 lines were used up at 2.3 s, before its first frame, and the line that says
whether frame generation runs was missing (180 of 2147 tester logs, 24.12.2026). The launcher reads a log without a frame
number above 0 as "the update broke the start" and offers a rollback. The real header is compiled and run here.
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"

HOST = r'''
#include <stdint.h>
#include <stdlib.h>
#define LOG_DIR "/l"
static char g_title_id[16] = "CUSA00001";
static uint32_t g_flips, g_vo_submit_flips;
static void vs_note_stage(const char *s) { (void)s; }
#define BLOG(...) ((void)0)
static uint64_t sceKernelGetProcessTime(void) { static uint64_t t; return t += 1000; }
static int scePthreadGetthreadid(void) { return 1; }
static int next_fd = 5, last_closed, last_written;
static int sceKernelOpen(const char *p, int f, int m) { (void)p; (void)m; return f ? next_fd++ : -1; }
static int sceKernelClose(int fd) { last_closed = fd; return 0; }
static int sceKernelRename(const char *a, const char *b) { (void)a; (void)b; return 0; }
static int sceKernelMkdir(const char *a, int m) { (void)a; (void)m; return 0; }
static long sceKernelWrite(int fd, const void *b, size_t n);
#include "boot_stage.h"
static long sceKernelWrite(int fd, const void *b, size_t n) { last_written = fd; fwrite(b, 1, n, stdout); return (long)n; }
int main(void)
{
    STAGE("plugin_load enter: title=%s", g_title_id);
    for (int i = 0; i < 2000; i++) {
        STAGE("game AllocateDirectMemory(len=0x%x align=0x%x type=%d range=0x0..0x1) = 0x%08x phys=0x%x caller=%p", 0x200000, 0, 0, 0u, i, (void *)0x40);
        STAGE("game MapDirectMemory(phys=0x%x len=0x%x) = 0x%08x va=%p caller=%p", i, 0x200000, 0u, (void *)0x10, (void *)0x40);
        if (i == 1500) STAGE("game AllocateDirectMemory(len=0x%x align=0x0 type=0 range=0x0..0x1) = 0x%08x phys=0x0 caller=%p", 0x700000, 0x80020023u, (void *)0x40);
        if (i == 1600) STAGE("game MapDirectMemory(phys=0x1 len=0x2) = 0x00000000 va=%p (shaved) caller=%p", (void *)1, (void *)2);
    }
    STAGE("game VideoOutOpen(user=%d bus=%d index=%d param=%p) = %d", 255, 0, 0, (void *)0, 1);
    STAGE("game VideoOutClose done = 0x%08x", 0u);
    g_boot_lock = 1;   /* another thread is in the middle of its line for longer than we wait */
    int shared = g_boot_fd;
    STAGE("beside the lock");
    int own_fd = last_written != shared && last_closed == last_written && g_boot_fd == shared && g_boot_lock == 1;
    g_boot_lock = 0;
    STAGE("with the lock again: %s", own_fd && last_written != shared ? "own descriptor" : "SHARED");
    if (last_written != shared) STAGE("the shared one was lost");
    g_flips = 120;
    STAGE("LADDER step 2 (netpool): canvas in external physhm pool");
    for (int i = 0; i < 1000; i++) STAGE("some other line %d", i);
    return 0;
}
'''

fails = 0


def check(name, ok):
    global fails
    print(("PASS  " if ok else "FAIL  ") + name)
    fails += not ok


cc = shutil.which("clang") or shutil.which("gcc") or shutil.which("cc")
if not cc:
    print("SKIP: no host compiler")
    sys.exit(0)
with tempfile.TemporaryDirectory() as d:
    d = pathlib.Path(d)
    (d / "h.c").write_text(HOST, encoding="utf-8")
    exe = d / "h.exe"
    subprocess.run([cc, "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                    "-I", str(SRC), "-o", str(exe), str(d / "h.c")], check=True)
    out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.splitlines()

routine = [l for l in out if "] game " in l and " = 0x00000000 " in l and "(shaved" not in l]
check("300 memory calls that worked are listed, no more", len(routine) == 300)
check("the line after them says so, once", sum("from here on only the refused ones are listed" in l for l in out) == 1)
check("a refused call is listed however late", any("0x80020023" in l for l in out))
check("a call we changed ourselves is listed however late", any("(shaved" in l for l in out))
check("the game's VideoOut lines are no memory calls", any("VideoOutOpen" in l for l in out) and any("VideoOutClose done" in l for l in out))
check("the decision at frame 120 is in the file", any(re.search(r" f:120\] LADDER step 2", l) for l in out))
check("the file still ends at 600 lines", len(out) == 601 and out[-1] == "(boot stage limit reached)")
check("a line beside a held lock goes through a descriptor of its own", any("beside the lock" in l for l in out) and any("own descriptor" in l for l in out) and not any("was lost" in l for l in out))
print("8 checks, %d failed" % fails)
sys.exit(1 if fails else 0)
