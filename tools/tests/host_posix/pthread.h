/* <pthread.h> for host tests on Windows (host_cc.cmd(posix=True)): create and join. */
#ifndef VCFG_HOST_PTHREAD_H
#define VCFG_HOST_PTHREAD_H
#include <process.h>
#include <stdint.h>
#include <stdlib.h>
__declspec(dllimport) unsigned long __stdcall WaitForSingleObject(void *h, unsigned long ms);
__declspec(dllimport) int __stdcall CloseHandle(void *h);
__declspec(dllimport) int __stdcall SwitchToThread(void);
#define sched_yield() SwitchToThread()
typedef struct host_thread { void *(*fn)(void *); void *arg, *ret; uintptr_t h; } *pthread_t;
static __attribute__((unused)) unsigned __stdcall host_thread_main(void *p)
{
    pthread_t t = (pthread_t)p;
    t->ret = t->fn(t->arg);
    return 0;
}
typedef struct { void *p; } pthread_mutex_t;   /* an SRWLOCK */
#define PTHREAD_MUTEX_INITIALIZER { 0 }
__declspec(dllimport) void __stdcall AcquireSRWLockExclusive(void *l);
__declspec(dllimport) void __stdcall ReleaseSRWLockExclusive(void *l);
#define pthread_mutex_lock(m) (AcquireSRWLockExclusive(m), 0)
#define pthread_mutex_unlock(m) (ReleaseSRWLockExclusive(m), 0)
static __inline__ __attribute__((unused)) int pthread_create(pthread_t *out, const void *attr, void *(*fn)(void *), void *arg)
{
    pthread_t t = (pthread_t)calloc(1, sizeof(*t));
    (void)attr;
    if (!t) return -1;
    t->fn = fn; t->arg = arg;
    t->h = _beginthreadex(NULL, 0, host_thread_main, t, 0, NULL);
    if (!t->h) { free(t); return -1; }
    *out = t;
    return 0;
}
static __inline__ __attribute__((unused)) int pthread_join(pthread_t t, void **ret)
{
    WaitForSingleObject((void *)t->h, 0xffffffffu);
    CloseHandle((void *)t->h);
    if (ret) *ret = t->ret;
    free(t);
    return 0;
}
#endif
