#!/usr/bin/env python3
"""vctl (tools/vctl/vctl.c): host tests of the one-command console control payload.

The real core runs on the host with mocked syscalls (open/read/write/close/getpid, dynlib load 594, dlsym 591) and
mocked launch-service functions:
 1. probe: resolves the four functions, calls none of them, RESULT VCTL-PROBE-OK.
 2. launch CUSA08519 338610117: one sceLncUtilLaunchApp call with the title, a 24-byte block {24, uid, 0, 0, 0}.
 3. kill of a running title: GetAppId then KillApp with that id; of a title that is not running: KillApp never called.
 4. refused without any call: unknown verb, a bad title id (lower case, too long, path characters), launch without
    a user id, an empty or missing command file.
 5. the library cannot be loaded / a symbol is missing: logged, nothing called, returns.
 6. source guards: only syscalls 3/4/5/6/10/20/202/591/593/594; no exit (1), no sockets, no fork; entry realigns the
    stack and returns; the raw .bin starts with the entry.
 9. a command file that cannot be removed: nothing is called (it would be executed again by the next run).
 8. review fixes of 2026-11-18: the command file is removed once read; every answer ends with 'END <req>'; kill closes
    only the app id given by the run (another id in front: nothing closed); a refused initializer ends the run with
    nothing called; the byte-pattern search reads only inside an executable segment the kernel reported (no module
    info / a segment too short / not executable: no search); lines with extra fields or text after the line: refused.
"""
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = (ROOT / "tools" / "vctl" / "vctl.c").read_text(encoding="utf-8")
OUT = ROOT / "build" / "tests" / "vctl"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])

a = SRC.index("/* vctl core */")
b = SRC.index("/* end vctl core */")
CORE = SRC[a:b]

# 6. source guards
nums = sorted({int(n) for n in re.findall(r"VC_SYS\((\d+),", CORE)})
assert nums == [3, 4, 5, 6, 10, 20, 202, 591, 593, 594], nums
tail = SRC[b:]
assert "force_align_arg_pointer" in tail and "noreturn" not in SRC
for bad in ("socket", "fork", "/dev/", "exit("):
    assert bad not in CORE, bad

C = r'''
#define VC_HOST_TEST 1
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define ASSERT(x) do { if (!(x)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
''' + CORE + r'''
static char g_cmd[128]; static int g_cmd_ok, g_cmd_read;
static char g_log[4096]; static int g_logn;
static int g_lib_ok, g_miss_launch;
static int n_init, n_launch, n_appid, n_kill, g_running_id, g_kill_arg;
static char g_l_title[16]; static unsigned char g_l_blk[24];
static int g_init_ret, g_unlink_fail, g_mi_past;
static int m_init(void) { n_init++; return g_init_ret; }
static int m_launch(const char *t, const char **argv, void *p)
{ n_launch++; ASSERT(argv == NULL); strncpy(g_l_title, t, 15); memcpy(g_l_blk, p, 24); return 0x60000123; }
static int m_appid(const char *t) { n_appid++; ASSERT(strlen(t) == 9); return g_running_id; }
static int m_kill(int id) { n_kill++; g_kill_arg = id; return 0; }
static int g_only_sys, g_sk_opt, g_sk_method, g_sk_reason, n_unlink, g_mi_ok, g_fake_code, g_seg_prot = 5;
static unsigned char g_code[0x4000]; static uint32_t g_seg_size = sizeof(g_code);
static int m_big(void) { n_appid++; return g_running_id; }
static int m_sk(int id, int opt, int method, int reason) { n_kill++; g_kill_arg = id; g_sk_opt = opt; g_sk_method = method; g_sk_reason = reason; return 0; }
static int64_t msys(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err)
{
    (void)a4; (void)a5; (void)a6;
    *err = 0;
    switch (n) {
    case 20: return 45;
    case 202: *err = 1; return -1;
    case 5:
        if (!strcmp((const char *)a1, "/data/bb_probe/vctl.txt")) { ASSERT(a2 == 0x601); return 7; }
        if (!strcmp((const char *)a1, "/data/bb_probe/vctl_cmd.txt")) { if (!g_cmd_ok) { *err = 2; return -1; } g_cmd_read = 0; return 8; }
        ASSERT(0); return -1;
    case 3: {
        ASSERT(a1 == 8);
        if (g_cmd_read) return 0;
        size_t l = strlen(g_cmd); if (l > (size_t)a3) l = (size_t)a3;
        memcpy((void *)a2, g_cmd, l); g_cmd_read = 1; return (int64_t)l; }
    case 4: ASSERT(a1 == 7); ASSERT(g_logn + a3 < (int64_t)sizeof(g_log)); memcpy(g_log + g_logn, (void *)a2, (size_t)a3); g_logn += (int)a3; g_log[g_logn] = 0; return a3;
    case 6: return 0;
    case 10: ASSERT(!strcmp((const char *)a1, "/data/bb_probe/vctl_cmd.txt")); n_unlink++;
        if (g_unlink_fail) { *err = 13; return -1; }
        g_cmd_ok = 0; return 0;
    case 593: {
        unsigned char *m = (unsigned char *)a2;
        ASSERT(a1 == 147); ASSERT(*(uint64_t *)m == 0x160);
        if (!g_mi_ok) { *err = 22; return -1; }
        const unsigned char *base = g_code; uint32_t one = 1;
        if (g_mi_past) m[0x160] = 0;
        memcpy(m + 0x108, &base, 8); memcpy(m + 0x110, &g_seg_size, 4); memcpy(m + 0x114, &g_seg_prot, 4); memcpy(m + 0x148, &one, 4);
        return 0; }
    case 594:
        if (!strcmp((const char *)a1, "/system/common/lib/libSceLncUtil.sprx")) { *err = 2; return -1; }
        ASSERT(!strcmp((const char *)a1, "/system/common/lib/libSceSystemService.sprx"));
        if (!g_lib_ok) { *err = 2; return -1; }
        *(int *)a3 = 147; return 0;
    case 591: {
        ASSERT(a1 == 147);
        const char *s = (const char *)a2; void **o = (void **)a3;
        if (g_only_sys && !strncmp(s, "sceLncUtil", 10)) { *err = 3; return -1; }
        if (!strcmp(s, "sceLncUtilInitialize")) { *o = (void *)m_init; return 0; }
        if (!strcmp(s, "sceLncUtilLaunchApp")) { if (g_miss_launch) { *err = 3; return -1; } *o = (void *)m_launch; return 0; }
        if (!strcmp(s, "sceLncUtilGetAppId")) { *o = (void *)m_appid; return 0; }
        if (!strcmp(s, "sceLncUtilKillApp")) { *o = (void *)m_kill; return 0; }
        if (!strncmp(s, "sceSystemService", 16) && !g_only_sys) { *err = 3; return -1; }
        if (!strcmp(s, "sceSystemServiceLaunchApp")) { *o = g_fake_code ? (void *)(g_code + 0x100) : (void *)m_launch; return 0; }
        if (!strcmp(s, "sceSystemServiceGetAppIdOfBigApp")) { *o = (void *)m_big; return 0; }
        if (!strcmp(s, "sceSystemServiceKillApp")) { *o = (void *)m_sk; return 0; }
        ASSERT(0); return -1; }
    }
    printf("unexpected syscall %lld\n", (long long)n); exit(1);
}
static const VcOps OPS = { msys };
static void run(const char *cmd)
{
    g_cmd_ok = cmd != NULL; if (cmd) strncpy(g_cmd, cmd, sizeof(g_cmd) - 1);
    g_logn = 0; g_log[0] = 0; n_init = n_launch = n_appid = n_kill = n_unlink = 0; g_kill_arg = -1;
    ASSERT(vc_main(&OPS) == 0);
}
#define CALLS (n_init + n_launch + n_appid + n_kill)
int main(void)
{
    g_lib_ok = 1; g_miss_launch = 0; g_running_id = 0x60000555;
    /* 1 */
    run("0000aa01 probe\n");
    ASSERT(strstr(g_log, "RESULT VCTL-PROBE-OK") && CALLS == 0 && n_unlink == 1);
    ASSERT(strstr(g_log, "init yes, launch yes, appid yes, kill yes") && strstr(g_log, "vctl pid 45"));
    ASSERT(strstr(g_log, "req 0000aa01 ") && strstr(g_log, "\nEND 0000aa01\n"));
    /* 2 */
    run("0000aa02 launch CUSA08519 338610117\n");
    ASSERT(n_launch == 1 && n_init == 1 && n_kill == 0 && n_appid == 0 && !strcmp(g_l_title, "CUSA08519"));
    { uint32_t w[6]; memcpy(w, g_l_blk, 24); ASSERT(w[0] == 24u && w[1] == 338610117u && w[2] == 0 && w[3] == 0 && w[4] == 0 && w[5] == 0); }
    ASSERT(strstr(g_log, "RESULT VCTL-LAUNCHED") && strstr(g_log, "sceLncUtilLaunchApp -> 0x60000123") && strstr(g_log, "\nEND 0000aa02\n"));
    /* 3 */
    run("0000aa03 kill CUSA08519 60000555\r\n");
    ASSERT(n_appid == 1 && n_kill == 1 && g_kill_arg == 0x60000555 && n_launch == 0 && strstr(g_log, "RESULT VCTL-KILLED"));
    run("0000aa04 kill CUSA08519 60000556");                 /* another app is in front: nothing closed */
    ASSERT(n_appid == 1 && n_kill == 0 && strstr(g_log, "RESULT VCTL-KILL-REFUSED") && strstr(g_log, "nothing closed"));
    g_running_id = (int)0x80940031;
    run("0000aa05 kill CUSA08519 60000555");
    ASSERT(n_appid == 1 && n_kill == 0 && strstr(g_log, "RESULT VCTL-NOTRUNNING"));
    run("0000aa06 appid CUSA08519");
    ASSERT(n_appid == 1 && n_kill == 0 && n_launch == 0 && strstr(g_log, "RESULT VCTL-APPID 0x80940031"));
    g_running_id = 0x60000555;
    /* the command is consumed: a second run without a new file does nothing */
    g_cmd_ok = 1; strcpy(g_cmd, "0000aa07 kill CUSA08519 60000555"); g_logn = 0; n_kill = n_appid = n_init = n_unlink = 0;
    ASSERT(vc_main(&OPS) == 0 && n_kill == 1 && n_unlink == 1);
    g_logn = 0; g_log[0] = 0; n_kill = n_appid = n_init = 0;
    ASSERT(vc_main(&OPS) == 0 && CALLS == 0 && strstr(g_log, "RESULT VCTL-REFUSED") && strstr(g_log, "\nEND -\n"));
    /* a refused initializer: nothing else is called */
    g_init_ret = (int)0x80940005;
    run("0000aa08 launch CUSA08519 338610117");
    ASSERT(n_init == 1 && n_launch == 0 && n_kill == 0 && n_appid == 0 && strstr(g_log, "RESULT VCTL-INIT-REFUSED"));
    run("0000aa09 kill CUSA08519 60000555");
    ASSERT(n_init == 1 && n_kill == 0 && n_appid == 0 && strstr(g_log, "RESULT VCTL-INIT-REFUSED"));
    g_init_ret = 0;
    /* 4 */
    static const char *bad[] = { "0000aa10 reboot", "", "0000aa10 launch cusa08519 1", "0000aa10 launch CUSA085190 1",
                                 "0000aa10 launch ../../x 1", "0000aa10 kill CUSA0851 60000555", "0000aa10 launch CUSA08519",
                                 "0000aa10 launch CUSA08519 0", "0000aa10 launch CUSA08519 -5", "0000aa10 launch CUSA08519 99999999999",
                                 "0000aa10 kill", "0000aa10 launch  CUSA08519 1",
                                 /* the whole line is checked */
                                 "probe", "kill CUSA08519 60000555", "0000AA10 probe", "0000aa1 probe", "0000aa10 probe x",
                                 "0000aa10 probe ", " 0000aa10 probe", "0000aa10 appid CUSA08519 1", "0000aa10 kill CUSA08519",
                                 "0000aa10 kill CUSA08519 6000055", "0000aa10 kill CUSA08519 0x600005", "0000aa10 kill CUSA08519 80940031",
                                 "0000aa10 kill CUSA08519 00000000", "0000aa10 kill CUSA08519 60000555 x", "0000aa10 launch CUSA08519 12x",
                                 "0000aa10 launch CUSA08519 1 2", "0000aa10 launch ABCD08519 1", "0000aa10 probe\n0000aa11 kill CUSA08519 60000555\n",
                                 "0000aa10 probe\tx", "0000aa10 kill CUSA08519 60000555 and a very long tail that does not fit into the command buffer at all......",
                                 NULL };
    int nbad = 0;
    for (int i = 0; bad[i]; i++, nbad++) { run(bad[i]); if (CALLS != 0 || !strstr(g_log, "RESULT VCTL-REFUSED")) { printf("bad[%d] '%s'\n%s", i, bad[i], g_log); ASSERT(0); } }
    run(NULL);
    ASSERT(CALLS == 0 && strstr(g_log, "RESULT VCTL-REFUSED") && n_unlink == 0);
    /* 5 */
    g_lib_ok = 0;
    run("0000aa20 launch CUSA08519 338610117");
    ASSERT(CALLS == 0 && strstr(g_log, "RESULT VCTL-NOLIB") && strstr(g_log, "\nEND 0000aa20\n"));
    g_lib_ok = 1; g_miss_launch = 1;
    run("0000aa21 launch CUSA08519 338610117");
    ASSERT(n_launch == 0 && n_kill == 0 && strstr(g_log, "RESULT VCTL-NOSYM") && strstr(g_log, "launch no"));
    /* 7. the console's case: only the sceSystemService* names resolve */
    g_miss_launch = 0; g_only_sys = 1; g_running_id = 0x60000777;
    run("0000aa30 probe");
    ASSERT(CALLS == 0 && strstr(g_log, "init no, launch no, appid no, kill no") && strstr(g_log, "sys launch yes, big app id yes, sys kill yes"));
    ASSERT(strstr(g_log, "pattern: not searched") && strstr(g_log, "no code byte read"));   /* a probe never searches */
    run("0000aa31 launch CUSA08519 338610117");
    ASSERT(n_launch == 1 && n_init == 0 && !strcmp(g_l_title, "CUSA08519") && strstr(g_log, "sceSystemServiceLaunchApp -> 0x60000123"));
    { uint32_t w[6]; memcpy(w, g_l_blk, 24); ASSERT(w[0] == 24u && w[1] == 338610117u); }
    run("0000aa32 kill CUSA08519 60000777");
    ASSERT(n_appid == 1 && n_kill == 1 && g_kill_arg == 0x60000777 && g_sk_opt == -1 && g_sk_method == 0 && g_sk_reason == 0);
    run("0000aa33 kill CUSA08519 60000555");                 /* the owner opened something else: its id is not ours */
    ASSERT(n_appid == 1 && n_kill == 0 && strstr(g_log, "RESULT VCTL-KILL-REFUSED"));
    g_running_id = (int)0x80a10003; run("0000aa34 kill CUSA08519 60000777");
    ASSERT(n_kill == 0 && strstr(g_log, "RESULT VCTL-NOTRUNNING"));
    /* 8. the pattern search reads only inside a mapped executable segment (probe only: the bytes are not code) */
    g_fake_code = 1; memset(g_code, 0xCC, sizeof(g_code));
    { unsigned char *f = g_code + 0x100; int32_t rel = 0x1000; f[0x30] = 0xE8; memcpy(f + 0x31, &rel, 4);
      unsigned char *cand = f + 0x30 + 5 + rel; cand[0] = 0x48; cand[1] = 0x89; cand[2] = 0xD1;
      cand[-0x20] = 0x48; cand[-0x1f] = 0x8D; cand[-0x1e] = 0x3D; }
    g_mi_ok = 0; run("0000aa40 scan");
    ASSERT(CALLS == 0 && strstr(g_log, "pattern: not found") && strstr(g_log, "init no, launch no"));
    g_mi_ok = 1; run("0000aa41 scan");
    ASSERT(CALLS == 0 && strstr(g_log, "pattern: found") && strstr(g_log, "init yes, launch yes") && strstr(g_log, "segments 1"));
    ASSERT(strstr(g_log, "RESULT VCTL-SCAN-OK") && strstr(g_log, "sys launch at +0x00000100") && strstr(g_log, " prot 5"));
    run("0000aa45 probe");                                    /* the same console state: a probe reads no code byte */
    ASSERT(CALLS == 0 && strstr(g_log, "pattern: not searched") && strstr(g_log, "init no, launch no") && strstr(g_log, "sys launch at +0x00000100"));
    g_mi_past = 1; run("0000aa46 scan");                      /* the kernel wrote more than the block: layout unknown */
    ASSERT(CALLS == 0 && strstr(g_log, "wrote past the block") && strstr(g_log, "pattern: not found") && strstr(g_log, "RESULT VCTL-SCAN-NOTFOUND"));
    g_mi_past = 0;
    g_seg_size = 0x1100; run("0000aa42 scan");               /* the call target lies outside the segment */
    ASSERT(CALLS == 0 && strstr(g_log, "pattern: not found") && strstr(g_log, "init no, launch no"));
    g_seg_size = 0x140; run("0000aa43 scan");                /* the exported function's own bytes are not all inside */
    ASSERT(CALLS == 0 && strstr(g_log, "pattern: not found"));
    g_seg_size = sizeof(g_code); g_seg_prot = 3; run("0000aa44 scan");   /* a data segment is not code */
    ASSERT(CALLS == 0 && strstr(g_log, "pattern: not found"));
    /* 9. second review: a command file that cannot be removed is not executed even once */
    g_fake_code = 0; g_only_sys = 0; g_mi_ok = 0; g_seg_prot = 5; g_running_id = 0x60000555; g_unlink_fail = 1;
    run("0000aa50 kill CUSA08519 60000555");
    ASSERT(CALLS == 0 && n_unlink == 1 && strstr(g_log, "RESULT VCTL-REFUSED the command file cannot be removed"));
    run("0000aa51 launch CUSA08519 338610117");
    ASSERT(CALLS == 0 && strstr(g_log, "RESULT VCTL-REFUSED") && strstr(g_log, "\nEND 0000aa51\n"));
    g_unlink_fail = 0;
    printf("test_vctl: probe / launch / kill / appid, request ids, one-shot command, expected app id, refused init, "
           "%d refused lines, mapped-segment guard, missing library and symbol, system-service names: OK\n", nbad);
    return 0;
}
'''
OUT.mkdir(parents=True, exist_ok=True)
cf = OUT / "vctl_host.c"
cf.write_text(C, encoding="utf-8")
bc = OUT / "vctl_host.bc"
subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", str(cf), "-o", str(bc)],
               check=True)
subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], check=True)

binp = ROOT / "build" / "vctl" / "vctl.bin"
if binp.exists():
    import hashlib
    rec = binp.with_name("vctl.src.sha256")
    # the binary on disk is the one built from this source (the build writes the source's hash next to it)
    assert rec.exists() and rec.read_text(encoding="ascii").split()[0] == hashlib.sha256((ROOT / "tools" / "vctl" / "vctl.c").read_bytes()).hexdigest(), \
        "build/vctl/vctl.bin was not built from the current tools/vctl/vctl.c: run tools/vctl/build.ps1"
    head = binp.read_bytes()[:4]
    assert head == bytes([0x55, 0x48, 0x89, 0xE5]), head.hex()   # push rbp; mov rbp, rsp: the entry is at offset 0
    print(f"vctl.bin: {binp.stat().st_size} bytes, entry at offset 0")
