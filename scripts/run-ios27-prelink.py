#!/usr/bin/env python3
"""Run the pinned XnuPrelink fileset emitter without asking unixnu to reset it.

The framework's full `unixnu prelink` path calls feeds.update_submodules()
first. XnuPrelink lives in a framework submodule, so a local guard patch there
makes that checkout fail (and a clean checkout would discard it). This runner
reproduces the same argument construction from board.toml but executes a
standalone, pinned XnuPrelink checkout whose section guard is already applied.
"""
import argparse
import json
import subprocess
import sys
import tomllib
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--kernelcache', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--log', type=Path, required=True)
    parser.add_argument('--tool', type=Path, required=True)
    parser.add_argument('--kernel', type=Path)
    args = parser.parse_args()

    board = tomllib.loads((args.device / 'board.toml').read_text(encoding='utf-8'))
    spec = board['kernel']['prelink']
    tree = args.tree.resolve()
    kernel = (args.kernel or (tree / spec['kernel'])).resolve()
    cache = args.kernelcache.resolve()
    tool = args.tool.resolve()
    for path, what in ((kernel, 'native kernel'), (cache, 'decompressed kernelcache'), (tool, 'XnuPrelink')):
        if not path.is_file():
            raise SystemExit(f'prelink input missing: {what}: {path}')
    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / 'kernel.macho'
    report = output.with_suffix('.json')
    for stale in (output, report):
        stale.unlink(missing_ok=True)

    command = [sys.executable, str(tool), '--kernel', str(kernel), '--prelinked', str(cache),
               f'--slide={spec["slide"]}', '--output', str(output)]
    for root in spec.get('roots', []):
        command += ['--root', root]
    if spec.get('early_security_init'):
        command += ['--early-security-init', spec['early_security_init']]
    command += [str(value) for value in spec.get('extra_args', [])]
    with args.log.open('w', encoding='utf-8') as log:
        log.write('cwd: %s\n' % tree)
        log.write('command: %s\n' % ' '.join(command))
        log.flush()
        result = subprocess.run(command, cwd=tree, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise SystemExit(f'XnuPrelink failed ({result.returncode}); see {args.log}')
    for path in (output, report):
        if not path.is_file() or not path.stat().st_size:
            raise SystemExit(f'XnuPrelink did not produce {path}')
    data = json.loads(report.read_text(encoding='utf-8'))
    summary = {key: data.get(key) for key in ('mapping_complete', 'loadable', 'unresolved', 'components')}
    print('prelink:', output)
    print('prelink report keys:', ', '.join(sorted(data)[:20]))
    print('summary:', json.dumps(summary, default=str)[:2000])


if __name__ == '__main__':
    main()
