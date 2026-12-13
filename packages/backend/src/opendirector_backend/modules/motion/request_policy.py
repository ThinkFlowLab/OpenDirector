"""Reviewed motion-only request controls, frozen before admission on either host."""
from urllib.parse import urlsplit


def request_policy(config=None):
    value=dict(version='motion-request-v2',thinking=None,reasoningEffort=None,
        imageTokens=None,imageEstimateSource=None,maxRequestBytes=48*1024*1024)
    if not config:return value
    url=urlsplit(config['url'])
    if url.scheme!='https' or url.port not in {None,443}:return value
    if config['providerId']=='deepseek' and url.hostname=='api.deepseek.com' and url.path in {'','/v1'}:
        if config['modelName'] in {'deepseek-flash','deepseek-v4-pro'}:
            value.update(thinking='enabled',reasoningEffort='max')
        if config['modelName']=='deepseek-flash':
            value.update(imageTokens=1024,imageEstimateSource='reviewed-deepseek-window-estimate')
    if config['providerId']=='minimax' and url.hostname in {'api.minimax.cn','api.minimax.io'} and url.path=='/v1':
        value['maxRequestBytes']=64*1024*1024
        if config['modelName'] in {'MiniMax-M4','MiniMax-M3.1-Flash','MiniMax-M3'}:
            # Provider guide: default-detail images often cost 1k–3k, up to ~5k.
            # This is an admission reserve, not an exact tokenizer or guarantee.
            value.update(imageTokens=5000,imageEstimateSource='minimax-default-detail-heuristic-5000;reviewed-2026-12-06')
            # Quality-first motion calls retain full reasoning with room for
            # both thinking and the resulting code, in every harness phase.
            if config['modelName'] in {'MiniMax-M4','MiniMax-M3.1-Flash'}:
                value.update(thinking='adaptive',reasoningEffort='max')
            else:value['thinking']='enabled'
    return value
