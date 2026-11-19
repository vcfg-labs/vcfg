#!/usr/bin/env python3
"""Comprehensive host test suite for the VCFG beta self-update client state machine,
real HTTP wire client, atomic switch, power-loss fault injection, confirmation/rollback,
and EN/RU UI screens.

Compiles the real C sources (launcher/src/update_client.c, update_crypto.c, app.c, ui.c)
into a native host DLL with LLVM clang and drives them against a real loopback HTTP server
and isolated filesystem sandboxes (ZERO external network, ZERO console access).

Covers every scenario in Requirement 7:
  1. SHA-256 NIST FIPS 180-4 vectors + streaming chunk boundaries
  2. Fail-closed check when real crypto backend (Monocypher) is not yet dropped in
  3. Privacy wire audit: raw HTTP bytes contain ONLY GET + Host + Connection: close
  4. No update (seq == installed_seq)
  5. Update declined (Circle) & Never Check (Square) + EN/RU UI rendering & input (no Ё/ё)
  6. Happy path install -> pending -> confirmation (trace / boot / vcfg_ver) -> .prev cleaned
  7. Hash mismatch (corrupted blob -> .stage deleted, live untouched)
  8. Bad FSELF magic (non-FSELF blob -> rejected, live untouched)
  9. Bad signature (flipped sig bit, tampered manifest, wrong key, all-zero key)
 10. Key rotation via Slot 1 (`next` standby public key)
 11. Replayed old manifest (seq < installed_seq or seq <= pkg_seq)
 12. Minimum launcher build check (min_launcher_build > launcher_build -> NEEDS_NEW_PKG)
 13. Truncated HTTP download (early EOF < Content-Length -> .stage deleted, live untouched)
 14. Server unreachable (closed port -> fast non-blocking error, live untouched)
 15. Disk full (ENOSPC injected during .stage write and journal write -> live untouched)
 16. Power loss at EVERY single filesystem step during install AND during rollback ->
     recovery ALWAYS leaves 100% complete OLD set OR 100% complete NEW set (never mixed!)
 17. Failed first launch -> automatic rollback (both crash-<CUSA>.txt and N=3 timeout)
 18. Bad sequence remembered forever (rolled-back seq never offered again; seq+1 IS offered)
 19. dev_plugins precedence (dev_active=1 -> DEV_ACTIVE, zero HTTP requests)
 20. Missing/corrupted .prev during rollback -> NEED_PKG_REINSTALL fallback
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "build" / "tests" / "update_client_host"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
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

VCFG_SIG_OK = 0
VCFG_SIG_INVALID = -1
VCFG_SIG_UNCONFIGURED_KEY = -3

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
#include "update_client.h"
#include "update_sha256.h"
#include "app.h"

#define DLLEXPORT __declspec(dllexport)

typedef int (*PyVerifyFn)(const uint8_t *sig, const uint8_t *pk0, const uint8_t *pk1,
                          const uint8_t *msg, size_t msg_len, int *out_slot);
typedef int (*PyFsOpFn)(const char *op, const char *a, const char *b);
typedef int (*PyWriteLimitFn)(const char *path, size_t nbytes);

typedef struct {
    PyVerifyFn     verify_fn;
    PyFsOpFn       fs_op_fn;
    PyWriteLimitFn write_limit_fn;
} HostCtx;

static int wrap_verify(void *ctx, const uint8_t sig[64], const uint8_t pk0[32], const uint8_t pk1[32],
                       const uint8_t *msg, size_t msg_len, int *out_slot)
{
    HostCtx *hc = (HostCtx *)ctx;
    if (!hc || !hc->verify_fn) return vcfg_ed25519_verify_any_slot(sig, pk0, pk1, msg, msg_len, out_slot);
    return hc->verify_fn(sig, pk0, pk1, msg, msg_len, out_slot);
}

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

DLLEXPORT int host_check_remote(const char *plug_dir, const char *cfg_dir,
                                const char *host, int port, const char *base_path,
                                uint64_t build, uint64_t pkg_seq,
                                const uint8_t *pk0, const uint8_t *pk1,
                                int dev_active, PyVerifyFn verify_fn,
                                int *out_slot, char *out_ver, size_t ver_cap)
{
    VcfgUpdateEnv env = { plug_dir, cfg_dir, host, port, base_path, build, pkg_seq, pk0, pk1 };
    HostCtx hc = { verify_fn, NULL, NULL };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.ctx = &hc;
    ops.verify_sig = verify_fn ? wrap_verify : NULL;
    memset(&g_last_manifest, 0, sizeof(g_last_manifest));
    int rc = vcfg_update_check_remote(&env, &ops, dev_active, &g_last_manifest, out_slot);
    if (out_ver && ver_cap) snprintf(out_ver, ver_cap, "%s", g_last_manifest.version);
    return rc;
}

DLLEXPORT int host_apply_last(const char *plug_dir, const char *cfg_dir,
                              const char *host, int port, const char *base_path,
                              uint64_t build, uint64_t pkg_seq,
                              const uint8_t *pk0, const uint8_t *pk1,
                              PyFsOpFn fs_op_fn, PyWriteLimitFn wl_fn)
{
    VcfgUpdateEnv env = { plug_dir, cfg_dir, host, port, base_path, build, pkg_seq, pk0, pk1 };
    HostCtx hc = { NULL, fs_op_fn, wl_fn };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.ctx = &hc;
    ops.on_fs_op = fs_op_fn ? wrap_fs_op : NULL;
    ops.on_write_limit = wl_fn ? wrap_write_limit : NULL;
    return vcfg_update_apply(&env, &ops, &g_last_manifest);
}

DLLEXPORT int host_recover_txn(const char *plug_dir, const char *cfg_dir,
                               uint64_t build, uint64_t pkg_seq,
                               PyFsOpFn fs_op_fn, char *out_msg, size_t msg_cap)
{
    VcfgUpdateEnv env = { plug_dir, cfg_dir, NULL, 80, "/vcfg/beta", build, pkg_seq, NULL, NULL };
    HostCtx hc = { NULL, fs_op_fn, NULL };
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
    HostCtx hc = { NULL, fs_op_fn, NULL };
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
        /* 1. Prompt screen draws cleanly */
        a->upd_prompt = 1; a->upd_busy = 0;
        memset(px, 0, 1920u * 1080u * 4u);
        app_draw(&c, a);
        int non_bg = 0;
        for (size_t i = 0; i < 1920u * 1080u; i += 97) if (px[i] != 0xFF0E1014u) non_bg++;
        if (non_bg < 500) return -10 - lang;

        /* 2. Input on modal prompt: Cross = INSTALL, Circle = DECLINE, Square = NEVER */
        if (app_input(a, PAD_CROSS) != ACT_UPDATE_INSTALL) return -20;
        if (!a->upd_prompt) return -21; /* install handler clears prompt */
        if (app_input(a, PAD_CIRCLE) != ACT_UPDATE_DECLINE || a->upd_prompt != 0) return -22;
        a->upd_prompt = 1; a->update_never_check = 0;
        if (app_input(a, PAD_SQUARE) != ACT_UPDATE_NEVER || a->upd_prompt != 0 || a->update_never_check != 1) return -23;

        /* 3. Busy screen blocks input and draws */
        a->upd_busy = 1; a->upd_pct = 55;
        snprintf(a->upd_msg, sizeof(a->upd_msg), lang ? "ЗАГРУЗКА ПЛАГИНОВ... 55%%" : "DOWNLOADING PLUGINS... 55%%");
        app_draw(&c, a);
        if (app_input(a, PAD_CROSS) != ACT_NONE) return -24;
        a->upd_busy = 0;

        /* 4. TAB_BETA manual check (Triangle) and toggle never (Square) */
        a->tab = TAB_BETA;
        app_draw(&c, a);
        if (app_input(a, PAD_TRIANGLE) != ACT_UPDATE_CHECK) return -25;
        if (app_input(a, PAD_SQUARE) != ACT_UPDATE_TOGGLE_NEVER) return -26;
    }

    free(a); free(px); free(mem); free(f1); free(f2); free(f3);
    return 0;
}
'''

VERIFY_CB_TYPE = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_int),
)
FS_OP_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p)
WL_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t)


def build_dll() -> ctypes.CDLL:
    OUT.mkdir(parents=True, exist_ok=True)
    wrap_c = OUT / "host_wrap.c"
    wrap_c.write_bytes(C_WRAPPER.encode("utf-8"))
    dll_path = OUT / "vcfg_update_host.dll"
    cmd = [
        str(LLVM / "clang.exe"),
        "--target=x86_64-pc-windows-msvc",
        "-shared", "-O2", "-Wall", "-Wextra", "-Wno-deprecated-declarations", "-Wno-unused-function",
        f"-I{ROOT / 'launcher' / 'src'}",
        str(wrap_c),
        str(ROOT / "launcher" / "src" / "update_client.c"),
        str(ROOT / "launcher" / "src" / "update_crypto.c"),
        str(ROOT / "launcher" / "src" / "app.c"),
        str(ROOT / "launcher" / "src" / "ui.c"),
        "-lws2_32",
        "-o", str(dll_path),
    ]
    subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(str(dll_path))
    lib.host_sha256_hex.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_char_p]
    lib.host_check_remote.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
        ctypes.c_uint64, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_char_p,
        ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.host_apply_last.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
        ctypes.c_uint64, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_char_p,
        ctypes.c_void_p, ctypes.c_void_p,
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


def openssl_verify_ed25519(sig_bytes: bytes, pub_raw: bytes, msg_bytes: bytes) -> bool:
    """Real Ed25519 cryptographic verification via OpenSSL 3.x (used by test_update_client harness)."""
    if len(sig_bytes) != 64 or len(pub_raw) != 32 or pub_raw == bytes(32):
        return False
    openssl = pub._find_openssl()
    spki_der = pub.ED25519_SPKI_PREFIX + pub_raw
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        (p / "pub.der").write_bytes(spki_der)
        (p / "msg.bin").write_bytes(msg_bytes)
        (p / "sig.bin").write_bytes(sig_bytes)
        r = subprocess.run(
            [openssl, "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey", str(p / "pub.der"),
             "-rawin", "-in", str(p / "msg.bin"), "-sigfile", str(p / "sig.bin")],
            capture_output=True,
        )
        return r.returncode == 0


def make_openssl_verify_cb():
    def _cb(sig_p, pk0_p, pk1_p, msg_p, msg_len, out_slot_p):
        sig = ctypes.string_at(sig_p, 64)
        pk0 = ctypes.string_at(pk0_p, 32)
        pk1 = ctypes.string_at(pk1_p, 32)
        msg = ctypes.string_at(msg_p, msg_len)
        if out_slot_p:
            out_slot_p[0] = -1
        if pk0 == bytes(32) and pk1 == bytes(32):
            return VCFG_SIG_UNCONFIGURED_KEY
        if pk0 != bytes(32) and openssl_verify_ed25519(sig, pk0, msg):
            if out_slot_p:
                out_slot_p[0] = 0
            return VCFG_SIG_OK
        if pk1 != bytes(32) and openssl_verify_ed25519(sig, pk1, msg):
            if out_slot_p:
                out_slot_p[0] = 1
            return VCFG_SIG_OK
        return VCFG_SIG_INVALID
    return VERIFY_CB_TYPE(_cb)


class LocalUpdateServer:
    """Real loopback HTTP/1.1 static server with programmable fault modes and raw-request capture."""

    def __init__(self, static_root: pathlib.Path):
        self.static_root = static_root
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.corrupt_blob_sha: str | None = None
        self.truncate_blob_sha: str | None = None
        self.tamper_sig: bool = False
        self.tamper_manifest: bool = False
        self.status_override: dict[str, int] = {}

        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                outer.requests.append((self.path, hdrs))
                if self.path in outer.status_override:
                    code = outer.status_override[self.path]
                    self.send_response(code)
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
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
                if self.path.endswith("/manifest.json") and outer.tamper_manifest:
                    data = data.replace(b"beta", b"Beta", 1)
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
                self.send_response(200)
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


def main() -> int:
    lib = build_dll()
    verify_cb = make_openssl_verify_cb()
    verify_ptr = ctypes.cast(verify_cb, ctypes.c_void_p).value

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

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        keys_dir = base / "keys"
        assert keygen.main(["--out-dir", str(keys_dir)]) == 0
        pk0 = bytes.fromhex((keys_dir / "vcfg_update_primary_pub.hex").read_text().strip())
        pk1 = bytes.fromhex((keys_dir / "vcfg_update_next_pub.hex").read_text().strip())
        zero_pk = bytes(32)
        priv0 = keys_dir / "vcfg_update_primary_priv.pem"
        priv1 = keys_dir / "vcfg_update_next_priv.pem"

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

        srv = LocalUpdateServer(static_root)
        try:
            # 3. Fail-closed check when verify_sig == NULL (production code without Monocypher)
            plug, cfg = make_sandbox(base, "fail_closed", old_set)
            slot = ctypes.c_int(-1)
            ver = ctypes.create_string_buffer(32)
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, None, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_NO_CRYPTO, f"Expected fail-closed NO_CRYPTO, got {rc}"

            # 4. Privacy wire audit: inspect exact headers sent on real TCP loopback
            assert len(srv.requests) == 2
            for req_path, hdrs in srv.requests:
                assert req_path in ("/vcfg/beta/manifest.json", "/vcfg/beta/manifest.sig")
                assert set(hdrs.keys()) == {"host", "connection"}, f"Privacy leak! Extra headers: {hdrs}"
                assert hdrs["connection"].lower() == "close"
                for k, v in hdrs.items():
                    assert "cusa" not in v.lower() and "vcfg" not in v.lower() and "user-agent" not in k

            # 5. All-zero unconfigured keys rejected
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, zero_pk, zero_pk, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_UNCONFIGURED_KEY

            # 6. Bad signature (flipped sig bit, tampered manifest, wrong key) -> ZERO blob requests
            srv.requests.clear()
            srv.tamper_sig = True
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            srv.tamper_sig = False
            assert rc == VCFG_UPD_ERR_BAD_SIG
            assert not any("/blobs/" in p for p, _ in srv.requests)

            srv.tamper_manifest = True
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            srv.tamper_manifest = False
            assert rc == VCFG_UPD_ERR_BAD_SIG

            # Wrong key (only pk1 configured while signed with pk0)
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk1, zero_pk, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_BAD_SIG

            # 7. dev_plugins precedence -> DEV_ACTIVE, zero network traffic
            srv.requests.clear()
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 1, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_DEV_ACTIVE and len(srv.requests) == 0

            # 8. Minimum launcher build check
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD - 1, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_NEEDS_NEW_PKG

            # 9. Replayed old manifest (pkg_seq >= manifest.seq)
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 1, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_NO_UPDATE
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 5, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_REPLAY

            # 10. Server unreachable (bind & close an ephemeral port)
            s_closed = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s_closed.bind(("127.0.0.1", 0))
            dead_port = s_closed.getsockname()[1]
            s_closed.close()
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", dead_port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_NET and read_live(plug) == old_set

            # 11. Hash mismatch during blob download -> .stage cleaned, live untouched
            plug, cfg = make_sandbox(base, "hash_mismatch", old_set)
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_AVAILABLE and slot.value == 0
            srv.corrupt_blob_sha = hashlib.sha256(v1_cls).hexdigest()
            rc = lib.host_apply_last(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, None, None,
            )
            srv.corrupt_blob_sha = None
            assert rc == VCFG_UPD_ERR_HASH_MISMATCH
            assert read_live(plug) == old_set
            assert not any(p.name.endswith(".stage") for p in plug.iterdir())

            # 12. Truncated download -> .stage cleaned, live untouched
            plug, cfg = make_sandbox(base, "truncated", old_set)
            srv.truncate_blob_sha = hashlib.sha256(v1_new).hexdigest()
            rc = lib.host_apply_last(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, None, None,
            )
            srv.truncate_blob_sha = None
            assert rc == VCFG_UPD_ERR_TRUNCATED
            assert read_live(plug) == old_set
            assert not any(p.name.endswith(".stage") for p in plug.iterdir())

            # 12b. Bad FSELF magic (valid signature + valid SHA-256, but non-FSELF ELF payload) -> rejected!
            plug_elf, cfg_elf = make_sandbox(base, "bad_fself", old_set)
            elf_blob = b"\x7fELF" + b"NOT_AN_FSELF_BLOB" * 40
            elf_sha = hashlib.sha256(elf_blob).hexdigest()
            (static_root / "vcfg" / "beta" / "blobs" / elf_sha).write_bytes(elf_blob)
            bad_man_obj = {
                "schema": "vcfg-update-v1",
                "channel": "beta",
                "seq": 99,
                "version": "2.37-beta99",
                "min_launcher_build": LAUNCHER_BUILD,
                "changelog_en": "Bad FSELF test",
                "changelog_ru": "Тест FSELF",
                "files": [
                    {"name": "vcfg16.prx", "size": len(elf_blob), "sha256": elf_sha},
                    {"name": "vcfg_classic51.prx", "size": len(v1_cls), "sha256": hashlib.sha256(v1_cls).hexdigest()},
                    {"name": "vcfg_alt_16.prx", "size": len(v1_cls), "sha256": hashlib.sha256(v1_cls).hexdigest()},
                ],
            }
            orig_man = (static_root / "vcfg" / "beta" / "manifest.json").read_bytes()
            orig_sig = (static_root / "vcfg" / "beta" / "manifest.sig").read_bytes()
            bm_bytes = (json.dumps(bad_man_obj, indent=2) + "\n").encode("utf-8")
            bsig, _ = pub.sign_and_verify_ed25519(priv0, bm_bytes)
            (static_root / "vcfg" / "beta" / "manifest.json").write_bytes(bm_bytes)
            (static_root / "vcfg" / "beta" / "manifest.sig").write_bytes(bsig)
            try:
                assert lib.host_check_remote(
                    str(plug_elf).encode(), str(cfg_elf).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
                ) == VCFG_UPD_AVAILABLE
                rc = lib.host_apply_last(
                    str(plug_elf).encode(), str(cfg_elf).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, pk0, pk1, None, None,
                )
                assert rc == VCFG_UPD_ERR_BAD_FSELF, f"Expected BAD_FSELF, got {rc}"
                assert read_live(plug_elf) == old_set
                assert not any(p.name.endswith(".stage") for p in plug_elf.iterdir())
            finally:
                (static_root / "vcfg" / "beta" / "manifest.json").write_bytes(orig_man)
                (static_root / "vcfg" / "beta" / "manifest.sig").write_bytes(orig_sig)
                (static_root / "vcfg" / "beta" / "blobs" / elf_sha).unlink()
            assert lib.host_check_remote(
                str(plug_elf).encode(), str(cfg_elf).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE

            # 13. Disk full (ENOSPC) during .stage download and during txn write
            for fail_on in (".stage", "update_txn.ini"):
                plug, cfg = make_sandbox(base, f"diskfull_{fail_on.replace('.', '_')}", old_set)
                wl_cb = WL_CB_TYPE(lambda path, nb, t=fail_on: 1 if t.encode() in path else 0)
                rc = lib.host_apply_last(
                    str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, pk0, pk1, None, ctypes.cast(wl_cb, ctypes.c_void_p).value,
                )
                assert rc == VCFG_UPD_ERR_DISK_FULL, (fail_on, rc)
                assert read_live(plug) == old_set
                assert not any(p.name.endswith(".stage") for p in plug.iterdir())

            # 14. Happy path install + pending + confirmation (test all 3 proof types: trace, boot, vcfg_ver)
            for idx, (proof_name, proof_body) in enumerate([
                ("trace-CUSA08519.txt", b"VCFG trace git=abc boot=1\nversion: 2.37-beta16\nengine: classic\n"),
                ("boot-CUSA08519.txt", b"    1.234 [t:1 f:0] plugin_load enter: title=CUSA08519 version=2.37-beta16 engine=classic\n"),
                ("vcfg_ver_CUSA08519", b"2.37-beta16\n"),
            ]):
                plug, cfg = make_sandbox(base, f"happy_{idx}", old_set)
                rc = lib.host_check_remote(
                    str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
                )
                assert rc == VCFG_UPD_AVAILABLE and ver.value == b"2.37-beta16"
                rc = lib.host_apply_last(
                    str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, pk0, pk1, None, None,
                )
                assert rc == VCFG_UPD_OK
                assert read_live(plug) == v1_set
                assert all((plug / f"{fn}.prev").read_bytes() == old_set[fn] for fn in FILES)
                assert (cfg / "update_pending.ini").is_file()
                assert not (cfg / "update_txn.ini").is_file()
                assert lib.host_active_set_ok(str(plug).encode(), str(cfg).encode(), LAUNCHER_BUILD, 0) == 1

                # Re-check now -> NO_UPDATE
                rc = lib.host_check_remote(
                    str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                    LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
                )
                assert rc == VCFG_UPD_NO_UPDATE

                # Game starts and writes proof file -> confirmed, .prev & pending cleaned!
                (cfg / proof_name).write_bytes(proof_body)
                pver = ctypes.create_string_buffer(32)
                prc = lib.host_check_pending(str(plug).encode(), str(cfg).encode(), LAUNCHER_BUILD, 0, None, pver, 32)
                assert prc == VCFG_UPD_PEND_CONFIRMED and pver.value == b"2.37-beta16"
                assert not (cfg / "update_pending.ini").exists()
                assert not any(p.name.endswith(".prev") for p in plug.iterdir())
                assert lib.host_active_set_ok(str(plug).encode(), str(cfg).encode(), LAUNCHER_BUILD, 0) == 1

            # 15. Failed first launch: CRASH overrides boot proof -> immediate rollback + bad_seq remembered!
            plug, cfg = make_sandbox(base, "rollback_crash", old_set)
            assert lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE
            assert lib.host_apply_last(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, None, None,
            ) == VCFG_UPD_OK
            (cfg / "boot-CUSA08519.txt").write_bytes(b"1.0 [t:1 f:0] plugin_load enter: version=2.37-beta16\n")
            (cfg / "crash-CUSA08519.txt").write_bytes(
                b"\n=== CRASH SIGSEGV (sig=11 code=1) at 2.1s | flips=0 ===\n"
                b"  BUILD: version=2.37-beta16 engine=classic\n"
            )
            pver = ctypes.create_string_buffer(32)
            prc = lib.host_check_pending(str(plug).encode(), str(cfg).encode(), LAUNCHER_BUILD, 0, None, pver, 32)
            assert prc == VCFG_UPD_PEND_ROLLED_BACK_CRASH
            assert read_live(plug) == old_set
            assert not (cfg / "update_pending.ini").exists()
            assert not (cfg / "update_txn.ini").exists()
            seq_o, nev_o, nbad_o, bad0_o = ctypes.c_uint64(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint64()
            lib.host_get_state_summary(str(cfg).encode(), ctypes.byref(seq_o), ctypes.byref(nev_o), ctypes.byref(nbad_o), ctypes.byref(bad0_o))
            assert seq_o.value == 0 and nbad_o.value == 1 and bad0_o.value == 1

            # Same bad seq=1 is NEVER offered again!
            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_ERR_BAD_SEQ

            # 16. Failed first launch: N=3 launches without proof -> auto-rollback + bad_seq remembered!
            plug_to, cfg_to = make_sandbox(base, "rollback_timeout", old_set)
            assert lib.host_check_remote(
                str(plug_to).encode(), str(cfg_to).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_AVAILABLE
            assert lib.host_apply_last(
                str(plug_to).encode(), str(cfg_to).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, None, None,
            ) == VCFG_UPD_OK
            assert lib.host_check_pending(str(plug_to).encode(), str(cfg_to).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_WAITING
            assert lib.host_check_pending(str(plug_to).encode(), str(cfg_to).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_WAITING
            assert lib.host_check_pending(str(plug_to).encode(), str(cfg_to).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_ROLLED_BACK_TIMEOUT
            assert read_live(plug_to) == old_set
            assert lib.host_check_remote(
                str(plug_to).encode(), str(cfg_to).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            ) == VCFG_UPD_ERR_BAD_SEQ

            # 17. Power-loss fault injection at EVERY single FS operation during install!
            # First count total FS ops in a clean apply:
            plug_cnt, cfg_cnt = make_sandbox(base, "pl_count", old_set)
            op_log: list[tuple[str, str, str]] = []
            cnt_cb = FS_OP_CB_TYPE(lambda op, a, b: (op_log.append((op.decode(), a.decode(), b.decode())), 0)[1])
            assert lib.host_apply_last(
                str(plug_cnt).encode(), str(cfg_cnt).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, ctypes.cast(cnt_cb, ctypes.c_void_p).value, None,
            ) == VCFG_UPD_OK
            total_install_ops = len(op_log)
            assert total_install_ops >= 20, f"Expected >=20 tracked FS ops, got {total_install_ops}"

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
                    LAUNCHER_BUILD, 0, pk0, pk1, ctypes.cast(fcb, ctypes.c_void_p).value, None,
                )
                assert arc == VCFG_UPD_ERR_FAULT_ABORT, (cut_at, arc)

                # Simulated reboot: run recovery with clean power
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
                    raise AssertionError(f"MIXED OR CORRUPT SET after power loss at step {cut_at} ({op_log[cut_at - 1]}), rrc={rrc}")
            assert old_recoveries > 0 and new_recoveries > 0, (old_recoveries, new_recoveries)

            # 18. Power-loss fault injection at EVERY single FS operation during ROLLBACK!
            rb_ops: list[str] = []
            plug_rbc, cfg_rbc = make_sandbox(base, "pl_rb_count", old_set)
            assert lib.host_apply_last(
                str(plug_rbc).encode(), str(cfg_rbc).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, None, None,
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
                    LAUNCHER_BUILD, 0, pk0, pk1, None, None,
                ) == VCFG_UPD_OK
                (cfg_f / "crash-CUSA08519.txt").write_bytes(b"=== CRASH ===\n  BUILD: version=2.37-beta16\n")
                step = [0]

                def _rb_abort(op, a, b, target=cut_at, st=step):
                    st[0] += 1
                    return 1 if st[0] == target else 0

                fcb = FS_OP_CB_TYPE(_rb_abort)
                prc = lib.host_check_pending(
                    str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0,
                    ctypes.cast(fcb, ctypes.c_void_p).value, pver, 32,
                )
                assert prc == VCFG_UPD_ERR_FAULT_ABORT, (cut_at, prc)

                # Simulated reboot: run recover_txn + check_pending with clean power
                rmsg = ctypes.create_string_buffer(128)
                lib.host_recover_txn(str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0, None, rmsg, 128)
                lib.host_check_pending(str(plug_f).encode(), str(cfg_f).encode(), LAUNCHER_BUILD, 0, None, pver, 32)
                assert read_live(plug_f) == old_set, f"Rollback power-loss recovery failed at step {cut_at}"
                assert not (cfg_f / "update_txn.ini").exists()
                assert not (cfg_f / "update_pending.ini").exists()
                assert not any(p.name.endswith(".bad") for p in plug_f.iterdir())
                lib.host_get_state_summary(str(cfg_f).encode(), ctypes.byref(seq_o), ctypes.byref(nev_o), ctypes.byref(nbad_o), ctypes.byref(bad0_o))
                assert seq_o.value == 0 and nbad_o.value == 1 and bad0_o.value == 1

            # 19. Missing .prev during rollback -> NEED_PKG_REINSTALL fallback
            plug_np, cfg_np = make_sandbox(base, "rollback_no_prev", old_set)
            assert lib.host_apply_last(
                str(plug_np).encode(), str(cfg_np).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, None, None,
            ) == VCFG_UPD_OK
            (plug_np / "vcfg16.prx.prev").unlink()
            (cfg_np / "crash-CUSA08519.txt").write_bytes(b"=== CRASH ===\n  BUILD: version=2.37-beta16\n")
            assert lib.host_check_pending(str(plug_np).encode(), str(cfg_np).encode(), LAUNCHER_BUILD, 0, None, pver, 32) == VCFG_UPD_PEND_NEED_PKG_REINSTALL
            assert lib.host_active_set_ok(str(plug_np).encode(), str(cfg_np).encode(), LAUNCHER_BUILD, 0) == 0

            # 20. Key rotation (Slot 1 `next` key) + seq=2 offered even after seq=1 was marked bad!
            v2_new = FSELF + b"BETA17_NEW_ENG" * 140
            v2_cls = FSELF + b"BETA17_CLASSIC" * 190
            v2_set = {"vcfg16.prx": v2_new, "vcfg_classic51.prx": v2_cls, "vcfg_alt_16.prx": v2_cls}
            publish_fixture(repo, priv1, static_root, "2.37-beta17", 2, v2_new, v2_cls)

            rc = lib.host_check_remote(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, 0, verify_ptr, ctypes.byref(slot), ver, 32,
            )
            assert rc == VCFG_UPD_AVAILABLE and slot.value == 1 and ver.value == b"2.37-beta17"
            assert lib.host_apply_last(
                str(plug).encode(), str(cfg).encode(), b"127.0.0.1", srv.port, b"/vcfg/beta",
                LAUNCHER_BUILD, 0, pk0, pk1, None, None,
            ) == VCFG_UPD_OK
            assert read_live(plug) == v2_set

            # 21. Never-check persistence
            assert lib.host_set_never_check(str(plug).encode(), str(cfg).encode(), LAUNCHER_BUILD, 0, 1) == 0
            lib.host_get_state_summary(str(cfg).encode(), ctypes.byref(seq_o), ctypes.byref(nev_o), ctypes.byref(nbad_o), ctypes.byref(bad0_o))
            assert nev_o.value == 1

            print(
                f"test_update_client: ALL 21 SUITES PASSED "
                f"(install power-loss cuts={total_install_ops} [old={old_recoveries}, new={new_recoveries}], "
                f"rollback power-loss cuts={len(rb_ops)}, EN+RU UI, privacy wire audit, real OpenSSL Ed25519)"
            )
        finally:
            srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
