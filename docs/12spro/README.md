# Xiaomi 12S Pro（unicorn）· iOS 27.0.1（24A446）· K60 mainline 迁移

本工作树以 UniXNU K60 mainline（`lwhhz/UniXNU-mondrian`，提交
`d45255cb7d1531e26263ef132f99fe7ec3337aa6`）为基线，目标是在
**Xiaomi 12S Pro（unicorn，SM8475）** 上启动 iOS 27.0.1 / 24A446。
它不是旧 `ios27-unicorn` 的 iPadOS 18 / darwin24 路线，也不是
`UniXNU-unicorn-1` 的旧设备树。

本目录记录当前 12S Pro 迁移进度、测试证据和后续步骤。完整逐条测试记录在
[`STATUS.md`](STATUS.md)，K60 主线复核在
[`UNIXNU-MONDRIAN-REVIEW.md`](UNIXNU-MONDRIAN-REVIEW.md)，
本地清理记录在 [`CLEANUP-20270102.md`](CLEANUP-20270102.md)。

## 当前结论（2027-01-02，Test 50）

- **测试方式**：Test 35 之后所有测试均为不写分区的 `fastboot boot`；其中 42/43/46/50 为 payload-only（Test 46 使用 256 MiB seed 但两次无串口，记 INVALID；Test 50 复用 Test 49 诊断内核，仅重建 payload/boot），44/45/47/48/49 为 kernel 改动测试（payload 随内核重建；Test 49 也使用 256 MiB seed）。当前 userdata 基线仍是 Test 35 handlerfix（SHA-256 `f6bcb518…`），没有新的 userdata 写入。
- **基础稳定性**：Test 50 中 launchd 全程存活（`pid 1 exited` 0、无 critical-process reboot），logd 零崩溃；SpringBoard 在 L1985 running、backboardd 在 L2113 running；K60ENT allow-list 与 firehose 正常。
- **OwnerData 容量修复**：Test 45 的 32 MiB seed 已耗尽（ENOSPC 674）。本地生成的 256 MiB seed 最初被 Apple APFS 拒绝：Test 49 用提前 USBLOG 捕获到 `disk4 unexpected checkpoint map entry address`（如 0x50/0x4e），因为 mkapfs/Linux-APFS 写出的 checkpoint map 条目未按数据区地址排序。对 4 个 CPM 块（块 1/3/5/7）条目按 `cpm_paddr` 排序并重算 Fletcher-64 后，Test 50 中 Apple APFS 接受镜像并挂载 `OwnerData`（65,536×4 KiB），ENOSPC 降至 **1**（末尾仅剩 1,451 空闲块）。排序前后 199 项文件树完全一致，`apfsck` 0。仓库脚本为 `scripts/k60-sort-apfs-checkpoint-maps.py`。
- **仍存在的服务循环**：`com.apple.alarm` 插件仍以 +0x26d0 陷阱循环，至少 11 个 UserEventAgent PID 留下异常记录（8 条 UserEventAgent-System EXITED 标签；异常 type 0x6/0x1 与 0xa/0x5600001）。lsd 退出 4 次、containermanagerd 10、containermanagerd.system 12、MobileFileIntegrity 10、mobile.lockdown 9、biomed 7；Process 崩溃为 lockdownd 与 pkd。Test 50 的计数受诊断内核和固定采集窗口影响，但这些循环在 ENOSPC 已基本消失后仍存在。
- **诊断内核限制**：Test 49/50 内核包含 0645–0647、提前 USBLOG、30 秒等待、Data 盘失败不 panic、prevlog 与 NativeRamBlock printf 插桩，不是最终干净内核；后续需要在 256 MiB CPM-sorted seed 上做干净内核验证。
- **尚未移植/验证的硬件层**：Unicorn 显示（panel/DSI/backlight）、FocalTech FTS 触摸、板级 GPU/DPU/SMMU/时钟、物理按键、电池、BT/WiFi、音频。没有可见桌面/UI 验证前不要声称已完成。

## 最近测试

| 测试 | 关键改动 | 结果 |
| --- | --- | --- |
| Test 35 | launchd duplicate-WILL_SPAWN handler 修复（OS handlerfix 基线） | WILL_SPAWN/out-of-order fatal 消失；xpcproxy EPERM 仍存在；随后重写 userdata 作为当前基线 |
| Test 36 | 0638：pid 1 跳过 `PERSONA_MGMT_ENTITLEMENT` 检查 | 64 个 xpcproxy spawn 全部成功；SpringBoard proxyless stdout `/dev/console` EROFS（K60 pitfall #94） |
| Test 37 | 0639：拦截 pid 1 `mkdir("/dev")` | 钩子未触发（launchd 实际调用 `_mkpath_np → mkdirat`）；error-30 fatal 仍在 |
| Test 38 | 0640：改为拦截 pid 1 `mkdirat("/dev")`，仅当 `/dev` 可解析时返回 EEXIST | `/dev`、`/dev/console` lookup 均为 0；SpringBoard 直接 spawn；旧 error-30 消失；新 activation-count underflow（NFCUISceneService） |
| Test 39 | 0641：内核 disabled list 禁用 `com.apple.NFCUISceneService` | launchd 全程存活；SpringBoard 到达 running；TextInput.kbd 运行；369 次 xpcproxy stdout 目录 EROFS |
| Test 40 | 0642：将 `mkdirat("/dev")` EEXIST 扩展到非 pid 1（xpcproxy） | stdout 目录错误 0；24 个服务 running；SpringBoard 保持 running；新出现 327 次 `open(/dev/console)` EACCES |
| Test 41 | 0643：devfs console 节点 `0622 → 0666` | 所有 stdout 错误归零；SpringBoard 保持 running；backboardd 等 62 个非 logd 服务 running；只有 logd 连续 18 次 `SIGTRAP` 崩溃，launchd 仍存活 |
| Test 42 | payload-only：`sheng-exc-name` 加入 logd | 捕获 logd `brk #1`；离线确认 libdispatch 报 `Unexpected kernel buffer size`；启动时 oslog stream 仅 8 KiB，下一步假设指向 oslog stream |
| Test 43 | payload-only：`oslog_stream_size=131072` | stream 生效（L48）但 logd 仍崩；陷阱检查值为 0，指向 firehose `LOGBUFFERMAP`，排除 oslog stream 假设 |
| Test 44 | 真实 arm64e `libfirehose_kernel`（替换五符号 stub） | logd 修复并稳定；UserEventAgent/runningboardd 因 low-space iopolicy EPERM 自杀，runningboardd 三次后 launchd 触发 critical reboot 到 recovery |
| Test 45 | 0644：`k60_entitlement_allow=1` 两项 entitlement allow-list | critical reboot 消失、launchd 全程存活、logd 无崩溃；32 MiB OwnerData ENOSPC 674，UserEventAgent alarm 插件、lsd 等服务重启循环 |
| Test 46 | payload-only：本地生成 256 MiB OwnerData seed | 两次 boot 均无 COM/VID_1209、0 B，记 INVALID；随后 Test 49 定位到 CPM 条目顺序被 APFS 拒绝 |
| Test 47 | 诊断内核：0645 prevlog ramoops 回放 | 正常到 userland，但 K60PREV=0；回放用了 kprintf，不在 USBLOG 捕获路径 |
| Test 48 | 诊断内核：0646 改用 printf | L200 出现 `K60PREV none`；手动复位清掉上一轮 ramoops，prevlog 跨复位不可行 |
| Test 49 | 诊断内核：提前 USBLOG + Data 盘失败不 panic + NativeRamBlock printf | NativeRamBlock 65536 块 start OK；Apple APFS 4 次 checkpoint map 地址不匹配，disk4 无有效 checkpoint |
| Test 50 | payload-only：CPM 条目排序的 256 MiB seed（复用 Test 49 诊断内核） | Apple APFS 接受并挂载 OwnerData；ENOSPC 674→1，launchd 稳定；alarm +0x26d0 等服务循环仍在 |

每项测试的哈希、计数、栈与完整 `result.json` 在
[`evidence/`](evidence/README.md)，完整叙述在 [`STATUS.md`](STATUS.md)。

## 下一步

1. **UserEventAgent/com.apple.alarm 与其他服务循环（当前首要 userland 阻塞）**：Test 50 仍有至少 11 个 UserEventAgent PID 命中 alarm 插件 +0x26d0；lsd、containermanagerd、MobileFileIntegrity、mobile.lockdown、biomed 仍退出。先离线反汇编插件 +0x26d0 与调用栈，必要时把 lsd 加入 `sheng-exc-name` 获取异常信息。
2. **Data 容量余量与干净内核**：256 MiB seed 在 Test 50 末尾只剩 1,451 空闲块并出现 1 次 ENOSPC，考虑 512 MiB 的 CPM-sorted seed；Test 49/50 内核含诊断改动（提前 USBLOG、30 秒等待、软失败、prevlog、NativeRamBlock printf），需要在 CPM-sorted seed 上做一次干净内核的构建与启动验证。
3. **Unicorn 硬件栈**：显示（panel/DSI/backlight）、FocalTech FTS 触摸、GPU/DPU/SMMU/时钟、按键、电池、BT/WiFi、音频尚未移植；没有可见桌面/UI 验证前不要声称已完成。
4. **保留有效修复**：保留 0640–0644、真实 libfirehose、0646 printf、0647 单次启动保护；0639 仅为历史。256 MiB seed 的 CPM 排序脚本已进仓库，raw seed 不提交。

## 与上游的关系

- `README.md` 下半部分仍是 K60 mainline 的原始说明；其中 K60 的
  “稳定锁屏/桌面”状态不代表 12S Pro。
- 当前 `patches/xnu-12377/series` 新增到 0647（含 0626–0647）；其中 0639 是已被
  Test 38 证明无效的 `mkdir` 尝试，仅保留作历史记录；0644 是 opt-in entitlement
  allow-list；0645–0647 是 prevlog/printf/USBLOG 单次启动诊断补丁。真实
  `libfirehose_kernel` 来自 libdispatch-4941bbbe 的 `firehose_buffer.c`（arm64e），
  在构建输出目录替换五符号 stub，不提交二进制到仓库。
- 256 MiB OwnerData seed 的 CPM 排序修复由 `scripts/k60-sort-apfs-checkpoint-maps.py`
  提供；生成物（raw seed/镜像）不提交，仓库 seed 保持原始 32 MiB。
- K60 mainline 仓库没有 12S Pro 设备代码，也没有实现 pitfall #94 的
  去 std-key 修复；详见 K60 主线复核文档。
