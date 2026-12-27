#!/usr/bin/env python3
"""Host (gcc) test of the pure helper cv_mv_fb_step from canvas_live.h: fallback only after K consecutive failed checks."""
import pathlib
import re
import subprocess
import tempfile

import host_cc  # noqa: E402  (tools/tests)

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8")

K_DEF = re.search(r"#define CV_MV_FB_K 3u\n", SRC)
FN = re.search(r"static inline uint32_t cv_mv_fb_step\(.*?\n}\n", SRC, re.S)
CUT = re.search(r"static inline uint32_t cv_mv_fb_cut\(.*?\n}\n", SRC, re.S)
assert K_DEF and FN and CUT, "cv_mv_fb_step / cv_mv_fb_cut not found in canvas_live.h"

MAIN = r"""
#include <stdint.h>
#include <stdio.h>
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: " #c "\n", __LINE__); return 1; } } while (0)
int main(void)
{
    uint32_t fb, run = 0u;
    /* isolated failures never trip */
    for (int i = 0; i < 90; i++) { run = cv_mv_fb_step(run, (i % 11) == 5 ? -1 : 1, CV_MV_FB_K, &fb); CHECK(!fb); }
    /* 1st and 2nd failure: no fallback, 3rd: fallback, stays on while failing */
    run = 0u;
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 1u && !fb);
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 2u && !fb);
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 3u && fb);
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 4u && fb);
    /* passed and neutral checks reset */
    run = cv_mv_fb_step(run, 1, 3u, &fb); CHECK(run == 0u && !fb);
    run = cv_mv_fb_step(2u, 0, 3u, &fb); CHECK(run == 0u && !fb);
    /* run saturates, never wraps */
    run = 0xffffu;
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 0xffffu && fb);
    /* K == 1 is the old behaviour */
    run = cv_mv_fb_step(0u, -1, 1u, &fb); CHECK(fb);
    run = cv_mv_fb_step(run, 1, 1u, &fb); CHECK(!fb);
    /* 2 fails, then a cold / hitch / loading-gate frame (no check, the run ends), then 1 fail: no fallback on the cut */
    run = cv_mv_fb_step(0u, -1, 3u, &fb);
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 2u && !fb);
    run = cv_mv_fb_cut(run, 1);  CHECK(run == 0u);
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 1u && !fb);
    /* a normal frame (no cut) keeps the run: 2 fails + a frame without a check + 1 fail = fallback */
    run = cv_mv_fb_step(0u, -1, 3u, &fb);
    run = cv_mv_fb_step(run, -1, 3u, &fb);
    run = cv_mv_fb_cut(run, 0);  CHECK(run == 2u);
    run = cv_mv_fb_step(run, -1, 3u, &fb); CHECK(run == 3u && fb);
    printf("test_mvfb_step: all ok\n");
    return 0;
}
"""


def check_wiring() -> None:
    # canvas_build_locked: the run ends right where t[60] (cold / hitch / loading gate) is decided
    i = SRC.index("    t[60] = (uint32_t)(cold || hitch);\n    if (load) t[60] = 1u;\n")
    nxt = SRC[i:i + 400]
    assert "cv_mv_fb_bad = cv_mv_fb_cut(cv_mv_fb_bad, cold || hitch || load);" in nxt, "cut reset not wired"
    print("test_mvfb_step: cut reset wired")


def main() -> None:
    check_wiring()
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t"
        c.write_text("#include <stdint.h>\n" + K_DEF.group(0) + FN.group(0) + CUT.group(0) + MAIN, encoding="utf-8")
        subprocess.run(host_cc.cmd("-Wall", "-Werror", "-o", str(exe), str(c)), check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        print(r.stdout, end="")
        assert r.returncode == 0, f"test_mvfb_step failed:\n{r.stdout}{r.stderr}"


if __name__ == "__main__":
    main()
