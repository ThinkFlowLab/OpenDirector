"""Shared text-model media declarations, transport support and validation."""
from urllib.parse import urlsplit
from ...kernel.commands import Rejection

MIB=1024*1024
IMAGES={'image/png','image/jpeg','image/webp','image/gif'}


def model_inputs(config):
    discovered=config.get('discoveredInputKinds')
    if discovered is not None:return list(discovered)
    # Only apply official declarations to the corresponding official endpoint.
    url=urlsplit(config['url'])
    if url.scheme!='https' or url.port not in {None,443}:return None
    if config['providerId']=='deepseek' and url.hostname=='api.deepseek.com' and url.path in {'','/v1'}:
        if config['modelName'] in {'deepseek-flash','deepseek-v4-flash-vision-exp'}:return ['text','image']
        if config['modelName']=='deepseek-v4-pro':return ['text']
    if config['providerId']=='minimax' and url.hostname in {'api.minimax.cn','api.minimax.io'} and url.path=='/v1':
        # Official OpenAI SDK / Multimodal Input guide, reviewed 2026-12-06:
        # https://platform.minimax.io/docs/api-reference/text-openai-api.md
        if config['modelName'] in {'MiniMax-M4','MiniMax-M3.1-Flash','MiniMax-M3'}:return ['text','image','video']
    return None


def validate_content(config,inputs):
    provider=config['providerId'];total=0
    for row in inputs:
        kind=row['asset']['kind'];meta=row['metadata'];size=meta['sizeBytes'];mime=meta['mimeType']
        title=row['sourceTrace']['title']
        if kind not in {'text','image','video'} or kind=='image' and mime not in IMAGES or kind=='video' and mime!='video/mp4':
            raise Rejection('MODEL_INPUT_FORMAT_UNSUPPORTED',f'当前接入不支持参考「{title}」的文件格式，请转换后重试。')
        limit=(10*MIB if provider=='minimax' else 32*MIB) if kind=='image' else 50*MIB if kind=='video' else 2*MIB
        if size>limit:raise Rejection('MODEL_INPUT_TOO_LARGE',f'参考「{title}」超过当前接入的单文件限制，请缩小文件后重试。')
        total+=size if kind=='text' else ((size+2)//3)*4
    if total>(60 if provider=='minimax' else 44)*MIB:
        raise Rejection('MODEL_INPUT_TOO_LARGE','参考内容超过当前接入的请求大小限制，请减少参考或缩小文件。')


MEDIA_KINDS=('image','video','audio')

def media_capabilities(config):
    known=model_inputs(config) if config['kind']=='text' else None
    # A model declaration is not proof that this transport can submit it.
    implemented={'image','video'} if config['providerId']=='minimax' else {'image'} if config['providerId']=='deepseek' else set()
    if config['kind']!='text':implemented=set()
    result={}
    for kind in MEDIA_KINDS:
        model='unknown' if known is None else 'verified' if kind in known else 'unsupported'
        adapter=kind in implemented
        status=model if adapter else 'unsupported'
        result[kind]=dict(model=model,adapter=adapter,status=status,
            scope='visual' if status!='unsupported' and kind in {'image','video'} else 'none')
    return result


def accepts_media(config,kind):
    return kind in MEDIA_KINDS and media_capabilities(config)[kind]['status']!='unsupported'


def media_block(snapshot,raw):
    import base64
    kind=snapshot['contentAccess']
    if kind not in {'image','video'}:
        raise Rejection('MODEL_INPUT_UNSUPPORTED','当前接入尚未实现该类型的媒体提交。')
    key='image_url' if kind=='image' else 'video_url'
    return dict(type=key,**{key:dict(url='data:'+snapshot['metadata']['mimeType']+';base64,'+base64.b64encode(raw).decode('ascii'))})
