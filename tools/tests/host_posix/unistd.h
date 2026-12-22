/* <unistd.h> for host tests on Windows, also force-included by host_cc.cmd(posix=True): the POSIX calls product headers
   use on their host branch, and files / stdout without \r. */
#ifndef VCFG_HOST_UNISTD_H
#define VCFG_HOST_UNISTD_H
#include <direct.h>
#include <fcntl.h>
#include <io.h>
#include <process.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
typedef int64_t ssize_t;
#define fsync(fd) _commit(fd)
#define mkdir(p, m) ((void)(m), _mkdir(p))
/* POSIX rename replaces an existing file, the CRT's refuses */
static __inline__ __attribute__((unused)) int host_rename(const char *a, const char *b)
{
    if (_access(a, 0) != 0) return -1;
    remove(b);
    return (rename)(a, b);
}
#define rename(a, b) host_rename((a), (b))
__declspec(dllimport) void __stdcall Sleep(unsigned long ms);
static __inline__ __attribute__((unused)) void usleep(unsigned us) { Sleep(us / 1000u); }
#ifndef CLOCK_MONOTONIC
#define CLOCK_MONOTONIC 1
static __inline__ __attribute__((unused)) int clock_gettime(int id, struct timespec *ts)
{
    (void)id;
    return timespec_get(ts, TIME_UTC) == TIME_UTC ? 0 : -1;
}
#endif
static __attribute__((constructor)) void host_no_crlf(void)
{
    _set_fmode(_O_BINARY);
    _setmode(0, _O_BINARY);
    _setmode(1, _O_BINARY);
    _setmode(2, _O_BINARY);
}
#endif
