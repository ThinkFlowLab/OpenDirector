import json
import re
from uuid import uuid4

import pytest
from drama_fixtures import (
    llm_asset,
    llm_segment,
    make_asset,
    make_shot,
    one_scene,
    state_ref,
)
from opendirector.application.creation.drama_director_skill import (
    build_skill_l2_l3_messages,
    build_skill_whole_scene_messages,
)
from opendirector.application.creation.drama_llm_harness import (
    AnchoredScriptPlan,
    ExpectedDialogue,
    SourceSegment,
    _compile_llm_storyboard_with_diagnostics,
    _plan_l4_batches,
)
from opendirector.application.creation.drama_rule_draft_parser import (
    build_rule_draft_storyboard,
    try_build_ten_column_storyboard,
)
from opendirector.application.library.document_text import spreadsheet_text
from opendirector.domain.creation.contract_messages import contract_message
from opendirector.domain.creation.drama_continuity import PropTransition
from opendirector.domain.creation.drama_l1_l5 import (
    ShotDialogueSpec,
    VideoCapabilityProfile,
    compile_clip_prompts,
    lint_clean_room_prompt_leaks,
    parse_entity_token,
    plan_capability_clips,
    run_l5_gate_checklist,
)
from opendirector.domain.creation.drama_prompt_compiler import _trim_at_clause_boundary
from opendirector.domain.creation.drama_registry import (
    L1Constitution,
    compute_compile_clip_duration_ms,
    count_prop_shot_references,
    resolve_entity_state_tag,
    scan_at_entity_keys,
)
from opendirector.domain.creation.drama_script import (
    Citation,
    ForeshadowingTag,
    Scene,
    Storyboard,
    collect_shot_referenced_asset_keys,
    estimate_dialogue_duration_ms,
    storyboard_clip_bounds_ms,
)
from opendirector.domain.creation.storyboard import (
    DramaStyleSpec,
    ExpectedSpokenLineSpec,
    auto_optimize_storyboard_timing,
)
from opendirector.domain.projects import ProjectError

pytestmark = pytest.mark.cpu


def _anchored_plan(title, scene, segments, *characters, locale='zh-CN'):
    return AnchoredScriptPlan(
        input_mode='narrative_screenplay', content_locale=locale, inferred_title=title, stem_title=title,
        segments=segments, segment_map={s.segment_id: s for s in segments},
        expected_scene_headings=(scene,), expected_shot_rows=(),
        expected_dialogues=tuple(
            ExpectedDialogue(segment_id=s.segment_id, speaker=s.speaker_hint, text=s.dialogue_hint)
            for s in segments if s.dialogue_hint
        ),
        character_hints=dict.fromkeys(characters, ''), prop_hints={},
    )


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


def test_director_table_registers_dialogue_only_costars_when_overlay_intro_exists():
    aid = uuid4()
    rows = [
        _DIRECTOR_COLUMNS,
        ['1-1-01', '0:00', '3', '中景', '固定', '林晚站在大厅中央', '林晚转身看向门口', '', '脚步声', '林晚，女主角'],
        ['1-1-02', '0:03', '3', '近景', '固定', '周明推门站在逆光里', '周明抬手示意', '周明：你来了。', '', ''],
    ]
    table = '\n'.join('\t'.join(cells) for cells in rows)
    board = try_build_ten_column_storyboard(
        [(aid, 'shots.tsv', table)],
        explicit_title=None,
        style=DramaStyleSpec(),
        locale='zh-CN',
    )
    assert board is not None
    char_names = {a.name: a.key for a in board.assets if a.kind == 'character'}
    assert '林晚' in char_names
    assert '周明' in char_names
    shot2 = board.scenes[0].shots[1]
    assert char_names['周明'] in shot2.characterKeys
    assert shot2.dialogueSpec is not None
    assert not (shot2.dialogueSpec.speakerRef or '').startswith('@unregistered:')


def test_rule_table_headers_do_not_misclassify_notes_or_timecode_and_scope_sound_cues():
    aid = uuid4()
    records = [
        {'startLine': 1, 'endLine': 1, 'fields': ['Scene', 'Notes', 'Shot', 'Visual', 'Dialogue', 'Timecode', 'Duration']},
        {'startLine': 2, 'endLine': 2, 'fields': ['Scene A', 'keep', '01', 'Doorway', 'Lin: Who is there?', '00:00', '4s']},
        {'startLine': 3, 'endLine': 3, 'fields': ['Scene B', 'note2', '01', 'Roof', 'Zhou: Up here.', '00:04', '5s']},
    ]
    board = build_rule_draft_storyboard(
        [(aid, 'table.csv', {'records': records})],
        explicit_title='Header Check',
        style=DramaStyleSpec(),
        locale='en-US',
    )
    assert [sh.number for sc in board.scenes for sh in sc.shots] == ['01', '01']
    assert [sh.durationMs for sc in board.scenes for sh in sc.shots] == [4000, 5000]

    scoped_sfx_doc = {
        'tables': [
            {
                'rows': [
                    ['Scene', 'Shot', 'Visual', 'Duration'],
                    ['Scene A', '01', 'Hallway door', '3s'],
                    ['Scene B', '01', 'Garden bench', '3s'],
                ]
            },
            {
                'rows': [
                    ['Scene', 'Shot', 'SFX'],
                    ['Scene A', '01', 'Knock on wood'],
                ]
            },
        ]
    }
    scoped_board = build_rule_draft_storyboard(
        [(aid, 'scoped.docx', scoped_sfx_doc)],
        explicit_title='Scoped SFX',
        style=DramaStyleSpec(),
        locale='en-US',
    )
    shot_a = scoped_board.scenes[0].shots[0]
    shot_b = scoped_board.scenes[1].shots[0]
    assert shot_a.soundCue == 'Knock on wood'
    assert [c.locator for c in shot_a.sources] == ['T1R2', 'T2R2']
    assert shot_b.soundCue is None
    assert [c.locator for c in shot_b.sources] == ['T1R3']

    ambiguous_sfx_doc = {
        'tables': [
            scoped_sfx_doc['tables'][0],
            {
                'rows': [
                    ['Shot', 'SFX'],
                    ['01', 'Knock on wood'],
                ]
            },
        ]
    }
    with pytest.raises(ProjectError) as exc:
        build_rule_draft_storyboard(
            [(aid, 'ambiguous.docx', ambiguous_sfx_doc)],
            explicit_title='Ambiguous SFX',
            style=DramaStyleSpec(),
            locale='en-US',
        )
    assert (exc.value.status, exc.value.code) == (422, 'storyboard_sound_cue_ambiguous')
    assert 'multiple scenes' in contract_message(exc.value.code, 'en-US', str(exc.value))
    assert '多个场次' in contract_message(exc.value.code, 'zh-CN', str(exc.value))

    unresolved_sfx_doc = {
        'tables': [
            scoped_sfx_doc['tables'][0],
            {
                'rows': [
                    ['Scene', 'Shot', 'SFX'],
                    ['Scene A', '99', 'Unmatched thunder'],
                ]
            },
        ]
    }
    with pytest.raises(ProjectError) as exc_unres:
        build_rule_draft_storyboard(
            [(aid, 'unresolved.docx', unresolved_sfx_doc)],
            explicit_title='Unresolved SFX',
            style=DramaStyleSpec(),
            locale='en-US',
        )
    assert (exc_unres.value.status, exc_unres.value.code) == (422, 'storyboard_sound_cue_unresolved')
    assert 'Scene A:99' in contract_message(exc_unres.value.code, 'en-US', str(exc_unres.value))
    assert 'Scene A:99' in contract_message(exc_unres.value.code, 'zh-CN', str(exc_unres.value))

    cross_sheet_sfx_xlsx = {
        'sheets': [
            {
                'name': 'Shots',
                'cells': {
                    'A1': 'Scene', 'B1': 'Shot', 'C1': 'Visual', 'D1': 'Duration',
                    'A2': 'Scene A', 'B2': '01', 'C2': 'Hallway door', 'D2': '3s',
                    'A3': 'Scene B', 'B3': '01', 'C3': 'Garden bench', 'D3': '3s',
                },
            },
            {
                'name': 'Scene B_SFX',
                'cells': {
                    'A1': 'Shot', 'B1': 'SFX',
                    'A2': '1-1-01', 'B2': 'Wrong-scene footsteps',
                },
            },
        ]
    }
    with pytest.raises(ProjectError) as exc_cross:
        build_rule_draft_storyboard(
            [(aid, 'cross_sfx.xlsx', cross_sheet_sfx_xlsx)],
            explicit_title='Cross Sheet SFX',
            style=DramaStyleSpec(),
            locale='en-US',
        )
    assert (exc_cross.value.status, exc_cross.value.code) == (422, 'storyboard_sound_cue_unresolved')
    assert 'Scene B_SFX:1-1-01' in contract_message(exc_cross.value.code, 'en-US', str(exc_cross.value))


def test_entity_tokens_separate_versions_and_states():
    known = ('char_01', 'char_02', 'scene_01', 'prop_01', 'prop_06', 'prop_red-cup')
    assert parse_entity_token('@char_01:costume', known) == ('char_01', 'costume', None)
    assert parse_entity_token('@prop_01:pushed', known) == ('prop_01', 'pushed', None)
    assert parse_entity_token('@prop_06:used-常态', known) == ('prop_06', 'used', None)
    assert parse_entity_token('@char_01@1', known) == ('char_01', None, 1)
    assert parse_entity_token('@char_01@v2:costume', known) == ('char_01', 'costume', 2)
    assert parse_entity_token('@char_01@v2-换装态', known) == ('char_01', '换装态', 2)
    assert parse_entity_token('@prop_01-used', known) == ('prop_01', 'used', None)
    assert parse_entity_token('@prop_red-cup-used', known) == ('prop_red-cup', 'used', None)
    assert parse_entity_token('@prop_red-cup@v3-used', known) == ('prop_red-cup', 'used', 3)
    assert parse_entity_token('@char_01-换装态', known) == ('char_01', '换装态', None)
    assert parse_entity_token('prop_08_prop_06_used', known) == ('prop_06', 'used', None)
    assert parse_entity_token('@unregistered:路人甲', known) == ('unregistered:路人甲', None, None)

    ambiguous_compound = ('prop_01_prop_02_used', 'prop_02')
    assert parse_entity_token('@prop_01_prop_02_used', ambiguous_compound) == ('prop_01_prop_02_used', None, None)
    assert parse_entity_token('@prop_01_prop_02_used@v2:cracked', ambiguous_compound) == ('prop_01_prop_02_used', 'cracked', 2)
    assert parse_entity_token('@prop_01_prop_02_used-cracked', ambiguous_compound) == ('prop_01_prop_02_used', 'cracked', None)

    scanned = scan_at_entity_keys('镜头里@char_01@v2-换装态端起@prop_red-cup@v3-used看向窗外。', known)
    assert scanned == ['@char_01@v2-换装态', '@prop_red-cup@v3-used']
    assert [parse_entity_token(tok, known) for tok in scanned] == [
        ('char_01', '换装态', 2),
        ('prop_red-cup', 'used', 3),
    ]


def test_director_compiles_stateful_references_and_packs_long_turns():
    doc_id = uuid4()
    seg1 = SourceSegment(segment_id='seg_001', asset_id=doc_id, locator='L1', kind='action', text='校准室里核对坐标。')
    seg2 = SourceSegment(
        segment_id='seg_002', asset_id=doc_id, locator='L2', kind='dialogue',
        text='瑞雅：快看！这幅星图上的亮线是蓝色的！这是不是一颗新的彗星？', speaker_hint='瑞雅',
        dialogue_hint='快看！这幅星图上的亮线是蓝色的！这是不是一颗新的彗星？',
    )
    anchored = _anchored_plan('岬湾观测', '场 1-1 内 夜 星图校准室', (seg1, seg2), '米洛', '瑞雅')

    raw_llm_json = {
        'episodeId': '1',
        'title': '岬湾观测',
        'overview': '米洛与瑞雅确认蓝色星轨。',
        'assets': [
            llm_asset(
                'char_01', 'character', '米洛', anchor='35岁男观测员，方脸短发', baseOutfit='灰色防风衣与护目镜',
                stateOutfits={'1-1': '灰色防风衣与护目镜，眼镜带外露；后段护目镜被收入背包'},
            ),
            llm_asset(
                'char_02', 'character', '瑞雅', anchor='29岁女摄影师，黑色短发', baseOutfit='蓝色夹克与运动裤',
                stateOutfits={'1-1': '蓝色夹克与运动裤，肩上挂相机；后段调整设备后衣领别上徽章'},
            ),
            llm_asset(
                'scene_01', 'scene', '星图校准室', anchor='环形台面铺满星图',
                timeStates={'default': '台灯照亮坐标网；投影启动后台面可转为浅绿'},
            ),
            llm_asset(
                'prop_01', 'prop', '蓝色星图', anchor='标有星轨的蓝色星图',
                stateVariants={'initial': '折叠收纳', 'pushed': '推至台面中央摊平'},
            ),
            llm_asset(
                'prop_06', 'prop', '透明直尺', anchor='带毫米刻度的直尺',
                stateVariants={'initial': '刻线清晰', 'used': '边缘留有墨点'},
            ),
            llm_asset('prop_disposable', 'prop', '角落文件柜', anchor='白色文件柜'),
        ],
        'scenes': [
            {
                'sceneId': '1-1',
                'title': '场 1-1 内 夜 星图校准室',
                'shots': [
                    dict(
                        number='1-1-01', durationMs=3500, segmentIds=['seg_001', 'seg_002'],
                        shotSizeAndAngle='中景·平视', cameraMove='固定',
                        subjectRefs=[{'assetKey': '@char_02@1:1-1'}], counterpartRefs=['@char_01:1-1'],
                        environmentRef={'assetKey': '@scene_01'},
                        propStateRefs=[{'assetKey': '@prop_01:pushed'}, {'assetKey': '@prop_disposable'}],
                        firstFrame='@scene_01 内，@prop_disposable 旁，@char_02-换装态 展开 @prop_01:pushed，画面左侧弹出人物字幕条',
                        actionAndLanding='@char_01@1 挪动台灯，@char_02 将 @prop_01:pushed 推到台面中央，光束照亮星轨，字幕定格',
                        dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '快看！这幅星图上的亮线是蓝色的！'},
                        soundAndEdit='纸张摩擦声，音乐骤停，画面左侧弹出人物字幕条',
                        overlayText={'screenText': '第1集 · 校准室'},
                    ),
                    dict(
                        number='1-1-02', durationMs=3500, segmentIds=['seg_002'], shotSizeAndAngle='特写·低机位',
                        cameraMove='固定', subjectRefs=[{'assetKey': '@char_01'}], counterpartRefs=['@char_02'],
                        environmentRef={'assetKey': '@scene_01'},
                        propStateRefs=[{'assetKey': '@prop_06:used'}, {'assetKey': '@prop_01:pushed'}],
                        firstFrame='@prop_06:used 平放在星图上，@char_01:costume 转头看向 @char_02',
                        actionAndLanding='@prop_08_prop_06_used 沿刻线移动，画面居中压上时间字幕',
                        dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'off_screen', 'isContinuation': True, 'line': '这是不是一颗新的彗星？'},
                        soundAndEdit='海浪声压在音乐上，广播结束时字幕音效轻响', overlayText='8月12日21:10',
                    ),
                ],
            }
        ],
    }

    sb_compiled, _, unresolved = _compile_llm_storyboard_with_diagnostics(
        json.dumps(raw_llm_json, ensure_ascii=False),
        anchored,
        explicit_title='岬湾观测',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none'),
        allow_unresolved=False,
    )

    assert unresolved == []

    asset_keys = {a.key for a in sb_compiled.assets}
    assert 'prop_disposable' not in asset_keys
    assert not any('prop_06:used' in a.name or 'prop_08_' in a.key for a in sb_compiled.assets)

    assert sb_compiled.scenes[0].shots[0].overlayText == '第1集 · 校准室'

    sh1_ff = sb_compiled.scenes[0].shots[0].firstFrame or ''
    assert '角落文件柜' in sh1_ff
    assert '@scene_01' in sh1_ff and '@char_02' in sh1_ff and '@prop_01' in sh1_ff
    assert '现场' not in sh1_ff and '物品' not in sh1_ff

    clips_1 = plan_capability_clips(
        sb_compiled,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys={'char_01', 'char_02', 'scene_01'},
    )
    assert len(clips_1) == 1
    comp_1 = compile_clip_prompts(sb_compiled, clips_1[0], locale='zh-CN')
    vp = comp_1.videoPrompt

    assert '米洛' in vp and '瑞雅' in vp and '星图校准室' in vp and '蓝色星图' in vp and '透明直尺' in vp
    assert not re.search(r'(?:^|[，,；;。\s])(?:人物|物品|现场)(?:[，,；;。\s]|$)', comp_1.l4VideoBlock)
    assert ':pushed' not in vp and ':used' not in vp and '-pushed' not in vp and '-used' not in vp
    assert '@prop_06' not in vp and '@char_' not in vp and '@prop_' not in vp and '@scene_' not in vp

    assert '后段' not in vp and '投影启动后' not in vp and '收入背包' not in vp and '衣领别上徽章' not in vp
    assert '音乐' not in vp and '字幕条' not in vp and '时间字幕' not in vp and '字幕定格' not in vp and '字幕音效' not in vp
    assert '禁 BGM、禁字幕' in comp_1.l5RulesBlock
    assert lint_clean_room_prompt_leaks(vp) == ()

    confront_shots = (
        make_shot(
            '1-1-01', 2500, '平台建立', doc_id, 'L1', shotKey='c01', firstFrame='@scene_01 薄云飘动',
            actionAndLanding='云层散开', sceneKey='scene_01', environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='全景·平视', tensionIntensity=3,
        ),
        make_shot(
            '1-1-02', 2500, '进场', doc_id, 'L1', shotKey='c02', firstFrame='@char_01 走向平台',
            actionAndLanding='@char_01 举起相机', characterKeys=('char_01',), sceneKey='scene_01',
            subjectRefs=(state_ref('@char_01'),), environmentRef=state_ref('@scene_01'), shotSizeAndAngle='中景·平视',
            tensionIntensity=4,
        ),
        make_shot(
            '1-1-03', 8000, '提醒', doc_id, 'L1', shotKey='c03', firstFrame='@char_01 抬眸提醒',
            actionAndLanding='@char_01 转身半步', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(speakerRef='@char_01', line='云层散了。趁月亮没升，把北面所有的相机全部调到同一个方向。'),
            subjectRefs=(state_ref('@char_01'),), counterpartRefs=('@char_02',), environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='近景·平视', tensionIntensity=6,
        ),
        make_shot(
            '1-1-04', 2500, '取图', doc_id, 'L1', shotKey='c04', firstFrame='@char_02 走到台边展开 @prop_01',
            actionAndLanding='@char_02 打开台灯', characterKeys=('char_02',), sceneKey='scene_01',
            propKeys=('prop_01',), subjectRefs=(state_ref('@char_02'),), environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='中景·侧面', tensionIntensity=7,
        ),
        make_shot(
            '1-1-05', 13500, '长提问', doc_id, 'L2', shotKey='c05', firstFrame='@char_02 指着 @prop_01',
            actionAndLanding='@char_02 望向 @char_01', characterKeys=('char_02', 'char_01'), sceneKey='scene_01',
            propKeys=('prop_01',), speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', line='快看！米洛，这两张照片都有两条并排的亮线！它们明明是在同一时间拍的，为什么颜色不同？',
            ),
            subjectRefs=(state_ref('@char_02'),), counterpartRefs=('@char_01',), environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='近景·平视', tensionIntensity=8,
        ),
        make_shot(
            '1-1-06', 15000, '解释', doc_id, 'L2', shotKey='c06', firstFrame='@char_01 俯身查看',
            actionAndLanding='@char_01 抬起下颌', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01',
                line='蓝线？我记得，上次调试相机，弧形镜片把星光反射到边框上留下了一道蓝影。现在风速降下来了，瑞雅，换台相机试试。',
            ),
            subjectRefs=(state_ref('@char_01'),), counterpartRefs=('@char_02',), environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='近景·微俯', tensionIntensity=8,
        ),
        make_shot(
            '1-1-07', 13000, '补充', doc_id, 'L2', shotKey='c07', firstFrame='@char_02 取出照片',
            actionAndLanding='@char_02 忽然停顿', characterKeys=('char_02', 'char_01'), sceneKey='scene_01',
            propKeys=('prop_01',), speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', line='可我昨天拍照的时候，也试过换镜头，两张照片上都有这样的蓝线！如果北塔拍到的也是——',
            ),
            subjectRefs=(state_ref('@char_02'),), counterpartRefs=('@char_01',), environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='中近景·微仰', tensionIntensity=9,
        ),
        make_shot(
            '1-1-08', 2200, '发现亮光', doc_id, 'L2', shotKey='c08', firstFrame='@char_01 收起 @prop_01',
            actionAndLanding='@char_01 示意 @char_02 抬头', characterKeys=('char_01', 'char_02'),
            sceneKey='scene_01', propKeys=('prop_01',), subjectRefs=(state_ref('@char_01'), state_ref('@char_02')),
            environmentRef=state_ref('@scene_01'), shotSizeAndAngle='中景·动感平视', tensionIntensity=9,
        ),
        make_shot(
            '1-1-09', 7500, '示意', doc_id, 'L2', shotKey='c09', firstFrame='@char_01 指向北方',
            actionAndLanding='@char_01 提高音量', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(speakerRef='@char_01', line='摄影师，先别换镜头。快看，灯塔的上空又出现了两道光！'),
            subjectRefs=(state_ref('@char_01'),), counterpartRefs=('@char_02',), environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='近景·平视', tensionIntensity=8,
        ),
        make_shot(
            '1-1-10', 4500, '尾钩', doc_id, 'L2', shotKey='c10', firstFrame='@char_02 举起相机',
            actionAndLanding='@char_02 按下快门定格', characterKeys=('char_02', 'char_01'), sceneKey='scene_01',
            speakerKey='char_02',
            speech=ShotDialogueSpec(speakerRef='@char_02', line='米洛！我拍到它们了！真的看见两道亮光！'),
            subjectRefs=(state_ref('@char_02'),), counterpartRefs=('@char_01',), environmentRef=state_ref('@scene_01'),
            shotSizeAndAngle='特写·低角度', tensionIntensity=9,
        ),
    )
    bloated_sb = one_scene(
        '岬湾星轨', '场 1-1 星图校准室', scene_id='1-1',
        overview='观测场景因果时序与多镜聚合验证。',
        assets=sb_compiled.assets,
        expectedSpokenLines=tuple(
            ExpectedSpokenLineSpec(segmentId=f'seg_{i:03d}', line=s.dialogue)
            for i, s in enumerate(confront_shots, 1)
            if s.dialogue
        ),
        shots=confront_shots,
    )
    opt_confront, opt_stats = auto_optimize_storyboard_timing(bloated_sb, max_clip_duration_ms=15000)
    assert opt_stats['splitShotCount'] >= 3
    opt_subshots = opt_confront.scenes[0].shots

    assert all(sh.durationMs <= 7500 for sh in opt_subshots), [f'{s.number}:{s.durationMs}' for s in opt_subshots]
    assert not any(sh.number.startswith('1-1-03a') for sh in opt_subshots)
    l5_opt = run_l5_gate_checklist(opt_confront, locale='zh-CN')
    assert l5_opt.missingDialogueCount == 0
    assert not [it for it in l5_opt.items if it.code == 'l4_monologue_shot_bloated']
    packed_confront = plan_capability_clips(
        opt_confront,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys={'char_01', 'char_02', 'scene_01'},
    )
    assert 4 <= len(packed_confront) <= 6
    assert all(len(cp.shots) >= 2 for cp in packed_confront)
    assert sum(len(cp.shots) >= 3 for cp in packed_confront) >= 3
    total_confront_sec = sum(cp.durationMs for cp in packed_confront) / 1000.0
    assert 50.0 <= total_confront_sec <= 78.0


def test_whole_scene_batches_include_all_source_segments():
    doc_id = uuid4()
    many_segs = tuple(
        SourceSegment(
            segment_id=f'seg_{i:03d}', asset_id=doc_id, locator=f'L{i}',
            kind='dialogue' if i % 3 == 0 else 'action', text=f'第{i}条动作或对白内容',
        )
        for i in range(1, 26)
    )
    big_plan = _anchored_plan('测试剧集', '场 1-1 校准室', many_segs)
    whole_batches = _plan_l4_batches(
        big_plan,
        [
            llm_segment('1-1-seg1', '1-1', '场 1-1 校准室', segmentIds=[s.segment_id for s in many_segs[:12]]),
            llm_segment('1-1-seg2', '1-1', '场 1-1 校准室', segmentIds=[s.segment_id for s in many_segs[12:]]),
        ],
    )
    assert len(whole_batches) == 1
    assert len(whole_batches[0].source_segments) == 25


def test_short_clip_director_instructions_follow_the_script_language():
    en_seg = SourceSegment(
        segment_id='seg_001', asset_id=uuid4(), locator='L1', kind='dialogue', text='Start the star tracker now!',
        speaker_hint='Iris', dialogue_hint='Start the star tracker now!',
    )
    en_plan = _anchored_plan('First Starlight', 'Scene 1-1 North Tower Dome', (en_seg,), 'Iris', locale='en-US')
    en_style_5s = DramaStyleSpec(
        aspectRatio='16:9', stylePreset='urban-realistic', minClipDurationMs=3000, maxClipDurationMs=5000,
    )
    en_p1 = build_skill_l2_l3_messages(en_plan, explicit_title='First Starlight', style=en_style_5s)
    en_p2 = build_skill_whole_scene_messages(
        plan=en_plan,
        style=en_style_5s,
        l2_assets=[llm_asset('char_01', 'character', 'Iris', anchor='34yo astronomer')],
        scene_id='1-1',
        scene_title='Scene 1-1 North Tower Dome',
        l3_segments=({'id': '1-1-seg1', 'sceneId': '1-1', 'event': 'Iris starts the tracker'},),
        source_segments=(en_seg,),
    )
    cjk_re = re.compile(r'[\u4e00-\u9fff]')
    assert not cjk_re.search(en_p1[0]['content']), 'en-US Pass 1 system prompt leaked Chinese!'
    assert not cjk_re.search(en_p2[0]['content']), 'en-US Pass 2 system prompt leaked Chinese!'
    assert 'SHORT-CLIP SINGLE-SHOT MODE' in en_p2[0]['content']


@pytest.fixture
def directed_scene():
    doc_id = uuid4()
    s1 = SourceSegment(segment_id='seg_001', asset_id=doc_id, locator='L1', kind='action', text='志愿者们在校准室核对坐标。')
    s2 = SourceSegment(
        segment_id='seg_002', asset_id=doc_id, locator='L2', kind='dialogue', speaker_hint='米洛',
        dialogue_hint='北塔来电，请核对第二组坐标。', text='米洛：北塔来电，请核对第二组坐标。',
    )
    zh_plan = _anchored_plan('北塔来电', '场 1-1 校准室', (s1, s2), '米洛')
    skill_direct_json = {
        'episodeId': '1',
        'title': '北塔来电',
        'overview': '米洛提醒大家核对坐标。',
        'assets': [
            llm_asset('scene_01', 'scene', '场 1-1 校准室', baseStateLabel='基础场景', anchor='圆形校准室'),
            llm_asset('char_01', 'character', '米洛', baseStateLabel='灰色防风衣态', anchor='35岁观测员'),
            llm_asset(
                'char_02', 'character', '蓝衣志愿者们', isEnsemble=True, baseStateLabel='统一蓝色制服态',
                anchor='统一蓝制服志愿者',
            ),
            llm_asset(
                'prop_01', 'prop', '蓝色星图', isPlotCritical=True, anchor='蓝色星图，后段被铅笔标满数字',
                stateVariants={'initial': '空白星图平铺在台面', 'filled': '星图布满坐标'},
            ),
        ],
        'l3Segments': [
            llm_segment(
                '1-1-seg1', '1-1', '场 1-1 校准室', function='钩子', event='志愿者们核对坐标，米洛提醒。',
                emotionCurve='平静→好奇', budgetSec=9, segmentIds=['seg_001', 'seg_002'],
            ),
        ],
        'scenes': [
            {
                'sceneId': '1-1',
                'title': '场 1-1 校准室',
                'clips': [
                    {
                        'clipId': '1-1-clip1',
                        'sceneBlocking': (
                            '@校准室-基础场景；夜空星光明亮；空间结构：北侧投影幕与中央圆台；统一光色：白光与蓝色投影交织。\n'
                            '人物落位：@蓝衣志愿者们-统一蓝色制服态位于圆台右侧（画内中景），@米洛-灰色防风衣态站在投影幕前（画内后景），面向圆台'
                            '；关键道具：@蓝色星图-完好初态（空白星图平铺在台面）。'
                        ),
                        'audioDirection': '禁 BGM、禁字幕；投影仪低鸣与翻纸声；人声质感：米洛（平静沉稳）。',
                        'shots': [
                            {
                                'number': '1-1-01',
                                'segmentId': '1-1-seg1',
                                'durationMs': 4000,
                                'tensionIntensity': 6,
                                'segmentIds': ['seg_001'],
                                'shotSizeAndAngle': '远景→中景·高机位斜俯',
                                'cameraMove': '自天窗斜向下摇推入圆台',
                                'subjectRefs': [{'assetKey': '@char_02'}],
                                'environmentRef': {'assetKey': '@scene_01'},
                                'propStateRefs': [{'assetKey': '@prop_01', 'stateKey': 'initial'}],
                                'firstFrame': '@char_02 位于 @scene_01 圆台一侧',
                                'shotProse': '星光透过天窗，@char_02 在 @scene_01 圆台展开 @prop_01 开始核对坐标',
                            },
                            {
                                'number': '1-1-02',
                                'segmentId': '1-1-seg1',
                                'durationMs': 5000,
                                'tensionIntensity': 8,
                                'segmentIds': ['seg_002'],
                                'shotSizeAndAngle': '近景·低角度仰拍',
                                'cameraMove': '固定',
                                'subjectRefs': [{'assetKey': '@char_01'}],
                                'environmentRef': {'assetKey': '@scene_01'},
                                'firstFrame': '@char_01 在投影幕前',
                                'shotProse': '@char_01 站在投影幕前抬头提醒众人',
                                'dialogueSpec': {
                                    'speakerRef': '@char_01', 'emotionTone': '平静',
                                    'deliveryMode': 'on_screen', 'line': '北塔来电，请核对第二组坐标。',
                                },
                            },
                        ],
                    }
                ],
            }
        ],
    }
    return zh_plan, skill_direct_json


@pytest.fixture
def sb_direct(directed_scene):
    zh_plan, skill_direct_json = directed_scene
    sb_direct, _, diag_issues = _compile_llm_storyboard_with_diagnostics(
        json.dumps(skill_direct_json, ensure_ascii=False),
        zh_plan,
        explicit_title='北塔来电',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='urban-realistic'),
    )
    assert diag_issues == []
    return sb_direct


def test_blocking_preserves_opening_state_with_or_without_director_prose(sb_direct):
    clips_d = plan_capability_clips(
        sb_direct,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
    )
    assert len(clips_d) == 1
    comp_d = compile_clip_prompts(sb_direct, clips_d[0], locale='zh-CN')
    assert comp_d.l2Block.startswith('【场景与落位】@校准室-基础场景；夜空星光明亮')
    assert '标满数字' not in comp_d.l2Block
    assert '禁 BGM、禁字幕；投影仪低鸣与翻纸声' in comp_d.l5RulesBlock
    assert lint_clean_room_prompt_leaks(comp_d.videoPrompt) == ()

    no_direct_shots = tuple(sh.model_copy(update={'clipSceneBlocking': None, 'clipAudioDirection': None}) for sh in sb_direct.scenes[0].shots)
    sb_fallback = sb_direct.model_copy(update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': no_direct_shots}),)})
    clips_fb = plan_capability_clips(
        sb_fallback,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
    )
    comp_fb = compile_clip_prompts(sb_fallback, clips_fb[0], locale='zh-CN')
    assert '空白星图平铺在台面' in comp_fb.l2Block
    assert '标满数字' not in comp_fb.l2Block


def test_duplicate_dialogue_is_reported_only_for_repeated_turns(sb_direct):
    dup_shot = sb_direct.scenes[0].shots[1].model_copy(update={'number': '1-1-03', 'shotKey': 's01_sh003'})
    sb_dup = sb_direct.model_copy(
        update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': (*sb_direct.scenes[0].shots, dup_shot)}),)}
    )
    l5_dup = run_l5_gate_checklist(sb_dup, locale='zh-CN')
    assert any(it.code == 'l5_duplicate_staged_dialogue' for it in l5_dup.items)
    l5_clean = run_l5_gate_checklist(sb_direct, locale='zh-CN')
    assert not any(it.code == 'l5_duplicate_staged_dialogue' for it in l5_clean.items)


def test_localized_state_tags_and_voice_notes_end_at_word_boundaries():
    doc_id = uuid4()
    en_dome = make_asset('scene_01', 'scene', 'North Tower Dome', baseStateLabel='North Tower Dome Under Soft Moonlight')
    en_iris = make_asset('char_01', 'character', 'Dr. Iris Ash', baseStateLabel='Blue Cotton Vest with Silver Compass on Belt')
    dome_tag, _, _ = resolve_entity_state_tag(en_dome, shot_id='1-1-01', scene_id='1-1', locale='en-US')
    iris_tag, _, _ = resolve_entity_state_tag(en_iris, shot_id='1-1-01', scene_id='1-1', locale='en-US')
    assert dome_tag == '@North Tower Dome-Under-Soft-Moonlight'
    assert not iris_tag.endswith('-wit') and not iris_tag.endswith('-with')
    trimmed_note = _trim_at_clause_boundary('Camera fully focused and aligned beneath an open skylight', 48)
    assert not trimmed_note.endswith(' an') and not trimmed_note.endswith(' beneath')

    cjk_prop_dangling = make_asset('prop_09', 'prop', '手绘星图', stateVariants={'clipped': '被图夹同时夹住顶与底两端，边角翘起'})
    dangling_tag, _, _ = resolve_entity_state_tag(
        cjk_prop_dangling, shot_id='1-1-09', scene_id='1-1', explicit_key='clipped', locale='zh-CN'
    )
    assert not dangling_tag.endswith('与态') and dangling_tag.endswith('态')

    en_speaking_none = make_shot(
        '1-1-01', 4000, 'Shout', doc_id, 'L1', shotProse='Dr. Iris Ash calls out across the dome.',
        characterKeys=('char_01',), sceneKey='scene_01', speakerKey='char_01',
        speech=ShotDialogueSpec(
            speakerRef='@char_01', emotionTone='urgent, breathless', line='Start the star tracker!',
        ),
        clipSceneBlocking=(
            '@North Tower Dome-Under-Soft-Moonlight; moonlight falls across the lens.\n'
            'Cast blocking: @Dr. Iris Ash-Blue-Cotton-Vest.'
        ),
        clipAudioDirection='No BGM, no burned-in subtitles; motor hum, vocal texture: none.',
    )
    sb_en_none = one_scene(
        'First Starlight', 'Scene 1-1 Dome', scene_id='1-1',
        overview='Check vocal texture none repair',
        assets=(en_dome, en_iris),
        shots=(en_speaking_none,),
    )
    comp_en_none = compile_clip_prompts(
        sb_en_none,
        plan_capability_clips(sb_en_none, VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000))[0],
        locale='en-US',
    )
    assert 'vocal texture: none' not in comp_en_none.l5RulesBlock.lower()
    assert 'Dr. Iris Ash' in comp_en_none.l5RulesBlock


def test_monologue_continuations_do_not_repeat_the_opening_action(sb_direct):
    doc_id = uuid4()
    long_3beat = '星轨？我记得，上次校准设备的时候，我们也在两张星空照片中发现了同一颗星星留下的亮线。这回拍到的星星有两颗，我们，需要分别标记它们。'
    mono_sh = make_shot(
        '1-1-01', 14000, '独白', doc_id, 'L1', firstFrame='@char_01 用手指沿着星轨描了一遍',
        actionAndLanding='@char_01 视线移向投影幕', shotProse='@char_01 用手指沿着星轨描了一遍，随后视线移向投影幕',
        characterKeys=('char_01', 'char_02'), sceneKey='scene_01', speakerKey='char_01',
        speech=ShotDialogueSpec(speakerRef='@char_01', line=long_3beat), subjectRefs=(state_ref('@char_01'),),
        counterpartRefs=('@char_02',),
    )
    mono_sb = one_scene(
        '独白测试', '场 1-1 校准室', scene_id='1-1',
        overview='核验三段拆分不克隆画面文案',
        assets=sb_direct.assets,
        shots=(mono_sh,),
    )
    opt_mono, _ = auto_optimize_storyboard_timing(mono_sb, max_clip_duration_ms=15000)
    assert len(opt_mono.scenes[0].shots) >= 3
    assert '用手指沿着星轨描了一遍' not in (opt_mono.scenes[0].shots[2].shotProse or '')
    assert '用手指沿着星轨描了一遍' not in (opt_mono.scenes[0].shots[2].firstFrame or '')


def test_voice_notes_follow_the_current_speaker_only(sb_direct):
    silent_with_bleed = sb_direct.scenes[0].shots[0].model_copy(
        update={'clipAudioDirection': '禁 BGM、禁字幕；投影仪低鸣；人声质感：米洛（平静沉稳）。'}
    )
    sb_silent = sb_direct.model_copy(
        update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': (silent_with_bleed,)}),)}
    )
    comp_silent = compile_clip_prompts(
        sb_silent,
        plan_capability_clips(sb_silent, VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000))[0],
        locale='zh-CN',
    )
    assert '人声质感' not in comp_silent.l5RulesBlock and '投影仪低鸣' in comp_silent.l5RulesBlock

    speaking_with_bleed = sb_direct.scenes[0].shots[1].model_copy(
        update={
            'clipSceneBlocking': sb_direct.scenes[0].shots[0].clipSceneBlocking,
            'clipAudioDirection': '禁 BGM、禁字幕；纸张轻响；人声质感：米洛（平静沉稳）、蓝衣志愿者们（喧哗大喊）。',
        }
    )
    sb_bleed = sb_direct.model_copy(
        update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': (speaking_with_bleed,)}),)}
    )
    comp_bleed = compile_clip_prompts(
        sb_bleed,
        plan_capability_clips(sb_bleed, VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000))[0],
        locale='zh-CN',
    )
    assert '米洛' in comp_bleed.l5RulesBlock and '蓝衣志愿者们' not in comp_bleed.l5RulesBlock


def test_directed_overshoot_fits_the_clip_budget(directed_scene):
    zh_plan, over_budget_json = directed_scene
    over_budget_json['scenes'][0]['clips'][0]['shots'][0]['durationMs'] = 8000
    over_budget_json['scenes'][0]['clips'][0]['shots'][1]['durationMs'] = 8000
    sb_fitted, _, _ = _compile_llm_storyboard_with_diagnostics(
        json.dumps(over_budget_json, ensure_ascii=False),
        zh_plan,
        explicit_title='北塔来电',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='urban-realistic', maxClipDurationMs=15000),
    )
    fitted_clips = plan_capability_clips(
        sb_fitted,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
    )
    assert len(fitted_clips) == 1 and fitted_clips[0].durationMs <= 15000


def test_packed_offscreen_dialogue_keeps_english_audio_instructions():
    source_id = uuid4()
    long_profile = VideoCapabilityProfile(
        minDurationMs=4000, maxDurationMs=15000, targetPackWindowMs=15000, maxReferenceImages=6,
        directReferenceVideo=True, aspectRatios=('9:16', '16:9'),
    )
    eclipse_en = one_scene(
        'Eclipse Watch', '1-1 North Tower Dome', scene_id='1-1',
        overview='Finn and Iris align the telescope before the eclipse.',
        visualMotifPolarity='blue starlight -> amber light on the dial',
        style=DramaStyleSpec(aspectRatio='16:9', stylePreset='none', progressivePlacement=True),
        assets=(
            make_asset(
                'char_01', 'character', 'Iris', anchor='30s astronomer, short dark hair',
                baseOutfit='blue cotton vest',
            ),
            make_asset(
                'char_02', 'character', 'Finn', anchor='40s photographer, silver hair',
                baseOutfit='gray windbreaker',
            ),
            make_asset('scene_01', 'scene', 'North Tower Dome', anchor='observatory dome with a retractable roof'),
            make_asset(
                'prop_01', 'prop', 'Tracking Dial', anchor='silver dial with a red pointer', isPlotCritical=True,
            ),
        ),
        shots=(
            make_shot(
                '1-1-01', 3000, 'Iris reaches for the dial as Finn calls out the time.', source_id,
                'L1', shotKey='en_sh01', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                propKeys=('prop_01',), speakerKey='char_02',
                dialogue='Thirty seconds until the eclipse starts.',
                shotSizeAndAngle='Medium Shot · Eye-Level', cameraMove='Static',
                subjectRefs=(state_ref('@char_01'),), environmentRef=state_ref('@scene_01'),
                propStateRefs=(state_ref('@prop_01'),),
                firstFrame='Inside @scene_01, @char_01 grips @prop_01 beside the telescope.',
                actionAndLanding='@char_01 adjusts @prop_01 while listening in silence.',
                dialogueSpec=ShotDialogueSpec(
                    speakerRef='@char_02', speakerLabel='Finn', emotionTone='urgent',
                    deliveryMode='off_screen', line='Finn: "Thirty seconds until the eclipse starts."',
                ),
                overlayText='ECLIPSE · 00:30', tensionIntensity=7,
            ),
            make_shot(
                '1-1-02', 3000, 'Extreme close-up on the red pointer moving.', source_id, 'L2',
                shotKey='en_sh02', characterKeys=('char_01',), sceneKey='scene_01',
                propKeys=('prop_01',), speakerKey='char_01', shotSizeAndAngle='Close-Up · Low Angle',
                cameraMove='Push in to the dial', subjectRefs=(state_ref('@char_01'),),
                environmentRef=state_ref('@scene_01'), propStateRefs=(state_ref('@prop_01'),),
                firstFrame='@char_01 holds @prop_01 steady beside the eyepiece.',
                actionAndLanding='@char_01 turns @prop_01 until the pointer reaches zero.',
                speech=ShotDialogueSpec(
                    speakerRef='@char_01', speakerLabel='Iris', emotionTone='breathless',
                    deliveryMode='on_screen', line='Target centered.',
                ),
                tensionIntensity=9,
            ),
        ),
    )
    en_clips = plan_capability_clips(eclipse_en, long_profile, available_anchor_keys={'char_01', 'char_02', 'scene_01'})
    assert len(en_clips) == 1
    en_comp = compile_clip_prompts(eclipse_en, en_clips[0], locale='en-US')
    assert '[Scene & Blocking]' in en_comp.videoPrompt
    assert '[Shot Sequence]' in en_comp.videoPrompt
    assert '[Audio Direction]' in en_comp.videoPrompt
    assert 'No BGM, no burned-in subtitles' in en_comp.videoPrompt
    assert not re.search(r'[\u4e00-\u9fff]', en_comp.videoPrompt)
    assert 'Finn: "Finn:' not in en_comp.videoPrompt
    assert lint_clean_room_prompt_leaks(en_comp.videoPrompt) == ()


def test_detached_prop_reconciliation_normalizes_prefixed_and_hyphenated_exclusions():
    doc_id = uuid4()
    raw_shot = make_shot(
        '1-1-01',
        3000,
        '杯子被移走',
        doc_id,
        'L1',
        propKeys=('@prop_01-used', 'prop_red-cup', 'prop_keep'),
        excludedPropKeys=('@prop_01', '@prop_red-cup'),
        dominantSubjectKey='@prop_red-cup-used',
        propStateRefs=(
            state_ref('@prop_01-used', stateKey='used'),
            state_ref('@prop_red-cup-used', stateKey='used'),
            state_ref('@prop_keep', stateKey='clean'),
        ),
        propTransitions=(
            PropTransition(assetKey='@prop_01-used', location='placed'),
            PropTransition(assetKey='@prop_red-cup-used', location='removed'),
            PropTransition(assetKey='@prop_keep', location='held', holderRef='@char_01'),
        ),
        pinnedAssetRevisions={
            '@prop_01@v2-used': 2,
            '@prop_red-cup@v3-used': 3,
            'prop_keep': 1,
        },
        firstFrame='桌上原本有@prop_01-used与@prop_red-cup-used，仅保留@prop_keep。',
    )
    board = Storyboard(
        title='Detached Props',
        overview='Reconcile detached props once registry keys are available.',
        assets=(
            make_asset('char_01', 'character', '角色一'),
            make_asset('prop_01', 'prop', '道具一'),
            make_asset('prop_red-cup', 'prop', '红茶杯'),
            make_asset('prop_keep', 'prop', '保留物'),
        ),
        scenes=(Scene(title='S1', shots=(raw_shot,)),),
    )
    shot = board.scenes[0].shots[0]
    assert shot.excludedPropKeys == ('prop_01', 'prop_red-cup')
    assert shot.propKeys == ('prop_keep',)
    assert tuple(r.assetKey for r in shot.propStateRefs) == ('@prop_keep',)
    assert tuple(t.assetKey for t in shot.propTransitions) == ('@prop_keep',)
    assert shot.dominantSubjectKey is None
    assert shot.pinnedAssetRevisions == {'prop_keep': 1}
    assert collect_shot_referenced_asset_keys(
        shot,
        known_asset_keys=('char_01', 'prop_01', 'prop_red-cup', 'prop_keep'),
    ) == ['prop_keep', 'char_01']

    sibling_board = Storyboard(
        title='Distinct Hyphen Prop Keys',
        overview='Excluding prop_01-used must not erase registered prop_01.',
        assets=(
            make_asset('prop_01', 'prop', '新茶杯'),
            make_asset('prop_01-used', 'prop', '旧茶杯'),
        ),
        scenes=(
            Scene(
                title='S1',
                shots=(
                    make_shot(
                        '1-1-01',
                        3000,
                        '保留新茶杯',
                        doc_id,
                        'L1',
                        propKeys=('prop_01', 'prop_01-used'),
                        excludedPropKeys=('@prop_01-used',),
                        dominantSubjectKey='@prop_01',
                        propStateRefs=(
                            state_ref('@prop_01', stateKey='clean'),
                            state_ref('@prop_01-used', stateKey='worn'),
                        ),
                        propTransitions=(
                            PropTransition(assetKey='@prop_01', location='placed'),
                            PropTransition(assetKey='@prop_01-used', location='removed'),
                        ),
                        pinnedAssetRevisions={'@prop_01@v2': 2, '@prop_01-used@v3': 3},
                    ),
                ),
            ),
        ),
    )
    kept_shot = sibling_board.scenes[0].shots[0]
    assert kept_shot.excludedPropKeys == ('prop_01-used',)
    assert kept_shot.propKeys == ('prop_01',)
    assert kept_shot.dominantSubjectKey == '@prop_01'
    assert tuple(r.assetKey for r in kept_shot.propStateRefs) == ('@prop_01',)
    assert tuple(t.assetKey for t in kept_shot.propTransitions) == ('@prop_01',)
    assert kept_shot.pinnedAssetRevisions == {'@prop_01@v2': 2}
    assert collect_shot_referenced_asset_keys(
        kept_shot,
        known_asset_keys=('prop_01', 'prop_01-used'),
    ) == ['prop_01']


def test_clip_duration_bounds_filter_discrete_tiers_and_reject_inverted_ranges():
    assert (
        compute_compile_clip_duration_ms(
            8000,
            min_clip_ms=4000,
            max_clip_ms=8000,
            supported_durations_sec=(5, 10),
        )
        == 5000
    )
    assert (
        compute_compile_clip_duration_ms(
            4200,
            min_clip_ms=4000,
            max_clip_ms=10000,
            supported_durations_sec=(5, 10),
        )
        == 5000
    )
    with pytest.raises(ValueError, match='No supported clip duration tier'):
        compute_compile_clip_duration_ms(
            3000,
            min_clip_ms=4000,
            max_clip_ms=8000,
            supported_durations_sec=(2, 3),
        )
    with pytest.raises(ValueError, match='No supported clip duration tier'):
        compute_compile_clip_duration_ms(
            5000,
            min_clip_ms=6000,
            max_clip_ms=8000,
            supported_durations_sec=(5, 10),
        )
    with pytest.raises(ValueError, match='min_clip_ms'):
        compute_compile_clip_duration_ms(5000, min_clip_ms=15000, max_clip_ms=5000)

    with pytest.raises(ValueError, match='minClipDurationSec'):
        L1Constitution(minClipDurationSec=15, maxClipDurationSec=5)
    with pytest.raises(ValueError, match='minClipDurationMs'):
        DramaStyleSpec(minClipDurationMs=15000, maxClipDurationMs=5000)

    doc_id = uuid4()
    cross_inverted = Storyboard(
        title='Bounds',
        overview='Cross config bounds check.',
        l1Constitution=L1Constitution(minClipDurationSec=4, maxClipDurationSec=8),
        style=DramaStyleSpec(minClipDurationMs=10000, maxClipDurationMs=12000),
        scenes=(Scene(title='S1', shots=(make_shot('1-1-01', 4000, 'Action', doc_id, 'L1'),)),),
    )
    valid_cross = Storyboard(
        title='Bounds',
        overview='Cross config bounds check.',
        l1Constitution=L1Constitution(minClipDurationSec=4, maxClipDurationSec=8),
        style=DramaStyleSpec(minClipDurationMs=10000),
        scenes=(Scene(title='S1', shots=(make_shot('1-1-01', 4000, 'Action', doc_id, 'L1'),)),),
    )
    assert storyboard_clip_bounds_ms(cross_inverted) == (10000, 12000)
    with pytest.raises(ValueError, match='minClipDurationMs'):
        storyboard_clip_bounds_ms(valid_cross)


def test_foreshadowing_asset_key_citation_excerpt_and_dialogue_rates_align_with_web():
    doc_id = uuid4()
    payload = {
        'title': 'Parity',
        'overview': 'Cross-layer contract round-trip.',
        'assets': [
            {
                'key': 'prop_red-cup',
                'kind': 'prop',
                'name': '红茶杯',
                'description': '带裂纹红茶杯',
            },
            {
                'key': 'prop_coaster',
                'kind': 'prop',
                'name': '软木杯垫',
                'description': '普通软木杯垫',
            },
        ],
        'scenes': [
            {
                'title': 'Scene 1',
                'shots': [
                    {
                        'number': '1-1-01',
                        'durationMs': 4000,
                        'text': '红茶杯放在软木杯垫上。',
                        'propKeys': ['prop_red-cup', 'prop_coaster'],
                        'sources': [
                            {
                                'assetId': str(doc_id),
                                'locator': 'L1',
                                'excerpt': '红茶杯放在桌角。',
                            }
                        ],
                        'foreshadowingTag': {
                            'role': 'plant',
                            'pairId': 'cup-clue',
                            'assetKey': '@prop_red-cup',
                        },
                    }
                ],
            }
        ],
    }
    board = Storyboard.model_validate(payload)
    shot = board.scenes[0].shots[0]
    assert shot.foreshadowingTag == ForeshadowingTag(
        role='plant',
        pairId='cup-clue',
        assetKey='@prop_red-cup',
    )
    assert shot.sources == (
        Citation(assetId=doc_id, locator='L1', excerpt='红茶杯放在桌角。'),
    )
    assert count_prop_shot_references(board.assets[0], board.scenes) == (1, True)
    assert count_prop_shot_references(board.assets[1], board.scenes) == (1, False)

    assert estimate_dialogue_duration_ms('一二三四五六七八九十甲乙丙丁') == 4000
    assert (
        estimate_dialogue_duration_ms(
            'We will never leave anyone behind on this rainy platform.'
        )
        == 4000
    )
    assert (
        estimate_dialogue_duration_ms(
            '快看那边站台的 train leaves at midnight tonight!'
        )
        == 4000
    )

    from opendirector.domain.creation.drama_registry import (
        DramaAssetSpec,
        compute_storyboard_blast_radius,
        select_core_canvas_anchor_keys,
    )
    from opendirector.domain.creation.drama_script import Shot

    blast_board = Storyboard(
        title='Blast Radius Hyphen Key',
        overview='Stale revision check with hyphenated prop key.',
        assets=(
            DramaAssetSpec(key='char_lead-hero', kind='character', name='主角', description='主角设定', revision=1),
            DramaAssetSpec(key='prop_red-cup', kind='prop', name='红茶杯', description='红茶杯设定', revision=4),
        ),
        scenes=(
            Scene(
                title='Scene 1',
                shots=(
                    Shot(
                        number='1-1-01',
                        durationMs=4000,
                        text='主角拿起红茶杯。',
                        sources=(Citation(assetId=doc_id, locator='L1'),),
                        speakerKey='@char_lead-hero@v1-换装态',
                        dialogue='茶杯裂了。',
                        propKeys=('prop_red-cup',),
                        pinnedAssetRevisions={'@prop_red-cup@v3-used': 3},
                    ),
                ),
            ),
        ),
    )
    blast = compute_storyboard_blast_radius(blast_board)
    assert blast.staleShotCount == 1
    assert blast.affectedAssetKeys == ('prop_red-cup',)
    assert blast.staleShots[0].staleRefs[0].pinnedRev == 3
    assert blast.staleShots[0].staleRefs[0].currentRev == 4
    assert 'char_lead-hero' in select_core_canvas_anchor_keys(blast_board)


def test_storyboard_model_copy_reconciles_without_mutating_original_frozen_shots():
    from opendirector.domain.creation.drama_continuity import PropTransition
    from opendirector.domain.creation.drama_registry import DramaAssetSpec, DramaStyleSpec, L1Constitution
    from opendirector.domain.creation.drama_script import Shot, ShotAssetStateRef, storyboard_clip_bounds_ms

    doc_id = uuid4()
    prop_base = DramaAssetSpec(key='prop_01', kind='prop', name='怀表', description='完整怀表', revision=2)
    prop_used = DramaAssetSpec(key='prop_01-used', kind='prop', name='受损怀表', description='裂盖怀表', revision=3)
    orig = Storyboard(
        title='Copy Isolation',
        overview='Shallow model_copy must not mutate original shots.',
        assets=(prop_base, prop_used),
        scenes=(
            Scene(
                title='Scene 1',
                shots=(
                    Shot(
                        number='1-1-01',
                        durationMs=3000,
                        text='主角握紧怀表。',
                        sources=(Citation(assetId=doc_id, locator='L1'),),
                        propKeys=('prop_01',),
                        dominantSubjectKey='prop_01',
                        propStateRefs=(ShotAssetStateRef(assetKey='@prop_01', stateKey='intact'),),
                        propTransitions=(
                            PropTransition(
                                assetKey='@prop_01',
                                location='placed',
                                detail='桌上',
                            ),
                        ),
                        pinnedAssetRevisions={'prop_01': 2},
                        excludedPropKeys=('prop_01-used',),
                    ),
                ),
            ),
        ),
    )

    orig_shot_ref = orig.scenes[0].shots[0]
    copied = orig.model_copy(update={'assets': (prop_base,)})

    assert orig.scenes[0].shots[0] is orig_shot_ref
    assert orig_shot_ref.propKeys == ('prop_01',)
    assert orig_shot_ref.dominantSubjectKey == 'prop_01'
    assert orig_shot_ref.propStateRefs == (ShotAssetStateRef(assetKey='@prop_01', stateKey='intact'),)
    assert len(orig_shot_ref.propTransitions) == 1
    assert orig_shot_ref.pinnedAssetRevisions == {'prop_01': 2}
    assert orig_shot_ref.excludedPropKeys == ('prop_01-used',)

    copied_shot = copied.scenes[0].shots[0]
    assert copied_shot is not orig_shot_ref
    assert copied_shot.propKeys == ()
    assert copied_shot.dominantSubjectKey is None
    assert copied_shot.propStateRefs == ()
    assert copied_shot.propTransitions == ()
    assert copied_shot.pinnedAssetRevisions == {}
    assert copied_shot.excludedPropKeys == ('prop_01',)

    short_style_board = orig.model_copy(update={'style': DramaStyleSpec(maxClipDurationMs=3000)})
    assert storyboard_clip_bounds_ms(short_style_board) == (3000, 3000)
    short_rt_dict = Storyboard.model_validate(short_style_board.model_dump())
    short_rt_json = Storyboard.model_validate_json(short_style_board.model_dump_json())
    assert storyboard_clip_bounds_ms(short_rt_dict) == (3000, 3000)
    assert storyboard_clip_bounds_ms(short_rt_json) == (3000, 3000)
    assert 'minClipDurationMs' not in short_rt_json.style.model_fields_set
    assert DramaStyleSpec(maxClipDurationMs=3000).model_copy(update={'maxClipDurationMs': 8000}).minClipDurationMs == 4000

    conflicting_l1_and_short_style = orig.model_copy(
        update={
            'l1Constitution': L1Constitution(minClipDurationSec=4, maxClipDurationSec=8),
            'style': DramaStyleSpec(maxClipDurationMs=3000),
        }
    )
    for candidate in (
        conflicting_l1_and_short_style,
        Storyboard.model_validate(conflicting_l1_and_short_style.model_dump()),
        Storyboard.model_validate_json(conflicting_l1_and_short_style.model_dump_json()),
    ):
        assert 'minClipDurationMs' not in candidate.style.model_fields_set
        with pytest.raises(ValueError, match='minClipDurationMs'):
            storyboard_clip_bounds_ms(candidate)

    explicit_default_min_override = orig.model_copy(
        update={
            'l1Constitution': L1Constitution(minClipDurationSec=6, maxClipDurationSec=10),
            'style': DramaStyleSpec(minClipDurationMs=4000),
        }
    )
    for candidate in (
        explicit_default_min_override,
        Storyboard.model_validate(explicit_default_min_override.model_dump()),
        Storyboard.model_validate_json(explicit_default_min_override.model_dump_json()),
    ):
        assert storyboard_clip_bounds_ms(candidate) == (4000, 10000)

    assert L1Constitution(maxClipDurationSec=3).minClipDurationSec == 3
