# 从零准备 iOS 27 开发基线

本页对应合并后的 `ios27-unicorn`。在新环境里能复现的是**配置、补丁清单和设备树校验**；
完整内核编译还需要本地已有的 Pong 硬件源码、交叉工具链、SDK 和 Apple 系统输入，见文末。

## 1. 基础工具与克隆

以 Ubuntu 24.04 / WSL 2 为例：

```bash
sudo apt update
sudo apt install git python3 python3-venv device-tree-compiler
git clone --single-branch --branch main https://github.com/zhouzhoublm/ios27-unicorn.git
cd ios27-unicorn
python3 --version
dtc --version
python3 scripts/check.py
bash scripts/prepare.sh
```

要求 Python ≥ 3.11。`check.py` 只使用标准库、不联网，也不修改设备或源码树。

`scripts/prepare.sh` 在 `out/unicorn-ios27-24A446/` 写入：

- `hardware.dtb`（`dts/unicorn.dts` 引用同目录的 `dts/sm8475.dtsi`）；
- `board.toml`、`feeds.toml`；
- 两个 iOS 27 defconfig 与 OS profile 快照。

当前 `dts/unicorn.dts` 的参考 SHA-256 为
`f05f191f0f522cb9c6c02be7032600f0391ab8f2c552e52d9a8f263f0bbcb1a6`。
dtc **1.6.1** 与 Ubuntu 24.04 的 **1.7.0** 都产出 6554 字节的同一摘要；
CI（`ios27-check`）和当前启动镜像都使用这个 DTB。更早的 `ios27-unicorn` 树上曾记录
6331 字节的 `c86af3ff…`，那是旧 DTS 树的值，`scripts/wsl-kernel.py` 同时兼容旧树。
若不一致，先比较 dtc 版本与 DTS，
不要直接替换参考值。**`unicorn_ios27_ci_defconfig` 只供编译验证，不能代替本地配置或
最终 `.config`；卷 UUID 必须来自当前生成的卷布局。**

## 2. 获取并验证 iOS 27 固件

输入是 iPhone17,1 的 iOS 27.0.1 / 24A446 restore，不是给手机刷 IPSW：

```bash
mkdir -p inputs
url=$(python3 -c 'import json; print(json.load(open("manifests/resources.json", encoding="utf-8"))["firmware"][0]["url"])')
curl -fL -C - -o "inputs/${url##*/}" "$url"
python3 scripts/check.py --ipsw
```

已记录的 URL、长度（12,314,583,077 字节）和 SHA-256 在
[manifests/resources.json](../manifests/resources.json) 与
[OS profile](../os-profiles/ios-27.0.1-24A446/profile.toml)。下载地址和历史校验值
来自已有配置；本次合并未重新下载整包。已有文件可用 `--root /含 inputs 的目录`。
地址失效时按产品号和构建号重新查找；长度或哈希不符就停止，不要混用其他版本。

## 3. 固定源码

```bash
python3 scripts/sources.py           # 只显示来源与提交
python3 scripts/sources.py --fetch   # 下载到 out/sources/
```

脚本分别检出 UniXNU、XNU、libplatform、libdispatch、AvailabilityVersions、
IOStorageFamily。`sm8475` 在 `feeds.toml` 中是仓库内的 SoC seed 来源，不参与远程拉取。
固定 XNU 是 `xnu-12377.121.6` / `ac9718fb...`，Darwin `25.5.0`；目标系统仍是
iOS 27.0.1 / 24A446，开发目标为 `DEVELOPMENT_ARM64_PONG` / arm64e。

`unixnu` 设备仓入口：

```bash
# ../UniXNU 是上面获取的框架检出；脚本会安装本仓库唯一的 iOS 27 profile
bash scripts/bootstrap-unicorn.sh --unixnu ../UniXNU --soc ../soc-seed
```

它重建 SM8475 种子、安装 profile、写 `local.toml`，再运行
`unixnu defconfig unicorn_ios27_defconfig / fetch / status`。
注意这一步的 `fetch` 可能因为网络、私有依赖或工具链缺失而失败，失败时不要继续打包。

## 4. 从配置到可启动系统还缺什么

1. **Pong 硬件源码**：`.gitmodules` 已恢复 10 个公开来源并固定提交；
   `NativeRamBlock`（基线关闭且原生路径不调用）与 `PongBootCapture`（当前脚本未引用）
   无公开镜像，未声明为子模块。见 [drivers/README.md](../drivers/README.md)。
   在克隆后运行 `git submodule update --init --recursive`。
2. **交叉工具链和 SDK**：原工作区使用 `/opt/unixnu-linux`（clang、CommandLineTools、
   `XcodeDefault.xctoolchain`、fakeroot SDK）；普通 Linux clang 不能等价替换。
3. **本地已验证的 XNU 树**：`manifests/lc13.json` 只给出 181 个变更文件的摘要，
   不能还原未发布的 lc11/lc12/lc13 源码。请保留原工作区的
   `.cache/xnu-work`，用 `scripts/check.py --xnu <实际XNU树>` 核对，不要清理或重置它。
4. **系统卷、预链接与启动镜像**：OS/SystemOS 来自 IPSW；Data 卷和 userdata 镜像在本地生成；
   预链接还需要 `XnuPrelink`（由框架检出提供）和 iPhone17,1 kernelcache。
   本仓库不包含这些大文件，也没有公开可验证的二进制下载地址。
5. **真机边界**：本仓库没有已验证的触摸驱动，也没有证明 iOS 27 已到桌面。
   当前隔离记录以 [progress.md](progress.md) 为准。

需要云端编译时，使用手动触发的 `.github/workflows/kernel-macos.yml`
（macOS 26 runner，固定 OS profile，默认只编原生 arm64e 内核；`prelink=true` 才做
可选 fileset prelink）。workflow 会检出子模块、pinned UniXNU 与 XnuPrelink；
本合并只完成了语法检查，尚未在 runner 上验证，详见 [progress.md](progress.md)。

## 5. 验收口径

- 只把 `python3 scripts/check.py`（以及有 dtc 时的 `prepare.sh`）当作**离线配置检查**。
- 只把本地有 `PONG_BUILD_RESULT.json`、`build_complete: true` 且产物非空的增量构建
  当作**内核编译通过**。
- 只把脱敏后的真机日志和明确版本（lc12/lc13）当作**上机证据**。
- 不要把编译成功、镜像摘要或无设备 CI 成功写成“可启动”或“移植完成”。
