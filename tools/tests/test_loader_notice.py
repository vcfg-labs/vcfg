#!/usr/bin/env python3
"""BETAFIX2 C, the notice: main.c np_loader_notice, vnotify VN_NP_OFF. C1-C3 are in test_betafix2_c.py, which needs the msvc
CRT and does not run on Linux; this file does.

C4. main.c: one notice per session on the io thread (inside VCFG_NETPOOL), one log line; the text is ASCII <= 80 and
    names what is off and what to turn on.
C5. the general warning (a = 0) is not shown when the pool would change nothing: a native 60 fps game, a frame the canvas
    cannot take. It comes with every canvas, the full one in game memory too (owner, 2026-12-31), and a skipped one
    does not hold back a later a = 1 / 2. a = 2 (R3 RETRY) only when a classic memo is on the disk: read at the start
    (g_memo_retry) or written by it (g_memo_canvas_next < 0); with no memo the next start tries the canvas (a = 1) and
    R3 RETRY would have nothing to forget. The functions are cut out of main.c and run.
"""
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_netpool as tn  # noqa: E402  (the sources)
from test_betafix2_c import run_c  # noqa: E402

NOTICE_PRELUDE = r"""
#include <stdarg.h>
typedef unsigned int uint32_t;
int printf(const char *, ...);
char *strstr(const char *, const char *);
int strcmp(const char *, const char *);
#define NULL ((void *)0)
#define VN_NP_OFF 1
#define PH_D_PORT 9090
static struct { int fps_lock; } g_cfg;
static struct { int src; } g_sfp;
static int g_fg_off, g_fg_decided, g_inject_on, g_canvas_mode, g_mbuf_state, g_cv_lite, g_cv_720, g_cv_c236_oom, g_ml_row;
static int g_detected_60fps, g_auto_route, g_late60_active, g_fmt_supported, g_ph_d_noconn, hz120, scan_only;
static int g_ph_d_refused = 1;
static int g_memo_retry, g_memo_wait, g_memo_canvas_next, g_ss_refused, g_cr_next, told, logged;
static uint32_t g_bw, g_bh;
static const char *g_inert_reason, *g_cv_fail_tag;
static int hfr_allows_60fps_fg(void) { return hz120; }
static int gv_scan_only_on(void) { return scan_only; }
static int fg_stopped(void) { return 0; }
static int fg_res_supported(uint32_t w, uint32_t h) { return w >= 1280u && h >= 720u; }
static int n_log, n_ev, last_a, g_fail;
static void lg(const char *f, ...) { (void)f; n_log++; }
static void vn_event(int k, uint32_t a, uint32_t b) { (void)k; (void)b; n_ev++; last_a = (int)a; }
"""

NOTICE_MAIN = r"""
static void full(void)   /* a refused connect, FG on the full canvas in game memory */
{
    g_fg_off = scan_only = hz120 = g_detected_60fps = g_late60_active = g_cv_lite = g_cv_720 = g_cv_c236_oom = 0;
    g_ml_row = OPT_ML_NONE; g_cfg.fps_lock = 0; g_sfp.src = 0; told = logged = n_log = n_ev = 0; last_a = -1;
    g_memo_retry = 0; g_memo_wait = 1; g_memo_canvas_next = 1; g_ss_refused = -1; g_cr_next = 0;
    g_fg_decided = g_canvas_mode = g_mbuf_state = g_auto_route = g_fmt_supported = g_ph_d_noconn = 1; g_inject_on = 8;
    g_bw = 1920u; g_bh = 1080u; g_inert_reason = ""; g_cv_fail_tag = "";
}
static void classic(const char *tag) { full(); g_canvas_mode = 0; g_cv_fail_tag = tag; }
static void native60(void)
{
    full(); g_detected_60fps = scan_only = 1; g_inject_on = g_mbuf_state = 0; g_inert_reason = "INERT: SAFE 60FPS NATIVE";
}
static void lowmem(void)
{
    scan_only = 1; g_inject_on = g_mbuf_state = 0; g_inert_reason = "INERT: SAFE CANVAS LOWMEM"; g_cv_fail_tag = "CANVAS LOWMEM";
}
static void check(const char *what, int ev, int a)   /* a: of the last notice; the log line comes once in every case */
{
    for (int i = 0; i < 3; i++) np_loader_notice();
    int ok = n_ev == ev && last_a == a && n_log == 1;
    if (!ok) g_fail = 1;
    printf("C5 %s %s: notices %d (want %d) a=%d (want %d) log %d\n", ok ? "ok  " : "FAIL", what, n_ev, ev, last_a, a, n_log);
}
int main(void)
{
    native60(); check("native 60 fps, FG not needed", 0, -1);
    full(); g_detected_60fps = 1; check("native 60 fps by the verdict only", 0, -1);
    full(); g_inject_on = 0; g_inert_reason = "60FPS NATIVE (FG OFF)"; check("native 60 fps by the reason only", 0, -1);
    full(); check("full canvas in game memory", 1, 0);
    full(); g_ml_row = OPT_ML_WAIT; check("full canvas, x3 / x4 undecided", 1, 0);
    classic("CANVAS HDR PQ"); check("HDR PQ", 0, -1);
    classic("CANVAS RES"); check("not 1920x1080", 0, -1);
    classic("CANVAS FORMAT"); check("format", 0, -1);
    classic(""); g_fmt_supported = 0; check("no FG for this format", 0, -1);
    classic(""); g_bw = 960u; check("no FG for this size", 0, -1);

    for (int i = 1; i <= 4; i++) { full(); g_cv_lite = i; check("lite canvas", 1, 0); }
    full(); g_cv_720 = 1; check("720p canvas", 1, 0);
    full(); g_cv_c236_oom = 1; check("no buffers for 2.37", 1, 0);
    full(); g_ml_row = OPT_ML_NOMEM; check("x3 / x4: no memory", 1, 0);
    full(); g_ml_row = OPT_ML_RESTART; check("x3 / x4: restart", 1, 0);
    full(); g_ml_row = OPT_ML_GAME; check("x3 / x4: the game took it", 1, 0);
    classic("NO GPU MEM"); check("classic for want of memory", 1, 0);

    full(); lowmem(); check("no FG for want of memory", 1, 1);
    full(); lowmem(); g_memo_retry = 1; check("the same after a retry", 1, 2);
    full(); lowmem(); g_memo_wait = 0; g_memo_canvas_next = -1; g_ss_refused = 0; check("memo_retry off: the classic memo holds", 1, 2);
    full(); lowmem(); g_memo_wait = g_memo_canvas_next = 0; check("memo_retry off, no memo written (the late60 fallback failed): a restart tries the canvas", 1, 1);
    full(); lowmem(); g_memo_wait = g_memo_canvas_next = 0; g_ss_refused = 1; check("memo_retry off, a reserve took the refusal", 1, 1);
    full(); lowmem(); g_memo_wait = g_memo_canvas_next = 0; g_cr_next = 1; check("the same in a late60 set-up", 1, 1);
    native60(); check("late60: before it", 0, -1);
    g_late60_active = 1; g_detected_60fps = scan_only = 0; g_inert_reason = ""; check("late60: set-up runs", 0, -1);
    g_late60_active = 0; lowmem(); check("late60: refused, LOWMEM", 1, 1);
    native60(); check("late60: before it", 0, -1);
    g_detected_60fps = scan_only = 0; g_inert_reason = ""; g_inject_on = 8; g_mbuf_state = 1; g_cv_lite = 2;
    check("late60: lite canvas", 1, 0);
    lowmem(); check("no FG after the general advice", 2, 1);
    full(); check("full canvas", 1, 0);
    g_ml_row = OPT_ML_NOMEM; check("full canvas, then x4 short of memory: said once", 1, 0);
    return g_fail;
}
"""


def part_c5() -> None:
    m = tn.MAIN_C.replace("\r\n", "\n")

    def cut(start: str) -> str:
        s = m[m.index(start):]
        return s[:s.index("\n}\n") + 3]

    head = "static void np_loader_notice(void)\n{"
    notice = m[m.index("static int np_loader_gone(void) {"):m.index(head)] + cut(head)
    notice, n = re.subn(r"static int (?:told|logged) = 0;", "", notice)   # file scope here: every case starts a new launch
    assert n, "np_loader_notice: the once flags"
    ml = re.search(r"enum \{ OPT_ML_NONE[^\n]*", (tn.SRC / "opt_status.h").read_text(encoding="utf-8")).group(0)
    run_c(NOTICE_PRELUDE + ml + "\n" + cut("static inline int native60_blocks_fg(void)\n{") + cut("static int fg_live_now(void)\n{") +
          notice + NOTICE_MAIN, "-w")


def part_c4() -> None:
    src = tn.SRC
    m = tn.MAIN_C.replace("\r\n", "\n")
    vn = (src / "vnotify.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert m.count("np_loader_notice();") == 1, "one call site"
    io = m[m.index("static void *io_thread(void *arg)"):]
    io = io[:io.index("\nstatic ", 10)]
    assert "np_loader_notice();" in io, "on the io thread"
    fn = m[m.index("static void np_loader_notice(void)"):]
    fn = fn[:fn.index("\n}\n")]
    assert "if (told == 2 || !np_loader_gone()) return;" in fn and "if (!nofg && (told || np_pool_needless())) return;" in fn and "told = nofg ? 2 : 1;" in fn
    assert "int nofg = fg_live_now() == 0 && strstr(g_cv_fail_tag, \"LOWMEM\") != NULL;" in fn
    assert "!nofg ? 0u : g_ss_refused == 1 || g_cr_next ? 1u : g_memo_retry || g_memo_canvas_next < 0 ? 2u : 1u;" in fn, "a restart helps only when the memo lets the canvas in"
    cr = (tn.SRC / "canvas_reserve.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    cr = cr[cr.index("static int cr_on_refuse("):]
    cr = cr[:cr.index("\n}\n")]
    assert cr.count("return g_cr_next = 1;") == 2 and "return 1;" not in cr, "every refusal left to the next start is told so"
    assert fn.count("lg(") == 1 and "if (!logged) lg(" in fn and "player told" not in fn and fn.count("vn_event(VN_NP_OFF, a, !__atomic_load_n(&g_ph_d_refused, __ATOMIC_ACQUIRE));") == 1
    assert "if (!__atomic_load_n(&g_fg_decided, __ATOMIC_ACQUIRE)) return;" in fn, "the text depends on the frame-120 verdict"
    pre = m[:m.index("static void np_loader_notice(void)")]
    assert pre.rstrip().endswith("#ifdef VCFG_NETPOOL") or pre[pre.rindex("#if"):].startswith("#ifdef VCFG_NETPOOL")
    mm = re.search(r'case VN_NP_OFF:[^\n]*\n(?:\s*//[^\n]*\n)*\s*snprintf\(t, sizeof\(t\), a == 2u \? "([^"]+)"\s*: a \? "([^"]+)"\s*: "([^"]+)"\)', vn)
    assert mm, "VN_NP_OFF texts"
    max_chars = int(re.search(r"#define VN_MAX_CHARS\s+(\d+)u", (src / "vnotify.h").read_text(encoding="utf-8")).group(1))   # the rest is cut off
    for t in mm.groups():
        assert t.startswith("VCFG: ") and len(t) <= max_chars and all(ord(c) < 128 for c in t), (len(t), t)
        assert t.startswith("VCFG: BINLOADER / PAYLOAD SERVER IS OFF! Turn on"), "what is off, by both names, and what to do"
    slow = re.search(r'if \(b\) snprintf\(t, sizeof\(t\), "([^"]+)"\);', vn[mm.end():mm.end() + 300])   # no answer: "off" would be a guess
    assert slow and len(slow.group(1)) <= max_chars and "OFF!" not in slow.group(1) and "BINLOADER / PAYLOAD SERVER" in slow.group(1)
    assert "(if on: off, on)" in mm.group(3)   # the tick stays on when the server is gone
    assert "then restart game" in mm.group(2)
    assert "05 CHECK-UP > R3 RETRY" in mm.group(1) and "restart" not in mm.group(1)
    assert "k == VN_NP_OFF" not in vn[vn.index("static int vn_once("):vn.index("static uint64_t vn_gap(")], "main.c counts: general, then no FG"
    code = re.sub(r"//[^\n]*", "", m)
    holds = re.findall(r"[^\n]*\bNP_HOLD\(\)[^\n]*", code)
    assert holds and all("NP_HOLD() && !np_loader_gone()" in h for h in holds), holds
    # pool_fallback (2026-12-22): "&& !g_sfp.src" - the in-process pool that took over needs no loader and is waited for
    assert "static int np_loader_gone(void) { return __atomic_load_n(&g_ph_d_noconn, __ATOMIC_ACQUIRE) != 0 && !g_sfp.src; }" in m
    ph = tn.PH_H.replace("\r\n", "\n")
    auto = ph[ph.index("static int ph_d_autostart(const PhOps *o)"):]
    auto = auto[:auto.index("\n}\n")]
    assert "if (r == PH_SEND_NOCONN) __atomic_store_n(&g_ph_d_noconn, 1, __ATOMIC_RELEASE);" in auto
    assert "if (rc == -2 && ph_conn_refused(m)) __atomic_store_n(&g_ph_d_refused, 1, __ATOMIC_RELEASE);" in ph
    assert "rc == -2 ? PH_SEND_NOCONN" in ph, "NOCONN = send_local -2 (connect refused / SO_ERROR / no answer)"
    print(f"C4 main.c: every frame-120 NP_HOLD() site released by np_loader_gone() ({len(holds)} sites)")
    print(f"C4 main.c: one notice per session on the io thread + one log line; text '{t}' ({len(t)} chars)")


def main() -> None:
    part_c5()
    part_c4()
    print("test_loader_notice: OK")


if __name__ == "__main__":
    main()
