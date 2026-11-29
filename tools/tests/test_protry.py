#!/usr/bin/env python3
"""PROTRY (2026-11-27): the PS4 Pro try mode - decision logic, on-screen texts, base-console invariance, launcher switch.

A. prodiag.h pro_gate: Pro x switch x strike x output (1080p 8_8_8_8 / 1080p 10-bit SDR / 1080p HDR PQ / 1440p / 1800p /
   2160p / 2160p HDR / an unknown 1080p format) against an independent spec; pro_gate_tag / pro_gate_name;
   pro_try_flag_mode (the dev flag file: off / try / "classic" = the old classic 2.36 trial). The 30 beta14 Pro sessions
   (BETALOGS_1127, frame size / format / 60 fps from their logs) through the gate: which would take the normal path.
B. vnotify.c VN_PRO: every PRO_G_* code has its own text, "VCFG: ..." <= 80 characters; the codes vnotify.c switches on
   are the prodiag.h values. PROPATH (2026-11-29): no L2 switch any more - the texts point at 06 BETA R2 (FG PATH),
   2-7 (the canvas try under FG PATH NEW) name AUTO's classic fallback, 8-10 are the classic side's notices.
C. main.c / canvas_live.h wiring: the gate is computed only behind g_is_neo > 0; every changed condition that a base PS4
   evaluates is extracted from the source and evaluated in C against the f851d5b expression for g_is_neo = 0 and all
   other inputs (bit-identical); the new blocks are guarded; the strike guard is the pro_try strike file (armed before
   the canvas, removed after PRO_CV_GOOD_FRAMES generated frames, refusals clear it, the crash handler only before
   the survive mark); the PROTRY line is emitted from prodiag_log_frame120 (Pro only).
D. launcher: pro_try=0/1 round trip vcfg_launcher.ini -> App -> config-<CUSA>.ini -> the plugin's own key parser
   (ini_parse_kv_int extracted from classic/source/main.c) - kept harmless, the plugin ignores pro_try since PROPATH;
   L2 is no longer mapped on 06 BETA; the R2 FG PATH change deletes the strike files (canvas and classic)
   the plugin writes (same path).
"""
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(cfg["llvm_bin"])
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "protry"
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8")
CANVAS_H = (SRC / "canvas_live.h").read_text(encoding="utf-8")
HOOKS_H = (SRC / "debug_hooks.h").read_text(encoding="utf-8")
LMAIN = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8")
LAPP = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8")
LAPPH = (ROOT / "launcher" / "src" / "app.h").read_text(encoding="utf-8")
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL:", what)


def run_c(name, src, inc=(SRC,)):
    OUT.mkdir(parents=True, exist_ok=True)
    c = OUT / f"{name}.c"
    bc = OUT / f"{name}.bc"
    c.write_text(src, encoding="utf-8", newline="\n")
    cmd = [str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w"]
    for i in inc:
        cmd += ["-I", str(i)]
    r = subprocess.run(cmd + ["-emit-llvm", "-c", str(c), "-o", str(bc)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-3000:])
        fails.append(f"{name}: compile failed")
        return ""
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True)
    out = r.stdout.decode("utf-8", "replace")
    if r.returncode != 0:
        print(out[-3000:])
        fails.append(f"{name}: exit {r.returncode}")
    return out


# ---------------------------------------------------------------------------------------------------------------- A
OUTS = [  # name, w, h, dfmt, fmt
    ("1080p_8888", 1920, 1080, 10, 0x80000000), ("1080p_8888_srgb", 1920, 1080, 10, 0x80002200),
    ("1080p_10bit", 1920, 1080, 9, 0x88000000), ("1080p_hdrpq", 1920, 1080, 9, 0x88740000),
    ("1080p_odd", 1920, 1080, 5, 0x80001000), ("1440p_8888", 2560, 1440, 10, 0x80000000),
    ("1440p_hdrpq", 2560, 1440, 9, 0x88740000), ("1800p", 3200, 1800, 10, 0x80000000),
    ("2160p_8888", 3840, 2160, 10, 0x80000000), ("2160p_10bit", 3840, 2160, 9, 0x88000000),
    ("2160p_hdrpq", 3840, 2160, 9, 0x88740000), ("720p", 1280, 720, 10, 0x80000000),
]
G = dict(BASE=0, OK=1, OFF=2, STRUCK=3, RES=4, RES_HDR=5, HDR=6, FMT=7)


def spec(neo, try_on, struck, w, h, dfmt, fmt):
    if not neo:
        return G["BASE"]
    hdr = fmt == 0x88740000
    if (w, h) != (1920, 1080):
        return G["RES_HDR"] if hdr else G["RES"]
    if hdr:
        return G["HDR"]
    if not (dfmt == 10 or (dfmt == 9 and fmt == 0x88000000)):
        return G["FMT"]
    if not try_on:
        return G["OFF"]
    return G["STRUCK"] if struck else G["OK"]


# the 30 beta14 Pro sessions (out/sessions.json via port/scan/protry/pro_sessions.py): title, w, h, fmt, 60 fps native
SESS = [
    ("CUSA18008", 3840, 2160, 0x88000000, 1), ("CUSA08519", 3840, 2160, 0x80002200, 0), ("CUSA18723", 3200, 1800, 0x80000000, 1),
    ("CUSA08519", 3840, 2160, 0x80002200, 0), ("CUSA10249", 2560, 1440, 0x88740000, 0), ("CUSA10326", 2560, 1440, 0x80000000, 0),
    ("CUSA18740", 3840, 2160, 0x80000000, -1), ("CUSA18740", 3840, 2160, 0x80000000, 1), ("CUSA24899", 1920, 1080, 0x80000000, 0),
    ("CUSA00918", 2560, 1440, 0x88000000, 0), ("CUSA18723", 3200, 1800, 0x80000000, 0), ("CUSA01015", 3840, 2160, 0x80000000, 1),
    ("CUSA01015", 3840, 2160, 0x80000000, 1), ("CUSA26619", 1920, 1080, 0x80000000, 1), ("CUSA17722", 3840, 2160, 0x88000000, 0),
    ("CUSA01015", 3840, 2160, 0x80000000, 1), ("CUSA33388", 3840, 2160, 0x88000000, 1), ("CUSA08519", 1920, 1080, 0x80002200, 0),
    ("CUSA34384", 3840, 2160, 0x88000000, 0), ("CUSA18740", 3840, 2160, 0x80000000, 1), ("CUSA27107", 1920, 1080, 0x88000000, 0),
    ("CUSA24899", 1920, 1080, 0x80000000, 0), ("CUSA57220", 1920, 1080, 0x88000000, 0), ("CUSA13323", 3840, 2160, 0x80000000, 0),
    ("CUSA13323", 3840, 2160, 0x80000000, 0), ("CUSA08519", 1920, 1080, 0x80002200, 0), ("CUSA08519", 1920, 1080, 0x80002200, 0),
    ("CUSA18740", 3840, 2160, 0x80000000, 1), ("CUSA24899", 1920, 1080, 0x80000000, 0), ("CUSA26619", 1920, 1080, 0x80000000, 1),
]
assert len(SESS) == 30


def dfmt_of(fmt):
    return 9 if (fmt >> 24) == 0x88 else 10


cases = []
for neo in (0, 1):
    for try_on in (0, 1):
        for struck in (0, 1):
            for name, w, h, d, f in OUTS:
                cases.append((neo, try_on, struck, w, h, d, f, spec(neo, try_on, struck, w, h, d, f), name))
body = "".join(
    f'    if (pro_gate({n}, {t}, {s}, {w}u, {h}u, {d}u, 0x{f:08x}u) != {e}) {{ printf("FAIL gate neo={n} try={t} strike={s} {nm}: %d != {e}\\n", '
    f'pro_gate({n}, {t}, {s}, {w}u, {h}u, {d}u, 0x{f:08x}u)); bad = 1; }}\n'
    for n, t, s, w, h, d, f, e, nm in cases)
sess_body = "".join(
    f'    printf("SESS %d %s %d\\n", {i}, "{tt}", pro_gate(1, 1, 0, {w}u, {h}u, {dfmt_of(f)}u, 0x{f:08x}u));\n'
    for i, (tt, w, h, f, _) in enumerate(SESS))
CA = r'''
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "prodiag.h"
int main(void) {
    int bad = 0;
''' + body + r'''
    /* names / tags: one per code, refusals carry a tag, BASE / OK none */
    for (int c = 0; c < PRO_G_COUNT; c++) {
        const char *t = pro_gate_tag(c);
        if ((c == PRO_G_BASE || c == PRO_G_OK) != (t == NULL)) { printf("FAIL tag %d\n", c); bad = 1; }
        if (t && strncmp(t, "PRO ", 4) != 0) { printf("FAIL tag prefix %d\n", c); bad = 1; }
        if (!strcmp(pro_gate_name(c), "not_reached")) { printf("FAIL name %d\n", c); bad = 1; }
    }
    if (strcmp(pro_gate_name(-1), "not_reached")) { printf("FAIL name -1\n"); bad = 1; }
    /* the dev flag file */
    struct { const char *t; int e; } fl[] = {
        { NULL, 0 }, { "0", 0 }, { "1", 1 }, { "*", 1 }, { "", 1 }, { "CUSA08519", 1 }, { "CUSA00001", 0 },
        { "classic", 2 }, { "classic CUSA08519", 2 }, { "classic CUSA00001", 0 }, { "0 classic", 0 }, { "CUSA08519\n", 1 } };
    for (unsigned i = 0; i < sizeof(fl) / sizeof(fl[0]); i++)
        if (pro_try_flag_mode(fl[i].t, "CUSA08519") != fl[i].e) { printf("FAIL flag %u: %d\n", i, pro_try_flag_mode(fl[i].t, "CUSA08519")); bad = 1; }
    if (PRO_CV_GOOD_FRAMES < 300u || PRO_CV_GOOD_FRAMES > 1800u) { printf("FAIL survive mark\n"); bad = 1; }
''' + sess_body + r'''
    printf(bad ? "A: FAILED\n" : "A: OK\n");
    return bad;
}
'''
outA = run_c("protry_a", CA)
check("A: OK" in outA, "A: pro_gate / flag / names")
sess_gate = {}
for line in outA.splitlines():
    m = re.match(r"SESS (\d+) (CUSA\d{5}) (\d+)", line)
    if m:
        sess_gate[int(m[1])] = int(m[3])
if len(sess_gate) == 30:
    ok_idx = [i for i in range(30) if sess_gate[i] == G["OK"]]
    ok_real = [i for i in ok_idx if SESS[i][4] == 0]   # 60 fps natives are refused before the gate matters
    res_idx = [i for i in range(30) if sess_gate[i] in (G["RES"], G["RES_HDR"]) and SESS[i][4] == 0]
    print(f"A: beta14 Pro sessions through the gate (switch on): {len(ok_idx)} pass ({len(ok_real)} not 60 fps native), "
          f"{len(res_idx)} above 1080p and not 60 fps native (1 more died before frame 120)")
    check(len(ok_real) == 8, "A: 8 of the 30 sessions take the normal path with the switch on (5 x 8_8_8_8 1080p + 3 ... )")
    check(sorted({SESS[i][0] for i in ok_real}) == ["CUSA08519", "CUSA24899", "CUSA27107", "CUSA57220"], "A: titles in group a/c/d")
    check(len(res_idx) == 10, "A: 10 sessions above 1080p (group b)")
else:
    check(False, "A: session replay missing")

# ---------------------------------------------------------------------------------------------------------------- B
CB = r'''
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#define VN_HOST 1
#include "vnotify.c"
#include "prodiag.h"
uint64_t vn_now(void) { return 1; }
void vn_host_send(const char *t) { (void)t; }
int vn_host_flag(char *b, int cap) { (void)b; (void)cap; return -1; }
int main(void) {
    int bad = 0;
    char t[VN_LEN], seen[16][VN_LEN];
    uint32_t wh = (3840u << 16) | 2160u;
    for (int c = PRO_G_OFF; c < PRO_G_COUNT; c++) {
        size_t n = vn_format(t, sizeof(t), VN_PRO, (uint32_t)c, c == PRO_G_FMT ? 0x80001000u : wh, NULL);
        printf("TEXT %d %s\n", c, t);
        if (strncmp(t, "VCFG: ", 6) || n == 0 || vn_utf8_chars(t) > VN_MAX_CHARS) { printf("FAIL text %d\n", c); bad = 1; }
        strcpy(seen[c], t);
        for (int k = PRO_G_OFF; k < c; k++) if (!strcmp(seen[k], t)) { printf("FAIL same text %d %d\n", k, c); bad = 1; }
    }
    /* PROPATH: no switch to offer (was: the one-time L2 offer, PROTRY); the texts name R2 / FG PATH, never L2 */
    if (!strstr(seen[PRO_G_OFF], "06 BETA") || !strstr(seen[PRO_G_OFF], "R2")) { printf("FAIL off names the setting\n"); bad = 1; }
    for (int c = PRO_G_OFF; c < PRO_G_COUNT; c++) if (strstr(seen[c], "L2")) { printf("FAIL text %d names L2\n", c); bad = 1; }
    for (int c = PRO_G_RES; c <= PRO_G_FMT; c++) if (!strstr(seen[c], "AUTO")) { printf("FAIL text %d: AUTO's fallback\n", c); bad = 1; }
    for (uint32_t c = PRO_N_CLS_OFF; c <= PRO_N_CLS_WD; c++) {
        size_t n = vn_format(t, sizeof(t), VN_PRO, c, 0, NULL);
        printf("TEXT %u %s\n", c, t);
        if (strncmp(t, "VCFG: ", 6) || n == 0 || vn_utf8_chars(t) > VN_MAX_CHARS || strstr(t, "L2")) { printf("FAIL text %u\n", c); bad = 1; }
        for (int k = PRO_G_OFF; k < PRO_G_COUNT; k++) if (!strcmp(seen[k], t)) { printf("FAIL same text %u\n", c); bad = 1; }
    }
    if (!strstr(seen[PRO_G_RES], "3840x2160") || !strstr(seen[PRO_G_RES], "1080p")) { printf("FAIL res\n"); bad = 1; }
    if (!strstr(seen[PRO_G_RES_HDR], "HDR") || !strstr(seen[PRO_G_HDR], "SDR")) { printf("FAIL hdr\n"); bad = 1; }
    if (!strstr(seen[PRO_G_FMT], "0x80001000")) { printf("FAIL fmt\n"); bad = 1; }
    if (!strstr(seen[PRO_G_STRUCK], "R2")) { printf("FAIL strike re-arm\n"); bad = 1; }
    if (vn_fg_kind(VN_PRO)) { printf("FAIL VN_PRO must not wait for the FG gate\n"); bad = 1; }
    printf(bad ? "B: FAILED\n" : "B: OK\n");
    return bad;
}
'''
outB = run_c("protry_b", CB)
check("B: OK" in outB, "B: VN_PRO texts")
for line in outB.splitlines():
    if line.startswith("TEXT"):
        print("  " + line)

# ---------------------------------------------------------------------------------------------------------------- C


def func(src, sig):
    i = src.index(sig)
    j = src.index("\n}\n", i)
    return src[i:j]


sta = func(MAIN_C, "static void safe_try_activate(uint32_t handle)")
check(re.search(r"if \(g_is_neo > 0 && g_canvas_mode\) \{\s*g_pro_gate_code = pro_gate\(1, g_pro_cv_try, g_pro_cv_struck,", sta) is not None,
      "C: the gate is computed only behind g_is_neo > 0")
check("int pro_cv_ok = 0;" in sta, "C: pro_cv_ok is 0 unless the Pro gate passes")
check(re.search(r"if \(g_is_neo > 0 && !pro_cv_ok && !\(g_pro_auto && g_pro_gate_code >= PRO_G_RES\)\) \{[^}]*pro_gate_refuse\(\);\s*return;", sta) is not None,
      "C: a Pro start the canvas cannot take is refused with the gate's own reason (PROPATH: but AUTO's output refusals take the base memo route)")
check("if (g_is_neo > 0 && !g_pro_auto) {" in sta, "C: PROPATH - only outside AUTO a Pro writes no classic memo")
arm = re.search(r"if \(g_is_neo > 0 && g_canvas_mode && pro_cv_ok\) \{(.*?)\n    \}", sta, re.S)
check(arm is not None and "pro_try_strike_write(" in arm[1] and "g_pro_cv_active, 1" in arm[1] and "g_pro_try_strike_armed, 1" in arm[1],
      "C: the strike is armed (written) before the canvas starts")
check(arm is not None and sta.index("pro_try_strike_write(\"armed: canvas") < sta.index("CANVAS DISPLAY BUDGET"),
      "C: armed before the later refusals (they clear it through safe_refuse)")
sr = func(MAIN_C, "static void safe_refuse(const char *why)")
check("g_pro_cv_active, 0" in sr and "sceKernelUnlink(sp)" in sr, "C: a refusal before the canvas ran clears the strike")
good = func(MAIN_C, "static void pro_cv_note_good_fg_frame(void)")
check("PRO_CV_GOOD_FRAMES" in good and "pro_try_strike_clear()" in good and "g_pro_cv_cleared, 1" in good,
      "C: the strike goes after PRO_CV_GOOD_FRAMES generated frames")
check(MAIN_C.count("if (g_is_neo > 0 && rc == 0 && r2 == 0) pro_cv_note_good_fg_frame();") == 1 and
      MAIN_C.count("if (g_is_neo > 0 && s_rc == 0 && vr1 == 0 && vr2 == 0) pro_cv_note_good_fg_frame();") == 1,
      "C: both generated-frame sites count for the try (next to late60), Pro only")
check("g_pro_try_active || (g_pro_cv_active && !g_pro_cv_cleared)" in HOOKS_H, "C: the crash handler marks a try only before it survived")
pl = func(MAIN_C, "static void prodiag_log_frame120(uint32_t handle)")
check('STAGE("PROTRY: %s", pa);' in pl and 'lg("PROTRY: %s | %s\\n", pa, pb);' in pl, "C: the PROTRY line (boot + trace)")
for k in ("try=", "src=", "gate=", "path=", "result=", "strike=", "out=", "buf=", "fmt=", "dfmt=", "hdr_pq=", "bufs=",
          "free2m=", "pool=", "need=", "fits_cv="):
    check(k in pl, f"C: PROTRY line has {k}")
check(MAIN_C.count("if (g_is_neo > 0) prodiag_log_frame120(handle);") == 1, "C: the PROTRY line is Pro only")
lad = func(MAIN_C, "static void ladder_finish_frame120(uint32_t handle)")
check(lad.count("if (!g_pro_gate_said) vn_event_full(VN_LADDER_SCAN_ONLY") == 3, "C: the ladder adds no second text after VN_PRO")
check("g_pro_gate_said = 1;" in func(MAIN_C, "static void pro_gate_say(void)"), "C: pro_gate_say marks the reason said")
pload = MAIN_C[MAIN_C.index("g_pro_cv_try = 0;\n        g_pro_auto = 0;"):]   # PROPATH: the reset block grew
pload = pload[:pload.index("g_ladder_canvas_boot = 0;")]
check(re.search(r"if \(g_is_neo > 0\) \{.*int want_try = fmode == 2;", pload, re.S) is not None and "g_cfg.pro_try" not in pload,
      "C: PROPATH - config pro_try is ignored, the flag word 'classic' keeps the dev trial")
check("g_pro_cv_try = pp == FGP_PRO_CANVAS;" in MAIN_C, "C: PROPATH - the canvas try comes from fgp_pro_start")

# base invariance: the changed conditions a base PS4 evaluates, new text extracted from the source, against f851d5b
EXPR = []


def grab(src, pat, what):
    m = re.search(pat, src, re.S)
    check(m is not None, f"C: found {what}")
    return m[1] if m else "0"


e_fmt_new = grab(sta, r"if \(g_canvas_mode && \((\(g_is_neo && !pro_cv_ok\) \|\| g_bw != 1920u \|\| g_bh != 1080u \|\| !cv_dfmt_ok\(g_t_dfmt, g_cv_scanout_fmt\))\)\) \{",
                 "the canvas format condition")
e_fmt_old = "g_is_neo || g_bw != 1920u || g_bh != 1080u || !cv_dfmt_ok(g_t_dfmt, g_cv_scanout_fmt)"
e_10_new = grab(sta, r"!g_cv_10bit && !g_detected_60fps &&\s*(\(!g_is_neo \|\| pro_cv_ok\)) && g_bw == 1920u", "the 10-bit step-3 term")
e_10_old = "!g_is_neo"
e_fw_new = grab(sta, r"\"CANVAS HDR PQ\" :\s*(\(g_is_neo && !pro_cv_ok && !g_pro_auto\)) \? \"CANVAS NEO\"", "the fwhy term")
e_fw_old = "g_is_neo"
bl = func(CANVAS_H, "static uint32_t canvas_build_locked(")
check("|| pitch < 1920u || g_is_neo) {" in bl, "C: canvas_build_locked itself is unchanged (canvas_live.h byte-identical)")
# canvas_live.h reads g_is_neo through main.c's macro around its #include (only there)
inc = MAIN_C.index('#include "canvas_live.h"')
e_cv_new = grab(MAIN_C[inc - 600:inc + 60], r"#define g_is_neo (\(g_is_neo && !g_pro_cv_active\))\n#include \"canvas_live.h\"\n#undef g_is_neo",
                "the macro around canvas_live.h")
e_cv_old = "g_is_neo"
check(MAIN_C.count("#define g_is_neo") == 1 and MAIN_C.count("#undef g_is_neo") == 1, "C: the macro covers canvas_live.h only")
check("if (m == 8 && !g_bench_enabled && g_is_neo <= 0) {\n            // C236T2" in MAIN_C, "C: the 2.36 tier stays base-only (c236 owner's rule)")
e_c236_new = e_c236_old = "g_is_neo <= 0"
CC = r'''
#include <stdio.h>
#include <stdint.h>
static int g_is_neo, pro_cv_ok, g_bw, g_bh, g_t_dfmt, g_cv_scanout_fmt, g_pro_cv_active, g_pro_cv_try, okfmt, g_pro_auto;
static int cv_dfmt_ok(int a, int b) { (void)a; (void)b; return okfmt; }
#define __atomic_load_n(p, o) (*(p))
int main(void) {
    int bad = 0, n = 0;
    int ws[2] = { 1920, 3840 }, hs[2] = { 1080, 2160 };
    g_is_neo = 0;   /* base PS4 */
    for (int wi = 0; wi < 2; wi++) for (int hi = 0; hi < 2; hi++) for (okfmt = 0; okfmt < 2; okfmt++)
    for (pro_cv_ok = 0; pro_cv_ok < 2; pro_cv_ok++) for (g_pro_cv_active = 0; g_pro_cv_active < 2; g_pro_cv_active++)
    for (g_pro_cv_try = 0; g_pro_cv_try < 2; g_pro_cv_try++) {
        g_bw = ws[wi]; g_bh = hs[hi]; n++;
        if ((!!(@FN@)) != (!!(@FO@))) { printf("FAIL format condition\n"); bad = 1; }
        if ((!!(@TN@)) != (!!(@TO@))) { printf("FAIL 10-bit term\n"); bad = 1; }
        if ((!!(@WN@)) != (!!(@WO@))) { printf("FAIL fwhy term\n"); bad = 1; }
        if ((!!(@VN@)) != (!!(@VO@))) { printf("FAIL canvas_build_locked term\n"); bad = 1; }
        if ((!!(@CN@)) != (!!(@CO@))) { printf("FAIL c236 condition\n"); bad = 1; }
    }
    /* and on a Pro the new terms really differ (the try mode exists) */
    g_is_neo = 1; g_bw = 1920; g_bh = 1080; okfmt = 1; pro_cv_ok = 1; g_pro_cv_active = 1; g_pro_cv_try = 1;
    if ((@FN@) || !(@TN@) || (@VN@)) { printf("FAIL Pro try terms\n"); bad = 1; }
    pro_cv_ok = 0; g_pro_cv_active = 0; g_pro_cv_try = 0;
    if (!(@FN@) || (@TN@) || !(@VN@)) { printf("FAIL Pro default terms = f851d5b\n"); bad = 1; }
    printf("C: %d base input combinations, %s\n", n, bad ? "FAILED" : "OK");
    return bad;
}
'''
for k, v in (("@FN@", e_fmt_new), ("@FO@", e_fmt_old), ("@TN@", e_10_new), ("@TO@", e_10_old), ("@WN@", e_fw_new),
             ("@WO@", e_fw_old), ("@VN@", e_cv_new), ("@VO@", e_cv_old), ("@CN@", e_c236_new), ("@CO@", e_c236_old)):
    CC = CC.replace(k, v)
outC = run_c("protry_c", CC)
check("OK" in outC and "FAILED" not in outC, "C: base PS4 conditions bit-identical to f851d5b")
print(outC.strip())

# ---------------------------------------------------------------------------------------------------------------- D
core = LMAIN[LMAIN.index("/* pro try core */"):LMAIN.index("/* end pro try core */")]
ini_int = func(LMAIN, "static int ini_int(const char *text, const char *key, int def)") + "\n}\n"
kv = func(MAIN_C, "static int ini_parse_kv_int(") + "\n}\n"
check('strcmp(key, "pro_try") == 0) c->pro_try = (val != 0);' in MAIN_C, "D: the plugin reads the key pro_try")
check('#define CFGDIR "/data/bb_probe"' in LMAIN and '#define LOG_DIR "/data/bb_probe"' in MAIN_C, "D: same folder")
check('LOG_DIR "/pro_try-%s.strike"' in MAIN_C and '"%s/pro_try-%s.strike"' in core, "D: the launcher deletes the plugin's strike file")
ls = func(LMAIN, "static void load_settings(App *a)")
check("a->pro_try = pro_try_from_ini(t);" in ls, "D: load_settings reads pro_try from vcfg_launcher.ini")
ss = func(LMAIN, "static void save_settings(App *a)")
check(ss.count("pro_try_append(buf, sizeof(buf), a->pro_try);") == 2, "D: save_settings writes it to the launcher ini and every config-<CUSA>.ini")
check(ss.index("pro_try_append") < ss.index('write_all(CFGDIR "/vcfg_launcher.ini"'), "D: before the launcher ini is written")
tg = func(LMAIN, "static void do_fg_path_cycle(App *a)")
check("pro_try_strike_name(sp, sizeof(sp), CFGDIR, a->games[i].id);" in tg and 'CFGDIR "/pro_cls-%s.strike"' in tg and
      tg.count("remove(sp)") == 2 and "save_settings(a);" in tg, "D: PROPATH - the R2 FG PATH change deletes both strike kinds and saves")
check("ACT_PRO_TRY_TOGGLE" not in func(LAPP, "int app_input(App *a, uint32_t b)"), "D: PROPATH - L2 no longer mapped on 06 BETA")
check("ACT_PRO_TRY_TOGGLE" in LAPPH and "int  pro_try;" in LAPPH, "D: app.h keeps its layout (host harness ABI)")
check("do_pro_try_toggle" not in LMAIN and "TRY ON PS4 PRO" not in LAPP, "D: PROPATH - the L2 item is gone")
check("Broken picture on Pro: choose CLASSIC 2.36" in LAPP, "D: PROPATH - the help line names the way out of a broken picture")
CD = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
''' + ini_int + core + kv + r'''
static int plugin_reads(const char *text) {   /* the plugin's own line loop: key/value per line, last wins */
    int v = 0; char line[128];
    for (const char *p = text; *p;) {
        size_t n = 0; while (p[n] && p[n] != '\n' && n + 1 < sizeof(line)) { line[n] = p[n]; n++; }
        line[n] = 0; p += n; if (*p == '\n') p++;
        char key[32] = {0}; int val = 0;
        if (line[0] != ';' && ini_parse_kv_int(line, key, sizeof(key), &val) && !strcmp(key, "pro_try")) v = (val != 0);
    }
    return v;
}
int main(void) {
    int bad = 0;
    for (int on = 0; on < 2; on++) {
        char li[768] = "fg=1\npreset=0\ndark_theme=1\nupdate_path=/vcfg/beta\n";
        pro_try_append(li, sizeof(li), on);
        if (pro_try_from_ini(li) != on) { printf("FAIL launcher ini round trip %d\n", on); bad = 1; }
        char gc[768] = "framegen=1\npreset=0\nsharpness=0\nmanual_mode=0\nbelow30=0\nshallow_queue=0\n";
        pro_try_append(gc, sizeof(gc), pro_try_from_ini(li));
        if (plugin_reads(gc) != on) { printf("FAIL config -> plugin %d\n", on); bad = 1; }
    }
    if (pro_try_from_ini("") != 0 || pro_try_from_ini(NULL) != 0 || pro_try_from_ini("pro_try=7\n") != 1) { printf("FAIL defaults\n"); bad = 1; }
    char sp[128]; pro_try_strike_name(sp, sizeof(sp), "/data/bb_probe", "CUSA08519");
    if (strcmp(sp, "/data/bb_probe/pro_try-CUSA08519.strike")) { printf("FAIL strike name %s\n", sp); bad = 1; }
    char full[24] = "0123456789abcdef"; pro_try_append(full, sizeof(full), 1);   /* no room: unchanged, no overflow */
    if (strcmp(full, "0123456789abcdef")) { printf("FAIL bounded\n"); bad = 1; }
    printf(bad ? "D: FAILED\n" : "D: OK\n");
    return bad;
}
'''
outD = run_c("protry_d", CD)
check("D: OK" in outD, "D: launcher option round trip")

if fails:
    print(f"test_protry: {len(fails)} FAILED")
    sys.exit(1)
print("test_protry: all checks passed")
