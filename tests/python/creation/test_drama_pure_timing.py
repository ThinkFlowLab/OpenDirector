"""Zero-edit fitting of directed speech, reactions and forced clip boundaries."""
from uuid import uuid4

import pytest

from opendirector.domain.creation.drama_clip_planner import (
    VideoCapabilityProfile,
    cross_clip_cut_defect,
    extract_video_capability_profile,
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
    check_storyboard_dialogue_timing,
    framing_scale_rank,
)


pytestmark = pytest.mark.cpu


def _shot(index, duration, *, subject='char_01', opening='Mira at the console.', **fields):
    return Shot(
        number=f'1-1-{index:02}', text='A signal.', durationMs=duration,
        subjectRefs=({'assetKey': f'@{subject}'},), dominantSubjectKey=subject, firstFrame=opening,
        sources=(Citation(assetId=uuid4(), locator=f'L{index}'),), **fields,
    )


def _board(*shots, title='The signal'):
    return Storyboard(
        title=title, overview=title,
        assets=(DramaAssetSpec(key='char_01', kind='character', name='Mira'),
                DramaAssetSpec(key='char_02', kind='character', name='Sol')),
        scenes=(Scene(title=title, sceneId='1-1', shots=shots),),
    )


@pytest.mark.parametrize('limits_only', [True, False])
@pytest.mark.parametrize(('line', 'first', 'last'), [
    ('The signal from the lunar station went silent after midnight...  '
     'Only the receiver on the ridge recorded the last transmission.',
     'Mira looks through the glass.', 'Her hand slides across the console.'),
    ('最后一缕霞光消失在山脊背后，星光已经点亮了天河。  再过一会儿我们就能看到那颗星星了……',
     '她说到“天河”时抬起头。', '手指沿着窗框慢慢抬高。'),
])
def test_long_direct_turn_that_fits_one_clip_keeps_ordered_action_and_verbatim_words(line, first, last, limits_only):
    shot = _shot(
        1, 14000, beatGroupId='A', shotSizeAndAngle='Close-up', clipSceneBlocking='Mira by the window.',
        clipAudioDirection='Static.', shotProse=f'{first} {last} “{line}”',
        dialogueSpec={'speakerRef': '@char_01', 'line': line}, speakerKey='char_01',
    )
    board = _board(shot, title='山脊' if '星' in line else 'The ridge')
    fitted, summary = auto_optimize_storyboard_timing(board, enforce_limits_only=limits_only)
    assert summary['splitShotCount'] == 1
    opening, continuation = fitted.scenes[0].shots
    assert opening.dialogueSpec.line + continuation.dialogueSpec.line == line
    assert all(s.dialogueSpec.speakerRef == '@char_01' for s in (opening, continuation))
    assert opening.shotProse.rstrip('。.') == first.rstrip('。.')
    assert continuation.shotProse.rstrip('。.') == last.rstrip('。.')
    assert opening.firstFrame == shot.firstFrame and line not in continuation.firstFrame
    assert continuation.dialogueSpec.isContinuation
    assert continuation.clipSceneBlocking is continuation.clipAudioDirection is None
    assert opening.clipSceneBlocking == shot.clipSceneBlocking and opening.clipAudioDirection == shot.clipAudioDirection
    assert not check_storyboard_dialogue_timing(fitted)
    assert not cross_clip_cut_defect(opening, continuation)
    clip, = plan_capability_clips(fitted, VideoCapabilityProfile())
    assert clip.durationMs <= 15000 and clip.shots == (opening, continuation)


@pytest.mark.parametrize('limits_only', [True, False])
@pytest.mark.parametrize('speaking', [True, False])
def test_move_orphan_to_turn_before_fitting_the_remaining_clip_budget(limits_only, speaking):
    previous = _shot(1, 8000, subject='char_02', beatGroupId='A', clipAudioDirection='Old sounds.')
    prep = _shot(2, 4200, beatGroupId='A', beatKind='reaction', shotProse='Mira glances up.')
    line = 'The signal is faint, but it is coming from the ridge above the city.'
    turn = _shot(
        3, 15000, beatGroupId='B', beatKind='action', clipSceneBlocking='A blue light above Mira.',
        clipAudioDirection='The receiver crackles.', shotProse='Mira runs outside.',
        dialogueSpec={'speakerRef': '@char_01', 'line': line} if speaking else None,
    )
    fitted, _ = auto_optimize_storyboard_timing(_board(previous, prep, turn), enforce_limits_only=limits_only)
    first, gesture, main = fitted.scenes[0].shots
    assert first.clipAudioDirection is None
    assert gesture.beatGroupId == main.beatGroupId == 'B'
    assert gesture.clipSceneBlocking == turn.clipSceneBlocking and gesture.clipAudioDirection == turn.clipAudioDirection
    assert main.clipSceneBlocking is main.clipAudioDirection is None
    assert 1200 <= gesture.durationMs <= 2000
    assert gesture.durationMs + main.durationMs <= 15000
    assert not check_storyboard_dialogue_timing(fitted)
    clips = plan_capability_clips(fitted, VideoCapabilityProfile())
    assert any(gesture.number in c.subShotNumbers and main.number in c.subShotNumbers for c in clips)
    assert all(
        cross_clip_cut_defect(left.shots[-1], right.shots[0]) is None
        for left, right in zip(clips, clips[1:])
    )
    assert not any(i.code.startswith('l5_cross_clip_') for i in run_l5_gate_checklist(fitted).items)


@pytest.mark.parametrize(('title', 'framing', 'opening', 'angle', 'subject'), [
    ('The signal', 'Close-up', 'Close-up of Mira at the console.', ', high angle', 'Mira at the console'),
    ('山脊', '中近景', '中近景，人物在山脊上。', '·平视', '人物在山脊上'),
])
def test_only_reframe_forced_jump_cut_preserving_angle_and_static_composition(title, framing, opening, angle, subject):
    a = _shot(1, 8000, shotSizeAndAngle=framing, beatGroupId='A')
    b = _shot(2, 8000, shotSizeAndAngle=framing + angle, opening=opening, beatGroupId='B', shotProse='A signal fades.')
    board = _board(a, b, title=title)
    fitted, _ = auto_optimize_storyboard_timing(board, enforce_limits_only=True)
    first, second = fitted.scenes[0].shots
    assert cross_clip_cut_defect(a, b) == 'l5_cross_clip_jump_cut'
    assert cross_clip_cut_defect(first, second) is None
    assert abs(framing_scale_rank(first) - framing_scale_rank(second)) >= 2
    assert second.shotSizeAndAngle.endswith(angle) and second.cameraAngle == angle.lstrip("·, ")
    assert second.firstFrame.startswith(second.shotSize) and subject in second.firstFrame
    assert second.shotProse == b.shotProse and b.shotSizeAndAngle == framing + angle
    for change in ({'durationMs': 4000}, {'firstFrame': None}, {'continuityFromPrev': 'Years later'}):
        keep, _ = auto_optimize_storyboard_timing(_board(a, b.model_copy(update=change)), enforce_limits_only=True)
        assert keep.scenes[0].shots[1].shotSizeAndAngle == b.shotSizeAndAngle


def test_unbroken_turn_preserves_author_framing_for_identical_successive_views():
    board = _board(*(
        _shot(i, 4000, beatGroupId='a', shotSizeAndAngle='Close-up', speakerKey='char_01',
              dialogueSpec={'speakerRef': '@char_01', 'line': line, 'isContinuation': i > 1})
        for i, line in enumerate(('The receiver went silent.', 'The light is still on.'), 1)
    ))
    fitted, _ = auto_optimize_storyboard_timing(board, enforce_limits_only=True)
    first, second = fitted.scenes[0].shots
    assert first.shotSizeAndAngle == second.shotSizeAndAngle == 'Close-up'
    assert [s.dialogueSpec for s in (first, second)] == [s.dialogueSpec for s in board.scenes[0].shots]


def test_clip_planner_flags_oversized_or_tier_incompatible_single_shots_explicitly():
    caps = VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, targetPackWindowMs=15000)

    unsplittable = _board(_shot(1, 18000, actionAndLanding='Continuous 18-second crane ascent over the tower.'))
    infeasible_clip, = plan_capability_clips(unsplittable, caps)
    assert infeasible_clip.durationMs == 18000
    assert infeasible_clip.compileClipDurationMs == 15000
    assert infeasible_clip.feasible is False
    assert infeasible_clip.exceedsMaxDuration is True
    assert infeasible_clip.infeasibleReason == 'duration_exceeds_max'

    splittable_line = (
        'The signal from the lunar station went silent after midnight, and every relay on the northern coast lost lock. '
        'Only the backup receiver on the ridge recorded the final emergency coordinates before dawn.'
    )
    splittable = _board(
        _shot(
            1,
            18000,
            speakerKey='char_01',
            dialogueSpec={'speakerRef': '@char_01', 'line': splittable_line},
            shotProse=f'Mira checks the console. Mira points to the map. "{splittable_line}"',
        )
    )
    raw_over_clip, = plan_capability_clips(splittable, caps)
    assert raw_over_clip.feasible is False
    assert raw_over_clip.infeasibleReason == 'duration_exceeds_max'
    fitted_splittable, _ = auto_optimize_storyboard_timing(splittable, max_clip_duration_ms=15000)
    split_clips = plan_capability_clips(fitted_splittable, caps)
    assert all(c.feasible is True and c.durationMs <= 15000 and not c.exceedsMaxDuration for c in split_clips)
    assert sum(len(c.shots) for c in split_clips) >= 2

    impossible_tier_caps = extract_video_capability_profile(
        {'durations': [5.0, 10.0]},
        style_min_ms=6000,
        style_max_ms=8000,
    )
    assert impossible_tier_caps.minDurationMs == 6000
    assert impossible_tier_caps.maxDurationMs == 8000
    assert impossible_tier_caps.supportedDurationsSec == (5.0, 10.0)
    assert impossible_tier_caps.durationBoundsFeasible is False
    tier_clip, = plan_capability_clips(_board(_shot(1, 7000)), impossible_tier_caps)
    assert tier_clip.feasible is False
    assert tier_clip.compileClipDurationMs in {5000, 10000}
    assert tier_clip.infeasibleReason == 'no_supported_duration_tier'

    one_sided_tier_caps = extract_video_capability_profile(
        {'durations': [5.0, 10.0]},
        style_max_ms=4000,
    )
    assert one_sided_tier_caps.durationBoundsFeasible is False
    one_sided_clip, = plan_capability_clips(_board(_shot(1, 3000)), one_sided_tier_caps)
    assert one_sided_clip.feasible is False
    assert one_sided_clip.compileClipDurationMs == 5000
    assert one_sided_clip.infeasibleReason == 'no_supported_duration_tier'

    disjoint_low_style_caps = extract_video_capability_profile(
        {'minDurationSeconds': 10, 'maxDurationSeconds': 15},
        style_max_ms=6000,
    )
    assert disjoint_low_style_caps.minDurationMs == 10000
    assert disjoint_low_style_caps.maxDurationMs == 15000
    assert disjoint_low_style_caps.durationBoundsFeasible is False
    low_style_clip, = plan_capability_clips(_board(_shot(1, 5000)), disjoint_low_style_caps)
    assert low_style_clip.feasible is False
    assert low_style_clip.compileClipDurationMs == 10000
    assert low_style_clip.infeasibleReason == 'no_supported_duration_tier'

    disjoint_high_style_caps = extract_video_capability_profile(
        {'minDurationSeconds': 4, 'maxDurationSeconds': 8},
        style_min_ms=10000,
        style_max_ms=12000,
    )
    assert disjoint_high_style_caps.minDurationMs == 4000
    assert disjoint_high_style_caps.maxDurationMs == 8000
    assert disjoint_high_style_caps.durationBoundsFeasible is False
    high_style_clip, = plan_capability_clips(_board(_shot(1, 5000)), disjoint_high_style_caps)
    assert high_style_clip.feasible is False
    assert high_style_clip.compileClipDurationMs == 5000
    assert high_style_clip.infeasibleReason == 'no_supported_duration_tier'

    for max_only_caps in (
        extract_video_capability_profile({'maxDurationSeconds': 3}),
        extract_video_capability_profile(None, style_max_ms=3000),
    ):
        assert max_only_caps.durationBoundsFeasible is True
        assert max_only_caps.minDurationMs == 3000
        assert max_only_caps.maxDurationMs == 3000
        short_clip, = plan_capability_clips(_board(_shot(1, 2000)), max_only_caps)
        assert short_clip.feasible is True
        assert short_clip.exceedsMaxDuration is False
        assert short_clip.infeasibleReason is None
        assert short_clip.compileClipDurationMs == 3000

    min_only_caps = extract_video_capability_profile({'minDurationSeconds': 18})
    assert min_only_caps.durationBoundsFeasible is True
    assert min_only_caps.minDurationMs == 18000
    assert min_only_caps.maxDurationMs == 18000

    explicit_disjoint_short = extract_video_capability_profile(
        {'maxDurationSeconds': 3},
        style_min_ms=4000,
    )
    assert explicit_disjoint_short.durationBoundsFeasible is False
    assert explicit_disjoint_short.minDurationMs == 3000
    assert explicit_disjoint_short.maxDurationMs == 3000
    disjoint_short_clip, = plan_capability_clips(_board(_shot(1, 2500)), explicit_disjoint_short)
    assert disjoint_short_clip.feasible is False
    assert disjoint_short_clip.infeasibleReason == 'no_supported_duration_tier'
