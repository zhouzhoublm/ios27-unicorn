#!/usr/bin/env python3
"""Minimal pure-Python ad-hoc Mach-O code signer (4 KiB SHA-256 CodeDirectory v0x20400).
Works on Linux without Apple codesign(1) or ldid. Produces a real LC_CODE_SIGNATURE
load command accepted by XNU / AMFI (with amfi_get_out_of_my_way=1 or trustcache).
"""
import argparse
import hashlib
import plistlib
from pathlib import Path
import struct


def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _der_tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(body)) + body


def _der_encode_val(v) -> bytes:
    if isinstance(v, bool):
        return _der_tlv(0x01, b"\xFF" if v else b"\x00")
    if isinstance(v, int):
        raw = v.to_bytes(max(1, (v.bit_length() + 8) // 8), "big", signed=True)
        return _der_tlv(0x02, raw)
    if isinstance(v, str):
        return _der_tlv(0x0C, v.encode("utf-8"))
    if isinstance(v, list):
        return _der_tlv(0x30, b"".join(_der_encode_val(x) for x in v))
    if isinstance(v, dict):
        items = [_der_tlv(0x30, _der_tlv(0x0C, k.encode("utf-8")) + _der_encode_val(v[k]))
                 for k in sorted(v.keys(), key=lambda s: s.encode("utf-8"))]
        return _der_tlv(0xB0, b"".join(items))
    raise TypeError(f"Unsupported entitlement value type: {type(v)}")


def encode_der_entitlements(ent_xml: bytes) -> bytes:
    """Encode a plist dict as Apple CoreEntitlements DER (tag 0x70, version 1, sorted SET)."""
    d = plistlib.loads(ent_xml)
    return _der_tlv(0x70, _der_tlv(0x02, b"\x01") + _der_encode_val(d))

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


def sign_macho(path: Path, ident: str, entitlements_path: Path = None) -> str:
    data = bytearray(path.read_bytes())
    magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from("<8I", data, 0)
    if magic != 0xFEEDFACF:
        raise SystemExit(f"{path}: not a 64-bit Mach-O ({hex(magic)})")

    # Locate __LINKEDIT segment and any existing LC_CODE_SIGNATURE.
    off = 32
    linkedit_off = None
    cs_cmd_off = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<2I", data, off)
        if cmd == LC_SEGMENT_64:
            segname = bytes(data[off + 8:off + 24]).split(b"\x00", 1)[0]
            if segname == b"__LINKEDIT":
                linkedit_off = off
        elif cmd == LC_CODE_SIGNATURE:
            cs_cmd_off = off
        off += cmdsize
    if linkedit_off is None:
        raise SystemExit(f"{path}: missing __LINKEDIT segment")

    if cs_cmd_off is not None:
        # Strip previous signature blob if located at EOF.
        old_dataoff, old_datasize = struct.unpack_from("<2I", data, cs_cmd_off + 8)
        if old_dataoff + old_datasize == len(data):
            data = data[:old_dataoff]
            _, _, le_fo, le_fs = struct.unpack_from("<4Q", data, linkedit_off + 24)
            le_fs -= old_datasize
            le_vs = (le_fs + PAGE_SIZE - 1) & ~(PAGE_SIZE - 1)
            struct.pack_into("<Q", data, linkedit_off + 32, le_vs)
            struct.pack_into("<Q", data, linkedit_off + 48, le_fs)
    else:
        # Need room for a 16-byte LC_CODE_SIGNATURE load command right after existing cmds.
        cmd_end = 32 + sizeofcmds
        first_sect_off = None
        off = 32
        for _ in range(ncmds):
            cmd, cmdsize = struct.unpack_from("<2I", data, off)
            if cmd == LC_SEGMENT_64:
                nsects = struct.unpack_from("<I", data, off + 64)[0]
                for s in range(nsects):
                    soff = off + 72 + s * 80
                    file_off = struct.unpack_from("<I", data, soff + 48)[0]
                    if file_off and (first_sect_off is None or file_off < first_sect_off):
                        first_sect_off = file_off
            off += cmdsize
        if first_sect_off is not None and cmd_end + 16 > first_sect_off:
            raise SystemExit(f"{path}: no header pad room for LC_CODE_SIGNATURE ({cmd_end}+16 > {first_sect_off})")
        cs_cmd_off = cmd_end
        ncmds += 1
        sizeofcmds += 16
        struct.pack_into("<2I", data, 16, ncmds, sizeofcmds)
        struct.pack_into("<4I", data, cs_cmd_off, LC_CODE_SIGNATURE, 16, 0, 0)

    # Align file length to 16 bytes before signature blob.
    if len(data) % 16:
        data.extend(b"\x00" * (16 - (len(data) % 16)))
    code_limit = len(data)

    ent_blob = b""
    der_blob = b""
    n_special_slots = 0
    special_hashes = b""
    if entitlements_path is not None:
        ent_xml = entitlements_path.read_bytes()
        ent_blob = struct.pack(">II", CS_MAGIC_EMBEDDED_ENTITLEMENTS, 8 + len(ent_xml)) + ent_xml
        der_bytes = encode_der_entitlements(ent_xml)
        der_blob = struct.pack(">II", CS_MAGIC_EMBEDDED_DER_ENTITLEMENTS, 8 + len(der_bytes)) + der_bytes
        n_special_slots = CSSLOT_DER_ENTITLEMENTS
        # Special slots -7..-1 precede hash_offset:
        #   -7 = DER entitlements, -6 = zero, -5 = XML entitlements, -4..-1 = zero.
        special_hashes = (
            hashlib.sha256(der_blob).digest()
            + bytes(CS_HASH_SIZE_SHA256)
            + hashlib.sha256(ent_blob).digest()
            + bytes(4 * CS_HASH_SIZE_SHA256)
        )

    ident_bytes = ident.encode("utf-8") + b"\x00"
    n_code_slots = (code_limit + PAGE_SIZE - 1) // PAGE_SIZE
    ident_offset = 88  # v0x20400 header size (execSegBase/Limit/Flags present)
    hash_offset = ident_offset + len(ident_bytes) + len(special_hashes)
    cd_len = hash_offset + n_code_slots * CS_HASH_SIZE_SHA256
    n_blobs = 3 if ent_blob else 1
    sb_hdr_len = 12 + n_blobs * 8
    sb_len = sb_hdr_len + cd_len + len(ent_blob) + len(der_blob)

    # Pre-patch __LINKEDIT and LC_CODE_SIGNATURE BEFORE hashing code pages!
    le_va, le_vs, le_fo, le_fs = struct.unpack_from("<4Q", data, linkedit_off + 24)
    new_le_fs = (code_limit + sb_len) - le_fo
    new_le_vs = (new_le_fs + PAGE_SIZE - 1) & ~(PAGE_SIZE - 1)
    struct.pack_into("<Q", data, linkedit_off + 32, new_le_vs)
    struct.pack_into("<Q", data, linkedit_off + 48, new_le_fs)
    struct.pack_into("<4I", data, cs_cmd_off, LC_CODE_SIGNATURE, 16, code_limit, sb_len)

    # Hash every 4 KiB page up to code_limit.
    hashes = bytearray()
    for i in range(n_code_slots):
        start = i * PAGE_SIZE
        end = min(start + PAGE_SIZE, code_limit)
        hashes.extend(hashlib.sha256(data[start:end]).digest())

    exec_seg_flags = 1 if filetype == 2 else 0  # CS_EXECSEG_MAIN_BINARY for MH_EXECUTE
    exec_seg_base = 0
    exec_seg_limit = 0
    off = 32
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<2I", data, off)
        if cmd == LC_SEGMENT_64:
            segname = bytes(data[off + 8:off + 24]).split(b"\x00", 1)[0]
            if segname == b"__TEXT":
                _, _, exec_seg_base, exec_seg_limit = struct.unpack_from("<4Q", data, off + 24)
        off += cmdsize

    # Exact big-endian CS_CodeDirectory v0x20400 header (88 bytes).
    cd_hdr = struct.pack(
        ">IIIIIIIII4BIIIIQQQQ",
        CS_MAGIC_CODEDIRECTORY,
        cd_len,
        0x20400,
        CS_ADHOC,
        hash_offset,
        ident_offset,
        n_special_slots,
        n_code_slots,
        code_limit,
        CS_HASH_SIZE_SHA256,
        CS_HASHTYPE_SHA256,
        0,                  # platform
        PAGE_SHIFT,
        0,                  # spare2
        0,                  # scatterOffset
        0,                  # teamOffset
        0,                  # spare3
        0,                  # codeLimit64
        exec_seg_base,
        exec_seg_limit,
        exec_seg_flags,
    )
    assert len(cd_hdr) == 88
    cd = cd_hdr + ident_bytes + special_hashes + hashes
    sb = struct.pack(">III", CS_MAGIC_EMBEDDED_SIGNATURE, sb_len, n_blobs)
    sb += struct.pack(">II", CSSLOT_CODEDIRECTORY, sb_hdr_len)
    if ent_blob:
        sb += struct.pack(">II", CSSLOT_ENTITLEMENTS, sb_hdr_len + cd_len)
        sb += struct.pack(">II", CSSLOT_DER_ENTITLEMENTS, sb_hdr_len + cd_len + len(ent_blob))
    sb += cd + ent_blob + der_blob
    cdhash = hashlib.sha256(cd).hexdigest()[:40]
    data.extend(sb)
    path.write_bytes(data)
    print(f"SIGNED {path.name}: {len(data)} B pages={n_code_slots} special={n_special_slots} cdhash={cdhash}")
    return cdhash


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("binary", type=Path)
    ap.add_argument("--ident", required=True)
    ap.add_argument("--entitlements", type=Path, default=None)
    args = ap.parse_args()
    sign_macho(args.binary, args.ident, args.entitlements)
