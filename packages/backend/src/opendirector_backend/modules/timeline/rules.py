"""Authoritative timeline time, source, subtitle and edit capability rules."""
from copy import deepcopy
from fractions import Fraction
from math import ceil
import math
import unicodedata

import regex
from opendirector_contracts import ContractError

TICKS = 35_280_000
FPS = 30
FRAME = TICKS // FPS
SAMPLE = TICKS // 48_000
DEFAULT_DURATION = 3 * TICKS
MAX_AUDIO_TRACKS = 3
MAX_CHARACTERS = 60
MAX_DIMENSION = 8192
MAX_PIXELS = 33_554_432
MAX_INTEGER = 9_007_199_254_740_991


def require(condition, code, message):
    if not condition:
        raise ContractError(code, message)


def ticks(value):
    require(isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_INTEGER,
            'INVALID_TIMELINE_TIME', '时间必须为合法的非负整数刻度。')
    return value


def normalize_text(text):
    text = unicodedata.normalize('NFC', text.replace('\r\n', '\n').replace('\r', '\n'))
    require(bool(text.strip()), 'SUBTITLE_EMPTY', '字幕正文不能为空。')
    require(not any(unicodedata.category(c) == 'Cc' and c != '\n' for c in text),
            'SUBTITLE_INVALID_TEXT', '字幕包含不支持的控制字符。')
    # Line breaks affect layout, not visible-character count. Spaces count.
    count = len(regex.findall(r'\X', text.replace('\n', '')))
    require(count <= MAX_CHARACTERS, 'SUBTITLE_TOO_LONG',
            f'当前正文共 {count} 个字符，单条字幕最多 {MAX_CHARACTERS} 个字符，请缩短或分段后再添加。')
    require(len(text.split('\n')) <= 2, 'SUBTITLE_LAYOUT_OVERFLOW', '字幕最多显示两行，请调整正文。')
    return text


def source_ticks(metadata):
    d = metadata.get('duration')
    require(d is not None, 'MEDIA_DURATION_MISSING', '素材缺少有效时长。')
    return Fraction(d['ticks'] * TICKS, d['ticksPerSecond'])


def media_span(clip, metadata, *, audio=False):
    start, end = ticks(clip['sourceIn']), ticks(clip['sourceOut'])
    require(start < end <= source_ticks(metadata), 'SOURCE_OUT_OF_BOUNDS', '裁切区间超出源素材范围。')
    require(clip.get('speed', {'numerator': 1, 'denominator': 1}) == {'numerator': 1, 'denominator': 1},
            'TIMELINE_SPEED_UNSUPPORTED', '首期时间线不支持变速。')
    span = end - start
    quantum = SAMPLE if audio else FRAME
    require(span >= quantum, 'TIMELINE_TOO_SHORT', '保留区间不足一个有效播放单位。')
    return ceil(Fraction(span, quantum)) * quantum


def output_size(metadata):
    w, h = metadata['width'], metadata['height']
    ratio = metadata.get('displayAspectRatio')
    if ratio:
        dar = Fraction(ratio['numerator'], ratio['denominator'])
        if w != h and dar == Fraction(h, w):
            w, h = h, w
        else:
            w = max(1, round(h * dar))
    # H.264 yuv420p dimensions: pad at most one pixel; never rescale to a new preset.
    w, h = int(w + w % 2), int(h + h % 2)
    require(2 <= w <= MAX_DIMENSION and 2 <= h <= MAX_DIMENSION and w * h <= MAX_PIXELS,
            'TIMELINE_OUTPUT_UNSUPPORTED', '成片尺寸超出当前渲染范围，请调整首个画面素材。')
    return {'width': w, 'height': h}


def default_output():
    return {'width': 1920, 'height': 1080, 'frameRate': {'numerator': FPS, 'denominator': 1},
            'audioSampleRate': 48000, 'backgroundColor': '#000000'}


def reconcile_output(data, assets):
    result = deepcopy(data)
    first = next((c for c in data['visualTrack']['clips'] if 'asset' in c), None)
    if first:
        result['output'].update(output_size(assets[first['asset']['assetId']]['metadata']))
        result['outputInitialized'] = True
    elif not result['outputInitialized'] and data['motionTrack']['clips']:
        clip = data['motionTrack']['clips'][0]
        result['output'].update(output_size(assets[clip['asset']['assetId']]['metadata']))
        result['outputInitialized'] = True
    return result


def motion_span(clip, metadata):
    start, source_in, source_out = (ticks(clip[k]) for k in ('start', 'sourceIn', 'sourceOut'))
    require(all(v % FRAME == 0 for v in (start, source_in, source_out)),
            'TIMELINE_TIME_ALIGNMENT', '动效时间须对齐完整输出帧。')
    require(source_in < source_out <= source_ticks(metadata),
            'SOURCE_OUT_OF_BOUNDS', '裁切区间超出源分镜范围。')
    ticks(start + source_out - source_in)
    return source_out - source_in


def validate_motion_transform(transform):
    for key, low, high in [('x', -1000000, 1000000), ('y', -1000000, 1000000), ('scale', .01, 100)]:
        value = transform[key]
        require(isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and low <= value <= high,
                'TIMELINE_TRANSFORM_RANGE', '动效位置或缩放超出有效范围。')


def fit_motion(output, metadata):
    scale = min(output['width'] / metadata['width'], output['height'] / metadata['height'])
    transform = {'x': (output['width'] - metadata['width'] * scale) / 2,
                 'y': (output['height'] - metadata['height'] * scale) / 2, 'scale': scale}
    validate_motion_transform(transform)
    return transform


def motion_placement(width, height, transform):
    """Nearest logical pixel, ties upward; also used by the shared web preview."""
    return {'x': math.floor(transform['x'] + .5), 'y': math.floor(transform['y'] + .5),
            'width': max(1, math.floor(width * transform['scale'] + .5)),
            'height': max(1, math.floor(height * transform['scale'] + .5))}


def motion_frame(clip, tick):
    """Half-open timeline interval; no clamping or independent playback clock."""
    local = clip['sourceIn'] + ticks(tick) - clip['start']
    return local // FRAME if clip['sourceIn'] <= local < clip['sourceOut'] else None


def edit_interval(kind, start, end, position, operation):
    start, end, position = ticks(start), ticks(end), ticks(position)
    require(start < position < end, 'PLAYHEAD_OUTSIDE_CLIP', '请将播放头放在选中片段内部。')
    require(operation in {'split', 'trim_left', 'trim_right'}, 'TIMELINE_OPERATION_UNSUPPORTED', '不支持该操作。')
    require(not (operation == 'split' and kind not in {'video', 'audio', 'motion'}),
            'TIMELINE_SPLIT_UNSUPPORTED', '图片和字幕暂不支持分割。')
    quantum = SAMPLE if kind == 'audio' else FRAME
    require((position - start) % quantum == 0, 'TIMELINE_TIME_ALIGNMENT', '操作位置未对齐有效播放单位。')
    left, right = position - start, end - position
    valid = (left >= quantum and right >= quantum) if operation == 'split' else (right if operation == 'trim_left' else left) >= quantum
    require(valid, 'TIMELINE_TOO_SHORT', '操作后的片段不足一个有效播放单位。')
    return left, right


def validate_source(node, asset):
    require(node['kind'] in {'text', 'image', 'video', 'audio', 'motion'}, 'TIMELINE_SOURCE_KIND', '时间线不能作为上游节点。')
    require(asset is not None and asset['kind'] == node['kind'], 'TIMELINE_SOURCE_UNAVAILABLE', '来源尚无可用的正式内容。')


def capabilities():
    return {'ticksPerSecond': TICKS, 'frameRate': FPS, 'defaultDuration': DEFAULT_DURATION,
            'maxAudioTracks': MAX_AUDIO_TRACKS, 'maxSubtitleCharacters': MAX_CHARACTERS, 'maxSubtitleLines': 2,
            'splitKinds': ['video', 'audio', 'motion'], 'sourceKinds': ['text', 'image', 'video', 'audio', 'motion'],
            'maxDimension': MAX_DIMENSION, 'maxPixels': MAX_PIXELS,
            'minimumTicks': {'image': FRAME, 'video': FRAME, 'audio': SAMPLE, 'text': FRAME, 'motion': FRAME}}
