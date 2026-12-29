"""离线验证 unicorn iOS 27 配置、补丁清单、固件和本地 XNU 指纹。

仅使用 Python 3.11+ 标准库。默认不联网，也不修改设备或源码树。
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'os-profiles/ios-27.0.1-24A446/profile.toml'


def require(ok, message):
    if not ok:
        raise SystemExit('检查失败：' + message)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_toml(path):
    return tomllib.loads(path.read_text(encoding='utf-8'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ipsw', action='store_true', help='校验本地 iOS 27 固件')
    parser.add_argument('--root', type=Path, default=ROOT, help='包含 inputs 的目录')
    parser.add_argument('--xnu', type=Path, help='对比 lc13 实际源码（不是 out-linux 副本）')
    args = parser.parse_args()

    data = json.loads((ROOT / 'manifests/resources.json').read_text(encoding='utf-8'))
    feeds = read_toml(ROOT / 'feeds.toml')['source']
    profile = read_toml(PROFILE)
    board = read_toml(ROOT / 'board.toml')

    require(profile['os']['name'] == 'ios-27.0.1-24A446', 'OS profile 不是 iOS 27.0.1 / 24A446')
    require(board['board']['os_profile'] == profile['os']['name'], 'board.toml 基线不是 iOS 27')
    require(board['board']['name'] == 'unicorn' and board['board']['soc_source'] == 'sm8475',
            'board 身份/SoC 不匹配')
    require(all(re.fullmatch('[a-f0-9]{40}', s['commit']) for s in feeds), '依赖版本无效')
    require(feeds[0]['name'] == 'xnu' and feeds[0]['commit'] == profile['os']['xnu_revision'],
            'XNU 版本不一致')
    require(feeds[0]['darwin'] == profile['os']['darwin'], 'Darwin 版本不一致')
    require([f['id'] for f in data['firmware']] == ['24A446'], '固件清单不完整')

    for firmware in data['firmware']:
        rel = Path(firmware['path'])
        require(rel.parent == Path('inputs') and firmware['url'].startswith('https://updates.cdn-apple.com/')
                and firmware['url'].endswith('/' + rel.name) and firmware['id'] in rel.name
                and re.fullmatch('[a-f0-9]{64}', firmware['sha256']) and firmware['bytes'] > 0,
                firmware['id'])
        require(all(firmware[k] == profile['ipsw'][k] for k in ('sha256', 'url')),
                '配置与固件清单不一致')
        require(firmware['url'] == profile['ipsw']['url'], '固件 URL 不一致')
        for key in ('product', 'version', 'build'):
            require(board['ipsw'][key] == profile['ipsw'][key], f'board.ipsw.{key} 与 profile 不一致')
        require(int(board['ipsw']['chip_id']) == int(profile['ipsw']['chip_id']), 'chip_id 不一致')
        require(int(board['ipsw']['board_id']) == int(profile['ipsw']['board_id']), 'board_id 不一致')
        if args.ipsw:
            file = args.root / rel
            require(file.is_file(), f'缺少 {file}')
            require(file.stat().st_size == firmware['bytes'], f'{file} 长度不符')
            require(sha(file) == firmware['sha256'], f'{file} SHA-256 不符，请核对来源')
            print(firmware['id'], '固件校验通过')

    # Kernel configuration and the single XNU series.
    kernel = board['kernel']
    require(kernel['defconfig'] == 'unicorn_ios27_defconfig', 'board kernel defconfig 不是 iOS 27')
    require((ROOT / 'configs' / kernel['defconfig']).is_file(), '缺少本地 iOS 27 defconfig')
    require((ROOT / 'configs/unicorn_ios27_ci_defconfig').is_file(), '缺少 CI defconfig')
    cmdline = ' '.join(board.get('payload', {}).get('kernel_args', []))
    require(cmdline and len(cmdline.encode('ascii')) < 1024,
            'payload.kernel_args 超过 DarwinBoot 的 1023 字节限制')
    require((ROOT / 'porting.toml').is_file(), '缺少 porting.toml')
    read_toml(ROOT / 'porting.toml')
    for fragment in kernel['config_fragments']:
        prefix, _, relative = fragment.partition(':')
        if prefix == 'arch':
            continue  # lives in the pinned UniXNU checkout, not in this repository
        base = {'soc': ROOT / 'migration/format2/soc-seed', 'os': PROFILE.parent}[prefix]
        require((base / relative).is_file(), f'缺少配置片段：{fragment}')
    for series_ref in kernel['patch_series']:
        prefix, _, relative = series_ref.partition(':')
        require(prefix == 'device', f'设备补丁系列不应指向 {series_ref}')
        series = ROOT / relative
        require(series.is_file(), f'缺少补丁系列：{series}')
        for number, line in enumerate(series.read_text(encoding='utf-8').splitlines(), 1):
            entry = line.strip()
            if not entry or entry.startswith('#'):
                continue
            require((series.parent / entry).is_file(), f'{series}:{number}: 补丁不存在')
    require((ROOT / 'patches/lc13-hostname-trace.patch').is_file(), '缺少 lc13 诊断补丁')

    # Frozen lc13 worktree manifest: it names the unpublished local changes by digest only.
    snapshot = json.loads((ROOT / 'manifests/lc13.json').read_text(encoding='utf-8'))
    require(snapshot['base'] == profile['os']['xnu_revision'], 'lc13 清单的 XNU 基线不一致')
    require(len(snapshot['files']) > 0 and all(re.fullmatch('[a-f0-9]{64}', digest)
                                               for digest in snapshot['files'].values()),
            'lc13 清单摘要无效')

    # The board and seed carry the same SM8475 DTSI so dtc finds it from either include root.
    dtsi = ROOT / 'dts/sm8475.dtsi'
    require(dtsi.is_file() and (ROOT / 'migration/format2/soc-seed/dts/sm8475.dtsi').read_bytes()
            == dtsi.read_bytes(), 'dts/sm8475.dtsi 与 SoC seed 不一致')
    require('sm8475.dtsi' in (ROOT / 'dts/unicorn.dts').read_text(encoding='utf-8'),
            'unicorn.dts 未引用 sm8475.dtsi')

    if args.xnu:
        def git(*argv):
            return subprocess.check_output(['git', '-C', str(args.xnu), *argv], text=True).strip()
        require(git('rev-parse', 'HEAD') == snapshot['base'], 'XNU 提交不匹配')
        paths = set(git('diff', '--name-only', 'HEAD').splitlines())
        paths.update(git('ls-files', '--others', '--exclude-standard').splitlines())
        paths.discard('type')
        failed = sorted(paths ^ snapshot['files'].keys())
        for name, digest in snapshot['files'].items():
            file = args.xnu / name
            if not file.is_file() or sha(file) != digest:
                failed.append(name)
        require(not failed, '与 lc13 不同：\n' + '\n'.join(sorted(set(failed))))
        print('lc13 变更文件校验通过')

    print('iOS 27 配置、补丁系列、固件清单与 lc13 指纹检查通过（未执行编译或上机）')


if __name__ == '__main__':
    main()
