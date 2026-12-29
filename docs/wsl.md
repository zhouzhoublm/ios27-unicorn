# WSL 2 本地内核构建（Ubuntu 24.04）

本页对应已有的小米 12S Pro 开发工作区。合并后的 `scripts/wsl-kernel.py` 是
`ios27-unicorn` 原入口的适配版：它**依赖已有设备工程、适配后的 XNU、工具链、SDK
和已解析配置**，不会从空目录变出完整构建环境。仅克隆本仓库还不能编译完整内核。

## 1. 检查输入

在 PowerShell 运行 `wsl -d Ubuntu-24.04`，使用有权读写原工程的用户。以下命令在仓库根目录用 Bash 运行：

```bash
export WORK="$HOME/12s-ios"   # 已有工程根目录，不是本仓库目录
export TC=/opt/unixnu-linux
python3 scripts/wsl-kernel.py
python3 scripts/check.py --xnu "$WORK/build/unicorn/tree/.cache/xnu-work"
```

首条命令只预检；第二条按 lc13 指纹比对。后续开发者自行改过代码时出现指纹差异属正常现象，
应先核对差异来源，绝不能为了通过检查而清理或重置工作树。

| 相对 WORK 的位置 | 作用 |
|---|---|
| `UniXNU-unicorn-local` | 已有设备工程（克隆/合并后的本仓库通常放在这里）；`local.toml` 的 `pong_build.tree` 必须指向实际编译树 |
| `build/unicorn/tree` | 增量对象和实际 XNU 源码所在位置；不要误用输出目录里的源码副本 |
| `out-linux/unicorn/ios-27.0.1-24A446/unicorn_ios27` | 下文称 OUT，含 `.config`、`device-tree/hardware.dtb`、共享 `tree` 和 SDK 缓存 |

预检会检查 XNU 提交、DTB 摘要、clang、主机工具、已有配置与报告。工具链使用
`CommandLineTools` 和 `XcodeDefault.xctoolchain`，目标为 arm64e；SDK 版本和编译目标是
原工具链的兼容参数，不等于系统版本。`wsl-kernel.py` 目前按原工作区约定查找
`WORK/UniXNU-unicorn-local`，如果已有目录名字不同，请先备份并改用该约定路径，或调整
本机入口后再运行。

## 2. 显式启动增量编译

```bash
python3 scripts/wsl-kernel.py --build --jobs 4
```

脚本默认从上一份成功且匹配当前树的报告读取三个卷 UUID。首次运行、重建过卷或切换布局时，
从当前卷布局**同时**导出：

- `XNU_OWNER_ROOT_VOLUME_UUID`（OS）
- `XNU_OWNER_CACHE_VOLUME_UUID`（SystemOS）
- `XNU_OWNER_DATA_VOLUME_UUID`（Data）

不要提交这些值，不要沿用别人的报告，也不要把 defconfig 直接改名成 `.config`。

编译入口是设备工程的 `kits/PongPlatform24/build-kernel.py`，传入共享树、最终 `.config`、
DTB、并行数和独立产物目录。脚本会更新现有编译缓存和共享树里的内核副本；先备份有价值
修改，勿并行构建。每次输出到 `OUT/runs/时间戳-随机后缀/`，不会覆盖原 `OUT/kernel`
的基线报告。内存或时间不足时降到 `--jobs 2`。

## 3. 验收和排错

- 先看本次目录的 `build.log`，再核对 `PONG_BUILD_RESULT.json` 的
  `build_complete`、`returncode`、`profile` 和 `tree`。只有命令成功、报告匹配且
  `mach.development.pong` 非空时才打印新内核 SHA-256。
- 如果缺少 SDK、驱动、主机工具、已合并配置或组件，请停止并恢复本地依赖；
  预检不能覆盖外部构建器的全部依赖。
- 历史 lc13 摘要见 [开发交接](progress.md)。已有脚本中的 Windows USB 日志工具
  不属于编译流程，旧的 `patch-usblog-*` 为历史路径下的人工实验，不要批量执行。
- 输出只是开发内核，**不是预链接镜像，也不会打包、刷写或重启设备**。
  预链接、payload、userdata 和启动镜像在独立步骤里验证；不要跳过它们的检查。
- 本仓库合并后，内核补丁系列只有 `patches/xnu-ipados27/series`。`patches/lc13-hostname-trace.patch`
  是可选诊断补丁：在本地 XNU 树中先 `git -C "$XNU" apply --reverse --check "$P"`；
  成功表示已应用，不要重复应用；两向都失败时先人工核对版本。
