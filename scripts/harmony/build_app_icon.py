"""Derive Harmony icon resources from the existing OpenDirector brand artwork.

Developer-only asset preparation; the application does not run this script.
Keep one shared AppScope resource set for the app, launcher and starting window.
"""
from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'apps/web/src/assets/brand/opendirector-logo.png'
DESTINATION = ROOT / 'apps/harmony/AppScope/resources/base/media'
SIZE = 1024
SYMBOL_EDGE = 864
BACKGROUND = (255, 255, 255, 255)


def resources() -> dict[str, bytes]:
    with Image.open(SOURCE) as artwork:
        logo = artwork.convert('RGBA')
    # Ignore nearly invisible export noise when positioning the symbol, keeping
    # a small margin around the visible artwork and its original highlights.
    bounds = logo.getchannel('A').point(lambda alpha: 255 if alpha > 8 else 0).getbbox()
    if bounds is None:
        raise ValueError('The brand artwork is empty')
    left, top, right, bottom = bounds
    logo = logo.crop((max(0, left - 16), max(0, top - 16),
                      min(logo.width, right + 16), min(logo.height, bottom + 16)))
    logo.thumbnail((SYMBOL_EDGE, SYMBOL_EDGE), Image.Resampling.LANCZOS)
    foreground = Image.new('RGBA', (SIZE, SIZE), (0, 0, 0, 0))
    foreground.alpha_composite(logo, ((SIZE - logo.width) // 2, (SIZE - logo.height) // 2))
    background = Image.new('RGB', (SIZE, SIZE), BACKGROUND[:3])
    result: dict[str, bytes] = {}
    for name, image in [('opendirector_icon_foreground.png', foreground),
                        ('opendirector_icon_background.png', background)]:
        output = BytesIO()
        image.save(output, format='PNG', optimize=True)
        result[name] = output.getvalue()
    result['opendirector_icon.json'] = (json.dumps({'layered-image': {
        'background': '$media:opendirector_icon_background',
        'foreground': '$media:opendirector_icon_foreground',
    }}, indent=2) + '\n').encode()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verify committed resources without writing')
    options = parser.parse_args()
    for name, value in resources().items():
        target = DESTINATION / name
        if options.check:
            if not target.is_file() or target.read_bytes() != value:
                raise ValueError('Brand icon needs regeneration: ' + str(target.relative_to(ROOT)))
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(value)
    print(json.dumps({'status': 'passed', 'checkOnly': options.check,
                      'source': str(SOURCE.relative_to(ROOT)), 'size': SIZE, 'files': 3}))


if __name__ == '__main__':
    main()
