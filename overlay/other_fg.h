/* Module names of another frame generation plugin, known by hash only. Shared by the plugin and the launcher.
 * FNV-1a, 64 bit, over the exact bytes of the module name: upper and lower case count, like strcmp. */
#pragma once
#include <stdint.h>

#define OTHER_FG_PREFIX_LEN  8u
#define OTHER_FG_PREFIX_HASH 0x5ee379db3d0c674full   /* the first 8 characters: any module of that plugin */
#define OTHER_FG_PRX_HASH    0x85fcddb7d894f857ull   /* the whole file name of its module */

/* Hash of at most max characters; *len is the number of characters read. */
static inline uint64_t other_fg_hash(const char *s, unsigned max, unsigned *len)
{
    uint64_t h = 0xcbf29ce484222325ull;
    unsigned n = 0;
    for (; n < max && s[n]; n++) { h ^= (unsigned char)s[n]; h *= 0x100000001b3ull; }
    *len = n;
    return h;
}

static inline int other_fg_module(const char *name)
{
    unsigned n;
    return other_fg_hash(name, OTHER_FG_PREFIX_LEN, &n) == OTHER_FG_PREFIX_HASH && n == OTHER_FG_PREFIX_LEN;
}

static inline int other_fg_prx(const char *name)
{
    unsigned n;
    return other_fg_hash(name, 256u, &n) == OTHER_FG_PRX_HASH && n == 19u;
}

/* The first word of a text (a crash report, a line of plugins.ini) that begins like a module of that plugin; NULL: none. */
static inline const char *other_fg_in_text(const char *s)
{
    for (int in_word = 0; *s; s++) {
        const char c = *s;
        const int w = (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
        if (w && !in_word && other_fg_module(s)) return s;
        in_word = w;
    }
    return 0;
}
