/* egomo.h - EGOMO: camera ego-motion from colour + Z32F depth without ViewProj search.
   /data/bb_probe/egomo (off by default = bit-for-bit identical to e76c369).
   Coarse 80x45 (3600 blocks) luma-SAD correspondences + robust RANSAC + Huber/Tukey IRLS
   3-DoF / 6-DoF pose solver + quarter-grid 480x270 3x3 SAD edge refinement (FlowRefine idea).
   Pure 7-bit ASCII, 0 libm calls, own code (MIT). */
#pragma once
#include <stdint.h>
#include <stddef.h>

#define EGO_BW 80u
#define EGO_BH 45u
#define EGO_N  (EGO_BW * EGO_BH)   /* 3600 blocks */
#define EGO_QW 480u
#define EGO_QH 270u
#define EGO_VEC_BYTES  (EGO_QW * EGO_QH * 4u)   /* 518,400 B (16_16 FLOAT) */
#define EGO_CAND_BYTES (EGO_QW * EGO_QH * 4u)   /* 518,400 B (16_16 FLOAT raw pose) */
#define EGO_SAMP_BYTES (EGO_N * 16u)            /* 57,600 B ({u, v, rho, w}) */

/* One 80x45 block sample written by egomo_bm (16 bytes, row-major iy * 80 + ix) */
typedef struct {
    float u;     /* B -> A horizontal motion in 1920x1080 display px */
    float v;     /* B -> A vertical motion in 1920x1080 display px */
    float rho;   /* positive depth factor: z for reversed Z, (1 - z) for standard Z */
    float w;     /* 1.0f if reliable static-world candidate, 0.0f if rejected */
} ego_samp_t;

/* Solved camera pose B -> A (64 bytes): P_A = R * d_B + t * rho, d_B = (xn/fx, yn/fy, 1) */
typedef struct {
    float R[9];      /* 3x3 rotation matrix, row-major */
    float t[3];      /* 3D translation scaled for raw rho */
    float fx, fy;    /* projection focal scale: fx = 1 / tan(hfov / 2), fy = fx * 16 / 9 */
    float inl;       /* inlier ratio in [0, 1] */
    uint32_t ok;     /* 1 = valid pose, 0 = insufficient evidence (emit 0 / NaN) */
} ego_pose_t;

/* ---- Self-contained math (0 libm symbols even at -O0 -fno-builtin) ---- */
static inline float ego_fabsf(float x) { return x < 0.0f ? -x : x; }
static inline double ego_fabsd(double x) { return x < 0.0 ? -x : x; }

static inline float ego_sqrtf(float x)
{
    if (!(x > 0.0f)) return 0.0f;
    union { float f; uint32_t u; } v = { x };
    v.u = 0x1fbd1df5u + (v.u >> 1);
    float r = v.f;
    r = 0.5f * (r + x / r);
    r = 0.5f * (r + x / r);
    r = 0.5f * (r + x / r);
    return r;
}

static inline double ego_sqrtd(double x)
{
    if (!(x > 0.0)) return 0.0;
    double r = (double)ego_sqrtf((float)x);
    if (!(r > 0.0)) r = x > 1.0 ? x : 1.0;
    r = 0.5 * (r + x / r);
    r = 0.5 * (r + x / r);
    return r;
}

static inline double ego_sind(double x)
{
    const double pi = 3.14159265358979323846, twopi = 6.28318530717958647692;
    while (x > pi) x -= twopi;
    while (x < -pi) x += twopi;
    double x2 = x * x, t = x, s = x;
    for (int i = 1; i <= 9; ++i) {
        t *= -x2 / (double)((2 * i) * (2 * i + 1));
        s += t;
    }
    return s;
}

static inline double ego_cosd(double x)
{
    return ego_sind(x + 1.57079632679489661923);
}

static inline double ego_tand_deg_half(float deg)
{
    double a = (double)deg * (3.14159265358979323846 / 360.0);
    double c = ego_cosd(a);
    return c > 1e-6 ? ego_sind(a) / c : 1.0;
}

static inline void ego_fx_fy_from_hfov(float hfov_deg, float *fx, float *fy)
{
    if (!(hfov_deg >= 35.0f && hfov_deg <= 135.0f)) hfov_deg = 75.0f;
    float f = (float)(1.0 / ego_tand_deg_half(hfov_deg));
    *fx = f;
    *fy = f * (1920.0f / 1080.0f);
}

static inline void ego_rodrigues(const double w[3], double R[9])
{
    double w0 = w[0], w1 = w[1], w2 = w[2];
    double th2 = w0 * w0 + w1 * w1 + w2 * w2;
    double sc, cc;
    if (th2 < 0.5) {
        sc = 1.0 - th2 * (0.16666666666666666 - th2 * (0.008333333333333333 - th2 * 0.0001984126984126984));
        cc = 0.5 - th2 * (0.041666666666666664 - th2 * (0.001388888888888889 - th2 * 0.0000248015873015873));
    } else {
        double th = ego_sqrtd(th2), inv = 1.0 / th;
        sc = ego_sind(th) * inv;
        cc = (1.0 - ego_cosd(th)) * (inv * inv);
    }
    double x00 = w0 * w0, x11 = w1 * w1, x22 = w2 * w2;
    double c01 = cc * w0 * w1, c02 = cc * w0 * w2, c12 = cc * w1 * w2;
    double s0 = sc * w0, s1 = sc * w1, s2 = sc * w2;
    R[0] = 1.0 - cc * (x11 + x22);
    R[1] = c01 - s2;
    R[2] = c02 + s1;
    R[3] = c01 + s2;
    R[4] = 1.0 - cc * (x00 + x22);
    R[5] = c12 - s0;
    R[6] = c02 - s1;
    R[7] = c12 + s0;
    R[8] = 1.0 - cc * (x00 + x11);
}

static inline void ego_log_so3(const double R[9], double w[3])
{
    double vx = R[7] - R[5], vy = R[2] - R[6], vz = R[3] - R[1];
    double s2 = vx * vx + vy * vy + vz * vz;
    double tr = (R[0] + R[4] + R[8] - 1.0) * 0.5;
    if (s2 < 1e-16) {
        w[0] = 0.5 * vx; w[1] = 0.5 * vy; w[2] = 0.5 * vz;
        return;
    }
    double s = 0.5 * ego_sqrtd(s2);
    if (s > 1.0) s = 1.0;
    double ang;
    if (tr >= 0.0) {
        double t = s / (1.0 + tr);
        double t2 = t * t, p = t, a = t;
        for (int i = 1; i <= 6; ++i) { p *= -t2; a += p / (double)(2 * i + 1); }
        ang = 2.0 * a;
    } else {
        double t = s / (1.0 - tr);
        double t2 = t * t, p = t, a = t;
        for (int i = 1; i <= 6; ++i) { p *= -t2; a += p / (double)(2 * i + 1); }
        ang = 3.14159265358979323846 - 2.0 * a;
    }
    double k = ang / (2.0 * s);
    w[0] = k * vx; w[1] = k * vy; w[2] = k * vz;
}

/* Known title family default horizontal FOV (degrees); 0 = unknown -> 75 deg + IO auto-calibration */
static inline float egomo_default_hfov(const char *title, int (*same_fn)(const char *, const char *))
{
    if (!title || !title[0]) return 75.0f;
    int c05571 = same_fn ? same_fn(title, "CUSA05571")
                         : (title[0] == 'C' && title[4] == '0' && title[5] == '5' && title[6] == '5' && title[7] == '7' && title[8] == '1');
    if (c05571) return 91.4929f;
    int c00207 = same_fn ? same_fn(title, "CUSA00207")
                         : (title[0] == 'C' && title[4] == '0' && title[5] == '0' && title[6] == '2' && title[7] == '0' && title[8] == '7');
    if (c00207) return 70.0060f;
    return 0.0f;
}

/* Parse /data/bb_probe/egomo:
   - NULL or empty / whitespace / comments only -> 0 (off)
   - "0" or "off" -> 0 (off)
   - "1" / "*" / "all" / "on" -> 1 (on for every title)
   - CUSAxxxxx tokens -> 1 if matching title (or regional family via same_fn)
   - optional "hfov=<deg>" token sets *hfov_out (35..135 deg) and *hfov_fixed = 1 */
static inline int egomo_flag_decide(const char *text, const char *title,
                                    int (*same_fn)(const char *, const char *),
                                    float *hfov_out, int *hfov_fixed)
{
    if (hfov_fixed) *hfov_fixed = 0;
    float def_fov = egomo_default_hfov(title, same_fn);
    if (hfov_out) *hfov_out = def_fov > 0.0f ? def_fov : 75.0f;
    if (hfov_fixed && def_fov > 0.0f) *hfov_fixed = 1;
    if (!text) return 0;

    int match = 0, global_on = 0;
    const char *p = text;
    while (*p) {
        while (*p == ' ' || *p == '\t' || *p == ',' || *p == ';' || *p == '\r' || *p == '\n') ++p;
        if (*p == '#') {
            while (*p && *p != '\n') ++p;
            continue;
        }
        if (!*p) break;
        const char *s = p;
        while (*p && *p != ' ' && *p != '\t' && *p != ',' && *p != ';' && *p != '\r' && *p != '\n' && *p != '#') ++p;
        size_t n = (size_t)(p - s);
        if (n >= 6u && (s[0] == 'h' || s[0] == 'H') && (s[1] == 'f' || s[1] == 'F') &&
            (s[2] == 'o' || s[2] == 'O') && (s[3] == 'v' || s[3] == 'V') && s[4] == '=') {
            double v = 0.0, frac = 0.1;
            int dot = 0, ok = 0;
            for (size_t i = 5u; i < n; ++i) {
                if (s[i] == '.' && !dot) { dot = 1; continue; }
                if (s[i] >= '0' && s[i] <= '9') {
                    ok = 1;
                    if (!dot) v = v * 10.0 + (double)(s[i] - '0');
                    else { v += (double)(s[i] - '0') * frac; frac *= 0.1; }
                } else { ok = 0; break; }
            }
            if (ok && v >= 35.0 && v <= 135.0) {
                if (hfov_out) *hfov_out = (float)v;
                if (hfov_fixed) *hfov_fixed = 1;
            }
            continue;
        }
        if ((n == 1u && s[0] == '0') ||
            (n == 3u && (s[0] | 32) == 'o' && (s[1] | 32) == 'f' && (s[2] | 32) == 'f'))
            return 0;
        if ((n == 1u && (s[0] == '1' || s[0] == '*')) ||
            (n == 2u && (s[0] | 32) == 'o' && (s[1] | 32) == 'n') ||
            (n == 3u && (s[0] | 32) == 'a' && (s[1] | 32) == 'l' && (s[2] | 32) == 'l')) {
            global_on = 1;
            continue;
        }
        if (n == 9u && s[0] == 'C' && s[1] == 'U' && s[2] == 'S' && s[3] == 'A' && title && title[0]) {
            char tok[10];
            for (size_t i = 0; i < 9u; ++i) tok[i] = s[i];
            tok[9] = 0;
            if (same_fn ? same_fn(tok, title) : (
                tok[4] == title[4] && tok[5] == title[5] && tok[6] == title[6] && tok[7] == title[7] && tok[8] == title[8]))
                match = 1;
        }
    }
    return global_on || match;
}

/* Linear solver for k x k SPD/general system (k <= 6) via partial pivoting */
static inline int ego_solve_lin(int k, double A[36], double b[6], double x[6])
{
    double M[6][7];
    for (int r = 0; r < k; ++r) {
        for (int c = 0; c < k; ++c) M[r][c] = A[r * k + c];
        M[r][k] = b[r];
    }
    for (int i = 0; i < k; ++i) {
        int piv = i;
        double best = ego_fabsd(M[i][i]);
        for (int r = i + 1; r < k; ++r) {
            double v = ego_fabsd(M[r][i]);
            if (v > best) { best = v; piv = r; }
        }
        if (!(best > 1e-14)) return 0;
        if (piv != i) {
            for (int c = i; c <= k; ++c) { double t = M[i][c]; M[i][c] = M[piv][c]; M[piv][c] = t; }
        }
        double inv = 1.0 / M[i][i];
        for (int r = i + 1; r < k; ++r) {
            double f = M[r][i] * inv;
            for (int c = i; c <= k; ++c) M[r][c] -= f * M[i][c];
        }
    }
    for (int i = k - 1; i >= 0; --i) {
        double s = M[i][k];
        for (int c = i + 1; c < k; ++c) s -= M[i][c] * x[c];
        x[i] = s / M[i][i];
    }
    return 1;
}

/* Quickselect k-th smallest in a[0..n-1] (in-place) */
static inline float ego_kth_f(float *a, int n, int k)
{
    if (n <= 0) return 0.0f;
    if (k < 0) k = 0;
    if (k >= n) k = n - 1;
    int l = 0, r = n - 1;
    while (l < r) {
        float piv = a[(l + r) >> 1];
        int i = l, j = r;
        while (i <= j) {
            while (a[i] < piv) ++i;
            while (a[j] > piv) --j;
            if (i <= j) { float t = a[i]; a[i] = a[j]; a[j] = t; ++i; --j; }
        }
        if (k <= j) r = j;
        else if (k >= i) l = i;
        else break;
    }
    return a[k];
}

typedef struct {
    float rx, ry, qx, qy, u, v, rho, mag;
} ego_pt_t;

static inline double ego_eval_pose(const ego_pt_t *pts, int n, const double R[9], const double t[3],
                                   double fx, double fy, double *inl_out, double *min_pz_p80, float rho_p80)
{
    double sx = fx * 960.0, sy = fy * 540.0;
    double r0 = R[0], r1 = R[1], r2 = R[2], r3 = R[3], r4 = R[4], r5 = R[5], r6 = R[6], r7 = R[7], r8 = R[8];
    double t0 = t[0], t1 = t[1], t2 = t[2];
    double sum = 0.0, min_pz = 1e9;
    int inl = 0;
    for (int i = 0; i < n; ++i) {
        double rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
        double rz = r6 * rx + r7 * ry + r8;
        double P2 = rz + rho * t2;
        if (min_pz_p80) {
            double rc = rho < (double)rho_p80 ? rho : (double)rho_p80;
            double pzc = rz + rc * t2;
            if (pzc < min_pz) min_pz = pzc;
        }
        if (!(P2 > 1e-3)) {
            sum += 1.0;
            continue;
        }
        double invz = 1.0 / P2;
        double P0 = r0 * rx + r1 * ry + r2 + rho * t0;
        double P1 = r3 * rx + r4 * ry + r5 + rho * t1;
        double du = (double)pts[i].u - (P0 * invz - rx) * sx;
        double dv = (double)pts[i].v + (P1 * invz - ry) * sy;
        double e2 = du * du + dv * dv;
        double tau = 1.5 + 0.03 * (double)pts[i].mag;
        double t2_tol = tau * tau;
        if (e2 < t2_tol) { ++inl; sum += e2 / t2_tol; }
        else sum += 1.0;
    }
    if (inl_out) *inl_out = (double)inl / (double)n;
    if (min_pz_p80) *min_pz_p80 = min_pz;
    return sum / (double)n;
}

static inline double ego_irls_refine_R(const ego_pt_t *pts, int n, float *scratch,
                                       double R[9], double t_io[3], int dof,
                                       double fx, double fy, float rho_p90, int iters,
                                       double *inl_out)
{
    int cols = (dof == 6) ? 6 : 3;
    double sx = fx * 960.0, sy = fy * 540.0;
    double lam_t = 0.02 * (double)rho_p90 * (double)rho_p90;
    double lam = 1e-3;
    float rn2_b[200], ru_b[200], rv_b[200], ux_b[200], uy_b[200], iz_b[200];
    if (n > 200) n = 200;

    for (int it = 0; it < iters; ++it) {
        double r0 = R[0], r1 = R[1], r2 = R[2], r3 = R[3], r4 = R[4], r5 = R[5], r6 = R[6], r7 = R[7], r8 = R[8];
        double t0 = t_io[0], t1 = t_io[1], t2 = t_io[2];
        int ninl = 0;
        for (int i = 0; i < n; ++i) {
            double rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
            double Rd2 = r6 * rx + r7 * ry + r8;
            double P2 = Rd2 + rho * t2;
            if (!(P2 > 1e-4)) { rn2_b[i] = -1.0f; continue; }
            double invz = 1.0 / P2;
            double ux = (r0 * rx + r1 * ry + r2 + rho * t0) * invz;
            double uy = (r3 * rx + r4 * ry + r5 + rho * t1) * invz;
            double ru = (double)pts[i].u - (ux - rx) * sx;
            double rv = (double)pts[i].v + (uy - ry) * sy;
            float rn2 = (float)(ru * ru + rv * rv);
            rn2_b[i] = rn2;
            ru_b[i] = (float)ru;
            rv_b[i] = (float)rv;
            ux_b[i] = (float)ux;
            uy_b[i] = (float)uy;
            iz_b[i] = (float)invz;
            float tol = 3.0f + 0.05f * pts[i].mag;
            if (rn2 < 4.0f * tol * tol) scratch[ninl++] = rn2;
        }
        double sig = (ninl >= 8) ? (1.4826 * (double)ego_sqrtf(ego_kth_f(scratch, ninl, ninl >> 1))) : 6.0;
        if (sig < 0.75) sig = 0.75;
        if (sig > 12.0) sig = 12.0;
        /* Adaptive 2-Huber schedule: use 2nd Huber step when basin is still wide (sig > 1.5 px),
           else enter redescending Tukey immediately so 15% moving foreground is zero-weighted across 3 Tukey steps! */
        int huber = (it == 0) || (it == 1 && sig > 1.5);
        double kh = 2.0 * sig, kh2 = kh * kh, ct = 4.685 * sig, ct2 = ct * ct, inv_ct2 = 1.0 / ct2;

        double H[36] = {0}, g[6] = {0}, wsum = 0.0, cost0 = 0.0;
        double c_ceil = huber ? (2.0 * kh2) : (ct2 * 0.16666666666666666);
        for (int i = 0; i < n; ++i) {
            float rn2f = rn2_b[i];
            if (rn2f < 0.0f) { cost0 += c_ceil; continue; }
            double rn2 = (double)rn2f, wt = 0.0;
            if (huber) {
                if (rn2 <= kh2) {
                    wt = 1.0;
                    cost0 += 0.5 * rn2;
                } else {
                    double r = (double)ego_sqrtf(rn2f);
                    wt = kh / (r + 1e-12);
                    cost0 += kh * (r - 0.5 * kh);
                }
            } else if (rn2 < ct2) {
                double q = 1.0 - rn2 * inv_ct2;
                wt = q * q;
                cost0 += (ct2 * 0.16666666666666666) * (1.0 - q * q * q);
            } else {
                cost0 += ct2 * 0.16666666666666666;
            }
            if (!(wt > 0.0)) continue;
            wsum += wt;

            double rx = pts[i].rx, ry = pts[i].ry;
            double Rd0 = r0 * rx + r1 * ry + r2;
            double Rd1 = r3 * rx + r4 * ry + r5;
            double Rd2 = r6 * rx + r7 * ry + r8;
            double invz = (double)iz_b[i], ux = (double)ux_b[i], uy = (double)uy_b[i];
            double ru = (double)ru_b[i], rv = (double)rv_b[i];
            double sxz = sx * invz, syz = sy * invz;
            double j00 = -sxz * ux * Rd1, j01 = sxz * (Rd2 + ux * Rd0), j02 = -sxz * Rd1;
            double j10 = syz * (Rd2 + uy * Rd1), j11 = -syz * uy * Rd0, j12 = -syz * Rd0;
            double wru = wt * ru, wrv = wt * rv;
            g[0] += j00 * wru + j10 * wrv;
            g[1] += j01 * wru + j11 * wrv;
            g[2] += j02 * wru + j12 * wrv;
            if (cols == 3) {
                H[0] += wt * (j00 * j00 + j10 * j10);
                H[1] += wt * (j00 * j01 + j10 * j11);
                H[2] += wt * (j00 * j02 + j10 * j12);
                H[4] += wt * (j01 * j01 + j11 * j11);
                H[5] += wt * (j01 * j02 + j11 * j12);
                H[8] += wt * (j02 * j02 + j12 * j12);
            } else {
                double rho = pts[i].rho;
                double j03 = sxz * rho, j05 = -j03 * ux;
                double j14 = -syz * rho, j15 = -j14 * uy;
                g[3] += j03 * wru;
                g[4] += j14 * wrv;
                g[5] += j05 * wru + j15 * wrv;
                H[0]  += wt * (j00 * j00 + j10 * j10);
                H[1]  += wt * (j00 * j01 + j10 * j11);
                H[2]  += wt * (j00 * j02 + j10 * j12);
                H[3]  += wt * (j00 * j03);
                H[4]  += wt * (j10 * j14);
                H[5]  += wt * (j00 * j05 + j10 * j15);
                H[7]  += wt * (j01 * j01 + j11 * j11);
                H[8]  += wt * (j01 * j02 + j11 * j12);
                H[9]  += wt * (j01 * j03);
                H[10] += wt * (j11 * j14);
                H[11] += wt * (j01 * j05 + j11 * j15);
                H[14] += wt * (j02 * j02 + j12 * j12);
                H[15] += wt * (j02 * j03);
                H[16] += wt * (j12 * j14);
                H[17] += wt * (j02 * j05 + j12 * j15);
                H[21] += wt * (j03 * j03);
                H[23] += wt * (j03 * j05);
                H[28] += wt * (j14 * j14);
                H[29] += wt * (j14 * j15);
                H[35] += wt * (j05 * j05 + j15 * j15);
            }
        }
        if (wsum < 5.0) break;
        for (int a = 0; a < cols; ++a)
            for (int b = 0; b < a; ++b) H[a * cols + b] = H[b * cols + a];
        if (cols == 6) {
            H[21] += lam_t; g[3] -= lam_t * t0; cost0 += 0.5 * lam_t * t0 * t0;
            H[28] += lam_t; g[4] -= lam_t * t1; cost0 += 0.5 * lam_t * t1 * t1;
            H[35] += lam_t; g[5] -= lam_t * t2; cost0 += 0.5 * lam_t * t2 * t2;
        }

        int accepted = 0;
        double step[6] = {0};
        for (int tr = 0; tr < 2; ++tr) {
            double Hd[36];
            int n2 = cols * cols;
            for (int idx = 0; idx < n2; ++idx) Hd[idx] = H[idx];
            for (int a = 0; a < cols; ++a) Hd[a * cols + a] += lam * Hd[a * cols + a] + 1e-6;
            if (!ego_solve_lin(cols, Hd, g, step)) { lam *= 8.0; continue; }
            double dR[9], Rnew[9], tn0 = t0, tn1 = t1, tn2 = t2;
            ego_rodrigues(step, dR);
            Rnew[0] = dR[0] * r0 + dR[1] * r3 + dR[2] * r6;
            Rnew[1] = dR[0] * r1 + dR[1] * r4 + dR[2] * r7;
            Rnew[2] = dR[0] * r2 + dR[1] * r5 + dR[2] * r8;
            Rnew[3] = dR[3] * r0 + dR[4] * r3 + dR[5] * r6;
            Rnew[4] = dR[3] * r1 + dR[4] * r4 + dR[5] * r7;
            Rnew[5] = dR[3] * r2 + dR[4] * r5 + dR[5] * r8;
            Rnew[6] = dR[6] * r0 + dR[7] * r3 + dR[8] * r6;
            Rnew[7] = dR[6] * r1 + dR[7] * r4 + dR[8] * r7;
            Rnew[8] = dR[6] * r2 + dR[7] * r5 + dR[8] * r8;
            if (cols == 6) { tn0 += step[3]; tn1 += step[4]; tn2 += step[5]; }
            double cost1 = (cols == 6) ? (0.5 * lam_t * (tn0 * tn0 + tn1 * tn1 + tn2 * tn2)) : 0.0;
            for (int i = 0; i < n; ++i) {
                double rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
                double P2 = Rnew[6] * rx + Rnew[7] * ry + Rnew[8] + rho * tn2;
                if (!(P2 > 1e-4)) { cost1 += c_ceil; continue; }
                double invz = 1.0 / P2;
                double P0 = Rnew[0] * rx + Rnew[1] * ry + Rnew[2] + rho * tn0;
                double P1 = Rnew[3] * rx + Rnew[4] * ry + Rnew[5] + rho * tn1;
                double ru0 = (double)pts[i].u - (P0 * invz - rx) * sx;
                double rv0 = (double)pts[i].v + (P1 * invz - ry) * sy;
                double rn2 = ru0 * ru0 + rv0 * rv0;
                if (huber) {
                    if (rn2 <= kh2) cost1 += 0.5 * rn2;
                    else cost1 += kh * ((double)ego_sqrtf((float)rn2) - 0.5 * kh);
                } else if (rn2 < ct2) {
                    double q = 1.0 - rn2 * inv_ct2;
                    cost1 += c_ceil * (1.0 - q * q * q);
                } else {
                    cost1 += c_ceil;
                }
            }
            if (cost1 <= cost0 + 1e-6) {
                for (int k = 0; k < 9; ++k) R[k] = Rnew[k];
                t_io[0] = tn0; t_io[1] = tn1; t_io[2] = tn2;
                lam = (lam * 0.3 > 1e-7) ? lam * 0.3 : 1e-7;
                accepted = 1;
                break;
            }
            lam *= 8.0;
        }
        if (!accepted) break;
        double max_w = ego_fabsd(step[0]);
        if (ego_fabsd(step[1]) > max_w) max_w = ego_fabsd(step[1]);
        if (ego_fabsd(step[2]) > max_w) max_w = ego_fabsd(step[2]);
        double max_t = 0.0;
        if (cols == 6) {
            double rp = (double)rho_p90;
            if (ego_fabsd(step[3]) * rp > max_t) max_t = ego_fabsd(step[3]) * rp;
            if (ego_fabsd(step[4]) * rp > max_t) max_t = ego_fabsd(step[4]) * rp;
            if (ego_fabsd(step[5]) * rp > max_t) max_t = ego_fabsd(step[5]) * rp;
        }
        if (max_w < 1e-6 && max_t < 1e-6) break;
    }
    return ego_eval_pose(pts, n, R, t_io, fx, fy, inl_out, NULL, 0.0f);
}

/* Closed-form exact 2-ray SO(3) orthonormal triad R = [q0, q1, q2] * [d0, d1, d2]^T (double precision, 0 iterations) */
static inline int ego_triad_2pt(const ego_pt_t *p0, const ego_pt_t *p1, double R[9])
{
    double d0x = p0->rx, d0y = p0->ry;
    double id0 = 1.0 / ego_sqrtd(d0x * d0x + d0y * d0y + 1.0);
    d0x *= id0; d0y *= id0; double d0z = id0;

    double b1x = p1->rx, b1y = p1->ry;
    double d2x = d0y - d0z * b1y;
    double d2y = d0z * b1x - d0x;
    double d2z = d0x * b1y - d0y * b1x;
    double n2d = d2x * d2x + d2y * d2y + d2z * d2z;
    if (!(n2d > 1e-4)) return 0;
    double id2 = 1.0 / ego_sqrtd(n2d);
    d2x *= id2; d2y *= id2; d2z *= id2;
    double d1x = d2y * d0z - d2z * d0y;
    double d1y = d2z * d0x - d2x * d0z;
    double d1z = d2x * d0y - d2y * d0x;

    double q0x = p0->qx, q0y = p0->qy;
    double iq0 = 1.0 / ego_sqrtd(q0x * q0x + q0y * q0y + 1.0);
    q0x *= iq0; q0y *= iq0; double q0z = iq0;

    double a1x = p1->qx, a1y = p1->qy;
    double q2x = q0y - q0z * a1y;
    double q2y = q0z * a1x - q0x;
    double q2z = q0x * a1y - q0y * a1x;
    double n2q = q2x * q2x + q2y * q2y + q2z * q2z;
    if (!(n2q > 1e-4)) return 0;
    double iq2 = 1.0 / ego_sqrtd(n2q);
    q2x *= iq2; q2y *= iq2; q2z *= iq2;
    double q1x = q2y * q0z - q2z * q0y;
    double q1y = q2z * q0x - q2x * q0z;
    double q1z = q2x * q0y - q2y * q0x;

    R[0] = q0x * d0x + q1x * d1x + q2x * d2x;
    R[1] = q0x * d0y + q1x * d1y + q2x * d2y;
    R[2] = q0x * d0z + q1x * d1z + q2x * d2z;
    R[3] = q0y * d0x + q1y * d1x + q2y * d2x;
    R[4] = q0y * d0y + q1y * d1y + q2y * d2y;
    R[5] = q0y * d0z + q1y * d1z + q2y * d2z;
    R[6] = q0z * d0x + q1z * d1x + q2z * d2x;
    R[7] = q0z * d0y + q1z * d1y + q2z * d2y;
    R[8] = q0z * d0z + q1z * d1z + q2z * d2z;
    double tr = R[0] + R[4] + R[8];
    return (R[8] > 0.72 && tr > 2.2);
}

/* CPU RANSAC + Huber/Tukey IRLS pose fit on up to 3600 coarse blocks (< 0.8 ms on PS4 Jaguar -O0).
   scratch_pts must hold EGO_N ego_pt_t items and scratch_f must hold EGO_N floats (caller-provided, 0 stack bloat). */
static inline int egomo_fit_pose_cpu(const ego_samp_t *samp, float fx, float fy,
                                     ego_pt_t *pts, float *scratch_f,
                                     ego_pose_t *out, double *score_out)
{
    out->R[0] = 1.0f; out->R[1] = 0.0f; out->R[2] = 0.0f;
    out->R[3] = 0.0f; out->R[4] = 1.0f; out->R[5] = 0.0f;
    out->R[6] = 0.0f; out->R[7] = 0.0f; out->R[8] = 1.0f;
    out->t[0] = out->t[1] = out->t[2] = 0.0f;
    out->fx = fx; out->fy = fy; out->inl = 0.0f; out->ok = 0u;
    if (score_out) *score_out = 1.0;
    if (!(fx > 0.1f && fy > 0.1f)) return 0;

    /* Single fast integer pass over 3600 blocks collects all valid block indices, then takes <= 200 evenly spaced points */
    uint16_t vidx[EGO_N];
    uint32_t n_val = 0u, n_mov = 0u;
    for (uint32_t idx = 0; idx < EGO_N; ++idx) {
        float w = samp[idx].w;
        if (w > 0.5f) {
            vidx[n_val++] = (uint16_t)idx;
            if (w > 1.02f) ++n_mov;
        }
    }
    if (n_val < 16u) return 0;
    int filter_mov = (n_mov >= 32u && (n_mov << 2) >= n_val);
    if (filter_mov) {
        uint32_t nw_v = 0u;
        for (uint32_t k = 0; k < n_val; ++k) {
            uint32_t idx = vidx[k];
            if (samp[idx].w > 1.006f) vidx[nw_v++] = (uint16_t)idx;
        }
        n_val = nw_v;
        if (n_val < 16u) return 0;
    }

    float inv_fx = 1.0f / fx, inv_fy = 1.0f / fy;
    uint32_t target_n = (n_val > 200u) ? 200u : n_val;
    int n = 0, npos = 0;
    for (uint32_t k = 0; k < target_n; ++k) {
        uint32_t idx = vidx[(k * n_val) / target_n];
        float u = samp[idx].u, v = samp[idx].v, r = samp[idx].rho;
        if (!(u > -600.0f && u < 600.0f && v > -600.0f && v < 600.0f && r >= 0.0f && r < 10.0f)) continue;
        uint32_t iy = idx / EGO_BW, ix = idx - iy * EGO_BW;
        float px = (float)ix * 24.0f + 12.0f;
        float py = (float)iy * 24.0f + 12.0f;
        float xn = px * (2.0f / 1920.0f) - 1.0f;
        float yn = 1.0f - py * (2.0f / 1080.0f);
        float xan = (px + u) * (2.0f / 1920.0f) - 1.0f;
        float yan = 1.0f - (py + v) * (2.0f / 1080.0f);
        pts[n].rx = xn * inv_fx;
        pts[n].ry = yn * inv_fy;
        pts[n].qx = xan * inv_fx;
        pts[n].qy = yan * inv_fy;
        pts[n].u = u;
        pts[n].v = v;
        pts[n].rho = r;
        pts[n].mag = ego_sqrtf(u * u + v * v);
        if (r > 1e-7f) scratch_f[npos++] = r;
        ++n;
    }
    if (n < 16) return 0;

    float rho_scale = (npos >= 8) ? ego_kth_f(scratch_f, npos, (npos * 3) >> 2) : 1.0f;
    if (rho_scale < 1e-6f) rho_scale = 1e-6f;
    float inv_rs = 1.0f / rho_scale;
    for (int i = 0; i < n; ++i) {
        pts[i].rho *= inv_rs;
        scratch_f[i] = pts[i].rho;
    }
    float rho_p80 = ego_kth_f(scratch_f, n, (n * 4) / 5);
    float rho_p90 = ego_kth_f(scratch_f, n, (n * 9) / 10);
    if (rho_p90 < 1e-4f) rho_p90 = 1e-4f;

    /* Precompute RANSAC inverse squared tolerance on the <= 64 scoring subset (0 sqrt/div inside RANSAC loops) */
    int stride = (n > 128) ? 3 : ((n > 64) ? 2 : 1);
    float itl2_s[200];
    int n_sc = 0;
    for (int i = 0; i < n; i += stride) {
        float tl = 2.5f + 0.08f * pts[i].mag;
        itl2_s[i] = 1.0f / (tl * tl);
        ++n_sc;
    }
    float inv_nsc = 1.0f / (float)(n_sc ? n_sc : 1);
    uint32_t rng = 0x9E3779B9u ^ (uint32_t)n;
    float sxf = fx * 960.0f, syf = fy * 540.0f;

    /* ---- 3-DoF RANSAC (64 closed-form 2-point SO(3) triad hypotheses + identity) ---- */
    double R3[9] = { 1, 0, 0, 0, 1, 0, 0, 0, 1 };
    float best3_sc = 1e9f;
    for (int h = 0; h <= 64; ++h) {
        double Rhd[9] = { 1, 0, 0, 0, 1, 0, 0, 0, 1 };
        if (h > 0) {
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            int i0 = (int)(rng % (uint32_t)n);
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            int i1 = (int)(rng % (uint32_t)(n - 1));
            if (i1 >= i0) ++i1;
            if (!ego_triad_2pt(&pts[i0], &pts[i1], Rhd)) continue;
        }
        float r0 = (float)Rhd[0], r1 = (float)Rhd[1], r2 = (float)Rhd[2];
        float r3 = (float)Rhd[3], r4 = (float)Rhd[4], r5 = (float)Rhd[5];
        float r6 = (float)Rhd[6], r7 = (float)Rhd[7], r8 = (float)Rhd[8];
        float sc = 0.0f;
        for (int i = 0; i < n; i += stride) {
            float rx = pts[i].rx, ry = pts[i].ry;
            float P2 = r6 * rx + r7 * ry + r8;
            if (!(P2 > 1e-3f)) { sc += 1.0f; continue; }
            float invz = 1.0f / P2;
            float du = pts[i].u - ((r0 * rx + r1 * ry + r2) * invz - rx) * sxf;
            float dv = pts[i].v + ((r3 * rx + r4 * ry + r5) * invz - ry) * syf;
            float q = (du * du + dv * dv) * itl2_s[i];
            sc += (q < 1.0f) ? q : 1.0f;
        }
        sc *= inv_nsc;
        if (sc < best3_sc) {
            best3_sc = sc;
            for (int c = 0; c < 9; ++c) R3[c] = Rhd[c];
        }
    }

    double t3z[3] = {0}, inl3 = 0.0;
    double sc3 = (best3_sc < 1e8f) ? ego_irls_refine_R(pts, n, scratch_f, R3, t3z, 3, (double)fx, (double)fy, rho_p90, 4, &inl3) : 1e9;

    /* ---- 6-DoF RANSAC (64 minimal 4-point DLT hypotheses, symmetric upper-triangle build) ---- */
    double best6_R[9], best6_t[3] = {0};
    for (int c = 0; c < 9; ++c) best6_R[c] = R3[c];
    float best6_dlt_sc = 1e9f;
    double reg_t = 1e-6 * (double)rho_p90 * (double)rho_p90;

    /* Score the 3-DoF winner under the exact same RANSAC metric */
    float sc3_ransac = 0.0f;
    for (int i = 0; i < n; i += stride) {
        float rx = pts[i].rx, ry = pts[i].ry;
        float P2 = (float)R3[6] * rx + (float)R3[7] * ry + (float)R3[8];
        if (!(P2 > 1e-3f)) { sc3_ransac += 1.0f; continue; }
        float invz = 1.0f / P2;
        float du = pts[i].u - (((float)R3[0] * rx + (float)R3[1] * ry + (float)R3[2]) * invz - rx) * sxf;
        float dv = pts[i].v + (((float)R3[3] * rx + (float)R3[4] * ry + (float)R3[5]) * invz - ry) * syf;
        float q = (du * du + dv * dv) * itl2_s[i];
        sc3_ransac += (q < 1.0f) ? q : 1.0f;
    }
    sc3_ransac *= inv_nsc;

    for (int h = 0; h < 64; ++h) {
        double AtA[36] = {0}, Aty[6] = {0};
        AtA[0] = AtA[7] = AtA[14] = 1e-9;
        AtA[21] = AtA[28] = AtA[35] = reg_t;
        for (int s = 0; s < 4; ++s) {
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            const ego_pt_t *p = &pts[rng % (uint32_t)n];
            double rx = p->rx, ry = p->ry, qx = p->qx, qy = p->qy, rho = p->rho;
            double r00 = -qx * ry, r01 = 1.0 + qx * rx, r02 = -ry, r03 = rho, r05 = -qx * rho;
            double r10 = -(1.0 + qy * ry), r11 = qy * rx, r12 = rx, r14 = rho, r15 = -qy * rho;
            double y0 = qx - rx, y1 = qy - ry;
            Aty[0] += r00 * y0 + r10 * y1;
            Aty[1] += r01 * y0 + r11 * y1;
            Aty[2] += r02 * y0 + r12 * y1;
            Aty[3] += r03 * y0;
            Aty[4] += r14 * y1;
            Aty[5] += r05 * y0 + r15 * y1;
            AtA[0]  += r00 * r00 + r10 * r10;
            AtA[1]  += r00 * r01 + r10 * r11;
            AtA[2]  += r00 * r02 + r10 * r12;
            AtA[3]  += r00 * r03;
            AtA[4]  += r10 * r14;
            AtA[5]  += r00 * r05 + r10 * r15;
            AtA[7]  += r01 * r01 + r11 * r11;
            AtA[8]  += r01 * r02 + r11 * r12;
            AtA[9]  += r01 * r03;
            AtA[10] += r11 * r14;
            AtA[11] += r01 * r05 + r11 * r15;
            AtA[14] += r02 * r02 + r12 * r12;
            AtA[15] += r02 * r03;
            AtA[16] += r12 * r14;
            AtA[17] += r02 * r05 + r12 * r15;
            AtA[21] += r03 * r03;
            AtA[23] += r03 * r05;
            AtA[28] += r14 * r14;
            AtA[29] += r14 * r15;
            AtA[35] += r05 * r05 + r15 * r15;
        }
        for (int a = 1; a < 6; ++a)
            for (int b = 0; b < a; ++b) AtA[a * 6 + b] = AtA[b * 6 + a];
        double x6[6] = {0};
        if (!ego_solve_lin(6, AtA, Aty, x6)) continue;
        if (x6[0] * x6[0] + x6[1] * x6[1] + x6[2] * x6[2] > 0.40) continue;
        double Rhd[9];
        ego_rodrigues(x6, Rhd);
        float r0 = (float)Rhd[0], r1 = (float)Rhd[1], r2 = (float)Rhd[2];
        float r3 = (float)Rhd[3], r4 = (float)Rhd[4], r5 = (float)Rhd[5];
        float r6 = (float)Rhd[6], r7 = (float)Rhd[7], r8 = (float)Rhd[8];
        float tx = (float)x6[3], ty = (float)x6[4], tz = (float)x6[5];
        float sc = 0.0f;
        for (int i = 0; i < n; i += stride) {
            float rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
            float P2 = r6 * rx + r7 * ry + r8 + rho * tz;
            if (!(P2 > 1e-3f)) { sc += 1.0f; continue; }
            float invz = 1.0f / P2;
            float du = pts[i].u - ((r0 * rx + r1 * ry + r2 + rho * tx) * invz - rx) * sxf;
            float dv = pts[i].v + ((r3 * rx + r4 * ry + r5 + rho * ty) * invz - ry) * syf;
            float q = (du * du + dv * dv) * itl2_s[i];
            sc += (q < 1.0f) ? q : 1.0f;
        }
        sc *= inv_nsc;
        if (sc < best6_dlt_sc) {
            best6_dlt_sc = sc;
            for (int c = 0; c < 9; ++c) best6_R[c] = Rhd[c];
            best6_t[0] = x6[3]; best6_t[1] = x6[4]; best6_t[2] = x6[5];
        }
    }

    /* Refine R3 in 6-DoF AND (when competitive) refine best6_R in 6-DoF, keeping the better refined 6-DoF pose */
    double R6[9], t6[3] = {0}, inl6 = 0.0;
    for (int c = 0; c < 9; ++c) R6[c] = R3[c];
    double sc6 = (sc3 < 1e8)
                 ? ego_irls_refine_R(pts, n, scratch_f, R6, t6, 6, (double)fx, (double)fy, rho_p90, 4, &inl6)
                 : 1e9;
    if (best6_dlt_sc < sc3_ransac * 1.15f) {
        double R6b[9], t6b[3] = { best6_t[0], best6_t[1], best6_t[2] }, inl6b = 0.0;
        for (int c = 0; c < 9; ++c) R6b[c] = best6_R[c];
        double sc6b = ego_irls_refine_R(pts, n, scratch_f, R6b, t6b, 6, (double)fx, (double)fy, rho_p90, 4, &inl6b);
        if (sc6b < sc6) {
            double mpzb = 1.0;
            (void)ego_eval_pose(pts, n, R6b, t6b, (double)fx, (double)fy, NULL, &mpzb, rho_p80);
            if (mpzb > 0.1 && (R6b[0] + R6b[4] + R6b[8]) > 2.30) {
                for (int c = 0; c < 9; ++c) R6[c] = R6b[c];
                t6[0] = t6b[0]; t6[1] = t6b[1]; t6[2] = t6b[2];
                sc6 = sc6b; inl6 = inl6b;
            }
        }
    }

    double min_pz = 1.0;
    (void)ego_eval_pose(pts, n, R6, t6, (double)fx, (double)fy, NULL, &min_pz, rho_p80);
    double tr6 = R6[0] + R6[4] + R6[8];
    /* Complexity guard matching egomo_solve.ll (0.002 avoids 3-DoF + noise overfitting without blocking small translations) */
    int use6 = (sc6 < sc3 - 0.002) && (min_pz > 0.1) && (tr6 > 2.30);

    const double *Rf = use6 ? R6 : R3;
    for (int i = 0; i < 9; ++i) out->R[i] = (float)Rf[i];
    if (use6) {
        out->t[0] = (float)(t6[0] * (double)inv_rs);
        out->t[1] = (float)(t6[1] * (double)inv_rs);
        out->t[2] = (float)(t6[2] * (double)inv_rs);
    }
    out->inl = (float)(use6 ? inl6 : inl3);
    out->ok = (out->inl >= 0.14f) ? 1u : 0u;
    if (score_out) *score_out = use6 ? sc6 : sc3;
    return (int)out->ok;
}
