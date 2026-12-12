#!/usr/bin/env python3
"""Manual bug report is filed under the game that ran last, not the selected list row (beta19 triage K9).

Field evidence: reports/CUSA01780/20261212_193909_manual_92FBBC.txt was filed under the selected row CUSA01780,
its plugin log names `title CUSA03946`. list_traces() sorts by title ID, so tf[0] is not the last game:
newest_trace_title() (the real function, compiled for the host) picks the trace-/boot-<TITLE>.txt (not .prev)
with the latest mtime; the upload falls back to the selected row, then "GLOBAL".
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8")


def between(src: str, a: str, b: str) -> str:
    s = src.find(a)
    assert s >= 0, a
    e = src.find(b, s)
    assert e > s, b
    return src[s:e]


def check_sources() -> None:
    up = between(MAIN, "if (a->net_telemetry && a->telemetry_host[0]) {", "net_send_report(")
    assert "newest_trace_title(tf, nt, last, sizeof(last));" in up
    assert 'last[0] ? last : (a->ngames && a->sel >= 0 && a->sel < a->ngames) ? a->games[a->sel].id : "GLOBAL"' in up
    rep = between(MAIN, "static void do_report(App *a)", "\n}\n")
    assert 0 <= rep.find("list_traces(tf, 128, &terr)") < rep.find("newest_trace_title(tf, nt"), "tf is listed before use"
    assert '"manual", a->console_id' in rep and "net_send_report(a->telemetry_host, a->telemetry_port, tid," in rep


C_MAIN = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <sys/stat.h>
#define CHECK(x) do { if (!(x)) { printf("FAILED line %d: %s\n", __LINE__, #x); return 1; } } while (0)
%TYPE%
%FN%
int main(int argc, char **argv)
{
    (void)argc;
    char o[12];
    TraceFile tf[8]; int nt = 0; memset(tf, 0, sizeof(tf));
    newest_trace_title(tf, 0, o, sizeof(o)); CHECK(o[0] == 0);
    /* sorted by title like list_traces: CUSA01780 first, but CUSA03946 is the newest start */
    strcpy(tf[nt].id, "CUSA01780"); tf[nt++].prev = 0;
    strcpy(tf[nt].id, "CUSA03946"); tf[nt++].prev = 0;
    strcpy(tf[nt].id, "CUSA03946"); tf[nt++].prev = 1;
    strcpy(tf[nt].id, "CUSA09999"); tf[nt++].prev = 1;   /* only a .prev file, newest of all: never chosen */
    strcpy(tf[nt].id, "CUSA12555"); tf[nt++].prev = 0;   /* boot-only start (no trace file) */
    newest_trace_title(tf, nt, o, sizeof(o));
    CHECK(!strcmp(o, argv[1]));
    printf("OK\n");
    return 0;
}
"""


def touch(d: pathlib.Path, name: str, t: int) -> None:
    p = d / name
    p.write_text("x", encoding="utf-8")
    os.utime(p, (t, t))


def run_c() -> None:
    cc = next((shutil.which(c) for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
    if not cc:
        print("test_launcher_report_title: no host C compiler, function check skipped")
        return
    typ = between(MAIN, "typedef struct { char id[12]; int prev; } TraceFile;", "\n") + "\n"
    fn = between(MAIN, "static void newest_trace_title(", "\n}\n") + "\n}\n"
    with tempfile.TemporaryDirectory() as d:
        dp = pathlib.Path(d)
        cfg = dp / "bb_probe"
        cfg.mkdir()
        src = dp / "t.c"
        exe = dp / "t"
        src.write_text(C_MAIN.replace("%TYPE%", typ).replace("%FN%", fn), encoding="utf-8")
        subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                        f'-DCFGDIR="{cfg}"', "-o", str(exe), str(src)], check=True)

        def expect(want: str) -> None:
            out = subprocess.run([str(exe), want], capture_output=True, text=True)
            assert out.returncode == 0 and out.stdout.strip() == "OK", (want, out.stdout + out.stderr)

        base = 1_765_000_000
        touch(cfg, "trace-CUSA01780.txt", base)
        touch(cfg, "boot-CUSA01780.txt", base + 1)
        touch(cfg, "trace-CUSA03946.txt", base + 100)
        touch(cfg, "trace-CUSA03946.prev.txt", base + 50)
        touch(cfg, "trace-CUSA09999.prev.txt", base + 900)
        expect("CUSA03946")                       # the field case: not tf[0], not the .prev
        touch(cfg, "boot-CUSA12555.txt", base + 200)
        expect("CUSA12555")                       # a boot-only start (classic, no trace written) counts too
        touch(cfg, "trace-CUSA01780.txt", base + 300)
        expect("CUSA01780")


def main() -> int:
    check_sources()
    run_c()
    print("test_launcher_report_title: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
