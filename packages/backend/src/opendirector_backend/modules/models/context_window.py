"""Reviewed provider windows; no network discovery or model-name guessing."""
from urllib.parse import urlsplit

CHAT_OUTPUT_TOKENS=16384


def context_window(config):
    url=urlsplit(config['url'])
    if url.scheme!='https' or url.port not in {None,443}:return None
    if config['providerId']=='deepseek' and url.hostname=='api.deepseek.com' and url.path in {'','/v1'}:
        if config['modelName'] in {'deepseek-flash','deepseek-v4-pro'}:
            return dict(tokens=1000000,source='https://api-docs.deepseek.com/quick_start/pricing/',
                reviewedAt='2026-11-23',counter='deepseek-v4',imageTokens=1024 if config['modelName']=='deepseek-flash' else None)
    if config['providerId']=='minimax' and url.hostname in {'api.minimax.cn','api.minimax.io'} and url.path=='/v1':
        if config['modelName'] in {'MiniMax-M4','MiniMax-M3.1-Flash','MiniMax-M3'}:
            return dict(tokens=1000000,source='https://platform.minimax.cn/docs/api-reference/text-chat-openai',
                reviewedAt='2026-12-06',counter='utf8-upper-bound',imageTokens=None)
    return None


def reviewed_output_limit(config):
    """Verified endpoint/model ceilings, with a conservative unknown fallback.

    This is an available ceiling, never the default chat/assistant allocation.
    Sources: MiniMax text-chat-openai and DeepSeek quick_start/pricing,
    reviewed 2026-12-06. Output includes reasoning and final content.
    """
    if not context_window(config):return CHAT_OUTPUT_TOKENS
    if config['providerId']=='deepseek':return 384*1024
    return 256*1024 if config['modelName']=='MiniMax-M4' else 512*1024
