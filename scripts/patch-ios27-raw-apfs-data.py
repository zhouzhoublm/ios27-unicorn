#!/usr/bin/env python3
"""Let PongUfsBlock::start accept the raw APFS Data window (bring-up patch).

The 24A446 root image from the metal-userdata build stores OS, SystemOS and
Data as raw APFS containers (NXSB at +32, block size 4096).  The pinned
NativeUfs source only enables its raw-APFS compatibility branch when
window.name == "OS"; Data still requires the older GPT header ("EFI PART" at
+512) and would be rejected with "Data window has no supported filesystem
header", leaving the writable Data disk unpublished.

In the pinned prelinked image, PongUfsBlock::start has:

    0xfffffff00b45793c  ldr  x0, [x19, #0xa8]   ; window.name
    0xfffffff00b457940  adrp x1, ...            ; "OS"
    0xfffffff00b457944  add  x1, x1, #0xe80
    0xfffffff00b457948  bl   strcmp
    0xfffffff00b45794c  cbnz w0, not_raw_apfs   ; e0 00 00 35

Replacing the cbnz with NOP lets every window take the NXSB@32 + 4096 check,
which also covers Data in this raw-APFS image.  GPT-wrapped windows in the
same image would no longer fall back to the GPT path; this is a bring-up
binary patch for the current 24A446 userdata image, not the final source fix
(the source should add "Data" to the rawApfsRoot condition or accept both
formats independently of the window name).
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

TARGET_VA = 0xfffffff00b45794c
CONTEXT_VA = 0xfffffff00b45793c
CONTEXT = bytes.fromhex('605640f961f2fdf021003a91ef10e497')
CBNZ = bytes.fromhex('e0000035')   # cbnz w0, ...
NOP = bytes.fromhex('1f2003d5')    # nop


def offset_of(data, va, size=4):
    magic, cpu, _, _, ncmds, _ = struct.unpack_from('<6I', data, 0)
    if magic != 0xfeedfacf or cpu != 0x100000c:
        raise SystemExit('not a 64-bit ARM Mach-O')
    off = 32
    for _ in range(ncmds):
        cmd, size_ = struct.unpack_from('<II', data, off)
        if cmd == 0x19:
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<4Q', data, off + 24)
            if vmaddr <= va and va + size <= vmaddr + filesize:
                return fileoff + (va - vmaddr)
        off += size_
    raise SystemExit('unbacked address %#x' % va)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('kernel', type=Path)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--check', action='store_true', help='verify only (default)')
    g.add_argument('--apply', action='store_true', help='write NOP')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    off = offset_of(data, TARGET_VA, 4)
    ctx_off = offset_of(data, CONTEXT_VA, len(CONTEXT))
    if bytes(data[ctx_off:ctx_off + len(CONTEXT)]) != CONTEXT:
        raise SystemExit('PongUfsBlock::start context differs at %#x (file %#x)'
                         % (CONTEXT_VA, ctx_off))
    cur = bytes(data[off:off + 4])
    print('PongUfsBlock::start window-name branch at %#x file %#x: %s'
          % (TARGET_VA, off, cur.hex()))
    if cur == NOP:
        print('already patched (NOP)')
    elif cur == CBNZ:
        print('pending cbnz w0 -> nop (allow raw APFS for Data)')
        if a.apply:
            data[off:off + 4] = NOP
    else:
        raise SystemExit('unexpected instruction %s' % cur.hex())
    if not a.apply:
        print('check only; no file written')
        return 0
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes) sha256 %s' % (out, len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
