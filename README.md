# UniXNU iOS 27.0.1 (24A446) for 小米 12S Pro（unicorn / SM8475）

本仓库记录把 **iOS 27.0.1 (24A446) 的 xnu-12377.121.6** 移植到小米 12S Pro（代号 unicorn，SoC SM8475）上的进展、修复与可复现材料。当前状态：**内核已能挂载 OS / SystemOS / Data 三个 APFS 卷并成功 exec `/sbin/launchd.ios`，卡在用户态 dyld 的共享缓存映射**（详见「当前状态」）。

> 目标内核：xnu-12377.121.6，Darwin 25.5.0，iOS 27.0.1 (24A446)。硬件：小米 12S Pro，`cpus=1`，内核为 `DEVELOPMENT_ARM64_PONG` 形态，经 `fastboot boot` 引导（不刷写分区）。

## 当前状态（2026-12-25 夜）

- 内核 `boot-ios27.img` = **tc1e** 镜像：可挂载 APFS 三卷（OS / SystemOS / Data，`/private/var` 可写），
  AMFI 校验被绕过，Pong init helper 运行，并 **exec 原始 24A446 的 `/sbin/launchd.ios` 成功**。
- 最后一个 panic：
  ```
  dyld[1]: result from check_np(): -1, errno 12
  dyld[1]: dyld cache '(null)' not loaded: syscall to map cache into shared region failed
  dyld[1]: Library not loaded: /usr/lib/libSystem.B.dylib
  panic: initproc failed to start ... (no such file, no dyld cache)
  ```
- 已核实：SystemOS 卷 `/System/Library/Caches/com.apple.dyld/` 内共享缓存完整（`dyld_shared_cache_arm64e` 主文件 + `.01..77` 子缓存 + atlas/symbols，共 80 个文件）；OS 卷有 `usr/lib/dyld`、`sbin/launchd.ios`、`private/preboot` 挂载点；内核构造的 `DYLD_SHARED_CACHE_DIR=/private/preboot/System/Library/Caches/com.apple.dyld/` 环境正确。
  内核探针 `shared cache path probe error=2` 只是因为探针名写死为 `dyld_shared_cache_arm64`（无 e），不是缓存缺失。
- **下一步**：定位 dyld `syscall to map cache into shared region failed` 的根因（dyld 有完整符号，可反汇编；或重建内核在共享区映射 syscall 加 errno 打印）。

## 已完成的关键修复（按阶段）

### 1. 预链接器（XnuPrelink）
- 全量 iPhone17 fixture（2469 函数 / 243 data）：stub 885 → 19；补 20 条 `vnodeop_desc` data 条目；未解析闭包引用降至 1。
- **把 `com.apple.iokit.IOStorageFamily` 加入保留 personality 的 roots**：预链接器默认会丢掉非 roots 的 kext personality，丢了它导致 `IOBlockStorageDriver` / `IOGUIDPartitionScheme` / `IOMediaBSDClient` 不在 IOCatalogue 里，`PongUfsBlock` 永远匹配不上驱动、APFS 挂不上根。
- prelink 后必须重打的二进制修复（脚本 `scripts/reapply_fixes.py`，按符号定位）：
  - `arm_vm_prot_finalize` 里保护内核自身 `__DATA_CONST` 的 `bl arm_vm_page_granular_prot` → NOP（否则 `_zone_create_ext` 写 `zone_security_array` fault）；
  - `_amfi_interface_register` 的 `cbnz x8, panic` → NOP（miniamfi 先注册，允许真 AMFI 覆盖）；
  - `minimac_policy_init` 里 `bl mac_policy_register` → NOP（policy 名 "AMFI" 冲突 EEXIST）；
  - `IOBlockStorageDevice` 构造函数里的 vptr 立即数 → 真 kext 的 `ZTV20IOBlockStorageDevice`（`0xfffffff008314d98`）；
  - `__ZTV20IOBlockStorageDevice` 的陈旧 GOT 槽 `0xfffffff00cb7c810` → `0xfffffff008314d88`；
  - `PongUfsBlock` vtable 的 7 个陈旧绝对地址条目 → 用基类同偏移 chained-fixup 字替换并重接链。

### 2. ADT / boot-args（payload 内）
- `/chosen/kernel-ctrr-to-be-enabled = 0`（越过 `ml_unsafe_kernel_text_initialized` 断言）；
- `/chosen/amfi-only-platform-code = 1`（越过 AMFI 的 "no amfi-only-platform-code device tree node!"）；
- `k60_usblog=0` → `k60_usblog=2`（USB 日志，见下）；`io=0x3000` → `io=0x3f`（IOKit match/probe/start 日志）。

### 3. 源码修复（xnu 补丁，随 CI 构建）
- `osfmk/arm64/arm_vm_init.c`：`arm_vm_page_granular_RNX(segPLKDATACONST…)` 用 `#if !defined(PONG)` 包住，让 kext `__DATA_CONST` 保持可写（AMFI start 要写自己的 `__DATA_CONST`）。
- `NativeUfs`（子模块 fork `zhouzhoublm/pong-ufs`，commit `4508d3e2`）：导出 `native_pong_io_map()`（IOMemoryDescriptor kIOMapInhibitCache 映射路径）。
- **USB CDC 日志修复**（k60_usblog，`k60_usblog=2`）：
  - 根因：worker 等 UFS 完成时轮询 apps-SMMU 寄存器（SMR），恰好撞上 UFS 驱动配置 SMMU 的瞬间 → 同步外部中止（ESR 0x96000010，FAR = `ml_io_map(0x15000000)` 的 VA）；把等待改为 NativeUfs 导出的 `pong_ufs_ready()` 标志，跳过 SMR 扫描。
  - worker 里后期 MMIO 映射改走 `native_pong_io_map()`（IOKit 的 IOMemoryDescriptor 路径，与 UFS 驱动一致）。
  - 新增 **panic 时同步刷 USB 日志**：`pong_panic_reset_hook = k60_usblog_panic_flush`，panic 末尾用 worker 的 TX 路径轮询 DWC3 事件环把 console ring 尾部经 USB 发出（cpus=1 时其它线程已停，原来只能靠屏幕）。
  - 结果：宿主出现 `USB 串行设备 (COM4)`（VID 1209:0001），可抓 350–390 KB 的完整启动日志。
- `CONFIG_XNU_TRUST_CACHE_RUNTIME=y`、`CONFIG_XNU_NATIVE_TRUST_CACHE=y`（defconfig）：让 `osfmk/kern/startup.c` 里被 `#if !defined(PONG)` 裁掉的 `trust_cache_runtime_init()` / `load_static_trust_cache()` 执行，`trust_cache_rt_lock` 得以初始化（否则首个 AMFI query 时 `Taking non-sleepable RW lock with preemption enabled` panic）。
- `bsd/kern/kern_trustcache.c`：`trust_cache_mut_rt_reserved`（在 `TrustCacheMutableRuntime_t` 后预留 7×u64 零空间）。新版 AMFI 的可变运行时有两个 loadable 链表头，而 SDK 头声明一个 → 第二个头与紧邻的 `trust_cache_rt_lock`（0x33000000）重叠 → AMFI pc 0x921b360 data abort。参照 `UniXNU/UniXNU` 的 `patches/xnu-12377/trustcache-runtime-layout.patch`。

### 4. AMFI 相关（tc1e 里的临时二进制绕过；正修在 CI）
| 症状 | 处理 |
|---|---|
| AMFI `TrustCache.query` 读 0x33000000 → data abort | 二进制补丁：`_mac_vnode_check_signature` 入口直接 `mov w0,#0; retab` |
| `unable to adjust OSEntitlements context without monitor: 56` | `accelerate_entitlement_queries` 入口 `mov w0,#0; retab` |
| `_csblob_os_entitlements_set` 写只读 cs_blob zone → 权限故障 | `_mac_cred_label_update_execve` 入口 `mov w0,#0; retab` |

> 这几个是二进制绕过，待 CI 的 trust-cache 布局正修构建（commit `86db9e57`）成功后可换成干净方案（至少前两项）。

## 仓库结构

```
README.md                     本文件（中文）
docs/引导日志-关键片段.md        tc1e 的 USB 日志关键片段
patches/xnu-ipados27/0001-pong-darwin25-12377.patch   全部 xnu 源码改动（相对 xnu-12377.121.6）
configs/unicorn_ipados18_defconfig     设备 defconfig（含 trust cache runtime 开关）
configs/kernel-macos.yml               CI workflow（GitHub Actions macOS runner）
scripts/reapply_fixes.py       prelink 后按符号重打二进制修复
scripts/patch-trustcache-layout.py     trust_cache 可变运行时布局补丁（源码级）
scripts/patch-usblog-*.py      USB 日志映射/等待/panic flush 的源码改动脚本
scripts/patch-tc1*.py          AMFI 三个绕过补丁（二进制）
scripts/capture-usblog2.ps1    Windows 端 USB CDC 日志抓取 / 命令通道
```

## 复现/使用流程（简述）

1. 推 xnu 补丁 + 设备 defconfig 到 CI 仓库 `zhouzhoublm/UniXNU-unicorn-1`，触发 `.github/workflows/kernel-macos.yml` 构建内核。
2. artifact（`mach.development.pong`）下载后经 `XnuPrelink` prelink（roots 含 `IOStorageFamily`）→ 跑 `scripts/reapply_fixes.py` → ARMCPU 校验补丁 → 打包 `payload-ios27.img` / `boot-ios27.img` 并修正 ADT 两处节点与 boot args。
3. 手机进 fastboot → `fastboot boot boot-ios27.img`；宿主机用 `scripts/capture-usblog2.ps1` 长连接抓 COM4 日志。

## 已知问题 / 下一步
- dyld 共享区映射失败（见「当前状态」）。
- CI 的 macOS runner 长时间排队/被取消（15 分钟取消），trust-cache 布局正修构建（commit 86db9e57）多次排队失败，暂无成功产物。
- 待清理：`C:\12s-ios\systemos-window.img`、`os-window.img` 两个 8–9.5 GB 临时切片。
