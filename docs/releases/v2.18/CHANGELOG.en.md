[Русский](CHANGELOG.ru.md)

# VCFG v2.18

- New: the in-game menu hotkey is chosen in the app (OVERLAY tab, "Menu hotkey"): L3+R3 (default), L1+R1+L3+R3, L2+R2+L3+R3 or L1+R1+L2+R2. Not tested on every console yet, please report problems.
- Games installed on an external HDD are detected, and the app searches more places for their picture. If a game still has no picture, attach /data/vcfg_launcher.log to an issue.
- Games that are not installed are no longer listed.
- Games that are not verified yet (EXPERIMENTAL): our buffers are registered as a separate group, an attempt to fix a crash right after the start on some titles (for example CE-34878-0 on CUSA04841). Two-buffer games get a frame copy, still experimental.
- Bug report: "FG frames" now counts only generated frames; OSD/post injections are shown separately. The trace logs when a game changes its frame rate (for example 30 to 60 on a menu).
- Scene-change threshold can be set per game for testers (cut_blocks_<TITLE> in /data/bb_probe), default unchanged.

Install: put the package in /data/pkg, install it with the GoldHEN Package Installer, start VCFG once. Open the app once after installing, it re-maps the plugins.

SHA-256 VCFG_v2.18.pkg: 675a66bde5bc112a097e86d7b910f24b41cb26960b981fc12a0ac31b31af491c
