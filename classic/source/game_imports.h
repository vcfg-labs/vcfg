// GAME IMPORTS (feat120 CAP): the game's own calls of a system function, found in the running image. The game reaches a
// system function through one 8-byte slot of its image that holds the function's address: "jmp [rip + slot]" is the stub
// every call goes to, "call [rip + slot]" is a direct one. So: the slot by the address in it, the stubs by the slot, the
// calls by the stub. Pure functions; neomap.h and waitmap.h use them.
#pragma once
/* gimp core (pure: tools/tests/test_neomap.py compiles it on the PC, behind the core of render_scale.h) */
// The first 16-byte step at or after a that has, at one of its 16 offsets, a 4-byte distance to a target in [t, t + width),
// counted from behind the 4 bytes: the operand of every relative call, jump and RIP-relative access without an immediate.
// width is a power of two. Steps while a < end and reads up to 19 bytes past the last step. In assembly for the same
// reason as rs_step.
static const uint8_t *gi_rel_step(const uint8_t *a, const uint8_t *end, uintptr_t t, uint32_t width)
{
    uint32_t c[24];
    for (uint32_t i = 0; i < 16u; i++) c[i] = (uint32_t)((uintptr_t)a + i / 4u + 4u * (i % 4u) + 4u - t);   // distance + this = target - t
    for (uint32_t i = 0; i < 4u; i++) { c[16u + i] = 16u; c[20u + i] = ~(width - 1u); }
    __asm__ volatile(
        "movdqu (%2), %%xmm4\n\tmovdqu 16(%2), %%xmm5\n\tmovdqu 32(%2), %%xmm6\n\tmovdqu 48(%2), %%xmm7\n\t"
        "movdqu 64(%2), %%xmm8\n\tmovdqu 80(%2), %%xmm9\n\tpxor %%xmm10, %%xmm10\n\t"
        "1: cmpq %1, %0\n\tjae 2f\n\t"
        "movdqu (%0), %%xmm0\n\tmovdqu 1(%0), %%xmm1\n\tmovdqu 2(%0), %%xmm2\n\tmovdqu 3(%0), %%xmm3\n\t"
        "paddd %%xmm4, %%xmm0\n\tpaddd %%xmm5, %%xmm1\n\tpaddd %%xmm6, %%xmm2\n\tpaddd %%xmm7, %%xmm3\n\t"
        "pand %%xmm9, %%xmm0\n\tpand %%xmm9, %%xmm1\n\tpand %%xmm9, %%xmm2\n\tpand %%xmm9, %%xmm3\n\t"
        "pcmpeqd %%xmm10, %%xmm0\n\tpcmpeqd %%xmm10, %%xmm1\n\tpcmpeqd %%xmm10, %%xmm2\n\tpcmpeqd %%xmm10, %%xmm3\n\t"
        "por %%xmm1, %%xmm0\n\tpor %%xmm3, %%xmm2\n\tpor %%xmm2, %%xmm0\n\t"
        "pmovmskb %%xmm0, %%eax\n\ttestl %%eax, %%eax\n\tjnz 2f\n\t"
        "paddd %%xmm8, %%xmm4\n\tpaddd %%xmm8, %%xmm5\n\tpaddd %%xmm8, %%xmm6\n\tpaddd %%xmm8, %%xmm7\n\t"
        "addq $16, %0\n\tjmp 1b\n\t"
        "2:"
        : "+r"(a) : "r"(end), "r"(c)
        : "rax", "xmm0", "xmm1", "xmm2", "xmm3", "xmm4", "xmm5", "xmm6", "xmm7", "xmm8", "xmm9", "xmm10", "cc", "memory");
    return a;
}
static uintptr_t gi_to(const uint8_t *p) { return (uintptr_t)p + 4u + (uintptr_t)(intptr_t)(int32_t)rs_u32(p); }
static const uint8_t *gi_rel(const uint8_t *p, const uint8_t *hi, uintptr_t t, uint32_t width)   // the next such distance at or after p, 0 = none
{
    const uint8_t *fast = hi - p > 48 ? hi - 32 : p;
    while (p < fast) {
        p = gi_rel_step(p, fast, t, width);
        for (int k = 0; p < fast && k < 16; k++) if (gi_to(p + k) - t < width) return p + k;
        p += p < fast ? 16 : 0;
    }
    for (; p + 4 <= hi; p++) if (gi_to(p) - t < width) return p;
    return 0;
}
typedef struct { uintptr_t fn, slot; } GiImp;   // a system function; the slot of the image that holds it, 0 = none
// The slots of im[0..n): one pass over the "jmp [rip + d]" of the code, one over the "call [rip + d]". Returns the number
// of slots found; *stubs = the aligned slots looked at (a game has hundreds; 0 = this is not how the image is linked).
static uint32_t gi_slots(GiImp *im, uint32_t n, const uint8_t *lo, const uint8_t *hi, int (*readable)(uintptr_t va, size_t len), uint32_t *stubs)
{
    uint32_t found = 0;
    *stubs = 0;
    for (uint32_t op = 0x25u; op != 0u && found < n; op = op == 0x25u ? 0x15u : 0u) {
        const uint8_t *a = lo, *end = hi - lo > 64 ? hi - 32 : lo;
        while (a < end) {
            uint32_t m = 0;
            a = rs_step(a, end, 0xFFu, op, &m);
            if (!m) break;
            for (int k = 0; k < 16; k++) {
                if (!(m >> k & 1u)) continue;
                uintptr_t s = gi_to(a + k + 2), v;
                if ((s & 7u) || !readable(s, 8)) continue;
                memcpy(&v, (const void *)s, 8);
                ++*stubs;
                for (uint32_t i = 0; i < n; i++) if (im[i].fn && !im[i].slot && v == im[i].fn) { im[i].slot = s; found++; }
            }
            a += 16;
        }
    }
    return found;
}
/* end gimp core */

static int gi_put(uintptr_t at, const void *b, size_t n, int prot)   // write into the image; prot = the rights of the segment
{
    if (!(prot & 2) && sceKernelMprotect((void *)at, n, VM_PROT_ALL) != 0) return 0;
    memcpy((void *)at, b, n);
    if (!(prot & 2)) sceKernelMprotect((void *)at, n, prot);
    return memcmp((const void *)at, b, n) == 0;
}
static int gi_prot(const OrbisKernelModuleInfo *mi, uintptr_t at)   // the rights of the segment at lies in, 0 = none
{
    for (uint32_t s = 0; s < mi->segmentCount && s < 4u; s++) {
        uintptr_t lo = (uintptr_t)mi->segmentInfo[s].address;
        if (at >= lo && at - lo < mi->segmentInfo[s].size) return mi->segmentInfo[s].prot;
    }
    return 0;
}
