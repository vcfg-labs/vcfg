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
    for (int k = 0; k < 4; ++k) r = 0.5f * (r + x / r);
    return r;
}

static inline double ego_sqrtd(double x)
{
    if (!(x > 0.0)) return 0.0;
    double r = (double)ego_sqrtf((float)x);
    if (!(r > 0.0)) r = x > 1.0 ? x : 1.0;
    for (int k = 0; k < 4; ++k) r = 0.5 * (r + x / r);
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
    double th2 = w[0] * w[0] + w[1] * w[1] + w[2] * w[2];
    if (th2 < 1e-16) {
        R[0] = 1.0;   R[1] = -w[2]; R[2] = w[1];
        R[3] = w[2];  R[4] = 1.0;   R[5] = -w[0];
        R[6] = -w[1]; R[7] = w[0];  R[8] = 1.0;
        return;
    }
    double th = ego_sqrtd(th2), inv = 1.0 / th;
    double kx = w[0] * inv, ky = w[1] * inv, kz = w[2] * inv;
    double s = ego_sind(th), c = 1.0 - ego_cosd(th);
    R[0] = 1.0 - c * (ky * ky + kz * kz);
    R[1] = -s * kz + c * kx * ky;
    R[2] =  s * ky + c * kx * kz;
    R[3] =  s * kz + c * kx * ky;
    R[4] = 1.0 - c * (kx * kx + kz * kz);
    R[5] = -s * kx + c * ky * kz;
    R[6] = -s * ky + c * kx * kz;
    R[7] =  s * kx + c * ky * kz;
    R[8] = 1.0 - c * (kx * kx + ky * ky);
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
    /* atan2(s, tr) via half-angle rational / Newton free series on s / (1 + tr) */
    double u = (tr >= 0.0) ? (s / (1.0 + tr + ego_sqrtd((1.0 + tr) * (1.0 + tr) + 0.0))) : 0.0;
    double ang;
    if (tr >= 0.0) {
        /* tan(ang/2) = s / (1 + tr) in [0, 1] */
        double t = s / (1.0 + tr);
        double t2 = t * t, p = t, a = t;
        for (int i = 1; i <= 9; ++i) { p *= -t2; a += p / (double)(2 * i + 1); }
        ang = 2.0 * a;
    } else {
        double t = s / (1.0 - tr);
        double t2 = t * t, p = t, a = t;
        for (int i = 1; i <= 9; ++i) { p *= -t2; a += p / (double)(2 * i + 1); }
        ang = 3.14159265358979323846 - 2.0 * a;
    }
    (void)u;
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
   - NULL -> 0 (file absent: off)
   - "0" or "off" -> 0
   - empty / whitespace / comments only, or "1" / "*" / "all" / "on" -> 1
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

    int seen_target = 0, match = 0, global_on = 0;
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
        if (!seen_target && ((n == 1u && s[0] == '0') ||
            (n == 3u && (s[0] | 32) == 'o' && (s[1] | 32) == 'f' && (s[2] | 32) == 'f')))
            return 0;
        seen_target = 1;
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
    if (!seen_target) return 1;   /* empty file -> enabled for every title */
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
    float rx, ry, qx, qy, u, v, rho, tol;
} ego_pt_t;

static inline double ego_eval_pose(const ego_pt_t *pts, int n, const double R[9], const double t[3],
                                   double fx, double fy, double *inl_out, double *min_pz_p80, float rho_p80)
{
    double sx = fx * 960.0, sy = fy * 540.0;
    double sum = 0.0, min_pz = 1e9;
    int inl = 0;
    for (int i = 0; i < n; ++i) {
        double rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
        double P0 = R[0] * rx + R[1] * ry + R[2] + rho * t[0];
        double P1 = R[3] * rx + R[4] * ry + R[5] + rho * t[1];
        double P2 = R[6] * rx + R[7] * ry + R[8] + rho * t[2];
        if (min_pz_p80) {
            double rc = rho < (double)rho_p80 ? rho : (double)rho_p80;
            double pzc = R[6] * rx + R[7] * ry + R[8] + rc * t[2];
            if (pzc < min_pz) min_pz = pzc;
        }
        if (!(P2 > 1e-3)) {
            sum += 1.0;
            continue;
        }
        double invz = 1.0 / P2;
        double pu = (P0 * invz - rx) * sx;
        double pv = -(P1 * invz - ry) * sy;
        double du = (double)pts[i].u - pu, dv = (double)pts[i].v - pv;
        double e2 = du * du + dv * dv;
        double tau = 1.5 + 0.03 * (double)ego_sqrtf(pts[i].u * pts[i].u + pts[i].v * pts[i].v);
        double t2 = tau * tau;
        if (e2 < t2) { ++inl; sum += e2 / t2; }
        else sum += 1.0;
    }
    if (inl_out) *inl_out = (double)inl / (double)n;
    if (min_pz_p80) *min_pz_p80 = min_pz;
    return sum / (double)n;
}

static inline double ego_irls_refine(const ego_pt_t *pts, int n, float *scratch,
                                     double w_io[3], double t_io[3], int dof,
                                     double fx, double fy, float rho_p90, int iters,
                                     double *inl_out)
{
    int cols = (dof == 6) ? 6 : 3;
    double sx = fx * 960.0, sy = fy * 540.0;
    double lam_t = 0.5 * (double)rho_p90 * (double)rho_p90;

    for (int it = 0; it < iters; ++it) {
        double R[9];
        ego_rodrigues(w_io, R);
        for (int i = 0; i < n; ++i) {
            double rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
            double P0 = R[0] * rx + R[1] * ry + R[2] + rho * t_io[0];
            double P1 = R[3] * rx + R[4] * ry + R[5] + rho * t_io[1];
            double P2 = R[6] * rx + R[7] * ry + R[8] + rho * t_io[2];
            if (!(P2 > 1e-4)) { scratch[i] = 1e6f; continue; }
            double invz = 1.0 / P2;
            double du = (double)pts[i].u - (P0 * invz - rx) * sx;
            double dv = (double)pts[i].v + (P1 * invz - ry) * sy;
            scratch[i] = ego_sqrtf((float)(du * du + dv * dv));
        }
        float med = ego_kth_f(scratch, n, n >> 1);
        double sig = 1.4826 * (double)med;
        if (sig < 0.6) sig = 0.6;
        int huber = (it < (iters >> 1));
        double kh = 2.0 * sig, ct = 4.685 * sig, inv_ct2 = 1.0 / (ct * ct);

        double H[36] = {0}, g[6] = {0}, wsum = 0.0;
        for (int i = 0; i < n; ++i) {
            double rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
            double Rd0 = R[0] * rx + R[1] * ry + R[2];
            double Rd1 = R[3] * rx + R[4] * ry + R[5];
            double Rd2 = R[6] * rx + R[7] * ry + R[8];
            double P0 = Rd0 + rho * t_io[0];
            double P1 = Rd1 + rho * t_io[1];
            double P2 = Rd2 + rho * t_io[2];
            if (!(P2 > 1e-4)) continue;
            double invz = 1.0 / P2;
            double ux = P0 * invz, uy = P1 * invz;
            double ru = (double)pts[i].u - (ux - rx) * sx;
            double rv = (double)pts[i].v + (uy - ry) * sy;
            double rn2 = ru * ru + rv * rv;
            double wt = 0.0;
            if (huber) {
                double rn = ego_sqrtd(rn2);
                wt = (rn <= kh) ? 1.0 : (kh / (rn + 1e-12));
            } else if (rn2 < ct * ct) {
                double q = 1.0 - rn2 * inv_ct2;
                wt = q * q;
            }
            if (!(wt > 0.0)) continue;
            wsum += wt;

            double J0[6], J1[6];
            double sxz = sx * invz, syz = sy * invz;
            J0[0] = -sxz * ux * Rd1;
            J0[1] =  sxz * (Rd2 + ux * Rd0);
            J0[2] = -sxz * Rd1;
            J1[0] =  syz * (Rd2 + uy * Rd1);
            J1[1] = -syz * uy * Rd0;
            J1[2] = -syz * Rd0;
            if (cols == 6) {
                J0[3] =  sxz * rho; J0[4] = 0.0;         J0[5] = -sxz * ux * rho;
                J1[3] =  0.0;       J1[4] = -syz * rho;  J1[5] =  syz * uy * rho;
            }
            for (int a = 0; a < cols; ++a) {
                g[a] += wt * (J0[a] * ru + J1[a] * rv);
                for (int b = a; b < cols; ++b)
                    H[a * cols + b] += wt * (J0[a] * J0[b] + J1[a] * J1[b]);
            }
        }
        if (wsum < 6.0) break;
        for (int a = 0; a < cols; ++a) {
            H[a * cols + a] += 1e-6;
            for (int b = 0; b < a; ++b) H[a * cols + b] = H[b * cols + a];
        }
        if (cols == 6) {
            for (int a = 3; a < 6; ++a) {
                H[a * 6 + a] += lam_t;
                g[a] -= lam_t * t_io[a - 3];
            }
        }
        double step[6] = {0};
        if (!ego_solve_lin(cols, H, g, step)) break;

        double dR[9], Rnew[9];
        ego_rodrigues(step, dR);
        for (int r = 0; r < 3; ++r)
            for (int c = 0; c < 3; ++c)
                Rnew[r * 3 + c] = dR[r * 3 + 0] * R[0 * 3 + c] + dR[r * 3 + 1] * R[1 * 3 + c] + dR[r * 3 + 2] * R[2 * 3 + c];
        ego_log_so3(Rnew, w_io);
        if (cols == 6) {
            t_io[0] += step[3]; t_io[1] += step[4]; t_io[2] += step[5];
        }
        double max_w = ego_fabsd(step[0]);
        if (ego_fabsd(step[1]) > max_w) max_w = ego_fabsd(step[1]);
        if (ego_fabsd(step[2]) > max_w) max_w = ego_fabsd(step[2]);
        double max_t = 0.0;
        if (cols == 6) {
            for (int a = 3; a < 6; ++a) if (ego_fabsd(step[a]) * (double)rho_p90 > max_t) max_t = ego_fabsd(step[a]) * (double)rho_p90;
        }
        if (max_w < 1e-6 && max_t < 1e-6) break;
    }
    double Rfin[9];
    ego_rodrigues(w_io, Rfin);
    return ego_eval_pose(pts, n, Rfin, t_io, fx, fy, inl_out, NULL, 0.0f);
}

/* CPU RANSAC + Huber/Tukey IRLS pose fit on up to 3600 coarse blocks (<= 0.5 ms on x86-64).
   scratch_pts must hold EGO_N ego_pt_t items and scratch_f must hold EGO_N floats (caller-provided, 0 stack bloat). */
static inline int egomo_fit_pose_cpu(const ego_samp_t *samp, float fx, float fy,
                                     ego_pt_t *pts, float *scratch_f,
                                     ego_pose_t *out, double *score_out)
{
    for (int i = 0; i < 9; ++i) out->R[i] = (i % 4 == 0) ? 1.0f : 0.0f;
    out->t[0] = out->t[1] = out->t[2] = 0.0f;
    out->fx = fx; out->fy = fy; out->inl = 0.0f; out->ok = 0u;
    if (score_out) *score_out = 1.0;
    if (!(fx > 0.1f && fy > 0.1f)) return 0;

    int n = 0, npos = 0;
    for (uint32_t idx = 0; idx < EGO_N; ++idx) {
        if (!(samp[idx].w > 0.0f)) continue;
        float u = samp[idx].u, v = samp[idx].v, r = samp[idx].rho;
        if (!(u > -600.0f && u < 600.0f && v > -600.0f && v < 600.0f && r >= 0.0f && r < 10.0f)) continue;
        uint32_t ix = idx % EGO_BW, iy = idx / EGO_BW;
        float px = (float)ix * 24.0f + 12.0f;
        float py = (float)iy * 24.0f + 12.0f;
        float xn = px * (2.0f / 1920.0f) - 1.0f;
        float yn = 1.0f - py * (2.0f / 1080.0f);
        float xan = (px + u) * (2.0f / 1920.0f) - 1.0f;
        float yan = 1.0f - (py + v) * (2.0f / 1080.0f);
        pts[n].rx = xn / fx;
        pts[n].ry = yn / fy;
        pts[n].qx = xan / fx;
        pts[n].qy = yan / fy;
        pts[n].u = u;
        pts[n].v = v;
        pts[n].rho = r;
        pts[n].tol = 3.0f + 0.05f * ego_sqrtf(u * u + v * v);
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

    /* Stride evaluation to <= 360 points during RANSAC hypothesis scoring for guaranteed sub-0.5 ms CPU cost */
    int stride = (n > 360) ? (n / 360) : 1;
    uint32_t rng = 0x9E3779B9u ^ (uint32_t)n;
    double sx = (double)fx * 960.0, sy = (double)fy * 540.0;

    /* ---- 3-DoF RANSAC (48 minimal 2-point DLT hypotheses + zero hypothesis) ---- */
    double best3_w[3][3] = {{0}}, best3_sc[3] = {1e9, 1e9, 1e9};
    for (int h = 0; h <= 48; ++h) {
        double x3[3] = {0, 0, 0};
        if (h > 0) {
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            int i0 = (int)(rng % (uint32_t)n);
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            int i1 = (int)(rng % (uint32_t)(n - 1));
            if (i1 >= i0) ++i1;
            int ids[2] = { i0, i1 };
            double AtA[9] = { 1e-9, 0, 0, 0, 1e-9, 0, 0, 0, 1e-9 }, Aty[3] = {0};
            for (int s = 0; s < 2; ++s) {
                const ego_pt_t *p = &pts[ids[s]];
                double r0[3] = { -(double)p->qx * p->ry, 1.0 + (double)p->qx * p->rx, -(double)p->ry };
                double r1[3] = { -(1.0 + (double)p->qy * p->ry), (double)p->qy * p->rx, (double)p->rx };
                double y0 = (double)p->qx - p->rx, y1 = (double)p->qy - p->ry;
                for (int a = 0; a < 3; ++a) {
                    Aty[a] += r0[a] * y0 + r1[a] * y1;
                    for (int b = 0; b < 3; ++b) AtA[a * 3 + b] += r0[a] * r0[b] + r1[a] * r1[b];
                }
            }
            if (!ego_solve_lin(3, AtA, Aty, x3)) continue;
            if (x3[0] * x3[0] + x3[1] * x3[1] + x3[2] * x3[2] > 0.36) continue;
        }
        double Rh[9];
        ego_rodrigues(x3, Rh);
        double sc = 0.0;
        int cnt = 0;
        for (int i = 0; i < n; i += stride) {
            double rx = pts[i].rx, ry = pts[i].ry;
            double P2 = Rh[6] * rx + Rh[7] * ry + Rh[8];
            if (!(P2 > 1e-3)) { sc += 1.0; ++cnt; continue; }
            double invz = 1.0 / P2;
            double du = (double)pts[i].u - ((Rh[0] * rx + Rh[1] * ry + Rh[2]) * invz - rx) * sx;
            double dv = (double)pts[i].v + ((Rh[3] * rx + Rh[4] * ry + Rh[5]) * invz - ry) * sy;
            double t2 = (double)pts[i].tol * (double)pts[i].tol;
            double q = (du * du + dv * dv) / t2;
            sc += (q < 1.0) ? q : 1.0;
            ++cnt;
        }
        sc /= (double)(cnt ? cnt : 1);
        for (int k = 0; k < 3; ++k) {
            if (sc < best3_sc[k]) {
                for (int m = 2; m > k; --m) {
                    best3_sc[m] = best3_sc[m - 1];
                    for (int c = 0; c < 3; ++c) best3_w[m][c] = best3_w[m - 1][c];
                }
                best3_sc[k] = sc;
                for (int c = 0; c < 3; ++c) best3_w[k][c] = x3[c];
                break;
            }
        }
    }

    double w3[3] = {0}, zt[3] = {0}, sc3 = 1e9, inl3 = 0.0;
    for (int k = 0; k < 3; ++k) {
        if (best3_sc[k] > 1e8) continue;
        double wc[3] = { best3_w[k][0], best3_w[k][1], best3_w[k][2] }, tc[3] = {0}, inlk = 0.0;
        double sc = ego_irls_refine(pts, n, scratch_f, wc, tc, 3, (double)fx, (double)fy, rho_p90, 7, &inlk);
        if (sc < sc3) { sc3 = sc; inl3 = inlk; w3[0] = wc[0]; w3[1] = wc[1]; w3[2] = wc[2]; }
    }

    /* ---- 6-DoF RANSAC (64 minimal 4-point DLT hypotheses + 3-DoF winner seed) ---- */
    double best6_x[3][6] = {{0}}, best6_sc[3] = {1e9, 1e9, 1e9};
    best6_x[0][0] = w3[0]; best6_x[0][1] = w3[1]; best6_x[0][2] = w3[2];
    best6_sc[0] = sc3;
    double reg_t = 1e-6 * (double)rho_p90 * (double)rho_p90;

    for (int h = 0; h < 64; ++h) {
        int ids[4];
        for (int s = 0; s < 4; ++s) {
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            ids[s] = (int)(rng % (uint32_t)n);
        }
        double AtA[36] = {0}, Aty[6] = {0};
        for (int a = 0; a < 3; ++a) AtA[a * 6 + a] = 1e-9;
        for (int a = 3; a < 6; ++a) AtA[a * 6 + a] = reg_t;
        for (int s = 0; s < 4; ++s) {
            const ego_pt_t *p = &pts[ids[s]];
            double rx = p->rx, ry = p->ry, qx = p->qx, qy = p->qy, rho = p->rho;
            double r0[6] = { -qx * ry, 1.0 + qx * rx, -ry, rho, 0.0, -qx * rho };
            double r1[6] = { -(1.0 + qy * ry), qy * rx, rx, 0.0, rho, -qy * rho };
            double y0 = qx - rx, y1 = qy - ry;
            for (int a = 0; a < 6; ++a) {
                Aty[a] += r0[a] * y0 + r1[a] * y1;
                for (int b = 0; b < 6; ++b) AtA[a * 6 + b] += r0[a] * r0[b] + r1[a] * r1[b];
            }
        }
        double x6[6] = {0};
        if (!ego_solve_lin(6, AtA, Aty, x6)) continue;
        if (x6[0] * x6[0] + x6[1] * x6[1] + x6[2] * x6[2] > 0.36) continue;
        double Rh[9];
        ego_rodrigues(x6, Rh);
        double sc = 0.0;
        int cnt = 0;
        for (int i = 0; i < n; i += stride) {
            double rx = pts[i].rx, ry = pts[i].ry, rho = pts[i].rho;
            double P2 = Rh[6] * rx + Rh[7] * ry + Rh[8] + rho * x6[5];
            if (!(P2 > 1e-3)) { sc += 1.0; ++cnt; continue; }
            double invz = 1.0 / P2;
            double du = (double)pts[i].u - ((Rh[0] * rx + Rh[1] * ry + Rh[2] + rho * x6[3]) * invz - rx) * sx;
            double dv = (double)pts[i].v + ((Rh[3] * rx + Rh[4] * ry + Rh[5] + rho * x6[4]) * invz - ry) * sy;
            double t2 = (double)pts[i].tol * (double)pts[i].tol;
            double q = (du * du + dv * dv) / t2;
            sc += (q < 1.0) ? q : 1.0;
            ++cnt;
        }
        sc /= (double)(cnt ? cnt : 1);
        for (int k = 1; k < 3; ++k) {
            if (sc < best6_sc[k]) {
                if (k == 1) { best6_sc[2] = best6_sc[1]; for (int c = 0; c < 6; ++c) best6_x[2][c] = best6_x[1][c]; }
                best6_sc[k] = sc;
                for (int c = 0; c < 6; ++c) best6_x[k][c] = x6[c];
                break;
            }
        }
    }

    double w6[3] = { w3[0], w3[1], w3[2] }, t6[3] = {0}, sc6 = 1e9, inl6 = 0.0;
    for (int k = 0; k < 3; ++k) {
        if (best6_sc[k] > 1e8) continue;
        double wc[3] = { best6_x[k][0], best6_x[k][1], best6_x[k][2] };
        double tc[3] = { best6_x[k][3], best6_x[k][4], best6_x[k][5] };
        double inlk = 0.0;
        double sc = ego_irls_refine(pts, n, scratch_f, wc, tc, 6, (double)fx, (double)fy, rho_p90, 9, &inlk);
        if (sc < sc6) {
            sc6 = sc; inl6 = inlk;
            for (int c = 0; c < 3; ++c) { w6[c] = wc[c]; t6[c] = tc[c]; }
        }
    }

    double R6[9], R3[9], min_pz = 1.0;
    ego_rodrigues(w6, R6);
    ego_rodrigues(w3, R3);
    (void)ego_eval_pose(pts, n, R6, t6, (double)fx, (double)fy, NULL, &min_pz, rho_p80);
    double w6_n2 = w6[0] * w6[0] + w6[1] * w6[1] + w6[2] * w6[2];
    int use6 = (sc6 < sc3 - 0.001) && (min_pz > 0.1) && (w6_n2 < 0.3025);

    const double *Rf = use6 ? R6 : R3;
    for (int i = 0; i < 9; ++i) out->R[i] = (float)Rf[i];
    if (use6) {
        out->t[0] = (float)(t6[0] * (double)inv_rs);
        out->t[1] = (float)(t6[1] * (double)inv_rs);
        out->t[2] = (float)(t6[2] * (double)inv_rs);
    }
    out->inl = (float)(use6 ? inl6 : inl3);
    out->ok = (out->inl >= 0.20f) ? 1u : 0u;
    if (score_out) *score_out = use6 ? sc6 : sc3;
    return (int)out->ok;
}
