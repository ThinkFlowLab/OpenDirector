import asyncio
import base64
import hashlib
import io
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from opendirector.domain.creation.generation import (
    ImageGenerationSpec,
    MediaMetadata,
    PromptReference,
    PromptText,
    ResolvedReference,
    validate_generation,
)
from opendirector.domain.creation.models import ModelConfigPublic
from opendirector.domain.input_rules import input_rules
from opendirector.domain.media.image_output import resolve_image_output
from opendirector.domain.projects import ProjectError
from opendirector.domain.providers import bailian, qwen_token_plan
from opendirector.domain.providers.capabilities import ImageRequest
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.integrations.model_adapters import QwenTokenPlanImages, adapter_for
from opendirector.integrations.model_capabilities import read_service_models
from opendirector.integrations.providers import GenerationProviders
from opendirector.integrations.reference_inputs import generation_references
from opendirector_api.localization import localized_error_for_language
from opendirector_api.main import create_app


pytestmark = pytest.mark.cpu

SECRET = 'sk-sp-token-plan-test-key'
URL = 'https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1'
NATIVE_URL = 'https://token-plan.maas.qianwenaiapi.com/api/v1/services/aigc/multimodal-generation/generation'
RESULT = 'https://93.184.215.14/result.png?signature=fixture-result-signature'
IMAGE_CONFIG = dict(
    kind='image',
    url=URL,
    modelId='qwen-image-3.0-pro',
    apiKey=SECRET,
    protocol='qwen_token_plan_image',
    connectionType='api',
    authMode='bearer',
)


def picture(format='PNG', size=(32, 24)):
    output = io.BytesIO()
    Image.new('RGB', size, 'green').save(output, format=format)
    return output.getvalue()


def _public_model(model_id='qwen-image-3.0-pro'):
    config = {**IMAGE_CONFIG, 'modelId': model_id}
    rules = input_rules(config)
    return ModelConfigPublic(
        id=uuid4(),
        kind='image',
        url=URL,
        modelId=model_id,
        connectionType='api',
        protocol='qwen_token_plan_image',
        authMode='bearer',
        inputRules=rules,
    )


def _image_spec(model, prompt='Edit', **kwargs):
    return ImageGenerationSpec(
        id=uuid4(),
        projectId=uuid4(),
        kind='image',
        modelConfigId=model.id,
        prompt=prompt,
        **kwargs,
    )


def _image_ref(asset_id=None, size=1024):
    return ResolvedReference(
        referenceId=uuid4(),
        role='reference',
        asset={'assetId': asset_id or uuid4(), 'revision': 1, 'fingerprint': 'sha256:' + '1' * 64, 'kind': 'image'},
        metadata=MediaMetadata(mimeType='image/jpeg', size=size),
    )


def _text_ref(size=24, name=''):
    return ResolvedReference(
        referenceId=uuid4(),
        role='reference',
        name=name,
        asset={'assetId': uuid4(), 'revision': 1, 'fingerprint': 'sha256:' + '2' * 64, 'kind': 'text'},
        metadata=MediaMetadata(mimeType='text/plain', size=size),
    )


@pytest.fixture
def api(tmp_path):
    store = LocalProjects(tmp_path)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}
    with TestClient(create_app(store), headers=headers) as client:
        yield client, store


@pytest.mark.parametrize('url', [
    'https://token-plan.maas.qianwenaiapi.com',
    'https://token-plan.maas.qianwenaiapi.com/',
    'https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1',
    'https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1/',
    'https://token-plan.maas.qianwenaiapi.com/api/v1',
    'https://TOKEN-PLAN.maas.qianwenaiapi.com:443/compatible-mode/v1',
])
def test_native_api_base_accepts_token_plan_hosts(url):
    assert qwen_token_plan.native_api_base(url) == 'https://token-plan.maas.qianwenaiapi.com/api/v1'
    assert qwen_token_plan.compatible_api_base(url) == URL
    assert qwen_token_plan.is_qwen_token_plan_url(url)
    assert not bailian.is_bailian_url(url)


@pytest.mark.parametrize('url', [
    '',
    'http://token-plan.maas.qianwenaiapi.com/compatible-mode/v1',
    'https://token-plan.maas.qianwenaiapi.com.evil.test/compatible-mode/v1',
    'https://token-plan.maas.qianwenaiapi.com:8443/compatible-mode/v1',
    'https://user:pass@token-plan.maas.qianwenaiapi.com/compatible-mode/v1',
    'https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1?key=1',
    'https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1#fragment',
    'https://token-plan.maas.qianwenaiapi.com/v2',
    'https://other.maas.qianwenaiapi.com/compatible-mode/v1',
    'https://dashscope.aliyuncs.com/compatible-mode/v1',
    'https://ws-demo.cn-beijing.maas.aliyuncs.com/api/v1',
])
def test_native_api_base_rejects_lookalikes_and_other_hosts(url):
    with pytest.raises(ProjectError) as failure:
        qwen_token_plan.native_api_base(url)
    assert failure.value.code == 'qwen_token_plan_connection'
    assert not qwen_token_plan.is_qwen_token_plan_url(url)


@pytest.mark.parametrize('model_id, expected_max_images, expected_max_prompt', [
    ('qwen-image-3.0-pro', 3, 8000),
    ('wan2.7-image-pro', 9, 5000),
    ('wan2.7-image', 9, 5000),
])
def test_input_rules_and_adapter_for_documented_models(model_id, expected_max_images, expected_max_prompt):
    config = {**IMAGE_CONFIG, 'modelId': model_id}
    rules = input_rules(config)
    assert rules['profile'] == 'qwen-token-plan-image'
    assert rules['allowedKinds'] == ['text', 'image']
    assert rules['maxImages'] == expected_max_images
    assert rules['maxPromptCharacters'] == expected_max_prompt
    assert {'aspectRatio': '16:9', 'size': '1920x1080'} in rules['imageOutputs']
    if model_id == 'qwen-image-3.0-pro':
        assert {'aspectRatio': '2:3', 'size': '512x768'} in rules['imageOutputs']
        assert resolve_image_output(config, rules, {'aspectRatio': '2:3', 'size': '512x768'}) == '512x768'
    else:
        assert {'aspectRatio': '1:1', 'size': '512x512'} not in rules['imageOutputs']
        assert {'aspectRatio': '2:3', 'size': '512x768'} not in rules['imageOutputs']
        for aspect_ratio, size in (('1:1', '512x512'), ('2:3', '512x768')):
            with pytest.raises(ProjectError):
                resolve_image_output(config, rules, {'aspectRatio': aspect_ratio, 'size': size})
    adapter = adapter_for(config)
    assert isinstance(adapter, QwenTokenPlanImages)
    assert adapter.capabilities == {'image.generate', 'image.edit'}


@pytest.mark.parametrize('config, code', [
    ({**IMAGE_CONFIG, 'url': 'https://dashscope.aliyuncs.com/compatible-mode/v1'}, 'qwen_token_plan_connection'),
    ({**IMAGE_CONFIG, 'authMode': 'none'}, 'qwen_token_plan_connection'),
    ({**IMAGE_CONFIG, 'modelId': 'qwen-max'}, 'qwen_token_plan_model'),
    ({**IMAGE_CONFIG, 'modelId': 'qwen-image-3.0'}, 'qwen_token_plan_model'),
])
def test_connection_validation_rejects_wrong_url_auth_and_models(config, code):
    with pytest.raises(ProjectError) as failure:
        input_rules(config)
    assert failure.value.code == code


def test_image_input_validation_enforces_per_model_prompt_and_reference_limits():
    qwen_token_plan.validate_image_input('A lake', image_count=3, model_id='qwen-image-3.0-pro')
    qwen_token_plan.validate_image_input('x' * 5000, image_count=9, model_id='wan2.7-image')
    cases = [
        ('', {'model_id': 'qwen-image-3.0-pro'}, 'qwen_token_plan_image_prompt'),
        ('x' * 8001, {'model_id': 'qwen-image-3.0-pro'}, 'qwen_token_plan_image_prompt'),
        ('x' * 5001, {'model_id': 'wan2.7-image'}, 'qwen_token_plan_image_prompt'),
        ('x' * 5001, {'model_id': 'wan2.7-image-pro'}, 'qwen_token_plan_image_prompt'),
        ('A lake', {'image_count': 4, 'model_id': 'qwen-image-3.0-pro'}, 'qwen_token_plan_image_reference'),
        ('A lake', {'image_count': 10, 'model_id': 'wan2.7-image'}, 'qwen_token_plan_image_reference'),
    ]
    for prompt, kwargs, code in cases:
        with pytest.raises(ProjectError) as failure:
            qwen_token_plan.validate_image_input(prompt, **kwargs)
        assert failure.value.code == code


def test_precheck_enforces_per_model_limits_and_non_square_outputs():
    wan_model = _public_model('wan2.7-image')
    wan_refs_9 = tuple(_image_ref() for _ in range(9))
    validate_generation(
        _image_spec(
            wan_model,
            'x' * 5000,
            parameters={'aspectRatio': '2:3', 'size': '1024x1536'},
        ),
        wan_model,
        wan_refs_9,
    )

    with pytest.raises(ProjectError):
        validate_generation(
            _image_spec(
                wan_model,
                'A lake',
                parameters={'aspectRatio': '2:3', 'size': '512x768'},
            ),
            wan_model,
        )

    with pytest.raises(ProjectError):
        validate_generation(
            _image_spec(
                wan_model,
                'A lake',
                parameters={'aspectRatio': '1:1', 'size': '512x512'},
            ),
            wan_model,
        )

    with pytest.raises(ProjectError) as wan_prompt_fail:
        validate_generation(
            _image_spec(
                wan_model,
                'x' * 5001,
                parameters={'aspectRatio': '2:3', 'size': '1024x1536'},
            ),
            wan_model,
        )
    assert wan_prompt_fail.value.code == 'qwen_token_plan_image_prompt'

    validate_generation(
        _image_spec(
            wan_model,
            '',
            parameters={'aspectRatio': '1:1', 'size': '1024x1024'},
        ),
        wan_model,
        (_text_ref(size=6000, name=''),),
    )

    def _text_store(text_bytes, name='notes.txt'):
        return SimpleNamespace(
            asset=lambda owner, key: (
                text_bytes,
                {
                    'id': key,
                    'name': name,
                    'type': 'text/plain',
                    'fingerprint': 'sha256:' + hashlib.sha256(text_bytes).hexdigest(),
                },
            )
        )

    wan_config = {**IMAGE_CONFIG, 'modelId': 'wan2.7-image'}
    cjk_bytes = ('湖' * 2000).encode('utf-8')
    assert len(cjk_bytes) == 6000
    prepared = generation_references(
        _text_store(cjk_bytes, name=''),
        {
            'id': str(uuid4()),
            'projectId': str(uuid4()),
            'kind': 'image',
            'prompt': '',
            'referenceIds': [str(uuid4())],
            'parameters': {'size': '1024x1024'},
        },
        wan_config,
    )
    assert len(prepared['prompt']) == 2000

    with pytest.raises(ProjectError) as wan_whitespace_fail:
        generation_references(
            _text_store(b'   \n\t  '),
            {
                'id': str(uuid4()),
                'projectId': str(uuid4()),
                'kind': 'image',
                'prompt': '',
                'referenceIds': [str(uuid4())],
                'parameters': {'size': '1024x1024'},
            },
            wan_config,
        )
    assert wan_whitespace_fail.value.code == 'qwen_token_plan_image_prompt'

    with pytest.raises(ProjectError) as wan_text_overflow:
        generation_references(
            _text_store(b'x' * 10),
            {
                'id': str(uuid4()),
                'projectId': str(uuid4()),
                'kind': 'image',
                'prompt': 'x' * 4995,
                'referenceIds': [str(uuid4())],
                'parameters': {'size': '1024x1024'},
            },
            wan_config,
        )
    assert wan_text_overflow.value.code == 'qwen_token_plan_image_prompt'

    ref = _image_ref()
    with pytest.raises(ProjectError) as wan_expanded_fail:
        validate_generation(
            _image_spec(
                wan_model,
                'ignored',
                promptContent=[
                    PromptReference(type='reference', referenceId=ref.referenceId),
                    PromptText(type='text', text='x' * 4999),
                ],
                parameters={'aspectRatio': '1:1', 'size': '1024x1024'},
            ),
            wan_model,
            (ref,),
        )
    assert wan_expanded_fail.value.code == 'qwen_token_plan_image_prompt'

    qwen_model = _public_model('qwen-image-3.0-pro')
    with pytest.raises(ProjectError) as qwen_count_fail:
        validate_generation(
            _image_spec(
                qwen_model,
                'Edit with 4 refs',
                parameters={'aspectRatio': '2:3', 'size': '512x768'},
            ),
            qwen_model,
            tuple(_image_ref() for _ in range(4)),
        )
    assert qwen_count_fail.value.code == 'qwen_token_plan_image_reference'


def test_read_service_models_returns_documented_allowlist():
    models = asyncio.run(read_service_models(IMAGE_CONFIG))
    assert [item['id'] for item in models] == ['qwen-image-3.0-pro', 'wan2.7-image-pro', 'wan2.7-image']


def test_adapter_builds_multimodal_payload_for_text_and_references():
    requests = []
    png = picture('PNG')
    jpeg = picture('JPEG')

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url), request.headers.get('content-type'), request.read()))
        if str(request.url) == NATIVE_URL:
            return httpx.Response(200, json={
                'output': {'choices': [{'message': {'content': [{'image': RESULT}]}}]},
            })
        if str(request.url) == RESULT:
            return httpx.Response(200, content=png, headers={'content-type': 'image/png'})
        raise AssertionError(f'Unexpected URL: {request.url}')

    adapter = QwenTokenPlanImages(transport=httpx.MockTransport(handler))
    result = asyncio.run(adapter.image(
        IMAGE_CONFIG,
        ImageRequest('Turn the sketch into watercolor', 512, 768, image=jpeg, references=(png,)),
    ))
    assert result.suffix == 'png'
    assert result.data.startswith(b'\x89PNG')
    assert len(requests) == 2
    method, url, content_type, body = requests[0]
    assert method == 'POST'
    assert url == NATIVE_URL
    assert 'application/json' in content_type
    payload = json.loads(body)
    assert payload == {
        'model': 'qwen-image-3.0-pro',
        'input': {
            'messages': [{
                'role': 'user',
                'content': [
                    {'image': 'data:image/jpeg;base64,' + base64.b64encode(jpeg).decode('ascii')},
                    {'image': 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')},
                    {'text': 'Turn the sketch into watercolor'},
                ],
            }],
        },
        'parameters': {'size': '512*768'},
    }


def test_precheck_to_provider_registry_submit_for_portrait_reference_image():
    ref_bytes = picture('JPEG')
    asset_id = uuid4()
    model = _public_model('qwen-image-3.0-pro')
    resolved_ref = _image_ref(asset_id=asset_id, size=len(ref_bytes))
    ref_id = resolved_ref.referenceId
    spec = _image_spec(
        model,
        'Edit with reference',
        promptContent=[PromptReference(type='reference', referenceId=ref_id), PromptText(type='text', text=' Edit with reference')],
        parameters={'aspectRatio': '2:3', 'size': '512x768'},
    )
    validate_generation(spec, model, (resolved_ref,))
    resolved_size = resolve_image_output(
        IMAGE_CONFIG,
        model.inputRules.model_dump(),
        spec.parameters.model_dump(),
    )
    assert resolved_size == '512x768'

    store = SimpleNamespace(
        asset=lambda owner, key: (
            ref_bytes,
            {
                'id': key,
                'name': 'ref.jpg',
                'type': 'image/jpeg',
                'fingerprint': 'sha256:' + hashlib.sha256(ref_bytes).hexdigest(),
            },
        )
    )

    seen_urls = []
    png = picture('PNG')

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if str(request.url) == NATIVE_URL:
            body = json.loads(request.read())
            content = body['input']['messages'][0]['content']
            assert content[0]['image'].startswith('data:image/jpeg;base64,')
            assert content[1] == {'text': '图1 Edit with reference'}
            assert body['parameters'] == {'size': '512*768'}
            return httpx.Response(200, json={
                'output': {'choices': [{'message': {'content': [{'image': RESULT}]}}]},
            })
        if str(request.url) == RESULT:
            return httpx.Response(200, content=png, headers={'content-type': 'image/png'})
        raise AssertionError(f'Unexpected URL: {request.url}')

    registry = GenerationProviders(store, transport=httpx.MockTransport(handler))
    task = {
        'id': str(uuid4()),
        'projectId': str(uuid4()),
        'kind': 'image',
        'prompt': 'Edit with reference',
        'promptContent': [
            {'type': 'reference', 'referenceId': str(ref_id), 'assetId': str(asset_id), 'name': 'ref.jpg'},
            {'type': 'text', 'text': ' Edit with reference'},
        ],
        'referenceIds': [str(asset_id)],
        'parameters': {'size': resolved_size},
    }
    suffix, data = asyncio.run(registry.generate(IMAGE_CONFIG, task, submitted=lambda _id: None))
    assert suffix == 'png'
    assert data.startswith(b'\x89PNG')
    assert seen_urls == [NATIVE_URL, RESULT]


def test_connection_save_and_localization_for_token_plan(api):
    client, _ = api
    response = client.post('/api/model-configs/connections', json={
        'url': URL,
        'apiKey': SECRET,
        'connectionType': 'api',
        'authMode': 'bearer',
        'entries': [{'kind': 'image', 'protocol': 'qwen_token_plan_image', 'modelIds': ['qwen-image-3.0-pro', 'wan2.7-image']}],
    })
    assert response.status_code == 200, response.text
    receipt = response.json()
    assert receipt['rejected'] == []
    assert [item['modelId'] for item in receipt['saved']] == ['qwen-image-3.0-pro', 'wan2.7-image']
    assert all(item['inputRules']['profile'] == 'qwen-token-plan-image' for item in receipt['saved'])

    for code in (
        'qwen_token_plan_connection',
        'qwen_token_plan_model',
        'qwen_token_plan_image_prompt',
        'qwen_token_plan_image_reference',
    ):
        assert localized_error_for_language('en-US', chinese='中文', status=422, code=code) != '中文'
