#!/usr/bin/env python3
"""Stale crash report: crash-<CUSA>.txt left by an EARLIER start is moved to .prev by every start that reaches frame
120 (passive state 2, deferred state 1, late60 too, not only the early path), and by a version change. A report the
same start wrote is never moved. Static checks on classic/source/main.c, plus the host-compiled mtime test.
safe-<id>.state is not reset after a good start: state 1 / 2 is the reason the start was good.
"""
import pathlib
import re
import subprocess
import tempfile

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def body(sig):
    i = SRC.index(sig)
    j = SRC.index("\n}\n", i)
    return SRC[i:j]


def test_frame_120_rotates_on_every_start():
    f = body("static void vout_fg_ctx_init(uint32_t handle, int from_vout)")
    i = f.index("crash_rotate_stale()")
    # before the early-only block, so passive / deferred / late60 starts rotate as well
    assert i < f.index("if (!g_late60_active && g_safe_early) {"), "rotation is not inside the early-only block"
    assert i < f.index("if (g_safe && g_safe_never)"), "passive start reaches it"
    early = f[f.index("if (!g_late60_active && g_safe_early) {"):f.index("if (g_is_neo > 0) classic_memo_res_check();")]
    assert "safe_marker(2);" in early and "ss_miss_drop();" in early, "these stay conditional"
    assert "boot_rotate_prev" not in early
    assert "crash_rot == 0 ? " in early, "the STAGE line still tells what happened"


def test_frame_120_is_reached_in_passive_mode():
    # passive (g_safe_never, m=0) still runs the frame-120 set-up: INJECT is not gated by the safe state
    assert "#define INJECT 1" in SRC
    hook = SRC[SRC.index("static int32_t flip_inner_ex("):]
    i = hook.index("if (g_flips == INJECT_AFTER_FLIPS && !__atomic_load_n(&g_late60_active, __ATOMIC_ACQUIRE)) {")
    assert "vout_fg_ctx_init(handle, 0);" in hook[i:i + 200] or "NP_HOLD" in hook[i - 600:i]
    assert 'g_safe && g_safe_never) { g_safe_done = 1; snprintf(g_inert_reason, sizeof(g_inert_reason), "INERT: SAFE GIVEN UP")' in SRC


def test_every_frame_120_path_calls_it():
    # gnm path (also with late60 active, where vout_fg_ctx_init is skipped) and the VideoOut path
    assert "if (g_flips == INJECT_AFTER_FLIPS && __atomic_load_n(&g_late60_active, __ATOMIC_ACQUIRE)) crash_rotate_stale();" in SRC
    assert "if (vf == INJECT_AFTER_FLIPS && __atomic_load_n(&g_late60_active, __ATOMIC_ACQUIRE)) crash_rotate_stale();" in SRC
    assert SRC.index("static int crash_rotate_stale(void)") < SRC.index("static void vout_fg_ctx_init(")


def test_rotate_is_once_and_keeps_this_starts_report():
    f = body("static int crash_rotate_stale(void)")
    assert "if (g_crash_rot_done) return g_crash_rot_ret;" in f
    assert "crash_report_is_old(g_crash_old_seen, g_crash_old_sec, g_crash_old_nsec" in f
    assert "boot_rotate_prev(cpath, ppath)" in f
    # the mtime is taken in plugin_load, after the version check, before anything of this start can write a report
    load = SRC[SRC.index("plugin_load(s32 argc, const char *argv[])"):]
    assert load.index("check_title_version_upgrade();") < load.index("crash_old_snapshot();") < load.index("HOOK(sceVideoOutRegisterBuffers")   # the crash handler is installed by the hooks


def test_old_report_decision_host_compiled():
    fn = body("static int crash_report_is_old(int seen, int64_t old_sec, int64_t old_nsec, int64_t sec, int64_t nsec)") + "\n}\n"
    src = "#include <stdio.h>\n#include <stdint.h>\n" + fn + r"""
int main(void)
{
    printf("%d %d %d %d %d\n",
           crash_report_is_old(0, 0, 0, 5, 5),     /* none at plugin_load: any report is this start's */
           crash_report_is_old(1, 100, 7, 100, 7), /* unchanged: from an earlier start */
           crash_report_is_old(1, 100, 7, 100, 8), /* rewritten by this start */
           crash_report_is_old(1, 100, 7, 101, 7),
           crash_report_is_old(1, 0, 0, 0, 0));
    return 0;
}
"""
    with tempfile.TemporaryDirectory() as td:
        c = pathlib.Path(td) / "t.c"
        c.write_text(src, encoding="utf-8")
        subprocess.run(host_cc.cmd("-Wall", str(c), "-o", str(pathlib.Path(td) / "t.exe")), check=True)
        out = subprocess.run([str(pathlib.Path(td) / "t.exe")], check=True, capture_output=True, text=True).stdout.strip()
    assert out == "0 1 0 0 1", out


def test_version_upgrade_rotates_crash_and_drops_regdefer():
    up = body("static void check_title_version_upgrade(void)")
    i = up.index('LOG_DIR "/crash-%s.txt"')
    blk = up[i - 200:i + 400]
    assert "boot_rotate_prev(p, pp);" in blk
    assert 'LOG_DIR "/crash-%s.prev.txt"' in blk
    # rotated, not deleted: no unlink of the report
    assert not re.search(r'crash-%s\.txt", g_title_id\);\s*sceKernelUnlink', up)
    j = up.index('LOG_DIR "/regdefer-%s"')
    assert up[j:j + 400].split("\n")[1].strip() == "sceKernelUnlink(p);"
    assert SRC.index('#include "boot_stage.h"') < SRC.index("static void check_title_version_upgrade(void)")


def test_safe_state_is_not_reset_after_a_good_start():
    f = body("static void vout_fg_ctx_init(uint32_t handle, int from_vout)")
    assert "safe_state_write(0" not in f and 'safe-%s.state' not in f
    assert "safe_state_write" not in body("static int crash_rotate_stale(void)")


def _run_model(cases):
    """crash_rotate_stale on a fake file system: the real function body with its console calls mapped to a dict."""
    fn = body("static int crash_rotate_stale(void)") + "\n}\n"
    src = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#define LOG_DIR "/d"
typedef struct { struct { int64_t tv_sec, tv_nsec; } st_mtim; } Ps4Stat;
static char g_title_id[] = "CUSA00001";
static int have_c, have_p, g_in_crash; static int64_t c_s, c_n;
static int g_crash_old_seen = 0, g_crash_rot_done = 0, g_crash_rot_ret = 1;
static int64_t g_crash_old_sec = 0, g_crash_old_nsec = 0;
static int ps4_stat(const char *p, Ps4Stat *s) { if (!have_c) return -1; s->st_mtim.tv_sec = c_s; s->st_mtim.tv_nsec = c_n; return 0; }
static int boot_rotate_prev(const char *a, const char *b) { if (!have_c) return 1; have_p = 1; have_c = 0; return 0; }
""" + body("static int crash_report_is_old(int seen, int64_t old_sec, int64_t old_nsec, int64_t sec, int64_t nsec)") + "\n}\n" + fn + r"""
int main(void)
{
    /* A: report from an earlier start (same mtime as at plugin_load) -> rotated */
    have_c = 1; c_s = 100; c_n = 5; have_p = 0; g_crash_old_seen = 1; g_crash_old_sec = 100; g_crash_old_nsec = 5;
    int r = crash_rotate_stale();
    printf("old %d c%d p%d again %d\n", r, have_c, have_p, crash_rotate_stale());
    /* B: this start wrote the report after plugin_load (mtime changed) -> kept */
    g_crash_rot_done = 0; have_c = 1; have_p = 0; c_s = 200;
    r = crash_rotate_stale(); printf("same %d c%d p%d\n", r, have_c, have_p);
    /* C: no report at plugin_load, one appeared -> kept */
    g_crash_rot_done = 0; g_crash_old_seen = 0; have_c = 1; have_p = 0;
    r = crash_rotate_stale(); printf("new %d c%d p%d\n", r, have_c, have_p);
    /* D: no report at all -> .prev untouched */
    g_crash_rot_done = 0; g_crash_old_seen = 0; have_c = 0; have_p = 1;
    r = crash_rotate_stale(); printf("none %d c%d p%d\n", r, have_c, have_p);
    return 0;
}
"""
    with tempfile.TemporaryDirectory() as td:
        c = pathlib.Path(td) / "m.c"
        c.write_text(src, encoding="utf-8")
        subprocess.run(host_cc.cmd("-Wall", "-Wno-unused-function", str(c), "-o", str(pathlib.Path(td) / "m.exe")), check=True)
        return subprocess.run([str(pathlib.Path(td) / "m.exe")], check=True, capture_output=True, text=True).stdout.splitlines()


def test_rotate_behaviour_on_a_model_file_system():
    out = _run_model(None)
    assert out == ["old 0 c0 p1 again 0", "same 1 c1 p0", "new 1 c1 p0", "none 1 c0 p1"], out


if __name__ == "__main__":   # run_all.py starts the file: without this nothing ran
    for _name, _f in list(globals().items()):
        if _name.startswith("test_") and callable(_f):
            _f()
    print("test_crash_rotate: OK")
