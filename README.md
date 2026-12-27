# 小米 12S Pro 上的 iOS 27

**实验目标**：通过 UniXNU 在小米 12S Pro（unicorn，SM8475，12 GiB）上运行 iOS 27.0.1，构建号 `24A446`。这是开发资料和可验证的复现起点，不是可直接刷入的系统。

**截至 2026-12-27**：lc12 已在真机执行到 `launchd` 创建 system 域，随后 PID 1 退出，尚未进入桌面。lc13 增加了失败日志，已编译，未打包、未上机。[查看证据与下一步](docs/progress.md)

| 你要做什么 | 从哪里开始 |
|---|---|
| 在新电脑重新开发 | [环境、固件、源代码和设备树](docs/reproduce.md) |
| 在现有 WSL 工作区编译内核 | [预检、增量编译、产物验收](docs/wsl.md) |
| 接手已有工程 | [比对 lc13 源码和产物](docs/progress.md) |
| 核对机型与依赖 | [系统配置](configs/profile.toml) · [源码版本](configs/feeds.toml) · [外部资源清单](manifests/resources.json) |

在 Ubuntu 24.04 / WSL 中，从仓库根目录运行：

```bash
python3 scripts/check.py
bash scripts/prepare.sh
python3 scripts/sources.py
```

前三步不联网。成功时设备树应显示 `hardware.dtb: OK`；最后一条只列出待获取的源码。**已验证范围为配置、板级设备树和本地源码指纹，不包括从零编译整套内核或生成可启动镜像。**

## 固件不入库

[从 Apple CDN 下载 iPhone17,1 iOS 27.0.1（24A446）](https://updates.cdn-apple.com/2026FallFCS/59ffd938-75b6-41e5-af04-f4295ee8aeb3/iPhone17,1_27.0.1_24A446_Restore.ipsw) · 12,314,583,077 字节。`iPhone17,1` 是系统素材来源，目标硬件仍是小米 12S Pro。不要把 IPSW 直接写入手机。

仅保留源码、配置、诊断补丁、文档和摘要。`inputs/`、`out/`、个人设备信息、原始日志与系统镜像不得提交。上游代码和固件遵循各自的许可条款。
