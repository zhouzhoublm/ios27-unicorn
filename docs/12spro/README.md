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

## 当前结论（2027-01-02，Test 45）

- **测试方式**：Test 35 之后所有测试均为不写分区的 `fastboot boot`；其中
  42/43 为 payload-only，45 为 kernel-only。当前设备基线仍是 Test 35
  handlerfix（userdata SHA-256 `f6bcb518…`）。没有写 userdata 以外的任何分区。
- **launchd 与稳定性**：Test 45 中 launchd 全程存活（`pid 1 exited` 0、
  underflow 0），无 critical-process reboot，系统在 360 秒采集结束仍正常运行。
  Test 44 引入的真实 arm64e `libfirehose_kernel` 修复了 logd；Test 45 中 logd
  零崩溃并持续写日志，`logd_helper` 在 L2246 到达 running。
- **Test 45 关键改动**：`0644` 在 `IOTaskHasEntitlement()` 加入
  `k60_entitlement_allow=1` 开关，仅放行
  `com.apple.private.vfs.allow-low-space-writes` 和
  `com.apple.private.persona-mgmt`。启动日志 L225 出现
  `K60ENT allow-list active (amfi present)`，low-space iopolicy EPERM 为 0，
  `runningboardd` 保持 running（L2196），不再触发 launchd critical reboot。
- **当前主要阻塞（Data 容量）**：`OwnerData` 是 32 MiB 的内存 APFS 容器
  （8192×4 KiB），已接近满；Test 45 有 674 次 ENOSPC，结束时空闲块低于 100。
  服务因此反复崩溃/重启：UserEventAgent-System 退出 13 次，陷阱位于
  `/System/Library/UserEventPlugins/com.apple.alarm.plugin/com.apple.alarm`
  `+0x26d0`（`brk #1`）；lsd 退出 7 次；containermanagerd 20、
  containermanagerd.system 19、MobileFileIntegrity/amfid 14、
  mobile.lockdown 10、biomed 9。backboardd 在 L7224 崩溃一次后以 pid 181
  在 L7268 重新 running。
- **Test 45 关键计数**：314 SPAWNED、191 EXITED、316 SOURCE_ATTACH、
  314 INIT、317 条 running 行（可解析 285 条、172 个唯一标签）；
  SpringBoard 在 L1999 running（INIT L2000，直接 spawn L900）。
  3 条 `Process[]` 崩溃（UserEventAgent ×2、lsd ×1）、45 条 `has crashed`；
  仅 1 条非致命 assertion（+202956，L1056）。无 stdout 错误。
- **尚未移植/验证的硬件层**：Unicorn 显示（panel/DSI/backlight）、
  FocalTech FTS 触摸、板级 GPU/DPU/SMMU/时钟、物理按键、电池、
  BT/WiFi、音频。K60 mainline 的硬件参数和驱动不能整体照搬到 12S Pro。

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

每项测试的哈希、计数、栈与完整 `result.json` 在
[`evidence/`](evidence/README.md)，完整叙述在 [`STATUS.md`](STATUS.md)。

## 下一步

1. **Data 卷容量（当前首要阻塞）**：`disk5/OwnerData` 是 32 MiB 内存 APFS
   seed；Test 45 已接近满，导致 674 次 ENOSPC 和广泛服务重启。下一步评估
   增大 OwnerData seed（仓库已提到 `seed-data-grow` 需要 macOS `hdiutil`）
   或减少 Data 写入。若改动 userdata 需重新获得明确批准；改 payload seed
   可能只涉及 boot/payload。
2. **崩溃循环**：在 Data 容量修复后复测 UserEventAgent-System（alarm 插件
   `+0x26d0`）与 lsd；若仍崩，可把 lsd 加入 `sheng-exc-name` 获取异常栈。
   backboardd 在 Test 45 也崩溃过一次（随后恢复）。
3. **Unicorn 硬件栈**：显示（panel/DSI/backlight）、FocalTech FTS 触摸、
   GPU/DPU/SMMU/时钟、按键、电池、BT/WiFi、音频尚未移植；没有可见桌面/UI
   验证前不要声称已完成。
4. **保留有效补丁**：保留 0640–0644 与真实 firehose 库；0639 仅为历史记录。

## 与上游的关系

- `README.md` 下半部分仍是 K60 mainline 的原始说明；其中 K60 的
  “稳定锁屏/桌面”状态不代表 12S Pro。
- 当前 `patches/xnu-12377/series` 新增到 0644（含 0626–0644）；
  其中 0639 是已被 Test 38 证明无效的 `mkdir` 尝试，仅保留作历史记录。
  0644 是 opt-in entitlement allow-list。真实 `libfirehose_kernel` 来自
  libdispatch-4941bbbe 的 `firehose_buffer.c`（arm64e），在构建输出目录
  替换五符号 stub，不提交二进制到仓库。
- K60 mainline 仓库没有 12S Pro 设备代码，也没有实现 pitfall #94 的
  去 std-key 修复；详见 K60 主线复核文档。
