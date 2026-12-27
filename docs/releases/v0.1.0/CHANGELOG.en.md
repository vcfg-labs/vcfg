[Русский](CHANGELOG.ru.md)

# VCFG v0.1.0

**Experimental pre-release.** The installer package has been built and validated with PkgTool but not yet run on a console. The plugin itself is the build tested on hardware with CUSA07439.

### Easy install
1. Install `VCFG_Installer_v1.00.pkg` with the GoldHEN Package Installer.
2. Launch **VCFG Installer** once: it copies `vcfg.prx` to `/data/GoldHEN/plugins/`, backs up `plugins.ini`, adds the plugin for CUSA07439 (your other plugins stay), enables FG and closes. Log: `/data/vcfg_installer.log`.
3. Start the game, wait ~20 s, hold **L3+R3 for 3 s** for the menu (FG, QUALITY/FAST, sharpness, enhance, overlay).

### Files
- `VCFG_Installer_v1.00.pkg`: installer app (title VCFG00001).
- `vcfg.prx`: the plugin, for manual install (`[CUSA07439]` section in `plugins.ini`).
- `vcfg_discovery.prx`: passive logger for compatibility reports (see docs/CONTRIBUTING.md).

### Status
Works: CUSA07439 (30 to 60). Partial or not yet: other titles, see docs/COMPATIBILITY.md.
