# unicorn UEFI 与 Android boot v4 启动镜像

本页记录 Xiaomi 12S Pro（`unicorn` / SM8475）的 UEFI 固件层和可上机启动镜像的构建方法。
UEFI 基础来自 [`lwhhz/uefi-mondrian`](https://github.com/lwhhz/uefi-mondrian)，Android boot v4 容器由固定的
UniXNU `bootimg` 生成。**只有 `fastboot boot`（RAM 引导）；不要刷写任何分区。**

## 固定输入

| 输入 | 固定值 |
| --- | --- |
| UEFI 基础 | `lwhhz/uefi-mondrian` @ `196012d9ca3599aa3d2a876cae95f9acc20a5c07` |
| UEFI overlay | 本仓库 `firmware/uefi-unicorn/` |
| UniXNU 框架 | `UniXNU/UniXNU` @ `0fc0fc1f9ddd0fbd4787738afef38667df5e0a95` |
| XnuPrelink | `UniXNU/XnuPrelink` @ `0ac4483f0ae82dda136c6fb831e43ddeb7924c30` |
| boot header | Android v4（`header_size=1584`，page 4096），unicorn ABL 要求 |
| UEFI FD | `0xA7400000`，`0x300000`（3,145,728）字节 |
| 固件完整 DTB | 本机采集的 `evidence/unicorn-readonly/live-fdt.dtb`，**不提交** |

基础树及子模块用固定 tarball 获取，避免 Git 协议在网络不稳时留下半棵树：

```bash
# 在 WSL 中；默认写到 /root/12s-ios/uefi-mondrian
bash scripts/stage-unicorn-uefi.sh
```

`stage-unicorn-uefi.sh` 中包含基础提交、六个顶层子模块提交及 EDK2 所需的嵌套库提交。
设备树文件由本机输入提供，仓库只保留 `FdtBlob/Source.txt` 占位说明。

## 平台适配

`firmware/uefi-unicorn/Platforms/Xiaomi/unicornPkg/` 是从参考 `mondrianPkg` 派生的平台包：

- `unicorn.dsc` / `unicorn.fdf` / `unicorn.dec`：平台名、包路径与输出目录改为 `unicornPkg`；设备型号改为
  `Xiaomi 12S Pro`。initrd 块设备不进入首个 bring-up 版本。
- `Library/MemoryMapLib/MemoryMapLib.c`：仍以 K60 的 SM8475 布局为基础。unicorn 实测的
  `0xA7400000` FD 区、`0xB8000000` splash 区、`0xA7000000` ramoops 和
  `[0x840000000, 0xA40000000)` 8 GiB 高地址区与参考一致；所有其他 descriptor 仍需按
  本机 live FDT `/proc/iomem` 复核，不能把 K60 数值当作 unicorn 的永久事实。
- 电源键继续用 PON PPID `0x13`。参考 `K60KeypadDeviceLib` 的音量上键采样的是 PMIC PPID
  `0x18d`，而 unicorn 实测音量上键是 TLMM GPIO6；该差异不阻塞自动超时启动，但在称固件
  “移植完成”前必须换成 unicorn 的音量上键采样。
- 显示沿用参考的 `SimpleFbDxe`，复用 ABL 已初始化的 splash framebuffer；不移植面板驱动。
- 参考基础中的 ACPI 表仍是 K60 的，在本阶段继承；XNU 使用设备树和 payload ADT。后续应换成
  unicorn 的表或移除不需要的 K60 表。

## 构建固件

前置：`/root/12s-ios/UniXNU` 是固定 UniXNU 框架，`/root/12s-ios/uefi-mondrian` 已由
`stage-unicorn-uefi.sh` 准备好；WSL 已安装 `clang`、`lld`、`llvm-lib`、`llvm-rc`、
`nasm`、`uuid-dev` 和 EDK2 的 Python 依赖。框架的 CLANGPDB 解析需要 `/usr/lib/llvm-18/bin`
在 PATH 中（或相应 LLVM 工具在 PATH 中）。

```bash
cd /root/12s-ios/UniXNU-unicorn-local
UNIXNU_UEFI=/root/12s-ios/uefi-mondrian \
UNIXNU_FRAMEWORK=/root/12s-ios/UniXNU \
UNIXNU_UNICORN_FULL_DTB=/mnt/c/ios27/evidence/unicorn-readonly/live-fdt.dtb \
UNIXNU_JOBS=4 \
bash scripts/build-unicorn-firmware.sh
```

脚本会把 overlay 应用到已固定的基础树，注入本机完整 DTB，调用固定框架的
`unixnu build firmware --uefi ... --edk2 .../Mu_Basecore`，目标先为 DEBUG。成功产物：

```
/root/12s-ios/uefi-mondrian/Build/unicornPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd
```

框架会验证其长度为 `0x300000`。本机 2026-12-30 首次成功构建的 DEBUG FD SHA-256 为
`8070367f56a49b5f7f34df5603948a31250da183f789c7cd8ac042ce44240363`。PE 头含构建时间，
不要把它当作可复用的固定哈希。

## 打包 v4 启动镜像

固定 UniXNU 框架的 `bootimg.py` 在设备仓固定点仍按 v0 解析 v3/v4 header。设备仓带有
参考实现的 v4 验证补丁：

```bash
git -C /root/12s-ios/UniXNU apply patches/unixnu-core/ios27-bootimg-v4.patch
```

打包参数：

- `--fd`：上一步的 3 MiB FD；
- `--dtb`：payload 步骤生成的 `hardware.dtb`（当前 6,331 字节，不是 895 KB 的 `FdtBlob`）；
- `--ramdisk`：96 MiB 的 `payload.img`；
- `--target DEBUG`：与 FD 对应。

```bash
cd /root/12s-ios/UniXNU-unicorn-local
UNIXNU_FRAMEWORK=/root/12s-ios/UniXNU \
UNIXNU_UEFI=/root/12s-ios/uefi-mondrian \
bash scripts/pack-ios27-bootimg.sh \
  --payload /path/to/payload.img \
  --dtb /path/to/device-tree/hardware.dtb \
  --out /root/12s-ios/boottest-out/boot-ios27.img \
  --target DEBUG
```

脚本先运行框架 `unixnu bootimg` 的往返校验，再运行独立的
`scripts/verify-ios27-boot-image.py`。独立校验器检查：`ANDROID!`、v4 header 及
`header_size=1584`、gzip 流解出末尾的完整 FD、追加 DTB 与输入字节一致、ramdisk 与
payload 字节一致，并确认 payload 中有 kernel/ADT 标记。

## 已做的真机验证（2026-12-30）

- 用本地原生内核临时做 `native-smoke` payload（仅用于验证启动链），合成 seed
  `554e49434f524e31`，用上述 FD 和 v4 打包得到 101,265,408 字节镜像，SHA-256
  `4c856a3f61ff980ab5636e8403d43100e2946560bb9df05147a5cf0f6bb12df9`。
- `fastboot boot` 被设备接受，屏幕进入内核的绿色面包屑（stage bar）画面，说明 ABL →
  BootShim → UEFI → payload/DarwinBoot → XNU 已执行到早期内核阶段。该 smoke 镜像不是
  预链接内核，不能当作最终启动成果。
- 该次绿色画面停在旧内核早期路径，主机未看到 USB CDC 端口；下一步必须换入云端生成的
  **fileset prelinked kernel** 与 payload，再用 `k60_usblog=2` + `pong_ramoops_dump=1`
  采集 USB 日志。
- 2026-12-30 后续：云端 run `52635050429` 已成功生成 fileset prelinked kernel
  （`e8e3dd49...`，93,290,496 B）和 payload（`23b80315...`，96 MiB）；将其与本地
  FD、`hardware.dtb` 打包为 v4 `ios27-prelinked-boot.img`（101,265,408 B，SHA-256
  `6ec4ca1b453e8eca551ef5f4fc27f291e21dc4506e71e3fa97e72c2c110244a0`）并
  `fastboot boot`。设备停在绿色面包屑。随后确认原因是该 payload 的
  `/chosen/random-seed` 只有 64 字节，而 xnu-12377 要求 256 字节；详见下一条。
- **256 字节 random-seed 与大字诊断镜像**：设备仓增加
  `patches/unixnu-core/ios27-random-seed-256.patch`，workflow 的 payload 步骤也会应用
  它。用同一云端预链接内核和修正后的框架在本地重建 payload，ADT 中 `random-seed`
  长度字段确认为 `0x100`。加入 `k60_fontscale=2` 后得到 v4
  `ios27-prelinked-256-font.img`（101,265,408 B，SHA-256
  `1ba01f8e810323c4d2145f568064241aeff03e0f70e9dde0f2ce5e71929ba511`）。
  `fastboot boot` 后内核越过了绿色面包屑并显示完整控制台 panic；用户确认 panic
  字体明显变大。
- 当前仍无 USB 日志：panic 发生在 `OSMetaClass::postModLoad(void*)`（pc
  `0xfffffff00b2949a4`），调用链经过 `InitIOKit → OSRuntimeInitializeCPP`；远地址
  `0xfffffff00f96cbc0` 位于已加载静态段外。prelink 报告为
  `mapping_complete=false`、`loadable=false`、`runtime_qualified=false`（25 个
  unresolved closure references、427 个 stubs、`missing` 分布在多个 kext），属于
  bring-up candidate。panic 先于 `k60_usblog_start()` 的 USB CDC 枚举，因此没有
  USB CDC 日志；手机会停在 panic 画面，需要手动重启回 fastboot；没有写任何分区。
- 用 cloud native kernel 和 LTO reference 在本地仅保留 `com.apple.kec.corecrypto`
  重跑 prelink：`mapping_complete=true`、0 unresolved、5 stubs，仍复现同一
  `OSMetaClass::postModLoad` panic（同一 pc 与无效指针）；未 prelink 的 native
  镜像配 256 字节 seed 则停在绿色画面。由此排除了“额外 root 或未闭合 closure”作为
  唯一原因，问题指向 prelink 工具的 C++/OSMetaClass 数据重定位或原生内核自身的
  C++ 初始化。
- 再按参考仓库的 16 条数据 pairing（包括多个 `metaClass` 与 IOKit 共享键）注入
  map 并用 `--fileset-map` 重跑：25 个 unresolved closure references 降到 10，但
  上机仍是同一个 `OSMetaClass::postModLoad` panic（`ios27-paired-256-font.img`，
  SHA-256 `72fe92e941a2d0c9d57ba9376ea2a38c76d668ba6b4be7132090e08ef51f4f5a`）。
  USB CDC 日志仍未取得。

## 安全边界

- 所有真机测试只执行 `fastboot boot`；禁止 `fastboot flash`、`erase` 或分区写。
- 完整 live DTB、FD、payload、boot 镜像和原始 USB 日志不入库，放在忽略的工作目录。
- public GitHub 仓库上的云端 payload 使用固定的合成 bring-up seed；真实
  `UNIXNU_UNIQUE_CHIP_ID` 只在本机私有构建使用，不上传公开产物。
