import re
from urllib.parse import urlsplit

from opendirector.domain.projects import ProjectError
from opendirector.domain.rule_facts import SERVICE_VOICE_PATTERN

CANONICAL_URL = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
IMAGE_MODELS = ('qwen-image-3.0-pro', 'qwen-image-3.0', 'qwen-image-2.1-pro', 'qwen-image-2.1-turbo')
AUDIO_MODELS = ('qwen3-tts-flash',)
DEFAULT_VOICE = 'Cherry'
IMAGE_PROMPT_LIMIT = 8000
AUDIO_TEXT_LIMIT = 600
_REGIONS = ('cn-beijing', 'ap-southeast-1', 'ap-northeast-1', 'eu-central-1', 'us-east-1', 'cn-hongkong')
_WORKSPACE_HOST = re.compile(r'(?:llm|ws)-[a-z0-9]{1,59}\.(' + '|'.join(_REGIONS) + r')\.maas\.aliyuncs\.com')
_DASHSCOPE_HOSTS = {'dashscope.aliyuncs.com', 'dashscope-intl.aliyuncs.com'}
_CANONICAL_PATHS = {'', '/compatible-mode/v1', '/api/v1'}
_WORKSPACE_PATHS = _CANONICAL_PATHS | {'/apps/anthropic'}


def native_api_base(url):
    try:
        parsed = urlsplit(url or '')
        hostname = (parsed.hostname or '').lower()
        port = parsed.port
    except ValueError:
        raise ProjectError('请填写阿里云百炼兼容模式 Base URL，并使用 API Key 鉴权。', 422, code='bailian_connection') from None
    canonical = hostname in _DASHSCOPE_HOSTS
    workspace = bool(_WORKSPACE_HOST.fullmatch(hostname))
    host = hostname if canonical or workspace else None
    paths = _WORKSPACE_PATHS if workspace else _CANONICAL_PATHS
    if (parsed.scheme != 'https' or not host or port not in {None, 443}
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path.rstrip('/') not in paths):
        raise ProjectError('请填写阿里云百炼兼容模式 Base URL，并使用 API Key 鉴权。', 422, code='bailian_connection')
    return f'https://{host}/api/v1'


def is_bailian_url(url):
    try:
        native_api_base(url)
    except ProjectError:
        return False
    return True


def validate_image_input(prompt, *, has_images=False):
    if has_images:
        raise ProjectError('阿里云百炼图片生成仅支持文本提示词，请移除参考图片。', 422,
                           code='bailian_image_reference')
    if not isinstance(prompt, str) or not prompt.strip():
        raise ProjectError('请填写阿里云百炼图片生成提示词。', 422, code='bailian_image_prompt')
    if len(prompt) > IMAGE_PROMPT_LIMIT:
        raise ProjectError(f'阿里云百炼图片生成提示词不能超过 {IMAGE_PROMPT_LIMIT} 个字符。', 422,
                           code='bailian_image_prompt')


def validate_speech_input(text, voice=None, *, has_references=False):
    if has_references:
        raise ProjectError('阿里云百炼语音合成不支持参考素材，请填写朗读文本并选择音色。', 422,
                           code='bailian_speech_reference')
    if not isinstance(text, str) or not text.strip():
        raise ProjectError('请填写阿里云百炼语音合成文本。', 422, code='bailian_speech_text')
    if len(text) > AUDIO_TEXT_LIMIT:
        raise ProjectError(f'阿里云百炼单次语音合成文本不能超过 {AUDIO_TEXT_LIMIT} 个字符。', 422,
                           code='bailian_speech_text')
    if voice not in (None, '') and (not isinstance(voice, str) or not re.fullmatch(SERVICE_VOICE_PATTERN, voice)):
        raise ProjectError('请填写有效的阿里云百炼音色名称。', 422, code='bailian_speech_voice')


def validate_connection(kind, config):
    native_api_base(config.get('url'))
    if config.get('authMode', 'bearer') != 'bearer':
        raise ProjectError('阿里云百炼需要使用 API Key 鉴权。', 422, code='bailian_connection')
    model = config.get('modelId')
    if kind == 'image' and model not in IMAGE_MODELS:
        raise ProjectError('请选择支持图片生成的百炼模型。', 422, code='bailian_model')
    if kind == 'audio' and model not in AUDIO_MODELS:
        raise ProjectError('请选择支持语音合成的百炼模型。', 422, code='bailian_model')


def matches(capability, model):
    if capability == 'IG':
        return model in IMAGE_MODELS
    if capability == 'TTS':
        return model in AUDIO_MODELS
    if capability == 'TG':
        return True
    return False
