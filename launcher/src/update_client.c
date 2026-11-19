// VCFG beta self-update client implementation.
// Pure C99, zero external crypto/JSON/HTTP dependencies, host-testable with fault injection.
#if !defined(_WIN32)
#  ifndef _POSIX_C_SOURCE
#    define _POSIX_C_SOURCE 200809L
#  endif
#endif

#include "update_client.h"
#include "update_sha256.h"

#include <ctype.h>
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#  ifndef WIN32_LEAN_AND_MEAN
#    define WIN32_LEAN_AND_MEAN
#  endif
#  include <winsock2.h>
#  include <ws2tcpip.h>
#  include <windows.h>
#  include <io.h>
#  include <sys/stat.h>
#  include <direct.h>
#else
#  include <arpa/inet.h>
#  include <dirent.h>
#  include <fcntl.h>
#  include <netinet/in.h>
#  include <sys/select.h>
#  include <sys/socket.h>
#  include <sys/stat.h>
#  include <sys/time.h>
#  include <time.h>
#  include <unistd.h>
#endif

const char *const k_vcfg_upd_files[VCFG_UPD_NFILES] = {
    "vcfg16.prx",
    "vcfg_classic51.prx",
    "vcfg_alt_16.prx"
};

static const uint8_t k_fself_magic[8] = { 0x4f, 0x15, 0x3d, 0x1d, 0x00, 0x01, 0x01, 0x12 };

#define UPD_STATE_FILE   "update_state.ini"
#define UPD_TXN_FILE     "update_txn.ini"
#define UPD_PENDING_FILE "update_pending.ini"

// ---- small portable helpers ----
static uint64_t upd_now_ms(void)
{
#ifdef _WIN32
    return (uint64_t)GetTickCount64();
#else
    struct timeval tv;
    if (gettimeofday(&tv, NULL) == 0)
        return (uint64_t)tv.tv_sec * 1000ull + (uint64_t)(tv.tv_usec / 1000);
    return (uint64_t)time(NULL) * 1000ull;
#endif
}

static int upd_fs_hook(const VcfgUpdateOps *ops, const char *op, const char *a, const char *b)
{
    if (ops && ops->on_fs_op) return ops->on_fs_op(ops->ctx, op, a, b);
    return 0;
}

static int upd_write_limit(const VcfgUpdateOps *ops, const char *path, size_t nbytes)
{
    if (ops && ops->on_write_limit) return ops->on_write_limit(ops->ctx, path, nbytes);
    return 0;
}

static void upd_progress(const VcfgUpdateOps *ops, int stage, size_t done, size_t total)
{
    if (ops && ops->on_progress) ops->on_progress(ops->progress_ud, stage, done, total);
}

static int upd_path_join2(char *dst, size_t cap, const char *dir, const char *name)
{
    if (!dst || cap == 0 || !dir || !name) return -1;
    int n = snprintf(dst, cap, "%s/%s", dir, name);
    return (n > 0 && (size_t)n < cap) ? 0 : -1;
}

static int upd_path_join3(char *dst, size_t cap, const char *dir, const char *name, const char *suffix)
{
    if (!dst || cap == 0 || !dir || !name || !suffix) return -1;
    int n = snprintf(dst, cap, "%s/%s%s", dir, name, suffix);
    return (n > 0 && (size_t)n < cap) ? 0 : -1;
}

static int upd_buf_append(char *buf, size_t cap, size_t *pos, const char *fmt, ...)
{
    if (!buf || !pos || *pos >= cap) return -1;
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf + *pos, cap - *pos, fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= cap - *pos) return -1;
    *pos += (size_t)n;
    return 0;
}

static int upd_file_exists(const char *path)
{
    struct stat sb;
    return stat(path, &sb) == 0;
}

static int upd_unlink(const VcfgUpdateOps *ops, const char *path)
{
    if (upd_fs_hook(ops, "before_unlink", path, NULL)) return VCFG_UPD_ERR_FAULT_ABORT;
    int rc = remove(path);
    int existed_err = (rc != 0 && errno != ENOENT);
    if (upd_fs_hook(ops, "after_unlink", path, NULL)) return VCFG_UPD_ERR_FAULT_ABORT;
    return existed_err ? VCFG_UPD_ERR_FS : 0;
}

static int upd_rename_noreplace(const VcfgUpdateOps *ops, const char *src, const char *dst)
{
    if (upd_fs_hook(ops, "before_rename", src, dst)) return VCFG_UPD_ERR_FAULT_ABORT;
    int rc = rename(src, dst);
    if (rc != 0) return VCFG_UPD_ERR_FS;
    if (upd_fs_hook(ops, "after_rename", src, dst)) return VCFG_UPD_ERR_FAULT_ABORT;
    return 0;
}

static int upd_rename_replace(const VcfgUpdateOps *ops, const char *src, const char *dst)
{
    if (upd_fs_hook(ops, "before_rename_replace", src, dst)) return VCFG_UPD_ERR_FAULT_ABORT;
#ifdef _WIN32
    if (!MoveFileExA(src, dst, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
        return VCFG_UPD_ERR_FS;
#else
    if (rename(src, dst) != 0) {
        remove(dst);
        if (rename(src, dst) != 0) return VCFG_UPD_ERR_FS;
    }
#endif
    if (upd_fs_hook(ops, "after_rename_replace", src, dst)) return VCFG_UPD_ERR_FAULT_ABORT;
    return 0;
}

static int upd_flush_file(FILE *f)
{
    if (fflush(f) != 0) return -1;
#ifdef _WIN32
    if (_commit(_fileno(f)) != 0) return -1;
#else
    (void)fsync(fileno(f));
#endif
    return 0;
}

static unsigned char *upd_read_all(const char *path, size_t max_bytes, size_t *out_len)
{
    if (out_len) *out_len = 0;
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return NULL; }
    long sz = ftell(f);
    if (sz < 0 || (size_t)sz > max_bytes) { fclose(f); return NULL; }
    rewind(f);
    unsigned char *buf = (unsigned char *)malloc((size_t)sz + 1);
    if (!buf) { fclose(f); return NULL; }
    size_t got = sz > 0 ? fread(buf, 1, (size_t)sz, f) : 0;
    fclose(f);
    if (got != (size_t)sz) { free(buf); return NULL; }
    buf[sz] = 0;
    if (out_len) *out_len = (size_t)sz;
    return buf;
}

static int upd_write_atomic(const VcfgUpdateOps *ops, const char *path, const void *data, size_t len)
{
    if (upd_write_limit(ops, path, len)) return VCFG_UPD_ERR_DISK_FULL;
    char tmp[320];
    int tn = snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    if (tn <= 0 || (size_t)tn >= sizeof(tmp)) return VCFG_UPD_ERR_FS;
    if (upd_fs_hook(ops, "before_write_tmp", tmp, path)) return VCFG_UPD_ERR_FAULT_ABORT;
    FILE *f = fopen(tmp, "wb");
    if (!f) {
        int e = errno;
        return (e == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
    }
    size_t w = len > 0 ? fwrite(data, 1, len, f) : 0;
    int fl = upd_flush_file(f);
    int cl = fclose(f);
    if (w != len || fl != 0 || cl != 0) {
        int e = errno;
        remove(tmp);
        return (e == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
    }
    size_t rn = 0;
    unsigned char *rb = upd_read_all(tmp, len, &rn);
    int same = (rb != NULL && rn == len && (len == 0 || memcmp(rb, data, len) == 0));
    free(rb);
    if (!same) {
        remove(tmp);
        return VCFG_UPD_ERR_FS;
    }
    if (upd_fs_hook(ops, "after_write_tmp", tmp, path)) return VCFG_UPD_ERR_FAULT_ABORT;
    int rrc = upd_rename_replace(ops, tmp, path);
    if (rrc != 0) {
        if (rrc != VCFG_UPD_ERR_FAULT_ABORT) remove(tmp);
        return rrc;
    }
    return 0;
}

static int upd_hash_file(const char *path, int require_fself, uint64_t *out_size, uint8_t out_sha[32])
{
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    VcfgSha256Ctx ctx;
    vcfg_sha256_init(&ctx);
    uint8_t buf[32768];
    uint64_t total = 0;
    uint8_t head[8];
    size_t head_got = 0;
    for (;;) {
        size_t nr = fread(buf, 1, sizeof(buf), f);
        if (nr > 0) {
            if (head_got < 8) {
                size_t take = 8 - head_got;
                if (take > nr) take = nr;
                memcpy(head + head_got, buf, take);
                head_got += take;
            }
            vcfg_sha256_update(&ctx, buf, nr);
            total += (uint64_t)nr;
            if (total > VCFG_UPD_MAX_BLOB) { fclose(f); return -2; }
        }
        if (nr < sizeof(buf)) {
            if (ferror(f)) { fclose(f); return -1; }
            break;
        }
    }
    fclose(f);
    if (require_fself) {
        if (head_got < 8 || memcmp(head, k_fself_magic, 8) != 0) return -3;
    }
    vcfg_sha256_final(&ctx, out_sha);
    if (out_size) *out_size = total;
    return 0;
}

static int upd_file_matches_spec(const char *path, const VcfgUpdFileSpec *spec, int require_fself)
{
    uint64_t sz = 0;
    uint8_t dg[32];
    if (upd_hash_file(path, require_fself, &sz, dg) != 0) return 0;
    return sz == spec->size && memcmp(dg, spec->sha256, 32) == 0;
}

static int upd_copy_file(const VcfgUpdateOps *ops, const char *src, const char *dst, uint64_t expected_size)
{
    if (expected_size < VCFG_UPD_MIN_BLOB || expected_size > VCFG_UPD_MAX_BLOB)
        return VCFG_UPD_ERR_TOO_LARGE;
    if (upd_write_limit(ops, dst, (size_t)expected_size)) return VCFG_UPD_ERR_DISK_FULL;
    FILE *in = fopen(src, "rb");
    if (!in) return VCFG_UPD_ERR_FS;
    FILE *out = fopen(dst, "wb");
    if (!out) {
        int e = errno;
        fclose(in);
        return (e == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
    }
    uint8_t buf[32768];
    uint64_t copied = 0;
    int rc = 0;
    for (;;) {
        size_t nr = fread(buf, 1, sizeof(buf), in);
        if (nr > 0) {
            if ((uint64_t)nr > expected_size - copied) {
                rc = VCFG_UPD_ERR_TOO_LARGE;
                break;
            }
            if (fwrite(buf, 1, nr, out) != nr) {
                rc = (errno == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
                break;
            }
            copied += (uint64_t)nr;
        }
        if (nr < sizeof(buf)) {
            if (ferror(in)) rc = VCFG_UPD_ERR_FS;
            break;
        }
    }
    if (rc == 0 && upd_flush_file(out) != 0) rc = (errno == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
    fclose(in);
    if (fclose(out) != 0 && rc == 0) rc = (errno == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
    if (rc != 0 || copied != expected_size) {
        remove(dst);
        return rc != 0 ? rc : VCFG_UPD_ERR_FS;
    }
    return 0;
}

static int upd_file_index(const char *name)
{
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        if (strcmp(name, k_vcfg_upd_files[i]) == 0) return i;
    }
    return -1;
}

static int upd_version_valid(const char *v)
{
    if (!v || !v[0]) return 0;
    size_t n = 0;
    for (; v[n]; n++) {
        char c = v[n];
        if (!((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') ||
              (c >= 'a' && c <= 'z') || c == '.' || c == '_' || c == '-'))
            return 0;
    }
    return n >= 1 && n < 32;
}

// ---- strict JSON parser for manifest.json ----
typedef struct {
    const char *s;
    size_t len;
    size_t pos;
} JsonCur;

static void j_ws(JsonCur *c)
{
    while (c->pos < c->len) {
        char ch = c->s[c->pos];
        if (ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n') c->pos++;
        else break;
    }
}

static int j_expect(JsonCur *c, char ch)
{
    j_ws(c);
    if (c->pos >= c->len || c->s[c->pos] != ch) return -1;
    c->pos++;
    return 0;
}

static int j_put_utf8(char *out, size_t cap, size_t *on, uint32_t cp)
{
    if (cp == 0 || cp < 0x20 || (cp >= 0xD800u && cp <= 0xDFFFu)) return -1; // forbid control chars & UTF-16 surrogates
    if (cp < 0x80) {
        if (*on + 1 >= cap) return -1;
        out[(*on)++] = (char)cp;
    } else if (cp < 0x800) {
        if (*on + 2 >= cap) return -1;
        out[(*on)++] = (char)(0xC0u | (cp >> 6));
        out[(*on)++] = (char)(0x80u | (cp & 0x3Fu));
    } else if (cp < 0x10000) {
        if (*on + 3 >= cap) return -1;
        out[(*on)++] = (char)(0xE0u | (cp >> 12));
        out[(*on)++] = (char)(0x80u | ((cp >> 6) & 0x3Fu));
        out[(*on)++] = (char)(0x80u | (cp & 0x3Fu));
    } else {
        return -1;
    }
    return 0;
}

static int j_string(JsonCur *c, char *out, size_t cap)
{
    if (!out || cap == 0) return -1;
    j_ws(c);
    if (c->pos >= c->len || c->s[c->pos] != '"') return -1;
    c->pos++;
    size_t on = 0;
    while (c->pos < c->len) {
        unsigned char ch = (unsigned char)c->s[c->pos++];
        if (ch == '"') {
            out[on] = 0;
            return 0;
        }
        if (ch < 0x20) return -1;
        if (ch == '\\') {
            if (c->pos >= c->len) return -1;
            char e = c->s[c->pos++];
            if (e == '"' || e == '\\' || e == '/') {
                if (on + 1 >= cap) return -1;
                out[on++] = e;
            } else if (e == 'u') {
                if (c->pos + 4 > c->len) return -1;
                uint32_t cp = 0;
                for (int k = 0; k < 4; k++) {
                    int v = vcfg_hex_nibble(c->s[c->pos++]);
                    if (v < 0) return -1;
                    cp = (cp << 4) | (uint32_t)v;
                }
                if (j_put_utf8(out, cap, &on, cp) != 0) return -1;
            } else {
                return -1;
            }
        } else {
            if (on + 1 >= cap) return -1;
            out[on++] = (char)ch;
        }
    }
    return -1;
}

static int j_u64(JsonCur *c, uint64_t *out)
{
    j_ws(c);
    if (c->pos >= c->len) return -1;
    if (c->s[c->pos] < '0' || c->s[c->pos] > '9') return -1;
    uint64_t v = 0;
    size_t start = c->pos;
    if (c->s[c->pos] == '0' && c->pos + 1 < c->len && c->s[c->pos + 1] >= '0' && c->s[c->pos + 1] <= '9')
        return -1; // no leading zeros in JSON
    while (c->pos < c->len && c->s[c->pos] >= '0' && c->s[c->pos] <= '9') {
        uint64_t d = (uint64_t)(c->s[c->pos++] - '0');
        if (v > (UINT64_MAX - d) / 10ull) return -1;
        v = v * 10ull + d;
    }
    if (c->pos == start) return -1;
    *out = v;
    return 0;
}

#define J_MAX_OBJ_KEYS 32

static int j_record_key(char seen[J_MAX_OBJ_KEYS][64], int *n_seen, const char *key)
{
    for (int i = 0; i < *n_seen; i++) {
        if (strcmp(seen[i], key) == 0) return -1; // duplicate key forbidden
    }
    if (*n_seen >= J_MAX_OBJ_KEYS) return -1;
    size_t kl = strlen(key);
    if (kl >= 64) return -1;
    memcpy(seen[*n_seen], key, kl + 1);
    (*n_seen)++;
    return 0;
}

static int j_skip_value(JsonCur *c, int depth);
static int j_skip_value(JsonCur *c, int depth)
{
    if (depth > 8) return -1;
    j_ws(c);
    if (c->pos >= c->len) return -1;
    char ch = c->s[c->pos];
    if (ch == '"') {
        char tmp[256];
        return j_string(c, tmp, sizeof(tmp));
    }
    if (ch == '{') {
        c->pos++;
        j_ws(c);
        if (c->pos < c->len && c->s[c->pos] == '}') { c->pos++; return 0; }
        char seen[J_MAX_OBJ_KEYS][64];
        int n_seen = 0;
        for (;;) {
            char k[64];
            if (j_string(c, k, sizeof(k)) != 0 || j_record_key(seen, &n_seen, k) != 0 ||
                j_expect(c, ':') != 0 || j_skip_value(c, depth + 1) != 0)
                return -1;
            j_ws(c);
            if (c->pos < c->len && c->s[c->pos] == ',') { c->pos++; continue; }
            return j_expect(c, '}');
        }
    }
    if (ch == '[') {
        c->pos++;
        j_ws(c);
        if (c->pos < c->len && c->s[c->pos] == ']') { c->pos++; return 0; }
        for (;;) {
            if (j_skip_value(c, depth + 1) != 0) return -1;
            j_ws(c);
            if (c->pos < c->len && c->s[c->pos] == ',') { c->pos++; continue; }
            return j_expect(c, ']');
        }
    }
    if (ch == '-' || (ch >= '0' && ch <= '9')) {
        if (ch == '-') c->pos++;
        uint64_t dummy = 0;
        return j_u64(c, &dummy);
    }
    if (c->pos + 4 <= c->len && memcmp(c->s + c->pos, "true", 4) == 0) { c->pos += 4; return 0; }
    if (c->pos + 5 <= c->len && memcmp(c->s + c->pos, "false", 5) == 0) { c->pos += 5; return 0; }
    if (c->pos + 4 <= c->len && memcmp(c->s + c->pos, "null", 4) == 0) { c->pos += 4; return 0; }
    return -1;
}

static int j_parse_file_obj(JsonCur *c, VcfgUpdFileSpec *out)
{
    memset(out, 0, sizeof(*out));
    if (j_expect(c, '{') != 0) return -1;
    int got_name = 0, got_size = 0, got_sha = 0;
    char seen[J_MAX_OBJ_KEYS][64];
    int n_seen = 0;
    for (;;) {
        char key[32];
        if (j_string(c, key, sizeof(key)) != 0 || j_record_key(seen, &n_seen, key) != 0 ||
            j_expect(c, ':') != 0)
            return -1;
        if (strcmp(key, "name") == 0) {
            if (got_name || j_string(c, out->name, sizeof(out->name)) != 0) return -1;
            got_name = 1;
        } else if (strcmp(key, "size") == 0) {
            if (got_size || j_u64(c, &out->size) != 0) return -1;
            got_size = 1;
        } else if (strcmp(key, "sha256") == 0) {
            if (got_sha || j_string(c, out->sha256_hex, sizeof(out->sha256_hex)) != 0) return -1;
            if (strlen(out->sha256_hex) != 64 ||
                vcfg_hex_to_bytes(out->sha256_hex, 64, out->sha256, 32) != 0)
                return -1;
            vcfg_sha256_to_hex(out->sha256, out->sha256_hex); // normalize lowercase
            got_sha = 1;
        } else {
            if (j_skip_value(c, 1) != 0) return -1;
        }
        j_ws(c);
        if (c->pos < c->len && c->s[c->pos] == ',') { c->pos++; continue; }
        if (j_expect(c, '}') != 0) return -1;
        break;
    }
    if (!got_name || !got_size || !got_sha) return -1;
    if (out->size < VCFG_UPD_MIN_BLOB || out->size > VCFG_UPD_MAX_BLOB) return -1;
    return 0;
}

int vcfg_update_parse_manifest(const uint8_t *json, size_t len, VcfgUpdManifest *out)
{
    if (!json || !out || len == 0 || len > VCFG_UPD_MAX_MANIFEST) return VCFG_UPD_ERR_BAD_MANIFEST;
    for (size_t i = 0; i < len; i++) {
        if (json[i] == 0) return VCFG_UPD_ERR_BAD_MANIFEST;
    }
    memset(out, 0, sizeof(*out));
    JsonCur cur = { (const char *)json, len, 0 };
    if (j_expect(&cur, '{') != 0) return VCFG_UPD_ERR_BAD_MANIFEST;

    int got_schema = 0, got_channel = 0, got_seq = 0, got_ver = 0, got_min_bld = 0, got_files = 0;
    int got_cl_en = 0, got_cl_ru = 0;
    int seen_file[VCFG_UPD_NFILES] = { 0, 0, 0 };
    char schema[32] = "";
    char seen[J_MAX_OBJ_KEYS][64];
    int n_seen = 0;

    for (;;) {
        char key[32];
        if (j_string(&cur, key, sizeof(key)) != 0 || j_record_key(seen, &n_seen, key) != 0 ||
            j_expect(&cur, ':') != 0)
            return VCFG_UPD_ERR_BAD_MANIFEST;
        if (strcmp(key, "schema") == 0) {
            if (got_schema || j_string(&cur, schema, sizeof(schema)) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_schema = 1;
        } else if (strcmp(key, "channel") == 0) {
            if (got_channel || j_string(&cur, out->channel, sizeof(out->channel)) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_channel = 1;
        } else if (strcmp(key, "seq") == 0) {
            if (got_seq || j_u64(&cur, &out->seq) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_seq = 1;
        } else if (strcmp(key, "version") == 0) {
            if (got_ver || j_string(&cur, out->version, sizeof(out->version)) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_ver = 1;
        } else if (strcmp(key, "min_launcher_build") == 0) {
            if (got_min_bld || j_u64(&cur, &out->min_launcher_build) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_min_bld = 1;
        } else if (strcmp(key, "changelog_en") == 0 || strcmp(key, "changelog") == 0) {
            if (got_cl_en || j_string(&cur, out->changelog_en, sizeof(out->changelog_en)) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_cl_en = 1;
        } else if (strcmp(key, "changelog_ru") == 0) {
            if (got_cl_ru || j_string(&cur, out->changelog_ru, sizeof(out->changelog_ru)) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_cl_ru = 1;
        } else if (strcmp(key, "files") == 0) {
            if (got_files || j_expect(&cur, '[') != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
            int cnt = 0;
            for (;;) {
                VcfgUpdFileSpec fs;
                if (j_parse_file_obj(&cur, &fs) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
                int idx = upd_file_index(fs.name);
                if (idx < 0 || seen_file[idx]) return VCFG_UPD_ERR_BAD_MANIFEST;
                seen_file[idx] = 1;
                out->files[idx] = fs;
                cnt++;
                j_ws(&cur);
                if (cur.pos < cur.len && cur.s[cur.pos] == ',') { cur.pos++; continue; }
                if (j_expect(&cur, ']') != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
                break;
            }
            if (cnt != VCFG_UPD_NFILES) return VCFG_UPD_ERR_BAD_MANIFEST;
            got_files = 1;
        } else {
            if (j_skip_value(&cur, 1) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
        }
        j_ws(&cur);
        if (cur.pos < cur.len && cur.s[cur.pos] == ',') { cur.pos++; continue; }
        if (j_expect(&cur, '}') != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
        break;
    }
    j_ws(&cur);
    if (cur.pos != cur.len) return VCFG_UPD_ERR_BAD_MANIFEST;
    if (!got_schema || strcmp(schema, "vcfg-update-v1") != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
    if (!got_channel || strcmp(out->channel, "beta") != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
    if (!got_seq || out->seq == 0) return VCFG_UPD_ERR_BAD_MANIFEST;
    if (!got_ver || !upd_version_valid(out->version)) return VCFG_UPD_ERR_BAD_MANIFEST;
    if (!got_min_bld || out->min_launcher_build == 0) return VCFG_UPD_ERR_BAD_MANIFEST;
    if (!got_files) return VCFG_UPD_ERR_BAD_MANIFEST;
    for (int i = 0; i < VCFG_UPD_NFILES; i++) if (!seen_file[i]) return VCFG_UPD_ERR_BAD_MANIFEST;
    if (!out->changelog_ru[0]) snprintf(out->changelog_ru, sizeof(out->changelog_ru), "%s", out->changelog_en);
    return VCFG_UPD_OK;
}

uint64_t vcfg_update_download_bytes(const VcfgUpdManifest *m)
{
    if (!m) return 0;
    uint64_t total = 0;
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        int dup = 0;
        for (int j = 0; j < i; j++) {
            if (m->files[i].size == m->files[j].size &&
                memcmp(m->files[i].sha256, m->files[j].sha256, 32) == 0) {
                dup = 1;
                break;
            }
        }
        if (!dup) total += m->files[i].size;
    }
    return total;
}

// ---- INI key=value helpers ----
static const char *kv_find(const char *txt, const char *key)
{
    if (!txt || !key) return NULL;
    size_t kl = strlen(key);
    for (const char *p = txt; *p; ) {
        if (strncmp(p, key, kl) == 0 && p[kl] == '=') return p + kl + 1;
        const char *nl = strchr(p, '\n');
        if (!nl) break;
        p = nl + 1;
    }
    return NULL;
}

static int kv_str(const char *txt, const char *key, char *out, size_t cap)
{
    out[0] = 0;
    const char *v = kv_find(txt, key);
    if (!v) return 0;
    size_t i = 0;
    while (v[i] && v[i] != '\r' && v[i] != '\n' && i + 1 < cap) { out[i] = v[i]; i++; }
    out[i] = 0;
    return 1;
}

static uint64_t kv_u64(const char *txt, const char *key, uint64_t def)
{
    const char *v = kv_find(txt, key);
    if (!v || *v < '0' || *v > '9') return def;
    char *end = NULL;
    errno = 0;
    unsigned long long r = strtoull(v, &end, 10);
    return (end != v && errno == 0) ? (uint64_t)r : def;
}

static int kv_filespec(const char *txt, const char *key, const char *fname, VcfgUpdFileSpec *out)
{
    memset(out, 0, sizeof(*out));
    snprintf(out->name, sizeof(out->name), "%s", fname);
    char val[128];
    if (!kv_str(txt, key, val, sizeof(val))) return 0;
    char *col = strchr(val, ':');
    if (!col || col == val) return 0;
    *col = 0;
    char *end = NULL;
    errno = 0;
    unsigned long long sz = strtoull(val, &end, 10);
    if (end == val || *end != 0 || errno != 0 || sz < VCFG_UPD_MIN_BLOB || sz > VCFG_UPD_MAX_BLOB) return 0;
    const char *hx = col + 1;
    if (strlen(hx) != 64 || vcfg_hex_to_bytes(hx, 64, out->sha256, 32) != 0) return 0;
    out->size = (uint64_t)sz;
    vcfg_sha256_to_hex(out->sha256, out->sha256_hex);
    return 1;
}

// ---- state persistence ----
int vcfg_update_is_bad_seq(const VcfgUpdState *st, uint64_t seq)
{
    if (!st || seq == 0) return 0;
    for (int i = 0; i < st->n_bad_seqs && i < VCFG_UPD_MAX_BAD_SEQS; i++) {
        if (st->bad_seqs[i] == seq) return 1;
    }
    return 0;
}

void vcfg_update_add_bad_seq(VcfgUpdState *st, uint64_t seq)
{
    if (!st || seq == 0 || vcfg_update_is_bad_seq(st, seq)) return;
    if (st->n_bad_seqs < VCFG_UPD_MAX_BAD_SEQS) {
        st->bad_seqs[st->n_bad_seqs++] = seq;
    } else {
        memmove(&st->bad_seqs[0], &st->bad_seqs[1], sizeof(st->bad_seqs[0]) * (VCFG_UPD_MAX_BAD_SEQS - 1));
        st->bad_seqs[VCFG_UPD_MAX_BAD_SEQS - 1] = seq;
    }
}

int vcfg_update_load_state(const char *cfg_dir, VcfgUpdState *st)
{
    memset(st, 0, sizeof(*st));
    char p[256];
    if (upd_path_join2(p, sizeof(p), cfg_dir, UPD_STATE_FILE) != 0) return 0;
    size_t n = 0;
    unsigned char *raw = upd_read_all(p, 16384, &n);
    if (!raw) return 0;
    const char *t = (const char *)raw;
    st->installed_seq = kv_u64(t, "installed_seq", 0);
    kv_str(t, "installed_ver", st->installed_ver, sizeof(st->installed_ver));
    st->for_build = kv_u64(t, "for_build", 0);
    st->never_check = kv_u64(t, "never_check", 0) != 0 ? 1 : 0;

    char bads[512];
    if (kv_str(t, "bad_seqs", bads, sizeof(bads)) && bads[0]) {
        const char *q = bads;
        while (*q) {
            while (*q == ',' || *q == ' ') q++;
            if (!*q) break;
            char *end = NULL;
            errno = 0;
            unsigned long long v = strtoull(q, &end, 10);
            if (end == q) break;
            if (errno == 0 && v > 0) vcfg_update_add_bad_seq(st, (uint64_t)v);
            q = end;
        }
    }
    int all_h = 1;
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        if (!kv_filespec(t, k_vcfg_upd_files[i], k_vcfg_upd_files[i], &st->live[i])) all_h = 0;
    }
    st->has_hashes = all_h;
    free(raw);
    return 1;
}

int vcfg_update_save_state(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops, const VcfgUpdState *st)
{
    char buf[2048];
    size_t pos = 0;
    if (upd_buf_append(buf, sizeof(buf), &pos,
                       "installed_seq=%llu\ninstalled_ver=%s\nfor_build=%llu\nnever_check=%d\nbad_seqs=",
                       (unsigned long long)st->installed_seq,
                       st->installed_ver,
                       (unsigned long long)st->for_build,
                       st->never_check ? 1 : 0) != 0)
        return VCFG_UPD_ERR_FS;
    for (int i = 0; i < st->n_bad_seqs && i < VCFG_UPD_MAX_BAD_SEQS; i++) {
        if (upd_buf_append(buf, sizeof(buf), &pos, "%s%llu",
                           i ? "," : "", (unsigned long long)st->bad_seqs[i]) != 0)
            return VCFG_UPD_ERR_FS;
    }
    if (upd_buf_append(buf, sizeof(buf), &pos, "\n") != 0) return VCFG_UPD_ERR_FS;
    if (st->has_hashes && st->installed_seq > 0) {
        for (int i = 0; i < VCFG_UPD_NFILES; i++) {
            if (upd_buf_append(buf, sizeof(buf), &pos, "%s=%llu:%s\n",
                               k_vcfg_upd_files[i],
                               (unsigned long long)st->live[i].size,
                               st->live[i].sha256_hex) != 0)
                return VCFG_UPD_ERR_FS;
        }
    }
    char p[256];
    if (upd_path_join2(p, sizeof(p), env->cfg_dir, UPD_STATE_FILE) != 0) return VCFG_UPD_ERR_FS;
    return upd_write_atomic(ops, p, buf, pos);
}

int vcfg_update_active_set_ok(const VcfgUpdateEnv *env)
{
    if (!env || !env->cfg_dir || !env->plug_dir || env->launcher_build == 0) return 0;
    VcfgUpdState st;
    if (!vcfg_update_load_state(env->cfg_dir, &st)) return 0;
    if (st.installed_seq == 0 || st.installed_seq <= env->pkg_seq) return 0;
    if (st.for_build != env->launcher_build || !st.has_hashes) return 0;
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char fp[256];
        snprintf(fp, sizeof(fp), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        if (!upd_file_matches_spec(fp, &st.live[i], 1)) return 0;
    }
    return 1;
}

// ---- pending & txn serialization ----
typedef struct {
    char            phase[24]; // "SWITCHING" or "ROLLING_BACK"
    uint64_t        new_seq;
    char            new_ver[32];
    uint64_t        prev_seq;
    char            prev_ver[32];
    uint64_t        for_build;
    uint64_t        bad_seq;
    VcfgUpdFileSpec next[VCFG_UPD_NFILES];
    VcfgUpdFileSpec prev[VCFG_UPD_NFILES];
    int             has_next;
    int             has_prev;
} VcfgUpdTxn;

static int upd_write_txn(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops, const VcfgUpdTxn *tx)
{
    char buf[2048];
    size_t pos = 0;
    if (upd_buf_append(buf, sizeof(buf), &pos,
                       "phase=%s\nnew_seq=%llu\nnew_ver=%s\nprev_seq=%llu\nprev_ver=%s\n"
                       "for_build=%llu\nbad_seq=%llu\n",
                       tx->phase,
                       (unsigned long long)tx->new_seq, tx->new_ver,
                       (unsigned long long)tx->prev_seq, tx->prev_ver,
                       (unsigned long long)tx->for_build,
                       (unsigned long long)tx->bad_seq) != 0)
        return VCFG_UPD_ERR_FS;
    if (tx->has_next) {
        for (int i = 0; i < VCFG_UPD_NFILES; i++) {
            if (upd_buf_append(buf, sizeof(buf), &pos, "new_%s=%llu:%s\n",
                               k_vcfg_upd_files[i],
                               (unsigned long long)tx->next[i].size, tx->next[i].sha256_hex) != 0)
                return VCFG_UPD_ERR_FS;
        }
    }
    if (tx->has_prev) {
        for (int i = 0; i < VCFG_UPD_NFILES; i++) {
            if (upd_buf_append(buf, sizeof(buf), &pos, "prev_%s=%llu:%s\n",
                               k_vcfg_upd_files[i],
                               (unsigned long long)tx->prev[i].size, tx->prev[i].sha256_hex) != 0)
                return VCFG_UPD_ERR_FS;
        }
    }
    char p[256];
    if (upd_path_join2(p, sizeof(p), env->cfg_dir, UPD_TXN_FILE) != 0) return VCFG_UPD_ERR_FS;
    return upd_write_atomic(ops, p, buf, pos);
}

static int upd_load_txn(const char *cfg_dir, VcfgUpdTxn *tx)
{
    memset(tx, 0, sizeof(*tx));
    char p[256];
    snprintf(p, sizeof(p), "%s/" UPD_TXN_FILE, cfg_dir);
    size_t n = 0;
    unsigned char *raw = upd_read_all(p, 16384, &n);
    if (!raw) return 0;
    const char *t = (const char *)raw;
    kv_str(t, "phase", tx->phase, sizeof(tx->phase));
    tx->new_seq   = kv_u64(t, "new_seq", 0);
    kv_str(t, "new_ver", tx->new_ver, sizeof(tx->new_ver));
    tx->prev_seq  = kv_u64(t, "prev_seq", 0);
    kv_str(t, "prev_ver", tx->prev_ver, sizeof(tx->prev_ver));
    tx->for_build = kv_u64(t, "for_build", 0);
    tx->bad_seq   = kv_u64(t, "bad_seq", 0);
    int hn = 1, hp = 1;
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char k1[48], k2[48];
        snprintf(k1, sizeof(k1), "new_%s", k_vcfg_upd_files[i]);
        snprintf(k2, sizeof(k2), "prev_%s", k_vcfg_upd_files[i]);
        if (!kv_filespec(t, k1, k_vcfg_upd_files[i], &tx->next[i])) hn = 0;
        if (!kv_filespec(t, k2, k_vcfg_upd_files[i], &tx->prev[i])) hp = 0;
    }
    tx->has_next = hn;
    tx->has_prev = hp;
    free(raw);
    return 1;
}

static int upd_write_pending(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops, const VcfgUpdPending *pd)
{
    char buf[2048];
    size_t pos = 0;
    if (upd_buf_append(buf, sizeof(buf), &pos,
                       "seq=%llu\nversion=%s\nprev_seq=%llu\nprev_ver=%s\n"
                       "for_build=%llu\nattempts=%d\nmax_attempts=%d\n",
                       (unsigned long long)pd->seq, pd->version,
                       (unsigned long long)pd->prev_seq, pd->prev_ver,
                       (unsigned long long)pd->for_build,
                       pd->attempts, pd->max_attempts) != 0)
        return VCFG_UPD_ERR_FS;
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        if (upd_buf_append(buf, sizeof(buf), &pos, "prev_%s=%llu:%s\n",
                           k_vcfg_upd_files[i],
                           (unsigned long long)pd->prev[i].size, pd->prev[i].sha256_hex) != 0)
            return VCFG_UPD_ERR_FS;
    }
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        if (upd_buf_append(buf, sizeof(buf), &pos, "new_%s=%llu:%s\n",
                           k_vcfg_upd_files[i],
                           (unsigned long long)pd->next[i].size, pd->next[i].sha256_hex) != 0)
            return VCFG_UPD_ERR_FS;
    }
    char p[256];
    if (upd_path_join2(p, sizeof(p), env->cfg_dir, UPD_PENDING_FILE) != 0) return VCFG_UPD_ERR_FS;
    return upd_write_atomic(ops, p, buf, pos);
}

static int upd_load_pending(const char *cfg_dir, VcfgUpdPending *pd)
{
    memset(pd, 0, sizeof(*pd));
    char p[256];
    snprintf(p, sizeof(p), "%s/" UPD_PENDING_FILE, cfg_dir);
    size_t n = 0;
    unsigned char *raw = upd_read_all(p, 16384, &n);
    if (!raw) return 0;
    const char *t = (const char *)raw;
    pd->seq          = kv_u64(t, "seq", 0);
    kv_str(t, "version", pd->version, sizeof(pd->version));
    pd->prev_seq     = kv_u64(t, "prev_seq", 0);
    kv_str(t, "prev_ver", pd->prev_ver, sizeof(pd->prev_ver));
    pd->for_build    = kv_u64(t, "for_build", 0);
    pd->attempts     = (int)kv_u64(t, "attempts", 0);
    pd->max_attempts = (int)kv_u64(t, "max_attempts", VCFG_UPD_DEFAULT_MAX_ATTEMPT);
    if (pd->max_attempts <= 0 || pd->max_attempts > 10) pd->max_attempts = VCFG_UPD_DEFAULT_MAX_ATTEMPT;
    int ok = (pd->seq > 0 && pd->version[0] != 0);
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char k1[48], k2[48];
        snprintf(k1, sizeof(k1), "prev_%s", k_vcfg_upd_files[i]);
        snprintf(k2, sizeof(k2), "new_%s", k_vcfg_upd_files[i]);
        if (!kv_filespec(t, k1, k_vcfg_upd_files[i], &pd->prev[i])) ok = 0;
        if (!kv_filespec(t, k2, k_vcfg_upd_files[i], &pd->next[i])) ok = 0;
    }
    free(raw);
    return ok;
}

static void upd_clean_suffix(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops, const char *suffix)
{
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char fp[256];
        snprintf(fp, sizeof(fp), "%s/%s%s", env->plug_dir, k_vcfg_upd_files[i], suffix);
        if (upd_file_exists(fp)) (void)upd_unlink(ops, fp);
    }
}

// Restore complete OLD set from live/.prev using expected `prev` hashes.
// Safe to re-run after power loss at any point.
static int upd_restore_prev_files(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                                  const VcfgUpdFileSpec prev[VCFG_UPD_NFILES])
{
    // Pass 1: verify every file is recoverable (either live already matches prev, or .prev matches prev).
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char live[256], ppath[256];
        snprintf(live, sizeof(live), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        snprintf(ppath, sizeof(ppath), "%s/%s.prev", env->plug_dir, k_vcfg_upd_files[i]);
        if (upd_file_matches_spec(live, &prev[i], 1)) continue;
        if (!upd_file_matches_spec(ppath, &prev[i], 1)) return VCFG_UPD_ERR_HASH_MISMATCH;
    }
    // Pass 2: move .prev -> live (via .bad if live holds the new file).
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char live[256], ppath[256], bpath[256];
        snprintf(live, sizeof(live), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        snprintf(ppath, sizeof(ppath), "%s/%s.prev", env->plug_dir, k_vcfg_upd_files[i]);
        snprintf(bpath, sizeof(bpath), "%s/%s.bad", env->plug_dir, k_vcfg_upd_files[i]);
        if (upd_file_matches_spec(live, &prev[i], 1)) {
            if (upd_file_exists(ppath)) {
                int r = upd_unlink(ops, ppath);
                if (r == VCFG_UPD_ERR_FAULT_ABORT) return r;
            }
            if (upd_file_exists(bpath)) {
                int r = upd_unlink(ops, bpath);
                if (r == VCFG_UPD_ERR_FAULT_ABORT) return r;
            }
            continue;
        }
        if (upd_file_exists(bpath)) {
            int r = upd_unlink(ops, bpath);
            if (r == VCFG_UPD_ERR_FAULT_ABORT) return r;
        }
        if (upd_file_exists(live)) {
            int r = upd_rename_noreplace(ops, live, bpath);
            if (r != 0) return r;
        }
        int r = upd_rename_noreplace(ops, ppath, live);
        if (r != 0) return r;
        if (upd_file_exists(bpath)) {
            int u = upd_unlink(ops, bpath);
            if (u == VCFG_UPD_ERR_FAULT_ABORT) return u;
        }
    }
    // Pass 3: verify all 3 live files equal prev.
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char live[256];
        snprintf(live, sizeof(live), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        if (!upd_file_matches_spec(live, &prev[i], 1)) return VCFG_UPD_ERR_HASH_MISMATCH;
    }
    return 0;
}

static int upd_all_live_match(const VcfgUpdateEnv *env, const VcfgUpdFileSpec specs[VCFG_UPD_NFILES])
{
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char live[256];
        snprintf(live, sizeof(live), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        if (!upd_file_matches_spec(live, &specs[i], 1)) return 0;
    }
    return 1;
}

// ---- power-loss recovery ----
int vcfg_update_recover_txn(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                            char *msg_out, size_t msg_cap)
{
    if (msg_out && msg_cap) msg_out[0] = 0;
    if (!env || !env->cfg_dir || !env->plug_dir) return VCFG_UPD_REC_NONE;

    char txp[256], pdp[256];
    snprintf(txp, sizeof(txp), "%s/" UPD_TXN_FILE, env->cfg_dir);
    snprintf(pdp, sizeof(pdp), "%s/" UPD_PENDING_FILE, env->cfg_dir);

    VcfgUpdTxn tx;
    if (!upd_load_txn(env->cfg_dir, &tx)) {
        // No active transaction: just clean any orphan .stage / .bad files (and stale .prev if no pending).
        upd_clean_suffix(env, ops, ".stage");
        upd_clean_suffix(env, ops, ".bad");
        if (!upd_file_exists(pdp)) upd_clean_suffix(env, ops, ".prev");
        return VCFG_UPD_REC_NONE;
    }

    if (strcmp(tx.phase, "ROLLING_BACK") == 0) {
        VcfgUpdState st;
        vcfg_update_load_state(env->cfg_dir, &st);
        if (tx.bad_seq > 0) vcfg_update_add_bad_seq(&st, tx.bad_seq);
        int rrc = tx.has_prev ? upd_restore_prev_files(env, ops, tx.prev) : VCFG_UPD_ERR_HASH_MISMATCH;
        if (rrc == VCFG_UPD_ERR_FAULT_ABORT) return VCFG_UPD_ERR_FAULT_ABORT;
        if (rrc == 0) {
            st.installed_seq = tx.prev_seq;
            snprintf(st.installed_ver, sizeof(st.installed_ver), "%s", tx.prev_ver);
            st.for_build = tx.for_build;
            st.has_hashes = (tx.prev_seq > 0);
            if (st.has_hashes) memcpy(st.live, tx.prev, sizeof(st.live));
            int s = vcfg_update_save_state(env, ops, &st);
            if (s == VCFG_UPD_ERR_FAULT_ABORT) return s;
            if (upd_file_exists(pdp)) {
                int u = upd_unlink(ops, pdp);
                if (u == VCFG_UPD_ERR_FAULT_ABORT) return u;
            }
            upd_clean_suffix(env, ops, ".stage");
            upd_clean_suffix(env, ops, ".bad");
            int u2 = upd_unlink(ops, txp);
            if (u2 == VCFG_UPD_ERR_FAULT_ABORT) return u2;
            if (msg_out && msg_cap) snprintf(msg_out, msg_cap, "RECOVERED ROLLBACK TO %s", tx.prev_ver[0] ? tx.prev_ver : "PKG");
            return VCFG_UPD_REC_COMPLETED_ROLLBACK;
        }
        // Fallback: .prev damaged -> clear active state so launcher reinstalls PKG plugins
        st.installed_seq = 0; st.installed_ver[0] = 0; st.has_hashes = 0;
        (void)vcfg_update_save_state(env, ops, &st);
        (void)upd_unlink(ops, pdp);
        (void)upd_unlink(ops, txp);
        upd_clean_suffix(env, ops, ".stage");
        upd_clean_suffix(env, ops, ".bad");
        upd_clean_suffix(env, ops, ".prev");
        if (msg_out && msg_cap) snprintf(msg_out, msg_cap, "ROLLBACK BACKUP MISSING: PKG REINSTALL REQUIRED");
        return VCFG_UPD_REC_NEED_PKG_REINSTALL;
    }

    // phase == "SWITCHING" (or unknown):
    // If update_pending.ini was ALREADY committed AND all 3 live files match new_* -> finish commit (S6b/S6c).
    VcfgUpdPending pd;
    if (tx.has_next && upd_load_pending(env->cfg_dir, &pd) && pd.seq == tx.new_seq &&
        upd_all_live_match(env, tx.next)) {
        VcfgUpdState st;
        vcfg_update_load_state(env->cfg_dir, &st);
        st.installed_seq = tx.new_seq;
        snprintf(st.installed_ver, sizeof(st.installed_ver), "%s", tx.new_ver);
        st.for_build = tx.for_build;
        st.has_hashes = 1;
        memcpy(st.live, tx.next, sizeof(st.live));
        int s = vcfg_update_save_state(env, ops, &st);
        if (s == VCFG_UPD_ERR_FAULT_ABORT) return s;
        upd_clean_suffix(env, ops, ".stage");
        upd_clean_suffix(env, ops, ".bad");
        int u = upd_unlink(ops, txp);
        if (u == VCFG_UPD_ERR_FAULT_ABORT) return u;
        if (msg_out && msg_cap) snprintf(msg_out, msg_cap, "COMPLETED INTERRUPTED UPDATE %s", tx.new_ver);
        return VCFG_UPD_REC_COMPLETED_NEW;
    }

    // Otherwise: roll back completely to OLD set via .prev!
    int rrc = tx.has_prev ? upd_restore_prev_files(env, ops, tx.prev) : VCFG_UPD_ERR_HASH_MISMATCH;
    if (rrc == VCFG_UPD_ERR_FAULT_ABORT) return rrc;
    upd_clean_suffix(env, ops, ".stage");
    upd_clean_suffix(env, ops, ".bad");
    if (upd_file_exists(pdp)) {
        int u = upd_unlink(ops, pdp);
        if (u == VCFG_UPD_ERR_FAULT_ABORT) return u;
    }
    if (rrc == 0) {
        int u = upd_unlink(ops, txp);
        if (u == VCFG_UPD_ERR_FAULT_ABORT) return u;
        if (msg_out && msg_cap) snprintf(msg_out, msg_cap, "RECOVERED PREVIOUS PLUGINS AFTER POWER LOSS");
        return VCFG_UPD_REC_ROLLED_BACK_OLD;
    }

    // Unrecoverable .prev: reset state so launcher installs PKG plugins.
    VcfgUpdState st;
    vcfg_update_load_state(env->cfg_dir, &st);
    st.installed_seq = 0; st.installed_ver[0] = 0; st.has_hashes = 0;
    (void)vcfg_update_save_state(env, ops, &st);
    (void)upd_unlink(ops, txp);
    upd_clean_suffix(env, ops, ".prev");
    if (msg_out && msg_cap) snprintf(msg_out, msg_cap, "INTERRUPTED UPDATE: PKG REINSTALL REQUIRED");
    return VCFG_UPD_REC_NEED_PKG_REINSTALL;
}

// ---- log-based boot confirmation & crash detection ----
// Exact version token match in a plugin file header (matches launcher/src/main.c:2610 pack_head_other_version).
static int head_has_version_exact(const char *head, size_t n, const char *target_ver)
{
    if (!head || !target_ver || !target_ver[0]) return 0;
    size_t tl = strlen(target_ver);
    for (size_t i = 0; i + 9 <= n; i++) {
        if (memcmp(head + i, "version", 7) != 0) continue;
        if (i && ((head[i - 1] >= 'a' && head[i - 1] <= 'z') ||
                  (head[i - 1] >= 'A' && head[i - 1] <= 'Z') || head[i - 1] == '_'))
            continue;
        size_t p = i + 7;
        if (head[p] == '=') p++;
        else if (head[p] == ':' && p + 1 < n && head[p + 1] == ' ') p += 2;
        else continue;
        size_t q = p;
        while (q < n && (unsigned char)head[q] > ' ') q++;
        if (q - p == tl && memcmp(head + p, target_ver, tl) == 0) return 1;
    }
    return 0;
}

static int file_is_crash_for_version(const char *path, const char *ver)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    char head[1024];
    size_t n = fread(head, 1, sizeof(head) - 1, f);
    fclose(f);
    head[n] = 0;
    const char *b = strstr(head, "BUILD: version=");
    if (!b) return 0;
    return head_has_version_exact(b + 7, n - (size_t)(b + 7 - head), ver);
}

static int file_is_proof_for_version(const char *path, const char *name, const char *ver)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    char head[1024];
    size_t n = fread(head, 1, sizeof(head) - 1, f);
    fclose(f);
    head[n] = 0;
    if (strncmp(name, "vcfg_ver_CUSA", 13) == 0) {
        while (n > 0 && (head[n - 1] == '\n' || head[n - 1] == '\r' || head[n - 1] == ' ')) head[--n] = 0;
        return strcmp(head, ver) == 0;
    }
    return head_has_version_exact(head, n, ver);
}

static void upd_scan_proof_and_crash(const char *cfg_dir, const char *ver, int *out_crash, int *out_proof)
{
    *out_crash = 0;
    *out_proof = 0;
#ifdef _WIN32
    char pat[300];
    if (upd_path_join2(pat, sizeof(pat), cfg_dir, "*") != 0) return;
    struct _finddata_t fd;
    intptr_t h = _findfirst(pat, &fd);
    if (h == -1) return;
    do {
        const char *nm = fd.name;
        if (nm[0] == '.') continue;
        size_t l = strlen(nm);
        char fp[320];
        if (upd_path_join2(fp, sizeof(fp), cfg_dir, nm) != 0) continue;
        if (strncmp(nm, "crash-CUSA", 10) == 0 && l > 4 && strcmp(nm + l - 4, ".txt") == 0 &&
            strstr(nm, ".prev.") == NULL) {
            if (file_is_crash_for_version(fp, ver)) *out_crash = 1;
        } else if ((strncmp(nm, "trace-CUSA", 10) == 0 || strncmp(nm, "boot-CUSA", 9) == 0) &&
                   l > 4 && strcmp(nm + l - 4, ".txt") == 0 && strstr(nm, ".prev.") == NULL) {
            if (file_is_proof_for_version(fp, nm, ver)) *out_proof = 1;
        } else if (strncmp(nm, "vcfg_ver_CUSA", 13) == 0) {
            if (file_is_proof_for_version(fp, nm, ver)) *out_proof = 1;
        }
    } while (_findnext(h, &fd) == 0);
    _findclose(h);
#else
    DIR *d = opendir(cfg_dir);
    if (!d) return;
    struct dirent *e;
    while ((e = readdir(d)) != NULL) {
        const char *nm = e->d_name;
        if (nm[0] == '.') continue;
        size_t l = strlen(nm);
        char fp[320];
        if (upd_path_join2(fp, sizeof(fp), cfg_dir, nm) != 0) continue;
        if (strncmp(nm, "crash-CUSA", 10) == 0 && l > 4 && strcmp(nm + l - 4, ".txt") == 0 &&
            strstr(nm, ".prev.") == NULL) {
            if (file_is_crash_for_version(fp, ver)) *out_crash = 1;
        } else if ((strncmp(nm, "trace-CUSA", 10) == 0 || strncmp(nm, "boot-CUSA", 9) == 0) &&
                   l > 4 && strcmp(nm + l - 4, ".txt") == 0 && strstr(nm, ".prev.") == NULL) {
            if (file_is_proof_for_version(fp, nm, ver)) *out_proof = 1;
        } else if (strncmp(nm, "vcfg_ver_CUSA", 13) == 0) {
            if (file_is_proof_for_version(fp, nm, ver)) *out_proof = 1;
        }
    }
    closedir(d);
#endif
}

static int upd_execute_rollback(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                                const VcfgUpdPending *pd, int crash_reason)
{
    VcfgUpdTxn tx;
    memset(&tx, 0, sizeof(tx));
    snprintf(tx.phase, sizeof(tx.phase), "ROLLING_BACK");
    tx.new_seq   = pd->seq;
    snprintf(tx.new_ver, sizeof(tx.new_ver), "%s", pd->version);
    tx.prev_seq  = pd->prev_seq;
    snprintf(tx.prev_ver, sizeof(tx.prev_ver), "%s", pd->prev_ver);
    tx.for_build = pd->for_build;
    tx.bad_seq   = pd->seq;
    tx.has_prev  = 1;
    memcpy(tx.prev, pd->prev, sizeof(tx.prev));

    int wr = upd_write_txn(env, ops, &tx);
    if (wr != 0) return wr;

    VcfgUpdState st;
    vcfg_update_load_state(env->cfg_dir, &st);
    vcfg_update_add_bad_seq(&st, pd->seq);

    int rrc = upd_restore_prev_files(env, ops, pd->prev);
    if (rrc == VCFG_UPD_ERR_FAULT_ABORT) return rrc;

    char pdp[256], txp[256];
    snprintf(pdp, sizeof(pdp), "%s/" UPD_PENDING_FILE, env->cfg_dir);
    snprintf(txp, sizeof(txp), "%s/" UPD_TXN_FILE, env->cfg_dir);

    if (rrc != 0) {
        st.installed_seq = 0;
        st.installed_ver[0] = 0;
        st.has_hashes = 0;
        int sr = vcfg_update_save_state(env, ops, &st);
        if (sr == VCFG_UPD_ERR_FAULT_ABORT) return sr;
        int u1 = upd_unlink(ops, pdp);
        if (u1 == VCFG_UPD_ERR_FAULT_ABORT) return u1;
        int u2 = upd_unlink(ops, txp);
        if (u2 == VCFG_UPD_ERR_FAULT_ABORT) return u2;
        upd_clean_suffix(env, ops, ".prev");
        upd_clean_suffix(env, ops, ".bad");
        return VCFG_UPD_PEND_NEED_PKG_REINSTALL;
    }

    st.installed_seq = pd->prev_seq;
    snprintf(st.installed_ver, sizeof(st.installed_ver), "%s", pd->prev_ver);
    st.for_build = pd->for_build;
    st.has_hashes = (pd->prev_seq > 0);
    if (st.has_hashes) memcpy(st.live, pd->prev, sizeof(st.live));

    int sr = vcfg_update_save_state(env, ops, &st);
    if (sr == VCFG_UPD_ERR_FAULT_ABORT) return sr;
    int u1 = upd_unlink(ops, pdp);
    if (u1 == VCFG_UPD_ERR_FAULT_ABORT) return u1;
    int u2 = upd_unlink(ops, txp);
    if (u2 == VCFG_UPD_ERR_FAULT_ABORT) return u2;
    upd_clean_suffix(env, ops, ".bad");
    return crash_reason ? VCFG_UPD_PEND_ROLLED_BACK_CRASH : VCFG_UPD_PEND_ROLLED_BACK_TIMEOUT;
}

int vcfg_update_check_pending(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                              char *ver_out, size_t ver_cap)
{
    if (ver_out && ver_cap) ver_out[0] = 0;
    if (!env || !env->cfg_dir || !env->plug_dir) return VCFG_UPD_PEND_NONE;

    VcfgUpdPending pd;
    if (!upd_load_pending(env->cfg_dir, &pd)) return VCFG_UPD_PEND_NONE;

    char pdp[256];
    snprintf(pdp, sizeof(pdp), "%s/" UPD_PENDING_FILE, env->cfg_dir);

    // A newer launcher PKG supersedes an older PKG's pending update.
    if (env->launcher_build != 0 && pd.for_build != env->launcher_build) {
        (void)upd_unlink(ops, pdp);
        upd_clean_suffix(env, ops, ".prev");
        upd_clean_suffix(env, ops, ".stage");
        upd_clean_suffix(env, ops, ".bad");
        return VCFG_UPD_PEND_CLEARED_NEW_PKG;
    }

    int has_crash = 0, has_proof = 0;
    upd_scan_proof_and_crash(env->cfg_dir, pd.version, &has_crash, &has_proof);

    // Crash ALWAYS overrides proof!
    if (has_crash) {
        if (ver_out && ver_cap) snprintf(ver_out, ver_cap, "%s", pd.prev_ver[0] ? pd.prev_ver : "PKG");
        return upd_execute_rollback(env, ops, &pd, 1);
    }

    if (has_proof) {
        if (ver_out && ver_cap) snprintf(ver_out, ver_cap, "%s", pd.version);
        int u = upd_unlink(ops, pdp);
        if (u == VCFG_UPD_ERR_FAULT_ABORT) return u;
        upd_clean_suffix(env, ops, ".prev");
        return VCFG_UPD_PEND_CONFIRMED;
    }

    pd.attempts++;
    if (pd.attempts >= pd.max_attempts) {
        if (ver_out && ver_cap) snprintf(ver_out, ver_cap, "%s", pd.prev_ver[0] ? pd.prev_ver : "PKG");
        return upd_execute_rollback(env, ops, &pd, 0);
    }

    int wr = upd_write_pending(env, ops, &pd);
    if (wr == VCFG_UPD_ERR_FAULT_ABORT) return wr;
    if (ver_out && ver_cap) snprintf(ver_out, ver_cap, "%s", pd.version);
    return VCFG_UPD_PEND_WAITING;
}

// ---- built-in privacy-strict HTTP/1.1 GET ----
static int ascii_starts_ci(const char *s, const char *pfx)
{
    while (*pfx) {
        if (tolower((unsigned char)*s) != tolower((unsigned char)*pfx)) return 0;
        s++; pfx++;
    }
    return 1;
}

#ifdef _WIN32
static int upd_wsa_ready = 0;
static void upd_net_init(void)
{
    if (!upd_wsa_ready) {
        WSADATA wsa;
        if (WSAStartup(MAKEWORD(2, 2), &wsa) == 0) upd_wsa_ready = 1;
    }
}
static int upd_sock_wouldblock(void)
{
    int e = WSAGetLastError();
    return e == WSAEWOULDBLOCK || e == WSAEINPROGRESS || e == WSAEINTR;
}
#else
static void upd_net_init(void) {}
static int upd_sock_wouldblock(void)
{
    return errno == EAGAIN || errno == EINPROGRESS || errno == EINTR
#ifdef EWOULDBLOCK
        || errno == EWOULDBLOCK
#endif
        ;
}
#endif

static int upd_http_token_safe(const char *s)
{
    if (!s || !s[0]) return 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        if (*p <= 0x20 || *p >= 0x7F) return 0;
    }
    return 1;
}

void vcfg_update_http_parser_init(VcfgHttpParser *p, size_t max_bytes,
                                  VcfgUpdHttpWriteCb write_cb, void *write_ud)
{
    memset(p, 0, sizeof(*p));
    p->max_bytes = max_bytes;
    p->write_cb = write_cb;
    p->write_ud = write_ud;
}

int vcfg_update_http_parser_feed(VcfgHttpParser *p, const uint8_t *data, size_t len)
{
    if (!p || (!data && len > 0) || !p->write_cb) return VCFG_UPD_ERR_NET;
    size_t off = 0;
    if (!p->got_hdr) {
        size_t body_off = 0;
        while (off < len && !p->got_hdr) {
            if (data[off] == 0) return VCFG_UPD_ERR_HTTP; // forbid NUL byte in HTTP headers
            if (p->hlen >= sizeof(p->hbuf) - 1) return VCFG_UPD_ERR_HTTP;
            p->hbuf[p->hlen++] = (char)data[off++];
            if (p->hlen >= 4 && p->hbuf[p->hlen - 4] == '\r' && p->hbuf[p->hlen - 3] == '\n' &&
                p->hbuf[p->hlen - 2] == '\r' && p->hbuf[p->hlen - 1] == '\n') {
                p->got_hdr = 1;
                body_off = off;
                p->hbuf[p->hlen] = 0;
            }
        }
        if (!p->got_hdr) return VCFG_UPD_OK;

        // Validate HTTP/1.x 200 status line (rejects 1xx, 201-299, 3xx redirects, 4xx, 5xx)
        if (!(strncmp(p->hbuf, "HTTP/1.1 200", 12) == 0 || strncmp(p->hbuf, "HTTP/1.0 200", 12) == 0) ||
            (p->hbuf[12] != ' ' && p->hbuf[12] != '\r')) {
            return VCFG_UPD_ERR_HTTP;
        }
        // Parse headers
        const char *q = strstr(p->hbuf, "\r\n");
        while (q) {
            q += 2;
            if (q[0] == '\r' && q[1] == '\n') break;
            const char *e = strstr(q, "\r\n");
            if (!e) return VCFG_UPD_ERR_HTTP;
            if (ascii_starts_ci(q, "Transfer-Encoding:")) {
                // Reject chunked/non-identity transfer encoding for static files
                return VCFG_UPD_ERR_HTTP;
            }
            if (ascii_starts_ci(q, "Content-Encoding:")) {
                const char *v = q + 17;
                while (v < e && (*v == ' ' || *v == '\t')) v++;
                const char *ve = e;
                while (ve > v && (ve[-1] == ' ' || ve[-1] == '\t')) ve--;
                if (!((size_t)(ve - v) == 8 && ascii_starts_ci(v, "identity")))
                    return VCFG_UPD_ERR_HTTP;
            }
            if (ascii_starts_ci(q, "Content-Length:")) {
                if (p->has_cl) return VCFG_UPD_ERR_HTTP; // reject duplicate Content-Length
                const char *v = q + 15;
                while (v < e && (*v == ' ' || *v == '\t')) v++;
                if (v >= e || *v < '0' || *v > '9') return VCFG_UPD_ERR_HTTP;
                uint64_t cl = 0;
                while (v < e && *v >= '0' && *v <= '9') {
                    uint64_t d = (uint64_t)(*v++ - '0');
                    if (cl > (UINT64_MAX - d) / 10ull) return VCFG_UPD_ERR_TOO_LARGE;
                    cl = cl * 10ull + d;
                }
                while (v < e && (*v == ' ' || *v == '\t')) v++;
                if (v != e) return VCFG_UPD_ERR_HTTP; // reject trailing non-digit garbage
                if (cl > (uint64_t)p->max_bytes) return VCFG_UPD_ERR_TOO_LARGE;
                p->has_cl = 1;
                p->content_length = cl;
            }
            q = e;
        }
        off = body_off;
    }
    if (p->got_hdr && off < len) {
        size_t chunk = len - off;
        if (chunk > p->max_bytes - p->body_got) return VCFG_UPD_ERR_TOO_LARGE;
        if (p->has_cl && (uint64_t)chunk > p->content_length - (uint64_t)p->body_got)
            return VCFG_UPD_ERR_TOO_LARGE;
        int wrc = p->write_cb(p->write_ud, data + off, chunk);
        if (wrc != 0) return wrc;
        p->body_got += chunk;
    }
    return VCFG_UPD_OK;
}

int vcfg_update_http_parser_finish(const VcfgHttpParser *p)
{
    if (!p || !p->got_hdr) return VCFG_UPD_ERR_NET;
    if (p->has_cl && (uint64_t)p->body_got != p->content_length) return VCFG_UPD_ERR_TRUNCATED;
    return VCFG_UPD_OK;
}

int vcfg_update_http_get_builtin(void *ctx, const char *host, int port, const char *path,
                                 size_t max_bytes, int timeout_sec,
                                 VcfgUpdHttpWriteCb write_cb, void *write_ud,
                                 size_t *out_bytes)
{
    (void)ctx;
    if (out_bytes) *out_bytes = 0;
    if (!upd_http_token_safe(host) || !upd_http_token_safe(path) || path[0] != '/' || !write_cb)
        return VCFG_UPD_ERR_NET;
    if (port <= 0 || port > 65535) port = 80;
    upd_net_init();

#ifdef _WIN32
    SOCKET s = socket(AF_INET, SOCK_STREAM, 0);
    if (s == INVALID_SOCKET) return VCFG_UPD_ERR_NET;
    u_long nb = 1;
    ioctlsocket(s, FIONBIO, &nb);
#else
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return VCFG_UPD_ERR_NET;
#  ifdef SO_NOSIGPIPE
    { int one = 1; setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one)); }
#  endif
    { int fl = fcntl(s, F_GETFL, 0); if (fl >= 0) fcntl(s, F_SETFL, fl | O_NONBLOCK); }
#endif

    struct sockaddr_in sa;
    memset(&sa, 0, sizeof(sa));
#if defined(__PS4__) || defined(__FreeBSD__) || defined(__APPLE__)
    sa.sin_len = sizeof(sa);
#endif
    sa.sin_family = AF_INET;
    sa.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host, &sa.sin_addr) != 1) {
#ifdef _WIN32
        closesocket(s);
#else
        close(s);
#endif
        return VCFG_UPD_ERR_NET;
    }

    uint64_t eff_to_ms = (uint64_t)(timeout_sec > 0 ? timeout_sec : 15) * 1000ull;
    uint64_t conn_ms = eff_to_ms < 2500ull ? eff_to_ms : 2500ull;

    int crc = connect(s, (struct sockaddr *)&sa, sizeof(sa));
    if (crc != 0) {
        if (!upd_sock_wouldblock()) {
#ifdef _WIN32
            closesocket(s);
#else
            close(s);
#endif
            return VCFG_UPD_ERR_NET;
        }
        fd_set wfds, efds;
        FD_ZERO(&wfds); FD_ZERO(&efds);
        FD_SET(s, &wfds); FD_SET(s, &efds);
        struct timeval tv;
        tv.tv_sec = (long)(conn_ms / 1000ull);
        tv.tv_usec = (long)((conn_ms % 1000ull) * 1000ull);
#ifdef _WIN32
        int sr = select(0, NULL, &wfds, &efds, &tv);
#else
        int sr = select(s + 1, NULL, &wfds, &efds, &tv);
#endif
        int so_err = 0;
        socklen_t slen = sizeof(so_err);
        if (sr <= 0 || FD_ISSET(s, &efds) ||
            getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&so_err, &slen) != 0 || so_err != 0) {
#ifdef _WIN32
            closesocket(s);
#else
            close(s);
#endif
            return VCFG_UPD_ERR_NET;
        }
    }

    // Privacy invariant: ONLY GET path, Host, Connection: close. No User-Agent, no IDs, no versions.
    char req[512];
    int rlen;
    if (port == 80) {
        rlen = snprintf(req, sizeof(req),
                        "GET %s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n",
                        path, host);
    } else {
        rlen = snprintf(req, sizeof(req),
                        "GET %s HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n",
                        path, host, port);
    }
    if (rlen <= 0 || (size_t)rlen >= sizeof(req)) {
#ifdef _WIN32
        closesocket(s);
#else
        close(s);
#endif
        return VCFG_UPD_ERR_NET;
    }

    uint64_t deadline = upd_now_ms() + eff_to_ms;
    size_t sent = 0;
    while (sent < (size_t)rlen) {
        if (upd_now_ms() >= deadline) {
#ifdef _WIN32
            closesocket(s);
#else
            close(s);
#endif
            return VCFG_UPD_ERR_NET;
        }
        int sflags = 0;
#ifdef MSG_NOSIGNAL
        sflags |= MSG_NOSIGNAL;
#endif
        int nw = (int)send(s, req + sent, (int)((size_t)rlen - sent), sflags);
        if (nw > 0) { sent += (size_t)nw; continue; }
        if (nw == 0 || !upd_sock_wouldblock() || upd_now_ms() >= deadline) {
#ifdef _WIN32
            closesocket(s);
#else
            close(s);
#endif
            return VCFG_UPD_ERR_NET;
        }
        uint64_t now = upd_now_ms();
        uint64_t rem = (deadline > now) ? (deadline - now) : 0;
        if (rem > 500ull) rem = 500ull;
        fd_set wfds; FD_ZERO(&wfds); FD_SET(s, &wfds);
        struct timeval tv;
        tv.tv_sec = (long)(rem / 1000ull);
        tv.tv_usec = (long)((rem % 1000ull) * 1000ull);
#ifdef _WIN32
        (void)select(0, NULL, &wfds, NULL, &tv);
#else
        (void)select(s + 1, NULL, &wfds, NULL, &tv);
#endif
    }

    VcfgHttpParser parser;
    vcfg_update_http_parser_init(&parser, max_bytes, write_cb, write_ud);
    int rc = VCFG_UPD_OK;
    uint8_t rbuf[16384];

    for (;;) {
        if (upd_now_ms() >= deadline) {
            rc = parser.got_hdr ? VCFG_UPD_ERR_TRUNCATED : VCFG_UPD_ERR_NET;
            break;
        }
        int nr = (int)recv(s, (char *)rbuf, (int)sizeof(rbuf), 0);
        if (nr > 0) {
            rc = vcfg_update_http_parser_feed(&parser, rbuf, (size_t)nr);
            if (rc != VCFG_UPD_OK) break;
            continue;
        }
        if (nr == 0) break;
        if (!upd_sock_wouldblock() || upd_now_ms() >= deadline) {
            rc = parser.got_hdr ? VCFG_UPD_ERR_TRUNCATED : VCFG_UPD_ERR_NET;
            break;
        }
        uint64_t now = upd_now_ms();
        uint64_t rem = (deadline > now) ? (deadline - now) : 0;
        if (rem == 0) {
            rc = parser.got_hdr ? VCFG_UPD_ERR_TRUNCATED : VCFG_UPD_ERR_NET;
            break;
        }
        if (rem > 250ull) rem = 250ull;
        fd_set rfds; FD_ZERO(&rfds); FD_SET(s, &rfds);
        struct timeval tv;
        tv.tv_sec = (long)(rem / 1000ull);
        tv.tv_usec = (long)((rem % 1000ull) * 1000ull);
#ifdef _WIN32
        (void)select(0, &rfds, NULL, NULL, &tv);
#else
        (void)select(s + 1, &rfds, NULL, NULL, &tv);
#endif
    }

#ifdef _WIN32
    closesocket(s);
#else
    close(s);
#endif

    if (rc != VCFG_UPD_OK) return rc;
    rc = vcfg_update_http_parser_finish(&parser);
    if (rc != VCFG_UPD_OK) return rc;
    if (out_bytes) *out_bytes = parser.body_got;
    return VCFG_UPD_OK;
}

typedef struct {
    uint8_t *buf;
    size_t   cap;
    size_t   len;
} MemSink;

static int mem_sink_cb(void *ud, const uint8_t *data, size_t len)
{
    MemSink *m = (MemSink *)ud;
    if (len > m->cap - m->len) return VCFG_UPD_ERR_TOO_LARGE;
    memcpy(m->buf + m->len, data, len);
    m->len += len;
    return 0;
}

static int upd_http_get(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                        const char *rel_path, size_t max_bytes, int timeout_sec,
                        VcfgUpdHttpWriteCb write_cb, void *write_ud, size_t *out_bytes)
{
    char full[320];
    int fn = snprintf(full, sizeof(full), "%s%s", env->base_path ? env->base_path : "/vcfg/beta", rel_path);
    if (fn <= 0 || (size_t)fn >= sizeof(full)) return VCFG_UPD_ERR_NET;
    if (ops && ops->http_timeout_override_sec > 0) timeout_sec = ops->http_timeout_override_sec;
    if (ops && ops->http_get) {
        return ops->http_get(ops->ctx, env->host, env->port, full, max_bytes, timeout_sec,
                             write_cb, write_ud, out_bytes);
    }
    return vcfg_update_http_get_builtin(NULL, env->host, env->port, full, max_bytes, timeout_sec,
                                        write_cb, write_ud, out_bytes);
}

// ---- remote manifest check (no writes to plugins) ----
int vcfg_update_check_remote(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                             int dev_active, VcfgUpdManifest *out_manifest,
                             int *out_key_slot)
{
    if (out_key_slot) *out_key_slot = -1;
    if (!env || !env->host || !env->host[0] || !out_manifest) return VCFG_UPD_ERR_NET;
    if (dev_active) return VCFG_UPD_DEV_ACTIVE;

    // Fail closed BEFORE making any network request if verifier or compiled-in keys are absent.
    if (!(ops && ops->verify_sig)) {
        if (!vcfg_ed25519_is_available()) return VCFG_UPD_ERR_NO_CRYPTO;
    }
    if (vcfg_ed25519_key_is_zero(env->pk_primary) && vcfg_ed25519_key_is_zero(env->pk_next))
        return VCFG_UPD_ERR_UNCONFIGURED_KEY;

    upd_progress(ops, 0, 0, 2);

    uint8_t *mbuf = (uint8_t *)malloc(VCFG_UPD_MAX_MANIFEST);
    if (!mbuf) return VCFG_UPD_ERR_FS;
    MemSink ms = { mbuf, VCFG_UPD_MAX_MANIFEST, 0 };
    size_t mlen = 0;
    int rc = upd_http_get(env, ops, "/manifest.json", VCFG_UPD_MAX_MANIFEST, 10, mem_sink_cb, &ms, &mlen);
    if (rc != VCFG_UPD_OK) { free(mbuf); return rc; }

    upd_progress(ops, 0, 1, 2);

    uint8_t sig[VCFG_UPD_SIG_LEN];
    MemSink ss = { sig, sizeof(sig), 0 };
    size_t slen = 0;
    rc = upd_http_get(env, ops, "/manifest.sig", sizeof(sig), 10, mem_sink_cb, &ss, &slen);
    if (rc != VCFG_UPD_OK) { free(mbuf); return rc; }
    if (slen != VCFG_UPD_SIG_LEN) { free(mbuf); return VCFG_UPD_ERR_BAD_SIG; }

    upd_progress(ops, 0, 2, 2);

    // Verify signature over exact raw downloaded bytes BEFORE parsing or trusting ANY field!
    int slot = -1;
    int vrc;
    if (ops && ops->verify_sig) {
        vrc = ops->verify_sig(ops->ctx, sig, env->pk_primary, env->pk_next, mbuf, mlen, &slot);
    } else {
        vrc = vcfg_ed25519_verify_any_slot(sig, env->pk_primary, env->pk_next, mbuf, mlen, &slot);
    }
    if (vrc == VCFG_SIG_NO_CRYPTO) { free(mbuf); return VCFG_UPD_ERR_NO_CRYPTO; }
    if (vrc == VCFG_SIG_UNCONFIGURED_KEY) { free(mbuf); return VCFG_UPD_ERR_UNCONFIGURED_KEY; }
    if (vrc != VCFG_SIG_OK) { free(mbuf); return VCFG_UPD_ERR_BAD_SIG; }
    if (out_key_slot) *out_key_slot = slot;

    // Parse the EXACT same raw buffer mbuf[0..mlen-1] that just passed Ed25519 verification.
    rc = vcfg_update_parse_manifest(mbuf, mlen, out_manifest);
    free(mbuf);
    if (rc != VCFG_UPD_OK) return rc;

    VcfgUpdState st;
    vcfg_update_load_state(env->cfg_dir, &st);

    uint64_t eff_seq = env->pkg_seq;
    if (st.installed_seq > eff_seq && (st.for_build == env->launcher_build || env->launcher_build == 0))
        eff_seq = st.installed_seq;

    if (vcfg_update_is_bad_seq(&st, out_manifest->seq)) return VCFG_UPD_ERR_BAD_SEQ;
    if (out_manifest->seq == eff_seq) return VCFG_UPD_NO_UPDATE;
    if (out_manifest->seq < eff_seq) return VCFG_UPD_ERR_REPLAY;
    if (out_manifest->min_launcher_build > env->launcher_build) return VCFG_UPD_NEEDS_NEW_PKG;

    return VCFG_UPD_AVAILABLE;
}

// ---- streaming file sink for blob download ----
typedef struct {
    const VcfgUpdateOps *ops;
    const char          *path;
    FILE                *f;
    VcfgSha256Ctx        sha;
    uint64_t             written;
    uint64_t             expected;
    uint64_t             prog_base;
    uint64_t             prog_total;
    uint8_t              head[8];
    size_t               head_got;
} FileDownloadSink;

static int file_sink_cb(void *ud, const uint8_t *data, size_t len)
{
    FileDownloadSink *fs = (FileDownloadSink *)ud;
    if ((uint64_t)len > fs->expected - fs->written) return VCFG_UPD_ERR_TOO_LARGE;
    if (upd_write_limit(fs->ops, fs->path, len)) return VCFG_UPD_ERR_DISK_FULL;
    if (fs->head_got < 8) {
        size_t take = 8 - fs->head_got;
        if (take > len) take = len;
        memcpy(fs->head + fs->head_got, data, take);
        fs->head_got += take;
    }
    if (fwrite(data, 1, len, fs->f) != len) {
        return (errno == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
    }
    vcfg_sha256_update(&fs->sha, data, len);
    fs->written += (uint64_t)len;
    upd_progress(fs->ops, 1, (size_t)(fs->prog_base + fs->written), (size_t)fs->prog_total);
    return 0;
}

// ---- atomic install S1..S6 ----
int vcfg_update_apply(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops,
                      const VcfgUpdManifest *m)
{
    if (!env || !m) return VCFG_UPD_ERR_BAD_MANIFEST;
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        if (strcmp(m->files[i].name, k_vcfg_upd_files[i]) != 0) return VCFG_UPD_ERR_BAD_MANIFEST;
        if (m->files[i].size < VCFG_UPD_MIN_BLOB || m->files[i].size > VCFG_UPD_MAX_BLOB)
            return VCFG_UPD_ERR_BAD_MANIFEST;
        uint8_t chk[32];
        if (strlen(m->files[i].sha256_hex) != 64 ||
            vcfg_hex_to_bytes(m->files[i].sha256_hex, 64, chk, 32) != 0 ||
            memcmp(chk, m->files[i].sha256, 32) != 0)
            return VCFG_UPD_ERR_BAD_MANIFEST;
    }

    VcfgUpdState st;
    vcfg_update_load_state(env->cfg_dir, &st);
    uint64_t eff_seq = env->pkg_seq;
    if (st.installed_seq > eff_seq && (st.for_build == env->launcher_build || env->launcher_build == 0))
        eff_seq = st.installed_seq;
    if (vcfg_update_is_bad_seq(&st, m->seq)) return VCFG_UPD_ERR_BAD_SEQ;
    if (m->seq <= eff_seq) return VCFG_UPD_ERR_REPLAY;
    if (m->min_launcher_build > env->launcher_build) return VCFG_UPD_NEEDS_NEW_PKG;

    // S1: hash current live plugin files (what rollback must restore) and remove stale .stage/.bad.
    VcfgUpdFileSpec old_specs[VCFG_UPD_NFILES];
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char live[256];
        snprintf(live, sizeof(live), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        memset(&old_specs[i], 0, sizeof(old_specs[i]));
        snprintf(old_specs[i].name, sizeof(old_specs[i].name), "%s", k_vcfg_upd_files[i]);
        if (upd_hash_file(live, 1, &old_specs[i].size, old_specs[i].sha256) != 0)
            return VCFG_UPD_ERR_FS;
        vcfg_sha256_to_hex(old_specs[i].sha256, old_specs[i].sha256_hex);
    }
    upd_clean_suffix(env, ops, ".stage");
    upd_clean_suffix(env, ops, ".bad");

    // S2: download all 3 blobs to <name>.stage (deduplicating identical SHA-256), check FSELF + size + SHA-256.
    uint64_t dl_total = vcfg_update_download_bytes(m);
    uint64_t dl_done = 0;
    upd_progress(ops, 1, 0, (size_t)dl_total);

    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char stage[256];
        snprintf(stage, sizeof(stage), "%s/%s.stage", env->plug_dir, k_vcfg_upd_files[i]);
        int dup_of = -1;
        for (int j = 0; j < i; j++) {
            if (m->files[i].size == m->files[j].size &&
                memcmp(m->files[i].sha256, m->files[j].sha256, 32) == 0) {
                dup_of = j;
                break;
            }
        }
        if (dup_of >= 0) {
            char prev_stage[256];
            snprintf(prev_stage, sizeof(prev_stage), "%s/%s.stage", env->plug_dir, k_vcfg_upd_files[dup_of]);
            int crc = upd_copy_file(ops, prev_stage, stage, m->files[i].size);
            if (crc != 0) { upd_clean_suffix(env, ops, ".stage"); return crc; }
            continue;
        }

        if (upd_fs_hook(ops, "before_stage_open", stage, NULL)) return VCFG_UPD_ERR_FAULT_ABORT;
        FILE *f = fopen(stage, "wb");
        if (!f) {
            int e = errno;
            upd_clean_suffix(env, ops, ".stage");
            return (e == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
        }
        FileDownloadSink sink;
        memset(&sink, 0, sizeof(sink));
        sink.ops = ops;
        sink.path = stage;
        sink.f = f;
        vcfg_sha256_init(&sink.sha);
        sink.expected = m->files[i].size;
        sink.prog_base = dl_done;
        sink.prog_total = dl_total;

        char rel[96];
        snprintf(rel, sizeof(rel), "/blobs/%s", m->files[i].sha256_hex);
        size_t got = 0;
        int hrc = upd_http_get(env, ops, rel, (size_t)m->files[i].size, 120, file_sink_cb, &sink, &got);
        int fl = (hrc == VCFG_UPD_OK) ? upd_flush_file(f) : 0;
        int cl = fclose(f);
        if (hrc != VCFG_UPD_OK) {
            upd_clean_suffix(env, ops, ".stage");
            return hrc;
        }
        if (fl != 0 || cl != 0) {
            int e = errno;
            upd_clean_suffix(env, ops, ".stage");
            return (e == ENOSPC) ? VCFG_UPD_ERR_DISK_FULL : VCFG_UPD_ERR_FS;
        }
        if (sink.written != m->files[i].size) {
            upd_clean_suffix(env, ops, ".stage");
            return VCFG_UPD_ERR_TRUNCATED;
        }
        if (sink.head_got < 8 || memcmp(sink.head, k_fself_magic, 8) != 0) {
            upd_clean_suffix(env, ops, ".stage");
            return VCFG_UPD_ERR_BAD_FSELF;
        }
        uint8_t dg[32];
        vcfg_sha256_final(&sink.sha, dg);
        if (memcmp(dg, m->files[i].sha256, 32) != 0) {
            upd_clean_suffix(env, ops, ".stage");
            return VCFG_UPD_ERR_HASH_MISMATCH;
        }
        dl_done += m->files[i].size;
    }

    // Read-back verification of every .stage file before touching any live file.
    upd_progress(ops, 2, 0, VCFG_UPD_NFILES);
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char stage[256];
        snprintf(stage, sizeof(stage), "%s/%s.stage", env->plug_dir, k_vcfg_upd_files[i]);
        if (!upd_file_matches_spec(stage, &m->files[i], 1)) {
            upd_clean_suffix(env, ops, ".stage");
            return VCFG_UPD_ERR_HASH_MISMATCH;
        }
        upd_progress(ops, 2, (size_t)(i + 1), VCFG_UPD_NFILES);
    }

    // S3: remove any stale .prev files, then write SWITCHING transaction journal atomically.
    upd_progress(ops, 3, 0, VCFG_UPD_NFILES);
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char ppath[256];
        snprintf(ppath, sizeof(ppath), "%s/%s.prev", env->plug_dir, k_vcfg_upd_files[i]);
        if (upd_file_exists(ppath)) {
            int ur = upd_unlink(ops, ppath);
            if (ur != 0) {
                if (ur != VCFG_UPD_ERR_FAULT_ABORT) upd_clean_suffix(env, ops, ".stage");
                return ur;
            }
        }
    }

    VcfgUpdTxn tx;
    memset(&tx, 0, sizeof(tx));
    snprintf(tx.phase, sizeof(tx.phase), "SWITCHING");
    tx.new_seq   = m->seq;
    snprintf(tx.new_ver, sizeof(tx.new_ver), "%s", m->version);
    tx.prev_seq  = (st.for_build == env->launcher_build && st.installed_seq > 0) ? st.installed_seq : env->pkg_seq;
    snprintf(tx.prev_ver, sizeof(tx.prev_ver), "%s",
             (st.for_build == env->launcher_build && st.installed_seq > 0 && st.installed_ver[0])
             ? st.installed_ver : "");
    tx.for_build = env->launcher_build;
    tx.has_next  = 1;
    tx.has_prev  = 1;
    memcpy(tx.next, m->files, sizeof(tx.next));
    memcpy(tx.prev, old_specs, sizeof(tx.prev));

    int wr = upd_write_txn(env, ops, &tx);
    if (wr != 0) {
        if (wr != VCFG_UPD_ERR_FAULT_ABORT) upd_clean_suffix(env, ops, ".stage");
        return wr;
    }

    // S4: switch live -> .prev and .stage -> live for all 3 files.
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char live[256], ppath[256], stage[256];
        snprintf(live, sizeof(live), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        snprintf(ppath, sizeof(ppath), "%s/%s.prev", env->plug_dir, k_vcfg_upd_files[i]);
        snprintf(stage, sizeof(stage), "%s/%s.stage", env->plug_dir, k_vcfg_upd_files[i]);

        int r1 = upd_rename_noreplace(ops, live, ppath);
        if (r1 != 0) {
            if (r1 == VCFG_UPD_ERR_FAULT_ABORT) return r1;
            (void)vcfg_update_recover_txn(env, ops, NULL, 0);
            return r1;
        }
        int r2 = upd_rename_noreplace(ops, stage, live);
        if (r2 != 0) {
            if (r2 == VCFG_UPD_ERR_FAULT_ABORT) return r2;
            (void)vcfg_update_recover_txn(env, ops, NULL, 0);
            return r2;
        }
        upd_progress(ops, 3, (size_t)(i + 1), VCFG_UPD_NFILES);
    }

    // S5: read-back verify all 3 live files AND all 3 .prev files.
    for (int i = 0; i < VCFG_UPD_NFILES; i++) {
        char live[256], ppath[256];
        snprintf(live, sizeof(live), "%s/%s", env->plug_dir, k_vcfg_upd_files[i]);
        snprintf(ppath, sizeof(ppath), "%s/%s.prev", env->plug_dir, k_vcfg_upd_files[i]);
        if (!upd_file_matches_spec(live, &m->files[i], 1) ||
            !upd_file_matches_spec(ppath, &old_specs[i], 1)) {
            (void)vcfg_update_recover_txn(env, ops, NULL, 0);
            return VCFG_UPD_ERR_HASH_MISMATCH;
        }
    }

    // S6a: commit update_pending.ini (commit point!).
    VcfgUpdPending pd;
    memset(&pd, 0, sizeof(pd));
    pd.seq          = m->seq;
    snprintf(pd.version, sizeof(pd.version), "%s", m->version);
    pd.prev_seq     = tx.prev_seq;
    snprintf(pd.prev_ver, sizeof(pd.prev_ver), "%s", tx.prev_ver);
    pd.for_build    = env->launcher_build;
    pd.attempts     = 0;
    pd.max_attempts = VCFG_UPD_DEFAULT_MAX_ATTEMPT;
    memcpy(pd.prev, old_specs, sizeof(pd.prev));
    memcpy(pd.next, m->files, sizeof(pd.next));

    int wp = upd_write_pending(env, ops, &pd);
    if (wp != 0) {
        if (wp == VCFG_UPD_ERR_FAULT_ABORT) return wp;
        (void)vcfg_update_recover_txn(env, ops, NULL, 0);
        return wp;
    }

    // S6b: write update_state.ini.
    st.installed_seq = m->seq;
    snprintf(st.installed_ver, sizeof(st.installed_ver), "%s", m->version);
    st.for_build = env->launcher_build;
    st.has_hashes = 1;
    memcpy(st.live, m->files, sizeof(st.live));
    int ws = vcfg_update_save_state(env, ops, &st);
    if (ws == VCFG_UPD_ERR_FAULT_ABORT) return ws;

    // S6c: remove update_txn.ini.
    char txp[256];
    snprintf(txp, sizeof(txp), "%s/" UPD_TXN_FILE, env->cfg_dir);
    int ut = upd_unlink(ops, txp);
    if (ut == VCFG_UPD_ERR_FAULT_ABORT) return ut;

    return VCFG_UPD_OK;
}

void vcfg_update_on_pkg_reinstall(const VcfgUpdateEnv *env, const VcfgUpdateOps *ops)
{
    if (!env || !env->cfg_dir || !env->plug_dir) return;
    char p1[256], p2[256];
    snprintf(p1, sizeof(p1), "%s/" UPD_PENDING_FILE, env->cfg_dir);
    snprintf(p2, sizeof(p2), "%s/" UPD_TXN_FILE, env->cfg_dir);
    (void)upd_unlink(ops, p1);
    (void)upd_unlink(ops, p2);
    upd_clean_suffix(env, ops, ".stage");
    upd_clean_suffix(env, ops, ".prev");
    upd_clean_suffix(env, ops, ".bad");

    VcfgUpdState st;
    vcfg_update_load_state(env->cfg_dir, &st);
    st.installed_seq = env->pkg_seq;
    st.installed_ver[0] = 0;
    st.for_build = env->launcher_build;
    st.has_hashes = 0;
    (void)vcfg_update_save_state(env, ops, &st);
}
