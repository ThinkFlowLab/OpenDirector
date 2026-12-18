"""ImagineArt image and video generations through one asynchronous API.

Both modalities submit, then poll ``GET /generations/{id}/status``.
Reference media are local assets while the API only accepts public HTTPS
URLs, so each reference is parked in ImagineArt asset storage first and
the processed URL is what gets sent. Output URLs are signed and expire,
so results are downloaded into the project right away.
"""
import asyncio
from io import BytesIO
import json
import re
from urllib.parse import quote, urlsplit

import httpx
from PIL import Image, UnidentifiedImageError

from opendirector.domain.input_rules import input_rules
from opendirector.domain.projects import ProjectError
from opendirector.domain.providers.imagineart import (
    AUDIO_BYTES, AUDIO_TYPES, BASE, IMAGE_BYTES, IMAGE_EDIT_MODEL,
    IMAGE_TYPES, PROMPT_CHARACTERS, VIDEO_FRAMES_MODEL,
    VIDEO_REFERENCES_MODEL, image_parameters, parameters, validate_model,
)
from opendirector.domain.references import project_content
from opendirector.integrations.downloads import PendingDownload, download_client
from opendirector.integrations.generation_errors import checked, protocol_failure, provider_failure, transport_failure
from opendirector.integrations.http_settings import MODEL_HTTP_HOOKS, public_target, trust_environment
from opendirector.integrations.reference_inputs import image_type, references, reference_text
from opendirector.integrations.volcengine import VolcengineGeneration
from opendirector.media.probe import require_ffprobe


def _credentials(config):
    key = config.get('apiKey', '')
    if not isinstance(key, str) or not key or any(char.isspace() for char in key):
        raise ProjectError('请填写 ImagineArt API Key。', 422, code='imagineart_key')
    return (key,)


def _https_url(url, stage):
    if not isinstance(url, str) or len(url) > 16384:
        raise protocol_failure(stage)
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise protocol_failure(stage)
    parsed.port
    return url


def _generation_id(value, secrets, stage):
    identity = value.get('id') if isinstance(value, dict) else None
    if (not isinstance(identity, str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}', identity)
            or any(secret and secret in identity for secret in secrets)):
        raise protocol_failure(stage)
    return identity


class ImagineArtGeneration(VolcengineGeneration):
    def validate(self, kind, config):
        validate_model({**config, 'kind': kind})
        _credentials(config)
        if kind == 'video':
            require_ffprobe()

    def prepare_inputs(self, project_id, task, config, *, complete=True):
        self.validate(task['kind'], config)
        rules = input_rules(config)
        mode = task.get('videoMode', 'first_frame')
        bindings = task.get('referenceRoles') or []
        media, manifest, texts, frames = [], [], [], set()
        for blob, meta, kind in references(self.store, project_id, task['referenceIds']):
            asset_id = str(meta['id'])
            frozen = (task.get('inputSnapshot') or {}).get('references', {}).get(asset_id)
            if frozen and frozen != meta['fingerprint']:
                raise ProjectError('参考素材已变化，请重新核对后提交。', 409, code='imagineart_reference_changed')
            roles = [value['role'] for value in bindings if str(value['assetId']) == asset_id] or ['reference']
            if kind == 'text':
                texts.append(reference_text(blob))
            elif kind == 'image':
                mime = image_type(blob)
                try:
                    with Image.open(BytesIO(blob)) as image:
                        image.verify()
                except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                    raise ProjectError('图片需为有效的 JPEG、PNG、WebP 或 GIF，单张不超过 30 MB。', 422,
                                       code='imagineart_image') from None
                if mime not in IMAGE_TYPES or len(blob) > IMAGE_BYTES:
                    raise ProjectError('图片需为有效的 JPEG、PNG、WebP 或 GIF，单张不超过 30 MB。', 422,
                                       code='imagineart_image')
                media.append(dict(assetId=asset_id, fingerprint=meta['fingerprint'], kind=kind,
                                  mimeType=mime, roles=roles))
            elif kind == 'audio' and task['kind'] == 'video':
                mime = meta['type']
                if mime not in AUDIO_TYPES or len(blob) > AUDIO_BYTES:
                    raise ProjectError('参考音频需为 WAV 或 MP3，单个不超过 15 MB。', 422,
                                       code='imagineart_references')
                media.append(dict(assetId=asset_id, fingerprint=meta['fingerprint'], kind=kind,
                                  mimeType='audio/wav' if mime.endswith('wav') else 'audio/mpeg', roles=roles))
            else:
                raise ProjectError('ImagineArt 图片支持文本和图片参考，视频支持文本、图片和音频参考。', 422,
                                   code='imagineart_references')
            manifest.append(dict(assetId=asset_id, fingerprint=meta['fingerprint'], kind=kind,
                                 transmission='content'))
        if task['kind'] == 'image':
            if len(media) > 3 or any(role != 'reference' for item in media for role in item['roles']):
                raise ProjectError('ImagineArt 2.0 编辑最多支持 3 张参考图片。', 422, code='imagineart_references')
        elif mode == 'first_frame':
            for item in media:
                roles = item['roles']
                if roles == ['reference'] and len(media) == 1 and item['kind'] == 'image':
                    roles = item['roles'] = ['first_frame']
                if (item['kind'] != 'image' or len(set(roles)) != len(roles)
                        or any(role not in {'first_frame', 'last_frame'} or role in frames for role in roles)):
                    raise ProjectError('每个首尾帧槽位只能使用一张图片，尾帧需要搭配首帧。', 422,
                                       code='imagineart_frames')
                frames.update(roles)
            if frames and 'first_frame' not in frames:
                raise ProjectError('每个首尾帧槽位只能使用一张图片，尾帧需要搭配首帧。', 422,
                                   code='imagineart_frames')
        elif mode == 'reference':
            if (not media or any(role != 'reference' for item in media for role in item['roles'])
                    or sum(item['kind'] == 'image' for item in media) > rules['maxImages']
                    or sum(item['kind'] == 'audio' for item in media) > rules['maxAudios']):
                raise ProjectError('素材参考模式需要至少一张图片或一段音频，最多 10 张图片和 10 段音频。', 422,
                                   code='imagineart_references')
        else:
            raise ProjectError('Seedance 2.5 支持文生视频、首尾帧和素材参考模式。', 422, code='imagineart_mode')
        prompt = project_content(task['promptContent'])[0] if task.get('promptContent') is not None else task['prompt']
        prompt = prompt + ''.join('\n' + text for text in texts) if prompt.strip() else '\n'.join(texts)
        if complete and (len(prompt) > PROMPT_CHARACTERS or not prompt.strip()):
            raise ProjectError('ImagineArt 提示词不能为空，最多 2,000 字。', 422, code='imagineart_prompt')
        return dict(prompt=prompt, media=media, references=manifest)

    def payload(self, config, task, prepared, urls):
        frozen = task['parameters']
        if task['kind'] == 'image':
            intent = {'aspectRatio': frozen.get('aspect_ratio')}
            if intent['aspectRatio'] == 'auto':
                intent['aspectRatio'] = None
            normalized = image_parameters(config, intent, bool(prepared['media']))
            if any(frozen.get(key) != value for key, value in normalized.items()):
                raise protocol_failure('prepare')
            body = {'prompt': prepared['prompt']}
            if 'aspect_ratio' in normalized:
                body['aspect_ratio'] = normalized['aspect_ratio']
            if normalized['model'] == IMAGE_EDIT_MODEL:
                body['image_urls'] = [urls[item['assetId']] for item in prepared['media']]
            return '/image/generate', {'model': normalized['model'], 'input': body}
        intent = dict(durationSeconds=frozen.get('duration'), resolution=frozen.get('resolution', 'auto'),
                      aspectRatio=frozen.get('ratio'), generateAudio=frozen.get('generate_audio', True))
        normalized = parameters({**config, 'videoCapabilities': None}, intent,
                                task.get('videoMode', 'first_frame'), bool(prepared['media']))
        if any(key in frozen and frozen[key] != value for key, value in normalized.items()):
            raise protocol_failure('prepare')
        body = {'prompt': prepared['prompt'], 'resolution': normalized['resolution'],
                'duration': normalized['duration']}
        if 'ratio' in normalized:
            body['aspect_ratio'] = normalized['ratio']
        if normalized['model'] == VIDEO_FRAMES_MODEL:
            for item in prepared['media']:
                for role in item['roles']:
                    body['image_url' if role == 'first_frame' else 'end_image_url'] = urls[item['assetId']]
        elif normalized['model'] == VIDEO_REFERENCES_MODEL:
            body['generate_audio'] = normalized['generate_audio']
            for item in prepared['media']:
                key = 'reference_image_urls' if item['kind'] == 'image' else 'reference_audio_urls'
                body.setdefault(key, []).append(urls[item['assetId']])
        return '/video/generate', {'model': normalized['model'], 'input': body}

    async def _json(self, client, config, method, url, stage, **kwargs):
        secrets = _credentials(config)
        headers = {'Authorization': f'Bearer {secrets[0]}'}
        async with client.stream(method, url, headers=headers,
                                 extensions={'model_secrets': secrets}, **kwargs) as response:
            await checked(response, stage=stage, secrets=secrets)
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 1024 * 1024:
                    raise protocol_failure(stage)
            value = json.loads(data)
            if not isinstance(value, dict) or not isinstance(value.get('data'), dict):
                raise protocol_failure(stage)
            return value['data']

    async def _upload(self, client, config, item, data):
        value = await self._json(client, config, 'POST', BASE + '/assets/files/uploads', 'prepare',
                                 json={'content_type': item['mimeType'], 'content_length': len(data)})
        identity = _generation_id(value, _credentials(config), 'prepare')
        upload_url = _https_url(value.get('upload_url'), 'prepare')
        pinned, host_headers, extensions = await public_target(
            upload_url, schemes=('https',), unsafe=lambda: protocol_failure('prepare'),
            unresolved=lambda: transport_failure('prepare'))
        # The signed URL is its own credential; the API key stays on the API host.
        headers = {**host_headers, 'Content-Type': item['mimeType']}
        extensions['model_secrets'] = _credentials(config)
        async with httpx.AsyncClient(event_hooks=MODEL_HTTP_HOOKS, transport=self.transport, trust_env=False,
                                     timeout=httpx.Timeout(240, connect=15), follow_redirects=False) as storage:
            async with storage.stream('PUT', pinned, headers=headers, extensions=extensions,
                                      content=data) as response:
                await checked(response, stage='prepare', secrets=_credentials(config))
        for _ in range(30):
            try:
                value = await self._json(client, config, 'GET',
                                         f'{BASE}/assets/files/{quote(identity, safe="")}/status', 'prepare')
            except Exception as failure:
                # A still-processing asset can briefly answer 500.
                if getattr(getattr(failure, 'details', None), 'httpStatus', None) != 500:
                    raise
                value = {}
            state = str(value.get('status') or '').lower()
            if state == 'finished':
                return f'https://asset.imagine.art/processed/{identity}'
            if state in {'error', 'failed'}:
                raise ProjectError('ImagineArt 参考素材处理失败，请换一个文件重试。', 422,
                                   code='imagineart_references')
            await asyncio.sleep(2)
        raise ProjectError('ImagineArt 参考素材处理超时，请稍后重试。', 504, code='imagineart_references')

    async def generate(self, config, task, submitted, *, result_ready=None, recovery_cache=None):
        self.validate(task['kind'], config)
        stage = 'prepare'
        try:
            async with httpx.AsyncClient(event_hooks=MODEL_HTTP_HOOKS, transport=self.transport,
                    trust_env=trust_environment(BASE, config=config),
                    timeout=httpx.Timeout(240, connect=15), follow_redirects=False) as client:
                external_id = task.get('externalTaskId')
                if not external_id:
                    prepared = await asyncio.to_thread(self.prepare_inputs, task['projectId'], task, config)
                    urls = {}
                    for item in prepared['media']:
                        data, meta, _ = await asyncio.to_thread(
                            next, references(self.store, task['projectId'], [item['assetId']]))
                        if meta['fingerprint'] != item['fingerprint']:
                            raise ProjectError('参考素材已变化，请重新核对后提交。', 409,
                                               code='imagineart_reference_changed')
                        urls[item['assetId']] = await self._upload(client, config, item, data)
                    path, body = self.payload(config, task, prepared, urls)
                    stage = 'submit'
                    value = await self._json(client, config, 'POST', BASE + path, stage, json=body)
                    external_id = _generation_id(value, _credentials(config), stage)
                    await submitted(external_id)
                stage = 'poll'
                status_url = f'{BASE}/generations/{quote(external_id, safe="")}/status'
                while True:
                    value = await self._retry_read(
                        lambda: self._json(client, config, 'GET', status_url, stage))
                    if _generation_id(value, _credentials(config), stage) != external_id:
                        raise protocol_failure(stage)
                    status = value.get('status')
                    if status == 'completed':
                        outputs = value.get('videos' if task['kind'] == 'video' else 'images')
                        url = _https_url(outputs[0]['url'], 'download')
                        suffix = 'mp4' if task['kind'] == 'video' else _image_suffix(url)
                        if result_ready:
                            pending = await result_ready(suffix, url)
                            if isinstance(pending, PendingDownload):
                                return suffix, pending
                        stage = 'download'
                        return await self.resume_result(config, suffix, url)
                    if status == 'failed':
                        raise provider_failure({'status': 'failed', 'error': value.get('error')},
                                               stage=stage, http_status=200, secrets=_credentials(config))
                    if status not in {'pending', 'processing'}:
                        raise protocol_failure(stage)
                    await asyncio.sleep(self.poll_interval)
        except httpx.TimeoutException:
            raise transport_failure(stage, timeout=True) from None
        except httpx.HTTPError:
            raise transport_failure(stage) from None
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise protocol_failure(stage) from None

    async def resume_result(self, config, suffix, url):
        try:
            _https_url(url, 'download')
            async with download_client(pinned=True, event_hooks=MODEL_HTTP_HOOKS, transport=self.transport,
                    trust_env=trust_environment(url, config=config),
                    timeout=httpx.Timeout(240, connect=15)) as client:
                return suffix, await self._download(client, url, secrets=_credentials(config), public_only=True)
        except httpx.TimeoutException:
            raise transport_failure('download', timeout=True) from None
        except httpx.HTTPError:
            raise transport_failure('download') from None
        except (ValueError, TypeError):
            raise protocol_failure('download') from None

    async def cancel(self, config, external_id, *, recovery_cache=None):
        # The API has no cancel endpoint; stopping locally does not stop billing.
        raise ProjectError('ImagineArt 接口不支持取消已提交的生成，任务可能继续运行并计费。', 422,
                           code='imagineart_cancel')


def _image_suffix(url):
    extension = urlsplit(url).path.rsplit('.', 1)[-1].lower()
    return {'jpg': 'jpg', 'jpeg': 'jpg', 'webp': 'webp', 'gif': 'gif'}.get(extension, 'png')
