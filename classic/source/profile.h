// profile.h - one-run game profile for the open beta: /data/bb_probe/profile-<CUSA>-<ver>.bin (previous run kept as
// .old.bin). A user plays ~5 min once and sends this one file; offline (tools/profile_read.py) it gives the title's
// state (header), its frame structure (submit calls / dw / draws and their drift), the scan / candidate / notify log,
// and RAW command buffers of the game (all submit entries, the IBs and descriptor tables they reference) plus raw
// blocks of the 16_16 / depth candidate targets, for a replay of the walker on the PC. Format: REPORT_NOTIFY.txt
// "profile format v1". Flag /data/bb_probe/profile containing "off" disables (default on in the diagnostic build).
//
// Threads: the game's submit / flip thread only appends (pointer, size) of its submit entries to a list and publishes
// it at the flip (a few stores per entry, while a capture is armed) and counts per-frame statistics. Every read of
// game memory for the capture, every parse and every file write is on the IO thread (prof_io_tick), one submit entry
// per tick, taken from the latest published frame (a round's entries come from consecutive frames). No allocation:
// a 16 KB static staging buffer, the file is written in pieces. Total cap PROF_CAP.
#pragma once
#include <stdint.h>
#include <stddef.h>

#define PROF_MAGIC   "VCFGPRF1"
#define PROF_CAP     (24u << 20)   // bytes per file
#define PROF_ROUNDS  3u            // capture rounds (each: every submit entry of a frame + what it references)
#define PROF_MAXE    192u          // submit entries per frame recorded
#define PROF_MAXP    768u          // IBs / descriptor tables queued per round (deduplicated)
#define PROF_TBL_DW  128u          // dwords copied per descriptor table (as pm4scan reads)
#define PROF_IB_MAX  (1u << 20)    // dwords: larger IBs are cut (flag 2)
#define PROF_TGT_N      16u        // candidate targets sampled
#define PROF_TGT_BLK    32u        // raw blocks per target
#define PROF_TGT_BB     2048u      // bytes per block
#define PROF_WBUF_SZ    16384u     // write buffer before sceKernelWrite
#define PROF_BUDGET_US  5000u      // total IO-thread budget per tick (<= 5 ms, incl. targets)

enum { PROF_R_TEXT = 1, PROF_R_SUBMITS = 2, PROF_R_CHUNK = 3, PROF_R_END = 4 };
enum { PROF_K_DCB = 0, PROF_K_IB = 1, PROF_K_TABLE = 2, PROF_K_TARGET = 3 };
enum { PROF_F_CHANGED = 1, PROF_F_CUT = 2 };

typedef struct { uint64_t a; uint32_t bytes; uint16_t call, entry; } prof_ent_t;

// game thread (gv_rewrite / gv_frame_end): cheap
void prof_submit(uint32_t count, void *const dcb[], const uint32_t *dcbSz);
void prof_flip(void);
// IO thread
void prof_text(const char *line);                       // a log / header line (TEXT record), when the file is open
void prof_game_frame(uint32_t draws);                   // gv: a scan saw a game frame of this many draws
void prof_target(uint64_t addr, uint64_t bytes, const char *desc);   // gv: a candidate target to sample
void prof_io_tick(const char *title, const char *ver, uint64_t now);
int prof_enabled(void);
// readable check for the IO thread's copies (set by gv.c: its own VirtualQuery based check); NULL = nothing copied
void prof_set_readable(int (*fn)(const void *p, size_t n));
// the statistics line (calls / dw per frame: min, max, histogram), for the header / STATS records
size_t prof_stats(char *out, size_t cap);
