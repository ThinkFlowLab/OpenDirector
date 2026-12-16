"""Stable generation sources backed by supported native Harness capabilities."""

from uuid import NAMESPACE_URL, uuid5


HARNESS_PROTOCOL = 'harness_cli'
HARNESS_TURN_TIMEOUT_SECONDS = 240
HARNESS_REQUESTABLE = ('agent', 'image', 'video', 'audio')
HARNESS_CAPABILITIES = {
    'codex': ('agent', 'image'), 'claude': ('agent',), 'opencode': (), 'deepseek': (),
    'jiuwenswarm': (), 'pi': (), 'antigravity': (),
}


def codex_accepts_images(model: dict) -> bool:
    return 'image' in (model.get('inputModalities') or ())


def harness_config(runtime: str, kind: str, *, codex_images: bool = False) -> dict:
    url = f'harness://{runtime}'
    return dict(
        id=str(uuid5(NAMESPACE_URL, f'opendirector:{url}:{kind}')),
        kind=kind, modelId=f'{runtime}-{kind}', url=url, protocol=HARNESS_PROTOCOL,
        connectionType='harness', authMode='none', apiKey='', proxyMode='system',
        videoAdapter='auto', videoCapabilities=None,
        inputModalities=['text', 'image'] if runtime == 'codex' and codex_images else ['text'],
    )


def harness_runtime(url: str) -> str:
    return url.removeprefix('harness://') if url.startswith('harness://') else ''
