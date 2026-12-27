#!/usr/bin/env python3
"""Host verification of tools/vpad_daemon/vpad_daemon.c struct ABI (against OpenOrbis pad.h) & SEQ parser."""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(cfg["llvm_bin"])
OO_INC = pathlib.Path(cfg["openorbis_toolchain"]) / "include"
OUT = ROOT / "build" / "tests" / "vpad_daemon"
OUT.mkdir(parents=True, exist_ok=True)

TEST_C = r'''
#include <stdio.h>
#include <stddef.h>
#include <string.h>
#define VP_HOST_TEST 1
#include "vpad_daemon.c"
#include "pad.h"

int main(void) {
    int bad = 0;
    if (sizeof(VpPadData) != sizeof(OrbisPadData)) {
        printf("FAIL sizeof: VpPadData=%zu OrbisPadData=%zu\n", sizeof(VpPadData), sizeof(OrbisPadData));
        bad = 1;
    }
    if (offsetof(VpPadData, buttons) != offsetof(OrbisPadData, buttons) ||
        offsetof(VpPadData, lx) != offsetof(OrbisPadData, leftStick) ||
        offsetof(VpPadData, qx) != offsetof(OrbisPadData, quat) ||
        offsetof(VpPadData, ax) != offsetof(OrbisPadData, acell) ||
        offsetof(VpPadData, touch) != offsetof(OrbisPadData, touch) ||
        offsetof(VpPadData, connected) != offsetof(OrbisPadData, connected) ||
        offsetof(VpPadData, timestamp) != offsetof(OrbisPadData, timestamp) ||
        offsetof(VpPadData, count) != offsetof(OrbisPadData, count)) {
        printf("FAIL offset mismatch!\n");
        bad = 1;
    }
    VpStep st[8];
    int n = vp_parse_seq("3 120,4000,128,128,128,128,0,0 150,0 3200,6,128,0,255,128,0,255", st, 8);
    if (n != 3 || st[0].hold_ms != 120 || st[0].buttons != 0x4000u ||
        st[1].hold_ms != 150 || st[1].buttons != 0u ||
        st[2].hold_ms != 3200 || st[2].buttons != 6u || st[2].ly != 0 || st[2].rx != 255 || st[2].r2 != 255) {
        printf("FAIL vp_parse_seq n=%d\n", n);
        bad = 1;
    }
    VpPadData pkt;
    vp_fill_pad_packet(&pkt, DS4_BTN_TOUCHPAD | DS4_BTN_CROSS, 128, 128, 128, 128, 0, 0, 123456ULL);
    if (pkt.connected != 1 || pkt.count != 1 || pkt.qw != 1.0f || pkt.ay != -1.0f ||
        pkt.touch.fingers != 1 || pkt.touch.touch[0].x != 960 || pkt.touch.touch[0].y != 470) {
        printf("FAIL vp_fill_pad_packet\n");
        bad = 1;
    }
    /* Atomic SEQ via real vp_handle_cmd on a live VpDaemon with an active 2-step SEQ */
    VpDaemon d;
    vp_zero(&d, sizeof(d));
    d.vhandle = 1;
    d.seq[0].hold_ms = 777; d.seq[0].buttons = DS4_BTN_CROSS;
    d.seq[1].hold_ms = 888; d.seq[1].buttons = DS4_BTN_CIRCLE;
    d.seq_len = 2; d.seq_idx = 0; d.cur_btn = DS4_BTN_CROSS;
    char cmd[] = "SEQ 2 100,4000,128,128,128,128,0,0 BOGUS";
    char reply[256];
    int quit = 0;
    vp_handle_cmd(&d, cmd, reply, sizeof(reply), &quit);
    if (strncmp(reply, "ERR SEQ syntax", 14) != 0 ||
        d.seq_len != 2 || d.seq[0].hold_ms != 777 || d.seq[0].buttons != DS4_BTN_CROSS ||
        d.seq[1].hold_ms != 888 || d.seq[1].buttons != DS4_BTN_CIRCLE ||
        d.cur_btn != DS4_BTN_CROSS || quit != 0) {
        printf("FAIL live vp_handle_cmd atomic seq: reply=%s len=%d\n", reply, d.seq_len);
        bad = 1;
    }
    printf(bad ? "test_vpad_daemon: FAIL\n" : "test_vpad_daemon: PASS (OrbisPadData=%zu bytes exact)\n", sizeof(VpPadData));
    return bad;
}
'''

c_file = OUT / "test_vpad.c"
bc_file = OUT / "test_vpad.bc"
c_file.write_text(TEST_C, encoding="utf-8", newline="\n")
subprocess.run([
    str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin",
    "-I", str(ROOT / "tools" / "vpad_daemon"), "-I", str(OO_INC / "orbis" / "_types"),
    "-emit-llvm", "-c", str(c_file), "-o", str(bc_file)
], check=True)
r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc_file)], capture_output=True, text=True)
print(r.stdout.strip())
if r.returncode != 0:
    sys.exit(r.returncode)

sys.path.insert(0, str(ROOT / "tools"))
import ps4_pilot as P
seq = P.parse_step_tokens(["right*2", "cross", "wait:500", "l3+r3:3200"])
assert len(seq) == 9 and seq[0][1] == 0x20 and seq[4][1] == 0x4000 and seq[7] == (3200, 0x6, 128, 128, 128, 128, 0, 0)
print("ps4_pilot token parser: PASS")
