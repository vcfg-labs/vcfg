// velfind.h - the velocity in a target that lies at another address in every other frame (part of gv.c; CUSA08609 integer, CUSA10249 FLOAT).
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
// FLOAT targets (16_16, and 16_16_16_16 among three or more colour targets) are nothing special: nearly every game has them, and most lie still. For those
// all stays as it was. The looks note where they lie (fv_look): three addresses in the last six looks, or an address that changes from
// frame to frame in a trial of the search, and the target moves. Then it goes by its name like the integer ones, and whatever the scanner or gvcache
// hold of it by an address is out (fv_fixed): that memory holds something else in most frames, so no check of it says anything. One with four channels
// also needs the word of the scanner's pass detector (fv_evid): colour has that format too. Two targets of one key in a frame: which of
// them the search finds first is not known, so neither is used.
// The depth target of such a game moves as well (zv_look). It has no name, only gv_zfg_target asks zv_now for its place instead of taking Z.addr.
// A velocity packed into 2_10_10_10 UNORM (RE Engine: CUSA09171, CUSA33388): the root of each axis in two of the channels, the signs in the alpha, filled by a pass
// over the whole screen from the depth and two cameras, then by whatever moves. Colour, normals and display buffers have that format too, so the look reads the
// pixel shader (pm4_sq_shader): two roots and an alpha of thirds, colour 0 alone, with the scene's depth. Without that word no such target is ever a candidate,
// and no other title has one. It goes by its name like an integer one, also if it lies still; the key has the tile mode, which the display buffers
// do not share, and the address of that shader: another target of the kind stood first in the frames of CUSA33388, in colour 0 beside three more. Every look says the
// shader anew, and while the search finds nothing the looks come sooner. If it finds another one than the looks twice, the target is out until they agree again,
// twice in a row (sq_look). Lines: VELSQRT.
// One that lies still has a name as well, and nothing says that it will: a menu lies still, and the play behind it does not (CUSA10249: 45 s of decodes at an old
// address, and two proofs that did not last). So the target in the check or in use, if a look sees it as such a colour target at that very address and the search
// finds it there too, goes by its name from then on (fv_lift): the same memory, the same decode, the same proof, and the record with it. While it has never
// moved, a frame whose search ran out of time has the address it always had (vf_now). Whoever has no such role stays known by the address.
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
#define VF_LOOK   3000000u        // between two looks while there are no vectors (3 to 14 ms of the io thread each) ..
#define VF_LOOKS  200u            // .. of which there are so many in a start
#define VF_SOON   8u              // looks a second apart while the target in the check is known by an address and may have a name
#define VF_WATCH  30000000u       // while such a target is in use: is it still of that size?
#define VF_LISTS  256u            // lists of a frame (61 to 77 in CUSA08609). One with more has no address: what is not known is not used
#define VF_SET    8u
#define VF_RING   64u
#define VF_BACK   4096u           // dwords: the search of the next frame begins so far in front of the last place
static struct {
    volatile uint32_t lock, on, zon;                  // on: the lists are kept and searched; zon: for the depth target too
    uint32_t done;                                    // lists of this frame that have been searched (vf_now)
    uint64_t now;                                     // and what it was
    uint32_t miss, whole;                             // looks in a row without the target in use; ones that found it whole
    const void *p[VF_LISTS]; uint32_t sz[VF_LISTS], n;   // the lists of the frame that is being submitted, or that has just been
    uint32_t lost;                                    // .. and some of them are missing
    pm4_find_t k, kz;
    mcache_t mc;
    uint32_t at, full;                                // the list it was in; frames that lost a list
    uint32_t gone;                                    // frames in a row in which it was not found
    uint32_t nohit, pos, zat, zpos;                          // and how far into it; the same of the depth target
    uint64_t znow; uint32_t zfound, zlost;            // the depth target of this frame, 0 = not found; frames with and without it, since the last line
    uint32_t tn, tmoved; uint64_t tlast;              // the trial of a FLOAT target: frames, how often it lay elsewhere than in the frame before
    volatile uint32_t seq;                            // frames ended
    uint64_t base[VF_RING], zbase[VF_RING];           // by seq; 0 = not found
    uint32_t used;                                    // passes of the canvas that were given an address, since the last line
    uint32_t frames, found, first, late, us, us_max, dw, dw_max, moved, lists;   // since the last line
    uint64_t set[VF_SET]; uint32_t hits[VF_SET], nset;   // the addresses of this start
    char last[41];                                    // which of them, frame by frame
    uint32_t looks;
    uint64_t fix;                                     // where a target that goes by its name has always been, 0 = it has moved
    uint64_t soon_a; uint32_t soon;                   // the address in the check, and the looks it has had
} g_vf;

// The targets of gvprobe.h: which of them does this frame draw into? A walk over its lists (pm4_names_t), when the canvas asks and never again before
// the time it has taken has been spread over enough frames (VN_AVG a frame). It begins as far in front of the end of the frame as the first wanted target was
// first drawn into the last time, and a quarter more: the end of the frame has to be seen, the front does not. One that is not found there asks for a whole walk.
// Out of time, a list lost or not readable: nothing of this frame is known, and nothing is read. Under the lock of g_vf, whose lists it goes over
#define VN_US     2000u
#define VN_AVG    180u
#define VN_EVERY  3u
#define VN_BACK   4096u           // dwords on top of the quarter
#define VN_WHOLE  24u             // so many walks from inside the frame between two whole ones
static struct {
    volatile uint32_t on, wait;                       // wait: frames until the next walk
    uint32_t set, slow, mask;
    uint32_t far, seen, parts;                        // dwords from the end of the frame to begin at, 0 = the whole frame; targets the last whole walk has found
    pm4_names_t k;
    uint32_t walks, cut, late, broken, us, us_max, dw, frames;   // since the last line; cut: from inside the frame
    uint64_t next;
    uint32_t judged, changed, said_at, say, wc, f;   // strict (sst): walks that count, those it would judge otherwise, frame of the last such line; this walk's line
} g_vn_t;
static int vf_readable(const void *p, size_t n, void *u) { (void)u; return mem_okc(&g_vf.mc, (uintptr_t)p, n, PROT_CPU_READ); }
// submit thread(s): every call of the game (gv_look_submit), whatever the scanner does. The first list behind the end of a frame ends what was known of
// that frame: our pass that goes ahead of this list (vout_ahead) has been built by now
static void zv_set(const pm4_desc_t *d, uint32_t w, uint32_t h);
static void vf_submit(uint32_t count, void *const dcb[], const uint32_t *sz)
{
    g_zv_start = zv_set;
    if ((!g_vf.on && !g_vf.zon && !g_vn_t.on) || !count || !dcb || !sz) return;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    if (!g_vf.n) { g_vf.now = g_vf.znow = 0; g_vf.done = 0; g_vf.lost = 0; }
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
// lock held: one key in the n lists of the frame. *at, *pos: where it was the last time; the search begins a little in front of that, goes on to the end, then
// takes the rest. Out of time: the next frame goes on where this one ended, so a pass that has moved far is found again in a few frames
static uint64_t vf_find(pm4_find_t *k, uint32_t *at, uint32_t *pos)
{
    const uint32_t n = g_vf.n, a = *at < n ? *at : 0u, from = *at < n && *pos > 2u * VF_BACK ? *pos - VF_BACK : 0u;
    k->dw = 0; k->late = 0; k->base = 0;
    for (uint32_t i = 0; i < n + (from != 0u); i++) {
        const uint32_t j = (a + i) % n;
        k->have = 0; k->skip = i ? 0u : from; k->stop = i == n ? from : 0u;
        if (pm4_find_cb(k, (const uint32_t *)g_vf.p[j], g_vf.sz[j] / 4u)) { *at = j; *pos = k->at; return k->base; }
        if (k->late) { *at = j; *pos = k->at + VF_BACK; break; }
    }
    return 0;
}
static uint32_t vn_len(uint32_t i)   // list i of the frame, all of its buffers
{
    const uint32_t *p; uint32_t n;
    const uint32_t f = pm4_chain_hop(vf_readable, NULL, (const uint32_t *)g_vf.p[i], g_vf.sz[i] / 4u, ~0u, &p, &n);
    return f + n;
}
static uint32_t vn_walk(uint32_t nl)   // submit thread, lock held: the nl lists of the frame. The targets it draws into and leaves whole
{
    const uint64_t t0 = pm4_clock(NULL);
    pm4_names_t *k = &g_vn_t.k;
    volatile char here = 0;
    uint32_t want = 0, all = 0, from = 0, li = 0, mask = 0;
    for (uint32_t i = 0; i < PM4_NAMES; i++) want |= (uint32_t)(k->key[i].fmt != 0u) << i;
    g_vf.mc.n = 0;
    __atomic_store_n(&g_walk_sp, (uintptr_t)&here, __ATOMIC_RELEASE);
    k->until = t0 + VN_US;
    pm4_names_begin(k);
    for (uint32_t i = 0; i < nl; i++) all += vn_len(i);
    if (g_vn_t.far && g_vn_t.far < all) {
        from = all - g_vn_t.far;
        uint32_t front = 0, n = 0;
        for (uint32_t len; li < nl && front + (len = vn_len(li)) <= from; li++) front += len;
        if (li < nl) {
            const uint32_t *p;
            const uint32_t at = pm4_chain_hop(vf_readable, NULL, (const uint32_t *)g_vf.p[li], g_vf.sz[li] / 4u, from - front, &p, &n);
            from = front + at; k->part = from != 0u;
            pm4_names_list(k, p, n); li++;
        }
    }
    for (uint32_t i = li; i < nl && !k->late; i++) pm4_names_list(k, (const uint32_t *)g_vf.p[i], g_vf.sz[i] / 4u);
    __atomic_store_n(&g_walk_sp, (uintptr_t)0, __ATOMIC_RELEASE);
    if (!k->late && !k->gone) {
        uint32_t far = 0;
        for (uint32_t i = 0; i < PM4_NAMES; i++) {
            if (!(want >> i & 1u) || !k->at[i]) continue;
            mask |= (uint32_t)(k->st[i] == 1u) << i;
            const uint32_t d = all > from + k->first[i] ? all - from - k->first[i] : 0u;
            if (k->st[i] == 1u && d > far) far = d;
        }
        if (!k->part) { g_vn_t.seen = mask; g_vn_t.parts = 0; }
        g_vn_t.far = !mask || (k->part && ((g_vn_t.seen & ~mask) || ++g_vn_t.parts >= VN_WHOLE)) ? 0u : far + far / 4u + VN_BACK;
        uint32_t wc = 0;   // whole today, not so by the strict rule
        for (uint32_t i = 0; i < PM4_NAMES; i++) wc += (want >> i & 1u) && k->at[i] && k->st[i] == 1u && k->sst[i] == 2u;
        const uint32_t f = g_vf.seq, j = ++g_vn_t.judged;
        g_vn_t.changed += wc != 0u;
        // the first 30, then every 600th; one that would change: the first 30 of them, then at most one in 60 frames
        g_vn_t.say = j <= 30u || !(j % 600u) || (wc && (g_vn_t.changed <= 30u || f - g_vn_t.said_at >= 60u));
        if (g_vn_t.say && wc) g_vn_t.said_at = f;
        g_vn_t.wc = wc; g_vn_t.f = f;
    } else g_vn_t.far = 0;
    const uint32_t us = (uint32_t)(pm4_clock(NULL) - t0);
    g_vn_t.walks++; g_vn_t.cut += k->part; g_vn_t.late += k->late; g_vn_t.broken += k->gone != 0u && !k->late; g_vn_t.us += us; g_vn_t.dw += k->dw;
    if (us > g_vn_t.us_max) g_vn_t.us_max = us;
    if (k->late) { if (g_vn_t.slow < 16u) g_vn_t.slow = g_vn_t.slow ? g_vn_t.slow * 2u : 2u; } else g_vn_t.slow = 1u;
    const uint32_t w = (us + VN_AVG - 1u) / VN_AVG * g_vn_t.slow;
    g_vn_t.wait = w > VN_EVERY ? w : VN_EVERY;
    g_vn_t.mask = mask;
    return mask;
}
// submit thread, lock held: the lists of the frame so far, once
static void vf_search(void)
{
    const uint32_t n = g_vf.n, at = n && g_vf.at < n ? g_vf.at : 0u;
    if (!n || g_vf.done == n) return;
    const uint64_t t0 = pm4_clock(NULL);
    volatile char here = 0;
    uint64_t hit = 0;
    g_vf.done = n;
    g_vf.mc.n = 0;
    g_vf.k.until = t0 + VF_US; g_vf.kz.until = t0 + VF_US / 4u;
    g_vf.k.dw = g_vf.k.late = 0u;
    __atomic_store_n(&g_walk_sp, (uintptr_t)&here, __ATOMIC_RELEASE);
    if (g_vf.zon) g_vf.znow = vf_find(&g_vf.kz, &g_vf.zat, &g_vf.zpos);   // it is drawn first: near the front of its list
    // one long list without a way through it: the time is up in front of the pass in every frame. After 64 of them only every 32nd tries
    if (g_vf.on && (g_vf.nohit < 64u || !(++g_vf.nohit & 31u))) {
        hit = vf_find(&g_vf.k, &g_vf.at, &g_vf.pos);
        g_vf.nohit = hit ? 0u : g_vf.k.late ? g_vf.nohit + (g_vf.nohit < 64u) : g_vf.nohit;
    }
    __atomic_store_n(&g_walk_sp, (uintptr_t)0, __ATOMIC_RELEASE);
    const uint32_t us = (uint32_t)(pm4_clock(NULL) - t0), dw = g_vf.k.dw + (g_vf.zon ? g_vf.kz.dw : 0u);
    g_vf.now = hit;
    g_vf.us += us; if (us > g_vf.us_max) g_vf.us_max = us;
    g_vf.dw += dw; if (dw > g_vf.dw_max) g_vf.dw_max = dw;
    g_vf.late += g_vf.k.late;
    if (hit && hit != g_vf.fix) g_vf.fix = 0;
    if (hit) { g_vf.found++; g_vf.first += g_vf.at == at; }
}
// submit thread, the canvas builds: where the target lies in the frame whose lists went out last. Behind gv_frame_end (vout_ahead) it is the frame that ended
static uint64_t vf_now(void)
{
    uint32_t tries = 0;
    if (!g_vf.on) return 0;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) if (++tries > 100000u) return 0;
    vf_search();
    const uint64_t b = g_vf.lost || (!g_vf.now && g_vf.k.late) ? g_vf.fix : g_vf.now;   // never the address of another frame, but for one that has none
    g_vf.used += b != 0u;
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    return b;
}
// the same for the depth target
static uint64_t zv_now(void)
{
    uint32_t tries = 0;
    if (!g_vf.zon) return 0;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) if (++tries > 100000u) return 0;
    vf_search();
    const uint64_t b = g_vf.lost ? 0u : g_vf.znow;
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    return b;
}
// io thread (g_vp_keys): the targets to look for from the next frame on
static void vn_keys(const pm4_name_t *key, uint32_t set)
{
    uint32_t n = 0;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    memcpy(g_vn_t.k.key, key, sizeof(g_vn_t.k.key));
    for (uint32_t i = 0; i < PM4_NAMES; i++) n += key[i].fmt != 0u;
    g_vn_t.k.n = PM4_NAMES; g_vn_t.k.readable = vf_readable; g_vn_t.k.clock = pm4_clock;
    g_vn_t.set = set; g_vn_t.mask = 0; g_vn_t.far = 0;
    if (!g_vn_t.on) g_vn_t.wait = 0;
    if (!g_vn_t.on && !g_vf.on && !g_vf.zon) { g_vf.n = 0; g_vf.done = 0; }   // lists of a frame long gone; of this one the rest is seen, and the end is what counts
    __atomic_store_n(&g_vn_t.on, n != 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
}
// submit thread, the canvas builds (g_vp_named): the targets this frame draws into so far, 0 = none, or not known of this frame
static uint32_t vn_named(uint64_t at[PM4_NAMES], uint32_t *set)
{
    uint32_t tries = 0, mask = 0;
    if (!g_vn_t.on || g_vn_t.wait) return 0;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) if (++tries > 100000u) return 0;
    // behind gv_frame_end (vout_ahead) nothing: the game may be writing the next frame into the lists of the one that ended, and they would name what is not drawn yet
    const uint32_t nl = g_vf.n;
    g_vn_t.say = 0;
    if (g_vn_t.on && !g_vn_t.wait && nl && !g_vf.lost) { mask = vn_walk(nl); memcpy(at, g_vn_t.k.at, sizeof(g_vn_t.k.at)); *set = g_vn_t.set; }
    const uint32_t say = g_vn_t.say, wc = g_vn_t.wc, f = g_vn_t.f, jn = g_vn_t.judged, ch = g_vn_t.changed;
    const pm4_names_cnt_t c = g_vn_t.k.cnt;
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    if (say) {
        lg("NAMES: f=%u draws=%u mask_unseen=%u cc_unseen=%u zslice_unseen=%u zinfo_unseen=%u stencil_w=%u sciss=%u sciss_unseen=%u lift=%u lift_unproven=%u would_change=%u\n",
           f, c.draws, c.mask_unseen, c.cc_unseen, c.zslice_unseen, c.zinfo_unseen, c.stencil_w, c.sciss, c.sciss_unseen, c.lift, c.lift_unproven, wc);
        lg("NAMES total: %u of %u judged frames would change\n", ch, jn);
    }
    return mask;
}
static void vn_io(uint64_t now)   // io thread: a line every 10 s
{
    if (!g_vn_t.on || now < g_vn_t.next) return;
    g_vn_t.next = now + 10000000u;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    const uint32_t fr = g_vn_t.frames, c = g_vn_t.cut, w = g_vn_t.walks, l = g_vn_t.late, g = g_vn_t.broken, us = g_vn_t.us, um = g_vn_t.us_max, dw = g_vn_t.dw, m = g_vn_t.mask;
    g_vn_t.frames = g_vn_t.cut = g_vn_t.walks = g_vn_t.late = g_vn_t.broken = g_vn_t.us = g_vn_t.us_max = g_vn_t.dw = 0;
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    if (w) lg("VPROBE lists: %u walks in %u frames, %u from inside the frame, %u out of time, %u with a list that could not be read | %u us a walk, most %u, %u dwords, %u us a frame | drawn and whole in the last frame: mask %02x\n",
              w, fr, c, l, g, us / w, um, dw / w, fr ? us / fr : 0u, m);
}
// submit thread, the end of a frame
static void vf_frame_end(void)
{
    if (!g_vf.on && !g_vf.zon && !g_vn_t.on) return;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    if (g_vf.n) {
        vf_search();
        const uint64_t b = g_vf.lost ? 0u : g_vf.now, was = g_vf.base[g_vf.seq % VF_RING];
        g_vf.frames++; g_vf.lists = g_vf.n; g_vf.full += g_vf.lost;
        g_vf.moved += b && was && was != b;
        if (b) { g_vf.tn++; g_vf.tmoved += g_vf.tlast && g_vf.tlast != b; g_vf.tlast = b; }
        if (g_vf.zon) { if (g_vf.znow && !g_vf.lost) g_vf.zfound++; else g_vf.zlost++; }
        g_vf.gone = b ? 0u : g_vf.gone + 1u;
        vf_note(b);
        g_vf.base[(g_vf.seq + 1u) % VF_RING] = b;
        g_vf.zbase[(g_vf.seq + 1u) % VF_RING] = g_vf.zon && !g_vf.lost ? g_vf.znow : 0u;
        __atomic_store_n(&g_vf.seq, g_vf.seq + 1u, __ATOMIC_RELEASE);
        if (g_vn_t.wait) g_vn_t.wait--;
        g_vn_t.frames++;
        g_vf.n = 0;   // `now` stays until the next list: the pass of this frame may still be built
    }
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
}
// io thread: the write to look for from now on; the registers are those the game sets (low bits: pitch / 8 - 1, pitch * rows / 64 - 1)
static void vf_key(uint32_t slot, uint32_t num, uint32_t fmt, uint32_t pitch, uint32_t slice, uint32_t tile1, uint64_t pc)   // tile1: tile mode + 1, 0 = any; pc: the pixel shader, 0 = any
{
    if (g_vf.on && g_vf.k.pc == pc && g_vf.k.tile1 == tile1 && g_vf.k.slot == slot && g_vf.k.num == num && g_vf.k.fmt == fmt && !((g_vf.k.pitch ^ pitch) & 0x7FFu) && !((g_vf.k.slice ^ slice) & 0x3FFFFFu)) return;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    memset(&g_vf.k, 0, sizeof(g_vf.k));
    g_vf.k.slot = slot; g_vf.k.fmt = fmt; g_vf.k.num = num; g_vf.k.pitch = pitch; g_vf.k.slice = slice; g_vf.k.tile1 = tile1; g_vf.k.pc = pc;
    g_vf.k.readable = vf_readable; g_vf.k.clock = pm4_clock;
    g_vf.n = 0; g_vf.lost = 0; g_vf.done = 0; g_vf.now = 0; g_vf.at = 0; g_vf.pos = 0; g_vf.nohit = 0; g_vf.gone = 0;
    g_vf.tn = g_vf.tmoved = 0; g_vf.tlast = 0; g_vf.fix = 0;
    memset(g_vf.base, 0, sizeof(g_vf.base));
    if (!g_vf.last[0]) { memset(g_vf.last, '.', sizeof(g_vf.last) - 1u); g_vf.last[sizeof(g_vf.last) - 1u] = 0; }
    g_uv_now = vf_now;
    __atomic_store_n(&g_vf.on, 1u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    lg("VELFIND the lists of every frame are searched for colour slot %u, %s %s, pitch %u, from now on (at most %u us)\n", slot, pm4_fmt_name(0, fmt), pm4_num_name(num), ((pitch & 0x7FFu) + 1u) * 8u, VF_US);
}
static int v4_dead(uint64_t base);
static int mv_score(const mv_cand_t *c);
static void mvfg_pick(void);
int gv_mvfg_trusted(uint32_t gen);
static int uv_record(void);
static int uv_take(const pm4_uv_t *u, uint64_t name);
// io thread: the target of a look, whole at the end of its frame, goes to the canvas check behind every other candidate
static uint64_t uv_name(const pm4_uv_t *u) { return UV_NAMEF(u->slot, u->d.num, u->d.fmt); }
static mv_cand_t *uv_entry(const pm4_uv_t *u, uint32_t draws)
{
    const uint64_t name = uv_name(u);
    int j = 0;
    while (j < g_mvc_n && g_mvc[j].base != name) j++;
    if (j == g_mvc_n) {
        if (g_mvc_n < MV_NC) g_mvc_n++;
        else { j = 0; for (int k = 1; k < MV_NC; k++) if (g_mvc[k].score < g_mvc[j].score) j = k; if (g_mvc[j].base == V.addr) return NULL; }
        lg("VELFIND %010llx is the name of that target from here on: to the canvas check, %s every other candidate\n", (unsigned long long)name, u->d.num == 7u ? "in front of" : "behind");
    }
    mv_cand_t *c = &g_mvc[j];
    memset(c, 0, sizeof(*c));
    c->base = name; c->d = u->d; c->cap = u->d; c->w = u->w; c->h = u->h; c->draws = c->zdraws = c->wdraws = u->draws; c->fdraws = draws;
    c->slots = 1u << u->slot; c->taa = UV_TAA; c->seen = 1; c->samp_ps = u->rd_ps; c->samp_cs = u->rd_cs;
    c->score = mv_score(c);
    return c;
}
static void uv_candidate(const pm4_uv_t *u, uint32_t draws)
{
    const uint64_t name = uv_name(u);
    if (!g_mvfg || !g_mvsearch || !g_gvwide_fg || g_scan_only || draws < GVW_GAME_DRAWS || (u->draws < 8u && !u->sq)) return;
    if (V.ok && V.addr == name && V.d.pitch == u->d.pitch && V.d.alloc_h == u->d.alloc_h) {
        g_vf.miss = 0; g_uv_gone = 0;
        if (V.w != u->w || V.h != u->h) { pm4_rt_t r; memset(&r, 0, sizeof(r)); r.w = u->w; r.h = u->h; v_resize(&r); }
        return;
    }
    if (uv_take(u, name)) return;   // proven before: at once
    if (__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) || g_scan_done || (g_mvw_gaveup && !g_mvw_retry_pend) || g_none_wait || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE) || v4_dead(name)) return;
    if (!uv_entry(u, draws)) return;
    if (g_mvw_gaveup) {   // the others wait for 60 s of motion and one more round: this one does not
        g_mvw_gaveup = 0; g_mvw_lent = 1;
        lg("VELFIND %010llx: every other candidate has failed: it has the trial while they wait for their retry round\n", (unsigned long long)name);
    }
    if (!V.ok || u->d.num == 7u) mvfg_pick();   // a FLOAT one also in the place of what is in the check, which nothing has proven (V.id above)
}
static int fv_lift(const pm4_uv_t *u, uint32_t draws);   // gv.c: the target in the check or in use goes by its name from here on
static const char *vf_kind(uint32_t k, char *o, size_t n)
{
    if (k == ~0u) snprintf(o, n, "a DMA");
    else snprintf(o, n, "%s target %s %s", k >> 16 ? "depth" : "colour", pm4_fmt_name(k >> 16, k & 0xFFu), pm4_num_name((k >> 8) & 0xFFu));
    return o;
}
// ---- FLOAT targets: does it move? (io thread) ----
static uint32_t g_fv_again, g_fv_after, g_fv_gen; static int g_fv_trial = -1;
static int fv_known(const pm4_uv_t *u);   // gv.c: the record holds it by its name
static int fv_likely(const pm4_uv_t *u)
{
    if (fv_known(u)) return 1;
    if (u->d.fmt == 5u) return 1;
    for (uint32_t i = 0; i < 4u; i++) if (g_fv_ev[i].fmt == u->d.fmt && g_fv_ev[i].pitch == u->d.pitch && g_fv_ev[i].rows == u->d.alloc_h && (g_fv_ev[i].slots >> u->slot & 1u)) return 1;
    return 0;
}
static uint32_t fv_distinct(const fv_t *v)
{
    uint32_t n = 0;
    for (uint32_t i = 0; i < FV_RING && i < v->n; i++) {
        uint32_t j = 0;
        while (j < i && v->base[j] != v->base[i]) j++;
        n += j == i;
    }
    return n;
}
static void fv_drop_fixed(void);   // gv.c: from the candidates, the check and the record
static fv_t *fv_of(const pm4_uv_t *u, int add)
{
    fv_t *o = &g_fv[0];
    for (uint32_t i = 0; i < FV_N; i++) if (g_fv[i].name == uv_name(u) && g_fv[i].pitch == u->d.pitch && g_fv[i].rows == u->d.alloc_h) return &g_fv[i];
    if (!add) return NULL;
    for (uint32_t i = 1; i < FV_N; i++) if (!g_fv[i].moves && (o->moves || g_fv[i].n < o->n)) o = &g_fv[i];
    if (o->moves || o == (g_fv_trial >= 0 ? &g_fv[g_fv_trial] : NULL)) return NULL;
    memset(o, 0, sizeof(*o));
    o->name = uv_name(u); o->pitch = u->d.pitch; o->rows = u->d.alloc_h;
    return o;
}
static void fv_say(const fv_t *v, const pm4_uv_t *u, const char *how)
{
    char a[FV_RING * 12u + 4u] = "";
    for (uint32_t i = 0, o = 0; i < FV_RING && i < v->n; i++) o += (uint32_t)snprintf(a + o, sizeof(a) - o, " %010llx", (unsigned long long)v->base[i]);
    lg("VELFLOAT %010llx: colour %u, %s FLOAT %ux%u pitch %u rows %u MOVES (%s; the looks:%s): by its name from here on, what is known of it by an address is out\n",
       (unsigned long long)v->name, u->slot, pm4_fmt_name(0, u->d.fmt), u->w, u->h, u->d.pitch, u->d.alloc_h, how, a);
}
// the FLOAT target of this look that moves and may be the velocity, NULL = none
static const pm4_uv_t *fv_look(const pm4_frame_t *f, uint32_t seq)
{
    const pm4_uv_t *best = NULL;
    const int busy = V.ok && uv_is(V.addr);
    int again = 0, moved = 0;
    if (g_fv_trial >= 0 && (busy || g_vf.tn >= FV_TRIAL)) {   // the search has followed it for a while
        fv_t *v = &g_fv[g_fv_trial];
        if (!busy && g_vf.tmoved >= FV_TRIAL_MOVED) v->moves = 2;
        else { v->base[0] = v->base[(v->n - 1u) % FV_RING]; v->n = 1u; }   // it lies still: another place than before, that is all
        g_fv_trial = -1;
    }
    for (uint32_t i = 0; i < f->nuv; i++) {
        const pm4_uv_t *u = &f->uv[i];
        if (u->d.num != 7u || u->draws < 8u) continue;
        uint32_t two = 0;
        for (uint32_t j = 0; j < i; j++) two |= f->uv[j].d.num == 7u && f->uv[j].slot == u->slot && f->uv[j].d.fmt == u->d.fmt && f->uv[j].d.pitch == u->d.pitch && f->uv[j].d.alloc_h == u->d.alloc_h;
        fv_t *v = fv_of(u, !two);
        if (!v || v->out) continue;
        const uint64_t b = g_vf.on && g_vf.seq - seq < VF_RING && v->name == UV_NAMEF(g_vf.k.slot, g_vf.k.num, g_vf.k.fmt) ? g_vf.base[seq % VF_RING] : 0u;
        if (b) v->other = b == u->base ? 0u : v->other + 1u;
        if (two || v->other >= 2u) {
            v->out = 1;
            if (v->moves) lg("VELFLOAT %010llx: %s: not used by its name\n", (unsigned long long)v->name, two ? "two targets of its kind in one frame" : "the search finds another target than the looks");
            continue;
        }
        v->base[v->n++ % FV_RING] = u->base;
        uint32_t k = 0;
        while (k < v->nall && k < FV_ALL && v->all[k] != u->base) k++;
        if (k == v->nall || k == FV_ALL) v->all[v->nall++ % FV_ALL] = u->base;
        if (v->n >= 3u * FV_RING) v->n -= FV_RING;
        const uint32_t d = fv_distinct(v);
        if (!v->moves && fv_known(u)) { v->moves = 1; moved = 1; }
        // the target in the check or in use, known by its address so far: a second later the search has followed it, and both say the same
        const int mine = !v->moves && !u->by_draw && V.ok && !uv_is(V.addr) && V.addr == u->base;
        int gone = 0;   // .. or a look has seen it there, and now it lies elsewhere: what is read at that address is something else
        for (uint32_t i2 = 0; !v->moves && !u->by_draw && V.ok && !uv_is(V.addr) && V.addr != u->base && i2 < v->nall && i2 < FV_ALL; i2++) gone |= v->all[i2] == V.addr;
        if (((mine && b == u->base) || gone) && fv_lift(u, f->draws)) {
            v->moves = 1; moved = 1;
            if (g_fv_trial == (int)(v - g_fv)) g_fv_trial = -1;
        }
        // one like it: the address in the check may be of a frame long gone, where no look will ever see it. The search tells within 20 frames whether this one moves
        const int like = !v->moves && v->tries < 4u && V.ok && V.wide && !uv_is(V.addr) && !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE) && V.d.fmt == u->d.fmt && V.d.num == 7u && V.d.pitch == u->d.pitch && V.w == u->w && V.h == u->h;
        const int was = v->moves;
        if (!v->moves && d >= FV_MOVES) v->moves = 1;
        if (v->moves && (!was || was == 2)) { fv_say(v, u, was ? "from frame to frame" : "from look to look"); v->moves = 1; moved = 1; }
        if (!v->moves && (d == 2u || mine || like) && !busy && g_fv_trial < 0 && fv_likely(u) && !g_search_shut) {
            g_fv_trial = (int)(v - g_fv); again = 1;
            if (d != 2u && !mine) v->tries++;
            vf_key(u->slot, u->d.num, u->d.fmt, u->cb_pitch, u->cb_slice, 0u, 0u);
            g_vf.tn = g_vf.tmoved = 0; g_vf.tlast = 0;
        }
        if (v->moves && !u->by_draw && fv_likely(u) && (!best || u->draws > best->draws)) best = u;
    }
    for (uint32_t i = 0; i < FV_N; i++) moved |= g_fv[i].moves != 0;
    if (moved) fv_drop_fixed();   // every look: a scan may have brought one back from an address no look had seen yet
    g_fv_again = again || g_fv_trial >= 0;
    return best;
}
// ---- the depth target: does it move? (io thread) ----
static void zv_set(const pm4_desc_t *d, uint32_t w, uint32_t h)
{
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    memset(&g_vf.kz, 0, sizeof(g_vf.kz));
    g_vf.kz.slot = PM4_FIND_Z; g_vf.kz.fmt = d->fmt; g_vf.kz.pitch = (d->pitch / 8u - 1u) | (d->alloc_h / 8u - 1u) << 11;
    g_vf.kz.readable = vf_readable; g_vf.kz.clock = pm4_clock;
    g_vf.znow = 0; g_vf.zat = g_vf.zpos = 0; g_vf.done = 0;
    g_zv.d = *d; g_zv.w = w; g_zv.h = h; g_zv.bad = 0;
    g_uv_znow = zv_now;
    memset(g_vf.zbase, 0, sizeof(g_vf.zbase));
    __atomic_store_n(&g_vf.zon, 1u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_zv.on, !g_zv.trial, __ATOMIC_RELEASE);   // the record of an earlier start has had its trial
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
}
static void zv_off(const char *why)
{
    g_zv.trial = 0; g_zv.never = 1;
    __atomic_store_n(&g_zv.on, 0, __ATOMIC_RELEASE); __atomic_store_n(&g_vf.zon, 0u, __ATOMIC_RELEASE);
    g_zv.n = 0;
    lg("DEPTHFIND off: %s\n", why);
}
static void zv_look(const pm4_frame_t *f, uint32_t seq, int moves)   // moves: the velocity of this game does
{
    const pm4_rt_t *r = NULL, *first = NULL;
    if (!g_zfg || !Z.ok || g_zv.never) return;
    #define ZV_LIKE(x) ((x)->d.depth && (x)->d.fmt == Z.d.fmt && (x)->w == Z.w && (x)->h == Z.h && (x)->zdraws >= 16u)
    for (uint32_t i = 0; i < f->nrt; i++) if (ZV_LIKE(&f->rt[i]) && (!r || f->rt[i].zdraws > r->zdraws)) r = &f->rt[i];   // the scene's: a readable copy is drawn too, with fewer draws
    if (!r) return;
    for (uint32_t i = 0; i < f->nrt && !first; i++) if (f->rt[i].d.depth && f->rt[i].d.fmt == r->d.fmt && f->rt[i].d.pitch == r->d.pitch && f->rt[i].d.alloc_h == r->d.alloc_h) first = &f->rt[i];
    #undef ZV_LIKE
    if (g_zv.on || g_zv.trial) {   // a frame may name another one of its kind first, and never draw into it (CUSA04529)
        const uint64_t b = g_vf.seq - seq < VF_RING ? g_vf.zbase[seq % VF_RING] : 0u;
        if (first != r || r->d.pitch != g_zv.d.pitch || r->d.alloc_h != g_zv.d.alloc_h || (b && b != r->base)) {
            if (++g_zv.bad >= 2u) zv_off("the first depth target of its kind in the frame is not the scene's: by its address, as before");
        } else if (b) {
            g_zv.bad = 0;
            if (g_zv.trial) { g_zv.trial = 0; if (g_znoise) z_noise_set(0u, 0); __atomic_store_n(&g_zv.on, 1, __ATOMIC_RELEASE); lg("DEPTHFIND the search and the look agree on %010llx: used from now on\n", (unsigned long long)b); }
        }
        return;
    }
    if (first != r) { g_zv.n = 0; return; }
    g_zv.base[g_zv.n++ % FV_RING] = r->base;
    if (g_zv.n >= 3u * FV_RING) g_zv.n -= FV_RING;
    fv_t v; memset(&v, 0, sizeof(v)); memcpy(v.base, g_zv.base, sizeof(v.base)); v.n = g_zv.n;
    const uint32_t d = fv_distinct(&v);
    if (d < (moves ? 2u : FV_MOVES)) return;
    lg("DEPTHFIND the depth target %ux%u pitch %u rows %u moves (%u places in the last %u looks, now %010llx, the scanner's %010llx): looked for in the lists of every frame\n", r->w, r->h,
       r->d.pitch, r->d.alloc_h, d, g_zv.n < FV_RING ? g_zv.n : FV_RING, (unsigned long long)r->base, (unsigned long long)Z.addr);
    g_zv.trial = 1;
    zv_set(&r->d, r->w, r->h);
}
// io thread: the target in use is out
static void vf_out(const char *why)
{
    g_vf.miss = 0; g_uv_gone = 1;
    lg("VELFIND the target in use %s: dropped\n", why);
    if (g_vn_trust_addr == V.addr) { g_vn_trust_addr = 0; vn_event(VN_LOST, 0, 0); }
    __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.seeded = 0; V.id_miss = 0u; V.lost++;
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    V.want_scan = 1;
}
// ---- 2_10_10_10 of roots and signs (io thread) ----
static void sq_look(const pm4_frame_t *f, uint32_t seq, int whole)
{
    const pm4_uv_t *u = NULL;
    uint32_t n = 0;
    for (uint32_t i = 0; i < f->nuv; i++) if (f->uv[i].sq) { n++; if (!u) u = &f->uv[i]; }
    if (!u) return;
    const uint64_t name = uv_name(u), b = g_vf.on && g_vf.k.fmt == 9u && g_vf.seq - seq < VF_RING ? g_vf.base[seq % VF_RING] : 0u;
    if (b && whole) g_sqv.other = b == u->base ? 0u : g_sqv.other + 1u;
    char by[80], end[160];
    if (u->by_draw) snprintf(end, sizeof(end), "overwritten by %s at %010llx at draw %u of %u", vf_kind(u->by_kind, by, sizeof(by)), (unsigned long long)u->by, u->by_draw, f->draws);
    else snprintf(end, sizeof(end), whole ? "whole at the end, draw %u" : "NOT KNOWN: the look ended at draw %u", f->draws);
    if (VF_SAY || g_sqv.looks % 16u == 0u || n > 1u || g_sqv.other)
        lg("VELSQRT look %u: %010llx 2_10_10_10 UNORM %ux%u pitch %u rows %u tile %u, colour 0 alone with depth, its shader writes roots and signs (x, y in %s), %u draws from draw list %u dword %u | %s | "
           "read by %u passes and %u dispatches%s%s\n", g_sqv.looks, (unsigned long long)u->base, u->w, u->h, u->d.pitch, u->d.alloc_h, u->d.tile, u->sq == PM4_SQ_XY ? "x, y" : "y, z",
           u->draws, u->entry, u->dw, end, u->rd_ps, u->rd_cs, n > 1u ? " | TWO of them: not used" : "", !b ? "" : b == u->base ? " | the search found the same" : " | the search found ANOTHER");
    if (VF_SAY && u->cs) lg("VELSQRT a dispatch behind draw %u binds %010llx, which lies in its memory: it may write there\n", u->cs_draw, (unsigned long long)u->cs);
    if (u->pc != g_sqv.pc) {
        lg("VELSQRT its pixel shader lies at %010llx%s\n", (unsigned long long)u->pc, g_sqv.pc ? " now: the search goes on with that one" : "");
        g_sqv.pc = u->pc; g_sqv.other = 0;
    }
    if (!g_sqv.looks++) g_sqv.xy = u->sq == PM4_SQ_XY;            // the order of the decodes stays from here on
    if (g_sqv.out) {   // the search goes on for the looks to compare it with
        if (b && whole) g_sqv.agree = b == u->base ? g_sqv.agree + 1u : 0u;
        if (!V.ok || !uv_is(V.addr)) vf_key(0u, 0u, 9u, u->cb_pitch, u->cb_slice, u->d.tile + 1u, u->pc);
        if (g_sqv.agree < 2u) return;
        g_sqv.out = 0; g_sqv.other = 0;
        lg("VELSQRT the search and the looks agree again: back to the canvas check\n");
    }
    if (g_sqv.other >= 2u) {
        g_sqv.out = 1; g_sqv.pend = 0; g_sqv.agree = 0;
        lg("VELSQRT the search finds another target than the looks: not used until both agree again\n");
        for (int k = g_mvc_n - 1; k >= 0; k--) if (g_mvc[k].base == name) v4_forget(k);
        if (V.ok && V.addr == name) vf_out("is not the one the looks see");
        return;
    }
    if (n > 1u || !whole || u->by_draw || f->draws < GVW_GAME_DRAWS) return;
    g_sqv.want = 1;
    if (g_sqv.ready > 0) { uv_candidate(u, f->draws); return; }
    if (g_sqv.ready < 0 && !g_sqv.no) { g_sqv.no = 1; lg("VELSQRT the canvas has no memory to unpack it: not used\n"); }
    g_sqv.u = *u; g_sqv.draws = f->draws; g_sqv.pend = 1;       // vf_io, as soon as the canvas has its memory
}
// io thread: a look has gone through one frame. seq: the frame it was, as vf_frame_end counts; whole: read to its end, and in time
static void vf_look(const pm4_frame_t *f, uint32_t nlists, uint32_t seq, int whole)
{
    const pm4_uv_t *u = NULL;
    const int used = V.ok && uv_is(V.addr);
    for (uint32_t i = 0; i < f->nuv; i++) if (f->uv[i].d.num != 7u && !f->uv[i].sq && (!u || f->uv[i].draws > u->draws)) u = &f->uv[i];
    const pm4_uv_t *fl = whole && f->draws >= GVW_GAME_DRAWS ? fv_look(f, seq) : NULL;
    if (whole && f->draws >= GVW_GAME_DRAWS && V.ok && V.addr == g_vf.soon_a) g_vf.soon++;
    for (uint32_t i = 0; whole && V.ok && i < f->nrt; i++) if (f->rt[i].base == V.addr && !f->rt[i].d.depth && f->rt[i].d.fmt == V.d.fmt && f->rt[i].d.pitch == V.d.pitch) {   // gv_mvfg_trusted
        __atomic_store_n(&g_v_seen_at, sceKernelGetProcessTime(), __ATOMIC_RELEASE); __atomic_store_n(&g_v_seen_a, V.addr, __ATOMIC_RELEASE);
        break;
    }
    if (whole && f->draws >= GVW_GAME_DRAWS) { zv_look(f, seq, fl || used); if (g_fv_after) g_fv_after--; }
    static uint64_t counted;
    const uint64_t at = sceKernelGetProcessTime();
    if (at - counted >= VF_LOOK && f->draws >= GVW_GAME_DRAWS) { counted = at; g_vf.looks++; }   // others ask for looks too, and a menu says nothing
    if (used && whole && f->draws >= GVW_GAME_DRAWS) {   // the target in use is gone from the frame, or has another size in memory: three looks in a row
        int here = 0;
        for (uint32_t i = 0; i < f->nuv; i++)
            if (V.addr == uv_name(&f->uv[i]) && V.d.pitch == f->uv[i].d.pitch && V.d.alloc_h == f->uv[i].d.alloc_h) { if (!f->uv[i].sq) u = &f->uv[i]; here = 1; }
        if (here) g_vf.miss = 0u;
        else if (V.d.fmt != 9u || at - g_sqv.miss_at >= VF_WATCH / 2u) { g_vf.miss++; g_sqv.miss_at = at; }   // the looks that come sooner do not count
        if (g_vf.miss >= 3u) vf_out("was in none of the last three looks");
    }
    g_sqv.soon++;
    sq_look(f, seq, whole);
    if (fl && !(u && whole && !u->by_draw && V.ok && V.addr == uv_name(u))) uv_candidate(fl, f->draws);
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
    if (VF_SAY && !g_search_shut && u->draws >= 8u && g_fv_trial < 0 && !(V.ok && uv_is(V.addr) && V.addr != uv_name(u))) vf_key(u->slot, u->d.num, u->d.fmt, u->cb_pitch, u->cb_slice, 0u, 0u);
}
// io thread: a line every 10 s. Returns the time between two looks this part asks for, 0 = none
static uint32_t vf_io(uint64_t now)
{
    static uint64_t next;
    if (g_sqv.pend && g_sqv.ready > 0) { g_sqv.pend = 0; uv_candidate(&g_sqv.u, g_sqv.draws); }
    const int used = V.ok && uv_is(V.addr);
    if (used && V.d.fmt == 9u && !g_sqv.pc) __atomic_store_n(&g_vf.on, 0u, __ATOMIC_RELEASE);   // no look has named its shader yet
    else if (used) vf_key((uint32_t)(V.addr >> 8) & 15u, V.d.num, V.d.fmt, V.d.pitch / 8u - 1u, V.d.pitch * V.d.alloc_h / 64u - 1u, V.d.fmt == 9u ? V.d.tile + 1u : 0u, V.d.fmt == 9u ? g_sqv.pc : 0u);   // picked just now, or stored by an earlier start
    else if (!VF_SAY && g_vf.on && g_fv_trial < 0 && !g_sqv.out) __atomic_store_n(&g_vf.on, 0u, __ATOMIC_RELEASE);
    vn_io(now);
    if ((g_vf.on || g_vf.zon) && now >= next) {
        next = now + (VF_SAY ? 10000000u : 120000000u);
        while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
        const uint32_t fr = g_vf.frames, found = g_vf.found, first = g_vf.first, late = g_vf.late, us = g_vf.us, um = g_vf.us_max, dw = g_vf.dw, dm = g_vf.dw_max,
                       mv = g_vf.moved, li = g_vf.lists, zf = g_vf.zfound, zl = g_vf.zlost, full = g_vf.full, ns = g_vf.nset, use = g_vf.used;
        uint64_t set[VF_SET]; uint32_t hits[VF_SET]; char last[sizeof(g_vf.last)];
        memcpy(set, g_vf.set, sizeof(set)); memcpy(hits, g_vf.hits, sizeof(hits)); memcpy(last, g_vf.last, sizeof(last));
        g_vf.frames = g_vf.found = g_vf.first = g_vf.late = g_vf.us = g_vf.us_max = g_vf.dw = g_vf.dw_max = g_vf.moved = g_vf.full = g_vf.used = g_vf.zfound = g_vf.zlost = 0;
        __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
        if (fr) {
            char a[VF_SET * 28u + 8u] = "", z[64] = "";
            if (zf || zl) snprintf(z, sizeof(z), " | the depth target found in %u, not in %u", zf, zl);
            for (uint32_t i = 0, o = 0; i < ns && i < VF_SET && o < sizeof(a); i++) o += (uint32_t)snprintf(a + o, sizeof(a) - o, " %c=%010llx x%u", 'a' + (int)i, (unsigned long long)set[i], hits[i]);
            lg("VELFIND %u frames: found in %u (%u in the list of the frame before), out of time %u | %u us a frame, most %u | %u dwords, most %u | %u lists%s | moved %u times | "
               "%s in %u passes of the canvas%s | addresses%s | last 40: %s%s\n", fr, found, first, late, us / fr, um, dw / fr, dm, li, full ? ", some frames had more than fit" : "", mv, use ? "USED" : "used", use,
               !used ? "" : gv_mvfg_trusted(V.gen) ? ", trusted" : ", in the check", a, last, z);
        }
    }
    // 2_10_10_10: no look has seen its shader yet, or it lies elsewhere now. Ten looks two seconds apart, then the usual pace, until it is found
    if (used ? V.d.fmt == 9u : gvc_v_fmt() == 9u && uv_record() && !g_sqv.pc && !g_search_shut) {
        if (g_vf.on && g_vf.gone < 30u) g_sqv.soon = 0;
        else return g_sqv.soon < 10u ? 2000000u : VF_LOOK;
    }
    if (used) return VF_WATCH;
    if (g_search_shut) return 0u;   // search_mark.h: not one walk for the vectors in this start
    if (uv_record() && g_mvfg && g_gvwide_fg && !g_scan_only && !g_scan_done && !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) return g_vf.looks < VF_LOOKS ? VF_LOOK : VF_WATCH;   // uv_take
    if (g_fv_trial >= 0) return 700000u;
    if (g_fv_again || g_zv.trial) return 1000000u;   // a trial of the search is on
    if (V.ok && V.wide && !V.pinned && V.d.num == 7u && g_mvfg && !g_scan_only && !g_scan_done) {   // known by an address: has it a name?
        if (g_vf.soon_a != V.addr) { g_vf.soon_a = V.addr; g_vf.soon = 0; }
        if (g_vf.soon < VF_SOON) return g_vf.soon ? 1000000u : 200000u;
    }
    if (V.ok && V.wide && !V.d.depth && V.d.num == 7u && __atomic_load_n(&V.id, __ATOMIC_ACQUIRE) && g_mvfg && !g_scan_only && !g_scan_done) {   // proven, but at one address: does it stay there?
        const uint32_t g = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
        if (g != g_fv_gen) { g_fv_gen = g; g_fv_after = FV_AFTER; }
        if (g_fv_after) return 5000000u;
    }
    if (g_vf.looks >= VF_LOOKS) return 0u;
    if (VF_SAY) return VF_LOOK;
    return g_mvfg && g_mvsearch && g_gvwide_fg && !g_scan_only && !g_scan_done && !(g_mvw_gaveup && !g_mvw_retry_pend) && !g_none_wait && g_gvc_game_n && !__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) &&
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
