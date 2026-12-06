#!/usr/bin/env python3
"""late_dm (CUSA03173): alloc_mbufs reserve ladder and the profile flag, checked statically on plugin/source/main.c.

1. CUSA03173 is a builtin profile with late_dm = 1; every other builtin profile has late_dm = 0.
2. late_dm is parsed from the profile ini (profiles/<TID>.ini) like the other profile keys.
3. alloc_mbufs: late_dm titles walk the same reserve ladder as REF, 32/24/16/8 MiB (n = 4, so the 0 entry is never
   reached), then one last 4 MiB step, and never a 0 MiB reserve.
4. late_dm defers the GPU/work DirectMemory allocation out of plugin_load.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = (ROOT / "plugin" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def func_body(name):
    m = re.search(r"^static void \*" + name + r"\([^)]*\)\n\{\n(.*?)\n\}\n", SRC, re.M | re.S)
    assert m, name
    return m.group(1)


def test_profile_flag():
    table = re.search(r"g_builtin_profiles\[\] = \{\n(.*?)\n\};", SRC, re.S).group(1)
    rows = re.findall(r'\{\s*"(CUSA\d+)",\s*([^}]*?)\s*\}', table)
    assert rows
    flags = {tid: [x.strip() for x in vals.split(",")][-1] for tid, vals in rows}
    assert flags.get("CUSA03173") == "1", flags
    for tid, flag in flags.items():
        if tid != "CUSA03173":
            assert flag == "0", (tid, flag)
    assert re.search(r'g_prof = \{ "DEFAULT",[^}]*, 0 \};', SRC)
    assert 'strcmp(key, "late_dm") == 0' in SRC


def test_ladder():
    body = func_body("alloc_mbufs")
    m = re.search(r"reserves\[\] = \{ GARLIC_SAFETY_RESERVE, 24ull << 20, 16ull << 20, 8ull << 20, 0 \};", body)
    assert m, "ladder 32/24/16/8/0"
    assert re.search(r"#define GARLIC_SAFETY_RESERVE\s+\(?32ull << 20\)?", SRC), "first step is 32 MiB"
    # late_dm (not late_ref) uses n = 4: entries 32/24/16/8, the trailing 0 is unreachable
    assert re.search(r"int n = late_ref \? 5 : \(\(is_ref \|\| late_dm\) \? 4 : 1\);", body)
    # last step: 4 MiB, after the loop
    loop_end = body.index("return p;")
    step = re.search(r"if \(late_dm && !is_ref\) \{\n\s*void \*p = alloc_dm_ex\(total, 0x200000, 3 /\*WC_GARLIC\*/, "
                     r"g_prof\.high_mem_alloc, 4ull << 20\);", body)
    assert step and step.start() > loop_end
    # no late_dm path with a zero reserve
    assert not re.search(r"late_dm[^\n]*alloc_dm_ex\([^\n]*, 0\);", body)


def test_deferred_gpu():
    assert "g_deferred_ref_gpu = (a22_runtime_title() || g_prof.late_dm);" in SRC


def main():
    test_profile_flag()
    test_ladder()
    test_deferred_gpu()
    print("test_late_dm: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
