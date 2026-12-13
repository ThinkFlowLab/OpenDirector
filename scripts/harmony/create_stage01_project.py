"""Create an independent DevEco project without copying machine credentials."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'apps' / 'harmony'
EXCLUDED = {'.git', '.idea', '.sign', '.hvigor', 'oh_modules', 'node_modules', 'build',
            '.hnp-work', 'hnp', 'local.properties', 'paths.local.json', 'source-manifest.json', '__pycache__'}


def create(destination: Path, update: bool = False) -> dict:
    destination = destination.resolve()
    old = {}
    if destination.exists() and not update:
        raise FileExistsError(f'Refusing to overwrite an existing project: {destination}')
    if update:
        manifest = json.loads((destination / 'source-manifest.json').read_text())
        if manifest.get('project') != 'OpenDirectorHarmony' or manifest.get('bundleName') != 'com.opendirector.pc':
            raise ValueError('Not an exported OpenDirector stage-1 project')
        old = {f['path']: f['sha256'] for f in manifest['files']}
    if destination == SOURCE or SOURCE in destination.parents:
        raise ValueError('Destination must be outside the source project')
    policy=json.loads((SOURCE/'product.json').read_text())
    files = []
    for item in sorted(SOURCE.rglob('*')):
        relative = item.relative_to(SOURCE)
        if any(part in EXCLUDED for part in relative.parts):
            continue
        if any(relative.as_posix().startswith(prefix) for prefix in policy['exportExcludePrefixes']):continue
        if item.is_symlink():
            raise ValueError(f'Symlink not allowed in source project: {relative}')
        if item.is_file():
            files.append((item, relative))
    # Check the entire update before writing; preserve local signing/IDE settings.
    changed = set()
    for item, relative in files:
        target = destination / relative
        if target.exists():
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            expected = old.get(relative.as_posix())
            incoming = hashlib.sha256(item.read_bytes()).hexdigest()
            if actual != incoming and actual != expected:
                raise ValueError(f'Local modification needs review before updating: {relative}')
            if actual != incoming:
                changed.add(relative)
        else:
            changed.add(relative)
    incoming={relative.as_posix() for _,relative in files}
    removed=[]
    for name,digest in old.items():
        relative=Path(name)
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('Unsafe previous manifest path')
        if name in incoming:continue
        target=destination/relative
        if target.exists():
            if not target.is_file() or target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest()!=digest:
                raise ValueError(f'Local modification needs review before removing: {relative}')
            removed.append(target)
    if not update:
        destination.mkdir(parents=False, exist_ok=False)
    for target in removed:target.unlink()
    entries = []
    for item, relative in files:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if relative in changed:
            shutil.copyfile(item, target)
        content = target.read_bytes()
        if content != item.read_bytes():
            raise OSError(f'Copy verification failed: {relative}')
        entries.append({'path': relative.as_posix(), 'size': len(content),
                        'sha256': hashlib.sha256(content).hexdigest()})
    manifest = {'project': 'OpenDirectorHarmony', 'bundleName': 'com.opendirector.pc',
                'source': 'OpenDirector2.0/apps/harmony', 'files': entries}
    (destination / 'source-manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {'destination': str(destination), 'managedFiles': len(entries), 'copiedFiles': len(changed),'removedFiles':len(removed),
            'manifest': 'source-manifest.json', 'signingMaterialCopied': False, 'deviceAccepted': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', type=Path,
                        default=ROOT.parent / 'DevEcoStudioProjects' / 'OpenDirectorHarmony')
    parser.add_argument('--update', action='store_true', help='Update only previously exported, unmodified files')
    args = parser.parse_args()
    print(json.dumps(create(args.destination, args.update), ensure_ascii=False, indent=2))
