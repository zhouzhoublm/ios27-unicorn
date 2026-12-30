#!/usr/bin/env python3
"""Bind identified unresolved imports of Apple's Sandbox kext.

com.apple.security.sandbox has six auth-GOT sites still pointing at
_unixnu_fileset_unmapped in the pinned preimage.  Two can be identified from
the original Apple kernelcache reference targets and the same targets already
used by APFS:

  site 0x83c2080 -> 0xab8aac0  _lck_rw_lock_shared_to_exclusive
      reference 0xabd7148, the same reference target APFS's site 0x83d6128
      uses.  Sandbox open authorization calls it while upgrading a shared
      cache lock (usblog40 panic at 0xa8ee160).

  site 0x83c24a8 -> 0xae47500  _vnode_getfromfd
      reference 0xadb0fbc, the same reference target APFS's site 0x83d67d8
      uses (small wrapper around the 5-argument vnode-from-fd helper).

  site 0x83c1f98 -> 0xb151568  _extended_research_mode_state
  site 0x83c22e0 -> 0xb151508  _research_mode_state
  site 0x83c22e8 -> 0xb1515d0  _restricted_execution_mode_state
      reference targets 0xb11ac54, 0xb11ac10 and 0xb11acd8 sit in source
      order right after developer_mode_state (ref 0xb11abf4), matching the
      native kern_codesigning.c order research -> extended -> restricted.
      Sandbox's open authorization switch calls extended_research_mode_state
      at 0xa8ec8ac (usblog41 panic).

The remaining Sandbox site 0x83c23b8 (reference 0xac11bd8, a tiny task getter
ldrb w0,[x0,#0x6a8]) is not guessed here; bind it only after identifying its
caller/target.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

COLLECTION_BASE = 0xfffffff007004000
STUB_TARGET = 0xfffffff00ab6e9e0
IMPORTS = (
    (0xfffffff0083c1f98, 0xfffffff00b151568, '_extended_research_mode_state'),
    (0xfffffff0083c22e0, 0xfffffff00b151508, '_research_mode_state'),
    (0xfffffff0083c22e8, 0xfffffff00b1515d0, '_restricted_execution_mode_state'),
    (0xfffffff0083c2080, 0xfffffff00ab8aac0, '_lck_rw_lock_shared_to_exclusive'),
    (0xfffffff0083c24a8, 0xfffffff00ae47500, '_vnode_getfromfd'),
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
        cur = (COLLECTION_BASE + (word & 0x3fffffff)) & 0xffffffffffffffff
        new_off = (target - COLLECTION_BASE) & 0x3fffffff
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
