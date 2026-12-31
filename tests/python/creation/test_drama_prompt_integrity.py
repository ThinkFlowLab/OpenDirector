"""Exercise the submitted prompt text, including direct prose and structured references."""
import json
from uuid import uuid4

import pytest

from opendirector.application.creation.drama_llm_harness import (
    _expand_raw_l2_asset_items,
    _number_scene_shots,
    rebreak_l3_segment,
)
from opendirector.domain.creation.drama_l1_l5 import (
    L3Segment,
    ShotAssetStateRef,
    ShotDialogueSpec,
    compile_shot_prompts,
    filter_structural_registry_props,
    resolve_at_entity_tokens,
    resolve_state_effective_shot_map,
    resolve_state_for_shot,
    run_l5_gate_checklist,
    scan_at_entity_keys,
    verify_draft_artifact_readback,
)
from opendirector.domain.creation.drama_script import Citation, Scene, Shot, Storyboard
from opendirector.domain.creation.drama_registry import DramaAssetSpec

pytestmark = pytest.mark.cpu


def _shot(number='1-1-01', **changes):
    return Shot(
        number=number, durationMs=4000, text='A', sources=(Citation(assetId=uuid4(), locator='L1'),),
        **changes,
    )


def _plan(assets, *shots):
    return Storyboard(title='A', overview='A', assets=assets, scenes=(Scene(sceneId='1-1', title='A', shots=shots),))


def test_gate_and_readback_resolve_only_registered_scene_ids_with_state_suffix():
    scene = DramaAssetSpec(key='scene_hall', kind='scene', name='Hall', timeStates={'default': 'Day'})
    for key in ('scene_hall', 'scene_hallway'):
        plan = _plan((scene,), _shot(clipSceneBlocking=f'@{key}-default'))
        rejected = key != scene.key
        assert any(i.code == 'l2_unregistered_asset_ref' for i in run_l5_gate_checklist(plan).items) == rejected
        assert any(i.code == 'draft_unresolved_asset_ref'
                   for i in verify_draft_artifact_readback(plan, plan).discrepancies) == rejected


def test_at_ids_have_exact_boundaries_even_while_pruning_direct_prose():
    char = DramaAssetSpec(key='char_01', kind='character', name='明')
    paper = DramaAssetSpec(key='prop_01', kind='prop', name='纸片')
    bell = DramaAssetSpec(key='prop_010', kind='prop', name='铜铃', isPlotCritical=True)
    text = '@char_010举起@prop_010'
    assert scan_at_entity_keys(text, (char.key, paper.key)) == ['@char_010', '@prop_010']
    assert resolve_at_entity_tokens(text, {char.key: char, paper.key: paper}) == '人物举起物品'
    first = _shot(shotProse='@prop_01落地', clipSceneBlocking='@prop_01在右侧', clipAudioDirection='@prop_01轻响')
    second = _shot('1-1-02', shotProse=text)
    assets, scenes = filter_structural_registry_props((char, paper, bell), _plan((), first, second).scenes)
    assert assets == (char, bell)
    edited, intact = scenes[0].shots
    assert (edited.shotProse, edited.clipSceneBlocking, edited.clipAudioDirection) == ('纸片落地', '纸片在右侧', '纸片轻响')
    assert intact.shotProse == text
    issues = run_l5_gate_checklist(_plan(assets, *scenes[0].shots)).items
    assert any(i.code == 'l2_unregistered_asset_ref' and 'char_010' in i.message for i in issues)
    prompt = compile_shot_prompts(_plan(assets, *scenes[0].shots), edited).videoPrompt
    assert '纸片落地' in prompt and '铜铃' not in prompt


@pytest.mark.parametrize(('name', 'line', 'prose', 'expected', 'locale'), [
    ('安', '走', '他走近', '安道：“走”', 'zh-CN'),
    ('安', '走', '小安说：“走”', '安道：“走”', 'zh-CN'),
    ('安', '走', '安说：“走”', '“走”', 'zh-CN'),
    ('Ann', 'Go', 'Gordon turns.', 'Ann says: "Go"', 'en-US'),
    ('Ann', 'Go', 'Anna says: "Go"', 'Ann says: "Go"', 'en-US'),
    ('Ann', 'Go', 'Ann says: "Go now"', 'Ann says: "Go"', 'en-US'),
    ('Ann', 'Go', '@char_01 says: "Go"', 'Ann says: "Go"', 'en-US'),
])
def test_dialogue_requires_matching_speaker_and_whole_quoted_turn(name, line, prose, expected, locale):
    speaker = DramaAssetSpec(key='char_01', kind='character', name=name)
    shot = _shot(shotProse=prose, dialogueSpec=ShotDialogueSpec(speakerRef='@char_01', line=line))
    result = compile_shot_prompts(_plan((speaker,), shot), shot, locale=locale)
    assert result.l4VideoBlock.count(expected) == 1


def test_only_missing_turn_is_added_and_vocal_pruning_keeps_ambient_sound():
    cast = tuple(DramaAssetSpec(key=f'char_{i}', kind='character', name=name) for i, name in enumerate(('Ann', 'Anna')))
    shot = _shot(
        shotProse='Ann says: "Go"',
        dialogueSpec=ShotDialogueSpec(speakerRef='@char_0', line='Ann: Go / Anna: No'),
    )
    prompt = compile_shot_prompts(_plan(cast, shot), shot, locale='en-US')
    assert prompt.l4VideoBlock.count('"Go"') == 1
    assert prompt.l4VideoBlock.count('Anna says: "No"') == 1
    for speaker in (None, ShotDialogueSpec(speakerRef='@char_0', line='Go')):
        for cue in ('none', 'Anna (loud)'):
            shot = _shot(clipAudioDirection=f'vocal texture: {cue}, bell rings', dialogueSpec=speaker)
            prompt = compile_shot_prompts(_plan(cast, shot), shot, locale='en-US')
            assert 'bell rings' in prompt.l5RulesBlock
            assert cue not in prompt.l5RulesBlock


def test_scene_selectors_never_alias_shots_or_persist_past_their_range():
    scene = DramaAssetSpec(key='scene_01', kind='scene', name='庭院', timeStates={'default': '晨', '1-2': '晚'})
    eff = resolve_state_effective_shot_map(_plan((scene,), _shot()))
    assert eff[('scene_01', '1-2')] == (1, 2, 0, '')
    for number, expected in [('1-1-02', '晨'), ('1-1-02a', '晨'), ('1-2-03', '晚'), ('1-3-01', '晨')]:
        assert resolve_state_for_shot(
            scene.timeStates, shot_id=number, scene_id=number.rpartition('-')[0], asset_key=scene.key,
            effective_map=eff, explicit_key='1-2',
        )[1] == expected


def test_inline_state_gates_survive_round_trip_and_l5_checks_final_prompt_blocks():
    [item] = _expand_raw_l2_asset_items([{
        'key': 'prop_01', 'kind': 'prop', 'name': '灯', 'baseStateLabel': '完整态', 'isEnsemble': 'false',
        'stateVariants': {'initial': '完整', '暗': '变暗', '碎裂': {'description': '碎片', 'effectiveFromShot': '1-1-03'}},
        'stateEffectiveShots': {'暗': '1-1-02'},
    }])
    assert item['isEnsemble'] is False
    lamp = DramaAssetSpec.model_validate_json(DramaAssetSpec(**item).model_dump_json())
    assert lamp.stateEffectiveShots == {'暗': '1-1-02', '碎裂': '1-1-03'}
    shots = tuple(
        _shot(number, firstFrame='@灯-碎裂态', shotProse='@灯-碎裂态在左侧', clipSceneBlocking='@灯-碎裂态')
        for number in ('1-1-02', '1-1-02a', '1-1-03')
    )
    plan = _plan((lamp,), *shots)
    for shot in shots:
        prompt = compile_shot_prompts(plan, shot)
        for block in (prompt.l2Block, prompt.l4VideoBlock, prompt.imagePrompt):
            if shot is shots[-1]:
                assert '@灯-碎裂态' in block
            else:
                assert '@灯-暗态' in block and '碎裂' not in block
    issues = run_l5_gate_checklist(plan).items
    assert {i.shotId for i in issues if i.code == 'l5_premature_state_leak'} == {'1-1-02', '1-1-02a'}


def test_numbering_updates_scene_shot_selectors_once_after_insertions():
    [asset] = _expand_raw_l2_asset_items([{
        'kind': 'scene', 'name': 'A',
        'timeStates': {'1-2': 'day', '1-1-02..1-1-03': 'evening', '1-1-03+': 'night'},
        'effectiveFromShot': {'night': '1-1-03'}, 'stateEffectiveShots': {'evening': '1-1-02'},
    }])
    shots = [
        {'number': '1-1-01'}, {'number': '1-1-01a'},
        {'number': '1-1-02', 'environmentRef': {'assetKey': '@scene_01', 'stateKey': '1-1-02..1-1-03'}},
        {'number': '1-1-03'},
    ]
    _number_scene_shots('1-1', shots, [asset])
    assert asset['stateEffectiveShots'] == {'evening': '1-1-03', 'night': '1-1-04'}
    assert asset['timeStates'] == {'1-2': 'day', '1-1-03..1-1-04': 'evening', '1-1-04+': 'night'}
    assert shots[2]['environmentRef']['stateKey'] == '1-1-03..1-1-04'


@pytest.mark.parametrize('mode', ['rule', 'llm'])
def test_rebreak_preserves_direct_fields_and_citations_without_adding_a_listener(mode):
    scene = DramaAssetSpec(
        key='scene_01', kind='scene', name='A',
        timeStates={'default': 'day', 'night': 'moonlight'}, stateEffectiveShots={'night': '1-1-02'},
    )
    direct = {
        'beatGroupId': 'group-a', 'shotProse': 'A shadow settles.', 'clipSceneBlocking': 'High horizon.',
        'clipAudioDirection': 'Silence.', 'blockingPosition': 'Left.', 'facingDirection': 'East.',
    }
    first = _shot(segmentId='s1', firstFrame='The foreground is bright.', **direct)
    second = _shot(
        '1-1-02', segmentId='s1', firstFrame='An empty field.',
        environmentRef=ShotAssetStateRef(assetKey='@scene_01', stateKey='night'),
    )
    seg = L3Segment(
        id='s1', sceneId='1-1', sceneTitle='A', event='The shadow vanishes.',
        shotIds=(first.number, second.number),
    )
    plan = _plan((scene,), first, second).model_copy(update={'l3Segments': (seg,)})

    def rebreak(_config, request):
        old = json.loads(request.messages[1]['content'])['previousShotsInThisSegment']
        return json.dumps({'shots': [old[0], {'firstFrame': 'A bend, then a bird lands.'}, old[1]]})

    result, _ = rebreak_l3_segment(plan, 's1', config={'url': 'https://example.invalid', 'modelId': 'mock'}, parse_mode=mode, llm_complete=rebreak)
    updated = result.scenes[0].shots
    assert all(getattr(updated[0], field) == value for field, value in direct.items())
    assert updated[0].sources == first.sources and updated[-1].sources == second.sources
    assert updated[-1].environmentRef == second.environmentRef
    assert updated[-1].number == scene.stateEffectiveShots['night']
    assert all(not shot.characterKeys and not shot.subjectRefs for shot in updated)
    if mode == 'llm':
        assert updated[1].number == '1-1-01a' and updated[1].firstFrame == 'A bend'
        assert updated[1].sources == first.sources + second.sources
