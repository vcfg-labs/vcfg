// host_ps4_stat.h: overlay/ps4_stat.h on the host, for suites that build launcher code. sceKernelStat fills the bytes the PS4 kernel writes
// (FreeBSD 9: st_mtim.tv_sec at 40, st_size at 72, st_blocks at 80), so the launcher's file_stat runs as it does on the console.
// HOST_STAT_PATH(p): the host path of a console path (default: the path itself). Define it before the include.
#pragma once
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#ifndef HOST_STAT_PATH
#define HOST_STAT_PATH(p) (p)
#endif
typedef struct stat OrbisKernelStat;   // the name only: ps4_stat.h passes its own buffer
static int sceKernelStat(const char *path, OrbisKernelStat *out)
{
    struct stat st;
    if (stat(HOST_STAT_PATH(path), &st) != 0) return (int)0x80020002;
    const int64_t mt = (int64_t)st.st_mtime, sz = (int64_t)st.st_size, bl = (sz + 511) / 512;
    uint8_t *b = (uint8_t *)out;
    memset(b, 0, 120);
    memcpy(b + 40, &mt, 8);
    memcpy(b + 72, &sz, 8);
    memcpy(b + 80, &bl, 8);
    return 0;
}
static inline int sceKernelFstat(int fd, OrbisKernelStat *out) { (void)fd; (void)out; return -1; }
#define PS4_STAT_WRAPPERS 1
#include "../../overlay/ps4_stat.h"
