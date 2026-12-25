// mem_fit.h: beta21 fit margins for NEW plugin allocations after boot (items 1b, 3, 4, 5 of the memory design).
// Pure functions: no SDK include, host-testable. mem_avail_now() (main.c) fills MemAvail.
// Existing boot paths keep their own margins (scan_margin(), NP_SLIM_MARGIN); only new allocations use these.
#pragma once
#include <stddef.h>

typedef struct { size_t dm_big2m, dm_big64k, flex, sysflex; } MemAvail;

#define MF_DM_MARGIN   ((size_t)32u << 20)   /* DirectMemory: keeps the L2 LOWMEM 8 MB rule intact */
#define MF_FLEX_MARGIN ((size_t)6u << 20)
#define MF_SYS_MARGIN  ((size_t)16u << 20)

static inline size_t mf_r2m(size_t n)  { return (n + 0x1FFFFFu) & ~(size_t)0x1FFFFFu; }
static inline size_t mf_r64k(size_t n) { return (n + 0xFFFFu) & ~(size_t)0xFFFFu; }
static inline int mf_fit_dm(const MemAvail *a, size_t n)   { return a->dm_big2m >= mf_r2m(n) + MF_DM_MARGIN; }
static inline int mf_fit_flex(const MemAvail *a, size_t n) { return a->flex     >= n + MF_FLEX_MARGIN; }
static inline int mf_fit_sys(const MemAvail *a, size_t n)  { return a->sysflex  >= n + MF_SYS_MARGIN; }
