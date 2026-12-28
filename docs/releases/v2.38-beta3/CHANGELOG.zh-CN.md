**测试版。** 稳定版仍然是 v2.37。

## 2.38-beta2 之后的新内容
- **菜单中不再需要按 X 键**：刷新率和 Render scale 会在您停在某个数值上约一秒后自动生效。选择 100 和 120 Hz 时仍会询问是否保留，如果没有回答，主机会回到 60 Hz。
- **每个游戏单独选择 FG 路径**：在 VCFG 应用的 **01 GAMES** 选项卡中，可以为每个游戏选择 AUTO、NEW 或 CLASSIC。
- **不开帧生成也能使用锐化和抗锯齿**：VCFG 应用，**03 OVERLAY > With FG off > SHARPEN**。
- **更多游戏可以获得生成帧**：每帧发送 24 到 192 个命令缓冲区的游戏，以及唯一可用的内存位于自身显示缓冲区之后的游戏。
- **PS4 Pro 上的 Render scale** 只使用主机接受的尺寸。在 beta2 中，它可能导致游戏在启动时崩溃。如果主机拒绝某个尺寸，VCFG 不会再次尝试该尺寸。
- **100 和 120 Hz** 只有在显示器确实以该刷新率运行时才会保持开启。
- **内存**：在长时间加载期间，工作内存可以还给游戏；如果 PS4 Pro 游戏因显示预留内存太小而被拒绝，下次启动时会得到更大的预留；当游戏的内存请求被拒绝时，VCFG 会逐步归还自己的内存，只归还所需的量。
- **提示更清楚**：Payload Server 使用它在 GoldHEN 中的现用名称，建议文字能在屏幕上完整显示，并且当同一个游戏中开启了另一个帧生成插件时，会有提示告诉您。
- **其他插件**：如果另一个插件的 hook（挂钩）使用绝对跳转，VCFG 会保留它（Grand Theft Auto V CUSA00419）。
- **VCFG 应用**：列表中最多可显示 1024 个游戏，游戏库较大时图标更小。
- **菜单的按键**：短按两次后，现在会提示您这些按键需要按住。

## 请帮忙测试这些游戏
以前，帧生成无法在 EA Sports FC 27（CUSA57220）、GRID Legends（CUSA28261）、Assassin's Creed Mirage（CUSA33151）、The Crew 2（CUSA08600、CUSA09665）、Watch Dogs 2（CUSA04295、CUSA04294）、Far Cry 4（CUSA00496） 和 DRIVECLUB（CUSA00003） 中启动，因为它们发送的命令缓冲区太多。现在可以了。**请留意画面闪烁、HUD 重影或变慢的情况，并发送日志和照片，即使一切正常也请发送**：我们的日志看不出画面错误。如果只想关闭这一项，请把一个名为 `flip64`、内容为 `0` 的文件放入 `/data/bb_probe/`，然后重新启动游戏。

## 如果游戏崩溃或卡死
**只需重新启动游戏，不要在菜单里关闭 FG。** 下次启动时，VCFG 会为这个游戏关闭测试功能。如果您手动关闭 FG，我们就收不到说明故障原因的报告。

## 已测试
- PS4 Slim（Sekiro: Shadows Die Twice CUSA13801、The Last of Us Part II CUSA10249、Elden Ring CUSA18723、Red Dead Redemption 2 CUSA08519）：启动 26 次，没有崩溃。PS4 Pro（Sekiro: Shadows Die Twice CUSA13801、Bloodborne CUSA03173）：短时间运行，没有崩溃。
- 延迟：与 beta2 相比没有可测量的差别。
- 大量命令缓冲区：只在 PS4 Slim 上用一个添加了额外空命令缓冲区的测试版本测试过。不超过 192 个缓冲区时，每一帧都成功生成；超过 192 个时，帧生成和屏幕上的计数器会停止，数量降下来后帧生成会恢复。**我们没有运行过这类真实游戏。**
- 加载期间的内存：在 PS4 Slim 上的 Sekiro: Shadows Die Twice（CUSA13801）中有效。游戏一直占用这部分内存的情况没有出现过。
- PS4 Slim 上的 100 和 120 Hz（Sekiro: Shadows Die Twice CUSA13801）：运行 7 次，没有崩溃。
- PS4 Pro 上的 Render scale（Minecraft CUSA00265）：四个尺寸都有效，每个只启动过一次，而且只到主菜单。
- 此版本中没有在主机上运行过的内容：1440p 游戏中的 FPS lock、PS4 Pro 上的 100 和 120 Hz、被主机拒绝的尺寸、唯一可用的内存位于显示缓冲区之后的游戏，以及逐步归还内存。

## 已知问题
- PS4 或 PS4 Slim 上的 Uncharted 4（CUSA00341、CUSA00918）：在 beta2 中，开启帧生成后，部分启动会在出现第一个画面几秒后崩溃。我们还不知道原因，也没能测试这个游戏。如果遇到这种情况，请发送日志。
- Shadow of the Colossus（CUSA08809、CUSA08034）中的崩溃也还没有找到原因。
- x3 / x4 并不适合所有游戏的内存。
- 大多数游戏更改 Render scale 后需要重启。
- PS4 Pro 上的 Render scale：对于 1440p 和 1800p 游戏，菜单中的尺寸现在有所不同，请检查您的选择。在某个游戏中第一次使用时，请一直玩到屏幕上出现 3D 场景，让 VCFG 记下游戏的尺寸，然后再重新启动一次游戏：在此之后尺寸才会改变。
- 在 PS4 Pro 上的 1440p 游戏中，FPS lock 可能会让游戏在启动后立即崩溃（在 The Last of Us Part II CUSA10249 中出现过，原因尚未证实）。
- 每帧超过 22 个命令缓冲区的游戏没有锐化，也不能同时使用帧生成和放大。
- PS4 Pro 上暂时不能同时使用 4K 和 L3。
- 只保留一个 VCFG 插件，不要与其他帧率或缩放插件一起使用。

## 安装
- 这一点与 beta2 不同：如果安装程序显示 "Package already installed"（软件包已安装），请从主屏幕删除 VCFG 应用，然后安装 PKG，并启动一次 VCFG。您的设置保存在应用之外。要退回 2.37，也请这样操作。
- 在 GoldHEN 中打开 Payload Server（旧版本中叫 BinLoader），位置是 Settings > GoldHEN > Server Settings：对剩余内存少的游戏有帮助。
- 日志对我们很有用：VCFG 应用，**06 BETA** 选项卡。
