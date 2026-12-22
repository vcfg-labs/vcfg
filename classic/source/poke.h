// POKE (feat120, dev builds only): try a few bytes of a patch in the game's own image without a patch file.
// Switch: LOG_DIR/poke, read once in plugin_load, before the game has run. No file: nothing is read or written. One entry a
// line or between ';', at most 8, addresses as patch files write them (image base 0x400000), old and new bytes equally long:
//   9fc932 20c3 b301; 2dce788 4006000084030000 00050000d0020000
// All or nothing: one place with other bytes than the old ones, or an entry not understood, and no place is changed.
#pragma once
/* poke core (tools/tests/test_poke.py compiles this block on the PC) */
#define PK_MAX 8
#define PK_LEN 16
typedef struct { uint64_t at; uint32_t len; uint8_t was[PK_LEN], now[PK_LEN]; } PkOne;
static int pk_nib(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1; }
static uint32_t pk_bytes(const char **s, uint8_t *b)   // the number of bytes, 0 = none, odd or too long
{
    uint32_t n = 0;
    while (**s == ' ') (*s)++;
    for (; pk_nib(**s) >= 0; n++, *s += 2) {
        if (n >= PK_LEN || pk_nib((*s)[1]) < 0) return 0;
        b[n] = (uint8_t)(pk_nib((*s)[0]) << 4 | pk_nib((*s)[1]));
    }
    return n;
}
static int pk_parse(const char *s, PkOne *p)   // the number of entries, -1 = not understood
{
    int n = 0;
    for (;;) {
        while (*s == ' ' || *s == ';' || *s == '\n' || *s == '\r') s++;
        if (!*s) return n;
        if (n >= PK_MAX) return -1;
        PkOne *e = &p[n++];
        uint32_t d = 0;
        for (e->at = 0; pk_nib(*s) >= 0 && d < 9u; s++, d++) e->at = e->at << 4 | (uint64_t)pk_nib(*s);
        if (!d || d > 8u || *s != ' ') return -1;
        e->len = pk_bytes(&s, e->was);
        if (!e->len || *s != ' ' || pk_bytes(&s, e->now) != e->len) return -1;
        while (*s == ' ' || *s == '\r') s++;
        if (*s && *s != ';' && *s != '\n') return -1;
    }
}
/* end poke core */
static int pk_put(uint8_t *a, const uint8_t *b, uint32_t n, int prot)
{
    if (!(prot & 2) && sceKernelMprotect(a, n, VM_PROT_ALL) != 0) return 0;
    memcpy(a, b, n);
    if (!(prot & 2)) sceKernelMprotect(a, n, prot);   // code does not stay writable
    return !memcmp(a, b, n);
}
static void pk_boot(void)
{
    static char t[400];
    static PkOne p[PK_MAX];
    static OrbisKernelModuleInfo mi;
    int prot[PK_MAX], fd = sceKernelOpen(LOG_DIR "/poke", 0, 0);
    if (fd < 0) return;
    long got = (long)sceKernelRead(fd, t, sizeof(t) - 1u);
    sceKernelClose(fd);
    t[got > 0 ? got : 0] = 0;
    const int n = pk_parse(t, p);
    if (n <= 0 || !rs_image(&mi)) { STAGE("POKE: not understood or no image, nothing changed"); return; }
    const uintptr_t base = (uintptr_t)mi.segmentInfo[0].address;
    for (int i = 0; i < n; i++) {
        const uintptr_t a = base + (uintptr_t)p[i].at - 0x400000u;
        int in = 0;
        for (uint32_t s = 0; p[i].at >= 0x400000u && s < mi.segmentCount && s < 4u; s++) {
            const uintptr_t lo = (uintptr_t)mi.segmentInfo[s].address;
            if (a < lo || a + p[i].len > lo + mi.segmentInfo[s].size) continue;
            prot[i] = mi.segmentInfo[s].prot; in = 1;
        }
        if (!in || !vcfg_va_readable(a, p[i].len) || memcmp((const void *)a, p[i].was, p[i].len)) {
            STAGE("POKE: 0x%08llx has other bytes, nothing changed", (unsigned long long)p[i].at);
            return;
        }
    }
    int ok = 0;
    for (int i = 0; i < n; i++) ok += pk_put((uint8_t *)(base + (uintptr_t)p[i].at - 0x400000u), p[i].now, p[i].len, prot[i]);
    STAGE("POKE: %d of %d places written, the first 0x%08llx", ok, n, (unsigned long long)p[0].at);
}
