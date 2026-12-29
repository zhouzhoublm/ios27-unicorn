#!/usr/bin/env bash
# Materialize the pinned lwhhz/uefi-mondrian base and every submodule needed
# by the unicorn CLANGPDB firmware build. Pinned source archives are used so a
# GitHub Git-protocol stall cannot leave a half-populated tree. The overlay is
# applied later by scripts/build-unicorn-firmware.sh.
set -euo pipefail

ROOT=${UNIXNU_UEFI:-/root/12s-ios/uefi-mondrian}
CACHE=${UNIXNU_UEFI_CACHE:-/root/12s-ios/uefi-cache}
BASE_COMMIT=196012d9ca3599aa3d2a876cae95f9acc20a5c07
BASE_ARCHIVE="base-$BASE_COMMIT.tar.gz"
mkdir -p "$CACHE"

fetch_extract() {
  local name="$1" archive_name="$2" url="$3" target="$4"
  local archive="$CACHE/$archive_name"
  if [ ! -s "$archive" ]; then
    echo "== download $name =="
    for attempt in 1 2 3 4; do
      if curl -4 -fL --retry 3 --connect-timeout 30 --max-time 1800 -o "$archive.part" "$url"; then
        mv "$archive.part" "$archive"
        break
      fi
      echo "download failed ($attempt): $name" >&2
      sleep 5
    done
    test -s "$archive"
  fi
  if [ ! -f "$target/.ios27-staged" ]; then
    rm -rf "$target"
    mkdir -p "$target"
    tar -xzf "$archive" -C "$target" --strip-components=1
    touch "$target/.ios27-staged"
  fi
  echo "staged $target"
}

if [ ! -f "$ROOT/.git/HEAD" ]; then
  fetch_extract base "$BASE_ARCHIVE" \
    "https://codeload.github.com/lwhhz/uefi-mondrian/tar.gz/$BASE_COMMIT" "$ROOT"
  git -C "$ROOT" init -q
  git -C "$ROOT" config user.name "ios27-build"
  git -C "$ROOT" config user.email "ios27-build@example.invalid"
  git -C "$ROOT" add -A
  GIT_AUTHOR_DATE='2026-12-27T11:36:36Z' GIT_COMMITTER_DATE='2026-12-27T11:36:36Z' \
    git -C "$ROOT" commit -q -m 'pinned uefi-mondrian base and exact submodule sources'
fi

fetch_extract mu_plus mu_plus.tar.gz https://codeload.github.com/microsoft/mu_plus/tar.gz/b8d46c71610318e36a661819e1e3c0b8bdda413a "$ROOT/Common/Mu"
fetch_extract mu_oem_sample mu_oem_sample.tar.gz https://codeload.github.com/microsoft/mu_oem_sample/tar.gz/b70b4b7bb02c43bf9db2172dfb3ed0457e2361d6 "$ROOT/Common/Mu_OEM_Sample"
fetch_extract mu_basecore mu_basecore.tar.gz https://codeload.github.com/microsoft/mu_basecore/tar.gz/6f805f26a4366fe56790130dc2f8f3e1b4c2fe28 "$ROOT/Mu_Basecore"
fetch_extract binaries binaries.tar.gz https://codeload.github.com/Project-Silicium/Device-Binaries/tar.gz/a1501e0c2e642d6ac0d8f52c85af2a67b75a7799 "$ROOT/Binaries"
fetch_extract silicium_acpi silicium_acpi.tar.gz https://codeload.github.com/Project-Silicium/Silicium-ACPI/tar.gz/1c8bd63a7ffcaecf3c8764a6b01a11e053457543 "$ROOT/Silicium-ACPI"
fetch_extract openssl openssl.tar.gz https://codeload.github.com/openssl/openssl/tar.gz/67b5686b4419b4cb8caa502711c41815f5279751 "$ROOT/Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl"

mb="$ROOT/Mu_Basecore"
fetch_extract brotli brotli.tar.gz https://codeload.github.com/google/brotli/tar.gz/e230f474b87134e8c6c85b630084c612057f253e "$mb/BaseTools/Source/C/BrotliCompress/brotli"
if [ ! -f "$mb/MdeModulePkg/Library/BrotliCustomDecompressLib/brotli/.ios27-staged" ]; then
  rm -rf "$mb/MdeModulePkg/Library/BrotliCustomDecompressLib/brotli"
  mkdir -p "$mb/MdeModulePkg/Library/BrotliCustomDecompressLib/brotli"
  cp -a "$mb/BaseTools/Source/C/BrotliCompress/brotli/." "$mb/MdeModulePkg/Library/BrotliCustomDecompressLib/brotli/"
  touch "$mb/MdeModulePkg/Library/BrotliCustomDecompressLib/brotli/.ios27-staged"
fi
fetch_extract libfdt libfdt.tar.gz https://codeload.github.com/devicetree-org/pylibfdt/tar.gz/cfff805481bdea27f900c32698171286542b8d3c "$mb/MdePkg/Library/BaseFdtLib/libfdt"
fetch_extract oniguruma oniguruma.tar.gz https://codeload.github.com/kkos/oniguruma/tar.gz/4ef89209a239c1aea328cf13c05a2807e5c146d1 "$mb/MdeModulePkg/Universal/RegularExpressionDxe/oniguruma"
fetch_extract mipisyst mipisyst.tar.gz https://codeload.github.com/MIPI-Alliance/public-mipi-sys-t/tar.gz/370b5944c046bab043dd8b133727b2135af7747a "$mb/MdePkg/Library/MipiSysTLib/mipisyst"
fetch_extract libspdm libspdm.tar.gz https://codeload.github.com/DMTF/libspdm/tar.gz/f55cf6d48ec69b4ac60a63903e9c6a2cb0fd155d "$mb/SecurityPkg/DeviceSecurity/SpdmLib/libspdm"
fetch_extract cmocka cmocka.tar.gz https://codeload.github.com/tianocore/edk2-cmocka/tar.gz/1cc9cde3448cdd2e000886a26acf1caac2db7cf1 "$mb/UnitTestFrameworkPkg/Library/CmockaLib/cmocka"
fetch_extract googletest googletest.tar.gz https://codeload.github.com/google/googletest/tar.gz/86add13493e5c881d7e4ba77fb91c1f57752b3a4 "$mb/UnitTestFrameworkPkg/Library/GoogleTestLib/googletest"
fetch_extract subhook subhook.tar.gz https://codeload.github.com/tianocore/edk2-subhook/tar.gz/83d4e1ebef3588fae48b69a7352cc21801cb70bc "$mb/UnitTestFrameworkPkg/Library/SubhookLib/subhook"

if [ ! -f "$mb/.git/HEAD" ]; then
  git -C "$mb" init -q
  git -C "$mb" config user.name "ios27-build"
  git -C "$mb" config user.email "ios27-build@example.invalid"
  git -C "$mb" add -A
  GIT_AUTHOR_DATE='2026-08-01T00:00:00Z' GIT_COMMITTER_DATE='2026-08-01T00:00:00Z' \
    git -C "$mb" commit -q -m 'pinned mu_basecore with required nested libraries'
fi

echo "UEFI base ready at $ROOT"
du -sh "$ROOT" "$CACHE"
