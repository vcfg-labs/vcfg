// gvprobe.h - every candidate for the motion vectors measured at once (part of gv.c, inside gv_wide; flag file /data/bb_probe/vec_probe:
// 0 = off, 1 = measure and log, 2 or no file = measure and order; read at the start of a game).
//
// The search tries one target with one decode at a time, and a wrong one in front of the right one costs 15 to 30 s of motion (CUSA10213: three of them). While
// nothing is trusted and the canvas has a target in the check, one dispatch behind that check (vecp8, canvas_live.h) reads up to eight candidates every few
// frames, in the 64 check cells, at the place the own flow of the cell came from. The io thread keeps the last frames of motion, and gvfit says of each
// target in turn what its values have to do with the motion.
//   names    the line through them is a known decode, by gvfit_backs 2 (R2 0.9 on both axes, 150 points ..), twice in a row on new frames: that target is
//            next in the canvas check, and with that decode.
//   nothing  they move, the picture moves on both axes, and one does not explain 5 % of the other, twice in a row: behind the others.
//   no word  everything else: a camera that stands, a pan along one axis (the other one is not known, so neither proof nor refusal), a target that is one value
//            nearly everywhere (not written now, or only where objects move), too few frames.
// It only orders. The canvas check and the rules of trust are what they were, a target is put in front once, and nothing is banned for what the probe says.
//
// What may be read: a target the lists of this very frame draw into, with its format, number type and pitch and at least its rows, and that nothing else is
// drawn over by the end of the frame (pm4_names_t; velfind.h has the lists). On top of that what holds for the target in the check: gvw_target_ok_ext, the
// whole range readable for the GPU (mem_ok_canvas, asked anew every time). One that fails any of it is left out of that frame, its bit in the mask is 0 and
// the shader's group for it ends before it touches the descriptor. A target with the word nothing, or one that has had its
// turn in front, is not looked for any more: the walk over the lists is short without it. What a dispatch of the game writes there is not seen: garbage for the fit, memory all the same.
#pragma once
#define VP_N      8u
#define VP_FR     16u     // frames of motion kept
#define VP_CELLS  64u
#define VP_FRESH  4u      // a target is judged again after so many new ones
#define VP_PTS    192u    // points of one judgement, spread evenly over what the ring has: its time grows with them. Two judgements a frame that is read, at most
#define VP_NONE_FR 12u    // "nothing" needs so many, GVF_NONE_PTS points, and a flow that spreads VP_SPREAD px on both axes
#define VP_SPREAD 2.0f
#define VP_STATE  90u     // frames of motion between two state lines
typedef struct {
    uint64_t name; pm4_desc_t d, cb; uint32_t w, h;    // name 0: free. d: as the canvas reads it, cb: as the game draws it
    uint32_t since, fresh, frames, reads;              // the list it came with; new frames since the last judgement; frames of motion; frames it was read in
    int said, now, run;                                // the word that counts, the last one, how often in a row: 0 none, 1 names, 2 nothing
    int spent, asked; gvw_dec_t dec;                   // it has been put in front; it is among the keys; the decode it names
    uint32_t pts, one, nan; float a[2], b[2], r2[2], sd[2];   // the last judgement
} vp_slot_t;
typedef struct { uint32_t set, mask; uint64_t ok; float f[VP_CELLS][2]; uint32_t raw[VP_N][VP_CELLS]; } vp_frame_t;
typedef struct {
    float f[VP_FR][VP_CELLS][2]; uint64_t ok[VP_FR]; uint32_t mask[VP_FR], raw[VP_FR][VP_N][VP_CELLS];   // ring of frames with motion
    gvfit_t fit;
} vp_ring_t;
static vp_ring_t *g_vpr = NULL; static uint32_t g_vpr_votes;   // 75 KB in the memory of the camera vote (camcb.h), which rests on a title whose vectors are searched. io thread
static struct {
    int mode;                                          // vec_probe
    volatile uint32_t on, set, lock;                   // measuring now; the list of targets, counted; of s[].name / d / w / h
    vp_slot_t s[VP_N];
    uint64_t first;                                    // the target that is next in the check, 0 = none
    vp_frame_t box; volatile uint32_t full; uint32_t busy;
    uint32_t head, turn, due, still, moving, said_at;       // frames without motion, with it
    uint32_t cmp, same;                                // cells of the target in the check, and those where the canvas read the same bits
} g_vp;
// velfind.h: takes the keys of list `set`; the addresses of the frame that is being shown, 0 = nothing known of it. NULL: nothing is read
static void (*g_vp_keys)(const pm4_name_t *k, uint32_t set) = NULL;
static uint32_t (*g_vp_named)(uint64_t at[VP_N], uint32_t *set) = NULL;

static float vp_half(uint32_t h)
{
    const uint32_t s = (h & 0x8000u) << 16, e = (h >> 10) & 31u, m = h & 1023u;
    uint32_t u; float f;
    if (e == 31u) u = s | 0x7F800000u | m << 13;
    else if (e) u = s | (e + 112u) << 23 | m << 13;
    else { f = (float)m * (1.f / 16777216.f); return s ? -f : f; }
    memcpy(&f, &u, 4);
    return f;
}
// one of the two 16 bit values as image_load gives it through the T# of the canvas (UINT / SINT are read as UNORM / SNORM there)
static float vp_value(uint32_t v, uint32_t num)
{
    if (num == 7u) return vp_half(v);
    if (num == 1u || num == 5u) { const int i = (int16_t)(uint16_t)v; return i < -32767 ? -1.f : (float)i * (1.f / 32767.f); }
    return (float)v * (1.f / 65535.f);
}
static int vp_finite(float x) { uint32_t u; memcpy(&u, &x, 4); return (u & 0x7F800000u) != 0x7F800000u; }
static int vp_active(void)   // gv_mvfg_trusted belongs to the canvas thread: V.id is what it leaves behind
{
    return g_vp.mode && g_vp_keys && g_gvwide_fg && g_mvsearch && !g_scan_only && !g_scan_done && !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE) &&
           !__atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE) && !__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE);
}
static vp_slot_t *vp_of(uint64_t base)
{
    for (uint32_t k = 0; base && k < VP_N; k++) if (g_vp.s[k].name == base) return &g_vp.s[k];
    return NULL;
}
static int vp_behind(uint64_t base)
{
    const vp_slot_t *s = g_vp.mode == 2 && g_vp.on ? vp_of(base) : NULL;
    return s && s->said == 2;
}
// the candidate the probe wants in the check next, -1 = none, or it cannot be. Its writer is known: this very frame's lists have it
static int vp_first(uint64_t now, uint32_t sw, uint32_t sh)
{
    if (!g_vp.first || !g_vp.on) return -1;
    for (int k = 0; k < g_mvc_n; k++) {
        const mv_cand_t *c = &g_mvc[k];
        if (c->base != g_vp.first) continue;
        const int r = g_gvwide_ext ? gvw_eligible_ext(c->d.depth, c->d.fmt, c->d.num, c->w, c->h, c->flags, c->score, sw, sh, (int)c->taa)
                                   : gvw_eligible(c->d.depth, c->d.fmt, c->d.num, c->w, c->h, c->flags, c->score, sw, sh);
        return r == GVW_OK && c->fdraws >= GVW_GAME_DRAWS && !mvw_dead(c->base) && !mvw_banned(c->base, now) ? k : -1;
    }
    return -1;
}
static void vp_failed(uint64_t base) { if (g_vp.first == base) g_vp.first = 0; }   // the canvas check has failed its decode: the usual order again
static void vp_clear(void)   // a search begins, or is over
{
    while (__atomic_exchange_n(&g_vp.lock, 1u, __ATOMIC_ACQUIRE)) {}
    memset(g_vp.s, 0, sizeof(g_vp.s));
    g_vp.set++;
    __atomic_store_n(&g_vp.lock, 0u, __ATOMIC_RELEASE);
    if (g_vpr) memset(g_vpr->mask, 0, sizeof(g_vpr->mask));
    g_vp.first = 0; g_vp.head = g_vp.turn = g_vp.due = g_vp.still = g_vp.moving = g_vp.said_at = g_vp.cmp = g_vp.same = 0;
}
// The targets are the candidates of the scans. One that stays keeps its place and what is known of it
static int vp_wanted(const vp_slot_t *s) { return s->said != 2 && !s->spent; }   // more of it would tell something
static void vp_sync(uint32_t sw, uint32_t sh)
{
    uint32_t keep = 0, fresh = 0, add[MV_NC], nadd = 0;
    for (int i = 0; i < g_mvc_n; i++) {
        const mv_cand_t *c = &g_mvc[i];
        // 2_10_10_10: its pixel shader has told already what it is
        if (c->d.depth || (c->d.fmt != 5u && c->d.fmt != 11u && c->d.fmt != 12u) || c->fdraws < GVW_GAME_DRAWS || mvw_dead(c->base) ||
            !gvw_target_ok_ext(0, c->cap.fmt, c->cap.num, c->w, c->h, c->cap.pitch, c->cap.alloc_h, sw, sh)) continue;
        uint32_t k = 0;
        for (; k < VP_N; k++) {
            const vp_slot_t *s = &g_vp.s[k];
            if (s->name == c->base && s->w == c->w && s->h == c->h && s->d.fmt == c->cap.fmt && s->d.num == c->cap.num && s->d.pitch == c->cap.pitch && s->d.tile == c->cap.tile &&
                s->d.alloc_h == c->cap.alloc_h && s->cb.pitch == c->d.pitch) break;
        }
        if (k < VP_N) keep |= 1u << k; else add[nadd++] = (uint32_t)i;
    }
    for (uint32_t k = 0; k < VP_N; k++) {
        const vp_slot_t *s = &g_vp.s[k];
        if (s->name) fresh |= !(keep >> k & 1u) || s->asked != vp_wanted(s);
    }
    if (!nadd && !fresh) return;
    pm4_name_t key[VP_N]; memset(key, 0, sizeof(key));
    while (__atomic_exchange_n(&g_vp.lock, 1u, __ATOMIC_ACQUIRE)) {}
    for (uint32_t k = 0; k < VP_N; k++) if (!(keep >> k & 1u)) memset(&g_vp.s[k], 0, sizeof(g_vp.s[0]));
    for (uint32_t i = 0; i < VP_FR; i++) g_vpr->mask[i] &= keep;
    const uint32_t set = ++g_vp.set;
    for (uint32_t j = 0, k = 0; j < nadd; j++) {
        const mv_cand_t *c = &g_mvc[add[j]];
        while (k < VP_N && g_vp.s[k].name) k++;
        if (k == VP_N) break;
        vp_slot_t *s = &g_vp.s[k];
        s->name = c->base; s->d = c->cap; s->cb = c->d; s->w = c->w; s->h = c->h; s->since = set;
    }
    for (uint32_t k = 0; k < VP_N; k++) {
        vp_slot_t *s = &g_vp.s[k];
        if (!s->name || !(s->asked = vp_wanted(s))) continue;
        key[k].base = uv_is(s->name) ? 0u : s->name; key[k].slot = uv_is(s->name) ? (uint32_t)(s->name >> 8) & 15u : 0u;
        key[k].fmt = s->cb.fmt; key[k].num = s->cb.num; key[k].pitch = s->cb.pitch;
        key[k].rows = (s->d.pitch * s->d.alloc_h + s->cb.pitch - 1u) / s->cb.pitch;   // all that is read lies in what the game draws into
    }
    __atomic_store_n(&g_vp.lock, 0u, __ATOMIC_RELEASE);
    g_vp_keys(key, set);
}
static uint32_t vp_bits(uint64_t m) { return (uint32_t)__builtin_popcountll(m); }
// io thread: the frame in the box goes into the ring if the picture moves in it
static void vp_take(void)
{
    const vp_frame_t *b = &g_vp.box;
    const uint32_t i = g_vp.head % VP_FR;
    // cells that are left out: no motion, or the own flow does not explain them (gvfit_usable)
    if (vp_bits(b->ok) < 8u) { g_vp.still++; return; }
    g_vp.moving++;
    uint32_t mask = 0;
    for (uint32_t k = 0; k < VP_N; k++) if (b->mask >> k & 1u && g_vp.s[k].name && b->set - g_vp.s[k].since < 0x80000000u) mask |= 1u << k;
    g_vp.due = 2u;
    memcpy(g_vpr->f[i], b->f, sizeof(b->f)); memcpy(g_vpr->raw[i], b->raw, sizeof(b->raw));
    g_vpr->ok[i] = b->ok; g_vpr->mask[i] = mask;
    g_vp.head++;
    for (uint32_t k = 0; k < VP_N; k++) if (mask >> k & 1u) { g_vp.s[k].fresh++; g_vp.s[k].frames++; }
}
static const char *const g_vp_word[3] = { "no word", "names", "nothing" };
static void vp_say(uint32_t k, const char *what)
{
    const vp_slot_t *s = &g_vp.s[k];
    lg("VPROBE %u %010llx %s %s %ux%u: %s | %s%s%s | x = %.5g raw %+.4g R2 %.3f sd %.1f | y = %.5g raw %+.4g R2 %.3f sd %.1f | %u points of %u frames with motion (%u read), "
       "one value in %u %%, no number %u\n", k, (unsigned long long)s->name, VEL_FMT(s->d.fmt), pm4_num_name(s->d.num), s->w, s->h, what, g_vp_word[s->said],
       s->said == 1 ? " " : "", s->said == 1 ? s->dec.name : "", (double)s->a[0], (double)s->b[0], (double)s->r2[0], (double)s->sd[0], (double)s->a[1], (double)s->b[1],
       (double)s->r2[1], (double)s->sd[1], s->pts, s->frames, s->reads, s->one, s->nan);
}
// io thread: one target, all of its points in the ring. 1 = its word has changed
static int vp_judge(uint32_t k)
{
    vp_slot_t *s = &g_vp.s[k];
    gvfit_t *f = &g_vpr->fit;
    const gvf_points_t p = gvfit_points();
    uint32_t n = 0, all = 0, acc = 0, fr = 0, major = 0, vote = 0, bad = 0;
    s->fresh = 0;
    for (uint32_t i = 0; i < VP_FR; i++) if (g_vpr->mask[i] >> k & 1u) all += vp_bits(g_vpr->ok[i]);
    for (uint32_t i = 0; i < VP_FR; i++) {
        if (!(g_vpr->mask[i] >> k & 1u)) continue;
        fr++;
        for (uint64_t m = g_vpr->ok[i]; m; m &= m - 1u) {
            const uint32_t j = (uint32_t)__builtin_ctzll(m), v = g_vpr->raw[i][k][j], num = s->d.fmt == 11u ? 7u : s->d.num;
            const float x = vp_value(v & 0xFFFFu, num), y = vp_value(v >> 16, num);
            if (!vp_finite(x) || !vp_finite(y)) { bad++; continue; }
            if (!vote) { major = v; vote = 1u; } else if (v == major) vote++; else vote--;
            if ((acc += VP_PTS) < all) continue;
            if (all > VP_PTS) acc -= all;
            p.x[n] = x; p.y[n] = y; p.fx[n] = g_vpr->f[i][j][0]; p.fy[n] = g_vpr->f[i][j][1]; n++;
        }
    }
    uint32_t one = 0;
    for (uint32_t i = 0; i < VP_FR; i++) if (g_vpr->mask[i] >> k & 1u) for (uint64_t m = g_vpr->ok[i]; m; m &= m - 1u) one += g_vpr->raw[i][k][__builtin_ctzll(m)] == major;
    // UINT keeps its own decodes: that is the list the canvas walks for it
    if (g_gvwide_ext) gvfit_init_sz(f, s->d.fmt, s->d.num == 5u ? 1u : s->d.num, s->w, s->h, g_dw, g_dh);
    else gvfit_init(f, s->d.num == 5u ? 1u : s->d.num, g_dw, g_dh);
    const int d = gvfit_judge(f, n, fr);
    int word = 0;
    if (one * 2u >= all) word = 0;
    else if (d >= 0 && d < f->nh && gvfit_backs(f, &f->h[d]) == 2) word = 1;
    else if (fr >= VP_NONE_FR && all - bad >= GVF_NONE_PTS && f->r2[0] < GVF_NONE_R2 && f->r2[1] < GVF_NONE_R2 && f->sd[0] >= VP_SPREAD && f->sd[1] >= VP_SPREAD &&
             f->nin[0] * 2u >= n && f->nin[1] * 2u >= n) {
        float mx = 0.f, my = 0.f;   // .. in the decode that makes the most of them: values as good as constant say nothing
        for (int i = 0; i < f->nh; i++) {
            const float ax = f->h[i].ax < 0.f ? -f->h[i].ax : f->h[i].ax, ay = f->h[i].ay < 0.f ? -f->h[i].ay : f->h[i].ay;
            if (ax > mx) mx = ax;
            if (ay > my) my = ay;
        }
        if (mx * f->rs[0] >= VP_SPREAD || my * f->rs[1] >= VP_SPREAD) word = 2;
    }
    const int same = word == s->now && (word != 1 || gvfit_same(&s->dec, &f->h[d]));
    s->run = same ? s->run + 1 : 1; s->now = word;
    if (word == 1) s->dec = f->h[d];
    s->pts = n; s->one = all ? one * 100u / all : 0u; s->nan = bad;
    for (int i = 0; i < 2; i++) { s->a[i] = f->a[i]; s->b[i] = f->b[i]; s->r2[i] = f->r2[i]; s->sd[i] = f->sd[i]; }
    // what a target has been called stays while there is nothing new to say: a slower camera is no word against a velocity, a pan along one axis none for a wrong one
    if (s->run < 2 || s->said == word || (!word && (s->said == 1 || !(f->sd[0] >= VP_SPREAD && f->sd[1] >= VP_SPREAD)))) return 0;
    s->said = word;
    return 1;
}
static void vp_drop(void)   // the target in the check makes room: its decode is kept, and nothing is held against it
{
    if (!V.ok) return;
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
}
static int vp_v_speaks(void)   // something speaks for the target in the check, or it has a trial of its own (gvcache): it is not disturbed
{
    if (!V.ok) return 0;
    if (!V.wide || V.seeded || V.pinned || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) return 1;
    return __atomic_load_n(&g_gvf_bk_gen, __ATOMIC_ACQUIRE) == __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE) && __atomic_load_n(&g_gvf_bk, __ATOMIC_ACQUIRE);
}
// the target of slot k goes to the canvas check now, with the decode its values name. Once
static void vp_put_first(uint32_t k, uint64_t now, uint32_t sw, uint32_t sh)
{
    vp_slot_t *s = &g_vp.s[k];
    if (V.ok && V.addr == s->name && gvfit_same(&V.dec, &s->dec)) return;   // it is there, with that decode
    if (g_vp.first || vp_v_speaks() || (g_mvw_gaveup && !g_mvw_retry_pend)) return;
    int j = gvf_ord_find(s->name);
    for (int i = 0; i < MVW_N && j < 0; i++) if (!g_gvf_ord[i].n) j = i;
    (void)mvw_unpause(s->name);
    g_vp.first = s->name;
    const int c = vp_first(now, sw, sh);
    s->spent = 1;
    if (c < 0 || j < 0 || g_gvf_ord[j].n >= GVF_JUMPS) {
        g_vp.first = 0;
        lg("VPROBE %u %010llx names '%s', but %s: the order stays\n", k, (unsigned long long)s->name, s->dec.name, c < 0 ? "the search does not take such a target" : "no decode can be put in front any more");
        return;
    }
    g_gvf_ord[j].base = s->name;
    g_gvf_ord[j].at[g_gvf_ord[j].n] = mvw_hyp(s->name);
    g_gvf_ord[j].dec[g_gvf_ord[j].n] = s->dec;
    g_gvf_ord[j].n++;
    lg("VPROBE FIRST %010llx '%s' (ax %.5g ay %.5g bx %.4g by %.4g, R2 %.3f / %.3f, %u points): to the canvas check now, in the place of %010llx\n", (unsigned long long)s->name, s->dec.name,
       (double)s->dec.ax, (double)s->dec.ay, (double)s->dec.bx, (double)s->dec.by, (double)s->r2[0], (double)s->r2[1], s->pts, V.ok ? (unsigned long long)V.addr : 0ull);
    gvw_note("VPROBE FIRST %010llx '%s' R2 %.2f/%.2f, %u points of %u frames\n", (unsigned long long)s->name, s->dec.name, (double)s->r2[0], (double)s->r2[1], s->pts, s->frames);
    if (g_mvw_gaveup) { g_mvw_gaveup = 0; g_mvw_lent = 1; }   // as uv_candidate: the others wait for their retry round
    vp_drop();
    mvfg_pick_wide(now);
}
static void vp_step_aside(uint64_t now)   // the values of the target in the check have nothing to do with the motion, and one of which that is not known waits
{
    if (!V.ok || !vp_behind(V.addr) || vp_v_speaks() || __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE) != V.good0) return;
    int other = 0;
    for (int k = 0; k < g_mvc_n && !other; k++) other = g_mvc[k].base != V.addr && !vp_behind(g_mvc[k].base) && !mvc_weak(&g_mvc[k]) && mvw_could(&g_mvc[k], now, 0);
    if (!other) return;
    lg("VPROBE BEHIND %010llx: its values have nothing to do with the motion, decode %d/%d is kept: the next candidate\n", (unsigned long long)V.addr, V.hyp + 1, V.nhyp);
    gvw_note("VPROBE BEHIND %010llx decode %d/%d kept\n", (unsigned long long)V.addr, V.hyp + 1, V.nhyp);
    vp_drop();
    mvfg_pick_wide(now);
}
// io thread, behind gvf_tick: at most one judgement a call
static void vp_tick(void)
{
    if (!g_vp.mode) return;
    const uint64_t now = sceKernelGetProcessTime();
    if (!vp_active()) {
        if (!g_vp.on) return;
        __atomic_store_n(&g_vp.on, 0u, __ATOMIC_RELEASE);
        for (uint32_t k = 0; k < VP_N; k++) if (g_vp.s[k].name && g_vp.s[k].frames) vp_say(k, "at the end");
        lg("VPROBE off: %s (%u frames with motion, %u without, %u dropped)\n", V.ok ? "a target is trusted" : "the search is over", g_vp.moving, g_vp.still, g_vp.busy);
        vp_clear();
        pm4_name_t none[VP_N]; memset(none, 0, sizeof(none));
        g_vp_keys(none, 0u);
        return;
    }
    uint32_t sw, sh;
    scene_size(&sw, &sh);
    if (!g_vp.on) {
        vp_clear();
        g_vpr_votes = ~0u;
        __atomic_store_n(&g_vp.on, 1u, __ATOMIC_RELEASE);
        lg("VPROBE on (vec_probe %d): the candidates are measured together until one is trusted%s\n", g_vp.mode, g_vp.mode == 2 ? "" : ", nothing is ordered by it");
    }
    uint32_t votes;
    g_vpr = cam_vote_memory(sizeof(*g_vpr), &votes);
    if (!g_vpr) return;
    if (votes != g_vpr_votes) { g_vpr_votes = votes; memset(g_vpr->mask, 0, sizeof(g_vpr->mask)); }   // a camera has been judged since: what was here is gone
    vp_sync(sw, sh);
    if (__atomic_load_n(&g_vp.full, __ATOMIC_ACQUIRE)) {
        vp_take();
        __atomic_store_n(&g_vp.full, 0u, __ATOMIC_RELEASE);
    }
    if (g_vp.first && !(V.ok && V.addr == g_vp.first) && vp_first(now, sw, sh) < 0) g_vp.first = 0;   // it has failed, or stepped aside
    for (uint32_t i = 0; i < VP_N && g_vp.due; i++) {
        const uint32_t k = (g_vp.turn + i) % VP_N;
        if (!g_vp.s[k].name || g_vp.s[k].fresh < VP_FRESH) continue;
        g_vp.turn = k + 1u; g_vp.due--;
        if (vp_judge(k)) vp_say(k, "its word changes");
        break;
    }
    if (g_vp.moving >= g_vp.said_at + VP_STATE) {
        g_vp.said_at = g_vp.moving;
        for (uint32_t k = 0; k < VP_N; k++) if (g_vp.s[k].name) vp_say(k, "state");
        lg("VPROBE state: %u frames with motion, %u without, %u dropped | the target in the check: the same bits as the canvas read in %u of %u cells\n", g_vp.moving, g_vp.still, g_vp.busy, g_vp.same, g_vp.cmp);
    }
    if (g_vp.mode != 2) return;
    for (uint32_t k = 0; k < VP_N; k++) if (g_vp.s[k].name && g_vp.s[k].said == 1 && g_vp.s[k].now == 1 && !g_vp.s[k].spent) { vp_put_first(k, now, sw, sh); break; }
    vp_step_aside(now);
}
// submit thread, the canvas builds a frame with a target in the check: T#s of the targets that may be read in this frame, all bits as they are (UINT; two 32 bit
// FLOATs as FLOAT, flag 1 for vecp8). Returns their mask
uint32_t gv_vprobe_targets(uint32_t t[8u * VP_N], uint32_t pack[VP_N], uint64_t addr[VP_N], uint32_t bytes[VP_N], uint32_t *set)
{
    uint64_t at[VP_N];
    uint32_t mask, sw, sh, out = 0, tries = 0;
    if (!__atomic_load_n(&g_vp.on, __ATOMIC_ACQUIRE) || !g_vp_named || !(mask = g_vp_named(at, set))) return 0;
    scene_size(&sw, &sh);
    while (__atomic_exchange_n(&g_vp.lock, 1u, __ATOMIC_ACQUIRE)) if (++tries > 100000u) return 0;
    if (g_vp.set != *set) mask = 0;   // another list since then
    for (uint32_t k = 0; k < VP_N; k++) {
        const vp_slot_t *s = &g_vp.s[k];
        pm4_desc_t d = s->d;
        if (!(mask >> k & 1u) || !s->name || !gvw_target_ok_ext(d.depth, d.fmt, d.num, s->w, s->h, d.pitch, d.alloc_h, sw, sh)) continue;
        const uint64_t size = (uint64_t)d.pitch * d.alloc_h * gvw_bpp_ext(d.fmt, d.num);
        if (!size || size > 0x4000000u || !mem_ok_canvas((uintptr_t)at[k], (size_t)size, PROT_GPU_READ)) continue;
        if (d.num == 4u || d.num == 5u) d.num -= 4u;
        if (!mk_t_target(t + 8u * k, at[k], &d, s->w, s->h)) continue;
        pack[k] = d.fmt == 11u;
        // 16_16 as 32 UINT, 16_16_16_16 as 32_32 UINT: a texel of the same size in the same place, and x is the first two channels
        if (!pack[k]) t[8u * k + 1u] = (t[8u * k + 1u] & ~(0x3FFu << 20)) | (d.fmt == 12u ? 11u : 4u) << 20 | 4u << 26;
        addr[k] = at[k]; bytes[k] = (uint32_t)size;
        out |= 1u << k;
    }
    __atomic_store_n(&g_vp.lock, 0u, __ATOMIC_RELEASE);
    return out;
}
// submit thread, FG paused by the budget governor (canvas_live.h, STUDY): 1 = a target is in the check and nothing is trusted, so a frame that measures tells
// something; 2 = the one in the check has been trusted, *name says which; 0 neither
int gv_vprobe_study(uint64_t *name)
{
    if (g_vp.mode != 2 || !__atomic_load_n(&V.ok, __ATOMIC_ACQUIRE) || !V.wide) return 0;
    *name = V.addr;
    return __atomic_load_n(&V.id, __ATOMIC_ACQUIRE) ? 2 : __atomic_load_n(&g_vp.on, __ATOMIC_ACQUIRE) != 0u;
}
// canvas thread (canvas_harvest): what vecp8 has read, and the gmv_stats of that frame
void gv_vprobe_frame(const float *st, const uint32_t *raw, uint32_t mask, uint32_t set)
{
    if (!__atomic_load_n(&g_vp.on, __ATOMIC_ACQUIRE) || !mask) return;
    if (__atomic_load_n(&g_vp.full, __ATOMIC_ACQUIRE)) { g_vp.busy++; return; }
    vp_frame_t *b = &g_vp.box;
    b->set = set; b->mask = mask; b->ok = 0;
    for (uint32_t j = 0; j < VP_CELLS; j++) {   // gvfit_usable, but for the values of the target
        const float e0 = st[4u * j + 1u], eo = st[GVF_B2 + 4u * j], x = st[GVF_B1 + 4u * j], y = st[GVF_B1 + 4u * j + 1u];
        b->f[j][0] = x; b->f[j][1] = y;
        if (vp_finite(e0) && vp_finite(eo) && x >= -160.f && x <= 160.f && y >= -160.f && y <= 160.f && e0 >= .02f && eo <= .5f * e0) b->ok |= 1ull << j;
    }
    for (uint32_t k = 0; k < VP_N; k++) if (mask >> k & 1u) memcpy(b->raw[k], raw + VP_CELLS * k, sizeof(b->raw[k])); else memset(b->raw[k], 0, sizeof(b->raw[k]));
    uint32_t tries = 0;
    while (__atomic_exchange_n(&g_vp.lock, 1u, __ATOMIC_ACQUIRE)) if (++tries > 100000u) return;
    for (uint32_t k = 0; k < VP_N && g_vp.set == set; k++) {
        vp_slot_t *s = &g_vp.s[k];
        if (!(mask >> k & 1u)) continue;
        s->reads++;
        if (!V.ok || V.addr != s->name) continue;   // both have read it: the same bits?
        for (uint32_t j = 0; j < VP_CELLS; j++) {
            const float x = vp_value(b->raw[k][j] & 0xFFFFu, s->d.fmt == 11u ? 7u : s->d.num), y = vp_value(b->raw[k][j] >> 16, s->d.fmt == 11u ? 7u : s->d.num);
            const float ex = x - st[GVF_B1 + 4u * j + 2u], ey = y - st[GVF_B1 + 4u * j + 3u];
            g_vp.cmp++; g_vp.same += ex > -2e-5f && ex < 2e-5f && ey > -2e-5f && ey < 2e-5f;
        }
    }
    __atomic_store_n(&g_vp.lock, 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_vp.full, 1u, __ATOMIC_RELEASE);
}
