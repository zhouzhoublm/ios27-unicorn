"""按固定提交获取 iOS 27 的开源依赖。不会覆盖已有工作树。"""
import argparse
import subprocess
from check import ROOT, json, tomllib, require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true', help='实际执行下载；默认只显示计划')
    args = parser.parse_args()
    framework = json.loads((ROOT / 'manifests/resources.json').read_text(encoding='utf-8'))['framework']
    sources = tomllib.loads((ROOT / 'feeds.toml').read_text(encoding='utf-8'))['source']
    items = [('UniXNU', framework['url'], framework['commit'])]
    items.extend((s['name'], s['git'], s['commit']) for s in sources if s['kind'] == 'refer')
    for name, url, commit in items:
        print(name, url, commit, flush=True)
        if not args.fetch:
            continue
        path = ROOT / 'out' / 'sources' / name
        if not path.exists():
            path.mkdir(parents=True)
            subprocess.run(['git', 'init', '-q', path], check=True)
            subprocess.run(['git', '-C', path, 'fetch', '--depth=1', url, commit], check=True)
            subprocess.run(['git', '-C', path, 'checkout', '--detach', commit], check=True)
        require((path / '.git').exists(), f'{path} 不是独立仓库')
        def read(*argv):
            return subprocess.check_output(['git', '-C', path, *argv], text=True).strip()
        require(read('rev-parse', 'HEAD') == commit and not read('status', '--porcelain'),
                f'{path} 版本不符或有本地修改，已停止')


if __name__ == '__main__':
    main()
