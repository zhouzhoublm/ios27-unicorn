# 12S Pro（unicorn）USB 内核日志：K60 参考审计与适配

更新：2026-12-30。状态：**USB CDC-ACM 已成功枚举并取得内核日志**（`ios27-usblog14-256-font.img`，COM4，21,153 B）；当前下一阻塞是 NativeUfs 的 `IOBlockStorageDevice` metaclass 运行时检查，root mount 仍失败。最终结果见 4.4–4.6 节与第 5 节。

## 1. 结论

参考仓库 [`lwhhz/UniXNU-mondrian`](https://github.com/lwhhz/UniXNU-mondrian/tree/d45255cb7d1531e26263ef132f99fe7ec3337aa6) 的 K60 最终方案不是 USB Ethernet/UDP，而是 **XNU 内核态 DWC3 设备端 + USB 2.0 CDC-ACM**，通过一个独立内核线程把控制台字节送到主机 USB 串口。相关 `k60_usblog` 代码已在 12S Pro 设备仓中运行到 `bsd_init` 之前。

12S Pro 与 K60 的 USB 控制器资源一致，本次审计没有发现需要改写的控制器或 PHY 基址：

| 资源 | 12S Pro live DTB / driver | K60 参考 |
| --- | --- | --- |
| `ssusb` / DWC3 core | `ssusb@a600000`、`dwc3@a600000`，driver `DWC3_PA=0x0a600000` | 同址 |
| USB2 PHY | `hsphy@88e3000`，driver `EUSB2_PA=0x088e3000` | 同址 |
| USB3 PHY | `ssphy@88e8000`（首版不使用，DT 中 disabled） | 同址 |
| QSCRATCH（VBUS override） | DWC3 core + `0xf8800` → `0x0a6f8800` | 同址 |
| apps_smmu / USB stream | `apps-smmu@15000000`，`iommus=<0x5b 0 0>`，USB SID 0 | 参考 driver 同样按 SID 0 做 bypass |
| GCC USB3 GDSC/clock | driver 使用 SM8475 `gcc-sm8450.c` 偏移（`0x49004` 等） | K60 参考以同一族 SM8475 偏移移植 |

live DT 是只读的 `evidence/unicorn-readonly/live-fdt.dtb`（不入库）；本页只记录核对过的公共寄存器事实。

## 2. K60 参考实现的结构

最终实现以 XnuPrelink 的 `bsd/dev/k60_usblog.c` 为入口，启动参数 `k60_usblog=2` 打开完整的 CDC-ACM worker；`k60_usblog=1` 只做只读探测，`0` 完全 inert。关键参考文件（均固定到 commit `d45255cb7d1531e26263ef132f99fe7ec3337aa6`）：

| 用途 | 参考文件 |
| --- | --- |
| 驱动首次引入：DWC3 EP0、CDC 描述符、日志与 worker | [`patches/xnu-12377/0547-k60-usblog-ep0-27.patch`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/patches/xnu-12377/0547-k60-usblog-ep0-27.patch) |
| 自动回到 fastboot | [`patches/xnu-12377/0549-k60-usblog-reset-27.patch`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/patches/xnu-12377/0549-k60-usblog-reset-27.patch) |
| DMA cache、halt 超时与 `CSFTRST` 兜底 | [`patches/xnu-12377/0589-k60-usblog-coherency-and-halt.patch`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/patches/xnu-12377/0589-k60-usblog-coherency-and-halt.patch) |
| AMFI 二次注册 keep-first | [`patches/xnu-12377/0576-k60-amfi-keep-first.patch`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/patches/xnu-12377/0576-k60-amfi-keep-first.patch) |
| 主机读取脚本 | [`scripts/capture-k60-usblog.ps1`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/scripts/capture-k60-usblog.ps1)、[`scripts/k60-capture-state.ps1`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/scripts/k60-capture-state.ps1) |
| K60 boot args 与 profile | [`board.toml`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/board.toml)、[`profiles/os/ios-27.0.1-24A446/profile.toml`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/profiles/os/ios-27.0.1-24A446/profile.toml) |
| 调研与硬件记录 | [`docs/reference/USB-LOG-CHANNEL.md`](https://github.com/lwhhz/UniXNU-mondrian/blob/d45255cb7d1531e26263ef132f99fe7ec3337aa6/docs/reference/USB-LOG-CHANNEL.md)、[`docs/research/usb/`](https://github.com/lwhhz/UniXNU-mondrian/tree/d45255cb7d1531e26263ef132f99fe7ec3337aa6/docs/research/usb) |

注意：`docs/reference/USB-LOG-CHANNEL.md` 是 2026-11-02 的早期调研，最初推荐 CDC-ECM + UDP；该文档自身已注明被同 SoC 的 pong CDC-ACM 实测取代。K60 最终落地的是 CDC-ACM 补丁系列，不是 ECM。

### 2.1 数据通路

```text
kernel printf / panic console
    -> ramoops console mirror (Pong 的 pong_ramoops_*)
    -> ud_worker 线程读取增量快照
    -> DWC3 USB2 bulk IN (EP 0x81)
    -> CDC-ACM (comm interrupt IN 0x82, data bulk 0x81/0x01)
    -> 主机 usbser.sys COM 口
    -> scripts/capture-usblog.ps1 落盘
```

`ud_worker` 只在 `k60_usblog_start()` 中创建；该函数从 `bsd_autoconf()` 调用，位于 `PE_lockdown_iokit()` 和早期 kext 初始化之后。因此在 `bsd_init` 之前发生的 panic 即使不涉及 USB 驱动，也会使 USB CDC 永远无法枚举——这正是 2026-12-30 现场看到“屏幕一直在 panic、USB 始终 0 字节”的直接原因。

### 2.2 主机读取

参考 K60 脚本与本设备仓 [`scripts/capture-usblog.ps1`](../scripts/capture-usblog.ps1) 的关键行为相同：

- 在 `HKLM:\HARDWARE\DEVICEMAP\SERIALCOMM` 中查找名称匹配 `*USBSER*` 的端口；
- 以 115200 8N1 打开，`DTR=1`、`RTS=0`；
- 持续 `ReadExisting()` 写入日志文件，记录字节数；
- 端口出现但打不开时报告错误，零字节时不冒充成功。

参考脚本额外提供 ready/stop 文件、事件 JSONL、panic marker 和 verdict 元数据；这些是主机侧观测增强，不改变 USB 协议。当前设备仓脚本使用相同的 CDC-ACM 端口发现规则，后续可在确认设备枚举后按需并入参考脚本的状态机。

## 3. 12S Pro 已有的移植基础

`bsd/dev/k60_usblog.c` 已经有针对本机/xnu-12377 的适配：

- 运行到 VM/IOKit 后使用 `native_pong_io_map()`；早期 arm_init 探测仍用 `ml_io_map()`，避免 `io_map()` 映射 apps_smmu 后的同步外部中止（ESR `0x96000010`）；
- 不再轮询 apps_smmu 寄存器等待 UFS stream 0xe0；改用 NativeUfs 的 `pong_ufs_ready()`，然后才做 USB stream 0 bypass，避免与 NativeUfs 的 SMMU 写入竞态；
- DMA 区在控制器取得所有权前 `flush_dcache64`；读取 event ring 前 `ud_sync()` 做 cache clean/invalidate；
- USB 描述符 class/subclass 为 `02/02`，Windows inbox `usbser.sys` 可匹配；
- payload 固定使用 256 字节 `/chosen/random-seed`（xnu-12377 要求 4×SEED_SIZE）；SMMU 映射、重启原因和调试相关代码保留 12S Pro 自己的版本。

这些改动已在本地构建并上机到 kext 初始化阶段；本次未改写 K60 的寄存器基址，因为 12S Pro live DT 的核对结果与 K60 一致。

## 4. 本次新增的源码修复

### 4.1 AMFI `/chosen/amfi-only-platform-code`

12S Pro 在加载真实 `com.apple.driver.AppleMobileFileIntegrity` (AMFI) 时首先 panic：

```text
AMFI: no amfi-only-platform-code device tree node found @AppleMobileFileIntegrity.cpp:5500
```

K60 的 iOS 27 profile 在 `/chosen` 中提供：

```toml
"amfi-only-platform-code" = 1
```

本设备仓的 schema v2 payload 生成器按 `arch profile → soc.toml → OS profile → device board.toml` 深度合并。为避免云端 bootstrap 的 profile 复制冲突，本仓把该设备级属性放在 [`board.toml`](../board.toml) 顶层：

```toml
[adt.chosen.u32]
amfi-only-platform-code = 1
```

已用实际生成的 `kernel.macho.adt` 核实该键存在且为 u32 值 1；`debug-enabled`、`mix-n-match-prevention-status` 等 profile 字段仍然保留。

### 4.2 AMFI keep-first：`0002-k60-amfi-keep-first.patch`

修复上面的节点检查后，紧接着出现的真实 panic 是：

```text
panic(cpu 0 caller ...): AppleMobileFileIntegrity interface already set @amfi.c:21
```

原因是 boot args 中的 `amfi_get_out_of_my_way=1` 先注册了内核 miniamfi stand-in，真实 AMFI kext 后到再次调用 `amfi_interface_register()`。本仓引入 K60 的 keep-first 处理：本次打印一条诊断并保留第一份接口表，不再 panic。文件：[`patches/xnu-ipados27/0002-k60-amfi-keep-first.patch`](../patches/xnu-ipados27/0002-k60-amfi-keep-first.patch)。

### 4.3 USBLOG 启动前 halt：`0003-k60-usblog-prelaunch-halt.patch`

对照 K60 最终 `0547 + 0589` 与 12S Pro 本地 driver，后者已具备全部 12S Pro-specific 映射、SMMU、cache 和 class 02/02 修复，但缺少 `0589` 的启动前 halt/halt 兜底：

- 新增 `GUSB3PIPECTL` (0xc2c0) / `GUSB3PIPECTL_SUSPHY` 与 `DCTL_KEEP_CONNECT`；
- 在首个 SMMU DMA 写之前清除 HS/SS PHY suspend、mask device events、清 `RUN_STOP` 与 `KEEP_CONNECT`；
- 等待 `DEVCTRLHLT` 期间持续 drain `GEVNTCOUNT`；
- halt 超时时记录 DSTS/DCTL/DALEPENA/GEVNT，清 `DALEPENA`，发起有界 `DCTL.CSFTRST` 并再次 drain；仍不成功则让 worker 安全退出，而不是把控制器留给后续流程。

文件：[`patches/xnu-ipados27/0003-k60-usblog-prelaunch-halt.patch`](../patches/xnu-ipados27/0003-k60-usblog-prelaunch-halt.patch)。

### 4.4 AMFI BPR：`AMFI: No PMGR?` 与 `/chosen` 安全模式

越过 APFS/IOSurface/vfs_fsadd 后，真实 AMFI 在 `ConfigurationSettings.cpp:392` panic：

```text
panic(cpu 0 caller 0xfffffff00922add0): "AMFI: No PMGR?" @ConfigurationSettings.cpp:392
```

AMFI 首先尝试 `/arm-io/soc-misc` / `AppleSoCMisc`，失败后回退到
`IOService::waitForMatchingService("ApplePMGRNub", 30s)`；本板两种硬件服务都不存在，
`safeMetaCast` 得 0 后走到该 panic。本仓增加
[`scripts/patch-amfi-pmgr.py`](../scripts/patch-amfi-pmgr.py)：定位 AMFI kext 的
`__TEXT_EXEC`，把 `/arm-io/soc-misc` 查找失败后的 `cbz x0, 0x920978c`（实测
`__TEXT_EXEC` RVA `0x7e58`，文件偏移 `0x2205678`，字节 `a00800b4`）改为直接跳到
BPR latch 之后的常规 continuation（替换字节 `600d00b4`）。这会同时省掉 30 秒
ApplePMGRNub 等待并避免 `No PMGR?` panic，属于非 Apple 平台的 bring-up 补丁，不是
PMGR 实现。

同时按 K60 iOS 27 profile 给 `/chosen` u32 补齐：
`security-mode-change-enable = 1`、`certificate-security-mode = 1`、
`effective-security-mode-sep = 1`、`certificate-production-status = 0`、
`effective-production-status-ap = 0`。K60 记录表明缺少
`security-mode-change-enable` 会在 `ConfigurationSettings.cpp:152` 直接 panic。

### 4.5 NativeUfs ADT 属性与 `native-ufs=1`

`bsd/dev/k60_usblog.c` 的 worker 在 `st=2` 处等待 `pong_ufs_ready()`；该标志由 NativeUfs
在 `hostBringUp()` 到达 READ CAPACITY 后置位。NativeUfs（`zhouzhoublm/pong-ufs`
pin `4508d3e2`）在首个 MMIO 前硬校验 `/arm-io/ufshc` 的九个属性：
`pong,ufs-hc-base/size`、`pong,gcc-ufs-page`、`pong,smmu-base/size`、
`pong,smmu-stream-id`、`pong,ufs-spi`、`pong,smmu-context-banks`、
`pong,smmu-match-groups`。本仓补齐 [`dts/unicorn.dts`](../dts/unicorn.dts)（host
`0x1d84000/0x3000`、GCC `0x187000`、SMMU `0x15000000/0x100000`、stream `0xe0`、
SPI 265、context banks 78、match groups 120），并在 kernel_args 中显式加入
`native-ufs=1`。

schema v2 的通用 `hardware_properties()` 只复制标准属性白名单，会丢弃 `pong,*`。本仓新增
[`patches/unixnu-core/ios27-adt-pong-properties.patch`](../patches/unixnu-core/ios27-adt-pong-properties.patch)
让 1-cell 值按 LE32、2-cell 值按 LE64 进入 ADT；workflow 的 payload 步骤也应用该补丁。
实测 `usblog13` 的 ADT 中九个属性各出现 1 次，UFS 日志从“找不到属性”推进到：

```text
PONG_UFS: matched SM8475, validate firmware clocks
PONG_UFS: clocks active, read host state
PONG_UFS READ ONLY ... powered=1 buses=1 sid=e0
PONG_UFS TRANSPORT: original storage metaclass not registered
```

即 NativeUfs 已 start 且时钟/主机读取正常，但 `pong_ufs_transport_start()` 在
`IOBlockStorageDevice` metaclass 检查处失败，未置位 `pong_ufs_ready()`，也没有发布
IOMedia；BSD 随后等待 root IOMedia 并 panic。

### 4.6 诊断性 `pong_ufs_ready()` 绕过与 USB CDC 成功

为了在 NativeUfs 修复前先打通日志通道，[`scripts/patch-pong-ufs-ready.py`](../scripts/patch-pong-ufs-ready.py)
（**DIAGNOSTIC ONLY**）对预链接内核做了一次仅诊断用的单函数补丁：
`_pong_ufs_ready`（当前预链接 VA `0xfffffff00b459f00`，文件偏移 `0x4455f00`；脚本按
`bti c; adrp x8; add x8,x8,#imm; ldapr w8,[x8]; cmp w8,#0; cset w0,ne; ret` 唯一模式
定位）原为上述指令序列，在 `bti c` 后改为 `mov w0,#1; ret`（`20 00 80 52 c0 03 5f d6`）。
这使 `ud_worker` 跳过 UFS 等待门继续 SMMU stream 0 bypass 与 DWC3 初始化；它不是最终
UFS 修复，不能用于验证 UFS root mount。

诊断镜像 `ios27-usblog14-256-font.img`（101,265,408 B，SHA-256
`9d7566a77200df540947395bbda4e878c9da948d66efc0a61002f82028a4bbd3`；payload
`37c6647d…`；内嵌内核 `4ac37d2c…`）经 `fastboot boot` 上机后：

- Windows 枚举到 `USB\VID_1209&PID_0001\0001`（`USB 串行设备`，**COM4**），
  `scripts/capture-usblog.ps1` 以 DTR=1 打开 COM4；
- 设备日志出现 `K60 USBLOG: running (DSTS 0x00020001 after 0 ms), DMA at 0x905ced000`、
  `K60 USBLOG: configured (1)`、`K60 USBLOG: st=4 ev=286 cfg=1 dtr=1 fl=0`；
- 主机收到完整内核日志 **21,153 字节**，保存在本机
  `C:\ios27\work\device-logs\usblog-20261230-195311.log`（原始日志不入库），包含从
  内核启动、`PONG RAMOOPS`、USB 枚举过程、NativeUfs 诊断行到 root mount panic 的全过程；
- 随后仍出现 `panic: Failed to mount root device @IOKitBSDInit.cpp:1001`，原因是
  NativeUfs transport 未发布 IOMedia。下一阶段应修复 `IOBlockStorageDevice` metaclass
  / IOStorageFamily 启动顺序（或让 `pong_ufs_transport_start` 等待注册），然后重新验证 root mount。

## 5. 已做验证与上机结果

- `scripts/patch-armcpu-validate.py`、`scripts/patch-amfi-pmgr.py` 与
  `patches/unixnu-core/ios27-adt-pong-properties.patch` 均已在干净输入上验证
  （唯一签名检查、临时干净副本 `git apply --check` + `--reverse --check`）；
- `usblog13`（未加 `pong_ufs_ready` 绕过）的日志证明 ADT 属性、AMFI PMGR 跳过和
  `/chosen` 安全模式修复有效：NativeUfs 已通过九个属性、GCC 时钟和主机读取校验，
  AMFI 也越过了 `No PMGR?` 和 security-mode 检查；同时暴露出 NativeUfs 的
  `original storage metaclass not registered` 阻塞；
- 最终诊断镜像 `ios27-usblog14-256-font.img` 成功枚举 USB CDC-ACM（COM4）并取得
  21,153 字节完整内核日志，达到“主机收到 USB 内核日志”的阶段目标；
- 所有真机操作仅为 `fastboot boot`，未执行 `flash`/`erase`，未写入任何分区；
- 原始 USB 日志、生成 ADT、payload、内核、boot 镜像与配对 map 只保留在本机，不提交到仓库。

当前下一阻塞是 NativeUfs 的 `IOBlockStorageDevice` metaclass / IOStorageFamily 启动
顺序；在修复并让 `pong_ufs_ready()` 自然为真之前，`usblog14` 的 `pong_ufs_ready()`
恒真补丁只是诊断手段，不能当作 UFS/root mount 已解决。

## 6. 安全边界

- 所有真机测试只执行 `fastboot boot`（RAM 引导）；不 `flash`、不 `erase`、不写任何分区。
- 完整 live DTB、UEFI FD、payload、v4 镜像、生成 ADT 和原始 USB 日志不提交到仓库。
- public 构建使用合成 bring-up seed；真实 `UNIXNU_UNIQUE_CHIP_ID` 不进入公开 artifacts 或文档。
- 参考仓库只作代码和寄存器事实来源，不把 K60 的 DTB/ACPI/音量键 GPIO 当作 unicorn 的已验证事实。
