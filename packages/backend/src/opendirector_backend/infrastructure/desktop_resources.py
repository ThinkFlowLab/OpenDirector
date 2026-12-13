"""Locate installed desktop resources without assuming Conda or a source cwd."""
import os
from pathlib import Path
import shutil
import sys

from opendirector_contracts import ContractError

FONT = 'NotoSansCJKsc-Regular.otf'


def resource_roots():
    configured = os.environ.get('OPENDIRECTOR_RESOURCE_DIR')
    roots = []
    if configured:
        value = Path(configured)
        if not value.is_absolute() or not value.is_dir():
            raise ContractError('INVALID_RESOURCE_PATH', 'OPENDIRECTOR_RESOURCE_DIR must be an existing absolute directory')
        roots.append(value)
    roots += [Path(__file__).resolve().parents[1] / 'resources', Path(sys.prefix) / 'share/opendirector']
    return roots


def media_tool(name):
    configured = os.environ.get('OPENDIRECTOR_' + name.upper())
    if configured:
        value = Path(configured)
        if not value.is_absolute() or not value.is_file():
            raise ContractError('MEDIA_TOOL_UNAVAILABLE', 'Configured media tool must be an existing absolute file')
        return str(value)
    suffix = '.exe' if sys.platform == 'win32' else ''
    candidates = [root / 'bin' / (name + suffix) for root in resource_roots()]
    # Native Windows Conda environments keep executable dependencies here.
    if sys.platform == 'win32':candidates.append(Path(sys.prefix) / 'Library/bin' / (name + suffix))
    return next((str(path) for path in candidates if path.is_file()), None) or shutil.which(name)


def font_candidates():
    candidates = [root / 'fonts' / FONT for root in resource_roots()]
    # During source development reuse the existing fixed font bytes. Wheels own
    # the same bytes as package resources; installed desktops need no Harmony tree.
    for parent in Path(__file__).resolve().parents:
        if (parent / 'package.json').is_file() and (parent / 'apps/local/pyproject.toml').is_file():
            candidates.append(parent / 'apps/harmony/media/payload/fonts' / FONT)
            break
    return candidates


def subtitle_font():
    configured = os.environ.get('OPENDIRECTOR_SUBTITLE_FONT')
    if configured:
        value = Path(configured)
        if not value.is_absolute() or not value.is_file():
            raise ContractError('SUBTITLE_FONT_MISSING', '应用固定字幕字体不可用。')
        return value
    return next((path for path in font_candidates() if path.is_file()), None)


def chromium_candidates():
    if sys.platform == 'win32':
        return [Path(base) / relative for base, relative in (
            (os.environ.get('PROGRAMFILES', 'C:/Program Files'), 'Google/Chrome/Application/chrome.exe'),
            (os.environ.get('PROGRAMFILES(X86)', 'C:/Program Files (x86)'), 'Google/Chrome/Application/chrome.exe'),
            (os.environ.get('LOCALAPPDATA', ''), 'Google/Chrome/Application/chrome.exe'),
        ) if base]
    if sys.platform == 'darwin':
        return [Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),
                Path.home() / 'Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                Path('/Applications/Chromium.app/Contents/MacOS/Chromium')]
    return []
