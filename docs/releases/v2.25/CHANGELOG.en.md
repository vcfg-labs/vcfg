[Русский](CHANGELOG.ru.md)

# VCFG v2.25

#### Highlights
- **Developer Compatibility Tab (`05 DEV`) in the Launcher:**
  - Interactive per-title compatibility tuning with 7 configurable controls: `Target game`, `Memory hook` (`shave_mode`), `Buffer reg` (`reg_mode`), `Flip pacing` (`pace_order`), `Post target` (`post_mid`), `FPS lock` (`fps_lock`), and `Tile mode` (`tile_idx`).
  - Live diagnostic status panel displaying `BOOT STATE`, `SELF-ADAPT` status, `CRASH DUMP` indicator, and a compact shareable **`RECIPE`** code (`M#-R#-P#-T#-F#-TL#`).
  - **Triangle (`RESET ADAPT`)** clears `safe-<TITLE>.state`, `safe-<TITLE>.boot`, `adapt-<TITLE>.ini`, and `crash-<TITLE>.txt` for the selected title.
- **Automatic Crash Self-Adaptation (`adapt-<TITLE>.ini`) & Always-On Diagnostics:**
  - Full crash signal handler and DirectMemory/FlexibleMemory/VideoOut call tracing are now active in all builds.
  - On early boot or early-frame faults, the crash handler records the failure phase and writes `/data/vcfg/adapt-<TITLE>.ini` to advance `shave_mode`, `reg_mode`, or `pace_order` automatically on the next launch while preserving manual `05 DEV` overrides.
- **Unified Regional `CUSA` Title Families (`overlay/title_families.h`):**
  - Expanded verified and tested title matching across all regional/edition `CUSA` IDs (`CUSA07439`, `CUSA08519`, `CUSA00411`, `CUSA00207`, `CUSA04529`, `CUSA17419`, `CUSA05571`, `CUSA08809`, `CUSA00557`, `CUSA09171`, `CUSA13801`, `CUSA11456`).
- **Pre-Submit Standard Flip Pacing & Mid-Only Post Pass (`CUSA00411` family):**
  - Eliminated `s_flip_pending` double-wait deadlock in 3-buffer (`STANDARD`) titles that call `sceVideoOutGetFlipStatus` / `WaitFlipDone` by pacing `half_frame` before submitting the real flip (`pace_order` auto `PRE-SUBMIT` on `STD`).
  - Applied `RCAS` / `Enhance` post-processing exclusively to the synthesized `mid` buffer on `STD` (`post_mid` auto `MID ONLY`) so engines that reuse display buffers as `TAA` history (`CUSA00411` family) never accumulate recursive sharpening or black-screen feedback.
- **Parameterized `>1080p` Compute Shaders (`PS4 Pro`):**
  - Replaced hardcoded `1920x1080` constants in `luma.ll`, `pyr8.ll`, `warp8.ll`, and `warp8g.ll` with dynamic descriptor table dimensions (`sx = w / 640`, `w`, `h`, `sx * 8`).

#### Package Details
- **File:** `VCFG_v2.25.pkg`
- **Plugins:** `vcfg16.prx`, `vcfg_classic50.prx`, `vcfg_alt_15.prx`
- **SHA-256:** `0d8c0d25fad9811b5d731d50382e8ff53e6a3359caa78dcc875564e95a12e8a8`
