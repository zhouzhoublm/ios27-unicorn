# WSL 2 本地内核构建（Ubuntu 24.04）

本页对应已有的小米 12S Pro 开发工作区。仓库里的 `scripts/wsl-kernel.py` 将本机临时构建命令整理为可重复运行的入口。它不需要原来的临时脚本，但**依赖已有的设备工程、适配后的 XNU、工具链、SDK 和已解析配置**。新电脑请先读[从零准备基线](reproduce.md)，仅克隆本仓库还不能编译完整内核。

## 1. 进入 Linux 并检查输入

在 PowerShell 运行 `wsl -d Ubuntu-24.04`，使用有权读写原工程的用户。以下命令在仓库根目录用 Bash 运行：

```bash
export WORK="$HOME/12s-ios"  # 改为已有工程根目录，而不是本仓库目录
export TC=/opt/unixnu-linux
python3 scripts/wsl-kernel.py
python3 scripts/check.py --xnu "$WORK/build/unicorn/tree/.cache/xnu-work"
```

首条 Python 命令不编译、不修改工作树；第二条按 lc13 指纹比对，后续自行改过代码时出现差异属正常现象，需核对差异来源。

| 相对 WORK 的位置 | 作用 |
|---|---|
| `UniXNU-unicorn-local` | 现有设备工程；`local.toml` 中的 `pong_build.tree` 必须指向实际编译树 |
| `build/unicorn/tree` | 增量对象和实际 XNU 源码所在位置，不能误用输出目录的源码副本 |
| `out-linux/unicorn/ios-27.0.1-24A446/unicorn_ios27` | 下文称 OUT，含 `.config`、`device-tree/hardware.dtb`、共享 `tree` 和 SDK 缓存 |

预检核对 XNU 提交、设备树摘要、clang、主机工具和已有配置。工具链走 `CommandLineTools` 与 `XcodeDefault.xctoolchain`，目标为 arm64e。SDK 版本和编译目标是原工具链的兼容参数，不等于系统版本。

## 2. 显式启动增量编译

```bash
python3 scripts/wsl-kernel.py --build --jobs 4
```

脚本先读取当前工作区三个卷的 UUID，默认来自上一份成功且匹配当前树的构建报告。首次运行、重建过卷或切换布局时，应从当前卷布局**同时**导出 `XNU_OWNER_ROOT_VOLUME_UUID`、`XNU_OWNER_CACHE_VOLUME_UUID` 和 `XNU_OWNER_DATA_VOLUME_UUID`，分别对应 OS、SystemOS 和 Data。不要提交这些值，也不要沿用别人的报告。

编译入口为设备工程内的 `kits/PongPlatform24/build-kernel.py`，传入共享树、最终 `.config`、DTB、并行数和独立产物目录。脚本会更新现有编译缓存与共享树内的内核副本；请先备份有价值的修改，勿并行构建。每次输出放到 `OUT/runs/时间戳-随机后缀/`，不会覆盖原 `OUT/kernel` 的基线报告。内存不足时降到 `--jobs 2`。

## 3. 验收和排错

- 先看本次目录的 `build.log`，再核对 `PONG_BUILD_RESULT.json` 中的 `build_complete`、`returncode`、`profile` 和 `tree`。只有命令成功、报告匹配且 `mach.development.pong` 非空时才打印新内核 SHA-256。
- 如果缺少 SDK、驱动、主机工具、已合并配置或组件，停止并恢复本地构建依赖；不要把 defconfig 直接改名成 `.config`。预检不能覆盖外部构建器的全部依赖。
- 历史 lc13 的摘要见[开发交接](progress.md)。新脚本本次已在原工作区执行预检，未重新运行编译。已有脚本中的 Windows USB 日志工具不属于编译流程，旧的 `patch-usblog-*` 为历史路径下的人工实验，不要批量执行。
- 输出仅为开发内核，不是预链接镜像，也不会打包、刷写或重启设备。完整独立构建仍需补齐设备工程和交叉工具链的可分发来源。
