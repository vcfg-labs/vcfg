// VCFG beta self-update client: manifest verification, atomic switch, power-loss recovery,
// first-launch confirmation, and automatic rollback.
// Runs ONLY inside the launcher app, never inside a game plugin process.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "update_crypto.h"

#define VCFG_UPD_NFILES              3
#define VCFG_UPD_MAX_MANIFEST        16384u
#define VCFG_UPD_SIG_LEN             64u
#define VCFG_UPD_MIN_BLOB            64u
#define VCFG_UPD_MAX_BLOB            (32u << 20)
#define VCFG_UPD_MAX_BAD_SEQS        32
#define VCFG_UPD_DEFAULT_MAX_ATTEMPT 3

// Expected live plugin filenames (strict allowlist; order matches launcher/src/main.c k_files).
extern const char *const k_vcfg_upd_files[VCFG_UPD_NFILES];

typedef struct {
    char     name[32];
    uint64_t size;
    uint8_t  sha256[32];
    char     sha256_hex[65];
} VcfgUpdFileSpec;

typedef struct {
    char            channel[16];
    uint64_t        seq;
    char            version[32];
    uint64_t        min_launcher_build;
    char            changelog_en[160];
    char            changelog_ru[160];
    VcfgUpdFileSpec files[VCFG_UPD_NFILES];
} VcfgUpdManifest;

typedef struct {
    uint64_t        installed_seq;
    char            installed_ver[32];
    uint64_t        for_build;
    int             never_check;
    uint64_t        bad_seqs[VCFG_UPD_MAX_BAD_SEQS];
    int             n_bad_seqs;
    int             has_hashes;
    VcfgUpdFileSpec live[VCFG_UPD_NFILES];
} VcfgUpdState;

typedef struct {
    uint64_t        seq;
    char            version[32];
    uint64_t        prev_seq;
    char            prev_ver[32];
    uint64_t        for_build;
    int             attempts;
    int             max_attempts;
    VcfgUpdFileSpec prev[VCFG_UPD_NFILES];
    VcfgUpdFileSpec next[VCFG_UPD_NFILES];
} VcfgUpdPending;

typedef enum {
    VCFG_UPD_OK = 0,
    VCFG_UPD_NO_UPDATE = 1,
    VCFG_UPD_AVAILABLE = 2,
    VCFG_UPD_NEEDS_NEW_PKG = 3,
    VCFG_UPD_DEV_ACTIVE = 4,
    VCFG_UPD_ERR_NET = -1,
    VCFG_UPD_ERR_HTTP = -2,
    VCFG_UPD_ERR_TRUNCATED = -3,
    VCFG_UPD_ERR_TOO_LARGE = -4,
    VCFG_UPD_ERR_BAD_SIG = -5,
    VCFG_UPD_ERR_NO_CRYPTO = -6,
    VCFG_UPD_ERR_UNCONFIGURED_KEY = -7,
    VCFG_UPD_ERR_BAD_MANIFEST = -8,
    VCFG_UPD_ERR_REPLAY = -9,
    VCFG_UPD_ERR_BAD_SEQ = -10,
    VCFG_UPD_ERR_HASH_MISMATCH = -11,
    VCFG_UPD_ERR_BAD_FSELF = -12,
    VCFG_UPD_ERR_DISK_FULL = -13,
    VCFG_UPD_ERR_FS = -14,
    VCFG_UPD_ERR_FAULT_ABORT = -15
} VcfgUpdStatus;

typedef enum {
    VCFG_UPD_REC_NONE = 0,
    VCFG_UPD_REC_ROLLED_BACK_OLD = 1,
    VCFG_UPD_REC_COMPLETED_NEW = 2,
    VCFG_UPD_REC_COMPLETED_ROLLBACK = 3,
    VCFG_UPD_REC_NEED_PKG_REINSTALL = 4
} VcfgUpdRecoveryResult;

typedef enum {
    VCFG_UPD_PEND_NONE = 0,
    VCFG_UPD_PEND_CONFIRMED = 1,
    VCFG_UPD_PEND_WAITING = 2,
    VCFG_UPD_PEND_ROLLED_BACK_CRASH = 3,
    VCFG_UPD_PEND_ROLLED_BACK_TIMEOUT = 4,
    VCFG_UPD_PEND_NEED_PKG_REINSTALL = 5,
    VCFG_UPD_PEND_CLEARED_NEW_PKG = 6
} VcfgUpdPendingResult;

typedef int (*VcfgUpdHttpWriteCb)(void *ud, const uint8_t *data, size_t len);
typedef void (*VcfgUpdProgressCb)(void *ud, int stage, size_t done, size_t total);

typedef struct VcfgUpdateOps {
    void *ctx;
    // Privacy-strict HTTP GET: returns 0 on HTTP 200 with complete body, negative VCFG_UPD_ERR_* otherwise.
    // If NULL, uses the built-in non-blocking POSIX TCP HTTP/1.1 GET client.
    int (*http_get)(void *ctx, const char *host, int port, const char *path,
                    size_t max_bytes, int timeout_sec,
                    VcfgUpdHttpWriteCb write_cb, void *write_ud,
                    size_t *out_bytes);
    // Signature verifier callback. If NULL, uses vcfg_ed25519_verify_any_slot() (fail-closed without Monocypher).
    int (*verify_sig)(void *ctx, const uint8_t sig[64],
                      const uint8_t pk_primary[32], const uint8_t pk_next[32],
                      const uint8_t *msg, size_t msg_len, int *out_slot);
    // Optional fault-injection hooks for host tests (NULL in production):
    // on_fs_op: called right before or after a filesystem mutation; return non-zero to simulate instant power loss.
    int (*on_fs_op)(void *ctx, const char *op, const char *a, const char *b);
    // on_write_limit: optional write budget check; return non-zero to simulate ENOSPC (disk full).
    int (*on_write_limit)(void *ctx, const char *path, size_t nbytes);
    // Optional UI progress callback (stage: 0=manifest, 1=download, 2=verify, 3=switch).
    VcfgUpdProgressCb on_progress;
    void *progress_ud;
    // Optional HTTP timeout override in seconds for host tests (0 = production default 10s/120s).
    int http_timeout_override_sec;
} VcfgUpdateOps;

typedef struct {
    const char *plug_dir;          // e.g. "/data/GoldHEN/plugins" (no trailing slash)
    const char *cfg_dir;           // e.g. "/data/bb_probe" (no trailing slash)
    const char *host;              // e.g. "SERVER"
    int         port;              // e.g. 80
    const char *base_path;         // e.g. "/vcfg/beta" (no trailing slash)
    uint64_t    launcher_build;    // VCFG_BUILD_EPOCH
    uint64_t    pkg_seq;           // VCFG_PKG_UPDATE_SEQ
    const uint8_t *pk_primary;     // 32-byte primary Ed25519 pubkey
    const uint8_t *pk_next;        // 32-byte standby Ed25519 pubkey
} VcfgUpdateEnv;

// Parse and strictly validate manifest.json bytes (returns VCFG_UPD_OK or VCFG_UPD_ERR_BAD_MANIFEST).
int vcfg_update_parse_manifest(const uint8_t *json, size_t len, VcfgUpdManifest *out);

// Load / save persistent update_state.ini.
int vcfg_update_load_state(const char *cfg_dir, VcfgUpdState *st);
int vcfg_update_save_state(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops, const VcfgUpdState *st);
int vcfg_update_is_bad_seq(const VcfgUpdState *st, uint64_t seq);
void vcfg_update_add_bad_seq(VcfgUpdState *st, uint64_t seq);

// Returns 1 if update_state.ini records a verified self-updated plugin set for env->launcher_build
// and every live plugin file in env->plug_dir matches its recorded size + SHA-256.
int vcfg_update_active_set_ok(const VcfgUpdateEnv *env);

// Compute total download bytes (accounting for identical SHA-256 blobs downloaded once).
uint64_t vcfg_update_download_bytes(const VcfgUpdManifest *m);

// Startup step 1: recover from any interrupted update_txn.ini (power loss during switch or rollback)
// and remove orphan .stage / .bad files.
int vcfg_update_recover_txn(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                            char *msg_out, size_t msg_cap);

// Startup step 2: inspect update_pending.ini against /data/bb_probe/ logs (crash-*, trace-*, boot-*, vcfg_ver_*).
// Confirms update (cleaning .prev), increments attempts, or triggers atomic rollback + bad_seqs recording.
int vcfg_update_check_pending(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                              char *ver_out, size_t ver_cap);

// Fetch manifest.json + manifest.sig over plain HTTP, verify Ed25519 signature, schema, channel,
// monotonic seq, bad_seqs, and min_launcher_build. Does NOT modify plugins on disk.
int vcfg_update_check_remote(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                             int dev_active, VcfgUpdManifest *out_manifest,
                             int *out_key_slot);

// Apply a previously verified manifest: download to .stage, verify FSELF + size + SHA-256,
// journal update_txn.ini, switch live -> .prev and .stage -> live, verify live + .prev,
// commit update_pending.ini + update_state.ini, remove update_txn.ini.
// Never called without explicit user consent.
int vcfg_update_apply(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                      const VcfgUpdManifest *m);

// Reset active self-updated state when user manually reinstalls PKG plugins (Cross on 04 PLUGIN).
// Preserves never_check and bad_seqs.
void vcfg_update_on_pkg_reinstall(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops);

// Incremental HTTP/1.1 response parser used by vcfg_update_http_get_builtin()
// (exposed so host tests and ASan/UBSan fuzzers exercise the exact production parser).
typedef struct {
    char               hbuf[4096];
    size_t             hlen;
    int                got_hdr;
    int                has_cl;
    uint64_t           content_length;
    size_t             max_bytes;
    size_t             body_got;
    VcfgUpdHttpWriteCb write_cb;
    void              *write_ud;
} VcfgHttpParser;

void vcfg_update_http_parser_init(VcfgHttpParser *p, size_t max_bytes,
                                  VcfgUpdHttpWriteCb write_cb, void *write_ud);
int  vcfg_update_http_parser_feed(VcfgHttpParser *p, const uint8_t *data, size_t len);
int  vcfg_update_http_parser_finish(const VcfgHttpParser *p);

// Built-in privacy-strict HTTP/1.1 GET (exposed so host tests can exercise the real wire client).
int vcfg_update_http_get_builtin(void *ctx, const char *host, int port, const char *path,
                                 size_t max_bytes, int timeout_sec,
                                 VcfgUpdHttpWriteCb write_cb, void *write_ud,
                                 size_t *out_bytes);
