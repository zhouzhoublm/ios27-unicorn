# SM8475 格式 2 种子（iOS 27 基线）

本目录保留从早期 Pong/UniXNU 设备仓迁移到格式 2 所需的 SoC 种子和组件安装描述。
当前仓库只有一条 OS 基线：`ios-27.0.1-24A446`。

- `soc-seed/`：版本化的 SM8475 通用输入（8 个 CPU 节点、GICv3、timer、UFS/PCIe
  节点占位、`configs/sm8475.config`）。它是 SoC 层，不含 iOS 版本或小米板级保留区。
- `components.toml`：向 UniXNU 安装社区 `PongPlatform24` 组件（保留组件身份与 kit 路径）。
- `migration-state.json`：记录框架 pin `0fc0fc1f...`、SM8475 确定性提交
  `a107f6ae...` 和当前 OS profile `ios-27.0.1-24A446`。
- 板级差异（38 个保留区、FocalTech 触摸、PON 按键、UFS/PCIe 参数）在仓库根的
  `dts/unicorn.dts`，不放在 SoC 种子里。

`scripts/migrate-pong-format2.py` 会把 `os-profiles/` 下唯一的 iOS 27 profile 安装到
UniXNU 检出，并重建/校验 `soc-seed` 的提交身份。`scripts/bootstrap-unicorn.sh` 再写入
本机 `local.toml`、运行 `unixnu defconfig unicorn_ios27_defconfig`、`fetch`、`status`。

注意：原仓库中旧的 iPadOS 16/18 迁移说明、迁移补丁系列和 iPadOS 18 日志已随 OS 基线
清理而移出；不要从历史记录里恢复成当前配置。
