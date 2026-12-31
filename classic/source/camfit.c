// camfit.c - see camfit.h. No libm: own fabs / finite (as gvfit.c); the line fit is gvfit_line.
#include "camfit.h"
#include "gvfit.h"
#include <stdio.h>
#include <string.h>

#define CF_Q   64.0f       // fixed point of the ring (1/64 display px)
#define CF_QMAX 500.0f     // |value| kept in the ring (a wrong matrix may predict more: clamped, still a point)
#define CF_NP  (CAMFIT_FR * CAMFIT_CELLS)

static float cf_fabs(float x) { return x < 0.0f ? -x : x; }
static int cf_finite(float x) { uint32_t u; memcpy(&u, &x, 4); return (u & 0x7F800000u) != 0x7F800000u; }
static float cf_nan(void) { uint32_t u = 0x7FC00000u; float x; memcpy(&x, &u, 4); return x; }

void camfit_reset(camfit_t *f) { memset(f, 0, sizeof(*f)); }

// gmv.py gmv_resolve: the 64 sample cells are the quarter cells (4 x 4 display px) x = 7 + 59 sx, y = 5 + 33 sy,
// j = 8 sy + sx
void camfit_cell_px(uint32_t j, float *x, float *y)
{
    *x = (float)(4u * (7u + 59u * (j & 7u)) + 2u);
    *y = (float)(4u * (5u + 33u * ((j >> 3) & 7u)) + 2u);
}

void camfit_unpack_boff(float w, float boff[2])
{
    uint32_t u;
    memcpy(&u, &w, 4);
    boff[0] = (float)(int16_t)(uint16_t)(u & 0xFFFFu) / 16.0f;
    boff[1] = (float)(int16_t)(uint16_t)(u >> 16) / 16.0f;
}

// gmv.py q16: fptosi(clamp(v * 16, -32000, 32000)) & 0xFFFF (toward zero)
static uint32_t cf_q16(float v)
{
    float s = v * 16.0f;
    if (s > 32000.0f) s = 32000.0f;
    if (s < -32000.0f) s = -32000.0f;
    return (uint32_t)(int32_t)s & 0xFFFFu;
}

float camfit_pack_boff(const float boff[2])
{
    const uint32_t u = cf_q16(boff[0]) | cf_q16(boff[1]) << 16;
    float w;
    memcpy(&w, &u, 4);
    return w;
}

void camfit_bpoint(uint32_t j, const float boff[2], float *x, float *y)
{
    camfit_cell_px(j, x, y);
    *x += boff[0];
    *y += boff[1];
}

uint32_t camfit_own(const float *st, float own[CAMFIT_CELLS][2], float boff[CAMFIT_CELLS][2], float *z, uint64_t *mask)
{
    uint32_t n = 0;
    uint64_t m = 0;
    for (uint32_t j = 0; j < CAMFIT_CELLS; j++) {
        const float e0 = st[4u * j + 1u], eo = st[GVF_B2 + 4u * j];
        const float *p = st + GVF_B1 + 4u * j;
        camfit_unpack_boff(st[GVF_B2 + 4u * j + 3u], boff[j]);
        if (z) z[j] = cf_finite(p[2]) ? p[2] : cf_nan();
        own[j][0] = own[j][1] = cf_nan();
        if (!cf_finite(e0) || !cf_finite(eo) || !cf_finite(p[0]) || !cf_finite(p[1])) continue;
        if (cf_fabs(p[0]) > CAMFIT_FMAX || cf_fabs(p[1]) > CAMFIT_FMAX) continue;
        if (!(e0 >= .02f) || !(eo <= .5f * e0)) continue;
        own[j][0] = p[0]; own[j][1] = p[1];
        m |= 1ull << j; n++;
    }
    if (mask) *mask = m;
    return n;
}

float camfit_depth_at(const float *grid, uint32_t stride, int z_rev, uint32_t gw, uint32_t gh, float x, float y)
{
    if (!grid || !gw || !gh || !cf_finite(x) || !cf_finite(y)) return cf_nan();
    const float u = x * ((float)gw / 1920.0f), v = y * ((float)gh / 1080.0f);
    if (!(u >= 0.0f && u < (float)gw && v >= 0.0f && v < (float)gh)) return cf_nan();
    const float *d = grid + ((size_t)(uint32_t)v * gw + (uint32_t)u) * (stride ? stride : 1u);
    return stride >= 2u ? (z_rev ? d[1] : d[0]) : d[0];
}

int camfit_skip(const cam_vp_t *prev, const cam_vp_t *curr, int hom_status, uint32_t f_prev, uint32_t f_curr)
{
    if (!prev || !curr) return CAMFIT_SKIP_NAN;
    for (int i = 0; i < 16; i++)
        if (!cf_finite((float)prev->m_raw[i]) || !cf_finite((float)curr->m_raw[i])) return CAMFIT_SKIP_NAN;
    if (hom_status != CAM_HOM_OK) return CAMFIT_SKIP_HOM;
    const double dfx = prev->fx - curr->fx, dfy = prev->fy - curr->fy;
    if (prev->zmode != curr->zmode || prev->layout != curr->layout || prev->cam_rel != curr->cam_rel ||
        (dfx < 0 ? -dfx : dfx) > .01 * curr->fx || (dfy < 0 ? -dfy : dfy) > .01 * curr->fy)
        return CAMFIT_SKIP_TORN;
    if (f_curr != f_prev + 1u) return CAMFIT_SKIP_SERIAL;
    return CAMFIT_OK;
}

// Direction (one choice): reproject each cell from T to T-1 (cam_reproj_px, H = M_{T-1} * inv(M_T)) with the depth of
// frame T at the cell's B point (gmv_resolve's B point: cell centre + 4 fB). That is the own flow's own direction:
// B (frame T) -> A (frame T-1), the convention of gmv_stats and gvfit (current -> previous).
uint32_t camfit_predict(const cam_hom_t *hom, const float boff[CAMFIT_CELLS][2], uint64_t mask, const float z[CAMFIT_CELLS],
                        float pred[CAMFIT_CELLS][2], uint64_t *ok)
{
    uint32_t n = 0;
    uint64_t m = 0;
    for (uint32_t j = 0; j < CAMFIT_CELLS; j++) {
        pred[j][0] = pred[j][1] = cf_nan();
        if (!hom || hom->status != CAM_HOM_OK || !(mask >> j & 1u)) continue;
        const float zj = z[j];
        if (!cf_finite(zj) || zj <= 1e-6f || zj >= 0.999999f) continue;   // sky / clear plane, as cam_eval_grid
        float bx, by, vx = 0.0f, vy = 0.0f;
        camfit_bpoint(j, boff[j], &bx, &by);
        if (!(bx >= 0.0f && bx < 1920.0f && by >= 0.0f && by < 1080.0f)) continue;
        if (!cam_reproj_px(hom, (double)bx, (double)by, (double)zj, 1920u, 1080u, &vx, &vy)) continue;
        if (!cf_finite(vx) || !cf_finite(vy)) continue;
        pred[j][0] = vx; pred[j][1] = vy;
        m |= 1ull << j; n++;
    }
    if (ok) *ok = m;
    return n;
}

static float cf_kth(float *a, uint32_t n, uint32_t k)   // quickselect, in place
{
    int lo = 0, hi = (int)n - 1;
    while (lo < hi) {
        float p = a[(lo + hi) >> 1];
        int i = lo, j = hi;
        while (i <= j) {
            while (a[i] < p) i++;
            while (a[j] > p) j--;
            if (i <= j) { float t = a[i]; a[i] = a[j]; a[j] = t; i++; j--; }
        }
        if ((int)k <= j) hi = j; else if ((int)k >= i) lo = i; else return a[k];
    }
    return a[k];
}

static float cf_p[2][CF_NP], cf_o[2][CF_NP], cf_t[CF_NP];

static int16_t cf_q(float v)
{
    float s = v * CF_Q;
    if (s > CF_QMAX * CF_Q) s = CF_QMAX * CF_Q;
    if (s < -CF_QMAX * CF_Q) s = -CF_QMAX * CF_Q;
    return (int16_t)(s < 0.0f ? s - 0.5f : s + 0.5f);
}

// one axis: 1 good, -1 bad, 0 neither; *line = the identity line itself was proven on it
static int cf_axis(camfit_t *f, int ax, uint32_t n, int *line)
{
    const float *p = cf_p[ax], *o = cf_o[ax];
    *line = 0;
    for (uint32_t i = 0; i < n; i++) cf_t[i] = p[i];
    const float mp = cf_kth(cf_t, n, n / 2u);
    for (uint32_t i = 0; i < n; i++) cf_t[i] = cf_fabs(p[i] - mp);
    const float rs = 1.4826f * cf_kth(cf_t, n, n / 2u);
    for (uint32_t i = 0; i < n; i++) cf_t[i] = o[i] - p[i];
    const float off = cf_kth(cf_t, n, n / 2u);
    uint32_t nid = 0;   // points on the identity shifted by off
    for (uint32_t i = 0; i < n; i++) nid += cf_fabs(o[i] - p[i] - off) <= CAMFIT_PX_TOL;
    f->mp[ax] = mp; f->rs[ax] = rs; f->off[ax] = off;
    f->nin[ax] = gvfit_line(p, o, n, &f->a[ax], &f->b[ax], &f->r2[ax], &f->sd[ax], &f->mr[ax]);
    const int det = rs >= CAMFIT_MOVE;
    f->mov[ax] = det || cf_fabs(mp) >= CAMFIT_MOVE;
    const float need = CAMFIT_INL * (float)n;
    if (det) {
        const float a = f->a[ax], d = cf_fabs(a - 1.0f);
        const int clean = f->r2[ax] >= CAMFIT_R2 && (float)f->nin[ax] >= need;
        if (clean && d <= CAMFIT_SLOPE_TOL && cf_fabs((a - 1.0f) * f->mr[ax] + f->b[ax]) <= CAMFIT_PX_TOL) { *line = 1; return 1; }
        if ((clean && d > CAMFIT_SLOPE_BAD) || f->r2[ax] < CAMFIT_R2_NONE) return -1;
    }
    // a weak axis (the prediction spreads little): the identity itself, within the pixel tolerance
    const int ident = (float)nid >= need;
    if (ident && cf_fabs(off) <= CAMFIT_PX_TOL && rs < 10.0f * CAMFIT_PX_TOL) return 1;
    if (f->mov[ax] && ident && !det && cf_fabs(off) > CAMFIT_PX_TOL && cf_fabs(off) > CAMFIT_SLOPE_BAD * cf_fabs(mp)) return -1;
    return 0;
}

int camfit_add(camfit_t *f, const float pred[CAMFIT_CELLS][2], const float own[CAMFIT_CELLS][2], uint64_t ok)
{
    f->frames++; f->fresh = 0u;
    uint32_t k = 0, far = 0, fr = f->head % CAMFIT_FR;
    for (uint32_t j = 0; j < CAMFIT_CELLS; j++) {
        if (!(ok >> j & 1u)) continue;
        if (!cf_finite(pred[j][0]) || !cf_finite(pred[j][1]) || !cf_finite(own[j][0]) || !cf_finite(own[j][1])) continue;
        if (cf_fabs(pred[j][0]) > CAMFIT_PMAX || cf_fabs(pred[j][1]) > CAMFIT_PMAX) { far++; continue; }
        int16_t *q = f->pt[fr][k++];
        q[0] = cf_q(pred[j][0]); q[1] = cf_q(pred[j][1]); q[2] = cf_q(own[j][0]); q[3] = cf_q(own[j][1]);
    }
    if (k >= CAMFIT_MIN_CELLS) {
        f->n[fr] = (uint8_t)k;
        f->far[fr] = (uint8_t)far;
        f->head = (f->head + 1u) % CAMFIT_FR;
        if (f->stored < CAMFIT_FR) f->stored++;
        f->fresh = 1u;
    }
    uint32_t n = 0;
    f->nfar = 0;
    for (uint32_t s = 0; s < f->stored; s++) {
        const uint32_t r = (f->head + CAMFIT_FR - f->stored + s) % CAMFIT_FR;
        f->nfar += f->far[r];
        for (uint32_t j = 0; j < f->n[r]; j++) {
            const int16_t *q = f->pt[r][j];
            cf_p[0][n] = q[0] / CF_Q; cf_p[1][n] = q[1] / CF_Q; cf_o[0][n] = q[2] / CF_Q; cf_o[1][n] = q[3] / CF_Q; n++;
        }
    }
    f->npts = n;
    for (uint32_t i = 0; i < n; i++) cf_t[i] = cf_fabs(cf_o[0][i] - cf_p[0][i]) + cf_fabs(cf_o[1][i] - cf_p[1][i]);
    f->err = n ? cf_kth(cf_t, n, n / 2u) : 0.0f;
    f->verdict = CAMFIT_UNDECIDED;
    if (k < CAMFIT_MIN_CELLS) return CAMFIT_UNDECIDED;   // nothing new: the points of the ring have had their verdict (a still camera counted one of them ten times)
    if (n < CAMFIT_MIN_PTS || f->stored < CAMFIT_MIN_FR) {
        memset(f->a, 0, sizeof(f->a)); memset(f->r2, 0, sizeof(f->r2)); memset(f->nin, 0, sizeof(f->nin));
        f->mov[0] = f->mov[1] = 0;
        return f->verdict;
    }
    int lx, ly;
    const int vx = cf_axis(f, 0, n, &lx), vy = cf_axis(f, 1, n, &ly);
    if ((vx < 0 && f->mov[0]) || (vy < 0 && f->mov[1])) f->verdict = CAMFIT_REFUSED;
    else if (vx > 0 && vy > 0 && (lx || ly)) f->verdict = CAMFIT_PROVEN;
    return f->verdict;
}

int camfit_pick_lag(const camfit_t lag[CAMFIT_LAGS])
{
    for (uint32_t l = 0; l < CAMFIT_LAGS; l++) {
        if (lag[l].npts < CAMFIT_MIN_PTS) continue;
        uint32_t others = 0, under = 0;
        for (uint32_t k = 0; k < CAMFIT_LAGS; k++) {
            if (k == l || lag[k].npts < CAMFIT_CMP_PTS) continue;
            others++;
            under += lag[l].err < CAMFIT_LAG_RATIO * lag[k].err;
        }
        if (others && under == others) return (int)l;
    }
    return -1;
}

int camfit_lag_verdict(const camfit_t lag[CAMFIT_LAGS], int picked)
{
    if (picked >= 0 && picked < (int)CAMFIT_LAGS) return lag[picked].verdict;
    // none picked: the lags with CAMFIT_MIN_PTS points (comparable) and their verdicts
    uint32_t nc = 0, np = 0, nr = 0;
    for (uint32_t l = 0; l < CAMFIT_LAGS; l++) {
        if (lag[l].npts < CAMFIT_MIN_PTS) continue;
        nc++;
        np += lag[l].verdict == CAMFIT_PROVEN;
        nr += lag[l].verdict == CAMFIT_REFUSED;
    }
    // refused only when every lag has its points and refuses (a refusal is final for the candidate)
    if (nr == CAMFIT_LAGS) return CAMFIT_REFUSED;
    // proven when at least two comparable lags prove and none of them says otherwise: a steady motion predicts the
    // same flow at every lag, so the matrix is proven while the lag stays open; a lag without its points (its copies
    // missed or torn) does not hold the others back
    if (nc >= 2u && np == nc) return CAMFIT_PROVEN;
    // or when the lag that fits best proves, no other refuses, and the open ones are at least twice as far off: how far they are behind
    // depends on how evenly the camera moves (CUSA05571, session 342: slope 0.90 / 0.99, R2 1.00, error 3.7 against 14.3 and 16.6 px was
    // left open for a ratio just over CAMFIT_LAG_RATIO)
    if (nc >= 2u && np && !nr) {
        uint32_t best = CAMFIT_LAGS, near = 0;
        for (uint32_t l = 0; l < CAMFIT_LAGS; l++)
            if (lag[l].npts >= CAMFIT_MIN_PTS && (best == CAMFIT_LAGS || lag[l].err < lag[best].err)) best = l;
        for (uint32_t l = 0; l < CAMFIT_LAGS; l++)
            near += l != best && lag[l].npts >= CAMFIT_MIN_PTS && lag[l].verdict != CAMFIT_PROVEN && lag[l].err < 2.0f * lag[best].err;
        if (lag[best].verdict == CAMFIT_PROVEN && !near) return CAMFIT_PROVEN;
    }
    return CAMFIT_UNDECIDED;
}

void camfit_judge_reset(camfit_judge_t *jd)
{
    memset(jd, 0, sizeof(*jd));
    jd->picked = -1;
}

void camfit_judge_pair(camfit_judge_t *jd, uint32_t f_curr, uint32_t f_prev, int why, const cam_hom_t *hom,
                       const cam_vp_t *pv, const cam_vp_t *cv)
{
    camfit_pair_t *w = NULL;
    for (uint32_t i = 0; i < CAMFIT_PAIRS; i++) {
        camfit_pair_t *p = &jd->pr[i];
        if (p->used && p->f_curr == f_curr) return;   // both banks may copy the same frame: the first copy is kept
        if (!w || !p->used || (w->used && (int32_t)(p->f_curr - w->f_curr) < 0)) w = p;
    }
    memset(w, 0, sizeof(*w));
    w->used = 1; w->f_curr = f_curr; w->dprev = f_curr - f_prev; w->why = why;
    if (hom) w->hom = *hom;
    for (int i = 0; i < 16; i++) {
        w->vp[0][i] = pv ? (float)pv->m_raw[i] : cf_nan();
        w->vp[1][i] = cv ? (float)cv->m_raw[i] : cf_nan();
    }
    if (cv) { w->zmode = cv->zmode; w->layout = cv->layout; }
}

uint32_t camfit_points(const camfit_judge_t *jd)
{
    uint32_t n = 0;
    for (uint32_t l = 0; l < CAMFIT_LAGS; l++) if (jd->lag[l].npts > n) n = jd->lag[l].npts;
    return n;
}

static int cf_turned(const camfit_pair_t *p)   // a step well over the jitter; NaN says no
{
    float top = 0.f, d = 0.f;
    for (int i = 0; i < 16; i++) {
        const float a = p->vp[0][i], b = p->vp[1][i], m = a < 0.f ? -a : a, e = a > b ? a - b : b - a;
        if (!(m < 1e30f) || !(e < 1e30f)) return 0;
        if (m > top) top = m;
        if (e > d) d = e;
    }
    return d > .01f * top;
}

int camfit_judge_share(camfit_judge_t *to, const camfit_judge_t *from)
{
    if (camfit_points(from) < camfit_points(to) + CAMFIT_MIN_CELLS) return 0;
    for (uint32_t i = 0; i < CAMFIT_PAIRS; i++) {
        const camfit_pair_t *p = &to->pr[i];
        if (!p->used || p->why != CAMFIT_OK || !cf_turned(p)) continue;
        const camfit_pair_t *q = camfit_judge_pair_of(from, p->f_curr);
        if (!q || q->why != CAMFIT_OK || q->dprev != p->dprev || memcmp(q->vp, p->vp, sizeof(p->vp))) continue;
        *to = *from;
        return 1;
    }
    return 0;
}

uint32_t camfit_judge_newest(const camfit_judge_t *jd)
{
    uint32_t f = 0;
    int got = 0;
    for (uint32_t i = 0; i < CAMFIT_PAIRS; i++)
        if (jd->pr[i].used && (!got || (int32_t)(jd->pr[i].f_curr - f) > 0)) { f = jd->pr[i].f_curr; got = 1; }
    return f;
}

const camfit_pair_t *camfit_judge_pair_of(const camfit_judge_t *jd, uint32_t f)
{
    for (uint32_t i = 0; i < CAMFIT_PAIRS; i++)
        if (jd->pr[i].used && jd->pr[i].f_curr == f) return &jd->pr[i];
    return NULL;
}

int camfit_judge_own(camfit_judge_t *jd, const camfit_ownf_t *o, const float *zgrid, int zrev, uint32_t gw, uint32_t gh,
                     float zuse[CAMFIT_CELLS], int *why, uint32_t *lagmask)
{
    *lagmask = 0;
    *why = CAMFIT_SKIP_OWN;
    int got = 0;
    for (uint32_t i = 0; i < CAMFIT_PAIRS; i++) got |= jd->pr[i].used && (int32_t)(jd->pr[i].f_curr - o->frame) >= 0;
    if (!got) return -2;
    for (uint32_t j = 0; j < CAMFIT_CELLS; j++) {
        float bx, by;
        zuse[j] = cf_nan();
        if (!(o->mask >> j & 1u)) continue;
        if (o->has_z) { zuse[j] = o->z[j]; continue; }
        camfit_bpoint(j, o->boff[j], &bx, &by);
        zuse[j] = camfit_depth_at(zgrid, 2u, zrev, gw, gh, bx, by);
    }
    int seen = 0;
    for (uint32_t l = 0; l < CAMFIT_LAGS; l++) {
        const camfit_pair_t *p = camfit_judge_pair_of(jd, o->frame - l);
        if (!p) continue;
        if (p->why != CAMFIT_OK) {
            if (!seen || l == 1u) *why = p->why;   // the reason shown: lag 1's, else the first lag's
            seen = 1;
            continue;
        }
        float pred[CAMFIT_CELLS][2];
        uint64_t ok = 0;
        camfit_predict(&p->hom, o->boff, o->mask, zuse, pred, &ok);
        camfit_add(&jd->lag[l], pred, o->own, ok);
        *lagmask |= 1u << l;
    }
    if (!*lagmask) { jd->skips[*why < CAMFIT_SKIP_N ? *why : CAMFIT_SKIP_OWN]++; return -3; }
    *why = CAMFIT_OK;
    jd->judged++;
    jd->picked = camfit_pick_lag(jd->lag);
    jd->verdict = camfit_lag_verdict(jd->lag, jd->picked);
    return jd->verdict;
}

int camfit_trust(uint32_t good, uint32_t evals, uint32_t bad_total)
{
    return good >= CAMFIT_TRUST_GOOD && evals >= CAMFIT_TRUST_EVALS && !bad_total;
}

int camfit_counts(const camfit_judge_t *jd, int verdict, uint32_t *few)
{
    if (verdict) return 1;
    int told = 0, proves = 0;
    for (uint32_t l = 0; l < CAMFIT_LAGS; l++) {
        told |= jd->lag[l].npts >= CAMFIT_MIN_PTS && jd->lag[l].fresh;
        proves |= jd->lag[l].verdict == CAMFIT_PROVEN;
    }
    return (told && !proves) || ++*few % CAMFIT_FEW == 0u;
}

const char *camfit_verdict_name(int v)
{
    return v > 0 ? "proven" : (v < 0 ? "refused" : "undecided");
}

const char *camfit_skip_name(int why)
{
    static const char *const n[CAMFIT_SKIP_N] = { "ok", "nan", "homography", "torn", "serial", "no pair at the own flow's lags" };
    return why >= 0 && why < CAMFIT_SKIP_N ? n[why] : "?";
}

int camfit_raw_line(char *buf, size_t cap, uint32_t serial, const char *tag, const float *v, uint32_t n)
{
    if (!buf || cap < 32u || n > 16u) return 0;
    int k = snprintf(buf, cap, "CAMFIT raw %u %s", serial, tag);
    for (uint32_t i = 0; i < n && k > 0 && (size_t)k < cap; i++) {
        if (cf_finite(v[i])) k += snprintf(buf + k, cap - (size_t)k, " %.6g", (double)v[i]);
        else k += snprintf(buf + k, cap - (size_t)k, " nan");
    }
    return k > 0 && (size_t)k < cap;
}
