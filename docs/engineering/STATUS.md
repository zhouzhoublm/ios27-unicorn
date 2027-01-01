# 移植现状与变更记录

> 本文件收纳 README 里的详细状态表与阶段性变更摘要。
> README 只保留设备身份、八步进度、仓库结构与构建入口。

本轮更新时间：2026-12-25

### 当前结论（2026-12-25，iOS 27.0.1 / 24A446 黄金基线 `nm-v19-battery`）

本节取代 2026-11-16 及 2026-12-19 的阶段性结论；以下保留 12 月阶段里程碑与 11 月历史记录。

- **当前真机已验证基线镜像（`nm-v19-battery`）**：`build/artifacts/phase2-nm-v19-battery-20261225-132513/boot.img`（SHA256 `d7bd3426e74defa0e342010d74997e341d232ae43a8c3adee1686635e53e36b6`，内核 `fec5f851…` 143 MiB，TrustCache `5c285e7b…`），真机日志 `evidence/nm-v19-battery-20261225/console.log`（180 s，162,165 B，0 panic / 0 复位 / 0 GPU 错误）。
- **物理电池电量与充电遥测（`nm-v19-battery`，ADSP PAS1 Route A + PMIC GLINK + `IOPMPowerSource`）**：
  - 固件与归档：从 `e91fb0f` 只读提取 26 份 K60 ADSP 固件（`adsp.mdt` + `adsp.b00..b25`，`adsp.b14` SHA256 `2284e989…`，`K60A` 容器 `23,506,184 B` SHA256 `66336946…`），经 [scripts/build-k60-battery-archive.py](../../scripts/build-k60-battery-archive.py) 编入 `libK60Battery.late.a`（23 个目标文件，直连 XNU 12377 内建 `IOPMPowerSource`），由 [package/battery-abi/K60Battery27.cpp](../../package/battery-abi/K60Battery27.cpp) 与 [patches/xnu-12377/0618-k60-battery-hooks.patch](../../patches/xnu-12377/0618-k60-battery-hooks.patch) 在 `bsd_autoconf()` 快照 `__KLDDATA,__k60adsp`、`K60DATA` 挂载后启动 ADSP Route A（`pong_rpmh_lock` 串行化 RPMh TCS4 `lcx`/`lmx`）并在发布租约后立即释放 23.5 MB 临时堆缓冲。
  - 真机验证（`e91fb0f`）：`K60Handoff: published authenticated PAS1 epoch=1 bytes=104 flags=15`、`K60-BAT27: freed transient ADSP blob 23506184 bytes`、`K60Battery: actual PMIC_RTR_ADSP_APPS channel up; measured sign=-1 subscription-ack=1/16`、`SOC=85.00%→84.00% charge=3420→3379/4023mAh design=5500mAh cycles=858 voltage=4052→4020mV current=400mA temp=31.60→33.00C external=1 charging=1 full=0 subscribed=1`（与本机 Android `sysfs` 真值 `4023/5500mAh, 858 cycles` 逐项吻合）；`scripts/judge-battery.py` **PASS (C1+C2)**；**用户真机确认状态栏/系统电量已正常读取**；GPU/触控/按键/蓝牙/SpringBoard 无回归。
- **纯原生 `NativeAdrenoMetalV2` GPU（`AIR → NIR → IR3 → PM4`，零 Vulkan/Turnip/`metal2vulkan`）**：
  - 源码基线：`UniXNU/NativeMetal` `24d15979` + 本仓库 [patches/native-metal/k60-a730-v13-baseline.patch](../../patches/native-metal/k60-a730-v13-baseline.patch)，构建入口 [scripts/build-nativemetal-v2-arm64e.py](../../scripts/build-nativemetal-v2-arm64e.py)（含 A730 同步屏障修复、全局 linear 纹理、`LRZ` 与 `EARLY_Z_LATE_Z` 禁用、上游 `#111/#114/#115` 与 `Adreno740#43` IFPC 复位修复）。
  - 真机验证（`v10`–`v15`/`v18`/`v19`）：`M3=0, GPU_ERR=0, DIAG#=0, MACF=0, wc_resets=0`，`prevsub` 均值 `39.2 us/sub`，DPU 8.1 零拷贝直扫常驻，壁纸/液态玻璃/桌面滑动及设置齿轮图标正常渲染；已知遗留项（已按计划延后）：电话听筒图标内凹边缘绿纹、锁屏大时钟（`RGB8_444_2P` / `542`）。
- **物理按键（`v15-buttons-hid`）**：
  - 新增 SM8475 SPMI PMIC arbiter v7 只读按键驱动 [kits/mondrian/input-abi/K60Buttons.c](../../kits/mondrian/input-abi/K60Buttons.c)（`PON=0x013` / `GPIO6=0x18d`），并在 [K60HidInput.cpp](../../kits/mondrian/input-abi/K60HidInput.cpp) 发布独立 Consumer Control HID 服务（`UsagePage=0x0C/0x01`，`IOProbeScore=50000`，`Report 2`）。
  - 真机确认：`K60-KEYS: arbiter v7 channels=768 PON=407 GPIO6=434; power=1 up=1 down=1`，**电源键锁屏/亮屏实机可用**；音量上下键内核事件已通，UI HUD 待接入扬声器/音频路由。
- **QCA6490 蓝牙全链路（`v16`–`v28-btpersist-inj`，双向发现、SSP 配对、连接与重启持久化均已真机确认）**：
  - 内核与固件：将 106 个已校验 QCA6490 固件打包为 `1,027,584 B` `NGPUADD2` 容器，由 [0521-k60-bt-blob-stub.patch](../../patches/xnu-12377/0521-k60-bt-blob-stub.patch) 嵌入 `__KLDDATA,__k60bt` 并经 [0528-k60-bt-blob-heap-copy.patch](../../patches/xnu-12377/0528-k60-bt-blob-heap-copy.patch) 在 `bsd_autoconf()` 拷贝至常驻内核堆；[ios27-boot-line-1024.patch](../../patches/unixnu-core/ios27-boot-line-1024.patch) 同步 `payload.py` 命令行上限至 1023 B。真机确认 `QCA 0x12110201`、`BTFW.HSP.2.1.0-00570-PATCHZ-1`（rampatch 602 段 + NVM 27 段）、`3 Mbaud`、`com.apple.uart.sk.bluetooth` 与 `com.apple.uart.bluetooth` 注册成功。
  - 用户态栈：[scripts/build-bt-stage2-linux.py](../../scripts/build-bt-stage2-linux.py) 在 WSL 编译并签名 `arm64e` `QcaBTType0.dylib`、`BlueTool`（`root`）、patched 24A446 `bluetoothd`（保留原版 157 项 XML+DER entitlements）及合并 `com.apple.BlueTool` 后的 `launchd.plist` + `launchd.plist.sig`；经 [0615-k60-step2-runner.patch](../../patches/xnu-12377/0615-k60-step2-runner.patch) 落盘并由 `0526`/`0527`（`k60bt-runtime=1`）三层只读 union 挂载（`library=5/0 executables=5/0 cache=5/0`），移除 [0592-k60-launchd-watchdog-policy.patch](../../patches/xnu-12377/0592-k60-launchd-watchdog-policy.patch) 中对 `com.apple.bluetoothd` 的禁用。
  - 扫描/被发现根因修复（`nm-v22-btfix`，[0620-k60-bt-gpio79-rollback-and-reinit.patch](../../patches/xnu-12377/0620-k60-bt-gpio79-rollback-and-reinit.patch)）：诊断镜像 `nm-v20-btdiag`/`nm-v21-btdiag2` 抓到 `k60_clock(false)` 两个回滚分支（`k60_rx_wake_pending()` 与 `k60_serial_clock(false)` 失败）只调 `k60_disarm_rx_wake()` + `qbt_geni_resume()` 而漏掉 `k60_uart_pins_active()`，将 `GPIO79` 遗留在 `mux=0`（引发 `si=0xc00`/`ri=0x40c3`/`b=00` `RX_BREAK` 风暴 `gle=193602`、`err=-60` 自动断电）；且 `k60_worker()` 收到后续 `power_on` 请求时未重新调用 `qbt_boot()` 导致 `bluetoothd` 无限重启。`0620` 修复上述两处后（`nm-v22-btfix`，`boot.img` SHA256 `7ef7a11b…`，注：该验证镜像当时含临时只读诊断 `0619`，收尾已移除），真机日志 `evidence/nm-v22-btfix-20261225/`（300 s + 在线续采）确认 `cslp=54/0, gle=0, gde=0, tmo=0, malf=31`（静止）、`deliv=18,646 B`、8× `INQ ev=0x2f len=257`、`0x0c1a d=03 st=0`；**用户实机确认另一部安卓平板可搜到 `iPhone`，本机也可搜到安卓平板**。
  - 配对稳定性修复（`nm-v24-pairfix`，[0622-k60-bt-keep-uart-awake.patch](../../patches/xnu-12377/0622-k60-bt-keep-uart-awake.patch)）：`nm-v23-pairdiag` 复现连接期频繁 `k60_clock(false)` 门控导致 `power=0 result=-60`（`WAKE_IND` 超时）并打断 SSP 确认码回传（`ev=0x36 status=0x05`）；`0622` 在 `k60.service == true` 时保持 UART 时钟与 `GPIO79` 常开（不再运行期反复 gate/ungate）。`nm-v24-pairfix` 真机日志 `evidence/nm-v24-pairfix-20261225/live-pair-2.log` 确认全程 0 次 `clocks vote cbcr` 抖动、0 次 `power=0 result=-60`，**首次 SSP 配对完整成功**（`0x042c CC st=0 → ev=0x36 st=0x00 → ev=0x18 → ev=0x06 st=0x00`）。
  - Classic Link Key 内存态回退与跨重启持久化（`nm-v25-linkkey-r2` → `nm-v28-btpersist-inj`，[scripts/build-bt-stage2-linux.py](../../scripts/build-bt-stage2-linux.py) + [drivers/NativeUfs/PongUfsTransport.cpp](../../drivers/NativeUfs/PongUfsTransport.cpp) + [0623-k60-bt-linkkey-persist.patch](../../patches/xnu-12377/0623-k60-bt-linkkey-persist.patch) + [board.toml](../../board.toml)）：先将 `bluetoothd` 的 `0x10078d808` 改为 `nop`（`0xd503201f`）使 Keychain 写入失败时仍保留内存 map（`nm-v25-linkkey-r2` 首次配对并连接成功）；再在 `unixnu` 分区最末 2 个全零 4 KiB 块（`lba=0x3adf2fe..0x3adf2ff`，在 15.25 GiB `SHNGROOT` `imageBytes` 之外，写路径独立受 `k60_bt_persist=1` + `K60BTKV1` 魔数 + CRC32 约束）实现 A/B 冗余持久化，并在 `qbt_core.c` 层拦截 `ev=0x18` 落盘、重连时改写 `0x040c→0x040b`、回改 `CC 040b→040c` 并注入 `ev=0x18` 同步 `bluetoothd` 内存表。`nm-v28-btpersist-inj`（`boot.img` SHA256 `3bdb78a3178f0e934a50b31738668bcf2d1bf4a6c718fca8df4b46723cac9ed5`）真机日志 `evidence/nm-v28-btpersist-inj-20261225/live-check/console.log` 实锤 `btkv: loaded count=2 seq=2 → lk_req → reply 040c->040b → rewrote CC 040b->040c st=0x00 → injected ev=0x18 → auth_done st=0x00 h=0x0002`（无 `rsn=0x16` 断开）；**用户实机确认重启后无需重新配对即可直接连上安卓平板**（注：连接时有短暂失败弹窗，待确认文本）。
- **QCA6490 Wi-Fi iOS 27 全链路（`nm-v29-wifi27`，`wifid` 实时扫网与联网已真机确认）**：
  - 固件与归档：从 `e91fb0f` 只读提取 222 份 `/vendor/firmware_mnt/image/qca6490/` 至 `build/firmware/k60-wifi/`（`PWF2` 精选 177 份 HW2.1 必需文件：`amss20.bin`、`m3.bin`、`regdb*.bin`、`bdwlan.*`、`bdwlang.*`）；用 XNU 12377 同款 `clang-24`（`arm64e-apple-ios27.0` + `-fptrauth-function-pointer-type-discrimination`）编出 `libPongAth11k.a`（Linux v7.0.14 `ath11k` + MHI + QMI + QRTR + `Ath12kWifi 28de7b9`），经 [scripts/build-k60-wifi27-archive.py](../../scripts/build-k60-wifi27-archive.py) 链接为 `libPongWifiNative.late.a`（含 `PongWifiPlatform.cpp` 共用 `pong_rpmh_lock()` 保护 `TCS4` 及 `blocks[]` 迁至 `IOMalloc` 堆释放 192 KiB `__DATA` BSS），并由 [0624-k60-wifi-start-hook.patch](../../patches/xnu-12377/0624-k60-wifi-start-hook.patch) + `CONFIG_XNU_K60_WIFI27=y` + `pong_wifi=1 k60_wifi_rsc=2` 启动。
  - `24A446` `wifid` 协议对齐（`nm-v29-wifi27`，`boot.img` SHA256 `a0ea761299c9554092ef1ed40dd75f33582562b551d607461cf55c74e9234bc1`）：① 查明 iOS 27 `wifid` 位于 `/usr/sbin/wifid` 且已在运行（`nm-v28` 已打开 4 次 `Pong80211UserClient`），修正 `probeFiles()` 探测路径；② 新增 [0625-k60-wifi-assoc-event-cluster.patch](../../patches/xnu-12377/0625-k60-wifi-assoc-event-cluster.patch) 使 `kev_post_msg_internal()` 在 `MLEN < total_size <= MCLBYTES` 时分配 `m_getcl` 簇 mbuf；③ 更新 [drivers/PongWifi/PongWifiNet.cpp](../../drivers/PongWifi/PongWifiNet.cpp) 支持 `assoc_event27`（540 B，`result` `+0x214`、`has_result` `+0x218`，双段 `dv[0]+dv[1]` 发送）、`assoc_request27`（656 B / `0x290`，兼容 `592` 与 `900`）、`kCardCaps` 23 B（不再截断到 `19`）、`kAuthType` `0x10`、`gAssocResult = kAssocPending` 与 `gJoinPending`/`gLinkSuppressed` 状态保护。
  - 真机验证（`e91fb0f`）：`evidence/nm-v29-wifi27-20261225/console.log`（360 s，361,338 B，0 panic / 0 复位）实锤 `probe /usr/sbin/wifid -> file size=3125648`、`kCardCaps len 23 -> 0 (len 23)`、`wifid` 主动发起 4 次扫描（`type 10 len 5528 -> 0`）、`scans=5 BSS=38`（2.4 GHz 20、5 GHz 6、隐藏 12）并逐条拉取全部记录（`served 1..29/33/35/38`）；**用户真机确认“可以联网了”**（注：360 s 采集于 scan 5 结束时到期，续采 `COM3` 因句柄/设备断连未取到关联后的 `en0`/DHCP/HTTPS 串口计数，待后续需要时补采并测 5 GHz/吞吐/重启重连）。
- **待做外设**：Wi-Fi 关联后串口计数与吞吐/稳定性复核、蓝牙连接弹窗排查 / A2DP 音频、音频（扬声器/麦克风 + 音量键 HUD）、背光 `0x51` 调光、锁屏 `RGB8_444_2P` 时钟与电话图标细微渲染瑕疵。

### 阶段里程碑（2026-12-15 ~ 2026-12-20，iOS 27.0.1 / 24A446）

- **已到稳定锁屏。** 2026-12-11 的 Stage 0 让内核过 `bsd_init` 到 root wait；之后挂载 APFS、起 launchd/SpringBoard。12-15 的 `arkp3` 上机跑到 630 秒：`xfer=1700`，`BLS TSM/CB_DM watchdog` 0 次，`mobileactivationd` 异常 0 次，SpringBoard / backboardd 各只启动 1 次；用户目视确认锁屏稳定、不循环重启。
- **显示栈。** GopFramebuffer + NativeLegacyDisplay 持续出帧（软件合成），这是 27 线当前通到 UI 的路径。
- **帧率优化首轮真机对比（2026-12-17）。** `fps1-baseline` 的 107 次整屏复制平均 99.978 ms、最长 190.128 ms，活跃的 15 秒窗口最高 4.266 次传输/秒。用户反馈几乎无法操作。恢复 `native_legacy_copy_timing_observed` 统计后，`b6755a78` 将保留 RAM 中的 GOP 映射改为可通过 `k60_fb_wc=1` 选择的写合并方式，分辨率及复制算法保持相同。`fps2-wcomb` 记录 3601 次复制，平均 2.912 ms、最长 4.736 ms，所有复制均小于 16.667 ms，活跃窗口最高 23.198 次传输/秒。480 秒串口采集完成，未记录 panic 或复位。该计数是 CPU 完成 GOP 内存传输的速率，无法证明面板实际刷新率或持续 30/60 FPS。帧间仍出现约 3 秒间隔，后台服务大量重复启动的影响待查，用户确认可以读取操作、没有卡死及画面异常，但主观帧率仍低。后续转入 GPU 路线评估，尚未新增 GPU 构建或上机。基线镜像 `build/artifacts/phase2-fps1-baseline-20261217-181723/boot.img`，优化镜像 `build/artifacts/phase2-fps2-wcomb-20261217-182711/boot.img`；对应证据为工作区 `evidence/fps1-baseline-20261217/` 和 `evidence/fps2-wcomb-20261217/`。
- **背光。** AppleARMBacklight 最小服务与 iPadOS 27 校准属性已发布，CoreBrightness 能识别并发亮度请求（`arkp3` 24 次）。`blreal2` 自动测试里，用户目视确认 `0x51` 变暗、`0x28→0x10` 真面板睡眠、`0x11→0x29` 亮回。
- **亮度调节仍未通（已暂停）。** `blreal3` 的 301 次 `0x51` 写入全部 `rc=0`、`dsi_failures=0`，但屏幕肉眼不变暗；`blreal4` 每次更新重发 `0x11/0x29` 的实验（`63e354e3`）同样无效，已回退到 `b886960a`，实验提交留在本地分支 `archive/blreal4-wake-experiment`（未推送）。
- **触摸已进行真机测试（2026-12-17）。** `touch1` 完成 Goodix GT9916R 初始化并采集到坐标，`AppleUserHIDEventDriver` 打开 HID 设备后串口断开。现场照片记录了 `OSAction::SetAbortedHandler → _Block_copy` 的内核数据访问异常，故障指令将带签名的 block descriptor 直接当作地址解引用。
- **`touch2-blocks` 通过单指触控真机验证。** `84cdf45e` 为 arm64e 启用 block descriptor 认证和重签名。真机串口记录到 SpringBoard 和 backboardd 启动、HID 设备打开后仍有持续输出。320 秒启动采集及随后 90 秒续采期间均未记录到 panic 或复位。用户确认可以上滑进入主界面，并点按打开设置。续采记录到 Goodix 连续坐标，也有 4 次报头校验失败。多指和其他系统边缘手势仍待验证。镜像位于 `build/artifacts/phase2-touch2-blocks-20261217-175142/boot.img`，两轮串口日志位于工作区的 `evidence/touch2-blocks-20261217/console.log` 和 `evidence/touch2-blocks-20261217-gestures/console.log`。
- **GPU 第一步与第二步核心链路均已真机验收通过（2026-12-19）。** 第一步 `gpu4-step1`（镜像 `build/artifacts/phase2-gpu4-step1-20261219-151841/boot.img`，日志 `evidence/gpu4-step1-20261219/console.log`）完成供电/固件/SMMU/命令队列/A730 2D 清屏+复制+全量 4096 像素读回+`IRQ332` 1:1 验收。第二步完成：① 从本机 `iPhone17,2 24A446` 内核缓存提取精确 `IOAcceleratorES` ABI（`kits/mondrian/gpu-abi/ioaccelerator-base-abi-24A446.json`），`gpu5-iosaccel` 真机确认 `IOGPUFamily=0x0`、`IOAcceleratorES/AGXAccelerator published size=136 MetalPluginName=NativeAdrenoMetal`；② 在 WSL 通过 `clang-24 + cctools ld64-956.6 + arm64e stubs` 编译出真 `arm64e`（`0x80000002`）Turnip（`libvulkan_freedreno.dylib`, ABI v1）、5 个已校验 SPIR-V 着色器与 `gpu-step2-smoke`（修正 `IOKit` 扁平路径、`CoreFoundation`/`libc++abi` 两级绑定、`adhoc-sign-macho.py` 支持 XML `0xFADE7171` + CoreEntitlements DER `0xFADE7172`/`0xB0`）；③ **`gpu19-step2-run` 真机全绿通过**（镜像 `build/artifacts/phase2-gpu19-step2-run-20261219-210347/boot.img`，SHA256 `4fed349300d5f67be14b15be87d461ee2d3f2bd9ee2023707016b76b97dc350f`，日志 `evidence/gpu19-step2-run-20261219/console.log`，171,269 B，240 秒无 panic/复位，`SB=1/0(p30) BB=1/0(p62)`）：通过 `bindfs`（`MNT_RDONLY | MNT_UNION`）叠挂 `/System/Library/Extensions` + 工程 TrustCache + 独立 `posix_spawn` 进程（`com.k60.gpu-step2-smoke`），依次通过 `STEP2 discovery PASS`（`0x2001`/`0x2002`）、`STEP2 IOSurface import PASS: chip=0x7030002 abi=1 bytes=16384`（`0x2003`）、`dlopen Turnip PASS`（`0x6001`/`0x6002`）、`vkCreateInstance PASS`（`0x6003`）、`enumPhys PASS pc=1`（`0x6004`）、`0x6005`、`STEP2 compute shader PASS: 1024/1024`（`0x6104`）、`STEP2 graphics PASS: triangle=512 blend_red_blue=1792 blend_green_blue=1792`（`0x6204`，总计 `4096/4096` 像素精确匹配）和 `STEP2 COMPLETE`（`0x6999`）。下一步：将 `AdrenoMetal` + `metal2vulkan` 桥接到 `arm64e-apple-ios27.0` 并打包 `NativeAdrenoMetal.bundle`，同时为 `PongAdrenoUserClient` 补齐 `0x4147` tunnel selector 供 `backboardd`/`SpringBoard` 接入 GPU（进入第三步）。
- **GPU 第三步里程碑达成（2026-12-20，`gpu30-metal27-alias`）。** 镜像 `build/artifacts/phase2-gpu30-metal27-alias-20261220-085147/boot.img`（SHA256 `f07920591bebc93f3cfd30c8baab324a165d3c74f952dd54826cd45d8ef89310`），日志 `evidence/gpu30-metal27-alias-20261220/console.log`（1,404,338 B，480 s 无 panic/复位）：在 `gpu29-480s` 捕获 300 s 锁屏切换时唯一缺失 selector `-[NBTexture makeAliasable]` 后，补齐该空操作（`NB_RESOURCE_SPI`）。上机实测：① **用户目视确认正常进入锁屏、解锁进入桌面，Dock 栏和时间均正常渲染**；② `K60-DISP-LIVE[480s]: ok=2023 rej=0 xfer=2023(0x0) ret=2023`、`K60-PERF` 活跃窗口最高 **`25.07 FPS`**（`376` presents/15s，`copy_mean_us=2.63 ms`，`over16=0`）；③ **`c430/0 d430 p64 R582 D2192 F454 M4600 C0 B3`**（64 条真实着色器管线、`tex x0`、`s4/0`、0 `K60-PACFAIL`、0 `missing` selector）。唯一待修点：点开“设置”（`Preferences.app`）时 `backboardd` 活体显存达 `513 MiB`（分散 4 KiB 页），触顶 [PongAdrenoCp.cpp](drivers/PongAdreno/PongAdrenoCp.cpp) `vm.attach` 的 `max_spans=131072`（`512 MiB` 上限），导致 `method=3` (`BoMap`) 返回 `0xe00002be` (`kIOReturnNoResources`) 进而触发 `Metal failed to build compute pipeline` 重载界面；下一轮 `gpu31-metal27-spans` 扩至 `524288` spans（`2 GiB`）验收设置滚动。
- **GPU 第三步重大突破：修复 `1–2 FPS` 根因（`INTF1 autorefresh 0x3c → 0x01`），肉眼观感跃升至 `10–12 FPS`（2026-12-20，`gpu45`–`gpu49`）。** ① 编写并签名原生 `arm64e` UIKit+`CADisplayLink` 测帧 App `K60FpsBench.app`（`drivers/FpsBench/` + `scripts/build-fpsbench-app-arm64e.py`），通过 `0615` `bindfs MNT_UNION` 叠挂至 `/Applications/K60FpsBench.app`；修复 `TWOLEVEL` 链接顺序与 `IOServiceMatching` 指针截断后，`gpu48`（`boot.img` `90341c24…`）成功运行并实测三层对账：App `CADisplayLink` **`46–60 FPS`**、GPU `G mean=6.04 ms`、GOP 拷贝 `3.36 ms`，但 `K60-PERF` 仅 **`11.67 FPS`**（`175` presents/15s，`le100=115`），且用户肉眼仅 **`1–2 FPS`**；② 查明 **UEFI/ABL 将活动接口 `INTF1`（`0x0ae362b4`）遗留为 `0x8000003c`（60 帧自动刷新分频 = `1 Hz`）**，因 iOS 27 不编译旧 `PongDsiPanel.cpp`，此分频从未解除；③ **`gpu49-dpu-autorefresh1`**（`boot.img` `3531dfde…`，`evidence/gpu49-dpu-autorefresh1-20261220/console.log`）在 [K60DsiBacklight.cpp](package/display-abi/K60DsiBacklight.cpp) 新增 `k60_dsi_autorefresh_one()` 并由 [LegacyDisplayProbe.cpp](package/display-abi/LegacyDisplayProbe.cpp#L629) 启动时调用，真机第 178 行确认 **`INTF1 mask=0x2 cfg=0x800000 te=0x1 vsync=0x0 autorefresh 0x8000003c -> 0x80000001`**，用户肉眼确认画面从 **`1–2 FPS` 跃升至约 `10–12 FPS`**（与 `K60-PERF` 的 `10.3–11.7 FPS` 完全吻合）。下一步：消除 `backboardd` / `CoreAnimation` 每帧约 **`85–95 ms`** 的提交间隔，把实际输出推向 **`30–60 FPS`**。
- **其余硬件。** 物理按键、热、WiFi、蓝牙、音频/电池、蜂窝、相机等 27 线仍未做或未验证。`docs/research/EIGHT-STEPS-27.toml` 是 11 月的研究账本（不含显示和触摸），无法反映当前进度。
- **构建注意。** `scripts/ios27-inputs.py` 的 kernel key 已覆盖显示、触摸、PongAdreno 源文件、GPU 构建脚本和五个固件输入。`0613` 仍是诊断形态（带 `K60-ARK` 高频日志）。

### 历史结论：重新审视（2026-11-16）

完整依据与待办见 [重新审视报告](../audits/REASSESSMENT-2026-11-16.md)。这一节只核对证据与文档，没有新构建或上机；它已被上文的 2026-12-15 结论取代，下面是带日期的历史记录。

- 已登记的可启动 main 基线是 `baseline-20261116a`；当前 main 为 `1eba4b9` / `snap-r219`，此后提交包含文档与门禁修复，不能把历史镜像当作当前 HEAD 已上机的证明。
- WiFi c7 已读到硬件 SBL/READY，而软件仍为 PBL/POR，超时 `-110`。软件轮询能调用 MHI IRQ handler；`MSI delivered` 打印又在初始化成功后的循环，c7 的失败路径不会执行。现有日志不能证明 MSI 是否到达，也不能把主动推 AMSS 当成已验证根治。c8 暂停，先审重复下载、重入与 READY/M0 转移。
- BT d7 已完成 rampatch，NVM 阶段报 90 s 总预算耗尽、`power=1 result=-60`。不能从没有 `command timeout` 推出每段正常或预算必然不足。d8 是计数观测候选，但实验树的 Bluetooth 仍为 parked，八步 flash 绿色略过了它；先补真实覆盖与实验预测。
- ADSP 复核发现 plan C 的 rail 检查只保护晚期 legacy，早期 publisher 曾可绕过它。owner 分支现已在 `d336fe2` 恢复 `resources_cb` 拒绝；保存的真实回调宿主链轨迹显示 map_smem/alloc/init/mem/load/auth/publish 全为 0（日志与哈希见审计）。这不是功能镜像或 Native 执行验证；继续离线核 rail 采样器，rail-only 与 PAS/handoff 功能图分开验收。
- 全仓同步已结束但结果为 partial：1 更新 / 51 clean / 7 skip / 3 fail / 3 conflict（65 次操作，含重复路径）。恢复出 598 个参考源候选 SHA，其中 525 无台账；新分支审核边界未知，不能称全历史已覆盖。tracker basename 碰撞与 reviewed 水位混淆仍待修。

---

> 本文件里的 SHA 是**已完成工作的取用记录**，每条都带取用日期。
> 待办与计划里不写死上游 SHA（★37 / HR-72）——上游每小时都在推进，
> 写死的 SHA 第二天就过时。查最新状态用 `scripts/track-upstream-branches.py`。

> **以下为历史记录。** “硬件状态明细”和 11 月变更摘要大多是 iOS 16.6.1 线的结论，不代表 2026-12-15 的 iOS 27 状态；当前状态只看上节。

### 可刷镜像（2026-11-14 15:09，真机验证）

```
/mnt/e/iOS Port/Work/artifacts/touch-20261114a/boot.img
201,887,744 B
sha256 0b2003f45603449b28194e29def3302d84f1de508895581c0cd0417dcf9d88e9
kernel c78a5cc93c3ec6e24de34a4a31e1b7639607fb45c2b024cb78b32753b8451b09
```

这一版同时带 GPU addon（Metal 插件 51,278,451 B）、iOS `buttons` 节点与
触摸坐标使能。上机日志 `E:\iOS Port\Work\evidence\usblog-20261114-150931\console.log`：
3,870 行、SpringBoard 254、八条真实触点、四条 HID 派发、无 panic 标记。
`MAIN-BASELINE.toml` 记在 `0143b46` 条目下；此后到 `143f3ff` 只改文档、
门禁与测试脚本，内核输入逐字节不变。

包含当天全部改动：

| 改动 | 日志判据 |
|---|---|
| 触摸 boot-option 握手 | `device confirm OK` / `FAILED` |
| 触摸 SPI 模式选择 | `SPI mode select failed` |
| 触摸 config 请求检测 | `chip requested a config` |
| 触摸 config 下载 | `CFG-DL wrote=N/1488 bad=0` |
| 触摸坐标使能 | `RAW-OFF ack=80` 后必须出现 `COORD-ON ack=80` |
| 实体键逐条件诊断 | `Pong keys: missing <prop>` |
| GPU 八条发布诊断 | `accelerator not published` / `publish skipped` |
| UFS 三模式等待 | `native-ufs-wait` |
| GPU 启动开关 | `pong_adreno_start=1` |
| GPU Metal 开关 | `pong_metal=1` |
| 音频 DT 节点 | `pong-audio`（九个待实测项写 0）|

> 上面这张表是 2026-11-12 那一版的判据。当前（2026-11-14）镜像为
> `touch-20261114a`，内核 `c78a5cc9…`，223 个补丁，判据以
> [`docs/research/touch/08-on-device.md`](../research/touch/08-on-device.md) 第 7 轮为准。

**此前的最新镜像是 `boot-v15-20261108.img`（2026-11-11），不含以上任何一项。**

## 一、硬件状态明细

| 项 | 状态 | 证据 |
|---|---|---|
| Boot chain（UEFI → UniXNU loader → XNU → launchd） | ✅ | `Pong init: exec original /sbin/launchd`，最大 pid 196 |
| UFS / APFS 三窗（OS / SystemOS / Data） | ✅ | `PONG APFS: OS root binding PASS`、`K60DATA mounted ro=0 fstype=apfs` |
| 显示首帧（1440×3200） | ✅ | `K60 DISPLAY: first frame presented (swap 1)` |
| 背光（DCS 0x11/0x29/0x51） | ✅ | `K60 PANEL: bring-up complete` |
| 锁屏 / SpringBoard | ✅ | `Pong UI: 20G81 compatibility library entered SpringBoard` |
| launchd 稳定 | ✅ | `0394` 精选缓存（22 个核心 job）已并入 `0391`，写 `/private/var/pong/xpc/launchd.plist` |
| 实体键（电源/音量） | ✅ | 三键真机可用（`Pong keys: arbiter v7 … power=1 up=1 down=1`），16 条按下/释放事件覆盖三键，逐条件诊断已消除「结果不可观测」缺口（P-142） |
| 触摸 | ✅ | 单指已真机验证，见下方「触摸」专节 |
| GPU（Adreno 730v3） | 🔄 | 见下方「GPU」专节 |
| 蓝牙（QCA6490 / SE20） | 🔄 | 版本查询和 rampatch 下载已观测；d7 在 NVM 阶段总预算超时，完整固件启动、UART.SK、用户态可用性未证；d8 等实际八步覆盖 |
| WiFi（QCA6490） | 🔄 | c7 到硬件 SBL/READY，主机状态未跟进并 -110；MSI、DMA/缓存和状态机原因未定，c8 暂停审查 |
| ADSP / 电池 / 音频 | 🔄 | PAS1/handoff 尚未验证；owner 分支已恢复早期拒绝，保存的宿主轨迹无下游 SMEM/PAS 副作用；功能上机仍暂停 |
| 相机 / 传感器 | 📋 | planned，见 `porting.toml` |

### 触摸

- **协议**：BRL。`0x10000` 稳定读出 `BERLIN 9916R 05.80.02.63`；GTP 寄存器
  `0x8140` / `0x8047` / `0x804E` / `0x814E` 全部返回 0（2026-11-11 实测，
  见 P-129）。
- **2026-11-14 结论：单指触摸已通过真机验证。** 镜像 `touch-20261114a`
  （`boot.img` `0b2003f4…`、内核 `c78a5cc9…`）启动后 `goodix: COORD-ON ack=80`，
  随后八条 `goodix: type=1 finger=0 raw=… normalized=…` 与四条
  `Pong touch HID: type=1|3` 派发；日志 268,137 B / SpringBoard 254 行 /
  无 panic 标记，用户在场确认屏幕响应。证据
  `E:\iOS Port\Work\evidence\usblog-20261114-150931\console.log`，记录见
  [`docs/research/touch/08-on-device.md`](../research/touch/08-on-device.md) 第 7 轮。
- **真因**：旧代码只发 `0x90/0x00`（关 raw 帧），从未发本机 Android
  `goodix_htc_enable(false)` 的第二条 `0x91/0x01`（坐标上报使能）；且配置完成
  只看 `ack[1]`、不等 `reply[0] == 0x80`，没写完的配置看起来已完成。
- **尚未验收**：两点同时按下的触点 ID 稳定性与独立 release、屏幕边缘手势、
  手指移动时的持续帧率、息屏 `tap-to-wake`；`0x10308` 头长度取自 `misc+48`
  仍是推断（保留模块只证明 `misc+44` 与 `misc+50`）。
- **2026-11-12 变更**：触摸驱动整体换成 yibiya `fix/touch-gpu-bringup`
  分支的干净实现（47,040 B / 1,039 行，替换原有的 239,781 B / 5,452 行
  诊断版）。新实现使用真实触摸坐标范围 `14400×32000`、显式
  `bitbang-pins` 角色元组、`k60_touch_se=5 k60_touch_rcg=1`。

### GPU

- **历史内核证据**：已出现 Adreno 启动终态及 `PONG METAL: real IOAcceleratorES provider published`。这证明对应镜像的初始化/服务发布，不等于完整 Metal 渲染可用。
- **部署证据**：后续 GPU 实验已记录 `K60METAL deploy files=6/6 error=0`；旧的「只有 94,928 B 可执行文件、缺五个依赖」是早期部署状态，不能当作当前结论。
- **尚未验收**：稳定硬件渲染、用户态完整链路和最新源码重编的插件。历史 `pong_metal=1` 实验存在 backboardd 崩溃，`NSURL nil` 字符串本身不构成根因判据；不能据此宣布已修复或必然失败。`pong_metal=2` 基线也不能证明真实 Metal 发布/渲染通过。
- **产物限制**：严格构建使用已有插件 bundle；仅更新插件源码不会自动重编该 bundle。下一次功能验证必须绑定实际插件哈希、镜像身份与对应日志，⑧ 保持未完成。

---

## 二、2026-11-11 变更摘要

### 从 `yibiya/fix/ui-startup-blob` 移植

此前上游镜像的 refspec 只跟踪 `upstream-fix` 单分支，其它分支从未下载。
修复 refspec 后发现该分支含 319 个 `main` 没有的提交。

| 修复 | 提交 | 取用日期 | 解决的问题 |
|---|---|---|---|
| `userland/ui_compat.c` | `f291b52` | 2026-11-11 | `CFPreferencesSetAppValue` 在 `__attribute__((constructor))` 里调用会阻塞主线程 → backboardd 崩溃。移到 `present_home()`（主队列运行时）。 |
| `patches/xnu/0394` | `5198a67` | 2026-11-11 | 原 launchd 服务缓存引用本移植不带的 App-cryptex 程序（`webbookmarksd`），launchd SIGSEGV → 内核 panic `initproc exited`。改为 22 个核心 job 的精选缓存。 |
| `patches/xnu/0340` | `c6e555c` | 2026-11-11 | UI 库换成上游的 95,856 B 版本（含上述修复）。 |

`0394` 的调用点已并入 `0391`——两者抢同一处 `kern_exec.c` 锚点，
独立应用会冲突。

### 触摸协议：一次被实测推翻的纠错

`docs/engineering/ANDROID-HW-TRUTH.md` 曾据模块名 `goodix_ts` 推断
K60 走 GTP 协议。2026-11-11 的实测推翻了它：

```
同一启动 usblog-20261111-233246
第 710 行: goodix: chip "BERLIN", firmware "9916R" 05.80.02.63   ← BRL 0x10000 OK
第 805 行: GTP 0x8140 id=.... fw=0000                            ← GTP 全 0
第 807 行: GTP 0x804E status=0
第 808 行: GTP 0x814E buffer_status=0 points=0
```

探针在 `resume sequence done` 之后执行，芯片当时处于工作状态，
GTP 仍全 0 → **BRL 才是正确协议**。`goodix_ts` 只是模块名，
Goodix 的 Berlin 系列在 vendor 内核里也用它加载（内部走 `goodix_brl_hw.c`）。

真正的线索来自同 SoC 兄弟移植（`Seanding1998/hakios-xnu-kernel`，
一加 Ace 2 / PHK110 / SM8475）：`docs/phk110/waves/wave12c-electrical.md`
记录该 SoC 上的触摸控制器**每 CS 帧只吐一个响应块，块按 ~20 ms 节拍
重新武装**，微秒级续读会踩进未武装窗口读回错位填充。

### 其他

- **goodix resume**：来自从未入 series 的 `pong-goodix-resume.patch`，
  reset + probe + 清除 report 字节，唤醒 Android 遗留的 sleep/gesture 状态。
- **Metal 插件部署**：94,928 B，用 2026-11-11 源码在 Mac 上重编并签名，
  通过 `0340` 的同一机制写入 `/private/var/pong/PongAdrenoMetal.bundle/`。
- **工具链**：`scripts/track-upstream-branches.py`（上游全分支追踪）、
  `scripts/research-gate.py`（研究完整性）、`scripts/eight-step-gate.py`
  （八步流程）、`scripts/porting-gate.py`（porting.toml schema）。

---

## 三、2026-11-12 变更摘要

### 触摸/GPU 驱动取自 `yibiya/fix/touch-gpu-bringup`

| 提交 | 取用日期 | 内容 |
|---|---|---|
| `2994f1f` | 2026-11-12 | `fix(input): supply actual K60 touch metadata` |
| `6565837` | 2026-11-12 | `fix(gpu): use monitor access for K60 RSC` |
| `4eb8395` | 2026-11-12 | `fix(gpu): map only consumed GCC pages` |
| `c80e0e1` | 2026-11-12 | `fix(input): adapt real Goodix and HID to K60`（触摸驱动重写）|

### 流程与门禁

- `docs/engineering/EIGHT-STEP-SPEC.md`：八步流程完整定义
  （目的 / 必做 / 证据格式 / 通过条件 / 反模式）。
- `docs/research/EIGHT-STEPS.toml`：逐硬件的八步证据。
- `docs/research/SOURCES.toml`：研究完整性清单。
- `CREDITS.md`：贡献者与外部来源。

---

## 六、2026-11-16 变更摘要

### 蓝牙阶梯第一次跑通，读到 QCA6490 的版本寄存器（P-219）

`ml_io_map` 的 `io_submap` 只有 8 MiB（`osfmk/arm/io_map.c:65`），而全内核 37 个
`ml_io_map` 调用点已占 7.23 MiB（`scripts/check-io-map-budget.py` 在已应用树上实测）。
蓝牙完整阶梯再要 1 MiB 的 TLMM 窗口（`K60_TLMM_SIZE = 0x00100000`）必然撞穿，
而 `:128` 的 `kmem_alloc` 在 `KMA_NOFAIL` 下不看返回值 —— 于是 `kmem_alloc(... 0x100021):
failed with 3` 变成控制台起来**之前**的 panic，现象是 0 字节日志，和「驱动从未运行」
完全无法区分。

`patches/xnu/0621-k60-io-submap-budget.patch` 把 `IO_MAP_SIZE` 提到 32 MiB（子图只预留
虚拟地址，未 map 的部分不花物理页）。单变量验证 `bt-d5-iomap`（series 233，同一配方只多
这一条）上机 `usblog-20261116-064150`：3,241 行 / 224,863 B / SpringBoard 132 / panic 0，
阶梯完整跑到固件下载 —— `:486 smmu plan sid 0x483 slot 110 bank 72 action install
dma 0x90bc20000`、`:488 dma buffer and smmu bypass ready`、`:493 clocks vote cbcr
core=0x4220`、`:494 full: qbt_boot enter`、**`:707 [bluetooth] QCA controller version
0x12110201`**、`:708 addon: serving 146068 0`、`:724 addon: serving 6442 0`。

当时还记录了 `:1345 marconi-bt: Unable to match bluetooth service in device tree.` 与 `:1346 Not a valid MAC address (all 00s)`，以及 `:186 K60 BT: published local address ee:98:c5:8a:6b:4e`、`:1347 bluetooth: Got local-mac-address`。这些只证明对应身份发布与用户态报错同时存在，不能据此把剩余问题缩成 ADT。后续 d7 在 NVM 阶段返回总预算超时，完整固件启动和 UART.SK 尚未通过；当前判读见文首审计，不沿用早前「内核已全通，只缺用户态节点」结论。

### 固件卷重建：能用，但不可复现（P-216，P-154 关闭）

同一检出、同一 pin、无未提交改动，三次重建固件卷得到三个哈希
（`ce12d145a71e` / `77ad2474a468` / `9f20de15388a`）。根因是 LLD 派生的 CodeView
build-id 不受 `SOURCE_DATE_EPOCH` 影响，而固件卷是压缩的，一个 GUID 变了就重写整个
压缩段——3,145,728 B 里 453,604 B 不同、1,739 个不连续区间。

**同一 payload 只换卷上机**（`fdtest-20261116a`，`boot.img 51d20538…`，证据
`usblog-20261116-025525`）：3384 行 / 230,107 B / SpringBoard 129 / `Early boot complete`
1 次 / `K60DATA mounted` 1 次 / panic 0 / `menu:` 与 `config: no boot entry` 0 次。
⇒ **P-154 关闭**：从当前 pin 重建的卷能找到 payload。FD 的 sha256 从此只当「这一次构建的
标识」，不当身份。新门禁 `scripts/check-firmware-volume.py`（9 例测试）。

### 固件卷的构建依赖一个只存在于本机的 commit（P-217）

`board.toml` 的 `[firmware].patches` 原本是空列表，注释称记录的 pin `6f805f2` 已含全部六个
K60 修复、本机的 `3d2a9fa` 是它的祖先。**两句都不成立**：`git merge-base 3d2a9fa 6f805f2`
返回空；`3d2a9fa` 的父提交 `3c9c7b2` 不在任何远程分支；11 个文件逐文件对比，pin 上只有
`AsmMacroLib.h` 是修好的（且上游用的是另一种修法），其余 10 个是原始状态。`Mu_Basecore`
是嵌套仓，构建读工作树内容而非 gitlink —— 所以本机一直能构建，**干净 clone 会构建出坏的卷**。

修法：工作树切到 `6f805f2`，五个修复改由 `[firmware].patches` 施加
（`Resources/MuPatches/{Auth-Service,Boot-Manager,K60-Exception-Image,Timer,Usb-Bus}.patch`，
均已被 `origin/main` 跟踪、对 pin `git apply --check` 全通过；应用后与 `3d2a9fa` 的 11 个文件
有 10 个逐字节相同）。新门禁 `scripts/check-basecore-pin.py`（10 例测试）钉住三件事：
工作树 HEAD 等于记录的 pin、每个补丁存在且能 apply、故意偏离必须在手册里写明。

### wifi 家族七张 0 字节镜像的真因（P-215）

`wifi-20261116c3`（`patches/wifi/0012` 让 `pong_smmu_lease_lock()` 惰性自建锁）上机
`usblog-20261116-015128`：221,429 B / 3,202 行 / **SpringBoard 132** / panic 0 /
`:482 K60DATA mounted` / `:972 Early boot complete`。

真因：UFS 的 `hostBringUp()` 取同一把 Apps SMMU 锁，而锁只在 `pong_rpmh_init()` 里分配、
后者由 `pong_wifi_start_optional()` 调用——UFS 更早。锁为 NULL 时 `pong_smmu_lease_lock()`
返回 false，UFS 直接 `transportFailure("Apps SMMU lease unavailable")` 放弃 transport，
没有根设备，内核在 console worker 起来前死掉，日志一个字节都没有。

### series 指纹双命名空间（P-214）

`build-strict.sh` 量的是 series **文件字节**（64 hex），`porting-gate.py` /
`record-boot.py` 量的是 `names+sizes`（16 hex），两者永远不相等，iron-4/hard-33 在 main
上恒红。修法：唯一实现 `scripts/series-fingerprint.py` + manifest 带
`"namespace": "names+sizes"` + 读者拒绝跨命名空间比较。

### 其它

- P-212（把配置打印成证据的日志）、P-213（门禁只读字面量不读变量传播）落账。
- bt 二分八张矩阵全部实飞：`h34`（h3+h4，不带 h1/h2）能起（SB 128），推翻「致命集是
  h3×h4」与「h2 是前置」两条推断；唯一站得住的表述是**全量 0005 四者齐备才 silent**。
- `probe: armed` 与 `[bluetooth] power=` 的缺失是 **h3 单独**造成的可观测性副作用。

## 五、2026-11-15 变更摘要

### 电池入口与 ADSP 发布器曾是死代码（P-208）

`adsp-20261115d`（`pong_handoff_publish=1`）真机 SpringBoard 132、panic 0，却
`K60Handoff:` 命中 0 次。`nm -u IOKitBSDInit.cpo` 显示该 TU 从未引用
`k60_adsp_handoff_publish` / `k60_physical_battery_start`：`-DXNU_K60_PHYSICAL_BATTERY=1`
只挂在 `KernelConfigTables.cpo` 上，`iokit/bsddev/IOKitBSDInit.cpp` 的守卫块整块编译成空，
而 `-force_load` 让符号永远在 kernel 里，所以 P-190 一直假绿。define 已进全局
`EXTRA_CFLAGS`，并新增 P-208 门禁（要求 `IOKitBSDInit.cpo` 引用该符号，仅在
`--kernel` 显式给出时判决）。`baseline-20261115a` 的桩路径（无载体）也已验证通过。

### ADSP 固件载体合入 main（PAS1 解锁的第一步）

- `feat/adsp-carrier`（27 提交）no-ff 合入（`996aac6`）：26 记录 / 23,506,184 B 的
  ADSP 镜像容器经 `0620-k60-adsp-blob.patch` + `osfmk/arm64/k60_adsp_blob.s` 内嵌进
  内核（P-197 的载体 workaround），`build-strict.sh --adsp-blob` 负责生成、校验、
  输入 pin 与 manifest 键。
- 上机验证 `adsp-20261115c`（kernel `402f8cb1…` 128,991,232 B）：真机
  `usblog-20261115-213413` 干净进桌面（SpringBoard 128 行、panic 0）；发布器按设计
  休眠（该图没有 `pong_handoff_publish=1`）。功能图 `adsp-20261115d` 已出
  （30 args / 598 B），等上机窗口。
- 补 `f760086`：无 `--adsp-blob` 的构建写一字节桩 + `len=0`，否则 0620 无条件登记
  的 `.s` 会让内核 make 缺源失败。

### refmine 判决工具合入 main

- `feat/judge-tools` 原基于 `9176f5c`（旧 main），直接合并会删掉 charger 六篇、
  P-205/P-206 与 identity seed 文件；Lead 先 rebase 到 main 再 no-ff 合并
  （`4f56970`）。新增 `scripts/judge-z0.sh`、`scripts/judge-wifi-boot.py`
  与两套测试（11 + 14 例），以及 `docs/wifi` 判决账本修正（P-201 口径）。

### 平台身份种子（identity seed）落地并真机验证

- `board.toml` 的 `[payload."adt"]` 增加 `"unique_chip_id" = "required"`；
  `build-strict.sh` 默认 `UNIXNU_UNIQUE_CHIP_ID=4B36305400000001` 并转发
  `--unique-chip-id`（`3ea8d71` / `dafa502` / `2f9f991`）。
- 离线 payload 验证：`unique-chip-id` 5 处、`chip-id` 9 处（此前 0）。
- `seed-20261115a`（kernel `a07e9565…`、boot.img `1fc1169e…`）真机：
  `usblog-20261115-155741`，247,731 B / SpringBoard 183 / 无 panic /
  `no platform identity` 0 命中 → `3ea8d71` 记 `state="booted"`（`3e59ba5`）。

### 上机窗口（2026-11-15）

- `wifi-20261116t2`（固件挪 `__DATA,__const`）：port-not-observed → 固件驻留
  假设否证，wifi 只剩 DarwinBoot pool/窗口通道方向。
- `bt-s4c-20261115c`（负向，空 blob）：进桌面，`addon: no GpuAddon property`
  判据命中、`K60 BT: published local address ee:98:c5:8a:6b:4e`（identity 生效）；
  新崩溃族 C：backboardd `getBytes:range:`（根因 = `0509` 三属性发成 OSString，
  已立项 `docs/research/display/BACKBOARD-CRASH-FAMILIES.md`）。
- `bt-s4b-20261115c`（正向，带 blob）：port-not-observed → 唯一变量 =
  `patches/bt/0005` 与 blob 的组合，bt 线四 hunk 二分图（h1–h4）已备齐待飞。
- `usb-20261115c`（mode-2）：boot-and-echo 全流程 PASS（COM5 9.5 s、
  sent=64 received=64）；`usb-20261115d`（mode-1）：265,561 B / SB 133 /
  五条 `K60BEACON` 自发信标，主机侧 MI_00=COM6、MI_02=vendor 无驱动（预期）。
  P1+P2 合体经真机验证，usb 线收工。
- `thermal-20261115b`（bias=85000）：22 passed / 0 failed、tsens zone 发布
  `Thermal_Level_Warning=3`；cooling 终局排序 ddr 停核 > cpufreq-cdev（EPSS 只读）。

### 流程与门禁

- P-203：`git worktree prune` 在 linked worktree 里跑会清掉主仓 `.git/worktrees/`
  下全部管理目录（19 棵全挂、不可逆）——guard 拒 shared-metadata 动词 +
  `scripts/repair-worktrees.py` 通用修复器（29 例宿主测试）。
- P-204：判据不能建立在「某个串出现 N 次」上（一天三次同形错误），判据必须
  自证、指向具体对象、格式串从源码抄。
- P-205 加强（`2152c6e`）：`check-readme.py` 新增第五条对账——两份 README 的
  八步表块必须等于 `render-eight-step-table.py` 从 EIGHT-STEPS.toml 现场渲染的
  结果。从此「合并一个新增 `[hardware.*]` 行的分支而没重生成八步图」会在
  check-rules 直接红（自测 10 例）。
- `feat/charger` 11 提交 no-ff 合入 main（`fd6adeb`）：订阅 ACK 按 ADSP 固件
  opcode-4 handler 钉死 (type=1, 16 B)，`build-k60-physical-battery.py` 产出
  `MEASURED_NOTIFY_REPLY=(1,16)` 且抓包只能确认不能覆盖；GLINK 契约与
  `K60Battmgr` 白名单对齐；104 字节 handoff 发布规范落库。八步表新增充电行
- P-206（`c97a4cf`）：`check-build-env.py` 不再写死 `mondrian` board 目录——从
  out 树按 mtime 推导（wifi 线的 `mondrian_wifi` 首次构建死在
  `Availability.h` file not found 而门禁一直验旧树假绿）；`FAKEROOT_FILES`
  2→5（三个 Availability 头 + 两个 firehose 文件）。
  （①–⑦ ✅、⑧ 待上机），真机验证排在 ADSP PAS1 之后。
- P-205 + ★36 第 7 条：README 的日期、编号、门禁点名必须与 STATUS /
  HARD-RULES / PITFALLS / build-strict.sh 可对账，新门禁 `scripts/check-readme.py`。

---

## 四、相关文档

| 文档 | 内容 |
|---|---|
| `docs/engineering/EIGHT-STEP-SPEC.md` | 八步流程规范 |
| `docs/engineering/HARD-RULES.md` | 铁则 ★1–★35 |
| `docs/engineering/PITFALLS.md` | 坑记录 P-01–P-130 |
| `docs/engineering/ANDROID-HW-TRUTH.md` | Android 实机硬件真值 |
| `docs/engineering/TOUCH-STATEMACHINE.md` | 官方 Goodix 驱动状态机 |
| `docs/engineering/K60-TOUCH-CHECKLIST.md` | 触摸八步核对清单 |
| `porting.toml` | 14 个子系统的记录（官网设备页数据源）|
| `CREDITS.md` | 贡献者与来源 |

## GPU / Metal：种子已就位，插件无人加载（2026-11-13 06:16 实测）

`K60SEED` 三行证明内核侧投递成功，且权限与判据完全吻合：

```
K60SEED /private/var/pong/PongAdrenoMetal.publish          bytes=2   resid=0 error=0 uid=0 mode=0x81a4
K60SEED /private/var/pong/PongAdrenoMetal.clients          bytes=122 resid=0 error=0 uid=0 mode=0x81a4
K60SEED /private/var/pong/PongAdrenoMetal.bundle/Info.plist bytes=555 resid=0 error=0 uid=0 mode=0x81ed
```

`0x81a4` = 0644、`0x81ed` = 0755、`uid=0`，满足 `PongMetalPlugin.mm:191-200` 的
`S_ISREG` / `st_uid == 0` / `(st_mode & 022) == 0` 三个条件。

同一次启动里 `PONG METAL: … publication status=0x0`，说明 `IOAcceleratorES` 也发布了。

**但 UI 依旧判定软件路径**，而且原因是可定位的：`userland/ui_compat.c:510` 只有在
`MTLCreateSystemDefaultDevice()` 返回 nil 时才打印
`optional camera-filter GPU prewarm skipped (software-only platform)`——
所以那不是“策略选择”，是**这个进程里确实没有 Metal 设备**。

同一份日志里 `DYLD_INSERT`、`PongMetal`、`libpong` 三个词零命中，
`NativeAdrenoPublish.cpp` 的 MetalPluginName 读取者计数也没有输出，
说明 `PongAdrenoMetal.bundle` 虽然被 0340 部署到 `/private/var/pong/`，
**却从来没有任何进程 dlopen 过它**。Apple 的 Metal 装载器只认
`/System/Library/Extensions/<MetalPluginName>.bundle`，而我们根卷是密封的（P-27），
所以“把 bundle 放对位置”这条路本身不成立。

结论：剩下的不是权限问题，也不是 GPU 硬件问题，而是**装载路径**问题——
必须由用户态自己在调用 `MTLCreateSystemDefaultDevice()` 之前
`dlopen("/private/var/pong/PongAdrenoMetal.bundle/PongAdrenoMetal", RTLD_NOW|RTLD_GLOBAL)`，
让 ObjC 类先注册进进程，再让 Metal 去匹配 IOAcceleratorES。

## GPU / Metal 历史样本（2026-11-13；后续证据以文首现状为准）

> 以下是该次镜像的观察及当时假设，不代表所有后续镜像。后续已有六文件部署成功记录，也有 `pong_metal=1` 的 backboardd 失败；不能由一次发布成功推断崩溃已根治，不能由当时缺文件推断今天仍缺。

三条来自 `E:\iOS Port\Work\evidence\usblog-20261113-055021\console.log`：

```
616: PONG METAL: real IOAcceleratorES provider published for20G81 discovery
618: PONG METAL: NativeAdreno complete runtime publication status=0x0
622: PONG ADRENO: startup COMPLETE; hardware armed result=0 a=0x40000007 b=0x20010000
712: Pong init: native Metal entry enabled for backboardd
1557: Pong UI: optional camera-filter GPU prewarm skipped (software-only platform)
```

1. **该样本在 `pong_metal=1` 时发布 provider 并出现 `Early boot complete`。** 这只能修正「永远不能发布/启动」的绝对表述，不能证明所有 backboardd 崩溃都由旧 Data/libSystem 问题造成；后续失败仍需逐镜像核验。
2. **`pong_metal=2` 时那段发布代码根本不会执行**，所以"看不到 Metal"曾长期被误读
   为失败；实际是 `PongAdrenoNativeGlue.cpp:43-49` 只在 `metal==1` 时调用
   `PongAdrenoPublishMetalAccelerator()`。
3. **该样本用户态仍判定为 software-only**（第 1557 行）。当时文件部署不全是候选原因，尚不能排除内核/接口路径：
   日志里 `K60METALPLUGIN deploy bytes=94928` 只有 bundle 的**可执行文件**，
   缺 `Info.plist`、`PongAdrenoMetal.publish`、`PongAdrenoMetal.clients`，
   以及 `PongMetalBridge.dylib`、`libvulkan_freedreno.dylib`。`PongMetalPlugin.mm:191-200`
   要求 `.publish` 内容为 `1`、属主 uid 0、组与其他位不可写，否则
   `selectedClient()` 会返回 false；这是需要验证的部署前置条件，不能单独证明 software-only 的全部原因。

缺失清单与体积：`Info.plist` 695 B、`PongAdrenoMetal.publish` 2 B、
`PongAdrenoMetal.clients` 数十字节（这三项极小，可用内核 blob 方式部署）；
`PongMetalBridge.dylib` ≈33 MB、`libvulkan_freedreno.dylib` ≈18 MB（必须走
文件系统，不可能做成 C 数组）。

## 2026-11-18 GPU 逐行搬运实测：比纹理慢 14.6 ms，`submit` 与搬运形状无关

- `gpu-stride-20261118`（`usblog-20261118-181618`，295,620 B）判 **FAIL**，唯一失败项是 S6：
  逐行搬运下 `submit` 中位数 11,483 µs，未达 ≤6,000 µs。
- 与 `gpu-import-scope2` 逐项对照：`encode` 389 → 15,040 µs、`copy` 23.0 → 37.6 ms，
  而 `submit` 11,478 → 11,483 µs。**删掉每帧纹理让每帧慢 14.6 ms**，纹理路径已恢复；
  3,200 条命令各要 ~4.7 µs 编码，是真正的成本所在（P-235）。
- `submit` 在两种完全不同的搬运形状下只差 5 µs，加上 45 样本的 `r(submit,gpu)=0.007`，
  判定它是翻译层每次提交的固定 CPU 开销；下一步进 `commit_now`/`submit_batch` 打点，
  不再在外层调搬运形状。
- 帧率 7.04 fps（669 帧 / 95 s），与 `present()` 的单帧 23–37 ms 同量级；
  距 120 fps（≤8.3 ms/帧）还差一个数量级。

## 2026-11-18 GPU 帧路径：成本被定位到 `presenter->present()`，采样节奏教训记入 P-233

两次上机都是 Lead 自己飞的，只 `fastboot boot`，没有写过分区。

**第一飞 `gpu-stages-20261118`（证据 `usblog-20261118-135714`）** 把官方文档
`/zh/porting/gpu` 的七阶段拆成两段可读计时：内核侧 `PONG SCANOUT: frame=N prepare=…
offer_and_copy=… total=…`、渲染线程侧 `last frame: wait=… copy=… done=…`。实测
`prepare` 4–12 µs、`offer_and_copy` 13,296–37,320 µs、`copy` 16,813–19,833 µs、`done` 38–55 µs
⇒ 成本全在 `presenter->present()`（F6），锁页与 offer 交接都被排除。18.4 MB / 16.8 ms ≈ 1.1 GB/s，
远低于 A730 blit 的预期带宽。

**同日修掉三个问题**（`38b44bed`）：①`_k60Us()` 的跨整秒负数强转会把 17 ms 算成小时级，
换成带借位的 `PongScanoutTiming.h` 并用 `test-scanout-timing.py` 真编译执行 11 例；
②`report()` 的 256 字节缓冲把整行尾部连同换行一起截掉，改成 768 字节且强制换行；
③跨帧复用导入会让 GPU 读已 `release` 的映射（`PongAdrenoScanout.cpp:195-196` 每帧释放），
缓存整体删除，改为每帧在 `present()` 内导入一次（`test-presenter-import-scope.py` 13 例钉住）。

**第二飞 `gpu-import-scope-20261118`（`boot.img 111851fa…`，证据 `usblog-20261118-161936`）**
抓取完整（231,325 B / 3,400 行）、`K60KEXC` 0、`actual GPU scanout copy completed` 2 次，
但**一条阶段样本都没有**：报告行每 60 帧一条，而这次玩家态只有
`MiniIOMobileFramebuffer: 22 frames in 54713 ms`。判据与采样节奏没有一起设计 ⇒ **P-233**。
采样改为「前 8 帧每帧一条、之后每 10 帧一条」，`FLIGHT-CARD-20261118k.md` 是按新节奏写的卡，
镜像 `gpu-import-scope2-20261118`（`boot.img f67c4983…`）已构建、`verify-boot-image: OK`、
卡片门禁 ✅ —— **等设备回到 fastboot 才能飞**。

当前里程碑：首帧（软件合成）已成立、Metal 出帧（`c>0`）已成立、**帧率仍只有 0.4–7.8 fps**，
120 fps 与跟手远未达成。下一步按 k 卡的 F6/F7 分支决定：`gpu` 占 `sum` 的 0.8 以上 ⇒ 转
Turnip 渲染模式（本机被 `PongMetalPlugin.mm:136` 强制 `TU_DEBUG=sysmem,nocb`，官方默认 `gmem,nocb`）；
`encode`+`submit` 占 0.6 以上 ⇒ 转命令提交的批量/复用。

**第三飞 `gpu-import-scope2-20261118`（`boot.img f67c4983…`，证据 `usblog-20261118-171507`）** 判决 PASS：
54 条阶段样本，S1–S8 全过（`K60KEXC` 0、backboardd 崩 0、中位 `copy` 23.0 ms、`imports==frames` 54/54）。
归因第一次是**量出来的**而不是推的：45 条稳态样本里 `import` 0.2 %、`encode` 1.9 %、
**`submit` 49.6 %、`gpu` 45.9 %**，`sum` 与 `copy` 中位只差 +1.8 %。

两个结论由此而定：

1. **删掉跨帧导入缓存没有代价**（每帧重导入中位 54 µs）——那条缓存本来只是为了性能，现在理由彻底消失。
2. **`commit` 不是等 GPU**：`pearson r(submit, gpu) = 0.007`、`r(submit, 上一帧 gpu) = 0.088`，
   极差 0.05–4.99 也说明它不跟随 GPU。所以 8–11 ms 的 `submit` 是翻译层里的 CPU 工作。

同一飞暴露一个测量缺陷并记为 **P-234**：`wait/copy/done` 打印时除以 1000 却仍标 `us`，
外层看起来比内层小一千倍；若照字面读会得到「copy 已经免费」的反向结论。

下一张 `gpu-stride-20261118`（卡 `FLIGHT-CARD-20261118l.md`）只回答一个问题：
这条拷贝是整段一次还是逐行 3200 次？它同时删掉线性纹理分支——那条分支会让翻译层每帧
建一个 Vulkan image 并分配内存，正是「CPU 侧 per-frame 开销」最可能的形状。
若本来就已是整段，则纹理分支从来不是成本，下一步转去翻译层内部测量 `commit_now`。

当前里程碑：首帧（软件合成）已成立、Metal 出帧（`c>0`）已成立、**帧率仍只有 3.1 fps**（样本区间
469 帧 / 150 s），而 `present()` 只占 23 ms（理论上限 43 fps）⇒ 帧路径之外还有别的瓶颈，
120 fps 与跟手远未达成。
