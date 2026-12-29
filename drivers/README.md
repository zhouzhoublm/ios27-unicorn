# External SM8475 hardware sources

The iOS 27 board recipe keeps the community `PongPlatform24` component and its
SM8475 hardware code. The original `.gitmodules` in `UniXNU-unicorn-1` mostly
pointed back at the device repository itself, so those URLs were unusable.
This tree restores public mirrors pinned to exact commits so the macOS kernel
workflow can check them out recursively:

| Path | Pinned mirror | Note |
| --- | --- | --- |
| `drivers/ArmCpu` | `andyli386/pong-arm-cpu` | public mirror; commit from the Pong line |
| `drivers/ArmDTPlatform` | `andyli386/pong-arm-dt-platform` | public mirror |
| `drivers/AdrenoMetal` | `andyli386/AdrenoMetal` | public mirror; not enabled by the baseline defconfig |
| `drivers/DarwinBoot24` | `andyli386/pong-darwin-boot24` | public mirror; runtime/payload support |
| `drivers/NativeUfs` | `zhouzhoublm/pong-ufs` | user's fork; pinned to `unicorn-usblog-iomap` (`4508d3e2`) which exports `native_pong_io_map` for xnu-12377 |
| `drivers/PongAdreno` | `andyli386/pong-adreno` | public mirror; disabled in the baseline defconfig |
| `drivers/PongMetal` | `andyli386/pong-metal` | public mirror; disabled in the baseline defconfig |
| `drivers/PongPower` | `andyli386/pong-power` | public mirror; enabled by `CONFIG_XNU_PONG_POWER=y` |
| `drivers/PongUsb` | `andyli386/pong-usb` | public mirror |
| `drivers/PongWifi` | `andyli386/pong-wifi` | public mirror; Wi-Fi is off in the baseline defconfig |

Pinned commits recorded as gitlinks in the merged commit:

- `ArmCpu` `ac65513a780255a8b6771ae280068ef9586497d7`
- `ArmDTPlatform` `09ecfcf62ea109c036500d8a1dbf88ef234831b8`
- `AdrenoMetal` `85832c3afdbc289f95b1939cd47ef8c33d87d0d5`
- `DarwinBoot24` `86d300d3b21489b473973199b5b4ff3e77acfb2a`
- `NativeUfs` `4508d3e2c8714aafe4865dc4b68952b7ad68222d`
- `PongAdreno` `3e8ffa2424e7915a1cc35da14b043057a87707e7`
- `PongMetal` `ccdbc294a9fa95b341fa6f926870ca07ddc663a4`
- `PongPower` `c37179ed12ba7f981b2b088aea482b969085eb84`
- `PongUsb` `6070a991b58f03f7062f6c9757343ffaceb1f631`
- `PongWifi` `d2e33ca6e0f6a3b3e7881a45ab36c6920e7afb07`

`drivers/NativeRamBlock` is optional; `CONFIG_XNU_NATIVE_RAM_BLOCK=n` in
`unicorn_ios27_defconfig`, and the native kernel build path does not invoke
its builder when that option is disabled. It is not declared as a submodule.

`drivers/PongBootCapture` is a header-only diagnostic dependency included by
the pinned `PongPower.cpp`. Its header, README and MIT `LICENSE` are vendored
verbatim from the public `QPRS-6/iPadOS18-liuqin` tree at commit
`2b7aaa3491a52c9544d1f0ea78da5096e52700e3` (`drivers/PongBootCapture/PongBootCapture.h`,
git blob `6b333eef98d3`). It is hardware diagnostic code, not an OS profile.

The mirrors are third-party public repositories, not copies created by this
merge. They are pinned to the commits listed in `.gitmodules`; do not silently
move them to newer commits. A full build still needs a macOS runner with Xcode,
the pinned UniXNU/XnuPrelink tooling and the local platform inputs described in
[the build notes](../docs/wsl.md). A successful checkout is not proof that every
hardware option compiles or works on the phone.
