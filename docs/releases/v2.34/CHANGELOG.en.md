[Русский](CHANGELOG.ru.md)

# VCFG v2.34

> **SHA256:** `VCFG_v2.34.pkg` (6619136 B) `ed42db8514e901667e7645c620b6a8a19fa63519276d4de64068dd949b817695`

### Classic Frame Generation Plugin (`vcfg_classic.prx`)

1. **`CUSA10249` — Fixed missing in-game audio and locked volume slider (stuck at `0`) in Frame Generation mode:**
   - Since `v2.28`, the title's `6 MB` (`0x600000`, `type=0`) audio allocation (`Alloc 5`) received synthetic `FlexibleMemory` instead of physical `DirectMemory`, preventing the audio subsystem from starting.
   - Added `audio_fix = 1` (enabled by default for `CUSA10249` only; configurable via `audio_fix = 0/1/2` in `config-CUSA10249.ini`): pre-shaves Arena 2 (`0x15800000 -> 0x15200000`) by `6 MB` and defers mapping the `0x600000` `FlexibleMemory` tail until the first `sceVideoOutRegisterBuffers` call (after the title's post-Arena-4 `FlexibleMemory` budget check), while lazily allocating `g_pre_gpu` (`0x20000`) and `g_pre_work` (`0x190000`) at frame `120` from the low sub-`2 MB` `DirectMemory` region. Verified on console (`Alloc 5` receives real `DirectMemory` `phys=0x136400000`, FG + audio + volume slider work).
2. **`CUSA13323` / `CUSA11456` — Built-in verified FG profile, HDR10 format-switch support, and 2-crash native fallback:**
   - Set default profile for the `CUSA11456` family (`CUSA13323`, `CUSA11456`) to `shave_mode = 2, reg_mode = 2, present_copy = 2, two_buffer = 0, pace_order = 3, fps_lock = 30`, with automatic fallback to native (`framegen = 0`, `early_crashes = 2`) after two consecutive early crashes (`flips < 720`) instead of rolling back to `shave_mode = 0`.
   - Added support for runtime scanout format switching (including HDR10 `fmt=0x88740000`, `dfmt=9`) on `sceVideoOutRegisterBuffers` calls with `startIndex > 0` by re-registering VCFG's buffer at `g_mbase` with the new `VoAttr`, fixed `LATENCY` trace lines to report `FG off` when FG is inactive/inert, and deduplicated `alloc_pbuf_history skipped` log lines. Verified on console (`~50 fps` FG from `25 fps` base, including HDR10).
3. **`CUSA08809`, `CUSA13323` — `shave_mode = 2` (`LATE (F120)`) fixed-range `DirectMemory` release and early-crash auto-rollback:**
   - Allowed releasing `g_pre_mem` under `shave_mode = 2` when the game requests an exact fixed physical range (`(e - s) < len + 0x800000`), preventing `CUSA08809` fixed-range starvation at `f:0`.
   - Extended `crash_sig_handler` rollback of `shave_mode = 2 -> 0` (`reg_mode = 0`, `shave2_failed = 1`, `adapt_ver = 234`) to all early FG crashes (`flips < 720`) even when `alloc_fail == 0`.
   - Prevented `adapt-<TITLE>.ini` from raising `shave_mode` or `reg_mode` above manual settings (`manual_mode = 1` in `config-<TITLE>.ini`), while allowing `shave2_failed = 1` to safely roll back `shave_mode = 2 -> 0`.
4. **Memory Valve, `FlexibleMemory` Headroom, and `VirtualQuery` Fixes:**
   - Removed partial `FlexibleMemory` tail mappings (`PARTIAL-MAP` with `PROT_NONE` holes), enforced `flex_av >= need_tail` before `shave_game_alloc`, and added `min_flex_reserve` (`8 MB` / `3.75 MB`) in `alloc_pbuf_history` (`CUSA13323`, `CUSA11456`, `CUSA00341`, `CUSA10249`, `CUSA24705`).
   - Restored extended `prefer_half` (`50%` `RGB565` `g_pbuf` history when `flex_av < 24 MB` or `flex_av < full_sz + 16 MB`) for 1080p/1440p and 4K titles (`CUSA10249`, `CUSA03041`, `CUSA08519`, `CUSA09175`), and added on-demand `release_pbuf` reclamation inside `shave_game_alloc` (`CUSA13323`, `CUSA11456`).
   - Replaced the overestimated `WORK_SZ_8 + 4 MB` check in `safe_try_activate` with the exact `WORK_SZ_8` (`0x190000`) `DirectMemory` requirement so `safe mode` activates at `f:120` when `0x1d0000` is available (`CUSA13323`, `CUSA11456`).
   - Added partial `sceKernelMunmap` and `va_end` / `arena_va_end` trimming in `unmap_shave_flex_vmaps` on partial `ReleaseDirectMemory` of a shaved tail, and restricted `sceKernelVirtualQuery_hook` override to `q_va < ave`, fixing `SIGILL` crashes on `CUSA12605` and `CUSA10213`.
   - Enforced a cumulative `max_total_shave` cap (`36 MB` base / up to `64 MB` with `FlexibleMemory` headroom) instead of `already_shaved + 36 MB`.
5. **`VideoOut` Buffer Registration & Present-Copy (`pcopy`) Safety:**
   - Bounded `IS_MID(b)` and `on_our_buf` by `g_mbuf_state == 1` and `b < g_nbuf`, reset `g_mbase = 16` / `g_nmid = 0` / 2-buffer state when a title re-registers `startIndex == 0` natively without extra buffers (`CUSA10249`), and preserved `g_nbuf` when a secondary buffer group (`startIndex > 0`) is registered (`CUSA07410`).
   - Required `g_pcopy_k >= 2` (`nm >= 4`: at least 2 `mid` + 2 `copy` buffers) for scanout present-copy, falling back to `g_pbuf` history when `nm < 4` (`g_pcopy_k == 1`) to eliminate the frame `122` `WaitFlipDone` GPU self-deadlock on 2-buffer titles (`CUSA03468`, `CUSA08809`).
6. **Third-Party `.prx` Crash Attribution:**
   - Detected crashes inside external `.prx` plugins (`THIRD_PARTY_PRX_FAULT`) in `crash_sig_handler` and skipped `SELF-ADAPT` so third-party plugin faults do not corrupt `adapt-<TITLE>.ini` (`CUSA00419`, `CUSA07408`, `CUSA16579`).
   - Synchronized game-internal `.prx` exclusions (`Il2CppUserAssemblies.prx`, `MonoAssembliesPS4.prx`, `PS4Util.prx`, `fullgame.prx`, `gs_resident_plugin.prx`, `steamnetworkingsockets.prx`, `Party.prx`, `logiWheel.prx`, `EOSSDK*`, `libfmod*`, `libAk*`) between `vcfg_classic.prx` and the launcher so crashes inside a title's own modules (`CUSA18824` / `CUSA05088` family) still trigger `SELF-ADAPT`.
7. **Motion Estimation & Contour Filter Shaders:**
   - Added texture-normalized cost (`3_no_dc_tex`) to `me1` and `mf8` in `mode 8` to reduce foreground contour haloing (`CUSA08519`, `CUSA05571`).

### VCFG Launcher (`VCFG_v2.34.pkg`) & Build System

1. **Global `"VCFG IS TURNED OFF"` Banner & Config Write Protection:**
   - Added a red `"VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE"` banner across all launcher tabs, `"VCFG TURNED OFF"` status on game cards, and `"TURNED OFF"` status on `04 PLUGIN` while `/data/bb_probe/vcfg_off` is present, and blocked config writes while VCFG is turned off.
2. **Complete VCFG Uninstall / Clean While Preserving Logs & Foreign Plugins:**
   - `Square` (`REMOVE`) and `R2×2` (`CLEAN`) now remove all VCFG binaries, `plugins.ini` sections/backups, `config*.ini`, `adapt-*.ini`, `safe-*`, and `profiles/*` without recreating configs on exit (`Options`), while preserving all logs in `/data/bb_probe/` and third-party plugins.
3. **Advisor Fixes:**
   - Never recommend or restore `shave_mode = 2` (`LATE (F120)`) after `shave2_failed = 1` or a crash under `shave_mode = 2` (`CUSA06548`, `CUSA39420`, `CUSA25651`).
   - Match real `"arena shave #"` and `shave > 0` log lines in `has_shave_log` (`CUSA18000`, `CUSA07408`).
   - Always delete stale `adapt-<TITLE>.ini` when applying Advisor recommendations via `R2`, including when `manual_mode = 1`.
   - Prioritize `INERT:` log diagnostics before `safe_state > 0` and handle `SAFE NO WORK/DISPLAY MEM` (`CUSA13323`, `CUSA03694`).
   - Prevent false 2-buffer detection (`is_2b_log`) on 3-buffer titles that register 2 splash buffers at startup (`CUSA00341`, `CUSA00918`, `CUSA10249`).
   - Display `"EARLIEST"` and `"ALL BUFFERS"` labels when `rec_shave_mode == 0` or `rec_reg_mode == 0`.
   - Detect third-party `.prx` faults in crash logs regardless of `alloc_fail`, while ignoring the `"LOADED MODULES"` section and game-internal `.prx` libraries (`CUSA18534`, `CUSA00419`, `CUSA07408`).
4. **Reproducible Build & Version Upgrade:**
   - Bumped `VERSION` from `2.33` to `2.34` and passed relative ELF paths to `create-fself` so `.prx` and `.pkg` SHA256 hashes are worktree-independent.
   - Expanded automated test coverage to `106` real `CUSAxxxxx` boot traces and added a native host test suite for Launcher Advisor, INI handling, and uninstall.
