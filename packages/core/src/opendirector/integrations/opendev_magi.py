"""OpenDev MAGI-2 creation, polling and credential-free result download."""
import asyncio
import json
from urllib.parse import quote

import httpx

from opendirector.domain import opendev_magi
from opendirector.domain.projects import ProjectError
from opendirector.integrations.generation_errors import protocol_failure, provider_failure, transport_failure
from opendirector.integrations.http_settings import MODEL_HTTP_HOOKS, auth_headers, trust_environment
from opendirector.integrations.reference_inputs import generation_references
from opendirector.integrations.volcengine import VolcengineGeneration, bounded
from opendirector.media.probe import require_ffprobe


ENDPOINT = opendev_magi.BASE + '/miga/v2/generations'
PENDING = {'submitted', 'created', 'pending', 'queued', 'queueing', 'in_progress', 'processing', 'running', 'generating'}
FAILURES = {'failed': 'failed', 'canceled': 'cancelled', 'cancelled': 'cancelled', 'expired': 'expired'}


class OpenDevMagiGeneration(VolcengineGeneration):
    def validate(self, kind, config):
        opendev_magi.validate_model({**config, 'kind': kind})
        if not config.get('apiKey'):
            raise ProjectError('请填写 OpenDev API Key。', 422, code='opendev_magi_key')
        require_ffprobe()

    def prepare_inputs(self, project_id, task, config, *, complete=True):
        prepared = generation_references(self.store, {**task, 'projectId': project_id}, config, complete=complete)
        prompt = prepared['prompt']
        if complete and (not prompt.strip() or len(prompt) > opendev_magi.PROMPT_LIMIT):
            raise ProjectError('请填写 MAGI-2 提示词，最多 15,000 字。', 422, code='opendev_magi_prompt')
        return {'profile': opendev_magi.PROFILE, 'references': prepared['manifest'], 'prompt': prompt}

    async def generate(self, config, task, submitted, *, result_ready=None):
        self.validate(task['kind'], config)
        secrets = (config['apiKey'],)
        stage = 'poll' if task.get('externalTaskId') else 'submit'
        try:
            async with httpx.AsyncClient(event_hooks=MODEL_HTTP_HOOKS, transport=self.transport,
                    trust_env=trust_environment(ENDPOINT, config=config), timeout=httpx.Timeout(240, connect=15),
                    follow_redirects=False) as client:
                async def request(method, url, **kwargs):
                    async with client.stream(method, url, headers=auth_headers(config),
                            extensions={'model_secrets': secrets}, **kwargs) as response:
                        result = json.loads(await bounded(response, stage=stage, secrets=secrets))
                        if not isinstance(result, dict):
                            raise protocol_failure(stage)
                        return result

                external_id = task.get('externalTaskId')
                if not external_id:
                    prepared = await asyncio.to_thread(self.prepare_inputs, task['projectId'], task, config)
                    parameters = task['parameters']
                    parts = [{'type': 'text', 'text': prepared['prompt']}]
                    for link in parameters['referenceMediaUrls']:
                        kind = link['kind']
                        parts.append({'type': 'reference_' + kind, kind: {'url': link['url']}})
                    payload = {'model': opendev_magi.MODEL, 'parts': parts, 'duration': parameters['duration'],
                               'resolution': parameters['resolution'].lower(), 'aspectRatio': parameters['ratio'],
                               'generateAudio': parameters['generate_audio']}
                    result = await request('POST', ENDPOINT, json=payload)
                    external_id = result.get('id')
                    if not isinstance(external_id, str) or not external_id.strip() or len(external_id) > 200:
                        raise protocol_failure(stage)
                    await submitted(external_id)
                stage = 'poll'
                task_url = ENDPOINT + '/' + quote(external_id, safe='')
                while True:
                    value = await self._retry_read(lambda: request('GET', task_url))
                    if value.get('id', external_id) != external_id:
                        raise protocol_failure(stage)
                    status = value.get('status')
                    if status == 'succeeded':
                        stage = 'download'
                        url = value['output']['videoUrl']
                        if not opendev_magi.public_https_url(url):
                            raise protocol_failure(stage)
                        if result_ready:
                            await result_ready('mp4', url)
                        return await self.resume_result(config, 'mp4', url)
                    if status in FAILURES:
                        raise provider_failure({**value, 'status': FAILURES[status]}, stage=stage,
                                               http_status=200, secrets=secrets)
                    if status not in PENDING:
                        raise protocol_failure(stage)
                    await asyncio.sleep(self.poll_interval)
        except httpx.TimeoutException:
            raise transport_failure(stage, timeout=True) from None
        except httpx.HTTPError:
            raise transport_failure(stage) from None
        except (ValueError, TypeError, KeyError, AttributeError):
            raise protocol_failure(stage) from None

    async def resume_result(self, config, suffix, url):
        if not opendev_magi.public_https_url(url):
            raise protocol_failure('download')
        return await super().resume_result(config, suffix, url, public_only=True)

    async def cancel(self, config, external_id):
        raise protocol_failure('cancel')
