#!/usr/bin/env python3
"""Native host test harness for VCFG launcher (settings, plugins.ini, uninstall; 05 CHECK-UP: test_checkup.py).

Compiles the file/config/check-up/install/uninstall logic from launcher/src/main.c
into a native shared library using the configured LLVM clang toolchain, redirecting
console paths (/data/..., /app0/...) into an isolated temporary directory per test.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from test_other_fg import OTHER_FG_PRX

ROOT = Path(__file__).resolve().parents[2]
MAIN_C = ROOT / "launcher" / "src" / "main.c"
APP_C = ROOT / "launcher" / "src" / "app.c"
APP_H = ROOT / "launcher" / "src" / "app.h"
UI_H = ROOT / "launcher" / "src" / "ui.h"
CONFIG_JSON = ROOT / "config.json"
FALLBACK_TOOLCHAINS = Path(os.environ.get("VCFG_TOOLCHAINS", "/no-toolchains.json"))

# Constants from launcher/src/app.h
ENGINE_NEW = 0
ENGINE_CLASSIC = 1
ENGINE_CLASSIC_BB = 2
ENGINE_CLASSIC_ALT = 3

SEL_AUTO = 0
SEL_CLASSIC = 1
BUF_AUTO = 0
BUF_2BUF = 1
BUF_STD = 2

TAB_GAMES = 0
TAB_DEFAULTS = 1
TAB_OVERLAY = 2
TAB_INSTALL = 3
TAB_CHECK = 4
TAB_BETA = 5
TAB_COUNT = 6

ACT_NONE = 0
ACT_SAVE_EXIT = 1
ACT_INSTALL = 2
ACT_REMOVE = 3
ACT_SAVE = 4
ACT_DEBUG = 5
ACT_REPORT = 6
ACT_CLEAN = 7
ACT_SUGGEST = 8
ACT_LAUNCH = 9
ACT_CLEAN_LOOK = 10
ACT_TELEMETRY_TOGGLE = 11
ACT_BETA_SEND = 12

CUS_NONE, CUS_FG, CUS_PERF, CUS_SCALE, CUS_HZ, CUS_UNLOCK = range(6)


class Settings(ctypes.Structure):
    _fields_ = [
        ("fg", ctypes.c_int),
        ("preset", ctypes.c_int),
        ("sharp", ctypes.c_int),
        ("enhance", ctypes.c_int),
        ("overlay", ctypes.c_int),
        ("b30", ctypes.c_int),
        ("shq", ctypes.c_int),
        ("fg_ver", ctypes.c_int),
        ("target_hz", ctypes.c_int),
        ("fg_mult", ctypes.c_int),
    ]


class DevCfg(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ("fps_lock", "safe_state", "has_crash", "dv_state")]


class LastRun(ctypes.Structure):   # launcher/src/checkup.h
    _fields_ = [("have", ctypes.c_int), ("boot", ctypes.c_uint)] + [(n, ctypes.c_int) for n in (
        "fg", "next", "canvas", "fill", "mode", "ran", "hz", "mult", "pct", "all", "tier", "w", "h", "hdr", "lock", "ups", "unlock", "mem", "play", "secs", "pro",
        "own", "shown", "gpu", "room", "lat")] + [("version", ctypes.c_char * 24), ("why", ctypes.c_char * 12), ("rung", ctypes.c_char * 8), ("vec", ctypes.c_char * 12),
                                                  ("ups_got", ctypes.c_char * 10), ("unlock_got", ctypes.c_char * 10)]


class CuIn(ctypes.Structure):
    _fields_ = [("last", LastRun)] + [(n, ctypes.c_int) for n in ("off", "testing", "fg", "fg_ver", "hz", "ups", "unlock", "lock", "classic", "old_engine", "newer", "crash", "crash_s", "crash_fg",
                                                                  "crash_other")] + [("crash_mod", ctypes.c_char * 40), ("ok120", ctypes.c_int), ("ups_no", ctypes.c_int),
                                                                                     ("unlock_seen", ctypes.c_int), ("paused", ctypes.c_uint), ("srv_off", ctypes.c_int)]


class CuOut(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_int), ("sug", ctypes.c_int), ("say", ctypes.c_char * 128), ("small", ctypes.c_char * 176), ("note", ctypes.c_char * 128)]


class CheckUp(ctypes.Structure):
    _fields_ = [("in_", CuIn), ("out", CuOut), ("done", ctypes.c_int), ("was", ctypes.c_int), ("was_off", ctypes.c_int)]


class CleanRow(ctypes.Structure):
    _fields_ = [("id", ctypes.c_char * 12), ("gone", ctypes.c_int), ("files", ctypes.c_int), ("kb", ctypes.c_uint32)]


class GameOpt(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ("rscale", "uncap", "ups", "hud", "gv", "force")] + [("changed", ctypes.c_uint)]


class Game(ctypes.Structure):
    _fields_ = [
        ("id", ctypes.c_char * 12),
        ("title", ctypes.c_char * 64),
        ("version", ctypes.c_char * 16),
        ("engine", ctypes.c_int),
        ("def_buf", ctypes.c_int),
        ("installed", ctypes.c_int),
        ("testing", ctypes.c_int),
        ("experimental", ctypes.c_int),
        ("eng_sel", ctypes.c_int),
        ("icon", ctypes.c_void_p),
        ("iw", ctypes.c_int),
        ("ih", ctypes.c_int),
        ("s", Settings),
        ("dev", DevCfg),
        ("opt", GameOpt),
        ("menu_off", ctypes.c_int),
        ("fgp_sel", ctypes.c_int),
        ("cu", CheckUp),
    ]


class App(ctypes.Structure):
    _fields_ = [
        ("games", Game * 1024),
        ("ngames", ctypes.c_int),
        ("tab", ctypes.c_int),
        ("sel", ctypes.c_int),
        ("detail", ctypes.c_int),
        ("row", ctypes.c_int),
        ("defaults", Settings),
        ("overlay_pos", ctypes.c_int),
        ("overlay_detail", ctypes.c_int),
        ("overlay_opacity", ctypes.c_int),
        ("overlay_only", ctypes.c_int),
        ("post_only", ctypes.c_int),
        ("menu_combo", ctypes.c_uint32),
        ("rec", ctypes.c_int),
        ("rec_prev", ctypes.c_uint32),
        ("rec_peak", ctypes.c_uint32),
        ("rec_msg", ctypes.c_char * 64),
        ("plugin_state", ctypes.c_int),
        ("debug_log", ctypes.c_int),
        ("net_telemetry", ctypes.c_int),
        ("telemetry_host", ctypes.c_char * 64),
        ("telemetry_port", ctypes.c_int),
        ("dark_theme", ctypes.c_int),
        ("version", ctypes.c_char * 16),
        ("status", ctypes.c_char * 128),
        ("log", (ctypes.c_char * 96) * 6),
        ("nlog", ctypes.c_int),
        ("dirty", ctypes.c_int),
        ("clean_armed", ctypes.c_int),
        ("turned_off", ctypes.c_int),
        ("beta_state", ctypes.c_int),
        ("beta_msg", ctypes.c_char * 96),
        ("f", ctypes.c_void_p),
        ("lang", ctypes.c_int),
        ("update_never_check", ctypes.c_int),
        ("upd_prompt", ctypes.c_int),
        ("upd_busy", ctypes.c_int),
        ("upd_pct", ctypes.c_int),
        ("upd_cur_ver", ctypes.c_char * 32),
        ("upd_new_ver", ctypes.c_char * 32),
        ("upd_size_kb", ctypes.c_uint32),
        ("upd_changelog_en", ctypes.c_char * 160),
        ("upd_changelog_ru", ctypes.c_char * 160),
        ("upd_msg", ctypes.c_char * 128),
        ("update_host", ctypes.c_char * 64),
        ("update_port", ctypes.c_int),
        ("update_path", ctypes.c_char * 64),
        ("upd_can_rollback", ctypes.c_int),
        ("upd_prev_ver", ctypes.c_char * 32),
        ("pro_try", ctypes.c_int),
        ("fg_path", ctypes.c_int),
        ("opacity_dirty", ctypes.c_int),
        ("notify", ctypes.c_int),
        ("old_recipes", ctypes.c_int),
        ("inst", (ctypes.c_char * 120) * 4),
        ("ninst", ctypes.c_int),
        ("inst_bad", ctypes.c_int),
        ("clean_open", ctypes.c_int),
        ("clean_state", ctypes.c_int),
        ("clean_top", ctypes.c_int),
        ("clean", CleanRow * 256),
        ("nclean", ctypes.c_int),
        ("clean_files", ctypes.c_int),
        ("clean_kb", ctypes.c_uint32),
        ("clean_msg", ctypes.c_char * 96),
        ("console_id", ctypes.c_char * 12),
        ("bin_off", ctypes.c_int),
    ]


def _find_clang() -> str:
    for cfg_path in (CONFIG_JSON, FALLBACK_TOOLCHAINS):
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            llvm_bin = cfg.get("llvm_bin")
            if llvm_bin:
                for name in ("clang.exe", "clang"):
                    cand = Path(llvm_bin) / name
                    if cand.exists():
                        return str(cand)
    found = shutil.which("clang")
    if not found:
        raise RuntimeError("clang not found")
    return found


def _extract_launcher_core_c() -> str:
    src = MAIN_C.read_text(encoding="utf-8")
    start_marker = "#define W 1920"
    end_marker = "// ---- debug log switch and bug report ----"
    s_idx = src.find(start_marker)
    e_idx = src.find(end_marker)
    if s_idx < 0 or e_idx < 0 or e_idx <= s_idx:
        raise RuntimeError("Failed to slice launcher/src/main.c markers")
    core_slice = src[s_idx:e_idx]

    sum_start = src.find("typedef struct { char *b; size_t n, cap; } Buf;", e_idx)
    sum_end = src.find("// Every trace-<TITLE>[.prev].txt", sum_start)
    if sum_start < 0 or sum_end < 0:
        raise RuntimeError("Failed to slice summarize block from launcher/src/main.c")
    summarize_slice = src[sum_start:sum_end]

    toggle_start = src.index("static void do_debug_toggle(App *a)")
    toggle_slice = src[toggle_start:src.index("\n}\n", toggle_start) + 3]
    traces_slice = src[sum_end:src.index("static uint32_t fnv1a_buf(", sum_end)]
    rep_start = src.index("// The text of a bug report.", sum_end)
    report_slice = src[rep_start:src.index("static void present(const uint32_t *px);", rep_start)]

    net_start = src.find("// ---- resilient HTTP uploader ----", e_idx)
    net_end = src.find("// ---- end resilient HTTP uploader ----", net_start)
    if net_start < 0 or net_end < 0:
        raise RuntimeError("Failed to slice resilient HTTP uploader block from launcher/src/main.c")
    net_slice = src[net_start:net_end]

    beta_start = src.find("// ---- BETA: one-button PKZIP packer", e_idx)
    beta_end = src.find("// ---- video ----", beta_start)
    if beta_start < 0 or beta_end < 0:
        raise RuntimeError("Failed to slice BETA zip packer block from launcher/src/main.c")
    beta_slice = src[beta_start:beta_end]

    startup_start = src.find("    load_settings(a);\n    a->debug_log = file_exists(")
    startup_end = src.find("    check_auto_send_crashes(a);", startup_start)
    if startup_start < 0 or startup_end < 0:
        raise RuntimeError("Failed to slice startup block from launcher/src/main.c")
    startup_slice = src[startup_start:startup_end]

    act_start = src.find("            if (act == ACT_INSTALL)")
    act_end = src.find("            else if (act == ACT_LAUNCH)", act_start)
    if act_start < 0 or act_end < 0:
        raise RuntimeError("Failed to slice act dispatch block from launcher/src/main.c")
    act_slice = src[act_start:act_end]

    app_c_src = (
        APP_C.read_text(encoding="utf-8")
        .replace('#include "app.h"', "")
        .replace('#include "../../overlay/menu_combo.h"', "")
        .replace('#include "../../overlay/season.h"', "")   # without it: the app without the New Year theme
    )
    return f"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <stdarg.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#ifdef _WIN32
#include <direct.h>
#include <io.h>
typedef ptrdiff_t ssize_t;
#define harness_mkdir(p) _mkdir(p)
static struct tm *gmtime_r(const time_t *t, struct tm *out)
{{
    gmtime_s(out, t);
    return out;
}}
struct dirent {{ char d_name[260]; }};
typedef struct {{ intptr_t h; struct _finddata_t fd; int first; struct dirent ent; }} DIR;
static DIR *win_opendir(const char *path)
{{
    char pat[1024];
    snprintf(pat, sizeof(pat), "%s/*", path);
    DIR *d = (DIR *)calloc(1, sizeof(DIR));
    if (!d) return NULL;
    d->h = _findfirst(pat, &d->fd);
    if (d->h == -1) {{ free(d); return NULL; }}
    d->first = 1;
    return d;
}}
static struct dirent *readdir(DIR *d)
{{
    if (!d) return NULL;
    if (d->first) d->first = 0;
    else if (_findnext(d->h, &d->fd) != 0) return NULL;
    snprintf(d->ent.d_name, sizeof(d->ent.d_name), "%s", d->fd.name);
    return &d->ent;
}}
static int closedir(DIR *d)
{{
    if (!d) return -1;
    _findclose(d->h);
    free(d);
    return 0;
}}
#define host_raw_opendir win_opendir
#define host_raw_rmdir   _rmdir
#define open  _open
#define read  _read
#define close _close
#define strdup _strdup
#define HARNESS_EXPORT __declspec(dllexport)
#else
#include <dirent.h>
#include <unistd.h>
#define harness_mkdir(p) mkdir((p), 0777)
#define host_raw_opendir opendir
#define host_raw_rmdir   rmdir
#define HARNESS_EXPORT
#endif

#include "{APP_H.as_posix()}"
#include "{(ROOT / 'overlay' / 'menu_combo.h').as_posix()}"
#include "{(ROOT / 'overlay' / 'title_families.h').as_posix()}"
#include "{(ROOT / 'overlay' / 'other_fg.h').as_posix()}"
#include "{(ROOT / 'launcher' / 'src' / 'icon_fit.h').as_posix()}"

static char g_drawn_texts[65536];
static size_t g_drawn_len;

int text_width(Face *f, const char *s, int tracking)
{{
    (void)f; (void)tracking;
    return s ? (int)strlen(s) * 8 : 0;
}}

int draw_text(Canvas *c, Face *f, int x, int baseline, const char *s, uint32_t color, int tracking)
{{
    (void)c; (void)f; (void)x; (void)baseline; (void)color; (void)tracking;
    if (!s || !*s) return 0;
    size_t l = strlen(s);
    if (g_drawn_len + l + 2 < sizeof(g_drawn_texts)) {{
        memcpy(g_drawn_texts + g_drawn_len, s, l);
        g_drawn_len += l;
        g_drawn_texts[g_drawn_len++] = '\\n';
        g_drawn_texts[g_drawn_len] = 0;
    }}
    return (int)l * 8;
}}

void fill_rect(Canvas *c, int x, int y, int w, int h, uint32_t color) {{ (void)c; (void)x; (void)y; (void)w; (void)h; (void)color; }}
void fill_round(Canvas *c, int x, int y, int w, int h, int r, uint32_t color) {{ (void)c; (void)x; (void)y; (void)w; (void)h; (void)r; (void)color; }}
void stroke_rect(Canvas *c, int x, int y, int w, int h, int t, uint32_t color) {{ (void)c; (void)x; (void)y; (void)w; (void)h; (void)t; (void)color; }}
void dashed_rect(Canvas *c, int x, int y, int w, int h, int t, int dash, uint32_t color) {{ (void)c; (void)x; (void)y; (void)w; (void)h; (void)t; (void)dash; (void)color; }}
void hatch(Canvas *c, int x, int y, int w, int h, int r, uint32_t a, uint32_t b, int period) {{ (void)c; (void)x; (void)y; (void)w; (void)h; (void)r; (void)a; (void)b; (void)period; }}
void blit_scaled(Canvas *c, const uint8_t *rgba, int sw, int sh, int x, int y, int w, int h, int r) {{ (void)c; (void)rgba; (void)sw; (void)sh; (void)x; (void)y; (void)w; (void)h; (void)r; }}
void draw_button(Canvas *c, int kind, int x, int cy, int size, uint32_t color) {{ (void)c; (void)kind; (void)x; (void)cy; (void)size; (void)color; }}

{app_c_src}

static char g_test_root[512];
static char g_outside_removed[512];

static const char *test_map_path(const char *path, char *buf, size_t cap)
{{
    if (!path) return NULL;
    if (g_test_root[0] && path[0] == '/') {{
        snprintf(buf, cap, "%s%s", g_test_root, path);
        return buf;
    }}
    return path;
}}

static void test_mkdir_p(const char *path)
{{
    char tmp[1024];
    snprintf(tmp, sizeof(tmp), "%s", path);
    for (char *p = tmp + 1; *p; p++) {{
        if (*p == '/' || *p == '\\\\') {{
            char ch = *p;
            *p = 0;
            harness_mkdir(tmp);
            *p = ch;
        }}
    }}
    harness_mkdir(tmp);
}}

static FILE *test_fopen(const char *path, const char *mode)
{{
    char buf[1024];
    const char *mpath = test_map_path(path, buf, sizeof(buf));
    if (mode && (strchr(mode, 'w') || strchr(mode, 'a'))) {{
        char dir[1024];
        snprintf(dir, sizeof(dir), "%s", mpath);
        char *slash = strrchr(dir, '/');
        if (slash && slash != dir) {{
            *slash = 0;
            test_mkdir_p(dir);
        }}
    }}
    return fopen(mpath, mode);
}}

static const char *test_stat_path(const char *path)
{{
    static char buf[1024];
    return test_map_path(path, buf, sizeof(buf));
}}
#define HOST_STAT_PATH(p) test_stat_path(p)
#include "{(ROOT / 'tools' / 'tests' / 'host_ps4_stat.h').as_posix()}"
// path_state (is a file there, or proven absent) must look at the sandbox too. The fields read as on the console through the toolchain's struct:
// no time, blocks for the size. Code that takes them from here fails its test (file_stat is the way).
static int test_stat(const char *path, struct stat *sb)
{{
    int rc = stat(test_stat_path(path), sb);
    if (rc == 0) {{ sb->st_mtime = 0; sb->st_size = (sb->st_size + 511) / 512; }}
    return rc;
}}

static int test_remove(const char *path)
{{
    if (path && strncmp(path, "/data/", 6) != 0 && strncmp(path, "/app0/", 6) != 0) {{
        snprintf(g_outside_removed, sizeof(g_outside_removed), "%s", path);
    }}
    char buf[1024];
    return remove(test_map_path(path, buf, sizeof(buf)));
}}

static int test_rmdir(const char *path)
{{
    if (path && strncmp(path, "/data/", 6) != 0 && strncmp(path, "/app0/", 6) != 0) {{
        snprintf(g_outside_removed, sizeof(g_outside_removed), "%s", path);
    }}
    char buf[1024];
    return host_raw_rmdir(test_map_path(path, buf, sizeof(buf)));
}}

static int test_rename(const char *oldp, const char *newp)
{{
    char b1[1024], b2[1024];
    const char *m1 = test_map_path(oldp, b1, sizeof(b1));
    const char *m2 = test_map_path(newp, b2, sizeof(b2));
#ifdef _WIN32
    remove(m2);
#endif
    return rename(m1, m2);
}}

static DIR *test_opendir(const char *path)
{{
    char buf[1024];
    return host_raw_opendir(test_map_path(path, buf, sizeof(buf)));
}}

static int sceKernelMkdir(const char *path, int mode)
{{
    (void)mode;
    char buf[1024];
    test_mkdir_p(test_map_path(path, buf, sizeof(buf)));
    return 0;
}}

static unsigned char *stbi_load(const char *p, int *w, int *h, int *ch, int req)
{{
    (void)ch; (void)req;   // any file is a 512x512 picture
    FILE *f = test_fopen(p, "rb");
    if (!f) return NULL;
    fclose(f);
    *w = *h = 512;
    return calloc(512 * 512, 4);
}}

typedef struct {{
    size_t Size;
    char VersionString[32];
}} OrbisKernelSwVersion;

static int sceKernelGetSystemSwVersion(OrbisKernelSwVersion *sw)
{{
    if (!sw) return -1;
    snprintf(sw->VersionString, sizeof(sw->VersionString), "11.00");
    return 0;
}}

#define VCFG_NET_SYS_OVERRIDES 1
static struct {{
    uint64_t now_ms;
    size_t max_send_chunk;
    int eagain_every;
    int eintr_every;
    int stall_after_calls;
    int wait_advance_ms;
    size_t recv_chunk;
    char resp[512];
    size_t resp_len;
    size_t resp_off;
    int send_calls;
    int recv_calls;
    int nonblock_set;
    uint8_t *tx_buf;
    size_t tx_len;
    size_t tx_cap;
}} g_mnet;

static uint64_t net_now_ms(void) {{ return g_mnet.now_ms; }}
static int net_socket_tcp(void) {{ return 42; }}
static void net_close_sock(int s) {{ (void)s; }}
static void net_set_nonblock(int s, int nb) {{ (void)s; g_mnet.nonblock_set = nb; }}
static int net_connect_ipv4(int s, const char *host, int port) {{ (void)s; (void)host; (void)port; return 1; }}
static int net_finish_connect(int s) {{ (void)s; return 0; }}
static int net_wait_io(int s, int for_write, int wait_ms)
{{
    (void)s; (void)for_write;
    int adv = g_mnet.wait_advance_ms > 0 ? g_mnet.wait_advance_ms : wait_ms;
    if (adv > wait_ms) adv = wait_ms;
    if (adv < 1) adv = 1;
    g_mnet.now_ms += (uint64_t)adv;
    if (g_mnet.stall_after_calls > 0 && g_mnet.send_calls >= g_mnet.stall_after_calls) return 0;
    return 1;
}}
static ssize_t net_send_once(int s, const void *buf, size_t len, int *out_retry)
{{
    (void)s;
    g_mnet.send_calls++;
    if (g_mnet.stall_after_calls > 0 && g_mnet.send_calls >= g_mnet.stall_after_calls) {{
        if (out_retry) *out_retry = 1;
        return -1;
    }}
    if (g_mnet.eintr_every > 0 && (g_mnet.send_calls % g_mnet.eintr_every) == 0) {{
        g_mnet.now_ms += 1;
        if (out_retry) *out_retry = 2;
        return -1;
    }}
    if (g_mnet.eagain_every > 0 && (g_mnet.send_calls % g_mnet.eagain_every) == 0) {{
        if (out_retry) *out_retry = 1;
        return -1;
    }}
    if (out_retry) *out_retry = 0;
    size_t nw = (g_mnet.max_send_chunk > 0 && len > g_mnet.max_send_chunk) ? g_mnet.max_send_chunk : len;
    if (g_mnet.tx_len + nw > g_mnet.tx_cap) {{
        size_t nc = g_mnet.tx_cap ? g_mnet.tx_cap * 2 : (64u << 10);
        while (nc < g_mnet.tx_len + nw) nc *= 2;
        uint8_t *nb = (uint8_t *)realloc(g_mnet.tx_buf, nc);
        if (!nb) return -1;
        g_mnet.tx_buf = nb;
        g_mnet.tx_cap = nc;
    }}
    memcpy(g_mnet.tx_buf + g_mnet.tx_len, buf, nw);
    g_mnet.tx_len += nw;
    return (ssize_t)nw;
}}
static ssize_t net_recv_once(int s, void *buf, size_t len, int *out_retry)
{{
    (void)s;
    g_mnet.recv_calls++;
    if (g_mnet.eagain_every > 0 && (g_mnet.recv_calls % 2) == 1) {{
        if (out_retry) *out_retry = 1;
        return -1;
    }}
    if (out_retry) *out_retry = 0;
    if (g_mnet.resp_off >= g_mnet.resp_len) return 0;
    size_t rem = g_mnet.resp_len - g_mnet.resp_off;
    size_t nr = rem < len ? rem : len;
    if (g_mnet.recv_chunk > 0 && nr > g_mnet.recv_chunk) nr = g_mnet.recv_chunk;
    memcpy(buf, g_mnet.resp + g_mnet.resp_off, nr);
    g_mnet.resp_off += nr;
    return (ssize_t)nr;
}}

static Fonts g_test_fonts;
static App *g_present_app;
static char g_prog_log[65536];
static size_t g_prog_len;

static void present(const uint32_t *px)
{{
    (void)px;
    if (!g_present_app) return;
    char line[320];
    int n = snprintf(line, sizeof(line), "%s | %s\\n", g_present_app->beta_msg, g_present_app->status);
    if (n > 0 && g_prog_len + (size_t)n + 1 < sizeof(g_prog_log)) {{
        memcpy(g_prog_log + g_prog_len, line, (size_t)n);
        g_prog_len += (size_t)n;
        g_prog_log[g_prog_len] = 0;
    }}
}}

#define fopen test_fopen
#define stat(path, sb) test_stat(path, sb)
#define remove test_remove
#define rmdir test_rmdir
#define rename test_rename
#define opendir test_opendir

#define VCFG_VER {(ROOT / 'VERSION').read_text(encoding='utf-8').strip()}
static uint32_t fnv1a_buf(const void *data, size_t len)
{{
    const uint8_t *p = (const uint8_t *)data;
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < len; i++) h = (h ^ p[i]) * 16777619u;
    return h ? h : 1u;
}}

{core_slice}

{net_slice}

{summarize_slice}

{beta_slice}

static char g_sum_buf[4096];
HARNESS_EXPORT const char *harness_summarize(const char *id, const char *which, const char *t)
{{
    g_sum_buf[0] = 0;
    Buf r = {{ g_sum_buf, 0, sizeof(g_sum_buf) }};
    summarize(&r, id, which, t);
    return g_sum_buf;
}}

HARNESS_EXPORT int harness_build_beta_zip(const char *cid, const char *out_zip_path, int *out_diag, char *csv_out, size_t csv_cap, char *name_out, size_t name_cap)
{{
    ZipPkg zp;
    int rc = build_beta_zip(CFGDIR, cid, "11.00", &zp, out_diag, csv_out, csv_cap, name_out, name_cap);
    if (rc != 0) return rc;
    int wrc = write_all(out_zip_path, zp.buf, zp.len);
    free(zp.buf);
    return wrc ? -99 : 0;
}}

HARNESS_EXPORT void harness_sync_bb_kit(App *a) {{ sync_bb_kit(a); }}

{toggle_slice}
static void do_telemetry_toggle(App *a) {{ (void)a; }}
struct jailbreak_backup {{ int x; }};
static int sys_sdk_jailbreak(struct jailbreak_backup *b) {{ (void)b; return 0; }}
static int sys_sdk_unjailbreak(struct jailbreak_backup *b) {{ (void)b; return 0; }}
{traces_slice}
{report_slice}
HARNESS_EXPORT void harness_do_report(App *a) {{ do_report(a); }}

HARNESS_EXPORT void harness_startup(App *a)
{{
{startup_slice}
}}

HARNESS_EXPORT void harness_dispatch_act(App *a, int act)
{{
    uint64_t dirty_since = 0;
    (void)dirty_since;
{act_slice}
}}

#undef fopen
#undef remove
#undef rmdir
#undef rename
#undef opendir

HARNESS_EXPORT void harness_mock_net_reset(size_t max_send_chunk, int eagain_every, int eintr_every,
                                           int stall_after_calls, int wait_advance_ms, size_t recv_chunk,
                                           const char *resp_str)
{{
    free(g_mnet.tx_buf);
    memset(&g_mnet, 0, sizeof(g_mnet));
    g_mnet.now_ms = 1000ULL;
    g_mnet.max_send_chunk = max_send_chunk;
    g_mnet.eagain_every = eagain_every;
    g_mnet.eintr_every = eintr_every;
    g_mnet.stall_after_calls = stall_after_calls;
    g_mnet.wait_advance_ms = wait_advance_ms;
    g_mnet.recv_chunk = recv_chunk;
    if (resp_str) {{
        snprintf(g_mnet.resp, sizeof(g_mnet.resp), "%s", resp_str);
        g_mnet.resp_len = strlen(g_mnet.resp);
    }}
    g_prog_len = 0;
    g_prog_log[0] = 0;
}}

HARNESS_EXPORT void harness_do_beta_send(App *a)
{{
    g_test_fonts.logo.px = 124;
    g_test_fonts.title.px = 37;
    g_test_fonts.mono.px = 25;
    g_test_fonts.num.px = 80;
    g_test_fonts.big.px = 150;
    a->f = &g_test_fonts;
    a->tab = TAB_BETA;
    g_present_app = a;
    uint32_t dummy_fb[1] = {{ 0 }};
    Canvas c = {{ NULL, 1920, 1080, 1920 }};
    do_beta_send(a, &c, dummy_fb);
    g_present_app = NULL;
}}

HARNESS_EXPORT const uint8_t *harness_tx_data(void) {{ return g_mnet.tx_buf; }}
HARNESS_EXPORT size_t harness_tx_len(void) {{ return g_mnet.tx_len; }}
HARNESS_EXPORT const char *harness_prog_log(void) {{ return g_prog_log; }}
HARNESS_EXPORT uint64_t harness_net_elapsed_ms(void) {{ return g_mnet.now_ms >= 1000ULL ? (g_mnet.now_ms - 1000ULL) : 0ULL; }}
HARNESS_EXPORT int harness_net_nonblock_set(void) {{ return g_mnet.nonblock_set; }}

HARNESS_EXPORT const char *harness_draw_screen(App *a, int tab, int detail, int clean_open)
{{
    g_test_fonts.logo.px = 124;
    g_test_fonts.title.px = 37;
    g_test_fonts.mono.px = 25;
    g_test_fonts.num.px = 80;
    g_test_fonts.big.px = 150;
    a->f = &g_test_fonts;
    a->tab = tab;
    a->detail = detail;
    a->clean_open = clean_open;
    if (a->ngames) checkup_judge(a, &a->games[a->sel]);   // the loop of main() does that before it draws
    g_drawn_len = 0;
    g_drawn_texts[0] = 0;
    Canvas c = {{ NULL, 1920, 1080, 1920 }};
    app_draw(&c, a);
    return g_drawn_texts;
}}

HARNESS_EXPORT void harness_set_root(const char *root)
{{
    snprintf(g_test_root, sizeof(g_test_root), "%s", root ? root : "");
    g_outside_removed[0] = 0;
}}

HARNESS_EXPORT const char *harness_outside_removed(void)
{{
    return g_outside_removed;
}}

HARNESS_EXPORT void harness_init_app(App *a)
{{
    memset(a, 0, sizeof(*a));
    a->defaults = SETTINGS_DEFAULT;
    a->overlay_pos = 4;
    a->overlay_opacity = 80;
    a->menu_combo = MENU_COMBO_DEFAULT;
    a->dark_theme = 1;
    a->notify = 1;
    a->net_telemetry = 1;
    snprintf(a->telemetry_host, sizeof(a->telemetry_host), "62.60.230.108");
    a->telemetry_port = 8765;
    for (int i = 0; i < NSUP; i++) {{
        Game *g = &a->games[a->ngames++];
        snprintf(g->id, sizeof(g->id), "%s", k_sup[i].id);
        g->engine = k_sup[i].engine;
        g->def_buf = auto_2buf(g->id) ? BUF_2BUF : BUF_STD;
        g->testing = k_sup[i].testing;
        g->installed = 1;
        g->s = a->defaults;
        g->opt = GAMEOPT_DEFAULT;
        if (g->testing) g->s.fg = 0;
    }}
}}

HARNESS_EXPORT int harness_add_game(App *a, const char *id, int experimental)
{{
    for (int i = 0; i < a->ngames; i++) {{
        if (!strcmp(a->games[i].id, id)) {{
            a->games[i].installed = 1;
            a->sel = i;
            return i;
        }}
    }}
    int idx = a->ngames++;
    Game *g = &a->games[idx];
    memset(g, 0, sizeof(*g));
    snprintf(g->id, sizeof(g->id), "%s", id);
    const Supported *sup = sup_for_title(id);
    g->engine = sup ? sup->engine : (auto_alt(id) ? ENGINE_CLASSIC_ALT : ENGINE_CLASSIC);
    g->def_buf = auto_2buf(id) ? BUF_2BUF : BUF_STD;
    g->testing = sup ? sup->testing : 0;
    g->experimental = sup ? 0 : experimental;
    g->installed = 1;
    g->s = a->defaults;
    g->opt = GAMEOPT_DEFAULT;
    if (g->testing) g->s.fg = 0;
    a->sel = idx;
    return idx;
}}

HARNESS_EXPORT void harness_refresh_dev_status(Game *g) {{ refresh_dev_status(g); }}
HARNESS_EXPORT int  harness_install_key(App *a, uint32_t b) {{ a->tab = TAB_INSTALL; return app_input(a, b); }}
HARNESS_EXPORT int  harness_key(App *a, uint32_t b) {{ return app_input(a, b); }}
HARNESS_EXPORT void harness_load_meta(Game *g) {{ load_meta(g); }}
HARNESS_EXPORT void harness_load_settings(App *a) {{ load_settings(a); }}
HARNESS_EXPORT void harness_save_settings(App *a) {{ save_settings(a); }}
HARNESS_EXPORT size_t harness_sizeof(void) {{ return sizeof(App); }}
HARNESS_EXPORT void harness_judge(App *a) {{ checkup_judge(a, &a->games[a->sel]); }}
HARNESS_EXPORT void harness_do_suggest(App *a) {{ do_suggest(a); }}
HARNESS_EXPORT void harness_do_retry(App *a) {{ do_retry_game(a); }}
HARNESS_EXPORT void harness_clean_old(App *a, int del) {{ do_clean_old(a, del); }}
HARNESS_EXPORT void harness_inst_check(App *a) {{ inst_check(a); }}
HARNESS_EXPORT void harness_seen_at(const char *id, int where) {{ seen_at(id, where); }}
HARNESS_EXPORT int  harness_drive_away(void) {{ return drive_away(); }}
HARNESS_EXPORT void harness_recipes_reset(void) {{ g_recipes_done = 0; }}
HARNESS_EXPORT void harness_do_install(App *a) {{ do_install(a); }}
HARNESS_EXPORT void harness_do_clean(App *a) {{ do_clean(a); }}
HARNESS_EXPORT int  harness_do_ini(App *a, int install) {{ return do_ini(a, install); }}
HARNESS_EXPORT int  harness_plugin_state(void) {{ return plugin_state(); }}
HARNESS_EXPORT int  harness_is_off(void) {{ return is_off(); }}
HARNESS_EXPORT void harness_set_off(int on) {{ set_off(on); }}

HARNESS_EXPORT char *harness_ini_update(App *a, const char *old_ini, int install)
{{
    build_map(a);
    size_t outn = 0;
    return ini_update(old_ini, install, &outn);
}}

HARNESS_EXPORT void harness_seen_reset(int ok) {{ memset(g_seen_at, 0, sizeof(g_seen_at)); g_nseen = 0; g_seen_full = 0; g_seen_ok = ok ? 7 : 0; }}
HARNESS_EXPORT void harness_seen_listing(int which, int listed, int err) {{ seen_listing(which, listed, err); }}
HARNESS_EXPORT void harness_seen_add(const char *id) {{ seen_add(id); }}
HARNESS_EXPORT const char *harness_ini_events(void) {{ return g_ini_ev; }}
HARNESS_EXPORT void harness_set_log(const char *path)
{{
    if (g_log) fclose(g_log);
    g_log = path ? fopen(path, "w") : NULL;
}}

HARNESS_EXPORT void harness_free(void *p) {{ free(p); }}
"""


class LauncherHarness:
    def __init__(self) -> None:
        self._build_dir = tempfile.TemporaryDirectory(prefix="vcfg_launcher_lib_")
        c_path = Path(self._build_dir.name) / "launcher_harness.c"
        ext = ".dll" if os.name == "nt" else ".so"
        so_path = Path(self._build_dir.name) / f"liblauncher_harness{ext}"
        c_path.write_text(_extract_launcher_core_c(), encoding="utf-8")
        clang = _find_clang()
        cmd = [clang, "-shared", "-O2", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-variable"]
        if os.name == "nt":
            cmd += ["--target=x86_64-pc-windows-msvc", "-D_CRT_SECURE_NO_WARNINGS", "-D_CRT_NONSTDC_NO_DEPRECATE"]
        else:
            cmd += ["-fPIC"]
        cmd += [str(c_path), "-o", str(so_path)]
        subprocess.run(cmd, check=True)
        self.lib = ctypes.CDLL(str(so_path))
        self.lib.harness_sizeof.restype = ctypes.c_size_t
        assert self.lib.harness_sizeof() == ctypes.sizeof(App), "App here and in app.h differ"
        self.lib.harness_set_root.argtypes = [ctypes.c_char_p]
        self.lib.harness_set_root.restype = None
        self.lib.harness_outside_removed.argtypes = []
        self.lib.harness_outside_removed.restype = ctypes.c_char_p
        self.lib.harness_init_app.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_init_app.restype = None
        self.lib.harness_add_game.argtypes = [ctypes.POINTER(App), ctypes.c_char_p, ctypes.c_int]
        self.lib.harness_add_game.restype = ctypes.c_int
        self.lib.harness_refresh_dev_status.argtypes = [ctypes.POINTER(Game)]
        self.lib.harness_refresh_dev_status.restype = None
        self.lib.harness_load_meta.argtypes = [ctypes.POINTER(Game)]
        self.lib.harness_load_meta.restype = None
        self.lib.harness_load_settings.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_load_settings.restype = None
        self.lib.harness_key.argtypes = [ctypes.POINTER(App), ctypes.c_uint32]
        self.lib.harness_key.restype = ctypes.c_int
        self.lib.harness_save_settings.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_save_settings.restype = None
        for fn in ("judge", "do_suggest", "do_retry", "inst_check"):
            getattr(self.lib, "harness_" + fn).argtypes = [ctypes.POINTER(App)]
            getattr(self.lib, "harness_" + fn).restype = None
        self.lib.harness_clean_old.argtypes = [ctypes.POINTER(App), ctypes.c_int]
        self.lib.harness_clean_old.restype = None
        self.lib.harness_seen_at.argtypes = [ctypes.c_char_p, ctypes.c_int]
        self.lib.harness_seen_at.restype = None
        self.lib.harness_recipes_reset.restype = None
        self.lib.harness_do_install.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_do_install.restype = None
        self.lib.harness_do_report.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_do_report.restype = None
        self.lib.harness_do_clean.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_do_clean.restype = None
        self.lib.harness_do_ini.argtypes = [ctypes.POINTER(App), ctypes.c_int]
        self.lib.harness_do_ini.restype = ctypes.c_int
        self.lib.harness_plugin_state.argtypes = []
        self.lib.harness_plugin_state.restype = ctypes.c_int
        self.lib.harness_is_off.argtypes = []
        self.lib.harness_is_off.restype = ctypes.c_int
        self.lib.harness_set_off.argtypes = [ctypes.c_int]
        self.lib.harness_set_off.restype = None
        self.lib.harness_startup.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_startup.restype = None
        self.lib.harness_dispatch_act.argtypes = [ctypes.POINTER(App), ctypes.c_int]
        self.lib.harness_dispatch_act.restype = None
        self.lib.harness_draw_screen.argtypes = [ctypes.POINTER(App), ctypes.c_int, ctypes.c_int, ctypes.c_int]
        self.lib.harness_draw_screen.restype = ctypes.c_char_p
        self.lib.harness_ini_update.argtypes = [ctypes.POINTER(App), ctypes.c_char_p, ctypes.c_int]
        self.lib.harness_ini_update.restype = ctypes.c_void_p
        self.lib.harness_seen_reset.argtypes = [ctypes.c_int]
        self.lib.harness_seen_reset.restype = None
        self.lib.harness_seen_listing.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
        self.lib.harness_seen_listing.restype = None
        self.lib.harness_seen_add.argtypes = [ctypes.c_char_p]
        self.lib.harness_seen_add.restype = None
        self.lib.harness_ini_events.argtypes = []
        self.lib.harness_ini_events.restype = ctypes.c_char_p
        self.lib.harness_set_log.argtypes = [ctypes.c_char_p]
        self.lib.harness_set_log.restype = None
        self.lib.harness_free.argtypes = [ctypes.c_void_p]
        self.lib.harness_free.restype = None
        self.lib.harness_summarize.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        self.lib.harness_summarize.restype = ctypes.c_char_p
        self.lib.harness_build_beta_zip.argtypes = [
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_int),
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        self.lib.harness_build_beta_zip.restype = ctypes.c_int
        self.lib.harness_sync_bb_kit.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_sync_bb_kit.restype = None
        self.lib.harness_mock_net_reset.argtypes = [
            ctypes.c_size_t,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_size_t,
            ctypes.c_char_p,
        ]
        self.lib.harness_mock_net_reset.restype = None
        self.lib.harness_do_beta_send.argtypes = [ctypes.POINTER(App)]
        self.lib.harness_do_beta_send.restype = None
        self.lib.harness_tx_data.argtypes = []
        self.lib.harness_tx_data.restype = ctypes.c_void_p
        self.lib.harness_tx_len.argtypes = []
        self.lib.harness_tx_len.restype = ctypes.c_size_t
        self.lib.harness_prog_log.argtypes = []
        self.lib.harness_prog_log.restype = ctypes.c_char_p
        self.lib.harness_net_elapsed_ms.argtypes = []
        self.lib.harness_net_elapsed_ms.restype = ctypes.c_uint64
        self.lib.harness_net_nonblock_set.argtypes = []
        self.lib.harness_net_nonblock_set.restype = ctypes.c_int

    def summarize(self, title_id: str, which: str, trace_text: str) -> str:
        raw = self.lib.harness_summarize(
            title_id.encode("utf-8"), which.encode("utf-8"), trace_text.encode("utf-8")
        )
        return raw.decode("utf-8", errors="replace") if raw else ""

    def draw_screen(self, app: App, tab: int, detail: int = 0, clean_open: int = 0) -> str:
        raw = self.lib.harness_draw_screen(ctypes.byref(app), tab, detail, clean_open)
        return raw.decode("utf-8", errors="replace") if raw else ""

    def close(self) -> None:
        if os.name == "nt" and getattr(self, "lib", None) is not None:
            import _ctypes

            _ctypes.FreeLibrary(self.lib._handle)
            self.lib = None
        self._build_dir.cleanup()

    def ini_update(self, app: App, old_ini: str, install: int) -> str:
        ptr = self.lib.harness_ini_update(ctypes.byref(app), old_ini.encode("utf-8"), install)
        if not ptr:
            raise RuntimeError("ini_update returned NULL")
        try:
            return ctypes.cast(ptr, ctypes.c_char_p).value.decode("utf-8")
        finally:
            self.lib.harness_free(ptr)


class Sandbox:
    def __init__(self, harness: LauncherHarness) -> None:
        self.h = harness
        self._tmp = tempfile.TemporaryDirectory(prefix="vcfg_ps4_fs_")
        self.root = Path(self._tmp.name)
        (self.root / "data" / "bb_probe").mkdir(parents=True, exist_ok=True)
        (self.root / "data" / "GoldHEN" / "plugins").mkdir(parents=True, exist_ok=True)
        (self.root / "app0" / "plugins").mkdir(parents=True, exist_ok=True)
        (self.root / "app0" / "bb_probe").mkdir(parents=True, exist_ok=True)
        for prx in ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx"):
            (self.root / "app0" / "plugins" / prx).write_bytes(f"ELF_{prx}".encode("utf-8"))
        for kit in (ROOT / "launcher" / "assets" / "bb_probe").iterdir():
            if kit.is_file():
                (self.root / "app0" / "bb_probe" / kit.name).write_bytes(kit.read_bytes())
        self.h.lib.harness_set_root(str(self.root).encode("utf-8"))
        self.app = App()
        self.h.lib.harness_init_app(ctypes.byref(self.app))

    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._tmp.cleanup()

    @property
    def cfgdir(self) -> Path:
        return self.root / "data" / "bb_probe"

    @property
    def goldhen(self) -> Path:
        return self.root / "data" / "GoldHEN"

    def write_cfg(self, name: str, content: str | bytes) -> Path:
        p = self.cfgdir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
        return p

    def select_game(self, title_id: str, experimental: bool = True) -> Game:
        idx = self.h.lib.harness_add_game(
            ctypes.byref(self.app), title_id.encode("utf-8"), 1 if experimental else 0
        )
        return self.app.games[idx]


def test_harness_baseline(h: LauncherHarness) -> None:
    with Sandbox(h) as sb:
        g = sb.select_game("CUSA06548", experimental=False)
        h.lib.harness_refresh_dev_status(ctypes.byref(g))
        h.lib.harness_judge(ctypes.byref(sb.app))
        assert not g.dev.has_crash and not g.cu.in_.paused and g.cu.out.say == b"Play this game for a minute, then look here.", g.cu.out.say

        # Install populates /data/GoldHEN/plugins and /data/GoldHEN/plugins.ini
        h.lib.harness_do_install(ctypes.byref(sb.app))
        assert h.lib.harness_plugin_state() == 1
        ini_text = (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
        assert "[CUSA06548]\n/data/GoldHEN/plugins/vcfg_classic51.prx" in ini_text


def test_a_fault_in_another_plugin_is_named(h: LauncherHarness) -> None:
    """The plugin's report marks a fault inside a module of somebody else; a module that is only loaded, or only on the stack, is not blamed."""
    def note(text: str) -> tuple[bytes, bytes]:
        with Sandbox(h) as sb:
            g = sb.select_game("CUSA06548", experimental=False)
            sb.write_cfg("crash-CUSA06548.txt", text)
            h.lib.harness_refresh_dev_status(ctypes.byref(g))
            h.lib.harness_judge(ctypes.byref(sb.app))
            return g.cu.out.say, g.cu.out.note

    say, n = note("=== CRASH SIGSEGV (sig=11 code=1) at 12.250s | flips=40 vo_flips=0 in_submit=0 alloc_fail=1 ===\n"
                  "  THIRD_PARTY_PRX_FAULT: module='CustomCheat.prx' (external plugin crash; SELF-ADAPT skipped)\n")
    assert say == b"The game crashed after 12 seconds." and b"CustomCheat.prx" in n, (say, n)
    # a dump as the plugin writes it (CUSA06548): PS4Util.prx on the stack, game_patch.prx in the list, the fault in eboot.bin
    real = (
        "=== CRASH SIGSEGV (sig=11 code=1) at 31.690s | flips=531 vo_flips=1061 in_submit=0 alloc_fail=1 shave=21 tight=1 ===\n"
        "  FAULT_ADDR: si_addr=0x0000000000000020 (?)\n"
        "  CFG_STATE: fg=1 mode=8 preset=0 shave_mode=2 reg_mode=1 pace_order=2 pcopy_cfg=0 two_buf=0 gv=1\n"
        "    uc[28] (+0x0e0) = 0x000000000462ef87  -> eboot.bin+0x422ef87 (seg0)\n"
        "  STACK BACKTRACE (from RSP=0x7efa5bd20):\n"
        "    [rsp+0x010] 0x0000000802b41100 (PS4Util.prx+0x1100 (seg0))\n"
        "  LOADED MODULES (33):\n"
        "    [ 0] eboot.bin                    seg0=0x400000..0x6ef0000 seg1=0x6ef0000..0xb8f4000\n"
        "    [31] game_patch.prx               seg0=0x8009a8000..0x8009b8000 seg1=0x8009c4000..0x8009c8000\n")
    say, n = note(real)
    assert say == b"The game crashed after 31 seconds." and b".prx" not in n and b"Send the logs" in n, (say, n)
    say, n = note(real + f"    [32] {OTHER_FG_PRX}          seg0=0x8009d8000..0x8009e8000 seg1=0x8009f4000..0x8009f8000\n")
    assert b"Another frame generation plugin" in n, n
    say, n = note(real.replace("fg=1", "fg=0").replace("31.690s", "720.1s"))
    assert say == b"The game crashed after 12 minutes." and b"VCFG made no frames in that start" in n, (say, n)


def test_uninstall_and_plugins_ini_preserves_logs_and_foreign_plugins(h: LauncherHarness) -> None:
    with Sandbox(h) as sb:
        g1 = sb.select_game("CUSA06548", experimental=False)
        g2 = sb.select_game("CUSA07408", experimental=True)
        g2.s.fg = 1

        # 1. Populate /data/GoldHEN/plugins with VCFG and foreign plugins
        plug_dir = sb.goldhen / "plugins"
        for vcfg_prx in ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx", "bb_probe.prx"):
            (plug_dir / vcfg_prx).write_bytes(b"VCFG_PRX")
        (plug_dir / "game_patch.prx").write_bytes(b"FOREIGN_PATCH")
        (plug_dir / "GoldHEN_cheat.prx").write_bytes(b"FOREIGN_CHEAT")

        # 2. Populate /data/GoldHEN/plugins.ini with mixed VCFG and foreign sections/lines
        initial_ini = (
            "; GoldHEN plugins.ini header comment\n"
            "[default]\n"
            "/data/GoldHEN/plugins/GoldHEN_cheat.prx\n"
            "[CUSA06548]\n"
            "/data/GoldHEN/plugins/game_patch.prx\n"
            "/data/GoldHEN/plugins/vcfg_classic51.prx\n"
            "[CUSA07408]\n"
            "/data/GoldHEN/plugins/vcfg16.prx\n"
            "[CUSA08519]\n"
            "[CUSA55555]\n"
            "/data/GoldHEN/plugins/vcfg16.prx\n"
            "[CUSA99999]\n"
            "/data/GoldHEN/plugins/AFR.prx\n"
        )
        (sb.goldhen / "plugins.ini").write_text(initial_ini, encoding="utf-8")
        (sb.goldhen / "plugins.ini.vcfg_backup_1700000000").write_text(initial_ini, encoding="utf-8")
        (sb.goldhen / "config.ini").write_text("goldhen_setting=1\n", encoding="utf-8")

        # 3. Populate /data/bb_probe with all non-log VCFG files + subdirectories
        non_log_files = [
            "vcfg_launcher.ini",
            "vcfg_engines.ini",
            "vcfg_buffers.ini",
            "vcfg.ini",
            "config.ini",
            "config-CUSA06548.ini",
            "config-CUSA07408.ini",
            "adapt-CUSA06548.ini",
            "safe-CUSA06548.state",
            "safe-CUSA06548.boot",
            "vcfg_ver_CUSA06548",
            "tile_CUSA06548",
            "state-CUSA06548.ini",
            "debug_log",
            "sent_crashes.ini",
            "cut_blocks_CUSA06548",
            "postfix_CUSA06548",
            "postfix_split_CUSA06548",
            "gridmix_CUSA06548",
            "post_mid_only_CUSA06548",
            "pace_timer_CUSA06548",
            "hud",
            "hud_CUSA06548",
            "inject",
            "gvbias",
            "scan_0.txt",
            "gv_vel_480x270_f32x4.bin",
            "dump_mid.rgba",
            "bench_capture",
            "bench_go",
            "a20_gpu_CUSA07439.csv",
            "profiles/CUSA06548.ini",
            "bench_CUSA06548_1/bench_0001.json",
        ]
        for rel in non_log_files:
            sb.write_cfg(rel, "vcfg_data=1\n")

        # 4. Populate log & kit files in /data/bb_probe that R2x2 MUST ALSO WIPE (owner requirement #6)
        bb_probe_logs_and_kit = [
            "boot-CUSA06548.txt",
            "boot-CUSA06548.prev.txt",
            "trace-CUSA06548.txt",
            "trace-CUSA06548.prev.txt",
            "crash-CUSA06548.txt",
            "voutrace-CUSA06548.txt",
            "discovery2-CUSA06548.log",
            "probe.log",
            "probe.prev.log",
            "telemetry.ini",
            "netpool",
            "gv_scan",
            "cam_cb",
            "mv_fg",
            "depth_fg",
            "physhm_creator.bin",
            "physhm_creator.sig",
            "physhm-d.go",
            "hud_CUSA08519",
        ]
        for rel in bb_probe_logs_and_kit:
            sb.write_cfg(rel, f"LOG_CONTENT_{rel}\n")
        (sb.root / "data" / "vcfg_launcher.log").write_text("launcher log\n", encoding="utf-8")
        (sb.root / "data" / "vcfg_report.txt").write_text("report log\n", encoding="utf-8")
        (sb.root / "data" / "foreign_app.dat").write_text("keep me\n", encoding="utf-8")

        # Run uninstall (R2 twice)
        h.lib.harness_do_clean(ctypes.byref(sb.app))

        # Verify nothing outside /data or /app0 was touched
        assert h.lib.harness_outside_removed() == b""
        assert (sb.root / "data" / "foreign_app.dat").exists()
        assert (sb.goldhen / "config.ini").exists()

        # Verify VCFG .prx and backups are gone, foreign .prx remain
        for vcfg_prx in ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx", "bb_probe.prx"):
            assert not (plug_dir / vcfg_prx).exists(), f"{vcfg_prx} was not deleted"
        assert (plug_dir / "game_patch.prx").exists()
        assert (plug_dir / "GoldHEN_cheat.prx").exists()
        assert not list(sb.goldhen.glob("plugins.ini.vcfg_backup_*"))

        # Verify plugins.ini has NO VCFG lines or empty VCFG sections, and preserves foreign sections/plugins
        cleaned_ini = (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
        assert "vcfg" not in cleaned_ini and "bb_probe" not in cleaned_ini, cleaned_ini
        assert "[CUSA07408]" not in cleaned_ini, f"Empty VCFG section [CUSA07408] remained:\n{cleaned_ini}"
        assert "[CUSA08519]" not in cleaned_ini, f"Empty VCFG section [CUSA08519] remained:\n{cleaned_ini}"
        assert "[CUSA55555]" not in cleaned_ini, f"Uninstalled VCFG section [CUSA55555] remained:\n{cleaned_ini}"
        assert "[default]\n/data/GoldHEN/plugins/GoldHEN_cheat.prx\n" in cleaned_ini, cleaned_ini
        assert "[CUSA06548]\n/data/GoldHEN/plugins/game_patch.prx\n" in cleaned_ini, cleaned_ini
        assert "[CUSA99999]\n/data/GoldHEN/plugins/AFR.prx\n" in cleaned_ini, cleaned_ini

        # Verify EVERYTHING in /data/bb_probe (non-logs, logs, kit, subdirs) was wiped, leaving only vcfg_off!
        for rel in non_log_files + bb_probe_logs_and_kit:
            assert not (sb.cfgdir / rel).exists(), f"File in /data/bb_probe was not wiped by R2x2: {rel}"
        assert not (sb.cfgdir / "profiles").exists(), "profiles/ directory was not removed"
        assert not (sb.cfgdir / "bench_CUSA06548_1").exists(), "bench_CUSA06548_1/ directory was not removed"
        remaining = [p.name for p in sb.cfgdir.iterdir()]
        assert remaining == ["vcfg_off"], f"Expected only vcfg_off in /data/bb_probe after R2x2, got {remaining}"

        # Verify files outside /data/bb_probe are untouched
        assert (sb.root / "data" / "vcfg_launcher.log").exists(), "vcfg_launcher.log was deleted!"
        assert (sb.root / "data" / "vcfg_report.txt").exists(), "vcfg_report.txt was deleted!"

        # Verify plugin_state() is 0 (NOT INSTALLED) and turned-off marker is set
        assert h.lib.harness_plugin_state() == 0
        assert h.lib.harness_is_off() == 1

        # Verify sync_bb_kit at next launcher startup restores all 10 kit files automatically!
        h.lib.harness_sync_bb_kit(ctypes.byref(sb.app))
        for kit_name in (
            "physhm_creator.bin",
            "physhm_creator.sig",
            "physhm-d.go",
            "netpool",
            "gv_scan",
            "cam_cb",
            "mv_fg",
            "depth_fg",
            "hud_CUSA08519",
            "debug_log",
        ):
            assert (sb.cfgdir / kit_name).exists(), f"sync_bb_kit did not restore {kit_name} on next launch"


def test_turned_off_banner_and_no_save_while_off(h: LauncherHarness) -> None:
    """Scenario: wipe all -> install new PKG -> launch new launcher while /data/bb_probe/vcfg_off exists."""
    with Sandbox(h) as sb:
        sb.select_game("CUSA06548", experimental=False)
        h.lib.harness_do_install(ctypes.byref(sb.app))
        assert h.lib.harness_plugin_state() == 1

        # 1. User wipes VCFG (leaves /data/bb_probe/vcfg_off)
        h.lib.harness_do_clean(ctypes.byref(sb.app))
        assert h.lib.harness_is_off() == 1
        assert h.lib.harness_plugin_state() == 0
        assert (sb.cfgdir / "vcfg_off").exists()

        # 2. User installs new PKG (updates /app0/plugins/*.prx) and launches fresh App instance
        for prx in ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx"):
            (sb.root / "app0" / "plugins" / prx).write_bytes(f"NEW_VER_{prx}".encode("ascii") * 64)
        fresh_app = App()
        h.lib.harness_init_app(ctypes.byref(fresh_app))
        h.lib.harness_startup(ctypes.byref(fresh_app))

        # Marker must NOT be auto-removed on startup, and .prx must remain uninstalled
        assert h.lib.harness_is_off() == 1
        assert h.lib.harness_plugin_state() == 0
        for prx in ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx"):
            assert not (sb.goldhen / "plugins" / prx).exists()

        # 3. Prominent "VCFG IS TURNED OFF" banner must be drawn on ALL tabs (01 GAMES, 02 DEFAULTS, 03 OVERLAY, 04 PLUGIN, 05 CHECK-UP)
        for tab, detail, clean in [
            (TAB_GAMES, 0, 0),
            (TAB_GAMES, 1, 0),
            (TAB_DEFAULTS, 0, 0),
            (TAB_OVERLAY, 0, 0),
            (TAB_INSTALL, 0, 0),
            (TAB_CHECK, 0, 0),
            (TAB_CHECK, 0, 1),
        ]:
            drawn = h.draw_screen(fresh_app, tab, detail, clean)
            assert "VCFG IS TURNED OFF" in drawn and "PLUGIN" in drawn, (
                f"Tab {tab} (detail={detail}, clean_open={clean}) missing turned-off banner:\n{drawn}"
            )

        # 4. Triggering ACT_SAVE (or the suggestion of 05 CHECK-UP, or its clean-up) while off must NOT write game configs
        h.lib.harness_dispatch_act(ctypes.byref(fresh_app), ACT_SAVE)
        fresh_app.sel = 5
        fresh_app.games[5].s.fg = 0
        h.lib.harness_do_suggest(ctypes.byref(fresh_app))
        assert fresh_app.games[5].s.fg == 0
        fresh_app.games[5].s.fg = 1
        h.lib.harness_clean_old(ctypes.byref(fresh_app), 1)
        assert not (sb.cfgdir / "vcfg_launcher.ini").exists(), "vcfg_launcher.ini was written while VCFG is turned off!"
        assert not (sb.cfgdir / "config-CUSA06548.ini").exists(), "config-CUSA06548.ini was written while VCFG is turned off!"
        assert not (sb.cfgdir / "vcfg.ini").exists(), "vcfg.ini was written while VCFG is turned off!"
        assert not (sb.cfgdir / "vcfg_engines.ini").exists(), "vcfg_engines.ini was written while VCFG is turned off!"
        assert not (sb.cfgdir / "vcfg_buffers.ini").exists(), "vcfg_buffers.ini was written while VCFG is turned off!"
        assert b"VCFG IS TURNED OFF" in fresh_app.status, f"Expected turned-off status, got {fresh_app.status!r}"

        # 5. Pressing Cross on 04 PLUGIN (ACT_INSTALL) enables VCFG, clears vcfg_off, installs .prx, writes configs, and removes banner
        h.lib.harness_dispatch_act(ctypes.byref(fresh_app), ACT_INSTALL)
        assert h.lib.harness_is_off() == 0
        assert h.lib.harness_plugin_state() == 1
        assert (sb.cfgdir / "vcfg_launcher.ini").exists()
        assert (sb.cfgdir / "config-CUSA06548.ini").exists()
        drawn_after = h.draw_screen(fresh_app, TAB_GAMES, 0, 0)
        assert "VCFG IS TURNED OFF" not in drawn_after, f"Banner still shown after ACT_INSTALL:\n{drawn_after}"


def test_turn_off_keeps_everything_and_cross_brings_it_back(h: LauncherHarness) -> None:
    """TURN OFF takes VCFG out of plugins.ini and sets the marker, no more; Cross puts the lines back and leaves the rest. A newer package that finds the
    marker does nothing until Cross and then updates as at any start."""
    P = "/data/GoldHEN/plugins/"
    cid = "CUSA08519"
    foreign = f"[default]\n{P}game_patch.prx\n[CUSA00411]\n{P}AFR.prx\n"
    with Sandbox(h) as sb:
        def start(tab: int = TAB_INSTALL) -> App:
            sb.app = App()
            h.lib.harness_init_app(ctypes.byref(sb.app))
            sb.app.ngames = 0
            sb.select_game(cid, experimental=False)
            h.lib.harness_seen_reset(1)
            h.lib.harness_seen_add(cid.encode())
            h.lib.harness_startup(ctypes.byref(sb.app))
            sb.app.tab = tab
            return sb.app

        def act(n: int) -> None:
            h.lib.harness_dispatch_act(ctypes.byref(sb.app), n)

        def files() -> dict[str, tuple[bytes, int]]:
            root = sb.root / "data"
            skip = ("vcfg_off", "plugin_reason", "launcher_build")
            return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*")
                    if p.is_file() and p.name not in skip and not p.name.startswith("plugins.ini")}

        try:
            ini = sb.goldhen / "plugins.ini"
            ini.write_text(foreign, encoding="utf-8")
            app = start()
            g = app.games[0]
            g.s.overlay = 2
            act(ACT_SAVE)
            for n in ("trace", "crash", "boot"):
                sb.write_cfg(f"{n}-{cid}.txt", "log\n")
            sb.write_cfg(f"adapt-{cid}.ini", "shave_mode = 1\n")
            sb.write_cfg("sessions/session-1.json", "{}")
            (sb.goldhen / "plugins" / "vcfg16.prx.old").write_bytes(b"the version before the update")
            on, was = ini.read_text(encoding="utf-8"), files()
            assert on == foreign + f"[{cid}]\n{P}vcfg_classic51.prx\n", on

            act(ACT_REMOVE)
            assert h.lib.harness_is_off() == 1 and ini.read_text(encoding="utf-8") == foreign
            assert files() == was, "TURN OFF touched a file"
            assert b"SETTINGS AND LOGS ARE KEPT" in app.status, app.status
            assert h.lib.harness_install_key(ctypes.byref(app), 0x8000) == ACT_NONE and h.lib.harness_install_key(ctypes.byref(app), 0x8000) == ACT_NONE
            assert b"ALREADY TURNED OFF" in app.status, app.status

            app = start()   # the app again: still off, nothing changed, and the tab says so
            assert app.turned_off == 1 and files() == was and ini.read_text(encoding="utf-8") == foreign
            d = h.draw_screen(app, TAB_INSTALL)
            assert "TURNED OFF" in d and "TURN ON" in d and "UP TO DATE" not in d and "NOT INSTALLED" not in d, d
            act(ACT_SAVE)
            assert files() == was

            act(ACT_INSTALL)
            assert h.lib.harness_is_off() == 0 and ini.read_text(encoding="utf-8") == on
            now = files()
            assert now == was, "Cross after TURN OFF changed: " + repr({k: (was.get(k), now.get(k)) for k in was.keys() | now.keys() if was.get(k) != now.get(k)})
            assert app.turned_off == 0 and app.plugin_state == 1, (app.turned_off, app.plugin_state)
            assert app.status == b"VCFG IS ON AGAIN.", app.status
            assert "TURN ON" not in h.draw_screen(app, TAB_INSTALL)

            # a setting moved while off is saved by Cross; one moved just before TURN OFF is not lost either
            app.games[0].s.overlay = 3
            app.dirty = 1
            act(ACT_REMOVE)
            assert "overlay=3" in (sb.cfgdir / f"config-{cid}.ini").read_text(encoding="utf-8")
            app.games[0].s.overlay = 4
            app.dirty = 1
            act(ACT_SAVE)
            assert app.dirty == 1, "a change made while off is forgotten"
            act(ACT_INSTALL)
            assert "overlay=4" in (sb.cfgdir / f"config-{cid}.ini").read_text(encoding="utf-8")

            # plugins.ini cannot be written: the marker alone keeps the plugin idle, and the status says it
            block = sb.goldhen / "plugins.ini.vcfg_tmp"
            block.mkdir()
            (block / "x").write_text("x")
            act(ACT_REMOVE)
            assert h.lib.harness_is_off() == 1 and ini.read_text(encoding="utf-8") == on and b"PLUGINS.INI IS UNCHANGED" in app.status, app.status
            (block / "x").unlink()
            block.rmdir()

            # a newer package finds the marker
            for prx in ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx"):
                (sb.root / "app0" / "plugins" / prx).write_bytes(f"NEW_{prx}".encode() * 8)
            old = (sb.goldhen / "plugins" / "vcfg16.prx").read_bytes()
            app = start()
            assert app.turned_off == 1 and (sb.goldhen / "plugins" / "vcfg16.prx").read_bytes() == old
            act(ACT_INSTALL)
            assert (sb.goldhen / "plugins" / "vcfg16.prx").read_bytes().startswith(b"NEW_") and app.plugin_state == 1
            assert cid in ini.read_text(encoding="utf-8")
        finally:
            h.lib.harness_seen_reset(0)


def test_wipe_leaves_a_report_that_can_still_be_sent(h: LauncherHarness) -> None:
    """WIPE ALL deletes the logs; the report made just before it stays in /data, REPORT sends it with its own title until a game has run again."""
    cid = "CUSA06548"
    ok = b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nOK #abcdef\n"
    with Sandbox(h) as sb:
        sb.app.ngames = 0
        sb.select_game("CUSA08519", experimental=False)
        sb.select_game(cid, experimental=False)
        sb.app.sel = 0   # another row than the game that ran
        h.lib.harness_do_install(ctypes.byref(sb.app))
        kept, report = sb.root / "data" / "vcfg_report_before_wipe.txt", sb.root / "data" / "vcfg_report.txt"

        def wipe() -> None:
            h.lib.harness_dispatch_act(ctypes.byref(sb.app), ACT_CLEAN)
            assert not [p for p in sb.cfgdir.iterdir() if p.name != "vcfg_off"], "the wipe left something"

        def sent() -> bytes:
            h.lib.harness_mock_net_reset(4096, 0, 0, 0, 40, 4096, ok)
            h.lib.harness_do_report(ctypes.byref(sb.app))
            assert b"REPORT SENT" in sb.app.status, sb.app.status
            return ctypes.string_at(h.lib.harness_tx_data(), h.lib.harness_tx_len())

        wipe()
        assert not kept.exists(), "no log, no report"
        for n, text in ((f"trace-{cid}.txt", "TRACE_LINE\n"), (f"crash-{cid}.txt", "CRASH_LINE\n"), ("probe.log", "PROBE_LINE\n")):
            sb.write_cfg(n, text)
        wipe()
        text = kept.read_bytes().decode("utf-8")
        assert text.startswith("VCFG bug report\n") and all(x in text for x in ("TRACE_LINE", "CRASH_LINE", "PROBE_LINE", f"filed under: {cid}\n")), text[:400]
        assert b"CIRCLE SENDS IT" in b"".join(x.value for x in sb.app.log)
        wipe()
        assert kept.read_bytes().decode("utf-8") == text, "a second wipe, with nothing to lose, writes over the logs"
        for _ in range(2):
            tx = sent()
            body = tx[tx.index(b"\r\n\r\n") + 4:].decode("utf-8")
            assert body.startswith(text) and body.count("VCFG bug report\n") == 2, body[:300]
            assert f"X-VCFG-Title: {cid}\r\n".encode() in tx[:tx.index(b"\r\n\r\n") + 2], tx[:400]
            assert report.read_bytes().decode("utf-8") == body

        # a game has run again: its report is about that alone
        sb.write_cfg("trace-CUSA08519.txt", "NEW_TRACE\n")
        tx = sent()
        assert b"NEW_TRACE" in tx and b"TRACE_LINE" not in tx
        # no room: the wipe goes through, the log says it, the earlier file stays whole
        block = sb.root / "data" / "vcfg_report_before_wipe.txt.vcfg_tmp"
        block.mkdir()
        (block / "x").write_text("x")
        wipe()
        assert b"NO ROOM TO KEEP THE LOGS" in b"".join(x.value for x in sb.app.log) and kept.read_bytes().decode("utf-8") == text


def test_a_failed_scan_forgets_no_choice(h: LauncherHarness) -> None:
    """The engine of a first-engine title and the FG path of a game that is not in the list at this start stay in their files; a game in the list has its present value."""
    names = ("vcfg_engines.ini", "vcfg_fgpaths.ini")
    with Sandbox(h) as sb:
        sb.app.ngames = 0
        for i, cid in enumerate(("CUSA07439", "CUSA03388", "CUSA06548")):   # the first is of the first engine, on the classic file
            g = sb.select_game(cid, experimental=False)
            g.eng_sel, g.fgp_sel = int(i == 0), 1 + i
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        full = {n: (sb.cfgdir / n).read_text(encoding="utf-8") for n in names}
        assert full == {"vcfg_engines.ini": "CUSA07439=1\n", "vcfg_fgpaths.ini": "CUSA07439=1\nCUSA03388=2\nCUSA06548=3\n"}, full
        for ngames in (0, 1):   # no game found; one of three found
            sb.app.ngames = ngames
            for _ in range(2):
                h.lib.harness_save_settings(ctypes.byref(sb.app))
            now = {n: (sb.cfgdir / n).read_text(encoding="utf-8") for n in names}
            assert {n: sorted(t.split()) for n, t in now.items()} == {n: sorted(t.split()) for n, t in full.items()}, (ngames, now)
        # the game that is here goes back to the table: its lines go, the others' stay; broken lines are not carried along
        g = sb.app.games[0]
        g.eng_sel, g.fgp_sel = 0, 0
        with open(sb.cfgdir / "vcfg_fgpaths.ini", "a", encoding="utf-8") as f:
            f.write("CUSA1234=2\nCUSA00001\nnonsense=1\nCUSA00002=" + "9" * 40 + "\n")
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        assert not (sb.cfgdir / "vcfg_engines.ini").exists()
        assert (sb.cfgdir / "vcfg_fgpaths.ini").read_text(encoding="utf-8") == "CUSA03388=2\nCUSA06548=3\n"


def test_backups_of_plugins_ini_are_five_at_most(h: LauncherHarness) -> None:
    """A backup before each change of plugins.ini and none without one; the last five stay, and only files with the app's own name are deleted."""
    with Sandbox(h) as sb:
        sb.app.ngames = 0
        g = sb.select_game("CUSA06548", experimental=False)
        h.lib.harness_seen_reset(1)   # a scan that worked: the file holds this one game
        h.lib.harness_seen_add(b"CUSA06548")
        ini = sb.goldhen / "plugins.ini"
        backups = lambda: sorted(int(p.name.rsplit("_", 1)[1]) for p in sb.goldhen.glob("plugins.ini.vcfg_backup_*") if p.name.rsplit("_", 1)[1].isdigit())
        others = ("plugins.ini.vcfg_backup_mine", "plugins.ini.vcfg_backup_1700000000.txt", "plugins.ini.vcfg_backup_", "plugins.ini.bak", "plugins.ini_1700000001")
        for n in others:
            (sb.goldhen / n).write_text("the player's", encoding="utf-8")
        write = lambda on: h.lib.harness_do_ini(ctypes.byref(sb.app), on)
        assert write(1) == 0 and backups() == [], "there was no file to back up"
        for _ in range(3):
            assert write(1) == 0
        assert backups() == [], "a backup although nothing changes"

        texts = [ini.read_text(encoding="utf-8")]
        for i in range(3):   # a change each time, all in the same second or two
            g.s.fg = i % 2
            assert write(1) == 0
            texts.append(ini.read_text(encoding="utf-8"))
        assert len(backups()) == 3 and len(set(texts)) == 2, (backups(), texts)
        for i in range(40):   # what an older version has left
            (sb.goldhen / f"plugins.ini.vcfg_backup_{1_700_000_000 + i}").write_text(str(i), encoding="utf-8")
        (sb.goldhen / "plugins.ini.vcfg_backup_9999999999").write_text("from a console whose clock was wrong", encoding="utf-8")
        was, had = ini.read_text(encoding="utf-8"), backups()
        g.s.fg = 1 - g.s.fg
        assert write(1) == 0
        left = backups()
        new = [t for t in left if t not in had]
        assert len(left) == 5 and len(new) == 1 and left[-1] == 9_999_999_999 and min(left) > 1_700_000_100, (left, new)
        assert (sb.goldhen / f"plugins.ini.vcfg_backup_{new[0]}").read_text(encoding="utf-8") == was
        assert all((sb.goldhen / n).read_text(encoding="utf-8") == "the player's" for n in others)
        assert write(0) == 0 and write(0) == 0 and len(backups()) == 5
        h.lib.harness_seen_reset(0)


def test_debug_log_off_survives_the_next_start(h: LauncherHarness) -> None:
    """The kit puts debug_log back at every start; the player's OFF has to win, also over an install, until ON or WIPE ALL."""
    with Sandbox(h) as sb:
        sb.app.ngames = 0
        sb.select_game("CUSA06548", experimental=False)
        flag = sb.cfgdir / "debug_log"

        def start() -> int:   # main(): the kit first, then the switch is read
            h.lib.harness_sync_bb_kit(ctypes.byref(sb.app))
            h.lib.harness_startup(ctypes.byref(sb.app))
            assert flag.exists() == bool(sb.app.debug_log)
            return sb.app.debug_log

        toggle = lambda: h.lib.harness_dispatch_act(ctypes.byref(sb.app), ACT_DEBUG)
        assert start() == 1, "the beta's default is on"
        toggle()
        assert sb.app.debug_log == 0 and not flag.exists()
        assert start() == 0 and start() == 0
        h.lib.harness_dispatch_act(ctypes.byref(sb.app), ACT_INSTALL)
        assert sb.app.debug_log == 0 and not flag.exists()
        toggle()
        assert sb.app.debug_log == 1 and start() == 1
        toggle()
        h.lib.harness_dispatch_act(ctypes.byref(sb.app), ACT_CLEAN)
        h.lib.harness_dispatch_act(ctypes.byref(sb.app), ACT_INSTALL)
        assert start() == 1, "WIPE ALL forgets the choice"


def test_app_keeps_the_games_menu_settings(h: LauncherHarness) -> None:
    """A save keeps what the game's menu (or a newer plugin) wrote to config-<TITLE>.ini."""
    menu = (
        "[bb_probe]\n; per-game profile for CUSA06548 (saved from L3+R3 menu)\n"
        "framegen = 1\nmanual_mode = 0\nfps_lock = 40\nlock_rule = 1\nrender_mode = 2\nuncap_auto = 1\n"
        "upscaler = 1\nforce_fg = 1\nhud_protect = 2\ncv_gv = 1\nmenu_opacity = 60\nupscale_factor = 75\n"
        "new_row_of_a_later_plugin = 7\nupscale = 2\noverlay_only = 1\n"
    )
    kept = ("fps_lock=40", "render_mode=2", "uncap_auto=1", "upscaler=1", "force_fg=1", "hud_protect=2", "cv_gv=1",
            "menu_opacity=60", "upscale_factor=75", "new_row_of_a_later_plugin=7")
    with Sandbox(h) as sb:
        g = sb.select_game("CUSA06548", experimental=False)
        cfg = sb.cfgdir / "config-CUSA06548.ini"
        sb.write_cfg("config-CUSA06548.ini", menu + "post_mid = 3\n")
        h.lib.harness_load_settings(ctypes.byref(sb.app))
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        text = cfg.read_text(encoding="utf-8")
        lines = text.splitlines()
        for k in (*kept, "post_mid=3", "manual_mode=0", "shave_mode=0"):
            assert lines.count(k) == 1, (k, text)
        assert not any(x.startswith(("upscale ", "upscale=", "overlay_only")) for x in lines), text
        assert g.dev.fps_lock == 5, g.dev.fps_lock   # 40 of k_dev_locks: the row shows it


def test_save_keeps_safe_mode_of_games_not_switched_on(h: LauncherHarness) -> None:
    with Sandbox(h) as sb:
        g = sb.select_game("CUSA06548", experimental=False)
        state = sb.cfgdir / "safe-CUSA06548.state"
        sb.write_cfg("config-CUSA06548.ini", "framegen=1\n")
        sb.write_cfg("safe-CUSA06548.state", "2\n")
        h.lib.harness_load_settings(ctypes.byref(sb.app))
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        assert state.exists(), "a plain save removed the game's safe mode"
        sb.write_cfg("config-CUSA06548.ini", "framegen=0\n")
        h.lib.harness_load_settings(ctypes.byref(sb.app))
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        assert state.exists(), "a game that stays off lost its safe mode"
        g.s.fg = 1
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        assert not state.exists(), "OFF -> ON must forget safe mode"


def test_unreadable_plugins_ini_is_not_replaced(h: LauncherHarness) -> None:
    """A plugins.ini that is there but cannot be read (here: larger than read_all takes) is left alone."""
    with Sandbox(h) as sb:
        sb.select_game("CUSA91234", experimental=True)
        ini = sb.goldhen / "plugins.ini"
        with open(ini, "wb") as f:
            f.write(b"[default]\n/data/GoldHEN/plugins/game_patch.prx\n")
            f.truncate(49 << 20)
        assert h.lib.harness_do_ini(ctypes.byref(sb.app), 1) != 0
        assert ini.stat().st_size == 49 << 20, "the unreadable plugins.ini was replaced"

def test_plugins_ini_foreign_sections_are_never_split_or_cut(h: LauncherHarness) -> None:
    P = "/data/GoldHEN/plugins/"
    with Sandbox(h) as sb:
        sb.select_game("CUSA91234", experimental=True)
        # [default] first, the title's own section below it (GoldHEN's usual file): one section, both plugins
        out = h.ini_update(sb.app, f"[default]\n{P}GoldHEN_cheat.prx\n[CUSA91234]\n{P}game_patch.prx\n", 1)
        assert out.count("[CUSA91234]") == 1, out
        assert f"[CUSA91234]\n{P}game_patch.prx\n{P}vcfg_classic51.prx\n" in out, out
        # a section or a line too long to carry: nothing is written, instead of a file without those plugins
        for bad in ("".join(f"{P}plugin_{i:03d}.prx\n" for i in range(300)), P + "x" * 600 + ".prx\n"):
            try:
                o = h.ini_update(sb.app, "[CUSA99999]\n" + bad, 1)
            except RuntimeError:
                continue
            raise AssertionError("a plugin line was dropped:\n" + o[-600:])
        assert "[CUSA91234]" in h.ini_update(sb.app, ";" + "c" * 600 + "\n", 1)

def test_square_on_plugin_tab_asks_twice(h: LauncherHarness) -> None:
    square, r2 = 0x8000, 0x0200
    with Sandbox(h) as sb:
        key = lambda b: h.lib.harness_install_key(ctypes.byref(sb.app), b)
        assert key(square) == ACT_NONE
        assert key(square) == ACT_REMOVE
        assert key(square) == ACT_NONE   # armed again from nothing
        assert key(r2) == ACT_NONE, "SQUARE then R2 must not confirm the wipe"
        assert key(square) == ACT_NONE, "R2 then SQUARE must not turn VCFG off"
        assert b"SETTINGS AND LOGS STAY" in sb.app.status and b"DELETE" not in sb.app.status, sb.app.status
        assert key(r2) == ACT_NONE and b"DELETE EVERY VCFG FILE" in sb.app.status, sb.app.status
        assert key(r2) == ACT_CLEAN


def test_failed_save_leaves_the_old_file(h: LauncherHarness) -> None:
    """A write that cannot be finished (here: the temporary file cannot be made) leaves the old settings whole."""
    with Sandbox(h) as sb:
        sb.select_game("CUSA06548", experimental=False)
        cfg = sb.cfgdir / "config-CUSA06548.ini"
        sb.write_cfg("config-CUSA06548.ini", "framegen=1\nrender_mode=2\n")
        h.lib.harness_load_settings(ctypes.byref(sb.app))
        block = sb.cfgdir / "config-CUSA06548.ini.vcfg_tmp"
        block.mkdir()
        (block / "x").write_text("x")
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        assert cfg.read_text(encoding="utf-8") == "framegen=1\nrender_mode=2\n", cfg.read_text(encoding="utf-8")
        assert sb.app.status.startswith(b"NOT SAVED"), sb.app.status


def test_endpoint_line_fits_the_longest_host(h: LauncherHarness) -> None:
    """04 PLUGIN and 06 BETA build "VPS: host:port  |  message" with an unbounded cat()."""
    need = len("VPS: ") + 63 + 1 + 10 + len("  |  ") + 95 + 1
    sizes = [int(n) for n in re.findall(r"char ep\[(\d+)\]", APP_C.read_text(encoding="utf-8"))]
    assert len(sizes) == 2 and all(n >= need for n in sizes), (sizes, need)


def test_auto_preserves_post_mid_3(h: LauncherHarness) -> None:
    """Task T5.3 (Risk 2): save_settings must not overwrite post_mid=3 set in config-<TITLE>.ini (manual_mode=0)."""
    with Sandbox(h) as sb:
        g = sb.select_game("CUSA06548", experimental=False)
        sb.write_cfg("config-CUSA06548.ini", "framegen=1\npreset=0\nsharpness=40\nenhance=1\noverlay=0\nmanual_mode=0\npost_mid=3\n")
        h.lib.harness_load_settings(ctypes.byref(sb.app))
        g.s.sharp = 30
        for _ in range(2):
            h.lib.harness_save_settings(ctypes.byref(sb.app))
            cfg_txt = (sb.cfgdir / "config-CUSA06548.ini").read_text(encoding="utf-8")
            assert "manual_mode=0\n" in cfg_txt and cfg_txt.count("post_mid=") == 1 and "post_mid=3\n" in cfg_txt, cfg_txt


def test_do_install_clears_t4_markers_while_normal_startup_keeps_them(h: LauncherHarness) -> None:
    """Task T5.4 (Risk 3):
    - do_install() (PKG install/update) must clean stale T4 opt-in marker files (shave14_, monev_, iolazy_, nospin_, tracelite_, quietlog_)
      alongside adapt-, safe-, tile_, etc.
    - When the plugin is already installed (plugin_state == 1), launching the app (harness_startup) must NOT delete opt-in markers placed
      manually by the user for testing.
    """
    t4_markers = [
        "shave14_CUSA06548",
        "monev_CUSA06548",
        "iolazy_CUSA06548",
        "nospin_CUSA06548",
        "tracelite_CUSA06548",
        "quietlog_CUSA06548",
    ]
    with Sandbox(h) as sb:
        sb.select_game("CUSA06548", experimental=False)
        for m in t4_markers:
            sb.write_cfg(m, "1\n")
        sb.write_cfg("trace-CUSA06548.txt", "VCFG trace\n")

        # 1. PKG install / update runs do_install() and clears stale markers from previous install
        h.lib.harness_do_install(ctypes.byref(sb.app))
        for m in t4_markers:
            assert not (sb.cfgdir / m).exists(), f"do_install() did not clean stale marker {m}"
        assert (sb.cfgdir / "trace-CUSA06548.txt").exists(), "do_install() removed trace log!"

        # 2. User places opt-in markers manually while plugin is installed (plugin_state == 1):
        #    normal app startup must keep them intact.
        assert h.lib.harness_plugin_state() == 1
        for m in t4_markers:
            sb.write_cfg(m, "1\n")
        h.lib.harness_startup(ctypes.byref(sb.app))
        for m in t4_markers:
            assert (sb.cfgdir / m).exists(), f"Normal startup unexpectedly deleted user opt-in marker {m}"


def test_summarize_strips_trailing_spaces_on_tracelite_header(h: LauncherHarness) -> None:
    """Task T5.6 (Risk 5):
    summarize() must strip trailing spaces from fixed-width tracelite header fields ("seconds since start: %-10llu").
    """
    tracelite_sample = (
        "VCFG trace\n"
        "version: 2.35\n"
        "engine: classic\n"
        "title: CUSA18723\n"
        "firmware: 13.508.001\n"
        "log lines: 25        \n"
        "seconds since start: 42        \n"
        "---- first lines ----\n"
        "0.01 first SubmitAndFlip\n"
        "0.02 gpu_init: ok\n"
        "1.00 mode4 #1\n"
        "---- end of trace ----\n"
    )
    out = h.summarize("CUSA18723", "current", tracelite_sample)
    assert "| seconds since start: 42 | first frame yes" in out, f"Trailing spaces not stripped in summarize():\n{out!r}"


def test_options_effective_inert_does_not_false_positive_summarize(h: LauncherHarness) -> None:
    """A non-FG inert token on the 'options effective:' line (below30=on(inert: no 2nd buffer)) must not mark FG frames as 'no' or give a false
    'reason?' line in summarize(); 'framegen=on(inert: ...)' still does."""
    # Check summarize() on Mode 8 trace with non-FG inert options on options effective line:
    mode8_active_trace = (
        "VCFG trace\n"
        "version: 2.36\n"
        "seconds since start: 60\n"
        "0.01 first SubmitAndFlip\n"
        "0.02 gpu_init: ok\n"
        "0.03 2 extra buffer(s)\n"
        "0.05 options effective: framegen=on(active) preset=quality below30=on(inert: no 2nd buffer) shallow_queue=on(inert: no timer pacing)\n"
        "1.00 inject #1: count=1\n"
        "---- end of trace ----\n"
    )
    out_active = h.summarize("CUSA18723", "current", mode8_active_trace)
    assert "FG frames yes" in out_active, f"summarize() falsely reported FG frames no on non-FG inert option:\n{out_active}"
    assert "reason?" not in out_active, f"summarize() emitted false reason? for non-FG inert option:\n{out_active}"

    mode8_fg_inert_trace = mode8_active_trace.replace("framegen=on(active)", "framegen=on(inert: 60 fps game)")
    out_inert = h.summarize("CUSA18723", "current", mode8_fg_inert_trace)
    assert "FG frames no" in out_inert, f"summarize() missed framegen=on(inert: ...):\n{out_inert}"
    assert "reason? 0.05 options effective: framegen=on(inert: 60 fps game)" in out_inert, out_inert


def test_default_mapping_all_games_and_beta_zip_server_roundtrip(h: LauncherHarness) -> None:
    """Verify:
    1. Experimental installed games default to fg=1 and get explicit [CUSAxxxxx] sections;
       [default] is NEVER written (GoldHEN loads [default] into non-games AND on top of [CUSAxxxxx]),
       and any stale beta2 VCFG line inside [default] triggers plugin_state()==3 (repair plugins.ini) and is stripped cleanly.
    2. Switching an installed game OFF removes its [CUSAxxxxx] section without leaving empty headers.
    3. BETA: send logs builds a valid Deflate .zip excluding pairs-*.bin and .old/.prev,
       and tools/telemetry_server/vcfg_server.py accepts it and keeps every byte of it.
    """
    import io
    import threading
    import urllib.request
    import zipfile

    sys.path.insert(0, str(ROOT / "tools" / "telemetry_server"))
    import vcfg_server  # type: ignore

    with Sandbox(h) as sb:
        g_exp = sb.select_game("CUSA91234", experimental=True)
        assert g_exp.s.fg == 1, "Experimental games must default to fg=1 in open beta"
        h.lib.harness_do_install(ctypes.byref(sb.app))
        assert (sb.cfgdir / "egomo").read_text(encoding="utf-8").strip() == "0", "bb_probe/egomo must be synced with '0' (owner 2026-12-01: camera ego-motion vectors off by default)"
        ini_on = (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
        assert "[default]" not in ini_on, f"[default] must never be written by VCFG:\n{ini_on}"
        assert ini_on.count("[CUSA91234]\n/data/GoldHEN/plugins/vcfg_classic51.prx\n") == 1, ini_on
        assert ini_on.count("[CUSA08519]\n/data/GoldHEN/plugins/vcfg_classic51.prx\n") == 1, ini_on
        assert h.lib.harness_plugin_state() == 1

        # Simulate leftover beta2 [default] with vcfg_classic51.prx -> plugin_state() must not report 1, so that the next start acts.
        # (Written with 2, when "install again" was the only thing a start could do; the files are right here, so it is 3, the ini alone.)
        # and ini_update / do_install must strip it and drop empty [default], while keeping foreign [default] lines.
        (sb.goldhen / "plugins.ini").write_text(
            ini_on + "[default]\n/data/GoldHEN/plugins/vcfg_classic51.prx\n",
            encoding="utf-8",
        )
        assert h.lib.harness_plugin_state() == 3, "Stale VCFG in [default] must trigger the repair of plugins.ini"
        migrated = h.ini_update(sb.app, (sb.goldhen / "plugins.ini").read_text(encoding="utf-8"), 1)
        assert "[default]" not in migrated, f"Empty stale [default] was not dropped:\n{migrated}"
        assert migrated.count("[CUSA91234]\n") == 1, migrated

        foreign_def = h.ini_update(
            sb.app,
            migrated + "[default]\n/data/GoldHEN/plugins/GoldHEN_cheat.prx\n/data/GoldHEN/plugins/vcfg_classic51.prx\n",
            1,
        )
        assert "[default]\n/data/GoldHEN/plugins/GoldHEN_cheat.prx\n" in foreign_def, foreign_def
        assert "GoldHEN_cheat.prx\n/data/GoldHEN/plugins/vcfg" not in foreign_def, foreign_def

        # Turn CUSA91234 off -> its section is omitted cleanly (no empty [CUSA91234] header)
        g_exp.s.fg = 0
        out_off = h.ini_update(sb.app, migrated, 1)
        assert "[CUSA91234]" not in out_off, out_off

        # Populate /data/bb_probe with valid beta logs AND excluded files
        sb.write_cfg("scan-CUSA08519.txt", "scan line " * 120 + "\n")
        sb.write_cfg("trace-CUSA91234.txt", "trace line " * 80 + "\n")
        sb.write_cfg("boot-CUSA91234.txt", "boot stage\n")
        sb.write_cfg("netpool-CUSA08519.txt", "netpool ok\n")
        sb.write_cfg("gvcache-CUSA08519.txt", "cam slot=3\n")
        sb.write_cfg("evpack-CUSA91234-01.00-a.bin", b"\x56\x43\x46\x47" * 512)
        sb.write_cfg("profile-CUSA91234-01.00.bin", b"\x01\x02\x03\x04" * 256)
        # Privacy filter: every admitted non-.bin/.done file is filtered, .bin stays byte-identical
        # bytes, not text: write_text would put CRLF on a Windows host, the console's files have LF
        sb.write_cfg("scan-x.txt", b"keep line\npad poll: user 7\nhost 192.168.1.23 up\n")
        sb.write_cfg("gvcache-x.dat", b"uid=12345\npeer 10.20.30.40:99\nok\n")
        raw_bin = b"\x00\xffuid=1\n10.20.30.40\n\x80\x81"
        sb.write_cfg("evpack-x-01.00-a.bin", raw_bin)
        # Excluded files:
        sb.write_cfg("pairs-CUSA91234-01.00.bin", b"\xFF" * 1024)
        sb.write_cfg("trace-CUSA91234.prev.txt", "prev trace\n")
        sb.write_cfg("scan-CUSA08519.old.txt", "old scan\n")
        sb.write_cfg("probe.prev.log", "prev log\n")

        ndiag = ctypes.c_int(0)
        csv_buf = ctypes.create_string_buffer(256)
        name_buf = ctypes.create_string_buffer(128)
        rc = h.lib.harness_build_beta_zip(
            b"a1b2c3d4",
            b"/data/test_beta.zip",
            ctypes.byref(ndiag),
            csv_buf,
            256,
            name_buf,
            128,
        )
        assert rc == 0, f"build_beta_zip failed: rc={rc}"
        assert ndiag.value >= 7, ndiag.value
        assert csv_buf.value == b"CUSA08519,CUSA91234", csv_buf.value
        cur_ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        zname = name_buf.value.decode("utf-8")
        assert zname.startswith("vcfg_a1b2c3d4_") and zname.endswith(f"_v{cur_ver}_CUSA08519-CUSA91234.zip"), zname

        zip_bytes = (sb.root / "data" / "test_beta.zip").read_bytes()
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            assert zf.testzip() is None, "CRC / Deflate stream check failed in Python zipfile!"
            members = set(zf.namelist())
            assert "manifest.txt" in members
            assert "scan-CUSA08519.txt" in members
            assert "evpack-CUSA91234-01.00-a.bin" in members
            assert "profile-CUSA91234-01.00.bin" in members
            assert not any(m.startswith("pairs-") for m in members), members
            assert not any(".old" in m or ".prev" in m for m in members), members
            assert zf.read("scan-CUSA08519.txt").decode("utf-8").startswith("scan line ")
            scan_x = zf.read("scan-x.txt").decode("utf-8")
            assert "pad poll: user" not in scan_x and "192.168.1.23" not in scan_x, scan_x
            assert "host xxx.xxx.x.xx up\n" in scan_x and "keep line\n" in scan_x, scan_x
            assert "(1 private line left out)" in scan_x, scan_x
            gv_x = zf.read("gvcache-x.dat").decode("utf-8")
            assert "uid=" not in gv_x and "10.20.30.40" not in gv_x and "peer xx.xx.xx.xx:99\n" in gv_x, gv_x
            assert zf.read("evpack-x-01.00-a.bin") == raw_bin

        # HTTP POST round-trip to vcfg_server.py
        srv_dir = sb.root / "vps_reports"
        srv_dir.mkdir(parents=True, exist_ok=True)
        srv = vcfg_server.ThreadedHTTPServer(("127.0.0.1", 0), vcfg_server.TelemetryHandler, data_dir=str(srv_dir))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/report",
                data=zip_bytes,
                headers={
                    "Content-Type": "application/zip",
                    "X-VCFG-Kind": "beta_logs",
                    "X-VCFG-Console": "a1b2c3d4",
                    "X-VCFG-Titles": "CUSA08519,CUSA91234",
                    "X-VCFG-Version": cur_ver,
                    "X-VCFG-Filename": zname,
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                resp_body = resp.read().decode("utf-8")
                assert resp.status == 200 and "OK #" in resp_body, resp_body
        finally:
            srv.shutdown()
            srv.server_close()

        # a server that knows beta logs keeps the .zip in the folder of its console, the one in this repository puts any
        # report under a header of its own
        if hasattr(vcfg_server, "extract_zip_metadata"):
            saved_zips = list((srv_dir / "beta" / "a1b2c3d4").glob("*.zip"))
            assert len(saved_zips) == 1, saved_zips
            assert saved_zips[0].read_bytes() == zip_bytes
            assert (saved_zips[0].parent / (saved_zips[0].name + ".meta.txt")).exists()
        else:
            print("SKIPPED: the .zip in a folder of its console, needs a vcfg_server.py that sorts beta logs (not public)")
            saved = [p for p in srv_dir.rglob("*") if p.is_file()]
            assert len(saved) == 1 and saved[0].read_bytes().endswith(zip_bytes), saved


def test_plugins_ini_holds_only_games_of_this_console(h: LauncherHarness) -> None:
    """The title tables are no reason for a section: GoldHEN reads the whole file at the start of every app. A game that
    is not on the console gets none and loses the one an older version wrote; lines of other plugins stay. While the
    scan could not list the folders nothing is confirmed, so nothing is taken away."""
    P = "/data/GoldHEN/plugins/"
    here = ["CUSA08519", "CUSA03041", "CUSA91234"]   # a table title, a regional id of it, a game outside the table
    with Sandbox(h) as sb:
        h.lib.harness_seen_reset(0)
        full = h.ini_update(sb.app, f"[default]\n{P}game_patch.prx\n[CUSA00411]\n{P}AFR.prx\n", 1)   # what 2.38-beta3 wrote
        nfull = full.count("[CUSA")
        assert nfull > 150, nfull
        sb.app.ngames = 0
        for t in here:
            sb.select_game(t, experimental=t == "CUSA91234")
        try:
            assert h.ini_update(sb.app, full, 1).count("[CUSA") >= nfull, "nothing is confirmed: nothing may go"
            h.lib.harness_seen_reset(1)
            for t in here:
                h.lib.harness_seen_add(t.encode())
            for old in (full, f"[default]\n{P}game_patch.prx\n[CUSA00411]\n{P}AFR.prx\n"):   # an update, a first install
                out = h.ini_update(sb.app, old, 1)
                heads = [x[1:10] for x in out.splitlines() if x.startswith("[CUSA")]
                assert sorted(heads) == sorted(here + ["CUSA00411"]), heads
                assert f"[CUSA00411]\n{P}AFR.prx\n" in out and f"[default]\n{P}game_patch.prx\n" in out, out
                assert out.count(P + "vcfg") == len(here), out
                assert h.ini_update(sb.app, out, 1) == out, "a second write changes the file"
            # a start whose scan fails (the jailbreak did not work): the short file stays as it is, the table does not come back; a file without
            # any line of ours gets the table, since no game is known then
            h.lib.harness_seen_reset(0)
            assert h.ini_update(sb.app, out, 1) == out, "a failed scan writes the table back"
            n = sb.app.ngames
            sb.app.ngames = 0
            assert h.ini_update(sb.app, out, 1) == out, "a failed scan without a game in the list changes the file"
            assert h.ini_update(sb.app, f"[default]\n{P}game_patch.prx\n", 1).count("[CUSA") > 150
            sb.app.ngames = n
            h.lib.harness_seen_reset(1)
            for t in here:
                h.lib.harness_seen_add(t.encode())
            # a folder the scan saw although the game's data could not be read: the table title keeps its section
            h.lib.harness_seen_add(b"CUSA00207")
            assert "[CUSA00207]" in h.ini_update(sb.app, out, 1)

            # one engine on the whole console, and no game at all: both are a finished installation, not a reason to install again
            h.lib.harness_seen_reset(1)
            for t in here:
                h.lib.harness_seen_add(t.encode())
            h.lib.harness_do_install(ctypes.byref(sb.app))
            text = (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
            assert "vcfg16.prx" not in text and text.count("vcfg_classic51.prx") == len(here), text
            assert h.lib.harness_plugin_state() == 1, h.lib.harness_plugin_state()
            (sb.goldhen / "plugins.ini").write_text(f"[default]\n{P}game_patch.prx\n", encoding="utf-8")
            assert h.lib.harness_plugin_state() == 3, "games are there and none has its line"
            sb.app.ngames = 0
            h.lib.harness_seen_reset(1)
            h.lib.harness_do_install(ctypes.byref(sb.app))
            assert "vcfg" not in (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
            assert h.lib.harness_plugin_state() == 1, h.lib.harness_plugin_state()
        finally:
            h.lib.harness_seen_reset(0)


def test_plugins_ini_unmap_is_logged_and_undetected_titles_kept(h: LauncherHarness) -> None:
    """FG off still unmaps a title, but each section a plugins.ini write adds or removes is logged with its reason,
    and the GAMES tab says the plugin will not load. A title outside k_sup / the games list keeps its section while
    the startup scan saw its folder or could not list /user/app; it is dropped only when confirmed uninstalled."""
    P = "/data/GoldHEN/plugins/"
    old_ini = (
        f"[CUSA08519]\n{P}vcfg_classic51.prx\n"
        f"[CUSA70001]\n{P}game_patch.prx\n{P}vcfg_classic51.prx\n"
        f"[CUSA70002]\n{P}vcfg16.prx\n"
        f"[CUSA99999]\n{P}AFR.prx\n"
    )
    with Sandbox(h) as sb:
        g_off = sb.select_game("CUSA08519", experimental=False)
        g_off.s.fg = 0
        sb.select_game("CUSA91234", experimental=True)
        try:
            # the scan listed /user/app and saw CUSA70001 (installed, missed by load_meta); CUSA70002 is gone
            h.lib.harness_seen_reset(1)
            h.lib.harness_seen_add(b"CUSA70001")
            out = h.ini_update(sb.app, old_ini, 1)
            ev = h.lib.harness_ini_events().decode("utf-8")
            assert "[CUSA08519]" not in out, out
            assert f"[CUSA70001]\n{P}game_patch.prx\n{P}vcfg_classic51.prx\n" in out, out
            assert "[CUSA70002]" not in out, out
            assert f"[CUSA99999]\n{P}AFR.prx\n" in out, out
            assert f"[CUSA91234]\n{P}vcfg_classic51.prx\n" in out, out
            assert "plugins.ini: CUSA08519 UNMAPPED (fg off)\n" in ev, ev
            assert "plugins.ini: CUSA70002 UNMAPPED (not installed)\n" in ev, ev
            assert "plugins.ini: CUSA91234 MAPPED vcfg_classic51.prx\n" in ev, ev
            assert "CUSA70001" not in ev and "CUSA99999" not in ev, ev
            # a second write changes nothing and logs nothing
            assert h.ini_update(sb.app, out, 1) == out
            assert h.lib.harness_ini_events() == b"", h.lib.harness_ini_events()

            # /user/app could not be listed: nothing is confirmed uninstalled, CUSA70002 keeps its line
            h.lib.harness_seen_reset(0)
            out2 = h.ini_update(sb.app, old_ini, 1)
            assert f"[CUSA70002]\n{P}vcfg16.prx\n" in out2, out2
            assert "CUSA70002" not in h.lib.harness_ini_events().decode("utf-8")

            # the startup listings (seen_listing): internal /user/app and /user/appmeta must list; a missing
            # /user/appmeta/external (ENOENT) means no extended-storage title, any other failure trusts nothing
            import errno as _errno
            for appmeta, ext, gone in (((1, 0), (1, 0), True), ((1, 0), (0, _errno.ENOENT), True),
                                       ((0, _errno.ENOENT), (1, 0), False), ((0, _errno.EIO), (1, 0), False),
                                       ((1, 0), (0, _errno.EACCES), False), ((1, 0), (0, _errno.EIO), False)):
                h.lib.harness_seen_reset(0)
                h.lib.harness_seen_listing(0, 1, 0)
                h.lib.harness_seen_listing(1, *appmeta)
                h.lib.harness_seen_listing(2, *ext)
                h.lib.harness_seen_add(b"CUSA70001")
                o = h.ini_update(sb.app, old_ini, 1)
                assert ("[CUSA70002]" not in o) == gone, (appmeta, ext, o)
            h.lib.harness_seen_reset(0)
            h.lib.harness_seen_listing(0, 0, _errno.EIO)   # internal /user/app not listed
            h.lib.harness_seen_listing(1, 1, 0)
            h.lib.harness_seen_listing(2, 1, 0)
            assert "[CUSA70002]" in h.ini_update(sb.app, old_ini, 1)

            # a kept section whose lines of ours exceed the buffer says so in the log
            h.lib.harness_seen_reset(1)
            h.lib.harness_seen_add(b"CUSA70001")
            many = "".join(f"{P}vcfg16.prx\n" for _ in range(40))
            o = h.ini_update(sb.app, f"[CUSA70001]\n{many}", 1)
            assert f"[CUSA70001]\n{P}vcfg16.prx\n" in o, o
            assert "plugins.ini: CUSA70001 KEPT, plugin lines truncated\n" in h.lib.harness_ini_events().decode("utf-8")

            # more events than the buffer holds: one marker at the end
            big = "".join(f"[CUSA{80000 + i:05d}]\n{P}vcfg16.prx\n" for i in range(3500))
            h.ini_update(sb.app, big, 1)
            ev = h.lib.harness_ini_events().decode("utf-8")
            assert ev.endswith("plugins.ini: ... more events not logged\n"), ev[-200:]
            assert ev.count("more events not logged") == 1

            # do_ini writes the reasons to /data/vcfg_launcher.log
            h.lib.harness_seen_reset(1)
            h.lib.harness_seen_add(b"CUSA70001")
            log = sb.root / "data" / "vcfg_launcher.log"
            h.lib.harness_set_log(str(log).encode("utf-8"))
            (sb.goldhen / "plugins.ini").write_text(old_ini, encoding="utf-8")
            assert h.lib.harness_do_ini(ctypes.byref(sb.app), 1) == 0
            h.lib.harness_set_log(None)
            text = log.read_text(encoding="utf-8")
            assert "plugins.ini: CUSA08519 UNMAPPED (fg off)\n" in text, text
            assert "plugins.ini: CUSA70002 UNMAPPED (not installed)\n" in text, text
            assert "[CUSA70001]" in (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
        finally:
            h.lib.harness_set_log(None)
            h.lib.harness_seen_reset(0)

        # GAMES tab: the FG-off title says its plugin will not load
        idx = next(i for i in range(sb.app.ngames) if sb.app.games[i].id == b"CUSA08519")
        sb.app.sel = idx
        assert "FG OFF/NO PLUGIN" in h.draw_screen(sb.app, TAB_GAMES, 0, 0)
        assert "NATIVE, PLUGIN NOT LOADED" in h.draw_screen(sb.app, TAB_GAMES, 1, 0)
        # a testing title (no plugin mapped) does not claim 60 IF THE GAME MAKES 30 on its detail panel, even with FG on
        sb.app.games[idx].testing = 1
        sb.app.games[idx].s.fg = 1
        d = h.draw_screen(sb.app, TAB_GAMES, 1, 0)
        assert "NATIVE, PLUGIN NOT LOADED" in d and "THE GAME MAKES 30" not in d, d
        sb.app.games[idx].testing = 0
        assert "IF THE GAME MAKES 30" in h.draw_screen(sb.app, TAB_GAMES, 1, 0)

    _check_card_labels_fit()


def _check_card_labels_fit() -> None:
    """Every status label of a GAMES card fits left of the 30/60 number, measured with the real fonts and ui.c."""
    import re
    app_src = APP_C.read_text(encoding="utf-8")
    card = app_src[app_src.index("static void draw_card("):app_src.index("static void draw_games(")]
    assert "int p = 22" in card and "w = 403" in app_src, "card geometry changed: update this check"
    labels = sorted(set(re.findall(r'cat\(lab, "([^"]+)"\)', card)))
    assert "FG OFF/NO PLUGIN" in labels, labels
    num, *widths = _real_widths(("InterDisplay-Medium.ttf", 80, -3, "30"), *(("JetBrainsMono-Medium.ttf", 25, 1, x) for x in labels))
    room = 403 - 2 * 22 - num - 8   # card width, both paddings, the number, a gap
    for lab, wid in zip(labels, widths):
        assert wid <= room, f"card label {lab!r} is {wid} px, only {room} px fit"


def test_plugin_tab_texts_fit(h: LauncherHarness) -> None:
    """04 PLUGIN draws its lines, the status line and the footer without a limit: each has to end inside the screen."""
    import re
    app_src, main_src = APP_C.read_text(encoding="utf-8"), MAIN_C.read_text(encoding="utf-8")
    assert "#define M 77 " in app_src and "face_init(&fonts.title, text, 37, &arena)" in main_src and "face_init(&fonts.mono, mono, 25, &arena)" in main_src
    tab = app_src[app_src.index("static void draw_install("):app_src.index("// ---- beta tab")]
    lines = re.findall(r'draw_text\(c, &f->title, M, ly[^"]*"([^"]+)"', tab)
    assert len(lines) == 4 and any("Square twice" in x for x in lines), lines
    inp = app_src[app_src.index("    if (a->tab == TAB_INSTALL) {\n        if (b & PAD_R2)"):]
    states = re.findall(r'cat\(a->status, "([^"]+)"\)', inp[:inp.index("return ACT_REPORT;")])
    off = main_src[main_src.index("static void do_turn_off("):main_src.index("// ---- 05 CHECK-UP: clean-up and installation")]
    logged = re.findall(r'"([A-Z][^"]{10,})"', "\n".join(x.split("//")[0] for x in off.splitlines()))
    assert len(states) == 3 and len(logged) == 4, (states, logged)
    assert all(len(t) < 128 for t in states) and all(len(t) < 96 for t in logged), (states, logged)   # App.status, a line of App.log
    states += logged
    texts = [("Inter-Medium.ttf", 37, 0, x) for x in lines] + [("JetBrainsMono-Medium.ttf", 25, 1, x) for x in states]
    for (_, _, _, t), wid in zip(texts, _real_widths(*texts)):
        assert wid <= 1920 - 2 * 77, f"{t!r} is {wid} px wide"
    a, b = _real_widths(("JetBrainsMono-Medium.ttf", 25, 1, "TURN ON"), ("JetBrainsMono-Medium.ttf", 25, 1, "INSTALL"))
    assert a <= b, "the footer gets wider while off"


def _real_widths(*texts: tuple[str, int, int, str]) -> list[int]:
    """Widths in px of (font file, size, tracking, text), measured with the real fonts and ui.c."""
    fonts = ROOT / "launcher" / "assets" / "fonts"
    with tempfile.TemporaryDirectory(prefix="vcfg_tw_") as td:
        c = Path(td) / "tw.c"
        c.write_text(
            '#include <stdio.h>\n#include <stdlib.h>\n#include "ui.h"\n'
            "static unsigned char *rd(const char *p) { FILE *f = fopen(p, \"rb\"); if (!f) return 0; fseek(f, 0, 2);"
            " long n = ftell(f); rewind(f); unsigned char *b = malloc((size_t)n);"
            " if (fread(b, 1, (size_t)n, f) != (size_t)n) b = 0; fclose(f); return b; }\n"
            "int main(int argc, char **argv) { char *mem = malloc(8 << 20);\n"
            " for (int i = 1; i + 3 < argc; i += 4) { Arena ar = { mem, 8 << 20, 0 }; Face f; unsigned char *d = rd(argv[i]);\n"
            "  if (!d || !face_init(&f, d, atoi(argv[i + 1]), &ar)) return 2;\n"
            '  printf("%d\\n", text_width(&f, argv[i + 3], atoi(argv[i + 2]))); free(d); }\n return 0; }\n',
            encoding="utf-8")
        exe = Path(td) / ("tw.exe" if os.name == "nt" else "tw")
        cmd = [_find_clang(), "-O1", "-w", "-I", str(ROOT / "launcher" / "src"), str(c), str(ROOT / "launcher" / "src" / "ui.c"), "-o", str(exe)]
        if os.name == "nt":
            cmd += ["--target=x86_64-pc-windows-msvc", "-D_CRT_SECURE_NO_WARNINGS"]
        else:
            cmd += ["-lm"]
        subprocess.run(cmd, check=True)
        args = [x for f, size, track, t in texts for x in (str(fonts / f), str(size), str(track), t)]
        out = subprocess.run([str(exe), *args], check=True, capture_output=True, text=True).stdout.split()
    assert len(out) == len(texts), out
    return [int(x) for x in out]


def test_beta_upload_retry_eagain_partial_progress_and_archive_pruning(h: LauncherHarness) -> None:
    """Verify:
    1. Archive shrinking keeps only the latest-session profile-*.bin, keeps ALL evpack-* files,
       excludes .old/.prev/.bak/.tmp/scan_raw_*, omits legacy scan_0.txt when scan-CUSA*.txt exists,
       deduplicates large (>= 8 KB) content-identical non-evpack files, and middle-truncates >2 MB text logs.
    2. Upload loop keeps O_NONBLOCK enabled, retries cleanly across partial send() chunks, EAGAIN, and EINTR,
       reads fragmented HTTP responses, and emits monotonic SENDING % progress frames up to 100%.
    3. Permanent socket stall aborts cleanly with NET ERR -8 once the 180 s overall deadline expires.
    """
    import io
    import re
    import zipfile

    with Sandbox(h) as sb:
        t_now = 1_760_000_000
        # Latest session is CUSA00207 at t_now
        p_probe = sb.write_cfg("probe.log", "VCFG boot CUSA00207 v2.37\n" + ("frame ok\n" * 64))
        os.utime(p_probe, (t_now, t_now))

        # Stale profile from an older CUSA05571 session (2 hours older) -> must be excluded
        p_prof_old1 = sb.write_cfg("profile-CUSA05571-04.06.bin", b"\xAA\x55\x11\x22" * 4096)
        os.utime(p_prof_old1, (t_now - 7200, t_now - 7200))

        # Older profile from an earlier CUSA00207 run (1 hour older) -> must be excluded
        p_prof_old2 = sb.write_cfg("profile-CUSA00207-01.00.bin", b"\xBB\x66\x33\x44" * 4096)
        os.utime(p_prof_old2, (t_now - 3600, t_now - 3600))

        # Latest-session profile -> must be KEPT
        p_prof_cur = sb.write_cfg("profile-CUSA00207-01.09.bin", os.urandom(24576))
        os.utime(p_prof_cur, (t_now, t_now))

        # Both older and current evpack-*.bin files -> ALL evpack files must be KEPT (even if identical)
        ev_payload = os.urandom(16384)
        p_ev1 = sb.write_cfg("evpack-CUSA05571-00.38-good.bin", ev_payload)
        os.utime(p_ev1, (t_now - 7200, t_now - 7200))
        p_ev2 = sb.write_cfg("evpack-CUSA00207-01.05-turn.bin", ev_payload)
        os.utime(p_ev2, (t_now, t_now))

        # Named scan + legacy scan_0.txt duplicate + raw/temp/.old/.bak files
        p_scan = sb.write_cfg("scan-CUSA00207.txt", "scan CUSA00207 ok\n" * 40)
        os.utime(p_scan, (t_now, t_now))
        sb.write_cfg("scan_0.txt", "legacy duplicate scan\n" * 40)
        sb.write_cfg("scan_raw_0.bin", b"\x77" * 2048)
        sb.write_cfg("trace-CUSA00207.old", "old trace\n")
        sb.write_cfg("boot-CUSA00207.txt.bak", "bak boot\n")
        sb.write_cfg("evpack-CUSA00207.tmp", b"\x00" * 512)

        # Two large (>= 8 KB) content-identical non-evpack diagnostic files -> second copy deduplicated
        dup_blob = ("gvw CUSA00207 block line 0123456789\n" * 350).encode("utf-8")
        assert len(dup_blob) >= 8192
        sb.write_cfg("gvw-CUSA00207-a.txt", dup_blob)
        sb.write_cfg("gvw-CUSA00207-dup.txt", dup_blob)

        # Oversized >2 MB text log -> truncated to <= 2 MB with middle marker
        big_log = ("HEAD_MARKER\n" + ("repeated diagnostic line 1234567890\n" * 65000) + "TAIL_MARKER\n")
        assert len(big_log) > (2 << 20)
        p_big = sb.write_cfg("voutrace-CUSA00207.log", big_log)
        os.utime(p_big, (t_now, t_now))

        # Configure flaky slow uplink: tiny 193-byte send chunks, EAGAIN every 3rd call, EINTR every 5th call,
        # fragmented 5-byte HTTP response chunks.
        h.lib.harness_mock_net_reset(
            193,
            3,
            5,
            0,
            40,
            5,
            b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nOK #deadbeef\n",
        )
        h.lib.harness_do_beta_send(ctypes.byref(sb.app))

        assert h.lib.harness_net_nonblock_set() == 1, "Socket must remain O_NONBLOCK during upload"
        assert sb.app.beta_state == 1, f"Expected beta_state==1, got {sb.app.beta_state} ({sb.app.beta_msg!r})"
        assert b"#deadbeef" in sb.app.beta_msg, sb.app.beta_msg
        assert b"SENT OK (#deadbeef)" in sb.app.status, sb.app.status

        # Inspect UI progress frames captured by present()
        prog_raw = h.lib.harness_prog_log()
        prog_text = prog_raw.decode("utf-8", errors="replace") if prog_raw else ""
        lines = [ln for ln in prog_text.splitlines() if ln.strip()]
        assert lines and lines[0].startswith("PACKING... |"), prog_text
        pcts = [int(m.group(1)) for ln in lines for m in [re.match(r"^SENDING (\d+)% \|", ln)] if m]
        assert len(pcts) >= 5, f"Expected multiple progress updates, got {pcts} in:\n{prog_text}"
        assert pcts[0] == 0 and pcts[-1] == 100, f"Expected 0%..100% progress, got {pcts}"
        assert pcts == sorted(pcts), f"Progress percentages must be non-decreasing: {pcts}"

        # Verify transmitted HTTP request and Deflate .zip archive contents
        tx_len = h.lib.harness_tx_len()
        tx_ptr = h.lib.harness_tx_data()
        assert tx_len > 0 and tx_ptr
        tx_bytes = ctypes.string_at(tx_ptr, tx_len)
        hdr_end = tx_bytes.find(b"\r\n\r\n")
        assert hdr_end > 0, tx_bytes[:256]
        hdr_text = tx_bytes[:hdr_end].decode("utf-8", errors="replace")
        body_bytes = tx_bytes[hdr_end + 4 :]
        assert f"Content-Length: {len(body_bytes)}\r\n" in hdr_text, hdr_text

        with zipfile.ZipFile(io.BytesIO(body_bytes), "r") as zf:
            assert zf.testzip() is None
            members = set(zf.namelist())
            assert "profile-CUSA00207-01.09.bin" in members, members
            assert "profile-CUSA05571-04.06.bin" not in members, members
            assert "profile-CUSA00207-01.00.bin" not in members, members
            assert "evpack-CUSA05571-00.38-good.bin" in members, members
            assert "evpack-CUSA00207-01.05-turn.bin" in members, members
            assert "scan-CUSA00207.txt" in members, members
            assert "scan_0.txt" not in members, members
            assert "scan_raw_0.bin" not in members, members
            assert "trace-CUSA00207.old" not in members, members
            assert "boot-CUSA00207.txt.bak" not in members, members
            assert "evpack-CUSA00207.tmp" not in members, members
            assert "gvw-CUSA00207-a.txt" in members, members
            assert "gvw-CUSA00207-dup.txt" not in members, members
            vou = zf.read("voutrace-CUSA00207.log").decode("utf-8").replace("\r\n", "\n")
            assert len(vou.encode("utf-8")) <= (2 << 20) + 128
            assert vou.startswith("HEAD_MARKER\n") and vou.endswith("TAIL_MARKER\n"), (vou[:40], vou[-40:])
            assert "...[TRUNCATED REPEATED LOG MIDDLE]..." in vou

        # Verify 180 s overall deadline when socket send buffer stalls permanently mid-body on EAGAIN
        h.lib.harness_mock_net_reset(2048, 0, 0, 3, 1000, 0, b"")
        h.lib.harness_do_beta_send(ctypes.byref(sb.app))
        elapsed_ms = h.lib.harness_net_elapsed_ms()
        assert sb.app.beta_state == -1, sb.app.beta_state
        assert sb.app.beta_msg == b"NET ERR -8", sb.app.beta_msg
        assert 180_000 <= elapsed_ms <= 183_000, f"Expected 180s overall deadline, got {elapsed_ms} ms"


def test_file_times_as_the_console_gives_them(h: LauncherHarness) -> None:
    """The harness's stat() reads as on the console through the toolchain's struct (no time, blocks for the size); file_stat has the real bytes.
    What hangs on file times: an old crash report clears after a later good start, R3 then keeps what works, the log archive has the profile of the
    game played last even when that session was long."""
    import zipfile

    t0 = 1_760_000_000
    with Sandbox(h) as sb:
        cid = "CUSA06548"
        g = sb.select_game(cid, experimental=False)

        def put(name: str, text: str | bytes, t: int) -> None:
            os.utime(sb.write_cfg(name, text), (t, t))

        def crash_is_live() -> int:
            h.lib.harness_refresh_dev_status(ctypes.byref(g))
            return g.dev.has_crash

        good = f"0.00 [BOOT] 0.00 s (+0.00 s): plugin_load enter: {cid} v2.38 (classic-3buf)\n  9.0 [t:1 f:600] LADDER step 2\n"
        put(f"crash-{cid}.txt", f"==== VCFG CRASH REPORT v2.38 ({cid}, classic-3buf) ====\nsignal 11\n", t0)
        put(f"trace-{cid}.txt", good, t0 + 3)
        assert crash_is_live() == 1, "the crashing start's own trace, flushed a moment later, is no proof"
        put(f"trace-{cid}.txt", good, t0 + 600)
        assert crash_is_live() == 0, "a later start past frame 120 makes the crash old news"
        put(f"trace-{cid}.txt", good.replace("f:600] LADDER step 2", "f:60] still loading"), t0 + 600)
        assert crash_is_live() == 1, "a start that did not get far proves nothing"
        put(f"trace-{cid}.txt", good, t0 - 600)
        assert crash_is_live() == 1, "a good start before the crash proves nothing"

        # the size in the app log is the file's, not its number of blocks
        for prx in ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx"):
            (sb.root / "app0" / "plugins" / prx).write_bytes(b"\x4f" * (300 << 10))
        h.lib.harness_do_install(ctypes.byref(sb.app))
        logs = b"\n".join(bytes(x.value if hasattr(x, "value") else x) for x in sb.app.log)
        assert b"(300 KB)" in logs, logs

    with Sandbox(h) as sb:   # a session of three hours: the profile was written in its first minutes; another game's is younger than that
        for name, text, t in (("probe.log", "VCFG boot CUSA00207 v2.38\n" + "frame ok\n" * 64, t0), ("scan-CUSA00207.txt", "scan ok\n" * 40, t0),
                              ("profile-CUSA00207-01.09.bin", b"\x01" * 4096, t0 - 10800), ("profile-CUSA00207-01.00.bin", b"\x02" * 4096, t0 - 90000),
                              ("profile-CUSA08519-01.00.bin", b"\x03" * 4096, t0 - 7200)):
            os.utime(sb.write_cfg(name, text), (t, t))
        diag, csv, name = ctypes.c_int(0), ctypes.create_string_buffer(512), ctypes.create_string_buffer(256)
        rc = h.lib.harness_build_beta_zip(b"a1b2c3d4", b"/data/a.zip", ctypes.byref(diag), csv, 512, name, 256)
        assert rc == 0, rc
        out = sb.root / "data" / "a.zip"
        members = {m for m in zipfile.ZipFile(out).namelist() if m.startswith("profile-")}
        assert members == {"profile-CUSA00207-01.09.bin"}, members


def test_lost_ini_lines_are_repaired_without_an_install(h: LauncherHarness) -> None:
    """Our lines gone or changed in plugins.ini (another program wrote the file, "=true" behind the path) while the plugin files are right: the next start
    writes the lines and writes no plugin file again."""
    P = "/data/GoldHEN/plugins/"
    cid = "CUSA08519"
    with Sandbox(h) as sb:
        try:
            def start() -> App:
                sb.app = App()
                h.lib.harness_init_app(ctypes.byref(sb.app))
                sb.app.ngames = 0
                sb.select_game(cid, experimental=False)
                h.lib.harness_seen_reset(1)
                h.lib.harness_seen_add(cid.encode())
                h.lib.harness_startup(ctypes.byref(sb.app))
                return sb.app

            app = start()
            h.lib.harness_dispatch_act(ctypes.byref(app), ACT_SAVE)
            ini = sb.goldhen / "plugins.ini"
            line = f"[{cid}]\n{P}vcfg_classic51.prx\n"
            assert ini.read_text(encoding="utf-8") == line
            stamp = {p.name: p.stat().st_mtime_ns for p in (sb.goldhen / "plugins").iterdir()}
            foreign = f"[default]\n{P}game_patch.prx\n"
            for text in (line.replace(".prx", ".prx=true"), foreign, foreign + line.replace(cid, "default"), f"{foreign}[{cid}]\n;{P}vcfg_classic51.prx\n", None):
                if text is None:
                    ini.unlink()
                else:
                    ini.write_text(text, encoding="utf-8")
                assert h.lib.harness_plugin_state() == 3, text
                app = start()
                now = ini.read_text(encoding="utf-8")
                assert now == (foreign if text and foreign in text else "") + line, (text, now)
                assert app.plugin_state == 1, text
                assert stamp == {p.name: p.stat().st_mtime_ns for p in (sb.goldhen / "plugins").iterdir()}, "the plugin files were written again"
            (sb.goldhen / "plugins" / "vcfg16.prx").write_bytes(b"damaged")
            ini.write_text(foreign, encoding="utf-8")
            assert h.lib.harness_plugin_state() == 2, "a wrong file is still a reason to install"
        finally:
            h.lib.harness_seen_reset(0)


def main() -> int:
    h = LauncherHarness()
    try:
        test_harness_baseline(h)
        test_app_keeps_the_games_menu_settings(h)
        test_save_keeps_safe_mode_of_games_not_switched_on(h)
        test_square_on_plugin_tab_asks_twice(h)
        test_failed_save_leaves_the_old_file(h)
        test_endpoint_line_fits_the_longest_host(h)
        test_plugins_ini_foreign_sections_are_never_split_or_cut(h)
        test_unreadable_plugins_ini_is_not_replaced(h)
        test_a_fault_in_another_plugin_is_named(h)
        test_uninstall_and_plugins_ini_preserves_logs_and_foreign_plugins(h)
        test_turned_off_banner_and_no_save_while_off(h)
        test_turn_off_keeps_everything_and_cross_brings_it_back(h)
        test_plugin_tab_texts_fit(h)
        test_wipe_leaves_a_report_that_can_still_be_sent(h)
        test_a_failed_scan_forgets_no_choice(h)
        test_backups_of_plugins_ini_are_five_at_most(h)
        test_debug_log_off_survives_the_next_start(h)
        test_auto_preserves_post_mid_3(h)
        test_do_install_clears_t4_markers_while_normal_startup_keeps_them(h)
        test_summarize_strips_trailing_spaces_on_tracelite_header(h)
        test_options_effective_inert_does_not_false_positive_summarize(h)
        test_default_mapping_all_games_and_beta_zip_server_roundtrip(h)
        test_plugins_ini_unmap_is_logged_and_undetected_titles_kept(h)
        test_plugins_ini_holds_only_games_of_this_console(h)
        test_beta_upload_retry_eagain_partial_progress_and_archive_pruning(h)
        test_file_times_as_the_console_gives_them(h)
        test_lost_ini_lines_are_repaired_without_an_install(h)
    finally:
        h.close()
    print("OK: launcher test harness checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
