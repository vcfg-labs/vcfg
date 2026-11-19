// Compiled-in Ed25519 public keys and default endpoint for VCFG beta self-update.
//
// KEY POLICY:
// - Private keys NEVER enter this repository (guarded by .gitignore and tools/update/keygen.py).
// - All-zero public key slots are ALWAYS rejected by vcfg_ed25519_verify() (fail-closed).
// - Slot 0 (k_update_pk_primary): active release signing key.
// - Slot 1 (k_update_pk_next):    offline standby key for emergency rotation if Slot 0 leaks.
//   To populate both slots before building the open-beta PKG, run:
//     python tools/update/keygen.py --out-dir <OUTSIDE_REPO_KEY_DIR> --c-header
//   and paste the generated arrays below.
#pragma once
#include <stdint.h>

#ifndef VCFG_ENABLE_SELF_UPDATE
#define VCFG_ENABLE_SELF_UPDATE 1
#endif

// Sequence number of the plugins bundled inside THIS launcher PKG (0 for first beta PKG).
// Any self-update manifest with seq <= VCFG_PKG_UPDATE_SEQ is rejected as older/equal.
#ifndef VCFG_PKG_UPDATE_SEQ
#define VCFG_PKG_UPDATE_SEQ 0ull
#endif

// Default static update server (plain HTTP; security relies exclusively on Ed25519 + SHA-256).
#ifndef VCFG_UPDATE_DEFAULT_HOST
#define VCFG_UPDATE_DEFAULT_HOST "SERVER"
#endif

#ifndef VCFG_UPDATE_DEFAULT_PORT
#define VCFG_UPDATE_DEFAULT_PORT 80
#endif

#ifndef VCFG_UPDATE_DEFAULT_PATH
#define VCFG_UPDATE_DEFAULT_PATH "/vcfg/beta"
#endif

#if defined(__PS4__) && (defined(VCFG_HOST_TEST) || defined(VCFG_TEST_KEYS_HEADER))
#  error "Host test defines and test Ed25519 keys are forbidden on PS4 builds!"
#endif

#if defined(VCFG_TEST_KEYS_HEADER)
#  if !defined(VCFG_HOST_TEST)
#    error "VCFG_TEST_KEYS_HEADER requires VCFG_HOST_TEST and is forbidden in release builds!"
#  endif
#  include VCFG_TEST_KEYS_HEADER
#else
// Slot 0: Primary Ed25519 public key (32 bytes). All-zero = unconfigured (fails closed).
static const uint8_t k_update_pk_primary[32] = {
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

// Slot 1: Standby "next" Ed25519 public key (32 bytes) for key rotation on primary key leak.
// Keep its private key offline. All-zero = slot disabled.
static const uint8_t k_update_pk_next[32] = {
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};
#endif
