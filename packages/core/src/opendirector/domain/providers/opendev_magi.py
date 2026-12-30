"""Shared MAGI parameters for Sand AI and OpenDev."""
import ipaddress
from urllib.parse import urlsplit

from . import higgsfield
from ..projects import ProjectError


BASE = 'https://api.openai-next.com'
MODEL = 'magi-2'
PROTOCOL = 'opendev_magi'
PROFILE = 'opendev-magi-2'
SAND_PROTOCOL = 'sandai_magi'
SAND_PROFILE = 'sandai-magi-2'
SAND_BASE = 'https://api.sandai.cn'
SAND_MODEL_25 = 'magi-2-5'
SAND_MODELS = (MODEL, SAND_MODEL_25)
REFERENCE_LIMITS = {'image': 10, 'video': 5, 'audio': 5}
REFERENCE_LIMITS_25 = {'image': 50, 'video': 10, 'audio': 10}
MAX_REFERENCE_URLS = sum(REFERENCE_LIMITS_25.values())
PROMPT_LIMIT = 15000
PROMPT_LIMIT_25 = 20000


def reference_limits(model):
    return REFERENCE_LIMITS_25 if model == SAND_MODEL_25 else REFERENCE_LIMITS


def prompt_limit(model):
    return PROMPT_LIMIT_25 if model == SAND_MODEL_25 else PROMPT_LIMIT


def prompt_error(model):
    if model == SAND_MODEL_25:
        return ProjectError('请填写 MAGI-2.5 提示词，最多 20,000 字。', 422, code='sandai_25_prompt')
    return ProjectError('请填写 MAGI-2 提示词，最多 15,000 字。', 422, code='opendev_magi_prompt')


def validate_model(config):
    sand = config.get('protocol') == SAND_PROTOCOL
    if (config['kind'] != 'video' or config['modelId'] not in (SAND_MODELS if sand else (MODEL,))
            or config['url'].rstrip('/') != (SAND_BASE if sand else BASE)
            or config.get('connectionType', 'api') != 'api'
            or config.get('authMode', 'bearer') != 'bearer'):
        if sand:
            raise ProjectError('请选择 Sand AI MAGI-2 或 MAGI-2.5 及其官方 API 地址。', 422, code='sandai_model')
        raise ProjectError('请选择 OpenDev MAGI-2 及其官方 API 地址。', 422, code='opendev_magi_model')


def public_https_url(url):
    """Check URL syntax without fetching files on behalf of the provider."""
    if not isinstance(url, str) or not url.startswith('https://') or len(url) > 4096:
        return False
    if any(char.isspace() or ord(char) < 32 or char == '\\' for char in url):
        return False
    try:
        parts = urlsplit(url)
        parts.port
        host = (parts.hostname or '').rstrip('.')
    except ValueError:
        return False
    if not host or '@' in parts.netloc or parts.fragment:
        return False
    try:
        address = ipaddress.ip_address(host)
        return address.is_global and not address.is_multicast
    except ValueError:
        return '.' in host and not host.endswith(('.localhost', '.local', '.internal', '.test'))


def sand_frames(mode, references, links):
    media = [(asset, kind, role) for asset, kind, role in references if kind != 'text']
    if mode == 'reference' and all(role == 'reference' for _, _, role in media):
        return {}
    if mode == 'first_frame' and not links and all(kind == 'image' for _, kind, _ in media):
        if not media:
            return {}
        if len(media) == 1 and media[0][2] == 'first_frame':
            return {'first_frame': media[0][0]}
        if len(media) == 2 and {role for _, _, role in media} == {'first_frame', 'last_frame'}:
            return {role: asset for asset, _, role in media}
    raise ProjectError('请提供一张首帧图，可另加一张尾帧图。首尾帧不能混用普通参考素材或链接。', 422, code='sandai_mode')


def validate_sand_counts(kinds, links, model):
    for kind, limit in reference_limits(model).items():
        if kinds.count(kind) + sum(link['kind'] == kind for link in links) > limit:
            if model == SAND_MODEL_25:
                raise ProjectError('MAGI-2.5 最多支持 50 张图片、10 段视频和 10 段音频参考。', 422,
                                   code='sandai_25_reference_count')
            raise ProjectError('MAGI-2 最多支持 10 张图片、5 段视频和 5 段音频参考。', 422,
                               code='higgsfield_reference_count')


def validate_reference_urls(links, model=MODEL):
    if model == SAND_MODEL_25:
        validate_sand_counts([], links, model)
    elif any(sum(link['kind'] == kind for link in links) > limit for kind, limit in REFERENCE_LIMITS.items()):
        raise ProjectError('MAGI-2 最多支持 10 个图片链接、5 个视频链接和 5 个音频链接。', 422,
                           code='opendev_magi_reference_count')
    if any(link['kind'] not in REFERENCE_LIMITS or not public_https_url(link['url']) for link in links):
        raise ProjectError('请输入无需登录即可读取的公网 HTTPS 素材链接。', 422, code='opendev_magi_url')


def parameters(config, intent):
    validate_model(config)
    output = higgsfield.normalize_output(higgsfield.MODEL, config.get('videoCapabilities'), intent)
    links = intent.get('referenceMediaUrls', ())
    validate_reference_urls(links, config['modelId'])
    return {**output, 'referenceMediaUrls': list(links)}
