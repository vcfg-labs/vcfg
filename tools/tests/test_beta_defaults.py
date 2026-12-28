#!/usr/bin/env python3
"""BETADEF: a beta build turns the opt-in flags of k_beta_on (main.c) on without a file in /data/bb_probe.

Beta = the version string has "-beta" (VCFG_IS_BETA, from VCFG_TRACE_VERSION). In a beta a file "0" or "off" turns the
flag off and any other text keeps the flag's own value; a release build keeps every flag's own rule. beta21 turns
np720, valve_flex and gov_depth on as well, and the config keys post_budget, late_tail and fade_hi (k_beta_ini: no
key in config.ini / config-<TITLE>.ini = beta_default, a key decides, "= 0" = off). BETAHEAL (test_beta_heal.py) turns
them all off after a bad start: the release rules then. oom_adapt is on in every build.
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
           "load_pause", "pool_log",
           "np720", "valve_flex", "gov_depth", "flip64", "post_only", "two_canvas", "lock_rate", "spare", "tail_arena",
           "post_budget", "late_tail", "fade_hi"]
INI_KEYS = BETA_ON[20:]
MEM_ITEMS = BETA_ON[4:11]
ZERO_OFF = ("gov_depth", "valve_flex", "flip64", "post_only")   # their readers make "0" / "off" off in a release too
# BETAHEAL global beta_default reads; -DBETA_EXP_OFF=1 = this title's beta defaults were healed off
HEAL_GLOBAL = "#ifndef BETA_EXP_OFF\n#define BETA_EXP_OFF 0\n#endif\nstatic int g_beta_exp_off = BETA_EXP_OFF;\n"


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
    ("flip64", None, 0), ("flip64", "0", 0), ("flip64", "1", 0),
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
           0, 0, 1,
           0, 1, 0, 1,
           1, 0, 1, 0,
           0, 0, 0, 0]
# beta: on without a file, "0" / "off" = off, other text = the flag's value (np720 / gov_depth / valve_flex / flip64 too);
# load_gate: any text other than "0" / "off" = every title ("1" / "on" / "fam" never narrow it to the family)
BETA = [1, 1, 0, 0, 0, 1, 1,
        1, 0, 1,
        1, 0,
        1, 1, 0, 0, 1,
        1, 1, 1, 1,
        1, 0, 1,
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
        parts = [HEAL_GLOBAL, table, fn(m, "static int beta_default(const char *name)"),
                 fn(m, "static int beta_flag_eff(const char *t, int def, int zero_off)"),
                 fn(m, "static int load_gate_mode(const char *t, int fam)"),
                 fn(m, "static int load_gate_eff(const char *t, int fam, int def_all)")]
        # the readers' rule: load_gate -> load_gate_eff; gov_depth / valve_flex / flip64 zero_off 1; others zero_off 0
        body = "".join(
            f'    printf("%d\\n", {"load_gate_eff(" + lit(t) + ", " + str(f) + ", beta_default(\"load_gate\"))" if n == "load_gate" else "beta_flag_eff(" + lit(t) + ", beta_default(\"" + n + "\"), " + ("1" if n in ZERO_OFF else "0") + ")"});\n'
            for n, t, f in CASES)
        return ("#include <stdio.h>\n#include <string.h>\n#include <stddef.h>\n" + "".join(parts) +
                "int main(void) {\n" + body + "    return 0;\n}\n")

    def test_beta_vs_release(self) -> None:
        if not cc():
            self.skipTest("no host C compiler")
        src = self.harness()
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=0")], RELEASE)
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=1")], BETA)
        # BETAHEAL: a healed title in a beta gets the release rules for every flag
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=1", "-DBETA_EXP_OFF=1")], RELEASE)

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
        src = ("#include <stdio.h>\n#include <string.h>\n#include <stddef.h>\n#include <stdint.h>\n" + HEAL_GLOBAL +
               between(m, "static const char *const k_beta_on[]", "};") + "};\n" +
               fn(m, "static int beta_default(const char *name)") + core +
               "int main(void) {\n" + body + "    return 0;\n}\n")
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=1")], [1, 0, 0, 1, 1, 0] * len(MEM_ITEMS))
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=0")], [0, 0, 0, 1, 1, 0] * len(MEM_ITEMS))
        self.assertEqual([int(x) for x in run_c(src, "-DVCFG_IS_BETA=1", "-DBETA_EXP_OFF=1")],
                         [0, 0, 0, 1, 1, 0] * len(MEM_ITEMS))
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
        # beta21 (owner 2026-12-18): the experiments are beta defaults, BETAHEAL turns them off after a bad start
        for n in ("np720", "valve_flex", "gov_depth", "flip64"):
            self.assertIn(n, names)
        self.assertNotIn("oom_adapt", names)    # on in every build, not a beta experiment
        self.assertNotIn("TODO(beta21): add", self.main)   # the ported keys are in the table now
        self.assertEqual(self.main.count("static const char *const k_beta_on[]"), 1)
        ini = between(self.main, "static const char *const k_beta_ini[] = {", "};")
        self.assertEqual(re.findall(r'"([a-z0-9_]+)"', ini), INI_KEYS)

    def test_ini_keys_default(self) -> None:
        # the config keys: no key = beta_default (on in a beta, off in a release or on a healed title)
        if not cc():
            self.skipTest("no host C compiler")
        m = self.main
        src = ("#include <stdio.h>\n#include <string.h>\n#include <stddef.h>\n" + HEAL_GLOBAL +
               between(m, "static const char *const k_beta_on[]", "};") + "};\n" +
               between(m, "static const char *const k_beta_ini[]", "};") + "};\n" +
               fn(m, "static int beta_default(const char *name)") + fn(m, "static int beta_ini_bit(const char *name)") +
               "int main(void) {\n" +
               "".join(f'    printf("%d %d\\n", beta_default("{n}"), beta_ini_bit("{n}"));\n' for n in INI_KEYS) +
               '    printf("%d %d\\n", beta_default("np720"), beta_ini_bit("np720"));\n    return 0;\n}\n')
        bits = ["1", "2", "4"]
        self.assertEqual(run_c(src, "-DVCFG_IS_BETA=1"), [x for b in bits for x in ("1", b)] + ["1", "0"])
        self.assertEqual(run_c(src, "-DVCFG_IS_BETA=0"), [x for b in bits for x in ("0", b)] + ["0", "0"])
        self.assertEqual(run_c(src, "-DVCFG_IS_BETA=1", "-DBETA_EXP_OFF=1"), [x for b in bits for x in ("0", b)] + ["0", "0"])

    def test_ini_keys_wired(self) -> None:
        m = self.main
        d = fn(m, "static void cfg_defaults(fg_config_t *c)")
        self.assertIn("c->beta_ini_set   = 0;", d)
        for n, g in zip(INI_KEYS, ("post_budget", "late_tail", "fade_hi")):
            self.assertRegex(d, rf'c->{g}\s*= beta_default\("{n}"\);')
            self.assertNotIn(f"g_{g}", d)   # a load never writes the global default between two parses (the flip thread reads it)
        self.assertNotIn("g_beta_ini_set", d)
        commit = fn(m, "static void beta_ini_commit(const fg_config_t *c)")
        for g in ("post_budget", "late_tail", "fade_hi"):
            self.assertIn(f"g_{g} = c->{g};", commit)
        self.assertIn("g_beta_ini_set = c->beta_ini_set;", commit)
        rel = fn(m, "static void cfg_reload_from_disk(int force)")
        # once per poll, after the files, before the unchanged-hash return
        self.assertLess(rel.index("apply_adapt_ini(&c, &h);"), rel.index("beta_ini_commit(&c);"))
        self.assertLess(rel.index("beta_ini_commit(&c);"), rel.index("if (!force && h == g_last_disk_hash) return;"))
        early = fn(m, "static void load_early_adapt_cfg(void)")
        self.assertLess(early.index("apply_adapt_ini(&c, NULL);"), early.index("beta_ini_commit(&c);"))
        parse = fn(m, "static int parse_ini_file_ex(const char *path, fg_config_t *c, uint32_t *hash_io, int is_adapt)")
        save = fn(m, "static void cfg_save_game_ini(void)")
        for (n, g), bit in zip(zip(INI_KEYS, ("g_post_budget", "g_late_tail", "g_fade_hi")), (1, 2, 4)):
            # a key in the file decides (= 0 off in a beta too) and marks itself set
            self.assertIn(f'else if (strcmp(key, "{n}") == 0) {{ c->{g[2:]} = (val != 0); c->beta_ini_set |= {bit}; }}', parse)
            # the menu save writes only a set key: a beta default never lands in the file (BETAHEAL can turn it off)
            self.assertIn(f'if (g_beta_ini_set & {bit}) fprintf(f, "{n} = %d\\n", {g} ? 1 : 0);', save)
        note = fn(m, "static void beta_ini_note(void)")
        self.assertIn("if (!has) *v[i] = beta_default(k_beta_ini[i]);", note)
        self.assertIn('has ? "config" : "default"', note)
        load = m[m.index("plugin_load enter: title=%s"):]
        self.assertLess(load.index("beta_exp_heal();"), load.index("beta_ini_note();"))
        self.assertLess(load.index("beta_ini_note();"), load.index("debug_hooks_install();"))
        self.assertEqual(m.count("    beta_ini_note();"), 1)
        self.assertIn("if (beta_ini_bit(nm)) continue;", fn(m, "static void beta_defaults_note(void)"))

    def test_readers_wired(self) -> None:
        m = self.main
        self.assertIn('g_np_slim = beta_flag_fd(fd, "np_slim", 0);', fn(m, "static void np_slim_note(void)"))
        self.assertIn('on = beta_flag_fd(fd, "ring_auto", 0);', fn(m, "static int canvas_ring_auto(void)"))
        self.assertIn('g_scan_tail = beta_flag_fd(fd, "scan_tail", 0);', between(m, "static void scan_tail_note(void)", "\n}\n"))
        self.assertIn('beta_flag_fd(sceKernelOpen(LOG_DIR "/gov_depth", 0, 0), "gov_depth", 1)', m)
        self.assertIn('load_gate_eff(has ? t : NULL, fam, beta_default("load_gate"))', fn(m, "static int load_gate_read(void)"))
        self.assertIn('boot_flag_read(LOG_DIR "/oom_adapt", 1)', m)               # on in every build
        self.assertIn('g_valve_flex_on = beta_flag_fd(sceKernelOpen(LOG_DIR "/valve_flex", 0, 0), "valve_flex", 1);', m)
        np720 = fn(m, "static int np_720_flag(void)")
        self.assertIn('on = beta_flag_fd(sceKernelOpen(LOG_DIR "/np720", 0, 0), "np720", 0);', np720)
        self.assertIn("beta_flag_eff(has ? t : NULL, def, beta_zero_off(nm))", fn(m, "static void beta_defaults_note(void)"))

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
