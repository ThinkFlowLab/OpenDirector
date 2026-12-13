"""Prepare the audited Agent runtime profile without modifying the desktop SDK.

Target wheels are inspected, never executed on the development host. Upstream
METADATA remains intact; omissions from its full SDK dependency declaration are
reported explicitly, not disguised as a successful full-SDK pip check.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from email.parser import BytesParser
import hashlib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from urllib.parse import unquote, urldefrag, urljoin
from urllib.request import Request, urlopen
from zipfile import ZipFile

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_wheel_filename

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / 'apps/harmony/dependencies'
WORK = ROOT / '.local/harmony-3a'
INDEX = 'https://pypi.cnb.cool/OpenHarmonyPCDeveloper/pypi/-/packages/simple/'
ENV = {**default_environment(), 'python_version': '3.12', 'python_full_version': '3.12.15',
       'sys_platform': 'ohos', 'platform_system': 'HarmonyOS', 'platform_machine': 'aarch64',
       'os_name': 'posix', 'extra': ''}


def digest(value):
    return hashlib.sha256(value).hexdigest()


def fetch(url):
    if not url.startswith('https://'):
        raise ValueError('HTTPS required')
    with urlopen(Request(url, headers={'User-Agent': 'OpenDirector-Agent-3A/0.1'}), timeout=60) as response:
        return response.read()


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.values.extend(v for k, v in attrs if k == 'href' and v)


def target_tags(tags):
    return any(t.platform == 'ohos_aarch64' and (
        t.interpreter == 'cp312' or t.abi == 'abi3' and t.interpreter.startswith('cp')
        and int(t.interpreter[2:]) <= 312) for t in tags)


def native_candidate(name, version):
    parser = Links()
    parser.feed(fetch(INDEX + name + '/').decode())
    candidates = []
    for href in parser.values:
        url, fragment = urldefrag(urljoin(INDEX + name + '/', href))
        filename = unquote(url.rsplit('/', 1)[-1])
        if not filename.endswith('.whl'):
            continue
        _, found, _, tags = parse_wheel_filename(filename)
        if str(found) == version and target_tags(tags):
            if not fragment.startswith('sha256='):
                raise ValueError('Index missing SHA256: ' + filename)
            candidates.append((filename, url, fragment[7:]))
    # Prefer a CPython-specific build when an abi3 build also exists.
    candidates.sort(key=lambda c: ('-cp312-cp312-' not in c[0], c[0]))
    if not candidates:
        raise ValueError(f'No exact OHOS wheel: {name}=={version}')
    return candidates[0]


def inspect(path, name, version, source, source_build=None):
    data = path.read_bytes()
    _, _, _, tags = parse_wheel_filename(path.name)
    native = []
    with ZipFile(io.BytesIO(data)) as wheel:
        metadata = []
        seen = set()
        for item in wheel.infolist():
            parts = Path(item.filename).parts
            if item.filename.startswith('/') or '\\' in item.filename or '..' in parts or item.filename in seen:
                raise ValueError('Unsafe wheel member: ' + item.filename)
            seen.add(item.filename)
            if (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Symlink in wheel')
            if len(parts) == 2 and item.filename.endswith('.dist-info/METADATA'):
                metadata.append(BytesParser().parsebytes(wheel.read(item)))
            if item.is_dir():
                continue
            content = wheel.read(item)
            if content.startswith(b'\x7fELF'):
                if len(content) < 64 or content[4:6] != b'\x02\x01' or int.from_bytes(content[18:20], 'little') != 183:
                    raise ValueError('Not AArch64: ' + item.filename)
                if not target_tags(tags):
                    raise ValueError('Native code in a wheel without the target OHOS ABI: ' + path.name)
                native.append(item.filename)
        if len(metadata) != 1:
            raise ValueError('Unexpected wheel metadata count')
        meta = metadata[0]
        if canonicalize_name(meta['Name']) != name or meta['Version'] != version:
            raise ValueError('Wheel identity differs: ' + path.name)
    result = dict(name=name, version=version, filename=path.name, sha256=digest(data), size=len(data),
                  url=source, nativeFiles=native, requiresDist=meta.get_all('Requires-Dist', []),
                  licenseExpression=meta.get('License-Expression'), license=meta.get('License'))
    if source_build:
        result['sourceBuild'] = source_build
    return result


def source_wheel(name, version, item):
    archive = WORK / 'sdists' / item['filename']
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        archive.write_bytes(fetch(item['url']))
    if digest(archive.read_bytes()) != item['digests']['sha256']:
        raise ValueError('Source SHA256 differs')
    directory = WORK / 'build-sources' / f'{name}-{version}'
    if not directory.exists():
        directory.mkdir(parents=True)
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                if member.name.startswith('/') or '..' in Path(member.name).parts or member.issym() or member.islnk():
                    raise ValueError('Unsafe source archive')
            tar.extractall(directory, filter='data')
    roots = [p for p in directory.iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise ValueError('Unexpected source root')
    environment = dict(os.environ)
    flags = {'aiohttp': {'AIOHTTP_NO_EXTENSIONS': '1'}}
    environment.update(flags[name])
    logs = WORK / 'build-logs'
    logs.mkdir(exist_ok=True)
    with (logs / f'{name}.log').open('w') as log:
        subprocess.run([sys.executable, '-m', 'build', '--wheel', '--no-isolation', '--outdir', str(DEST / 'wheels'), str(roots[0])],
                       env=environment, stdout=log, stderr=subprocess.STDOUT, check=True)
    paths = list((DEST / 'wheels').glob(name.replace('-', '_') + '-' + version + '-*none-any.whl'))
    if len(paths) != 1:
        raise ValueError('Expected one pure wheel from source: ' + name)
    return paths[0], dict(sdistUrl=item['url'], sdistSha256=item['digests']['sha256'],
                          buildEnvironment=flags[name], sourceModified=False)


def package(name, version, pure_build):
    info = json.loads(fetch(f'https://pypi.org/pypi/{name}/{version}/json'))
    candidates = [u for u in info['urls'] if u['filename'].endswith('-none-any.whl') and not u.get('yanked')]
    if candidates:
        item = candidates[0]
        filename, url, sha = item['filename'], item['url'], item['digests']['sha256']
    elif name in pure_build:
        items = [u for u in info['urls'] if u['packagetype'] == 'sdist' and not u.get('yanked')]
        if len(items) != 1:
            raise ValueError('Missing exact source distribution: ' + name)
        path, build = source_wheel(name, version, items[0])
        return inspect(path, name, version, items[0]['url'], build)
    else:
        filename, url, sha = native_candidate(name, version)
    path = DEST / 'wheels' / filename
    if not path.exists() or digest(path.read_bytes()) != sha:
        # Public releases can replace a cached same-version local build. Verify
        # the downloaded wheel before replacing it or exposing it to packaging.
        data=fetch(url)
        if digest(data)!=sha:raise ValueError('Downloaded wheel SHA256 differs: '+filename)
        temporary=path.with_suffix('.download')
        try:
            temporary.write_bytes(data);temporary.replace(path)
        finally:temporary.unlink(missing_ok=True)
    if digest(path.read_bytes()) != sha:
        raise ValueError('Wheel SHA256 differs: ' + filename)
    return inspect(path, name, version, url)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--activate', action='store_true', help='Activate only after auditing and testing the prepared manifest')
    parser.add_argument('--activate-prepared', action='store_true', help='Verify and activate an already prepared inventory without network or rebuilding')
    args = parser.parse_args()
    if args.activate_prepared:
        manifest = json.loads((DEST / 'agent-manifest.json').read_text())
        if manifest.get('preparationErrors') or not manifest.get('agentRuntimeProfile'):
            raise ValueError('Incomplete prepared profile')
        for artifact in manifest['packages'] + manifest['firstParty']:
            path = DEST / 'wheels' / artifact['filename']
            data = path.read_bytes()
            if len(data) != artifact['size'] or digest(data) != artifact['sha256']:
                raise ValueError('Prepared artifact changed: ' + artifact['filename'])
            actual = inspect(path, canonicalize_name(artifact['name']), artifact['version'], artifact.get('url'))
            if actual['requiresDist'] != artifact['requiresDist']:
                raise ValueError('Prepared metadata changed')
        (DEST / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
        lines = ['# Harmony Agent runtime profile; reviewed omissions in manifest.json, not a full SDK pip check.']
        lines.extend(f"{p['name']}=={p['version']} --hash=sha256:{p['sha256']}" for p in manifest['packages'])
        (DEST / 'requirements.lock.txt').write_text('\n'.join(lines) + '\n')
        print('ACTIVATED_PREPARED', len(manifest['packages']), 'third-party and', len(manifest['firstParty']), 'first-party')
        return
    WORK.mkdir(parents=True, exist_ok=True)
    # A fresh checkout may already contain the activated Agent manifest. Do not
    # treat that as the foundation and append a second SDK distribution.
    base = json.loads((ROOT / 'scripts/harmony/foundation-dependencies.json').read_text())
    base['firstParty'] = json.loads((DEST / 'manifest.json').read_text())['firstParty']
    profile = json.loads((DEST / 'agent-profile.json').read_text())
    existing = {p['name']: p for p in base['packages']}
    selected = {canonicalize_name(k): v for k, v in profile['candidateHostVersions'].items()
                if not k.startswith('opendirector')}
    selected.update(profile['targetOverrides'])
    new = [(name, version) for name, version in selected.items() if name not in existing]
    results, errors = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [(name, pool.submit(package, name, version, profile['pureSourceBuilds'])) for name, version in new]
        for name, future in futures:
            try:
                value = future.result()
                results.append(value)
                print('PREPARED', name, value['version'], 'native' if value['nativeFiles'] else 'pure', flush=True)
            except Exception as error:
                errors.append(dict(package=name, error=str(error)))
                print('UNRESOLVED', name, str(error), flush=True)
    manifest = dict(base, packages=sorted([*base['packages'], *results], key=lambda p: p['name']),
                    agentDependenciesIncluded=True, agentProfile='agent-profile.json',
                    preparationErrors=errors, deviceVerified=False)
    if len(manifest['packages']) != len({p['name'] for p in manifest['packages']}):
        raise ValueError('Duplicate distribution in prepared profile')
    (DEST / 'agent-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    if errors:
        raise SystemExit('Resolve preparation errors before activation')
    packages = {canonicalize_name(p['name']): p for p in manifest['packages'] + manifest['firstParty']}
    omissions = []
    for name, item in packages.items():
        for raw in item['requiresDist']:
            requirement = Requirement(raw)
            if requirement.marker and not any(requirement.marker.evaluate(dict(ENV, sys_platform=p)) for p in ('ohos', 'linux')):
                continue
            dep = canonicalize_name(requirement.name)
            if dep in packages:
                if packages[dep]['version'] not in requirement.specifier:
                    raise ValueError(f'Present dependency violates bound: {name}: {raw}')
            else:
                reason = profile['profileOmissions'].get(name + ':' + dep) or profile['profileOmissions'].get(name)
                if not reason:
                    raise ValueError(f'Unreviewed missing declaration: {name}: {raw}')
                omissions.append(dict(package=name, requirement=raw))
    framework=next(p for p in manifest['packages'] if p['name']=='openjiuwen')
    manifest['agentRuntimeProfile'] = dict(name=profile['name'], framework=dict(
        package=framework['name'],packageVersion=framework['version'],distribution='PyPI wheel',
        url=framework['url'],sha256=framework['sha256']),
        upstreamMetadataUnchanged=True, fullSdkPipCheckClaimed=False,
        metadataOmissions=sorted(omissions, key=lambda x: (x['package'], x['requirement'])),
        omissionReasons=profile['profileOmissions'], supportedScope='OpenDirector Agent; other SDK features not exposed')
    (DEST / 'agent-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    if args.activate:
        (DEST / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
        lines = ['# Harmony Agent runtime profile only. Upstream SDK metadata retained; omissions reviewed in manifest.json.',
                 '# This is not an assertion that every feature of the full SDK or its full pip check is available.']
        lines.extend(f"{p['name']}=={p['version']} --hash=sha256:{p['sha256']}" for p in manifest['packages'])
        (DEST / 'requirements.lock.txt').write_text('\n'.join(lines) + '\n')
    print('PROFILE_PREPARED', len(packages), 'distributions;', len(omissions), 'explicit out-of-scope declarations', flush=True)


if __name__ == '__main__':
    main()
