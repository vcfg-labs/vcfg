// Crash-safe marks of the early game start (plugin_load, allocations, RegisterBuffers, SetFlipRate, GPU init, first
// submits): LOG_DIR/boot-<TITLE>.txt, rewritten at every game start, always on (also with the debug log off).
// One kept-open handle with raw kernel calls (stdio inside plugin_load faults in libSceLibcInternal), at
// most BOOT_STAGE_MAX lines, so only the start is covered and frames never pay for it. If the game dies before
// its first frame, the last line is how far the start got (the lg() queue and the flight recorder may not have
// reached the disk). The app's bug report includes these files. Include after LOG_DIR and g_title_id.
#pragma once
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define BOOT_STAGE_MAX 600
// Of them at most this many for the title's own memory calls that worked. A title that takes its memory in 2 MB pieces
// (CUSA05571) filled the whole file before its first frame: the line that says whether FG runs was missing (180 of 2147
// tester logs), and the launcher read "no line above f:0" as a start that failed. Refused calls are always listed.
#define BOOT_ROUTINE_MAX 300
#define BOOT_STAGE_HEAD 64    // "seconds.ms [t:thread f:flips] ", 54 characters at most
#define BOOT_STAGE_TEXT 400   // the longest text: BETAHEAL with every k_beta_on name (BETA_EXP_KEYS_CAP)

static volatile int g_boot_lines = 0;
static volatile int g_boot_routine = 0;
static volatile uint32_t g_boot_lock = 0;
static volatile int g_in_crash = 0;
// One handle per session, reused for every line: per-line opens fail once the title's asset loader has used up its
// fds (CUSA01967: the boot log stopped mid-crisis while the klog and trace, both kept open, ran on). g_boot_opened
// is set after the first successful open: every later (re)open appends, so a lost handle never truncates the log.
static int g_boot_fd = -1;
static int g_boot_opened = 0;

// Keep the previous file as dst: only when src exists (a start that wrote nothing must not wipe the older evidence in dst);
// rename replaces dst, so there is no unlink before it. 0 = rotated, 1 = src absent (nothing done), <0 = rename failed (its code).
static int boot_rotate_prev(const char *src, const char *dst)
{
    int fd = sceKernelOpen(src, 0 /*O_RDONLY*/, 0);
    if (fd < 0) return 1;
    sceKernelClose(fd);
    int r = sceKernelRename(src, dst);
    return r < 0 ? r : 0;
}

static void boot_stage(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
// The frame number stamped on every line: a title that presents through the video-out submit path never moves
// g_flips (CUSA01113: every line said f:0), and the launcher reads "no line above f:0" as "the game did not reach
// its first frame" and offers a rollback after an update. The larger of the two counters is the frame the game is at.
static inline uint32_t boot_stage_flips(void)
{
    uint32_t a = g_flips, b = g_vo_submit_flips;
    return a > b ? a : b;
}

// "game <call>(...) = 0x00000000 ...", but not the calls we changed ourselves ("(shaved ..."): 1 = such a line
static inline int boot_stage_routine(const char *t)
{
    if (strncmp(t, "game ", 5)) return 0;
    const char *r = strstr(t, ") = 0x");
    return r && !strncmp(r + 6, "00000000 ", 9) && !strstr(r, "(shaved");
}

static void boot_stage(const char *fmt, ...)
{
    if (g_boot_lines >= BOOT_STAGE_MAX || strncmp(g_title_id, "CUSA", 4)) return;
    char room[BOOT_STAGE_HEAD + BOOT_STAGE_TEXT];   // one buffer: this runs on threads of the game with a stack of unknown size
    char *const buf = room + BOOT_STAGE_HEAD;       // the text; the time goes in front of it below
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, BOOT_STAGE_TEXT, fmt, ap);
    va_end(ap);
    vs_note_stage(buf);   // session summary: boot_stage (vcfg_session.h)
    if (boot_stage_routine(buf)) {
        int k = __atomic_fetch_add(&g_boot_routine, 1, __ATOMIC_ACQ_REL);
        if (k > BOOT_ROUTINE_MAX) return;
        if (k == BOOT_ROUTINE_MAX)
            snprintf(buf, BOOT_STAGE_TEXT, "more than %d memory calls of the title worked: from here on only the refused ones are listed", k);
    }
    uint64_t us = sceKernelGetProcessTime();
    int tid = scePthreadGetthreadid();
    int got_lock = 0;
    if (!g_in_crash) {
        for (int sp = 0; sp < 50000; sp++) {
            if (!__atomic_exchange_n(&g_boot_lock, 1u, __ATOMIC_ACQUIRE)) { got_lock = 1; break; }
        }
    }
    char path[64];
    static char prev[64];
    int head = snprintf(room, BOOT_STAGE_HEAD, "%5llu.%03llu [t:%d f:%u] ", (unsigned long long)(us / 1000000ull),
                        (unsigned long long)(us / 1000ull % 1000ull), tid, boot_stage_flips());
    if (head <= 0 || head >= BOOT_STAGE_HEAD) {
        if (got_lock) __atomic_store_n(&g_boot_lock, 0u, __ATOMIC_RELEASE);
        return;
    }
    char *const line = buf - head;
    memmove(line, room, (size_t)head);
    size_t len = strlen(buf);
    buf[len] = '\n';   // in place of the end mark: the writes below take the length
    size_t n = (size_t)head + len + 1u;
    int cur_line = __atomic_fetch_add(&g_boot_lines, 1, __ATOMIC_ACQ_REL);
    if (cur_line >= BOOT_STAGE_MAX) {
        if (got_lock) __atomic_store_n(&g_boot_lock, 0u, __ATOMIC_RELEASE);
        return;
    }
    snprintf(path, sizeof(path), LOG_DIR "/boot-%s.txt", g_title_id);
    if (!got_lock) {   // somebody is stuck in the write below, or this is the crash report: with a descriptor of our own.
        int fd = sceKernelOpen(path, 0x209 /*O_WRONLY|O_CREAT|O_APPEND*/, 0666);   // The shared one may be closed under us, and its number be a file of the game by then
        if (fd >= 0) {
            sceKernelWrite(fd, line, n);
            sceKernelClose(fd);
        }
        return;
    }
    if (cur_line == 0) {   // the start before is kept as boot-<TITLE>.prev.txt (testers often start a game 2-3 times)
        snprintf(prev, sizeof(prev), LOG_DIR "/boot-%s.prev.txt", g_title_id);
        sceKernelMkdir(LOG_DIR, 0777);
        boot_rotate_prev(path, prev);   // a failure is not loggable here (boot_lock held): the new file simply starts fresh
        if (g_boot_fd >= 0) { sceKernelClose(g_boot_fd); g_boot_fd = -1; }
        g_boot_opened = 0;   // a new start: the first open truncates
    }
    if (g_boot_fd < 0) {
        g_boot_fd = sceKernelOpen(path, !g_boot_opened ? 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/ : 0x209 /*O_WRONLY|O_CREAT|O_APPEND*/, 0666);
        if (g_boot_fd >= 0) g_boot_opened = 1;
    }
    if (g_boot_fd >= 0) {
        if (sceKernelWrite(g_boot_fd, line, n) < 0) {   // the handle went bad: reopen (append) once and retry this line
            sceKernelClose(g_boot_fd);
            g_boot_fd = sceKernelOpen(path, 0x209 /*O_WRONLY|O_CREAT|O_APPEND*/, 0666);
            if (g_boot_fd >= 0) sceKernelWrite(g_boot_fd, line, n);
        }
        if (g_boot_fd >= 0 && cur_line + 1 == BOOT_STAGE_MAX) {
            sceKernelWrite(g_boot_fd, "(boot stage limit reached)\n", 27);
            sceKernelClose(g_boot_fd);   // no line follows the limit: give the fd back to the title
            g_boot_fd = -1;
        }
    }
    __atomic_store_n(&g_boot_lock, 0u, __ATOMIC_RELEASE);
}

#define STAGE(...) do { boot_stage(__VA_ARGS__); BLOG(__VA_ARGS__); } while (0)
