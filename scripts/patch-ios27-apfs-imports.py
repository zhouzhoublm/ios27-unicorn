#!/usr/bin/env python3
"""Rebind identified APFS import GOT slots from the panic stub to native code.

APFS's __DATA_CONST import table contains GOT slots that the pinned 24A446
prelink left pointing at _unixnu_fileset_unmapped because the reference native
kernel functions were not paired.  The current prelinked image uses format-8
chained pointers; the GOT sites are already in the chain walk, so changing only
the 30-bit target offset preserves auth/key/diversity/step bits.

Each mapping below was derived from the original Apple kernelcache and the
current native kernel (neighbor function order and native symbols):

  site 0x83d5ac0 -> __get_commpage_priv_address 0xadaf268
      original getter 0xad52ec0; _commpage_populate stores x19 at the global
      that this getter returns; APFS checks commpage+0x13 bit 2 =
      kHasARMv8Crc32 before building the CRC32C table.
  site 0x83d5a20 -> IOService::getResourceService 0xb3213d4
      original 0xb2e5f8c, the getter immediately after getPMRootDomain in the
      IOService source order.
  site 0x83d6640 -> _vfs_getnewfsid 0xae37c74
      original 0xada1e04, between _vfs_getvfs_with_vfsops and _vnode_create;
      the native gap function with matching order/size is _vfs_getnewfsid.
  site 0x83d65c8 -> _vfs_context_iopolicy_unassigned_0x8000 0xae64a2c
      original 0xadd2e78, between _vfs_context_ignores_content_protection and
      _vfs_context_get_special_port.  Current XNU kpi_vfs.c defines the helper
      as __unused -> FALSE.
  site 0x83d5e40 -> _decmpfs_cnode_free 0xae7de24
      original 0xadee60c, between _decmpfs_cnode_alloc and
      _decmpfs_cnode_init; native gap has _decmpfs_cnode_free.
  site 0x83d6050 -> _ktriage_record 0xb0c4844
      original 0xb092a0c, between _kdebug_storage_alloc and _ktriage_extract;
      native gap has _ktriage_record.

Other APFS imports remain stubbed (lck_rw/lck_rw_gate, fifo, IORegistryEntry
property helpers, graft_secureboot, etc.) and need separate review.  This is a
bring-up binary patch for the pinned preimage, not a replacement for fixing
XnuPrelink native-to-kext pairing.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

COLLECTION_BASE = 0xfffffff007004000
STUB_TARGET = 0xfffffff00ab6e9e0
IMPORTS = (
    (0xfffffff0083d5ac0, 0xfffffff00adaf268, '__get_commpage_priv_address'),
    (0xfffffff0083d5a20, 0xfffffff00b3213d4, 'IOService::getResourceService'),
    (0xfffffff0083d6640, 0xfffffff00ae37c74, '_vfs_getnewfsid'),
    (0xfffffff0083d65c8, 0xfffffff00ae64a2c, '_vfs_context_iopolicy_unassigned_0x8000'),
    (0xfffffff0083d5e40, 0xfffffff00ae7de24, '_decmpfs_cnode_free'),
    (0xfffffff0083d6050, 0xfffffff00b0c4844, '_ktriage_record'),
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
