from opendirector.domain.projects import ProjectError
from opendirector.domain.rule_facts import (
    QWEN_TOKEN_PLAN_HOST,
    QWEN_TOKEN_PLAN_IMAGE_MODELS,
    QWEN_TOKEN_PLAN_MODEL_LIMITS,
    qwen_token_plan_url_parts,
)

CANONICAL_URL = f'https://{QWEN_TOKEN_PLAN_HOST}/compatible-mode/v1'
IMAGE_MODELS = QWEN_TOKEN_PLAN_IMAGE_MODELS
DEFAULT_LIMITS = {'maxImages': 3, 'maxPromptCharacters': 8000}


def model_limits(model_id):
    return QWEN_TOKEN_PLAN_MODEL_LIMITS.get(model_id, DEFAULT_LIMITS)


def max_images(model_id):
    return model_limits(model_id)['maxImages']


def max_prompt_characters(model_id):
    return model_limits(model_id)['maxPromptCharacters']


def _api_base(url, suffix):
    parts = qwen_token_plan_url_parts(url)
    if parts is None:
        raise ProjectError(
            '请填写通义千问 Token Plan 接口地址，并使用 API Key 鉴权。',
            422,
            code='qwen_token_plan_connection',
        )
    return f'https://{parts["host"]}/{suffix}'


def native_api_base(url):
    return _api_base(url, 'api/v1')


def compatible_api_base(url):
    parts = qwen_token_plan_url_parts(url)
    return f'https://{parts["host"]}/compatible-mode/v1' if parts else url


def is_qwen_token_plan_url(url):
    return qwen_token_plan_url_parts(url) is not None


def validate_image_input(prompt, *, image_count=0, model_id=None, allow_blank=False):
    limits = model_limits(model_id)
    image_limit = limits['maxImages']
    prompt_limit = limits['maxPromptCharacters']
    if image_count > image_limit:
        raise ProjectError(
            f'当前通义千问 Token Plan 模型最多支持 {image_limit} 张参考图片。',
            422,
            code='qwen_token_plan_image_reference',
        )
    if not isinstance(prompt, str) or (not allow_blank and not prompt.strip()):
        raise ProjectError('请填写通义千问 Token Plan 图片生成提示词。', 422, code='qwen_token_plan_image_prompt')
    if len(prompt) > prompt_limit:
        raise ProjectError(
            f'当前通义千问 Token Plan 模型提示词不能超过 {prompt_limit} 个字符。',
            422,
            code='qwen_token_plan_image_prompt',
        )


def validate_connection(kind, config):
    native_api_base(config.get('url'))
    if config.get('authMode', 'bearer') != 'bearer':
        raise ProjectError(
            '通义千问 Token Plan 需要使用 API Key 鉴权。',
            422,
            code='qwen_token_plan_connection',
        )
    model = config.get('modelId')
    if kind == 'image' and model not in IMAGE_MODELS:
        raise ProjectError(
            '请选择支持图片生成的通义千问 Token Plan 模型。',
            422,
            code='qwen_token_plan_model',
        )
