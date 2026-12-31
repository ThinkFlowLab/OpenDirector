"""Integration checks for silent beats, grouped clip planning and L5 cut checks."""
from uuid import uuid4

import pytest

from opendirector.domain.creation.drama_clip_planner import (
    VideoCapabilityProfile,
    cross_clip_cut_defect,
    plan_capability_clips,
)
from opendirector.domain.creation.drama_diagnostics import build_episode_trim_proposals, run_l5_gate_checklist
from opendirector.domain.creation.drama_script import auto_optimize_storyboard_timing, is_silent_reaction
from opendirector.domain.creation.drama_script import Citation, Scene, Shot, Storyboard
from opendirector.domain.creation.drama_registry import DramaAssetSpec


pytestmark = pytest.mark.cpu


def _shot(index, subject='char_01', duration=4000, **kwargs):
    return Shot(
        number=f'1-1-{index:02}', durationMs=duration,
        sources=(Citation(assetId=uuid4(), locator=f'L{index}'),),
        text='Beat', firstFrame='Still', subjectRefs=({'assetKey': f'@{subject}'},),
        **kwargs,
    )


def _plan(*shots):
    return Storyboard(
        title='Trial', overview='A rehearsal',
        assets=(DramaAssetSpec(key='char_01', name='Ivy', kind='character'),
                DramaAssetSpec(key='char_02', name='Kai', kind='character')),
        scenes=(Scene(title='Stage', sceneId='1-1', shots=shots),),
    )


@pytest.mark.parametrize(('gesture', 'delivery'), [
    ('她攥紧拳头。', {'actionAndLanding': '她冲出起跑线。', 'beatKind': 'action'}),
    ('A glance toward the horizon.', {'dialogueSpec': {'speakerRef': '@char_01', 'line': 'Ready.'}}),
])
def test_move_only_the_lead_in_to_the_next_clip(gesture, delivery):
    prior = _shot(1, 'char_02', 8500, beatGroupId='a', dialogue='Listen.', speakerKey='char_02',
                  clipSceneBlocking='Opening', clipAudioDirection='Only for the old group.')
    reaction = _shot(2, beatGroupId='a', shotProse=gesture, shotSizeAndAngle='近景')
    arrival = _shot(3, duration=6000, beatGroupId='b', clipSceneBlocking='New setup',
                    shotSizeAndAngle='远景', **delivery)
    plan = _plan(prior, reaction, arrival)
    profile = VideoCapabilityProfile()
    clips = plan_capability_clips(plan, profile)
    assert [c.subShotNumbers for c in clips] == [('1-1-01',), ('1-1-02', '1-1-03')]
    assert clips[0].shots[0].clipAudioDirection is None
    assert clips[1].durationMs == 10000
    assert plan.scenes[0].shots[1].durationMs == 4000
    assert 'l5_silent_reaction_duration' in {it.code for it in run_l5_gate_checklist(plan).items}
    fitted, _ = auto_optimize_storyboard_timing(plan, enforce_limits_only=True)
    assert fitted.scenes[0].shots[1].beatKind == 'reaction'
    assert fitted.scenes[0].shots[1].durationMs == 2000
    assert plan_capability_clips(fitted, profile)[1].durationMs == 8000
    assert not any(it.code.startswith('l5_cross_clip_') for it in run_l5_gate_checklist(fitted).items)
    forced = plan_capability_clips(fitted, profile, unpacked_shot_keys={'1-1-03'})
    for locale in ('zh-CN', 'en-US'):
        report = run_l5_gate_checklist(fitted, planned_clips=forced, locale=locale)
        assert any(it.code == 'l5_cross_clip_severed_reaction' and it.severity == 'blocker' for it in report.items)


@pytest.mark.parametrize(('tail', 'head'), [
    ('远景→近景·侧面', '中近景·正面'), ('特写', '近景'), ('Close-up', 'Medium close-up'),
])
def test_detect_only_matching_subjects_at_the_actual_boundary(tail, head):
    a = _shot(1, shotSizeAndAngle=tail, beatGroupId='a')
    b = _shot(2, shotSizeAndAngle=head, beatGroupId='b', clipSceneBlocking='Second angle')
    assert len(plan_capability_clips(_plan(a, b), VideoCapabilityProfile())) == 1
    for safe in [{'dominantSubjectKey': 'char_02'}, {'shotSizeAndAngle': 'Wide shot'},
                 {'continuityFromPrev': 'Years later'}]:
        assert cross_clip_cut_defect(a, b.model_copy(update=safe)) is None
    too_long = _plan(a, b.model_copy(update={'durationMs': 13000}))
    gate = run_l5_gate_checklist(too_long)
    assert any(i.code == 'l5_cross_clip_jump_cut' and i.severity == 'blocker' for i in gate.items)
    short = run_l5_gate_checklist(_plan(a, b), capabilities=VideoCapabilityProfile(maxDurationMs=5000))
    assert any(i.code == 'l5_cross_clip_jump_cut' and i.severity == 'warning' for i in short.items)


def test_reaction_limits_preserve_physical_motion_and_minimum_model_tier():
    glance = _shot(1, duration=900, shotProse='Her eyes narrow.')
    action = _shot(2, duration=5000, shotProse='She glances back and runs through the field.')
    hold = _shot(3, beatKind='hold', shotProse='Grass sways.')
    line = _shot(4, dialogue='Wait.', shotProse='眼神微变。')
    assert not any(is_silent_reaction(s) for s in (action, hold, line))
    fitted, _ = auto_optimize_storyboard_timing(_plan(glance, action, hold))
    assert [s.durationMs for s in fitted.scenes[0].shots] == [900, 5000, 4000]
    lone, = plan_capability_clips(_plan(glance), VideoCapabilityProfile())
    assert (lone.durationMs, lone.compileClipDurationMs) == (900, 4000)


def test_reference_budget_can_prevent_moving_a_gesture_and_repeated_prop_moves_are_not_synthesized():
    gesture = _shot(1, duration=1800, beatKind='reaction')
    line = _shot(2, beatKind='action', counterpartRefs=('@char_02',),
                 dialogue='I am listening.', speakerKey='char_01')
    plan = _plan(gesture, line)
    caps = VideoCapabilityProfile(maxReferenceImages=1)
    clips = plan_capability_clips(plan, caps)
    assert len(clips) == 2 and all(len(c.attachedReferenceKeys) == 1 for c in clips)
    assert any(i.code == 'l5_cross_clip_severed_reaction' for i in run_l5_gate_checklist(plan, capabilities=caps).items)
    transfer = _shot(3, beatKind='action', actionAndLanding='Lifts the parcel.',
                     propTransitions=({'assetKey': 'prop_01', 'location': 'held', 'holderRef': 'char_01'},))
    props = build_episode_trim_proposals(_plan(gesture, line, transfer), target_sec=4, actual_sec=10)
    assert not any(i.action == 'delete' and transfer.number in i.shotNumbers for i in props)
    speech = transfer.model_copy(update={'dialogue': 'We have a long way to travel, and the stars are dim tonight.',
                                          'speakerKey': 'char_01'})
    fitted, _ = auto_optimize_storyboard_timing(_plan(speech), max_clip_duration_ms=5000, enforce_limits_only=True)
    first, *rest = fitted.scenes[0].shots
    assert first.propTransitions == transfer.propTransitions
    assert rest and all(not s.propTransitions and s.beatKind is None for s in rest)


def test_fit_uses_only_bound_reaction_slack_and_does_not_retime_solo_generation():
    prep = _shot(1, beatKind='reaction', duration=2000, beatGroupId='a')
    burst = _shot(2, beatKind='action', duration=13500, beatGroupId='b')
    plan = _plan(prep, burst)
    fitted, _ = auto_optimize_storyboard_timing(plan, enforce_limits_only=True)
    clip, = plan_capability_clips(fitted, VideoCapabilityProfile())
    assert [s.durationMs for s in clip.shots] == [1500, 13500]
    assert clip.shots == fitted.scenes[0].shots
    solo = run_l5_gate_checklist(_plan(prep))
    assert not any(i.code == 'l5_isolated_reaction_padding' for i in solo.items)


@pytest.mark.parametrize(('locale', 'words', 'quiet', 'listeners', 'extra'), [
    ('en-US', 'Ready?', 'lips closed', 'Listeners', 'scoffs'),
    ('zh-CN', '准备好了吗？', '闭唇', '听者', '冷哼'),
])
def test_native_gate_occurs_once_in_audio_and_never_in_visual_blocks(locale, words, quiet, listeners, extra):
    from opendirector.domain.creation.drama_prompt_compiler import compile_clip_prompts, compile_shot_prompts

    pause = _shot(1, beatKind='reaction', beatGroupId='beat', clipAudioDirection='Foley')
    reply = _shot(2, dialogueSpec={'speakerRef': '@char_01', 'line': words},
                  beatGroupId='beat', counterpartRefs=('@char_02',))
    board = _plan(pause, reply)
    clip, = plan_capability_clips(board, VideoCapabilityProfile())
    prompts = compile_clip_prompts(board, clip, locale=locale)
    assert quiet not in prompts.l4VideoBlock and listeners not in prompts.l4VideoBlock
    assert prompts.videoPrompt.count(quiet) == prompts.l5RulesBlock.count(quiet) == 1
    assert extra in prompts.l5RulesBlock and listeners in prompts.l5RulesBlock
    assert prompts.videoPrompt.count(words) == 1 and quiet not in prompts.imagePrompt
    solo = compile_shot_prompts(board, pause, locale=locale)
    assert solo.editDurationMs == 4000 and solo.compileClipDurationMs == 4000
    assert quiet not in solo.l4VideoBlock and extra in solo.l5RulesBlock
    assert solo.l5RulesBlock.count(quiet) == 1
    off = reply.model_copy(update={'dialogueSpec': reply.dialogueSpec.model_copy(update={'deliveryMode': 'off_screen'})})
    off_prompt = compile_shot_prompts(_plan(off), off, locale=locale)
    assert ('off-screen' if locale == 'en-US' else '画外') in off_prompt.l4VideoBlock
    assert quiet not in off_prompt.l4VideoBlock and quiet in off_prompt.l5RulesBlock


def test_multi_reference_native_audio_mode_can_coexist_with_first_frame():
    from opendirector.domain.creation.drama_clip_planner import extract_video_capability_profile
    from opendirector.domain.input_rules import input_rules

    rules = input_rules(dict(kind='video', protocol='happywan_video', modelId='happywan', connectionType='api',
                             url='https://ws-fixture.cn-beijing.maas.aliyuncs.com/api/v1'))
    profile = extract_video_capability_profile(rules, style_min_ms=4000, style_max_ms=15000)
    assert (profile.minDurationMs, profile.maxDurationMs, profile.maxReferenceImages) == (4000, 15000, 50)
    assert profile.directReferenceVideo
    assert not extract_video_capability_profile({**rules, 'videoModes': ['first_frame']}).directReferenceVideo


@pytest.mark.parametrize('framing', ['Medium shot', '中近景', 'Wide shot → Close-up'])
def test_full_turn_makes_room_for_preparation_and_reframes_the_continuation(framing):
    line = ('We used to count the waves and trace the paths the seabirds took across the sky,  '
            'but nobody ever saw them turn until the rain began to fall on the shore last night...')
    prep = _shot(1, duration=2000, beatKind='reaction', beatGroupId='a', dominantSubjectKey='char_01')
    speech = _shot(2, duration=15000, speakerKey='char_01', dominantSubjectKey='char_01',
                   shotSizeAndAngle=framing, beatGroupId='b',
                   dialogueSpec={'speakerRef': '@char_01', 'line': line})
    next_subject = _shot(3, 'char_02', duration=5000, beatGroupId='c', shotSizeAndAngle='Close-up')
    board, _ = auto_optimize_storyboard_timing(_plan(prep, speech, next_subject), enforce_limits_only=True)
    gesture, first, continuation, last = board.scenes[0].shots
    assert first.dialogueSpec.line.endswith(',  ')
    assert first.dialogueSpec.line + continuation.dialogueSpec.line == line
    assert first.dialogueSpec.speakerRef == continuation.dialogueSpec.speakerRef == '@char_01'
    assert continuation.dialogueSpec.isContinuation and continuation.dominantSubjectKey == 'char_01'
    assert gesture.durationMs + first.durationMs <= 15000
    assert not cross_clip_cut_defect(first, continuation)
    assert not cross_clip_cut_defect(continuation, last)
    clips = plan_capability_clips(board, VideoCapabilityProfile())
    assert clips[0].subShotNumbers == (gesture.number, first.number)
    assert clips[1].shots[0].number == continuation.number
    assert not any(i.code.startswith(('l5_cross_clip_', 'l5_isolated_reaction')) for i in run_l5_gate_checklist(board).items)


@pytest.mark.parametrize(('locale', 'voice', 'effect'), [
    ('en-US', 'someone chuckles', 'leaves rustle'),
    ('zh-CN', '众人吆喝', '流水声'),
])
@pytest.mark.parametrize('field', ['clipAudioDirection', 'soundCue'])
def test_silent_gate_rejects_unscripted_vocals_but_keeps_foley(locale, voice, effect, field):
    from opendirector.domain.creation.drama_prompt_compiler import compile_shot_prompts

    silent = _shot(1, **{field: f'{voice}, {effect}'})
    prompt = compile_shot_prompts(_plan(silent), silent, locale=locale)
    assert voice not in prompt.videoPrompt and effect in prompt.videoPrompt


def test_native_gate_follows_the_quote_without_an_extra_delivery_cue():
    from opendirector.domain.creation.drama_prompt_compiler import compile_shot_prompts

    shot = _shot(1, clipAudioDirection='Voice quality is calm.',
                 dialogueSpec={'speakerRef': '@char_01', 'line': 'Begin.', 'emotionTone': 'calm'})
    prompt = compile_shot_prompts(_plan(shot), shot, locale='en-US')
    assert prompt.l4VideoBlock.endswith('"Begin."')
    assert 'Only the named speaker' in prompt.l5RulesBlock
    assert 'vocal texture:' not in prompt.l5RulesBlock.lower()


def test_l5_blocks_truncated_visuals_but_preserves_complete_audio_gate():
    shots = [_shot(i, beatGroupId='shared', shotProse='The tide rises. ' * 460) for i in (1, 2, 3)]
    board = _plan(*shots)
    clip, = plan_capability_clips(board, VideoCapabilityProfile())
    check = run_l5_gate_checklist(board, planned_clips=(clip,), locale='en-US')
    from opendirector.domain.creation.drama_prompt_compiler import compile_clip_prompts, render_video_prompt

    result = compile_clip_prompts(board, clip, locale='en-US')
    styled = render_video_prompt(result.l2Block, result.l4VideoBlock, result.l5RulesBlock, 'Art ' * 1000)
    assert len(styled) <= 20000 and styled.endswith(result.l5RulesBlock)
    assert 'No BGM, no burned-in subtitles' in styled and 'No extra voices' in styled
    assert any(item.code == 'l5_truncated_visual_direction' and item.severity == 'blocker' for item in check.items)


@pytest.mark.parametrize(('gesture', 'movement'), [
    ('她垂眼打量，唇角微抿。', '她走下台阶，垂眼打量。'),
    ('He glances up.', 'He glances down and walks across the deck.'),
])
def test_explicit_action_retains_authored_duration_even_with_a_micro_gesture(gesture, movement):
    look = _shot(1, duration=3500, beatKind='action', shotProse=gesture)
    move = _shot(2, duration=3500, beatKind='action', shotProse=movement)
    assert not is_silent_reaction(look) and not is_silent_reaction(move)
    board, _ = auto_optimize_storyboard_timing(_plan(look, move), enforce_limits_only=True)
    assert [s.durationMs for s in board.scenes[0].shots] == [3500, 3500]


@pytest.mark.parametrize(('levels', 'expected'), [
    ([4, 8, 9, 9, 7, 9], False), ([4, 8, 9, 9, 8, 9], True), ([4, 9, 9, 9, 9], True),
])
def test_breather_compares_with_the_actual_first_peak(levels, expected):
    board = _plan(*(_shot(i, tensionIntensity=n) for i, n in enumerate(levels, 1)))
    codes = {item.code for item in run_l5_gate_checklist(board).items}
    assert ('l4_curve_missing_breather' in codes) is expected


def test_prop_insert_keeps_the_preparatory_reaction_with_its_performer():
    glance = _shot(1, duration=1500, beatKind='reaction', dominantSubjectKey='@char_01')
    insert = _shot(2, beatKind='action', dominantSubjectKey='@prop_01', shotProse='Ivy taps the key.')
    assert cross_clip_cut_defect(glance, insert) == 'l5_cross_clip_severed_reaction'
    assert not cross_clip_cut_defect(glance, _shot(2, 'char_02', beatKind='action', dominantSubjectKey='@prop_01'))


@pytest.mark.parametrize(('locale', 'gesture', 'line'), [
    ('en-US', 'Ivy chuckles softly, then nods.', 'Who chuckles softly?'),
    ('zh-CN', '她轻笑出声，望向远方。', '谁在轻笑出声？'),
])
def test_spoken_gesture_cannot_add_a_second_vocal_take(locale, gesture, line):
    from opendirector.domain.creation.drama_prompt_compiler import compile_shot_prompts
    shot = _shot(1, shotProse=gesture, dialogueSpec={'line': line, 'speakerRef': '@char_01'})
    prompt = compile_shot_prompts(_plan(shot), shot, locale=locale)
    assert line in prompt.videoPrompt and gesture not in prompt.videoPrompt
    assert prompt.videoPrompt.count('chuckles softly' if locale == 'en-US' else '轻笑出声') == 1


@pytest.mark.parametrize(('locale', 'direction', 'effect', 'line'), [
    ('en-US', 'chuckles', 'caption sound', 'She chuckles.'),
    ('zh-CN', '一声冷笑', '画面下方叠字', '他一声冷笑。'),
])
def test_delivery_hints_and_foley_do_not_override_the_vocal_gate(locale, direction, effect, line):
    from opendirector.domain.creation.drama_prompt_compiler import compile_shot_prompts
    shot = _shot(1, soundAndEdit=effect, dialogueSpec={'line': line, 'speakerRef': '@char_01', 'emotionTone': direction})
    prompt = compile_shot_prompts(_plan(shot), shot, locale=locale)
    assert prompt.videoPrompt.count(direction) == 1 and line in prompt.videoPrompt
    assert effect not in prompt.videoPrompt


def test_keep_authored_framing_at_an_off_screen_cutaway_inside_a_clip():
    previous = _shot(1, beatGroupId='beat', shotSizeAndAngle='Medium shot')
    next_shot = _shot(2, beatGroupId='beat', shotSizeAndAngle='Medium shot',
                      dialogueSpec={'line': 'Wait.', 'speakerRef': '@char_02', 'deliveryMode': 'off_screen'})
    result, _ = auto_optimize_storyboard_timing(_plan(previous, next_shot), enforce_limits_only=True)
    a, b = result.scenes[0].shots
    assert a.shotSizeAndAngle == b.shotSizeAndAngle == "Medium shot"


def test_reverse_angle_cannot_displace_the_following_reaction_from_its_turn():
    board = _plan(
        _shot(1, 'char_02', 1600, beatGroupId='a', beatKind='action', shotSizeAndAngle='Wide shot'),
        _shot(2, 'char_02', 6500, beatGroupId='a', shotSizeAndAngle='Close-up',
              dialogueSpec={'speakerRef': '@char_02', 'line': 'Listen.'}),
        _shot(3, 'char_01', 6000, beatGroupId='a', shotSizeAndAngle='Medium close-up',
              dialogueSpec={'speakerRef': '@char_02', 'line': 'Now.', 'isContinuation': True, 'deliveryMode': 'off_screen'}),
        _shot(4, 'char_01', 1600, beatGroupId='b', shotSizeAndAngle='Close-up', beatKind='reaction'),
        _shot(5, 'char_01', 4000, beatGroupId='b', shotSizeAndAngle='Medium close-up',
              dialogueSpec={'speakerRef': '@char_01', 'line': 'Ready.'}),
    )
    fitted, _ = auto_optimize_storyboard_timing(board, enforce_limits_only=True)
    left, right = plan_capability_clips(fitted, VideoCapabilityProfile())
    assert right.subShotNumbers == ('1-1-04', '1-1-05')
    assert not cross_clip_cut_defect(left.shots[-1], right.shots[0])
