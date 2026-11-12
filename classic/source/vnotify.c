// vnotify.c - see vnotify.h. This file is UTF-8 (the Russian texts below); everything else here is ASCII.
#include "vnotify.h"
#include <string.h>
#include <stdio.h>
#ifndef VN_HOST
#include "plugin_common.h"
static uint64_t vn_now(void) { return sceKernelGetProcessTime(); }
#else
uint64_t vn_now(void);
void vn_host_send(const char *text);
int vn_host_flag(char *b, int cap);
#endif

// ---------------------------------------------------------------------------------------------------------------
// pure part
_Static_assert(VN_KINDS <= 32, "vn_queue_t.once bitmask fits in uint32_t");

static const char *vn_reason_ru(const char *s)
{
    if (!s || !s[0]) return "нет условий";
    if (strstr(s, "LOWMEM") || strstr(s, "DISPLAY MEM") || strstr(s, "WORK MEM") || strstr(s, "GPU MEM") ||
        strstr(s, "POOL") || strstr(s, "BUDGET"))
        return "мало памяти";
    if (strstr(s, "HDR") || strstr(s, "PQ") || strstr(s, "8874")) return "HDR PQ";
    if (strstr(s, "NEO")) return "PS4 Pro";
    if (strstr(s, "RES")) return "разрешение";
    if (strstr(s, "FORMAT") || strstr(s, "FMT")) return "формат кадра";
    return "нет условий";
}

uint32_t vn_utf8_chars(const char *s)
{
    uint32_t n = 0;
    for (; *s; s++) n += ((unsigned char)*s & 0xC0u) != 0x80u;
    return n;
}

size_t vn_copy_utf8(char *dst, size_t cap, const char *src)
{
    if (!cap) return 0;
    size_t i = 0; uint32_t chars = 0;
    while (src[i] && i + 1 < cap) {
        unsigned char c = (unsigned char)src[i];
        size_t len = c < 0x80u ? 1u : (c & 0xE0u) == 0xC0u ? 2u : (c & 0xF0u) == 0xE0u ? 3u : (c & 0xF8u) == 0xF0u ? 4u : 1u;
        if (chars >= VN_MAX_CHARS || i + len + 1 > cap) break;
        size_t k = 1;
        while (k < len && ((unsigned char)src[i + k] & 0xC0u) == 0x80u) k++;
        if (k < len) break;                       // a broken sequence: stop before it
        memcpy(dst + i, src + i, len); i += len; chars++;
    }
    dst[i] = 0;
    return i;
}

static int vn_trylock(vn_queue_t *q) { return !__atomic_exchange_n(&q->lock, 1u, __ATOMIC_ACQUIRE); }
static void vn_unlock(vn_queue_t *q) { __atomic_store_n(&q->lock, 0u, __ATOMIC_RELEASE); }

int vn_q_push(vn_queue_t *q, uint32_t kind, const char *text, uint64_t now, uint64_t min_gap_us, int once)
{
    if (kind >= VN_KINDS || !text || !text[0]) return 0;
    if (!vn_trylock(q)) { __atomic_add_fetch(&q->lost, 1u, __ATOMIC_RELAXED); return 0; }   // never wait
    int ok = 0;
    char m[VN_LEN];
    vn_copy_utf8(m, sizeof(m), text);
    if (once && (q->once & (1u << kind))) goto out;
    if (min_gap_us && q->kind_t[kind] && now - q->kind_t[kind] < min_gap_us) goto out;
    if (!strcmp(m, q->last)) goto out;                                   // just sent
    for (uint32_t i = q->tail; i != q->head; i++) if (!strcmp(q->msg[i % VN_N], m)) goto out;   // already queued
    if (q->head - q->tail >= VN_N) { q->lost++; goto out; }
    memcpy(q->msg[q->head % VN_N], m, sizeof(m));
    q->head++;
    q->kind_t[kind] = now ? now : 1u;
    if (once) q->once |= 1u << kind;
    ok = 1;
out:
    vn_unlock(q);
    return ok;
}

int vn_q_pop(vn_queue_t *q, uint64_t now, char *out, size_t cap)
{
    if (now < q->next_ok) return 0;
    if (__atomic_load_n(&q->head, __ATOMIC_ACQUIRE) == q->tail) return 0;   // nothing (no lock on the idle path)
    if (!vn_trylock(q)) return 0;
    int ok = 0;
    if (q->head != q->tail) {
        const char *m = q->msg[q->tail % VN_N];
        vn_copy_utf8(out, cap, m);
        memcpy(q->last, m, sizeof(q->last));
        q->tail++; q->sent++;
        q->next_ok = now + VN_GAP_US;
        ok = 1;
    }
    vn_unlock(q);
    return ok;
}

size_t vn_format(char *out, size_t cap, uint32_t kind, uint32_t a, uint32_t b, const char *s)
{
    char t[VN_LEN];
    t[0] = 0;
    switch (kind) {
    case VN_INERT_LOWMEM:  snprintf(t, sizeof(t), "VCFG: ФГ выключен — мало памяти"); break;
    case VN_INERT_FORMAT:  snprintf(t, sizeof(t), "VCFG: ФГ выключен — формат кадра не поддерживается"); break;
    case VN_INERT_60:      snprintf(t, sizeof(t), "VCFG: ФГ выключен — игра уже идёт в 60 fps"); break;
    case VN_INERT_RES:     snprintf(t, sizeof(t), "VCFG: ФГ выключен — разрешение не поддерживается"); break;
    case VN_INERT_OTHER:   snprintf(t, sizeof(t), "VCFG: ФГ выключен (%.40s)", s ? s : "?"); break;
    case VN_CACHE:         snprintf(t, sizeof(t), "VCFG: векторы из кэша — проверяю"); break;
    case VN_SEARCH:        snprintf(t, sizeof(t), "VCFG: ИЩУ ВЕКТОРЫ"); break;
    case VN_WALK_STUCK:    snprintf(t, sizeof(t), "VCFG: сканер не проходит кадр — не хватает времени"); break;
    case VN_WALK_CHANGED:  snprintf(t, sizeof(t), "VCFG: сканер не проходит кадр — кадр всё время меняется"); break;
    case VN_CAND:          snprintf(t, sizeof(t), "VCFG: проверяю кандидата %ux%u", a, b); break;
    case VN_TRUST:         snprintf(t, sizeof(t), "VCFG: НАШЁЛ ВЕКТОРЫ — включаю"); break;
    case VN_CONF:          snprintf(t, sizeof(t), "VCFG: векторы подтверждены и сохранены"); break;
    case VN_LOST:          snprintf(t, sizeof(t), "VCFG: векторы потеряны — снова свой поток"); break;
    case VN_NONE_TIME:     snprintf(t, sizeof(t), "VCFG: векторы не найдены за %u мин", a); break;
    case VN_NONE_CPU:      snprintf(t, sizeof(t), "VCFG: векторы не найдены — кончился лимит CPU сканера"); break;
    case VN_NONE_DEC:      snprintf(t, sizeof(t), "VCFG: векторы не найдены — ни один вариант не подошёл"); break;
    case VN_NONE_OFF:      snprintf(t, sizeof(t), "VCFG: векторы выключены — проверки не проходят"); break;
    case VN_NONE_CACHE:    snprintf(t, sizeof(t), "VCFG: векторы не ищу — не подошли в прошлых запусках"); break;
    case VN_LADDER_CV_GAME:
        snprintf(t, sizeof(t), a ? "VCFG: канва (компактная) включена в памяти игры"
                                 : "VCFG: канва включена в памяти игры");
        break;
    case VN_LADDER_CV_POOL:
        snprintf(t, sizeof(t), a == 10u ? "VCFG: канва 10-бит включена через внешний пул"
                                        : "VCFG: в памяти игры тесно — канва через внешний пул");
        break;
    case VN_LADDER_CV_10BIT:
        snprintf(t, sizeof(t), "VCFG: формат 10-бит (0x88000000) — канва включена автоматически");
        break;
    case VN_LADDER_CLASSIC:
        if (s && strstr(s, "PLUGIN_LOAD")) {
            snprintf(t, sizeof(t), a ? "VCFG: включена классика 2.36 (по памятке прошлого запуска)"
                                     : "VCFG: включена классика 2.36");
        } else if (s && (strstr(s, "LOWMEM") || strstr(s, "DISPLAY MEM") || strstr(s, "WORK MEM") ||
                         strstr(s, "GPU MEM") || strstr(s, "POOL") || strstr(s, "BUDGET"))) {
            if (a > 0u) snprintf(t, sizeof(t), "VCFG: канве не хватило %u.%u МБ — со следующего запуска классика", a / 10u, a % 10u);
            else snprintf(t, sizeof(t), "VCFG: канве не хватило памяти — со следующего запуска классика");
        } else if ((s && (strstr(s, "HDR") || strstr(s, "PQ"))) || b == 0x88740000u) {
            snprintf(t, sizeof(t), "VCFG: формат HDR PQ (0x%08x) — со следующего запуска классика", b ? b : 0x88740000u);
        } else if (s && strstr(s, "NEO")) {
            snprintf(t, sizeof(t), "VCFG: консоль PS4 Pro — со следующего запуска классика");
        } else if (s && strstr(s, "RES") && a > 0u && b > 0u) {
            snprintf(t, sizeof(t), "VCFG: разрешение %ux%u — со следующего запуска классика", a, b);
        } else if (s && (strstr(s, "FORMAT") || strstr(s, "FMT"))) {
            snprintf(t, sizeof(t), "VCFG: формат 0x%08x — со следующего запуска классика", b);
        } else {
            snprintf(t, sizeof(t), "VCFG: канва не встала (%s) — со следующего запуска классика", vn_reason_ru(s));
        }
        break;
    case VN_LADDER_NATIVE_60:
        snprintf(t, sizeof(t), "VCFG: игра уже идёт в 60 к/с — генерация не нужна");
        break;
    case VN_LADDER_SCAN_ONLY:
        if (s && (strstr(s, "LOWMEM") || strstr(s, "DISPLAY MEM") || strstr(s, "WORK MEM") ||
                  strstr(s, "GPU MEM") || strstr(s, "POOL") || strstr(s, "BUDGET")) && a > 0u) {
            snprintf(t, sizeof(t), "VCFG: мало памяти (-%u.%u МБ) — игра нативно, ищу векторы", a / 10u, a % 10u);
        } else if ((s && (strstr(s, "HDR") || strstr(s, "PQ"))) || b == 0x88740000u) {
            snprintf(t, sizeof(t), "VCFG: формат HDR PQ (0x%08x) — без генерации, ищу векторы", b ? b : 0x88740000u);
        } else if (s && strstr(s, "RES") && a > 0u && b > 0u) {
            snprintf(t, sizeof(t), "VCFG: разрешение %ux%u — без генерации, ищу векторы", a, b);
        } else if (s && (strstr(s, "FORMAT") || strstr(s, "FMT")) && b > 0u) {
            snprintf(t, sizeof(t), "VCFG: формат кадра 0x%08x — без генерации, ищу векторы", b);
        } else {
            snprintf(t, sizeof(t), "VCFG: без генерации (%s) — игра не тронута, ищу векторы", vn_reason_ru(s));
        }
        break;
    case VN_CAM:           snprintf(t, sizeof(t), "VCFG: нашёл камеру"); break;
    default: break;
    }
    return vn_copy_utf8(out, cap, t);
}

int vn_inert_kind(const char *r)
{
    if (!r || !r[0]) return -1;
    if (strstr(r, "LOWMEM")) return VN_INERT_LOWMEM;
    if (strstr(r, "FORMAT") || strstr(r, "HDR/FMT")) return VN_INERT_FORMAT;
    if (strstr(r, "60FPS")) return VN_INERT_60;
    if (strstr(r, "INERT: RES")) return VN_INERT_RES;
    return VN_INERT_OTHER;
}

// ---------------------------------------------------------------------------------------------------------------
// plugin part
static vn_queue_t g_vn;
static volatile int g_vn_state = 0;   // 0 flag not read yet (events are queued), 1 on, 2 off (nothing queued / sent)

static int vn_once(uint32_t k) { return k <= VN_INERT_OTHER || k == VN_SEARCH || k == VN_WALK_STUCK || k == VN_WALK_CHANGED ||
                                        k == VN_CAM || (k >= VN_NONE_TIME && k <= VN_NONE_CACHE) ||
                                        (k >= VN_LADDER_CV_GAME && k <= VN_LADDER_SCAN_ONLY); }
static uint64_t vn_gap(uint32_t k) { return k == VN_CAND ? VN_CAND_GAP_US : k == VN_LOST ? VN_LOST_GAP_US : 0; }

static void vn_put(uint32_t kind, uint32_t a, uint32_t b, const char *s)
{
    if (g_vn_state == 2 || kind >= VN_KINDS) return;
    char t[VN_LEN];
    if (!vn_format(t, sizeof(t), kind, a, b, s)) return;
    vn_q_push(&g_vn, kind, t, vn_now(), vn_gap(kind), vn_once(kind));
}
void vn_event(uint32_t kind, uint32_t a, uint32_t b) { vn_put(kind, a, b, NULL); }
void vn_event_s(uint32_t kind, const char *s) { vn_put(kind, 0, 0, s); }
void vn_event_full(uint32_t kind, uint32_t a, uint32_t b, const char *s) { vn_put(kind, a, b, s); }

static int vn_flag_off(void)
{
    char b[32];
    int n;
#ifndef VN_HOST
    n = -1;
    int fd = sceKernelOpen("/data/bb_probe/notify", 0 /*O_RDONLY*/, 0);
    if (fd >= 0) { n = (int)sceKernelRead(fd, b, sizeof(b) - 1u); sceKernelClose(fd); }
#else
    n = vn_host_flag(b, (int)sizeof(b));
#endif
    if (n <= 0) return 0;
    b[n] = 0;
    for (int i = 0; b[i]; i++) if (b[i] >= 'A' && b[i] <= 'Z') b[i] = (char)(b[i] - 'A' + 'a');
    return strstr(b, "off") != NULL;
}

int vn_io_tick(uint64_t now, char *sent, size_t cap)
{
    if (g_vn_state == 0) g_vn_state = vn_flag_off() ? 2 : 1;
    if (g_vn_state != 1) return 0;
    char m[VN_LEN];
    if (!vn_q_pop(&g_vn, now, m, sizeof(m))) return 0;
#ifndef VN_HOST
    NotifyStatic(TEX_ICON_SYSTEM, m);
#else
    vn_host_send(m);
#endif
    if (sent && cap) vn_copy_utf8(sent, cap, m);
    return 1;
}
int vn_enabled(void) { return g_vn_state != 2; }
uint32_t vn_lost(void) { return __atomic_load_n(&g_vn.lost, __ATOMIC_RELAXED); }
