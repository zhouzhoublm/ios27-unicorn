#!/usr/bin/env python3
"""Skip AMFI's missing-PMGR fallback instead of panicking on a non-Apple board.

iOS 27 AMFI (24A446) reads /chosen and completes its security boot mode in
ConfigurationSettings.cpp.  Before that it tries to latch BPR through
/arm-io/soc-misc / AppleSoCMisc, and when that lookup misses it falls back to
IOService::serviceMatching("ApplePMGRNub") + waitForMatchingService(..., 30s).
On a device tree without Apple PMGR/SocMisc hardware both lookups fail and
24A446 AMFI panics:

    panic(cpu 0 caller ...): "AMFI: No PMGR?" @ConfigurationSettings.cpp:392

The panic is reached from the cbz after the /arm-io/soc-misc lookup: the
lookup returns NULL and the branch at __TEXT_EXEC+0x... goes to the 30-second
ApplePMGRNub fallback, whose failed safeMetaCast then calls the panic wrapper.
Redirecting that cbz to the normal continuation (the same target the AVP skip
path uses at the instruction after the latch) skips both the 30s wait and the
panic while preserving the rest of AMFI's security boot-mode initialization.
"""

import argparse
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

KITS = ('XnuPrelink', 'NativePrelink')


def _kit():
    root = Path(__file__).resolve().parents[1] / 'kits'
    tried = []
    for name in KITS:
        candidate = root / name
        tried.append(str(candidate))
        if (candidate / 'native_prelink.py').is_file():
            return candidate
    raise SystemExit('native_prelink.py is not in any known kit; tried: ' + ', '.join(tried))


sys.path.insert(0, str(_kit()))
import native_prelink as np

KEXT = 'com.apple.driver.AppleMobileFileIntegrity'

# 0x9209674: bl  0x922c278        ; lookup /arm-io/soc-misc
# 0x9209678: cbz x0, 0x920978c    ; missing -> ApplePMGRNub 30s fallback
# 0x920967c: mov x19, x0
# 0x9209680: adrp x0, ...         ; "AppleSoCMisc"
ORIGINAL_SIGNATURE = bytes.fromhex('018b0094a00800b4f30300aa4022ffb0')
# cbz x0, 0x9209824: the continuation after the BPR latch (the AVP skip target).
PATCHED_SIGNATURE = bytes.fromhex('018b0094600d00b4f30300aa4022ffb0')
SITE_DELTA = 4
PATCHED_WORD = bytes.fromhex('600d00b4')
ARM64_SUBTYPES = (0x0, 0x1, 0x2, 0x80000002, 0xc0000002)


def macho(data, at=0):
    if at < 0 or at + 32 > len(data):
        raise ValueError('Mach-O header outside image')
    magic, cpu, subtype, kind, count, size = struct.unpack_from('<6I', data, at)
    if magic != 0xfeedfacf or cpu != 0x100000c or subtype not in ARM64_SUBTYPES:
        raise ValueError(f'not a 64-bit ARM Mach-O: {magic:#x}/{cpu:#x}/{subtype:#x}')
    end = at + 32 + size
    if end > len(data):
        raise ValueError('load commands outside image')
    offset = at + 32
    segments = []
    for _ in range(count):
        command, length = struct.unpack_from('<II', data, offset)
        if length < 8 or length % 8 or offset + length > end:
            raise ValueError('invalid load command extent')
        if command == 0x19:
            name, va, vsize, fileoff, filesize = struct.unpack_from('<16s4Q', data, offset + 8)
            if filesize > vsize:
                raise ValueError('segment filesize exceeds its size')
            segments.append({'name': name.rstrip(b'\0').decode(), 'va': va, 'size': vsize,
                             'fileoff': fileoff, 'filesize': filesize})
        offset += length
    if offset != end:
        raise ValueError('load command size mismatch')
    return {'kind': kind, 'subtype': subtype, 'segments': segments}


def _scalar(node):
    return node.text or '' if node.tag in ('integer', 'string') else None


def _dict(node):
    out = {}
    children = list(node)
    for i in range(0, len(children) - 1, 2):
        key, value = children[i], children[i + 1]
        if value.tag == 'dict':
            out[key.text] = _dict(value)
        elif value.tag == 'array':
            out[key.text] = [_dict(v) if v.tag == 'dict' else _scalar(v) for v in value]
        else:
            out[key.text] = _scalar(value)
    return out


def prelink_entries(data, parent):
    info = next((s for s in parent['segments'] if s['name'] == '__PRELINK_INFO'), None)
    if info is None or not info['filesize']:
        raise SystemExit('this kernel has no __PRELINK_INFO payload')
    at = np.backed_offset(parent['segments'], info['va'], info['filesize'], len(data))
    blob = bytes(data[at:at + info['filesize']]).split(b'\0', 1)[0]
    root = ET.fromstring(blob)
    if root.tag == 'plist':
        root = root[0]
    return {e['CFBundleIdentifier']: e for e in _dict(root)['_PrelinkInfoDictionary']}


def locate(data):
    parent = macho(data)
    entries = prelink_entries(data, parent)
    entry = entries.get(KEXT)
    if entry is None:
        raise SystemExit(f'{KEXT} is not in this kernel: none by that name')
    raw = entry['_PrelinkExecutableLoadAddr']
    load = (int(raw, 0) if isinstance(raw, str) else int(raw)) & 0xFFFFFFFFFFFFFFFF
    header = np.backed_offset(parent['segments'], load, 32, len(data))
    kext = macho(data, header)
    text = next((s for s in kext['segments'] if s['name'] == '__TEXT_EXEC'), None)
    if text is None or not text['filesize']:
        raise SystemExit(f'{KEXT} has no __TEXT_EXEC segment')
    tried, seen = [], []
    for start in (text['fileoff'], header + text['fileoff']):
        if start in tried or start + text['filesize'] > len(data):
            continue
        tried.append(start)
        code = bytes(data[start:start + text['filesize']])
        sites = range(0, len(code) - len(ORIGINAL_SIGNATURE) + 1, 4)
        original = [i for i in sites if code[i:i + len(ORIGINAL_SIGNATURE)] == ORIGINAL_SIGNATURE]
        patched = [i for i in sites if code[i:i + len(PATCHED_SIGNATURE)] == PATCHED_SIGNATURE]
        if len(original) == 1 and not patched:
            return start + original[0] + SITE_DELTA, load, original[0] + SITE_DELTA, start, False
        if len(patched) == 1 and not original:
            return start + patched[0] + SITE_DELTA, load, patched[0] + SITE_DELTA, start, True
        if original or patched:
            seen.append(f'{start:#x}(original={len(original)}, patched={len(patched)})')
    raise SystemExit(
        f'{KEXT} __TEXT_EXEC holds no unique AMFI PMGR-fallback site '
        f'(original {ORIGINAL_SIGNATURE.hex()} / patched {PATCHED_SIGNATURE.hex()}). '
        f'Tried: {[hex(s) for s in tried] or "none in range"}; '
        f'non-unique windows: {", ".join(seen) or "no window held it at all"}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--check', action='store_true')
    group.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    data = bytearray(args.kernel.read_bytes())
    offset, load, rva, at, patched = locate(data)
    found = bytes(data[offset:offset + 4])
    print(f'kext load {load:#x}  __TEXT_EXEC file {at:#x}  rva {rva:#x}  '
          f'file offset {offset:#x}  cbz bytes {found.hex()}')
    if patched:
        if found != PATCHED_WORD:
            raise SystemExit(f'patched site has unexpected bytes: {found.hex()}')
        print('already patched')
        return 0
    if found != ORIGINAL_SIGNATURE[SITE_DELTA:SITE_DELTA + 4]:
        raise SystemExit(f'unexpected bytes at the patch site: {found.hex()}')
    if args.apply:
        data[offset:offset + 4] = PATCHED_WORD
        args.kernel.write_bytes(data)
        print('patched: cbz x0 -> AMFI security-boot continuation (skip PMGR fallback)')
    else:
        print('original bytes match; --apply would write ' + PATCHED_WORD.hex())
    return 0


if __name__ == '__main__':
    sys.exit(main())
