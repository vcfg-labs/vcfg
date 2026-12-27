[Русский](CHANGELOG.ru.md)

# VCFG v2.26

#### Highlights
- **Dark Theme &Redesigned `05 DEV` Compatibility Lab:**
  - Added a built-in **Dark / Light theme** toggle in `02 DEFAULTS` (Dark theme enabled by default).
  - Clear separation between **`01 GAMES`** (user preferences: `Frame generation`, `Quality`, `Sharpness`, `Enhance`, `FPS counter`) and **`05 DEV`** (`Control mode: AUTO (ALGORITHM)` vs `CUSTOM (MANUAL)` with a single unified `Engine & buffers` selector).
  - **Expandable Full-Screen Crash & Log Advisor (`CIRCLE` in `05 DEV`):** Automatically inspects `crash-<TITLE>.txt`, `boot-<TITLE>.txt`, `trace-<TITLE>.txt`, and `adapt-<TITLE>.ini`, displays root-cause diagnostics and log tail lines without text overflow, and applies the recommended fix in one click via **`R2` (`APPLY FIX`)**.
- **In-App Game Launch (`SQUARE: LAUNCH GAME`):**
  - Launch the selected installed title directly from `01 GAMES` or `05 DEV` after changing settings.
  - Resolved `0x8094000F` (`SCE_LNC_UTIL_ERROR_INVALID_PARAM`) by performing `sys_sdk_jailbreak` prior to IPC, resolving `sceLncUtilInitialize` / `sceLncUtilLaunchApp` from `libSceSystemService.sprx`, and passing the hardware-aligned 24-byte `LncParam24` struct.
- **Launcher-Only Crash & Diagnostic Network Telemetry (`04 PLUGIN`):**
  - Zero network activity during gameplay (`vcfg*.prx` plugins never open sockets).
  - When opening the VCFG Launcher app, new `crash-<TITLE>.txt` bundles are automatically uploaded to the telemetry server (`NET CRASH SEND [L2]`), and manual reports (`CIRCLE: SAVE / SEND REPORT`) return a 6-character `#ID` on screen.
- **Engine & Shader Improvements (`vcfg_classic51.prx` / `vcfg_alt_16.prx`):**
  - **PM4 Game-Velocity (`GV`) Scanner & Auto-Calibration (`pm4scan.c`, `gv.c`, `gvcal.c`, `gvc8.ll`):** Added nested EUD (`SET_SH_REG_OFFSET`) and `INDIRECT_BUFFER` traversal, Dynamic Resolution Scaling (`DRS`) / `>1080p` scale normalization, and per-axis sign/scale calibration.
  - **VBlank-Phase Adaptive PLL Flip Pacer (`main.c`):** Added `sceVideoOutGetVblankStatus`-anchored mid-frame scheduling, `SubmitChangeBufferAttribute` inheritance, and `SubmitCommandBuffersForWorkload` hook support.
  - **Multi-Block DirectMemory Shaving & FlexibleMemory Fallback (`debug_hooks.h`, `main.c`):** Added multi-allocation DirectMemory shaving across up to 8 large pools (`>= 64 MB`) and `sceKernelMapFlexibleMemory` fallback (`alloc_flex_gpu`) for low-VRAM titles.
  - **Asymmetric `3x3` Disocclusion & Inline HUD Protection (`warp8.ll`, `warp8g.ll`):** Added forward/backward disocclusion candidate selection (`e_bwd > 1.8 * e_fwd`) and high-contrast static text/crosshair preservation (`ui_protect`).

#### Package Details
- **File:** `VCFG_v2.26.pkg`
- **Plugins:** `vcfg16.prx`, `vcfg_classic51.prx`, `vcfg_alt_16.prx`
- **SHA-256:** `9b9e786ffa553783ab15cb7347cb5056957a39cc0b42368688e92a793ef0c2af`
