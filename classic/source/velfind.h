// velfind.h - the velocity in an integer target that lies at another address in every other frame (part of gv.c, CUSA08609).
//
// Some engines keep their targets in one block of transient memory and place them anew for every frame. The scan names an address that is
// true for its own frame alone. What does not move is the pass: the lists set colour slot k to a target of the same format, pitch and size
// once a frame. So the lists of every frame are asked for that one register write (pm4_find_cb: packets are hopped over, nothing is decoded),
// the list it was in the last time first. It runs at the end of the frame, behind the game's last list, on the thread that submits.
//
// Which target it is, and whether something else of the frame lies in its memory behind its last draw, a look of the io thread says
// (gvlook.h): one whole frame in one walk. The pieces of a scan are of several frames, and in each of them the layout may be another one.
// A target that is whole at the end of its frame becomes a candidate below every other one (uv_candidate), under a name in place of an address
// (UV_NAME). The canvas proves its decode like that of a weak target: only sure checks count, so ids and masks of the same format do not get
// through. One that an earlier start or this one has proven (gvcache) waits for nobody (uv_take), and no scan takes its place. Every frame's address comes from vf_now, a frame without the pass has none, and the canvas takes its own flow.
// Lines: VELUINT (the looks) and VELFIND (the search in every frame); dev builds look and search whether anything uses it or not.
#pragma once
#ifndef VF_SAY
#if VCFG_DEV_REMOTE
#define VF_SAY 1
#else
#define VF_SAY 0
#endif
#endif
#define VF_US     1000u           // the search of one frame stops there
#define VF_LOOK   (VF_SAY ? 5000000u : 10000000u)   // between two looks while there are no vectors ..
#define VF_LOOKS  60u             // .. of which there are so many in a start
#define VF_WATCH  30000000u       // while such a target is in use: is it still of that size?
#define VF_LISTS  256u            // lists of a frame (61 to 77 in CUSA08609). One with more has no address: what is not known is not used
#define VF_SET    8u
#define VF_RING   64u
static struct {
    volatile uint32_t lock, on;                       // on: the lists are kept and searched
    uint32_t done;                                    // lists of this frame that have been searched (vf_now)
    uint64_t now;                                     // and what it was
    uint32_t miss, whole;                             // looks in a row without the target in use; ones that found it whole
    const void *p[VF_LISTS]; uint32_t sz[VF_LISTS], n;   // the lists of the frame that is being submitted, or that has just been
    uint32_t lost;                                    // .. and some of them are missing
    pm4_find_t k;
    mcache_t mc;
    uint32_t at, full;                                // the list it was in; frames that lost a list
    volatile uint32_t seq;                            // frames ended
    uint64_t base[VF_RING];                           // by seq; 0 = not found
    uint32_t used;                                    // passes of the canvas that were given an address, since the last line
    uint32_t frames, found, first, late, us, us_max, dw, dw_max, moved, lists;   // since the last line
    uint64_t set[VF_SET]; uint32_t hits[VF_SET], nset;   // the addresses of this start
    char last[41];                                    // which of them, frame by frame
    uint32_t looks;
} g_vf;

static int vf_readable(const void *p, size_t n, void *u) { (void)u; return mem_okc(&g_vf.mc, (uintptr_t)p, n, PROT_CPU_READ); }
// submit thread(s): every call of the game (gv_look_submit), whatever the scanner does. The first list behind the end of a frame ends what was known of
// that frame: our pass that goes ahead of this list (vout_ahead) has been built by now
static void vf_submit(uint32_t count, void *const dcb[], const uint32_t *sz)
{
    if (!g_vf.on || !count || !dcb || !sz) return;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    if (!g_vf.n) { g_vf.now = 0; g_vf.done = 0; g_vf.lost = 0; }
    for (uint32_t i = 0; i < count; i++) {
        if (g_vf.n >= VF_LISTS) { g_vf.lost = 1u; break; }
        g_vf.p[g_vf.n] = dcb[i]; g_vf.sz[g_vf.n++] = sz[i];
    }
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
}
static void vf_note(uint64_t b)   // b = 0: not in this frame
{
    uint32_t i = 0;
    while (b && i < g_vf.nset && g_vf.set[i] != b) i++;
    if (b && i == g_vf.nset && i < VF_SET) { g_vf.set[i] = b; g_vf.hits[i] = 0; g_vf.nset++; }
    if (b && i < VF_SET) g_vf.hits[i]++;
    memmove(g_vf.last, g_vf.last + 1, sizeof(g_vf.last) - 2u);
    g_vf.last[sizeof(g_vf.last) - 2u] = !b ? '-' : i < VF_SET ? (char)('a' + i) : '?';
}
// submit thread, lock held: the lists of the frame so far, once
static void vf_search(void)
{
    const uint32_t n = g_vf.n, at = n && g_vf.at < n ? g_vf.at : 0u;
    if (!n || g_vf.done == n) return;
    const uint64_t t0 = pm4_clock(NULL);
    volatile char here = 0;
    uint32_t hit = ~0u;
    g_vf.done = n;
    g_vf.mc.n = 0;
    g_vf.k.dw = 0; g_vf.k.late = 0; g_vf.k.base = 0; g_vf.k.until = t0 + VF_US;
    __atomic_store_n(&g_walk_sp, (uintptr_t)&here, __ATOMIC_RELEASE);
    for (uint32_t i = 0; i < n && hit == ~0u && !g_vf.k.late; i++) {   // the list of the last frame, the ones behind it, then the ones in front
        const uint32_t j = (at + i) % n;
        g_vf.k.have = 0;
        if (pm4_find_cb(&g_vf.k, (const uint32_t *)g_vf.p[j], g_vf.sz[j] / 4u)) hit = j;
    }
    __atomic_store_n(&g_walk_sp, (uintptr_t)0, __ATOMIC_RELEASE);
    const uint32_t us = (uint32_t)(pm4_clock(NULL) - t0);
    g_vf.now = hit != ~0u ? g_vf.k.base : 0u;
    g_vf.us += us; if (us > g_vf.us_max) g_vf.us_max = us;
    g_vf.dw += g_vf.k.dw; if (g_vf.k.dw > g_vf.dw_max) g_vf.dw_max = g_vf.k.dw;
    g_vf.late += g_vf.k.late;
    if (hit != ~0u) { g_vf.found++; g_vf.first += hit == at; g_vf.at = hit; }
}
// submit thread, the canvas builds: where the target lies in the frame whose lists went out last. Behind gv_frame_end (vout_ahead) it is the frame that ended
static uint64_t vf_now(void)
{
    uint32_t tries = 0;
    if (!g_vf.on) return 0;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) if (++tries > 100000u) return 0;
    vf_search();
    const uint64_t b = g_vf.lost ? 0u : g_vf.now;   // never the address of another frame
    g_vf.used += b != 0u;
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    return b;
}
// submit thread, the end of a frame
static void vf_frame_end(void)
{
    if (!g_vf.on) return;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    if (g_vf.n) {
        vf_search();
        const uint64_t b = g_vf.lost ? 0u : g_vf.now, was = g_vf.base[g_vf.seq % VF_RING];
        g_vf.frames++; g_vf.lists = g_vf.n; g_vf.full += g_vf.lost;
        g_vf.moved += b && was && was != b;
        vf_note(b);
        g_vf.base[(g_vf.seq + 1u) % VF_RING] = b;
        __atomic_store_n(&g_vf.seq, g_vf.seq + 1u, __ATOMIC_RELEASE);
        g_vf.n = 0;   // `now` stays until the next list: the pass of this frame may still be built
    }
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
}
// io thread: the write to look for from now on; the registers are those the game sets (low bits: pitch / 8 - 1, pitch * rows / 64 - 1)
static void vf_key(uint32_t slot, uint32_t num, uint32_t pitch, uint32_t slice)
{
    if (g_vf.on && g_vf.k.slot == slot && g_vf.k.num == num && !((g_vf.k.pitch ^ pitch) & 0x7FFu) && !((g_vf.k.slice ^ slice) & 0x3FFFFFu)) return;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    memset(&g_vf.k, 0, sizeof(g_vf.k));
    g_vf.k.slot = slot; g_vf.k.fmt = 5u; g_vf.k.num = num; g_vf.k.pitch = pitch; g_vf.k.slice = slice;
    g_vf.k.readable = vf_readable; g_vf.k.clock = pm4_clock;
    g_vf.n = 0; g_vf.lost = 0; g_vf.done = 0; g_vf.now = 0; g_vf.at = 0;
    if (!g_vf.last[0]) { memset(g_vf.last, '.', sizeof(g_vf.last) - 1u); g_vf.last[sizeof(g_vf.last) - 1u] = 0; }
    g_uv_now = vf_now;
    __atomic_store_n(&g_vf.on, 1u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    lg("VELFIND the lists of every frame are searched for colour slot %u, 16_16 %s, pitch %u, from now on (at most %u us)\n", slot, pm4_num_name(num), ((pitch & 0x7FFu) + 1u) * 8u, VF_US);
}
static int v4_dead(uint64_t base);
static int mv_score(const mv_cand_t *c);
static void mvfg_pick(void);
int gv_mvfg_trusted(uint32_t gen);
static int uv_record(void);
static int uv_take(const pm4_uv_t *u, uint64_t name);
// io thread: the target of a look, whole at the end of its frame, goes to the canvas check behind every other candidate
static void uv_candidate(const pm4_uv_t *u, uint32_t draws)
{
    const uint64_t name = UV_NAME(u->slot, u->d.num);
    if (!g_mvfg || !g_mvsearch || !g_gvwide_fg || g_scan_only || draws < GVW_GAME_DRAWS || u->draws < 8u) return;
    if (V.ok && V.addr == name && V.d.pitch == u->d.pitch && V.d.alloc_h == u->d.alloc_h) {
        g_vf.miss = 0; g_uv_gone = 0;
        if (V.w != u->w || V.h != u->h) { pm4_rt_t r; memset(&r, 0, sizeof(r)); r.w = u->w; r.h = u->h; v_resize(&r); }
        return;
    }
    if (uv_take(u, name)) return;   // proven before: at once
    if (__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) || g_scan_done || g_mvw_gaveup || g_none_wait || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE) || v4_dead(name)) return;
    int j = 0;
    while (j < g_mvc_n && g_mvc[j].base != name) j++;
    if (j == g_mvc_n) {
        if (g_mvc_n < MV_NC) g_mvc_n++;
        else { j = 0; for (int k = 1; k < MV_NC; k++) if (g_mvc[k].score < g_mvc[j].score) j = k; if (g_mvc[j].base == V.addr) return; }
        lg("VELFIND %010llx is the name of that target from here on: to the canvas check, behind every other candidate\n", (unsigned long long)name);
    }
    mv_cand_t *c = &g_mvc[j];
    memset(c, 0, sizeof(*c));
    c->base = name; c->d = u->d; c->cap = u->d; c->w = u->w; c->h = u->h; c->draws = c->zdraws = c->wdraws = u->draws; c->fdraws = draws;
    c->slots = 1u << u->slot; c->taa = UV_TAA; c->seen = 1; c->samp_ps = u->rd_ps; c->samp_cs = u->rd_cs;
    c->score = mv_score(c);
    if (!V.ok) mvfg_pick();
}
static const char *vf_kind(uint32_t k, char *o, size_t n)
{
    if (k == ~0u) snprintf(o, n, "a DMA");
    else snprintf(o, n, "%s target %s %s", k >> 16 ? "depth" : "colour", pm4_fmt_name(k >> 16, k & 0xFFu), pm4_num_name((k >> 8) & 0xFFu));
    return o;
}
// io thread: a look has gone through one frame. seq: the frame it was, as vf_frame_end counts; whole: read to its end, and in time
static void vf_look(const pm4_frame_t *f, uint32_t nlists, uint32_t seq, int whole)
{
    const pm4_uv_t *u = NULL;
    const int used = V.ok && uv_is(V.addr);
    for (uint32_t i = 0; i < f->nuv; i++) if (!u || f->uv[i].draws > u->draws) u = &f->uv[i];
    static uint64_t counted;
    const uint64_t at = sceKernelGetProcessTime();
    if (at - counted >= VF_LOOK && f->draws >= GVW_GAME_DRAWS) { counted = at; g_vf.looks++; }   // others ask for looks too, and a menu says nothing
    if (used && whole && f->draws >= GVW_GAME_DRAWS) {   // the target in use is gone from the frame, or has another size in memory: three looks in a row
        int here = 0;
        for (uint32_t i = 0; i < f->nuv; i++)
            if (V.addr == UV_NAME(f->uv[i].slot, f->uv[i].d.num) && V.d.pitch == f->uv[i].d.pitch && V.d.alloc_h == f->uv[i].d.alloc_h) { u = &f->uv[i]; here = 1; }
        g_vf.miss = here ? 0u : g_vf.miss + 1u;
        if (g_vf.miss >= 3u) {
            g_vf.miss = 0; g_uv_gone = 1;
            lg("VELFIND the target in use was in none of the last three looks: dropped\n");
            if (g_vn_trust_addr == V.addr) { g_vn_trust_addr = 0; vn_event(VN_LOST, 0, 0); }
            __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.seeded = 0; V.id_miss = 0u; V.lost++;
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            V.want_scan = 1;
        }
    }
    if (!u) {
        if (VF_SAY && f->draws >= 64u) lg("VELUINT look %u: no 16_16 integer target of a depth pass in %u draws%s\n", g_vf.looks, f->draws, whole ? "" : " (not the whole frame)");
        return;
    }
    char by[80], end[200], own[96] = "";
    if (u->by_draw) snprintf(end, sizeof(end), "overwritten by %s %ux%u at %010llx (%llu bytes) at draw %u of %u", vf_kind(u->by_kind, by, sizeof(by)), u->by_w, u->by_h,
                             (unsigned long long)u->by, (unsigned long long)u->by_size, u->by_draw, f->draws);
    else snprintf(end, sizeof(end), whole ? "whole: no draw and no DMA writes there up to the end, draw %u" : "NOT KNOWN: the look ended at draw %u", f->draws);
    if (g_vf.on && g_vf.seq - seq < VF_RING) {
        const uint64_t b = g_vf.base[seq % VF_RING];
        snprintf(own, sizeof(own), " | the search of that frame: %010llx, %s", (unsigned long long)b, b == u->base ? "the same" : b ? "ANOTHER" : "not found");
    }
    static uint32_t said;
    if (VF_SAY || said != 1u + u->by_draw || g_vf.looks % 16u == 1u) lg("VELUINT look %u: %010llx 16_16 %s %ux%u pitch %u rows %u tile %u, colour %u of %u with depth, %u draws, the last is %u (list %u of %u, dword %u; %u such targets) | %s | "
       "read by %u passes and %u dispatches, the last behind draw %u%s\n", g_vf.looks, (unsigned long long)u->base, pm4_num_name(u->d.num), u->w, u->h, u->d.pitch, u->d.alloc_h,
       u->d.tile, u->slot, u->ncol, u->draws, u->last, u->entry, nlists, u->dw, f->nuv, end, u->rd_ps, u->rd_cs, u->rd_last, own);
    said = 1u + u->by_draw;
    if (u->cs) lg("VELUINT look %u: a dispatch behind draw %u binds %010llx, which lies in its memory: it may write there\n", g_vf.looks, u->cs_draw, (unsigned long long)u->cs);
    if (whole && !u->by_draw) uv_candidate(u, f->draws);
    if (VF_SAY && !g_search_shut && u->draws >= 8u) vf_key(u->slot, u->d.num, u->cb_pitch, u->cb_slice);
}
// io thread: a line every 10 s. Returns the time between two looks this part asks for, 0 = none
static uint32_t vf_io(uint64_t now)
{
    static uint64_t next;
    const int used = V.ok && uv_is(V.addr);
    if (used) vf_key((uint32_t)(V.addr >> 8) & 15u, V.d.num, V.d.pitch / 8u - 1u, V.d.pitch * V.d.alloc_h / 64u - 1u);   // picked just now, or stored by an earlier start
    else if (!VF_SAY && g_vf.on) __atomic_store_n(&g_vf.on, 0u, __ATOMIC_RELEASE);
    if (g_vf.on && now >= next) {
        next = now + (VF_SAY ? 10000000u : 120000000u);
        while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
        const uint32_t fr = g_vf.frames, found = g_vf.found, first = g_vf.first, late = g_vf.late, us = g_vf.us, um = g_vf.us_max, dw = g_vf.dw, dm = g_vf.dw_max,
                       mv = g_vf.moved, li = g_vf.lists, full = g_vf.full, ns = g_vf.nset, use = g_vf.used;
        uint64_t set[VF_SET]; uint32_t hits[VF_SET]; char last[sizeof(g_vf.last)];
        memcpy(set, g_vf.set, sizeof(set)); memcpy(hits, g_vf.hits, sizeof(hits)); memcpy(last, g_vf.last, sizeof(last));
        g_vf.frames = g_vf.found = g_vf.first = g_vf.late = g_vf.us = g_vf.us_max = g_vf.dw = g_vf.dw_max = g_vf.moved = g_vf.full = g_vf.used = 0;
        __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
        if (fr) {
            char a[VF_SET * 28u + 8u] = "";
            for (uint32_t i = 0, o = 0; i < ns && i < VF_SET && o < sizeof(a); i++) o += (uint32_t)snprintf(a + o, sizeof(a) - o, " %c=%010llx x%u", 'a' + (int)i, (unsigned long long)set[i], hits[i]);
            lg("VELFIND %u frames: found in %u (%u in the list of the frame before), out of time %u | %u us a frame, most %u | %u dwords, most %u | %u lists%s | moved %u times | "
               "%s in %u passes of the canvas%s | addresses%s | last 40: %s\n", fr, found, first, late, us / fr, um, dw / fr, dm, li, full ? ", some frames had more than fit" : "", mv, use ? "USED" : "used", use,
               !used ? "" : gv_mvfg_trusted(V.gen) ? ", trusted" : ", in the check", a, last);
        }
    }
    if (used) return VF_WATCH;
    if (g_search_shut) return 0u;   // search_mark.h: not one walk for the vectors in this start
    if (uv_record() && g_mvfg && g_gvwide_fg && !g_scan_only && !g_scan_done && !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) return g_vf.looks < VF_LOOKS ? VF_LOOK : VF_WATCH;   // uv_take
    if (g_vf.looks >= VF_LOOKS) return 0u;
    if (VF_SAY) return VF_LOOK;
    return g_mvfg && g_mvsearch && g_gvwide_fg && !g_scan_only && !g_scan_done && !g_mvw_gaveup && !g_none_wait && g_gvc_game_n && !__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) &&
           !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE) && !__atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE) ? VF_LOOK : 0u;
}

// ---- scene_rect.h: what a look says of the scene's place in the picture ----
static void sr_look(const pm4_frame_t *f, int whole)
{
    static uint32_t said;
    uint32_t xy = 0, wh = 0, key = 1u;
    if (f->draws < 64u) return;
    #define SR_TELL(b) ((b)->scene || !(b)->tex_w || 2u * (b)->tex_w >= f->pic_w)   // not the icons
    for (uint32_t i = 0; i < f->nblit && i < PM4_MAX_BLIT; i++) if (SR_TELL(&f->blit[i])) key = key * 31u + (uint32_t)(f->blit[i].x * 7 + f->blit[i].y * 5 + f->blit[i].w * 3 + f->blit[i].h) + f->blit[i].tex_w * 11u + f->blit[i].tex_h * 13u;
    if (VF_SAY && key != said && g_sr.looks < 40u)   // dev builds: every draw that may be the one, also where none is
        for (uint32_t i = 0; i < f->nblit && i < PM4_MAX_BLIT; i++) {
            const pm4_blit_t *b = &f->blit[i];
            if (!SR_TELL(b)) continue;
            lg("SCENE -> DISPLAY %u.%u: draw %u of %u, %s %010llx, viewport %d %d %dx%d, scissor %s %ux%u, %u vertices, samples %010llx %ux%u%s\n", g_sr.looks, i, b->draw, f->draws,
               b->disp ? "display buffer" : "a target of its size", (unsigned long long)b->base, (int)b->x, (int)b->y, (int)b->w, (int)b->h, b->scissor ? "to" : "off", b->sx, b->sy,
               b->verts, (unsigned long long)b->tex, b->tex_w, b->tex_h, b->scene ? " = THE SCENE" : "");
        }
    const int got = sr_read(f, &xy, &wh);
    if (VF_SAY && key != said && g_sr.looks < 40u) lg("SCENE -> DISPLAY %u: %s %ux%u at (%u, %u)%s\n", g_sr.looks, got ? "this frame says" : "no way from the display to the scene,", wh >> 16, wh & 0xFFFFu, xy >> 16, xy & 0xFFFFu,
                                                              got && !wh ? " = the whole picture" : "");
    #undef SR_TELL
    said = key;
    g_sr.looks++;
    if (!got || (!whole && !wh)) return;   // half a frame can show the rectangle, not that there is none
    const int was = g_sr.st;
    if (sr_vote(xy, wh)) lg("SCENE RECT %ux%u at (%u, %u) of %ux%u: settled%s\n", wh ? wh >> 16 : g_dw, wh ? wh & 0xFFFFu : g_dh, xy >> 16, xy & 0xFFFFu, g_dw, g_dh, wh ? "" : ", the whole picture");
    else if (was != g_sr.st) lg("SCENE RECT %s\n", g_sr.st == SR_MOVES ? "a look shows another one: no vectors until three agree" : "as before");
}
static uint32_t sr_every(void)   // time to the next look
{
    if (g_search_shut) return 0u;
    if (g_sr.st == SR_MOVES) return 1000000u;
    if (!g_mvfg || g_scan_only || !g_gvc_game_n) return 0u;
    if (g_sr.st == SR_NONE) return g_sr.looks < 40u ? 3000000u : 0u;
    return g_sr.wh ? 10000000u : V.ok ? 60000000u : 0u;
}
