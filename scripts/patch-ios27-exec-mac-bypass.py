#!/usr/bin/env python3
"""Skip the ip_mac_return kill branch in process_signature (bring-up).

On usblog38, with AMFI's vnode signature/exec/cred-label hooks NULLed,
process_signature() still saw imgp->ip_mac_return != 0 and killed PID 1 with
SIGKILL / OS_REASON_EXEC / EXEC_EXIT_REASON_SECURITY_POLICY (namespace 9,
code 8), which panics because PID 1 is initproc:

    unexpected SIGKILL of init with reason -- namespace 9 code 0x8

The nonzero value comes from kauth_proc_label_update_execve() ->
label_update_return, set into imgp->ip_mac_return in exec_handle_sugid().
In the pinned kernel process_signature() starts at 0xb0fd8a4 and checks
imgp->ip_mac_return at 0xb0fd940/0xb0fd944:

    0xb0fd940: ldr w26, [x20, #0x2dc]
    0xb0fd944: cbz w26, 0xb0fda04

The nonzero branch builds os_reason_create(OS_REASON_EXEC=9,
EXEC_EXIT_REASON_SECURITY_POLICY=8).  Replace the conditional branch with
an unconditional branch to 0xb0fda04, so execution continues with the
remaining code-signature checks.  This is a development bypass; the
helper's AMFI/Sandbox label update was intentionally not completed.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

BRANCH_VA = 0xfffffff00b0fd944
EXPECTED = 0x3400061a      # cbz w26, 0xb0fda04
PATCHED = 0x14000030       # b 0xb0fda04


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


def offset_of(segs, va, size=4):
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
    g.add_argument('--apply', action='store_true', help='patch the branch')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    off = offset_of(segments(data), BRANCH_VA)
    word, = struct.unpack_from('<I', data, off)
    print('process_signature ip_mac_return branch %#x: %#010x' % (BRANCH_VA, word))
    if word == PATCHED:
        print('already bypassed (unconditional branch)')
    elif word == EXPECTED:
        print('pending: skip the security-policy kill branch')
    else:
        raise SystemExit('unexpected instruction %#010x at %#x' % (word, BRANCH_VA))
    if not a.apply:
        print('check only; no file written')
        return 0
    if word != PATCHED:
        struct.pack_into('<I', data, off, PATCHED)
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes), sha256 %s'
          % (out, len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
