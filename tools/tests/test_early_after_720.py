#!/usr/bin/env python3
"""main.c ss_on_720: a start that settled for the 1280x720 generated frame leaves the memo that gives its next start the 8 MB reserve.

Before (console, 2026-12-24, and the code): only a refusal wrote scanout-<title>.early, so a title whose first start got the 720p
frame got it on every start. The real function and the real rules around it, over all their inputs."""
import itertools
import pathlib
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
M = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
OUT = ROOT / "build" / "tests" / "early_after_720"


def fn(head: str) -> str:
    i = M.index(head)
    line = M[i:M.index("\n", i)]
    return line + "\n" if line.endswith("}") else M[i:M.index("\n}\n", i) + 3]


C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stddef.h>
#include <stdint.h>
#define LOG_DIR "/d"
#define SS_RESERVE 0x800000u
static int g_cv_720, g_ss_held, g_ss_enabled, g_canvas_mode, g_ss_memo_boot, g_ss_scan_short, g_ss_load_measured, writes; static volatile int g_is_neo;
static size_t g_ss_load_free_2m; static uint32_t g_flips = 120; static const char *g_title_id = "T";
static size_t dm_avail(size_t a) { return a; }
#define VCFG_NETPOOL 1
static int g_ss_asked, pool; static int np_there(void) { return pool; }
static int lost, drops, marks; static int ss_lost_read(void) { return lost; }
static void ss_lost_write(const char *w) { (void)w; marks++; }
static void ss_memo_drop(void) { drops++; }
static void ss_memo_write(const char *l) { writes += l[0] == '7'; }
#define STAGE(...) do { char s_[400]; snprintf(s_, sizeof(s_), __VA_ARGS__); } while (0)
@ENUM@
@CODE@
int main(int argc, char **argv)
{
    int v[12]; if (argc != 13) return 2; for (int i = 0; i < 12; i++) v[i] = atoi(argv[i + 1]);
    lost = v[9]; g_ss_asked = v[10]; pool = v[11];
    g_cv_720 = v[0]; g_ss_held = v[1]; g_ss_enabled = v[2]; g_canvas_mode = v[3]; g_ss_memo_boot = v[4]; g_ss_scan_short = v[5]; g_is_neo = v[6];
    g_ss_load_measured = v[7]; g_ss_load_free_2m = v[8] ? 0x800000u : 0x7f0000u;
    ss_on_720(); printf("%d%d%d", writes, drops, marks); return 0;
}
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    enum = M[M.index("enum { SS_NONE = 0"):M.index("\n", M.index("enum { SS_NONE = 0"))]
    code = "\n".join(fn(h) for h in ("static int ss_refuse_step(", "static int ss_early_hopeless(", "static int ss_vain(void)", "static void ss_on_720(void)"))
    c, exe = OUT / "t.c", OUT / "t.exe"
    c.write_text(C.replace("@ENUM@", enum).replace("@CODE@", code), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-Wall", "-Werror", str(c), "-o", str(exe)), check=True)
    seen = 0
    # the memo: the 720p frame, no reserve held, the feature on, a canvas, no memo yet, only the scanout short, not a Pro, and the
    # reserve could be taken in plugin_load (or that was not measured)
    base = (1, 0, 1, 1, 0, 1, 0)
    cases = [base] + [tuple(1 - b if i == k else b for i, b in enumerate(base)) for k in range(7)]
    for v, meas, room, lost, (asked, pool) in itertools.product(cases, (0, 1), (0, 1), (0, 1), ((0, 0), (0, 1), (1, 0), (1, 1))):
        got = subprocess.run([str(exe), *map(str, (*v, meas, room, lost, asked, pool))], capture_output=True, text=True).stdout
        want = int(v == base and (not meas or room) and not lost)
        # the memo was there, the reserve is not, the 720p frame runs: the memo goes and the version is marked (review 14, 2), but only
        # when this start asked for the reserve and had the whole pool; else it says nothing about the next one (review 15, 3)
        gone = int(v[0] and not v[1] and v[2] and v[4] and asked and pool)
        assert got == f"{want}{gone}{gone}", (v, meas, room, lost, got)
        seen += want
    assert seen == 3 * 4
    ctx = M[M.index("static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{"):]
    assert ctx.index("safe_try_activate(handle);") < ctx.index("if (g_safe_active) ss_on_720();") < ctx.index("mon_start();")
    print("test_early_after_720: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
