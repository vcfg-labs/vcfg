// draw_guard.h - DRAW GUARD (dev builds): finds draws whose active area runs past a bound target, before the GPU sees them.
//
// Why: a scene made smaller (flag poke, render_scale) can leave a pass with a colour target of 1920x1080 and a depth target
// of 1280x720. The raster then runs past the end of depth and HTILE and the GPU hangs (CUSA00411, 2026-12-22).
// What: the game's graphics command buffers are walked at the submit call, before the driver gets them. Per draw the active
// area (screen, window, generic and viewport scissor, and the viewport) is compared with the allocation of every colour
// target the draw writes and of depth / stencil (pitch x padded rows from the registers; HTILE follows depth). Past the end:
// one record per mismatch, and the draw's header becomes a NOP of the same length.
// Judged only on state the walk has seen written. Anything unknown (a buffer it could not read, state loaded from memory, a
// CLEAR_STATE, a window offset, a viewport index from the shader) makes a draw "not judged",
// never "wrong". Not seen at all: compute dispatches (their targets are descriptors, their area is in the shader), and what a
// game writes into a buffer after the submit call.
#pragma once
#include <stdint.h>
#include <stddef.h>

#define DG_DEPTH 4
#define DG_WIN   512u          // dwords copied at a time: command buffers can be write-combined, a single read is slow there
#define DG_EV_N  32u
#define DG_TEXT  48u

typedef struct {
    uint64_t base, head;       // the target; the draw's header
    uint32_t slot;             // 0..7 colour, 8 depth
    uint32_t w, h;             // active area: right and bottom edge
    uint32_t max_w, max_h;     // the largest one seen on this target
    uint32_t pitch, rows;      // the allocation
    uint32_t other_w, other_h; // the first other target of the draw (0 = none): colour 0 for depth, depth for a colour target
    uint32_t draw, frame, hits;
    uint32_t op, info, ps;     // the draw packet, the target's INFO register, the pixel shader (address >> 8)
    int cut;                   // 1 = turned into a NOP, 0 = only seen, -1 = its memory cannot be written
    char mark[DG_TEXT];        // the last marker the game pushed
} dg_ev_t;

typedef struct {
    // memory: a -> where to read ndw dwords (NULL = not readable), *wr = may be written. On the console the address itself
    const uint32_t *(*map)(uint64_t a, uint32_t ndw, int *wr, void *user);
    void *user;
    int act;                   // 1 = turn the draw into a NOP, 0 = only report
    // the graphics ring's context registers. They live on from submit to submit, as on the GPU
    uint32_t ctx[0x400];
    uint8_t kn[0x400];         // written since the last time the state was lost
    uint32_t size[8];          // height << 16 | width of a colour target, from the NOP the game's library puts behind its registers
    uint32_t ps;
    int dirty, last;           // a register the verdict needs has changed; the last verdict
    dg_ev_t cur;
    uint64_t mark_at; uint32_t mark_n;
    // counts since dg_init
    uint32_t frame, draws, fdraw, judged, over, cut, unknown, no_area, lost, unread, bad, dispatches, loads, ibs, odd_draws;
    uint64_t dwords, packets;
    uint32_t n_ev;
    dg_ev_t ev[DG_EV_N];
    uint32_t win[DG_WIN + 8u];
} dg_t;

void dg_init(dg_t *g);
void dg_forget(dg_t *g);                                          // the state is unknown from here on
void dg_walk(dg_t *g, uint64_t dcb, uint32_t ndw);                // one command buffer of a submit call, in order
uint32_t dg_calls(dg_t *g, uint64_t dcb, uint32_t ndw);           // indirect buffers a top-level list calls, as it is now
void dg_flip(dg_t *g);                                            // end of the game's frame
