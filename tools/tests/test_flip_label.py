#!/usr/bin/env python3
"""The label in the game's flip packet is written once (main.c, flip_tail_again).

A frame of the game goes out as two to four flips, and each of them needs a flip packet at its end. 0x68750778 and 0x68750781 carry a label of the game: the
driver makes a CP write of it. Copied word for word, that write came again with every further flip, late, into memory the game may have given back (GPU
protection fault of the CP) or in use again. The first flip keeps the label, all others go without.
"""
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import host_cc  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "classic/source/main.c").read_text(encoding="utf-8").replace("\r\n", "\n")

RIG = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
@FN@
int main(void)
{
    static const uint32_t kinds[][2] = { {0x68750777u, 0x68750777u}, {0x68750778u, 0x68750777u}, {0x68750780u, 0x68750780u}, {0x68750781u, 0x68750780u},
                                         {0x68750776u, 0x68750776u}, {0x68750779u, 0x68750779u} };
    for (unsigned k = 0; k < sizeof(kinds) / sizeof(kinds[0]); k++)
        for (uint32_t dw = 16; dw <= 128; dw++) {
            uint32_t t[128], o[130], keep[128];
            for (uint32_t i = 0; i < 128; i++) t[i] = 0xA0000000u + i;
            for (uint32_t i = 0; i < 130; i++) o[i] = 0x5A5A5A5Au;
            t[0] = 0xC0001000u | ((dw - 2u) << 16); t[1] = kinds[k][0];
            memcpy(keep, t, sizeof(t));
            flip_tail_again(o, t, dw);
            const int label = kinds[k][0] != kinds[k][1];
            if (memcmp(keep, t, sizeof(t))) return printf("the game's own packet was touched\n"), 1;
            if (o[0] != t[0] || o[1] != kinds[k][1]) return printf("kind %08x -> %08x\n", kinds[k][0], o[1]), 1;
            for (uint32_t i = 2; i < dw; i++)
                if (o[i] != (label && i < 5u ? 0u : t[i])) return printf("kind %08x dword %u: %08x\n", kinds[k][0], i, o[i]), 1;
            if (o[dw] != 0x5A5A5A5Au) return printf("wrote past %u dwords\n", dw), 1;
        }
    uint32_t none[4] = { 1, 2, 3, 4 };
    flip_tail_again(none, NULL, 0u);   // a flip by VideoOut has no packet (owe_flip)
    return none[0] == 1u && none[1] == 2u ? 0 : 1;
}
"""


def test_the_packet() -> None:
    i = MAIN.index("static void flip_tail_again(")
    fn = MAIN[i:MAIN.index("\n}\n", i) + 3]
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        c.write_text(RIG.replace("@FN@", fn), encoding="utf-8")
        exe = pathlib.Path(d) / "t.exe"
        subprocess.run(host_cc.cmd("-O1", "-Wall", "-Werror", str(c), "-o", str(exe)), check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout


def test_every_further_flip() -> None:
    i = MAIN.index("static int32_t flip_inner_ex(int has_wl")
    hook = MAIN[i:MAIN.index("int32_t sceGnmSubmitAndFlipCommandBuffers_hook(", i)]
    plain = re.findall(r"for \(uint32_t \w+ = 0; \w+ < (?:g_owed\.dw|tail_dw|dw); \w+\+\+\) ([\w.\[\] +]+) = ([\w.]+)\[\w+\]", hook)
    assert plain == [("g_owed.fb[i]", "g_owed.tail"), ("mine[base_n + ti]", "tail"), ("q[lt_n + i]", "fb")], plain   # the first flip has the label; the late DCB2 takes our copy
    for to in ("fb3", "fb2", "fb"):
        assert f"flip_tail_again({to}, tail, tail_dw);" in hook, to
    assert hook.count("flip_tail_again(fb2, tail, tail_dw);") == 2, "the third flip and the generated frame that is shown twice"
    owe = MAIN[MAIN.index("static void owe_flip("):]
    assert "g_owed.tail[i] = tail[i];" in owe[:owe.index("\n}\n")], "a flip the game asks for again brings the label again: it has been told of an error"
    sent = hook.index("int32_t rc = gnm_submit_and_flip_raw(has_wl, workload, ncount, d2, s2,")
    assert hook.index("flip_tail_again(fb, tail, tail_dw);") < sent < hook.index("q[lt_n + i] = fb[i];"), "copied before the first flip writes the label"


if __name__ == "__main__":
    test_the_packet()
    test_every_further_flip()
    print("OK")
