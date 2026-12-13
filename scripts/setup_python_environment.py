"""Install desktop dependencies, the published assistant SDK and OpenDirector packages."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCAL_PACKAGES = ('packages/contracts', 'packages/connection', 'packages/backend', 'apps/local', 'apps/cli')


def run(command, **kwargs):
    subprocess.run(list(map(str, command)), cwd=ROOT, check=True, **kwargs)


def requirements():
    """Read the sole desktop version list, including the published SDK pin."""
    pins, names = [], set()
    for line in (ROOT / 'requirements.txt').read_text().splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        match = re.fullmatch(r'([A-Za-z0-9_.-]+)==([^\s;]+)(?:\s*;\s*(.+))?', line)
        if not match:
            raise ValueError('Expected an exact dependency pin: ' + line)
        name = re.sub(r'[-_.]+', '-', match[1]).lower()
        if name in names:
            raise ValueError('Duplicate dependency: ' + name)
        names.add(name)
        pins.append(line)
    if 'openjiuwen' not in names:
        raise ValueError('The desktop requirements must include openjiuwen')
    return pins


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python', type=Path, default=Path(sys.executable), help='Native desktop Python 3.11 interpreter')
    parser.add_argument('--local-wheels', type=Path, help='Install built OpenDirector wheels instead of editable source packages')
    parser.add_argument('--dependency-report', type=Path, help='Write pip dependency evidence; SDK delivery is recorded in a sibling .sdk.json report')
    args = parser.parse_args()
    python = args.python.absolute()
    run([python, '-c', "import sys; assert sys.platform in {'linux','win32','darwin'} and sys.version_info[:2] == (3,11), 'Use native desktop Python 3.11'"])
    run([python, '-c', "import runpy,sys; value=runpy.run_path(sys.argv[1])['desktop_support'](); assert value['supported'], value['reason']",
         ROOT / 'packages/connection/src/opendirector_connection/platforms.py'])
    sdk = next(pin for pin in requirements() if pin.startswith('openjiuwen=='))
    report = ['--report', args.dependency_report.resolve()] if args.dependency_report else []
    run([python, '-m', 'pip', 'install', '-r', ROOT / 'requirements.txt', *report])
    # Reinstall this distribution explicitly: an installed same-version source
    # snapshot must also be replaced with the public wheel, without upgrading dependencies.
    sdk_report = ['--report', args.dependency_report.resolve().with_suffix('.sdk.json')] if args.dependency_report else []
    run([python, '-m', 'pip', 'install', '--no-deps', '--force-reinstall', '--only-binary=:all:',
         '--index-url', 'https://pypi.org/simple', sdk, *sdk_report])
    if args.local_wheels:
        wheels = args.local_wheels.resolve()
        targets = []
        for package in LOCAL_PACKAGES:
            name = 'opendirector_' + package.rsplit('/', 1)[1]
            matches = list(wheels.glob(name + '-*.whl'))
            if len(matches) != 1:
                raise ValueError('Expected one local wheel: ' + name)
            targets.append(matches[0])
        run([python, '-m', 'pip', 'install', '--no-deps', '--force-reinstall', *targets])
    else:
        targets = [argument for package in LOCAL_PACKAGES for argument in ('-e', ROOT / package)]
        run([python, '-m', 'pip', 'install', '--no-build-isolation', '--no-deps', *targets])
    run([python, '-m', 'pip', 'check'])
    run([python, '-c', 'from opendirector_backend.modules.assistant.sdk import load; load(); print("Published assistant SDK loaded")'])


if __name__ == '__main__':
    main()
