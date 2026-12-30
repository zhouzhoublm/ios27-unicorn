#!/usr/bin/env python3
"""Panic reboot to fastboot without touching locks in panic context.

The K60 USB logger primes the PMIC restart reason for fastboot at every boot
("K60 USBLOG: PMIC restart reason primed for fastboot").  A later panic only
needs to flush the USB log and issue PSCI SYSTEM_RESET; re-running
k60_prime_restart() from panic context takes IOMemoryDescriptor /
IORecursiveLock locks and causes a nested panic (seen on usblog32).

Replace the 0x3c-byte kdp_machine_reboot_type() entry with:

    bti c
    stp x29, x30, [sp, #-0x10]!
    mov x29, sp
    bl  k60_usblog_panic_flush
    ; copy of the raw PSCI sequence at k60_usblog_reset_to_fastboot+0x4c:
    mov  w0, #9
    movk w0, #0x8400, lsl #16
    mov  x1, #0
    mov  x2, #0
    mov  x3, #0
    smc  #0
    b    .

The remaining 0x3c bytes are NOPs.  Boot args must drop DB_NMI
(debug=0x14e -> debug=0x14a) so arm64 panicDebugging is FALSE and the panic
path calls kdp_machine_reboot_type().

This is a bring-up patch; it assumes the K60 logger already primed the PMIC
reason before the panic.  If the PMIC was not primed, SYSTEM_RESET walks the
normal boot path rather than fastboot.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

FUNC_VA = 0xfffffff00ab6dfe4          # kdp_machine_reboot_type
NEXT_FUNC_VA = 0xfffffff00ab6e020     # next function, 0x3c bytes
FLUSH_VA = 0xfffffff00ae08124         # k60_usblog_panic_flush
SMC_SRC_VA = 0xfffffff00ae09414       # raw PSCI sequence in reset function
PACIBSP = 0xd503237f
BTI_C = 0xd503245f
NOP = 0xd503201f
STP = 0xa9bf7bfd
MOV_X29_SP = 0x910003fd
SMC_WORDS = (
    0x52800120,   # mov w0, #9
    0x72b08000,   # movk w0, #0x8400, lsl #16
    0xd2800001,   # mov x1, #0
    0xd2800002,   # mov x2, #0
    0xd2800003,   # mov x3, #0
    0xd4000003,   # smc #0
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


def offset_of(segs, va, size=4):
    for lo, hi, fileoff in segs:
        if lo <= va and va + size <= hi:
            return fileoff + (va - lo)
    raise SystemExit('unbacked address %#x' % va)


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
    g.add_argument('--apply', action='store_true', help='write the safe trampoline')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    off = offset_of(segs, FUNC_VA)
    words = list(struct.unpack_from('<%dI' % ((NEXT_FUNC_VA - FUNC_VA) // 4), data, off))
    # The raw SMC sequence must be present in this preimage.
    smc_off = offset_of(segs, SMC_SRC_VA, 24)
    smc = list(struct.unpack_from('<6I', data, smc_off))
    if tuple(smc) != SMC_WORDS:
        raise SystemExit('unexpected PSCI sequence at %#x: %s'
                         % (SMC_SRC_VA, ' '.join('%08x' % w for w in smc)))
    new = [BTI_C, STP, MOV_X29_SP, bl_word(FUNC_VA + 12, FLUSH_VA)]
    new += smc
    new += [0x14000000]  # b .
    new += [NOP] * (len(words) - len(new))
    if len(new) != len(words):
        raise SystemExit('trampoline size mismatch')
    already = words == new
    original = words[0] == PACIBSP and words[1] == STP and words[2] == MOV_X29_SP
    print('kdp_machine_reboot_type %#x' % FUNC_VA)
    print('  current entry %08x' % words[0])
    print('  flush %#x, raw PSCI at %#x' % (FLUSH_VA, SMC_SRC_VA))
    if already:
        print('already safe-patched')
    elif original:
        print('pending safe patch (%d bytes)' % (len(words) * 4))
    else:
        raise SystemExit('unexpected function entry %#x at %#x' % (words[0], FUNC_VA))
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
