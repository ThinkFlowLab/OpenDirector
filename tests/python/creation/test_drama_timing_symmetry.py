"""Silent visual timing must be independent of narration and single-shot packing."""
from uuid import uuid4

import pytest

from opendirector.domain.creation.drama_clip_planner import (
    VideoCapabilityProfile,
    cross_clip_cut_defect,
    plan_capability_clips,
)
from opendirector.domain.creation.drama_diagnostics import run_l5_gate_checklist
from opendirector.domain.creation.drama_script import (
    Citation,
    DramaAssetSpec,
    Scene,
    Shot,
    Storyboard,
    auto_optimize_storyboard_timing,
    fit_silent_reaction,
)


pytestmark = pytest.mark.cpu


def _shot(i, *, actor=True, duration=4000, **fields):
    return Shot(
        number=f'1-1-{i:02}', text='Silent beat', durationMs=duration,
        sources=(Citation(assetId=uuid4(), locator=f'L{i}'),), sceneKey='shore',
        environmentRef={'assetKey': '@shore'}, dominantSubjectKey='@pilot' if actor else '@shore',
        subjectRefs=({'assetKey': '@pilot'},) if actor else (),
        shotSizeAndAngle='Close-up' if actor else 'Wide shot', firstFrame='Sky above the coast.',
        **fields,
    )


def _board(*shots):
    return Storyboard(
        title='Crossing', overview='A crossing',
        assets=(DramaAssetSpec(key='pilot', name='Rio', kind='character'),
                DramaAssetSpec(key='lamp', name='Light', kind='prop'),
                DramaAssetSpec(key='shore', name='Coast', kind='scene')),
        scenes=(Scene(title='Shore', sceneId='1-1', shots=shots),),
    )


@pytest.mark.parametrize(('opening', 'action'), [
    ('A beacon blinks in mist.', 'Light glances across the water.'),
    ('薄雾在眨眼间散尽。', '海岸线延伸到视线尽头。'),
])
def test_castless_montage_preserves_wide_composition_across_forced_cut(opening, action):
    shots = [_shot(i, actor=False, duration=8000, shotProse=text) for i, text in enumerate((opening, action), 1)]
    assert all(fit_silent_reaction(sh) is sh for sh in shots)
    assert not cross_clip_cut_defect(*shots)
    fitted, _ = auto_optimize_storyboard_timing(_board(*shots), enforce_limits_only=True)
    clips = plan_capability_clips(fitted, VideoCapabilityProfile())
    assert [c.durationMs for c in clips] == [8000, 8000]
    assert [c.shots[0].shotSizeAndAngle for c in clips] == ['Wide shot', 'Wide shot']
    assert not any(i.code.startswith('l5_cross_clip_') for i in run_l5_gate_checklist(fitted).items)


@pytest.mark.parametrize(('action', 'prose'), [
    ('Rio winds the spool.', 'Rio glances down as the spool spins.'),
    ('她转动绞盘收紧绳索。', '她视线始终对着绞盘，绳索一圈圈绕紧。'),
])
def test_silent_action_and_held_look_retain_authored_timing(action, prose):
    movement = _shot(1, beatKind='action', actionAndLanding=action, shotProse=prose)
    hold = _shot(2, beatKind='hold', shotProse='Rio gazes at the horizon.')
    fitted, _ = auto_optimize_storyboard_timing(_board(movement, hold), enforce_limits_only=True)
    assert [(s.durationMs, s.beatKind) for s in fitted.scenes[0].shots] == [(4000, 'action'), (4000, 'hold')]


def test_narration_over_moving_landscapes_is_not_a_reverse_angle_or_visible_delivery():
    prep = _shot(1, beatKind='reaction', duration=1800, beatGroupId='A')
    shots = [
        _shot(i, duration=3000, actor=False, cameraMove='Pan', beatGroupId='B',
              dialogueSpec={'speakerRef': '@pilot', 'line': line, 'deliveryMode': 'voiceover', 'isContinuation': i > 2})
        for i, line in enumerate(('From far away,', 'the hills looked small,', 'the horizon endless,', 'the sea calm.'), 2)
    ]
    assert not cross_clip_cut_defect(prep, shots[0])
    fitted, _ = auto_optimize_storyboard_timing(_board(prep, *shots), enforce_limits_only=True)
    gesture, *narration = fitted.scenes[0].shots
    assert gesture.beatGroupId == 'A'
    assert [sh.dialogueSpec for sh in narration] == [sh.dialogueSpec for sh in shots]
    assert all(sh.cameraMove == 'Pan' and sh.shotSizeAndAngle == 'Wide shot' for sh in narration)


def test_short_single_shot_tier_preserves_framing_and_has_no_shared_reaction_budget():
    gesture = _shot(1, duration=1800, beatKind='reaction')
    burst = _shot(2, duration=3500, beatKind='action', actionAndLanding='Rio sprints.', beatGroupId='B')
    finish = _shot(3, duration=3000, beatKind='action', actionAndLanding='Rio leaps.', beatGroupId='B')
    plan = _board(gesture, burst, finish)
    caps = VideoCapabilityProfile(minDurationMs=5000, maxDurationMs=5000)
    fitted, _ = auto_optimize_storyboard_timing(plan, max_clip_duration_ms=5000, enforce_limits_only=True)
    for board in (plan, fitted):
        clips = plan_capability_clips(board, caps)
        assert [c.durationMs for c in clips] == [1800, 3500, 3000]
        assert all(c.compileClipDurationMs == 5000 and len(c.shots) == 1 for c in clips)
        assert all(c.shots[0].shotSizeAndAngle == 'Close-up' for c in clips)
    cuts = [i for i in run_l5_gate_checklist(fitted, capabilities=caps).items if i.code.startswith('l5_cross_clip_')]
    assert cuts and all(i.severity == 'warning' for i in cuts)


def test_fixed_five_second_generation_does_not_shorten_any_blink():
    look = _shot(1, shotProse='Rio blinks.')
    light = _shot(2, actor=False, shotProse='A light blinks.', propStateRefs=({'assetKey': '@lamp'},))
    light = light.model_copy(update={'dominantSubjectKey': '@lamp'})
    clips = plan_capability_clips(_board(look, light), VideoCapabilityProfile(minDurationMs=5000, maxDurationMs=5000))
    assert [(c.durationMs, c.compileClipDurationMs) for c in clips] == [(4000, 5000), (4000, 5000)]


@pytest.mark.parametrize('mode', ['voiceover', 'off_screen'])
def test_voice_over_visible_performer_does_not_bind_a_reaction_or_cue_lip_sync(mode):
    from opendirector.domain.creation.drama_prompt_compiler import compile_shot_prompts

    lead = _shot(1, beatKind='reaction')
    vo = _shot(2, dialogueSpec={'speakerRef': '@pilot', 'deliveryMode': mode, 'line': 'I remember.'})
    board = _board(lead, vo)
    assert fit_silent_reaction(lead, vo) == lead
    for locale, gate in [('zh-CN', '不张口配口型'), ('en-US', 'without lip-sync')]:
        assert gate in compile_shot_prompts(board, vo, locale=locale).l5RulesBlock


def test_empty_view_preserves_ambient_sound_and_standalone_pause():
    from opendirector.domain.creation.drama_prompt_compiler import compile_shot_prompts

    empty = _shot(1, actor=False, shotProse='Blinking lights over an empty street.', clipAudioDirection='rain and laughter')
    prep = _shot(2, beatKind='reaction')
    burst = _shot(3, beatKind='action')
    assert fit_silent_reaction(prep, burst, max_clip_ms=5000) == prep
    assert fit_silent_reaction(prep, burst, max_clip_ms=15000).durationMs == 2000
    fitted, _ = auto_optimize_storyboard_timing(_board(empty, prep), enforce_limits_only=True)
    assert [sh.durationMs for sh in fitted.scenes[0].shots] == [4000, 4000]
    for locale, quiet, lips in [('zh-CN', '无人声', '闭唇'), ('en-US', 'No human voices', 'lips closed')]:
        audio = compile_shot_prompts(_board(empty), empty, locale=locale).l5RulesBlock
        assert quiet in audio and lips not in audio and 'rain' in audio and 'rain and laughter' not in audio


def test_fitted_milliseconds_survive_storage_and_compilation():
    from opendirector.domain.creation.drama_prompt_compiler import compile_clip_prompts

    board = _board(*(_shot(i, duration=ms, beatGroupId='a') for i, ms in enumerate([3736, 2964, 6500], 1)))
    fitted, _ = auto_optimize_storyboard_timing(board, enforce_limits_only=True)
    restored = Storyboard.model_validate_json(fitted.model_dump_json())
    clip, = plan_capability_clips(restored, VideoCapabilityProfile())
    assert clip.durationMs == sum(sh.durationMs for sh in restored.scenes[0].shots) == 13200
    for locale in ('en-US', 'zh-CN'):
        compiled = compile_clip_prompts(restored, clip, locale=locale)
        assert compiled.editDurationMs == clip.durationMs
        for duration in ('3.736s', '2.964s', '6.5s'):
            assert duration in compiled.l4VideoBlock


@pytest.mark.parametrize('moves', [1, 'bad', [None], [{'assetKey': 1}], [{'assetKey': 'lamp', 'holderRef': 1}]])
def test_bad_director_json_is_repairable(moves):
    from opendirector.application.creation.drama_llm_harness import (
        HarnessValidationError, _diagnose_scene_l4_output, _direct_shot_fields,
    )

    raw = {'number': '01', 'propTransitions': moves}
    with pytest.raises(HarnessValidationError, match='propTransitions'):
        _direct_shot_fields(raw, lambda token: token)
    issues = _diagnose_scene_l4_output([raw], (), [{'key': 'lamp', 'name': 'Light', 'kind': 'prop'}])
    assert any('propTransitions' in issue for issue in issues)


def test_wardrobe_instructions_defer_to_both_plainclothes_and_explicit_arms():
    from opendirector.application.creation.drama_director_skill import appearance_rules

    for locale, phrases in [('en-US', ('plainclothes', 'explicitly armed', 'unarmed')),
                            ('zh-CN', ('便衣', '武装以原文为准', '非武装'))]:
        assert all(term in appearance_rules(locale) for term in phrases)
