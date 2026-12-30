# 开发交接：先确认正在测试哪个版本

本页是合并后仓库的**最新状态**（2026-12-31 整理）。设备仓来自
`zhouzhoublm/UniXNU-unicorn-1`，本页与 lc13 资料来自 `zhouzhoublm/ios27-unicorn`。
当前只保留 iOS 27.0.1 / 24A446 基线；更早的 iPadOS 18 → iOS 27 过程记录见
[progress-iphone-ios27.md](progress-iphone-ios27.md)（截至 2026-12-22）。

> 最新（2026-12-31 凌晨）：已确认 `userdata` 中已有 24A446 根系统（run 日志与 OS/SystemOS 哈希匹配）；
> APFS 13 个、存储/SHA1 4 个、AMFI 18 个 stub 已按**预链接最终符号地址**重绑。`usblog21–31`
> 因新增绑定误用 native kernel 的 `0x7…` 地址已作废；从 `usblog32` 起地址正确。
> **`usblog32` 真机已成功越过 `vfs_mountroot()`**：panic 栈到达 `IOSecureBSDRoot`，而该函数在
> `bsd_init.c` 中只在 root mount 成功后调用；新的 panic 是挂载后
> `IOSecureBSDRoot → waitForMatchingService → OSMetaClass::applyToInstances` 的
> `>maxDepth @OSMetaClass.cpp:1118`。同时，panic 自动复位 trampoline 调用的
> `k60_prime_restart` 在 panic 上下文取 `IORecursiveLock`，触发嵌套 panic。`usblog34`
> 已把 `applyToInstances` 的 maxDepth 固定为 64、恢复原始 `kdp_machine_reboot_type`，
> payload 改回 `debug=0x14e` 以保留 panic 屏。`usblog34` 通过 `IOSecureBSDRoot` 后在 APFS
> 查找路径因 gate_close 错配 panic；`usblog35` 改绑 `_lck_rw_gate_close` 后于 00:58
> 取得 30,333 字节 USB 日志：**APFS OS/SystemOS/Data 全部挂载成功（SystemOS union PASS、
> Data rw），PID 1 已加载 `/pong/init`**；但真实 AMFI kext 以 `adhoc signed` /
> `unsuitable CT policy 0` 拒绝 helper，随后在 OSEntitlements 清理 panic。`usblog37` 验证了
> panic-safe 自动复位（flush 后直接 SMC SYSTEM_RESET，不再调用会取锁的 `k60_prime_restart`）；
> `usblog37`–`usblog42` 每次 panic 后均自动回到 fastboot。`usblog38` 绕过 `process_signature`
> 的 init SIGKILL 分支；`usblog40` 使 `/pong/init` 真正执行并进入 open 系统调用；`usblog41–42`
> 绑定 Sandbox 5 个未解析导入后，helper 已 `exec original /sbin/launchd.ios`，dyld 开始映射并
> 处理用户态缺页。`usblog43` 又绑定 AMFI `csfg_get_csblob`；`usblog43b` 的 259,989 B 长窗口
> 日志确认 launchd.ios 在 dyld 映射共享缓存后因 `.75.dylddata` 的 AUTH_DATA+CONST_DATA 页读缺页
> 失败而 SIGBUS（namespace 2 subcode 0xa；coredump 又触发 memorystatus panic）。
> `usblog44` 补上 ADT 的 `darwinboot-memory-ranges`/`pong-allocatable-ram` 内存契约后，Pong RAM
> 从 1 bank/288 MiB 提升到 3 banks/4864 MiB，memorystatus panic 消失，但仍在同一页 SIGBUS。
> `usblog45` 通过 `dyld_flags=0x200008`（forceRWDataConst）越过该页，当前停在 dyld `prepare`
> 写 `libdyld.__TPRO_CONST,__dyld_apis`（0x1fd678030）的第二次同页写 SIGBUS；`usblog46` 清除
> `no_copy_on_read` 反而退回第一处失败（负结果）。
> **launchd/SpringBoard 尚未完整启动。**
> 主机只做 `fastboot boot`；本轮内核以 `pong_ufs_readwrite=1` 挂载 Data rw，可能有 APFS
> 写入。24h runner/USB 捕获已按要求停止，后续改为手动单次启动与读日志。
> `ios27-check` 已修复为 success（run `52809082172`；DTB 当前哈希 `f05f191f…`，dtc 1.6.1/1.7.0
> 均产 6554 B）。

### 2026-12-31 凌晨 — panic-safe 复位、AMFI/Sandbox 绕过与 launchd.ios

- **panic-safe 自动复位（真机已验证）**：`scripts/patch-ios27-panic-safe-reset.py` 把
  `kdp_machine_reboot_type`（`0xab6dfe4`）的 60 字节改为
  `bti c; stp x29,x30,[sp,#-0x10]!; mov x29,sp; bl k60_usblog_panic_flush`，随后直接执行从
  `k60_usblog_reset_to_fastboot+0x4c` 复制的原始 PSCI 序列（`mov w0,#9;
  movk w0,#0x8400,lsl#16; mov x1/x2/x3,#0; smc #0`；失败自旋）。K60 启动日志已证明 PMIC
  restart reason 在健康启动时被 prime 为 fastboot，所以 panic 时无需再调用会取
  `IORecursiveLock` 的 `k60_prime_restart`。boot args 保持 `debug=0x14a`（去掉 DB_NMI）。
  `usblog37`–`usblog42` 的 panic 均成功自动回到 fastboot；`usblog37` 日志 31,223 B，
  `usblog42` 日志 46,772 B，均保存在本机 `work/device-logs/`（不入库）。
- **usblog37（AMFI signature/exec hook 置空 + safe reset）**：签名/exec hook 置空后，真实
  AMFI 的 `mpo_cred_label_update_execve`（ops 偏移 0x90）仍在 `cs_blob` 上设置
  entitlements，访问已释放的 `cs_blob`，在 `_csblob_os_entitlements_set+0x48` 触发
  kernel data abort（GZAlloc 报告 `cs_blob` use-after-free）；随后 safe reset 回 fastboot。
- **usblog38（cred-label hook 置空）**：`process_signature` 仍因
  `imgp->ip_mac_return != 0`（来自 `label_update_return`）向 PID 1 发 SIGKILL，触发
  `unexpected SIGKILL of init ... namespace 9 code 0x8`（`OS_REASON_EXEC` /
  `EXEC_EXIT_REASON_SECURITY_POLICY`）panic；safe reset 回 fastboot。
- **usblog39（跳过 ip_mac_return kill 分支）**：把 `process_signature` 的
  `0xb0fd944`（`cbz w26, 0xb0fda04`）改为无条件 `b 0xb0fda04`（脚本
  `scripts/patch-ios27-exec-mac-bypass.py`）。随后 AMFI
  `mpo_proc_check_launch_constraints`（ops 偏移 0x158）调用未解析 GOT `0x80c8298`，
  panic `fileset: original component called an unmapped kernel function`；safe reset。
- **usblog40（launch-constraints hook 置空）**：把 AMFI 的 launch-constraints hook 也
  置空后，`/pong/init` 真正执行；日志出现 helper exec result=0、用户异常处理、open 系统
  调用。open vnode authorization 进入 Sandbox，又调用未解析 GOT `0x83c2080`；safe reset。
- **usblog41（Sandbox 导入 2/6）**：绑定 `0x83c2080` → `_lck_rw_lock_shared_to_exclusive`
  （`0xab8aac0`，与 APFS 同一 reference `0xabd7148`）及 `0x83c24a8` → `_vnode_getfromfd`
  （`0xae47500`，reference `0xadb0fbc`）。open 路径随后在 `0x83c1f98` 处调用未解析导入；
  safe reset。
- **usblog42（Sandbox 导入 5/6 + helper 进入 launchd.ios）**：绑定
  `0x83c1f98` → `_extended_research_mode_state`（`0xb151568`）、`0x83c22e0` →
  `_research_mode_state`（`0xb151508`）、`0x83c22e8` → `_restricted_execution_mode_state`
  （`0xb1515d0`）；与 reference 0xb11ac54/0xb11ac10/0xb11acd8 的 source order 一致。
  helper 随后执行 `Pong init: exec original 24A446 launchd` / `exec original /sbin/launchd.ios`，
  dyld 开始缺页映射，日志出现大量被内核适配器处理的 `PONG_UA` 异常。进程在 mmap 路径调用
  AMFI 的 C++ 包装方法 `0x9205d24`，经 GOT `0x80c8160` 调未解析函数；safe reset。
- **usblog43（AMFI 导入补齐）**：`0x80c8160` 的 reference 是 `0xb0a3c60`，与原生
  `_csfg_get_csblob`（`0xb0d57bc`）的 fileglob+offset 字段检查及
  `ubc_cs_blob_get(vnode,-1,-1,offset)` 尾调用一致；已加入
  `scripts/patch-ios27-amfi-imports.py`。第一次启动抓到 69,387 B，读取结束时 launchd.ios
  仍在处理重复页异常，随后设备自动复位；最终 panic 在 `usblog43b` 长窗口（259,989 B）中确认（见下文）。
  其余 4 个 Sandbox 未解析槽与 AMFI 剩余未解析槽仍待后续触发时一一识别。
- **CI 修复（`ios27-check` 已绿）**：之前每次 push 都失败在第 6 步
  `Compile unicorn hardware DTB`，但 dtc 本身成功；失败原因是 `sha256sum -c` 不匹配——
  workflow 期望旧 DTS 树的 `c86af3ff…`（6331 B），而当前 `dts/unicorn.dts` + `dts/sm8475.dtsi`
  用 dtc 1.6.1 与 Ubuntu 24.04 的 dtc 1.7.0 都产出 6554 B 的
  `f05f191f0f522cb9c6c02be7032600f0391ab8f2c552e52d9a8f263f0bbcb1a6`；远端文件与本地逐字节
  相同。已把 `.github/workflows/ios27-check.yml` 与 `scripts/prepare.sh` 的期望哈希更新为
  `f05f191f…`，`scripts/wsl-kernel.py` 兼容旧树 `c86af3ff…`，并同步 README/docs/reproduce。
  新 run **52809082172** 已 `success`。`python scripts/check.py`、`compileall`、`bash -n
  scripts/prepare.sh` 均通过（本机 Python 缺 PyYAML，workflow YAML 未在本机解析，改动的
  只有一行哈希）。

### 2026-12-31 03:40 — ADT 内存契约、forceRWDataConst 与 dyld `__dyld_apis`

- **usblog43b（长窗口确认 SIGBUS）**：`usblog43b` 抓到 259,989 B（端口关闭）。dyld(1) 在
  `dyld cache mapped system-wide: customer, auth GOTs: unmapped` 后完成共享缓存映射；
  `launchd.ios` 继续处理用户态页异常，最终
  `pid 1 exited -- exit reason namespace 2 subcode 0xa, description none`
  （namespace 2 = `OS_REASON_SIGNAL`，0xa = SIGBUS）。随后 coredump map size 421,983,698,944 B，
  触发 `memorystatus: all vm-pageout-starvation victims exhausted @kern_memorystatus.c:4593` panic，
  再由 panic-safe trampoline 自动回 fastboot；memorystatus panic 是 coredump 的次生问题。
  最后几条 `PONG_UA` 的 far 落在 `dyld_shared_cache_arm64e.75.dylddata`（i=5，文件偏移
  `0x8d51f60`，映射 `off=0x580c000`），PC 在 `.40`；后续分析确认 PC 对应
  `libsystem_kernel.__libkernel_init`（镜像偏移 0xabdc/0xabf8），在读取 auth 指针时缺页失败。
  这不是单纯内存耗尽（下文 usblog44 增大内存后仍同页失败）。
- **ADT 内存契约修复（已上机验证）**：usblog26–45 使用的 ADT 的 `/chosen` 只有
  `darwinboot-memory-size=0x12000000`，**没有** `darwinboot-memory-ranges` 与
  `pong-allocatable-ram`。UEFI `DarwinBoot.c` 的 `ClaimPongRam()` 因缺少这两个属性直接返回，
  内核 `pong_ram_init()` 也只取 boot_args 的 1 个 bank，因此日志长期是
  `Pong RAM: 1 owned banks, 288 MiB managed before kernel reservations`。新增
  `scripts/patch-ios27-adt-memory.py`：对现有 Apple ADT 做字节级往返校验，只在 `/chosen`
  追加 1056 B 的全零 `darwinboot-memory-ranges` wire buffer（由 UEFI shim 填真实 bank）和
  `pong-allocatable-ram`（`configs/pong-memory-sm8475.json` 的 14 个 allocatable bank，合计
  11,513 MiB），保留原 root-matching、安全状态与所有其他属性。新 ADT 16,240 B，SHA-256
  `f8f28fe6…`。`usblog44` 实测 `Pong RAM: 3 owned banks, 4864 MiB managed`、
  `vm_page_bootstrap: 1202427 free pages`（原 49,993），memorystatus panic 消失。为什么
  14 个候选 bank 只有 3 个被 UEFI `ClaimPongRam` 接管（4864 MiB，而非全 12 GiB）尚未查清，
  属于后续优化。
- **usblog44（内存修复后仍 SIGBUS）**：内核 `a89e3284…` + 新 ADT `f8f28fe6…`，镜像
  `90c34a52…`；launchd.ios 最后仍在 `.75.dylddata` i=5 页读缺页失败，地址/PC 与 usblog43b
  同相对位置（仅共享缓存 slide 改变）。该映射 flags=0x5（AUTH_DATA|CONST_DATA），usblog44
  的 `maxprot=0x223`（含 `VM_PROT_TPRO`）、`prot=0x21`（READ|SLIDE）。说明失败是确定性的
  共享缓存页问题，而非内存不足。
- **usblog45（forceRWDataConst 越过第一处，当前最远进度）**：同一内核/ADT，只把 payload
  `dyld_flags=0x8` 改为 `0x200008`（skipIgnition 0x8 + forceRWDataConst 0x200000），镜像
  `c65ead99…`。dyld 的 `enableDataConst=false` 使 `.75` i=5 映射变成
  `maxprot=0x23/prot=0x23`（RW、无 TPRO），`__libkernel_init` 的读缺页消失。但 PID 1 仍 SIGBUS：
  dyld 加载基址 0x100e66000；`Loader::adjustFunctionVariantsInDyldCache` 的 block 对
  `dyld_shared_cache_arm64e.25.dylddata` i=3（flags=0x44 CONST_DATA|CONST_TPRO_DATA；max/prot=0x63，
  NOAUTH|SLIDE|READ|WRITE；页内容全零，slide page_starts 全 0xFFFF）先 `ldr [x19]`（读 fault）
  后 `bl makeWriteable(); str x22,[x19]`（写 permission fault 已处理；设备 dyld 的
  `makeWriteable()` 在 `enableDataConst=false` 时于 0x250b4 提前返回），随后 `dyld4::prepare`
  通过 `findSectionContent("__TPRO_CONST","__dyld_apis")` 写 `libdyld` 的 8 字节 `__dyld_apis`
  section（VA 0x1fd678030，PC 0x100e76b2c）时，同一页出现 translation fault 并 SIGBUS。
  coredump 次生 panic 为 `pmap_enter(): over-unwire @pmap.c:6752`。该序列指向 Pong 共享区域
  pager/COW 在同一页读→写权限升级后 PTE 失效的内核问题，而不是 dyld flags 或内存不足。
- **usblog46（负结果，不要使用）**：试图用 copy-on-read 绕过同页第二次写，把 PONG_VM 映射
  循环中 `vmkf_no_copy_on_read` 的置位指令（`0xfffffff00acfbfa4` 的
  `movk x10,#0x8000,lsl#32`）改成 NOP（内核 `d74e0dfa…`、镜像 `094fbb49…`，仅改 4 字节）。
  实测反而在最早的 `.75` AUTH_DATA 页首次读就 SIGBUS；清除 `no_copy_on_read` 不成立，当前
  有效基线仍是 usblog43 内核 + ADT `f8f28fe6…` + `dyld_flags=0x200008`（usblog45）。

## 2026-12-30 — 云端预链接/payload、unicorn UEFI 与 v4 启动镜像

- 云端 `kernel-macos` 增加 `payload` 输入：`payload=true` 隐含构建 RELEASE fileset
  reference 与预链接，使用已暂存的 iPhone17,1 24A446 解压 kernelcache，随后用预链接
  `kernel.macho` 生成 payload。固定 XnuPrelink 缺少参考的 fileset_match section 保护，
  仓库增加 `patches/xnu-prelink/reference-sections.patch`。public workflow 不再读取真实
  seed secret，payload 使用固定的合成 bring-up seed `554e49434f524e31`，避免把真实
  `UNIXNU_UNIQUE_CHIP_ID` 带入公开 artifacts；真实 seed 只允许本机私有构建。
- 首次 Intel runner 的 bootstrap 失败暴露了流程问题：XnuPrelink 位于 UniXNU 框架的
  submodule 中，bootstrap/`unixnu payload` 会执行 submodule update，导致带本地补丁的
  XnuPrelink 无法 checkout。现改为把固定 XnuPrelink 检出到 workspace 根目录并应用补丁，
  通过 `scripts/run-ios27-prelink.py` 直接构造 prelink 参数，不再让 `unixnu prelink`
  触碰它。arm64 macOS runner 持续排队并在 15 分钟后被 capacity 取消；新增
  `macos-15-intel`/`macos-26-intel` 选项，Intel 任务可以正常启动。最终预链接内核和
  payload 已由 run **52635050429**（提交 `28f27bed...`，`macos-15-intel`，
  `prelink=true`、`payload=true`）成功生成。为使 fileset reference 能在当前树链接：
  BCM2837 改为现有 PONG 机器配置；对 source-corecrypto/pthread 归档缺失按当前
  defconfig 处理；加入 LLVM profile 桩和 Pong/corecrypto 链接桩；`emit_prelink` 在
  Pong 内核没有 `__fips_hmacs` 字段时跳过该字段而不伪造 HMAC（仍拒绝字段存在但
  长度错误的形状）。
- 云端预链接结果：`kernel.macho` 93,290,496 字节，SHA-256
  `e8e3dd4951d8dcdf3ccf214ce389e4dcf9bf3349557fb68fbb4e8d9dd7e960ad`；
  `payload.json` 的 kernel/payload kernel 摘要与之一致。payload 为 100,663,296 字节
  （96 MiB），SHA-256 `23b803150875d66bb5b6fa0a1b94175dd1c4d691680c7e33ab7efea05e1c83df`，
  ADT SHA-256 `96f6bf0dfe3d38c0cbd7d4320683347ef67b32dca6ea2bd4d5a66e5f999f6241`。
  prelink 报告 `mapping_complete=false`、`loadable=false`、`runtime_qualified=false`，
  日志记录 25 个 unresolved closure references、427 个 stubbed functions；这是
  bring-up candidate，不能视为运行时已 qualified。
- UEFI：以 `lwhhz/uefi-mondrian` @ `196012d9...` 为基础，新增
  `firmware/uefi-unicorn/` overlay（`unicornPkg`、`Resources/Configs/unicorn.toml`），
  保持 K60 的 SM8475 内存布局作为初始表，并将设备型号改为 Xiaomi 12S Pro。本机 WSL 用
  固定 UniXNU `unixnu build firmware` 构建出 DEBUG FD：
  `Build/unicornPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd`，3,145,728 字节，SHA-256
  `8070367f56a49b5f7f34df5603948a31250da183f789c7cd8ac042ce44240363`。完整 live DTB
  只作为本地输入注入 `FdtBlob`，不入库。
- 固定 UniXNU 的 `bootimg.py` 只按 v0 解析，v4 镜像会自检失败；加入参考实现的
  `patches/unixnu-core/ios27-bootimg-v4.patch` 后，`unixnu bootimg` 可正确生成并往返
  校验 v4。仓库同时提供 `scripts/pack-ios27-bootimg.sh` 和独立
  `scripts/verify-ios27-boot-image.py`。
- 真机 smoke：用本地原生内核临时生成 `native-smoke` payload（合成 seed）和 101,265,408
  字节 v4 镜像，SHA-256 `4c856a3f61ff980ab5636e8403d43100e2946560bb9df05147a5cf0f6bb12df9`；
  `fastboot boot` 被设备接受，用户观察到屏幕进入内核绿色面包屑/stage bar。该次测试的
  early kernel 路径未枚举 USB CDC，主机没有采集到日志；这不是预链接内核的上机结果。
  测试只做 RAM boot，设备之后由用户重启回 fastboot，未写任何分区。
- 预链接镜像上机：把上述云端 payload（内含 fileset prelinked kernel）、
  `device-tree/hardware.dtb` 和本地构建的 3 MiB FD 打包为 v4
  `ios27-prelinked-boot.img`，101,265,408 字节，SHA-256
  `6ec4ca1b453e8eca551ef5f4fc27f291e21dc4506e71e3fa97e72c2c110244a0`。
  `fastboot boot` 被接受；用户报告屏幕仍是内核绿色面包屑，主机在 15 分钟内没有看到
  USB CDC 端口，`work/device-logs/usblog-20261230-075759.log` 为 0 字节。即预链接
  candidate 能进入早期 XNU，但本轮没有得到 USB 内核日志，也没有到达 launchd。
  设备停在绿色画面，需要手动重启回 fastboot；测试仍只做 RAM boot，未写任何分区。
- **绿色卡死的根因与修复（2026-12-30）**：云端 payload 由旧框架
  `scripts/unixnu/devicetree.py` 生成，`/chosen/random-seed` 只有 64 字节；xnu-12377
  的 `BOOTLOADER_ENTROPY_REQUEST_SIZE` 是 4×SEED_SIZE = 256 字节，内核在控制台出现前
  就停下。仓库新增 `patches/unixnu-core/ios27-random-seed-256.patch`，本地用同一云端
  prelinked kernel 重建 payload；从生成的 ADT 中核实 `random-seed` 长度字段为
  `0x100`。同时把 `k60_fontscale=2` 加入 payload args；用户确认 panic 日志字体明显
  变大。新的 v4 大字镜像 `ios27-prelinked-256-font.img`（101,265,408 字节，SHA-256
  `1ba01f8e810323c4d2145f568064241aeff03e0f70e9dde0f2ce5e71929ba511`）经
  `fastboot boot` 后已越过大字面包屑，显示完整控制台 panic。
- 当前 panic：`Unexpected fault in kernel static region`，pc
  `0xfffffff00b2949a4` 经 native 符号映射为
  `OSMetaClass::postModLoad(void*)+0x310`；调用链为
  `kernel_bootstrap_thread → PE_lockdown_iokit → InitIOKit → OSlibkernInit →
  OSRuntimeInitializeCPP → OSMetaClass::postModLoad`。远地址
  `0xfffffff00f96cbc0` 落在已加载静态段外，预链接 closure 还有 25 个未解析引用
  （`missing`）和 427 个桩函数，`loadable=false`。panic 发生在 USB logger 启动之前，
  所以仍没有 USB CDC 日志。
- 2026-12-30 根集合对照：用同一云端 native kernel 和 LTO reference 在本地重新
  prelink，仅保留 `com.apple.kec.corecrypto` 为 root；报告
  `mapping_complete=true`、0 个 unresolved closure references、5 个 stubbed functions，
  生成 93,290,496 B candidate。上机后仍是**同一个 pc/同一 backtrace 的
  `OSMetaClass::postModLoad` panic**（无效指针仍为 `0xfffffff00f96cbb0`）。另用云端
  native kernel（未 prelink）配 256 字节 seed 的镜像仍停在绿色画面。因此当前 panic
  不是“额外 root 造成”或“缺 corecrypto 归档”，更指向 XNU/Pong 树与这个
  XnuPrelink 版本之间的 C++/OSMetaClass 数据重定位或原生内核自身 C++ 初始化问题；
  USB 日志继续被这个 panic 阻断。
- 2026-12-30 pairing 对照：把参考仓库 `IOS27-PRELINK-ALLOWLIST.toml` 中 16 条有符号
  名的数据 pairing（`OSCollection/OSObject/IOUserClient/IOMemoryDescriptor` 等的
  `metaClass`、`__vfs_smr`、`_gIODTPHandleKey`、`_gIOParentMatchKey`、
  `_gIOAllCPUInitializedKey` 等）按本机 native kernel 的实际符号地址注入
  `kernel.map.json`，用 `--fileset-map` 重新 prelink。unresolved closure references
  从 25 降到 10，stubbed functions 仍为 427，candidate 仍为 93,290,496 B。
  新镜像 `ios27-paired-256-font.img` 经 `fastboot boot` 后仍是**同一个
  `OSMetaClass::postModLoad` pc/backtrace panic**。因此仅补齐这些数据 pairing
  也不足以消除该 panic；剩余原因仍在 prelink 的 C++/OSMetaClass 数据重定位或
  native kernel 的 C++ 初始化，而不是这几个 metaClass 指针本身。
- 当前失败点不再是 `OSMetaClass` 或 fileset 未绑定调用：经函数级 pairing 后，启动已
  推进到 AMFI/sandbox 初始化。AMFI 的两个前置条件（`/chosen/amfi-only-platform-code`
  与 keep-first 二次注册）和 USBLOG halt 适配已落实，见下节与
  [USB 日志适配](USB-LOG-12SPRO.md)。参考 `K60KeypadDeviceLib` 的音量上键仍是
  PMIC PPID `0x18d`，与 unicorn 实测 TLMM GPIO6 不一致；参考基础中的 ACPI 表仍是
  K60 的。详见 [UEFI 与启动镜像](UEFI-UNICORN.md)。

### 2026-12-30 — 越过 OSMetaClass：函数配对、AMFI 前置条件与 USB 日志适配

- `OSMetaClass::postModLoad` 仍无源码级修复。为继续诊断，对预链接内核的父类链循环做
  单指令二进制补丁（pc `0xfffffff00b2949a4`，`ldr x21,[x21,#0x10]` → `mov x21,#0`），
  仅用于 bring-up。随后用本地 prelink 逐步补齐 XnuPrelink 未绑定的函数级 target：
  corecrypto 5 个、AppleImage4 10 个、IOStorageFamily 8 个，以及
  `OSSymbol::withCStringNoCopy`、`printf`、`IOCommandGate::commandGate`、
  `OSDictionary::withDictionary`、`OSArray::withObjects`、`IOSimpleReporter`、
  `IOCommandPool::withWorkLoop`、`IOInterruptEventSource::interruptEventSource`、
  `IOSharedDataQueue::withEntries`、`IOReportLegend::with`、`IOService::nameMatching`
  等共享函数。unresolved closure references 始终为 10；全镜像 stubbed functions 从
  427 依次降到 396、382、365、330、249。prelinked candidate 仍为 93,290,496 B。
- 启动依次越过 corecrypto、AppleImage4、IOStorageFamily、AppleARMPlatform，最后到达
  AMFI/sandbox 初始化。`shared-func` 镜像（`ios27-sharedfunc-256-font.img`，SHA-256
  `0a1a8b98c924526fe0ba904bab949f0a7c3a1b652f7b574ccd0bf05595922464`）上机触发
  AMFI 的 `no amfi-only-platform-code device tree node found` panic：12S Pro 的
  `/chosen` 缺少 K60 iOS 27 profile 中已有的 `amfi-only-platform-code = 1`。
  在设备 `board.toml` 顶层增加 `[adt.chosen.u32] amfi-only-platform-code = 1` 后，
  重建的 ADT 已核实该 u32 存在；因为 bootstrap 对框架 profile 的已有 edits 有保护，
  该属性采用设备级覆盖而不是修改共享 profile。
- 带该属性的 `ios27-amfifix-256-font.img`（SHA-256
  `851c3639a565a2ed0b1ead9a0f49271d98963441ad21eba7abe772d315567263`）上机后
  节点检查通过，随即出现预期的下一 panic：
  `AppleMobileFileIntegrity interface already set @amfi.c:21`。这是
  `amfi_get_out_of_my_way=1` 的 miniamfi stand-in 与真实 AMFI kext 二次注册冲突；
  K60 的 `0576-k60-amfi-keep-first.patch` 正是解决它，已移植为
  `patches/xnu-ipados27/0002-k60-amfi-keep-first.patch`。
- 按用户要求审计参考仓库 `lwhhz/UniXNU-mondrian`（commit
  `d45255cb7d1531e26263ef132f99fe7ec3337aa6`）的 USB 日志实现：K60 最终是 XNU 原生
  DWC3 + CDC-ACM（`patches/xnu-12377/0547`、`0549`、`0589`；`k60_usblog=2`；主机
  `scripts/capture-k60-usblog.ps1` 通过 USBSER 串口读取）。12S Pro live DT 的
  DWC3/PHY/QSCRATCH/apps_smmu(stream 0) 与 K60 资源一致，不需要换地址；12S Pro 的
  driver 已具备 `native_pong_io_map`、`pong_ufs_ready`、SMMU bypass/cache 和
  class 02/02，但缺少 K60 `0589` 的启动前 halt 兜底。已移植为
  `patches/xnu-ipados27/0003-k60-usblog-prelaunch-halt.patch`
  （GUSB3PIPECTL.SUSPHY、DCTL.KEEP_CONNECT、GEVNTCOUNT drain、CSFTRST 兜底）。
- 两个补丁通过 `git apply --check`；`scripts/check.py` 与 `compileall` 通过。内核
  `kernel-macos` run **52693281030** 已按提交
  `03cc1e34e0aa64ebc22ffeeec9831a85fe0db567` 调度（`macos-15-intel`、`prelink=true`、
  `reference_lto=true`、`payload=false`），尚待完成；之后需重新 prelink、重建
  payload/v4 镜像并上机检验 USB CDC。此前的 900 秒 capture 在 AMFI 阶段仍为 0 字节
  （`usblog-20261230-140450.log`）。完整参考审计与适配记录见
   [USB-LOG-12SPRO.md](USB-LOG-12SPRO.md)。

### 2026-12-30 — USB CDC-ACM 首次枚举并取得内核日志；NativeUfs metaclass/root mount 仍阻塞

- `kernel-macos` run `52693281030` 完成后继续本地 prelink 与上机。先在
  APFS/AppleFSCompression/IOSurface 阶段补齐并修正未绑定函数：`_vprintf`、
  `_consdebug_putc`、`_register_decmpfs_decompressor`、`_mach_continuous_time`、
  `_smr_leave`、`_zfree`、`_cluster_max_io_size`、vnode/vfs 族、`_proc_name`、
  `OSSerialize::withCapacity`、`_uuid_generate` 等，以及
  `IOBufferMemoryDescriptor::withOptions`、`OSArray::withArray`、
  `OSDictionary::withObjects(OSSymbol)`。
- APFS 的 `vfs_fsadd` 随后出现 data abort：vnodeop entries 引用了三个未映射的描述符，
  且还缺 8 个 `_vnop_*_desc` data pairing。用本地 `xp-pinned` 的
  `fileset-24A446-symbols.json` 确认 `whiteout/kqfilt_add/kqfilt_remove/monitor/setlabel/
  getnamedstream/makenamedstream/removenamedstream` 的原始地址并补齐；全镜像 stubs 最终
  为 153、unresolved closure references 为 7，APFS 注册通过。
- 下一轮进入真实 AMFI 的 `ConfigurationSettings.cpp:392` `"AMFI: No PMGR?"` panic。
  新增 `scripts/patch-amfi-pmgr.py` 跳过 `/arm-io/soc-misc` → `ApplePMGRNub` 回退
  （30 秒等待 + panic），并在 `/chosen` u32 补 `security-mode-change-enable=1`、
  `certificate-security-mode=1`、`effective-security-mode-sep=1`、
  `certificate-production-status=0`、`effective-production-status-ap=0`。
- 之后启动进入 BSD 初始化，屏幕出现 `i! waiting for root device` 和
  `K60 USBLOG: st=2 ev=0 cfg=0 dtr=0 fl=0`；worker 在等 `pong_ufs_ready()`。按 NativeUfs
  pin `4508d3e2` 源码核对后，为 `dts/unicorn.dts` 补九个 `pong,*` UFS 属性、在
  kernel_args 加 `native-ufs=1`，并新增
  `patches/unixnu-core/ios27-adt-pong-properties.patch` 让 schema-v2 ADT 转换器按小端
  写入 `pong,*`（workflow payload 步骤已应用）。`usblog13` 的 ADT 属性确认到位，
  NativeUfs 通过属性、时钟和主机读取校验，但在
  `PONG_UFS TRANSPORT: original storage metaclass not registered` 失败，未发布 IOMedia，
  所以 `pong_ufs_ready()` 仍为假。
- 为打通日志链路，用 `scripts/patch-pong-ufs-ready.py`（DIAGNOSTIC ONLY）对预链接内核
  `_pong_ufs_ready`（当前 VA `0xfffffff00b459f00`，文件偏移 `0x4455f00`）做诊断性
  `bti c; mov w0,#1; ret` 补丁。`usblog14` 上机后 Windows 枚举
  `USB\VID_1209&PID_0001\0001` → COM4，出现
  `K60 USBLOG: running (DSTS 0x00020001 after 0 ms), DMA at 0x905ced000`、
  `configured (1)`、`st=4 ev=286 cfg=1 dtr=1 fl=0`；主机收到
  `C:\ios27\work\device-logs\usblog-20261230-195311.log`（21,153 B）。设备随后仍因
  `Failed to mount root device @IOKitBSDInit.cpp:1001` panic。
- 成功镜像：`ios27-usblog14-256-font.img`，101,265,408 B，SHA-256
  `9d7566a77200df540947395bbda4e878c9da948d66efc0a61002f82028a4bbd3`；payload
  `37c6647d…`，内嵌内核 `4ac37d2c…`。USB 日志采集阶段目标达成；下一阶段修 NativeUfs 的
  `IOBlockStorageDevice` metaclass / IOStorageFamily 启动顺序，再验证 UFS IOMedia 与
  root mount。所有上机仍仅 `fastboot boot`，未写分区；原始日志与生成物不入库。

### 2026-12-30 — 根系统与恢复环境核对（未写入任何分区）

- 直接阻塞仍是上节的 NativeUfs `IOBlockStorageDevice` metaclass / IOStorageFamily
  启动顺序：UFS transport 未发布 IOMedia，BSD 等不到根 IOMedia。当前 `usblog14`
  payload 也确实只有内核 + payload、没有根系统；但仅补根镜像不会消除这个 panic。
- 本机没有 `unixnu` 分区（与 K60 不同）：`userdata=sda36`，`iosroot=sda64` 是独立的
  3 GiB 空分区。`install-ios27-ufs.py` 与 `prepare-ios27-ufs-layout.py` 仍是旧 22H374 /
  `sda13` / `userdata` 配方，不能原样用于当前 `sda36` 几何。
- 本机 Windows 与 WSL 搜索没有找到 27.4 GB 的 `userdata-ios27.img`、TWRP/OrangeFox
  镜像，或 IPSW/OS.dmg/SystemOS.dmg 等根系统素材；`C:\12s-ios` 起初只有 token。随后从旧
  仓库 GitHub Actions artifact 恢复了 24A446 构建产物（见下节），并确认设备 userdata 中已有
  同一套 24A446 根系统。
- 参考仓库的路径不能直接照搬：`lwhhz/UniXNU-mondrian` 的 K60 依赖设备 `boot` 分区里
  已有的 TWRP、recovery ADB root 和 32 GiB `unixnu` + SHNGROOT/APFS；
  `ios-unicorn-main` 的 iOS 16 unicorn 使用 `userdata` 上的 non-journaled HFS+，并记录
  该设备 `fastboot boot` 拒绝 OrangeFox、无可用 recovery boot。两者都不是当前
  iOS 27 / 24A446 的安装器。
- 本阶段未执行 `fastboot reboot recovery`、`fastboot flash`、`erase` 或 `dd`；
  `fastboot devices` 与 `adb devices` 均为空。2026-12-29 的只读采集曾在 recovery +
  adb root 下完成，说明设备当时已有可用的自定义 recovery，但需重新连接后验证当前是否
  仍是同一恢复环境。继续安装需要：可用的自定义 recovery（root ADB）、匹配 24A446 与
  当前几何的根系统镜像、明确的写入目标（`userdata` 或 `iosroot`），以及备份和授权；
  在此之前不写 `userdata`/`iosroot`/`boot`。

### 2026-12-30 — userdata 根镜像核对、NativeUfs/vtable 修复与 APFS stub 推进

- **根镜像来源恢复**：在旧仓库 `zhouzhoublm/UniXNU-unicorn-1` 的 run `50541000318` 找到
  未过期的 `metal-userdata` artifact（id `17333166811`）：zip 11,243,662,605 B，SHA-256
  `1b21f378aae12539c29bdc0285ee1d8728d54422300a1d637bbf9961958d5c8c`；解压后四个 part
  合计 27,433,893,888 B。根目录为 SHNGROOT v1，三个窗口：OS `0x100000`/10,236,198,912 B，
  SystemOS `0x262300000`/8,589,934,592 B，Data `0x463300000`/8,589,934,592 B；头校验
  `ecac4873…` 正确。这就是从 IPSW 构建的 24A446 根镜像（不是旧 22H374）。
- **artifact 版本核实（消除旧注释歧义）**：旧 run 的 workflow 名是 `ipados18-metal`，artifact 内
  `ci-volume-layout.json` 的注释仍写“22H374 images this run produced”、文件路径为
  `out/ipados18/ufs`；但该 run 的 Actions 日志明确记录 `OS_PROFILE=ios-27.0.1-24A446`、
  `EXPECT_VERSION=27.0.1`、`EXPECT_BUILD=24A446`，IPSW 是
  `iPhone17,1_27.0.1_24A446_Restore.ipsw`（SHA-256
  `9db5b0f66889580d20cb650dd729a48a665ec2d0985eb8b753a70618627f832a`），OS 卷名为
  `Rave24A446.D93OS`，`Pong_SYSTEMOS_MIB=8388608`，最终构建记录 `build=24A446`。因此
  artifact 确实是 **iOS 27.0.1 / 24A446** 根镜像，**无需重新从 IPSW 构建或重写
  userdata**；旧脚本中的 22H374 注释和 `ipados18` 路径是遗留文案。对四个原始 part 的流式
  搜索还找到 `libpong-ui18.dylib`（20 处）与 `PongAdrenoMetal`（35 处）字符串，确认镜像
  包含 Pong 24A446 userland/Metal 组件。
- **OS APFS 卷内容核对（fsapfsinfo）**：从四个 parts 提取 OS 窗口（10,236,198,912 B，
  SHA-256 前缀 `b2c2a7e7…`）后，用 `fsapfsinfo` 读取到容器只有 1 个卷：
  Identifier `c3a4d926-411e-4365-9855-1b66a5ce0263`、Name `Rave24A446.D93OS`；该
  Identifier 与 ADT `/chosen/root-matching` 使用的 UUID 完全一致。卷内路径也已核对：
  `/pong/init` 存在（71,392 B、`-rwxr-xr-x`、创建于 2026-12-19）、
  `/pong/libpong-ui18.dylib`（174,960 B）与 `/sbin/launchd.ios`（639,216 B）均存在。
  这确认 24A446 根镜像的 Pong userland/init helper 完整，不是缺失 init 的旧镜像。
- **设备上已有根系统**：TWRP 只读核对 `/dev/block/by-name/userdata` → `/dev/block/sda36`，
  4K LBA `3013120..60945402`（237,290,631,168 B）。首 4 KiB 的 SHA-256 为 `0458cca1…`；
  设备侧 OS 窗口 SHA-256 `b2c2a7e7…`、SystemOS `530885c0…` 与 SHNGROOT 头完全一致。
  Data 为可写卷，设备上为 `75e13bf6…`（头内为构建时 `d2032df2…`），这是早先启动写入的
  结果；`NativeUfs RootLayout` 不校验窗口内容 SHA。故本轮**没有重写 27.4 GB 根镜像**；
  用户已授权可清除 Android `userdata` 数据并从 IPSW 重建。`iosroot` 仍为空。
- **UFS 存储绑定修复**：原生内核把 `IOBlockStorageDevice::gMetaClass`、
  `__ZTV20IOBlockStorageDevice` 和 `PongUfsBlock::superClass` 留成参考 kernelcache 的绝对
  地址。用 `scripts/patch-ios27-storage-bindings.py` 重绑为当前 kext 中的
  `0xfffffff00b978bb0`（gMetaClass）和 `0xfffffff008314d88`（vtable）。随后 `PongUfsBlock`
  的 190 槽 vtable 中 7 个继承槽（21 init、33 getProperty、44 setProperties、185
  requestIdle、186 doUnmap、187 doSetPriority、189 doGetProvisionStatus）不在链式 fixup
  遍历里，运行到 `IORegistryEntry::init` 调用 slot 33 时触发 PAC failure。用
  `scripts/patch-ios27-pong-vtable.py` 把前驱 step 改小并插入这 7 个槽，从当前
  IOBlockStorageDevice vtable 复制 target/auth/diversity 位；共改 12 个链字。
- **APFS 导入修复**：跳过 vtable PAC 后，APFS 在 `IOService::probeCandidates` 路径中调用
  缺失的 `__get_commpage_priv_address`（原始 0xad52ec0；APFS 用它读取 commpage+0x13 的
  `kHasARMv8Crc32` 位并构建 CRC32C 表），prelink 已把它替换为
  `_unixnu_fileset_unmapped`。`scripts/patch-ios27-apfs-commpage.py` 将 APFS GOT 槽
  `0x83d5ac0` 重绑到 `0xadaf268`。`scripts/patch-ios27-apfs-imports.py` 追加绑定
  `IOService::getResourceService`（`0xb3213d4`）、`_vfs_getnewfsid`（`0xae37c74`）、
  `_vfs_context_iopolicy_unassigned_0x8000`（`0xae64a2c`）、`_decmpfs_cnode_free`
  （`0xae7de24`）、`_ktriage_record`（`0xb0c4844`）。当时还剩 lck_rw/lck_rw_gate、
  fifo、IORegistryEntry property helper、vnode_getfromfd 等 7 个 stub；随后全部绑定。
- **APFS 剩余 7 个 stub 全部绑定**：`scripts/patch-ios27-apfs-remaining.py` 新增：
  `0x83d6128` → `lck_rw_lock_shared_to_exclusive`（`0xab8aac0`）、`0x83d60e8` →
  `lck_rw_gate_destroy`（`0xab94d1c`）、`0x83d67d8` → `vnode_getfromfd`（`0xae47500`）、
  `0x83cc708` → `fifo_select`（`0xae73f18`）、`0x83cc6f8` → `fifo_ioctl`（`0xae73da0`）、
  `0x83d5948` → `IORegistryEntry::propertyHasValue(const char*, OSObject*)`（`0xb314538`）、
  `0x83d5a88` → `propertyHasValue(const char*, OSObject*, const IORegistryPlane*)`
  （`0xb314898`）。判断依据是 APFS `__auth_stubs` 中每个 GOT 槽对应的 stub 调用者参数，
  以及原版函数邻居顺序；这仍是静态推断，不是运行结果。
- **APFS 静态收尾**：对修正后的 `usblog32` 重新解析 chained fixups 后，APFS 共 4,676 个
  fixup，仍指向 `_unixnu_fileset_unmapped` 的为 0，13 个已知绑定全部匹配。
- **存储与 SHA1 stub 绑定**：`scripts/patch-ios27-storage-effaceable.py` 再重绑 4 个槽：
  IOStorageFamily 的 `0x8319888` → `IOService::Stop_Invoke`（`0xb2f5eb4`）、
  `0x8319890` → `IOService::Start_Invoke`（`0xb2f5db0`）；AppleEffaceableStorage 的
  `0x7f960d8` → `_SHA1Init`（`0xb2f011c`）、`0x7f960e0` → `_SHA1Update`（`0xb2f0234`）。
  Start/Stop 用回复描述符逐字节确认：原版 `0xb2a7e74` 与 native Start 都加载
  `f293d6e6dd766fab0800000000000000`，原版 `0xb2a7f90` 与 native Stop 都加载
  `a59f451c0415e7980800000000000000`。对 `usblog32` 的静态解析显示 IOStorageFamily 和
  AppleEffaceableStorage 的未解析槽均为 0。
- **其他 kext 的剩余 stub（静态）**：基础预链接镜像仍有 153 个未解析槽；APFS 与上述两个
  kext 修完后剩 136 个，其中 AMFI 再修 18 个后剩 118 个。分布：AMFI 17、IOHIDFamily 16、
  AppleARMPlatform 11、IOGPUFamily 11、IOAVFamily 10、IOSurface 9、ApplePMGR 7、
  sandbox 6、AppleARMWatchdogTimer 5、AppleM2ScalerCSCDriver 4、IOMobileGraphicsFamily 4、
  Image4 4、CoreAnalyticsFamily 3、IOCryptoAcceleratorFamily 3、IODARTFamily 2、
  IOHDCPFamily 2、IOReportFamily 2、AppleImage4 1、AppleIISController 1。
  这些计数不代表它们都会在 root mount 前被调用。
- **地址空间修正（重要）**：此前从 native kernel (`mach.development.pong`) 的符号表取了
  `0x7…` 地址并直接写入预链接内核；但预链接镜像把 native 函数重定位到 `0xab…`/`0xb…`
  最终地址。例如 native `csblob_get_entitlements` 的 `0x78b9008` 在预链接镜像中是字符串，
  最终 `_csblob_get_entitlements` 是 `0xb171008`。早期 APFS commpage/5 个导入与 UFS
  存储绑定使用的是最终地址，仍然有效；后续新增的 APFS 剩余 7、存储/SHA1 4、AMFI 15
  曾误用 native 地址。三个补丁脚本现已全部改用预链接最终符号地址（从
  `llvm-nm usblog32/kernel.macho` 核对，别名也已确认），**`usblog21–31` 均不得再上机**；
  正确候选从 `usblog32` 开始。`usblog32` 的 35 个新绑定逐个确认指向最终可执行符号
  （其中 3 个符号为同地址别名：`IOService::resources`/`getResourceService`、
  `_sha1_init`/`_SHA1Init`、`_sha1_loop`/`_SHA1Update`）。
- **根设备选择修复（静态发现）**：从 `usblog14` 的成功 USB 日志看到，NativeUfs 失败后内核
  打印 `Waiting on ... IOMedia ... Content=Apple_HFS` 并最终 `Failed to mount root device`。
  对照 XNU `IOKitBSDInit.cpp` 的 `IOFindBSDRoot`：没有 `root-matching`、`/chosen/boot-uuid`、
  `rd=`/`rootdev=` 时，它会默认匹配 `Apple_HFS`（约 937-959 行）；因此即使 APFS/UFS 修好，
  根卷也不会被选中。OS 卷 UUID 为 `C3A4D926-411E-4365-9855-1B66A5CE0263`（SystemOS 是
  cache，Data 是数据卷）。最初尝试在 args 追加 `rd=uuid boot-uuid=…` 生成 `usblog28/29`，
  但 APFS kext 中没有 `boot-uuid-media` 字符串，这条路径不可靠；仓库的
  `scripts/make-pong-adt-ios27.py --root-match-volume-uuid` 和
  `scripts/check-original-apfs-root-checkpoints.py` 使用的才是标准 `/chosen/root-matching`
  `IOMedia` UUID 匹配。新增 `scripts/patch-ios27-adt-rootmatch.py`：按 ADT 节点格式完整
  解析/重序列化（先验证原树逐字节可还原），只修改 `/chosen/root-matching`，生成带
  `<dict><key>IOProviderClass</key><string>IOMedia</string><key>IOPropertyMatch</key>
  <dict><key>UUID</key><string>C3A4D926-411E-4365-9855-1B66A5CE0263</string></dict></dict>`
  的 ADT。新 ADT 14,888 B、SHA-256 `82c1f0f2…`，payload.json 的 `adt_sha256` 与
  `kernel_args` 已同步；boot args 保持 873 B、`debug=0x14a`，不再含 `rd=`/`boot-uuid=`。
  注：`pong_adt_contract.audit_adt` 对修改前后的 ADT 都报既有的
  `Missing loader property: BNCH`（与本次修改无关）；新增 `root-matching` 已用仓库
  `parse_adt` + `plistlib` 单独验证为正确的 `IOMedia`/`UUID` 字典。
- **AMFI 18 个高置信度绑定（最终地址）**：`scripts/patch-ios27-amfi-imports.py` 绑定
  trust cache runtime/query、`memchr`、csblob getter/setter、entitlements、
  `csblob_register_profile`、developer-mode、csvnode flags、`proc_getcdhash_with_length`
  与 `proc_getexecutablevnode`。关键最终地址：`_check_trust_cache_runtime_for_uuid`
  `0xb15001c`、`_memchr` `0xae0ade0`、`_csblob_get_entitlements` `0xb171008`、
  `_csblob_get_der_entitlements` `0xb17122c`、`_enable_developer_mode` `0xb1514d0`、
  `_disable_developer_mode` `0xb1514dc`、`_csvnode_invalidate_flags` `0xb0d4580`、
  `_proc_getcdhash_with_length` `0xb1126e8`、`_proc_getexecutablevnode` `0xb112b7c`、
  `_csblob_register_profile` `0xb171430`。`csblob_register_profile` 在 native 关闭
  CODE_SIGNING_MONITOR 的构建中返回 0；`0x80c83c8` 映射的是带 length 参数的
  `proc_getcdhash_with_length`，不是 `proc_getcdhash`。对 `usblog32` 的静态解析显示
  AMFI 未解析槽从 35 降到 17，18 个绑定均命中最终符号。其余 17 个 AMFI 目标暂未绑定。
- **Data raw APFS 兼容**：24A446 镜像的 OS/SystemOS/Data 都是 raw APFS（`NXSB` @32），
  但 `PongUfsBlock::start` 只对 `window.name == "OS"` 放行 raw APFS。新增
  `scripts/patch-ios27-raw-apfs-data.py` 把最终 `0xb45794c` 的 `cbnz w0` 改为 NOP，使
  Data 也能走 raw APFS 检查。
- **上机序列**：
  - `usblog15`（patched12 + storage 绑定）：无 USB 端口；之后设备回到 fastboot。
  - `usblog17`（patched14 + storage + raw APFS，保留 `pong_ufs_ready` 恒真）：PAC failure，
    `IORegistryEntry::init+0x1f8` 经 `PongUfsBlock` vtable slot 33 调用 `getProperty`。
  - `usblog18`（+ vtable 链修复）：APFS backtrace panic
    `fileset: original component called an unmapped kernel function from 0xaa45a38`，对应
    APFS GOT `0x83d5ac0` → `_unixnu_fileset_unmapped`。
  - `usblog19`（+ commpage getter 绑定）：上机后超过 10 分钟没有 USBSER/COM、ADB 或
    fastboot 连接，判断又停在 APFS stub panic 且不自动复位；当前手机需要一次物理重启。
  - `usblog20`（+ 5 个 APFS 导入绑定，kernel `7d7c36e0…`，boot image `4ef75cca…`）已生成；
    因手机离线，尚未上机。
  - `usblog21–31`：在 20 基础上加入 APFS 剩余/存储/AMFI/自动复位/ADT root-matching 的
    中间构建，均未被真机启动；因其中新增绑定误用 native `0x7…` 地址（不是预链接最终
    地址），**全部作废，不得上机**。其中 `usblog28/29` 的 `rd=uuid` 参数方案也已被 ADT
    root-matching 取代。
  - `usblog32`（修正后的诊断候选：正确最终地址，APFS 13/13、存储/SHA1 4/4、AMFI 18、
    panic 自动复位、bypass、ADT root-matching、`debug=0x14a`；kernel `f2dc9b71…`、
    payload `383b8e65…`、boot image `32923f31…`）已上机：00:25 第一次启动后 root mount
    成功，随后在 `IOSecureBSDRoot` 的 `OSMetaClass::applyToInstances` `>maxDepth` 处
    panic；panic 自动复位又因 `k60_prime_restart` 在 panic 上下文取 `IORecursiveLock`
    触发嵌套 panic。00:39 runner 又用同一镜像 `usblog32` 启动了第 2 次（`attempts=2`
    耗尽）。COM4 枚举但 `Open` 始终返回 `A device attached to the system is not functioning`
    （GEN_FAILURE），因此没有新的 USB 日志；用户提供了 panic 屏文本。
  - `usblog33`（修正后的非 bypass 候选：从 `usblog32` 恢复 `_pong_ufs_ready` 原始 8 字节；
    kernel `41bdbcf…`、payload `5f4b3745…`、boot image `ae215fee…`）已生成，保留为最终
    候选，尚未入队；由于 `usblog32` 的 bypass 已证明能过 root mount，待 `usblog34`
    验证新修正后再测试非 bypass。
  - `usblog34`（诊断候选：在 `usblog32` 基础上修复 maxDepth + 撤掉自动复位；
    kernel `cf88d576…`、payload `60413698…`、boot image `da5fe390…`、ADT `82c1f0f2…`；
    boot args 873 B、仅 `debug=0x14e`，无 `rd=`/`boot-uuid=`/`rootdev=`）已于 00:43
    上机（`attempts=1`）：**成功通过 `IOSecureBSDRoot`**（maxDepth=64 补丁生效），进入
    `bsd_init` 的 `devfs_kernel_mount`，随后在 APFS lookup 路径触发
    `Gate used is invalid ... @locks.c:2409`。因已撤销自动复位，这次停在 panic 屏，
    没有再次嵌套 panic；COM4 仍枚举但 `Open` 返回 GEN_FAILURE，没有 USB 日志。
  - `usblog35`（诊断候选：在 `usblog34` 基础上把 APFS GOT `0x83d60e0` 从单参数
    `_gate_close` 改绑到两参数 `_lck_rw_gate_close`；kernel `5886be87…`、payload
    `980f6edb…`、boot image `f0bc4251…`、ADT `82c1f0f2…`，boot args 仍为 873 B /
    `debug=0x14e`）已于 00:58 上机（`attempts=1`），取得 **30,333 字节 USB 日志**
    （`work/device-logs/usblog-20261231-005854-792.log`，不入库）。日志显示 OS APFS
    挂载成功（`Got boot device = …/Rave24A446.D93OS@1`、`BSD root: disk3s1`）、
    SystemOS 挂载成功（`PONG DEVELOPMENT: APFS SystemOS union PASS`）、Data 以 rw 挂载到
    `/private/var`；随后 `Pong init: loading helper /pong/init`，被 AMFI 拒绝并 panic。
    **这是当前到达的最远启动阶段。**
  - `usblog36`（诊断候选：在 `usblog35` 基础上把 AMFI MAC ops 表 `0x80c33e8` 的
    `mpo_vnode_check_signature`（0x980）与 `mpo_vnode_check_exec`（0x810）两个运行时
    PAC 指针 store 改成 NOP，使这两个 hook 保持 NULL；kernel `2a19a3fa…`、payload
    `0f56c2a3…`、boot image `47b2cce5…`、ADT `82c1f0f2…`，boot args 仍为 873 B /
    `debug=0x14e`）已生成，**等待手动上机**。
- **usblog32 根挂载成功与 `IOSecureBSDRoot` maxDepth 分析（真机）**：用户提供的 panic
  反汇编栈为 `IOSecureBSDRoot+0x50 → waitForMatchingServiceWithToken+0x2d0 →
  copyExistingServices+0x14c → OSMetaClass::applyToInstancesOfClassName+0xc4 →
  OSMetaClass::applyToInstances+0x1dc → printInstanceCountsEv.cold.1 → panic`。XNU
  `bsd_init.c:1040` 只在 `while (vfs_mountroot())` 成功后调用 `IOSecureBSDRoot`，因此
  **`vfs_mountroot()` 已成功返回，NativeUfs/IOMedia/APFS/`root-matching` 的根挂载链已打通**；
  panic 发生在挂载后的 `IOSecureBSDRoot` 等待 `IOPlatformExpert` 服务时。panic 文本是
  `>maxDepth 0@OSMetaClass.cpp:1118`，但二进制字符串实际为 `">maxDepth @%s:%d"`，没有
  打印 maxDepth 值；日志中的 `0` 只是 panic 附加字段，不能据此断定 `sDeepestClass=0`。
  `applyToInstances` 从 `__ZL13sDeepestClass`（`0xc893500`）读取 `maxDepth`；`usblog34`
  在 `0xb295118` 把 `ldr w26,[x8,#0x500]` 替换为 `mov w26,#0x40`（maxDepth=64），静态
  反汇编已核对；仓库脚本为 `scripts/patch-ios27-osmetaclass-depth.py`。这是绕过深度
  guard 的诊断补丁，**不证明** sDeepestClass 偏小的根因已
  修复；若后续其他服务查询再触发或出现新的 panic，应回到 `OSMetaClass::postModLoad`
  与各 kext 类注册路径查根因。`usblog34` 同时从 `usblog20` 原样恢复了
  `kdp_machine_reboot_type` 的 60 字节（`0xab6dfe4` 处现为 `pacibsp` 原始入口），不再
  启用自动复位 trampoline。
- **usblog34 新 panic 与 APFS gate_close 错配（真机 + 静态）**：`usblog34` 的栈为
  `bsd_init+0xae0 → devfs_kernel_mount+0x58 → kernel_mount+0xe8 → namei+0xc48 →
  lookup+0x248 → VNOP_LOOKUP+0x44 → APFS 0xa9ad444 → APFS 0xa994cb8 → APFS 0xa9ef988 →
  gate_close+0xfc → gate_verify_destroy_panic`；原始 panic 为
  `Gate used is invalid. gate 0xfffffff58f062e00 data 1393233000000 turnstile 0x4a0000
  refs 0 flags 0 @locks.c:2409`。APFS 函数 `0xa9ef85c` 在 0xa9ef954 先通过 stub
  `0xaa7c924`/GOT `0x83d60f0` 调 `lck_rw_gate_init(x0=lock, x1=gate)`，随后在 0xa9ef984
  通过 stub `0xaa7c904`/GOT `0x83d60e0` 再次以 `x0=lock, x1=gate` 调用。原始 Apple
  kernelcache 的 GOT `0x83d60e0` 指向参考函数 `0xabdd624`，该函数从 **x1** 读取 gate
  （两参数的 `lck_rw_gate_close`）；但预链接 map 把 `0xabdd624` 命名为单参数
  `_gate_close` 并绑定到 native `_gate_close`（`0xab95068`），于是 APFS 把 **lock**
  当 gate 传入，触发 invalid gate panic。正确 native 目标是读取 x1 的
  `_lck_rw_gate_close`（`0xab95008`）；`usblog35` 只重绑这个 GOT 槽。相邻槽已核对：
  `0x83d60e8`（参考 `0xabdd25c`，代码同样用 x1）→ `_lck_rw_gate_destroy` `0xab94d1c`，
  `0x83d60f0`（参考 `0xabdd208`）→ `_lck_rw_gate_init` `0xab94cc8`，`0x83d60f8`
  （参考 `0xabdd740`，`mov x0,x1`）→ `_lck_rw_gate_open` `0xab95194`。仓库新增
  `scripts/patch-ios27-apfs-gate-close.py`；根因属于 XnuPrelink 的 reference→native
  pairing 错误，其他引用 `0xabdd624` 的消费者可能受同样影响，后续需审计。
- **usblog35 到达 PID 1 与真实 AMFI 拒绝 `/pong/init`（真机 + 静态）**：USB 日志中
  SystemOS union PASS 后 `PONG APFS: Data mount PASS path=/private/var dev=/dev/disk4s1
  rw=1 bytes=8589934592`，接着 `Pong init: loading helper /pong/init`，然后依次出现：
  `unable to query trust cache: invalid query type: 3`、
  `AMFI: '/pong/init' is adhoc signed.`、
  `AMFI: '/pong/init': unsuitable CT policy 0 for this platform/device, rejecting signature.`、
  `AMFI: code signature validation failed.`、`validation of code signature failed through
  MACF policy: 1`、`check_signature[pid: 1]: error = 1`，最后
  `panic(cpu 0 caller 0xfffffff00922b6a0): "AMFI: attempted to free OSEntitlements without
  invalidation" @OSEntitlements.cpp:299`，回栈为 `cs_blob_cleanup+0xcc →
  ubc_cs_blob_add+0x924 → load_code_signature+0x3a4 → parse_machfile+0x924`。
  `usblog34` 的 keep-first 补丁只保留了 miniamfi 的 **AMFI interface**，真实
  AppleMobileFileIntegrity kext 的 **MAC policy hooks** 仍然注册并执行；这是本次拒绝的
  根因。静态分析定位到 AMFI 运行时构造的 `mac_policy_ops` 表位于 `0x80c33e8`：
  `mpo_vnode_check_signature` 位于偏移 `0x980`，函数为 `0x9210954`，由
  `0x920fbcc-0x920fbdc` 用 `pacia` 后 `str x16,[x8,#0x980]` 写入；
  `mpo_vnode_check_exec` 位于偏移 `0x810`，函数为 `0x92130e0`，由
  `0x920fc80-0x920fc90` 写入。两个槽在原始镜像中为 0；XNU `MAC_CHECK` 会跳过值为 NULL
  的 hook。`usblog36` 通过 NOP 这两个 store 使两个 AMFI hook 保持 NULL，同时保留
  miniamfi 开发接口和 AMFI 其他表项；仓库脚本为
  `scripts/patch-ios27-amfi-hooks.py`。这是启动 bring-up 的安全策略绕过，不是生产修复；
  若后续仍被其他 AMFI hook/launch constraint 拒绝，需要继续定位。
- **panic 自动复位补丁（真机已证明不安全，usblog34 已撤销）**：新增
  `scripts/patch-ios27-panic-autoreset.py`，把 `kdp_machine_reboot_type`（`0xab6dfe4`）
  入口 60 字节替换为 trampoline：`bti c; stp x29,x30,[sp,#-0x10]!; mov x29,sp;
  bl k60_usblog_panic_flush; b k60_usblog_reset_to_fastboot`；`k60_usblog_panic_flush`
 为 `0xae08124`，`k60_usblog_reset_to_fastboot` 为 `0xae093c8`。选这条路是因为
  `IOPlatformExpert::haltRestart` 用认证指针 `braa x16,x17`（x17=`0xba5`）调用
  `PE_halt_restart`，直接写裸函数地址无法通过认证。`usblog22` 起的 payload 内
  `unixnu.toml` 已把 `debug=0x14e` 改为 `debug=0x14a`：去掉 `DB_NMI`，使 arm64 上
  `panicDebugging` 为 FALSE，panic 路径才会调用被替换的 `kdp_machine_reboot_type`。
  该路径在 `usblog32` 上真机触发了嵌套 panic：`k60_prime_restart` 在 panic 上下文调用
  `IOMemoryDescriptor::createMappingInTask → IORecursiveLockLock`，触发
  `Attempt to take mutex ... with preemption disabled @lock_mtx.c:184`，然后又递归进入
  panic。`usblog34` 已把 `kdp_machine_reboot_type` 的 60 字节恢复为原始实现，并改回
  `debug=0x14e`；在找到 panic-safe 的复位实现前不再启用该 trampoline。
- **自动测试与复位说明**：此前曾运行 24h USB 日志捕获（自动重连、每次枚举生成独立日志）
  和 fastboot 队列 runner（读取 `auto-boot-job.json`，在 fastboot 时执行 `fastboot boot`，
  ADB recovery 时先 `adb reboot bootloader`，并按 `attempts` 重试）。用户要求改为直接 USB
  读取后，这两组常驻进程已于 2026-12-31 01:00 左右停止，后续不再自动等待/轮询。历史行为：
  `usblog19/usblog20` 的 `debug=0x14e` 含 `DB_NMI`，panic 后会停在屏幕；`usblog22` 的
  自动复位 trampoline 在 `usblog32` 上触发嵌套 panic；`usblog34` 已恢复原始
  `kdp_machine_reboot_type` 并改回 `debug=0x14e`。`usblog35` 由 runner 启动并成功抓到
  30KB USB 日志；`usblog36` 将改为手动单次 `fastboot boot` 与限时 COM4 读取，不再启动
  常驻任务。

## 2026-12-29 — 单基线合并与 kernel-macos 流程

- 合并方向：`UniXNU-unicorn-1` 提供 SM8475 设备树、硬件组件和构建配方；
  `ios27-unicorn` 提供 iOS 27 defconfig、离线校验、lc13 清单和最新进度。
- 当前树只保留 `ios-27.0.1-24A446`：旧 iPadOS 16/18 profile、defconfig、
  `patches/xnu-ipados18`、`patches/xnu`、`migration/ipados18` 和双基线 workflow 已移除。
- `.github/workflows/kernel-macos.yml` 已重写为 iOS 27 单流程（`workflow_dispatch`，
  `macos-26`）：递归检出 10 个已固定公开提交的 SM8475 驱动镜像 → checkout 固定
  UniXNU `0fc0fc1f...` 与 XnuPrelink `0ac4483f...` → 安装唯一 iOS 27 profile →
  `unixnu defconfig/tree` → 编译 `dts/unicorn.dts` → 以 `XNU_ARCH_STRING=arm64e`
  调 `kits/PongPlatform24/build-kernel.py`。产物上传 `kernel/`、`device-tree/` 和日志。
  可选 `prelink=true` 才构建 RELEASE fileset reference 并执行 `unixnu prelink`；
  默认只编原生开发内核，减少不必要失败。workflow 不下载整包 IPSW、不打包 userdata、
  不访问、刷写或重启手机。
- 驱动子模块：原设备仓的 `.gitmodules` 多数指向自己或已失效的地址，不能直接用于 CI。
  当前用 `andyli386` 的公开镜像与 `zhouzhoublm/pong-ufs`，并按 gitlink 固定提交；
  `NativeRamBlock`（基线 defconfig 关闭且原生路径不调用其构建）和 `PongBootCapture`
  （当前脚本未引用）没有可用公开镜像，未声明为子模块。详见 `drivers/README.md`。
- 离线核对：`python3 scripts/check.py`、`python3 -m compileall -q scripts kits` 通过；
  两个 workflow 通过 YAML 解析（PyYAML）与 Git Bash `bash -n`；用固定的 UniXNU
  `0fc0fc1f` 解析器对合并 profile + `unicorn_ios27_defconfig` 跑通了 `unixnu defconfig`。
  **这些不等于 GitHub runner 上的内核编译成功。**
- 已推送 `main` 提交 `660b9fcfdbf6b8e5549f75d0e39d60de0c4a5bf8`（文档更新为
  `cd824a26c3270018e2d4d3b25c06d53a63392fd5`）。GitHub Actions 实际结果：
  `ios27-check` run **52524720946**、**52526522103** 均成功。
- `kernel-macos` 第一次实跑 run **52524802132**（`prelink=false`）在步骤 14
  “Build iOS 27 Pong kernel”失败，前 13 步（子模块、bootstrap、`unixnu tree`、DTB）
  全部成功。日志显示根因是共享构建配方仍把已移除的 `patches/xnu-ipados18` 链接进
  `tree/patches/xnu`，导致 `build-xnu-ipados18.sh` 的通配模式找不到补丁。修复提交
  `6865de04cb7885e703506d8a8590bb28fb9b544d` 把
  `scripts/build-ipados18-pong-macos.py` 与 kit 内同名配方改为链接
  `patches/xnu-ipados27`，并把报告身份改为 `Pong-iOS-27.0.1-24A446-Darwin25`
  （与 `scripts/wsl-kernel.py` 的验收一致）。`ios27-check` run **52527697980** 成功。
- 修复后的第二次 run **52527786865** 等 `macos-26` runner 满 15 分钟仍未分配到机器，
  被 GitHub 标记为 `cancelled`/失败且没有执行步骤；这不是源码编译失败。随后重新调度
  run **52530573438**，它在约 10 分钟后拿到 runner（`macos-26`，Xcode 26.6），
  步骤 1–13（包括子模块、bootstrap、`unixnu tree`、DTB）全部成功。
- run **52530573438** 的步骤 14 已把
  `patches/xnu-ipados27/0001-pong-darwin25-12377.patch` 应用到 XNU（仅 3 条空白警告），
  随后在 `scripts/prepare-xnu-source.py` 恢复省略的 DriverKit/TrustCache 头文件时被
  GitHub API 匿名限流（`HTTP Error 403: rate limit exceeded`）。修复：在 kernel-macos
  的构建步骤显式传入 `GITHUB_TOKEN`/`GH_TOKEN: ${{ github.token }}`（脚本只发送给
  GitHub 主机；仓库中没有新增或提交任何 token）。`python3 scripts/check.py` 和
  `git apply --check`（对固定 XNU 源码）均通过；这是对下一次 runner 运行的修复，尚待实跑。
- token 修复提交为 `8a1f28f3d0c37bd5291c4c2edc06be588151ab61`，其 `ios27-check`
  run **52533004812** 成功；随后按 `prelink=false` 调度的 run **52533028444**
  等待 `macos-26` 满 15 分钟未分配 runner，被 GitHub 取消（`cancelled`，无步骤执行）。
  给 workflow 增加 runner 选择（默认 `macos-26`，可选 `macos-15`，并发组区分 runner）的
  提交为 `3d72dc65012b262a9a92a9c68ed64baad6752cb3`，`ios27-check` run **52535805431**
  成功。尝试 `macos-15` 的 run **52535831026** 同样在 15 分钟排队后被取消、未执行步骤。
  因此 token 修复后的内核编译结果尚未获得；当前阻塞是 GitHub-hosted macOS runner 容量，
  不是又一个新的源码错误，也不能据此判定编译成功。
- 重新调度后 run **52538739739**（主分支 `05f591cd`，`macos-26`、`prelink=false`）
  于 14:18 UTC 拿到 runner；步骤 1–13 成功，token 修复也通过了
  `prepare-xnu-source.py` 的头文件恢复阶段。随后 XNU 头文件安装、ArmDTPlatform、
  ArmCpu 编译成功，在第 14 步的 `prepare-ipados18-storage.py` 失败：
  `missing IOStorageFamily-323 headers: .../refer/ipados18/IOStorageFamily-323`。
  原因是 iOS 27 feed 固定 `IOStorageFamily-337.100.1`，而继承的 NativeUfs 绑定配方
  明确需要 323 头文件；原 macOS workflow 因此做了双 pin 准备，本合并第一版漏掉了这一步。
  修复提交 `a9d1592e4db5c52372b487af173d353d4386eaec` 在 workflow 中显式检出
  `IOStorageFamily-323` 并校验提交 `1b96f8f04b9dff4dc0277ac43625bf694e62c5aa`
  （仅用于 NativeUfs 绑定头，XNU feed 仍是 337）。
- run **52540838276**（14:25 UTC，`macos-26`、`prelink=false`）已拿到 runner：
  步骤 1–14 成功（包括新加的 `IOStorageFamily-323` 头文件步骤、XNU 补丁和头文件恢复、
  ArmDTPlatform/ArmCpu 编译）。步骤 15 在 `prepare-ipados18-storage.py` 失败，
  缺少 `apple/ipados18-22H374/components/kernelcache.release.ipad7c.decompressed/...`。
  这不是缺一个随便的占位文件：NativeUfs 绑定必须从匹配的 iPhone17,1 **24A446**
  kernelcache 推导 `IOBlockStorageDevice` 绑定，不能拿 iPadOS 18 的旧 kernelcache 充数。
- 随后做了两件事（尚未在 runner 重跑）：
  1. **命名不是唯一问题**：这些脚本确实是从 iPadOS 18 流水线继承、带有旧 22H374/
     iPad7c 默认值的实现，不只是名字难听。已将活动构建链和相关脚本中的显式
     `ipados18` 标识统一改名为 `ios27`：`build-xnu-ios27.sh`、
     `build-ios27-pong-macos.py`、`build-pong-ufs-ios27-macos.py`、
     `prepare-ios27-storage.py`、`prepare-ios27-components.py`、
     `decompress-ios27-kernelcache.py`、`bind-ios27-storage.py` 等；缓存目录改为
     `refer/ios27`（不再是旧名）。同时把 `build-xnu-ios27.sh` 的 fallback 默认
     从 XNU 11417/Darwin 24 改为 XNU 12377/Darwin 25.5；`prepare-ios27-storage.py`
     默认读取 `apple/ios27-24A446/components/kernelcache.release.iphone17.decompressed/
     kernelcache.release.iphone17.decompressed`，报告 `build=24A446`、`darwin=25.5.0`。
  2. workflow 新增从 board URL **按需提取 iPhone17,1 24A446 的 KernelCache 成员**，
     校验 BuildManifest 的版本/构建/产品/设备类后解压到上述新路径；这只取该组件，
     不下载整包 IPSW，也不访问手机。另删除了唯一仍以 `ipados18` 命名的旧 GPU 策略补丁
     及一处指向已删除 `migration/ipados18` 文档的失效引用。
- 仍保留的旧内容边界：`patches/mesa`、`patches/metal2vulkan` 中还有面向 22H374/iOS 16
  的旧 GPU 补丁，`userland/` 中有 `*18` 后缀的运行时文件/符号；它们没有被 kernel-macos
  选中，不能当作 iOS 27 已验证代码。目录/符号层面的 `Pong*`、`*18` ABI 兼容名会在后续
  GPU/用户态移植时再处理，当前先把内核构建链的显式 `ipados18` 名称和旧默认值清干净。
- 本轮改名后的本地静态检查已重跑通过：`scripts/check.py`、`compileall`（scripts/kits/
  userland）、workflow YAML 解析、Git Bash 对全部 9 个脚本级 `.sh` 的 `bash -n`。
  **本地构建进展**：本机已装 `dtc 1.6.1`（WinGet `oss-winget.dtc`）；用本地
  Python 3.12 在 Git Bash 执行 `bash scripts/prepare.sh` 成功，实际编译
  `dts/unicorn.dts` 得 6331 字节 DTB，SHA-256
  `c86af3fff131863b6717e7d67d2be79cf9fba6e1fd8ac0900215df2253c04a6a` 与参考完全一致。
  **WSL 本地构建进展（2026-12-29 晚继续）**：本机已启用 WSL 并把 Ubuntu 24.04
  发行版安装到 `D:\WSL`（`ext4.vhdx` 动态磁盘在 D 盘），WSL 内安装了 git、Python
  3.12、GCC/Clang、CMake、Ninja、dtc 1.7.0、unifdef、lld 等。在 WSL 中：
  checkout 固定 UniXNU `0fc0fc1f`（framework 虽已有 Linux 工具链脚本但
  `/opt/unixnu-linux` 尚未构建）；从已推送仓库克隆（含 10 个固定子模块）；
  `bootstrap-unicorn.sh` 成功重建并校验 SM8475 种子 `a107f6ae…`、安装唯一 iOS 27
  profile、运行 defconfig/fetch/status（继承值审计 9/9 OK）；`unixnu tree` 和
  `dtc` 生成 `.config`、tree 与 `device-tree/hardware.dtb`（摘要与参考一致）。
  本地 `kits/PongPlatform24/build-kernel.py` 已实际把 XNU 12377 解包、应用
  `0001-pong-darwin25-12377.patch`、恢复 DriverKit/TrustCache 头文件并进入
  `make installhdrs`；当前失败点是 WSL 缺 macOS 工具/自定义 Linux 工具链
  （`/opt/unixnu-linux` 不存在，`ditto`、`unifdef` 已装本地兼容工具，
  然后报 `/usr/bin/xcrun: No such file`、`sysctl hw.memsize` 等）。
  因此**本地真实完成的是配置、DTB、bootstrap、源码获取和构建树/XNU 头文件阶段**，
  尚未完成完整内核链接；不能把 DTB/树构建通过写成内核编译通过。
  **WSL 本地适配（CI 成功后继续）**：已把固定 UniXNU 的 `scripts/linux` 构建辅助
  引入设备仓；`build-ios27-pong-macos.py` 在 Linux 上复制该目录到构建树，
  `build-xnu-ios27.sh` 增加 Linux 主机参数（`prepare-xnu.py source/libs`、host
  compiler/mig、内存/CPU 变量、可移植目录复制）；`wsl-kernel.py` 改用实际构建树的
  fakeroot，并去掉不存在的 `pgo_stub.o` 门槛。D 盘 WSL 已配置 5 GiB 内存和 D 盘
  8 GiB swap；`setup-toolchain.py` 已把自定义 clang、cctools、mig、iig、host
  compiler 和 lzfse 安装到 `/opt/unixnu-linux`。随后在 WSL 中执行
  `python3 scripts/wsl-kernel.py --build --jobs 4`（使用当前 iOS27 volume-layout
  的三个 UUID 作为显式输入）成功完成本地 arm64e 开发内核构建：
  `mach.development.pong` = 19,164,344 字节，SHA-256
  `57d0eba707cafa29505befa3907fc641deb199bfd26e5ee8cdcc8fab7905cebd`，
  `PONG_BUILD_RESULT.json` 为 `build_complete=true`、`returncode=0`、profile
  `Pong-iOS-27.0.1-24A446-Darwin25`。构建时还做了仅限本地 WSL 环境的准备：
  preseed `compiler-rt/lib/profile` + Libc 头、链接已提取的 iPhone17,1 24A446
  kernelcache、精确拉取 IOStorageFamily-323（`1b96f8f0`）；这些缓存/补丁不替代
  仓库里的 GitHub pin。Linux 上游 clang 不接受 Apple 的 `__ptrauth` 第四参数
  `"authenticates-null-values"`，本地构建按 `prepare-xnu.py` 的 Linux-only 重写去掉该
  注解（macOS/Xcode/CI 构建不走此改写）。
- 本地构建产物与云端 **52580366107** 的 Xcode 产物字节数/SHA 不同（本地 19,164,344
  字节 / `57d0eba7…`；云端 20,523,552 字节 / `f77f8687…`），属于 Linux 自定义 clang
  与 Xcode 26.6 工具链差异；两者都只证明**原生开发内核可编译**，都没有经过 prelink、
  payload、userdata 打包或真机启动验证。
  上一次 `kernel-macos` 的完整编译仍未通过。最新 run **52552214883**（主分支
  `eb37cf0b`、`macos-26`、`prelink=false`）步骤 1–11 成功，步骤 12 实际从 Apple
  CDN 只提取了 `kernelcache.release.iphone17`（23,406,343 字节）并成功保存；随后因
  `lzfse` 尚未安装而停止（`lzfse is not on PATH`）。CI 步骤已重排为：
   **先安装构建工具（含 lzfse），再准备 IOStorageFamily-323 与 kernelcache，最后
  组装 tree/DTB/编译内核**。这是 workflow 顺序问题，不是 Apple 下载内容不对。
- 重排后的 run **52553128184**（`86f57cea`、`macos-26`）步骤 1–15 全绿，包括
  lzfse/kernelcache 解压；第 16 步到 `prepare-ios27-storage.py` 时又失败：
  `ValueError: Expected one symbol table`。我已下载本地 24A446 kernelcache 检查：
  `kernelcache.release.iphone17.decompressed` 是 77,987,840 字节的 arm64e fileset
  内核，含 305 个 fileset 条目；`com.apple.kernel` 与 `IOStorageFamily` 的
  `LC_SYMTAB` 都存在但 `nsyms=0`，即符号被剥离。旧 iPadOS 18 解析器要求
  `LC_SYMTAB` 有符号，不适用于 24A446。
- 修复方向已实现并在本机用真实的 `reference.o`（由 `macos-15` 的 run
  **52561334909** 失败后上传的工件提供）与本地解压的 24A446 kernelcache 验证：
  `prepare-ios27-storage.py` 改为用 chained-fixup 解码 `IOStorageFamily` 的
  `__DATA_CONST`；用 `IOBlockStorageDevice` 参考对象的 14 个纯虚槽作指纹在
  190 槽候选中唯一匹配（stock vtable `0xfffffff008314d88`，pure-virtual stub
  `0xfffffff00b41c76c`，meta-getter 指令解码得 `gMetaClass=0xfffffff00b978bb0`）。
  `kits/NativePrelink/kc_image.py` 从 UniXNU XnuPrelink 的
  `BSD-2-Clause-Patent` 代码引入；不再要求符号表。arm64e meta-getter 前导
  `hint` 也一并处理。
- 新版 `prepare-ios27-storage.py` 已在本机 WSL 用真实的 `reference.o` 与 24A446
  kernelcache 实际运行通过：输出 `Derived 178 original storage imports from 24A446
  (190 slots)`，并写出 `mac-build/storage-abi/bindings-layout.json`（`build=24A446`）。
  这只证明绑定推导器工作；`NativeUfs` 编译/链接与整个内核 CI 仍需重跑确认。
- run **52567648418**（主分支 `83b0e386`、`macos-26`、`prelink=false`）在 CI 上
  已实际输出 `Derived 178 original storage imports from 24A446 (190 slots)`，证明
  新 storage 绑定推导生效；随后在 `NativeUfs.cpp:12` 失败：
  `fatal error: '../PongProbe.h' file not found`。原因是合并时把 `drivers/` 当成
  只有 submodule，漏掉了原设备仓的普通文件 `drivers/PongProbe.h`（643 字节）。
  已从原归档原样恢复，未改动内容；下一次重跑验证后续编译。
- 恢复 `PongProbe.h` 后又检查了驱动包含关系：`PongPower/PongPower.cpp` 还
  `#include "../PongBootCapture/PongBootCapture.h"`，而原 submodule 没有可用的独立
  仓库。公开的 `QPRS-6/iPadOS18-liuqin` 树在提交
  `2b7aaa3491a52c9544d1f0ea78da5096e52700e3` 提供了该头文件（header-only，
  7840 字节，MIT，上游 NativeMetal contributors），因此已把 `PongBootCapture.h`、
  `LICENSE`、`README.md` 原样放入 `drivers/PongBootCapture/`；这不是 OS 基线，也
  不是 stub，许可证已登记到 `THIRD_PARTY_NOTICES.md`。`NativeRamBlock` 仍不需要
  （defconfig 关闭且原生路径不调用）。
- run **52577418694**（主分支 `3478298`、`macos-26`）实际执行到第 16 步，
  成功通过 storage 绑定、ArmDTPlatform/ArmCpu/NativeUfs 编译与 XNU 编译，最终在链接
  `mach.development.pong.unstripped.noctf` 时失败：`_native_pong_io_map` 未定义，
  被 `k60_usblog.o` 引用。排查发现 NativeUfs 原设备仓 pin 是
  `zhouzhoublm/pong-ufs` 的 `unicorn-usblog-iomap` 分支
  `4508d3e2c8714aafe4865dc4b68952b7ad68222d`（其提交说明正是导出
  `native_pong_io_map` 供 xnu-12377 PONG io_map 路径使用），而我在合并时
  错用了 main 最新 `6d8066ff`。现已恢复原 pin `4508d3e2c...`；下一次重跑验证链接。
- **CI 成功（2026-12-30 02:05 CST / 2026-12-29 18:05 UTC）**：run
  **52580366107**（主分支 `0d2511016c445cdd32fecbb6d11ab21cd6e549a3`、
  `macos-26`、`prelink=false`）全部执行步骤成功：步骤 16 “Build iOS 27 Pong
  kernel (arm64e)” success，步骤 19 上传成功；可选 prelink 步骤按预期跳过。
  已下载 artifact `unicorn-ios27-kernel`（7,564,123 字节）核验：
  `mach.development.pong` = 20,523,552 字节，SHA-256
  `f77f86871a82459f5515e287275cfadb85de9d891964ec3ef98d3276ec00bf5f`；
  `PONG_BUILD_RESULT.json` 为 `build_complete=true`、`returncode=0`、profile
  `Pong-iOS-27.0.1-24A446-Darwin25`；`hardware.dtb` 6331 字节、magic `d00dfeed`。
  这证明**原生 arm64e 开发内核已由云端 GitHub Actions 从推送源码构建成功**；
  不代表 payload、prelink、userdata 或真机启动已验证（`prelink=true` 尚未实跑）。
- 下一次验证方向：单独跑 `prelink=true`（fileset reference + XnuPrelink），再验证
  payload/userdata 与真机；不要把原生内核构建成功写成整机可启动。不能用离线检查
  代替构建证据，也不能把 runner 排队/取消写成编译成功或失败。

| 版本 | 已观察到的结果 | 结论边界 |
|---|---|---|
| lc11 | 冷启动内存映射调整后，先前的 libobjc 崩溃未再出现；随后遇到 pthread 调用绑定问题 | 不是桌面启动成功 |
| lc12 | 修正两处 `_vm_map_page_size` 绑定。真机日志依次出现 `hello`、`Restore environment starting`、创建 system 域、PID 1 退出 | 当前已实测基线 |
| lc13 | 只增加开发版错误日志，内核增量构建成功 | 尚无该版本的启动结果 |

## 避免混用产物

| 对象 | 本次重新计算的 SHA-256 |
|---|---|
| lc12 `boot-ios27.img` | `9257aa46d89aff59866cd8af75f97c1efdc98404422b485ef3e1e227b92e8278` |
| lc13 `mach.development.pong` | `447d43d342e04df7aa9b0e0d262dbccc089bb72a989f821c1cc7d55d727b3c8d` |

原工作区实际 XNU 位于 `build/unicorn/tree/.cache/xnu-work`，不是输出目录下的同名副本。
后者在本次核对时较旧。以下命令从本仓库运行，`WORK` 指向已有工程根目录：

```bash
WORK="$HOME/12s-ios"
XNU="$WORK/build/unicorn/tree/.cache/xnu-work"
python3 scripts/check.py --xnu "$XNU"
sha256sum "$WORK/out-linux/unicorn/ios-27.0.1-24A446/unicorn_ios27/kernel/mach.development.pong"
```

`lc13.json` 记录相对于 XNU 基线的 151 个已跟踪变更及 30 个新增文件的摘要，排除了空临时文件 `type`。脚本会列出缺失、多出或内容不符的路径。它不能证明构建缓存、工具链或二进制完全相同。不要为了通过检查而清理正在开发的源码树。

## 当前问题与下一次验证

lc12 的 PID 1 退出原因是 namespace 7、subcode 1。现有记录将致命断言定位到设置 `kern.hostname` 返回 `EPERM`，尚未确定拒绝发生在哪一层。相邻的其他组件日志不是因果证据。

在已具备对应移植改动的开发树中，先检查诊断补丁状态：

```bash
P="$PWD/patches/lc13-hostname-trace.patch"
git -C "$XNU" apply --reverse --check "$P"
```

成功表示可反向匹配，**不要重复应用**。若失败，在独立副本执行 `git -C "$XNU" apply --check "$P"`；仅正向检查通过且确认基线后，才运行 `git -C "$XNU" apply "$P"`。两向都失败时先人工核对源码版本。

下一次测试先记录内核和镜像摘要，再从脱敏日志中查找 `PONG_HOSTNAME: pid=1 stage=... errno=...`。`oid`、`suser`、`mac`、`handler` 表示观察阶段；进入 handler 不代表已证明根因。补丁不改变授权或错误返回。未看到标记时先确认构建类型、实际加载版本及日志完整性。
