# Compatibility — v2.36

**Evidence audit: 2 November 2026 (Moscow).** [Release notes](https://github.com/vcfg-labs/vcfg/releases/tag/v2.36).

Reviewed **4,793 SHA-256-verified original text files** (4,798 saved attachment records), including all 4,760 VPS records in the intake snapshot. VPS cutoff: **14:46 MSK**; Discord collection cutoff: **14:36 MSK**. Also searched 4,828 stored Discord messages. The 196 skipped attachments were media/packages/other non-log files, not omitted text logs.

The archive contains 138 files with only v2.36 session stamps, 4,381 historical files, 273 mixed-version files and 1 without an attributable plugin version. There are **49 CUSA IDs with eligible v2.36 runtime evidence** and 629 across all archived explicit plugin versions.

## Read the results correctly

- **FG OBSERVED:** generated presentations are recorded and the trace reaches at least 120 seconds; no competing crash/inactive or telemetry-symptom observation in this eligible sample. This does not establish visual quality, audio, gameplay coverage or long-term stability.
- **SHORT FG TRACE:** generated output is recorded, but the available trace is shorter than 120 seconds.
- **MIXED:** generated output plus crash/inactive or telemetry-symptom evidence exist for this CUSA; configurations and launches can differ.
- **CRASH LOGGED:** a crash marker exists and no positive generated-output observation met the criteria. This does not prove VCFG caused the crash.
- **FG INACTIVE:** inert/safe/off state is recorded without proven generation. User-disabled FG is not proof of incompatibility.
- **INSUFFICIENT:** startup or runtime evidence exists, but it proves neither generated output nor a crash.
- **UNSUPPORTED:** a known release limitation overrides short positive telemetry.

Each row is specific to the **exact CUSA**, not every regional alias. No support is inferred from the launcher list, installed-game inventory, release-fix list, or a host trace replay. Current/previous files and boot/crash records are separate observations; repeated uploads are deduplicated by section content, not counted as independent users or sessions. Mixed-version originals and unversioned sections are excluded from the primary v2.36 verdicts. A version stamp does not verify the exact PRX binary hash.

Trace elapsed time below is time since startup in the strongest positive trace, **not verified gameplay duration or continuous FG time**. Hardware is reported only when a runtime `neo` marker is available; unknown values are left unknown. Resolution is the observed source-buffer layout, not the TV/HDR output mode. The artifact does not establish a game update version. See the [evidence index](compatibility-evidence.json) for report IDs, original SHA-256 and section SHA-256.

## Current runtime evidence

| CUSA | Result | Console / source buffers | Observation | Evidence |
|---|---|---|---|---|
| CUSA00191 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 332s; crash marker in boot/trace; causality unproven; inert/safe/off observation | #1960FC |
| CUSA00265 | **SHORT FG TRACE** | Base/Slim; 1920x1080 | FG logged; trace reaches 23s | #B60B4A |
| CUSA00359 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 7s; crash marker in boot/trace; causality unproven | #ED2D8C |
| CUSA00411 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 301s; crash marker in boot/trace; causality unproven | #A8FD0C, #C979FF, #ED0A40 |
| CUSA00419 | **FG OBSERVED** | Base/Slim; 1920x1080 | FG logged; trace reaches 288s | #899A18 |
| CUSA00462 | **FG OBSERVED** | Base/Slim; 1920x1080 | FG logged; trace reaches 1110s | #5A1A3B, #6F766D |
| CUSA00744 | **FG OBSERVED** | Base/Slim; 1920x1080 | FG logged; trace reaches 1034s | #5A1A3B, #6F766D |
| CUSA01015 | **FG INACTIVE** | Base/Slim; 1920x1080 | inert/safe/off observation; telemetry symptom flag: LOW_FPS_LOCK | #D07DD6 |
| CUSA03041 | **MIXED** | Pro; 1920x1080 | FG logged; trace reaches 1082s; inert/safe/off observation | #EF1FC9 |
| CUSA04488 | **INSUFFICIENT** | unknown; 1920x1080 | startup/trace only; no generated output proven | #58870A, #61A97F |
| CUSA07319 | **SHORT FG TRACE** | Base/Slim; 1920x1080 | FG logged; trace reaches 22s | #2347CC |
| CUSA07820 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 118s; crash marker in boot/trace; causality unproven; inert/safe/off observation | #166190, #42074A, #46A7AC |
| CUSA07875 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 50s; crash marker in boot/trace; causality unproven | #6E70CE |
| CUSA07990 | **INSUFFICIENT** | unknown; 1920x1080 | startup/trace only; no generated output proven | #8B1496 |
| CUSA08519 | **FG INACTIVE** | Base/Slim; 1920x1080 | inert/safe/off observation | #4F5071, #710086, #9B22E5 |
| CUSA09249 | **FG INACTIVE** | Base/Slim; 1920x1080 | inert/safe/off observation | #2BFB41 |
| CUSA10212 | **CRASH LOGGED** | Pro; 3840x2160 | crash marker in boot/trace; causality unproven | #9100DC |
| CUSA10213 | **CRASH LOGGED** | Pro; 3840x2160 | crash marker in boot/trace; causality unproven; inert/safe/off observation | #646E39, #A9449F |
| CUSA10237 | **UNSUPPORTED** | Base/Slim; 1920x1080 | disabled per v2.36 release notes; short FG telemetry does not override the known crash | #10295D, #2DE659, #5D4E98 |
| CUSA10326 | **FG OBSERVED** | Pro; 2560x1440 | FG logged; trace reaches 181s | #EF1FC9 |
| CUSA11456 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 496s; crash marker in boot/trace; causality unproven; inert/safe/off observation | #4CDABA, #7E9166, #AD98C9 |
| CUSA11995 | **INSUFFICIENT** | Pro; 3840x2160 | startup/trace only; no generated output proven | #06A49F |
| CUSA12771 | **FG INACTIVE** | Base/Slim; 1920x1080 | inert/safe/off observation | #730C8B, #95B810, #FF5C7A |
| CUSA13323 | **MIXED** | Base/Slim/Pro; 1920x1080/3840x2160 | FG logged; trace reaches 331s; crash marker in boot/trace; causality unproven; inert/safe/off observation | #E57A63, #FBDAE3 |
| CUSA14655 | **FG INACTIVE** | Pro; 3840x2160 | inert/safe/off observation | #EF1FC9 |
| CUSA15633 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 132s; inert/safe/off observation; telemetry symptom flag: LOW_FPS_LOCK | #B54EF8, #BF88B8, #CA9827 |
| CUSA18097 | **FG INACTIVE** | Pro; 1920x1080 | inert/safe/off observation; current community report: menu hotkey does not open overlay | #EF1FC9 |
| CUSA18676 | **CRASH LOGGED** | Base/Slim; resolution unknown | crash marker in boot/trace; causality unproven | #752535 |
| CUSA18723 | **CRASH LOGGED** | Pro; 3200x1800 | crash marker in boot/trace; causality unproven | #997848 |
| CUSA18740 | **CRASH LOGGED** | Base/Slim/Pro; 1920x1080/3840x2160 | crash marker in boot/trace; causality unproven; inert/safe/off observation | #3CF4F3, #761D46, #96A3F4 |
| CUSA19035 | **UNSUPPORTED** | unknown; unknown | disabled in the launcher; crashes 3/3 starts inside the hook trampoline ~10s after the first VideoOutOpen, also in passive safe state 2 | - |
| CUSA24705 | **SHORT FG TRACE** | Pro; 3200x1800 | FG logged; trace reaches 37s | #F52488 |
| CUSA26347 | **SHORT FG TRACE** | Base/Slim; 1920x1080 | FG logged; trace reaches 25s | #682E90, #9586BB |
| CUSA26506 | **SHORT FG TRACE** | Base/Slim; 1920x1080 | FG logged; trace reaches 39s | #19A88A |
| CUSA26619 | **FG INACTIVE** | Base/Slim; 1920x1080 | inert/safe/off observation | #D07DD6 |
| CUSA28561 | **MIXED** | Base/Slim/Pro; 1920x1080/3200x1800 | FG logged; trace reaches 44s; crash marker in boot/trace; causality unproven; telemetry symptom flag: AUDIO_DM_STARVATION | #0A8A2C, #40596A |
| CUSA28863 | **FG INACTIVE** | Pro; 3200x1800 | inert/safe/off observation | #EF1FC9 |
| CUSA31695 | **SHORT FG TRACE** | Base/Slim; 1920x1080 | FG logged; trace reaches 20s | #2FC876 |
| CUSA33151 | **FG OBSERVED** | Base/Slim/Pro; 1920x1080/2560x1440 | FG logged; trace reaches 323s | #4F26A5, #8EC4C8 |
| CUSA33387 | **CRASH LOGGED** | Base/Slim; 1920x1080 | crash marker in boot/trace; causality unproven | #EB48B6 |
| CUSA33388 | **FG OBSERVED** | Base/Slim; 1280x720/1920x1080 | FG logged; trace reaches 121s | #79C111 |
| CUSA34016 | **FG INACTIVE** | Pro; 1920x1080 | inert/safe/off observation | #A8FD0C |
| CUSA36843 | **FG OBSERVED** | Base/Slim; 1920x1080 | FG logged; trace reaches 970s | #D07DD6 |
| CUSA42378 | **INSUFFICIENT** | Pro; 1920x1080 | startup/trace only; no generated output proven | #ED24E7 |
| CUSA43772 | **SHORT FG TRACE** | Base/Slim; 1920x1080 | FG logged; trace reaches 18s | #04F9F0, #9CC47B |
| CUSA43932 | **CRASH LOGGED** | Base/Slim; 1920x1080 | crash marker in boot/trace; causality unproven | #55A4CC |
| CUSA44372 | **FG INACTIVE** | Base/Slim; 1920x1080 | inert/safe/off observation; telemetry symptom flag: LOW_FPS_LOCK | #899A18 |
| CUSA44878 | **FG INACTIVE** | Pro; 1920x1080 | inert/safe/off observation | #880803 |
| CUSA57220 | **MIXED** | Base/Slim; 1920x1080 | FG logged; trace reaches 79s; inert/safe/off observation; telemetry symptom flag: LOW_FPS_LOCK | #899A18, #D07DD6 |
| CUSA81396 | **INSUFFICIENT** | unknown; 1920x1080 | startup/trace only; no generated output proven | #66EF5E |

## Games reported as working (Discord, October-December 2026)

This list has **positive reports only**. It does not list known problems, and other users may have different results with the same game. The reports are from users, for different VCFG versions, and we did not test them. A dash means that the user did not give the value. If a game is not in the list, it can still work.

| Game | CUSA | Console, firmware | VCFG | User result | Report |
|---|---|---|---|---|---|
| Absolum | - | - | - | 60 fps with no drops | [thread](https://discord.com/channels/1561812282273431703/1566497436871041145) |
| Alien: Isolation | CUSA00363 | Slim, 12.50 | - | works perfectly | [thread](https://discord.com/channels/1561812282273431703/1562047553548193792) |
| Ark: Survival Evolved | - | - | 2.35 | works, 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562966361490063400) |
| Assassin's Creed IV: Black Flag | CUSA00009 | Slim, 13.52 | 2.14 | mostly 60 fps, 20 min test | [thread](https://discord.com/channels/1561812282273431703/1561988381515325544) |
| Assassin's Creed IV: Black Flag | CUSA00010 | - | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1573487967694094386) |
| Assassin's Creed Mirage | - | base, 11.00 | 2.30 | works, 50-60 fps | [thread](https://discord.com/channels/1561812282273431703/1562960304755707966) |
| Assassin's Creed Valhalla | - | - | - | 50-60 fps | [thread](https://discord.com/channels/1561812282273431703/1571953563586928640) |
| Call of Duty: Black Ops 6 (split screen) | - | - | - | stable with the 30 fps lock | [thread](https://discord.com/channels/1561812282273431703/1562410173627109396) |
| Crash Team Racing Nitro-Fueled | - | base | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562894934661406760) |
| Cyberpunk 2077 | CUSA16596 | Slim, 13.52 | 2.36, 2.37-beta14 | works, 50-60 fps | [thread](https://discord.com/channels/1561812282273431703/1572694752053166080) |
| Cyberpunk 2077 | - | base | - | works with the 60 fps lock | [thread](https://discord.com/channels/1561812282273431703/1567048346252615761) |
| Dark Souls III | - | - | - | very stable 60 fps | [thread](https://discord.com/channels/1561812282273431703/1561883861946736751) |
| Days Gone | - | Slim | - | stable 60 fps | [thread](https://discord.com/channels/1561812282273431703/1567144759485792316) |
| Driveclub | CUSA00003 | Slim, 13.50 | - | smooth 60 fps | [thread](https://discord.com/channels/1561812282273431703/1574822115885056050) |
| Driveclub | CUSA00093 | PS4, 10.01 | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562052329304494120) |
| Elden Ring | - | base | 2.36 | works | [thread](https://discord.com/channels/1561812282273431703/1567282109100589190) |
| Elden Ring (game v1.08) | - | Slim, 9.00 | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562022900972785685) |
| Fallout 4 | - | Slim, 13.52 | - | stable 60 fps | [thread](https://discord.com/channels/1561812282273431703/1563101637260607509) |
| Far Cry 3 Classic Edition | - | Pro | - | works | [thread](https://discord.com/channels/1561812282273431703/1571706546730311710) |
| Far Cry 6 | - | Slim | - | stable 60 fps | [thread](https://discord.com/channels/1561812282273431703/1569413757241794670) |
| Ghost of Tsushima | CUSA11456 | Slim, 13.02 | 2.33 | works with a custom setup | [thread](https://discord.com/channels/1561812282273431703/1563698275947651174) |
| God of War (2018) | CUSA07410 | - | - | works | [thread](https://discord.com/channels/1561812282273431703/1565668651414065182) |
| God of War Ragnarok | CUSA34384 | Slim, 12.02 | 2.27 | stable 60 fps, 20 min test | [thread](https://discord.com/channels/1561812282273431703/1562737419076374559) |
| Granblue Fantasy: Relink | - | base | - | smooth | [thread](https://discord.com/channels/1561812282273431703/1562894172552302662) |
| Grand Theft Auto Online | CUSA00419 | Slim | 2.14 | works, 30 min test | [thread](https://discord.com/channels/1561812282273431703/1562284007217958943) |
| High on Life | - | Slim, 13.52 | - | 40-60 fps | [thread](https://discord.com/channels/1561812282273431703/1566920632602464406) |
| Hitman | - | - | - | works with the 30 fps lock | [thread](https://discord.com/channels/1561812282273431703/1562050162795221022) |
| Metaphor: ReFantazio | - | Slim, 13.52 | - | 60 fps most of the time | [thread](https://discord.com/channels/1561812282273431703/1563101637260607509) |
| Monster Hunter: World | - | - | - | works | [thread](https://discord.com/channels/1561812282273431703/1562250208291852309) |
| MotoGP 24 | CUSA45988 | Slim, 13.52 | - | 60 fps from 30, 15 min test | [thread](https://discord.com/channels/1561812282273431703/1561983707437596723) |
| Okami HD | CUSA08418 | base | - | works after an update | [thread](https://discord.com/channels/1561812282273431703/1562152115952951379) |
| Ratchet & Clank | - | - | - | very smooth 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562459715932266596) |
| Red Dead Redemption | - | - | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562122660220244060) |
| Resident Evil 2 Remake | - | base | 2.24 | smooth 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562247315899809792) |
| Resident Evil 4 Remake | CUSA33388 | Slim, 10.01 | - | works on default settings | [thread](https://discord.com/channels/1561812282273431703/1562038136958099538) |
| Resident Evil: Origins Collection | CUSA03178 | PS4, 10.01 | 2.28 | works | [thread](https://discord.com/channels/1561812282273431703/1562841869283762187) |
| Ride 3 | - | Pro | - | works | [thread](https://discord.com/channels/1561812282273431703/1571706546730311710) |
| Rocket League | CUSA01163 | Slim, 11.00 | - | 60 fps (50 without VCFG) | [thread](https://discord.com/channels/1561812282273431703/1562219319331655812) |
| S.T.A.L.K.E.R.: Shadow of Chernobyl | CUSA43932 | - | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1563379092106117231) |
| Sekiro: Shadows Die Twice | - | base, 13.52 | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1564246341280989295) |
| Shadow of the Colossus | - | Slim, 11.52 | 2.34 | works | [thread](https://discord.com/channels/1561812282273431703/1564117211331960872) |
| Sonic Racing: CrossWorlds | - | - | - | 50-60 fps | [thread](https://discord.com/channels/1561812282273431703/1566595151172739264) |
| Sonic X Shadow Generations | - | Slim, 13.52 | - | mostly smooth 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562025028692738119) |
| Team Sonic Racing (3-4 players) | - | - | - | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1562445907562074175) |
| Tom Clancy's Ghost Recon Wildlands | - | - | - | works | [thread](https://discord.com/channels/1561812282273431703/1562894323614228530) |
| Valentino Rossi: The Game | - | Pro | - | works | [thread](https://discord.com/channels/1561812282273431703/1571706546730311710) |
| Watch Dogs | - | base | - | stable 60 fps | [thread](https://discord.com/channels/1561812282273431703/1572127744551292978) |
| Watch Dogs 2 | - | - | 2.34 | 60 fps | [thread](https://discord.com/channels/1561812282273431703/1564052881378779307) |

The [community list of working games](https://discord.com/channels/1561812282273431703/1561834415519174716/1562544408682045443) (edited 13 December 2026) also has: Batman: Arkham Knight, Battlefield 4, Burnout Paradise Remastered, Dragon's Crown Pro, Hot Wheels Unleashed 2, Minecraft: Story Mode, Persona 5, Saints Row: The Third Remastered, The Crew 2, Toy Story 3, Transformers: Fall of Cybertron. It gives no CUSA IDs.

## Frame generation in new logs (December 2026)

These games made generated frames, and the game ran for at least 120 seconds, in reports received until 15 December 2026. This list is also **positive only**: the same CUSA can have crash reports. The time is the time since the game start, not the time with frame generation on. It does not change the v2.36 verdicts above.

| CUSA | VCFG | Longest run | Report |
|---|---|---|---|
| CUSA00003 | 2.36 | 340s | #9420F2 |
| CUSA00128 | 2.36 | 250s | #8BD3A3 |
| CUSA00129 | 2.36 | 3631s | #9D6925 |
| CUSA00411 | 2.36 | 610s | #CF227D |
| CUSA00419 | 2.36 | 2819s | #EA7B68 |
| CUSA00556 | 2.36 | 333s | #EA7B68 |
| CUSA00744 | 2.36 | 167s | #8BD3A3 |
| CUSA00900 | 2.36 | 379s | #D96BDF |
| CUSA00918 | 2.36 | 194s | #70F787 |
| CUSA01015 | 2.36 | 7737s | #ECE54F |
| CUSA01799 | 2.36 | 179s | #20D67D |
| CUSA01968 | 2.36 | 220s | #306CAE |
| CUSA02344 | 2.36 | 277s | #62CE5B |
| CUSA02902 | 2.36 | 7651s | #EA7B68 |
| CUSA03041 | 2.36 | 777s | #50F170 |
| CUSA03173 | 2.36 | 4725s | #7253BF |
| CUSA03214 | 2.36 | 2527s | #62CE5B |
| CUSA03842 | 2.36 | 134s | #9D6925 |
| CUSA04294 | 2.36 | 203s | #D96BDF |
| CUSA05573 | 2.36 | 1972s | #A71B79 |
| CUSA07202 | 2.36 | 264s | #9737CA |
| CUSA07439 | 2.36 | 46987s | #7253BF |
| CUSA08519 | 2.36 | 2035s | #ECE54F |
| CUSA08751 | 2.36 | 681s | #A95DF8 |
| CUSA08809 | 2.36 | 2843s | #62CE5B |
| CUSA08966 | 2.36 | 741s | #ECE54F |
| CUSA09072 | 2.36 | 323s | #447827 |
| CUSA09193 | 2.36 | 120s | #9D23CD |
| CUSA09209 | 2.36 | 268s | #9737CA |
| CUSA09303 | 2.36 | 342s | #465CA6 |
| CUSA10249 | 2.36 | 10484s | #9D23CD |
| CUSA11253 | 2.36 | 3197s | #EA7B68 |
| CUSA11260 | 2.36 | 330s | #465CA6 |
| CUSA11456 | 2.36 | 6455s | #3E8465 |
| CUSA13323 | 2.36 | 772s | #ECE54F |
| CUSA13795 | 2.36 | 1354s | #22A2A3 |
| CUSA13801 | 2.36 | 2138s | #5B3439 |
| CUSA14046 | 2.36 | 568s | #8BD3A3 |
| CUSA14204 | 2.36 | 1890s | #8BD3A3 |
| CUSA15284 | 2.36 | 236s | #447827 |
| CUSA15716 | 2.36 | 305s | #9737CA |
| CUSA16579 | 2.36 | 1215s | #7253BF |
| CUSA16596 | 2.36 | 6731s | #210534 |
| CUSA18723 | 2.36 | 2171s | #5B3439 |
| CUSA18723 | 2.37-beta20 | 1047s | #152A20 |
| CUSA19439 | 2.36 | 305s | #7C4D37 |
| CUSA28561 | 2.36 | 771s | #EA7B68 |
| CUSA28863 | 2.36 | 44195s | #7253BF |
| CUSA31498 | 2.36 | 241s | #F0A7F8 |
| CUSA33151 | 2.36 | 402s | #7F4D55 |
| CUSA33388 | 2.36 | 1228s | #F0A7F8 |
| CUSA34384 | 2.36 | 156s | #7253BF |
| CUSA34386 | 2.36 | 444s | #9737CA |
| CUSA36843 | 2.36 | 324s | #A95DF8 |
| CUSA57220 | 2.36 | 6580s | #8DD9FE |

## 2.38-beta5 test runs (30 December 2026)

Test runs by the maintainers with the public build of commit b5f4e999. They do not change the v2.36 verdicts above.

**PS4 Pro, game played:** frame generation was on with no missed frame and no crash in CUSA03173 (netpool), CUSA08308 (classic_236, 4K, from the first start) and CUSA00512 (canvas_full). These runs are also in the [update](compatibility-evidence-update.json).

**PS4 Slim, short automatic starts** (60 Hz x2, frame generation setting on): each start took 60 to 125 seconds, mostly logos, title scene and menu. It was not play. The result means: started, no crash, no missed frame. These starts are not in the update file and do not change any status in the player table. Add new rows at the end.

| CUSA | Path | FG | Missed frames |
|---|---|---|---|
| CUSA13801 | canvas_full, netpool | yes | 0 |
| CUSA08519 | canvas_full, netpool | yes | 0 |
| CUSA18723 | canvas_full, netpool | yes | 0 |
| CUSA05571 | canvas_full, netpool | yes | 0 |
| CUSA04529 | canvas, netpool 10 bit | yes | 0 |
| CUSA08609 | canvas_full, netpool | yes | 0 |
| CUSA33388 | native 60, FG not needed | no | 0 |
| CUSA08519 | canvas_full, netpool | yes | 0 |
| CUSA04529 | canvas, netpool 10 bit | yes | 0 |
| CUSA10249 | canvas, netpool 10 bit | yes | 0 |
| CUSA09171 | native 60, FG not needed | no | 0 |
| CUSA00411 | canvas_full, netpool | yes | 0 |
| CUSA05571 | canvas_full, netpool | yes | 0 |
| CUSA18723 | canvas_full, netpool | yes | 0 |
| CUSA02532 | native 60, FG not needed | no | 0 |
| CUSA05952 | late start behind a 60 fps menu, then canvas, netpool | yes | 0 |
| CUSA11751 | native 60, FG not needed | no | 0 |
| CUSA20499 | native 60, FG not needed | no | 0 |
| CUSA01113 | native 60, FG not needed | no | 0 |
| CUSA16799 | native 60, FG not needed | no | 0 |
| CUSA10416 | native 60, FG not needed | no | 0 |
| CUSA17419 | canvas_full, netpool | yes | 0 |
| CUSA17419 | canvas_full, netpool | yes | 0 |
| CUSA08609 | canvas_full, netpool | yes | 0 |
| CUSA33388 | native 60, FG not needed | no | 0 |

**PS4 Slim, game motion vectors confirmed in play:** CUSA04529, CUSA08519, CUSA08609, CUSA09171, CUSA10249, CUSA13801, CUSA18723 and CUSA33388. These sessions of a few minutes used development builds of the same code line. This confirms the vectors only; it is not a compatibility verdict. CUSA16799 ran at 120 fps (FPS lock 120) without frame generation.

Seen on the same day, outside these starts: CUSA10249 with Upscaling on crashes while a smaller size is tried. This is a known problem.

## Additional community evidence

[CUSA18097 report, 1 November](https://discord.com/channels/1561812282273431703/1561812285608034305/1566343015943897168): the author explicitly reports v2.36 on a base console, no crash, and a non-opening overlay hotkey. This is a **PARTIAL community result**, not proof of active FG. The same message labels CUSA24705 as **v2.35**; that complaint is historical and is not reassigned to v2.36. Pre-release development summaries are not counted as user compatibility tests.

## Known release limitations

- **CUSA10237 remains unsupported:** disable VCFG for it. The release reports native 60 FPS and a crash with VCFG on base PS4; short generated-frame traces do not establish a working gameplay session.
- **CUSA19035 is unsupported:** disable VCFG for it (the launcher keeps it off). It crashed 3 of 3 starts inside the hook trampoline about 10 s after the first VideoOutOpen, also in passive safe state 2 (hooks only observe).
- Keep only one VCFG plugin active. Other VCFG PRX files or frame-rate/scaler plugins can cause crashes.
- Repeating-texture shimmer, thin-object flicker and bright-sky character halos are reduced, not eliminated.
- Fast timer pacing is excluded for the CUSA01439 family.

## Historical archive

A separate [v2.35 compatibility audit](COMPATIBILITY_v2.35.md) covers 237 exact CUSA IDs using the same evidence rules.

[Historical runtime index](COMPATIBILITY_HISTORY.md) covers CUSA IDs with explicit older-version evidence. These results are **not current compatibility claims**. Current release fixes and historical successful starts do not replace a v2.36 retest.

## Report or correct a result

Include exact VCFG build, CUSA/game update, console/firmware/GoldHEN, resolution/HDR, Quality/Fast/Sharp, engine/buffers, AUTO/CUSTOM and recipe, other plugins, reproduction, duration and FG OFF comparison. Attach `vcfg_report.txt` or a successful upload `#ID`; use the [reporting workflow](CONTRIBUTING.md). A title absent from this table has no eligible v2.36 runtime observation in this snapshot, not an automatic failure.
