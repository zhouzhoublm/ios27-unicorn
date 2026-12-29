# unicorn iOS 27 device repository

This repository is the Xiaomi 12S Pro (unicorn, SM8475) device port for
UniXNU iOS 27.0.1 / 24A446. It has one OS baseline only.

## Scope and evidence

- Target hardware is unicorn / 2206122SC / SM8475 / 12 GiB. The Apple input is
  iPhone17,1 / D93AP / 24A446; do not change the identity to an iPad profile.
- Keep the OS, SoC and board layers separate. The SM8475 seed is under
  `migration/format2/soc-seed`; the OS profile is under `os-profiles/`.
- `PongPlatform24`, `XNU_PONG_*`, `pong_*` boot arguments and some `*18`
  userland symbols are retained compatibility names for shared SM8475 code.
  Explicit `ipados18`-named scripts and paths were renamed to `ios27` in the
  merged kernel chain. Do not treat compatibility names as a second OS
  baseline and do not rename ABI symbols casually.
- Do not revive iPadOS 16/18 profiles, defconfigs, patch series, or workflows.
  Historical iPadOS details were intentionally removed in the iOS 27 merge.
- Keep host build results separate from device observations. A compiled kernel
  or a successful Fastboot command is not proof that display, touch, GPU,
  Wi-Fi, audio or userspace works.
- Do not claim a build or boot level that is not backed by the manifest, a
  report, or a cited observation. The latest verified device state is the lc12
  launchd/PID 1 result; lc13 was built but not booted.

## Device and credentials

- Device tests default to `fastboot boot` (RAM only). Never run
  `fastboot flash persist`, `fastboot flash all`, or blind partition writes.
- Never flash or erase userdata, metadata, iosroot, boot slots or other
  partitions without a fresh backup, verified geometry, and an explicit current
  instruction. The published `[userdata]` values are measurements, not
  permission to write.
- The dedicated `iosroot` partition is currently empty in the collected
  evidence. Do not assume an iOS installation exists there.
- Never commit Apple IPSW files, decrypted system images, vendor firmware,
  private logs, `UNIXNU_UNIQUE_CHIP_ID`, `.github-token`, personal identifiers,
  generated userdata images, or build artifacts. Use ignored local paths.
- Do not print tokens or put credentials in URLs, logs, issues or commits.

## Build and compatibility

- The board selects `os-profiles/ios-27.0.1-24A446`, `feeds.toml` and
  `configs/unicorn_ios27_defconfig`. `unicorn_ios27_ci_defconfig` is only for
  compile validation, not for booting the phone.
- The single XNU device series is `patches/xnu-ipados27/series`; it is a rebased
  12377 aggregate. `patches/lc13-hostname-trace.patch` is an optional local
  diagnostic patch, not part of the automatic series. Check it both ways with
  `git -C "$XNU" apply --reverse --check` and `--check` before applying.
- `manifests/lc13.json` fingerprints the local lc13 worktree relative to
  `ac9718fb...`. It is a verification aid; it does not contain the source code
  of unpublished local changes. Never clean or reset a developer tree just to
  make that check pass.
- `.gitmodules` restores ten public Pong driver mirrors with exact gitlink
  pins. `NativeRamBlock` (disabled in the baseline defconfig and not called by
  the native path) is intentionally absent. The header-only
  `drivers/PongBootCapture` dependency is vendored with its MIT licence from a
  pinned public fork because the pinned PongPower includes it. See
  `drivers/README.md`; do not replace the pins with moving branches.
- Keep boot command lines under the DarwinBoot 1024-byte buffer. Shorten
  optional logging first; never truncate functional boot arguments.

## Validation

Run at least:

```sh
python3 scripts/check.py
python3 -m compileall -q scripts kits
```

If `dtc` is available, also build `dts/unicorn.dts` and compare the artifact
with the documented reference. Report any check that could not run instead of
silently skipping it.
