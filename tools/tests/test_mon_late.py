#!/usr/bin/env python3
"""mon_late.h: a cadence monitor that runs late with events asks once for a better priority and gives it back when that did not help.

The core runs on the numbers seen on the PS4 Pro on 2026-12-25 (CUSA11560: 0.2 ms behind the vblank, 5 to 7 ms with Eagle Vision on). A healthy
monitor (0.2 to 0.4 ms, the medians of three other titles too), one late vblank and a load that shows few vblanks never ask. Windows out of play
(FG off) are not counted. Broken copies fail.
"""
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = (ROOT / "classic/source/mon_late.h").read_text(encoding="utf-8")
MAIN = (ROOT / "classic/source/main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
CORE = SRC[SRC.index("/* mon late core */"):SRC.index("/* end mon late core */")]
HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
%s
static MonLate m;
static uint64_t now;
static int seen[4];
static int play;
/* sec seconds of a screen with hz refreshes, one in "every" of them seen, lat_us late */
static void run(double sec, int hz, int every, uint64_t lat_us)
{
    const int n = (int)(sec * hz);
    for (int i = 0; i < n; i++) {
        now += 1000000ull / (unsigned)hz;
        if (i %% every == 0) seen[mon_late_step(&m, now, lat_us, play)]++;
    }
}
static void fresh(void) { memset(&m, 0, sizeof(m)); memset(seen, 0, sizeof(seen)); now = 5000000ull; play = 1; }
#define CHECK(c) do { if (!(c)) { printf("line %%d: %%s (raise %%d keep %%d back %%d)\n", __LINE__, #c, seen[1], seen[2], seen[3]); return 1; } } while (0)
int main(void)
{
    fresh(); run(600, 60, 1, 300); CHECK(!seen[MON_LATE_RAISE] && m.state == MON_LATE_WATCH);
    fresh(); run(600, 120, 1, 900); CHECK(!seen[MON_LATE_RAISE]);
    /* one very late vblank is no late window */
    fresh(); run(30, 60, 1, 250); run(1.0 / 60.0 + 0.001, 60, 1, 16000); run(30, 60, 1, 250); CHECK(!seen[MON_LATE_RAISE]);
    /* few vblanks seen: nothing is said */
    fresh(); run(60, 60, 6, 9000); CHECK(!seen[MON_LATE_RAISE]);
    /* late, better after it: once, kept, and never asked again */
    fresh(); run(20, 60, 1, 250); run(6, 60, 1, 6000); CHECK(seen[MON_LATE_RAISE] == 1);
    fresh(); run(20, 60, 1, 250);
    while (m.state != MON_LATE_RAISED) { run(0.1, 60, 1, 6000); CHECK(now < 40000000ull); }
    CHECK(now < 30000000ull);
    run(60, 60, 1, 260); CHECK(seen[MON_LATE_KEEP] == 1 && seen[MON_LATE_BACK] == 0 && m.before_us > 2000 && m.after_us == 260);
    run(60, 60, 1, 6000); CHECK(seen[MON_LATE_RAISE] == 1 && seen[MON_LATE_BACK] == 0);
    /* late and no better after it: given back, once */
    fresh(); run(60, 60, 1, 5000); CHECK(seen[MON_LATE_RAISE] == 1 && seen[MON_LATE_BACK] == 1 && seen[MON_LATE_KEEP] == 0);
    /* a minute without any vblank (rest, load) does not join two halves into one window */
    fresh(); run(1, 60, 1, 5000); now += 60000000ull; run(1, 60, 1, 5000); CHECK(!seen[MON_LATE_RAISE]);
    /* out of play (menu, load): never asked, however late */
    fresh(); play = 0; run(60, 60, 1, 6000); CHECK(!seen[MON_LATE_RAISE] && m.state == MON_LATE_WATCH);
    /* late in play after that stretch: asked */
    play = 1; run(6, 60, 1, 6000); CHECK(seen[MON_LATE_RAISE] == 1);
    /* a short stretch out of play starts the window again, the two halves are not joined */
    fresh(); run(1.5, 60, 1, 5000); play = 0; run(0.1, 60, 1, 5000); play = 1; run(1.5, 60, 1, 5000); CHECK(!seen[MON_LATE_RAISE]);
    run(1, 60, 1, 5000); CHECK(seen[MON_LATE_RAISE] == 1);
    puts("ok");
    return 0;
}
"""


def run(core):
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        exe = pathlib.Path(d) / "t.exe"
        c.write_text(HARNESS % core, encoding="utf-8")
        r = subprocess.run(["clang", "-std=c11", "-O1", "-Wall", "-Wno-unused-function", "-o", str(exe), str(c)], capture_output=True, text=True)
        if r.returncode:
            return False, r.stderr
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        return r.returncode == 0, r.stdout


def broken(old, new):
    assert CORE.count(old) == 1, old
    ok, _ = run(CORE.replace(old, new))
    assert not ok, "a broken copy passes: %s -> %s" % (old, new)


def main():
    ok, out = run(CORE)
    assert ok, out
    broken("avg < MON_LATE_US", "avg < 200u")
    broken("if (n < MON_LATE_MIN_N) return MON_LATE_NOTHING;", "")
    broken("avg * 2u <= m->before_us ?", "avg * 2u > m->before_us ?")
    broken("m->state = MON_LATE_DONE;\n    return", "m->state = MON_LATE_WATCH;\n    return")
    broken(" || now_us - m->t0 > 2u * MON_LATE_WIN_US", "")
    broken("if (!in_play) {", "if (0) {")
    broken("m->t0 = 0u;\n        return", "return")
    # only a wake by a vblank event measures; the poll keeps its own way (core 6)
    mon = MAIN[MAIN.index("static void *mon_thread(void *arg)"):]
    mon = mon[:mon.index("\n}\n")]
    assert re.search(r"if \(woke_vb\) \{\s*cc_mon_vblank_latency\(vs\.processTime\);\s*mon_late_look\(vs\.processTime, fgs_trk\.on\);\s*\}", mon)
    assert MAIN.count("mon_late_look(") == 1
    look = SRC[SRC.index("static void mon_late_look"):]
    assert "rs != 0) m.state = MON_LATE_DONE" in look, "a refused priority is not asked for again"
    best = look[look.index("old_prio <= MON_LATE_PRIO"):]
    assert re.match(r"old_prio <= MON_LATE_PRIO\) \{[^}]*m\.state = MON_LATE_DONE;\s*return;", best), \
        "a monitor already at the best priority does not call SetPrio and is done"
    assert look.index("old_prio <= MON_LATE_PRIO") < look.index("scePthreadSetprio(scePthreadSelf(), MON_LATE_PRIO)")
    print("test_mon_late: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
