#!/usr/bin/env python3
"""beta21 per-title strikes (BETA21_MEMORY_DESIGN 0.4; classic/source/main.c "mem gate core" + mem_strikes_read).

Host-compiled core: mem_strike_pick (the armed, not struck item with the highest stage; ties: the later item),
mem_crash_line (the last "=== CRASH" block's MEM: line gives the armed bits), mem_strike_parse/format round trip,
mem_names. Source checks: the crash MEM: line in debug_hooks.h carries armed=0x%x; mem_strikes_read counts a crash file
once (its mtime) and logs the strike line; a version upgrade deletes memstrike-<TITLE>.ini.
"""
import pathlib
import subprocess
import sys
import tempfile

import host_cc  # noqa: E402  (tools/tests)

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8")
DBG_H = (SRC / "debug_hooks.h").read_text(encoding="utf-8")


def between(src, a, b):
    s = src.find(a)
    assert s >= 0, f"marker not found: {a}"
    e = src.find(b, s)
    assert e > s, f"marker not found: {b}"
    return src[s:e]


CORE = between(MAIN_C, "/* mem gate core */", "/* end mem gate core */")
HARNESS = "#include <stdint.h>\n#include <stdio.h>\n#include <string.h>\n" + CORE + r"""
static void scan(const char *name, const char *const *lines, int n)
{
    MemCrashScan s;
    memset(&s, 0, sizeof(s));
    for (int i = 0; i < n; i++) mem_crash_line(&s, lines[i]);
    printf("SCAN %s crashes=%d has_mem=%d armed=0x%x flips=%u\n", name, s.crashes, s.has_mem, s.armed, s.flips);
}
int main(void)
{
    printf("PICK %d %d %d %d %d %d\n",
           mem_strike_pick(0, 0),
           mem_strike_pick(1u << MEM_SYSFLEX_PROBE, 0),
           mem_strike_pick((1u << MEM_SYSFLEX_PROBE) | (1u << MEM_GF_LADDER) | (1u << MEM_RES_PLAN), 0),
           mem_strike_pick((1u << MEM_SYSFLEX_PROBE) | (1u << MEM_GF_LADDER), 1u << MEM_GF_LADDER),
           mem_strike_pick((1u << MEM_BORROW) | (1u << MEM_LOAD_PAUSE), 0),
           mem_strike_pick(1u << MEM_SYSFLEX_PROBE, 1u << MEM_SYSFLEX_PROBE));
    const char *a[] = { "=== CRASH 2026-12-15 flips=420 sig=11", "  BUILD: x",
                        "  MEM: neo=1 stage=7 plan=none rung=0 sysflex=0K own_dm=0K own_flex=0K own_sys=0K sf_probe=6 armed=0x1" };
    scan("one", a, 3);
    const char *b[] = { "=== CRASH a flips=10",
                        "  MEM: neo=0 stage=7 plan=x rung=0 sysflex=0K own_dm=0K own_flex=0K own_sys=0K sf_probe=0 armed=0x18",
                        "=== CRASH b flips=99", "  BUILD: y" };
    scan("last_no_mem", b, 4);
    const char *c[] = { "  MEM: armed=0x1", "=== CRASH c flips=7", "MEM: x armed=0xffff" };
    scan("before_and_mask", c, 3);
    const char *d[] = { "=== CRASH d flips=5", "  MEM: no armed field" };
    scan("no_armed", d, 2);
    long long cs = -1;
    char buf[512];
    uint32_t st = (1u << MEM_SYSFLEX_PROBE) | (1u << MEM_POOL_LOG);
    int k = mem_strike_format(buf, sizeof(buf), st, 1765800000LL);
    uint32_t back = mem_strike_parse(buf, &cs);
    printf("FMT k=%d back=0x%x cs=%lld\n", k, back, cs);
    fputs(buf, stdout);
    back = mem_strike_parse("res_plan_off = 1\nsysflex_off = 0\nbogus_off = 1\nsysflex_probe_off = 1", &cs);
    printf("PARSE 0x%x cs=%lld\n", back, cs);
    back = mem_strike_parse(NULL, &cs);
    printf("PARSE_NULL 0x%x cs=%lld\n", back, cs);
    mem_names(buf, sizeof(buf), (1u << MEM_SYSFLEX_PROBE) | (1u << MEM_RES_PLAN));
    printf("NAMES %s\n", buf);
    mem_names(buf, sizeof(buf), 0);
    printf("NAMES %s\n", buf);
    return 0;
}
"""
FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)
        print("FAIL:", msg)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        c = pathlib.Path(tmp) / "s.c"
        c.write_text(HARNESS, encoding="utf-8")
        exe = pathlib.Path(tmp) / "s"
        subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe)), check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.splitlines()

    # item indexes: 0 sysflex_probe(stage 1), 3 gf_ladder(5), 4 res_plan(2), 5 borrow(7), 7 load_pause(7)
    check("PICK -1 0 3 0 7 -1" in out, f"pick: {[ln for ln in out if ln.startswith('PICK')]}")
    check("SCAN one crashes=1 has_mem=1 armed=0x1 flips=420" in out, "scan one block")
    check("SCAN last_no_mem crashes=2 has_mem=0 armed=0x0 flips=99" in out, "the last block wins; no MEM: line = no strike")
    check("SCAN before_and_mask crashes=1 has_mem=1 armed=0x1ff flips=7" in out, "MEM: before a block ignored; 9 bits")
    check("SCAN no_armed crashes=1 has_mem=1 armed=0x0 flips=5" in out, "MEM: without armed=")
    fmt = [ln for ln in out if ln.startswith("FMT ")][0]
    check("back=0x101" in fmt and "cs=1765800000" in fmt, f"format/parse round trip: {fmt}")
    check("crash = 1765800000" in out and "sysflex_probe_off = 1" in out and "pool_log_off = 1" in out, "format text")
    check("PARSE 0x11 cs=0" in out, "parse: only '<item>_off = 1' of known items")
    check("PARSE_NULL 0x0 cs=0" in out, "parse NULL")
    check("NAMES sysflex_probe+res_plan" in out and "NAMES none" in out, "names")

    mem_line = [ln for ln in DBG_H.splitlines() if '"  MEM: neo=' in ln]
    check(len(mem_line) == 1 and "armed=0x%x" in mem_line[0], "crash MEM: line with armed bits")
    reader = between(MAIN_C, "static void mem_strikes_read(void)", "\nstatic void mem_flags_read(void)")
    check("st.st_mtim.tv_sec == counted" in reader, "a crash file is counted once")
    check('STAGE("strike: %s off for %s' in reader, "strike line")
    check('"/memstrike-%s.ini"' in reader and "0x601" in reader, "strike file rewritten")
    upg = between(MAIN_C, "static void check_title_version_upgrade", "\n}\n")
    check('"/memstrike-%s.ini"' in upg, "a new version deletes the strikes")

    if FAILS:
        print(f"test_mem_strikes: {len(FAILS)} failure(s)")
        sys.exit(1)
    print("test_mem_strikes: all checks passed")


if __name__ == "__main__":
    main()
