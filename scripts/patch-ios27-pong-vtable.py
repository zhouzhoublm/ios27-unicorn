#!/usr/bin/env python3
"""Reconnect inherited PongUfsBlock vtable slots to the chained-fixup walk.

The native kernel's __ZTV12PongUfsBlock has seven inherited
IOBlockStorageDevice slots that were resolved against the reference
kernelcache and encoded as raw chained-pointer words.  They are not in the
prelinked image's chained-fixup walk: the preceding chain slot steps over
them, so at runtime their target is never rebased or PAC-signed.

Starting at slot 33 (IOBlockStorageDevice::getProperty), IORegistryEntry::init
loads that unprocessed word and branches through it, causing:

    PAC failure from kernel with IA key while branching to x8 ...
    Kernel Extensions in backtrace: com.apple.iokit.IOStorageFamily

This script inserts the seven slots into the native vtable's chain (fixing the
predecessor steps), and fills each slot with the target/diversity/auth bits
from the current IOBlockStorageDevice vtable in the retained kext.  The chain
walker then rebases and PAC-signs them at boot exactly like the base vtable.

Slots repaired (PongUfsBlock table at 0xfffffff007e9bd18, object vptr +0x10):

    21  IOBlockStorageDevice::init(OSDictionary*)
    33  IOBlockStorageDevice::getProperty(const OSSymbol*) const
    44  IOBlockStorageDevice::setProperties(OSObject*)
    185 IOBlockStorageDevice::requestIdle()
    186 IOBlockStorageDevice::doUnmap(...)
    187 IOBlockStorageDevice::doSetPriority(...)
    189 IOBlockStorageDevice::doGetProvisionStatus(...)

The current base vtable is at 0xfffffff008314d88 (IOStorageFamily __DATA_CONST).
This is a bring-up patch for the pinned prelinked image, not the final
XnuPrelink native-to-kext binding fix.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

PONG_ZTV = 0xfffffff007e9bd18       # table start (16-byte header included)
PONG_VPTR = PONG_ZTV + 0x10
BASE_ZTV = 0xfffffff008314d88
BASE_VPTR = BASE_ZTV + 0x10

# (predecessor slot, missing slots in order, successor slot)
GROUPS = (
    (20, (21,), 22),
    (32, (33,), 34),
    (43, (44,), 45),
    (184, (185, 186, 187), 188),
    (188, (189,), 193),
)
STEP_MASK = 0xfff << 51
AUTH = 1 << 63
AUTH_ADDR_DIV = 1 << 48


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


def step(word):
    return (word >> 51) & 0xfff


def with_step(word, value):
    return (word & ~STEP_MASK) | ((value & 0xfff) << 51)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('kernel', type=Path)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--check', action='store_true', help='verify only (default)')
    g.add_argument('--apply', action='store_true', help='write the repaired vtable')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    base = 0xfffffff007004000  # collection base of this pinned prelinked image
    mapped = [(lo, hi) for lo, hi, _ in segs]
    def in_image(va):
        return any(lo <= va < hi for lo, hi in mapped)
    def read_word(va):
        off = offset_of(segs, va)
        return struct.unpack_from('<Q', data, off)[0]
    def read_base_word(slot):
        return read_word(BASE_VPTR + slot * 8)
    def target_of(word):
        # The pinned prelinked image uses format-8 chain words; auth slots keep
        # the 30-bit target offset in the low bits.
        return base + (word & 0x3fffffff)

    changed = 0
    for pred_slot, missing, succ_slot in GROUPS:
        pred_va = PONG_VPTR + pred_slot * 8
        succ_va = PONG_VPTR + succ_slot * 8
        first_va = PONG_VPTR + missing[0] * 8
        pred_off = offset_of(segs, pred_va)
        pred_word = struct.unpack_from('<Q', data, pred_off)[0]
        expected_old_step = (succ_va - pred_va) // 4
        if step(pred_word) != expected_old_step:
            raise SystemExit('slot %d step is %d, expected the original gap %d'
                             % (pred_slot, step(pred_word), expected_old_step))
        print('slot %d (pred %d -> succ %d): old step %d, new step %d'
              % (missing[0], pred_slot, succ_slot, step(pred_word), (first_va - pred_va) // 4))
        if a.apply:
            struct.pack_into('<Q', data, pred_off, with_step(pred_word, (first_va - pred_va) // 4))
            changed += 1
        for i, slot in enumerate(missing):
            va = PONG_VPTR + slot * 8
            off = offset_of(segs, va)
            old = struct.unpack_from('<Q', data, off)[0]
            bword = read_base_word(slot)
            btarget = target_of(bword)
            if not in_image(btarget):
                raise SystemExit('base vtable slot %d target %#x is not mapped' % (slot, btarget))
            if not (bword & AUTH) or ((bword >> 32) & 0xffff) != ((old >> 32) & 0xffff):
                raise SystemExit('base slot %d auth/diversity differs from Pong slot' % slot)
            nxt = (PONG_VPTR + missing[i + 1] * 8) if i + 1 < len(missing) else succ_va
            new_step = (nxt - va) // 4
            new = with_step(bword, new_step)
            print('  insert slot %d at %#x: old raw %#x -> base target %#x, step %d'
                  % (slot, va, old, btarget, new_step))
            if a.apply:
                struct.pack_into('<Q', data, off, new)
                changed += 1
    if not a.apply:
        print('check only; no file written')
        return 0
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes, %d chain words changed), sha256 %s'
          % (out, len(data), changed, hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
