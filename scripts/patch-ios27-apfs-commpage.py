#!/usr/bin/env python3
"""Bind APFS's CRC32C-capability import to __get_commpage_priv_address.

The 24A446 prelink could not pair one getter imported by APFS and replaced
its GOT entry (APFS __DATA_CONST site 0xfffffff0083d5ac0) with the
_unixnu_fileset_unmapped panic stub:

    original target 0xfffffff00ad52ec0  (reference native getter)
    current raw target 0xfffffff00ab6e9e0 (_unixnu_fileset_unmapped)

The function is identified as __get_commpage_priv_address:

  * original _commpage_populate stores x19 at 0x7e11770; the current native
    _commpage_populate stores the same x19 at _commpage_rw_addr;
  * __get_commpage_priv_address is the current getter that loads
    _commpage_rw_addr, and is the first getter after _commpage_populate in
    both images;
  * APFS loads the returned pointer, tests byte +0x13 bit 2 (bit 26 of the
    64-bit commpage CPU-capabilities field at +0x10 = kHasARMv8Crc32), then
    lazily builds a CRC32C table (polynomial 0x82f63b78).

The APFS GOT entry is already part of the chained-fixup walk; only its 30-bit
target offset changes.  Step/auth/key/diversity/address-diversity bits are
preserved so the boot-time chain walker signs the new pointer exactly like
its neighbours.

Current final getter address from the pinned prelinked image:
    0xfffffff00adaf268  __get_commpage_priv_address
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

SITE_VA = 0xfffffff0083d5ac0
STUB_TARGET = 0xfffffff00ab6e9e0
GETTER_TARGET = 0xfffffff00adaf268
COLLECTION_BASE = 0xfffffff007004000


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
    g.add_argument('--apply', action='store_true', help='write the rebinding')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    off = offset_of(segs, SITE_VA)
    word, = struct.unpack_from('<Q', data, off)
    cur = COLLECTION_BASE + (word & 0x3fffffff)
    new_off = (GETTER_TARGET - COLLECTION_BASE) & 0x3fffffff
    if new_off >= 1 << 30:
        raise SystemExit('getter target does not fit the 30-bit chain offset')
    new = (word & ~0x3fffffff) | new_off
    print('APFS GOT site %#x file %#x raw %#x' % (SITE_VA, off, word))
    print('  current target %#x' % cur)
    print('  desired target %#x (__get_commpage_priv_address)' % GETTER_TARGET)
    if cur == GETTER_TARGET:
        print('already bound')
    elif cur == STUB_TARGET:
        print('pending rebind from _unixnu_fileset_unmapped')
        if a.apply:
            struct.pack_into('<Q', data, off, new)
    else:
        raise SystemExit('unexpected current target %#x' % cur)
    if not a.apply:
        print('check only; no file written')
        return 0
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes), sha256 %s' % (out, len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
