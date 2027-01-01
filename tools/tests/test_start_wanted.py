#!/usr/bin/env python3
"""start_wanted.h: a start that ends because the player asked for a new one in the menu is not read as one that died.

Review 17: such a restart in the first 180 / 600 generated frames of a PS4 Pro game left the armed strike on the disk, and the game was on
the older engine, or without generated frames, for the whole version. The real function with the real writers and readers of every mark on
files in memory: armed, then the player's restart, then what the next start reads; the same without the call is the death it stands for.
After a refusal every file is as it was. What a start has seen (a verdict) stays. Broken copies fail.
The last part knows every file per title that the plugin writes: a new one has to be put on one of the two lists."""
import pathlib
import re
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "start_wanted"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


MAIN, WANTED, PAD, MEMO = read("main.c"), read("start_wanted.h"), read("pad_keep.h"), read("busy_memo.h")
RM = (HERE / "test_render_mode.py").read_text(encoding="utf-8")
FS = RM[RM.index('PRE = r"""') + 10:RM.index("typedef int OrbisKernelModule;")]   # files in memory


def fn(s: str, head: str) -> str:
    i = s.index(head)
    return s[i:s.index("\n}\n", i) + 3]


def cut(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


C = r"""
#define STAGE(...) do { snprintf(g_said, sizeof(g_said), __VA_ARGS__); } while (0)
static char g_said[400];
static const char *g_title_id = "TITLE00001"; static uint32_t g_flips = 300, g_vo_submit_flips;
static uint64_t g_now = 5000000, g_pad_read_t, g_pad_read_first;
static uint64_t sceKernelGetProcessTime(void) { return g_now; }
#define PRODIAG_ENABLED 1
#define MARK_KEPT(m)
static volatile int g_pro_try_strike_armed, g_pro_try_tripped, g_late60_strike_armed, g_camvec_strike_armed;
static int g_pro_quiet, g_late60_leftover, g_camvec_leftover, g_ladder_wrote_memo, g_bx_armed;
static const char *g_pro_strike_kind = "pro_try";
static struct { int armed_cleared; } g_pro_wd;
static BetaExpState g_bx;
static unsigned g_hz_kern = 0xffff0077u;
static unsigned start_run(void) { return 0; }         /* not known */
static int g_wanted = -1, g_told;                     /* the two that have tests of their own (test_render_mode, test_uncap_auto) */
static void rm_wanted(int on) { g_wanted = on; }
static int g_cr_wanted; static void cr_wanted(int on) { g_cr_wanted = on; }
static int g_search_wanted; static void search_wanted(int on) { g_search_wanted = on; }
static void ua_restarts(void) { g_told++; }
#define VCFG_TRACE_VERSION "9.9"
@REAL@
#define P(k) LOG_DIR "/" k
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: %s: ", __LINE__, #c); printf(__VA_ARGS__); printf("\n"); } } while (0)
static F g_was[24];
static void keep(void) { memcpy(g_was, g_fs, sizeof(g_fs)); }
static int same(void)      /* the text of every file as at keep() */
{
    for (int i = 0; i < 24; i++) {
        F *f = &g_was[i], *g = f->used ? fs_find(f->path) : 0;
        if (f->used && (!g || g->n != f->n || memcmp(g->data, f->data, (size_t)f->n))) { printf("  %s is '%s', was '%s'\n", f->path, g ? g->data : "(gone)", f->data); return 0; }
    }
    return 1;
}
static void clean(void)
{
    memset(g_fs, 0, sizeof(g_fs)); memset(&g_bx, 0, sizeof(g_bx)); memset(&g_pro_wd, 0, sizeof(g_pro_wd)); memset(g_memo_line, 0, sizeof(g_memo_line));
    g_pro_try_strike_armed = g_pro_try_tripped = g_late60_strike_armed = g_camvec_strike_armed = g_camvec_leftover = g_ladder_wrote_memo = g_bx_armed = 0;
    g_memo_retry = g_memo_busy_try = 0; g_pad_tries = -1; g_hz_try_t = 0; g_wanted = -1; g_told = 0; g_pro_strike_kind = "pro_try";
}
static BetaExpState disk(void) { BetaExpState b; beta_exp_parse(fs_get(P("betaexp-TITLE00001.ini")), &b); return b; }
#define BUSY "CANVAS GPU BUSY need=0x0 free=0x0 short=0x0 (0.0MB) pool=1 left=%u next=%u fmt=0x88000000 1920x1080 neo=0\n"
static void memo_file(unsigned left, unsigned next) { char t[192]; snprintf(t, sizeof(t), BUSY, left, next); fs_put(P("classic-TITLE00001.auto"), t); }
static int memo_start(void) { g_memo_retry = g_memo_busy_try = 0; g_memo_wait = 1; g_flips = 0; classic_memo_wait_check(); g_flips = 300; return g_memo_retry; }   /* 2: this start tries the canvas */
static int guarded(char *w, size_t n) { return pro_try_strike_read(w, n) || (g_pro_quiet & pro_quiet_bit()); }   /* the file is there, forgiven or not */
int main(void)
{
    char why[64];
    /* a start ends in its first seconds and nothing says why (test_start_mark.py has the cases where it is known): once is forgiven, twice in a row is not, a crash never */
    for (int k = 0; k < 2; k++) {
        clean(); g_pro_strike_kind = k ? "pro_cls" : "pro_try"; g_pro_quiet = 0;
        CHECK(pro_try_strike_read(why, sizeof(why)) == 0 && pro_try_strike_write("armed: not there yet"), "the first start");
        CHECK(pro_try_strike_read(why, sizeof(why)) == 0, "one quiet end: %s", why);
        CHECK(pro_try_strike_write("armed: not there yet") && pro_try_strike_read(why, sizeof(why)) == 1 && !strcmp(why, "two starts in a row ended early"), "two in a row: %s", why);
        CHECK(pro_try_strike_read(why, sizeof(why)) == 1 && !strcmp(why, "two starts in a row ended early"), "and stays: %s", why);
        pro_try_strike_clear(); CHECK(!guarded(why, sizeof(why)), "good frames");
        pro_try_strike_write("armed: not there yet"); CHECK(pro_try_strike_read(why, sizeof(why)) == 0, "starts from zero after them");
        pro_try_strike_write("crash sig=11 flips=300"); CHECK(pro_try_strike_read(why, sizeof(why)) == 1, "a crash counts at once");
    }
    /* a PS4 Pro start, on either engine */
    for (int k = 0; k < 2; k++) {
        clean(); g_pro_strike_kind = k ? "pro_cls" : "pro_try"; g_pro_quiet = 0;
        CHECK(pro_try_strike_write("armed: not there yet"), "written"); g_pro_try_strike_armed = 1; keep();
        CHECK(guarded(why, sizeof(why)), "a death: counted");
        start_wanted(1); CHECK(!guarded(why, sizeof(why)) && !g_pro_try_strike_armed && g_wanted == 1 && g_told == 1, "wanted: %s", g_said);
        start_wanted(0); CHECK(guarded(why, sizeof(why)) && !strncmp(why, "armed", 5) && g_pro_try_strike_armed == 1 && g_wanted == 0, "refused: guarded again, %s", why);
        /* its good frames came while the game was on its way out: nothing would ever take a new one back */
        start_wanted(1); g_pro_wd.armed_cleared = 1; start_wanted(0); CHECK(!guarded(why, sizeof(why)) && !g_pro_try_strike_armed, "good meanwhile");
        /* the watchdog's word, or no strike of this start: stays */
        clean(); pro_try_strike_write("black"); keep(); start_wanted(1); CHECK(same(), "a verdict"); start_wanted(0); CHECK(same() && !g_pro_try_strike_armed, "a verdict");
    }
    /* the late start at 60 fps */
    clean(); late60_strike_write(); g_late60_strike_armed = 1; keep(); start_wanted(1); CHECK(!late60_strike_read() && !g_late60_strike_armed, "late60"); start_wanted(0); CHECK(same() && g_late60_strike_armed == 1, "late60 refused");
    clean(); late60_strike_write(); start_wanted(1); CHECK(late60_strike_read(), "an older one stays");
    /* the camera path counts: back to what this start has found */
    for (int found = 0; found < 2; found++) {
        clean(); g_camvec_leftover = found; vstrike_write("camvec", found + 1); g_camvec_strike_armed = 1; keep();
        start_wanted(1); CHECK(vstrike_read("camvec") == found && !g_camvec_strike_armed, "camvec %d: %d", found, vstrike_read("camvec")); start_wanted(0); CHECK(same() && g_camvec_strike_armed == 1, "camvec refused");
    }
    /* the beta defaults: one end before frame 720 is forgiven, the second in a row is not; hung for 10 s is not */
    for (int k = 0; k < 2; k++) {
        clean(); g_bx.exp = g_bx.run = 1; if (k) g_bx.steady = g_bx.stall = 1; else g_bx.early = 1; g_bx_armed = 1; beta_exp_write(); keep();
        BetaExpState b = disk(); CHECK(beta_exp_bad(&b, 0, 0, 0, 0) == (k ? 2 : 3), "a death");
        start_wanted(1); b = disk(); CHECK(!beta_exp_bad(&b, 0, 0, 0, 0) && !beta_exp_early_next(&b), "beta %d", k); CHECK(beta_exp_bad(&b, 5, 5, 5, 5) == 1, "a crash is still one");
        start_wanted(0); CHECK(same(), "beta refused");
    }
    clean(); g_bx.off = 1; beta_exp_write(); keep(); start_wanted(1); start_wanted(0); CHECK(same(), "beta off: nothing of this start");
    /* classic after a refusal: the start that tries the canvas again has paid with a longer pause before it began */
    clean(); memo_file(0, 8); CHECK(memo_start() == 2, "tries"); g_memo_busy_try = 1; keep(); CHECK(strstr(fs_get(P("classic-TITLE00001.auto")), " left=16 next=16"), "paid: %s", g_memo_line);
    start_wanted(1); CHECK(memo_start() == 2 && same(), "tries again, for the same price: %s", fs_get(P("classic-TITLE00001.auto")));
    start_wanted(1); start_wanted(0); CHECK(same(), "memo refused"); CHECK(memo_start() != 2, "a death: classic");
    clean(); memo_file(0, 64); memo_start(); keep(); start_wanted(1); CHECK(memo_start() == 2 && same(), "the longest pause stays the longest");
    clean(); memo_file(0, 8); memo_start(); g_memo_busy_try = -1; keep(); start_wanted(1); CHECK(same(), "busy again: that is the answer");
    clean(); memo_file(0, 8); memo_start(); g_ladder_wrote_memo = 1; memo_file(8, 8); keep(); start_wanted(1); CHECK(same(), "refused again: a new memo");
    clean(); memo_file(8, 8); classic_memo_read(g_memo_line, sizeof(g_memo_line)); g_memo_retry = 1; keep(); start_wanted(1); CHECK(strstr(fs_get(P("classic-TITLE00001.auto")), " pool=0"), "the one try with a pool"); start_wanted(0);
    CHECK(strstr(fs_get(P("classic-TITLE00001.auto")), " pool=1") != 0, "refused");
    clean(); memo_file(3, 8); keep(); start_wanted(1); start_wanted(0); CHECK(same(), "a classic start has no try");
    /* the pad hook: left out after two starts in a row that ended before the game read its pad */
    clean(); CHECK(padhook_may() && g_pad_tries == 1, "1"); keep(); start_wanted(1); CHECK(g_pad_tries == -1, "%s", fs_get(P("pad-TITLE00001.txt"))); g_pad_tries = -1; CHECK(padhook_may() && g_pad_tries == 1, "not counted: %d", g_pad_tries);
    start_wanted(1); start_wanted(0); CHECK(same() && g_pad_tries == 1, "pad refused"); g_pad_tries = -1; CHECK(padhook_may() && g_pad_tries == 2, "a death counts");
    clean(); pad_note(-1); keep(); start_wanted(1); start_wanted(0); CHECK(same(), "it has held");
    /* an output rate: counts when the console itself was started again */
    clean(); hz_try_mark(0x1234u, 120); g_hz_kern = 0xffff0178u; keep(); CHECK(hz_try_hung(0x1234u, 120) == 1, "a hang"); clean(); g_hz_kern = 0xffff0077u; hz_try_mark(0x1234u, 120); start_wanted(1); g_hz_kern = 0xffff0178u; CHECK(!hz_try_hung(0x1234u, 120), "wanted");
    puts(bad ? "FAILED" : "ok");
    return bad != 0;
}
"""


def real(wanted: str) -> str:
    m = MAIN
    beta = cut(m, "/* beta heal core */", "/* end beta heal core */")
    heads = ("static void classic_memo_path(", "static int classic_memo_read(", "static int classic_memo_put(", "static int classic_memo_mark(", "static int classic_memo_wait_put(",
             "static void classic_memo_wait_check(", "static int pro_quiet_bit(", "static void pro_try_strike_path(", "static int pro_strike_put(", "static int pro_try_strike_read(", "static int pro_try_strike_write(", "static void pro_try_strike_clear(",
             "static void __attribute__((unused)) late60_strike_path(", "static int __attribute__((unused)) late60_strike_read(", "static int __attribute__((unused)) late60_strike_write(",
             "static void __attribute__((unused)) late60_strike_clear(", "static void vstrike_path(", "static int vstrike_count(", "static int vstrike_read(", "static int vstrike_write(", "static void vstrike_clear(")
    globs = ("static int g_memo_retry = 0;   //", "static int g_memo_wait = 0;    //", "static int g_memo_busy_try = 0;   //", "static char g_memo_line[192];")
    body = "".join(cut(m, g, "\n") + "\n" for g in globs)
    for h in heads:
        i = m.index(h)
        line = m[i:m.index("\n", i)]
        while line.endswith(";"):   # a declaration, the function itself comes later
            i = m.index(h, i + 1); line = m[i:m.index("\n", i)]
        body += line + "\n" if line.endswith("}") else fn(m[i:], h)
    body += cut(m, "#define HZ_TRY_US", "static void hz_try_over(")
    pad = cut(PAD, "/* pad note core", "/* end pad note core */")
    defs = "".join(cut(PAD, f"#define {d} ", "\n") + "\n" for d in ("PAD_HOLDS_US", "PAD_TRIES", "PAD_UNREAD_US"))
    gbm = cut(MEMO, "#define GBM_WAIT_MAX", "    return n > 0 && (size_t)n < cap;\n}") + "    return n > 0 && (size_t)n < cap;\n}\n"
    text = "".join(fn(m, h) for h in ("static int flag_fd_text(", "static int mem_read_text(", "static int beta_exp_write("))
    text += fn(MEMO, "static inline int mark_holds(")
    text += read("start_mark.h").replace("#pragma once\n", "") + cut(m, "static volatile char g_pro_front", "\n") + "\nstatic SmLook g_pro_look;\nstatic int pro_front_put(char f) { (void)f; return 1; }\n"
    code = C.replace("@REAL@", text + cut(MEMO, "#define GBM_WHY", "\n") + "\n" + gbm + body + defs + pad + wanted)
    return FS + beta + code


def run(name: str, wanted: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(real(wanted), encoding="utf-8", newline="\n")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-w", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


BROKEN = (
    ("pro", "        if (pro) pro_try_strike_clear();\n", ""),
    ("pro good meanwhile", "pro && !g_pro_wd.armed_cleared && ", "pro && "),
    ("late60", "        if (late) late60_strike_clear();\n", ""),
    ("camvec", "        else if (cam) vstrike_clear(\"camvec\");\n", ""),
    ("camvec of before", "        if (cam && g_camvec_leftover) vstrike_write(\"camvec\", g_camvec_leftover);", "        if (cam && g_camvec_leftover) vstrike_clear(\"camvec\");"),
    ("beta", "        if (beta) { g_bx.run = 0; beta_exp_write(); }\n", ""),
    ("beta refused", "    if (beta) { g_bx.run = 1; beta_exp_write(); }\n", ""),
    ("memo", "        if (g_memo_retry && g_memo_busy_try >= 0", "        if (0 && g_memo_busy_try >= 0"),
    ("memo dearer each time", " next=\", 0u) / 2u);", " next=\", 0u));"),
    ("memo after an answer", " && g_memo_busy_try >= 0", ""),
    ("memo of a new refusal", " && !g_ladder_wrote_memo", ""),
    ("memo refused", "    if (memo[0] && g_memo_retry) {", "    if (0) {"),
    ("pad", "        if (pad > 0) { g_pad_tries = -1; pad_note(pad - 1); }\n", ""),
    ("pad refused", "    if (pad > 0) { pad_note(pad); g_pad_tries = pad; }\n", ""),
    ("rate", "        hz_try_clear();\n", ""),
    ("size", "    rm_wanted(on);\n", ""),
    ("frame limit", "        ua_restarts();", "        ;"),
)

# every file per title: what start_wanted.h takes back, and what is no mark of a start that is still running
TAKEN = {"rmode-%s.txt", "uncap-%s.txt", "pro_try-%s.strike", "pro_cls-%s.strike", "late60-%s.strike", "camvec-%s.strike", "betaexp-%s.ini", "classic-%s.auto", "pad-%s.txt", "search-%s.lost"}
OTHER = {"own60-%s", 
    "reserve-%s.flag",                                                                 # early_first: a learned size, nothing about a crash
    "safe-%s.boot", "dm_less-%s.try",                                                  # gone at frame 120, before there is a menu
    "memstrike-%s.ini", "adapt-%s.ini", "early-%s.strike", "crash-%s.txt", "crash-%s.prev.txt", "hz_died-%s",   # about crashes
    "fgok-%s", "flex120-%s", "safe-%s.state", "borrow-%s.lost", "netpool-%s.nopool", "netpool_scan-%s.refused", "ownpool-%s.low", "scanout-%s.early", "scanout-%s.lost", "scanout-%s.miss", "scanout-%s.seeded", "tailscan-%s.lost", "lowmem-%s.txt", "spare-%s.lost", "spare_swap-%s.lost",   # what was seen
    "config-%s.ini", "regdefer-%s", "ring_deny-%s", "rmsize-%s.txt", "rplace-%s.bin", "route-%s.bin", "state-%s.ini",      # settings, found places, a label, an old name
    "boot-%s.txt", "boot-%s.prev.txt", "mem-%s.txt", "netpool-%s.txt", "novec-%s.txt", "physhm-%s.txt", "rscale-%s.txt", "safe-%s.txt", "scan-%s.txt", "scan-%s.old.txt", "sysflex-%s.txt", "voutrace-%s.txt",   # logs
}


def main() -> int:
    rc, out = run("ok", WANTED)
    print(out.strip()[-1500:])
    assert rc == 0
    for name, a, b in BROKEN:
        assert WANTED.count(a) == 1, (name, WANTED.count(a))
        rc, out = run("broken", WANTED.replace(a, b))
        assert rc == 1, f"not caught: {name}"
    print(len(BROKEN), "broken copies")
    names = set()
    for f in sorted([*SRC.glob("*.h"), SRC / "main.c"]):
        names |= {n for n in re.findall(r'LOG_DIR "/([a-z0-9_]+-%s[a-z._]*)"', f.read_text(encoding="utf-8", errors="replace"))}
    assert not names - TAKEN - OTHER, ("a new file per title: does it say that a start has died? Then start_wanted.h has to take it back", names - TAKEN - OTHER)
    assert "%s-%s.strike" in MAIN and all(k.split("-")[0].split(".")[0] in WANTED for k in TAKEN), "the list in its head"
    mr = read("menu_restart.h")
    go = fn(mr, "static void mr_go(")
    assert go.index("    start_wanted(1);\n") < go.index("mr_rest(hz)") < go.index("sceSystemServiceLoadExec(") < go.index("    if (r >= 0) return;") < go.index("    start_wanted(0);\n")
    assert mr.count("start_wanted(") == 3 and MAIN.index('#include "menu_restart.h"') < MAIN.index('#include "pad_keep.h"') < MAIN.index('#include "start_wanted.h"')
    # there is no menu before frame 120, where the two marks of the first list line are gone
    ctx = fn(MAIN, "static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{")
    assert ctx.index("safe_marker(2);") < ctx.index("dml_frame120();") < ctx.index("&g_fg_decided, 1")
    assert "waiting || (g_fg_decided &&" in MAIN
    print("test_start_wanted: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
