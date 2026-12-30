#!/usr/bin/env python3
"""Leave AMFI's vnode signature/exec MAC hooks NULL (bring-up diagnostic).

The prelinked kernel includes Apple's real AppleMobileFileIntegrity kext.
Its MAC policy registers mpo_vnode_check_signature at ops-table offset 0x980
and mpo_vnode_check_exec at offset 0x810.  On usblog35 the signature hook
rejected the adhoc-signed /pong/init development helper with:

    AMFI: '/pong/init' is adhoc signed.
    AMFI: '/pong/init': unsuitable CT policy 0 ... rejecting signature.

The policy is built at runtime in init code at 0x920fb4c onward: x8 is the
ops table (0x80c33e8).  Hook stores handled here:

  mpo_cred_label_update_execve   offset 0x90   str at 0x920fbb4
  mpo_proc_check_launch_constraints offset 0x158 str at 0x920fc54
  mpo_vnode_check_exec           offset 0x810  str at 0x920fc90
  mpo_vnode_check_signature      offset 0x980  str at 0x920fbdc

The signature hook rejected the adhoc-signed /pong/init on usblog35.  After
the signature and exec hooks were NULLed, the credential-label hook ran and
caused a data abort in _csblob_os_entitlements_set+0x48 because the skipped
validation left incomplete entitlements (usblog37).  After that hook was
NULLed, process_signature reached the launch-constraints hook (usblog39),
which tail-called an unresolved AMFI import (GOT 0x80c8298).  All four slots
are zero in the preimage.  Replace the stores with NOPs so the MAC framework
skips the NULL hooks.  The miniamfi development policy
(amfi_get_out_of_my_way=1) and the rest of the AMFI policy/ops table remain
registered.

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
    (0xfffffff00920fbb4, 0xf9004910, 'mpo_cred_label_update_execve', 0x90),
    (0xfffffff00920fc54, 0xf900ad10, 'mpo_proc_check_launch_constraints', 0x158),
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
