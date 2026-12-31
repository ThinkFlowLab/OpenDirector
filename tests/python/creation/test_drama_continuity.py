"""Check editable object transitions, compiled openings and independent L5 evidence."""
from uuid import uuid4

import pytest

from opendirector.domain.creation.drama_clip_planner import extract_video_capability_profile, plan_capability_clips
from opendirector.domain.creation.drama_continuity import PropTransition, prop_continuity
from opendirector.domain.creation.drama_diagnostics import run_l5_gate_checklist
from opendirector.domain.creation.drama_prompt_compiler import compile_clip_prompts, compile_shot_prompts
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


def _conflicts(plan, locale='en-US'):
    return [(item.shotId, item.assetKey) for item in run_l5_gate_checklist(plan, locale=locale).items
            if item.code == 'l5_prop_location_conflict' and item.severity == 'blocker']


def test_structured_transfer_and_removed_surface_persist_until_explicit_reversal():
    plan = _board(
        _shot(1, firstFrame='Compass on the floor.', propTransitions=(
            PropTransition(assetKey='@prop_1', location='held', holderRef='@character_1'),
            PropTransition(assetKey='@prop_10', location='removed', detail='bare brick'),
        )),
        _shot(2, clipSceneBlocking='Panel still hangs on the wall.', shotProse='Kay looks at Compass on the ground.'),
        _shot(3, shotProse='Kay snatches Compass from Nia.', propTransitions=(
            PropTransition(assetKey='prop_1', location='held', holderRef='character_2'),
        )),
        _shot(4, firstFrame='Nia still holds Compass.', shotProse='Kay drops Compass. Nia reattaches Panel.'),
        _shot(5, firstFrame='Compass on the ground. Panel hangs on the wall.'),
    )
    restored = Storyboard.model_validate_json(plan.model_dump_json())
    openings, issues = prop_continuity(restored, locale='en-US')
    assert '2-3-01' not in openings
    assert openings['2-3-02']['prop_1'].holderRef == 'character_1'
    assert openings['2-3-03']['prop_10'] == PropTransition(assetKey='prop_10', location='removed', detail='bare brick')
    assert openings['2-3-04']['prop_1'].holderRef == 'character_2'
    assert openings['2-3-05']['prop_1'].location == 'ground'
    assert openings['2-3-05']['prop_10'].location == 'installed'
    assert prop_continuity(restored, locale='zh-CN')[0] == openings
    expected = [('2-3-02', 'prop_10'), ('2-3-02', 'prop_1'), ('2-3-04', 'prop_1')]
    assert [(num, key) for num, key, _ in issues] == _conflicts(restored) == expected


def test_cross_clip_and_within_clip_locks_from_unstructured_chinese_action():
    plan = _board(
        _shot(1, beatGroupId='a', shotProse='阿岚拾起滚落地面的罗盘。阿雪摘下屏风放到一旁。'),
        _shot(2, beatGroupId='a', shotProse='阿雪把视线从脚边的罗盘移开。'),
        _shot(3, beatGroupId='b', clipSceneBlocking='墙上仍挂着屏风。', shotProse='阿岚手里的罗盘闪动。'),
        _shot(4, beatGroupId='b', shotProse='阿岚放下罗盘。阿雪挂回屏风。'),
        names=('阿岚', '阿雪', '罗盘', '屏风'),
    )
    assert _conflicts(plan, 'zh-CN') == [('2-3-02', 'prop_1'), ('2-3-03', 'prop_10')]
    clips = plan_capability_clips(plan, extract_video_capability_profile(None))
    prompts = compile_clip_prompts(plan, clips[0])
    assert prompts.l4VideoBlock.count('屏风') == 1
    assert '起幅如入画' not in prompts.videoPrompt
    assert '原位露出底层结构' not in prompts.videoPrompt


@pytest.mark.parametrize(('prop', 'holder'), [
    ('prop_11', 'character_1'), ('prop_1', 'character_11'), ('prop_1', 'prop_10'), ('prop_1', None),
])
def test_unresolved_transfer_is_never_a_new_holder(prop, holder):
    plan = _board(
        _shot(1, propTransitions=(PropTransition(assetKey=prop, location='held', holderRef=holder),)),
        _shot(2),
    )
    assert _conflicts(plan) == [('2-3-01', prop)]
    assert not prop_continuity(plan)[0]


def test_never_alias_prefix_ids_or_reset_from_a_negated_location():
    plan = _board(
        _shot(1, actionAndLanding='@character_1 picks up the dropped @prop_1.'),
        _shot(2, shotProse='@prop_10 lies on the ground. @prop_1 is no longer on the floor.'),
        _shot(3, shotProse='Kay holds Compass.'),
    )
    assert _conflicts(plan) == [('2-3-03', 'prop_1')]


def test_moving_a_detached_fixture_does_not_refill_the_space_or_suppress_a_later_reattachment():
    plan = _board(
        _shot(1, actionAndLanding='Nia removes Panel.'),
        _shot(2, shotProse='A cool breeze passes through.', actionAndLanding='Kay picks up Panel.'),
        _shot(3, firstFrame='Kay holds Panel.', shotProse='Kay reattaches Panel.'),
        _shot(4, clipSceneBlocking='Panel hangs on the wall.'),
    )
    openings, issues = prop_continuity(plan, locale='en-US')
    assert not issues
    assert openings['2-3-02']['prop_10'].location == 'removed'
    assert openings['2-3-03']['prop_10'].holderRef == 'character_2'
    assert openings['2-3-04']['prop_10'].location == 'installed'


def test_disagreement_between_structured_landing_and_action_is_a_blocker():
    plan = _board(_shot(
        1, shotProse='Kay drops Compass.',
        propTransitions=(PropTransition(assetKey='prop_1', location='held', holderRef='character_2'),),
    ))
    assert _conflicts(plan) == [('2-3-01', 'prop_1')]


def test_suspended_subject_does_not_imply_an_installed_fixture():
    plan = _board(_shot(1, firstFrame='风筝悬于上方。'), _shot(2), names=('甲', '乙', '风筝', '花'))
    assert prop_continuity(plan) == ({}, [])


def test_directing_fields_use_the_same_registry_as_actor_and_prop_refs():
    from opendirector.application.creation.drama_llm_harness import _direct_shot_fields

    fields = _direct_shot_fields({
        'beatKind': 'action', 'dominantSubjectKey': 'Kay',
        'propTransitions': [{'assetKey': 'Compass', 'holderRef': 'Kay', 'location': 'held'}],
    }, {'Kay': 'character_2', 'Compass': 'prop_1'}.get)
    board = _board(_shot(1, **fields), _shot(2))
    saved = Storyboard.model_validate_json(board.model_dump_json())
    assert saved.scenes[0].shots[0].dominantSubjectKey == '@character_2'
    assert prop_continuity(saved)[0]['2-3-02']['prop_1'].holderRef == 'character_2'


def test_known_position_does_not_introduce_offscreen_objects_into_an_unrelated_closeup():
    plan = _board(
        _shot(1, propTransitions=(
            PropTransition(assetKey='prop_1', location='held', holderRef='character_1', detail='in the left hand'),
            PropTransition(assetKey='prop_10', location='removed', detail='exposed brickwork'),
        )),
        _shot(2, shotSizeAndAngle='Close-up', firstFrame='A bead of water on a leaf.',
              shotProse='The bead trembles.', clipSceneBlocking='A leaf fills the frame.'),
        _shot(3, shotProse='Compass lies on the floor.'),
    )
    opening, _ = prop_continuity(plan)
    assert opening['2-3-02']['prop_1'].holderRef == 'character_1'
    prompt = compile_shot_prompts(plan, plan.scenes[0].shots[1], locale='en-US')
    assert 'The bead trembles' in prompt.l4VideoBlock
    for term in ('exposed brickwork', 'in the left hand', 'Panel', 'Compass', 'At opening, if visible'):
        assert term not in prompt.videoPrompt
    assert _conflicts(plan) == [('2-3-03', 'prop_1')]


@pytest.mark.parametrize(('held', 'fall'), [
    ('@character_1 holds @prop_1 and faces @character_2.', '@prop_1 rolls to the feet of @character_2.'),
    ('@character_1抱紧@prop_1看向@character_2。', '@prop_1从手中滚落到@character_2脚边。'),
    ('@character_2 sees @prop_1 held by @character_1.', '@character_1 drops @prop_1.'),
])
def test_observers_do_not_inherit_ownership_and_only_visible_moves_change_it(held, fall):
    plan = _board(
        _shot(1, shotProse='@character_1 picks up @prop_1.'),
        _shot(2, shotProse=held),
        _shot(3, shotProse='@character_2 says: “I dropped @prop_1 on the ground.”'),
        _shot(4, shotProse=fall),
        _shot(5, shotProse='@prop_1 lies on the floor.'),
    )
    openings, issues = prop_continuity(plan)
    assert not issues
    assert openings['2-3-04']['prop_1'].holderRef == 'character_1'
    assert openings['2-3-05']['prop_1'].location == 'ground'


@pytest.mark.parametrize('subject', ['', 'Compass ', '@prop_1 '])
def test_only_the_visible_prop_gets_one_opening_anchor_with_its_current_detail(subject):
    plan = _board(
        _shot(1, propTransitions=(
            PropTransition(assetKey='prop_1', location='placed', detail=subject + 'rests in a brass tray.'),
            PropTransition(assetKey='prop_10', location='removed', detail='exposed brickwork'),
        )),
        _shot(2, propKeys=('prop_1',), clipSceneBlocking='Dawn light falls across the desk.',
              shotProse='A needle trembles.'),
    )
    prompt = compile_shot_prompts(plan, plan.scenes[0].shots[1], attached_reference_keys={'prop_1'}, locale='en-US')
    assert '@Compass rests in a brass tray.' in prompt.l2Block
    assert prompt.videoPrompt.count('Compass') == prompt.videoPrompt.count('brass tray') == 1
    assert 'exposed brickwork' not in prompt.videoPrompt and 'Panel' not in prompt.videoPrompt


@pytest.mark.parametrize('recorded', [True, False])
def test_generated_header_cannot_preempt_a_move_or_mask_a_conflicting_opening(recorded):
    from opendirector.domain.creation.drama_continuity import scope_directed_openings

    held = _shot(1, shotProse='Nia picks up Compass.')
    fall = _shot(2, firstFrame='Nia holds Compass.', clipSceneBlocking='Compass on the ground.',
                 shotProse='Nia drops Compass.',
                 propTransitions=(PropTransition(assetKey='prop_1', location='ground'),) if recorded else ())
    plan = _board(held, fall)
    assert _conflicts(plan) == [('2-3-02', 'prop_1')]
    scoped = scope_directed_openings(plan)
    assert scoped.scenes[0].shots[1].clipSceneBlocking is None
    assert not _conflicts(scoped)
    assert 'on the ground' not in compile_shot_prompts(scoped, scoped.scenes[0].shots[1], locale='en-US').l2Block
    invalid = fall.model_copy(update={'firstFrame': 'Compass on the ground.'})
    assert _conflicts(scope_directed_openings(_board(held, invalid))) == [('2-3-02', 'prop_1')]


def test_an_object_removed_from_a_mount_can_be_in_someones_hands():
    plan = _board(
        _shot(1, propTransitions=(PropTransition(assetKey='prop_10', holderRef='character_2', location='held'),)),
        _shot(2, clipSceneBlocking='Panel removed from its mounting.'),
        _shot(3, firstFrame='Panel hanging on the wall.'),
    )
    assert _conflicts(plan) == [('2-3-03', 'prop_10')]


@pytest.mark.parametrize(('names', 'motion'), [
    (('Nia', 'Kay', 'Basket', 'Panel'), 'Nia picks up a pear and places it into Basket.'),
    (('阿岚', '阿雪', '果篮', '屏风'), '阿岚抓起一只苹果放进果篮。'),
])
def test_a_container_is_not_the_object_being_picked_up(names, motion):
    plan = _board(
        _shot(1, shotProse=motion,
              propTransitions=(PropTransition(assetKey='prop_1', location='ground'),)),
        _shot(2), names=names,
    )
    assert not _conflicts(plan)
    assert prop_continuity(plan)[0]['2-3-02']['prop_1'].location == 'ground'


@pytest.mark.parametrize('carried', ['抱@prop_1站在地面', '抱@罗盘站在地面', '捧罗盘走过地面', '抱着罗盘站在地上'])
def test_ground_under_a_carrier_does_not_relocate_the_object(carried):
    plan = _board(
        _shot(1, propTransitions=(PropTransition(assetKey='prop_1', location='held', holderRef='character_1'),)),
        _shot(2, clipSceneBlocking='阿岚' + carried),
        _shot(3, firstFrame='罗盘躺在地面。'),
        names=('阿岚', '阿雪', '罗盘', '屏风'),
    )
    assert _conflicts(plan) == [('2-3-03', 'prop_1')]


def test_a_movement_in_a_landing_note_is_not_replayed_at_the_next_opening():
    plan = _board(
        _shot(1, propTransitions=(
            PropTransition(assetKey='prop_1', location='ground', detail='Compass rolls to the floor.'),
        )),
        _shot(2, propKeys=('prop_1',), clipSceneBlocking='The room is still.', shotProse='A shadow passes.'),
    )
    prompt = compile_shot_prompts(plan, plan.scenes[0].shots[1], attached_reference_keys={'prop_1'}, locale='en-US')
    assert '@Compass' in prompt.l2Block
    assert 'rolls to' not in prompt.videoPrompt and 'Compass' not in prompt.l4VideoBlock


def test_visible_display_names_are_budgeted_but_spoken_names_do_not_add_images():
    plan = _board(
        _shot(1, clipSceneBlocking='@Brass Compass stands upright.', shotProse='Kay says “Panel”.'),
        names=('Nia', 'Kay', 'Brass Compass', 'Panel'),
    )
    clip, = plan_capability_clips(plan, extract_video_capability_profile(None))
    assert 'prop_1' in clip.attachedReferenceKeys and 'prop_10' not in clip.attachedReferenceKeys
    prompt = compile_clip_prompts(plan, clip, locale='en-US')
    assert prompt.l2Block.count('@Brass Compass') == 1


@pytest.mark.parametrize(('names', 'drop', 'after'), [
    (('Nia', 'Kay', 'Brass Compass', 'Panel'), 'The compass falls to the floor.', 'Brass Compass on the ground.'),
    (('阿岚', '阿雪', '铜制罗盘', '屏风'), '罗盘滚到阿岚脚边。', '铜制罗盘在地上。'),
])
def test_bound_prop_uses_short_noun_in_its_landing_only_when_unique(names, drop, after):
    shots = (
        _shot(1, propTransitions=(PropTransition(assetKey='prop_1', location='held', holderRef='character_1'),)),
        _shot(2, propStateRefs=({'assetKey': '@prop_1'},), actionAndLanding=drop),
        _shot(3, firstFrame=after),
    )
    assert not _conflicts(_board(*shots, names=names))
    ambiguous = (*names[:3], 'Other ' + names[2])
    assert _conflicts(_board(*shots, names=ambiguous)) == [('2-3-03', 'prop_1')]


@pytest.mark.parametrize(('names', 'pose'), [
    (('阿岚', '阿雪', '罗盘', '屏风'), '中央空地上@{}抱紧@罗盘'),
    (('Nia', 'Kay', 'Compass', 'Panel'), 'On the ground {} holds Compass.'),
])
def test_ground_before_grip_locates_the_holder_and_retains_ownership_check(names, pose):
    plan = _board(
        _shot(1, propTransitions=(PropTransition(assetKey='prop_1', location='held', holderRef='character_1'),)),
        _shot(2, clipSceneBlocking=pose.format(names[0])),
        _shot(3, clipSceneBlocking=pose.format(names[1])),
        names=names,
    )
    assert _conflicts(plan) == [('2-3-03', 'prop_1')]


def test_putting_an_object_in_a_container_ends_the_grip():
    plan = _board(
        _shot(1, shotProse='阿岚捡起罗盘塞进口袋。'),
        _shot(2, firstFrame='阿岚手里握着罗盘。'),
        names=('阿岚', '阿雪', '罗盘', '屏风'),
    )
    assert prop_continuity(plan)[0]['2-3-02']['prop_1'].location == 'placed'
    assert _conflicts(plan) == [('2-3-02', 'prop_1')]


def test_background_cast_marked_by_display_name_gets_a_reference():
    plan = _board(_shot(1, clipSceneBlocking='@Kay is standing behind @Compass.', shotProse='Kay says “Nia”.'))
    clip, = plan_capability_clips(plan, extract_video_capability_profile(None))
    assert set(clip.attachedReferenceKeys) == {'character_2', 'prop_1'}


def test_unique_critical_prop_noun_in_visual_prose_resolves_its_anchor():
    names = ('Ivy', 'Kay', 'Brass Compass', 'Panel')
    shot = _shot(1, shotProse='A hand points toward the compass.')
    for other, expected in [('Panel', ['prop_1']), ('Steel Compass', [])]:
        clip, = plan_capability_clips(_board(shot, names=(*names[:3], other)), extract_video_capability_profile(None))
        assert list(clip.attachedReferenceKeys) == expected


@pytest.mark.parametrize(('names', 'setup', 'short', 'other', 'locale'), [
    (('甲', '乙', '旧式记录仪', '探针'), '舱内的记录仪仍在架上。', '记录仪', '记录仪底座', 'zh-CN'),
    (('Ada', 'Will', 'Brass Lantern', 'Lens'), 'The lantern is beside Ada.', 'lantern', 'Lantern Case', 'en-US'),
])
def test_noncritical_unique_suffix_survives_pruning_and_binds_once(names, setup, short, other, locale):
    from opendirector.domain.creation.drama_registry import filter_structural_registry_props

    shot = _shot(2, firstFrame=setup, beatGroupId='b', shotProse='…')
    for last, expected in ((names[-1], True), (other, False)):
        plan = _board(_shot(1, propKeys=('prop_1',)), shot, names=(*names[:-1], last))
        cards = tuple(a.model_copy(update={'isPlotCritical': False}) for a in plan.assets)
        plan = plan.model_copy(update={'assets': cards})
        kept, _ = filter_structural_registry_props(cards, plan.scenes)
        assert ('prop_1' in {a.key for a in kept}) == expected
        _, clip = plan_capability_clips(plan, extract_video_capability_profile(None), unpacked_shot_keys={shot.number})
        assert ('prop_1' in clip.attachedReferenceKeys) == expected
        prompt = compile_clip_prompts(plan, clip, locale=locale)
        assert prompt.l2Block.count('@' + names[2]) == int(expected)
        assert prompt.l2Block.casefold().count(short.casefold()) == 1


def test_an_internal_name_in_a_bound_placement_does_not_trigger_a_second_landing_note():
    plan = _board(
        _shot(1, propTransitions=(PropTransition(assetKey='prop_1', location='placed', detail='靠在凳子旁'),)),
        _shot(2, firstFrame='测距仪靠在凳子旁', propKeys=('prop_1',), shotProse='指示灯闪动。'),
        names=('陆', '沈', '便携测距仪原型', '三脚架'),
    )
    prompt = compile_shot_prompts(plan, plan.scenes[0].shots[1], attached_reference_keys={'prop_1'})
    assert prompt.l2Block.count('测距仪') == prompt.l2Block.count('靠在凳子旁') == 1
    assert '@便携测距仪原型' in prompt.l2Block


@pytest.mark.parametrize(('setup', 'motion', 'baseline', 'shared', 'locale'), [
    ('平台外侧，指节骤然绷紧，手掌拍向踏板', '指节骤然绷紧，手背青筋凸起，手掌拍向踏板。', '平台外侧', '指节骤然绷紧', 'zh-CN'),
    ('In the shade. Nia turns abruptly, the rope snaps.', 'Nia turns abruptly and pulls.',
     'In the shade', 'turns abruptly', 'en-US'),
])
@pytest.mark.parametrize('direct', [False, True])
def test_zero_second_baseline_for_direct_and_repacked_openings(setup, motion, baseline, shared, locale, direct):
    shot = _shot(1, firstFrame=setup, shotProse=motion, beatGroupId='a', clipSceneBlocking=setup if direct else None)
    result = compile_shot_prompts(_board(shot), shot, locale=locale)
    assert baseline in result.l2Block and shared not in result.l2Block
    assert baseline in result.imagePrompt and shared not in result.imagePrompt
    assert result.l4VideoBlock.count(shared) == 1


def test_directed_state_uses_only_the_recorded_result_and_reports_a_missing_or_duplicate_change():
    held = PropTransition(assetKey='prop_1', location='held', holderRef='character_1', detail='left sleeve')
    plan = _board(
        _shot(1, beatKind='action', propTransitions=(held,), shotProse='A flash of light.'),
        _shot(2, beatKind='action', shotProse='Nia drops Compass.'),
        _shot(3, beatKind='hold', clipSceneBlocking='Nia holds Compass.'),
        _shot(4, beatKind='action', propTransitions=(held, held.model_copy(update={'holderRef': 'character_2'}))),
    )
    assert _conflicts(_board(plan.scenes[0].shots[1])) == [('2-3-02', 'prop_1')]
    openings, issues = prop_continuity(plan)
    assert openings['2-3-03']['prop_1'] == held
    assert [(shot, key) for shot, key, _ in issues] == [('2-3-02', 'prop_1'), ('2-3-04', 'prop_1')]


def test_recut_uses_structured_coordinates_without_replaying_a_paraphrase_of_the_first_action():
    shot = _shot(1, firstFrame='The pilot is already turning toward the hatch.', beatGroupId='recut',
                 blockingPosition='At the console', facingDirection='north', shotProse='The pilot pivots.')
    prompt = compile_shot_prompts(_board(shot), shot, locale='en-US')
    assert 'At the console; north' in prompt.l2Block and 'turning' not in prompt.l2Block
    assert 'pivots' in prompt.l4VideoBlock


def test_repacking_cannot_copy_a_later_instant_into_the_clip_opening():
    first = _shot(1, beatGroupId='a', blockingPosition='West', shotProse='Nia reaches the platform.')
    later = _shot(2, beatGroupId='b', clipSceneBlocking='Nia is on the platform with @Compass.',
                  shotProse='Nia looks east.', clipAudioDirection='Bell rings')
    plan = _board(first, later)
    clip, = plan_capability_clips(plan, extract_video_capability_profile(None))
    result = compile_clip_prompts(plan, clip, locale='en-US')
    assert 'West' in result.l2Block and 'platform' not in result.l2Block
    assert '@Compass' in result.l2Block and 'Bell rings' in result.l5RulesBlock
    assert 'platform' in result.l4VideoBlock


def test_partial_compound_keeps_one_registered_name_in_the_directors_sentence():
    shot = _shot(1, clipSceneBlocking='边缘的陶花瓶静置。')
    plan = _board(shot, names=('兰', '瑛', '陶制花瓶', '几案'))
    result = compile_shot_prompts(plan, shot, attached_reference_keys={'prop_1'})
    assert '边缘的@陶制花瓶静置' in result.l2Block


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
    assert 'on the ground' not in compile_shot_prompts(scoped, scoped.scenes[1].shots[0], locale='en-US').l2Block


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
