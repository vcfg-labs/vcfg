#!/usr/bin/env python3
"""k_sup testing values (TESTING_UNSTABLE / TESTING_NO_MEMORY), card and settings text, the VCFG_DM_DIAG switch
(launcher side and the build_all.sh --dm-diag option)."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import host_cc  # noqa: E402  (tools/tests)

ROOT = Path(__file__).resolve().parents[2]
MAIN = (ROOT / "launcher/src/main.c").read_text(encoding="utf-8")
APP_C = (ROOT / "launcher/src/app.c").read_text(encoding="utf-8")
APP_H = (ROOT / "launcher/src/app.h").read_text(encoding="utf-8")
DB = ROOT / "tools/docker-build"


def rows():
    body = MAIN.split("k_sup[] = {", 1)[1].split("};", 1)[0]
    return dict(re.findall(r'\{ "(CUSA\d{5})", "[^"]+", ENGINE_\w+, (\w+) \}', body))


def helpers_c():
    """The app.h block between the enum and the end of no_memory_text, compiled on the host."""
    i = APP_H.index("enum { TESTING_NONE")
    j = APP_H.index("}\n", APP_H.index("static inline const char *no_memory_text")) + 2
    return "#include <stdio.h>\n#include <string.h>\n" + APP_H[i:j]


class T(unittest.TestCase):
    def test_enum_values(self):
        self.assertRegex(APP_H, r"TESTING_NONE = 0, TESTING_UNSTABLE = 1, TESTING_NO_MEMORY = 2")

    def test_table(self):
        r = rows()
        for t in ("CUSA18097", "CUSA12771", "CUSA15090", "CUSA20133"):
            self.assertEqual(r[t], "TESTING_NO_MEMORY", t)
        for t in ("CUSA10237", "CUSA19035"):
            self.assertEqual(r[t], "TESTING_UNSTABLE", t)
        for t, v in r.items():
            self.assertRegex(v, r"^(0|TESTING_UNSTABLE|TESTING_NO_MEMORY)$", t)

    def test_helpers_with_and_without_switch(self):
        drv = helpers_c() + r'''
int main(void){
  printf("%d%d%d|%d%d%d|%s|%s|%s\n", testing_blocks(0), testing_blocks(TESTING_UNSTABLE), testing_blocks(TESTING_NO_MEMORY),
         fg_locked(0), fg_locked(TESTING_UNSTABLE), fg_locked(TESTING_NO_MEMORY),
         no_memory_text(NM_CARD), no_memory_text(NM_SUB), no_memory_text(NM_GUIDE));
  return 0; }
'''
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "t.c"
            src.write_text(drv)
            for flag, want in (([], "011|000|NO FREE MEMORY|NATIVE, PLUGIN NOT LOADED|THIS GAME LEAVES NO MEMORY FOR GENERATED FRAMES."),
                               (["-DVCFG_DM_DIAG=1"], "010|001|MEMORY TEST|RECORDS MEMORY ONLY|THIS TEST BUILD ONLY RECORDS MEMORY.")):
                subprocess.run(host_cc.cmd("-Wall", "-Werror", *flag, str(src), "-o", f"{d}/t"), check=True)
                out = subprocess.run([f"{d}/t"], capture_output=True, text=True).stdout.strip()
                self.assertTrue(out.startswith(want), out)
                self.assertLessEqual(len(out.split("|")[2]), len("FG OFF/NO PLUGIN"))   # card label fits the card

    def test_diag_default_off(self):
        self.assertNotRegex(MAIN + APP_C + APP_H, r"(?m)^#define VCFG_DM_DIAG")
        self.assertEqual(MAIN.count("VCFG_DM_DIAG"), 3)   # comment, #ifdef of the flag writer, its call
        for f in list((ROOT / "launcher").rglob("Makefile")) + list((ROOT / "launcher").rglob("*.sh")):
            if f.is_file():
                self.assertNotIn("VCFG_DM_DIAG", f.read_text(encoding="utf-8"), str(f))
        self.assertRegex(MAIN, r"(?s)#ifdef VCFG_DM_DIAG\n// Switches memprobe on.*?\n#endif")
        self.assertIn('#ifdef VCFG_DM_DIAG\n    if (install) dm_diag_flags();\n#endif', MAIN)

    def test_flag_files_cover_aliases(self):
        m = re.search(r"(?s)static void dm_diag_flags\(void\)\n\{.*?\n\}\n", MAIN).group(0)
        self.assertIn("k_sup[i].testing == TESTING_NO_MEMORY", m)
        self.assertIn("k_vcfg_title_aliases", m)
        self.assertIn("sup_for_title(id)", m)
        self.assertIn("sup->testing == TESTING_NO_MEMORY", m)
        self.assertIn('CFGDIR "/memprobe_%s"', MAIN)
        # the regional copies are reached only through the alias table
        titles = (ROOT / "overlay/title_families.h").read_text(encoding="utf-8")
        self.assertEqual(rows().get("CUSA15090"), "TESTING_NO_MEMORY")
        for alias in ("CUSA14897", "CUSA15081"):
            self.assertRegex(titles, r'\{ "%s", "CUSA15090" \}' % alias)

    def test_card_number_is_native(self):
        self.assertIn("int fg_on = !a->turned_off && g->installed && !g->testing && g->s.fg;", APP_C)

    def test_fg_forced_and_locked(self):
        # config read: the loop that fills g->s ends with the force, before refresh_dev_status
        self.assertIn("if (fg_locked(g->testing)) g->s.fg = 1;   // a saved framegen=0", MAIN)
        self.assertEqual(MAIN.count("if (fg_locked(g->testing)) g->s.fg = 1;"), 2)   # load and wipe
        self.assertIn("!fg_locked(a->games[a->sel].testing)", APP_C)                  # CROSS on the card
        self.assertIn("a->row == 0 && a->tab == TAB_GAMES && fg_locked(a->games[a->sel].testing)", APP_C)   # FG row

    def test_texts(self):
        self.assertIn("else if (g->testing == TESTING_NO_MEMORY) cat(lab, no_memory_text(NM_CARD));", APP_C)
        self.assertIn('else if (g->testing) cat(lab, "UNSTABLE, OFF");', APP_C)
        self.assertIn("no_memory_text(NM_GUIDE)", APP_C)
        self.assertIn("no_memory_text(NM_SUB)", APP_C)
        self.assertEqual(len(re.findall(r"#ifdef VCFG_DM_DIAG", APP_C)), 0)   # one switch, in app.h

    def test_report_includes_mem(self):
        self.assertEqual(MAIN.count('"/mem-%s.txt"'), 2)
        self.assertEqual(MAIN.count('"memory probe"'), 2)

    def test_build_scripts_dm_diag_option(self):
        ba = (DB / "build_all.sh").read_text(encoding="utf-8")
        bi = (DB / "build_inner.sh").read_text(encoding="utf-8")
        rd = (DB / "README.md").read_text(encoding="utf-8")
        self.assertIn("--dm-diag) DMDIAG=1; shift ;;", ba)
        self.assertIn("DMDIAG=0", ba)                                   # off by default
        self.assertIn('"$BENCH" "$DEV" "$DMDIAG"', ba)
        self.assertIn("DMDIAG=${9:-0}", bi)
        self.assertEqual(bi.count("-DVCFG_DM_DIAG=1"), 1)
        self.assertIn('if [ "$DMDIAG" = 1 ]; then DMDEF=(-DVCFG_DM_DIAG=1); PKGFILE=VCFG_v$PKGVER-dmdiag.pkg; fi', bi)
        # the define is in the launcher compile array only, not in a plugin array
        self.assertEqual(bi.count('"${DMDEF[@]}"'), 1)
        self.assertGreater(bi.index('"${DMDEF[@]}"'), bi.index("# 3. Launcher + PKG"))
        self.assertIn("--dm-diag", rd)
        self.assertIn("-dmdiag.pkg", rd)
        for f in DB.glob("*.sh"):
            if f.name not in ("build_inner.sh", "build_all.sh"):
                self.assertNotIn("VCFG_DM_DIAG", f.read_text(encoding="utf-8"), f.name)
        subprocess.run(["bash", "-n", str(DB / "build_all.sh")], check=True)
        subprocess.run(["bash", "-n", str(DB / "build_inner.sh")], check=True)


if __name__ == "__main__":
    unittest.main()
