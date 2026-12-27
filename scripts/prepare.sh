#!/usr/bin/env bash
# 在新目录生成 iOS 27 设备树和开发配置，不访问设备。
set -euo pipefail
cd "$(dirname "$0")/.."
out=out/unicorn-24A446
python3 scripts/check.py
command -v dtc >/dev/null || { echo '请先安装 device-tree-compiler' >&2; exit 1; }
mkdir -p out
mkdir "$out" || { echo '输出目录已存在或不可写，请先备份并更名。' >&2; exit 1; }
dtc -I dts -O dtb -o "$out/hardware.dtb" configs/unicorn.dts
echo "c86af3fff131863b6717e7d67d2be79cf9fba6e1fd8ac0900215df2253c04a6a  $out/hardware.dtb" | sha256sum -c -
cp configs/{profile.toml,feeds.toml,unicorn_ios27_defconfig} "$out/"
echo "已准备 $out，未编译内核或生成启动镜像。"
