#!/usr/bin/env python3
"""acq_probe (classic/source/acq_probe.h): the game's async compute queues in one log line. The counting core runs here: queues and
pipes, refused maps, rings on unknown queues, the window, and a second line only for a new pipe. Nothing is hooked without the flag."""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"


def read(n):
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


HDR, MAIN = read("acq_probe.h"), read("main.c")
T = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#define ACQP_HOST_TEST
#include "HDR"
static int fails;
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); fails++; } } while (0)
int main(void)
{
    AcqP a; AcqpWin w; uint32_t x = 0;
    memset(&a, 0, sizeof(a)); memset(&w, 0, sizeof(w));
    CHECK(acqp_free_pipe(0) == 0);
    CHECK(acqp_free_pipe(0x0b) == 2);
    CHECK(acqp_free_pipe(0x7f) == -1);
    acqp_map(&a, 0, 1); acqp_map(&a, 1, 9); acqp_map(&a, 3, -1); acqp_map(&a, 200, 63);
    CHECK(a.pipes == 3 && a.maps == 3 && a.refused == 1);
    acqp_ring(&a, 1); acqp_ring(&a, 9); acqp_ring(&a, 7); acqp_ring(&a, 100); acqp_ring(&a, 0xffffffffu);
    CHECK(a.rings == 5 && a.strange == 3);
    CHECK(a.rung == ((1ull << 1) | (1ull << 9) | (1ull << 7)));
    CHECK(!acqp_due(&w, &a, 10, &x) && !acqp_due(&w, &a, 599, &x) && w.phase == 0);
    CHECK(!acqp_due(&w, &a, 600, &x) && w.phase == 1);
    for (int i = 0; i < 1500; i++) acqp_ring(&a, 1);
    CHECK(!acqp_due(&w, &a, 1199, &x));
    CHECK(acqp_due(&w, &a, 1200, &x) && x == 25);   // the five rings before the window do not count
    CHECK(!acqp_due(&w, &a, 5000, &x));             // said once
    acqp_map(&a, 1, 10);
    CHECK(!acqp_due(&w, &a, 6000, &x));             // same pipe
    acqp_map(&a, 4, 33);
    CHECK(acqp_due(&w, &a, 6001, &x) && x == 0);
    CHECK(!acqp_due(&w, &a, 9000, &x));
    return fails != 0;
}
"""


def build(hdr):
    cc = next(c for c in ("cc", "gcc", "clang") if shutil.which(c))
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d)
        (p / "h.h").write_text(hdr, encoding="utf-8")
        (p / "t.c").write_text(T.replace("HDR", "h.h"), encoding="utf-8")
        r = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(p / "t.c"), "-o", str(p / "t")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        r = subprocess.run([str(p / "t")], capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout


MUTANTS = [
    ("if (vq <= 0) {", "if (vq < -5) {"),
    ("vq >= ACQP_VQ || !(", "!("),
    ("w->phase == 2 && pipes == w->pipes_said", "w->phase == 2"),
    ("rings - w->rings0", "rings"),
]


def main():
    rc, out = build(HDR)
    assert rc == 0, out
    for a, b in MUTANTS:
        assert HDR.count(a) >= 1, a
        rc, _ = build(HDR.replace(a, b, 1))
        assert rc != 0, f"mutant lives: {b}"
    inst = HDR[HDR.index("static void acqp_install"):]
    assert inst.index("if (!mem_on(MEM_ACQ_PROBE)) return;") < inst.index("HOOK32(")
    assert len(re.findall(r"\bHOOK32\(", HDR)) == 2
    beta = MAIN[MAIN.index("k_beta_on[] = {"):]
    assert '"acq_probe"' not in beta[:beta.index("};")], "the probe is off without its file"
    assert '{"acq_probe", 0}' in MAIN
    for call in ("    acqp_install();\n", "        acqp_io_tick();", "    acqp_remove();\n"):
        assert MAIN.count(call) == 1, call
    print("test_acq_probe: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
