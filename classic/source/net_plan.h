#pragma once
#include <stdint.h>
#include "net_shaders.h"
#include "net_weights.h"
// Requires the documented real-weight memcpy in net_time.h. Default random initialization is invalid.
#define NET_REAL_WEIGHTS 1
#define NET_W_BYTES 405504u
#define NET_POOL_VW 19791872u
#define NET_NPASS 36
#define NET_NV 50
#define NET_NT 3
#define NET_POOL_SIZE 20316160u
_Static_assert(0x50 + NET_NV*16 <= 0x400, "V# overlaps T#");
static const struct { uint32_t pool, size, word3; } k_net_v[NET_NV] = {
  { 0u, 1697280u, 0x27FACu }, // V#0: jointstat_2088960
  { 1703936u, 26520u, 0x27FACu }, // V#1: jointstat_32640
  { 0u, 416u, 0x27FACu }, // V#2: jointstat_510
  { 15204352u, 12u, 0x27FACu }, // V#3: sum0_8
  { 15269888u, 12u, 0x27FACu }, // V#4: var0_8
  { 15335424u, 12u, 0x27FACu }, // V#5: sum1_8
  { 15400960u, 12u, 0x27FACu }, // V#6: var1_8
  { 11534336u, 1044480u, 0x67FACu }, // V#7: pa4
  { 2949120u, 261120u, 0x67FACu }, // V#8: pa8
  { 0u, 65280u, 0x67FACu }, // V#9: pa16
  { 12582912u, 1044480u, 0x67FACu }, // V#10: pb4
  { 3211264u, 261120u, 0x67FACu }, // V#11: pb8
  { 65536u, 65280u, 0x67FACu }, // V#12: pb16
  { 3473408u, 130560u, 0x67FACu }, // V#13: warp16
  { 1572864u, 1370880u, 0x67FACu }, // V#14: sad16
  { 0u, 1566720u, 0x67FACu }, // V#15: features16
  { 1572864u, 522240u, 0x67FACu }, // V#16: first16
  { 0u, 522240u, 0x67FACu }, // V#17: res16_0
  { 524288u, 522240u, 0x67FACu }, // V#18: res16_1
  { 0u, 130560u, 0x67FACu }, // V#19: head16
  { 131072u, 65280u, 0x67FACu }, // V#20: flow16
  { 196608u, 32640u, 0x27FACu }, // V#21: mask16
  { 4980736u, 261120u, 0x67FACu }, // V#22: upflow8
  { 5242880u, 130560u, 0x27FACu }, // V#23: upmask8
  { 4456448u, 522240u, 0x67FACu }, // V#24: warp8
  { 2621440u, 1827840u, 0x67FACu }, // V#25: sad8
  { 0u, 2611200u, 0x67FACu }, // V#26: features8
  { 2621440u, 1305600u, 0x67FACu }, // V#27: first8
  { 0u, 1305600u, 0x67FACu }, // V#28: res8_0
  { 1310720u, 1305600u, 0x67FACu }, // V#29: res8_1
  { 0u, 522240u, 0x67FACu }, // V#30: head8
  { 524288u, 261120u, 0x67FACu }, // V#31: flow8
  { 786432u, 130560u, 0x27FACu }, // V#32: mask8
  { 13631488u, 1044480u, 0x67FACu }, // V#33: upflow4
  { 14680064u, 522240u, 0x27FACu }, // V#34: upmask4
  { 9437184u, 2088960u, 0x67FACu }, // V#35: warp4
  { 6291456u, 3133440u, 0x67FACu }, // V#36: sad4
  { 0u, 6266880u, 0x67FACu }, // V#37: features4
  { 6291456u, 3133440u, 0x67FACu }, // V#38: first4
  { 0u, 3133440u, 0x67FACu }, // V#39: res4_0
  { 3145728u, 3133440u, 0x67FACu }, // V#40: res4_1
  { 0u, 2088960u, 0x67FACu }, // V#41: head4
  { 6291456u, 2088960u, 0x27FACu }, // V#42: flow4
  { 2097152u, 522240u, 0x27FACu }, // V#43: mask4
  { 20250624u, 32u, 0x27FACu }, // V#44: align8
  { 16646144u, 1044480u, 0x67FACu }, // V#45: tf0
  { 17694720u, 1044480u, 0x67FACu }, // V#46: tf1
  { 18743296u, 1044480u, 0x67FACu }, // V#47: tf2
  { 0u, 16588800u, 0x67FACu }, // V#48: output
  { 19791872u, 405504u, 0x27FACu }, // V#49: vweights
};
static const struct { uint32_t pool, w, h; } k_net_t[NET_NT] = {
  { 16646144u, 480u, 272u },
  { 17694720u, 480u, 272u },
  { 18743296u, 480u, 272u },
};
static const struct { const char *name; const uint32_t *code; uint32_t nwords, rsrc1, rsrc2, gx, gy, chain; } k_net_pass[NET_NPASS] = {
  { "jointstat_2088960", net8_000_jointstat_2088960, 256u, 0x2F0107u, 0x84u, 510u, 1u, 0u },
  { "jointstat_32640", net8_001_jointstat_32640, 256u, 0x2F008Bu, 0x84u, 8u, 1u, 0u },
  { "jointstat_510", net8_002_jointstat_510, 256u, 0x2F008Au, 0x84u, 1u, 1u, 0u },
  { "jointstat_8", net8_003_jointstat_8, 192u, 0x2F0108u, 0x84u, 1u, 1u, 0u },
  { "pa4+pb4", net8_004_pa4, 960u, 0x2F01CDu, 0x84u, 2040u, 1u, 0u },
  { "pa8+pb8", net8_005_pa8, 192u, 0x2F00C3u, 0x84u, 510u, 1u, 0u },
  { "pa16+pb16", net8_006_pa16, 192u, 0x2F00C3u, 0x84u, 128u, 1u, 0u },
  { "warp16", net8_010_warp16, 192u, 0x2F0085u, 0x84u, 128u, 1u, 0u },
  { "sad16_loop", net8_011_sad16_loop, 192u, 0x2F0083u, 0x84u, 128u, 1u, 0u },
  { "features16_cost_loop", net8_012_features16_cost_loop, 576u, 0x2F0145u, 0x84u, 128u, 1u, 0u },
  { "first16_0", net8_013_first16_0, 640u, 0x2F014Bu, 0x84u, 128u, 1u, 0u },
  { "res16_0_0", net8_014_res16_0_0, 768u, 0x2F014Bu, 0x84u, 128u, 1u, 0u },
  { "res16_1_0", net8_015_res16_1_0, 768u, 0x2F014Bu, 0x84u, 128u, 1u, 0u },
  { "head16_0", net8_016_head16_0, 192u, 0x2F0144u, 0x84u, 128u, 1u, 0u },
  { "flow16+mask16", net8_017_flow16, 128u, 0x2F0082u, 0x84u, 128u, 1u, 0u },
  { "upflow8+upmask8", net8_019_upflow8, 192u, 0x2F00C5u, 0x84u, 510u, 1u, 0u },
  { "warp8", net8_021_warp8, 256u, 0x2F00C5u, 0x84u, 510u, 1u, 0u },
  { "sad8_loop", net8_022_sad8_loop, 192u, 0x2F0083u, 0x84u, 510u, 1u, 0u },
  { "features8_cost_loop", net8_023_features8_cost_loop, 576u, 0x2F0145u, 0x84u, 510u, 1u, 0u },
  { "first8_0", net8_024_first8_0, 448u, 0x2F0148u, 0x84u, 510u, 1u, 0u },
  { "res8_0_0", net8_025_res8_0_0, 512u, 0x2F0148u, 0x84u, 510u, 1u, 0u },
  { "res8_1_0", net8_026_res8_1_0, 512u, 0x2F0148u, 0x84u, 510u, 1u, 0u },
  { "head8_0", net8_027_head8_0, 192u, 0x2F0144u, 0x84u, 510u, 1u, 0u },
  { "flow8+mask8", net8_028_flow8, 128u, 0x2F00C2u, 0x84u, 510u, 1u, 0u },
  { "upflow4+upmask4", net8_030_upflow4, 192u, 0x2F00C5u, 0x84u, 2040u, 1u, 0u },
  { "warp4", net8_032_warp4, 256u, 0x2F0085u, 0x84u, 2040u, 1u, 0u },
  { "sad4_loop", net8_033_sad4_loop, 192u, 0x2F0083u, 0x84u, 2040u, 1u, 0u },
  { "features4_cost_loop", net8_034_features4_cost_loop, 576u, 0x2F0145u, 0x84u, 2040u, 1u, 0u },
  { "first4_0", net8_035_first4_0, 320u, 0x2F0146u, 0x84u, 2040u, 1u, 0u },
  { "res4_0_0", net8_036_res4_0_0, 384u, 0x2F0146u, 0x84u, 2040u, 1u, 0u },
  { "res4_1_0", net8_037_res4_1_0, 384u, 0x2F0146u, 0x84u, 2040u, 1u, 0u },
  { "head4_0", net8_038_head4_0, 192u, 0x2F0144u, 0x84u, 2040u, 1u, 0u },
  { "flow4+mask4", net8_039_flow4, 128u, 0x2F00C2u, 0x84u, 2040u, 1u, 0u },
  { "align8", net8_033_align8, 576u, 0x2F0102u, 0x84u, 1u, 1u, 0u },
  { "texprep8", net8_034_texprep8, 320u, 0x2F0103u, 0x84u, 2040u, 1u, 0u },
  { "vb_texog8", net8_035_vb_texog8, 832u, 0x2C01C9u, 0x184u, 240u, 135u, 0u },
};
