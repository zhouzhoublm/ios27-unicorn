# 在新环境准备 iOS 27 开发基线

以下命令以 Ubuntu 24.04 为准。Windows 可使用 WSL 2，建议把源码放在 Linux 文件系统中，避免大小写和符号链接问题。无需连接手机。

## 1. 安装与初始化

```bash
sudo apt update
sudo apt install git python3 device-tree-compiler
git clone --single-branch --branch main https://github.com/zhouzhoublm/ios27-unicorn.git
cd ios27-unicorn
python3 --version
dtc --version
python3 scripts/check.py
bash scripts/prepare.sh
```

若使用本地副本，跳过克隆，直接进入仓库。要求 Python ≥ 3.11，实测 3.12.3、DTC 1.7.0。检查脚本仅使用标准库。

`configs/unicorn.dts` 包含板级内存与保留区，引用 `sm8475.dtsi` 的 CPU 和平台节点。输出目录 `out/unicorn-24A446/` 保存 `hardware.dtb`、系统配置、依赖清单及本机 defconfig。设备树的参考 SHA-256 为 `c86af3fff131863b6717e7d67d2be79cf9fba6e1fd8ac0900215df2253c04a6a`。若不一致，先对比 DTC 版本和源码，勿直接替换参考值。重复运行前备份并改名原输出目录。

`unicorn_ios27_ci_defconfig` 只供编译验证；不要用它代替本地配置。defconfig 不是合并后的最终 `.config`，卷标识必须来自当前生成的卷布局，不能复制其他设备的值。

## 2. 获取并验证系统输入

按[首页链接](../README.md#固件不入库)下载，保留原文件名。可使用浏览器，或在仓库根运行：

```bash
mkdir -p inputs
url=$(python3 -c 'import json; print(json.load(open("manifests/resources.json"))["firmware"][0]["url"])')
curl -fL -C - -o "inputs/${url##*/}" "$url"
python3 scripts/check.py --ipsw
```

下载地址已返回 HTTP 200；长度来自响应头。SHA-256 `9db5b0f66889580d20cb650dd729a48a665ec2d0985eb8b753a70618627f832a` 来自已有构建配置，本次未重新下载整包。校验按流读取，不需要把整个文件放入内存。已有文件可用 `--root /路径` 指定包含 `inputs/` 的目录。若地址失效，按产品号和构建号重新查找 Apple 发布来源；长度或哈希不符时停止，勿混用其他版本。

## 3. 锁定源码

```bash
python3 scripts/sources.py           # 仅显示来源与提交
python3 scripts/sources.py --fetch   # 下载至 out/sources/
```

脚本分别检出 UniXNU、XNU、libplatform、libdispatch、AvailabilityVersions、IOStorageFamily。逐一验证提交和工作区；网络中断、提交不可获取或本地改动都会停止。保留已有工作，先把不完整目录改名再重试，不要直接切换到上游最新分支。SoC 板级输入已随仓库提供；清单的 `soc` 项说明原始来源，不参与自动拉取。

系统版本和开源内核版本是两件事：目标为 `24A446`，已记录的内核基线是 Darwin 25.5.0 / `xnu-12377.121.6`，架构 `arm64e`，开发目标 `DEVELOPMENT_ARM64_PONG`。上游原始 XNU 不等于已移植内核。

## 4. 从配置走到可启动系统还缺什么

已有可用 WSL 工作区时，直接转到 [WSL 本地内核构建](wsl.md)。下列缺口针对从空环境重建。

1. 独立整理 Linux 交叉工具链、SDK 头文件、平台驱动和完整的设备适配差异。现有工程使用 `/opt/unixnu-linux` 下的 clang 与配套工具，普通 Linux clang 不能视为等价替换。
2. 以本仓库的设备树、系统配置和本地 defconfig 生成构建树。核对最终配置、依赖提交和[源码指纹](../manifests/lc13.json)，再验证开发内核产物。指纹不能还原缺失的源码。
3. 系统卷、预链接产物和启动镜像是本地生成物，没有可验证的公开下载地址。本仓库未提供独立打包链，也不自动操作设备。请将这些步骤和内核编译分开验收。

新增可复现步骤时，记录输入版本、命令、预期输出、失败条件和实测范围。不要把仅在原工作区成功的步骤标记为干净构建通过。
