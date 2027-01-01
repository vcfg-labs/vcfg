#!/usr/bin/env python3
"""ENGSEL (2026-11-29): the launcher's FG path (06 BETA, R2: AUTO / NEW / CLASSIC 2.36) and the plugin's start decision.

A. The start decision of plugin_load as a model over every input (mode 8 or not, bench, PS4 Pro, Pro try, listed
   classic title, netpool flag lists the title, pool present, .nopool, classic-<title>.auto present, auto_canvas),
   composed from the real fgpath.h helpers in plugin_load's order, against the 2983c40 decision (written out below from
   main.c of 2983c40, plugin_load lines "int np_canvas = 0;" .. "g_ladder_classic_boot = 1"). AUTO must give the same
   outputs (canvas, classic boot, memo boots / read, np_install called, forced pool armed, netpool on) on every input.
   The decision table of the report is printed from the same run.
   BETAFIX4 A changed AUTO on purpose (ad02e06 plugin_load np_yield, busy_memo.h gbm_pool_yields, compiled here), and the
   owner's decision of 2026-12-22 ("every title is AUTO, memo always honoured") widened it: a title off the classic list
   with classic-<title>.auto skips the pool, with or without a .nopool, so the memo boots classic. AUTO == 2983c40
   everywhere except there; there the decision equals 2983c40's for the same start without the pool flag, with no
   np_install call (classic boots when the flag listed the title). NEW ignores the yield, CLASSIC is unaffected.
   PROPATH (2026-11-29): on a PS4 Pro the FG PATH is honoured; fgp_pro_start picks the start (AUTO: canvas try, classic
   after its strike pro_try-<t>.strike or a classic-<t>.auto, FG off after the classic strike pro_cls-<t>.strike; NEW:
   canvas; CLASSIC: classic, FG off after the classic strike). The two strike files are inputs too: a base PS4 start
   must not depend on them, and AUTO on a base PS4 is still 2983c40 + the BETAFIX4 yield = 08ccfa5 on every input.
B. Static: plugin_load uses the helpers exactly in that order and form (so the model is the code); the busy-memo rule
   writes nothing under NEW; the LADDER line names a non-AUTO choice; cfg_defaults sets fg_path / pro_try; the key is
   parsed, copied at start and kept by the in-game menu save.
C. Launcher: fg_path round trip vcfg_launcher.ini -> App -> config-<CUSA>.ini -> the plugin's own key parser; R2 on 06 BETA
   cycles AUTO -> NEW -> CLASSIC -> AUTO; save writes it to both files.
D. The real decision block of plugin_load, compiled unchanged, plays starts of one title on files held in memory: under
   AUTO a memo boots classic for every fg_ver / target_hz / fg_mult, with and without the pool flag, base PS4 and Pro.
   The CUSA09171 case is replayed with the real frame-120 gate, refusal and ladder: memo, toast, classic at the next start.
   The titles of the former base PS4 classic default start on the new mode, and on classic with a memo, as every title.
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
OUT = ROOT / "build" / "tests" / "engsel"
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8")
KV_H = (SRC / "ini_kv.h").read_text(encoding="utf-8") + "\n"   # ini_parse_kv_int lives here, shared with the fuzz harness
LMAIN = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8")
LAPP = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8")
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL:", what)


def run_c(name, src):
    OUT.mkdir(parents=True, exist_ok=True)
    c = OUT / f"{name}.c"
    bc = OUT / f"{name}.bc"
    c.write_text(src, encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w", "-I", str(SRC),
                        "-emit-llvm", "-c", str(c), "-o", str(bc)], capture_output=True, text=True)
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


def func(src, sig):
    i = src.index(sig)
    return src[i:src.index("\n}\n", i)]


# ---------------------------------------------------------------------------------------------------------------- A
CA = r'''
#include <stdio.h>
#include <string.h>
#include "fgpath.h"
#include "busy_memo.h"   /* gbm_pool_yields: BETAFIX4 A, the real helper */
typedef struct { int canvas, classic_boot, memo_boots, has_memo, np_install, forced_arm, np_on, fp, cv_try, pro_cls, pro_off; } Out;
typedef struct { int m8, bench, neo, pro_try, cls, listed, pool, nopool, memo, autoc, cvs, clss; } In;

/* np_install (netpool.h): the flag lists the title -> on; a listed classic title with .nopool -> off; returns forced */
static int np_install_model(const In *x, int classic_title, int *np_on)
{
    if (!x->listed) return 0;
    if (classic_title && x->nopool) return 0;
    *np_on = 1;
    return classic_title;
}

/* 2983c40 main.c plugin_load, written out */
static Out decide_base(const In *x)
{
    Out o; memset(&o, 0, sizeof(o));
    int m = x->m8 ? 8 : 0, np_canvas = 0;
    if (m == 8 && !x->bench) { o.np_install = 1; np_canvas = np_install_model(x, x->neo > 0 ? 0 : x->cls, &o.np_on); }
    o.canvas = m == 8 && !x->bench && (!x->cls || np_canvas);
    if (x->neo <= 0 && m == 8 && !x->bench && !np_canvas && x->autoc && x->cls && x->pool && !x->nopool) {
        o.forced_arm = 1; o.np_on = 1; np_canvas = 1; o.canvas = 1;
    }
    o.memo_boots = x->neo <= 0 && x->autoc && m == 8 && !x->bench && !x->cls && !o.np_on;
    o.has_memo = o.memo_boots ? x->memo : 0;
    if (o.has_memo) o.canvas = 0;
    if (x->neo > 0 && m == 8 && !x->bench) {
        if (x->pro_try) o.canvas = 0; else { o.canvas = 1; o.has_memo = 0; }
    }
    o.classic_boot = x->autoc && m == 8 && !x->bench && !o.canvas;
    return o;
}

/* HEAD plugin_load: the fgpath.h helpers in its order; yield_on 0 = the same without BETAFIX4's np_yield */
static int g_yield_on = 1, g_last_yield;
static Out decide_head(const In *x, int want)
{
    Out o; memset(&o, 0, sizeof(o));
    int m = x->m8 ? 8 : 0, np_canvas = 0;
    int fp = fgp_effective(want, x->neo, m, x->bench, 0);
    o.fp = fp;
    /* PROPATH: the Pro start (plugin_load: the trial flag needs no classic strike; fp_np for the netpool / canvas helpers) */
    int trial = x->neo > 0 && x->pro_try && !x->clss, fp_np = fp, pp = 0;
    if (x->neo > 0 && m == 8 && !x->bench) {
        pp = trial ? FGP_PRO_CLASSIC : fgp_pro_start(fp, x->cvs, x->clss, fp == FGP_AUTO ? x->memo : 0, 0);
        o.cv_try = pp == FGP_PRO_CANVAS;
        o.pro_cls = !trial && pp != FGP_PRO_CANVAS;
        o.pro_off = pp == FGP_PRO_OFF;
        if (pp != FGP_PRO_CANVAS) fp_np = FGP_CLASSIC;
    }
    int np_yield = g_yield_on && fp == FGP_AUTO && m == 8 && !x->bench && x->neo <= 0 && x->autoc &&
                   gbm_pool_yields(x->memo, x->cls);
    g_last_yield = np_yield;
    if (!np_yield && fgp_np_install_ok(m, x->bench, fp_np)) { o.np_install = 1; np_canvas = np_install_model(x, x->neo > 0 ? 0 : x->cls, &o.np_on); }
    o.canvas = fgp_canvas_mode(m, x->bench, x->cls, np_canvas, fp_np);
    if (fgp_force_pool(x->neo, m, x->bench, np_canvas, x->autoc, x->cls, 1, 0, fp_np) && x->pool && (fp == FGP_NEW || !x->nopool)) {
        o.forced_arm = 1; o.np_on = 1; np_canvas = 1; o.canvas = 1;
    }
    int base_boots = x->neo <= 0 && x->autoc && m == 8 && !x->bench && !x->cls;
    o.memo_boots = fgp_memo_boots(base_boots, fp);
    o.has_memo = o.memo_boots ? x->memo : 0;
    if (o.has_memo) o.canvas = 0;
    if (x->neo > 0 && m == 8 && !x->bench) {
        if (trial) o.canvas = 0;
        else if (o.pro_cls) { o.canvas = 0; o.has_memo = 0; }
        else { o.canvas = 1; o.has_memo = 0; if (fp == FGP_AUTO) o.memo_boots = 1; }
    }
    o.classic_boot = x->autoc && m == 8 && !x->bench && !o.canvas;
    return o;
}

static const char *path_of(const Out *o, int m8, int bench) { return !m8 || bench ? "none" : o->canvas ? "canvas" : "classic"; }

/* GOVBUSY6: the busy memo's files (main.c busy_memo_write: classic-.auto always, .nopool when gbm_busy_nopool(np_on))
   fed into the next start under AUTO. Sessions on the canvas: listed title + pool (forced arm), unlisted + the kit's
   pool flag, unlisted + auto step 2 (the pool armed at frame 120: np_on in the session, not at the next boot), unlisted
   without a pool. Each must come out classic */
static int busy_next_start_classic(void)
{
    struct { const char *name; int cls, listed, pool, step2; } c[] = {
        { "listed title + pool", 1, 0, 1, 0 }, { "unlisted + kit pool flag", 0, 1, 1, 0 },
        { "unlisted + auto step 2", 0, 0, 1, 1 }, { "unlisted, no pool", 0, 0, 0, 0 } };
    int bad = 0;
    for (unsigned i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        In s = { 1, 0, 0, 0, c[i].cls, c[i].listed, c[i].pool, 0, 0, 1, 0, 0 };
        Out so = decide_head(&s, FGP_AUTO);
        int np_on = so.np_on || c[i].step2;   /* step 2 arms the pool at frame 120 (g_auto_np_tried) */
        In nx = s;
        nx.memo = 1;
        nx.nopool = gbm_busy_nopool(np_on);
        Out no = decide_head(&nx, FGP_AUTO);
        int ok = so.canvas && !no.canvas && no.classic_boot;
        printf("busy memo, %s: session %s, files .auto%s -> next start %s%s\n", c[i].name, so.canvas ? "canvas" : "classic",
               nx.nopool ? " + .nopool" : "", no.canvas ? "canvas" : "classic", ok ? "" : "  <-- WRONG");
        if (!ok) bad++;
        /* the old writer (2983c40..cb5f788): .nopool only with forced || auto step 2 */
        In ox = s; ox.memo = 1; ox.nopool = np_on && (so.forced_arm || c[i].cls || c[i].step2);
        Out oo = decide_head(&ox, FGP_AUTO);
        printf("    old writer: .auto%s -> next start %s\n", ox.nopool ? " + .nopool" : "", oo.canvas ? "canvas" : "classic");
    }
    return bad;
}

int main(void)
{
    if (busy_next_start_classic()) { printf("GOVBUSY6: a busy memo that does not make the next start classic\n"); return 1; }
    int bad = 0, n = 0, honoured_new = 0, honoured_cls = 0, n_yield = 0, n_yield_diff = 0, n_pro = 0;
    for (int b = 0; b < 4096; b++) {
        In x = { b & 1, (b >> 1) & 1, (b >> 2) & 1, (b >> 3) & 1, (b >> 4) & 1, (b >> 5) & 1, (b >> 6) & 1, (b >> 7) & 1, (b >> 8) & 1, (b >> 9) & 1,
                 (b >> 10) & 1, (b >> 11) & 1 };
        if (x.pro_try && !x.neo) continue;
        if (!x.neo && (x.cvs || x.clss)) {   /* PROPATH: a base PS4 never reads the Pro strike files */
            In z = x; z.cvs = z.clss = 0;
            for (int v = 0; v <= 2; v++) { Out p = decide_head(&x, v), q = decide_head(&z, v);
                if (memcmp(&p, &q, sizeof(p))) { printf("FAIL base depends on a Pro strike at %d\n", b); bad = 1; } }
            continue;
        }
        if (x.neo) {   /* PROPATH: the Pro table, from the rule written out here (not from fgpath.h) */
            if (x.m8 && !x.bench) {
                n_pro++;
                int trial = x.pro_try && !x.clss;
                for (int v = 0; v <= 2; v++) {
                    Out p = decide_head(&x, v);
                    int want_canvas, want_off = 0;
                    if (trial) want_canvas = 0;
                    else if (v == FGP_NEW) want_canvas = 1;
                    else if (x.clss) { want_canvas = 0; want_off = 1; }
                    else if (v == FGP_CLASSIC) want_canvas = 0;
                    else want_canvas = !(x.cvs || x.memo);
                    if (p.canvas != want_canvas || p.pro_off != want_off || p.fp != v || p.cv_try != (want_canvas && !trial) ||
                        p.pro_cls != (!trial && !want_canvas) || p.has_memo ||
                        (!want_canvas && (p.np_install || p.np_on)) || (want_canvas && v == FGP_AUTO && !p.memo_boots) ||
                        p.classic_boot != (x.autoc && !want_canvas)) { printf("FAIL Pro value %d at input %d\n", v, b); bad = 1; }
                }
            } else {   /* no pipeline / bench: AUTO for every value, as on a base PS4 */
                Out h0 = decide_head(&x, 0);
                for (int v = 1; v <= 2; v++) { Out p = decide_head(&x, v); p.fp = 0;
                    if (memcmp(&h0, &p, sizeof(p))) { printf("FAIL Pro not-honoured at %d\n", b); bad = 1; } }
            }
            continue;
        }
        n++;
        Out r = decide_base(&x), h = decide_head(&x, FGP_AUTO);
        int y = g_last_yield;
        h.fp = 0;
        /* memo_boots is also the forecast "the next start honours a memo": with an armed pool 2983c40 said 0, now it is 1
           (owner 2026-12-22: memo always honoured). No memo is on the disk in that case, the start itself is unchanged */
        if (!y && r.np_on && !x.cls && x.autoc) {
            if (r.memo_boots || !h.memo_boots || x.memo) { printf("FAIL forecast at input %d\n", b); bad = 1; }
            r.memo_boots = 1;
        }
        if (!y) {
            if (memcmp(&r, &h, sizeof(r))) { printf("FAIL AUTO differs at input %d\n", b); bad = 1; }
        } else {   /* BETAFIX4 A: the start decides as 2983c40 without the pool flag, np_install not called */
            n_yield++;
            In nl = x; nl.listed = 0;
            Out e = decide_base(&nl); e.np_install = 0;
            if (memcmp(&e, &h, sizeof(e))) { printf("FAIL yield case at input %d\n", b); bad = 1; }
            /* owner 2026-12-22, memo always honoured: was !x.memo || !x.nopool || ... */
            if (!x.memo || x.cls || x.neo || x.bench || !x.m8 || !x.autoc) { printf("FAIL yield outside its case %d\n", b); bad = 1; }
            if (h.canvas || !h.has_memo || !h.classic_boot || h.np_on) { printf("FAIL yield does not boot classic at %d\n", b); bad = 1; }
            if (x.listed) { n_yield_diff++; if (!r.canvas || r.has_memo) { printf("FAIL 2983c40 expected canvas at %d\n", b); bad = 1; } }
            else if (memcmp(&r, &h, sizeof(r)) && (r.np_install != 1 || h.np_install != 0)) { printf("FAIL unlisted yield at %d\n", b); bad = 1; }
        }
        /* NEW ignores the yield, CLASSIC is unaffected by it */
        for (int v = FGP_NEW; v <= FGP_CLASSIC; v++) {
            g_yield_on = 1; Out with = decide_head(&x, v);
            g_yield_on = 0; Out without = decide_head(&x, v);
            g_yield_on = 1;
            if (memcmp(&with, &without, sizeof(with))) { printf("FAIL value %d depends on the yield at %d\n", v, b); bad = 1; }
        }
        /* an unknown value read from the file is AUTO too */
        Out u = decide_head(&x, 7); u.fp = 0;
        if (memcmp(&h, &u, sizeof(h))) { printf("FAIL value 7 is not AUTO at input %d\n", b); bad = 1; }
        Out nw = decide_head(&x, FGP_NEW), cl = decide_head(&x, FGP_CLASSIC);
        int plain = x.m8 && !x.bench;   /* neo is handled above */
        if (plain) {
            honoured_new++; honoured_cls++;
            if (!nw.canvas || nw.memo_boots || nw.has_memo || nw.fp != FGP_NEW) { printf("FAIL NEW not canvas at %d\n", b); bad = 1; }
            if (x.cls && x.pool && x.autoc && !nw.np_on) { printf("FAIL NEW listed title with a pool not on the pool at %d\n", b); bad = 1; }
            if (cl.canvas || cl.np_install || cl.np_on || cl.memo_boots || cl.fp != FGP_CLASSIC) { printf("FAIL CLASSIC at %d\n", b); bad = 1; }
            if (x.autoc && !cl.classic_boot) { printf("FAIL CLASSIC ladder boot at %d\n", b); bad = 1; }
        } else {
            nw.fp = cl.fp = 0;   /* not honoured: exactly AUTO (HEAD's AUTO, yield included) */
            if (memcmp(&h, &nw, sizeof(h)) || memcmp(&h, &cl, sizeof(h))) { printf("FAIL not-honoured != AUTO at %d\n", b); bad = 1; }
        }
    }
    /* the report table: plain base PS4 start (mode 8, auto_canvas on) unless the row says otherwise */
    const char *rows[] = { "nothing on disk, canvas title", "classic-<t>.auto present", ".nopool present (listed, pool)",
                           "listed classic title, no pool", "listed classic title, pool", "PS4 Pro", "bench",
                           "memo + .nopool, pool flag lists it", "memo alone, pool flag lists it",
                           "Pro, nothing on disk", "Pro, classic-<t>.auto (canvas failed)", "Pro, canvas strike pro_try-",
                           "Pro, classic strike pro_cls-", "Pro, both strikes", "Pro, flag 'classic' (dev trial)" };
    In ins[15] = { { 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0 }, { 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0 }, { 1, 0, 0, 0, 1, 1, 1, 1, 0, 1, 0, 0 },
                   { 1, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0 }, { 1, 0, 0, 0, 1, 0, 1, 0, 0, 1, 0, 0 }, { 1, 0, 1, 0, 0, 0, 0, 0, 1, 1, 0, 0 },
                   { 1, 1, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0 }, { 1, 0, 0, 0, 0, 1, 1, 1, 1, 1, 0, 0 }, { 1, 0, 0, 0, 0, 1, 1, 0, 1, 1, 0, 0 },
                   { 1, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0 }, { 1, 0, 1, 0, 0, 1, 1, 0, 1, 1, 0, 0 }, { 1, 0, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0 },
                   { 1, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 1 }, { 1, 0, 1, 0, 0, 1, 1, 0, 1, 1, 1, 1 }, { 1, 0, 1, 1, 0, 1, 1, 0, 0, 1, 0, 0 } };
    for (int i = 0; i < 15; i++) {
        Out a = decide_head(&ins[i], 0), nw = decide_head(&ins[i], 1), cl = decide_head(&ins[i], 2);
        printf("ROW | %-38s | AUTO %-7s%s%s | NEW %-7s%s%s | CLASSIC %-7s%s%s\n", rows[i],
               path_of(&a, ins[i].m8, ins[i].bench), a.pro_off ? " FG off" : "", a.np_on ? "+pool" : "",
               path_of(&nw, ins[i].m8, ins[i].bench), nw.pro_off ? " FG off" : "", nw.fp != 1 ? " (AUTO)" : nw.np_on ? "+pool" : "",
               path_of(&cl, ins[i].m8, ins[i].bench), cl.pro_off ? " FG off" : "", cl.fp != 2 ? " (AUTO)" : "");
    }
    if (n_yield != 8 || n_yield_diff != 4) {   /* was 4 / 2 with the .nopool condition (owner 2026-12-22) */ printf("FAIL yield case count %d / %d\n", n_yield, n_yield_diff); bad = 1; }
    if (n_pro != 2048 / 8 * 2) { printf("FAIL Pro input count %d\n", n_pro); bad = 1; }
    printf("A: %d base inputs, AUTO == 2983c40 except the BETAFIX4 yield (%d inputs, %d of them change the path: listed -> classic); "
           "NEW/CLASSIC honoured on %d / %d plain starts, independent of the yield; base independent of the Pro strikes; "
           "%d Pro starts x 3 values as the PROPATH rule: %s\n", n, n_yield, n_yield_diff, honoured_new,
           honoured_cls, n_pro, bad ? "FAILED" : "OK");
    return bad;
}
'''
outA = run_c("engsel_a", CA)
print(outA.strip())
check("OK" in outA.splitlines()[-1] if outA.strip() else False, "A: decision model")

# effective value: reasons
CE = r'''
#include <stdio.h>
#include "fgpath.h"
int main(void) {
    const char *w; int bad = 0;
    if (fgp_effective(1, 0, 8, 0, &w) != 1 || w) bad = 1;
    if (fgp_effective(2, 0, 8, 0, &w) != 2 || w) bad = 1;
    if (fgp_effective(0, 1, 8, 0, &w) != 0 || w) bad = 1;           /* AUTO asked: no reason */
    if (fgp_effective(2, 1, 8, 0, &w) != 2 || w) bad = 1;           /* Pro: honoured since PROPATH (was AUTO, ENGSEL) */
    if (fgp_effective(1, 1, 8, 0, &w) != 1 || w) bad = 1;
    if (fgp_effective(1, 0, 8, 1, &w) != 0 || !w) bad = 1;          /* bench */
    if (fgp_effective(2, 0, 0, 0, &w) != 0 || !w) bad = 1;          /* no mode 8 pipeline */
    if (fgp_effective(-1, 0, 8, 0, &w) != 0 || w) bad = 1;
    printf(bad ? "E: FAILED\n" : "E: OK\n");
    return bad;
}
'''
check("E: OK" in run_c("engsel_e", CE), "A: fgp_effective reasons")

CP = r'''
#include <stdio.h>
#include <string.h>
#include "fgpath.h"
int main(void)
{
    const char *w; int bad = 0;
    if (fgp_pin_classic(FGP_NEW, 1, 1, &w) != FGP_CLASSIC || !w || strcmp(w, "title pinned to classic")) bad = 1;
    if (fgp_pin_classic(FGP_NEW, 0, 1, &w) != FGP_NEW || w) bad = 1;       /* base PS4: unchanged */
    if (fgp_pin_classic(FGP_NEW, 1, 0, &w) != FGP_NEW || w) bad = 1;       /* not pinned */
    if (fgp_pin_classic(FGP_AUTO, 1, 1, &w) != FGP_AUTO || w) bad = 1;
    if (fgp_pin_classic(FGP_CLASSIC, 1, 1, &w) != FGP_CLASSIC || w) bad = 1;
    printf(bad ? "P: FAILED\n" : "P: OK\n");
    return bad;
}
'''
check("P: OK" in run_c("engsel_pin", CP), "A: fgp_pin_classic drops NEW only on a Pro pinned title")
# The base PS4 classic default (#81: cv_base_classic_title / fgp_base_classic, CUSA18723 and CUSA17419 families, CUSA16490,
# CUSA16596) is gone: owner 2026-12-22, "every title is AUTO". Part D plays those titles; its old asserts went with the list
for _f in ("main.c", "fgpath.h", "debug_hooks.h"):
    check(not re.search(r"base_classic|g_fgp_base", (SRC / _f).read_text(encoding="utf-8")), f"B: no built-in classic default in {_f}")
_dh = (SRC / "debug_hooks.h").read_text(encoding="utf-8")
check('strcmp(g_title_id, "CUSA13801") == 0' in _dh.split("cv_pro_classic_pin_title")[1][:120], "A: CUSA13801 is pinned to classic on Pro")
check("fgp_pin_classic(g_cfg.fg_path, g_is_neo, cv_pro_classic_pin_title(), &fgp_pin_why)" in MAIN_C.replace("\r\n", "\n"), "B: plugin_load applies the pin before fgp_effective")
check("fg_path NEW ignored: %s" in MAIN_C.replace("\r\n", "\n"), "B: the pin is logged")

# ---------------------------------------------------------------------------------------------------------------- B
MAIN_C = MAIN_C.replace("\r\n", "\n")   # main.c is CRLF in the repo
pl = MAIN_C[MAIN_C.index("int fp = fgp_effective(fg_want, g_is_neo, m, g_bench_enabled, &fgp_why);"):]
pl = pl[:pl.index("g_late60_done = 0;")]
order = ["int pp = g_pro_try ? FGP_PRO_CLASSIC : fgp_pro_start(fp, pro_cv_struck, pro_cls_struck, memo_now, &pw);",
         "if (pp != FGP_PRO_CANVAS) { fp_np = FGP_CLASSIC; g_pro_strike_kind = \"pro_cls\"; }",
         "int np_yield = fp == FGP_AUTO && m == 8 && !g_bench_enabled && g_is_neo <= 0 && g_auto_canvas &&\n"
         "                       gbm_pool_yields(classic_memo_read(0, 0), cv_classic_title());",
         "        if (!np_yield && fgp_np_install_ok(m, g_bench_enabled, fp_np)) np_canvas = np_install((g_is_neo > 0) ? 0 : cv_classic_title());\n",
         "g_canvas_mode = fgp_canvas_mode(m, g_bench_enabled, cv_classic_title(), np_canvas, fp_np);",
         "if (fgp_force_pool(g_is_neo, m, g_bench_enabled, np_canvas, g_auto_canvas, cls_title, 1, 0, fp_np) &&\n"
         "            np_pool_present() && (fp == FGP_NEW || !np_strike_read())) {",
         "g_memo_boots = classic_memo_boots(g_is_neo, g_auto_canvas, m, g_bench_enabled, cls_title);",
         "g_memo_boots = fgp_memo_boots(g_memo_boots, fp);",
         "int has_memo = g_memo_boots ? classic_memo_read(g_ladder_memo_line, sizeof(g_ladder_memo_line)) : 0;",
         "if (has_memo) g_canvas_mode = 0;",
         "if (g_is_neo > 0 && m == 8 && !g_bench_enabled) {\n            if (g_pro_try) {",
         "g_ladder_classic_boot = 1;"]
pos = -1
for o in order:
    i = pl.find(o)
    check(i > pos, f"B: plugin_load step in order: {o[:60]}")
    pos = max(pos, i)
check("static int classic_memo_boots(int neo, int auto_canvas, int m, int bench, int cls_title)\n{\n"
      "    return neo <= 0 && auto_canvas && m == 8 && !bench && !cls_title;" in MAIN_C, "B: classic_memo_boots as in the model")
check("fg_ver" not in pl and "target_hz" not in pl and "fg_mult" not in pl, "B: no picture / output setting in the engine choice")
io = MAIN_C[MAIN_C.index("int d = gbm_decide(n, s_busy_memo"):]
io = io[:io.index("#if defined(CV_C236)")]
check("if (d == GBM_WRITE && g_fgp == FGP_NEW)" in io and io.index("g_fgp == FGP_NEW") < io.index("busy_memo_write()"),
      "B: NEW writes no busy memo")
lad = func(MAIN_C, "static void ladder_finish_frame120(uint32_t handle)")
check("if (g_fgp_want != FGP_AUTO)\n" in lad and lad.count("step, tag, fgp_pre, why,") == 2, "B: the LADDER line names a non-AUTO choice")
check('"classic 2.36 from plugin_load (launcher FG path CLASSIC 2.36)"' in lad, "B: ladder reason for CLASSIC")
check("c->fg_path        = 0;" in func(MAIN_C, "static void cfg_defaults(fg_config_t *c)") and
      "c->pro_try        = 0;" in func(MAIN_C, "static void cfg_defaults(fg_config_t *c)"), "B: cfg_defaults sets fg_path / pro_try")
check('else if (strcmp(key, "fg_path") == 0) c->fg_path = (val == 1 || val == 2) ? val : 0;' in MAIN_C, "B: key parsed")
check("g_cfg.fg_path       = c.fg_path;" in func(MAIN_C, "static void load_early_adapt_cfg(void)"), "B: copied before plugin_load decides")
sv = func(MAIN_C, "static void cfg_save_game_ini(void)")
check('if (c.fg_path) fprintf(f, "fg_path = %d\\n", c.fg_path);' in sv and 'if (c.pro_try) fprintf(f, "pro_try = 1\\n");' in sv,
      "B: the in-game menu save keeps the launcher keys")

# ---------------------------------------------------------------------------------------------------------------- C
core = LMAIN[LMAIN.index("/* pro try core */"):LMAIN.index("/* end pro try core */")]
ini_int = func(LMAIN, "static int ini_int(const char *text, const char *key, int def)") + "\n}\n"
kv = func(KV_H, "static int ini_parse_kv_int(") + "\n}\n"
CC = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
''' + ini_int + core + kv + r'''
static int plugin_reads(const char *text) {   /* the plugin: key / value per line, the parse rule of parse_ini_file_ex */
    int v = 0; char line[128];
    for (const char *p = text; *p;) {
        size_t n = 0; while (p[n] && p[n] != '\n' && n + 1 < sizeof(line)) { line[n] = p[n]; n++; }
        line[n] = 0; p += n; if (*p == '\n') p++;
        char key[32] = {0}; int val = 0;
        if (ini_parse_kv_int(line, key, sizeof(key), &val) && !strcmp(key, "fg_path")) v = (val == 1 || val == 2) ? val : 0;
    }
    return v;
}
int main(void) {
    int bad = 0;
    for (int v = 0; v < 3; v++) {
        char li[768] = "fg=1\ndark_theme=1\npro_try=0\n";
        fg_path_append(li, sizeof(li), v);
        if (fg_path_from_ini(li) != v) { printf("FAIL launcher ini %d\n", v); bad = 1; }
        char gc[768] = "framegen=1\nmanual_mode=0\nbelow30=0\nshallow_queue=0\n";
        pro_try_append(gc, sizeof(gc), 0);
        fg_path_append(gc, sizeof(gc), fg_path_from_ini(li));
        if (plugin_reads(gc) != v) { printf("FAIL config -> plugin %d\n", v); bad = 1; }
    }
    if (fg_path_from_ini("") || fg_path_from_ini(NULL) || fg_path_from_ini("fg_path=5\n")) { printf("FAIL defaults\n"); bad = 1; }
    if (fg_path_next(0) != 1 || fg_path_next(1) != 2 || fg_path_next(2) != 0 || fg_path_next(9) != 0) { printf("FAIL cycle\n"); bad = 1; }
    char full[24] = "0123456789abcdef"; fg_path_append(full, sizeof(full), 2);
    if (strcmp(full, "0123456789abcdef")) { printf("FAIL bounded\n"); bad = 1; }
    printf(bad ? "C: FAILED\n" : "C: OK\n");
    return bad;
}
'''
check("C: OK" in run_c("engsel_c", CC), "C: launcher round trip")
ls = func(LMAIN, "static void load_settings(App *a)")
check("a->fg_path = fg_path_from_ini(t);" in ls, "C: load_settings")
ss = func(LMAIN, "static void save_settings(App *a)")
check(ss.count("fg_path_append(buf, sizeof(buf), a->fg_path);") == 1 and ss.count("fg_path_append(buf, sizeof(buf), fgp);") == 1, "C: save_settings writes both files")
check("if (b & PAD_R2) return ACT_FG_PATH_CYCLE;" in func(LAPP, "int app_input(App *a, uint32_t b)"), "C: R2 on 06 BETA")
check("else if (act == ACT_FG_PATH_CYCLE) do_fg_path_cycle(a);" in LMAIN, "C: dispatched")
check("fg_path_next(a->fg_path)" in func(LMAIN, "static void do_fg_path_cycle(App *a)"), "C: cycles")

# ---------------------------------------------------------------------------------------------------------------- D
# The engine decision block of plugin_load, compiled unchanged (from the fg_path line to the end of the ladder flags) with the
# real memo / pool helpers, on files held in memory: a start is played with a given ini, the next one sees its files.
# The scanout_share step in front of it is switched off here (test_ss_preseed_path.py runs it).
HOOKS_H = (SRC / "debug_hooks.h").read_text(encoding="utf-8").replace("\r\n", "\n")
NETPOOL_H = (SRC / "netpool.h").read_text(encoding="utf-8").replace("\r\n", "\n")
_pl = MAIN_C[MAIN_C.index("plugin_load(s32 argc"):]
BLOCK = _pl[_pl.index("        const char *fgp_why = 0, *fgp_pin_why = 0;"):_pl.index("        g_late60_done = 0;\n")]
# one process plays many starts: the once-per-launch statics of np_install become file statics the harness clears
NP_INSTALL = (func(NETPOOL_H, "static int np_install(int classic_title)") + "\n}\n").replace(
    "    static int done = 0, forced = 0;\n", "")
D_PRELUDE = r'''
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../../../overlay/title_families.h"
#include "fgpath.h"
#include "busy_memo.h"
#include "opt_status.h"
#define LOG_DIR "/data/bb_probe"
#define SS_FILE LOG_DIR "/scanout_share"
#define NP_FLAG LOG_DIR "/netpool"
#define VCFG_NETPOOL 1
#define VCFG_TITLE_FAMILIES 1
#define INJECT_AFTER_FLIPS 120
static char boot_log[16384];
static void np_park(void) {}
static void gate_park(void) {}
static void STAGE(const char *f, ...)
{
    size_t n = strlen(boot_log);
    va_list ap;
    va_start(ap, f);
    vsnprintf(boot_log + n, sizeof(boot_log) - n - 1, f, ap);
    va_end(ap);
    strcat(boot_log, "\n");
}
/* the disk */
static struct { char path[96], body[512]; int len, used; } vf[16];
static int vf_find(const char *p) { for (int i = 0; i < 16; i++) if (vf[i].used && !strcmp(vf[i].path, p)) return i; return -1; }
static int sceKernelOpen(const char *p, int fl, int mode)
{
    (void)mode;
    int i = vf_find(p);
    if (!fl) return i;
    for (int k = 0; i < 0 && k < 16; k++) if (!vf[k].used) i = k;
    vf[i].used = 1; vf[i].len = 0; vf[i].body[0] = 0; snprintf(vf[i].path, sizeof(vf[i].path), "%s", p);
    return i;
}
static long sceKernelWrite(int fd, const void *b, size_t n)
{
    if (n > sizeof(vf[fd].body) - 1u - (size_t)vf[fd].len) n = sizeof(vf[fd].body) - 1u - (size_t)vf[fd].len;
    memcpy(vf[fd].body + vf[fd].len, b, n); vf[fd].len += (int)n; vf[fd].body[vf[fd].len] = 0;
    return (long)n;
}
static long sceKernelRead(int fd, void *b, size_t n) { if (n > (size_t)vf[fd].len) n = (size_t)vf[fd].len; memcpy(b, vf[fd].body, n); return (long)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
#define VCFG_TRACE_VERSION "2.37"
static char g_title_id[16];
static void put(const char *fmt, const char *body)
{
    char p[96]; snprintf(p, sizeof(p), fmt, g_title_id);
    char b[256]; snprintf(b, sizeof(b), "%s%s", body, strstr(fmt, ".nopool") ? " v=" VCFG_TRACE_VERSION : "");   /* written by this version (test_marks.py) */
    sceKernelWrite(sceKernelOpen(p, 1, 0), b, strlen(b));
}
static const char *get(const char *fmt) { char p[96]; snprintf(p, sizeof(p), fmt, g_title_id); int i = vf_find(p); return i < 0 ? NULL : vf[i].body; }
#define MEMO LOG_DIR "/classic-%s.auto"
#define NOPOOL LOG_DIR "/netpool-%s.nopool"

static struct { int fg_path, manual_mode, shave_mode, reg_mode, present_copy, preset, fg_ver, target_hz, fg_mult, fps_lock; } g_cfg;
static int g_is_neo, g_bench_enabled, g_safe, g_safe_never, g_vq_on, g_canvas_mode, g_auto_canvas = 1, g_auto_route, g_cls_auto;
static int g_ss_enabled, g_ss_prev_fail, g_ss_prev_took, g_ss_memo_boot, g_ss_miss_new, g_ss_load_measured;
static size_t g_ss_load_free_2m;
static int g_title_upgraded = 1;
static int g_pro_try, g_pro_try_active, g_pro_try_strike_armed, g_pro_cv_try, g_pro_auto, g_pro_res_cls, g_pro_cv_struck, g_pro_cls, g_pro_cls_off;
static const char *g_pro_cls_why, *g_pro_strike_kind;
static struct { int x; } g_pro_wd;
static uint64_t g_pro_wd_last_mid_va; static int g_pro_wd_last_slot, g_pro_wd_last_seq, g_pro_wd_last_bytes, g_pro_wd_pend_seq;
static int g_ladder_canvas_boot, g_ladder_classic_boot, g_ladder_memo_boot, g_ladder_cv_denied, g_ladder_wrote_memo;
static char g_ladder_memo_line[192], g_cv_fail_tag[64];
static size_t g_cv_fail_need, g_cv_fail_free, g_cv_fail_short;
static uint32_t g_cv_short_10th_mb, g_bw, g_bh;
static int g_fgp_base __attribute__((unused));   /* only the sources before the list was removed use it */
static int (*g_late60_fallback)(uint32_t);
static int late60_fallback_write(uint32_t f) { (void)f; return 0; }
enum { SS_NONE = 0, SS_TAKE, SS_DROP, SS_DROP_CLASSIC };
static int ss_flag_read(void) { return 0; }
static int ss_load_measured(int32_t rc) { return rc == 0; }
static size_t sceKernelGetDirectMemorySize(void) { return 0x128000000ull; }
static int32_t dm_avail_query(long s, long e, size_t a, long *p, size_t *z) { (void)s; (void)e; (void)a; (void)p; *z = 0; return 0; }
static int ss_seed_step(int a, int b, int c, int d, int e, int f, int g) { (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; return 0; }
static int ss_boot_step(int en, int memo, int fail) { (void)en; (void)memo; (void)fail; return SS_NONE; }
static int ss_seed_title(void) { return 0; }
static int ss_memo_read(void) { return 0; }
static int cr_read(void) { return 0; }   /* its own test: test_canvas_reserve.py */
static int g_cr_may, g_cr_pro;
static int ss_seed_stamp_read(void) { return 0; }
static int ss_seed_stamp_write(void) { return 0; }
static void ss_memo_write(const char *t) { (void)t; }
static int ss_prev_crash_read(void) { return 0; }
static int ss_miss_read(void) { return 0; }
static int ss_boot_demote(int c, int m) { (void)c; (void)m; return 0; }
static void ss_memo_drop(void) {}
static void ss_lost_write(const char *why) { (void)why; }
static void ss_miss_write(void) {}
static void ss_miss_drop(void) {}
static void forcefg_sync_boot(int a, int b) { (void)a; (void)b; }
static int pro_try_strike_write(const char *w) { put(LOG_DIR "/pro_cls-%s.strike", w); return 1; }
enum { NP_OFF = 0, NP_READY = 3 };
static struct { int on, forced, st; size_t size; char title[16]; } g_np;
static int done, forced, pool_present, g_ph_on, g_ph_stage_d;
static void np_reset_state(void) { memset(&g_np, 0, sizeof(g_np)); }
static int ph_ps4_read_text(const char *p, char *b, int n) { int i = vf_find(p); if (i < 0) return -1; snprintf(b, (size_t)n, "%s", vf[i].body); return vf[i].len; }
static int np_flag_on(const char *b, const char *t, int (*same)(const char *, const char *)) { (void)t; (void)same; return strchr(b, '*') != NULL; }
static int np_pool_present(void) { return pool_present; }
/* pool_fallback: off everywhere but in memo_retry() */
static int g_np_fb, g_np_retry, sf_pass, g_safe_active;
enum { MEM_SYSFLEX = 1 };
static int mem_on(int i) { return i == MEM_SYSFLEX; }
static int sfp_ok_read(void) { return sf_pass; }
static int sfp_slow_asked(void) { return 1; }   /* "slow" in LOG_DIR/sysflex: the retry of a memo without a pool needs it */
static int sceKernelUnlink(const char *p) { int i = vf_find(p); if (i < 0) return -1; vf[i].used = 0; return 0; }
static uint32_t g_flips;
'''
D_REAL = "\n}\n".join(func(HOOKS_H, f"static inline int __attribute__((unused)) {n}(void)")
                      for n in ("cv_classic_title", "cv_pro_classic_pin_title", "cv_denied_title")) + "\n}\n"
if "cv_base_classic_title" in BLOCK:   # the sources before the list was removed: the same starts can be played on them
    D_REAL += func(HOOKS_H, "static inline int __attribute__((unused)) cv_base_classic_title(void)") + "\n}\n"
D_REAL += "".join(func(NETPOOL_H, s) + "\n}\n" for s in ("static int np_same_title(const char *a, const char *b)", "static int mark_on_disk(const char *path)",
                                                        "static int np_strike_read(void)")).replace(
    "static int np_strike_read(void)", "static void np_strike_path(char *p, size_t n) { snprintf(p, n, NOPOOL, g_title_id); }\n"
    "static int np_strike_read(void)")
D_REAL += func(NETPOOL_H, "static void np_strike_write(const char *why)") + "\n}\n" + NP_INSTALL
D_REAL += func(MAIN_C, "static void np_auto_arm(int forced)") + "\n}\n"
D_REAL += MAIN_C[MAIN_C.index("static int g_memo_boots = 0;"):MAIN_C.index("// Frame INJECT_AFTER_FLIPS on a Pro: a stale CANVAS RES memo")]
D_REAL = "static void classic_memo_path(char *out, size_t cap) { snprintf(out, cap, MEMO, g_title_id); }\n" + D_REAL
D_BOOT = r'''
/* one start of the title: the ini and the disk decide */
static void boot(void)
{
    const int m = 8, m_cfg = 8;
    int pro_cv_struck = get(LOG_DIR "/pro_try-%s.strike") != NULL, pro_cls_struck = get(LOG_DIR "/pro_cls-%s.strike") != NULL;
    boot_log[0] = 0; done = forced = 0; np_reset_state(); g_memo_retry = g_np_retry = g_memo_busy_try = g_safe_active = 0;
    g_canvas_mode = g_safe = g_ladder_canvas_boot = g_ladder_classic_boot = g_ladder_memo_boot = g_ladder_wrote_memo = 0;
    g_pro_try = g_pro_cv_try = g_pro_auto = g_pro_res_cls = g_pro_cls = g_pro_cls_off = 0; g_ladder_memo_line[0] = g_cv_fail_tag[0] = 0;
    g_pro_cls_why = 0; g_pro_strike_kind = "pro_try";
@BLOCK@
    if (g_canvas_mode) g_safe = 1;
}
static void fresh(const char *title, int neo, int pool_flag)
{
    memset(vf, 0, sizeof(vf));
    snprintf(g_title_id, sizeof(g_title_id), "%s", title);
    g_is_neo = neo; pool_present = pool_flag;
    if (pool_flag) put(NP_FLAG "%.0s", "*\n");
}
static void ini(int fg_path, int fg_ver, int hz, int mult)
{
    memset(&g_cfg, 0, sizeof(g_cfg));
    g_cfg.fg_path = fg_path; g_cfg.fg_ver = fg_ver; g_cfg.target_hz = hz; g_cfg.fg_mult = mult; g_cfg.fps_lock = 60;
}
static int fails;
#define CHECK(c) do { if (!(c) && ++fails <= 12) { printf("D FAIL line %d: %s | title %s neo %d fg_path %d fg_ver %d hz %d x%d pool flag %d " \
        "memo %d nopool %d -> %s\n", __LINE__, #c, g_title_id, g_is_neo, g_cfg.fg_path, g_cfg.fg_ver, g_cfg.target_hz, g_cfg.fg_mult, \
        pool_present, get(MEMO) != NULL, get(NOPOOL) != NULL, g_canvas_mode ? "canvas" : "classic"); } } while (0)
#define MEMO_LINE "CANVAS FORMAT need=0x0 free=0x0 short=0x0 (0.0MB) fmt=0x88000000 1920x1080 neo=0\n"
/* every picture / output setting of the ini */
#define EACH_INI(p) for (int v = 0; v < 3; v++) for (int h = 0; h < 3; h++) for (int x = 2; x <= 4; x++) \
        if (ini((p), v, h == 0 ? 60 : h == 1 ? 100 : 120, x), 1)
'''
D_MAIN1 = r'''
/* AUTO-1: the memo is honoured by AUTO whatever the picture / output settings, with and without the pool flag; NEW ignores it */
static void memo_rule(void)
{
    for (int neo = 0; neo <= 1; neo++) for (int pf = 0; pf <= 1; pf++) for (int np = 0; np <= 1; np++) {
        EACH_INI(FGP_AUTO) {
            fresh("CUSA09171", neo, pf);
            boot();   /* nothing on disk: the new mode, on the pool when the flag lists the title */
            CHECK(g_canvas_mode && g_ladder_canvas_boot && g_np.on == pf && (neo || g_memo_boots));
            put(MEMO, MEMO_LINE);
            if (np) put(NOPOOL, "CANVAS GPU BUSY");
            boot();
            CHECK(!g_canvas_mode && g_ladder_classic_boot && !g_np.on && g_fgp == FGP_AUTO && get(MEMO));
            CHECK(neo || (g_ladder_memo_boot && strstr(boot_log, "has " LOG_DIR "/classic-CUSA09171.auto (CANVAS FORMAT")));
        }
        EACH_INI(FGP_NEW) {   /* the explicit NEW: the canvas, memo not read, kept for AUTO; as in the base */
            fresh("CUSA09171", neo, pf);
            put(MEMO, MEMO_LINE);
            if (np) put(NOPOOL, "x");
            boot();
            CHECK(g_canvas_mode && !g_memo_boots && !g_ladder_memo_boot && g_np.on == pf && get(MEMO));
        }
        EACH_INI(FGP_CLASSIC) {
            fresh("CUSA09171", neo, pf);
            boot();
            CHECK(!g_canvas_mode && !g_memo_boots && !g_np.on && g_ladder_classic_boot);
        }
    }
    /* a cv_classic_title title: the pool and its .nopool decide, never the memo (as before) */
    for (int memo = 0; memo <= 1; memo++) EACH_INI(FGP_AUTO) {
        fresh("CUSA13323", 0, 1);
        if (memo) put(MEMO, MEMO_LINE);
        boot();
        CHECK(g_canvas_mode && g_np.on && g_np.forced);
        put(NOPOOL, "CANVAS LOWMEM");
        boot();
        CHECK(!g_canvas_mode && !g_np.on);
    }
    /* the crash guard list stays: classic without a memo */
    for (int neo = 0; neo <= 1; neo++) EACH_INI(FGP_AUTO) { fresh("CUSA06534", neo, 1); boot(); CHECK(!g_canvas_mode); }
}
/* AUTO-3: the titles of the former built-in classic default (owner 2026-12-22: every title is AUTO) */
static void former_list(void)
{
    static const char *const t[] = { "CUSA18723", "CUSA18742", "CUSA28863", "CUSA17419", "CUSA17416", "CUSA18007", "CUSA16490", "CUSA16596" };
    for (unsigned i = 0; i < sizeof(t) / sizeof(t[0]); i++) for (int pf = 0; pf <= 1; pf++) for (int hfr = 0; hfr <= 1; hfr++) {
        ini(FGP_AUTO, hfr, hfr ? 120 : 60, hfr ? 4 : 2);
        fresh(t[i], 0, pf); boot();
        CHECK(g_canvas_mode && g_fgp == FGP_AUTO && g_auto_route && g_np.on == pf);   /* the new mode first */
        put(MEMO, "CANVAS LOWMEM need=0x1b10000 free=0x200000 short=0x1910000 (25.1MB) fmt=0x80000000 1920x1080 neo=0\n");
        boot();
        CHECK(!g_canvas_mode && g_ladder_memo_boot && !g_np.on);   /* a memo, also one from before: classic */
        ini(FGP_CLASSIC, 0, 60, 2); fresh(t[i], 0, pf); boot();
        CHECK(!g_canvas_mode && strstr(boot_log, "the launcher's FG path CLASSIC 2.36"));
    }
}
/* pool_fallback: a LOWMEM memo written without a pool is retried once, when sysflex.ok says PASS */
static void memo_retry(void)
{
#define LOWMEM0 "CANVAS LOWMEM need=0x1310000 free=0x400000 short=0xf10000 (15.1MB) pool=0 fmt=0x80000000 1920x1080 neo=0\n"
    static const char *const t[] = { "CUSA08155", "CUSA13323" };   /* an ordinary title; one of cv_classic_title (its .nopool decides) */
    for (int i = 0; i < 2; i++) for (int neo = 0; neo <= (i == 0); neo++) for (int fb = 0; fb <= 1; fb++) for (int pass = 0; pass <= 1; pass++) {
        int go = fb && pass;
        g_np_fb = fb; sf_pass = pass;
        ini(FGP_AUTO, 0, 120, 4); fresh(t[i], neo, 1);
        put(MEMO, LOWMEM0); put(NOPOOL, "CANVAS LOWMEM");
        boot();
        CHECK(g_canvas_mode == go && g_np.on == go && g_memo_retry == go && get(MEMO) && get(NOPOOL));
        CHECK((strstr(get(MEMO), " pool=1 ") != NULL) == go);
        if (!go) continue;
        boot();   /* that start crashed or was closed before frame 120: classic, and no further retry */
        CHECK(!g_canvas_mode && !g_memo_retry && strstr(get(MEMO), " pool=1 "));
        fresh(t[i], neo, 1); put(MEMO, LOWMEM0); put(NOPOOL, "CANVAS LOWMEM");
        boot(); classic_memo_retry_done(); boot();   /* it reached the canvas: the new mode from now on */
        CHECK(g_canvas_mode && !g_memo_retry && !get(MEMO) && !get(NOPOOL));
        ini(FGP_CLASSIC, 0, 60, 2); fresh(t[i], neo, 1); put(MEMO, LOWMEM0); boot();
        CHECK(!g_canvas_mode && strstr(get(MEMO), " pool=0 "));   /* the player's CLASSIC: nothing is touched */
    }
    g_np_fb = sf_pass = 0;
    /* the memo_retry flag: GPU BUSY / LOWMEM memos of any build are classic for N starts, then one start is the new mode */
    static const char *const w[] = { "CANVAS GPU BUSY", "CANVAS LOWMEM", "CANVAS FORMAT" };
    for (int i = 0; i < 2; i++) for (int k = 0; k < 3; k++) for (int on = 0; on < 2; on++) {
        char m0[160]; int n = 0, wait = k ? 8 : 4;
        snprintf(m0, sizeof(m0), "%s need=0x0 free=0x0 short=0x0 (0.0MB) fmt=0x80000000 1920x1080 neo=0\n", w[k]);
        g_memo_wait = on; ini(FGP_AUTO, 0, 120, 4); fresh(t[i], 0, 1); put(MEMO, m0); put(NOPOOL, w[k]);
        for (boot(); !g_canvas_mode && n < 100; n++) { CHECK((i || g_ladder_memo_boot) && !g_np.on); boot(); }
        CHECK(n == (on && k < 2 ? wait : 100));
        if (n == 100) { CHECK(!strcmp(get(MEMO), m0)); continue; }
        CHECK(g_np.on && g_memo_retry == 2 && get(NOPOOL));
        boot(); CHECK(!g_canvas_mode);                               /* that start crashed: classic again, twice as long */
        for (n = 1; !g_canvas_mode && n < 100; n++) boot();
        CHECK(n == 2 * wait + 1);
        g_safe_active = 1; classic_memo_retry_done(); CHECK(!get(MEMO) == (k == 1));
        if (!k) for (uint64_t now = 1; now < 200000000u; now += 2000000u) classic_memo_busy_poll(now, 0u, 1);
        boot(); CHECK(g_canvas_mode && !g_memo_retry && !get(MEMO) && !get(NOPOOL));
    }
    g_memo_wait = 0;
}
/* classic runs, the ini asks for L3 x4 at 120 Hz: the menu rows and the "options effective" line name what really runs */
static void classic_status(void)
{
    OptState s; char b[384 - 19 - 2];   /* what opt_log_line leaves of one log slot, before the cause */
    memset(&s, 0, sizeof(s));
    s.framegen = 1; s.fg_ver = 1; s.target_hz = s.out_hz = 120; s.fg_mult = 4; s.eff_mult = 2; s.nmid = 3; s.started = 1; s.fg_path = 1;
    s.mode8 = 1; s.detected_60fps = 1; s.fps_lock = 60; s.hud_protect = 1; s.game_vectors = 1; s.active_ver = 2;   /* canvas_mode 0 */
    opt_format(b, sizeof(b), &s);
    printf("D status: %s\n", b);
    if (!strstr(b, "fg_ver=l3(limited: l3 cannot run here -> 2.37)") || !strstr(b, "fg_mult=x4(limited: classic -> x2 max)") ||
        !strstr(b, "target_hz=120(active: 120 hz rgb 24b)") || !strstr(b, "framegen=on(active: 60 -> 120 fps)")) { fails++; printf("D FAIL status\n"); }
}
'''
# frame 120 of the same starts: the 60 fps / 10-bit / format gate cut out of safe_try_activate, ladder_memo_classic_step4,
# safe_refuse and ladder_finish_frame120 as they are, the texts from vnotify.c. The memory set-up behind the gate is not
# played: a canvas that passes the gate counts as running, a classic start as set up at RegisterBuffers.
LIVE_H = (SRC / "canvas_live.h").read_text(encoding="utf-8").replace("\r\n", "\n")
_sta = func(MAIN_C, "static void safe_try_activate(uint32_t handle)\n{")
GATE = _sta[_sta.index("    if (g_auto_canvas && g_canvas_mode && g_detected_60fps && !hfr_allows_60fps_fg()) {"):
            _sta.index("    if (g_canvas_mode && g_t_dfmt == 9u)\n")]
D_F120 = r'''
enum { PRO_N_CLS_AUTO = 9 };   /* prodiag.h */
#define VN_HOST 1
#include "vnotify.c"
static uint64_t vn_clock = 1;
uint64_t vn_now(void) { return vn_clock; }
void vn_host_send(const char *t) { (void)t; }
int vn_host_flag(char *b, int cap) { (void)b; (void)cap; return 0; }
static void spare_refused(void) {}   /* spare.h, its own test */
static char trace[4096];
static void lg(const char *f, ...)
{
    size_t n = strlen(trace);
    va_list ap;
    va_start(ap, f);
    vsnprintf(trace + n, sizeof(trace) - n - 1, f, ap);
    va_end(ap);
}
#define np_logf lg
#define CV_10BIT_FORMAT 0x88000000u
#define CV_POOL_BYTES 0x17c0000u
#define CV_CTL_BYTES 0x40000u
#define GPU_SZ 0x40000u
static int g_cv_10bit, g_auto_10bit_used, g_detected_60fps, g_out_hz = 60, g_hz_last_err, g_fmt_supported = 1, g_mbuf_state, g_mid1080;
static int g_inject_on, g_safe_active, g_adapt_early_crashes, g_fg_off, g_mem_tight, g_cv_lite, g_cv_np, g_auto_np_tried, g_shave_n, g_ss_held;
static int g_late60_active, g_late60_done, g_late60_flag = 1, g_ladder_notified, g_ladder_inert_ik, g_ladder_native60, g_ladder_60to30_logged;
static int g_prof_fg_none, g_ss_refused, g_pro_gate_said;
static int cv_gov_hfr60_on;   /* hfr60_tier: off everywhere but at the end of case_09171() */
static uint32_t g_t_dfmt, g_cv_scanout_fmt, g_flips = 120, g_ngame = 3, g_avail_reserve_n, g_cv_boot_reserve_n;
static size_t g_pre_size; static void *g_pre_mem; static long g_pre_mem_phys;
static struct { uint32_t format; } g_attr;
static struct { int ladder; } g_vs;
static char g_inert_reason[32];
static const char *g_ladder_tag_last;
static size_t dm_avail(size_t a) { (void)a; return 0x7000000; }
static size_t total_shaved_bytes(void) { return 0; }
static size_t ladder_ours_dm(void) { return 0; }
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *f) { *f = 0x2c00000; return 0; }
static int fg_res_supported(uint32_t w, uint32_t h) { (void)w; (void)h; return 1; }
static int mbufs_ready(uint32_t h) { (void)h; return g_mbuf_state == 1; }
#define RM_TRYING 0   /* render_mode.h: no render size on trial */
static int ss_on_refuse(const char *w) { (void)w; return 0; }
static int ss_want(int a, int b, int c, int d, int e, int f, int g, int h) { (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; return 0; }
static void release_early_mem(void) {}
static void release_early_work(void) {}
static void release_early_gpu(void) {}
static void canvas_np_drop(void) {}
static void canvas_lite_drop(void) {}
static void safe_state_write(int s) { (void)s; }
static void own_unused(void) {}
static void ladder_enter_scan_only(void) { g_inject_on = 0; }
static int np_loader_gone(void) { return 0; }
static int late60_can_start(void) { return g_late60_flag && g_canvas_mode; }
static int late60_scope_ok(int neo, uint32_t w, uint32_t h, int f, uint32_t d, uint32_t s) { (void)neo; (void)w; (void)h; (void)f; (void)d; (void)s; return 1; }
static int late60_gate(int flag, int scope) { return flag && scope; }
static int mem_next(int left) { return left; }   /* test_mem_next.py */
static void mem_next_over(void) {}
static int mem_left(void) { return 0; }
''' + "".join(func(s, h) + "\n}\n" for s, h in (
    (LIVE_H, "static inline int cv_dfmt_ok(uint32_t dfmt, uint32_t fmt)"),
    (MAIN_C, "static inline int hfr_allows_60fps_fg(void)"), (MAIN_C, "static inline int native60_blocks_fg(void)"),
    (MAIN_C, "static const char *memo_next_name(void)"), (MAIN_C, "static void memo_next_notice(uint32_t a, uint32_t fmt, const char *cf)"),
    (MAIN_C, "static void safe_refuse(const char *why)"), (MAIN_C, "static void ladder_memo_classic_step4(const char *why)"),
    (MAIN_C, "static void ladder_finish_frame120(uint32_t handle)"))) + r'''
static void frame120_gate(void)
{
    int pro_cv_ok = 0;
@GATE@
    g_safe_active = 1; g_mbuf_state = 1;
}
/* the game reaches frame 120 at 60 or 30 fps with a 2_10_10_10 1920x1080 scanout; toast = the one message on screen */
static uint32_t scan_fmt = CV_10BIT_FORMAT;
static void frame120(int fps60, char *toast, size_t cap)
{
    g_bw = 1920; g_bh = 1080; g_attr.format = g_cv_scanout_fmt = scan_fmt; g_t_dfmt = 9u;
    g_cv_10bit = g_auto_10bit_used = g_safe_active = g_ladder_native60 = 0; g_detected_60fps = fps60;
    g_cv_fail_need = g_cv_fail_free = g_cv_fail_short = 0; g_cv_short_10th_mb = 0;
    g_mbuf_state = !g_canvas_mode; g_inject_on = 8; g_inert_reason[0] = trace[0] = 0;
    memset(&g_vn, 0, sizeof(g_vn)); vn_clock += 60000000ull;
    if (g_canvas_mode) frame120_gate();
    if (g_canvas_mode && !g_safe_active) g_inject_on = 0;   /* vout_fg_ctx_init */
    ladder_finish_frame120(1);
    toast[0] = 0;
    vn_io_tick(vn_clock, toast, cap);
    CHECK(!vn_io_tick(vn_clock + 60000000ull, trace + sizeof(trace) - 200, 199));   /* one message, not two */
}
/* CUSA09171, the owner's console 2026-12-22 (boot-CUSA09171.prev.txt, boot-CUSA09171.txt, classic-CUSA09171.auto): 2_10_10_10
   scanout, 60 fps at frame 120, the kit's pool flag. Start 1 with the default ini, then L3 / 120 Hz / x4 from the menu */
static void case_09171(void)
{
    char t[VN_LEN];
    fresh("CUSA09171", 0, 1);
    ini(FGP_AUTO, 0, 60, 2); boot(); frame120(1, t, sizeof(t));
    CHECK(g_canvas_mode && !get(MEMO) && !strcmp(g_inert_reason, "INERT: SAFE 60FPS NATIVE"));   /* 60 Hz: as before, no memo */
    CHECK(!strcmp(t, "VCFG: already 60 fps - FG starts if it drops to 30") && strstr(trace, "LADDER step 5 (native_60fps): "));
    /* at 120 Hz the canvas takes it, without a flag file and without a memo (until 2026-12-22 it was refused: CANVAS FORMAT) */
    ini(FGP_AUTO, 1, 120, 4); boot(); frame120(1, t, sizeof(t));
    CHECK(g_canvas_mode && g_safe_active && g_cv_10bit && !get(MEMO) && !get(NOPOOL) && strstr(boot_log, "(~60 fps)"));
    /* what the canvas cannot take is still classic 2.36 from the next start: the same game in HDR PQ */
    scan_fmt = 0x88740000u;
    boot(); frame120(1, t, sizeof(t));
    CHECK(g_canvas_mode && !g_safe_active && !strcmp(g_inert_reason, "INERT: SAFE CANVAS HDR PQ") && g_ladder_native60);
    CHECK(get(MEMO) && !strcmp(get(MEMO), "CANVAS HDR PQ need=0x0 free=0x0 short=0x0 (0.0MB) fmt=0x88740000 1920x1080 neo=0\n") && !get(NOPOOL));
    printf("D start 1 (120 Hz x4): '%s'\n   %s", t, strstr(trace, "LADDER") ? strstr(trace, "LADDER") : "no LADDER line\n");
    CHECK(strstr(t, "restart the game for FG (classic 2.36)"));
    CHECK(strstr(trace, "LADDER step 4 (classic_memo): canvas failed (CANVAS HDR PQ: ") && strstr(trace, "restart the game for FG (classic 2.36); late60 armed"));
    boot(); frame120(1, t, sizeof(t));
    CHECK(!g_canvas_mode && !g_np.on && !native60_blocks_fg());   /* classic, 60 -> 120 allowed */
    printf("D start 2 (120 Hz x4): '%s'\n   %s", t, strstr(trace, "LADDER") ? strstr(trace, "LADDER") : "no LADDER line\n");
    CHECK(strstr(trace, "LADDER step 4 (classic_236): classic 2.36 from plugin_load (memo: CANVAS HDR PQ") && strstr(t, "classic 2.36 active"));
    /* a PS4 Pro whose canvas cannot take the title: it says so once per version, and nothing else in its place */
    for (int up = 1; up >= 0; up--) {
        const int neo = g_is_neo, memo = g_ladder_memo_boot;
        g_ladder_memo_boot = 0;
        g_is_neo = g_pro_res_cls = g_pro_cls = 1; g_title_upgraded = up;
        memset(&g_vn, 0, sizeof(g_vn)); vn_clock += 60000000ull; t[0] = 0;
        ladder_finish_frame120(1); vn_io_tick(vn_clock, t, sizeof(t));
        CHECK(up ? !strcmp(t, "VCFG: PS4 Pro - new mode failed here before: classic 2.36") : !t[0]);
        g_is_neo = neo; g_ladder_memo_boot = memo; g_pro_res_cls = g_pro_cls = 0; g_title_upgraded = 1;
    }
    /* back to 60 Hz: still classic, inert at 60 fps, FG when the game drops to 30 */
    ini(FGP_AUTO, 0, 60, 2); boot(); frame120(1, t, sizeof(t));
    CHECK(!g_canvas_mode && native60_blocks_fg() && !strcmp(t, "VCFG: already 60 fps - FG starts if it drops to 30"));
    /* the explicit NEW tries the canvas again; its refusal promises no restart, because NEW never reads the memo */
    ini(FGP_NEW, 1, 120, 4); boot(); frame120(1, t, sizeof(t));
    CHECK(g_canvas_mode && !g_safe_active && !strstr(t, "restart the game"));
    scan_fmt = CV_10BIT_FORMAT;
    /* the same scanout at ~30 fps: the canvas takes it (ladder step 3), no refusal and no memo */
    fresh("CUSA09171", 0, 1);
    ini(FGP_AUTO, 1, 120, 4); boot(); frame120(0, t, sizeof(t));
    CHECK(g_canvas_mode && g_safe_active && g_cv_10bit && !get(MEMO));
    /* hfr60_tier changes nothing here: the native-60 start at 120 Hz takes the same step, at 60 Hz it stays native */
    cv_gov_hfr60_on = 1;
    fresh("CUSA09171", 0, 1);
    ini(FGP_AUTO, 0, 120, 4); boot(); frame120(1, t, sizeof(t));
    CHECK(g_canvas_mode && g_safe_active && g_cv_10bit && !get(MEMO) && strstr(boot_log, "(~60 fps)"));
    ini(FGP_AUTO, 0, 60, 2); boot(); frame120(1, t, sizeof(t));
    CHECK(g_canvas_mode && !g_safe_active && !get(MEMO) && !strcmp(g_inert_reason, "INERT: SAFE 60FPS NATIVE"));
    cv_gov_hfr60_on = 0;
}
'''
D_MAIN = r'''
int main(void)
{
    memo_rule();
    former_list();
    memo_retry();
    classic_status();
    case_09171();
    printf(fails ? "D: FAILED (%d)\n" : "D: OK\n", fails);
    return fails != 0;
}
'''
outD = run_c("engsel_d", D_PRELUDE + D_REAL + D_BOOT.replace("@BLOCK@", BLOCK) + D_MAIN1 + D_F120.replace("@GATE@", GATE) + D_MAIN)
print("\n".join(outD.strip().splitlines()[-20:]))
check("D: OK" in outD, "D: starts played with the real decision block")

if fails:
    print(f"test_engsel: {len(fails)} FAILED")
    sys.exit(1)
print("test_engsel: all checks passed")
