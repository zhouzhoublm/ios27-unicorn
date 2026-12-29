#!/usr/bin/env bash
# Pack the prelinked payload and the DEBUG unicorn UEFI volume into an Android
# boot v4 image. This never talks to the phone; fastboot boot is a separate,
# explicit operator action.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEVICE=$(dirname "$HERE")
FRAMEWORK=${UNIXNU_FRAMEWORK:-/root/12s-ios/UniXNU}
UEFI=${UNIXNU_UEFI:-/root/12s-ios/uefi-mondrian}
TARGET=${UNIXNU_UEFI_TARGET:-DEBUG}
OUT=

while [ $# -gt 0 ]; do
  case "$1" in
    --payload) OUT_PAYLOAD=$2; shift 2 ;;
    --dtb) OUT_DTB=$2; shift 2 ;;
    --fd) FD=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    --target) TARGET=$2; shift 2 ;;
    *) echo "usage: $0 --payload FILE --dtb FILE [--fd FILE] --out FILE [--target DEBUG|RELEASE]" >&2; exit 2 ;;
  esac
done
: "${OUT_PAYLOAD:?--payload is required}"
: "${OUT_DTB:?--dtb is required}"
: "${OUT:?--out is required}"
FD=${FD:-$UEFI/Build/unicornPkg/${TARGET}_CLANGPDB/FV/SILICIUM_UEFI.fd}
test -s "$FD" || { echo "missing firmware volume: $FD" >&2; exit 2; }
test -s "$OUT_PAYLOAD" || { echo "missing payload: $OUT_PAYLOAD" >&2; exit 2; }
test -s "$OUT_DTB" || { echo "missing hardware DTB: $OUT_DTB" >&2; exit 2; }
mkdir -p "$(dirname "$OUT")"

# This framework check must know Android v4 layout; the device repository
# carries the patch for the pinned framework checkout.
cd "$FRAMEWORK"
if ! python3 - "$FRAMEWORK/scripts/unixnu/bootimg.py" <<'PY'
import sys
text = open(sys.argv[1], encoding='utf-8').read()
if "version = struct.unpack_from('<I', data, 40)[0]" not in text:
    raise SystemExit(1)
PY
then
  echo "framework bootimg.py lacks the v4 verifier; apply:" >&2
  echo "  git -C $FRAMEWORK apply $DEVICE/patches/unixnu-core/ios27-bootimg-v4.patch" >&2
  exit 2
fi
UNIXNU_UEFI="$UEFI" python3 ./unixnu bootimg \
  -D "$DEVICE" \
  --uefi "$UEFI" \
  --fd "$FD" \
  --dtb "$OUT_DTB" \
  --ramdisk "$OUT_PAYLOAD" \
  -o "$OUT" \
  --target "$TARGET"

python3 "$HERE/verify-ios27-boot-image.py" \
  --image "$OUT" --fd "$FD" --payload "$OUT_PAYLOAD" --dtb "$OUT_DTB" \
  --json-out "${OUT%.img}.verify.json"
