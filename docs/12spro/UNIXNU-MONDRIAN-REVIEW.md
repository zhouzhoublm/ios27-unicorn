# UniXNU-mondrian 复核（2027-01-02）

复核对象：<https://github.com/lwhhz/UniXNU-mondrian>，`main` 分支，HEAD
`d45255cb7d1531e26263ef132f99fe7ec3337aa6`（2026-12-30 11:28:22 +0800），浅克隆，仅 1 个提交。

## 结论

1. 这是 **Redmi K60 / mondrian / SM8475** 的 UniXNU iOS 27.0.1（24A446）设备支持仓库，不是
   12S Pro（unicorn）移植。全仓没有 unicorn/12S Pro 分支、补丁或设备代码；`unicorn` 只出现在
   文档的设备目录条目里，注明官方 `unicorn.md` 仅是仓库入口、没有实际状态。
2. README 声称 `main` 已验证到 `nm-v29-wifi27`：**稳定锁屏与桌面**、NativeAdrenoMetalV2 GPU、
   DPU 直扫、Goodix GT9916R 触控、PMIC 按键、电池、QCA6490 BT 和 Wi-Fi。该声明在本仓库内
   **不能解释我们当前遇到的 launchd pitfall #94**，原因见下。
3. 我们的工作树 `/root/ios27-k60/UniXNU-unicorn` 与该仓库 HEAD 相同，是它的补丁超集：
   当前 27 线有 113 个补丁，它是 101 个；缺少的主要是 `0554-fb-witness-tail`、
   `0556-fb-full-witness`，共享的 `0521`/`0615` 内容有差异，多出的 14 个是 `0626..0639`。
   **该仓库没有我们缺少的 launchd/devfs/SpringBoard/12S Pro 修复。**

## 27 线 launchd cache 的真实做法

- 旧 16.6.1 线的 `k60_launchd_cache`、`k60_init_blob`（`board.toml:194-205` 的旧 `[payload]`
  参数，对应 `patches/xnu/series` 的 `0391`/`0394`）是旧线资产：`0394` 把 22 个精选 job 的
  cache 写到 `/private/var/pong/xpc/launchd.plist`。当前 `patches/xnu-12377` 中这两个符号和
  补丁都不存在。
- 27 线实际使用股票 24A446 OS 镜像中的 `/System/Library/xpc/launchd.plist`，由框架
  `UniXNU/scripts/build-boot-runtime.py` 的 `merge_launchd_cache()` 合并、`sign_launchd_cache()`
  签名，产物进入 BT/Wi-Fi addon 的 `xpc/`。内核端由 `0527-k60-bt-launchd-cache.patch`
  在 `k60bt-runtime=1` 且 BT 二进制 stage 成功时，把 `/private/var/ngpu/xpc` 挂到
  `/System/Library/xpc`。`0526` 是 `k60bt-runtime` 开关；`configs/mondrian_ios27_defconfig`
  启用 owner data mount，`board.toml` 的 27 线参数含 `k60bt-runtime=1`。
- 我们的 U0 参数没有 `k60bt-runtime=1`，也没有 K60 BT 驱动，所以根本不走这个 overlay，
  直接用股票 cache。股票 cache 的 SpringBoard 定义含 `StandardOutPath=/dev/console`、
  `StandardErrorPath=/dev/console`、`POSIXSpawnType=App`；K60 的 merge 不会删掉它们。

## Pitfall #94 在 K60 仓库里的状态

- `docs/reference/PITFALLS-FROM-HISTORY.md:1053-1061` 明确记录：proxyless/elide job 由 launchd
  自己 spawn，launchd 在 `mkdirpath()` 中创建 std 路径的父目录 `/dev`，只读根上
  `mkdir` 得到 `EROFS`，整个 job 起不来。**正确修法是不要在 launchd 缓存/服务定义里写
  `StandardOutPath`/`StandardErrorPath=/dev/console`**；pong init 已把 launchd 的 fd 2 指到
  `/dev/console`，子进程继承即可。
- 在当前 `patches/xnu-12377` 和 `userland`/`scripts` 的 27 线代码中，**没有任何实际删掉这两个
  key 的补丁或脚本**。旧线 `userland/build.py:198`、`userland/mkjobs.py:276,317`、
  `scripts/prepare-linux.py:140` 反而给每个 job 加 `/dev/console`。
- `applog` 在 27 线也不可用：`docs/research/ios27/IOS16-CARRYOVER.toml:141-145` 明确写
  `exec_applog|xpcproxy_idversion` 在 27 树 grep 0，HackiOS launchd-exec patch 标
  `deferred`，27 参数也没有 `applog=1`。不要按旧线文档把 SpringBoard 加进 `applog_name`。
- **因此存在一个未解释的差异**：K60 README/STATUS 声称 27 线已稳定进桌面，但仓库内的
  launchd cache 路线仍是股票 cache、没有 #94 修复。仓库不包含 launchd 二进制、实际 cache、
  真实启动日志，无法从仓库确认其成功原因。可能是仓库外的 image/init 处理、不同 launchd
  二进制或版本、`/dev` 挂载状态不同等；需要拿到 K60 的真实 27 线启动日志、launchd hash 和
  实际使用的 cache 才能定论，不能把“K60 这样能过”当成股票 cache 没问题的证据。

## 我们自己的 Test 37 新证据

- Test 37 的 0639 在 `mkdir()` 中拦截 pid 1 的 `/dev` 创建；实际 `K60-MKDIR-DEV` 计数为 0，
  `Unable to create stdout directory` 也为 0，但 launchd 仍在 L1296 因
  `speculatively converted service to spawned, but spawn failed with error 30` 退出。
- 对 `launchd.ios` 的反汇编显示 stdout 目录辅助函数 `0x100015818` 调用的是
  `_mkpath_np(path, 0766)`；libc `util/mkpath_np.c` 的 `_mkpath()` 第一步是
  `mkdirat(AT_FDCWD, path, omode)`，在 `EEXIST` 时再 `fstatat` 要求是目录。0639 hook 错了
  syscall。Test 38 的 0640 改为 hook `mkdirat`，并探测 `/dev`、`/dev/console` 的 lookup。

## 可复用 vs 必须为 Unicorn 重做

- **可复用**：XNU 27 补丁序列（我们已是超集）；框架的 launchd cache merge/sign 工具链；
  `0592`（数据目录/keybag/plist，通用）、`0612` dataark、`0614` block descriptor、
  `0616` vnodes；`0527` 的 overlay 挂载设计；同一 24A446 OS profile 和 ShengUfs/ArmCpu/
  ArmDT 框架层。
- **必须为 Unicorn 重做/验证**：`dts/unicorn.dts`（对比 `dts/mondrian.dts`）、UEFI
  `unicornPkg`、显示面板/DSI/背光、FocalTech FTS 触控（K60 是 Goodix GT9916R）、
  GPU/DPU/SMMU/时钟/板级资源、PMIC 物理按键、电池/充电、QCA6490 BT/Wi-Fi、音频。
  `kits/mondrian` 和 K60 的 `k60_*` 硬件参数不能整体用于 Unicorn。

## 到桌面的现实评估

K60 主线 README 的时间线是：Stage 0（2026-12-11）→ 稳定锁屏（12-15，约 4 天）→ 触控（12-17）
→ GPU/桌面（12-19/20，约 9 天）→ 电池/BT/Wi-Fi（12-25）。这是 K60 的进度参考，不是 12S Pro
的保证；而且我们的设备栈还缺 Unicorn 自己的显示/触控/GPU/按键等硬件移植。当前 12S Pro
仍未稳定进入 SpringBoard；即使马上越过 launchd/SpringBoard 这一关，要获得可见、可解锁、
可交互的桌面，按 K60 的顺序保守估计仍需 **数天到数周**，现在无法给出可靠的具体日期。

## 下一步

1. 先做 kernel-only 的 Test 38（`0640`）：hook `mkdirat`，用 `K60-MKDIRAT-DEV` 日志回答
   launchd 是否看得到 `/dev`/`/dev/console`，以及 `mkpath_np` 是否就是失败点。
2. 若 `/dev` 确实不存在：优先查 `/dev` 的 devfs 挂载/root 视图；或者按 #94 正解，从
   launchd cache（必要时连同相关服务 plist）删除 `StandardOutPath/StandardErrorPath`，重建
   OS manifest/root-policies/userdata。后者需要用户对“再次只写 userdata”的新明确批准。
3. 越过 SpringBoard 后，再按 Unicorn 硬件逐项移植显示、FTS 触摸、按键、电池、BT/Wi-Fi；
   不要为了让 launchd 过关而照搬 K60 的硬件参数。
