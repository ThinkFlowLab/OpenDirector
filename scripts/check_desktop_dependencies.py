"""Audit exact desktop wheel availability; this does not claim native acceptance."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
from urllib.request import urlopen

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.tags import cpython_tags, compatible_tags, mac_platforms
from packaging.utils import parse_wheel_filename

from setup_python_environment import requirements


def target(platform, architecture):
    environment = default_environment()
    environment.update(sys_platform=platform, os_name='nt' if platform == 'win32' else 'posix',
                       platform_system='Windows' if platform == 'win32' else 'Darwin',
                       platform_machine=architecture, python_version='3.11', python_full_version='3.11.9')
    if platform == 'darwin':
        platforms = list(mac_platforms(version=(14, 0), arch=architecture))
    elif platform == 'win32' and architecture == 'x86_64':
        platforms = ['win_amd64']
    else:
        raise ValueError('Unsupported audit target')
    tags = set(cpython_tags((3, 11), ['cp311'], platforms))
    tags.update(compatible_tags((3, 11), interpreter='cp311', platforms=platforms))
    return environment, tags


def inspect_requirement(value, tags):
    requirement = Requirement(value)
    version = next(iter(requirement.specifier)).version
    for attempt in range(3):
        try:
            with urlopen(f'https://pypi.org/pypi/{requirement.name}/{version}/json', timeout=25) as response:
                metadata = json.load(response)
            matches = []
            for item in metadata['urls']:
                if item['packagetype'] != 'bdist_wheel' or item.get('yanked'):continue
                if parse_wheel_filename(item['filename'])[3] & tags:
                    matches.append(dict(filename=item['filename'], sha256=item['digests']['sha256']))
            return dict(name=requirement.name, version=version, wheels=matches,
                        status='wheel_available' if matches else 'wheel_unavailable')
        except Exception as error:
            if attempt == 2:return dict(name=requirement.name, version=version, status='lookup_failed', error=str(error))
            time.sleep(.3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform', choices=['win32', 'darwin'], required=True)
    parser.add_argument('--architecture', choices=['x86_64', 'arm64'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    environment, tags = target(args.platform, args.architecture)
    pins = requirements()
    selected = [pin for pin in pins if Requirement(pin).marker is None or Requirement(pin).marker.evaluate(environment)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda value: inspect_requirement(value, tags), selected))
    report = dict(platform=args.platform, architecture=args.architecture, python='3.11',
                  evidence='wheel availability only; native dependency resolution and execution are still required',
                  sdk=dict(next(row for row in results if row['name'].lower()=='openjiuwen'), delivery='published PyPI wheel'),
                  packages=results)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    unresolved = [item for item in results if item['status'] != 'wheel_available']
    print(json.dumps(dict(platform=args.platform, architecture=args.architecture, checked=len(results), unresolved=unresolved), ensure_ascii=False))
    return int(bool(unresolved))


if __name__ == '__main__':
    raise SystemExit(main())
