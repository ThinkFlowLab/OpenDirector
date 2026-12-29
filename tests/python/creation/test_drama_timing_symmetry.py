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


def test_only_the_character_blink_is_shortened_even_with_a_fixed_five_second_generation():
    look = _shot(1, shotProse='Rio blinks.')
    light = _shot(2, actor=False, shotProse='A light blinks.', propStateRefs=({'assetKey': '@lamp'},))
    light = light.model_copy(update={'dominantSubjectKey': '@lamp'})
    clips = plan_capability_clips(_board(look, light), VideoCapabilityProfile(minDurationMs=5000, maxDurationMs=5000))
    assert [(c.durationMs, c.compileClipDurationMs) for c in clips] == [(2000, 5000), (4000, 5000)]
