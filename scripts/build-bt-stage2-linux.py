#!/usr/bin/env python3
"""Build and ad-hoc sign iOS 27 QCA6490 Bluetooth userland artifacts on Linux/WSL."""
import hashlib
import json
import pathlib
import plistlib
import struct
import subprocess
import sys

ROOT = pathlib.Path("/opt/k60/project/repos/UniXNU-mondrian")
QBT_TOOLS = ROOT / "drivers/QcaBluetooth/tools"
QBT_USER = ROOT / "drivers/QcaBluetooth/userland"
STOCK = pathlib.Path("/opt/k60/build/bt-ios27/stock-24a446")
OUT = pathlib.Path("/opt/k60/build/bt-ios27/userland-stage2")
SDK = pathlib.Path("/opt/k60/sdk/iPhoneOS16.5.sdk")
STUBS = pathlib.Path("/opt/k60/sdk/arm64e-stubs")
CC = pathlib.Path("/opt/k60/build/turnip-ios27/clang-arm64e")
LD = pathlib.Path("/opt/k60/toolchain/CommandLineTools/usr/bin/ld")
SIGNER = ROOT / "scripts/adhoc-sign-macho.py"

sys.path.insert(0, str(QBT_TOOLS))
import native_ios27

LC_SEGMENT_64 = 0x19
LC_CODE_SIGNATURE = 0x1D
CS_MAGIC_EMBEDDED_SIGNATURE = 0xFADE0CC0
CS_MAGIC_CODEDIRECTORY = 0xFADE0C02
CS_MAGIC_EMBEDDED_ENTITLEMENTS = 0xFADE7171
CS_MAGIC_EMBEDDED_DER_ENTITLEMENTS = 0xFADE7172
CSSLOT_CODEDIRECTORY = 0
CSSLOT_ENTITLEMENTS = 5
CSSLOT_DER_ENTITLEMENTS = 7
CS_ADHOC = 0x00000002
CS_HASHTYPE_SHA256 = 2
CS_HASH_SIZE_SHA256 = 32
PAGE_SHIFT = 12
PAGE_SIZE = 1 << PAGE_SHIFT


def check_arm64e(path: pathlib.Path):
    hdr = path.read_bytes()[:12]
    magic, cpu, sub = struct.unpack_from("<3I", hdr, 0)
    if (magic, cpu, sub & 0xFFFFFF) != (0xFEEDFACF, 0x0100000C, 2):
        raise SystemExit(f"{path}: expected arm64e Mach-O, got {magic:#x} {cpu:#x} {sub:#x}")
    print(f"ARM64E OK: {path.name} ({path.stat().st_size} B, subtype={sub:#x})")


def extract_stock_entitlement_blobs(macho_bytes: bytes):
    magic, _, _, _, ncmds, _ = struct.unpack_from("<6I", macho_bytes, 0)
    assert magic == 0xFEEDFACF
    off = 32
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from("<II", macho_bytes, off)
        if cmd == LC_CODE_SIGNATURE:
            doff, dsz = struct.unpack_from("<II", macho_bytes, off + 8)
            sb = macho_bytes[doff:doff + dsz]
            smagic, slen, count = struct.unpack_from(">III", sb, 0)
            assert smagic == CS_MAGIC_EMBEDDED_SIGNATURE
            xml_blob = der_blob = None
            for i in range(count):
                slot, boff = struct.unpack_from(">II", sb, 12 + i * 8)
                bmagic, blen = struct.unpack_from(">II", sb, boff)
                if slot == CSSLOT_ENTITLEMENTS and bmagic == CS_MAGIC_EMBEDDED_ENTITLEMENTS:
                    xml_blob = sb[boff:boff + blen]
                elif slot == CSSLOT_DER_ENTITLEMENTS and bmagic == CS_MAGIC_EMBEDDED_DER_ENTITLEMENTS:
                    der_blob = sb[boff:boff + blen]
            return xml_blob, der_blob
        off += sz
    raise SystemExit("No LC_CODE_SIGNATURE in stock bluetoothd")


def sign_macho_verbatim_entitlements(path: pathlib.Path, ident: str, xml_blob: bytes, der_blob: bytes) -> str:
    data = bytearray(path.read_bytes())
    magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from("<8I", data, 0)
    assert magic == 0xFEEDFACF
    off = 32
    linkedit_off = cs_cmd_off = None
    exec_seg_base = exec_seg_limit = 0
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<2I", data, off)
        if cmd == LC_SEGMENT_64:
            segname = bytes(data[off + 8:off + 24]).split(b"\x00", 1)[0]
            if segname == b"__LINKEDIT":
                linkedit_off = off
            elif segname == b"__TEXT":
                _, _, exec_seg_base, exec_seg_limit = struct.unpack_from("<4Q", data, off + 24)
        elif cmd == LC_CODE_SIGNATURE:
            cs_cmd_off = off
        off += cmdsize
    assert linkedit_off is not None and cs_cmd_off is not None

    old_dataoff, old_datasize = struct.unpack_from("<2I", data, cs_cmd_off + 8)
    assert old_dataoff + old_datasize == len(data), "existing signature not at EOF"
    data = data[:old_dataoff]
    if len(data) % 16:
        data.extend(b"\x00" * (16 - (len(data) % 16)))
    code_limit = len(data)

    n_special_slots = CSSLOT_DER_ENTITLEMENTS
    special_hashes = (
        hashlib.sha256(der_blob).digest()
        + bytes(CS_HASH_SIZE_SHA256)
        + hashlib.sha256(xml_blob).digest()
        + bytes(4 * CS_HASH_SIZE_SHA256)
    )
    ident_bytes = ident.encode("utf-8") + b"\x00"
    n_code_slots = (code_limit + PAGE_SIZE - 1) // PAGE_SIZE
    ident_offset = 88
    hash_offset = ident_offset + len(ident_bytes) + len(special_hashes)
    cd_len = hash_offset + n_code_slots * CS_HASH_SIZE_SHA256
    n_blobs = 3
    sb_hdr_len = 12 + n_blobs * 8
    sb_len = sb_hdr_len + cd_len + len(xml_blob) + len(der_blob)

    le_va, le_vs, le_fo, le_fs = struct.unpack_from("<4Q", data, linkedit_off + 24)
    new_le_fs = (code_limit + sb_len) - le_fo
    new_le_vs = (new_le_fs + PAGE_SIZE - 1) & ~(PAGE_SIZE - 1)
    struct.pack_into("<Q", data, linkedit_off + 32, new_le_vs)
    struct.pack_into("<Q", data, linkedit_off + 48, new_le_fs)
    struct.pack_into("<4I", data, cs_cmd_off, LC_CODE_SIGNATURE, 16, code_limit, sb_len)

    hashes = bytearray()
    for i in range(n_code_slots):
        start = i * PAGE_SIZE
        end = min(start + PAGE_SIZE, code_limit)
        hashes.extend(hashlib.sha256(data[start:end]).digest())

    exec_seg_flags = 1 if filetype == 2 else 0
    cd_hdr = struct.pack(
        ">IIIIIIIII4BIIIIQQQQ",
        CS_MAGIC_CODEDIRECTORY, cd_len, 0x20400, CS_ADHOC,
        hash_offset, ident_offset, n_special_slots, n_code_slots, code_limit,
        CS_HASH_SIZE_SHA256, CS_HASHTYPE_SHA256, 0, PAGE_SHIFT, 0,
        0, 0, 0, 0, exec_seg_base, exec_seg_limit, exec_seg_flags,
    )
    cd = cd_hdr + ident_bytes + special_hashes + hashes
    sb = struct.pack(">III", CS_MAGIC_EMBEDDED_SIGNATURE, sb_len, n_blobs)
    sb += struct.pack(">II", CSSLOT_CODEDIRECTORY, sb_hdr_len)
    sb += struct.pack(">II", CSSLOT_ENTITLEMENTS, sb_hdr_len + cd_len)
    sb += struct.pack(">II", CSSLOT_DER_ENTITLEMENTS, sb_hdr_len + cd_len + len(xml_blob))
    sb += cd + xml_blob + der_blob
    cdhash = hashlib.sha256(cd).hexdigest()[:40]
    data.extend(sb)
    path.write_bytes(data)
    print(f"SIGNED {path.name} (verbatim entitlements): {len(data)} B pages={n_code_slots} cdhash={cdhash}")
    return cdhash


def sign_detached_file(data_path: pathlib.Path, sig_path: pathlib.Path, ident: str) -> str:
    raw = data_path.read_bytes()
    code_limit = len(raw)
    n_code_slots = (code_limit + PAGE_SIZE - 1) // PAGE_SIZE
    ident_bytes = ident.encode("utf-8") + b"\x00"
    # Match Apple codesign --detached layout: slot 0 CodeDirectory (v0x20400, n_spec=2),
    # slot 2 empty Requirements (0xFADE0C01), slot 0x10000 empty CMS (0xFADE0B01).
    req_blob = struct.pack(">III", 0xFADE0C01, 12, 0)
    cms_blob = struct.pack(">II", 0xFADE0B01, 8)
    special_hashes = hashlib.sha256(req_blob).digest() + bytes(CS_HASH_SIZE_SHA256)
    ident_offset = 88
    hash_offset = ident_offset + len(ident_bytes) + len(special_hashes)
    cd_len = hash_offset + n_code_slots * CS_HASH_SIZE_SHA256
    hashes = bytearray()
    for i in range(n_code_slots):
        start = i * PAGE_SIZE
        end = min(start + PAGE_SIZE, code_limit)
        hashes.extend(hashlib.sha256(raw[start:end]).digest())
    cd_hdr = struct.pack(
        ">IIIIIIIII4BIIIIQQQQ",
        CS_MAGIC_CODEDIRECTORY, cd_len, 0x20400, CS_ADHOC,
        hash_offset, ident_offset, 2, n_code_slots, code_limit,
        CS_HASH_SIZE_SHA256, CS_HASHTYPE_SHA256, 0, PAGE_SHIFT, 0,
        0, 0, 0, 0, 0, 0, 0,
    )
    cd = cd_hdr + ident_bytes + special_hashes + hashes
    sb_hdr_len = 12 + 3 * 8
    sb_len = sb_hdr_len + cd_len + len(req_blob) + len(cms_blob)
    sb = struct.pack(">III", CS_MAGIC_EMBEDDED_SIGNATURE, sb_len, 3)
    sb += struct.pack(">II", CSSLOT_CODEDIRECTORY, sb_hdr_len)
    sb += struct.pack(">II", 2, sb_hdr_len + cd_len)
    sb += struct.pack(">II", 0x10000, sb_hdr_len + cd_len + len(req_blob))
    sb += cd + req_blob + cms_blob
    sig_path.write_bytes(sb)
    cdhash = hashlib.sha256(cd).hexdigest()[:40]
    print(f"DETACHED SIGNED {data_path.name} -> {sig_path.name}: {len(sb)} B pages={n_code_slots} cdhash={cdhash}")
    return cdhash


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for d in ("build", "bluetooth-lib", "bluetooth-bin", "xpc"):
        (OUT / d).mkdir(exist_ok=True)
    bld = OUT / "build"

    # Verify stock launchd.plist.sig page hash convention first
    stock_lp = (STOCK / "launchd.plist").read_bytes()
    stock_sig = (STOCK / "launchd.plist.sig").read_bytes()
    _, _, count = struct.unpack_from(">III", stock_sig, 0)
    slot0_off = struct.unpack_from(">II", stock_sig, 12)[1]
    hash_off = struct.unpack_from(">I", stock_sig, slot0_off + 16)[0]
    page0_sig = stock_sig[slot0_off + hash_off:slot0_off + hash_off + 32]
    page0_calc = hashlib.sha256(stock_lp[:4096]).digest()
    assert page0_sig == page0_calc, "stock launchd.plist.sig page 0 hash mismatch!"
    print("VERIFIED: stock launchd.plist.sig hashes raw 4 KiB pages of launchd.plist!")

    c_flags = [
        "-target", "arm64e-apple-ios27.0",
        "-isysroot", str(SDK),
        "-O2", "-Wall", "-Wextra",
        "-fstack-protector-strong",
        "-fptrauth-calls", "-fptrauth-intrinsics",
        "-DTARGET_OS_IOS=1", "-DTARGET_OS_OSX=0",
    ]

    # 1. Build QcaBTType0.dylib
    print("=== [1/4] Building QcaBTType0.dylib ===")
    (bld / "qbt_ios27_layout.h").write_text(native_ios27.layout_header())
    type0_o = bld / "Type0.o"
    subprocess.run([
        str(CC), *c_flags, "-fvisibility=hidden", "-I", str(bld),
        "-c", str(QBT_USER / "Type0.c"), "-o", str(type0_o),
    ], check=True)
    type0_dylib = OUT / "bluetooth-lib/QcaBTType0.dylib"
    subprocess.run([
        str(LD), "-arch", "arm64e", "-platform_version", "ios", "27.0", "16.4",
        "-dylib", "-install_name", "/usr/lib/QcaBTType0.dylib",
        f"-L{STUBS / 'usr/lib'}", str(type0_o), "-lSystem", "-o", str(type0_dylib),
    ], check=True)
    check_arm64e(type0_dylib)
    t0_out = subprocess.check_output([
        sys.executable, str(SIGNER), str(type0_dylib), "--ident", "org.unixnu.bluetooth.Type0"
    ], text=True).strip()
    print(t0_out)
    t0_cdhash = t0_out.split("cdhash=")[-1]

    # 2. Build BlueTool
    print("=== [2/4] Building BlueTool ===")
    xpc_inc = bld / "inc"
    (xpc_inc / "xpc").mkdir(parents=True, exist_ok=True)
    (xpc_inc / "xpc/xpc.h").write_text(
        """#ifndef _XPC_XPC_H_
#define _XPC_XPC_H_
#include <dispatch/dispatch.h>
#include <stdint.h>
typedef void *xpc_object_t;
typedef xpc_object_t xpc_connection_t;
typedef const struct _xpc_type_s *xpc_type_t;
typedef void (^xpc_handler_t)(xpc_object_t object);
extern const struct _xpc_type_s _xpc_type_connection;
extern const struct _xpc_type_s _xpc_type_dictionary;
#define XPC_TYPE_CONNECTION (&_xpc_type_connection)
#define XPC_TYPE_DICTIONARY (&_xpc_type_dictionary)
#define XPC_CONNECTION_MACH_SERVICE_LISTENER (1ULL << 0)
extern xpc_type_t xpc_get_type(xpc_object_t object);
extern void xpc_release(xpc_object_t object);
extern xpc_object_t xpc_dictionary_create_reply(xpc_object_t original);
extern const char *xpc_dictionary_get_string(xpc_object_t xdict, const char *key);
extern xpc_object_t xpc_dictionary_get_value(xpc_object_t xdict, const char *key);
extern void xpc_dictionary_set_int64(xpc_object_t xdict, const char *key, int64_t value);
extern void xpc_dictionary_set_string(xpc_object_t xdict, const char *key, const char *string);
extern xpc_connection_t xpc_dictionary_get_remote_connection(xpc_object_t xdict);
extern void xpc_connection_send_message(xpc_connection_t connection, xpc_object_t message);
extern void xpc_connection_set_event_handler(xpc_connection_t connection, xpc_handler_t handler);
extern void xpc_connection_set_target_queue(xpc_connection_t connection, dispatch_queue_t targetq);
extern void xpc_connection_resume(xpc_connection_t connection);
#endif
"""
    )
    bt_o = bld / "BlueTool.o"
    subprocess.run([
        str(CC), *c_flags, "-fblocks", "-I", str(xpc_inc),
        "-c", str(QBT_USER / "BlueTool.c"), "-o", str(bt_o),
    ], check=True)
    bluetool = OUT / "bluetooth-bin/BlueTool"
    subprocess.run([
        str(LD), "-arch", "arm64e", "-platform_version", "ios", "27.0", "16.4",
        f"-L{STUBS / 'usr/lib'}", str(bt_o), "-lSystem", "-o", str(bluetool),
    ], check=True)
    check_arm64e(bluetool)
    bt_ent = bld / "BlueTool.entitlements.plist"
    bt_ent.write_bytes(plistlib.dumps({"com.apple.private.security.no-container": True}))
    bt_out = subprocess.check_output([
        sys.executable, str(SIGNER), str(bluetool),
        "--ident", "org.unixnu.bluetooth.BlueTool", "--entitlements", str(bt_ent)
    ], text=True).strip()
    print(bt_out)
    bt_cdhash = bt_out.split("cdhash=")[-1]

    # 3. Patch and re-sign stock 24A446 bluetoothd
    print("=== [3/4] Patching & signing 24A446 bluetoothd ===")
    stock_bt = STOCK / "bluetoothd"
    xml_blob, der_blob = extract_stock_entitlement_blobs(stock_bt.read_bytes())
    image = native_ios27.NativeImage(stock_bt)
    patched = image.vendor_routing().volatile_root_keys().h4_shutdown().capability_adapter()
    # Keep Classic link keys in bluetoothd's native in-memory cache even when the
    # persistent Keychain backend write fails (no content protection on disk5s1).
    # 0x10078d808: cbnz w0, 0x10078d8f4 (0x35000760) -> nop (0xd503201f)
    patched.put(0x10078D808, [0xD503201F], [0x35000760])
    daemon = OUT / "bluetooth-bin/bluetoothd"
    daemon.write_bytes(patched.data)
    daemon.chmod(0o755)
    btd_cdhash = sign_macho_verbatim_entitlements(daemon, "com.apple.bluetoothd", xml_blob, der_blob)
    check_arm64e(daemon)
    # Verify patched UUID and NATIVE_DYLIB load command intact
    final = native_ios27._inspect.Image(daemon)
    assert final.uuid == native_ios27.ORIGINAL_UUID, "bluetoothd UUID changed!"
    assert final.subtype == 0x80000002, f"bluetoothd subtype={final.subtype:#x}!"
    assert final.data.count(native_ios27.NATIVE_DYLIB + b"\0") == 1, "QcaBTType0.dylib load command missing!"

    # Write QcaBluetooth.runtime marker (0526 checks /usr/sbin/QcaBluetooth.runtime!)
    marker = {
        "native_input_sha256": native_ios27.ORIGINAL_SHA256,
        "files": {
            "bin/BlueTool": hashlib.sha256(bluetool.read_bytes()).hexdigest(),
            "bin/bluetoothd": hashlib.sha256(daemon.read_bytes()).hexdigest(),
            "lib/QcaBTType0.dylib": hashlib.sha256(type0_dylib.read_bytes()).hexdigest(),
        },
    }
    (OUT / "bluetooth-bin/QcaBluetooth.runtime").write_text(json.dumps(marker, sort_keys=True) + "\n")

    # 4. Merge launchd.plist and create detached launchd.plist.sig
    print("=== [4/4] Merging launchd.plist & signing launchd.plist.sig ===")
    merged = plistlib.loads(stock_lp)
    bt_key = "/System/Library/LaunchDaemons/com.apple.BlueTool.plist"
    assert bt_key in merged["LaunchDaemons"]
    merged["LaunchDaemons"][bt_key].update({
        "UserName": "root",
        "EnableTransactions": True,
        "EnablePressuredExit": False,
        "ThrottleInterval": 3,
    })
    lp_out = OUT / "xpc/launchd.plist"
    lp_out.write_bytes(plistlib.dumps(merged, fmt=plistlib.FMT_BINARY))
    lp_sig = OUT / "xpc/launchd.plist.sig"
    lp_cdhash = sign_detached_file(lp_out, lp_sig, "org.unixnu.wifi.launchd-cache")

    summary = {
        "QcaBTType0.dylib": t0_cdhash,
        "BlueTool": bt_cdhash,
        "bluetoothd": btd_cdhash,
        "launchd.plist": lp_cdhash,
    }
    (OUT / "cdhashes.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("STAGE2_USERLAND_READY:", json.dumps(summary, indent=2))

    # 5. Build TrustCache bundle 24A446-trustcache-nmv2m.bundle (NativeAdrenoMetal + 4 BT CDHashes)
    tc_in = pathlib.Path("/opt/k60/project/build/u0-runtime/24A446-trustcache.bundle")
    tc_out = pathlib.Path("/opt/k60/project/build/u0-runtime/24A446-trustcache-nmv2m.bundle")
    nm_cdhash = json.loads(pathlib.Path("/opt/k60/build/nativemetal-ios27/cdhashes.json").read_text())["NativeAdrenoMetal"]
    all_hashes = [nm_cdhash, t0_cdhash, bt_cdhash, btd_cdhash, lp_cdhash]
    subprocess.run([
        sys.executable,
        "/opt/k60/project/repos/UniXNU/scripts/trust-append-module.py",
        str(tc_in), str(tc_out), *all_hashes,
    ], check=True)
    tc_sha = hashlib.sha256(tc_out.read_bytes()).hexdigest()
    print(f"TRUSTCACHE_NMV2M_SHA256: {tc_sha}")


if __name__ == "__main__":
    main()
