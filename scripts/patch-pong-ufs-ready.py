#!/usr/bin/env python3
"""DIAGNOSTIC ONLY: force pong_ufs_ready() true for the k60_usblog UFS gate.

On unicorn, NativeUfs::start() currently stops at

    PONG_UFS TRANSPORT: original storage metaclass not registered

so pong_ufs_ready() never becomes true and the k60_usblog worker stays at
st=2 waiting for the UFS SMMU takeover.  This script makes the prelinked
kernel's _pong_ufs_ready() return true so the worker can bring up DWC3 and
CDC-ACM, letting the host capture the full console ring (including the
NativeUfs failure logs).

This does NOT fix UFS, does NOT publish IOMedia, and must NOT be used to
qualify root mount.  It is a bring-up diagnostic for the USB log channel.
"""

import argparse
import struct
import sys
from pathlib import Path

# bti c; adrp x8, page; add x8, x8, #imm; ldapr w8, [x8]; cmp w8, #0;
# cset w0, ne; ret
BTI_C = b'\x5f\x24\x03\xd5'
PATCHED = bytes.fromhex('20008052c0035fd6')  # mov w0, #1 ; ret


def find_sites(data):
    hits = []
    start = 0
    while True:
        at = data.find(BTI_C, start)
        if at < 0:
            break
        if at + 28 <= len(data):
            w = struct.unpack_from('<7I', data, at)
            if ((w[1] & 0x9f00001f) == 0x90000008
                    and (w[2] & 0xffc003ff) == 0x91000108
                    and w[3] == 0xb8bfc108
                    and w[4] == 0x7100011f
                    and w[5] == 0x1a9f07e0
                    and w[6] == 0xd65f03c0):
                hits.append(at)
        start = at + 1
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--check', action='store_true')
    group.add_argument('--apply', action='store_true')
    args = parser.parse_args()

    data = bytearray(args.kernel.read_bytes())
    hits = find_sites(data)
    if len(hits) != 1:
        raise SystemExit(
            f'expected exactly one pong_ufs_ready pattern in {args.kernel}, found {len(hits)}: '
            f'{[hex(h) for h in hits[:8]]}; if the kernel was already patched, rebuild from a clean candidate')
    site = hits[0]
    print(f'_pong_ufs_ready file offset {site:#x}  bytes {bytes(data[site:site + 28]).hex()}')
    if args.apply:
        data[site + 4:site + 12] = PATCHED
        args.kernel.write_bytes(data)
        print('patched (DIAGNOSTIC ONLY): _pong_ufs_ready -> mov w0, #1 ; ret')
    else:
        print('original bytes match; --apply would write ' + PATCHED.hex())
    return 0


if __name__ == '__main__':
    sys.exit(main())
