#!/usr/bin/env python3
"""Add the DarwinBoot/Pong RAM contract properties to an Apple ADT.

An Apple restore ADT lacks the two /chosen properties that let the Pong UEFI
DARWINBOOT driver hand additional DRAM banks to XNU:

  darwinboot-memory-ranges  64-entry wire buffer; the boot driver fills it
                            from the UEFI memory map after claiming RAM.
  pong-allocatable-ram      candidate DRAM ranges from the SM8475 memory map.

The input tree is preserved byte-for-byte; only those two properties on
/chosen are added or replaced.  This is deliberately a separate tool from
scripts/make-pong-adt-ios27.py because the iPhone17,1 restore ADT carries
security/identity properties that the minimal generator does not emit.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MEMORY = ROOT / 'configs/pong-memory-sm8475.json'
PONG_RAM_MAX = 64
WIRE_SIZE = 32 + PONG_RAM_MAX * 16


def parse_node(blob, at, depth=0):
    if depth > 32 or at + 8 > len(blob):
        raise ValueError('invalid ADT node extent/depth')
    count, children = struct.unpack_from('<II', blob, at)
    at += 8
    if count > 4096 or children > 4096:
        raise ValueError('invalid ADT node counts')
    props = []
    for _ in range(count):
        if at + 36 > len(blob):
            raise ValueError('truncated ADT property')
        key, size = struct.unpack_from('<32sI', blob, at)
        at += 36
        if not key.rstrip(b'\0') or size > len(blob) - at:
            raise ValueError('invalid ADT property')
        data = blob[at:at + size]
        at += (size + 3) & ~3
        props.append((key, data))
    kids = []
    for _ in range(children):
        child, at = parse_node(blob, at, depth + 1)
        kids.append(child)
    return (props, kids), at


def serialize_node(node):
    props, children = node
    out = bytearray(struct.pack('<II', len(props), len(children)))
    for key, data in props:
        if len(key) != 32 or len(data) > 0xffffffff:
            raise ValueError('invalid ADT property key/size')
        out += struct.pack('<32sI', key, len(data))
        out += data
        out += bytes(-len(data) % 4)
    for child in children:
        out += serialize_node(child)
    return bytes(out)


def walk(node, path=()):
    props, children = node
    names = {k.rstrip(b'\0'): v for k, v in props}
    name = names.get(b'name', b'')
    if not name.endswith(b'\0'):
        raise ValueError('node without terminated name')
    here = path + (name[:-1].decode('ascii'),)
    yield here, node
    for child in children:
        yield from walk(child, here)


def load_allocatable(path):
    document = json.loads(path.read_text(encoding='utf-8'))
    physical = int(document['physical_bytes'])
    banks = [(int(item['base'], 0), int(item['size'], 0))
             for item in document['allocatable']]
    if not banks or len(banks) > PONG_RAM_MAX:
        raise ValueError('allocatable bank count must be 1..%d' % PONG_RAM_MAX)
    total = 0
    for index, (base, size) in enumerate(banks):
        if not base or not size or ((base | size) & 0xfff):
            raise ValueError('bank %d is not nonzero/page-aligned' % index)
        if base > (1 << 64) - size:
            raise ValueError('bank %d overflows 64-bit address space' % index)
        for other_base, other_size in banks[:index]:
            if base < other_base + other_size and other_base < base + size:
                raise ValueError('bank %d overlaps an earlier bank' % index)
        total += size
    if total > physical:
        raise ValueError('allocatable banks exceed physical DRAM size')
    return banks, total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('adt', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--memory-config', type=Path, default=DEFAULT_MEMORY)
    args = parser.parse_args()

    blob = args.adt.read_bytes()
    tree, end = parse_node(blob, 0)
    if end != len(blob):
        raise SystemExit('trailing ADT bytes: parsed %#x of %#x' % (end, len(blob)))
    if serialize_node(tree) != blob:
        raise SystemExit('ADT round-trip is not byte-identical; refusing to rewrite')

    chosen = None
    for path, node in walk(tree):
        if path == ('device-tree', 'chosen'):
            chosen = node
            break
    if chosen is None:
        raise SystemExit('/chosen node not found')

    banks, total = load_allocatable(args.memory_config)
    allocatable = b''.join(struct.pack('<QQ', base, size) for base, size in banks)
    wire = bytes(WIRE_SIZE)  # the boot driver fills this after claiming RAM
    additions = {
        b'darwinboot-memory-ranges': wire,
        b'pong-allocatable-ram': allocatable,
    }
    props, children = chosen
    out_props = [(key, value) for key, value in props
                 if key.rstrip(b'\0') not in additions]
    out_props.extend((key.ljust(32, b'\0'), value)
                     for key, value in additions.items())
    new_chosen = (out_props, children)

    def replace(node, path=()):
        node_props, node_children = node
        names = {k.rstrip(b'\0'): v for k, v in node_props}
        name = names.get(b'name', b'\0')[:-1].decode('ascii')
        here = path + (name,)
        if here == ('device-tree', 'chosen'):
            return new_chosen
        return node_props, [replace(child, here) for child in node_children]

    new_blob = serialize_node(replace(tree))
    check, end2 = parse_node(new_blob, 0)
    if end2 != len(new_blob):
        raise SystemExit('new ADT has trailing bytes')
    found = None
    for path, node in walk(check):
        if path == ('device-tree', 'chosen'):
            found = {k.rstrip(b'\0'): v for k, v in node[0]}
            break
    if found is None:
        raise SystemExit('new /chosen node not found')
    if found.get(b'darwinboot-memory-ranges') != wire:
        raise SystemExit('new darwinboot-memory-ranges property is wrong')
    if found.get(b'pong-allocatable-ram') != allocatable:
        raise SystemExit('new pong-allocatable-ram property is wrong')

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(new_blob)
    print('ADT %s -> %s: %d bytes, %d allocatable banks, %d MiB, sha256 %s'
          % (args.adt, args.output, len(new_blob), len(banks), total >> 20,
             hashlib.sha256(new_blob).hexdigest()))


if __name__ == '__main__':
    main()
