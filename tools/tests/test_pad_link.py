#!/usr/bin/env python3
"""pad_keep.h, pad link core: the log says when the controller goes away and when it is there again.

The real struct and the real core on the host: nothing while the state stays, one line for a loss, one for the return, one for a pad that
left and came back between two looks (only the count of the library shows it), at most PAD_LINK_MAX lines in a start. The two fields stand
where ScePadData has them (connected 0x4c, connectedCount 0x68). Every line says how often the game has read. The system keeps the buttons
(top bit) for 2 s: nothing; for longer: one line, and one when it gives them back; 8 times at most, so that a pad that is lost after twenty
visits to the system's menu still has its line. Broken copies fail.
"""
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
KEEP = (ROOT / "classic/source/pad_keep.h").read_text(encoding="utf-8")
MAIN = (ROOT / "classic/source/main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
CORE = KEEP[KEEP.index("/* pad link core */"):KEEP.index("/* end pad link core */")]
STRUCT = MAIN[MAIN.rindex("typedef struct {", 0, MAIN.index("} __attribute__((packed)) PadDataRaw;")):]
STRUCT = STRUCT[:STRUCT.index("PadDataRaw;") + len("PadDataRaw;")]

PROGRAM = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
@STRUCT@
@CORE@
static int bad; static uint64_t now = 9000000; static uint32_t keeps;
static void look(int con, int count, const char *want)
{
    PadDataRaw p; char t[192] = "", w[192] = "";
    memset(&p, 0, sizeof(p)); p.connected = (uint8_t)con; ((uint8_t *)&p)[0x68] = (uint8_t)count; p.buttons = keeps | 0x4000u; now += 16000;
    const int r = pad_link(&p, now, 12, 7, t, sizeof(t));
    if (want) snprintf(w, sizeof(w), "%s; the game has read state 12 queue 7 times", want);
    if (r != (want != 0) || (want && strcmp(t, w))) { printf("con %d count %d: %d '%s', wanted '%s'\n", con, count, r, t, want ? w : "-"); bad = 1; }
}
static int lines_in(int ms, int count) { int k = 0; for (int i = 0; i < ms / 16; i++) { PadDataRaw p; char t[192]; memset(&p, 0, sizeof(p)); p.connected = 1; ((uint8_t *)&p)[0x68] = (uint8_t)count; p.buttons = keeps; now += 16000; k += pad_link(&p, now, 0, 0, t, sizeof(t)); } return k; }
int main(void)
{
    if (offsetof(PadDataRaw, connected) != 0x4c || offsetof(PadDataRaw, tail) + 0x10 != 0x68) { printf("the fields stand elsewhere\n"); return 1; }
    look(1, 1, "controller connected, connection 1");
    for (int i = 0; i < 100; i++) look(1, 1, 0);
    look(0, 1, "controller GONE, connection 1");
    look(0, 1, 0);
    look(1, 2, "controller connected, connection 2");
    look(1, 3, "controller connected, connection 3");   /* gone and back between two looks */
    /* the system keeps the buttons: a look at its menu is nothing, longer than 2 s is a line, and one more when the game has them again */
    keeps = 0x80000000u; if (lines_in(1900, 3)) { printf("1.9 s are a line\n"); bad = 1; }
    keeps = 0; look(1, 3, 0);
    keeps = 0x80000000u; if (lines_in(2016, 3)) { printf("the time was not started again\n"); bad = 1; }
    look(1, 3, "controller connected, connection 3, the system keeps its buttons"); look(1, 3, 0);
    look(0, 3, "controller GONE, connection 3");
    look(1, 4, "controller connected, connection 4");
    if (lines_in(2100, 4) != 1) { printf("kept again: no line\n"); bad = 1; }
    keeps = 0; look(1, 4, "controller connected, connection 4");
    int more = 0;
    for (int i = 0; i < 20; i++) { keeps = 0x80000000u; more += lines_in(3000, 4); keeps = 0; more += lines_in(100, 4); }
    if (more != 2 * ((int)PAD_LINK_KEPT_MAX - 2)) { printf("twenty visits to the system's menu: %d lines\n", more); bad = 1; }
    const int used = 4 + 5 + more;
    int lines = 0;
    for (int i = 0; i < 500; i++) {
        PadDataRaw p; char t[192]; memset(&p, 0, sizeof(p)); p.connected = (uint8_t)(i & 1);
        if (pad_link(&p, now += 16000, 4000000000u, 4000000000u, t, sizeof(t)) && ++lines && !(lines == (int)PAD_LINK_MAX - used) == !!strstr(t, "no more lines about it")) { printf("line %d: %s\n", lines, t); bad = 1; }
    }
    if (lines != (int)PAD_LINK_MAX - used) { printf("%d lines after %d\n", lines, used); bad = 1; }
    return bad;
}
"""


def run(core: str) -> "tuple[int, str]":
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t.exe"
        c.write_text(PROGRAM.replace("@STRUCT@", STRUCT).replace("@CORE@", core), encoding="utf-8")
        r = subprocess.run(["clang", "-std=c11", "-O1", "-Wall", "-Wno-deprecated-declarations", str(c), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            return 99, r.stderr[-3000:]
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr


def swap(a: str, b: str) -> str:
    assert CORE.count(a) == 1, (a, CORE.count(a))
    return CORE.replace(a, b)


fail = False
rc, out = run(CORE)
if rc:
    print(out)
    fail = True
M = (
    ("the count of the library is not looked at", swap(" | (uint32_t)p->tail[0x10] << 8", "")),
    ("the state is never kept", swap("    g_pl_was = is;\n", "")),
    ("no limit", swap(" || g_pl_n >= PAD_LINK_MAX", "")),
    ("no limit for the system's menu", swap(" && (was || g_pl_kept < PAD_LINK_KEPT_MAX)", "")),
    ("a look at the system's menu is a line", swap(" && now - g_pl_kept_t > PAD_LINK_KEPT_US", "")),
    ("the time is never started again", swap("g_pl_kept_t = 0;\n    else", ";\n    else")),
)
for name, core in M:
    rc, out = run(core)
    if rc != 1:
        print(f'FAIL: the broken copy "{name}" gives {rc}\n{out[-600:]}')
        fail = True
poll = MAIN[MAIN.index("static void *pad_poll_thread(void *arg)"):]
poll = poll[:poll.index("\n}\n")]
if not poll.index("if (r == 0) {") < poll.index("pad_link(&st") < poll.index("pad_menu_real(&st)"):
    print("FAIL: the menu's thread asks it for every good read")
    fail = True
print("test_pad_link:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
