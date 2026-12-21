#!/usr/bin/env python3
"""Host tests for HDMI mode safety (overlay/vo_mode_hfr.h, hz_live recovery, privilege lockout)."""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN_C = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
LMAIN_C = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(cfg["llvm_bin"])
OUT = ROOT / "build" / "tests" / "hz_safety"
OUT.mkdir(parents=True, exist_ok=True)


def extract_func(src: str, sig: str) -> str:
    i = src.index(sig)
    b = src.index("{", i)
    depth = 0
    for j in range(b, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise RuntimeError(f"Unclosed function: {sig}")


fn_priv_enter = extract_func(MAIN_C, "static int hz_priv_enter(")
fn_priv_leave = extract_func(MAIN_C, "static void hz_priv_leave(")

TEST_C = r'''
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdarg.h>
#include "vo_mode_hfr.h"

#define ASSERT(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)

struct jailbreak_backup {
    uint64_t cr_paid;
    uint64_t cr_caps[2];
    int tag;
};

static volatile int g_hz_priv_lock = 0;
static volatile int g_hz_priv_broken = 0;
static volatile int g_hz_in_priv = 0;
static int g_jb_rc = 0;
static int g_unjb_rc = 0;
static int g_unjb_calls = 0;
static int g_lg_count = 0;
static int g_stage_count = 0;
static char g_last_lg[256];

static void sceKernelUsleep(unsigned us) { (void)us; }
static int sys_sdk_jailbreak(struct jailbreak_backup *b) {
    if (g_jb_rc != 0) return g_jb_rc;
    b->cr_paid = 0x1234ULL;
    b->cr_caps[0] = 0;
    b->cr_caps[1] = 0;
    b->tag = 42;
    return 0;
}
static int sys_sdk_unjailbreak(struct jailbreak_backup *b) {
    g_unjb_calls++;
    if (b->tag == 42) return g_unjb_rc;
    return 0;
}
static void lg(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_last_lg, sizeof(g_last_lg), fmt, ap);
    va_end(ap);
    g_lg_count++;
}
#define STAGE(...) do { g_stage_count++; } while (0)

''' + fn_priv_enter + "\n" + fn_priv_leave + r'''

static int sim_launcher_recover(const VoHzLiveFile *file_in, int have_file,
                                int32_t pre_grc, const VoModeHfr *pre_cur,
                                int32_t chg_rc, int32_t post_grc, const VoModeHfr *post_cur,
                                int *chg_calls_out, VoModeHfr *sent_rev_out)
{
    int marker_exists = 1;
    *chg_calls_out = 0;
    const VoModeHfr *saved_ptr = (have_file && file_in->has_saved && vo_mode_valid(&file_in->saved_mode)) ? &file_in->saved_mode : NULL;
    int cur_hz = (pre_grc == 0) ? vo_hz_from_code(pre_cur->refresh_rate) : -1;
    if (cur_hz > 0 && cur_hz <= 60) {
        marker_exists = 0;
    } else {
        VoModeHfr rev;
        vo_mode_build_revert60(&rev, saved_ptr, (pre_grc == 0 && vo_mode_valid(pre_cur)) ? pre_cur : NULL);
        *sent_rev_out = rev;
        (*chg_calls_out)++;
        int after_hz = (post_grc == 0) ? vo_hz_from_code(post_cur->refresh_rate) : -1;
        if (chg_rc == 0 && post_grc == 0 && after_hz > 0 && after_hz <= 60)
            marker_exists = 0;
    }
    return marker_exists;
}

int main(void) {
    /* 1. Shared ABI layout checks */
    ASSERT(sizeof(VoModeHfr) == 32);
    ASSERT(offsetof(VoModeHfr, encoding) == 4);
    ASSERT(offsetof(VoModeHfr, depth) == 7);
    ASSERT(offsetof(VoModeHfr, refresh_rate) == 8);
    ASSERT(offsetof(VoModeHfr, resolution) == 16);
    ASSERT(sizeof(VoHzLiveFile) == 48);

    /* 2. vo_hz_from_code distinguishes unknown from 60 */
    ASSERT(vo_hz_from_code(13u) == 120);
    ASSERT(vo_hz_from_code(12u) == 100);
    ASSERT(vo_hz_from_code(3u) == 60);
    ASSERT(vo_hz_from_code(0u) == -1);
    ASSERT(vo_hz_from_code(99u) == -1);

    /* 3. vo_mode_build_revert60 preserves 2160p YUV and 720p */
    VoModeHfr saved4k, rev;
    memset(&saved4k, 0xff, sizeof(saved4k));
    saved4k.size = sizeof(VoModeHfr);
    saved4k.encoding = 2u; saved4k.range = 0u; saved4k.colorimetry = 2u; saved4k.depth = 30u;
    saved4k.refresh_rate = 13u; saved4k.resolution = 15u; saved4k.reserved[0] = 0u;
    vo_mode_build_revert60(&rev, &saved4k, NULL);
    ASSERT(rev.size == 32 && rev.encoding == 2u && rev.range == 0u && rev.colorimetry == 2u && rev.depth == 30u);
    ASSERT(rev.resolution == 15u && rev.refresh_rate == 3u && rev.reserved[1] == 0xffu);

    VoModeHfr cur720 = saved4k;
    cur720.encoding = 1u; cur720.depth = 24u; cur720.resolution = 7u; cur720.refresh_rate = 13u;
    vo_mode_build_revert60(&rev, NULL, &cur720);
    ASSERT(rev.resolution == 7u && rev.refresh_rate == 3u && rev.encoding == 1u);

    /* Fallback only when both saved and cur are invalid */
    vo_mode_build_revert60(&rev, NULL, NULL);
    ASSERT(rev.size == 32 && rev.resolution == 11u && rev.refresh_rate == 3u && rev.encoding == 1u && rev.depth == 24u);

    /* 4. VoHzLiveFile round-trip & corruption rejection */
    VoHzLiveFile hlf, parsed;
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    ASSERT(vo_hz_live_parse(&hlf, sizeof(hlf), &parsed) == 1);
    ASSERT(parsed.active_hz == 120 && parsed.has_saved == 1 && parsed.saved_mode.resolution == 15u);
    ASSERT(vo_hz_live_parse("120\n", 4, &parsed) == 0);
    hlf.magic ^= 1u;
    ASSERT(vo_hz_live_parse(&hlf, sizeof(hlf), &parsed) == 0);

    /* 5. Launcher recovery: already 60 Hz -> 0 mode switches, marker removed */
    VoModeHfr cur60 = cur720; cur60.refresh_rate = 3u;
    VoModeHfr sent; int chg_calls = 0;
    ASSERT(sim_launcher_recover(NULL, 0, 0, &cur60, 0, 0, &cur60, &chg_calls, &sent) == 0);
    ASSERT(chg_calls == 0);

    /* 6. Launcher recovery: ChangeOutputMode3 fails -> marker KEPT */
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, -1, 0, &cur720, &chg_calls, &sent) == 1);
    ASSERT(chg_calls == 1 && sent.resolution == 15u && sent.refresh_rate == 3u);

    /* 7. Launcher recovery: post-query fails (-1) -> marker KEPT */
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, 0, -1, &cur60, &chg_calls, &sent) == 1);

    /* 8. Launcher recovery: post-query still 120 Hz -> marker KEPT */
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, 0, 0, &cur720, &chg_calls, &sent) == 1);

    /* 9. Launcher recovery: succeeds and post-query confirms 60 Hz -> marker removed */
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, 0, 0, &cur60, &chg_calls, &sent) == 0);
    ASSERT(chg_calls == 1 && sent.resolution == 15u && sent.refresh_rate == 3u);

    /* 10. Privilege window restore failure logs error and locks out further switches */
    struct jailbreak_backup jb;
    g_hz_priv_broken = 0; g_unjb_rc = -5; g_unjb_calls = 0; g_lg_count = 0; g_stage_count = 0;
    ASSERT(hz_priv_enter(&jb, 0) == 1);
    hz_priv_leave(&jb, 1);
    ASSERT(g_hz_priv_broken == 1 && g_hz_in_priv == 0 && g_hz_priv_lock == 0);
    ASSERT(g_lg_count == 1 && g_stage_count == 1 && strstr(g_last_lg, "restore failed") != NULL);
    ASSERT(hz_priv_enter(&jb, 0) == 0);
    ASSERT(hz_priv_enter(&jb, 1) == 0);

    printf("test_hz_safety: PASS\n");
    return 0;
}
'''

c_file = OUT / "test_hz_safety.c"
bc_file = OUT / "test_hz_safety.bc"
c_file.write_text(TEST_C, encoding="utf-8", newline="\n")
subprocess.run([
    str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin",
    "-I", str(ROOT / "overlay"), "-emit-llvm", "-c", str(c_file), "-o", str(bc_file)
], check=True)
r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc_file)], capture_output=True, text=True)
print(r.stdout.strip())
if r.stderr:
    print(r.stderr.strip())
if r.returncode != 0:
    sys.exit(r.returncode)

# Static wiring assertions against real source files
assert '#include "vo_mode_hfr.h"' in MAIN_C
assert '#include "../../overlay/vo_mode_hfr.h"' in LMAIN_C
assert "never see a root change" not in MAIN_C
assert "struct { uint32_t size, pad; uint64_t f[12]; }" not in LMAIN_C
assert "s_hz_rev_retries < 2" in MAIN_C
assert "hz monitor: HDMI output changed externally" in MAIN_C
assert "if (rr == 0 && grc2 == 0 && after_hz > 0 && after_hz <= 60)" in LMAIN_C or "if (rc1 == 0 && grc2 == 0 && after_hz > 0 && after_hz <= 60)" in LMAIN_C
print("test_hz_safety static wiring: PASS")
