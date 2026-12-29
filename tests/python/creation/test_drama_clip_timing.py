"""Clip timing and header scope across different delivery capabilities."""
from uuid import uuid4

import pytest

from opendirector.application.creation.drama_rule_draft_parser import build_rule_draft_storyboard
from opendirector.domain.creation.drama_clip_planner import (
    VideoCapabilityProfile,
    extract_video_capability_profile,
    plan_capability_clips,
)
from opendirector.domain.creation.drama_diagnostics import build_episode_trim_proposals, run_l5_gate_checklist
from opendirector.domain.creation.drama_prompt_compiler import compile_clip_prompts, compile_shot_prompts
from opendirector.domain.creation.drama_registry import DramaAssetSpec, DramaStyleSpec, build_l1_constitution
from opendirector.domain.creation.drama_script import (
    Citation,
    ExpectedSpokenLineSpec,
    Scene,
    Shot,
    ShotDialogueSpec,
    Storyboard,
    auto_optimize_storyboard_timing,
)


pytestmark = pytest.mark.cpu


def _shot(number, duration, **fields):
    return Shot(
        number=f'1-1-{number:02}', durationMs=duration, text='A quiet pause.',
        firstFrame='A motionless silhouette.', actionAndLanding='The silhouette shifts.',
        sources=(Citation(assetId=uuid4(), locator=f'L{number}'),), **fields,
    )


def _plan(*shots, cap=5000, **fields):
    return Storyboard(
        title='Return', overview='A quiet evening.',
        style=DramaStyleSpec(stylePreset='animation', minClipDurationMs=3000, maxClipDurationMs=cap, maxReferenceImages=1),
        scenes=(Scene(sceneId='1-1', title='Shore', shots=shots),),
        assets=(
            DramaAssetSpec(key='char_01', kind='character', name='Mei'),
            DramaAssetSpec(key='char_02', kind='character', name='Kai'),
        ), **fields,
    )


@pytest.mark.parametrize(('line', 'mode'), [
    ('…The temple lights are fading,  yet the path remains clear… until tomorrow.', 'voiceover'),
    ('最后一颗卫星从地平线消失……  黑暗中只剩下我自己的声音。', 'on_screen'),
    ('The mountain air is still and there is one last mile before the pass.', 'on_screen'),
])
def test_short_model_splits_solo_turn_without_inventing_a_listener(line, mode):
    solo = _shot(
        1, 8000, speakerKey='char_01', characterKeys=('char_01',), dialogue=line,
        dialogueSpec=ShotDialogueSpec(speakerRef='@char_01', line=line, deliveryMode=mode),
        beatGroupId='a', shotProse='A silhouette speaks.',
    )
    plan = _plan(
        solo, expectedSpokenLines=(ExpectedSpokenLineSpec(segmentId='seg_001', speaker='Mei', line=line),),
        l1Constitution=build_l1_constitution(style_preset='animation', locale='en-US'),
    )
    fitted, _ = auto_optimize_storyboard_timing(plan, enforce_limits_only=True)
    shots = fitted.scenes[0].shots
    assert len(shots) >= 2
    assert ''.join(s.dialogueSpec.line for s in shots) == line
    assert all(s.dialogueSpec.speakerRef == '@char_01' and s.dialogueSpec.deliveryMode == mode for s in shots)
    assert all(s.dialogueSpec.isContinuation for s in shots[1:])
    assert all(0 < s.durationMs <= 5000 and 3000 <= s.compileClipDurationMs <= 5000 for s in shots)
    assert all(not s.counterpartRefs and 'Kai' not in s.firstFrame and 'jaw' not in s.actionAndLanding for s in shots)
    assert fitted.l1Constitution.maxClipDurationSec == 5
    assert fitted.l1Constitution.maxReferenceImages == 1
    assert 'photographic' not in fitted.l1Constitution.compiledText
    gate = run_l5_gate_checklist(fitted, locale='en-US')
    assert gate.missingDialogueCount == 0 and not gate.speechOverflowShotIds
    assert not any(it.code == 'l5_cross_clip_severed_dialogue' for it in gate.items)


def test_fitting_uses_slack_only_and_splits_when_speech_floors_exceed_budget():
    speech = 'The lamps dim as the travelers pass beneath the old arch before dawn.'
    first = _shot(1, 6500, dialogue=speech, speakerKey='char_01', beatGroupId='a', clipSceneBlocking='A quiet shore.')
    second = _shot(2, 3500, beatGroupId='a')
    plan = _plan(first, second, cap=8000)
    fitted, _ = auto_optimize_storyboard_timing(plan, enforce_limits_only=True)
    assert fitted.totalDurationMs == 8000
    assert fitted.scenes[0].shots[0].durationMs >= 5500
    assert fitted.scenes[0].shots[1].durationMs >= 2000
    second = second.model_copy(update={'dialogue': speech, 'speakerKey': 'char_02'})
    overflow, _ = auto_optimize_storyboard_timing(_plan(first, second, cap=8000), enforce_limits_only=True)
    clips = plan_capability_clips(overflow, VideoCapabilityProfile(maxDurationMs=8000))
    assert len(clips) == 2 and all(5500 <= cp.durationMs <= 8000 for cp in clips)
    assert not run_l5_gate_checklist(overflow).speechOverflowShotIds


def test_headers_follow_actual_group_on_merge_split_and_unpack():
    first = _shot(1, 2500, beatGroupId='a', clipSceneBlocking='Western bank', clipAudioDirection='Ripples',
                  blockingPosition='Left edge', soundAndEdit='Soft splash')
    second = _shot(2, 3500, beatGroupId='b', clipSceneBlocking='Eastern bank', clipAudioDirection='Bell rings',
                   blockingPosition='Right edge', soundAndEdit='Bell rings')
    merged = _plan(first, second, cap=10000)
    clip, = plan_capability_clips(merged, VideoCapabilityProfile(maxDurationMs=10000))
    compiled = compile_clip_prompts(merged, clip, locale='en-US')
    assert 'Western bank' in compiled.l2Block and 'Eastern bank' in compiled.l2Block
    assert 'Eastern bank' not in compiled.l4VideoBlock and 'Western bank' not in compiled.l4VideoBlock
    assert 'Ripples' in compiled.l5RulesBlock and 'Bell rings' in compiled.l5RulesBlock
    entire = first.model_copy(update={'clipSceneBlocking': 'Both banks', 'clipAudioDirection': 'Soft splash, then Bell rings'})
    split = _plan(entire, second.model_copy(update={'beatGroupId': 'a', 'clipSceneBlocking': None, 'clipAudioDirection': None}))
    for profile, unpacked in [(VideoCapabilityProfile(maxDurationMs=5000), set()), (VideoCapabilityProfile(), {'1-1-01'})]:
        c1, c2 = plan_capability_clips(split, profile, unpacked_shot_keys=unpacked)
        opening = compile_clip_prompts(split, c1, locale='en-US')
        closing = compile_clip_prompts(split, c2, locale='en-US')
        assert 'Both banks' not in opening.l2Block and 'Bell rings' not in opening.l5RulesBlock
        assert 'Soft splash' in opening.l5RulesBlock and 'Left edge' in opening.l2Block
        assert 'Bell rings' in closing.l5RulesBlock and 'Right edge' in closing.l2Block
        assert compile_shot_prompts(split, entire, scene_title='Shore', locale='en-US').videoPrompt == opening.videoPrompt
    assert split.scenes[0].shots[0].clipSceneBlocking == 'Both banks'


def test_l5_and_trim_obey_actual_caps_and_speaker_boundaries():
    first = _shot(1, 4700, speakerKey='char_01', dialogue='Come.')
    second = _shot(2, 4700, speakerKey='char_02', dialogue='Wait.')
    same = second.model_copy(update={'speakerKey': 'char_01'})
    for nxt, cap, expected in [(second, 15000, False), (same, 5000, False), (same, 15000, True)]:
        props = build_episode_trim_proposals(_plan(first, nxt, cap=cap), target_sec=5, actual_sec=9.4)
        assert any(p.action == 'merge' for p in props) is expected
    long = _shot(3, 6000)
    report = run_l5_gate_checklist(_plan(long))
    assert not report.passed and any(it.code == 'l4_exceeds_max_clip_duration' for it in report.items)
    direct = extract_video_capability_profile(
        {'videoCapabilities': {'outputs': [{'durations': [3, 5]}]}, 'frameRoles': [], 'allowedKinds': ['image'], 'maxImages': 1},
        {'allowedKinds': ['image'], 'maxImages': 9},
    )
    assert (direct.minDurationMs, direct.maxDurationMs, direct.maxReferenceImages) == (3000, 5000, 1)


def test_explicit_clip_cap_narrows_supported_tiers_without_changing_model_minimum():
    rules = {'videoCapabilities': {'outputs': [{'durations': [3, 4, 5, 8, 10, 15, 30]}]}}
    defaults = extract_video_capability_profile(rules)
    assert (defaults.minDurationMs, defaults.maxDurationMs) == (3000, 30000)
    short = extract_video_capability_profile(rules, style_max_ms=5000)
    assert short.supportedDurationsSec == (3, 4, 5)
    assert (short.minDurationMs, short.maxDurationMs) == (3000, 5000)
    long = extract_video_capability_profile(rules, style_min_ms=6000, style_max_ms=12000)
    assert long.supportedDurationsSec == (8, 10)
    assert (long.minDurationMs, long.maxDurationMs) == (8000, 10000)


def test_rule_draft_respects_short_model_without_optional_timing_optimization():
    line = 'The mountain air is still, and there is one last mile before the pass.'
    plan = build_rule_draft_storyboard(
        [(uuid4(), 'path.txt', f'Scene 1 Pass\nMei: {line}')], explicit_title='Pass',
        style=DramaStyleSpec(stylePreset='animation', minClipDurationMs=3000, maxClipDurationMs=5000),
    )
    shots = plan.scenes[0].shots
    assert len(shots) == 2 and all(s.durationMs <= 5000 for s in shots)
    assert ''.join(s.dialogueSpec.line for s in shots) == line
    assert shots[1].dialogueSpec.isContinuation
    assert plan.l1Constitution.maxClipDurationSec == 5
    assert not any(it.code == 'l5_cross_clip_severed_dialogue' for it in run_l5_gate_checklist(plan).items)
