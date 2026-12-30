#!/usr/bin/env python3
"""Bind the native kernel's IOBlockStorageDevice references to IOStorageFamily.

The 24A446 prelink retains the genuine IOStorageFamily kext in the image, but
the native kernel's __got slots for IOBlockStorageDevice::gMetaClass and
__ZTV20IOBlockStorageDevice, plus the static PongUfsBlock::superClass slot,
still contain addresses from the reference kernelcache used to build the
native kernel.  IOStorageFamily and APFS load successfully, then NativeUfs
compares the runtime metaclass with the stale pointer and reports:

    PONG_UFS TRANSPORT: original storage metaclass not registered

This script rewrites those three 8-byte slots to the addresses actually used
by the retained kext in the pinned usblog prelinked image:

    gMetaClass  0xfffffff00b978bb0   (IOStorageFamily __DATA)
    __ZTV...    0xfffffff008314d88   (IOStorageFamily __DATA_CONST)

The addresses were derived from the IOStorageFamily MetaClass constructor
(which stores gMetaClass at __DATA+0x1d0 and initializes it with the class name
"IOBlockStorageDevice" and superClass slot __DATA_CONST+0x5bb8) and from
device/mac-build/storage-abi/bindings-layout.json (vtable, 190 method slots).

This is a bring-up binary patch for the pinned prelinked candidate, not a
replacement for fixing the XnuPrelink native-to-kext absolute-symbol binding.
The optional --restore-postmodload switches the earlier OSMetaClass
diagnostic patch back to the original superclass walk once the stale
metaclass and vtable references are bound.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

GOT_GMETA_VA = 0xfffffff007dd0000
GOT_VTABLE_VA = 0xfffffff007dd0008
SUPERCLASS_VA = 0xfffffff007e9bd10
POSTMODLOAD_VA = 0xfffffff00b294b44

STALE_GMETA = 0xfffffff00f96cbb0
STALE_VTABLE = 0xfffffff00c308d88
REAL_GMETA = 0xfffffff00b978bb0
REAL_VTABLE = 0xfffffff008314d88

POSTMODLOAD_ORIGINAL = bytes.fromhex('b50a40f9')   # ldr x21, [x21, #0x10]
POSTMODLOAD_BYPASS = bytes.fromhex('150080d2')     # mov x21, #0

SLOTS = (
    (GOT_GMETA_VA, STALE_GMETA, REAL_GMETA, '__got IOBlockStorageDevice::gMetaClass'),
    (GOT_VTABLE_VA, STALE_VTABLE, REAL_VTABLE, '__got __ZTV20IOBlockStorageDevice'),
    (SUPERCLASS_VA, STALE_GMETA, REAL_GMETA, 'PongUfsBlock::superClass'),
)


def segments(data):
    magic, cpu, _, _, ncmds, sizeofcmds = struct.unpack_from('<6I', data, 0)
    if magic != 0xfeedfacf or cpu != 0x100000c:
        raise SystemExit('not a 64-bit ARM Mach-O')
    result = []
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', data, off)
        if cmd == 0x19:
            name = data[off + 8:off + 24].rstrip(b'\0').decode()
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<4Q', data, off + 24)
            result.append((name, vmaddr, vmsize, fileoff, filesize))
        off += size
    return result


def offset_of(segs, va, size=8):
    for name, vmaddr, vmsize, fileoff, filesize in segs:
        if vmaddr <= va and va + size <= vmaddr + filesize:
            return fileoff + (va - vmaddr)
    raise SystemExit('unbacked address %#x' % va)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('kernel', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='verify slots; do not write (default)')
    mode.add_argument('--apply', action='store_true', help='write the bound pointers')
    parser.add_argument('--restore-postmodload', action='store_true',
                        help='also restore the original postModLoad superclass walk')
    parser.add_argument('--output', type=Path,
                        help='output path for --apply (default: overwrite input)')
    args = parser.parse_args()

    data = bytearray(args.kernel.read_bytes())
    segs = segments(data)
    changed = 0
    for va, stale, real, label in SLOTS:
        off = offset_of(segs, va)
        current, = struct.unpack_from('<Q', data, off)
        if current == real:
            print('ok      %-42s %#x file=%#x already bound' % (label, va, off))
            continue
        if current != stale:
            raise SystemExit('%s at %#x holds %#x, expected stale %#x or bound %#x'
                             % (label, va, current, stale, real))
        print('pending %-42s %#x file=%#x %#x -> %#x'
              % (label, va, off, stale, real))
        if args.apply:
            struct.pack_into('<Q', data, off, real)
            changed += 1

    post_off = offset_of(segs, POSTMODLOAD_VA, 4)
    post = bytes(data[post_off:post_off + 4])
    if args.restore_postmodload:
        if post == POSTMODLOAD_ORIGINAL:
            print('ok      postModLoad superclass walk already original')
        elif post == POSTMODLOAD_BYPASS:
            print('pending postModLoad bypass -> original ldr x21,[x21,#0x10]')
            if args.apply:
                data[post_off:post_off + 4] = POSTMODLOAD_ORIGINAL
                changed += 1
        else:
            raise SystemExit('unexpected postModLoad bytes %s at %#x' % (post.hex(), POSTMODLOAD_VA))
    else:
        state = 'original' if post == POSTMODLOAD_ORIGINAL else (
            'bypass' if post == POSTMODLOAD_BYPASS else 'unknown ' + post.hex())
        print('info    postModLoad superclass walk: %s' % state)

    if not args.apply:
        print('check only; no file written')
        return 0
    out = args.output or args.kernel
    out.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    print('wrote %s (%d bytes, %d pointers changed), sha256 %s'
          % (out, len(data), changed, digest))
    return 0


if __name__ == '__main__':
    sys.exit(main())
