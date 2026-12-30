"""在已准备的 WSL 工作区预检或增量构建 iOS 27 开发内核。"""
import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import uuid
from check import require, sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true', help='执行编译，默认仅预检')
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    require(args.jobs > 0, 'jobs 必须为正整数')
    work = Path(os.getenv('WORK', Path.home() / '12s-ios')).resolve()
    tc = Path(os.getenv('TC', '/opt/unixnu-linux')).resolve()
    dev = work / 'UniXNU-unicorn-local'
    out = work / 'out-linux/unicorn/ios-27.0.1-24A446/unicorn_ios27'
    tree = (work / 'build/unicorn/tree').resolve()
    xnu = tree / '.cache/xnu-work'
    dtb = out / 'device-tree/hardware.dtb'
    # The Pong builder compiles in WORK/build/unicorn/tree (local.toml
    # [pong_build].tree), so its fakeroot SDK lives there rather than in the
    # shared out-linux tree.
    sdk = tree / '.cache/fakeroot'
    clt = tc / 'CommandLineTools/usr'
    xct = tc / 'XcodeDefault.xctoolchain/usr'
    builder = dev / 'kits/PongPlatform24/build-kernel.py'
    for path in (builder, dev / 'local.toml', dev / 'scripts/build-pong-profile-kernel.py',
                 out / '.config', dtb, xnu / 'Makefile'):
        require(path.is_file() and path.stat().st_size, f'缺少或为空：{path}')
    for path in (sdk, xct / 'bin', clt / 'bin'):
        require(path.is_dir(), f'缺少目录：{path}')
    for path in (clt / 'bin/xnu-host-cc', tc / 'llvm/bin/clang'):
        require(path.is_file() and os.access(path, os.X_OK), f'工具不可执行：{path}')
    config = tomllib.loads((dev / 'local.toml').read_text(encoding='utf-8'))
    require(config.get('pong_build', {}).get('tree') == str(tree), 'pong_build.tree 与实际工程不一致')
    revision = subprocess.check_output(['git', '-C', xnu, 'rev-parse', 'HEAD'], text=True).strip()
    require(revision == 'ac9718fb1af618d5ce8678d0dc6e8a58f252216f', 'XNU 基线不匹配')
    # Older pre-merge trees have the 6331-byte c86af3ff DTB; the current
    # dts/unicorn.dts builds to the 6554-byte f05f191f DTB with dtc 1.6.1/1.7.0.
    require(sha(dtb) in (
        'c86af3fff131863b6717e7d67d2be79cf9fba6e1fd8ac0900215df2253c04a6a',
        'f05f191f0f522cb9c6c02be7032600f0391ab8f2c552e52d9a8f263f0bbcb1a6'), 'DTB 不匹配')

    def report(folder):
        file = folder / 'PONG_BUILD_RESULT.json'
        require(file.is_file(), f'缺少报告：{file}；首次构建请显式提供三个卷 UUID')
        r = json.loads(file.read_text())
        require(r.get('build_complete') is True and r.get('returncode') == 0
                and r.get('profile') == 'Pong-iOS-27.0.1-24A446-Darwin25'
                and r.get('tree') == str(tree), f'构建报告与目标不符：{file}')
        return r

    keys = [f'XNU_OWNER_{name}_VOLUME_UUID' for name in ('ROOT', 'CACHE', 'DATA')]
    explicit = any(k in os.environ for k in keys)
    source = os.environ if explicit else report(out / 'kernel')['settings']
    require(all(source.get(k) for k in keys), '必须同时提供三个卷 UUID')
    try:
        volumes = {k: str(uuid.UUID(source[k])).upper() for k in keys}
    except ValueError:
        raise SystemExit('卷 UUID 格式不正确')
    require(len(set(volumes.values())) == 3 and all(uuid.UUID(v).int for v in volumes.values()), '卷标识重复或为空')
    print('预检通过：', tree, '卷信息来源：', '环境变量' if explicit else '已有报告')
    if not args.build:
        return
    env = dict(os.environ, **volumes, LC_ALL='C', PATH=f'{clt}/bin:{tc}/bin:{os.environ["PATH"]}',
               CLT_PREFIX=str(clt), XCTOOLCHAIN_PREFIX=str(xct), XNU_TOOLCHAIN_BIN=f'{clt}/bin {xct}/bin',
               UNIXNU_SDKROOT=str(sdk), UNIXNU_SDK_VERSION='17.0', UNIXNU_DEVICE=str(dev),
               UNIXNU_PLATFORM_PATH=str(sdk / 'Platforms/iPhoneOS.platform'),
               CROSS_CLANG=str(tc / 'llvm/bin/clang'), DARWIN_TRIPLE='arm64e-apple-ios18.0',
               CROSS_EXTRA_FLAGS='-fptrauth-function-pointer-type-discrimination -mllvm -disable-atexit-based-global-dtor-lowering',
               CCC_OVERRIDE_OPTIONS='# +-Wno-missing-designated-field-initializers +-Wno-unused-but-set-global',
               XNU_ARCH_STRING='arm64e', JOBS=str(args.jobs))
    (out / 'runs').mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=out / 'runs', prefix=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-')))
    print('输出目录：', run, flush=True)
    with (run / 'build.log').open('wb') as log:
        result = subprocess.run([sys.executable, builder, '--artifact-dir', run, '--tree', out / 'tree',
                                 '--config-path', out / '.config', '--hardware-dtb', dtb, '--jobs', str(args.jobs)],
                                cwd=dev, env=env, stdout=log, stderr=subprocess.STDOUT)
    require(result.returncode == 0, f'编译失败，请查看 {run}/build.log')
    report(run)
    kernel = run / 'mach.development.pong'
    require(kernel.is_file() and kernel.stat().st_size, '未生成内核')
    print('SHA-256:', sha(kernel))


if __name__ == '__main__':
    main()
