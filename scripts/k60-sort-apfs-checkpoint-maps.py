#!/usr/bin/env python3
"""Sort APFS checkpoint-map entries by physical block address.

The 256 MiB OwnerData seed used for 12S Pro is populated through the Linux
linux-apfs-rw driver.  That driver preserves the checkpoint-map order produced
by mkapfs: for a 4-entry map it writes [reaper, spaceman, freequeue, freequeue]
with paddr values [start, start+3, start+1, start+2].  Apple's APFS
nx_checkpoint_load_data expects entry i at data-area address start+i and
rejects the volume with "unexpected checkpoint map entry address" otherwise.

This post-processing step sorts each 40-byte mapping by cpm_paddr within every
valid checkpoint-map (CPM) block in the checkpoint descriptor area and fixes
the CPM object's Fletcher-64 checksum.  It does not change any mapped object,
B-tree node, file content, or container-superblock field.  Run it on a raw
APFS container written by mkapfs/linux-apfs-rw before packing it as a DBRDISK1
seed.  Verify the result with apfsck and an APFS reader before using it.
"""
import argparse
import shutil
import struct
from pathlib import Path

TYPE_MASK = 0x0000FFFF
TYPE_CHECKPOINT_MAP = 0x0C
OBJ_HEADER_BYTES = 32
CPM_HEADER_BYTES = 40
CPM_ENTRY_BYTES = 40


def fletcher64(data):
    """APFS Fletcher-64 over a block starting at the object-header cksum field."""
    if len(data) % 4:
        raise ValueError("Fletcher-64 input length must be a multiple of 4")
    mod = 0xFFFFFFFF
    words = struct.unpack("<%dI" % (len(data) // 4), data)
    sum1 = sum2 = 0
    for word in words:
        sum1 += word
        sum2 += sum1
    sum1 %= mod
    sum2 %= mod
    c1 = mod - ((sum1 + sum2) % mod)
    c2 = mod - ((sum1 + c1) % mod)
    return (c2 << 32) | c1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path, help="raw APFS container image")
    parser.add_argument("output", type=Path, help="patched raw image (must differ from source)")
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        parser.error("refusing to patch in place")
    shutil.copyfile(args.source, args.output)
    with args.output.open("r+b") as image:
        image.seek(0)
        head = image.read(65536)
        if head[32:36] != b"NXSB":
            parser.error("no NXSB object at block 0")
        block_size = struct.unpack_from("<I", head, 36)[0]
        if not (4096 <= block_size <= 65536) or block_size & (block_size - 1):
            parser.error("unsupported APFS block size %d" % block_size)
        image.seek(0)
        block0 = image.read(block_size)
        desc_base = struct.unpack_from("<q", block0, 112)[0]
        desc_blocks = struct.unpack_from("<I", block0, 104)[0]
        if not (0 <= desc_base and desc_blocks and desc_base + desc_blocks <= args.source.stat().st_size // block_size):
            parser.error("invalid checkpoint descriptor range")
        print("block_size=%d descriptor_area=blocks[%d..%d)" % (block_size, desc_base, desc_base + desc_blocks))
        patched = 0
        for index in range(desc_blocks):
            offset = (desc_base + index) * block_size
            image.seek(offset)
            block = image.read(block_size)
            if len(block) != block_size:
                continue
            expected_cksum = int.from_bytes(block[:8], "little")
            if fletcher64(block[8:]) != expected_cksum:
                continue
            otype = struct.unpack_from("<I", block, 24)[0]
            if otype & TYPE_MASK != TYPE_CHECKPOINT_MAP:
                continue
            count = struct.unpack_from("<I", block, 36)[0]
            if CPM_HEADER_BYTES + count * CPM_ENTRY_BYTES > block_size:
                parser.error("block %d: bad CPM entry count %d" % (desc_base + index, count))
            entries = [block[CPM_HEADER_BYTES + CPM_ENTRY_BYTES * i:
                             CPM_HEADER_BYTES + CPM_ENTRY_BYTES * (i + 1)] for i in range(count)]
            before = [struct.unpack_from("<Q", entry, 32)[0] for entry in entries]
            ordered = sorted(entries, key=lambda entry: struct.unpack_from("<Q", entry, 32)[0])
            after = [struct.unpack_from("<Q", entry, 32)[0] for entry in ordered]
            if after != before:
                new_block = bytearray(block)
                new_block[0:8] = b"\0" * 8
                for i, entry in enumerate(ordered):
                    start = CPM_HEADER_BYTES + CPM_ENTRY_BYTES * i
                    new_block[start:start + CPM_ENTRY_BYTES] = entry
                struct.pack_into("<Q", new_block, 0, fletcher64(bytes(new_block[8:])))
                if fletcher64(bytes(new_block[8:])) != struct.unpack_from("<Q", new_block, 0)[0]:
                    parser.error("block %d: checksum did not verify" % (desc_base + index))
                image.seek(offset)
                image.write(new_block)
                patched += 1
                print("CPM block %d: paddr %s -> %s" % (desc_base + index,
                      [hex(x) for x in before], [hex(x) for x in after]))
            else:
                print("CPM block %d: already sorted %s" % (desc_base + index, [hex(x) for x in before]))
        print("patched %d CPM block(s)" % patched)


if __name__ == "__main__":
    main()
