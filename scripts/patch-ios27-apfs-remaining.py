#!/usr/bin/env python3
"""Bind the remaining identified APFS import GOT slots to native code.

The pinned 24A446 prelink left these APFS __DATA_CONST pointers at
_unixnu_fileset_unmapped.  Each target was identified from the original Apple
kernelcache by source order, the current native symbol table, and the callers
of the corresponding APFS auth stub:

  site 0x83d6128 -> _lck_rw_lock_shared_to_exclusive 0x72d2ac0
      original 0xabd7148, between lck_rw_lock_shared_gen and
      lck_rw_lock_exclusive_to_shared; APFS auth stub 0xaa7c994 has 16 callers
      and passes a single lck_rw_t pointer.
  site 0x83d60e8 -> _lck_rw_gate_destroy 0x72dcd1c
      original 0xabdd25c, between lck_rw_gate_alloc_init and gate_try_close;
      APFS stub 0xaa7c914 callers pass (lock, gate) and ignore the result.
  site 0x83d67d8 -> _vnode_getfromfd 0x758f500
      original 0xadb0fbc, a small wrapper that tail-calls the internal
      5-argument vnode-from-fd helper; APFS stub 0xaa7d6f4 has one caller,
      function 0xa9dd964, which passes (vfs_context, fd, &vnode).
  site 0x83cc708 -> _fifo_select 0x75bbf18
      original 0xade2bc4 calls _soo_select; native fifo_select calls
      _soo_select.
  site 0x83cc6f8 -> _fifo_ioctl 0x75bbda0
      original 0xade2d68 calls _soo_ioctl; native fifo_ioctl calls
      _soo_ioctl.
  site 0x83d5948 -> IORegistryEntry::propertyHasValue(const char*, OSObject*)
      0x7a5c538.  Original 0xb2c8fa0 is the third unpaired propertyHasValue
      overload between propertyExists(char*) and propertyExists(OSSymbol*,
      plane); APFS stub 0xaa7b9d4 callers pass (entry, key, value).
  site 0x83d5a88 -> IORegistryEntry::propertyHasValue(const char*, OSObject*,
      const IORegistryPlane*) 0x7a5c898.  Original 0xb2c92a0 is the third
      unpaired overload after the propertyExists(..., plane) group; APFS stub
      0xaa7bc54 callers pass (entry, key, value, plane).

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
    (0xfffffff0083d6128, 0xfffffff0072d2ac0, '_lck_rw_lock_shared_to_exclusive'),
    (0xfffffff0083d60e8, 0xfffffff0072dcd1c, '_lck_rw_gate_destroy'),
    (0xfffffff0083d67d8, 0xfffffff00758f500, '_vnode_getfromfd'),
    (0xfffffff0083cc708, 0xfffffff0075bbf18, '_fifo_select'),
    (0xfffffff0083cc6f8, 0xfffffff0075bbda0, '_fifo_ioctl'),
    (0xfffffff0083d5948, 0xfffffff007a5c538,
     'IORegistryEntry::propertyHasValue(const char*, OSObject*)'),
    (0xfffffff0083d5a88, 0xfffffff007a5c898,
     'IORegistryEntry::propertyHasValue(const char*, OSObject*, IORegistryPlane*)'),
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
