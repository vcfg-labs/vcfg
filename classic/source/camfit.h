// camfit: the camera matrix of gvcam judged the way gvfit judges a velocity target. At the 64 check cells of gmv_stats
// (gvfit.h) the two matrices gvcam holds (ViewProj of T-1 and T) and the depth of frame T predict the screen flow of
// each cell; per axis a robust line (gvfit_line) goes through (predicted, own flow), the own flow being what the canvas
// shadow wrote for the same cells (gmv_stats block 1). Proven: on every axis the camera moves the line is the identity
// (slope within CAMFIT_SLOPE_TOL of 1, R2 >= 0.9, >= 60 % inliers, the prediction at the mean within 3 px) over
// >= CAMFIT_MIN_PTS points of the last CAMFIT_FR frames. Refused: the camera moves and the line is clean with another slope, or
// says nothing (R2 near 0), or is the identity shifted by a whole motion. Anything else (a still camera included):
// undecided. Moving objects are the outliers the robust fit drops.
// Own-flow source: gmv_stats of a wide velocity target in the shadow (depth from gvcam's grid at the B points), or a
// depth stand-in frame (canvas_live.h CV_CFZ: the scene depth's T# where the velocity target's goes, so block 1's raw x
// is the depth at each cell's B point, same frame).
// Pure C (no PS4 calls): runs in the plugin's IO thread (as gvfit; gvfit_line keeps static scratch) and on a PC in
// tools/tests/test_camfit.py.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "camcb.h"

#define CAMFIT_CELLS     64u
#define CAMFIT_FR        16u      // frames kept (ring)
#define CAMFIT_MIN_CELLS 8u       // usable cells of a frame that is kept
#define CAMFIT_MIN_FR    4u       // and they come from that many frames: two can agree by luck
#define CAMFIT_MIN_PTS   120u     // points before a verdict (150 while cells of any speed counted; the slow ones are the good ones)
#define CAMFIT_R2        .90f
#define CAMFIT_INL       .60f     // inlier share on a moving axis
#define CAMFIT_SLOPE_TOL .10f     // |slope - 1| of a proven axis
#define CAMFIT_SLOPE_BAD .35f     // |slope - 1| of a refused clean line (gvfit GVF_SLOPE_TOL_Y)
#define CAMFIT_R2_NONE   .05f     // a line that says nothing (gvfit GVF_AG_NONE)
#define CAMFIT_PX_TOL    3.0f     // |prediction error at the mean| (display px, gvfit GVF_PRED_TOL)
#define CAMFIT_MOVE      2.0f     // spread or mean |predicted flow| for an axis to move (display px, gvfit GVF_STD_MIN)
#define CAMFIT_FMAX      160.0f   // |own flow| limit (gvfit GVF_FMAX)
// Console, CUSA05571, 32 stand-in frames of six sessions at the right lag: of the cells predicted to move under 40 px 85 % agree with the
// own flow, 60 % at 40 .. 80, 45 % at 80 .. 160, 4 % over it. Groups of 12 such frames proved the right matrix in 24 % of the cases with the
// cut at 160 px, 76 % at 80, 96 % at 60
#define CAMFIT_PMAX      64.0f    // |predicted flow| limit
// a cell whose predicted flow is over CAMFIT_PMAX on either axis is left out of the fit (counted in far): own flow
// over the limit is dropped (camfit_own), so of fast cells only those whose own flow under-reports would stay and
// pull the slope toward 0; a cut on the prediction (the regressor) does not bias the line
#define CAMFIT_RAW_FRAMES 20u     // own-flow frames of raw data logged per arming (CAMFIT raw lines)
// lag: R.frames of an own-flow frame minus R.frames of the copy of frame T is not known (canvas and copy timing differ
// per title): lags 0 .. CAMFIT_LAGS - 1 are fitted side by side (as gv.c gvf_lag) and one is picked only when its
// error is under CAMFIT_LAG_RATIO of every other comparable lag's
#define CAMFIT_LAGS      3u
#define CAMFIT_LAG_RATIO .25f
#define CAMFIT_CMP_PTS   60u      // points of a lag that another one is compared with (the picked one needs CAMFIT_MIN_PTS)
#define CAMFIT_PAIRS     6u       // matrix pairs kept per candidate (by R.frames of the copy of T)

enum { CAMFIT_REFUSED = -1, CAMFIT_UNDECIDED = 0, CAMFIT_PROVEN = 1 };
// why a frame is not judged (camfit_skip; CAMFIT_SKIP_OWN: no usable pair at any lag of the own-flow frame)
enum { CAMFIT_OK = 0, CAMFIT_SKIP_NAN, CAMFIT_SKIP_HOM, CAMFIT_SKIP_TORN, CAMFIT_SKIP_SERIAL, CAMFIT_SKIP_OWN, CAMFIT_SKIP_N };

typedef struct {
    int16_t pt[CAMFIT_FR][CAMFIT_CELLS][4];   // predicted x, y, own x, y of the usable cells (1/64 display px)
    uint8_t n[CAMFIT_FR], far[CAMFIT_FR];     // far: cells left out, predicted flow over CAMFIT_PMAX
    uint32_t head, stored, frames, fresh;     // fresh: the last frame was kept
    // last evaluation (log): per axis own = a * predicted + b
    float a[2], b[2], r2[2], sd[2], mr[2], rs[2], mp[2], off[2];   // rs: spread of the prediction, mp: its mean
    uint32_t nin[2], npts;                    // off: median of own - predicted; nin: inliers of the line (or offset)
    uint32_t nfar;                            // far cells over the ring
    float err;                                // median |own - predicted| (x + y, display px) over the ring
    int mov[2], verdict;
} camfit_t;

// one own-flow frame of gmv_stats (camfit_own): the usable cells, their B offsets and, from a depth stand-in frame, the
// depth at each B point
typedef struct {
    uint32_t frame;                           // R.frames when it arrived
    int has_z;
    uint64_t mask;
    float own[CAMFIT_CELLS][2], boff[CAMFIT_CELLS][2], z[CAMFIT_CELLS];
} camfit_ownf_t;

// one matrix pair of a candidate (the copy of frame T at R.frames f_curr)
typedef struct {
    uint32_t f_curr, dprev;                   // dprev: f_curr - R.frames of the copy of T-1 (1 when consecutive)
    int used, why;                            // why: camfit_skip
    cam_hom_t hom;
    float vp[2][16];                          // the two matrices (raw lines)
    uint8_t zmode, layout;
} camfit_pair_t;

// the judge of one candidate binding: its last pairs, one fit per lag
typedef struct {
    camfit_pair_t pr[CAMFIT_PAIRS];
    camfit_t lag[CAMFIT_LAGS];
    uint32_t done_f, judged, skips[CAMFIT_SKIP_N];
    int have_done, picked, verdict;           // picked: the lag judged with (-1 none)
} camfit_judge_t;

void camfit_reset(camfit_t *f);
// centre of check cell j (j = 8 * row + column) in display px of the canvas (1920 x 1080)
void camfit_cell_px(uint32_t j, float *x, float *y);
// gmv.py gmv_resolve block 2 word 3: the B offset (4 fB, display px) packed as two signed 16-bit 1/16 px values
void camfit_unpack_boff(float w, float boff[2]);
float camfit_pack_boff(const float boff[2]);   // the shader's packing (tests)
// the B end of a cell's own flow (B -> A): cell centre + its B offset, display px (gmv_resolve's B point)
void camfit_bpoint(uint32_t j, const float boff[2], float *x, float *y);
// usable own flow of one gmv_stats frame (GVF_STATS_FLOATS floats): finite, |own| <= 160 px, the cell changes
// (e0 >= 0.02) and the own flow explains it (eown <= 0.5 e0), as gvfit_usable without the target's raw value; the B
// offsets of all cells; z (may be NULL): the raw value at the B point (a depth stand-in frame: the depth). Unusable cells
// get NaN. Returns their number
uint32_t camfit_own(const float *st, float own[CAMFIT_CELLS][2], float boff[CAMFIT_CELLS][2], float *z, uint64_t *mask);
// depth at display point (x, y) of the canvas from a gw x gh grid over the screen, stride floats per cell
// ({min, max} for stride 2: the near one, max under reversed Z); NaN off the grid
float camfit_depth_at(const float *grid, uint32_t stride, int z_rev, uint32_t gw, uint32_t gh, float x, float y);
// a pair that must be skipped, not judged: CAMFIT_OK or the reason. A matrix with a NaN, a homography that is not OK,
// a torn pair (focal scales or Z mode differ: two halves of different matrices), copies of non-consecutive frames
int camfit_skip(const cam_vp_t *prev, const cam_vp_t *curr, int hom_status, uint32_t f_prev, uint32_t f_curr);
// predicted flow of the usable cells (mask) from the homography of the pair and the depth z[j] at each cell's B point
// (camfit_bpoint, the depth of the own-flow frame); cells without a prediction get NaN. Returns their number
uint32_t camfit_predict(const cam_hom_t *hom, const float boff[CAMFIT_CELLS][2], uint64_t mask, const float z[CAMFIT_CELLS],
                        float pred[CAMFIT_CELLS][2], uint64_t *ok);
// one judged frame: the cells in ok go to the ring (a frame with fewer than CAMFIT_MIN_CELLS is not kept), the fit is
// evaluated over the ring; returns the verdict (also in f->verdict)
int camfit_add(camfit_t *f, const float pred[CAMFIT_CELLS][2], const float own[CAMFIT_CELLS][2], uint64_t ok);
// the lag whose error is under CAMFIT_LAG_RATIO of every other lag with CAMFIT_CMP_PTS points (at least one other),
// itself with CAMFIT_MIN_PTS points; -1 none
int camfit_pick_lag(const camfit_t lag[CAMFIT_LAGS]);
// the verdict over the lags: the picked lag's; with none picked, refused when all CAMFIT_LAGS have CAMFIT_MIN_PTS points
// and refuse, proven when at least two lags have CAMFIT_MIN_PTS points and every such lag proves (a steady motion: the
// lag does not matter, it stays open), else undecided
int camfit_lag_verdict(const camfit_t lag[CAMFIT_LAGS], int picked);

void camfit_judge_reset(camfit_judge_t *jd);
// a pair of the candidate (the newest copy of T): kept by f_curr (the first copy of a frame wins), oldest replaced
void camfit_judge_pair(camfit_judge_t *jd, uint32_t f_curr, uint32_t f_prev, int why, const cam_hom_t *hom,
                       const cam_vp_t *pv, const cam_vp_t *cv);
// Several bindings hold the same camera. 1 = both judges have a pair of the same frame with the same two matrices, taken while the camera
// turned (at rest the buffer with the matrix of the frame before is equal too), and `from` has at least CAMFIT_MIN_CELLS points more: `to` is
// a copy of it now. So what one binding has gathered is not lost when another one takes its place
int camfit_judge_share(camfit_judge_t *to, const camfit_judge_t *from);
uint32_t camfit_points(const camfit_judge_t *jd);   // the most points of its lags
// the newest pair's f_curr (0 without one)
uint32_t camfit_judge_newest(const camfit_judge_t *jd);
// one own-flow frame o: ready when a pair of R.frames >= o->frame is held (else returns -2 and does nothing). For each
// lag L with a pair of f_curr = o->frame - L that passed camfit_skip, the prediction (depth: o->z of a stand-in frame,
// else zgrid at the B points, written back into zuse) goes to ring L. Returns the verdict (camfit_lag_verdict), or -3
// when no lag had a usable pair (*why: the reason, of lag 1 first). lagmask: bit L = ring L got the frame
int camfit_judge_own(camfit_judge_t *jd, const camfit_ownf_t *o, const float *zgrid, int zrev, uint32_t gw, uint32_t gh,
                     float zuse[CAMFIT_CELLS], int *why, uint32_t *lagmask);
// the held pair of frame f (NULL none)
const camfit_pair_t *camfit_judge_pair_of(const camfit_judge_t *jd, uint32_t f);

// enough for the search to end: CAMFIT_TRUST_GOOD proven frames in CAMFIT_TRUST_EVALS evaluations (a second apart, each with its own
// matrix pair) and no refused one. A proven frame speaks for CAMFIT_MIN_PTS points and more on a line of slope 1, so the 30 of the old
// judge (one block match each) are not needed, and a title that moves its camera from binding to binding never reached them in one
// place (CUSA05571, CUSA00411: 4 to 17 of 30, then another binding from 0). The picture has a gate of its own: 30 good canvas checks
#define CAMFIT_TRUST_GOOD  5u
#define CAMFIT_TRUST_EVALS 3u
int camfit_trust(uint32_t good, uint32_t evals, uint32_t bad_total);
// does an undecided frame count among the checks that end a candidate (gvcam.h, 45 without a good one)? When it was kept at a lag that has
// CAMFIT_MIN_PTS points and no lag proves, yes: there was something to say and it said nothing. Otherwise nobody could have been judged: in fast
// turns the own flow has few cells that hold, and the right matrix was thrown out and banned with 53 points of 120, and with 129 on a line of
// slope 1.00 that only waited for a lag to be compared with (CUSA05571). One in CAMFIT_FEW counts then, so that a matrix that never gets
// points does not keep its place for ever
#define CAMFIT_FEW 4u
int camfit_counts(const camfit_judge_t *jd, int verdict, uint32_t *few);

const char *camfit_verdict_name(int v);
const char *camfit_skip_name(int why);
// one 'CAMFIT raw' line: "CAMFIT raw <serial> <tag> v0 .. v(n-1)" with 6 significant digits (NaN as nan), n <= 16
int camfit_raw_line(char *buf, size_t cap, uint32_t serial, const char *tag, const float *v, uint32_t n);
