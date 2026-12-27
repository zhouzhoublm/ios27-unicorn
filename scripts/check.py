"""离线验证依赖、固件和实际源码树。仅使用 Python 3.11+ 标准库。"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise SystemExit('检查失败：' + message)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ipsw', action='store_true', help='校验本地 iOS 27 固件')
    p.add_argument('--root', type=Path, default=ROOT, help='包含 inputs 的目录')
    p.add_argument('--xnu', type=Path, help='对比 lc13 实际源码（不是 out-linux 副本）')
    a = p.parse_args()
    data = json.loads((ROOT / 'manifests/resources.json').read_text())
    feeds = tomllib.loads((ROOT / 'configs/feeds.toml').read_text())['source']
    profile = tomllib.loads((ROOT / 'configs/profile.toml').read_text())
    require(all(re.fullmatch('[a-f0-9]{40}', s['commit']) for s in feeds), '依赖版本无效')
    require(feeds[0]['name'] == 'xnu' and feeds[0]['commit'] == profile['os']['xnu_revision'], 'XNU 版本不一致')
    require([f['id'] for f in data['firmware']] == ['24A446'], '固件清单不完整')
    for f in data['firmware']:
        rel = Path(f['path'])
        require(rel.parent == Path('inputs') and f['url'].startswith('https://updates.cdn-apple.com/')
                and f['url'].endswith('/' + rel.name) and f['id'] in rel.name
                and re.fullmatch('[a-f0-9]{64}', f['sha256']) and f['bytes'] > 0, f['id'])
        require(all(f[k] == profile['ipsw'][k] for k in ('sha256', 'url')), '配置与固件清单不一致')
        if a.ipsw:
            file = a.root / rel
            require(file.is_file(), f'缺少 {file}')
            require(file.stat().st_size == f['bytes'], f'{file} 长度不符')
            require(sha(file) == f['sha256'], f'{file} SHA-256 不符，请核对来源')
            print(f['id'], '固件校验通过')
    if a.xnu:
        snapshot = json.loads((ROOT / 'manifests/lc13.json').read_text())
        def git(*args):
            return subprocess.check_output(['git', '-C', str(a.xnu), *args], text=True).strip()
        require(git('rev-parse', 'HEAD') == snapshot['base'], 'XNU 提交不匹配')
        paths = set(git('diff', '--name-only', 'HEAD').splitlines())
        paths.update(git('ls-files', '--others', '--exclude-standard').splitlines())
        paths.discard('type')
        failed = sorted(paths ^ snapshot['files'].keys())
        for name, digest in snapshot['files'].items():
            file = a.xnu / name
            if not file.is_file() or sha(file) != digest:
                failed.append(name)
        require(not failed, '与 lc13 不同：\n' + '\n'.join(sorted(set(failed))))
        print('lc13 变更文件校验通过')
    print('清单与 refer 依赖检查通过（未指定的外部文件不检查）')


if __name__ == '__main__':
    main()
