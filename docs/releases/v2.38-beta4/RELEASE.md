# VCFG v2.38-beta4 (test version): repairs beta3, please install it by hand

**Test version.** The stable release is still v2.37.

## IMPORTANT: install it by hand
**This update does not come by itself. If you use 2.38-beta3, please install beta4 now.** The beta3 package was not complete.
1. Download `VCFG_v2.38-beta4.pkg` below and copy it to a USB stick.
2. On the PS4: GoldHEN > Debug Settings > Package Installer. Choose the file.
3. The console says "already installed"? Choose **Yes**. If that does not work: delete the VCFG app on the home screen and install the file again. Your settings stay.
4. **Open the VCFG app once** and wait until you see your games. Done.

## Fixed since 2.38-beta3
- **Files were missing in the beta3 package.** New players had no search for game vectors and no extra memory, so frame generation looked worse. The files are back, and VCFG now puts them back by itself when they are gone.
- **Some games (43 in our logs) crashed a few seconds after frame generation started.** VCFG now recognises them and leaves frame generation off there. Real support is in work.
- **`plugins.ini` was full of games you do not have.** Now it has only the games on your console. Lines of other plugins stay.
- **PS4 Pro**: a crash in games that switch between a 4K menu and 1080p play (not tested on a Pro yet).

## Good to know
- **New game installed? Open the VCFG app once.** Until then there is no frame generation in it.
- Uncharted 4 still crashes with frame generation on. The repair comes with the next beta. Until then switch frame generation off for this one game: VCFG app, tab **01 GAMES**, press X on the game.
- A game crashed? Just start it again and send the log: VCFG app, tab **06 BETA**. Do not press TURN OFF or WIPE ALL before that.

## Support
We pay for the subscriptions and servers behind VCFG ourselves. Donations are open and voluntary: <https://boosty.to/melnikow/donate>. VCFG is free and stays free for everyone.

## Contributors
**[@pavivin](https://github.com/pavivin)** and **[@Melnikoff07](https://github.com/Melnikoff07)** wrote the changes in this beta. [All contributors](https://github.com/vcfg-labs/vcfg/blob/main/CONTRIBUTORS.md)

SHA-256 of the PKG: `{{PKG_SHA256}}`
