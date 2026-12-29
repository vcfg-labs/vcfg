#!/usr/bin/env python3
"""mem_note.h: the map of the title's memory in the log after a refusal for want of memory. Runs the real header, on spare.h, against the
DirectMemory model of test_spare.py: what is counted, that a kernel pool does not end it, when it speaks and when it stays silent.
"""
import subprocess
import sys

import host_cc
import test_spare as sp

OUT = sp.ROOT / "build" / "tests" / "mem_note"
PRE = sp.T[:sp.T.index("#define memset(")].replace("#define STAGE(...) snprintf(logt, sizeof(logt), __VA_ARGS__)",
                                         "#define STAGE(...) do { size_t n_ = strlen(logt); snprintf(logt + n_, sizeof(logt) - n_, __VA_ARGS__); strcat(logt, \"\\n\"); } while (0)")
PRE = PRE.replace("static char logt[1024];", "static char logt[16384];")
T = PRE + r"""
static char g_inert_reason[32];
static uint32_t g_flips = 200, g_vo_submit_flips, g_bw = 1920, g_bh = 1080;
static int g_ngame = 2, g_scan_lin = 0, tail = 1, arena = 1;
static struct { uint32_t format, tilingMode; } g_attr = { 0x80000000u, 0 };
static size_t dm_avail(size_t a) { return 0x30000; }
static size_t mp_flex_av(void) { return 0x5000000; }
static size_t scan_surface_stride(void) { return 0x800000; }
static int tail_on(void) { return tail; }
static int arena_on(void) { return arena; }
@HDR@
@NOTE@
#define MB 0x100000ull
#define HAS(s) CHECK(strstr(logt, s))
static uint32_t lines(const char *s) { uint32_t n = 0; for (const char *p = logt; (p = strstr(p, s)); p++) n++; return n; }
int main(void)
{
    static SpMap m; MnRuns r;
    sp_set(m.own, 0, 4); sp_set(m.own, 10, 30); sp_set(m.own, 40, 41); sp_set(m.own, 50, 57); sp_set(m.own, 60, 62); sp_set(m.own, 4090, 4096);
    sp_set(m.used, 12, 14);
    mn_runs(&m, &r);
    CHECK(r.len[0] == 16 && r.at[0] == 14 && r.len[1] == 7 && r.at[1] == 50 && r.len[2] == 6 && r.at[2] == 4090 && r.len[3] == 4 && r.at[3] == 0 && r.total == 38);
    CHECK(mn_memory("INERT: SAFE NO DISPLAY MEM") && mn_memory("INERT: NO MBUF (2)") && mn_memory("INERT: SAFE CANVAS LOWMEM") && mn_memory("INERT: SAFE NO WORK MEM"));
    CHECK(!mn_memory("") && !mn_memory("60FPS NATIVE (FG OFF)") && !mn_memory("INERT: SAFE BUFFERS"));

    /* 512 MB with the display buffers, 1 GB that is not mapped at all, and a kernel pool between the mappings */
    dm_size = 5056 * MB;
    al[0] = (R){ 0, 512 * MB, 3 }; al[1] = (R){ 512 * MB, 1536 * MB, 0 }; nal = 2;
    mp[0] = (R){ 0, 64 * MB, 0 }; mp[1] = (R){ 64 * MB, 65 * MB, 1 }; mp[2] = (R){ 128 * MB, 256 * MB, 0 }; nmp = 3; stats_blocks = 77;
    memnote_io(1); CHECK(!logt[0]);                                   /* nothing was refused */
    strcpy(g_inert_reason, "INERT: SAFE NO DISPLAY MEM");
    memnote_io(1);
    HAS("MEMNOTE 1 of 3, \"INERT: SAFE NO DISPLAY MEM\", frame 200"); HAS("picture 0x800000 for 2 buffers, 1920x1080 format 0x80000000 tiling 0 linear 0; places behind the display buffers: tail and arena");
    HAS("MEMNOTE type 3: 512 MB allocated, 320 MB of it not mapped, largest pieces 0x10000000+256 0x4000000+64 0x0+0 0x0+0 MB\n");
    HAS("MEMNOTE type 0: 1024 MB allocated, 1024 MB of it not mapped, largest pieces 0x20000000+1024 ");
    CHECK(!strstr(logt, "type 10:")); HAS("MEMNOTE pool: 0x00000000 free 77 + 0, used 0 + 0");
    memnote_io(119000000); CHECK(lines("of 3,") == 1);
    memnote_io(121000000); CHECK(lines("of 3,") == 2);
    tail = 0; memnote_io(240000000); CHECK(lines("of 3,") == 2);
    memnote_io(362000000); CHECK(lines("of 3,") == 3); HAS("display buffers: off");
    for (int i = 1; i < 9; i++) memnote_io(362000000ull + i * 400000000ull);
    CHECK(lines("of 3,") == 3 && !own && !unmaps && !waits);
    /* SPARE still ends at a pool, and an unreadable list says so */
    CHECK(spare_walk(&m, 3, 0) && !spare_walk(&m, 3, 1));
    dmq_rc = 5; logt[0] = 0; mn_types(); HAS("MB: the list of allocations is not whole");
    puts(bad ? "FAIL" : "PASS");
    return bad;
}
"""


def main():
    note, bad = sp.read("mem_note.h"), []
    if any(w in note for w in ("MapDirect", "Munmap", "Release", "sceKernelOpen")):
        bad.append("mem_note.h does more than read and log")
    if sp.MAIN.count("        memnote_io(sceKernelGetProcessTime());") != 1:
        bad.append("main.c: the io thread does not call memnote_io once")
    vq = """
static int vq3(uint64_t va, MppVq *q) { OrbisKernelVirtualQueryInfo v; memset(&v, 0, sizeof(v)); const int rc = sceKernelVirtualQuery((void *)(uintptr_t)va, 1, &v, sizeof(v));
    q->start = (uint64_t)(uintptr_t)v.unk01; q->end = (uint64_t)(uintptr_t)v.unk02; q->direct = v.isDirectMemory; q->pooled = v.isPooledMemory; q->type = 3; q->prot = 0x33; return rc; }
#define mpp_ps4_vq vq3
"""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "t.c").write_text(T.replace("@HDR@", sp.HDR + sp.SWAP_OFF).replace("@NOTE@", vq + note), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-Wall", "-Wno-unused", "-o", str(OUT / "t"), str(OUT / "t.c")), check=True)
    r = subprocess.run([str(OUT / "t")], capture_output=True, text=True, env={"ASAN_OPTIONS": "detect_leaks=0"})
    print(r.stdout[-3000:] + r.stderr[-1500:], *bad, sep="\n")
    return 1 if bad or r.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
