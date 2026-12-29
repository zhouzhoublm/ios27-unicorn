#!/usr/bin/env bash
# Stage the unicorn platform overlay over the pinned reference UEFI tree and
# build the firmware volume. The raw full device tree stays local and is never
# committed or copied into the Git repository.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEVICE=$(dirname "$HERE")
UEFI=${UNIXNU_UEFI:-/root/12s-ios/uefi-mondrian}
FRAMEWORK=${UNIXNU_FRAMEWORK:-/root/12s-ios/UniXNU}
DTB=${UNIXNU_UNICORN_FULL_DTB:-/mnt/c/ios27/evidence/unicorn-readonly/live-fdt.dtb}
TARGET=${UNIXNU_UEFI_TARGET:-DEBUG}
JOBS=${UNIXNU_JOBS:-4}

for path in \
  "$UEFI/Platforms/Xiaomi/mondrianPkg/mondrian.dsc" \
  "$UEFI/Mu_Basecore/BaseTools/Source/C/GenFw" \
  "$UEFI/Binaries/pong" \
  "$UEFI/Common/Mu" \
  "$UEFI/Silicon/Silicium" \
  "$UEFI/Silicium-ACPI" \
  "$DTB" \
  "$FRAMEWORK/unixnu"; do
  if [ ! -e "$path" ]; then
    echo "build-unicorn-firmware: missing $path" >&2
    echo "stage the pinned lwhhz/uefi-mondrian base and submodules first" >&2
    exit 2
  fi
done

mkdir -p "$UEFI/Platforms/Xiaomi" "$UEFI/Resources/Configs" "$UEFI/Platforms/Xiaomi/unicornPkg/FdtBlob"
rm -rf "$UEFI/Platforms/Xiaomi/unicornPkg"
cp -a "$DEVICE/firmware/uefi-unicorn/Platforms/Xiaomi/unicornPkg" "$UEFI/Platforms/Xiaomi/"
cp -f "$DEVICE/firmware/uefi-unicorn/Resources/Configs/unicorn.toml" "$UEFI/Resources/Configs/unicorn.toml"
cp -f "$DTB" "$UEFI/Platforms/Xiaomi/unicornPkg/FdtBlob/sm8475-xiaomi-unicorn.dtb"
sha256sum "$UEFI/Platforms/Xiaomi/unicornPkg/FdtBlob/sm8475-xiaomi-unicorn.dtb"

cd "$FRAMEWORK"
# The direct EDK II build driver resolves its host clang/lld from PATH.
# Ubuntu keeps llvm-lib/llvm-rc outside /usr/bin; EDK2's CLANGPDB needs them.
export PATH="/usr/lib/llvm-18/bin:/opt/unixnu-linux/bin:$PATH"
export UNIXNU_UEFI="$UEFI"
export UNIXNU_EDK2="$UEFI/Mu_Basecore"
python3 ./unixnu build firmware \
  --device "$DEVICE" \
  --uefi "$UEFI" \
  --edk2 "$UEFI/Mu_Basecore" \
  --target "$TARGET" \
  -j "$JOBS"

FD="$UEFI/Build/unicornPkg/${TARGET}_CLANGPDB/FV/SILICIUM_UEFI.fd"
test -s "$FD"
stat -c '%n %s bytes' "$FD"
sha256sum "$FD"
