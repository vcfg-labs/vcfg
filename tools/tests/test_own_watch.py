#!/usr/bin/env python3
"""sysflex.h own_watch / own_marked: a title that runs low on FlexibleMemory beside an own pool gets no own pool from its next start on.

The real functions run on a made-up title: the memory falls, one mark is written, with the version in it; another version does not
follow it; without an own pool, before the pool is ready, or when the count fails, nothing is written."""
import pathlib
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "own_watch"
H = (SRC / "sysflex.h").read_text(encoding="utf-8")
B = (SRC / "busy_memo.h").read_text(encoding="utf-8")
M = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
C = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#define LOG_DIR "/d"
static const char *ver = "2.37"; 
#define VCFG_TRACE_VERSION ver
enum { NP_PENDING, NP_READY };
static struct { int src, own; } g_sfp; static struct { int st; } g_np; static uint32_t g_flips = 500; static const char *g_title_id = "T";
static int64_t flex; static char file[128]; static int have, writes, stages, logs, ro;
static int64_t ph_ps4_flex(void) { return flex; }
static int ph_ps4_read_text(const char *p, char *b, int n) { if (!have || strcmp(p, "/d/ownpool-T.low")) return -1; snprintf(b, (size_t)n, "%s", file); return (int)strlen(b); }
static int ph_ps4_write_text(const char *p, const char *t) { if (ro || strcmp(p, "/d/ownpool-T.low")) return -1; snprintf(file, sizeof(file), "%s", t); have = 1; writes++; return 0; }
#define STAGE(...) do { char s_[300]; snprintf(s_, sizeof(s_), __VA_ARGS__); stages++; } while (0)
#define np_logf(...) do { char s_[300]; snprintf(s_, sizeof(s_), __VA_ARGS__); logs++; } while (0)
@CODE@
#define MB (1ll << 20)
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void)
{
    uint64_t t = 0; const uint64_t s = 500000;
    CHECK(own_room(80 * MB, 32 * MB) && !own_room(80 * MB - 1, 32 * MB) && !own_room(-1, 32 * MB) && own_low(0) && own_low(8 * MB - 1) && !own_low(8 * MB) && !own_low(-1));
    flex = 1 * MB; own_watch(t += s); CHECK(!logs && !writes);                       /* no own pool: not looked at */
    g_sfp.src = g_sfp.own = 1; own_watch(t += s); CHECK(!logs && !writes);           /* not ready yet */
    g_np.st = NP_READY; flex = -1; own_watch(t += s); CHECK(!logs && !writes);       /* the count fails */
    flex = 60 * MB; own_watch(t += s); CHECK(logs == 1 && !writes);
    flex = 3 * MB; own_watch(t + 1); CHECK(logs == 1 && !writes);                    /* not more than twice a second */
    flex = 59 * MB; own_watch(t += s); flex = 70 * MB; own_watch(t += s); CHECK(logs == 1);
    flex = 20 * MB; own_watch(t += s); CHECK(logs == 2 && !writes && !own_marked());
    flex = 7 * MB; own_watch(t += s); CHECK(writes == 1 && stages == 1 && own_marked());
    flex = 1 * MB; own_watch(t += s); CHECK(writes == 1 && stages == 1);             /* once */
    ver = "2.38"; CHECK(!own_marked()); ver = "2.37"; CHECK(own_marked());
    puts("ok");
    return 0;
}
"""


def cut(a: str, b: str) -> str:
    i = H.index(a)
    return H[i:H.index(b, i)]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    code = (B[B.index("/* mark core"):B.index("/* end mark core */")] + cut("#define MP_OWN_SPARE", "/* own pool held")
            + cut("#define MP_OWN_LOW", "\n\n") + "\n" + cut("static void own_mark_path(", "static void *sfp_thread(void *arg)"))
    c, exe = OUT / "t.c", OUT / "t.exe"
    c.write_text(C.replace("@CODE@", code), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-Wall", "-Wno-unused-but-set-variable", "-Wno-unused-but-set-global", "-Werror", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    assert "&& !own_marked();" in M and "own_watch(sceKernelGetProcessTime());" in M[M.index("static void *io_thread("):]
    # the exchange of memory at one address is tried in dev builds only, behind a pool that is ready, on a piece of its own
    f = (SRC / "sf_fast.h").read_text(encoding="utf-8")
    i = f.index("static void sff_swap_try(")
    assert f.rindex("#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE", 0, i) > f.rindex("#endif", 0, i) if "#endif" in f[:i] else True
    assert H.index("&n->st, NP_READY, __ATOMIC_RELEASE") < H.index("sff_swap_try(hint)")
    print("test_own_watch: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
