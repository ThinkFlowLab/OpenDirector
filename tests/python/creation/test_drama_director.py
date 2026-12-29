import pytest
from opendirector.domain.creation.drama_registry import parse_entity_token

pytestmark = pytest.mark.cpu


def test_entity_tokens_separate_versions_and_states():
    known = ('char_01', 'char_02', 'scene_01', 'prop_01', 'prop_06')
    assert parse_entity_token('@char_01:costume', known) == ('char_01', 'costume', None)
    assert parse_entity_token('@prop_01:pushed', known) == ('prop_01', 'pushed', None)
    assert parse_entity_token('@prop_06:used-常态', known) == ('prop_06', 'used', None)
    assert parse_entity_token('@char_01@1', known) == ('char_01', None, 1)
    assert parse_entity_token('@char_01@v2:costume', known) == ('char_01', 'costume', 2)
    assert parse_entity_token('@char_01-换装态', known) == ('char_01', '换装态', None)
    assert parse_entity_token('prop_08_prop_06_used', known) == ('prop_06', 'used', None)
    assert parse_entity_token('@unregistered:路人甲', known) == ('unregistered:路人甲', None, None)
