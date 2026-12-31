# VCFG: common questions

Stable version: 2.37. Test version: 2.38 beta (this text is for 2.38-beta5). "(2.38 beta)" marks things that only the test version has.

### 1. Is it safe? Heat, ban?
VCFG is experimental: you use it at your own risk, and some games crash. It works the GPU harder to make the extra frames. Play offline, single-player.

### 2. Does my game work?
Look it up by CUSA ID in the [compatibility table](https://github.com/vcfg-labs/vcfg/blob/main/docs/COMPATIBILITY_PLAYERS.md). A game that is not there has no report yet; that does not mean it fails.

### 3. Which consoles?
PS4 Base (Phat), Slim and Pro with GoldHEN. 4K with FG mode Quality (the big neural network) on a Pro is not possible yet (2.38 beta).

### 4. How do I install or update?
Install the PKG, turn on GoldHEN > Settings > Plugins, start VCFG once, then restart the game. If you see "Package already installed", delete the VCFG app first and install again; your settings stay.

### 5. How do I remove it?
Deleting the app does NOT remove the plugin. First open 04 PLUGIN and press R2 twice (WIPE ALL): this also deletes the VCFG settings and logs. Then restart the game, then delete the app.

### 6. What is Payload Server (BinLoader)? (2.38 beta)
A GoldHEN switch: Settings > GoldHEN > Server Settings > Payload Server (BinLoader in older versions). It helps games with little free memory. It needs no internet; keep it on while you play.

### 7. How does 120 Hz work? (2.38 beta)
You need a display that takes 1920x1080 at 120 Hz. The console asks if you want to keep the rate; with no answer it goes back to 60 Hz by itself. If the screen is black, wait about 15 seconds, and if the picture does not return, close the game.

### 8. What do x2, x3, x4 mean?
One, two or three generated frames for each real one. x3 needs 100 or 120 Hz, x4 needs 120 Hz, and they do not fit into every game's memory (x3 and x4: 2.38 beta). x2 doubles what the game really makes: 25 becomes about 50, not 60.

### 9. The game got heavier or stutters with VCFG
Making frames costs GPU time, so the game can draw fewer real ones. Try FG mode Performance, x2, FPS lock 30 and Upscaling Quality (2.38 beta; in beta1 to beta4 the rows were called FG version, value 2.37, and Render scale).

### 10. Is there input lag?
Yes, some: the generated frame is shown before the real one, so the real one waits. We have no measured number to give you.

### 11. Wrong colours, or frame generation does not start
Turn HDR off in the PS4 video settings and in the game, then restart the game.

### 12. "FG needs one more start", "this game leaves no memory", or frame generation stays off
Some games use up the memory before VCFG can start. If VCFG asks for one more start, close the game and start it again: the next start keeps some memory for VCFG. If it says that the game leaves no memory, turn on Payload Server and use x2 (2.38 beta). Some games cannot run it at all.

### 13. Other apps or games crash at start since I installed VCFG
Use TURN OFF in 04 PLUGIN and restart the console. To clean by hand, edit /data/GoldHEN/plugins.ini over FTP and find the `[CUSAxxxxx]` headers of games you do not have; where the only line below is a VCFG plugin, delete the header and that line. Keep `[default]` and the lines of other plugins, and keep a copy of the file. Up to 2.38-beta3 the VCFG app writes the entries again when you open it.

### 14. The menu or the FPS counter does not show
Wait about 20 seconds in the game, then hold L3+R3 for 3 seconds (or your own Menu hotkey). With FG off the game runs without VCFG; for a counter only, set 03 OVERLAY > With FG off > OVERLAY ONLY.

### 15. How do I send a useful report? What about the DualShock?
Do not TURN OFF or WIPE first. In 04 PLUGIN press Triangle (debug log on), repeat the problem, then press Circle and note the report ID and your VCFG ID. For pad lag or disconnects, also say whether it happens without VCFG.

### 16. A game does not get smoother, or something is wrong. What should I set?
Play the game for a minute, close it and open 05 CHECK-UP in the VCFG app (2.38 beta). It says in one sentence what the last start did, with the numbers, and offers at most one change: Cross does it, Cross again takes it back. If VCFG has given something up in that game after a failure, R3 (RETRY) makes it try again. Triangle lists old recordings and logs, of games you no longer have for example, and deletes them.

### 17. Can I switch the messages in the corner off?
Yes: 03 OVERLAY > Notifications > OFF, for all games, from the next start of a game. The in-game menu, the counter and the question about 120 Hz stay.
