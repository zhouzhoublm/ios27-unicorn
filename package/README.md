# Package inputs

`unixnu`/Pong packaging writes generated contents under ignored `out/` directories.
This source repository does not contain a prebuilt kernel package, Apple restore
component, trust cache, ramdisk, userdata image, firmware blob or IPSW.

The single selected OS profile is `ios-27.0.1-24A446`; its Apple inputs are
iPhone17,1 iOS 27.0.1 / `24A446`, while the target device is Xiaomi 12S Pro
(unicorn / SM8475). The generic package step is not a replacement for the
iOS 27 arm64e fileset prelink and the board's Pong aggregate build; only treat
a locally verified report and artifacts as evidence.

For package experiments, use the local-only volume layout and platform seed.
Never commit `private-inputs/volume-layout.json`, the seed, images or logs.
