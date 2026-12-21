/* Shared HDMI output-mode layout and hz_live marker helpers for plugin and launcher. */
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>

typedef struct {
    uint32_t size;
    uint8_t encoding, range, colorimetry, depth;
    uint64_t refresh_rate, resolution;
    uint8_t reserved[8];
} VoModeHfr;

_Static_assert(sizeof(VoModeHfr) == 32, "VoModeHfr must be 32 bytes");
_Static_assert(offsetof(VoModeHfr, refresh_rate) == 8, "VoModeHfr.refresh_rate offset");
_Static_assert(offsetof(VoModeHfr, resolution) == 16, "VoModeHfr.resolution offset");

typedef struct {
    uint32_t width, height, paneWidth, paneHeight;
    uint64_t refreshRate;
    float screenSize;
    uint16_t flags, reserved0;
    uint32_t reserved1[3];
} VoResStatusHfr;

#define VO_HZ_LIVE_MAGIC   0x485A4C56u /* 'HZLV' */
#define VO_HZ_LIVE_VERSION 2u          /* 2: edid_crc; a version-1 file does not parse = marker present, no stored mode */

typedef struct {
    uint32_t magic;
    uint32_t version;
    int32_t  active_hz;
    uint16_t has_saved;
    uint16_t blind_tries;
    uint32_t edid_crc;       /* the display saved_mode belongs to (plugin g_edid_crc), 0 = unknown: saved_mode not used */
    uint32_t reserved1;
    VoModeHfr saved_mode;
} VoHzLiveFile;

_Static_assert(sizeof(VoHzLiveFile) == 56, "VoHzLiveFile must be 56 bytes");
_Static_assert(offsetof(VoHzLiveFile, edid_crc) == 16, "VoHzLiveFile.edid_crc offset");
_Static_assert(offsetof(VoHzLiveFile, saved_mode) == 24, "VoHzLiveFile.saved_mode offset");

/* Returns 120, 100, 60, or -1 on unknown/invalid refresh code. Never maps error to 60. */
static inline int vo_hz_from_code(uint64_t code)
{
    if (code == 13u) return 120;
    if (code == 12u) return 100;
    if (code >= 1u && code <= 11u) return 60;
    return -1;
}

static inline int vo_mode_valid(const VoModeHfr *m)
{
    return m != NULL &&
           m->size == (uint32_t)sizeof(VoModeHfr) &&
           m->resolution != 0u &&
           m->resolution != ~0ull;
}

/* Build a 60 Hz revert descriptor preserving user resolution/encoding/range/colorimetry/depth
   from `saved` (pre-switch mode) or `cur` (queried live mode). Hardcoded 1080p RGB 24-bit is
   used only when neither saved nor current mode is valid. */
static inline void vo_mode_build_revert60(VoModeHfr *out, const VoModeHfr *saved, const VoModeHfr *cur)
{
    memset(out, 0xff, sizeof(*out));
    if (vo_mode_valid(saved)) {
        *out = *saved;
    } else if (vo_mode_valid(cur)) {
        *out = *cur;
    } else {
        out->encoding = 1u;
        out->range = 1u;
        out->colorimetry = 1u;
        out->depth = 24u;
        out->resolution = 11u;
        out->reserved[0] = 0u;
    }
    out->size = (uint32_t)sizeof(*out);
    out->refresh_rate = 3u;
    if (out->resolution == 0u || out->resolution == ~0ull) out->resolution = 11u;
    memset(&out->reserved[1], 0xff, 7u);
}

static inline void vo_hz_live_fill(VoHzLiveFile *f, int32_t active_hz, const VoModeHfr *saved, int has_saved)
{
    memset(f, 0, sizeof(*f));
    f->magic = VO_HZ_LIVE_MAGIC;
    f->version = VO_HZ_LIVE_VERSION;
    f->active_hz = active_hz;
    if (has_saved && vo_mode_valid(saved)) {
        f->has_saved = 1u;
        f->saved_mode = *saved;
    }
}

static inline int vo_hz_live_parse(const void *buf, size_t len, VoHzLiveFile *out)
{
    if (!buf || len != sizeof(VoHzLiveFile)) return 0;
    VoHzLiveFile tmp;
    memcpy(&tmp, buf, sizeof(tmp));
    if (tmp.magic != VO_HZ_LIVE_MAGIC || tmp.version != VO_HZ_LIVE_VERSION) return 0;
    if (out) *out = tmp;
    return 1;
}
