# UniXNU-mondrian

> **这是 Xiaomi 12S Pro（unicorn，SM8475）的 iOS 27.0.1 / 24A446 迁移工作树**，
> 以 K60 mainline 为基线。当前进度、测试证据和下一步见
> [`docs/12spro/README.md`](docs/12spro/README.md)。
> 截至 Test 50（2027-01-02）：256 MiB OwnerData seed 的 checkpoint map 条目按地址排序后
> 被 Apple APFS 接受，`OwnerData` 挂载成功（65,536 × 4 KiB）；ENOSPC 从 Test 45 的
> 674 降到 1，launchd 全程存活。UserEventAgent 的 com.apple.alarm 插件仍以
> `+0x26d0` 陷阱循环（至少 11 个 PID 出现异常记录），lsd、containermanagerd、
> MobileFileIntegrity 等服务仍退出；256 MiB 卷尾段仅剩 1,451 空闲块。Test 35 之后
> 所有测试仍为不写分区的 `fastboot boot`，userdata 仍是 Test 35 基线；Unicorn 显示、
> FTS 触摸、GPU/DPU、电池和 BT/WiFi 等硬件层尚未移植。下方 K60 主线状态是上游
> 说明，不代表 12S Pro 的硬件现状。

Redmi K60（代号 **mondrian**，高通 **SM8475**）的 UniXNU 设备支持仓库。

**当前目标：iOS 27.0.1（24A446，iPhone17,2 身份、arm64e）在 xnu-12377（Darwin 25.5.0）上走到 SpringBoard，再按线回修硬件。**

[English](README_EN.md)

> 最后更新：2026-12-27。状态明细见 [`docs/engineering/STATUS.md`](docs/engineering/STATUS.md)，总方案见 [`docs/engineering/PORTING-PLAN.md`](docs/engineering/PORTING-PLAN.md)，工作流见 [`docs/engineering/WORKFLOW.md`](docs/engineering/WORKFLOW.md)。

- `main` 是 iOS 27 线唯一基线，当前已真机验证至 **`nm-v29-wifi27`**（iOS 27.0.1 / 24A446）：稳定锁屏与桌面、`NativeAdrenoMetalV2` 纯原生 GPU（`AIR → NIR → IR3 → PM4`）+ DPU 直扫、Goodix GT9916R 单指触控、PMIC 物理按键（电源键锁屏/亮屏）、ADSP PAS1 Route A 物理电池电量与充电遥测（`IOPMPowerSource`）、QCA6490 蓝牙（双向发现 / SSP 配对 / Link Key 跨重启持久化）以及 QCA6490 Wi-Fi（`wifid` 实时扫网与联网）。详情见 [`STATUS.md`](docs/engineering/STATUS.md) 的 2026-12-25 当前结论。
- 音频（iOS 27）：未完成的调试改动已拆至独立分支 **`feat/audio-ios27-wip`**，保持 `main` 停留在已验证的 `nm-v29-wifi27` 基线。离线分析已定位 `VirtualAudio.plugin` 的 `AllowOnlyNull` / `'srzl'` 闸门与原生 `Device_Thunderbolt_Aspen` 路径，供后续开发者继续适配。
- 跨平台构建说明：`seed/k60-data-seed.dbr`（32 MiB，重新生成需 macOS `hdiutil`/`diskutil`）与 `scripts/xnu-fileset-reference/mach.release.bcm2837.unstripped.noctf`（15.5 MiB，重新生成需 macOS Xcode 26.5 `--lto`）已直接随仓库提供，**日常在 Linux / WSL 上构建无需 Mac**。仓库不包含任何 Apple IPSW / DMG / 私有密钥。
- 感谢 **Emilelu**、**yibiya (sduuub)**、**xNekom**、**Chengdong-Yu**、**XTOM0706**、**Seanding1998**、**Ken-u**、**mzyxsl** 及 **UniXNU** 官方与社区开发者，完整来源与致谢见 [`CREDITS.md`](CREDITS.md) 和 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- 背光：AppleARMBacklight 最小服务与 iPadOS 27 校准属性已发布；用户目视确认了真正的面板睡眠/唤醒（`0x28→0x10` / `0x11→0x29`）。正常亮度调节仍无效（301 次 `0x51` 全部 `rc=0` 但屏幕不变暗），已暂停；实验提交已回退到 `b886960a`。下一步按项目顺序是触摸（Goodix GT9916R）。
- `unixnu` 分区已写入 27 三窗口镜像（34,359,738,368 B；OS / SystemOS / Data 四段 `cmp -n` 全部 MATCH）。
- iOS 16.6.1 的旧配置仍在 `configs/mondrian_defconfig` 等位置保留作参考，但已不是主线。27 线的 blocker 记录见 [`docs/engineering/IOS27-FLIGHT-BLOCKERS.toml`](docs/engineering/IOS27-FLIGHT-BLOCKERS.toml)。

## 八步流程进度

> 下表由 `docs/research/EIGHT-STEPS.toml` 生成，是 **iOS 16.6.1 线的历史八步证据**，不代表 iOS 27 当前状态。iOS 27 的当前状态见 [`docs/engineering/STATUS.md`](docs/engineering/STATUS.md) 的 2026-12-15 当前结论；[`docs/research/EIGHT-STEPS-27.toml`](docs/research/EIGHT-STEPS-27.toml) 仍是 11 月的研究账本（未含显示/触摸）。

<!-- EIGHT-STEP-TABLE:BEGIN -->
| 硬件 | ① 同型 | ② 官方 | ③ 反编译 | ④ 广域 | ⑤ 方案 | ⑥ 深挖 | ⑦ 核验 | ⑧ 上机 | 当前状态 |
|---|---|---|---|---|---|---|---|---|---|
| **触摸（Goodix GT9916R / BERLIN）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **八步全通** |
| **GPU（Adreno 730v3 / Metal）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | 可刷机（⑦ 已核验） |
| **存储（UFS 3.1 / unixnu 三窗分区）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **八步全通** |
| **显示（m11a 面板 / DSI / 背光 / 120Hz）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **八步全通** |
| **亮度（12-bit DBV / 背光一致性）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **八步全通** |
| **固件与启动链（UEFI / DarwinBoot / payload）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **八步全通** |
| **按键（power / volume）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **八步全通** |
| **蓝牙（QCA6490 / HCI over UART）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | 已暂停（flash 门禁不选择） |
| **无线（QCA6490 / PCIe + MHI）** | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ❌ | ❌ | 已暂停（flash 门禁不选择） |
| **音频（WCD938x + AW88261 / ADSP PAS1）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ | 已暂停（flash 门禁不选择） |
| **电池（IOPMPowerSource / PMIC GLINK）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | 可刷机（⑦ 已核验） |
| **充电 / 电池协议（qti_battery_charger + pmic_glink）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | 可刷机（⑦ 已核验） |
| **USB（DWC3 复合设备 / 控制台 / 回环）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **八步全通** |
| **thermal** | ✅ | ✅ | ❌ | ✅ | ✅ | ❌ | ◐ | ✅ | device-verified |
| **蜂窝（X70 modem / DXE 载具 / QRTR）** | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ | ❌ | 进行中 |
| **壁纸 / 换壁纸后进不去系统 / 桌面小组件（SpringBoard·PosterBoard·WallpaperKit）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | 可刷机（⑦ 已核验） |
| CPU | — | — | — | — | — | — | — | ✅ | device-verified（未建八步记录） |
| 电源 | — | — | — | — | — | — | — | ✅ | device-verified（未建八步记录） |
| 诊断 | — | — | — | — | — | — | — | ✅ | device-verified（未建八步记录） |
| USB | — | — | — | — | — | — | — | ✅ | device-verified（未建八步记录） |
| 基带 | — | — | — | — | — | — | — | — | planned |
| DSP | — | — | — | — | — | — | — | — | planned |

> ✅ 完成　◐ 部分　❌ 未完成　— 未建立记录
>
> 表格由 `scripts/render-eight-step-table.py` 从 `docs/research/EIGHT-STEPS.toml` 生成，`--check` 可校验两份 README 是否与数据一致。
> 八步定义见 [`docs/engineering/EIGHT-STEP-SPEC.md`](docs/engineering/EIGHT-STEP-SPEC.md)。
<!-- EIGHT-STEP-TABLE:END -->

## 构建

27 线：

```bash
K60_DEVICE_INPUT=/path/to/isolated-device-input \
K60_OUT=/path/to/isolated-out \
UNIXNU=/opt/k60/trees/ios27-fw UNIXNU_OUT=/opt/k60/trees/ios27-out \
UNIXNU_UEFI=/path/to/uefi-mondrian \
bash scripts/build-ios27-linux.sh
```

构建成功必须同时核对 `kernel.macho` 新哈希、`payload.img` 的 declared transform 与 `boot.img` manifest；包装脚本退出 0 不单独代表成功。
16.6.1 归档线仍用 `scripts/build-strict.sh <tag> --fd <verified.fd>`（实验构建唯一入口）。

## 门禁

`scripts/check-rules.py` 执行 [`docs/engineering/RULES.toml`](docs/engineering/RULES.toml) 里登记的全部门禁（铁则、坑门禁、上游研判、输入同步、快照 tag 等，当前 207 条）；`build-strict.sh` 还内嵌下列检查：

<!-- GATE-TABLE:BEGIN -->
| 门禁 | 检查内容 |
|---|---|
| `scripts/check-build-env.py` | 构建环境完整（Darwin 工具链 shim、fakeroot，P-185） |
| `scripts/eight-step-gate.py` | 八步证据完整；`build` 需 ①–⑥，`flash` 需 ①–⑦ + ⑧ 预测 |
| `scripts/check-kernel-archives.py` | 强制链接的归档确实进了内核（P-190） |
| `scripts/check-metal-blob.py` | Metal 插件容器自洽（magic/条目数/对齐/不重叠） |
| `scripts/check-image-args.py` | 镜像命令行 ≤607 B、无 `debug=1`/`epoch=1`、无未声明参数 |
| `scripts/verify-boot-image.py` | boot 镜像可解包、kernel/payload 槽位与 manifest 一致 |
| `scripts/render-eight-step-table.py --check` | README 八步表与 `EIGHT-STEPS.toml` 一致 |
| `scripts/check-docs.py` | 文档索引与链接完整（★36） |
| `scripts/check-readme.py` | README 双语互链、日期不早于 STATUS、门禁表不过时 |
<!-- GATE-TABLE:END -->

`check-readme.py` 会把上表与 `build-strict.sh` 的内嵌门禁逐名对账：新门禁不写进表、或表里点名不存在的脚本，都直接失败。

## 数据安全

- 只用 `fastboot boot`（RAM 临时引导），**不 flash 任何分区**。
- XNU 的 root/Data 使用独立 `unixnu` 分区，不写安卓 `userdata`。
- **绝对禁止** `fastboot flash persist` / `flash all`（TEE 密钥永久损坏）。

## 作业纪律

1. **八步流水线**：同型 → 官方 → 反编译 → 广域 → 方案 → 深挖 → 核验 → 上机；缺一步不得上机（[`docs/engineering/EIGHT-STEP-SPEC.md`](docs/engineering/EIGHT-STEP-SPEC.md)）。
2. **先查已有实现**：动手写驱动前查 `UniXNU/components.toml`、[驱动仓库列表](https://unixnu.com/zh/drivers/repositories)，并过 `scripts/check-capability-reuse.py`（铁则 20）。
3. **坑必记录**：[`docs/engineering/PITFALLS.md`](docs/engineering/PITFALLS.md)，坑号先由 Lead 在 [`docs/engineering/PITFALL-IDS.md`](docs/engineering/PITFALL-IDS.md) 分配。
4. **改动及时 commit、阶段性成果及时 push**；禁止强推与 `worktree prune`/`gc`/`repack`（铁则 18、P-203）。
5. **上机由 Lead 统一调度**；每次飞行先挂串口/屏幕取证，再 `fastboot boot`。

## 结构

| 路径 | 内容 |
|---|---|
| `board.toml` | `schema_version = 2` 设备配置、组件选择与 `os_overrides` |
| `porting.toml` | 子系统记录（官网设备页数据源） |
| `configs/` | `mondrian_defconfig`（16.6.1）与 `mondrian_ios27_defconfig`（27） |
| `dts/mondrian.dts` | 板级设备树（SoC 节点来自 feed） |
| `patches/xnu-12377/` | 27 补丁与 `series`（四层之一） |
| `patches/xnu/` | 16.6.1 归档补丁与 `series` |
| `drivers/` | PongAdreno / NativeUfs / NativeRamBlock / ArmCpu / ArmDTPlatform |
| `kits/` | 本仓携带的 kit（`VerifiedRoot`、`mondrian` 探针） |
| `scripts/` | 构建、门禁与一次性工具 |
| `docs/engineering/` | 铁则、坑记录、状态、方案与工作流 |
| `docs/research/` | 八步证据、参考源账本与研究文档 |

## 四层仓库

### 1. 四个仓库如何配合

| 层 | 仓库 | 角色 | 是否必选 | 与本仓的关系 |
|---|---|---|---|---|
| 设备 | [lwhhz/UniXNU-mondrian](https://github.com/lwhhz/UniXNU-mondrian)（本仓） | `board.toml`、`dts/mondrian.dts`、补丁、驱动、构建入口 | **必选** | **`main`** = 已验证的 `nm-v29-wifi27` 基线；**`feat/audio-ios27-wip`** = 进行中的音频调试分支 |
| 框架 | [lwhhz/UniXNU](https://github.com/lwhhz/UniXNU)（上游 [UniXNU/UniXNU](https://github.com/UniXNU/UniXNU)） | `unixnu` CLI、iOS 27 profile、`payload.py`（1023 B 命令行）、组件目录 | **必选** | 通过 `UNIXNU=/path/to/UniXNU` 传给 `scripts/build-ios27-linux.sh` |
| 固件 | [lwhhz/uefi-mondrian](https://github.com/lwhhz/uefi-mondrian) | EDK2 / Mu-Silicium + `DarwinBoot`（256 MB 内核读取、`VROOTB01`） | **打包 `boot.img` 必选** | 通过 `UNIXNU_UEFI=/path/to/uefi-mondrian` 传给 `scripts/build-ios27-linux.sh`，产出 `SILICIUM_UEFI.fd` |
| SoC | [xNekom/UniXNU-sm8475-common](https://github.com/xNekom/UniXNU-sm8475-common)（归档镜像 [lwhhz/UniXNU-sm8475-common](https://github.com/lwhhz/UniXNU-sm8475-common)） | `soc.toml`、`configs/sm8475.config`、`dts/sm8475.dtsi`、`patches/xnu-12377/` | **自动拉取** | 构建时由 [`feeds.toml`](feeds.toml) 自动拉取 `xNekom` 的 `20a30fd`（带 `xnu-12377` 补丁）；`lwhhz/UniXNU-sm8475-common` 仅作上游基础层参考/备用，无需手动 clone |

> 本仓库基于社区开源工作整理发布；原 `Emilelu/*` 参考仓保留为 `emilelu` 远端与 fork 上游，完整来源见 [`CREDITS.md`](CREDITS.md)。

### 2. 新接手快速开始

```bash
# 1. 拉取必选三仓（SoC 仓由 feeds.toml 自动拉取）
git clone https://github.com/lwhhz/UniXNU-mondrian.git
git clone --recurse-submodules https://github.com/lwhhz/UniXNU.git
git clone --recurse-submodules https://github.com/lwhhz/uefi-mondrian.git

# 2. 若要继续调试音频，再切到 WIP 分支
# git -C UniXNU-mondrian checkout feat/audio-ios27-wip

# 3. 准备仅限本地的输入（仓库已内置需 macOS 生成的 seed/k60-data-seed.dbr 与 carried LTO reference，日常 Linux/WSL 构建无需 Mac；不含 Apple/厂商私有文件）：
#    - iPhone17,2_27.0.1_24A446_Restore.ipsw  (UNIXNU_IPSW=)
#    - 从自己 K60 提取的 ADSP / Wi-Fi 固件，以及编译好的 NativeAdrenoMetal.bundle 与 trustcache
#    - （可选，仅需从零重编这两个文件时才要 Mac：k60-make-data-seed.py 与 build-fileset-release-reference.py --lto）

# 4. 在 Linux / WSL 中构建
UNIXNU=$PWD/UniXNU \
UNIXNU_UEFI=$PWD/uefi-mondrian \
UNIXNU_OUT=$PWD/ios27-out \
bash UniXNU-mondrian/scripts/build-ios27-linux.sh
```

> 仅使用 `fastboot boot <boot.img>` 做临时 RAM 引导，**永不** `fastboot flash`。构建时需确保树干净且先通过 `scripts/check-aoci-index.py`。

## 分支

`main` 是唯一基线；历史线以 `archive/` 开头（如 `archive/ios16-20261120`）。所有未合入分支登记在 [`docs/engineering/BRANCH-REGISTRY.toml`](docs/engineering/BRANCH-REGISTRY.toml)，含 purpose / merge_plan / flight 状态；未登记的新分支会被 `check-branch-registry.py` 拒绝。

## 文档

| 文档 | 内容 |
|---|---|
| [`docs/INDEX.md`](docs/INDEX.md) | 文档总入口：阅读顺序、全量目录、门禁命令 |
| [`docs/engineering/STATUS.md`](docs/engineering/STATUS.md) | 硬件状态与变更记录 |
| [`docs/engineering/PORTING-PLAN.md`](docs/engineering/PORTING-PLAN.md) | 移植总方案：四层、启动链、缺口、产物与回退 |
| [`docs/engineering/WORKFLOW.md`](docs/engineering/WORKFLOW.md) | 工作流：铁则、八步、构建/上机、DSH 多线协作 |
| [`docs/engineering/EIGHT-STEP-SPEC.md`](docs/engineering/EIGHT-STEP-SPEC.md) | 八步流程规范 |
| [`docs/engineering/BOOT-PROCEDURE.md`](docs/engineering/BOOT-PROCEDURE.md) | 启动流程唯一入口（铁则 8） |
| [`docs/engineering/IOS-SCOPE.md`](docs/engineering/IOS-SCOPE.md) | iOS 迁移边界：只保留可转移的活 |
| [`docs/engineering/PITFALLS.md`](docs/engineering/PITFALLS.md) | 坑记录 P-01–P-325 |
| [`docs/engineering/HARD-RULES.md`](docs/engineering/HARD-RULES.md) | 铁则 ★1–★37 |
| [`CREDITS.md`](CREDITS.md) | 贡献者与全部外部来源 |
| [`README_EN.md`](README_EN.md) | English |

**交接阅读顺序**（新接手的人按这个顺序读）

新接手的人按这个顺序读，不用先翻历史：
1. [`AGENTS.md`](AGENTS.md) — 项目总闸：目录布局、先读顺序、铁则与门禁清单
2. [`docs/engineering/PROJECT-AGENTS.md`](docs/engineering/PROJECT-AGENTS.md) — 同上，详版
3. [`docs/engineering/PORTING-PLAN.md`](docs/engineering/PORTING-PLAN.md) — 四层移植方案、启动链、缺口与回退
4. [`docs/engineering/WORKFLOW.md`](docs/engineering/WORKFLOW.md) — 构建/上机/证据/多线协作工作流
5. [`docs/engineering/COLLABORATION-RULES.md`](docs/engineering/COLLABORATION-RULES.md) — 多线并行规则
6. [`docs/engineering/FIRST-BOOT-PLAYBOOK.md`](docs/engineering/FIRST-BOOT-PLAYBOOK.md) — 首次启动操作顺序与判据
7. [`docs/engineering/FAILURE-MODE-MATRIX.md`](docs/engineering/FAILURE-MODE-MATRIX.md) — 症状到下一动作
8. [`docs/engineering/EARLY-BOOT-EVIDENCE-PLAN.md`](docs/engineering/EARLY-BOOT-EVIDENCE-PLAN.md) — 早期启动取证
9. [`docs/INDEX.md`](docs/INDEX.md) — 全量文档索引
10. [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) — 第三方代码与许可
认知索引（上下文压缩后仍可用）：[`aoci.txt`](aoci.txt) / [`aoci.code.txt`](aoci.code.txt)，由 `scripts/check-aoci-index.py` 校验 1050 条路径全部可解析。

## 许可

设备级代码采用 BSD-2-Clause-Patent。导入组件保留各自 SPDX 标记与原始许可证。
第三方来源见 [`CREDITS.md`](CREDITS.md)。

历史材料：[`v98-source.md`](v98-source.md)（早期方案源稿，已过时，仅作记录）。
