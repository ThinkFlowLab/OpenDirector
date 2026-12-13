"""Lock and download the HarmonyOS probe's offline dependency closure.

Downloads are verified and inspected; target ELF files are never executed here.
Run this on the development machine, not on the user's HarmonyOS installation.
"""
from __future__ import annotations

from collections import deque
from email.parser import BytesParser
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from urllib.parse import urldefrag, urljoin, unquote
from urllib.request import Request, urlopen
import zipfile

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'apps/harmony'
DEST = APP / 'dependencies'
INDEX = 'https://pypi.cnb.cool/OpenHarmonyPCDeveloper/pypi/-/packages/simple/'
NATIVE = {'pydantic-core': '2.50.4', 'rpds-py': '2026.6.3',
          'pillow': '12.3.0', 'regex': '2026.11.15'}
OVERRIDES = {**NATIVE, 'pydantic': '2.14.3'}
SEEDS = ['fastapi>=0.162,<1', 'uvicorn>=0.54,<1', 'httpx>=0.28,<1',
         'httpcore>=1.0.9,<2', 'jsonschema>=4.26,<5', 'referencing>=0.37,<1',
         'rfc3339-validator>=0.1.4,<1', 'rfc3986-validator>=0.1.1,<1',
         'rfc8785>=0.1.4,<0.2', 'pillow>=11,<13', 'regex>=2025.7,<2027']
ENV = {**default_environment(), 'python_version': '3.12',
       'python_full_version': '3.12.15', 'sys_platform': 'ohos',
       'platform_system': 'HarmonyOS', 'platform_machine': 'aarch64',
       'os_name': 'posix', 'extra': ''}


def fetch(url: str) -> bytes:
    if not url.startswith('https://'):
        raise ValueError('HTTPS required: ' + url)
    with urlopen(Request(url, headers={'User-Agent': 'OpenDirector-Harmony-Dependency-Audit/0.1'}),
                 timeout=45) as response:
        return response.read()


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag, attributes):
        if tag == 'a':
            self.links.extend(value for key, value in attributes if key == 'href' and value)


def native_url(name: str, version: str) -> tuple[str, str, str]:
    base = INDEX + name + '/'
    parser = Links()
    parser.feed(fetch(base).decode())
    matches = [urljoin(base, u) for u in parser.links
               if '-' + version + '-cp312-cp312-ohos_aarch64.whl' in unquote(u)]
    if len(matches) != 1:
        raise ValueError(f'Expected one exact OHOS wheel for {name} {version}: {matches}')
    url, fragment = urldefrag(matches[0])
    if not fragment.startswith('sha256='):
        raise ValueError('Missing index SHA256: ' + url)
    return url, fragment.split('=', 1)[1], unquote(url.rsplit('/', 1)[1])


def inspect(data: bytes, native: bool) -> tuple[object, list[str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as wheel:
        metadata = []
        elves = []
        for member in wheel.infolist():
            p = PurePosixPath(member.filename)
            if p.is_absolute() or '..' in p.parts or '\\' in member.filename:
                raise ValueError('Unsafe wheel path: ' + member.filename)
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Symlink in wheel: ' + member.filename)
            if member.filename.endswith('.dist-info/METADATA'):
                metadata.append(wheel.read(member))
            if member.is_dir():
                continue
            content = wheel.read(member)
            if content.startswith(b'\x7fELF'):
                if not native or len(content) < 64 or content[4:6] != b'\x02\x01' or int.from_bytes(content[18:20], 'little') != 183:
                    raise ValueError('Unexpected ELF architecture: ' + member.filename)
                elves.append(member.filename)
        if len(metadata) != 1 or (native and not elves):
            raise ValueError('Incomplete wheel metadata/native inventory')
        return BytesParser().parsebytes(metadata[0]), elves


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    wheels = DEST / 'wheels'
    wheels.mkdir(exist_ok=True)
    desktop = {}
    for line in (ROOT / 'scripts/harmony/desktop-requirements.lock.txt').read_text().splitlines():
        if re.fullmatch(r'[A-Za-z0-9_.-]+==[^\s]+', line):
            name, version = line.split('==')
            desktop[canonicalize_name(name)] = version
    pins = {**desktop, **OVERRIDES}
    queue = deque(Requirement(r) for r in SEEDS)
    selected = {}
    while queue:
        requirement = queue.popleft()
        if requirement.marker and not requirement.marker.evaluate(ENV):
            continue
        if requirement.extras:
            raise ValueError('Unexpected dependency extra; review explicitly: ' + str(requirement))
        name = canonicalize_name(requirement.name)
        if name in selected:
            if selected[name]['version'] not in requirement.specifier:
                raise ValueError('Dependency conflict: ' + str(requirement))
            continue
        version = pins.get(name)
        if not version:
            version = json.loads(fetch('https://pypi.org/pypi/' + name + '/json'))['info']['version']
        if version not in requirement.specifier:
            raise ValueError(f'{name} {version} violates {requirement}')
        if name in NATIVE:
            url, digest, filename = native_url(name, version)
        else:
            info = json.loads(fetch(f'https://pypi.org/pypi/{name}/{version}/json'))
            candidates = [u for u in info['urls'] if u['filename'].endswith('-none-any.whl') and not u.get('yanked')]
            if len(candidates) != 1:
                raise ValueError(f'Expected one pure wheel for {name} {version}')
            item = candidates[0]
            url, digest, filename = item['url'], item['digests']['sha256'], item['filename']
        path = wheels / filename
        if not path.exists():
            data = fetch(url)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('Downloaded SHA256 mismatch: ' + filename)
            path.write_bytes(data)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Cached SHA256 mismatch: ' + filename)
        metadata, elves = inspect(data, name in NATIVE)
        if canonicalize_name(metadata['Name']) != name or metadata['Version'] != version:
            raise ValueError('Metadata identity mismatch: ' + filename)
        selected[name] = {'name': name, 'version': version, 'filename': filename,
                          'url': url, 'sha256': digest, 'size': len(data), 'nativeFiles': elves,
                          'desktopVersion': desktop.get(name),
                          'requiresDist': metadata.get_all('Requires-Dist', []),
                          'licenseExpression': metadata.get('License-Expression'),
                          'license': metadata.get('License')}
        queue.extend(Requirement(r) for r in metadata.get_all('Requires-Dist', []))
        print(name, version, 'OHOS' if elves else 'pure', flush=True)
    # First-party wheels preserve their source and contract resources.
    for rel in ['packages/contracts', 'packages/connection', 'packages/backend', 'apps/local']:
        subprocess.run([sys.executable, '-m', 'build', '--wheel', '--no-isolation',
                        '--outdir', str(wheels), str(ROOT / rel)], check=True,
                       stdout=subprocess.DEVNULL)
    first_party = []
    for path in sorted(wheels.glob('opendirector*.whl')):
        data = path.read_bytes()
        metadata, _ = inspect(data, False)
        first_party.append({'name': metadata['Name'], 'version': metadata['Version'],
                            'filename': path.name, 'sha256': hashlib.sha256(data).hexdigest(),
                            'size': len(data), 'source': 'OpenDirector2.0',
                            'requiresDist': metadata.get_all('Requires-Dist', [])})
    manifest = {'schemaVersion': 1, 'platform': 'ohos_aarch64', 'python': '3.12.15',
                'kernelBaseline': '1.13.0', 'selection': 'User-approved separate HarmonyOS lock',
                'deviceVerified': False, 'seedRequirements': SEEDS,
                'packages': [selected[n] for n in sorted(selected)], 'firstParty': first_party,
                'agentDependenciesIncluded': False}
    (DEST / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    lock = ['# HarmonyOS probe only; does not change the desktop joint lock.']
    lock.extend(f"{p['name']}=={p['version']} --hash=sha256:{p['sha256']}" for p in manifest['packages'])
    (DEST / 'requirements.lock.txt').write_text('\n'.join(lock) + '\n')
    print('PREPARED', len(selected), 'third-party and', len(first_party), 'first-party wheels')


if __name__ == '__main__':
    main()
