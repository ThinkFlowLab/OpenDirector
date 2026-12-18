"""ImagineArt image and video models behind one API key.

The public catalog (GET https://api.imagine.art/v1/models) declares
``imagineart-2.0`` / ``imagineart-2.0-edit`` for images and three
Seedance 2.5 wire models for video: text, first/last frames and
reference media are separate model IDs there, so the mode picks the ID.
Only catalog fields may be sent; anything else is rejected upstream.
"""
from ..projects import ProjectError


BASE = 'https://api.imagine.art/v1'
PROTOCOL = 'imagineart'
IMAGE_MODEL = 'imagineart-2.0'
IMAGE_EDIT_MODEL = 'imagineart-2.0-edit'
IMAGE_PROFILE = 'imagineart-image'
VIDEO_MODEL = 'seedance-2.5'
VIDEO_FRAMES_MODEL = 'seedance-2.5-frames'
VIDEO_REFERENCES_MODEL = 'seedance-2.5-references'
VIDEO_PROFILE = 'imagineart-seedance-2.5'
IMAGE_RATIOS = ('1:1', '16:9', '9:16', '4:3', '3:4', '3:2', '2:3', '21:9', '4:5', '5:4')
VIDEO_RATIOS = ('16:9', '9:16', '1:1', '4:3', '3:4', '21:9')
RESOLUTIONS = ('480P', '720P', '1080P')
PROMPT_CHARACTERS = 2000
IMAGE_BYTES = 30 * 1024 * 1024
AUDIO_BYTES = 15 * 1024 * 1024
IMAGE_TYPES = frozenset({'image/jpeg', 'image/png', 'image/webp', 'image/gif'})
AUDIO_TYPES = frozenset({'audio/wav', 'audio/x-wav', 'audio/mpeg', 'audio/mp3'})


def validate_model(config):
    kind = config.get('kind')
    expected = IMAGE_MODEL if kind == 'image' else VIDEO_MODEL if kind == 'video' else None
    if (expected is None or config.get('modelId') != expected
            or config.get('url', '').rstrip('/') != BASE
            or config.get('connectionType', 'api') != 'api'
            or config.get('authMode', 'bearer') != 'bearer'):
        raise ProjectError('请选择 ImagineArt 支持的图片或视频模型和官方 API 地址。', 422,
                           code='imagineart_model')


def capabilities():
    return {'outputs': [{'resolution': label, 'durations': list(range(4, 31))}
                        for label in RESOLUTIONS],
            'defaultResolution': '720P', 'defaultDuration': 5, 'dimensionStep': 2}


def validate_outputs(capabilities):
    if any(item['resolution'] not in RESOLUTIONS
           or any(second not in range(4, 31) for second in item['durations'])
           or item.get('width') is not None or item.get('height') is not None
           for item in capabilities['outputs']):
        raise ProjectError('Seedance 2.5 支持 480P、720P、1080P 和 4–30 秒整数时长。', 422,
                           code='imagineart_output')


def parameters(config, intent, mode, has_media):
    """Frozen video parameters; the wire model follows the mode."""
    validate_model({**config, 'kind': 'video'})
    declared = config.get('videoCapabilities') or capabilities()
    validate_outputs(declared)
    seconds = intent.get('durationSeconds')
    if seconds is None:
        seconds = declared['defaultDuration']
    resolution = intent.get('resolution', 'auto')
    if resolution == 'auto':
        eligible = [item['resolution'] for item in declared['outputs'] if seconds in item['durations']]
        preferred = declared.get('defaultResolution')
        resolution = preferred if preferred in eligible else '720P' if '720P' in eligible else next(iter(eligible), None)
    if (isinstance(seconds, bool) or not isinstance(seconds, (int, float))
            or not any(item['resolution'] == resolution and seconds in item['durations']
                       for item in declared['outputs'])):
        raise ProjectError('Seedance 2.5 支持 480P、720P、1080P 和 4–30 秒整数时长。', 422,
                           code='imagineart_output')
    audio = intent.get('generateAudio', True)
    if mode == 'reference':
        if not has_media:
            raise ProjectError('素材参考模式需要至少一张图片或一段音频。', 422, code='imagineart_references')
        ratio = intent.get('aspectRatio') or '16:9'
        if ratio not in VIDEO_RATIOS or not isinstance(audio, bool):
            raise ProjectError('请选择 Seedance 2.5 支持的画幅比例和音频选项。', 422,
                               code='imagineart_parameters')
        return {'model': VIDEO_REFERENCES_MODEL, 'duration': int(seconds),
                'resolution': resolution, 'ratio': ratio, 'generate_audio': audio}
    if mode != 'first_frame':
        raise ProjectError('Seedance 2.5 支持文生视频、首尾帧和素材参考模式。', 422,
                           code='imagineart_mode')
    # Text and frame requests have no audio switch in the catalog; they
    # always carry generated audio, so an explicit off cannot be honored.
    if audio is not True:
        raise ProjectError('Seedance 2.5 仅在素材参考模式支持关闭生成音频。', 422,
                           code='imagineart_parameters')
    if has_media:
        # The frames model fixes the ratio to the first frame.
        return {'model': VIDEO_FRAMES_MODEL, 'duration': int(seconds), 'resolution': resolution}
    ratio = intent.get('aspectRatio') or '16:9'
    if ratio not in VIDEO_RATIOS:
        raise ProjectError('请选择 Seedance 2.5 支持的画幅比例。', 422, code='imagineart_parameters')
    return {'model': VIDEO_MODEL, 'duration': int(seconds),
            'resolution': resolution, 'ratio': ratio}


def image_parameters(config, intent, has_images):
    """Frozen image parameters; references switch to the edit model."""
    validate_model({**config, 'kind': 'image'})
    # size records the published 2K output tier for the job execution;
    # the wire request itself only carries the ratio.
    result = {'model': IMAGE_EDIT_MODEL if has_images else IMAGE_MODEL, 'size': '2K'}
    ratio = intent.get('aspectRatio')
    if ratio is None:
        if has_images:
            result['aspect_ratio'] = 'auto'
        return result
    if ratio not in IMAGE_RATIOS:
        raise ProjectError('请选择 ImagineArt 2.0 支持的画幅比例。', 422, code='imagineart_parameters')
    result['aspect_ratio'] = ratio
    return result
