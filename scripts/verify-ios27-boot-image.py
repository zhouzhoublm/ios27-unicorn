#!/usr/bin/env python3
"""Independently validate a unicorn Android boot v4 image against its inputs.

This deliberately does not import the UniXNU packer: it checks the bytes that
would actually be handed to `fastboot boot`. It never invokes adb/fastboot and
never writes the phone.
"""
import argparse
import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path

BOOT_MAGIC = b'ANDROID!'
FDT_MAGIC = b'\xd0\x0d\xfe\xed'
PAGE = 4096
HEADER_V4_SIZE = 1584


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True, type=Path)
    parser.add_argument('--fd', required=True, type=Path)
    parser.add_argument('--payload', required=True, type=Path)
    parser.add_argument('--dtb', required=True, type=Path)
    parser.add_argument('--json-out', type=Path)
    args = parser.parse_args()

    image = args.image.read_bytes()
    fd = args.fd.read_bytes()
    payload = args.payload.read_bytes()
    dtb = args.dtb.read_bytes()
    if not image.startswith(BOOT_MAGIC):
        raise SystemExit('not an Android boot image')
    kernel_size, ramdisk_size, os_version, header_size = struct.unpack_from('<4I', image, 8)
    header_version = struct.unpack_from('<I', image, 40)[0]
    if header_version != 4:
        raise SystemExit(f'expected boot header v4, got v{header_version}')
    if header_size != HEADER_V4_SIZE:
        raise SystemExit(f'expected v4 header_size {HEADER_V4_SIZE}, got {header_size}')
    page_size = PAGE
    if len(image) % PAGE:
        raise SystemExit('boot image is not page aligned')

    kernel = image[PAGE:PAGE + kernel_size]
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    boot_shim_and_fd = decompressor.decompress(kernel)
    if not decompressor.eof:
        raise SystemExit('kernel gzip stream is truncated')
    if decompressor.unused_data != dtb:
        raise SystemExit('appended DT does not equal the supplied hardware.dtb')
    if not boot_shim_and_fd.endswith(fd):
        raise SystemExit('gzip kernel does not end with the supplied UEFI FD')
    if len(fd) != 0x300000:
        raise SystemExit(f'UEFI FD is {len(fd):#x}, expected 0x300000 bytes')
    if not dtb.startswith(FDT_MAGIC):
        raise SystemExit('hardware.dtb has no FDT magic')
    if struct.unpack_from('>I', dtb, 4)[0] != len(dtb):
        raise SystemExit('hardware.dtb totalsize mismatch')

    ramdisk_start = PAGE * (1 + -(-kernel_size // PAGE))
    ramdisk = image[ramdisk_start:ramdisk_start + ramdisk_size]
    if ramdisk != payload:
        raise SystemExit('ramdisk does not equal the supplied payload.img')
    for marker in (b'kernel.macho', b'Format', b'UNIXNU'):
        if marker not in ramdisk:
            raise SystemExit(f'payload ramdisk lacks expected marker {marker!r}')
    expected_size = ramdisk_start + PAGE * -(-ramdisk_size // PAGE)
    if len(image) < expected_size:
        raise SystemExit('boot image ends before its ramdisk section')

    report = {
        'image': str(args.image),
        'image_bytes': len(image),
        'image_sha256': hashlib.sha256(image).hexdigest(),
        'header_version': header_version,
        'header_size': header_size,
        'page_size': page_size,
        'kernel_size': kernel_size,
        'ramdisk_size': ramdisk_size,
        'os_version': os_version,
        'fd_bytes': len(fd),
        'fd_sha256': hashlib.sha256(fd).hexdigest(),
        'payload_sha256': hashlib.sha256(payload).hexdigest(),
        'dtb_sha256': hashlib.sha256(dtb).hexdigest(),
        'boot_shim_and_fd_bytes': len(boot_shim_and_fd),
        'hardware_tested': False,
    }
    text = json.dumps(report, indent=2) + '\n'
    if args.json_out:
        args.json_out.write_text(text, encoding='utf-8')
    sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
