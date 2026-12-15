#!/usr/bin/env python3
"""BETADEF: a beta build turns the opt-in flags of k_beta_on (main.c) on without a file in /data/bb_probe.

Beta = the version string has "-beta" (VCFG_IS_BETA, from VCFG_TRACE_VERSION). In a beta a file "0" or "off" turns the
flag off and any other text keeps the flag's own value; a release build keeps every flag's own rule. np720, gov_depth
and valve_flex stay opt-in, oom_adapt is on in every build.
Host-compiled: beta_default, beta_flag_eff, load_gate_mode, load_gate_eff for a beta and a release build, and the
VCFG_IS_BETA rule on three version strings. Source checks: the table, each reader's wiring, the boot line.
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
BETA_ON = ["load_gate", "np_slim", "ring_auto", "scan_tail",
           "sysflex_probe", "sysflex", "early_first", "gf_ladder", "res_plan",
           "borrow", "acq_probe", "load_pause", "pool_log"]
MEM_ITEMS = BETA_ON[4:]


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def between(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


def fn(s: str, head: str) -> str:
    return between(s, head, "\n}\n") + "\n}\n"


def cc() -> str | None:
    return next((shutil.which(c) for c in ("cc", "gcc", "clang") if shutil.which(c)), None)


def run_c(src: str, *defs: str) -> list[str]:
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        c.write_text(src, encoding="utf-8")
        exe = pathlib.Path(d) / "t"
        compiler = cc()
        assert compiler is not None, "no host C compiler"
        r = subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", *defs, str(c),
                            "-o", str(exe)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.split()


def lit(t: str | None) -> str:
    return "NULL" if t is None else '"' + t.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t") + '"'


# (name, file text or None = no file, family title) -> effective on (1) / off (0)
CASES = [
    ("np_slim", None, 0), ("np_slim", "", 0), ("np_slim", "0", 0), ("np_slim", " 0\n", 0), ("np_slim", "off", 0),
    ("np_slim", "1", 0), ("np_slim", "on", 0),
    ("ring_auto", None, 0), ("ring_auto", "0", 0), ("ring_auto", "x", 0),
    ("scan_tail", None, 0), ("scan_tail", "off\n", 0),
    ("gov_depth", None, 0), ("gov_depth", "", 0), ("gov_depth", "0", 0), ("gov_depth", "off", 0), ("gov_depth", "1", 0),
    ("np720", None, 0), ("np720", "1", 0), ("valve_flex", None, 0), ("valve_flex", "1", 0),
    ("load_gate", None, 0), ("load_gate", None, 1), ("load_gate", "0", 0), ("load_gate", "off", 1),
    ("load_gate", "all", 0), ("load_gate", "fam", 0), ("load_gate", "fam", 1), ("load_gate", "", 0),
    ("load_gate", "1", 0), ("load_gate", "on", 0), ("load_gate", " OFF", 0), ("load_gate", "off\n", 0),
]
# release: today's rules (np_slim / ring_auto / scan_tail present = on; gov_depth "0" / "off" = off; load_gate family default)
RELEASE = [0, 1, 1, 1, 1, 1, 1,
           0, 1, 1,
           0, 1,
           0, 1, 0, 0, 1,
           0, 1, 0, 1,
           0, 1, 0, 1,
           1, 0, 1, 0,
           0, 0, 0, 0]
# beta: on without a file, "0" / "off" = off, other text = the flag's value; np720 / gov_depth / valve_flex as release;
# load_gate: any text other than "0" / "off" = every title ("1" / "on" / "fam" never narrow it to the family)
BETA = [1, 1, 0, 0, 0, 1, 1,
        1, 0, 1,
        1, 0,
        0, 1, 0, 0, 1,
        0, 1, 0, 1,
        1, 1, 0, 0,
        1, 1, 1, 1,
        1, 1, 1, 0]


class TestBetaDefaults(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.main = read("main.c")

    def harness(self) -> str:
        m = self.main
        table = between(m, "static const char *const k_beta_on[]", "};") + "};\n"
        parts = [table, fn(m, "static int beta_default(const char *name)"),
                 fn(m, "static int beta_flag_eff(const char *t, int def, int zero_off)"),
                 fn(m, "static int load_gate_mode(const char *t, int fam)"),
                 fn(m, "static int load_gate_eff(const char *t, int fam, int def_all)")]
        # the readers' rule: load_gate -> load_gate_eff; gov_depth zero_off 1; others zero_off 0; a flag that is not
        # in k_beta_on gets def 0 (np720 / gov_depth / valve_flex: present = on, as their readers)
        body = "".join(
            f'    printf("%d\\n", {"load_gate_eff(" + lit(t) + ", " + str(f) + ", beta_default(\"load_gate\"))" if n == "load_gate" else "beta_flag_eff(" + lit(t) + ", beta_default(\"" + n + "\"), " + ("1" if n == "gov_depth" else "0") + ")"});\n'
            for n, t, f in CASES)
        return ("#include <stdio.h>\n#include <string.h>\n#include <stddef.h>\n" + "".join(parts) +
                "int main(void) {\n" + body + "    return 0;\n}\n")

    def test_beta_vs_release(self) -> None:
        if not cc():
            self.skipTest("no host C compiler")
        src = self.harness()
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=0")], RELEASE)
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=1")], BETA)

    def test_mem_items(self) -> None:
        # beta21 memory items: on in a beta without a file, "0" / "off" = off, other text = on; off in a release
        # unless a file turns them on (mem_flag_eff with def = beta_default)
        if not cc():
            self.skipTest("no host C compiler")
        m = self.main
        core = between(m, "/* mem gate core */", "/* end mem gate core */")
        texts = [None, "0", "off\n", "1", "CUSA00512", "CUSA00001"]
        body = "".join(f'    printf("%d\\n", mem_flag_eff({lit(t)}, beta_default("{n}"), "CUSA00512"));\n'
                       for n in MEM_ITEMS for t in texts)
        src = ("#include <stdio.h>\n#include <string.h>\n#include <stddef.h>\n#include <stdint.h>\n" +
               between(m, "static const char *const k_beta_on[]", "};") + "};\n" +
               fn(m, "static int beta_default(const char *name)") + core +
               "int main(void) {\n" + body + "    return 0;\n}\n")
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=1")], [1, 0, 0, 1, 1, 0] * len(MEM_ITEMS))
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=0")], [0, 0, 0, 1, 1, 0] * len(MEM_ITEMS))
        reader = fn(m, "static void mem_flags_read(void)")
        self.assertIn("mem_flag_eff(has ? t : NULL, beta_default(k_mem_items[i].name), g_title_id)", reader)

    def test_beta_from_version(self) -> None:
        if not cc():
            self.skipTest("no host C compiler")
        block = between(self.main, "#ifndef VCFG_IS_BETA", "#endif") + "#endif\n"
        src = "#include <stdio.h>\n#include <string.h>\n" + block + 'int main(void) { printf("%d\\n", (int)(VCFG_IS_BETA)); return 0; }\n'
        for ver, want in (("2.37-beta21", "1"), ("2.37", "0"), ("dev", "0")):
            self.assertEqual(run_c(src, f'-DVCFG_TRACE_VERSION="{ver}"'), [want], ver)

    def test_table(self) -> None:
        table = between(self.main, "static const char *const k_beta_on[] = {", "};")
        names = re.findall(r'"([a-z0-9_]+)"', table)
        self.assertEqual(names, BETA_ON)
        self.assertNotIn("np720", names)        # np720 stays opt-in
        self.assertNotIn("gov_depth", names)    # ~93% copies with judder on CUSA00512: opt-in
        self.assertNotIn("valve_flex", names)   # game MapFlexibleMemory not hooked: opt-in
        self.assertEqual(self.main.count("static const char *const k_beta_on[]"), 1)

    def test_readers_wired(self) -> None:
        m = self.main
        self.assertIn('g_np_slim = beta_flag_fd(fd, "np_slim", 0);', fn(m, "static void np_slim_note(void)"))
        self.assertIn('on = beta_flag_fd(fd, "ring_auto", 0);', fn(m, "static int canvas_ring_auto(void)"))
        self.assertIn('g_scan_tail = beta_flag_fd(fd, "scan_tail", 0);', between(m, "static void scan_tail_note(void)", "\n}\n"))
        self.assertIn('beta_flag_fd(sceKernelOpen(LOG_DIR "/gov_depth", 0, 0), "gov_depth", 1)', m)
        self.assertIn('load_gate_eff(has ? t : NULL, fam, beta_default("load_gate"))', fn(m, "static int load_gate_read(void)"))
        self.assertIn('boot_flag_read(LOG_DIR "/oom_adapt", 1)', m)               # on in every build
        self.assertIn('g_valve_flex_on = boot_flag_on(LOG_DIR "/valve_flex");', m)  # opt-in, unchanged
        np720 = fn(m, "static int np_720_flag(void)")
        self.assertIn("on = fd >= 0;", np720)
        self.assertNotIn("beta", np720)

    def test_boot_line(self) -> None:
        m = self.main
        note = fn(m, "static void beta_defaults_note(void)")
        self.assertIn('"beta defaults: %s build ("', note)
        self.assertEqual(note.count("STAGE("), 1)
        self.assertIn('has ? "file" : "default"', note)
        self.assertIn("oom_adapt=", note)
        load = m[m.index("plugin_load enter: title=%s"):]
        self.assertLess(load.index("flags_note();"), load.index("beta_defaults_note();"))
        self.assertLess(load.index("beta_defaults_note();"), load.index("np_slim_note();"))
        self.assertEqual(m.count("    beta_defaults_note();"), 1)
        # the memory items get their own BETADEF line (one STAGE line is capped at 260 chars)
        self.assertLess(load.index("beta_defaults_note();"), load.index("mem_flags_read();"))
        self.assertLess(load.index("mem_flags_read();"), load.index("mem_defaults_note();"))
        self.assertIn('"beta defaults mem: stage=%d(%s)"', fn(m, "static void mem_defaults_note(void)"))


if __name__ == "__main__":
    unittest.main()
