#!/usr/bin/env python3
"""Rebind APFS's two-argument gate close import to the right native symbol.

The original Apple APFS kext has an auth-stub GOT site at 0x83d60e0 whose
reference target is 0xabdd624.  That reference function reads the gate from
x1 (a two-argument API, lck_rw_gate_close), but the prelink's reference-order
map names 0xabdd624 as one-argument _gate_close and binds the site to native
_gate_close (0xab95068).  APFS lookup then calls it with x0=lock, x1=gate, so
_gate_close interprets the lock pointer as a gate and panics:

    Gate used is invalid @locks.c:2409

The native function that reads the gate from x1 is _lck_rw_gate_close
(0xab95008).  Retarget just that GOT site to it.

This is a bring-up binary patch for the pinned preimage; the real fix belongs
in XnuPrelink's reference-to-native pairing.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

SITE = 0xfffffff0083d60e0               # APFS __auth_got entry
STUB = 0xfffffff00aa7c904               # auth stub that loads SITE
WRONG = 0xfffffff00ab95068              # native _gate_close (one argument)
TARGET = 0xfffffff00ab95008             # native _lck_rw_gate_close (lock, gate)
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
    g.add_argument('--apply', action='store_true', help='retarget the GOT site')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    # Verify the auth stub really loads the GOT site we are about to change:
    # adrp x17, page; add x17, x17, #off; ldr x16, [x17]; braa x16, x17
    stub_off = offset_of(segs, STUB, 16)
    words = struct.unpack_from('<4I', data, stub_off)
    adrp_imm = ((words[0] >> 29) & 0x3) | (((words[0] >> 5) & 0x7ffff) << 2)
    if adrp_imm & 0x100000:
        adrp_imm -= 0x200000
    pc_page = STUB & ~0xfff
    page = (pc_page + (adrp_imm << 12)) & 0xffffffffffffffff
    add_imm = (words[1] >> 10) & 0xfff
    if words[1] & 0x1f != 0x11 or page + add_imm != SITE:
        raise SystemExit('stub %#x does not load GOT site %#x' % (STUB, SITE))
    off = offset_of(segs, SITE)
    word, = struct.unpack_from('<Q', data, off)
    cur = (COLLECTION_BASE + (word & 0x3fffffff)) & 0xffffffffffffffff
    label = '_gate_close' if cur == WRONG else ('_lck_rw_gate_close' if cur == TARGET else '?')
    print('APFS GOT %#x current %#x (%s)' % (SITE, cur, label))
    if cur == WRONG:
        print('pending: retarget to _lck_rw_gate_close %#x' % TARGET)
    elif cur == TARGET:
        print('already retargeted to _lck_rw_gate_close')
    else:
        raise SystemExit('unexpected current target %#x' % cur)
    if not a.apply:
        print('check only; no file written')
        return 0
    new_off = (TARGET - COLLECTION_BASE) & 0x3fffffff
    new = (word & ~0x3fffffff) | new_off
    struct.pack_into('<Q', data, off, new)
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes), sha256 %s'
          % (out, len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
