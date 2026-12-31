"""Headless compositing of retained layer documents.

Image and font resolution are supplied by the caller so that project version
locks and asset authorization remain outside the pixel renderer.
"""
from collections.abc import Callable
from math import ceil, cos, floor, radians, sin
from typing import TYPE_CHECKING
from unicodedata import bidirectional

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

if TYPE_CHECKING:
    from opendirector.domain.creation.assets import AssetRef
    from opendirector.domain.creation.editors import ImageLayer, LayerData


def _mask(layer: "ImageLayer") -> Image.Image:
    width, height = layer.content.width, layer.content.height
    scale = 2 if width * height <= 1_048_576 else 1
    mask = Image.new('L', (width * scale, height * scale), 255)
    draw = ImageDraw.Draw(mask)
    for stroke in layer.mask:
        if any(abs(point.x) > 1_000_000 or abs(point.y) > 1_000_000 for point in stroke.points):
            raise ValueError('Mask coordinates exceed the supported range')
        color = 0 if stroke.mode == 'erase' else 255
        diameter = max(1, round(stroke.size * scale))
        radius = stroke.size * scale / 2
        points = [(point.x * scale, point.y * scale) for point in stroke.points]
        if len(points) > 1:
            draw.line(points, fill=color, width=diameter, joint='curve')
        for x, y in (points[:1] + points[-1:] if len(points) > 1 else points):
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
    if scale != 1:
        mask = mask.resize((width, height), Image.Resampling.LANCZOS)
    return mask


def _text_line(line: str, font: ImageFont.FreeTypeFont, width: int, font_size: float) -> str:
    def too_large(value: str) -> bool:
        left, top, right, bottom = font.getbbox(value, anchor='la')
        return (right - left) * (bottom - top) > 16_777_216 or right - left > 65536

    if not too_large(line):
        return line
    if any(bidirectional(char) in {'R', 'AL', 'AN'} for char in line):
        raise ValueError('Bidirectional text line exceeds the raster limit')
    low, high = 0, len(line)
    while low < high:
        middle = (low + high + 1) // 2
        if font.getlength(line[:middle]) <= width + 2 * font_size:
            low = middle
        else:
            high = middle - 1
    visible = line[:max(1, low)]
    if too_large(visible):
        raise ValueError('Text line exceeds the raster limit')
    return visible


def _content(
    layer: "ImageLayer",
    load_image: Callable[["AssetRef"], Image.Image],
    load_font: Callable[[int], ImageFont.FreeTypeFont] | None,
) -> Image.Image:
    content = layer.content
    size = (content.width, content.height)
    if content.kind == 'image':
        source = load_image(content.asset)
        if source.width * source.height > 16_777_216 or max(source.size) > 8192:
            raise ValueError('Layer source exceeds the pixel limit')
        image = ImageOps.exif_transpose(source).convert('RGBA')
        if image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)
    else:
        image = Image.new('RGBA', size)
        draw = ImageDraw.Draw(image)
        if content.kind == 'rectangle':
            draw.rectangle((0, 0, size[0] - 1, size[1] - 1), fill=content.color)
        elif content.kind == 'text':
            if content.text and load_font is None:
                raise ValueError('Text layers require an explicit font resolver')
            if content.text:
                font = load_font(max(1, round(content.fontSize)))
                for index, line in enumerate(content.text.split('\n')):
                    y = index * content.fontSize * 1.3
                    if y >= size[1] or not line:
                        continue
                    line = _text_line(line, font, size[0], content.fontSize)
                    draw.text((0, y), line, font=font, fill=content.color, anchor='la')
        else:
            raise ValueError('Unsupported layer content')
    if layer.mask:
        image.putalpha(ImageChops.multiply(image.getchannel('A'), _mask(layer)))
    return image


def _place(canvas: Image.Image, layer: "ImageLayer", image: Image.Image) -> None:
    angle = radians(layer.rotation % 360)
    c, s = cos(angle), sin(angle)
    cx, cy = layer.x + layer.width / 2, layer.y + layer.height / 2
    corners = [(cx + x * c - y * s, cy + x * s + y * c)
               for x in (-layer.width / 2, layer.width / 2)
               for y in (-layer.height / 2, layer.height / 2)]
    left = max(0, floor(min(x for x, _ in corners)))
    top = max(0, floor(min(y for _, y in corners)))
    right = min(canvas.width, ceil(max(x for x, _ in corners)))
    bottom = min(canvas.height, ceil(max(y for _, y in corners)))
    if right <= left or bottom <= top:
        return
    sx = image.width / layer.width * (-1 if layer.flipX else 1)
    sy = image.height / layer.height * (-1 if layer.flipY else 1)
    transform = (sx * c, sx * s, sx * ((left - cx) * c + (top - cy) * s) + image.width / 2,
                 -sy * s, sy * c, sy * (-(left - cx) * s + (top - cy) * c) + image.height / 2)
    placed = image.transform((right - left, bottom - top), Image.Transform.AFFINE, transform,
                             resample=Image.Resampling.BICUBIC)
    if layer.opacity != 1:
        placed.putalpha(placed.getchannel('A').point([round(i * layer.opacity) for i in range(256)]))
    canvas.alpha_composite(placed, (left, top))


def render_layers(
    data: "LayerData",
    load_image: Callable[["AssetRef"], Image.Image],
    load_font: Callable[[int], ImageFont.FreeTypeFont] | None = None,
) -> Image.Image:
    """Render validated LayerData in painter order; return an independent RGBA image."""
    if (data.width < 1 or data.height < 1 or max(data.width, data.height) > 8192
            or data.width * data.height > 16_777_216 or len(data.layers) > 40):
        raise ValueError('Layer document exceeds the pixel or layer limit')
    canvas = Image.new('RGBA', (data.width, data.height),
                       (0, 0, 0, 0) if data.background == 'transparent' else data.background)
    for layer in data.layers:
        if not layer.visible or layer.opacity == 0:
            continue
        image = _content(layer, load_image, load_font)
        _place(canvas, layer, image)
    return canvas
