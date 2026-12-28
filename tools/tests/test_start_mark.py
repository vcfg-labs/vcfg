#!/usr/bin/env python3
"""start_mark.h: a PS4 Pro start that ended before its good frames counts only with something to stand on.

In the players' reports 62 of 143 strikes ("PRO CLASSIC STRIKE": no generation in that game for the whole version) came behind a start that had
just been closed. The real reader, writer, crash branch and io thread note of main.c / debug_hooks.h on files in memory, with a console that can be
started again, a PS menu and an output rate: closed at 5 s, 40 s and after an hour, twice in a row and ten times; a crash; a console that stood still or lost
its power; one that is turned off in order; a crash that is not ours; the two answers missing. Broken copies fail."""
import pathlib
import re
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "start_mark"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


MAIN, HOOKS, MARK, PRODIAG = read("main.c"), read("debug_hooks.h"), read("start_mark.h"), read("prodiag.h")


def fn(s: str, head: str) -> str:
    i = s.index(head)
    line = s[i:s.index("\n", i)]
    return line + "\n" if line.endswith("}") else s[i:s.index("\n}\n", i) + 3]


def cut(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


PRE = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_DIR "/d"
#define VCFG_DEV_REMOTE 0
typedef struct { char path[96], data[256]; long n; int used; } F;
static F g_fs[8];
static struct { int f; long pos; } g_fd[8];
static int g_synced;                                   /* a power cut keeps only what was synced */
static F *find(const char *p) { for (int i = 0; i < 8; i++) if (g_fs[i].used && !strcmp(g_fs[i].path, p)) return &g_fs[i]; return 0; }
static int sceKernelOpen(const char *p, int fl, int mode)
{
    F *f = find(p);
    (void)mode;
    if (!f && !(fl & 0x200)) return -1;
    for (int i = 0; !f; i++) if (!g_fs[i].used) { f = &g_fs[i]; memset(f, 0, sizeof(*f)); f->used = 1; snprintf(f->path, 96, "%s", p); }
    if (fl & 0x400) { memset(f->data, 0, sizeof(f->data)); f->n = 0; }
    for (int i = 0; i < 8; i++) if (!g_fd[i].f) { g_fd[i].f = (int)(f - g_fs) + 1; g_fd[i].pos = 0; return i + 3; }
    return -1;
}
static long sceKernelRead(int fd, void *b, size_t n) { F *f = &g_fs[g_fd[fd - 3].f - 1]; long k = f->n - g_fd[fd - 3].pos; if (k > (long)n) k = (long)n; memcpy(b, f->data + g_fd[fd - 3].pos, (size_t)k); return k; }
static long sceKernelWrite(int fd, const void *b, size_t n) { F *f = &g_fs[g_fd[fd - 3].f - 1]; memcpy(f->data + g_fd[fd - 3].pos, b, n); g_fd[fd - 3].pos += (long)n; if (g_fd[fd - 3].pos > f->n) f->n = g_fd[fd - 3].pos; g_synced = 0; return (long)n; }
static long sceKernelLseek(int fd, long at, int how) { (void)how; return g_fd[fd - 3].pos = at; }
static int sceKernelFsync(int fd) { (void)fd; g_synced = 1; return 0; }
static int sceKernelClose(int fd) { g_fd[fd - 3].f = 0; return 0; }
static int sceKernelUnlink(const char *p) { F *f = find(p); if (f) f->used = 0; return f ? 0 : -1; }
static const char *text(const char *p) { F *f = find(p); return f ? f->data : ""; }

static char g_said[600];
static void STAGE(const char *f, ...) { va_list a; va_start(a, f); vsnprintf(g_said, sizeof(g_said), f, a); va_end(a); if (strlen(g_said) > 255) { printf("FAIL a line of %zu\n", strlen(g_said)); exit(1); } }
static const char *g_title_id = "CUSA00001";
static const char *volatile g_pro_strike_kind = "pro_try";
static volatile int g_pro_try_strike_armed, g_in_crash, g_out_hz = 60;
static int g_is_neo = 1, g_flips;
/* the console */
static unsigned g_run = 0x0a2b3c4du;                   /* this run of it */
static int g_menu, g_hidden, g_status_fails, g_rights_fail;
static int g_calls;
static unsigned g_hz_kern;
static unsigned start_run(void) { return g_hz_kern; }
static int32_t sceSystemServiceGetStatus(void *p) { uint8_t *b = p; g_calls++; if (g_status_fails) return -1; b[4] = (uint8_t)g_menu; b[5] = (uint8_t)g_hidden; return 0; }
"""

TEST = r"""
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: %s: ", __LINE__, #c); printf(__VA_ARGS__); printf("\n"); } } while (0)
static uint64_t g_now = 1000000;
static const char *mark(void) { char p[96]; pro_try_strike_path(p, sizeof(p)); return text(p); }
/* plugin_load and the arming of either kind; 1 = generation is off for the version */
static char g_why[64];
static int start(void)
{
    g_hz_kern = g_rights_fail ? 0u : g_run;
    g_pro_try_strike_armed = g_in_crash = g_menu = g_hidden = 0;
    if (pro_try_strike_read(g_why, sizeof(g_why))) return 1;
    CHECK(pro_try_strike_write("armed: classic did not reach the good-frame mark"), "armed");
    CHECK(!strncmp(mark(), "armed:", 6) && strstr(mark(), ", classic did not reach the good-frame mark\n"), "%s", mark());
    CHECK(g_synced, "on the disk before the step it guards");
    g_pro_try_strike_armed = 1;
    pro_front_note();                                  /* frame 120 */
    return 0;
}
static void run(double s) { for (uint64_t end = g_now + (uint64_t)(s * 1e6); g_now < end; g_now += 16667) pro_front_tick(g_now); }
static void close_it(double after) { run(after); g_menu = 1; run(1.4); }                                /* the PS button, Close Application: nothing of ours runs then */
static void good(void) { g_pro_try_strike_armed = 0; pro_try_strike_clear(); }
static void crash(int ours, int sig, uint32_t flips)   /* the part of the crash handler that is about the mark */
{
    g_in_crash = 1;
    PRO_END_KNOWN();
    if (ours) { char sb[64]; snprintf(sb, sizeof(sb), "crash sig=%d flips=%u\n", sig, flips); pro_strike_put(sb, strlen(sb)); }
    g_menu = 1; run(5);
}
static void again(void) { g_run += 0x1111u; }          /* the console is started again */
static void fresh(void) { memset(g_fs, 0, sizeof(g_fs)); g_pro_quiet = 0; g_out_hz = 60; g_status_fails = g_rights_fail = 0; }

static void cases(void)
{
    static const double at[] = { 5, 40, 3600 };
    for (int i = 0; i < 3; i++) {                      /* closed: says nothing, also ten times in a row, and also when the console was off since */
        for (int off = 0; off < 2; off++) {
            fresh();
            for (int k = 0; k < 10; k++) { CHECK(!start(), "closed at %.0f s, %d times, console off %d: %s", at[i], k, off, g_why); close_it(at[i]); if (off) again(); }
            CHECK(!start(), "%s", g_why); good();
        }
    }
    /* the game ends without the menu, the console goes on */
    fresh(); for (int k = 0; k < 5; k++) { CHECK(!start(), "%d ends", k); run(3); }
    /* the console is turned off by its menu while the game is in the background, or rests and goes on */
    fresh(); start(); run(8); g_hidden = 1; run(0.5); again(); CHECK(!start(), "turned off in order: %s", g_why);
    /* a crash: at once, whatever comes behind it */
    fresh(); start(); run(8); crash(1, 11, 900); CHECK(!strncmp(mark(), "crash s", 7), "%s", mark()); CHECK(start() && start(), "a crash"); CHECK(!strncmp(g_why, "crash", 5), "%s", g_why); again(); CHECK(start(), "still");
    /* a crash that is not ours (another plugin, the game out of memory): the handler wrote no strike, and the console being off later makes none of it */
    fresh(); start(); run(8); crash(0, 11, 900); again(); CHECK(!start(), "not ours: %s", mark());
    /* the console stood still, or was switched off, with the game in front: at once */
    fresh(); start(); run(8); CHECK(mark()[SM_FRONT_AT] == SM_IN_FRONT, "%s", mark()); again(); CHECK(start(), "stood still"); CHECK(!strcmp(g_why, "the console was started again in that start"), "%s", g_why);
    CHECK(!strcmp(mark(), "the console was started again in that start\n") && g_synced, "%s", mark());
    CHECK(start() && !strcmp(g_why, "the console was started again in that start"), "it stays, in the same run too: %s", g_why); again(); CHECK(start(), "it stays");
    /* ... already at the first generated frame, before the io thread has looked */
    fresh(); start(); again(); CHECK(start(), "at the first frame");
    /* ... after the menu had been open for a while */
    fresh(); start(); run(8); g_menu = 1; run(3); CHECK(mark()[SM_FRONT_AT] == SM_LEFT && g_synced, "%s", mark()); g_menu = 0; run(3); CHECK(mark()[SM_FRONT_AT] == SM_IN_FRONT, "%s", mark()); again(); CHECK(start(), "back in the game, then still");
    /* told once: a closed start is not looked at again when the console has been off later */
    fresh(); start(); run(3); { char p[96]; pro_try_strike_path(p, sizeof(p)); CHECK(!pro_try_strike_read(g_why, sizeof(g_why)) && !find(p), "taken away"); again(); g_hz_kern = g_run; CHECK(!pro_try_strike_read(g_why, sizeof(g_why)), "%s", g_why); }
    /* the console does not tell: the second time in a row counts, as before; a menu that was seen still clears it */
    for (int miss = 0; miss < 3; miss++) {
        fresh(); if (miss == 0) g_rights_fail = 1; else if (miss == 1) g_status_fails = 1; else g_out_hz = 120;
        CHECK(!start(), "1"); run(5); again(); CHECK(!start() && strstr(mark(), " missed 1,"), "%d: one is forgiven: %s", miss, mark()); run(5); again(); CHECK(start() && !strcmp(g_why, "two starts in a row ended early"), "%d: %s", miss, g_why);
        CHECK(start(), "it stays");
        fresh(); if (miss == 0) g_rights_fail = 1; else if (miss == 1) g_status_fails = 1; else g_out_hz = 120;
        CHECK(!start(), "1"); run(5); again(); CHECK(!start(), "2"); good(); CHECK(!start() && strstr(mark(), " missed 0,"), "good frames in between"); run(5); again(); CHECK(!start(), "from zero");
    }
    fresh(); g_rights_fail = 1; for (int k = 0; k < 4; k++) { CHECK(!start(), "the menu is enough: %d", k); close_it(5); again(); }
    fresh(); g_out_hz = 120; for (int k = 0; k < 4; k++) { CHECK(!start(), "120 Hz, the console went on: %d", k); run(5); }
    /* words of versions before: no proof, taken away once; a verdict with one stays */
    static const char *const old[] = { "armed again: classic did not reach the good-frame mark\n", "armed\n", "black_allzero\n" };
    for (int i = 0; i < 3; i++) { fresh(); pro_strike_put(old[i], strlen(old[i])); CHECK(!start(), "%s", old[i]); }
    static const char *const real[] = { "black_frame\n", "gpu_timeout\n", "crash sig=11 flips=300\n", "strike\n" };
    for (int i = 0; i < 4; i++) { fresh(); pro_strike_put(real[i], strlen(real[i])); CHECK(start() && start(), "%s", real[i]); }
    fresh(); { static const char o[] = "armed: classic did not reach the good-frame mark\n"; pro_strike_put(o, sizeof(o) - 1); CHECK(!start() && strstr(mark(), " missed 1,"), "one of a version before is one that nobody can explain: %s", mark()); }
    /* the watchdog's word, or good frames, while the io thread is on its way with its note: no mark comes back, and the word stays one */
    fresh(); start(); good(); pro_front_put(SM_LEFT); { char p[96]; pro_try_strike_path(p, sizeof(p)); CHECK(!find(p), "a mark came back"); }
    fresh(); start(); pro_strike_put("black_frame\n", 12); pro_front_put(SM_LEFT); CHECK(start(), "%s", mark());
    /* a base PS4, or no mark: not one call */
    fresh(); start(); good(); g_calls = 0; run(5); CHECK(!g_calls, "%d", g_calls); g_pro_try_strike_armed = 1; g_is_neo = 0; run(5); CHECK(!g_calls, "%d", g_calls); g_is_neo = 1;
    run(5); CHECK(g_calls >= 18 && g_calls <= 22, "four times a second: %d", g_calls);
}
int main(void)
{
    for (int k = 0; k < 2; k++) { g_pro_strike_kind = k ? "pro_cls" : "pro_try"; cases(); }
    /* the two kinds do not share the one that is forgiven */
    fresh(); g_rights_fail = 1; g_pro_strike_kind = "pro_try"; start(); run(5); start(); g_pro_strike_kind = "pro_cls"; CHECK(!start() && strstr(mark(), " missed 0,"), "%s", mark());
    puts(bad ? "FAILED" : "ok");
    return bad != 0;
}
"""


def real(mark: str, main: str) -> str:
    body = "".join(fn(main, h) for h in ("static void pro_try_strike_path(", "static int pro_quiet_bit("))
    body = "static int g_pro_quiet = 0;\n" + body + cut(main, "static volatile char g_pro_front", "\n") + "\n"
    body += "".join(fn(main, h) for h in ("static int pro_strike_put(", "static int pro_try_strike_read(", "static int pro_try_strike_write(", "static void pro_front_put(char f)\n{",
                                          "static void pro_try_strike_clear(", "static char start_front(", "static void pro_front_note(", "static void pro_front_tick("))
    body += cut(main, "#define PRO_END_KNOWN()", "\n") + "\n"
    return PRE + mark.replace("#pragma once\n", "") + body + TEST


def run(name: str, mark: str, main: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(real(mark, main), encoding="utf-8", newline="\n")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-w", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


BROKEN = (   # which file, what, instead
    ("the run is not looked at", 0, "|| (was && was == run)) return SM_CLOSED;", ") return SM_CLOSED;"),
    ("the menu is not looked at", 0, "b[SM_FRONT_AT] == SM_LEFT || ", ""),
    ("an unknown run is another one", 0, "return was && run && ", "return "),
    ("in front is not asked for", 0, " && b[SM_FRONT_AT] == SM_IN_FRONT ? SM_STOOD", " ? SM_STOOD"),
    ("old words count", 0, "return !strncmp(b, \"armed\", 5) || ", "return "),
    ("dark screens of before count", 0, " || !strncmp(b, \"black_allzero\", 13)", ""),
    ("not taken away", 1, "        sceKernelUnlink(p);\n        return 0;\n    }\n    if (j == SM_OPEN", "        return 0;\n    }\n    if (j == SM_OPEN"),
    ("never the second time", 1, "if (j == SM_OPEN && !missed) {", "if (j == SM_OPEN) {"),
    ("the verdict is not written", 1, "        pro_strike_put(v, (size_t)k);\n", ""),
    ("the count is not kept", 1, "start_run(), g_pro_quiet & pro_quiet_bit(), why + 7)", "start_run(), 0, why + 7)"),
    ("not synced", 1, "    sceKernelFsync(fd);   // what it is about can end", "    // what it is about can end"),
    ("the note makes a file", 1, "sceKernelOpen(p, 1 /*O_WRONLY*/, 0)", "sceKernelOpen(p, 0x201, 0)"),
    ("120 Hz is trusted", 1, "    if (__atomic_load_n(&g_out_hz, __ATOMIC_ACQUIRE) >= 100) return SM_NOT_KNOWN;\n", ""),
    ("only the overlay", 1, "st.s.overlaid || st.s.background", "st.s.overlaid"),
    ("the crash is not told", 1, "pro_front_put(SM_LEFT); } while (0)", "(void)0; } while (0)"),
)


def main() -> int:
    rc, out = run("ok", MARK, MAIN)
    print(out.strip()[-2500:])
    assert rc == 0
    for name, where, a, b in BROKEN:
        src = [MARK, MAIN]
        assert src[where].count(a) == 1, (name, src[where].count(a))
        src[where] = src[where].replace(a, b)
        rc, out = run("broken", *src)
        assert rc == 1, f"not caught: {name}"
    print(len(BROKEN), "broken copies")
    # where the parts run: the number of this run in plugin_load, before the strikes are read and before the game starts; the front before the first generated
    # frame and then in the io thread; the crash handler says that the end is known before its branches decide whose fault it is
    pl = MAIN[MAIN.index("s32 attr_public __attribute__((force_align_arg_pointer)) plugin_load("):]
    assert "start_run()" in pl and pl.index("check_title_version_upgrade();") < pl.index("int struck = pro_try_strike_read(")
    sr = fn(MAIN, "static unsigned start_run(void)\n{")
    assert sr.index("asked = 1;") < sr.index("hz_priv_enter(&jb, 0)") < sr.index("hz_priv_leave(&jb, had)") and "!asked" in sr
    f120 = fn(MAIN, "static void prodiag_log_frame120(uint32_t handle)\n{")
    assert f120.index("if (g_is_neo <= 0) return;") < f120.index("pro_front_note();")
    io = fn(MAIN, "static void *io_thread(void *arg)\n{")
    assert io.count("pro_front_tick(sceKernelGetProcessTime());") == 1
    assert HOOKS.index("    PRO_END_KNOWN();") < HOOKS.index("int is_tp_fault = ") < HOOKS.index('"crash sig=%d flips=%u\\n", sig, g_flips);')
    # every guard text has the form the launcher reads as "tried again by itself"
    armed = re.findall(r'pro_try_strike_write\("(armed[^"]*)"\)', MAIN + read("start_wanted.h"))
    assert len(armed) == 5 and all(a.startswith("armed: ") for a in armed), armed
    # a version of before cannot have left a strike anyway: a new one takes both files away
    up = fn(MAIN, "static void check_title_version_upgrade(void)\n{")
    assert up.index("strcmp(buf, VCFG_TRACE_VERSION) == 0) return;") < up.index("/pro_try-%s.strike") < up.index("/pro_cls-%s.strike")
    # the watchdog has no word any more for a picture that is dark because the game's is
    assert "allzero" not in PRODIAG.replace("black_allzero: a long dark", "")
    print("test_start_mark: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
