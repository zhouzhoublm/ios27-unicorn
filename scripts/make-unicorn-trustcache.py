#!/usr/bin/env python3
"""Build the UniXNU trust-cache bundle from the iPhone17,1 24A446 components.

The two IPSW components (StaticTrustCache and Cryptex1,SystemTrustCache) are
AppleImage4 IM4P DER files.  Their fourth TLV field is the original version-2
trust-cache module.  UniXNU's DarwinBoot bundle is:

    U32 module_count, U32 offsets[module_count], modules...

with each module being U32 version=2, 16-byte UUID, U32 entry_count and
entry_count * 24-byte entries (20-byte CDHash, type byte, 3 padding bytes).
The module bytes are copied unchanged; only the outer DER is removed.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path


def der(data, at):
    if at + 2 > len(data):
        raise ValueError('truncated DER')
    tag, size = data[at:at + 2]
    at += 2
    if size & 128:
        count = size & 127
        if not 0 < count <= 4 or at + count > len(data):
            raise ValueError('invalid DER length')
        size = int.from_bytes(data[at:at + count], 'big')
        at += count
    if at + size > len(data):
        raise ValueError('DER exceeds input')
    return tag, data[at:at + size], at + size


def validate_module(module, label):
    if len(module) < 24:
        raise ValueError(f'{label}: module shorter than its 24-byte header')
    version, entries = struct.unpack_from('<I', module, 0)[0], struct.unpack_from('<I', module, 20)[0]
    if version != 2:
        raise ValueError(f'{label}: module version is {version}, expected 2')
    if len(module) != 24 + entries * 24:
        raise ValueError(f'{label}: module length {len(module)} != 24 + {entries} * 24')
    previous = None
    for index in range(entries):
        entry = module[24 + index * 24:24 + (index + 1) * 24]
        if entry[20] < 1 or entry[20] > 4:
            raise ValueError(f'{label}: entry {index} has invalid type {entry[20]}')
        if previous is not None and previous >= entry[:20]:
            raise ValueError(f'{label}: entries are not strictly sorted at {index}')
        previous = entry[:20]
    return entries


def decode_component(path, expected_label):
    raw = path.read_bytes()
    tag, sequence, end = der(raw, 0)
    fields = []
    cursor = 0
    while cursor < len(sequence):
        kind, payload, cursor = der(sequence, cursor)
        fields.append((kind, payload))
    if tag != 0x30 or end != len(raw) or [kind for kind, _ in fields] != [0x16, 0x16, 0x16, 0x04] \
            or fields[0][1] != b'IM4P':
        raise ValueError(f'{path}: not the original trust-cache IM4P')
    label = fields[1][1].decode('ascii')
    if label != expected_label:
        raise ValueError(f'{path}: label {label!r}, expected {expected_label!r}')
    module = fields[3][1]
    entries = validate_module(module, f'{path.name}/{label}')
    return module, {'label': label, 'entries': entries, 'module_sha256': hashlib.sha256(module).hexdigest()}


def validate_bundle(bundle):
    """Mirror DarwinBoot.ValidTrustCaches so a bad bundle never reaches payload."""
    if len(bundle) < 8:
        raise ValueError('bundle shorter than 8 bytes')
    count = struct.unpack_from('<I', bundle, 0)[0]
    if count == 0 or count > 128 or count > (len(bundle) - 4) // 4:
        raise ValueError(f'bundle module count {count} is invalid')
    for index in range(count):
        start = struct.unpack_from('<I', bundle, 4 + index * 4)[0]
        end = struct.unpack_from('<I', bundle, 8 + index * 4)[0] if index + 1 < count else len(bundle)
        if start < 4 + count * 4 or start & 3 or end > len(bundle) or end < start or end - start < 24:
            raise ValueError(f'bundle module {index} has invalid bounds {start}..{end}')
        if struct.unpack_from('<I', bundle, start)[0] != 2:
            raise ValueError(f'bundle module {index} is not version 2')
        entries = struct.unpack_from('<I', bundle, start + 20)[0]
        if entries > (end - start - 24) // 24 or end - start != 24 + entries * 24:
            raise ValueError(f'bundle module {index} entry count {entries} does not match its span')
        previous = None
        for entry in range(entries):
            digest = bundle[start + 24 + entry * 24:start + 24 + (entry + 1) * 24][:20]
            kind = bundle[start + 24 + entry * 24 + 20]
            if kind < 1 or kind > 4:
                raise ValueError(f'bundle module {index} entry {entry} has invalid type {kind}')
            if previous is not None and previous >= digest:
                raise ValueError(f'bundle module {index} entries are not strictly sorted at {entry}')
            previous = digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--static', type=Path, required=True, help='StaticTrustCache IM4P DER')
    parser.add_argument('--system', type=Path, required=True, help='Cryptex1,SystemTrustCache IM4P DER')
    parser.add_argument('--output', type=Path, required=True, help='output bundle path')
    parser.add_argument('--report', type=Path, help='optional JSON report path')
    args = parser.parse_args()

    static, static_info = decode_component(args.static, 'trst')
    system, system_info = decode_component(args.system, 'trcs')
    count = 2
    header = struct.pack('<I', count) + struct.pack('<I', 12) + struct.pack('<I', 12 + len(static))
    bundle = header + static + system
    validate_bundle(bundle)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(bundle)
    digest = hashlib.sha256(bundle).hexdigest()
    report = {
        'product': 'iPhone17,1', 'build': '24A446', 'static': static_info, 'system': system_info,
        'module_count': count, 'bundle_bytes': len(bundle), 'bundle_sha256': digest,
        'static_source_sha256': hashlib.sha256(args.static.read_bytes()).hexdigest(),
        'system_source_sha256': hashlib.sha256(args.system.read_bytes()).hexdigest(),
        'modules_modified': False,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
