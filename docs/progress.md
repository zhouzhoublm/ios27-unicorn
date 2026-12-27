# 开发交接：先确认正在测试哪个版本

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

原工作区实际 XNU 位于 `build/unicorn/tree/.cache/xnu-work`，不是输出目录下的同名副本。后者在本次核对时较旧。以下命令从本仓库运行，`WORK` 指向已有工程根目录：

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
