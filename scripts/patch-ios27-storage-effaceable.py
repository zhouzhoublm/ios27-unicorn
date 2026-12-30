#!/usr/bin/env python3
"""Bind four storage and effaceable-storage stubs left by the prelinker.

IOStorageFamily's two __DATA_CONST slots sit in a table of IOService method
pointers; both targets are the IORPC Invoke thunks for Start and Stop:

  site 0x8319888 -> original 0xb2a7f90 -> IOService::Stop_Invoke 0xb2f5eb4
  site 0x8319890 -> original 0xb2a7e74 -> IOService::Start_Invoke 0xb2f5db0

The pair is identified by the inlined safeMetaCast sequence, the 0xe4fe method
type encoding, and the reply descriptors: original 0xb2a7e74 loads the same
16-byte descriptor as native Start_Invoke (0xe30 == native +0x40), while
0xb2a7f90 matches native Stop_Invoke (0xe20 == native +0x30):

  0xb2a7e74 / Start: f293d6e6dd766fab0800000000000000
  0xb2a7f90 / Stop : a59f451c0415e7980800000000000000

AppleEffaceableStorage imports two SHA-1 functions.  The original 0xb2a2b48
and 0xb2a2c80 sit between SHA512_Final and SHA1Final in the same order and
with the same stack-probe/initialization sequence as native SHA1Init and
SHA1Update:

  site 0x7f960d8 -> original 0xb2a2b48 -> _SHA1Init   0xb2f011c
  site 0x7f960e0 -> original 0xb2a2c80 -> _SHA1Update 0xb2f0234

These are bring-up binary patches for the pinned preimage, not a replacement
for fixing XnuPrelink native-to-kext pairing.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

COLLECTION_BASE = 0xfffffff007004000
STUB_TARGET = 0xfffffff00ab6e9e0
IMPORTS = (
    (0xfffffff008319888, 0xfffffff00b2f5eb4, 'IOService::Stop_Invoke'),
    (0xfffffff008319890, 0xfffffff00b2f5db0, 'IOService::Start_Invoke'),
    (0xfffffff007f960d8, 0xfffffff00b2f011c, '_SHA1Init'),
    (0xfffffff007f960e0, 0xfffffff00b2f0234, '_SHA1Update'),
)


def segments(data):
    magic, cpu, _, _, ncmds, _ = struct.unpack_from('<6I', data, 0)
    if magic != 0xfeedfacf or cpu != 0x100000c:
        raise SystemExit('not a 64-bit ARM Mach-O')
    out = []
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', data, off)
        if cmd == 0x19:
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<4Q', data, off + 24)
            out.append((vmaddr, vmaddr + filesize, fileoff))
        off += size
    return out


def offset_of(segs, va, size=8):
    for lo, hi, fileoff in segs:
        if lo <= va and va + size <= hi:
            return fileoff + (va - lo)
    raise SystemExit('unbacked address %#x' % va)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('kernel', type=Path)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--check', action='store_true', help='verify only (default)')
    g.add_argument('--apply', action='store_true', help='write all pending bindings')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    pending = 0
    for va, target, name in IMPORTS:
        off = offset_of(segs, va)
        word, = struct.unpack_from('<Q', data, off)
        cur = COLLECTION_BASE + (word & 0x3fffffff)
        new_off = (target - COLLECTION_BASE) & 0x3fffffff
        if new_off >= 1 << 30:
            raise SystemExit('%s target does not fit 30-bit chain offset' % name)
        new = (word & ~0x3fffffff) | new_off
        if cur == target:
            print('already  %#x -> %s %#x' % (va, name, target))
        elif cur == STUB_TARGET:
            print('pending  %#x -> %s %#x (was _unixnu_fileset_unmapped)' % (va, name, target))
            pending += 1
            if a.apply:
                struct.pack_into('<Q', data, off, new)
        else:
            raise SystemExit('%#x current target %#x is neither stub nor %s %#x'
                             % (va, cur, name, target))
    if not a.apply:
        print('check only; no file written (%d pending)' % pending)
        return 0
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes, %d imports bound), sha256 %s'
          % (out, len(data), pending, hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
