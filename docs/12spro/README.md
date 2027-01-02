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

## 当前结论（2027-01-02，Test 41）

- **测试方式**：全部为 kernel-only `fastboot boot`。Test 35 之后没有再次
  写 userdata；当前设备基线仍是 Test 35 handlerfix（userdata SHA-256
  `f6bcb518…`）。没有写 userdata 以外的任何分区。
- **launchd**：Test 39–41 中全程存活，`pid 1 exited` 0、activation-count
  underflow 0。
- **SpringBoard**：pid 30，经 launchd 直接 spawn
  （`.../SpringBoard.app/SpringBoard`）后到达 `service state: running`、
  `INIT code=0`；**backboardd 也在 L2392 到达 running**。
- **Test 41 关键计数**：`K60-MKDIRAT-DEV` 159（其中 `xpcproxy=1` 155）；
  K60-SPAWN 183 / xpcproxy 83；80 SPAWNED、18 EXITED、83 SOURCE_ATTACH、
  85 INIT；85 条 `service state: running` 解析出 63 个唯一标签
  （除 logd 外 62 个服务，含 SpringBoard、backboardd、tccd、runningboardd）。
  所有 stdout 错误均为 0：无 `Unable to create stdout directory`、
  无 `Unable to open stdout path`、无 `Permission denied`、无
  `Service could not initialize`。
- **当前阻塞**：只有 `logd` 退出：连续 18 次 `SIGTRAP`
  （`Process[110] crashed: logd. Too many corpses being created.`，L2961），
  被 launchd 指数限速到 128 秒并启用 panic-on-crash。串口日志没有崩溃栈，
  需要异常/backtrace 诊断后决定是修复 logd 的依赖还是采用其他验证路线。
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

每项测试的哈希、计数、栈与完整 `result.json` 在
[`evidence/`](evidence/README.md)，完整叙述在 [`STATUS.md`](STATUS.md)。

## 下一步

1. **logd 崩溃诊断（下一 kernel-only 候选）**：先取得 logd 的
   `SIGTRAP` 原因/backtrace（扩展 0608–0610 的异常转储到 logd，或其它
   core/异常捕获路径），不要先盲目禁用 logd；同时核查 logd 依赖的
   日志存储目录或 `/dev/oslog`。另可用一次受控的禁用 logd 实验判断其
   是否为当前必经路径。
2. **Unicorn 硬件栈**：SpringBoard/backboardd 与 62 个其它服务已 running，
   但 Unicorn 显示（panel/DSI/backlight）、FocalTech FTS 触摸、板级
   GPU/DPU/SMMU/时钟、按键、电池和 BT/WiFi 仍未移植；现在显示栈至少与
   logd 同等重要，且不能整体照搬 K60 硬件参数/驱动。
3. **文档正解（K60 pitfall #94，仍可选）**：从 launchd cache / 相关服务 plist
   删除 `StandardOutPath`、`StandardErrorPath=/dev/console`，然后重建
   OS manifest、root-policies 和 userdata。该路线需要再次只写 userdata 的
   明确批准；离线已准备一个同尺寸的清理版 cache 候选（未写进 OS 镜像）。

## 与上游的关系

- `README.md` 下半部分仍是 K60 mainline 的原始说明；其中 K60 的
  “稳定锁屏/桌面”状态不代表 12S Pro。
- 当前 `patches/xnu-12377/series` 新增到 0643（含 0626–0643）；
  其中 0639 是已被 Test 38 证明无效的 `mkdir` 尝试，仅保留作历史记录。
- K60 mainline 仓库没有 12S Pro 设备代码，也没有实现 pitfall #94 的
  去 std-key 修复；详见 K60 主线复核文档。
