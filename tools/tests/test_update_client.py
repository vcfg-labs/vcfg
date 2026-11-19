#!/usr/bin/env python3
"""Comprehensive host test suite for the VCFG beta self-update client state machine,
real Monocypher Ed25519 verification, adversarial HTTP/manifest attacks, atomic switch,
power-loss fault injection, confirmation/rollback, EN/RU UI, and ASan+UBSan fuzzing.

Compiles the real C sources (launcher/src/update_client.c, update_crypto.c, app.c, ui.c,
launcher/third_party/monocypher.c, monocypher-ed25519.c) with LLVM clang + ASan/UBSan
and drives them end-to-end against real loopback TCP/HTTP servers on 127.0.0.1 and
isolated filesystem sandboxes (ZERO external network, ZERO console access).
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "build" / "tests" / "update_client_host"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(CFG["llvm_bin"])
sys.path.insert(0, str(ROOT / "tools" / "update"))
import keygen  # noqa: E402
import publish as pub  # noqa: E402

FSELF = bytes.fromhex("4f153d1d00010112")
FILES = ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx")
LAUNCHER_BUILD = 1795000000

# Status / enum constants matching launcher/src/update_client.h
VCFG_UPD_OK = 0
VCFG_UPD_NO_UPDATE = 1
VCFG_UPD_AVAILABLE = 2
VCFG_UPD_NEEDS_NEW_PKG = 3
VCFG_UPD_DEV_ACTIVE = 4
VCFG_UPD_ERR_NET = -1
VCFG_UPD_ERR_HTTP = -2
VCFG_UPD_ERR_TRUNCATED = -3
VCFG_UPD_ERR_TOO_LARGE = -4
VCFG_UPD_ERR_BAD_SIG = -5
VCFG_UPD_ERR_NO_CRYPTO = -6
VCFG_UPD_ERR_UNCONFIGURED_KEY = -7
VCFG_UPD_ERR_BAD_MANIFEST = -8
VCFG_UPD_ERR_REPLAY = -9
VCFG_UPD_ERR_BAD_SEQ = -10
VCFG_UPD_ERR_HASH_MISMATCH = -11
VCFG_UPD_ERR_BAD_FSELF = -12
VCFG_UPD_ERR_DISK_FULL = -13
VCFG_UPD_ERR_FS = -14
VCFG_UPD_ERR_FAULT_ABORT = -15

VCFG_UPD_REC_NONE = 0
VCFG_UPD_REC_ROLLED_BACK_OLD = 1
VCFG_UPD_REC_COMPLETED_NEW = 2
VCFG_UPD_REC_COMPLETED_ROLLBACK = 3
VCFG_UPD_REC_NEED_PKG_REINSTALL = 4

VCFG_UPD_PEND_NONE = 0
VCFG_UPD_PEND_CONFIRMED = 1
VCFG_UPD_PEND_WAITING = 2
VCFG_UPD_PEND_ROLLED_BACK_CRASH = 3
VCFG_UPD_PEND_ROLLED_BACK_TIMEOUT = 4
VCFG_UPD_PEND_NEED_PKG_REINSTALL = 5
VCFG_UPD_PEND_CLEARED_NEW_PKG = 6

PAD_CIRCLE = 0x2000
PAD_CROSS = 0x4000
PAD_SQUARE = 0x8000
PAD_TRIANGLE = 0x1000

ACT_UPDATE_CHECK = 13
ACT_UPDATE_INSTALL = 14
ACT_UPDATE_DECLINE = 15
ACT_UPDATE_NEVER = 16
ACT_UPDATE_TOGGLE_NEVER = 17


C_WRAPPER = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "update_keys.h"
#include "update_client.h"
#include "update_sha256.h"
#include "app.h"

#define DLLEXPORT __declspec(dllexport)

typedef int (*PyFsOpFn)(const char *op, const char *a, const char *b);
typedef int (*PyWriteLimitFn)(const char *path, size_t nbytes);

typedef struct {
    PyFsOpFn       fs_op_fn;
    PyWriteLimitFn write_limit_fn;
} HostCtx;

static int wrap_fs_op(void *ctx, const char *op, const char *a, const char *b)
{
    HostCtx *hc = (HostCtx *)ctx;
    if (!hc || !hc->fs_op_fn) return 0;
    return hc->fs_op_fn(op, a ? a : "", b ? b : "");
}

static int wrap_write_limit(void *ctx, const char *path, size_t nbytes)
{
    HostCtx *hc = (HostCtx *)ctx;
    if (!hc || !hc->write_limit_fn) return 0;
    return hc->write_limit_fn(path ? path : "", nbytes);
}

DLLEXPORT int host_keys_configured(void)
{
    return vcfg_update_keys_configured(k_update_pk_primary, k_update_pk_next);
}

DLLEXPORT void host_sha256_hex(const uint8_t *data, size_t len, size_t chunk_sz, char out_hex[65])
{
    VcfgSha256Ctx ctx;
    vcfg_sha256_init(&ctx);
    if (chunk_sz == 0) {
        vcfg_sha256_update(&ctx, data, len);
    } else {
        size_t off = 0;
        while (off < len) {
            size_t n = (len - off > chunk_sz) ? chunk_sz : (len - off);
            vcfg_sha256_update(&ctx, data + off, n);
            off += n;
        }
    }
    uint8_t dg[32];
    vcfg_sha256_final(&ctx, dg);
    vcfg_sha256_to_hex(dg, out_hex);
}

static VcfgUpdManifest g_last_manifest;

/* Uses compiled-in k_update_pk_primary / k_update_pk_next from update_keys.h and REAL Monocypher Ed25519! */
DLLEXPORT int host_check_remote(const char *plug_dir, const char *cfg_dir,
                                const char *host, int port, const char *base_path,
                                uint64_t build, uint64_t pkg_seq,
                                int dev_active, int timeout_override_sec,
                                int *out_slot, char *out_ver, size_t ver_cap)
{
    VcfgUpdateEnv env = {
        plug_dir, cfg_dir, host, port, base_path, build, pkg_seq,
        k_update_pk_primary, k_update_pk_next
    };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.http_timeout_override_sec = timeout_override_sec;
    memset(&g_last_manifest, 0, sizeof(g_last_manifest));
    int rc = vcfg_update_check_remote(&env, &ops, dev_active, &g_last_manifest, out_slot);
    if (out_ver && ver_cap) snprintf(out_ver, ver_cap, "%s", g_last_manifest.version);
    return rc;
}

DLLEXPORT int host_check_remote_keys(const char *plug_dir, const char *cfg_dir,
                                     const char *host, int port, const char *base_path,
                                     uint64_t build, uint64_t pkg_seq,
                                     const uint8_t *pk0, const uint8_t *pk1,
                                     int dev_active, int timeout_override_sec,
                                     int *out_slot, char *out_ver, size_t ver_cap)
{
    VcfgUpdateEnv env = {
        plug_dir, cfg_dir, host, port, base_path, build, pkg_seq, pk0, pk1
    };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.http_timeout_override_sec = timeout_override_sec;
    memset(&g_last_manifest, 0, sizeof(g_last_manifest));
    int rc = vcfg_update_check_remote(&env, &ops, dev_active, &g_last_manifest, out_slot);
    if (out_ver && ver_cap) snprintf(out_ver, ver_cap, "%s", g_last_manifest.version);
    return rc;
}

DLLEXPORT int host_parse_manifest_raw(const uint8_t *buf, size_t len)
{
    VcfgUpdManifest m;
    return vcfg_update_parse_manifest(buf, len, &m);
}

DLLEXPORT int host_apply_last(const char *plug_dir, const char *cfg_dir,
                              const char *host, int port, const char *base_path,
                              uint64_t build, uint64_t pkg_seq,
                              int timeout_override_sec,
                              PyFsOpFn fs_op_fn, PyWriteLimitFn wl_fn)
{
    VcfgUpdateEnv env = {
        plug_dir, cfg_dir, host, port, base_path, build, pkg_seq,
        k_update_pk_primary, k_update_pk_next
    };
    HostCtx hc = { fs_op_fn, wl_fn };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.ctx = &hc;
    ops.on_fs_op = fs_op_fn ? wrap_fs_op : NULL;
    ops.on_write_limit = wl_fn ? wrap_write_limit : NULL;
    ops.http_timeout_override_sec = timeout_override_sec;
    return vcfg_update_apply(&env, &ops, &g_last_manifest);
}

DLLEXPORT int host_recover_txn(const char *plug_dir, const char *cfg_dir,
                               uint64_t build, uint64_t pkg_seq,
                               PyFsOpFn fs_op_fn, char *out_msg, size_t msg_cap)
{
    VcfgUpdateEnv env = { plug_dir, cfg_dir, NULL, 80, "/vcfg/beta", build, pkg_seq, NULL, NULL };
    HostCtx hc = { fs_op_fn, NULL };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.ctx = &hc;
    ops.on_fs_op = fs_op_fn ? wrap_fs_op : NULL;
    return vcfg_update_recover_txn(&env, &ops, out_msg, msg_cap);
}

DLLEXPORT int host_check_pending(const char *plug_dir, const char *cfg_dir,
                                 uint64_t build, uint64_t pkg_seq,
                                 PyFsOpFn fs_op_fn, char *out_ver, size_t ver_cap)
{
    VcfgUpdateEnv env = { plug_dir, cfg_dir, NULL, 80, "/vcfg/beta", build, pkg_seq, NULL, NULL };
    HostCtx hc = { fs_op_fn, NULL };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.ctx = &hc;
    ops.on_fs_op = fs_op_fn ? wrap_fs_op : NULL;
    return vcfg_update_check_pending(&env, &ops, out_ver, ver_cap);
}

DLLEXPORT int host_active_set_ok(const char *plug_dir, const char *cfg_dir,
                                 uint64_t build, uint64_t pkg_seq)
{
    VcfgUpdateEnv env = { plug_dir, cfg_dir, NULL, 80, "/vcfg/beta", build, pkg_seq, NULL, NULL };
    return vcfg_update_active_set_ok(&env);
}

DLLEXPORT int host_get_state_summary(const char *cfg_dir, uint64_t *out_seq, int *out_never,
                                     int *out_nbad, uint64_t *out_bad0)
{
    VcfgUpdState st;
    int ok = vcfg_update_load_state(cfg_dir, &st);
    if (out_seq) *out_seq = st.installed_seq;
    if (out_never) *out_never = st.never_check;
    if (out_nbad) *out_nbad = st.n_bad_seqs;
    if (out_bad0) *out_bad0 = st.n_bad_seqs > 0 ? st.bad_seqs[0] : 0;
    return ok;
}

DLLEXPORT int host_set_never_check(const char *plug_dir, const char *cfg_dir,
                                   uint64_t build, uint64_t pkg_seq, int never)
{
    VcfgUpdateEnv env = { plug_dir, cfg_dir, NULL, 80, "/vcfg/beta", build, pkg_seq, NULL, NULL };
    VcfgUpdState st;
    vcfg_update_load_state(cfg_dir, &st);
    st.never_check = never ? 1 : 0;
    return vcfg_update_save_state(&env, NULL, &st);
}

/* UI test helper: renders update prompt & TAB_BETA in EN and RU with real TTFs and checks input actions */
static uint8_t *load_ttf(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END); long n = ftell(f); rewind(f);
    uint8_t *b = (uint8_t *)malloc((size_t)n);
    if (b && fread(b, 1, (size_t)n, f) != (size_t)n) { free(b); b = NULL; }
    fclose(f);
    return b;
}

DLLEXPORT int host_test_ui_en_ru(const char *fonts_dir)
{
    char p1[320], p2[320], p3[320];
    snprintf(p1, sizeof(p1), "%s/InterDisplay-Medium.ttf", fonts_dir);
    snprintf(p2, sizeof(p2), "%s/Inter-Medium.ttf", fonts_dir);
    snprintf(p3, sizeof(p3), "%s/JetBrainsMono-Medium.ttf", fonts_dir);
    uint8_t *f1 = load_ttf(p1), *f2 = load_ttf(p2), *f3 = load_ttf(p3);
    uint8_t *mem = (uint8_t *)malloc(16u << 20);
    uint32_t *px = (uint32_t *)malloc(1920u * 1080u * 4u);
    if (!f1 || !f2 || !f3 || !mem || !px) return -1;

    Arena ar = { mem, 16u << 20, 0 };
    Fonts fonts;
    if (!face_init(&fonts.logo, f1, 124, &ar) || !face_init(&fonts.title, f2, 37, &ar) ||
        !face_init(&fonts.mono, f3, 25, &ar) || !face_init(&fonts.num, f1, 80, &ar) ||
        !face_init(&fonts.big, f1, 150, &ar)) return -2;

    App *a = (App *)calloc(1, sizeof(App));
    a->f = &fonts;
    a->dark_theme = 1;
    snprintf(a->version, sizeof(a->version), "2.37-beta15");
    snprintf(a->upd_cur_ver, sizeof(a->upd_cur_ver), "2.37-beta15");
    snprintf(a->upd_new_ver, sizeof(a->upd_new_ver), "2.37-beta16");
    a->upd_size_kb = 7420;
    snprintf(a->upd_changelog_en, sizeof(a->upd_changelog_en), "Faster frame pacing and rollback safety");
    snprintf(a->upd_changelog_ru, sizeof(a->upd_changelog_ru), "Быстрый темп кадров и надежный автооткат");

    Canvas c = { px, 1920, 1080, 1920 };
    for (int lang = 0; lang <= 1; lang++) {
        a->lang = lang;
        a->upd_prompt = 1; a->upd_busy = 0;
        memset(px, 0, 1920u * 1080u * 4u);
        app_draw(&c, a);
        int non_bg = 0;
        for (size_t i = 0; i < 1920u * 1080u; i += 97) if (px[i] != 0xFF0E1014u) non_bg++;
        if (non_bg < 500) return -10 - lang;

        if (app_input(a, PAD_CROSS) != ACT_UPDATE_INSTALL) return -20;
        if (!a->upd_prompt) return -21;
        if (app_input(a, PAD_CIRCLE) != ACT_UPDATE_DECLINE || a->upd_prompt != 0) return -22;
        a->upd_prompt = 1; a->update_never_check = 0;
        if (app_input(a, PAD_SQUARE) != ACT_UPDATE_NEVER || a->upd_prompt != 0 || a->update_never_check != 1) return -23;

        a->upd_busy = 1; a->upd_pct = 55;
        snprintf(a->upd_msg, sizeof(a->upd_msg), lang ? "ЗАГРУЗКА ПЛАГИНОВ... 55%%" : "DOWNLOADING PLUGINS... 55%%");
        app_draw(&c, a);
        if (app_input(a, PAD_CROSS) != ACT_NONE) return -24;
        a->upd_busy = 0;

        a->tab = TAB_BETA;
        app_draw(&c, a);
        if (app_input(a, PAD_TRIANGLE) != ACT_UPDATE_CHECK) return -25;
        if (app_input(a, PAD_SQUARE) != ACT_UPDATE_TOGGLE_NEVER) return -26;
    }

    free(a); free(px); free(mem); free(f1); free(f2); free(f3);
    return 0;
}
'''

C_NO_CRYPTO_TEST = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "update_client.h"

int main(int argc, char **argv)
{
    if (argc < 4) return 10;
    int port = atoi(argv[3]);
    uint8_t pk[32];
    memset(pk, 0x42, sizeof(pk));
    uint8_t z[32] = {0};
    if (vcfg_ed25519_is_available() != 0) return 11;
    if (vcfg_update_keys_configured(pk, z) != 0) return 12;
    VcfgUpdateEnv env = { argv[1], argv[2], "127.0.0.1", port, "/vcfg/beta", 1795000000ull, 0, pk, z };
    VcfgUpdManifest m;
    int slot = -1;
    int rc = vcfg_update_check_remote(&env, NULL, 0, &m, &slot);
    if (rc != VCFG_UPD_ERR_NO_CRYPTO) {
        fprintf(stderr, "Expected VCFG_UPD_ERR_NO_CRYPTO (-6), got %d\n", rc);
        return 13;
    }
    return 0;
}
'''

C_ZERO_KEY_TEST = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "update_keys.h"
#include "update_client.h"

int main(int argc, char **argv)
{
    if (argc < 4) return 20;
    int port = atoi(argv[3]);
    if (vcfg_ed25519_is_available() != 1) return 21;
    if (vcfg_update_keys_configured(k_update_pk_primary, k_update_pk_next) != 0) {
        fprintf(stderr, "Default all-zero update_keys.h MUST report keys_configured==0!\n");
        return 22;
    }
    VcfgUpdateEnv env = {
        argv[1], argv[2], "127.0.0.1", port, "/vcfg/beta", 1795000000ull, 0,
        k_update_pk_primary, k_update_pk_next
    };
    VcfgUpdManifest m;
    int slot = -1;
    int rc = vcfg_update_check_remote(&env, NULL, 0, &m, &slot);
    if (rc != VCFG_UPD_ERR_UNCONFIGURED_KEY) {
        fprintf(stderr, "Expected VCFG_UPD_ERR_UNCONFIGURED_KEY (-7), got %d\n", rc);
        return 23;
    }
    return 0;
}
'''

C_FUZZ_HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "update_client.h"

static uint64_t rng_state = 0x9e3779b97f4a7c15ull;
static uint64_t xorshift64(void)
{
    uint64_t x = rng_state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    rng_state = x;
    return x;
}

typedef struct {
    size_t cap;
    size_t got;
} CountSink;

static int count_sink_cb(void *ud, const uint8_t *data, size_t len)
{
    CountSink *cs = (CountSink *)ud;
    (void)data;
    if (len > cs->cap - cs->got) return VCFG_UPD_ERR_TOO_LARGE;
    cs->got += len;
    return 0;
}

static const char *k_seed_manifest =
    "{\n"
    "  \"schema\": \"vcfg-update-v1\",\n"
    "  \"channel\": \"beta\",\n"
    "  \"seq\": 1,\n"
    "  \"version\": \"2.37-beta16\",\n"
    "  \"min_launcher_build\": 1795000000,\n"
    "  \"changelog_en\": \"Faster pacing\",\n"
    "  \"changelog_ru\": \"Test\",\n"
    "  \"files\": [\n"
    "    {\"name\": \"vcfg16.prx\", \"size\": 1024, \"sha256\": \"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\"},\n"
    "    {\"name\": \"vcfg_classic51.prx\", \"size\": 2048, \"sha256\": \"fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210\"},\n"
    "    {\"name\": \"vcfg_alt_16.prx\", \"size\": 2048, \"sha256\": \"fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210\"}\n"
    "  ]\n"
    "}\n";

static const char *k_seed_http =
    "HTTP/1.1 200 OK\r\n"
    "Content-Length: 32\r\n"
    "Connection: close\r\n"
    "\r\n"
    "0123456789abcdef0123456789abcdef";

int main(void)
{
    const size_t N_MANIFEST = 100000;
    const size_t N_HTTP     = 100000;
    size_t seed_mlen = strlen(k_seed_manifest);
    size_t seed_hlen = strlen(k_seed_http);
    uint8_t *buf = (uint8_t *)malloc(20480);
    if (!buf) return 1;

    /* Sanity: seed manifest parses OK */
    VcfgUpdManifest m;
    if (vcfg_update_parse_manifest((const uint8_t *)k_seed_manifest, seed_mlen, &m) != VCFG_UPD_OK) {
        fprintf(stderr, "Seed manifest failed to parse!\n");
        return 2;
    }

    size_t man_ok = 0;
    for (size_t it = 0; it < N_MANIFEST; it++) {
        size_t len = 0;
        if (it < N_MANIFEST / 2) {
            /* Mutate valid seed manifest */
            memcpy(buf, k_seed_manifest, seed_mlen);
            len = seed_mlen;
            uint64_t mode = xorshift64() % 6;
            if (mode == 0) {
                /* 1..8 random byte flips */
                size_t nflips = 1 + (size_t)(xorshift64() % 8);
                for (size_t f = 0; f < nflips; f++) {
                    buf[xorshift64() % len] ^= (uint8_t)(1 + (xorshift64() % 255));
                }
            } else if (mode == 1) {
                /* Truncate */
                len = (size_t)(xorshift64() % (seed_mlen + 1));
            } else if (mode == 2) {
                /* Append random trailing bytes (including past 16384) */
                size_t extra = (it % 97 == 0) ? 16500 : (1 + (size_t)(xorshift64() % 64));
                if (len + extra > 20480) extra = 20480 - len;
                for (size_t k = 0; k < extra; k++) buf[len + k] = (uint8_t)xorshift64();
                len += extra;
            } else if (mode == 3) {
                /* Inject JSON specials / escapes / quotes / NUL / high bytes */
                static const uint8_t specials[] = { '"', '\\', '{', '}', '[', ']', ':', ',', '0', '9', '-', 'u', 0, 0x7f, 0xff };
                size_t n = 1 + (size_t)(xorshift64() % 12);
                for (size_t k = 0; k < n; k++) buf[xorshift64() % len] = specials[xorshift64() % sizeof(specials)];
            } else if (mode == 4) {
                /* Huge digits spliced into numbers */
                size_t pos = (size_t)(xorshift64() % len);
                size_t n = 1 + (size_t)(xorshift64() % 30);
                if (pos + n > 20480) n = 20480 - pos;
                memset(buf + pos, '9', n);
                if (pos + n > len) len = pos + n;
            } else {
                /* Deep nesting */
                size_t d = 1 + (size_t)(xorshift64() % 40);
                len = d * 2;
                for (size_t k = 0; k < d; k++) buf[k] = '{';
                for (size_t k = 0; k < d; k++) buf[d + k] = '}';
            }
        } else {
            /* Pure random bytes */
            len = (size_t)(xorshift64() % 512);
            for (size_t k = 0; k < len; k++) buf[k] = (uint8_t)xorshift64();
        }
        int rc = vcfg_update_parse_manifest(buf, len, &m);
        if (rc == VCFG_UPD_OK) {
            man_ok++;
            /* Invariant check on every accepted manifest */
            if (m.seq == 0 || m.min_launcher_build == 0 || strcmp(m.channel, "beta") != 0) {
                fprintf(stderr, "INVARIANT VIOLATION in parse_manifest at iter %zu\n", it);
                return 3;
            }
            for (int fi = 0; fi < VCFG_UPD_NFILES; fi++) {
                if (m.files[fi].size < VCFG_UPD_MIN_BLOB || m.files[fi].size > VCFG_UPD_MAX_BLOB ||
                    strcmp(m.files[fi].name, k_vcfg_upd_files[fi]) != 0) {
                    fprintf(stderr, "FILE INVARIANT VIOLATION at iter %zu\n", it);
                    return 4;
                }
            }
        }
    }

    size_t http_ok = 0;
    for (size_t it = 0; it < N_HTTP; it++) {
        size_t len = 0;
        if (it < N_HTTP / 2) {
            memcpy(buf, k_seed_http, seed_hlen);
            len = seed_hlen;
            uint64_t mode = xorshift64() % 5;
            if (mode == 0) {
                size_t n = 1 + (size_t)(xorshift64() % 8);
                for (size_t k = 0; k < n; k++) buf[xorshift64() % len] ^= (uint8_t)(1 + (xorshift64() % 255));
            } else if (mode == 1) {
                len = (size_t)(xorshift64() % (seed_hlen + 1));
            } else if (mode == 2) {
                /* Oversized headers > 4096 */
                len = 4200;
                memcpy(buf, "HTTP/1.1 200 OK\r\nX-Pad: ", 24);
                memset(buf + 24, 'A', len - 28);
                memcpy(buf + len - 4, "\r\n\r\n", 4);
            } else if (mode == 3) {
                /* Extra body bytes */
                size_t extra = 1 + (size_t)(xorshift64() % 256);
                for (size_t k = 0; k < extra; k++) buf[len + k] = (uint8_t)xorshift64();
                len += extra;
            } else {
                /* Random header injections */
                const char *hdrs[] = {
                    "HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\n\r\n",
                    "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n4\r\ntest\r\n0\r\n\r\n",
                    "HTTP/1.1 200 OK\r\nContent-Length: 10\r\nContent-Length: 20\r\n\r\n0123456789",
                    "HTTP/1.1 200 OK\r\nContent-Length: 9999999999999999999999999\r\n\r\n",
                    "HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 4\r\n\r\n1234",
                };
                const char *h = hdrs[xorshift64() % 5];
                len = strlen(h);
                memcpy(buf, h, len);
                buf[xorshift64() % len] ^= (uint8_t)(xorshift64() & 1 ? 0 : 0x20);
            }
        } else {
            len = (size_t)(xorshift64() % 512);
            for (size_t k = 0; k < len; k++) buf[k] = (uint8_t)xorshift64();
        }

        size_t max_b = (it % 7 == 0) ? 0 : (1 + (size_t)(xorshift64() % 128));
        CountSink cs = { max_b, 0 };
        VcfgHttpParser p;
        vcfg_update_http_parser_init(&p, max_b, count_sink_cb, &cs);
        int rc = VCFG_UPD_OK;
        size_t off = 0;
        while (off < len) {
            size_t step = 1 + (size_t)(xorshift64() % 17);
            if (step > len - off) step = len - off;
            rc = vcfg_update_http_parser_feed(&p, buf + off, step);
            if (rc != VCFG_UPD_OK) break;
            off += step;
        }
        if (rc == VCFG_UPD_OK) rc = vcfg_update_http_parser_finish(&p);
        if (cs.got > max_b || p.body_got > max_b || cs.got != p.body_got) {
            fprintf(stderr, "HTTP BOUND VIOLATION at iter %zu (got=%zu body=%zu max=%zu)\n",
                    it, cs.got, p.body_got, max_b);
            return 5;
        }
        if (rc == VCFG_UPD_OK) {
            if (p.has_cl && (uint64_t)p.body_got != p.content_length) {
                fprintf(stderr, "HTTP CL VIOLATION at iter %zu\n", it);
                return 6;
            }
            http_ok++;
        }
    }

    free(buf);
    printf("update_fuzz (ASan+UBSan): manifest=%zu iters (ok=%zu), http=%zu iters (ok=%zu): 0 crashes, 0 UB\n",
           N_MANIFEST, man_ok, N_HTTP, http_ok);
    return 0;
}
'''

FS_OP_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p)
WL_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t)


def find_asan_runtime_dir() -> pathlib.Path | None:
    clang_lib = LLVM.parent / "lib" / "clang"
    if not clang_lib.is_dir():
        return None
    for p in clang_lib.rglob("clang_rt.asan_dynamic-x86_64.dll"):
        return p.parent
    return None


def san_env(san_dir: pathlib.Path | None) -> dict[str, str]:
    env = os.environ.copy()
    if san_dir:
        env["PATH"] = str(san_dir) + os.pathsep + env.get("PATH", "")
    return env


def write_test_keys_header(path: pathlib.Path, pk0: bytes, pk1: bytes) -> None:
    def fmt(arr: bytes) -> str:
        return ", ".join(f"0x{b:02x}" for b in arr)
    txt = (
        f"static const uint8_t k_update_pk_primary[32] = {{ {fmt(pk0)} }};\n"
        f"static const uint8_t k_update_pk_next[32] = {{ {fmt(pk1)} }};\n"
    )
    path.write_bytes(txt.encode("ascii"))


def build_dll(test_keys_hdr: pathlib.Path, san_dir: pathlib.Path | None) -> ctypes.CDLL:
    OUT.mkdir(parents=True, exist_ok=True)
    wrap_c = OUT / "host_wrap.c"
    wrap_c.write_bytes(C_WRAPPER.encode("utf-8"))
    dll_path = OUT / "vcfg_update_host.dll"
    san_flags = ["-O1", "-g", "-fsanitize=address,undefined"] if san_dir else ["-O2"]
    cmd = [
        str(LLVM / "clang.exe"),
        "--target=x86_64-pc-windows-msvc",
        "-shared", *san_flags, "-Wall", "-Wextra", "-Wno-deprecated-declarations", "-Wno-unused-function",
        "-DVCFG_HOST_TEST=1",
        f'-DVCFG_TEST_KEYS_HEADER="{test_keys_hdr.name}"',
        f"-I{OUT}",
        f"-I{ROOT / 'launcher' / 'src'}",
        str(wrap_c),
        str(ROOT / "launcher" / "src" / "update_client.c"),
        str(ROOT / "launcher" / "src" / "update_crypto.c"),
        str(ROOT / "launcher" / "src" / "app.c"),
        str(ROOT / "launcher" / "src" / "ui.c"),
        *[str(p) for p in (ROOT / "launcher" / "third_party" / "monocypher.c",
                           ROOT / "launcher" / "third_party" / "monocypher-ed25519.c") if p.exists()],
        "-lws2_32",
        "-o", str(dll_path),
    ]
    subprocess.run(cmd, check=True)
    if san_dir and hasattr(os, "add_dll_directory"):
        os.add_dll_directory(str(san_dir))
    lib = ctypes.CDLL(str(dll_path))
    lib.host_keys_configured.argtypes = []
    lib.host_sha256_hex.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_char_p]
    lib.host_check_remote.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
        ctypes.c_uint64, ctypes.c_uint64, ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.host_check_remote_keys.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
        ctypes.c_uint64, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_char_p,
        ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.host_parse_manifest_raw.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.host_apply_last.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
        ctypes.c_uint64, ctypes.c_uint64, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
    ]
    lib.host_recover_txn.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint64, ctypes.c_uint64,
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.host_check_pending.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint64, ctypes.c_uint64,
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.host_active_set_ok.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint64, ctypes.c_uint64]
    lib.host_get_state_summary.argtypes = [
        ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint64),
    ]
    lib.host_set_never_check.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint64, ctypes.c_uint64, ctypes.c_int]
    lib.host_test_ui_en_ru.argtypes = [ctypes.c_char_p]
    return lib


def verify_release_key_guards(test_keys_hdr: pathlib.Path, san_dir: pathlib.Path | None,
                              plug: pathlib.Path, cfg: pathlib.Path, srv_port: int) -> None:
    """Prove:
    1) PS4 / release builds HARD-FAIL compilation if VCFG_TEST_KEYS_HEADER or VCFG_HOST_TEST is passed.
    2) Default all-zero update_keys.h refuses to enable updates (keys_configured==0, UNCONFIGURED_KEY, 0 HTTP).
    3) Fail-closed no-crypto build (-DVCFG_FORCE_NO_CRYPTO=1) refuses updates (NO_CRYPTO, 0 HTTP).
    """
    probe_c = OUT / "guard_probe.c"
    probe_c.write_bytes(b'#include "update_keys.h"\nint x(void){return k_update_pk_primary[0];}\n')

    # Guard 1a: PS4 build + test keys -> MUST fail compile
    r1 = subprocess.run([
        str(LLVM / "clang.exe"), "-fsyntax-only", "-D__PS4__=1", "-DVCFG_HOST_TEST=1",
        f'-DVCFG_TEST_KEYS_HEADER="{test_keys_hdr.name}"',
        f"-I{OUT}", f"-I{ROOT / 'launcher' / 'src'}", str(probe_c),
    ], capture_output=True, text=True)
    assert r1.returncode != 0 and "forbidden" in r1.stderr.lower(), f"PS4 test-key guard failed: {r1.stderr}"

    # Guard 1b: Non-host build + test keys -> MUST fail compile
    r2 = subprocess.run([
        str(LLVM / "clang.exe"), "-fsyntax-only",
        f'-DVCFG_TEST_KEYS_HEADER="{test_keys_hdr.name}"',
        f"-I{OUT}", f"-I{ROOT / 'launcher' / 'src'}", str(probe_c),
    ], capture_output=True, text=True)
    assert r2.returncode != 0 and "forbidden" in r2.stderr.lower(), f"Release test-key guard failed: {r2.stderr}"

    san_flags = ["-O1", "-g", "-fsanitize=address,undefined"] if san_dir else ["-O2"]
    env = san_env(san_dir)

    # Guard 2: Default repo update_keys.h (all-zero keys) refuses to enable update feature
    zero_c = OUT / "zero_key_guard.c"
    zero_exe = OUT / "zero_key_guard.exe"
    zero_c.write_bytes(C_ZERO_KEY_TEST.encode("utf-8"))
    subprocess.run([
        str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", *san_flags,
        "-Wall", "-Wextra", "-Wno-deprecated-declarations", "-Wno-unused-function",
        f"-I{ROOT / 'launcher' / 'src'}",
        str(zero_c),
        str(ROOT / "launcher" / "src" / "update_client.c"),
        str(ROOT / "launcher" / "src" / "update_crypto.c"),
        str(ROOT / "launcher" / "third_party" / "monocypher.c"),
        str(ROOT / "launcher" / "third_party" / "monocypher-ed25519.c"),
        "-lws2_32", "-o", str(zero_exe),
    ], check=True)
    subprocess.run([str(zero_exe), str(plug), str(cfg), str(srv_port)], check=True, env=env)

    # Guard 3: Separate fail-closed NO_CRYPTO build (no Monocypher)
    noc_c = OUT / "no_crypto_guard.c"
    noc_exe = OUT / "no_crypto_guard.exe"
    noc_c.write_bytes(C_NO_CRYPTO_TEST.encode("utf-8"))
    subprocess.run([
        str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", *san_flags,
        "-DVCFG_FORCE_NO_CRYPTO=1",
        "-Wall", "-Wextra", "-Wno-deprecated-declarations", "-Wno-unused-function",
        f"-I{ROOT / 'launcher' / 'src'}",
        str(noc_c),
        str(ROOT / "launcher" / "src" / "update_client.c"),
        str(ROOT / "launcher" / "src" / "update_crypto.c"),
        "-lws2_32", "-o", str(noc_exe),
    ], check=True)
    subprocess.run([str(noc_exe), str(plug), str(cfg), str(srv_port)], check=True, env=env)


def run_asan_ubsan_fuzzer(san_dir: pathlib.Path | None) -> str:
    fuzz_c = OUT / "update_fuzz.c"
    fuzz_exe = OUT / "update_fuzz.exe"
    fuzz_c.write_bytes(C_FUZZ_HARNESS.encode("utf-8"))
    san_flags = ["-O1", "-g", "-fsanitize=address,undefined"] if san_dir else ["-O2"]
    subprocess.run([
        str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", *san_flags,
        "-Wall", "-Wextra", "-Wno-deprecated-declarations", "-Wno-unused-function",
        f"-I{ROOT / 'launcher' / 'src'}",
        str(fuzz_c),
        str(ROOT / "launcher" / "src" / "update_client.c"),
        str(ROOT / "launcher" / "src" / "update_crypto.c"),
        str(ROOT / "launcher" / "third_party" / "monocypher.c"),
        str(ROOT / "launcher" / "third_party" / "monocypher-ed25519.c"),
        "-lws2_32", "-o", str(fuzz_exe),
    ], check=True)
    r = subprocess.run([str(fuzz_exe)], check=True, capture_output=True, text=True, env=san_env(san_dir))
    return r.stdout.strip()


class LocalUpdateServer:
    """Real loopback HTTP/1.1 static server with programmable adversarial fault modes."""

    def __init__(self, static_root: pathlib.Path):
        self.static_root = static_root
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.corrupt_blob_sha: str | None = None
        self.truncate_blob_sha: str | None = None
        self.oversize_blob_sha: str | None = None
        self.oversize_blob_no_cl: bool = False
        self.override_bytes: dict[str, bytes] = {}
        self.omit_cl_paths: set[str] = set()
        self.tamper_sig: bool = False

        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                outer.requests.append((self.path, hdrs))
                if self.path in outer.override_bytes:
                    data = outer.override_bytes[self.path]
                    self.send_response(200)
                    if self.path not in outer.omit_cl_paths:
                        self.send_header("Content-Length", str(len(data)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(data)
                    self.wfile.flush()
                    return
                rel = self.path.lstrip("/")
                fp = outer.static_root / rel
                if not fp.is_file():
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                data = fp.read_bytes()
                if self.path.endswith("/manifest.sig") and outer.tamper_sig:
                    b = bytearray(data)
                    b[0] ^= 0xFF
                    data = bytes(b)
                if outer.corrupt_blob_sha and self.path.endswith(f"/blobs/{outer.corrupt_blob_sha}"):
                    b = bytearray(data)
                    b[-1] ^= 0x01
                    data = bytes(b)
                if outer.truncate_blob_sha and self.path.endswith(f"/blobs/{outer.truncate_blob_sha}"):
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(data[: len(data) // 2])
                    self.wfile.flush()
                    return
                if outer.oversize_blob_sha and self.path.endswith(f"/blobs/{outer.oversize_blob_sha}"):
                    big = data + b"X" * 256
                    self.send_response(200)
                    if not outer.oversize_blob_no_cl:
                        self.send_header("Content-Length", str(len(big)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(big)
                    self.wfile.flush()
                    return
                self.send_response(200)
                if self.path not in outer.omit_cl_paths:
                    self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                self.wfile.flush()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class RawTcpOneShotServer:
    """Raw TCP server for adversarial HTTP protocol cases (redirects, chunked, hangs, bad CL)."""

    def __init__(self, handler_fn):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        self.stop_ev = threading.Event()
        self.connections = 0
        self.handler_fn = handler_fn
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        self.sock.settimeout(0.1)
        while not self.stop_ev.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self.connections += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket):
        try:
            conn.settimeout(2.0)
            try:
                conn.recv(4096)
            except OSError:
                pass
            self.handler_fn(conn, self.stop_ev)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self.stop_ev.set()
        try:
            self.sock.close()
        except OSError:
            pass
        self.thread.join(timeout=1.0)


def make_sandbox(base: pathlib.Path, name: str, live_set: dict[str, bytes]) -> tuple[pathlib.Path, pathlib.Path]:
    plug = base / name / "plugins"
    cfg = base / name / "bb_probe"
    plug.mkdir(parents=True, exist_ok=True)
    cfg.mkdir(parents=True, exist_ok=True)
    for fn, data in live_set.items():
        (plug / fn).write_bytes(data)
    return plug, cfg


def read_live(plug: pathlib.Path) -> dict[str, bytes | None]:
    return {fn: (plug / fn).read_bytes() if (plug / fn).is_file() else None for fn in FILES}


def publish_fixture(repo: pathlib.Path, key_pem: pathlib.Path, out: pathlib.Path,
                    version: str, seq: int, prx_new: bytes, prx_cls: bytes,
                    min_build: int = LAUNCHER_BUILD, state_file: pathlib.Path | None = None):
    (repo / "VERSION").write_bytes((version + "\n").encode("utf-8"))
    subprocess.run(["git", "-C", str(repo), "commit", "-am", f"v {version}", "-q"], check=True)
    (repo / "build" / "vcfg").mkdir(parents=True, exist_ok=True)
    (repo / "build" / "classic").mkdir(parents=True, exist_ok=True)
    (repo / "build" / "vcfg" / "vcfg.prx").write_bytes(prx_new)
    (repo / "build" / "classic" / "vcfg_classic.prx").write_bytes(prx_cls)
    return pub.publish(
        repo, key_pem, seq=seq, min_launcher_build=min_build,
        changelog_en=f"Release {version}", changelog_ru=f"Релиз {version}",
        out_dir=out, state_file=state_file, allow_key_in_repo=False,
    )


def serve_signed_raw(srv: LocalUpdateServer, priv_pem: pathlib.Path, raw_manifest: bytes,
                     omit_cl: bool = False) -> None:
    sig, _ = pub.sign_and_verify_ed25519(priv_pem, raw_manifest)
    srv.override_bytes["/vcfg/beta/manifest.json"] = raw_manifest
    srv.override_bytes["/vcfg/beta/manifest.sig"] = sig
    if omit_cl:
        srv.omit_cl_paths.add("/vcfg/beta/manifest.json")
    else:
        srv.omit_cl_paths.discard("/vcfg/beta/manifest.json")


def clear_overrides(srv: LocalUpdateServer) -> None:
    srv.override_bytes.clear()
    srv.omit_cl_paths.clear()


def main() -> int:
    san_dir = find_asan_runtime_dir()
    print(f"[INFO] Host clang ASan+UBSan: {'ENABLED (' + str(san_dir) + ')' if san_dir else 'UNAVAILABLE'}")

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        keys_dir = base / "keys"
        unk_dir = base / "unknown_keys"
        assert keygen.main(["--out-dir", str(keys_dir)]) == 0
        assert keygen.main(["--out-dir", str(unk_dir)]) == 0
        pk0 = bytes.fromhex((keys_dir / "vcfg_update_primary_pub.hex").read_text().strip())
        pk1 = bytes.fromhex((keys_dir / "vcfg_update_next_pub.hex").read_text().strip())
        zero_pk = bytes(32)
        priv0 = keys_dir / "vcfg_update_primary_priv.pem"
        priv1 = keys_dir / "vcfg_update_next_priv.pem"
        priv_unknown = unk_dir / "vcfg_update_primary_priv.pem"

        OUT.mkdir(parents=True, exist_ok=True)
        test_keys_hdr = OUT / "test_keys.h"
        write_test_keys_header(test_keys_hdr, pk0, pk1)
        lib = build_dll(test_keys_hdr, san_dir)
        assert lib.host_keys_configured() == 1, "Compiled test keys must report keys_configured==1"

        # 1. SHA-256 NIST FIPS 180-4 vectors + chunked streaming boundaries
        for msg in (b"", b"abc", b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", b"a" * 10000):
            want = hashlib.sha256(msg).hexdigest()
            for chunk in (0, 1, 7, 63, 64, 65):
                out = ctypes.create_string_buffer(65)
                lib.host_sha256_hex(msg, len(msg), chunk, out)
                assert out.value.decode("ascii") == want, (len(msg), chunk, out.value, want)

        # 2. UI EN & RU rendering + modal prompt + TAB_BETA input (real TTF fonts)
        ui_rc = lib.host_test_ui_en_ru(str(ROOT / "launcher" / "assets" / "fonts").encode("utf-8"))
        assert ui_rc == 0, f"host_test_ui_en_ru failed: {ui_rc}"

        repo = base / "repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True)
        (repo / ".gitignore").write_bytes(b"build/\n")
        (repo / "VERSION").write_bytes(b"2.37-beta15\n")
        subprocess.run(["git", "-C", str(repo), "add", ".gitignore", "VERSION"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

        old_new = FSELF + b"OLD_NEW_ENGINE" * 120
        old_cls = FSELF + b"OLD_CLASSIC_ENG" * 160
        old_set = {"vcfg16.prx": old_new, "vcfg_classic51.prx": old_cls, "vcfg_alt_16.prx": old_cls}

        v1_new = FSELF + b"BETA16_NEW_ENG" * 130
        v1_cls = FSELF + b"BETA16_CLASSIC" * 180
        v1_set = {"vcfg16.prx": v1_new, "vcfg_classic51.prx": v1_cls, "vcfg_alt_16.prx": v1_cls}

        static_root = base / "www"
        publish_fixture(repo, priv0, static_root, "2.37-beta16", 1, v1_new, v1_cls)
        v1_man_bytes = (static_root / "vcfg" / "beta" / "manifest.json").read_bytes()
        v1_sig_bytes = (static_root / "vcfg" / "beta" / "manifest.sig").read_bytes()

        srv = LocalUpdateServer(static_root)
        try:
            plug, cfg = make_sandbox(base, "guards", old_set)

            # 3. Release compile-time test-key guards + all-zero startup gate + separate NO_CRYPTO build
            srv.requests.clear()
            verify_release_key_guards(test_keys_hdr, san_dir, plug, cfg, srv.port)
            assert len(srv.requests) == 0, f"Unconfigured/NO_CRYPTO guard leaked HTTP requests: {srv.requests}"

            # 4. Privacy wire audit on a REAL Monocypher-verified check
            slot = ctypes.c_int(-1)
            ver = ctypes.create_string_buffer(32)
            srv.requests.clear()
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_AVAILABLE and slot.value == 0 and ver.value == b"2.37-beta16", (rc, slot.value, ver.value)
            assert len(srv.requests) == 2
            for req_path, hdrs in srv.requests:
                assert req_path in ("/vcfg/beta/manifest.json", "/vcfg/beta/manifest.sig")
                assert set(hdrs.keys()) == {"host", "connection"}, f"Privacy leak! Extra headers: {hdrs}"
                assert hdrs["connection"].lower() == "close"
                for k, v in hdrs.items():
                    assert "cusa" not in v.lower() and "vcfg" not in v.lower() and "user-agent" not in k

            # 5. All-zero keys rejected BEFORE network
            srv.requests.clear()
            rc = lib.host_check_remote_keys(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, zero_pk, zero_pk, 0, 0, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_UNCONFIGURED_KEY and len(srv.requests) == 0

            # ===== ADVERSARIAL SUITE (Requirement 2, ALL with real Monocypher Ed25519) =====
            plug_adv, cfg_adv = make_sandbox(base, "adversarial", old_set)

            # 6a. Manifest signed by an UNKNOWN key -> BAD_SIG, 0 blob requests, live untouched
            srv.requests.clear()
            serve_signed_raw(srv, priv_unknown, v1_man_bytes)
            rc = lib.host_check_remote(
                str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            )
            clear_overrides(srv)
            assert rc == VCFG_UPD_ERR_BAD_SIG, f"Unknown key expected BAD_SIG, got {rc}"
            assert not any("/blobs/" in p for p, _ in srv.requests) and read_live(plug_adv) == old_set

            # 6b. Flipped bit in manifest.sig -> BAD_SIG
            srv.tamper_sig = True
            rc = lib.host_check_remote(
                str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            )
            srv.tamper_sig = False
            assert rc == VCFG_UPD_ERR_BAD_SIG and read_live(plug_adv) == old_set

            # 6c. Valid signature over manifest tampered by ONE BYTE after signing:
            #     (i) one byte in a sha256 hash, (ii) one byte in seq, (iii) one byte in a file name
            sha_v1_new = hashlib.sha256(v1_new).hexdigest().encode("ascii")
            alt_chr = b"1" if sha_v1_new[0:1] != b"1" else b"2"
            tampered_cases = [
                ("hash_byte", v1_man_bytes.replace(sha_v1_new, alt_chr + sha_v1_new[1:], 1)),
                ("seq_byte", v1_man_bytes.replace(b'"seq": 1', b'"seq": 2', 1)),
                ("name_byte", v1_man_bytes.replace(b"vcfg16.prx", b"vcfg17.prx", 1)),
            ]
            for label, bad_bytes in tampered_cases:
                assert bad_bytes != v1_man_bytes and len(bad_bytes) == len(v1_man_bytes), label
                srv.override_bytes["/vcfg/beta/manifest.json"] = bad_bytes
                srv.override_bytes["/vcfg/beta/manifest.sig"] = v1_sig_bytes
                rc = lib.host_check_remote(
                    str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                )
                clear_overrides(srv)
                assert rc == VCFG_UPD_ERR_BAD_SIG, f"Tamper {label} expected BAD_SIG, got {rc}"
                assert read_live(plug_adv) == old_set

            # 6d. Real-signed manifests declaring oversized blobs (> VCFG_UPD_MAX_BLOB=32 MiB, e.g. 4 GiB & 32MiB+1)
            for huge_sz in (32 * 1024 * 1024 + 1, 4 * 1024 * 1024 * 1024):
                m_obj = json.loads(v1_man_bytes.decode("utf-8"))
                m_obj["files"][0]["size"] = huge_sz
                raw = (json.dumps(m_obj, indent=2) + "\n").encode("utf-8")
                srv.requests.clear()
                serve_signed_raw(srv, priv0, raw)
                rc = lib.host_check_remote(
                    str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                )
                clear_overrides(srv)
                assert rc == VCFG_UPD_ERR_BAD_MANIFEST, f"Huge size {huge_sz} expected BAD_MANIFEST, got {rc}"
                assert not any("/blobs/" in p for p, _ in srv.requests) and read_live(plug_adv) == old_set

            # 6e. Real-signed manifests with malicious filenames (path separators, '..', absolute, unknown)
            for evil_name in (
                "../vcfg16.prx",
                "sub/vcfg16.prx",
                "..\\vcfg16.prx",
                "/data/evil.prx",
                "..",
                "evil_plugin.prx",
            ):
                m_obj = json.loads(v1_man_bytes.decode("utf-8"))
                m_obj["files"][0]["name"] = evil_name
                raw = (json.dumps(m_obj, indent=2) + "\n").encode("utf-8")
                serve_signed_raw(srv, priv0, raw)
                rc = lib.host_check_remote(
                    str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                )
                clear_overrides(srv)
                assert rc == VCFG_UPD_ERR_BAD_MANIFEST, f"Evil name {evil_name!r} expected BAD_MANIFEST, got {rc}"
                assert read_live(plug_adv) == old_set

            # 6f. Real-signed manifest LARGER than parse buffer (16385 > VCFG_UPD_MAX_MANIFEST=16384)
            big_man = v1_man_bytes + b" " * (16385 - len(v1_man_bytes))
            assert len(big_man) == 16385
            for omit_cl in (False, True):
                serve_signed_raw(srv, priv0, big_man, omit_cl=omit_cl)
                rc = lib.host_check_remote(
                    str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                )
                clear_overrides(srv)
                assert rc == VCFG_UPD_ERR_TOO_LARGE, f"Oversize manifest (omit_cl={omit_cl}) expected TOO_LARGE, got {rc}"
            assert lib.host_parse_manifest_raw(big_man, len(big_man)) == VCFG_UPD_ERR_BAD_MANIFEST

            # 6g. Real-signed manifests with DUPLICATE KEYS and TRAILING GARBAGE after JSON
            dup_cases = [
                ("dup_seq", v1_man_bytes.replace(b'"seq": 1,', b'"seq": 1,\n  "seq": 99,', 1)),
                ("dup_sha", v1_man_bytes.replace(
                    b'"sha256": "' + sha_v1_new + b'"',
                    b'"sha256": "' + sha_v1_new + b'", "sha256": "' + sha_v1_new + b'"', 1)),
                ("dup_cl_en", v1_man_bytes.replace(
                    b'"changelog_en": "Release 2.37-beta16",',
                    b'"changelog_en": "A",\n  "changelog_en": "B",', 1)),
                ("dup_cl_alias", v1_man_bytes.replace(
                    b'"changelog_en": "Release 2.37-beta16",',
                    b'"changelog_en": "A",\n  "changelog": "B",', 1)),
                ("dup_unknown", v1_man_bytes.replace(
                    b'"seq": 1,', b'"seq": 1,\n  "extra": 1,\n  "extra": 2,', 1)),
                ("trailing_text", v1_man_bytes + b"garbage"),
                ("trailing_obj", v1_man_bytes + b"{}"),
                ("trailing_nul", v1_man_bytes + b"\x00"),
            ]
            for label, raw in dup_cases:
                serve_signed_raw(srv, priv0, raw)
                rc = lib.host_check_remote(
                    str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                )
                clear_overrides(srv)
                assert rc == VCFG_UPD_ERR_BAD_MANIFEST, f"Case {label} expected BAD_MANIFEST, got {rc}"
                assert read_live(plug_adv) == old_set

            # 6h. Adversarial raw TCP HTTP servers: redirects, chunked, timeouts, Content-Length mismatch
            # Redirects (301, 302, 307, 308) -> refused (VCFG_UPD_ERR_HTTP), NEVER followed!
            for code in (301, 302, 307, 308):
                srv.requests.clear()
                rs = RawTcpOneShotServer(
                    lambda c, ev, cd=code, tp=srv.port: c.sendall(
                        f"HTTP/1.1 {cd} Redirect\r\nLocation: http://127.0.0.1:{tp}/vcfg/beta/manifest.json\r\n"
                        f"Content-Length: 0\r\nConnection: close\r\n\r\n".encode("ascii")
                    )
                )
                try:
                    rc = lib.host_check_remote(
                        str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", rs.port, b"/vcfg/beta",
                        LAUNCHER_BUILD, 0, 0, 2, ctypes.byref(slot), ver, 32,
                    )
                    assert rc == VCFG_UPD_ERR_HTTP, f"Redirect {code} expected ERR_HTTP, got {rc}"
                    assert len(srv.requests) == 0, "Client must NOT follow redirects!"
                finally:
                    rs.close()

            # Chunked Transfer-Encoding -> refused (VCFG_UPD_ERR_HTTP)
            chunked_body = f"{len(v1_man_bytes):x}\r\n".encode("ascii") + v1_man_bytes + b"\r\n0\r\n\r\n"
            rs = RawTcpOneShotServer(
                lambda c, ev: c.sendall(
                    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n" + chunked_body
                )
            )
            try:
                rc = lib.host_check_remote(
                    str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", rs.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 2, ctypes.byref(slot), ver, 32,
                )
                assert rc == VCFG_UPD_ERR_HTTP, f"Chunked expected ERR_HTTP, got {rc}"
            finally:
                rs.close()

            # Content-Length mismatch: (a) CL > actual body, (b) CL < actual body, (c) duplicate CL, (d) CL garbage, (e) NUL in hdr
            cl_cases = [
                ("cl_gt_body", b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\nConnection: close\r\n\r\n" + b"A" * 100, VCFG_UPD_ERR_TRUNCATED),
                ("cl_lt_body", b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\nConnection: close\r\n\r\n" + b"A" * 50, VCFG_UPD_ERR_TOO_LARGE),
                ("cl_dup", b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\nContent-Length: 20\r\n\r\n" + b"A" * 10, VCFG_UPD_ERR_HTTP),
                ("cl_garbage", b"HTTP/1.1 200 OK\r\nContent-Length: 10abc\r\n\r\n" + b"A" * 10, VCFG_UPD_ERR_HTTP),
                ("hdr_nul", b"HTTP/1.1 200 OK\r\nX-A: 1\x00Transfer-Encoding: chunked\r\n\r\nbody", VCFG_UPD_ERR_HTTP),
            ]
            for label, payload, want_rc in cl_cases:
                rs = RawTcpOneShotServer(lambda c, ev, pl=payload: c.sendall(pl))
                try:
                    rc = lib.host_check_remote(
                        str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", rs.port, b"/vcfg/beta",
                        LAUNCHER_BUILD, 0, 0, 2, ctypes.byref(slot), ver, 32,
                    )
                    assert rc == want_rc, f"HTTP case {label}: expected {want_rc}, got {rc}"
                finally:
                    rs.close()

            # Server that NEVER closes the connection: (a) silent hang, (b) partial body hang, (c) slowloris dribble
            def _hang_silent(c, ev):
                ev.wait(5.0)

            def _hang_partial(c, ev):
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nhello")
                ev.wait(5.0)

            def _hang_slowloris(c, ev):
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
                for _ in range(30):
                    if ev.is_set():
                        break
                    c.sendall(b"a")
                    time.sleep(0.12)

            for label, fn, want_rc in (
                ("silent_hang", _hang_silent, VCFG_UPD_ERR_NET),
                ("partial_hang", _hang_partial, VCFG_UPD_ERR_TRUNCATED),
                ("slowloris_dribble", _hang_slowloris, VCFG_UPD_ERR_TRUNCATED),
            ):
                rs = RawTcpOneShotServer(fn)
                try:
                    t0 = time.monotonic()
                    rc = lib.host_check_remote(
                        str(plug_adv).encode(), str(cfg_adv).encode(), b"127.0.0.1", rs.port, b"/vcfg/beta",
                        LAUNCHER_BUILD, 0, 0, 1, ctypes.byref(slot), ver, 32,
                    )
                    dt = time.monotonic() - t0
                    assert rc == want_rc, f"Timeout case {label}: expected {want_rc}, got {rc}"
                    assert dt < 3.5, f"Timeout case {label} took too long: {dt:.2f}s"
                finally:
                    rs.close()
            assert read_live(plug_adv) == old_set

            # ===== STANDARD REQUIREMENT 7 SUITE (ALL with real Monocypher Ed25519) =====

            # 7. dev_plugins precedence -> DEV_ACTIVE, zero network traffic
            srv.requests.clear()
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 1, 0, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_DEV_ACTIVE and len(srv.requests) == 0

            # 8. Minimum launcher build check
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD - 1, 0, 0, 0, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_NEEDS_NEW_PKG

            # 9. Replayed old manifest via pkg_seq
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 1, 0, 0, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_NO_UPDATE
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 5, 0, 0, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_REPLAY

            # 10. Server unreachable (closed ephemeral port)
            s_closed = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s_closed.bind(("127.0.0.1", 0))
            dead_port = s_closed.getsockname()[1]
            s_closed.close()
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", dead_port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 2, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_NET and read_live(plug) == old_set

            # 11. Blob attacks (wrong hash, truncated, larger than declared with/without CL, bad FSELF)
            plug_b, cfg_b = make_sandbox(base, "blob_attacks", old_set)
            assert lib.host_check_remote(
                str(plug_b).encode(), str(cfg_b).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE

            # 11a. Wrong blob hash
            srv.corrupt_blob_sha = hashlib.sha256(v1_cls).hexdigest()
            rc = lib.host_apply_last(str(plug_b).encode(), str(cfg_b).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                                     LAUNCHER_BUILD, 0, 0, None, None)
            srv.corrupt_blob_sha = None
            assert rc == VCFG_UPD_ERR_HASH_MISMATCH and read_live(plug_b) == old_set
            assert not any(p.name.endswith(".stage") for p in plug_b.iterdir())

            # 11b. Truncated blob
            srv.truncate_blob_sha = hashlib.sha256(v1_new).hexdigest()
            rc = lib.host_apply_last(str(plug_b).encode(), str(cfg_b).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                                     LAUNCHER_BUILD, 0, 0, None, None)
            srv.truncate_blob_sha = None
            assert rc == VCFG_UPD_ERR_TRUNCATED and read_live(plug_b) == old_set
            assert not any(p.name.endswith(".stage") for p in plug_b.iterdir())

            # 11c. Blob larger than declared (both with CL and streaming without CL)
            for no_cl in (False, True):
                srv.oversize_blob_sha = hashlib.sha256(v1_new).hexdigest()
                srv.oversize_blob_no_cl = no_cl
                rc = lib.host_apply_last(str(plug_b).encode(), str(cfg_b).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                                         LAUNCHER_BUILD, 0, 0, None, None)
                srv.oversize_blob_sha = None
                srv.oversize_blob_no_cl = False
                assert rc == VCFG_UPD_ERR_TOO_LARGE, f"Oversize blob (no_cl={no_cl}) expected TOO_LARGE, got {rc}"
                assert read_live(plug_b) == old_set
                assert not any(p.name.endswith(".stage") for p in plug_b.iterdir())

            # 11d. Bad FSELF magic (real-signed manifest + matching SHA-256, non-FSELF ELF payload)
            elf_blob = b"\x7fELF" + b"NOT_AN_FSELF_BLOB" * 40
            elf_sha = hashlib.sha256(elf_blob).hexdigest()
            (static_root / "vcfg" / "beta" / "blobs" / elf_sha).write_bytes(elf_blob)
            bad_man_obj = json.loads(v1_man_bytes.decode("utf-8"))
            bad_man_obj["seq"] = 99
            bad_man_obj["version"] = "2.37-beta99"
            bad_man_obj["files"][0] = {"name": "vcfg16.prx", "size": len(elf_blob), "sha256": elf_sha}
            serve_signed_raw(srv, priv0, (json.dumps(bad_man_obj, indent=2) + "\n").encode("utf-8"))
            try:
                assert lib.host_check_remote(
                    str(plug_b).encode(), str(cfg_b).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                ) == VCFG_UPD_AVAILABLE
                rc = lib.host_apply_last(str(plug_b).encode(), str(cfg_b).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                                         LAUNCHER_BUILD, 0, 0, None, None)
                assert rc == VCFG_UPD_ERR_BAD_FSELF and read_live(plug_b) == old_set
                assert not any(p.name.endswith(".stage") for p in plug_b.iterdir())
            finally:
                clear_overrides(srv)
                (static_root / "vcfg" / "beta" / "blobs" / elf_sha).unlink()

            # Restore g_last_manifest to real-signed v1 (seq=1)
            assert lib.host_check_remote(
                str(plug_b).encode(), str(cfg_b).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE

            # 12. Disk full (ENOSPC) during .stage download and during txn write
            for fail_on in (".stage", "update_txn.ini"):
                plug_d, cfg_d = make_sandbox(base, f"diskfull_{fail_on.replace('.', '_')}", old_set)
                wl_cb = WL_CB_TYPE(lambda path, nb, t=fail_on: 1 if t.encode() in path else 0)
                rc = lib.host_apply_last(
                    str(plug_d).encode(), str(cfg_d).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, None, ctypes.cast(wl_cb, ctypes.c_void_p).value,
                )
                assert rc == VCFG_UPD_ERR_DISK_FULL and read_live(plug_d) == old_set
                assert not any(p.name.endswith(".stage") for p in plug_d.iterdir())

            # 13. Happy path install + pending + confirmation (all 3 proof types: trace, boot, vcfg_ver)
            for idx, (proof_name, proof_body) in enumerate([
                ("trace-CUSA08519.txt", b"VCFG trace git=abc boot=1\nversion: 2.37-beta16\nengine: classic\n"),
                ("boot-CUSA08519.txt", b"    1.234 [t:1 f:0] plugin_load enter: title=CUSA08519 version=2.37-beta16 engine=classic\n"),
                ("vcfg_ver_CUSA08519", b"2.37-beta16\n"),
            ]):
                plug_h, cfg_h = make_sandbox(base, f"happy_{idx}", old_set)
                assert lib.host_check_remote(
                    str(plug_h).encode(), str(cfg_h).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                ) == VCFG_UPD_AVAILABLE and ver.value == b"2.37-beta16" and slot.value == 0
                assert lib.host_apply_last(
                    str(plug_h).encode(), str(cfg_h).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, None, None,
                ) == VCFG_UPD_OK
                assert read_live(plug_h) == v1_set
                assert all((plug_h / f"{fn}.prev").read_bytes() == old_set[fn] for fn in FILES)
                assert (cfg_h / "update_pending.ini").is_file() and not (cfg_h / "update_txn.ini").exists()
                assert lib.host_active_set_ok(str(plug_h).encode(), str(cfg_h).encode(), LAUNCHER_BUILD, 0) == 1

                # Re-check now -> NO_UPDATE
                assert lib.host_check_remote(
                    str(plug_h).encode(), str(cfg_h).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
                ) == VCFG_UPD_NO_UPDATE

                # Game writes proof -> confirmed, .prev & pending cleaned!
                (cfg_h / proof_name).write_bytes(proof_body)
                pver = ctypes.create_string_buffer(32)
                assert lib.host_check_pending(str(plug_h).encode(), str(cfg_h).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_CONFIRMED
                assert pver.value == b"2.37-beta16"
                assert not (cfg_h / "update_pending.ini").exists()
                assert not any(p.name.endswith(".prev") for p in plug_h.iterdir())
                assert lib.host_active_set_ok(str(plug_h).encode(), str(cfg_h).encode(), LAUNCHER_BUILD, 0) == 1

            # 14. Failed first launch: CRASH overrides proof -> rollback + bad_seq remembered!
            plug_cr, cfg_cr = make_sandbox(base, "rollback_crash", old_set)
            assert lib.host_check_remote(
                str(plug_cr).encode(), str(cfg_cr).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE
            assert lib.host_apply_last(
                str(plug_cr).encode(), str(cfg_cr).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, None, None,
            ) == VCFG_UPD_OK
            (cfg_cr / "boot-CUSA08519.txt").write_bytes(b"1.0 [t:1 f:0] plugin_load enter: version=2.37-beta16\n")
            (cfg_cr / "crash-CUSA08519.txt").write_bytes(
                b"\n=== CRASH SIGSEGV (sig=11 code=1) at 2.1s | flips=0 ===\n"
                b"  BUILD: version=2.37-beta16 engine=classic\n"
            )
            pver = ctypes.create_string_buffer(32)
            assert lib.host_check_pending(str(plug_cr).encode(), str(cfg_cr).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_ROLLED_BACK_CRASH
            assert read_live(plug_cr) == old_set
            seq_o, nev_o, nbad_o, bad0_o = ctypes.c_uint64(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint64()
            lib.host_get_state_summary(str(cfg_cr).encode(), ctypes.byref(seq_o), ctypes.byref(nev_o), ctypes.byref(nbad_o), ctypes.byref(bad0_o))
            assert seq_o.value == 0 and nbad_o.value == 1 and bad0_o.value == 1
            assert lib.host_check_remote(
                str(plug_cr).encode(), str(cfg_cr).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_ERR_BAD_SEQ

            # 15. Failed first launch: N=3 launches without proof -> auto-rollback + bad_seq remembered!
            plug_to, cfg_to = make_sandbox(base, "rollback_timeout", old_set)
            assert lib.host_check_remote(
                str(plug_to).encode(), str(cfg_to).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE
            assert lib.host_apply_last(
                str(plug_to).encode(), str(cfg_to).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, None, None,
            ) == VCFG_UPD_OK
            assert lib.host_check_pending(str(plug_to).encode(), str(cfg_to).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_WAITING
            assert lib.host_check_pending(str(plug_to).encode(), str(cfg_to).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_WAITING
            assert lib.host_check_pending(str(plug_to).encode(), str(cfg_to).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_ROLLED_BACK_TIMEOUT
            assert read_live(plug_to) == old_set
            assert lib.host_check_remote(
                str(plug_to).encode(), str(cfg_to).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_ERR_BAD_SEQ

            # 16. Power-loss fault injection at EVERY FS operation during install (REAL Monocypher signature!)
            plug_cnt, cfg_cnt = make_sandbox(base, "pl_count", old_set)
            assert lib.host_check_remote(
                str(plug_cnt).encode(), str(cfg_cnt).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE
            op_log: list[tuple[str, str, str]] = []
            cnt_cb = FS_OP_CB_TYPE(lambda op, a, b: (op_log.append((op.decode(), pathlib.Path(a.decode()).name, pathlib.Path(b.decode()).name if b else "")), 0)[1])
            assert lib.host_apply_last(
                str(plug_cnt).encode(), str(cfg_cnt).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, ctypes.cast(cnt_cb, ctypes.c_void_p).value, None,
            ) == VCFG_UPD_OK
            total_install_ops = len(op_log)
            assert total_install_ops >= 20

            old_recoveries = 0
            new_recoveries = 0
            for cut_at in range(1, total_install_ops + 1):
                plug_f, cfg_f = make_sandbox(base, f"pl_inst_{cut_at}", old_set)
                step = [0]

                def _abort_at(op, a, b, target=cut_at, st=step):
                    st[0] += 1
                    return 1 if st[0] == target else 0

                fcb = FS_OP_CB_TYPE(_abort_at)
                arc = lib.host_apply_last(
                    str(plug_f).encode(), str(cfg_f).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, ctypes.cast(fcb, ctypes.c_void_p).value, None,
                )
                assert arc == VCFG_UPD_ERR_FAULT_ABORT, (cut_at, arc)

                rmsg = ctypes.create_string_buffer(128)
                rrc = lib.host_recover_txn(str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0, None, rmsg, 128)
                live_after = read_live(plug_f)
                assert not (cfg_f / "update_txn.ini").exists(), f"txn left after recovery at cut {cut_at}"
                assert not any(p.name.endswith(".stage") or p.name.endswith(".bad") for p in plug_f.iterdir())
                if live_after == old_set:
                    old_recoveries += 1
                    assert not (cfg_f / "update_pending.ini").exists()
                elif live_after == v1_set:
                    new_recoveries += 1
                    assert (cfg_f / "update_pending.ini").is_file()
                    assert all((plug_f / f"{fn}.prev").read_bytes() == old_set[fn] for fn in FILES)
                    assert lib.host_active_set_ok(str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0) == 1
                else:
                    raise AssertionError(f"MIXED/CORRUPT SET at cut {cut_at} ({op_log[cut_at - 1]}), rrc={rrc}")
            assert old_recoveries > 0 and new_recoveries > 0

            # 17. Power-loss fault injection at EVERY FS operation during ROLLBACK (REAL Monocypher signature!)
            rb_ops: list[str] = []
            plug_rbc, cfg_rbc = make_sandbox(base, "pl_rb_count", old_set)
            assert lib.host_apply_last(
                str(plug_rbc).encode(), str(cfg_rbc).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, None, None,
            ) == VCFG_UPD_OK
            (cfg_rbc / "crash-CUSA08519.txt").write_bytes(b"=== CRASH ===\n  BUILD: version=2.37-beta16\n")
            rb_cb = FS_OP_CB_TYPE(lambda op, a, b: (rb_ops.append(op.decode()), 0)[1])
            assert lib.host_check_pending(
                str(plug_rbc).encode(), str(cfg_rbc).encode(), LAUNCHER_BUILD, 0,
                ctypes.cast(rb_cb, ctypes.c_void_p).value, pver, 32,
            ) == VCFG_UPD_PEND_ROLLED_BACK_CRASH
            assert len(rb_ops) >= 15

            for cut_at in range(1, len(rb_ops) + 1):
                plug_f, cfg_f = make_sandbox(base, f"pl_rb_{cut_at}", old_set)
                assert lib.host_apply_last(
                    str(plug_f).encode(), str(cfg_f).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, 0, None, None,
                ) == VCFG_UPD_OK
                (cfg_f / "crash-CUSA08519.txt").write_bytes(b"=== CRASH ===\n  BUILD: version=2.37-beta16\n")
                step = [0]

                def _rb_abort(op, a, b, target=cut_at, st=step):
                    st[0] += 1
                    return 1 if st[0] == target else 0

                fcb = FS_OP_CB_TYPE(_rb_abort)
                assert lib.host_check_pending(
                    str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0,
                    ctypes.cast(fcb, ctypes.c_void_p).value, pver, 32,
                ) == VCFG_UPD_ERR_FAULT_ABORT

                rmsg = ctypes.create_string_buffer(128)
                lib.host_recover_txn(str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0, None, rmsg, 128)
                lib.host_check_pending(str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0, None, pver, 32)
                assert read_live(plug_f) == old_set
                assert not (cfg_f / "update_txn.ini").exists() and not (cfg_f / "update_pending.ini").exists()
                assert not any(p.name.endswith(".bad") for p in plug_f.iterdir())
                lib.host_get_state_summary(str(cfg_f).encode(), ctypes.byref(seq_o), ctypes.byref(nev_o), ctypes.byref(nbad_o), ctypes.byref(bad0_o))
                assert seq_o.value == 0 and nbad_o.value == 1 and bad0_o.value == 1

            # 18. Missing .prev during rollback -> NEED_PKG_REINSTALL fallback
            plug_np, cfg_np = make_sandbox(base, "rollback_no_prev", old_set)
            assert lib.host_apply_last(
                str(plug_np).encode(), str(cfg_np).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, None, None,
            ) == VCFG_UPD_OK
            (plug_np / "vcfg16.prx.prev").unlink()
            (cfg_np / "crash-CUSA08519.txt").write_bytes(b"=== CRASH ===\n  BUILD: version=2.37-beta16\n")
            assert lib.host_check_pending(str(plug_np).encode(), str(cfg_np).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_NEED_PKG_REINSTALL
            assert lib.host_active_set_ok(str(plug_np).encode(), str(cfg_np).encode(), LAUNCHER_BUILD, 0) == 0

            # 19. Key rotation via compiled-in Slot 1 `next` key + replay of OLD signed seq=1 refused after seq=2 installed!
            v2_new = FSELF + b"BETA17_NEW_ENG" * 140
            v2_cls = FSELF + b"BETA17_CLASSIC" * 190
            v2_set = {"vcfg16.prx": v2_new, "vcfg_classic51.prx": v2_cls, "vcfg_alt_16.prx": v2_cls}
            publish_fixture(repo, priv1, static_root, "2.37-beta17", 2, v2_new, v2_cls)

            assert lib.host_check_remote(
                str(plug_cr).encode(), str(cfg_cr).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE and slot.value == 1 and ver.value == b"2.37-beta17"
            assert lib.host_apply_last(
                str(plug_cr).encode(), str(cfg_cr).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, None, None,
            ) == VCFG_UPD_OK
            assert read_live(plug_cr) == v2_set

            # Replay valid OLD signed seq=1 manifest while seq=2 is installed -> REPLAY (or BAD_SEQ on cfg_cr);
            # also test on a fresh installed seq=2 sandbox where seq=1 is NOT in bad_seqs -> specifically VCFG_UPD_ERR_REPLAY!
            plug_rep, cfg_rep = make_sandbox(base, "replay_after_v2", old_set)
            assert lib.host_check_remote(
                str(plug_rep).encode(), str(cfg_rep).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE
            assert lib.host_apply_last(
                str(plug_rep).encode(), str(cfg_rep).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, None, None,
            ) == VCFG_UPD_OK
            assert read_live(plug_rep) == v2_set
            # Now replay valid old seq=1 manifest+sig
            srv.override_bytes["/vcfg/beta/manifest.json"] = v1_man_bytes
            srv.override_bytes["/vcfg/beta/manifest.sig"] = v1_sig_bytes
            rc = lib.host_check_remote(
                str(plug_rep).encode(), str(cfg_rep).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, 0, 0, ctypes.byref(slot), ver, 32,
            )
            clear_overrides(srv)
            assert rc == VCFG_UPD_ERR_REPLAY, f"Replay old seq=1 while seq=2 installed expected REPLAY, got {rc}"
            assert read_live(plug_rep) == v2_set

            # 20. Never-check persistence
            assert lib.host_set_never_check(str(plug_rep).encode(), str(cfg_rep).encode(), LAUNCHER_BUILD, 0, 1) == 0
            lib.host_get_state_summary(str(cfg_rep).encode(), ctypes.byref(seq_o), ctypes.byref(nev_o), ctypes.byref(nbad_o), ctypes.byref(bad0_o))
            assert nev_o.value == 1

        finally:
            srv.close()

    # 21. ASan + UBSan fuzz loop: 10^5 manifests + 10^5 HTTP responses
    fuzz_out = run_asan_ubsan_fuzzer(san_dir)
    print(fuzz_out)
    print(
        f"test_update_client: ALL SUITES PASSED under REAL Monocypher Ed25519"
        f"{' + ASan/UBSan' if san_dir else ''} "
        f"(install power-loss cuts={total_install_ops} [old={old_recoveries}, new={new_recoveries}], "
        f"rollback power-loss cuts={len(rb_ops)}, adversarial HTTP/manifest/key/replay/cap/path, "
        f"release test-key & zero-key guards, separate NO_CRYPTO fail-closed test)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
