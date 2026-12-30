#!/usr/bin/env python3
"""Make panic reboots flush the USB log and reset to fastboot.

On this kernel IOPlatformExpert::haltRestart reaches the K60 reset hook through
an authenticated PE_halt_restart pointer (braa with diversity 0xba5), so simply
writing a raw function address into that global would fail authentication.

kdp_machine_reboot_type() is an ordinary function called from the panic path
when panicDebugging is FALSE.  Its first 0x3c bytes are replaced by a small
trampoline:

    bti c
    stp x29, x30, [sp, #-0x10]!
    mov x29, sp
    bl  k60_usblog_panic_flush
    b   k60_usblog_reset_to_fastboot

k60_usblog_panic_flush drains the USB console tail when the K60 USB logger is
already running.  k60_usblog_reset_to_fastboot publishes the bootloader PMIC
restart reason and never returns (it issues PSCI SYSTEM_RESET and then spins).

The companion boot-argument change must remove DB_NMI from debug=0x14e:
on arm64 DB_NMI makes panicDebugging TRUE, which skips the call to
kdp_machine_reboot_type() entirely.  debug=0x14a keeps the panic printing bits
and lets the path reach kdp_machine_reboot_type().

This is a bring-up binary patch for the pinned preimage, not a replacement for
enabling PongBootCapture in the kernel source build.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

FUNC_VA = 0xfffffff00ab6dfe4          # kdp_machine_reboot_type
NEXT_FUNC_VA = 0xfffffff00ab6e020     # _log, immediately after the function
FLUSH_VA = 0xfffffff00ae08124         # k60_usblog_panic_flush
RESET_VA = 0xfffffff00ae093c8         # k60_usblog_reset_to_fastboot
PACIBSP = 0xd503237f
BTI_C = 0xd503245f
NOP = 0xd503201f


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


def b_word(at, target):
    delta = target - at
    if delta % 4:
        raise SystemExit('unaligned branch from %#x to %#x' % (at, target))
    imm = (delta // 4) & 0x03ffffff
    return 0x14000000 | imm


def bl_word(at, target):
    delta = target - at
    if delta % 4:
        raise SystemExit('unaligned branch from %#x to %#x' % (at, target))
    imm = (delta // 4) & 0x03ffffff
    return 0x94000000 | imm


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('kernel', type=Path)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--check', action='store_true', help='verify only (default)')
    g.add_argument('--apply', action='store_true', help='write the trampoline')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    off = offset_of(segs, FUNC_VA)
    words = list(struct.unpack_from('<%dI' % ((NEXT_FUNC_VA - FUNC_VA) // 4), data, off))
    if words[0] != PACIBSP:
        raise SystemExit('unexpected function entry %#x at %#x' % (words[0], FUNC_VA))
    stp = words[1]
    mov = words[2]
    # stp x29, x30, [sp, #-0x10]! and mov x29, sp
    if stp != 0xa9bf7bfd or mov != 0x910003fd:
        raise SystemExit('unexpected prologue %#x %#x at %#x' % (stp, mov, FUNC_VA))

    new = [BTI_C, stp, mov,
           bl_word(FUNC_VA + 12, FLUSH_VA),
           b_word(FUNC_VA + 16, RESET_VA)]
    new += [NOP] * (len(words) - len(new))
    if len(new) != len(words):
        raise SystemExit('trampoline size mismatch')
    already = words == new
    print('kdp_machine_reboot_type %#x' % FUNC_VA)
    print('  prologue %#010x %#010x' % (stp, mov))
    print('  trampoline -> flush %#x, reset %#x' % (FLUSH_VA, RESET_VA))
    if already:
        print('already patched')
    else:
        print('pending patch (%d bytes, %d NOP slots)' % (len(words) * 4, len(new) - 5))
    if not a.apply:
        print('check only; no file written')
        return 0
    if not already:
        struct.pack_into('<%dI' % len(new), data, off, *new)
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes), sha256 %s'
          % (out, len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
