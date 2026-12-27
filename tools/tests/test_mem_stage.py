#!/usr/bin/env python3
"""beta21 memory items: the gate table, mem_stage parsing and the flag file rule (classic/source/main.c "mem gate core").

The pure core is compiled with the host cc. Checks: the 9 items and their stages (BETA21_MEMORY_DESIGN 0.1), mem_stage
0..7 with default 7, a flag file with 0/off disables, a CUSA list enables only the listed titles, any other text enables,
no file gives the build default; mem_gate needs flag on, not struck and mem_stage >= the item's stage. Source checks:
plugin_load reads the flags and prints the BETADEF mem line.
"""
import pathlib
import subprocess
import sys
import tempfile

import host_cc  # noqa: E402  (tools/tests)

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN_C = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")


def between(src, a, b):
    s = src.find(a)
    assert s >= 0, f"marker not found: {a}"
    e = src.find(b, s)
    assert e > s, f"marker not found: {b}"
    return src[s:e]


CORE = between(MAIN_C, "/* mem gate core */", "/* end mem gate core */")
HARNESS = "#include <stdint.h>\n#include <stdio.h>\n#include <string.h>\n" + CORE + r"""
int main(void)
{
    for (int i = 0; i < MEM_N; i++) printf("ITEM %s %d %d\n", k_mem_items[i].name, k_mem_items[i].stage, mem_item_idx(k_mem_items[i].name));
    printf("IDX nope %d\n", mem_item_idx("nope"));
    const char *st[] = { "0", "1\n", " 3 ", "7", "8", "99", "abc", "", "-1", "5x" };
    for (int i = 0; i < 10; i++) printf("STAGE %d %d\n", i, mem_stage_parse(st[i]));
    printf("STAGE null %d\n", mem_stage_parse(NULL));
    const char *fl[] = { "0", "0\n", "off", " off\n", "1", "on", "yes", "", "CUSA00512", "CUSA00001 CUSA00512\n", "CUSA00001" };
    for (int i = 0; i < 11; i++)
        printf("FLAG %d %d %d\n", i, mem_flag_eff(fl[i], 0, "CUSA00512"), mem_flag_eff(fl[i], 1, "CUSA00512"));
    printf("FLAG null %d %d\n", mem_flag_eff(NULL, 0, "CUSA00512"), mem_flag_eff(NULL, 1, "CUSA00512"));
    printf("FLAG list_no_title %d\n", mem_flag_eff("CUSA00512", 1, ""));
    for (int item = 0; item < MEM_N; item++)
        for (int s = 0; s <= 7; s++)
            printf("GATE %d %d %d %d %d\n", item, s, mem_gate(1, 0, s, item), mem_gate(0, 0, s, item), mem_gate(1, 1, s, item));
    printf("GATEBAD %d %d\n", mem_gate(1, 0, 7, -1), mem_gate(1, 0, 7, MEM_N));
    return 0;
}
"""
EXPECT_ITEMS = [("sysflex_probe", 1), ("sysflex", 4), ("early_first", 3), ("gf_ladder", 5), ("res_plan", 2),
                ("borrow", 7), ("acq_probe", 0), ("load_pause", 7), ("pool_log", 0)]
# mem_stage texts "0", "1\n", " 3 ", "7", "8", "99", "abc", "", "-1", "5x"
EXPECT_STAGE = [0, 1, 3, 7, 7, 7, 7, 7, 7, 5]
# flag texts "0", "0\n", "off", " off\n", "1", "on", "yes", "", "CUSA00512", "CUSA00001 CUSA00512\n", "CUSA00001"
EXPECT_FLAG = [0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 0]
FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)
        print("FAIL:", msg)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        c = pathlib.Path(tmp) / "m.c"
        c.write_text(HARNESS, encoding="utf-8")
        exe = pathlib.Path(tmp) / "m"
        subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe)), check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.splitlines()

    items = [ln.split()[1:] for ln in out if ln.startswith("ITEM ")]
    check([(n, int(s)) for n, s, _ in items] == EXPECT_ITEMS, f"item table: {items}")
    check(all(int(ix) == i for i, (_, _, ix) in enumerate(items)), "mem_item_idx")
    check("IDX nope -1" in out, "unknown item")

    for i, want in enumerate(EXPECT_STAGE):
        check(f"STAGE {i} {want}" in out, f"mem_stage text #{i} -> {want}")
    check("STAGE null 7" in out, "no mem_stage file = 7")

    for i, want in enumerate(EXPECT_FLAG):
        check(f"FLAG {i} {want} {want}" in out, f"flag text #{i} -> {want} (any build default)")
    check("FLAG null 0 1" in out, "no file = build default")
    check("FLAG list_no_title 0" in out, "CUSA list without a title id = off")

    for ln in out:
        if ln.startswith("GATE "):
            item, s, on, noflag, struck = map(int, ln.split()[1:])
            check(on == int(s >= EXPECT_ITEMS[item][1]), f"gate stage: {ln}")
            check(noflag == 0 and struck == 0, f"gate flag/strike: {ln}")
    check("GATEBAD 0 0" in out, "gate bounds")

    load = between(MAIN_C, "    mem_flags_read();", "\n}\n")
    check("mem_defaults_note();" in load, "plugin_load prints the BETADEF mem line")
    reader = between(MAIN_C, "static void mem_flags_read(void)", "\n}\n")
    check("beta_default(k_mem_items[i].name)" in reader and 'LOG_DIR "/mem_stage"' in reader and "mem_strikes_read();" in reader,
          "mem_flags_read: beta default, mem_stage file, strikes")
    note = between(MAIN_C, "static void mem_defaults_note(void)", "\n}\n")
    check('"beta defaults mem: stage=%d(%s)"' in note and "STAGE(" in note and "mem_on(i)" in note, "BETADEF mem line")

    if FAILS:
        print(f"test_mem_stage: {len(FAILS)} failure(s)")
        sys.exit(1)
    print("test_mem_stage: all checks passed")


if __name__ == "__main__":
    main()
