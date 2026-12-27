#!/usr/bin/env python3
"""Loading-screen gate (issue #81, Elden Ring CUSA18723 flicker): gv.c counts the hook dwords of every frame (also while the
search is locked), gv.h gv_load_step turns the gate on after 6 frames below 8192 dw and off after 2 frames at or above;
canvas_build_locked feeds it into t[60] (the hitch copy) and c236_rep. Default on for the CUSA18723 family only; flag
file /data/bb_probe/load_gate ("0" off, "all" every title).
Host-compiled: gv_load_step (gv.h) and load_gate_mode (main.c) with the host cc. Source checks for the wiring. Replay of
the per-frame dwords of the field log a736bf79 (probe.log, loading 0.8-2.7k dw, gameplay 22k and up).
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
PROBE = pathlib.Path(os.environ.get("VCFG_PROBE_LOG", "/no-probe.log"))


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def between(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


def step_py(on: int, dw: int, run: list[int]) -> int:   # the model of gv_load_step the C test is compared with
    if dw < 8192:
        run[0] += 1; run[1] = 0
    else:
        run[1] += 1; run[0] = 0
    return int(run[0] >= 6) if not on else int(run[1] < 2)


def cc() -> tuple[str, list[str]] | None:
    import json
    cfg_p = ROOT / "config.json"
    if cfg_p.is_file():
        try:
            llvm = pathlib.Path(json.loads(cfg_p.read_text(encoding="utf-8")).get("llvm_bin", ""))
            for name in ("clang.exe", "clang"):
                if (llvm / name).is_file():
                    return str(llvm / name), ["--target=x86_64-pc-windows-msvc", "-D_CRT_SECURE_NO_WARNINGS"] if name.endswith(".exe") else []
        except Exception:
            pass
    c = next((shutil.which(c) for c in ("clang", "cc", "gcc") if shutil.which(c)), None)
    return (c, []) if c else None


def build_and_run(body: str, extra: str = "") -> list[str]:
    found = cc()
    if not found:
        raise unittest.SkipTest("no host C compiler")
    compiler, target_flags = found
    src = ('#include <stdio.h>\n#include <string.h>\n#include <stdint.h>\n#include "gv.h"\n' + extra +
           "int main(void) {\n" + body + "    return 0;\n}\n")
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        c.write_text(src, encoding="utf-8")
        exe = pathlib.Path(d) / ("t.exe" if compiler.endswith(".exe") else "t")
        r = subprocess.run([compiler, *target_flags, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-I", str(SRC), str(c), "-o", str(exe)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.splitlines()


def c_series(series: list[int]) -> list[int]:
    body = ("    static const uint32_t s[] = {" + ",".join(str(v) for v in series) + "};\n"
            "    int on = 0; uint32_t lo = 0, hi = 0;\n"
            "    for (unsigned i = 0; i < sizeof(s) / sizeof(s[0]); i++) {\n"
            "        on = gv_load_step(on, s[i], &lo, &hi);\n        printf(\"%d\\n\", on);\n    }\n")
    return [int(x) for x in build_and_run(body)]


class TestLoadGate(unittest.TestCase):
    def test_hysteresis(self) -> None:
        series = [100] * 5 + [100] + [9000] + [100] * 3 + [9000, 9000] + [100] * 6 + [8191, 8192, 8191, 8192, 8192]
        got = c_series(series)
        on, run, want = 0, [0, 0], []
        for dw in series:
            on = step_py(on, dw, run)
            want.append(on)
        self.assertEqual(got, want)
        self.assertEqual(got[:6], [0, 0, 0, 0, 0, 1])      # on at the 6th low frame, not before
        self.assertEqual(c_series([100] * 6 + [9000]), [0] * 5 + [1, 1])   # one frame at 8192+ keeps it on
        self.assertEqual(c_series([100] * 6 + [9000, 9000]), [0] * 5 + [1, 1, 0])   # the 2nd turns it off
        self.assertEqual(c_series([100] * 5 + [9000] + [100] * 5), [0] * 11)   # a spike resets the low run
        self.assertEqual(c_series([8191] * 6)[-1], 1)
        self.assertEqual(c_series([8192] * 6)[-1], 0)

    def test_flag_mode(self) -> None:
        fn = between(read("main.c"), "static int load_gate_mode(", "\n}\n") + "\n}\n"
        cases = [(None, 0, 0), (None, 1, 1), ("0", 1, 0), (" \n0", 1, 0), ("all", 0, 1), ("all\n", 1, 1), ("", 0, 0),
                 ("", 1, 1), ("1", 0, 0), ("x", 1, 1)]
        body = "".join(f'    printf("%d\\n", load_gate_mode({"NULL" if t is None else chr(34) + t.replace(chr(10), chr(92) + "n") + chr(34)}, {f}));\n'
                       for t, f, _ in cases)
        out = build_and_run(body, fn)
        self.assertEqual([int(x) for x in out], [w for _, _, w in cases])

    def test_wiring(self) -> None:
        gv = read("gv.c")
        sub = between(gv, "void gv_note_submit(", "\n}\n")
        self.assertLess(sub.index("g_load_frame_dw"), sub.index("g_search_locked"), "counted before the locked return")
        self.assertIn("!g_probe", sub)
        self.assertIn("return g_probe &&", between(gv, "int gv_loading_now(void)", "\n}\n"), "fail open without the probe")
        flip = between(gv, "void gv_frame_flip(", "\n}\n")
        self.assertLess(flip.index("gv_load_step("), flip.index("g_search_locked"), "latched before the locked return")
        cv = read("canvas_live.h")
        fn = between(cv, "static uint32_t canvas_build_locked(", "\n}\n")
        self.assertIn("int load = g_load_gate && gv_loading_now();", fn)
        self.assertLess(fn.index("t[60] = (uint32_t)(cold || hitch);"), fn.index("if (load) t[60] = 1u;"))
        self.assertIn("c236_rep = c236_fresh || dt_us > 66667u || load;", fn)
        self.assertIn('"CANVAS: loading gate %s seq %u (dw %u, held %u frames)\\n"', fn)
        m = read("main.c")
        self.assertIn('"load_gate"}', re.sub(r"\s+", " ", between(m, "k_boot_flags[] = {", "};") + "};").replace('", "', '", "'))
        self.assertIn('vcfg_in_family(g_title_id, ISSUE81_FAMILY)', between(m, "static int load_gate_read(", "\n}\n"))
        self.assertIn('#define ISSUE81_FAMILY "CUSA18723"', m)
        self.assertIn("g_load_gate = load_gate_read();", m)
        self.assertIn("gv_load_resolve_ibs(dw)", flip)
        self.assertEqual(m.count("gv_note_submit_dcb(count, dcb, dcbSz);"), 4)

    def test_ib_chain_resolution(self) -> None:
        gv = read("gv.c")
        block = between(gv, "#define GV_LOAD_MAX_DCB 16u", "\nvoid gv_note_submit(int kind,")
        stub = (
            "#define PROT_CPU_READ 1\n"
            "#define GV_MC_MAX 128u\n"
            "typedef struct { uintptr_t s, e; int32_t prot; } mrange_t;\n"
            "typedef struct { mrange_t e[GV_MC_MAX]; uint32_t n; } mcache_t;\n"
            "static int g_probe = 1;\n"
            "static volatile uint32_t g_load_frame_dw = 0;\n"
            "static int mem_okc(mcache_t *c, uintptr_t a, size_t n, int32_t need) { (void)c; (void)n; (void)need; return a >= 0x100000ull; }\n"
            "static int vcfg_probe_call(void (*fn)(void *), void *arg) { fn(arg); return 1; }\n"
            + block
        )
        body = (
            "    static uint32_t dcb0[222], ib1[2500], ib2[2500], ib3[2500], ib4[2500], big[12000], cyc[64];\n"
            "    #define PKT3_IB(p, addr, sz, ch) do { uintptr_t _a = (uintptr_t)(addr); "
            "(p)[0] = 0xC0023F00u; (p)[1] = (uint32_t)(_a & ~3ull); (p)[2] = (uint32_t)(_a >> 32) & 0xFFFFu; "
            "(p)[3] = ((uint32_t)(sz) & 0xFFFFFu) | ((uint32_t)(ch) << 20); } while (0)\n"
            "    /* 1. small DCB with 0 IBs stays < 8192 (turns gate on after 6 frames) */\n"
            "    static uint32_t small[943]; void *ptrs[2]; uint32_t szs[2];\n"
            "    for (int i = 0; i < 943; i++) small[i] = 0x80000000u;\n"
            "    ptrs[0] = small; szs[0] = sizeof(small);\n"
            "    int on = 0; uint32_t lo = 0, hi = 0;\n"
            "    for (int f = 0; f < 6; f++) { g_load_frame_dw = 943u; gv_note_submit_dcb(1, ptrs, szs); "
            "uint32_t d = gv_load_resolve_ibs(g_load_frame_dw); g_load_frame_dw = 0; on = gv_load_step(on, d, &lo, &hi); }\n"
            "    printf(\"small=%d\\n\", on);\n"
            "    /* 2. 222 dw DCB chaining 4 x 2500 dw IBs resolves >= 8192 (turns gate off after 2 frames) */\n"
            "    for (int i = 0; i < 222; i++) dcb0[i] = 0x80000000u;\n"
            "    for (int i = 0; i < 2500; i++) ib1[i] = ib2[i] = ib3[i] = ib4[i] = 0x80000000u;\n"
            "    PKT3_IB(dcb0 + 218, ib1, 2500, 1);\n"
            "    PKT3_IB(ib1 + 2496, ib2, 2500, 1);\n"
            "    PKT3_IB(ib2 + 2496, ib3, 2500, 1);\n"
            "    PKT3_IB(ib3 + 2496, ib4, 2500, 1);\n"
            "    ptrs[0] = dcb0; szs[0] = sizeof(dcb0);\n"
            "    uint32_t d_chain = 0;\n"
            "    for (int f = 0; f < 2; f++) { g_load_frame_dw = 286u; gv_note_submit_dcb(1, ptrs, szs); "
            "d_chain = gv_load_resolve_ibs(g_load_frame_dw); g_load_frame_dw = 0; on = gv_load_step(on, d_chain, &lo, &hi); }\n"
            "    printf(\"chain_ge=%d on=%d\\n\", d_chain >= GV_LOAD_DW, on);\n"
            "    /* 3. 222 dw DCB with CHAIN=0 call IB (12000 dw) resolves >= 8192 */\n"
            "    for (int i = 0; i < 222; i++) dcb0[i] = 0x80000000u;\n"
            "    PKT3_IB(dcb0 + 218, big, 12000, 0);\n"
            "    g_load_frame_dw = 286u; gv_note_submit_dcb(1, ptrs, szs);\n"
            "    uint32_t d_call = gv_load_resolve_ibs(g_load_frame_dw); g_load_frame_dw = 0;\n"
            "    printf(\"call_ge=%d\\n\", d_call >= GV_LOAD_DW);\n"
            "    /* 4. cyclic self-chaining IB terminates cleanly */\n"
            "    for (int i = 0; i < 64; i++) cyc[i] = 0x80000000u;\n"
            "    PKT3_IB(cyc + 60, cyc, 64, 1);\n"
            "    ptrs[0] = cyc; szs[0] = sizeof(cyc);\n"
            "    g_load_frame_dw = 64u; gv_note_submit_dcb(1, ptrs, szs);\n"
            "    uint32_t d_cyc = gv_load_resolve_ibs(g_load_frame_dw); g_load_frame_dw = 0;\n"
            "    printf(\"cyc_lt=%d\\n\", d_cyc < GV_LOAD_DW);\n"
            "    /* 5. late-patched DCB (0 IBs at submit time, call IB written before flip) resolves >= 8192 */\n"
            "    for (int i = 0; i < 222; i++) dcb0[i] = 0x80000000u;\n"
            "    ptrs[0] = dcb0; szs[0] = sizeof(dcb0);\n"
            "    g_load_frame_dw = 286u; gv_note_submit_dcb(1, ptrs, szs);\n"
            "    PKT3_IB(dcb0 + 218, big, 12000, 0);\n"
            "    uint32_t d_late = gv_load_resolve_ibs(g_load_frame_dw); g_load_frame_dw = 0;\n"
            "    printf(\"late_ge=%d\\n\", d_late >= GV_LOAD_DW);\n"
        )
        out = build_and_run(body, stub)
        self.assertEqual(out, ["small=1", "chain_ge=1 on=0", "call_ge=1", "cyc_lt=1", "late_ge=1"])

    @unittest.skipUnless(PROBE.is_file(), "VCFG_PROBE_LOG (a probe.log of a console) is not set")
    def test_replay_a736bf79(self) -> None:
        lines = PROBE.read_text(encoding="utf-8", errors="replace").splitlines()   # untrusted: parsed by strict regexes only
        rx = re.compile(r"^GVP submits per frame \((\d{1,4}) flips in 4 s\):(.*)$")
        wins = []
        for no, ln in enumerate(lines, 1):
            m = rx.match(ln)
            if m and 1 <= int(m.group(1)) <= 1000:
                dws = [float(x) for x in re.findall(r"\((\d{1,9}(?:\.\d+)?) dw\)", m.group(2))]
                if len(dws) == 4:
                    wins.append((no, int(m.group(1)), int(round(sum(dws)))))
        loading = [w for w in wins if 211 <= w[0] <= 628]
        play = [w for w in wins if w[0] >= 695]
        self.assertGreaterEqual(len(loading), 8)
        self.assertGreaterEqual(len(play), 8)
        self.assertTrue(all(w[2] < 8192 for w in loading), loading)
        self.assertTrue(all(w[2] >= 8192 for w in play), play[:3])
        series, marks = [], []
        for no, flips, dw in wins:
            series += [dw] * flips
            marks.append((no, len(series)))
        got = c_series(series)
        for no, end in marks:
            if 211 <= no <= 628:
                self.assertEqual(got[end - 1], 1, f"loading window at line {no}: gate on at its end")
            elif no >= 695:
                self.assertEqual(got[end - 1], 0, f"gameplay window at line {no}: gate off at its end")
        first_play = next(end - flips for (no, flips, _), (_, end) in zip(wins, marks) if no >= 695)
        self.assertEqual(got[first_play - 1], 1)           # still on at the last loading frame
        self.assertEqual(got[first_play + 1], 0)           # off 2 frames into gameplay


if __name__ == "__main__":
    unittest.main()
