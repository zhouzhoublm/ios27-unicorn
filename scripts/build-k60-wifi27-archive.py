#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2026, UniXNU contributors.
"""Build the K60 iOS 27 QCA6490 Wi-Fi archive (libPongWifiNative.late.a) on Linux WSL.

Combines:
  - libPongAth11k.a (Linux v7.0.14 ath11k + MHI + QMI + QRTR + Ath12kWifi 28de7b9 station)
  - PongWifiPlatform.cpp (SM8475 PCIe0 cold link, SMMU SID 0x1c01, MSI SPI140, SPMI v7)
  - PongWifiNet.cpp (ifnet + Apple80211, lazy metaclass init)
  - QcomRpmhCompat.c (delegates qcom_cmd_db_find to K60PmicRail.c's k60_cmd_db_find)
  - PongWifiFirmware.bin (PWF2 pack of device-extracted qca6490 firmware in __KLDDATA,__k60wifi)
"""
import argparse
import json
import os
import struct
import subprocess
import sys
from pathlib import Path


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tree", type=Path, required=True)
    p.add_argument("--ath11k", type=Path, default=Path("/opt/k60/build/wifi-ios27/ath11k/libPongAth11k.a"))
    p.add_argument("--firmware", type=Path, default=Path("/opt/k60/project/build/firmware/k60-wifi"))
    p.add_argument("--shared", type=Path, default=Path("/opt/k60/upstream/Ath12kWifi-28de7b9"))
    p.add_argument("--output-dir", type=Path, default=None)
    args = p.parse_args()

    root = Path(os.environ.get("K60_DEVICE_REPO", "/opt/k60/project/repos/UniXNU-mondrian"))
    tree = args.tree.resolve()
    out = (args.output_dir or tree / "build/k60-wifi27").resolve()
    out.mkdir(parents=True, exist_ok=True)

    if not args.ath11k.is_file():
        raise SystemExit(f"missing libPongAth11k.a at {args.ath11k}")
    if not (args.firmware / "amss20.bin").is_file():
        raise SystemExit(f"missing QCA6490 firmware at {args.firmware}")

    # Generate board header from mondrian-wifi-sm8475.json
    profile = json.loads((root / "configs/mondrian-wifi-sm8475.json").read_text())
    header = "struct PongWifiPhyEntry {unsigned off,value,delay;};\nstatic constexpr PongWifiPhyEntry kPongWifiPhy[]={\n"
    header += "".join("{%d,%d,%d},\n" % tuple(e) for e in profile["pcie"]["phy_sequence"]) + "};\n"
    header += "struct PongWifiRail {const char *name;unsigned mv,maxMv,ppid,type,subtype;};\nstatic constexpr PongWifiRail kPongWifiRails[]={\n"
    for e in profile["rails"]:
        physical = e.get("physical", {})
        ppid = (physical.get("spmi_slave", 0) << 8) | physical.get("peripheral", 0)
        header += "{%s,%d,%d,%d,%d,%d},\n" % (
            json.dumps(e["resource"]), (e["request"][0] + 999) // 1000,
            e["request"][1] // 1000, ppid, physical.get("type", 0), physical.get("subtype", 0)
        )
    for e in profile["pcie"]["analogue_rails"]:
        header += "{%s,%d,%d,0,0,0},\n" % (
            json.dumps(e["resource"]), (e["microvolts"] + 999) // 1000, e["microvolts"] // 1000
        )
    header += "};\n"
    domain = profile["pcie"]["power_domain"]
    header += "static constexpr unsigned kPongPcieCollapseVote=%du,kPongPcieCollapseMask=%du;\n" % (
        domain["collapse_vote"] - 0x100000, 1 << domain["collapse_bit"]
    )
    pcie = profile["pcie"]
    for name, value in (
        ("kPongPciePhyStatus", pcie["phy_status_offset"]),
        ("kPongPciePhyStatusMask", 1 << pcie["phy_status_bit"]),
        ("kPongPciePhyPowerDown", pcie["phy_power_down_offset"]),
        ("kPongPcieAuxMhz", pcie["aux_clock_mhz"]),
        ("kPongPcieEpLatencyMs", pcie["endpoint_latency_ms"]),
        ("kPongPcieTargetSpeed", pcie["target_link_speed"]),
        ("kPongPciePerstDelayUs", pcie["perst_delay_us"]),
    ):
        header += "static constexpr unsigned %s=%du;\n" % (name, value)
    (out / "PongWifiInputs.h").write_text(header)
    (out / "PongWifiTestInputs.h").write_text(
        "static constexpr unsigned kWifiTestSsidBytes=0,kWifiTestKeyBytes=0;\n"
        "static const unsigned char kWifiTestSsid[]={0};\n"
        "static const unsigned char kWifiTestKey[]={0};\n"
    )

    # PWF2 firmware container in __KLDDATA,__k60wifi (keep only ath11k HW2.1 inputs)
    def keep_fw(p: Path) -> bool:
        n = p.name
        return n in ("amss20.bin", "m3.bin", "regdb.bin", "regdb_xiaomi.bin") or n.startswith(("bdwlan.", "bdwlang."))
    fw = sorted(f for f in args.firmware.iterdir() if f.is_file() and keep_fw(f))
    entries = []
    at = (8 + len(fw) * 40 + 4095) & ~4095
    for f in fw:
        name = f.name.encode()
        size = f.stat().st_size
        if len(name) > 31:
            raise SystemExit(f"firmware name too long: {f.name}")
        entries.append((name, at, size, f))
        at = (at + size + 4095) & ~4095
    pack = out / "PongWifiFirmware.bin"
    with pack.open("wb") as fp:
        fp.write(b"PWF2" + struct.pack("<I", len(entries)))
        for name, off, size, _ in entries:
            fp.write(struct.pack("<32sII", name, off, size))
        for _, off, size, path in entries:
            fp.seek(off)
            fp.write(path.read_bytes())
    asm = out / "PongWifiFirmware.s"
    asm.write_text(
        ".section __KLDDATA,__k60wifi\n.p2align 12\n"
        ".globl _pong_wifi_firmware\n_pong_wifi_firmware:\n"
        f'.incbin "{pack}"\n'
        ".globl _pong_wifi_firmware_end\n_pong_wifi_firmware_end:\n"
    )

    # Compat headers
    (out / "QcomRpmh.h").write_text(
        "#pragma once\n#include <stdint.h>\n#include <stddef.h>\n"
        '#ifdef __cplusplus\nextern "C" {\n#endif\n'
        "typedef struct { uint32_t address; uint32_t level_count; uint16_t levels[32]; } QcomRpmhResource;\n"
        "int qcom_cmd_db_find(const uint8_t *db, size_t len, const char *name, QcomRpmhResource *out);\n"
        "#ifdef __cplusplus\n}\n#endif\n"
    )
    (out / "QcomRpmhCompat.c").write_text(
        '#include "QcomRpmh.h"\n#include "K60PmicRail.h"\n#include <string.h>\n'
        "int qcom_cmd_db_find(const uint8_t *db, size_t len, const char *name, QcomRpmhResource *out) {\n"
        "    K60RpmhResource r; memset(&r, 0, sizeof(r));\n"
        "    int rc = k60_cmd_db_find(db, len, name, &r);\n"
        "    if (rc != K60RpmhOk) return rc;\n"
        "    out->address = r.address;\n"
        "    out->level_count = r.level_count > 32 ? 32 : r.level_count;\n"
        "    memcpy(out->levels, r.levels, out->level_count * sizeof(uint16_t));\n"
        "    return 0;\n"
        "}\n"
    )
    (out / "mbuf_compat.h").write_text(
        "#pragma once\n#include <stdint.h>\n#ifdef __cplusplus\n"
        "struct mbuf; struct __mbuf;\n"
        'extern "C" void m_add_hdr_crumb(struct mbuf *, uint64_t, uint64_t);\n'
        'extern "C" void m_add_hdr_crumb_chain(struct mbuf *, uint64_t, uint64_t);\n'
        "static inline void m_add_hdr_crumb(struct __mbuf *m, uint64_t a, uint64_t b) {\n"
        "    m_add_hdr_crumb(reinterpret_cast<struct mbuf *>(m), a, b); }\n"
        "static inline void m_add_hdr_crumb_chain(struct __mbuf *m, uint64_t a, uint64_t b) {\n"
        "    m_add_hdr_crumb_chain(reinterpret_cast<struct mbuf *>(m), a, b); }\n"
        "#endif\n"
    )

    rec = json.loads((tree / "build/sheng-source-storage/NativeUfs.command.json").read_text())
    meta = next(tree.glob("build/xnu/ios-obj/*/iokit/DEVELOPMENT/meta_features.h"))
    cwd = str(meta.parent)

    def build_cmd(src, obj, c_mode=False, extra=()):
        cmd = []
        skip = False
        for i, tok in enumerate(rec):
            if skip:
                skip = False
                continue
            if i == 0:
                cmd.append(tok)
                continue
            if c_mode and tok in (
                "-xc++", "--driver-mode=g++", "-std=gnu++2b", "-std=gnu++20", "-std=gnu++17",
                "-fsized-deallocation", "-fapple-kext", "-fc++-static-destructors=none", "-fno-rtti",
            ):
                continue
            if tok in ("-o", "-MF", "-MT", "-MQ"):
                skip = True
                continue
            if tok in ("-c", "-MD", "-MMD", "-MP", "-Werror", "-Weverything"):
                continue
            if tok.endswith((".c", ".cpp", ".m", ".mm", ".s", ".S")):
                continue
            cmd.append(tok)
        if c_mode:
            cmd += ["-xc", "-std=gnu11"]
        cmd += [
            "-I", str(args.shared / "include"),
            "-I", str(root / "drivers/PongPower"),
            "-I", str(out),
            "-Wno-unused-parameter", "-Wno-sign-conversion", "-Wno-deprecated-declarations",
            "-Wno-missing-designated-field-initializers",
            *extra, "-c", str(src), "-o", str(obj),
        ]
        return cmd

    clang = rec[0]
    run([clang, "--target=arm64e-apple-ios27.0", "-mios-version-min=27.0", "-c", asm, "-o", out / "PongWifiFirmware.o"])
    run(build_cmd(out / "QcomRpmhCompat.c", out / "QcomRpmhCompat.o", c_mode=True), cwd=cwd)
    run(build_cmd(root / "drivers/PongWifi/PongWifiPlatform.cpp", out / "PongWifiPlatform.o"), cwd=cwd)
    run(build_cmd(root / "drivers/PongWifi/PongWifiNet.cpp", out / "PongWifiNet.o",
                  extra=("-include", str(out / "mbuf_compat.h"))), cwd=cwd)

    # Lazy metaclass init for PongWifiNet.o
    raw = bytearray((out / "PongWifiNet.o").read_bytes())
    offset = 32
    symcmd = None
    for _ in range(struct.unpack_from("<I", raw, 16)[0]):
        kind, length = struct.unpack_from("<II", raw, offset)
        if kind == 0x19:
            for i in range(struct.unpack_from("<I", raw, offset + 64)[0]):
                section = offset + 72 + 80 * i
                if raw[section:section + 16].rstrip(b"\0") == b"__mod_init_func":
                    raw[section:section + 16] = b"__pong_init".ljust(16, b"\0")
                    sf = struct.unpack_from("<I", raw, section + 64)[0]
                    struct.pack_into("<I", raw, section + 64, sf & ~255)
        elif kind == 2:
            symcmd = offset
        offset += length
    symoff, count, stroff, strsize = struct.unpack_from("<4I", raw, symcmd + 8)
    for i in range(count):
        at = symoff + 16 * i
        n = stroff + struct.unpack_from("<I", raw, at)[0]
        end = raw.index(0, n)
        if raw[n:end] == b"__GLOBAL__sub_I_PongWifiNet.cpp":
            new = b"_PongWifiNetStaticInit\0"
            struct.pack_into("<I", raw, at, strsize)
            raw[at + 4] |= 1
            raw.extend(new)
            struct.pack_into("<I", raw, symcmd + 20, strsize + len(new))
            break
    else:
        raise SystemExit("PongWifiNet constructor not found")
    (out / "PongWifiNet.late.o").write_bytes(raw)

    libtool = os.environ.get("LIBTOOL", "/opt/k60/toolchain/CommandLineTools/usr/bin/libtool")
    archive = out / "libPongWifiNative.late.a"
    archive.unlink(missing_ok=True)
    run([libtool, "-static", "-o", archive, args.ath11k,
         out / "PongWifiPlatform.o", out / "PongWifiNet.late.o",
         out / "PongWifiFirmware.o", out / "QcomRpmhCompat.o"])
    print(f"OK {archive} ({archive.stat().st_size} bytes, {len(entries)} fw files)")


if __name__ == "__main__":
    main()
