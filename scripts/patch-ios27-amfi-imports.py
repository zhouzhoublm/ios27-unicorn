#!/usr/bin/env python3
"""Bind nineteen AMFI-related imports identified from the original kernelcache.

These APFS/AMFI __DATA_CONST slots still point at _unixnu_fileset_unmapped in
the pinned prelink.  The mappings follow the original function's paired
neighbours, native symbol order, and in several cases an exact code or
descriptor match:

  site 0x80c8058 -> _check_trust_cache_runtime_for_uuid 0xb15001c
      only native function between trust_cache_runtime_init and
      unload_trust_cache; same 0x24/0x38 return-code checks.
  site 0x80c8328 -> _memchr 0xae0ade0
      original 0xad7157c is the only function between _strsep and _url_decode
      and is byte-for-byte equivalent to the native memchr loop.
  site 0x80c80b8 -> _csblob_get_auxiliary_info 0xb0d49e4
      simple ldr x0,[x0,#0xe8] getter; native loads the layout-shifted field
      0xb8.
  site 0x80c8120 -> _csblob_get_trust_level 0xb0d49f0
      original 0xb0a30b4 is the trust-level accessor between set_auxiliary_info
      and get_storage_addr; native returns -1 in this build.
  site 0x80c80d0 -> _csblob_get_code_directory 0xb0d49fc
      simple ldr x0,[x0,#0xb0] getter; native loads field 0x80.
  site 0x80c8140 -> _csblob_os_entitlements_set 0xb0d4a90
      original 0xb0a3158 retains x1 and stores it at csblob+0xd0.
  site 0x80c8130 -> _csblob_os_entitlements_copy 0xb0d4b20
      original 0xb0a31c4 returns a retained object from csblob+0xd0.
  site 0x80c8138 -> _csblob_os_entitlements_get 0xb0d4ba8
      original 0xb0a323c returns the object from csblob+0xd0.
  site 0x80c80e0 -> _csblob_get_entitlements 0xb171008
      original 0xb13cae4 sits between csblob_find_blob_bytes and
      csblob_get_der_entitlements_unsafe; same bzero/memcmp/stack-check calls.
  site 0x80c80d8 -> _csblob_get_der_entitlements 0xb17122c
      original 0xb13ccb0 sits between csblob_get_der_entitlements_unsafe and
      ubc_info_init_internal; same bzero/memcmp/stack-check calls.
  site 0x80c81c8 -> _enable_developer_mode 0xb1514d0
      original 0xb11ab54 builds the developer-mode query with value 1 and calls
      the same helper as native enable (0x7899b10).
  site 0x80c81c0 -> _disable_developer_mode 0xb1514dc
      original 0xb11aba4 is the corresponding query with value 0.
  site 0x80c8450 -> _query_trust_cache_with_length 0xb150870
      original 0xb11a1a0 takes (query_type, cdhash, length, token) and reads the
      token from x3; the paired 0xb11a258 takes the token from x2 (the no-length
      wrapper).  Native query_trust_cache_with_length takes the same four args.
  site 0x80c8448 -> _query_trust_cache_for_rem_with_length 0xb150890
      original 0xb11a314 takes (cdhash, length, rem_perms) and reads rem_perms
      from x2; 0xb11a394 is the corresponding two-argument wrapper.
  site 0x80c81a0 -> _csvnode_invalidate_flags 0xb0d4580
      original 0xb0a2cc8 takes vnode locks and calls the UBC/cs-blob and
      zalloc_ro_mut helpers, matching native csvnode_invalidate_flags rather
      than the shorter csblob_invalidate_flags.
  site 0x80c83c8 -> _proc_getcdhash_with_length 0xb1126e8
      original 0xb0dea00 takes (proc, cdhash, length) and copies the hash after
      checking capacity; native proc_getcdhash_with_length has the same
      signature.  The adjacent original 0xb0deaf8 has no fixup site; its
      pairing-map label does not affect any import.
  site 0x80c83d0 -> _proc_getexecutablevnode 0xb112b7c
      original 0xb0df0b0 sits immediately before the paired
      proc_getexecutablevnode_noblock and matches the blocking accessor.
  site 0x80c8148 -> _csblob_register_profile 0xb171430
      original 0xb13ce5c calls the register/trust/associate helpers; this
      native build has CODE_SIGNING_MONITOR disabled, so the native
      implementation is the correct no-op for this kernel.
  site 0x80c8160 -> _csfg_get_csblob 0xb0d57bc
      original 0xb0a3c60 is the fileglob+offset getter that tail-calls
      ubc_cs_blob_get(vnode, -1, -1, offset).  Native csfg_get_csblob has the
      same field checks and tail call.  AMFI's C++ wrapper method 0x9205d24
      calls this GOT slot during mpo_file_check_mmap; usblog42 reached it
      through the launchd.ios/dyld mmap path.

These are bring-up binary patches for the pinned preimage; they are static
mappings and have not been exercised on the device.  Other AMFI targets and
the rest of the unresolved kexts remain for review.
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

COLLECTION_BASE = 0xfffffff007004000
STUB_TARGET = 0xfffffff00ab6e9e0
IMPORTS = (
    (0xfffffff0080c8058, 0xfffffff00b15001c, '_check_trust_cache_runtime_for_uuid'),
    (0xfffffff0080c8328, 0xfffffff00ae0ade0, '_memchr'),
    (0xfffffff0080c80b8, 0xfffffff00b0d49e4, '_csblob_get_auxiliary_info'),
    (0xfffffff0080c8120, 0xfffffff00b0d49f0, '_csblob_get_trust_level'),
    (0xfffffff0080c80d0, 0xfffffff00b0d49fc, '_csblob_get_code_directory'),
    (0xfffffff0080c8140, 0xfffffff00b0d4a90, '_csblob_os_entitlements_set'),
    (0xfffffff0080c8130, 0xfffffff00b0d4b20, '_csblob_os_entitlements_copy'),
    (0xfffffff0080c8138, 0xfffffff00b0d4ba8, '_csblob_os_entitlements_get'),
    (0xfffffff0080c80e0, 0xfffffff00b171008, '_csblob_get_entitlements'),
    (0xfffffff0080c80d8, 0xfffffff00b17122c, '_csblob_get_der_entitlements'),
    (0xfffffff0080c81c8, 0xfffffff00b1514d0, '_enable_developer_mode'),
    (0xfffffff0080c81c0, 0xfffffff00b1514dc, '_disable_developer_mode'),
    (0xfffffff0080c8450, 0xfffffff00b150870, '_query_trust_cache_with_length'),
    (0xfffffff0080c8448, 0xfffffff00b150890,
     '_query_trust_cache_for_rem_with_length'),
    (0xfffffff0080c81a0, 0xfffffff00b0d4580, '_csvnode_invalidate_flags'),
    (0xfffffff0080c8148, 0xfffffff00b171430, '_csblob_register_profile'),
    (0xfffffff0080c83c8, 0xfffffff00b1126e8, '_proc_getcdhash_with_length'),
    (0xfffffff0080c83d0, 0xfffffff00b112b7c, '_proc_getexecutablevnode'),
    (0xfffffff0080c8160, 0xfffffff00b0d57bc, '_csfg_get_csblob'),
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
    g.add_argument('--apply', action='store_true', help='write all pending bindings')
    p.add_argument('--output', type=Path, help='output for --apply (default overwrite)')
    a = p.parse_args()
    data = bytearray(a.kernel.read_bytes())
    segs = segments(data)
    pending = 0
    for va, target, name in IMPORTS:
        off = offset_of(segs, va)
        word, = struct.unpack_from('<Q', data, off)
        cur = COLLECTION_BASE + (word & 0x3fffffff)
        new_off = (target - COLLECTION_BASE) & 0x3fffffff
        if new_off >= 1 << 30:
            raise SystemExit('%s target does not fit 30-bit chain offset' % name)
        new = (word & ~0x3fffffff) | new_off
        if cur == target:
            print('already  %#x -> %s %#x' % (va, name, target))
        elif cur == STUB_TARGET:
            print('pending  %#x -> %s %#x (was _unixnu_fileset_unmapped)'
                  % (va, name, target))
            pending += 1
            if a.apply:
                struct.pack_into('<Q', data, off, new)
        else:
            raise SystemExit('%#x current target %#x is neither stub nor %s %#x'
                             % (va, cur, name, target))
    if not a.apply:
        print('check only; no file written (%d pending)' % pending)
        return 0
    out = a.output or a.kernel
    out.write_bytes(data)
    print('wrote %s (%d bytes, %d imports bound), sha256 %s'
          % (out, len(data), pending, hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
