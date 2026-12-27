# VCFG v2.38-beta3 (test version): modes apply by themselves, FG path per game, sharpening without FG

**Test version.** The stable release is still v2.37.

## What is new since 2.38-beta2
- **No X needed in the menu**: the refresh rate and Render scale apply by themselves after about a second. 100 and 120 Hz still ask if you want to keep them.
- **FG path per game** (AUTO, NEW, CLASSIC): VCFG app, tab **01 GAMES**.
- **Sharpening and anti-aliasing without frame generation**: **03 OVERLAY > With FG off > SHARPEN**.
- **More games can get generated frames**: up to 192 command buffers per frame.
- **Fixes**: Render scale on a PS4 Pro uses only sizes the console accepts (in beta2 it could crash a game at its start), 100/120 Hz stays only when the display runs it, and more memory goes back to the game when it needs it.
- **VCFG app**: up to 1024 games in the list, clearer notices.

[Full list of changes](https://github.com/vcfg-labs/vcfg/blob/stable/docs/releases/v2.38-beta3/CHANGELOG.en.md)

## Please test these games
CUSA57220, CUSA28261, CUSA33151, CUSA08600, CUSA09665, CUSA04295, CUSA04294, CUSA00496, CUSA00003: frame generation could not start in them before. **Look for flicker, a doubled HUD or slowdowns, and send a log and a photo, also when everything is fine.** To switch only this off, put a file named `flip64` with `0` in it into `/data/bb_probe/`.

## If a game crashes or freezes
**Just restart the game. Do not turn FG off in the menu.** On the next start VCFG switches the test features off for that game. If you turn FG off by hand, we lose the report that shows what broke.

## Tested
CUSA13801, CUSA10249, CUSA18723 and CUSA08519 on a PS4 Slim, CUSA13801 and CUSA03173 on a PS4 Pro: no crash. We have **not** run the games from the list above.

## Known issues
- Uncharted 4 on a PS4 or PS4 Slim (CUSA00341, CUSA00918), CUSA08809, CUSA08034: crashes in beta2, cause unknown, not tested by us. Please send the log.
- x3 / x4 do not fit into every game's memory.
- Render scale needs a restart in most games.
- Render scale on a PS4 Pro: the sizes changed for 1440p and 1800p games. Please check your choice.
- In 1440p games on a PS4 Pro the FPS lock may crash the game at its start (seen in CUSA10249, cause not proven).
- Games with more than 22 command buffers per frame have no sharpening, and no frame generation together with upscaling.
- 4K with L3 on PS4 Pro is not possible yet.
- Keep only one VCFG plugin; do not combine it with other frame-rate or scaler plugins.

## Install
- Changed since beta2: if the installer says "Package already installed", delete the VCFG app from the home screen, then install the PKG and start VCFG once. Your settings stay.
- Turn on Payload Server (BinLoader in older versions) in GoldHEN, Settings > GoldHEN > Server Settings: it helps games with little free memory.
- Send logs: VCFG app, tab **06 BETA**.

## Support
We pay for the subscriptions and servers behind VCFG ourselves. Donations are open and voluntary: <https://boosty.to/melnikow/donate>. VCFG is free and stays free for everyone.

## Contributors
**[@pavivin](https://github.com/pavivin)** and **[@Melnikoff07](https://github.com/Melnikoff07)** wrote the changes in this beta.

[All contributors](https://github.com/vcfg-labs/vcfg/blob/main/CONTRIBUTORS.md)

SHA-256 of the PKG: `{{PKG_SHA256}}`
