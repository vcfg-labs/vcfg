/* <dirent.h> for host tests on Windows (host_cc.cmd(posix=True)). */
#ifndef VCFG_HOST_DIRENT_H
#define VCFG_HOST_DIRENT_H
#include <io.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct dirent { char d_name[260]; };
typedef struct { intptr_t h; int first; struct _finddata_t f; struct dirent d; } DIR;
static inline DIR *opendir(const char *path)
{
    char pat[1024];
    DIR *d = (DIR *)calloc(1, sizeof(*d));
    if (!d) return NULL;
    snprintf(pat, sizeof(pat), "%s/*", path);
    d->h = _findfirst(pat, &d->f);
    if (d->h == -1) { free(d); return NULL; }
    d->first = 1;
    return d;
}
static inline struct dirent *readdir(DIR *d)
{
    if (!d->first && _findnext(d->h, &d->f) != 0) return NULL;
    d->first = 0;
    strncpy(d->d.d_name, d->f.name, sizeof(d->d.d_name) - 1);
    return &d->d;
}
static inline int closedir(DIR *d) { _findclose(d->h); free(d); return 0; }
#endif
