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
 6. source guards: only syscalls 3/4/5/6/20/591/594; no exit (1), no sockets, no fork; entry realigns the stack and
    returns; the raw .bin starts with the entry.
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
assert nums == [3, 4, 5, 6, 20, 202, 591, 594], nums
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
static int m_init(void) { n_init++; return 0; }
static int m_launch(const char *t, const char **argv, void *p)
{ n_launch++; ASSERT(argv == NULL); strncpy(g_l_title, t, 15); memcpy(g_l_blk, p, 24); return 0x60000123; }
static int m_appid(const char *t) { n_appid++; ASSERT(strlen(t) == 9); return g_running_id; }
static int m_kill(int id) { n_kill++; g_kill_arg = id; return 0; }
static int g_only_sys, g_sk_opt, g_sk_method, g_sk_reason;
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
        if (!strcmp(s, "sceSystemServiceLaunchApp")) { *o = (void *)m_launch; return 0; }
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
    g_logn = 0; g_log[0] = 0; n_init = n_launch = n_appid = n_kill = 0; g_kill_arg = -1;
    ASSERT(vc_main(&OPS) == 0);
}
#define CALLS (n_init + n_launch + n_appid + n_kill)
int main(void)
{
    g_lib_ok = 1; g_miss_launch = 0; g_running_id = 0x60000555;
    /* 1 */
    run("probe\n");
    ASSERT(strstr(g_log, "RESULT VCTL-PROBE-OK") && CALLS == 0);
    ASSERT(strstr(g_log, "init yes, launch yes, appid yes, kill yes") && strstr(g_log, "vctl pid 45"));
    /* 2 */
    run("launch CUSA08519 338610117\n");
    ASSERT(n_launch == 1 && n_init == 1 && n_kill == 0 && n_appid == 0 && !strcmp(g_l_title, "CUSA08519"));
    { uint32_t w[6]; memcpy(w, g_l_blk, 24); ASSERT(w[0] == 24u && w[1] == 338610117u && w[2] == 0 && w[3] == 0 && w[4] == 0 && w[5] == 0); }
    ASSERT(strstr(g_log, "RESULT VCTL-LAUNCHED") && strstr(g_log, "sceLncUtilLaunchApp -> 0x60000123"));
    /* 3 */
    run("kill CUSA08519\r\n");
    ASSERT(n_appid == 1 && n_kill == 1 && g_kill_arg == 0x60000555 && n_launch == 0 && strstr(g_log, "RESULT VCTL-KILLED"));
    g_running_id = (int)0x80940031;
    run("kill CUSA08519");
    ASSERT(n_appid == 1 && n_kill == 0 && strstr(g_log, "RESULT VCTL-NOTRUNNING"));
    run("appid CUSA08519");
    ASSERT(n_appid == 1 && n_kill == 0 && n_launch == 0 && strstr(g_log, "RESULT VCTL-APPID 0x80940031"));
    g_running_id = 0x60000555;
    /* 4 */
    static const char *bad[] = { "reboot", "", "launch cusa08519 1", "launch CUSA085190 1", "launch ../../x 1", "kill CUSA0851",
                                 "launch CUSA08519", "launch CUSA08519 0", "launch CUSA08519 -5", "launch CUSA08519 99999999999",
                                 "kill", "launch  CUSA08519 1", NULL };
    for (int i = 0; bad[i]; i++) { run(bad[i]); ASSERT(CALLS == 0); ASSERT(strstr(g_log, "RESULT VCTL-REFUSED")); }
    run(NULL);
    ASSERT(CALLS == 0 && strstr(g_log, "RESULT VCTL-REFUSED"));
    /* 5 */
    g_lib_ok = 0;
    run("launch CUSA08519 338610117");
    ASSERT(CALLS == 0 && strstr(g_log, "RESULT VCTL-NOLIB"));
    g_lib_ok = 1; g_miss_launch = 1;
    run("launch CUSA08519 338610117");
    ASSERT(n_launch == 0 && n_kill == 0 && strstr(g_log, "RESULT VCTL-NOSYM") && strstr(g_log, "launch no"));
    /* 7. the console's case: only the sceSystemService* names resolve */
    g_miss_launch = 0; g_only_sys = 1; g_running_id = 0x60000777;
    run("probe");
    ASSERT(CALLS == 0 && strstr(g_log, "init no, launch no, appid no, kill no") && strstr(g_log, "sys launch yes, big app id yes, sys kill yes"));
    run("launch CUSA08519 338610117");
    ASSERT(n_launch == 1 && n_init == 0 && !strcmp(g_l_title, "CUSA08519") && strstr(g_log, "sceSystemServiceLaunchApp -> 0x60000123"));
    { uint32_t w[6]; memcpy(w, g_l_blk, 24); ASSERT(w[0] == 24u && w[1] == 338610117u); }
    run("kill CUSA08519");
    ASSERT(n_appid == 1 && n_kill == 1 && g_kill_arg == 0x60000777 && g_sk_opt == -1 && g_sk_method == 0 && g_sk_reason == 0);
    g_running_id = (int)0x80a10003; run("kill CUSA08519");
    ASSERT(n_kill == 0 && strstr(g_log, "RESULT VCTL-NOTRUNNING"));
    printf("test_vctl: probe / launch / kill / appid, 13 refused commands, missing library and symbol, system-service names: OK\n");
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
    head = binp.read_bytes()[:4]
    assert head == bytes([0x55, 0x48, 0x89, 0xE5]), head.hex()   # push rbp; mov rbp, rsp: the entry is at offset 0
    print(f"vctl.bin: {binp.stat().st_size} bytes, entry at offset 0")
