# unicorn iOS 27 未完成项

本仓库当前只保留 iOS 27.0.1 / 24A446。下面按优先级列出真实缺口，不再把 iPadOS 18
的旧计划当作当前任务。

## P0 — 恢复最新实测链路

- [ ] 在已有 WSL 工作区确认 lc13 实际源码树与 `manifests/lc13.json` 一致（`scripts/check.py --xnu ...`），并记录 lc13 内核/镜像摘要。
- [ ] 将 lc13 以已记录的验证方式上机，查找脱敏日志里的 `PONG_HOSTNAME: pid=1 stage=... errno=...`，定位 `kern.hostname` 的 EPERM 来自哪一层。
- [ ] 保留本地已适配的 XNU/源码变更；仓库只保存了 lc13 的可选诊断补丁和文件指纹，不能从空目录重建这些变更。

## P1 — 可重复构建

- [ ] 确认 `.gitmodules` 中 10 个公开镜像固定提交可拉取，并核实 `NativeRamBlock`/`PongBootCapture` 缺失不影响所选配置；在 GitHub `kernel-macos` runner 上首次实跑（默认 `prelink=false`）。
- [ ] 确认 `PongPlatform24`/`XnuPrelink` 与 `xnu-12377.121.6` arm64e 4K、DarwinBoot 的兼容性；本仓库保留了组件名和旧构建脚本，但没有在合并后重新验证构建。
- [ ] 固定交叉工具链/SDK 和版本；不要把 `/opt/unixnu-linux` 或本机路径写进仓库。
- [ ] 校验 `board.toml` 的 payload ADT/prelink roots 与真实 iPhone17,1 kernelcache；不要仅凭配置文件判断可启动。

## P2 — 本机硬件

- [ ] FocalTech FTS 触摸驱动：SPI 0x990000、IRQ GPIO 21、RST GPIO 20、12 MHz；当前节点 disabled，现有代码不等于本机驱动。
- [ ] 复核音量上 TLMM GPIO 6（不是 Pong 的 PON 0x18d）与电源键 PON PPID 0x13 的 XNU 路径。
- [ ] 面板 `qcom,mdss_dsi_l2s_38_0c_0a_dsc_cmd`（1440×3200，DSC/LTPO）的 DSI PHY、完整 DCS 时序；UEFI 菜单上屏只是历史证据。
- [ ] 逐项验证 A730 GPU/显示、QCA6490 Wi-Fi、音频、USB；在结果出来前保持 `planned`。
- [ ] 只读确认当前 `userdata`/`iosroot` 卷状态；iosroot 目前为空，不要假定已有 iOS 安装。

## 红线

- 不提交 IPSW、解密系统、厂商固件、密钥、token、原始日志、生成镜像/userdata。
- 不擅自 `fastboot flash` 任何分区；默认 RAM 临时启动。禁止 `flash persist`、`flash all`。
- 不把 lc12/lc13 的编译结果写成桌面启动成功或移植完成。
