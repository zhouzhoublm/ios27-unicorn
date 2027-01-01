#!/usr/bin/env python3
"""Restore omitted DriverKit headers from Apple's earlier Darwin 23 source."""
import base64
import concurrent.futures
import hashlib
import ssl
import json
import os
from pathlib import Path
import urllib.parse
import urllib.request

# Tags of the Apple sources that still carry the headers newer xnu omits; feeds.toml sets them for the unixnu driver.
TAG = os.environ.get('UNIXNU_DRIVERKIT_TAG', 'xnu-10063.121.3')
TRUST_TAG = os.environ.get('UNIXNU_TRUSTCACHE_TAG', 'xnu-8796.101.5')
DESTINATION = Path('.cache/xnu-work/iokit/DriverKit')
CACHE = Path(f'.cache/sources/xnu-driverkit-{TAG.removeprefix("xnu-")}.json')
URL = f'https://api.github.com/repos/apple-oss-distributions/xnu/contents/iokit/DriverKit?ref={TAG}'
# Anonymous GitHub API calls share a small per-address quota that hosted CI runners exhaust (HTTP 403);
# a token in GITHUB_TOKEN or GH_TOKEN is sent to GitHub hosts only.
TOKEN = os.environ.get('GITHUB_TOKEN') or os.environ.get('GH_TOKEN')
# Local mirrors of the same tag directories, for hosts where the anonymous
# GitHub API/raw quota is exhausted.  A missing local file falls back to fetch().
DRIVERKIT_SOURCE = os.environ.get('UNIXNU_DRIVERKIT_SOURCE')
TRUSTCACHE_SOURCE = os.environ.get('UNIXNU_TRUSTCACHE_SOURCE')


RAW_HOST = 'raw.githubusercontent.com'
CONTENTS = 'https://api.github.com/repos/apple-oss-distributions/xnu/contents'


def _request(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'unixnu-prepare-xnu-source'})
    if TOKEN and urllib.parse.urlsplit(url).hostname in ('api.github.com', 'raw.githubusercontent.com'):
        request.add_header('Authorization', f'Bearer {TOKEN}')
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def _through_contents_api(url):
    """Fetch a raw blob through the contents API when the raw host is unreachable."""
    parts = urllib.parse.urlsplit(url)
    if parts.hostname != RAW_HOST:
        raise SystemExit(f'no fallback for {url}')
    _, _, _, rest = parts.path.split('/', 3)
    tag, _, path = rest.partition('/')
    api = f'{CONTENTS}/{urllib.parse.quote(path)}?ref={tag}'
    payload = json.loads(_request(api))
    if payload.get('encoding') != 'base64':
        raise SystemExit(f'{path}: contents API answered encoding {payload.get("encoding")!r}')
    return base64.b64decode(payload['content'])


def fetch(url):
    try:
        return _request(url)
    except (urllib.error.URLError, TimeoutError, ssl.SSLError) as error:
        # raw.githubusercontent.com is filtered on some networks; api.github.com
        # serves the same blobs. The blob hash check still runs on the result.
        print(f'note: {url.split("/")[2]} unreachable ({error}); retrying through the contents API')
        return _through_contents_api(url)


def restore(entry, destination=DESTINATION, tag=TAG, source=None):
    if entry['type'] != 'file' or not entry['name'].endswith('.h'):
        return None
    name = entry.get('relative', entry['name'])
    target = destination / name
    if target.exists():
        return None
    local = Path(source) / name if source else None
    data = local.read_bytes() if local and local.is_file() else fetch(entry['download_url'])
    digest = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
    if digest != entry['sha']:
        raise ValueError(f'Git blob hash mismatch: {entry["name"]}')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {'name': name, 'source_tag': tag, 'git_blob': digest,
            'sha256': hashlib.sha256(data).hexdigest()}


def local_entries(directory):
    """Entries for a directory we already have, with the git blob ids restore() checks."""
    result = []
    for path in sorted(Path(directory).glob('*.h')):
        data = path.read_bytes()
        digest = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        result.append({'type': 'file', 'name': path.name, 'sha': digest, 'download_url': ''})
    return result


def cached(path, url, local):
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if local and Path(local).is_dir():
        path.write_text(json.dumps(local_entries(local)))
    else:
        path.write_bytes(fetch(url))


if __name__ == '__main__':
    if not DESTINATION.is_dir():
        raise SystemExit('Create the local XNU work source before preparing headers')
    cached(CACHE, URL, DRIVERKIT_SOURCE)
    entries = json.loads(CACHE.read_text())
    crypto_cache = CACHE.with_name(f'xnu-driverkit-crypto-{TAG.removeprefix("xnu-")}.json')
    crypto_url = URL.replace('/DriverKit?', '/DriverKit/crypto?')
    crypto_local = Path(DRIVERKIT_SOURCE) / 'crypto' if DRIVERKIT_SOURCE else None
    cached(crypto_cache, crypto_url, crypto_local)
    for entry in json.loads(crypto_cache.read_text()):
        entry['relative'] = 'crypto/' + entry['name']
        entries.append(entry)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        restored = [entry for entry in executor.map(
            lambda e: restore(e, source=DRIVERKIT_SOURCE), entries) if entry]
        trust_tag = TRUST_TAG
        trust_cache = CACHE.with_name(f'xnu-trustcache-{TRUST_TAG.removeprefix("xnu-")}.json')
        url = ('https://api.github.com/repos/apple-oss-distributions/xnu/'
               f'contents/EXTERNAL_HEADERS/TrustCache?ref={trust_tag}')
        cached(trust_cache, url, TRUSTCACHE_SOURCE)
        trust_destination = Path('.cache/xnu-work/EXTERNAL_HEADERS/TrustCache')
        def restore_trust(entry):
            return restore(entry, trust_destination, trust_tag, TRUSTCACHE_SOURCE)
        restored.extend(entry for entry in executor.map(
            restore_trust, json.loads(trust_cache.read_text())) if entry)
    previous = Path('.cache/sources/xnu-restored-headers.json')
    existing = json.loads(previous.read_text()) if previous.exists() else []
    by_name = {entry['name']: entry for entry in existing + restored}
    previous.write_text(json.dumps(list(by_name.values()), indent=2) + '\n')
    print(f'Restored {len(restored)} omitted public headers from Apple; blob hashes verified')
