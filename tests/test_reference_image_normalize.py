"""Reference images outside a service's edge range are scaled, not rejected."""
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

from PIL import Image
import pytest

from opendirector.domain.input_rules import input_rules
from opendirector.domain.projects import ProjectError
from opendirector.integrations.reference_inputs import generation_references
from opendirector.media.image_normalize import NormalizedReference, normalize_reference_image, plan_resize

pytestmark = pytest.mark.cpu

EDGES = {'min': 256, 'max': 5760}
OMNI = {'kind': 'video', 'protocol': 'vllm_omni', 'url': 'http://localhost:8096/v1',
        'modelId': 'MiniMax-H3-Ref2VA-BF16-Turbo8', 'videoAdapter': 'minimax_h3',
        'apiKey': 'private', 'authMode': 'bearer'}


def picture(width, height, color=(90, 120, 160), mode='RGB'):
    buffer = BytesIO()
    Image.new(mode, (width, height), color).save(buffer, 'PNG')
    return buffer.getvalue()


def test_both_h3_adapters_declare_the_gateway_edge_range():
    assert input_rules(OMNI)['referenceImageEdges'] == EDGES
    assert input_rules({**OMNI, 'videoAdapter': 'fasth3'})['referenceImageEdges'] == EDGES


def test_images_inside_the_range_are_transmitted_untouched():
    assert plan_resize(1664, 2496, EDGES) is None
    assert plan_resize(5760, 5760, EDGES) is None
    data = picture(1664, 2496)
    assert normalize_reference_image(data, 'image/png', 1664, 2496, EDGES, max_bytes=30 << 20) is None


def test_the_longest_edge_is_scaled_to_the_ceiling_and_the_ratio_kept():
    width, height = plan_resize(6336, 2688, EDGES)
    assert width == 5760
    assert height <= 5760 and height >= 256
    assert abs(width / height - 6336 / 2688) < 0.01


def test_an_odd_ceiling_is_never_exceeded():
    width, height = plan_resize(6336, 2688, {'min': 256, 'max': 5761})
    assert max(width, height) <= 5761


def test_images_below_the_floor_are_refused_instead_of_enlarged():
    with pytest.raises(ProjectError, match='下限'):
        plan_resize(200, 150, EDGES)


def test_extreme_ratios_are_refused_when_the_short_edge_cannot_survive():
    # 600 ≥ floor, but scaling the 20000 edge down to 5760 leaves 173.
    with pytest.raises(ProjectError, match='狭长'):
        plan_resize(20000, 600, EDGES)


def test_normalizing_scales_the_picture_and_reports_the_new_size():
    data = picture(6336, 2688)
    normalised = normalize_reference_image(data, 'image/png', 6336, 2688, EDGES, max_bytes=30 << 20)
    assert isinstance(normalised, NormalizedReference)
    assert (normalised.width, normalised.height) == (5760, 2444)
    with Image.open(BytesIO(normalised.data)) as image:
        assert image.size == (normalised.width, normalised.height)
    assert len(normalised.data) <= 30 << 20


def test_transparency_survives_normalisation():
    data = picture(6336, 2688, (10, 20, 30, 128), mode='RGBA')
    normalised = normalize_reference_image(data, 'image/png', 6336, 2688, EDGES, max_bytes=30 << 20)
    assert normalised.mime == 'image/png'
    with Image.open(BytesIO(normalised.data)) as image:
        assert image.mode == 'RGBA'
        assert image.getchannel('A').getextrema()[0] < 255


def photo_like(size=1600):
    """A smooth gradient with a few shapes: compressible like a real photograph."""
    import math
    image = Image.new('RGB', (size, size))
    pixels = image.load()
    for y in range(size):
        for x in range(size):
            pixels[x, y] = (int(120 + 80 * math.sin(x / 90)), int(110 + 70 * math.cos(y / 110)),
                            int(140 + 60 * math.sin((x + y) / 160)))
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    for index in range(8):
        draw.ellipse((100 + index * 160, 300 + index * 90, 260 + index * 160, 460 + index * 90),
                     outline=(240, 240, 240), width=6)
    buffer = BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def test_an_image_over_the_byte_budget_is_shrunk_until_it_fits():
    data = photo_like()
    budget = 60_000

    tightened = normalize_reference_image(data, 'image/png', 1600, 1600, EDGES, max_bytes=budget)
    assert tightened is not None and len(tightened.data) <= budget
    assert max(tightened.width, tightened.height) < 1600  # it had to shrink
    assert min(tightened.width, tightened.height) >= EDGES['min']


def store_with(data, meta):
    assets = {meta['id']: (data, meta)}
    return SimpleNamespace(asset=lambda owner, key: assets[key])


def task_for(asset_id):
    return {'kind': 'video', 'projectId': 'owner', 'prompt': '让画面里的角色动起来',
            'referenceIds': [asset_id], 'videoMode': 'reference', 'parameters': {}}


def meta_for(width, height, name='参考图.png'):
    return {'id': str(uuid4()), 'name': name, 'kind': 'image', 'type': 'image/png',
            'fingerprint': 'fixture', 'width': width, 'height': height}


def test_an_oversized_reference_is_scaled_and_recorded_on_the_job():
    data = picture(6336, 2688)
    meta = meta_for(6336, 2688)
    prepared = generation_references(store_with(data, meta), task_for(meta['id']), OMNI)

    assert prepared['adjustments'] == [{
        'assetId': meta['id'], 'name': '参考图.png', 'from': '6336×2688', 'to': '5760×2444',
        'reason': 'reference_image_edges'}]
    assert prepared['manifest'][0]['adjustment'] == '6336×2688 → 5760×2444'
    uri = prepared['images'][0]
    assert uri.startswith('data:image/')
    with Image.open(BytesIO(__import__('base64').b64decode(uri.split(',', 1)[1]))) as image:
        assert max(image.size) <= 5760


def test_a_reference_inside_the_range_is_sent_verbatim():
    data = picture(1664, 2496)
    meta = meta_for(1664, 2496)
    prepared = generation_references(store_with(data, meta), task_for(meta['id']), OMNI)
    assert prepared['adjustments'] == []
    assert 'adjustment' not in prepared['manifest'][0]
    assert prepared['images'][0].endswith(__import__('base64').b64encode(data).decode())
