/* ucontext for Windows on fibers: what the shader runners need (a lane runs until it switches to the next one) */
#pragma once
#include <stddef.h>
#include <intrin.h>
__declspec(dllimport) void *__stdcall ConvertThreadToFiber(void *);
__declspec(dllimport) int __stdcall IsThreadAFiber(void);
__declspec(dllimport) void *__stdcall CreateFiber(size_t, void(__stdcall *)(void *), void *);
__declspec(dllimport) void __stdcall DeleteFiber(void *);
__declspec(dllimport) void __stdcall SwitchToFiber(void *);
typedef struct ucontext_t { struct { void *ss_sp; size_t ss_size; } uc_stack; struct ucontext_t *uc_link; void *fiber; void (*fn)(int); int arg; } ucontext_t;
#pragma comment(lib, "kernel32.lib")
static void __stdcall uc_entry(void *p) { ucontext_t *u = p; u->fn(u->arg); }
static inline int getcontext(ucontext_t *u) { (void)u; return 0; }
static inline void makecontext(ucontext_t *u, void (*fn)(void), int n, int arg)
{ (void)n; if (u->fiber) DeleteFiber(u->fiber); u->fn = (void (*)(int))fn; u->arg = arg; u->fiber = CreateFiber(65536, uc_entry, u); }
static inline void *uc_self(void) { return IsThreadAFiber() ? (void *)__readgsqword(0x20) : ConvertThreadToFiber(0); }
static inline int swapcontext(ucontext_t *from, ucontext_t *to) { from->fiber = uc_self(); SwitchToFiber(to->fiber); return 0; }
static inline int setcontext(ucontext_t *to) { SwitchToFiber(to->fiber); return 0; }
