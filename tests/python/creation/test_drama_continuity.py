"""Check editable object transitions, compiled openings and independent L5 evidence."""
from uuid import uuid4

import pytest

from opendirector.domain.creation.drama_clip_planner import extract_video_capability_profile, plan_capability_clips
from opendirector.domain.creation.drama_continuity import PropTransition, prop_continuity
from opendirector.domain.creation.drama_script import Citation, Scene, Shot, Storyboard
from opendirector.domain.creation.drama_registry import DramaAssetSpec


pytestmark = pytest.mark.cpu


def _shot(index, **fields):
    return Shot(
        number=f'2-3-{index:02d}', shotKey=f'2-3-{index:02d}', durationMs=3000, text='…',
        sources=(Citation(assetId=uuid4(), locator=f'L{index}'),), **fields,
    )


def _board(*shots, names=('Nia', 'Kay', 'Compass', 'Panel')):
    assets = tuple(DramaAssetSpec(key=k, kind=k.split('_')[0], name=n, isPlotCritical=True)
                   for k, n in zip(('character_1', 'character_2', 'prop_1', 'prop_10'), names))
    return Storyboard(title='A', overview='A', assets=assets, scenes=(Scene(sceneId='2-3', title='A', shots=shots),))


@pytest.mark.parametrize('explicit', [True, False])
def test_repeated_display_numbers_do_not_share_openings_or_clear_the_wrong_header(explicit):
    from opendirector.domain.creation.drama_continuity import scope_directed_openings
    from opendirector.domain.creation.drama_script import effective_shot_key

    a = _shot(1, firstFrame='Nia near Compass.', clipSceneBlocking='Nia near Compass.', shotProse='Nia picks up Compass.',
              propTransitions=(PropTransition(assetKey='prop_1', location='held', holderRef='character_1'),))
    b = _shot(2, firstFrame='Nia holds Compass.', clipSceneBlocking='Compass on the ground.', shotProse='Nia drops Compass.',
              propTransitions=(PropTransition(assetKey='prop_1', location='ground'),))
    a, b = [sh.model_copy(update={'number': '01', 'shotKey': sh.shotKey if explicit else None}) for sh in (a, b)]
    plan = _board(a).model_copy(update={'scenes': (
        Scene(sceneId='2-3', title='A', shots=(a,)), Scene(sceneId='2-4', title='B', shots=(b,)),
    )})
    openings, _ = prop_continuity(plan)
    assert not openings.get(effective_shot_key(a, 1))
    assert openings[effective_shot_key(b, 2)]['prop_1'].holderRef == 'character_1'
    scoped = scope_directed_openings(plan)
    assert [sc.shots[0].clipSceneBlocking for sc in scoped.scenes] == [a.clipSceneBlocking, None]


def test_explicit_detach_wins_over_saved_state_transition_and_implicit_text_reference():
    sh = _shot(1, firstFrame='@prop_1 and Panel', propKeys=('prop_1', 'prop_10'),
               propStateRefs=({'assetKey': '@prop_1'}, {'assetKey': '@prop_10'}),
               propTransitions=({'assetKey': '@prop_1', 'location': 'ground'},), excludedPropKeys=('prop_1',))
    plan = Storyboard.model_validate(_board(sh).model_dump(mode='json'))
    reconciled = plan.scenes[0].shots[0]
    clip, = plan_capability_clips(plan, extract_video_capability_profile(None))
    assert reconciled.propKeys == ('prop_10',) and not reconciled.propTransitions
    assert [r.assetKey for r in reconciled.propStateRefs] == ['@prop_10']
    assert 'prop_1' not in clip.attachedReferenceKeys and 'prop_10' in clip.attachedReferenceKeys
