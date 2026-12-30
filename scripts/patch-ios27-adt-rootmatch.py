#!/usr/bin/env python3
"""Add /chosen/root-matching (IOMedia UUID match) to an Apple device tree.

IOKitBSDInit.cpp's IOFindBSDRoot checks /chosen/root-matching before falling
back to the Apple_HFS default.  The matching payload is the same XML dictionary
used by scripts/make-pong-adt-ios27.py --root-match-volume-uuid:

    <dict><key>IOProviderClass</key><string>IOMedia</string>
    <key>IOPropertyMatch</key><dict><key>UUID</key><string>UUID</string>
    </dict></dict>\0

The binary ADT format is the little-endian node/property encoding emitted by
scripts/make-pong-adt-ios27.py.  This tool parses the whole tree, adds or
replaces only the root-matching property on /chosen, and verifies that a
parse-and-reserialize cycle of the unmodified tree reproduces the input
byte-for-byte before writing anything.
"""
import argparse
import hashlib
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT_MATCHING = (
    '<dict><key>IOProviderClass</key><string>IOMedia</string>'
    '<key>IOPropertyMatch</key><dict><key>UUID</key><string>{uuid}</string>'
    '</dict></dict>'
)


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


def validate_root_matching(xml_bytes):
    if not xml_bytes.endswith(b'\0'):
        raise ValueError('root-matching is not NUL-terminated')
    try:
        root = ET.fromstring(xml_bytes[:-1])
    except ET.ParseError as exc:
        raise ValueError('root-matching XML is malformed') from exc
    values = list(root)
    if (root.tag != 'dict' or len(values) != 4 or
            values[0].text != 'IOProviderClass' or values[1].text != 'IOMedia' or
            values[2].text != 'IOPropertyMatch' or
            [v.tag for v in values] != ['key', 'string', 'key', 'dict']):
        raise ValueError('unexpected root-matching dictionary shape')
    match = list(values[3])
    if (len(match) != 2 or match[0].text != 'UUID' or
            [v.tag for v in match] != ['key', 'string']):
        raise ValueError('unexpected IOPropertyMatch shape')
    return match[1].text


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('adt', type=Path)
    ap.add_argument('--output', type=Path)
    ap.add_argument('--uuid', default='C3A4D926-411E-4365-9855-1B66A5CE0263')
    a = ap.parse_args()
    blob = a.adt.read_bytes()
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
    props, children = chosen
    xml = (ROOT_MATCHING.format(uuid=a.uuid.upper()) + '\0').encode('ascii')
    validate_root_matching(xml)
    out_props = [(k, v) for k, v in props if k.rstrip(b'\0') != b'root-matching']
    out_props.append((b'root-matching'.ljust(32, b'\0'), xml))
    chosen = (out_props, children)
    # Rebuild the tree with the replaced /chosen node.
    def replace(node, path=()):
        p, kids = node
        names = {k.rstrip(b'\0'): v for k, v in p}
        name = names.get(b'name', b'\0')[:-1].decode('ascii')
        here = path + (name,)
        if here == ('device-tree', 'chosen'):
            return chosen
        return (p, [replace(c, here) for c in kids])
    new_tree = replace(tree)
    new_blob = serialize_node(new_tree)
    # Parse the result and validate the property through the contract shape.
    check, end2 = parse_node(new_blob, 0)
    if end2 != len(new_blob):
        raise SystemExit('new ADT has trailing bytes')
    found = None
    for path, node in walk(check):
        if path == ('device-tree', 'chosen'):
            for k, v in node[0]:
                if k.rstrip(b'\0') == b'root-matching':
                    found = v
                    break
    if found is None or found != xml:
        raise SystemExit('new root-matching property not found/valid')
    if validate_root_matching(found) != a.uuid.upper():
        raise SystemExit('new root-matching UUID mismatch')
    out = a.output or a.adt
    out.write_bytes(new_blob)
    print('ADT %s -> %s: %d bytes, root-matching UUID %s, sha256 %s'
          % (a.adt, out, len(new_blob), a.uuid.upper(), hashlib.sha256(new_blob).hexdigest()))


if __name__ == '__main__':
    sys.exit(main())
