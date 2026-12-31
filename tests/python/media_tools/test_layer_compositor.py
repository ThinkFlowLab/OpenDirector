from uuid import UUID

import pytest
from PIL import Image, ImageFont

from opendirector.domain.creation.editors import LayerData
from opendirector.media.layer_compositor import render_layers


pytestmark = [pytest.mark.cpu, pytest.mark.ready]

ASSET = dict(assetId=str(UUID(int=1)), revision=1, fingerprint='sha256:' + 'a' * 64, kind='image')


def layer(content, **changes):
    return dict(id='layer', name='Layer', width=float(content['width']), height=float(content['height']),
                content=content, **changes)


def rectangle(color, width=8, height=8, **changes):
    return layer(dict(kind='rectangle', width=width, height=height, color=color), **changes)


def data(layers, width=8, height=8, background='transparent'):
    for index, item in enumerate(layers):
        item['id'] = str(index)
    return LayerData.model_validate(dict(width=width, height=height, background=background, layers=layers))


def no_image(_):
    raise AssertionError('Unexpected image resolution')


def test_painter_order_opacity_and_source_alpha():
    image = Image.new('RGBA', (8, 8), (255, 0, 0, 128))
    asset = layer(dict(kind='image', width=8, height=8, asset=ASSET), opacity=.5)
    result = render_layers(data([rectangle('#0000ff'), asset]), lambda _: image)
    assert result.getpixel((4, 4)) == (64, 0, 191, 255)
    assert image.getpixel((4, 4)) == (255, 0, 0, 128)


def test_mask_erase_restore_in_content_coordinates():
    masked = rectangle('#ff0000', mask=[
        dict(mode='erase', size=5., points=[dict(x=4., y=4.)]),
        dict(mode='restore', size=2., points=[dict(x=4., y=4.)]),
    ])
    result = render_layers(data([masked]), no_image)
    assert result.getpixel((4, 4))[3] > 200
    assert result.getpixel((6, 4))[3] < 80
    assert result.getpixel((0, 0)) == (255, 0, 0, 255)


@pytest.mark.parametrize('flip_x,rotation,expected', [
    (False, 0., [(255, 0, 0, 255), (0, 0, 255, 255)]),
    (True, 0., [(0, 0, 255, 255), (255, 0, 0, 255)]),
    (False, 180., [(0, 0, 255, 255), (255, 0, 0, 255)]),
])
def test_image_center_transform_and_flip(flip_x, rotation, expected):
    image = Image.new('RGBA', (4, 4), 'red')
    image.paste('blue', (2, 0, 4, 4))
    entry = layer(dict(kind='image', width=4, height=4, asset=ASSET),
                  flipX=flip_x, rotation=rotation)
    result = render_layers(data([entry], width=4, height=4), lambda _: image)
    assert [result.getpixel((x, 2)) for x in (0, 3)] == expected


def test_rotation_scaling_clipping_and_hidden_assets():
    visible = rectangle('#00ff00', width=4, height=2, x=-1., y=1., rotation=90.)
    hidden = layer(dict(kind='image', width=8, height=8, asset=ASSET), visible=False)
    result = render_layers(data([visible, hidden]), no_image)
    assert result.getpixel((1, 2)) == (0, 255, 0, 255)
    assert result.getpixel((7, 7)) == (0, 0, 0, 0)


def test_text_requires_explicit_font_and_renders_multiline():
    entry = layer(dict(kind='text', width=100, height=70, text='Hello\nWorld',
                       color='#ffffff', fontSize=16.))
    document = data([entry], width=100, height=70)
    with pytest.raises(ValueError, match='font resolver'):
        render_layers(document, no_image)
    result = render_layers(document, no_image, lambda size: ImageFont.load_default(size=size))
    alpha = result.getchannel('A')
    assert alpha.crop((0, 0, 100, 20)).getbbox()
    assert alpha.crop((0, 21, 100, 45)).getbbox()


def test_decoded_image_limit_and_transparent_background():
    entry = layer(dict(kind='image', width=1, height=1, asset=ASSET))
    document = data([entry])
    with pytest.raises(ValueError, match='pixel limit'):
        render_layers(document, lambda _: Image.new('L', (8193, 1)))
    assert render_layers(data([], background='#112233'), no_image).getpixel((1, 1)) == (17, 34, 51, 255)

def test_source_exif_orientation_precedes_content_resize():
    image = Image.new('RGB', (2, 1), 'red')
    image.putpixel((1, 0), (0, 0, 255))
    image.getexif()[274] = 6
    entry = layer(dict(kind='image', width=1, height=2, asset=ASSET))
    result = render_layers(data([entry], width=1, height=2), lambda _: image)
    assert result.getpixel((0, 0)) == (255, 0, 0, 255)
    assert result.getpixel((0, 1)) == (0, 0, 255, 255)


def test_scaled_layer_and_rounded_stroke_follow_content_coordinates():
    entry = rectangle('#ff0000', width=4, height=4, x=2., y=2.,
                      mask=[dict(mode='erase', size=2., points=[dict(x=1., y=2.), dict(x=3., y=2.)])])
    entry['width'] = entry['height'] = 8.
    result = render_layers(data([entry], width=12, height=12), no_image)
    assert result.getpixel((0, 0))[3] == 0
    assert result.getpixel((3, 3))[3] > 200
    assert result.getpixel((6, 6))[3] < 50


def test_text_raster_limit_is_checked_before_drawing():
    class OversizedFont:
        def getbbox(self, text, anchor):
            return (0, 0, 100000, 1000)

        def getlength(self, text):
            return 100000

    entry = layer(dict(kind='text', width=8, height=8, text='Text', color='#ffffff', fontSize=16.))
    with pytest.raises(ValueError, match='raster limit'):
        render_layers(data([entry]), no_image, lambda _: OversizedFont())


def test_long_text_renders_visible_prefix_without_allocating_full_line():
    entry = layer(dict(kind='text', width=64, height=80, text='a' * 10000,
                       color='#ffffff', fontSize=64.))
    result = render_layers(data([entry], width=64, height=80), no_image,
                           lambda size: ImageFont.load_default(size=size))
    assert result.getchannel('A').getbbox()


def test_extreme_mask_coordinates_are_rejected_before_pillow_draw():
    entry = rectangle('#ff0000', mask=[
        dict(mode='erase', size=2., points=[dict(x=-1e20, y=4.), dict(x=1e20, y=4.)]),
    ])
    with pytest.raises(ValueError, match='coordinates'):
        render_layers(data([entry]), no_image)
