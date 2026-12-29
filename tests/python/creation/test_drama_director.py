import re
from uuid import uuid4

import pytest
from opendirector.application.creation.drama_rule_draft_parser import try_build_ten_column_storyboard
from opendirector.application.library.document_text import spreadsheet_text
from opendirector.domain.creation.contract_messages import contract_message
from opendirector.domain.creation.drama_registry import DramaStyleSpec, parse_entity_token
from opendirector.domain.projects import ProjectError

pytestmark = pytest.mark.cpu


_DIRECTOR_COLUMNS = ['Shot', 'Start', 'Duration', 'Framing', 'Movement', 'First frame', 'Action', 'Dialogue', 'SFX', 'Super']


def test_director_table_requires_a_single_source_without_discarding_other_inputs():
    rows = [
        _DIRECTOR_COLUMNS,
        ['1-1-01', '0:00', '4', 'Wide', 'Static', 'Empty road', 'A bus arrives', '', 'Wind', ''],
    ]
    cells = {f'{col}{i}': val for i, row in zip((4, 9), rows) for col, val in zip('ABCDEFGHIJ', row)}
    sheet = {'name': 'Shots', 'cells': cells}
    aid = uuid4()
    document = (aid, 'shots.xlsx', {'sheets': [sheet]})
    script = (uuid4(), 'next.txt', 'Scene 2\nThe bus leaves.')

    def parse(*documents):
        return try_build_ten_column_storyboard(list(documents), explicit_title=None, style=DramaStyleSpec(), locale=None)

    sheets = [sheet, {'name': 'Blank', 'cells': {}}, dict(sheet, hidden=True)]
    records = [
        {'startLine': 1, 'endLine': 1, 'fields': rows[0]},
        {'startLine': 3, 'endLine': 4, 'fields': rows[1]},
    ]
    for name, content, locator in (
        ('shots.xlsx', {'sheets': sheets}, 'Shots!R9'),
        ('shots.docx', {'tables': [{'rows': rows}]}, 'T1R2'),
        ('shots.csv', {'records': records}, 'L3-L4'),
        ('shots.txt', '\t'.join(rows[0]) + '\n\n' + '\t'.join(rows[1]), 'L3'),
    ):
        board = parse((aid, name, content))
        assert board.scenes[0].shots[0].shotKey == '1-1-01'
        source = board.scenes[0].shots[0].sources[0]
        assert (source.assetId, source.locator) == (aid, locator)
        assert board.l3Segments[0].sourceLocators == (locator,)
    markdown = spreadsheet_text(document[2])
    assert parse((aid, 'edited.md', markdown)).scenes[0].shots[0].firstFrame == 'Empty road'
    assert parse(script, (uuid4(), 'intro.txt', 'Scene 1')) is None
    for inputs in (
        (document, script),
        (script, document),
        ((aid, 'edited.md', markdown + '\n\n' + script[2]),),
        ((aid, 'edited.md', markdown + '\n\n' + markdown),),
        ((aid, 'tables.docx', {'tables': [{'rows': rows * 2}]}),),
        ((aid, 'shots.xlsx', {'sheets': [sheet, {'name': 'Next', 'cells': {'A1': 'The bus leaves.'}}]}),),
        ((aid, 'shots.docx', {'text': script[2], 'tables': [{'rows': rows}]}),),
    ):
        with pytest.raises(ProjectError) as exc:
            parse(*inputs)
        error = exc.value
        assert (error.status, error.code) == (422, 'storyboard_table_mixed_sources')
        assert '10-column' in contract_message(error.code, 'en-US', str(error))
        assert '分镜表' in contract_message(error.code, 'zh-CN', str(error))


@pytest.mark.parametrize(('action', 'dialogue', 'expected'), [
    ('A bus arrives', 'Jo: Hi', 'setup'), ('汽车驶来', '小周：早上好', '铺垫'),
])
def test_table_defaults_use_the_script_language(action, dialogue, expected):
    row = ['01', '', '4', '', '', action, action, dialogue, '', '']
    table = '\n'.join('\t'.join(cells) for cells in (_DIRECTOR_COLUMNS, row))
    board = try_build_ten_column_storyboard(
        [(uuid4(), 'shots.tsv', table)], explicit_title=None, style=DramaStyleSpec(),
        locale='zh-CN' if expected == 'setup' else 'en-US',
    )
    assert board.l3Segments[0].function == expected
    assert len(board.assets) == 2
    assert bool(re.search(r'[一-龥]', board.model_dump_json())) == (expected != 'setup')


def test_director_table_repeated_shot_numbers_stay_with_their_source_rows():
    aid = uuid4()
    rows = [_DIRECTOR_COLUMNS, ['1-1 Road'], ['01', '', '4', '', '', 'Empty road', 'A bus arrives'],
            ['1-2 House'], ['01', '', '4', '', '', 'Empty hall', 'A light comes on']]
    board = try_build_ten_column_storyboard(
        [(aid, 'shots.docx', {'tables': [{'rows': rows}]})], explicit_title=None, style=DramaStyleSpec(), locale=None,
    )
    first, second = (scene.shots[0] for scene in board.scenes)
    assert first.number == second.number == '01'
    assert first.shotKey and second.shotKey and first.shotKey != second.shotKey
    for scene, segment, locator in zip(board.scenes, board.l3Segments, ('T1R3', 'T1R5'), strict=True):
        shot = scene.shots[0]
        assert shot.sceneId == segment.sceneId == scene.sceneId
        assert shot.segmentId == segment.id
        assert (shot.sources[0].assetId, shot.sources[0].locator) == (aid, locator)
        assert segment.sourceLocators == (locator,)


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
