#!/usr/bin/env bash
# 在全新目录准备 iOS 27 设备树和配置快照，不访问设备、不编译内核。
# 依赖：python3 (>=3.11)、dtc、bash。
set -euo pipefail
cd "$(dirname "$0")/.."
out=out/unicorn-ios27-24A446
python3 scripts/check.py
command -v dtc >/dev/null || { echo '请先安装 device-tree-compiler (dtc)' >&2; exit 1; }
mkdir -p out
mkdir "$out" || { echo '输出目录已存在或不可写，请先备份并更名。' >&2; exit 1; }
mkdir -p "$out/configs" "$out/os-profile"
dtc -I dts -O dtb -i dts -o "$out/hardware.dtb" dts/unicorn.dts
echo "c86af3fff131863b6717e7d67d2be79cf9fba6e1fd8ac0900215df2253c04a6a  $out/hardware.dtb" | sha256sum -c -
cp board.toml feeds.toml "$out/"
cp configs/unicorn_ios27_defconfig configs/unicorn_ios27_ci_defconfig "$out/configs/"
cp os-profiles/ios-27.0.1-24A446/profile.toml "$out/os-profile/"
echo "已准备 $out。未编译内核、未打包、未访问或写入设备。"
