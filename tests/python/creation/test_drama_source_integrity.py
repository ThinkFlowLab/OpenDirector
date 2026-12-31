"""Script headers, source ordering and still-image isolation across director passes."""
import json
from uuid import uuid4

import pytest

from opendirector.application.creation import drama_llm_harness as harness
from opendirector.application.creation import drama_rule_draft_parser as parser
from opendirector.application.creation.drama_director_skill import (
    build_skill_l2_l3_messages,
    build_skill_single_pass_messages,
    build_skill_whole_scene_messages,
)
from opendirector.domain.creation.drama_diagnostics import (
    run_l5_gate_checklist,
    verify_draft_artifact_readback,
)
from opendirector.domain.creation.drama_prompt_compiler import compile_shot_prompts
from opendirector.domain.creation.drama_registry import DramaStyleSpec
from opendirector.domain.creation.drama_script import Storyboard


pytestmark = pytest.mark.cpu


def anchored(documents, title=None):
    return harness.extract_anchored_segments(
        documents, explicit_title=title, locale=None,
        extract_table_rows_fn=parser.extract_table_rows,
        find_shot_table_header_fn=parser.find_shot_table_header,
        split_names_fn=parser.split_entity_names,
        is_total_row_fn=parser.is_total_row,
        parse_duration_ms_fn=parser.parse_duration_ms,
    )


@pytest.mark.parametrize('as_docx', [False, True])
def test_header_metadata_is_never_a_character(as_docx):
    text = 'Silent Reed\nTitle: Silent Reed\n# Silent Reed\nEpisode 1: Return\nScene 1-1 Courtyard\nMei: Go\nTitle Keeper: Hold'
    docs = [(uuid4(), 'script', {'text': text} if as_docx else text)]
    plan = anchored(docs, 'Silent Reed')
    assert [d.speaker for d in plan.expected_dialogues] == ['Mei', 'Title Keeper']
    assert list(plan.character_hints) == ['Mei', 'Title Keeper']
    rule = parser.build_rule_draft_storyboard(docs, explicit_title='Silent Reed', style=DramaStyleSpec())
    assert [a.name for a in rule.assets if a.kind == 'character'] == ['Mei', 'Title Keeper']
    assert [sh.dialogue for sc in rule.scenes for sh in sc.shots] == ['Go', 'Hold']


@pytest.mark.parametrize('cap', [5000, 8000, 10000, 15000])
@pytest.mark.parametrize('script', [
    '场 1-1 星云\n△ 探测器悬在轨道中央。\n△ 指示光熄灭。\n△ 一圈脉冲向外扩散。',
    'Scene 1-1 Bamboo grove\nMei practices a sword form.\nMei: I have no wish to duel.',
])
def test_skill_follows_source_medium_and_runtime(script, cap):
    plan = anchored([(uuid4(), 'scene', script)])
    style = DramaStyleSpec(stylePreset='animation', maxClipDurationMs=cap, maxReferenceImages=2)
    for system, user in (
        build_skill_l2_l3_messages(plan, explicit_title=None, style=style),
        build_skill_single_pass_messages(plan, explicit_title=None, style=style),
        build_skill_whole_scene_messages(plan=plan, style=style, l2_assets=[], scene_id='1-1',
                                         scene_title='', l3_segments=[], source_segments=plan.segments),
    ):
        message = system['content']
        assert f'{cap // 1000}s' in message
        payload = json.loads(user['content'].split(':\n', 1)[1])
        assert payload['stylePreset'] == 'animation' and payload['maxReferenceImages'] == 2
        assert not any(token in message.lower() for token in (
            '14s', '古堡', '制服', '暴雪', '砸物', '楼梯', '看表', '对手', '对峙',
            'reactor', 'guards', 'troopers', 'catwalk', 'strobe', 'confrontation', 'live-action',
        ))
        if 'shots": [' in message:
            example = json.loads(message[message.index('{\n  "sceneId"'):])
            shot = example['clips'][0]['shots'][0]
            assert shot['durationMs'] <= cap
            assert shot['firstFrame'] != shot['shotProse']


def compile_scene(plan, shots, assets):
    data = {'assets': assets, 'scenes': [{'title': assets[0]['name'], 'sceneId': '1-1', 'shots': shots}]}
    board, _, issues = harness._compile_llm_storyboard_with_diagnostics(
        json.dumps(data), plan, explicit_title=None, allow_unresolved=True,
        style=DramaStyleSpec(stylePreset='animation', minClipDurationMs=3000, maxClipDurationMs=5000,
                            maxReferenceImages=1),
    )
    return Storyboard.model_validate_json(board.model_dump_json()), issues


def test_three_silent_action_beats_and_static_animation_opening():
    plan = anchored([(uuid4(), '轨道', '△ 舱门紧闭。\n△ 舱门滑开。\n△ 光束穿过舱室。')])
    assets = [dict(key='scene_01', kind='scene', name='轨道舱', anchor='圆形舱室')]
    shots = [dict(number=f'1-1-0{i}', segmentIds=[seg.segment_id], durationMs=4000,
                  firstFrame=frame, shotProse=motion, environmentRef={'assetKey': '@scene_01'},
                  clipSceneBlocking='舱门紧闭，随后滑开，光束穿过舱室。', beatGroupId=str(i))
             for i, (seg, frame, motion) in enumerate(zip(
                 plan.segments, ['舱门紧闭', '舱门留有一条细缝', '舱门敞开'],
                 ['门缝亮起', '舱门滑开', '光束穿过舱室']), 1)]
    board, issues = compile_scene(plan, shots, assets)
    assert not issues
    assert board.l1Constitution.maxClipDurationSec == 5
    assert board.l1Constitution.minClipDurationSec == 3
    assert board.l1Constitution.maxReferenceImages == 1
    prompts = compile_shot_prompts(board, board.scenes[0].shots[0])
    assert '舱门紧闭' in prompts.imagePrompt and '动画' in prompts.imagePrompt
    assert all(word not in prompts.imagePrompt for word in ('亮起', '滑开', '光束', '实拍'))
    assert '门缝亮起' in prompts.videoPrompt
    mixed = '舱门紧闭，随后滑开，光束穿过舱室。'
    edited = board.scenes[0].shots[0].model_copy(update={'firstFrame': mixed, 'shotProse': mixed})
    still = compile_shot_prompts(board, edited).imagePrompt
    assert '舱门紧闭' in still and '滑开' not in still and '光束' not in still
    assert verify_draft_artifact_readback(board, board).passed
    for invalid in (shots[::2], [shots[0], shots[2], shots[1]]):
        assert harness._diagnose_scene_l4_output(invalid, plan.segments, assets)
        broken, issues = compile_scene(plan, invalid, assets)
        assert any('Source beats' in issue for issue in issues)
        assert not run_l5_gate_checklist(broken).passed
    broken, issues = compile_scene(plan, [dict(shots[0], firstFrame=None), *shots[1:]], assets)
    assert any('firstFrame' in issue for issue in issues)
    assert not broken.scenes[0].shots[0].visualPrompt
    assert not verify_draft_artifact_readback(board, broken).passed


def test_speaker_order_and_repeated_short_turns_are_consumed_once():
    plan = anchored([(uuid4(), 'script', 'Mei: Go\nLan: Go\nMei: Go')])
    assets = [dict(key='scene_01', kind='scene', name='Grove'),
              dict(key='char_01', kind='character', name='Mei'),
              dict(key='char_02', kind='character', name='Lan')]
    shots = [dict(number=f'1-1-0{i}', segmentIds=[s.segment_id], durationMs=4000,
                  firstFrame='A still grove', actionAndLanding='Leaves flutter.',
                  environmentRef={'assetKey': '@scene_01'},
                  dialogueSpec={'speakerRef': '@char_02' if i == 2 else '@char_01', 'line': 'Go'})
             for i, s in enumerate(plan.segments, 1)]
    shots[0]['shotSizeAndAngle'] = (
        'Wide establishing shot from the very edge of the grove, looking down toward the clearing.'
    )
    board, issues = compile_scene(plan, shots, assets)
    assert not issues
    assert board.scenes[0].shots[0].shotSizeAndAngle == shots[0]['shotSizeAndAngle']
    assert board.scenes[0].shots[0].shotSize is None
    for wrong in ({'line': 'Go', 'speakerRef': '@char_01'},
                  {'line': 'Gordon', 'speakerRef': '@char_02'}, None):
        invalid = [shots[0], dict(shots[1], dialogueSpec=wrong), shots[2]]
        assert harness._diagnose_scene_l4_output(invalid, plan.segments, assets)
        board, issues = compile_scene(plan, invalid, assets)
        assert any('dialogue coverage' in issue for issue in issues)
        assert run_l5_gate_checklist(board).missingDialogueCount


@pytest.mark.parametrize('text', [
    '场 1-1 温室\n阿竹：我听见一场雨，正在从树梢上慢慢地走过。',
    'Scene 1-1 Observatory\nSam: We can see more constellations if we wait until the moon goes down.',
])
def test_whole_scene_director_receives_spoken_budget_and_safe_optional_state_catalog(text):
    plan = anchored([(uuid4(), 'scene', text)])
    system, user = build_skill_whole_scene_messages(
        plan=plan, style=DramaStyleSpec(), scene_id='1-1', scene_title='',
        l2_assets=[
            {'key': 'prop_01', 'kind': 'prop', 'name': 'A', 'stateVariants': ['plain']},
            {'key': 'prop_02', 'kind': 'prop', 'name': 'B', 'stateVariants': {'initial': 'plain'}},
        ],
        l3_segments=[], source_segments=plan.segments,
    )
    payload = json.loads(user['content'].split(':\n', 1)[1])
    first, second = payload['registeredL2Assets']
    assert 'stateKeys' not in first and second['stateKeys'] == ['initial']
    assert payload['mandatorySpokenLinesChecklist'][0]['spokenDurationMs'] > 3000
    assert all(field in system['content'] for field in ('beatGroupId', 'propStateRefs', 'isContinuation', 'off_screen'))


@pytest.mark.parametrize('text', [
    '场 1-1 温室\n阿竹：我听见一场雨，正在从树梢上慢慢地走过。我还能听见虫鸣，沿着山谷传到这里。',
    'Scene 1-1 Observatory\nSam: We can see more constellations if we wait until the moon goes down.  Look again...',
])
def test_repair_uses_the_same_verbatim_shot_checklist_and_source_ids(text):
    from opendirector.application.creation.drama_director_skill import build_skill_scene_repair_messages

    plan = anchored([(uuid4(), 'scene', text)])
    args = dict(plan=plan, style=DramaStyleSpec(maxClipDurationMs=5000), scene_id='1-1', scene_title='',
                l2_assets=[], source_segments=plan.segments, l3_segments=[{'id': '1-1-seg1'}])
    system, user = build_skill_whole_scene_messages(**args)
    retry_system, repair = build_skill_scene_repair_messages(**args, issues=['gap'], existing_shots=[])
    for message in (system, retry_system):
        assert all(key in message['content'] for key in (
            'sceneBlocking', 'firstFrame', 'shotProse', 'actionAndLanding', 'propStateRefs',
            'propTransitions', 'location', 'holderRef', 'detail', 'held|ground|removed|installed|placed',
        ))
    original = json.loads(user['content'].split(':\n', 1)[1])
    retry = json.loads(repair['content'])
    rows = original['mandatorySpokenLinesChecklist']
    assert retry['mandatorySpokenLinesChecklist'] == rows
    assert retry['batchL3Segments'] == original['batchL3Segments']
    assert retry['requiredSourceIdsInOrder'] == original['requiredSourceIdsInOrder']
    line, = (s for s in plan.segments if s.kind == 'dialogue')
    assert len(rows) > 1 and ''.join(r['line'] for r in rows) == line.dialogue_hint
    assert [(r['id'], r['isContinuation']) for r in rows] == [(line.segment_id, i > 0) for i in range(len(rows))]
    assert all(0 < row['spokenDurationMs'] <= 5000 for row in rows)


@pytest.mark.parametrize(('text', 'expected', 'locale'), [
    ('灰蓝色海面，字幕浮现：第二天，黎明。', '灰蓝色海面。', 'zh-CN'),
    ('她放下书，字幕贴出身份。', '她放下书。', 'zh-CN'),
    ('An empty beach, caption reads: Tuesday, dawn.', 'An empty beach.', 'en-US'),
    ('灰蓝色海面，底部字幕条留白', '灰蓝色海面', 'zh-CN'),
    ('An empty beach, reserved space for captions', 'An empty beach', 'en-US'),
])
def test_caption_reservations_do_not_leak_into_the_composition(text, expected, locale):
    from opendirector.domain.creation.drama_registry import strip_burned_in_text_prose
    assert strip_burned_in_text_prose(text, locale=locale) == expected


def test_scene_repair_rejects_actor_motion_in_the_prop_ledger():
    plan = anchored([(uuid4(), 'scene', '△ 风筝落地。')])
    assets = [dict(key='scene_01', kind='scene', name='山坡'), dict(key='prop_01', kind='prop', name='风筝'),
              dict(key='char_01', kind='character', name='阿竹')]
    shot = dict(number='1-1-01', segmentIds=[plan.segments[0].segment_id], firstFrame='风筝悬在半空',
                shotProse='风筝落地', environmentRef={'assetKey': '@scene_01'})
    for key, holder, valid in [
        ('prop_01', 'char_01', True), ('char_01', None, False), ('prop_01', 'scene_01', False),
    ]:
        move = dict(assetKey=key, location='held' if holder else 'ground', holderRef=holder)
        issues = harness._diagnose_scene_l4_output([dict(shot, propTransitions=[move])], plan.segments, assets)
        assert bool(issues) is not valid
    invalid = dict(shot, propTransitions=[dict(assetKey='prop_01', location='in transit')])
    issues = harness._diagnose_scene_l4_output([invalid], plan.segments, assets)
    assert any('propTransitions' in issue and 'location' in issue for issue in issues)


@pytest.mark.parametrize('cap', [5000, 15000])
@pytest.mark.parametrize('sources', [
    ('场 1-1 轨道站\n△ 巡检机器人接近舱口。\n小试：等等！', '场 1-1 桃花源\n△ 舞者退到檐下。\n阿岚：停下！'),
    ('Scene 1-1 River\nA swordswoman steps down.\nAria: Wait!', 'Scene 1-1 Moon\nAn antenna tilts.\nNico: Move!'),
])
def test_same_language_and_budget_use_the_same_direction_across_genres(cap, sources):
    from opendirector.application.creation.drama_director_skill import build_skill_scene_repair_messages

    def instructions(text):
        plan = anchored([(uuid4(), 'script', text)])
        style = DramaStyleSpec(maxClipDurationMs=cap)
        args = dict(plan=plan, style=style, scene_id='1-1', scene_title='', l2_assets=[],
                    source_segments=plan.segments, l3_segments=[])
        return (
            build_skill_l2_l3_messages(plan, explicit_title=None, style=style)[0],
            build_skill_whole_scene_messages(**args)[0],
            build_skill_scene_repair_messages(**args, issues=['gap'], existing_shots=[])[0],
        )

    assert instructions(sources[0]) == instructions(sources[1])


@pytest.mark.parametrize('locale', ['zh-CN', 'en-US'])
def test_director_examples_keep_appearance_out_of_physical_transitions(locale):
    import re
    from opendirector.application.creation.drama_director_skill import continuity_rules
    from opendirector.domain.creation.drama_continuity import PropTransition
    from opendirector.domain.creation.drama_l1_l5 import ShotAssetStateRef

    examples = re.findall(r'\{[^{}]+\}', continuity_rules(locale))
    appearance, location = map(json.loads, examples)
    ref = ShotAssetStateRef.model_validate(appearance)
    move = PropTransition.model_validate(location)
    assert ref.assetKey == move.assetKey and ref.stateKey and move.holderRef and move.detail
