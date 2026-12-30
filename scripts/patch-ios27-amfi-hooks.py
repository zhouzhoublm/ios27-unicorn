#!/usr/bin/env python3
"""Leave AMFI's vnode signature/exec MAC hooks NULL (bring-up diagnostic).

The prelinked kernel includes Apple's real AppleMobileFileIntegrity kext.
Its MAC policy registers mpo_vnode_check_signature at ops-table offset 0x980
and mpo_vnode_check_exec at offset 0x810.  The signature hook rejects the
adhoc-signed /pong/init development helper with:

    AMFI: '/pong/init' is adhoc signed.
    AMFI: '/pong/init': unsuitable CT policy 0 ... rejecting signature.

The policy is built at runtime in init code at 0x920fb4c onward: x8 is the
ops table (0x80c33e8) and the two PAC-signed hook pointers are stored with
str x16, [x8, #0x980] (0x920fbdc) and str x16, [x8, #0x810] (0x920fc90).
Both slots are zero in the preimage.  Replace those two stores with NOPs so
the MAC framework's MAC_CHECK macro skips the NULL hooks.  The miniamfi
development policy (amfi_get_out_of_my_way=1) and the rest of the AMFI
policy/ops table remain registered.

This is a development bypass for the bring-up kernel, not a substitute for
signing the helper with a trust-cache-accepted identity.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

NOP = 0xd503201f
STORES = (
    (0xfffffff00920fbdc, 0xf904c110, 'mpo_vnode_check_signature', 0x980),
    (0xfffffff00920fc90, 0xf9040910, 'mpo_vnode_check_exec', 0x810),
)
OPS_BASE = 0xfffffff0080c33e8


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


def offset_of(segs, va, size=1):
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
    g.add_argument('--apply', action='store_true', help='NOP the hook stores')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    pending = 0
    for va, expected, name, ops_off in STORES:
        off = offset_of(segs, va)
        word, = struct.unpack_from('<I', data, off)
        slot_off = offset_of(segs, OPS_BASE + ops_off, 8)
        slot, = struct.unpack_from('<Q', data, slot_off)
        if slot != 0:
            raise SystemExit('%s ops slot %#x is not zero in preimage: %#x'
                             % (name, OPS_BASE + ops_off, slot))
        if word == NOP:
            print('patched  %#x %s (store already NOP)' % (va, name))
        elif word == expected:
            print('pending  %#x %s (NOP the PAC store)' % (va, name))
            pending += 1
        else:
            raise SystemExit('%s: unexpected instruction %#010x at %#x'
                             % (name, word, va))
    if not a.apply:
        print('check only; no file written (%d pending)' % pending)
        return 0
    for va, expected, name, ops_off in STORES:
        off = offset_of(segs, va)
        struct.pack_into('<I', data, off, NOP)
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes), sha256 %s'
          % (out, len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
