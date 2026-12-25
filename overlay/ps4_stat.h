// ps4_stat.h: the struct stat the PS4 kernel really fills, and sceKernelStat / sceKernelFstat wrappers that read it.
//
// The OpenOrbis toolchain declares OrbisKernelStat as its musl/FreeBSD-12 struct stat (st_mode at 8, st_mtim at 48,
// st_size at 80, 128 bytes). The PS4 kernel is FreeBSD 9 based and fills the FreeBSD-9 struct stat below (120 bytes).
// Read through OrbisKernelStat, "st_mtim.tv_sec" is the real tv_nsec, "st_mtim.tv_nsec" the real st_ctim.tv_sec,
// "st_size" the real st_blocks, and "st_mode" (32 bits) has st_nlink in its upper half. Console evidence (2026-12-18):
// a 67-byte crash file, written over FTP, read back st_size 8 (its blocks) and st_mtim.tv_sec 0 (its nsec).
//
// Every reader of a stat result goes through ps4_stat / ps4_fstat and Ps4Stat; nothing reads OrbisKernelStat fields.
// The kernel writes into a 512-byte buffer, so a larger struct on some firmware cannot overrun the caller's stack.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef struct {
    int64_t tv_sec;
    int64_t tv_nsec;
} Ps4Timespec;

// FreeBSD 9 sys/stat.h, amd64
typedef struct {
    uint32_t st_dev;
    uint32_t st_ino;
    uint16_t st_mode;
    uint16_t st_nlink;
    uint32_t st_uid;
    uint32_t st_gid;
    uint32_t st_rdev;
    Ps4Timespec st_atim;
    Ps4Timespec st_mtim;
    Ps4Timespec st_ctim;
    int64_t st_size;
    int64_t st_blocks;
    uint32_t st_blksize;
    uint32_t st_flags;
    uint32_t st_gen;
    int32_t st_lspare;
    Ps4Timespec st_birthtim;
} Ps4Stat;

_Static_assert(offsetof(Ps4Stat, st_mode) == 8, "FreeBSD 9 st_mode at 8");
_Static_assert(offsetof(Ps4Stat, st_nlink) == 10, "FreeBSD 9 st_nlink at 10");
_Static_assert(offsetof(Ps4Stat, st_atim) == 24, "FreeBSD 9 st_atim at 24");
_Static_assert(offsetof(Ps4Stat, st_mtim) == 40, "FreeBSD 9 st_mtim.tv_sec at 40");
_Static_assert(offsetof(Ps4Stat, st_mtim) + offsetof(Ps4Timespec, tv_nsec) == 48, "FreeBSD 9 st_mtim.tv_nsec at 48");
_Static_assert(offsetof(Ps4Stat, st_ctim) == 56, "FreeBSD 9 st_ctim at 56");
_Static_assert(offsetof(Ps4Stat, st_size) == 72, "FreeBSD 9 st_size at 72");
_Static_assert(offsetof(Ps4Stat, st_blocks) == 80, "FreeBSD 9 st_blocks at 80");
_Static_assert(offsetof(Ps4Stat, st_blksize) == 88, "FreeBSD 9 st_blksize at 88");
_Static_assert(offsetof(Ps4Stat, st_birthtim) == 104, "FreeBSD 9 st_birthtim at 104");
_Static_assert(sizeof(Ps4Stat) == 120, "FreeBSD 9 struct stat is 120 bytes");

// What builds up to 2.37-beta21 4066ebfb read and stored through OrbisKernelStat (byte 48 and byte 80): state files
// written by them (betaexp "crash =", memstrike "crash =") hold these values. Use only to recognise such old state.
static inline int64_t ps4_stat_legacy_mtime(const Ps4Stat *s) { return s->st_mtim.tv_nsec; }
static inline int64_t ps4_stat_legacy_size(const Ps4Stat *s) { return s->st_blocks; }

#if defined(__PS4__) || defined(PS4_STAT_WRAPPERS)
#ifdef __PS4__
#include <orbis/libkernel.h>
#endif
typedef union {
    Ps4Stat st;
    uint8_t raw[512];
} Ps4StatBuf;

// rc of sceKernelStat; *out is all zero when it fails
static inline int ps4_stat(const char *path, Ps4Stat *out)
{
    Ps4StatBuf u;
    memset(&u, 0, sizeof(u));
    int rc = (int)sceKernelStat(path, (OrbisKernelStat *)(void *)&u);
    if (rc != 0) memset(&u, 0, sizeof(u));
    *out = u.st;
    return rc;
}
// rc of sceKernelFstat; *out is all zero when it fails
static inline int ps4_fstat(int fd, Ps4Stat *out)
{
    Ps4StatBuf u;
    memset(&u, 0, sizeof(u));
    int rc = (int)sceKernelFstat(fd, (OrbisKernelStat *)(void *)&u);
    if (rc != 0) memset(&u, 0, sizeof(u));
    *out = u.st;
    return rc;
}
#endif
