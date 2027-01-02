"""Filter discovered models by the category they can actually serve."""
import asyncio

from opendirector.application.providers.model_catalog import ModelCatalog
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.domain.model_kind_support import (
    SUPPORTED, UNKNOWN, UNSUPPORTED, classify_service_models, model_kind_support,
    reject_incompatible_models,
)
from opendirector.domain.projects import ProjectError
import pytest


MINIMAX = 'https://api.minimax.cn/v1'


def test_minimax_chat_model_is_not_an_image_model():
    assert model_kind_support('image', 'MiniMax-M3.1-Flash', config={'url': MINIMAX}) == UNSUPPORTED
    assert model_kind_support('agent', 'MiniMax-M3.1-Flash', config={'url': MINIMAX}) == SUPPORTED
    assert model_kind_support('image', 'MiniMax-H3-Image', config={'url': MINIMAX}) == SUPPORTED
    assert model_kind_support('image', 'MiniMax-H3', config={'url': MINIMAX}) == UNSUPPORTED


def test_known_tables_and_openai_chat_models():
    assert model_kind_support('video', 'MiniMax-H3-Max') == SUPPORTED
    assert model_kind_support('image', 'MiniMax-H3-Max') == UNSUPPORTED
    assert model_kind_support('image', 'gpt-image-1') == SUPPORTED
    assert model_kind_support('image', 'gpt-4o') == UNSUPPORTED
    assert model_kind_support('agent', 'gpt-4o') == SUPPORTED
    assert model_kind_support('image', 'moss-image-sft-1.0') == SUPPORTED
    assert model_kind_support('image', 'moss-tts-1.5-flash') == UNSUPPORTED
    assert model_kind_support('audio', 'moss-tts-1.5-flash') == SUPPORTED


def test_unknown_names_stay_visible_and_declarations_win():
    assert model_kind_support('image', 'studio-xl') == UNKNOWN
    assert model_kind_support(
        'image', 'custom-sd',
        record={'id': 'custom-sd', 'architecture': {'output_modalities': ['image']}},
    ) == SUPPORTED
    assert model_kind_support(
        'image', 'vision-chat',
        record={'id': 'vision-chat', 'architecture': {'output_modalities': ['text']}},
    ) == UNSUPPORTED
    assert model_kind_support(
        'image', 'gpt-like-vision',
        record={'id': 'gpt-like-vision', 'architecture': {'input_modalities': ['text', 'image']}},
    ) == UNKNOWN


def test_classify_filters_chat_models_from_an_image_catalog():
    result = classify_service_models('image', [
        {'id': 'MiniMax-M3.1-Flash'},
        {'id': 'MiniMax-H3-Image'},
        {'id': 'MiniMax-M3.1-Flash'},
        {'id': 'studio-xl'},
    ], {'url': MINIMAX, 'protocol': 'openai'})
    assert result == {
        'models': ['MiniMax-H3-Image', 'studio-xl'],
        'uncertain': ['studio-xl'],
        'unsupported': ['MiniMax-M3.1-Flash'],
    }


def test_reject_incompatible_models_names_the_model_and_category():
    with pytest.raises(ProjectError, match='MiniMax-M3.1-Flash') as caught:
        reject_incompatible_models('image', ['MiniMax-M3.1-Flash'], {'url': MINIMAX})
    assert caught.value.status == 422
    assert caught.value.code == 'model_kind_unsupported'
    assert '图片生成' in str(caught.value)
    reject_incompatible_models('image', ['MiniMax-H3-Image', 'studio-xl'], {'url': MINIMAX})


def test_discover_and_save_share_the_image_filter(tmp_path, monkeypatch):
    catalog = ModelCatalog.__new__(ModelCatalog)
    catalog.discovered = {}
    catalog.configs = None
    catalog.tester = None
    recorded = []

    async def models(config):
        recorded.append(config)
        return [{'id': 'MiniMax-M3.1-Flash'}, {'id': 'MiniMax-H3-Image'}]

    monkeypatch.setattr('opendirector.application.providers.model_catalog.read_service_models', models)
    found = asyncio.run(catalog.discover(
        'image', MINIMAX, '', 'test-secret', protocol='openai', auth_mode='bearer'))
    assert found['models'] == ['MiniMax-H3-Image']
    assert found['unsupported'] == ['MiniMax-M3.1-Flash']
    assert recorded[0]['kind'] == 'image'

    with pytest.raises(ProjectError, match='MiniMax-M3.1-Flash') as caught:
        catalog.save('image', MINIMAX, 'MiniMax-M3.1-Flash', 'test-secret', protocol='openai')
    assert caught.value.code == 'model_kind_unsupported'


def declared_catalog(monkeypatch):
    catalog = ModelCatalog(None)

    async def models(config):
        return [
            {'id': 'vision-chat', 'output_modalities': ['text']},
            {'id': 'gpt-4o-image', 'output_modalities': ['image']},
            {'id': 'studio-xl'},
        ]

    monkeypatch.setattr('opendirector.application.providers.model_catalog.read_service_models', models)
    return catalog


def test_declared_text_model_hidden_by_discovery_is_rejected_on_every_save(tmp_path, monkeypatch):
    catalog = declared_catalog(monkeypatch)
    catalog.configs = ModelConfigs(tmp_path)
    found = asyncio.run(catalog.discover('image', MINIMAX, '', 'test-secret', protocol='openai'))
    assert 'vision-chat' in found['unsupported']
    assert 'vision-chat' not in found['models']
    with pytest.raises(ProjectError) as caught:
        catalog.save('image', MINIMAX, 'vision-chat', 'test-secret', protocol='openai')
    assert caught.value.code == 'model_kind_unsupported'
    with pytest.raises(ProjectError) as caught:
        catalog.save_many('image', MINIMAX, ['studio-xl', 'vision-chat'], 'test-secret', protocol='openai')
    assert caught.value.code == 'model_kind_unsupported'
    with pytest.raises(ProjectError) as caught:
        catalog.save_connection([{'kind': 'image', 'protocol': 'openai', 'modelIds': ['vision-chat']}],
                                MINIMAX, 'test-secret')
    assert caught.value.code == 'model_kind_unsupported'
    assert catalog.configs.list() == []


def test_declared_image_model_shown_by_discovery_is_accepted_on_every_save(tmp_path, monkeypatch):
    catalog = declared_catalog(monkeypatch)
    catalog.configs = ModelConfigs(tmp_path)
    found = asyncio.run(catalog.discover('image', MINIMAX, '', 'test-secret', protocol='openai'))
    assert 'gpt-4o-image' in found['models']
    assert catalog.save('image', MINIMAX, 'gpt-4o-image', 'test-secret', protocol='openai')['modelId'] == 'gpt-4o-image'
    assert [item['modelId'] for item in catalog.save_many(
        'image', MINIMAX, ['gpt-4o-image'], 'test-secret', protocol='openai')] == ['gpt-4o-image']
    receipt = catalog.save_connection([{'kind': 'image', 'protocol': 'openai', 'modelIds': ['gpt-4o-image']}],
                                      MINIMAX, 'test-secret')
    assert receipt['rejected'] == []


def test_declared_capabilities_from_discover_many_apply_to_save_connection(tmp_path, monkeypatch):
    catalog = declared_catalog(monkeypatch)
    catalog.configs = ModelConfigs(tmp_path)
    results = asyncio.run(catalog.discover_many([{'kind': 'image', 'protocol': 'openai'}], MINIMAX, 'test-secret'))
    assert results[0]['unsupported'] == ['vision-chat']
    assert results[0]['models'] == ['gpt-4o-image', 'studio-xl']
    with pytest.raises(ProjectError) as caught:
        catalog.save_connection([{'kind': 'image', 'protocol': 'openai', 'modelIds': ['vision-chat']}],
                                MINIMAX, 'test-secret')
    assert caught.value.code == 'model_kind_unsupported'


def test_undiscovered_models_fall_back_to_the_known_id_check(tmp_path):
    catalog = ModelCatalog(ModelConfigs(tmp_path))
    with pytest.raises(ProjectError) as caught:
        catalog.save('image', MINIMAX, 'MiniMax-M3.1-Flash', 'test-secret', protocol='openai')
    assert caught.value.code == 'model_kind_unsupported'
    with pytest.raises(ProjectError) as caught:
        catalog.save('image', MINIMAX, 'gpt-4o-image', 'test-secret', protocol='openai')
    assert caught.value.code == 'model_kind_unsupported'
