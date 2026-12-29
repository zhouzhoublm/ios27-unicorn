# Third-party source notices

This device repository contains or builds against these separately licensed projects:

- UniXNU core, DarwinBoot, NativePrelink, NativeUfs, NativeRamBlock, and the Adreno modules: retain their per-file SPDX identifiers and upstream repository licenses.
- NativeMetal, NativeAdreno, and ArmSmmu4K implementations: retain the upstream UniXNU module licenses.
- `kits/NativePrelink/kc_image.py` is copied from the UniXNU XnuPrelink project under its `BSD-2-Clause-Patent` licence; retain the upstream copyright and licence terms.
- iOS 27.0.1 / 24A446 components are obtained from Apple's restore service by `scripts/fetch-restore-assets.py` and the preparation scripts; no Apple restore binaries are included here.
- The Pong driver submodule mirrors declared in `.gitmodules` remain the property of their upstream authors and retain their own licenses.

The device-level license does not replace a component's file-level license.
