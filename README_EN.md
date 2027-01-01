# UniXNU-mondrian

UniXNU device support repository for the Redmi K60 (codename **mondrian**, Qualcomm **SM8475**).

**Current goal: iOS 27.0.1 (24A446, iPhone17,2 identity, arm64e) on xnu-12377 (Darwin 25.5.0) up to SpringBoard, then bring the hardware up lane by lane.**

[中文版](README.md)

> Last updated: 2026-12-27. Detailed status: [`docs/engineering/STATUS.md`](docs/engineering/STATUS.md); overall plan: [`docs/engineering/PORTING-PLAN.md`](docs/engineering/PORTING-PLAN.md); workflow: [`docs/engineering/WORKFLOW.md`](docs/engineering/WORKFLOW.md).

- `main` is the only iOS 27 baseline, currently hardware-verified up to **`nm-v29-wifi27`** (iOS 27.0.1 / 24A446): stable lock screen and home screen, pure-native `NativeAdrenoMetalV2` GPU (`AIR → NIR → IR3 → PM4`) with DPU direct scanout, Goodix GT9916R single-finger touch, PMIC physical buttons (power lock/wake), physical battery & charging telemetry via ADSP PAS1 Route A (`IOPMPowerSource`), QCA6490 Bluetooth (discovery / SSP pairing / persistent Classic link keys), and QCA6490 Wi-Fi (live `wifid` scan and connectivity). See the 2026-12-25 conclusion in [`STATUS.md`](docs/engineering/STATUS.md).
- Audio (iOS 27): in-progress debug work is isolated on the **`feat/audio-ios27-wip`** branch so `main` stays on the verified `nm-v29-wifi27` baseline. Offline analysis located `VirtualAudio.plugin`'s `AllowOnlyNull` / `'srzl'` gate and native `Device_Thunderbolt_Aspen` path for follow-up contributors.
- Cross-platform build note: `seed/k60-data-seed.dbr` (32 MiB; regeneration requires macOS `hdiutil`/`diskutil`) and `scripts/xnu-fileset-reference/mach.release.bcm2837.unstripped.noctf` (15.5 MiB; regeneration requires macOS Xcode 26.5 `--lto`) are carried directly in this repository, so **normal Linux / WSL builds do not require a Mac**. No Apple IPSW, DMG, or private keys are included.
- Thanks to **Emilelu**, **yibiya (sduuub)**, **xNekom**, **Chengdong-Yu**, **XTOM0706**, **Seanding1998**, **Ken-u**, **mzyxsl**, and the **UniXNU** community; see [`CREDITS.md`](CREDITS.md) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for full provenance and acknowledgements.
- Backlight: the minimal AppleARMBacklight service and the iPadOS 27 calibration properties are published; the user visually confirmed true panel sleep/wake (`0x28→0x10` / `0x11→0x29`). Normal brightness control still does not work (301 `0x51` writes all `rc=0`, but the panel stays unchanged); it is paused and the experimental commit was reverted to `b886960a`. The next item in the project order is touch (Goodix GT9916R).
- The `unixnu` partition already holds the 27 three-window image (34,359,738,368 B; OS / SystemOS / Data all four `cmp -n` checks MATCH).
- The old iOS 16.6.1 configs remain in `configs/mondrian_defconfig` etc. for reference, but are no longer the main line. The 27-line blocker record is [`docs/engineering/IOS27-FLIGHT-BLOCKERS.toml`](docs/engineering/IOS27-FLIGHT-BLOCKERS.toml).

## Eight-step progress

> The table below is generated from `docs/research/EIGHT-STEPS.toml` and is the historical **iOS 16.6.1** evidence, not the current iOS 27 status. For the current status see the 2026-12-15 conclusion in [`docs/engineering/STATUS.md`](docs/engineering/STATUS.md); [`docs/research/EIGHT-STEPS-27.toml`](docs/research/EIGHT-STEPS-27.toml) is still the November research ledger (no display/touch entries yet).

<!-- EIGHT-STEP-TABLE:BEGIN -->
| Hardware | ① Same model | ② Official | ③ Reverse | ④ Wide search | ⑤ Plan | ⑥ Deep dive | ⑦ Local verify | ⑧ On device | Status |
|---|---|---|---|---|---|---|---|---|---|
| **Touch (Goodix GT9916R / BERLIN)** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **All eight steps pass** |
| **GPU (Adreno 730v3 / Metal)** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | Ready to flash (⑦ verified) |
| **存储（UFS 3.1 / unixnu 三窗分区）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **All eight steps pass** |
| **显示（m11a 面板 / DSI / 背光 / 120Hz）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **All eight steps pass** |
| **亮度（12-bit DBV / 背光一致性）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **All eight steps pass** |
| **固件与启动链（UEFI / DarwinBoot / payload）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **All eight steps pass** |
| **按键（power / volume）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **All eight steps pass** |
| **蓝牙（QCA6490 / HCI over UART）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | Parked (flash gate excludes it) |
| **无线（QCA6490 / PCIe + MHI）** | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ❌ | ❌ | Parked (flash gate excludes it) |
| **音频（WCD938x + AW88261 / ADSP PAS1）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ | Parked (flash gate excludes it) |
| **电池（IOPMPowerSource / PMIC GLINK）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | Ready to flash (⑦ verified) |
| **Charging / battery protocol (qti_battery_charger + pmic_glink)** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | Ready to flash (⑦ verified) |
| **USB（DWC3 复合设备 / 控制台 / 回环）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **All eight steps pass** |
| **thermal** | ✅ | ✅ | ❌ | ✅ | ✅ | ❌ | ◐ | ✅ | device-verified |
| **蜂窝（X70 modem / DXE 载具 / QRTR）** | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ | ❌ | In progress |
| **壁纸 / 换壁纸后进不去系统 / 桌面小组件（SpringBoard·PosterBoard·WallpaperKit）** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | Ready to flash (⑦ verified) |
| CPU | — | — | — | — | — | — | — | ✅ | device-verified (no record) |
| Power | — | — | — | — | — | — | — | ✅ | device-verified (no record) |
| Diagnostics | — | — | — | — | — | — | — | ✅ | device-verified (no record) |
| USB | — | — | — | — | — | — | — | ✅ | device-verified (no record) |
| Baseband | — | — | — | — | — | — | — | — | planned |
| DSP | — | — | — | — | — | — | — | — | planned |

> ✅ done　◐ partial　❌ not done　— no record
>
> Generated by `scripts/render-eight-step-table.py` from `docs/research/EIGHT-STEPS.toml`; `--check` verifies both README files against the data.
> Step definitions: [`docs/engineering/EIGHT-STEP-SPEC.md`](docs/engineering/EIGHT-STEP-SPEC.md).
<!-- EIGHT-STEP-TABLE:END -->

## Building

iOS 27:

```bash
K60_DEVICE_INPUT=/path/to/isolated-device-input \
K60_OUT=/path/to/isolated-out \
UNIXNU=/opt/k60/trees/ios27-fw UNIXNU_OUT=/opt/k60/trees/ios27-out \
UNIXNU_UEFI=/path/to/uefi-mondrian \
bash scripts/build-ios27-linux.sh
```

A successful build must verify the new `kernel.macho` hash, the declared payload transform and the `boot.img` manifest together; a zero exit code from the wrapper alone does not prove success.
The archived 16.6.1 line still uses `scripts/build-strict.sh <tag> --fd <verified.fd>` (the only legal experiment entry point).

## Gates

`scripts/check-rules.py` runs every gate registered in [`docs/engineering/RULES.toml`](docs/engineering/RULES.toml) (hard rules, pitfall gates, upstream triage, input sync, snapshot tags: 207 rules today). `build-strict.sh` also embeds these checks:

<!-- GATE-TABLE:BEGIN -->
| Gate | What it checks |
|---|---|
| `scripts/check-build-env.py` | The build environment is complete (Darwin tool shims, fakeroot; P-185) |
| `scripts/eight-step-gate.py` | Eight-step evidence is complete; `build` needs ①–⑥, `flash` needs ①–⑦ plus the ⑧ prediction |
| `scripts/check-kernel-archives.py` | Every force-loaded archive actually reached the kernel (P-190) |
| `scripts/check-metal-blob.py` | The Metal plugin container is self-consistent (magic/entry count/alignment/no overlap) |
| `scripts/check-image-args.py` | The image command line is ≤607 B, with no `debug=1`/`epoch=1` and no undeclared arguments |
| `scripts/verify-boot-image.py` | The boot image unpacks; kernel/payload slots match the manifest |
| `scripts/render-eight-step-table.py --check` | The README table matches `EIGHT-STEPS.toml` |
| `scripts/check-docs.py` | Documentation index and links are complete (★36) |
| `scripts/check-readme.py` | README bilingual mutual links, dates not older than STATUS, gate table not stale |
<!-- GATE-TABLE:END -->

`check-readme.py` reconciles this table against the embedded gates in `build-strict.sh`: a new gate missing from the table, or a table entry naming a nonexistent script, fails.

## Data safety

- Use `fastboot boot` only (temporary RAM boot); **never flash a partition**.
- XNU root/Data live in the dedicated `unixnu` partition, never in Android `userdata`.
- **Never** run `fastboot flash persist` / `flash all` (permanent TEE key damage).

## Working discipline

1. **Eight-step pipeline**: same model → official → reverse → wide search → plan → deep dive → verify → on device. Nothing flies with a missing step ([`docs/engineering/EIGHT-STEP-SPEC.md`](docs/engineering/EIGHT-STEP-SPEC.md)).
2. **Search for an existing implementation first**: check `UniXNU/components.toml`, the [driver repository list](https://unixnu.com/zh/drivers/repositories), and run `scripts/check-capability-reuse.py` (hard rule 20).
3. **Record every pitfall**: [`docs/engineering/PITFALLS.md`](docs/engineering/PITFALLS.md); the Lead allocates the id in [`docs/engineering/PITFALL-IDS.md`](docs/engineering/PITFALL-IDS.md) first.
4. **Commit changes and push milestones**; force-push and `worktree prune`/`gc`/`repack` are forbidden (hard rule 18, P-203).
5. **The Lead schedules all device flights**; attach serial/screen capture before every `fastboot boot`.

## Layout

| Path | Contents |
|---|---|
| `board.toml` | `schema_version = 2` device configuration, components and `os_overrides` |
| `porting.toml` | Subsystem records (source for the official device page) |
| `configs/` | `mondrian_defconfig` (16.6.1) and `mondrian_ios27_defconfig` (27) |
| `dts/mondrian.dts` | Board device tree (SoC nodes come from the feed) |
| `patches/xnu-12377/` | iOS 27 patches and `series` (one of four layers) |
| `patches/xnu/` | Archived 16.6.1 patches and `series` |
| `drivers/` | PongAdreno / NativeUfs / NativeRamBlock / ArmCpu / ArmDTPlatform |
| `kits/` | In-tree kits (`VerifiedRoot`, `mondrian` probes) |
| `scripts/` | Build, gates and one-off tools |
| `docs/engineering/` | Hard rules, pitfalls, status, plan and workflow |
| `docs/research/` | Eight-step evidence, reference ledger and research |

## Four-layer repository model

### 1. How the four repositories work together

| Layer | Repository | Role | Required? | How it connects |
|---|---|---|---|---|
| Device | [lwhhz/UniXNU-mondrian](https://github.com/lwhhz/UniXNU-mondrian) (this repo) | `board.toml`, `dts/mondrian.dts`, patches, drivers, build entry | **Required** | **`main`** = verified `nm-v29-wifi27` baseline; **`feat/audio-ios27-wip`** = active audio WIP |
| Framework | [lwhhz/UniXNU](https://github.com/lwhhz/UniXNU) (upstream [UniXNU/UniXNU](https://github.com/UniXNU/UniXNU)) | `unixnu` CLI, iOS 27 profile, `payload.py` (1023 B cmdline), catalog | **Required** | Passed via `UNIXNU=/path/to/UniXNU` to `scripts/build-ios27-linux.sh` |
| Firmware | [lwhhz/uefi-mondrian](https://github.com/lwhhz/uefi-mondrian) | EDK2 / Mu-Silicium + `DarwinBoot` (256 MB kernel read, `VROOTB01`) | **Required for `boot.img`** | Passed via `UNIXNU_UEFI=/path/to/uefi-mondrian` to `scripts/build-ios27-linux.sh`, produces `SILICIUM_UEFI.fd` |
| SoC | [xNekom/UniXNU-sm8475-common](https://github.com/xNekom/UniXNU-sm8475-common) (mirror [lwhhz/UniXNU-sm8475-common](https://github.com/lwhhz/UniXNU-sm8475-common)) | `soc.toml`, `configs/sm8475.config`, `dts/sm8475.dtsi`, `patches/xnu-12377/` | **Auto-fetched** | [`feeds.toml`](feeds.toml) automatically pulls `xNekom` commit `20a30fd` (carries `xnu-12377` patches); `lwhhz/UniXNU-sm8475-common` is kept as the base SoC reference/mirror |

> Published for community continuation; original `Emilelu/*` repositories remain preserved as the `emilelu` remote and fork parent. See [`CREDITS.md`](CREDITS.md) for full provenance.

### 2. Quick start for new contributors

```bash
# 1. Clone the 3 required repos (the SoC repo is fetched automatically via feeds.toml)
git clone https://github.com/lwhhz/UniXNU-mondrian.git
git clone --recurse-submodules https://github.com/lwhhz/UniXNU.git
git clone --recurse-submodules https://github.com/lwhhz/uefi-mondrian.git

# 2. Switch to the audio WIP branch only if continuing audio bring-up
# git -C UniXNU-mondrian checkout feat/audio-ios27-wip

# 3. Prepare local-only inputs (macOS-generated seed/k60-data-seed.dbr and carried LTO reference are already included in this repo, so Linux/WSL builds need no Mac; no Apple/vendor private binaries are stored in Git):
#    - iPhone17,2_27.0.1_24A446_Restore.ipsw  (UNIXNU_IPSW=)
#    - ADSP / Wi-Fi firmware from your own K60, plus built NativeAdrenoMetal.bundle and trustcache
#    - (Optional, macOS required only to regenerate those two files: k60-make-data-seed.py and build-fileset-release-reference.py --lto)

# 4. Build on Linux / WSL
UNIXNU=$PWD/UniXNU \
UNIXNU_UEFI=$PWD/uefi-mondrian \
UNIXNU_OUT=$PWD/ios27-out \
bash UniXNU-mondrian/scripts/build-ios27-linux.sh
```

> Always use `fastboot boot <boot.img>` (temporary RAM boot) — **never** `fastboot flash`. Keep the tree clean and ensure `scripts/check-aoci-index.py` passes before building.

## Branches

`main` is the only baseline; historical lines start with `archive/` (e.g. `archive/ios16-20261120`). Every unmerged branch is registered in [`docs/engineering/BRANCH-REGISTRY.toml`](docs/engineering/BRANCH-REGISTRY.toml) with purpose / merge plan / flight state; `check-branch-registry.py` rejects unregistered branches.

## Documentation

| Document | Contents |
|---|---|
| [`docs/INDEX.md`](docs/INDEX.md) | Documentation entry point: reading order, full catalogue, gate commands |
| [`docs/engineering/STATUS.md`](docs/engineering/STATUS.md) | Hardware status and change log |
| [`docs/engineering/PORTING-PLAN.md`](docs/engineering/PORTING-PLAN.md) | Overall plan: four layers, boot chain, gaps, artifacts and rollback |
| [`docs/engineering/WORKFLOW.md`](docs/engineering/WORKFLOW.md) | Workflow: rules, eight steps, build/flight, DSH multi-lane collaboration |
| [`docs/engineering/EIGHT-STEP-SPEC.md`](docs/engineering/EIGHT-STEP-SPEC.md) | Eight-step specification |
| [`docs/engineering/BOOT-PROCEDURE.md`](docs/engineering/BOOT-PROCEDURE.md) | Single entry point for booting (hard rule 8) |
| [`docs/engineering/IOS-SCOPE.md`](docs/engineering/IOS-SCOPE.md) | iOS migration scope: transferable work only |
| [`docs/engineering/PITFALLS.md`](docs/engineering/PITFALLS.md) | Pitfall log P-01–P-325 |
| [`docs/engineering/HARD-RULES.md`](docs/engineering/HARD-RULES.md) | Hard rules ★1–★37 |
| [`CREDITS.md`](CREDITS.md) | Contributors and all external sources |
| [`README.md`](README.md) | Chinese |

**Handover reading order**

2. [`docs/engineering/PROJECT-AGENTS.md`](docs/engineering/PROJECT-AGENTS.md) — the long form
3. [`docs/engineering/PORTING-PLAN.md`](docs/engineering/PORTING-PLAN.md) — four-layer plan, boot chain, gaps, rollback
4. [`docs/engineering/WORKFLOW.md`](docs/engineering/WORKFLOW.md) — build, boot, evidence, multi-lane workflow
5. [`docs/engineering/COLLABORATION-RULES.md`](docs/engineering/COLLABORATION-RULES.md) — parallel-lane rules
6. [`docs/engineering/FIRST-BOOT-PLAYBOOK.md`](docs/engineering/FIRST-BOOT-PLAYBOOK.md) — first boot order and criteria
7. [`docs/engineering/FAILURE-MODE-MATRIX.md`](docs/engineering/FAILURE-MODE-MATRIX.md) — symptom to next action
8. [`docs/engineering/EARLY-BOOT-EVIDENCE-PLAN.md`](docs/engineering/EARLY-BOOT-EVIDENCE-PLAN.md) — early boot evidence
9. [`docs/INDEX.md`](docs/INDEX.md) — full document index
10. [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) — third-party code and licences
Cognition index: [`aoci.txt`](aoci.txt) / [`aoci.code.txt`](aoci.code.txt), checked by `scripts/check-aoci-index.py` (1050 paths).

## License

Device-level code is BSD-2-Clause-Patent. Imported components keep their SPDX tags and original licenses.
External sources are listed in [`CREDITS.md`](CREDITS.md).
