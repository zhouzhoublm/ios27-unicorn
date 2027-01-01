#!/usr/bin/env python3
"""Build the K60 iOS 27 touch input archive for the prepared XNU tree.

Called by board.toml [kernel].archives as `build-k60-input-archive.py --tree .`.
The archive carries:
  * K60GoodixTouch.c   - the K60 Goodix Berlin driver, ported from the 16.6.1 driver
  * K60TouchPower.cpp  - the measured pm8350c_l2 IOVDD RPMh vote
  * K60HidInput.cpp    - UniXNU/ShengHidInput's IOHIDDevice source-API sink (BSD-2-Clause-Patent)
  * K60TouchProbe.cpp  - iOS 27 HIDResource attach and digitizer usage-pair guard
  * hid-bindings.S / hid-addresses.S - IOHIDDevice slots from our 24A446 kernelcache

The fixture (package/input-abi/hid-device-24A446.json) is enumerated from the
same kernelcache the prelink step uses.  Slot names are matched through the
symbol names in our own compiled vtable relocations and their arm64e
discriminators; no original instruction or vtable is modified.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def compile_record(tree: Path, src: Path, obj: Path, record: str, env: dict, extra=(), c_mode=False):
    rec_path = tree / record
    rec = json.loads(rec_path.read_text().strip().rstrip(","))
    args = list(rec.get("arguments") or [])
    cmd = []
    skip = False
    for i, tok in enumerate(args):
        if skip:
            skip = False
            continue
        if i == 0:
            cmd.append(tok)
            continue
        if c_mode and tok in ("-xc++", "--driver-mode=g++", "-std=gnu++2b",
                               "-fsized-deallocation", "-fapple-kext",
                               "-fc++-static-destructors=none"):
            continue
        if tok in ("-o", "-MF", "-MT", "-MQ"):
            skip = True
            continue
        if tok in ("-c", "-MD", "-MMD", "-MP", "-Werror"):
            continue
        if tok.endswith((".c", ".cpp", ".m", ".mm", ".s", ".S")):
            continue
        cmd.append(tok)
    if c_mode:
        cmd.append("-xc")
    cmd += list(extra) + ["-Wno-unused-parameter", "-c", str(src), "-o", str(obj)]
    run(cmd, cwd=rec.get("directory", str(tree)), env=env)


def defer_mod_init(obj_path: Path, section: bytes) -> None:
    """Move __mod_init_func to __DATA,<section> so the probe runs the constructor
    inside OSMetaClass::preModLoad/postModLoad (same shape as the display archive)."""
    raw = bytearray(obj_path.read_bytes())
    magic, _, _, _, ncmds, _ = struct.unpack_from("<6I", raw, 0)
    if magic != 0xfeedfacf:
        raise SystemExit(f"Unexpected Mach-O magic in {obj_path}")
    off = 32
    renamed = 0
    for _ in range(ncmds):
        cmd, cmdsz = struct.unpack_from("<II", raw, off)
        if cmd == 0x19:
            nsects = struct.unpack_from("<I", raw, off + 64)[0]
            soff = off + 72
            for _ in range(nsects):
                secname = bytes(raw[soff:soff + 16]).split(b"\x00", 1)[0]
                if secname == b"__mod_init_func":
                    name = section[:16].ljust(16, b"\x00")
                    raw[soff:soff + 16] = name
                    raw[soff + 16:soff + 32] = b"__DATA\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
                    struct.pack_into("<I", raw, soff + 64, 0)
                    renamed += 1
                soff += 80
        off += cmdsz
    if renamed != 1:
        raise SystemExit(f"Expected 1 __mod_init_func in {obj_path.name}, found {renamed}")
    obj_path.write_bytes(raw)
    print(f"+ deferred __mod_init_func -> __DATA,{section.decode()} in {obj_path.name}")


def discriminator(name: str) -> int:
    """clang ptrauth_string_discriminator (SipHash-2-4, fixed key)."""
    mask = (1 << 64) - 1
    rotl = lambda x, b: ((x << b) | (x >> (64 - b))) & mask
    key = bytes([0xb5, 0xd4, 0xc9, 0xeb, 0x79, 0x10, 0x4a, 0x79, 0x6f, 0xec, 0x8b, 0x1b, 0x42, 0x87, 0x81, 0xd4])
    k0, k1 = struct.unpack("<2Q", key)
    v = [0x736f6d6570736575 ^ k0, 0x646f72616e646f6d ^ k1, 0x6c7967656e657261 ^ k0, 0x7465646279746573 ^ k1]

    def rounds(n):
        for _ in range(n):
            v[0] = (v[0] + v[1]) & mask; v[1] = rotl(v[1], 13) ^ v[0]; v[0] = rotl(v[0], 32)
            v[2] = (v[2] + v[3]) & mask; v[3] = rotl(v[3], 16) ^ v[2]
            v[0] = (v[0] + v[3]) & mask; v[3] = rotl(v[3], 21) ^ v[0]
            v[2] = (v[2] + v[1]) & mask; v[1] = rotl(v[1], 17) ^ v[2]; v[2] = rotl(v[2], 32)

    data = name.encode()
    full = len(data) & ~7
    for i in range(0, full, 8):
        m = struct.unpack_from("<Q", data, i)[0]
        v[3] ^= m; rounds(2); v[0] ^= m
    b = len(data) << 56 & mask
    for i, c in enumerate(data[full:]):
        b |= c << (8 * i)
    v[3] ^= b; rounds(2); v[0] ^= b; v[2] ^= 0xff; rounds(4)
    return (v[0] ^ v[1] ^ v[2] ^ v[3]) % 0xffff + 1


def write_hid_bindings(obj: Path, fixture: dict, out: Path, env: dict) -> None:
    slots = [(int(t, 16), int(d, 16)) for t, d in fixture["slots"]]
    bindings = {k: int(v, 16) for k, v in fixture["bindings"].items()}
    undef = set()
    for line in subprocess.check_output(["llvm-nm", "-u", str(obj)], text=True).splitlines():
        p = line.split()
        if p:
            undef.add(p[-1])

    dis = subprocess.run(["llvm-objdump", "-r", str(obj)], text=True, capture_output=True).stdout
    lines = dis.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if "RELOCATION RECORDS FOR [__const]:" in l)
    except StopIteration:
        start = len(lines)
    name_to_slot = {}
    for line in lines[start + 1:]:
        if line.startswith("RELOCATION RECORDS"):
            break
        m = re.match(r"^([0-9a-fA-F]+)\s+\S+\s+(\S.*)$", line.strip())
        if not m:
            continue
        slot = (int(m.group(1), 16) - 0xa0) // 8
        if 0 <= slot < len(slots):
            name_to_slot.setdefault(m.group(2).strip().split()[-1], slot)

    by_div = {}
    for i, (_, d) in enumerate(slots):
        by_div.setdefault(d, []).append(i)
    missing = []
    for n in sorted(undef):
        if n in bindings:
            continue
        if n in name_to_slot and "11IOHIDDevice" in n:
            bindings[n] = slots[name_to_slot[n]][0]
            continue
        if "11IOHIDDevice" not in n:
            continue
        if n in name_to_slot:
            bindings[n] = slots[name_to_slot[n]][0]
            continue
        m = by_div.get(discriminator(n[1:]), [])
        if len(m) != 1:
            missing.append(n)
            continue
        bindings[n] = slots[m[0]][0]
    if missing:
        raise SystemExit("unmatched IOHIDDevice imports: " + ", ".join(missing))

    DATA = {"__ZTV11IOHIDDevice"}
    text = ".text\n.p2align 2\n"
    addr = ""
    for name, va in sorted(bindings.items()):
        if name in DATA:
            addr += f".globl {name}\n.set {name}, {va:#x}\n"
        else:
            addr += f".globl {name}.original\n.set {name}.original, {va:#x}\n"
            text += f".globl {name}\n{name}:\n bti c\n b {name}.original\n"
    (out / "hid-bindings.S").write_text(text)
    (out / "hid-addresses.S").write_text(addr)
    print(f"+ bound {len(bindings)} IOHIDDevice symbols from the 24A446 fixture")
    clang = "/opt/k60/toolchain/llvm/bin/clang-24"
    if not Path(clang).is_file():
        clang = "clang"
    for stem in ("hid-bindings", "hid-addresses"):
        run([clang, "-target", "arm64e-apple-ios27.0", "-c", str(out / (stem + ".S")),
             "-o", str(out / (stem + ".o"))], env=env)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=".")
    args = ap.parse_args()
    tree = Path(args.tree).resolve()
    scripts = tree / "scripts"
    abi = tree / "kits/mondrian/input-abi"
    out = tree / "build/k60-input"
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.o"):
        stale.unlink()
    for stale in out.glob("*.S"):
        stale.unlink()

    env = {**os.environ, "UNIXNU_XNU_ARCH": "arm64e", "UNIXNU_IOS_VERSION": "27.0"}

    # Stage the 27 IOHIDFamily public headers. The HIDDriverKit generated headers
    # are shipped with the device repo (from MacKernelSDK) because this tree's
    # IOHIDFamily checkout only carries the .iig sources for them.
    inc = out / "include"
    if inc.exists():
        shutil.rmtree(inc)
    (inc / "IOKit/hid").mkdir(parents=True)
    (inc / "IOKit/hidsystem").mkdir(parents=True)
    (inc / "IOKit/graphics").mkdir(parents=True)
    (inc / "HIDDriverKit").mkdir(parents=True)
    for p in sorted((tree / "refer/IOHIDFamily/IOHIDFamily").glob("*.h")):
        shutil.copyfile(p, inc / "IOKit/hid" / p.name)
    for p in sorted((tree / "refer/IOHIDFamily/IOHIDSystem/IOKit/hidsystem").glob("*.h")):
        shutil.copyfile(p, inc / "IOKit/hidsystem" / p.name)
    for p in sorted((abi / "sdk/HIDDriverKit").glob("*.h")):
        shutil.copyfile(p, inc / "HIDDriverKit" / p.name)
    (inc / "IOKit/graphics/IOGraphicsTypes.h").write_text(
        "#ifndef _STUB_IOGRAPHICSTYPES_H\n#define _STUB_IOGRAPHICSTYPES_H\n#endif\n")
    shutil.copyfile(tree / "scripts/linux/TargetConditionals.h", inc / "TargetConditionals.h")
    print(f"+ staged {len(list((inc / 'IOKit/hid').glob('*.h')))} IOHIDFamily headers")

    cxx_record = "build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOCommandGate.cpo.json"
    c_record = "build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json"

    # The iokit record's include order resolves bsd/libkern against the 27
    # EXPORT_HDRS; the osfmk C record picked libsa/types.h first and redefined
    # daddr_t/dev_t.  Keep the source in C mode but reuse the iokit include order.
    compile_record(tree, abi / "K60GoodixTouch.c", out / "K60GoodixTouch.o", cxx_record, env, c_mode=True)
    compile_record(tree, abi / "K60Buttons.c", out / "K60Buttons.o", cxx_record, env, c_mode=True)
    compile_record(tree, abi / "K60TouchPower.cpp", out / "K60TouchPower.o", cxx_record, env)
    compile_record(tree, abi / "K60TouchProbe.cpp", out / "K60TouchProbe.o", cxx_record, env)
    compile_record(tree, abi / "K60HidInput.cpp", out / "K60HidInput.o", cxx_record, env,
                   ["-I", str(inc), "-DNATIVE_HID_SOURCE_API=1",
                    "-Wno-missing-designated-field-initializers"])
    defer_mod_init(out / "K60HidInput.o", b"__k60_input_init")

    fixture = json.loads((abi / "hid-device-24A446.json").read_text())
    write_hid_bindings(out / "K60HidInput.o", fixture, out, env)

    archive = out / "libK60Input.a"
    objects = sorted(out.glob("*.o"))
    run(["llvm-ar", "rcs", str(archive), *[str(o) for o in objects]], env=env)
    shutil.copyfile(archive, out / "libK60Input.late.a")

    sources = sorted(list(abi.glob("*.c")) + list(abi.glob("*.cpp")) +
                     [abi / "hid-device-24A446.json", Path(__file__)] +
                     sorted((abi / "sdk/HIDDriverKit").glob("*.h")))
    report = {
        "archive_sha256": hashlib.sha256((out / "libK60Input.late.a").read_bytes()).hexdigest(),
        "source_sha256": {str(p.relative_to(tree)): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sources if p.exists()},
    }
    (out / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"wrote {out / 'libK60Input.late.a'} ({len(objects)} objects, report sources {len(report['source_sha256'])})")


if __name__ == "__main__":
    main()
