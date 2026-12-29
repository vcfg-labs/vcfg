// mem_note: after a start that was refused for want of memory, a map of the title's memory in the log: how much DirectMemory of each type
// it has allocated, how much of that it has not mapped and in which pieces, the state of its kernel memory pool, and its large direct
// mappings with the display buffers. Three times: at once, after 2 and after 6 minutes. Reads and logs on the io thread, decides nothing.
// Why: "NO DISPLAY MEM" alone does not say whether a title has memory it does not use. Of 117 titles refused in testers' logs of December
// 2026, 90 could not be sorted. Host-tested: tools/tests/test_mem_note.py.
/* mem note core */
#define MN_RUNS 4
typedef struct { uint64_t at[MN_RUNS]; uint32_t len[MN_RUNS], total; } MnRuns;   // in granules of SP_GRID, the largest first
static void mn_runs(const SpMap *m, MnRuns *r)   // memory the title has allocated and not mapped
{
    memset(r, 0, sizeof(*r));
    for (uint64_t i = 0, s = 0; i <= SP_BITS; i++) {
        if (i < SP_BITS && sp_bit(m->own, i) && !sp_bit(m->used, i)) { r->total++; continue; }
        uint64_t at = s;
        uint32_t len = (uint32_t)(i - s);
        s = i + 1u;
        for (int k = 0; len && k < MN_RUNS; k++) {
            if (len <= r->len[k]) continue;
            const uint64_t a = r->at[k]; const uint32_t l = r->len[k];
            r->at[k] = at; r->len[k] = len; at = a; len = l;
        }
    }
}
static int mn_memory(const char *why)   // a refusal that more memory would have changed
{
    return strstr(why, "MEM") || strstr(why, "MBUF");
}
/* end mem note core */
static void mn_types(void)
{
    static const int type[3] = { 0, 3, 10 };   // WB onion, WC garlic, WB garlic
    static SpMap m;
    for (int k = 0; k < 3; k++) {
        const char *why = sp_walk(&m, type[k], 1);   // not the walk of the swap: that one is for one type
        MnRuns r;
        mn_runs(&m, &r);
        uint32_t own = 0;
        for (uint64_t i = 0; i < SP_BITS; i++) own += (uint32_t)sp_bit(m.own, i);
        if (!own && !why) continue;
        STAGE("MEMNOTE type %d: %u MB allocated, %u MB of it not mapped, largest pieces 0x%llx+%u 0x%llx+%u 0x%llx+%u 0x%llx+%u MB%s%s", type[k], own * 2u, r.total * 2u,
              (unsigned long long)(r.at[0] * SP_GRID), r.len[0] * 2u, (unsigned long long)(r.at[1] * SP_GRID), r.len[1] * 2u,
              (unsigned long long)(r.at[2] * SP_GRID), r.len[2] * 2u, (unsigned long long)(r.at[3] * SP_GRID), r.len[3] * 2u, why ? ": " : "", why ? why : "");
    }
}
static void mn_pool(void)
{
    void *f = NULL;
    int32_t b[8];
    memset(b, 0, sizeof(b));
    if (sceKernelDlsym(0x2001, "sceKernelMemoryPoolGetBlockStats", &f) != 0 || !f) { STAGE("MEMNOTE pool: the call is not there"); return; }
    const int rc = ((MppStatsFn)f)((MppStats *)b, sizeof(MppStats));
    STAGE("MEMNOTE pool: 0x%08x free %d + %d, used %d + %d blocks of 64 KB", (unsigned)rc, b[0], b[1], b[2], b[3]);
}
static void mn_direct(void)   // its direct mappings of 4 MB and more; ours: the picture of this start is not there after a refusal
{
    uint64_t va = 0;
    uint32_t said = 0, small = 0;
    uint64_t small_len = 0;
    for (uint32_t i = 0; i < MPP_WALK_MAX; i++) {
        MppVq q;
        memset(&q, 0, sizeof(q));
        if (mpp_ps4_vq(va, &q) != 0 || q.end <= va) break;
        va = q.end;
        if (!q.direct || q.pooled) continue;
        if (q.end - q.start < 0x400000u || said >= 24u) { small++; small_len += q.end - q.start; continue; }
        said++;
        int buf = -1;
        for (int k = 0; k < g_ngame && k < 8; k++) if (g_buf[k] >= q.start && g_buf[k] < q.end) { buf = k; break; }
        STAGE("MEMNOTE direct 0x%llx..0x%llx %llu MB type %d prot 0x%x%s%d", (unsigned long long)q.start, (unsigned long long)q.end,
              (unsigned long long)((q.end - q.start) >> 20), q.type, (unsigned)q.prot, buf < 0 ? ", no display buffer " : ", display buffer ", buf);
    }
    STAGE("MEMNOTE direct: %u more mappings with %llu MB", small, (unsigned long long)(small_len >> 20));
}
static void memnote_io(uint64_t now)
{
    static const uint32_t again[3] = { 120u, 240u, 0u };
    static uint64_t next;
    static uint32_t said;
    if (said >= 3u || now < next || !mn_memory(g_inert_reason)) return;
    next = now + again[said++] * 1000000ull;
    STAGE("MEMNOTE %u of 3, \"%s\", frame %u: DirectMemory 0x%zx, largest free 2M 0x%zx 64K 0x%zx, FlexibleMemory free 0x%zx, picture 0x%zx for %d buffers, %ux%u format 0x%x tiling %u linear %d; places behind the display buffers: %s", said, g_inert_reason,
          g_flips + g_vo_submit_flips, (size_t)sceKernelGetDirectMemorySize(), dm_avail(0x200000u), dm_avail(0x10000u), mp_flex_av(), scan_surface_stride(), g_ngame, g_bw, g_bh,
          (unsigned)g_attr.format, (unsigned)g_attr.tilingMode, g_scan_lin, !tail_on() ? "off" : arena_on() ? "tail and arena" : "tail only");
    mn_types();
    mn_pool();
    mn_direct();
}
