# unicorn iOS 27.0.1（24A446）

小米 12S Pro（**unicorn / 2206122SC / SM8475 / 12 GiB**）的 UniXNU 设备仓。
本仓库由 `zhouzhoublm/UniXNU-unicorn-1` 的设备树、驱动接线、构建脚本与
`zhouzhoublm/ios27-unicorn` 的 iOS 27 配置、lc13 清单和实测记录合并而成，
**当前只保留 iOS 27.0.1 / 24A446 这一条 OS 基线**。

> 这不是可直接刷入的系统。最新实测（2026-12-31 03:40）：`usblog45` 已让 `/pong/init`
> 执行原始 `/sbin/launchd.ios` 并进入 dyld，越过 `__libkernel_init`；但 PID 1 仍在
> `dyld4::prepare` 写 `libdyld.__TPRO_CONST,__dyld_apis` 时因共享缓存数据页的缺页/COW 失败而
> 以 SIGBUS 退出，未进入 SpringBoard。ADT 内存契约修复使 Pong RAM 从 1 bank / 288 MiB 提升到
> 3 banks / 4864 MiB，`memorystatus` 次生 panic 消失。`ios27-check` 已修复（run `52809082172`
> success）；24h runner/USB 捕获仍停用。主机只做 `fastboot boot`；内核以
> `pong_ufs_readwrite=1` 挂载 Data rw，可能有 APFS 写入。

## 当前状态（有证据的范围）

| 层 | 状态 | 证据边界 |
| --- | --- | --- |
| 机型/硬件 | ✅ 真机只读采集 | `getprop`、live FDT、`/proc/iomem`、`/proc/meminfo`、sysfs 分区 |
| iOS 27 配置 | ✅ 可离线校验 | iOS 27.0.1 / 24A446，iPhone17,1 / D93AP 输入，xnu `12377.121.6` |
| 板级 DTS | ✅ 当前 DTS 可复现 | `dtc 1.6.1` 与 `1.7.0` 编译当前 `dts/unicorn.dts` 均得 6554 B；SHA-256 `f05f191f0f522cb9c6c02be7032600f0391ab8f2c552e52d9a8f263f0bbcb1a6`（CI 与启动镜像使用）；更早 DTS 树的 6331 B / `c86af3ff…` 仍被 `scripts/wsl-kernel.py` 兼容接受 |
| 内核构建 | ✅ lc13 增量构建成功 | 开发树不在本仓库；`manifests/lc13.json` 仅保存 181 个变更文件指纹 |
| 真机启动 | ⚠ usblog45 到 dyld prepare；PID 1 SIGBUS | `usblog45`（kernel `a89e3284…` + ADT `f8f28fe6…` + `dyld_flags=0x200008`）越过 `__libkernel_init`，停在 dyld `prepare` 写 `libdyld.__TPRO_CONST,__dyld_apis`；未进入 SpringBoard。lc12/lc13 历史结果已被新 bring-up 取代 |
| 触摸 FocalTech FTS | ⛔ 未实现 | DTS 节点 `disabled`；现有代码是 Goodix，不可当成本机触摸 |
| GPU/显示用户态 | ⛔ 未在 iOS 27 到桌面 | A730 的 iPadOS 18 资料不能当作 iOS 27 验证结果 |
| 从零编译/CI | ✅ 原生内核 CI 通过 | run `52580366107`（`0d2511`、`macos-26`、`prelink=false`）步骤 16 编译成功；工件 `mach.development.pong` 20,523,552 字节，SHA-256 `f77f86871a82459f5515e287275cfadb85de9d891964ec3ef98d3276ec00bf5f`，`build_complete=true`、`returncode=0`；prelink/payload/userdata/真机仍不在这次 CI 范围内 |
| 本地 WSL 内核 | ✅ 2026-12-30 构建成功 | `wsl-kernel.py --build --jobs 4`，Linux 自定义工具链；`mach.development.pong` 19,164,344 字节，SHA-256 `57d0eba707cafa29505befa3907fc641deb199bfd26e5ee8cdcc8fab7905cebd`，`build_complete=true`、`returncode=0`；与云端 Xcode 产物不同，未上机 |
| UEFI + v4 启动镜像 | ✅ 固件/启动链 smoke 到内核 | 固定 `uefi-mondrian` 派生的 `unicornPkg` 构建出 3 MiB DEBUG FD；`fastboot boot` 一个原生内核 smoke v4 镜像后，用户观察到绿色内核面包屑；预链接镜像上机见下一行，详见 [UEFI 与启动镜像](docs/UEFI-UNICORN.md) |
| 云端预链接 + payload | ✅ run `52635050429` | `macos-15-intel`、`prelink=true`、`payload=true`；fileset prelinked kernel 93,290,496 B、SHA-256 `e8e3dd49…`，payload 96 MiB、SHA-256 `23b80315…`；prelink 报告 `loadable=false`，25 unresolved / 427 stubs |
| 预链接镜像上机 | ⚠ 256 字节 seed 修复后到控制台 panic，无 USB 日志 | 大字镜像 `ios27-prelinked-256-font.img` 101,265,408 B、SHA-256 `1ba01f8e…`；`k60_fontscale=2` 经用户确认字体明显变大；panic 位于 `OSMetaClass::postModLoad`，早于 USB logger 启动；未写分区 |
| 预链接镜像上机（后续） | ⚠ 已推进到 BSD root mount（NativeUfs metaclass 阻塞） | 2026-12-30：累计函数/数据 pairing 与诊断性二进制补丁把 stubs 从 427 降到 153、unresolved closure references 降到 7；依次越过 APFS、IOSurface、AMFI 后进入 BSD 初始化。`ios27-usblog14-256-font.img` 取得 USB 日志，但 NativeUfs 在 `original storage metaclass not registered` 失败，root mount 报 `Failed to mount root device @IOKitBSDInit.cpp:1001`。所有上机仅 `fastboot boot`，未写分区。详见 [progress.md](docs/progress.md) |
| USB 日志适配 | ✅ USB CDC-ACM 已枚举并取得日志 | 2026-12-30：`ios27-usblog14-256-font.img`（SHA-256 `9d7566a7…`）经 `fastboot boot` 后枚举为 `USB\VID_1209&PID_0001\0001`（COM4），`K60 USBLOG: st=4 cfg=1 dtr=1`；主机捕获 21,153 B 日志（本机 `work/device-logs/usblog-20261230-195311.log`，不入库）。关键修复：AMFI `No PMGR?` 跳过、`/chosen` security-mode 五元组、UFS ADT 属性与 `native-ufs=1`、诊断性 `pong_ufs_ready()` 绕过（非最终 UFS 修复）。详见 [USB 日志适配](docs/USB-LOG-12SPRO.md) |
| 根系统与 APFS 启动推进（2026-12-31 凌晨） | ✅ APFS 全挂载，`/pong/init` 与 `/sbin/launchd.ios` 已在真机执行，`usblog45` 到 dyld prepare；⚠ PID 1 仍因共享缓存数据页缺页/COW SIGBUS；CI 已修复 | 只读核对 + run 50541000318 Actions 日志确认 `userdata` 首块已是 SHNGROOT / 24A446 根镜像（日志 `OS_PROFILE=ios-27.0.1-24A446`、IPSW SHA-256 `9db5b0f6…`），OS/SystemOS 哈希一致（Data 为可写卷，已被早期启动修改）；提取 OS 窗口用 `fsapfsinfo` 确认 APFS volume ID `c3a4d926-…`（`Rave24A446.D93OS`）、`/pong/init` 与 `/pong/libpong-ui18.dylib` 均存在；因此没有重写 27.4 GB 根镜像。修复 NativeUfs 存储绑定与 `PongUfsBlock` vtable 的 7 个继承槽后越过 PAC panic；随后重绑 APFS 的 commpage getter、5 个导入与剩余 7 个 stub（lck_rw、gate、vnode_getfromfd、fifo、两个 propertyHasValue 重载），再重绑 IOStorageFamily 的 `IOService::Start_Invoke`/`Stop_Invoke`、AppleEffaceableStorage 的 `_SHA1Init`/`_SHA1Update`，以及 AMFI 的 trust cache runtime/query、memchr、csblob、developer-mode 和 csvnode flags、proc_getcdhash_with_length、proc_getexecutablevnode、csblob_register_profile 等 18 个导入。对 `usblog32` 的静态解析显示 APFS 4,676 个 fixup 已无槽指向 `_unixnu_fileset_unmapped`，IOStorageFamily、AppleEffaceableStorage 的未解析槽为 0，AMFI 未解析槽从 35 降到 17。另发现 XNU 在没有 `root-matching` 时默认只匹配 `Apple_HFS`；已在 payload ADT 的 `/chosen/root-matching` 加入 APFS OS 卷 `C3A4D926-411E-4365-9855-1B66A5CE0263` 的 `IOMedia` UUID 匹配（`scripts/patch-ios27-adt-rootmatch.py`，新 ADT SHA-256 `82c1f0f2…`）。`usblog32` 真机启动 2 次：panic 栈到达 `IOSecureBSDRoot`（它只在 `vfs_mountroot()` 成功后调用），证明 root mount 成功；随后在 `IOSecureBSDRoot → waitForMatchingService → OSMetaClass::applyToInstances` 的 `>maxDepth @OSMetaClass.cpp:1118` panic。`usblog32` 的自动复位 trampoline 又因 `k60_prime_restart` 在 panic 上下文取 `IORecursiveLock` 触发嵌套 panic。`usblog34` 已把 `applyToInstances` 的 maxDepth 固定为 64（`0xb295118`：`mov w26,#0x40`）、恢复原始 `kdp_machine_reboot_type`、改回 `debug=0x14e` 保留 panic 屏，并在真机通过 `IOSecureBSDRoot`；随后在 `bsd_init` 的 `devfs_kernel_mount` → APFS lookup 触发 `Gate used is invalid @locks.c:2409`：原始 APFS GOT `0x83d60e0` 指向参考函数 `0xabdd624`（从 x1 取 gate 的两参数 `lck_rw_gate_close`），但预链接误配到单参数 `_gate_close` `0xab95068`。`usblog35` 已改绑到 `_lck_rw_gate_close` `0xab95008`（kernel `5886be87…`、payload `980f6edb…`、boot image `f0bc4251…`），并于 00:58 取得 30,333 字节 USB 日志：OS APFS 挂载成功（`Got boot device = …/Rave24A446.D93OS@1`、`BSD root: disk3s1`）、SystemOS 挂载成功（`PONG DEVELOPMENT: APFS SystemOS union PASS`）、Data 以 rw 挂载到 `/private/var`；随后 `Pong init: loading helper /pong/init`，被真实 AMFI kext 以 `adhoc signed` / `unsuitable CT policy 0` 拒绝，最终在 OSEntitlements 清理 panic。`usblog37`–`usblog43` 已连续上机：`usblog37` 验证 panic-safe 复位；`usblog38`–`usblog40` 依次绕过 AMFI cred-label/launch-constraints hook 与 `process_signature` 的 init SIGKILL 分支后，`/pong/init` 真正执行；`usblog41`–`usblog42` 绑定 Sandbox 的 5 个未解析导入后 helper 已 `exec original /sbin/launchd.ios`，dyld 开始缺页映射；`usblog43` 补齐 AMFI `csfg_get_csblob`，首次抓取 69,387 B，读取结束时 launchd.ios 仍在处理重复页异常，随后设备自动复位；`usblog43b` 长窗口（259,989 B）抓到最终 SIGBUS。`usblog37`–`usblog45` 每次 panic 均经 flush+SMC 自动回 fastboot；`usblog43b` 确认 launchd.ios 在 dyld 映射共享缓存后因 `.75.dylddata` AUTH_DATA+CONST_DATA 页的读缺页失败而 SIGBUS（namespace 2 subcode 0xa）；`usblog44` 用新 ADT 内存契约把 Pong RAM 从 1 bank/288 MiB 提升到 3 banks/4864 MiB，memorystatus panic 消失，但仍在该页 SIGBUS；`usblog45` 加 `dyld_flags=0x200008` 越过该页，当前停在 dyld `prepare` 写 `libdyld.__TPRO_CONST,__dyld_apis`（0x1fd678030）的第二次同页写 SIGBUS；`usblog46` 清除 `no_copy_on_read` 反而退回第一处失败（负结果）。**launchd/SpringBoard 尚未完整启动。**24h runner/USB 捕获已按要求停止；后续手动单次 `fastboot boot` 并限时读 COM4。非 bypass + ADT root-matching 候选为 `usblog33`（boot image SHA-256 `ae215fee…`），尚未入队；`usblog21–31` 因新增绑定误用 native `0x7…` 地址（不是预链接最终地址）或方案问题均已作废，不得再上机。其他 kext 仍有 118 个未解析槽（静态计数）。主机只做 `fastboot boot`；本轮内核以 `pong_ufs_readwrite=1` 挂载 Data rw，可能有 APFS 写入。详见 [progress.md](docs/progress.md) |

| Pong RAM / ADT 内存契约 | ✅ 288 MiB → 4864 MiB（3 banks） | `usblog26-rootmatch.adt` 缺 `darwinboot-memory-ranges`/`pong-allocatable-ram`，UEFI shim 的 `ClaimPongRam` 未接管额外 bank；`scripts/patch-ios27-adt-memory.py` 补齐（14 个候选 allocatable bank，合计 11,513 MiB，保留原 root-matching/安全属性）后，`usblog44/45` 实测 `Pong RAM: 3 owned banks, 4864 MiB managed`、`vm_page_bootstrap: 1202427 free pages`（原 49,993）。未重写根镜像；实际只接管 3 banks 而非全 12 GiB，原因待查 |

最新交接与下一步见 [开发交接](docs/progress.md)。从 iPadOS 18 切到 iOS 27 的完整
过程记录保留在 [历史进度](docs/progress-iphone-ios27.md)（截至 2026-12-22）；更晚的
lc11–lc13 结果以 [progress.md](docs/progress.md) 为准。

## 唯一基线

| 项 | 值 |
| --- | --- |
| OS profile | `os-profiles/ios-27.0.1-24A446/profile.toml` |
| 系统/构建 | iOS 27.0.1 / `24A446` |
| Apple 输入身份 | `iPhone17,1` / D93AP / chip `33088` / board `12`（**目标硬件仍是小米 12S Pro**） |
| XNU | Darwin `25.5.0` / `xnu-12377.121.6` @ `ac9718fb1af618d5ce8678d0dc6e8a58f252216f` |
| 设备 | `unicorn` / SM8475 / `unicorn_ios27_defconfig` |
| XNU 补丁系列 | `patches/xnu-ipados27/series` → `0001-pong-darwin25-12377.patch` |
| lc13 诊断补丁 | `patches/lc13-hostname-trace.patch`（可选，不在自动系列里） |
| 固件来源 | `iPhone17,1_27.0.1_24A446_Restore.ipsw`，不提交到仓库 |

`PongPlatform24`、`XNU_PONG_*`、`pong_*` 启动参数和部分 `*18` 用户态 ABI 符号是为
兼容共享 SM8475 代码保留的名字，**不是第二条基线**。合并时已把构建链中显式的
`ipados18` 脚本/路径改名为 `ios27`（`refer/ios27`、`build-xnu-ios27.sh`、
`prepare-ios27-storage.py`、`decompress-ios27-kernelcache.py` 等）；残留的旧 GPU
适配补丁与 `*18` 运行时源码不参与 kernel-macos 构建，不能当作 iOS 27 已验证代码。

## 快速开始

要求 Python ≥ 3.11；编译 DTB 还需 `device-tree-compiler`。

```bash
python3 scripts/check.py          # 离线校验 profile、feeds、补丁、lc13 清单
python3 scripts/sources.py        # 只显示 pinned 源码来源，不下载
bash scripts/prepare.sh           # 需要 dtc；在 out/ 生成 hardware.dtb 和配置快照
```

`scripts/check.py --ipsw --root <含 inputs/ 的目录>` 才会校验本地 IPSW；不会自动下载。
源码/固件准备步骤见 [从零准备基线](docs/reproduce.md)。

### 在已有 WSL 工作区继续编译

这次合并保留了上一阶段的 WSL 入口：

```bash
export WORK="$HOME/12s-ios"       # 已有工程根目录
python3 scripts/wsl-kernel.py     # 只预检，不编译
python3 scripts/wsl-kernel.py --build --jobs 4
```

详见 [WSL 内核构建](docs/wsl.md)。它依赖已有的设备工程、适配后的 XNU、交叉工具链、
SDK 和已解析 `.config`；**仅克隆本仓库不能从零编译完整内核**。
`manifests/lc13.json` 记录的本地变更没有以完整源码形式发布，不能从指纹反推出补丁。
本机已按 [progress.md](docs/progress.md) 的 WSL 记录从固定工具链源码构建
`/opt/unixnu-linux`，并成功执行 `python3 scripts/wsl-kernel.py --build --jobs 4`；
本地 Linux clang 产物与云端 macOS/Xcode 产物**不是同一个二进制**（摘要见
[progress.md](docs/progress.md)）。

### GitHub Actions（macOS）

`.github/workflows/kernel-macos.yml` 只接受手动触发，固定 OS 为 `ios-27.0.1-24A446`：
递归检出公开 SM8475 驱动镜像和固定版本的 UniXNU/XnuPrelink，安装唯一 iOS 27 profile，
组装构建树、编译硬件 DTB，并以 arm64e 编 Pong 原生内核。默认 `prelink=false`；
`prelink=true` 才会额外构建 PONG RELEASE fileset reference 并运行固定 XnuPrelink；
`payload=true` 会构建 payload（隐含 prelink）。payload 使用公开的合成 bring-up seed，
不读取真实设备 seed secret。上传 `kernel/`、`device-tree/` 与日志；不操作手机。
离线检查 `ios27-check` 已在 GitHub 成功；`kernel-macos` 已实际跑过子模块/bootstrap/
tree/DTB、XNU 补丁应用、DriverKit/TrustCache 头文件恢复、ArmDTPlatform/ArmCpu
编译与 IOStorageFamily-323 头文件准备。已修复旧补丁目录引用、匿名 API 限流
（现在只向构建步骤传 `github.token`）、323 头文件准备，以及 NativeUfs 绑定所需的
iPhone17,1 **24A446** kernelcache 预热（workflow 从 board URL 只取 KernelCache 成员
并解压到 `apple/ios27-24A446/`）。24A446 kernelcache 的符号表为空，Storage 绑定现由
chained-fixup 解码的 IOStorageFamily vtable 推导（用真实 `reference.o` 的纯虚槽指纹
验证唯一候选）。这些是互补的头文件/内核缓存版本，不是第二条 OS 基线。
**云端原生内核编译与预链接/payload 均已通过**（原生 run `52580366107`；预链接/payload
run `52635050429`，详见 [progress.md](docs/progress.md)）。workflow 还支持
`payload`、`reference_lto` 与 Intel runner 选项。fileset prelinked kernel 的
`PONG RELEASE` reference 和 24A446 fileset 配对已成功，但产物仍是
`loadable=false` 的 bring-up candidate。该 run 的旧 payload 仍含 64 字节
`random-seed`，已由本地的 256 字节 seed 补丁重建；新镜像能显示大字 panic，但在
`OSMetaClass::postModLoad` 处失败，仍未取得 USB 日志或到达 launchd。不要把“云端构建
成功”写成“系统可启动”。

2026-12-30 后续：用诊断性二进制补丁与函数级 pairing 越过该 panic 并推进到 AMFI 阶段
（全镜像 stubs 427→249）；当前正在验证 AMFI 策略/K60 USBLOG halt 补丁，仍未取得 USB
日志，详见 [USB 日志适配](docs/USB-LOG-12SPRO.md)。
`.github/workflows/ios27-check.yml` 是可在 Ubuntu 24.04 上运行的离线配置/DTB 检查。

## 目录与合并来源

| 路径 | 内容 / 来源 |
| --- | --- |
| `board.toml` | 设备仓主体配置，已改为 iOS 27（OS、IPSW、defconfig、payload、实测 userdata 几何） |
| `os-profiles/ios-27.0.1-24A446/` | 唯一 OS profile，含 `configs/ipados.config` 与标准系列目录 |
| `feeds.toml` | iOS 27 的 XNU/libplatform/libdispatch/AvailabilityVersions/IOStorageFamily 固定 pin |
| `configs/unicorn_ios27*_defconfig` | 来自 `ios27-unicorn`；本地配置与仅用于编译验证的 CI 配置 |
| `dts/unicorn.dts`、`dts/sm8475.dtsi` | 板级 DTS 与 SM8475 种子（seed 中同一份） |
| `manifests/` | `resources.json` 与 lc13 工作树指纹（来自 `ios27-unicorn`） |
| `patches/xnu-ipados27/` | 合并后的 12377 XNU 设备补丁系列 |
| `kits/PongPlatform24/` | SM8475 硬件聚合构建入口（保留社区组件名） |
| `scripts/check.py`、`sources.py`、`prepare.sh`、`wsl-kernel.py` | 原 `ios27-unicorn` 的 iOS 27 工具，已适配新目录 |
| `firmware/uefi-unicorn/` | 固定在 `lwhhz/uefi-mondrian` 上的 unicorn UEFI 平台 overlay；完整设备树不提交 |
| `scripts/build-unicorn-firmware.sh`、`stage-unicorn-uefi.sh`、`pack-ios27-bootimg.sh` | UEFI 固件、固定基础源码与 Android boot v4 镜像构建入口 |
| `docs/progress.md` | **最新**交接（iOS 27 bring-up 与 lc12/lc13 基线） |
| `docs/UEFI-UNICORN.md` | unicorn UEFI、v4 启动镜像与已做的真机 smoke 证据 |
| `docs/USB-LOG-12SPRO.md` | K60 参考 USB 日志审计与 12S Pro 适配记录 |
| `docs/progress-iphone-ios27.md` | 历史详细记录，保留作证据链 |
| `migration/format2/soc-seed/` | 固定的 SM8475 SoC 种子 |
| `userland/`、`kits/*/build-support/` | 继承的硬件/用户态运行时实现；部分 `*18` 运行时符号和旧 GPU 补丁仍在，但未被 kernel-macos 选中，也不是 iOS 27 全部完成的证明 |

已经从当前树移除：iPadOS 16/18 profile、iPadOS 18 的 defconfig、旧
`patches/xnu-ipados18` 与 `patches/xnu` 迁移补丁、`migration/ipados18` 旧日志和
双基线 workflow；原指向错误仓库的 `.gitmodules` URL 已替换为固定公开镜像。

## 构建缺口（必须诚实说明）

合并整理的是源码、配置和记录，不是把全部本地工作树变成可分发的干净构建：

1. **Pong 硬件源码**：`.gitmodules` 已恢复 10 个公开来源并固定提交
   （`zhouzhoublm/pong-ufs` 与 `andyli386` 的镜像）；`NativeRamBlock`（defconfig 关闭、
   原生路径不调用）和 `PongBootCapture`（当前脚本未引用）没有可用镜像，未声明为子模块。
   清单与限制见 [drivers/README.md](drivers/README.md)。
2. **交叉工具链与 SDK**：原工作区使用 `/opt/unixnu-linux` 和 macOS 26 / Xcode 的 SDK；
   普通 Linux clang 不能视为等价替换。
3. **系统卷与镜像**：OS/SystemOS 从 Apple IPSW 解出，Data 卷由本地卷布局生成；不提交
   IPSW、解密镜像、userdata 或启动镜像。
4. **动态缺口**：FocalTech FTS 触摸驱动尚未实现；GPU/显示、Wi-Fi、音频、USB 的
   iOS 27 状态没有达到桌面级证明。`porting.toml` 只记录当前可核实状态。

## 真机与数据安全

- 2026-12-30 只读核对发现：`userdata`（`sda36`，4K LBA `3013120..60945402`）首 4 KiB
  已是 SHNGROOT，OS/SystemOS 窗口哈希与 24A446 重建根镜像一致；Data 是可写卷，哈希已因
  早期启动而变化。`iosroot` 仍是独立的约 3 GiB 空分区（`sda64`，4K LBA
  `60945403..61731834`）。**仍不要在未备份、未核对几何和未获明确指令时写入。**
- 上机默认只做 `fastboot boot` 临时 RAM 启动。禁止 `fastboot flash persist`、
  `flash all` 和未核验的 userdata/iosroot/boot 写入。
- 任何分区写入前须备份、核对几何、记录摘要，并由你明确决定；仓库中的实测值不是写入授权。
- 不提交 IPSW、厂商固件、密钥、`.github-token`、`UNIXNU_UNIQUE_CHIP_ID`、原始日志或生成镜像。

## 参考与许可

硬件事实见 [docs/HARDWARE-FACTS.md](docs/HARDWARE-FACTS.md)；面板原始资料见
`docs/PANEL-L2S-DCS.txt`；在用户仓库之外参考过 `lwhhz/UniXNU-mondrian`、
`Chengdong-Yu` 的 SM8475 种子和工作区中的公开 UniXNU 框架。Apple 系统素材及其
开源组件遵循各自许可；设备仓代码见 `LICENSE` 与 `THIRD_PARTY_NOTICES.md`。
