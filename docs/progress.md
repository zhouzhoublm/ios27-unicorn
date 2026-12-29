# 开发交接：先确认正在测试哪个版本

本页是合并后仓库的**最新状态**（2026-12-29 整理）。设备仓来自
`zhouzhoublm/UniXNU-unicorn-1`，本页与 lc13 资料来自 `zhouzhoublm/ios27-unicorn`。
当前只保留 iOS 27.0.1 / 24A446 基线；更早的 iPadOS 18 → iOS 27 过程记录见
[progress-iphone-ios27.md](progress-iphone-ios27.md)（截至 2026-12-22）。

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
- 修复后的新 run **52540838276**（14:25 UTC，`macos-26`、`prelink=false`）在最后核对时
  为 `queued`；`ios27-check` run **52538741149** 对 `05f591cd` 成功，修复提交的检查
  随 push 触发。下一步仍是拿到 runner 并核对 `PONG_BUILD_RESULT.json`、`build-*.log`
  和上传的 `mach.development.pong`，原生内核绿后再单独验证 `prelink=true`。不能用
  离线检查代替构建证据，也不能把 runner 排队/取消写成编译失败或成功。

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
