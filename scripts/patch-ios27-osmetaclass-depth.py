#!/usr/bin/env python3
"""Raise the OSMetaClass instance-walk depth limit (bring-up diagnostic).

OSMetaClass::applyToInstances() reads sDeepestClass and panics with
">maxDepth @OSMetaClass.cpp:1118" when its instance set tree is deeper than
that value.  On the pinned prelinked kernel the load is:

    adrp x8, ...
    ldr  w26, [x8, #0x500]      # sDeepestClass
    cmp  w26, #0x19

Replace the load with a fixed MOVZ so the walk can size its arrays and finish.
This is a diagnostic workaround for the bring-up image, not a fix for why the
class depth bookkeeping is lower than the instance tree.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

LOAD_VA = 0xfffffff00b295118          # ldr w26, [x8, #0x500]
LDR_W26_SDEEPEST = 0xb945011a
MOVZ_W26_PREFIX = 0x5280001a          # movz w26, #imm16, lsl #0
MOVZ_W26_MASK = 0xffe0001f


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


def movz_w26(value):
    if not 0 <= value <= 0xffff:
        raise SystemExit('max depth must fit in 16 bits')
    return MOVZ_W26_PREFIX | (value << 5)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('kernel', type=Path)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--check', action='store_true', help='verify only (default)')
    g.add_argument('--apply', action='store_true', help='write the fixed limit')
    p.add_argument('--max-depth', type=int, default=64,
                   help='fixed OSMetaClass walk depth (default: 64)')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    off = offset_of(segments(data), LOAD_VA)
    word = struct.unpack_from('<I', data, off)[0]
    print('applyToInstances sDeepestClass load %#x at %#x' % (word, LOAD_VA))
    if word == LDR_W26_SDEEPEST:
        current = None
    elif (word & MOVZ_W26_MASK) == MOVZ_W26_PREFIX:
        current = (word >> 5) & 0xffff
    else:
        raise SystemExit('unexpected instruction %#010x at %#x' % (word, LOAD_VA))
    new = movz_w26(a.max_depth)
    already = word == new
    print('  target maxDepth=%d (%#010x)' % (a.max_depth, new))
    if already:
        print('already patched with maxDepth=%d' % current)
    elif current is not None:
        print('currently patched with maxDepth=%d; will replace' % current)
    else:
        print('pending patch (replace sDeepestClass load with MOVZ)')
    if not a.apply:
        print('check only; no file written')
        return 0
    if not already:
        struct.pack_into('<I', data, off, new)
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes), sha256 %s'
          % (out, len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
