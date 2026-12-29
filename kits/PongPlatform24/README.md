# PongPlatform24

`PongPlatform24` is the retained component identity for the community SM8475
hardware aggregate used by unicorn iOS 27.0.1. It covers Adreno 730/A730,
QCA6490, UFS, input and power plumbing inherited from the Pong/unicorn work.
The name is historical; it is not an upstream Adreno740 or WCN7850 claim.

The actual hardware sources and build helpers are found in the device
repository's `drivers/`, `patches/` and `scripts/`. External driver source
checkouts are documented in [drivers/README.md](../../drivers/README.md).
Some imported script filenames still contain `ipados18`; those are
compatibility names, not a selected OS baseline.

`build-kernel.py` runs `scripts/build-pong-profile-kernel.py` from
`UNIXNU_DEVICE`, stages the Pong aggregate at the path selected by
`board.toml [kernel.prelink].kernel`, and is the entry used by the existing
WSL kernel workflow. `build-with-runtime.py` is the catalog-selected wrapper
that creates a build overlay before calling `build-kernel.py`.

The iOS 27 merged baseline was not rebuilt from a clean checkout during the
repository merge. Always separate a host-build report from device evidence.
