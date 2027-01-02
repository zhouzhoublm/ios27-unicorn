# 12S Pro 测试证据索引

这里保存 Test 35–50 的小体积 JSON 结果与制品报告，供不需要拉取本机
大镜像/日志时复核。每条测试的完整摘要（含日志 SHA-256、计数和下一步）
在对应 `result.json` 中；逐测试叙述在 [`../STATUS.md`](../STATUS.md)。

原始 `console.log`、boot/payload/kernel 二进制、seed 和 Flash 日志仍在本机
`C:\ios27\work\migration-k60\evidence\` 与 `artifacts\` 下，没有提交到仓库：
它们体积大，且可能包含设备特有的日志/二进制内容。

| 测试 | 结果 | 制品报告 | 结论 |
| --- | --- | --- | --- |
| 35 handlerfix | `test35-handlerfix-result.json` | `test35-handlerfix-report.json` | launchd state-handler 修复；重写 userdata 建立当前基线 |
| 36 persona-spawn | `test36-persona-spawn-result.json` | `test36-persona-spawn-report.json` | xpcproxy EPERM 消除；SpringBoard proxyless stdout EROFS |
| 37 mkdir-dev | `test37-mkdir-dev-result.json` | `test37-mkdir-dev-report.json` | `mkdir` 钩子无效；发现 launchd 使用 `mkpath_np → mkdirat` |
| 38 mkdirat-probe | `test38-mkdirat-probe-result.json` | `test38-mkdirat-probe-report.json` | `/dev`、`/dev/console` 可解析；SpringBoard 直接 spawn；新 underflow fatal |
| 39 disable-nfcui | `test39-disable-nfcui-result.json` | `test39-disable-nfcui-report.json` | launchd 存活；SpringBoard running；xpcproxy stdout 目录 EROFS 369 次 |
| 40 xpcproxy-mkdirat | `test40-xpcproxy-mkdirat-result.json` | `test40-xpcproxy-mkdirat-report.json` | xpcproxy 的 stdout 目录 EROFS 归零；SpringBoard 保持 running；新 `open(/dev/console)` EACCES 327 次 |
| 41 devfs-console | `test41-devfs-console-result.json` | `test41-devfs-console-report.json` | `/dev/console` EACCES 归零；SpringBoard、backboardd 与 62 个非 logd 服务 running；只有 logd 连续 SIGTRAP |
| 42 logd-exc | `test42-logd-exc-result.json` | `test42-logd-exc-report.json` | payload-only 将 logd 加入异常转储；捕获 18 次 `brk #1`，离线确认 `BUG IN LIBDISPATCH: Unexpected kernel buffer size` |
| 43 oslog-stream | `test43-oslog-stream-result.json` | `test43-oslog-stream-report.json` | `oslog_stream_size=131072` 生效但 logd 仍崩；检查值为 0，说明断言检查的是 firehose `LOGBUFFERMAP`，不是 oslog stream |
| 44 firehose-real | `test44-firehose-real-result.json` | `test44-firehose-real-report.json` | 真实 arm64e `libfirehose_kernel` 修复 logd；runningboardd/UserEventAgent 因 low-space iopolicy EPERM 退出，runningboardd 三次后 launchd 触发 critical reboot 到 recovery |
| 45 entitlement-allow | `test45-entitlement-allow-result.json` | `test45-entitlement-allow-report.json` | 0644 两项 entitlement allow-list 消除 critical reboot，launchd 全程存活；32 MiB OwnerData ENOSPC 674，UserEventAgent alarm 插件、lsd 等服务重启循环 |
| 46 ownerdata-256m | `test46-ownerdata-256m-result.json` | `test46-ownerdata-256m-report.json` | payload-only 256 MiB seed：两次 boot 均无 COM/VID_1209、0 B，记 INVALID；Test 49/50 进一步定位并修复 APFS CPM 顺序 |
| 47 prevlog | `test47-prevlog-result.json` | `test47-prevlog-report.json` | 0645 prevlog 正常启动但无 K60PREV；回放使用 kprintf，不在 USBLOG 捕获路径 |
| 48 prevlog-printf | `test48-prevlog-printf-result.json` | `test48-prevlog-printf-report.json` | 0646 printf 修复后 L200 出现 `K60PREV none`；手动复位清空上一轮 ramoops，prevlog 不能跨复位取回 |
| 49 usblog-early | `test49-usblog-early-result.json` | `test49-usblog-early-report.json` | 提前 USBLOG 在同次启动捕获：NativeRamBlock 65536 块 start OK；Apple APFS 因 CPM 条目地址不匹配拒绝 disk4 |
| 50 cpm-sorted | `test50-cpm-sorted-result.json` | `test50-cpm-sorted-report.json` | 4 个 CPM 块条目按地址排序后 Apple APFS 接受镜像，OwnerData 挂载成功（65536 块）；ENOSPC 674→1，launchd 稳定；alarm +0x26d0 等服务循环仍在 |

Test 37 的 `mkdir` 钩子和 Test 39 的 `com.apple.NFCUISceneService` 禁用已被后续测试覆盖；Test 50 是当前最新结果。
Test 35 之后所有测试均为不写分区的 `fastboot boot`（42/43/46/50 payload-only，44/45/47/48/49 kernel 改动；Test 46 的两次 256 MiB 启动因无串口记 INVALID）。
