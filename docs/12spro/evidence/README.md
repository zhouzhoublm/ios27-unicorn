# 12S Pro 测试证据索引

这里保存 Test 35–41 的小体积 JSON 结果与制品报告，供不需要拉取本机
大镜像/日志时复核。每条测试的完整摘要（含日志 SHA-256、计数和下一步）
在对应 `result.json` 中；逐测试叙述在 [`../STATUS.md`](../STATUS.md)。

原始 `console.log`、boot/payload/kernel 二进制和 Flash 日志仍在本机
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

Test 37 的 `mkdir` 钩子和 Test 39 的 `com.apple.NFCUISceneService` 禁用
已在后续测试中体现后果；Test 41 是当前最新结果。Test 35 之后所有测试
均为 kernel-only `fastboot boot`，未写分区。
