"""One verified local font and deterministic subtitle line layout."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
import os
import sys

import regex
from PIL import ImageFont
from opendirector_contracts import ContractError
from .rules import normalize_text, require


@lru_cache(maxsize=1)
def font_file():
    configured = os.environ.get('OPENDIRECTOR_SUBTITLE_FONT')
    if configured:
        path = Path(configured)
        require(path.is_absolute() and path.is_file(), 'SUBTITLE_FONT_MISSING', '应用固定字幕字体不可用。')
        return path
    from ...infrastructure.desktop_resources import subtitle_font
    fixed = subtitle_font()
    if fixed is not None and sys.platform != 'linux':return fixed
    result = subprocess.run(['fc-match', '-f', '%{file}', 'Noto Sans CJK SC'], capture_output=True, timeout=10, check=True)
    path = Path(result.stdout.decode().strip())
    require(path.is_file(), 'SUBTITLE_FONT_MISSING', '找不到字幕字体。')
    return path


@lru_cache(maxsize=8)
def _identity(path, signature):
    return 'sha256:' + sha256(Path(path).read_bytes()).hexdigest()


def font_identity():
    path = font_file();stat=path.stat()
    return _identity(str(path),(stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))


def default_style():
    return {'fontAssetId': None, 'fontFingerprint': font_identity(), 'fontFamily': 'Noto Sans CJK SC',
            'fontSize': 48, 'color': '#ffffff', 'outline': 2, 'alignment': 'bottom', 'lineSpacing': 1, 'margin': 48}


@lru_cache(maxsize=32)
def font(size, fingerprint):
    require(fingerprint == font_identity(), 'SUBTITLE_FONT_CHANGED', '字幕字体已变化，请恢复原字体后继续。')
    return ImageFont.truetype(str(font_file()), size)


def layout(text, output, style):
    text = normalize_text(text)
    scale = output['height'] / 1080
    size = max(10, round(style['fontSize'] * scale))
    margin = max(2, round(style['margin'] * min(output['width']/1920, scale)))
    outline = max(1, round(style['outline'] * scale))
    width = output['width'] - 2*margin - 2*outline
    require(style['fontFingerprint']==font_identity(),'SUBTITLE_FONT_CHANGED','字幕字体已变化，请恢复原字体后继续。')
    face = font(size, style['fontFingerprint'])
    lines = []
    for explicit in text.split('\n'):
        line = ''
        for character in regex.findall(r'\X', explicit):
            require(face.getlength(character) <= width, 'SUBTITLE_LAYOUT_OVERFLOW', '字幕无法放入当前画幅，请调整正文。')
            if line and face.getlength(line+character) > width:
                lines.append(line); line = ''
            line += character
        lines.append(line)
    require(len(lines) <= 2 and len(lines)*(size*1.3)+2*margin <= output['height'],
            'SUBTITLE_LAYOUT_OVERFLOW', '字幕最多显示两行，请调整正文。')
    return {'text': '\n'.join(lines), 'fontSize': size, 'margin': margin, 'outline': outline,
            'fontFingerprint': style['fontFingerprint'], 'fontFamily': style['fontFamily']}
