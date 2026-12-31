**测试版。** 稳定版仍然是 v2.37。

## 重要：请手动安装
**这个更新不会自动送达。**
1. 从本页面下载 `VCFG_v2.38-beta5.pkg`，并复制到 U 盘。
2. 在 PS4 上打开：GoldHEN > Debug Settings > Package Installer。选择这个文件。
3. 主机显示 "already installed"（已经安装）？请选择 **是**。如果这样不行：请从主屏幕删除 VCFG 应用，然后重新安装这个文件。您的设置会保留。
4. **打开一次 VCFG 应用**，等到您的游戏显示出来。完成。现在像平时一样启动游戏即可。
5. **在 GoldHEN 中打开 BinLoader。** 新版本中叫 **Payload Server**：Settings > GoldHEN > Server Settings。VCFG 通过它获得内存。如果它是关闭的，VCFG 现在会显示一个窗口。开关已经打开却仍然提示关闭？请先关闭，再重新打开。

## 实验功能：让不留空闲内存的游戏也能用 FG
有些游戏在启动时就占满了全部显存，FG 找不到地方放自己的画面，于是一直保持关闭。Beta5 尝试新的办法：使用游戏自己的显示内存内部的空间，以及游戏预留了但没有使用的内存。发生崩溃后，它会针对该游戏自动关闭。

**请在这些游戏中开启 FG，并把日志发给我们，无论是否有效：**

很可能有效：
- CUSA07022 Fortnite
- CUSA08308 Detroit: Become Human
- CUSA12779 Little Nightmares II
- CUSA12824 Hogwarts Legacy
- CUSA13055 Little Nightmares II
- CUSA13152 The Sinking City
- CUSA14650 The Ascent (PS4 Pro)
- CUSA14655 Dragon Ball Z: Kakarot
- CUSA14835 Dragon Ball Z: Kakarot
- CUSA14925 Bus Simulator 21
- CUSA18886 Sackboy: A Big Adventure (PS4 Pro)
- CUSA19608 Police Simulator: Patrol Officers
- CUSA23978 Life is Strange Remastered
- CUSA24853 Kena: Bridge of Spirits
- CUSA24899 Stray
- CUSA26613 Grand Theft Auto III - The Definitive Edition
- CUSA26615 Grand Theft Auto: Vice City - The Definitive Edition
- CUSA26619 Grand Theft Auto: San Andreas - The Definitive Edition
- CUSA27090 Observer: System Redux
- CUSA30959 Fobia - St. Dinfna Hotel
- CUSA33346 Stray Souls
- CUSA35016 Sonic Racing: CrossWorlds
- CUSA36847 Lies of P
- CUSA37321 Atomic Heart
- CUSA37522 Persona 3 Reload

大概暂时还不行，但我们仍然需要日志：
- CUSA08025 Borderlands 3
- CUSA12529 Star Wars Jedi: Fallen Order

在这样的游戏中画面损坏了？请在该游戏中关闭 FG。

## 画面更干净：游戏自己的运动矢量
- 新增：The Crew 2、The Last of Us Part II、Uncharted 4、Resident Evil 2 和 Resident Evil 4。
- Elden Ring：镜头上下移动时干净得多。Sekiro：同样的修复，画面也更干净。
- 更新后 VCFG 会再搜索一次。只要正常游玩并转动镜头：通常只需几秒，而不是几分钟。出现 "vectors confirmed and saved" 提示即表示完成。
- 水、雨或火焰不再导致正常工作的矢量被关闭。

## 更多帧
- **120 Hz：负载足够轻的游戏现在可以真正以 120 FPS 运行**，每一帧都是游戏自己的，不使用帧生成。需要 100 / 120 Hz 显示器：请设置 120 Hz 和 FPS lock 120。如果游戏速度过快，请设为 60。
- 60 Hz 下的 Force FG：运行在 35 到 57 fps 的游戏保留自己的帧，VCFG 把空缺补到 60。
- 修复了几种因我们自身的等待而损失帧数的情况。如果开启 FG 后游戏仍然从 30 掉到 20，请把日志发给我们。

## 更少崩溃，更少误报
- Uncharted 4 现在可以配合帧生成运行。
- Horizon Zero Dawn 在视频开始播放时不再崩溃。之前我们的计数器占用了游戏最后的内存。
- PS4 Pro：在没有地方放我们画面的情况下，启动后不再立即卡死或黑屏。
- 过早关闭游戏，或尝试更小渲染尺寸失败，不再导致该游戏的 FG 或 120 Hz 被关闭。

## 应用和菜单
- 新计数器：游戏自己的帧数、它的分辨率以及放大到的分辨率。
- 新选项卡 **05 CHECK-UP**：游戏上次启动的情况，以及应该修改什么。
- 通知可以关闭。TURN OFF 会保留您的设置。
- 新名称："FG version" 现在叫 "FG mode"（L3 = Quality，2.37 = Performance），"Render scale" 现在叫 "Upscaling"。

## 已知问题
- The Last of Us Part II：在负载最重的场景中会省略一些生成帧，因为游戏本身已经占满 GPU。"Upscaling" 在此游戏中无效：请保持关闭。
- The Crew 2：驾驶时路线箭头和标签看起来有重影。
- 当游戏本身低于 25 fps 时，FG 会暂停。
- Resident Evil 2：当它自身运行速度高于约 40 fps 时，FG 保持关闭。Force FG 可以将其开启。
- Ghost of Tsushima：开启 "Upscaling" 时游戏可能崩溃。如果发生这种情况，请保持 "Upscaling" 关闭。
- Death Stranding：开启帧生成时，游戏可能在运行一段时间后崩溃。修复计划在下一个测试版中推出。

## 已测试
PS4 Slim：18 个游戏共启动 25 次；PS4 Pro：实际游玩 3 个游戏，另有 1 个进入到菜单：没有崩溃。120 Hz 仅在 Slim 上测试。
